"""LED map loading shared by the server and the simulator.

``led_positions.csv`` is sparse: it has one row per LED that the locate
pipeline found, and the ``led_index`` column says which physical LED each row
describes.  Row number and LED index are different things — LEDs that were
never located have no row at all.

Animations work on the located LEDs only (one output row per map row).
:func:`to_dense` then places each row's value at its real LED index so it can
be sent to the hardware; LEDs with no position stay black.
"""

from __future__ import annotations

import csv
import logging
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class LedMap:
    indices: np.ndarray    # (N,) int — global LED index of each row
    positions: np.ndarray  # (N, 3) float — x_mm, y_mm, z_mm of each row

    def __len__(self) -> int:
        return len(self.indices)


def load_led_map(path: str | Path) -> LedMap:
    """Load a ``led_positions.csv`` file.

    Rows with a missing/invalid index or non-finite coordinates are skipped,
    as are repeats of an index already seen.  If the file has no ``led_index``
    column the row number is used (a dense, fully-located map).

    Raises:
        OSError: the file cannot be read.
        ValueError: a required coordinate column is missing.
    """
    indices: list[int] = []
    positions: list[tuple[float, float, float]] = []
    seen: set[int] = set()
    skipped = 0

    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        columns = set(reader.fieldnames or [])
        missing = {"x_mm", "y_mm", "z_mm"} - columns
        if missing:
            raise ValueError(f"LED positions CSV missing columns: {', '.join(sorted(missing))}")
        has_index = "led_index" in columns
        if not has_index:
            log.warning("%s has no led_index column; assuming row N is LED N", path)

        for row_num, row in enumerate(reader):
            try:
                raw_index = float(row["led_index"]) if has_index else float(row_num)
                xyz = (float(row["x_mm"]), float(row["y_mm"]), float(row["z_mm"]))
            except (TypeError, ValueError):
                skipped += 1
                continue
            if (not math.isfinite(raw_index) or raw_index < 0 or raw_index != int(raw_index)
                    or not all(math.isfinite(v) for v in xyz)):
                skipped += 1
                continue
            index = int(raw_index)
            if index in seen:
                skipped += 1
                continue
            seen.add(index)
            indices.append(index)
            positions.append(xyz)

    if skipped:
        log.warning("%s: skipped %d invalid or duplicate rows", path, skipped)

    return LedMap(
        indices=np.asarray(indices, dtype=np.int64),
        positions=np.asarray(positions, dtype=float).reshape(-1, 3),
    )


def to_dense(values: np.ndarray, indices: np.ndarray, total_leds: int) -> np.ndarray:
    """Scatter per-map-row *values* to their LED indices.

    Args:
        values: ``(N,)`` or ``(N, C)`` array, one entry per map row.
        indices: ``(N,)`` LED index of each row.
        total_leds: length of the result (number of physical LEDs).

    Returns:
        ``(total_leds,)`` or ``(total_leds, C)`` array, zero (black) for LEDs
        with no map row.  Rows whose index is ``>= total_leds`` are dropped.
    """
    values = np.asarray(values)
    dense = np.zeros((total_leds,) + values.shape[1:], dtype=values.dtype)
    in_range = indices < total_leds
    dense[indices[in_range]] = values[in_range]
    return dense
