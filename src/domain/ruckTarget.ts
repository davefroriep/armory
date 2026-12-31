import { fmtPace } from './gps';
import { DEFAULT_HR_INCLINE_PREFS, clampHrBand, clampHrInclinePct } from './hrIncline';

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
  /** Indoor SmartTread starting/fixed grade in % (0–10% in 0.5% steps, null = free grade). */
  targetIncline: number | null;
  /** Outdoor target pace in sec/mi (null = open pace). */
  targetPaceSec: number | null;
  /** Indoor SmartTread HR-guided Auto-Incline toggle (holds HR inside [hrMin, hrMax] via slow 0.5% nudges). */
  hrAuto: boolean;
  /** Target HR zone lower bound (bpm) when `hrAuto` is ON. */
  hrMin: number;
  /** Target HR zone upper bound (bpm) when `hrAuto` is ON. */
  hrMax: number;
  /** Lower grade cap (%) for HR Auto-Incline (default 0.0%). */
  hrMinIncline: number;
  /** Upper grade cap (%) for HR Auto-Incline (default 10.0%). */
  hrMaxIncline: number;
}

export interface RuckPreset {
  id: string;
  label: string;
  sub: string;
  patch: Partial<RuckTarget>;
}

export const RUCK_INDOOR_PRESETS: readonly RuckPreset[] = [
  {
    id: 'z2',
    label: 'Z2 Auto',
    sub: '35m · 120–135 bpm · Auto %',
    patch: {
      minutes: 35,
      miles: null,
      targetMph: 3.2,
      targetIncline: 5.0,
      hrAuto: true,
      hrMin: 120,
      hrMax: 135,
      hrMinIncline: 0.0,
      hrMaxIncline: 10.0,
    },
  },
  {
    id: 'z2_long',
    label: 'Long TV',
    sub: '60m · 120–135 bpm · Auto %',
    patch: {
      minutes: 60,
      miles: null,
      targetMph: 3.2,
      targetIncline: 5.0,
      hrAuto: true,
      hrMin: 120,
      hrMax: 135,
      hrMinIncline: 0.0,
      hrMaxIncline: 10.0,
    },
  },
  {
    id: 'climb',
    label: 'Climb',
    sub: '30m · 3.0 mph · 8% fixed',
    patch: { minutes: 30, miles: null, targetMph: 3.0, targetIncline: 8.0, hrAuto: false },
  },
  {
    id: 'free',
    label: 'Free',
    sub: 'Open belt · manual',
    patch: { minutes: 0, miles: null, targetMph: null, targetIncline: null, hrAuto: false },
  },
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
  targetIncline: 5.0,
  targetPaceSec: null,
  hrAuto: false,
  hrMin: DEFAULT_HR_INCLINE_PREFS.minBpm,
  hrMax: DEFAULT_HR_INCLINE_PREFS.maxBpm,
  hrMinIncline: DEFAULT_HR_INCLINE_PREFS.minInclinePct,
  hrMaxIncline: DEFAULT_HR_INCLINE_PREFS.maxInclinePct,
};

export function clampRuckMph(v: number): number {
  return Math.round(Math.max(1.0, Math.min(6.0, v)) * 10) / 10;
}

/** Clamps indoor ruck incline to Horizon T101 hardware range (0.0–10.0% in 0.5% steps). */
export function clampRuckIncline(v: number): number {
  return Math.round(Math.max(0, Math.min(10, v)) * 2) / 2;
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
    const band = clampHrBand(
      typeof raw.hrMin === 'number' ? raw.hrMin : DEFAULT_RUCK_TARGET.hrMin,
      typeof raw.hrMax === 'number' ? raw.hrMax : DEFAULT_RUCK_TARGET.hrMax,
    );
    const hrMinIncline = typeof raw.hrMinIncline === 'number' && Number.isFinite(raw.hrMinIncline)
      ? clampHrInclinePct(raw.hrMinIncline)
      : DEFAULT_RUCK_TARGET.hrMinIncline;
    const hrMaxIncline = typeof raw.hrMaxIncline === 'number' && Number.isFinite(raw.hrMaxIncline)
      ? Math.max(hrMinIncline, clampHrInclinePct(raw.hrMaxIncline))
      : Math.max(hrMinIncline, DEFAULT_RUCK_TARGET.hrMaxIncline);
    return {
      mode: raw.mode === 'indoor' ? 'indoor' : 'outdoor',
      minutes: Number.isFinite(raw.minutes) && (raw.minutes as number) >= 0 ? Math.round(raw.minutes as number) : DEFAULT_RUCK_TARGET.minutes,
      miles: raw.miles != null && Number.isFinite(raw.miles) && raw.miles > 0 ? Math.round(raw.miles * 100) / 100 : null,
      packLb: Number.isFinite(raw.packLb) && (raw.packLb as number) >= 0 ? Math.round(raw.packLb as number) : DEFAULT_RUCK_TARGET.packLb,
      targetMph,
      targetIncline,
      targetPaceSec,
      hrAuto: typeof raw.hrAuto === 'boolean' ? raw.hrAuto : DEFAULT_RUCK_TARGET.hrAuto,
      hrMin: band.minBpm,
      hrMax: band.maxBpm,
      hrMinIncline,
      hrMaxIncline,
    };
  } catch {
    return { ...DEFAULT_RUCK_TARGET };
  }
}

export function saveRuckTarget(t: RuckTarget): void {
  if (typeof localStorage === 'undefined') return;
  localStorage.setItem(RUCK_TARGET_KEY, JSON.stringify(t));
}

