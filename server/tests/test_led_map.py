"""Tests for the shared LED map loader (``patterns/led_map.py``)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from ledcontrolserver.animations import load_led_map, to_dense
from ledcontrolserver.websocket import load_led_positions_json


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "led_positions.csv"
    path.write_text(text)
    return path


def test_load_keeps_led_index_with_each_row(tmp_path: Path) -> None:
    led_map = load_led_map(_write(tmp_path, "led_index,x_mm,y_mm,z_mm,confidence\n5,1,2,3,0.9\n2,4,5,6,0.8\n"))
    assert led_map.indices.tolist() == [5, 2]
    assert led_map.positions.tolist() == [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]]


def test_load_skips_bad_and_duplicate_rows(tmp_path: Path) -> None:
    led_map = load_led_map(_write(tmp_path, (
        "led_index,x_mm,y_mm,z_mm\n"
        "1,1,1,1\n"
        "1,9,9,9\n"      # duplicate index: first wins
        "-2,1,1,1\n"     # negative index
        "3,nan,1,1\n"    # non-finite coordinate
        "x,1,1,1\n"      # unparseable index
        "4.0,2,2,2\n"    # float-formatted integer is fine
    )))
    assert led_map.indices.tolist() == [1, 4]
    assert led_map.positions.tolist() == [[1.0, 1.0, 1.0], [2.0, 2.0, 2.0]]


def test_load_without_index_column_uses_row_number(tmp_path: Path) -> None:
    led_map = load_led_map(_write(tmp_path, "x_mm,y_mm,z_mm\n1,2,3\n4,5,6\n"))
    assert led_map.indices.tolist() == [0, 1]


def test_load_missing_coordinate_column_raises(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="z_mm"):
        load_led_map(_write(tmp_path, "led_index,x_mm,y_mm\n0,1,2\n"))


def test_to_dense_scatters_rgb_and_grayscale() -> None:
    indices = np.array([4, 1, 7])
    rgb = np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=np.float32)
    dense = to_dense(rgb, indices, 6)  # LED 7 is out of range
    assert dense.shape == (6, 3) and dense.dtype == np.float32
    assert dense[4].tolist() == [1, 0, 0] and dense[1].tolist() == [0, 1, 0]
    assert not dense[[0, 2, 3, 5]].any()

    assert to_dense(np.array([0.5, 0.25, 1.0]), indices, 8).tolist() == [0, 0.25, 0, 0, 0.5, 0, 0, 1.0]


def test_websocket_init_payload_pairs_indices_with_positions(tmp_path: Path) -> None:
    data = load_led_positions_json(str(_write(tmp_path, "led_index,x_mm,y_mm,z_mm\n7,1,2,3\n9,4,5,6\n")))
    assert data == {"num_leds": 2, "led_indices": [7, 9], "positions": [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]]}
    assert load_led_positions_json(str(tmp_path / "missing.csv")) is None
