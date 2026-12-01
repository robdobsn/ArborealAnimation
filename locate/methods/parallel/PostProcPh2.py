"""PostProcPh2 for parallel binary-encoded LED identification.

Phase 2 re-reads the video using the cycle/step map from Phase 1 and finds
which LED is where, once per cycle.

The default method (``--method pixel``, see PixelDecode.py) decodes the flash
code at every pixel of the full-resolution frame and groups pixels that
decode to the same LED.  The older method (``--method anchor``) is:

1. Extract anchor positions from the ALL-ON sync frames (steps 0, 2, 4).
2. Build a background reference from the ALL-OFF frames (steps 1, 3, 5).
3. For each encoding step, sample brightness at each anchor position.
4. Threshold bits, decode LED index, cross-check inverted bits, verify parity.
5. Write a per-cycle decoded CSV containing anchor positions, decoded LED
   indices, confidence scores, and quality flags.

The script auto-detects NUM_BITS from the total_steps found in the Phase 1 CSV.

Usage:
    python -m methods.parallel.PostProcPh2 parallelTree1
    python -m methods.parallel.PostProcPh2 parallelTree1 --video 1 --no-display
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

from common.config_loader import load_config, add_common_arguments, filter_selected_by_intensity, get_csv_stem
from common.display_utils import DisplayConfig, scale_frame_for_display, draw_text_overlay
from methods.parallel.PostProcPh4 import load_strip_led_counts
from methods.parallel import PixelDecode


# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------
PROCESSING_SCALE = 0.5             # Scale of the pixel coordinates written out (and of anchor detection)
DECODE_SCALE = 1.0                 # Scale at which the per-pixel method reads the video
ANCHOR_BRIGHT_THRESHOLD = 50       # Grayscale threshold for anchor blob detection
MIN_BLOB_AREA = 4                  # Minimum blob area in pixels (at processing scale)
MAX_BLOB_AREA = 2000               # Maximum blob area in pixels
STEP_EDGE_TRIM = 0.20              # Fraction of step frames to discard at edges
ANCHOR_MERGE_RADIUS = 5.0          # Pixels: merge anchors within this distance
BIT_THRESHOLD_FRACTION = 0.35      # Brightness fraction for bit = 1 decision
ANCHOR_SAMPLE_RADIUS = 3           # Pixel radius to average brightness around anchor
MIN_REF_BRIGHTNESS = 5.0           # Anchors below this are likely noise (barely visible)


def parse_args() -> argparse.Namespace:
    config = load_config()
    parser = argparse.ArgumentParser(
        description="Parallel LED identification — Phase 2: anchor extraction and binary decoding",
    )
    add_common_arguments(parser, config)

    intermediate_default = config.get("post_processing.intermediate_subdir", "intermediate")
    parser.add_argument(
        "--intermediate-dir", type=Path, default=None,
        help=f"Directory containing Phase 1 CSV (default: <project>/{intermediate_default})",
    )
    parser.add_argument(
        "--processing-scale", type=float, default=PROCESSING_SCALE,
        help=f"Scale factor for frame processing (default: {PROCESSING_SCALE})",
    )
    parser.add_argument(
        "--method", choices=("pixel", "anchor"), default="pixel",
        help="pixel: decode every pixel and group by LED (default); anchor: find blobs, then decode each blob",
    )
    parser.add_argument(
        "--max-cycles", type=int, default=None,
        help="Decode at most this many cycles per video, spread evenly through it (default: all)",
    )
    parser.add_argument(
        "--decode-scale", type=float, default=DECODE_SCALE,
        help=f"Scale at which the pixel method reads the video (default: {DECODE_SCALE})",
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
# Cycle structure helpers
# ---------------------------------------------------------------------------

def derive_bit_structure(total_steps: int) -> dict:
    """Derive NUM_BITS and NUM_INVERTED from total steps per cycle.

    total_steps = NUM_BITS + NUM_INVERTED + 10
    NUM_INVERTED = min(7, NUM_BITS)

    For NUM_BITS >= 7:  total = NUM_BITS + 7 + 10  →  NUM_BITS = total - 17
    For NUM_BITS < 7:   total = 2*NUM_BITS + 10    →  NUM_BITS = (total - 10) / 2
    """
    # Try NUM_BITS >= 7 first (most common case)
    nb = total_steps - 17
    if nb >= 7:
        return {
            "num_bits": nb,
            "num_inverted": 7,
            "total_steps": total_steps,
            "sync_steps": 6,
            "binary_start": 6,
            "binary_end": 6 + nb,          # exclusive
            "inverted_start": 6 + nb,
            "inverted_end": 6 + nb + 7,    # exclusive
            "parity_step": 6 + nb + 7,
            "end_on_step": 6 + nb + 8,
            "end_off_step": 6 + nb + 9,
            "guard_step": total_steps - 1,
        }
    # NUM_BITS < 7
    if (total_steps - 10) % 2 != 0:
        raise ValueError(f"Cannot determine bit structure from total_steps={total_steps}")
    nb = (total_steps - 10) // 2
    ni = nb
    return {
        "num_bits": nb,
        "num_inverted": ni,
        "total_steps": total_steps,
        "sync_steps": 6,
        "binary_start": 6,
        "binary_end": 6 + nb,
        "inverted_start": 6 + nb,
        "inverted_end": 6 + nb + ni,
        "parity_step": 6 + nb + ni,
        "end_on_step": 6 + nb + ni + 1,
        "end_off_step": 6 + nb + ni + 2,
        "guard_step": total_steps - 1,
    }


# ---------------------------------------------------------------------------
# Frame-range helpers
# ---------------------------------------------------------------------------

def get_step_frame_range(cycle: dict, step: int) -> tuple[int, int]:
    """Return (start_frame, end_frame) for a given step within a cycle."""
    sync_start = cycle["sync_start"]
    step_frames = cycle["step_frames"]
    f_start = int(round(sync_start + step * step_frames))
    f_end = int(round(sync_start + (step + 1) * step_frames))
    return f_start, f_end


def get_clean_frame_range(cycle: dict, step: int, trim: float = STEP_EDGE_TRIM) -> tuple[int, int]:
    """Return the trimmed (clean) frame range for a step, discarding edge artefacts."""
    f_start, f_end = get_step_frame_range(cycle, step)
    span = f_end - f_start
    margin = max(1, int(span * trim))
    return f_start + margin, f_end - margin


# ---------------------------------------------------------------------------
# Video frame reading
# ---------------------------------------------------------------------------

def read_specific_frames(
    cap: cv2.VideoCapture,
    frame_indices: list[int],
    processing_scale: float,
) -> dict[int, np.ndarray]:
    """Read specific frames from a video capture, returning grayscale images.

    Returns dict mapping frame_index → grayscale numpy array at processing_scale.
    """
    result = {}
    sorted_indices = sorted(set(frame_indices))
    if not sorted_indices:
        return result

    current_pos = int(cap.get(cv2.CAP_PROP_POS_FRAMES))

    for target_frame in sorted_indices:
        if target_frame != current_pos:
            cap.set(cv2.CAP_PROP_POS_FRAMES, target_frame)
        ret, frame = cap.read()
        if not ret:
            continue
        if processing_scale != 1.0:
            w = int(frame.shape[1] * processing_scale)
            h = int(frame.shape[0] * processing_scale)
            frame = cv2.resize(frame, (w, h), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        result[target_frame] = gray
        current_pos = target_frame + 1

    return result


def read_step_frames(
    cap: cv2.VideoCapture,
    cycle: dict,
    step: int,
    processing_scale: float,
    trim: float = STEP_EDGE_TRIM,
    use_clean: bool = True,
) -> list[np.ndarray]:
    """Read all (clean) frames for a given step, returning list of grayscale images."""
    if use_clean:
        f_start, f_end = get_clean_frame_range(cycle, step, trim)
    else:
        f_start, f_end = get_step_frame_range(cycle, step)
    indices = list(range(f_start, f_end))
    frames_dict = read_specific_frames(cap, indices, processing_scale)
    return [frames_dict[i] for i in indices if i in frames_dict]


# ---------------------------------------------------------------------------
# Anchor detection
# ---------------------------------------------------------------------------

def detect_blobs(
    gray: np.ndarray,
    threshold: int,
    min_area: int = MIN_BLOB_AREA,
    max_area: int = MAX_BLOB_AREA,
    mask: Optional[np.ndarray] = None,
) -> list[dict]:
    """Detect bright blobs in a grayscale frame using thresholding + connected components.

    Returns list of dicts with keys: cx, cy, area, mean_brightness, bbox.
    """
    if mask is not None:
        gray = cv2.bitwise_and(gray, gray, mask=mask)

    _, binary = cv2.threshold(gray, threshold, 255, cv2.THRESH_BINARY)

    # Connected components
    num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(
        binary, connectivity=8
    )

    blobs = []
    for i in range(1, num_labels):  # Skip background (label 0)
        area = stats[i, cv2.CC_STAT_AREA]
        if area < min_area or area > max_area:
            continue

        cx, cy = centroids[i]
        # Compute mean brightness within this blob
        blob_mask = (labels == i)
        mean_bright = float(np.mean(gray[blob_mask]))

        blobs.append({
            "cx": float(cx),
            "cy": float(cy),
            "area": int(area),
            "mean_brightness": mean_bright,
            "bbox": (
                int(stats[i, cv2.CC_STAT_LEFT]),
                int(stats[i, cv2.CC_STAT_TOP]),
                int(stats[i, cv2.CC_STAT_WIDTH]),
                int(stats[i, cv2.CC_STAT_HEIGHT]),
            ),
        })

    return blobs


def merge_blob_lists(
    blob_lists: list[list[dict]],
    merge_radius: float = ANCHOR_MERGE_RADIUS,
) -> list[dict]:
    """Merge blob detections from multiple frames into consolidated anchors.

    Blobs within merge_radius pixels across frames are considered the same LED.
    Their centroids are averaged for sub-pixel accuracy.
    """
    if not blob_lists:
        return []

    # Collect all detections with frame index
    all_detections: list[tuple[float, float, float, float, int]] = []
    for frame_idx, blobs in enumerate(blob_lists):
        for b in blobs:
            all_detections.append((b["cx"], b["cy"], b["mean_brightness"], b["area"], frame_idx))

    if not all_detections:
        return []

    # Greedy clustering
    used = [False] * len(all_detections)
    anchors: list[dict] = []

    for i in range(len(all_detections)):
        if used[i]:
            continue
        used[i] = True
        cluster = [all_detections[i]]
        cx_i, cy_i = all_detections[i][0], all_detections[i][1]

        for j in range(i + 1, len(all_detections)):
            if used[j]:
                continue
            cx_j, cy_j = all_detections[j][0], all_detections[j][1]
            dist = math.hypot(cx_j - cx_i, cy_j - cy_i)
            if dist <= merge_radius:
                used[j] = True
                cluster.append(all_detections[j])

        # Average centroid and brightness
        avg_cx = np.mean([c[0] for c in cluster])
        avg_cy = np.mean([c[1] for c in cluster])
        avg_bright = np.mean([c[2] for c in cluster])
        max_area = max(c[3] for c in cluster)
        n_frames = len(set(c[4] for c in cluster))

        anchors.append({
            "anchor_id": len(anchors),
            "cx": float(avg_cx),
            "cy": float(avg_cy),
            "ref_brightness": float(avg_bright),
            "area": int(max_area),
            "detections": len(cluster),
            "frames_detected": n_frames,
        })

    return anchors


def extract_anchors(
    cap: cv2.VideoCapture,
    cycle: dict,
    processing_scale: float,
    bright_threshold: int = ANCHOR_BRIGHT_THRESHOLD,
    mask: Optional[np.ndarray] = None,
) -> tuple[list[dict], np.ndarray]:
    """Extract anchor positions from sync ALL-ON frames (steps 0, 2, 4).

    Also computes a background image from ALL-OFF frames (steps 1, 3, 5).

    Returns:
        anchors: List of anchor dicts
        background: Average background grayscale image
    """
    on_steps = [0, 2, 4]
    off_steps = [1, 3, 5]

    # Read ALL-ON frames
    on_blob_lists = []
    on_images = []
    for step in on_steps:
        frames = read_step_frames(cap, cycle, step, processing_scale, use_clean=True)
        if not frames:
            # Fall back to full range if clean range is empty
            frames = read_step_frames(cap, cycle, step, processing_scale, use_clean=False)
        if frames:
            # Use median frame for robustness
            median_frame = np.median(np.stack(frames), axis=0).astype(np.uint8)
            on_images.append(median_frame)
            blobs = detect_blobs(median_frame, bright_threshold, mask=mask)
            on_blob_lists.append(blobs)

    # Read ALL-OFF frames for background
    off_images = []
    for step in off_steps:
        frames = read_step_frames(cap, cycle, step, processing_scale, use_clean=True)
        if not frames:
            frames = read_step_frames(cap, cycle, step, processing_scale, use_clean=False)
        if frames:
            median_frame = np.median(np.stack(frames), axis=0).astype(np.uint8)
            off_images.append(median_frame)

    background = np.median(np.stack(off_images), axis=0).astype(np.uint8) if off_images else None

    # Merge blobs across ON frames
    anchors = merge_blob_lists(on_blob_lists)

    # Refine anchor reference brightness using background-subtracted ON images
    if background is not None and on_images:
        avg_on = np.mean(np.stack(on_images).astype(np.float32), axis=0)
        bg_float = background.astype(np.float32)
        diff = np.clip(avg_on - bg_float, 0, 255)
        for anchor in anchors:
            brightness = _sample_brightness_at(
                diff, anchor["cx"], anchor["cy"], ANCHOR_SAMPLE_RADIUS
            )
            anchor["ref_brightness_bgsub"] = float(brightness)

    return anchors, background


# ---------------------------------------------------------------------------
# Brightness sampling
# ---------------------------------------------------------------------------

def _sample_brightness_at(
    gray: np.ndarray,
    cx: float,
    cy: float,
    radius: int = ANCHOR_SAMPLE_RADIUS,
) -> float:
    """Sample average brightness around (cx, cy) in a grayscale image."""
    h, w = gray.shape[:2]
    x0 = max(0, int(round(cx)) - radius)
    x1 = min(w, int(round(cx)) + radius + 1)
    y0 = max(0, int(round(cy)) - radius)
    y1 = min(h, int(round(cy)) + radius + 1)

    patch = gray[y0:y1, x0:x1]
    if patch.size == 0:
        return 0.0
    return float(np.mean(patch))


def sample_step_brightness(
    cap: cv2.VideoCapture,
    cycle: dict,
    step: int,
    anchors: list[dict],
    background: Optional[np.ndarray],
    processing_scale: float,
) -> list[float]:
    """Sample brightness at each anchor position for a given step.

    Returns list of brightness values (background-subtracted if available),
    one per anchor.
    """
    frames = read_step_frames(cap, cycle, step, processing_scale, use_clean=True)
    if not frames:
        frames = read_step_frames(cap, cycle, step, processing_scale, use_clean=False)
    if not frames:
        return [0.0] * len(anchors)

    # Use median frame for robustness against outliers
    median_frame = np.median(np.stack(frames), axis=0).astype(np.float32)

    if background is not None:
        median_frame = np.clip(median_frame - background.astype(np.float32), 0, 255)

    brightnesses = []
    for anchor in anchors:
        b = _sample_brightness_at(median_frame, anchor["cx"], anchor["cy"], ANCHOR_SAMPLE_RADIUS)
        brightnesses.append(b)

    return brightnesses


# ---------------------------------------------------------------------------
# Binary decoding
# ---------------------------------------------------------------------------

def decode_anchors(
    cap: cv2.VideoCapture,
    cycle: dict,
    anchors: list[dict],
    background: Optional[np.ndarray],
    bit_structure: dict,
    processing_scale: float,
) -> list[dict]:
    """Decode LED indices for all anchors in a single cycle.

    Returns list of decoded result dicts, one per anchor.
    """
    num_bits = bit_structure["num_bits"]
    num_inverted = bit_structure["num_inverted"]

    # --- Sample all binary encoding steps ---
    binary_bits = []  # List of (step_index, brightness_list)
    for bit_idx in range(num_bits):
        step = bit_structure["binary_start"] + bit_idx
        brightnesses = sample_step_brightness(
            cap, cycle, step, anchors, background, processing_scale
        )
        binary_bits.append(brightnesses)

    # --- Sample all inverted encoding steps ---
    inverted_bits = []
    for bit_idx in range(num_inverted):
        step = bit_structure["inverted_start"] + bit_idx
        brightnesses = sample_step_brightness(
            cap, cycle, step, anchors, background, processing_scale
        )
        inverted_bits.append(brightnesses)

    # --- Sample parity step ---
    parity_brightness = sample_step_brightness(
        cap, cycle, bit_structure["parity_step"], anchors, background, processing_scale
    )

    # --- Sample end-on step (for end-marker verification) ---
    end_on_brightness = sample_step_brightness(
        cap, cycle, bit_structure["end_on_step"], anchors, background, processing_scale
    )

    # --- Decode each anchor ---
    results = []
    for a_idx, anchor in enumerate(anchors):
        ref = anchor.get("ref_brightness_bgsub", anchor["ref_brightness"])
        if ref < 1.0:
            ref = 1.0  # Avoid division by zero

        threshold = ref * BIT_THRESHOLD_FRACTION

        # Decode direct bits
        direct_values = []
        direct_confidences = []
        for bit_idx in range(num_bits):
            b = binary_bits[bit_idx][a_idx]
            bit_val = 1 if b > threshold else 0
            # Symmetric confidence: 1.0 when fully ON or fully OFF, 0.0 at threshold
            normalised = b / ref if ref > 0 else 0.0
            if normalised >= BIT_THRESHOLD_FRACTION:
                conf = (normalised - BIT_THRESHOLD_FRACTION) / (1.0 - BIT_THRESHOLD_FRACTION)
            else:
                conf = (BIT_THRESHOLD_FRACTION - normalised) / BIT_THRESHOLD_FRACTION
            conf = min(1.0, max(0.0, conf))
            direct_values.append(bit_val)
            direct_confidences.append(conf)

        # Decode inverted bits
        inverted_values = []
        inverted_confidences = []
        for bit_idx in range(num_inverted):
            b = inverted_bits[bit_idx][a_idx]
            bit_val = 1 if b > threshold else 0
            normalised = b / ref if ref > 0 else 0.0
            if normalised >= BIT_THRESHOLD_FRACTION:
                conf = (normalised - BIT_THRESHOLD_FRACTION) / (1.0 - BIT_THRESHOLD_FRACTION)
            else:
                conf = (BIT_THRESHOLD_FRACTION - normalised) / BIT_THRESHOLD_FRACTION
            conf = min(1.0, max(0.0, conf))
            inverted_values.append(bit_val)
            inverted_confidences.append(conf)

        # Assemble LED index from direct bits
        led_index = 0
        for bit_idx in range(num_bits):
            if direct_values[bit_idx]:
                led_index |= (1 << bit_idx)

        # Cross-check: inverted bits should be complement of direct bits
        uncertain_bits = 0
        conflict_details = []
        for bit_idx in range(num_inverted):
            direct = direct_values[bit_idx]
            inverted = inverted_values[bit_idx]
            # Inverted encoding: LED is ON when bit is 0, so inverted reading
            # of 1 means the bit should be 0, and vice versa.
            # If direct=1 and inverted=0: consistent (bit is 1)
            # If direct=0 and inverted=1: consistent (bit is 0)
            # If direct=1 and inverted=1: CONFLICT (both see ON)
            # If direct=0 and inverted=0: CONFLICT (both see OFF)
            if direct == inverted:
                # Conflict — both agree which shouldn't happen
                uncertain_bits += 1
                conflict_details.append(bit_idx)

        # Parity check
        parity_b = parity_brightness[a_idx]
        parity_bit = 1 if parity_b > threshold else 0
        expected_parity = bin(led_index).count("1") % 2
        parity_ok = (parity_bit == expected_parity)

        # End-marker brightness check
        end_b = end_on_brightness[a_idx]
        end_ratio = end_b / ref if ref > 0 else 0.0

        # Overall confidence
        mean_confidence = float(np.mean(direct_confidences))
        if num_inverted > 0:
            mean_inv_confidence = float(np.mean(inverted_confidences))
        else:
            mean_inv_confidence = 0.0

        # Quality score combining multiple factors
        quality = mean_confidence
        if not parity_ok:
            quality *= 0.5
        if uncertain_bits > 0:
            quality *= max(0.1, 1.0 - uncertain_bits * 0.2)
        if end_ratio < 0.3:
            quality *= 0.7
        if ref < MIN_REF_BRIGHTNESS:
            quality *= 0.1

        # Range check
        max_leds = 2 ** num_bits
        in_range = (0 <= led_index < max_leds)

        results.append({
            "anchor_id": anchor["anchor_id"],
            "cycle_index": cycle["cycle_index"],
            "pixel_x": anchor["cx"],
            "pixel_y": anchor["cy"],
            "ref_brightness": ref,
            "led_index": led_index,
            "direct_bits": "".join(str(b) for b in direct_values),
            "inverted_bits": "".join(str(b) for b in inverted_values),
            "parity_ok": parity_ok,
            "parity_bit": parity_bit,
            "expected_parity": expected_parity,
            "uncertain_bits": uncertain_bits,
            "conflict_bits": ",".join(str(b) for b in conflict_details) if conflict_details else "",
            "mean_confidence": round(mean_confidence, 4),
            "mean_inv_confidence": round(mean_inv_confidence, 4),
            "end_marker_ratio": round(end_ratio, 4),
            "quality": round(quality, 4),
            "in_range": in_range,
            "area": anchor["area"],
            "detections": anchor["detections"],
            "frames_detected": anchor["frames_detected"],
        })

    return results


# ---------------------------------------------------------------------------
# Mask support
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

def decode_cycle_pixels(
    cap: cv2.VideoCapture,
    cycle: dict,
    bit_structure: dict,
    total_leds: Optional[int],
    decode_scale: float,
    processing_scale: float,
    mask: Optional[np.ndarray],
) -> tuple[list[dict], dict]:
    """Per-pixel decode of one cycle.  Returns rows in the Phase 2 CSV layout
    (pixel coordinates at *processing_scale*) and the decoder's pixel counts."""
    ranges = [get_clean_frame_range(cycle, step) for step in range(bit_structure["total_steps"])]
    stack = PixelDecode.accumulate_step_stack(cap, ranges, decode_scale)
    if stack is None:
        return [], {}
    if mask is not None and mask.shape != stack.shape[1:]:
        mask = cv2.resize(mask, (stack.shape[2], stack.shape[1]), interpolation=cv2.INTER_NEAREST)
    leds, counts = PixelDecode.decode_step_stack(stack, bit_structure, total_leds, mask)
    to_output = processing_scale / decode_scale
    rows = []
    for i, led in enumerate(leds):
        parity = bin(led["led_index"]).count("1") % 2
        rows.append({
            "anchor_id": i,
            "cycle_index": cycle["cycle_index"],
            # +0.5: centre of the decode pixel, so both scales share one origin
            "pixel_x": (led["pixel_x"] + 0.5) * to_output - 0.5,
            "pixel_y": (led["pixel_y"] + 0.5) * to_output - 0.5,
            "ref_brightness": led["ref_brightness"],
            "led_index": led["led_index"],
            "direct_bits": "", "inverted_bits": "",
            "parity_ok": True, "parity_bit": parity, "expected_parity": parity,
            "uncertain_bits": 0, "conflict_bits": "",
            "mean_confidence": round(led["quality"], 4),
            "mean_inv_confidence": round(led["quality"], 4),
            "end_marker_ratio": 1.0,
            "quality": round(led["quality"], 4),
            "in_range": True,
            "area": led["area"],
            "detections": 1,
            "frames_detected": 1,
        })
    return rows, counts


