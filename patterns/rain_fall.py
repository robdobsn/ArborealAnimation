from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .base import Animation, AnimationMetadata, ParamDef
from .factory import AnimationRegistry


@dataclass(frozen=True)
class _RainMetadata(AnimationMetadata):
    pass


@AnimationRegistry.register
class RainFallAnimation(Animation):
    metadata = _RainMetadata(
        name="rain_fall",
        description="Simulate falling raindrops cascading down the LEDs.",
        parameters={
            "rate_hz": "Average drops per second per 100 LEDs.",
            "fall_speed_mm_s": "Drop speed in millimetres per second.",
            "color": "Raindrop colour (RGB 0-255).",
        },
        param_defs=[
            ParamDef("rate_hz", "Drop Rate", "float", 2.0, 0.1, 20.0, 0.1, "Drops per second per 100 LEDs"),
            ParamDef("fall_speed_mm_s", "Fall Speed", "float", 750.0, 50.0, 3000.0, 50.0, "Drop falling speed (mm/s)"),
            ParamDef("color", "Raindrop Colour", "color", [0, 217, 255], description="Colour of raindrops"),
        ],
    )

    def configure(self, **kwargs: Any) -> None:  # type: ignore[override]
        self.rate_hz = max(0.1, float(kwargs.get("rate_hz", 2.0)))
        self.fall_speed = max(10.0, float(kwargs.get("fall_speed_mm_s", 750.0)))
        self.tail_length = max(10.0, float(kwargs.get("tail_length_mm", 300.0)))
        self.peak_intensity = float(kwargs.get("rain_intensity", 1.0))
        self.peak_intensity = float(np.clip(self.peak_intensity, 0.0, 1.0))

        # Raindrop colour (RGB 0-255 from UI, normalised to 0-1)
        color_raw = kwargs.get("color", [0, 217, 255])
        if isinstance(color_raw, (list, tuple)) and len(color_raw) == 3:
            self.rain_color = np.array(color_raw, dtype=float) / 255.0
        else:
            self.rain_color = np.array([0.0, 0.85, 1.0])

        direction = float(kwargs.get("direction_sign", 1.0))
        self.direction_sign = 1.0 if direction >= 0 else -1.0

        self.led_positions = np.asarray(self.led_positions, dtype=float)
        self.z_coords = self.led_positions[:, 2]
        self.min_z = float(np.min(self.z_coords)) if len(self.z_coords) else 0.0
        self.max_z = float(np.max(self.z_coords)) if len(self.z_coords) else 0.0
        if np.isclose(self.max_z, self.min_z):
            self.max_z = self.min_z + max(1.0, self.tail_length)

        if self.direction_sign > 0:
            self.top_z = self.min_z
            self.bottom_z = self.max_z
        else:
            self.top_z = self.max_z
            self.bottom_z = self.min_z
        self.spawn_start = self.top_z - self.direction_sign * self.tail_length

        self.rng = np.random.default_rng()
        self.drops: list[float] = []
        led_count = max(1, len(self.led_positions))
        self.rate_scale = led_count / 100.0

    def update(self, elapsed: float, dt: float) -> np.ndarray:  # type: ignore[override]
        lam = self.rate_hz * self.rate_scale * max(dt, 0.0)
        if lam > 0.0:
            new_drops = self.rng.poisson(lam)
            for _ in range(int(new_drops)):
                offset = self.rng.uniform(0.0, self.tail_length)
                head = self.spawn_start + self.direction_sign * offset
                self.drops.append(head)

        if self.drops:
            fall_step = self.direction_sign * self.fall_speed * dt
            for index in range(len(self.drops)):
                self.drops[index] += fall_step
            limit = self.bottom_z + self.direction_sign * self.tail_length
            if self.direction_sign > 0:
                self.drops = [head for head in self.drops if head < limit]
            else:
                self.drops = [head for head in self.drops if head > limit]

        intensities = np.zeros(len(self.led_positions), dtype=np.float32)
        if not self.drops:
            return intensities

        for head_z in self.drops:
            delta = (head_z - self.z_coords) * self.direction_sign
            mask = (delta >= 0.0) & (delta <= self.tail_length)
            if not np.any(mask):
                continue
            values = (1.0 - (delta[mask] / self.tail_length)) * self.peak_intensity
            updated = np.maximum(intensities[mask], values).astype(np.float32, copy=False)
            intensities[mask] = updated

        # Return RGB using the configured raindrop colour
        rgb = np.zeros((len(intensities), 3), dtype=np.float32)
        for c in range(3):
            rgb[:, c] = intensities * self.rain_color[c]
        return rgb
