from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from .base import Animation, AnimationMetadata, ParamDef
from .factory import AnimationRegistry


@dataclass(frozen=True)
class _FlashMetadata(AnimationMetadata):
    pass


@AnimationRegistry.register
class SimpleFlashAnimation(Animation):
    metadata = _FlashMetadata(
        name="simple_flash",
        description="Toggle all LEDs on and off at a fixed rate.",
        parameters={
            "base_color": "Base colour of LEDs (RGB 0-255)",
            "color_variation": "Amount of random colour variation (0-1)",
        },
        param_defs=[
            ParamDef("base_color", "LED Colour", "color", [255, 255, 255], description="Base colour of LEDs"),
            ParamDef("color_variation", "Colour Variation", "float", 0.0, 0.0, 1.0, 0.05, "Amount of random colour variation"),
        ],
    )

    def configure(self, **kwargs: Any) -> None:  # type: ignore[override]
        self.rate_hz = float(kwargs.get("rate_hz", 1.0))
        self.rate_hz = max(self.rate_hz, 0.1)

        base_color_raw = kwargs.get("base_color", [255, 255, 255])
        if isinstance(base_color_raw, (list, tuple)) and len(base_color_raw) == 3:
            self.base_color_float = np.array(base_color_raw, dtype=float) / 255.0
        else:
            self.base_color_float = np.array([1.0, 1.0, 1.0])

        self.color_variation = float(np.clip(float(kwargs.get("color_variation", 0.0)), 0.0, 1.0))

    def update(self, elapsed: float, dt: float) -> np.ndarray:  # type: ignore[override]
        phase = (elapsed * self.rate_hz) % 1.0
        value = 1.0 if phase < 0.5 else 0.0
        n = len(self.led_positions)
        rgb = np.tile(self.base_color_float, (n, 1)) * value
        if value > 0 and self.color_variation > 0:
            variation = np.random.uniform(-self.color_variation, self.color_variation, (n, 3))
            rgb = np.clip(rgb + variation, 0.0, 1.0)
        return rgb.astype(np.float32)
