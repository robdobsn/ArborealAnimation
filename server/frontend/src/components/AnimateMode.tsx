import { useEffect, useState } from 'react';
import { Card, Form, Spinner } from 'react-bootstrap';
import type { AnimateSettings, ParamDef } from '../types';
import * as api from '../api';

interface Props {
  settings: AnimateSettings;
  onChange: (patch: Partial<AnimateSettings>) => void;
}

/* ------------------------------------------------------------------ */
/* Helpers                                                            */
/* ------------------------------------------------------------------ */

function rgbToHex([r, g, b]: [number, number, number]): string {
  return '#' + [r, g, b].map((v) => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, '0')).join('');
}

function hexToRgb(hex: string): [number, number, number] {
  const m = hex.match(/^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i);
  if (!m) return [255, 255, 255];
  return [parseInt(m[1], 16), parseInt(m[2], 16), parseInt(m[3], 16)];
}

/* ------------------------------------------------------------------ */
/* Component                                                          */
/* ------------------------------------------------------------------ */

export default function AnimateMode({ settings, onChange }: Props) {
  const [animations, setAnimations] = useState<string[]>([]);
  const [paramDefs, setParamDefs] = useState<ParamDef[]>([]);
  const [loading, setLoading] = useState(true);

  // Fetch available animation names once on mount
  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const names = await api.getAnimations();
        if (active) setAnimations(names);
      } catch {
        /* ignore */
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => { active = false; };
  }, []);

  // Fetch param definitions whenever the animation changes
  useEffect(() => {
    if (!settings.animation_name) return;
    let active = true;
    (async () => {
      try {
        const defs = await api.getAnimationParamDefs(settings.animation_name);
        if (active) setParamDefs(defs);
      } catch {
        if (active) setParamDefs([]);
      }
    })();
    return () => { active = false; };
  }, [settings.animation_name]);

  const formatLabel = (name: string) =>
    name
      .split('_')
      .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
      .join(' ');

  /* ---- Per-animation param helpers ---- */

  const currentParams: Record<string, any> =
    settings.animation_params?.[settings.animation_name] ?? {};

  const getParamValue = (def: ParamDef): any => {
    const v = currentParams[def.name];
    return v !== undefined ? v : def.default;
  };

  const handleParamChange = (name: string, value: any) => {
    const updated = { ...currentParams, [name]: value };
    onChange({
      animation_params: {
        ...(settings.animation_params ?? {}),
        [settings.animation_name]: updated,
      },
    });
  };

  /* ---- Render a single parameter control ---- */

  const renderParam = (def: ParamDef) => {
    if (def.param_type === 'color') {
      const color = getParamValue(def) as [number, number, number];
      return (
        <Form.Group key={def.name} className="mb-3">
          <Form.Label className="fw-semibold">{def.label}</Form.Label>
          <div className="d-flex align-items-center gap-2">
            <Form.Control
              type="color"
              value={rgbToHex(color)}
              onChange={(e) => handleParamChange(def.name, hexToRgb(e.target.value))}
              title={def.description || def.label}
              style={{ width: 50, height: 38, padding: 2, cursor: 'pointer' }}
            />
            <span className="text-muted" style={{ fontSize: '0.85rem' }}>
              RGB({color[0]}, {color[1]}, {color[2]})
            </span>
          </div>
          {def.description && (
            <Form.Text className="text-muted">{def.description}</Form.Text>
          )}
        </Form.Group>
      );
    }

    // float or int slider
    const val = Number(getParamValue(def));
    const min = def.min_val ?? 0;
    const max = def.max_val ?? 100;
    const step = def.step ?? (def.param_type === 'int' ? 1 : 0.1);
    const displayVal = def.param_type === 'int' ? Math.round(val) : val.toFixed(2);

    return (
      <Form.Group key={def.name} className="mb-3">
        <Form.Label className="fw-semibold">
          {def.label}: {displayVal}
        </Form.Label>
        <Form.Range
          min={min}
          max={max}
          step={step}
          value={val}
          onChange={(e) => {
            const parsed = def.param_type === 'int'
              ? Math.round(Number(e.target.value))
              : parseFloat(e.target.value);
            handleParamChange(def.name, parsed);
          }}
        />
        <div className="d-flex justify-content-between text-muted" style={{ fontSize: '0.8rem' }}>
          <span>{min}</span>
          {def.description && <span>{def.description}</span>}
          <span>{max}</span>
        </div>
      </Form.Group>
    );
  };

  /* ---- Main render ---- */

  return (
    <Card className="mb-3">
      <Card.Header className="fw-semibold">Animate Mode</Card.Header>
      <Card.Body>
        {/* Animation selector */}
        <Form.Group className="mb-3">
          <Form.Label className="fw-semibold">Animation Pattern</Form.Label>
          {loading ? (
            <div className="d-flex align-items-center gap-2">
              <Spinner animation="border" size="sm" />
              <span className="text-muted">Loading animations…</span>
            </div>
          ) : (
            <Form.Select
              value={settings.animation_name}
              onChange={(e) => onChange({ animation_name: e.target.value })}
              className="fs-5"
            >
              {animations.map((name) => (
                <option key={name} value={name}>
                  {formatLabel(name)}
                </option>
              ))}
            </Form.Select>
          )}
        </Form.Group>

        {/* Max Intensity */}
        <Form.Group className="mb-3">
          <Form.Label className="fw-semibold">
            Max Intensity: {Math.round((settings.max_intensity ?? 1) * 100)}%
          </Form.Label>
          <Form.Range
            min={0}
            max={1}
            step={0.01}
            value={settings.max_intensity ?? 1}
            onChange={(e) => onChange({ max_intensity: parseFloat(e.target.value) })}
          />
          <div className="d-flex justify-content-between text-muted" style={{ fontSize: '0.8rem' }}>
            <span>0%</span>
            <span>50%</span>
            <span>100%</span>
          </div>
        </Form.Group>

        {/* Dynamic per-animation parameters */}
        {paramDefs.length > 0 && (
          <>
            <hr />
            <h6 className="fw-semibold mb-3">
              {formatLabel(settings.animation_name)} Parameters
            </h6>
            {paramDefs.map(renderParam)}
          </>
        )}

        <hr />

        {/* Animation speed */}
        <Form.Group className="mb-3">
          <Form.Label className="fw-semibold">
            Speed: {settings.speed_factor.toFixed(1)}×
          </Form.Label>
          <Form.Range
            min={0.1}
            max={5.0}
            step={0.1}
            value={settings.speed_factor}
            onChange={(e) => onChange({ speed_factor: parseFloat(e.target.value) })}
          />
          <div className="d-flex justify-content-between text-muted" style={{ fontSize: '0.8rem' }}>
            <span>0.1× (slow)</span>
            <span>1× (normal)</span>
            <span>5× (fast)</span>
          </div>
        </Form.Group>

        {/* LED positions file */}
        <Form.Group className="mb-3">
          <Form.Label className="fw-semibold">LED Positions CSV Path</Form.Label>
          <Form.Control
            type="text"
            placeholder="/path/to/led_positions.csv"
            value={settings.led_positions_path}
            onChange={(e) => onChange({ led_positions_path: e.target.value })}
          />
          <Form.Text className="text-muted">
            Absolute path to a CSV with x_mm, y_mm, z_mm columns.
          </Form.Text>
        </Form.Group>

        {/* Per-strip LED counts */}
        <Form.Group className="mb-3">
          <Form.Label className="fw-semibold">Strip LED Counts</Form.Label>
          <div className="d-flex gap-2">
            {settings.strip_counts.map((count, i) => (
              <Form.Control
                key={i}
                type="number"
                min={0}
                max={1000}
                value={count}
                onChange={(e) => {
                  const counts = [...settings.strip_counts] as [number, number, number, number];
                  counts[i] = Math.max(0, Math.min(1000, Number(e.target.value)));
                  onChange({ strip_counts: counts });
                }}
                className="text-center"
                style={{ maxWidth: 90 }}
              />
            ))}
          </div>
          <Form.Text className="text-muted">
            Number of LEDs on each Art-Net strip (4 strips).
          </Form.Text>
        </Form.Group>
      </Card.Body>
    </Card>
  );
}
