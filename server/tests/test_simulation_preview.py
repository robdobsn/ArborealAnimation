"""With no controller address set, the 3D view must still show every mode."""

from __future__ import annotations

import asyncio

import numpy as np
import pytest

from ledcontrolserver import sender as sender_module
from ledcontrolserver.sender import ArtNetSenderLoop
from ledcontrolserver.state import AppState, FindSettings, Mode, ParallelLocateSettings

STRIPS = [10, 10, 0, 0]


@pytest.fixture
def frames(monkeypatch: pytest.MonkeyPatch) -> list[np.ndarray]:
    captured: list[np.ndarray] = []

    async def broadcast_frame(rgb: np.ndarray) -> None:
        captured.append(np.array(rgb))

    async def broadcast_mode(mode: str, animation_name: str = "") -> None:
        pass

    monkeypatch.setattr(sender_module.broadcaster, "broadcast_frame", broadcast_frame)
    monkeypatch.setattr(sender_module.broadcaster, "broadcast_mode", broadcast_mode)
    return captured


def _preview(state: AppState) -> None:
    loop = ArtNetSenderLoop(state)
    assert loop.artnet.target_ip is None
    asyncio.run(loop._send_simulation_only_frame())


def test_find_mode_is_shown_without_a_controller(frames: list[np.ndarray]) -> None:
    state = AppState(mode=Mode.FIND, sending=True, active_strip=1, saved_strip_led_counts=STRIPS,
                     find=FindSettings(led_count=4, color=(255, 0, 0)))
    _preview(state)
    lit = np.flatnonzero(frames[-1].any(axis=1)).tolist()
    assert lit == [10, 11, 12, 13]          # first 4 LEDs of strip 1


def test_find_beyond_strip_length_does_not_spill_into_next_strip(frames: list[np.ndarray]) -> None:
    state = AppState(mode=Mode.FIND, sending=True, active_strip=0, saved_strip_led_counts=STRIPS,
                     find=FindSettings(led_count=15))
    _preview(state)
    assert np.flatnonzero(frames[-1].any(axis=1)).tolist() == list(range(10))


def test_parallel_locate_is_shown_without_a_controller(frames: list[np.ndarray]) -> None:
    state = AppState(mode=Mode.PARALLEL_LOCATE, sending=True, saved_strip_led_counts=STRIPS,
                     parallel_locate=ParallelLocateSettings(strip_led_counts=STRIPS))
    _preview(state)
    assert frames[-1].shape == (20, 3) and frames[-1].any(axis=1).all()   # first step is all-on


def test_clear_mode_blanks_the_view(frames: list[np.ndarray]) -> None:
    _preview(AppState(mode=Mode.CLEAR, sending=True, saved_strip_led_counts=STRIPS))
    assert frames[-1].shape == (20, 3) and not frames[-1].any()
