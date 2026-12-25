import { rpmForWatts } from './airbikeCurve';
import type { Sample, WorkoutMeta } from '../types';

export interface AirbikeZ5Spec {
  programId: string;
  shortLabel: string;
  workSec: number;
  plannedSec: number;
  /** Expected late-rep end-30s HR fraction of HRmax for a dialed-in RPE 7–8 Z5 stimulus. */
  endHrFrac: number;
  defaultRpm: number;
}

/** Ordered longest-to-shortest work interval so duration monotonicity is easy to enforce. */
export const AIRBIKE_Z5_SPECS: readonly AirbikeZ5Spec[] = [
  { programId: 'n4x4', shortLabel: '4×4', workSec: 240, plannedSec: 1980, endHrFrac: 0.946, defaultRpm: 54 },
  { programId: 'v5x3', shortLabel: '5×3', workSec: 180, plannedSec: 1800, endHrFrac: 0.941, defaultRpm: 55 },
  { programId: 'p6x2', shortLabel: '6×2', workSec: 120, plannedSec: 1680, endHrFrac: 0.935, defaultRpm: 56 },
  { programId: 'b6030', shortLabel: '60/30', workSec: 60, plannedSec: 1980, endHrFrac: 0.925, defaultRpm: 56 },
];

const SPEC_BY_ID = new Map(AIRBIKE_Z5_SPECS.map((s) => [s.programId, s]));

const MAX_AGE_MS = 90 * 86_400_000;
const SLOPE_HALF_LIFE_MS = 30 * 86_400_000;
const FITNESS_HALF_LIFE_MS = 10 * 86_400_000;
const K_PRIOR_WATTS = 18.0;
const K_PRIOR_STRENGTH = 1.0;
const K_MIN_WATTS = 10.0;
const K_MAX_WATTS = 26.0;
const MIN_RPM = 42;
const MAX_RPM = 68;
const DEFAULT_RHR = 56;

export interface Z5Observation {
  startEpochMs: number;
  programId: string;
  workSec: number;
  lateAvgW: number;
  end30Hr: number;
  /** HR-Reserve normalized wattage at the 4×4 cardiac ceiling (`0.946 * hrMax`). */
  wNorm240Hr: number;
}

export interface Z5RelatedTarget {
  programId: string;
  shortLabel: string;
  currentTarget: number;
  nextTarget: number;
}

export interface Z5EstimateResult {
  /** Estimated current 4×4 baseline wattage at 94.6% HRmax. */
  w240: number;
  /** Fitted duration-sensitivity slope (W per ln(240 / workSec)), clamped to [10, 26] W. */
  slopeK: number;
  /** Estimated integer RPM target per AirBike Z5 programId. */
  targets: Record<string, number>;
  /** Raw unrounded watts & RPM per AirBike Z5 programId (for diagnostics/tests). */
  raw: Record<string, { watts: number; rpm: number }>;
  /** Sibling AirBike Z5 formats whose calibrated target differs from their currently stored target. */
  siblingUpdates: Z5RelatedTarget[];
}

export function isAirbikeZ5Program(programId: string): boolean {
  return SPEC_BY_ID.has(programId);
}

/**
 * Extracts a clean, settled Z5 physiological observation (late-rep average watts & end-of-rep HR)
 * from a saved or just-finished AirBike Z5 session. Filters out incomplete sessions, fatigued
 * redline outliers (`RPE >= 9` or `maxHr >= 98.5% HRmax`), and sub-Z5 calibration rides.
 */
