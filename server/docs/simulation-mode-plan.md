# Web UI Simulation Mode — Development Plan

## Goal

Add a 3D simulation view to the web UI that renders the LED point cloud in real time, showing each LED in its current colour. This works **alongside** the existing Art-Net output — the server continues sending packets to hardware as before, but now also streams frame data to the browser for live 3D visualisation.

The simulation mode should also work **without hardware** — if no Teensy is configured, the user can still preview animations purely in the browser.

---

## Current Architecture (relevant parts)

```
Browser (React)                Server (FastAPI)                  Teensy
─────────────────              ─────────────────                 ──────
Polls GET /api/status          ArtNetSenderLoop @ 10 FPS         Receives Art-Net UDP
every 2s for state             AnimateMode.generate_frame()       on port 6454
                               → {universe: dmx_bytes}
PUT /api/animate               Sends via UDP
to select animation            ArtSync after each batch
```

**Key facts:**
- `ArtNetSenderLoop` already runs at ~10 FPS, dispatching to mode-specific `generate_frame()` calls
- `AnimateMode` loads `led_positions.csv`, creates an `Animation` instance, calls `animation.update(elapsed, dt)` → `(N, 3)` float RGB array, then packs into Art-Net universes
- The `patterns/` package is shared between server and desktop simulator
- No WebSocket exists yet — frontend polls REST only
- LED positions are available via `project.led_positions_path()` → `output/led_positions.csv`

---

## Design

### Data Flow

```
ArtNetSenderLoop (10 FPS)
│
├─► generate_frame() → {universe: dmx_bytes} → UDP to Teensy (existing)
│
└─► broadcast_frame() → WebSocket → Browser
    Send: LED positions (once on connect)
    Send: RGB values per frame (binary, ~10 FPS)
    
Browser
├─► Three.js scene with point cloud
├─► Orbit controls for camera rotation/zoom
└─► Receives binary RGB updates, applies to point materials
```

### Why WebSocket (not REST polling)

At 10 FPS with potentially 4000 LEDs × 3 bytes = 12 KB/frame, REST polling at 2s intervals is far too slow. A WebSocket provides:
- Low-latency push of frame data (sub-100ms)
- No polling overhead
- Clean connect/disconnect lifecycle for the 3D viewer
- Binary message support for efficient RGB transfer

---

## Implementation Plan

### Phase 1: WebSocket Frame Broadcast

**Backend changes** (`server/src/ledcontrolserver/`)

1. **New file: `websocket.py`** — WebSocket connection manager
   - Maintain a set of connected clients
   - `broadcast(data: bytes)` sends to all connected clients
   - Handle connect/disconnect gracefully (client navigating away, network drop)

2. **New WebSocket endpoint in `main.py`**
   - `GET /ws/simulation` — upgrades to WebSocket
   - On connect: send a JSON init message with LED positions `{type: "init", positions: [[x,y,z], ...], led_indices: [0, 1, 2, ...]}`
   - Then stream binary frames at the sender loop rate

3. **Modify `sender.py`** — after `generate_frame()` produces the RGB data, also broadcast it to WebSocket clients
   - The `AnimateMode` already has the raw `(N, 3)` float RGB array before it's packed into universes — capture this
   - For other modes (find, locate, clear): reconstruct per-LED RGB from the universe/DMX data, or compute it directly
   - Binary message format: `N × 3` bytes (uint8 RGB per LED) — compact and fast to apply in the browser

4. **New REST endpoint: `GET /api/led-positions`**
   - Return the 3D positions as JSON: `{positions: [[x, y, z], ...], led_indices: [0, 1, ...]}`
   - Used as fallback if the WebSocket init message is missed, and for initial scene setup
   - Source: `project.led_positions_path()` → parse CSV

**Key design decisions:**
- Broadcast raw per-LED RGB (not per-universe DMX) — simpler for the 3D renderer, no universe-mapping logic in the browser
- Use uint8 (0–255) for wire format — matches what LEDs actually show, minimal bandwidth
- Send positions once on connect rather than every frame — they don't change at runtime
- If no LED positions file exists, the endpoint returns an empty array and the 3D view shows an appropriate message

### Phase 2: Three.js 3D Viewer Component

**Frontend changes** (`server/frontend/src/`)

1. **New dependency: `three` + `@react-three/fiber` + `@react-three/drei`**
   - `@react-three/fiber` — React renderer for Three.js (declarative, integrates with React lifecycle)
   - `@react-three/drei` — provides `OrbitControls`, `PerspectiveCamera`, and other utilities
   - These are well-maintained, widely-used packages

