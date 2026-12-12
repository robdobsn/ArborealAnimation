"""ViewPointCloud: Interactive 3D visualization of LED positions.

This script provides an interactive 3D visualization of the LED point cloud,
with LEDs colored by confidence level.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common.config_loader import load_config, add_common_arguments

import numpy as np
try:
    import open3d as o3d
except ImportError:
    sys.exit("ViewPointCloud needs Open3D, which is not available on this platform (no Python 3.12 "
             "build for Intel Macs). Use 'python -m methods.parallel.InspectPh4 <project>' or the "
             "server's 3D view instead.")
import pandas as pd


def load_led_positions(csv_path: Path) -> pd.DataFrame:
    """Load LED positions from CSV file."""
    if not csv_path.exists():
        raise FileNotFoundError(f"LED positions file not found: {csv_path}")
    
    df = pd.read_csv(csv_path)
    required_cols = ['led_index', 'x_mm', 'y_mm', 'z_mm', 'confidence']
    missing = [col for col in required_cols if col not in df.columns]
    if missing:
        raise ValueError(f"Missing required columns: {missing}")
    
    return df


def confidence_to_color(confidence: float) -> tuple[float, float, float]:
    """Map confidence value to RGB color.
    
    Low confidence (0.0-0.5): Red to Yellow
    High confidence (0.5-1.0): Yellow to Green
    """
    if confidence < 0.5:
        # Red to Yellow (low confidence)
        ratio = confidence * 2.0  # 0-0.5 -> 0-1
        return (1.0, ratio, 0.0)
    else:
        # Yellow to Green (high confidence)
        ratio = (confidence - 0.5) * 2.0  # 0.5-1.0 -> 0-1
        return (1.0 - ratio, 1.0, 0.0)


def create_point_cloud(df: pd.DataFrame, point_size: float = 50.0) -> o3d.geometry.PointCloud:
    """Create Open3D point cloud from LED positions DataFrame."""
    # Extract positions (convert mm to meters for better visualization scale)
    positions = df[['x_mm', 'y_mm', 'z_mm']].values / 1000.0  # mm to meters
    
    # Create point cloud
    pcd = o3d.geometry.PointCloud()
    pcd.points = o3d.utility.Vector3dVector(positions)
    
    # Color by confidence
    colors = np.array([confidence_to_color(c) for c in df['confidence'].values])
    pcd.colors = o3d.utility.Vector3dVector(colors)
    
    return pcd


def create_coordinate_frame(size: float = 1.0) -> o3d.geometry.TriangleMesh:
    """Create coordinate frame (X=red, Y=green, Z=blue)."""
    return o3d.geometry.TriangleMesh.create_coordinate_frame(size=size)


def create_legend_text() -> str:
    """Create legend text for confidence coloring."""
    return """
LED Confidence Color Scale:
  Red:    0.0 - 0.25 (Very Low)
  Orange: 0.25 - 0.5 (Low - Single Camera)
  Yellow: 0.5 - 0.75 (Medium)
  Green:  0.75 - 1.0 (High - Multi Camera)

Controls:
  Left mouse: Rotate
  Right mouse: Pan
  Scroll: Zoom
  Hover: Show LED index at cursor
  Bottom bar: Type LED index + Enter to highlight, use ◀ ▶ to step
  Q/ESC: Quit
