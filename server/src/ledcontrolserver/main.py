"""
FastAPI application entry point.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

import uvicorn
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from .state import state
from .sender import ArtNetSenderLoop
from .routes.api import router as api_router

STATIC_DIR = Path(__file__).parent.parent.parent / "static"

sender_loop: ArtNetSenderLoop | None = None


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Start and stop the background Art-Net sender loop."""
    global sender_loop
    sender_loop = ArtNetSenderLoop(state)
    await sender_loop.start()
    yield
    await sender_loop.stop()


app = FastAPI(title="LED Control Server", lifespan=lifespan)

# Mount API routes
app.include_router(api_router)

# Serve built frontend (static files)
if STATIC_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=str(STATIC_DIR / "assets")), name="assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str) -> FileResponse:
        """Serve the SPA index.html for all non-API routes."""
        file_path = STATIC_DIR / full_path
        if file_path.is_file():
            return FileResponse(file_path)
        return FileResponse(STATIC_DIR / "index.html")


def run() -> None:
    """Entry point for the ``ledcontrolserver`` console script."""
    import argparse  # noqa: PLC0415
    import os  # noqa: PLC0415

    parser = argparse.ArgumentParser(description="LED Control Server")
    parser.add_argument(
        "--project",
        default=None,
        help="Project name (folder under projects/). "
             "Defaults to the value in config.yaml.",
    )
    args = parser.parse_args()

    if args.project:
        os.environ["ARBORIALANIMATION_PROJECT"] = args.project

    uvicorn.run(
        "ledcontrolserver.main:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
    )


if __name__ == "__main__":
    run()
