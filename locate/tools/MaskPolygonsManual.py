from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2
import numpy as np
from common.config_loader import load_config, add_common_arguments
from common.video_select import choose_videos
from common.sync_detection import find_sync_frame
from common.display_utils import DisplayConfig, scale_frame_for_display
VERTEX_RADIUS_PX = 8
OVERLAY_COLOR = (0, 255, 0)
ACTIVE_VERTEX_COLOR = (0, 165, 255)
TEXT_COLOR = (255, 255, 255)
HUD_BACKGROUND_COLOR = (0, 0, 0)
FONT = cv2.FONT_HERSHEY_SIMPLEX
FONT_SCALE = 0.5
FONT_THICKNESS = 1
HUD_PADDING = 12
HUD_LINE_HEIGHT = 22


def parse_args() -> argparse.Namespace:
    config = load_config()
    parser = argparse.ArgumentParser(
        description="Interactively edit mask polygons for a selected video.",
    )
    add_common_arguments(parser, config)
    sync_target_default = config.get("mask_polygons.sync_component_target", 50)
    parser.add_argument(
        "--sync-target",
        type=int,
        default=sync_target_default,
        help=f"Minimum bright components to consider a frame a sync event (default: {sync_target_default})",
    )
    return parser.parse_args()


def load_cycle_config(path: Path) -> list[dict]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            config = json.load(handle)
    except OSError as exc:
        raise SystemExit(f"Failed to read {path}: {exc}")
    if not isinstance(config, dict) or "videos" not in config:
        raise SystemExit("Configuration file must contain a 'videos' key")
    videos = config["videos"]
    if not isinstance(videos, list):
        raise SystemExit("'videos' must be a list")
    if not videos:
        raise SystemExit("Configuration contains no videos")
    return videos


def save_config(path: Path, videos: list[dict]) -> None:
    try:
        with path.open("w", encoding="utf-8") as handle:
            config = {"videos": videos}
            json.dump(config, handle, indent=2)
    except OSError as exc:
        raise SystemExit(f"Failed to write {path}: {exc}")


def clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))


def normalise_vertices(vertices: Iterable[Iterable[float]]) -> list[list[float]]:
    return [[float(x), float(y)] for (x, y) in vertices]


