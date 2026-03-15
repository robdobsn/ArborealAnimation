# Hardware — LED Controller PCB

PCB design and schematics for the physical LED controller board.

## Overview

The controller board houses a Teensy 4.1 with Ethernet and provides:

- **Power input** — 5–24V DC input via AP63205WU-7 buck converter, regulates to 5V for LEDs and Teensy
- **4× LED strip outputs** — 3-pin headers (5V, Data, GND) for WS2812 strips
- **Ethernet** — RJ45 jack for Art-Net communication
- **Level shifting** — 74HC245 octal bus transceiver for 3.3V → 5V signal level shifting on the 4 strip data lines
- **Status LEDs** — power indicator (pin 24) and activity indicator (pin 25)

## Pin Mapping

| Pin | Function |
|-----|----------|
| 2   | LED Strip 0 data |
| 14  | LED Strip 1 data |
| 7   | LED Strip 2 data |
| 8   | LED Strip 3 data |
| 24  | Power status LED |
| 25  | Activity status LED |

## Files

Design files are in the `LED Driver Teensy 4.1 + Ethernet V1.1/` sub-folder (exported from EasyEDA):

| File | Description |
|------|-------------|
| `SCH_Scader-LEDs-Teensy-4.1_2026-03-15.json` | EasyEDA schematic (JSON format) |
| `Gerber_Scader-LEDs-Teensy-4.1_Scader-LEDS-Teensy-4.1_2026-03-15.zip` | Gerber files for PCB fabrication |

The schematic JSON can be opened in [EasyEDA](https://easyeda.com/) (or the desktop edition LCEDA). The Gerber zip can be uploaded directly to a PCB manufacturer (e.g. JLCPCB, PCBWay).
