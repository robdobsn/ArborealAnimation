"""Joint solve of all LED positions and camera poses, with cable-length constraints.

The per-LED triangulation in PostProcPh4 treats every LED on its own and every
camera as a distant (orthographic) view at exactly the configured angle.  This
module solves the whole tree together ("bundle adjustment") so that three extra
facts can be used:

* **Cable length.**  LEDs ``i`` and ``j`` on the same strip can never be more
  than ``|i - j| x max_cable_mm`` apart.
* **Perspective.**  A phone a few metres from the tree sees near LEDs larger
  and further from the image centre than far ones.
* **Camera consistency.**  Each video's camera position, tilt and zoom are the
  same for every LED in that video, so they can be refined from the data
  instead of taken from hand-entered numbers.

World frame: as the rest of the pipeline.  Z is up, the tree axis is near
X = Y = 0, and a camera configured at angle θ starts at
``(d sinθ, −d cosθ, h)`` looking at the axis.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import least_squares
from scipy.optimize._numdiff import approx_derivative, group_columns
from scipy.sparse import diags, lil_matrix
from scipy.sparse.linalg import spsolve
from scipy.spatial.transform import Rotation

PIXEL_SIGMA = 1.5          # Expected pixel noise of a good observation (processing-scale pixels)
ROBUST_PIXELS = 4.0        # Observations further out than this are progressively ignored
CABLE_SIGMA_MM = 10.0      # How hard the cable limit is enforced
SPRING_SIGMA_MM = 400.0    # Weak pull between neighbours; places LEDs the cameras leave undetermined
MAX_CONSTRAINT_GAP = 20    # Constrain observed LEDs up to this many indices apart
CAMERA_POSITION_PRIOR_MM = 5000.0  # Loose tie to the configured camera positions; only pins down what the images cannot
CAMERA_ROTATION_PRIOR_RAD = 0.5    # ...and turn this far from looking at the tree axis
CAMERA_FOCAL_PRIOR = 0.5           # ...and change zoom by this fraction
MEAN_DISTANCE_PRIOR_MM = 10.0      # The average camera distance is held: images cannot give overall size
CAMERA_HEIGHT_PRIOR_MM = 300.0     # Camera heights stay near the configured ones; this keeps the tree upright
N_POSE_PARAMS = 6


@dataclass(frozen=True)
class Camera:
    """Pinhole camera: x right, y down, z forward; principal point fixed."""
    position: np.ndarray       # world position (mm)
    rotation: np.ndarray       # 3×3 world → camera
    focal: float               # pixels
    cx: float
    cy: float

    def project(self, P: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Return (pixel_x, pixel_y, depth_mm) for world points (N×3)."""
        pc = (P - self.position) @ self.rotation.T
        z = np.maximum(pc[:, 2], 100.0)
        return self.cx + self.focal * pc[:, 0] / z, self.cy + self.focal * pc[:, 1] / z, z

    def perturbed(self, pose: np.ndarray, dlog_focal: float = 0.0) -> "Camera":
        """Apply pose parameters [dpos(3) mm, drot(3) rad] and a zoom change."""
        return Camera(self.position + pose[:3], Rotation.from_rotvec(pose[3:6]).as_matrix() @ self.rotation,
                      float(self.focal * np.exp(dlog_focal)), self.cx, self.cy)

    def with_focal(self, focal: float) -> "Camera":
        """Change zoom, moving along the view direction so the tree stays the same size in the image."""
        fwd = self.rotation[2]
        depth = float(-self.position @ fwd)          # distance to the tree axis plane
        return Camera(self.position - fwd * depth * (focal / self.focal - 1.0), self.rotation,
                      float(focal), self.cx, self.cy)


