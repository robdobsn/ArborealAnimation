# Code Review Findings

Problems found by reading the code and re-running the locate pipeline on
`projects/example`, before any new filming. Fixed items have tests; open items
are listed with a suggested fix.

| # | Finding | Status |
|---|---|---|
| [F1](#f1) | Animate mode sent each map row's colour to the wrong LED | **Fixed** |
| [F2](#f2) | LEDs seen by one diagonal camera collapsed onto a plane through the trunk | **Fixed** |
| [F3](#f3) | Steps per cycle guessed from the video; one camera decoded with the wrong bit layout | **Fixed** |
| [F4](#f4) | Locate step durations were rounded to the server's 100 ms loop | **Fixed** |
| [F5](#f5) | Cable validation compared a strip's last LED with the next strip | **Fixed** |
| [F6](#f6) | Saving a strip LED count did not update animate mode | **Fixed** |
| [F7](#f7) | Decodes that fail parity / inverted-bit checks were kept | **Fixed** |
| [F8](#f8) | Simplified camera model (no perspective, hand-entered camera positions). **Main cause of the poor map** | **Fixed** — joint solve; left-out-camera error 172 mm → 3 mm |
| [F9](#f9) | Simulator overlay rotated 90° and 120–370 px off the LEDs | **Fixed** |
| [F11](#f10) | Web 3D view blank for find / locate / clear with no controller set | **Fixed** |
| [F10](#f10) | Smaller items | Open |

`projects/example/output/led_positions.csv` has **not** been regenerated; it is
still the map produced by the old pipeline. Re-run the pipeline to get a map with
F2, F3, F5 and F7 applied (numbers below).

## How the fixes were checked

- **Server tests** (`server/tests/`, run `uv run --with pytest pytest` in
  `server/`): 15 pass. On the previous commit the animate tests fail, with
  1452 of 1570 LEDs given the wrong colour for the example map.
- **End to end**: the real server process sending Art-Net over UDP to a fake
  Teensy on localhost, running `simple_flash` on the example map.

  | | Before | After |
  |---|---|---|
  | LEDs lit that have no map position | 357 | 0 |
  | Located LEDs left dark | 357 | 0 |
  | Points shown lit in the web 3D view | 1096 of 1096 | 1096 of 1096 |

  Before the fix the 3D view looked correct while the wire output was wrong.
- **Pipeline tests** (`locate/tests/`, run `uv run --with pytest pytest` in
  `locate/`): 11 pass; the F2, F3 and F5 tests fail on the previous commit.
- **Pipeline on real data**: Phases 1–4 re-run on the eight example videos.
  With no code changes the output is identical to the committed map (1096 rows),
  so differences below are due to the fixes.

  | Map | Rows | One-axis LEDs | LEDs on the two diagonal planes | Neighbour pairs > 500 mm apart |
  |---|---|---|---|---|
  | Committed | 1096 | 237 | 159 | 13.6 % |
  | F2 + F5 only | 1096 | 82 | 17 | 9.6 % |
  | F2 + F3 + F5 | 1107 | 63 | 13 | 8.6 % |
  | F2 + F3 + F5 + F7 (per-LED triangulation, `--no-joint-solve`) | 1028 | 60 | 11 | 6.2 % |
  | All of the above + joint solve (F8, current defaults) | 1028 | 0 | not applicable | 0 % |

  The first four rows are all noisy: median neighbour spacing about 200 mm
  against a cable limit of 170 mm. The joint solve brings it to 122 mm with 2 %
  of pairs over the limit; see F8 for the accuracy check.
- **Frontend**: `tsc -b` and `vite build` pass. ESLint reports the same three
  errors in `useSimulationStream.ts` with and without the change.

---

<a id="f1"></a>
## F1 — Animate mode ignored `led_index` (fixed)

`led_positions.csv` has one row per LED that was located, and `led_index` has
gaps. Animate mode loaded only the coordinates and sent row *k*'s colour to
physical LED *k*. In the example map 1095 of 1096 rows are not at their own
index, and the error grows along the chain (row 1095 holds LED 1566).

The web 3D view coloured points by row as well, so it showed animate mode
correctly while the tree was wrong. In find and locate modes, where the server
streams one colour per LED index, the view was wrong instead.

**Fix:**
- [patterns/led_map.py](../../patterns/led_map.py): shared loader that keeps each
  position with its LED index, and `to_dense()` to place per-row values at their
  LED indices.
- [animate.py](../../server/src/ledcontrolserver/modes/animate.py): animations
  still run on the located LEDs only; the result is scattered to LED indices
  before sending. LEDs with no position are sent black.
- [useSimulationStream.ts](../../server/frontend/src/hooks/useSimulationStream.ts):
  the view colours point *i* with frame entry `led_indices[i]`. **The frontend
  must be rebuilt** (`uv run python builduiandrun.py`) for this to take effect.
- [simulator/app.py](../../simulator/app.py): the standalone simulator's Art-Net
  output had the same bug and uses the same fix.

<a id="f2"></a>
## F2 — Single-camera LEDs on diagonal cameras collapsed onto a plane (fixed)

An LED seen by only one camera is measured along one horizontal direction; the
other component is unknown and the solver returns it as zero. Phase 4 then fills
the unknown component from neighbouring LEDs, but it decided which component was
missing by testing `x_mm == 0.0` or `y_mm == 0.0`. That is only true for cameras
at 0°/90°/180°/270°. For a camera at 45°, 135°, 225° or 315° neither coordinate
is zero, so nothing was filled and the LED stayed on a vertical plane through the
trunk.

In the committed example map 237 rows (22 %) were still one-axis, 159 of them
exactly on the two diagonal planes. Half of the example's cameras are diagonal.

**Fix** ([PostProcPh4.py](../../locate/methods/parallel/PostProcPh4.py)): the
solver now reports the direction the cameras actually measured. The fill keeps
that component and takes the perpendicular one from the neighbours, for any
camera angle. For cardinal cameras the result is the same as before.

One-axis LEDs with no fully-resolved neighbours within `--max-gap` are still left
with the unknown component at zero.

<a id="f3"></a>
## F3 — Steps per cycle guessed from the video (fixed)

Phase 1 estimated the step length from the sync header and derived the number of
steps per cycle as `round(cycle_span / step_length)`. Phase 2 derived the bit
layout from that count. A 28-step cycle only tolerates about ±1.8 % error in the
step length, and the sender's uneven steps (F4) put the estimate further out
than that.

In the example, the 225° video was decoded as 29 steps (12 bits instead of 11),
shifting every bit window:

| 225° video | Before | After |
|---|---|---|
| Steps per cycle | 29 | 28 |
| Decodes passing parity | 192 of 499 (38 %) | 420 of 503 (83 %) |
| LEDs accepted by Phase 3 | 92 | 293 |

**Fix** ([PostProcPh1.py](../../locate/methods/parallel/PostProcPh1.py)): the
step count is computed from `strip_led_counts.json` (the same formula the sender
uses). A sync-to-sync span that is not about one cycle long is skipped. Without
`strip_led_counts.json` the old auto-detection is used.

<a id="f4"></a>
## F4 — Locate step durations rounded to the server loop (fixed)

The sender loop woke every ~100 ms, and a locate step could only change on a
wake-up. Measured over UDP:

| Hold time | Before (min–max) | After (min–max) |
|---|---|---|
| 150 ms | 107–233 ms | 137–171 ms |
| 250 ms | 204–330 ms | 219–279 ms |
| 500 ms | 433–547 ms | 481–527 ms |

The decoder assumes uniform steps, so uneven steps put bit samples near step
edges. This also caused F3.

**Fix**: timed modes report when their next step is due and the loop wakes then
([sender.py](../../server/src/ledcontrolserver/sender.py),
[parallel_locate.py](../../server/src/ledcontrolserver/modes/parallel_locate.py),
[sequential_locate.py](../../server/src/ledcontrolserver/modes/sequential_locate.py)).
The remaining ±15–30 ms is Windows timer resolution. Existing recordings are not
affected; this helps new ones.

<a id="f5"></a>
## F5 — Cable validation crossed strip boundaries (fixed)

`cable_distance_validate()` searched for a successor up to `strip_end + 1`,
which is the first LED of the next strip. A strip's last LED could be judged
"close to a neighbour" because of an unrelated LED on another strip. The search
now stops at the strip's last LED.

<a id="f6"></a>
## F6 — Strip LED count not passed to animate mode (fixed)

Saving a strip count in the UI updated the find and locate settings but not
`animate.strip_counts`, which kept its start-up value until the server
restarted. Animate mode would then split LEDs across strips at the wrong
offsets. [api.py](../../server/src/ledcontrolserver/routes/api.py) now updates it.

<a id="f7"></a>
## F7 — Failed parity / inverted-bit decodes were kept (fixed)

Phase 2 kept a decode that failed its parity or inverted-bit check, only lowering
its quality score, and Phase 3 let it vote. The cause of most failures is glow
from a neighbouring LED, which repeats every cycle, so voting does not remove it.

**Evidence** (eight example videos). Each decode was compared with where the
*other* cameras' clean decodes put that LED. More than 1 m out is almost
certainly a wrong index:

| Decode | Count | Checkable | More than 1 m out |
|---|---|---|---|
| Passes both checks | 2596 | 1578 | 1 % |
| Fails parity (with or without bit conflicts) | 300 | 122 | 10 % |
| Passes parity, but has conflicting inverted bits | 312 | 113 | 16 % |

The same pattern holds in each of the eight videos (failed: 7–18 %; clean: 0–6 %).
Parity alone misses the worst group: it cannot see an even number of wrong bits,
while the inverted bits catch each low bit separately.

**Effect of each policy on the final map:**

| Policy | LEDs in map | Seen by 2+ cameras | Cable outliers | Neighbour pairs > 500 mm |
|---|---|---|---|---|
| Keep all (old behaviour) | 1107 | 754 | 100 | 8.6 % |
| Drop parity failures only | 1087 | 720 | 87 | 8.2 % |
| Drop parity failures and any bit conflict | 1028 | 677 | 66 | 6.2 % |

**Decision:** Phase 3 now drops a decode that fails parity **or** has any
conflicting inverted bit, before voting
([PostProcPh3.py](../../locate/methods/parallel/PostProcPh3.py)
`filter_decodings()`). The cost on the example is 108 LEDs (10 %), 76 of which
were seen by only one camera. The example has one cycle per video, which is the
worst case: with several cycles an LED is still located if it decodes cleanly in
any one of them. `--no-require-parity` and `--max-uncertain-bits N` restore the
old behaviour.

Still open in `PostProcPh2.py`:
- The bit threshold is 0.35 of the reference brightness; the design doc says 0.5.
- Anchor merging can fuse two nearby LEDs into one (54 of 476 anchors in the 0°
  video were built from more than one blob in a frame).
- Out-of-range indices are flagged but not dropped, and are only checked at all
  if `strip_led_counts.json` exists (Phase 3 does drop them).

<a id="f8"></a>
## F8 — Simplified camera model (fixed by the joint solve)

This was the main cause of the poor map.

[PostProcPh3.py](../../locate/methods/parallel/PostProcPh3.py)
`convert_pixels_to_mm()` and the per-LED triangulation in Phase 4 assume:

| Assumption | What the data showed |
|---|---|
| **Orthographic projection** (`x_mm = X cosθ + Y sinθ`) | The cameras were 4.3–6.4 m from a tree about 3.5 m wide, so near LEDs appear much larger than far ones. |
| **Camera angle, distance and height as entered by hand** | Solved camera angles differ from the configured ones by up to 15° (135° → 122°, 225° → 238°, 315° → 302°). Distances come out at 4.3–6.4 m against a configured 4.0 m for all eight. |
| **Scale from the min/max pixel Y of detected LEDs** | One missed or wrong end LED stretches the whole video. |
| **Horizontal origin = midpoint of detected LEDs' pixel X** | Each camera's origin moves with whichever LEDs it detected. |
| **No lens distortion model** | Still not modelled; not needed to reach the numbers below. |

**Fix:** Phase 4 now finishes with a joint solve
([JointSolve.py](../../locate/methods/parallel/JointSolve.py)) of all LED
positions and all camera poses together (bundle adjustment):

- Perspective (pinhole) cameras. Each camera's position and direction are
  solved from the data; one focal length is shared by all videos.
- The cable limit: LEDs `i` and `j` on one strip are at most
  `|i − j| × 170 mm` apart. Set per project with `max_led_spacing_mm` in
  `config.json` or `--cable-limit-mm`.
- A sighting that disagrees grossly with everything else (a wrong LED index)
  is ignored, and the LED is placed by its cable neighbours.
- Overall size cannot come from images, so it is set from the configured
  lowest and highest LED heights. Camera heights keep the tree upright.

**Check 1 — predict a camera that was left out.** For each of the eight example
videos the map was built from the other seven, and then compared with where the
left-out video saw its LEDs (the left-out camera's own pose is fitted, 7 numbers
against 150–300 LEDs):

| Map built by | Median error | 90 % within | Over 300 mm |
|---|---|---|---|
| Per-LED triangulation (before) | 172 mm | 410 mm | 21 % |
| Joint solve | 3 mm | 49 mm | 0.1 % |

Split by how many of the other cameras saw the LED: 2 mm for two or more
cameras, 32 mm for one camera (its depth comes from the cable, not from a
measurement).

**Check 2 — the cable limit, which the camera stage does not use.** With the
size set from the configured heights and before the cable limit is applied,
neighbouring LEDs seen by two or more cameras are 128 mm apart (median), 161 mm
at the 95th percentile, and 2 % are over 170 mm. Before the fix 60 % were over.

**Check 3 — handedness.** Solving with the camera angles mirrored gives ten
times the left-out error (30 mm), so the map is not mirrored relative to the
configured direction of increasing angle.

**Still to confirm on the tree:**
- Overall size. The solved camera distances (4.3–6.4 m) and the configured
  one (4.0 m) cannot both be right alongside the configured LED heights
  (100–4000 mm). The 170 mm cable limit agrees with the heights.
- LEDs seen by one camera (349 of 1028 on the example, which has one flash
  cycle per video) are the weak part of the map.
- The solved focal length is the same for every video to within 0.5 % when
  left free per video, which is what one phone at one zoom should give.

The solved camera poses are written to `intermediate/ph4_cameras.json`.
`--no-joint-solve` gives the previous per-LED result.

<a id="f9"></a>
## F9 — Simulator overlay did not land on the LEDs (fixed)

Two problems in the standalone simulator (`simulator/app.py`):

1. **Quarter-turn.** Phase 4 treats a camera at angle θ as measuring the
   horizontal direction `(cosθ, sinθ)`. `locate/common/camera.py` placed that
   camera *on* the bearing θ, where it measures the perpendicular direction, so
   the overlay drew the tree rotated 90°.
2. **Guessed camera.** The overlay used a pinhole camera built from the
   hand-measured distance and height and an assumed 60° field of view. Even with
   the rotation fixed this left the LEDs 120–310 px out.

**Fix:**
- [camera.py](../../locate/common/camera.py) now places the camera at bearing
  θ − 90°, matching the map.
- The simulator fits each video's view from the LEDs that were decoded in that
  video (the Phase 3 file next to the Phase 1 CSV), using the same linear model
  the map was built with. It falls back to the pinhole camera if that file is
  missing.

Median distance between the drawn LED and its decoded position, 1440×1920 frame:

| | Per video |
|---|---|
| Before | 190–373 px |
| Rotation fixed only | 124–313 px |
| Fitted view | 21–35 px |

Checked by running the simulator's own `main()` on the example (window calls
captured) and by drawing its overlay on an all-LEDs-on frame.

`locate/tools/PostProcPh4.py` (the older sequential tool) also uses `camera.py`.
It derives LED bearings from the same camera position, so it stays consistent
with the simulator, but maps it produced before this change will now be drawn a
quarter-turn round.

The map's axes are still arbitrary relative to the real world: do not assume
which axis a "0°" camera sees, and the map may be mirrored if angles were
measured in the opposite sense. The validation plan's alignment step handles both.

<a id="f10"></a>
## F10 — Smaller items (open)

- **Fixed (F11):** with no Teensy address set, the web 3D view only updated in
  animate mode. Find, locate and clear modes now show too, and a find count
  longer than the strip no longer spills into the next strip in the view.
- **3D view positions** come from the project's default map, while animate mode
  can be pointed at another file through `led_positions_path`.
- **Locate packets are sent once per step.** Round-robin refresh only runs when
  a frame is generated, so a dropped packet leaves up to 170 LEDs showing the
  previous bit for the whole step.
- **Firmware**: a full 170-LED packet on a strip's sixth universe writes into the
  first 20 LEDs of the next strip (`LEDController::applyUniverse` checks only the
  total LED count). The server never sends more than 150 LEDs there except in
  clear mode, where everything is black, so it is harmless today.
- **Pipeline output on Windows**: redirecting a phase's output to a file fails
  with `UnicodeEncodeError` (it prints "→"). Set `PYTHONIOENCODING=utf-8`.
- `config.yaml`'s `phase1.processing_scale` is not read by the parallel
  pipeline; Phase 1 uses 0.25 and Phase 2 0.5 from constants.
- `cable_outlier` rows are already repositioned between their neighbours, so
  consumers should keep them. (An earlier version of this document said to drop
  them; that was wrong.)
- Universe layout matches between server and firmware (6 universes per strip,
  strip *n* starts at universe `6n`).
