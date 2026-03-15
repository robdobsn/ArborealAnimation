import argparse
import json
import sys
from pathlib import Path
from typing import Iterable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2
import matplotlib.pyplot as plt
import numpy as np

from common.config_loader import load_config, add_common_arguments
from common.sync_detection import find_sync_frame as find_sync_frame_util
from common.display_utils import DisplayConfig, scale_frame_for_display


def load_video_config(path: Path) -> list[dict]:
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


def parse_time_to_seconds(time_str: str | None) -> float:
    if not time_str:
        return 0.0
    parts = time_str.split(":")
    if len(parts) != 2:
        raise ValueError(f"Invalid time format (expected MM:SS): {time_str}")
    minutes, seconds = parts
    return int(minutes) * 60 + int(seconds)


def define_polygon(image: np.ndarray, existing_points: Iterable[Iterable[float]] | None) -> list[list[float]]:
    plt.imshow(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
    plt.title("Left-click to add points, right-click (or Enter) to finish")
    plt.gca().set_axis_off()

    if existing_points:
        existing_array = np.array(list(existing_points), dtype=float)
        plt.plot(existing_array[:, 0], existing_array[:, 1], "g--", linewidth=1)
        plt.scatter(existing_array[:, 0], existing_array[:, 1], s=10, c="green", marker="o")

    points: list[tuple[float, float]] = []
    while True:
        click = plt.ginput(n=1, timeout=0)
        if not click:
            break
        points.append(click[0])
        xs, ys = zip(*points)
        plt.scatter(xs, ys, s=10, c="red", marker="o")
        plt.draw()

    plt.close()
    return [[float(x), float(y)] for x, y in points]


def capture_frame(video: dict, project_dir: Path, frame_offset: int = 0, sync_target: int = 50) -> tuple[np.ndarray | None, float, cv2.VideoCapture | None]:
    """Capture a frame from the video. Returns (frame, time_sec, video_capture) or (None, 0.0, None) on error.
    
    If frame_offset == 0, uses sync detection to find a frame with all LEDs lit.
    If frame_offset != 0, navigates relative to the initial sync frame.
    """
    filename = video.get("filename")
    if not isinstance(filename, str):
        print("  ! video missing filename; skipping")
        return None, 0.0, None

    video_path = project_dir / filename
    if not video_path.exists():
        print(f"  ! Video not found: {video_path}")
        return None, 0.0, None

    # For initial frame (offset == 0), use sync detection to find all LEDs lit
    if frame_offset == 0:
        frame, sync_time = find_sync_frame_util(video_path, video, sync_target)
        if frame is None:
            return None, 0.0, None
        # Store the sync time in video metadata for frame navigation
        video['_sync_time_cache'] = sync_time
        return frame, sync_time, None
    
    # For frame navigation, use the cached sync time as base
    base_time = video.get('_sync_time_cache', 0.0)
    
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        print(f"  ! Unable to open video: {video_path}")
        return None, 0.0, None

    frame_rate = float(video.get("frame_rate") or cap.get(cv2.CAP_PROP_FPS) or 30.0)
    base_frame_index = int(base_time * frame_rate)
    frame_index = base_frame_index + frame_offset
    
    if frame_index < 0:
        frame_index = 0
    if frame_index > 0:
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_index)

    ret, frame = cap.read()
    current_sec = frame_index / frame_rate if frame_rate > 0 else 0.0
    cap.release()
    
    if not ret:
        print(f"  ! No frame available at {current_sec:.2f}s for {filename}")
        return None, 0.0, None

    return frame, current_sec, None


def draw_polygon(frame: np.ndarray, polygon: Iterable[Iterable[float]] | None) -> np.ndarray:
    display = frame.copy()
    if polygon:
        pts = np.array(list(polygon), dtype=np.int32)
        cv2.polylines(display, [pts], True, (0, 255, 0), 2)
    return display


def annotate_window(image: np.ndarray, text: str) -> np.ndarray:
    output = image.copy()
    cv2.putText(
        output,
        text,
        (20, 40),
        cv2.FONT_HERSHEY_SIMPLEX,
        1.0,
        (255, 255, 255),
        2,
        cv2.LINE_AA,
    )
    cv2.putText(
        output,
        "(n)ext  (e)dit  (q)uit",
        (20, output.shape[0] - 20),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.7,
        (200, 200, 200),
        2,
        cv2.LINE_AA,
    )
    return output


