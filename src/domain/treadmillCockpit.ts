import type { Segment } from './programs';

export const TREAD_SPEED_STEP = 0.1;
export const TREAD_SPEED_MIN = 1.0;
export const TREAD_SPEED_MAX = 12.0;

export const TREAD_INCLINE_STEP = 0.5;
export const TREAD_INCLINE_MIN = 0.0;
export const TREAD_INCLINE_MAX = 15.0;

export const TREAD_TIME_STEP = 15;
export const TREAD_PLANNED_TIME_MIN = 15;
export const TREAD_PLANNED_TIME_MAX = 7200;
export const TREAD_REST_TIME_MIN = 15;
export const TREAD_REST_TIME_MAX = 900;

export type FreestyleMode = 'run' | 'rest';

export interface FreestyleTreadPrefs {
  runMph: number;
  runIncline: number;
  restMph: number;
  restIncline: number;
  restTimerSec: number;
  restOpenEnded: boolean;
}

export const DEFAULT_FREESTYLE_TREAD_PREFS: FreestyleTreadPrefs = {
  runMph: 5.5,
  runIncline: 1.0,
  restMph: 3.3,
  restIncline: 1.0,
  restTimerSec: 60,
  restOpenEnded: false,
};

export interface FreestyleBlock {
  mode: FreestyleMode;
  mph: number;
  incline: number;
  startSec: number;
  durationSec: number;
}

export interface FreestyleTreadState {
  mode: FreestyleMode;
  runMph: number;
  runIncline: number;
  restMph: number;
  restIncline: number;
  restTimerSec: number;
  restOpenEnded: boolean;
  blockStartSec: number;
  restCountdownSec: number | null;
  runCount: number;
  restCount: number;
  history: FreestyleBlock[];
}

export function clampTreadMph(v: number): number {
  const r = Math.round(v * 10) / 10;
  return Math.max(TREAD_SPEED_MIN, Math.min(TREAD_SPEED_MAX, r));
}

export function clampTreadIncline(v: number): number {
  const r = Math.round(v * 2) / 2;
  return Math.max(TREAD_INCLINE_MIN, Math.min(TREAD_INCLINE_MAX, r));
}

export function clampRestTimerSec(v: number): number {
  const r = Math.round(v);
  return Math.max(TREAD_REST_TIME_MIN, Math.min(TREAD_REST_TIME_MAX, r));
}

export function sanitizeFreestyleTreadPrefs(raw: unknown): FreestyleTreadPrefs {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    return { ...DEFAULT_FREESTYLE_TREAD_PREFS };
  }
  const r = raw as Partial<FreestyleTreadPrefs>;
  return {
    runMph: typeof r.runMph === 'number' && Number.isFinite(r.runMph)
      ? clampTreadMph(r.runMph)
      : DEFAULT_FREESTYLE_TREAD_PREFS.runMph,
    runIncline: typeof r.runIncline === 'number' && Number.isFinite(r.runIncline)
      ? clampTreadIncline(r.runIncline)
      : DEFAULT_FREESTYLE_TREAD_PREFS.runIncline,
    restMph: typeof r.restMph === 'number' && Number.isFinite(r.restMph)
      ? clampTreadMph(r.restMph)
      : DEFAULT_FREESTYLE_TREAD_PREFS.restMph,
    restIncline: typeof r.restIncline === 'number' && Number.isFinite(r.restIncline)
      ? clampTreadIncline(r.restIncline)
      : DEFAULT_FREESTYLE_TREAD_PREFS.restIncline,
    restTimerSec: typeof r.restTimerSec === 'number' && Number.isFinite(r.restTimerSec)
      ? clampRestTimerSec(r.restTimerSec)
      : DEFAULT_FREESTYLE_TREAD_PREFS.restTimerSec,
    restOpenEnded: typeof r.restOpenEnded === 'boolean'
      ? r.restOpenEnded
      : DEFAULT_FREESTYLE_TREAD_PREFS.restOpenEnded,
  };
}

/**
 * Adjusts treadmill speed for the active block (`activeIndex`) and all future blocks (`i >= idx`)
 * of the same `kind`, leaving all past blocks (`i < idx`) untouched.
 */
