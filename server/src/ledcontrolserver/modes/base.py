"""
Abstract base class for LED pattern modes.

Every mode receives the full ``AppState`` and an ``ArtNetSender`` reference,
then computes the desired universe state for one frame.  The base class owns
the diff-based sending infrastructure so that concrete modes only need to
return ``{universe: dmx_bytes}`` dicts.
"""

from __future__ import annotations

import abc
import asyncio
import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..artnet import ArtNetSender
    from ..state import AppState

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Shared constants
# ---------------------------------------------------------------------------

# Delay between consecutive UDP packets (seconds).
# Set to 0 for fastest possible delivery — the Teensy 4.1 has a 48-packet
# UDP receive queue so burst sending is safe.  A non-zero value here would
# be rounded up to ~15 ms on Windows due to timer resolution, which makes
# ArtSync-based frame synchronisation unusable.
INTER_PACKET_DELAY = 0

# Number of *unchanged* universes to refresh each frame via round-robin.
ROUND_ROBIN_REFRESH = 2

# A full universe worth of black DMX data (170 LEDs × 3 = 510 bytes).
BLACK_UNIVERSE = bytes(510)


class PatternMode(abc.ABC):
    """Base class for all LED pattern modes.

    Subclasses must implement :meth:`generate_frame` which returns the
    desired ``{universe: dmx_bytes}`` mapping for the current frame, or
    ``None`` when nothing needs to change.

    The base class provides :meth:`send_frame` which wraps
    :meth:`generate_frame` with diff-based universe sending.
    """

    def __init__(self, artnet: ArtNetSender) -> None:
        self.artnet = artnet
        # Diff-based sending — tracks last-sent DMX bytes per universe.
        self._last_sent: dict[int, bytes] = {}
        # Round-robin refresh cursor.
        self._refresh_cursor: int = 0

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def reset(self) -> None:
        """Called when this mode becomes active (on mode switch).

        Subclasses can override to reset sequence timers etc.
        The base implementation clears the diff cache.
        """
        self._last_sent.clear()
        self._refresh_cursor = 0

    async def send_frame(self, state: AppState) -> None:
        """Generate one frame and transmit changed universes.

        Calls :meth:`generate_frame`; if it returns a universe dict the
        diff-based sender transmits only the changes.
        """
        desired = await self.generate_frame(state)
        if desired is not None:
            await self._send_universes(desired)

    # ------------------------------------------------------------------
    # Abstract
    # ------------------------------------------------------------------

    @abc.abstractmethod
    async def generate_frame(self, state: AppState) -> dict[int, bytes] | None:
        """Compute the desired universe state for one frame.

        Returns:
            A mapping of ``{universe_number: dmx_bytes}`` representing every
            LED that should be sent, or ``None`` if the output hasn't changed
            since the last call and no retransmission is needed.
        """

    # ------------------------------------------------------------------
    # Diff-based universe sender
    # ------------------------------------------------------------------

    async def _send_universes(self, desired: dict[int, bytes]) -> None:
        """Transmit only the universes that changed, plus a few round-robin
        refreshes, with an inter-packet delay between every UDP send.
        """
        # 1. Universes whose data has changed since last frame.
        changed: list[int] = [
            u for u, d in desired.items() if self._last_sent.get(u) != d
        ]

        # 2. Universes that were active last frame but are no longer desired.
        removed: list[int] = [
            u for u in self._last_sent if u not in desired
        ]

        # 3. Round-robin refresh of unchanged universes.
        all_desired = sorted(desired)
        refresh: list[int] = []
        if all_desired:
            changed_set = set(changed)
            for _ in range(ROUND_ROBIN_REFRESH):
                self._refresh_cursor %= len(all_desired)
                candidate = all_desired[self._refresh_cursor]
                self._refresh_cursor += 1
                if candidate not in changed_set:
                    refresh.append(candidate)

        # 4. Build ordered send queue: changed → removed (black) → refresh.
        send_queue: list[tuple[int, bytes]] = []
        for u in changed:
            send_queue.append((u, desired[u]))
        for u in removed:
            send_queue.append((u, BLACK_UNIVERSE))
        for u in refresh:
            send_queue.append((u, desired[u]))

        # 5. Transmit all packets, then ArtSync.
        for universe, data in send_queue:
            self.artnet.send_dmx(universe, data)

        # 6. Send ArtSync so the firmware knows this batch is complete.
        #    The firmware's pendingShow_ guard ensures show() only fires
        #    when pixel data actually changed (memcmp), so sending ArtSync
        #    with round-robin refreshes of identical data is harmless and
        #    keeps the firmware's sync-mode timeout from triggering.
        if send_queue:
            self.artnet.send_sync()

        # 7. Update cache.
        self._last_sent = dict(desired)

    # ------------------------------------------------------------------
    # Helpers available to all modes
    # ------------------------------------------------------------------

    @staticmethod
    def global_to_strip(
        global_led: int, strip_counts: list[int]
    ) -> tuple[int, int]:
        """Convert a global LED index to *(strip_number, position_within_strip)*."""
        offset = 0
        for i, count in enumerate(strip_counts):
            if global_led < offset + count:
                return (i, global_led - offset)
            offset += count
        last = len(strip_counts) - 1
        return (last, strip_counts[last] - 1)
