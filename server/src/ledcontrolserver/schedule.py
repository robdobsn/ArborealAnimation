"""
On and off times for the tree, and its mains power.

The schedule is a list of periods during which the tree should be on.  Each
end of a period is either a clock time or a sun event (dawn, sunrise, sunset,
dusk) with an offset in minutes.  Turning the tree on switches its power on
and starts the animation; turning it off blanks the LEDs, stops sending and
switches the power off, so the strings draw nothing overnight.

Power is switched by fetching a URL (for example a circuit on the home
server).  The URLs are read from the project's ``schedule.json`` and cannot
be changed through the API.

The schedule acts only when what it wants differs from what it last did, so
turning the tree on or off by hand lasts until the schedule's next change.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import urllib.request
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

from . import project
from .state import AppState, Mode, save_run_state, state_changed

if TYPE_CHECKING:
    from .sender import ArtNetSenderLoop

log = logging.getLogger(__name__)

CHECK_INTERVAL_S = 20.0
POWER_TIMEOUT_S = 5.0

# Altitude of the sun's centre at each event, degrees.
_SUN_ALTITUDE = {"dawn": -6.0, "sunrise": -0.833, "sunset": -0.833, "dusk": -6.0}
_RISING = ("dawn", "sunrise")
SUN_EVENTS = ("dawn", "sunrise", "sunset", "dusk")


# ---------------------------------------------------------------------------
# Sun times
# ---------------------------------------------------------------------------

def sun_time(day: date, event: str, latitude: float, longitude: float) -> datetime | None:
    """When a sun event happens on ``day`` (UTC), or None if it does not happen there that day.

    ``longitude`` is degrees east.  Uses the standard sunrise equation, good to
    a minute or two, which is plenty for switching lights.
    """
    n = day.toordinal() - date(2000, 1, 1).toordinal()          # days since 1 Jan 2000, noon to noon
    mean_noon = n - longitude / 360.0
    anomaly = math.radians((357.5291 + 0.98560028 * mean_noon) % 360.0)
    centre = 1.9148 * math.sin(anomaly) + 0.02 * math.sin(2 * anomaly) + 0.0003 * math.sin(3 * anomaly)
    ecliptic = math.radians((math.degrees(anomaly) + centre + 180.0 + 102.9372) % 360.0)
    transit = mean_noon + 0.0053 * math.sin(anomaly) - 0.0069 * math.sin(2 * ecliptic)
    sin_decl = math.sin(ecliptic) * math.sin(math.radians(23.4397))
    cos_decl = math.cos(math.asin(sin_decl))
    lat = math.radians(latitude)
    cos_hour = (math.sin(math.radians(_SUN_ALTITUDE[event])) - math.sin(lat) * sin_decl) / (math.cos(lat) * cos_decl)
    if not -1.0 <= cos_hour <= 1.0:
        return None                                              # the sun stays above or below this altitude all day
    hour_angle = math.degrees(math.acos(cos_hour)) / 360.0
    days = transit - hour_angle if event in _RISING else transit + hour_angle
    return datetime(2000, 1, 1, 12, tzinfo=timezone.utc) + timedelta(days=days)


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

class ScheduleTime(BaseModel):
    """One end of a period: a clock time, or a sun event with an offset."""

    kind: Literal["clock", "dawn", "sunrise", "sunset", "dusk"] = "clock"
    clock: str = Field(default="16:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")   # local time, for kind "clock"
    offset_min: int = Field(default=0, ge=-720, le=720)                          # for sun events; negative = before


class SchedulePeriod(BaseModel):
    on: ScheduleTime
    off: ScheduleTime
    enabled: bool = True


def _default_periods() -> list[SchedulePeriod]:
    return [SchedulePeriod(on=ScheduleTime(kind="sunset", offset_min=-30), off=ScheduleTime(kind="clock", clock="23:00"))]


class ScheduleSettings(BaseModel):
    enabled: bool = False
    periods: list[SchedulePeriod] = Field(default_factory=_default_periods, max_length=10)
    latitude: float = Field(default=51.5, ge=-90.0, le=90.0)
    longitude: float = Field(default=-0.13, ge=-180.0, le=180.0)     # degrees east
    # Fetched to switch the tree's power.  Empty = the power is not controlled.
    power_on_url: str = ""
    power_off_url: str = ""
    # What the schedule last did (True on, False off, None nothing yet), and
    # whether the tree was last turned on or off by anyone.  Set by the server.
    applied: bool | None = None
    tree_on: bool | None = None


def load_schedule_settings() -> ScheduleSettings:
    try:
        return ScheduleSettings(**json.loads(project.schedule_path().read_text()))
    except (FileNotFoundError, json.JSONDecodeError, ValueError, TypeError, OSError):
        return ScheduleSettings()


def save_schedule_settings(settings: ScheduleSettings) -> None:
    path = project.schedule_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings.model_dump(), indent=1))


# ---------------------------------------------------------------------------
# Working out the schedule
# ---------------------------------------------------------------------------

def _local(moment: datetime) -> datetime:
    return moment.astimezone()


def resolve(when: ScheduleTime, day: date, latitude: float, longitude: float) -> datetime | None:
    """The moment ``when`` falls on ``day``, in local time; None for a sun event that does not happen."""
    if when.kind == "clock":
        hours, minutes = when.clock.split(":")
        return datetime.combine(day, dtime(int(hours), int(minutes))).astimezone()
    event = sun_time(day, when.kind, latitude, longitude)
    if event is None:
        return None
    return _local(event + timedelta(minutes=when.offset_min))


def period_bounds(period: SchedulePeriod, day: date, latitude: float, longitude: float) -> tuple[datetime, datetime] | None:
    """Start and end of the period that starts on ``day``.  An end at or before the start is the next day's."""
    start = resolve(period.on, day, latitude, longitude)
    end = resolve(period.off, day, latitude, longitude)
    if start is None or end is None:
        return None
    if end <= start:
        end = resolve(period.off, day + timedelta(days=1), latitude, longitude)
        if end is None or end <= start:
            return None
    return start, end


