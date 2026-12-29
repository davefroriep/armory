import { Emitter } from '../emitter';
import { pandolfKcalPerMin } from '../domain/ruckHud';

/** Live values from whichever source is active (real BLE or the simulator). */
export interface Live {
  dev: 'airbike' | 'spin' | 'treadmill';
  hr: number;
  hrAt: number;
  w: number;
  cad: number;
  /** Cumulative counters straight from the bike (session deltas are computed by the recorder). */
  dist: number;
  kcal: number;
  spd: number;
  incline: number;
  fan: number;
  rfan: number;
  pls: number;
  dt: number;
  ratio: number;
  lvl: number;
  tlvl: number;
  tgtW: number;
  mode: number;
  pot: number;
  pos: number;
  bikeAt: number;
  bleBikeAt: number;
}

export const live: Live = {
  dev: 'airbike',
  hr: 0, hrAt: 0, w: 0, cad: 0, dist: 0, kcal: 0, spd: 0, incline: 0,
  fan: 0, rfan: 0, pls: 0, dt: 0, ratio: 11.11,
  lvl: 0, tlvl: 0, tgtW: 0, mode: 0, pot: 0, pos: 0, bikeAt: 0, bleBikeAt: 0,
};

export const HR_STALE_MS = 5000;
export const BIKE_STALE_MS = 2000;
export const TREADMILL_STALE_MS = 4000;

export const hrFresh = (now = Date.now()) => now - live.hrAt < HR_STALE_MS && live.hr > 0;
export const bikeFresh = (now = Date.now()) =>
  now - live.bikeAt < (live.dev === 'treadmill' ? TREADMILL_STALE_MS : BIKE_STALE_MS);
export const treadmillBleFresh = (now = Date.now()) => now - live.bleBikeAt < TREADMILL_STALE_MS;

/** Fires for every 5 Hz bike frame. */
export const bikeFrame = new Emitter<Live>();
/** Fires when any connection state changes (HR / bike / simulator). */
export const linkStatus = new Emitter();

/** Timestamped H10 beats, so a stalled UI timer can be back-filled from what the sensor really sent. */
export interface HrPoint {
  at: number;
  hr: number;
}
const HR_LOG_MAX = 14400; // 4 h at 1 Hz
const hrLog: HrPoint[] = [];
/** A recorded second takes the nearest beat within this window; otherwise it is a gap (0), never a guess. */
export const HR_MATCH_MS = 3000;

/** Fires for every heart-rate notification (BLE callbacks keep running while the screen is off). */
export const hrBeat = new Emitter();

export function pushHr(hr: number, at = Date.now()): void {
  live.hr = hr;
  live.hrAt = at;
  hrLog.push({ at, hr });
  if (hrLog.length > HR_LOG_MAX) hrLog.splice(0, HR_LOG_MAX / 4);
  hrBeat.emit();
}

/** Merge native-buffered Polar H10 beats chronologically into `hrLog` (deduped within 250 ms). */
export function mergeNativeHr(points: HrPoint[]): number {
  if (!points.length) return 0;
  const incoming = points
    .filter((p) => p.hr > 0 && Number.isFinite(p.at) && p.at > 0)
    .sort((a, b) => a.at - b.at);
  if (!incoming.length) return 0;

  let added = 0;
  const merged: HrPoint[] = [];
  let i = 0;
  let j = 0;
  const pushUnique = (pt: HrPoint, isNativePt: boolean) => {
    const prev = merged[merged.length - 1];
    if (prev && Math.abs(pt.at - prev.at) <= 250) return;
    merged.push(pt);
    if (isNativePt) added++;
  };
  while (i < hrLog.length && j < incoming.length) {
    if (hrLog[i].at <= incoming[j].at) pushUnique(hrLog[i++], false);
    else pushUnique(incoming[j++], true);
  }
  while (i < hrLog.length) pushUnique(hrLog[i++], false);
  while (j < incoming.length) pushUnique(incoming[j++], true);

  if (merged.length > HR_LOG_MAX) {
    merged.splice(0, merged.length - HR_LOG_MAX);
  }
  hrLog.length = 0;
  hrLog.push(...merged);

  const newest = incoming[incoming.length - 1];
  if (newest && newest.at > live.hrAt) {
    live.hr = newest.hr;
    live.hrAt = newest.at;
  }
  return added;
}

