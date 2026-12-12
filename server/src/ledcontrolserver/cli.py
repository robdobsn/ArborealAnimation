"""
Command line entry point for the ``ledcontrolserver`` console script.

Kept apart from :mod:`ledcontrolserver.main` so that nothing which reads the
project is imported before ``--project`` has been applied: the project is
resolved once, when :mod:`ledcontrolserver.project` is first imported.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
from pathlib import Path

import uvicorn

_SERVER_DIR = Path(__file__).resolve().parents[2]
_FRONTEND_DIR = _SERVER_DIR / "frontend"
_STATIC_DIR = _SERVER_DIR / "static"


def build_ui() -> bool:
    """Build the web UI into server/static with npm.  True if it was built."""
    npm = shutil.which("npm")
    if npm is None:
        print("Cannot build the web UI: npm was not found. Install Node.js 20.19 or later.")
        return False
    print("Building the web UI (npm install, npm run build)...")
    try:
        subprocess.run([npm, "install"], cwd=_FRONTEND_DIR, check=True)
        subprocess.run([npm, "run", "build"], cwd=_FRONTEND_DIR, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"Building the web UI failed: {exc}")
        return False
    return True


def run() -> None:
    """Entry point for the ``ledcontrolserver`` console script."""
    parser = argparse.ArgumentParser(description="LED Control Server")
    parser.add_argument(
        "--project",
        default=None,
        help="Project name (folder under projects/). "
             "Defaults to the value in config.yaml.",
    )
    parser.add_argument(
        "--projects-root",
        default=None,
        help="Folder holding the project folders, e.g. on a server share. "
             "Defaults to projects_root in config.yaml.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("ARBOREALANIMATION_PORT", "8000")),
        help="Port to serve on (default 8000, or ARBOREALANIMATION_PORT).",
    )
    parser.add_argument(
        "--build-ui",
        action="store_true",
        help="Rebuild the web UI before starting (needs Node.js). "
             "It is built automatically the first time if npm is available.",
    )
    parser.add_argument(
        "--no-reload",
        action="store_true",
        help="Do not restart when source files change (for running unattended).",
    )
    args = parser.parse_args()

    if args.build_ui or not (_STATIC_DIR / "index.html").is_file():
        build_ui()

    if args.project:
        os.environ["ARBOREALANIMATION_PROJECT"] = args.project
    if args.projects_root:
        os.environ["ARBOREALANIMATION_PROJECTS_ROOT"] = args.projects_root

    uvicorn.run(
        "ledcontrolserver.main:app",
        host="0.0.0.0",
        port=args.port,
        reload=not args.no_reload,
    )


if __name__ == "__main__":
    run()
