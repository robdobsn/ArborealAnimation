# Parallel LED Identification Using Binary Code Sequences

## Problem Statement

The original locate system identifies LEDs by flashing them **one at a time** in sequence. For a tree with $N$ LEDs, this requires at least $N$ time periods (plus sync overhead) per scan cycle. With a typical base period of ~150ms and a few thousand LEDs, a single cycle takes:

$$T_{\text{current}} = (6 + \lceil N/10 \rceil \times 12) \times 0.15\text{s} \approx 6\text{ minutes}$$

Multiple cycles are needed for robustness, and cameras at different angles each need the full sequence, so a real scanning session easily takes 30-60 minutes. During this time the camera must remain perfectly stationary on a tripod.

**Goal**: Identify all LED positions in **dramatically fewer frames** by lighting multiple LEDs simultaneously using coded patterns, reducing total scan time by 10-100x. The solution must be robust to arbitrary start times — the user should be able to start the LED sequence and video recording in any order, at any time, and the system must just work.

## Physical Setup Assumptions

- **LED count**: Configurable. A typical tree might have 1-5 strips of up to ~1000 LEDs each, for a total $N$ from a few hundred to several thousand. The binary encoding scheme scales automatically: $\lceil \log_2 N \rceil$ bits are needed, so 1000 LEDs needs 10 bits, 2000 needs 11, 5000 needs 13.
- **LED control**: ART-NET protocol over UDP to a Teensy 4.1 with Ethernet. ART-NET sends RGB values for all LEDs in a single UDP packet, so updating all LEDs is effectively instantaneous (sub-millisecond). There is no sequential communication bottleneck.
- **ART-NET universes**: Each universe supports 170 RGB LEDs (512 DMX channels). $N$ LEDs requires $\lceil N/170 \rceil$ universes (e.g. 6 for 1000 LEDs, 12 for 2000, 30 for 5000). All universes can be updated simultaneously.
- **Camera frame rate**: 25-100 fps. Many phones and action cameras do 60 fps; some older or cheaper cameras only do 25 or 30 fps. The camera frame rate is the true limiting factor on temporal resolution, and the LED step rate must be chosen to suit the slowest camera in use.
- **Camera resolution**: 1080p or 1440p typical
- **LED appearance**: Each LED appears as a bright blob of ~5-20 pixels diameter in the video frame. Many LEDs may overlap or be very close together from certain viewing angles.
- **Background**: Outdoor night-time. LEDs are clearly visible against a dark background when lit.
- **Operational constraint**: The LED sequence and camera recording are started independently. There is no hardware sync. The user may start recording before, during, or after the LED sequence begins. The system must handle all cases.

## Approach Comparison

### Approach 1: Pseudo-Random Binary Sequences (PRBS / m-sequences)

**Concept**: Assign each LED a unique binary code. At each time step, each LED is either ON (white) or OFF (black) according to its code. After enough steps, each LED has shown a unique temporal signature.

**How it works**:
- Use a maximum-length sequence (m-sequence) of length $L = 2^m - 1$ where $L \geq N$ (the number of LEDs)
- Each LED $i$ gets a code: the m-sequence cyclically shifted by $i$ positions
- At time step $t$, LED $i$ displays bit $t$ of its shifted code
- After $L$ time steps, every LED has displayed the full m-sequence (shifted)
- The cross-correlation between any two different cyclic shifts of an m-sequence is $-1/L$, meaning very low mutual interference

**Pros**:
- Well-established mathematical framework with guaranteed uniqueness
- Excellent auto-correlation properties (sharp peak, low sidelobes)
- After $L$ steps, every pair of LEDs is perfectly distinguishable in theory

**Cons**:
- Requires $L \geq N$ steps for full identification — for $N$ LEDs, $L = 2^{\lceil \log_2 N \rceil} - 1$ steps, which is basically the same as the current approach in total frames
- Doesn't exploit the fact that many LEDs are spatially separated and can be identified with far fewer bits
- Binary ON/OFF throws away information (each LED is either fully bright or fully off)

### Approach 2: Short Unique Binary Codes (sliding window of a PRBS)

**Concept**: Give each LED a unique binary code of length $K$ (e.g. 20 bits), where the code flows across LEDs like a sliding window of a PRBS.

**How it works**:
- Generate a PRBS of length $\geq N + K$ 
- LED $i$ at time $t$ shows bit $(i + t) \bmod L$ of the PRBS
- After $K$ frames, each LED has displayed a $K$-bit subsequence
- If $K$ is large enough that all $N$-bit windows of the PRBS are unique (guaranteed for $K \geq m$ where $L = 2^m - 1$), each LED is individually identifiable

**Pros**:
- Only $K$ frames needed (e.g. $K = \lceil \log_2 N \rceil + 1$ — around 11-14 for typical LED counts)
- Very fast: 12 frames = 0.2-0.5 seconds depending on camera frame rate
- Mathematically elegant

