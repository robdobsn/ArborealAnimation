from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .base import Animation, AnimationMetadata, ParamDef, hue_color
from .factory import AnimationRegistry

_BURST_AT = 0.82            # the ring bursts at this fraction of the tree's height
_RING_MM = 220.0            # thickness of the ring when it is slow
_STREAK_S = 0.06            # the ring stretches by this many seconds of its travel as it speeds up
_BURST_S = 3.0              # how long the fragments are shown
_PAUSE_S = 0.6              # dark pause before the next ring
_FRAGMENT_MM = 400.0        # size of a fragment
_GRAVITY_MM_S2 = 1800.0     # gentler than real, so the fall can be followed
_FLASH_S = 0.15


@dataclass(frozen=True)
class _RingBurstMetadata(AnimationMetadata):
    pass


@AnimationRegistry.register
class RingBurstAnimation(Animation):
    """A ring of light climbs the tree faster and faster, then bursts into falling fragments.

    Each ring has its own colour.  The fragments are thrown outwards from the
    top and fall back through the branches, fading as they go.
    """

    metadata = _RingBurstMetadata(
        name="ring_burst",
        description="A ring accelerates up the tree and bursts into falling fragments.",
        parameters={
            "climb_s": "Seconds for the ring to climb the tree",
            "acceleration": "How much the ring speeds up (1 = steady speed)",
            "fragments": "Number of fragments in the burst",
            "color_spread": "How much the fragments' colours differ from the ring's (0 = all the same)",
            "fade_s": "How long the fragments take to fade",
        },
        param_defs=[
            ParamDef("climb_s", "Climb Time (s)", "float", 3.5, 1.0, 15.0, 0.5, "Seconds for the ring to climb the tree"),
            ParamDef("acceleration", "Acceleration", "float", 2.5, 1.0, 5.0, 0.1, "How much the ring speeds up (1 = steady speed)"),
            ParamDef("fragments", "Fragments", "int", 30, 5, 80, 1, "Number of fragments in the burst"),
            ParamDef("color_spread", "Colour Spread", "float", 0.12, 0.0, 0.5, 0.01, "How much the fragments' colours differ from the ring's"),
            ParamDef("fade_s", "Fade Time (s)", "float", 1.6, 0.3, 3.0, 0.1, "How long the fragments take to fade"),
        ],
    )

    def configure(self, **kwargs: Any) -> None:  # type: ignore[override]
        self.climb_s = max(0.2, float(kwargs.get("climb_s", 3.5)))
        self.power = max(1.0, float(kwargs.get("acceleration", 2.5)))
        self.n_fragments = max(1, int(float(kwargs.get("fragments", 30))))
        self.color_spread = max(0.0, float(kwargs.get("color_spread", 0.12)))
        self.fade_s = max(0.05, float(kwargs.get("fade_s", 1.6)))

        tree = self.tree
        self.rng = np.random.default_rng(kwargs.get("seed"))
        self.xyz = tree.positions.astype(np.float32)
        self.z = tree.height.astype(np.float32)
        self.burst_height = _BURST_AT * (float(tree.height.max()) if len(tree) else 1.0)
        self.axis = np.array([tree.axis_xy[0], tree.axis_xy[1], tree.positions[:, 2].min() if len(tree) else 0.0])
        self.cycle = -1
        if len(tree):
            chance = tree.weight * (np.abs(self.z - self.burst_height) < 350.0)
            self.start_chance = chance / chance.sum() if chance.sum() > 0 else tree.weight

    def _new_cycle(self) -> None:
        """Pick this ring's colour and where its fragments will fly."""
        n = self.n_fragments
        hue = float(self.rng.random())
        self.ring_color = hue_color(hue)
        self.fragment_colors = np.array([hue_color(hue + self.rng.uniform(-1, 1) * self.color_spread, self.rng.uniform(0.0, 0.2)) for _ in range(n)])
        # The ring breaks up where it is: fragments start at LEDs it has just reached and are thrown outwards.
        self.fragment_start = self.xyz[self.rng.choice(len(self.xyz), n, p=self.start_chance)].astype(float)
        outward = self.fragment_start[:, :2] - self.axis[:2]
        around = np.arctan2(outward[:, 1], outward[:, 0]) + self.rng.uniform(-0.6, 0.6, n)
        out = self.rng.uniform(100.0, 900.0, n)                     # outward speed, mm/s
        self.fragment_velocity = np.column_stack([np.cos(around) * out, np.sin(around) * out, self.rng.uniform(-200.0, 900.0, n)])

    def ring_height(self, t: float) -> float:
        """Height of the ring above the lowest LED, *t* seconds into its climb."""
        return self.burst_height * (t / self.climb_s) ** self.power

    def update(self, elapsed: float, dt: float) -> np.ndarray:  # type: ignore[override]
        n = len(self.xyz)
        if n == 0:
            return np.zeros((0, 3), dtype=np.float32)
        period = self.climb_s + _BURST_S + _PAUSE_S
        cycle = int(elapsed // period)
        if cycle != self.cycle:
            self.cycle = cycle
            self._new_cycle()
        t = elapsed - cycle * period

        if t < self.climb_s:
            height = self.ring_height(t)
            speed = self.burst_height * self.power * (t / self.climb_s) ** (self.power - 1.0) / self.climb_s
            thick = _RING_MM + _STREAK_S * speed
            # A sharp leading edge and a tail stretched behind it by the speed.
            behind = height - self.z
            ring = np.where(behind >= 0.0, np.clip(1.0 - behind / thick, 0.0, 1.0), np.clip(1.0 + behind / (0.4 * _RING_MM), 0.0, 1.0))
            return (ring * (0.5 + 0.5 * t / self.climb_s))[:, None] * self.ring_color[None, :]

        t -= self.climb_s
        if t >= _BURST_S:
            return np.zeros((n, 3), dtype=np.float32)
        where = self.fragment_start + self.fragment_velocity * t
        where[:, 2] -= 0.5 * _GRAVITY_MM_S2 * t * t
        away = np.linalg.norm(self.xyz[:, None, :] - where[None, :, :].astype(np.float32), axis=2)       # (LEDs, fragments)
        glow = np.sqrt(np.clip(1.0 - away / _FRAGMENT_MM, 0.0, 1.0))
        nearest = np.argmax(glow, axis=1)
        strength = glow[np.arange(n), nearest] * np.exp(-t / self.fade_s) * self.rng.uniform(0.6, 1.0, n)
        rgb = strength[:, None] * self.fragment_colors[nearest]
        if t < _FLASH_S:
            rgb = rgb + (np.clip(1.0 - (self.burst_height - self.z) / 900.0, 0.0, 1.0) * (1.0 - t / _FLASH_S))[:, None]
        return np.clip(rgb, 0.0, 1.0).astype(np.float32)
