# Arboreal Animation

End-to-end toolkit for an addressable LED installation - focusing primarily on my tree! — map thousands of physical LED positions in 3D space, drive them with real-time animations, and leave the whole thing running unattended on a home server.

## What's in this project?

| Component | Directory | Description |
|---|---|---|
| **Locate** | `locate/` | Python pipeline that processes video of coded LED flash patterns (filmed from multiple angles) to triangulate every LED's 3D coordinates using parallel binary-encoding. |
| **Patterns** | `patterns/` | The animations, shared by the server and the simulator, plus the tree geometry they are built on. |
| **Simulator** | `simulator/` | 3D point-cloud visualiser that previews animation patterns on the computed LED positions, and an offline renderer that writes contact sheets and videos. |
| **Server** | `server/` | Web UI (React/TypeScript) backed by a Python FastAPI server that sends Art-Net DMX packets to drive LEDs in real time. Includes find, locate-pattern and animate modes, a playlist, a live 3D view, and an on/off schedule that also switches the tree's power. Runs on a desktop or in Docker. |
| **Firmware** | `firmware/` | Teensy 4.1 C++ firmware (PlatformIO) that receives Art-Net over Ethernet and drives up to 4 × 1000 WS2812 LED strips via OctoWS2811. |
| **Hardware** | `hardware/` | PCB schematics and design files for the physical controller board (Teensy 4.1 + Ethernet + OctoWS2811 + power distribution). |
| **Camera rig** | `camrig/` | GoPro control (Open GoPro over Bluetooth / home WiFi) for validating the LED map — see [devdocs/mapping-validation](devdocs/mapping-validation/plan.md). |
| **Projects** | `projects/` | Per-installation data shared across locate, simulator, and server — strip configuration, captured video, computed LED positions and saved settings. |

## Workflow Overview

```
  Film LEDs           Process video         Visualise            Deploy
  from multiple  ──►  to find 3D       ──►  animations on   ──►  patterns to
  camera angles       LED positions         the point-cloud      real hardware
  
  (camera + LEDs      (locate/)             (simulator/)         (server/
   running pattern)                                               + firmware/)
```

