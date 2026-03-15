"""InspectPh1 for parallel binary-encoded LED identification.

Reads the Phase 1 CSV produced by PostProcPh1 and shows:
  - Summary statistics (sync headers, cycles, step rate)
  - Bright-pixels timeline with cycle boundaries and step grid
  - Per-cycle detail view showing the 28-step structure

Usage:
    python -m methods.parallel.InspectPh1 benchtest1
    python -m methods.parallel.InspectPh1 benchtest1 --save  # save PNG instead of interactive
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
        description="Parallel LED identification — Inspect Phase 1 results",
    )
    add_common_arguments(parser, config)

    intermediate_default = config.get("post_processing.intermediate_subdir", "intermediate")
    parser.add_argument(
        "--intermediate-dir", type=Path, default=None,
        help=f"Directory containing Phase 1 CSV (default: <project>/{intermediate_default})",
    )
    parser.add_argument(
        "--save", action="store_true",
        help="Save plots as PNG files instead of showing interactively",
    )
    return parser.parse_args()


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def format_time(seconds: float) -> str:
    """Format seconds as MM:SS.ff"""
    minutes = int(seconds // 60)
    secs = seconds % 60
    return f"{minutes:02d}:{secs:05.2f}"


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------

def analyse_csv(df: pd.DataFrame, frame_rate: float) -> dict:
    """Extract summary statistics from the Phase 1 CSV."""
    total_frames = len(df)
    assigned = df[df["cycle_index"] >= 0]
    cycles = sorted([c for c in df["cycle_index"].unique() if c >= 0])

    cycle_info: list[dict] = []
    for c in cycles:
        cdf = df[df["cycle_index"] == c]
        steps = sorted(cdf["step_index"].unique())
        f_min = int(cdf["frame_index"].min())
        f_max = int(cdf["frame_index"].max())
        n_steps = len(steps)
        step_frames = (f_max - f_min + 1) / n_steps if n_steps > 0 else 0
        cycle_info.append({
            "cycle": c,
            "start_frame": f_min,
            "end_frame": f_max,
            "n_steps": n_steps,
            "step_frames": step_frames,
            "duration_s": (f_max - f_min + 1) / frame_rate,
        })

    bp = df["bright_pixels"].values.astype(float)
    bp_norm = (bp - bp.min()) / (bp.max() - bp.min()) if bp.max() > bp.min() else np.zeros_like(bp)

    return {
        "total_frames": total_frames,
        "assigned_frames": len(assigned),
        "num_cycles": len(cycles),
        "cycles": cycle_info,
        "frame_rate": frame_rate,
        "bp_norm": bp_norm,
    }


# ---------------------------------------------------------------------------
# Printing
# ---------------------------------------------------------------------------

def print_summary(filename: str, info: dict) -> None:
    """Print a textual summary of the Phase 1 results."""
    print(f"\n{'='*72}")
    print(f"  Phase 1 Report: {filename}")
    print(f"{'='*72}")

    fr = info["frame_rate"]
    total = info["total_frames"]
    print(f"\n  Total frames:     {total:,} ({total / fr:.2f}s at {fr:.0f} fps)")
    print(f"  Assigned frames:  {info['assigned_frames']:,} "
          f"({100 * info['assigned_frames'] / total:.1f}%)")
    print(f"  Cycles detected:  {info['num_cycles']}")

    for cyc in info["cycles"]:
        hold_ms = cyc["step_frames"] / fr * 1000
        print(f"\n  Cycle {cyc['cycle']}:")
        print(f"    Frames:   {cyc['start_frame']} – {cyc['end_frame']}  "
              f"({format_time(cyc['start_frame'] / fr)} – "
              f"{format_time(cyc['end_frame'] / fr)})")
        print(f"    Steps:    {cyc['n_steps']}  "
              f"({cyc['step_frames']:.1f} frames/step ≈ {hold_ms:.0f}ms)")
        print(f"    Duration: {cyc['duration_s']:.2f}s")


# ---------------------------------------------------------------------------
# Plotting
# ---------------------------------------------------------------------------

def plot_overview(df: pd.DataFrame, info: dict, filename: str, save_dir: Path | None) -> None:
    """Plot the bright_pixels timeline with cycle boundaries."""
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(16, 9), height_ratios=[2, 1],
                                    gridspec_kw={"hspace": 0.35},
                                    layout="constrained")
    fig.suptitle(f"Phase 1 Overview — {filename}", fontsize=13, fontweight="bold")

    time = df["frame_index"].values / info["frame_rate"]
    bp_norm = info["bp_norm"]

    # --- Top panel: full bright_pixels timeline ---
    ax1.plot(time, bp_norm, linewidth=0.5, color="#2196F3", alpha=0.8, label="bright_pixels (norm)")
    ax1.set_ylabel("Bright pixels (normalised)")
    ax1.set_xlabel("Time (s)")
    ax1.set_ylim(-0.05, 1.1)
    ax1.set_xlim(time[0], time[-1])

    # Shade assigned cycles
    cycle_colours = ["#4CAF50", "#FF9800", "#9C27B0", "#00BCD4", "#E91E63"]
    for cyc in info["cycles"]:
        ci = cyc["cycle"]
        colour = cycle_colours[ci % len(cycle_colours)]
        t0 = cyc["start_frame"] / info["frame_rate"]
        t1 = cyc["end_frame"] / info["frame_rate"]
        ax1.axvspan(t0, t1, alpha=0.12, color=colour, label=f"Cycle {ci}")
        ax1.axvline(t0, color=colour, linewidth=1.2, linestyle="--", alpha=0.6)

    ax1.legend(loc="upper right", fontsize=8, ncol=2)
    ax1.grid(axis="y", alpha=0.3)

    # --- Bottom panel: step-level view of first cycle ---
    if info["cycles"]:
        cyc0 = info["cycles"][0]
        ci = cyc0["cycle"]
        cdf = df[df["cycle_index"] == ci].copy()
        c_time = cdf["frame_index"].values / info["frame_rate"]
        c_bp = bp_norm[cdf.index]
        c_steps = cdf["step_index"].values

        ax2.plot(c_time, c_bp, linewidth=0.8, color="#2196F3")
        ax2.set_ylabel("Bright pixels (normalised)")
        ax2.set_xlabel("Time (s)")
        ax2.set_title(f"Cycle {ci} detail — {cyc0['n_steps']} steps", fontsize=11)
        ax2.set_ylim(-0.05, 1.1)

        # Draw step boundaries and labels
        time_offset = cyc0["start_frame"] / info["frame_rate"]
        step_dur = cyc0["step_frames"] / info["frame_rate"]
        for s in range(cyc0["n_steps"]):
            t_s = time_offset + s * step_dur
            ax2.axvline(t_s, color="#999", linewidth=0.5, alpha=0.4)
            # Label sync steps explicitly
            if s < 6:
                label = "ON" if s % 2 == 0 else "OFF"
                ax2.text(t_s + step_dur * 0.5, 1.04, label,
                         ha="center", va="bottom", fontsize=6,
                         color="#E91E63", fontweight="bold")
            elif s < 10:
                ax2.text(t_s + step_dur * 0.5, 1.04, str(s),
                         ha="center", va="bottom", fontsize=5.5, color="#666")
            else:
                if s % 2 == 0:
                    ax2.text(t_s + step_dur * 0.5, 1.04, str(s),
                             ha="center", va="bottom", fontsize=5.5, color="#666")

        # Shade sync region
        sync_end_t = time_offset + 6 * step_dur
        ax2.axvspan(time_offset, sync_end_t, alpha=0.15, color="#E91E63",
                     label="Sync header (steps 0-5)")
        ax2.legend(loc="upper right", fontsize=8)
        ax2.grid(axis="y", alpha=0.3)

    if save_dir:
        out = save_dir / f"{Path(filename).stem}_ph1_overview.png"
        fig.savefig(str(out), dpi=150, bbox_inches="tight")
        print(f"  Saved: {out}")
        plt.close(fig)
    else:
        plt.show()


def plot_all_cycles(df: pd.DataFrame, info: dict, filename: str, save_dir: Path | None) -> None:
    """Plot each cycle stacked vertically for comparison."""
    n_cyc = info["num_cycles"]
    if n_cyc == 0:
        return

    fig, axes = plt.subplots(n_cyc, 1, figsize=(16, 3 * n_cyc + 1), squeeze=False,
                              gridspec_kw={"hspace": 0.45},
                              layout="constrained")
    fig.suptitle(f"All Cycles — {filename}", fontsize=13, fontweight="bold")

    bp_norm = info["bp_norm"]
    cycle_colours = ["#4CAF50", "#FF9800", "#9C27B0", "#00BCD4", "#E91E63"]

    for idx, cyc in enumerate(info["cycles"]):
        ax = axes[idx, 0]
        ci = cyc["cycle"]
        colour = cycle_colours[ci % len(cycle_colours)]

        cdf = df[df["cycle_index"] == ci]
        frames = cdf["frame_index"].values
        c_bp = bp_norm[cdf.index]
        # Use step-based x axis
        step_dur = cyc["step_frames"]
        x = (frames - cyc["start_frame"]) / step_dur  # in step units

        ax.plot(x, c_bp, linewidth=0.8, color=colour)
        ax.set_ylabel("BP (norm)")
        ax.set_title(f"Cycle {ci}", fontsize=10, loc="left")
        ax.set_ylim(-0.05, 1.1)
        ax.set_xlim(-0.5, cyc["n_steps"] + 0.5)

        # Step boundary lines
        for s in range(cyc["n_steps"] + 1):
            ax.axvline(s, color="#ccc", linewidth=0.4)

        # Shade sync steps
        ax.axvspan(0, 6, alpha=0.12, color="#E91E63")
        ax.set_xlabel("Step index")

        # Step labels on top
        for s in range(min(cyc["n_steps"], 28)):
            if s < 6:
                label = "ON" if s % 2 == 0 else "OFF"
                ax.text(s + 0.5, 1.04, label, ha="center", va="bottom",
                        fontsize=6, color="#E91E63", fontweight="bold")

    if save_dir:
        out = save_dir / f"{Path(filename).stem}_ph1_cycles.png"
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
        print(f"InspectPh1: config not found at {config_path}")
        return 1

    intermediate_dir = (
        Path(args.intermediate_dir) if args.intermediate_dir
        else project_dir / intermediate_subdir
    )
    if not intermediate_dir.exists():
        print(f"InspectPh1: intermediate directory not found: {intermediate_dir}")
        print("Run PostProcPh1 first.")
        return 1

    with config_path.open("r", encoding="utf-8") as f:
        proj_config = json.load(f)

    videos = proj_config.get("videos", [])
    if not videos:
        print("InspectPh1: no videos in config")
        return 1

    # Select videos
    if args.video:
        selected = [i - 1 for i in args.video if 1 <= i <= len(videos)]
        if not selected:
            print("InspectPh1: no valid video indices")
            return 1
    else:
        selected = list(range(len(videos)))

    selected = filter_selected_by_intensity(videos, selected, args.intensity)
    if not selected:
        print("InspectPh1: no videos remaining after intensity filter")
        return 1

    save_dir = project_dir / "output" if args.save else None
    if save_dir:
        save_dir.mkdir(parents=True, exist_ok=True)

    if not args.save:
        matplotlib.use("TkAgg")

    for vidx in selected:
        video_cfg = videos[vidx]
        filename = video_cfg.get("filename", "")
        frame_rate = float(video_cfg.get("frame_rate", 30.0))

        csv_stem = get_csv_stem(videos, vidx)
        csv_name = csv_stem + ".csv"
        csv_path = intermediate_dir / csv_name

        if not csv_path.exists():
            print(f"InspectPh1: CSV not found: {csv_path}")
            continue

        # Use csv_stem as the label for plots/saves when it differs from filename stem
        plot_label = csv_stem if csv_stem != Path(filename).stem else filename

        df = pd.read_csv(csv_path)
        info = analyse_csv(df, frame_rate)

        print_summary(plot_label, info)
        plot_overview(df, info, plot_label, save_dir)
        plot_all_cycles(df, info, plot_label, save_dir)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
