"""
Clear mode — sends all-black to every universe.

The first pass sends every universe with a deliberately large inter-packet
delay (50 ms) so each packet can be verified in isolation.  Subsequent
frames maintain the cleared state with a single round-robin universe per
frame.

Because the first pass needs direct control over pacing (bypassing the
diff engine), this mode overrides :meth:`send_frame` rather than just
:meth:`generate_frame`.
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

import numpy as np

from ..artnet import ArtNetSender
from .base import BLACK_UNIVERSE, PatternMode

if TYPE_CHECKING:
    from ..state import AppState

log = logging.getLogger(__name__)

# Delay between packets in CLEAR mode (seconds).
CLEAR_PACKET_DELAY = 0.050  # 50 ms


class ClearMode(PatternMode):
    """Send all-black to every universe across all strips."""

    def __init__(self, artnet: ArtNetSender) -> None:
        super().__init__(artnet)
        self._initial_pass_done: bool = False
        self._refresh_universe: int = 0

    def reset(self) -> None:
        super().reset()
        self._initial_pass_done = False
        self._refresh_universe = 0

    async def send_frame(self, state: AppState) -> None:
        """Override the base send_frame to handle the special initial pass."""
        total_universes = ArtNetSender.NUM_STRIPS * ArtNetSender.UNIVERSES_PER_STRIP

        if not self._initial_pass_done:
            # First pass: send every universe with a large gap.
            log.info(
                "CLEAR mode: sending %d black universes with %dms gap",
                total_universes,
                int(CLEAR_PACKET_DELAY * 1000),
            )
            for universe in range(total_universes):
                self.artnet.send_dmx(universe, BLACK_UNIVERSE)
                log.info("  sent universe %d", universe)
                if universe < total_universes - 1:
                    await asyncio.sleep(CLEAR_PACKET_DELAY)
            self._initial_pass_done = True
            self._refresh_universe = 0
            self._last_sent.clear()
            log.info("CLEAR mode: initial pass complete")
        else:
            # Maintenance: resend one universe per frame round-robin.
            universe = self._refresh_universe % total_universes
            self.artnet.send_dmx(universe, BLACK_UNIVERSE)
            self._refresh_universe += 1

    async def generate_frame(self, state: AppState) -> dict[int, bytes] | None:
        # Not used — send_frame is overridden — but required by ABC.
        return None

    def get_led_colors(self, state: AppState) -> np.ndarray:
        """Every LED is off (so the 3D view clears too)."""
        return np.zeros((sum(state.saved_strip_led_counts), 3), dtype=np.float32)
