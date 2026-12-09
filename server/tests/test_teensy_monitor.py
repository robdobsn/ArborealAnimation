"""Tests for noticing when the Teensy stops answering."""

from __future__ import annotations

import socket
import struct
import threading

from ledcontrolserver.artnet import ARTNET_HEADER, OPCODE_POLL, OPCODE_POLL_REPLY, poll_node
from ledcontrolserver.state import AppState
from ledcontrolserver.teensy import SILENT_LIMIT_S, TeensyMonitor


def _monitor(sending: bool = True) -> TeensyMonitor:
    st = AppState()
    st.teensy_ip = "192.168.86.211"
    st.sending = sending
    return TeensyMonitor(st)


def test_no_error_while_answering() -> None:
    m = _monitor()
    for t in range(0, 300, 10):
        m.update(True, now=float(t))
        assert m.error(now=float(t)) == ""
    assert m.last_reply > 0


def test_error_after_a_minute_of_silence() -> None:
    m = _monitor()
    m.update(True, now=0.0)
    m.update(False, now=30.0)
    assert m.error(now=30.0) == ""                      # a lost reply or two is fine
    m.update(False, now=SILENT_LIMIT_S + 10)
    assert "192.168.86.211" in m.error(now=SILENT_LIMIT_S + 10)
    m.update(True, now=SILENT_LIMIT_S + 20)
    assert m.error(now=SILENT_LIMIT_S + 20) == ""       # back again


def test_grace_after_starting_to_send() -> None:
    # Never answered yet, e.g. just powered on and still booting.
    m = _monitor()
    m.update(False, now=1000.0)
    assert m.error(now=1000.0 + SILENT_LIMIT_S - 1) == ""
    assert m.error(now=1000.0 + SILENT_LIMIT_S + 1) != ""


def test_no_error_while_not_sending() -> None:
    # Tree turned off (power may be cut), so silence is expected.
    m = _monitor(sending=False)
    for t in range(0, 600, 10):
        m.update(False, now=float(t))
    assert m.error(now=600.0) == ""
    # Turning the tree back on starts a fresh grace period.
    m.state.sending = True
    m.update(False, now=600.0)
    assert m.error(now=630.0) == ""


def test_changing_teensy_forgets_the_old_one() -> None:
    m = _monitor()
    m.update(False, now=0.0)
    m.state.teensy_ip = "192.168.86.224"
    m.update(False, now=200.0)
    assert m.error(now=200.0 + SILENT_LIMIT_S - 1) == ""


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
