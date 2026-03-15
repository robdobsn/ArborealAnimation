"""
API routes for the LED control server.
All routes are collected into a single router for simplicity.
"""

from __future__ import annotations

from pydantic import BaseModel, Field
from fastapi import APIRouter

from ..state import state, state_changed, Mode, Pattern, FindSettings

router = APIRouter(prefix="/api")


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


class StatusResponse(BaseModel):
    teensy_ip: str
    active_strip: int
    mode: Mode
    sending: bool
    find: FindSettings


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
    )


@router.put("/config")
async def put_config(body: ConfigRequest) -> dict:
    state.teensy_ip = body.teensy_ip
    state_changed.set()
    return {"ok": True}


@router.put("/strip")
async def put_strip(body: StripRequest) -> dict:
    state.active_strip = body.strip
    state_changed.set()
    return {"ok": True}


@router.put("/mode")
async def put_mode(body: ModeRequest) -> dict:
    state.mode = body.mode
    state_changed.set()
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
    state_changed.set()
    return {"ok": True}


@router.put("/stop")
async def put_stop() -> dict:
    state.sending = False
    state_changed.set()
    return {"ok": True}


@router.put("/start")
async def put_start() -> dict:
    state.sending = True
    state_changed.set()
    return {"ok": True}
