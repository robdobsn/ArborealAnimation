"""
Art-Net DMX packet sender.
Ported from scripts/artnet_test.py for use as an async-compatible module.
"""

import asyncio
import socket
import struct
from dataclasses import dataclass


class ArtNetSender:
    """Simple Art-Net DMX packet sender over UDP."""

    ARTNET_PORT = 6454
    ARTNET_HEADER = b"Art-Net\x00"
    OPCODE_DMX = 0x5000
    OPCODE_SYNC = 0x5200
    PROTOCOL_VERSION = 14
    LEDS_PER_UNIVERSE = 170  # 512 DMX channels / 3 (RGB) = 170 LEDs
    MAX_LEDS_PER_STRIP = 1000
    NUM_STRIPS = 4
    STRIP_PINS = [2, 14, 7, 8]
    UNIVERSES_PER_STRIP = (MAX_LEDS_PER_STRIP + LEDS_PER_UNIVERSE - 1) // LEDS_PER_UNIVERSE

    def __init__(self) -> None:
        self.target_ip: str | None = None
        self.sequences: dict[int, int] = {}
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # Blocking socket: UDP sendto returns instantly (just copies to OS
        # buffer) but won't silently drop packets with EWOULDBLOCK.

    def set_target(self, ip: str) -> None:
        """Update the target Teensy IP address."""
        self.target_ip = ip
        self.sequences.clear()

    def send_dmx(self, universe: int, dmx_data: bytes | bytearray | list[int]) -> None:
        """Send a single Art-Net DMX packet for one universe."""
        if self.target_ip is None:
            return

        data = bytearray(dmx_data[:512])
        if len(data) % 2:
            data.append(0)

        if universe not in self.sequences:
            self.sequences[universe] = 0

        packet = bytearray()
        packet.extend(self.ARTNET_HEADER)
        packet.extend(struct.pack("<H", self.OPCODE_DMX))
        packet.extend(struct.pack(">H", self.PROTOCOL_VERSION))
        packet.append(self.sequences[universe])
        packet.append(0)  # Physical
        packet.extend(struct.pack("<H", universe))
        packet.extend(struct.pack(">H", len(data)))
        packet.extend(data)

        try:
            self.sock.sendto(packet, (self.target_ip, self.ARTNET_PORT))
        except OSError:
            pass  # Ignore send errors (e.g. unreachable host)

        self.sequences[universe] = (self.sequences[universe] + 1) % 256

    def send_sync(self) -> None:
        """Send an ArtSync packet to trigger simultaneous output on the receiver."""
        if self.target_ip is None:
            return
        packet = bytearray()
        packet.extend(self.ARTNET_HEADER)                           # 8 bytes
        packet.extend(struct.pack("<H", self.OPCODE_SYNC))          # OpCode
        packet.extend(struct.pack(">H", self.PROTOCOL_VERSION))     # ProtVer
        packet.extend(b"\x00\x00")                                  # Aux1, Aux2
        try:
            self.sock.sendto(packet, (self.target_ip, self.ARTNET_PORT))
        except OSError:
            pass

    def send_strip(self, strip_num: int, leds: list[tuple[int, int, int]]) -> None:
        """
        Send LED data for a single strip across the required universes.

        Args:
            strip_num: Strip index 0-3.
            leds: List of (R, G, B) tuples, one per LED (up to MAX_LEDS_PER_STRIP).
        """
        for universe, dmx_data in self.build_strip_universes(strip_num, leds).items():
            self.send_dmx(universe, dmx_data)

    def build_strip_universes(
        self, strip_num: int, leds: list[tuple[int, int, int]]
    ) -> dict[int, bytes]:
        """Build DMX data for a strip, returning {universe: dmx_bytes} without sending."""
        num_leds = min(len(leds), self.MAX_LEDS_PER_STRIP)
        if num_leds == 0:
            return {}
        universes_needed = (num_leds + self.LEDS_PER_UNIVERSE - 1) // self.LEDS_PER_UNIVERSE
        result: dict[int, bytes] = {}

        for univ_idx in range(universes_needed):
            universe = strip_num * self.UNIVERSES_PER_STRIP + univ_idx
            start_led = univ_idx * self.LEDS_PER_UNIVERSE
            end_led = min(start_led + self.LEDS_PER_UNIVERSE, num_leds)

            dmx_data = bytearray()
            for i in range(start_led, end_led):
                r, g, b = leds[i]
                dmx_data.extend((r, g, b))

            if dmx_data:
                result[universe] = bytes(dmx_data)
        return result

    def send_all_black(self) -> None:
        """Turn off all LEDs on all strips."""
        black_leds = [(0, 0, 0)] * self.MAX_LEDS_PER_STRIP
        for strip in range(self.NUM_STRIPS):
            self.send_strip(strip, black_leds)

    def close(self) -> None:
        """Close the UDP socket."""
        self.sock.close()


