"""Tests for the parallel locate pipeline.

Run from ``locate/``:  ``uv run --with pytest pytest``
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from methods.parallel.PostProcPh1 import expected_total_steps, segment_cycles  # noqa: E402
from methods.parallel.PostProcPh3 import filter_decodings  # noqa: E402
from methods.parallel.PostProcPh4 import (  # noqa: E402
    cable_distance_validate,
    interpolate_cable,
    triangulate_led,
)


# ---------------------------------------------------------------------------
# Phase 1: steps per cycle
# ---------------------------------------------------------------------------

def test_expected_total_steps_matches_sender() -> None:
    # 6 sync + NUM_BITS + min(7, NUM_BITS) inverted + 4 check/guard
    assert expected_total_steps(1570) == 28   # 11 bits
    assert expected_total_steps(500) == 26    # 9 bits
    assert expected_total_steps(40) == 22     # 6 bits, 6 inverted


def _syncs(starts: list[int], step_est: float) -> list[dict]:
    return [{"start_frame": s, "end_frame": s + 180, "step_frames_est": step_est} for s in starts]


def test_cycle_uses_known_step_count_when_header_estimate_is_off() -> None:
    # Real case from the example project: uneven sender steps gave a header
    # estimate of 29.33 frames/step over an 837-frame cycle -> 28.5 "steps".
    syncs = _syncs([0, 837], 29.33)
    assert segment_cycles(syncs, 1000)[0]["total_steps"] == 29          # auto-detect gets it wrong
    cycle = segment_cycles(syncs, 1000, expected_steps=28)[0]
    assert cycle["total_steps"] == 28
    assert math.isclose(cycle["step_frames"], 837 / 28)


def test_span_that_is_not_one_cycle_is_skipped() -> None:
    # Middle sync header missed: first span is two cycles long.
    syncs = _syncs([0, 1680, 2520], 30.0)
    cycles = segment_cycles(syncs, 3000, expected_steps=28)
    assert [c["cycle_index"] for c in cycles] == [1]


# ---------------------------------------------------------------------------
# Phase 4: single-camera LEDs
# ---------------------------------------------------------------------------

def _observe(true_xyz: tuple[float, float, float], angle_deg: float) -> dict:
    """What one camera at *angle_deg* reports for an LED (Phase 4's model)."""
    a = np.deg2rad(angle_deg)
    return {"x_mm": true_xyz[0] * np.cos(a) + true_xyz[1] * np.sin(a), "y_mm": true_xyz[2],
            "quality": 1.0, "camera_angle_deg": angle_deg}


def _row(index: int, tri: dict) -> dict:
    return {"led_index": index, **tri, "source": "observed", "interp_gap": 0}


def _fill_single_camera_led(true_xyz: tuple[float, float, float], angle_deg: float) -> pd.Series:
    """LED 12 seen by one camera, between fully-resolved anchors 10 and 14."""
    left, right = (100.0, 200.0, 1000.0), (500.0, 600.0, 1400.0)
    rows = [
        _row(10, triangulate_led([_observe(left, 0), _observe(left, 90)])),
        _row(12, triangulate_led([_observe(true_xyz, angle_deg)])),
        _row(14, triangulate_led([_observe(right, 0), _observe(right, 90)])),
    ]
    assert rows[1]["axes_with_data"] == 1
    out, stats = interpolate_cable(
        pd.DataFrame(rows), interpolate_single_axis=True, interpolate_no_axis=False,
        max_cable_mm=120.0, strip_break_factor=3.0, max_gap=20, confidence_penalty=0.5,
        strip_led_counts=[100],
    )
    assert stats["coords_filled"] == 1
    return out.set_index("led_index").loc[12]


def test_diagonal_camera_led_gets_missing_component_from_neighbours() -> None:
    true_xyz = (250.0, 460.0, 1200.0)
    led = _fill_single_camera_led(true_xyz, 45)
    u = np.array([np.cos(np.pi / 4), np.sin(np.pi / 4)])   # direction the camera measured
    v = np.array([-u[1], u[0]])                            # direction it could not see
    got = np.array([led["x_mm"], led["y_mm"]])
    midpoint = np.array([300.0, 400.0])                    # anchors interpolated at LED 12
    assert abs(got @ u - np.array(true_xyz[:2]) @ u) < 0.2  # measurement kept
    assert abs(got @ v - midpoint @ v) < 0.2                # gap filled from the cable
    assert led["source"] == "interpolated_axis" and led["axes_with_data"] == 2


def test_cardinal_camera_led_keeps_x_and_fills_y() -> None:
    led = _fill_single_camera_led((250.0, 460.0, 1200.0), 0)
    assert abs(led["x_mm"] - 250.0) < 0.2
    assert abs(led["y_mm"] - 400.0) < 0.2


# ---------------------------------------------------------------------------
# Phase 4: cable validation stays inside a strip
# ---------------------------------------------------------------------------

def test_last_led_of_strip_is_not_validated_against_next_strip() -> None:
    def led(index: int, x: float) -> dict:
        return {"led_index": index, "x_mm": x, "y_mm": 0.0, "z_mm": 0.0,
                "confidence": 0.9, "source": "observed", "interp_gap": 0}

    # Strips of 3 LEDs.  LED 2 (end of strip 0) is 5 m from LED 1 but happens
    # to sit next to LED 3, the first LED of strip 1.
    df = pd.DataFrame([led(0, -50.0), led(1, 0.0), led(2, 5000.0), led(3, 5050.0), led(4, 5100.0)])
    out, stats = cable_distance_validate(df, [3, 3], max_cable_mm=120.0, validation_factor=5.0)
    assert stats["flagged"] == 1
    assert out.set_index("led_index").loc[2, "source"] == "cable_outlier"


# ---------------------------------------------------------------------------
# Phase 3: only detections that pass their self-checks may vote
# ---------------------------------------------------------------------------

def _decodings() -> pd.DataFrame:
    return pd.DataFrame([
        {"led_index": 1, "in_range": True, "quality": 0.9, "uncertain_bits": 0, "parity_ok": True},   # clean
        {"led_index": 2, "in_range": True, "quality": 0.4, "uncertain_bits": 0, "parity_ok": False},  # parity fail
        {"led_index": 3, "in_range": True, "quality": 0.7, "uncertain_bits": 2, "parity_ok": True},   # even bit errors
        {"led_index": 4, "in_range": False, "quality": 0.9, "uncertain_bits": 0, "parity_ok": True},  # out of range
        {"led_index": 5, "in_range": True, "quality": 0.1, "uncertain_bits": 0, "parity_ok": True},   # too faint
    ])


def test_default_filter_drops_failed_parity_and_bit_conflicts() -> None:
    assert filter_decodings(_decodings())["led_index"].tolist() == [1]


def test_filter_can_be_relaxed() -> None:
    kept = filter_decodings(_decodings(), max_uncertain_bits=3, require_parity=False)
    assert kept["led_index"].tolist() == [1, 2, 3]