export function extractAirbikeZ5Observation(args: {
  meta: Pick<WorkoutMeta, 'equipment' | 'programId' | 'startEpochMs' | 'seconds' | 'rpe'>;
  samples: readonly Sample[];
  hrMax: number;
  rhr?: number;
  rpeOverride?: number | null;
}): Z5Observation | null {
  const { meta, samples, hrMax } = args;
  const rhr = args.rhr ?? DEFAULT_RHR;
  if (meta.equipment !== 'airbike' || !samples.length || hrMax <= rhr + 40) return null;
  const spec = SPEC_BY_ID.get(meta.programId);
  if (!spec) return null;

  const dur = meta.seconds || samples.length;
  if (dur < spec.plannedSec * 0.8) return null;

  const rpe = args.rpeOverride !== undefined ? args.rpeOverride : meta.rpe;
  if (rpe != null && rpe >= 9) return null;

  let maxHr = 0;
  let validHrCount = 0;
  for (const s of samples) {
    if (s.hr > 30) {
      validHrCount++;
      if (s.hr > maxHr) maxHr = s.hr;
    }
  }
  if (validHrCount < 100 || maxHr >= Math.round(hrMax * 0.985)) return null;

  // Detect contiguous work blocks by power >= 190 W (dropping below 165 W ends a block).
  const minBlockLen = Math.max(40, spec.workSec - 25);
  const blocks: [number, number][] = [];
  let inWork = false;
  let startIdx = 0;
  for (let i = 0; i < samples.length; i++) {
    const w = samples[i].w || 0;
    if (w >= 190 && !inWork) {
      inWork = true;
      startIdx = i;
    } else if (w < 165 && inWork) {
      if (i - startIdx >= minBlockLen) blocks.push([startIdx, i - 1]);
      inWork = false;
    }
  }
  if (inWork && samples.length - startIdx >= minBlockLen) {
    blocks.push([startIdx, samples.length - 1]);
  }
  if (blocks.length < 2) return null;

  // Use the second half of work blocks where HR and target RPM have settled.
  const late = blocks.slice(Math.floor(blocks.length / 2));
  let wSum = 0;
  let wCnt = 0;
  let endHrSum = 0;
  let endHrCnt = 0;
  for (const [a, b] of late) {
    for (let i = a; i <= b; i++) {
      wSum += samples[i].w;
      wCnt++;
    }
    const tailStart = Math.max(a, b - 29);
    for (let i = tailStart; i <= b; i++) {
      if (samples[i].hr > 30) {
        endHrSum += samples[i].hr;
        endHrCnt++;
      }
    }
  }
  if (!wCnt || !endHrCnt) return null;
  const lateAvgW = wSum / wCnt;
  const end30Hr = endHrSum / endHrCnt;

  // Require real Z5 stimulus (>= 160 W and late-rep end HR >= 87.5% HRmax).
  if (lateAvgW < 160 || end30Hr < hrMax * 0.875) return null;

  const target240Hr = hrMax * AIRBIKE_Z5_SPECS[0].endHrFrac;
  const rawScale = (target240Hr - rhr) / Math.max(20, end30Hr - rhr);
  const scale = Math.max(0.9, Math.min(1.12, rawScale));

  return {
    startEpochMs: meta.startEpochMs,
    programId: spec.programId,
    workSec: spec.workSec,
    lateAvgW,
    end30Hr,
    wNorm240Hr: lateAvgW * scale,
  };
}

/**
 * Fits a recency-weighted Critical-Power / log-duration model across recent AirBike Z5 sessions
 * (`W(d) = W_240 + k * ln(240 / d)`) to estimate calibrated whole-RPM targets for every AirBike Z5
 * interval duration (`4×4`, `5×3`, `6×2`, `60/30`).
 */
