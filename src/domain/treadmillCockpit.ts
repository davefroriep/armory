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
