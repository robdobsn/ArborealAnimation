# Parallel Locate — End-to-End Process Guide

This document describes the complete process of generating a 3D point cloud of LED positions using the parallel binary-encoded locate method. It covers the physical setup, project configuration, each processing phase, and the final output.

---

## Overview

The parallel locate method identifies every LED on an installation (typically a tree) by simultaneously displaying binary-coded patterns on all LEDs while recording from multiple camera angles. Each cycle takes only a few seconds, and the continuous-looping design means there is no need to coordinate LED start with camera recording — just start both and let it run.

### Pipeline Summary

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│                                                                                 │
│   LED Controller                     Camera(s)                                  │
│   (Teensy + Art-Net)                 (phone/action-camera/tripod)               │
│   Loops binary pattern               Record ~2 min per angle                    │
│   indefinitely                       from 3-4 positions around tree             │
│                                                                                 │
└────────────────────┬────────────────────────────┬───────────────────────────────┘
                     │                            │
                     ▼                            ▼
              config.json                   Video files
              (project setup)               (1 per camera angle)
                     │                            │
                     └──────────┬─────────────────┘
                                ▼
                    ┌───────────────────────┐
                    │  Phase 1: PostProcPh1 │  Brightness timeline + sync detection
                    │  (per video)          │  → intermediate CSV per video
                    └───────────┬───────────┘
                                ▼
                    ┌───────────────────────┐
                    │  Phase 2: PostProcPh2 │  Per-pixel decoding of LED indices  
                    │  (per video)          │  → decoded LED IDs + pixel positions
                    └───────────┬───────────┘
                                ▼
                    ┌───────────────────────┐
                    │  Phase 3: PostProcPh3 │  Cross-cycle voting
                    │  (per video)          │  → voted 2D positions per camera
                    └───────────┬───────────┘
                                ▼
                    ┌───────────────────────┐
                    │  Phase 4: PostProcPh4 │  Multi-camera triangulation
                    │  (all videos)         │  → 3D point cloud (x, y, z per LED)
                    └───────────┬───────────┘
                                ▼
                          led_positions.csv
                       (output/led_positions.csv)
```

---

## 1. Physical Setup

### LED Controller

An Art-Net sender (in my setup this is a Teensy 4.1 with Ethernet) runs the binary-encoded pattern in a continuous loop. The pattern encodes each LED's index as a sequence of ON/OFF states across multiple steps. The sender needs to know:

- **NUM_LEDS** — total LED count across all strips
- **HOLD_TIME_MS** — duration of each step (choose to suit camera fps; 500ms at 60fps is generous, 150ms is typical)

The sender computes `NUM_BITS = ceil(log2(NUM_LEDS))` and `NUM_INVERTED = min(7, NUM_BITS)` automatically. Each cycle has `NUM_BITS + NUM_INVERTED + 10` steps. See [parallel-led-artnet-sender-protocol.md](parallel-led-artnet-sender-protocol.md) for the full specification.

### Cycle Structure (recap)

Each cycle consists of four phases:

| Phase | Steps | Purpose |
|-------|-------|---------|
| **S+A** — Sync & Anchor | 6 | Three ALL-ON / ALL-OFF pairs. Sync detection + anchor positions. |
| **B** — Binary encoding | NUM_BITS | Bit *k* of each LED's index: ON if `(i >> k) & 1`. |
| **R** — Inverted encoding | NUM_INVERTED | Inverted lower bits for redundancy. |
| **C** — Check & Guard | 4 | Parity frame, end marker (ON), and two OFF frames (guard). |

For 500 LEDs: 9 + 7 + 10 = **26 steps** per cycle.  
For 500 LEDs at 500ms/step: **13 seconds** per cycle, yielding ~9 cycles in a 2-minute recording.

### Camera Setup

- Mount the camera on a tripod at a fixed position
- Record a video of ~2 minutes duration (enough for multiple complete cycles)
- Move the tripod to the next angle and repeat
- Typically 3–4 camera angles spaced roughly 90° apart around the tree
- The camera and LED controller do **not** need to be synchronised — just start both whenever convenient

### What You Need Per Camera Angle

- Approximate camera distance from the tree centre (mm)
- Camera height above ground (mm)
- Camera compass angle around the tree (degrees, 0/90/180/270)
- Estimated lowest and highest LED heights (mm)

---

## 2. Project Configuration

Each project lives in a folder under `projects/`. The folder contains:

```
projects/myproject/
    config.json          ← project configuration
    videos/              ← video files (one per camera angle)
    intermediate/        ← Phase 1–3 working data (auto-created)
    output/              ← final results + diagnostic plots (auto-created)
