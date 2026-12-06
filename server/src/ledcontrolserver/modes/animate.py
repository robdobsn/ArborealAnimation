"""
Animate mode — runs TreeLightScan simulation animations and outputs them via Art-Net.

Animations (fire, fireworks, snow, etc.) are loaded from the bundled
``animations`` package — the same plug-ins used by the TreeLightScan
simulator.  A ``led_positions.csv`` file (led_index, x_mm, y_mm, z_mm
columns) is required to give each LED a 3-D position for space-aware
animations.

The CSV only has rows for LEDs that were located.  Animations run on those
rows; each row's colour is then placed at its ``led_index`` before sending,
and LEDs with no position are sent black.

Configure via the ``/api/animate`` endpoint:
  - ``animation_name`` — name registered in :class:`AnimationRegistry`
  - ``strip_counts``   — LEDs per Art-Net strip, list of 4 ints
  - ``led_positions_path`` — absolute path to a ``led_positions.csv`` file
  - ``playlist_enabled``, ``playlist``, ``playlist_seconds``, ``playlist_shuffle``
    — play a list of animations in turn, fading between them
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from ..artnet import ArtNetSender
from .base import PatternMode

if TYPE_CHECKING:
    from ..animations import LedMap
    from ..state import AppState

log = logging.getLogger(__name__)


# Animations left out of a playlist unless they are listed by name: they are tools, not shows.
PLAYLIST_SKIPPED = ("wipe", "simple_flash")
# Each playlist item fades up from black over this long, and back down at its end.
PLAYLIST_FADE_S = 1.0


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def playlist_names(playlist: list[str]) -> list[str]:
    """The animations a playlist will play: the listed ones that exist, or all the show animations if none are listed."""
    from ..animations import AnimationRegistry  # noqa: PLC0415

    registered = list(AnimationRegistry.names())
    chosen = [name for name in playlist if name in registered]
    return chosen or [n for n in registered if n not in PLAYLIST_SKIPPED and not n.startswith("_")]


def _load_led_map(path: str) -> LedMap | None:
    """Load the LED map from ``path``.  Returns *None* if it cannot be loaded."""
    from ..animations import load_led_map  # noqa: PLC0415

    try:
        led_map = load_led_map(path)
    except FileNotFoundError:
        log.warning("LED positions file not found: %s", path)
        return None
    except (OSError, ValueError) as exc:
        log.warning("Failed to load LED positions from %s: %s", path, exc)
        return None
    if len(led_map) == 0:
        log.warning("LED positions file has no usable rows: %s", path)
        return None
    log.info("Loaded %d LED positions from %s", len(led_map), path)
    return led_map


def _rgb_to_universes(
    rgb: np.ndarray,
    strip_counts: list[int],
) -> dict[int, bytes]:
    """Convert ``(N, 3)`` float ``[0, 1]`` RGB array to ``{universe: dmx_bytes}``."""
    rgb8 = (np.clip(rgb, 0.0, 1.0) * 255).astype(np.uint8)
    result: dict[int, bytes] = {}
    leds_per_univ = ArtNetSender.LEDS_PER_UNIVERSE
    universes_per_strip = ArtNetSender.UNIVERSES_PER_STRIP
    led_offset = 0
    for strip_idx, count in enumerate(strip_counts):
        strip_rgb = rgb8[led_offset : led_offset + count]
        universes_needed = (count + leds_per_univ - 1) // leds_per_univ
        base_universe = strip_idx * universes_per_strip
        for u in range(universes_needed):
            universe = base_universe + u
            start = u * leds_per_univ
            end = min(start + leds_per_univ, count)
            result[universe] = strip_rgb[start:end].flatten().tobytes()
        led_offset += count
    return result


# ---------------------------------------------------------------------------
# Mode
# ---------------------------------------------------------------------------

class AnimateMode(PatternMode):
    """Drive an ``Animation`` plug-in and stream the output via Art-Net."""

    def __init__(self, artnet: ArtNetSender) -> None:
        super().__init__(artnet)
        self._animation = None
        self._last_key: tuple = ()
        self._elapsed: float = 0.0
        self._last_time: float | None = None
        self._led_map: LedMap | None = None
        self._cached_path: str = ""
        self._last_rgb: np.ndarray | None = None
        self._playlist_key: tuple = ()
        self._playlist_order: list[str] = []
        self._playlist_index = 0
        self._playlist_started = 0.0
        self._playlist_skip = 0

    def _playlist_step(self, anim, now: float) -> tuple[str, float]:
        """The playlist animation to play at time *now*, and its brightness (0-1) for the fades."""
        import random  # noqa: PLC0415

        names = playlist_names(anim.playlist)
        key = (tuple(names), anim.playlist_shuffle)
        if key != self._playlist_key:
            self._playlist_key = key
            self._playlist_order = random.sample(names, len(names)) if anim.playlist_shuffle else list(names)
            self._playlist_index = 0
            self._playlist_started = now
            self._playlist_skip = anim.playlist_skip
        if not self._playlist_order:
            return anim.animation_name, 1.0
        played = now - self._playlist_started
        if played >= anim.playlist_seconds or anim.playlist_skip != self._playlist_skip:
            self._playlist_skip = anim.playlist_skip
            last = self._playlist_order[self._playlist_index]
            self._playlist_index += 1
            if self._playlist_index >= len(self._playlist_order):
                self._playlist_index = 0
                if anim.playlist_shuffle and len(names) > 1:
                    self._playlist_order = random.sample(names, len(names))
                    if self._playlist_order[0] == last:      # don't play the same one twice running
                        self._playlist_order.append(self._playlist_order.pop(0))
            self._playlist_started = now
            played = 0.0
        fade = min(1.0, played / PLAYLIST_FADE_S, (anim.playlist_seconds - played) / PLAYLIST_FADE_S)
        return self._playlist_order[self._playlist_index], max(0.0, fade)

    def reset(self) -> None:
        super().reset()
        self._playlist_key = ()
        self._animation = None
        self._last_key = ()
        self._elapsed = 0.0
        self._last_time = None
        self._last_rgb = None

    def get_led_colors(self, state) -> np.ndarray | None:
        """Return the last computed RGB array, indexed by LED index (no universe reconstruction)."""
        return self._last_rgb

    async def generate_frame(self, state: AppState) -> dict[int, bytes] | None:
        # Lazy import so the animations package is only loaded when animate mode is active.
        from ..animations import AnimationRegistry, to_dense  # noqa: PLC0415

        anim = state.animate
        now = time.monotonic()
        if anim.playlist_enabled:
            name, fade = self._playlist_step(anim, now)
        else:
            name, fade = anim.animation_name, 1.0
            self._playlist_key = ()        # so the playlist starts from the top when next enabled
        anim.now_playing = name
        anim_params = anim.animation_params.get(name, {})
        current_key = (
            name, anim.led_positions_path, tuple(anim.strip_counts),
            tuple(sorted(anim_params.items())),
        )

        # Re-load LED positions if the path changed.
        if anim.led_positions_path != self._cached_path:
            self._led_map = _load_led_map(anim.led_positions_path)
            self._cached_path = anim.led_positions_path
            self._animation = None  # force re-init with fresh positions
            self._last_key = ()

        led_map = self._led_map
        if led_map is None:
            return None  # nothing to show without positions

        # Re-initialise animation when any setting changes (name, positions, or params).
        if current_key != self._last_key:
            try:
                self._animation = AnimationRegistry.create(
                    name, led_map.positions, led_map.indices, **anim_params
                )
                log.info("Initialised animation '%s' for %d LEDs (params=%s)",
                         name, len(led_map), anim_params)
            except Exception as exc:
                log.warning("Failed to create animation '%s': %s", name, exc)
                self._animation = None  # don't keep running the previous animation
                self._last_key = current_key
                return None
            self._elapsed = 0.0
            self._last_time = None
            self._last_key = current_key
            beyond = int(np.count_nonzero(led_map.indices >= sum(anim.strip_counts)))
            if beyond:
                log.warning("%d mapped LEDs have an index beyond the strip counts %s and "
                            "will not be lit", beyond, anim.strip_counts)

        if self._animation is None:
            return None  # creation failed for the current settings

        # Advance the clock, scaled by user-controlled speed factor.
        raw_dt = (now - self._last_time) if self._last_time is not None else 0.0
        self._last_time = now
        dt = raw_dt * anim.speed_factor
        self._elapsed += dt

        # Run one animation tick.
        try:
            output = self._animation.update(self._elapsed, dt)
        except Exception as exc:
            log.warning("Animation '%s' update error: %s", name, exc)
            return None

        # Normalise to (N, 3) RGB float.
        if output.ndim == 1:
            rgb: np.ndarray = np.stack([output, output, output], axis=1)
        else:
            rgb = output

        if len(rgb) != len(led_map):
            log.warning("Animation '%s' returned %d rows for %d mapped LEDs",
                        name, len(rgb), len(led_map))
            return None

        # The animation output has one row per map row; move each row to its
        # real LED index.  LEDs with no position stay black.
        rgb = to_dense(rgb, led_map.indices, sum(anim.strip_counts))

        # Apply global max intensity cap, and the playlist's fade between animations
        if anim.max_intensity * fade < 1.0:
            rgb = rgb * (anim.max_intensity * fade)

        self._last_rgb = rgb
        return _rgb_to_universes(rgb, anim.strip_counts)