export function adjustPlannedTreadSpeed(
  segments: readonly Segment[],
  activeIndex: number,
  deltaMph: number,
): { segments: Segment[]; nextMph: number; changed: boolean; kind: Segment['kind'] | null } {
  const idx = Math.max(0, Math.min(segments.length - 1, activeIndex));
  const cur = segments[idx];
  if (!cur) return { segments: [...segments], nextMph: 0, changed: false, kind: null };
  const nextMph = clampTreadMph((cur.mph ?? 3.5) + deltaMph);
  let changed = false;
  const out = segments.map((g, i) => {
    if (i < idx || g.kind !== cur.kind) return g;
    if (g.mph === nextMph) return g;
    changed = true;
    return { ...g, mph: nextMph };
  });
  return { segments: out, nextMph, changed, kind: cur.kind };
}

/**
 * Adjusts treadmill incline for the active block (`activeIndex`) and all future blocks (`i >= idx`)
 * of the same `kind`, leaving all past blocks (`i < idx`) untouched.
 */
export function adjustPlannedTreadIncline(
  segments: readonly Segment[],
  activeIndex: number,
  deltaPct: number,
): { segments: Segment[]; nextIncline: number; changed: boolean; kind: Segment['kind'] | null } {
  const idx = Math.max(0, Math.min(segments.length - 1, activeIndex));
  const cur = segments[idx];
  if (!cur) return { segments: [...segments], nextIncline: 0, changed: false, kind: null };
  const nextIncline = clampTreadIncline((cur.incline ?? 0) + deltaPct);
  let changed = false;
  const out = segments.map((g, i) => {
    if (i < idx || g.kind !== cur.kind) return g;
    if (g.incline === nextIncline) return g;
    changed = true;
    return { ...g, incline: nextIncline };
  });
  return { segments: out, nextIncline, changed, kind: cur.kind };
}

/**
 * Adjusts duration ONLY on `segments[activeIndex]` (never past or future blocks).
 * Clamps downward adjustments to at least `intoSec + 5` (when running/paused) or `15s` (when ready).
 */
export function adjustPlannedTreadDuration(
  segments: readonly Segment[],
  activeIndex: number,
  deltaSec: number,
  intoSec: number,
  ready: boolean,
): { segments: Segment[]; nextSec: number; changed: boolean } {
  const idx = Math.max(0, Math.min(segments.length - 1, activeIndex));
  const cur = segments[idx];
  if (!cur) return { segments: [...segments], nextSec: 0, changed: false };
  const minSec = ready ? TREAD_PLANNED_TIME_MIN : Math.max(TREAD_PLANNED_TIME_MIN, Math.ceil(intoSec) + 5);
  if (deltaSec < 0 && cur.seconds <= minSec) {
    return { segments: [...segments], nextSec: cur.seconds, changed: false };
  }
  const nextSec = Math.max(minSec, Math.min(TREAD_PLANNED_TIME_MAX, Math.round(cur.seconds + deltaSec)));
  if (nextSec === cur.seconds) {
    return { segments: [...segments], nextSec: cur.seconds, changed: false };
  }
  const out = segments.map((g, i) => {
    if (i !== idx) return g;
    return {
      ...g,
      seconds: nextSec,
      ...(g.gate ? { gate: { minSec: nextSec, maxSec: Math.max(g.gate.maxSec, nextSec) } } : {}),
    };
  });
  return { segments: out, nextSec, changed: true };
}

export function createFreestyleState(prefs?: Partial<FreestyleTreadPrefs>): FreestyleTreadState {
  const p = sanitizeFreestyleTreadPrefs(prefs);
  return {
    mode: 'run',
    runMph: p.runMph,
    runIncline: p.runIncline,
    restMph: p.restMph,
    restIncline: p.restIncline,
    restTimerSec: p.restTimerSec,
    restOpenEnded: p.restOpenEnded,
    blockStartSec: 0,
    restCountdownSec: null,
    runCount: 1,
    restCount: 0,
    history: [],
  };
}

