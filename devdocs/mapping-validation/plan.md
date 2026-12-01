# LED Map Validation Plan — Two Cameras at 90°

## Goal

Measure, for each LED, how far its position in `output/led_positions.csv` is
from its true position on the tree. Find out *why* it is wrong (bug, camera model,
config, wiring) so the map can be fixed rather than just judged.

**Success criteria** (proposed; adjust once real numbers are in):

| Metric | Target | Reasoning |
|---|---|---|
| Median 3D error | ≤ 50 mm | Half the ~100 mm LED spacing |
| 95th-percentile 3D error | ≤ 100 mm | No LED more than one spacing out |
| LEDs with error > 250 mm | 0 (or listed and explained) | These are the ones that break animations visibly |
| Index-shift errors | None detected | See Phase 4 diagnostics |

## Summary

```
Phase 0  Fix/rule out software issues         (no cameras; ~1 evening)
Phase 1  Rig two GoPros at 0° and 90°          (cameras on tripods, positions marked)
Phase 2  Calibrate cameras                     (intrinsics: indoors; extrinsics: on site)
Phase 3  Capture validation patterns           (~20 min of recording at night)
Phase 4  Analyse: per-LED error + diagnostics  (new locate/tools/ValidateMap.py)
Phase 5  Act on results                        (fix pipeline / patch map / re-validate)
```

The core idea: with **two calibrated cameras** (proper perspective plus lens
model), every LED seen by both can be **triangulated independently** of the
existing pipeline. Comparing that to the map gives a true 3D error per LED. LEDs
seen by only one camera still give a 2D reprojection error. The same captures also
feed **visual "plane sweep" tests**, where a mapping error shows up as LEDs lit on
the wrong side of a line. Those can be judged by eye.

**Why 90°:** each camera sees one horizontal axis and the height; together they
see all three. Triangulation is best when the two viewing rays cross at 90°.
Each vertical test plane is also seen exactly edge-on by one of the cameras.

---

## Phase 0 — Software checks (do first, no cameras)

See [findings.md](findings.md) for details.

| # | Task | Where |
|---|---|---|
| 0.1 | **Done.** Row-vs-`led_index` bug in animate mode: colours are now placed at each row's `led_index`; unlocated LEDs are sent black | `patterns/led_map.py`, `server/.../modes/animate.py`, `simulator/app.py` |
| 0.2 | **Done** (rebuild the frontend). Web simulator uses `led_indices` so it shows what the hardware shows | `server/frontend/src/hooks/useSimulationStream.ts`, `websocket.py` |
| 0.3 | **Done.** Pipeline fixes: diagonal single-camera LEDs, steps per cycle, strip-end validation, locate step timing (findings F2–F5). **Re-run the pipeline on the real tree project** to get a map with these applied | `locate/methods/parallel/PostProcPh1.py`, `PostProcPh4.py`, `server/.../sender.py` |
| 0.4 | Add a **map QA script** that needs no cameras: coverage per strip, consecutive-LED distance stats, jumps > N × spacing listed by index, Z monotonicity per strip | `locate/tools/MapQA.py` (new) |
| 0.5 | **Done.** Cable between consecutive LEDs is **170 mm at most**; LEDs can also sit right next to each other, depending on routing. In the example map 60 % of neighbouring pairs are further apart than that, but LEDs 5 or 10 apart almost never exceed 5× or 10× the limit, so the overall scale is plausible and the excess is per-LED position noise of roughly 100–150 mm. Phase 4's joint solve now enforces it (finding F8); the older outlier check keeps its own 120 mm × 5 setting | physical |
| 0.6 | Re-run an animation with a simple spatial gradient (e.g. colour by height) on the real tree after 0.1 and 0.3. If it now looks right, the map may be better than it seemed. | |
| 0.7 | **Done.** Decodes that fail parity or have conflicting inverted bits are dropped before voting (finding F7) | `locate/methods/parallel/PostProcPh3.py` |

**Re-evaluate after Phase 0.** If the tree looks good with the index fix, the rest
of the plan is still useful for measuring accuracy, but it is less urgent.

---

## Phase 1 — Rig

### Coordinate frame

Origin at the trunk at ground level, Z up. The rig has its own frame, defined by
calibration; the two cameras are 90° apart around the trunk.

