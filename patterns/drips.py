from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .base import Animation, AnimationMetadata, ParamDef, color_param
from .factory import AnimationRegistry

_START_ABOVE = 0.3   # drips start above this fraction of the longest route to the ground


@dataclass
class _Drip:
    route: np.ndarray      # rows from the start LED towards the ground
    along: np.ndarray      # distance of each route LED from the start, mm
    speed: float           # mm/s
    run_mm: float          # distance over which the drip fades out
    travelled: float = 0.0


@dataclass(frozen=True)
class _DripsMetadata(AnimationMetadata):
    pass


@AnimationRegistry.register
class DripsAnimation(Animation):
    """Rain as drips running down the tree from LED to LED.

    A drop cannot fall straight down here, since there is usually no LED
    below it.  So each drip follows the tree's own route to the ground, along
    a branch and down the trunk, where there is always a next LED.  Each LED
    it passes flashes and fades, which leaves a short trail.
    """

    metadata = _DripsMetadata(
        name="drips",
        description="Rain: drips of light running down the branches and trunk.",
        parameters={
            "rate_hz": "New drips per second",
            "speed_mm_s": "How fast a drip runs",
            "run_mm": "How far a drip runs before it fades out",
            "trail_s": "How long each LED glows after the drip passes",
            "base_color": "Drip colour (RGB 0-255)",
        },
        param_defs=[
            ParamDef("rate_hz", "Drips per Second", "float", 10.0, 0.2, 40.0, 0.2, "New drips per second"),
            ParamDef("speed_mm_s", "Speed (mm/s)", "float", 1000.0, 100.0, 4000.0, 50.0, "How fast a drip runs"),
            ParamDef("run_mm", "Run Length (mm)", "float", 2000.0, 300.0, 6000.0, 100.0, "How far a drip runs before it fades out"),
            ParamDef("trail_s", "Trail (s)", "float", 0.35, 0.05, 2.0, 0.05, "How long each LED glows after the drip passes"),
            ParamDef("base_color", "Colour", "color", [60, 170, 255], description="Drip colour"),
        ],
    )

    def configure(self, **kwargs: Any) -> None:  # type: ignore[override]
        self.rate_hz = max(0.0, float(kwargs.get("rate_hz", 10.0)))
        self.speed = max(10.0, float(kwargs.get("speed_mm_s", 1000.0)))
        self.run_mm = max(100.0, float(kwargs.get("run_mm", 2000.0)))
        self.trail_s = max(0.01, float(kwargs.get("trail_s", 0.35)))
        self.color = color_param(kwargs.get("base_color"), [60, 170, 255])

        tree = self.tree
        self.rng = np.random.default_rng(kwargs.get("seed"))
        self.glow = np.zeros(len(tree), dtype=np.float32)
        self.drips: list[_Drip] = []
        # Start points: spread evenly through space, and well above the ground.
        chance = tree.weight * (tree.path_mm >= _START_ABOVE * tree.path_mm.max()) if len(tree) else np.zeros(0)
        self.start_chance = chance / chance.sum() if chance.sum() > 0 else None

    def _spawn(self) -> None:
        tree = self.tree
        route = tree.route_to_ground(int(self.rng.choice(len(tree), p=self.start_chance)))
        along = tree.path_mm[route[0]] - tree.path_mm[route]
        self.drips.append(_Drip(route, along, self.speed * self.rng.uniform(0.7, 1.3), self.run_mm * self.rng.uniform(0.6, 1.4)))

    def update(self, elapsed: float, dt: float) -> np.ndarray:  # type: ignore[override]
        dt = max(dt, 0.0)
        self.glow *= np.exp(-dt / self.trail_s)
        if self.start_chance is not None:
            for _ in range(int(self.rng.poisson(self.rate_hz * dt))):
                self._spawn()

        alive = []
        for drip in self.drips:
            before = drip.travelled
            drip.travelled += drip.speed * dt
            strength = 1.0 - drip.travelled / drip.run_mm
            if strength <= 0.0:
                continue
            # LEDs the head reached this frame, and the one it sits on until it reaches the next.
            passed = (drip.along > before) & (drip.along <= drip.travelled)
            head = np.searchsorted(drip.along, drip.travelled, side="right") - 1
            rows = np.append(drip.route[passed], drip.route[head])
            self.glow[rows] = np.maximum(self.glow[rows], strength)
            if drip.travelled < drip.along[-1]:
                alive.append(drip)
        self.drips = alive

        return self.glow[:, None] * self.color[None, :]
