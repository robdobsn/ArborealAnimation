#!/usr/bin/env python3
"""
Art-Net burst test — sends 24 universes in a tight burst, repeats at a
configurable frame rate.  Uses pre-calculated frames so the hot loop is
pure socket sends with minimal Python overhead.

The pattern is a bright "comet" (a short gradient block) that sweeps
across all 4 strips simultaneously, at 10% max intensity.
"""

import argparse
import math
import socket
import struct
import time
import sys


# ── Art-Net constants ──────────────────────────────────────────────────
ARTNET_PORT = 6454
ARTNET_HEADER = b"Art-Net\x00"
OPCODE_DMX = 0x5000
OPCODE_SYNC = 0x5200
PROTOCOL_VER = 14

NUM_STRIPS = 4
LEDS_PER_STRIP = 1000
LEDS_PER_UNIVERSE = 170
UNIVERSES_PER_STRIP = math.ceil(LEDS_PER_STRIP / LEDS_PER_UNIVERSE)  # 6
TOTAL_UNIVERSES = NUM_STRIPS * UNIVERSES_PER_STRIP                    # 24

MAX_INTENSITY = 25  # ~10% of 255


# ── Packet builder (called once per universe, per frame) ──────────────
def build_dmx_packet(universe: int, sequence: int, dmx_data: bytes) -> bytes:
    """Return a complete Art-Net DMX packet ready for sendto()."""
    length = len(dmx_data)
    # Pad to even if needed
    if length % 2:
        dmx_data = dmx_data + b"\x00"
        length += 1
    hdr = bytearray(18)
    hdr[0:8] = ARTNET_HEADER
    struct.pack_into("<H", hdr, 8, OPCODE_DMX)
    struct.pack_into(">H", hdr, 10, PROTOCOL_VER)
    hdr[12] = sequence & 0xFF
    hdr[13] = 0  # physical
    struct.pack_into("<H", hdr, 14, universe)
    struct.pack_into(">H", hdr, 16, length)
    return bytes(hdr) + dmx_data


def build_sync_packet() -> bytes:
    """Return a 14-byte ArtSync packet."""
    pkt = bytearray(14)
    pkt[0:8] = ARTNET_HEADER
    struct.pack_into("<H", pkt, 8, OPCODE_SYNC)
    struct.pack_into(">H", pkt, 10, PROTOCOL_VER)
    # Aux1, Aux2 = 0 (bytes 12-13 already zero)
    return bytes(pkt)


# ── Pattern generator ─────────────────────────────────────────────────
def generate_comet_strip(num_leds: int, comet_pos: int,
                         comet_len: int = 20) -> bytes:
    """
    Return raw RGB bytes for one strip.  A bright head fading to black
    sweeps rightward; everything else is dark.
    """
    buf = bytearray(num_leds * 3)
    for i in range(comet_len):
        led = comet_pos - i
        if 0 <= led < num_leds:
            # Intensity falls off linearly from head to tail
            frac = 1.0 - i / comet_len
            val = int(MAX_INTENSITY * frac)
            off = led * 3
            buf[off] = val      # R
            buf[off + 1] = val  # G
            buf[off + 2] = val  # B
    return bytes(buf)


