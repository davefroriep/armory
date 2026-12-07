import { targetWatts, type Segment } from '../domain/programs';
import type { Sample } from '../types';
import { DEFAULT_HR_MAX, hrZone } from '../ui/hr';
import type { WallboardCardioRepSplit, WallboardCardioZ2Stats } from './snapshot';

const mean = (xs: readonly number[]): number => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : 0);

/** Counts valid HR samples (>30 bpm) across the 5 heart-rate zones. */
export function buildCardioHrZones(
  samples: readonly Sample[],
  hrMax: number,
): [number, number, number, number, number] {
  const zones: [number, number, number, number, number] = [0, 0, 0, 0, 0];
  const maxBpm = Math.max(100, hrMax || DEFAULT_HR_MAX);
  for (const s of samples) {
    if (s.hr <= 30) continue;
    const z = hrZone(s.hr, maxBpm).z;
    zones[Math.max(0, Math.min(4, z - 1))]++;
  }
  return zones;
}

/**
 * Downsamples valid HR points to `[xPct, hr]` pairs aligned to the full workout timeline (`0..100%`).
 * Returns `null` when fewer than 2 valid HR samples exist.
 */
export function buildCardioHrTrace(
  samples: readonly Sample[],
  totalSec: number,
  hrMaxCfg = DEFAULT_HR_MAX,
  maxPts = 72,
): { pts: [number, number][]; min: number; max: number } | null {
  const valid = samples.filter((s) => s.hr > 30);
  if (valid.length < 2) return null;

  const denom = Math.max(1, totalSec, valid[valid.length - 1].t || 1);
  const step = Math.max(1, Math.ceil(valid.length / Math.max(2, maxPts)));
  const pts: [number, number][] = [];
  let minHr = Infinity;
  let maxHr = -Infinity;

  for (let i = 0; i < valid.length; i += step) {
    const sl = valid.slice(i, Math.min(valid.length, i + step));
    const avg = Math.round(mean(sl.map((s) => s.hr)));
    const midT = sl[Math.floor(sl.length / 2)].t;
    const xPct = Math.round(Math.min(100, Math.max(0, (midT / denom) * 100)) * 10) / 10;
    pts.push([xPct, avg]);
    if (avg < minHr) minHr = avg;
    if (avg > maxHr) maxHr = avg;
  }

  const last = valid[valid.length - 1];
  const lastX = Math.round(Math.min(100, Math.max(0, (last.t / denom) * 100)) * 10) / 10;
  const lastHr = Math.round(last.hr);
  if (!pts.length || pts[pts.length - 1][0] !== lastX || pts[pts.length - 1][1] !== lastHr) {
    pts.push([lastX, lastHr]);
    if (lastHr < minHr) minHr = lastHr;
    if (lastHr > maxHr) maxHr = lastHr;
  }

  const min = Math.min(90, Math.max(50, Math.floor((minHr - 8) / 5) * 5));
  const max = Math.max(hrMaxCfg, maxHr + 6, min + 30);
  return { pts, min, max };
}

interface SegWindow {
  segIdx: number;
  seg: Segment;
  t0: number;
  t1: number;
  samps: Sample[];
  avgW: number | null;
  peakHr: number | null;
  endHr: number | null;
}

/**
 * Builds live and completed interval split cards for Z5/HIIT wallboard display.
 * Condenses high-rep protocols (like Billat 60/30) into Set 1, Set 2, and Now cards.
 */