/** Updates machine freshness timestamps from native-buffered buckets so foreground resume doesn't false-trip watchdogs. */
export function mergeNativeBikeFreshness(
  buckets: readonly { secMs: number; dev: 'airbike' | 'spin' | 'treadmill' }[],
): void {
  if (!buckets.length) return;
  let newestAt = 0;
  for (const b of buckets) {
    if (Number.isFinite(b.secMs) && b.secMs > newestAt) newestAt = b.secMs;
  }
  if (newestAt > live.bikeAt) live.bikeAt = newestAt;
  if (newestAt > live.bleBikeAt) live.bleBikeAt = newestAt;
}

/** Heart rate (bpm) from the beat nearest to `atMs`, or 0 when no beat is within `HR_MATCH_MS`. */
export function hrAtTime(atMs: number): number {
  let lo = 0;
  let hi = hrLog.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (hrLog[mid].at < atMs) lo = mid + 1;
    else hi = mid;
  }
  let best: HrPoint | null = null;
  for (const i of [lo - 1, lo]) {
    const p = hrLog[i];
    if (p && (!best || Math.abs(p.at - atMs) < Math.abs(best.at - atMs))) best = p;
  }
  return best && Math.abs(best.at - atMs) <= HR_MATCH_MS && best.hr > 0 ? best.hr : 0;
}

/** Recent valid H10 beats within `windowMs` ending at `now`. */
export function recentHrPoints(windowMs: number, now = Date.now()): HrPoint[] {
  const cutoff = now - windowMs;
  const out: HrPoint[] = [];
  for (let i = hrLog.length - 1; i >= 0; i--) {
    const p = hrLog[i];
    if (p.at < cutoff) break;
    if (p.hr > 0 && p.at <= now) out.push(p);
  }
  out.reverse();
  return out;
}

/** Contiguous current strap-session beats, breaking at any silence > `gapMs` (default 60s), resampled to <=1 per second. */
export function currentStrapBeats(gapMs = 60_000): HrPoint[] {
  if (!hrLog.length) return [];
  const raw: HrPoint[] = [];
  let prevAt = hrLog[hrLog.length - 1].at;
  for (let i = hrLog.length - 1; i >= 0; i--) {
    const p = hrLog[i];
    if (prevAt - p.at > gapMs) break;
    if (p.hr > 0) raw.push(p);
    prevAt = p.at;
  }
  raw.reverse();
  const out: HrPoint[] = [];
  let lastSec = -1;
  for (const p of raw) {
    const sec = Math.floor(p.at / 1000);
    if (sec !== lastSec) {
      out.push(p);
      lastSec = sec;
    } else {
      out[out.length - 1] = p;
    }
  }
  return out;
}

/** Test hook. */
export function clearHrLog(): void {
  hrLog.length = 0;
}

let spinDistM = 0;
let spinKcal = 0;
let spinLastAt = 0;

/** Reset virtual odometer accumulators (useful when starting a Spin ride or in tests). */
export function resetSpinOdometer(): void {
  spinDistM = 0;
  spinKcal = 0;
  spinLastAt = 0;
}

export function pushBike(f: {
  w: number; cad: number; dist: number; kcal: number; spd: number;
  fan?: number; rfan?: number; pls?: number; dt?: number; ratio?: number;
  dev?: 'airbike' | 'spin'; lvl?: number; tlvl?: number; tgt_w?: number; mode?: number; pot?: number; pos?: number;
}, now = Date.now()): void {
  const dev = f.dev ?? 'airbike';
  live.dev = dev;
  live.w = f.w;
  live.cad = f.cad;
  if (dev === 'spin' && f.dist <= 0 && f.kcal <= 0) {
    const dtMs = spinLastAt && now > spinLastAt ? now - spinLastAt : 0;
    const dtSec = dtMs > 0 && dtMs <= 5000 ? Math.min(dtMs / 1000, 3.0) : 0;
    spinLastAt = now;
    const pedaling = f.cad > 2 && f.w > 0;
    const vMps = pedaling ? Math.cbrt(f.w / 0.23) : 0;
    if (dtSec > 0 && pedaling) {
      spinDistM += vMps * dtSec;
      spinKcal += (f.w / 1000) * dtSec; // Spin Bike convention: 1 kJ = 1 kcal
    }
    live.spd = vMps * 3.6;
    live.dist = spinDistM;
    live.kcal = spinKcal;
  } else {
    live.dist = f.dist;
    live.kcal = f.kcal;
    live.spd = f.spd;
  }
  if (f.fan !== undefined) live.fan = f.fan;
  if (f.rfan !== undefined) live.rfan = f.rfan;
  if (f.pls !== undefined) live.pls = f.pls;
  if (f.dt !== undefined) live.dt = f.dt;
  if (f.ratio !== undefined) live.ratio = f.ratio;
  if (f.lvl !== undefined) live.lvl = f.lvl;
  if (f.tlvl !== undefined) live.tlvl = f.tlvl;
  if (f.tgt_w !== undefined) live.tgtW = f.tgt_w;
  if (f.mode !== undefined) live.mode = f.mode;
  if (f.pot !== undefined) live.pot = f.pot;
  if (f.pos !== undefined) live.pos = f.pos;
  live.bikeAt = now;
  live.bleBikeAt = now;
  bikeFrame.emit(live);
}

