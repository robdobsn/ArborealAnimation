# Locate Configuration Guide

## Overview

The locate pipeline now uses a centralized configuration system with defaults stored in `config.yaml` at the project root. This eliminates hardcoded values scattered across scripts and provides a single source of truth for all default settings.

## Configuration File: config.yaml

The `config.yaml` file contains default settings for all locate scripts. It is located in the project root directory.

### Structure

```yaml
project:
  default_name: garden2           # Default project name
  projects_root: projects         # Root directory for projects (relative or absolute)

post_processing:
  intermediate_subdir: intermediate
  output_subdir: output
  output_filename: led_positions.csv
  
  phase1:                        # PostProcPh1 settings
    cache_frames: 100
    history_size: 100
    threshold_value: 100
    min_radius: 5.0
    sync_threshold: 50.0
  
  phase3:                        # PostProcPh3 settings (2D detection and voting)
    leds_per_chunk: 10
    min_segment_frames: 5
    agreement_threshold_pixels: 50.0
  
  phase4:                        # PostProcPh4 settings (3D triangulation)
    target_height_mm: 1200.0
    fov_deg: 60.0

mask_polygons:
  max_points: 120
  max_scan_seconds: 0.0
  min_scan_seconds: 5.0
  expand_pct: 0.10
  sync_component_target: 50

simulator:
  default_animation: simple_flash
  rate_hz: 1.0
  rain:
    fall_speed_mm_s: 750.0
    tail_length_mm: 300.0
    intensity: 1.0
```

### Path Resolution

Paths in `config.yaml` can be either:
- **Relative**: Resolved relative to the location of `config.yaml`
- **Absolute**: Used as-is

**Video File Resolution**: Video filenames specified in each project's `config.json` are resolved relative to the project directory. For example:
- If filename is `"video.mp4"`, it will be found at `projects/<project>/video.mp4`
- If filename is `"videos/capture1.mp4"`, it will be found at `projects/<project>/videos/capture1.mp4`
- If filename is an absolute path, it will be used as-is

Example:
```yaml
project:
  projects_root: projects        # Relative: ./projects
```

## Command-Line Arguments

All scripts now have consistent command-line arguments that override the config file defaults.

### Common Arguments

These arguments are available in most scripts:

- `project`: Positional argument for project name (default from config)
- `--projects-root`: Override project root directory
- `--video`: Specify video(s) to process (can be used multiple times)

### Script-Specific Arguments

Each script retains its unique arguments. Run any script with `--help` to see all available options:

```powershell
uv run python MaskPolygonsAuto.py --help
uv run python PostProcPh1.py --help
```

## Usage Examples

### Using Default Configuration

```powershell
# Uses defaults from config.yaml
uv run python MaskPolygonsAuto.py

# Process specific project
uv run python MaskPolygonsAuto.py garden3

# Process specific videos
uv run python PostProcPh1.py --video 1 --video 3
```

### Overriding Defaults

```powershell
# Override project root
uv run python MaskPolygonsAuto.py garden3 --projects-root D:/MyProjects

# Override processing parameters
uv run python PostProcPh1.py --sync-threshold 75 --history-size 200

# Override mask detection settings
uv run python MaskPolygonsAuto.py --max-points 200 --expand-pct 0.15
```

### Multiple Scripts Workflow

All scripts use the same configuration, ensuring consistency:

```powershell
# Step 1: Auto-detect mask polygons
uv run python MaskPolygonsAuto.py garden3

# Step 2: Process phase 1 (extract LED detections from videos)
uv run python PostProcPh1.py garden3

# Step 3: Process phase 3 (2D LED detection and voting per video)
uv run python PostProcPh3.py garden3

# Step 4: Process phase 4 (3D triangulation from multiple cameras)
uv run python PostProcPh4.py garden3

# Step 5: Run simulator
uv run python simulator/app.py garden3
```

## Video File Organization

Video files should be organized within each project directory. There are several approaches:

### Option 1: Videos in Project Root
```
projects/
  garden3/
    config.json
    video1.mp4
    video2.mp4
```

In `config.json`:
```json
[
  {"filename": "video1.mp4", ...},
  {"filename": "video2.mp4", ...}
]
```

### Option 2: Videos in Subdirectory
```
projects/
  garden3/
    config.json
    videos/
      capture1.mp4
      capture2.mp4
```

In `config.json`:
```json
[
  {"filename": "videos/capture1.mp4", ...},
  {"filename": "videos/capture2.mp4", ...}
]
```

### Option 3: Absolute Paths
For videos stored elsewhere:
```json
[
  {"filename": "D:/Videos/tree_capture.mp4", ...}
]
```

## Customizing Defaults

### For a Single Project

To customize settings for your workflow, edit `config.yaml`:

```yaml
project:
  default_name: my_tree_project   # Change default project
  
mask_polygons:
  max_points: 150                 # Use more polygon vertices
  expand_pct: 0.12                # Slightly larger masks
```

### For Different Environments

Create environment-specific config files and specify which to use:

```powershell
# Copy default config
cp config.yaml config.production.yaml

# Use specific config (future enhancement)
# Currently, the first config.yaml found up the directory tree is used
```

## Migration from Old Scripts

Scripts have been updated to:

1. **Remove hardcoded defaults** - Previously `DEFAULT_PROJECT_NAME = "garden2"` etc.
2. **Use centralized config** - Now loaded from `config.yaml`
3. **Maintain backward compatibility** - All command-line arguments work the same way

### Changes Made

- Added `common/config_loader.py` - Centralized configuration management
- Added `config.yaml` - Default settings file
- Updated all scripts to use `add_common_arguments()` for consistency
- Renamed internal `load_config()` functions to `load_session_config()` to avoid naming conflicts

## Benefits

✅ **Single source of truth** - All defaults in one file  
✅ **Easier maintenance** - Change defaults without editing code  
✅ **Consistency** - All scripts use the same project/video paths  
✅ **Flexibility** - Override any setting via command-line  
✅ **Version control friendly** - Track configuration changes separately from code  

## Troubleshooting

### Config file not found

The system searches for `config.yaml` starting from the current directory up to 5 levels. If not found, built-in defaults are used.

To verify config loading:
```powershell
# Check if config is being read (look for resolved paths in help)
uv run python MaskPolygonsAuto.py --help
```

### Path issues

If paths don't resolve correctly:
1. Check if paths in `config.yaml` are relative or absolute
2. Verify `config.yaml` is in the project root
3. Try using absolute paths in `config.yaml`

### Import errors

If you see `ImportError: cannot import name 'load_config'`:
1. Ensure `common/config_loader.py` exists
2. Run `uv sync` to install dependencies (PyYAML)
3. Check that `common/__init__.py` exists
