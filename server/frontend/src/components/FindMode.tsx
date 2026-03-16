import React, { useCallback, useEffect, useRef } from 'react';
import { Card, Form, Button as RBButton, InputGroup, ButtonGroup, ToggleButton } from 'react-bootstrap';

// Simplified Button type to avoid TS2590 ("union type too complex") with react-bootstrap polymorphic types
const Button = RBButton as React.FC<React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: string; size?: string; className?: string;
}>;
import type { FindSettings, Pattern } from '../types';
import { STRIPS } from '../types';
import ColorPicker from './ColorPicker';
import IntensitySlider from './IntensitySlider';

interface Props {
  settings: FindSettings;
  activeStrip: number;
  savedCount: number;
  onChange: (patch: Partial<FindSettings>) => void;
  onSaveCount: () => void;
  onSaveIntensity: () => void;
}

export default function FindMode({ settings, activeStrip, savedCount, onChange, onSaveCount, onSaveIntensity }: Props) {
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const countRef = useRef(settings.led_count);

  // Keep ref in sync with latest prop
  useEffect(() => {
    countRef.current = settings.led_count;
  }, [settings.led_count]);

  const clampCount = (v: number) => Math.max(0, Math.min(1000, v));

  const stopRepeat = useCallback(() => {
    if (intervalRef.current) {
      clearInterval(intervalRef.current);
      intervalRef.current = null;
    }
  }, []);

  // Clean up interval on unmount
  useEffect(() => {
    return () => {
      stopRepeat();
    };
  }, [stopRepeat]);

  // Cancel auto-repeat when the active strip changes (user pressed another control)
  useEffect(() => {
    stopRepeat();
  }, [activeStrip, stopRepeat]);

  // Global listeners: cancel auto-repeat whenever the user releases anywhere on the page.
  // This handles cases where the pointer/touch leaves the button before releasing.
  useEffect(() => {
    const cancel = () => stopRepeat();
    document.addEventListener('mouseup', cancel);
    document.addEventListener('touchend', cancel);
    document.addEventListener('touchcancel', cancel);
    // Also cancel if the window loses focus (e.g. user switches tabs while holding)
    window.addEventListener('blur', cancel);
    return () => {
      document.removeEventListener('mouseup', cancel);
      document.removeEventListener('touchend', cancel);
      document.removeEventListener('touchcancel', cancel);
      window.removeEventListener('blur', cancel);
    };
  }, [stopRepeat]);

  const startRepeat = useCallback(
    (delta: number) => {
      // Guard against double-fire (touch + mouse)
      if (intervalRef.current) return;
      // Apply once immediately
      const next = clampCount(countRef.current + delta);
      countRef.current = next;
      onChange({ led_count: next });
      // Then repeat on hold, always reading latest from ref
      intervalRef.current = setInterval(() => {
        const val = clampCount(countRef.current + delta);
        countRef.current = val;
        onChange({ led_count: val });
      }, 150);
    },
    [onChange],
  );

  return (
    <Card className="mb-3">
      <Card.Header className="fw-semibold">Find Mode</Card.Header>
      <Card.Body>
        {/* LED Count */}
        <Form.Group className="mb-3">
          <Form.Label className="fw-semibold">LED Count (0–1000)</Form.Label>
          <div className="d-flex align-items-center gap-1">
            <Button
              variant="outline-secondary"
              className="px-2 py-1 fs-5 flex-shrink-0"
              onMouseDown={() => startRepeat(-10)}
              onMouseUp={stopRepeat}
              onMouseLeave={stopRepeat}
              onTouchStart={(e) => { e.preventDefault(); startRepeat(-10); }}
              onTouchEnd={(e) => { e.preventDefault(); stopRepeat(); }}
              onTouchCancel={stopRepeat}
              onContextMenu={(e) => { e.preventDefault(); stopRepeat(); }}
            >
              ▼▼
            </Button>
            <Button
              variant="outline-secondary"
              className="px-2 py-1 fs-5 flex-shrink-0"
              onMouseDown={() => startRepeat(-1)}
              onMouseUp={stopRepeat}
              onMouseLeave={stopRepeat}
              onTouchStart={(e) => { e.preventDefault(); startRepeat(-1); }}
              onTouchEnd={(e) => { e.preventDefault(); stopRepeat(); }}
              onTouchCancel={stopRepeat}
              onContextMenu={(e) => { e.preventDefault(); stopRepeat(); }}
            >
              ▼
            </Button>
            <InputGroup className="flex-grow-1">
              <Form.Control
                type="number"
                min={0}
                max={1000}
                value={settings.led_count}
                onChange={(e) => onChange({ led_count: clampCount(Number(e.target.value)) })}
                className="text-center fs-4 fw-bold"
                style={{ color: settings.led_count === savedCount ? '#198754' : '#dc3545' }}
              />
            </InputGroup>
            <Button
              variant="outline-secondary"
              className="px-2 py-1 fs-5 flex-shrink-0"
              onMouseDown={() => startRepeat(1)}
              onMouseUp={stopRepeat}
              onMouseLeave={stopRepeat}
              onTouchStart={(e) => { e.preventDefault(); startRepeat(1); }}
              onTouchEnd={(e) => { e.preventDefault(); stopRepeat(); }}
              onTouchCancel={stopRepeat}
              onContextMenu={(e) => { e.preventDefault(); stopRepeat(); }}
            >
              ▲
            </Button>
            <Button
              variant="outline-secondary"
              className="px-2 py-1 fs-5 flex-shrink-0"
              onMouseDown={() => startRepeat(10)}
              onMouseUp={stopRepeat}
              onMouseLeave={stopRepeat}
              onTouchStart={(e) => { e.preventDefault(); startRepeat(10); }}
              onTouchEnd={(e) => { e.preventDefault(); stopRepeat(); }}
              onTouchCancel={stopRepeat}
              onContextMenu={(e) => { e.preventDefault(); stopRepeat(); }}
            >
              ▲▲
            </Button>
          </div>
          <Button
            variant="outline-success"
            size="sm"
            className="mt-2"
            onClick={onSaveCount}
          >
            {`Save ${settings.led_count} LEDs for ${STRIPS[activeStrip]?.label ?? `Strip ${activeStrip + 1}`}`}
          </Button>
        </Form.Group>

        {/* Pattern toggle */}
        <Form.Group className="mb-3">
          <Form.Label className="fw-semibold">Pattern</Form.Label>
          <div>
            <ButtonGroup>
              {(['solid', 'strobe'] as Pattern[]).map((p) => (
                <ToggleButton
                  key={p}
                  id={`pattern-${p}`}
                  type="radio"
                  variant={settings.pattern === p ? 'primary' : 'outline-primary'}
                  name="pattern"
                  value={p}
                  checked={settings.pattern === p}
                  onChange={() => onChange({ pattern: p })}
                  className="px-4 py-2 fs-5"
                >
                  {p.charAt(0).toUpperCase() + p.slice(1)}
                </ToggleButton>
              ))}
            </ButtonGroup>
          </div>
        </Form.Group>

        {/* Intensity */}
        <IntensitySlider
          intensity={settings.intensity}
          onChange={(v) => onChange({ intensity: v })}
        />
        <div className="mb-3">
          <Button variant="outline-primary" size="sm" onClick={onSaveIntensity}>
            Save Intensity
          </Button>
        </div>

        {/* Colour */}
        <ColorPicker
          color={settings.color}
          onChange={(c) => onChange({ color: c })}
        />
      </Card.Body>
    </Card>
  );
}