export function freestyleActiveMph(st: FreestyleTreadState): number {
  return st.mode === 'run' ? st.runMph : st.restMph;
}

export function freestyleActiveIncline(st: FreestyleTreadState): number {
  return st.mode === 'run' ? st.runIncline : st.restIncline;
}

export function freestylePrefsFromState(st: FreestyleTreadState): FreestyleTreadPrefs {
  return {
    runMph: st.runMph,
    runIncline: st.runIncline,
    restMph: st.restMph,
    restIncline: st.restIncline,
    restTimerSec: st.restTimerSec,
    restOpenEnded: st.restOpenEnded,
  };
}

export function toggleFreestyleMode(
  st: FreestyleTreadState,
  elapsedSec: number,
  active: boolean,
): FreestyleTreadState {
  const nextMode: FreestyleMode = st.mode === 'run' ? 'rest' : 'run';
  const nextCountdown = nextMode === 'rest' && !st.restOpenEnded ? st.restTimerSec : null;
  if (!active) {
    return {
      ...st,
      mode: nextMode,
      restCountdownSec: nextCountdown,
    };
  }
  const blockDur = elapsedSec - st.blockStartSec;
  const nextHistory = blockDur >= 1
    ? [
        ...st.history,
        {
          mode: st.mode,
          mph: freestyleActiveMph(st),
          incline: freestyleActiveIncline(st),
          startSec: st.blockStartSec,
          durationSec: Math.max(1, Math.round(blockDur)),
        },
      ]
    : st.history;
  return {
    ...st,
    mode: nextMode,
    blockStartSec: elapsedSec,
    restCountdownSec: nextCountdown,
    runCount: nextMode === 'run' ? st.runCount + 1 : st.runCount,
    restCount: nextMode === 'rest' ? st.restCount + 1 : st.restCount,
    history: nextHistory,
  };
}

export function adjustFreestyleSpeed(
  st: FreestyleTreadState,
  deltaMph: number,
): { state: FreestyleTreadState; changed: boolean } {
  const cur = freestyleActiveMph(st);
  const next = clampTreadMph(cur + deltaMph);
  if (next === cur) return { state: st, changed: false };
  return {
    state: st.mode === 'run' ? { ...st, runMph: next } : { ...st, restMph: next },
    changed: true,
  };
}

export function adjustFreestyleIncline(
  st: FreestyleTreadState,
  deltaPct: number,
): { state: FreestyleTreadState; changed: boolean } {
  const cur = freestyleActiveIncline(st);
  const next = clampTreadIncline(cur + deltaPct);
  if (next === cur) return { state: st, changed: false };
  return {
    state: st.mode === 'run' ? { ...st, runIncline: next } : { ...st, restIncline: next },
    changed: true,
  };
}

export function adjustFreestyleRestTime(
  st: FreestyleTreadState,
  deltaSec: number,
  intoSec: number,
  active: boolean,
): { state: FreestyleTreadState; changed: boolean } {
  if (st.mode !== 'rest') return { state: st, changed: false };
  if (st.restCountdownSec == null) {
    const base = active
      ? Math.max(TREAD_REST_TIME_MIN, Math.ceil(intoSec) + (deltaSec > 0 ? deltaSec : TREAD_REST_TIME_MIN))
      : clampRestTimerSec(st.restTimerSec + deltaSec);
    const armed = Math.min(TREAD_REST_TIME_MAX, Math.round(base));
    return {
      state: {
        ...st,
        restOpenEnded: false,
        restCountdownSec: armed,
        restTimerSec: active ? st.restTimerSec : armed,
      },
      changed: true,
    };
  }
  const minAllowed = active ? Math.max(TREAD_REST_TIME_MIN, Math.ceil(intoSec) + 5) : TREAD_REST_TIME_MIN;
  if (deltaSec < 0 && st.restCountdownSec <= minAllowed) {
    return { state: st, changed: false };
  }
  const next = Math.max(minAllowed, Math.min(TREAD_REST_TIME_MAX, Math.round(st.restCountdownSec + deltaSec)));
  if (next === st.restCountdownSec) return { state: st, changed: false };
  return {
    state: {
      ...st,
      restOpenEnded: false,
      restCountdownSec: next,
      restTimerSec: clampRestTimerSec(next),
    },
    changed: true,
  };
}

