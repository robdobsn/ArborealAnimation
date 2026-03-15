import { ButtonGroup, ToggleButton } from 'react-bootstrap';
import { STRIPS } from '../types';

interface Props {
  activeStrip: number;
  onChange: (strip: number) => void;
}

export default function StripSelector({ activeStrip, onChange }: Props) {
  return (
    <ButtonGroup className="w-100 mb-3">
      {STRIPS.map((s) => (
        <ToggleButton
          key={s.index}
          id={`strip-${s.index}`}
          type="radio"
          variant={activeStrip === s.index ? 'primary' : 'outline-primary'}
          name="strip"
          value={s.index}
          checked={activeStrip === s.index}
          onChange={() => onChange(s.index)}
          className="py-3 fs-5"
        >
          {s.label}
          <br />
          <small className="opacity-75">Pin {s.pin}</small>
        </ToggleButton>
      ))}
    </ButtonGroup>
  );
}
