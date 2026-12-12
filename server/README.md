# LED Control Server

Web UI for controlling Art-Net LED strips driven by a Teensy 4.1.

## Quick Start

```bash
cd server
uv run ledcontrolserver
```

Open http://localhost:8000 in your browser. The first start builds the web UI
with npm, so it needs [Node.js](https://nodejs.org/) 20.19 or later; run with
`--build-ui` to rebuild it after changing the frontend.

Options: `--project <name>` picks the project (default `example`, from the root
`config.yaml`), `--projects-root <folder>` uses project folders kept elsewhere,
and `--port` (or `ARBOREALANIMATION_PORT`) changes the port.

The server listens on all network interfaces, so phones and tablets on your
network can reach it at `http://<your-machine-ip>:8000`. Use **Discover** in
the UI to find the controller, or type its IP address.

## Running unattended

`uv run ledcontrolserver --project my_tree --no-reload` starts the server without
auto-reload. The server remembers the controller address and resumes a running
animation when it starts.

`Dockerfile`, `compose.yaml` and `rebuildAndRun.sh` here run it in Docker on an
always-on machine, with the project folder mounted from outside the image. Edit
the volume path in `compose.yaml` to point at your project.

## Development

For frontend hot-reload development:

```bash
# Terminal 1: Start the Python backend (restarts when Python files change)
uv run ledcontrolserver

# Terminal 2: Start the Vite dev server (proxies /api to :8000)
cd frontend
npm run dev
```

Then open the Vite dev server URL (usually http://localhost:5173).