@dataclass
class PolygonEditor:
    frame: np.ndarray
    vertices: list[list[float]]
    persist: Callable[[list[list[float]]], None]
    display_config: DisplayConfig
    video_path: Optional[Path] = None
    frame_number: int = 0
    fps: float = 30.0

    def __post_init__(self) -> None:
        self.height, self.width = self.frame.shape[:2]
        self.window_name = "Mask Polygon Editor"
        self.drag_index: Optional[int] = None
        self.pending_menu_index: Optional[int] = None
        self.last_saved = normalise_vertices(self.vertices)
        self.need_redraw = True
        self.display_scale = 1.0
        self.video_capture: Optional[cv2.VideoCapture] = None
        if self.video_path:
            self.video_capture = cv2.VideoCapture(str(self.video_path))

    def run(self) -> list[list[float]]:
        cv2.namedWindow(self.window_name, cv2.WINDOW_NORMAL)
        cv2.setMouseCallback(self.window_name, self._on_mouse)

        try:
            while True:
                if self.need_redraw:
                    self._draw()
                    self.need_redraw = False

                key = cv2.waitKeyEx(50)
                if key in (-1, 255):
                    if cv2.getWindowProperty(self.window_name, cv2.WND_PROP_VISIBLE) < 1:
                        break
                elif key in (27, ord("q"), ord("Q")):
                    break
                elif key in (13, 10):  # Enter key
                    break
                elif key in (2424832, 81):  # Left arrow
                    if self.video_capture:
                        self._load_frame(-1)
                        self.need_redraw = True
                elif key in (2555904, 83):  # Right arrow
                    if self.video_capture:
                        self._load_frame(1)
                        self.need_redraw = True

                if self.pending_menu_index is not None:
                    self._handle_vertex_menu(self.pending_menu_index)
                    self.pending_menu_index = None
                    self.need_redraw = True
        finally:
            if self.video_capture:
                self.video_capture.release()
            cv2.destroyWindow(self.window_name)

        return normalise_vertices(self.vertices)

    def _on_mouse(self, event: int, x: int, y: int, _flags: int, _userdata: Optional[object]) -> None:
        # Convert display coordinates back to original frame coordinates
        orig_x = int(x / self.display_scale)
        orig_y = int(y / self.display_scale)
        
        if event == cv2.EVENT_LBUTTONDOWN:
            hit = self._hit_test_vertex(orig_x, orig_y)
            if hit is not None:
                self.drag_index = hit
        elif event == cv2.EVENT_MOUSEMOVE and self.drag_index is not None:
            self._update_vertex(self.drag_index, orig_x, orig_y)
            self.need_redraw = True
        elif event == cv2.EVENT_LBUTTONUP and self.drag_index is not None:
            self._update_vertex(self.drag_index, orig_x, orig_y)
            self._persist_if_changed()
            self.drag_index = None
            self.need_redraw = True
        elif event == cv2.EVENT_RBUTTONDOWN:
            hit = self._hit_test_vertex(orig_x, orig_y)
            if hit is not None:
                self.pending_menu_index = hit

    def _update_vertex(self, idx: int, x: int, y: int) -> None:
        self.vertices[idx][0] = clamp(x, 0, self.width - 1)
        self.vertices[idx][1] = clamp(y, 0, self.height - 1)

    def _draw(self) -> None:
        canvas = self.frame.copy()
        pts = np.array(self.vertices, dtype=np.int32)
        if len(pts) >= 2:
            cv2.polylines(canvas, [pts], isClosed=True, color=OVERLAY_COLOR, thickness=2)

        for idx, (x, y) in enumerate(pts):
            color = ACTIVE_VERTEX_COLOR if idx == self.drag_index else OVERLAY_COLOR
            cv2.circle(canvas, (int(x), int(y)), VERTEX_RADIUS_PX, color, thickness=-1)
            cv2.putText(
                canvas,
                str(idx + 1),
                (int(x) + 6, int(y) - 6),
                FONT,
                0.4,
                TEXT_COLOR,
                1,
                lineType=cv2.LINE_AA,
            )

        # Scale the image first
        canvas_scaled, self.display_scale = scale_frame_for_display(canvas, self.display_config.max_window_size)
        
        # Now add instructions on the scaled image
        instructions = [
            "Drag: move vertex",
            "Right-click: vertex menu",
            "Left/Right: change frame" if self.video_path else "",
            f"Frame: {self.frame_number}" if self.video_path else "",
            "Enter: finish    Esc: cancel",
        ]
        instructions = [i for i in instructions if i]  # Filter out empty strings
        overlay = canvas_scaled.copy()
        top = HUD_PADDING
        bottom = top + HUD_PADDING * 2 + HUD_LINE_HEIGHT * len(instructions)
        right = 320
        cv2.rectangle(overlay, (HUD_PADDING, top), (right, bottom), HUD_BACKGROUND_COLOR, -1)
        blended = cv2.addWeighted(overlay, 0.35, canvas_scaled, 0.65, 0)
        for idx, text in enumerate(instructions):
            y_pos = top + HUD_PADDING + (idx + 1) * HUD_LINE_HEIGHT
            cv2.putText(
                blended,
                text,
                (HUD_PADDING + 10, y_pos),
                FONT,
                FONT_SCALE,
                TEXT_COLOR,
                FONT_THICKNESS,
                lineType=cv2.LINE_AA,
            )

        cv2.imshow(self.window_name, blended)

    def _hit_test_vertex(self, x: int, y: int) -> Optional[int]:
        threshold_sq = (VERTEX_RADIUS_PX * 1.5) ** 2
        for idx, (vx, vy) in enumerate(self.vertices):
            dx = vx - x
            dy = vy - y
            if dx * dx + dy * dy <= threshold_sq:
                return idx
        return None

    def _handle_vertex_menu(self, idx: int) -> None:
        print(f"\nVertex {idx + 1} selected. Options:")
        options = [("a", "Add vertex after"), ("b", "Add vertex before"), ("c", "Cancel")]
        if len(self.vertices) > 3:
            options.insert(0, ("d", "Delete vertex"))

        for key, label in options:
            print(f"  {key}) {label}")

        choice = input("Choose an option: ").strip().lower()
        if not choice:
            return

        if choice == "d" and any(opt[0] == "d" for opt in options):
            removed = self.vertices.pop(idx)
            print(f"Removed vertex at ({removed[0]:.1f}, {removed[1]:.1f})")
            self._persist_if_changed(force=True)
            return

        if choice == "a":
            next_idx = (idx + 1) % len(self.vertices)
            new_vertex = self._midpoint(self.vertices[idx], self.vertices[next_idx])
            self.vertices.insert(next_idx, new_vertex)
            print(f"Inserted vertex after index {idx + 1}")
            self._persist_if_changed(force=True)
            return

        if choice == "b":
            prev_idx = (idx - 1) % len(self.vertices)
            new_vertex = self._midpoint(self.vertices[idx], self.vertices[prev_idx])
            self.vertices.insert(idx, new_vertex)
            print(f"Inserted vertex before index {idx + 1}")
            self._persist_if_changed(force=True)
            return

    def _midpoint(self, first: Iterable[float], second: Iterable[float]) -> list[float]:
        fx, fy = first
        sx, sy = second
        return [float((fx + sx) / 2.0), float((fy + sy) / 2.0)]

    def _load_frame(self, offset: int) -> None:
        """Load a different frame from the video."""
        if not self.video_capture or not self.video_capture.isOpened():
            return
        
        new_frame_number = max(0, self.frame_number + offset)
        
        # For forward navigation, just read next frame if offset is 1
        if offset == 1 and new_frame_number == self.frame_number + 1:
            ret, frame = self.video_capture.read()
        else:
            # For larger jumps or backward, seek
            self.video_capture.set(cv2.CAP_PROP_POS_FRAMES, new_frame_number)
            ret, frame = self.video_capture.read()
        
        if ret and frame is not None:
            self.frame = frame
            self.frame_number = new_frame_number
            self.height, self.width = frame.shape[:2]
            time_sec = new_frame_number / self.fps if self.fps > 0 else 0.0
            print(f"Frame {new_frame_number} (time {time_sec:.2f}s)")

    def _persist_if_changed(self, force: bool = False) -> None:
        current = normalise_vertices(self.vertices)
        if force or current != self.last_saved:
            self.persist(current)
            self.last_saved = current


