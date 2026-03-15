"""PostProcPh4: Triangulate LED positions from voted 2D positions.

This script takes the voted 2D LED positions from PostProcPh3 and triangulates
them into 3D positions using camera geometry.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path
from typing import Iterable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common.config_loader import load_config, add_common_arguments
from common.camera import CameraPose, load_camera_pose  # shared with simulator

import cv2
import numpy as np
import pandas as pd


@dataclass
class Observation:
    led_index: int
    centroid: np.ndarray  # (x, y) in pixels
    quality: float
    video_index: int  # Which video this observation came from


@dataclass
class LedEstimate:
    index: int
    position: np.ndarray
    mean_residual: float
    inliers: int
    outliers: int
    mean_strength: float
    confidence: float
    is_single_camera: bool = False


def load_video_config(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as handle:
        config = json.load(handle)
    if not isinstance(config, dict) or "videos" not in config:
        raise ValueError("Configuration file must contain a 'videos' key")
    if not isinstance(config["videos"], list):
        raise ValueError("'videos' must be a list")
    return config["videos"]


def pixel_to_world_direction(
    centroid: np.ndarray,
    pose: CameraPose,
) -> np.ndarray:
    x, y = centroid
    u = (x - pose.cx) / pose.fx
    v = (pose.cy - y) / pose.fy
    cam_dir = np.array([u, v, 1.0], dtype=float)
    cam_dir /= np.linalg.norm(cam_dir)
    world_dir = pose.rotation @ cam_dir
    return world_dir / np.linalg.norm(world_dir)


def project_single_camera_to_surface(
    obs: Observation,
    pose: CameraPose,
    pixel_range: dict,
    sphere_center_z: float,
    sphere_radius: float,
    cylinder_radius: float,
    lowest_height: float,
) -> np.ndarray:
    """Project a single-camera observation onto sphere-cylinder tree model.
    
    Uses pixel X to determine angular position and pixel Y to determine height.
    Projects onto sphere if height is above cylinder top, otherwise onto cylinder.
    """
    # Map pixel Y to height Z (same as multi-camera)
    pixel_y = obs.centroid[1]
    if pixel_range["max_y"] > pixel_range["min_y"]:
        y_ratio = (pixel_y - pixel_range["min_y"]) / (pixel_range["max_y"] - pixel_range["min_y"])
        z_height = pose.highest_led_height_mm - y_ratio * (pose.highest_led_height_mm - pose.lowest_led_height_mm)
    else:
        z_height = (pose.highest_led_height_mm + pose.lowest_led_height_mm) / 2
    
    # Map pixel X to angle around tree
    # Pixel X range maps to angular range based on camera's field of view
    pixel_x = obs.centroid[0]
    if pixel_range["max_x"] > pixel_range["min_x"]:
        x_ratio = (pixel_x - pixel_range["min_x"]) / (pixel_range["max_x"] - pixel_range["min_x"])
    else:
        x_ratio = 0.5
    
    # Get camera angle and calculate LED angle relative to camera
    camera_angle_deg = float(pose.position[1] / pose.position[0]) if pose.position[0] != 0 else 0
    camera_angle_rad = np.arctan2(pose.position[1], pose.position[0])
    
    # Map x_ratio to angular offset from camera view
    # Assume camera sees approximately 60 degree horizontal FOV
    # Center of view (x_ratio=0.5) is at camera angle
    # Left edge (x_ratio=0) is at camera_angle - 30deg
    # Right edge (x_ratio=1) is at camera_angle + 30deg
    fov_rad = np.deg2rad(60.0)
    angular_offset = (x_ratio - 0.5) * fov_rad
    led_angle = camera_angle_rad + angular_offset
    
    # Determine if LED is on sphere or cylinder
    cylinder_top_z = sphere_center_z - sphere_radius
    
    if z_height > cylinder_top_z:
        # LED is on sphere
        # Project onto sphere surface at the given height
        # Sphere equation: x^2 + y^2 + (z - center_z)^2 = radius^2
        z_offset = z_height - sphere_center_z
        if abs(z_offset) <= sphere_radius:
            horizontal_radius = np.sqrt(sphere_radius**2 - z_offset**2)
        else:
            # Clamp to sphere surface
            horizontal_radius = 0.0 if z_height > sphere_center_z + sphere_radius else sphere_radius
        
        x_pos = horizontal_radius * np.cos(led_angle)
        y_pos = horizontal_radius * np.sin(led_angle)
    else:
        # LED is on cylinder
        x_pos = cylinder_radius * np.cos(led_angle)
        y_pos = cylinder_radius * np.sin(led_angle)
    
    return np.array([x_pos, y_pos, z_height], dtype=float)


def triangulate_led(
    rays: Iterable[tuple[np.ndarray, np.ndarray]],
) -> tuple[np.ndarray, float]:
    A = np.zeros((3, 3), dtype=float)
    b = np.zeros(3, dtype=float)
    for origin, direction in rays:
        d = direction / np.linalg.norm(direction)
        I = np.eye(3)
        proj = I - np.outer(d, d)
        A += proj
        b += proj @ origin
    try:
        position = np.linalg.solve(A, b)
    except np.linalg.LinAlgError:
        raise ValueError("Triangulation matrix is singular")

    residuals: list[float] = []
    for origin, direction in rays:
        d = direction / np.linalg.norm(direction)
        diff = position - origin
        distance = np.linalg.norm(diff - (diff @ d) * d)
        residuals.append(float(distance))
    mean_residual = float(np.mean(residuals)) if residuals else float("nan")
    return position, mean_residual


def ray_point_distance(point: np.ndarray, origin: np.ndarray, direction: np.ndarray) -> float:
    unit_dir = direction / np.linalg.norm(direction)
    diff = point - origin
    projection = diff @ unit_dir
    closest = unit_dir * projection
    return float(np.linalg.norm(diff - closest))


def consensus_triangulation(
    rays: list[tuple[np.ndarray, np.ndarray]],
    weights: list[float],
    inlier_threshold: float,
    min_inliers: int,
) -> tuple[np.ndarray, list[float], list[int]] | None:
    total = len(rays)
    if total < min_inliers:
        return None

    candidates: list[tuple[np.ndarray, list[int], float]] = []
    for i, j in combinations(range(total), 2):
        subset = [rays[i], rays[j]]
        try:
            candidate, _ = triangulate_led(subset)
        except ValueError:
            continue

        distances = [ray_point_distance(candidate, origin, direction) for origin, direction in rays]
        inliers = [idx for idx, dist in enumerate(distances) if dist <= inlier_threshold]
        if len(inliers) < min_inliers:
            continue
        weight_sum = sum(weights[idx] for idx in inliers)
        mean_inlier_distance = float(np.mean([distances[idx] for idx in inliers]))
        candidates.append((candidate, inliers, weight_sum - mean_inlier_distance))

    if not candidates:
        return None

    # Choose candidate with most inliers, then highest weighted score
    def candidate_key(item: tuple[np.ndarray, list[int], float]) -> tuple[int, float]:
        _, inliers, score = item
        return (len(inliers), score)

    best_candidate, best_inliers, _ = max(candidates, key=candidate_key)
    inlier_rays = [rays[idx] for idx in best_inliers]

    try:
        refined_position, _ = triangulate_led(inlier_rays)
    except ValueError:
        refined_position = best_candidate

    final_distances = [ray_point_distance(refined_position, origin, direction) for origin, direction in rays]
    final_inliers = [idx for idx, dist in enumerate(final_distances) if dist <= inlier_threshold]
    if len(final_inliers) < min_inliers:
        return None

    return refined_position, final_distances, final_inliers


def parse_args() -> argparse.Namespace:
    config = load_config()
    parser = argparse.ArgumentParser(
        description="Post-processing phase 3: triangulate LED positions from voted 2D positions",
    )
    add_common_arguments(parser, config, include_video=False)
    intermediate_default = config.get("post_processing.intermediate_subdir", "intermediate")
    output_subdir_default = config.get("post_processing.output_subdir", "output")
    output_filename_default = config.get("post_processing.output_filename", "led_positions.csv")
    fov_default = config.get("post_processing.phase2.fov_deg", 60.0)
    target_height_default = config.get("post_processing.phase2.target_height_mm", 1200.0)
    
    parser.add_argument(
        "--intermediate-dir",
        type=Path,
        help=f"Directory containing voted 2D positions (default: <project>/{intermediate_default})",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help=f"Destination CSV for triangulated LED positions (default: <project>/{output_subdir_default}/{output_filename_default})",
    )
    parser.add_argument(
        "--fov-deg",
        type=float,
        default=fov_default,
        help=f"Assumed horizontal field of view of the cameras in degrees (default: {fov_default})",
    )
    parser.add_argument(
        "--target-height-mm",
        type=float,
        default=target_height_default,
        help=f"Approximate height (mm) of the tree centre used as the camera look-at target (default: {target_height_default})",
    )
    parser.add_argument(
        "--min-observations",
        type=int,
        default=2,
        help="Minimum number of camera observations required to triangulate an LED",
    )
    parser.add_argument(
        "--max-residual-mm",
        type=float,
        default=2000.0,
        help="Discard LED solutions whose mean residual exceeds this threshold (default: 2000 mm)",
    )
    parser.add_argument(
        "--inlier-threshold-mm",
        type=float,
        default=200.0,
        help="Maximum ray-to-point distance (mm) for consensus triangulation",
    )
    parser.add_argument(
        "--min-quality",
        type=float,
        default=0.2,
        help="Minimum quality threshold for LED observations (default: 0.2)",
    )
    
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = load_config()
    
    # Load configuration defaults
    intermediate_subdir = config.get("post_processing.intermediate_subdir", "intermediate")
    output_subdir = config.get("post_processing.output_subdir", "output")
    output_filename = config.get("post_processing.output_filename", "led_positions.csv")
    
    project_dir = args.projects_root / args.project
    config_path = project_dir / "config.json"

    if not config_path.exists():
        print(f"PostProcPh4: configuration not found for project '{args.project}' at {config_path}")
        return 1

    intermediate_dir = args.intermediate_dir if args.intermediate_dir else project_dir / intermediate_subdir
    output_path = args.output if args.output else project_dir / output_subdir / output_filename

    try:
        videos = load_video_config(config_path)
    except (OSError, ValueError) as exc:
        print(f"Error reading config: {exc}")
        return 1

    if not videos:
        print("PostProcPh4: no videos found in config; nothing to do")
        return 0

    print(f"{'='*80}")
    print("PostProcPh4: 3D LED Position Computation")
    print(f"{'='*80}")
    print(f"Project: {args.project}")
    print(f"Input: {intermediate_dir}")
    print(f"Output: {output_path}")
    print()

    # Load camera angles and check for 90-degree spacing
    camera_angles = []
    for idx, video in enumerate(videos):
        angle = float(video.get("camera_angle_deg", 0.0))
        camera_angles.append(angle)
        print(f"Video {idx + 1}: Camera angle = {angle}°")
    
    # Check if cameras are 90 degrees apart
    sorted_angles = sorted(set(camera_angles))
    if len(sorted_angles) > 1:
        angle_diffs = [sorted_angles[i+1] - sorted_angles[i] for i in range(len(sorted_angles)-1)]
        angle_diffs.append((sorted_angles[0] + 360) - sorted_angles[-1])  # Wrap-around
        
        if not all(abs(diff - 90) < 5 for diff in angle_diffs):  # 5 degree tolerance
            print(f"\n[WARNING] Camera angles are not 90° apart:")
            print(f"  Angles: {sorted_angles}")
            print(f"  Differences: {angle_diffs}")
            print(f"  3D positioning may be less accurate\n")
    
    # Load Ph3 voted 2D positions (with mm coordinates) for each video
    video_data: list[dict] = []
    
    for idx, video in enumerate(videos):
        filename = video.get("filename")
        if not isinstance(filename, str):
            print(f"Video {idx + 1}: missing filename; skipping")
            video_data.append({"angle": camera_angles[idx], "df": None})
            continue

        video_path = Path(filename)
        voted_path = intermediate_dir / f"{video_path.stem}_ph3_led_positions_2d_voted.csv"
        
        if not voted_path.exists():
            print(f"Video {idx + 1}: {voted_path.name} not found; skipping")
            video_data.append({"angle": camera_angles[idx], "df": None})
            continue
        
        try:
            df = pd.read_csv(voted_path)
            
            # Filter out rows without mm coordinates
            if "x_mm" not in df.columns or "y_mm" not in df.columns:
                print(f"Video {idx + 1}: Missing x_mm/y_mm columns in {voted_path.name}; skipping")
                video_data.append({"angle": camera_angles[idx], "df": None})
                continue
            
            df = df[df["x_mm"].notna() & df["y_mm"].notna()]
            
            if "quality" in df.columns:
                df = df[df["quality"] >= args.min_quality]
            
            video_data.append({"angle": camera_angles[idx], "df": df})
            print(f"Video {idx + 1}: Loaded {len(df)} LED observations from {voted_path.name}")
            
        except Exception as exc:
            print(f"Video {idx + 1}: Error loading observations: {exc}")
            video_data.append({"angle": camera_angles[idx], "df": None})

    # Group observations by LED index across videos
    all_led_indices = set()
    for vd in video_data:
        if vd["df"] is not None:
            all_led_indices.update(vd["df"]["led_index"].unique())
    
    if not all_led_indices:
        print("\nNo LED observations found across any video")
        return 1
    
    print(f"\nFound {len(all_led_indices)} unique LEDs across {len(videos)} videos")
    print(f"\nComputing 3D positions...")
    print(f"  Minimum observations: {args.min_observations}")
    print()

    # Compute 3D position for each LED
    estimates: list[LedEstimate] = []
    skipped_count = 0
    
    for led_index in sorted(all_led_indices):
        # Collect observations for this LED from all videos
        observations_by_angle = {}  # angle -> (x_mm, y_mm, quality)
        
        for vd in video_data:
            if vd["df"] is None:
                continue
            
            led_rows = vd["df"][vd["df"]["led_index"] == led_index]
            if len(led_rows) == 0:
                continue
            
            # Take the first row if multiple (shouldn't happen with voted data)
            row = led_rows.iloc[0]
            angle = vd["angle"]
            x_mm = float(row["x_mm"])
            y_mm = float(row["y_mm"])
            quality = float(row.get("quality", 1.0))
            
            observations_by_angle[angle] = (x_mm, y_mm, quality)
        
        if len(observations_by_angle) < args.min_observations:
            skipped_count += 1
            continue
        
        # Compute Z (vertical height) as average of all y_mm values
        y_mm_values = [obs[1] for obs in observations_by_angle.values()]
        qualities = [obs[2] for obs in observations_by_angle.values()]
        
        # Use quality-weighted average for Z
        z_mm = sum(y * q for y, q in zip(y_mm_values, qualities)) / sum(qualities)
        
        # Compute X and Y (horizontal plane) from x_mm observations at different angles
        # Group observations by approximate angle (0°, 90°, 180°, 270°)
        angle_groups = {0: [], 90: [], 180: [], 270: []}
        
        for angle, (x_mm, y_mm, quality) in observations_by_angle.items():
            # Normalize angle to 0-360
            normalized_angle = angle % 360
            
            # Find closest reference angle
            closest_ref = min(angle_groups.keys(), key=lambda a: min(abs(normalized_angle - a), abs(normalized_angle - a + 360), abs(normalized_angle - a - 360)))
            
            angle_groups[closest_ref].append((x_mm, quality))
        
        # Compute horizontal coordinates
        # 0° and 180° provide X coordinate (average if both available)
        # 90° and 270° provide Y coordinate (average if both available)
        x_coords = []
        y_coords = []
        
        # X coordinate from 0° and 180° observations
        for angle in [0, 180]:
            if angle_groups[angle]:
                # Average x_mm values (quality-weighted)
                x_values = [obs[0] for obs in angle_groups[angle]]
                x_qualities = [obs[1] for obs in angle_groups[angle]]
                avg_x = sum(x * q for x, q in zip(x_values, x_qualities)) / sum(x_qualities)
                # 180° observations see negative X (opposite side)
                if angle == 180:
                    avg_x = -avg_x
                x_coords.append(avg_x)
        
        # Y coordinate from 90° and 270° observations
        for angle in [90, 270]:
            if angle_groups[angle]:
                # Average x_mm values (quality-weighted)
                y_values = [obs[0] for obs in angle_groups[angle]]
                y_qualities = [obs[1] for obs in angle_groups[angle]]
                avg_y = sum(y * q for y, q in zip(y_values, y_qualities)) / sum(y_qualities)
                # 270° observations see negative Y (opposite side)
                if angle == 270:
                    avg_y = -avg_y
                y_coords.append(avg_y)
        
        # Use average if multiple observations available
        x_mm_3d = sum(x_coords) / len(x_coords) if x_coords else 0.0
        y_mm_3d = sum(y_coords) / len(y_coords) if y_coords else 0.0
        
        # Calculate confidence based on number of observations and quality
        mean_quality = sum(qualities) / len(qualities)
        observation_ratio = len(observations_by_angle) / 4.0  # Ideal is 4 angles
        
        confidence = 0.3 + 0.4 * observation_ratio + 0.3 * mean_quality
        confidence = max(0.1, min(1.0, confidence))
        
        position = np.array([x_mm_3d, y_mm_3d, z_mm], dtype=float)
        
        estimates.append(
            LedEstimate(
                index=led_index,
                position=position,
                mean_residual=0.0,  # Not applicable for this simple method
                inliers=len(observations_by_angle),
                outliers=0,
                mean_strength=mean_quality,
                confidence=confidence,
                is_single_camera=False,
            )
        )

    if not estimates:
        print("PostProcPh4: no LED positions could be computed")
        print(f"Skipped {skipped_count} LEDs (insufficient observations or quality)")
        return 1
    
    print(f"\nSuccessfully processed {len(estimates)} LEDs")
    if skipped_count > 0:
        print(f"  Skipped: {skipped_count} LEDs (insufficient observations)")

    # Write output
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(
        [
            {
                "led_index": est.index,
                "x_mm": est.position[0],
                "y_mm": est.position[1],
                "z_mm": est.position[2],
                "mean_residual_mm": est.mean_residual,
                "inliers": est.inliers,
                "outliers": est.outliers,
                "mean_strength": est.mean_strength,
                "confidence": est.confidence,
            }
            for est in estimates
        ]
    ).sort_values("led_index")
    df.to_csv(output_path, index=False)

    print(f"\n{'='*80}")
    print("3D Position Computation Summary")
    print(f"{'='*80}")
    print(f"[OK] Computed 3D positions for {len(df)} LEDs -> {output_path}")
    print(f"\nQuality Metrics:")
    print(f"  Mean confidence:    {df['confidence'].mean():.3f} (±{df['confidence'].std():.3f})")
    print(f"  High confidence:    {len(df[df['confidence'] > 0.7])} LEDs (confidence > 0.7)")
    print(f"  Medium confidence:  {len(df[(df['confidence'] > 0.5) & (df['confidence'] <= 0.7)])} LEDs (0.5-0.7)")
    print(f"  Low confidence:     {len(df[df['confidence'] <= 0.5])} LEDs (<= 0.5)")
    print(f"\n3D Coordinate Ranges:")
    print(f"  X: {df['x_mm'].min():.1f} to {df['x_mm'].max():.1f} mm (span: {df['x_mm'].max() - df['x_mm'].min():.1f} mm)")
    print(f"  Y: {df['y_mm'].min():.1f} to {df['y_mm'].max():.1f} mm (span: {df['y_mm'].max() - df['y_mm'].min():.1f} mm)")
    print(f"  Z: {df['z_mm'].min():.1f} to {df['z_mm'].max():.1f} mm (height: {df['z_mm'].max() - df['z_mm'].min():.1f} mm)")
    print(f"\nObservation Statistics:")
    print(f"  Mean observations:  {df['inliers'].mean():.1f} angles per LED")
    
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
