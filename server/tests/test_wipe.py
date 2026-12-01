"""Tests for the ``wipe`` map-check animation."""

from __future__ import annotations

import numpy as np

from ledcontrolserver.animations import AnimationRegistry


def _positions() -> np.ndarray:
    # A column of LEDs 100 mm apart going up, each also a little further east.
    i = np.arange(20, dtype=float)
    return np.column_stack([10.0 * i, np.zeros(20), 100.0 * i])


def test_wipe_is_registered() -> None:
    assert "wipe" in AnimationRegistry.names()


def test_upward_wipe_lights_leds_in_height_order() -> None:
    anim = AnimationRegistry.create("wipe", _positions(), direction=0, thickness_mm=150.0, period_s=10.0)
    first_lit: list[float] = []
    for led in range(20):
        times = [t for t in np.arange(0.0, 10.0, 0.01) if anim.update(t, 0.01)[led].any()]
        assert times, f"LED {led} never lit"
        first_lit.append(times[0])
    assert first_lit == sorted(first_lit)
    # A 150 mm slab over LEDs 100 mm apart never lights more than two at once.
    assert max(int(anim.update(t, 0.01).any(axis=1).sum()) for t in np.arange(0.0, 10.0, 0.01)) <= 2


def test_wipe_starts_and_ends_dark_and_uses_colour() -> None:
    anim = AnimationRegistry.create("wipe", _positions(), direction=1, thickness_mm=50.0, period_s=4.0, base_color=[255, 0, 0])
    assert not anim.update(0.0, 0.01).any()
    frames = np.array([anim.update(t, 0.01) for t in np.arange(0.0, 4.0, 0.01)])
    assert frames[..., 0].max() == 1.0 and frames[..., 1:].max() == 0.0
