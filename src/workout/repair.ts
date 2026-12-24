import { acsmTreadmillKcalPerMin } from '../ble/telemetry';
import { allMeta, getMeta, getSamples, putMeta, replaceSamples } from '../store/db';
import { getSettings } from '../store/settings';
import type { Sample } from '../types';

export interface CardioSmoothRange {
  /** Inclusive start timestamp `t` (seconds) to smooth. */
  t0: number;
  /** Inclusive end timestamp `t` (seconds) to smooth. */
  t1: number;
  /** Optional constant target speed (mph) across `[t0, t1]`; when omitted, linearly interpolates anchor speeds. */
  mph?: number;
  /** Optional constant target incline (% grade) across `[t0, t1]`; when omitted, interpolates anchor inclines. */
  inclinePct?: number;
}

export interface CardioRepairSpec {
  workoutId: string;
  smoothRanges: CardioSmoothRange[];
  /** Optional replacement Intervals.icu activity ID after re-uploading a repaired TCX. */
  activityId?: string;
  /** Optional `[from, to]` substring replacement applied to `meta.notes`. */
  notesReplace?: [string, string];
}

/**
 * Smooths dropped/zeroed speed & incline windows inside a 1 Hz cardio Sample stream and
 * re-integrates monotonic cumulative `dist` (m) and `kcal` while leaving all untouched
 * seconds and HR values intact.
 */
export function smoothCardioSamples(
  samples: readonly Sample[],
  ranges: readonly CardioSmoothRange[],
  weightKg = 88.5,
): Sample[] {
  if (!samples.length) return [];
  const out: Sample[] = samples
    .map((s) => ({ ...s }))
    .sort((a, b) => a.t - b.t);

  const origDistDelta: number[] = new Array(out.length);
  const origKcalDelta: number[] = new Array(out.length);
  for (let i = 0; i < out.length; i++) {
    origDistDelta[i] = i === 0 ? Math.max(0, out[0].dist) : Math.max(0, out[i].dist - out[i - 1].dist);
    origKcalDelta[i] = i === 0 ? Math.max(0, out[0].kcal) : Math.max(0, out[i].kcal - out[i - 1].kcal);
  }

  const smoothedIdx = new Set<number>();
  for (const r of ranges) {
    if (!r || !Number.isFinite(r.t0) || !Number.isFinite(r.t1) || r.t1 < r.t0) continue;

    let prev: Sample | null = null;
    let next: Sample | null = null;
    for (let i = 0; i < out.length; i++) {
      if (out[i].t < r.t0) prev = out[i];
      else if (out[i].t > r.t1) {
        next = out[i];
        break;
      }
    }

    const explicitSpd = r.mph != null && Number.isFinite(r.mph) && r.mph >= 0
      ? r.mph * 1.609344
      : null;
    const spd0 = explicitSpd ?? prev?.spd ?? next?.spd ?? 0;
    const spd1 = explicitSpd ?? next?.spd ?? prev?.spd ?? 0;

    const explicitInc = r.inclinePct != null && Number.isFinite(r.inclinePct)
      ? r.inclinePct
      : null;
    const inc0 = explicitInc ?? prev?.inc ?? next?.inc;
    const inc1 = explicitInc ?? next?.inc ?? prev?.inc;

    const span = Math.max(0, r.t1 - r.t0);
    for (let i = 0; i < out.length; i++) {
      const s = out[i];
      if (s.t < r.t0 || s.t > r.t1) continue;
      const frac = span > 0 ? (s.t - r.t0 + 1) / (span + 2) : 0.5;
      s.spd = Number((spd0 + (spd1 - spd0) * frac).toFixed(2));
      if (inc0 != null && inc1 != null) {
        s.inc = Number((inc0 + (inc1 - inc0) * frac).toFixed(1));
      }
      smoothedIdx.add(i);
    }
  }

  let accDist = 0;
  let accKcal = 0;
  for (let i = 0; i < out.length; i++) {
    if (smoothedIdx.has(i)) {
      const dt = i > 0 ? Math.max(1, out[i].t - out[i - 1].t) : 1;
      const spdKmh = out[i].spd ?? 0;
      const incPct = out[i].inc ?? 0;
      accDist += (spdKmh / 3.6) * dt;
      accKcal += acsmTreadmillKcalPerMin(spdKmh, incPct, weightKg) * (dt / 60);
    } else {
      accDist += origDistDelta[i];
      accKcal += origKcalDelta[i];
    }
    out[i].dist = accDist;
    out[i].kcal = accKcal;
  }

  return out;
}