2. **New component: `SimulationView.tsx`**
   - Full-width/height Three.js canvas
   - `OrbitControls` for mouse drag rotation, scroll zoom, right-drag pan
   - Ground plane grid for spatial reference
   - Axis helper (X red, Y green, Z blue) for orientation

3. **LED point cloud rendering**
   - Use a single `THREE.Points` geometry with `THREE.BufferGeometry`
   - Position attribute: set once from LED positions (Float32Array)
   - Colour attribute: updated every frame from WebSocket data (Uint8Array → Float32Array)
   - Custom `THREE.ShaderMaterial` or `THREE.PointsMaterial` with `vertexColors: true`
   - Point size adjustable via UI slider (different viewing distances need different sizes)
   - Additive blending for a glow effect that mimics real LED appearance

4. **WebSocket client hook: `useSimulationStream.ts`**
   - Custom React hook managing the WebSocket connection
   - Connects to `ws://<host>/ws/simulation`
   - Parses init message → sets position buffer
   - Parses binary frames → updates colour buffer
   - Returns `{positions, colors, connected, fps}` for the component to consume
   - Auto-reconnect on disconnect (exponential backoff)

5. **Integration into `App.tsx`**
   - Add a "Simulation" toggle/tab alongside existing mode controls
   - When enabled, render `SimulationView` in a panel (resizable or full-screen toggle)
   - The simulation view is **independent of the mode selector** — it shows whatever the LEDs are currently doing (find mode, animation, locate pattern, etc.)

### Phase 3: Visual Polish

1. **LED glow effect**
   - Custom fragment shader: bright centre fading to transparent edge (Gaussian falloff)
   - Intensity-dependent size: brighter LEDs appear slightly larger
   - Optional bloom post-processing pass (`@react-three/postprocessing` `Bloom` effect)

2. **Background and environment**
   - Dark background (matches real nighttime viewing)
   - Optional ground plane at Z=0
   - Optional wireframe tree outline if a mesh is available (future)

3. **Overlays and info**
   - Current animation name and FPS in a HUD overlay
   - LED count display
   - Hover/click on LED to show index, position, current colour
   - Hotkey to reset camera to default position

4. **Performance optimisation**
   - Use `THREE.InstancedBufferAttribute` for colours — avoids geometry re-upload
   - Minimise GC: pre-allocate typed arrays, reuse buffers
   - Skip rendering if no new frame received (requestAnimationFrame with dirty flag)
   - For very large installations (>10K LEDs), consider using instanced meshes instead of points for better visual quality

---

## Wire Protocol Detail

### WebSocket Init Message (JSON, text)

Sent once when a client connects:

```json
{
  "type": "init",
  "num_leds": 500,
  "led_indices": [0, 1, 2, 3, ...],
  "positions": [[243.6, -525.2, 881.7], [210.1, -498.3, 905.2], ...]
}
```

`led_indices` maps array position to actual LED index (which may have gaps). `positions` are in mm, matching the CSV coordinate system (Z-up).

### WebSocket Frame Message (binary)

Sent at ~10 FPS:

```
Byte 0:    Message type = 0x01 (frame)
Bytes 1-4: Frame number (uint32, little-endian)
Bytes 5+:  N × 3 bytes: R, G, B for each LED (uint8, same order as init positions)
```

Total size per frame: 5 + N×3 bytes. For 500 LEDs = 1505 bytes. For 4000 LEDs = 12005 bytes. Well within WebSocket capacity at 10 FPS.

### WebSocket Mode Message (JSON, text)

Sent when the server mode or animation changes, so the viewer can display status:

```json
{
  "type": "mode",
  "mode": "animate",
  "animation_name": "rain_fall"
}
```

---

## File Changes Summary

### New Files

| File | Purpose |
|------|---------|
| `server/src/ledcontrolserver/websocket.py` | WebSocket connection manager + broadcast |
| `server/frontend/src/components/SimulationView.tsx` | Three.js 3D viewer component |
| `server/frontend/src/hooks/useSimulationStream.ts` | WebSocket client hook for frame data |

### Modified Files

| File | Changes |
|------|---------|
| `server/src/ledcontrolserver/main.py` | Add `/ws/simulation` endpoint, add `/api/led-positions` route |
| `server/src/ledcontrolserver/sender.py` | After generating frame, broadcast RGB to WebSocket clients |
| `server/src/ledcontrolserver/modes/base.py` | Add optional `get_led_rgb()` method returning raw per-LED colours |
| `server/src/ledcontrolserver/modes/animate.py` | Expose the `(N, 3)` RGB array before universe packing |
| `server/frontend/package.json` | Add `three`, `@react-three/fiber`, `@react-three/drei`, `@types/three` |
| `server/frontend/src/App.tsx` | Add simulation toggle and `SimulationView` panel |
| `server/frontend/src/types.ts` | Add simulation-related types |