- **Camera A — HERO13**, at the position used for the original 0° video
- **Camera B — HERO11**, 90° round from it

Do not assume which map axis each camera sees. The map and
`locate/common/camera.py` disagree by a quarter-turn (finding F9), and the map
may be mirrored if the original angles were measured in the opposite sense.

Use the **same 0° direction as the original mapping videos**, so results can be
compared directly. Phase 4 also does a best-fit alignment, so small differences in
placement don't count as map error.

### Placement

| Item | Guidance |
|---|---|
| Distance | As far as possible while the whole tree fills about 80 % of the frame height in Linear mode (expect 5–7 m). Further away means less perspective variation, but fewer pixels per LED. |
| Height | About mid-tree (e.g. 1.5–2 m), level, roll ≈ 0 |
| Aim | Trunk centred horizontally |
| Mounts | Solid tripods, weighted. Don't touch the cameras after calibration; use remote start/stop. |
| Marking | Mark tripod foot positions (pegs or tape) so the rig can be rebuilt for re-validation |
| Measure | Tape-measure camera-to-trunk distance and height, and the A–B distance (a third side of the triangle checks the 90° angle). Used only as a sanity check on calibration. |
| Light | At night; no other lights moving in shot; mask non-tree light sources |
| Power | Mains USB-C to both cameras |

---

## Phase 2 — Calibration

### 2a. Intrinsics (once per camera and settings combination; indoors)

1. Generate a **ChArUco board** (OpenCV `cv2.aruco.CharucoBoard`). Print it at
   A3 or larger and mount it on something rigid and flat (foam board). Measure the
   printed square size with a ruler.
2. With **the exact capture settings** from [camera-selection.md](camera-selection.md)
   (Linear, stabilisation off, same resolution), record 30–60 s of video while
   moving the board across the whole frame (corners and edges especially) at varied
   tilts and distances.
3. Run the new `locate/tools/CalibrateIntrinsics.py`: sample about 50 frames,
   detect ChArUco corners, run `cv2.calibrateCamera`, and save
   `projects/<proj>/calibration/<camera_id>_intrinsics.json` (K, distortion,
   resolution, RMS).
4. Accept if the RMS reprojection error is < 0.5 px. Spot-check that an undistorted
   frame has straight lines.

### 2b. Extrinsics (on site, rig in final position)

Do both of these. They cross-check each other.

**Method 1: stereo calibration with the board (independent of the LED map).**
Hold the ChArUco board in the tree area, angled about 45° so **both cameras see it
at once**. Record 20+ poses at different heights and positions around the tree's
volume. `cv2.stereoCalibrate` (intrinsics fixed) gives the rotation and
translation between the two cameras **with metric scale**. Floodlights may be
needed, or do this at dusk, then leave the rig untouched until dark.

**Method 2: PnP against the existing map (uses the map, so treat as a cross-check).**
For each camera, take the LED detections from the identification capture (Phase 3)
and run `cv2.solvePnPRansac` against the mapped 3D positions. RANSAC ignores
badly mapped LEDs, and the inlier set shows how much of the map is consistent with
*some* camera pose. The baseline A–B distance from Method 2 should match the one
from Method 1 and the tape measure.

**Output:** `projects/<proj>/calibration/rig.json`: per-camera K, distortion, and
the pose in the rig frame (camera A = origin).

---

## Phase 3 — Capture

All captures are **video, recorded locally on both cameras**, started and stopped
over BLE. The LED patterns start with the existing **sync header** (all-on/all-off
pairs), so Phase 1 sync detection (`locate/common/sync_detection.py`) can
line up frames to pattern steps with no clock sync between the cameras.

### 3a. Identification capture (main dataset)

Run the existing **Parallel Locate** pattern from the server (binary-coded
index, with inverted bits and parity) for about 5–6 cycles at a hold time of
≥ 250 ms (≥ 7 frames per step at 30 fps). This reuses proven decoding (Phases 1–3)
to get, per camera, **LED index → sub-pixel centroid** with cross-cycle voting.
Run it twice: once at 100 % and once at about 50 % intensity, matching existing
practice for bloom.