**Cons**:
- **The spatial confusion problem**: In any single frame, hundreds of LEDs are lit simultaneously. From the camera's perspective, each lit LED is a small bright blob. Between frames, LEDs turn on and off. The fundamental challenge is: **how do you track which blob in frame $t$ corresponds to which blob in frame $t+1$?** LEDs that are spatially close together (or overlapping from the camera angle) create ambiguity.
- Assumes perfect blob tracking across frames, which is the hard problem this approach needs to solve.

### Approach 3: Gray Code / Binary Spatial Division

**Concept**: Instead of unique codes per LED, use binary patterns that divide the LED population into halves repeatedly, like a binary search.

**How it works**:
- Step 1: Light the first half of all LEDs (indices 0 to N/2-1). Record.
- Step 2: Light the second quarter and fourth quarter (bit 1 of binary index). Record.
- Step $k$: Light LEDs where bit $k-1$ of their index is 1. Record.
- After $\lceil \log_2 N \rceil$ steps, each LED has a unique binary signature corresponding to its index.

**Pros**:
- Only $\lceil \log_2 N \rceil$ frames needed: e.g. **10 frames** for 1000 LEDs, **13 frames** for 5000
- Very simple to implement on the LED controller
- Each LED's code IS its binary index — no lookup table needed
- Naturally handles the spatial tracking problem (see below)

**Cons**:
- Each frame has ~50% of LEDs lit, creating a very busy image
- Requires robust blob detection and frame-to-frame correspondence
- Doesn't naturally handle overlapping LEDs

### Approach 4: Hybrid Binary Encoding with Continuous Looping (Recommended)

This is the approach we recommend. It combines the efficiency of binary coding with robust sync detection and continuous looping for maximum reliability. The LED controller runs the sequence forever; the camera records whenever it likes; the post-processing finds and uses all complete cycles.

## Recommended Approach: Continuously-Looping Binary Encoding

### Design Principles

1. **The LED sequence runs forever in a loop.** The Teensy starts the pattern and repeats it indefinitely until manually stopped. There is no "start trigger" to coordinate.
2. **Each cycle is self-contained.** Every cycle starts with a distinctive sync header that can be unambiguously detected in the video, regardless of what came before.
3. **The video processing finds all complete cycles automatically.** It scans the brightness timeline for sync headers, discards any partial cycle at the start or end, and uses all complete cycles for voting.
4. **Redundancy through repetition.** Each cycle takes a few seconds. In 2-3 minutes of recording you get 15-45 complete cycles (depending on step rate). Cross-cycle majority voting makes single-cycle errors irrelevant.
5. **Each cycle includes built-in error detection.** Parity bits and inverted-bit-encoding frames allow per-cycle error detection without needing cross-cycle comparison.

### Cycle Structure

Each cycle consists of four phases. Let $B = \lceil \log_2 N \rceil$ (`NUM_BITS`) and $R$ = `NUM_INVERTED` (default 7, or $\min(7, B)$). The total steps per cycle is $6 + B + R + 4 = B + R + 10$.

| NUM_LEDS | NUM_BITS ($B$) | NUM_INVERTED ($R$) | Steps per cycle | Example at 150ms/step |
|----------|---------------|-------------------|----------------|----------------------|
| 500 | 9 | 7 | 26 | 3.9s |
| 1000 | 10 | 7 | 27 | 4.1s |
| 2000 | 11 | 7 | 28 | 4.2s |
| 3000 | 12 | 7 | 29 | 4.4s |
| 5000 | 13 | 7 | 30 | 4.5s |

The diagrams below use $B = 11$ (2000 LEDs) as a concrete example, but the structure generalises to any $B$.

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ SYNC+ANCHOR │ BINARY ENCODING     │ INVERTED ENCODING  │ CHECK+GUARD       │
│ (6 steps)   │ (B steps)           │ (R steps)          │ (4 steps)         │
│ ON OFF      │ Bit0..Bit(B-1)      │ ~Bit0..~Bit(R-1)   │ Parity ON OFF OFF │
│ ON OFF      │                     │                    │                   │
│ ON OFF      │                     │                    │                   │
└──────────────────────────────────────────────────────────────────────────────┘
```

#### Phase S+A — Sync Header and Anchor Detection (6 steps)

```
Step  0: ALL ON
Step  1: ALL OFF
Step  2: ALL ON
Step  3: ALL OFF
Step  4: ALL ON
Step  5: ALL OFF
```

**Purpose**: This 6-step block of three ON/OFF pairs serves dual purpose:

1. **Sync detection**: Creates an unmistakable signature in the brightness timeline — three alternating bursts at full brightness followed by darkness. Since binary encoding frames always have roughly 50% of LEDs lit (never all-on or all-off), the sync block's full-amplitude oscillations are trivially distinguishable from the encoding region.

2. **Anchor extraction**: The three ALL-ON frames (steps 0, 2, 4) provide three independent measurements of all visible LED blob positions. The three ALL-OFF frames (steps 1, 3, 5) provide three background references. Averaging three ON-frame detections gives excellent sub-pixel centroid accuracy.

**Why 3 ON/OFF pairs?** A single pair could be confused with noise. Two pairs are borderline. Three pairs create an unmistakable signature — the video processing looks for three consecutive full-amplitude oscillations at the step rate, which never occurs in the encoding region.

#### Phase B — Binary Encoding ($B$ steps, where $B = \lceil \log_2 N \rceil$)

```
Step  6:        Bit 0      — LED i is ON if (i >> 0) & 1 == 1
Step  7:        Bit 1      — LED i is ON if (i >> 1) & 1 == 1
  ...           ...          ...
