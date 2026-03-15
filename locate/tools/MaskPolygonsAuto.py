import argparse
import json
import math
import sys
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2
import numpy as np

from common.config_loader import load_config, add_common_arguments
from common.display_utils import DisplayConfig, scale_frame_for_display

# Minimum pixel area for a connected component to count as an LED
SYNC_COMPONENT_MIN_PIXELS = 10


def parse_time_to_seconds(time_str: str | None) -> float | None:
    if not time_str:
        return None
    parts = time_str.split(":")
    if len(parts) != 2:
        raise ValueError(f"Invalid time format (expected MM:SS): {time_str}")
    minutes, seconds = parts
    return int(minutes) * 60 + int(seconds)


def seconds_to_mmss(seconds: float) -> str:
    total_seconds = max(int(round(seconds)), 0)
    minutes = total_seconds // 60
    secs = total_seconds % 60
    return f"{minutes:02d}:{secs:02d}"


def load_session_config(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as handle:
        config = json.load(handle)
    if not isinstance(config, dict) or "videos" not in config:
        raise ValueError("Configuration file must contain a 'videos' key")
    if not isinstance(config["videos"], list):
        raise ValueError("'videos' must be a list")
    return config["videos"]


def save_config(path: Path, videos: list[dict]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        config = {"videos": videos}
        json.dump(config, handle, indent=2)
        handle.write("\n")


def simplify_contour(contour: np.ndarray, max_points: int) -> np.ndarray:
    perimeter = cv2.arcLength(contour, True)
    if perimeter == 0:
        return contour

    epsilon = 0.0015 * perimeter
    approx = cv2.approxPolyDP(contour, epsilon, True)

    while len(approx) > max_points and epsilon < perimeter:
        epsilon *= 1.12
        approx = cv2.approxPolyDP(contour, epsilon, True)

    if len(approx) < max(max_points // 2, 12) and len(contour) > len(approx):
        full_points = contour.reshape(-1, 2)
        sample_count = min(max_points, len(full_points))
        idxs = np.linspace(0, len(full_points) - 1, sample_count, dtype=int)
        sampled = full_points[idxs]
        return sampled.reshape(-1, 1, 2)

    return approx


def count_bright_components(frame: np.ndarray, threshold: int = 150) -> int:
    """Count the number of bright LED components in a frame.
    
    Args:
        frame: BGR video frame
        threshold: Brightness threshold for detecting LEDs (0-255)
    
    Returns:
        Number of bright components detected
    """
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    _, thresh = cv2.threshold(blurred, threshold, 255, cv2.THRESH_BINARY)
    num_labels, _, stats, _ = cv2.connectedComponentsWithStats(thresh)
    if num_labels <= 1:
        return 0
    component_areas = stats[1:, cv2.CC_STAT_AREA]
    return int(np.sum(component_areas >= SYNC_COMPONENT_MIN_PIXELS))


def detect_polygon(
    video: dict,
    video_path: Path,
    max_points: int,
    show: bool,
    quiet: bool,
    min_scan_seconds: float,
    max_scan_seconds: float | None,
    expand_pct: float,
    sync_threshold: float,
    display_config,
) -> tuple[list[list[float]] | None, float | None]:
    if not video_path.exists():
        print(f"  ! Video not found: {video_path}")
        return None, None

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        print(f"  ! Unable to open video: {video_path}")
        return None, None

    configured_fps = video.get("frame_rate")
    fps = float(configured_fps) if configured_fps else float(cap.get(cv2.CAP_PROP_FPS) or 30.0)

    try:
        start_sec = parse_time_to_seconds(video.get("start_time")) or 0.0
        end_sec_raw = parse_time_to_seconds(video.get("end_time"))
    except ValueError as exc:
        print(f"  ! {exc}; skipping video")
        cap.release()
        return None, None

    end_sec = end_sec_raw if end_sec_raw is not None else math.inf

    start_frame = int(start_sec * fps)
    if start_frame > 0:
        cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)

    # Track sync events and background frames
    sync_events: list[tuple[int, int, np.ndarray]] = []  # (frame_number, component_count, frame)
    background_frames: list[tuple[int, np.ndarray]] = []  # (frame_number, frame)
    frame_counter = 0
    in_sync = False
    sync_start_frame = -1
    frames_since_sync = 0

    max_scan_frames = int(max_scan_seconds * fps) if (fps and max_scan_seconds) else None
    min_scan_frames = int(min_scan_seconds * fps) if (fps and min_scan_seconds) else 0
    log_every = int(fps * 10) if fps else 300

    if not quiet:
        print(f"    scanning for sync events (threshold: {sync_threshold:.0f} components)...")
    
    # Debug counters
    debug_log_interval = int(fps * 30) if fps > 0 else 900  # Log every 30 seconds
    last_debug_log = 0

    while True:
        ret, frame = cap.read()
        if not ret:
            break

        frame_number = start_frame + frame_counter
        frame_counter += 1
        current_time = frame_number / fps if fps else 0.0
        if current_time > end_sec:
            break

        if not quiet and log_every > 0 and frame_counter % log_every == 0:
            scanned_time = frame_counter / fps if fps else frame_counter
            print(f"    processed {frame_counter} frames (~{scanned_time:.1f}s scanned) | sync: {len(sync_events)}, bg: {len(background_frames)}")

        # Debug logging every 30 seconds
        if not quiet and frame_counter - last_debug_log >= debug_log_interval:
            last_debug_log = frame_counter
            print(f"    [debug] sync events: {len(sync_events)}, background frames: {len(background_frames)}, in_sync: {in_sync}")

        if max_scan_frames and frame_counter >= max_scan_frames:
            if not quiet:
                print(f"    reached scan limit of {max_scan_seconds:.1f}s")
            break

        # Count bright components to detect sync frames
        component_count = count_bright_components(frame)
        is_sync = component_count >= sync_threshold
        
        # Debug: Log first few component counts
        if not quiet and frame_counter <= 20:
            print(f"    [debug] frame {frame_counter}: {component_count} components (sync={is_sync})")

        if is_sync:
            if not in_sync:
                # Start of new sync event
                in_sync = True
                sync_start_frame = frame_number
                # Capture a background frame 100ms before this sync
                lookback_seconds = 0.1  # 100ms
                lookback_frames = int(lookback_seconds * fps)
                bg_frame_number = max(start_frame, frame_number - lookback_frames)
                
                if not quiet:
                    print(f"    [debug] NEW SYNC EVENT at frame {frame_number} ({component_count} components), capturing bg from frame {bg_frame_number}")
                
                if len(background_frames) < 20 and bg_frame_number < frame_number:
                    # Re-read a frame from 100ms ago as background
                    temp_cap = cv2.VideoCapture(str(video_path))
                    temp_cap.set(cv2.CAP_PROP_POS_FRAMES, bg_frame_number)
                    ret_bg, bg_frame = temp_cap.read()
                    temp_cap.release()
                    if ret_bg:
                        background_frames.append((bg_frame_number, bg_frame))
                        if not quiet:
                            print(f"    [debug] captured background frame {bg_frame_number}")
                    else:
                        if not quiet:
                            print(f"    [debug] FAILED to capture background frame {bg_frame_number}")
            # Store this sync frame
            sync_events.append((frame_number, component_count, frame.copy()))
            frames_since_sync = 0
        else:
            if in_sync:
                # Just exited sync
                in_sync = False
                if not quiet:
                    print(f"    [debug] exited sync at frame {frame_number}")
            frames_since_sync += 1
            
            # Collect background frames (non-sync frames at regular intervals)
            # Sample every ~1 second when not in sync
            sample_interval_frames = int(fps) if fps > 0 else 30
            if frames_since_sync >= 10 and len(background_frames) < 20 and frame_counter % sample_interval_frames == 0:
                background_frames.append((frame_number, frame.copy()))
                if not quiet and len(background_frames) % 5 == 0:
                    print(f"    [debug] collected background frame {frame_number} (total: {len(background_frames)})")

        # Early exit if we found good sync events
        if (len(sync_events) >= 5 and 
            frame_counter >= min_scan_frames and
            len(background_frames) >= 5):
            if not quiet:
                print(f"    found {len(sync_events)} sync frames and {len(background_frames)} background frames, stopping early")
            break

    cap.release()

    if not sync_events:
        print("  ! No sync frames detected (try lowering --sync-threshold)")
        return None, None

    if not quiet:
        print(f"    found {len(sync_events)} sync frames and {len(background_frames)} background frames")

    # Select best sync frame (highest component count)
    sync_events.sort(key=lambda x: x[1], reverse=True)
    best_sync_frame_number, best_component_count, best_sync_frame = sync_events[0]
    
    if not quiet:
        print(f"    best sync frame at {best_sync_frame_number} with {best_component_count} components")

    # Check if we have background frames
    if background_frames:
        # Normal case: use background comparison
        background_stack = np.stack([bg_frame for _, bg_frame in background_frames], axis=0)
        avg_background = np.mean(background_stack, axis=0).astype(np.uint8)

        # Compute difference between sync frame and background
        sync_gray = cv2.cvtColor(best_sync_frame, cv2.COLOR_BGR2GRAY)
        bg_gray = cv2.cvtColor(avg_background, cv2.COLOR_BGR2GRAY)
        
        # Use absolute difference to isolate LEDs
        led_diff = cv2.absdiff(sync_gray, bg_gray)
        led_diff = cv2.GaussianBlur(led_diff, (5, 5), 0)
        
        # Threshold to get binary mask of LED positions
        _, binary = cv2.threshold(led_diff, 30, 255, cv2.THRESH_BINARY)
    else:
        # Fallback: All frames are sync frames (LEDs always on)
        # Use simple brightness threshold on the sync frame itself
        if not quiet:
            print("  ! Warning: No background frames - using brightness threshold fallback")
            print("  ! This suggests all LEDs are continuously lit in this video")
        
        sync_gray = cv2.cvtColor(best_sync_frame, cv2.COLOR_BGR2GRAY)
        blurred = cv2.GaussianBlur(sync_gray, (5, 5), 0)
        
        # Use high threshold to detect only very bright LEDs
        _, binary = cv2.threshold(blurred, 180, 255, cv2.THRESH_BINARY)
        led_diff = blurred
    
    # Store for visualization
    combined_diff = led_diff

    h, w = binary.shape
    
    # Moderate closing to connect nearby LEDs
    close_size = max(7, int(round(max(h, w) * 0.005)))
    if close_size % 2 == 0:
        close_size += 1
    kernel_close = np.ones((close_size, close_size), np.uint8)
    mask = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel_close)
    
    # Light opening to remove small noise
    open_size = max(3, close_size // 2)
    kernel_open = np.ones((open_size, open_size), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel_open)

    # Modest dilation for margin (much less aggressive than before)
    dilate_size = max(5, int(round(max(h, w) * expand_pct)))
    if dilate_size % 2 == 0:
        dilate_size += 1
    kernel_dilate = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (dilate_size, dilate_size))
    mask = cv2.dilate(mask, kernel_dilate, iterations=1)

    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        print("  ! No contour detected in mask")
        return None, None

    contour_area_limit = max(250.0, 0.0003 * h * w)
    significant = [cnt for cnt in contours if cv2.contourArea(cnt) >= contour_area_limit]
    if not significant:
        significant = [max(contours, key=cv2.contourArea)]

    merged_points = np.vstack(significant)
    hull = cv2.convexHull(merged_points)
    area = cv2.contourArea(hull)
    if area < 500:
        print("  ! Detected contour too small; skipping")
        return None, None

    approx = simplify_contour(hull, max_points)
    polygon = [[float(pt[0][0]), float(pt[0][1])] for pt in approx]

    best_time_sec = best_sync_frame_number / fps if fps else 0.0

    if show:
        overlay_frame = best_sync_frame.copy()
        cv2.polylines(overlay_frame, [np.array(polygon, dtype=np.int32)], True, (0, 255, 0), 2)
        diff_norm = cv2.normalize(
            combined_diff,
            np.zeros_like(combined_diff),
            0,
            255,
            cv2.NORM_MINMAX,
        )
        diff_vis = cv2.applyColorMap(diff_norm.astype(np.uint8), cv2.COLORMAP_INFERNO)
        mask_vis = cv2.cvtColor(mask, cv2.COLOR_GRAY2BGR)

        poly_arr = np.array(polygon, dtype=np.int32)
        x, _, w_box, _ = cv2.boundingRect(poly_arr)
        frame_height, frame_width = overlay_frame.shape[:2]
        pad = max(20, int(round(w_box * 0.08)))
        crop_width = max(1, min(frame_width, w_box + pad * 2))
        center_x = x + w_box / 2
        crop_x0 = int(round(center_x - crop_width / 2))
        crop_x1 = crop_x0 + crop_width
        if crop_x0 < 0:
            crop_x1 = min(frame_width, crop_x1 - crop_x0)
            crop_x0 = 0
        if crop_x1 > frame_width:
            shift = crop_x1 - frame_width
            crop_x0 = max(0, crop_x0 - shift)
            crop_x1 = frame_width
        if crop_x1 <= crop_x0:
            crop_x0 = 0
            crop_x1 = frame_width

        overlay_crop = overlay_frame[:, crop_x0:crop_x1]
        diff_crop = diff_vis[:, crop_x0:crop_x1]
        mask_crop = mask_vis[:, crop_x0:crop_x1]

        panels = [overlay_crop, diff_crop, mask_crop]
        target_height = 1024
        resized_panels = []
        for panel in panels:
            height, width = panel.shape[:2]
            if height == 0 or width == 0:
                continue
            scale = target_height / height
            interp = cv2.INTER_AREA if scale <= 1.0 else cv2.INTER_CUBIC
            resized_panels.append(
                cv2.resize(panel, (max(1, int(round(width * scale))), target_height), interpolation=interp)
            )

        if not resized_panels:
            resized_panels = panels

        composite = cv2.hconcat(resized_panels)
        composite_scaled, _ = scale_frame_for_display(composite, display_config.max_window_size)
        cv2.imshow("Sync detection preview", composite_scaled)
        # Wait for any key (ESC, Enter, Space, etc.) to close preview
        cv2.waitKey(0)
        cv2.destroyAllWindows()
    if not quiet:
        print(f"  ✓ Detected polygon with {len(polygon)} points")
    return polygon, best_time_sec


def parse_args() -> argparse.Namespace:
    config = load_config()
    parser = argparse.ArgumentParser(
        description="Automatically detect mask polygons using sync flashes (all LEDs on)."
    )
    add_common_arguments(parser, config)
    max_points_default = config.get("mask_polygons.max_points", 120)
    max_scan_default = config.get("mask_polygons.max_scan_seconds", 0.0)
    min_scan_default = config.get("mask_polygons.min_scan_seconds", 5.0)
    expand_default = config.get("mask_polygons.expand_pct", 0.10)
    sync_threshold_default = config.get("mask_polygons.sync_component_target", 50)
    parser.add_argument(
        "--max-points",
        type=int,
        default=max_points_default,
        help=f"Maximum number of vertices in the generated polygon (default: {max_points_default})",
    )
    parser.add_argument(
        "--sync-threshold",
        type=float,
        default=sync_threshold_default,
        help=f"Minimum bright components to consider a sync frame (default: {sync_threshold_default})",
    )
    parser.add_argument(
        "--show",
        action="store_true",
        help="Display the selected frame and detected polygon for visual verification",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress per-video progress output",
    )
    parser.add_argument(
        "--max-scan-seconds",
        type=float,
        default=max_scan_default,
        help=f"Maximum duration to scan within each clip (default: {max_scan_default} = entire window).",
    )
    parser.add_argument(
        "--min-scan-seconds",
        type=float,
        default=min_scan_default,
        help=f"Minimum duration to scan before early exit once enough candidates gathered (default: {min_scan_default} seconds).",
    )
    parser.add_argument(
        "--expand-pct",
        type=float,
        default=expand_default,
        help=f"Extra dilation applied to the detected mask relative to frame size (default: {expand_default}).",
    )
    parser.add_argument(
        "--no-write",
        action="store_true",
        help="Do not write results back to the configuration file",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    project_dir = args.projects_root / args.project
    config_path = project_dir / "config.json"
    
    config = load_config()
    display_config = DisplayConfig(config)
    
    if not config_path.exists():
        print(f"Config not found for project '{args.project}' at {config_path}")
        return 1

    try:
        videos = load_session_config(config_path)
    except (OSError, ValueError) as exc:
        print(f"Error reading config: {exc}")
        return 1

    target_indices = (
        [idx - 1 for idx in args.video if 1 <= idx <= len(videos)]
        if args.video
        else list(range(len(videos)))
    )

    updated = False

    for idx in target_indices:
        video = videos[idx]
        filename = video.get("filename")
        if not isinstance(filename, str):
            print(f"video {idx + 1}: missing filename; skipping")
            continue

        video_path = project_dir / filename
        if not args.quiet:
            print(f"video {idx + 1}: {filename}")
        polygon, peak_time = detect_polygon(
            video,
            video_path,
            args.max_points,
            args.show,
            args.quiet,
            min_scan_seconds=max(0.0, args.min_scan_seconds),
            max_scan_seconds=(None if args.max_scan_seconds == 0 else args.max_scan_seconds),
            expand_pct=max(0.0, args.expand_pct),
            sync_threshold=max(1.0, args.sync_threshold),
            display_config=display_config,
        )
        if not polygon:
            continue

        video["mask_polygon"] = polygon
        if peak_time is not None and not video.get("mask_time"):
            video["mask_time"] = seconds_to_mmss(peak_time)
        updated = True

    if updated and not args.no_write:
        try:
            save_config(config_path, videos)
            print(f"Saved updates to {config_path}")
        except OSError as exc:
            print(f"Error saving config: {exc}")
            return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
