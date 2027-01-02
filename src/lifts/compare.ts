import {
  e1rm,
  exerciseSessions,
  isWorking,
  sessionStats,
  setVolumeKg,
  totalLoadKg,
  type ExOf,
  type ExSession,
} from './calc';
import type {
  ClipAnalytics,
  ClipRepAnalytics,
  Exercise,
  LiftSession,
  LiftSet,
  SessionEx,
  VideoMeta,
} from './types';

export interface SessionHrTrace {
  startEpochMs: number;
  samples: readonly { t: number; hr: number }[];
}

export interface SetCompareMetrics {
  set: LiftSet;
  video: VideoMeta | null;
  analytics: ClipAnalytics | null;
  loadKg: number;
  reps: number;
  volumeKg: number;
  e1rmKg: number | null;
  restBeforeSec: number | null;
  restSource: 'clip' | 'log' | null;
  peakHr: number | null;
}

export interface SetComparisonRow {
  /** 1-based working set index. */
  setNum: number;
  a: SetCompareMetrics | null;
  b: SetCompareMetrics | null;
  /** Fallback baseline video (Session B's last filmed set) when Session A has a bonus extra set. */
  fallbackVideoB: VideoMeta | null;
  fallbackLabelB: string | null;
}

export interface ExerciseSessionSummary {
  sessionId: string;
  sessionName: string;
  startMs: number;
  sets: number;
  totalReps: number;
  volumeKg: number;
  bestE1rmKg: number | null;
  topLoadKg: number;
  topReps: number;
  avgUpSec: number | null;
  avgCycleSec: number | null;
  avgPauseSec: number | null;
  avgSlowdownPct: number | null;
  avgRestSec: number | null;
  restSource: 'clip' | 'log' | null;
  spanSec: number | null;
  avgPeakHr: number | null;
  rpe: number | null;
  filmedSets: number;
  analyzedSets: number;
}

export interface ExerciseComparison {
  exId: string;
  ex: Exercise;
  a: ExerciseSessionSummary;
  b: ExerciseSessionSummary | null;
  deltas: {
    sets: number | null;
    totalReps: number | null;
    volumeKg: number | null;
    volumePct: number | null;
    bestE1rmKg: number | null;
    avgUpSec: number | null;
    avgCycleSec: number | null;
    avgPauseSec: number | null;
    avgSlowdownPct: number | null;
    avgRestSec: number | null;
    spanSec: number | null;
    avgPeakHr: number | null;
  };
  rows: SetComparisonRow[];
  /** Best paired top-set video shortcut for quick compare launch. */
  topPairVideos: { left: VideoMeta; right: VideoMeta; setNum: number } | null;
}

export interface WorkoutComparison {
  sessionA: LiftSession;
  sessionB: LiftSession | null;
  statsA: ReturnType<typeof sessionStats>;
  statsB: ReturnType<typeof sessionStats> | null;
  avgRestSecA: number | null;
  avgRestSecB: number | null;
  deltas: {
    durationSec: number | null;
    sets: number | null;
    volumeKg: number | null;
    volumePct: number | null;
    avgRestSec: number | null;
  };
  matched: ExerciseComparison[];
  addedInA: { exId: string; se: SessionEx; ex: Exercise }[];
  onlyInB: { exId: string; se: SessionEx; ex: Exercise }[];
}

const MIN_REST_SEC = 5;
const MAX_REST_SEC = 2400; // ignore >40m split-workout gaps in avg rest

const meanOf = (vals: number[]): number | null =>
  vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : null;

const round2 = (v: number): number => Math.round(v * 100) / 100;

export function primaryVideoForSet(set: LiftSet, videos: ReadonlyMap<string, VideoMeta>): VideoMeta | null {
  for (const vidId of set.vids ?? []) {
    const vm = videos.get(vidId);
    if (vm && !vm.guest) return vm;
  }
  return null;
}

function setWorkWindowMs(set: LiftSet, vm: VideoMeta | null): { startMs: number; endMs: number; source: 'clip' | 'log' } | null {
  if (vm?.clipStartMs != null && vm.clipStartMs > 0) {
    const an = vm.analytics;
    const startOff = an?.firstRepStartSec != null ? an.firstRepStartSec * 1000 : 0;
    const durFallback = (vm.durationSec ?? 0) * 1000;
    const endOff = an?.lastRepEndSec != null ? an.lastRepEndSec * 1000 : (vm.clipEndMs != null ? Math.max(0, vm.clipEndMs - vm.clipStartMs) : durFallback);
    const s = vm.clipStartMs + startOff;
    const e = Math.max(s, vm.clipStartMs + endOff);
    return { startMs: s, endMs: e, source: 'clip' };
  }
  if (set.at != null && set.at > 0) {
    return { startMs: set.at, endMs: set.at, source: 'log' };
  }
  return null;
}