def ensure_polygon(vertices: Optional[Iterable[Iterable[float]]], frame_shape: tuple[int, int]) -> list[list[float]]:
    if vertices:
        return normalise_vertices(vertices)
    height, width = frame_shape[:2]
    padding_x = width * 0.1
    padding_y = height * 0.1
    return normalise_vertices(
        [
            [padding_x, padding_y],
            [width - padding_x, padding_y],
            [width - padding_x, height - padding_y],
            [padding_x, height - padding_y],
        ]
    )


def main() -> int:
    args = parse_args()
    project_dir = args.projects_root / args.project
    config_path = project_dir / "config.json"
    
    config = load_config()
    display_config = DisplayConfig(config)
    
    if not config_path.exists():
        print(f"Config not found for project '{args.project}' at {config_path}")
        return 1

    videos = load_cycle_config(config_path)
    target_indices = choose_videos(videos, args.video)

    for idx in target_indices:
        video = videos[idx]
        filename = video.get("filename")
        if not isinstance(filename, str):
            print(f"video {idx + 1}: missing filename; skipping")
            continue

        video_path = project_dir / filename
        if not video_path.exists():
            print(f"video {idx + 1}: {video_path} not found; skipping")
            continue

        frame, frame_time = find_sync_frame(video_path, video, args.sync_target)
        if frame is None:
            continue

        polygon = ensure_polygon(video.get("mask_polygon"), frame.shape)
        
        # Get frame rate and calculate frame number
        cap = cv2.VideoCapture(str(video_path))
        fps = float(video.get("frame_rate") or cap.get(cv2.CAP_PROP_FPS) or 30.0)
        cap.release()
        frame_number = int(frame_time * fps)

        def persist(updated: list[list[float]]) -> None:
            video["mask_polygon"] = updated
            save_config(config_path, videos)
            print(f"video {idx + 1}: saved polygon with {len(updated)} vertices")

        editor = PolygonEditor(frame, polygon, persist, display_config, video_path, frame_number, fps)
        final_polygon = editor.run()
        video["mask_polygon"] = final_polygon
        save_config(config_path, videos)

    print("Mask editing complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
