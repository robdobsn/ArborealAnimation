"""
Shared application state for the LED control server.
"""

from __future__ import annotations

import asyncio
import json
from enum import Enum
from pathlib import Path
from pydantic import BaseModel, Field

from . import project
DEFAULT_STRIP_LED_COUNTS = [100, 100, 100, 100]
DEFAULT_SYNC_INTENSITY = 38   # ~15% of 255
DEFAULT_LED_INTENSITY = 255    # 100%
DEFAULT_FIND_INTENSITY = 255   # 100%


def load_strip_led_counts() -> list[int]:
    """Load saved per-strip LED counts from disk, or return defaults."""
    try:
        data = json.loads(project.strip_led_counts_path().read_text())
        if isinstance(data, list) and len(data) == 4 and all(isinstance(c, int) for c in data):
            return data
    except (FileNotFoundError, json.JSONDecodeError, ValueError):
        pass
    return list(DEFAULT_STRIP_LED_COUNTS)


def save_strip_led_counts(counts: list[int]) -> None:
    """Persist per-strip LED counts to disk."""
    path = project.strip_led_counts_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(counts))


def load_locate_intensities() -> tuple[int, int, int]:
    """Load saved intensity values from disk, or return defaults."""
    try:
        data = json.loads(project.locate_intensities_path().read_text())
        if isinstance(data, dict):
            sync = data.get("sync_intensity", DEFAULT_SYNC_INTENSITY)
            led = data.get("led_intensity", DEFAULT_LED_INTENSITY)
            find = data.get("find_intensity", DEFAULT_FIND_INTENSITY)
            if isinstance(sync, int) and isinstance(led, int) and isinstance(find, int):
                return (
                    max(0, min(255, sync)),
                    max(0, min(255, led)),
                    max(0, min(255, find)),
                )
    except (FileNotFoundError, json.JSONDecodeError, ValueError):
        pass
    return (DEFAULT_SYNC_INTENSITY, DEFAULT_LED_INTENSITY, DEFAULT_FIND_INTENSITY)


def save_locate_intensities(sync_intensity: int, led_intensity: int, find_intensity: int) -> None:
    """Persist intensity values to disk."""
    path = project.locate_intensities_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "sync_intensity": sync_intensity,
        "led_intensity": led_intensity,
        "find_intensity": find_intensity,
    }))


class Mode(str, Enum):
    FIND = "find"
    TEST = "test"
    LOCATE = "locate"
    SIMPLE_LOCATE = "simple_locate"
    SEQUENTIAL_LOCATE = "sequential_locate"
    PARALLEL_LOCATE = "parallel_locate"
    PATTERN = "pattern"
    CLEAR = "clear"
    ANIMATE = "animate"


class Pattern(str, Enum):
    SOLID = "solid"
    STROBE = "strobe"


class FindSettings(BaseModel):
    led_count: int = Field(default=100, ge=0, le=1000)
    pattern: Pattern = Pattern.SOLID
    intensity: int = Field(default=255, ge=0, le=255)
    color: tuple[int, int, int] = (255, 0, 0)


class SimpleLocateSettings(BaseModel):
    """Settings for the simple (sequential) locate LED flashing sequence."""
    strip_led_counts: list[int] = Field(default_factory=lambda: list(DEFAULT_STRIP_LED_COUNTS))
    period_ms: int = Field(default=150, ge=50, le=1000)
    sync_intensity: int = Field(default=DEFAULT_SYNC_INTENSITY, ge=0, le=255)
    led_intensity: int = Field(default=DEFAULT_LED_INTENSITY, ge=0, le=255)


class ParallelLocateSettings(BaseModel):
    """Settings for the parallel (binary-coded) locate sequence."""
    strip_led_counts: list[int] = Field(default_factory=lambda: list(DEFAULT_STRIP_LED_COUNTS))
    hold_time_ms: int = Field(default=150, ge=50, le=1000)
    intensity: int = Field(default=25, ge=0, le=255)  # ~10% default
    color: tuple[int, int, int] = (255, 255, 255)  # ON colour (default white)


# Default LED positions CSV: loaded from the active project's output folder.
_DEFAULT_LED_POSITIONS_PATH = str(project.led_positions_path())


