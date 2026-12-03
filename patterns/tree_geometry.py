"""Tree-shaped coordinates for the located LEDs, shared by the patterns.

The LEDs are not a grid: about a quarter of them crowd the trunk, the rest
are strung along branches with gaps between them.  A pattern therefore cannot
ask for "the LED at this point".  It can use any of three descriptions of
where an LED is, all computed here once per map:

* **space** - ``positions``, plus ``height``, ``radius`` and ``angle`` about
  the trunk axis.  For effects defined everywhere and sampled at the LEDs.
* **tree** - ``path_mm``, the distance from the ground travelling LED to LED,
  and ``parent``, the next LED on the way down.  For effects that follow the
  tree: growing out along the branches, running down to the ground.
* **neighbours** - ``neighbours``, the LEDs within reach of each LED.

``density``, ``weight`` and ``evenness`` let a pattern allow for the crowded
trunk.
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass
from functools import cached_property

import numpy as np

NEIGHBOUR_RADIUS_MM = 200.0   # LEDs this close are neighbours
CABLE_LINK_MM = 400.0         # ...and so are LEDs next to each other on the cable, up to this far apart
CABLE_MAX_INDEX_GAP = 3       # "next to each other" allows for this many unlocated LEDs between
DENSITY_RADIUS_MM = 250.0     # density = number of LEDs within this distance
ROOT_BAND_MM = 300.0          # LEDs this close to the lowest one count as at the ground
TRUNK_HEIGHT_FRACTION = 0.35  # the trunk axis is taken from the LEDs below this fraction of the height


@dataclass(frozen=True, eq=False)
class TreeGeometry:
    positions: np.ndarray        # (N, 3) x, y, z in mm
    indices: np.ndarray          # (N,) LED index of each row
    axis_xy: np.ndarray          # (2,) x, y of the trunk axis
    height: np.ndarray           # (N,) mm above the lowest LED
    radius: np.ndarray           # (N,) horizontal mm from the trunk axis
    angle: np.ndarray            # (N,) radians round the trunk, anticlockwise from +x seen from above
    neighbours: list             # N arrays of neighbouring rows
    density: np.ndarray          # (N,) LEDs within DENSITY_RADIUS_MM, itself included
    path_mm: np.ndarray          # (N,) distance from the ground along the tree
    parent: np.ndarray           # (N,) row of the next LED towards the ground, -1 at the ground

    def __len__(self) -> int:
        return len(self.positions)

    @cached_property
    def weight(self) -> np.ndarray:
        """Chance of picking each LED so that picks are even through space, not per LED (sums to 1)."""
        w = 1.0 / np.maximum(self.density, 1.0)
        return w / w.sum() if len(w) else w

    @cached_property
    def tips(self) -> np.ndarray:
        """Rows that no other LED's route to the ground passes through: the ends of branches."""
        is_parent = np.zeros(len(self), dtype=bool)
        is_parent[self.parent[self.parent >= 0]] = True
        return np.flatnonzero(~is_parent)

    def evenness(self, amount: float = 1.0) -> np.ndarray:
        """Brightness factor in (0, 1] that dims crowded LEDs.

        LEDs no denser than the median keep full brightness.  With ``amount``
        1 an area twice as dense is dimmed to half, so it gives out the same
        light; 0 turns the correction off.
        """
        if not len(self):
            return np.ones(0, dtype=np.float32)
        ratio = np.minimum(1.0, np.median(self.density) / self.density)
        return (ratio ** max(0.0, amount)).astype(np.float32)

    def route_to_ground(self, row: int) -> np.ndarray:
        """Rows from *row* down to the ground, following ``parent``."""
        route = [int(row)]
        while self.parent[route[-1]] >= 0:
            route.append(int(self.parent[route[-1]]))
        return np.array(route, dtype=np.int64)