export function estimateAirbikeZ5Targets(args: {
  observations: readonly Z5Observation[];
  storedTargets?: Record<string, number> | null;
  hrMax: number;
  rhr?: number;
  nowMs?: number;
  /** Exclude this programId from `siblingUpdates` (the workout just completed). */
  excludeProgramId?: string;
  /** Optional freshly chosen/adopted target for `excludeProgramId` so sibling bounds stay coherent. */
  anchorTarget?: { programId: string; rpm: number } | null;
}): Z5EstimateResult | null {
  const { observations, storedTargets, hrMax } = args;
  const rhr = args.rhr ?? DEFAULT_RHR;
  const nowMs = args.nowMs ?? Date.now();
  if (!observations.length || hrMax <= rhr + 40) return null;

  const recent = observations.filter((o) => {
    const age = nowMs - o.startEpochMs;
    return age >= -60_000 && age <= MAX_AGE_MS && o.wNorm240Hr > 120 && o.workSec > 0;
  });
  if (!recent.length) return null;

  const xs = recent.map((o) => Math.log(240 / o.workSec));
  const ys = recent.map((o) => o.wNorm240Hr);

  // Step 1: 30-day half-life ridge-shrunk regression for duration slope k (W per ln(240/d)).
  const wk = recent.map((o) => Math.pow(0.5, Math.max(0, nowMs - o.startEpochMs) / SLOPE_HALF_LIFE_MS));
  const wkSum = wk.reduce((a, b) => a + b, 0);
  const xBar = wk.reduce((a, w, i) => a + w * xs[i], 0) / wkSum;
  const yBar = wk.reduce((a, w, i) => a + w * ys[i], 0) / wkSum;
  let sxx = 0;
  let sxy = 0;
  for (let i = 0; i < recent.length; i++) {
    const dx = xs[i] - xBar;
    sxx += wk[i] * dx * dx;
    sxy += wk[i] * dx * (ys[i] - yBar);
  }
  const slopeK = Math.max(
    K_MIN_WATTS,
    Math.min(K_MAX_WATTS, (sxy + K_PRIOR_STRENGTH * K_PRIOR_WATTS) / (sxx + K_PRIOR_STRENGTH)),
  );

  // Step 2: 10-day half-life recency-weighted 4x4 baseline power (tracks rising fitness without lag).
  const wb = recent.map((o) => Math.pow(0.5, Math.max(0, nowMs - o.startEpochMs) / FITNESS_HALF_LIFE_MS));
  const wbSum = wb.reduce((a, b) => a + b, 0);
  const w240 = wb.reduce((a, w, i) => a + w * (ys[i] - slopeK * xs[i]), 0) / wbSum;

  const tgt240Hr = hrMax * AIRBIKE_Z5_SPECS[0].endHrFrac;
  const targets: Record<string, number> = {};
  const raw: Record<string, { watts: number; rpm: number }> = {};

  for (const spec of AIRBIKE_Z5_SPECS) {
    const wAt240Hr = w240 + slopeK * Math.log(240 / spec.workSec);
    const fmtHr = hrMax * spec.endHrFrac;
    const wEst = wAt240Hr * ((fmtHr - rhr) / (tgt240Hr - rhr));
    const rpmRaw = rpmForWatts(wEst);
    let rpm = Math.max(MIN_RPM, Math.min(MAX_RPM, Math.round(rpmRaw)));

    // Guard against abrupt single-session jumps relative to currently stored target (-1 / +2 RPM max).
    const cur = storedTargets?.[spec.programId];
    if (typeof cur === 'number' && Number.isFinite(cur) && cur > 0) {
      rpm = Math.max(cur - 1, Math.min(cur + 2, rpm));
    }

    raw[spec.programId] = { watts: Math.round(wEst * 10) / 10, rpm: Math.round(rpmRaw * 100) / 100 };
    targets[spec.programId] = rpm;
  }

  // Respect the athlete's explicit anchor target on the session they just rode (if provided).
  if (args.anchorTarget && SPEC_BY_ID.has(args.anchorTarget.programId)) {
    targets[args.anchorTarget.programId] = Math.max(MIN_RPM, Math.min(MAX_RPM, Math.round(args.anchorTarget.rpm)));
  }

  // Enforce non-decreasing monotonic RPM from longest interval (4x4) to shortest (60/30).
  for (let i = 1; i < AIRBIKE_Z5_SPECS.length; i++) {
    const prevId = AIRBIKE_Z5_SPECS[i - 1].programId;
    const curId = AIRBIKE_Z5_SPECS[i].programId;
    if (targets[curId] < targets[prevId]) {
      targets[curId] = targets[prevId];
    }
  }

  const siblingUpdates: Z5RelatedTarget[] = [];
  for (const spec of AIRBIKE_Z5_SPECS) {
    if (spec.programId === args.excludeProgramId) continue;
    const stored = storedTargets?.[spec.programId];
    const currentTarget = typeof stored === 'number' && Number.isFinite(stored) && stored > 0
      ? Math.round(stored)
      : spec.defaultRpm;
    const nextTarget = targets[spec.programId];
    if (nextTarget !== currentTarget) {
      siblingUpdates.push({
        programId: spec.programId,
        shortLabel: spec.shortLabel,
        currentTarget,
        nextTarget,
      });
    }
  }

  return {
    w240: Math.round(w240 * 10) / 10,
    slopeK: Math.round(slopeK * 10) / 10,
    targets,
    raw,
    siblingUpdates,
  };
}
