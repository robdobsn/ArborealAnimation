# Parallel LED Identification — Art-Net Sender Protocol

This document specifies the LED output protocol that an Art-Net sender must implement for the parallel identification system. The sender continuously transmits a looping binary-coded LED pattern; separate camera(s) record the LEDs and post-processing decodes each LED's identity from the footage.

The sender's only job is to **generate the correct LED states for each step and hold them for a fixed duration, looping forever**. There is no synchronisation with cameras or any other external system.

---

## 1. Parameters

| Parameter | Symbol | How to set | Example |
|-----------|--------|------------|---------|
| Total LED count (across all strips) | `NUM_LEDS` | User-configured | 1000 |
| Encoding bits | `NUM_BITS` | $\lceil \log_2(\texttt{NUM\_LEDS}) \rceil$ | 10 (for ≤ 1024 LEDs) |
| Inverted-redundancy bits | `NUM_INVERTED` | $\min(7,\; \texttt{NUM\_BITS})$ | 7 |
| Hold time per step | `HOLD_TIME_MS` | User-configured to suit camera fps | 150 ms |

`NUM_BITS` values for common LED counts:

| NUM_LEDS ≤ | NUM_BITS |
|-----------|----------|
| 512 | 9 |
| 1024 | 10 |
| 2048 | 11 |
| 4096 | 12 |
| 8192 | 13 |

### Hold-time guidance

Each step must span enough camera frames for reliable decoding (≥ 5 frames). Choose `HOLD_TIME_MS` based on the slowest camera in use:

| Camera fps | Recommended hold time |
|------------|----------------------|
| 25–30 | 250–300 ms |
| 50–60 | 150 ms |
| 100 | 100 ms |

If in doubt, use **300 ms** — it works with any camera ≥ 17 fps.

---

## 2. Cycle Structure

Each cycle consists of four phases totalling **`TOTAL_STEPS = NUM_BITS + NUM_INVERTED + 10`** steps. The cycle repeats indefinitely.

```
Phase         Steps          Count
─────────────────────────────────────────────
S+A  Sync & Anchor       0 … 5                 6
B    Binary encoding      6 … 6+NUM_BITS-1      NUM_BITS
R    Inverted encoding    6+NUM_BITS … 6+NUM_BITS+NUM_INVERTED-1   NUM_INVERTED
C    Check & Guard        last 4 steps          4
─────────────────────────────────────────────
                                        TOTAL = NUM_BITS + NUM_INVERTED + 10
```

Example with 1000 LEDs (`NUM_BITS=10`, `NUM_INVERTED=7`): 27 steps per cycle, 4.05 s at 150 ms/step.

---

## 3. Phase Definitions

Throughout this document, LED indices are **zero-based** (0 to `NUM_LEDS − 1`). ON means full white (all colour channels at maximum); OFF means black (all channels zero).

### 3.1 Phase S+A — Sync & Anchor (steps 0–5)

Three alternating ALL-ON / ALL-OFF pairs:

| Step | State |
|------|-------|
| 0 | ALL LEDs ON |
| 1 | ALL LEDs OFF |
| 2 | ALL LEDs ON |
| 3 | ALL LEDs OFF |
| 4 | ALL LEDs ON |
| 5 | ALL LEDs OFF |

This creates a distinctive brightness signature that the video processor uses to find cycle boundaries and to locate every visible LED in the image.

### 3.2 Phase B — Binary Encoding (steps 6 to 6 + NUM_BITS − 1)

Each step encodes one bit of every LED's index using its binary representation:

```
Step 6 + k  (k = 0, 1, …, NUM_BITS − 1):
    For each LED i  (0 ≤ i < NUM_LEDS):
        LED i is ON  if  bit k of i is 1    i.e. (i >> k) & 1 == 1
        LED i is OFF otherwise
```

Bit 0 is the least-significant bit. In each of these steps roughly half the LEDs are ON and half are OFF.

### 3.3 Phase R — Inverted Encoding (steps 6 + NUM_BITS to 6 + NUM_BITS + NUM_INVERTED − 1)

Each step is the **bitwise inverse** of the corresponding Phase B step, for the lowest `NUM_INVERTED` bits only:

```
Step 6 + NUM_BITS + k  (k = 0, 1, …, NUM_INVERTED − 1):
    For each LED i  (0 ≤ i < NUM_LEDS):
        LED i is ON  if  bit k of i is 0    i.e. (i >> k) & 1 == 0
        LED i is OFF otherwise
```

This provides redundancy for the most error-prone lower bits.

### 3.4 Phase C — Check & Guard (last 4 steps)

Let `P = 6 + NUM_BITS + NUM_INVERTED` (the first step of this phase).

| Step | State | Description |
|------|-------|-------------|
| P | Parity | LED i is ON if `popcount(i)` is odd, OFF if even |
| P + 1 | ALL LEDs ON | End-of-cycle marker |
| P + 2 | ALL LEDs OFF | Background reference |
| P + 3 | ALL LEDs OFF | Guard — ensures a double-dark gap before the next cycle |

`popcount(i)` is the number of 1-bits in the binary representation of `i`.

---

## 4. Continuous Looping

After completing the last step of a cycle, immediately begin step 0 of the next cycle. There is no pause between cycles beyond the guard step already included in Phase C.

The resulting brightness seen by a camera around the cycle boundary:

