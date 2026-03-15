# LED Control Server — Project Plan

## Overview

A Python web server (using `uv` project management) that serves a React/TypeScript single-page application for controlling WS2812 LED strips driven by a Teensy 4.1 via Art-Net (UDP port 6454).

The server communicates with the Teensy by sending Art-Net DMX packets over UDP, reusing the protocol logic from `scripts/artnet_test.py`.

---

## Hardware Context

| Item | Detail |
|------|--------|
| Controller | Teensy 4.1 with QNEthernet + OctoWS2811 |
| LED strips | 4 strips on pins 2, 14, 7, 8 |
| Max LEDs/strip | 1000 (firmware `ledsPerStrip = 1000`) |
| LED type | WS2812 (GRB, 800 kHz) |
| Protocol | Art-Net over UDP, port 6454 |
| LEDs/universe | 170 (512 DMX channels ÷ 3 RGB bytes) |
| Universes/strip | 6 (ceil(1000 / 170)) |
| Universe mapping | Strip 0 → universes 0–5, Strip 1 → 6–11, Strip 2 → 12–17, Strip 3 → 18–23 |
| Pixel format | RGB, 3 bytes per LED |

---

## Architecture

```
┌──────────────┐       HTTP        ┌──────────────────┐      Art-Net UDP     ┌────────────┐
│  Browser UI  │ ◄──────────────► │  Python Server    │ ──────────────────► │  Teensy 4.1 │
│  (React/TS)  │    REST API       │  (FastAPI + uv)   │    port 6454        │  OctoWS2811 │
└──────────────┘                   └──────────────────┘                      └────────────┘
```

### Backend — Python (FastAPI)

- **Framework**: FastAPI (with uvicorn)
- **Project management**: `uv`
- **Art-Net sender**: Ported from `ArtNetSender` class in `artnet_test.py`
- **Background loop**: A continuously-running asyncio task sends Art-Net packets at ~20 FPS to the Teensy, keeping LEDs refreshed and enabling strobe effects
- **Static file serving**: Serves the built Vite React app from a `static/` directory

### Frontend — React + TypeScript (Vite + Bootstrap)

- **Build tool**: Vite
- **UI framework**: React with TypeScript
- **CSS framework**: Bootstrap 5
- **Build output**: Compiled into `ledcontrolserver/static/` for the Python server to serve

---

## UI Layout

```
┌─────────────────────────────────────────────────────────────┐
│  LED Control Server                          [Teensy IP: ____] │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  ┌──────────────┐ ┌──────────────┐ ┌──────────────┐ ┌────────────────┐ │
│  │  STRIP 1     │ │  STRIP 2     │ │  STRIP 3     │ │  STRIP 4       │ │
│  │  (Pin 2)     │ │  (Pin 14)    │ │  (Pin 7)     │ │  (Pin 8)       │ │
│  └──────────────┘ └──────────────┘ └──────────────┘ └────────────────┘ │
│                                                             │
│  Mode: [ Find ▼ ]                                           │
│                                                             │
│  ┌─ Find Mode ────────────────────────────────────────────┐ │
│  │                                                         │ │
│  │  LED Count:  [ ▼ ]  [  500  ]  [ ▲ ]                   │ │
│  │                                                         │ │
│  │  Pattern:  ○ Solid   ○ Strobe                           │ │
│  │                                                         │ │
│  │  Intensity:  [========|====] 75%                        │ │
│  │                                                         │ │
│  │  Colour:                                                │ │
│  │  [Red] [Grn] [Blu] [Wht] [Yel] [Cyn] [Mag]  [🎨]     │ │
│  │                                                         │ │
│  └─────────────────────────────────────────────────────────┘ │
└─────────────────────────────────────────────────────────────┘
```

### Strip Selector
- Four large radio-button-style blocks arranged horizontally
- Labels: "Strip 1 (Pin 2)", "Strip 2 (Pin 14)", "Strip 3 (Pin 7)", "Strip 4 (Pin 8)"
- Active strip is visually highlighted (e.g. Bootstrap `btn-primary`)
- Default selection: Strip 1

### Mode Dropdown
- Dropdown selector at the top of the control area
- Modes (planned): **Find**, Test, Locate, Pattern
- Only Find is implemented initially; others show as disabled or placeholder

### Find Mode Controls
- **LED Count**: Numeric input (0–1000) with large **▲ / ▼** buttons (increment by 1; long-press or shift for ×10)
- **Pattern toggle**: Solid (all LEDs on constantly) or Strobe (fast on/off flashing, ~5–10 Hz)
- **Intensity slider**: 0–255 mapped to 0–100% display
- **Colour presets**: Large buttons for Red, Green, Blue, White, Yellow, Cyan, Magenta
- **Custom colour picker**: An HTML colour picker for arbitrary RGB values
- All LEDs from index 0 to the specified count display the same colour at the given intensity

### Teensy IP
- Text input in the header area
- Persisted in localStorage
- Validated on change; server begins sending to the new IP

---

## REST API Endpoints

