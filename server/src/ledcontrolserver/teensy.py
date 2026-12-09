"""
Watches whether the Teensy is answering, so monitoring notices when it drops
off the network, and finds it again if it comes back at a different address.

Art-Net DMX is fire-and-forget UDP, so sending alone never shows that nothing
is listening; instead the Teensy is sent an ArtPoll every few seconds and its
ArtPollReply is noted.  The reply carries the Teensy's MAC, which is kept with
its address.  The Teensy gets its address by DHCP, so if it goes quiet an
ArtPoll is broadcast and, if the same MAC answers from a new address, the
server switches to that address.
"""

from __future__ import annotations

import asyncio
import logging
import time

from . import artnet
from .state import AppState, save_run_state, state_changed

log = logging.getLogger(__name__)

POLL_INTERVAL_S = 10.0
REPLY_TIMEOUT_S = 2.0
# How long the Teensy may stay silent while it should be lit before that is an
# error.  Covers the odd lost reply and the Teensy booting after power-on.
SILENT_LIMIT_S = 60.0
# How long it is silent while it should be lit before looking for it elsewhere,
# and how often to look after that.
REDISCOVER_AFTER_S = 30.0
DISCOVER_TIMEOUT_S = 2.0


class TeensyMonitor:
    """Polls the Teensy, reports when it stops answering and finds it if it moves."""

    def __init__(self, state: AppState) -> None:
        self.state = state
        self.last_reply = 0.0       # time.time() of the last reply; 0 if none yet
        self._last_reply_mono = 0.0
        self._expected_since: float | None = None   # monotonic; None while the Teensy need not be up
        self._last_discover = 0.0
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

    def update(self, reply: artnet.ArtNetDevice | None, now: float | None = None) -> None:
        """Note the result of one poll."""
        now = time.monotonic() if now is None else now
        if self.state.teensy_ip != self._ip:
            # A different Teensy: forget what was known about the old one.
            self._ip = self.state.teensy_ip
            self.last_reply = 0.0
            self._last_reply_mono = 0.0
            self._expected_since = None
        if reply is not None:
            self.last_reply = time.time()
            self._last_reply_mono = now
            if reply.mac and reply.mac != self.state.teensy_mac:
                self.state.teensy_mac = reply.mac
                save_run_state(self.state)
        if self._expected():
            if self._expected_since is None:
                self._expected_since = now
        else:
            self._expected_since = None

    def _silent_for(self, now: float) -> float:
        """How long it has been quiet while it should be lit; 0 while it need not be up."""
        if self._expected_since is None:
            return 0.0
        return now - max(self._expected_since, self._last_reply_mono)

    def error(self, now: float | None = None) -> str:
        """Empty while all is well, otherwise why the Teensy looks to be missing."""
        silent = self._silent_for(time.monotonic() if now is None else now)
        if silent <= SILENT_LIMIT_S:
            return ""
        return f"Teensy at {self._ip} has not answered for {silent:.0f} s"

    def should_rediscover(self, now: float) -> bool:
        return (bool(self.state.teensy_mac)
                and self._silent_for(now) >= REDISCOVER_AFTER_S
                and now - self._last_discover >= REDISCOVER_AFTER_S)

    def moved_to(self, devices: list[artnet.ArtNetDevice], now: float) -> None:
        """Switch to the Teensy's new address if it is among the devices found."""
        self._last_discover = now
        for device in devices:
            if device.mac == self.state.teensy_mac and device.ip != self.state.teensy_ip:
                log.warning("Teensy %s has moved from %s to %s; sending there now",
                            device.mac, self.state.teensy_ip, device.ip)
                self.state.teensy_ip = device.ip
                save_run_state(self.state)
                state_changed.set()
                self.update(device, now)
                return

    async def check(self, now: float | None = None) -> None:
        """Poll the Teensy once, and look for it elsewhere if it has gone quiet."""
        ip = self.state.teensy_ip
        reply = await asyncio.to_thread(artnet.poll_node, ip, REPLY_TIMEOUT_S) if ip else None
        now = time.monotonic() if now is None else now
        self.update(reply, now)
        if self.should_rediscover(now):
            self.moved_to(await artnet.discover_artnet_devices(DISCOVER_TIMEOUT_S), now)

    async def _loop(self) -> None:
        was_error = False
        while True:
            try:
                await self.check()
                err = self.error()
                if bool(err) != was_error:
                    if err:
                        log.warning("%s", err)
                    else:
                        log.info("Teensy at %s is answering again", self.state.teensy_ip)
                    was_error = bool(err)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Teensy poll failed")
            await asyncio.sleep(POLL_INTERVAL_S)


# The running monitor, set when the application starts.
monitor: TeensyMonitor | None = None
