"""Renumber an LED map after LEDs have been cut out of the strings.

When failed LEDs are cut out of a string, every LED after the cut takes a
lower number, so the existing map no longer matches.  Rather than film and
map the whole tree again, a few new videos are enough:

1. Record a few videos (three or so, from different sides) with the locate
   pattern running at the new strip counts, put them in a new project, and run
   Phases 1-3 on it.  Set the project's ``strip_led_counts.json`` to the new
   counts.
2. ``analyse`` resects each new camera against the old map and, for every LED
   seen, finds how many LEDs were removed before it on its string (the
   "shift").  It prints the shift along each string so the cuts can be seen.
3. Write the shifts into ``renumber.json`` in the new project, leaving out the
   stretches where the string was disturbed (see below).
4. ``build`` makes the new map: old positions renumbered by the shifts, and
   the disturbed stretches located afresh from the new videos (triangulated
   where seen from two or more views, placed along the single view's ray
   near its cable neighbours where seen once, and interpolated between
   located neighbours otherwise).

``renumber.json`` in the new project::

    {
      "old_counts": [460, 290, 550, 270],
      "old_map": "../tree/output/led_positions_20261201.csv",
      "extra_map": "../march/output/led_positions.csv",
      "shifts": {
        "1": [[0, null, 0]],
        "2": [[0, 186, 0]],
        "3": [[0, 284, 0], [296, null, 2]],
        "4": [[0, null, 0]]
      }
    }

``old_counts`` are the strip counts when the old map was made.  ``old_map`` is
that map; ``extra_map`` (optional) is an older map of the same tree, aligned
onto the old one, used for LEDs the old map lacks.  Paths are relative to the
new project.  ``shifts`` gives, per string (1-based), ranges of *new* LED
numbers ``[first, last]`` (``null`` for the end of the string) and how many
LEDs were removed before them.  LEDs in no range are treated as disturbed and
located from the new videos only.

Usage (from locate/)::

    uv run python tools/RenumberMap.py analyse tree1205
    uv run python tools/RenumberMap.py analyse tree1205 --show 3:270:310
    uv run python tools/RenumberMap.py build tree1205
    uv run python tools/RenumberMap.py build tree1205 --write ../tree/output/led_positions.csv

``build`` always writes the new project's ``output/led_positions.csv``;
``--write`` also writes the map to another file, such as the old project's map.
"""

from __future__ import annotations

import argparse
import json
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2
import numpy as np
import pandas as pd

from common.config_loader import add_common_arguments, load_config
from methods.parallel import JointSolve as JS

MAX_SHIFT = 90              # largest number of removed LEDs looked for before an LED
FOCALS = (700, 800, 900, 1000, 1100, 1250, 1400)   # focal lengths tried for the first camera fit (px)
FIT_PX = 6.0                # reprojection error for a camera-fit inlier
MATCH_PX = 8.0              # an old position agrees with a new sighting within this
TRI_PX = 6.0                # a triangulated LED is kept if every view is within this
NEIGHBOUR_REACH = 6         # how far along the cable to look for located neighbours
ALIGN_OUTLIER_MM = 150.0    # extra-map LEDs further than this are left out of the alignment fit


def parse_args() -> argparse.Namespace:
    config = load_config()
    parser = argparse.ArgumentParser(description="Renumber an LED map after LEDs were cut out of the strings.")
    parser.add_argument("action", choices=["analyse", "build"])
    add_common_arguments(parser, config, include_video=False)
    parser.add_argument("--show", action="append", default=[],
                        help="analyse: list one stretch LED by LED, as STRING:FIRST:LAST (new numbering)")
    parser.add_argument("--write", type=Path, default=None,
                        help="build: also write the new map here, e.g. the old project's output/led_positions.csv")
    return parser.parse_args()


def load_map(path: Path) -> pd.DataFrame:
    return pd.read_csv(path).set_index("led_index")[["x_mm", "y_mm", "z_mm"]]


