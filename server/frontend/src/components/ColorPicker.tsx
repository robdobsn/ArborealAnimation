import { Form, Row, Col } from 'react-bootstrap';
import type { ColorPreset } from '../types';
import { COLOR_PRESETS } from '../types';

interface Props {
  color: [number, number, number];
  onChange: (color: [number, number, number]) => void;
}

function rgbToHex([r, g, b]: [number, number, number]): string {
  return '#' + [r, g, b].map((v) => v.toString(16).padStart(2, '0')).join('');
}

function hexToRgb(hex: string): [number, number, number] {
  const m = hex.match(/^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i);
  if (!m) return [255, 0, 0];
  return [parseInt(m[1], 16), parseInt(m[2], 16), parseInt(m[3], 16)];
}

function isSelected(current: [number, number, number], preset: ColorPreset): boolean {
  return current[0] === preset.color[0] && current[1] === preset.color[1] && current[2] === preset.color[2];
}

export default function ColorPicker({ color, onChange }: Props) {
  return (
    <Form.Group className="mb-3">
      <Form.Label className="fw-semibold">Colour</Form.Label>
      <Row className="g-2 mb-2">
        {COLOR_PRESETS.map((p) => (
          <Col key={p.name} xs="auto">
            <button
              type="button"
              className={`btn btn-lg ${isSelected(color, p) ? 'border-3 border-dark shadow' : 'border'}`}
              style={{
                backgroundColor: p.css,
                color: p.name === 'White' || p.name === 'Yellow' || p.name === 'Cyan' ? '#000' : '#fff',
                minWidth: 60,
                fontWeight: isSelected(color, p) ? 700 : 400,
              }}
              onClick={() => onChange(p.color)}
              title={p.name}
            >
              {p.name}
            </button>
          </Col>
        ))}
        <Col xs="auto" className="d-flex align-items-center">
          <Form.Control
            type="color"
            value={rgbToHex(color)}
            onChange={(e) => onChange(hexToRgb(e.target.value))}
            title="Custom colour"
            style={{ width: 50, height: 46, padding: 2, cursor: 'pointer' }}
          />
        </Col>
      </Row>
    </Form.Group>
  );
}
