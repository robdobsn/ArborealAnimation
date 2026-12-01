from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .base import Animation, AnimationMetadata, ParamDef
from .factory import AnimationRegistry

# Sweep directions in map coordinates (x = east, y = north, z = up for a map
# whose 0° camera stood south of the tree).
_DIRECTIONS = [
    ("up", (0.0, 0.0, 1.0)),
    ("east", (1.0, 0.0, 0.0)),
    ("north", (0.0, 1.0, 0.0)),
]


@dataclass(frozen=True)
class _WipeMetadata(AnimationMetadata):
    pass


@AnimationRegistry.register
class WipeAnimation(Animation):
    """A flat slab of light sweeping through the tree.

    A check of the LED map: every LED should light only as the slab passes
    it, so a correct map shows one clean band moving steadily in the chosen
    direction, and a wrongly placed LED shows as a light outside the band.
    """

    metadata = _WipeMetadata(
        name="wipe",
        description="A plane of light sweeping through the tree (map check).",
        parameters={
            "direction": "0 = upwards, 1 = towards east (+x), 2 = towards north (+y)",
            "thickness_mm": "Thickness of the lit slab",
            "period_s": "Seconds for one sweep",
            "base_color": "Colour of the slab (RGB 0-255)",
        },
        param_defs=[
            ParamDef("direction", "Direction (0 up, 1 east, 2 north)", "int", 0, 0, 2, 1, "Which way the plane moves"),
            ParamDef("thickness_mm", "Thickness (mm)", "float", 200.0, 20.0, 1000.0, 10.0, "Thickness of the lit slab"),
            ParamDef("period_s", "Sweep time (s)", "float", 8.0, 1.0, 60.0, 0.5, "Seconds for one sweep"),
            ParamDef("base_color", "Colour", "color", [255, 255, 255], description="Colour of the slab"),
        ],
    )

    def configure(self, **kwargs: Any) -> None:  # type: ignore[override]
        direction = int(np.clip(int(float(kwargs.get("direction", 0))), 0, len(_DIRECTIONS) - 1))
        self.thickness = max(1.0, float(kwargs.get("thickness_mm", 200.0)))
        self.period = max(0.1, float(kwargs.get("period_s", 8.0)))
        color = kwargs.get("base_color", [255, 255, 255])
        if isinstance(color, (list, tuple)) and len(color) == 3:
            self.color = np.array(color, dtype=np.float32) / 255.0
        else:
            self.color = np.ones(3, dtype=np.float32)

        positions = np.asarray(self.led_positions, dtype=float).reshape(-1, 3)
        self.along = positions @ np.array(_DIRECTIONS[direction][1])
        valid = self.along[np.isfinite(self.along)]
        lo, hi = (float(valid.min()), float(valid.max())) if len(valid) else (0.0, 1.0)
        # Start and end with the slab just clear of the tree, so each sweep has a dark gap.
        self.start = lo - self.thickness
        self.travel = (hi - lo) + 2.0 * self.thickness

    def plane_position(self, elapsed: float) -> float:
        """Centre of the slab along the sweep direction, in mm."""
        return self.start + self.travel * ((elapsed / self.period) % 1.0)

    def update(self, elapsed: float, dt: float) -> np.ndarray:  # type: ignore[override]
        lit = np.abs(self.along - self.plane_position(elapsed)) <= self.thickness / 2.0
        return (lit[:, None] * self.color[None, :]).astype(np.float32)