def precalculate_frames(num_frames: int,
                        comet_len: int = 20,
                        comet_step: int = 4) -> tuple[list[list[bytes]], bytes]:
    """
    Return a list of *frames*.  Each frame is a list of 24 ready-to-send
    UDP packets (bytes objects).  Sequence numbers are embedded
    incrementally so the receiver sees monotonically increasing values.
    """
    seq = 0  # shared sequence counter across all universes
    frames: list[list[bytes]] = []

    for f in range(num_frames):
        comet_pos = (f * comet_step) % (LEDS_PER_STRIP + comet_len)
        packets: list[bytes] = []

        for strip in range(NUM_STRIPS):
            # Offset each strip so the comets are staggered
            strip_pos = (comet_pos + strip * (LEDS_PER_STRIP // NUM_STRIPS)) % (
                LEDS_PER_STRIP + comet_len
            )
            rgb = generate_comet_strip(LEDS_PER_STRIP, strip_pos, comet_len)

            for u in range(UNIVERSES_PER_STRIP):
                universe = strip * UNIVERSES_PER_STRIP + u
                start = u * LEDS_PER_UNIVERSE * 3
                end = start + LEDS_PER_UNIVERSE * 3
                dmx_data = rgb[start:end]
                packets.append(build_dmx_packet(universe, seq, dmx_data))
                seq = (seq + 1) % 256

        frames.append(packets)

    # Build a single ArtSync packet (reused after every frame)
    sync_pkt = build_sync_packet()

    return frames, sync_pkt


# ── Main loop ─────────────────────────────────────────────────────────
def main() -> None:
    parser = argparse.ArgumentParser(
        description="Art-Net burst test — sends 24-universe frames with "
        "configurable inter-packet and inter-frame timing.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("ip", help="Teensy IP address")
    parser.add_argument(
        "--inter-packet-us",
        type=int,
        default=100,
        help="Microseconds between packets within a burst",
    )
    parser.add_argument(
        "--frame-interval-ms",
        type=int,
        default=40,
        help="Milliseconds between the start of consecutive frames (25 fps default)",
    )
    parser.add_argument(
        "--num-frames",
        type=int,
        default=500,
        help="Number of pre-calculated animation frames (loops back to start)",
    )
    parser.add_argument(
        "--comet-len",
        type=int,
        default=20,
        help="Length of the comet tail in LEDs",
    )
    parser.add_argument(
        "--comet-step",
        type=int,
        default=4,
        help="LEDs the comet advances per frame",
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=0,
        help="Run for this many seconds then exit (0 = indefinite)",
    )
    args = parser.parse_args()

    target = (args.ip, ARTNET_PORT)
    inter_packet_s = args.inter_packet_us / 1_000_000
    frame_interval_s = args.frame_interval_ms / 1_000

    print(f"Pre-calculating {args.num_frames} frames …", end=" ", flush=True)
    frames, sync_pkt = precalculate_frames(
        args.num_frames, args.comet_len, args.comet_step
    )
    print("done.")
    print(
        f"Sending to {args.ip}:{ARTNET_PORT}  "
        f"({TOTAL_UNIVERSES} universes/frame + ArtSync, "
        f"{args.inter_packet_us} µs inter-packet, "
        f"{args.frame_interval_ms} ms frame interval)"
    )
    print("Press Ctrl+C to stop.\n")

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    frame_idx = 0
    frames_sent = 0
    start_time = time.monotonic()
    last_report = start_time

    try:
        while True:
            frame_start = time.monotonic()

            # ── Send one burst of 24 packets + ArtSync ──
            for pkt in frames[frame_idx]:
                sock.sendto(pkt, target)
                if inter_packet_s > 0:
                    # Busy-wait for sub-millisecond precision
                    deadline = time.perf_counter() + inter_packet_s
                    while time.perf_counter() < deadline:
                        pass
            # Send ArtSync to trigger simultaneous output
            sock.sendto(sync_pkt, target)

            frame_idx = (frame_idx + 1) % len(frames)
            frames_sent += 1

            # ── Per-second stats ──
            now = time.monotonic()
            if now - last_report >= 1.0:
                fps = frames_sent / (now - start_time)
                print(
                    f"  frames: {frames_sent}  "
                    f"fps: {fps:.1f}  "
                    f"pkts/s: {fps * TOTAL_UNIVERSES:.0f}"
                )
                last_report = now

            # ── Duration limit ──
            if args.duration > 0 and (now - start_time) >= args.duration:
                break

            # ── Wait until next frame slot ──
            elapsed = time.monotonic() - frame_start
            remaining = frame_interval_s - elapsed
            if remaining > 0.001:
                time.sleep(remaining - 0.0005)  # leave ~0.5 ms for jitter
                # Busy-wait the last bit for accuracy
                deadline = frame_start + frame_interval_s
                while time.monotonic() < deadline:
                    pass

    except KeyboardInterrupt:
        pass

    elapsed = time.monotonic() - start_time
    print(
        f"\nSent {frames_sent} frames in {elapsed:.1f}s "
        f"({frames_sent / max(elapsed, 0.001):.1f} fps, "
        f"{frames_sent * TOTAL_UNIVERSES} total packets)"
    )
    sock.close()


if __name__ == "__main__":
    main()