export function toggleFreestyleRestOpenEnded(
  st: FreestyleTreadState,
  intoSec: number,
  active: boolean,
): FreestyleTreadState {
  if (st.mode !== 'rest') return st;
  if (st.restCountdownSec != null) {
    return {
      ...st,
      restOpenEnded: true,
      restCountdownSec: null,
    };
  }
  const armed = active
    ? Math.min(TREAD_REST_TIME_MAX, Math.max(st.restTimerSec, Math.ceil(intoSec) + TREAD_TIME_STEP))
    : st.restTimerSec;
  return {
    ...st,
    restOpenEnded: false,
    restCountdownSec: armed,
  };
}

export function checkFreestyleTick(
  st: FreestyleTreadState,
  elapsedSec: number,
): {
  intoSec: number;
  remainingSec: number | null;
  expired: boolean;
  warning5s: boolean;
  warning10s: boolean;
} {
  const intoSec = Math.max(0, elapsedSec - st.blockStartSec);
  if (st.mode !== 'rest' || st.restCountdownSec == null) {
    return { intoSec, remainingSec: null, expired: false, warning5s: false, warning10s: false };
  }
  const remainingSec = Math.max(0, st.restCountdownSec - intoSec);
  const expired = remainingSec <= 0.05;
  return {
    intoSec,
    remainingSec,
    expired,
    warning5s: !expired && remainingSec <= 5.05,
    warning10s: !expired && remainingSec <= 10.05,
  };
}

export function resolveFreestyleManualPace(
  st: FreestyleTreadState,
  tSec: number,
): { mph: number; incline: number } {
  if (tSec < st.blockStartSec) {
    for (let i = st.history.length - 1; i >= 0; i--) {
      const b = st.history[i];
      if (tSec >= b.startSec && tSec < b.startSec + b.durationSec) {
        return { mph: b.mph, incline: b.incline };
      }
    }
    if (st.history.length > 0 && tSec < st.history[0].startSec) {
      return { mph: st.history[0].mph, incline: st.history[0].incline };
    }
  }
  return { mph: freestyleActiveMph(st), incline: freestyleActiveIncline(st) };
}

export function freestyleToSegments(
  st: FreestyleTreadState,
  elapsedSec: number,
  ready: boolean,
): Segment[] {
  if (ready) {
    return [
      {
        kind: st.mode === 'run' ? 'work' : 'rest',
        label: st.mode === 'run' ? 'RUN' : 'REST',
        seconds: st.mode === 'rest' && st.restCountdownSec != null ? st.restCountdownSec : st.restTimerSec,
        rpm: null,
        mph: freestyleActiveMph(st),
        incline: freestyleActiveIncline(st),
      },
    ];
  }
  const out: Segment[] = st.history.map((b) => ({
    kind: b.mode === 'run' ? 'work' : 'rest',
    label: b.mode === 'run' ? 'RUN' : 'REST',
    seconds: Math.max(1, b.durationSec),
    rpm: null,
    mph: b.mph,
    incline: b.incline,
  }));
  const into = Math.max(1, Math.round(elapsedSec - st.blockStartSec));
  const curDur = st.mode === 'rest' && st.restCountdownSec != null
    ? Math.max(into, st.restCountdownSec)
    : into;
  out.push({
    kind: st.mode === 'run' ? 'work' : 'rest',
    label: st.mode === 'run' ? 'RUN' : 'REST',
    seconds: curDur,
    rpm: null,
    mph: freestyleActiveMph(st),
    incline: freestyleActiveIncline(st),
  });
  return out;
}

export function freestyleCurrentSegment(
  st: FreestyleTreadState,
  elapsedSec: number,
  ready: boolean,
): Segment {
  const isRun = st.mode === 'run';
  const count = isRun ? Math.max(1, st.runCount) : Math.max(1, st.restCount);
  const tag = ready ? '' : isRun ? `RUN ${count}` : `REST ${count}`;
  const seconds = isRun
    ? Math.max(1, Math.round(elapsedSec - st.blockStartSec))
    : st.restCountdownSec ?? Math.max(1, Math.round(elapsedSec - st.blockStartSec));
  return {
    kind: isRun ? 'work' : 'rest',
    label: isRun ? 'RUN' : 'REST',
    ...(tag ? { tag } : {}),
    seconds,
    rpm: null,
    mph: freestyleActiveMph(st),
    incline: freestyleActiveIncline(st),
  };
}

