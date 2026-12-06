from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .base import Animation, AnimationMetadata, ParamDef, color_param
from .factory import AnimationRegistry


@dataclass(frozen=True)
class _FirefliesMetadata(AnimationMetadata):
    pass


@AnimationRegistry.register
class FirefliesAnimation(Animation):
    """Fireflies wandering through a dark tree, each glowing and fading in its own time.

    A firefly sits on an LED and drifts to one of that LED's neighbours, so it
    always has somewhere to go.  Its light swells and dies away every few
    seconds.
    """

    metadata = _FirefliesMetadata(
        name="fireflies",
        description="Fireflies wander through a dark tree, glowing and fading.",
        parameters={
            "count": "Number of fireflies",
            "hop_s": "Seconds a firefly takes to drift to the next LED",
            "pulse_s": "Seconds between a firefly's glows",
            "base_color": "Colour of the fireflies (RGB 0-255)",
        },
        param_defs=[
            ParamDef("count", "Fireflies", "int", 40, 1, 200, 1, "Number of fireflies"),
            ParamDef("hop_s", "Drift Time (s)", "float", 0.7, 0.1, 5.0, 0.1, "Seconds a firefly takes to drift to the next LED"),
            ParamDef("pulse_s", "Glow Every (s)", "float", 3.5, 0.5, 15.0, 0.5, "Seconds between a firefly's glows"),
            ParamDef("base_color", "Colour", "color", [190, 255, 40], description="Colour of the fireflies"),
        ],
    )

    def configure(self, **kwargs: Any) -> None:  # type: ignore[override]
        count = max(1, int(float(kwargs.get("count", 40))))
        hop_s = max(0.02, float(kwargs.get("hop_s", 0.7)))
        pulse_s = max(0.1, float(kwargs.get("pulse_s", 3.5)))
        self.color = color_param(kwargs.get("base_color"), [190, 255, 40])

        tree = self.tree
        self.rng = np.random.default_rng(kwargs.get("seed"))
        self.n_leds = len(tree)
        if not self.n_leds:
            count = 0
        self.here = self.rng.choice(self.n_leds, count, p=tree.weight) if count else np.zeros(0, dtype=np.int64)
        self.there = np.array([self._next(r) for r in self.here], dtype=np.int64)
        self.progress = self.rng.random(count)
        self.hop_rate = 1.0 / (hop_s * self.rng.uniform(0.6, 1.6, count))
        self.pulse_rate = 1.0 / (pulse_s * self.rng.uniform(0.6, 1.6, count))
        self.pulse_phase = self.rng.random(count)

    def _next(self, row: int) -> int:
        near = self.tree.neighbours[int(row)]
        return int(self.rng.choice(near)) if len(near) else int(row)

    def update(self, elapsed: float, dt: float) -> np.ndarray:  # type: ignore[override]
        self.progress += self.hop_rate * max(dt, 0.0)
        for i in np.flatnonzero(self.progress >= 1.0):
            self.here[i], self.there[i] = self.there[i], self._next(self.there[i])
            self.progress[i] %= 1.0
        # Dark most of the time, then a slow swell and fade.
        swell = np.clip(np.sin(2.0 * np.pi * (self.pulse_rate * elapsed + self.pulse_phase)), 0.0, 1.0) ** 2
        light = np.zeros(self.n_leds, dtype=np.float32)
        np.maximum.at(light, self.here, swell * (1.0 - self.progress))
        np.maximum.at(light, self.there, swell * self.progress)
        return light[:, None] * self.color[None, :]
