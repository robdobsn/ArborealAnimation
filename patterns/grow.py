from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .base import Animation, AnimationMetadata, ParamDef, color_param
from .factory import AnimationRegistry

_EDGE_MM = 350.0   # length of the bright growing front
_DARK_S = 1.0      # pause between cycles


@dataclass(frozen=True)
class _GrowMetadata(AnimationMetadata):
    pass


@AnimationRegistry.register
class GrowAnimation(Animation):
    """Light growing from the ground up the trunk and out to the branch tips, then draining back.

    Uses each LED's distance from the ground *along the tree*, so the light
    follows the trunk and branches whatever their shape.
    """

    metadata = _GrowMetadata(
        name="grow",
        description="Light grows from the roots out to the branch tips, then drains back.",
        parameters={
            "grow_s": "Seconds to grow from the ground to the tips",
            "hold_s": "Seconds fully lit before draining back",
            "base_color": "Colour of the grown tree (RGB 0-255)",
            "front_color": "Colour of the growing front (RGB 0-255)",
            "evenness": "How much the crowded trunk is dimmed (0 = not at all)",
        },
        param_defs=[
            ParamDef("grow_s", "Grow Time (s)", "float", 6.0, 1.0, 60.0, 0.5, "Seconds to grow from the ground to the tips"),
            ParamDef("hold_s", "Hold Time (s)", "float", 3.0, 0.0, 60.0, 0.5, "Seconds fully lit before draining back"),
            ParamDef("base_color", "Tree Colour", "color", [20, 200, 40], description="Colour of the grown tree"),
            ParamDef("front_color", "Front Colour", "color", [255, 230, 140], description="Colour of the growing front"),
            ParamDef("evenness", "Trunk Dimming", "float", 0.5, 0.0, 1.0, 0.05, "How much the crowded trunk is dimmed"),
        ],
    )

    def configure(self, **kwargs: Any) -> None:  # type: ignore[override]
        self.grow_s = max(0.2, float(kwargs.get("grow_s", 6.0)))
        self.hold_s = max(0.0, float(kwargs.get("hold_s", 3.0)))
        self.drain_s = 0.6 * self.grow_s
        self.base = color_param(kwargs.get("base_color"), [20, 200, 40])
        self.front = color_param(kwargs.get("front_color"), [255, 230, 140])

        tree = self.tree
        self.path = tree.path_mm.astype(np.float32)
        # A few LEDs reached by a long detour would stretch the timing; they light with the last of the rest.
        self.extent = (float(np.percentile(self.path, 98)) if len(tree) else 0.0) + _EDGE_MM
        self.gain = tree.evenness(float(kwargs.get("evenness", 0.5)))
        # Each LED shimmers at its own rate once lit, so the grown tree looks alive.
        rng = np.random.default_rng(3)
        self.shimmer_rate = rng.uniform(1.5, 4.0, len(tree)).astype(np.float32)
        self.shimmer_phase = rng.uniform(0.0, 2.0 * np.pi, len(tree)).astype(np.float32)

    def front_position(self, elapsed: float) -> float:
        """Distance of the growing front from the ground along the tree, in mm."""
        t = elapsed % (self.grow_s + self.hold_s + self.drain_s + _DARK_S)
        if t < self.grow_s:
            return self.extent * t / self.grow_s
        t -= self.grow_s
        if t < self.hold_s:
            return self.extent
        t -= self.hold_s
        return self.extent * max(0.0, 1.0 - t / self.drain_s)

    def update(self, elapsed: float, dt: float) -> np.ndarray:  # type: ignore[override]
        behind = self.front_position(elapsed) - np.minimum(self.path, self.extent - _EDGE_MM)   # mm behind the front
        lit = np.clip(behind / (0.3 * _EDGE_MM), 0.0, 1.0)
        at_front = lit * np.clip(1.0 - behind / _EDGE_MM, 0.0, 1.0)
        shimmer = 0.8 + 0.2 * np.sin(self.shimmer_rate * elapsed + self.shimmer_phase)
        body = (0.55 * lit * (1.0 - at_front) * shimmer)[:, None] * self.base[None, :]
        rgb = body + at_front[:, None] * self.front[None, :]
        return (rgb * self.gain[:, None]).astype(np.float32)
