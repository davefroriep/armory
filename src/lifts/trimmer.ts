export const FRAME_FPS = 30;
export const MIN_TRIM_SPAN_SEC = 0.25;

export type TrimFocus = 'playhead' | 'in' | 'out';

export interface TrimState {
  dur: number;
  start: number;
  end: number;
  playhead: number;
  focus: TrimFocus;
  savedStart: number;
  savedEnd: number;
}

const clamp = (v: number, lo: number, hi: number): number => Math.min(hi, Math.max(lo, v));

/** Round to 1 ms so 1/30s (0.033s) and 5/30s (0.167s) frame steps stay exact. */
export const roundMs = (sec: number): number => Math.round(sec * 1000) / 1000;

/** Format seconds cleanly as `m:ss.cc` (hundredths of a second). */
export function fmtPreciseTime(sec: number): string {
  const s = Math.max(0, roundMs(sec));
  const m = Math.floor(s / 60);
  const rem = (s - m * 60).toFixed(2).padStart(5, '0');
  return `${m}:${rem}`;
}

/** Build initial trim bounds clamped safely against clip duration. */
export function createTrimState(durRaw: number, trimStartSec?: number, trimEndSec?: number): TrimState {
  const dur = Math.max(0, roundMs(durRaw));
  if (dur <= 0) {
    return { dur: 0, start: 0, end: 0, playhead: 0, focus: 'playhead', savedStart: 0, savedEnd: 0 };
  }
  const minSpan = Math.min(dur, MIN_TRIM_SPAN_SEC);
  const rawStart = trimStartSec != null && Number.isFinite(trimStartSec) && trimStartSec > 0 ? roundMs(trimStartSec) : 0;
  const rawEnd = trimEndSec != null && Number.isFinite(trimEndSec) && trimEndSec > 0 ? roundMs(trimEndSec) : dur;
  // Discard stale/out-of-bounds trim bounds that exceed the actual clip duration (e.g. pre-trim offsets on a trimmed file).
  if (
    (rawStart > 0 && rawStart >= dur - minSpan)
    || (trimStartSec != null && trimEndSec != null && trimEndSec > 0 && rawEnd <= rawStart + 0.05)
  ) {
    return {
      dur,
      start: 0,
      end: dur,
      playhead: 0,
      focus: 'playhead',
      savedStart: 0,
      savedEnd: dur,
    };
  }
  const end = clamp(rawEnd, minSpan, dur);
  const start = clamp(rawStart, 0, Math.max(0, end - minSpan));
  return {
    dur,
    start,
    end,
    playhead: start,
    focus: 'playhead',
    savedStart: start,
    savedEnd: end,
  };
}

/** True when trim bounds exclude meaningful footage at start or end (>15 ms). */
export function isTrimmed(st: Pick<TrimState, 'dur' | 'start' | 'end'>): boolean {
  return st.dur > 0 && (st.start > 0.015 || st.end < st.dur - 0.015);
}

/** True when unsaved trim edits differ from persisted trimStartSec / trimEndSec. */
export function isTrimDirty(st: TrimState): boolean {
  return st.dur > 0 && (Math.abs(st.start - st.savedStart) > 0.005 || Math.abs(st.end - st.savedEnd) > 0.005);
}

/** Move Start rail ('in'), End rail ('out'), or scrub playhead on coarse bar drag. */
export function dragTrimHandle(st: TrimState, target: TrimFocus, timeSec: number): TrimState {
  if (st.dur <= 0) return { ...st, focus: target };
  const minSpan = Math.min(st.dur, MIN_TRIM_SPAN_SEC);
  const t = clamp(roundMs(timeSec), 0, st.dur);
  if (target === 'in') {
    const start = clamp(t, 0, Math.max(0, st.end - minSpan));
    return { ...st, start, playhead: start, focus: 'in' };
  }
  if (target === 'out') {
    const end = clamp(t, Math.min(st.dur, st.start + minSpan), st.dur);
    return { ...st, end, playhead: end, focus: 'out' };
  }
  return { ...st, playhead: t, focus: 'playhead' };
}

