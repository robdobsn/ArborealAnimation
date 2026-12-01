"""
Sequential Locate mode — flashes LEDs one-at-a-time (in chunks of 10)
with sync headers so cameras can identify each LED by its position in
the temporal sequence.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from ..artnet import ArtNetSender
from .base import PatternMode

if TYPE_CHECKING:
    from ..state import AppState

CHUNK_SIZE = 10


class SequentialLocateMode(PatternMode):
    """Flash LEDs sequentially in chunks for camera-based 3-D location."""

    def __init__(self, artnet: ArtNetSender) -> None:
        super().__init__(artnet)
        self._start_time: float | None = None
        self._last_period: int = -1
        self._strip_counts: list[int] = []
        self._period_ms: int = 0

    def reset(self) -> None:
        super().reset()
        self._start_time = None
        self._last_period = -1
        self._strip_counts = []
        self._period_ms = 0

    def seconds_until_next_step(self) -> float | None:
        if self._start_time is None or self._period_ms <= 0:
            return None
        step_s = self._period_ms / 1000.0
        return step_s - ((time.monotonic() - self._start_time) % step_s)

    async def generate_frame(self, state: AppState) -> dict[int, bytes] | None:
        sl = state.simple_locate
        strip_counts = list(sl.strip_led_counts)
        period_ms = sl.period_ms
        total_leds = sum(strip_counts)
        if total_leds == 0:
            return None

        # Reset sequence when settings change.
        if (self._strip_counts != strip_counts
                or self._period_ms != period_ms):
            self._start_time = None
            self._strip_counts = strip_counts
            self._period_ms = period_ms

        period_s = period_ms / 1000.0
        now = time.monotonic()

        if self._start_time is None:
            self._start_time = now
            self._last_period = -1

        elapsed = now - self._start_time
        current_period = int(elapsed / period_s)

        # Sequence structure
        num_chunks = (total_leds + CHUNK_SIZE - 1) // CHUNK_SIZE
        sync_header_periods = 6
        periods_per_chunk = CHUNK_SIZE + 2  # 10 LED periods + ON + OFF
        total_periods = sync_header_periods + num_chunks * periods_per_chunk

        current_period = current_period % total_periods

        # Only recompute / resend when the period advances.
        if current_period == self._last_period:
            return None
        self._last_period = current_period

        # Intensity-scaled colours for sync pulses vs individual LEDs
        si = sl.sync_intensity
        li = sl.led_intensity
        sync_color = (si, si, si)
        led_color = (li, li, li)
        black = (0, 0, 0)
        strip_data: list[list[tuple[int, int, int]]] = [
            [black] * count for count in strip_counts
        ]

        if current_period < sync_header_periods:
            if current_period % 2 == 0:
                for i, count in enumerate(strip_counts):
                    strip_data[i] = [sync_color] * count
        else:
            chunk_offset = current_period - sync_header_periods
            chunk_idx = chunk_offset // periods_per_chunk
            period_in_chunk = chunk_offset % periods_per_chunk

            if period_in_chunk < CHUNK_SIZE:
                global_led = chunk_idx * CHUNK_SIZE + period_in_chunk
                if global_led < total_leds:
                    sn, lp = self.global_to_strip(global_led, strip_counts)
                    strip_data[sn][lp] = led_color
            elif period_in_chunk == CHUNK_SIZE:
                for i, count in enumerate(strip_counts):
                    strip_data[i] = [sync_color] * count

        # Build desired universe state with a small headroom tail.
        desired: dict[int, bytes] = {}
        for strip_num in range(len(strip_counts)):
            data = strip_data[strip_num]
            data = data + [black] * CHUNK_SIZE
            desired.update(self.artnet.build_strip_universes(strip_num, data))

        return desired
