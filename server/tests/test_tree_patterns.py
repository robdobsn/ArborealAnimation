"""Tests for the tree geometry and the patterns built on it (blaze, grow, drips, twinkle)."""

from __future__ import annotations

import numpy as np
import pytest

from ledcontrolserver.animations import AnimationRegistry
from patterns.tree_geometry import build_tree_geometry

DT = 1.0 / 30.0


TRUNK = slice(0, 60)
BRANCHES = slice(60, 140)
TIP = 139          # far end of the last branch


def _tree() -> tuple[np.ndarray, np.ndarray]:
    """A trunk crowded with LEDs, four sparser branches from its top, and a stray clump out of reach."""
    rng = np.random.default_rng(1)
    trunk = np.column_stack([rng.uniform(-40, 40, 60), rng.uniform(-40, 40, 60), np.linspace(0, 2000, 60)])
    out, up = np.linspace(120, 2400, 20), np.linspace(2000, 2600, 20)
    branches = [np.column_stack([dx * out, dy * out, up]) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))]
    stray = np.array([[1500.0, 1500.0, 3200.0], [1600.0, 1500.0, 3250.0]])
    positions = np.vstack([trunk, *branches, stray])
    return positions, np.arange(len(positions)) * 2      # a sparse map: only every other LED located


def test_geometry_follows_the_tree() -> None:
    positions, indices = _tree()
    tree = build_tree_geometry(positions, indices)
    assert np.isfinite(tree.path_mm).all()               # the stray clump is joined on
    assert np.hypot(*tree.axis_xy) < 40                  # the axis is the trunk, not the middle of everything
    route = tree.route_to_ground(TIP)
    assert tree.parent[route[-1]] == -1 and tree.height[route[-1]] <= 300
    assert (np.diff(tree.path_mm[route]) < 0).all()
    # Up the trunk then out along the branch: further than straight up, about as far as the two legs.
    assert 4000 < tree.path_mm[TIP] < 4800
    assert TIP in tree.tips
    # The trunk is crowded and is dimmed; the branches are not.
    assert tree.evenness(1.0)[TRUNK].mean() < 0.7 and tree.evenness(1.0)[BRANCHES].mean() > 0.95
    assert (tree.evenness(0.0) == 1.0).all()


@pytest.mark.parametrize("name", ["blaze", "grow", "drips", "twinkle"])
def test_pattern_output_is_valid(name: str) -> None:
    positions, indices = _tree()
    anim = AnimationRegistry.create(name, positions, indices)
    seen = np.zeros(len(positions), dtype=bool)
    for step in range(300):
        rgb = anim.update(step * DT, DT)
        assert rgb.shape == (len(positions), 3)
        assert np.isfinite(rgb).all() and rgb.min() >= 0.0 and rgb.max() <= 1.0
        seen |= rgb.max(axis=1) > 0.02
    # A drip hops between LEDs up to a neighbour's reach apart, so it misses some out on the crowded trunk.
    assert seen.mean() > (0.2 if name == "drips" else 0.5)


def test_grow_reaches_leds_in_order_of_distance_along_the_tree() -> None:
    positions, indices = _tree()
    anim = AnimationRegistry.create("grow", positions, indices, grow_s=5.0, hold_s=1.0)
    first_lit = np.full(len(positions), np.nan)
    for step in range(150):
        lit = anim.update(step * DT, DT).max(axis=1) > 0.02
        first_lit[lit & np.isnan(first_lit)] = step
    assert not np.isnan(first_lit).any()
    order = np.argsort(anim.tree.path_mm)
    assert np.corrcoef(first_lit[order], np.arange(len(order)))[0, 1] > 0.95
    # A branch tip is among the last to light.
    assert first_lit[TIP] >= np.percentile(first_lit, 90)


def test_drips_run_towards_the_ground() -> None:
    positions, indices = _tree()
    anim = AnimationRegistry.create("drips", positions, indices, rate_hz=0.0, seed=2)
    anim._spawn()
    route = anim.drips[0].route
    brightest = []
    for step in range(60):
        glow = anim.update(step * DT, DT).max(axis=1)
        if glow.max() > 0:
            assert set(np.flatnonzero(glow > 0)) <= set(route.tolist())     # only LEDs on its route light
            brightest.append(anim.tree.path_mm[int(np.argmax(glow))])
    assert len(brightest) > 10 and brightest[-1] < brightest[0]
    assert (np.diff(brightest) <= 0).all()


def test_twinkle_spreads_sparkles_through_space_not_per_led() -> None:
    positions, indices = _tree()
    anim = AnimationRegistry.create("twinkle", positions, indices, rate_hz=200.0, glow=0.0, seed=4)
    sparkles = np.zeros(len(positions))
    previous = np.zeros(len(positions))
    for step in range(3000):
        anim.update(step * DT, DT)
        sparkles += (anim.energy == 1.0) & (previous < 1.0)
        previous = anim.energy.copy()
    # A branch LED (few neighbours) sparkles more than twice as often as a trunk LED (many).
    assert sparkles[BRANCHES].mean() > 2 * sparkles[TRUNK].mean()
