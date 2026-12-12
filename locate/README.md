# Arboreal Animation - Locate — LED 3D Position Scanning

Map the physical 3D positions of every addressable LED on a tree (or other installation) by recording video from multiple angles while the LEDs flash in binary-encoded patterns, then processing the video to triangulate every LED's coordinates.

This guide walks through the **entire end-to-end process** — from connecting the hardware through to a final 3D point cloud.

**To try it first without hardware**, run the four phases on the bundled example (eight short clips of a real tree):

```bash
cd locate
uv sync
./run_parallel_postproc.sh            # macOS, Linux, Git Bash
```

In Windows PowerShell use `powershell -ExecutionPolicy Bypass -File run_parallel_postproc.ps1` for the last line.

The result is `projects/example/output/led_positions.csv`; the inspection tools in Step 11 work on it too (use `example` as the project name).

## Prerequisites

- **Hardware**: Teensy 4.1 controller board connected to your addressable LED strips, powered on and connected to your local network via Ethernet. See the [firmware README](../firmware/README.md) for flashing and wiring details.
- [uv](https://docs.astral.sh/uv/), which installs a suitable Python by itself.
- **Node.js** 20.19 or later, for building the server's web UI the first time.
- A **camera** (phone or action camera) on a tripod.
- A **tape measure** and a way to note down measurements for each recording angle.

## Setup

```powershell
# From the locate/ directory — install Python dependencies
cd locate
uv sync
```

---

## Full Process — Step by Step

### Step 1: Power On the Hardware

Connect your Teensy 4.1 controller board to the addressable LED strips and plug in the power supply. Connect the Teensy's Ethernet port to the same local network as the computer you will run the server on.

The firmware starts automatically and listens for Art-Net packets on UDP port 6454. The status LEDs on the board will indicate it is running (see the [firmware README](../firmware/README.md) for pin assignments and LED meanings).

### Step 2: Start the Server

The server provides the web UI used for detecting the controller, finding strip lengths, and running the locate pattern on the LEDs. From the **repository root**:

```powershell
cd server
uv run ledcontrolserver --project my_tree
```

The first start builds the web UI (with npm), then the server runs on **http://localhost:8000**. Use the name of the project folder you will create in Step 8; the server creates the folder if needed and saves the strip counts there.

> **Tip:** The server is also reachable from other devices on your LAN (phones, tablets) at `http://<your-computer-ip>:8000`.

### Step 3: Open the Web UI

Open a browser and navigate to:

```
http://localhost:8000
```

(Or replace `localhost` with your computer's IP address if accessing from another device.)

### Step 4: Detect the Controller

In the web UI, use the **Discover** button to find your Teensy controller on the network. The server sends a broadcast and the controller responds with its IP address. Once detected, the UI shows the controller's IP and you can proceed to the next step.

If auto-detect does not find the controller (e.g. because broadcasts are blocked), you can manually enter the Teensy's IP address in the UI.

### Step 5: Find Strip Lengths (Find Mode)

Switch to **Find** mode in the web UI. This mode lets you discover exactly how many LEDs are connected to each output strip on the controller:

1. Select a strip (output channel).
2. The UI lights up LEDs on that strip. Use the increment / decrement controls to step through the LEDs until the **last lit LED** on the physical strip is found.
3. The count is now the number of LEDs on that strip.
4. Repeat for every strip.

When finished, save the results. This writes a `strip_led_counts.json` file to the active project folder, e.g.:

```json
[460, 290, 550, 270]
```

The total number of LEDs across all strips is used by the locate pipeline.

### Step 6: Start the Locate Pattern (Locate Mode)

Switch to **Locate** mode in the web UI. Press **Start** to begin the binary-encoded flash pattern on the LEDs. The pattern runs in a continuous loop — it will keep going until you stop it.

Leave the pattern running for the duration of the video recording (Steps 7–8). You can adjust the LED intensity from the UI if needed — note the intensity used for each recording.

### Step 7: Record Videos

With the locate pattern playing, record video from multiple angles around the installation. For best results:

- Use a **tripod** to keep the camera steady.
- Record approximately **2 minutes** from each position (enough for several complete pattern cycles).
- Cover **all sides** of the installation — typically 4–8 positions spaced evenly (e.g. every 45°).
- For areas with densely packed LEDs, consider recording at both full and reduced intensity (e.g. 100% and 50%) to avoid LED bleed.

**For each recording, note down the following measurements:**

| Measurement | Description |
|---|---|
| **Camera angle** (degrees) | The horizontal angle of the camera relative to an arbitrary "front" (0°). Go clockwise: 0°, 45°, 90°, … 315°. |
| **Camera distance** (mm) | Horizontal distance from the camera to the centre of the installation. |
| **Camera height** (mm) | Height of the camera lens above the ground. |
| **LED span** (mm) | The horizontal width of the visible part of the installation from this angle. |
| **Lowest LED height** (mm) | Height of the lowest visible LED above the ground. |
| **Highest LED height** (mm) | Height of the highest visible LED above the ground. |
| **Intensity** (%) | LED intensity used for this recording (100 if unchanged). |

### Step 8: Create a Project Folder

Choose a short, descriptive name for your project — avoid spaces and punctuation (e.g. `my_tree`, `front_hedge`, `benchtest1`).

```powershell
# From the repository root
mkdir projects\my_tree\videos
```

Copy all recorded video files into the `videos` sub-folder:

```
projects/
  my_tree/
    videos/
      front_100.mp4
      front_50.mp4
      right_100.mp4
      back_100.mp4
      ...
```

### Step 9: Create the Project Configuration

Copy the example configuration and edit it to match your recordings. The example is at `projects/example/config.json`:

```powershell
copy projects\example\config.json projects\my_tree\config.json
```

Open `projects/my_tree/config.json` in a text editor and replace the video entries with your own. Each video entry maps to one recording from Step 7:

```json
{
    "project": {
        "description": "My tree installation"
    },
    "videos": [
        {
            "filename": "videos/front_100.mp4",
            "camera_height_mm": 1400,
            "camera_distance_mm": 4000,
            "camera_angle_deg": 0,
            "lowest_led_height_mm": 300,
            "highest_led_height_mm": 4000,
            "led_span_mm": 3000,
            "intensity_percent": 100
        },
        {
            "filename": "videos/front_50.mp4",
            "camera_height_mm": 1400,
            "camera_distance_mm": 4000,
            "camera_angle_deg": 0,
            "lowest_led_height_mm": 300,
            "highest_led_height_mm": 4000,
            "led_span_mm": 3000,
            "intensity_percent": 50
        },
        {
            "filename": "videos/right_100.mp4",
            "camera_height_mm": 1400,
            "camera_distance_mm": 4000,
            "camera_angle_deg": 90,
            "lowest_led_height_mm": 100,
            "highest_led_height_mm": 4000,
            "led_span_mm": 3200,
            "intensity_percent": 100
        }
    ]
}
```

**Field reference:**

| Field | Description |
|---|---|
| `filename` | Path to the video file, relative to the project folder. |
| `camera_height_mm` | Height of the camera above ground, in millimetres. |
| `camera_distance_mm` | Horizontal distance from camera to installation centre, in mm. |
| `camera_angle_deg` | Horizontal angle (0° = front, 90° = right, 180° = back, etc.). |
| `lowest_led_height_mm` | Height of the lowest visible LED above ground, in mm. |
| `highest_led_height_mm` | Height of the highest visible LED above ground, in mm. |
| `led_span_mm` | Horizontal width of the visible LED region from this angle, in mm. |
| `intensity_percent` | LED brightness used for this recording (100 = full). |

Add one object per video file. More angles give better 3D reconstruction — the example project uses 8 videos taken from all round the tree.

A project can also set `max_led_spacing_mm`, the longest LED-to-LED distance along the cable, which Phase 4 uses to spot misplaced LEDs.

### Step 10: Run the Four Processing Phases

All commands are run from the **`locate/`** directory. Replace `my_tree` with your project folder name.

```powershell
cd locate
```

#### Phase 1 — Brightness Timeline & Sync Detection

Analyses each video frame-by-frame, extracts per-pixel brightness timelines, and detects the sync pattern that marks the start of each binary cycle.

```powershell
uv run python -m methods.parallel.PostProcPh1 my_tree --no-display
```

> The `--no-display` flag suppresses the live preview window and speeds up processing. Remove it if you want to watch the analysis in real time.

#### Phase 2 — Anchor Extraction & Binary Decoding

Identifies anchor LEDs in each frame and decodes the binary pattern to assign an LED ID to every detected point.

```powershell
uv run python -m methods.parallel.PostProcPh2 my_tree
```

#### Phase 3 — Cross-Cycle Voting

Combines results from multiple pattern cycles within each video, voting on the most likely 2D position for each LED.

```powershell
uv run python -m methods.parallel.PostProcPh3 my_tree
```

#### Phase 4 — 3D Triangulation

Takes the voted 2D positions from all cameras and triangulates them into 3D coordinates.

```powershell
uv run python -m methods.parallel.PostProcPh4 my_tree
```

The final output is written to:

```
projects/my_tree/output/led_positions.csv
```

This CSV contains the 3D `(x, y, z)` coordinates for every successfully located LED.

### Step 11: Inspect and Analyse Results

Each processing phase has a corresponding **Inspect** script that visualises its output. These are invaluable for diagnosing problems and understanding what happened at each stage:

```powershell
# Phase 1 — view brightness timelines and sync detection for each video
uv run python -m methods.parallel.InspectPh1 my_tree

# Phase 2 — view anchor points and binary decoding results
uv run python -m methods.parallel.InspectPh2 my_tree

# Phase 3 — view voted 2D LED positions per camera
uv run python -m methods.parallel.InspectPh3 my_tree

# Phase 4 — view 2D scatter plots (XY, XZ, YZ) and confidence distribution
uv run python -m methods.parallel.InspectPh4 my_tree
```

Use these to check each stage before proceeding. For example:

- **InspectPh1**: Confirms sync detection is finding cycle boundaries correctly. If the sync markers look wrong, check that the camera was steady and the pattern was running.
- **InspectPh2**: Shows which LEDs were decoded. Low decode rates may indicate videos that are too short or the camera was too far away.
- **InspectPh3**: Shows 2D LED positions overlaid on the video frames. Check that the points line up with the real LED positions.
- **InspectPh4**: Shows 2D scatter plot projections (top-down, front, side) and confidence distribution.

For an **interactive 3D point cloud viewer** (rotate, zoom, pan), use `ViewPointCloud.py`:

```powershell
uv run python ViewPointCloud.py my_tree
```

> **Tip:** Taking screenshots at each inspection stage is useful for comparing different processing runs and for documenting your installation.

You can also visualise the 3D result in the interactive simulator:

```powershell
cd ..
uv run python simulator/app.py my_tree
```

---

## After a Repair: Renumbering the Map

Cutting failed LEDs out of a string renumbers every LED after the cut, so the map no longer matches. Rather than filming the whole tree again, record three or so videos at the new strip counts into a new project, run Phases 1-3 on it, and use `tools/RenumberMap.py`:

```powershell
uv run python tools/RenumberMap.py analyse my_tree_repair      # shows where along each string LEDs were removed
uv run python tools/RenumberMap.py build my_tree_repair --write ../projects/my_tree/output/led_positions.csv
```

The shifts it finds go into `renumber.json` in the new project; the tool's docstring describes the file. The old map is kept by the old project, so save a copy before writing over it.

## Troubleshooting

| Problem | Likely cause | Fix |
|---|---|---|
| Sync not detected in Phase 1 | Camera too far, LEDs too dim, or camera moved | Re-record closer or at higher intensity |
| Few LEDs decoded in Phase 2 | Videos too short (< 2 min) or heavy motion blur | Record longer, use a tripod, ensure LEDs are in focus |
| Gaps in 3D point cloud | Missing camera angles | Add recordings from additional angles |
| Points in wrong positions | Incorrect measurements in `config.json` | Double-check camera distance, height, and angle values |
| Phase 4 produces few 3D points | Not enough overlapping camera views | Ensure each LED is visible in at least 2 videos |

## Further Documentation

| Document | Description |
|----------|-------------|
| [Parallel Location Method](docs/parallel-location-method.md) | How the parallel binary-encoding pipeline works |
| [Parallel Locate Process](docs/parallel-locate-process.md) | Detailed end-to-end processing pipeline reference |
| [Configuration](docs/configuration.md) | `config.yaml` and `config.json` reference |
| [Project Structure](docs/project-structure.md) | Repository layout and project directory conventions |
| [Tools Reference](docs/tools-reference.md) | Mask polygon tools, inspection scripts, simulator |
| [Parallel LED Identification](docs/parallel-led-identification.md) | Algorithm design and mathematical analysis |
| [Art-Net Sender Protocol](docs/parallel-led-artnet-sender-protocol.md) | LED controller protocol specification |
| [Parallel Locate Process](docs/parallel-locate-process.md) | Detailed end-to-end process guide |
| [3D Point Cloud Generation](docs/parallel-location-3D-point-cloud-generation.md) | Phase 4 triangulation and cable-length interpolation design |
