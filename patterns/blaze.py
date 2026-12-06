from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .base import Animation, AnimationMetadata, ParamDef
from .factory import AnimationRegistry
from .tree_geometry import ValueNoise


def fire_colors(heat: np.ndarray) -> np.ndarray:
    """Colour of fire at each heat 0-1: black, red, orange, yellow, near white."""
    return np.column_stack([
        np.clip(heat * 2.5, 0.0, 1.0),
        np.clip(heat * 2.5 - 0.9, 0.0, 1.0) * 0.85,
        np.clip(heat * 2.5 - 1.9, 0.0, 1.0) * 0.5,
    ]).astype(np.float32)


@dataclass(frozen=True)
class _BlazeMetadata(AnimationMetadata):
    pass


@AnimationRegistry.register
class BlazeAnimation(Animation):
    """Fire as a field in space: heat that rises, flickers and fades with height.

    Every LED samples the same smooth, upward-moving field, so LEDs near each
    other agree and the flames hold together across the gaps between them.
    """

    metadata = _BlazeMetadata(
        name="blaze",
        description="Fire rising through the tree as one coherent field.",
        parameters={
            "flame_height": "How far up the tree the flames reach (1 = to the top)",
            "rise_speed_mm_s": "How fast the flames climb",
            "flame_size_mm": "Size of the flickering shapes",
            "evenness": "How much the crowded trunk is dimmed (0 = not at all)",
            "brightness": "Overall brightness",
        },
        param_defs=[
            ParamDef("flame_height", "Flame Height", "float", 0.8, 0.2, 1.5, 0.05, "How far up the tree the flames reach (1 = to the top)"),
            ParamDef("rise_speed_mm_s", "Rise Speed (mm/s)", "float", 1200.0, 100.0, 4000.0, 50.0, "How fast the flames climb"),
            ParamDef("flame_size_mm", "Flame Size (mm)", "float", 500.0, 200.0, 1500.0, 50.0, "Size of the flickering shapes"),
            ParamDef("evenness", "Trunk Dimming", "float", 0.5, 0.0, 1.0, 0.05, "How much the crowded trunk is dimmed"),
            ParamDef("brightness", "Brightness", "float", 1.0, 0.1, 1.0, 0.05, "Overall brightness"),
        ],
    )

    def configure(self, **kwargs: Any) -> None:  # type: ignore[override]
        self.flame_height = max(0.05, float(kwargs.get("flame_height", 0.8)))
        self.rise_speed = float(kwargs.get("rise_speed_mm_s", 1200.0))
        self.size = max(50.0, float(kwargs.get("flame_size_mm", 500.0)))
        self.brightness = float(np.clip(float(kwargs.get("brightness", 1.0)), 0.0, 1.0))

        tree = self.tree
        self.xyz = tree.positions.astype(np.float32)
        top = float(tree.height.max()) if len(tree) else 1.0
        self.level = (tree.height / max(top, 1.0)).astype(np.float32)   # 0 at the ground, 1 at the top
        self.round_trunk = np.column_stack([np.cos(tree.angle), np.sin(tree.angle)]).astype(np.float32)
        self.gain = tree.evenness(float(kwargs.get("evenness", 0.5))) * self.brightness
        self.noise = ValueNoise(seed=7)

    def heat(self, elapsed: float) -> np.ndarray:
        """Heat of each LED, 0 (out) to 1 (white hot)."""
        n = len(self.xyz)
        if n == 0:
            return np.zeros(0, dtype=np.float32)
        rise = self.rise_speed * elapsed
        coarse = self.xyz / self.size
        coarse[:, 2] -= rise / self.size
        fine = self.xyz / (0.45 * self.size) + 11.3
        fine[:, 2] -= 1.6 * rise / (0.45 * self.size)
        flicker = 0.65 * self.noise(coarse) + 0.35 * self.noise(fine)           # 0..1, moving upwards

        # Tongues: the height the flames reach varies round the trunk and in time.
        tongue = self.noise(np.column_stack([1.5 * self.round_trunk + 5.0, np.full(n, 0.6 * elapsed, dtype=np.float32)]))
        reach = self.flame_height * (0.55 + 0.9 * tongue)
        body = np.clip(1.0 - self.level / reach, 0.0, 1.0)                      # 1 at the ground, 0 at the flame top
        return np.clip(body * (0.15 + 1.3 * flicker) + 0.25 * body * body, 0.0, 1.0)

    def update(self, elapsed: float, dt: float) -> np.ndarray:  # type: ignore[override]
        return (fire_colors(self.heat(elapsed)) * self.gain[:, None]).astype(np.float32)
