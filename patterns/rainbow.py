from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .base import Animation, AnimationMetadata, ParamDef, hue_color
from .factory import AnimationRegistry


@dataclass(frozen=True)
class _RainbowMetadata(AnimationMetadata):
    pass


@AnimationRegistry.register
class RainbowAnimation(Animation):
    """Rainbow colours flowing up the trunk and out along every branch.

    The colour depends on an LED's distance from the ground along the tree, so
    bands of colour travel out to the branch tips together, whatever the
    branches' shape.
    """

    metadata = _RainbowMetadata(
        name="rainbow",
        description="Rainbow colours flow from the roots out along every branch.",
        parameters={
            "band_mm": "Length of one full rainbow along the tree",
            "speed_mm_s": "How fast the colours flow outwards (negative flows inwards)",
            "whiteness": "How pastel the colours are (0 = pure)",
            "evenness": "How much the crowded trunk is dimmed (0 = not at all)",
        },
        param_defs=[
            ParamDef("band_mm", "Rainbow Length (mm)", "float", 3500.0, 500.0, 10000.0, 100.0, "Length of one full rainbow along the tree"),
            ParamDef("speed_mm_s", "Flow Speed (mm/s)", "float", 800.0, -4000.0, 4000.0, 50.0, "How fast the colours flow outwards"),
            ParamDef("whiteness", "Pastel", "float", 0.0, 0.0, 0.8, 0.05, "How pastel the colours are (0 = pure)"),
            ParamDef("evenness", "Trunk Dimming", "float", 0.5, 0.0, 1.0, 0.05, "How much the crowded trunk is dimmed"),
        ],
    )

    def configure(self, **kwargs: Any) -> None:  # type: ignore[override]
        self.band = max(50.0, float(kwargs.get("band_mm", 3500.0)))
        self.speed = float(kwargs.get("speed_mm_s", 800.0))
        self.whiteness = float(np.clip(float(kwargs.get("whiteness", 0.0)), 0.0, 1.0))
        tree = self.tree
        self.path = tree.path_mm.astype(np.float32)
        self.gain = tree.evenness(float(kwargs.get("evenness", 0.5)))[:, None]

    def update(self, elapsed: float, dt: float) -> np.ndarray:  # type: ignore[override]
        hue = ((self.speed * elapsed - self.path) / self.band) % 1.0
        return hue_color(hue, self.whiteness) * self.gain
