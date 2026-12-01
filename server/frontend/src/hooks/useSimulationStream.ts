import { useCallback, useEffect, useRef, useState } from 'react';

export interface SimulationData {
  /** LED 3D positions (N×3 flat Float32Array: x,y,z,x,y,z,...) in Three.js coords (Y-up) */
  positions: Float32Array | null;
  /** LED colours (N×3 flat Float32Array: r,g,b,r,g,b,...) in [0,1] */
  colors: Float32Array | null;
  /** Number of LEDs */
  numLeds: number;
  /** Whether we're connected to the server */
  connected: boolean;
  /** Current mode from the server */
  mode: string;
  /** Current animation name (if mode is animate) */
  animationName: string;
  /** Increments each time colours are updated (use to trigger renders) */
  colorVersion: number;
}

/**
 * Hook that connects to the simulation WebSocket and provides
 * live LED position and colour data for the 3D viewer.
 */
export function useSimulationStream(): SimulationData {
  const [connected, setConnected] = useState(false);
  const [positions, setPositions] = useState<Float32Array | null>(null);
  const [numLeds, setNumLeds] = useState(0);
  const [mode, setMode] = useState('');
  const [animationName, setAnimationName] = useState('');
  const [colorVersion, setColorVersion] = useState(0);

  // Mutable ref for the colour buffer so we can update it without re-rendering
  // the entire component tree — only colorVersion changes trigger renders
  const colorsRef = useRef<Float32Array | null>(null);
  // LED index of each position row. The map is sparse (only located LEDs have
  // a row) while frames carry one colour per LED index, so row i takes its
  // colour from frame entry ledIndices[i].
  const ledIndicesRef = useRef<Int32Array | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const reconnectDelayRef = useRef(1000);

  const connect = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN || wsRef.current?.readyState === WebSocket.CONNECTING) {
      return;
    }

    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${window.location.host}/ws/simulation`;
    const ws = new WebSocket(wsUrl);
    ws.binaryType = 'arraybuffer';
    wsRef.current = ws;

    ws.onopen = () => {
      setConnected(true);
      reconnectDelayRef.current = 1000; // Reset backoff on successful connect
    };

    ws.onmessage = (event) => {
      if (typeof event.data === 'string') {
        // JSON message (init or mode)
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === 'init') {
            const n = msg.num_leds as number;
            setNumLeds(n);
            // Convert positions to Float32Array, swapping Y↔Z for Three.js (Y-up)
            // CSV: x_mm, y_mm, z_mm (Z-up) → Three.js: x, z_mm (up), -y_mm
            const pos = new Float32Array(n * 3);
            const rawPositions = msg.positions as number[][];
            for (let i = 0; i < n; i++) {
              const [x, y, z] = rawPositions[i];
              pos[i * 3] = x;
              pos[i * 3 + 1] = z;       // CSV Z → Three.js Y (up)
              pos[i * 3 + 2] = -y;      // CSV Y → Three.js -Z (into screen)
            }
            setPositions(pos);
            const rawIndices = msg.led_indices as number[] | undefined;
            const ledIndices = new Int32Array(n);
            for (let i = 0; i < n; i++) {
              ledIndices[i] = rawIndices?.[i] ?? i;
            }
            ledIndicesRef.current = ledIndices;
            // Initialise colour buffer to black
            colorsRef.current = new Float32Array(n * 3);
            setColorVersion((v) => v + 1);
          } else if (msg.type === 'mode') {
            setMode(msg.mode ?? '');
            setAnimationName(msg.animation_name ?? '');
          }
        } catch {
          // Ignore malformed JSON
        }
      } else {
        // Binary frame message
        const buf = new Uint8Array(event.data as ArrayBuffer);
        if (buf.length < 5 || buf[0] !== 0x01) return;
        // Skip header (1 byte type + 4 bytes frame number)
        const rgbData = buf.subarray(5);
        const ledIndices = ledIndicesRef.current;
        if (!ledIndices) return;
        const n = ledIndices.length;
        let colors = colorsRef.current;
        if (!colors || colors.length !== n * 3) {
          colors = new Float32Array(n * 3);
          colorsRef.current = colors;
        }
        // Frame is indexed by LED index: look up each row's LED, convert
        // uint8 → float [0, 1]. LEDs beyond the frame are shown black.
        for (let i = 0; i < n; i++) {
          const src = ledIndices[i] * 3;
          const inFrame = src + 2 < rgbData.length;
          colors[i * 3] = inFrame ? rgbData[src] / 255 : 0;
          colors[i * 3 + 1] = inFrame ? rgbData[src + 1] / 255 : 0;
          colors[i * 3 + 2] = inFrame ? rgbData[src + 2] / 255 : 0;
        }
        setColorVersion((v) => v + 1);
      }
    };

    ws.onclose = () => {
      setConnected(false);
      wsRef.current = null;
      // Reconnect with exponential backoff
      reconnectTimeoutRef.current = setTimeout(() => {
        reconnectDelayRef.current = Math.min(reconnectDelayRef.current * 1.5, 10000);
        connect();
      }, reconnectDelayRef.current);
    };

    ws.onerror = () => {
      // onclose will fire after onerror, which handles reconnection
    };
  }, []);

  useEffect(() => {
    connect();
    return () => {
      if (reconnectTimeoutRef.current) clearTimeout(reconnectTimeoutRef.current);
      if (wsRef.current) {
        wsRef.current.onclose = null; // Prevent reconnect on intentional close
        wsRef.current.close();
      }
    };
  }, [connect]);

  return {
    positions,
    colors: colorsRef.current,
    numLeds,
    connected,
    mode,
    animationName,
    colorVersion,
  };
}