def old_positions(rules: dict, project_dir: Path) -> tuple[np.ndarray, np.ndarray]:
    """Positions by old LED number, and their source (0 none, 1 old map, 2 extra map)."""
    old_counts = rules["old_counts"]
    main = load_map(project_dir / rules["old_map"])
    old = np.full((sum(old_counts), 3), np.nan)
    src = np.zeros(sum(old_counts), int)
    if rules.get("extra_map"):
        extra = load_map(project_dir / rules["extra_map"])
        common = main.index.intersection(extra.index)
        A, B = extra.loc[common].to_numpy(float), main.loc[common].to_numpy(float)
        # similarity transform extra -> main (Umeyama), refitting without outliers
        keep = np.ones(len(A), bool)
        for _ in range(3):
            a, b = A[keep], B[keep]
            ma, mb = a.mean(0), b.mean(0)
            U, S, Vt = np.linalg.svd((b - mb).T @ (a - ma))
            D = np.diag([1, 1, np.sign(np.linalg.det(U @ Vt))])
            R = U @ D @ Vt
            s = (S * np.diag(D)).sum() / ((a - ma) ** 2).sum()
            res = np.linalg.norm((s * (R @ (A - ma).T).T + mb) - B, axis=1)
            keep = res < ALIGN_OUTLIER_MM
        print(f"Extra map aligned on {len(common)} common LEDs: scale {s:.3f}, median residual "
              f"{np.median(res):.0f} mm, {int((~keep).sum())} over {ALIGN_OUTLIER_MM:.0f} mm")
        moved = s * (R @ (extra.to_numpy(float) - ma).T).T + mb
        old[extra.index] = moved
        src[extra.index] = 2
    old[main.index] = main.to_numpy()
    src[main.index] = 1
    print(f"Old map: {int((src == 1).sum())} LEDs, {int((src == 2).sum())} more from the extra map, "
          f"{int((src == 0).sum())} without a position")
    return old, src


