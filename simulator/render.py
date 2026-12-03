"""Render an animation on a project's LED map to image files, without a window or the tree.

Writes a contact sheet: one column per moment in time, one row per viewpoint,
so the whole course of a pattern can be checked at a glance.  Optionally also
writes a video of it.

Run from ``server/`` (its environment has everything needed):

    uv run python ../simulator/render.py tree blaze
    uv run python ../simulator/render.py tree drips --seconds 6 --param rate_hz=10 --video drips.mp4

Views are straight-on (no perspective): ``south`` is the tree seen by someone
standing south of it (east on the right), ``east`` by someone standing east of
it (north on the right), ``top`` is looking down (north up).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from patterns import AnimationRegistry  # noqa: E402
from patterns.led_map import load_led_map  # noqa: E402

# view name -> (map axis shown left-to-right, sign, map axis shown bottom-to-top, sign)
VIEWS = {
    "south": (0, 1.0, 2, 1.0),
    "north": (0, -1.0, 2, 1.0),
    "east": (1, 1.0, 2, 1.0),
    "west": (1, -1.0, 2, 1.0),
    "top": (0, 1.0, 1, 1.0),
}
MARGIN_PX = 14
DOT_RADIUS_PX = 2
UNLIT = 0.07          # brightness of an unlit LED, so the shape of the tree stays visible


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Render an animation on a project's LED map to image files")
    parser.add_argument("project", help="Project name (folder under projects/)")
    parser.add_argument("animation", help="Animation name; see --list")
    parser.add_argument("--param", action="append", default=[], metavar="NAME=VALUE",
                        help="Animation parameter; VALUE is JSON, e.g. rate_hz=10 or base_color=[255,0,0]. Repeatable")
    parser.add_argument("--seconds", type=float, default=8.0, help="Length of animation to render (default 8)")
    parser.add_argument("--start", type=float, default=0.0, help="Seconds to run before the first frame shown (default 0)")
    parser.add_argument("--frames", type=int, default=8, help="Moments shown on the contact sheet (default 8)")
    parser.add_argument("--views", default="south,east", help=f"Comma-separated views from {', '.join(VIEWS)} (default south,east)")
    parser.add_argument("--fps", type=float, default=30.0, help="Animation update rate, and video frame rate (default 30)")
    parser.add_argument("--px-per-m", type=float, default=90.0, help="Image scale (default 90 pixels per metre)")
    parser.add_argument("--out", help="Contact sheet file (default: <animation>.png in the project's output folder)")
    parser.add_argument("--video", help="Also write a video of the animation to this file (.mp4)")
    parser.add_argument("--list", action="store_true", help="List the animations and exit")
    return parser.parse_args()


class View:
    """Places the LEDs on a tile for one viewpoint, and draws them."""

    def __init__(self, name: str, positions: np.ndarray, px_per_mm: float) -> None:
        across_axis, across_sign, up_axis, up_sign = VIEWS[name]
        across = positions[:, across_axis] * across_sign
        up = positions[:, up_axis] * up_sign
        self.name = name
        self.width = int(np.ceil((across.max() - across.min()) * px_per_mm)) + 2 * MARGIN_PX
        self.height = int(np.ceil((up.max() - up.min()) * px_per_mm)) + 2 * MARGIN_PX
        self.x = np.round((across - across.min()) * px_per_mm).astype(int) + MARGIN_PX
        self.y = self.height - 1 - (np.round((up - up.min()) * px_per_mm).astype(int) + MARGIN_PX)

    def draw(self, rgb: np.ndarray) -> np.ndarray:
        """Image (BGR uint8) of the LEDs lit with *rgb* (N, 3) in [0, 1]."""
        light = np.zeros((self.height, self.width, 3), dtype=np.float32)
        # Dimmest first, so a bright LED is not hidden by a dark one in front of it.
        shown = np.maximum(rgb, UNLIT)
        for i in np.argsort(shown.max(axis=1)):
            colour = tuple(float(c) for c in shown[i, ::-1])
            cv2.circle(light, (int(self.x[i]), int(self.y[i])), DOT_RADIUS_PX, colour, -1, cv2.LINE_AA)
        glow = cv2.GaussianBlur(light, (0, 0), 5.0)
        image = np.clip(light + 1.5 * glow, 0.0, 1.0) ** 0.6   # lift the dim end, as the eye does
        return (image * 255.0).astype(np.uint8)


def to_rgb(output: np.ndarray) -> np.ndarray:
    output = np.asarray(output, dtype=np.float32)
    if output.ndim == 1:
        output = np.repeat(output[:, None], 3, axis=1)
    return np.clip(output, 0.0, 1.0)


def main() -> int:
    args = parse_args()
    if args.list:
        print("\n".join(AnimationRegistry.names()))
        return 0

    project_dir = REPO_ROOT / "projects" / args.project
    led_map = load_led_map(project_dir / "output" / "led_positions.csv")
    params = {}
    for item in args.param:
        name, _, value = item.partition("=")
        try:
            params[name] = json.loads(value)
        except json.JSONDecodeError:
            params[name] = value
    animation = AnimationRegistry.create(args.animation, led_map.positions, led_map.indices, **params)

    view_names = [v.strip() for v in args.views.split(",") if v.strip()]
    unknown = [v for v in view_names if v not in VIEWS]
    if unknown:
        print(f"Unknown view(s): {', '.join(unknown)}.  Choose from {', '.join(VIEWS)}")
        return 1
    views = [View(name, led_map.positions, args.px_per_m / 1000.0) for name in view_names]

    dt = 1.0 / args.fps
    total_steps = int(round((args.start + args.seconds) * args.fps))
    first_step = int(round(args.start * args.fps))
    shown_steps = set(np.linspace(first_step, total_steps - 1, max(1, args.frames)).round().astype(int).tolist())

    writer = None
    if args.video:
        size = (sum(v.width for v in views), max(v.height for v in views))
        writer = cv2.VideoWriter(args.video, cv2.VideoWriter_fourcc(*"mp4v"), args.fps, size)

    def side_by_side(rgb: np.ndarray) -> np.ndarray:
        tall = max(v.height for v in views)
        tiles = [cv2.copyMakeBorder(v.draw(rgb), tall - v.height, 0, 0, 0, cv2.BORDER_CONSTANT) for v in views]
        return np.hstack(tiles)

    columns = []
    lit_counts = []
    for step in range(total_steps):
        elapsed = step * dt
        rgb = to_rgb(animation.update(elapsed, dt if step else 0.0))
        if step < first_step:
            continue
        lit_counts.append(int((rgb.max(axis=1) > 0.05).sum()))
        if writer is not None:
            writer.write(side_by_side(rgb))
        if step in shown_steps:
            tiles = [v.draw(rgb) for v in views]
            wide = max(t.shape[1] for t in tiles)
            tiles = [cv2.copyMakeBorder(t, 0, 0, 0, wide - t.shape[1], cv2.BORDER_CONSTANT) for t in tiles]
            column = np.vstack(tiles)
            cv2.putText(column, f"{elapsed:.1f}s", (4, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (200, 200, 200), 1, cv2.LINE_AA)
            columns.append(column)
    if writer is not None:
        writer.release()

    sheet = np.hstack(columns)
    out = Path(args.out) if args.out else project_dir / "output" / f"{args.animation}.png"
    cv2.imwrite(str(out), sheet)
    print(f"{args.animation} on {len(led_map)} LEDs: lit at once min {min(lit_counts)}, "
          f"median {int(np.median(lit_counts))}, max {max(lit_counts)}")
    print(f"Contact sheet ({', '.join(view_names)} top to bottom): {out}")
    if args.video:
        print(f"Video: {args.video}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
