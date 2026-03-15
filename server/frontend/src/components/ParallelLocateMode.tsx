import { Card, Form, Row, Col, InputGroup } from 'react-bootstrap';
import type { ParallelLocateSettings } from '../types';
import { STRIPS } from '../types';
import ColorPicker from './ColorPicker';

interface Props {
  settings: ParallelLocateSettings;
  onChange: (patch: Partial<ParallelLocateSettings>) => void;
}

export default function ParallelLocateMode({ settings, onChange }: Props) {
  const totalLeds = settings.strip_led_counts.reduce((a, b) => a + b, 0);
  const numBits = totalLeds > 1 ? Math.ceil(Math.log2(totalLeds)) : 1;
  const numInverted = Math.min(7, numBits);
  const totalSteps = numBits + numInverted + 10;
  const cycleDurationS = ((totalSteps * settings.hold_time_ms) / 1000).toFixed(1);

  const handleStripCount = (index: number, value: number) => {
    const counts = [...settings.strip_led_counts] as [number, number, number, number];
    counts[index] = Math.max(0, Math.min(1000, value));
    onChange({ strip_led_counts: counts });
  };

  return (
    <Card className="mb-3">
      <Card.Header className="fw-semibold">Parallel Locate Mode</Card.Header>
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

        {/* Hold time slider */}
        <Form.Group className="mb-3">
          <Form.Label className="fw-semibold">
            Hold Time: {settings.hold_time_ms}ms per step
          </Form.Label>
          <Form.Range
            min={50}
            max={1000}
            step={10}
            value={settings.hold_time_ms}
            onChange={(e) => onChange({ hold_time_ms: Number(e.target.value) })}
          />
          <div className="d-flex justify-content-between">
            <Form.Text>50ms (fast / high-fps camera)</Form.Text>
            <Form.Text>1000ms (slow / low-fps camera)</Form.Text>
          </div>
        </Form.Group>

        {/* Intensity slider */}
        <Form.Group className="mb-3">
          <Form.Label className="fw-semibold">
            LED Intensity: {Math.round((settings.intensity / 255) * 100)}%
          </Form.Label>
          <Form.Range
            min={1}
            max={255}
            step={1}
            value={settings.intensity}
            onChange={(e) => onChange({ intensity: Number(e.target.value) })}
          />
          <div className="d-flex justify-content-between">
            <Form.Text>1% (dim)</Form.Text>
            <Form.Text>100% (full)</Form.Text>
          </div>
        </Form.Group>

        {/* Colour */}
        <ColorPicker
          color={settings.color}
          onChange={(c) => onChange({ color: c })}
        />

        {/* Summary info */}
        <div className="text-muted small">
          Total LEDs: {totalLeds} &bull; Encoding bits: {numBits} &bull;{' '}
          Inverted bits: {numInverted} &bull; Steps/cycle: {totalSteps} &bull;{' '}
          Cycle duration: {cycleDurationS}s
        </div>
        <div className="text-muted small mt-1">
          Binary-coded parallel identification — all LEDs encode simultaneously.
          Each LED flashes its index in binary, followed by inverted redundancy bits
          and a parity check.
        </div>
      </Card.Body>
    </Card>
  );
}
