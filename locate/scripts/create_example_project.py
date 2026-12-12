"""Create an example project by extracting single-cycle clips from a source project.

Reads a source project's config.json and Phase 1 intermediate CSVs, then for
each video entry extracts one complete parallel-locate cycle at 50% resolution.
The output is a self-contained example project under projects/example/ with
short, git-friendly video clips.

Usage:
    uv run python -m scripts.create_example_project tree
    uv run python -m scripts.create_example_project tree --output-name example
    uv run python -m scripts.create_example_project tree --scale 0.5
    uv run python -m scripts.create_example_project tree --strip-counts 460,290,550,270
    uv run python -m scripts.create_example_project tree --codec x264 --crf 23

The source videos are only read.  The output folder must not already hold
clips, so build into a new name and swap it in once it has been checked.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2
import numpy as np
import pandas as pd

from common.config_loader import (
    load_config,
    add_common_arguments,
    get_csv_stem,
    get_video_frame_range,
)

PROCESSING_SCALE = 0.5
# Padding frames before/after the cycle to include for context
CYCLE_PADDING_FRAMES = 10


def parse_args() -> argparse.Namespace:
    config = load_config()
    parser = argparse.ArgumentParser(
        description="Create an example project by extracting single-cycle clips",
    )
    add_common_arguments(parser, config, include_video=False)
    parser.add_argument(
        "--output-name",
        type=str,
        default="example",
        help="Name of the output project folder (default: example)",
    )
    parser.add_argument(
        "--scale",
        type=float,
        default=PROCESSING_SCALE,
        help=f"Video scale factor (default: {PROCESSING_SCALE})",
    )
    parser.add_argument(
        "--codec",
        type=str,
        default="mp4v",
        help="Codec for output videos: x264 for H.264 through ffmpeg (much smaller), "
             "or an OpenCV FourCC such as mp4v (default: mp4v)",
    )
    parser.add_argument(
        "--crf",
        type=int,
        default=23,
        help="H.264 quality for --codec x264, lower is better and bigger (default: 23)",
    )
    parser.add_argument(
        "--ffmpeg",
        type=str,
        default=None,
        help="Path to ffmpeg for --codec x264 (default: ffmpeg on the PATH)",
    )
    parser.add_argument(
        "--strip-counts",
        type=str,
        default=None,
        help="LED counts per strip when the videos were recorded, e.g. 460,290,550,270 "
             "(default: copy the source project's strip_led_counts.json, which may have "
             "changed since the recordings if LEDs were cut out)",
    )
    return parser.parse_args()


def find_best_cycle(ph1_df: pd.DataFrame, start_frame: int, end_frame: int | None) -> dict | None:
    """Find the best complete cycle within the given frame range.

    Picks the cycle whose sync ON-frames have the highest median bright_pixels,
    as a proxy for good LED visibility / camera exposure.

    Returns a dict with cycle_index, first_frame, last_frame, clip_end_frame,
    num_steps.  ``clip_end_frame`` extends into the next cycle's sync header
    so that PostProcPh1 can detect two consecutive sync headers and bound a
    complete cycle.
    """
    cycles = sorted(c for c in ph1_df["cycle_index"].unique() if c >= 0)
    if not cycles:
        return None

    best = None
    best_score = -1.0

    for ci in cycles:
        cdf = ph1_df[ph1_df["cycle_index"] == ci]
        f_min = int(cdf["frame_index"].min())
        f_max = int(cdf["frame_index"].max())

        # Skip cycles outside the requested frame range
        if f_min < start_frame:
            continue
        if end_frame is not None and f_max > end_frame:
            continue

        # Score: median bright_pixels during sync ON steps (steps 0, 2, 4)
        sync_on = cdf[cdf["step_index"].isin([0, 2, 4])]
        if sync_on.empty:
            score = float(cdf["bright_pixels"].median())
        else:
            score = float(sync_on["bright_pixels"].median())

        if score > best_score:
            best_score = score
            best = {
                "cycle_index": int(ci),
                "first_frame": f_min,
                "last_frame": f_max,
                "num_steps": len(cdf["step_index"].unique()),
            }

    if best is None:
        return best

    # ---- Extend clip to include the next cycle's sync header ----
    # PostProcPh1.segment_cycles() requires two consecutive sync headers to
    # define a complete cycle.  The extracted clip must therefore contain the
    # sync pattern from the NEXT cycle as well.
    ci = best["cycle_index"]
    next_cycles = [c for c in cycles if c > ci]

    if next_cycles:
        next_cdf = ph1_df[ph1_df["cycle_index"] == next_cycles[0]]
        # The sync header is 7 edges spanning steps 0-6.  Include through
        # step 6 of the next cycle so detect_sync_headers sees all 7 edges.
        next_sync = next_cdf[next_cdf["step_index"] <= 6]
        if not next_sync.empty:
            best["clip_end_frame"] = int(next_sync["frame_index"].max())
        else:
            # Fallback: estimate from step width
            step_frames_est = (best["last_frame"] - best["first_frame"]) / max(1, best["num_steps"])
            best["clip_end_frame"] = best["last_frame"] + int(step_frames_est * 8)
    else:
        # No next cycle in the data — estimate sync header span
        step_frames_est = (best["last_frame"] - best["first_frame"]) / max(1, best["num_steps"])
        best["clip_end_frame"] = best["last_frame"] + int(step_frames_est * 8)

    return best


class FfmpegWriter:
    """Writes BGR frames to an H.264 MP4 by piping them to ffmpeg."""

    def __init__(self, ffmpeg: str, path: Path, fps: float, size: tuple[int, int], crf: int) -> None:
        w, h = size
        self.proc = subprocess.Popen(
            [ffmpeg, "-v", "error", "-y",
             "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", f"{fps}", "-i", "-",
             "-c:v", "libx264", "-preset", "slow", "-crf", str(crf), "-pix_fmt", "yuv420p",
             "-movflags", "+faststart", str(path)],
            stdin=subprocess.PIPE,
        )

    def isOpened(self) -> bool:  # noqa: N802 - matches cv2.VideoWriter
        return self.proc.poll() is None

    def write(self, frame: np.ndarray) -> None:
        self.proc.stdin.write(frame.tobytes())

    def release(self) -> None:
        self.proc.stdin.close()
        self.proc.wait()


def extract_cycle_clip(
    video_path: Path,
    output_path: Path,
    first_frame: int,
    last_frame: int,
    scale: float,
    codec: str,
    crf: int = 23,
    ffmpeg: str | None = None,
) -> bool:
    """Extract frames [first_frame, last_frame] from video at given scale.

    Returns True on success.
    """
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        print(f"  ERROR: cannot open {video_path}")
        return False

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    orig_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    orig_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

    out_w = int(orig_w * scale)
    out_h = int(orig_h * scale)

    # Apply padding but clamp to video bounds
    f_start = max(0, first_frame - CYCLE_PADDING_FRAMES)
    f_end = min(total_frames - 1, last_frame + CYCLE_PADDING_FRAMES)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    if codec == "x264":
        writer = FfmpegWriter(ffmpeg or "ffmpeg", output_path, fps, (out_w, out_h), crf)
    else:
        writer = cv2.VideoWriter(str(output_path), cv2.VideoWriter_fourcc(*codec), fps, (out_w, out_h))
    if not writer.isOpened():
        print(f"  ERROR: cannot create output video {output_path}")
        cap.release()
        return False

    cap.set(cv2.CAP_PROP_POS_FRAMES, f_start)
    written = 0
    for frame_idx in range(f_start, f_end + 1):
        ret, frame = cap.read()
        if not ret:
            break
        if scale != 1.0:
            frame = cv2.resize(frame, (out_w, out_h), interpolation=cv2.INTER_AREA)
        writer.write(frame)
        written += 1

    writer.release()
    cap.release()

    duration_s = written / fps
    size_kb = output_path.stat().st_size / 1024
    print(f"  Wrote {written} frames ({duration_s:.1f}s) at {out_w}x{out_h} -> "
          f"{output_path.name} ({size_kb:.0f} KB)")
    return True


def main() -> int:
    args = parse_args()
    config = load_config()
    intermediate_subdir = config.get("post_processing.intermediate_subdir", "intermediate")

    source_dir = args.projects_root / args.project
    source_config_path = source_dir / "config.json"

    if not source_config_path.exists():
        print(f"ERROR: config not found at {source_config_path}")
        return 1

    with source_config_path.open("r", encoding="utf-8") as f:
        source_config = json.load(f)

    videos = source_config.get("videos", [])
    if not videos:
        print("ERROR: no videos in source config")
        return 1

    intermediate_dir = source_dir / intermediate_subdir
    if not intermediate_dir.exists():
        print(f"ERROR: intermediate directory not found: {intermediate_dir}")
        print("Run PostProcPh1 on the source project first.")
        return 1

    ffmpeg = args.ffmpeg or shutil.which("ffmpeg")
    if args.codec == "x264" and not ffmpeg:
        print("ERROR: --codec x264 needs ffmpeg; install it or give --ffmpeg")
        return 1

    output_dir = args.projects_root / args.output_name
    output_video_dir = output_dir / "videos"
    if output_video_dir.exists() and any(output_video_dir.iterdir()):
        print(f"ERROR: {output_video_dir} already has files; use a new --output-name")
        return 1

    print(f"Source project:  {args.project} ({len(videos)} video entries)")
    print(f"Output project:  {args.output_name}")
    print(f"Scale:           {args.scale}")
    print()

    new_videos = []
    scale = max(0.1, min(1.0, args.scale))

    for vidx in range(len(videos)):
        video_cfg = videos[vidx]
        filename = video_cfg.get("filename", "")
        csv_stem = get_csv_stem(videos, vidx)
        angle = video_cfg.get("camera_angle_deg", 0)
        intensity = video_cfg.get("intensity_percent", "?")

        print(f"[{vidx + 1}/{len(videos)}] {filename} ({angle}°, {intensity}%)")

        # Load Ph1 CSV
        ph1_path = intermediate_dir / (csv_stem + ".csv")
        if not ph1_path.exists():
            print(f"  WARNING: Phase 1 CSV not found: {ph1_path}; skipping")
            continue

        ph1_df = pd.read_csv(ph1_path)
        fps_est = 30.0  # Will be refined from video
        start_frame, end_frame = get_video_frame_range(video_cfg, fps_est)

        # Find the best cycle
        cycle = find_best_cycle(ph1_df, start_frame, end_frame)
        if cycle is None:
            print(f"  WARNING: no complete cycle found; skipping")
            continue

        print(f"  Best cycle: {cycle['cycle_index']} "
              f"(frames {cycle['first_frame']}–{cycle['last_frame']}, "
              f"{cycle['num_steps']} steps, "
              f"clip end {cycle['clip_end_frame']})")

        # Build output filename
        out_video_name = csv_stem + ".mp4"
        out_video_path = output_video_dir / out_video_name

        # Extract the clip — use clip_end_frame (extends into next cycle's
        # sync header) so PostProcPh1 can detect two consecutive sync headers
        video_path = source_dir / filename
        if not video_path.exists():
            print(f"  WARNING: video file not found: {video_path}; skipping")
            continue

        ok = extract_cycle_clip(
            video_path, out_video_path,
            cycle["first_frame"], cycle["clip_end_frame"],
            scale, args.codec, args.crf, ffmpeg,
        )
        if not ok:
            continue

        # Build config entry — no start_time/end_time since clip is trimmed
        new_entry = {
            "filename": f"videos/{out_video_name}",
            "camera_height_mm": video_cfg.get("camera_height_mm"),
            "camera_distance_mm": video_cfg.get("camera_distance_mm"),
            "camera_angle_deg": video_cfg.get("camera_angle_deg"),
            "lowest_led_height_mm": video_cfg.get("lowest_led_height_mm"),
            "highest_led_height_mm": video_cfg.get("highest_led_height_mm"),
            "led_span_mm": video_cfg.get("led_span_mm"),
        }
        # Include intensity_percent if present
        if "intensity_percent" in video_cfg:
            new_entry["intensity_percent"] = video_cfg["intensity_percent"]

        new_videos.append(new_entry)

    if not new_videos:
        print("\nERROR: no videos were extracted")
        return 1

    # Write example config.json
    output_config = {
        "project": {
            "description": f"Example project (extracted from {args.project})",
        },
        "videos": new_videos,
    }

    # Copy over settings the later phases use
    for key in ("num_leds", "max_led_spacing_mm"):
        if key in source_config:
            output_config[key] = source_config[key]

    output_config_path = output_dir / "config.json"
    output_dir.mkdir(parents=True, exist_ok=True)
    with output_config_path.open("w", encoding="utf-8") as f:
        json.dump(output_config, f, indent=4)
        f.write("\n")

    # LED counts at the time of recording: given, or copied from the source
    if args.strip_counts:
        counts = [int(c) for c in args.strip_counts.split(",")]
        (output_dir / "strip_led_counts.json").write_text(json.dumps(counts))
        print(f"\nWrote strip_led_counts.json {counts}")
    strip_counts_src = source_dir / "strip_led_counts.json"
    if not strip_counts_src.exists():
        # Also check in videos subfolder (some projects store it there)
        strip_counts_src = source_dir / "videos" / "strip_led_counts.json"
    if not args.strip_counts and strip_counts_src.exists():
        strip_counts_dst = output_dir / "strip_led_counts.json"
        shutil.copy2(strip_counts_src, strip_counts_dst)
        print(f"\nCopied strip_led_counts.json")

    # Copy locate_intensities.json if it exists
    intensities_src = source_dir / "locate_intensities.json"
    if not intensities_src.exists():
        intensities_src = source_dir / "videos" / "locate_intensities.json"
    if intensities_src.exists():
        intensities_dst = output_dir / "locate_intensities.json"
        shutil.copy2(intensities_src, intensities_dst)
        print(f"Copied locate_intensities.json")

    print(f"\nExample project created: {output_dir}")
    print(f"  Config:  {output_config_path}")
    print(f"  Videos:  {len(new_videos)} clips in {output_video_dir}")
    total_size = sum(f.stat().st_size for f in output_video_dir.iterdir() if f.is_file())
    print(f"  Total video size: {total_size / 1024:.0f} KB ({total_size / 1024 / 1024:.1f} MB)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