Step  6+(B-1):  Bit (B-1)  — LED i is ON if (i >> (B-1)) & 1 == 1
```

For example, with 1000 LEDs: $B = 10$, steps 6-15 (10 steps). With 5000 LEDs: $B = 13$, steps 6-18 (13 steps).

$B$ bits → $2^B$ unique codes, which is always $\geq N$ by construction.

In each step, roughly 50% of LEDs are ON. The total brightness of a binary-encoding frame is approximately half the ALL-ON brightness, which is what makes the sync header distinguishable.

#### Phase R — Redundant/Inverted Encoding ($R$ steps, default $R = \min(7, B)$)

```
Step  6+B:      ~Bit 0  — LED i is ON if NOT ((i >> 0) & 1)   (inverted bit 0)
Step  6+B+1:    ~Bit 1  — LED i is ON if NOT ((i >> 1) & 1)   (inverted bit 1)
  ...           ...       ...
Step  6+B+R-1:  ~Bit R-1 — LED i is ON if NOT ((i >> (R-1)) & 1)
```

**Purpose**: Provide redundancy for the lower $R$ bits — the bits most likely to have errors. The inverted patterns give an independent second reading of each bit:

- If Bit $k$ reads 1 **and** ~Bit $k$ reads 0 → confident the bit is 1
- If Bit $k$ reads 0 **and** ~Bit $k$ reads 1 → confident the bit is 0
- If Bit $k$ reads 1 **and** ~Bit $k$ reads 1 → **conflict!** Anchor is contaminated by a neighbour. Flag as uncertain.
- If Bit $k$ reads 0 **and** ~Bit $k$ reads 0 → **conflict!** Same — flag as uncertain.

**Why only 7 inverted bits and not all $B$?** The lower bits create finer-grained spatial divisions (bit 0 = a checkerboard of alternating LEDs, bit 1 = pairs, etc.) which are most susceptible to neighbour-overlap contamination. The higher bits divide LEDs into large groups (128, 256, 512, ... LEDs per group) creating coarser ON/OFF regions with much lower misread probability. Inverting the 7 most error-prone bits doubles the redundancy where it's needed most, while keeping the cycle short. (If $B < 7$, set $R = B$ to invert all bits.)

**Total steps so far: $6 + B + R$.**

#### Phase C — Check and Guard (4 steps)

```
Step 6+B+R:   Parity  — LED i is ON if popcount(i) is odd
Step 6+B+R+1: ALL ON  — end-of-cycle marker + anchor verification
Step 6+B+R+2: ALL OFF — background verification
Step 6+B+R+3: ALL OFF — guard period (ensures dark gap before next cycle)
```

**Parity frame** (step 24): An independent error check. For each anchor, the parity bit should match `popcount(decoded_index) % 2`. If it doesn't, the decoded index for this anchor in this cycle is flagged as unreliable.

**End marker** (step 25-26): Verifies that anchor positions haven't shifted during the cycle (i.e. camera didn't move). Also provides one more anchor measurement for centroid averaging.

**Guard period** (step 27): An extra ALL-OFF step ensures there is always a **double-dark gap** between the end of one cycle and the start of the next. This creates a distinctive brightness valley that cleanly separates consecutive cycles, making sync detection unambiguous.

**Total per cycle: $B + R + 10$ steps** (e.g. 28 for $B=11, R=7$).

### Complete Cycle Diagram (example: $B=11$, $R=7$, 28 steps)

```
Step: 0  1  2  3  4  5  6  7  8  9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27
      ON OF ON OF ON OF B0 B1 B2 B3 B4 B5 B6 B7 B8 B9 BA I0 I1 I2 I3 I4 I5 I6 Pa ON OF OF
      ╰────────────────╯╰──────────────────────────────╯╰───────────────────╯╰──╯╰────────╯
       Sync + Anchor        Binary encoding (B bits)     Inverted (R bits) Parity End+Guard
```

**Brightness profile** (what the camera sees as aggregate brightness):
```
Brightness
  100% ████    ████    ████                                                    ████
   50%                       ▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓
    0%      ████    ████    ████                                                    ████████
       0  1  2  3  4  5  6  7  ...                      ...                  24 25 26 27
       ╰── Sync+Anchor ────╯╰── ~50% brightness encoding region ───────────╯╰─ End+Guard ╯