def main() -> int:
    args = parse_args()
    config = load_config()
    display_config = DisplayConfig(config)
    intermediate_subdir = config.get("post_processing.intermediate_subdir", "intermediate")

    project_dir = args.projects_root / args.project
    config_path = project_dir / "config.json"

    if not config_path.exists():
        print(f"ParallelPh2: config not found at {config_path}")
        return 1

    intermediate_dir = (
        Path(args.intermediate_dir) if args.intermediate_dir
        else project_dir / intermediate_subdir
    )
    if not intermediate_dir.exists():
        print(f"ParallelPh2: intermediate directory not found: {intermediate_dir}")
        print("Run PostProcPh1 first.")
        return 1

    os.makedirs(str(intermediate_dir), exist_ok=True)

    # Physical LED count from strip_led_counts.json (if available)
    strip_led_counts = load_strip_led_counts(project_dir)
    total_leds = sum(strip_led_counts) if strip_led_counts else None
    if total_leds is not None:
        print(f"ParallelPh2: strip_led_counts loaded — {total_leds} physical LEDs")

    with config_path.open("r", encoding="utf-8") as f:
        proj_config = json.load(f)

    videos = proj_config.get("videos", [])
    if not videos:
        print("ParallelPh2: no videos in config")
        return 1

    # Select videos
    if args.video:
        selected = [i - 1 for i in args.video if 1 <= i <= len(videos)]
        if not selected:
            print("ParallelPh2: no valid video indices")
            return 1
    else:
        selected = list(range(len(videos)))

    selected = filter_selected_by_intensity(videos, selected, args.intensity)
    if not selected:
        print("ParallelPh2: no videos remaining after intensity filter")
        return 1

    processing_scale = max(0.1, min(1.0, args.processing_scale))

    for order, vidx in enumerate(selected, start=1):
        video_cfg = videos[vidx]
        filename = video_cfg.get("filename")
        if not filename:
            print(f"Video {vidx+1}: no filename; skipping")
            continue

        video_path = project_dir / filename
        label = f"[{order}/{len(selected)}] {filename}"
        print(f"\n{'='*72}")
        print(f"  {label}")
        print(f"{'='*72}")

        # --- Load Phase 1 CSV ---
        csv_stem = get_csv_stem(videos, vidx)
        csv_name = csv_stem + ".csv"
        ph1_csv_path = intermediate_dir / csv_name
        if not ph1_csv_path.exists():
            print(f"{label}: Phase 1 CSV not found: {ph1_csv_path}")
            print(f"{label}: Run PostProcPh1 first; skipping.")
            continue

        ph1_df = pd.read_csv(ph1_csv_path)
        print(f"{label}: loaded Phase 1 CSV ({len(ph1_df)} rows)")

        # --- Extract cycle information from Phase 1 data ---
        cycle_indices = sorted([c for c in ph1_df["cycle_index"].unique() if c >= 0])
        if not cycle_indices:
            print(f"{label}: no cycles found in Phase 1 data; skipping.")
            continue

        # Build cycle structures from the Phase 1 data
        cycles = []
        for ci in cycle_indices:
            cdf = ph1_df[ph1_df["cycle_index"] == ci]
            f_min = int(cdf["frame_index"].min())
            f_max = int(cdf["frame_index"].max())
            n_steps = len(cdf["step_index"].unique())
            step_frames = (f_max - f_min + 1) / n_steps if n_steps > 0 else 0

            # Find the start of the next cycle
            next_ci = ci + 1
            if next_ci in cycle_indices:
                next_cdf = ph1_df[ph1_df["cycle_index"] == next_ci]
                next_sync_start = int(next_cdf["frame_index"].min())
            else:
                next_sync_start = f_max + 1

            cycles.append({
                "cycle_index": ci,
                "sync_start": f_min,
                "sync_end": f_min + int(6 * step_frames),
                "next_sync_start": next_sync_start,
                "total_steps": n_steps,
                "step_frames": step_frames,
            })

        if args.max_cycles and len(cycles) > args.max_cycles:
            keep = np.linspace(0, len(cycles) - 1, args.max_cycles).round().astype(int)
            print(f"{label}: using {args.max_cycles} of {len(cycles)} cycles (--max-cycles)")
            cycles = [cycles[i] for i in keep]
        total_steps = cycles[0]["total_steps"]
        print(f"{label}: {len(cycles)} cycles, {total_steps} steps/cycle, "
              f"step_frames≈{cycles[0]['step_frames']:.1f}")

        # --- Derive bit structure ---
        try:
            bit_struct = derive_bit_structure(total_steps)
        except ValueError as e:
            print(f"{label}: {e}; skipping.")
            continue

        num_bits = bit_struct["num_bits"]
        num_inverted = bit_struct["num_inverted"]
        print(f"{label}: NUM_BITS={num_bits}, NUM_INVERTED={num_inverted}")
        print(f"{label}: Binary steps {bit_struct['binary_start']}–{bit_struct['binary_end']-1}, "
              f"Inverted steps {bit_struct['inverted_start']}–{bit_struct['inverted_end']-1}, "
              f"Parity step {bit_struct['parity_step']}")

        # --- Open video ---
        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            print(f"{label}: cannot open {video_path}; skipping")
            continue

        video_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        frame_rate = float(video_cfg.get("frame_rate") or video_fps)
        orig_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        orig_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        proc_w = int(orig_w * processing_scale)
        proc_h = int(orig_h * processing_scale)
        print(f"{label}: {orig_w}x{orig_h} @ {frame_rate:.2f} fps, "
              f"processing at {processing_scale*100:.0f}% → {proc_w}x{proc_h}")

        # Optional mask
        mask = None
        polygon = video_cfg.get("mask_polygon")
        if polygon:
            try:
                mask = build_mask((proc_h, proc_w), polygon, scale=processing_scale)
                print(f"{label}: using mask polygon ({len(polygon)} points)")
            except ValueError as exc:
                print(f"{label}: invalid mask: {exc}; ignoring")

        # --- Process each cycle ---
        all_results: list[dict] = []
        t0 = time.monotonic()

        for cyc_order, cycle in enumerate(cycles):
            ci = cycle["cycle_index"]
            t_start = cycle["sync_start"] / frame_rate
            t_end = cycle["next_sync_start"] / frame_rate
            print(f"\n{label}: Cycle {ci} (frames {cycle['sync_start']}–"
                  f"{cycle['next_sync_start']}, {t_start:.1f}s–{t_end:.1f}s)")

            if args.method == "pixel":
                cycle_results, counts = decode_cycle_pixels(
                    cap, cycle, bit_struct, total_leds, args.decode_scale, processing_scale, mask
                )
                print(f"  Pixels that flash: {counts.get('flashing', 0)}, decoded cleanly: {counts.get('valid', 0)}")
                print(f"  LEDs identified: {len(cycle_results)}")
                if cycle_results:
                    print(f"  Mean quality: {np.mean([r['quality'] for r in cycle_results]):.3f}")
                all_results.extend(cycle_results)
                continue

            # Step 1: Extract anchors
            anchors, background = extract_anchors(
                cap, cycle, processing_scale, ANCHOR_BRIGHT_THRESHOLD, mask
            )
            print(f"  Anchors detected: {len(anchors)}")

            if not anchors:
                print(f"  WARNING: no anchors found in cycle {ci}; skipping.")
                continue

            # Step 2: Decode binary patterns
            cycle_results = decode_anchors(
                cap, cycle, anchors, background, bit_struct, processing_scale
            )

            # Tighten in_range against physical LED count
            if total_leds is not None:
                for r in cycle_results:
                    if r["led_index"] >= total_leds:
                        r["in_range"] = False

            # Summary for this cycle
            n_parity_ok = sum(1 for r in cycle_results if r["parity_ok"])
            n_uncertain = sum(1 for r in cycle_results if r["uncertain_bits"] > 0)
            n_in_range = sum(1 for r in cycle_results if r["in_range"])
            mean_quality = np.mean([r["quality"] for r in cycle_results]) if cycle_results else 0
            mean_conf = np.mean([r["mean_confidence"] for r in cycle_results]) if cycle_results else 0

            unique_leds = len(set(r["led_index"] for r in cycle_results if r["in_range"]))

            print(f"  Decoded: {len(cycle_results)} anchors → {unique_leds} unique LED indices")
            print(f"  Parity OK: {n_parity_ok}/{len(cycle_results)} "
                  f"({100*n_parity_ok/len(cycle_results):.0f}%)")
            print(f"  Uncertain bits: {n_uncertain}/{len(cycle_results)} anchors")
            print(f"  In range: {n_in_range}/{len(cycle_results)}")
            print(f"  Mean quality: {mean_quality:.3f}, mean confidence: {mean_conf:.3f}")

            all_results.extend(cycle_results)

        cap.release()

        elapsed = time.monotonic() - t0
        print(f"\n{label}: processed {len(cycles)} cycles in {elapsed:.1f}s")

        if not all_results:
            print(f"{label}: no results; skipping CSV output.")
            continue

        # --- Write Phase 2 CSV ---
        out_df = pd.DataFrame(all_results)
        csv_out_name = csv_stem + "_ph2.csv"
        csv_out_path = intermediate_dir / csv_out_name

        column_order = [
            "cycle_index", "anchor_id",
            "pixel_x", "pixel_y",
            "led_index", "quality",
            "mean_confidence", "mean_inv_confidence",
            "parity_ok", "parity_bit", "expected_parity",
            "uncertain_bits", "conflict_bits",
            "end_marker_ratio", "in_range",
            "ref_brightness",
            "direct_bits", "inverted_bits",
            "area", "detections", "frames_detected",
        ]
        out_df = out_df[[c for c in column_order if c in out_df.columns]]
        out_df.to_csv(csv_out_path, index=False)
        print(f"\n{label}: wrote {csv_out_path} ({len(out_df)} rows)")

        # --- Overall summary ---
        total_anchors = len(out_df)
        total_parity_ok = out_df["parity_ok"].sum()
        total_in_range = out_df["in_range"].sum()
        all_unique_leds = len(out_df[out_df["in_range"]]["led_index"].unique())
        overall_quality = out_df["quality"].mean()

        print(f"\n{label}: SUMMARY")
        print(f"  Total decoded:      {total_anchors}")
        print(f"  Parity OK:          {total_parity_ok} ({100*total_parity_ok/total_anchors:.1f}%)")
        print(f"  In range:           {total_in_range} ({100*total_in_range/total_anchors:.1f}%)")
        print(f"  Unique LED indices: {all_unique_leds}")
        print(f"  Mean quality:       {overall_quality:.3f}")

        # LED index distribution
        led_counts = out_df[out_df["in_range"]].groupby("led_index").size()
        if len(led_counts) > 0:
            print(f"  LEDs seen in 1 cycle:  {(led_counts == 1).sum()}")
            print(f"  LEDs seen in 2+ cycles: {(led_counts >= 2).sum()}")
            print(f"  LEDs seen in all cycles: {(led_counts == len(cycles)).sum()}")

    print("\nParallelPh2: done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
