import { acsmTreadmillKcalPerMin } from '../ble/telemetry';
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
