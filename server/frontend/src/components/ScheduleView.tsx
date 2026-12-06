import { useCallback, useEffect, useState } from 'react';
import { Card, Form } from 'react-bootstrap';
import type { Schedule, SchedulePeriod, ScheduleTime, ScheduleTimeKind } from '../types';
import * as api from '../api';

const KIND_LABELS: Record<ScheduleTimeKind, string> = {
  clock: 'At time',
  dawn: 'Dawn',
  sunrise: 'Sunrise',
  sunset: 'Sunset',
  dusk: 'Dusk',
};

const NEW_PERIOD: SchedulePeriod = {
  on: { kind: 'sunset', clock: '16:00', offset_min: -30 },
  off: { kind: 'clock', clock: '23:00', offset_min: 0 },
  enabled: true,
};

/* One end of a period: a clock time, or a sun event with an offset in minutes. */
function TimeEditor({ value, onChange }: { value: ScheduleTime; onChange: (t: ScheduleTime) => void }) {
  return (
    <div className="d-flex gap-2 align-items-center flex-wrap">
      <Form.Select
        size="sm"
        style={{ width: 110 }}
        value={value.kind}
        onChange={(e) => onChange({ ...value, kind: e.target.value as ScheduleTimeKind })}
      >
        {(Object.keys(KIND_LABELS) as ScheduleTimeKind[]).map((k) => (
          <option key={k} value={k}>{KIND_LABELS[k]}</option>
        ))}
      </Form.Select>
      {value.kind === 'clock' ? (
        <Form.Control
          size="sm"
          type="time"
          style={{ width: 120 }}
          value={value.clock}
          onChange={(e) => e.target.value && onChange({ ...value, clock: e.target.value })}
        />
      ) : (
        <>
          <Form.Control
            size="sm"
            type="number"
            style={{ width: 80 }}
            min={-720}
            max={720}
            step={5}
            value={value.offset_min}
            onChange={(e) => {
              const n = parseInt(e.target.value, 10);
              if (!Number.isNaN(n)) onChange({ ...value, offset_min: Math.max(-720, Math.min(720, n)) });
            }}
          />
          <small className="text-muted">min (minus = before)</small>
        </>
      )}
    </div>
  );
}