> Why reuse the binary pattern rather than single LEDs: about 1570 LEDs flashed one
> at a time is 15+ minutes per pass with no error checking. The binary pattern
> takes about 15 s per cycle and has parity. Single-LED flashing is kept for
> confirming specific suspect LEDs (3c).

### 3b. Plane-sweep tests (visual + quantitative)

A new server mode **Validate** (see Implementation). It uses the map as loaded by
the fixed animate loader to light:

| Test | What lights | Seen edge-on by | A correct map shows |
|---|---|---|---|
| Z-sweep | LEDs with `z < t`, t rising slowly | A and B | A straight horizontal boundary in both views |
| Horizontal sweep 1 | LEDs on one side of a vertical plane that camera A sees edge-on | Camera A | A straight vertical boundary in A |
| Horizontal sweep 2 | The same for camera B | Camera B | A straight vertical boundary in B |
| Slab | LEDs within 50 mm of one of those planes | The camera that sees it edge-on | A thin vertical line of lights |
| Strip colours | Each strip a different colour, brightness ramp along index | both | Smooth ramps; any sudden jump marks an index or wiring fault |

Each sweep: 20–40 steps of 250 ms, preceded by a sync header. LEDs on the wrong
side of the boundary are mapping errors you can see and count directly, without
any calibration. Useful as a quick check after any future fix.

### 3c. Spot checks

From the Find mode or a new "light LED *n*" control, flash individual suspect LEDs
(the worst LEDs from Phase 4) to confirm by eye.

### Capture checklist

- [ ] Rig placed, calibration (2b) recorded, cameras not touched since
- [ ] Both cameras: settings match the intrinsic calibration; stabilisation OFF
- [ ] BLE: start both → server runs pattern → stop both
- [ ] Note video filenames ↔ test in `projects/<proj>/validation/<date>/session.json`
- [ ] Download (COHN, USB or SD) into `projects/<proj>/validation/<date>/videos/`

---

## Phase 4 — Analysis

New tool `locate/tools/ValidateMap.py <project> --session <date>`:

1. **2D detections.** Run Phases 1–3 decoding on each identification video, giving
   per camera `{led_index: (u, v, quality)}`. Undistort the points with the camera's
   intrinsics (`cv2.undistortPoints`).
2. **Independent triangulation.** For LEDs seen by both cameras with good quality,
   `cv2.triangulatePoints` with the rig's projection matrices gives positions `P_rig`.
3. **Alignment.** Fit a similarity transform (Umeyama: rotation, translation,
   scale, **allowing a reflection**) from map → rig frame, using RANSAC on
   `P_map` ↔ `P_rig` pairs. Report the fitted **scale** separately, and whether
   the map is mirrored. A scale ≠ 1 means the map's overall size is
   wrong, which `lowest/highest_led_height_mm` errors can cause.
4. **Per-LED errors:**
   - LEDs seen by both: **3D error** `|T(P_map) − P_rig|`, split into X, Y, Z.
   - LEDs seen by one camera: **reprojection error** in px, converted to mm at the
     LED's depth.
   - LEDs in the map but not seen by either camera: listed (occluded from these
     two angles; optional third camera).
   - LEDs seen but **not in the map**: new data that can fill gaps.
5. **Outputs** in `projects/<proj>/validation/<date>/`:
   - `led_errors.csv`: per LED `led_index, strip, err_3d, dx, dy, dz, reproj_a_px, reproj_b_px, seen_by, map_source, map_confidence`
   - `summary.md`: the metrics against the success criteria
   - `overlay_a.png` / `overlay_b.png`: camera frame with the map's projected
     positions and arrows to the detected positions, coloured by error
   - plots: error vs `led_index` per strip; error vs map `confidence`, `n_cameras`
     and `source`; error vs distance from trunk; dz vs height
6. **Plane-sweep scoring.** For each sweep step, count lit blobs on the wrong side of
   the predicted boundary line in the edge-on camera.

### Diagnostics: error pattern → likely cause

