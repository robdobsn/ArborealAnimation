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
from fastapi.responses import FileResponse, HTMLResponse, Response

# Fix Windows registry returning text/plain for .js files
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("application/javascript", ".mjs")

from .state import state
from .sender import ArtNetSenderLoop
from .routes.api import router as api_router
from .routes.schedule import router as schedule_router
from . import schedule as schedule_module
from . import teensy as teensy_module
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
    schedule_module.scheduler = schedule_module.TreeScheduler(state, sender_loop)
    await schedule_module.scheduler.start()
    teensy_module.monitor = teensy_module.TeensyMonitor(state)
    await teensy_module.monitor.start()
    yield
    await teensy_module.monitor.stop()
    teensy_module.monitor = None
    await schedule_module.scheduler.stop()
    schedule_module.scheduler = None
    await sender_loop.stop()


app = FastAPI(title="LED Control Server", lifespan=lifespan)

# Mount API routes
app.include_router(api_router)
app.include_router(schedule_router)


@app.get("/api/led-positions")
async def get_led_positions() -> dict:
    """Return 3D LED positions from the active project."""
    data = load_led_positions_json(str(project.led_positions_path()))
    if data is None:
        return {"num_leds": 0, "led_indices": [], "positions": []}
    return data


@app.get("/api/health")
async def get_health() -> dict:
    """What the server is doing, for monitoring."""
    scheduler = schedule_module.scheduler
    monitor = teensy_module.monitor
    return {
        "ok": True,
        "project": project.get_project_name(),
        "teensy_ip": state.teensy_ip,
        "mode": state.mode.value,
        "sending": state.sending,
        "now_playing": state.animate.now_playing if state.sending and state.mode.value == "animate" else "",
        "frames_per_second": round(sender_loop.frames_per_second(), 1) if sender_loop else 0.0,
        "last_error": sender_loop.last_error if sender_loop else "",
        "last_error_time": sender_loop.last_error_time if sender_loop else 0.0,
        "tree_on": scheduler.settings.tree_on if scheduler else None,
        "schedule_enabled": scheduler.settings.enabled if scheduler else False,
        "power_error": scheduler.power_error if scheduler else "",
        "teensy_mac": state.teensy_mac,
        "teensy_last_reply": monitor.last_reply if monitor else 0.0,
        "teensy_error": monitor.error() if monitor else "",
    }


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

_UI_NOT_BUILT = """<!doctype html><title>LED Control Server</title>
<body style="font-family: sans-serif; max-width: 40em; margin: 3em auto">
<h1>The web UI has not been built</h1>
<p>The server is running, but the web UI needs building once. Install
<a href="https://nodejs.org/">Node.js</a> 20.19 or later, then restart the server with:</p>
<pre>cd server
uv run ledcontrolserver --build-ui</pre>
</body>"""

# Serve the built frontend.  Looked up per request, so the server starts (and
# explains what to do) before the UI has been built, and picks it up once it is.
@app.get("/{full_path:path}")
async def serve_spa(full_path: str) -> Response:
    """Serve a built UI file, else the SPA index.html for all non-API routes."""
    index = STATIC_DIR / "index.html"
    if not index.is_file():
        return HTMLResponse(_UI_NOT_BUILT, status_code=503)
    file_path = (STATIC_DIR / full_path).resolve()
    if file_path.is_file() and file_path.is_relative_to(STATIC_DIR.resolve()):
        return FileResponse(file_path)
    return FileResponse(index)


def run() -> None:
    """Start the server (see :mod:`ledcontrolserver.cli`)."""
    from .cli import run as cli_run  # noqa: PLC0415
    cli_run()


if __name__ == "__main__":
    run()
