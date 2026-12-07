import { fmtPace } from './gps';

/** Editable ruck targets (all fields adjustable on the ruck screen). Persisted in `localStorage`. */
export interface RuckTarget {
  mode: 'outdoor' | 'indoor';
  /** Target time in minutes (0 = no time target). */
  minutes: number;
  /** Target distance in miles (null = no distance target). */
  miles: number | null;
  /** Pack weight in lb (0 = no pack). */
  packLb: number;
  /** Indoor SmartTread target belt speed in mph (null = free pace). */
  targetMph: number | null;
  /** Indoor SmartTread target grade in % (0–10%, null = free grade). */
  targetIncline: number | null;
  /** Outdoor target pace in sec/mi (null = open pace). */
  targetPaceSec: number | null;
}

export interface RuckPreset {
  id: string;
  label: string;
  sub: string;
  patch: Partial<RuckTarget>;
}

export const RUCK_INDOOR_PRESETS: readonly RuckPreset[] = [
  { id: 'z2', label: 'Z2 Base', sub: '30m · 3.2 mph · 2%', patch: { minutes: 30, miles: null, targetMph: 3.2, targetIncline: 2.0 } },
  { id: 'climb', label: 'Climb', sub: '30m · 3.0 mph · 8%', patch: { minutes: 30, miles: null, targetMph: 3.0, targetIncline: 8.0 } },
  { id: 'race', label: 'Race Pace', sub: '45m · 3.6 mph · 1%', patch: { minutes: 45, miles: null, targetMph: 3.6, targetIncline: 1.0 } },
  { id: 'free', label: 'Free', sub: 'Open belt · no target', patch: { minutes: 0, miles: null, targetMph: null, targetIncline: null } },
];

export const RUCK_OUTDOOR_PRESETS: readonly RuckPreset[] = [
  { id: 'easy30', label: '30m Easy', sub: '30 min · open pace', patch: { minutes: 30, miles: null, targetPaceSec: null } },
  { id: 'mi3', label: '3 mi · 17:00', sub: '3.0 mi @ 17:00/mi', patch: { minutes: 0, miles: 3, targetPaceSec: 1020 } },
  { id: 'mi5', label: '5 mi · 16:30', sub: '5.0 mi @ 16:30/mi', patch: { minutes: 0, miles: 5, targetPaceSec: 990 } },
  { id: 'open', label: 'Open', sub: 'No time or dist cap', patch: { minutes: 0, miles: null, targetPaceSec: null } },
];

export const RUCK_TARGET_KEY = 'armory.ruck.target.v1';
export const DEFAULT_RUCK_TARGET: RuckTarget = {
  mode: 'outdoor',
  minutes: 30,
  miles: null,
  packLb: 15,
  targetMph: 3.2,
  targetIncline: 4.0,
  targetPaceSec: null,
};

export function clampRuckMph(v: number): number {
  return Math.round(Math.max(1.0, Math.min(6.0, v)) * 10) / 10;
}

export function clampRuckIncline(v: number): number {
  return Math.round(Math.max(0, Math.min(10, v)) * 10) / 10;
}

export function clampRuckPaceSec(v: number): number {
  return Math.round(Math.max(480, Math.min(2400, v)) / 15) * 15;
}

export function loadRuckTarget(): RuckTarget {
  if (typeof localStorage === 'undefined') return { ...DEFAULT_RUCK_TARGET };
  try {
    const raw = JSON.parse(localStorage.getItem(RUCK_TARGET_KEY) ?? 'null') as Partial<RuckTarget> | null;
    if (!raw) return { ...DEFAULT_RUCK_TARGET };
    const targetMph = raw.targetMph === undefined
      ? DEFAULT_RUCK_TARGET.targetMph
      : raw.targetMph != null && Number.isFinite(raw.targetMph) && raw.targetMph > 0
        ? clampRuckMph(raw.targetMph)
        : null;
    const targetIncline = raw.targetIncline === undefined
      ? DEFAULT_RUCK_TARGET.targetIncline
      : raw.targetIncline != null && Number.isFinite(raw.targetIncline) && raw.targetIncline >= 0
        ? clampRuckIncline(raw.targetIncline)
        : null;
    const targetPaceSec = raw.targetPaceSec === undefined
      ? DEFAULT_RUCK_TARGET.targetPaceSec
      : raw.targetPaceSec != null && Number.isFinite(raw.targetPaceSec) && raw.targetPaceSec > 0
        ? clampRuckPaceSec(raw.targetPaceSec)
        : null;
    return {
      mode: raw.mode === 'indoor' ? 'indoor' : 'outdoor',
      minutes: Number.isFinite(raw.minutes) && (raw.minutes as number) >= 0 ? Math.round(raw.minutes as number) : DEFAULT_RUCK_TARGET.minutes,
      miles: raw.miles != null && Number.isFinite(raw.miles) && raw.miles > 0 ? Math.round(raw.miles * 100) / 100 : null,
      packLb: Number.isFinite(raw.packLb) && (raw.packLb as number) >= 0 ? Math.round(raw.packLb as number) : DEFAULT_RUCK_TARGET.packLb,
      targetMph,
      targetIncline,
      targetPaceSec,
    };
  } catch {
    return { ...DEFAULT_RUCK_TARGET };
  }
}

export function saveRuckTarget(t: RuckTarget): void {
  if (typeof localStorage === 'undefined') return;
  localStorage.setItem(RUCK_TARGET_KEY, JSON.stringify(t));
}

/** e.g. `Indoor · 35 lb · 3.2 mph @ 4.0% · 30 min`. */
export function formatRuckTarget(t: RuckTarget): string {
  const speedPart = t.mode === 'indoor' && t.targetMph != null
    ? `${t.targetMph.toFixed(1)} mph${t.targetIncline != null ? ` @ ${t.targetIncline.toFixed(1)}%` : ''}`
    : t.mode === 'indoor' && t.targetIncline != null
      ? `${t.targetIncline.toFixed(1)}% grade`
      : t.mode === 'outdoor' && t.targetPaceSec != null
        ? `${fmtPace(t.targetPaceSec)}/mi`
        : '';
  return [
    t.mode === 'indoor' ? 'Indoor' : 'Outdoor',
    t.packLb > 0 ? `${t.packLb} lb` : 'no pack',
    speedPart,
    t.minutes > 0 ? `${t.minutes} min` : '',
    t.miles ? `${t.miles} mi` : '',
  ].filter(Boolean).join(' · ');
}

export const ruckTargetLabel = (): string => formatRuckTarget(loadRuckTarget());
