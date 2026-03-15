from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List

import numpy as np


@dataclass(frozen=True)
class ParamDef:
    """Definition of a user-configurable animation parameter."""

    name: str
    label: str
    param_type: str  # "float", "int", "color"
    default: Any  # float, int, or [int, int, int] for color
    min_val: float | None = None
    max_val: float | None = None
    step: float | None = None
    description: str = ""


@dataclass(frozen=True)
class AnimationMetadata:
    name: str
    description: str
    parameters: Dict[str, str]
    param_defs: List[ParamDef] = field(default_factory=list)


class Animation(ABC):
    """Base class for LED animation plug-ins."""

    metadata: AnimationMetadata

    def __init__(self, led_positions: np.ndarray, **kwargs: Any) -> None:
        self.led_positions = led_positions
        self.configure(**kwargs)

    def configure(self, **kwargs: Any) -> None:
        """Override to pull named arguments from ``kwargs`` when needed."""

    @abstractmethod
    def update(self, elapsed: float, dt: float) -> np.ndarray:
        """Return an array of intensities in the range [0, 1] per LED.
        
        Can return either:
        - 1D array of shape (n_leds,) for grayscale intensities
        - 2D array of shape (n_leds, 3) for RGB colors
        """

    @classmethod
    def names(cls) -> Iterable[str]:
        yield cls.metadata.name