export function freestyleOppositeSegment(st: FreestyleTreadState): Segment {
  const nextIsRun = st.mode === 'rest';
  const seconds = nextIsRun ? 60 : (st.restOpenEnded ? 0 : st.restTimerSec);
  return {
    kind: nextIsRun ? 'work' : 'rest',
    label: nextIsRun ? 'TAP TO RUN' : 'TAP FOR REST',
    seconds,
    rpm: null,
    mph: nextIsRun ? st.runMph : st.restMph,
    incline: nextIsRun ? st.runIncline : st.restIncline,
  };
}

export type GallowayRatio = '2:1' | '3:1' | '4:1';

export const GALLOWAY_RATIOS: readonly { id: GallowayRatio; jogSec: number; walkSec: number }[] = [
  { id: '2:1', jogSec: 120, walkSec: 60 },
  { id: '3:1', jogSec: 180, walkSec: 60 },
  { id: '4:1', jogSec: 240, walkSec: 60 },
];

export function isGallowayProgram(p: { id: string; equipment?: string }): boolean {
  return p.equipment === 'treadmill' && (p.id.startsWith('tread-galloway-') || p.id === 'tread-disney-10k');
}

export function detectGallowayRatio(segments: readonly Segment[], activeIndex = 0): GallowayRatio | null {
  if (!segments.length) return null;
  const idx = Math.max(0, Math.min(segments.length - 1, activeIndex));
  const workSeg = segments.slice(idx).find((g) => g.kind === 'work') ?? segments.find((g) => g.kind === 'work');
  if (!workSeg) return null;
  if (workSeg.seconds >= 105 && workSeg.seconds <= 150) return '2:1';
  if (workSeg.seconds >= 151 && workSeg.seconds <= 210) return '3:1';
  if (workSeg.seconds >= 211 && workSeg.seconds <= 270) return '4:1';
  return null;
}

function renumberGallowayTags(segs: Segment[]): Segment[] {
  const totalWork = segs.filter((g) => g.kind === 'work').length;
  let rep = 0;
  return segs.map((g) => {
    if (g.kind === 'work') {
      rep++;
      return { ...g, tag: `REP ${rep}/${totalWork}` };
    }
    if (g.kind === 'rest') {
      return { ...g, tag: `REP ${Math.max(1, rep)}/${totalWork}` };
    }
    return g;
  });
}

/**
 * Live Galloway ratio switcher (`2:1`, `3:1`, `4:1`): freezes past blocks (`i < idx`),
 * smoothly adjusts the active jog/walk block without snapping backward (`>= intoSec + 5`),
 * and rebuilds remaining jog/walk pairs to preserve the remaining workout/race duration
 * while carrying forward any live speed or incline adjustments.
 */
