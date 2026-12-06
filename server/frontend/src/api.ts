/** API client functions for communicating with the backend. */

import type { ServerStatus, Mode, Pattern, ParamDef, Schedule, SchedulePeriod } from './types';

const BASE = '/api';

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) throw new Error(`API ${res.status}: ${res.statusText}`);
  return res.json() as Promise<T>;
}

export async function getStatus(): Promise<ServerStatus> {
  return json<ServerStatus>(await fetch(`${BASE}/status`));
}

export async function setConfig(teensy_ip: string): Promise<void> {
  await fetch(`${BASE}/config`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ teensy_ip }),
  });
}

export async function setStrip(strip: number): Promise<void> {
  await fetch(`${BASE}/strip`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ strip }),
  });
}

export async function setMode(mode: Mode): Promise<void> {
  await fetch(`${BASE}/mode`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ mode }),
  });
}

export async function updateFind(params: {
  led_count?: number;
  pattern?: Pattern;
  intensity?: number;
  color?: [number, number, number];
}): Promise<void> {
  await fetch(`${BASE}/find`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(params),
  });
}

export async function stopSending(): Promise<void> {
  await fetch(`${BASE}/stop`, { method: 'PUT' });
}

export async function saveStripLedCount(strip: number, led_count: number): Promise<void> {
  await fetch(`${BASE}/strip-led-count`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ strip, led_count }),
  });
}

export async function startSending(): Promise<void> {
  await fetch(`${BASE}/start`, { method: 'PUT' });
}

export async function updateSimpleLocate(params: {
  strip_led_counts?: [number, number, number, number];
  period_ms?: number;
  sync_intensity?: number;
  led_intensity?: number;
}): Promise<void> {
  await fetch(`${BASE}/simple-locate`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(params),
  });
}

export async function saveLocateIntensities(): Promise<void> {
  await fetch(`${BASE}/save-locate-intensities`, { method: 'PUT' });
}

export async function updateParallelLocate(params: {
  strip_led_counts?: [number, number, number, number];
  hold_time_ms?: number;
  intensity?: number;
  color?: [number, number, number];
}): Promise<void> {
  await fetch(`${BASE}/parallel-locate`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(params),
  });
}

export interface DiscoveredDevice {
  ip: string;
  short_name: string;
  long_name: string;
  num_ports: number;
  mac: string;
}

export async function discoverDevices(): Promise<DiscoveredDevice[]> {
  return json<DiscoveredDevice[]>(await fetch(`${BASE}/discover`));
}

export async function getAnimations(): Promise<string[]> {
  return json<string[]>(await fetch(`${BASE}/animations`));
}

export async function getAnimationParamDefs(name: string): Promise<ParamDef[]> {
  return json<ParamDef[]>(await fetch(`${BASE}/animation-param-defs/${name}`));
}

export async function updateAnimate(params: {
  animation_name?: string;
  strip_counts?: [number, number, number, number];
  led_positions_path?: string;
  speed_factor?: number;
  max_intensity?: number;
  animation_params?: Record<string, Record<string, any>>;
  playlist_enabled?: boolean;
  playlist?: string[];
  playlist_seconds?: number;
  playlist_shuffle?: boolean;
  playlist_next?: boolean;
}): Promise<void> {
  await fetch(`${BASE}/animate`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(params),
  });
}

export interface SchedulePatch {
  enabled?: boolean;
  periods?: SchedulePeriod[];
  latitude?: number;
  longitude?: number;
}

export async function getSchedule(): Promise<Schedule> {
  return json<Schedule>(await fetch(`${BASE}/schedule`));
}

export async function updateSchedule(patch: SchedulePatch): Promise<Schedule> {
  return json<Schedule>(await fetch(`${BASE}/schedule`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(patch),
  }));
}

/** Turn the tree on (power and animation) or off (stop and power off). */
export async function setTree(on: boolean): Promise<void> {
  await fetch(`${BASE}/tree`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ on }),
  });
}
