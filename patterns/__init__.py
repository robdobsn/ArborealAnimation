from .factory import AnimationRegistry

# Eagerly import built-in animations so they register themselves
from . import simple_flash  # noqa: F401
from . import wipe  # noqa: F401
from . import flames  # noqa: F401
from . import blaze  # noqa: F401
from . import flame_jets  # noqa: F401
from . import grow  # noqa: F401
from . import drips  # noqa: F401
from . import twinkle  # noqa: F401
from . import fireworks  # noqa: F401
from . import ring_burst  # noqa: F401
from . import catherine_wheel  # noqa: F401
from . import message  # noqa: F401
from . import aurora  # noqa: F401
from . import snow  # noqa: F401
from . import spiral  # noqa: F401
from . import lightning  # noqa: F401
from . import rainbow  # noqa: F401
from . import fireflies  # noqa: F401
from . import baubles  # noqa: F401

__all__ = ["AnimationRegistry"]
