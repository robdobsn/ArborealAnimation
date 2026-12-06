"""Tests for what the server remembers between runs so that it can carry on unattended."""

from __future__ import annotations

from pathlib import Path

import pytest

from ledcontrolserver import project, state as state_module
from ledcontrolserver.state import AppState, Mode


@pytest.fixture
def project_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(project, "_project_dir", tmp_path)
    monkeypatch.setattr(state_module, "_last_saved_run_state", None)
    return tmp_path


def test_nothing_saved_means_nothing_restored(project_dir: Path) -> None:
    assert state_module.load_run_state() == {}
    project.run_state_path().write_text("not json")
    assert state_module.load_run_state() == {}


def test_a_running_animation_is_resumed(project_dir: Path) -> None:
    state_module.save_run_state(AppState(teensy_ip="192.168.86.50", mode=Mode.ANIMATE, sending=True))
    restored = AppState(**state_module.load_run_state())
    assert (restored.teensy_ip, restored.mode, restored.sending) == ("192.168.86.50", Mode.ANIMATE, True)


def test_a_stopped_animation_stays_stopped(project_dir: Path) -> None:
    state_module.save_run_state(AppState(teensy_ip="192.168.86.50", mode=Mode.ANIMATE, sending=False))
    assert state_module.load_run_state() == {"teensy_ip": "192.168.86.50"}


def test_a_locate_sequence_is_not_resumed(project_dir: Path) -> None:
    state_module.save_run_state(AppState(teensy_ip="192.168.86.50", mode=Mode.PARALLEL_LOCATE, sending=True))
    restored = AppState(**state_module.load_run_state())
    assert restored.teensy_ip == "192.168.86.50"
    assert restored.mode == Mode.FIND and not restored.sending


def test_the_file_is_only_written_when_something_changes(project_dir: Path) -> None:
    st = AppState(teensy_ip="192.168.86.50", mode=Mode.ANIMATE, sending=True)
    state_module.save_run_state(st)
    project.run_state_path().unlink()
    state_module.save_run_state(st)
    assert not project.run_state_path().exists()
    st.sending = False
    state_module.save_run_state(st)
    assert project.run_state_path().exists()
