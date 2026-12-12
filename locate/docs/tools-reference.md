# Tools Reference

Method-independent tools that work with both sequential and parallel LED location.

## Mask Polygon Tools

### MaskPolygonsAuto.py

Automatically detect LED regions by analyzing sync flashes (all LEDs on).

```powershell
uv run python tools/MaskPolygonsAuto.py <project> [--show] [--max-points 120] [--expand-pct 0.05]
```

Generates mask polygons and saves them to the project's `config.json`.

### MaskPolygonsManual.py

Interactively edit mask polygons point-by-point.

```powershell
uv run python tools/MaskPolygonsManual.py <project> [--video 1]
```

Useful when automatic detection needs refinement. Syncs to all-LED-on frames for easier visualization.

### MaskPolygonsShow.py

Review masks across all videos. Press `e` to edit, `n` for next, `q` to quit.

```powershell
uv run python tools/MaskPolygonsShow.py <project>
```

## Inspection Tools

### InspectConfig.py

Validate project configurations — checks that all required fields are present, verifies video files exist, and displays configuration as a readable table.

```powershell
uv run python tools/InspectConfig.py <project>
```

### ViewPointCloud.py

Interactive 3D point cloud viewer for the final LED positions (uses Open3D). Lets you rotate, zoom, and inspect the point cloud with LEDs colored by confidence.

```powershell
uv run python ViewPointCloud.py <project>
```

### InspectPh4.py (methods/parallel/)

Phase 4 diagnostic viewer showing 2D scatter plots (XY, XZ, YZ), confidence distribution, and camera coverage analysis (uses matplotlib).

```powershell
uv run python -m methods.parallel.InspectPh4 <project>
```

## Processing Tools

### RenumberMap.py

Renumbers a map after LEDs were cut out of the strings, from a few new videos instead of a full re-map. `analyse` finds how many LEDs were removed before each one; `build` writes the new map from the rules in the new project's `renumber.json` (see the docstring).

```powershell
uv run python tools/RenumberMap.py analyse <new_project> [--show STRING:FIRST:LAST]
uv run python tools/RenumberMap.py build <new_project> [--write <map.csv>]
```

### PostProcPh4.py (legacy)

Legacy Phase 4 triangulation from the sequential method. Not used by the current parallel pipeline — kept for reference. The parallel equivalent is `methods/parallel/PostProcPh4.py`.

```powershell
uv run python tools/PostProcPh4.py <project> [--fov-deg 60] [--target-height-mm 1200]
```

## Simulator

### simulator/app.py

Visualize LED positions by projecting 3D coordinates back onto video frames. Runs animations to verify the spatial mapping. Must be run from the `locate/` directory:

```powershell
cd locate
uv run python ../simulator/app.py <project> [--animation blaze]
```

## Animation Patterns

Animation patterns live in `patterns/` at the repository root (not inside `locate/`). They are loaded by the server and simulator. They are listed in `simulator/README.md`.