```

### config.json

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
        },
        {
            "filename": "videos/VID_angle90.mp4",
            "camera_height_mm": 1400,
            "camera_distance_mm": 4500,
            "camera_angle_deg": 90,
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
| `num_leds` | Total LED count. Must match the Art-Net sender. Determines NUM_BITS. |
| `videos[].filename` | Path to video file, relative to the project folder. |
| `videos[].camera_height_mm` | Height of camera above ground in mm. |
| `videos[].camera_distance_mm` | Horizontal distance from camera to tree centre in mm. |
| `videos[].camera_angle_deg` | Compass angle of the camera position (0, 90, 180, 270 typical). |
| `videos[].lowest_led_height_mm` | Estimated height of lowest LED in mm. |
| `videos[].highest_led_height_mm` | Estimated height of highest LED in mm. |
| `videos[].led_span_mm` | Vertical span of LEDs in mm. |

Optional fields per video:
- `mask_polygon` — list of `[x, y]` points defining a region-of-interest polygon (masks out non-tree areas)
- `frame_rate` — override auto-detected frame rate

### Setting the Default Project

The default project name is set in the top-level `config.yaml`:

```yaml
project:
  default_name: tree
```

When no project name is given on the command line, all scripts use this default.

---

## 3. Phase 1 — Brightness Timeline & Sync Detection

**Script:** `uv run python -m methods.parallel.PostProcPh1 [project_name]`

**What it does:**

1. **Reads each video frame** and computes aggregate brightness metrics (mean brightness, bright pixel count, brightness sum, max pixel) over the masked region.
2. **Detects sync headers** by finding derivative-based edges in the bright-pixel signal — three alternating ON/OFF transitions at consistent spacing. This approach is robust to camera auto-exposure drift because it detects *changes* rather than absolute brightness levels.
3. **Segments the video into complete cycles** bounded by consecutive sync headers. Partial cycles at the start and end of the recording are discarded.
4. **Auto-detects the step rate** from the sync pattern timing (no need to configure hold time).
5. **Assigns each frame** a cycle index and step index within that cycle.
6. **Writes a CSV** per video to `intermediate/` with per-frame metrics and cycle/step assignments.

**Key outputs (per video):**

| Column | Description |
|--------|-------------|
| `frame_index` | Zero-based frame number |
| `time` | Timestamp in seconds |
| `mean_brightness` | Mean pixel value (0–255) |
| `brightness_sum` | Sum of all pixel values |
| `smoothed_brightness_sum` | Moving-average smoothed brightness |
| `bright_pixels` | Count of pixels above threshold |
| `max_pixel` | Maximum pixel value |
| `cycle_index` | Which cycle this frame belongs to (-1 if unassigned) |
| `step_index` | Which step within the cycle (-1 if unassigned) |

**Inspection:** `uv run python -m methods.parallel.InspectPh1 [project_name]` displays diagnostic plots. Use `--save` to write PNGs to `output/` instead.

**Typical results:** 5–8 complete cycles per video, 28 steps per cycle at ~500ms/step, sync detection quality scores 0.87–0.91.

---

## 4. Phase 2 — Per-Pixel Decoding

**Script:** `uv run python -m methods.parallel.PostProcPh2 [project_name]`

Phase 2 re-reads the video using the cycle/step map from Phase 1 and works out which LED is where, once per cycle. This is the core identification step.

### Default method: decode every pixel (`--method pixel`)

Code: `methods/parallel/PixelDecode.py`.

1. **Average each step.** For each of the cycle's steps, average the full-resolution greyscale frames from the middle 60% of the step. This gives one image per step.
2. **Find pixels that flash.** A pixel is considered if its ALL-ON level exceeds its ALL-OFF level by at least 12 grey levels.
3. **Read the paired bits by comparison.** The low 7 bits are sent twice, direct and inverted. For each, the bit is 1 if the direct step is brighter than the inverted step. No fixed brightness level is used.
4. **Measure the pixel's own ON and OFF levels** from those pairs: the lowest "on" reading and the highest "off" reading. The gap between them must be at least 25% of the ALL-ON level; a pixel lit by two LEDs has no gap in the pairs where their codes differ, and is discarded.
5. **Read the remaining steps** (high bits, parity, end marker) against the middle of that gap. Parity must match and the index must be below the LED count.
6. **Group pixels by LED index.** Connected pixels that decoded to the same index form a patch; the patch with the most light is the LED (others are reflections) and its brightness-weighted centre is the position. Patches under 8 pixels are dropped.

Why comparison and not a fixed level: the centre of an LED is normally saturated, so its recorded ON level is lower than the true one, and while it is "off" it is still lit by its neighbours. Measured against a fixed fraction of ALL-ON, those pixels look half-on and were being discarded.

Pixel coordinates are written at `--processing-scale` (default 0.5) so later phases are unchanged; decoding itself runs at `--decode-scale` (default 1.0, full resolution).

### Older method: blobs, then decode (`--method anchor`)

This finds bright blobs in the ALL-ON frames and reads each blob's flashes. It identifies roughly a third as many LEDs on a densely wrapped tree. Sections 4a–4d describe it.

### 4a. Anchor Extraction from Sync Frames

Using the ALL-ON frames (steps 0, 2, 4 of each cycle):

1. **Detect bright blobs** using thresholding + connected components on each ALL-ON frame.
2. **Compute sub-pixel centroids** using image moments for each blob.
3. **Merge across the three ON frames** — blobs within a few pixels are the same LED; average their centroids for improved accuracy.
4. **Subtract background** using the ALL-OFF frames (steps 1, 3, 5) to establish per-anchor baseline brightness.
5. **Build anchor list:** `[(x, y, reference_brightness), ...]` — one entry per visible LED.

The ALL-ON frames are critical: they guarantee every visible LED is lit simultaneously, so the anchor list captures all detectable LEDs without requiring any blob tracking across frames.

### 4b. Binary Bit Sampling at Anchor Positions

For each encoding step (steps 6 through 6+NUM_BITS-1 for direct bits, steps 6+NUM_BITS through 6+NUM_BITS+NUM_INVERTED-1 for inverted bits):

1. **Select clean frames** — use the middle 60% of each step's frame range, discarding the first and last 20% to avoid transition-edge artefacts.
2. **Sample brightness** at each anchor's pixel position across the clean frames. Take the median for robustness.
3. **Threshold to binary** — compare to 50% of the anchor's ALL-ON reference brightness. Record a confidence score based on how far from the threshold the reading falls.

### 4c. LED Index Decoding

For each anchor:

1. **Assemble the binary code** from the direct bit readings → candidate LED index.
2. **Cross-check with inverted bits** — for the lower NUM_INVERTED bits, the direct and inverted readings should be complementary. If both read the same (both ON or both OFF), flag that bit as uncertain (likely caused by overlap with a neighbouring LED).
3. **Parity check** — verify `popcount(decoded_index) % 2` matches the parity frame reading. Mismatch flags the entire reading as suspect.
4. **Range check** — reject decoded indices ≥ NUM_LEDS.

### 4d. End-Marker Verification

The ALL-ON frame near the end of the cycle (step 6+NUM_BITS+NUM_INVERTED+1) is compared against the initial anchor positions. If anchor centroids have shifted significantly, the camera may have moved during the cycle — discard it.

### Output (per video, per cycle)

CSV with columns: `cycle_index`, `anchor_id`, `pixel_x`, `pixel_y`, `decoded_led_index`, `confidence`, `parity_ok`, `uncertain_bits`, `quality`.

---

## 5. Phase 3 — Cross-Cycle Voting

**Script:** `uv run python -m methods.parallel.PostProcPh3 [project_name]`

With typically 5–8 complete cycles per video, Phase 3 aggregates the per-cycle decodings into a single confident result per LED per camera angle.

### Process

1. **Group by LED index, then by place** — all decodings of one LED index within 8 px of each other (across cycles) are one group. Grouping by index first matters: grouping by position first chains closely spaced LEDs together and keeps only one of them.
2. **One index in two places** (a reflection or a mis-read) gives two groups; the better one is kept. **Two indices at one place** (within 2 px) cannot both be right; the better one is kept.
3. **Compute quality metrics:**
   - **Agreement ratio** — fraction of the video's cycles in which the LED was seen at this place. Below 20% the group is rejected; 60% or more is `accepted`, between is `marginal`.
   - **Mean confidence** — average per-cycle decoding confidence.
   - **Centroid precision** — standard deviation of centroid positions across cycles (typically sub-pixel).
   - **Parity rate** — fraction of agreeing observations where parity passed.
4. **Apply quality thresholds:**
   - Agreement ≥ 60% → **accepted**.
   - Agreement 40–60% → **marginal** — may be resolved by other camera angles.
   - Agreement < 40% → **rejected** — excluded from output.
5. **Deduplicate** — if multiple clusters vote for the same LED index, keep the higher-quality one.
6. **Convert pixel → mm** — map pixel Y to estimated height (mm) using the camera's lowest/highest LED height config. Map pixel X to horizontal offset (mm) using the same scale (square-pixel assumption).

### Output (per video)

CSV: `{video_stem}_ph3_led_positions_2d_voted.csv` in the intermediate directory.

| Column | Description |
|--------|-------------|
| `led_index` | Voted LED index (majority across cycles) |
| `pixel_x`, `pixel_y` | Median pixel position (at processing scale) |
| `x_mm` | Horizontal offset from centre in mm |
| `y_mm` | Estimated height in mm |
| `quality` | Composite voted quality (0–1) |
| `cycles_agree` | Number of cycles giving the majority index |
| `cycles_total` | Total cycles the cluster was seen in |
| `agreement_ratio` | cycles_agree / total observations |
| `mean_confidence` | Mean Phase 2 confidence of agreeing decodings |
| `parity_rate` | Fraction of agreeing decodings with parity OK |
| `centroid_spread` | Position std across cycles (pixels) |
| `category` | "accepted" or "marginal" |

**Inspection:** `uv run python -m methods.parallel.InspectPh3 [project_name]` displays diagnostic plots (spatial maps, quality/agreement histograms, LED coverage grid, mm coordinate views). Use `--save` to write PNGs.

---

## 6. Phase 4 — Multi-Camera Triangulation

**Script:** `uv run python -m methods.parallel.PostProcPh4 [project_name]`
**Inspect:** `uv run python -m methods.parallel.InspectPh4 [project_name] [--save]`

Phase 4 combines the voted 2D LED positions from all camera angles into a single 3D point cloud.

### Process

1. **Load Phase 3 CSVs** — reads `*_ph3_led_positions_2d_voted.csv` from all configured videos.
2. **Classify camera angles** — maps each video's `camera_angle_deg` to the nearest cardinal direction (0°/90°/180°/270°) to determine which world axis the camera's horizontal offset (`x_mm`) corresponds to.
3. **Group by LED index** — collects all observations of each LED across all cameras.
4. **Compute 3D positions** — for each LED:
   - **Z (height):** quality-weighted average of `y_mm` from all camera observations.
   - **X (world):** derived from 0° camera (`+x_mm`) and 180° camera (`-x_mm`) horizontal offsets, quality-weighted.
   - **Y (world):** derived from 90° camera (`+x_mm`) and 270° camera (`-x_mm`) horizontal offsets, quality-weighted.
   - LEDs only seen from one axis (e.g. 0°/180° but not 90°/270°) default to 0 on the unmeasured axis.
5. **Compute confidence** — based on number of distinct axes with data and mean quality score.

### Output

`output/led_positions.csv` with columns: `led_index`, `x_mm`, `y_mm`, `z_mm`, `mean_residual_mm`, `inliers`, `outliers`, `mean_strength`, `confidence`, `n_cameras`, `axes_with_data`, `mean_quality`.

This is directly compatible with the simulator (`simulator/app.py`) which reads the same column format.

### Inspection

`InspectPh4` generates three diagnostic pages:
- **3D views** — XY (top-down), XZ (front), YZ (side) orthographic projections, coloured by confidence
- **Quality stats** — confidence distribution, camera coverage, axis coverage, and coordinate distributions
- **LED index map** — top-down view with LED indices labelled for identification

---

## 7. Running the Full Pipeline

Assuming a project `tree` with videos already recorded:

```powershell
# Phase 1: brightness timeline + sync detection (all videos)
uv run python -m methods.parallel.PostProcPh1 tree --no-display

