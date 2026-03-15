# Firmware — Teensy 4.1 Art-Net LED Controller

C++ firmware for the Teensy 4.1 microcontroller that receives Art-Net DMX packets over Ethernet and drives WS2812 LED strips via OctoWS2811.

## Hardware

| Item | Detail |
|------|--------|
| Controller | Teensy 4.1 with QNEthernet |
| LED driver | OctoWS2811 |
| LED strips | 4 strips on pins 2, 14, 7, 8 |
| Max LEDs/strip | 1000 |
| LED type | WS2812 (GRB, 800 kHz) |
| Protocol | Art-Net over UDP, port 6454 |
| LEDs/universe | 170 (512 DMX channels / 3 RGB) |
| Universes/strip | 6 (ceil(1000/170)) |
| Total universes | 24 |
| Status LEDs | Power (pin 24), Activity (pin 25) |
| Networking | DHCP via QNEthernet (no static IP configuration needed) |
| ArtSync | Supported — waits for ArtSync before calling show() when a sender uses it |

## Building

Requires [PlatformIO](https://platformio.org/).

```bash
cd firmware
pio run              # Build
pio run -t upload    # Build and flash
```

## Source Files

- `src/main.cpp` — Entry point, setup and main loop
- `src/Config.h` — Compile-time constants (strip count, universe mapping, timing)
- `src/ArtNetReceiver.cpp/.h` — Art-Net protocol parser and packet handler
- `src/LEDController.cpp/.h` — OctoWS2811 LED driver interface
- `src/NetworkManager.cpp/.h` — QNEthernet network setup and management

## Serial Monitor

The firmware prints diagnostic stats once per second over serial at **115200 baud**:
- Packets/sec, dropped count, queue size
- ArtSync count and whether sync mode is active

Use the PlatformIO serial monitor or any terminal at 115200 baud to view these.

## Test Scripts

Python utilities for testing Art-Net communication in `scripts/`:

- `artnet_test.py` — Send test patterns to the Teensy
- `artnet_burst_test.py` — Burst/stress test for Art-Net throughput

Run from the `locate/` environment (they need no special dependencies beyond the standard library):

```powershell
cd firmware/scripts
python artnet_test.py <teensy-ip>
python artnet_burst_test.py <teensy-ip>
```
