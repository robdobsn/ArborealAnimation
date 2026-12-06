from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import numpy as np

from .base import Animation, AnimationMetadata, ParamDef, color_param
from .factory import AnimationRegistry

logger = logging.getLogger(__name__)

_LETTER_PX = 30          # height of a capital letter in the text image
_STROKE_PX = 4           # thickness of the letters' strokes
_MARGIN_PX = 6           # space above and below the letters
_CANOPY_MM = 500.0       # LEDs further than this from the trunk axis count as the canopy


def render_text(text: str) -> np.ndarray:
    """*text* as an image, values 0-1, with a gap after it so it can be repeated end to end."""
    try:
        import cv2
    except ImportError:
        logger.error("opencv is required for the message animation")
        return np.zeros((_LETTER_PX + 2 * _MARGIN_PX, 8), dtype=np.float32)
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = _LETTER_PX / cv2.getTextSize("H", font, 1.0, _STROKE_PX)[0][1]
    (width, _), _ = cv2.getTextSize(text, font, scale, _STROKE_PX)
    gap = 2 * _LETTER_PX
    image = np.zeros((_LETTER_PX + 2 * _MARGIN_PX, width + gap), dtype=np.uint8)
    cv2.putText(image, text, (0, _MARGIN_PX + _LETTER_PX), font, scale, 255, _STROKE_PX, cv2.LINE_AA)
    return cv2.GaussianBlur(image, (0, 0), 0.8).astype(np.float32) / 255.0


@dataclass(frozen=True)
class _MessageMetadata(AnimationMetadata):
    pass


@AnimationRegistry.register
class MessageAnimation(Animation):
    """A message in big letters scrolling round the tree.

    The letters are tall (a metre or more) with thick strokes, because the
    LEDs are too far apart for anything finer, so only a few letters are in
    view at once.  ``wrap`` 1 wraps the message round the tree, turning like a
    news ticker on a drum; it reads from any side, but the letters on the far
    side show through the branches.  ``wrap`` 0 scrolls it flat across the
    tree for someone standing at ``facing_deg``: cleaner from there (and from
    directly behind, mirrored), unreadable from the sides.
    """

    metadata = _MessageMetadata(
        name="message",
        description="A message in big letters scrolling round the tree.",
        parameters={
            "text": "The message",
            "speed_mm_s": "How fast the letters move",
            "letter_height_mm": "Height of a capital letter",
            "centre_height": "Height of the middle of the letters on the tree (0 = foot, 1 = top)",
            "wrap": "1 = wrapped round the tree, 0 = flat for one viewpoint",
            "facing_deg": "Where the flat message is read from (0 = south, 90 = east, 180 = north, 270 = west)",
            "base_color": "Colour of the letters (RGB 0-255)",
        },
        param_defs=[
            ParamDef("text", "Message", "text", "HAPPY XMAS", description="The message"),
            ParamDef("speed_mm_s", "Speed (mm/s)", "float", 700.0, 50.0, 3000.0, 50.0, "How fast the letters move"),
            ParamDef("letter_height_mm", "Letter Height (mm)", "float", 1500.0, 500.0, 3500.0, 50.0, "Height of a capital letter"),
            ParamDef("centre_height", "Height on Tree", "float", 0.66, 0.1, 0.95, 0.01, "Middle of the letters (0 = foot, 1 = top)"),
            ParamDef("wrap", "Wrap Round Tree", "int", 1, 0, 1, 1, "1 = wrapped round the tree, 0 = flat for one viewpoint"),
            ParamDef("facing_deg", "Flat: Read From (deg)", "float", 0.0, 0.0, 360.0, 5.0, "0 = south, 90 = east, 180 = north, 270 = west"),
            ParamDef("base_color", "Colour", "color", [255, 40, 20], description="Colour of the letters"),
        ],
    )

    def configure(self, **kwargs: Any) -> None:  # type: ignore[override]
        text = str(kwargs.get("text", "HAPPY XMAS")).strip() or " "
        self.speed = float(kwargs.get("speed_mm_s", 700.0))
        letter_mm = max(100.0, float(kwargs.get("letter_height_mm", 1500.0)))
        centre = float(np.clip(float(kwargs.get("centre_height", 0.66)), 0.0, 1.0))
        self.wrap = int(float(kwargs.get("wrap", 1))) != 0
        facing = np.radians(float(kwargs.get("facing_deg", 0.0)))
        self.color = color_param(kwargs.get("base_color"), [255, 40, 20])

        tree = self.tree
        self.image = render_text(text)
        self.mm_per_px = letter_mm / _LETTER_PX
        rows, self.period_px = self.image.shape
        top_mm = centre * (float(tree.height.max()) if len(tree) else 1.0) + 0.5 * rows * self.mm_per_px
        row = np.floor((top_mm - tree.height) / self.mm_per_px).astype(np.int64)
        self.in_band = (row >= 0) & (row < rows)
        self.row = np.clip(row, 0, rows - 1)

        if self.wrap:
            # A whole number of copies of the message goes round the tree, so there is no seam.
            in_canopy = self.in_band & (tree.radius > _CANOPY_MM)
            radius = float(np.median(tree.radius[in_canopy])) if in_canopy.any() else 1000.0
            copies = max(1, round(2.0 * np.pi * radius / (self.period_px * self.mm_per_px)))
            self.across_px = tree.angle / (2.0 * np.pi) * copies * self.period_px
            self.px_per_s = self.speed / (2.0 * np.pi * radius) * copies * self.period_px
        else:
            # For a viewer at this bearing, "to the right" is this horizontal direction.
            right = np.array([np.cos(facing), np.sin(facing)])
            self.across_px = ((tree.positions[:, :2] - tree.axis_xy) @ right) / self.mm_per_px
            self.px_per_s = self.speed / self.mm_per_px

    def update(self, elapsed: float, dt: float) -> np.ndarray:  # type: ignore[override]
        # Reading order is left to right, so the letters travel right to left.
        column = np.floor(self.across_px + self.px_per_s * elapsed).astype(np.int64) % self.period_px
        lit = self.image[self.row, column] * self.in_band
        return (lit[:, None] * self.color[None, :]).astype(np.float32)