def look_at_camera(angle_deg: float, distance_mm: float, height_mm: float, target_height_mm: float,
                   focal: float, cx: float, cy: float) -> Camera:
    """Camera at the configured angle and distance, looking at the tree axis."""
    th = np.deg2rad(angle_deg)
    pos = np.array([distance_mm * np.sin(th), -distance_mm * np.cos(th), height_mm])
    fwd = np.array([0.0, 0.0, target_height_mm]) - pos
    fwd /= np.linalg.norm(fwd)
    right = np.cross(fwd, [0.0, 0.0, 1.0])
    right /= np.linalg.norm(right)
    down = np.cross(fwd, right)
    return Camera(pos, np.vstack([right, down, fwd]), float(focal), float(cx), float(cy))


def initial_camera(pixel_x, pixel_y, angle_deg, distance_mm, height_mm, lowest_mm, highest_mm,
                   image_size: tuple[float, float]) -> Camera:
    """Starting camera from the project config and the spread of LEDs in the image."""
    py = np.asarray(pixel_y, float)
    target = 0.5 * (lowest_mm + highest_mm)
    px_per_mm = (np.percentile(py, 99) - np.percentile(py, 1)) / (highest_mm - lowest_mm)
    return look_at_camera(angle_deg, distance_mm, height_mm, target,
                          px_per_mm * np.hypot(distance_mm, target - height_mm),
                          image_size[0] / 2.0, image_size[1] / 2.0)


def _soften(r: np.ndarray, c: float) -> np.ndarray:
    """Pseudo-Huber: quadratic near zero, linear beyond *c*."""
    return np.sign(r) * c * np.sqrt(2.0 * (np.sqrt(1.0 + (r / c) ** 2) - 1.0))


def _discount(r: np.ndarray, c: float) -> np.ndarray:
    """Cauchy: like :func:`_soften` near zero, but gross errors stop pulling at all."""
    return np.sign(r) * c * np.sqrt(np.log1p((r / c) ** 2))


def _minimise(fun, x0: np.ndarray, sparsity, max_iterations: int, tolerance: float = 1e-10):
    """Levenberg–Marquardt on a sparse least-squares problem.

    Each step solves the full sparse normal equations, which converges far
    faster on this problem than scipy's iterative trust-region solver.
    Returns (x, iterations, converged).
    """
    sparsity = sparsity.tocsc()
    structure = (sparsity, group_columns(sparsity))
    x = np.asarray(x0, float).copy()
    r = fun(x)
    cost = float(r @ r)
    damping = 1e-3
    for iteration in range(1, max_iterations + 1):
        J = approx_derivative(fun, x, f0=r, sparsity=structure).tocsc()
        gradient = J.T @ r
        H = (J.T @ J).tocsc()
        diagonal = H.diagonal() + 1e-12
        while True:
            step = spsolve(H + diags(damping * diagonal), -gradient)
            x_new = x + step
            r_new = fun(x_new)
            cost_new = float(r_new @ r_new)
            if np.isfinite(cost_new) and cost_new < cost:
                break
            damping *= 4.0
            if damping > 1e12:
                return x, iteration, True
        gain = cost - cost_new
        x, r, cost = x_new, r_new, cost_new
        damping = max(damping / 3.0, 1e-9)
        if gain <= tolerance * cost:
            return x, iteration, True
    return x, max_iterations, False


def resect(camera: Camera, P: np.ndarray, px: np.ndarray, py: np.ndarray, fit_focal: bool = True) -> Camera:
    """Refine one camera against known 3D points (points held fixed)."""
    def res(p):
        x, y, _ = camera.perturbed(p[:6], p[6] if fit_focal else 0.0).project(P)
        return _soften(np.concatenate([x - px, y - py]) / PIXEL_SIGMA, ROBUST_PIXELS / PIXEL_SIGMA)
    scale = [100, 100, 100, 0.02, 0.02, 0.02, 0.02][:7 if fit_focal else 6]
    fit = least_squares(res, np.zeros(len(scale)), x_scale=scale)
    return camera.perturbed(fit.x[:6], fit.x[6] if fit_focal else 0.0)


