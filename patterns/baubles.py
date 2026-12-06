from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .base import Animation, AnimationMetadata, ParamDef, color_param
from .factory import AnimationRegistry

_PALETTE = np.array([
    [255, 20, 20], [255, 170, 0], [30, 80, 255], [255, 40, 180], [0, 220, 220], [235, 235, 255],
], dtype=np.float32) / 255.0


@dataclass(frozen=True)
class _BaublesMetadata(AnimationMetadata):
    pass


@AnimationRegistry.register
class BaublesAnimation(Animation):
    """A decorated Christmas tree: glowing baubles hung evenly over a dim green tree.

    Baubles are placed on LEDs chosen to be as far apart from each other as
    possible, so they are spread over the whole tree and not bunched on the
    trunk.  Each is a ball of colour that gently brightens and dims.
    """

    metadata = _BaublesMetadata(
        name="baubles",
        description="Glowing baubles hung evenly over a dim green tree.",
        parameters={
            "count": "Number of baubles",
            "size_mm": "Size of a bauble",
            "tree_glow": "Brightness of the tree between the baubles",
            "base_color": "Colour of the tree between the baubles (RGB 0-255)",
            "arrangement": "Change this to hang the baubles differently",
        },
        param_defs=[
            ParamDef("count", "Baubles", "int", 30, 3, 100, 1, "Number of baubles"),
            ParamDef("size_mm", "Bauble Size (mm)", "float", 200.0, 60.0, 600.0, 10.0, "Size of a bauble"),
            ParamDef("tree_glow", "Tree Glow", "float", 0.08, 0.0, 0.5, 0.01, "Brightness of the tree between the baubles"),
            ParamDef("base_color", "Tree Colour", "color", [0, 255, 40], description="Colour of the tree between the baubles"),
            ParamDef("arrangement", "Arrangement", "int", 1, 1, 50, 1, "Change this to hang the baubles differently"),
        ],
    )

    def configure(self, **kwargs: Any) -> None:  # type: ignore[override]
        count = max(1, int(float(kwargs.get("count", 30))))
        size = max(10.0, float(kwargs.get("size_mm", 200.0)))
        glow = float(np.clip(float(kwargs.get("tree_glow", 0.08)), 0.0, 1.0))
        base = color_param(kwargs.get("base_color"), [0, 255, 40])

        tree = self.tree
        n = len(tree)
        rng = np.random.default_rng(int(float(kwargs.get("arrangement", 1))))
        self.background = (tree.evenness(1.0) * glow)[:, None] * base[None, :]
        self.owner = np.zeros(n, dtype=np.int64)
        self.ball = np.zeros(n, dtype=np.float32)
        count = min(count, n)
        self.colors = _PALETTE[rng.permutation(np.arange(count) % len(_PALETTE))] if count else _PALETTE[:0]
        self.rate = rng.uniform(0.6, 1.6, count)
        self.phase = rng.uniform(0.0, 2.0 * np.pi, count)
        if count == 0:
            return
        # Each new bauble goes on the LED furthest from all the baubles so far.
        xyz = tree.positions
        centres = [int(rng.integers(n))]
        nearest = np.linalg.norm(xyz - xyz[centres[0]], axis=1)
        for _ in range(count - 1):
            centres.append(int(np.argmax(nearest)))
            nearest = np.minimum(nearest, np.linalg.norm(xyz - xyz[centres[-1]], axis=1))
        away = np.linalg.norm(xyz[:, None, :] - xyz[None, centres, :], axis=2)       # (LEDs, baubles)
        self.owner = np.argmin(away, axis=1)
        self.ball = np.clip(1.0 - (away[np.arange(n), self.owner] / size) ** 2, 0.0, 1.0).astype(np.float32)

    def update(self, elapsed: float, dt: float) -> np.ndarray:  # type: ignore[override]
        if not len(self.colors):
            return self.background.astype(np.float32)
        shine = 0.75 + 0.25 * np.sin(self.rate * elapsed + self.phase)
        balls = (self.ball * shine[self.owner])[:, None] * self.colors[self.owner]
        return np.maximum(self.background, balls).astype(np.float32)