```

The sync+anchor block creates a distinctive **three-peaked** brightness pattern (100% → 0%, three times) followed by a sustained ~50% region (encoding frames). The guard ensures two dark steps before the next sync. This is trivially distinguishable from encoding frames.

### Continuous Looping and Cycle Boundaries

The LED controller runs the $S$-step cycle in an infinite loop:

```
... [Cycle N-1] [Cycle N] [Cycle N+1] [Cycle N+2] ...
```

The transition between consecutive cycles:

```
... Step24(Parity) Step25(ON) Step26(OFF) Step27(OFF) │ Step0(ON) Step1(OFF) Step2(ON) ...
                                                       ↑
                                                 Cycle boundary
```

The brightness around the boundary looks like:

```
... ~50% ~50% 100% 0% 0% | 100% 0% 100% 0% 100% 0% ~50% ~50% ...
    ╰encoding╯ ╰end╯╰guard╯ ╰────── next sync+anchor ──────╯ ╰encoding╯
```

The **double-dark gap** (step 26 + step 27 = two consecutive ALL-OFF) followed by the sync header's alternating ON-OFF pattern creates an unambiguous cycle boundary. The sync detection algorithm simply looks for:

1. A region where brightness drops to ~0% for at least 2 consecutive steps
2. Followed immediately by 3 full-amplitude ON-OFF oscillations
3. Followed by a transition to ~50% brightness (encoding region)

**No matter when recording starts**, the first complete cycle boundary will be found, and all subsequent complete cycles will be used.

### Timing: LED Step Rate

The LED controller holds each step for a configurable fixed duration (`holdTimeMs`). The camera captures at its own independent frame rate. These are **not synchronised**. The video processing software **auto-detects the step rate** from the sync pattern, so the only requirement is that the user chooses a hold time that provides enough camera frames per step for reliable decoding.

#### The Key Constraint

Each LED step must span enough camera frames to get at least **3 clean frames** (after discarding transition edges). Since the processing discards the first and last 20% of each step's frames, approximately 60% of the frames are usable. Therefore:

$$\text{holdTimeMs} \geq \frac{5}{\text{fps}} \times 1000$$

In practice, targeting **5-10 camera frames per step** provides a good balance between robustness and speed.

#### Recommended Hold Times

| Camera FPS | Min holdTimeMs | Recommended holdTimeMs | Frames/step | Clean frames/step |
|------------|----------------|----------------------|-------------|-------------------|
| 25 | 200 | 300 | 7.5 | ~4 |
| 30 | 167 | 250 | 7.5 | ~4 |
| 50 | 100 | 150 | 7.5 | ~4 |
| 60 | 83 | 150 | 9 | ~5 |
| 100 | 50 | 100 | 10 | ~6 |

Cycle duration = $S \times \text{holdTimeMs}$ where $S$ = total steps (see [Cycle Structure](#cycle-structure)). For typical setups ($S \approx 27$-$30$), a cycle at 150ms/step takes 4-5 seconds.

The user sets `holdTimeMs` on the Teensy to suit their camera. The video processing does **not** need to be told this value — it measures it automatically from the sync patterns (see [Clock Recovery](#clock-recovery-auto-detecting-the-step-rate)).

#### Guidelines

- **If unsure, use 300ms.** This works with any camera down to 17fps and still completes a cycle in 8.4 seconds, giving ~14 cycles per 2-minute recording — more than enough for reliable voting.
- **For 60fps cameras, 150ms is a good default.** Each step gets ~9 frames, which is very comfortable.
- **For 25fps cameras, use 300ms or higher.** At 250ms you get ~6 frames per step, which works but leaves less margin. 300ms gives ~7.5 frames — safer.
- **Don't go below the minimum.** Fewer than ~3 clean frames per step means the transition-edge artefacts can corrupt readings.
- **Going higher is always safe** — it just slows down the cycle. At 500ms/step, a cycle takes 14 seconds but is extremely robust.

### Comparison With Current Approach

| Metric | Current Sequential | Binary Encoding (Looping) |
|--------|-------------------|---------------------------|
| Steps per cycle | ~$N \times 12$ (current) | $B + R + 10$ (e.g. 27-30) |
| Time per cycle | ~60 min (at 150ms/step) | 4-8 seconds (depends on holdTimeMs) |
| Cycles in 5 minutes | <1 | 37-75 (depends on holdTimeMs) |
| Start-time coordination | Must sync LED start with recording | None — start anything first |
| Partial recording handling | Requires complete cycle | Uses complete cycles only, discards partials |
| **Speedup (steps)** | — | **~850x** |
| LEDs lit per frame | 1 | ~50% of total |
| Blob tracking needed | No (one LED at a time) | No (anchor-based sampling) |
| Error detection per cycle | None | Inverted bits + parity |
| Error correction | Multi-cycle voting only | Inverted bits per-cycle + cross-cycle voting |

## LED Controller Implementation (ART-NET / Teensy)

### Firmware Logic

The Teensy firmware loops through a fixed sequence of LED states, sending ART-NET packets at a constant rate. No external triggers, no coordination, no communication with the camera system. Just set it running and walk away.

```cpp
const int HOLD_TIME_MS = 150;  // Time per step (ms) — adjust to suit camera fps
                               // 300 for 25fps, 250 for 30fps, 150 for 50-60fps