def cable_pairs(led_indices: np.ndarray, strip_led_counts: list[int], max_gap: int = MAX_CONSTRAINT_GAP):
    """Pairs (row_a, row_b, index_gap) of consecutive present LEDs on one strip."""
    starts = np.concatenate([[0], np.cumsum(strip_led_counts)])
    strip = np.searchsorted(starts, led_indices, side="right")
    order = np.argsort(led_indices)
    pairs = []
    for a, b in zip(order, order[1:]):
        gap = int(led_indices[b] - led_indices[a])
        if strip[a] == strip[b] and 0 < gap <= max_gap:
            pairs.append((int(a), int(b), gap))
    return pairs


def solve(
    led_indices: np.ndarray,
    init_positions: np.ndarray,
    obs_led_row: np.ndarray,
    obs_cam: np.ndarray,
    obs_px: np.ndarray,
    obs_py: np.ndarray,
    obs_weight: np.ndarray,
    cameras: list[Camera],
    strip_led_counts: list[int] | None,
    max_cable_mm: float,
    use_cable: bool = True,
    refine_cameras: bool = True,
    shared_focal: bool = True,
    max_iterations: int = 100,
    prior_positions: np.ndarray | None = None,
    discount_outliers: bool = False,
) -> tuple[np.ndarray, list[Camera], dict]:
    """Solve LED positions (N×3) and, optionally, the camera poses.

    *obs_led_row* indexes into *led_indices* / *init_positions*.
    *prior_positions* (cameras × 3) are where the cameras are believed to be;
    by default, where they start.  With *discount_outliers*, sightings that are
    far out stop influencing the result (use once the starting point is good).
    Returns (positions, cameras, stats).
    """
    n, nc = len(led_indices), len(cameras)
    start_positions = np.array([c.position for c in cameras])
    believed = start_positions if prior_positions is None else np.asarray(prior_positions, float)
    prior_offset = start_positions - believed
    believed_distance = float(np.linalg.norm(believed[:, :2], axis=1).mean())
    obs_led_row = np.asarray(obs_led_row, dtype=int)
    obs_cam = np.asarray(obs_cam, dtype=int)
    pairs = cable_pairs(np.asarray(led_indices), strip_led_counts) if strip_led_counts else []
    pa = np.array([p[0] for p in pairs], dtype=int)
    pb = np.array([p[1] for p in pairs], dtype=int)
    pgap = np.array([p[2] for p in pairs], dtype=float)
    n_obs, n_pairs = len(obs_led_row), len(pairs)
    w_o = np.sqrt(np.clip(obs_weight, 0.1, 1.0)) / PIXEL_SIGMA
    cam_sel = [np.flatnonzero(obs_cam == c) for c in range(nc)]
    prior = np.array([CAMERA_POSITION_PRIOR_MM] * 2 + [CAMERA_HEIGHT_PRIOR_MM] + [CAMERA_ROTATION_PRIOR_RAD] * 3)
    n_pose = nc * N_POSE_PARAMS
    n_focal = 1 if shared_focal else nc      # one phone, one zoom setting: one focal length
    focal_of = np.zeros(nc, dtype=int) if shared_focal else np.arange(nc)

    robust = _discount if discount_outliers else _soften

    def cams_at(x):
        if not refine_cameras:
            return cameras
        pose = x[3 * n:3 * n + n_pose].reshape(nc, N_POSE_PARAMS)
        dfocal = x[3 * n + n_pose:]
        return [c.perturbed(p, dfocal[focal_of[i]]) for i, (c, p) in enumerate(zip(cameras, pose))]

    def residuals(x):
        P = x[:3 * n].reshape(n, 3)
        rx, ry = np.empty(n_obs), np.empty(n_obs)
        for c, sel in zip(cams_at(x), cam_sel):
            u, v, _ = c.project(P[obs_led_row[sel]])
            rx[sel], ry[sel] = u - obs_px[sel], v - obs_py[sel]
        out = [robust(rx * w_o, ROBUST_PIXELS / PIXEL_SIGMA), robust(ry * w_o, ROBUST_PIXELS / PIXEL_SIGMA)]
        if n_pairs:
            d = P[pb] - P[pa]
            if use_cable:
                dist = np.sqrt((d ** 2).sum(axis=1) + 1e-9)
                out.append(np.maximum(0.0, dist - max_cable_mm * pgap) / CABLE_SIGMA_MM)
            out.append((d / (SPRING_SIGMA_MM * np.sqrt(pgap))[:, None]).ravel())
        if refine_cameras:
            pose = x[3 * n:3 * n + n_pose].reshape(nc, N_POSE_PARAMS).copy()
            distance = np.linalg.norm(start_positions[:, :2] + pose[:, :2], axis=1).mean()
            pose[:, :3] += prior_offset
            out.append((pose / prior).ravel())
            out.append(np.array([(distance - believed_distance) / MEAN_DISTANCE_PRIOR_MM]))
            out.append(x[3 * n + n_pose:] / CAMERA_FOCAL_PRIOR)
        return np.concatenate(out)

    x0 = np.asarray(init_positions, float).ravel()
    if refine_cameras:
        x0 = np.concatenate([x0, np.zeros(n_pose + n_focal)])
    S = lil_matrix((len(residuals(x0)), len(x0)), dtype=np.int8)
    row = 0
    for _ in range(2):  # pixel_x rows then pixel_y rows
        for i in range(n_obs):
            S[row + i, 3 * obs_led_row[i]:3 * obs_led_row[i] + 3] = 1
            if refine_cameras:
                c0 = 3 * n + N_POSE_PARAMS * obs_cam[i]
                S[row + i, c0:c0 + N_POSE_PARAMS] = 1
                S[row + i, 3 * n + n_pose + focal_of[obs_cam[i]]] = 1
        row += n_obs
    if n_pairs:
        if use_cable:
            for i in range(n_pairs):
                S[row + i, 3 * pa[i]:3 * pa[i] + 3] = 1
                S[row + i, 3 * pb[i]:3 * pb[i] + 3] = 1
            row += n_pairs
        for i in range(n_pairs):
            for a in range(3):
                S[row + 3 * i + a, 3 * pa[i] + a] = 1
                S[row + 3 * i + a, 3 * pb[i] + a] = 1
        row += 3 * n_pairs
    if refine_cameras:
        for i in range(n_pose + n_focal):
            S[row + i, 3 * n + i] = 1
        for c in range(nc):
            S[row + n_pose + n_focal, 3 * n + N_POSE_PARAMS * c:3 * n + N_POSE_PARAMS * c + 2] = 1

    x, iterations, converged = _minimise(residuals, x0, S, max_iterations)
    P = x[:3 * n].reshape(n, 3).copy()
    cams_out = list(cams_at(x))

    pixel_error = np.zeros(n_obs)
    for c, sel in zip(cams_out, cam_sel):
        u, v, _ = c.project(P[obs_led_row[sel]])
        pixel_error[sel] = np.hypot(u - obs_px[sel], v - obs_py[sel])
    over = 0
    if n_pairs:
        dist = np.linalg.norm(P[pb] - P[pa], axis=1)
        over = int((dist > max_cable_mm * pgap + 3 * CABLE_SIGMA_MM).sum())
    stats = {
        "leds": n, "observations": n_obs, "pairs": n_pairs, "pairs_over_limit": over,
        "median_pixel_error": float(np.median(pixel_error)) if n_obs else 0.0,
        "observations_ignored": int((pixel_error > 3 * ROBUST_PIXELS).sum()),
        "iterations": iterations, "converged": converged,
        "pixel_error": pixel_error,
    }
    return P, cams_out, stats


