"""
API routes for the LED control server.
All routes are collected into a single router for simplicity.
"""

from __future__ import annotations

from pydantic import BaseModel, Field
from fastapi import APIRouter

from ..state import state, state_changed, Mode, Pattern, FindSettings, SimpleLocateSettings, ParallelLocateSettings, AnimateSettings, save_strip_led_counts, save_locate_intensities, save_animate_settings, save_run_state
from ..artnet import discover_artnet_devices
from .. import project

router = APIRouter(prefix="/api")


def _state_changed() -> None:
    """Wake the sender loop and remember the controller address, mode and sending flag."""
    save_run_state(state)
    state_changed.set()


# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------

class ConfigRequest(BaseModel):
    teensy_ip: str


class StripRequest(BaseModel):
    strip: int = Field(ge=0, le=3)


class ModeRequest(BaseModel):
    mode: Mode


class FindRequest(BaseModel):
    led_count: int | None = Field(default=None, ge=0, le=1000)
    pattern: Pattern | None = None
    intensity: int | None = Field(default=None, ge=0, le=255)
    color: tuple[int, int, int] | None = None


class SimpleLocateRequest(BaseModel):
    strip_led_counts: list[int] | None = None
    period_ms: int | None = Field(default=None, ge=50, le=1000)
    sync_intensity: int | None = Field(default=None, ge=0, le=255)
    led_intensity: int | None = Field(default=None, ge=0, le=255)


class ParallelLocateRequest(BaseModel):
    strip_led_counts: list[int] | None = None
    hold_time_ms: int | None = Field(default=None, ge=50, le=1000)
    intensity: int | None = Field(default=None, ge=0, le=255)
    color: tuple[int, int, int] | None = None


class AnimateRequest(BaseModel):
    animation_name: str | None = None
    strip_counts: list[int] | None = None
    led_positions_path: str | None = None
    speed_factor: float | None = Field(default=None, ge=0.1, le=10.0)
    max_intensity: float | None = Field(default=None, ge=0.0, le=1.0)
    animation_params: dict[str, dict[str, object]] | None = None
    playlist_enabled: bool | None = None
    playlist: list[str] | None = None
    playlist_seconds: float | None = Field(default=None, ge=5.0, le=3600.0)
    playlist_shuffle: bool | None = None
    playlist_next: bool | None = None    # true: skip to the next animation in the playlist


class StripLedCountRequest(BaseModel):
    strip: int = Field(ge=0, le=3)
    led_count: int = Field(ge=0, le=1000)


class StatusResponse(BaseModel):
    teensy_ip: str
    active_strip: int
    mode: Mode
    sending: bool
    find: FindSettings
    simple_locate: SimpleLocateSettings
    parallel_locate: ParallelLocateSettings
    animate: AnimateSettings
    saved_strip_led_counts: list[int]


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/status", response_model=StatusResponse)
async def get_status() -> StatusResponse:
    return StatusResponse(
        teensy_ip=state.teensy_ip,
        active_strip=state.active_strip,
        mode=state.mode,
        sending=state.sending,
        find=state.find,
        simple_locate=state.simple_locate,
        parallel_locate=state.parallel_locate,
        animate=state.animate,
        saved_strip_led_counts=state.saved_strip_led_counts,
    )


@router.put("/config")
async def put_config(body: ConfigRequest) -> dict:
    if body.teensy_ip != state.teensy_ip:
        state.teensy_mac = ""   # a different controller; learnt again when it answers
    state.teensy_ip = body.teensy_ip
    _state_changed()
    return {"ok": True}


@router.put("/strip")
async def put_strip(body: StripRequest) -> dict:
    state.active_strip = body.strip
    _state_changed()
    return {"ok": True}


@router.put("/mode")
async def put_mode(body: ModeRequest) -> dict:
    state.mode = body.mode
    _state_changed()
    return {"ok": True}


@router.put("/find")
async def put_find(body: FindRequest) -> dict:
    if body.led_count is not None:
        state.find.led_count = body.led_count
    if body.pattern is not None:
        state.find.pattern = body.pattern
    if body.intensity is not None:
        state.find.intensity = body.intensity
    if body.color is not None:
        state.find.color = body.color
    # Auto-start sending when find settings are updated
    state.sending = True
    _state_changed()
    return {"ok": True}


@router.put("/simple-locate")
async def put_simple_locate(body: SimpleLocateRequest) -> dict:
    if body.strip_led_counts is not None:
        if len(body.strip_led_counts) != 4:
            return {"error": "Must provide exactly 4 strip LED counts"}
        for c in body.strip_led_counts:
            if not (0 <= c <= 1000):
                return {"error": "Each strip count must be 0-1000"}
        state.simple_locate.strip_led_counts = body.strip_led_counts
    if body.period_ms is not None:
        state.simple_locate.period_ms = body.period_ms
    if body.sync_intensity is not None:
        state.simple_locate.sync_intensity = body.sync_intensity
    if body.led_intensity is not None:
        state.simple_locate.led_intensity = body.led_intensity
    # Auto-start sending when settings are updated
    state.sending = True
    _state_changed()
    return {"ok": True}


