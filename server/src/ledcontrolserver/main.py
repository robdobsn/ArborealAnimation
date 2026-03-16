"""
FastAPI application entry point.
"""

from __future__ import annotations

import asyncio
import mimetypes
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

# Fix Windows registry returning text/plain for .js files
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("application/javascript", ".mjs")

from .state import state
from .sender import ArtNetSenderLoop
from .routes.api import router as api_router
from .websocket import broadcaster, load_led_positions_json
from . import project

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


@app.get("/api/led-positions")
async def get_led_positions() -> dict:
    """Return 3D LED positions from the active project."""
    data = load_led_positions_json(str(project.led_positions_path()))
    if data is None:
        return {"num_leds": 0, "led_indices": [], "positions": []}
    return data


@app.websocket("/ws/simulation")
async def simulation_ws(ws: WebSocket) -> None:
    """Stream LED frame data to the 3D simulation viewer."""
    await broadcaster.connect(ws)
    # Send init message with LED positions
    import json
    data = load_led_positions_json(str(project.led_positions_path()))
    if data is not None:
        await ws.send_text(json.dumps({"type": "init", **data}))
    else:
        await ws.send_text(json.dumps({"type": "init", "num_leds": 0, "led_indices": [], "positions": []}))
    # Send current mode
    await ws.send_text(json.dumps({
        "type": "mode",
        "mode": state.mode.value,
        "animation_name": state.animate.animation_name if state.mode.value == "animate" else "",
    }))
    try:
        # Keep the connection alive — client doesn't send data
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        await broadcaster.disconnect(ws)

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
        os.environ["ARBOREALANIMATION_PROJECT"] = args.project

    uvicorn.run(
        "ledcontrolserver.main:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
    )


if __name__ == "__main__":
    run()
