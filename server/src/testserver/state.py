"""
Shared application state for the LED control server.
"""

from __future__ import annotations

import asyncio
from enum import Enum
from pydantic import BaseModel, Field


class Mode(str, Enum):
    FIND = "find"
    TEST = "test"
    LOCATE = "locate"
    PATTERN = "pattern"


class Pattern(str, Enum):
    SOLID = "solid"
    STROBE = "strobe"


class FindSettings(BaseModel):
    led_count: int = Field(default=100, ge=0, le=1000)
    pattern: Pattern = Pattern.SOLID
    intensity: int = Field(default=255, ge=0, le=255)
    color: tuple[int, int, int] = (255, 0, 0)


class AppState(BaseModel):
    """Complete application state. Mutated in-place by API routes, read by the sender loop."""

    teensy_ip: str = ""
    active_strip: int = Field(default=0, ge=0, le=3)
    mode: Mode = Mode.FIND
    sending: bool = False
    find: FindSettings = Field(default_factory=FindSettings)


# Singleton state shared across the application
state = AppState()

# Event signalled whenever state changes, so the sender loop wakes immediately
state_changed: asyncio.Event = asyncio.Event()