def _bounds_around(settings: ScheduleSettings, now: datetime, days_ahead: int) -> list[tuple[datetime, datetime]]:
    today = _local(now).date()
    found = []
    for offset in range(-1, days_ahead + 1):
        for period in settings.periods:
            if period.enabled:
                bounds = period_bounds(period, today + timedelta(days=offset), settings.latitude, settings.longitude)
                if bounds is not None:
                    found.append(bounds)
    return found


def wanted_on(settings: ScheduleSettings, now: datetime) -> bool:
    """Whether the schedule wants the tree on at ``now``."""
    return any(start <= now < end for start, end in _bounds_around(settings, now, 0))


def next_change(settings: ScheduleSettings, now: datetime) -> tuple[datetime, bool] | None:
    """The next moment the schedule changes its mind, and what it then wants; None if it never does."""
    bounds = _bounds_around(settings, now, 2)
    current = any(start <= now < end for start, end in bounds)
    for moment in sorted({edge for pair in bounds for edge in pair if edge > now}):
        after = any(start <= moment < end for start, end in bounds)
        if after != current:
            return moment, after
    return None


# ---------------------------------------------------------------------------
# The scheduler
# ---------------------------------------------------------------------------

def _fetch(url: str) -> None:
    with urllib.request.urlopen(url, timeout=POWER_TIMEOUT_S) as response:   # noqa: S310
        response.read()


class TreeScheduler:
    """Turns the tree on and off, by the schedule or by hand."""

    def __init__(self, state: AppState, sender: ArtNetSenderLoop | None) -> None:
        self.state = state
        self.sender = sender
        self.settings = load_schedule_settings()
        self.power_error = ""
        self._task: asyncio.Task | None = None  # type: ignore[type-arg]
        self._wake = asyncio.Event()

    async def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    def settings_changed(self) -> None:
        """Save the settings and have the schedule looked at again straight away."""
        save_schedule_settings(self.settings)
        self._wake.set()

    @property
    def power_controlled(self) -> bool:
        return bool(self.settings.power_on_url and self.settings.power_off_url)

    async def _power(self, on: bool) -> bool:
        """Switch the tree's power.  True if it worked, or if the power is not controlled."""
        url = self.settings.power_on_url if on else self.settings.power_off_url
        if not url:
            return True
        try:
            await asyncio.to_thread(_fetch, url)
        except Exception as exc:   # noqa: BLE001 - any failure is reported, not raised
            self.power_error = f"Power {'on' if on else 'off'} failed: {exc}"
            log.warning("%s", self.power_error)
            return False
        self.power_error = ""
        return True

    async def set_tree(self, on: bool) -> bool:
        """Turn the tree on (power, then animation) or off (blank, stop, then power).  True if the power switched."""
        if on:
            ok = await self._power(True)
            self.state.mode = Mode.ANIMATE
            self.state.sending = True
        else:
            self.state.sending = False
            if self.sender is not None:
                try:
                    self.sender.artnet.send_all_black()
                except Exception:   # noqa: BLE001
                    pass
            await asyncio.sleep(0.2)   # let the blank frame out before the power goes
            ok = await self._power(False)
        save_run_state(self.state)
        state_changed.set()
        self.settings.tree_on = on
        save_schedule_settings(self.settings)
        log.info("Tree turned %s", "on" if on else "off")
        return ok

    async def check(self, now: datetime | None = None) -> None:
        """Do what the schedule wants, if that differs from what it last did."""
        if not self.settings.enabled:
            return
        wanted = wanted_on(self.settings, now or datetime.now().astimezone())
        if wanted == self.settings.applied:
            return
        # A failed power switch is tried again at the next check.
        if await self.set_tree(wanted):
            self.settings.applied = wanted
            save_schedule_settings(self.settings)

    async def _loop(self) -> None:
        while True:
            try:
                await self.check()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Schedule check failed")
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=CHECK_INTERVAL_S)
            except asyncio.TimeoutError:
                pass

    def status(self) -> dict:
        """The schedule as it stands now, for the UI."""
        now = datetime.now().astimezone()
        s = self.settings
        change = next_change(s, now)
        sun = {}
        for event in SUN_EVENTS:
            moment = sun_time(now.date(), event, s.latitude, s.longitude)
            sun[event] = _local(moment).strftime("%H:%M") if moment else ""
        return {
            "now": now.strftime("%H:%M"),
            "wanted_on": wanted_on(s, now),
            "next_change": change[0].strftime("%a %H:%M") if change else "",
            "next_change_on": change[1] if change else None,
            "sun": sun,
            "power_controlled": self.power_controlled,
            "power_error": self.power_error,
        }


# The running scheduler, set when the application starts.
scheduler: TreeScheduler | None = None