function setPeakHr(win: { startMs: number; endMs: number } | null, hrTrace?: SessionHrTrace | null): number | null {
  if (!win || !hrTrace || hrTrace.samples.length < 20) return null;
  const sRel = Math.max(0, (win.startMs - hrTrace.startEpochMs) / 1000);
  // Heart rate peaks 5-20s after the final heavy rep due to cardiac lag
  const eRel = Math.max(sRel + 15, (win.endMs - hrTrace.startEpochMs) / 1000 + 20);
  let peak = 0;
  for (const smp of hrTrace.samples) {
    if (smp.hr > 35 && smp.t >= sRel && smp.t <= eRel && smp.hr > peak) {
      peak = smp.hr;
    }
  }
  return peak >= 50 ? Math.round(peak) : null;
}

function summarizeExerciseInSession(
  s: LiftSession,
  se: SessionEx,
  ex: Exercise,
  videos: ReadonlyMap<string, VideoMeta>,
  hrTrace?: SessionHrTrace | null,
): { summary: ExerciseSessionSummary; metrics: SetCompareMetrics[] } {
  const working = se.sets.filter(isWorking);
  const metrics: SetCompareMetrics[] = [];
  let prevWin: { startMs: number; endMs: number; source: 'clip' | 'log' } | null = null;
  let firstWinStart: number | null = null;
  let lastWinEnd: number | null = null;

  let totalReps = 0;
  let volumeKg = 0;
  let bestE1rmKg: number | null = null;
  let topLoadKg = 0;
  let topReps = 0;
  let filmedSets = 0;
  let analyzedSets = 0;

  const ups: number[] = [];
  const cycles: number[] = [];
  const pauses: number[] = [];
  const slowdowns: number[] = [];
  const clipRests: number[] = [];
  const logRests: number[] = [];
  const hrs: number[] = [];

  for (const set of working) {
    const vm = primaryVideoForSet(set, videos);
    const an = vm?.analytics ?? null;
    if (vm) filmedSets += 1;
    if (an && an.mode === 'reps' && an.detectedReps > 0) analyzedSets += 1;

    const loadKg = totalLoadKg(set, ex, s.bwKg);
    const reps = set.r ?? 0;
    const vol = setVolumeKg(set, ex, s.bwKg);
    const e1 = ex.type === 'time' ? null : e1rm(loadKg, reps);

    totalReps += reps;
    volumeKg += vol;
    if (e1 != null && (bestE1rmKg == null || e1 > bestE1rmKg)) bestE1rmKg = e1;
    if (reps >= 1 && (loadKg > topLoadKg || (Math.abs(loadKg - topLoadKg) < 0.01 && reps > topReps))) {
      topLoadKg = loadKg;
      topReps = reps;
    }

    const win = setWorkWindowMs(set, vm);
    if (win) {
      if (firstWinStart == null || win.startMs < firstWinStart) firstWinStart = win.startMs;
      if (lastWinEnd == null || win.endMs > lastWinEnd) lastWinEnd = win.endMs;
    }

    let restBeforeSec: number | null = null;
    let restSource: 'clip' | 'log' | null = null;
    if (prevWin && win && win.startMs > prevWin.endMs) {
      const diffSec = Math.round((win.startMs - prevWin.endMs) / 1000);
      if (diffSec >= MIN_REST_SEC && diffSec <= MAX_REST_SEC) {
        restBeforeSec = diffSec;
        restSource = prevWin.source === 'clip' && win.source === 'clip' ? 'clip' : 'log';
        if (restSource === 'clip') clipRests.push(diffSec);
        else logRests.push(diffSec);
      }
    }
    if (win) prevWin = win;

    if (an && an.mode === 'reps') {
      if (an.avgUpSec != null && an.avgUpSec > 0) ups.push(an.avgUpSec);
      if (an.avgCycleSec != null && an.avgCycleSec > 0) cycles.push(an.avgCycleSec);
      if (an.avgPauseSec != null && an.avgPauseSec >= 0) pauses.push(an.avgPauseSec);
      if (an.slowdownPct != null) slowdowns.push(an.slowdownPct);
    }

    const peakHr = setPeakHr(win, hrTrace);
    if (peakHr != null) hrs.push(peakHr);

    metrics.push({
      set,
      video: vm,
      analytics: an,
      loadKg,
      reps,
      volumeKg: vol,
      e1rmKg: e1,
      restBeforeSec,
      restSource,
      peakHr,
    });
  }

  const allRests = clipRests.length ? clipRests : logRests;
  const restSource: 'clip' | 'log' | null = clipRests.length ? 'clip' : (logRests.length ? 'log' : null);
  const rawSpan = firstWinStart != null && lastWinEnd != null && lastWinEnd > firstWinStart
    ? Math.round((lastWinEnd - firstWinStart) / 1000)
    : null;
  const spanSec = rawSpan != null && rawSpan >= 10 && rawSpan <= 7200 ? rawSpan : null;

  const avgUp = meanOf(ups);
  const avgCycle = meanOf(cycles);
  const avgPause = meanOf(pauses);
  const avgSlow = meanOf(slowdowns);
  const avgRest = meanOf(allRests);
  const avgHr = meanOf(hrs);

  return {
    summary: {
      sessionId: s.id,
      sessionName: s.name,
      startMs: s.startMs,
      sets: working.length,
      totalReps,
      volumeKg,
      bestE1rmKg,
      topLoadKg,
      topReps,
      avgUpSec: avgUp != null ? round2(avgUp) : null,
      avgCycleSec: avgCycle != null ? round2(avgCycle) : null,
      avgPauseSec: avgPause != null ? round2(avgPause) : null,
      avgSlowdownPct: avgSlow != null ? Math.round(avgSlow) : null,
      avgRestSec: avgRest != null ? Math.round(avgRest) : null,
      restSource,
      spanSec,
      avgPeakHr: avgHr != null ? Math.round(avgHr) : null,
      rpe: s.rpe,
      filmedSets,
      analyzedSets,
    },
    metrics,
  };
}

