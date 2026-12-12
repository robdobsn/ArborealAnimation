"""Configuration loader for TreeLightScan project.

This module provides centralized configuration management, loading defaults from
config.yaml and allowing overrides via command-line arguments.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import yaml


class Config:
    """Configuration container for TreeLightScan scripts."""

    def __init__(self, config_dict: dict[str, Any], config_file_dir: Path) -> None:
        self._data = config_dict
        self._config_dir = config_file_dir

    def _resolve_path(self, path_value: str | Path) -> Path:
        """Resolve a path relative to the config file directory if not absolute."""
        path = Path(path_value)
        if path.is_absolute():
            return path
        return (self._config_dir / path).resolve()

    def get(self, key_path: str, default: Any = None) -> Any:
        """Get a configuration value using dot notation (e.g., 'project.default_name')."""
        keys = key_path.split(".")
        value = self._data
        for key in keys:
            if isinstance(value, dict):
                value = value.get(key)
            else:
                return default
            if value is None:
                return default
        return value

    @property
    def default_project_name(self) -> str:
        return self.get("project.default_name", "example")

    @property
    def projects_root(self) -> Path:
        return self._resolve_path(self.get("project.projects_root", "projects"))

    @property
    def intermediate_subdir(self) -> str:
        return self.get("post_processing.intermediate_subdir", "intermediate")

    @property
    def output_subdir(self) -> str:
        return self.get("post_processing.output_subdir", "output")

    @property
    def output_filename(self) -> str:
        return self.get("post_processing.output_filename", "led_positions.csv")

    @property
    def default_intensity(self) -> str:
        return str(self.get("project.default_intensity", "all"))


def load_config(config_path: Path | None = None) -> Config:
    """Load configuration from YAML file.

    Args:
        config_path: Path to config.yaml. If None, searches for config.yaml
                    in the script's directory and parent directories.

    Returns:
        Config object with loaded settings.
    """
    if config_path is None:
        # Search for config.yaml starting from current directory
        search_dir = Path.cwd()
        for _ in range(5):  # Search up to 5 levels
            candidate = search_dir / "config.yaml"
            if candidate.exists():
                config_path = candidate
                break
            parent = search_dir.parent
            if parent == search_dir:  # Reached root
                break
            search_dir = parent

    if config_path is None or not config_path.exists():
        # Return default configuration
        config_path = Path.cwd() / "config.yaml"
        config_dict = {}
    else:
        with config_path.open("r", encoding="utf-8") as f:
            config_dict = yaml.safe_load(f) or {}

    return Config(config_dict, config_path.parent)


def add_common_arguments(
    parser: argparse.ArgumentParser,
    config: Config,
    *,
    include_project: bool = True,
    include_video: bool = True,
    include_projects_root: bool = True,
) -> None:
    """Add common command-line arguments to an ArgumentParser.

    Args:
        parser: The ArgumentParser to add arguments to.
        config: Configuration object with default values.
        include_project: Whether to include the project positional argument.
        include_video: Whether to include the --video argument.
        include_projects_root: Whether to include the --projects-root argument.
    """
    if include_project:
        parser.add_argument(
            "project",
            nargs="?",
            default=config.default_project_name,
            help=f"Project name located under {config.projects_root} (default: {config.default_project_name})",
        )

    if include_projects_root:
        parser.add_argument(
            "--projects-root",
            type=Path,
            default=config.projects_root,
            help=f"Root directory containing project folders (default: {config.projects_root})",
        )

    if include_video:
        parser.add_argument(
            "--video",
            action="append",
            type=int,
            help="1-based video index to process (can be supplied multiple times)",
        )
        parser.add_argument(
            "--intensity",
            type=str,
            default=config.default_intensity,
            help=f"Filter videos by intensity: 'all', '100', '50' (default: {config.default_intensity})",
        )


def parse_time_to_seconds(time_str: str) -> float:
    """Parse a time string like '6:30' or '1:12:00' to seconds."""
    parts = str(time_str).strip().split(":")
    if len(parts) == 2:
        return float(parts[0]) * 60 + float(parts[1])
    elif len(parts) == 3:
        return float(parts[0]) * 3600 + float(parts[1]) * 60 + float(parts[2])
    return float(time_str)


def get_video_frame_range(
    video_cfg: dict, fps: float,
) -> tuple[int, int | None]:
    """Compute start/end frame numbers from optional start_time/end_time fields.

    Returns (start_frame, end_frame) where end_frame is None if not specified.
    """
    start_frame = 0
    end_frame = None
    start_time = video_cfg.get("start_time")
    if start_time is not None:
        start_frame = int(parse_time_to_seconds(start_time) * fps)
    end_time = video_cfg.get("end_time")
    if end_time is not None:
        end_frame = int(parse_time_to_seconds(end_time) * fps)
    return start_frame, end_frame


def filter_selected_by_intensity(
    videos: list[dict],
    selected: list[int],
    intensity: str | None,
) -> list[int]:
    """Filter selected video indices by intensity_percent.

    Args:
        videos: Full video list from config.
        selected: 0-based indices to consider.
        intensity: "all" (no filter), or a numeric string like "100" or "50".

    Returns:
        Filtered list of 0-based indices.
    """
    if intensity is None or str(intensity).lower() == "all":
        return selected
    try:
        target = int(intensity)
    except (ValueError, TypeError):
        return selected
    filtered = []
    for vidx in selected:
        vid_intensity = videos[vidx].get("intensity_percent")
        if vid_intensity is None or vid_intensity == target:
            filtered.append(vidx)
        else:
            print(f"  Skipping video {vidx + 1} ({videos[vidx].get('filename', '?')}): "
                  f"intensity {vid_intensity}% != {target}%")
    return filtered


def get_csv_stem(videos: list[dict], vidx: int) -> str:
    """Generate a unique CSV stem for the video config entry at index vidx.

    If the video filename is unique in the config, returns just the filename stem.
    If duplicated, appends _v{N:02d} where N is the 1-based config index.
    """
    filename = videos[vidx].get("filename", "unknown")
    stem = Path(filename).stem
    count = sum(1 for v in videos if v.get("filename") == filename)
    if count > 1:
        return f"{stem}_v{vidx + 1:02d}"
    return stem
