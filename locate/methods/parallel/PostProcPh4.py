"""PostProcPh4 for parallel binary-encoded LED identification.

Phase 4 combines the voted 2D LED positions from all camera angles and
triangulates them into a 3D point cloud using weighted least-squares.

Each camera at angle θ provides a linear constraint on the LED's world
(X, Y) position:  x_mm = X·cos(θ) + Y·sin(θ).  With multiple cameras
at different angles the system is overdetermined and solved via WLS.

y_mm from every camera estimates the vertical height Z.

Usage:
    python -m methods.parallel.PostProcPh4 parallelTree1
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np
import pandas as pd

from common.config_loader import load_config, add_common_arguments, get_csv_stem
from methods.parallel import JointSolve


# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------
MIN_QUALITY = 0.10                 # Ph3 rows below this are excluded
OUTLIER_RESIDUAL_FACTOR = 3.0     # Residual > factor × median → outlier
CONDITION_RATIO_THRESHOLD = 0.1   # κ above this → axes_with_data=2

# Cable interpolation defaults
MAX_CABLE_MM = 120.0               # Max expected cable length between consecutive LEDs (mm)
STRIP_BREAK_FACTOR = 3.0          # Multiplier on MAX_CABLE_MM to detect strip boundaries
MAX_GAP = 20                       # Max consecutive missing/one-axis LEDs to interpolate
INTERP_CONFIDENCE_PENALTY = 0.5   # Peak confidence reduction at midpoint of interpolated span

# Cable-distance validation defaults
CABLE_VALIDATION_FACTOR = 5.0     # Neighbour distance > factor × max_cable_mm → suspect
MIN_NEIGHBOUR_CONFIDENCE = 0.4    # Neighbour must be at least this confident to be a reference

# Joint solve defaults
CABLE_LIMIT_MM = 170.0            # Hard maximum straight-line distance between consecutive LEDs
PIXEL_SCALE = 0.5                 # Scale of the Phase 2/3 pixel coordinates relative to the video
CAMERAS_FILENAME = "ph4_cameras.json"


def parse_args() -> argparse.Namespace:
    config = load_config()
    parser = argparse.ArgumentParser(
        description="Parallel LED identification — Phase 4: multi-camera triangulation",
    )
    add_common_arguments(parser, config, include_video=False)

    intermediate_default = config.get("post_processing.intermediate_subdir", "intermediate")
    output_subdir_default = config.get("post_processing.output_subdir", "output")
    output_filename_default = config.get("post_processing.output_filename", "led_positions.csv")

    parser.add_argument(
        "--intermediate-dir", type=Path, default=None,
        help=f"Directory containing Phase 3 CSVs (default: <project>/{intermediate_default})",
    )
    parser.add_argument(
        "--output", type=Path, default=None,
        help=f"Output CSV path (default: <project>/{output_subdir_default}/{output_filename_default})",
    )
    parser.add_argument(
        "--min-quality", type=float, default=MIN_QUALITY,
        help=f"Minimum Phase 3 quality to include (default: {MIN_QUALITY})",
    )
    parser.add_argument(
        "--min-observations", type=int, default=1,
        help="Minimum number of camera observations required (default: 1)",
    )

    # Cable-length interpolation
    interp_group = parser.add_argument_group("Cable-length interpolation")
    interp_group.add_argument(
        "--interpolate-single-axis", action=argparse.BooleanOptionalAction,
        default=True,
        help="Fill the missing horizontal coord for one-axis LEDs using cable-length "
             "interpolation between the nearest fully-resolved neighbours (default: enabled). "
             "Use --no-interpolate-single-axis to disable.",
    )
    interp_group.add_argument(
        "--interpolate-no-axis", action="store_true", default=False,
        help="Also fill all three coordinates for completely undetected LEDs between "
             "known neighbours. Implies --interpolate-single-axis. "
             "Positions are purely estimated with no camera evidence.",
    )
    interp_group.add_argument(
        "--max-cable-mm", type=float, default=MAX_CABLE_MM,
        help=f"Max expected cable length in mm between consecutive LEDs, "
             f"including slack (default: {MAX_CABLE_MM})",
    )
    interp_group.add_argument(
        "--strip-break-factor", type=float, default=STRIP_BREAK_FACTOR,
        help=f"Distance-per-step threshold multiplier for detecting strip boundaries. "
             f"A consecutive pair whose implied step distance exceeds "
             f"(strip_break_factor × max_cable_mm) is treated as a strip break "
             f"(default: {STRIP_BREAK_FACTOR})",
    )
    interp_group.add_argument(
        "--max-gap", type=int, default=MAX_GAP,
        help=f"Maximum number of consecutive missing/one-axis LEDs to fill in one "
             f"interpolated span (default: {MAX_GAP})",
    )
    interp_group.add_argument(
        "--interp-confidence-penalty", type=float, default=INTERP_CONFIDENCE_PENALTY,
        help=f"Peak confidence reduction (α) at midpoint of an interpolated span, "
             f"applied as confidence × (1 − α × sin(π × t)) (default: {INTERP_CONFIDENCE_PENALTY})",
    )
    # Cable-distance validation
    valid_group = parser.add_argument_group("Cable-distance validation")
    valid_group.add_argument(
        "--cable-validate", action=argparse.BooleanOptionalAction,
        default=True,
        help="Flag LEDs whose distance to both strip-neighbours exceeds a threshold "
             "as positional outliers, demoting their confidence (default: enabled). "
             "Requires strip_led_counts.json in the project folder.",
    )
    valid_group.add_argument(
        "--cable-validation-factor", type=float, default=CABLE_VALIDATION_FACTOR,
        help=f"A LED is flagged if its distance to BOTH immediate strip-neighbours "
             f"exceeds (factor × max_cable_mm) (default: {CABLE_VALIDATION_FACTOR})",
    )
    joint_group = parser.add_argument_group("Joint solve")
    joint_group.add_argument(
        "--joint-solve", action=argparse.BooleanOptionalAction, default=True,
        help="After the per-LED triangulation, re-solve all LEDs and camera poses together "
             "with perspective cameras and the cable limit (default: enabled). "
             "Use --no-joint-solve for the per-LED result only.",
    )
    joint_group.add_argument(
        "--cable-limit-mm", type=float, default=None,
        help=f"Hard maximum distance in mm between consecutive LEDs on a strip. Default: "
             f"max_led_spacing_mm in the project config.json, else {CABLE_LIMIT_MM}",
    )
    joint_group.add_argument(
        "--pixel-scale", type=float, default=PIXEL_SCALE,
        help=f"Scale of the Phase 3 pixel coordinates relative to the video frame; must match "
             f"the Phase 2 --processing-scale (default: {PIXEL_SCALE})",
    )
    return parser.parse_args()


def video_frame_size(path: Path) -> tuple[float, float] | None:
    """(width, height) of a video in pixels, or None if it cannot be opened."""
    import cv2

    cap = cv2.VideoCapture(str(path))
    try:
        w, h = cap.get(cv2.CAP_PROP_FRAME_WIDTH), cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
    finally:
        cap.release()
    return (float(w), float(h)) if w > 0 and h > 0 else None


# ---------------------------------------------------------------------------
# Triangulation (generalised weighted least-squares)
# ---------------------------------------------------------------------------

def _wls_solve(
    angles_rad: np.ndarray,
    x_mm_vals: np.ndarray,
    weights: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, float, np.ndarray]:
    """Weighted least-squares solve for world (X, Y) from projection equations.

    Each camera at angle θ gives: x_mm = X·cos(θ) + Y·sin(θ).

    Returns (position_2d, residuals, condition_ratio, strong_dir) where
    *strong_dir* is the unit horizontal direction the cameras constrain best.
    With one camera (or collinear cameras) it is the only direction measured;
    the component of the position perpendicular to it is unknown and solved
    as zero.
    """
    A = np.column_stack([np.cos(angles_rad), np.sin(angles_rad)])
    W = np.diag(weights)
    AtWA = A.T @ W @ A
    AtWb = A.T @ W @ x_mm_vals

    # Condition ratio from eigenvalues
    eigvals, eigvecs = np.linalg.eigh(AtWA)
    strong_dir = eigvecs[:, int(np.argmax(eigvals))]
    eigvals = np.maximum(eigvals, 0.0)  # numerical safety
    lam_max = eigvals.max()
    lam_min = eigvals.min()
    condition_ratio = float(lam_min / lam_max) if lam_max > 0 else 0.0

    # Solve — use lstsq for numerical stability (handles rank-deficient cases)
    pos, _, _, _ = np.linalg.lstsq(A.T @ W @ A, AtWb, rcond=None)

    residuals = np.abs(A @ pos - x_mm_vals)
    return pos, residuals, condition_ratio, strong_dir


def triangulate_led(
    observations: list[dict],
    outlier_factor: float = OUTLIER_RESIDUAL_FACTOR,
    kappa_threshold: float = CONDITION_RATIO_THRESHOLD,
) -> dict | None:
    """Triangulate a single LED from multi-camera observations.

    Each observation dict has keys: x_mm, y_mm, quality, camera_angle_deg.

    Uses weighted least-squares on the projection equation
    x_mm = X·cos(θ) + Y·sin(θ) to find world (X, Y).  Z (height) is the
    quality-weighted average of all y_mm values.

    With ≥3 cameras, outlier detection is performed using residuals.

    Returns a dict with world coordinates and quality metrics, or None.
    """
    if not observations:
        return None

    n_obs = len(observations)

    # --- Z (vertical height): quality-weighted mean of all y_mm values ---
    weights_all = np.array([o["quality"] for o in observations])
    y_vals = np.array([o["y_mm"] for o in observations])
    if weights_all.sum() > 0:
        z_mm = float(np.average(y_vals, weights=weights_all))
    else:
        z_mm = float(np.mean(y_vals))

    # --- X, Y via weighted least-squares ---
    angles_rad = np.array([
        np.deg2rad(o["camera_angle_deg"]) for o in observations
    ])
    x_mm_vals = np.array([o["x_mm"] for o in observations])
    weights = weights_all.copy()
    # Ensure non-zero weights for the solver
    if weights.sum() == 0:
        weights = np.ones(n_obs)

    pos, residuals, condition_ratio, strong_dir = _wls_solve(angles_rad, x_mm_vals, weights)

    # --- Outlier detection (only meaningful with ≥3 observations) ---
    inlier_mask = np.ones(n_obs, dtype=bool)
    if n_obs >= 3:
        med_resid = float(np.median(residuals))
        threshold = max(outlier_factor * med_resid, 5.0)  # at least 5mm
        inlier_mask = residuals <= threshold

        # Re-solve without outliers if any were found and ≥1 inlier remains
        if not inlier_mask.all() and inlier_mask.sum() >= 1:
            pos, residuals_inner, condition_ratio, strong_dir = _wls_solve(
                angles_rad[inlier_mask],
                x_mm_vals[inlier_mask],
                weights[inlier_mask],
            )
            # Recompute Z from inliers only
            w_in = weights[inlier_mask]
            y_in = y_vals[inlier_mask]
            if w_in.sum() > 0:
                z_mm = float(np.average(y_in, weights=w_in))
            else:
                z_mm = float(np.mean(y_in))

            # Full residuals (all observations against the refined solution)
            A_full = np.column_stack([np.cos(angles_rad), np.sin(angles_rad)])
            residuals = np.abs(A_full @ pos - x_mm_vals)

    x_mm = float(pos[0])
    y_mm = float(pos[1])

    n_inliers = int(inlier_mask.sum())
    n_outliers = n_obs - n_inliers
    mean_residual = float(residuals[inlier_mask].mean()) if n_inliers > 0 else 0.0
    mean_quality = float(np.mean([o["quality"] for o in observations]))

    # Geometric strength → axes_with_data
    axes_with_data = 2 if condition_ratio > kappa_threshold else 1

    # Confidence: 0.3 + 0.35 × κ + 0.35 × mean_quality
    confidence = 0.3 + 0.35 * condition_ratio + 0.35 * mean_quality
    confidence = max(0.1, min(1.0, confidence))

    return {
        "x_mm": round(x_mm, 1),
        "y_mm": round(y_mm, 1),
        "z_mm": round(z_mm, 1),
        "confidence": round(confidence, 4),
        "n_cameras": n_obs,
        "axes_with_data": axes_with_data,
        "mean_quality": round(mean_quality, 4),
        "mean_residual_mm": round(mean_residual, 2),
        "inliers": n_inliers,
        "outliers": n_outliers,
        "condition_ratio": round(condition_ratio, 4),
        # Working columns for cable interpolation; not written to the CSV.
        "_strong_dx": float(strong_dir[0]),
        "_strong_dy": float(strong_dir[1]),
    }


# ---------------------------------------------------------------------------
# Strip boundary helpers
# ---------------------------------------------------------------------------

def load_strip_led_counts(project_dir: Path) -> list[int] | None:
    """Load strip_led_counts.json from the project directory."""
    path = project_dir / "strip_led_counts.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text())
        if isinstance(data, list) and all(isinstance(c, int) for c in data):
            return data
    except (json.JSONDecodeError, ValueError):
        pass
    return None


def compute_strip_boundaries(strip_led_counts: list[int]) -> list[int]:
    """Return the first LED index of each strip.

    E.g. [460, 290, 550, 270] → [0, 460, 750, 1300].
    """
    boundaries = [0]
    for count in strip_led_counts[:-1]:
        boundaries.append(boundaries[-1] + count)
    return boundaries


def strip_of_led(led_index: int, boundaries: list[int]) -> int:
    """Return the strip index (0-based) that *led_index* belongs to."""
    for i in range(len(boundaries) - 1, -1, -1):
        if led_index >= boundaries[i]:
            return i
    return 0


# ---------------------------------------------------------------------------
# Cable-distance validation
# ---------------------------------------------------------------------------

def cable_distance_validate(
    out_df: pd.DataFrame,
    strip_led_counts: list[int],
    max_cable_mm: float,
    validation_factor: float,
    min_neighbour_confidence: float = MIN_NEIGHBOUR_CONFIDENCE,
) -> tuple[pd.DataFrame, dict]:
    """Replace positions of LEDs that violate cable-length constraints.

    For each LED within a strip, check the 3-D distance to its immediate
    predecessor and successor.  If both distances exceed
    ``validation_factor × max_cable_mm`` the LED is a cable outlier: its
    position is replaced by linear interpolation between the nearest good
    predecessor and successor, confidence is reduced, and ``source`` is
    set to ``"cable_outlier"``.

    Strip boundaries (from ``strip_led_counts``) prevent comparisons
    across different physical strips.

    Returns ``(updated_df, stats_dict)``.
    """
    boundaries = compute_strip_boundaries(strip_led_counts)
    threshold = validation_factor * max_cable_mm

    # Build quick lookup: led_index → row dict
    rows_by_idx: dict[int, dict] = {
        int(r["led_index"]): dict(r)
        for _, r in out_df.iterrows()
    }

    flagged_indices: set[int] = set()

    for idx, row in rows_by_idx.items():
        if row.get("confidence", 0) < 0.01:
            continue  # skip already-zeroed rows

        strip_idx = strip_of_led(idx, boundaries)
        strip_start = boundaries[strip_idx]
        strip_end = strip_start + strip_led_counts[strip_idx] - 1

        # Find immediate predecessor/successor within the same strip
        pred = None
        succ = None

        # Search backward for nearest predecessor that has a position
        for p in range(idx - 1, strip_start - 1, -1):
            if p in rows_by_idx and rows_by_idx[p].get("confidence", 0) >= min_neighbour_confidence:
                pred = rows_by_idx[p]
                break

        # Search forward for nearest successor that has a position
        for s in range(idx + 1, strip_end + 1):  # up to the strip's last LED
            if s in rows_by_idx and rows_by_idx[s].get("confidence", 0) >= min_neighbour_confidence:
                succ = rows_by_idx[s]
                break

        if pred is None and succ is None:
            continue  # isolated LED, can't validate

        # Scale threshold by index gap (consecutive = 1, skip-1 = 2, etc.)
        far_from_both = True

        if pred is not None:
            gap = idx - int(pred["led_index"])
            d_pred = _dist3d(row, pred)
            if d_pred <= threshold * gap:
                far_from_both = False

        if succ is not None and far_from_both:
            gap = int(succ["led_index"]) - idx
            d_succ = _dist3d(row, succ)
            if d_succ <= threshold * gap:
                far_from_both = False

        if far_from_both:
            flagged_indices.add(idx)

    # Replace flagged positions with interpolated values from neighbours
    if flagged_indices:
        records = []
        for _, row in out_df.iterrows():
            d = row.to_dict()
            idx = int(d["led_index"])
            if idx in flagged_indices:
                strip_idx = strip_of_led(idx, boundaries)
                strip_start = boundaries[strip_idx]
                strip_end = strip_start + strip_led_counts[strip_idx] - 1

                # Find nearest good (unflagged) predecessor and successor
                pred = succ = None
                for p in range(idx - 1, strip_start - 1, -1):
                    if p in rows_by_idx and p not in flagged_indices and \
                       rows_by_idx[p].get("confidence", 0) >= min_neighbour_confidence:
                        pred = rows_by_idx[p]
                        break
                for s in range(idx + 1, strip_end + 1):
                    if s in rows_by_idx and s not in flagged_indices and \
                       rows_by_idx[s].get("confidence", 0) >= min_neighbour_confidence:
                        succ = rows_by_idx[s]
                        break

                if pred is not None and succ is not None:
                    # Interpolate between pred and succ
                    p_idx = int(pred["led_index"])
                    s_idx = int(succ["led_index"])
                    t = (idx - p_idx) / (s_idx - p_idx)
                    d["x_mm"] = round(_lerp(pred["x_mm"], succ["x_mm"], t), 1)
                    d["y_mm"] = round(_lerp(pred["y_mm"], succ["y_mm"], t), 1)
                    d["z_mm"] = round(_lerp(pred["z_mm"], succ["z_mm"], t), 1)
                    base_conf = 0.5 * (pred["confidence"] + succ["confidence"])
                    d["confidence"] = round(base_conf * 0.5, 4)
                    d["interp_gap"] = s_idx - p_idx
                elif pred is not None:
                    # Only predecessor available — snap to it with reduced confidence
                    d["x_mm"] = pred["x_mm"]
                    d["y_mm"] = pred["y_mm"]
                    d["z_mm"] = pred["z_mm"]
                    d["confidence"] = round(pred["confidence"] * 0.3, 4)
                    d["interp_gap"] = idx - int(pred["led_index"])
                elif succ is not None:
                    # Only successor available — snap to it with reduced confidence
                    d["x_mm"] = succ["x_mm"]
                    d["y_mm"] = succ["y_mm"]
                    d["z_mm"] = succ["z_mm"]
                    d["confidence"] = round(succ["confidence"] * 0.3, 4)
                    d["interp_gap"] = int(succ["led_index"]) - idx
                else:
                    # No good neighbours at all — just reduce confidence
                    d["confidence"] = round(d.get("confidence", 0) * 0.1, 4)
                    d["interp_gap"] = 0

                d["source"] = "cable_outlier"
            records.append(d)
        out_df = pd.DataFrame(records)

    stats = {
        "total_checked": len(rows_by_idx),
        "flagged": len(flagged_indices),
    }
    return out_df, stats


# ---------------------------------------------------------------------------
# Cable-length interpolation
# ---------------------------------------------------------------------------

def _dist3d(a: dict, b: dict) -> float:
    """Euclidean 3D distance between two LED result dicts."""
    return float(np.sqrt(
        (a["x_mm"] - b["x_mm"]) ** 2 +
        (a["y_mm"] - b["y_mm"]) ** 2 +
        (a["z_mm"] - b["z_mm"]) ** 2
    ))


def _lerp(a: float, b: float, t: float) -> float:
    return a + t * (b - a)


def interpolate_cable(
    out_df: pd.DataFrame,
    interpolate_single_axis: bool,
    interpolate_no_axis: bool,
    max_cable_mm: float,
    strip_break_factor: float,
    max_gap: int,
    confidence_penalty: float,
    strip_led_counts: list[int] | None = None,
) -> tuple[pd.DataFrame, dict]:
    """Fill missing coordinates using cable-length constraints.

    Uses fully-resolved (axes_with_data=2) LEDs as anchors.  Between each
    consecutive anchor pair in the same strip:
      * One-axis LEDs (axes_with_data=1) get their missing horizontal coord
        filled when *interpolate_single_axis* is True.
      * Completely absent LED indices get all three coords when
        *interpolate_no_axis* is True.

    If *strip_led_counts* is provided, exact strip boundaries are used.
    Otherwise, falls back to the distance-based heuristic.

    Returns (updated_df, stats_dict).
    """
    if not interpolate_single_axis and not interpolate_no_axis:
        return out_df, {}

    # Build lookup: led_index → row dict
    rows_by_idx: dict[int, dict] = {
        int(r["led_index"]): dict(r)
        for _, r in out_df.iterrows()
    }

    # Anchors: fully-resolved LEDs sorted by index
    anchors = [
        rows_by_idx[idx]
        for idx in sorted(rows_by_idx)
        if rows_by_idx[idx].get("axes_with_data", 0) == 2
    ]

    if len(anchors) < 2:
        return out_df, {"anchors": len(anchors), "strip_breaks": 0,
                        "spans_checked": 0, "coords_filled": 0, "rows_added": 0}

    # Determine strip breaks
    if strip_led_counts:
        # Exact boundaries from known strip counts
        boundary_set = set(compute_strip_boundaries(strip_led_counts))
        strip_breaks: set[tuple[int, int]] = set()
        for a, b in zip(anchors, anchors[1:]):
            a_idx = int(a["led_index"])
            b_idx = int(b["led_index"])
            # If any boundary falls strictly between a and b, it's a strip break
            if any(a_idx < bd <= b_idx for bd in boundary_set):
                strip_breaks.add((a_idx, b_idx))
    else:
        # Fallback: distance-based heuristic
        break_threshold = strip_break_factor * max_cable_mm
        strip_breaks = set()
        for a, b in zip(anchors, anchors[1:]):
            index_gap = int(b["led_index"]) - int(a["led_index"])
            if index_gap == 0:
                continue
            d = _dist3d(a, b)
            per_step = d / index_gap
            if per_step > break_threshold:
                strip_breaks.add((int(a["led_index"]), int(b["led_index"])))

    # --- Interpolation pass ---
    new_rows: list[dict] = []     # rows to add (undetected LEDs)
    modified: dict[int, dict] = {}  # led_index → updated existing row

    coords_filled = 0
    rows_added = 0
    spans_checked = 0

    for L, R in zip(anchors, anchors[1:]):
        L_idx = int(L["led_index"])
        R_idx = int(R["led_index"])
        gap = R_idx - L_idx

        if gap <= 1:
            continue
        if (L_idx, R_idx) in strip_breaks:
            continue
        if gap > max_gap:
            continue

        spans_checked += 1

        for n in range(L_idx + 1, R_idx):
            t = (n - L_idx) / gap
            base_conf = 0.5 * (L["confidence"] + R["confidence"])
            interp_conf = round(
                base_conf * (1.0 - confidence_penalty * float(np.sin(np.pi * t))),
                4,
            )

            if n in rows_by_idx:
                # Existing LED — possibly one-axis
                row = rows_by_idx[n]
                if not interpolate_single_axis:
                    continue
                if row.get("axes_with_data", 0) != 1:
                    continue  # already fully resolved or no-axis (handled separately)

                if row.get("source") == "cable_outlier":
                    continue  # already repositioned between its neighbours

                # The cameras measured this LED along one horizontal direction
                # only (strong_dir); the perpendicular component was solved as
                # zero.  Keep the measured component and take the missing one
                # from the interpolated point.  This works for any camera
                # angle: for a 0° camera it keeps X and fills Y, for a 45°
                # camera it fills the component along the other diagonal.
                updated = dict(row)
                changed = False
                ux = row.get("_strong_dx")
                uy = row.get("_strong_dy")
                if ux is not None and uy is not None and np.isfinite(ux) and np.isfinite(uy):
                    qx = _lerp(L["x_mm"], R["x_mm"], t)
                    qy = _lerp(L["y_mm"], R["y_mm"], t)
                    measured = row["x_mm"] * ux + row["y_mm"] * uy
                    filled = -qx * uy + qy * ux
                    updated["x_mm"] = round(measured * ux - filled * uy, 1)
                    updated["y_mm"] = round(measured * uy + filled * ux, 1)
                    changed = True
                if changed:
                    updated["axes_with_data"] = 2
                    updated["confidence"] = interp_conf
                    updated["source"] = "interpolated_axis"
                    updated["interp_gap"] = gap
                    modified[n] = updated
                    coords_filled += 1

            else:
                # Completely absent LED
                if not interpolate_no_axis:
                    continue

                new_row = {
                    "led_index": n,
                    "x_mm": round(_lerp(L["x_mm"], R["x_mm"], t), 1),
                    "y_mm": round(_lerp(L["y_mm"], R["y_mm"], t), 1),
                    "z_mm": round(_lerp(L["z_mm"], R["z_mm"], t), 1),
                    "mean_residual_mm": 0.0,
                    "inliers": 0,
                    "outliers": 0,
                    "mean_strength": 0.0,
                    "confidence": interp_conf,
                    "n_cameras": 0,
                    "axes_with_data": 2,
                    "mean_quality": 0.0,
                    "source": "interpolated_full",
                    "interp_gap": gap,
                }
                new_rows.append(new_row)
                rows_added += 1

    # Apply modifications to existing rows
    if modified:
        updated_records = []
        for _, row in out_df.iterrows():
            idx = int(row["led_index"])
            if idx in modified:
                updated_records.append(modified[idx])
            else:
                updated_records.append(row.to_dict())
        out_df = pd.DataFrame(updated_records)

    # Ensure source column exists on unmodified rows
    if "source" not in out_df.columns:
        out_df["source"] = "observed"
    else:
        out_df["source"] = out_df["source"].fillna("observed")

    if "interp_gap" not in out_df.columns:
        out_df["interp_gap"] = 0
    else:
        out_df["interp_gap"] = out_df["interp_gap"].fillna(0).astype(int)

    # Append new rows for undetected LEDs
    if new_rows:
        new_df = pd.DataFrame(new_rows)
        out_df = pd.concat([out_df, new_df], ignore_index=True)

    out_df = out_df.sort_values("led_index").reset_index(drop=True)

    stats = {
        "anchors": len(anchors),
        "strip_breaks": len(strip_breaks),
        "spans_checked": spans_checked,
        "coords_filled": coords_filled,
        "rows_added": rows_added,
    }
    return out_df, stats


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    args = parse_args()
    config = load_config()
    intermediate_subdir = config.get("post_processing.intermediate_subdir", "intermediate")
    output_subdir = config.get("post_processing.output_subdir", "output")
    output_filename = config.get("post_processing.output_filename", "led_positions.csv")

    project_dir = args.projects_root / args.project
    config_path = project_dir / "config.json"

    if not config_path.exists():
        print(f"ParallelPh4: config not found at {config_path}")
        return 1

    intermediate_dir = (
        Path(args.intermediate_dir) if args.intermediate_dir
        else project_dir / intermediate_subdir
    )
    output_path = (
        Path(args.output) if args.output
        else project_dir / output_subdir / output_filename
    )

    with config_path.open("r", encoding="utf-8") as f:
        proj_config = json.load(f)

    videos = proj_config.get("videos", [])
    if not videos:
        print("ParallelPh4: no videos in config")
        return 1

    print(f"{'=' * 72}")
    print("  ParallelPh4: 3D LED Position Computation")
    print(f"{'=' * 72}")
    print(f"  Project:    {args.project}")
    print(f"  Input:      {intermediate_dir}")
    print(f"  Output:     {output_path}")
    print(f"  Min quality: {args.min_quality}")
    print()

    # --- Load voted 2D positions from each video ---
    all_observations: dict[int, list[dict]] = {}  # led_index → list of observations
    total_loaded = 0
    cameras_loaded = 0

    for vidx, video_cfg in enumerate(videos):
        filename = video_cfg.get("filename", "")
        camera_angle = float(video_cfg.get("camera_angle_deg", 0))

        csv_name = get_csv_stem(videos, vidx) + "_ph3_led_positions_2d_voted.csv"
        csv_path = intermediate_dir / csv_name

        if not csv_path.exists():
            print(f"  Video {vidx + 1}: {csv_name} not found; skipping")
            continue

        df = pd.read_csv(csv_path)
        df = df[df["quality"] >= args.min_quality]

        cameras_loaded += 1
        print(f"  Video {vidx + 1}: {camera_angle:>5.0f}° — "
              f"{len(df)} LEDs from {csv_name}")

        for _, row in df.iterrows():
            led_idx = int(row["led_index"])
            obs = {
                "x_mm": float(row["x_mm"]),
                "y_mm": float(row["y_mm"]),
                "quality": float(row["quality"]),
                "camera_angle_deg": camera_angle,
                "pixel_x": float(row["pixel_x"]),
                "pixel_y": float(row["pixel_y"]),
                "video_index": vidx,
            }
            all_observations.setdefault(led_idx, []).append(obs)
            total_loaded += 1

    if cameras_loaded == 0:
        print("\nNo Phase 3 data found. Run PostProcPh3 first.")
        return 1

    print(f"\n  Total: {total_loaded} observations across {cameras_loaded} cameras, "
          f"{len(all_observations)} unique LEDs")

    # --- Triangulate each LED ---
    results: list[dict] = []
    skipped_count = 0

    for led_idx in sorted(all_observations.keys()):
        obs_list = all_observations[led_idx]

        if len(obs_list) < args.min_observations:
            skipped_count += 1
            continue

        tri = triangulate_led(obs_list)
        if tri is None:
            skipped_count += 1
            continue

        results.append({
            "led_index": led_idx,
            **tri,
        })

    if not results:
        print("\nNo LED positions could be computed.")
        return 1

    # --- Build initial DataFrame ---
    out_df = pd.DataFrame(results)

    # Add columns for compatibility with simulator / InspectPh4
    out_df["mean_strength"] = out_df["mean_quality"]
    out_df["source"] = "observed"
    out_df["interp_gap"] = 0

    # --- Load strip LED counts for cable constraints ---
    strip_led_counts = load_strip_led_counts(project_dir)
    if strip_led_counts:
        boundaries = compute_strip_boundaries(strip_led_counts)
        total_leds = sum(strip_led_counts)
        print(f"\n  Strip LED counts:     {strip_led_counts} (total: {total_leds})")
        print(f"  Strip boundaries:     {boundaries}")
    else:
        print(f"\n  strip_led_counts.json not found in {project_dir}")
        print(f"    Cable validation disabled; interpolation uses distance-based heuristic.")

    # --- Cable-distance validation ---
    if args.cable_validate and strip_led_counts:
        out_df, cable_stats = cable_distance_validate(
            out_df,
            strip_led_counts=strip_led_counts,
            max_cable_mm=args.max_cable_mm,
            validation_factor=args.cable_validation_factor,
        )
        n_flagged = cable_stats["flagged"]
        print(f"\n  Cable-distance validation:")
        print(f"    LEDs checked:           {cable_stats['total_checked']}")
        print(f"    Flagged as outliers:    {n_flagged}")
        if n_flagged:
            flagged_df = out_df[out_df["source"] == "cable_outlier"]
            print(f"    Flagged LED indices:    "
                  f"{sorted(flagged_df['led_index'].astype(int).tolist())}")
    elif args.cable_validate:
        print(f"\n  Cable validation: skipped (no strip_led_counts.json)")

    # --- Cable-length interpolation ---
    do_single = args.interpolate_single_axis or args.interpolate_no_axis
    # With the joint solve, undetected LEDs are filled afterwards from its result.
    do_no_axis = args.interpolate_no_axis and not args.joint_solve

    if do_single or do_no_axis:
        print(f"\n  Cable-length interpolation:")
        print(f"    Fill one-axis LEDs:          {'yes' if do_single else 'no'}")
        print(f"    Fill undetected LEDs:        {'yes' if do_no_axis else 'no'}")
        print(f"    Max cable mm:                {args.max_cable_mm}")
        print(f"    Strip break factor:          {args.strip_break_factor}")
        print(f"    Max gap (indices):           {args.max_gap}")
        print(f"    Confidence penalty:          {args.interp_confidence_penalty}")

        out_df, interp_stats = interpolate_cable(
            out_df,
            interpolate_single_axis=do_single,
            interpolate_no_axis=do_no_axis,
            max_cable_mm=args.max_cable_mm,
            strip_break_factor=args.strip_break_factor,
            max_gap=args.max_gap,
            confidence_penalty=args.interp_confidence_penalty,
            strip_led_counts=strip_led_counts,
        )
        print(f"    Anchors (fully-resolved):    {interp_stats.get('anchors', 0)}")
        print(f"    Strip breaks detected:       {interp_stats.get('strip_breaks', 0)}")
        print(f"    Spans examined:              {interp_stats.get('spans_checked', 0)}")
        print(f"    One-axis coords filled:      {interp_stats.get('coords_filled', 0)}")
        if do_no_axis:
            print(f"    Undetected LEDs added:       {interp_stats.get('rows_added', 0)}")
    else:
        out_df["source"] = "observed"
        out_df["interp_gap"] = 0

    # --- Remove LEDs with impossible indices ---
    if strip_led_counts:
        total_leds = sum(strip_led_counts)
        invalid_mask = out_df["led_index"] >= total_leds
        n_invalid = int(invalid_mask.sum())
        if n_invalid:
            print(f"\n  Removed {n_invalid} LEDs with index >= {total_leds} "
                  f"(beyond physical strip range)")
            out_df = out_df[~invalid_mask].reset_index(drop=True)

    # --- Joint solve: cameras, perspective and cable limit together ---
    if args.joint_solve:
        cable_limit = args.cable_limit_mm
        if cable_limit is None:
            cable_limit = float(proj_config.get("max_led_spacing_mm", CABLE_LIMIT_MM))
        sizes = []
        for video_cfg in videos:
            size = video_frame_size(project_dir / video_cfg.get("filename", ""))
            sizes.append((size[0] * args.pixel_scale, size[1] * args.pixel_scale) if size else None)
        print(f"\n  Joint solve (cable limit {cable_limit:.0f} mm):")
        try:
            out_df, cameras, joint_stats = JointSolve.refine_map(
                out_df, all_observations, videos, sizes, strip_led_counts, cable_limit)
        except (ValueError, KeyError) as exc:
            print(f"    Skipped: {exc}")
        else:
            print(f"    LEDs solved:                 {joint_stats['leds']}")
            print(f"    Median image error:          {joint_stats['median_pixel_error']:.2f} px")
            print(f"    Sightings ignored:           {joint_stats['observations_ignored']} "
                  f"of {joint_stats['observations']}")
            print(f"    LEDs placed by cable (1 camera): {joint_stats['one_camera_leds']}")
            print(f"    LEDs with no usable sighting:    {joint_stats['rejected_leds']}")
            print(f"    Neighbour pairs over limit:  {joint_stats['pairs_over_limit']} "
                  f"of {joint_stats['pairs']}")
            print(f"    Cameras (configured -> solved):")
            camera_records = []
            for vidx, cam in sorted(cameras.items()):
                v, c = videos[vidx], JointSolve.camera_summary(cam)
                print(f"      Video {vidx + 1}: angle {float(v.get('camera_angle_deg', 0)):5.0f} -> {c['angle_deg']:5.1f} deg, "
                      f"distance {float(v['camera_distance_mm']):5.0f} -> {c['distance_mm']:5.0f} mm, "
                      f"height {float(v['camera_height_mm']):5.0f} -> {c['height_mm']:5.0f} mm")
                camera_records.append({
                    "video_index": vidx, "filename": v.get("filename", ""),
                    "csv_stem": get_csv_stem(videos, vidx), "pixel_scale": args.pixel_scale,
                    "position_mm": [round(float(x), 1) for x in cam.position],
                    "rotation_world_to_camera": [[round(float(x), 6) for x in r] for r in cam.rotation],
                    "cx": cam.cx, "cy": cam.cy, **c,
                })
            cameras_path = intermediate_dir / CAMERAS_FILENAME
            cameras_path.write_text(json.dumps({"cameras": camera_records}, indent=2), encoding="utf-8")
            print(f"    Wrote {cameras_path}")

            if args.interpolate_no_axis:
                out_df, fill_stats = interpolate_cable(
                    out_df, interpolate_single_axis=False, interpolate_no_axis=True,
                    max_cable_mm=args.max_cable_mm, strip_break_factor=args.strip_break_factor,
                    max_gap=args.max_gap, confidence_penalty=args.interp_confidence_penalty,
                    strip_led_counts=strip_led_counts,
                )
                print(f"    Undetected LEDs added:       {fill_stats.get('rows_added', 0)}")

    # --- Write output ---
    output_path.parent.mkdir(parents=True, exist_ok=True)

    column_order = [
        "led_index", "x_mm", "y_mm", "z_mm",
        "mean_residual_mm", "inliers", "outliers",
        "mean_strength", "confidence",
        "n_cameras", "axes_with_data", "condition_ratio", "mean_quality",
        "source", "interp_gap",
    ]
    out_df = out_df[[c for c in column_order if c in out_df.columns]]
    out_df = out_df.sort_values("led_index").reset_index(drop=True)
    out_df.to_csv(output_path, index=False)

    # --- Summary ---
    print(f"\n{'=' * 72}")
    print("  3D Position Summary")
    print(f"{'=' * 72}")
    print(f"  LEDs computed:      {len(out_df)}")
    if skipped_count > 0:
        print(f"  Skipped:            {skipped_count} (insufficient observations)")
    print(f"  Mean confidence:    {out_df['confidence'].mean():.3f}")

    high = len(out_df[out_df["confidence"] > 0.7])
    med = len(out_df[(out_df["confidence"] > 0.5) & (out_df["confidence"] <= 0.7)])
    low = len(out_df[out_df["confidence"] <= 0.5])
    print(f"  High confidence:    {high} (>0.7)")
    print(f"  Medium confidence:  {med} (0.5–0.7)")
    print(f"  Low confidence:     {low} (≤0.5)")

    # Camera coverage
    cam_dist = out_df["n_cameras"].value_counts().sort_index()
    for nc, count in cam_dist.items():
        print(f"  Seen by {nc} camera(s): {count} LEDs")

    axes_dist = out_df["axes_with_data"].value_counts().sort_index()
    for na, count in axes_dist.items():
        label = "both X and Y" if na == 2 else "one axis only"
        print(f"  {na} axis axes:        {count} LEDs ({label})")

    if "source" in out_df.columns:
        src_dist = out_df["source"].value_counts()
        print(f"  Observed:           {src_dist.get('observed', 0)}")
        if src_dist.get('interpolated_axis', 0):
            print(f"  Interp (1-axis):    {src_dist.get('interpolated_axis', 0)}")
        if src_dist.get('interpolated_full', 0):
            print(f"  Interp (no-axis):   {src_dist.get('interpolated_full', 0)}")

    print(f"\n  Coordinate ranges:")
    print(f"    X: {out_df['x_mm'].min():.0f} to {out_df['x_mm'].max():.0f} mm "
          f"(span: {out_df['x_mm'].max() - out_df['x_mm'].min():.0f} mm)")
    print(f"    Y: {out_df['y_mm'].min():.0f} to {out_df['y_mm'].max():.0f} mm "
          f"(span: {out_df['y_mm'].max() - out_df['y_mm'].min():.0f} mm)")
    print(f"    Z: {out_df['z_mm'].min():.0f} to {out_df['z_mm'].max():.0f} mm "
          f"(height: {out_df['z_mm'].max() - out_df['z_mm'].min():.0f} mm)")

    print(f"\n  Wrote {output_path} ({len(out_df)} LEDs)")
    print("\nParallelPh4: done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
