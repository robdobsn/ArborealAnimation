from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .base import Animation, AnimationMetadata, ParamDef, color_param
from .factory import AnimationRegistry

_ATTACK_S = 0.08   # time for a sparkle to reach full brightness


@dataclass(frozen=True)
class _TwinkleMetadata(AnimationMetadata):
    pass


@AnimationRegistry.register
class TwinkleAnimation(Animation):
    """Sparkles spread evenly through the tree.

    Picking LEDs at random would put most of the sparkles on the trunk, where
    most of the LEDs are.  Here an LED in a crowded spot sparkles less often,
    so the sparkles are spread evenly through space.
    """

    metadata = _TwinkleMetadata(
        name="twinkle",
        description="Sparkles spread evenly through the tree, over a soft glow.",
        parameters={
            "rate_hz": "New sparkles per second over the whole tree",
            "fade_s": "How long a sparkle takes to fade",
            "glow": "Brightness of the steady background glow",
            "base_color": "Glow colour, and the colour sparkles fade to (RGB 0-255)",
            "sparkle_color": "Colour of a fresh sparkle (RGB 0-255)",
        },
        param_defs=[
            ParamDef("rate_hz", "Sparkles per Second", "float", 60.0, 1.0, 400.0, 1.0, "New sparkles per second over the whole tree"),
            ParamDef("fade_s", "Fade Time (s)", "float", 0.8, 0.1, 5.0, 0.1, "How long a sparkle takes to fade"),
            ParamDef("glow", "Background Glow", "float", 0.06, 0.0, 0.5, 0.01, "Brightness of the steady background glow"),
            ParamDef("base_color", "Glow Colour", "color", [255, 150, 40], description="Glow colour, and the colour sparkles fade to"),
            ParamDef("sparkle_color", "Sparkle Colour", "color", [255, 255, 255], description="Colour of a fresh sparkle"),
        ],
    )

    def configure(self, **kwargs: Any) -> None:  # type: ignore[override]
        self.rate_hz = max(0.0, float(kwargs.get("rate_hz", 60.0)))
        self.fade_s = max(0.02, float(kwargs.get("fade_s", 0.8)))
        self.glow = float(np.clip(float(kwargs.get("glow", 0.06)), 0.0, 1.0))
        self.base = color_param(kwargs.get("base_color"), [255, 150, 40])
        self.sparkle = color_param(kwargs.get("sparkle_color"), [255, 255, 255])

        tree = self.tree
        self.rng = np.random.default_rng(kwargs.get("seed"))
        self.chance = tree.weight                                   # sums to 1: share of the sparkles each LED gets
        self.glow_gain = tree.evenness(1.0) * self.glow
        self.energy = np.zeros(len(tree), dtype=np.float32)         # falls from 1 as a sparkle fades
        self.shown = np.zeros(len(tree), dtype=np.float32)          # energy with the sharp start softened

    def update(self, elapsed: float, dt: float) -> np.ndarray:  # type: ignore[override]
        dt = max(dt, 0.0)
        self.energy *= np.exp(-dt / self.fade_s)
        self.energy[self.rng.random(len(self.energy)) < self.rate_hz * dt * self.chance] = 1.0
        rising = self.energy > self.shown
        self.shown = np.where(rising, self.shown + (self.energy - self.shown) * min(1.0, dt / _ATTACK_S), self.energy)

        # A fresh sparkle is the sparkle colour; as it fades it turns to the base colour.
        fresh = self.shown[:, None] ** 2
        colour = fresh * self.sparkle[None, :] + (1.0 - fresh) * self.base[None, :]
        rgb = self.shown[:, None] * colour + self.glow_gain[:, None] * self.base[None, :]
        return np.clip(rgb, 0.0, 1.0).astype(np.float32)
