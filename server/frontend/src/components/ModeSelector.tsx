import { Form } from 'react-bootstrap';
import type { Mode } from '../types';

const MODE_OPTIONS: { value: Mode; label: string; disabled: boolean }[] = [
  { value: 'find', label: 'Find', disabled: false },
  { value: 'simple_locate', label: 'Sequential Locate', disabled: false },
  { value: 'parallel_locate', label: 'Parallel Locate', disabled: false },
  { value: 'animate', label: 'Animate', disabled: false },
  { value: 'clear', label: 'Clear (diagnostic)', disabled: false },
  { value: 'test', label: 'Test', disabled: true },
  { value: 'locate', label: 'Locate', disabled: true },
  { value: 'pattern', label: 'Pattern', disabled: true },
];

interface Props {
  mode: Mode;
  onChange: (mode: Mode) => void;
}

export default function ModeSelector({ mode, onChange }: Props) {
  return (
    <Form.Group className="mb-3">
      <Form.Label className="fw-semibold">Mode</Form.Label>
      <Form.Select
        value={mode}
        onChange={(e) => onChange(e.target.value as Mode)}
        className="fs-5"
      >
        {MODE_OPTIONS.map((o) => (
          <option key={o.value} value={o.value} disabled={o.disabled}>
            {o.label}{o.disabled ? ' (coming soon)' : ''}
          </option>
        ))}
      </Form.Select>
    </Form.Group>
  );
}
