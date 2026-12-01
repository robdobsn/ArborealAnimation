"""PostProcPh1 for parallel binary-encoded LED identification.

Phase 1 reads the video frame-by-frame and produces a per-frame brightness
timeline CSV.  It also runs sync detection to locate cycle boundaries and
auto-detects the step rate from the sync pattern timing.

What this script does
---------------------
1. Read each frame, convert to grayscale, compute aggregate brightness
   (sum of all pixel values) and a bright-pixel count (pixels above a
   threshold).
2. Detect sync headers by finding sharp brightness transitions (edges)
   in the bright_pixels timeline — the derivative-based approach is
   robust to camera auto-exposure compensation.
3. Segment the video into complete cycles (bounded by consecutive sync
   headers).
4. Auto-detect both the step duration and total steps per cycle from the
   sync pattern — no configuration of hold time or step count is needed.
5. Write a CSV with per-frame metrics and cycle/step assignments.

Sync detection strategy
-----------------------
The sync header alternates ALL-LEDs-ON / ALL-LEDs-OFF for 3 pairs
(6 half-step transitions).  Rather than thresholding absolute brightness
(which fails because auto-exposure smears the signal), we detect *edges*
in the bright_pixels signal.  LED state changes produce large single-frame
jumps that are easy to find even when auto-exposure drifts the baseline.

Steps:
  a. Normalise the bright_pixels signal to [0, 1].
  b. Compute the frame-to-frame derivative.
  c. Find significant positive edges (LEDs ON) and negative edges (LEDs OFF).
  d. Merge multi-frame edges (rolling shutter can spread a transition over
     2 frames).
  e. Search for alternating ON-OFF-ON-OFF-ON-OFF-ON groups (7 edges =
     6 intervals) with consistent ~step-width spacing.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import cv2
import numpy as np
import pandas as pd

from common.config_loader import load_config, add_common_arguments, filter_selected_by_intensity, get_video_frame_range, get_csv_stem
from common.display_utils import DisplayConfig, scale_frame_for_display, draw_text_overlay
from methods.parallel.PostProcPh4 import load_strip_led_counts


# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------
BRIGHT_PIXEL_THRESHOLD = 40        # Grayscale value to count a pixel as "bright"
PROCESSING_SCALE = 0.25            # Scale factor for faster processing (bench video is 4K)
SMOOTHING_WINDOW = 5               # Moving-average window for brightness smoothing
MIN_FRAMES_PER_STEP = 2            # Absolute minimum camera frames per LED step


def parse_args() -> argparse.Namespace:
    config = load_config()
    parser = argparse.ArgumentParser(
        description="Parallel LED identification — Phase 1: brightness timeline and sync detection",
    )
    add_common_arguments(parser, config)

    intermediate_default = config.get("post_processing.intermediate_subdir", "intermediate")
    parser.add_argument(
        "--output-dir", type=Path, default=None,
        help=f"Directory for intermediate CSV output (default: <project>/{intermediate_default})",
    )
    parser.add_argument(
        "--processing-scale", type=float, default=PROCESSING_SCALE,
        help=f"Scale factor for frame processing (default: {PROCESSING_SCALE})",
    )
    parser.add_argument(
        "--bright-threshold", type=int, default=BRIGHT_PIXEL_THRESHOLD,
        help=f"Grayscale threshold for bright-pixel count (default: {BRIGHT_PIXEL_THRESHOLD})",
    )
    parser.add_argument(
        "--display", dest="display", action="store_true",
        help="Show the interactive viewer (default)",
    )
    parser.add_argument(
        "--no-display", dest="display", action="store_false",
        help="Disable the interactive viewer",
    )
    parser.set_defaults(display=True)
    return parser.parse_args()


# ---------------------------------------------------------------------------
# Brightness extraction
# ---------------------------------------------------------------------------

def compute_frame_brightness(
    gray: np.ndarray,
    bright_threshold: int,
    mask: Optional[np.ndarray] = None,
) -> dict:
    """Compute brightness metrics for a single grayscale frame.

    Returns dict with:
        mean_brightness  – mean pixel value (0-255)
        bright_pixels    – count of pixels above threshold
        brightness_sum   – sum of all pixel values (uint64)
        max_pixel        – maximum pixel value in the frame
    """
    if mask is not None:
        pixels = gray[mask > 0]
    else:
        pixels = gray.ravel()

    return {
        "mean_brightness": float(np.mean(pixels)) if len(pixels) > 0 else 0.0,
        "bright_pixels": int(np.count_nonzero(pixels >= bright_threshold)),
        "brightness_sum": int(np.sum(pixels, dtype=np.uint64)),
        "max_pixel": int(np.max(pixels)) if len(pixels) > 0 else 0,
    }


# ---------------------------------------------------------------------------
# Sync detection — derivative/edge-based on bright_pixels
# ---------------------------------------------------------------------------

def smooth_signal(signal: np.ndarray, window: int) -> np.ndarray:
    """Apply moving-average smoothing."""
    if window < 2 or len(signal) < window:
        return signal.copy()
    kernel = np.ones(window) / window
    return np.convolve(signal, kernel, mode="same")


def _find_edges(
    signal_norm: np.ndarray,
    pos_threshold: float = 0.10,
    neg_threshold: float = -0.10,
    merge_gap: int = 3,
) -> tuple[list[dict], list[dict]]:
    """Find significant positive and negative edges in a normalised signal.

    Returns (positive_edges, negative_edges).  Each edge is a dict with
    keys 'frame' (the frame *after* the transition), 'magnitude' (absolute
    value of the cumulative derivative at that transition).

    Multi-frame edges (rolling-shutter spread) within *merge_gap* frames
    of each other are merged into a single event at the frame of the
    largest individual jump.
    """
    deriv = np.diff(signal_norm)

    # --- Positive edges (ON transitions) ---
    pos_raw = np.where(deriv > pos_threshold)[0]
    pos_events = _merge_edge_frames(pos_raw, deriv, merge_gap)

    # --- Negative edges (OFF transitions) ---
    neg_raw = np.where(deriv < neg_threshold)[0]
    neg_events = _merge_edge_frames(neg_raw, deriv, merge_gap)

    return pos_events, neg_events


def _merge_edge_frames(
    indices: np.ndarray,
    deriv: np.ndarray,
    merge_gap: int,
) -> list[dict]:
    """Merge clusters of edge frames that are within *merge_gap* of each
    other into single events.  The representative frame is the one with the
    largest absolute derivative; the magnitude is the absolute sum of all
    derivative values in the cluster.
    """
    if len(indices) == 0:
        return []

    events: list[dict] = []
    cluster_start = 0
    for i in range(1, len(indices)):
        if indices[i] - indices[i - 1] > merge_gap:
            # Close current cluster
            cluster = indices[cluster_start:i]
            abs_derivs = np.abs(deriv[cluster])
            best = cluster[np.argmax(abs_derivs)]
            mag = float(np.sum(abs_derivs))
            events.append({"frame": int(best + 1), "magnitude": mag})
            cluster_start = i
    # Last cluster
    cluster = indices[cluster_start:]
    abs_derivs = np.abs(deriv[cluster])
    best = cluster[np.argmax(abs_derivs)]
    mag = float(np.sum(abs_derivs))
    events.append({"frame": int(best + 1), "magnitude": mag})

    return events


def detect_sync_headers(
    bright_pixels: np.ndarray,
    frame_rate: float,
    min_step_frames: int = 10,
    max_step_frames: int = 120,
    edge_threshold: float = 0.10,
) -> list[dict]:
    """Detect sync headers using derivative-based edge detection on the
    bright_pixels signal.

    The approach:
    1. Normalise bright_pixels to [0, 1].
    2. Compute derivative and find significant ON/OFF transition edges.
    3. Filter out spurious edges that are too close to stronger edges
       (rolling-shutter bounces, auto-exposure artefacts).
    4. Merge all edges into a time-ordered sequence with ON/OFF labels.
    5. Scan for groups of 7 alternating ON-OFF edges with consistent
       spacing (≈ 1 step width each), which indicates the sync pattern
       ON-OFF-ON-OFF-ON-OFF followed by the first ON of encoding.

    Returns a list of dicts describing each detected sync header.
    """
    if len(bright_pixels) < 20:
        return []

    bp = bright_pixels.astype(np.float64)
    bp_min, bp_max = bp.min(), bp.max()
    if bp_max - bp_min < 1.0:
        return []
    bp_norm = (bp - bp_min) / (bp_max - bp_min)

    # Find edges
    pos_events, neg_events = _find_edges(
        bp_norm,
        pos_threshold=edge_threshold,
        neg_threshold=-edge_threshold,
    )

    # Merge into sorted timeline with labels
    events: list[tuple[int, str, float]] = []  # (frame, type, magnitude)
    for e in pos_events:
        events.append((e["frame"], "ON", e["magnitude"]))
    for e in neg_events:
        events.append((e["frame"], "OFF", e["magnitude"]))
    events.sort(key=lambda x: x[0])

    # Filter out spurious edges: if two events are within min_step_frames
    # of each other, keep only the one with larger magnitude.  This
    # suppresses rolling-shutter bounces and auto-exposure artefacts that
    # appear immediately after a real transition.
    events = _filter_close_events(events, min_gap=min_step_frames)

    if len(events) < 7:
        return []

    # Search for sync pattern: 7 alternating events starting with ON
    # (ON-OFF-ON-OFF-ON-OFF-ON) with consistent spacing
    syncs: list[dict] = []

    for start_idx in range(len(events) - 6):
        segment = events[start_idx:start_idx + 7]
        frames = [e[0] for e in segment]
        types = [e[1] for e in segment]

        # Must be alternating ON-OFF starting with ON
        expected = ["ON", "OFF", "ON", "OFF", "ON", "OFF", "ON"]
        if types != expected:
            continue

        # Check spacings are within acceptable range
        spacings = np.diff(frames)
        if not all(min_step_frames <= s <= max_step_frames for s in spacings):
            continue

        # Check spacing consistency — CV of spacings should be low
        mean_sp = float(np.mean(spacings))
        std_sp = float(np.std(spacings))
        cv = std_sp / mean_sp if mean_sp > 0 else 999.0
        if cv > 0.30:
            continue

        # The 7 edges define 6 sync steps; average spacing is the step width
        step_frames_est = mean_sp

        # Quality: based on consistency and edge magnitudes
        magnitudes = [e[2] for e in segment]
        quality = max(0.0, 1.0 - cv) * min(1.0, np.mean(magnitudes) / 0.3)

        # Sync start = first ON edge, sync end = last OFF edge (6th event)
        sync_start = frames[0]
        sync_end = frames[5]  # The 6th event (index 5) is the last OFF

        syncs.append({
            "start_frame": sync_start,
            "end_frame": sync_end,
            "next_on_frame": frames[6],  # First ON of encoding region
            "step_frames_est": float(step_frames_est),
            "spacings": [int(s) for s in spacings],
            "quality": float(quality),
        })

    # Remove overlapping detections — keep highest quality within each window
    if len(syncs) > 1:
        syncs.sort(key=lambda s: s["quality"], reverse=True)
        filtered: list[dict] = []
        for s in syncs:
            overlap = False
            for kept in filtered:
                if abs(s["start_frame"] - kept["start_frame"]) < kept["step_frames_est"] * 8:
                    overlap = True
                    break
            if not overlap:
                filtered.append(s)
        syncs = sorted(filtered, key=lambda s: s["start_frame"])

    return syncs


def _filter_close_events(
    events: list[tuple[int, str, float]],
    min_gap: int,
) -> list[tuple[int, str, float]]:
    """Remove events that are within *min_gap* frames of a stronger event.

    Iterates through the sorted event list; whenever two consecutive events
    are closer than *min_gap*, the one with smaller magnitude is dropped.
    This suppresses rolling-shutter bounces and auto-exposure artefacts.
    """
    if len(events) <= 1:
        return list(events)

    filtered: list[tuple[int, str, float]] = [events[0]]
    for ev in events[1:]:
        prev = filtered[-1]
        gap = ev[0] - prev[0]
        if gap < min_gap:
            # Keep the stronger event
            if ev[2] > prev[2]:
                filtered[-1] = ev
            # else keep prev (already in list)
        else:
            filtered.append(ev)
    return filtered


# ---------------------------------------------------------------------------
# Cycle segmentation – uses auto-detected step rate
# ---------------------------------------------------------------------------

def expected_total_steps(total_leds: int) -> int:
    """Steps per cycle the sender emits for *total_leds* LEDs.

    Mirrors the server's parallel locate mode: 6 sync + NUM_BITS binary +
    min(7, NUM_BITS) inverted + 4 check/guard steps.
    """
    num_bits = max(1, math.ceil(math.log2(total_leds))) if total_leds > 1 else 1
    return num_bits + min(7, num_bits) + 10


def segment_cycles(
    syncs: list[dict],
    total_frames: int,
    expected_steps: int | None = None,
) -> list[dict]:
    """Segment the video into complete cycles bounded by consecutive sync
    headers.

    The step rate is computed as the global average across all sync headers
    (more robust than any single header's estimate).

    If *expected_steps* is given (known from the LED count) it is used as the
    steps per cycle, and a sync-to-sync span that is not about one cycle long
    is skipped.  The sender's step lengths are uneven, so the step width
    measured from a sync header can be a few percent out — enough to round a
    28-step cycle to 27 or 29 and shift every bit window.  Without
    *expected_steps* the count is auto-detected from
    cycle_span / global_step_frames.

    Returns list of cycle dicts.
    """
    if len(syncs) < 2:
        return []

    # Global step estimate from all sync headers
    global_step_frames = float(np.mean([s["step_frames_est"] for s in syncs]))

    cycles = []

    for i in range(len(syncs) - 1):
        this_sync = syncs[i]
        next_sync = syncs[i + 1]

        # Cycle span is sync-to-sync distance
        cycle_span = next_sync["start_frame"] - this_sync["start_frame"]

        # Auto-detect total steps using global step estimate
        measured_steps = cycle_span / global_step_frames
        total_steps = round(measured_steps)
        if expected_steps is not None:
            if abs(measured_steps - expected_steps) > 1.5:
                print(f"    Skipping sync {i}→{i + 1}: span is {measured_steps:.1f} steps, "
                      f"expected {expected_steps} (missed or false sync header?)")
                continue
            total_steps = expected_steps

        cycles.append({
            "cycle_index": i,
            "sync_start": this_sync["start_frame"],
            "sync_end": this_sync["end_frame"],
            "next_sync_start": next_sync["start_frame"],
            "total_steps": total_steps,
            "step_frames": float(cycle_span / total_steps),  # refined per-cycle
        })

    return cycles


def assign_steps(
    frame_count: int,
    cycles: list[dict],
) -> tuple[np.ndarray, np.ndarray]:
    """For each frame, assign a cycle index and step index within that cycle.

    Returns (cycle_idx_array, step_idx_array) of length frame_count.
    Values are -1 for frames not inside any cycle.
    """
    cycle_arr = np.full(frame_count, -1, dtype=np.int32)
    step_arr = np.full(frame_count, -1, dtype=np.int32)

    for cyc in cycles:
        start = cyc["sync_start"]
        end = cyc["next_sync_start"]
        step_frames = cyc["step_frames"]
        total_steps = cyc["total_steps"]
        idx = cyc["cycle_index"]

        for f in range(max(0, start), min(end, frame_count)):
            step = int((f - start) / step_frames)
            if 0 <= step < total_steps:
                cycle_arr[f] = idx
                step_arr[f] = step

    return cycle_arr, step_arr


# ---------------------------------------------------------------------------
# Mask support (optional)
# ---------------------------------------------------------------------------

def build_mask(frame_shape: tuple[int, int], polygon: list, scale: float = 1.0) -> np.ndarray:
    """Build a binary mask from a polygon. frame_shape is (height, width)."""
    if not polygon or len(polygon) < 3:
        raise ValueError("mask polygon must have at least 3 points")
    pts = np.array(polygon, dtype=float)
    if scale != 1.0:
        pts = pts * scale
    pts = np.round(pts).astype(np.int32)
    mask = np.zeros(frame_shape, dtype=np.uint8)
    cv2.fillPoly(mask, [pts], 255)
    return mask


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    args = parse_args()
    config = load_config()
    display_config = DisplayConfig(config)
    intermediate_subdir = config.get("post_processing.intermediate_subdir", "intermediate")

    project_dir = args.projects_root / args.project
    config_path = project_dir / "config.json"

    if not config_path.exists():
        print(f"ParallelPh1: config not found at {config_path}")
        return 1

    output_dir = Path(args.output_dir) if args.output_dir else project_dir / intermediate_subdir
    os.makedirs(str(output_dir), exist_ok=True)

    with config_path.open("r", encoding="utf-8") as f:
        proj_config = json.load(f)

    videos = proj_config.get("videos", [])
    if not videos:
        print("ParallelPh1: no videos in config")
        return 1

    # Steps per cycle are known when the LED count is known.
    strip_led_counts = load_strip_led_counts(project_dir)
    expected_steps: int | None = None
    if strip_led_counts and sum(strip_led_counts) > 0:
        num_leds = sum(strip_led_counts)
        expected_steps = expected_total_steps(num_leds)
        print(f"ParallelPh1: {num_leds} LEDs (strip_led_counts.json) → "
              f"{expected_steps} steps per cycle")
    else:
        print("ParallelPh1: strip_led_counts.json not found; "
              "steps per cycle will be auto-detected from the video")

    # Select videos
    if args.video:
        selected = [i - 1 for i in args.video if 1 <= i <= len(videos)]
        if not selected:
            print("ParallelPh1: no valid video indices")
            return 1
    else:
        selected = list(range(len(videos)))

    selected = filter_selected_by_intensity(videos, selected, args.intensity)
    if not selected:
        print("ParallelPh1: no videos remaining after intensity filter")
        return 1

    processing_scale = max(0.1, min(1.0, args.processing_scale))
    bright_threshold = args.bright_threshold

    for order, vidx in enumerate(selected, start=1):
        video_cfg = videos[vidx]
        filename = video_cfg.get("filename")
        if not filename:
            print(f"Video {vidx+1}: no filename; skipping")
            continue

        video_path = project_dir / filename
        label = f"[{order}/{len(selected)}] {filename}"
        print(f"\n{label}: opening video …")

        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            print(f"{label}: cannot open {video_path}; skipping")
            continue

        video_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        frame_rate = float(video_cfg.get("frame_rate") or video_fps)
        total_frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        orig_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        orig_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        proc_w = int(orig_w * processing_scale)
        proc_h = int(orig_h * processing_scale)

        # Compute frame range from optional start_time / end_time
        start_frame, end_frame = get_video_frame_range(video_cfg, frame_rate)
        effective_end = end_frame if end_frame is not None else total_frame_count
        effective_count = effective_end - start_frame

        print(f"{label}: {orig_w}x{orig_h} @ {frame_rate:.2f} fps, "
              f"{total_frame_count} frames ({total_frame_count/frame_rate:.1f}s)")
        if start_frame > 0 or end_frame is not None:
            print(f"{label}: using frames {start_frame}–{effective_end} "
                  f"({effective_count} frames, {effective_count/frame_rate:.1f}s)")
        print(f"{label}: processing at {processing_scale*100:.0f}% → {proc_w}x{proc_h}")

        # Optional mask
        mask = None
        polygon = video_cfg.get("mask_polygon")
        if polygon:
            try:
                mask = build_mask((proc_h, proc_w), polygon, scale=processing_scale)
                print(f"{label}: using mask polygon ({len(polygon)} points)")
            except ValueError as exc:
                print(f"{label}: invalid mask: {exc}; ignoring")

        # ------------------------------------------------------------------
        # Pass 1: read every frame and collect brightness metrics
        # ------------------------------------------------------------------
        records: list[dict] = []
        t0 = time.monotonic()

        window_name = "ParallelPh1" if args.display else None
        if window_name:
            cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)

        frame_idx = start_frame
        if start_frame > 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)
        while True:
            if end_frame is not None and frame_idx >= end_frame:
                break
            ret, frame = cap.read()
            if not ret:
                break

            # Downscale
            if processing_scale != 1.0:
                small = cv2.resize(frame, (proc_w, proc_h), interpolation=cv2.INTER_AREA)
            else:
                small = frame

            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            metrics = compute_frame_brightness(gray, bright_threshold, mask)

            record = {
                "frame_index": frame_idx,
                "time": frame_idx / frame_rate,
                **metrics,
            }
            records.append(record)

            # Display
            if window_name and frame_idx % 2 == 0:
                display, _ = scale_frame_for_display(small, display_config.max_window_size)
                info = [
                    f"Frame {frame_idx}/{effective_end}  "
                    f"({frame_idx/frame_rate:.2f}s)",
                    f"Mean brightness: {metrics['mean_brightness']:.1f}  "
                    f"Bright pixels: {metrics['bright_pixels']}",
                    f"Brightness sum: {metrics['brightness_sum']:,}",
                ]
                annotated = draw_text_overlay(display, info, display_config)
                cv2.imshow(window_name, annotated)
                key = cv2.waitKey(1) & 0xFF
                if key in (ord("q"), ord("Q"), 27):
                    print(f"{label}: aborted by user at frame {frame_idx}")
                    break

            frame_idx += 1
            if frame_idx % 500 == 0:
                elapsed = time.monotonic() - t0
                frames_done = frame_idx - start_frame
                fps_proc = frames_done / elapsed if elapsed > 0 else 0
                print(f"{label}: frame {frame_idx}/{effective_end} "
                      f"({fps_proc:.0f} fps processing)")

        cap.release()
        if window_name:
            cv2.destroyAllWindows()

        elapsed = time.monotonic() - t0
        print(f"{label}: read {len(records)} frames in {elapsed:.1f}s "
              f"({len(records)/elapsed:.0f} fps)")

        if not records:
            continue

        # ------------------------------------------------------------------
        # Build data frame
        # ------------------------------------------------------------------
        df = pd.DataFrame(records)
        bsum = df["brightness_sum"].values.astype(np.float64)

        # ------------------------------------------------------------------
        # Sync detection — uses bright_pixels derivative (robust to auto-exposure)
        # ------------------------------------------------------------------
        bright_pix = df["bright_pixels"].values.astype(np.float64)
        print(f"\n{label}: bright_pixels range: {bright_pix.min():.0f} – {bright_pix.max():.0f}")
        print(f"{label}: Running sync detection on bright_pixels edges …")

        syncs = detect_sync_headers(bright_pix, frame_rate)
        print(f"  Detected {len(syncs)} sync header(s)")

        for i, s in enumerate(syncs):
            t_sec = s["start_frame"] / frame_rate
            step_ms = s["step_frames_est"] / frame_rate * 1000
            print(f"    Sync {i}: frame {s['start_frame']}–{s['end_frame']} "
                  f"(t={t_sec:.2f}s), step≈{s['step_frames_est']:.1f} frames "
                  f"(≈{step_ms:.0f}ms), quality={s['quality']:.2f}, "
                  f"spacings={s['spacings']}")

        # ------------------------------------------------------------------
        # Segment into cycles
        # ------------------------------------------------------------------
        cycles = segment_cycles(syncs, len(records), expected_steps)
        print(f"  Found {len(cycles)} complete cycle(s)")

        for cyc in cycles:
            duration = (cyc["next_sync_start"] - cyc["sync_start"]) / frame_rate
            hold_ms = cyc["step_frames"] / frame_rate * 1000
            print(f"    Cycle {cyc['cycle_index']}: frames {cyc['sync_start']}–"
                  f"{cyc['next_sync_start']} ({duration:.2f}s), "
                  f"step≈{cyc['step_frames']:.2f} frames "
                  f"(≈{hold_ms:.0f}ms/step)")

        # Assign cycle/step indices to each frame
        cycle_arr, step_arr = assign_steps(len(records), cycles)
        df["cycle_index"] = cycle_arr
        df["step_index"] = step_arr

        # Add smoothed brightness_sum for reference
        smoothed_bsum = smooth_signal(bsum, SMOOTHING_WINDOW)
        df["smoothed_brightness_sum"] = smoothed_bsum

        # ------------------------------------------------------------------
        # Write CSV
        # ------------------------------------------------------------------
        csv_name = get_csv_stem(videos, vidx) + ".csv"
        csv_path = output_dir / csv_name

        column_order = [
            "frame_index", "time",
            "mean_brightness", "brightness_sum", "smoothed_brightness_sum",
            "bright_pixels", "max_pixel",
            "cycle_index", "step_index",
        ]
        df = df[[c for c in column_order if c in df.columns]]
        df.to_csv(csv_path, index=False)
        print(f"\n{label}: wrote {csv_path} ({len(df)} rows)")

        # ------------------------------------------------------------------
        # Summary
        # ------------------------------------------------------------------
        if len(cycles) > 0:
            step_durations = [c["step_frames"] for c in cycles]
            avg_step = np.mean(step_durations)
            avg_hold_ms = avg_step / frame_rate * 1000
            detected_total_steps = cycles[0]["total_steps"]
            print(f"\n{label}: SUMMARY")
            print(f"  Cycles detected:    {len(cycles)}")
            print(f"  Steps per cycle:    {detected_total_steps} (auto-detected)")
            print(f"  Avg step duration:  {avg_step:.2f} frames ({avg_hold_ms:.0f}ms)")
            print(f"  Cycle duration:     {detected_total_steps * avg_step / frame_rate:.2f}s")
            print(f"  Auto-detected rate: {avg_hold_ms:.0f}ms/step")
        else:
            print(f"\n{label}: WARNING — no complete cycles found. "
                  f"Check video content and sync detection thresholds.")

    print("\nParallelPh1: done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