def sightings_and_cameras(config: dict, project_dir: Path, intermediate: Path, scale: float, rules: dict,
                          new_counts: list[int], old: np.ndarray, src: np.ndarray) -> tuple[pd.DataFrame, dict, pd.DataFrame]:
    """The new videos' sightings, a camera fitted to each, and the best shift for each LED seen."""
    old_counts = rules["old_counts"]
    old_start, new_start = np.cumsum([0] + old_counts), np.cumsum([0] + new_counts)
    sight, cams = [], {}
    for v in config["videos"]:
        stem = Path(v["filename"]).stem
        d = pd.read_csv(intermediate / f"{stem}_ph3_led_positions_2d_voted.csv")
        d = d[d.led_index < sum(new_counts)].copy()
        d["strip"] = np.searchsorted(new_start, d.led_index, side="right") - 1
        d["local"] = d.led_index - new_start[d.strip]
        d["stem"] = stem
        cap = cv2.VideoCapture(str(project_dir / v["filename"]))
        W, H = float(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), float(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        cap.release()
        if W <= 0 or H <= 0:
            raise SystemExit(f"Cannot read the frame size of {v['filename']}")
        # Phase 3 positions are in processing-scale pixels
        W, H = W * scale, H * scale
        # Fit the camera assuming no shift, on old-map positions only; RANSAC drops the shifted ones
        guess = old_start[d.strip] + d.local
        ok = (d.local < np.array(old_counts)[d.strip]) & (src[np.minimum(guess, len(src) - 1)] == 1) & (d.category == "accepted")
        P, uv = old[guess[ok]], d.loc[ok, ["pixel_x", "pixel_y"]].to_numpy(float)
        best = None
        for f in FOCALS:
            K = np.array([[f, 0, W / 2], [0, f, H / 2], [0, 0, 1.0]])
            good, rvec, tvec, inl = cv2.solvePnPRansac(P, uv, K, None, iterationsCount=3000,
                                                       reprojectionError=FIT_PX, flags=cv2.SOLVEPNP_EPNP)
            if good and inl is not None and (best is None or len(inl) > best[0]):
                best = (len(inl), f, rvec, tvec, inl.ravel())
        if best is None:
            raise SystemExit(f"{stem}: could not fit the camera against the old map")
        _, f, rvec, tvec, inl = best
        Rm = cv2.Rodrigues(rvec)[0]
        cam = JS.Camera((-Rm.T @ tvec).ravel(), Rm, float(f), W / 2, H / 2)
        for _ in range(3):
            cam = JS.resect(cam, P[inl], uv[inl, 0], uv[inl, 1], fit_focal=True)
            x, y, _ = cam.project(P)
            err = np.hypot(x - uv[:, 0], y - uv[:, 1])
            inl = np.flatnonzero(err < FIT_PX)
        sm = JS.camera_summary(cam)
        print(f"{stem}: {len(d)} sightings, {int(ok.sum())} tried unshifted, {len(inl)} fit "
              f"({np.median(err[inl]):.1f} px) | focal {cam.focal:.0f} bearing {sm['angle_deg']:.0f} "
              f"dist {sm['distance_mm']:.0f} height {sm['height_mm']:.0f}")
        cams[stem] = cam
        # error of each sighting against old LED (string, number + k)
        E = np.full((len(d), MAX_SHIFT + 1), np.nan)
        for k in range(MAX_SHIFT + 1):
            j = d.local.to_numpy() + k
            valid = j < np.array(old_counts)[d.strip.to_numpy()]
            g = old_start[d.strip.to_numpy()] + np.where(valid, j, 0)
            x, y, _ = cam.project(np.nan_to_num(old[g]))
            e = np.hypot(x - d.pixel_x.to_numpy(), y - d.pixel_y.to_numpy())
            e[~valid | (src[g] == 0)] = np.nan
            E[:, k] = e
        d["E"] = list(E)
        sight.append(d)

    s_all = pd.concat(sight, ignore_index=True)
    rows = []
    for (strip, local), g in s_all.groupby(["strip", "local"]):
        E = np.vstack(g.E.to_numpy())
        with np.errstate(all="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)          # shifts no view could test
            med = np.nanmedian(np.minimum(E, 60.0), axis=0)        # robust across views
        if np.all(np.isnan(med)):
            rows.append((strip, local, -1, np.nan, len(g), np.nan))
            continue
        k = int(np.nanargmin(med))
        second = np.nanmin(np.where(np.arange(MAX_SHIFT + 1) == k, np.nan, med)) if np.sum(~np.isnan(med)) > 1 else np.nan
        rows.append((strip, local, k, med[k], len(g), second))
    shifts = pd.DataFrame(rows, columns=["strip", "local", "k", "err", "views", "second"])
    return s_all.drop(columns="E"), cams, shifts


def view_ray(cam: JS.Camera, u: float, v: float) -> tuple[np.ndarray, np.ndarray]:
    dirc = cam.rotation.T @ np.array([(u - cam.cx) / cam.focal, (v - cam.cy) / cam.focal, 1.0])
    return cam.position, dirc / np.linalg.norm(dirc)


def reprojection(cams: dict, p: np.ndarray, g: pd.DataFrame) -> float:
    """Worst error over the views of an LED, for a 3D point (px)."""
    errs = []
    for _, s in g.iterrows():
        x, y, _ = cams[s.stem].project(p[None, :])
        errs.append(float(np.hypot(x[0] - s.pixel_x, y[0] - s.pixel_y)))
    return max(errs)


def triangulate_all(sight: pd.DataFrame, cams: dict) -> dict:
    """Point nearest the rays, and its worst reprojection error, for every LED seen in two or more views."""
    tri = {}
    for key, g in sight.groupby(["strip", "local"]):
        if len(g) < 2:
            continue
        A, b = np.zeros((3, 3)), np.zeros(3)
        for _, s in g.iterrows():
            o, v = view_ray(cams[s.stem], s.pixel_x, s.pixel_y)
            M = np.eye(3) - np.outer(v, v)
            A += M
            b += M @ o
        p = np.linalg.solve(A, b)
        tri[key] = (p, reprojection(cams, p, g))
    return tri


def shift_lookup(rules: dict):
    """shift_of(strip, local): LEDs removed before it, or None where the string was disturbed."""
    table = {int(k) - 1: v for k, v in rules["shifts"].items()}

    def shift_of(strip: int, local: int) -> int | None:
        for first, last, k in table.get(strip, []):
            if local >= first and (last is None or local <= last):
                return int(k)
        return None
    return shift_of


def analyse(shifts: pd.DataFrame, sight: pd.DataFrame, cams: dict, old: np.ndarray, src: np.ndarray,
            rules: dict, new_counts: list[int], show: list[str]) -> None:
    old_counts = rules["old_counts"]
    old_start = np.cumsum([0] + old_counts)
    for strip in range(len(new_counts)):
        g = shifts[shifts.strip == strip].sort_values("local")
        print(f"\nstring {strip + 1}: {len(g)} of {new_counts[strip]} LEDs seen (old count {old_counts[strip]})")
        good = g[g.err < MATCH_PX]
        runs = []          # [shift, first, last, count] over confidently matched LEDs
        for _, row in good.iterrows():
            if runs and runs[-1][0] == row.k:
                runs[-1][2] = int(row.local)
                runs[-1][3] += 1
            else:
                runs.append([int(row.k), int(row.local), int(row.local), 1])
        for k, a, b, n in runs:
            if n >= 3:
                print(f"   new {a:4d}-{b:4d}: shift {k:2d}  ({n} LEDs matched)")
        odd = sum(n for k, a, b, n in runs if n < 3)
        print(f"   matched within {MATCH_PX:.0f} px: {len(good)}, in short runs: {odd}, "
              f"unmatched (or no old position): {len(g) - len(good)}")

    if not show:
        return
    tri = triangulate_all(sight, cams)
    for spec in show:
        s, lo, hi = map(int, spec.split(":"))
        strip = s - 1
        print(f"\nstring {s}, new {lo}-{hi}:  new | views | best shift (px, runner-up px) | "
              f"nearest old LED to the triangulated point: old number (mm) -> implied shift [map]")
        cand = np.arange(old_start[strip], old_start[strip + 1])
        cand = cand[src[cand] > 0]
        for local in range(lo, hi + 1):
            row = shifts[(shifts.strip == strip) & (shifts.local == local)]
            if not len(row):
                print(f"  {local:4d} | not seen")
                continue
            row = row.iloc[0]
            txt = f"  {local:4d} |  {int(row.views)}  | {int(row.k):3d} ({row.err:5.1f}, {row.second:5.1f})"
            if (strip, local) in tri and tri[(strip, local)][1] < TRI_PX:
                p = tri[(strip, local)][0]
                dist = np.linalg.norm(old[cand] - p, axis=1)
                i = int(np.argmin(dist))
                txt += (f" | {cand[i] - old_start[strip]:4d} ({dist[i]:4.0f} mm) -> "
                        f"{cand[i] - old_start[strip] - local:3d} [{'old' if src[cand[i]] == 1 else 'extra'}]")
            print(txt)


def build(sight: pd.DataFrame, cams: dict, old: np.ndarray, src: np.ndarray, rules: dict,
          new_counts: list[int]) -> pd.DataFrame:
    old_counts = rules["old_counts"]
    old_start, new_start = np.cumsum([0] + old_counts), np.cumsum([0] + new_counts)
    shift_of = shift_lookup(rules)
    tri = triangulate_all(sight, cams)
    rows: dict = {}          # (strip, local) -> (xyz, source)
    seen = {(s, l): g for (s, l), g in sight.groupby(["strip", "local"])}

    # Old position under the known shift, unless the new videos contradict it
    for strip in range(len(new_counts)):
        for local in range(new_counts[strip]):
            k = shift_of(strip, local)
            if k is None or local + k >= old_counts[strip]:
                continue
            g_old = old_start[strip] + local + k
            if src[g_old] != 1:
                continue
            if (strip, local) in seen and reprojection(cams, old[g_old], seen[(strip, local)]) >= MATCH_PX:
                continue
            rows[(strip, local)] = (old[g_old], "december" if (strip, local) in seen else "december_unseen")

    # Triangulated from the new videos
    for key, (p, err) in tri.items():
        if key not in rows and err < TRI_PX:
            rows[key] = (p, "triangulated")

    def neighbours_target(strip: int, local: int):
        below = next(((local - i, rows[(strip, local - i)][0]) for i in range(1, NEIGHBOUR_REACH + 1)
                      if (strip, local - i) in rows), None)
        above = next(((local + i, rows[(strip, local + i)][0]) for i in range(1, NEIGHBOUR_REACH + 1)
                      if (strip, local + i) in rows), None)
        if below and above:
            t = (local - below[0]) / (above[0] - below[0])
            return below[1] * (1 - t) + above[1] * t, True
        if below or above:
            return (below or above)[1], False
        return None, False

    # Seen in one view: the point on its ray nearest where its cable neighbours say it should be
    single = {}
    for key, g in seen.items():
        if key in rows:
            continue
        target, _ = neighbours_target(*key)
        if target is None:
            continue
        best = None          # where views disagree, trust the one whose ray passes nearest the neighbours
        for _, s in g.iterrows():
            o, v = view_ray(cams[s.stem], s.pixel_x, s.pixel_y)
            p = o + v * float((target - o) @ v)
            if best is None or np.linalg.norm(p - target) < best[0]:
                best = (np.linalg.norm(p - target), p)
        single[key] = best[1]
    for key, p in single.items():
        rows[key] = (p, "single_view")

    # Unseen LEDs in disturbed stretches: between two located neighbours
    filled = {}
    for strip in range(len(new_counts)):
        for local in range(new_counts[strip]):
            if (strip, local) in rows or shift_of(strip, local) is not None:
                continue
            target, both = neighbours_target(strip, local)
            if both:
                filled[(strip, local)] = target
    for key, p in filled.items():
        rows[key] = (p, "interpolated")

    out = pd.DataFrame([dict(led_index=int(new_start[s] + l), x_mm=round(p[0], 1), y_mm=round(p[1], 1),
                             z_mm=round(p[2], 1), source=name, strip=s + 1, strip_index=l)
                        for (s, l), (p, name) in rows.items()]).sort_values("led_index")
    print(f"\nLEDs in new map: {len(out)} of {sum(new_counts)}")
    print(out.groupby(["strip", "source"]).size().unstack(fill_value=0))

    # Checks: every sighting against the new map, and spacing along the cable
    P = out.set_index(["strip", "strip_index"])[["x_mm", "y_mm", "z_mm"]]
    errs, unplaced = [], 0
    for (s, l), g in seen.items():
        if (s + 1, l) in P.index:
            errs.append(reprojection(cams, P.loc[(s + 1, l)].to_numpy(float), g))
        else:
            unplaced += 1
    errs = np.array(errs)
    print(f"\nSightings check: {len(errs)} seen LEDs placed, worst-view error median {np.median(errs):.1f} px, "
          f"p90 {np.percentile(errs, 90):.1f}, over {MATCH_PX:.0f} px: {int((errs > MATCH_PX).sum())}; "
          f"seen but not placed: {unplaced}")
    for s in range(len(new_counts)):
        g = out[out.strip == s + 1]
        step = np.linalg.norm(np.diff(g[["x_mm", "y_mm", "z_mm"]].to_numpy(float), axis=0), axis=1) / np.diff(g.strip_index)
        print(f"string {s + 1}: cable step median {np.median(step):.0f} mm, "
              f"steps over 200 mm per LED: {int((step > 200).sum())} of {len(step)}")
    return out


def main() -> int:
    args = parse_args()
    cfg = load_config()
    project_dir = args.projects_root / args.project
    intermediate = project_dir / cfg.get("post_processing.intermediate_subdir", "intermediate")
    rules_path = project_dir / "renumber.json"
    if not rules_path.exists():
        print(f"ERROR: {rules_path} not found (see the description at the top of this file)")
        return 1
    rules = json.loads(rules_path.read_text())
    config = json.loads((project_dir / "config.json").read_text())
    new_counts = json.loads((project_dir / "strip_led_counts.json").read_text())

    old, src = old_positions(rules, project_dir)
    scale = float(cfg.get("post_processing.phase1.processing_scale", 0.5))
    sight, cams, shifts = sightings_and_cameras(config, project_dir, intermediate, scale, rules, new_counts, old, src)
    if args.action == "analyse":
        analyse(shifts, sight, cams, old, src, rules, new_counts, args.show)
        return 0

    out = build(sight, cams, old, src, rules, new_counts)
    dest = project_dir / cfg.get("post_processing.output_subdir", "output") / "led_positions.csv"
    dest.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(dest, index=False)
    print(f"\nWrote {dest}")
    if args.write:
        out.to_csv(args.write, index=False)
        print(f"Wrote {args.write}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
