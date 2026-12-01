# Parallel LED Location Method

The parallel method identifies LEDs by simultaneously displaying **binary-coded patterns** on all LEDs while recording from multiple camera angles. Each cycle takes only a few seconds, reducing scan time by 10–100× compared to [sequential location](sequential-location-method.md).

## How It Works

Instead of flashing LEDs one at a time, the parallel method encodes each LED's index as a binary number. At each time step, each LED is either ON or OFF according to the corresponding bit of its index. After $\lceil \log_2 N \rceil$ steps, every LED has shown a unique binary signature.

For 500 LEDs this requires only ~26 steps per cycle (~13 seconds at 500ms/step), compared to ~6 minutes for sequential scanning.

### Cycle Structure

Each cycle consists of four phases:

| Phase | Steps | Purpose |
|-------|-------|---------|
| **S+A** — Sync & Anchor | 6 | Three ALL-ON / ALL-OFF pairs. Sync detection + anchor positions. |
| **B** — Binary encoding | NUM_BITS | Bit *k* of each LED's index: ON if `(i >> k) & 1`. |
| **R** — Inverted encoding | NUM_INVERTED | Inverted lower bits for redundancy. |
| **C** — Check & Guard | 4 | Parity frame, end marker (ON), and two OFF frames (guard). |

For 500 LEDs: 9 + 7 + 10 = **26 steps** per cycle.

The LED controller (Teensy 4.1 with Art-Net over Ethernet) runs this pattern in a **continuous loop**. The camera records whenever it likes — there is no need to synchronize LED start with camera recording.

### Key Advantages Over Sequential

1. **Built-in redundancy** — inverted bits and parity detect per-cycle errors automatically
2. **Cross-cycle voting** — 5–8 independent cycles per video means transient errors are outvoted
3. **No blob tracking** — anchors established from ALL-ON frames, then sampled at fixed positions
4. **Multi-camera redundancy** — overlapping LEDs from one angle are separated from another
5. **Fully automatic** — no manual inspection or editing steps required

## Processing Pipeline

### Phase 1: Brightness Timeline & Sync Detection

**Script:** `python -m methods.parallel.PostProcPh1 [project_name]`

1. Reads each video frame and computes aggregate brightness metrics over the masked region
2. Detects sync headers using derivative-based edges (robust to camera auto-exposure drift)
3. Segments the video into complete cycles bounded by consecutive sync headers
4. Takes the steps per cycle from `strip_led_counts.json` (auto-detected from sync timing if the file is missing)
5. Assigns each frame a cycle index and step index
6. Writes a CSV per video to `intermediate/`

**Inspect:** `python -m methods.parallel.InspectPh1 [project_name]`

### Phase 2: Anchor Extraction & Binary Decoding

**Script:** `python -m methods.parallel.PostProcPh2 [project_name]`

1. **Anchor extraction** — detects bright blobs in ALL-ON frames, computes sub-pixel centroids, merges across the three ON frames, subtracts background from ALL-OFF frames
2. **Binary bit sampling** — samples brightness at each anchor position during encoding steps, thresholds to binary with confidence scores
3. **LED index decoding** — assembles binary codes, cross-checks with inverted bits, verifies parity, rejects out-of-range indices
4. **End-marker verification** — compares final ALL-ON frame against initial anchors to detect camera movement

**Inspect:** `python -m methods.parallel.InspectPh2 [project_name]`

### Phase 3: Cross-Cycle Voting

**Script:** `python -m methods.parallel.PostProcPh3 [project_name]`

1. Input filter: a detection that failed its parity check or has any conflicting inverted bit is discarded (override with `--no-require-parity` / `--max-uncertain-bits N`)
2. Spatial clustering of anchor positions across all cycles
3. Majority vote on LED index per cluster
4. Quality filtering (agreement ≥ 60% → accepted, 20–60% → marginal, < 20% → rejected)
5. Deduplication and pixel-to-mm coordinate conversion

