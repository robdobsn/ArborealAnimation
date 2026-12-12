"""Flames animation: project a fire video onto the LED point cloud."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .base import Animation, AnimationMetadata, ParamDef
from .factory import AnimationRegistry

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _FlamesMetadata(AnimationMetadata):
    pass


@AnimationRegistry.register
class FlamesAnimation(Animation):
    """Project a fire/flames video onto the 3D LED point cloud.

    The video is treated as a texture.  Each LED's 3D position is mapped
    to a UV coordinate on the video frame:

    * **V (vertical)** — the LED's normalised height in the tree maps
      directly to the video row (bottom of tree  →  bottom of video).
    * **U (horizontal)** — the LED's angular position around the tree
      centre (atan2 of X, Y) is used.  A slowly-rotating offset means
      the flame texture sweeps around the tree over time, giving volume.

    The video loops seamlessly.  Multiple projection layers blended from
    different angular offsets fill the tree more evenly.
    """

    metadata = _FlamesMetadata(
        name="flames",
        description="Project a fire video onto the LED tree as a 3D texture.",
        parameters={
            "video_path": "Absolute path to the flame/fire video file.",
            "rotation_speed": "How fast the projection rotates around the tree (rev/s).",
            "n_layers": "Number of projection layers blended together.",
            "brightness": "Overall brightness multiplier.",
        },
        param_defs=[
            ParamDef("rotation_speed", "Rotation Speed", "float", 0.05, 0.0, 1.0, 0.01,
                     "Projection rotation speed (revolutions per second)"),
            ParamDef("n_layers", "Layers", "int", 3, 1, 6, 1,
                     "Number of projection layers blended together"),
            ParamDef("brightness", "Brightness", "float", 1.0, 0.1, 3.0, 0.05,
                     "Overall brightness multiplier"),
        ],
    )

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------

    def configure(self, **kwargs: Any) -> None:
        _default_video = str(Path(__file__).parent / "10207464-hd_1080_1920_25fps.mp4")
        self.video_path: str = str(kwargs.get("video_path", _default_video))
        self.rotation_speed: float = float(kwargs.get("rotation_speed", 0.05))
        self.n_layers: int = max(1, int(kwargs.get("n_layers", 3)))
        self.brightness: float = max(0.01, float(kwargs.get("brightness", 1.0)))

        # LED geometry --------------------------------------------------
        self.positions: np.ndarray = np.asarray(self.led_positions, dtype=float)
        n = len(self.positions)
        if n == 0:
            self._frames: np.ndarray = np.empty(0)
            return

        z = self.positions[:, 2]
        z_min, z_max = float(z.min()), float(z.max())
        z_range = z_max - z_min if z_max > z_min else 1.0

        # Normalised height 0 (bottom) → 1 (top) for each LED
        self._v: np.ndarray = (z - z_min) / z_range

        # Angular position around tree centre — normalised to [0, 1)
        cx = float(np.mean(self.positions[:, 0]))
        cy = float(np.mean(self.positions[:, 1]))
        angles = np.arctan2(self.positions[:, 1] - cy,
                            self.positions[:, 0] - cx)  # −π … π
        self._angle_norm: np.ndarray = (angles / (2.0 * np.pi)) % 1.0  # 0 … 1

        # Load video frames ---------------------------------------------
        self._frames = self._load_video(self.video_path)
        self._n_frames = len(self._frames)
        self._video_fps: float = 30.0  # fallback; overwritten in _load_video

    # ------------------------------------------------------------------
    # Video loading
    # ------------------------------------------------------------------

    def _load_video(self, path: str) -> np.ndarray:
        """Load all video frames, downscaled, as float32 RGB [0,1]."""
        try:
            import cv2
        except ImportError:
            logger.error("opencv-python-headless is required for the flames animation")
            return np.zeros((1, 16, 16, 3), dtype=np.float32)

        cap = cv2.VideoCapture(path)
        if not cap.isOpened():
            logger.error("Cannot open video: %s (download it as described in the README, "
                         "from https://www.pexels.com/video/10207464/)", path)
            return np.zeros((1, 16, 16, 3), dtype=np.float32)

        self._video_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        # Target size for lookup — small is fine, we only need per-LED
        # samples.  128 wide keeps memory reasonable.
        target_w = 128
        orig_w = cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 504
        orig_h = cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 900
        scale = target_w / orig_w
        target_h = max(1, int(orig_h * scale))

        frames = []
        while True:
            ret, frame = cap.read()
            if not ret:
                break
            # BGR → RGB, resize, normalise
            frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            frame = cv2.resize(frame, (target_w, target_h),
                               interpolation=cv2.INTER_AREA)
            frames.append(frame.astype(np.float32) / 255.0)
        cap.release()

        if not frames:
            logger.error("No frames decoded from: %s", path)
            return np.zeros((1, target_h, target_w, 3), dtype=np.float32)

        logger.info("Flames: loaded %d frames (%dx%d) from %s",
                     len(frames), target_w, target_h, Path(path).name)
        return np.stack(frames)  # (F, H, W, 3)

    # ------------------------------------------------------------------
    # Frame update
    # ------------------------------------------------------------------

    def update(self, elapsed: float, dt: float) -> np.ndarray:
        n = len(self.positions)
        if n == 0 or self._n_frames == 0:
            return np.zeros((0, 3), dtype=np.float32)

        # Current video frame (loop)
        frame_idx = int((elapsed * self._video_fps) % self._n_frames)
        tex = self._frames[frame_idx]
        h, w, _ = tex.shape

        # Vertical coordinate: LED normalised height → row
        # Video bottom = tree bottom, so invert V (row 0 = top of image)
        row = np.clip(((1.0 - self._v) * (h - 1)).astype(int), 0, h - 1)

        # Blend N layers, each offset by 1/N of a full rotation
        rgb = np.zeros((n, 3), dtype=np.float32)
        for layer_i in range(self.n_layers):
            offset = self.rotation_speed * elapsed + layer_i / self.n_layers
            u = (self._angle_norm + offset) % 1.0
            col = np.clip((u * (w - 1)).astype(int), 0, w - 1)
            # Sample the texture
            rgb += tex[row, col]

        # Average across layers and apply brightness
        rgb *= self.brightness / self.n_layers
        return np.clip(rgb, 0.0, 1.0)
