import React, { useCallback, useEffect, useState } from 'react';
import { Container, Navbar, Form, InputGroup, Button as RBButton, Badge, Dropdown, Spinner, ButtonGroup } from 'react-bootstrap';

// Simplified Button type to avoid TS2590 ("union type too complex") with react-bootstrap polymorphic types
const Button = RBButton as React.FC<React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: string; size?: string; className?: string;
}>;
import StripSelector from './components/StripSelector';
import ModeSelector from './components/ModeSelector';
import FindMode from './components/FindMode';
import SimpleLocateMode from './components/SimpleLocateMode';
import ParallelLocateMode from './components/ParallelLocateMode';
import AnimateMode from './components/AnimateMode';
import SimulationView from './components/SimulationView';
import ScheduleView from './components/ScheduleView';
import { useSimulationStream } from './hooks/useSimulationStream';
import * as api from './api';
import type { FindSettings, SimpleLocateSettings, ParallelLocateSettings, AnimateSettings, Mode, ServerStatus } from './types';
import type { DiscoveredDevice } from './api';

const LS_IP_KEY = 'teensy_ip';

type ViewTab = 'controls' | '3d' | 'schedule';

function App() {
  const [status, setStatus] = useState<ServerStatus | null>(null);
  const [ip, setIp] = useState(() => localStorage.getItem(LS_IP_KEY) ?? '');
  const [ipDirty, setIpDirty] = useState(false);
  const [discovering, setDiscovering] = useState(false);
  const [devices, setDevices] = useState<DiscoveredDevice[]>([]);
  const [showDevices, setShowDevices] = useState(false);
  const [activeView, setActiveView] = useState<ViewTab>('controls');

  const simData = useSimulationStream();

  // Poll status periodically
  useEffect(() => {
    let active = true;
    const poll = async () => {
      try {
        const s = await api.getStatus();
        if (active) setStatus(s);
      } catch {
        /* ignore */
      }
    };
    poll();
    const id = setInterval(poll, 2000);
    return () => {
      active = false;
      clearInterval(id);
    };
  }, []);

  // Push IP to backend when first status arrives if we have a saved IP
  useEffect(() => {
    if (status && ip && !status.teensy_ip) {
      api.setConfig(ip);
      setStatus((prev) => (prev ? { ...prev, teensy_ip: ip } : prev));
    }
  }, [status?.teensy_ip, ip]);

  // A browser that has no saved IP takes the one the server remembers
  useEffect(() => {
    if (status?.teensy_ip && !ip && !ipDirty) {
      setIp(status.teensy_ip);
      localStorage.setItem(LS_IP_KEY, status.teensy_ip);
    }
  }, [status?.teensy_ip, ip, ipDirty]);

  const handleIpSubmit = useCallback(() => {
    localStorage.setItem(LS_IP_KEY, ip);
    api.setConfig(ip);
    setIpDirty(false);
  }, [ip]);

  const handleDiscover = useCallback(async () => {
    setDiscovering(true);
    setDevices([]);
    setShowDevices(false);
    try {
      const found = await api.discoverDevices();
      setDevices(found);
      setShowDevices(true);
      // Auto-select if exactly one device found and IP field is empty
      if (found.length === 1 && !ip) {
        setIp(found[0].ip);
        localStorage.setItem(LS_IP_KEY, found[0].ip);
        api.setConfig(found[0].ip);
        setIpDirty(false);
      }
    } catch {
      /* ignore */
    } finally {
      setDiscovering(false);
    }
  }, [ip]);

  const handleSelectDevice = useCallback((device: DiscoveredDevice) => {
    setIp(device.ip);
    localStorage.setItem(LS_IP_KEY, device.ip);
    api.setConfig(device.ip);
    setIpDirty(false);
    setShowDevices(false);
  }, []);

  const handleStripChange = useCallback((strip: number) => {
    api.setStrip(strip);
    setStatus((prev) => {
      if (!prev) return prev;
      // Load the saved LED count for the newly selected strip
      const savedCount = prev.saved_strip_led_counts[strip] ?? prev.find.led_count;
      const updated = { ...prev, active_strip: strip, find: { ...prev.find, led_count: savedCount } };
      // Also push the restored count to the backend
      api.updateFind({ led_count: savedCount });
      return updated;
    });
  }, []);

  const handleModeChange = useCallback((mode: Mode) => {
    api.setMode(mode);
    setStatus((prev) => (prev ? { ...prev, mode } : prev));
  }, []);

  const handleFindChange = useCallback(
    (patch: Partial<FindSettings>) => {
      // Optimistic local update + immediate API call (no debounce)
      setStatus((prev) => {
        if (!prev) return prev;
        return { ...prev, find: { ...prev.find, ...patch }, sending: true };
      });
      api.updateFind(patch);
    },
    [],
  );

  const handleSaveStripCount = useCallback(() => {
    if (!status) return;
    const strip = status.active_strip;
    const count = status.find.led_count;
    api.saveStripLedCount(strip, count);
    // Optimistically update local state
    setStatus((prev) => {
      if (!prev) return prev;
      const counts = [...prev.saved_strip_led_counts] as [number, number, number, number];
      counts[strip] = count;
      const slCounts = [...prev.simple_locate.strip_led_counts] as [number, number, number, number];
      slCounts[strip] = count;
      const plCounts = [...prev.parallel_locate.strip_led_counts] as [number, number, number, number];
      plCounts[strip] = count;
      return {
        ...prev,
        saved_strip_led_counts: counts,
        simple_locate: { ...prev.simple_locate, strip_led_counts: slCounts },
        parallel_locate: { ...prev.parallel_locate, strip_led_counts: plCounts },
      };
    });
  }, [status]);

  const handleSimpleLocateChange = useCallback(
    (patch: Partial<SimpleLocateSettings>) => {
      setStatus((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          simple_locate: { ...prev.simple_locate, ...patch },
          sending: true,
        };
      });
      api.updateSimpleLocate(patch);
    },
    [],
  );

  const handleSaveLocateIntensities = useCallback(() => {
    api.saveLocateIntensities();
  }, []);

  const handleSaveFindIntensity = useCallback(() => {
    api.saveLocateIntensities();
  }, []);

  const handleParallelLocateChange = useCallback(
    (patch: Partial<ParallelLocateSettings>) => {
      setStatus((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          parallel_locate: { ...prev.parallel_locate, ...patch },
          sending: true,
        };
      });
      api.updateParallelLocate(patch);
    },
    [],
  );

  const handleAnimateChange = useCallback(
    (patch: Partial<AnimateSettings>) => {
      setStatus((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          animate: { ...prev.animate, ...patch },
          sending: true,
        };
      });
      api.updateAnimate(patch);
    },
    [],
  );

  const handleStop = useCallback(() => {
    api.stopSending();
    setStatus((prev) => (prev ? { ...prev, sending: false } : prev));
  }, []);

  const handleStart = useCallback(() => {
    api.startSending();
    setStatus((prev) => (prev ? { ...prev, sending: true } : prev));
  }, []);

  return (
    <>
      <Navbar bg="dark" data-bs-theme="dark" className="mb-3">
        <Container>
          <Navbar.Brand className="fs-4">LED Control Server</Navbar.Brand>
          <div className="d-flex align-items-center gap-2">
            {status && (
              <Badge bg={status.sending ? 'success' : 'secondary'} className="me-2">
                {status.sending ? 'SENDING' : 'STOPPED'}
              </Badge>
            )}
            <InputGroup size="sm" style={{ width: 240 }}>
              <InputGroup.Text>Teensy IP</InputGroup.Text>
              <Form.Control
                type="text"
                placeholder="192.168.1.x"
                value={ip}
                onChange={(e) => {
                  setIp(e.target.value);
                  setIpDirty(true);
                }}
                onKeyDown={(e) => e.key === 'Enter' && handleIpSubmit()}
              />
              {ipDirty && (
                <Button variant="outline-light" size="sm" onClick={handleIpSubmit}>
                  Set
                </Button>
              )}
            </InputGroup>
            <Dropdown show={showDevices} onToggle={(nextShow) => { if (!nextShow) setShowDevices(false); }}>
              <Button
                variant="outline-info"
                size="sm"
                onClick={handleDiscover}
                disabled={discovering}
              >
                {discovering ? (
                  <><Spinner animation="border" size="sm" className="me-1" />Scanning...</>
                ) : (
                  'Discover'
                )}
              </Button>
              <Dropdown.Menu align="end">
                {devices.length > 0 ? (
                  devices.map((d) => (
                    <Dropdown.Item key={d.ip} onClick={() => handleSelectDevice(d)}>
                      <strong>{d.ip}</strong>{' '}
                      <small className="text-muted">{d.short_name}</small>
                    </Dropdown.Item>
                  ))
                ) : (
                  <Dropdown.ItemText className="text-muted">No devices found</Dropdown.ItemText>
                )}
              </Dropdown.Menu>
            </Dropdown>
          </div>
        </Container>
      </Navbar>

      {/* View toggle */}
      <Container className="mt-2 mb-2">
        <ButtonGroup size="sm" className="w-100">
          <Button
            variant={activeView === 'controls' ? 'primary' : 'outline-primary'}
            onClick={() => setActiveView('controls')}
          >
            Controls
          </Button>
          <Button
            variant={activeView === '3d' ? 'primary' : 'outline-primary'}
            onClick={() => setActiveView('3d')}
          >
            3D View
          </Button>
          <Button
            variant={activeView === 'schedule' ? 'primary' : 'outline-primary'}
            onClick={() => setActiveView('schedule')}
          >
            Schedule
          </Button>
        </ButtonGroup>
      </Container>

      {/* 3D Simulation View */}
      {activeView === '3d' && (
        <div style={{ height: 'calc(100vh - 120px)', width: '100%' }}>
          <SimulationView data={simData} />
        </div>
      )}

      {/* Schedule and power */}
      {activeView === 'schedule' && (
        <Container>
          <ScheduleView />
        </Container>
      )}

      {/* Controls View */}
      {activeView === 'controls' && (
      <Container>
        {/* Mode selector */}
        <ModeSelector mode={status?.mode ?? 'find'} onChange={handleModeChange} />

        {/* Strip selector (hidden in simple_locate / parallel_locate / clear / animate modes) */}
        {!['simple_locate', 'sequential_locate', 'parallel_locate', 'clear', 'animate'].includes(status?.mode ?? 'find') && (
          <StripSelector
            activeStrip={status?.active_strip ?? 0}
            onChange={handleStripChange}
          />
        )}

        {/* Mode-specific controls */}
        {(status?.mode ?? 'find') === 'find' && status && (
          <FindMode
            settings={status.find}
            activeStrip={status.active_strip}
            savedCount={status.saved_strip_led_counts[status.active_strip]}
            onChange={handleFindChange}
            onSaveCount={handleSaveStripCount}
            onSaveIntensity={handleSaveFindIntensity}
          />
        )}
        {status?.mode === 'simple_locate' && status && (
          <SimpleLocateMode
            settings={status.simple_locate}
            onChange={handleSimpleLocateChange}
            onSaveIntensities={handleSaveLocateIntensities}
          />
        )}
        {status?.mode === 'parallel_locate' && status && (
          <ParallelLocateMode
            settings={status.parallel_locate}
            onChange={handleParallelLocateChange}
          />
        )}
        {status?.mode === 'animate' && status && (
          <AnimateMode
            settings={status.animate}
            onChange={handleAnimateChange}
          />
        )}

        {/* Start / Stop */}
        <div className="d-flex gap-2 mt-2">
          <Button
            variant={status?.sending ? 'outline-success' : 'success'}
            size="lg"
            onClick={handleStart}
            disabled={!ip || status?.sending}
          >
            Start
          </Button>
          <Button
            variant={status?.sending ? 'danger' : 'outline-danger'}
            size="lg"
            onClick={handleStop}
            disabled={!status?.sending}
          >
            Stop
          </Button>
        </div>
      </Container>
      )}
    </>
  );
}

export default App;
