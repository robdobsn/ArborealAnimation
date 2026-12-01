"""Per-pixel decoding of the parallel locate pattern.

The older detection finds bright blobs in the ALL-ON frames and reads each
blob's flashes.  Where LEDs are close together their blobs merge, and the
merged blob decodes to nothing useful.

Here every pixel is decoded on its own.  Neighbouring pixels that decode to
the same LED index are then grouped, and the group's brightness-weighted
centre is the LED's position.

The low bits are sent twice, direct and inverted, so each is read by
comparing the two steps: whichever is brighter says whether the bit is 1 or 0.
No absolute brightness level is involved, which matters because the centre of
an LED is usually saturated and its "off" level is whatever its neighbours
shine onto it.  The same pairs give the pixel's own ON and OFF levels
(lowest ON seen, highest OFF seen); the gap between them must be wide enough,
and the remaining steps (high bits, parity, end marker) are read against the
middle of that gap.  A pixel shared by two LEDs has no such gap in the pairs
where their codes differ, and is discarded.

Input is a *step stack*: one averaged greyscale image per step of one cycle
(see :func:`accumulate_step_stack`).  Step layout, from ``derive_bit_structure``:
ON/OFF sync pairs, direct bits (LSB first), inverted copies of the low bits,
parity, end-on, end-off, guard.
"""

from __future__ import annotations

import cv2
import numpy as np

MIN_AMPLITUDE = 12.0     # Grey levels between ALL-ON and ALL-OFF for a pixel to be considered
MIN_SEPARATION = 0.25    # Gap between a pixel's lowest ON and highest OFF level, as a fraction of ALL-ON minus ALL-OFF
GUARD_FRACTION = 0.25    # Unpaired steps must be at least this fraction of the gap away from its middle
MIN_PATCH_AREA = 8       # Pixels (at decode resolution) for a group to count as an LED


