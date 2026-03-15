"""
WebSocket connection manager for streaming LED simulation frames to browsers.

Each connected client receives:
1. An init message (JSON) with LED 3D positions on connect
2. Binary frame messages (~10 FPS) with per-LED RGB values
3. Mode change messages (JSON) when the server mode changes
"""

from __future__ import annotations

import asyncio
import logging
import struct
from pathlib import Path

import numpy as np
from fastapi import WebSocket, WebSocketDisconnect

log = logging.getLogger(__name__)


class SimulationBroadcaster:
    """Manages WebSocket clients and broadcasts LED frame data."""

    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._frame_number: int = 0
        self._lock = asyncio.Lock()

    @property
    def has_clients(self) -> bool:
        return len(self._clients) > 0

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            self._clients.add(ws)
        log.info("Simulation WS client connected (%d total)", len(self._clients))

    async def disconnect(self, ws: WebSocket) -> None:
        async with self._lock:
            self._clients.discard(ws)
        log.info("Simulation WS client disconnected (%d remaining)", len(self._clients))

    async def broadcast_frame(self, rgb: np.ndarray) -> None:
        """Broadcast an (N, 3) uint8 RGB array to all connected clients.

        The binary message format is:
          byte 0:    0x01 (frame type)
          bytes 1-4: frame number (uint32 LE)
          bytes 5+:  N*3 bytes of RGB data
        """
        if not self._clients:
            return

        rgb8 = (np.clip(rgb, 0.0, 1.0) * 255).astype(np.uint8) if rgb.dtype != np.uint8 else rgb

        header = struct.pack("<BI", 0x01, self._frame_number)
        payload = header + rgb8.tobytes()
        self._frame_number += 1

        # Send to all clients, removing any that have disconnected
        disconnected: list[WebSocket] = []
        for ws in list(self._clients):
            try:
                await ws.send_bytes(payload)
            except Exception:
                disconnected.append(ws)

        if disconnected:
            async with self._lock:
                for ws in disconnected:
                    self._clients.discard(ws)

    async def broadcast_mode(self, mode: str, animation_name: str = "") -> None:
        """Send a JSON mode-change message to all clients."""
        if not self._clients:
            return
        import json
        msg = json.dumps({"type": "mode", "mode": mode, "animation_name": animation_name})
        disconnected: list[WebSocket] = []
        for ws in list(self._clients):
            try:
                await ws.send_text(msg)
            except Exception:
                disconnected.append(ws)
        if disconnected:
            async with self._lock:
                for ws in disconnected:
                    self._clients.discard(ws)


# Singleton broadcaster
broadcaster = SimulationBroadcaster()


def load_led_positions_json(path: str) -> dict | None:
    """Load LED positions from CSV and return as a JSON-serialisable dict.

    Returns:
        {"num_leds": N, "led_indices": [...], "positions": [[x,y,z], ...]}
        or None if the file doesn't exist or can't be parsed.
    """
    try:
        import pandas as pd
        p = Path(path)
        if not p.is_file():
            return None
        df = pd.read_csv(p)
        required = {"x_mm", "y_mm", "z_mm"}
        if not required.issubset(df.columns):
            return None
        indices = df["led_index"].tolist() if "led_index" in df.columns else list(range(len(df)))
        positions = df[["x_mm", "y_mm", "z_mm"]].values.tolist()
        return {
            "num_leds": len(df),
            "led_indices": indices,
            "positions": positions,
        }
    except Exception as exc:
        log.warning("Failed to load LED positions from %s: %s", path, exc)
        return None
