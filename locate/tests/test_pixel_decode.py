"""Tests for per-pixel decoding (Phase 2) and index-first voting (Phase 3)."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from methods.parallel import PixelDecode
from methods.parallel.PostProcPh2 import derive_bit_structure
from methods.parallel.PostProcPh3 import group_decodings, vote_cluster, drop_position_conflicts

STEPS = 28          # 11 bits + 7 inverted + 10
NUM_LEDS = 1570


def _led_states(index: int, bs: dict) -> np.ndarray:
    """ON/OFF of one LED in each step of a cycle."""
    on = np.zeros(bs["total_steps"], bool)
    on[0:bs["sync_steps"]:2] = True
    for b in range(bs["num_bits"]):
        on[bs["binary_start"] + b] = (index >> b) & 1
    for b in range(bs["num_inverted"]):
        on[bs["inverted_start"] + b] = not ((index >> b) & 1)
    on[bs["parity_step"]] = bin(index).count("1") % 2 == 1
    on[bs["end_on_step"]] = True
    return on


def _stack(leds, shape=(80, 100)):
    """leds: (index, x, y, peak brightness, blur radius).  Brightness clips at 255 like a camera."""
    bs = derive_bit_structure(STEPS)
    yy, xx = np.mgrid[0:shape[0], 0:shape[1]]
    stack = np.zeros((STEPS,) + shape, np.float32)
    for index, x, y, peak, sigma in leds:
        spot = peak * np.exp(-((xx - x) ** 2 + (yy - y) ** 2) / (2 * sigma ** 2))
        stack += _led_states(index, bs)[:, None, None] * spot
    return np.clip(stack, 0, 255), bs


def test_separates_close_saturated_leds():
    # Two LEDs 10 px apart, each four times brighter than the camera can record, so
    # each one's glow lies across the other's centre.  Plus a dim one on its own.
    stack, bs = _stack([(300, 30, 40, 1000, 4.0), (301, 40, 40, 1000, 4.0), (1000, 80, 20, 40, 2.0)])
    leds, counts = PixelDecode.decode_step_stack(stack, bs, NUM_LEDS)
    found = {l["led_index"]: l for l in leds}
    assert set(found) == {300, 301, 1000}
    assert abs(found[300]["pixel_y"] - 40) < 1 and abs(found[301]["pixel_y"] - 40) < 1
    # Each centre is pulled away from the neighbour (the shared pixels are discarded), but not far.
    assert 26 < found[300]["pixel_x"] < 31 and 39 < found[301]["pixel_x"] < 44
    assert abs(found[1000]["pixel_x"] - 80) < 0.5 and abs(found[1000]["pixel_y"] - 20) < 0.5


def test_rejects_light_that_does_not_carry_a_code():
    stack, bs = _stack([(300, 30, 40, 200, 3.0)])
    stack[:, 10:20, 60:70] += 120.0                        # a steady lamp
    stack[0:6:2, 60:70, 60:70] += 120.0                    # something lit only during the sync flashes
    leds, _ = PixelDecode.decode_step_stack(np.clip(stack, 0, 255), bs, NUM_LEDS)
    assert [l["led_index"] for l in leds] == [300]


def test_index_out_of_range_is_dropped():
    stack, bs = _stack([(1900, 30, 40, 200, 3.0)])
    assert PixelDecode.decode_step_stack(stack, bs, NUM_LEDS)[0] == []
    assert [l["led_index"] for l in PixelDecode.decode_step_stack(stack, bs, None)[0]] == [1900]


def _decoding(led, x, y, cycle, quality=0.8):
    return {"led_index": led, "pixel_x": x, "pixel_y": y, "cycle_index": cycle, "quality": quality,
            "mean_confidence": quality, "mean_inv_confidence": quality, "parity_ok": True, "uncertain_bits": 0}


def test_voting_keeps_leds_that_are_close_together():
    # Three LEDs 5 px apart, each seen in all four cycles.  Grouping by position
    # first would chain them into one group and keep only one.
    decodings = [_decoding(led, 100 + 5 * k, 200, c) for k, led in enumerate((10, 11, 12)) for c in range(4)]
    voted = [vote_cluster(g, 4) for g in group_decodings(decodings, 8.0)]
    assert sorted(v["led_index"] for v in voted) == [10, 11, 12]
    assert all(v["category"] == "accepted" and v["cycles_agree"] == 4 for v in voted)


def test_voting_scores_by_cycles_seen_and_resolves_same_spot():
    decodings = [_decoding(10, 100, 200, c) for c in range(5)]
    decodings += [_decoding(10, 300, 50, 0)]               # same index somewhere else, once: a reflection
    decodings += [_decoding(700, 100.5, 200, 2)]           # a different index on the same spot, once
    voted = [vote_cluster(g, 5) for g in group_decodings(decodings, 8.0)]
    voted = [v for v in voted if v["category"] != "rejected"]
    best = max((v for v in voted if v["led_index"] == 10), key=lambda v: v["quality"])
    assert (best["pixel_x"], best["cycles_agree"], best["category"]) == (100, 5, "accepted")
    kept, dropped = drop_position_conflicts(voted, 2.0)
    assert 700 not in [v["led_index"] for v in kept]