/** Resolve the baseline session (`prev` = immediately preceding, `best` = all-time highest e1RM/load) for an exercise. */
export function findBaselineExerciseSession(
  hist: readonly ExSession[],
  sessionAId: string,
  mode: 'prev' | 'best',
  ex: Exercise,
): ExSession | null {
  if (hist.length < 2) return null;
  const sorted = [...hist].sort((x, y) => x.s.startMs - y.s.startMs);
  const idxA = sorted.findIndex((x) => x.s.id === sessionAId);
  if (idxA < 0) return sorted[sorted.length - 2] ?? null;
  if (mode === 'prev') {
    return idxA > 0 ? sorted[idxA - 1] : sorted[idxA + 1] ?? null;
  }
  // Best / PR session excluding sessionA
  let best: { item: ExSession; score: number } | null = null;
  for (const item of sorted) {
    if (item.s.id === sessionAId) continue;
    let score = 0;
    for (const set of item.e.sets) {
      if (!isWorking(set) || !set.r) continue;
      const load = totalLoadKg(set, ex, item.s.bwKg);
      const val = ex.type === 'time' ? set.r : (e1rm(load, set.r) ?? load + set.r * 0.01);
      if (val > score) score = val;
    }
    if (score > 0 && (!best || score > best.score)) {
      best = { item, score };
    }
  }
  return best?.item ?? (idxA > 0 ? sorted[idxA - 1] : sorted[idxA + 1] ?? null);
}

