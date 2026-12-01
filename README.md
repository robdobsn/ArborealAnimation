# Arboreal Animation

End-to-end toolkit for an addressable LED installation - focusing primarily on my tree! — map thousands of physical LED positions in 3D space and drive them with real-time animations and simulation.

## What's in this project?

| Component | Directory | Description |
|---|---|---|
| **Locate** | `locate/` | Python pipeline that processes video of coded LED flash patterns (filmed from multiple angles) to triangulate every LED's 3D coordinates using parallel binary-encoding. |
| **Simulator** | `simulator/` | 3D point-cloud visualiser that previews animation patterns on the computed LED positions. |
| **Server** | `server/` | Web UI (React/TypeScript) backed by a Python FastAPI server that sends Art-Net DMX packets to drive LEDs in real time. Includes find, locate-pattern, and animate modes. |
| **Firmware** | `firmware/` | Teensy 4.1 C++ firmware (PlatformIO) that receives Art-Net over Ethernet and drives up to 4 × 1000 WS2812 LED strips via OctoWS2811. |
| **Hardware** | `hardware/` | PCB schematics and design files for the physical controller board (Teensy 4.1 + Ethernet + OctoWS2811 + power distribution). |
| **Camera rig** | `camrig/` | GoPro control (Open GoPro over Bluetooth / home WiFi) for validating the LED map — see [devdocs/mapping-validation](devdocs/mapping-validation/plan.md). |
| **Projects** | `projects/` | Per-installation data shared across locate, simulator, and server — strip configuration, captured video, and computed LED positions. |

## Workflow Overview

```
  Film LEDs           Process video         Visualise            Deploy
  from multiple  ──►  to find 3D       ──►  animations on   ──►  patterns to
  camera angles       LED positions         the point-cloud      real hardware
  
  (camera + LEDs      (locate/)             (simulator/)         (server/
   running pattern)                                               + firmware/)
```

1. **Set up hardware** — build the controller board (`hardware/`) and flash the Teensy (`firmware/`).
2. **Deploy the server** - run the server on a computer that will remain running whenever locate/animate operations are running.
3. **Configure strips** — use the server's Find mode (`server/`) to discover how many LEDs are on each strip. This saves `strip_led_counts.json` into the project directory.
4. **Run a locate pattern** — use the server to drive the LEDs with a binary-encoded flash pattern.
5. **Film from multiple angles** — record video from 3–4 positions around the installation.
6. **Process the video** — run the locate pipeline (`locate/`) to triangulate LED positions into a 3D point cloud saved as `led_positions.csv`.
7. **Preview animations** — load the point cloud into the simulator (`simulator/`).
8. **Deploy** — send animations to the real LEDs via the server.

## Project Structure

Each LED installation (a tree, garden, etc.) is a **project** — a directory under `projects/` that holds all shared data:

```
projects/garden6/
  config.json              # Camera positions and video paths (locate input)
  strip_led_counts.json    # LEDs per strip [460, 290, 550, 270] (from server)
  locate_intensities.json  # LED brightness calibration (from server)
  videos/                  # Captured footage
  intermediate/            # Processing work files
  output/
    led_positions.csv      # Final 3D LED coordinates (locate output)
```

The server, locate pipeline, and simulator all read/write from the same project directory — no need to manually copy files between components.

## Quick Start

Each component has its own README with detailed setup instructions:

- [Locate pipeline](locate/README.md)
- [Simulator](simulator/README.md)
- [Server](server/README.md)
- [Firmware](firmware/README.md)
- [Hardware](hardware/README.md)

## Requirements

- **Python 3.10+** with [uv](https://github.com/astral-sh/uv) — for locate, simulator, and server
- **Node.js 18+** — for the server frontend
- **PlatformIO** — for building and flashing the Teensy firmware
- **Teensy 4.1** with Ethernet — for the physical LED controller

## Developer Docs

See [devdocs/](devdocs/) for migration planning, architecture decisions, and internal documentation.

## License

TBD