export function switchGallowayRatio(
  segments: readonly Segment[],
  activeIndex: number,
  intoSec: number,
  ready: boolean,
  ratio: GallowayRatio,
): { segments: Segment[]; ratio: GallowayRatio; changed: boolean } {
  const spec = GALLOWAY_RATIOS.find((r) => r.id === ratio);
  if (!spec || !segments.length) return { segments: [...segments], ratio, changed: false };
  const idx = ready ? 0 : Math.max(0, Math.min(segments.length - 1, activeIndex));
  const cur = segments[idx];
  if (!cur || (!ready && cur.kind === 'cooldown')) {
    return { segments: [...segments], ratio, changed: false };
  }

  const workRef = segments.slice(idx).find((g) => g.kind === 'work') ?? segments.find((g) => g.kind === 'work');
  const restRef = segments.slice(idx).find((g) => g.kind === 'rest') ?? segments.find((g) => g.kind === 'rest');
  if (!workRef) return { segments: [...segments], ratio, changed: false };

  const jogLabel = workRef.label || 'JOG';
  const walkLabel = restRef?.label || 'WALK';
  const jogMph = workRef.mph ?? 5.5;
  const jogInc = workRef.incline ?? 1.0;
  const walkMph = restRef?.mph ?? 3.3;
  const walkInc = restRef?.incline ?? jogInc;

  // Separate trailing cooldown(s) so they stay preserved at the end
  let cdStart = segments.length;
  while (cdStart > 0 && segments[cdStart - 1].kind === 'cooldown') cdStart--;
  const cooldowns = segments.slice(cdStart).map((g) => ({ ...g }));

  let prefix: Segment[];
  let splitIdx: number;
  let needWalkAfterActiveWork = false;

  if (ready) {
    splitIdx = 0;
    while (splitIdx < cdStart && segments[splitIdx].kind === 'warmup') splitIdx++;
    prefix = segments.slice(0, splitIdx).map((g) => ({ ...g }));
  } else if (cur.kind === 'warmup') {
    splitIdx = idx + 1;
    while (splitIdx < cdStart && segments[splitIdx].kind === 'warmup') splitIdx++;
    prefix = segments.slice(0, splitIdx).map((g) => ({ ...g }));
  } else if (cur.kind === 'work') {
    const nextWorkSec = Math.max(spec.jogSec, Math.ceil(intoSec) + 5);
    prefix = [
      ...segments.slice(0, idx).map((g) => ({ ...g })),
      { ...cur, seconds: nextWorkSec },
    ];
    splitIdx = idx + 1;
    needWalkAfterActiveWork = splitIdx < cdStart;
  } else {
    // cur.kind === 'rest'
    const nextWalkSec = Math.max(spec.walkSec, Math.ceil(intoSec) + 5);
    prefix = [
      ...segments.slice(0, idx).map((g) => ({ ...g })),
      { ...cur, seconds: nextWalkSec },
    ];
    splitIdx = idx + 1;
  }

  const remainingOld = segments.slice(splitIdx, cdStart);
  const remBudgetSec = remainingOld.reduce((a, g) => a + g.seconds, 0);
  const rebuilt: Segment[] = [];
  const pairDur = spec.jogSec + spec.walkSec;

  if (needWalkAfterActiveWork) {
    rebuilt.push({ kind: 'rest', label: walkLabel, seconds: spec.walkSec, rpm: null, mph: walkMph, incline: walkInc });
    const afterWalkSec = Math.max(0, remBudgetSec - spec.walkSec);
    if (afterWalkSec >= Math.min(spec.jogSec, 90)) {
      const pairs = Math.max(1, Math.round(afterWalkSec / pairDur));
      for (let i = 0; i < pairs; i++) {
        rebuilt.push({ kind: 'work', label: jogLabel, seconds: spec.jogSec, rpm: null, mph: jogMph, incline: jogInc });
        rebuilt.push({ kind: 'rest', label: walkLabel, seconds: spec.walkSec, rpm: null, mph: walkMph, incline: walkInc });
      }
    }
  } else if (remBudgetSec > 0) {
    const pairs = Math.max(1, Math.round(remBudgetSec / pairDur));
    for (let i = 0; i < pairs; i++) {
      rebuilt.push({ kind: 'work', label: jogLabel, seconds: spec.jogSec, rpm: null, mph: jogMph, incline: jogInc });
      rebuilt.push({ kind: 'rest', label: walkLabel, seconds: spec.walkSec, rpm: null, mph: walkMph, incline: walkInc });
    }
  }

  const next = renumberGallowayTags([...prefix, ...rebuilt, ...cooldowns]);
  const changed = next.length !== segments.length
    || next.some((g, i) => g.seconds !== segments[i].seconds || g.kind !== segments[i].kind);
  return { segments: next, ratio, changed };
}

/**
 * Restarts the active work/jog block cleanly from pause by extending its duration to
 * `Math.round(intoSec) + nominalDurSec` so remaining time resets to a full fresh block
 * without shifting rep indices, triggering false chimes, or inflating rep counts.
 */
