"""
Background asyncio task that continuously sends Art-Net packets to the Teensy.

The sender loop runs at ~10 FPS and delegates LED pattern generation to
pluggable *mode* objects (see :mod:`ledcontrolserver.modes`).  Each mode is
a subclass of :class:`~ledcontrolserver.modes.base.PatternMode` that
computes the desired universe state for one frame.  The base class owns the
diff-based sending infrastructure so individual modes stay focused on
pattern logic.

Key design decisions
--------------------
* **No inter-packet delay** – packets for a frame are sent back to back
  and followed by ArtSync (see ``modes/base.py``); the Teensy 4.1 firmware
  has a 48-packet UDP receive queue.

* **Step timing** – modes with timed steps (the locate sequences) tell the
  loop when their next step is due, so it wakes then rather than on its next
  regular tick.

* **Change-only (diff) sending** – handled by
  :class:`~ledcontrolserver.modes.base.PatternMode`.

* **Round-robin refresh** – a few unchanged universes are retransmitted each
  frame to recover from transient packet loss.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque

from .artnet import ArtNetSender
from .modes import FindMode, SequentialLocateMode, ParallelLocateMode, ClearMode
from .modes.animate import AnimateMode
from .modes.base import PatternMode
from .state import AppState, Mode, state_changed
from .websocket import broadcaster

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tuning constants
# ---------------------------------------------------------------------------
FRAME_INTERVAL = 0.1  # 100 ms → ~10 FPS
FPS_WINDOW_S = 5.0    # frame rate is reported as an average over this long


class ArtNetSenderLoop:
    """Manages the background sending loop, delegating to the active mode."""

    def __init__(self, state: AppState) -> None:
        self.state = state
        self.artnet = ArtNetSender()
        self._task: asyncio.Task | None = None  # type: ignore[type-arg]
        self._last_mode: Mode | None = None

        # Instantiate one of each mode; they are lightweight and keep their
        # own sequence-tracking state.
        self._modes: dict[Mode, PatternMode] = {
            Mode.FIND: FindMode(self.artnet),
            Mode.SIMPLE_LOCATE: SequentialLocateMode(self.artnet),
            Mode.SEQUENTIAL_LOCATE: SequentialLocateMode(self.artnet),
            Mode.PARALLEL_LOCATE: ParallelLocateMode(self.artnet),
            Mode.CLEAR: ClearMode(self.artnet),
            Mode.ANIMATE: AnimateMode(self.artnet),
        }
        # Let the two sequential aliases share the same instance.
        self._modes[Mode.SEQUENTIAL_LOCATE] = self._modes[Mode.SIMPLE_LOCATE]

        # Frame timing diagnostics
        self._frame_count: int = 0
        self._diag_total_ms: float = 0.0
        self._frame_times: deque[float] = deque(maxlen=1000)
        # The most recent failure in the loop, and when (time.time()); empty if none.
        self.last_error: str = ""
        self.last_error_time: float = 0.0

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        """Start the background sender loop."""
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        """Stop the background sender loop and turn off LEDs."""
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        # Best-effort turn off
        try:
            self.artnet.send_all_black()
        except Exception:
            pass

    def frames_per_second(self) -> float:
        """Frames sent to the controller per second, averaged over the last few seconds."""
        now = time.monotonic()
        recent = sum(1 for t in self._frame_times if now - t <= FPS_WINDOW_S)
        return recent / FPS_WINDOW_S

    # ------------------------------------------------------------------
    # Main loop
    # ------------------------------------------------------------------

    async def _loop(self) -> None:
        """Main send loop running at ~10 FPS, waking immediately on state changes."""
        while True:
            try:
                if self.state.teensy_ip and self.artnet.target_ip != self.state.teensy_ip:
                    self.artnet.set_target(self.state.teensy_ip)
                    # Invalidate every mode's diff cache when the target changes.
                    for mode in self._modes.values():
                        mode.reset()

                if self.state.sending:
                    if self.artnet.target_ip:
                        await self._send_frame()
                    elif broadcaster.has_clients:
                        # No Teensy connected but simulation viewers are watching —
                        # generate frames for the 3D view without sending Art-Net.
                        await self._send_simulation_only_frame()

            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.exception("Sender loop error")
                self.last_error = f"{type(exc).__name__}: {exc}"
                self.last_error_time = time.time()

            state_changed.clear()
            try:
                await asyncio.wait_for(state_changed.wait(), timeout=self._next_wait())
            except asyncio.TimeoutError:
                pass

    def _next_wait(self) -> float:
        """Seconds to sleep before the next frame.

        Normally one frame interval, but shorter when the active mode has a
        timed step due sooner — otherwise a locate step could only change on
        a loop tick and a 150 ms hold would alternate between 100 and 200 ms.
        """
        if not self.state.sending:
            return FRAME_INTERVAL
        mode_obj = self._modes.get(self.state.mode)
        until_step = mode_obj.seconds_until_next_step() if mode_obj is not None else None
        if until_step is None:
            return FRAME_INTERVAL
        return min(FRAME_INTERVAL, max(until_step, 0.001))

    # ------------------------------------------------------------------
    # Frame dispatch
    # ------------------------------------------------------------------

    async def _send_frame(self) -> None:
        """Dispatch one frame to the active mode."""
        t0 = time.monotonic()

        current_mode = self.state.mode
        mode_obj = self._modes.get(current_mode)

        # Detect mode transitions — reset the newly active mode.
        if current_mode != self._last_mode:
            if mode_obj is not None:
                mode_obj.reset()
            self._last_mode = current_mode
            # Notify WebSocket clients of mode change
            anim_name = self.state.animate.animation_name if current_mode == Mode.ANIMATE else ""
            await broadcaster.broadcast_mode(current_mode.value, anim_name)

        if mode_obj is not None:
            await mode_obj.send_frame(self.state)

            # Broadcast LED colours to WebSocket simulation clients
            if broadcaster.has_clients:
                rgb = mode_obj.get_led_colors(self.state)
                if rgb is not None:
                    await broadcaster.broadcast_frame(rgb)

        # Timing diagnostics — log every 100 frames
        elapsed_ms = (time.monotonic() - t0) * 1000
        self._diag_total_ms += elapsed_ms
        self._frame_count += 1
        self._frame_times.append(time.monotonic())

    async def _send_simulation_only_frame(self) -> None:
        """Generate a frame for WebSocket simulation clients without sending Art-Net."""
        current_mode = self.state.mode
        mode_obj = self._modes.get(current_mode)

        # Detect mode transitions
        if current_mode != self._last_mode:
            if mode_obj is not None:
                mode_obj.reset()
            self._last_mode = current_mode
            anim_name = self.state.animate.animation_name if current_mode == Mode.ANIMATE else ""
            await broadcaster.broadcast_mode(current_mode.value, anim_name)

        if mode_obj is not None:
            # Generate the frame (updates internal state) but skip Art-Net send
            await mode_obj.preview_frame(self.state)
            rgb = mode_obj.get_led_colors(self.state)
            if rgb is not None:
                await broadcaster.broadcast_frame(rgb)