def accumulate_step_stack(cap: cv2.VideoCapture, frame_ranges: list[tuple[int, int]], scale: float = 1.0) -> np.ndarray | None:
    """Average the greyscale frames of each step.

    *frame_ranges* gives (first, end-exclusive) frame numbers per step, in
    increasing order.  Returns float32 [steps, height, width], or None if any
    step has no readable frame.
    """
    stack = None
    counts = np.zeros(len(frame_ranges))
    cap.set(cv2.CAP_PROP_POS_FRAMES, frame_ranges[0][0])
    pos = frame_ranges[0][0]
    for step, (first, end) in enumerate(frame_ranges):
        while pos < first:
            if not cap.grab():
                return None
            pos += 1
        while pos < end:
            ok, frame = cap.read()
            pos += 1
            if not ok:
                break
            grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            if scale != 1.0:
                grey = cv2.resize(grey, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            if stack is None:
                stack = np.zeros((len(frame_ranges),) + grey.shape, np.float32)
            stack[step] += grey
            counts[step] += 1
    if stack is None or (counts == 0).any():
        return None
    stack /= counts[:, None, None]
    return stack


def decode_step_stack(
    stack: np.ndarray,
    bit_structure: dict,
    num_leds: int | None = None,
    mask: np.ndarray | None = None,
    min_amplitude: float = MIN_AMPLITUDE,
    min_separation: float = MIN_SEPARATION,
    guard_fraction: float = GUARD_FRACTION,
    min_patch_area: int = MIN_PATCH_AREA,
) -> tuple[list[dict], dict]:
    """Decode one cycle's step stack.

    Returns (LEDs, counts).  Each LED is a dict with ``led_index``, ``pixel_x``,
    ``pixel_y`` (stack pixels), ``area``, ``ref_brightness`` (peak ON−OFF) and
    ``quality`` (0–1: the patch's gap between ON and OFF levels).  *counts*
    reports how many pixels survived each check.
    """
    nb, ni = bit_structure["num_bits"], bit_structure["num_inverted"]
    sync = bit_structure["sync_steps"]
    on = stack[0:sync:2].mean(axis=0)
    off = stack[1:sync:2].mean(axis=0)
    amp = on - off
    cand = amp > min_amplitude
    if mask is not None:
        cand &= mask > 0
    ys, xs = np.nonzero(cand)
    A, O = amp[cand], off[cand]
    counts = {"flashing": int(len(A))}
    if not len(A):
        return [], counts

    level = lambda step: (stack[step][cand] - O) / A

    # Paired bits: compare the direct step with its inverted copy.
    index = np.zeros(len(A), np.int32)
    ones = np.zeros(len(A), np.int32)
    on_min = np.full(len(A), np.inf, np.float32)
    off_max = np.full(len(A), -np.inf, np.float32)
    for b in range(ni):
        d, inv = level(bit_structure["binary_start"] + b), level(bit_structure["inverted_start"] + b)
        bit = d > inv
        index |= bit.astype(np.int32) << b
        ones += bit
        on_min = np.minimum(on_min, np.maximum(d, inv))
        off_max = np.maximum(off_max, np.minimum(d, inv))
    if ni == 0:      # no inverted copies at all: fall back to the sync levels
        on_min[:], off_max[:] = 1.0, 0.0
    sep = on_min - off_max
    clear = sep > min_separation
    mid = 0.5 * (on_min + off_max)
    guard = guard_fraction * sep

    def read(step: int) -> np.ndarray:
        nonlocal clear
        v = level(step)
        clear &= np.abs(v - mid) > guard
        return v > mid

    for b in range(ni, nb):
        bit = read(bit_structure["binary_start"] + b)
        index |= bit.astype(np.int32) << b
        ones += bit
    parity_ok = read(bit_structure["parity_step"]) == (ones % 2 == 1)
    end_ok = read(bit_structure["end_on_step"]) & ~read(bit_structure["end_off_step"])
    in_range = index < (num_leds if num_leds is not None else 2 ** nb)
    good = clear & parity_ok & end_ok & in_range
    margin = sep
    counts.update(clear=int(clear.sum()), parity=int((clear & parity_ok).sum()), valid=int(good.sum()))
    if not good.any():
        return [], counts

    # Group valid pixels by decoded index.  Sorting by index lets each LED's
    # pixels be handled inside their own small bounding box.
    gy, gx, gi, ga, gm = ys[good], xs[good], index[good], A[good], np.clip(margin[good], 0.0, 1.0)
    order = np.argsort(gi, kind="stable")
    gy, gx, gi, ga, gm = gy[order], gx[order], gi[order], ga[order], gm[order]
    starts = np.flatnonzero(np.r_[True, gi[1:] != gi[:-1], True])
    leds = []
    for s, e in zip(starts[:-1], starts[1:]):
        y, x, a, m = gy[s:e], gx[s:e], ga[s:e], gm[s:e]
        if e - s < min_patch_area:
            continue
        y0, x0 = y.min(), x.min()
        box = np.zeros((y.max() - y0 + 1, x.max() - x0 + 1), np.uint8)
        box[y - y0, x - x0] = 1
        n, labels = cv2.connectedComponents(box, connectivity=8)
        lab = labels[y - y0, x - x0]
        # The LED itself is the patch with the most light; others are reflections.
        weight = np.bincount(lab, weights=a, minlength=n)
        keep = lab == int(np.argmax(weight[1:]) + 1)
        if keep.sum() < min_patch_area:
            continue
        w = a[keep]
        leds.append({
            "led_index": int(gi[s]),
            "pixel_x": float((x[keep] * w).sum() / w.sum()),
            "pixel_y": float((y[keep] * w).sum() / w.sum()),
            "area": int(keep.sum()),
            "ref_brightness": float(w.max()),
            "quality": float((m[keep] * w).sum() / w.sum()),
            "patches": int(n - 1),
        })
    counts["leds"] = len(leds)
    return leds, counts
