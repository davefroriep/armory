import { fmtMiles, fmtPace, paceSecPerMile } from '../domain/gps';
import { computeRuckMileSplits, computeRuckVertGainFt } from '../domain/ruckHud';
import {
  projectLatLonToViewport,
  projectRoute,
  routeFromSamples,
  routeStrokesFromSamples,
  type RouteStroke,
} from '../domain/route';
import { programById, targetWatts, type PhaseKind, type Segment } from '../domain/programs';
import { EQUIPMENT_LABEL, type Sample, type WorkoutMeta } from '../types';
import { DEFAULT_HR_MAX, hrZone, ZONE_COLOR } from '../ui/hr';
import type { MapBackdrop, RuckRouteColorMode } from './mapTiles';

export type CardioShareMode = 'z5' | 'z2' | 'hiit' | 'free' | 'hr' | 'run';
export type CardioBar = [t0: number, t1: number, watts: number, kind: PhaseKind];
export type RunSpeedBar = [t0: number, t1: number, mph: number, kind: PhaseKind];

export interface RunSplitItem {
  n: number;
  mph: number;
  paceSec: number | null;
  peakHr: number;
  sec: number;
  recSec: number | null;
  recMph: number | null;
  recPeakHr: number | null;
  recEndHr: number | null;
}

export interface RunMileSplit {
  mile: number;
  paceSec: number;
  paceText: string;
  mph: number;
  avgHr: number;
  avgInc: number | null;
}

export interface RunHalfSplit {
  mph: number;
  paceSec: number | null;
  hr: number;
}

export interface CardioSplitItem {
  n: number;
  w: number;
  peakHr: number;
  sec: number;
  recSec: number | null;
  recW: number | null;
  recPeakHr: number | null;
  recEndHr: number | null;
}

export interface BillatSetCard {
  label: string;
  w: number;
  floatW?: number;
  peakHr?: number;
  range?: string;
  hrFrom?: number;
  hrTo?: number;
}

export interface HalfSplit {
  w: number;
  hr: number;
  ef: number;
}

export interface CardioShareModel {
  id: string;
  mode: CardioShareMode;
  badge: string;
  title: string;
  date: string;
  durationSec: number;
  kj: number;
  kcal: number | null;
  rpe: number | null;
  avgCad: number;
  avgW: number;
  npW: number;
  maxW: number;
  workAvgW: number | null;
  restAvgW: number | null;
  avgHr: number;
  maxHr: number;
  peakHrT: number;
  hasHr: boolean;
  hrMaxCfg: number;
  ftp: number;
  targetW: number | null;
  decoupling: number | null;
  ef: number | null;
  z2PowerPct: number | null;
  z2PowerSec: number | null;
  half1: HalfSplit | null;
  half2: HalfSplit | null;
  hrZones: [number, number, number, number, number];
  bars: CardioBar[];
  hrPts: [number, number][];
  splits: CardioSplitItem[];
  billatSets: BillatSetCard[];
  isBillat: boolean;
  packLb: number | null;
  hiitBestW: number | null;
  /** GPS ruck: metres walked (null when no GPS). */
  distanceM: number | null;
  /** GPS ruck: thinned route points [lat, lon]. */
  route: [number, number][];
  /** GPS ruck: pause-split strokes for multi-letter GPS art. */
  routeStrokes: RouteStroke[];
  isIndoorRuck: boolean;
  isOutdoorRun: boolean;
  isRun: boolean;
  vertGainFt: number;
  avgInclinePct: number | null;
  runZone: 'Z2' | 'Z5' | null;
  isGalloway: boolean;
  avgMph: number;
  maxMph: number;
  avgPaceSec: number | null;
  runBars: RunSpeedBar[];
  runWorkAvgMph: number | null;
  runRestAvgMph: number | null;
  runWorkReps: number;
  runWorkPeakHrAvg: number | null;
  runRecDropAvg: number | null;
  runTargetWorkMph: number | null;
  runSplits: RunSplitItem[];
  runMileSplits: RunMileSplit[];
  runHalf1: RunHalfSplit | null;
  runHalf2: RunHalfSplit | null;
  runDecoupling: number | null;
}

export interface CardioShareDrawOpts {
  mapBackdrop?: MapBackdrop | null;
  routeColorMode?: RuckRouteColorMode;
}

export interface BuildCardioShareArgs {
  meta: WorkoutMeta;
  samples: readonly Sample[];
  segments?: readonly Segment[];
  ftp: number;
  hrMax: number;
  rpeOverride?: number | null;
  titleOverride?: string;
  kcal?: number | null;
}

const W = 1080;
const H = 1350;
const PAD = 72;
const MUT = '#8a94a3';

const Z_COLORS: readonly string[] = [
  ZONE_COLOR[1],
  ZONE_COLOR[2],
  ZONE_COLOR[3],
  ZONE_COLOR[4],
  ZONE_COLOR[5],
];

const PHASE_GRAD: Record<PhaseKind, [string, string]> = {
  work: ['#ff6b4a', '#ff3b1f'],
  float: ['#38e8ff', '#0284c7'],
  rest: ['#64748b', '#334155'],
  warmup: ['#fbbf24', '#d97706'],
  cooldown: ['#2dd4bf', '#0d9488'],
  steady: ['#4ade80', '#16a34a'],
};

const mean = (xs: readonly number[]): number => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : 0);

const fmtMs = (sec: number): string => {
  const s = Math.max(0, Math.round(sec));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
};

const font = (w: number, px: number): string =>
  `${w} ${px}px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif`;

function trunc(ctx: CanvasRenderingContext2D, text: string, max: number): string {
  if (ctx.measureText(text).width <= max) return text;
  let t = text;
  while (t.length > 1 && ctx.measureText(t + '…').width > max) t = t.slice(0, -1);
  return t + '…';
}

function hrZoneColor(hr: number, hrMax: number): string {
  const z = hrZone(hr, Math.max(1, hrMax)).z;
  return Z_COLORS[Math.max(0, Math.min(4, z - 1))];
}

/** Normalized Power (30s rolling average 4th-power root). */
function normalizedPower(watts: readonly number[], fallbackAvg: number): number {
  if (watts.length < 30) return Math.round(fallbackAvg);
  let sum = 0;
  for (let i = 0; i < 30; i++) sum += watts[i];
  let acc4 = Math.pow(sum / 30, 4);
  let count = 1;
  for (let i = 30; i < watts.length; i++) {
    sum += watts[i] - watts[i - 30];
    acc4 += Math.pow(sum / 30, 4);
    count++;
  }
  return Math.round(Math.pow(acc4 / count, 0.25));
}

/** Reconstructs real segment durations for saved or live cardio workouts (including HR-gated extensions). */
export function resolveCardioSegments(
  meta: WorkoutMeta,
  _samples: readonly Sample[],
  liveSegments?: readonly Segment[],
): Segment[] {
  if (liveSegments && liveSegments.length) return liveSegments.map((g) => ({ ...g }));
  const p = programById(meta.programId);
  if (!p || !p.segments.length) return [];
  const gates = meta.releasedGates;
  return p.segments.map((g, i) => {
    const rel = gates?.[i];
    if (typeof rel === 'number' && Number.isFinite(rel) && rel >= 0) {
      return { ...g, seconds: rel };
    }
    return { ...g };
  });
}

function cleanCardioTitle(raw: string): string {
  return raw
    .replace(/^(?:AirBike|Spin Bike|Spin|Treadmill|Run)\s+Z[25]\s+[—–-]\s+/i, '')
    .replace(/^AirBike\s+(?=Sprint|Tabata|Free)/i, '')
    .replace(/^Spin Bike\s+(?=Free)/i, '')
    .replace(/^(?:Treadmill|Run)\s+/i, '')
    .trim() || raw;
}

function parsePackLb(meta: WorkoutMeta): number | null {
  const m = (meta.notes || meta.name || '').match(/(\d+)\s*lb/i);
  if (!m) return null;
  const v = Number(m[1]);
  return Number.isFinite(v) && v > 0 ? v : null;
}

interface SegmentWindow {
  kind: PhaseKind;
  t0: number;
  t1: number;
  samps: Sample[];
  avgW: number;
  peakHr: number;
  endHr: number;
}

interface RunSegmentWindow {
  kind: PhaseKind;
  t0: number;
  t1: number;
  pairs: { s: Sample; mph: number }[];
  avgMph: number;
  activeMph: number;
  peakHr: number;
  endHr: number;
}

function sampleSpeedMph(samples: readonly Sample[]): number[] {
  return samples.map((s, i) => {
    if (s.spd !== undefined && Number.isFinite(s.spd) && s.spd >= 0) {
      return s.spd / 1.609344;
    }
    if (i > 0) {
      const prev = samples[i - 1];
      const dt = Math.max(1, s.t - prev.t);
      const dd = Math.max(0, s.dist - prev.dist);
      return (dd / dt) * 2.236936;
    }
    return 0;
  });
}