export function restartPlannedActiveBlock(
  segments: readonly Segment[],
  activeIndex: number,
  intoSec: number,
  nominalDurSec: number,
): { segments: Segment[]; changed: boolean } {
  const idx = Math.max(0, Math.min(segments.length - 1, activeIndex));
  const cur = segments[idx];
  if (!cur || nominalDurSec < 15) return { segments: [...segments], changed: false };
  const targetSec = Math.min(TREAD_PLANNED_TIME_MAX, Math.max(nominalDurSec, Math.round(intoSec) + Math.round(nominalDurSec)));
  if (targetSec === cur.seconds) return { segments: [...segments], changed: false };
  const out = segments.map((g, i) => (i === idx ? { ...g, seconds: targetSec } : g));
  return { segments: out, changed: true };
}

export interface PauseModalPlan {
  primaryLabel: string;
  altAction: 'restart_work' | 'skip_to_next' | 'freestyle_run' | null;
  altLabel: string;
  blockSummary: string;
  nominalWorkSec: number;
}

/**
 * Pure presentation & action planner for the cardio Pause modal across Treadmill, AirBike, and Spin.
 */
export function computePauseModalPlan(args: {
  isFreeTread: boolean;
  freestyleMode?: FreestyleMode;
  freestyleRestRemSec?: number | null;
  seg: Segment | null;
  nextSeg: Segment | null;
  intoSec: number;
  remainingSec: number;
  nominalSegSec: number;
  isGalloway: boolean;
  segments: readonly Segment[];
  activeIndex: number;
}): PauseModalPlan {
  const fmt = (sec: number): string => {
    const s = Math.max(0, Math.ceil(sec));
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
  };
  if (args.isFreeTread) {
    if (args.freestyleMode === 'rest') {
      const rem = args.freestyleRestRemSec;
      return {
        primaryLabel: rem != null ? `Resume REST (${fmt(rem)} left)` : 'Resume REST',
        altAction: 'freestyle_run',
        altLabel: 'Start RUN now',
        blockSummary: rem != null ? `REST · ${fmt(rem)} left` : 'REST · Open',
        nominalWorkSec: 0,
      };
    }
    return {
      primaryLabel: 'Resume RUN',
      altAction: null,
      altLabel: '',
      blockSummary: 'RUN · Open',
      nominalWorkSec: 0,
    };
  }
  const { seg, nextSeg, intoSec, remainingSec } = args;
  if (!seg) {
    return { primaryLabel: 'Resume', altAction: null, altLabel: '', blockSummary: '', nominalWorkSec: 0 };
  }
  const remTxt = fmt(remainingSec);
  const tagPart = seg.tag ? ` ${seg.tag}` : '';
  const blockSummary = `${seg.label}${tagPart} · ${remTxt} left`;

  if (seg.kind === 'work' || seg.kind === 'steady') {
    let nominal = args.nominalSegSec;
    if (args.isGalloway) {
      const ratio = detectGallowayRatio(args.segments, args.activeIndex);
      const spec = GALLOWAY_RATIOS.find((r) => r.id === ratio);
      if (spec) nominal = spec.jogSec;
    }
    const canRestart = seg.kind === 'work' && intoSec >= 10 && nominal >= 30;
    return {
      primaryLabel: `Resume ${seg.label} (${remTxt} left)`,
      altAction: canRestart ? 'restart_work' : null,
      altLabel: canRestart ? `Restart ${seg.label} (${fmt(nominal)})` : '',
      blockSummary,
      nominalWorkSec: nominal,
    };
  }

  if ((seg.kind === 'rest' || seg.kind === 'float' || seg.kind === 'warmup') && nextSeg) {
    return {
      primaryLabel: `Resume ${seg.label} (${remTxt} left)`,
      altAction: 'skip_to_next',
      altLabel: `Start ${nextSeg.label} now (${fmt(nextSeg.seconds)})`,
      blockSummary,
      nominalWorkSec: nextSeg.seconds,
    };
  }

  return {
    primaryLabel: `Resume (${remTxt} left)`,
    altAction: null,
    altLabel: '',
    blockSummary,
    nominalWorkSec: 0,
  };
}