/** Prescribed Galloway 2:1 (30m) speed & incline ranges for the 2026-12-24 run affected by SmartTread v1.4 Hall deadlock. */
export const DEC_24_GALLOWAY_RANGES: readonly CardioSmoothRange[] = [
  { t0: 0, t1: 119, mph: 3.0, inclinePct: 1.0 },
  { t0: 120, t1: 239, mph: 5.5, inclinePct: 1.0 },
  { t0: 240, t1: 299, mph: 3.3, inclinePct: 1.0 },
  { t0: 300, t1: 419, mph: 5.5, inclinePct: 1.0 },
  { t0: 420, t1: 479, mph: 3.3, inclinePct: 1.0 },
  { t0: 480, t1: 599, mph: 5.5, inclinePct: 1.0 },
  { t0: 600, t1: 659, mph: 3.3, inclinePct: 1.0 },
  { t0: 660, t1: 779, mph: 5.5, inclinePct: 1.0 },
  { t0: 780, t1: 839, mph: 3.3, inclinePct: 1.0 },
  { t0: 840, t1: 959, mph: 5.5, inclinePct: 1.0 },
  { t0: 960, t1: 1019, mph: 3.3, inclinePct: 1.0 },
  { t0: 1020, t1: 1139, mph: 5.5, inclinePct: 1.0 },
  { t0: 1140, t1: 1199, mph: 3.3, inclinePct: 1.0 },
  { t0: 1200, t1: 1319, mph: 5.5, inclinePct: 1.0 },
  { t0: 1320, t1: 1379, mph: 3.3, inclinePct: 1.0 },
  { t0: 1380, t1: 1499, mph: 5.5, inclinePct: 1.0 },
  { t0: 1500, t1: 1559, mph: 3.3, inclinePct: 1.0 },
  { t0: 1560, t1: 1679, mph: 5.5, inclinePct: 1.0 },
  { t0: 1680, t1: 1739, mph: 3.3, inclinePct: 1.0 },
  { t0: 1740, t1: 1859, mph: 2.5, inclinePct: 0.0 },
];

const DEC_24_MIG_KEY = 'armory.mig.fix_2026_12_24_galloway.v1';

/**
 * One-time local IndexedDB repair for Dave's 2026-12-24 Galloway 2:1 (30m) (`my1nd6gmxxpm`):
 * restores prescribed speeds (3.0/5.5/3.3/2.5 mph) and 1.0% grade while preserving 100% of real Polar H10 HR,
 * re-integrates distance & kcal, updates rep notes (`0.9mph@` -> `5.5mph@`), and links Intervals activity `i227338490`.
 */
export async function repairDec24GallowayLocal(): Promise<boolean> {
  if (typeof localStorage === 'undefined' || typeof indexedDB === 'undefined') return false;
  if (localStorage.getItem(DEC_24_MIG_KEY)) return false;
  try {
    let meta = await getMeta('my1nd6gmxxpm');
    if (!meta) {
      const metas = await allMeta();
      meta = metas.find((m) => {
        if (m.equipment !== 'treadmill' || m.status !== 'saved' || m.programId !== 'tread-galloway-2-1-30') return false;
        const d = new Date(m.startEpochMs);
        const ymd = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
        return ymd === '2026-12-24' && (m.distanceM ?? 0) < 1500;
      });
    }
    if (!meta) {
      localStorage.setItem(DEC_24_MIG_KEY, 'not_found');
      return false;
    }
    const samples = await getSamples(meta.id);
    if (!samples.length) {
      localStorage.setItem(DEC_24_MIG_KEY, 'empty');
      return false;
    }
    const wt = getSettings().weightKg ?? 88.5;
    const repaired = smoothCardioSamples(samples, DEC_24_GALLOWAY_RANGES, wt);
    await replaceSamples(meta.id, repaired);
    const nextMeta = { ...meta };
    nextMeta.distanceM = Math.round(repaired[repaired.length - 1].dist);
    nextMeta.activityId = 'i227338490';
    if (nextMeta.notes && nextMeta.notes.includes('0.9mph@')) {
      nextMeta.notes = nextMeta.notes.split('0.9mph@').join('5.5mph@');
    }
    await putMeta(nextMeta, true);
    localStorage.setItem(DEC_24_MIG_KEY, '1');
    return true;
  } catch {
    return false;
  }
}