export function buildCardioRepSplits(args: {
  segments: readonly Segment[];
  curIndex: number;
  samples: readonly Sample[];
  elapsedSec: number;
  isBillat: boolean;
}): WallboardCardioRepSplit[] {
  const { segments, curIndex, samples, elapsedSec, isBillat } = args;
  if (!segments.length) return [];

  const windows: SegWindow[] = [];
  let curT = 0;
  for (let i = 0; i < segments.length; i++) {
    const g = segments[i];
    const len = Math.max(0, g.seconds);
    const t0 = curT;
    const t1 = curT + len;
    curT = t1;
    const isStarted = i <= curIndex && elapsedSec > t0;
    const samps = isStarted ? samples.filter((s) => s.t >= t0 && s.t < t1) : [];
    const hrs = samps.filter((s) => s.hr > 30).map((s) => s.hr);
    const tailHrs = samps.slice(-4).filter((s) => s.hr > 30).map((s) => s.hr);
    windows.push({
      segIdx: i,
      seg: g,
      t0,
      t1,
      samps,
      avgW: samps.length ? Math.round(mean(samps.map((s) => s.w))) : null,
      peakHr: hrs.length ? Math.round(Math.max(...hrs)) : null,
      endHr: tailHrs.length ? Math.round(mean(tailHrs)) : (hrs.length ? Math.round(hrs[hrs.length - 1]) : null),
    });
  }

  const workWins = windows.filter((w) => w.seg.kind === 'work');
  if (!workWins.length) return [];

  const restWins = windows.filter((w) => w.seg.kind === 'rest');
  if ((isBillat || workWins.length > 6) && restWins.length === 1) {
    const splitIdx = restWins[0].segIdx;
    const s1 = workWins.filter((w) => w.segIdx < splitIdx);
    const s2 = workWins.filter((w) => w.segIdx > splitIdx);
    const summarizeSet = (label: string, group: SegWindow[]): WallboardCardioRepSplit => {
      const doneCount = group.filter((w) => w.segIdx < curIndex).length;
      const isCur = group.some((w) => w.segIdx === curIndex)
        || (curIndex > group[0].segIdx && curIndex < group[group.length - 1].segIdx);
      const isDone = curIndex > group[group.length - 1].segIdx;
      const samps = group.flatMap((w) => w.samps);
      const hrs = samps.filter((s) => s.hr > 30).map((s) => s.hr);
      return {
        label,
        state: isDone ? 'done' : isCur ? 'cur' : 'next',
        avgW: samps.length ? Math.round(mean(samps.map((s) => s.w))) : null,
        peakHr: hrs.length ? Math.round(Math.max(...hrs)) : null,
        sub: `${doneCount}/${group.length} reps`,
      };
    };

    const out: WallboardCardioRepSplit[] = [summarizeSet('SET 1', s1)];
    if (s2.length) out.push(summarizeSet('SET 2', s2));
    const curWin = windows[curIndex];
    if (curWin && (curWin.seg.kind === 'work' || curWin.seg.kind === 'float' || curWin.seg.kind === 'rest')) {
      out.push({
        label: curWin.seg.kind === 'work' ? 'NOW · WORK' : curWin.seg.kind === 'float' ? 'NOW · FLOAT' : 'NOW · REST',
        state: 'cur',
        avgW: curWin.avgW,
        peakHr: curWin.peakHr,
        sub: curWin.seg.tag || undefined,
      });
    }
    return out;
  }

  return workWins.slice(0, 6).map((w, idx) => {
    const state: WallboardCardioRepSplit['state'] = w.segIdx < curIndex
      ? 'done'
      : w.segIdx === curIndex
        ? 'cur'
        : 'next';
    const nextWin = windows[w.segIdx + 1];
    let sub: string | undefined;
    if (state === 'cur') {
      sub = 'LIVE';
    } else if (state === 'done' && nextWin && nextWin.seg.kind === 'rest') {
      if (curIndex > nextWin.segIdx && nextWin.endHr != null) {
        sub = `Rec ${nextWin.endHr}`;
      } else if (curIndex === nextWin.segIdx) {
        sub = nextWin.endHr != null ? `Rec ${nextWin.endHr}` : 'Recovering';
      }
    } else if (state === 'next') {
      const tw = targetWatts(w.seg);
      if (tw != null && !w.seg.allOut) sub = `${tw} W`;
      else if (w.seg.rpm != null) sub = `${Math.round(w.seg.rpm)}${w.seg.allOut ? '+' : ''} RPM`;
    }
    return {
      label: `R${idx + 1}`,
      state,
      avgW: state === 'next' ? null : w.avgW,
      peakHr: state === 'next' ? null : w.peakHr,
      ...(sub ? { sub } : {}),
    };
  });
}

/** Computes live Zone 2 aerobic base metrics (time in Z2 power, % FTP, EF, and Pw:Hr drift once >=10 min). */
export function buildCardioZ2Stats(args: {
  samples: readonly Sample[];
  ftp: number;
  avgW: number;
  avgHr: number;
  hasHr: boolean;
}): WallboardCardioZ2Stats {
  const { samples, ftp, avgW, avgHr, hasHr } = args;
  const validFtp = ftp > 0;
  let inZonePct: number | null = null;
  if (validFtp && samples.length >= 5) {
    const lo = Math.round(ftp * 0.55);
    const hi = Math.round(ftp * 0.75);
    let inZ2 = 0;
    for (const s of samples) {
      if (s.w >= lo && s.w <= hi) inZ2++;
    }
    inZonePct = Math.round((inZ2 / samples.length) * 100);
  }
  const ftpPct = validFtp && samples.length >= 1 ? Math.round((avgW / ftp) * 100) : null;
  const ef = hasHr && avgHr > 0 && samples.length >= 30 ? Number((avgW / avgHr).toFixed(2)) : null;

  let driftPct: number | null = null;
  if (hasHr && samples.length >= 600) {
    const mid = Math.floor(samples.length / 2);
    const h1 = samples.slice(0, mid);
    const h2 = samples.slice(mid);
    const h1Hr = h1.filter((s) => s.hr > 30).map((s) => s.hr);
    const h2Hr = h2.filter((s) => s.hr > 30).map((s) => s.hr);
    if (h1Hr.length && h2Hr.length) {
      const ef1 = mean(h1.map((s) => s.w)) / mean(h1Hr);
      const ef2 = mean(h2.map((s) => s.w)) / mean(h2Hr);
      if (ef1 > 0) driftPct = Number((((ef1 - ef2) / ef1) * 100).toFixed(1));
    }
  }

  return { inZonePct, ftpPct, ef, driftPct };
}