class AnimateSettings(BaseModel):
    """Settings for the animation mode (drives TreeLightScan simulation animations)."""

    animation_name: str = "twinkle"
    # 4-element list: number of LEDs on each Art-Net strip.
    # Defaults to saved_strip_led_counts at startup; can be overridden via the API.
    strip_counts: list[int] = Field(default_factory=lambda: list(DEFAULT_STRIP_LED_COUNTS))
    # Absolute path to a led_positions.csv file (x_mm, y_mm, z_mm columns).
    led_positions_path: str = _DEFAULT_LED_POSITIONS_PATH
    # Time-scale factor: 1.0 = normal speed, 2.0 = double speed, 0.5 = half speed.
    speed_factor: float = Field(default=1.0, ge=0.1, le=10.0)
    # Global intensity cap applied after the animation generates its frame.
    max_intensity: float = Field(default=1.0, ge=0.0, le=1.0)
    # Per-animation parameter overrides: {animation_name: {param: value, ...}}
    animation_params: dict[str, dict[str, object]] = Field(default_factory=dict)
    # Playlist: when enabled, animate mode plays the listed animations in turn
    # (each with its own saved parameters) instead of ``animation_name``.
    playlist_enabled: bool = False
    # Animations in the playlist, in order.  Empty = every animation except the utility ones.
    playlist: list[str] = Field(default_factory=list)
    playlist_seconds: float = Field(default=60.0, ge=5.0, le=3600.0)
    playlist_shuffle: bool = False
    # Bumped to skip to the next animation in the playlist.
    playlist_skip: int = 0
    # The animation actually being played (set by animate mode; read-only for clients).
    now_playing: str = ""


# The animate settings that are remembered between runs of the server.
_SAVED_ANIMATE_FIELDS = ("animation_name", "speed_factor", "max_intensity", "animation_params",
                         "playlist_enabled", "playlist", "playlist_seconds", "playlist_shuffle")


def load_animate_settings() -> dict:
    """Saved animate settings from disk; empty if there are none or they cannot be read."""
    try:
        data = json.loads(project.animate_settings_path().read_text())
    except (FileNotFoundError, json.JSONDecodeError, ValueError, OSError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: data[k] for k in _SAVED_ANIMATE_FIELDS if k in data}


def save_animate_settings(settings: AnimateSettings) -> None:
    """Persist the animation choice, per-animation parameters and playlist to disk."""
    path = project.animate_settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings.model_dump(include=set(_SAVED_ANIMATE_FIELDS)), indent=1))


def _initial_animate_settings(strip_counts: list[int]) -> AnimateSettings:
    try:
        return AnimateSettings(strip_counts=list(strip_counts), **load_animate_settings())
    except ValueError:       # a saved value no longer valid
        return AnimateSettings(strip_counts=list(strip_counts))


class AppState(BaseModel):
    """Complete application state. Mutated in-place by API routes, read by the sender loop."""

    teensy_ip: str = ""
    # MAC of the controller at teensy_ip, learnt from its ArtPollReply, so it
    # can be found again if DHCP gives it a different address.
    teensy_mac: str = ""
    active_strip: int = Field(default=0, ge=0, le=3)
    mode: Mode = Mode.FIND
    sending: bool = False
    find: FindSettings = Field(default_factory=FindSettings)
    simple_locate: SimpleLocateSettings = Field(default_factory=SimpleLocateSettings)
    parallel_locate: ParallelLocateSettings = Field(default_factory=ParallelLocateSettings)
    animate: AnimateSettings = Field(default_factory=AnimateSettings)
    # Persisted per-strip LED counts (shared between find & locate modes)
    saved_strip_led_counts: list[int] = Field(default_factory=lambda: list(DEFAULT_STRIP_LED_COUNTS))


def load_run_state() -> dict:
    """What the server was doing when it last ran: controller address and MAC, mode and whether it was sending.

    Only a running animation is resumed.  A find or locate sequence left running
    is not something to start again unattended, so those come back stopped.
    """
    try:
        data = json.loads(project.run_state_path().read_text())
    except (FileNotFoundError, json.JSONDecodeError, ValueError, OSError):
        return {}
    if not isinstance(data, dict):
        return {}
    restored: dict = {}
    if isinstance(data.get("teensy_ip"), str):
        restored["teensy_ip"] = data["teensy_ip"]
    if isinstance(data.get("teensy_mac"), str) and data["teensy_mac"]:
        restored["teensy_mac"] = data["teensy_mac"]
    if data.get("mode") == Mode.ANIMATE.value and data.get("sending") is True:
        restored["mode"] = Mode.ANIMATE
        restored["sending"] = True
    return restored


_last_saved_run_state: dict | None = None


def save_run_state(st: AppState) -> None:
    """Persist the controller address and MAC, mode and sending flag, if they have changed."""
    global _last_saved_run_state
    current = {"teensy_ip": st.teensy_ip, "teensy_mac": st.teensy_mac, "mode": st.mode.value, "sending": st.sending}
    if current == _last_saved_run_state:
        return
    path = project.run_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(current, indent=1))
    _last_saved_run_state = current


# Singleton state — load persisted values at startup
_saved = load_strip_led_counts()
_sync_int, _led_int, _find_int = load_locate_intensities()
state = AppState(
    saved_strip_led_counts=_saved,
    find=FindSettings(intensity=_find_int),
    simple_locate=SimpleLocateSettings(
        strip_led_counts=list(_saved),
        sync_intensity=_sync_int,
        led_intensity=_led_int,
    ),
    parallel_locate=ParallelLocateSettings(strip_led_counts=list(_saved)),
    animate=_initial_animate_settings(_saved),
    **load_run_state(),
)

# Event signalled whenever state changes, so the sender loop wakes immediately
state_changed: asyncio.Event = asyncio.Event()