@router.put("/parallel-locate")
async def put_parallel_locate(body: ParallelLocateRequest) -> dict:
    if body.strip_led_counts is not None:
        if len(body.strip_led_counts) != 4:
            return {"error": "Must provide exactly 4 strip LED counts"}
        for c in body.strip_led_counts:
            if not (0 <= c <= 1000):
                return {"error": "Each strip count must be 0-1000"}
        state.parallel_locate.strip_led_counts = body.strip_led_counts
    if body.hold_time_ms is not None:
        state.parallel_locate.hold_time_ms = body.hold_time_ms
    if body.intensity is not None:
        state.parallel_locate.intensity = body.intensity
    if body.color is not None:
        state.parallel_locate.color = body.color
    # Auto-start sending when settings are updated
    state.sending = True
    _state_changed()
    return {"ok": True}


@router.put("/stop")
async def put_stop() -> dict:
    state.sending = False
    _state_changed()
    return {"ok": True}


@router.put("/strip-led-count")
async def put_strip_led_count(body: StripLedCountRequest) -> dict:
    """Save the LED count for a specific strip (persisted to disk)."""
    state.saved_strip_led_counts[body.strip] = body.led_count
    # Also update the locate and animate settings so those modes pick up the new value
    state.simple_locate.strip_led_counts[body.strip] = body.led_count
    state.parallel_locate.strip_led_counts[body.strip] = body.led_count
    state.animate.strip_counts[body.strip] = body.led_count
    save_strip_led_counts(state.saved_strip_led_counts)
    return {"ok": True}


@router.put("/save-locate-intensities")
async def put_save_locate_intensities() -> dict:
    """Persist the current intensity values to disk."""
    save_locate_intensities(
        state.simple_locate.sync_intensity,
        state.simple_locate.led_intensity,
        state.find.intensity,
    )
    return {"ok": True}


@router.put("/start")
async def put_start() -> dict:
    state.sending = True
    _state_changed()
    return {"ok": True}


@router.get("/discover")
async def get_discover() -> list[dict]:
    """Broadcast ArtPoll and return discovered Art-Net devices."""
    devices = await discover_artnet_devices(timeout=2.0)
    return [
        {
            "ip": d.ip,
            "short_name": d.short_name,
            "long_name": d.long_name,
            "num_ports": d.num_ports,
            "mac": d.mac,
        }
        for d in devices
    ]


@router.get("/animations")
async def get_animations() -> list[str]:
    """Return the names of all registered animation plug-ins."""
    from ..animations import AnimationRegistry  # noqa: PLC0415
    return sorted(AnimationRegistry.names())


@router.get("/animation-param-defs/{name}")
async def get_animation_param_defs(name: str) -> list[dict]:
    """Return the parameter definitions for a given animation."""
    from ..animations import AnimationRegistry  # noqa: PLC0415
    defs = AnimationRegistry.get_param_defs(name)
    return [
        {
            "name": d.name,
            "label": d.label,
            "param_type": d.param_type,
            "default": d.default,
            "min_val": d.min_val,
            "max_val": d.max_val,
            "step": d.step,
            "description": d.description,
        }
        for d in defs
    ]


@router.put("/animate")
async def put_animate(body: AnimateRequest) -> dict:
    """Update animation settings.  Automatically switches to ANIMATE mode and starts sending."""
    if body.animation_name is not None:
        state.animate.animation_name = body.animation_name
    if body.strip_counts is not None:
        if len(body.strip_counts) != 4:
            return {"error": "strip_counts must have exactly 4 values"}
        state.animate.strip_counts = body.strip_counts
    if body.led_positions_path is not None:
        state.animate.led_positions_path = body.led_positions_path
    if body.speed_factor is not None:
        state.animate.speed_factor = body.speed_factor
    if body.max_intensity is not None:
        state.animate.max_intensity = body.max_intensity
    if body.animation_params is not None:
        # Merge per-animation param dicts (don't replace the whole map)
        for anim_name, params in body.animation_params.items():
            existing = state.animate.animation_params.get(anim_name, {})
            existing.update(params)
            state.animate.animation_params[anim_name] = existing
    if body.playlist_enabled is not None:
        state.animate.playlist_enabled = body.playlist_enabled
    if body.playlist is not None:
        state.animate.playlist = body.playlist
    if body.playlist_seconds is not None:
        state.animate.playlist_seconds = body.playlist_seconds
    if body.playlist_shuffle is not None:
        state.animate.playlist_shuffle = body.playlist_shuffle
    if body.playlist_next:
        state.animate.playlist_skip += 1
    save_animate_settings(state.animate)
    state.mode = Mode.ANIMATE
    state.sending = True
    _state_changed()
    return {"ok": True}


@router.get("/project")
async def get_project() -> dict:
    """Return the active project name and directory."""
    return {
        "name": project.get_project_name(),
        "dir": str(project.get_project_dir()),
    }
