from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .base import Animation, AnimationMetadata, ParamDef, color_param
from .factory import AnimationRegistry

_HEADROOM_MM = 500.0     # flakes start up to this far above the tree


@dataclass(frozen=True)
class _SnowMetadata(AnimationMetadata):
    pass


@AnimationRegistry.register
class SnowAnimation(Animation):
    """Soft snowflakes drifting down through the tree, over a cold glow with the odd glint.

    Each flake is a ball of light much bigger than the gaps between LEDs, so
    it shows as a soft patch sliding down from LED to LED.  Flakes fall where
    there are LEDs to show them.
    """

    metadata = _SnowMetadata(
        name="snow",
        description="Soft snowflakes drift down through the tree.",
        parameters={
            "flakes": "Number of snowflakes falling at once",
            "fall_mm_s": "How fast the flakes fall",
            "flake_mm": "Size of a flake",
            "glow": "Brightness of the cold background glow",
            "base_color": "Colour of the background glow (RGB 0-255)",
        },
        param_defs=[
            ParamDef("flakes", "Snowflakes", "int", 45, 5, 150, 1, "Number of snowflakes falling at once"),
            ParamDef("fall_mm_s", "Fall Speed (mm/s)", "float", 450.0, 50.0, 2000.0, 10.0, "How fast the flakes fall"),
            ParamDef("flake_mm", "Flake Size (mm)", "float", 300.0, 100.0, 600.0, 10.0, "Size of a flake"),
            ParamDef("glow", "Background Glow", "float", 0.05, 0.0, 0.5, 0.01, "Brightness of the cold background glow"),
            ParamDef("base_color", "Glow Colour", "color", [40, 90, 255], description="Colour of the background glow"),
        ],
    )

    def configure(self, **kwargs: Any) -> None:  # type: ignore[override]
        n = max(1, int(float(kwargs.get("flakes", 45))))
        self.fall = max(1.0, float(kwargs.get("fall_mm_s", 450.0)))
        self.size = max(20.0, float(kwargs.get("flake_mm", 300.0)))
        glow = float(np.clip(float(kwargs.get("glow", 0.05)), 0.0, 1.0))
        base = color_param(kwargs.get("base_color"), [40, 90, 255])

        tree = self.tree
        self.rng = np.random.default_rng(kwargs.get("seed"))
        self.xyz = tree.positions.astype(np.float32)
        self.background = (tree.evenness(1.0) * glow)[:, None] * base[None, :]
        self.glint = np.zeros(len(tree), dtype=np.float32)
        if not len(tree):
            self.flakes = np.zeros((0, 3))
            return
        self.bottom = float(tree.positions[:, 2].min())
        self.top = float(tree.positions[:, 2].max())
        self.column_chance = tree.weight
        self.flakes = self._columns(n)
        self.flakes[:, 2] = self.rng.uniform(self.bottom, self.top + _HEADROOM_MM, n)      # start spread through the tree
        self.speed = self.fall * self.rng.uniform(0.7, 1.3, n)
        self.sway_phase = self.rng.uniform(0.0, 2.0 * np.pi, n)

    def _columns(self, n: int) -> np.ndarray:
        """Starting points above LEDs picked evenly through space, so every flake passes some."""
        rows = self.rng.choice(len(self.xyz), n, p=self.column_chance)
        start = self.xyz[rows].astype(float) + self.rng.normal(0.0, 80.0, (n, 3))
        start[:, 2] = self.top + self.rng.uniform(0.0, _HEADROOM_MM, n)
        return start

    def update(self, elapsed: float, dt: float) -> np.ndarray:  # type: ignore[override]
        dt = max(dt, 0.0)
        n = len(self.xyz)
        if n == 0:
            return np.zeros((0, 3), dtype=np.float32)
        self.flakes[:, 2] -= self.speed * dt
        self.flakes[:, 0] += 60.0 * np.cos(0.8 * elapsed + self.sway_phase) * dt
        landed = self.flakes[:, 2] < self.bottom - self.size
        if landed.any():
            self.flakes[landed] = self._columns(int(landed.sum()))

        away = np.linalg.norm(self.xyz[:, None, :] - self.flakes[None, :, :].astype(np.float32), axis=2)
        snow = np.clip(1.0 - away / self.size, 0.0, 1.0).max(axis=1)
        # The odd glint, as if off settled snow.
        self.glint *= np.exp(-dt / 0.5)
        self.glint[self.rng.random(n) < 4.0 * dt * self.column_chance] = 0.8
        return np.clip(self.background + np.maximum(snow, self.glint)[:, None], 0.0, 1.0).astype(np.float32)
