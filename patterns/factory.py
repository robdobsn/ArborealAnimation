from __future__ import annotations

from typing import Dict, Iterable, Type

import numpy as np

from .base import Animation


class AnimationRegistry:
    _registry: Dict[str, Type[Animation]] = {}

    @classmethod
    def register(cls, animation_cls: Type[Animation]) -> Type[Animation]:
        name = animation_cls.metadata.name
        if name in cls._registry:
            raise ValueError(f"Animation '{name}' already registered")
        cls._registry[name] = animation_cls
        return animation_cls

    @classmethod
    def names(cls) -> Iterable[str]:
        return sorted(cls._registry.keys())

    @classmethod
    def get(cls, name: str) -> Type[Animation] | None:
        return cls._registry.get(name)

    @classmethod
    def create(cls, name: str, led_positions: np.ndarray, led_indices: np.ndarray | None = None,
               **kwargs: float) -> Animation:
        animation_cls = cls._registry.get(name)
        if animation_cls is None:
            available = ", ".join(cls.names()) or "<none>"
            raise ValueError(f"Unknown animation '{name}'. Available: {available}")
        return animation_cls(led_positions, led_indices=led_indices, **kwargs)

    @classmethod
    def get_param_defs(cls, name: str) -> list:
        """Return the list of :class:`ParamDef` objects for the named animation."""
        animation_cls = cls._registry.get(name)
        if animation_cls is None:
            return []
        return list(animation_cls.metadata.param_defs)
