"""
Parallel Locate mode — binary-coded LED identification.

Every LED simultaneously encodes its index in binary over a sequence of
ON/OFF steps so that cameras can decode each LED's identity in
post-processing.  The cycle has four phases:

  S+A  Sync & Anchor   (6 steps: alternating ALL-ON / ALL-OFF)
  B    Binary encoding  (NUM_BITS steps — one bit of each LED's index)
  R    Inverted encoding (NUM_INVERTED steps — redundancy for lower bits)
  C    Check & Guard    (4 steps: parity, all-on, 2× all-off)
"""

from __future__ import annotations

import math
import time
from typing import TYPE_CHECKING

from ..artnet import ArtNetSender
from .base import PatternMode

if TYPE_CHECKING:
    from ..state import AppState


def _popcount(n: int) -> int:
    """Return the number of 1-bits in *n*."""
    return bin(n).count("1")


class ParallelLocateMode(PatternMode):
    """Binary-coded parallel LED identification sequence."""

    def __init__(self, artnet: ArtNetSender) -> None:
        super().__init__(artnet)
        self._start_time: float | None = None
        self._last_step: int = -1
        self._strip_counts: list[int] = []
        self._hold_ms: int = 0

    def reset(self) -> None:
        super().reset()
        self._start_time = None
        self._last_step = -1
        self._strip_counts = []
        self._hold_ms = 0

    def seconds_until_next_step(self) -> float | None:
        if self._start_time is None or self._hold_ms <= 0:
            return None
        step_s = self._hold_ms / 1000.0
        return step_s - ((time.monotonic() - self._start_time) % step_s)

    async def generate_frame(self, state: AppState) -> dict[int, bytes] | None:
        pl = state.parallel_locate
        strip_counts = list(pl.strip_led_counts)
        hold_ms = pl.hold_time_ms
        total_leds = sum(strip_counts)
        if total_leds == 0:
            return None

        # Derived parameters
        num_bits = max(1, math.ceil(math.log2(total_leds))) if total_leds > 1 else 1
        num_inverted = min(7, num_bits)
        total_steps = num_bits + num_inverted + 10  # 6 sync + B + R + 4 check

        # Reset sequence when settings change.
        if (self._strip_counts != strip_counts
                or self._hold_ms != hold_ms):
            self._start_time = None
            self._strip_counts = strip_counts
            self._hold_ms = hold_ms

        hold_s = hold_ms / 1000.0
        now = time.monotonic()

        if self._start_time is None:
            self._start_time = now
            self._last_step = -1

        elapsed = now - self._start_time
        current_step = int(elapsed / hold_s) % total_steps

        # Only recompute / resend when the step advances.
        if current_step == self._last_step:
            return None
        self._last_step = current_step

        iv = pl.intensity
        r, g, b = pl.color
        on = (r * iv // 255, g * iv // 255, b * iv // 255)
        black = (0, 0, 0)

        # Phase boundaries
        sync_end = 6
        binary_end = sync_end + num_bits
        inverted_end = binary_end + num_inverted

        # Compute per-LED ON/OFF state based on the current step.
        led_states: list[tuple[int, int, int]]

        if current_step < sync_end:
            # Phase S+A: alternating ALL-ON / ALL-OFF
            led_states = [on] * total_leds if current_step % 2 == 0 else [black] * total_leds

        elif current_step < binary_end:
            # Phase B: bit k of each LED's index
            k = current_step - sync_end
            led_states = [on if ((i >> k) & 1) else black for i in range(total_leds)]

        elif current_step < inverted_end:
            # Phase R: inverse of bit k
            k = current_step - binary_end
            led_states = [on if not ((i >> k) & 1) else black for i in range(total_leds)]

        else:
            # Phase C: Check & Guard
            phase_offset = current_step - inverted_end
            if phase_offset == 0:
                # Parity: ON if popcount(i) is odd
                led_states = [on if (_popcount(i) % 2 == 1) else black for i in range(total_leds)]
            elif phase_offset == 1:
                # End-of-cycle marker: ALL ON
                led_states = [on] * total_leds
            else:
                # Background reference + guard: ALL OFF
                led_states = [black] * total_leds

        # Split flat LED list into per-strip arrays and build universes.
        desired: dict[int, bytes] = {}
        offset = 0
        for strip_num, count in enumerate(strip_counts):
            strip_data = led_states[offset:offset + count]
            # Small black headroom so trailing LEDs are cleared
            strip_data = strip_data + [black] * min(20, ArtNetSender.LEDS_PER_UNIVERSE)
            desired.update(self.artnet.build_strip_universes(strip_num, strip_data))
            offset += count

        return desired
