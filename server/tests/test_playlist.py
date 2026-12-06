"""Tests for animate mode's playlist: which animations play, when they change, and what is remembered."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from ledcontrolserver import project, state as state_module
from ledcontrolserver.artnet import ArtNetSender
from ledcontrolserver.modes.animate import PLAYLIST_FADE_S, AnimateMode, playlist_names
from ledcontrolserver.state import AnimateSettings, AppState

EXAMPLE_MAP = Path(__file__).resolve().parents[2] / "projects" / "example" / "output" / "led_positions.csv"


def test_empty_playlist_means_every_show_animation() -> None:
    names = playlist_names([])
    assert {"blaze", "drips", "twinkle", "fireworks", "snow"} <= set(names)
    assert not set(names) & {"wipe", "simple_flash"}
    assert not [n for n in names if n.startswith("_")]
    # Listed animations are used in the order given; unknown names are dropped; utilities may be listed.
    assert playlist_names(["twinkle", "no_such_thing", "wipe", "blaze"]) == ["twinkle", "wipe", "blaze"]


def test_playlist_plays_in_order_and_fades_between() -> None:
    mode = AnimateMode(ArtNetSender())
    anim = AnimateSettings(playlist_enabled=True, playlist=["blaze", "drips", "twinkle"], playlist_seconds=10.0)
    assert mode._playlist_step(anim, 100.0) == ("blaze", 0.0)                # starts from black
    name, fade = mode._playlist_step(anim, 100.0 + PLAYLIST_FADE_S / 2)
    assert (name, fade) == ("blaze", pytest.approx(0.5))
    assert mode._playlist_step(anim, 105.0) == ("blaze", 1.0)
    name, fade = mode._playlist_step(anim, 110.0 - PLAYLIST_FADE_S / 4)
    assert name == "blaze" and fade == pytest.approx(0.25)                   # fading out
    assert mode._playlist_step(anim, 110.0)[0] == "drips"
    assert mode._playlist_step(anim, 120.5)[0] == "twinkle"
    assert mode._playlist_step(anim, 131.0)[0] == "blaze"                    # round again


def test_playlist_next_and_changes() -> None:
    mode = AnimateMode(ArtNetSender())
    anim = AnimateSettings(playlist_enabled=True, playlist=["blaze", "drips", "twinkle"], playlist_seconds=60.0)
    assert mode._playlist_step(anim, 0.0)[0] == "blaze"
    anim.playlist_skip += 1
    assert mode._playlist_step(anim, 1.0) == ("drips", 0.0)                  # skipped on, starting its fade-in
    assert mode._playlist_step(anim, 2.0)[0] == "drips"
    anim.playlist = ["twinkle", "blaze"]                                      # a changed list starts from its top
    assert mode._playlist_step(anim, 3.0)[0] == "twinkle"


def test_shuffle_plays_everything_once_per_round() -> None:
    mode = AnimateMode(ArtNetSender())
    names = ["blaze", "drips", "twinkle", "grow", "snow"]
    anim = AnimateSettings(playlist_enabled=True, playlist=names, playlist_seconds=5.0, playlist_shuffle=True)
    played = [mode._playlist_step(anim, 6.0 * i)[0] for i in range(15)]
    for round_start in (0, 5, 10):
        assert sorted(played[round_start:round_start + 5]) == sorted(names)
    assert all(a != b for a, b in zip(played, played[1:]))                    # never the same twice running


def test_generate_frame_plays_the_playlist_animation() -> None:
    mode = AnimateMode(ArtNetSender())
    st = AppState(animate=AnimateSettings(
        animation_name="blaze", strip_counts=[460, 290, 550, 270], led_positions_path=str(EXAMPLE_MAP),
        playlist_enabled=True, playlist=["twinkle"],
    ))
    assert asyncio.run(mode.generate_frame(st)) is not None
    assert st.animate.now_playing == "twinkle"
    st.animate.playlist_enabled = False
    asyncio.run(mode.generate_frame(st))
    assert st.animate.now_playing == "blaze"


def test_animate_settings_are_remembered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(project, "_project_dir", tmp_path)
    assert state_module.load_animate_settings() == {}
    settings = AnimateSettings(
        animation_name="message", max_intensity=0.4, playlist_enabled=True, playlist=["snow", "message"],
        playlist_seconds=90.0, animation_params={"message": {"text": "HAPPY XMAS", "base_color": [255, 0, 0]}},
        now_playing="snow", playlist_skip=3,
    )
    state_module.save_animate_settings(settings)
    restored = state_module._initial_animate_settings([1, 2, 3, 4])
    assert restored.strip_counts == [1, 2, 3, 4]
    assert (restored.animation_name, restored.max_intensity, restored.playlist_seconds) == ("message", 0.4, 90.0)
    assert restored.playlist_enabled and restored.playlist == ["snow", "message"]
    assert restored.animation_params["message"]["text"] == "HAPPY XMAS"
    assert restored.now_playing == "" and restored.playlist_skip == 0         # not saved
    # A file that is not valid settings is ignored.
    project.animate_settings_path().write_text('{"playlist_seconds": 1}')
    assert state_module._initial_animate_settings([1, 2, 3, 4]).playlist_seconds == 60.0
