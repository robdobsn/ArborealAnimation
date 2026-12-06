"""Tests for the tree geometry and the patterns built on it."""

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


TREE_PATTERNS = ["blaze", "grow", "drips", "twinkle", "flame_jets", "fireworks", "ring_burst", "catherine_wheel", "message",
                 "aurora", "snow", "spiral", "lightning", "rainbow", "fireflies", "baubles"]


def test_old_patterns_are_gone_and_new_ones_registered() -> None:
    names = set(AnimationRegistry.names())
    assert set(TREE_PATTERNS) <= names
    assert not names & {"fire", "fountain", "rain_fall", "rain_drops"}


@pytest.mark.parametrize("name", TREE_PATTERNS)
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
    assert seen.mean() > (0.5 if name in ("blaze", "grow", "twinkle", "catherine_wheel", "aurora", "spiral", "rainbow") else 0.2)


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


def test_ring_climbs_faster_and_faster() -> None:
    positions, indices = _tree()
    anim = AnimationRegistry.create("ring_burst", positions, indices, climb_s=4.0, seed=1)
    heights = [anim.ring_height(t) for t in (1.0, 2.0, 3.0, 4.0)]
    steps = np.diff([0.0] + heights)
    assert (np.diff(steps) > 0).all() and heights[-1] == pytest.approx(anim.burst_height)
    # While climbing, only LEDs near the ring's height are lit.
    lit = anim.update(3.0, DT).max(axis=1) > 0.05
    assert lit.any() and np.abs(anim.tree.height[lit] - anim.ring_height(3.0)).max() < 600


def test_flat_message_scrolls_right_to_left_and_differs_by_text() -> None:
    positions, indices = _tree()
    a = AnimationRegistry.create("message", positions, indices, text="I", wrap=0, facing_deg=0.0, speed_mm_s=500.0)
    east = positions[:, 0]                                  # "right" for a viewer standing south
    centres = []
    for step in range(0, 60, 10):
        lit = a.update(step * DT, DT).max(axis=1) > 0.3
        if lit.sum() >= 3:
            centres.append(east[lit].mean())
    assert len(centres) >= 3 and centres[-1] < centres[0]   # the letter drifts to the viewer's left
    b = AnimationRegistry.create("message", positions, indices, text="HAPPY XMAS", wrap=1)
    assert b.update(0.0, DT).max() > 0.3
    assert AnimationRegistry.create("message", positions, indices, text="").update(0.0, DT).max() == 0.0


def test_lightning_runs_down_a_route_to_the_ground() -> None:
    positions, indices = _tree()
    anim = AnimationRegistry.create("lightning", positions, indices, rate_hz=0.0, cloud=0.0, flash=0.0, seed=2)
    assert anim.update(0.0, DT).max() == 0.0
    anim.strike()
    lit = np.zeros(len(positions), dtype=bool)
    for step in range(1, 12):
        lit |= anim.update(step * DT, DT).max(axis=1) > 0.5
    assert lit[TRUNK].sum() > 5 and lit[BRANCHES].sum() > 5          # a branch and the trunk below it
    assert anim.tree.height[lit].min() < 300                         # all the way to the ground
    for step in range(12, 80):
        last = anim.update(step * DT, DT)
    assert last.max() < 0.02                                         # and it dies away


def test_baubles_are_spread_out_and_arrangement_is_repeatable() -> None:
    positions, indices = _tree()
    a = AnimationRegistry.create("baubles", positions, indices, count=12, tree_glow=0.0)
    b = AnimationRegistry.create("baubles", positions, indices, count=12, tree_glow=0.0)
    c = AnimationRegistry.create("baubles", positions, indices, count=12, tree_glow=0.0, arrangement=2)
    assert np.array_equal(a.update(0.0, DT), b.update(0.0, DT))
    assert not np.array_equal(a.update(0.0, DT), c.update(0.0, DT))
    lit = a.update(0.0, DT).max(axis=1) > 0.3
    assert lit[BRANCHES].sum() > lit[TRUNK].sum()                    # not bunched on the crowded trunk
