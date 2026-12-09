"""Tests for noticing when the Teensy stops answering, and finding it if it moves."""

from __future__ import annotations

import asyncio
import socket
import struct
import threading
from pathlib import Path

import pytest

from ledcontrolserver import artnet, project, state as state_module
from ledcontrolserver.artnet import ARTNET_HEADER, OPCODE_POLL, OPCODE_POLL_REPLY, ArtNetDevice, poll_node
from ledcontrolserver.state import AppState
from ledcontrolserver.teensy import REDISCOVER_AFTER_S, SILENT_LIMIT_S, TeensyMonitor

MAC = "DE:AD:BE:EF:FE:ED"
OK = ArtNetDevice(ip="192.168.86.211", short_name="ScaderLeds-T41", long_name="", num_ports=4, mac=MAC)


@pytest.fixture(autouse=True)
def project_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(project, "_project_dir", tmp_path)
    monkeypatch.setattr(state_module, "_last_saved_run_state", None)
    return tmp_path


def _monitor(sending: bool = True) -> TeensyMonitor:
    st = AppState()
    st.teensy_ip = "192.168.86.211"
    st.sending = sending
    return TeensyMonitor(st)


def test_no_error_while_answering() -> None:
    m = _monitor()
    for t in range(0, 300, 10):
        m.update(OK, now=float(t))
        assert m.error(now=float(t)) == ""
    assert m.last_reply > 0


def test_error_after_a_minute_of_silence() -> None:
    m = _monitor()
    m.update(OK, now=0.0)
    m.update(None, now=30.0)
    assert m.error(now=30.0) == ""                      # a lost reply or two is fine
    m.update(None, now=SILENT_LIMIT_S + 10)
    assert "192.168.86.211" in m.error(now=SILENT_LIMIT_S + 10)
    m.update(OK, now=SILENT_LIMIT_S + 20)
    assert m.error(now=SILENT_LIMIT_S + 20) == ""       # back again


def test_grace_after_starting_to_send() -> None:
    # Never answered yet, e.g. just powered on and still booting.
    m = _monitor()
    m.update(None, now=1000.0)
    assert m.error(now=1000.0 + SILENT_LIMIT_S - 1) == ""
    assert m.error(now=1000.0 + SILENT_LIMIT_S + 1) != ""


def test_no_error_while_not_sending() -> None:
    # Tree turned off (power may be cut), so silence is expected.
    m = _monitor(sending=False)
    for t in range(0, 600, 10):
        m.update(None, now=float(t))
    assert m.error(now=600.0) == ""
    # Turning the tree back on starts a fresh grace period.
    m.state.sending = True
    m.update(None, now=600.0)
    assert m.error(now=630.0) == ""


def test_changing_teensy_forgets_the_old_one() -> None:
    m = _monitor()
    m.update(None, now=0.0)
    m.state.teensy_ip = "192.168.86.224"
    m.update(None, now=200.0)
    assert m.error(now=200.0 + SILENT_LIMIT_S - 1) == ""


def test_reply_remembers_the_mac() -> None:
    m = _monitor()
    m.update(OK, now=0.0)
    assert m.state.teensy_mac == MAC
    assert state_module.load_run_state()["teensy_mac"] == MAC


def _silent_monitor(monkeypatch: pytest.MonkeyPatch, found: list[ArtNetDevice]) -> tuple[TeensyMonitor, list[int]]:
    """A monitor whose Teensy stops answering, with a network holding `found`."""
    discovers: list[int] = []

    async def discover(timeout: float = 2.0) -> list[ArtNetDevice]:
        discovers.append(1)
        return found

    monkeypatch.setattr(artnet, "poll_node", lambda ip, timeout=2.0: None)
    monkeypatch.setattr(artnet, "discover_artnet_devices", discover)
    m = _monitor()
    m.update(OK, now=0.0)
    return m, discovers


def test_finds_the_teensy_at_a_new_address(monkeypatch: pytest.MonkeyPatch) -> None:
    moved = ArtNetDevice(ip="192.168.86.99", short_name="ScaderLeds-T41", long_name="", num_ports=4, mac=MAC)
    other = ArtNetDevice(ip="192.168.86.50", short_name="Other", long_name="", num_ports=1, mac="02:00:00:00:00:01")
    m, discovers = _silent_monitor(monkeypatch, [other, moved])
    asyncio.run(m.check(now=REDISCOVER_AFTER_S - 1))
    assert discovers == [] and m.state.teensy_ip == "192.168.86.211"   # not yet
    asyncio.run(m.check(now=REDISCOVER_AFTER_S + 1))
    assert discovers == [1]
    assert m.state.teensy_ip == "192.168.86.99"
    assert m.error(now=REDISCOVER_AFTER_S + 1) == ""
    assert state_module.load_run_state()["teensy_ip"] == "192.168.86.99"


def test_keeps_looking_at_intervals_while_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    m, discovers = _silent_monitor(monkeypatch, [])
    for t in range(30, 200, 10):
        asyncio.run(m.check(now=float(t)))
    assert m.state.teensy_ip == "192.168.86.211"
    assert 4 <= len(discovers) <= 6          # about every REDISCOVER_AFTER_S, not every poll


def test_no_looking_without_a_known_mac(monkeypatch: pytest.MonkeyPatch) -> None:
    m, discovers = _silent_monitor(monkeypatch, [])
    m.state.teensy_mac = ""
    asyncio.run(m.check(now=100.0))
    assert discovers == []


def _fake_teensy(sock: socket.socket) -> None:
    data, addr = sock.recvfrom(1024)
    if data[:8] == ARTNET_HEADER and struct.unpack_from("<H", data, 8)[0] == OPCODE_POLL:
        reply = bytearray(239)
        reply[:8] = ARTNET_HEADER
        struct.pack_into("<H", reply, 8, OPCODE_POLL_REPLY)
        reply[10:14] = bytes([127, 0, 0, 1])
        reply[26:34] = b"FakeNode"
        sock.sendto(bytes(reply), addr)


def test_poll_node_gets_a_reply() -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind(("127.0.0.1", 6454))
    except OSError:
        sock.close()
        import pytest
        pytest.skip("Art-Net port in use (a server is running)")
    try:
        t = threading.Thread(target=_fake_teensy, args=(sock,), daemon=True)
        t.start()
        device = poll_node("127.0.0.1", timeout=2.0)
        t.join(1.0)
        assert device is not None and device.short_name == "FakeNode"
    finally:
        sock.close()


def test_poll_node_times_out_with_nothing_there() -> None:
    # An address on a reserved documentation network, where nothing will answer.
    assert poll_node("192.0.2.1", timeout=0.3) is None


def test_choosing_another_address_forgets_the_mac() -> None:
    from ledcontrolserver.routes import api
    api.state.teensy_ip, api.state.teensy_mac = "192.168.86.211", MAC
    try:
        asyncio.run(api.put_config(api.ConfigRequest(teensy_ip="192.168.86.211")))
        assert api.state.teensy_mac == MAC              # same address: kept
        asyncio.run(api.put_config(api.ConfigRequest(teensy_ip="192.168.86.40")))
        assert api.state.teensy_mac == ""               # another controller chosen
    finally:
        api.state.teensy_ip, api.state.teensy_mac = "", ""