/** Builds a mode-aware, NaN-safe CardioShareModel from 1 Hz samples and workout metadata. */
export function buildCardioShareModel(args: BuildCardioShareArgs): CardioShareModel {
  const { meta, samples } = args;
  const ftp = Math.max(50, Math.round(args.ftp || 182));
  const hrMaxCfg = Math.max(100, Math.round(args.hrMax || DEFAULT_HR_MAX));
  const prog = programById(meta.programId);
  const segs = resolveCardioSegments(meta, samples, args.segments);

  const rawTitle = (args.titleOverride ?? meta.name) || prog?.name || 'Workout';
  const title = cleanCardioTitle(rawTitle);
  const durationSec = Math.max(1, Math.round(meta.seconds || samples.length));
  const wattsArr = samples.map((s) => Math.max(0, s.w));
  const maxSampleW = wattsArr.reduce((m, w) => Math.max(m, w), 0);
  const avgW = Math.round(meta.avgW || mean(wattsArr));
  const maxW = Math.round(Math.max(meta.maxW || 0, maxSampleW));
  const npW = normalizedPower(wattsArr, avgW);
  const kj = Math.round(meta.kj || wattsArr.reduce((a, b) => a + b, 0) / 1000);
  const avgCad = samples.length ? Math.round(mean(samples.map((s) => s.cad))) : 0;

  const isIndoorRuck = meta.programId === 'ruck' && meta.equipment === 'treadmill';
  const isRun = meta.equipment === 'treadmill' && !isIndoorRuck;
  const canHaveRoute = !isIndoorRuck && (meta.programId === 'ruck' || meta.equipment === 'treadmill' || meta.equipment === 'strength');
  const route = canHaveRoute ? routeFromSamples(samples, 240) : [];
  const routeStrokes = canHaveRoute ? routeStrokesFromSamples(samples, 300) : [];
  const isOutdoorRun = isRun && route.length >= 2;

  let mode: CardioShareMode;
  if (isRun && !isOutdoorRun) {
    mode = 'run';
  } else if (meta.programId === 'ruck' || meta.equipment === 'strength' || (avgW <= 0 && maxW <= 0)) {
    mode = 'hr';
  } else if (prog?.zone === 'Z5') {
    mode = 'z5';
  } else if (prog?.zone === 'Z2') {
    mode = 'z2';
  } else if (prog?.group === 'hiit') {
    mode = 'hiit';
  } else {
    mode = 'free';
  }

  const packLb = mode === 'hr' ? parsePackLb(meta) : null;
  const rawDist = (mode === 'hr' || mode === 'run')
    ? (meta.distanceM ?? ((meta.equipment === 'treadmill' || route.length >= 2) && samples.length ? samples[samples.length - 1].dist : 0))
    : 0;
  const distanceM = rawDist > 0 ? rawDist : null;
  const vertGainFt = computeRuckVertGainFt(samples);
  const incSamps = samples.filter((s) => s.inc !== undefined).map((s) => s.inc as number);
  const avgInclinePct = incSamps.length ? Number(mean(incSamps).toFixed(1)) : null;
  const eqLabel = (EQUIPMENT_LABEL[meta.equipment] || 'CARDIO').toUpperCase();
  const badge = isIndoorRuck
    ? (packLb ? `INDOOR RUCK · ${packLb} LB` : 'INDOOR RUCK')
    : isRun
      ? (isOutdoorRun || meta.outdoor
          ? (prog?.zone ? `${prog.zone} · OUTDOOR RUN` : 'OUTDOOR RUN')
          : (prog?.zone ? `${prog.zone} · RUN` : 'RUN'))
      : mode === 'hr'
        ? (packLb ? `RUCK · ${packLb} LB` : 'OUTDOOR HR')
        : mode === 'z5'
          ? `Z5 · ${eqLabel}`
          : mode === 'z2'
            ? `Z2 · ${eqLabel}`
            : mode === 'hiit'
              ? `HIIT · ${eqLabel}`
              : eqLabel;

  const hrSamps = samples.filter((s) => s.hr > 30);
  const hasHr = hrSamps.length >= 5 || meta.avgHr > 30;
  const hrZones: [number, number, number, number, number] = [0, 0, 0, 0, 0];
  for (const s of hrSamps) {
    const z = hrZone(s.hr, hrMaxCfg).z;
    hrZones[Math.max(0, Math.min(4, z - 1))]++;
  }
  const avgHr = hrSamps.length ? Math.round(mean(hrSamps.map((s) => s.hr))) : Math.round(meta.avgHr || 0);
  const peakSamp = hrSamps.reduce<Sample | null>((best, s) => (!best || s.hr > best.hr ? s : best), null);
  const maxHr = peakSamp ? Math.round(peakSamp.hr) : Math.round(meta.maxHr || 0);
  const peakHrT = peakSamp ? peakSamp.t : Math.round(durationSec * 0.5);

  // Smooth HR points (~150-200 points across workout)
  const hrPts: [number, number][] = [];
  if (hrSamps.length >= 2) {
    const step = Math.max(1, Math.floor(samples.length / 180));
    const halfWin = Math.max(1, Math.min(6, Math.floor(step / 2)));
    for (let i = 0; i < samples.length; i += step) {
      const sl = samples.slice(Math.max(0, i - halfWin), Math.min(samples.length, i + halfWin + 1));
      const valid = sl.filter((x) => x.hr > 30).map((x) => x.hr);
      if (valid.length) hrPts.push([samples[i].t, Math.round(mean(valid))]);
    }
    const last = samples[samples.length - 1];
    if (last && last.hr > 30 && (!hrPts.length || hrPts[hrPts.length - 1][0] !== last.t)) {
      hrPts.push([last.t, Math.round(last.hr)]);
    }
  }

  // Segment-aligned windows & bars
  const windows: SegmentWindow[] = [];
  const bars: CardioBar[] = [];
  const isBillatProg = meta.programId === 'b6030' || meta.programId === 'spin-b6030';

  if (mode !== 'hr' && mode !== 'run' && samples.length > 0) {
    if (segs.length > 0 && (mode === 'z5' || mode === 'hiit')) {
      let curT = 0;
      for (const g of segs) {
        const len = Math.max(0, Math.round(g.seconds));
        if (len <= 0) continue;
        const t0 = curT;
        const t1 = Math.min(durationSec, curT + len);
        curT += len;
        if (t0 >= durationSec) break;
        const win = samples.filter((s) => s.t >= t0 && s.t < t1);
        if (!win.length) continue;

        const wHrs = win.filter((s) => s.hr > 30).map((s) => s.hr);
        const tailHrs = win.slice(-4).filter((s) => s.hr > 30).map((s) => s.hr);
        windows.push({
          kind: g.kind,
          t0,
          t1,
          samps: win,
          avgW: Math.round(mean(win.map((s) => s.w))),
          peakHr: wHrs.length ? Math.round(Math.max(...wHrs)) : 0,
          endHr: tailHrs.length ? Math.round(mean(tailHrs)) : (wHrs.length ? Math.round(wHrs[wHrs.length - 1]) : 0),
        });

        const chunk = (isBillatProg && (g.kind === 'work' || g.kind === 'float')) || (mode === 'hiit' && len <= 60)
          ? Math.max(1, win.length)
          : durationSec < 720
            ? 15
            : 30;
        let idx = 0;
        while (idx < win.length) {
          const sl = win.slice(idx, idx + chunk);
          const barEnd = (sl[sl.length - 1]?.t ?? t0) + 1;
          if (sl.length < 10 && chunk >= 20 && bars.length && bars[bars.length - 1][3] === g.kind && bars[bars.length - 1][1] >= t0) {
            bars[bars.length - 1][1] = barEnd;
          } else {
            bars.push([sl[0].t, barEnd, Math.round(mean(sl.map((x) => x.w))), g.kind]);
          }
          idx += chunk;
        }
      }
    } else {
      const bucket = durationSec >= 2100 ? 60 : durationSec >= 600 ? 30 : durationSec >= 180 ? 15 : 5;
      const barKind: PhaseKind = mode === 'z2' ? 'steady' : 'work';
      for (let t0 = 0; t0 < durationSec; t0 += bucket) {
        const t1 = Math.min(durationSec, t0 + bucket);
        const sl = samples.filter((s) => s.t >= t0 && s.t < t1);
        if (!sl.length) continue;
        bars.push([t0, t1, Math.round(mean(sl.map((x) => x.w))), barKind]);
      }
    }
  }

  // Working vs Resting averages
  const workWindows = windows.filter((w) => w.kind === 'work');
  const restWindows = windows.filter((w) => w.kind === 'rest' || w.kind === 'float');
  const workSamples = workWindows.flatMap((w) => w.samps);
  const restSamples = restWindows.flatMap((w) => w.samps);
  const workAvgW = workSamples.length ? Math.round(mean(workSamples.map((s) => s.w))) : null;
  const restAvgW = restSamples.length ? Math.round(mean(restSamples.map((s) => s.w))) : null;
  const hiitBestW = mode === 'hiit' && workWindows.length
    ? Math.max(...workWindows.map((w) => w.avgW))
    : null;

  // Splits / Billat grouping
  let isBillat = false;
  let billatSets: BillatSetCard[] = [];
  let splits: CardioSplitItem[] = [];
  if (mode === 'z5' && workWindows.length > 0) {
    const pureRests = windows.filter((w) => w.kind === 'rest');
    const floats = windows.filter((w) => w.kind === 'float');
    if ((isBillatProg || workWindows.length > 6) && pureRests.length === 1 && floats.length > 0) {
      isBillat = true;
      const splitT = pureRests[0].t0;
      const s1w = workWindows.filter((w) => w.t0 < splitT);
      const s2w = workWindows.filter((w) => w.t0 > splitT);
      const f1 = floats.filter((w) => w.t0 < splitT);
      const f2 = floats.filter((w) => w.t0 > splitT);
      const sr = pureRests[0];
      const srStartHr = sr.samps.find((s) => s.hr > 30)?.hr ?? sr.peakHr;
      billatSets = [
        {
          label: `SET 1 · ${s1w.length} REPS`,
          w: Math.round(mean(s1w.map((r) => r.avgW))),
          floatW: f1.length ? Math.round(mean(f1.map((r) => r.avgW))) : undefined,
          peakHr: Math.max(...s1w.map((r) => r.peakHr)),
          range: `${Math.min(...s1w.map((r) => r.avgW))}–${Math.max(...s1w.map((r) => r.avgW))} W`,
        },
        {
          label: `SET REST · ${fmtMs(sr.t1 - sr.t0)}`,
          w: sr.avgW,
          hrFrom: Math.round(Math.max(sr.peakHr, srStartHr)),
          hrTo: sr.endHr,
        },
        ...(s2w.length
          ? [{
              label: `SET 2 · ${s2w.length} REPS`,
              w: Math.round(mean(s2w.map((r) => r.avgW))),
              floatW: f2.length ? Math.round(mean(f2.map((r) => r.avgW))) : undefined,
              peakHr: Math.max(...s2w.map((r) => r.peakHr)),
              range: `${Math.min(...s2w.map((r) => r.avgW))}–${Math.max(...s2w.map((r) => r.avgW))} W`,
            }]
          : []),
      ];
    } else if (workWindows.length <= 6) {
      splits = workWindows.map((w, idx) => {
        const rec = pureRests[idx] ?? null;
        return {
          n: idx + 1,
          w: w.avgW,
          peakHr: w.peakHr,
          sec: w.t1 - w.t0,
          recSec: rec ? rec.t1 - rec.t0 : null,
          recW: rec ? rec.avgW : null,
          recPeakHr: rec ? rec.peakHr : null,
          recEndHr: rec ? rec.endHr : null,
        };
      });
    }
  }

  // Z2 Aerobic Durability & Target
  let targetW: number | null = null;
  let decoupling: number | null = null;
  let ef: number | null = null;
  let z2PowerPct: number | null = null;
  let z2PowerSec: number | null = null;
  let half1: HalfSplit | null = null;
  let half2: HalfSplit | null = null;

  if (mode === 'z2') {
    const steadySeg = segs.find((g) => g.kind === 'steady') ?? prog?.segments.find((g) => g.kind === 'steady');
    targetW = steadySeg ? targetWatts(steadySeg) : Math.round(ftp * 0.71);
    const z2Lo = Math.round(ftp * 0.55);
    const z2Hi = Math.round(ftp * 0.75);
    const inZ2 = samples.filter((s) => s.w >= z2Lo && s.w <= z2Hi).length;
    z2PowerSec = inZ2;
    z2PowerPct = samples.length ? Math.round((inZ2 / samples.length) * 100) : null;
    if (hasHr && avgHr > 0) {
      ef = Number((npW / avgHr).toFixed(2));
      if (samples.length >= 300) {
        const mid = Math.floor(samples.length / 2);
        const h1 = samples.slice(0, mid);
        const h2 = samples.slice(mid);
        const h1HrArr = h1.filter((s) => s.hr > 30).map((s) => s.hr);
        const h2HrArr = h2.filter((s) => s.hr > 30).map((s) => s.hr);
        if (h1HrArr.length && h2HrArr.length) {
          const w1 = mean(h1.map((s) => s.w));
          const w2 = mean(h2.map((s) => s.w));
          const hr1 = mean(h1HrArr);
          const hr2 = mean(h2HrArr);
          const ef1 = w1 / hr1;
          const ef2 = w2 / hr2;
          if (ef1 > 0) {
            decoupling = Number((((ef1 - ef2) / ef1) * 100).toFixed(1));
            half1 = { w: Math.round(w1), hr: Math.round(hr1), ef: Number(ef1.toFixed(2)) };
            half2 = { w: Math.round(w2), hr: Math.round(hr2), ef: Number(ef2.toFixed(2)) };
          }
        }
      }
    }
  }

  const runZone: 'Z2' | 'Z5' | null = prog?.zone === 'Z2' || prog?.zone === 'Z5' ? prog.zone : null;
  const mphArr = mode === 'run' ? sampleSpeedMph(samples) : [];
  const avgMph = mode === 'run'
    ? (distanceM && durationSec > 0
        ? Number(((distanceM / durationSec) * 2.236936).toFixed(1))
        : Number(mean(mphArr).toFixed(1)))
    : 0;
  const maxMph = mode === 'run'
    ? Number(mphArr.reduce((a, b) => Math.max(a, b), 0).toFixed(1))
    : 0;
  const avgPaceSec = mode === 'run'
    ? (distanceM ? paceSecPerMile(durationSec, distanceM) : (avgMph >= 0.5 ? 3600 / avgMph : null))
    : null;

  const runWindows: RunSegmentWindow[] = [];
  const runBars: RunSpeedBar[] = [];
  let isGalloway = false;
  let runWorkAvgMph: number | null = null;
  let runRestAvgMph: number | null = null;
  let runWorkReps = 0;
  let runWorkPeakHrAvg: number | null = null;
  let runRecDropAvg: number | null = null;
  let runTargetWorkMph: number | null = null;
  let runSplits: RunSplitItem[] = [];
  let runMileSplits: RunMileSplit[] = [];
  let runHalf1: RunHalfSplit | null = null;
  let runHalf2: RunHalfSplit | null = null;
  let runDecoupling: number | null = null;

  if (mode === 'run' && samples.length > 0) {
    if (segs.length > 0) {
      let curT = 0;
      for (const g of segs) {
        const len = Math.max(0, Math.round(g.seconds));
        if (len <= 0) continue;
        const t0 = curT;
        const t1 = Math.min(durationSec, curT + len);
        curT += len;
        if (t0 >= durationSec) break;
        const winPairs: { s: Sample; mph: number }[] = [];
        for (let i = 0; i < samples.length; i++) {
          const s = samples[i];
          if (s.t >= t0 && s.t < t1) winPairs.push({ s, mph: mphArr[i] });
        }
        if (!winPairs.length) continue;

        const allMph = winPairs.map((x) => x.mph);
        const movingMph = allMph.filter((v) => v >= 0.5);
        const wHrs = winPairs.filter((x) => x.s.hr > 30).map((x) => x.s.hr);
        const tailHrs = winPairs.slice(-4).filter((x) => x.s.hr > 30).map((x) => x.s.hr);
        runWindows.push({
          kind: g.kind,
          t0,
          t1,
          pairs: winPairs,
          avgMph: mean(allMph),
          activeMph: mean(movingMph.length ? movingMph : allMph),
          peakHr: wHrs.length ? Math.round(Math.max(...wHrs)) : 0,
          endHr: tailHrs.length ? Math.round(mean(tailHrs)) : (wHrs.length ? Math.round(wHrs[wHrs.length - 1]) : 0),
        });

        const singleBar = (g.kind === 'work' || g.kind === 'rest') && len <= 90;
        const chunk = singleBar ? Math.max(1, winPairs.length) : (durationSec >= 2100 ? 60 : 30);
        let idx = 0;
        while (idx < winPairs.length) {
          const sl = winPairs.slice(idx, idx + chunk);
          const barEnd = (sl[sl.length - 1]?.s.t ?? t0) + 1;
          const barMph = Number(mean(sl.map((x) => x.mph)).toFixed(2));
          if (
            sl.length < 10 &&
            chunk >= 20 &&
            runBars.length &&
            runBars[runBars.length - 1][3] === g.kind &&
            runBars[runBars.length - 1][1] >= t0
          ) {
            const prev = runBars[runBars.length - 1];
            const prevSpan = Math.max(1, prev[1] - prev[0]);
            const addSpan = Math.max(1, barEnd - prev[1]);
            prev[2] = Number((((prev[2] * prevSpan) + (barMph * addSpan)) / (prevSpan + addSpan)).toFixed(2));
            prev[1] = barEnd;
          } else {
            runBars.push([sl[0].s.t, barEnd, barMph, g.kind]);
          }
          idx += chunk;
        }
      }
    } else {
      const bucket = durationSec >= 2100 ? 60 : durationSec >= 600 ? 30 : durationSec >= 180 ? 15 : 5;
      for (let t0 = 0; t0 < durationSec; t0 += bucket) {
        const t1 = Math.min(durationSec, t0 + bucket);
        const sl: number[] = [];
        for (let i = 0; i < samples.length; i++) {
          if (samples[i].t >= t0 && samples[i].t < t1) sl.push(mphArr[i]);
        }
        if (!sl.length) continue;
        runBars.push([t0, t1, Number(mean(sl).toFixed(2)), 'steady']);
      }
    }

    const runWorkWindows = runWindows.filter((w) => w.kind === 'work');
    const runRestWindows = runWindows.filter((w) => w.kind === 'rest');
    isGalloway =
      meta.programId.startsWith('tread-galloway') ||
      meta.programId === 'tread-disney-10k' ||
      (runZone === 'Z2' && runWorkWindows.length >= 2 && runRestWindows.length >= 2);

    const workAllMph = runWorkWindows.flatMap((w) => w.pairs.map((x) => x.mph));
    const workMovingMph = workAllMph.filter((v) => v >= 0.5);
    runWorkAvgMph = workAllMph.length
      ? Number(mean(workMovingMph.length ? workMovingMph : workAllMph).toFixed(1))
      : null;

    const restAllMph = runRestWindows.flatMap((w) => w.pairs.map((x) => x.mph));
    const restMovingMph = restAllMph.filter((v) => v >= 0.5);
    runRestAvgMph = restAllMph.length
      ? Number(mean(restMovingMph.length ? restMovingMph : restAllMph).toFixed(1))
      : null;

    runWorkReps = runWorkWindows.length;
    const workPeakHrs = runWorkWindows.map((w) => w.peakHr).filter((h) => h > 30);
    runWorkPeakHrAvg = workPeakHrs.length ? Math.round(mean(workPeakHrs)) : null;

    const restDrops = runRestWindows
      .filter((w) => w.peakHr > 30 && w.endHr > 30)
      .map((w) => Math.max(0, w.peakHr - w.endHr));
    runRecDropAvg = restDrops.length ? Math.round(mean(restDrops)) : null;

    runTargetWorkMph = segs.find((g) => (g.kind === 'work' || g.kind === 'steady') && g.mph != null)?.mph ?? null;

    if (runZone === 'Z5' && runWorkWindows.length > 0 && runWorkWindows.length <= 6) {
      const pureRunRests = runWindows.filter((w) => w.kind === 'rest');
      runSplits = runWorkWindows.map((w, idx) => {
        const rec = pureRunRests[idx] ?? null;
        const mph = Number(w.activeMph.toFixed(1));
        const recMph = rec ? Number(rec.activeMph.toFixed(1)) : null;
        return {
          n: idx + 1,
          mph,
          paceSec: mph >= 0.5 ? Math.round(3600 / mph) : null,
          peakHr: w.peakHr,
          sec: w.t1 - w.t0,
          recSec: rec ? rec.t1 - rec.t0 : null,
          recMph,
          recPeakHr: rec ? rec.peakHr : null,
          recEndHr: rec ? rec.endHr : null,
        };
      });
    }

    runMileSplits = computeRuckMileSplits(samples).map((sp) => ({
      ...sp,
      mph: Number((3600 / sp.paceSec).toFixed(1)),
    }));

    if (samples.length >= 300 && hasHr) {
      const mid = Math.floor(samples.length / 2);
      const h1Pairs: { mph: number; hr: number }[] = [];
      const h2Pairs: { mph: number; hr: number }[] = [];
      for (let i = 0; i < samples.length; i++) {
        const hr = samples[i].hr;
        const mph = mphArr[i];
        if (hr > 30 && mph >= 0.5) {
          (i < mid ? h1Pairs : h2Pairs).push({ mph, hr });
        }
      }
      if (h1Pairs.length >= 30 && h2Pairs.length >= 30) {
        const mph1 = mean(h1Pairs.map((p) => p.mph));
        const mph2 = mean(h2Pairs.map((p) => p.mph));
        const hr1 = mean(h1Pairs.map((p) => p.hr));
        const hr2 = mean(h2Pairs.map((p) => p.hr));
        const ef1 = mph1 / hr1;
        const ef2 = mph2 / hr2;
        if (ef1 > 0 && mph1 >= 0.5 && mph2 >= 0.5) {
          const dec = Number((((ef1 - ef2) / ef1) * 100).toFixed(1));
          runHalf1 = { mph: Number(mph1.toFixed(1)), paceSec: Math.round(3600 / mph1), hr: Math.round(hr1) };
          runHalf2 = { mph: Number(mph2.toFixed(1)), paceSec: Math.round(3600 / mph2), hr: Math.round(hr2) };
          runDecoupling = Math.abs(dec) > 40 ? null : dec;
        }
      }
    }
  }

  const rpe = args.rpeOverride !== undefined ? args.rpeOverride : meta.rpe;
  const lastSampleKcal = samples.length ? samples[samples.length - 1].kcal : 0;
  const kcal = args.kcal !== undefined
    ? (args.kcal != null && args.kcal > 0 ? Math.round(args.kcal) : null)
    : (lastSampleKcal > 0 ? Math.round(lastSampleKcal) : null);

  const date = new Date(meta.startEpochMs || Date.now()).toLocaleDateString([], {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  });

  return {
    id: meta.id,
    mode,
    badge,
    title,
    date,
    durationSec,
    kj,
    kcal,
    rpe: rpe && rpe >= 1 ? rpe : null,
    avgCad,
    avgW,
    npW,
    maxW,
    workAvgW,
    restAvgW,
    avgHr,
    maxHr,
    peakHrT,
    hasHr,
    hrMaxCfg,
    ftp,
    targetW,
    decoupling,
    ef,
    z2PowerPct,
    z2PowerSec,
    half1,
    half2,
    hrZones,
    bars,
    hrPts,
    splits,
    billatSets,
    isBillat,
    packLb,
    hiitBestW,
    distanceM,
    route,
    routeStrokes,
    isIndoorRuck,
    isOutdoorRun,
    isRun,
    vertGainFt,
    avgInclinePct,
    runZone,
    isGalloway,
    avgMph,
    maxMph,
    avgPaceSec,
    runBars,
    runWorkAvgMph,
    runRestAvgMph,
    runWorkReps,
    runWorkPeakHrAvg,
    runRecDropAvg,
    runTargetWorkMph,
    runSplits,
    runMileSplits,
    runHalf1,
    runHalf2,
    runDecoupling,
  };
}