/** Nudge by deltaSec keeping the active bar ('in' or 'out') and preview frame locked together. */
export function jogTrimDelta(st: TrimState, deltaSec: number): TrimState {
  if (st.dur <= 0) return st;
  const minSpan = Math.min(st.dur, MIN_TRIM_SPAN_SEC);
  if (st.focus === 'in') {
    const start = clamp(roundMs(st.start + deltaSec), 0, Math.max(0, st.end - minSpan));
    return { ...st, start, playhead: start };
  }
  if (st.focus === 'out') {
    const end = clamp(roundMs(st.end + deltaSec), Math.min(st.dur, st.start + minSpan), st.dur);
    return { ...st, end, playhead: end };
  }
  return { ...st, playhead: clamp(roundMs(st.playhead + deltaSec), 0, st.dur) };
}

/** Step by ±1f or ±5f on whichever bar ('in', 'out', or 'playhead') is currently focused. */
export function stepTrimFrames(st: TrimState, frames: number, fps = FRAME_FPS): TrimState {
  return jogTrimDelta(st, frames / Math.max(1, fps));
}

export interface TrimViewport {
  start: number;
  end: number;
  zoomed: boolean;
}

/** Computes visible `[start, end]` seconds rail range so trimmed windows expand across the full track width. */
export function computeTrimViewport(
  st: Pick<TrimState, 'dur' | 'start' | 'end'>,
  zoomed: boolean,
): TrimViewport {
  if (!zoomed || st.dur <= 0 || !isTrimmed(st)) {
    return { start: 0, end: st.dur, zoomed: false };
  }
  const span = Math.max(MIN_TRIM_SPAN_SEC, st.end - st.start);
  if (span >= st.dur * 0.85) {
    return { start: 0, end: st.dur, zoomed: false };
  }
  const pad = Math.min(2.5, Math.max(0.25, roundMs(span * 0.08)));
  const vStart = clamp(roundMs(st.start - pad), 0, st.start);
  const vEnd = clamp(roundMs(st.end + pad), st.end, st.dur);
  return {
    start: vStart,
    end: vEnd,
    zoomed: vStart > 0.015 || vEnd < st.dur - 0.015,
  };
}

/** Jump back to trim start if user just finished dialing End rail or is outside/at the end of the kept window. */
export function resolvePlayStart(st: TrimState): TrimState {
  if (st.dur <= 0) return { ...st, focus: 'playhead' };
  const trimmed = isTrimmed(st);
  const shouldJumpToStart = st.focus === 'out' || (trimmed && (st.playhead < st.start - 0.01 || st.playhead >= st.end - 0.04));
  return {
    ...st,
    focus: 'playhead',
    playhead: shouldJumpToStart ? st.start : st.playhead,
  };
}

export type CompareFocus = 'left' | 'right' | 'both';

export interface CompareSyncWindow {
  startA: number;
  endA: number;
  startB: number;
  endB: number;
  anchorA: number;
  anchorB: number;
  offsetSec: number;
}

/**
 * Compute an aligned playback window around two chosen biomechanical anchor frames `(anchorA, anchorB)`
 * so both clips start with identical lead-in time to the aligned moment and finish right after the rep.
 */