def build_tree_geometry(positions: np.ndarray, indices: np.ndarray | None = None) -> TreeGeometry:
    pos = np.asarray(positions, dtype=float).reshape(-1, 3)
    n = len(pos)
    idx = np.arange(n, dtype=np.int64) if indices is None else np.asarray(indices, dtype=np.int64)
    if n == 0:
        empty = np.zeros(0)
        return TreeGeometry(pos, idx, np.zeros(2), empty, empty, empty, [], empty, empty, np.zeros(0, dtype=np.int64))

    height = pos[:, 2] - pos[:, 2].min()
    low = height <= TRUNK_HEIGHT_FRACTION * height.max()
    axis_xy = np.median(pos[low if low.sum() >= 3 else slice(None), :2], axis=0)
    offset = pos[:, :2] - axis_xy
    radius = np.hypot(offset[:, 0], offset[:, 1])
    angle = np.arctan2(offset[:, 1], offset[:, 0])

    p32 = pos.astype(np.float32)
    dist = np.linalg.norm(p32[:, None, :] - p32[None, :, :], axis=2)
    density = (dist <= DENSITY_RADIUS_MM).sum(axis=1).astype(np.float32)

    linked = dist <= NEIGHBOUR_RADIUS_MM
    np.fill_diagonal(linked, False)
    order = np.argsort(idx)
    a, b = order[:-1], order[1:]
    on_cable = (idx[b] - idx[a] <= CABLE_MAX_INDEX_GAP) & (dist[a, b] <= CABLE_LINK_MM)
    linked[a[on_cable], b[on_cable]] = True
    linked[b[on_cable], a[on_cable]] = True
    neighbours = [np.flatnonzero(row) for row in linked]

    # Shortest route from the ground to every LED.  Where the LEDs fall into
    # separate clumps, the nearest pair across the gap is joined.
    path = np.full(n, np.inf)
    parent = np.full(n, -1, dtype=np.int64)
    reached = np.zeros(n, dtype=bool)
    roots = np.flatnonzero(height <= ROOT_BAND_MM)
    path[roots] = height[roots]
    heap = [(float(path[r]), int(r)) for r in roots]
    heapq.heapify(heap)
    while True:
        while heap:
            d, u = heapq.heappop(heap)
            if reached[u]:
                continue
            reached[u] = True
            near = neighbours[u]
            via = d + dist[u, near]
            closer = via < path[near]
            for v, nd in zip(near[closer], via[closer]):
                path[v] = nd
                parent[v] = u
                heapq.heappush(heap, (float(nd), int(v)))
        if reached.all():
            break
        inside, outside = np.flatnonzero(reached), np.flatnonzero(~reached)
        gap = dist[np.ix_(inside, outside)]
        i, o = np.unravel_index(int(np.argmin(gap)), gap.shape)
        u, v = int(inside[i]), int(outside[o])
        neighbours[u] = np.append(neighbours[u], v)
        neighbours[v] = np.append(neighbours[v], u)
        path[v] = path[u] + dist[u, v]
        parent[v] = u
        heapq.heappush(heap, (float(path[v]), v))

    return TreeGeometry(pos, idx, axis_xy, height, radius, angle, neighbours, density, path, parent)


_cache: dict[tuple, TreeGeometry] = {}


def get_tree_geometry(positions: np.ndarray, indices: np.ndarray | None = None) -> TreeGeometry:
    """:func:`build_tree_geometry`, remembered for the last few maps (it takes a moment to build)."""
    pos = np.ascontiguousarray(positions, dtype=float)
    key = (pos.shape, hash(pos.tobytes()), None if indices is None else hash(np.asarray(indices).tobytes()))
    if key not in _cache:
        if len(_cache) >= 4:
            _cache.pop(next(iter(_cache)))
        _cache[key] = build_tree_geometry(pos, indices)
    return _cache[key]


class ValueNoise:
    """Smooth random field in 3D, values in [0, 1], repeating every *size* units."""

    def __init__(self, seed: int = 0, size: int = 32) -> None:
        self.size = size
        self.grid = np.random.default_rng(seed).random((size, size, size)).astype(np.float32)

    def __call__(self, points: np.ndarray) -> np.ndarray:
        p = np.asarray(points, dtype=np.float32)
        cell = np.floor(p)
        f = p - cell
        f = f * f * (3.0 - 2.0 * f)
        i0 = cell.astype(np.int64) % self.size
        i1 = (i0 + 1) % self.size
        g = self.grid
        x0, y0, z0, x1, y1, z1 = i0[:, 0], i0[:, 1], i0[:, 2], i1[:, 0], i1[:, 1], i1[:, 2]
        fx, fy, fz = f[:, 0], f[:, 1], f[:, 2]
        low = (g[x0, y0, z0] * (1 - fx) + g[x1, y0, z0] * fx) * (1 - fy) + (g[x0, y1, z0] * (1 - fx) + g[x1, y1, z0] * fx) * fy
        high = (g[x0, y0, z1] * (1 - fx) + g[x1, y0, z1] * fx) * (1 - fy) + (g[x0, y1, z1] * (1 - fx) + g[x1, y1, z1] * fx) * fy
        return low * (1 - fz) + high * fz