/** Compare one exercise across two sessions (set-for-set, rep-for-rep, rest density, and paired videos). */
export function compareExerciseSessions(args: {
  exId: string;
  ex: Exercise;
  sessionA: ExSession;
  sessionB: ExSession | null;
  videos: ReadonlyMap<string, VideoMeta>;
  hrBySession?: ReadonlyMap<string, SessionHrTrace>;
}): ExerciseComparison {
  const { exId, ex, sessionA, sessionB, videos, hrBySession } = args;
  const resA = summarizeExerciseInSession(sessionA.s, sessionA.e, ex, videos, hrBySession?.get(sessionA.s.id));
  const resB = sessionB
    ? summarizeExerciseInSession(sessionB.s, sessionB.e, ex, videos, hrBySession?.get(sessionB.s.id))
    : null;

  const maxSets = Math.max(resA.metrics.length, resB?.metrics.length ?? 0);
  let lastFilmedB: { video: VideoMeta; setNum: number } | null = null;
  if (resB) {
    for (let i = resB.metrics.length - 1; i >= 0; i--) {
      if (resB.metrics[i].video) {
        lastFilmedB = { video: resB.metrics[i].video!, setNum: i + 1 };
        break;
      }
    }
  }

  const rows: SetComparisonRow[] = [];
  let topPairVideos: { left: VideoMeta; right: VideoMeta; setNum: number } | null = null;
  let bestPairScore = -1;

  for (let i = 0; i < maxSets; i++) {
    const mA = resA.metrics[i] ?? null;
    const mB = resB?.metrics[i] ?? null;
    const fallbackVideoB = !mB?.video && mA?.video && lastFilmedB ? lastFilmedB.video : null;
    const fallbackLabelB = fallbackVideoB && lastFilmedB ? `Set ${lastFilmedB.setNum}` : null;
    rows.push({
      setNum: i + 1,
      a: mA,
      b: mB,
      fallbackVideoB,
      fallbackLabelB,
    });
    const rightVid = mB?.video ?? fallbackVideoB;
    if (mA?.video && rightVid) {
      // Prefer the heaviest / final working set pair that has both clips (e.g. Set 3 vs Set 3)
      const directBonus = mB?.video ? 1000 : 0;
      const score = directBonus + mA.loadKg * 10 + i;
      if (score > bestPairScore) {
        bestPairScore = score;
        topPairVideos = { left: mA.video, right: rightVid, setNum: i + 1 };
      }
    }
  }

  const a = resA.summary;
  const b = resB?.summary ?? null;
  const diffNum = (x: number | null, y: number | null, digits = 2): number | null => {
    if (x == null || y == null) return null;
    const f = 10 ** digits;
    return Math.round((x - y) * f) / f;
  };
  const volPct = b && b.volumeKg > 0 ? Math.round(((a.volumeKg - b.volumeKg) / b.volumeKg) * 100) : null;

  return {
    exId,
    ex,
    a,
    b,
    deltas: {
      sets: b ? a.sets - b.sets : null,
      totalReps: b ? a.totalReps - b.totalReps : null,
      volumeKg: b ? round2(a.volumeKg - b.volumeKg) : null,
      volumePct: volPct,
      bestE1rmKg: diffNum(a.bestE1rmKg, b?.bestE1rmKg ?? null, 2),
      avgUpSec: diffNum(a.avgUpSec, b?.avgUpSec ?? null, 2),
      avgCycleSec: diffNum(a.avgCycleSec, b?.avgCycleSec ?? null, 2),
      avgPauseSec: diffNum(a.avgPauseSec, b?.avgPauseSec ?? null, 2),
      avgSlowdownPct: diffNum(a.avgSlowdownPct, b?.avgSlowdownPct ?? null, 0),
      avgRestSec: diffNum(a.avgRestSec, b?.avgRestSec ?? null, 0),
      spanSec: diffNum(a.spanSec, b?.spanSec ?? null, 0),
      avgPeakHr: diffNum(a.avgPeakHr, b?.avgPeakHr ?? null, 0),
    },
    rows,
    topPairVideos,
  };
}

/** Find the best prior matching workout (`Lower 2` -> previous `Lower 2`, or highest exercise overlap). */
export function findBaselineWorkoutSession(
  sessions: readonly LiftSession[],
  sessionA: LiftSession,
): LiftSession | null {
  const prior = sessions
    .filter((s) => s.status === 'done' && s.id !== sessionA.id && s.startMs < sessionA.startMs)
    .sort((x, y) => y.startMs - x.startMs);
  if (!prior.length) {
    const others = sessions
      .filter((s) => s.status === 'done' && s.id !== sessionA.id)
      .sort((x, y) => Math.abs(x.startMs - sessionA.startMs) - Math.abs(y.startMs - sessionA.startMs));
    return others[0] ?? null;
  }
  if (sessionA.routineId) {
    const sameRoutine = prior.find((s) => s.routineId === sessionA.routineId);
    if (sameRoutine) return sameRoutine;
  }
  const normA = sessionA.name.trim().toLowerCase();
  if (normA) {
    const sameName = prior.find((s) => s.name.trim().toLowerCase() === normA);
    if (sameName) return sameName;
  }
  const exIdsA = new Set(sessionA.exs.filter((e) => e.sets.some(isWorking)).map((e) => e.exId));
  let bestOverlap: { s: LiftSession; n: number } | null = null;
  for (const s of prior.slice(0, 20)) {
    let n = 0;
    for (const e of s.exs) {
      if (exIdsA.has(e.exId) && e.sets.some(isWorking)) n += 1;
    }
    if (n >= 2 && (!bestOverlap || n > bestOverlap.n)) {
      bestOverlap = { s, n };
    }
  }
  return bestOverlap?.s ?? prior[0];
}

