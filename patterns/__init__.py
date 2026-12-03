from .factory import AnimationRegistry

# Eagerly import built-in animations so they register themselves
from . import simple_flash  # noqa: F401
from . import rain_fall  # noqa: F401
from . import rain_drops  # noqa: F401
from . import fountain  # noqa: F401
from . import fire  # noqa: F401
from . import flame_jets  # noqa: F401
from . import flames  # noqa: F401
from . import wipe  # noqa: F401
from . import blaze  # noqa: F401
from . import grow  # noqa: F401
from . import drips  # noqa: F401
from . import twinkle  # noqa: F401

__all__ = ["AnimationRegistry"]
