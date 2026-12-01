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

import numpy as np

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

    async def preview_frame(self, state: AppState) -> None:
        """Generate one frame without transmitting it.

        Used when no controller address is set but 3D viewers are connected:
        the frame is kept so :meth:`get_led_colors` can report it.
        """
        desired = await self.generate_frame(state)
        if desired is not None:
            self._last_sent = dict(desired)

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

    def seconds_until_next_step(self) -> float | None:
        """Time until this mode's output next changes, for timed sequences.

        The sender loop wakes at this moment instead of waiting for its next
        regular tick, so steps last their configured time rather than being
        rounded up to a multiple of the loop interval.  ``None`` (the default)
        means the mode has no step timing.
        """
        return None

    def get_led_colors(self, state: AppState) -> np.ndarray | None:
        """Return the current per-LED RGB as (N, 3) float [0, 1] array.

        The default implementation reconstructs from the last-sent universe
        data.  Modes that already have the RGB array (e.g. AnimateMode)
        should override this for efficiency.

        Returns None if no frame has been sent yet.
        """
        if not self._last_sent:
            return None
        return self._universes_to_led_colors(self._last_sent, state)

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

    @staticmethod
    def _universes_to_led_colors(
        universes: dict[int, bytes], state: AppState
    ) -> np.ndarray:
        """Reconstruct per-LED (N, 3) float [0, 1] RGB from universe data."""
        from ..artnet import ArtNetSender  # noqa: PLC0415

        strip_counts = state.saved_strip_led_counts
        total = sum(strip_counts)
        result = np.zeros((total, 3), dtype=np.float32)
        led_offset = 0
        for strip_idx, count in enumerate(strip_counts):
            base_universe = strip_idx * ArtNetSender.UNIVERSES_PER_STRIP
            for u in range(ArtNetSender.UNIVERSES_PER_STRIP):
                univ = base_universe + u
                data = universes.get(univ)
                if data is None:
                    continue
                start_led = u * ArtNetSender.LEDS_PER_UNIVERSE
                n_leds = min(len(data) // 3, ArtNetSender.LEDS_PER_UNIVERSE)
                for i in range(n_leds):
                    if start_led + i >= count:
                        break  # headroom beyond this strip's LEDs, not the next strip
                    global_idx = led_offset + start_led + i
                    if global_idx < total:
                        result[global_idx, 0] = data[i * 3] / 255.0
                        result[global_idx, 1] = data[i * 3 + 1] / 255.0
                        result[global_idx, 2] = data[i * 3 + 2] / 255.0
            led_offset += count
        return result
