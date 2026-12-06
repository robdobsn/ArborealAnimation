from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .base import Animation, AnimationMetadata, ParamDef, color_param
from .factory import AnimationRegistry
from .tree_geometry import ValueNoise

_LEADER_MM_S = 30000.0    # how fast the bolt runs down the tree
_AFTERGLOW_S = 0.25
_BOLT_COLOR = np.array([0.8, 0.85, 1.0], dtype=np.float32)
# Brightness of the bolt after it reaches the ground: (seconds after, brightness).  A flicker of return strokes.
_STROKES = [(0.00, 1.0), (0.07, 0.25), (0.12, 1.0), (0.17, 0.15), (0.24, 0.7), (0.30, 0.0)]


@dataclass
class _Strike:
    rows: np.ndarray       # LEDs of the bolt
    along: np.ndarray      # distance of each from the top of the bolt, mm
    strength: np.ndarray   # 1 on the main channel, less beside it
    age: float = 0.0


@dataclass(frozen=True)
class _LightningMetadata(AnimationMetadata):
    pass


@AnimationRegistry.register
class LightningAnimation(Animation):
    """A storm: lightning forks down the branches and trunk to the ground.

    A bolt starts at a branch tip and follows the tree's own route to the
    ground, joined by a second branch as a fork.  It flickers, lights the
    whole tree for an instant, and leaves a brief afterglow.  Between strikes
    the tree glows faintly like storm cloud.
    """

    metadata = _LightningMetadata(
        name="lightning",
        description="Lightning forks down the branches and trunk; the tree flashes.",
        parameters={
            "rate_hz": "Strikes per second",
            "flash": "How brightly the whole tree lights up with a strike",
            "cloud": "Brightness of the glow between strikes",
            "base_color": "Colour of the glow between strikes (RGB 0-255)",
        },
        param_defs=[
            ParamDef("rate_hz", "Strikes per Second", "float", 0.35, 0.05, 3.0, 0.05, "Strikes per second"),
            ParamDef("flash", "Tree Flash", "float", 0.15, 0.0, 1.0, 0.05, "How brightly the whole tree lights up with a strike"),
            ParamDef("cloud", "Cloud Glow", "float", 0.05, 0.0, 0.5, 0.01, "Brightness of the glow between strikes"),
            ParamDef("base_color", "Cloud Colour", "color", [70, 60, 160], description="Colour of the glow between strikes"),
        ],
    )

    def configure(self, **kwargs: Any) -> None:  # type: ignore[override]
        self.rate_hz = max(0.0, float(kwargs.get("rate_hz", 0.35)))
        self.flash = float(np.clip(float(kwargs.get("flash", 0.15)), 0.0, 1.0))
        self.cloud = float(np.clip(float(kwargs.get("cloud", 0.05)), 0.0, 1.0))
        self.cloud_color = color_param(kwargs.get("base_color"), [70, 60, 160])

        tree = self.tree
        self.rng = np.random.default_rng(kwargs.get("seed"))
        self.glow = np.zeros(len(tree), dtype=np.float32)
        self.sheet = 0.0                                    # whole-tree flash level
        self.strikes: list[_Strike] = []
        self.noise = ValueNoise(seed=31)
        self.coords = (tree.positions / 1200.0).astype(np.float32)
        self.evenness = tree.evenness(1.0)
        tips = tree.tips
        if len(tips):
            chance = tree.weight[tips] * (tree.path_mm[tips] >= 0.5 * tree.path_mm.max())
            self.tips, self.tip_chance = tips, (chance / chance.sum() if chance.sum() > 0 else None)
        else:
            self.tips, self.tip_chance = tips, None

    def strike(self) -> None:
        tree = self.tree
        main = tree.route_to_ground(int(self.rng.choice(self.tips, p=self.tip_chance)))
        fork = tree.route_to_ground(int(self.rng.choice(self.tips, p=self.tip_chance)))
        fork = fork[~np.isin(fork, main)]                   # the part of the fork before it joins the main channel
        top = tree.path_mm[main[0]]
        strength = np.zeros(len(tree), dtype=np.float32)
        beside = np.unique(np.concatenate([tree.neighbours[r] for r in main]))
        strength[beside] = 0.35
        strength[fork] = 0.6
        strength[main] = 1.0
        rows = np.flatnonzero(strength)
        self.strikes.append(_Strike(rows, np.abs(top - tree.path_mm[rows]), strength[rows]))

    def update(self, elapsed: float, dt: float) -> np.ndarray:  # type: ignore[override]
        dt = max(dt, 0.0)
        n = len(self.glow)
        if self.tip_chance is not None:
            for _ in range(int(self.rng.poisson(self.rate_hz * dt))):
                self.strike()

        self.glow *= np.exp(-dt / _AFTERGLOW_S)
        self.sheet *= np.exp(-dt / 0.08)
        alive = []
        for s in self.strikes:
            s.age += dt
            reach = _LEADER_MM_S * s.age
            landed_for = s.age - float(s.along.max()) / _LEADER_MM_S
            if landed_for < 0.0:
                level = 0.5                                 # the leader working its way down
            else:
                level = next((b for t, b in reversed(_STROKES) if landed_for >= t), 0.0)
                if landed_for >= _STROKES[-1][0]:
                    continue
                self.sheet = max(self.sheet, level)
            alive.append(s)
            hit = s.along <= reach
            self.glow[s.rows[hit]] = np.maximum(self.glow[s.rows[hit]], level * s.strength[hit])
        self.strikes = alive

        cloud = self.cloud * self.evenness * (0.5 + self.noise(self.coords + np.float32(0.15 * elapsed))) if n else self.glow
        rgb = cloud[:, None] * self.cloud_color[None, :] + (self.glow + self.flash * self.sheet)[:, None] * _BOLT_COLOR[None, :]
        return np.clip(rgb, 0.0, 1.0).astype(np.float32)
