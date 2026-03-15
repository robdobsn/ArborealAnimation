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
import open3d as o3d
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
  Ctrl+C: Copy view
  R: Reset view
  Q/ESC: Quit
"""


def visualize_point_cloud(
    pcd: o3d.geometry.PointCloud,
    show_axes: bool = True,
    window_name: str = "LED Point Cloud Viewer",
) -> None:
    """Display interactive 3D point cloud visualization."""
    geometries = [pcd]
    
    if show_axes:
        # Add coordinate frame (1 meter = 1000mm)
        coord_frame = create_coordinate_frame(size=1.0)
        geometries.append(coord_frame)
    
    # Create visualizer
    vis = o3d.visualization.Visualizer()
    vis.create_window(window_name=window_name, width=1280, height=960)
    
    # Add geometries
    for geom in geometries:
        vis.add_geometry(geom)
    
    # Set rendering options
    render_option = vis.get_render_option()
    render_option.point_size = 5.0
    render_option.background_color = np.array([0.1, 0.1, 0.15])  # Dark blue-gray
    render_option.show_coordinate_frame = show_axes
    
    # Set camera view (initial position)
    ctr = vis.get_view_control()
    ctr.set_zoom(0.8)
    ctr.set_front([0.5, -0.5, -0.7])  # View from front-right-top
    ctr.set_lookat([0, 0, 1.5])  # Look at center of tree
    ctr.set_up([0, 0, 1])  # Z is up
    
    # Print legend
    print(create_legend_text())
    
    # Run visualization
    vis.run()
    vis.destroy_window()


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
        pcd,
        show_axes=not args.no_axes,
        window_name=f"InspectPh4: {args.project}",
    )
    
    print("Viewer closed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