/** Compare two full workouts exercise-by-exercise (matched lifts, swaps, total tonnage, and rest density). */
export function compareWorkouts(args: {
  sessionA: LiftSession;
  sessionB: LiftSession | null;
  exOf: ExOf;
  exOrStub: (id: string) => Exercise;
  videos: ReadonlyMap<string, VideoMeta>;
  hrBySession?: ReadonlyMap<string, SessionHrTrace>;
}): WorkoutComparison {
  const { sessionA, sessionB, exOf, exOrStub, videos, hrBySession } = args;
  const statsA = sessionStats(sessionA, exOf);
  const statsB = sessionB ? sessionStats(sessionB, exOf) : null;

  const workingA = sessionA.exs.filter((e) => e.sets.some(isWorking));
  const workingB = sessionB ? sessionB.exs.filter((e) => e.sets.some(isWorking)) : [];
  const mapB = new Map<string, SessionEx>();
  for (const e of workingB) {
    if (!mapB.has(e.exId)) mapB.set(e.exId, e);
  }

  const matched: ExerciseComparison[] = [];
  const addedInA: { exId: string; se: SessionEx; ex: Exercise }[] = [];
  const seenEx = new Set<string>();
  const restsA: number[] = [];
  const restsB: number[] = [];

  for (const seA of workingA) {
    if (seenEx.has(seA.exId)) continue;
    seenEx.add(seA.exId);
    const ex = exOrStub(seA.exId);
    const seB = mapB.get(seA.exId) ?? null;
    if (seB && sessionB) {
      const cmp = compareExerciseSessions({
        exId: seA.exId,
        ex,
        sessionA: { s: sessionA, e: seA },
        sessionB: { s: sessionB, e: seB },
        videos,
        hrBySession,
      });
      matched.push(cmp);
      if (cmp.a.avgRestSec != null) restsA.push(cmp.a.avgRestSec);
      if (cmp.b?.avgRestSec != null) restsB.push(cmp.b.avgRestSec);
    } else {
      addedInA.push({ exId: seA.exId, se: seA, ex });
      const solo = compareExerciseSessions({
        exId: seA.exId,
        ex,
        sessionA: { s: sessionA, e: seA },
        sessionB: null,
        videos,
        hrBySession,
      });
      if (solo.a.avgRestSec != null) restsA.push(solo.a.avgRestSec);
    }
  }

  const onlyInB: { exId: string; se: SessionEx; ex: Exercise }[] = [];
  for (const seB of workingB) {
    if (!seenEx.has(seB.exId)) {
      seenEx.add(seB.exId);
      onlyInB.push({ exId: seB.exId, se: seB, ex: exOrStub(seB.exId) });
    }
  }

  const avgRestA = meanOf(restsA);
  const avgRestB = meanOf(restsB);
  const volPct = statsB && statsB.volumeKg > 0
    ? Math.round(((statsA.volumeKg - statsB.volumeKg) / statsB.volumeKg) * 100)
    : null;

  return {
    sessionA,
    sessionB,
    statsA,
    statsB,
    avgRestSecA: avgRestA != null ? Math.round(avgRestA) : null,
    avgRestSecB: avgRestB != null ? Math.round(avgRestB) : null,
    deltas: {
      durationSec: statsB ? statsA.durationSec - statsB.durationSec : null,
      sets: statsB ? statsA.sets - statsB.sets : null,
      volumeKg: statsB ? round2(statsA.volumeKg - statsB.volumeKg) : null,
      volumePct: volPct,
      avgRestSec: avgRestA != null && avgRestB != null ? Math.round(avgRestA - avgRestB) : null,
    },
    matched,
    addedInA,
    onlyInB,
  };
}

