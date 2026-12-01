"""Camera pose utilities shared across locate tools and the simulator."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class CameraPose:
    position: np.ndarray
    rotation: np.ndarray  # 3x3 matrix mapping camera -> world coordinates
    fx: float
    fy: float
    cx: float
    cy: float
    frame_size: tuple[int, int]
    lowest_led_height_mm: float
    highest_led_height_mm: float
    led_span_mm: float


def load_camera_pose(
    video: dict,
    project_dir: "Path",
    target_height_mm: float,
    fov_deg: float,
) -> CameraPose:
    """Build a CameraPose from a video config entry.

    Opens the video file briefly to read frame dimensions, then computes
    intrinsics from *fov_deg* and extrinsics from the config metadata.
    """
    from pathlib import Path  # deferred to keep module-level imports light

    filename = video.get("filename")
    if not isinstance(filename, str):
        raise ValueError("Video missing filename")

    video_path = Path(project_dir) / filename
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError(f"Cannot open video: {video_path}")

    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()

    fov_rad = np.deg2rad(fov_deg)
    fx = (width / 2.0) / np.tan(fov_rad / 2.0)
    fy = fx
    cx = width / 2.0
    cy = height / 2.0

    camera_height_mm = float(video.get("camera_height_mm", 1200.0))
    camera_distance_mm = float(video.get("camera_distance_mm", 1000.0))
    camera_angle_deg = float(video.get("camera_angle_deg", 0.0))
    lowest_led_height_mm = float(video.get("lowest_led_height_mm", 0.0))
    highest_led_height_mm = float(video.get("highest_led_height_mm", 3000.0))
    led_span_mm = float(video.get("led_span_mm", 5000.0))

    # Map convention (set by the parallel pipeline's Phase 4): a camera with
    # camera_angle_deg = θ measures the horizontal direction (cos θ, sin θ)
    # across its image, left to right.  It therefore looks along
    # (-sin θ, cos θ) and stands at the opposite bearing, θ - 90°.
    angle_rad = np.deg2rad(camera_angle_deg)
    camera_pos = np.array([
        camera_distance_mm * np.sin(angle_rad),
        -camera_distance_mm * np.cos(angle_rad),
        camera_height_mm,
    ], dtype=float)

    target_pos = np.array([0.0, 0.0, target_height_mm], dtype=float)
    forward = target_pos - camera_pos
    forward /= np.linalg.norm(forward)

    world_up = np.array([0.0, 0.0, 1.0], dtype=float)
    right = np.cross(forward, world_up)
    if np.linalg.norm(right) < 1e-6:
        right = np.array([1.0, 0.0, 0.0], dtype=float)
    else:
        right /= np.linalg.norm(right)

    up = np.cross(right, forward)
    up /= np.linalg.norm(up)

    rotation = np.column_stack([right, -up, forward])

    return CameraPose(
        position=camera_pos,
        rotation=rotation,
        fx=fx,
        fy=fy,
        cx=cx,
        cy=cy,
        frame_size=(width, height),
        lowest_led_height_mm=lowest_led_height_mm,
        highest_led_height_mm=highest_led_height_mm,
        led_span_mm=led_span_mm,
    )