| Pattern in results | Likely cause | Fix direction |
|---|---|---|
| Fitted scale ≠ 1, or dz grows linearly with height | Hand-entered `lowest/highest_led_height_mm`, or the min/max-pixel scaling in Ph3 | Use the calibrated camera model; drop the manual heights |
| Horizontal error grows with distance from the trunk, pointing toward or away from a camera | Orthographic assumption (F4) | Perspective triangulation in Ph4 |
| Error grows toward frame edges | Lens distortion not modelled | Undistort with the intrinsics |
| Errors from one original video's angle dominate | Wrong `camera_angle_deg` / distance for that video, or a shifted X origin | Per-video pose from PnP |
| Error vs index shows a step or plateau within a strip, or positions match LED *n ± k* better | Index offset, wrong `strip_led_counts`, or a missing/extra LED in the chain | Check strip counts and wiring; test the best-fit index shift per strip |
| Two strips look swapped | Strip ↔ pin mapping | Check `STRIP_PINS` / wiring |
| Large error mostly where `source = interpolated_*` or `cable_outlier` | Interpolation, not observation | Tighten `--max-gap`; use the validation detections as new anchors |
| Error mostly where `n_cameras = 1` | Under-determined triangulation | More angles, or fill from the validation data |

The **index-shift test** is cheap and worth automating: for each strip, find the
`k` in −5…+5 that minimises the median error between `P_map[n]` and `P_rig[n+k]`.
Any `k ≠ 0` points to a wiring or count problem, not a geometry problem.

---

## Phase 5 — Act on results

Depending on what Phase 4 shows:

1. **Patch the map.** Merge the validation triangulations into `led_positions.csv`
   (new `source = validated_stereo`) where they are good. Keep the original map
   for LEDs only the old multi-angle videos saw. A quick win that needs no
   pipeline change.
2. **Fix the pipeline** (likely, given F4). Replace the orthographic Ph3/Ph4 model
   with a calibrated perspective one: per-video intrinsics + PnP pose (bootstrapped
   from the rig or a ChArUco shot), then multi-view DLT/least-squares triangulation
   with reprojection-error outlier rejection. The existing "future enhancement"
   (cable-length regularised solve) fits on top of this.
3. **Re-validate** with the same rig positions (marked in Phase 1) and compare
   `summary.md` before and after.

---

## Implementation work list

| Item | Location | Notes |
|---|---|---|
| Fix position loading by `led_index` | `patterns/led_map.py`, `server/.../modes/animate.py`, `simulator/app.py` | **Done** |
| Simulator colour-by-index | `server/frontend/src/hooks/useSimulationStream.ts` | **Done** |
| Pipeline fixes F2–F5 | `locate/methods/parallel/`, `server/.../sender.py` | **Done** |
| `MapQA.py` | `locate/tools/` | Phase 0; no cameras |
| `CalibrateIntrinsics.py` | `locate/tools/` | ChArUco → `*_intrinsics.json` |
| `CalibrateRig.py` | `locate/tools/` | Stereo calibration + PnP cross-check → `rig.json` |
| GoPro control helper | `camrig/gopro_rig.py` (**started**) | `open_gopro` SDK: BLE connect, apply and verify the settings preset, start/stop, COHN download. Separate uv project (Python 3.12). Shutter/ISO/WB can't be set over the API, so they go in a touchscreen preset named `TREE`. |
| Validate mode (plane sweeps, strip colours, light LED *n*) | `server/.../modes/validate.py` + UI tab | Reuses sync header from parallel locate |
| Optional orchestration | server or script | One button: start cameras → run pattern → stop → record session.json |
| `ValidateMap.py` | `locate/tools/` | Reuses `methods.parallel` Ph1–Ph3 for 2D decode |
| Project layout additions | `projects/<proj>/calibration/`, `projects/<proj>/validation/<date>/` | Add to `locate/docs/project-structure.md` |

Suggested order: Phase 0 items → GoPro control helper and connection test (proves
the cameras) → intrinsics → Validate mode → rig night → analysis tooling (it
can be developed against the recorded videos afterwards).

## Open questions

1. Which project folder holds the real tree map? `projects/example` says
   "extracted from tree"; the docs refer to `parallelTree`.
2. What is the real LED-to-LED cable length?
3. Does the PC have Bluetooth (for BLE control of both GoPros)?
4. Is there room for 5–7 m camera distance at 0° and 90° around the tree? If not,
   the calibrated perspective model still works; there are just more pixels per
   LED close up and more occlusion.
5. Is a third angle wanted (DJI or Insta360 by hand at ~225°) to cover LEDs hidden
   from both GoPros?