/**
 * Auto-populates RuckTarget from a planned Phase 1 / Phase 2 Ruck slot (e.g. Phase 2 Wed
 * `Z2 Incline Ruck (35m · 25 lb)` or Sat `Long Ruck — 7 mi @ 35 lb`) so starting from Today
 * or Day Zoom pre-arms indoor/outdoor mode, pack weight, time/distance, starting grade, and
 * HR Auto-Incline (`120–135 bpm`) with zero manual setup.
 */
export function parsePlannedRuckSlot(
  slot: { name: string; description?: string; seconds?: number },
  base: RuckTarget,
): { target: RuckTarget; label: string } {
  const combined = `${slot.name ?? ''} ${slot.description ?? ''}`;
  const isIndoorRx = /\bindoor\b|treadmill|incline\s+ruck/i.test(combined);
  const isOutdoorRx = !isIndoorRx && (/\boutdoor\b|\bgps\b|long\s+ruck|tough\s+ruck\s+boston/i.test(combined));
  const mode: 'indoor' | 'outdoor' = isIndoorRx ? 'indoor' : isOutdoorRx ? 'outdoor' : base.mode;

  const packMatch = combined.match(/(\d+(?:\.\d+)?)\s*lb\b/i);
  const packLb = packMatch ? Math.max(0, Math.round(Number(packMatch[1]))) : base.packLb;

  const milesMatch = combined.match(/(\d+(?:\.\d+)?)\s*mi\b/i);
  const miles = milesMatch && Number(milesMatch[1]) > 0 ? Math.round(Number(milesMatch[1]) * 100) / 100 : null;

  const slotMins = slot.seconds && slot.seconds > 0 ? Math.round(slot.seconds / 60) : base.minutes;
  const minutes = miles != null ? 0 : slotMins;

  let targetMph = base.targetMph;
  let targetIncline = base.targetIncline;
  let hrAuto = base.hrAuto;
  let hrMin = base.hrMin;
  let hrMax = base.hrMax;
  let hrMinIncline = base.hrMinIncline;
  let hrMaxIncline = base.hrMaxIncline;

  if (mode === 'indoor') {
    const mphMatch = combined.match(/(\d+(?:\.\d+)?)(?:\s*[–-]\s*(\d+(?:\.\d+)?))?\s*mph\b/i);
    if (mphMatch) {
      const a = Number(mphMatch[1]);
      const b = mphMatch[2] ? Number(mphMatch[2]) : a;
      targetMph = clampRuckMph((a + b) / 2);
    } else if (targetMph == null) {
      targetMph = 3.2;
    }

    const gradeMatch = combined.match(/(\d+(?:\.\d+)?)(?:\s*[–-]\s*(\d+(?:\.\d+)?))?\s*%\s*(?:grade|incline)?/i);
    if (gradeMatch) {
      // Start conservatively at the lower bound of a prescribed range (e.g. 5–7% -> 5.0%) so HR Auto builds smoothly
      targetIncline = clampRuckIncline(Number(gradeMatch[1]));
    } else if (/\bflat\b/i.test(combined)) {
      targetIncline = 0.0;
    } else if (targetIncline == null) {
      targetIncline = 5.0;
    }

    const hrBandMatch = combined.match(/(\d{2,3})\s*[–-]\s*(\d{2,3})\s*bpm\b/i);
    if (hrBandMatch) {
      const clean = clampHrBand(Number(hrBandMatch[1]), Number(hrBandMatch[2]));
      hrMin = clean.minBpm;
      hrMax = clean.maxBpm;
      hrAuto = true;
    } else if (/\bz2\b|zone\s*2|incline\s+ruck/i.test(combined)) {
      hrAuto = true;
    } else {
      hrAuto = false;
    }

    if (hrAuto && targetIncline != null) {
      if (hrMinIncline > targetIncline) hrMinIncline = targetIncline;
      if (hrMaxIncline < targetIncline) hrMaxIncline = targetIncline;
    }
  } else {
    hrAuto = false;
  }

  return {
    label: slot.name.trim(),
    target: {
      ...base,
      mode,
      packLb,
      minutes,
      miles,
      targetMph,
      targetIncline,
      hrAuto,
      hrMin,
      hrMax,
      hrMinIncline,
      hrMaxIncline,
    },
  };
}

/** e.g. `Indoor · 35 lb · 3.2 mph @ 5.0% · HR 120–135 · 35 min`. */
export function formatRuckTarget(t: RuckTarget): string {
  const speedPart = t.mode === 'indoor' && t.targetMph != null
    ? `${t.targetMph.toFixed(1)} mph${t.targetIncline != null ? ` @ ${t.targetIncline.toFixed(1)}%` : ''}`
    : t.mode === 'indoor' && t.targetIncline != null
      ? `${t.targetIncline.toFixed(1)}% grade`
      : t.mode === 'outdoor' && t.targetPaceSec != null
        ? `${fmtPace(t.targetPaceSec)}/mi`
        : '';
  const hrPart = t.mode === 'indoor' && t.hrAuto ? `HR ${t.hrMin}–${t.hrMax}` : '';
  return [
    t.mode === 'indoor' ? 'Indoor' : 'Outdoor',
    t.packLb > 0 ? `${t.packLb} lb` : 'no pack',
    speedPart,
    hrPart,
    t.minutes > 0 ? `${t.minutes} min` : '',
    t.miles ? `${t.miles} mi` : '',
  ].filter(Boolean).join(' · ');
}

export const ruckTargetLabel = (): string => formatRuckTarget(loadRuckTarget());