const int NUM_LEDS = 1000;     // Total LEDs across all strips — set to match your setup
const int NUM_BITS = 10;       // ceil(log2(NUM_LEDS)) — 10 for ≤1024, 11 for ≤2048, etc.
const int NUM_INVERTED = 7;    // Redundant inverted bits for lower bits (min(7, NUM_BITS))

void loop() {
    // Runs forever — each call is one complete (NUM_BITS + NUM_INVERTED + 10)-step cycle
    runBinaryScanCycle();
}

void runBinaryScanCycle() {
    // ── Phase S+A: Sync header + Anchor detection (6 steps) ──
    for (int pair = 0; pair < 3; pair++) {
        setAllLeds(WHITE); sendArtNet(); delay(HOLD_TIME_MS);
        setAllLeds(BLACK); sendArtNet(); delay(HOLD_TIME_MS);
    }
    
    // ── Phase B: Binary encoding (NUM_BITS steps) ──
    for (int bit = 0; bit < NUM_BITS; bit++) {
        for (int i = 0; i < NUM_LEDS; i++) {
            setLed(i, ((i >> bit) & 1) ? WHITE : BLACK);
        }
        sendArtNet();
        delay(HOLD_TIME_MS);
    }
    
    // ── Phase R: Inverted encoding (7 steps) ──
    for (int bit = 0; bit < NUM_INVERTED; bit++) {
        for (int i = 0; i < NUM_LEDS; i++) {
            setLed(i, ((i >> bit) & 1) ? BLACK : WHITE);  // INVERTED
        }
        sendArtNet();
        delay(HOLD_TIME_MS);
    }
    
    // ── Phase C: Parity (1 step) ──
    for (int i = 0; i < NUM_LEDS; i++) {
        setLed(i, (__builtin_popcount(i) & 1) ? WHITE : BLACK);
    }
    sendArtNet();
    delay(HOLD_TIME_MS);
    
    // ── Phase C: End marker + Guard (3 steps) ──
    setAllLeds(WHITE); sendArtNet(); delay(HOLD_TIME_MS);  // End ON
    setAllLeds(BLACK); sendArtNet(); delay(HOLD_TIME_MS);  // End OFF
    setAllLeds(BLACK); sendArtNet(); delay(HOLD_TIME_MS);  // Guard OFF
}
```

### Configuration Parameters

The only values that must match between the LED controller and video processing:

| Parameter | Value | Notes |
|-----------|-------|-------|
| `NUM_LEDS` | e.g. 1000 | Total LEDs across all strips. Determines `NUM_BITS`. Processing must know this. |
| `NUM_BITS` | `ceil(log2(NUM_LEDS))` | 10 for ≤1024, 11 for ≤2048, 12 for ≤4096, 13 for ≤8192. |
| `NUM_INVERTED` | 7 | How many inverted-bit steps. Affects cycle length. |
| `HOLD_TIME_MS` | 150-300 | User-chosen to suit camera fps. **Not needed by the video processing** — auto-detected. |

These can be burned into Teensy firmware as constants. The video processing auto-detects `HOLD_TIME_MS` from the sync pattern spacing (see [Clock Recovery](#clock-recovery-auto-detecting-the-step-rate)), so only `NUM_LEDS` and `NUM_INVERTED` need to be configured on both sides.

## Video Processing Algorithm

### Overview

```
Video file → Brightness timeline → Sync detection → Cycle segmentation
                                                           ↓
                                               For each complete cycle:
                                                  Step alignment
                                                  Anchor extraction
                                                  Binary decoding
                                                  Error checking
                                                           ↓
                                               Cross-cycle voting
                                                           ↓
                                            LED position map (CSV)
                                                           ↓
                                          PostProcPh4 triangulation
                                                   (existing)