/** Pick the best default exercise to open in Single-Lift Compare (prefers recent filmed compound lift). */
export function pickDefaultCompareExercise(
  sessions: readonly LiftSession[],
  videos: ReadonlyMap<string, VideoMeta>,
  exOf: ExOf,
): string | null {
  const done = sessions.filter((s) => s.status === 'done').sort((a, b) => b.startMs - a.startMs);
  for (const s of done.slice(0, 6)) {
    // Prefer a lift in the most recent session that has >=2 sessions in history and at least 1 clip
    for (const se of s.exs) {
      const ex = exOf(se.exId);
      if (ex?.type === 'time') continue;
      const working = se.sets.filter(isWorking);
      if (!working.length) continue;
      const hasClip = working.some((st) => primaryVideoForSet(st, videos) != null);
      if (hasClip && exerciseSessions([...done].reverse(), se.exId).length >= 2) {
        return se.exId;
      }
    }
  }
  for (const s of done) {
    for (const se of s.exs) {
      const ex = exOf(se.exId);
      if (ex?.type === 'time') continue;
      if (se.sets.some(isWorking) && exerciseSessions([...done].reverse(), se.exId).length >= 2) {
        return se.exId;
      }
    }
  }
  return done[0]?.exs[0]?.exId ?? null;
}

export function fmtRestMinSec(sec: number | null): string {
  if (sec == null || !Number.isFinite(sec) || sec < 0) return '–';
  const s = Math.round(sec);
  const m = Math.floor(s / 60);
  const r = s % 60;
  return m > 0 ? `${m}m ${String(r).padStart(2, '0')}s` : `${r}s`;
}

export interface CompareClipRepBound {
  startSec: number;
  /** Strict 1-rep stop timestamp, or `null` in `'full'` set playback mode. */
  endSec: number | null;
  rep: ClipRepAnalytics | null;
}

export interface CompareRepWindowResult {
  key: string;
  a: CompareClipRepBound;
  b: CompareClipRepBound;
}

const clampBound = (v: number, lo: number, hi: number): number => Math.min(Math.max(v, lo), hi);
const round2Sec = (v: number): number => Math.round(v * 100) / 100;

function singleClipRepBound(
  reps: readonly ClipRepAnalytics[],
  key: string,
  trimStart: number,
  trimEnd: number,
  leadSec: number,
  tailSec: number,
): CompareClipRepBound {
  const safeStart = Math.max(0, Number.isFinite(trimStart) ? trimStart : 0);
  const safeEnd = Number.isFinite(trimEnd) && trimEnd > safeStart ? trimEnd : safeStart;
  if (key === 'full' || !reps.length) {
    return { startSec: round2Sec(safeStart), endSec: null, rep: null };
  }
  const idx = key === 'last'
    ? reps.length - 1
    : Math.max(0, Math.min(reps.length - 1, Math.floor(Number(key) || 0)));
  const rep = reps[idx];
  const nextRep = idx + 1 < reps.length ? reps[idx + 1] : null;
  const maxStart = safeEnd > safeStart + 0.04 ? safeEnd - 0.04 : rep.startSec;
  const startSec = clampBound(Math.max(safeStart, rep.startSec - leadSec), safeStart, Math.max(safeStart, maxStart));
  const rawEnd = rep.endSec > rep.startSec ? rep.endSec + tailSec : rep.startSec + Math.max(0.5, rep.durSec || 1.5);
  // Never bleed into the next rep on fast back-to-back sets.
  const capNext = nextRep && nextRep.startSec > startSec + 0.30 ? nextRep.startSec - 0.04 : rawEnd;
  const unclampedEnd = Math.min(rawEnd, capNext);
  const endSec = safeEnd > startSec + 0.30
    ? clampBound(unclampedEnd, startSec + 0.30, safeEnd)
    : Math.max(startSec + 0.30, unclampedEnd);
  return {
    startSec: round2Sec(startSec),
    endSec: round2Sec(endSec),
    rep,
  };
}

/**
 * Resolve strict 1-rep start/stop windows for both Compare clips (`key = '0' | '1' | ... | 'last' | 'full'`).
 * Guarantees each clip stops cleanly at the end of its single selected rep without leaking into Rep N+1.
 */
export function resolveCompareRepWindow(args: {
  repsA: readonly ClipRepAnalytics[];
  repsB: readonly ClipRepAnalytics[];
  key: string;
  trimStartA: number;
  trimEndA: number;
  trimStartB: number;
  trimEndB: number;
  leadSec?: number;
  tailSec?: number;
}): CompareRepWindowResult {
  const lead = args.leadSec ?? 0.12;
  const tail = args.tailSec ?? 0.15;
  const key = args.key === 'full' ? 'full' : (args.key === 'last' ? 'last' : String(Math.max(0, Math.floor(Number(args.key) || 0))));
  return {
    key,
    a: singleClipRepBound(args.repsA, key, args.trimStartA, args.trimEndA, lead, tail),
    b: singleClipRepBound(args.repsB, key, args.trimStartB, args.trimEndB, lead, tail),
  };
}
