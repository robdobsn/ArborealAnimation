from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .base import Animation, AnimationMetadata, ParamDef, color_param
from .factory import AnimationRegistry

_HUB_MM = 180.0        # LEDs this close to the trunk axis are the hub
_SPIN_UP_S = 3.0
_SPIN_DOWN_S = 2.5
_REST_S = 1.0


@dataclass(frozen=True)
class _CatherineWheelMetadata(AnimationMetadata):
    pass


@AnimationRegistry.register
class CatherineWheelAnimation(Animation):
    """A Catherine wheel: arms of sparks spinning round the trunk.

    Seen from above the arms are spirals that sweep round the tree, each with
    a white-hot leading edge and a tail of sparks fading behind it.  The wheel
    spins up, runs, slows to a stop and starts again.
    """

    metadata = _CatherineWheelMetadata(
        name="catherine_wheel",
        description="Arms of sparks spin round the tree like a Catherine wheel.",
        parameters={
            "speed_rev_s": "Top speed in turns per second",
            "arms": "Number of arms",
            "twist": "How much the arms curl back towards their tips",
            "run_s": "Seconds at full speed before slowing down",
            "base_color": "Colour of the sparks (RGB 0-255)",
        },
        param_defs=[
            ParamDef("speed_rev_s", "Top Speed (turns/s)", "float", 0.8, 0.1, 3.0, 0.05, "Top speed in turns per second"),
            ParamDef("arms", "Arms", "int", 3, 1, 8, 1, "Number of arms"),
            ParamDef("twist", "Twist", "float", 1.0, 0.0, 4.0, 0.1, "How much the arms curl back towards their tips"),
            ParamDef("run_s", "Run Time (s)", "float", 8.0, 0.0, 60.0, 1.0, "Seconds at full speed before slowing down"),
            ParamDef("base_color", "Spark Colour", "color", [255, 120, 20], description="Colour of the sparks"),
        ],
    )

    def configure(self, **kwargs: Any) -> None:  # type: ignore[override]
        self.speed = float(kwargs.get("speed_rev_s", 0.8))
        self.arms = max(1, int(float(kwargs.get("arms", 3))))
        self.twist = float(kwargs.get("twist", 1.0))
        self.run_s = max(0.0, float(kwargs.get("run_s", 8.0)))
        self.color = color_param(kwargs.get("base_color"), [255, 120, 20])

        tree = self.tree
        self.rng = np.random.default_rng(kwargs.get("seed"))
        # The arm reaches an LED later the further out it is: that curls the arms back.
        self.led_phase = tree.angle + self.twist * tree.radius / 1000.0
        self.hub = np.clip(1.0 - tree.radius / _HUB_MM, 0.0, 1.0).astype(np.float32)
        self.turned = 0.0       # radians the wheel has turned

    def spin(self, elapsed: float) -> float:
        """Fraction of top speed at this moment, 0-1."""
        t = elapsed % (_SPIN_UP_S + self.run_s + _SPIN_DOWN_S + _REST_S)
        if t < _SPIN_UP_S:
            return (t / _SPIN_UP_S) ** 2
        t -= _SPIN_UP_S
        if t < self.run_s:
            return 1.0
        t -= self.run_s
        return max(0.0, 1.0 - t / _SPIN_DOWN_S) ** 2

    def update(self, elapsed: float, dt: float) -> np.ndarray:  # type: ignore[override]
        spin = self.spin(elapsed)
        self.turned += 2.0 * np.pi * self.speed * spin * max(dt, 0.0)
        sector = 2.0 * np.pi / self.arms
        behind = ((self.turned - self.led_phase) % sector) / sector        # 0 at an arm's leading edge, 1 just ahead of the next
        sparks = np.exp(-5.0 * behind) * self.rng.uniform(0.55, 1.0, len(behind)) * (0.25 + 0.75 * spin)
        white_hot = np.clip(1.0 - behind / 0.08, 0.0, 1.0)[:, None]
        rgb = sparks[:, None] * (white_hot + (1.0 - white_hot) * self.color[None, :])
        rgb = np.maximum(rgb, (self.hub * (0.3 + 0.5 * spin))[:, None] * self.color[None, :])
        return np.clip(rgb, 0.0, 1.0).astype(np.float32)