```

### Stage 1: Brightness Timeline

For each video frame:
1. Apply the mask polygon (existing code from PostProcPh1).
2. Compute aggregate brightness: count of bright pixels in the masked region (equivalent to existing `nonzeros` column).
3. Store as a 1D time series: `brightness[frame_number]`.

This is essentially what PostProcPh1 already does.

### Stage 2: Sync Detection and Cycle Segmentation

Scan the brightness timeline to find sync headers.

**Detection algorithm:**

1. **Compute brightness thresholds**:
   - `high_thresh` = 75% of maximum brightness in the video
   - `low_thresh` = 25% of maximum brightness

2. **Classify each frame** as HIGH (above `high_thresh`), LOW (below `low_thresh`), or MID.

3. **Find the double-dark gap + sync pattern**:
   Look for sequences matching: `LOW LOW+ HIGH LOW HIGH LOW HIGH LOW` — that is, two or more consecutive LOW frames (the guard+end) followed by three HIGH-LOW alternations (the sync header). The actual number of camera frames per block depends on the (unknown) step rate and camera fps, but the algorithm doesn't need to know either value in advance — it searches for the **pattern shape** (alternating full-brightness / zero-brightness blocks of roughly equal duration).

4. **Validate candidates**:
   - All HIGH blocks should have similar brightness (within 20% of each other) — this confirms they're ALL-ON frames, not encoding frames.
   - All LOW blocks should be near zero.
   - The region following the sync should transition to MID brightness (~40-60% of HIGH).
   - Consecutive sync headers should be spaced $B + R + 10$ steps apart in time (e.g. ~27-30 steps).

5. **Establish cycle boundaries**: Each validated sync header marks the start of a cycle. The cycle extends from one sync header to the next.

**Robustness to arbitrary start time**: The algorithm simply scans the entire video. If recording started mid-cycle, the first partial cycle won't have a preceding sync header and is automatically excluded. If recording stops mid-cycle, the last partial cycle won't have a following sync header and is excluded. Only cycles bounded by two sync headers are used.

### Stage 3: Step Alignment

Within each cycle, map camera frames to LED steps. Since the cycle has $S = B + R + 10$ steps and we know the camera frame positions of consecutive sync headers:

1. **Compute step duration**: `step_frames = (next_sync_start - this_sync_start) / S`
2. **For each step $s$ (0-27)**: the camera frame range is `[sync_start + s * step_frames, sync_start + (s+1) * step_frames)`
3. **Select clean frames**: Discard the first and last 20% of each step's frame range (transition edges). Use the middle 60% as clean frames.
4. **Compute per-step data**: For each clean frame, extract brightness at each anchor position. Take the median across clean frames for robustness.

This auto-calibrates timing per-cycle, handling:
- **Clock drift**: Different camera and LED clock rates
- **Variable frame rates**: Cameras at 59.94fps instead of exactly 60fps
- **Jitter**: Frame-to-frame timing variations
- **Unknown step rate**: The user can set `holdTimeMs` to any value on the Teensy and the processing will adapt automatically

### Clock Recovery: Auto-Detecting the Step Rate

The video processing never needs to be told `holdTimeMs`. It measures it directly from the video:

**Algorithm:**

1. **From the first detected sync header**, measure the duration (in camera frames) of the 6-step sync+anchor block. The sync block consists of 3 ON/OFF pairs = 6 steps. By measuring the frame span from the start of the first ON block to the end of the third OFF block:

   $$\text{step\_frames\_estimate} = \frac{\text{sync\_block\_span\_frames}}{6}$$

2. **From consecutive sync headers**, measure the cycle-to-cycle spacing:

   $$\text{step\_frames\_refined} = \frac{\text{sync}_{n+1} - \text{sync}_{n}}{S}$$

   where $S = B + R + 10$ is the total steps per cycle. Average across all detected cycle pairs for a robust estimate.

3. **Refine using the sync block's internal structure**: Within the sync block, the transitions between ON→OFF and OFF→ON create sharp brightness edges. The spacing between consecutive edges gives a direct, high-precision measurement of `step_frames`. With 6 transitions in the sync block, this provides 5 independent measurements per cycle.

4. **Per-cycle calibration**: For maximum accuracy, each cycle uses its own `step_frames` computed from its bounding sync headers. This handles gradual clock drift over long recordings.

**What this means for the user**: Set whatever `holdTimeMs` works for your camera on the Teensy, start the pattern, start recording, and stop when done. The software figures out the rest.

**Edge case — very first and last cycles**: The first cycle in a recording may lack a preceding sync header and is discarded. The last may lack a following one. This is fine — even a 30-second recording at the slowest settings yields several complete cycles.

### Stage 4: Anchor Detection and Binary Decoding

**Step 4a — Extract anchors from sync+anchor block:**

Using the ALL-ON frames (steps 0, 2, 4):
1. For each ALL-ON frame, detect bright blobs using thresholding + connected components (existing PostProcPh1 approach).
2. Compute centroid for each blob using image moments.
3. Merge detections across the three ON frames: blobs within a few pixels of each other are the same LED. Average their centroids.
4. Subtract the background (average of ALL-OFF frames at steps 1, 3, 5) to measure per-anchor baseline brightness.
5. Store the **anchor list**: `anchors = [(x₁, y₁, brightness₁), ..., (xᵥ, yᵥ, brightnessᵥ)]`

**Step 4b — Sample bits at anchor positions:**

For each encoding step (steps $6$ to $6+B-1$ for direct bits, steps $6+B$ to $6+B+R-1$ for inverted bits):
1. Compute the median brightness at each anchor position across the clean frames for that step.
2. Compare to threshold: `bit = 1 if brightness > 0.5 * anchor_all_on_brightness, else 0`
3. Record a **confidence score**: `conf = abs(brightness / anchor_all_on_brightness - 0.5) * 2`. A brightness of 90% or 5% → conf ≈ 0.8-1.0. A brightness near 50% → conf ≈ 0 (uncertain, likely contaminated).

**Step 4c — Decode LED index:**

For each anchor $j$:
1. Assemble $B$-bit code: `index = bits[0] | (bits[1]<<1) | ... | (bits[B-1]<<(B-1))`
2. Assemble $R$-bit inverted code: `inv = inv_bits[0] | (inv_bits[1]<<1) | ... | (inv_bits[R-1]<<(R-1))`
3. **Inverted-bit check**: For bits $0$ to $R-1$, verify `bits[k] != inv_bits[k]`. If they agree → flag bit $k$ as **uncertain**.
4. **Parity check**: Verify `popcount(index) % 2 == parity_bit`. Mismatch → flag as **error detected**.
5. **Range check**: Verify `0 <= index < NUM_LEDS`. Out of range → discard.
6. **Per-cycle quality**: Combine bit confidences and check results into an overall score.

**Step 4d — End-marker verification:**

Using the ALL-ON frame at step $6+B+R+1$: verify each anchor's brightness is consistent with the initial frames. If not, the camera may have moved — discard this cycle.

### Stage 5: Cross-Cycle Voting

With typically 30-70 complete cycles from a recording:

1. **Group by spatial position**: Across all cycles, cluster anchor centroids within a few pixels of each other. Each cluster = one physical LED.

2. **Vote on LED index**: For each cluster, collect decoded indices from all cycles. Take the **majority vote**.

3. **Compute quality metrics**:
   - **Agreement ratio**: fraction of cycles giving the majority index. 100% = perfectly consistent.
   - **Mean confidence**: average per-cycle confidence.
   - **Centroid precision**: standard deviation of centroid positions across cycles (should be sub-pixel).
   - **Parity error rate**: fraction of cycles where parity check failed.

4. **Quality thresholds**:
   - Agreement ratio > 80% → **good** — use this LED.
   - Agreement ratio 50-80% → **marginal** — flag for review. May be resolved from other camera angles.
   - Agreement ratio < 50% → **bad** — discard. Persistent overlap or other issue.

5. **Output**: For each accepted cluster: `(led_index, pixel_x, pixel_y, quality_metrics)`.

### Output Format

CSV with columns compatible with the existing PostProcPh4 pipeline:

| Column | Description |
|--------|-------------|
| `led_index` | Decoded LED number (0 to NUM_LEDS-1) |
| `pixel_x`, `pixel_y` | Best centroid in original video pixels |
| `x_mm`, `y_mm` | Position in millimetres (tree coordinate system) |
| `quality` | Overall quality score (0-1) |
| `cycles_agree` | Number of cycles agreeing on this index |
| `cycles_total` | Total cycles this anchor appeared in |
| `mean_confidence` | Average per-cycle decoding confidence |
| `parity_errors` | Number of cycles where parity failed |
| `uncertain_bits` | Number of bits flagged uncertain (inverted-bit check) |

## Dealing with Close/Overlapping LEDs

### How overlap causes errors

Consider LED 42 (binary: `...101010`) and LED 43 (binary: `...101011`). They differ only in bit 0. If they overlap on camera:

- **Bit 0 frame**: LED 42 OFF, LED 43 ON → merged blob is half-bright → near threshold → may misread.
- **All other bit frames**: Same value for both → merged blob gives correct reading.

### How redundancy catches this

1. **Inverted bit 0**: LED 42 ON (inverted 0=1), LED 43 OFF (inverted 1=0) → again half-bright → the inconsistency between direct and inverted readings flags bit 0 as uncertain.
2. **Parity**: If bit 0 misread, parity fails → flags entire index as suspect.
3. **Confidence scoring**: Bits near 50% brightness get low confidence scores → overall quality drops → anchor flagged for exclusion.
4. **Cross-cycle voting**: Overlap errors are consistent (LEDs don't move), but quality metrics ensure they're excluded rather than silently accepted.
5. **Multi-camera resolution**: From a different camera angle, LEDs 42 and 43 are separated and decode correctly. PostProcPh4 needs only 2-3 valid cameras per LED.

### Gray Code Enhancement

Using Gray code instead of natural binary means adjacent indices differ by exactly one bit:

```
LED    Binary      Gray Code
0      00000000    00000000
1      00000001    00000001
2      00000010    00000011
3      00000011    00000010
4      00000100    00000110
...
```

**Benefit**: Adjacent LEDs that overlap produce at most 1 uncertain bit, making errors maximally detectable. The controller computes `gray = index ^ (index >> 1)` and the decoder converts back.

## Handling Blob Correspondence Without Tracking

The critical insight that makes this approach work: **we don't need frame-to-frame blob tracking**.

1. **Phase S+A** establishes anchor positions from ALL-ON frames. Every visible LED is detected because **all** LEDs are on.
2. **Phase B and R** simply sample brightness at those fixed positions. The camera is on a tripod. LEDs are physically fixed to the tree. Positions don't change.
3. **No association problem**: We never need to match blobs across frames. We just read brightness at predetermined positions.

This is why direct binary encoding is superior to PRBS sliding window for this application. PRBS requires tracking blobs across frames; binary encoding does not.

## Alternative Enhancements (Future Work)

### Multi-Level Encoding (Using RGB)

Instead of binary ON/OFF, use colours to encode more bits per step:

- **RGB colour coding**: R, G, B channels independently → 3 bits per step → only $\lceil B/3 \rceil$ steps
- **4-level grayscale**: OFF/33%/67%/100% → 2 bits per step → only $\lceil B/2 \rceil$ steps

This would reduce the encoding phase dramatically. The main caveat is that colour detection depends on camera white balance and LED colour consistency. Should be implemented after the binary approach is proven robust.

### Spatial Frequency Encoding

Assign each LED a unique blink frequency and use FFT analysis. Elegant but requires hundreds of frames and is sensitive to aliasing. Not recommended over binary encoding.

## Implementation Roadmap

### Stage 1: Proof of Concept
1. Implement the looping pattern on Teensy (see firmware pseudo-code)
2. Port sync detection to recognise the new 6-step ON/OFF sync header + double-dark guard
3. Implement anchor detection reusing existing blob-detection code
4. Implement binary sampling at anchor positions
5. Test with ~50 LEDs

### Stage 2: Full Scale + Robustness
1. Test with full-scale multi-strip LED setup (1000+ LEDs)
2. Implement inverted-bit redundancy and parity checking
3. Implement cross-cycle voting with quality metrics
4. Handle overlapping blobs with confidence scoring
5. Integrate output with existing PostProcPh4 triangulation pipeline

### Stage 3: Optimisation
1. Experiment with Gray code encoding
2. Try multi-level or RGB encoding
3. Tune `NUM_INVERTED` (trade cycle length for more/less redundancy)
4. Optimise anchor detection for very large LED counts

## Appendix: Mathematical Details

### Why $\lceil \log_2 N \rceil$ Bits Suffice

With $B = \lceil \log_2 N \rceil$ bits, there are $2^B$ unique codes available. Since $2^B \geq N$ by definition, every LED gets a unique code. LED indices $\geq N$ are unused and serve as an additional error check — if a decoded index falls in the range $[N, 2^B)$, the decoding is corrupt.

For example: 1000 LEDs → $B = 10$ → 1024 codes (24 unused), 2000 LEDs → $B = 11$ → 2048 codes (48 unused), 5000 LEDs → $B = 13$ → 8192 codes (3192 unused).

### Error Probability Analysis

With $B$ bits and independent per-bit error rate $p = 0.01$:

$$P(\text{at least one bit error per LED}) = 1 - (1-p)^{B}$$

For $B = 10$: ~9.6%. For $B = 13$: ~12.2%.

**With inverted-bit redundancy** (lower $R$ bits, default $R = 7$): All single-bit errors in bits $0$ to $R-1$ are **detected** (direct and inverted readings conflict). Only bits $R$ to $B-1$ can have undetected single-bit errors. The probability of an undetected error drops to:

$$P(\text{undetected}) = 1 - (1-p)^{B-R}$$

For $B = 10, R = 7$: ~3.0%. For $B = 13, R = 7$: ~5.9%.

**With parity**: Any remaining single-bit error (in bits $R$ to $B-1$) is detected by the parity check, reducing undetected single-bit errors to effectively zero. Only double-bit errors (probability $\binom{B}{2} p^2$) can pass both checks.

**With cross-cycle majority voting** over $C = 30$ cycles for noise-induced errors (independent across cycles):

$$P(\text{majority wrong}) = \sum_{k=16}^{30} \binom{30}{k} p^k (1-p)^{30-k} < 10^{-20}$$

Noise errors are completely eliminated. Only persistent geometric errors (overlap) remain, and those are flagged by confidence scoring.

### Timing Budget

The cycle duration depends on the user-chosen `holdTimeMs` ($H$) and LED count (which determines $B$ and $R$). Let $S = B + R + 10$ (total steps):

| Phase | Steps | Time | Purpose |
|-------|-------|------|---------|
| Sync + Anchor | 6 | $6H$ | Cycle delimiter + blob positions |
| Binary encoding | $B$ | $BH$ | LED identification |
| Inverted encoding | $R$ | $RH$ | Error detection for lower bits |
| Parity | 1 | $H$ | Error detection (all bits) |
| End + Guard | 3 | $3H$ | Verification + cycle separation |
| **Total per cycle** | **$S$** | **$S \times H$** | |

**Example timing** (holdTimeMs = 150, $R = 7$):

| NUM_LEDS | $B$ | $S$ | Cycle duration | Cycles in 2 min | Cycles in 5 min |
|----------|-----|-----|----------------|-----------------|------------------|
| 500 | 9 | 26 | 3.9s | 30 | 76 |
| 1000 | 10 | 27 | 4.1s | 29 | 73 |
| 2000 | 11 | 28 | 4.2s | 28 | 71 |
| 3000 | 12 | 29 | 4.4s | 27 | 68 |
| 5000 | 13 | 30 | 4.5s | 26 | 66 |