---

## Extracting Per-LED RGB from Non-Animation Modes

The 3D viewer should show the current LED state regardless of which mode is active. Each mode currently returns `{universe: dmx_bytes}` — to broadcast per-LED RGB, each mode needs a way to provide a flat colour array:

| Mode | Strategy |
|------|----------|
| **animate** | Already has `(N, 3)` float array — convert to uint8 |
| **find** | Single LED lit: build array with one non-zero entry at the target index |
| **parallel_locate** | Binary pattern: reconstruct from the step being displayed |
| **sequential_locate** | Same as find — one LED at a time |
| **clear** | All zeros — trivial |

**Approach:** Add an optional `get_led_colors(num_leds) → np.ndarray` method to `PatternMode` base class. The sender loop calls this after `generate_frame()` and broadcasts the result. Modes that don't override it get a fallback that reconstructs from the universe data.

---

## Coordinate System

The LED positions CSV uses:
- **X, Y** — horizontal plane (mm)
- **Z** — vertical height (mm), Z-up

Three.js uses Y-up by default. Two options:

**Option A (recommended):** Swap Y↔Z when loading positions into Three.js, so the Three.js scene uses its native Y-up convention. OrbitControls and camera defaults then work naturally.

**Option B:** Configure Three.js camera with Z-up. More complex, breaks OrbitControls defaults.

Go with **Option A** — transform on load: `three_pos = [csv_x, csv_z, -csv_y]`.

---

## Development Sequence

| Step | Description | Estimate |
|------|-------------|----------|
| 1 | Add `/api/led-positions` REST endpoint | Small |
| 2 | Add WebSocket endpoint + connection manager | Medium |
| 3 | Wire sender loop to broadcast RGB frames | Medium |
| 4 | Install Three.js packages in frontend | Small |
| 5 | Build `useSimulationStream` hook | Medium |
| 6 | Build `SimulationView` with point cloud + OrbitControls | Medium |
| 7 | Integrate into App.tsx with toggle | Small |
| 8 | Add `get_led_colors()` to all modes | Medium |
| 9 | Visual polish (glow shader, bloom, hover info) | Medium |
| 10 | Performance testing with large LED counts | Small |

Steps 1–7 form a minimal viable simulation view. Steps 8–10 are refinements.

---

## Open Questions

1. **~~Split view vs full screen?~~** — Resolved: a **toggle** between "Controls" and "3D View" tabs at the top of the page. The 3D view fills the available viewport height below the navbar. This avoids scroll/touch conflicts with OrbitControls on mobile.

2. **Frame rate** — The sender loop runs at 10 FPS. Is this enough for smooth 3D viewing? The Three.js render loop can run at 60 FPS independently (camera rotation stays smooth); only LED colour updates are at 10 FPS. This should feel fine.

3. **Mobile support** — Three.js + OrbitControls work on mobile with touch gestures. Worth testing but not a blocker.

4. **Recording/screenshot** — Should the 3D view support capturing a screenshot or short video clip of the animation? Nice-to-have for sharing.

5. **Multiple simultaneous viewers** — The WebSocket broadcast supports any number of connected clients. No additional work needed.

---

## Implementation Status

**Implemented (Phase 1 + Phase 2):**
- WebSocket connection manager (`websocket.py`) with binary frame broadcast
- `/ws/simulation` endpoint with init message + live frame streaming
- `/api/led-positions` REST endpoint
- `get_led_colors()` method on all pattern modes (base class reconstructs from universe data; AnimateMode returns direct RGB)
- Sender loop wired to broadcast RGB after every frame
- Mode change notifications via WebSocket
- `useSimulationStream` React hook with auto-reconnect
- `SimulationView` Three.js component with point cloud, OrbitControls, grid, axes, HUD badges
- Controls/3D View toggle integrated into `App.tsx`
- Vite dev proxy configured for WebSocket
- Coordinate transform (CSV Z-up → Three.js Y-up) applied on load

**Not yet implemented (Phase 3 — visual polish):**
- LED glow shader (Gaussian falloff fragment shader)
- Bloom post-processing
- Hover/click LED inspection
- Point size slider in UI
- Camera reset hotkey
- Performance testing with >4000 LEDs