```
… ~50%  ~50%  100%  0%  0%  ║  100%  0%  100%  0%  100%  0%  ~50%  ~50% …
   ╰─encoding─╯ ╰end╯╰guard╯  ╰──────── next sync+anchor ────────╯ ╰─encoding─╯
                               ║
                         cycle boundary
```

The **double-dark gap** (steps P+2 and P+3) followed by the sync header's three ON/OFF oscillations is what lets the video processor unambiguously detect cycle boundaries regardless of when recording started.

---

## 5. Step Timing

Each step must be held for exactly `HOLD_TIME_MS` milliseconds. All LEDs for a given step must be updated together (a single atomic frame). The hold time must be consistent across all steps and cycles — the video processor measures it from the sync pattern and relies on it being constant.

Acceptable jitter: the hold time should be accurate to within ±5%. Systematic drift (e.g. a timer that is consistently 2% fast) is tolerable because the video processor recalibrates per cycle.

---

## 6. Transport: Art-Net over UDP

### 6.1 Art-Net Basics

Art-Net is a protocol for sending DMX512 lighting data over UDP. Each Art-Net **universe** carries up to 512 DMX channels (170 RGB LEDs at 3 channels each). LEDs spanning multiple universes require one Art-Net packet per universe.

The sender must transmit Art-Net DMX packets (opcode `0x5000`) to the target controller's IP address on **UDP port 6454**.

### 6.2 Universe Mapping

LEDs are grouped into one or more **strips**. Each strip's LEDs occupy consecutive universes starting from a base universe number for that strip. Within a universe, LEDs are packed sequentially at 3 DMX channels (R, G, B) per LED, starting at channel 0.

Universe layout per strip:

```
Universe 0:  LEDs 0–169   (channels 0–509)
Universe 1:  LEDs 170–339 (channels 0–509)
Universe 2:  LEDs 340–509 (channels 0–509)
…
```

For multi-strip setups, each strip's base universe is offset so that strips do not overlap. A typical scheme allocates a fixed block of universes per strip (e.g. 6 universes per strip supports up to 1020 LEDs per strip).

### 6.3 Packet Pacing

LED controllers (e.g. Teensy 4.1) have limited UDP receive buffers. Sending all universes in a rapid burst risks silent packet loss. Insert a small inter-packet delay (2–5 ms) between consecutive universe transmissions within a single step. The total transmission time for all universes in one step must be well within `HOLD_TIME_MS`.

### 6.4 Sending Strategy

For each step in the cycle:

1. Compute the ON/OFF state of every LED per the rules in Section 3.
2. Pack the RGB data into per-universe byte arrays (ON = `(255, 255, 255)`, OFF = `(0, 0, 0)`).
3. Transmit each universe as an Art-Net DMX packet, with an inter-packet delay.
4. Wait for the remainder of `HOLD_TIME_MS` before advancing to the next step.

An optional optimisation: track which universes have changed since the last step and only retransmit those, plus a small round-robin refresh of unchanged universes to recover from transient packet loss.

---

## 7. Reference: Complete Step Table

For `NUM_LEDS = 1000`, `NUM_BITS = 10`, `NUM_INVERTED = 7` (27 steps total):

| Step | Phase | LED i state |
|------|-------|-------------|
| 0 | Sync | ON |
| 1 | Sync | OFF |
| 2 | Sync | ON |
| 3 | Sync | OFF |
| 4 | Sync | ON |
| 5 | Sync | OFF |
| 6 | Bit 0 | ON if `(i >> 0) & 1` |
| 7 | Bit 1 | ON if `(i >> 1) & 1` |
| 8 | Bit 2 | ON if `(i >> 2) & 1` |
| 9 | Bit 3 | ON if `(i >> 3) & 1` |
| 10 | Bit 4 | ON if `(i >> 4) & 1` |
| 11 | Bit 5 | ON if `(i >> 5) & 1` |
| 12 | Bit 6 | ON if `(i >> 6) & 1` |
| 13 | Bit 7 | ON if `(i >> 7) & 1` |
| 14 | Bit 8 | ON if `(i >> 8) & 1` |
| 15 | Bit 9 | ON if `(i >> 9) & 1` |
| 16 | ~Bit 0 | ON if `NOT (i >> 0) & 1` |
| 17 | ~Bit 1 | ON if `NOT (i >> 1) & 1` |
| 18 | ~Bit 2 | ON if `NOT (i >> 2) & 1` |
| 19 | ~Bit 3 | ON if `NOT (i >> 3) & 1` |
| 20 | ~Bit 4 | ON if `NOT (i >> 4) & 1` |
| 21 | ~Bit 5 | ON if `NOT (i >> 5) & 1` |
| 22 | ~Bit 6 | ON if `NOT (i >> 6) & 1` |
| 23 | Parity | ON if `popcount(i)` is odd |
| 24 | End | ON |
| 25 | End | OFF |
| 26 | Guard | OFF |

---

## 8. Summary of Sender Responsibilities

1. **Compute** `NUM_BITS = ceil(log2(NUM_LEDS))` and `NUM_INVERTED = min(7, NUM_BITS)`.
2. **Loop forever** through the cycle of `NUM_BITS + NUM_INVERTED + 10` steps.
3. At each step, **set every LED** to ON or OFF per the rules in Section 3.
4. **Transmit** the LED states as Art-Net DMX packets with appropriate inter-packet pacing.
5. **Hold** each step for exactly `HOLD_TIME_MS` before advancing.
6. **Never pause** between cycles — the guard step provides the necessary gap.

No communication with cameras. No external triggers. No coordination. Just loop the pattern.
