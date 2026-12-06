"""
API routes for the tree's schedule and power.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import schedule as schedule_module
from ..schedule import SchedulePeriod, TreeScheduler

router = APIRouter(prefix="/api")


class ScheduleRequest(BaseModel):
    enabled: bool | None = None
    periods: list[SchedulePeriod] | None = Field(default=None, max_length=10)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)


class TreeRequest(BaseModel):
    on: bool


def _scheduler() -> TreeScheduler:
    if schedule_module.scheduler is None:
        raise HTTPException(status_code=503, detail="Scheduler not running")
    return schedule_module.scheduler


def _schedule_response(scheduler: TreeScheduler) -> dict:
    s = scheduler.settings
    return {
        "enabled": s.enabled,
        "periods": [p.model_dump() for p in s.periods],
        "latitude": s.latitude,
        "longitude": s.longitude,
        "tree_on": s.tree_on,
        "status": scheduler.status(),
    }


@router.get("/schedule")
async def get_schedule() -> dict:
    return _schedule_response(_scheduler())


@router.put("/schedule")
async def put_schedule(body: ScheduleRequest) -> dict:
    """Update the schedule.  The schedule is looked at again straight away."""
    scheduler = _scheduler()
    s = scheduler.settings
    if body.enabled is not None:
        if body.enabled and not s.enabled:
            s.applied = None       # a schedule just switched on takes charge straight away
        s.enabled = body.enabled
    if body.periods is not None:
        s.periods = body.periods
    if body.latitude is not None:
        s.latitude = body.latitude
    if body.longitude is not None:
        s.longitude = body.longitude
    scheduler.settings_changed()
    return _schedule_response(scheduler)


@router.put("/tree")
async def put_tree(body: TreeRequest) -> dict:
    """Turn the tree on (power and animation) or off (stop and power off) by hand."""
    scheduler = _scheduler()
    ok = await scheduler.set_tree(body.on)
    return {"ok": ok, "tree_on": scheduler.settings.tree_on, "power_error": scheduler.power_error}
