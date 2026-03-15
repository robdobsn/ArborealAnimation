"""
Find mode — lights up a configurable number of LEDs on the active strip
with optional solid/strobe pattern, colour and intensity control.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from ..artnet import ArtNetSender
from ..state import Pattern
from .base import PatternMode

if TYPE_CHECKING:
    from ..state import AppState

# ---------------------------------------------------------------------------
# Tuning constants
# ---------------------------------------------------------------------------
STROBE_HALF_PERIOD = 0.2  # 200 ms on / off → 2.5 Hz strobe

# Minimum LEDs to cover per strip (1 full Art-Net universe = 170 LEDs).
MIN_COVERAGE_LEDS = 170
# Extra headroom beyond saved count.
COVERAGE_HEADROOM = 100


class FindMode(PatternMode):
    """Light *led_count* LEDs on the active strip; other strips stay black."""

    def __init__(self, artnet: ArtNetSender) -> None:
        super().__init__(artnet)
        self._strobe_on: bool = True
        self._strobe_toggle_time: float = 0.0

    def reset(self) -> None:
        super().reset()
        self._strobe_on = True
        self._strobe_toggle_time = 0.0

    async def generate_frame(self, state: AppState) -> dict[int, bytes] | None:
        fs = state.find
        strip = state.active_strip
        saved = state.saved_strip_led_counts
        now = time.monotonic()

        # Strobe timing
        if fs.pattern == Pattern.STROBE:
            if now - self._strobe_toggle_time >= STROBE_HALF_PERIOD:
                self._strobe_on = not self._strobe_on
                self._strobe_toggle_time = now
        else:
            self._strobe_on = True

        if self._strobe_on:
            r = int(fs.color[0] * fs.intensity / 255)
            g = int(fs.color[1] * fs.intensity / 255)
            b = int(fs.color[2] * fs.intensity / 255)
        else:
            r, g, b = 0, 0, 0

        # Build desired universe state for every strip.
        desired: dict[int, bytes] = {}
        for s in range(ArtNetSender.NUM_STRIPS):
            saved_count = saved[s] if s < len(saved) else 0
            if s == strip:
                coverage = max(saved_count + COVERAGE_HEADROOM, fs.led_count, MIN_COVERAGE_LEDS)
                leds = ([(r, g, b)] * fs.led_count
                        + [(0, 0, 0)] * (coverage - fs.led_count))
            else:
                coverage = max(saved_count + COVERAGE_HEADROOM, MIN_COVERAGE_LEDS)
                leds = [(0, 0, 0)] * coverage
            desired.update(self.artnet.build_strip_universes(s, leds))

        return desired
