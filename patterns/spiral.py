from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .base import Animation, AnimationMetadata, ParamDef, color_param
from .factory import AnimationRegistry


@dataclass(frozen=True)
class _SpiralMetadata(AnimationMetadata):
    pass


@AnimationRegistry.register
class SpiralAnimation(Animation):
    """Candy-cane stripes winding up the tree and turning, like a barber's pole.

    A stripe is set by an LED's angle round the trunk and its height, so the
    stripes wrap round trunk and branches alike.
    """

    metadata = _SpiralMetadata(
        name="spiral",
        description="Candy-cane stripes wind up the tree and turn like a barber's pole.",
        parameters={
            "stripes": "Number of stripes of each colour",
            "pitch_mm": "Height a stripe climbs in one turn round the tree",
            "speed_rev_s": "Turns per second (negative turns the other way)",
            "color_a": "First stripe colour (RGB 0-255)",
            "color_b": "Second stripe colour (RGB 0-255)",
            "evenness": "How much the crowded trunk is dimmed (0 = not at all)",
        },
        param_defs=[
            ParamDef("stripes", "Stripes", "int", 2, 1, 6, 1, "Number of stripes of each colour"),
            ParamDef("pitch_mm", "Pitch (mm)", "float", 2500.0, 500.0, 8000.0, 100.0, "Height a stripe climbs in one turn round the tree"),
            ParamDef("speed_rev_s", "Speed (turns/s)", "float", 0.25, -2.0, 2.0, 0.05, "Turns per second (negative turns the other way)"),
            ParamDef("color_a", "Colour 1", "color", [255, 0, 0], description="First stripe colour"),
            ParamDef("color_b", "Colour 2", "color", [255, 255, 255], description="Second stripe colour"),
            ParamDef("evenness", "Trunk Dimming", "float", 0.5, 0.0, 1.0, 0.05, "How much the crowded trunk is dimmed"),
        ],
    )

    def configure(self, **kwargs: Any) -> None:  # type: ignore[override]
        stripes = max(1, int(float(kwargs.get("stripes", 2))))
        pitch = max(50.0, float(kwargs.get("pitch_mm", 2500.0)))
        self.rate = stripes * float(kwargs.get("speed_rev_s", 0.25))
        self.color_a = color_param(kwargs.get("color_a"), [255, 0, 0])
        self.color_b = color_param(kwargs.get("color_b"), [255, 255, 255])

        tree = self.tree
        self.phase = (stripes * (tree.angle / (2.0 * np.pi) - tree.height / pitch)).astype(np.float32)
        self.gain = tree.evenness(float(kwargs.get("evenness", 0.5)))[:, None]

    def update(self, elapsed: float, dt: float) -> np.ndarray:  # type: ignore[override]
        wave = np.sin(2.0 * np.pi * (self.phase - self.rate * elapsed))
        mix = np.clip(0.5 + 2.0 * wave, 0.0, 1.0)[:, None]         # mostly one colour or the other, soft between
        return ((self.color_a * mix + self.color_b * (1.0 - mix)) * self.gain).astype(np.float32)