**Output:** `{video_stem}_ph3_led_positions_2d_voted.csv` per video.

**Inspect:** `python -m methods.parallel.InspectPh3 [project_name]`

### Phase 4: Multi-Camera Triangulation & Cable Interpolation

**Script:** `python -m methods.parallel.PostProcPh4 [project_name]`

1. Loads Phase 3 CSVs from all videos
2. Groups observations by LED index across all camera angles
3. Computes quality-weighted 3D positions using generalized projection triangulation:
   - Each camera at angle θ contributes a linear equation: $x_{\text{mm}} = X\cos\theta + Y\sin\theta$
   - Weighted least-squares solves for world (X, Y) from all cameras simultaneously
   - Supports arbitrary camera angles (not just cardinal 0°/90°/180°/270°)
   - Z (height) from quality-weighted average of all camera `y_mm` values
4. Outlier detection using least-squares residuals (with ≥3 cameras)
5. Cable-length interpolation fills missing coordinates using physical strip constraints

See [parallel-location-3D-point-cloud-generation.md](parallel-location-3D-point-cloud-generation.md) for the full design.

**Output:** `output/led_positions.csv`

**Inspect:** `python -m methods.parallel.InspectPh4 [project_name]`

## Running the Full Pipeline

```powershell
# Phase 1: brightness timeline + sync detection
uv run python -m methods.parallel.PostProcPh1 parallelTree --no-display

# Inspect Phase 1 (optional)
uv run python -m methods.parallel.InspectPh1 parallelTree

# Phase 2: anchor extraction + binary decoding
uv run python -m methods.parallel.PostProcPh2 parallelTree

# Phase 3: cross-cycle voting
uv run python -m methods.parallel.PostProcPh3 parallelTree

# Phase 4: 3D triangulation
uv run python -m methods.parallel.PostProcPh4 parallelTree

# Inspect Phase 4 (optional)
uv run python -m methods.parallel.InspectPh4 parallelTree
```

Each script processes all videos unless `--video N` is supplied (1-based index).

## Expected Timings

| Phase | Description | Typical Duration |
|-------|-------------|-----------------|
| Phase 1 | Brightness scan + sync detection | ~4 min per video |
| Phase 2 | Anchor extraction + bit decoding | ~5 min per video |
| Phase 3 | Cross-cycle voting | < 1 min per video |
| Phase 4 | 3D triangulation | < 1 min total |

Total for a 4-camera project: roughly 35–40 minutes of processing. Actual recording time per camera angle is only ~2 minutes.

## Troubleshooting

| Symptom | Likely Cause | Fix |
|---------|-------------|-----|
| Phase 1 finds 0 sync headers | Hold time too fast for camera fps, or video doesn't contain the pattern | Increase HOLD_TIME_MS on the sender; check video content |
| Phase 1 finds cycles but step count is wrong | Step rate estimate is off | Check `--bright-threshold`; add a mask polygon to exclude non-tree areas |
| Few anchors detected in Phase 2 | LEDs too dim or detection threshold too high | Lower the bright threshold; check camera exposure settings |
| Low agreement ratio in Phase 3 | Persistent overlap from this angle | Normal — these LEDs will be resolved from other camera angles |
| Phase 4 produces few 3D points | Camera geometry parameters inaccurate | Re-measure distances and heights; ensure angles are correct |
| Output positions look wrong | FOV estimation is off | Adjust `fov_deg` in config.yaml or let Phase 4 estimate from the video |

## Design Documents

For the full algorithm design and mathematical analysis, see:
- [parallel-led-identification.md](parallel-led-identification.md) — approach comparison and encoding scheme design
- [parallel-led-artnet-sender-protocol.md](parallel-led-artnet-sender-protocol.md) — Art-Net sender protocol specification
- [parallel-locate-process.md](parallel-locate-process.md) — detailed end-to-end process guide
- [parallel-location-3D-point-cloud-generation.md](parallel-location-3D-point-cloud-generation.md) — Phase 4 triangulation and cable-length interpolation design
