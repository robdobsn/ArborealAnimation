from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .base import Animation, AnimationMetadata, ParamDef
from .factory import AnimationRegistry
from .tree_geometry import ValueNoise

_GREEN = np.array([0.1, 1.0, 0.35], dtype=np.float32)
_VIOLET = np.array([0.55, 0.15, 1.0], dtype=np.float32)
_CYAN = np.array([0.0, 0.8, 0.9], dtype=np.float32)


@dataclass(frozen=True)
class _AuroraMetadata(AnimationMetadata):
    pass


@AnimationRegistry.register
class AuroraAnimation(Animation):
    """Northern lights: tall curtains of green, cyan and violet drifting slowly through the tree.

    A slow field in space.  The curtains are much taller than they are wide,
    brighter higher up, and they drift sideways and change shape over time.
    """

    metadata = _AuroraMetadata(
        name="aurora",
        description="Curtains of green and violet light drift slowly through the tree.",
        parameters={
            "drift": "How fast the curtains move",
            "curtain_mm": "Width of the curtains",
            "coverage": "How much of the tree is lit at once",
            "evenness": "How much the crowded trunk is dimmed (0 = not at all)",
        },
        param_defs=[
            ParamDef("drift", "Drift Speed", "float", 1.0, 0.1, 5.0, 0.1, "How fast the curtains move"),
            ParamDef("curtain_mm", "Curtain Width (mm)", "float", 900.0, 300.0, 2500.0, 50.0, "Width of the curtains"),
            ParamDef("coverage", "Coverage", "float", 0.55, 0.1, 1.0, 0.05, "How much of the tree is lit at once"),
            ParamDef("evenness", "Trunk Dimming", "float", 0.6, 0.0, 1.0, 0.05, "How much the crowded trunk is dimmed"),
        ],
    )

    def configure(self, **kwargs: Any) -> None:  # type: ignore[override]
        self.drift = float(kwargs.get("drift", 1.0))
        size = max(100.0, float(kwargs.get("curtain_mm", 900.0)))
        self.coverage = float(np.clip(float(kwargs.get("coverage", 0.55)), 0.0, 1.0))

        tree = self.tree
        top = float(tree.height.max()) if len(tree) else 1.0
        # Curtains hang: four times taller than wide.
        self.coords = (tree.positions / np.array([size, size, 4.0 * size])).astype(np.float32)
        self.gain = tree.evenness(float(kwargs.get("evenness", 0.6))) * (0.35 + 0.65 * tree.height / max(top, 1.0)).astype(np.float32)
        self.shape = ValueNoise(seed=21)
        self.tint = ValueNoise(seed=22)

    def update(self, elapsed: float, dt: float) -> np.ndarray:  # type: ignore[override]
        if not len(self.coords):
            return np.zeros((0, 3), dtype=np.float32)
        t = self.drift * elapsed
        shape = self.shape(self.coords + np.array([0.12 * t, 0.05 * t, 0.03 * t], dtype=np.float32))
        ripple = self.shape(self.coords * 2.3 + np.array([7.0 - 0.3 * t, 3.0, 0.1 * t], dtype=np.float32))
        level = 0.7 * shape + 0.3 * ripple
        bright = np.clip((level - (1.0 - self.coverage) * 0.75) / 0.25, 0.0, 1.0) ** 1.5
        tint = self.tint(self.coords * 0.7 + np.array([0.04 * t, 11.0, 0.02 * t], dtype=np.float32))[:, None]
        colour = np.where(tint < 0.5, _GREEN + (_CYAN - _GREEN) * (tint / 0.5), _CYAN + (_VIOLET - _CYAN) * ((tint - 0.5) / 0.5))
        return (colour * (bright * self.gain)[:, None]).astype(np.float32)