@dataclass
class ArtNetDevice:
    """Represents a discovered Art-Net node."""
    ip: str
    short_name: str
    long_name: str
    num_ports: int
    mac: str


ARTNET_HEADER = b"Art-Net\x00"
OPCODE_POLL = 0x2000
OPCODE_POLL_REPLY = 0x2100
PROTOCOL_VERSION = 14


def build_artpoll_packet() -> bytes:
    """Build a standard ArtPoll packet (14 bytes)."""
    packet = bytearray()
    packet.extend(ARTNET_HEADER)                        # 8 bytes
    packet.extend(struct.pack("<H", OPCODE_POLL))       # OpCode (little-endian)
    packet.extend(struct.pack(">H", PROTOCOL_VERSION))  # Protocol version (big-endian)
    packet.append(0x00)  # TalkToMe flags
    packet.append(0x00)  # Priority
    return bytes(packet)


def parse_artpoll_reply(data: bytes, addr: tuple[str, int]) -> ArtNetDevice | None:
    """Parse an ArtPollReply packet. Returns None if invalid."""
    if len(data) < 207:
        return None
    if data[:8] != ARTNET_HEADER:
        return None
    opcode = struct.unpack_from("<H", data, 8)[0]
    if opcode != OPCODE_POLL_REPLY:
        return None

    # IP from packet fields (bytes 10-13)
    ip = f"{data[10]}.{data[11]}.{data[12]}.{data[13]}"

    # Short name (bytes 26-43, null-terminated)
    short_name = data[26:44].split(b"\x00", 1)[0].decode("ascii", errors="replace").strip()
    # Long name (bytes 44-107, null-terminated)
    long_name = data[44:108].split(b"\x00", 1)[0].decode("ascii", errors="replace").strip()

    # NumPorts (bytes 172-173, big-endian)
    num_ports = struct.unpack_from(">H", data, 172)[0]

    # MAC (bytes 201-206)
    mac_bytes = data[201:207]
    mac_str = ":".join(f"{b:02X}" for b in mac_bytes)

    return ArtNetDevice(
        ip=ip,
        short_name=short_name,
        long_name=long_name,
        num_ports=num_ports,
        mac=mac_str,
    )


def poll_node(ip: str, timeout: float = 2.0) -> ArtNetDevice | None:
    """
    Send an ArtPoll straight to one node and wait for its ArtPollReply.
    Blocking; returns None if the node does not answer in time.
    """
    import time
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind(("", 0))
        sock.sendto(build_artpoll_packet(), (ip, 6454))
        deadline = time.monotonic() + timeout
        while (remaining := deadline - time.monotonic()) > 0:
            sock.settimeout(remaining)
            try:
                data, addr = sock.recvfrom(1024)
            except (socket.timeout, TimeoutError):
                break
            if addr[0] == ip and (device := parse_artpoll_reply(data, addr)):
                return device
    except OSError:
        pass   # e.g. no route to the node
    finally:
        sock.close()
    return None


async def discover_artnet_devices(timeout: float = 2.0) -> list[ArtNetDevice]:
    """
    Broadcast an ArtPoll and collect ArtPollReply responses.
    Returns a list of discovered Art-Net devices.
    """
    devices: list[ArtNetDevice] = []
    seen_ips: set[str] = set()

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.settimeout(0.5)  # Short timeout per recv attempt
    sock.bind(("", 0))  # Bind to any available port

    poll_packet = build_artpoll_packet()

    def _discover() -> list[ArtNetDevice]:
        """Blocking discovery loop run in a thread."""
        import time
        sock.sendto(poll_packet, ("255.255.255.255", 6454))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            sock.settimeout(min(0.5, remaining))
            try:
                data, addr = sock.recvfrom(1024)
            except (socket.timeout, TimeoutError, OSError):
                continue
            device = parse_artpoll_reply(data, addr)
            if device and device.ip not in seen_ips:
                seen_ips.add(device.ip)
                devices.append(device)
        return devices

    loop = asyncio.get_running_loop()
    try:
        await loop.run_in_executor(None, _discover)
    finally:
        sock.close()

    return devices