export default function ScheduleView() {
  const [schedule, setSchedule] = useState<Schedule | null>(null);
  const [busy, setBusy] = useState(false);
  const [location, setLocation] = useState<{ lat: string; lon: string } | null>(null);

  // Poll, so the clock, the next change and the tree's state stay current
  useEffect(() => {
    let active = true;
    const poll = async () => {
      try {
        const s = await api.getSchedule();
        if (active) setSchedule(s);
      } catch {
        /* ignore */
      }
    };
    poll();
    const id = setInterval(poll, 5000);
    return () => {
      active = false;
      clearInterval(id);
    };
  }, []);

  const update = useCallback(async (patch: api.SchedulePatch) => {
    setSchedule((prev) => (prev ? { ...prev, ...patch } : prev));
    try {
      setSchedule(await api.updateSchedule(patch));
    } catch {
      /* ignore */
    }
  }, []);

  const setTree = useCallback(async (on: boolean) => {
    setBusy(true);
    try {
      await api.setTree(on);
      setSchedule(await api.getSchedule());
    } catch {
      /* ignore */
    } finally {
      setBusy(false);
    }
  }, []);

  if (!schedule) return null;

  const { status, periods } = schedule;
  const setPeriod = (i: number, p: SchedulePeriod) => update({ periods: periods.map((old, j) => (j === i ? p : old)) });
  const lat = location?.lat ?? String(schedule.latitude);
  const lon = location?.lon ?? String(schedule.longitude);
  const saveLocation = () => {
    const latitude = parseFloat(lat);
    const longitude = parseFloat(lon);
    if (Math.abs(latitude) <= 90 && Math.abs(longitude) <= 180) update({ latitude, longitude });
    setLocation(null);
  };

  return (
    <>
      <Card className="mb-3">
        <Card.Body>
          <Card.Title>Tree</Card.Title>
          <div className="d-flex gap-2 align-items-center flex-wrap">
            <button
              className={`btn btn-lg ${schedule.tree_on === true ? 'btn-success' : 'btn-outline-success'}`}
              disabled={busy}
              onClick={() => setTree(true)}
            >
              On
            </button>
            <button
              className={`btn btn-lg ${schedule.tree_on === false ? 'btn-danger' : 'btn-outline-danger'}`}
              disabled={busy}
              onClick={() => setTree(false)}
            >
              Off
            </button>
            <span className="text-muted">
              {status.power_controlled
                ? 'On switches the power on and starts the animation. Off stops it and switches the power off.'
                : 'Power is not controlled: On starts the animation and Off stops it.'}
            </span>
          </div>
          {status.power_error && <div className="text-danger mt-2">{status.power_error}</div>}
        </Card.Body>
      </Card>

      <Card className="mb-3">
        <Card.Body>
          <Card.Title>Schedule</Card.Title>
          <Form.Check
            type="switch"
            id="schedule-enabled"
            label="Turn the tree on and off at these times"
            checked={schedule.enabled}
            onChange={(e) => update({ enabled: e.target.checked })}
          />
          <div className="text-muted mb-3">
            {schedule.enabled
              ? status.next_change
                ? `Now ${status.now}. Next: ${status.next_change_on ? 'on' : 'off'} at ${status.next_change}.`
                : `Now ${status.now}. No changes ahead.`
              : 'The schedule is off. Turning the tree on or off by hand lasts until the next scheduled change.'}
          </div>

          {periods.map((p, i) => (
            <div key={i} className="border rounded p-2 mb-2">
              <div className="d-flex gap-3 align-items-center flex-wrap">
                <Form.Check
                  type="checkbox"
                  id={`period-enabled-${i}`}
                  checked={p.enabled}
                  onChange={(e) => setPeriod(i, { ...p, enabled: e.target.checked })}
                />
                <div className="d-flex gap-2 align-items-center">
                  <strong style={{ width: 28 }}>On</strong>
                  <TimeEditor value={p.on} onChange={(t) => setPeriod(i, { ...p, on: t })} />
                </div>
                <div className="d-flex gap-2 align-items-center">
                  <strong style={{ width: 28 }}>Off</strong>
                  <TimeEditor value={p.off} onChange={(t) => setPeriod(i, { ...p, off: t })} />
                </div>
                <button
                  className="btn btn-sm btn-outline-secondary ms-auto"
                  onClick={() => update({ periods: periods.filter((_, j) => j !== i) })}
                >
                  Remove
                </button>
              </div>
            </div>
          ))}
          <button
            className="btn btn-sm btn-outline-primary"
            disabled={periods.length >= 10}
            onClick={() => update({ periods: [...periods, NEW_PERIOD] })}
          >
            Add period
          </button>
        </Card.Body>
      </Card>

      <Card className="mb-3">
        <Card.Body>
          <Card.Title>Sun times</Card.Title>
          <div className="mb-2">
            Today: dawn {status.sun.dawn || 'none'}, sunrise {status.sun.sunrise || 'none'}, sunset{' '}
            {status.sun.sunset || 'none'}, dusk {status.sun.dusk || 'none'}.
          </div>
          <div className="d-flex gap-2 align-items-center flex-wrap">
            <span>Latitude</span>
            <Form.Control
              size="sm"
              type="text"
              style={{ width: 100 }}
              value={lat}
              onChange={(e) => setLocation({ lat: e.target.value, lon })}
            />
            <span>Longitude (east)</span>
            <Form.Control
              size="sm"
              type="text"
              style={{ width: 100 }}
              value={lon}
              onChange={(e) => setLocation({ lat, lon: e.target.value })}
            />
            {location && (
              <button className="btn btn-sm btn-outline-primary" onClick={saveLocation}>
                Set
              </button>
            )}
          </div>
        </Card.Body>
      </Card>
    </>
  );
}