"""


def visualize_point_cloud(
    df: pd.DataFrame,
    pcd: o3d.geometry.PointCloud,
    show_axes: bool = True,
    window_name: str = "LED Point Cloud Viewer",
) -> None:
    """Display interactive 3D point cloud with hover-to-inspect and LED selector."""
    import open3d.visualization.gui as gui
    import open3d.visualization.rendering as rendering

    led_indices = df['led_index'].values
    confidences = df['confidence'].values
    positions = df[['x_mm', 'y_mm', 'z_mm']].values / 1000.0  # metres
    base_colors = np.array([confidence_to_color(c) for c in confidences])

    # Sorted list of LED indices for prev/next navigation
    sorted_led_indices = np.sort(np.unique(led_indices))
    led_idx_to_row = {int(led_indices[i]): i for i in range(len(led_indices))}

    app = gui.Application.instance
    app.initialize()

    window = app.create_window(window_name, 1280, 960)
    em = window.theme.font_size

    # -- 3D scene -------------------------------------------------------
    scene_widget = gui.SceneWidget()
    scene_widget.scene = rendering.Open3DScene(window.renderer)
    scene_widget.scene.set_background([0.1, 0.1, 0.15, 1.0])

    mat = rendering.MaterialRecord()
    mat.point_size = 5.0
    mat.shader = "defaultUnlit"
    scene_widget.scene.add_geometry("points", pcd, mat)

    if show_axes:
        coord_frame = create_coordinate_frame(size=1.0)
        axis_mat = rendering.MaterialRecord()
        axis_mat.shader = "defaultLit"
        scene_widget.scene.add_geometry("axes", coord_frame, axis_mat)

    bounds = pcd.get_axis_aligned_bounding_box()
    scene_widget.setup_camera(60.0, bounds, bounds.get_center())

    # -- Bottom panel: hover info row + selector row --------------------
    info_label = gui.Label("Hover over an LED to see its index")
    info_label.text_color = gui.Color(1.0, 1.0, 1.0)

    go_label = gui.Label("Go to LED:")
    go_label.text_color = gui.Color(0.8, 0.8, 0.8)

    index_edit = gui.TextEdit()
    index_edit.placeholder_text = "index"

    prev_btn = gui.Button(" \u25C0 ")
    next_btn = gui.Button(" \u25B6 ")

    sel_label = gui.Label("")
    sel_label.text_color = gui.Color(0.4, 1.0, 1.0)

    info_row = gui.Horiz(0.25 * em,
                         gui.Margins(0.5 * em, 0.25 * em, 0.5 * em, 0))
    info_row.add_child(info_label)

    sel_row = gui.Horiz(0.25 * em,
                        gui.Margins(0.5 * em, 0.15 * em, 0.5 * em, 0.25 * em))
    sel_row.add_child(go_label)
    sel_row.add_child(index_edit)
    sel_row.add_child(prev_btn)
    sel_row.add_child(next_btn)
    sel_row.add_stretch()
    sel_row.add_child(sel_label)

    panel = gui.Vert(0, gui.Margins(0, 0, 0, 0))
    panel.add_child(info_row)
    panel.add_child(sel_row)

    window.add_child(scene_widget)
    window.add_child(panel)

    # -- Mutable state --------------------------------------------------
    HIGHLIGHT_COLOR_ON = [0.0, 1.0, 1.0]   # cyan
    HIGHLIGHT_COLOR_OFF = [1.0, 0.3, 1.0]   # magenta
    state = {
        "dragging": False,
        "selected_row": -1,          # row index into positions array
        "selected_led_idx": -1,      # actual LED index
        "blink_on": True,
        "elapsed": 0.0,
    }

    def _update_highlight():
        """Add or update the highlight sphere for the selected LED."""
        row = state["selected_row"]
        # Remove old highlight
        scene_widget.scene.remove_geometry("highlight")
        if row < 0:
            window.post_redraw()
            return
        pos = positions[row]
        sphere = o3d.geometry.TriangleMesh.create_sphere(radius=0.025)
        sphere.translate(pos)
        sphere.compute_vertex_normals()
        color = HIGHLIGHT_COLOR_ON if state["blink_on"] else HIGHLIGHT_COLOR_OFF
        sphere.paint_uniform_color(color)

        h_mat = rendering.MaterialRecord()
        h_mat.shader = "defaultUnlit"
        scene_widget.scene.add_geometry("highlight", sphere, h_mat)
        window.post_redraw()

    def _select_led(led_idx: int):
        """Select an LED by its index."""
        if led_idx not in led_idx_to_row:
            sel_label.text = f"LED {led_idx} not in point cloud"
            state["selected_row"] = -1
            state["selected_led_idx"] = -1
            _update_highlight()
            return
        row = led_idx_to_row[led_idx]
        state["selected_row"] = row
        state["selected_led_idx"] = led_idx
        state["blink_on"] = True
        conf = float(confidences[row])
        p = positions[row] * 1000.0
        sel_label.text = (
            f"Selected: LED {led_idx}  |  Confidence: {conf:.3f}  |  "
            f"({p[0]:.0f}, {p[1]:.0f}, {p[2]:.0f}) mm"
        )
        _update_highlight()

    def _navigate(delta: int):
        """Move to next (+1) or previous (-1) LED in sorted order."""
        if len(sorted_led_indices) == 0:
            return
        cur = state["selected_led_idx"]
        if cur < 0:
            # Nothing selected yet — start at first or last
            new_idx = sorted_led_indices[0] if delta > 0 else sorted_led_indices[-1]
        else:
            pos_in_sorted = int(np.searchsorted(sorted_led_indices, cur))
            new_pos = pos_in_sorted + delta
            new_pos = max(0, min(new_pos, len(sorted_led_indices) - 1))
            new_idx = int(sorted_led_indices[new_pos])
        index_edit.text_value = str(new_idx)
        _select_led(new_idx)

    def _on_go_text(text):
        """Called when the user presses Enter in the text field."""
        text = text.strip()
        if not text:
            return
        try:
            led_idx = int(text)
        except ValueError:
            sel_label.text = f"'{text}' is not a valid integer"
            return
        _select_led(led_idx)

    def _on_prev():
        _navigate(-1)

    def _on_next():
        _navigate(1)

    index_edit.set_on_value_changed(_on_go_text)
    prev_btn.set_on_clicked(_on_prev)
    next_btn.set_on_clicked(_on_next)

    # -- Layout ---------------------------------------------------------
    def on_layout(ctx):
        r = window.content_rect
        pref = panel.calc_preferred_size(ctx, gui.Widget.Constraints())
        panel_h = int(pref.height)
        scene_widget.frame = gui.Rect(
            r.x, r.y, r.width, r.height - panel_h)
        panel.frame = gui.Rect(
            r.x, r.y + r.height - panel_h, r.width, panel_h)

    # -- Hover picking --------------------------------------------------
    def _pick_nearest(mx, my):
        frame = scene_widget.frame
        lx, ly = mx - frame.x, my - frame.y
        w, h = frame.width, frame.height
        if w <= 0 or h <= 0 or len(positions) == 0:
            return

        cam = scene_widget.scene.camera
        view = np.asarray(cam.get_view_matrix())
        proj = np.asarray(cam.get_projection_matrix())

        vp = proj @ view
        pts_h = np.hstack([positions, np.ones((len(positions), 1))])
        clip = (vp @ pts_h.T).T

        w_clip = clip[:, 3]
        valid = w_clip > 1e-6

        sx = np.full(len(positions), np.inf)
        sy = np.full(len(positions), np.inf)
        sx[valid] = (clip[valid, 0] / w_clip[valid] * 0.5 + 0.5) * w
        sy[valid] = (0.5 - clip[valid, 1] / w_clip[valid] * 0.5) * h

        dist_sq = (sx - lx) ** 2 + (sy - ly) ** 2
        idx = int(np.argmin(dist_sq))

        if dist_sq[idx] < 625:  # within ~25 px
            led_idx = int(led_indices[idx])
            conf = float(confidences[idx])
            p = positions[idx] * 1000.0
            info_label.text = (
                f"LED {led_idx}  |  Confidence: {conf:.3f}  |  "
                f"({p[0]:.0f}, {p[1]:.0f}, {p[2]:.0f}) mm"
            )
        else:
            info_label.text = "Hover over an LED to see its index"

        window.post_redraw()

    def on_mouse(event):
        if event.type == gui.MouseEvent.Type.BUTTON_DOWN:
            state["dragging"] = True
        elif event.type == gui.MouseEvent.Type.BUTTON_UP:
            state["dragging"] = False
        elif (event.type == gui.MouseEvent.Type.MOVE
              and not state["dragging"]):
            _pick_nearest(event.x, event.y)
        return gui.Widget.EventCallbackResult.IGNORED

    # -- Blink timer ----------------------------------------------------
    import time as _time
    state["last_tick"] = _time.monotonic()

    def on_tick():
        now = _time.monotonic()
        dt = now - state["last_tick"]
        state["last_tick"] = now
        if state["selected_row"] < 0:
            return True
        state["elapsed"] += dt
        if state["elapsed"] >= 0.5:
            state["elapsed"] = 0.0
            state["blink_on"] = not state["blink_on"]
            _update_highlight()
        return True

    window.set_on_layout(on_layout)
    scene_widget.set_on_mouse(on_mouse)
    window.set_on_tick_event(on_tick)

    # Print legend
    print(create_legend_text())

    app.run()


def parse_args() -> argparse.Namespace:
    config = load_config()
    parser = argparse.ArgumentParser(
        description="Inspect Phase 4: Visualize 3D LED positions",
    )
    add_common_arguments(parser, config, include_video=False)
    
    output_subdir_default = config.get("post_processing.output_subdir", "output")
    output_filename_default = config.get("post_processing.output_filename", "led_positions.csv")
    
    parser.add_argument(
        "--output",
        type=Path,
        help=f"Path to LED positions CSV file (default: <project>/{output_subdir_default}/{output_filename_default})",
    )
    parser.add_argument(
        "--no-axes",
        action="store_true",
        help="Hide coordinate axes",
    )
    parser.add_argument(
        "--point-size",
        type=float,
        default=5.0,
        help="Size of LED points in visualization (default: 5.0)",
    )
    
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = load_config()
    
    # Determine output path
    output_subdir = config.get("post_processing.output_subdir", "output")
    output_filename = config.get("post_processing.output_filename", "led_positions.csv")
    
    if args.output:
        led_positions_path = args.output
    else:
        project_dir = args.projects_root / args.project
        led_positions_path = project_dir / output_subdir / output_filename
    
    print(f"{'='*80}")
    print("InspectPh4: 3D LED Point Cloud Viewer")
    print(f"{'='*80}")
    print(f"Project: {args.project}")
    print(f"LED positions: {led_positions_path}")
    print()
    
    # Load LED positions
    try:
        df = load_led_positions(led_positions_path)
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error: {exc}")
        return 1
    
    print(f"Loaded {len(df)} LED positions")
    print()
    print("Confidence distribution:")
    high = len(df[df['confidence'] > 0.7])
    med = len(df[(df['confidence'] > 0.5) & (df['confidence'] <= 0.7)])
    low = len(df[df['confidence'] <= 0.5])
    print(f"  High (>0.7):    {high:4d} LEDs (Green)")
    print(f"  Medium (0.5-0.7): {med:4d} LEDs (Yellow)")
    print(f"  Low (<=0.5):    {low:4d} LEDs (Red-Orange)")
    print()
    print("Coordinate ranges:")
    print(f"  X: [{df['x_mm'].min():.1f}, {df['x_mm'].max():.1f}] mm")
    print(f"  Y: [{df['y_mm'].min():.1f}, {df['y_mm'].max():.1f}] mm")
    print(f"  Z: [{df['z_mm'].min():.1f}, {df['z_mm'].max():.1f}] mm")
    print()
    print("Opening 3D viewer...")
    print()
    
    # Create point cloud
    pcd = create_point_cloud(df, point_size=args.point_size)
    
    # Visualize
    visualize_point_cloud(
        df,
        pcd,
        show_axes=not args.no_axes,
        window_name=f"InspectPh4: {args.project}",
    )
    
    print("Viewer closed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
