# Arboreal Animation Simulator

Visualises LED animation patterns using the 3D LED positions computed by the locate pipeline (Phase 4). The simulator projects LEDs onto a video frame from the selected camera angle and renders animations in real time.

## Quick Start

The simulator depends on packages from the **locate** project (OpenCV, NumPy, pandas, etc.), so it must be run using the locate environment. From the **`locate/`** directory:

```powershell
cd locate
uv run python ../simulator/app.py <project> --video <video-number>
```

Example:

```powershell
cd locate
uv run python ../simulator/app.py example --video 1
```

The simulator automatically loads `led_positions.csv` from the project's output directory (`projects/<project>/output/led_positions.csv`), so there is nothing to copy.

> **Important:** Do **not** run the simulator from the server's virtual environment — it does not have the required dependencies (OpenCV, scipy, etc.). If you see `ModuleNotFoundError: No module named 'cv2'`, make sure you are in the `locate/` directory and using `uv run` (not the server venv). If you have the server venv activated, run `deactivate` first.

> **Tip:** If you want to experiment with a different LED positions file without modifying the project output, you can place a `led_positions.csv` in the `simulator/` folder — it will be used instead.

## Rendering to Image Files

`render.py` renders an animation on a project's LED map without a window, a video or the tree. It writes a contact sheet (one column per moment in time, one row per viewpoint) and optionally a video. Run it from **`server/`**:

```powershell
cd server
uv run python ../simulator/render.py example blaze
uv run python ../simulator/render.py example drips --seconds 6 --param rate_hz=20 --video drips.mp4
```

The sheet is written to `projects/<project>/output/<animation>.png` unless `--out` is given. `--views` chooses from `south`, `north`, `east`, `west` and `top`; `--param NAME=VALUE` sets any animation parameter; `--list` lists the animations.

## Available Animations

List all available animations:
```bash
cd locate
uv run python ../simulator/app.py <project> --list-animations
```

Current animations:
- **blaze** - fire rising through the tree as one coherent field
- **flame_jets** - jets of flame shoot up the tree, die away and go again
- **fireworks** - rockets climb the tree and burst into shells of sparks
- **ring_burst** - a ring accelerates up the tree and bursts into falling fragments
- **catherine_wheel** - arms of sparks spin round the trunk
- **message** - a message in big letters scrolling round the tree
- **aurora** - curtains of green and violet light drifting slowly through the tree
- **snow** - soft snowflakes drifting down through the tree
- **spiral** - candy-cane stripes winding up the tree like a barber's pole
- **lightning** - lightning forks down the branches and trunk; the tree flashes
- **rainbow** - rainbow colours flowing from the roots out along every branch
- **fireflies** - fireflies wandering through a dark tree
- **baubles** - glowing baubles hung evenly over a dim green tree
- **drips** - rain: drips of light running down the branches and trunk
- **grow** - light grows from the roots to the branch tips, then drains back
- **twinkle** - sparkles spread evenly through the tree
- **flames** - a fire video projected onto the tree (download the video first; see the main README)
- **wipe** - a plane of light sweeping through the tree, for checking the LED map
- **simple_flash** - all LEDs flash on and off

## Animation Controls

While the simulator is running:
- **Space**: Pause/resume animation
- **[**: Switch to previous animation
- **]**: Switch to next animation
- **Q** or **Esc**: Quit

## Animation Parameters

### Simple Flash
```bash
uv run python simulator/app.py <project> --video 1 --animation simple_flash --rate-hz 2.0
```
- `--rate-hz`: Flash rate in Hz (default: 1.0)

## Art-Net Output

The simulator can also send its animation frames to a physical LED controller via Art-Net, letting you preview on real hardware:

```bash
uv run python simulator/app.py <project> --video 1 --artnet-ip 192.168.1.50 --strip-counts 460,290,550,270
```

- `--artnet-ip`: IP address of the Art-Net target (e.g. Teensy controller)
- `--strip-counts`: Comma-separated LED count for each strip

## How It Works

1. Loads the 3D LED positions from `projects/<project>/output/led_positions.csv`
2. Loads a dark video frame from the selected video as the background
3. Works out where each LED appears in that video. It fits this from the LEDs the locate pipeline decoded in the video (the Phase 3 file in `intermediate/`), trying a perspective camera and the older flat model and using whichever fits better
4. If that file is missing, falls back to a camera pose built from the `config.json` distance, height and `--fov-deg`, which is only approximate
5. Animates the LEDs according to the selected animation pattern
6. Renders LEDs as coloured circles overlaid on the video frame

## Creating Custom Animations

Animation plugins live in the `patterns/` directory at the repository root. See the existing files for examples:
- `base.py` — Base animation class
- `simple_flash.py` — Simple on/off flash
- `blaze.py` — A field in space sampled at the LEDs
- `drips.py` — Movement from LED to LED along the tree (see `tree_geometry.py`)
- `fire.py` — Procedural fire effect

To create a new animation:
1. Create a new file in `patterns/`
2. Inherit from the base `Animation` class
3. Implement the `update(elapsed, dt)` method
4. Register it using `AnimationRegistry.register()`

## Troubleshooting

| Error | Cause | Fix |
|---|---|---|
| `ModuleNotFoundError: No module named 'cv2'` | Running from the wrong virtual environment (e.g. the server venv) | `deactivate` any active venv, then `cd locate` and use `uv run python ../simulator/app.py ...` |
| `ModuleNotFoundError: No module named 'common'` | Running from the repo root instead of the `locate/` directory | `cd locate` first, then run with `uv run python ../simulator/app.py ...` |
| `LED position file not found` | The locate pipeline hasn't been run yet, or the project name is wrong | Run Phases 1–4 (see the [locate README](../locate/README.md)) or check the project name matches a folder under `projects/` |
| `Intermediate data not found` | Phase 1 hasn't been run for this project | Run `uv run python -m methods.parallel.PostProcPh1 <project>` from the `locate/` directory |
| `Video file not found` | The video path in `config.json` doesn't match the actual file | Check that `filename` entries in `projects/<project>/config.json` point to existing files |
