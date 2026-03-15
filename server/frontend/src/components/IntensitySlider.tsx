import { Form } from 'react-bootstrap';

interface Props {
  intensity: number;
  onChange: (value: number) => void;
}

export default function IntensitySlider({ intensity, onChange }: Props) {
  const pct = Math.round((intensity / 255) * 100);
  return (
    <Form.Group className="mb-3">
      <Form.Label className="fw-semibold">
        Intensity: {pct}% <small className="text-muted">({intensity}/255)</small>
      </Form.Label>
      <Form.Range
        min={0}
        max={255}
        value={intensity}
        onChange={(e) => onChange(Number(e.target.value))}
      />
    </Form.Group>
  );
}
