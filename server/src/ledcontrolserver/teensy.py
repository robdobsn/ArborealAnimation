"""
Watches whether the Teensy is answering, so monitoring notices when it drops
off the network.  Art-Net DMX is fire-and-forget UDP, so sending alone never
shows that nothing is listening; instead the Teensy is sent an ArtPoll every
few seconds and its ArtPollReply is noted.
"""

from __future__ import annotations

import asyncio
import logging
import time

from .artnet import poll_node
from .state import AppState

log = logging.getLogger(__name__)

POLL_INTERVAL_S = 10.0
REPLY_TIMEOUT_S = 2.0
# How long the Teensy may stay silent while it should be lit before that is an
# error.  Covers the odd lost reply and the Teensy booting after power-on.
SILENT_LIMIT_S = 60.0


class TeensyMonitor:
    """Polls the Teensy and reports when it stops answering."""

    def __init__(self, state: AppState) -> None:
        self.state = state
        self.last_reply = 0.0       # time.time() of the last reply; 0 if none yet
        self._last_reply_mono = 0.0
        self._expected_since: float | None = None   # monotonic; None while the Teensy need not be up
        self._ip = ""
        self._task: asyncio.Task | None = None  # type: ignore[type-arg]

    async def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    def _expected(self) -> bool:
        """The Teensy should be up while the server is sending to it."""
        return bool(self.state.teensy_ip) and self.state.sending

    def update(self, replied: bool, now: float | None = None) -> None:
        """Note the result of one poll."""
        now = time.monotonic() if now is None else now
        if self.state.teensy_ip != self._ip:
            # A different Teensy: forget what was known about the old one.
            self._ip = self.state.teensy_ip
            self.last_reply = 0.0
            self._last_reply_mono = 0.0
            self._expected_since = None
        if replied:
            self.last_reply = time.time()
            self._last_reply_mono = now
        if self._expected():
            if self._expected_since is None:
                self._expected_since = now
        else:
            self._expected_since = None

    def error(self, now: float | None = None) -> str:
        """Empty while all is well, otherwise why the Teensy looks to be missing."""
        if self._expected_since is None:
            return ""
        now = time.monotonic() if now is None else now
        silent = now - max(self._expected_since, self._last_reply_mono)
        if silent <= SILENT_LIMIT_S:
            return ""
        return f"Teensy at {self._ip} has not answered for {silent:.0f} s"

    async def _loop(self) -> None:
        was_error = False
        while True:
            try:
                ip = self.state.teensy_ip
                replied = bool(ip) and await asyncio.to_thread(poll_node, ip, REPLY_TIMEOUT_S) is not None
                self.update(replied)
                err = self.error()
                if bool(err) != was_error:
                    if err:
                        log.warning("%s", err)
                    else:
                        log.info("Teensy at %s is answering again", ip)
                    was_error = bool(err)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Teensy poll failed")
            await asyncio.sleep(POLL_INTERVAL_S)


# The running monitor, set when the application starts.
monitor: TeensyMonitor | None = None
