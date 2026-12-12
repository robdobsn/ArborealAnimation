import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd

from common.config_loader import load_config, add_common_arguments

TIME_PATTERN = re.compile(r"^\d{1,2}:\d{2}$")
TIME_FIELDS = ["start_time", "end_time", "mask_time"]
NUMERIC_FIELDS = [
    "camera_height_mm",
    "camera_distance_mm",
    "camera_angle_deg",
    "frame_rate",
]
# Read from the video when not given
OPTIONAL_NUMERIC_FIELDS = {"frame_rate"}


def parse_args() -> argparse.Namespace:
    config = load_config()
    parser = argparse.ArgumentParser(
        description="Validate and display a project's config.json."
    )
    add_common_arguments(parser, config, include_video=False)
    return parser.parse_args()


def is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate_time(label: str, value, errors: list[str]) -> None:
    if value is None:
        return
    if not isinstance(value, str) or not TIME_PATTERN.match(value.strip()):
        errors.append(f"{label} must be MM:SS (got {value!r})")


def validate_polygon(raw_polygon, errors: list[str]) -> None:
    if not isinstance(raw_polygon, list):
        errors.append("mask_polygon must be a list of [x, y] pairs")
        return
    if len(raw_polygon) < 3:
        errors.append("mask_polygon must contain at least three points")
        return
    for point in raw_polygon:
        if not (
            isinstance(point, list)
            and len(point) == 2
            and all(isinstance(coord, (int, float)) for coord in point)
        ):
            errors.append("mask_polygon points must be [x, y] numeric pairs")
            break


def validate_entry(entry, index: int, project_dir: Path) -> tuple[dict, list[str]]:
    errors: list[str] = []

    if not isinstance(entry, dict):
        errors.append("Entry must be an object with named fields")
        return {}, errors

    row: dict = {
        "video": index,
        "filename": entry.get("filename"),
        "video_exists": False,
        "height_mm": entry.get("camera_height_mm"),
        "distance_mm": entry.get("camera_distance_mm"),
        "angle_deg": entry.get("camera_angle_deg"),
        "frame_rate": entry.get("frame_rate"),
        "start_time": entry.get("start_time"),
        "end_time": entry.get("end_time"),
        "mask_time": entry.get("mask_time"),
        "mask_defined": False,
        "mask_points": None,
    }

    filename = entry.get("filename")
    if isinstance(filename, str) and filename:
        video_path = project_dir / filename
        row["video_exists"] = video_path.exists()
    else:
        errors.append("filename must be a non-empty string")

    for numeric_field in NUMERIC_FIELDS:
        value = entry.get(numeric_field)
        if numeric_field in OPTIONAL_NUMERIC_FIELDS and value is None:
            continue
        if not is_number(value):
            errors.append(f"{numeric_field} must be numeric")

    for time_field in TIME_FIELDS:
        validate_time(time_field, entry.get(time_field), errors)

    mask_polygon = entry.get("mask_polygon")
    if mask_polygon is not None:
        validate_polygon(mask_polygon, errors)
        row["mask_defined"] = True
        row["mask_points"] = len(mask_polygon)

    return row, errors


def load_session_config(path: Path):
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        sys.exit(f"Config file not found: {path}")
    except json.JSONDecodeError as exc:
        sys.exit(f"Invalid JSON: {exc}")


def main() -> int:
    args = parse_args()
    project_dir = args.projects_root / args.project
    config_path = project_dir / "config.json"
    config_data = load_session_config(config_path)

    # Current configs are {"project": ..., "videos": [...]}; old ones were a bare list
    if isinstance(config_data, dict):
        config_data = config_data.get("videos")
    if not isinstance(config_data, list):
        sys.exit('config.json must have a "videos" list')

    rows: list[dict] = []
    issues: list[str] = []

    for idx, entry in enumerate(config_data, start=1):
        row, entry_errors = validate_entry(entry, idx, project_dir)
        if row:
            rows.append(row)
        for err in entry_errors:
            issues.append(f"Entry {idx}: {err}")

    if rows:
        df = pd.DataFrame(rows)
        # Ensure stable column order for readability
        df = df[
            [
                "video",
                "filename",
                "video_exists",
                "height_mm",
                "distance_mm",
                "angle_deg",
                "frame_rate",
                "start_time",
                "end_time",
                "mask_time",
                "mask_defined",
                "mask_points",
            ]
        ]
        pd.set_option("display.max_columns", None)
        pd.set_option("display.width", 0)
        print(df.to_string(index=False))
    else:
        print("No valid videos found.")

    if issues:
        print("\nValidation issues:", file=sys.stderr)
        for issue in issues:
            print(f" - {issue}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