function drawRoundedRect(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  r: number | [number, number, number, number],
): void {
  ctx.beginPath();
  if (typeof ctx.roundRect === 'function') {
    ctx.roundRect(x, y, w, h, r);
    return;
  }
  const rad = Array.isArray(r) ? r[0] : r;
  ctx.rect(x, y, w, h);
  void rad;
}

const LIGHT_ZONE_COLORS: readonly string[] = ['', '#64748b', '#0284c7', '#16a34a', '#ea580c', '#dc2626'];

function drawOutdoorRuckMapCard(
  ctx: CanvasRenderingContext2D,
  m: CardioShareModel,
  backdrop: MapBackdrop,
  colorMode: RuckRouteColorMode,
): void {
  const isLight = backdrop.style === 'light';
  const zoneCol = (hr: number): string => (hr > 0 && m.hrMaxCfg > 0 ? ZONE_COLOR[hrZone(hr, m.hrMaxCfg).z] || '#fff' : '#fff');

  // 1. Full-bleed raster map backdrop
  ctx.drawImage(backdrop.canvas, 0, 0, W, H);

  // Top & bottom scrims so frosted HUD stays sharp while center map stays clear
  const topVig = ctx.createLinearGradient(0, 0, 0, 390);
  topVig.addColorStop(0, 'rgba(7, 11, 18, 0.82)');
  topVig.addColorStop(0.55, 'rgba(7, 11, 18, 0.34)');
  topVig.addColorStop(1, 'rgba(7, 11, 18, 0)');
  ctx.fillStyle = topVig;
  ctx.fillRect(0, 0, W, 390);

  const botVig = ctx.createLinearGradient(0, 910, 0, H);
  botVig.addColorStop(0, 'rgba(7, 11, 18, 0)');
  botVig.addColorStop(0.28, 'rgba(7, 11, 18, 0.56)');
  botVig.addColorStop(1, 'rgba(5, 9, 14, 0.90)');
  ctx.fillStyle = botVig;
  ctx.fillRect(0, 910, W, H - 910);

  // 2. Hero GPS Route Art projected onto Web Mercator viewport
  const strokes = m.routeStrokes.length ? m.routeStrokes : [{ pts: m.route, hrs: [] }];
  const projected = strokes
    .map((st) => ({
      pts: st.pts.map(([lat, lon]) => projectLatLonToViewport(lat, lon, backdrop.viewport)),
      hrs: st.hrs,
    }))
    .filter((st) => st.pts.length >= 2);

  if (projected.length) {
    ctx.save();
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';

    // Faint dashed transit connectors between pause-separated strokes
    if (projected.length > 1) {
      ctx.save();
      ctx.setLineDash([8, 10]);
      ctx.strokeStyle = isLight ? 'rgba(30, 41, 59, 0.45)' : 'rgba(248, 250, 252, 0.28)';
      ctx.lineWidth = 3;
      for (let i = 0; i < projected.length - 1; i++) {
        const a = projected[i].pts[projected[i].pts.length - 1];
        const b = projected[i + 1].pts[0];
        ctx.beginPath();
        ctx.moveTo(a[0], a[1]);
        ctx.lineTo(b[0], b[1]);
        ctx.stroke();
      }
      ctx.restore();
    }

    // Outer casing for map separation
    if (isLight) {
      ctx.save();
      ctx.shadowColor = 'rgba(15, 23, 42, 0.35)';
      ctx.shadowBlur = 14;
      ctx.shadowOffsetY = 4;
      for (const st of projected) {
        ctx.beginPath();
        st.pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.94)';
        ctx.lineWidth = 18;
        ctx.stroke();
      }
      ctx.restore();
    } else {
      for (const st of projected) {
        ctx.beginPath();
        st.pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
        ctx.strokeStyle = 'rgba(4, 7, 12, 0.74)';
        ctx.lineWidth = 24;
        ctx.stroke();
      }
    }

    // Core path (Amber Glow or per-segment HR-Zone colored)
    if (colorMode === 'zone' && m.hasHr) {
      for (const st of projected) {
        for (let i = 0; i < st.pts.length - 1; i++) {
          const hr = st.hrs[i] > 30 ? st.hrs[i] : m.avgHr;
          const z = hrZone(hr, m.hrMaxCfg).z;
          const col = isLight ? LIGHT_ZONE_COLORS[z] : ZONE_COLOR[z];
          ctx.beginPath();
          ctx.moveTo(st.pts[i][0], st.pts[i][1]);
          ctx.lineTo(st.pts[i + 1][0], st.pts[i + 1][1]);
          if (!isLight) {
            ctx.strokeStyle = col;
            ctx.globalAlpha = 0.25;
            ctx.lineWidth = 20;
            ctx.stroke();
            ctx.globalAlpha = 1;
          }
          ctx.strokeStyle = col;
          ctx.lineWidth = isLight ? 10 : 9;
          ctx.stroke();
        }
      }
    } else {
      for (const st of projected) {
        ctx.beginPath();
        st.pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
        if (isLight) {
          ctx.strokeStyle = '#ea580c';
          ctx.lineWidth = 10;
          ctx.stroke();
          ctx.strokeStyle = '#f59e0b';
          ctx.lineWidth = 4.5;
          ctx.stroke();
        } else {
          ctx.strokeStyle = 'rgba(245, 158, 11, 0.28)';
          ctx.lineWidth = 22;
          ctx.stroke();
          ctx.strokeStyle = '#f59e0b';
          ctx.lineWidth = 9;
          ctx.stroke();
          ctx.strokeStyle = 'rgba(254, 243, 199, 0.75)';
          ctx.lineWidth = 2.4;
          ctx.stroke();
        }
      }
    }

    // Subtle directional chevrons along strokes with >= 20 points
    for (const st of projected) {
      if (st.pts.length < 20) continue;
      const stepIdx = Math.max(12, Math.floor(st.pts.length / 5));
      for (let idx = stepIdx; idx < st.pts.length - 4; idx += stepIdx) {
        const p0 = st.pts[idx - 1];
        const p1 = st.pts[idx + 1];
        const ang = Math.atan2(p1[1] - p0[1], p1[0] - p0[0]);
        ctx.save();
        ctx.translate(st.pts[idx][0], st.pts[idx][1]);
        ctx.rotate(ang);
        ctx.strokeStyle = 'rgba(255,255,255,0.85)';
        ctx.lineWidth = 2.6;
        ctx.beginPath();
        ctx.moveTo(-6, -5);
        ctx.lineTo(3, 0);
        ctx.lineTo(-6, 5);
        ctx.stroke();
        ctx.restore();
      }
    }

    // Start (Green) and Finish (Red) Pins
    const startPt = projected[0].pts[0];
    const lastStroke = projected[projected.length - 1];
    const endPt = lastStroke.pts[lastStroke.pts.length - 1];
    for (const [pt, col, lbl] of [[startPt, '#22c55e', 'START'], [endPt, '#ef4444', 'FINISH']] as const) {
      ctx.fillStyle = 'rgba(0,0,0,0.55)';
      ctx.beginPath();
      ctx.arc(pt[0], pt[1], 18, 0, Math.PI * 2);
      ctx.fill();

      ctx.fillStyle = col;
      ctx.beginPath();
      ctx.arc(pt[0], pt[1], 12, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 3.5;
      ctx.stroke();

      ctx.font = font(800, 13);
      const lblW = ctx.measureText(lbl).width + 14;
      const lx = Math.max(PAD, Math.min(W - PAD - lblW, pt[0] - lblW / 2));
      const ly = Math.max(376, Math.min(912, pt[1] + 20));
      ctx.fillStyle = 'rgba(11, 18, 27, 0.86)';
      drawRoundedRect(ctx, lx, ly, lblW, 20, 10);
      ctx.fill();
      ctx.fillStyle = '#e2e8f0';
      ctx.fillText(lbl, lx + 7, ly + 14.5);
    }

    ctx.restore();
  }

  // 3. Top Header
  ctx.fillStyle = '#f59e0b';
  ctx.fillRect(0, 0, W, 10);

  ctx.textBaseline = 'alphabetic';
  ctx.textAlign = 'left';
  ctx.fillStyle = '#fff';
  ctx.font = font(900, 36);
  ctx.fillText('ARMORY', PAD, 78);
  const aw = ctx.measureText('ARMORY').width;
  ctx.fillStyle = '#1e9bff';
  ctx.fillText('FIT', PAD + aw + 10, 78);

  ctx.fillStyle = '#cbd5e1';
  ctx.font = font(600, 28);
  ctx.textAlign = 'right';
  ctx.fillText(m.date, W - PAD, 78);
  ctx.textAlign = 'left';

  ctx.font = font(800, 21);
  const bw = ctx.measureText(m.badge).width + 30;
  ctx.fillStyle = 'rgba(245,158,11,0.20)';
  ctx.strokeStyle = 'rgba(245,158,11,0.58)';
  ctx.lineWidth = 1.5;
  drawRoundedRect(ctx, PAD, 102, bw, 36, 18);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = '#fbbf24';
  ctx.fillText(m.badge, PAD + 15, 127);

  const metaBits = [
    m.rpe ? `RPE ${m.rpe}/10` : '',
    m.kcal ? `~${m.kcal} kcal` : '',
  ].filter(Boolean);
  if (metaBits.length) {
    ctx.fillStyle = '#cbd5e1';
    ctx.font = font(600, 23);
    ctx.fillText(trunc(ctx, metaBits.join('  ·  '), W - PAD * 2 - bw - 16), PAD + bw + 16, 127);
  }

  ctx.fillStyle = '#fff';
  ctx.font = font(800, 64);
  ctx.fillText(trunc(ctx, m.title, W - PAD * 2), PAD, 200);

  // 4. Three Large Translucent Data-First Hero Tiles (300×144 at y = 220..364)
  interface HeroTile { label: string; val: string; sub: string; col: string; parts?: [string, string][] }
  const outdoorFallback = m.isOutdoorRun ? 'Outdoor Run' : 'Outdoor Ruck';
  const heroTiles: HeroTile[] = [
    m.distanceM
      ? { label: 'DISTANCE', val: `${fmtMiles(m.distanceM)} mi`, sub: `${fmtPace(paceSecPerMile(m.durationSec, m.distanceM))} /mi pace`, col: '#fbbf24' }
      : { label: 'TIME', val: fmtMs(m.durationSec), sub: m.packLb ? `${m.packLb} lb pack` : outdoorFallback, col: '#fbbf24' },
    {
      label: 'TIME',
      val: fmtMs(m.durationSec),
      sub: [m.packLb ? `${m.packLb} lb pack` : outdoorFallback, m.vertGainFt > 0 ? `+${m.vertGainFt} ft` : ''].filter(Boolean).join('  ·  '),
      col: '#ffffff',
    },
    m.hasHr
      ? {
          label: 'AVG / MAX HR',
          val: `${m.avgHr} / ${m.maxHr}`,
          sub: `Z${hrZone(m.avgHr, m.hrMaxCfg).z} avg  ·  ${Math.round((m.maxHr / m.hrMaxCfg) * 100)}% HRmax`,
          col: zoneCol(m.maxHr),
          parts: [[String(m.avgHr), zoneCol(m.avgHr)], [' / ', '#64748b'], [String(m.maxHr), zoneCol(m.maxHr)]],
        }
      : {
          label: 'EST KCAL',
          val: m.kcal ? `${m.kcal}` : '--',
          sub: m.packLb ? `${m.packLb} lb pack` : outdoorFallback,
          col: '#38bdf8',
        },
  ];

  const tileGap = 18;
  const tileW = (W - PAD * 2 - 2 * tileGap) / 3;
  const tileH = 144;
  const tileY = 220;
  heroTiles.forEach((p, i) => {
    const x = PAD + i * (tileW + tileGap);
    ctx.save();
    if (isLight) {
      ctx.shadowColor = 'rgba(0, 0, 0, 0.22)';
      ctx.shadowBlur = 16;
      ctx.shadowOffsetY = 4;
    }
    ctx.fillStyle = isLight ? 'rgba(11, 18, 27, 0.72)' : 'rgba(11, 18, 27, 0.64)';
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.18)';
    ctx.lineWidth = 1.5;
    drawRoundedRect(ctx, x, tileY, tileW, tileH, 22);
    ctx.fill();
    ctx.stroke();
    ctx.restore();

    ctx.fillStyle = '#94a3b8';
    ctx.font = font(800, 21);
    ctx.fillText(p.label, x + 22, tileY + 38);

    ctx.font = font(800, p.val.length > 9 ? 46 : 54);
    if (p.parts) {
      let cx = x + 22;
      for (const [txt, col] of p.parts) {
        ctx.fillStyle = col;
        ctx.fillText(txt, cx, tileY + 98);
        cx += ctx.measureText(txt).width;
      }
    } else {
      ctx.fillStyle = p.col;
      ctx.fillText(p.val, x + 22, tileY + 98);
    }

    ctx.fillStyle = '#cbd5e1';
    ctx.font = font(600, 21);
    ctx.fillText(trunc(ctx, p.sub, tileW - 44), x + 22, tileY + 129);
  });

  // Discrete map attribution right-aligned above the dock
  if (backdrop.attribution) {
    ctx.font = font(600, 15);
    const attrW = ctx.measureText(backdrop.attribution).width + 18;
    const attrY = m.hasHr ? 924 : 1242;
    const attrX = W - PAD - attrW;
    ctx.fillStyle = 'rgba(11, 18, 27, 0.68)';
    drawRoundedRect(ctx, attrX, attrY, attrW, 24, 12);
    ctx.fill();
    ctx.fillStyle = '#cbd5e1';
    ctx.fillText(backdrop.attribution, attrX + 9, attrY + 17);
  }

  // 5. Bottom Frosted Telemetry Dock (y = 956..1254)
  if (m.hasHr) {
    const dockX = PAD;
    const dockY = 956;
    const dockW = W - PAD * 2;
    const dockH = 298;

    ctx.save();
    if (isLight) {
      ctx.shadowColor = 'rgba(0, 0, 0, 0.24)';
      ctx.shadowBlur = 18;
      ctx.shadowOffsetY = 4;
    }
    ctx.fillStyle = isLight ? 'rgba(11, 18, 27, 0.76)' : 'rgba(11, 18, 27, 0.70)';
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.18)';
    ctx.lineWidth = 1.5;
    drawRoundedRect(ctx, dockX, dockY, dockW, dockH, 24);
    ctx.fill();
    ctx.stroke();
    ctx.restore();

    ctx.fillStyle = MUT;
    ctx.font = font(800, 19);
    ctx.fillText('HEART RATE', dockX + 26, dockY + 38);
    ctx.textAlign = 'right';
    ctx.fillStyle = '#ffd6e0';
    ctx.font = font(700, 19);
    ctx.fillText(`PEAK ${m.maxHr} BPM  ·  AVG ${m.avgHr} BPM`, dockX + dockW - 26, dockY + 38);
    ctx.textAlign = 'left';

    if (m.hrPts.length > 1) {
      const sx = dockX + 26;
      const sy = dockY + 54;
      const sw = dockW - 52;
      const sh = 94;
      const minHrInPts = Math.min(...m.hrPts.map((p) => p[1]));
      const minH = Math.min(85, Math.floor((minHrInPts - 6) / 10) * 10);
      const maxH = Math.max(m.hrMaxCfg + 4, m.maxHr + 10);
      const xS = (t: number): number => sx + Math.max(0, Math.min(1, t / m.durationSec)) * sw;
      const yS = (hr: number): number => sy + sh - Math.max(0, Math.min(1, (hr - minH) / Math.max(20, maxH - minH))) * sh;
      const sPts = m.hrPts.map(([t, hr]) => ({ x: xS(t), y: yS(hr) }));

      ctx.save();
      ctx.beginPath();
      ctx.moveTo(sPts[0].x, sy + sh);
      ctx.lineTo(sPts[0].x, sPts[0].y);
      for (let i = 1; i < sPts.length - 1; i++) {
        const mx = (sPts[i].x + sPts[i + 1].x) / 2;
        const my = (sPts[i].y + sPts[i + 1].y) / 2;
        ctx.quadraticCurveTo(sPts[i].x, sPts[i].y, mx, my);
      }
      ctx.lineTo(sPts[sPts.length - 1].x, sPts[sPts.length - 1].y);
      ctx.lineTo(sPts[sPts.length - 1].x, sy + sh);
      ctx.closePath();
      const sArea = ctx.createLinearGradient(0, sy, 0, sy + sh);
      sArea.addColorStop(0, 'rgba(255, 59, 107, 0.34)');
      sArea.addColorStop(1, 'rgba(255, 59, 107, 0.02)');
      ctx.fillStyle = sArea;
      ctx.fill();
      ctx.restore();

      ctx.save();
      ctx.beginPath();
      ctx.moveTo(sPts[0].x, sPts[0].y);
      for (let i = 1; i < sPts.length - 1; i++) {
        const mx = (sPts[i].x + sPts[i + 1].x) / 2;
        const my = (sPts[i].y + sPts[i + 1].y) / 2;
        ctx.quadraticCurveTo(sPts[i].x, sPts[i].y, mx, my);
      }
      ctx.lineTo(sPts[sPts.length - 1].x, sPts[sPts.length - 1].y);
      ctx.strokeStyle = '#ff3b6b';
      ctx.lineWidth = 3.5;
      ctx.lineCap = 'round';
      ctx.stroke();
      ctx.restore();

      if (m.maxHr > 0) {
        const pkX = xS(m.peakHrT);
        const pkY = yS(m.maxHr);
        ctx.fillStyle = '#ff3b6b';
        ctx.beginPath();
        ctx.arc(pkX, pkY, 6, 0, Math.PI * 2);
        ctx.fill();
        ctx.strokeStyle = '#fff';
        ctx.lineWidth = 2;
        ctx.stroke();
      }
    }

    // Divider inside dock
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.08)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(dockX + 26, dockY + 164);
    ctx.lineTo(dockX + dockW - 26, dockY + 164);
    ctx.stroke();

    // HR Zones Bar inside dock
    const zBarX = dockX + 26;
    const zBarY = dockY + 186;
    const zBarW = dockW - 52;
    const zBarH = 22;
    const totalZ = Math.max(1, m.hrZones.reduce((a, b) => a + b, 0));

    ctx.fillStyle = '#111a24';
    drawRoundedRect(ctx, zBarX, zBarY, zBarW, zBarH, 11);
    ctx.fill();

    ctx.save();
    drawRoundedRect(ctx, zBarX, zBarY, zBarW, zBarH, 11);
    ctx.clip();
    let curX = zBarX;
    m.hrZones.forEach((sec, idx) => {
      if (sec <= 0) return;
      const segW = (sec / totalZ) * zBarW;
      ctx.fillStyle = Z_COLORS[idx];
      ctx.fillRect(curX, zBarY, Math.max(2, segW - 2), zBarH);
      curX += segW;
    });
    ctx.restore();

    const zColW = zBarW / 5;
    m.hrZones.forEach((sec, idx) => {
      const cx = zBarX + idx * zColW;
      ctx.fillStyle = Z_COLORS[idx];
      ctx.beginPath();
      ctx.arc(cx + 7, dockY + 240, 6.5, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = '#cbd5e1';
      ctx.font = font(700, 21);
      ctx.fillText(`Z${idx + 1}`, cx + 22, dockY + 247);
      ctx.fillStyle = sec > 0 ? '#fff' : '#475569';
      ctx.fillText(fmtMs(sec), cx + 58, dockY + 247);
    });
  }

  // 6. Footer
  const footBits = [
    m.kcal ? `~${m.kcal} kcal` : '',
    m.vertGainFt > 0 ? `+${m.vertGainFt} ft` : '',
    m.rpe ? `RPE ${m.rpe}/10` : '',
    !m.kcal && !m.vertGainFt && m.packLb ? `${m.packLb} lb pack` : '',
  ].filter(Boolean);
  ctx.fillStyle = '#94a3b8';
  ctx.font = font(700, 23);
  ctx.fillText(trunc(ctx, footBits.join('  ·  '), W - PAD * 2 - 320), PAD, 1304);

  ctx.fillStyle = '#cbd5e1';
  ctx.font = font(700, 27);
  ctx.textAlign = 'right';
  ctx.fillText('logged with Armory Fit', W - PAD, 1304);
  ctx.textAlign = 'left';
}

