"""Tests for the tree's on and off schedule and its power switching."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from ledcontrolserver import project, schedule, state as state_module
from ledcontrolserver.schedule import (
    SchedulePeriod, ScheduleSettings, ScheduleTime, TreeScheduler, next_change, period_bounds, sun_time, wanted_on,
)
from ledcontrolserver.state import AppState, Mode

EDINBURGH = (55.95, -3.19)
UTC = timezone.utc


def _utc(y: int, mo: int, d: int, h: int, mi: int) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=UTC)


def _close(a: datetime | None, b: datetime, minutes: float = 4.0) -> bool:
    return a is not None and abs((a - b).total_seconds()) <= minutes * 60.0


def test_sun_times_match_the_almanac() -> None:
    # Edinburgh, from published tables (UTC).
    assert _close(sun_time(date(2026, 12, 21), "sunrise", *EDINBURGH), _utc(2026, 12, 21, 8, 42))
    assert _close(sun_time(date(2026, 12, 21), "sunset", *EDINBURGH), _utc(2026, 12, 21, 15, 40))
    assert _close(sun_time(date(2026, 6, 21), "sunrise", *EDINBURGH), _utc(2026, 6, 21, 3, 26))
    assert _close(sun_time(date(2026, 6, 21), "sunset", *EDINBURGH), _utc(2026, 6, 21, 21, 3))
    # Greenwich at the equinox: about twelve hours of day, centred near noon.
    rise, set_ = sun_time(date(2026, 3, 20), "sunrise", 51.48, 0.0), sun_time(date(2026, 3, 20), "sunset", 51.48, 0.0)
    assert _close(rise, _utc(2026, 3, 20, 6, 3)) and _close(set_, _utc(2026, 3, 20, 18, 13))
    # Dawn is before sunrise and dusk after sunset.
    day = date(2026, 12, 6)
    order = [sun_time(day, e, *EDINBURGH) for e in ("dawn", "sunrise", "sunset", "dusk")]
    assert order == sorted(order)                                                   # type: ignore[type-var]
    assert timedelta(minutes=30) < order[1] - order[0] < timedelta(minutes=60)      # type: ignore[operator]


def test_no_sunset_in_the_polar_summer() -> None:
    assert sun_time(date(2026, 6, 21), "sunset", 78.0, 15.0) is None
    period = SchedulePeriod(on=ScheduleTime(kind="sunset"), off=ScheduleTime(kind="clock", clock="23:00"))
    assert period_bounds(period, date(2026, 6, 21), 78.0, 15.0) is None


def _evening() -> ScheduleSettings:
    return ScheduleSettings(enabled=True, latitude=EDINBURGH[0], longitude=EDINBURGH[1], periods=[
        SchedulePeriod(on=ScheduleTime(kind="sunset", offset_min=-30), off=ScheduleTime(kind="clock", clock="23:00")),
    ])


def _local(y: int, mo: int, d: int, h: int, mi: int) -> datetime:
    return datetime(y, mo, d, h, mi).astimezone()


def test_on_from_before_sunset_until_the_clock_time() -> None:
    s = _evening()
    sunset = sun_time(date(2026, 12, 6), "sunset", *EDINBURGH)
    assert sunset is not None
    assert not wanted_on(s, sunset - timedelta(minutes=31))
    assert wanted_on(s, sunset - timedelta(minutes=29))
    assert wanted_on(s, _local(2026, 12, 6, 22, 59))
    assert not wanted_on(s, _local(2026, 12, 6, 23, 0))
    assert not wanted_on(s, _local(2026, 12, 7, 9, 0))


def test_a_period_can_run_past_midnight() -> None:
    s = ScheduleSettings(periods=[
        SchedulePeriod(on=ScheduleTime(kind="clock", clock="18:00"), off=ScheduleTime(kind="clock", clock="01:30")),
    ])
    assert wanted_on(s, _local(2026, 12, 6, 23, 30))
    assert wanted_on(s, _local(2026, 12, 7, 1, 0))
    assert not wanted_on(s, _local(2026, 12, 7, 1, 30))
    assert not wanted_on(s, _local(2026, 12, 7, 12, 0))


def test_next_change() -> None:
    s = _evening()
    change = next_change(s, _local(2026, 12, 6, 12, 0))
    sunset = sun_time(date(2026, 12, 6), "sunset", *EDINBURGH)
    assert change is not None and sunset is not None
    assert change[1] is True and _close(change[0], sunset - timedelta(minutes=30), 0.01)
    assert next_change(s, _local(2026, 12, 6, 20, 0)) == (_local(2026, 12, 6, 23, 0), False)
    # Two periods that overlap count as one stretch.
    s.periods.append(SchedulePeriod(on=ScheduleTime(kind="clock", clock="22:00"), off=ScheduleTime(kind="clock", clock="23:30")))
    assert next_change(s, _local(2026, 12, 6, 20, 0)) == (_local(2026, 12, 6, 23, 30), False)
    # A disabled period, or none at all, never changes.
    s.periods = [SchedulePeriod(on=ScheduleTime(), off=ScheduleTime(clock="17:00"), enabled=False)]
    assert next_change(s, _local(2026, 12, 6, 20, 0)) is None and not wanted_on(s, _local(2026, 12, 6, 16, 30))


@pytest.fixture
def project_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(project, "_project_dir", tmp_path)
    monkeypatch.setattr(state_module, "_last_saved_run_state", None)
    return tmp_path


def _scheduler(monkeypatch: pytest.MonkeyPatch, fetched: list[str], fail: bool = False) -> TreeScheduler:
    def fetch(url: str) -> None:
        fetched.append(url)
        if fail:
            raise OSError("no route")
    monkeypatch.setattr(schedule, "_fetch", fetch)
    sched = TreeScheduler(AppState(teensy_ip="127.0.0.1"), None)
    sched.settings = _evening()
    sched.settings.power_on_url, sched.settings.power_off_url = "http://power/on", "http://power/off"
    return sched


def test_the_schedule_switches_power_and_animation(project_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fetched: list[str] = []
    sched = _scheduler(monkeypatch, fetched)
    asyncio.run(sched.check(_local(2026, 12, 6, 18, 0)))
    assert fetched == ["http://power/on"]
    assert sched.state.mode == Mode.ANIMATE and sched.state.sending and sched.settings.tree_on is True
    asyncio.run(sched.check(_local(2026, 12, 6, 19, 0)))                      # nothing new to do
    assert fetched == ["http://power/on"]
    asyncio.run(sched.check(_local(2026, 12, 6, 23, 1)))
    assert fetched == ["http://power/on", "http://power/off"]
    assert not sched.state.sending and sched.settings.tree_on is False
    # What it did is remembered, so a restart does not repeat it.
    restarted = TreeScheduler(AppState(), None)
    assert restarted.settings.applied is False and restarted.settings.power_off_url == "http://power/off"
    assert state_module.load_run_state() == {"teensy_ip": "127.0.0.1"}


def test_turning_on_by_hand_lasts_until_the_next_change(project_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fetched: list[str] = []
    sched = _scheduler(monkeypatch, fetched)
    asyncio.run(sched.check(_local(2026, 12, 6, 12, 0)))                      # schedule: off
    asyncio.run(sched.set_tree(True))                                         # by hand: on
    asyncio.run(sched.check(_local(2026, 12, 6, 12, 30)))
    assert sched.state.sending and fetched[-1] == "http://power/on"
    asyncio.run(sched.check(_local(2026, 12, 6, 18, 0)))                      # schedule: on (already is)
    asyncio.run(sched.check(_local(2026, 12, 6, 23, 30)))                     # schedule: off
    assert not sched.state.sending and fetched[-1] == "http://power/off"


def test_a_failed_power_switch_is_tried_again(project_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fetched: list[str] = []
    sched = _scheduler(monkeypatch, fetched, fail=True)
    asyncio.run(sched.check(_local(2026, 12, 6, 23, 30)))
    asyncio.run(sched.check(_local(2026, 12, 6, 23, 31)))
    assert fetched == ["http://power/off", "http://power/off"]
    assert "no route" in sched.power_error and sched.settings.applied is None


def test_a_disabled_schedule_does_nothing(project_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fetched: list[str] = []
    sched = _scheduler(monkeypatch, fetched)
    sched.settings.enabled = False
    asyncio.run(sched.check(_local(2026, 12, 6, 18, 0)))
    assert fetched == [] and not sched.state.sending
