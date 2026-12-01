# Configuration

The locate system uses two levels of configuration:

1. **`config.yaml`** (project root) — global defaults for all scripts
2. **`config.json`** (per project folder) — camera videos and project-specific settings

## Global Configuration: config.yaml

Located in the repository root, `config.yaml` contains default settings for all scripts. Any setting can be overridden via command-line arguments.

### Full Reference

```yaml
project:
  default_name: parallelTree       # Default project name
  projects_root: projects          # Root directory for projects (relative or absolute)

post_processing:
  intermediate_subdir: intermediate
  output_subdir: output
  output_filename: led_positions.csv

  phase1:
    cache_frames: 100
    history_size: 30
    threshold_value: 100
    min_radius: 5.0
    sync_threshold: 50.0
    processing_scale: 0.5          # Scale factor for frame processing (0.5 = 50%, 4× faster)
    store_grayscale: true
    skip_frame_copies: true
    dilation_iterations: 1
    optimize_sync_detection: true

  phase2:
    target_height_mm: 1200.0
    fov_deg: 60.0

display:
  max_window_size: 1200
  max_window_width: 2000
  text:
    scale: 2.0
    thickness: 2
    line_height: 60
    padding: 50
  banner:
    scale: 3.0
    thickness: 4
    height: 120

mask_polygons:
  max_points: 120
  max_scan_seconds: 0.0
  min_scan_seconds: 5.0
  expand_pct: 0.05
  sync_component_target: 50

sync_detection:
  min_pulse_duration: 0.10
  min_gap_duration: 0.10
  triple_sync_max_gap: 0.50

voting:
  agreement_threshold_fraction: 0.01

simulator:
  default_animation: simple_flash
  rate_hz: 1.0
  rain:
    fall_speed_mm_s: 750.0
    tail_length_mm: 300.0
    intensity: 1.0
```

### Path Resolution

Paths can be relative (resolved relative to `config.yaml` location) or absolute.

Video filenames in `config.json` are resolved relative to the project directory:
- `"video.mp4"` → `projects/<project>/video.mp4`
- `"videos/capture1.mp4"` → `projects/<project>/videos/capture1.mp4`
- Absolute paths are used as-is

### Config File Discovery

The system searches for `config.yaml` starting from the current directory up to 5 levels. If not found, built-in defaults are used.

## Project Configuration: config.json

Each project folder under `projects/` contains a `config.json` describing the camera videos. The format differs slightly between sequential and parallel methods.

### Sequential Method Format

An array of video objects:

```json
[
  {
    "filename": "videos/camera_front.mp4",
    "camera_height_mm": 1600,
    "camera_distance_mm": 3000,
    "camera_angle_deg": 0,
    "frame_rate": 30,
    "start_time": "00:10",
    "end_time": "05:30",
    "mask_time": "00:15",
    "mask_polygon": [[100, 50], [800, 50], [800, 1000], [100, 1000]]
  }
]
```

**Required fields:**

| Field | Description |
|-------|-------------|
| `filename` | Video file path relative to project directory |
| `camera_height_mm` | Camera height from ground level |
| `camera_distance_mm` | Horizontal distance from tree centre |
| `camera_angle_deg` | Angle around the tree (0° = front, 90° = left, etc.) |

**Auto-generated fields:**

| Field | Description |
|-------|-------------|
| `frame_rate` | Extracted from video file by PostProcPh1 |
| `start_time`, `end_time` | Processing time window (format: "MM:SS") |
| `triple_sync` | Detected sync cycle regions (start/end times and frames) |

**Optional fields:**

| Field | Description |
|-------|-------------|
| `mask_time` | Frame timestamp for mask display (defaults to start_time) |
| `mask_polygon` | Array of [x, y] pixel coordinates defining LED region |

### Parallel Method Format

An object with project-level settings and a videos array:

```json
{
  "project": {
    "description": "Garden tree parallel locate"
  },
  "num_leds": 500,
  "videos": [
    {
      "filename": "videos/VID_angle0.mp4",
      "camera_height_mm": 1400,
      "camera_distance_mm": 4000,
      "camera_angle_deg": 0,
      "lowest_led_height_mm": 100,
      "highest_led_height_mm": 4000,
      "led_span_mm": 3200
    }
  ]
}
```

**Key fields:**

| Field | Description |
|-------|-------------|
| `num_leds` | Total LED count (must match the Art-Net sender) |
| `max_led_spacing_mm` | Optional. Hard maximum distance between consecutive LEDs on a strip, used by Phase 4's joint solve (default 170) |
| `videos[].filename` | Path to video file, relative to project folder |
| `videos[].camera_height_mm` | Camera height above ground (mm) |
| `videos[].camera_distance_mm` | Horizontal distance to tree centre (mm) |
| `videos[].camera_angle_deg` | Angle of the camera position around the tree, increasing in one consistent direction (any angle; 0°, 45°, 90° … typical). In the map, a camera at angle θ measures the horizontal direction (cos θ, sin θ) across its image |
| `videos[].lowest_led_height_mm` | Estimated lowest LED height (mm) |
| `videos[].highest_led_height_mm` | Estimated highest LED height (mm) |
| `videos[].led_span_mm` | Vertical LED span (mm) |

**Optional per-video fields:**
- `mask_polygon` — list of `[x, y]` points defining the region of interest
- `frame_rate` — override for auto-detected frame rate

## Command-Line Overrides

All scripts accept consistent command-line arguments that override config file defaults:

- `project` — positional argument for project name (default from config)
- `--projects-root` — override project root directory
- `--video` — specify video(s) to process (can be used multiple times)

Run any script with `--help` for all available options:

```powershell
uv run python -m methods.parallel.PostProcPh1 --help
uv run python tools/MaskPolygonsAuto.py --help
```

## Camera Coordinate System

The system assumes:
- **Origin (0, 0, 0)** at ground level, tree centre
- **X-axis** pointing right when viewed from 0°
- **Y-axis** pointing away from 0° camera
- **Z-axis** pointing up (height)

Camera angles: 0° = front, 90° = left, 180° = back, 270° = right.

## Video File Organization

Videos can be organized in several ways:

### Videos in a Subdirectory (recommended)
```
projects/my_tree/
    config.json
    videos/
        capture_front.mp4
        capture_left.mp4
```

### Videos in Project Root
```
projects/my_tree/
    config.json
    video1.mp4
    video2.mp4
```

### Absolute Paths
```json
{ "filename": "D:/Videos/tree_capture.mp4" }
```