# Inspect Phase 1 results (optional)
uv run python -m methods.parallel.InspectPh1 tree

# Phase 2: per-pixel decoding (all videos)
uv run python -m methods.parallel.PostProcPh2 tree

# Phase 3: cross-cycle voting (all videos)
uv run python -m methods.parallel.PostProcPh3 tree

# Phase 4: 3D triangulation (combines all cameras)
uv run python -m methods.parallel.PostProcPh4 tree

# Inspect Phase 4 results
uv run python -m methods.parallel.InspectPh4 tree
```

Each script processes all videos in the project config unless `--video N` is supplied (1-based index) to select specific videos.

### Expected Timings

| Phase | Description | Typical Duration |
|-------|-------------|-----------------|
| Phase 1 | Brightness scan + sync detection | ~4 min per video (at 25 fps processing of 4K) |
| Phase 2 | Anchor extraction + bit decoding | ~5 min per video (re-reads video at higher resolution) |
| Phase 3 | Cross-cycle voting | < 1 min per video (operates on intermediate CSVs only) |
| Phase 4 | 3D triangulation | < 1 min total (operates on voted CSVs only) |

Total for a 4-camera project: roughly **35–40 minutes**, dominated by the video-reading phases. This is the processing time — the actual recording time per camera angle is only ~2 minutes.

---

## 8. Why No Manual Editing Steps?

The sequential locate method required manual inspection and editing phases because:

- Individual LED flashes were sometimes missed or confused by auto-exposure
- LED positions had to be manually verified and corrected between phases
- The sequential ordering made single missed detections cascade into misidentifications

The parallel method avoids these issues through:

1. **Built-in redundancy** — inverted bits and parity detect per-cycle errors automatically
2. **Cross-cycle voting** — with 5–8 independent cycles per video, transient errors are outvoted
3. **Confidence scoring** — problematic LEDs (overlap, low signal) are automatically flagged and excluded rather than silently accepted
4. **No blob tracking** — anchors are established from ALL-ON frames and then sampled at fixed positions, so there is no frame-to-frame correspondence problem
5. **Multi-camera redundancy** — a LED that overlaps with its neighbour from one angle is likely separated from a different angle

The goal is a fully automatic pipeline from videos to 3D point cloud with no human intervention.

---

## 9. Troubleshooting

| Symptom | Likely Cause | Fix |
|---------|-------------|-----|
| Phase 1 finds 0 sync headers | Hold time too fast for camera fps, or video doesn't contain the pattern | Increase HOLD_TIME_MS on the sender; check video content |
| Phase 1 finds cycles but step count is wrong | Step rate estimate is off | Check `--bright-threshold`; add a mask polygon to exclude non-tree areas |
| Few anchors detected in Phase 2 | LEDs too dim or detection threshold too high | Lower the bright threshold; check camera exposure settings |
| Low agreement ratio in Phase 3 | Persistent overlap from this angle | Normal — these LEDs will be resolved from other camera angles |
| Phase 4 produces few 3D points | Camera geometry parameters inaccurate | Re-measure distances and heights; ensure angles are correct |
| Output positions look wrong | FOV estimation is off | Adjust `fov_deg` in config.yaml or let Phase 4 estimate it from the video |

---

## 10. File Reference

| File | Purpose |
|------|---------|
| `methods/parallel/PostProcPh1.py` | Phase 1: brightness timeline + sync detection |
| `methods/parallel/InspectPh1.py` | Phase 1 diagnostic plots |
| `methods/parallel/PostProcPh2.py` | Phase 2: LED identification per cycle |
| `methods/parallel/PixelDecode.py` | Phase 2's per-pixel decoder |
| `methods/parallel/InspectPh2.py` | Phase 2 diagnostic plots |
| `methods/parallel/PostProcPh3.py` | Phase 3: cross-cycle voting |
| `methods/parallel/InspectPh3.py` | Phase 3 diagnostic plots |
| `methods/parallel/PostProcPh4.py` | Phase 4: multi-camera 3D triangulation |
| `methods/parallel/InspectPh4.py` | Phase 4 diagnostic plots (3D views, quality, index map) |
| `tools/PostProcPh4.py` | Phase 4: alternative triangulation (legacy sequential method) |
| `common/config_loader.py` | Shared config loading and CLI argument handling |
| `common/camera.py` | Shared camera pose loading (used by simulator) |
| `common/display_utils.py` | Display helpers for interactive video viewers |
| `docs/parallel-led-identification.md` | Full algorithm design and mathematical analysis |
| `docs/parallel-led-artnet-sender-protocol.md` | Art-Net sender protocol specification |
