import { acsmTreadmillKcalPerMin } from '../ble/telemetry';
import {
  fetchActivity,
  fetchActivityStreams,
  type IntervalsActivityFull,
  type IntervalsActivityStreams,
} from '../intervals/api';
import { allMeta, getMeta, getSamples, putMeta, replaceSamples } from '../store/db';
import { getSettings, updateSettings } from '../store/settings';
import type { Sample, WorkoutMeta } from '../types';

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

export interface CardioHrSmoothRange {
  /** Inclusive start timestamp `t` (seconds) to smooth. */
  t0: number;
  /** Inclusive end timestamp `t` (seconds) to smooth. */
  t1: number;
  /** Optional constant target HR (bpm) across `[t0, t1]`; when omitted, linearly interpolates valid (> 30 bpm) anchor beats. */
  hr?: number;
}

export interface CardioRepairSpec {
  workoutId: string;
  smoothRanges?: CardioSmoothRange[];
  /** Optional HR dropout / strap-glitch ranges to normalize inside the 1 Hz Sample stream. */
  hrRanges?: CardioHrSmoothRange[];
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

/**
 * Smooths dropped/zeroed or strap-glitch HR windows inside a 1 Hz cardio Sample stream
 * while leaving power, cadence, speed, distance, kcal, and all untouched HR seconds intact.
 */
export function smoothCardioHr(
  samples: readonly Sample[],
  ranges: readonly CardioHrSmoothRange[],
): Sample[] {
  if (!samples.length) return [];
  const out: Sample[] = samples
    .map((s) => ({ ...s }))
    .sort((a, b) => a.t - b.t);

  for (const r of ranges) {
    if (!r || !Number.isFinite(r.t0) || !Number.isFinite(r.t1) || r.t1 < r.t0) continue;

    let prevHr: number | null = null;
    let nextHr: number | null = null;
    for (let i = 0; i < out.length; i++) {
      const s = out[i];
      if (s.t < r.t0 && s.hr > 30) prevHr = s.hr;
      else if (s.t > r.t1 && s.hr > 30) {
        nextHr = s.hr;
        break;
      }
    }

    const explicitHr = r.hr != null && Number.isFinite(r.hr) && r.hr > 30 ? r.hr : null;
    const hr0 = explicitHr ?? prevHr ?? nextHr;
    const hr1 = explicitHr ?? nextHr ?? prevHr;
    if (hr0 == null || hr1 == null) continue;

    const span = Math.max(0, r.t1 - r.t0);
    for (let i = 0; i < out.length; i++) {
      const s = out[i];
      if (s.t < r.t0 || s.t > r.t1) continue;
      const frac = span > 0 ? (s.t - r.t0 + 1) / (span + 2) : 0.5;
      s.hr = Math.round(hr0 + (hr1 - hr0) * frac);
    }
  }

  return out;
}

/** Verified Polar H10 BLE dropout & strap-contact glitch windows on the 2026-12-25 AirBike Norwegian 4×4 (`my3ii3bdejhh`). */
export const DEC_25_AIRBIKE_HR_RANGES: readonly CardioHrSmoothRange[] = [
  { t0: 604, t1: 617 },   // Rep 2 start contact wobble (125 -> 132 bpm; removes 116 dip + 14 bpm 2s jump)
  { t0: 931, t1: 939 },   // Recovery 2 BLE dropout (144 -> 137 bpm; fills HR=0 at 934..936)
  { t0: 1133, t1: 1172 }, // Block 3 BLE dropout + post-reconnect dip (169 -> 169 bpm; fills HR=0 at 1136..1138 & 168->162 trough)
];

const DEC_25_MIG_KEY = 'armory.mig.fix_2026_12_25_airbike_hr.v1';
const DEC_25_ACTIVITY_ID = 'i227811058';

/**
 * One-time local IndexedDB repair for Dave's 2026-12-25 AirBike Z5 Norwegian 4×4 (`my3ii3bdejhh`):
 * smooths the three Polar H10 BLE dropout/contact windows while keeping 100% of power, cadence,
 * distance, and untouched HR seconds intact, updates avgHr/maxHr, links Intervals activity `i227811058`,
 * marks it consumed so queue sync cannot double-match it, and clears stale Intervals analytics cache.
 */
export async function repairDec25AirbikeHrLocal(): Promise<boolean> {
  if (typeof localStorage === 'undefined' || typeof indexedDB === 'undefined') return false;
  if (localStorage.getItem(DEC_25_MIG_KEY)) return false;
  try {
    let meta = await getMeta('my3ii3bdejhh');
    if (!meta) {
      const metas = await allMeta();
      meta = metas.find((m) => {
        if (m.equipment !== 'airbike' || m.status !== 'saved' || m.programId !== 'n4x4') return false;
        const d = new Date(m.startEpochMs);
        const ymd = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
        return ymd === '2026-12-25';
      });
    }
    if (!meta) {
      localStorage.setItem(DEC_25_MIG_KEY, 'not_found');
      return false;
    }
    const samples = await getSamples(meta.id);
    if (!samples.length) {
      localStorage.setItem(DEC_25_MIG_KEY, 'empty');
      return false;
    }
    const repaired = smoothCardioHr(samples, DEC_25_AIRBIKE_HR_RANGES);
    await replaceSamples(meta.id, repaired);
    let hrSum = 0;
    let hrCnt = 0;
    let hrMax = 0;
    for (const s of repaired) {
      if (s.hr > 30) {
        hrSum += s.hr;
        hrCnt++;
        if (s.hr > hrMax) hrMax = s.hr;
      }
    }
    const nextMeta = { ...meta };
    if (hrCnt > 0) {
      nextMeta.avgHr = hrSum / hrCnt;
      nextMeta.maxHr = hrMax;
    }
    nextMeta.activityId = DEC_25_ACTIVITY_ID;
    await putMeta(nextMeta, true);

    const cur = getSettings();
    const prevConsumed = cur.queue.consumedIds ?? [];
    if (!prevConsumed.includes(DEC_25_ACTIVITY_ID)) {
      updateSettings({
        queue: { ...cur.queue, consumedIds: [...prevConsumed, DEC_25_ACTIVITY_ID].slice(-40) },
      });
    }
    try {
      localStorage.removeItem('armory.intervals.analytics.v1');
    } catch {
      // ignore storage errors
    }
    localStorage.setItem(DEC_25_MIG_KEY, '1');
    return true;
  } catch {
    return false;
  }
}

export interface CoachPullIntervals {
  /** Local Armory Fit workout ID (e.g. "my3ii3bdejhh"). Optional if matching by `oldActivityId`. */
  workoutId?: string;
  /** Existing local `meta.activityId` to match when `workoutId` is omitted. */
  oldActivityId?: string;
  /** Intervals.icu activity ID to pull clean 1 Hz streams & stats from. */
  activityId: string;
  /** Optional explicit replacement for `meta.notes`. */
  notes?: string;
  /** Optional `[from, to]` substring replacement applied to `meta.notes`. */
  notesReplace?: [string, string];
  /** Optional explicit override for `meta.name`. */
  name?: string;
  /** Optional explicit override for `meta.rpe` (3–10). */
  rpe?: number;
}

/**
 * Merges 1 Hz Intervals.icu streams (`time`, `watts`, `cadence`, `heartrate`, `distance`,
 * `velocity_smooth`, `altitude`) onto an existing local Sample array, preserving local-only
 * fields (`tr` target RPM, indoor treadmill `inc` grade, and GPS `lat`/`lon`/`alt`) where present.
 */
export function mergeIntervalsStreamsIntoSamples(
  existing: readonly Sample[],
  streams: IntervalsActivityStreams,
  meta: Pick<WorkoutMeta, 'equipment' | 'outdoor'>,
  weightKg = 88.5,
): Sample[] {
  const timeArr = Array.isArray(streams?.time) ? streams.time : [];
  if (!timeArr.length) return [];

  const bySec = new Map<number, Sample>();
  for (const s of existing) bySec.set(Math.round(s.t), s);

  const hasW = Array.isArray(streams.watts) && streams.watts.length > 0;
  const hasCad = Array.isArray(streams.cadence) && streams.cadence.length > 0;
  const hasHr = Array.isArray(streams.heartrate) && streams.heartrate.length > 0;
  const hasDist = Array.isArray(streams.distance) && streams.distance.length > 0;
  const hasVel = Array.isArray(streams.velocity_smooth) && streams.velocity_smooth.length > 0;
  const hasAlt = Array.isArray(streams.altitude) && streams.altitude.length > 0;

  const isTreadmill = meta.equipment === 'treadmill';
  const isBike = meta.equipment === 'airbike' || meta.equipment === 'spin';

  const out: Sample[] = [];
  let accDist = 0;
  let accKcal = 0;
  let prevT: number | null = null;

  for (let i = 0; i < timeArr.length; i++) {
    const rawT = timeArr[i];
    if (typeof rawT !== 'number' || !Number.isFinite(rawT)) continue;
    const t = Math.max(0, Math.round(rawT));
    const dt = prevT == null ? 1 : Math.max(1, t - prevT);
    prevT = t;

    const old = bySec.get(t);

    const wRaw = hasW ? streams.watts![i] : null;
    const w = wRaw != null && Number.isFinite(wRaw) ? Math.max(0, wRaw) : (hasW ? 0 : (old?.w ?? 0));

    let cad = old?.cad ?? 0;
    if (hasCad) {
      const cRaw = streams.cadence![i];
      if (cRaw != null && Number.isFinite(cRaw) && cRaw >= 0) {
        // TCX RunCadence is stored in strides/min (half steps/min); preserve spm scale on treadmill runs.
        cad = isTreadmill && cRaw > 0 && cRaw < 110 && (old?.cad ?? 0) > 120
          ? Math.round(cRaw * 2)
          : cRaw;
      } else {
        cad = 0;
      }
    }

    let hr = old?.hr ?? 0;
    if (hasHr) {
      const hRaw = streams.heartrate![i];
      hr = hRaw != null && Number.isFinite(hRaw) && hRaw > 30 ? Math.round(hRaw) : 0;
    }

    let spd: number | undefined = old?.spd;
    if (isTreadmill) {
      const vRaw = hasVel ? streams.velocity_smooth![i] : null;
      if (vRaw != null && Number.isFinite(vRaw) && vRaw >= 0) {
        spd = Number((vRaw * 3.6).toFixed(2));
      } else if (hasDist && i > 0) {
        const dNow = streams.distance![i];
        const dPrev = streams.distance![i - 1];
        if (dNow != null && dPrev != null && Number.isFinite(dNow) && Number.isFinite(dPrev)) {
          spd = Number((Math.max(0, dNow - dPrev) / dt * 3.6).toFixed(2));
        }
      }
    }

    const inc: number | undefined = old?.inc;

    const dRaw = hasDist ? streams.distance![i] : null;
    if (dRaw != null && Number.isFinite(dRaw) && dRaw >= 0) {
      accDist = Math.max(accDist, dRaw);
    } else if (isTreadmill && spd != null && spd > 0.2) {
      accDist += (spd / 3.6) * dt;
    } else if (old && Number.isFinite(old.dist)) {
      accDist = Math.max(accDist, old.dist);
    }

    if (isBike) {
      accKcal += (w / 1000) * dt;
    } else if (isTreadmill) {
      accKcal += acsmTreadmillKcalPerMin(spd ?? 0, inc ?? 0, weightKg) * (dt / 60);
    } else if (old && Number.isFinite(old.kcal)) {
      accKcal = Math.max(accKcal, old.kcal);
    }

    const altRaw = hasAlt ? streams.altitude![i] : null;
    const alt = old?.alt !== undefined
      ? old.alt
      : (meta.outdoor && altRaw != null && Number.isFinite(altRaw) ? Number(altRaw.toFixed(1)) : undefined);

    out.push({
      t,
      w,
      cad,
      hr,
      dist: accDist,
      kcal: accKcal,
      tr: old?.tr ?? 0,
      ...(spd !== undefined ? { spd } : {}),
      ...(inc !== undefined ? { inc } : {}),
      ...(old?.lat !== undefined && old?.lon !== undefined ? { lat: old.lat, lon: old.lon } : {}),
      ...(alt !== undefined ? { alt } : {}),
    });
  }

  return out;
}

/** Recomputes `WorkoutMeta` summary aggregates from a 1 Hz sample stream and optional Intervals.icu metadata. */
export function recomputeCardioMetaFromSamples(
  meta: WorkoutMeta,
  samples: readonly Sample[],
  opts: {
    activityId?: string;
    act?: IntervalsActivityFull | null;
    name?: string;
    rpe?: number;
    notes?: string;
    notesReplace?: [string, string];
  } = {},
): WorkoutMeta {
  const next: WorkoutMeta = { ...meta };
  if (samples.length > 0) {
    let wSum = 0;
    let maxW = 0;
    let kj = 0;
    let hrSum = 0;
    let hrCnt = 0;
    let maxHr = 0;
    for (const s of samples) {
      wSum += s.w;
      kj += s.w / 1000;
      if (s.w > maxW) maxW = s.w;
      if (s.hr > 30) {
        hrSum += s.hr;
        hrCnt++;
        if (s.hr > maxHr) maxHr = s.hr;
      }
    }
    next.seconds = samples.length;
    next.kj = kj;
    next.avgW = wSum / samples.length;
    next.maxW = maxW;
    if (hrCnt > 0) {
      next.avgHr = hrSum / hrCnt;
      next.maxHr = maxHr;
    }
    const lastDist = samples[samples.length - 1].dist;
    if (next.distanceM != null || next.equipment === 'treadmill' || next.outdoor) {
      next.distanceM = Math.round(lastDist * 10) / 10;
    }
  }
  if (opts.activityId) {
    next.activityId = opts.activityId;
    next.upload = 'done';
    next.patched = true;
    next.lastError = null;
  }
  if (typeof opts.name === 'string' && opts.name.trim()) {
    next.name = opts.name.trim();
  } else if (opts.act?.name && !next.name) {
    next.name = opts.act.name;
  }
  if (typeof opts.rpe === 'number' && Number.isFinite(opts.rpe) && opts.rpe >= 3 && opts.rpe <= 10) {
    next.rpe = Math.round(opts.rpe);
  } else if (typeof opts.act?.icu_rpe === 'number' && opts.act.icu_rpe >= 3 && opts.act.icu_rpe <= 10) {
    next.rpe = Math.round(opts.act.icu_rpe);
  }
  if (typeof opts.notes === 'string') {
    next.notes = opts.notes;
  } else if (opts.notesReplace && next.notes) {
    const [from, to] = opts.notesReplace;
    if (from) next.notes = next.notes.split(from).join(to);
  }
  return next;
}

/**
 * Pulls clean 1 Hz streams & metadata from an Intervals.icu activity into the matching local
 * Armory Fit cardio workout (IndexedDB `workouts_meta` + `workout_samples`), marks the activityId
 * consumed in `queue.consumedIds`, and invalidates the cached Intervals analytics list.
 */
export async function pullCardioFromIntervals(spec: CoachPullIntervals): Promise<{ meta: WorkoutMeta; samples: Sample[] } | null> {
  const actId = (spec.activityId || '').trim();
  if (!actId) return null;

  let meta: WorkoutMeta | undefined;
  if (spec.workoutId) meta = await getMeta(spec.workoutId);
  if (!meta && spec.oldActivityId) {
    const all = await allMeta();
    meta = all.find((m) => m.activityId === spec.oldActivityId);
  }
  if (!meta) {
    const all = await allMeta();
    meta = all.find((m) => m.activityId === actId);
  }
  if (!meta) return null;

  const [act, streams, existing] = await Promise.all([
    fetchActivity(actId).catch(() => null),
    fetchActivityStreams(actId, ['time', 'watts', 'cadence', 'heartrate', 'distance', 'velocity_smooth', 'altitude']),
    getSamples(meta.id),
  ]);
  if (!streams.time.length) {
    throw new Error(`Intervals.icu activity ${actId} returned no 1 Hz time stream`);
  }

  const wt = getSettings().weightKg ?? 88.5;
  const merged = mergeIntervalsStreamsIntoSamples(existing, streams, meta, wt);
  if (!merged.length) return null;

  await replaceSamples(meta.id, merged);
  const nextMeta = recomputeCardioMetaFromSamples(meta, merged, {
    activityId: actId,
    act,
    name: spec.name,
    rpe: spec.rpe,
    notes: spec.notes,
    notesReplace: spec.notesReplace,
  });
  await putMeta(nextMeta, true);

  const cur = getSettings();
  const prevConsumed = cur.queue.consumedIds ?? [];
  if (!prevConsumed.includes(actId)) {
    updateSettings({
      queue: { ...cur.queue, consumedIds: [...prevConsumed, actId].slice(-40) },
    });
  }
  if (typeof localStorage !== 'undefined') {
    try {
      localStorage.removeItem('armory.intervals.analytics.v1');
    } catch {
      // ignore storage errors
    }
  }
  return { meta: nextMeta, samples: merged };
}