export function computeCompareSyncWindow(opts: {
  anchorA: number;
  anchorB: number;
  t0A: number;
  t1A: number;
  t0B: number;
  t1B: number;
  leadSec?: number;
  tailSec?: number;
}): CompareSyncWindow {
  const leadSec = Math.max(0, opts.leadSec ?? 2.0);
  const tailSec = Math.max(0.5, opts.tailSec ?? 2.5);
  const a0 = Math.max(0, roundMs(opts.t0A));
  const b0 = Math.max(0, roundMs(opts.t0B));
  const hasEndA = Number.isFinite(opts.t1A) && opts.t1A > a0 + 0.05;
  const hasEndB = Number.isFinite(opts.t1B) && opts.t1B > b0 + 0.05;
  const maxA = hasEndA ? roundMs(opts.t1A) : Math.max(roundMs(opts.anchorA), a0);
  const maxB = hasEndB ? roundMs(opts.t1B) : Math.max(roundMs(opts.anchorB), b0);
  const anchorA = clamp(roundMs(opts.anchorA), a0, maxA);
  const anchorB = clamp(roundMs(opts.anchorB), b0, maxB);
  const lead = roundMs(Math.min(leadSec, Math.max(0, anchorA - a0), Math.max(0, anchorB - b0)));
  const startA = roundMs(anchorA - lead);
  const startB = roundMs(anchorB - lead);
  const noMidAnchor = anchorA <= a0 + 0.05 && anchorB <= b0 + 0.05;
  const endA = noMidAnchor ? (hasEndA ? maxA : 0) : (hasEndA ? Math.min(maxA, roundMs(anchorA + tailSec)) : roundMs(anchorA + tailSec));
  const endB = noMidAnchor ? (hasEndB ? maxB : 0) : (hasEndB ? Math.min(maxB, roundMs(anchorB + tailSec)) : roundMs(anchorB + tailSec));
  return {
    startA,
    endA,
    startB,
    endB,
    anchorA,
    anchorB,
    offsetSec: roundMs(anchorB - anchorA),
  };
}

/**
 * Step two locked clips together by `±frames` while preserving `anchorB - anchorA`
 * and clamping the shared delta so hitting the start or end of one clip never drifts them apart.
 */
export function stepLockedCompareTimes(opts: {
  curA: number;
  curB: number;
  durA: number;
  durB: number;
  anchorA: number;
  anchorB: number;
  frames: number;
  fps?: number;
}): { nextA: number; nextB: number } {
  const delta = opts.frames / Math.max(1, opts.fps ?? FRAME_FPS);
  const offset = opts.anchorB - opts.anchorA;
  const limA = Number.isFinite(opts.durA) && opts.durA > 0 ? opts.durA : Number.POSITIVE_INFINITY;
  const limB = Number.isFinite(opts.durB) && opts.durB > 0 ? opts.durB : Number.POSITIVE_INFINITY;
  const loA = Math.max(0, -offset);
  const hiA = Math.min(limA, limB - offset);
  if (loA <= hiA) {
    const nextA = roundMs(clamp(opts.curA + delta, loA, hiA));
    const nextB = roundMs(clamp(nextA + offset, 0, limB));
    return { nextA, nextB };
  }
  return {
    nextA: roundMs(clamp(opts.curA + delta, 0, limA)),
    nextB: roundMs(clamp(opts.curB + delta, 0, limB)),
  };
}

export type TrimBarAction = { kind: 'start' | 'end'; label: string; timeSec: number } | null;

/** Contextual Set Start / Set End confirmation action shown below the trim bar after dragging a handle. */
export function resolveTrimBarAction(opts: {
  editMode: boolean;
  pendingEdge: 'in' | 'out' | null;
  start: number;
  end: number;
}): TrimBarAction {
  if (!opts.editMode || !opts.pendingEdge) return null;
  if (opts.pendingEdge === 'in') {
    return { kind: 'start', label: `Set Start · ${fmtPreciseTime(opts.start)}`, timeSec: opts.start };
  }
  return { kind: 'end', label: `Set End · ${fmtPreciseTime(opts.end)}`, timeSec: opts.end };
}

/** Discard unconfirmed handle drags back to the persisted trim window. */
export function revertUnsavedTrim(st: TrimState): TrimState {
  const start = clamp(st.savedStart, 0, st.dur);
  const end = clamp(st.savedEnd, start, st.dur);
  return {
    ...st,
    start,
    end,
    playhead: clamp(st.playhead, start, end),
    focus: 'playhead',
  };
}