def rescale(P: np.ndarray, cameras: list[Camera], lowest_mm: float, highest_mm: float) -> tuple[np.ndarray, list[Camera], float]:
    """Scale and lift the whole scene so the LEDs span the measured heights.

    Camera images cannot tell a small tree close up from a big one further
    away, so the overall size has to come from a measurement.
    """
    z_lo, z_hi = np.percentile(P[:, 2], [0.5, 99.5])
    a = (highest_mm - lowest_mm) / (z_hi - z_lo)
    shift = np.array([0.0, 0.0, lowest_mm - a * z_lo])
    cams = [Camera(a * c.position + shift, c.rotation, c.focal, c.cx, c.cy) for c in cameras]
    return a * P + shift, cams, float(a)


def solve_tree(
    led_indices: np.ndarray,
    init_positions: np.ndarray,
    obs_led_row: np.ndarray,
    obs_cam: np.ndarray,
    obs_px: np.ndarray,
    obs_py: np.ndarray,
    obs_weight: np.ndarray,
    nominal_cameras: list[Camera],
    strip_led_counts: list[int] | None,
    max_cable_mm: float,
    lowest_mm: float,
    highest_mm: float,
    use_cable: bool = True,
    shared_focal: bool = True,
) -> tuple[np.ndarray, list[Camera], dict]:
    """Full solve: cameras and shape first, then size, then the cable limit.

    1. Fit each camera to the starting map, then solve cameras and LEDs together.
    2. Scale the result so the LEDs span *lowest_mm* … *highest_mm*.
    3. With the cameras now fixed, re-solve the LEDs with the cable limit on.
    """
    obs_led_row = np.asarray(obs_led_row, dtype=int)
    obs_cam = np.asarray(obs_cam, dtype=int)
    P0 = np.asarray(init_positions, float)
    cams = list(nominal_cameras)
    if shared_focal:
        f = float(np.median([c.focal for c in cams]))
        cams = [c.with_focal(f) for c in cams]
    cams = [resect(c, P0[obs_led_row[obs_cam == i]], obs_px[obs_cam == i], obs_py[obs_cam == i], fit_focal=False)
            for i, c in enumerate(cams)]
    nominal = np.array([c.position for c in nominal_cameras])
    P, cams, s1 = solve(led_indices, P0, obs_led_row, obs_cam, obs_px, obs_py, obs_weight, cams, strip_led_counts,
                        max_cable_mm, use_cable=False, refine_cameras=True, shared_focal=shared_focal,
                        prior_positions=nominal)
    P, cams, scale = rescale(P, cams, lowest_mm, highest_mm)
    P, cams, s2 = solve(led_indices, P, obs_led_row, obs_cam, obs_px, obs_py, obs_weight, cams, strip_led_counts,
                        max_cable_mm, use_cable=use_cable, refine_cameras=False, discount_outliers=True)
    s2.update(scale_applied=scale, camera_stage_converged=s1["converged"], camera_stage_iterations=s1["iterations"])
    return P, cams, s2


