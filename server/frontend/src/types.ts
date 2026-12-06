/** Shared TypeScript types matching the backend API. */

export type Mode = 'find' | 'test' | 'locate' | 'simple_locate' | 'sequential_locate' | 'parallel_locate' | 'pattern' | 'clear' | 'animate';
export type Pattern = 'solid' | 'strobe';

export interface FindSettings {
  led_count: number;
  pattern: Pattern;
  intensity: number;
  color: [number, number, number];
}

export interface SimpleLocateSettings {
  strip_led_counts: [number, number, number, number];
  period_ms: number;
  sync_intensity: number;
  led_intensity: number;
}

export interface ParallelLocateSettings {
  strip_led_counts: [number, number, number, number];
  hold_time_ms: number;
  intensity: number;
  color: [number, number, number];
}

export interface AnimateSettings {
  animation_name: string;
  strip_counts: [number, number, number, number];
  led_positions_path: string;
  speed_factor: number;
  max_intensity: number;
  animation_params: Record<string, Record<string, any>>;
  playlist_enabled: boolean;
  playlist: string[];
  playlist_seconds: number;
  playlist_shuffle: boolean;
  now_playing: string;
}

export interface ParamDef {
  name: string;
  label: string;
  param_type: 'float' | 'int' | 'color' | 'text';
  default: number | [number, number, number] | string;
  min_val: number | null;
  max_val: number | null;
  step: number | null;
  description: string;
}

export interface ServerStatus {
  teensy_ip: string;
  active_strip: number;
  mode: Mode;
  sending: boolean;
  find: FindSettings;
  simple_locate: SimpleLocateSettings;
  parallel_locate: ParallelLocateSettings;
  animate: AnimateSettings;
  saved_strip_led_counts: [number, number, number, number];
}

export interface StripInfo {
  index: number;
  label: string;
  pin: number;
}

export const STRIPS: StripInfo[] = [
  { index: 0, label: 'Strip 1', pin: 2 },
  { index: 1, label: 'Strip 2', pin: 14 },
  { index: 2, label: 'Strip 3', pin: 7 },
  { index: 3, label: 'Strip 4', pin: 8 },
];

export interface ColorPreset {
  name: string;
  color: [number, number, number];
  css: string;
}

export const COLOR_PRESETS: ColorPreset[] = [
  { name: 'Red', color: [255, 0, 0], css: '#ff0000' },
  { name: 'Green', color: [0, 255, 0], css: '#00ff00' },
  { name: 'Blue', color: [0, 0, 255], css: '#0000ff' },
  { name: 'White', color: [255, 255, 255], css: '#ffffff' },
  { name: 'Yellow', color: [255, 255, 0], css: '#ffff00' },
  { name: 'Cyan', color: [0, 255, 255], css: '#00ffff' },
  { name: 'Magenta', color: [255, 0, 255], css: '#ff00ff' },
];

export type ScheduleTimeKind = 'clock' | 'dawn' | 'sunrise' | 'sunset' | 'dusk';

/** One end of a schedule period: a clock time (HH:MM), or a sun event with an offset in minutes. */
export interface ScheduleTime {
  kind: ScheduleTimeKind;
  clock: string;
  offset_min: number;
}

export interface SchedulePeriod {
  on: ScheduleTime;
  off: ScheduleTime;
  enabled: boolean;
}

export interface Schedule {
  enabled: boolean;
  periods: SchedulePeriod[];
  latitude: number;
  longitude: number;
  /** Whether the tree was last turned on or off; null if neither yet. */
  tree_on: boolean | null;
  status: {
    now: string;
    wanted_on: boolean;
    next_change: string;
    next_change_on: boolean | null;
    sun: Record<'dawn' | 'sunrise' | 'sunset' | 'dusk', string>;
    power_controlled: boolean;
    power_error: string;
  };
}
