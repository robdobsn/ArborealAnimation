"""Animate mode must drive each physical LED from that LED's own map position.

``led_positions.csv`` is sparse (only located LEDs have a row), so row N is
not LED N.  These tests decode the Art-Net universes animate mode produces and
check every LED against the map.

Run from ``server/``:  ``uv run --with pytest pytest``
"""

from __future__ import annotations

import asyncio
import csv
from pathlib import Path

import numpy as np
import pytest

from ledcontrolserver.animations import Animation, AnimationMetadata, AnimationRegistry
from ledcontrolserver.artnet import ArtNetSender
from ledcontrolserver.modes.animate import AnimateMode
from ledcontrolserver.state import AnimateSettings, AppState

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_MAP = REPO_ROOT / "projects" / "example" / "output" / "led_positions.csv"
EXAMPLE_STRIP_COUNTS = [460, 290, 550, 270]

# Fixed bounds so a colour can be decoded back to a position.
_LO = np.array([-3000.0, -3000.0, 0.0])
_HI = np.array([3000.0, 3000.0, 5000.0])


def _encode(positions: np.ndarray) -> np.ndarray:
    """Position -> RGB in [0, 1]; a distinct colour for each location."""
    return (positions - _LO) / (_HI - _LO)


if AnimationRegistry.get("_test_position_code") is None:

    @AnimationRegistry.register
    class _PositionCodeAnimation(Animation):
        """Colours every LED by its own position."""

        metadata = AnimationMetadata(
            name="_test_position_code", description="test only", parameters={},
        )

        def update(self, elapsed: float, dt: float) -> np.ndarray:
            return _encode(np.asarray(self.led_positions, dtype=float))


def _read_map(path: Path) -> dict[int, np.ndarray]:
    with open(path, newline="") as f:
        return {
            int(row["led_index"]): np.array([float(row["x_mm"]), float(row["y_mm"]), float(row["z_mm"])])
            for row in csv.DictReader(f)
        }


def _decode_universes(universes: dict[int, bytes], strip_counts: list[int]) -> np.ndarray:
    """Universe bytes -> (total_leds, 3) uint8, using the firmware's layout:
    strip s starts at universe 6*s; each universe holds 170 LEDs."""
    total = sum(strip_counts)
    out = np.zeros((total, 3), dtype=np.uint8)
    offset = 0
    for strip, count in enumerate(strip_counts):
        for universe, data in universes.items():
            if universe // ArtNetSender.UNIVERSES_PER_STRIP != strip:
                continue
            first = (universe % ArtNetSender.UNIVERSES_PER_STRIP) * ArtNetSender.LEDS_PER_UNIVERSE
            leds = np.frombuffer(data, dtype=np.uint8).reshape(-1, 3)
            for i, rgb in enumerate(leds):
                if first + i < count:
                    out[offset + first + i] = rgb
        offset += count
    return out


def _run_frame(map_path: Path, strip_counts: list[int], animation: str = "_test_position_code"):
    mode = AnimateMode(ArtNetSender())
    state = AppState(animate=AnimateSettings(
        animation_name=animation,
        strip_counts=strip_counts,
        led_positions_path=str(map_path),
    ))
    universes = asyncio.run(mode.generate_frame(state))
    assert universes is not None
    return mode, state, _decode_universes(universes, strip_counts)


def _assert_frame_matches_map(sent: np.ndarray, led_map: dict[int, np.ndarray]) -> None:
    wrong = []
    for index in range(len(sent)):
        if index in led_map:
            expected = (np.clip(_encode(led_map[index]), 0.0, 1.0) * 255).astype(np.uint8)
        else:
            expected = np.zeros(3, dtype=np.uint8)  # unlocated LEDs stay black
        if not np.array_equal(sent[index], expected):
            wrong.append(index)
    assert not wrong, f"{len(wrong)} of {len(sent)} LEDs got the wrong colour, e.g. LED {wrong[:10]}"


@pytest.fixture
def sparse_map(tmp_path: Path) -> Path:
    """A small map with gaps, spanning two strips of 10 LEDs."""
    path = tmp_path / "led_positions.csv"
    rows = [(0, -500, 0, 100), (3, 250, -750, 900), (4, 0, 0, 1500),
            (9, 1000, 1000, 2000), (12, -2000, 500, 3000), (19, 100, 200, 4000)]
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["led_index", "x_mm", "y_mm", "z_mm"])
        writer.writerows(rows)
    return path


def test_sparse_map_lights_each_led_from_its_own_position(sparse_map: Path) -> None:
    _, _, sent = _run_frame(sparse_map, [10, 10, 0, 0])
    _assert_frame_matches_map(sent, _read_map(sparse_map))


def test_example_project_map() -> None:
    led_map = _read_map(EXAMPLE_MAP)
    assert max(led_map) > len(led_map), "example map is expected to be sparse"
    _, _, sent = _run_frame(EXAMPLE_MAP, EXAMPLE_STRIP_COUNTS)
    _assert_frame_matches_map(sent, led_map)


def test_all_on_animation_lights_exactly_the_located_leds() -> None:
    _, _, sent = _run_frame(EXAMPLE_MAP, EXAMPLE_STRIP_COUNTS, animation="simple_flash")
    lit = set(np.flatnonzero(sent.any(axis=1)).tolist())
    assert lit == set(_read_map(EXAMPLE_MAP))


def test_simulation_colours_are_indexed_by_led(sparse_map: Path) -> None:
    """The 3D view receives one colour per LED index, matching what is sent."""
    mode, state, sent = _run_frame(sparse_map, [10, 10, 0, 0])
    colours = mode.get_led_colors(state)
    assert colours is not None and colours.shape == (20, 3)
    np.testing.assert_array_equal((np.clip(colours, 0, 1) * 255).astype(np.uint8), sent)


def test_led_beyond_strip_counts_is_dropped(sparse_map: Path) -> None:
    # Only 15 physical LEDs: map row for LED 19 has nowhere to go.
    _, _, sent = _run_frame(sparse_map, [10, 5, 0, 0])
    led_map = {i: p for i, p in _read_map(sparse_map).items() if i < 15}
    _assert_frame_matches_map(sent, led_map)