def camera_summary(camera: Camera) -> dict:
    """Bearing (same convention as ``camera_angle_deg``), distance and height of a camera."""
    x, y, z = camera.position
    return {
        "angle_deg": round(float(np.degrees(np.arctan2(x, -y)) % 360.0), 1),
        "distance_mm": round(float(np.hypot(x, y)), 0),
        "height_mm": round(float(z), 0),
        "focal_px": round(camera.focal, 1),
    }


def refine_map(
    out_df,
    observations: dict[int, list[dict]],
    videos: list[dict],
    image_sizes: list[tuple[float, float] | None],
    strip_led_counts: list[int] | None,
    max_cable_mm: float,
):
    """Re-solve the positions in a Phase 4 table with :func:`solve_tree`.

    *observations* maps led_index → list of dicts with ``pixel_x``, ``pixel_y``,
    ``quality`` and ``video_index``.  *image_sizes* gives each video's
    (width, height) at the scale the pixels are in, or None if unknown.

    Returns (updated table, {video_index: Camera}, stats).  Raises ValueError
    if there is too little data to solve.
    """
    df = out_df.sort_values("led_index").reset_index(drop=True)
    leds = df["led_index"].to_numpy(dtype=int)
    row_of = {int(l): i for i, l in enumerate(leds)}
    rows = [(row_of[led], o["video_index"], o["pixel_x"], o["pixel_y"], o["quality"])
            for led, obs in observations.items() if led in row_of for o in obs]
    if len(rows) < 20:
        raise ValueError("too few observations for a joint solve")
    obs = np.array(rows, dtype=float)
    used_videos = sorted({int(v) for v in obs[:, 1]})
    if len(used_videos) < 2:
        raise ValueError("a joint solve needs at least two camera positions")
    cam_of = {v: i for i, v in enumerate(used_videos)}
    obs_row = obs[:, 0].astype(int)
    obs_cam = np.array([cam_of[int(v)] for v in obs[:, 1]])
    seen = np.zeros(len(leds), dtype=bool)
    seen[obs_row] = True

    nominal = []
    for v in used_videos:
        cfg, sel = videos[v], obs_cam == cam_of[v]
        size = image_sizes[v]
        if size is None:  # video not available: take the middle of what was seen
            size = (obs[sel, 2].min() + obs[sel, 2].max(), obs[sel, 3].min() + obs[sel, 3].max())
        nominal.append(initial_camera(
            obs[sel, 2], obs[sel, 3], float(cfg.get("camera_angle_deg", 0)),
            float(cfg["camera_distance_mm"]), float(cfg["camera_height_mm"]),
            float(cfg["lowest_led_height_mm"]), float(cfg["highest_led_height_mm"]), size))
    lowest = min(float(videos[v]["lowest_led_height_mm"]) for v in used_videos)
    highest = max(float(videos[v]["highest_led_height_mm"]) for v in used_videos)

    P0 = df.loc[seen, ["x_mm", "y_mm", "z_mm"]].to_numpy(float)
    compact = np.cumsum(seen) - 1            # table row → row among the LEDs that were seen
    P, cams, stats = solve_tree(leds[seen], P0, compact[obs_row], obs_cam, obs[:, 2], obs[:, 3], obs[:, 4],
                                nominal, strip_led_counts, max_cable_mm, lowest, highest)

    err_px = stats.pop("pixel_error")
    depth = np.empty(len(obs))
    for i, c in enumerate(cams):
        sel = obs_cam == i
        depth[sel] = c.project(P[compact[obs_row[sel]]])[2]
    err_mm = err_px * depth / np.array([c.focal for c in cams])[obs_cam]
    ignored = err_px > 3 * ROBUST_PIXELS

    df.loc[seen, ["x_mm", "y_mm", "z_mm"]] = np.round(P, 1)
    for r in np.flatnonzero(seen):
        sel = obs_row == r
        good = sel & ~ignored
        n_good = len(set(obs_cam[good]))
        df.at[r, "inliers"] = int(good.sum())
        df.at[r, "outliers"] = int((sel & ignored).sum())
        df.at[r, "mean_residual_mm"] = round(float(err_mm[good].mean()), 2) if good.any() else 0.0
        df.at[r, "axes_with_data"] = 2
        if n_good >= 2:
            df.at[r, "source"], df.at[r, "interp_gap"] = "observed", 0
        elif n_good == 1:
            df.at[r, "source"] = "interpolated_axis"     # depth along the camera's line of sight is from the cable
        else:
            df.at[r, "source"] = "cable_outlier"         # every sighting disagreed with the cable and the other LEDs
            df.at[r, "confidence"] = round(float(df.at[r, "confidence"]) * 0.5, 4)
    stats["one_camera_leds"] = int((df.loc[seen, "source"] == "interpolated_axis").sum())
    stats["rejected_leds"] = int((df.loc[seen, "source"] == "cable_outlier").sum())
    return df, {v: cams[i] for v, i in cam_of.items()}, stats
