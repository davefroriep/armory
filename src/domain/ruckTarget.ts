/** Editable ruck targets (all fields adjustable on the ruck screen). Persisted in `localStorage`. */
export interface RuckTarget {
  mode: 'outdoor' | 'indoor';
  /** Target time in minutes (0 = no time target). */
  minutes: number;
  /** Target distance in miles (null = no distance target). */
  miles: number | null;
  /** Pack weight in lb (0 = no pack). */
  packLb: number;
}

export const RUCK_TARGET_KEY = 'armory.ruck.target.v1';
export const DEFAULT_RUCK_TARGET: RuckTarget = { mode: 'outdoor', minutes: 30, miles: null, packLb: 15 };

export function loadRuckTarget(): RuckTarget {
  if (typeof localStorage === 'undefined') return { ...DEFAULT_RUCK_TARGET };
  try {
    const raw = JSON.parse(localStorage.getItem(RUCK_TARGET_KEY) ?? 'null') as Partial<RuckTarget> | null;
    if (!raw) return { ...DEFAULT_RUCK_TARGET };
    return {
      mode: raw.mode === 'indoor' ? 'indoor' : 'outdoor',
      minutes: Number.isFinite(raw.minutes) && (raw.minutes as number) >= 0 ? Math.round(raw.minutes as number) : DEFAULT_RUCK_TARGET.minutes,
      miles: raw.miles != null && Number.isFinite(raw.miles) && raw.miles > 0 ? Math.round(raw.miles * 100) / 100 : null,
      packLb: Number.isFinite(raw.packLb) && (raw.packLb as number) >= 0 ? Math.round(raw.packLb as number) : DEFAULT_RUCK_TARGET.packLb,
    };
  } catch {
    return { ...DEFAULT_RUCK_TARGET };
  }
}

export function saveRuckTarget(t: RuckTarget): void {
  if (typeof localStorage === 'undefined') return;
  localStorage.setItem(RUCK_TARGET_KEY, JSON.stringify(t));
}

/** e.g. `Outdoor · 30 min · 2.5 mi · 15 lb`. */
export function formatRuckTarget(t: RuckTarget): string {
  return [
    t.mode === 'indoor' ? 'Indoor' : 'Outdoor',
    t.minutes > 0 ? `${t.minutes} min` : '',
    t.miles ? `${t.miles} mi` : '',
    t.packLb > 0 ? `${t.packLb} lb` : 'no pack',
  ].filter(Boolean).join(' · ');
}

export const ruckTargetLabel = (): string => formatRuckTarget(loadRuckTarget());
