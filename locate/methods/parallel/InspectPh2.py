"""InspectPh2 for parallel binary-encoded LED identification.

Reads the Phase 2 CSV produced by PostProcPh2 and shows:
  - Summary statistics (anchor counts, parity rates, quality distribution)
  - Spatial map of decoded LED indices coloured by LED index
  - Quality heatmap showing confidence across the image
  - Per-cycle consistency analysis
  - Bit-level error analysis (uncertain bits, parity failures)

Usage:
    python -m methods.parallel.InspectPh2 example
    python -m methods.parallel.InspectPh2 example --save
    python -m methods.parallel.InspectPh2 example --video 1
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
from matplotlib.colors import Normalize
from matplotlib.cm import ScalarMappable

from common.config_loader import load_config, add_common_arguments, filter_selected_by_intensity, get_csv_stem
from methods.parallel.PostProcPh3 import MIN_QUALITY_INPUT, MAX_UNCERTAIN_BITS


def parse_args() -> argparse.Namespace:
    config = load_config()
    parser = argparse.ArgumentParser(
        description="Parallel LED identification — Inspect Phase 2 results",
    )
    add_common_arguments(parser, config)

    intermediate_default = config.get("post_processing.intermediate_subdir", "intermediate")
    parser.add_argument(
        "--intermediate-dir", type=Path, default=None,
        help=f"Directory containing Phase 2 CSV (default: <project>/{intermediate_default})",
    )
    parser.add_argument(
        "--save", action="store_true",
        help="Save plots as PNG files instead of showing interactively",
    )
    return parser.parse_args()


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------

def analyse_ph2(df: pd.DataFrame) -> dict:
    """Extract summary statistics from the Phase 2 CSV."""
    total = len(df)
    cycles = sorted(df["cycle_index"].unique())
    n_cycles = len(cycles)

    parity_ok = df["parity_ok"].sum()
    in_range = df["in_range"].sum()
    has_uncertain = (df["uncertain_bits"] > 0).sum()

    quality_stats = {
        "mean": float(df["quality"].mean()),
        "median": float(df["quality"].median()),
        "std": float(df["quality"].std()),
        "q25": float(df["quality"].quantile(0.25)),
        "q75": float(df["quality"].quantile(0.75)),
    }

    confidence_stats = {
        "mean": float(df["mean_confidence"].mean()),
        "median": float(df["mean_confidence"].median()),
    }

    # Per-cycle statistics
    cycle_stats = []
    for ci in cycles:
        cdf = df[df["cycle_index"] == ci]
        cycle_stats.append({
            "cycle": ci,
            "anchors": len(cdf),
            "parity_ok": int(cdf["parity_ok"].sum()),
            "parity_pct": float(cdf["parity_ok"].mean() * 100),
            "uncertain": int((cdf["uncertain_bits"] > 0).sum()),
            "unique_leds": len(cdf[cdf["in_range"]]["led_index"].unique()),
            "mean_quality": float(cdf["quality"].mean()),
            "mean_confidence": float(cdf["mean_confidence"].mean()),
        })

    # LED consistency across cycles
    in_range_df = df[df["in_range"]]
    led_cycle_counts = in_range_df.groupby("led_index")["cycle_index"].nunique()
    unique_leds = len(led_cycle_counts)

    # LED index distribution
    led_index_counts = in_range_df["led_index"].value_counts()

    # Filtered view (matching Ph3 input criteria)
    filtered_df = df[
        df["in_range"]
        & (df["quality"] >= MIN_QUALITY_INPUT)
        & (df["uncertain_bits"] <= MAX_UNCERTAIN_BITS)
    ]
    filtered_leds = len(filtered_df["led_index"].unique())
    n_rejected = len(in_range_df) - len(filtered_df)

    return {
        "total_decodings": total,
        "n_cycles": n_cycles,
        "cycles": cycles,
        "parity_ok": int(parity_ok),
        "parity_pct": float(parity_ok / total * 100) if total > 0 else 0,
        "in_range": int(in_range),
        "in_range_pct": float(in_range / total * 100) if total > 0 else 0,
        "has_uncertain": int(has_uncertain),
        "has_uncertain_pct": float(has_uncertain / total * 100) if total > 0 else 0,
        "quality": quality_stats,
        "confidence": confidence_stats,
        "cycle_stats": cycle_stats,
        "unique_leds": unique_leds,
        "filtered_leds": filtered_leds,
        "n_rejected": n_rejected,
        "led_cycle_counts": led_cycle_counts,
        "led_index_counts": led_index_counts,
    }


# ---------------------------------------------------------------------------
# Printing
# ---------------------------------------------------------------------------

def print_summary(filename: str, info: dict) -> None:
    """Print a textual summary of the Phase 2 results."""
    print(f"\n{'='*72}")
    print(f"  Phase 2 Report: {filename}")
    print(f"{'='*72}")

    print(f"\n  Total decodings:     {info['total_decodings']:,}")
    print(f"  Cycles:              {info['n_cycles']}")
    print(f"  Unique LED indices:  {info['unique_leds']}")
    print(f"\n  Parity OK:           {info['parity_ok']:,} ({info['parity_pct']:.1f}%)")
    print(f"  In range:            {info['in_range']:,} ({info['in_range_pct']:.1f}%)")
    print(f"  Uncertain bits:      {info['has_uncertain']:,} ({info['has_uncertain_pct']:.1f}%)")
    print(f"\n  After Ph3 filters (quality>={MIN_QUALITY_INPUT}, uncertain<={MAX_UNCERTAIN_BITS}):")
    print(f"    Rejected:          {info['n_rejected']:,}")
    print(f"    Unique LEDs kept:  {info['filtered_leds']}")
    print(f"\n  Quality:  mean={info['quality']['mean']:.3f}  "
          f"median={info['quality']['median']:.3f}  "
          f"std={info['quality']['std']:.3f}  "
          f"IQR=[{info['quality']['q25']:.3f}, {info['quality']['q75']:.3f}]")
    print(f"  Confidence: mean={info['confidence']['mean']:.3f}  "
          f"median={info['confidence']['median']:.3f}")

    print(f"\n  Per-cycle breakdown:")
    print(f"  {'Cycle':>5} {'Anchors':>8} {'Parity%':>8} {'Uncertain':>10} "
          f"{'Unique LEDs':>12} {'Quality':>8} {'Confidence':>11}")
    print(f"  {'-'*5:>5} {'-'*8:>8} {'-'*8:>8} {'-'*10:>10} "
          f"{'-'*12:>12} {'-'*8:>8} {'-'*11:>11}")
    for cs in info["cycle_stats"]:
        print(f"  {cs['cycle']:>5} {cs['anchors']:>8} {cs['parity_pct']:>7.1f}% "
              f"{cs['uncertain']:>10} {cs['unique_leds']:>12} "
              f"{cs['mean_quality']:>8.3f} {cs['mean_confidence']:>11.3f}")

    # LED consistency
    lcc = info["led_cycle_counts"]
    if len(lcc) > 0:
        n_cycles = info["n_cycles"]
        print(f"\n  LED consistency across cycles:")
        print(f"    Seen in all {n_cycles} cycles: {(lcc == n_cycles).sum()}")
        for threshold in [0.75, 0.5, 0.25]:
            n_thresh = max(1, int(n_cycles * threshold))
            count = (lcc >= n_thresh).sum()
            print(f"    Seen in ≥{n_thresh} cycles ({threshold*100:.0f}%): {count}")
        print(f"    Seen in only 1 cycle: {(lcc == 1).sum()}")


# ---------------------------------------------------------------------------
# Hover tooltip helper
# ---------------------------------------------------------------------------

def _setup_hover(fig, panels: list[tuple]) -> None:
    """Attach hover tooltips to scatter panels.

    Each element of *panels* is ``(scatter_artist, ax, x_arr, y_arr, fmt_func)``
    where *fmt_func(index)* returns the tooltip string for a data point.
    """
    fig.set_layout_engine("none")

    annots = []
    for _, ax, _, _, _ in panels:
        annot = ax.annotate(
            "", xy=(0, 0),
            xytext=(12, 12), textcoords="offset points",
            bbox=dict(boxstyle="round,pad=0.3", fc="#ffffcc", ec="gray", alpha=0.95),
            fontsize=8, zorder=100,
        )
        annot.set_visible(False)
        annots.append(annot)

    state = {"active": None}

    def _on_move(event):
        new_active = None

        for i, (sc, ax, _, _, _) in enumerate(panels):
            if event.inaxes != ax:
                continue
            cont, ind_info = sc.contains(event)
            if cont:
                new_active = (i, ind_info["ind"][0])
            break

        if new_active == state["active"]:
            return

        for a in annots:
            a.set_visible(False)

        if new_active is not None:
            pi, di = new_active
            _, _, x_arr, y_arr, fmt = panels[pi]
            annot = annots[pi]
            annot.xy = (x_arr[di], y_arr[di])
            annot.set_text(fmt(di))
            annot.set_visible(True)

        state["active"] = new_active
        fig.canvas.draw_idle()

    fig.canvas.mpl_connect("motion_notify_event", _on_move)


# ---------------------------------------------------------------------------
# Plotting
# ---------------------------------------------------------------------------

def plot_spatial_map(df: pd.DataFrame, info: dict, filename: str, save_dir: Path | None) -> None:
    """Plot anchor positions coloured by decoded LED index."""
    fig, axes = plt.subplots(1, 2, figsize=(18, 9), layout="constrained")
    fig.suptitle(f"Phase 2 — Spatial Map — {filename}", fontsize=13, fontweight="bold")

    in_range_df = df[df["in_range"]].copy()
    filtered_df = df[
        df["in_range"]
        & (df["quality"] >= MIN_QUALITY_INPUT)
        & (df["uncertain_bits"] <= MAX_UNCERTAIN_BITS)
    ].copy()
    sc_left = sc_right = voted = None

    # --- Left: filtered decodings coloured by LED index (one point per cycle) ---
    ax = axes[0]
    if len(filtered_df) > 0:
        sc_left = ax.scatter(
            filtered_df["pixel_x"], filtered_df["pixel_y"],
            c=filtered_df["led_index"], cmap="turbo", s=6, alpha=0.5,
            edgecolors="none",
        )
        plt.colorbar(sc_left, ax=ax, label="LED index", shrink=0.8)
    ax.set_xlabel("Pixel X")
    ax.set_ylabel("Pixel Y")
    n_rejected = len(in_range_df) - len(filtered_df)
    ax.set_title(f"All decodings ({n_rejected} noise filtered) — coloured by LED index")
    ax.invert_yaxis()
    ax.set_aspect("equal")
    ax.grid(alpha=0.2)

    # --- Right: voted positions (median per LED) coloured by quality ---
    # Uses filtered data (matching Ph3 input criteria) to exclude noise
    ax = axes[1]
    if len(filtered_df) > 0:
        voted = filtered_df.groupby("led_index").agg(
            pixel_x=("pixel_x", "median"),
            pixel_y=("pixel_y", "median"),
            quality=("quality", "mean"),
            count=("cycle_index", "nunique"),
        ).reset_index()

        sc_right = ax.scatter(
            voted["pixel_x"], voted["pixel_y"],
            c=voted["quality"], cmap="RdYlGn", s=15, alpha=0.7,
            edgecolors="none", vmin=0, vmax=1,
        )
        plt.colorbar(sc_right, ax=ax, label="Mean quality", shrink=0.8)
    ax.set_xlabel("Pixel X")
    ax.set_ylabel("Pixel Y")
    ax.set_title("Voted positions (filtered) — coloured by quality")
    ax.invert_yaxis()
    ax.set_aspect("equal")
    ax.grid(alpha=0.2)

    # Hover tooltips (interactive mode only)
    if not save_dir:
        hover_panels = []
        if sc_left is not None:
            px = filtered_df["pixel_x"].values
            py = filtered_df["pixel_y"].values
            led = filtered_df["led_index"].values
            cyc = filtered_df["cycle_index"].values
            qual = filtered_df["quality"].values
            conf = filtered_df["mean_confidence"].values
            par = filtered_df["parity_ok"].values
            ub = filtered_df["uncertain_bits"].values
            def _fmt_left(i):
                return (f"LED {int(led[i])}\n"
                        f"px=({px[i]:.0f}, {py[i]:.0f})\n"
                        f"cycle={int(cyc[i])}  quality={qual[i]:.3f}\n"
                        f"bit_conf={conf[i]:.3f}  parity={'OK' if par[i] else 'FAIL'}\n"
                        f"uncertain={int(ub[i])}")
            hover_panels.append((sc_left, axes[0], px, py, _fmt_left))
        if sc_right is not None and voted is not None:
            vx = voted["pixel_x"].values
            vy = voted["pixel_y"].values
            vled = voted["led_index"].values
            vq = voted["quality"].values
            vc = voted["count"].values
            def _fmt_right(i):
                return (f"LED {int(vled[i])}\n"
                        f"px=({vx[i]:.0f}, {vy[i]:.0f})\n"
                        f"quality={vq[i]:.3f}  cycles={int(vc[i])}")
            hover_panels.append((sc_right, axes[1], vx, vy, _fmt_right))
        if hover_panels:
            _setup_hover(fig, hover_panels)

    if save_dir:
        out = save_dir / f"{Path(filename).stem}_ph2_spatial.png"
        fig.savefig(str(out), dpi=150, bbox_inches="tight")
        print(f"  Saved: {out}")
        plt.close(fig)
    else:
        plt.show()


def plot_quality_analysis(df: pd.DataFrame, info: dict, filename: str, save_dir: Path | None) -> None:
    """Plot quality distribution and diagnostic histograms."""
    fig, axes = plt.subplots(2, 3, figsize=(18, 10), layout="constrained")
    fig.suptitle(f"Phase 2 — Quality Analysis — {filename}", fontsize=13, fontweight="bold")

    # --- Quality histogram ---
    ax = axes[0, 0]
    ax.hist(df["quality"], bins=50, color="#2196F3", alpha=0.7, edgecolor="white")
    ax.axvline(df["quality"].median(), color="red", linestyle="--", label=f"median={df['quality'].median():.3f}")
    ax.set_xlabel("Quality score")
    ax.set_ylabel("Count")
    ax.set_title("Quality distribution")
    ax.legend(fontsize=8)
    ax.grid(alpha=0.2)

    # --- Confidence histogram ---
    ax = axes[0, 1]
    ax.hist(df["mean_confidence"], bins=50, color="#4CAF50", alpha=0.7, edgecolor="white")
    ax.axvline(df["mean_confidence"].median(), color="red", linestyle="--",
               label=f"median={df['mean_confidence'].median():.3f}")
    ax.set_xlabel("Mean confidence")
    ax.set_ylabel("Count")
    ax.set_title("Confidence distribution")
    ax.legend(fontsize=8)
    ax.grid(alpha=0.2)

    # --- Uncertain bits distribution ---
    ax = axes[0, 2]
    ub_counts = df["uncertain_bits"].value_counts().sort_index()
    ax.bar(ub_counts.index, ub_counts.values, color="#FF9800", alpha=0.7, edgecolor="white")
    ax.set_xlabel("Number of uncertain bits")
    ax.set_ylabel("Count")
    ax.set_title("Uncertain bits per anchor")
    ax.grid(alpha=0.2)

    # --- Per-cycle anchor count ---
    ax = axes[1, 0]
    cycle_counts = [cs["anchors"] for cs in info["cycle_stats"]]
    cycle_labels = [str(cs["cycle"]) for cs in info["cycle_stats"]]
    ax.bar(cycle_labels, cycle_counts, color="#9C27B0", alpha=0.7, edgecolor="white")
    ax.set_xlabel("Cycle")
    ax.set_ylabel("Anchors detected")
    ax.set_title("Anchors per cycle")
    ax.grid(alpha=0.2, axis="y")

    # --- Per-cycle parity ok rate ---
    ax = axes[1, 1]
    parity_pcts = [cs["parity_pct"] for cs in info["cycle_stats"]]
    colours = ["#4CAF50" if p >= 80 else "#FF9800" if p >= 50 else "#F44336" for p in parity_pcts]
    ax.bar(cycle_labels, parity_pcts, color=colours, alpha=0.7, edgecolor="white")
    ax.set_xlabel("Cycle")
    ax.set_ylabel("Parity OK (%)")
    ax.set_title("Parity pass rate per cycle")
    ax.set_ylim(0, 105)
    ax.axhline(80, color="green", linestyle=":", alpha=0.5, label="80% threshold")
    ax.legend(fontsize=8)
    ax.grid(alpha=0.2, axis="y")

    # --- LED index histogram ---
    ax = axes[1, 2]
    in_range_df = df[df["in_range"]]
    if len(in_range_df) > 0:
        ax.hist(in_range_df["led_index"], bins=min(100, len(in_range_df["led_index"].unique())),
                color="#00BCD4", alpha=0.7, edgecolor="white")
    ax.set_xlabel("Decoded LED index")
    ax.set_ylabel("Occurrences (across all cycles)")
    ax.set_title("LED index distribution")
    ax.grid(alpha=0.2)

    if save_dir:
        out = save_dir / f"{Path(filename).stem}_ph2_quality.png"
        fig.savefig(str(out), dpi=150, bbox_inches="tight")
        print(f"  Saved: {out}")
        plt.close(fig)
    else:
        plt.show()


def plot_cycle_consistency(df: pd.DataFrame, info: dict, filename: str, save_dir: Path | None) -> None:
    """Plot cross-cycle consistency analysis."""
    in_range_df = df[df["in_range"]].copy()
    if len(in_range_df) == 0:
        return

    fig, axes = plt.subplots(1, 3, figsize=(18, 6), layout="constrained")
    fig.suptitle(f"Phase 2 — Cross-Cycle Consistency — {filename}", fontsize=13, fontweight="bold")

    n_cycles = info["n_cycles"]

    # --- Histogram of cycles-per-LED ---
    ax = axes[0]
    lcc = info["led_cycle_counts"]
    ax.hist(lcc.values, bins=range(1, n_cycles + 2), color="#2196F3", alpha=0.7,
            edgecolor="white", align="left", rwidth=0.8)
    ax.set_xlabel("Number of cycles LED was seen in")
    ax.set_ylabel("Number of unique LEDs")
    ax.set_title("LED detection consistency")
    ax.set_xticks(range(1, n_cycles + 1))
    ax.grid(alpha=0.2, axis="y")

    # --- Spatial plot: LEDs seen in all cycles vs few ---
    ax = axes[1]
    voted = in_range_df.groupby("led_index").agg(
        pixel_x=("pixel_x", "median"),
        pixel_y=("pixel_y", "median"),
        count=("cycle_index", "nunique"),
    ).reset_index()

    consistent = voted[voted["count"] == n_cycles]
    inconsistent = voted[voted["count"] < n_cycles]

    if len(inconsistent) > 0:
        ax.scatter(inconsistent["pixel_x"], inconsistent["pixel_y"],
                   c="orange", s=10, alpha=0.5, label=f"<{n_cycles} cycles ({len(inconsistent)})",
                   edgecolors="none")
    if len(consistent) > 0:
        ax.scatter(consistent["pixel_x"], consistent["pixel_y"],
                   c="green", s=10, alpha=0.5, label=f"All {n_cycles} cycles ({len(consistent)})",
                   edgecolors="none")
    ax.set_xlabel("Pixel X")
    ax.set_ylabel("Pixel Y")
    ax.set_title("Spatial consistency")
    ax.invert_yaxis()
    ax.set_aspect("equal")
    ax.legend(fontsize=8)
    ax.grid(alpha=0.2)

    # --- Centroid spread for LEDs seen in multiple cycles ---
    ax = axes[2]
    multi_cycle_leds = in_range_df.groupby("led_index").filter(lambda g: g["cycle_index"].nunique() >= 2)
    if len(multi_cycle_leds) > 0:
        spreads = multi_cycle_leds.groupby("led_index").agg(
            x_std=("pixel_x", "std"),
            y_std=("pixel_y", "std"),
        ).reset_index()
        spreads["spread"] = np.sqrt(spreads["x_std"]**2 + spreads["y_std"]**2)
        ax.hist(spreads["spread"].dropna(), bins=50, color="#E91E63", alpha=0.7, edgecolor="white")
        median_spread = spreads["spread"].median()
        ax.axvline(median_spread, color="red", linestyle="--",
                   label=f"median={median_spread:.2f}px")
        ax.legend(fontsize=8)
    ax.set_xlabel("Centroid spread across cycles (pixels)")
    ax.set_ylabel("Number of LEDs")
    ax.set_title("Position repeatability")
    ax.grid(alpha=0.2)

    if save_dir:
        out = save_dir / f"{Path(filename).stem}_ph2_consistency.png"
        fig.savefig(str(out), dpi=150, bbox_inches="tight")
        print(f"  Saved: {out}")
        plt.close(fig)
    else:
        plt.show()


def plot_bit_analysis(df: pd.DataFrame, info: dict, filename: str, save_dir: Path | None) -> None:
    """Plot bit-level analysis showing error patterns."""
    if "direct_bits" not in df.columns or "inverted_bits" not in df.columns:
        return
    # The per-pixel decoder (the default) does not record bit strings
    df = df[df["direct_bits"].notna() & (df["direct_bits"].astype(str) != "")]
    if df.empty:
        return
    df = df.assign(inverted_bits=df["inverted_bits"].fillna("").astype(str))

    fig, axes = plt.subplots(1, 3, figsize=(18, 6), layout="constrained")
    fig.suptitle(f"Phase 2 — Bit-Level Analysis — {filename}", fontsize=13, fontweight="bold")

    # Parse bit strings
    num_bits = len(df["direct_bits"].iloc[0]) if len(df) > 0 else 0
    num_inverted = len(df["inverted_bits"].iloc[0]) if len(df) > 0 else 0

    if num_bits == 0:
        return

    # --- Bit-level ON fraction (should be ~50% for each bit) ---
    ax = axes[0]
    direct_on_fracs = []
    for bit_idx in range(num_bits):
        on_count = sum(1 for bits in df["direct_bits"] if bit_idx < len(bits) and bits[bit_idx] == "1")
        direct_on_fracs.append(on_count / len(df) if len(df) > 0 else 0)

    x = np.arange(num_bits)
    ax.bar(x, direct_on_fracs, color="#2196F3", alpha=0.7, edgecolor="white")
    ax.axhline(0.5, color="red", linestyle="--", alpha=0.5, label="Expected 50%")
    ax.set_xlabel("Bit index")
    ax.set_ylabel("Fraction ON")
    ax.set_title("Direct bit ON fraction (expect ~50%)")
    ax.set_xticks(x)
    ax.set_ylim(0, 1)
    ax.legend(fontsize=8)
    ax.grid(alpha=0.2, axis="y")

    # --- Per-bit conflict rate ---
    ax = axes[1]
    if num_inverted > 0:
        conflict_rates = []
        for bit_idx in range(num_inverted):
            conflicts = 0
            for _, row in df.iterrows():
                d = row["direct_bits"]
                inv = row["inverted_bits"]
                if bit_idx < len(d) and bit_idx < len(inv):
                    if d[bit_idx] == inv[bit_idx]:
                        conflicts += 1
            conflict_rates.append(conflicts / len(df) if len(df) > 0 else 0)

        x_inv = np.arange(num_inverted)
        colours = ["#4CAF50" if r < 0.1 else "#FF9800" if r < 0.3 else "#F44336" for r in conflict_rates]
        ax.bar(x_inv, conflict_rates, color=colours, alpha=0.7, edgecolor="white")
        ax.set_xlabel("Bit index")
        ax.set_ylabel("Conflict rate")
        ax.set_title("Direct vs inverted bit conflicts")
        ax.set_xticks(x_inv)
        ax.set_ylim(0, max(0.5, max(conflict_rates) * 1.2) if conflict_rates else 0.5)
        ax.grid(alpha=0.2, axis="y")
    else:
        ax.text(0.5, 0.5, "No inverted bits", ha="center", va="center", transform=ax.transAxes)

    # --- Parity failure spatial distribution ---
    ax = axes[2]
    parity_ok_df = df[df["parity_ok"] == True]
    parity_fail_df = df[df["parity_ok"] == False]
    if len(parity_ok_df) > 0:
        ax.scatter(parity_ok_df["pixel_x"], parity_ok_df["pixel_y"],
                   c="green", s=4, alpha=0.3, label=f"Parity OK ({len(parity_ok_df)})",
                   edgecolors="none")
    if len(parity_fail_df) > 0:
        ax.scatter(parity_fail_df["pixel_x"], parity_fail_df["pixel_y"],
                   c="red", s=8, alpha=0.6, label=f"Parity FAIL ({len(parity_fail_df)})",
                   edgecolors="none")
    ax.set_xlabel("Pixel X")
    ax.set_ylabel("Pixel Y")
    ax.set_title("Parity check — spatial distribution")
    ax.invert_yaxis()
    ax.set_aspect("equal")
    ax.legend(fontsize=8)
    ax.grid(alpha=0.2)

    if save_dir:
        out = save_dir / f"{Path(filename).stem}_ph2_bits.png"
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
        print(f"InspectPh2: config not found at {config_path}")
        return 1

    intermediate_dir = (
        Path(args.intermediate_dir) if args.intermediate_dir
        else project_dir / intermediate_subdir
    )
    if not intermediate_dir.exists():
        print(f"InspectPh2: intermediate directory not found: {intermediate_dir}")
        print("Run PostProcPh2 first.")
        return 1

    with config_path.open("r", encoding="utf-8") as f:
        proj_config = json.load(f)

    videos = proj_config.get("videos", [])
    if not videos:
        print("InspectPh2: no videos in config")
        return 1

    # Select videos
    if args.video:
        selected = [i - 1 for i in args.video if 1 <= i <= len(videos)]
        if not selected:
            print("InspectPh2: no valid video indices")
            return 1
    else:
        selected = list(range(len(videos)))

    selected = filter_selected_by_intensity(videos, selected, args.intensity)
    if not selected:
        print("InspectPh2: no videos remaining after intensity filter")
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
        csv_name = csv_stem + "_ph2.csv"
        csv_path = intermediate_dir / csv_name

        if not csv_path.exists():
            print(f"InspectPh2: Phase 2 CSV not found: {csv_path}")
            print("Run PostProcPh2 first.")
            continue

        # Use csv_stem as the label for plots/saves when it differs from filename stem
        plot_label = csv_stem if csv_stem != Path(filename).stem else filename

        df = pd.read_csv(csv_path, dtype={"direct_bits": str, "inverted_bits": str})
        info = analyse_ph2(df)

        print_summary(plot_label, info)
        plot_spatial_map(df, info, plot_label, save_dir)
        plot_quality_analysis(df, info, plot_label, save_dir)
        plot_cycle_consistency(df, info, plot_label, save_dir)
        plot_bit_analysis(df, info, plot_label, save_dir)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
