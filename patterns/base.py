from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Dict, Iterable, List

import numpy as np

if TYPE_CHECKING:
    from .tree_geometry import TreeGeometry


@dataclass(frozen=True)
class ParamDef:
    """Definition of a user-configurable animation parameter."""

    name: str
    label: str
    param_type: str  # "float", "int", "color", "text"
    default: Any  # float, int, [int, int, int] for color, or str for text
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

    def __init__(self, led_positions: np.ndarray, led_indices: np.ndarray | None = None, **kwargs: Any) -> None:
        self.led_positions = led_positions
        # LED index of each row of ``led_positions`` (None: row N is LED N).
        self.led_indices = led_indices
        self.configure(**kwargs)

    @property
    def tree(self) -> "TreeGeometry":
        """Tree-shaped coordinates of the LEDs (shared and cached between animations)."""
        from .tree_geometry import get_tree_geometry  # noqa: PLC0415
        return get_tree_geometry(self.led_positions, self.led_indices)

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


def color_param(value: Any, default: Iterable[float]) -> np.ndarray:
    """An RGB 0-255 parameter as a float32 colour in [0, 1]; *default* (0-255) if it is not three numbers."""
    if not (isinstance(value, (list, tuple)) and len(value) == 3):
        value = default
    return np.clip(np.array(list(value), dtype=np.float32) / 255.0, 0.0, 1.0)


def hue_color(hue: Any, whiteness: float = 0.0) -> np.ndarray:
    """A fully bright colour of the given hue (0-1, red-yellow-green-cyan-blue-magenta-red), mixed towards white.

    *hue* may be one number, giving ``(3,)``, or an array of N, giving ``(N, 3)``.
    """
    h = np.asarray(hue, dtype=np.float32)[..., None]
    rgb = np.clip(np.abs(((h + np.array([0.0, 2.0 / 3.0, 1.0 / 3.0], dtype=np.float32)) % 1.0) * 6.0 - 3.0) - 1.0, 0.0, 1.0)
    return (rgb + (1.0 - rgb) * whiteness).astype(np.float32)