def parse_args() -> argparse.Namespace:
    config = load_config()
    sync_target_default = config.get("mask_polygons.sync_component_target", 50)
    
    parser = argparse.ArgumentParser(
        description="Review and optionally edit mask polygons for capture videos.",
    )
    add_common_arguments(parser, config)
    parser.add_argument(
        "--sync-target",
        type=int,
        default=sync_target_default,
        help=f"Minimum bright components to consider a frame a sync event (default: {sync_target_default})",
    )
    parser.add_argument(
        "--no-write",
        action="store_true",
        help="Do not persist any edits back to the configuration file",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = load_config()
    display_config = DisplayConfig(config)
    
    project_dir = args.projects_root / args.project
    config_path = project_dir / "config.json"
    if not config_path.exists():
        print(f"Error reading config: not found for project '{args.project}' at {config_path}")
        return 1
    try:
        videos = load_video_config(config_path)
    except (OSError, ValueError) as exc:
        print(f"Error reading config: {exc}")
        return 1

    target_indices = (
        [idx - 1 for idx in args.video if 1 <= idx <= len(videos)]
        if args.video
        else list(range(len(videos)))
    )

    updated = False

    print("Controls: n=next frame | p=previous frame | s=skip to next video | e=edit polygon | q/ESC=quit")

    for idx in target_indices:
        video = videos[idx]
        frame_offset = 0
        frame, mask_sec, _ = capture_frame(video, project_dir, frame_offset, args.sync_target)
        if frame is None:
            continue

        polygon = video.get("mask_polygon")
        overlay = draw_polygon(frame, polygon)
        label = f"video {idx + 1}: {video.get('filename', 'unknown')} @ {mask_sec:.2f}s"
        display = annotate_window(overlay, label)
        display_scaled, _ = scale_frame_for_display(display, display_config.max_window_size)
        window_name = "Mask preview"
        cv2.imshow(window_name, display_scaled)

        while True:
            key = cv2.waitKey(0) & 0xFF
            
            # Skip to next video
            if key in (ord("s"), ord("S")):
                break
            
            # Quit program
            if key in (27, ord("q"), ord("Q")):
                cv2.destroyWindow(window_name)
                if updated and not args.no_write:
                    save_config(config_path, videos)
                    print(f"Saved updates to {config_path}")
                return 0
            
            # Edit polygon
            if key in (ord("e"), ord("E")):
                new_polygon = define_polygon(frame, polygon)
                if new_polygon:
                    video["mask_polygon"] = new_polygon
                    polygon = new_polygon
                    overlay = draw_polygon(frame, polygon)
                    display = annotate_window(overlay, label + " (edited)")
                    display_scaled, _ = scale_frame_for_display(display, display_config.max_window_size)
                    cv2.imshow(window_name, display_scaled)
                    updated = True
                else:
                    print("  ! Edit cancelled; keeping previous polygon")
                continue
            
            # Navigate to next frame
            if key in (ord("n"), ord("N")):
                frame_offset += 1
                new_frame, new_sec, _ = capture_frame(video, project_dir, frame_offset, args.sync_target)
                if new_frame is not None:
                    frame = new_frame
                    mask_sec = new_sec
                    overlay = draw_polygon(frame, polygon)
                    label = f"video {idx + 1}: {video.get('filename', 'unknown')} @ {mask_sec:.2f}s"
                    display = annotate_window(overlay, label)
                    display_scaled, _ = scale_frame_for_display(display, display_config.max_window_size)
                    cv2.imshow(window_name, display_scaled)
                else:
                    frame_offset -= 1  # Revert if failed
                    print("  ! No next frame available")
                continue
            
            # Navigate to previous frame
            if key in (ord("p"), ord("P")):
                if frame_offset > 0 or mask_sec > 0:
                    frame_offset -= 1
                    new_frame, new_sec, _ = capture_frame(video, project_dir, frame_offset, args.sync_target)
                    if new_frame is not None:
                        frame = new_frame
                        mask_sec = new_sec
                        overlay = draw_polygon(frame, polygon)
                        label = f"video {idx + 1}: {video.get('filename', 'unknown')} @ {mask_sec:.2f}s"
                        display = annotate_window(overlay, label)
                        display_scaled, _ = scale_frame_for_display(display, display_config.max_window_size)
                        cv2.imshow(window_name, display_scaled)
                    else:
                        frame_offset += 1  # Revert if failed
                        print("  ! No previous frame available")
                else:
                    print("  ! Already at first frame")
                continue
            
            # Ignore no-key presses
            if key == 255 or key == 0:
                pass
            else:
                print("  ! Unrecognised key; use n/p/s/e/q/ESC")

        cv2.destroyWindow(window_name)

    if updated and not args.no_write:
        save_config(config_path, videos)
        print(f"Saved updates to {config_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
