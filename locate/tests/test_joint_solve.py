"""Tests for the joint (bundle adjustment) solve used by Phase 4."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from methods.parallel import JointSolve as JS

IMAGE = (720.0, 960.0)
LOWEST, HIGHEST = 300.0, 3300.0
N_LEDS = 160


def _tree():
    """A spiral of LEDs 70–125 mm apart, on one strip."""
    i = np.arange(N_LEDS)
    angle = i * 0.35
    radius = 350.0 - 1.0 * i
    z = np.linspace(LOWEST, HIGHEST, N_LEDS)
    return np.column_stack([radius * np.cos(angle), radius * np.sin(angle), z])


def _true_camera(angle_deg, distance, height):
    return JS.look_at_camera(angle_deg, distance, height, 1800.0, 800.0, IMAGE[0] / 2, IMAGE[1] / 2)


def _scene(seed=1):
    rng = np.random.default_rng(seed)
    P = _tree()
    # Where the cameras really were vs what was written in the config.
    real = [(8.0, 5200.0, 1150.0), (84.0, 5600.0, 1250.0), (187.0, 4900.0, 1300.0), (262.0, 5300.0, 1200.0)]
    configured = [(0.0, 4000.0, 1400.0), (90.0, 4000.0, 1400.0), (180.0, 4000.0, 1400.0), (270.0, 4000.0, 1400.0)]
    rows = []
    for cam_index, (angle, dist, height) in enumerate(real):
        cam = _true_camera(angle, dist, height)
        px, py, _ = cam.project(P)
        th = np.deg2rad(angle)
        facing = P[:, 0] * np.sin(th) - P[:, 1] * np.cos(th) > -80.0    # near side of the tree
        for led in np.flatnonzero(facing):
            rows.append((led, cam_index, px[led] + rng.normal(0, 0.3), py[led] + rng.normal(0, 0.3)))
    obs = np.array(rows)
    nominal = []
    for cam_index, (angle, dist, height) in enumerate(configured):
        sel = obs[:, 1] == cam_index
        nominal.append(JS.initial_camera(obs[sel, 2], obs[sel, 3], angle, dist, height, LOWEST, HIGHEST, IMAGE))
    return P, obs, nominal


def _align(solved, truth):
    """Best rotation + translation + scale of *solved* onto *truth*; returns per-point error."""
    a, b = solved - solved.mean(0), truth - truth.mean(0)
    u, s, vt = np.linalg.svd(a.T @ b)
    d = np.sign(np.linalg.det(u @ vt))
    r = u @ np.diag([1, 1, d]) @ vt
    scale = (s * [1, 1, d]).sum() / (a ** 2).sum()
    return np.linalg.norm(scale * a @ r - b, axis=1), scale


def test_cable_pairs_respect_strips_and_gaps():
    pairs = JS.cable_pairs(np.array([0, 1, 2, 5, 40]), [3, 60], max_gap=20)
    assert pairs == [(0, 1, 1), (1, 2, 1)]          # 2→5 crosses strips; 5→40 is too long a gap


def test_solve_tree_recovers_shape_with_wrong_camera_config():
    truth, obs, nominal = _scene()
    led_rows = obs[:, 0].astype(int)
    start = truth * [0.8, 0.8, 1.0] + np.random.default_rng(2).normal(0, 150.0, truth.shape)
    solved, cams, stats = JS.solve_tree(
        np.arange(N_LEDS), start, led_rows, obs[:, 1].astype(int), obs[:, 2], obs[:, 3],
        np.ones(len(obs)), nominal, [N_LEDS], 170.0, LOWEST, HIGHEST)

    seen_by = np.bincount(led_rows, minlength=N_LEDS)
    err, scale = _align(solved[seen_by >= 2], truth[seen_by >= 2])
    assert np.median(err) < 10.0
    assert np.percentile(err, 95) < 40.0
    assert 0.9 < scale < 1.1                         # overall size comes from the configured heights
    assert stats["pairs_over_limit"] == 0
    # The cameras were configured 90° apart; really they were 76°, 103° and 75° apart.
    angles = [JS.camera_summary(c)["angle_deg"] for c in cams]
    for got, want in zip(np.diff(angles), [76.0, 103.0, 75.0]):
        assert abs(got - want) < 5.0


def test_wrongly_identified_led_is_pulled_back_to_its_neighbours():
    truth, obs, nominal = _scene()
    obs = obs.copy()
    led_rows = obs[:, 0].astype(int)
    victim = 80
    sel = led_rows == victim
    obs[sel, 2] += 150.0                              # every sighting of this LED is 150 px out
    solved, _, _ = JS.solve_tree(
        np.arange(N_LEDS), truth.copy(), led_rows, obs[:, 1].astype(int), obs[:, 2], obs[:, 3],
        np.ones(len(obs)), nominal, [N_LEDS], 170.0, LOWEST, HIGHEST)
    assert np.linalg.norm(solved[victim] - solved[victim - 1]) < 200.0
    assert np.linalg.norm(solved[victim] - solved[victim + 1]) < 200.0
