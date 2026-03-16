import React from 'react';
import { Card, Form, Row, Col, InputGroup, Button as RBButton } from 'react-bootstrap';

// Simplified Button type to avoid TS2590 (\"union type too complex\") with react-bootstrap polymorphic types
const Button = RBButton as React.FC<React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: string; size?: string; className?: string;
}>;
import type { SimpleLocateSettings } from '../types';
import { STRIPS } from '../types';

interface Props {
  settings: SimpleLocateSettings;
  onChange: (patch: Partial<SimpleLocateSettings>) => void;
  onSaveIntensities: () => void;
}

export default function SimpleLocateMode({ settings, onChange, onSaveIntensities }: Props) {
  const totalLeds = settings.strip_led_counts.reduce((a, b) => a + b, 0);
  const numChunks = Math.ceil(totalLeds / 10);
  const syncPeriods = 6;
  const periodsPerChunk = 12; // 10 LED + ON + OFF
  const totalPeriods = syncPeriods + numChunks * periodsPerChunk;
  const durationS = ((totalPeriods * settings.period_ms) / 1000).toFixed(1);

  const handleStripCount = (index: number, value: number) => {
    const counts = [...settings.strip_led_counts] as [number, number, number, number];
    counts[index] = Math.max(0, Math.min(1000, value));
    onChange({ strip_led_counts: counts });
  };

  return (
    <Card className="mb-3">
      <Card.Header className="fw-semibold">Sequential Locate Mode</Card.Header>
      <Card.Body>
        {/* Per-strip LED counts */}
        <Form.Label className="fw-semibold">LED Count per Strip</Form.Label>
        <Row className="mb-3 g-2">
          {STRIPS.map((s, i) => (
            <Col key={s.index} xs={6} md={3}>
              <InputGroup size="sm">
                <InputGroup.Text>{s.label}</InputGroup.Text>
                <Form.Control
                  type="number"
                  min={0}
                  max={1000}
                  value={settings.strip_led_counts[i]}
                  onChange={(e) => handleStripCount(i, Number(e.target.value))}
                  className="text-center"
                />
              </InputGroup>
              <Form.Text className="text-muted">Pin {s.pin}</Form.Text>
            </Col>
          ))}
        </Row>

        {/* Base period slider */}
        <Form.Group className="mb-3">
          <Form.Label className="fw-semibold">
            Base Period: {settings.period_ms}ms
          </Form.Label>
          <Form.Range
            min={50}
            max={1000}
            step={10}
            value={settings.period_ms}
            onChange={(e) => onChange({ period_ms: Number(e.target.value) })}
          />
          <div className="d-flex justify-content-between">
            <Form.Text>50ms (fast)</Form.Text>
            <Form.Text>1000ms (slow)</Form.Text>
          </div>
        </Form.Group>

        {/* Sync pulse intensity slider */}
        <Form.Group className="mb-3">
          <Form.Label className="fw-semibold">
            Sync Pulse Intensity: {Math.round((settings.sync_intensity / 255) * 100)}%
          </Form.Label>
          <Form.Range
            min={0}
            max={255}
            step={1}
            value={settings.sync_intensity}
            onChange={(e) => onChange({ sync_intensity: Number(e.target.value) })}
          />
          <div className="d-flex justify-content-between">
            <Form.Text>0% (off)</Form.Text>
            <Form.Text>100% (max)</Form.Text>
          </div>
        </Form.Group>

        {/* Individual LED intensity slider */}
        <Form.Group className="mb-3">
          <Form.Label className="fw-semibold">
            Individual LED Intensity: {Math.round((settings.led_intensity / 255) * 100)}%
          </Form.Label>
          <Form.Range
            min={0}
            max={255}
            step={1}
            value={settings.led_intensity}
            onChange={(e) => onChange({ led_intensity: Number(e.target.value) })}
          />
          <div className="d-flex justify-content-between">
            <Form.Text>0% (off)</Form.Text>
            <Form.Text>100% (max)</Form.Text>
          </div>
        </Form.Group>

        {/* Save intensities button */}
        <div className="mb-3">
          <Button variant="outline-primary" size="sm" onClick={onSaveIntensities}>
            Save Intensities
          </Button>
        </div>

        {/* Summary info */}
        <div className="text-muted small">
          Total LEDs: {totalLeds} &bull; Chunks: {numChunks} &bull;{' '}
          Sequence duration: {durationS}s ({totalPeriods} periods)
        </div>
      </Card.Body>
    </Card>
  );
}
