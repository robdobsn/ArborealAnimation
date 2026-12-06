# LED Control Server

Web UI for controlling Art-Net LED strips driven by a Teensy 4.1.

## Quick Start

```bash
# Build the frontend (first time, or after UI changes)
cd frontend
npm install
npm run build
cd ..

# Run the server
uv run uvicorn ledcontrolserver.main:app --host 0.0.0.0 --port 8000
```

Open http://localhost:8000 in your browser, enter the Teensy IP address, and start controlling your LEDs.

The `--host 0.0.0.0` flag binds the server to all network interfaces, so any device on your local network can reach it at `http://<your-machine-ip>:8000`. To find your machine's IP, run `ipconfig` (Windows) or `ip addr` (Linux/macOS) and look for the address on your LAN adapter (e.g. `192.168.1.x`).

## Running unattended

`uv run ledcontrolserver --project tree --no-reload` starts the server without
auto-reload; `--port` (or `ARBOREALANIMATION_PORT`) changes the port. The server
remembers the controller address and resumes a running animation when it starts.

`Dockerfile`, `compose.yaml` and `rebuildAndRun.sh` here run it in Docker on the
home server: see [devdocs/deploy-benbecula-plan.md](../devdocs/deploy-benbecula-plan.md).

## Development

For frontend hot-reload development:

```bash
# Terminal 1: Start the Python backend
uv run uvicorn ledcontrolserver.main:app --host 0.0.0.0 --port 8000 --reload

# Terminal 2: Start the Vite dev server (proxies /api to :8000)
cd frontend
npm run dev
```

Then open the Vite dev server URL (usually http://localhost:5173).