### Configuration

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/api/status` | Current server state (active strip, mode, settings, Teensy IP, sending status) |
| `PUT` | `/api/config` | Update Teensy IP and global settings |

### Strip & Mode Control

| Method | Path | Description |
|--------|------|-------------|
| `PUT` | `/api/strip` | Select active strip (0–3) |
| `PUT` | `/api/mode` | Select mode (`find`, `test`, `locate`, `pattern`) |

### Find Mode

| Method | Path | Description |
|--------|------|-------------|
| `PUT` | `/api/find` | Update Find mode settings |
| `PUT` | `/api/stop` | Turn off all LEDs and stop sending |

#### `PUT /api/find` request body

```json
{
  "led_count": 500,
  "pattern": "solid",       // "solid" | "strobe"
  "intensity": 200,         // 0–255
  "color": [255, 0, 0]      // [R, G, B]
}
```

#### `GET /api/status` response body

```json
{
  "teensy_ip": "192.168.1.100",
  "active_strip": 0,
  "mode": "find",
  "sending": true,
  "find": {
    "led_count": 500,
    "pattern": "solid",
    "intensity": 200,
    "color": [255, 0, 0]
  }
}
```

---

## Background Art-Net Sender

The server runs an asyncio background task:

1. **Loop at ~20 FPS** (50 ms interval)
2. Based on current state (active strip, mode, settings), generate LED frame data
3. **Find mode logic**:
   - Build an array of `led_count` pixels, each set to `(R × intensity/255, G × intensity/255, B × intensity/255)`
   - If pattern is `strobe`: alternate between the colour and black every ~100–200 ms (~5–10 Hz)
   - All other LEDs on the strip (beyond `led_count`) are black
   - Only the selected strip receives data; other strips receive all-black
4. Convert pixel data to Art-Net DMX packets (170 LEDs/universe, 6 universes/strip)
5. Send via UDP to the configured Teensy IP

---

## Project Structure

```
ledcontrolserver/
├── pyproject.toml              # uv project config (FastAPI, uvicorn deps)
├── README.md
├── ledcontrolserver/
│   ├── __init__.py
│   ├── main.py                 # FastAPI app, startup, static file serving
│   ├── artnet.py               # ArtNetSender class (from artnet_test.py)
│   ├── state.py                # Shared state model (active strip, mode, find settings)
│   ├── sender.py               # Background asyncio task for continuous Art-Net sending
│   └── routes/
│       ├── __init__.py
│       ├── config.py            # /api/config, /api/status
│       ├── strip.py             # /api/strip
│       ├── mode.py              # /api/mode
│       └── find.py              # /api/find, /api/stop
├── frontend/
│   ├── package.json
│   ├── tsconfig.json
│   ├── vite.config.ts
│   ├── index.html
│   └── src/
│       ├── main.tsx
│       ├── App.tsx
│       ├── api.ts               # Fetch wrappers for REST endpoints
│       ├── types.ts             # TypeScript interfaces matching API models
│       └── components/
│           ├── StripSelector.tsx
│           ├── ModeSelector.tsx
│           ├── FindMode.tsx
│           ├── ColorPicker.tsx
│           └── IntensitySlider.tsx
└── static/                      # Built frontend output (git-ignored, generated by vite build)
```

---

## Implementation Plan

### Phase 1: Project Scaffolding
1. Create `ledcontrolserver/` directory with `uv` Python project (`pyproject.toml`)
2. Add dependencies: `fastapi`, `uvicorn`
3. Scaffold the frontend Vite + React + TS project in `ledcontrolserver/frontend/`
4. Add frontend dependencies: `react`, `react-dom`, `bootstrap`, `react-bootstrap`
5. Configure Vite to build into `ledcontrolserver/static/`

### Phase 2: Backend — Art-Net & State
6. Port `ArtNetSender` class to `ledcontrolserver/ledcontrolserver/artnet.py`
7. Create shared state model in `ledcontrolserver/ledcontrolserver/state.py`
8. Implement background sender loop in `ledcontrolserver/ledcontrolserver/sender.py`
9. Implement Find mode frame generation logic

### Phase 3: Backend — API Routes
10. Implement `/api/status` endpoint
11. Implement `/api/config` endpoint (Teensy IP)
12. Implement `/api/strip` endpoint
13. Implement `/api/mode` endpoint
14. Implement `/api/find` endpoint
15. Implement `/api/stop` endpoint
16. Set up static file serving for the built frontend

### Phase 4: Frontend — UI
17. Build the App shell layout (header with IP input, main content area)
18. Build `StripSelector` component (4 large radio button blocks)
19. Build `ModeSelector` component (dropdown)
20. Build `FindMode` component (LED count input with ▲/▼, pattern toggle, intensity slider, colour presets + picker)
21. Wire up API calls to backend
22. Add localStorage persistence for Teensy IP
23. Build frontend and verify serving from Python backend

### Phase 5: Testing & Polish
24. End-to-end test: UI → API → Art-Net → Teensy → LEDs
25. Verify strobe timing and visual appearance
26. Responsive layout tweaks for different screen sizes

---

## Key Decisions

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Teensy IP | Configurable in UI | DHCP may assign different IPs |
| Pattern toggle | Solid + Strobe | Simple toggle covers finding use case |
| Strip labels | "Strip N (Pin X)" | Maps directly to hardware for easy identification |
| LED count cap | 1000 | Matches firmware `ledsPerStrip` constant |
| Colour selection | Presets + custom picker | Fast access to common colours, flexibility for any RGB |
| Send loop | Continuous ~20 FPS | Required for strobe; keeps LEDs refreshed |
| Backend framework | FastAPI | Async-native, good for background tasks + REST API |
| Frontend framework | React + TS + Vite + Bootstrap | Modern, fast build, good component model |

---

## Future Modes (Planned)

| Mode | Purpose |
|------|---------|
| **Find** | Determine LED strip lengths by lighting LEDs 0–N *(implemented first)* |
| **Test** | Sequential colour test to verify all LEDs work and show correct colours |
| **Locate** | Special sequence for 3D LED position mapping using cameras at four polar locations |
| **Pattern** | Display arbitrary patterns defined in Python, extensible over time |
