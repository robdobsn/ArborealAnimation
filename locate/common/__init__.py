"""Shared code for the locate tools."""

import sys

# On Windows, output redirected to a file or pipe uses the ANSI code page, which
# cannot encode characters such as arrows and "approximately" signs used in the
# progress messages.  Escape them rather than crash.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure") and (_stream.encoding or "").lower().replace("-", "") != "utf8":
        _stream.reconfigure(errors="backslashreplace")
