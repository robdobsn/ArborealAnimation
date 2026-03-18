from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, List

import numpy as np

from .base import Animation, AnimationMetadata, ParamDef
from .factory import AnimationRegistry


@dataclass(frozen=True)
class _RainDropsMetadata(AnimationMetadata):
    pass


@AnimationRegistry.register
class RainDropsAnimation(Animation):
    """Rain drops that follow the physical LED layout downward.

    Each drop is a virtual point that falls from the top of the tree at
    a constant speed.  At each frame the nearest LED within a
    configurable proximity is illuminated.  If there is a gap in the
    LEDs the drop continues falling invisibly and reappears when it
    reaches an LED further down.  Trails are rendered as the last N
    LEDs the drop lit.
    """

    metadata = _RainDropsMetadata(
        name="rain_drops",
        description="Drip-style rain that follows LED positions downward.",
        parameters={
            "rate_hz": "Average new drops per second.",
            "fall_speed_mm_s": "Downward speed in mm/s.",
            "xy_wander_mm": "Max XY distance to match a nearby LED.",
            "z_proximity_mm": "Max Z distance to snap to a nearby LED.",
            "tail_length": "Number of previously visited LEDs that stay lit (fading trail).",
            "max_drops": "Maximum number of concurrent drops.",
            "color": "Drop colour (RGB 0-255).",
        },
        param_defs=[
            ParamDef("rate_hz", "Drop Rate", "float", 3.0, 0.1, 30.0, 0.1,
                     "Average new drops per second"),
            ParamDef("fall_speed_mm_s", "Fall Speed", "float", 500.0, 50.0, 3000.0, 50.0,
                     "Downward speed (mm/s)"),
            ParamDef("xy_wander_mm", "XY Proximity", "float", 250.0, 10.0, 1500.0, 10.0,
                     "Max horizontal distance to snap to a nearby LED"),
            ParamDef("z_proximity_mm", "Z Proximity", "float", 100.0, 10.0, 500.0, 10.0,
                     "Max vertical distance to snap to a nearby LED"),
            ParamDef("tail_length", "Tail Length", "int", 6, 0, 30, 1,
                     "Number of trail LEDs behind the head"),
            ParamDef("max_drops", "Max Drops", "int", 8, 1, 50, 1,
                     "Maximum concurrent active drops"),
            ParamDef("color", "Drop Colour", "color", [100, 180, 255],
                     description="Colour of the rain drops"),
        ],
    )

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------

    def configure(self, **kwargs: Any) -> None:
        self.rate_hz: float = max(0.1, float(kwargs.get("rate_hz", 3.0)))
        self.fall_speed: float = max(10.0, float(kwargs.get("fall_speed_mm_s", 500.0)))
        self.xy_wander: float = max(1.0, float(kwargs.get("xy_wander_mm", 250.0)))
        self.z_prox: float = max(1.0, float(kwargs.get("z_proximity_mm", 100.0)))
        self.tail_len: int = max(0, int(kwargs.get("tail_length", 6)))
        self.max_drops: int = max(1, int(kwargs.get("max_drops", 8)))

        # Colour (RGB 0-255 → 0-1)
        color_raw = kwargs.get("color", [100, 180, 255])
        if isinstance(color_raw, (list, tuple)) and len(color_raw) == 3:
            self.drop_color: np.ndarray = np.array(color_raw, dtype=float) / 255.0
        else:
            self.drop_color = np.array([0.39, 0.71, 1.0])

        # LED geometry --------------------------------------------------
        self.positions: np.ndarray = np.asarray(self.led_positions, dtype=float)
        n = len(self.positions)
        if n == 0:
            self.z_vals = np.empty(0)
            self.spawn_xys: np.ndarray = np.empty((0, 2))
            return

        self.z_vals: np.ndarray = self.positions[:, 2].copy()
        self.z_min: float = float(self.z_vals.min())
        self.z_max: float = float(self.z_vals.max())
        z_range = self.z_max - self.z_min if self.z_max > self.z_min else 1.0

        # Spawn zone: top 15 % of Z range
        spawn_threshold = self.z_max - 0.15 * z_range
        self.spawn_indices: np.ndarray = np.where(self.z_vals >= spawn_threshold)[0]
        if len(self.spawn_indices) == 0:
            self.spawn_indices = np.array([int(np.argmax(self.z_vals))])

        # Pre-compute XY coordinates for proximity checks
        self.xy: np.ndarray = self.positions[:, :2].copy()

        # RNG and active drops
        self.rng = np.random.default_rng()
        self.drops: List[_Drop] = []

    # ------------------------------------------------------------------
    # Frame update
    # ------------------------------------------------------------------

    def update(self, elapsed: float, dt: float) -> np.ndarray:
        n = len(self.positions)
        if n == 0:
            return np.zeros((0, 3), dtype=np.float32)

        # --- Spawn new drops ------------------------------------------
        lam = self.rate_hz * max(dt, 0.0)
        if lam > 0 and len(self.drops) < self.max_drops:
            new_count = self.rng.poisson(lam)
            for _ in range(int(new_count)):
                if len(self.drops) >= self.max_drops:
                    break
                src = int(self.rng.choice(self.spawn_indices))
                self.drops.append(_Drop(
                    x=float(self.positions[src, 0]),
                    y=float(self.positions[src, 1]),
                    z=float(self.positions[src, 2]),
                ))

        # --- Advance existing drops -----------------------------------
        alive: List[_Drop] = []
        for drop in self.drops:
            drop.z -= self.fall_speed * dt

            if drop.z < self.z_min:
                continue  # fell below the tree — remove

            # Find nearest LED within XY proximity AND Z proximity
            dxy = np.sqrt(
                (self.xy[:, 0] - drop.x) ** 2 +
                (self.xy[:, 1] - drop.y) ** 2
            )
            dz_abs = np.abs(self.z_vals - drop.z)
            mask = (dxy <= self.xy_wander) & (dz_abs <= self.z_prox)

            if np.any(mask):
                candidates = np.where(mask)[0]
                # Pick closest in 3D to the virtual drop position
                dist_3d = np.sqrt(
                    dxy[candidates] ** 2 + dz_abs[candidates] ** 2
                )
                best = candidates[int(np.argmin(dist_3d))]
                best_int = int(best)
                # Only append to trail if it's a new LED
                if len(drop.trail) == 0 or drop.trail[-1] != best_int:
                    drop.trail.append(best_int)
                    max_trail = self.tail_len + 1
                    if len(drop.trail) > max_trail:
                        drop.trail = drop.trail[-max_trail:]

            alive.append(drop)

        self.drops = alive

        # --- Render to RGB --------------------------------------------
        rgb = np.zeros((n, 3), dtype=np.float32)
        for drop in self.drops:
            trail = drop.trail
            if not trail:
                continue
            head = len(trail) - 1
            for i, led_idx in enumerate(trail):
                frac = (i / head) if head > 0 else 1.0
                intensity = 0.15 + 0.85 * frac
                for c in range(3):
                    v = intensity * self.drop_color[c]
                    if v > rgb[led_idx, c]:
                        rgb[led_idx, c] = v
        return rgb


# ------------------------------------------------------------------
# Internal drop state
# ------------------------------------------------------------------

@dataclass
class _Drop:
    """Mutable state for one active raindrop — a virtual falling point."""
    x: float
    y: float
    z: float
    trail: List[int] = field(default_factory=list)