/** Draws a 1080×1350 Armory Fit cardio / HR share card directly onto any 2D Canvas context. */
export function drawCardioShareCard(
  ctx: CanvasRenderingContext2D,
  m: CardioShareModel,
  opts?: CardioShareDrawOpts,
): void {
  const isZ2 = m.mode === 'z2';
  const isHrOnly = m.mode === 'hr';
  const isFree = m.mode === 'free';
  const isHiit = m.mode === 'hiit';
  const isRunCard = m.mode === 'run';
  if (opts?.mapBackdrop && isHrOnly && !m.isIndoorRuck && m.route.length >= 2) {
    drawOutdoorRuckMapCard(ctx, m, opts.mapBackdrop, opts.routeColorMode ?? 'amber');
    return;
  }
  const tone = (isZ2 || (isRunCard && m.runZone === 'Z2'))
    ? 'green'
    : isHrOnly
      ? 'amber'
      : (isFree || (isRunCard && m.runZone === null))
        ? 'blue'
        : 'coral';
  const PALETTE = {
    green: { accent: '#22c55e', badgeBg: 'rgba(34,197,94,0.16)', badgeBorder: 'rgba(34,197,94,0.5)', badgeText: '#4ade80', glow: 'rgba(34,197,94,0.12)' },
    amber: { accent: '#f59e0b', badgeBg: 'rgba(245,158,11,0.16)', badgeBorder: 'rgba(245,158,11,0.5)', badgeText: '#fbbf24', glow: 'rgba(245,158,11,0.12)' },
    blue: { accent: '#1e9bff', badgeBg: 'rgba(30,155,255,0.16)', badgeBorder: 'rgba(30,155,255,0.5)', badgeText: '#60a5fa', glow: 'rgba(30,155,255,0.12)' },
    coral: { accent: '#ff4d2e', badgeBg: 'rgba(255,77,46,0.18)', badgeBorder: 'rgba(255,77,46,0.55)', badgeText: '#ff7a61', glow: 'rgba(255,77,46,0.13)' },
  }[tone];
  const accent = PALETTE.accent;
  const badgeBg = PALETTE.badgeBg;
  const badgeBorder = PALETTE.badgeBorder;
  const badgeText = PALETTE.badgeText;

  // Background matching Strength card
  const bg = ctx.createLinearGradient(0, 0, 0, H);
  bg.addColorStop(0, '#0d1722');
  bg.addColorStop(0.45, '#05080c');
  bg.addColorStop(1, '#000000');
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, W, H);

  const glow = ctx.createRadialGradient(220, 120, 10, 220, 120, 520);
  glow.addColorStop(0, PALETTE.glow);
  glow.addColorStop(1, 'rgba(0,0,0,0)');
  ctx.fillStyle = glow;
  ctx.fillRect(0, 0, W, 500);

  ctx.fillStyle = accent;
  ctx.fillRect(0, 0, W, 10);

  // Header brand + date
  ctx.textBaseline = 'alphabetic';
  ctx.textAlign = 'left';
  ctx.fillStyle = '#fff';
  ctx.font = font(900, 38);
  ctx.fillText('ARMORY', PAD, 92);
  const aw = ctx.measureText('ARMORY').width;
  ctx.fillStyle = '#1e9bff';
  ctx.fillText('FIT', PAD + aw + 10, 92);

  ctx.fillStyle = MUT;
  ctx.font = font(600, 30);
  ctx.textAlign = 'right';
  ctx.fillText(m.date, W - PAD, 92);
  ctx.textAlign = 'left';

  // Badge + metadata strip
  ctx.font = font(800, 22);
  const bw = ctx.measureText(m.badge).width + 32;
  ctx.fillStyle = badgeBg;
  ctx.strokeStyle = badgeBorder;
  ctx.lineWidth = 1.5;
  drawRoundedRect(ctx, PAD, 122, bw, 38, 19);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = badgeText;
  ctx.fillText(m.badge, PAD + 16, 148);

  const metaBits = isRunCard
    ? [
        fmtMs(m.durationSec),
        m.avgInclinePct != null && m.avgInclinePct > 0 ? `${m.avgInclinePct.toFixed(1)}% grade` : '',
        m.kcal ? `~${m.kcal} kcal` : '',
        m.rpe ? `RPE ${m.rpe}/10` : '',
      ].filter(Boolean)
    : [
        fmtMs(m.durationSec),
        !isHrOnly && m.kj > 0 ? `${m.kj} kJ` : '',
        !isHrOnly && m.avgCad > 0 ? `${m.avgCad} RPM` : '',
        isHrOnly && m.kcal ? `~${m.kcal} kcal` : '',
        m.rpe ? `RPE ${m.rpe}/10` : '',
      ].filter(Boolean);
  ctx.fillStyle = '#b3becd';
  ctx.font = font(600, 25);
  ctx.fillText(trunc(ctx, metaBits.join('  ·  '), W - PAD * 2 - bw - 18), PAD + bw + 18, 149);

  // Title
  ctx.fillStyle = '#fff';
  ctx.font = font(800, 76);
  ctx.fillText(trunc(ctx, m.title, W - PAD * 2), PAD, 240);

  // 4 Hero Stat Tiles
  interface Tile { label: string; val: string; sub: string; color: string; parts?: [string, string][] }
  const zoneCol = (hr: number): string => (hr > 0 && m.hrMaxCfg > 0 ? ZONE_COLOR[hrZone(hr, m.hrMaxCfg).z] || '#fff' : '#fff');
  const dualHrParts = (): [string, string][] => [
    [String(m.avgHr), zoneCol(m.avgHr)],
    [' / ', '#64748b'],
    [String(m.maxHr), zoneCol(m.maxHr)],
  ];
  let tiles: Tile[];
  if (isRunCard) {
    const runSub = [
      m.vertGainFt > 0 ? `+${m.vertGainFt} ft` : '',
      m.avgInclinePct != null && m.avgInclinePct > 0 ? `${m.avgInclinePct.toFixed(1)}% grade` : '',
    ].filter(Boolean).join(' · ') || 'Smart Tread';
    const timeSub = m.isGalloway && m.runWorkReps > 0
      ? `${m.runWorkReps} jog reps${m.kcal ? ` · ~${m.kcal} kcal` : ''}`
      : m.runZone === 'Z5' && m.runSplits.length > 0
        ? `${m.runSplits.length} reps${m.kcal ? ` · ~${m.kcal} kcal` : ''}`
        : m.kcal
          ? `~${m.kcal} kcal · Pk ${m.maxMph.toFixed(1)}`
          : `Peak ${m.maxMph.toFixed(1)} mph`;
    tiles = [
      m.distanceM
        ? { label: 'DISTANCE', val: `${fmtMiles(m.distanceM)} mi`, sub: runSub, color: badgeText }
        : { label: 'TIME', val: fmtMs(m.durationSec), sub: runSub, color: badgeText },
      {
        label: 'AVG PACE',
        val: m.avgPaceSec != null ? fmtPace(m.avgPaceSec) : '--:--',
        sub: m.avgMph > 0 ? `/mi · ${m.avgMph.toFixed(1)} mph avg` : 'per mile',
        color: '#ffffff',
      },
      { label: 'TIME', val: fmtMs(m.durationSec), sub: timeSub, color: '#cbd5e1' },
      m.hasHr
        ? {
            label: 'AVG / MAX HR',
            val: `${m.avgHr} / ${m.maxHr}`,
            sub: `Z${hrZone(m.avgHr, m.hrMaxCfg).z} avg · ${Math.round((m.maxHr / m.hrMaxCfg) * 100)}% HRmax`,
            color: zoneCol(m.maxHr),
            parts: dualHrParts(),
          }
        : m.kcal
          ? { label: 'EST KCAL', val: `${m.kcal}`, sub: `Peak ${m.maxMph.toFixed(1)} mph`, color: '#38bdf8' }
          : { label: 'PEAK SPEED', val: `${m.maxMph.toFixed(1)}`, sub: 'mph top belt speed', color: '#38bdf8' },
    ];
  } else if (m.isIndoorRuck) {
    tiles = [
      m.distanceM
        ? { label: 'DISTANCE', val: `${fmtMiles(m.distanceM)} mi`, sub: `${fmtPace(paceSecPerMile(m.durationSec, m.distanceM))} /mi pace`, color: '#fbbf24' }
        : { label: 'TIME', val: fmtMs(m.durationSec), sub: m.packLb ? `${m.packLb} lb pack` : 'Indoor Ruck', color: '#fbbf24' },
      { label: 'VERT GAIN', val: `+${m.vertGainFt} ft`, sub: m.avgInclinePct != null ? `avg ${m.avgInclinePct.toFixed(1)}% grade` : 'SmartTread', color: '#4ade80' },
      m.hasHr
        ? { label: 'AVG / MAX HR', val: `${m.avgHr} / ${m.maxHr}`, sub: `${Math.round((m.maxHr / m.hrMaxCfg) * 100)}% HRmax · Z${hrZone(m.maxHr, m.hrMaxCfg).z}`, color: zoneCol(m.maxHr), parts: dualHrParts() }
        : { label: 'EST KCAL', val: m.kcal ? `${m.kcal}` : '--', sub: m.packLb ? `${m.packLb} lb pack` : 'Pandolf', color: '#38bdf8' },
      { label: 'TIME', val: fmtMs(m.durationSec), sub: [m.packLb ? `${m.packLb} lb` : 'No pack', m.kcal ? `~${m.kcal} kcal` : ''].filter(Boolean).join(' · '), color: '#cbd5e1' },
    ];
  } else if (isHrOnly) {
    const z45Sec = m.hrZones[3] + m.hrZones[4];
    const z23Sec = m.hrZones[1] + m.hrZones[2];
    tiles = [
      { label: 'TIME', val: fmtMs(m.durationSec), sub: m.packLb ? `${m.packLb} lb pack` : m.isOutdoorRun ? 'Outdoor Run' : m.isRun ? 'Run' : 'Outdoor HR', color: '#fbbf24' },
      { label: 'AVG HR', val: m.hasHr ? `${m.avgHr}` : '--', sub: m.hasHr ? `${Math.round((m.avgHr / m.hrMaxCfg) * 100)}% HRmax · Z${hrZone(m.avgHr, m.hrMaxCfg).z}` : 'No HR strap', color: m.hasHr ? zoneCol(m.avgHr) : '#94a3b8' },
      { label: 'MAX HR', val: m.hasHr ? `${m.maxHr}` : '--', sub: m.hasHr ? `${Math.round((m.maxHr / m.hrMaxCfg) * 100)}% of ${m.hrMaxCfg} · Z${hrZone(m.maxHr, m.hrMaxCfg).z}` : '--', color: m.hasHr ? zoneCol(m.maxHr) : '#94a3b8' },
      m.distanceM
        ? { label: 'DISTANCE', val: `${fmtMiles(m.distanceM)} mi`, sub: `${fmtPace(paceSecPerMile(m.durationSec, m.distanceM))} /mi pace`, color: '#fbbf24' }
        : z45Sec >= 60
        ? { label: 'Z4+Z5 HR', val: fmtMs(z45Sec), sub: `Z2+Z3 ${fmtMs(z23Sec)}`, color: '#ff6b4a' }
        : { label: 'EST KCAL', val: m.kcal ? `${m.kcal}` : fmtMs(z23Sec), sub: m.kcal ? `Z2+Z3 ${fmtMs(z23Sec)}` : 'Aerobic HR', color: '#38bdf8' },
    ];
  } else if (isZ2) {
    const z23Sec = m.hrZones[1] + m.hrZones[2];
    tiles = [
      { label: 'AVG POWER', val: `${m.avgW} W`, sub: `${Math.round((m.avgW / m.ftp) * 100)}% FTP · NP ${m.npW}W`, color: '#4ade80' },
      m.hasHr
        ? { label: 'AVG / MAX HR', val: `${m.avgHr} / ${m.maxHr}`, sub: `${Math.round((m.maxHr / m.hrMaxCfg) * 100)}% HRmax · Z${hrZone(m.maxHr, m.hrMaxCfg).z}`, color: zoneCol(m.maxHr), parts: dualHrParts() }
        : { label: 'CADENCE', val: `${m.avgCad} rpm`, sub: `${m.kj} kJ total work`, color: '#fff' },
      m.decoupling != null
        ? { label: 'AEROBIC DRIFT', val: `${m.decoupling}%`, sub: `Pw:Hr · ${m.decoupling < 5 ? 'Solid Base' : 'Mild Drift'}`, color: m.decoupling < 5 ? '#4ade80' : '#fbbf24' }
        : { label: 'Z2 POWER', val: m.z2PowerPct != null ? `${m.z2PowerPct}%` : '--', sub: m.targetW ? `Target ${m.targetW} W` : 'Steady base', color: '#4ade80' },
      m.ef != null
        ? { label: 'EFFICIENCY', val: `${m.ef.toFixed(2)}`, sub: `W/bpm · ${m.z2PowerPct ?? '--'}% in Z2`, color: '#38bdf8' }
        : { label: 'Z2+Z3 HR', val: m.hasHr ? fmtMs(z23Sec) : `${m.maxW} W`, sub: m.hasHr ? 'Aerobic bank' : 'Peak power', color: '#38bdf8' },
    ];
  } else if (isFree) {
    const z45Sec = m.hrZones[3] + m.hrZones[4];
    tiles = [
      { label: 'AVG POWER', val: `${m.avgW} W`, sub: `${Math.round((m.avgW / m.ftp) * 100)}% FTP · Max ${m.maxW}W`, color: '#60a5fa' },
      { label: 'NORM POWER', val: `${m.npW} W`, sub: `${m.kj} kJ · ${m.avgCad} RPM`, color: '#cbd5e1' },
      m.hasHr
        ? { label: 'AVG / MAX HR', val: `${m.avgHr} / ${m.maxHr}`, sub: `${Math.round((m.maxHr / m.hrMaxCfg) * 100)}% of ${m.hrMaxCfg} max`, color: zoneCol(m.maxHr), parts: dualHrParts() }
        : { label: 'MAX POWER', val: `${m.maxW} W`, sub: `${fmtMs(m.durationSec)} elapsed`, color: '#60a5fa' },
      m.hasHr
        ? { label: 'Z4+Z5 HR', val: fmtMs(z45Sec), sub: `Z5 ${fmtMs(m.hrZones[4])}`, color: '#fbbf24' }
        : { label: 'WORK', val: `${m.kj} kJ`, sub: m.kcal ? `~${m.kcal} kcal` : 'Free ride', color: '#38bdf8' },
    ];
  } else {
    // Z5 or HIIT
    const z5Sec = m.hrZones[4];
    const z45Sec = m.hrZones[3] + m.hrZones[4];
    const useZ5 = z5Sec >= 60;
    const workVal = m.workAvgW != null ? `${m.workAvgW} W` : `${m.avgW} W`;
    const workPct = m.workAvgW != null ? Math.round((m.workAvgW / m.ftp) * 100) : Math.round((m.avgW / m.ftp) * 100);
    tiles = [
      { label: 'WORK AVG', val: workVal, sub: `${workPct}% FTP · Max ${m.maxW}W`, color: '#ff6b4a' },
      {
        label: m.isBillat ? 'FLOAT / REST' : m.restAvgW != null ? 'REST AVG' : 'NORM POWER',
        val: m.restAvgW != null ? `${m.restAvgW} W` : `${m.npW} W`,
        sub: `All ${m.avgW}W · NP ${m.npW}W`,
        color: '#cbd5e1',
      },
      m.hasHr
        ? { label: 'HR AVG / MAX', val: `${m.avgHr} / ${m.maxHr}`, sub: `${Math.round((m.maxHr / m.hrMaxCfg) * 100)}% of ${m.hrMaxCfg} max`, color: zoneCol(m.maxHr), parts: dualHrParts() }
        : { label: 'AVG CADENCE', val: `${m.avgCad} rpm`, sub: `${m.kj} kJ total`, color: '#60a5fa' },
      m.hasHr
        ? { label: useZ5 ? 'Z5 HR BANK' : 'Z4+Z5 BANK', val: fmtMs(useZ5 ? z5Sec : z45Sec), sub: useZ5 ? `Z4+Z5 ${fmtMs(z45Sec)}` : `Peak ${m.maxHr} bpm`, color: useZ5 ? '#ff4d2e' : '#fbbf24' }
        : { label: 'TOTAL WORK', val: `${m.kj} kJ`, sub: m.kcal ? `~${m.kcal} kcal` : fmtMs(m.durationSec), color: '#fbbf24' },
    ];
  }

  const tw = (W - PAD * 2 - 3 * 18) / 4;
  tiles.forEach((t, i) => {
    const x = PAD + i * (tw + 18);
    ctx.fillStyle = '#111a24';
    ctx.strokeStyle = 'rgba(255,255,255,0.06)';
    ctx.lineWidth = 1.5;
    drawRoundedRect(ctx, x, 276, tw, 152, 22);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = MUT;
    ctx.font = font(800, 20);
    ctx.fillText(t.label, x + 20, 314);

    ctx.font = font(800, t.val.length > 7 ? 38 : 48);
    if (t.parts) {
      let cx = x + 20;
      for (const [txt, col] of t.parts) {
        ctx.fillStyle = col;
        ctx.fillText(txt, cx, 374);
        cx += ctx.measureText(txt).width;
      }
    } else {
      ctx.fillStyle = t.color;
      ctx.fillText(t.val, x + 20, 374);
    }

    ctx.fillStyle = '#94a3b8';
    ctx.font = font(600, 18);
    ctx.fillText(trunc(ctx, t.sub, tw - 36), x + 20, 408);
  });

  // Determine whether middle splits/physiology strip is shown
  const hasSplitsBlock =
    isRunCard ||
    (isZ2 && (m.half1 != null || m.z2PowerPct != null)) ||
    (m.mode === 'z5' && (m.isBillat ? m.billatSets.length > 0 : m.splits.length > 0)) ||
    (isHiit && m.workAvgW != null);

  // Expand chart panel downward cleanly when there's no splits block (Free Ride / Ruck) or no HR zones
  const panelX = PAD;
  const panelY = 452;
  const panelW = W - PAD * 2;
  const hasRoute = isHrOnly && m.route.length >= 2;
  const panelH = hasRoute ? 290 : hasSplitsBlock ? 434 : (m.hasHr ? 636 : 756);

  ctx.fillStyle = '#0b121b';
  ctx.strokeStyle = 'rgba(255,255,255,0.08)';
  ctx.lineWidth = 1.5;
  drawRoundedRect(ctx, panelX, panelY, panelW, panelH, 24);
  ctx.fill();
  ctx.stroke();

  // Panel Header & Legend
  ctx.fillStyle = MUT;
  ctx.font = font(800, 20);
  const panelTitle = isRunCard
    ? (m.hasHr ? 'SPEED PROFILE + HEART RATE' : 'SPEED PROFILE')
    : isHrOnly
      ? 'HEART RATE PROFILE'
      : m.hasHr
        ? 'POWER PROFILE + HEART RATE'
        : 'POWER PROFILE';
  ctx.fillText(panelTitle, panelX + 26, panelY + 38);

  const legendItems: { color: string; label: string; type: 'box' | 'line' | 'dash' }[] = [];
  if (isRunCard) {
    if (m.isGalloway) {
      legendItems.push({ color: '#22c55e', label: 'Jog mph', type: 'box' });
      legendItems.push({ color: '#64748b', label: 'Walk mph', type: 'box' });
    } else if (m.runZone === 'Z5') {
      legendItems.push({ color: '#ff4d2e', label: 'Work mph', type: 'box' });
      legendItems.push({ color: '#64748b', label: 'Walk mph', type: 'box' });
    } else {
      legendItems.push({ color: m.runZone === 'Z2' ? '#22c55e' : '#38bdf8', label: 'Speed mph', type: 'box' });
    }
  } else if (!isHrOnly) {
    if (isZ2) legendItems.push({ color: '#22c55e', label: 'Zone 2 W', type: 'box' });
    else if (isFree) legendItems.push({ color: '#ff6b4a', label: 'Power W', type: 'box' });
    else {
      legendItems.push({ color: '#ff4d2e', label: 'Work', type: 'box' });
      if (m.isBillat) legendItems.push({ color: '#22d3ee', label: 'Float', type: 'box' });
      if (m.restAvgW != null) legendItems.push({ color: '#64748b', label: 'Rest', type: 'box' });
    }
  }
  if (m.hasHr) legendItems.push({ color: '#ff3b6b', label: 'HR bpm', type: 'line' });
  if (!isHrOnly && !isRunCard && m.ftp > 0) legendItems.push({ color: 'rgba(255,255,255,0.45)', label: `FTP ${m.ftp}W`, type: 'dash' });

  let lx = panelX + panelW - 26;
  ctx.font = font(600, 18);
  for (let i = legendItems.length - 1; i >= 0; i--) {
    const it = legendItems[i];
    const lblW = ctx.measureText(it.label).width;
    lx -= lblW;
    ctx.fillStyle = '#cbd5e1';
    ctx.fillText(it.label, lx, panelY + 38);
    lx -= 24;
    if (it.type === 'box') {
      ctx.fillStyle = it.color;
      drawRoundedRect(ctx, lx, panelY + 24, 14, 14, 4);
      ctx.fill();
    } else if (it.type === 'line') {
      ctx.strokeStyle = it.color;
      ctx.lineWidth = 3.5;
      ctx.beginPath();
      ctx.moveTo(lx - 2, panelY + 31);
      ctx.lineTo(lx + 16, panelY + 31);
      ctx.stroke();
    } else {
      ctx.strokeStyle = it.color;
      ctx.lineWidth = 2;
      ctx.setLineDash([4, 3]);
      ctx.beginPath();
      ctx.moveTo(lx - 2, panelY + 31);
      ctx.lineTo(lx + 16, panelY + 31);
      ctx.stroke();
      ctx.setLineDash([]);
    }
    lx -= 18;
  }

  // Plot coordinates
  const px = panelX + (isHrOnly ? 66 : 76);
  const py = panelY + 68;
  const pw = panelW - (isHrOnly ? 104 : m.hasHr ? 144 : 108);
  const ph = panelH - 120;
  const maxBarW = m.bars.length ? Math.max(...m.bars.map((b) => b[2])) : m.maxW;
  const maxP = isZ2
    ? Math.max(200, Math.ceil((maxBarW + 25) / 50) * 50)
    : Math.max(250, Math.ceil((Math.max(maxBarW, m.workAvgW ?? 0, m.ftp) + 25) / 50) * 50);

  const maxBarMph = m.runBars.length ? Math.max(...m.runBars.map((b) => b[2])) : m.maxMph;
  const maxSpd = Math.max(6, Math.ceil((Math.max(maxBarMph, m.runTargetWorkMph ?? 0, m.maxMph) + 0.8) / 2) * 2);

  const isZ2Zone = isZ2 || (isRunCard && m.runZone === 'Z2');
  const isZ5Zone = !isHrOnly && !isZ2 && !isFree && (!isRunCard || m.runZone === 'Z5');

  const minHrInPts = m.hrPts.length ? Math.min(...m.hrPts.map((p) => p[1])) : 90;
  const minHrScale = isZ2Zone ? Math.min(80, Math.floor((minHrInPts - 8) / 10) * 10) : Math.min(80, Math.floor((minHrInPts - 6) / 10) * 10);
  const maxHrScale = isZ2Zone ? Math.max(150, m.maxHr + 10) : Math.max(m.hrMaxCfg + 4, m.maxHr + 10);

  const xOfT = (t: number): number => px + Math.max(0, Math.min(1, t / m.durationSec)) * pw;
  const yOfW = (watts: number): number => py + ph - Math.max(0, Math.min(1, watts / maxP)) * ph;
  const yOfSpd = (mph: number): number => py + ph - Math.max(0, Math.min(1, mph / maxSpd)) * ph;
  const yOfHr = (hr: number): number => py + ph - Math.max(0, Math.min(1, (hr - minHrScale) / Math.max(20, maxHrScale - minHrScale))) * ph;

  // Target HR band
  let z2BandInfo: { low: number; high: number; yTop: number } | null = null;
  if (m.hasHr) {
    if (isZ2Zone) {
      const z2Low = Math.round(m.hrMaxCfg * 0.6);
      const z2High = Math.round(m.hrMaxCfg * 0.7);
      const yTop = yOfHr(z2High);
      const yBot = yOfHr(z2Low);
      if (yBot > yTop) {
        ctx.fillStyle = 'rgba(56, 189, 248, 0.09)';
        ctx.fillRect(px, yTop, pw, yBot - yTop);
        z2BandInfo = { low: z2Low, high: z2High, yTop };
      }
    } else if (isZ5Zone) {
      const z5Thresh = Math.round(m.hrMaxCfg * 0.9);
      const yZ5 = yOfHr(z5Thresh);
      if (yZ5 > py) {
        ctx.fillStyle = 'rgba(255, 77, 46, 0.10)';
        ctx.fillRect(px, py, pw, yZ5 - py);
        ctx.fillStyle = 'rgba(255, 122, 97, 0.68)';
        ctx.font = font(700, 16);
        ctx.textAlign = 'right';
        ctx.fillText(`Z5 ≥${z5Thresh} bpm`, px + pw - 8, py + 18);
        ctx.textAlign = 'left';
      }
    }
  }

  // Horizontal grid + axis ticks
  if (isHrOnly) {
    const hrTicks: number[] = [];
    for (let hv = Math.ceil(minHrScale / 20) * 20; hv <= maxHrScale; hv += 20) hrTicks.push(hv);
    ctx.font = font(600, 18);
    for (const hv of hrTicks) {
      const y = yOfHr(hv);
      ctx.strokeStyle = 'rgba(255,255,255,0.08)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(px, y);
      ctx.lineTo(px + pw, y);
      ctx.stroke();
      ctx.fillStyle = '#94a3b8';
      ctx.textAlign = 'right';
      ctx.fillText(`${hv}`, px - 12, y + 6);
    }
    ctx.textAlign = 'left';
  } else if (isRunCard) {
    const stepSpd = maxSpd <= 5 ? 1 : 2;
    ctx.font = font(600, 18);
    for (let sv = 0; sv <= maxSpd; sv += stepSpd) {
      const y = yOfSpd(sv);
      ctx.strokeStyle = sv === 0 ? 'rgba(255,255,255,0.16)' : 'rgba(255,255,255,0.06)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(px, y);
      ctx.lineTo(px + pw, y);
      ctx.stroke();
      ctx.fillStyle = '#64748b';
      ctx.textAlign = 'right';
      ctx.fillText(`${sv}`, px - 12, y + 6);
    }
    ctx.textAlign = 'left';

    if (m.hasHr) {
      const hrStep = isZ2Zone ? 20 : 25;
      const startTick = Math.ceil((minHrScale + 5) / hrStep) * hrStep;
      ctx.font = font(600, 18);
      for (let hv = startTick; hv <= maxHrScale - 4; hv += hrStep) {
        const y = yOfHr(hv);
        ctx.fillStyle = 'rgba(255, 92, 133, 0.72)';
        ctx.fillText(`${hv}`, px + pw + 12, y + 6);
      }
    }
  } else {
    const stepW = maxP <= 250 ? 50 : 100;
    ctx.font = font(600, 18);
    for (let wv = 0; wv <= maxP; wv += stepW) {
      const y = yOfW(wv);
      ctx.strokeStyle = wv === 0 ? 'rgba(255,255,255,0.16)' : 'rgba(255,255,255,0.06)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(px, y);
      ctx.lineTo(px + pw, y);
      ctx.stroke();
      ctx.fillStyle = '#64748b';
      ctx.textAlign = 'right';
      ctx.fillText(`${wv}`, px - 12, y + 6);
    }
    ctx.textAlign = 'left';

    if (m.hasHr) {
      const hrStep = isZ2 ? 20 : 25;
      const startTick = Math.ceil((minHrScale + 5) / hrStep) * hrStep;
      ctx.font = font(600, 18);
      for (let hv = startTick; hv <= maxHrScale - 4; hv += hrStep) {
        const y = yOfHr(hv);
        ctx.fillStyle = 'rgba(255, 92, 133, 0.72)';
        ctx.fillText(`${hv}`, px + pw + 12, y + 6);
      }
    }
  }

  // Phase-aligned Speed Bars (Run) or Power Bars (Bike)
  if (isRunCard) {
    const drawSpdPill = (yLine: number, txt: string, color: string): void => {
      ctx.font = font(700, 15);
      const pwPill = ctx.measureText(txt).width + 16;
      const pillTop = Math.max(py + 4, Math.min(py + ph - 24, yLine - 24));
      ctx.fillStyle = 'rgba(11, 18, 27, 0.88)';
      drawRoundedRect(ctx, px + 8, pillTop, pwPill, 20, 6);
      ctx.fill();
      ctx.fillStyle = color;
      ctx.fillText(txt, px + 16, pillTop + 15);
    };

    for (const [t0, t1, mph, kind] of m.runBars) {
      if (mph <= 0.05) continue;
      const bx0 = xOfT(t0);
      const bx1 = xOfT(t1);
      const bwRaw = bx1 - bx0;
      const gap = bwRaw > 14 ? 2.5 : 1.4;
      const bx = bx0 + gap / 2;
      const bwBar = Math.max(2, bwRaw - gap);
      const by = yOfSpd(mph);
      const bh = Math.max(2, py + ph - by);
      const [cTop, cBot] = kind === 'work'
        ? (m.runZone === 'Z5' ? PHASE_GRAD.work : PHASE_GRAD.steady)
        : kind === 'steady'
          ? (m.runZone === 'Z2' ? PHASE_GRAD.steady : ['#38bdf8', '#0284c7'])
          : (PHASE_GRAD[kind] ?? PHASE_GRAD.rest);
      const barGrad = ctx.createLinearGradient(0, by, 0, py + ph);
      barGrad.addColorStop(0, cTop);
      barGrad.addColorStop(1, cBot);
      ctx.fillStyle = barGrad;
      const rad = Math.min(4, bwBar * 0.35, bh * 0.5);
      drawRoundedRect(ctx, bx, by, bwBar, bh, [rad, rad, 0, 0]);
      ctx.fill();
    }

    if (m.isGalloway && m.runWorkAvgMph != null) {
      const yWork = yOfSpd(m.runWorkAvgMph);
      ctx.save();
      ctx.setLineDash([8, 5]);
      ctx.lineWidth = 2;
      ctx.strokeStyle = 'rgba(74, 222, 128, 0.85)';
      ctx.beginPath();
      ctx.moveTo(px, yWork);
      ctx.lineTo(px + pw, yWork);
      ctx.stroke();
      const yRest = m.runRestAvgMph != null ? yOfSpd(m.runRestAvgMph) : null;
      const showRest = yRest != null && Math.abs(yRest - yWork) >= 28;
      if (showRest && yRest != null) {
        ctx.strokeStyle = 'rgba(148, 163, 184, 0.78)';
        ctx.beginPath();
        ctx.moveTo(px, yRest);
        ctx.lineTo(px + pw, yRest);
        ctx.stroke();
      }
      ctx.restore();
      drawSpdPill(yWork, `JOG AVG ${m.runWorkAvgMph.toFixed(1)} MPH`, '#4ade80');
      if (showRest && yRest != null && m.runRestAvgMph != null) {
        drawSpdPill(yRest, `WALK AVG ${m.runRestAvgMph.toFixed(1)} MPH`, '#cbd5e1');
      }
    } else if (m.runZone === 'Z5' && m.runWorkAvgMph != null) {
      const yWork = yOfSpd(m.runWorkAvgMph);
      ctx.save();
      ctx.setLineDash([8, 5]);
      ctx.lineWidth = 2;
      ctx.strokeStyle = 'rgba(255, 138, 112, 0.85)';
      ctx.beginPath();
      ctx.moveTo(px, yWork);
      ctx.lineTo(px + pw, yWork);
      ctx.stroke();
      const yRest = m.runRestAvgMph != null ? yOfSpd(m.runRestAvgMph) : null;
      const showRest = yRest != null && Math.abs(yRest - yWork) >= 28;
      if (showRest && yRest != null) {
        ctx.strokeStyle = 'rgba(148, 163, 184, 0.78)';
        ctx.beginPath();
        ctx.moveTo(px, yRest);
        ctx.lineTo(px + pw, yRest);
        ctx.stroke();
      }
      ctx.restore();
      drawSpdPill(yWork, `WORK AVG ${m.runWorkAvgMph.toFixed(1)} MPH`, '#ff9b85');
      if (showRest && yRest != null && m.runRestAvgMph != null) {
        drawSpdPill(yRest, `WALK AVG ${m.runRestAvgMph.toFixed(1)} MPH`, '#cbd5e1');
      }
    } else if (m.runTargetWorkMph != null) {
      const yTgt = yOfSpd(m.runTargetWorkMph);
      ctx.save();
      ctx.setLineDash([8, 5]);
      ctx.lineWidth = 2;
      ctx.strokeStyle = 'rgba(74, 222, 128, 0.85)';
      ctx.beginPath();
      ctx.moveTo(px, yTgt);
      ctx.lineTo(px + pw, yTgt);
      ctx.stroke();
      ctx.restore();
      drawSpdPill(yTgt, `TARGET ${m.runTargetWorkMph.toFixed(1)} MPH`, '#4ade80');
    }
  } else if (!isHrOnly) {
    for (const [t0, t1, watts, kind] of m.bars) {
      const bx0 = xOfT(t0);
      const bx1 = xOfT(t1);
      const bwRaw = bx1 - bx0;
      const gap = bwRaw > 14 ? 2.5 : 1.4;
      const bx = bx0 + gap / 2;
      const bwBar = Math.max(2, bwRaw - gap);
      const by = yOfW(watts);
      const bh = Math.max(2, py + ph - by);
      const [cTop, cBot] = PHASE_GRAD[kind] ?? PHASE_GRAD.rest;
      const barGrad = ctx.createLinearGradient(0, by, 0, py + ph);
      barGrad.addColorStop(0, cTop);
      barGrad.addColorStop(1, cBot);
      ctx.fillStyle = barGrad;
      const rad = Math.min(4, bwBar * 0.35, bh * 0.5);
      drawRoundedRect(ctx, bx, by, bwBar, bh, [rad, rad, 0, 0]);
      ctx.fill();
    }

    // FTP dashed line
    if (m.ftp > 0 && m.ftp <= maxP) {
      const yFtp = yOfW(m.ftp);
      ctx.save();
      ctx.strokeStyle = 'rgba(255,255,255,0.34)';
      ctx.lineWidth = 1.6;
      ctx.setLineDash([6, 5]);
      ctx.beginPath();
      ctx.moveTo(px, yFtp);
      ctx.lineTo(px + pw, yFtp);
      ctx.stroke();
      ctx.restore();
    }

    // Target / Work Avg / Rest Avg dashed lines
    if (isZ2 && m.targetW) {
      const yTgt = yOfW(m.targetW);
      ctx.save();
      ctx.strokeStyle = 'rgba(74, 222, 128, 0.85)';
      ctx.lineWidth = 2;
      ctx.setLineDash([8, 5]);
      ctx.beginPath();
      ctx.moveTo(px, yTgt);
      ctx.lineTo(px + pw, yTgt);
      ctx.stroke();
      ctx.restore();
      ctx.fillStyle = 'rgba(11, 18, 27, 0.88)';
      drawRoundedRect(ctx, px + 8, yTgt - 24, 132, 20, 6);
      ctx.fill();
      ctx.fillStyle = '#4ade80';
      ctx.font = font(700, 15);
      ctx.fillText(`TARGET ${m.targetW}W`, px + 14, yTgt - 9);
    } else if (!isZ2 && m.workAvgW != null) {
      const yWork = yOfW(m.workAvgW);
      ctx.save();
      ctx.setLineDash([8, 5]);
      ctx.lineWidth = 2;
      ctx.strokeStyle = 'rgba(255, 138, 112, 0.85)';
      ctx.beginPath();
      ctx.moveTo(px, yWork);
      ctx.lineTo(px + pw, yWork);
      ctx.stroke();
      if (m.restAvgW != null) {
        const yRest = yOfW(m.restAvgW);
        ctx.strokeStyle = 'rgba(148, 163, 184, 0.78)';
        ctx.beginPath();
        ctx.moveTo(px, yRest);
        ctx.lineTo(px + pw, yRest);
        ctx.stroke();
      }
      ctx.restore();

      ctx.fillStyle = 'rgba(11, 18, 27, 0.88)';
      drawRoundedRect(ctx, px + 8, yWork - 24, 136, 20, 6);
      ctx.fill();
      ctx.fillStyle = '#ff9b85';
      ctx.font = font(700, 15);
      ctx.fillText(`WORK AVG ${m.workAvgW}W`, px + 14, yWork - 9);

      if (m.restAvgW != null) {
        const yRest = yOfW(m.restAvgW);
        ctx.fillStyle = 'rgba(11, 18, 27, 0.88)';
        drawRoundedRect(ctx, px + 8, yRest - 24, 130, 20, 6);
        ctx.fill();
        ctx.fillStyle = '#cbd5e1';
        ctx.fillText(`REST AVG ${m.restAvgW}W`, px + 14, yRest - 9);
      }
    }
  }

  if (z2BandInfo) {
    const pkX = m.maxHr > 0 ? xOfT(m.peakHrT) : 0;
    const pkY = m.maxHr > 0 ? yOfHr(m.maxHr) : 0;
    const pkPillY = pkY - 34 < py + 6 ? pkY + 14 : pkY - 32;
    const peakNearRight = m.maxHr > 0 && pkX > px + pw - 240 && Math.abs((pkPillY + 12) - (z2BandInfo.yTop + 14)) < 52;
    const z2Txt = `Z2 HR ${z2BandInfo.low}–${z2BandInfo.high}`;
    ctx.font = font(700, 15);
    const z2W = ctx.measureText(z2Txt).width + 14;
    const z2X = peakNearRight ? px + 8 : px + pw - z2W - 8;
    const z2Y = z2BandInfo.yTop + 4;
    ctx.fillStyle = 'rgba(11, 18, 27, 0.86)';
    drawRoundedRect(ctx, z2X, z2Y, z2W, 20, 6);
    ctx.fill();
    ctx.fillStyle = 'rgba(56, 189, 248, 0.85)';
    ctx.textAlign = 'left';
    ctx.fillText(z2Txt, z2X + 7, z2Y + 15);
  }

  // Smooth HR Curve Overlay
  if (m.hasHr && m.hrPts.length > 1) {
    const pts = m.hrPts.map(([t, hr]) => ({ x: xOfT(t), y: yOfHr(hr) }));

    if (isHrOnly) {
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(pts[0].x, py + ph);
      ctx.lineTo(pts[0].x, pts[0].y);
      for (let i = 1; i < pts.length - 1; i++) {
        const mx = (pts[i].x + pts[i + 1].x) / 2;
        const my = (pts[i].y + pts[i + 1].y) / 2;
        ctx.quadraticCurveTo(pts[i].x, pts[i].y, mx, my);
      }
      ctx.lineTo(pts[pts.length - 1].x, pts[pts.length - 1].y);
      ctx.lineTo(pts[pts.length - 1].x, py + ph);
      ctx.closePath();
      const area = ctx.createLinearGradient(0, py, 0, py + ph);
      area.addColorStop(0, 'rgba(255, 59, 107, 0.32)');
      area.addColorStop(1, 'rgba(255, 59, 107, 0.02)');
      ctx.fillStyle = area;
      ctx.fill();
      ctx.restore();
    }

    ctx.save();
    ctx.beginPath();
    ctx.moveTo(pts[0].x, pts[0].y);
    for (let i = 1; i < pts.length - 1; i++) {
      const mx = (pts[i].x + pts[i + 1].x) / 2;
      const my = (pts[i].y + pts[i + 1].y) / 2;
      ctx.quadraticCurveTo(pts[i].x, pts[i].y, mx, my);
    }
    ctx.lineTo(pts[pts.length - 1].x, pts[pts.length - 1].y);

    ctx.strokeStyle = 'rgba(255, 59, 107, 0.35)';
    ctx.lineWidth = 8;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.stroke();

    ctx.strokeStyle = '#ff3b6b';
    ctx.lineWidth = 4;
    ctx.stroke();

    ctx.strokeStyle = 'rgba(255, 228, 236, 0.85)';
    ctx.lineWidth = 1.6;
    ctx.stroke();
    ctx.restore();

    if (m.maxHr > 0) {
      const pkX = xOfT(m.peakHrT);
      const pkY = yOfHr(m.maxHr);
      ctx.fillStyle = '#ff3b6b';
      ctx.beginPath();
      ctx.arc(pkX, pkY, 7, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = '#fff';
      ctx.lineWidth = 2.5;
      ctx.stroke();

      const pillTxt = `PEAK ${m.maxHr}`;
      ctx.font = font(800, 16);
      const pillW = ctx.measureText(pillTxt).width + 18;
      const pillX = Math.max(px + 6, Math.min(px + pw - pillW - 6, pkX - pillW / 2));
      const pillY = pkY - 34 < py + 6 ? pkY + 14 : pkY - 32;
      ctx.fillStyle = 'rgba(18, 10, 16, 0.92)';
      ctx.strokeStyle = '#ff3b6b';
      ctx.lineWidth = 1.5;
      drawRoundedRect(ctx, pillX, pillY, pillW, 24, 12);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = '#ffd6e0';
      ctx.fillText(pillTxt, pillX + 9, pillY + 17);
    }
  }

  // X-axis time ticks (adapts cleanly for short sprints vs 45m rides)
  ctx.fillStyle = '#64748b';
  ctx.font = font(600, 18);
  const totalMin = m.durationSec / 60;
  if (totalMin < 5) {
    const steps = 4;
    for (let i = 0; i <= steps; i++) {
      const sec = Math.round((m.durationSec * i) / steps);
      ctx.textAlign = i === 0 ? 'left' : i === steps ? 'right' : 'center';
      ctx.fillText(fmtMs(sec), xOfT(sec), py + ph + 28);
    }
  } else {
    const tickStep = totalMin >= 40 ? 10 : totalMin >= 15 ? 5 : 2;
    const endMin = Math.floor(totalMin);
    for (let min = 0; min <= endMin; min += tickStep) {
      ctx.textAlign = min === 0 ? 'left' : min >= endMin - 1 ? 'right' : 'center';
      ctx.fillText(`${min}m`, xOfT(min * 60), py + ph + 28);
    }
  }
  ctx.textAlign = 'left';

  // Adaptive Splits / Physiology Section
  const nextY = 910;
  if (hasSplitsBlock) {
    ctx.fillStyle = MUT;
    ctx.font = font(800, 20);
    const secLabel = isRunCard
      ? (m.isGalloway
          ? 'RUN / WALK BREAKDOWN'
          : m.runZone === 'Z5' && m.runSplits.length > 0
            ? 'INTERVAL SPLITS'
            : m.runMileSplits.length >= 2
              ? 'MILE SPLITS'
              : m.runHalf1 && m.runHalf2
                ? 'PACING & AEROBIC DRIFT'
                : 'RUN SUMMARY')
      : isZ2
        ? 'AEROBIC DRIFT & EFFICIENCY'
        : isHiit
          ? 'INTERVAL SUMMARY'
          : m.isBillat
            ? 'SET BREAKDOWN'
            : 'INTERVAL SPLITS';
    ctx.fillText(secLabel, PAD, nextY + 18);

    const drawThreeCards = (cards: { title: string; big: string; sub: string; col: string; bigSize?: number }[]): void => {
      const cw = (W - PAD * 2 - 2 * 18) / 3;
      cards.forEach((c, idx) => {
        const cx = PAD + idx * (cw + 18);
        ctx.fillStyle = '#111a24';
        ctx.strokeStyle = 'rgba(255,255,255,0.06)';
        ctx.lineWidth = 1.5;
        drawRoundedRect(ctx, cx, nextY + 34, cw, 146, 18);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = MUT;
        ctx.font = font(800, 19);
        ctx.fillText(trunc(ctx, c.title, cw - 36), cx + 20, nextY + 68);
        ctx.fillStyle = c.col;
        ctx.font = font(800, c.bigSize ?? (c.big.length > 8 ? 36 : 44));
        ctx.fillText(trunc(ctx, c.big, cw - 36), cx + 20, nextY + 124);
        ctx.fillStyle = '#94a3b8';
        ctx.font = font(600, 17);
        ctx.fillText(trunc(ctx, c.sub, cw - 36), cx + 20, nextY + 158);
      });
    };

    if (isRunCard) {
      if (m.isGalloway) {
        const jogPace = m.runWorkAvgMph != null && m.runWorkAvgMph >= 0.5 ? `${fmtPace(3600 / m.runWorkAvgMph)} /mi` : '--';
        const walkPace = m.runRestAvgMph != null && m.runRestAvgMph >= 0.5 ? `${fmtPace(3600 / m.runRestAvgMph)} /mi` : '--';
        const thirdCard = m.runDecoupling != null
          ? {
              title: 'AEROBIC DRIFT',
              big: `${m.runDecoupling > 0 ? '+' : ''}${m.runDecoupling.toFixed(1)}%`,
              sub: [
                m.vertGainFt > 0 ? `+${m.vertGainFt} ft` : '',
                m.avgInclinePct != null && m.avgInclinePct > 0 ? `${m.avgInclinePct.toFixed(1)}%` : '',
                m.runHalf1 && m.runHalf2 ? `${m.runHalf1.hr}→${m.runHalf2.hr} bpm` : '',
              ].filter(Boolean).join(' · ') || 'Spd:Hr drift',
              col: m.runDecoupling <= 5 ? '#4ade80' : m.runDecoupling <= 10 ? '#fbbf24' : '#ff6b4a',
            }
          : {
              title: 'GRADE & CLIMB',
              big: m.vertGainFt > 0
                ? `+${m.vertGainFt} ft`
                : m.avgInclinePct != null
                  ? `${m.avgInclinePct.toFixed(1)}%`
                  : `${m.maxMph.toFixed(1)} mph`,
              sub: m.avgInclinePct != null
                ? `Avg ${m.avgInclinePct.toFixed(1)}% grade · Pk ${m.maxMph.toFixed(1)} mph`
                : `Peak ${m.maxMph.toFixed(1)} mph`,
              col: '#38bdf8',
            };
        drawThreeCards([
          {
            title: m.runWorkReps > 0 ? `JOG · ${m.runWorkReps} REPS` : 'JOG AVG',
            big: jogPace,
            sub: [
              m.runWorkAvgMph != null ? `${m.runWorkAvgMph.toFixed(1)} mph` : '--',
              m.runWorkPeakHrAvg ? `Pk ${m.runWorkPeakHrAvg} bpm` : '',
            ].filter(Boolean).join(' · '),
            col: '#4ade80',
            bigSize: 38,
          },
          {
            title: 'WALK RECOVERY',
            big: walkPace,
            sub: [
              m.runRestAvgMph != null ? `${m.runRestAvgMph.toFixed(1)} mph` : '',
              m.runRecDropAvg != null && m.runRecDropAvg > 0 ? `HR −${m.runRecDropAvg} bpm` : '',
            ].filter(Boolean).join(' · ') || 'Active walk',
            col: '#cbd5e1',
            bigSize: 38,
          },
          thirdCard,
        ]);
      } else if (m.runZone === 'Z5' && m.runSplits.length > 0) {
        const n = m.runSplits.length;
        const gap = 14;
        const cw = (W - PAD * 2 - (n - 1) * gap) / n;
        m.runSplits.forEach((sp, idx) => {
          const cx = PAD + idx * (cw + gap);
          ctx.fillStyle = '#111a24';
          ctx.strokeStyle = 'rgba(255,255,255,0.06)';
          ctx.lineWidth = 1.5;
          drawRoundedRect(ctx, cx, nextY + 34, cw, 108, 16);
          ctx.fill();
          ctx.stroke();
          ctx.fillStyle = MUT;
          ctx.font = font(800, 18);
          ctx.fillText(`REP ${sp.n}`, cx + 16, nextY + 64);
          ctx.fillStyle = '#fff';
          ctx.font = font(800, n >= 5 ? 30 : 34);
          ctx.fillText(`${sp.mph.toFixed(1)} mph`, cx + 16, nextY + 104);
          ctx.fillStyle = sp.peakHr > 0 ? hrZoneColor(sp.peakHr, m.hrMaxCfg) : '#94a3b8';
          ctx.font = font(700, 18);
          ctx.fillText(
            sp.peakHr > 0
              ? `Pk ${sp.peakHr} bpm${sp.paceSec ? ` · ${fmtPace(sp.paceSec)}` : ''}`
              : (sp.paceSec ? `${fmtPace(sp.paceSec)} /mi` : fmtMs(sp.sec)),
            cx + 16,
            nextY + 129,
          );
        });

        const recs = m.runSplits
          .filter((s) => s.recSec != null)
          .map((s) => {
            if (s.recEndHr && s.recPeakHr) {
              return `${fmtMs(s.recSec!)} → ${s.recEndHr} (−${Math.max(0, s.recPeakHr - s.recEndHr)})`;
            }
            return `${fmtMs(s.recSec!)} @ ${(s.recMph ?? 0).toFixed(1)} mph`;
          });
        if (recs.length) {
          ctx.fillStyle = '#94a3b8';
          ctx.font = font(600, 20);
          ctx.fillText(trunc(ctx, `Recoveries:  ${recs.join('   ·   ')}`, W - PAD * 2), PAD, nextY + 178);
        }
      } else if (m.runMileSplits.length >= 2 && m.runMileSplits.length <= 4) {
        const n = m.runMileSplits.length;
        const gap = 16;
        const cw = (W - PAD * 2 - (n - 1) * gap) / n;
        m.runMileSplits.forEach((sp, idx) => {
          const cx = PAD + idx * (cw + gap);
          ctx.fillStyle = '#111a24';
          ctx.strokeStyle = 'rgba(255,255,255,0.06)';
          ctx.lineWidth = 1.5;
          drawRoundedRect(ctx, cx, nextY + 34, cw, 146, 18);
          ctx.fill();
          ctx.stroke();
          ctx.fillStyle = MUT;
          ctx.font = font(800, 19);
          ctx.fillText(`MILE ${sp.mile}`, cx + 18, nextY + 68);
          ctx.fillStyle = '#4ade80';
          ctx.font = font(800, n >= 4 ? 32 : 38);
          ctx.fillText(`${sp.paceText} /mi`, cx + 18, nextY + 122);
          ctx.fillStyle = '#94a3b8';
          ctx.font = font(600, 17);
          const sub = [
            `${sp.mph.toFixed(1)} mph`,
            sp.avgHr > 0 ? `${sp.avgHr} bpm` : '',
            sp.avgInc != null && sp.avgInc > 0 ? `${sp.avgInc.toFixed(1)}%` : '',
          ].filter(Boolean).join(' · ');
          ctx.fillText(trunc(ctx, sub, cw - 32), cx + 18, nextY + 158);
        });
      } else if (m.runMileSplits.length >= 5) {
        const boxW = W - PAD * 2;
        ctx.fillStyle = '#111a24';
        ctx.strokeStyle = 'rgba(255,255,255,0.06)';
        ctx.lineWidth = 1.5;
        drawRoundedRect(ctx, PAD, nextY + 34, boxW, 146, 18);
        ctx.fill();
        ctx.stroke();

        const shown = m.runMileSplits.slice(0, 6);
        const colW = (boxW - 48) / 2;
        shown.forEach((sp, idx) => {
          const col = idx < 3 ? 0 : 1;
          const row = idx % 3;
          const rx = PAD + 24 + col * colW;
          const ry = nextY + 70 + row * 38;
          ctx.fillStyle = MUT;
          ctx.font = font(800, 18);
          ctx.fillText(`MI ${sp.mile}`, rx, ry);
          ctx.fillStyle = '#fff';
          ctx.font = font(800, 22);
          ctx.fillText(`${sp.paceText} /mi`, rx + 62, ry);
          ctx.fillStyle = '#94a3b8';
          ctx.font = font(600, 18);
          const meta = [
            `${sp.mph.toFixed(1)} mph`,
            sp.avgHr > 0 ? `${sp.avgHr} bpm` : '',
          ].filter(Boolean).join(' · ');
          ctx.fillText(trunc(ctx, meta, colW - 186), rx + 178, ry);
        });
      } else if (m.runHalf1 && m.runHalf2) {
        drawThreeCards([
          {
            title: '1ST HALF',
            big: m.runHalf1.paceSec ? `${fmtPace(m.runHalf1.paceSec)} /mi` : `${m.runHalf1.mph.toFixed(1)} mph`,
            sub: `${m.runHalf1.mph.toFixed(1)} mph · ${m.runHalf1.hr} bpm`,
            col: '#cbd5e1',
            bigSize: 38,
          },
          {
            title: '2ND HALF',
            big: m.runHalf2.paceSec ? `${fmtPace(m.runHalf2.paceSec)} /mi` : `${m.runHalf2.mph.toFixed(1)} mph`,
            sub: `${m.runHalf2.mph.toFixed(1)} mph · ${m.runHalf2.hr} bpm`,
            col: '#cbd5e1',
            bigSize: 38,
          },
          m.runDecoupling != null
            ? {
                title: 'AEROBIC DRIFT',
                big: `${m.runDecoupling > 0 ? '+' : ''}${m.runDecoupling.toFixed(1)}%`,
                sub: `${m.vertGainFt > 0 ? `+${m.vertGainFt} ft · ` : ''}Spd:Hr ${m.runDecoupling <= 5 ? 'Solid' : 'Drift'}`,
                col: m.runDecoupling <= 5 ? '#4ade80' : '#fbbf24',
              }
            : {
                title: 'GRADE & CLIMB',
                big: m.vertGainFt > 0 ? `+${m.vertGainFt} ft` : `${(m.avgInclinePct ?? 0).toFixed(1)}%`,
                sub: `Avg ${(m.avgInclinePct ?? 0).toFixed(1)}% grade`,
                col: '#38bdf8',
              },
        ]);
      } else {
        drawThreeCards([
          {
            title: 'AVG SPEED',
            big: `${m.avgMph.toFixed(1)} mph`,
            sub: m.avgPaceSec != null ? `${fmtPace(m.avgPaceSec)} /mi pace` : 'Belt speed',
            col: '#4ade80',
            bigSize: 38,
          },
          {
            title: 'PEAK SPEED',
            big: `${m.maxMph.toFixed(1)} mph`,
            sub: m.maxMph >= 0.5 ? `${fmtPace(3600 / m.maxMph)} /mi peak` : 'Top speed',
            col: '#ffffff',
            bigSize: 38,
          },
          {
            title: 'GRADE & CLIMB',
            big: m.vertGainFt > 0 ? `+${m.vertGainFt} ft` : m.avgInclinePct != null ? `${m.avgInclinePct.toFixed(1)}%` : '--',
            sub: m.avgInclinePct != null ? `Avg ${m.avgInclinePct.toFixed(1)}% grade` : 'Treadmill',
            col: '#38bdf8',
          },
        ]);
      }
    } else if (isZ2) {
      const cards = [
        m.half1
          ? { title: '1ST HALF', big: `${m.half1.w} W`, sub: `${m.half1.hr} bpm · EF ${m.half1.ef.toFixed(2)}`, col: '#cbd5e1' }
          : { title: 'AVG POWER', big: `${m.avgW} W`, sub: `${Math.round((m.avgW / m.ftp) * 100)}% of ${m.ftp}W FTP`, col: '#cbd5e1' },
        m.half2
          ? { title: '2ND HALF', big: `${m.half2.w} W`, sub: `${m.half2.hr} bpm · EF ${m.half2.ef.toFixed(2)}`, col: '#cbd5e1' }
          : { title: 'NORM POWER', big: `${m.npW} W`, sub: `${m.kj} kJ · ${m.avgCad} RPM`, col: '#cbd5e1' },
        {
          title: 'Z2 COMPLIANCE',
          big: m.z2PowerPct != null ? `${m.z2PowerPct}%` : '--',
          sub: m.z2PowerSec != null
            ? `${fmtMs(m.z2PowerSec)} in Z2${m.decoupling != null ? ` · Drift ${m.decoupling}%` : ''}`
            : 'Steady state',
          col: '#4ade80',
        },
      ];
      const cw = (W - PAD * 2 - 2 * 18) / 3;
      cards.forEach((c, idx) => {
        const cx = PAD + idx * (cw + 18);
        ctx.fillStyle = '#111a24';
        ctx.strokeStyle = 'rgba(255,255,255,0.06)';
        ctx.lineWidth = 1.5;
        drawRoundedRect(ctx, cx, nextY + 34, cw, 146, 18);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = MUT;
        ctx.font = font(800, 19);
        ctx.fillText(c.title, cx + 20, nextY + 68);
        ctx.fillStyle = c.col;
        ctx.font = font(800, 44);
        ctx.fillText(c.big, cx + 20, nextY + 124);
        ctx.fillStyle = '#94a3b8';
        ctx.font = font(600, 17);
        ctx.fillText(trunc(ctx, c.sub, cw - 36), cx + 20, nextY + 158);
      });
    } else if (isHiit) {
      const cards = [
        { title: 'BEST ROUND', big: `${m.hiitBestW ?? m.maxW} W`, sub: `Peak sprint ${m.maxW} W`, col: '#ff6b4a' },
        { title: 'WORK AVG', big: `${m.workAvgW ?? m.avgW} W`, sub: `${m.avgCad} RPM average`, col: '#fff' },
        { title: 'REST AVG', big: `${m.restAvgW ?? 0} W`, sub: `${m.kj} kJ total work`, col: '#cbd5e1' },
      ];
      const cw = (W - PAD * 2 - 2 * 18) / 3;
      cards.forEach((c, idx) => {
        const cx = PAD + idx * (cw + 18);
        ctx.fillStyle = '#111a24';
        ctx.strokeStyle = 'rgba(255,255,255,0.06)';
        ctx.lineWidth = 1.5;
        drawRoundedRect(ctx, cx, nextY + 34, cw, 146, 18);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = MUT;
        ctx.font = font(800, 19);
        ctx.fillText(c.title, cx + 20, nextY + 68);
        ctx.fillStyle = c.col;
        ctx.font = font(800, 44);
        ctx.fillText(c.big, cx + 20, nextY + 124);
        ctx.fillStyle = '#94a3b8';
        ctx.font = font(600, 17);
        ctx.fillText(trunc(ctx, c.sub, cw - 36), cx + 20, nextY + 158);
      });
    } else if (m.isBillat) {
      const cw = (W - PAD * 2 - 2 * 18) / Math.max(1, m.billatSets.length);
      m.billatSets.forEach((sp, idx) => {
        const cx = PAD + idx * (cw + 18);
        ctx.fillStyle = '#111a24';
        ctx.strokeStyle = 'rgba(255,255,255,0.06)';
        ctx.lineWidth = 1.5;
        drawRoundedRect(ctx, cx, nextY + 34, cw, 146, 18);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = MUT;
        ctx.font = font(800, 19);
        ctx.fillText(sp.label, cx + 20, nextY + 68);
        if (sp.hrFrom != null && sp.hrTo != null) {
          ctx.fillStyle = '#cbd5e1';
          ctx.font = font(800, 42);
          ctx.fillText(`${sp.w} W`, cx + 20, nextY + 124);
          ctx.fillStyle = '#38bdf8';
          ctx.font = font(700, 19);
          ctx.fillText(
            sp.hrTo > 0 ? `HR ${sp.hrFrom} → ${sp.hrTo} bpm (−${Math.max(0, sp.hrFrom - sp.hrTo)})` : 'Recovery block',
            cx + 20,
            nextY + 158,
          );
        } else {
          ctx.fillStyle = '#ff6b4a';
          ctx.font = font(800, 44);
          ctx.fillText(`${sp.w} W`, cx + 20, nextY + 122);
          ctx.fillStyle = '#94a3b8';
          ctx.font = font(600, 17);
          const sub = [sp.range, sp.floatW != null ? `Float ${sp.floatW}W` : '', sp.peakHr ? `Pk ${sp.peakHr}` : '']
            .filter(Boolean)
            .join(' · ');
          ctx.fillText(trunc(ctx, sub, cw - 36), cx + 20, nextY + 158);
        }
      });
    } else {
      const n = m.splits.length;
      const gap = 14;
      const cw = (W - PAD * 2 - (n - 1) * gap) / n;
      m.splits.forEach((sp, idx) => {
        const cx = PAD + idx * (cw + gap);
        ctx.fillStyle = '#111a24';
        ctx.strokeStyle = 'rgba(255,255,255,0.06)';
        ctx.lineWidth = 1.5;
        drawRoundedRect(ctx, cx, nextY + 34, cw, 108, 16);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = MUT;
        ctx.font = font(800, 18);
        ctx.fillText(`REP ${sp.n}`, cx + 16, nextY + 64);
        ctx.fillStyle = '#fff';
        ctx.font = font(800, n >= 5 ? 32 : 36);
        ctx.fillText(`${sp.w} W`, cx + 16, nextY + 104);
        ctx.fillStyle = sp.peakHr > 0 ? hrZoneColor(sp.peakHr, m.hrMaxCfg) : '#94a3b8';
        ctx.font = font(700, 18);
        ctx.fillText(sp.peakHr > 0 ? `Peak ${sp.peakHr} bpm` : fmtMs(sp.sec), cx + 16, nextY + 129);
      });

      const recs = m.splits
        .filter((s) => s.recSec != null)
        .map((s) => {
          if (s.recEndHr && s.recPeakHr) {
            return `${fmtMs(s.recSec!)} → ${s.recEndHr} (−${Math.max(0, s.recPeakHr - s.recEndHr)})`;
          }
          return `${fmtMs(s.recSec!)} @ ${s.recW ?? 0}W`;
        });
      if (recs.length) {
        ctx.fillStyle = '#94a3b8';
        ctx.font = font(600, 20);
        ctx.fillText(trunc(ctx, `Recoveries:  ${recs.join('   ·   ')}`, W - PAD * 2), PAD, nextY + 178);
      }
    }
  }

  // GPS route panel (outdoor ruck): the walked path drawn offline, no map tiles
  if (hasRoute) {
    const ry = panelY + panelH + 20;
    const rh = 1100 - ry;
    ctx.fillStyle = '#0b121b';
    ctx.strokeStyle = 'rgba(255,255,255,0.08)';
    ctx.lineWidth = 1.5;
    drawRoundedRect(ctx, PAD, ry, W - PAD * 2, rh, 24);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = MUT;
    ctx.font = font(800, 20);
    ctx.fillText('ROUTE', PAD + 26, ry + 38);
    if (m.distanceM) {
      ctx.textAlign = 'right';
      ctx.fillStyle = '#fbbf24';
      ctx.font = font(800, 22);
      ctx.fillText(`${fmtMiles(m.distanceM)} MI`, W - PAD - 26, ry + 38);
      ctx.textAlign = 'left';
    }
    const bw2 = W - PAD * 2 - 52;
    const bh2 = rh - 78;
    const rawStrokes = m.routeStrokes.length ? m.routeStrokes.filter((st) => st.pts.length >= 2) : [];
    const flatPts = rawStrokes.length ? rawStrokes.flatMap((st) => st.pts) : m.route;
    const pr = projectRoute(flatPts, bw2, bh2, 16);
    if (pr) {
      ctx.save();
      ctx.translate(PAD + 26, ry + 58);
      ctx.lineCap = 'round';
      ctx.lineJoin = 'round';
      if (rawStrokes.length > 1) {
        const projStrokes: [number, number][][] = [];
        let cursor = 0;
        for (const st of rawStrokes) {
          projStrokes.push(pr.pts.slice(cursor, cursor + st.pts.length));
          cursor += st.pts.length;
        }
        ctx.save();
        ctx.setLineDash([7, 9]);
        ctx.strokeStyle = 'rgba(248, 250, 252, 0.22)';
        ctx.lineWidth = 2.5;
        for (let i = 0; i < projStrokes.length - 1; i++) {
          const a = projStrokes[i][projStrokes[i].length - 1];
          const b = projStrokes[i + 1][0];
          ctx.beginPath();
          ctx.moveTo(a[0], a[1]);
          ctx.lineTo(b[0], b[1]);
          ctx.stroke();
        }
        ctx.restore();
        for (const pts of projStrokes) {
          ctx.beginPath();
          pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
          ctx.strokeStyle = 'rgba(245,158,11,0.28)';
          ctx.lineWidth = 16;
          ctx.stroke();
          ctx.strokeStyle = '#f59e0b';
          ctx.lineWidth = 6;
          ctx.stroke();
        }
      } else {
        ctx.beginPath();
        pr.pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
        ctx.strokeStyle = 'rgba(245,158,11,0.28)';
        ctx.lineWidth = 16;
        ctx.stroke();
        ctx.strokeStyle = '#f59e0b';
        ctx.lineWidth = 6;
        ctx.stroke();
      }
      for (const [pt, col] of [[pr.start, '#22c55e'], [pr.end, '#ef4444']] as const) {
        ctx.fillStyle = col;
        ctx.beginPath();
        ctx.arc(pt[0], pt[1], 11, 0, Math.PI * 2);
        ctx.fill();
        ctx.strokeStyle = '#0b121b';
        ctx.lineWidth = 4;
        ctx.stroke();
      }
      ctx.restore();
    }
  }

  // HR Zone Distribution Bar
  if (m.hasHr) {
    const zy = 1126;
    ctx.fillStyle = MUT;
    ctx.font = font(800, 20);
    ctx.fillText('HEART RATE ZONES', PAD, zy + 18);
    ctx.textAlign = 'right';
    ctx.fillStyle = '#94a3b8';
    ctx.font = font(700, 20);
    ctx.fillText(`AVG ${m.avgHr}  ·  MAX ${m.maxHr} BPM (${Math.round((m.maxHr / m.hrMaxCfg) * 100)}%)`, W - PAD, zy + 18);
    ctx.textAlign = 'left';

    const barX = PAD;
    const barY = zy + 34;
    const barW = W - PAD * 2;
    const barH = 26;
    const totalZ = Math.max(1, m.hrZones.reduce((a, b) => a + b, 0));
    ctx.fillStyle = '#111a24';
    drawRoundedRect(ctx, barX, barY, barW, barH, 13);
    ctx.fill();

    ctx.save();
    drawRoundedRect(ctx, barX, barY, barW, barH, 13);
    ctx.clip();
    let curX = barX;
    m.hrZones.forEach((sec, idx) => {
      if (sec <= 0) return;
      const segW = (sec / totalZ) * barW;
      ctx.fillStyle = Z_COLORS[idx];
      ctx.fillRect(curX, barY, Math.max(2, segW - 2), barH);
      curX += segW;
    });
    ctx.restore();

    const colW = barW / 5;
    m.hrZones.forEach((sec, idx) => {
      const cx = barX + idx * colW;
      ctx.fillStyle = Z_COLORS[idx];
      ctx.beginPath();
      ctx.arc(cx + 8, zy + 86, 7, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = '#cbd5e1';
      ctx.font = font(700, 22);
      ctx.fillText(`Z${idx + 1}`, cx + 24, zy + 94);
      ctx.fillStyle = sec > 0 ? '#fff' : '#475569';
      ctx.font = font(700, 22);
      ctx.fillText(fmtMs(sec), cx + 62, zy + 94);
    });
  }

  // Footer matching Strength card
  const runClimbBit = m.vertGainFt > 0 && m.avgInclinePct != null && m.avgInclinePct > 0
    ? `+${m.vertGainFt} ft (${m.avgInclinePct.toFixed(1)}%)`
    : m.vertGainFt > 0
      ? `+${m.vertGainFt} ft`
      : m.avgInclinePct != null && m.avgInclinePct > 0
        ? `${m.avgInclinePct.toFixed(1)}% grade`
        : '';
  const footBits = isRunCard
    ? [
        m.avgMph > 0 ? `Avg ${m.avgMph.toFixed(1)} mph` : '',
        runClimbBit,
        m.kcal ? `~${m.kcal} kcal` : '',
        m.rpe ? `RPE ${m.rpe}/10` : '',
      ].filter(Boolean)
    : [
        !isHrOnly ? `NP ${m.npW} W` : (m.packLb ? `${m.packLb} lb pack` : m.isOutdoorRun ? 'Outdoor Run' : m.isRun ? 'Run' : 'Ruck'),
        !isHrOnly && m.kj > 0 ? `${m.kj} kJ` : '',
        m.kcal ? `~${m.kcal} kcal` : '',
        m.rpe ? `RPE ${m.rpe}/10` : '',
      ].filter(Boolean);
  ctx.fillStyle = '#4b5563';
  ctx.font = font(700, isRunCard ? 22 : 24);
  ctx.fillText(trunc(ctx, footBits.join('  ·  '), W - PAD * 2 - 305), PAD, 1296);

  ctx.fillStyle = '#3b4452';
  ctx.font = font(700, 28);
  ctx.textAlign = 'right';
  ctx.fillText('logged with Armory Fit', W - PAD, 1296);
  ctx.textAlign = 'left';
}

/** Renders the 1080×1350 cardio shareable card to a PNG Blob for sharing/downloading. */
export async function renderCardioShareCard(m: CardioShareModel, opts?: CardioShareDrawOpts): Promise<Blob> {
  const c = document.createElement('canvas');
  c.width = W;
  c.height = H;
  const ctx = c.getContext('2d');
  if (!ctx) throw new Error('Canvas 2D unavailable');
  drawCardioShareCard(ctx, m, opts);
  return new Promise((resolve, reject) =>
    c.toBlob((b) => (b ? resolve(b) : reject(new Error('Could not render cardio share card'))), 'image/png'),
  );
}
