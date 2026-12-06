from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .base import Animation, AnimationMetadata, ParamDef
from .blaze import fire_colors
from .factory import AnimationRegistry
from .tree_geometry import ValueNoise

_RISE_S = 0.45      # time for a jet to shoot to its full height
_HOLD_S = 0.15      # time it stands there
_EDGE_MM = 300.0    # softness of a jet's top and bottom
_TRUNK_MM = 250.0   # LEDs this close to the trunk axis belong to every jet


@dataclass
class _Jet:
    angle: float        # direction round the trunk, radians
    reach_mm: float     # height it shoots to
    age: float = 0.0


@dataclass(frozen=True)
class _FlameJetsMetadata(AnimationMetadata):
    pass


@AnimationRegistry.register
class FlameJetsAnimation(Animation):
    """Jets of flame that shoot up one side of the tree, lift off and die away, again and again.

    Each jet fills a sector round the trunk.  It shoots up fast, then its
    base lifts off the ground and chases the top, so the flame leaves upwards.
    """

    metadata = _FlameJetsMetadata(
        name="flame_jets",
        description="Jets of flame shoot up the tree, die away and go again.",
        parameters={
            "rate_hz": "Jets per second",
            "jet_height": "How far up the tree the jets reach (1 = to the top)",
            "width_deg": "How far round the tree each jet spreads",
            "die_s": "How long a jet takes to die away",
            "embers": "Brightness of the glow left at the foot of the tree",
        },
        param_defs=[
            ParamDef("rate_hz", "Jets per Second", "float", 1.2, 0.1, 6.0, 0.1, "Jets per second"),
            ParamDef("jet_height", "Jet Height", "float", 1.0, 0.3, 1.2, 0.05, "How far up the tree the jets reach (1 = to the top)"),
            ParamDef("width_deg", "Jet Width (deg)", "float", 140.0, 40.0, 360.0, 10.0, "How far round the tree each jet spreads"),
            ParamDef("die_s", "Die Away (s)", "float", 0.8, 0.2, 3.0, 0.1, "How long a jet takes to die away"),
            ParamDef("embers", "Embers", "float", 0.3, 0.0, 1.0, 0.05, "Brightness of the glow left at the foot of the tree"),
        ],
    )

    def configure(self, **kwargs: Any) -> None:  # type: ignore[override]
        self.rate_hz = max(0.0, float(kwargs.get("rate_hz", 1.2)))
        self.jet_height = max(0.05, float(kwargs.get("jet_height", 1.0)))
        self.half_width = np.radians(max(10.0, float(kwargs.get("width_deg", 140.0)))) / 2.0
        self.die_s = max(0.05, float(kwargs.get("die_s", 0.8)))
        embers = float(np.clip(float(kwargs.get("embers", 0.3)), 0.0, 1.0))

        tree = self.tree
        self.rng = np.random.default_rng(kwargs.get("seed"))
        self.xyz = tree.positions.astype(np.float32)
        self.z = tree.height.astype(np.float32)
        self.top = float(tree.height.max()) if len(tree) else 1.0
        self.angle = tree.angle
        self.on_trunk = tree.radius < _TRUNK_MM
        self.ember_heat = embers * np.clip(1.0 - self.z / 500.0, 0.0, 1.0)
        self.gain = tree.evenness(0.5)
        self.noise = ValueNoise(seed=11)
        self.jets: list[_Jet] = []

    def _jet_heat(self, jet: _Jet) -> np.ndarray:
        top = jet.reach_mm * (1.0 - (1.0 - min(1.0, jet.age / _RISE_S)) ** 2)
        dying = max(0.0, jet.age - _RISE_S - _HOLD_S) / self.die_s
        base = jet.reach_mm * dying ** 1.5                           # the foot lifts off and chases the top
        column = np.clip((top - self.z) / _EDGE_MM, 0.0, 1.0) * np.clip((self.z - base) / _EDGE_MM, 0.0, 1.0)
        away = np.abs((self.angle - jet.angle + np.pi) % (2.0 * np.pi) - np.pi)
        sector = np.where(self.on_trunk, 1.0, np.sqrt(np.clip(1.0 - away / self.half_width, 0.0, 1.0)))
        hotter_low = 0.6 + 0.4 * np.clip(1.0 - (self.z - base) / max(top - base, 1.0), 0.0, 1.0)
        return column * sector * hotter_low * (1.0 - 0.4 * min(1.0, dying))

    def update(self, elapsed: float, dt: float) -> np.ndarray:  # type: ignore[override]
        dt = max(dt, 0.0)
        for _ in range(int(self.rng.poisson(self.rate_hz * dt))):
            reach = self.top * self.jet_height * self.rng.uniform(0.6, 1.0)
            self.jets.append(_Jet(float(self.rng.uniform(-np.pi, np.pi)), reach))
        for jet in self.jets:
            jet.age += dt
        self.jets = [j for j in self.jets if j.age < _RISE_S + _HOLD_S + self.die_s]

        heat = np.zeros(len(self.z), dtype=np.float32)
        for jet in self.jets:
            heat = np.maximum(heat, self._jet_heat(jet))
        if len(heat):
            rising = self.xyz / 400.0
            rising[:, 2] -= 2000.0 * elapsed / 400.0
            heat = heat * (0.45 + 0.95 * self.noise(rising))
        embers = self.ember_heat * (0.7 + 0.3 * np.sin(3.0 * elapsed + self.xyz[:, 0] * 0.01)) if len(heat) else heat
        return fire_colors(np.clip(np.maximum(heat, embers), 0.0, 1.0)) * self.gain[:, None]
