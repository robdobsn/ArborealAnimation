"""
Project folder resolution for the LED control server.

Resolves the active project directory from (in priority order):
1. ``ARBOREALANIMATION_PROJECT`` environment variable (set by CLI ``--project``)
2. ``default_name`` in the root ``config.yaml``
3. Hardcoded fallback ``"parallelTree"``

All per-project data files (strip counts, locate intensities, LED positions)
are read/written relative to the resolved project directory under
``<projects root>/<project-name>/``.  The projects root is
``ARBOREALANIMATION_PROJECTS_ROOT`` (set by CLI ``--projects-root``), else
``projects_root`` in ``config.yaml``, else ``projects``; a relative path is
taken from the repository root.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)

# server/ is 3 levels up from this file (ledcontrolserver/ -> src/ -> server/)
_SERVER_DIR = Path(__file__).resolve().parent.parent.parent
_ROOT_DIR = _SERVER_DIR.parent  # ArborealAnimation root


def _read_config_yaml() -> dict:
    """Read the root config.yaml, returning an empty dict on failure."""
    config_path = _ROOT_DIR / "config.yaml"
    if not config_path.is_file():
        return {}
    try:
        import yaml  # noqa: PLC0415

        with open(config_path) as f:
            return yaml.safe_load(f) or {}
    except Exception:
        return {}


def _resolve() -> tuple[str, Path]:
    """Return ``(project_name, project_dir)`` for the active project."""
    cfg = _read_config_yaml()
    project_cfg = cfg.get("project", {})

    name = os.environ.get("ARBOREALANIMATION_PROJECT") or project_cfg.get(
        "default_name", "parallelTree"
    )
    projects_root = os.environ.get("ARBOREALANIMATION_PROJECTS_ROOT") or project_cfg.get(
        "projects_root", "projects"
    )
    project_dir = _ROOT_DIR / projects_root / name
    return name, project_dir


# Resolve once at module-load time.
_project_name, _project_dir = _resolve()

log.info(
    "Active project: %s  (%s)", _project_name, _project_dir,
)


# ---------------------------------------------------------------------------
# Public accessors
# ---------------------------------------------------------------------------

def get_project_name() -> str:
    return _project_name


def get_project_dir() -> Path:
    return _project_dir


def get_root_dir() -> Path:
    return _ROOT_DIR


def animate_settings_path() -> Path:
    return _project_dir / "animate_settings.json"


def run_state_path() -> Path:
    return _project_dir / "run_state.json"


def schedule_path() -> Path:
    return _project_dir / "schedule.json"


def strip_led_counts_path() -> Path:
    return _project_dir / "strip_led_counts.json"


def locate_intensities_path() -> Path:
    return _project_dir / "locate_intensities.json"


def led_positions_path() -> Path:
    return _project_dir / "output" / "led_positions.csv"
