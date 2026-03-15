"""InspectPh4 for parallel binary-encoded LED identification.

Reads the 3D LED positions CSV produced by PostProcPh4 and shows:
  - 3D scatter plots (XY top-down, XZ front, YZ side)
  - Confidence distribution
  - Camera coverage analysis
  - Height distribution

Uses matplotlib only (no open3d dependency).

Usage:
    python -m methods.parallel.InspectPh4 parallelTree1
    python -m methods.parallel.InspectPh4 parallelTree1 --save
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from common.config_loader import load_config, add_common_arguments


def parse_args() -> argparse.Namespace:
    config = load_config()
    parser = argparse.ArgumentParser(
        description="Parallel LED identification — Inspect Phase 4 (3D point cloud)",
    )
    add_common_arguments(parser, config, include_video=False)

    output_subdir_default = config.get("post_processing.output_subdir", "output")
    output_filename_default = config.get("post_processing.output_filename", "led_positions.csv")

    parser.add_argument(
        "--output", type=Path, default=None,
        help=f"Path to led_positions.csv (default: <project>/{output_subdir_default}/{output_filename_default})",
    )
    parser.add_argument(
        "--save", action="store_true",
        help="Save plots as PNG files instead of showing interactively",
    )
    return parser.parse_args()


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------

def analyse_ph4(df: pd.DataFrame) -> dict:
    """Extract summary statistics from the 3D LED positions CSV."""
    total = len(df)

    conf = df["confidence"]
    conf_stats = {
        "mean": float(conf.mean()),
        "median": float(conf.median()),
        "std": float(conf.std()) if total > 1 else 0.0,
    }

    high = int((conf > 0.7).sum())
    med = int(((conf > 0.5) & (conf <= 0.7)).sum())
    low = int((conf <= 0.5).sum())

    cam_counts = df["n_cameras"].value_counts().sort_index().to_dict() if "n_cameras" in df.columns else {}
    axes_counts = df["axes_with_data"].value_counts().sort_index().to_dict() if "axes_with_data" in df.columns else {}

    x_span = float(df["x_mm"].max() - df["x_mm"].min())
    y_span = float(df["y_mm"].max() - df["y_mm"].min())
    z_span = float(df["z_mm"].max() - df["z_mm"].min())

    return {
        "total": total,
        "confidence": conf_stats,
        "high_conf": high,
        "med_conf": med,
        "low_conf": low,
        "cam_counts": cam_counts,
        "axes_counts": axes_counts,
        "x_range": (float(df["x_mm"].min()), float(df["x_mm"].max())),
        "y_range": (float(df["y_mm"].min()), float(df["y_mm"].max())),
        "z_range": (float(df["z_mm"].min()), float(df["z_mm"].max())),
        "x_span": x_span,
        "y_span": y_span,
        "z_span": z_span,
    }


# ---------------------------------------------------------------------------
# Printing
# ---------------------------------------------------------------------------

def print_summary(info: dict) -> None:
    print(f"\n  LEDs:                {info['total']}")
    c = info["confidence"]
    print(f"  Confidence:          mean={c['mean']:.3f}  median={c['median']:.3f}  std={c['std']:.3f}")
    print(f"  High (>0.7):         {info['high_conf']}")
    print(f"  Medium (0.5–0.7):    {info['med_conf']}")
    print(f"  Low (≤0.5):          {info['low_conf']}")
    for nc, count in sorted(info["cam_counts"].items()):
        print(f"  Seen by {nc} camera(s): {count}")
    for na, count in sorted(info["axes_counts"].items()):
        label = "both X and Y" if na == 2 else "one axis"
        print(f"  {na} axis(es):         {count} ({label})")
    print(f"\n  X: [{info['x_range'][0]:.0f}, {info['x_range'][1]:.0f}] mm  (span {info['x_span']:.0f})")
    print(f"  Y: [{info['y_range'][0]:.0f}, {info['y_range'][1]:.0f}] mm  (span {info['y_span']:.0f})")
    print(f"  Z: [{info['z_range'][0]:.0f}, {info['z_range'][1]:.0f}] mm  (height {info['z_span']:.0f})")


# ---------------------------------------------------------------------------
# Hover tooltip helper
# ---------------------------------------------------------------------------

def _setup_hover(fig, scatter_axes: list[tuple], df: pd.DataFrame) -> None:
    """Attach a hover tooltip to scatter plots showing LED info.

    *scatter_axes* is a list of ``(scatter_artist, axes_obj, x_col, y_col)``
    tuples describing each scatter panel and which DataFrame columns it maps.
    """
    # Freeze layout so draw_idle() doesn't re-run constrained layout
    fig.set_layout_engine("none")

    led_idx = df["led_index"].values
    x_mm = df["x_mm"].values
    y_mm = df["y_mm"].values
    z_mm = df["z_mm"].values
    conf = df["confidence"].values
    source = df["source"].values if "source" in df.columns else None

    # One shared annotation per axes
    annots = []
    for _, ax, _, _ in scatter_axes:
        annot = ax.annotate(
            "", xy=(0, 0),
            xytext=(12, 12), textcoords="offset points",
            bbox=dict(boxstyle="round,pad=0.3", fc="#ffffcc", ec="gray", alpha=0.95),
            fontsize=8, zorder=100,
        )
        annot.set_visible(False)
        annots.append(annot)

    # Track which (axes_index, data_index) is currently shown to avoid
    # redundant draw_idle() calls that cause flicker.
    state = {"active": None}  # (panel_idx, data_idx) or None

    def _on_move(event):
        new_active = None

        for i, ((sc, ax, x_col, y_col), annot) in enumerate(
            zip(scatter_axes, annots)
        ):
            if event.inaxes != ax:
                continue
            cont, ind_info = sc.contains(event)
            if cont:
                new_active = (i, ind_info["ind"][0])
            break  # only one axes can match

        if new_active == state["active"]:
            return  # nothing changed — skip redraw

        # Hide all annotations
        for annot in annots:
            annot.set_visible(False)

        if new_active is not None:
            panel_idx, data_idx = new_active
            sc, ax, x_col, y_col = scatter_axes[panel_idx]
            annot = annots[panel_idx]
            annot.xy = (df[x_col].values[data_idx], df[y_col].values[data_idx])
            text = (f"LED {int(led_idx[data_idx])}\n"
                    f"x={x_mm[data_idx]:.0f}  y={y_mm[data_idx]:.0f}  z={z_mm[data_idx]:.0f}\n"
                    f"conf={conf[data_idx]:.3f}")
            if source is not None:
                text += f"\nsrc={source[data_idx]}"
            annot.set_text(text)
            annot.set_visible(True)

        state["active"] = new_active
        fig.canvas.draw_idle()

    fig.canvas.mpl_connect("motion_notify_event", _on_move)


# ---------------------------------------------------------------------------
# Plotting
# ---------------------------------------------------------------------------

def plot_3d_views(df: pd.DataFrame, info: dict, project: str, save_dir: Path | None) -> None:
    """Three orthographic views of the 3D point cloud."""
    fig, axes = plt.subplots(1, 3, figsize=(18, 8), layout="constrained")
    fig.suptitle(f"Phase 4 — 3D LED Positions — {project} ({info['total']} LEDs)",
                 fontsize=13, fontweight="bold")

    conf = df["confidence"].values
    cmap = "RdYlGn"
    vmin, vmax = 0.0, 1.0
    size = 12

    # --- Top-down: X vs Y ---
    ax = axes[0]
    sc0 = ax.scatter(df["x_mm"], df["y_mm"], c=conf, cmap=cmap,
                    s=size, alpha=0.7, edgecolors="none", vmin=vmin, vmax=vmax)
    ax.set_xlabel("X (mm)")
    ax.set_ylabel("Y (mm)")
    ax.set_title("Top-down (X vs Y)")
    ax.set_aspect("equal")
    ax.grid(alpha=0.2)
    # Draw circle for reference
    theta = np.linspace(0, 2 * np.pi, 100)
    max_r = max(info["x_span"], info["y_span"]) / 2
    ax.plot(max_r * np.cos(theta), max_r * np.sin(theta),
            ":", color="gray", alpha=0.3, label=f"r={max_r:.0f} mm")
    ax.legend(fontsize=7)

    # --- Front: X vs Z ---
    ax = axes[1]
    sc1 = ax.scatter(df["x_mm"], df["z_mm"], c=conf, cmap=cmap,
                    s=size, alpha=0.7, edgecolors="none", vmin=vmin, vmax=vmax)
    ax.set_xlabel("X (mm)")
    ax.set_ylabel("Z / height (mm)")
    ax.set_title("Front view (X vs Z)")
    ax.grid(alpha=0.2)

    # --- Side: Y vs Z ---
    ax = axes[2]
    sc2 = ax.scatter(df["y_mm"], df["z_mm"], c=conf, cmap=cmap,
                    s=size, alpha=0.7, edgecolors="none", vmin=vmin, vmax=vmax)
    ax.set_xlabel("Y (mm)")
    ax.set_ylabel("Z / height (mm)")
    ax.set_title("Side view (Y vs Z)")
    ax.grid(alpha=0.2)

    # Shared colorbar
    sm = plt.cm.ScalarMappable(cmap=cmap, norm=plt.Normalize(vmin, vmax))
    sm.set_array([])
    fig.colorbar(sm, ax=axes, label="Confidence", shrink=0.8)

    if save_dir:
        out = save_dir / "led_positions_3d_views.png"
        fig.savefig(str(out), dpi=150, bbox_inches="tight")
        print(f"  Saved: {out}")
        plt.close(fig)
    else:
        _setup_hover(fig, [
            (sc0, axes[0], "x_mm", "y_mm"),
            (sc1, axes[1], "x_mm", "z_mm"),
            (sc2, axes[2], "y_mm", "z_mm"),
        ], df)
        plt.show()


def plot_quality_stats(df: pd.DataFrame, info: dict, project: str, save_dir: Path | None) -> None:
    """Confidence, camera coverage, and height distributions."""
    fig, axes = plt.subplots(2, 3, figsize=(18, 10), layout="constrained")
    fig.suptitle(f"Phase 4 — Quality Analysis — {project}",
                 fontsize=13, fontweight="bold")

    # --- Confidence histogram ---
    ax = axes[0, 0]
    ax.hist(df["confidence"], bins=40, color="#2196F3", alpha=0.7, edgecolor="white")
    ax.axvline(df["confidence"].median(), color="red", linestyle="--",
               label=f"median={df['confidence'].median():.3f}")
    ax.set_xlabel("Confidence")
    ax.set_ylabel("Count")
    ax.set_title("Confidence distribution")
    ax.legend(fontsize=8)
    ax.grid(alpha=0.2)

    # --- Camera count bar ---
    ax = axes[0, 1]
    if "n_cameras" in df.columns:
        cam_vc = df["n_cameras"].value_counts().sort_index()
        ax.bar(cam_vc.index.astype(str), cam_vc.values, color="#4CAF50", alpha=0.7, edgecolor="white")
    ax.set_xlabel("Number of cameras")
    ax.set_ylabel("LEDs")
    ax.set_title("Camera coverage")
    ax.grid(alpha=0.2, axis="y")

    # --- Axes coverage bar ---
    ax = axes[0, 2]
    if "axes_with_data" in df.columns:
        axes_vc = df["axes_with_data"].value_counts().sort_index()
        labels = {0: "0 (Z only)", 1: "1 axis", 2: "2 axes (full 3D)"}
        ax.bar([labels.get(k, str(k)) for k in axes_vc.index], axes_vc.values,
               color="#FF9800", alpha=0.7, edgecolor="white")
    ax.set_xlabel("Horizontal axes with data")
    ax.set_ylabel("LEDs")
    ax.set_title("Axis coverage")
    ax.grid(alpha=0.2, axis="y")

    # --- Height (Z) histogram ---
    ax = axes[1, 0]
    ax.hist(df["z_mm"], bins=50, color="#9C27B0", alpha=0.7, edgecolor="white", orientation="horizontal")
    ax.set_xlabel("Count")
    ax.set_ylabel("Height Z (mm)")
    ax.set_title("Vertical distribution")
    ax.grid(alpha=0.2)

    # --- Horizontal X histogram ---
    ax = axes[1, 1]
    ax.hist(df["x_mm"], bins=50, color="#00BCD4", alpha=0.7, edgecolor="white")
    ax.axvline(0, color="red", linestyle=":", alpha=0.5)
    ax.set_xlabel("X (mm)")
    ax.set_ylabel("Count")
    ax.set_title("X distribution")
    ax.grid(alpha=0.2)

    # --- Horizontal Y histogram ---
    ax = axes[1, 2]
    ax.hist(df["y_mm"], bins=50, color="#E91E63", alpha=0.7, edgecolor="white")
    ax.axvline(0, color="red", linestyle=":", alpha=0.5)
    ax.set_xlabel("Y (mm)")
    ax.set_ylabel("Count")
    ax.set_title("Y distribution")
    ax.grid(alpha=0.2)

    if save_dir:
        out = save_dir / "led_positions_quality.png"
        fig.savefig(str(out), dpi=150, bbox_inches="tight")
        print(f"  Saved: {out}")
        plt.close(fig)
    else:
        plt.show()


def plot_led_index_map(df: pd.DataFrame, info: dict, project: str, save_dir: Path | None) -> None:
    """3D views coloured by LED index (wiring order)."""
    fig, axes = plt.subplots(1, 3, figsize=(18, 8), layout="constrained")
    fig.suptitle(f"Phase 4 — LED Wiring Order — {project}",
                 fontsize=13, fontweight="bold")

    cmap = "turbo"
    size = 12

    # --- Top-down ---
    ax = axes[0]
    sc0 = ax.scatter(df["x_mm"], df["y_mm"], c=df["led_index"], cmap=cmap,
                    s=size, alpha=0.7, edgecolors="none")
    ax.set_xlabel("X (mm)")
    ax.set_ylabel("Y (mm)")
    ax.set_title("Top-down — by LED index")
    ax.set_aspect("equal")
    ax.grid(alpha=0.2)

    # --- Front ---
    ax = axes[1]
    sc1 = ax.scatter(df["x_mm"], df["z_mm"], c=df["led_index"], cmap=cmap,
                    s=size, alpha=0.7, edgecolors="none")
    ax.set_xlabel("X (mm)")
    ax.set_ylabel("Z / height (mm)")
    ax.set_title("Front — by LED index")
    ax.grid(alpha=0.2)

    # --- Side ---
    ax = axes[2]
    sc2 = ax.scatter(df["y_mm"], df["z_mm"], c=df["led_index"], cmap=cmap,
                    s=size, alpha=0.7, edgecolors="none")
    ax.set_xlabel("Y (mm)")
    ax.set_ylabel("Z / height (mm)")
    ax.set_title("Side — by LED index")
    ax.grid(alpha=0.2)

    sm = plt.cm.ScalarMappable(cmap=cmap,
                                norm=plt.Normalize(df["led_index"].min(), df["led_index"].max()))
    sm.set_array([])
    fig.colorbar(sm, ax=axes, label="LED index", shrink=0.8)

    if save_dir:
        out = save_dir / "led_positions_index_map.png"
        fig.savefig(str(out), dpi=150, bbox_inches="tight")
        print(f"  Saved: {out}")
        plt.close(fig)
    else:
        _setup_hover(fig, [
            (sc0, axes[0], "x_mm", "y_mm"),
            (sc1, axes[1], "x_mm", "z_mm"),
            (sc2, axes[2], "y_mm", "z_mm"),
        ], df)
        plt.show()


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    args = parse_args()
    config = load_config()
    output_subdir = config.get("post_processing.output_subdir", "output")
    output_filename = config.get("post_processing.output_filename", "led_positions.csv")

    project_dir = args.projects_root / args.project

    if args.output:
        csv_path = Path(args.output)
    else:
        csv_path = project_dir / output_subdir / output_filename

    print(f"\n{'=' * 72}")
    print(f"  Phase 4 Inspection: {args.project}")
    print(f"{'=' * 72}")
    print(f"  File: {csv_path}")

    if not csv_path.exists():
        print(f"\n  LED positions file not found: {csv_path}")
        print("  Run PostProcPh4 first.")
        return 1

    df = pd.read_csv(csv_path)

    # Ensure required columns
    required = {"led_index", "x_mm", "y_mm", "z_mm", "confidence"}
    missing = required - set(df.columns)
    if missing:
        print(f"  Missing columns: {', '.join(missing)}")
        return 1

    # Add n_cameras / axes_with_data if not present (backward compat)
    if "n_cameras" not in df.columns:
        df["n_cameras"] = df.get("inliers", 1)
    if "axes_with_data" not in df.columns:
        df["axes_with_data"] = 2

    info = analyse_ph4(df)
    print_summary(info)

    save_dir = project_dir / "output" if args.save else None
    if save_dir:
        save_dir.mkdir(parents=True, exist_ok=True)

    if not args.save:
        matplotlib.use("TkAgg")

    plot_3d_views(df, info, args.project, save_dir)
    plot_quality_stats(df, info, args.project, save_dir)
    plot_led_index_map(df, info, args.project, save_dir)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