1. **Set up hardware** — build the controller board (`hardware/`) and flash the Teensy (`firmware/`).
2. **Run the server** — on a computer that stays on whenever locate or animate operations are running.
3. **Configure strips** — use the server's Find mode (`server/`) to discover how many LEDs are on each strip. This saves `strip_led_counts.json` into the project directory.
4. **Run a locate pattern** — use the server to drive the LEDs with a binary-encoded flash pattern.
5. **Film from multiple angles** — record video from 3–4 positions around the installation.
6. **Process the video** — run the locate pipeline (`locate/`) to triangulate LED positions into a 3D point cloud saved as `led_positions.csv`.
7. **Check the map** — play the `wipe` animation: a plane of light sweeps through the tree, and any LED in the wrong place lights at the wrong moment.
8. **Preview animations** — load the point cloud into the simulator (`simulator/`), or render a pattern to an image or video.
9. **Deploy** — send animations to the real LEDs via the server, and optionally move the server to a machine that is always on (see [Running unattended](#running-unattended)).

## Animations

A tree is an awkward display. The LEDs follow the branches, so there are gaps wherever there is no branch, and they are crowded at the trunk and sparse further out. A pattern cannot assume an LED exists where it wants one.

The patterns therefore work from `patterns/tree_geometry.py`, which gives every LED three kinds of coordinate:

- **Space** — position, height, distance from the trunk and angle around it.
- **Tree** — distance from the ground along the cable, and the route from any LED down to the ground. This is what lets a drip run down a branch or lightning fork to earth.
- **Neighbours** — which LEDs are close by, and how crowded each one's surroundings are, so effects can be spread evenly through space rather than piling up on the trunk.

| Animation | What it does |
|---|---|
| `blaze`, `flames`, `flame_jets` | Fire: a rising field of flame, a video of real flames, and jets that shoot up and die away |
| `fireworks`, `ring_burst`, `catherine_wheel` | A rocket and shell burst, a ring that accelerates up the tree and explodes, a spinning wheel |
| `drips`, `snow`, `lightning`, `aurora` | Weather: drips running down the branches, drifting snowflakes, forked lightning, slow curtains of colour |
| `twinkle`, `fireflies`, `baubles`, `spiral`, `rainbow`, `grow` | Sparkle, wandering lights, fixed coloured baubles, a spiral band, colour by distance along the branches, light growing up from the ground |
| `message` | Scrolling text around the tree, such as "HAPPY XMAS" |
| `wipe`, `simple_flash` | Utilities for checking the map and the wiring |

`flames` needs a fire video, which is not in the repository. It uses
[Pexels video 10207464](https://www.pexels.com/video/10207464/) (free to use
under the [Pexels licence](https://www.pexels.com/license/)). Download the HD
1080x1920 version and save it as `patterns/10207464-hd_1080_1920_25fps.mp4`,
or point the animation's `video_path` at any other video. Without it the
animation stays dark.

Each has its own settings in the web UI. **Playlist** mode plays a chosen set in turn, fading through black between them, in order or shuffled.

To see a pattern without the tree:

```bash
cd server
uv run python ../simulator/render.py <project> <animation> --video
```

## Project Structure

Each LED installation (a tree, garden, etc.) is a **project** — a directory under `projects/` that holds all shared data:

```
projects/garden6/
  config.json              # Camera positions and video paths (locate input)
  strip_led_counts.json    # LEDs per strip [460, 281, 550, 210] (from server)
  locate_intensities.json  # LED brightness calibration (from server)
  animate_settings.json    # Animation choice, per-animation settings, playlist (from server)
  schedule.json            # On/off times, location, power-switch URLs (from server)
  run_state.json           # Controller address and what was running (from server)
  videos/                  # Captured footage
  intermediate/            # Processing work files
  output/
    led_positions.csv      # Final 3D LED coordinates (locate output)
```

The server, locate pipeline, and simulator all read/write from the same project directory — no need to manually copy files between components. Only `projects/example` is kept in git.

The map can be sparse: LEDs that were never seen have no row, and each row carries its LED number. When LEDs are cut out of a string during a repair, the map can be renumbered from a few new videos rather than rebuilt from scratch.

## Running unattended

The server can run in Docker on a machine that is always on, so the tree does not depend on a desktop PC:

```bash
cd server && ./rebuildAndRun.sh
```

In this mode it:

- remembers the controller address and resumes the animation after a restart or power cut;
- turns the tree on and off to a **schedule**, with each time given as a clock time or as dawn, sunrise, sunset or dusk plus an offset;
- switches the tree's **power** on and off with the schedule, by fetching a URL (here, a circuit on the home automation server), so the strings draw nothing when dark;
- reports what it is doing at `/api/health` for monitoring.

[devdocs/deploy-benbecula-plan.md](devdocs/deploy-benbecula-plan.md) describes how mine is set up: the layout on the server, remote access through a Cloudflare tunnel, and everyday tasks such as updating the code or copying over a new map.

## Quick Start

Each component has its own README with detailed setup instructions:

- [Locate pipeline](locate/README.md)
- [Simulator](simulator/README.md)
- [Server](server/README.md)
- [Firmware](firmware/README.md)
- [Hardware](hardware/README.md)
- [Camera rig](camrig/README.md)

## Requirements

- **Python 3.12** with [uv](https://github.com/astral-sh/uv) — for locate, simulator, and server
- **Node.js 20.19+** — for building the server frontend (not needed for the Docker build, which brings its own)
- **Docker** — only for running the server unattended
- **PlatformIO** — for building and flashing the Teensy firmware
- **Teensy 4.1** with Ethernet — for the physical LED controller

## Developer Docs

See [devdocs/](devdocs/) for planning, architecture decisions, and internal documentation.

## License

MIT — see [LICENSE.md](LICENSE.md).
