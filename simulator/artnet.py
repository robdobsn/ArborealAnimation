"""
Minimal Art-Net DMX sender for the LED simulator.

Provides :class:`ArtNetSender` — a synchronous UDP sender compatible with
the Teensy 4.1-based LED controller firmware.  Based on the ArtNetSender
from the ArborealAnimation LED control server.
"""

from __future__ import annotations

import socket
import struct

import numpy as np


class ArtNetSender:
    """Synchronous Art-Net DMX sender over UDP."""

    ARTNET_PORT = 6454
    ARTNET_HEADER = b"Art-Net\x00"
    OPCODE_DMX = 0x5000
    OPCODE_SYNC = 0x5200
    PROTOCOL_VERSION = 14

    LEDS_PER_UNIVERSE = 170      # 512 DMX channels / 3 (RGB)
    MAX_LEDS_PER_STRIP = 1000
    NUM_STRIPS = 4
    UNIVERSES_PER_STRIP = (MAX_LEDS_PER_STRIP + LEDS_PER_UNIVERSE - 1) // LEDS_PER_UNIVERSE

    def __init__(self, ip: str) -> None:
        self.target_ip = ip
        self._sequences: dict[int, int] = {}
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    # ------------------------------------------------------------------
    # Low-level packet helpers
    # ------------------------------------------------------------------

    def send_dmx(self, universe: int, dmx_data: bytes | bytearray) -> None:
        """Send a single ArtDMX packet for one universe."""
        data = bytearray(dmx_data[:512])
        if len(data) % 2:
            data.append(0)

        seq = self._sequences.get(universe, 0)

        packet = bytearray()
        packet.extend(self.ARTNET_HEADER)
        packet.extend(struct.pack("<H", self.OPCODE_DMX))
        packet.extend(struct.pack(">H", self.PROTOCOL_VERSION))
        packet.append(seq)
        packet.append(0)  # Physical
        packet.extend(struct.pack("<H", universe))
        packet.extend(struct.pack(">H", len(data)))
        packet.extend(data)

        self._sock.sendto(bytes(packet), (self.target_ip, self.ARTNET_PORT))
        self._sequences[universe] = (seq + 1) % 256

    def send_sync(self) -> None:
        """Send an ArtSync packet so all strips update simultaneously."""
        packet = bytearray()
        packet.extend(self.ARTNET_HEADER)
        packet.extend(struct.pack("<H", self.OPCODE_SYNC))
        packet.extend(struct.pack(">H", self.PROTOCOL_VERSION))
        packet.extend(b"\x00\x00")  # Aux1, Aux2
        self._sock.sendto(bytes(packet), (self.target_ip, self.ARTNET_PORT))

    # ------------------------------------------------------------------
    # High-level frame sender
    # ------------------------------------------------------------------

    def send_frame(self, strip_counts: list[int], rgb: np.ndarray) -> None:
        """Send a full animation frame to the Teensy over Art-Net.

        Parameters
        ----------
        strip_counts:
            Number of LEDs on each strip (list of 4 ints), e.g. [250, 250, 250, 211].
        rgb:
            Float array of shape ``(total_leds, 3)`` with values in ``[0, 1]``.
            A 1-D grayscale array ``(total_leds,)`` is also accepted.
        """
        if rgb.ndim == 1:
            rgb = np.stack([rgb, rgb, rgb], axis=1)

        rgb8 = (np.clip(rgb, 0.0, 1.0) * 255).astype(np.uint8)

        leds_per_univ = self.LEDS_PER_UNIVERSE
        led_offset = 0
        for strip_idx, count in enumerate(strip_counts):
            strip_rgb = rgb8[led_offset : led_offset + count]
            universes_needed = (count + leds_per_univ - 1) // leds_per_univ
            base_universe = strip_idx * self.UNIVERSES_PER_STRIP
            for u in range(universes_needed):
                universe = base_universe + u
                start = u * leds_per_univ
                end = min(start + leds_per_univ, count)
                dmx = strip_rgb[start:end].flatten().tobytes()
                self.send_dmx(universe, dmx)
            led_offset += count

        self.send_sync()

    def send_all_black(self, strip_counts: list[int]) -> None:
        """Turn off all LEDs (send zero DMX to all universes in use)."""
        black = np.zeros((sum(strip_counts), 3), dtype=np.uint8)
        # Temporarily swap rgb so we can re-use send_frame logic
        self.send_frame(strip_counts, black.astype(float))

    def close(self) -> None:
        """Close the UDP socket."""
        self._sock.close()
