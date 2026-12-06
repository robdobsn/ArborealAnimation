from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .base import Animation, AnimationMetadata, ParamDef, hue_color
from .factory import AnimationRegistry

_ROCKET_RADIUS_MM = 230.0     # size of the rocket's head
_TRAIL_S = 0.3                # how long the rocket's trail glows
_TRAIL_COLOR = np.array([1.0, 0.65, 0.25], dtype=np.float32)
_BURST_ABOVE = 0.5            # rockets burst above this fraction of the tree's height
_SPREAD_S = 0.3               # time constant of a burst's spreading
_SINK_MM_S2 = 300.0           # a burst sinks as it fades
_FLASH_S = 0.12               # white flash at the moment of bursting


@dataclass
class _Rocket:
    start: np.ndarray
    target: np.ndarray
    flight_s: float
    color: np.ndarray
    age: float = 0.0


@dataclass
class _Burst:
    centre: np.ndarray
    color: np.ndarray
    size_mm: float
    age: float = 0.0


@dataclass(frozen=True)
class _FireworksMetadata(AnimationMetadata):
    pass


@AnimationRegistry.register
class FireworksAnimation(Animation):
    """Rockets climb from the foot of the tree and burst among the branches.

    A rocket is a ball of light flying to a burst point, leaving a glowing
    trail on the LEDs it passes.  Burst points are picked where there are
    LEDs to show them.  A burst is a shell of sparks that spreads, sinks and
    fades.
    """

    metadata = _FireworksMetadata(
        name="fireworks",
        description="Rockets climb the tree and burst into spreading shells of sparks.",
        parameters={
            "rate_hz": "Rockets launched per second",
            "burst_size_mm": "How far a burst spreads",
            "fade_s": "How long a burst takes to fade",
            "flight_s": "How long a rocket takes to climb",
        },
        param_defs=[
            ParamDef("rate_hz", "Rockets per Second", "float", 0.7, 0.1, 5.0, 0.1, "Rockets launched per second"),
            ParamDef("burst_size_mm", "Burst Size (mm)", "float", 1400.0, 400.0, 3000.0, 50.0, "How far a burst spreads"),
            ParamDef("fade_s", "Fade Time (s)", "float", 0.9, 0.2, 4.0, 0.1, "How long a burst takes to fade"),
            ParamDef("flight_s", "Climb Time (s)", "float", 1.0, 0.3, 4.0, 0.1, "How long a rocket takes to climb"),
        ],
    )

    def configure(self, **kwargs: Any) -> None:  # type: ignore[override]
        self.rate_hz = max(0.0, float(kwargs.get("rate_hz", 0.7)))
        self.burst_size = max(100.0, float(kwargs.get("burst_size_mm", 1400.0)))
        self.fade_s = max(0.05, float(kwargs.get("fade_s", 0.9)))
        self.flight_s = max(0.1, float(kwargs.get("flight_s", 1.0)))

        tree = self.tree
        self.rng = np.random.default_rng(kwargs.get("seed"))
        self.xyz = tree.positions.astype(np.float32)
        self.trail = np.zeros(len(tree), dtype=np.float32)
        self.rockets: list[_Rocket] = []
        self.bursts: list[_Burst] = []
        if len(tree):
            self.foot = np.array([tree.axis_xy[0], tree.axis_xy[1], tree.positions[:, 2].min()])
            chance = tree.weight * (tree.height >= _BURST_ABOVE * tree.height.max())
            self.target_chance = chance / chance.sum() if chance.sum() > 0 else None
        else:
            self.target_chance = None

    def launch(self) -> None:
        target = self.xyz[int(self.rng.choice(len(self.xyz), p=self.target_chance))].astype(float)
        start = self.foot + np.append(self.rng.uniform(-150.0, 150.0, 2), 0.0)
        color = hue_color(float(self.rng.random()), whiteness=float(self.rng.uniform(0.0, 0.25)))
        self.rockets.append(_Rocket(start, target, self.flight_s * self.rng.uniform(0.8, 1.2), color))

    def update(self, elapsed: float, dt: float) -> np.ndarray:  # type: ignore[override]
        dt = max(dt, 0.0)
        n = len(self.xyz)
        if self.target_chance is None:
            return np.zeros((n, 3), dtype=np.float32)
        for _ in range(int(self.rng.poisson(self.rate_hz * dt))):
            self.launch()

        self.trail *= np.exp(-dt / _TRAIL_S)
        flying = []
        for rocket in self.rockets:
            rocket.age += dt
            u = min(1.0, rocket.age / rocket.flight_s)
            head = rocket.start + (rocket.target - rocket.start) * (1.0 - (1.0 - u) ** 2)     # slowing as it climbs
            near = np.clip(1.0 - np.linalg.norm(self.xyz - head, axis=1) / _ROCKET_RADIUS_MM, 0.0, 1.0)
            self.trail = np.maximum(self.trail, near)
            if u < 1.0:
                flying.append(rocket)
            else:
                self.bursts.append(_Burst(rocket.target, rocket.color, self.burst_size * self.rng.uniform(0.7, 1.2)))
        self.rockets = flying

        rgb = self.trail[:, None] * _TRAIL_COLOR[None, :]
        alive = []
        for burst in self.bursts:
            burst.age += dt
            if burst.age > 4.0 * self.fade_s:
                continue
            alive.append(burst)
            centre = burst.centre - np.array([0.0, 0.0, 0.5 * _SINK_MM_S2 * burst.age ** 2])
            away = np.linalg.norm(self.xyz - centre, axis=1)
            reach = burst.size_mm * (1.0 - np.exp(-burst.age / _SPREAD_S))
            thick = 0.15 * burst.size_mm + 120.0
            shell = np.exp(-((away - reach) / thick) ** 2) + 0.3 * (away < reach)
            sparks = shell * np.exp(-burst.age / self.fade_s) * self.rng.uniform(0.45, 1.0, n)
            rgb = rgb + sparks[:, None] * burst.color[None, :]
            if burst.age < _FLASH_S:
                rgb = rgb + np.clip(1.0 - away / (0.5 * burst.size_mm), 0.0, 1.0)[:, None]
        self.bursts = alive
        return np.clip(rgb, 0.0, 1.0).astype(np.float32)
