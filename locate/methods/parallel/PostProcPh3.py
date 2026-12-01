"""PostProcPh3 for parallel binary-encoded LED identification.

Phase 3 aggregates the per-cycle decodings from Phase 2 into a single
confident result per LED per camera angle:

1. Pool anchor decodings from all cycles.
2. Spatially cluster anchors that fall within a few pixels (same physical LED).
3. Majority-vote the LED index within each cluster.
4. Compute quality metrics: agreement ratio, centroid precision, parity rate.
5. Convert pixel coordinates to millimetre estimates using camera geometry.
6. Write a voted 2D positions CSV for Phase 4 triangulation.

Usage:
    python -m methods.parallel.PostProcPh3 parallelTree1
    python -m methods.parallel.PostProcPh3 parallelTree1 --video 1
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np
import pandas as pd

from common.config_loader import load_config, add_common_arguments, filter_selected_by_intensity, get_csv_stem


# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------
CLUSTER_MERGE_RADIUS = 8.0        # Pixels (at Ph2 processing scale): sightings of one LED index this close are one LED
POSITION_CONFLICT_RADIUS = 2.0    # Two different LED indices this close cannot both be right; the better one is kept
MIN_QUALITY_INPUT = 0.15          # Minimum Ph2 quality to include in voting
# A detection that fails either self-check is discarded before voting.  On the
# example project, 1% of detections passing both checks were more than 1 m from
# where the other cameras put that LED, against 10% of those failing parity and
# 16% of those passing parity with conflicting inverted bits (parity cannot see
# an even number of wrong bits).  With several cycles per video an LED is still
# located if it decodes cleanly in any one of them.
MAX_UNCERTAIN_BITS = 0            # Discard detections with more than this many inverted-bit conflicts
REQUIRE_PARITY = True             # Discard detections whose parity check failed
MIN_AGREEMENT_RATIO = 0.2         # Below this → rejected
ACCEPTED_AGREEMENT = 0.6          # At or above this → accepted; between this and MIN → marginal


def parse_args() -> argparse.Namespace:
    config = load_config()
    parser = argparse.ArgumentParser(
        description="Parallel LED identification — Phase 3: cross-cycle voting",
    )
    add_common_arguments(parser, config)

    intermediate_default = config.get("post_processing.intermediate_subdir", "intermediate")
    parser.add_argument(
        "--intermediate-dir", type=Path, default=None,
        help=f"Directory containing Phase 2 CSV (default: <project>/{intermediate_default})",
    )
    parser.add_argument(
        "--merge-radius", type=float, default=CLUSTER_MERGE_RADIUS,
        help=f"Pixel radius for spatial clustering across cycles (default: {CLUSTER_MERGE_RADIUS})",
    )
    parser.add_argument(
        "--min-quality", type=float, default=MIN_QUALITY_INPUT,
        help=f"Minimum Phase 2 quality to include (default: {MIN_QUALITY_INPUT})",
    )
    parser.add_argument(
        "--max-uncertain-bits", type=int, default=MAX_UNCERTAIN_BITS,
        help=f"Maximum uncertain (conflicting inverted) bits allowed (default: {MAX_UNCERTAIN_BITS})",
    )
    parser.add_argument(
        "--require-parity", action=argparse.BooleanOptionalAction, default=REQUIRE_PARITY,
        help="Discard detections whose parity check failed "
             f"(default: {'enabled' if REQUIRE_PARITY else 'disabled'})",
    )
    return parser.parse_args()


# ---------------------------------------------------------------------------
# Input filter
# ---------------------------------------------------------------------------

def filter_decodings(
    df: pd.DataFrame,
    min_quality: float = MIN_QUALITY_INPUT,
    max_uncertain_bits: int = MAX_UNCERTAIN_BITS,
    require_parity: bool = REQUIRE_PARITY,
) -> pd.DataFrame:
    """Return the Phase 2 detections that are allowed to vote."""
    keep = (
        df["in_range"].astype(bool)
        & (df["quality"] >= min_quality)
        & (df["uncertain_bits"] <= max_uncertain_bits)
    )
    if require_parity:
        keep &= df["parity_ok"].astype(bool)
    return df[keep].copy()


# ---------------------------------------------------------------------------
# Spatial clustering  (BFS connected-components)
# ---------------------------------------------------------------------------

def cluster_decodings(
    decodings: list[dict],
    merge_radius: float,
) -> list[list[dict]]:
    """Cluster decodings by spatial proximity using BFS connected-components.

    All decodings within *merge_radius* pixels of each other are grouped into
    the same cluster.  Returns a list of clusters (each a list of dicts).
    """
    n = len(decodings)
    if n == 0:
        return []

    positions = np.array([(d["pixel_x"], d["pixel_y"]) for d in decodings])
    used = np.zeros(n, dtype=bool)
    clusters: list[list[dict]] = []
    radius_sq = merge_radius * merge_radius

    for i in range(n):
        if used[i]:
            continue
        used[i] = True
        cluster_indices = [i]
        queue = [i]

        while queue:
            current = queue.pop(0)
            cx, cy = positions[current]

            dx = positions[:, 0] - cx
            dy = positions[:, 1] - cy
            dist_sq = dx * dx + dy * dy

            nearby = np.where((dist_sq <= radius_sq) & ~used)[0]
            for j in nearby:
                used[j] = True
                cluster_indices.append(int(j))
                queue.append(int(j))

        clusters.append([decodings[idx] for idx in cluster_indices])

    return clusters


def group_decodings(decodings: list[dict], merge_radius: float) -> list[list[dict]]:
    """Group decodings that are the same LED: same index, same place.

    Grouping is by LED index first.  (Grouping by position first, as this
    used to, chains closely spaced LEDs into one group, and the vote then
    keeps only one of them.)  One index seen in two places — a reflection, or
    a mis-read — gives two groups; the caller keeps the better one.
    """
    by_index: dict[int, list[dict]] = {}
    for d in decodings:
        by_index.setdefault(int(d["led_index"]), []).append(d)
    groups: list[list[dict]] = []
    for same_index in by_index.values():
        groups.extend(cluster_decodings(same_index, merge_radius))
    return groups


def drop_position_conflicts(voted: list[dict], radius: float) -> tuple[list[dict], int]:
    """Where two different LED indices are voted at the same spot, keep the better."""
    if len(voted) < 2:
        return voted, 0
    order = sorted(range(len(voted)), key=lambda i: -voted[i]["quality"])
    pos = np.array([(v["pixel_x"], v["pixel_y"]) for v in voted])
    kept: list[int] = []
    for i in order:
        if kept:
            d = np.hypot(*(pos[kept] - pos[i]).T)
            if d.min() <= radius:
                continue
        kept.append(i)
    kept.sort()
    return [voted[i] for i in kept], len(voted) - len(kept)


# ---------------------------------------------------------------------------
# Voting
# ---------------------------------------------------------------------------

def vote_cluster(cluster: list[dict], n_cycles: int | None = None) -> dict | None:
    """Vote on the LED index of a group and compute its quality metrics.

    With *n_cycles* (the number of cycles decoded in the video) agreement is
    the fraction of those cycles in which the LED was seen here; without it,
    the fraction of the group's decodings that agree (the older behaviour).
    """
    if not cluster:
        return None

    # Count LED index votes
    index_counter = Counter(d["led_index"] for d in cluster)
    voted_index, agree_count = index_counter.most_common(1)[0]
    total_count = len(cluster)
    agreement_ratio = agree_count / total_count

    # Decodings that agreed on the majority index
    agreeing = [d for d in cluster if d["led_index"] == voted_index]

    # Position: median of agreeing decodings for robustness
    pixel_x = float(np.median([d["pixel_x"] for d in agreeing]))
    pixel_y = float(np.median([d["pixel_y"] for d in agreeing]))

    # Centroid spread
    if len(agreeing) >= 2:
        x_std = float(np.std([d["pixel_x"] for d in agreeing]))
        y_std = float(np.std([d["pixel_y"] for d in agreeing]))
        centroid_spread = float(np.sqrt(x_std ** 2 + y_std ** 2))
    else:
        centroid_spread = 0.0

    # Quality metrics from agreeing decodings
    mean_quality = float(np.mean([d["quality"] for d in agreeing]))
    mean_confidence = float(np.mean([d["mean_confidence"] for d in agreeing]))
    mean_inv_confidence = float(np.mean([d["mean_inv_confidence"] for d in agreeing]))

    # Parity rate (fraction parity OK among agreeing)
    parity_ok_count = sum(1 for d in agreeing if d["parity_ok"])
    parity_rate = parity_ok_count / len(agreeing)

    # Cycle counts
    cycles_total = len(set(d["cycle_index"] for d in cluster))
    cycles_agree = len(set(d["cycle_index"] for d in agreeing))
    if n_cycles:
        cycles_total = n_cycles
        agreement_ratio = min(1.0, cycles_agree / n_cycles)

    # Uncertain bits mean
    uncertain_per_obs = float(np.mean([d["uncertain_bits"] for d in agreeing]))

    # Category
    if agreement_ratio >= ACCEPTED_AGREEMENT:
        category = "accepted"
    elif agreement_ratio >= MIN_AGREEMENT_RATIO:
        category = "marginal"
    else:
        category = "rejected"

    # Composite voted quality score
    voted_quality = (
        0.40 * agreement_ratio
        + 0.30 * mean_quality
        + 0.20 * parity_rate
        + 0.10 * max(0.0, 1.0 - centroid_spread / 5.0)
    )
    voted_quality = max(0.0, min(1.0, voted_quality))

    return {
        "led_index": int(voted_index),
        "pixel_x": round(pixel_x, 3),
        "pixel_y": round(pixel_y, 3),
        "quality": round(voted_quality, 4),
        "cycles_agree": cycles_agree,
        "cycles_total": cycles_total,
        "agreement_ratio": round(agreement_ratio, 4),
        "mean_ph2_quality": round(mean_quality, 4),
        "mean_confidence": round(mean_confidence, 4),
        "mean_inv_confidence": round(mean_inv_confidence, 4),
        "parity_rate": round(parity_rate, 4),
        "centroid_spread": round(centroid_spread, 3),
        "observations": total_count,
        "uncertain_per_obs": round(uncertain_per_obs, 2),
        "category": category,
    }


# ---------------------------------------------------------------------------
# Pixel → millimetre conversion
# ---------------------------------------------------------------------------

def convert_pixels_to_mm(
    df: pd.DataFrame,
    lowest_led_height_mm: float,
    highest_led_height_mm: float,
) -> pd.DataFrame:
    """Convert pixel coordinates to millimetre estimates.

    * **y_mm** — vertical height mapped from pixel_y range to
      ``[lowest_led_height_mm, highest_led_height_mm]``.
    * **x_mm** — horizontal offset from image centre, using the same
      mm-per-pixel ratio (square-pixel assumption).
    """
    df = df.copy()

    min_py = df["pixel_y"].min()
    max_py = df["pixel_y"].max()
    py_range = max_py - min_py

    if py_range > 0:
        height_span = highest_led_height_mm - lowest_led_height_mm

        # Pixel Y increases downward → higher pixel_y = lower height
        y_frac = (df["pixel_y"] - min_py) / py_range
        df["y_mm"] = highest_led_height_mm - y_frac * height_span

        # Horizontal: same mm/pixel (square-pixel assumption)
        mm_per_pixel = height_span / py_range
        center_px = (df["pixel_x"].min() + df["pixel_x"].max()) / 2.0
        df["x_mm"] = (df["pixel_x"] - center_px) * mm_per_pixel
    else:
        # Edge case: all LEDs at same pixel_y
        df["y_mm"] = (highest_led_height_mm + lowest_led_height_mm) / 2.0
        df["x_mm"] = 0.0

    df["x_mm"] = df["x_mm"].round(1)
    df["y_mm"] = df["y_mm"].round(1)
    return df


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    args = parse_args()
    config = load_config()
    intermediate_subdir = config.get("post_processing.intermediate_subdir", "intermediate")

    project_dir = args.projects_root / args.project
    config_path = project_dir / "config.json"

    if not config_path.exists():
        print(f"ParallelPh3: config not found at {config_path}")
        return 1

    intermediate_dir = (
        Path(args.intermediate_dir) if args.intermediate_dir
        else project_dir / intermediate_subdir
    )
    if not intermediate_dir.exists():
        print(f"ParallelPh3: intermediate directory not found: {intermediate_dir}")
        print("Run PostProcPh2 first.")
        return 1

    with config_path.open("r", encoding="utf-8") as f:
        proj_config = json.load(f)

    videos = proj_config.get("videos", [])
    if not videos:
        print("ParallelPh3: no videos in config")
        return 1

    # Select videos
    if args.video:
        selected = [i - 1 for i in args.video if 1 <= i <= len(videos)]
        if not selected:
            print("ParallelPh3: no valid video indices")
            return 1
    else:
        selected = list(range(len(videos)))

    selected = filter_selected_by_intensity(videos, selected, args.intensity)
    if not selected:
        print("ParallelPh3: no videos remaining after intensity filter")
        return 1

    merge_radius = args.merge_radius
    min_quality = args.min_quality
    max_uncertain_bits = args.max_uncertain_bits
    require_parity = args.require_parity

    # Load strip LED counts for index-range filtering
    from methods.parallel.PostProcPh4 import load_strip_led_counts
    strip_led_counts = load_strip_led_counts(project_dir)
    total_leds = sum(strip_led_counts) if strip_led_counts else None
    if total_leds is not None:
        print(f"  Strip LED counts: {strip_led_counts} (total: {total_leds})")
        print(f"  LED indices >= {total_leds} will be removed")

    for order, vidx in enumerate(selected, start=1):
        video_cfg = videos[vidx]
        filename = video_cfg.get("filename")
        if not filename:
            print(f"Video {vidx + 1}: no filename; skipping")
            continue

        label = f"[{order}/{len(selected)}] {filename}"
        print(f"\n{'=' * 72}")
        print(f"  {label}")
        print(f"{'=' * 72}")

        # --- Load Phase 2 CSV ---
        csv_stem = get_csv_stem(videos, vidx)
        ph2_csv_name = csv_stem + "_ph2.csv"
        ph2_csv_path = intermediate_dir / ph2_csv_name
        if not ph2_csv_path.exists():
            print(f"{label}: Phase 2 CSV not found: {ph2_csv_path}")
            print(f"{label}: Run PostProcPh2 first; skipping.")
            continue

        df = pd.read_csv(ph2_csv_path, dtype={"direct_bits": str, "inverted_bits": str})
        print(f"{label}: loaded Phase 2 CSV ({len(df)} rows)")

        # --- Filter ---
        df_filtered = filter_decodings(df, min_quality, max_uncertain_bits, require_parity)
        n_filtered = len(df) - len(df_filtered)
        if n_filtered > 0:
            print(f"{label}: filtered {n_filtered} rows "
                  f"(out of range, quality < {min_quality}, "
                  f"uncertain_bits > {max_uncertain_bits}"
                  f"{', or parity failed' if require_parity else ''})")
        n_cycles = df_filtered["cycle_index"].nunique()
        print(f"{label}: {len(df_filtered)} decodings from {n_cycles} cycles")

        if len(df_filtered) == 0:
            print(f"{label}: no valid decodings; skipping.")
            continue

        # --- Spatial clustering ---
        t0 = time.monotonic()
        decodings = df_filtered.to_dict("records")
        clusters = group_decodings(decodings, merge_radius)
        n_cycles = len(set(d["cycle_index"] for d in decodings))
        t_cluster = time.monotonic() - t0
        print(f"{label}: {len(clusters)} groups of same index and place ({t_cluster:.1f}s)")

        # --- Voting ---
        voted_results: list[dict] = []
        rejected_count = 0
        for cluster in clusters:
            result = vote_cluster(cluster, n_cycles)
            if result is None:
                continue
            if result["category"] == "rejected":
                rejected_count += 1
                continue
            voted_results.append(result)

        print(f"{label}: {len(voted_results)} voted LEDs "
              f"({rejected_count} groups rejected, seen in < {MIN_AGREEMENT_RATIO:.0%} of {n_cycles} cycles)")
        voted_results, n_conflicts = drop_position_conflicts(voted_results, POSITION_CONFLICT_RADIUS)
        if n_conflicts:
            print(f"{label}: dropped {n_conflicts} LEDs voted at the same spot as a better one")

        if not voted_results:
            print(f"{label}: no results after voting; skipping.")
            continue

        # --- Deduplicate: keep best cluster per led_index ---
        voted_df = pd.DataFrame(voted_results)
        before_dedup = len(voted_df)
        voted_df = voted_df.sort_values("quality", ascending=False)
        voted_df = voted_df.drop_duplicates(subset="led_index", keep="first")
        voted_df = voted_df.sort_values("led_index").reset_index(drop=True)

        n_dedup = before_dedup - len(voted_df)
        if n_dedup > 0:
            print(f"{label}: deduplicated {n_dedup} duplicate LED indices")

        # --- Remove LED indices beyond physical strip range ---
        if total_leds is not None:
            invalid_mask = voted_df["led_index"] >= total_leds
            n_invalid = int(invalid_mask.sum())
            if n_invalid > 0:
                print(f"{label}: removed {n_invalid} LEDs with index >= {total_leds}")
                voted_df = voted_df[~invalid_mask].reset_index(drop=True)

        # --- Convert pixel → mm ---
        lowest_mm = float(video_cfg.get("lowest_led_height_mm", 0))
        highest_mm = float(video_cfg.get("highest_led_height_mm", 3000))
        voted_df = convert_pixels_to_mm(voted_df, lowest_mm, highest_mm)

        # --- Category summary ---
        accepted = int((voted_df["category"] == "accepted").sum())
        marginal = int((voted_df["category"] == "marginal").sum())
        print(f"{label}: {accepted} accepted, {marginal} marginal")

        # --- Write CSV ---
        column_order = [
            "led_index", "pixel_x", "pixel_y", "x_mm", "y_mm",
            "quality", "cycles_agree", "cycles_total", "agreement_ratio",
            "mean_ph2_quality", "mean_confidence", "mean_inv_confidence",
            "parity_rate", "centroid_spread", "observations",
            "uncertain_per_obs", "category",
        ]
        voted_df = voted_df[[c for c in column_order if c in voted_df.columns]]

        csv_out_name = csv_stem + "_ph3_led_positions_2d_voted.csv"
        csv_out_path = intermediate_dir / csv_out_name
        voted_df.to_csv(csv_out_path, index=False)
        print(f"\n{label}: wrote {csv_out_path} ({len(voted_df)} LEDs)")

        # --- Summary ---
        print(f"\n{label}: SUMMARY")
        print(f"  Input decodings:    {len(df_filtered)}")
        print(f"  Spatial clusters:   {len(clusters)}")
        print(f"  Voted LEDs:         {len(voted_df)}")
        print(f"  Accepted:           {accepted}")
        print(f"  Marginal:           {marginal}")
        print(f"  Mean quality:       {voted_df['quality'].mean():.3f}")
        print(f"  Mean agreement:     {voted_df['agreement_ratio'].mean():.3f}")
        print(f"  Mean parity rate:   {voted_df['parity_rate'].mean():.3f}")
        print(f"  Centroid spread:    median={voted_df['centroid_spread'].median():.2f}px, "
              f"max={voted_df['centroid_spread'].max():.2f}px")

        if "x_mm" in voted_df.columns:
            print(f"  X range:            {voted_df['x_mm'].min():.0f} to "
                  f"{voted_df['x_mm'].max():.0f} mm")
            print(f"  Y range (height):   {voted_df['y_mm'].min():.0f} to "
                  f"{voted_df['y_mm'].max():.0f} mm")

    print("\nParallelPh3: done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
