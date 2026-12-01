"""Thin re-export wrapper — actual animation code lives in the shared ``patterns`` package."""

import sys
from pathlib import Path

# Ensure the ArborealAnimation root is importable so ``patterns`` can be found.
_root = str(Path(__file__).resolve().parents[4])
if _root not in sys.path:
    sys.path.insert(0, _root)

from patterns import AnimationRegistry  # noqa: E402, F401
from patterns.base import Animation, AnimationMetadata, ParamDef  # noqa: E402, F401
from patterns.factory import AnimationRegistry  # noqa: E402, F811, F401
from patterns.led_map import LedMap, load_led_map, to_dense  # noqa: E402, F401

__all__ = [
    "AnimationRegistry", "Animation", "AnimationMetadata", "ParamDef",
    "LedMap", "load_led_map", "to_dense",
]