let treadDistM = 0;
let treadKcal = 0;
let treadLastAt = 0;
let treadmillPackKg = 0;

/** Sets active external pack mass (kg) for Pandolf load-carriage calorie estimation during Indoor Ruck. */
export function setTreadmillPackKg(kg: number): void {
  treadmillPackKg = Number.isFinite(kg) && kg > 0 ? kg : 0;
}

export function getTreadmillPackKg(): number {
  return treadmillPackKg;
}

/** Reset treadmill odometer & calorie accumulators (on disconnect/reset or in tests). */
export function resetTreadmillOdometer(): void {
  treadDistM = 0;
  treadKcal = 0;
  treadLastAt = 0;
}

/** ACSM running/walking treadmill metabolic rate in kcal/min (walk < 2.0 m/s, run >= 2.0 m/s). */
export function acsmTreadmillKcalPerMin(spdKmh: number, inclinePct: number, weightKg = 88.5): number {
  if (!Number.isFinite(spdKmh) || spdKmh <= 0.2) return 0;
  const vMps = spdKmh / 3.6;
  const wt = weightKg > 30 ? weightKg : 88.5;
  const grade = Math.max(0, inclinePct) / 100;
  const vMpm = vMps * 60;
  const vo2 = vMps < 2.0
    ? 3.5 + 0.1 * vMpm + 1.8 * vMpm * grade
    : 3.5 + 0.2 * vMpm + 0.9 * vMpm * grade;
  return (vo2 * wt) / 200;
}

/** Pushes a 1 Hz Horizon T101 Pod FTMS (+ optional RSC cadence) or manual treadmill frame and integrates distance + ACSM/Pandolf kcal. */
export function pushTreadmill(
  f: { spdKmh: number; inclinePct: number; cadenceSpm?: number; weightKg?: number; packKg?: number },
  now = Date.now(),
  source: 'ble' | 'lan' | 'manual' = 'ble',
): void {
  const dtMs = treadLastAt && now > treadLastAt ? now - treadLastAt : 0;
  const dtSec = dtMs > 0 && dtMs <= 8000 ? Math.min(dtMs / 1000, 5.0) : 0;
  treadLastAt = now;

  const spdKmh = Math.max(0, f.spdKmh);
  const inclinePct = Number.isFinite(f.inclinePct) ? f.inclinePct : 0;
  const packKg = f.packKg !== undefined ? (Number.isFinite(f.packKg) && f.packKg > 0 ? f.packKg : 0) : treadmillPackKg;
  if (dtSec > 0 && spdKmh > 0.2) {
    const vMps = spdKmh / 3.6;
    const wt = f.weightKg && f.weightKg > 30 ? f.weightKg : 88.5;
    treadDistM += vMps * dtSec;
    if (packKg > 0) {
      treadKcal += pandolfKcalPerMin({ bodyKg: wt, packKg, spdKmh, inclinePct }) * (dtSec / 60);
    } else {
      treadKcal += acsmTreadmillKcalPerMin(spdKmh, inclinePct, wt) * (dtSec / 60);
    }
  }

  live.dev = 'treadmill';
  live.w = 0;
  live.spd = spdKmh;
  live.incline = inclinePct;
  if (f.cadenceSpm !== undefined) live.cad = f.cadenceSpm;
  live.dist = treadDistM;
  live.kcal = treadKcal;
  live.bikeAt = now;
  if (source === 'ble') live.bleBikeAt = now;
  bikeFrame.emit(live);
}
