"""InspectPh3 for parallel binary-encoded LED identification.

Reads the Phase 3 voted CSV produced by PostProcPh3 and shows:
  - Spatial map of voted LED positions (pixel and mm coordinates)
  - Quality and agreement analysis
  - LED index coverage and gap analysis
  - Position precision (centroid spread, mm coordinate distributions)

Usage:
    python -m methods.parallel.InspectPh3 parallelTree1
    python -m methods.parallel.InspectPh3 parallelTree1 --save
    python -m methods.parallel.InspectPh3 parallelTree1 --video 1
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import matplotlib
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np
import pandas as pd

from common.config_loader import load_config, add_common_arguments, filter_selected_by_intensity, get_csv_stem


def parse_args() -> argparse.Namespace:
    config = load_config()
    parser = argparse.ArgumentParser(
        description="Parallel LED identification — Inspect Phase 3 results",
    )
    add_common_arguments(parser, config)

    intermediate_default = config.get("post_processing.intermediate_subdir", "intermediate")
    parser.add_argument(
        "--intermediate-dir", type=Path, default=None,
        help=f"Directory containing Phase 3 CSV (default: <project>/{intermediate_default})",
    )
    parser.add_argument(
        "--save", action="store_true",
        help="Save plots as PNG files instead of showing interactively",
    )
    return parser.parse_args()


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------

def analyse_ph3(df: pd.DataFrame) -> dict:
    """Extract summary statistics from the Phase 3 voted CSV."""
    total = len(df)
    accepted = int((df["category"] == "accepted").sum())
    marginal = int((df["category"] == "marginal").sum())

    quality_stats = {
        "mean": float(df["quality"].mean()),
        "median": float(df["quality"].median()),
        "std": float(df["quality"].std()) if total > 1 else 0.0,
        "q25": float(df["quality"].quantile(0.25)),
        "q75": float(df["quality"].quantile(0.75)),
    }

    agreement_stats = {
        "mean": float(df["agreement_ratio"].mean()),
        "median": float(df["agreement_ratio"].median()),
    }

    parity_stats = {
        "mean": float(df["parity_rate"].mean()),
        "perfect": int((df["parity_rate"] == 1.0).sum()),
    }

    spread_stats = {
        "mean": float(df["centroid_spread"].mean()),
        "median": float(df["centroid_spread"].median()),
        "max": float(df["centroid_spread"].max()),
        "p90": float(df["centroid_spread"].quantile(0.9)),
    }

    # LED index statistics
    led_indices = sorted(df["led_index"].values)
    min_idx = led_indices[0] if led_indices else 0
    max_idx = led_indices[-1] if led_indices else 0
    expected_range = set(range(min_idx, max_idx + 1))
    present = set(led_indices)
    missing = sorted(expected_range - present)
    coverage = len(present) / len(expected_range) * 100 if expected_range else 0

    # Cycles stats
    cycles_agree_stats = {
        "mean": float(df["cycles_agree"].mean()),
        "min": int(df["cycles_agree"].min()),
        "max": int(df["cycles_agree"].max()),
    }
    cycles_total_stats = {
        "mean": float(df["cycles_total"].mean()),
        "min": int(df["cycles_total"].min()),
        "max": int(df["cycles_total"].max()),
    }

    return {
        "total_leds": total,
        "accepted": accepted,
        "marginal": marginal,
        "quality": quality_stats,
        "agreement": agreement_stats,
        "parity": parity_stats,
        "spread": spread_stats,
        "led_min": min_idx,
        "led_max": max_idx,
        "missing_count": len(missing),
        "missing_indices": missing,
        "coverage_pct": coverage,
        "cycles_agree": cycles_agree_stats,
        "cycles_total": cycles_total_stats,
    }


# ---------------------------------------------------------------------------
# Printing
# ---------------------------------------------------------------------------

def print_summary(filename: str, info: dict) -> None:
    """Print a textual summary of the Phase 3 results."""
    print(f"\n{'=' * 72}")
    print(f"  Phase 3 Report: {filename}")
    print(f"{'=' * 72}")

    print(f"\n  Voted LEDs:          {info['total_leds']}")
    print(f"  Accepted:            {info['accepted']}")
    print(f"  Marginal:            {info['marginal']}")

    q = info["quality"]
    print(f"\n  Quality:  mean={q['mean']:.3f}  median={q['median']:.3f}  "
          f"std={q['std']:.3f}  IQR=[{q['q25']:.3f}, {q['q75']:.3f}]")

    a = info["agreement"]
    print(f"  Agreement: mean={a['mean']:.3f}  median={a['median']:.3f}")

    p = info["parity"]
    print(f"  Parity rate: mean={p['mean']:.3f}  100% parity: {p['perfect']}/{info['total_leds']}")

    s = info["spread"]
    print(f"  Centroid spread: mean={s['mean']:.2f}px  median={s['median']:.2f}px  "
          f"90th={s['p90']:.2f}px  max={s['max']:.2f}px")

    ca = info["cycles_agree"]
    ct = info["cycles_total"]
    print(f"\n  Cycles agree:  mean={ca['mean']:.1f}  range=[{ca['min']}, {ca['max']}]")
    print(f"  Cycles total:  mean={ct['mean']:.1f}  range=[{ct['min']}, {ct['max']}]")

    print(f"\n  LED index range:  {info['led_min']}–{info['led_max']}")
    print(f"  Coverage:         {info['coverage_pct']:.1f}% "
          f"({info['total_leds']}/{info['led_max'] - info['led_min'] + 1})")
    if info["missing_count"] > 0:
        shown = info["missing_indices"][:30]
        suffix = f"  … and {info['missing_count'] - 30} more" if info["missing_count"] > 30 else ""
        print(f"  Missing indices:  {len(info['missing_indices'])} — "
              f"{', '.join(str(i) for i in shown)}{suffix}")


# ---------------------------------------------------------------------------
# Plotting
# ---------------------------------------------------------------------------

def plot_spatial_map(df: pd.DataFrame, info: dict, filename: str, save_dir: Path | None) -> None:
    """Voted LED positions in pixel coords: by LED index and by quality."""
    fig, axes = plt.subplots(1, 2, figsize=(18, 9), layout="constrained")
    fig.suptitle(f"Phase 3 — Voted Spatial Map — {filename}", fontsize=13, fontweight="bold")

    # --- Left: coloured by LED index ---
    ax = axes[0]
    sc = ax.scatter(
        df["pixel_x"], df["pixel_y"],
        c=df["led_index"], cmap="turbo", s=12, alpha=0.7, edgecolors="none",
    )
    plt.colorbar(sc, ax=ax, label="LED index", shrink=0.8)
    ax.set_xlabel("Pixel X")
    ax.set_ylabel("Pixel Y")
    ax.set_title(f"Voted positions — coloured by LED index ({len(df)} LEDs)")
    ax.invert_yaxis()
    ax.set_aspect("equal")
    ax.grid(alpha=0.2)

    # --- Right: coloured by quality, shape by category ---
    ax = axes[1]
    accepted = df[df["category"] == "accepted"]
    marginal = df[df["category"] == "marginal"]

    if len(accepted) > 0:
        sc_a = ax.scatter(
            accepted["pixel_x"], accepted["pixel_y"],
            c=accepted["quality"], cmap="RdYlGn", s=15, alpha=0.7,
            edgecolors="none", vmin=0, vmax=1, marker="o",
        )
    if len(marginal) > 0:
        sc_m = ax.scatter(
            marginal["pixel_x"], marginal["pixel_y"],
            c=marginal["quality"], cmap="RdYlGn", s=30, alpha=0.8,
            edgecolors="black", linewidths=0.5, vmin=0, vmax=1, marker="^",
        )

    # Colorbar from whichever scatter exists
    sm = plt.cm.ScalarMappable(cmap="RdYlGn", norm=plt.Normalize(0, 1))
    sm.set_array([])
    plt.colorbar(sm, ax=ax, label="Voted quality", shrink=0.8)

    # Legend
    patches = []
    if len(accepted) > 0:
        patches.append(mpatches.Patch(color="green", label=f"Accepted ({len(accepted)})"))
    if len(marginal) > 0:
        patches.append(mpatches.Patch(color="orange", label=f"Marginal ({len(marginal)})"))
    if patches:
        ax.legend(handles=patches, fontsize=8, loc="upper right")

    ax.set_xlabel("Pixel X")
    ax.set_ylabel("Pixel Y")
    ax.set_title("Voted positions — coloured by quality")
    ax.invert_yaxis()
    ax.set_aspect("equal")
    ax.grid(alpha=0.2)

    if save_dir:
        out = save_dir / f"{Path(filename).stem}_ph3_spatial.png"
        fig.savefig(str(out), dpi=150, bbox_inches="tight")
        print(f"  Saved: {out}")
        plt.close(fig)
    else:
        plt.show()


def plot_quality_agreement(df: pd.DataFrame, info: dict, filename: str, save_dir: Path | None) -> None:
    """Quality distribution, agreement histogram, and parity analysis."""
    fig, axes = plt.subplots(2, 3, figsize=(18, 10), layout="constrained")
    fig.suptitle(f"Phase 3 — Quality & Agreement — {filename}", fontsize=13, fontweight="bold")

    # --- Quality histogram ---
    ax = axes[0, 0]
    ax.hist(df["quality"], bins=40, color="#2196F3", alpha=0.7, edgecolor="white")
    ax.axvline(df["quality"].median(), color="red", linestyle="--",
               label=f"median={df['quality'].median():.3f}")
    ax.set_xlabel("Voted quality")
    ax.set_ylabel("Count")
    ax.set_title("Quality distribution")
    ax.legend(fontsize=8)
    ax.grid(alpha=0.2)

    # --- Agreement ratio histogram ---
    ax = axes[0, 1]
    ax.hist(df["agreement_ratio"], bins=30, color="#4CAF50", alpha=0.7, edgecolor="white")
    ax.axvline(0.6, color="orange", linestyle=":", label="Accepted threshold (60%)")
    ax.axvline(df["agreement_ratio"].median(), color="red", linestyle="--",
               label=f"median={df['agreement_ratio'].median():.3f}")
    ax.set_xlabel("Agreement ratio")
    ax.set_ylabel("Count")
    ax.set_title("Cross-cycle agreement")
    ax.legend(fontsize=8)
    ax.grid(alpha=0.2)

    # --- Parity rate histogram ---
    ax = axes[0, 2]
    ax.hist(df["parity_rate"], bins=20, color="#9C27B0", alpha=0.7, edgecolor="white")
    ax.set_xlabel("Parity pass rate")
    ax.set_ylabel("Count")
    ax.set_title("Parity consistency")
    ax.grid(alpha=0.2)

    # --- Cycles agree bar chart ---
    ax = axes[1, 0]
    cycle_counts = df["cycles_agree"].value_counts().sort_index()
    ax.bar(cycle_counts.index, cycle_counts.values, color="#00BCD4", alpha=0.7, edgecolor="white")
    ax.set_xlabel("Cycles agreeing")
    ax.set_ylabel("Number of LEDs")
    ax.set_title("Agreeing cycle count per LED")
    ax.grid(alpha=0.2, axis="y")

    # --- Quality vs agreement scatter ---
    ax = axes[1, 1]
    colours_map = {"accepted": "#4CAF50", "marginal": "#FF9800"}
    for cat, colour in colours_map.items():
        sub = df[df["category"] == cat]
        if len(sub) > 0:
            ax.scatter(sub["agreement_ratio"], sub["mean_ph2_quality"],
                       c=colour, s=10, alpha=0.5, label=cat, edgecolors="none")
    ax.set_xlabel("Agreement ratio")
    ax.set_ylabel("Mean Phase 2 quality")
    ax.set_title("Agreement vs Ph2 quality")
    ax.legend(fontsize=8)
    ax.grid(alpha=0.2)

    # --- Centroid spread histogram ---
    ax = axes[1, 2]
    spreads = df["centroid_spread"]
    ax.hist(spreads, bins=50, color="#E91E63", alpha=0.7, edgecolor="white")
    ax.axvline(spreads.median(), color="red", linestyle="--",
               label=f"median={spreads.median():.2f}px")
    p90 = spreads.quantile(0.9)
    ax.axvline(p90, color="orange", linestyle=":",
               label=f"90th={p90:.2f}px")
    ax.set_xlabel("Centroid spread (pixels)")
    ax.set_ylabel("Count")
    ax.set_title("Position precision")
    ax.legend(fontsize=8)
    ax.grid(alpha=0.2)

    if save_dir:
        out = save_dir / f"{Path(filename).stem}_ph3_quality.png"
        fig.savefig(str(out), dpi=150, bbox_inches="tight")
        print(f"  Saved: {out}")
        plt.close(fig)
    else:
        plt.show()


def plot_led_coverage(df: pd.DataFrame, info: dict, filename: str, save_dir: Path | None) -> None:
    """LED index coverage: histogram, gap visualisation, mm coordinate view."""
    fig, axes = plt.subplots(1, 3, figsize=(18, 6), layout="constrained")
    fig.suptitle(f"Phase 3 — LED Coverage — {filename}", fontsize=13, fontweight="bold")

    led_min = info["led_min"]
    led_max = info["led_max"]

    # --- LED index presence bar (raster view) ---
    ax = axes[0]
    present = set(df["led_index"].values)
    all_idx = np.arange(led_min, led_max + 1)
    colours = ["#4CAF50" if i in present else "#F44336" for i in all_idx]

    # If range is large, use an image-based visualisation
    n_leds = led_max - led_min + 1
    if n_leds > 0:
        # Wrap into a 2D grid for visibility
        cols = max(1, int(np.ceil(np.sqrt(n_leds))))
        rows = max(1, int(np.ceil(n_leds / cols)))
        grid = np.zeros((rows, cols), dtype=float)
        for k, idx in enumerate(all_idx):
            r, c = divmod(k, cols)
            if idx in present:
                # Get quality for present LEDs
                q = df.loc[df["led_index"] == idx, "quality"]
                grid[r, c] = float(q.iloc[0]) if len(q) > 0 else 0.5
            else:
                grid[r, c] = -0.1  # Missing

        im = ax.imshow(grid, cmap="RdYlGn", vmin=-0.1, vmax=1.0, aspect="auto",
                        interpolation="nearest")
        plt.colorbar(im, ax=ax, label="Quality (-0.1 = missing)", shrink=0.8)
        ax.set_xlabel(f"LED index (wrapping {cols} per row)")
        ax.set_ylabel("Row")
        ax.set_title(f"LED index coverage ({len(present)}/{n_leds}, "
                     f"{info['coverage_pct']:.1f}%)")
    else:
        ax.text(0.5, 0.5, "No LEDs", ha="center", va="center", transform=ax.transAxes)

    # --- LED index histogram ---
    ax = axes[1]
    ax.hist(df["led_index"], bins=min(100, len(df)), color="#2196F3", alpha=0.7, edgecolor="white")
    ax.set_xlabel("LED index")
    ax.set_ylabel("Count (should be 1 per bin)")
    ax.set_title("LED index distribution")
    ax.grid(alpha=0.2)

    # --- mm coordinate view ---
    ax = axes[2]
    if "x_mm" in df.columns and "y_mm" in df.columns:
        sc = ax.scatter(
            df["x_mm"], df["y_mm"],
            c=df["led_index"], cmap="turbo", s=12, alpha=0.7, edgecolors="none",
        )
        plt.colorbar(sc, ax=ax, label="LED index", shrink=0.8)
        ax.set_xlabel("X offset (mm)")
        ax.set_ylabel("Height (mm)")
        ax.set_title("LED positions in mm coordinates")
        ax.grid(alpha=0.2)
    else:
        ax.text(0.5, 0.5, "No mm coordinates", ha="center", va="center",
                transform=ax.transAxes)

    if save_dir:
        out = save_dir / f"{Path(filename).stem}_ph3_coverage.png"
        fig.savefig(str(out), dpi=150, bbox_inches="tight")
        print(f"  Saved: {out}")
        plt.close(fig)
    else:
        plt.show()


def plot_mm_analysis(df: pd.DataFrame, info: dict, filename: str, save_dir: Path | None) -> None:
    """Millimetre coordinate analysis: distributions, per-category views."""
    if "x_mm" not in df.columns or "y_mm" not in df.columns:
        return

    fig, axes = plt.subplots(1, 3, figsize=(18, 6), layout="constrained")
    fig.suptitle(f"Phase 3 — mm Coordinate Analysis — {filename}", fontsize=13, fontweight="bold")

    # --- X mm histogram ---
    ax = axes[0]
    ax.hist(df["x_mm"], bins=50, color="#2196F3", alpha=0.7, edgecolor="white")
    ax.axvline(0, color="red", linestyle=":", alpha=0.5, label="Centre")
    ax.set_xlabel("X offset from centre (mm)")
    ax.set_ylabel("Count")
    ax.set_title("Horizontal distribution")
    ax.legend(fontsize=8)
    ax.grid(alpha=0.2)

    # --- Y mm histogram ---
    ax = axes[1]
    ax.hist(df["y_mm"], bins=50, color="#4CAF50", alpha=0.7, edgecolor="white")
    ax.set_xlabel("Height (mm)")
    ax.set_ylabel("Count")
    ax.set_title("Vertical distribution")
    ax.grid(alpha=0.2)

    # --- Accepted vs marginal in mm space ---
    ax = axes[2]
    accepted = df[df["category"] == "accepted"]
    marginal = df[df["category"] == "marginal"]

    if len(accepted) > 0:
        ax.scatter(accepted["x_mm"], accepted["y_mm"],
                   c="green", s=10, alpha=0.5,
                   label=f"Accepted ({len(accepted)})", edgecolors="none")
    if len(marginal) > 0:
        ax.scatter(marginal["x_mm"], marginal["y_mm"],
                   c="orange", s=15, alpha=0.7,
                   label=f"Marginal ({len(marginal)})", edgecolors="none")
    ax.set_xlabel("X offset (mm)")
    ax.set_ylabel("Height (mm)")
    ax.set_title("Category in mm space")
    ax.legend(fontsize=8)
    ax.grid(alpha=0.2)

    if save_dir:
        out = save_dir / f"{Path(filename).stem}_ph3_mm.png"
        fig.savefig(str(out), dpi=150, bbox_inches="tight")
        print(f"  Saved: {out}")
        plt.close(fig)
    else:
        plt.show()


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    args = parse_args()
    config = load_config()
    intermediate_subdir = config.get("post_processing.intermediate_subdir", "intermediate")

    project_dir = args.projects_root / args.project
    config_path = project_dir / "config.json"

    if not config_path.exists():
        print(f"InspectPh3: config not found at {config_path}")
        return 1

    intermediate_dir = (
        Path(args.intermediate_dir) if args.intermediate_dir
        else project_dir / intermediate_subdir
    )
    if not intermediate_dir.exists():
        print(f"InspectPh3: intermediate directory not found: {intermediate_dir}")
        print("Run PostProcPh3 first.")
        return 1

    with config_path.open("r", encoding="utf-8") as f:
        proj_config = json.load(f)

    videos = proj_config.get("videos", [])
    if not videos:
        print("InspectPh3: no videos in config")
        return 1

    # Select videos
    if args.video:
        selected = [i - 1 for i in args.video if 1 <= i <= len(videos)]
        if not selected:
            print("InspectPh3: no valid video indices")
            return 1
    else:
        selected = list(range(len(videos)))

    selected = filter_selected_by_intensity(videos, selected, args.intensity)
    if not selected:
        print("InspectPh3: no videos remaining after intensity filter")
        return 1

    save_dir = project_dir / "output" if args.save else None
    if save_dir:
        save_dir.mkdir(parents=True, exist_ok=True)

    if not args.save:
        matplotlib.use("TkAgg")

    for vidx in selected:
        video_cfg = videos[vidx]
        filename = video_cfg.get("filename", "")

        csv_stem = get_csv_stem(videos, vidx)
        csv_name = csv_stem + "_ph3_led_positions_2d_voted.csv"
        csv_path = intermediate_dir / csv_name

        if not csv_path.exists():
            print(f"InspectPh3: Phase 3 CSV not found: {csv_path}")
            print("Run PostProcPh3 first.")
            continue

        # Use csv_stem as the label for plots/saves when it differs from filename stem
        plot_label = csv_stem if csv_stem != Path(filename).stem else filename

        df = pd.read_csv(csv_path)
        info = analyse_ph3(df)

        print_summary(plot_label, info)
        plot_spatial_map(df, info, plot_label, save_dir)
        plot_quality_agreement(df, info, plot_label, save_dir)
        plot_led_coverage(df, info, plot_label, save_dir)
        plot_mm_analysis(df, info, plot_label, save_dir)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
