import { defaultTrackPolicyFor } from './library';
import { resolvePrescription } from './prescriptions';
import { uid, type ExRow, type Exercise, type ExerciseRx, type LiftSession, type LiftSet, type Routine, type RoutineItem, type SessionEx, type SetKind, type SetValSource, type TrackPolicy, type VideoMeta } from './types';

/** Effective auto-clip tracking policy for an exercise: row override > exercise policy > library default. */
export function resolveTrackPolicy(
  ex: Pick<Exercise, 'id' | 'name' | 'equip' | 'type' | 'track'> | undefined,
  row?: Pick<ExRow, 'track'> | null,
): TrackPolicy {
  if (row?.track) return row.track;
  if (ex?.track) return ex.track;
  if (ex) return defaultTrackPolicyFor(ex);
  return { primary: 'none' };
}

export const newSet = (
  kind: SetKind = 'n',
  w: number | null = null,
  r: number | null = null,
  auto = false,
  src?: SetValSource,
): LiftSet => {
  const wAuto = auto && w != null;
  const rAuto = auto && r != null;
  return {
    id: uid(),
    w,
    r,
    done: false,
    kind,
    wAuto,
    rAuto,
    ...(wAuto && src ? { wSrc: src } : {}),
    ...(rAuto && src ? { rSrc: src } : {}),
  };
};

const working = (sets: LiftSet[]): LiftSet[] => sets.filter((s) => s.kind !== 'w' && s.done);

/**
 * The set from last time that lines up with set `idx` (warm-ups pair with warm-ups, working sets with
 * working sets, by order). Used for the PREVIOUS column.
 */
export function prevSetFor(prev: SessionEx | null, se: SessionEx, idx: number): LiftSet | null {
  if (!prev) return null;
  const me = se.sets[idx];
  const before = se.sets.slice(0, idx).filter((s) => (s.kind === 'w') === (me.kind === 'w')).length;
  const pool = me.kind === 'w' ? prev.sets.filter((s) => s.kind === 'w' && s.done) : working(prev.sets);
  return pool[before] ?? null;
}

/** Suggestion for a not-yet-logged set: last time's matching set, else last time's final working set. */
function suggestionFor(prev: SessionEx | null, se: SessionEx, idx: number): LiftSet | null {
  const exact = prevSetFor(prev, se, idx);
  if (exact) return exact;
  if (!prev || se.sets[idx].kind === 'w') return null;
  const pool = working(prev.sets);
  return pool[pool.length - 1] ?? null;
}

/** Fills empty, not-yet-logged sets with last time's numbers (flagged as 'prev' suggestions). */
export function prefill(se: SessionEx, prev: SessionEx | null): void {
  se.sets.forEach((s, i) => {
    if (s.done) return;
    const p = suggestionFor(prev, se, i);
    if (!p) return;
    if (s.w == null) {
      s.w = p.w;
      s.wAuto = p.w != null;
      if (p.w != null) s.wSrc = 'prev';
      else delete s.wSrc;
    }
    if (s.r == null) {
      s.r = p.r;
      s.rAuto = p.r != null;
      if (p.r != null) s.rSrc = 'prev';
      else delete s.rSrc;
    }
  });
}

export interface BuildExerciseOpts {
  rx?: ExerciseRx;
  ex?: Exercise;
  base1RmKg?: number | null;
  unit?: 'lb' | 'kg';
}

export function buildExercise(
  exId: string,
  nSets: number,
  prev: SessionEx | null,
  ss = false,
  slot?: number,
  opts?: BuildExerciseOpts,
): SessionEx {
  const rx = opts?.rx;
  const resolved = rx
    ? resolvePrescription(
        opts.ex ?? { id: exId, name: exId, type: exId === 'triceps-isometric-hold' ? 'time' : 'weight', equip: 'other', primary: [], secondary: [] },
        { rx, sets: nSets, base1RmKg: opts.base1RmKg, unit: opts.unit },
      )
    : null;
  const sets = resolved?.prescribedSets?.length
    ? resolved.prescribedSets.map((ps) => ({
        ...newSet(ps.kind ?? 'n', ps.wKg, ps.r, true, 'rx'),
        ...(ps.wKg != null ? { rxW: ps.wKg } : {}),
        ...(ps.r != null ? { rxR: ps.r } : {}),
        ...(ps.anchor ? { anchor: true, rxLock: true } : {}),
      }))
    : Array.from({ length: Math.max(1, nSets) }, () => newSet());
  const se: SessionEx = { uid: uid(), exId, sets, ...(ss ? { ss } : {}), ...(slot != null ? { slot } : {}), ...(rx ? { rx } : {}) };
  prefill(se, prev);
  if (exId === 'triceps-isometric-hold' && !prev) {
    for (const s of se.sets) if (s.r == null) { s.r = 45; s.rAuto = true; s.rSrc = 'rx'; }
  }
  return se;
}

/** True when a set has drifted away from its original prescribed `rxW` / `rxR` numbers. */
export function isSetDriftedFromRx(s: LiftSet): boolean {
  if (s.rxW != null && (s.w == null || Math.abs(s.w - s.rxW) >= 0.1)) return true;
  if (s.rxR != null && s.r !== s.rxR) return true;
  return false;
}

/** Restores a set back to its original programmed `rxW` / `rxR` targets (and `rx` provenance). */
export function resetSetToRx(se: SessionEx, idx: number): boolean {
  const s = se.sets[idx];
  if (!s || (s.rxW == null && s.rxR == null)) return false;
  if (s.rxW != null) {
    s.w = s.rxW;
    s.wAuto = true;
    s.wSrc = 'rx';
  }
  if (s.rxR != null) {
    s.r = s.rxR;
    s.rAuto = true;
    s.rSrc = 'rx';
  }
  if (s.anchor) s.rxLock = true;
  else delete s.rxLock;
  return true;
}

/**
 * Boostcamp-style forward fill for non-prescribed sets: values entered (or accepted) in set `from`
 * flow into later untouched suggestion sets without clobbering anchored or Rx-prescribed slots.
 * When `onlyEmpty` (or `preservePrev`) is true, only blank (`null`) slots are filled so existing
 * `prev`, `rx`, or delta-shifted `carry` targets stay intact.
 */
export function forward(
  se: SessionEx,
  from: number,
  fields: { w?: boolean; r?: boolean; prevW?: number | null; prevR?: number | null; preservePrev?: boolean; onlyEmpty?: boolean },
): void {
  const src = se.sets[from];
  if (!src || src.kind === 'w') return;
  const keepExisting = !!(fields.onlyEmpty || fields.preservePrev);
  const sameW = (a: number | null | undefined, b: number | null | undefined): boolean =>
    a != null && b != null && Math.abs(a - b) < 0.05;
  for (let j = from + 1; j < se.sets.length; j++) {
    const t = se.sets[j];
    if (t.done || t.kind === 'w' || t.anchor || t.rxLock) continue;
    if (keepExisting) {
      if (fields.w && t.w == null && t.rxW == null && src.w != null) {
        t.w = src.w;
        t.wAuto = true;
        t.wSrc = 'carry';
      }
      if (fields.r && t.r == null && t.rxR == null && src.r != null) {
        t.r = src.r;
        t.rAuto = true;
        t.rSrc = 'carry';
      }
      continue;
    }
    const wLockedByPrev = t.wSrc === 'prev' && !sameW(t.w, fields.prevW);
    const rLockedByPrev =
      t.rSrc === 'prev' &&
      (fields.prevR == null || t.r !== fields.prevR || (fields.prevW != null && !sameW(t.w, fields.prevW)));
    if (fields.w && !wLockedByPrev && t.rxW == null && (t.wAuto || t.w == null)) {
      t.w = src.w;
      t.wAuto = src.w != null;
      if (src.w != null) t.wSrc = 'carry';
      else delete t.wSrc;
    }
    if (fields.r && !rLockedByPrev && t.rxR == null && (t.rAuto || t.r == null)) {
      t.r = src.r;
      t.rAuto = src.r != null;
      if (src.r != null) t.rSrc = 'carry';
      else delete t.rSrc;
    }
  }
}

/** Shared universal delta-shift / empty-fill / clear propagation for weight (`'w'`) and reps (`'r'`). */
function propagateSetDelta(
  se: SessionEx,
  idx: number,
  field: 'w' | 'r',
  prevVal: number | null,
  val: number | null,
): void {
  const s = se.sets[idx];
  if (!s || s.kind === 'w') return;
  const isW = field === 'w';
  const autoKey = isW ? 'wAuto' : 'rAuto';
  const srcKey = isW ? 'wSrc' : 'rSrc';
  const rxKey = isW ? 'rxW' : 'rxR';
  const minVal = isW ? 0 : 1;

  if (prevVal != null && val != null) {
    const delta = val - prevVal;
    const changed = isW ? Math.abs(delta) > 1e-4 : delta !== 0;
    if (!changed) return;
    for (let j = idx + 1; j < se.sets.length; j++) {
      const t = se.sets[j];
      if (t.done || t.kind === 'w' || t.anchor || t.rxLock) continue;
      const curVal = t[field];
      const rxTarget = t[rxKey];
      if (t[autoKey] && curVal != null) {
        const nextVal = Math.max(minVal, curVal + delta);
        const matchesRx = rxTarget != null && (isW ? Math.abs(nextVal - rxTarget) < 0.05 : nextVal === rxTarget);
        if (matchesRx) {
          t[field] = rxTarget;
          t[srcKey] = 'rx';
        } else {
          t[field] = nextVal;
          t[autoKey] = true;
          t[srcKey] = 'carry';
        }
      } else if (curVal == null && rxTarget == null) {
        t[field] = val;
        t[autoKey] = true;
        t[srcKey] = 'carry';
      }
    }
    return;
  }

  for (let j = idx + 1; j < se.sets.length; j++) {
    const t = se.sets[j];
    if (t.done || t.kind === 'w' || t.anchor || t.rxLock || t[rxKey] != null) continue;
    if (val != null) {
      if (t[field] == null || (t[autoKey] && t[srcKey] !== 'prev')) {
        t[field] = val;
        t[autoKey] = true;
        t[srcKey] = 'carry';
      }
    } else if (t[autoKey] && t[srcKey] !== 'prev') {
      t[field] = null;
      t[autoKey] = false;
      delete t[srcKey];
    }
  }
}

export function editWeight(se: SessionEx, idx: number, w: number | null): void {
  const s = se.sets[idx];
  const prevW = s.w;
  s.w = w;
  s.wAuto = false;
  delete s.wSrc;
  delete s.rxLock;
  propagateSetDelta(se, idx, 'w', prevW, w);
}

export function editReps(se: SessionEx, idx: number, r: number | null): void {
  const s = se.sets[idx];
  const prevR = s.r;
  s.r = r;
  s.rAuto = false;
  delete s.rSrc;
  delete s.rxLock;
  propagateSetDelta(se, idx, 'r', prevR, r);
}

/** Can this set be logged as it stands? weight lifts need both numbers, bodyweight / time need reps. */
export function canLog(s: LiftSet, ex: Exercise | undefined): boolean {
  if (!s.r || s.r < 1) return false;
  if (!ex || ex.type === 'weight') return s.w != null && s.w >= 0;
  return true;
}

/** Toggle logged state. Returns the new state, or null when the set is incomplete. */
export function toggleDone(se: SessionEx, idx: number, ex: Exercise | undefined, now = Date.now()): boolean | null {
  const s = se.sets[idx];
  if (s.done) {
    s.done = false;
    delete s.at;
    return false;
  }
  if (!canLog(s, ex)) return null;
  if (s.w == null) s.w = 0;
  s.done = true;
  s.at = now;
  s.wAuto = false;
  s.rAuto = false;
  delete s.wSrc;
  delete s.rSrc;
  forward(se, idx, { w: true, r: true, onlyEmpty: true });
  return true;
}

/** + Set: a new set that copies the last set (as a carry-forward suggestion), or last time's numbers if the card is empty. */
export function addSet(se: SessionEx, prev: SessionEx | null): LiftSet {
  const last = [...se.sets].reverse().find((s) => s.kind !== 'w') ?? se.sets[se.sets.length - 1];
  const s = newSet('n');
  if (last) {
    s.w = last.w; s.r = last.r;
    s.wAuto = last.w != null; s.rAuto = last.r != null;
    if (last.w != null) s.wSrc = 'carry';
    if (last.r != null) s.rSrc = 'carry';
    se.sets.push(s);
  } else {
    se.sets.push(s);
    prefill(se, prev);
  }
  return s;
}

/** - Set: drops the last set. Returns it (so the caller can offer Undo), or null if only one is left. */
export function removeLastSet(se: SessionEx): LiftSet | null {
  if (se.sets.length <= 1) return null;
  return se.sets.pop() ?? null;
}

export function deleteSet(se: SessionEx, idx: number): void {
  if (se.sets.length > 1) se.sets.splice(idx, 1);
}

/** Replace the exercise on a card: unlogged shape is kept, suggestions come from the new lift's history. */
export function swapExercise(se: SessionEx, exId: string, prev: SessionEx | null): void {
  const n = se.sets.length;
  se.exId = exId;
  se.sets = Array.from({ length: n }, () => newSet());
  delete se.rx;
  delete se.note;
  delete se.rest;
  delete se.restAuto;
  delete se.cams;
  delete se.camPref;
  prefill(se, prev);
  if (exId === 'triceps-isometric-hold' && !prev) {
    for (const s of se.sets) if (s.r == null) { s.r = 45; s.rAuto = true; s.rSrc = 'rx'; }
  }
}

/** Replace a routine item's exercise while keeping set count/superset link and dropping the old exercise's `rx`. */
export function swapRoutineItem(item: RoutineItem, exId: string): RoutineItem {
  const { rx: _oldRx, ...rest } = item;
  return { ...rest, exId };
}

/** Returns updated copies of every routine that uses `from`, swapped to `to` with stale `rx` cleared. */
export function replaceRoutineExercise(routines: Iterable<Routine>, from: string, to: string): Routine[] {
  const changed: Routine[] = [];
  for (const r of routines) {
    if (r.items.some((i) => i.exId === from)) {
      changed.push({ ...r, items: r.items.map((i) => (i.exId === from ? swapRoutineItem(i, to) : i)) });
    }
  }
  return changed;
}

/** Removes an exercise card cleanly, clearing any orphaned `ss` flag on the preceding card when dropping the end of a superset. */
export function removeExerciseAt(exs: SessionEx[], idx: number): SessionEx | null {
  if (idx < 0 || idx >= exs.length) return null;
  if (!exs[idx].ss && idx > 0 && exs[idx - 1].ss) delete exs[idx - 1].ss;
  const [removed] = exs.splice(idx, 1);
  if (exs.length) delete exs[exs.length - 1].ss;
  return removed ?? null;
}

export const hasLogged = (se: SessionEx): boolean => se.sets.some((s) => s.done);

export const hasVideo = (se: SessionEx): boolean => se.sets.some((s) => (s.vids?.length ?? 0) > 0);

export const hasSessionActivity = (s: LiftSession): boolean => s.exs.some((e) => hasLogged(e) || hasVideo(e));

export const isSessionStarted = (s: LiftSession): boolean => !!s.started || hasSessionActivity(s);

export const isSessionPaused = (s: LiftSession): boolean => !!s.started && s.status === 'active' && s.pausedAt != null;

export function elapsedSessionSec(s: LiftSession, now = Date.now()): number {
  if (!isSessionStarted(s)) return 0;
  const end = s.endMs ?? s.pausedAt ?? now;
  return Math.max(0, (end - s.startMs - (s.pausedMs ?? 0)) / 1000);
}

/**
 * Seconds elapsed since the most recent completed set check in `s` (`st.at`).
 * Resets to 0 on every check, freezes if paused, and returns `null` if no set
 * has been checked yet or the session has ended.
 */
export function secondsSinceLastSet(s: LiftSession, now = Date.now()): number | null {
  if (s.endMs != null) return null;
  let lastAt = 0;
  for (const se of s.exs) {
    for (const st of se.sets) {
      if (st.done && st.at != null && st.at > lastAt) lastAt = st.at;
    }
  }
  if (!lastAt) return null;
  const end = s.pausedAt ?? now;
  return Math.max(0, Math.floor((end - lastAt) / 1000));
}

/** Starts an unstarted workout clock from zero (`startMs = now`). */
export function startSessionClock(s: LiftSession, now = Date.now(), manual = false): boolean {
  if (manual) s.manualStart = true;
  if (s.started) return false;
  s.startMs = now;
  s.started = true;
  delete s.pausedAt;
  delete s.pausedMs;
  return true;
}

export function pauseSessionClock(s: LiftSession, now = Date.now()): boolean {
  if (!isSessionStarted(s) || s.status !== 'active' || s.pausedAt != null) return false;
  s.pausedAt = now;
  return true;
}

export function resumeSessionClock(s: LiftSession, now = Date.now()): boolean {
  if (s.pausedAt == null) return false;
  s.pausedMs = (s.pausedMs ?? 0) + Math.max(0, now - s.pausedAt);
  s.pausedAt = null;
  return true;
}

/** Resets the workout clock back to unstarted preview (`startMs = now`) when auto-started by check only and nothing remains logged or video-linked. */
export function resetSessionClock(s: LiftSession, now = Date.now()): boolean {
  if (hasSessionActivity(s) || s.manualStart) return false;
  s.started = false;
  s.startMs = now;
  delete s.pausedAt;
  delete s.pausedMs;
  return true;
}

/**
 * Sets the elapsed duration of an active or finished strength session to `targetSec` without
 * mutating `LiftSet.at` timestamps (preserving Gym Cam DVR tape markers).
 */
export function setSessionElapsedSec(s: LiftSession, targetSec: number, now = Date.now()): boolean {
  if (!Number.isFinite(targetSec) || targetSec < 0) return false;
  const targetMs = Math.max(0, Math.round(targetSec * 1000));
  if (s.status === 'done') {
    const refEnd = s.endMs ?? now;
    s.endMs = refEnd;
    delete s.pausedAt;
    const wallMs = Math.max(0, refEnd - s.startMs);
    if (targetMs <= wallMs) {
      const paused = wallMs - targetMs;
      if (paused > 0) s.pausedMs = paused;
      else delete s.pausedMs;
    } else {
      delete s.pausedMs;
      s.endMs = s.startMs + targetMs;
    }
    return true;
  }
  if (!isSessionStarted(s)) {
    if (targetMs === 0) return false;
    s.started = true;
    s.manualStart = true;
    s.startMs = now - targetMs;
    delete s.pausedAt;
    delete s.pausedMs;
    return true;
  }
  s.started = true;
  if (targetMs > 0) s.manualStart = true;
  const refEnd = s.pausedAt ?? now;
  const wallMs = Math.max(0, refEnd - s.startMs);
  if (targetMs <= wallMs) {
    const paused = wallMs - targetMs;
    if (paused > 0) s.pausedMs = paused;
    else delete s.pausedMs;
  } else {
    delete s.pausedMs;
    s.startMs = refEnd - targetMs;
  }
  return true;
}

/**
 * Estimates true active lifting duration (seconds) by collapsing long gaps between logged sets
 * (`> gapThresholdSec` -> `gapReplacementSec`) and dropping trailing forgotten-to-pause idle time.
 */
export function estimateActiveSessionSec(
  s: LiftSession,
  now = Date.now(),
  gapThresholdSec = 900,
  gapReplacementSec = 120,
): number | null {
  const refEnd = s.endMs ?? s.pausedAt ?? now;
  const ts: number[] = [];
  for (const se of s.exs) {
    for (const st of se.sets) {
      if (st.done && st.at != null && st.at >= s.startMs && st.at <= refEnd) ts.push(st.at);
    }
  }
  if (ts.length === 0) return null;
  ts.sort((a, b) => a - b);
  let total = 0;
  const d0 = Math.max(0, (ts[0] - s.startMs) / 1000);
  total += d0 > gapThresholdSec ? gapReplacementSec : d0;
  for (let i = 0; i < ts.length - 1; i++) {
    const d = Math.max(0, (ts[i + 1] - ts[i]) / 1000);
    total += d > gapThresholdSec ? gapReplacementSec : d;
  }
  const dt = Math.max(0, (refEnd - ts[ts.length - 1]) / 1000);
  total += dt > gapThresholdSec ? 0 : dt;
  return Math.max(0, Math.round(total));
}

export interface SupersetSpan {
  start: number;
  end: number;
  ssIdx: number | null;
}

/** Group consecutive exercises linked by `ss: true`; ssIdx increments 0, 1, 2… across superset groups. */
export function supersetGroups(exs: { ss?: boolean }[]): SupersetSpan[] {
  const out: SupersetSpan[] = [];
  let ssCount = 0;
  for (let i = 0; i < exs.length; ) {
    let j = i;
    while (exs[j].ss && j + 1 < exs.length) j++;
    out.push({ start: i, end: j, ssIdx: j > i ? ssCount++ : null });
    i = j + 1;
  }
  return out;
}

// ---------- superset labelling (1A, 1B, 2 ...) ----------
export function labels(exs: { ss?: boolean }[]): string[] {
  const out: string[] = [];
  let group = 0;
  for (let i = 0; i < exs.length; ) {
    group++;
    let j = i;
    while (exs[j].ss && j + 1 < exs.length) j++;
    if (j === i) out.push(String(group));
    else for (let k = i; k <= j; k++) out.push(`${group}${String.fromCharCode(65 + k - i)}`);
    i = j + 1;
  }
  return out;
}

/** True when logging a set on `exs[i]` should skip the rest timer (still mid-superset). */
export const midSuperset = (exs: SessionEx[], i: number): boolean => !!exs[i]?.ss && i + 1 < exs.length;

/** Effective auto-rest state for card `i` (session override -> mid-superset off default -> exercise row -> global). */
export function effectiveRestAuto(exs: SessionEx[], i: number, rowRestAuto: boolean | undefined, globalRestAuto: boolean): boolean {
  const se = exs[i];
  if (!se) return false;
  if (se.restAuto !== undefined) return se.restAuto;
  if (midSuperset(exs, i)) return false;
  if (rowRestAuto !== undefined) return rowRestAuto;
  return globalRestAuto;
}

// ---------- finishing ----------
/** Returns remaining unlogged working exercises & set counts for explicit finish-time make-up scheduling. */
export function collectUnfinishedItems(s: LiftSession): { exId: string; sets: number; ss?: boolean }[] {
  const out: { exId: string; sets: number; ss?: boolean }[] = [];
  for (const e of s.exs) {
    const left = e.sets.filter((x) => !x.done && x.kind !== 'w').length;
    if (left > 0) out.push({ exId: e.exId, sets: left, ...(e.ss ? { ss: true } : {}) });
  }
  if (out.length) delete out[out.length - 1].ss;
  return out;
}

/** Drops unlogged sets and empty exercises when finishing a lift session (never marks sets as skipped). */
export function pruneUnlogged(s: LiftSession): number {
  let dropped = 0;
  for (const e of s.exs) {
    const keep = e.sets.filter((x) => x.done);
    dropped += e.sets.length - keep.length;
    e.sets = keep;
  }
  delete s.skipped;
  for (let i = s.exs.length - 1; i >= 0; i--) {
    if (s.exs[i].sets.length === 0) removeExerciseAt(s.exs, i);
  }
  if (s.exs.length) delete s.exs[s.exs.length - 1].ss;
  return dropped;
}

export const unloggedCount = (s: LiftSession): number => s.exs.reduce((n, e) => n + e.sets.filter((x) => !x.done).length, 0);

/** Routine reshaped from a finished session (set counts = logged working sets). */
export function routineFromSession(s: LiftSession, name: string, order: number): Routine {
  return {
    id: uid(),
    name,
    createdMs: Date.now(),
    order,
    items: s.exs.map((e) => ({ exId: e.exId, sets: Math.max(1, e.sets.filter((x) => x.kind !== 'w').length), ...(e.ss ? { ss: true } : {}) })),
  };
}

/** URL that locates a linked clip in Google Drive (direct share URL, timestamp query, or exact filename). */
export function driveUrlFor(meta: Pick<VideoMeta, 'fileName' | 'uri' | 'driveQuery' | 'source'>): string | null {
  if (meta.uri && /^https?:\/\//i.test(meta.uri)) return meta.uri;
  const q = meta.driveQuery || meta.fileName;
  if (q) return `https://drive.google.com/drive/search?q=${encodeURIComponent(q)}`;
  return null;
}

export const DEFAULT_FALLBACK_CAM = 'Rack Cam';
export const DEFAULT_CAM_OPTIONS = [
  'Rack Cam',
  'Smith Cam',
  'Fly Machine Cam',
  'Leg Machine Cam',
] as const;

export function normalizeCamList(raw?: readonly string[] | string | null): string[] {
  if (!raw) return [];
  const arr = typeof raw === 'string' ? [raw] : raw;
  const out: string[] = [];
  const seen = new Set<string>();
  for (const item of arr) {
    const clean = typeof item === 'string' ? item.trim() : '';
    const low = clean.toLowerCase();
    if (!clean || low === 'auto' || low === 'smith wide') continue;
    if (seen.has(low)) continue;
    seen.add(low);
    out.push(clean);
  }
  return out;
}

/**
 * Equipment-based default cameras for any exercise without an explicit override.
 * Never returns empty (`['Rack Cam']` ultimate fallback); rear-delt fly never maps to Chest Fly Cam.
 */
export function defaultCamsForExercise(
  ex: Partial<Pick<Exercise, 'id' | 'name' | 'equip'>>,
  availableCameras?: readonly string[],
): string[] {
  const id = (ex.id ?? '').toLowerCase();
  const name = ex.name ?? '';
  const equip = ex.equip ?? 'other';
  let cams: string[];
  if (
    id === 'chest-fly-machine'
    || (equip === 'machine' && /\b(?:fly|pec\s*deck)\b/i.test(name) && !/\b(?:rear[\s-]*delt|reverse)\b/i.test(name))
  ) {
    cams = ['Fly Machine Cam'];
  } else if (equip === 'machine' && /\bleg\s*(?:ext(?:ension)?|curl)\b/i.test(name)) {
    cams = ['Leg Machine Cam'];
  } else if (id === 'pull-up' || id === 'chin-up' || /\b(?:pull[\s-]*up|chin[\s-]*up|pullup|chinup)\b/i.test(name)) {
    cams = ['Smith Cam'];
  } else if (equip === 'smith' || /\bsmith\b/i.test(name)) {
    cams = ['Smith Cam'];
  } else if (id === 'rear-delt-fly' || id === 'reverse-pec-deck' || /\b(?:rear[\s-]*delt|reverse[\s-]*pec)\b/i.test(name)) {
    cams = [DEFAULT_FALLBACK_CAM];
  } else if (equip === 'db') {
    cams = ['Rack Cam'];
  } else {
    cams = [DEFAULT_FALLBACK_CAM];
  }
  if (availableCameras && availableCameras.length > 0) {
    const matched = cams
      .map((c) => availableCameras.find((a) => a.toLowerCase() === c.toLowerCase()))
      .filter((c): c is string => !!c);
    if (matched.length > 0) return matched;
    const fb = availableCameras.find((a) => a.toLowerCase() === DEFAULT_FALLBACK_CAM.toLowerCase()) ?? availableCameras[0];
    return [fb];
  }
  return cams;
}

/** Mandatory resolved camera list (1+ cameras): session override > saved ExRow > equipment default > Rack Cam. */
export function camsForExercise(
  ex: Partial<Pick<Exercise, 'id' | 'name' | 'equip'>>,
  row?: Pick<ExRow, 'cams' | 'camPref'> | null,
  sessionEx?: Pick<SessionEx, 'cams' | 'camPref'> | null,
  availableCameras?: readonly string[],
): string[] {
  const fromSess = normalizeCamList(sessionEx?.cams);
  const fromSessLegacy = normalizeCamList(sessionEx?.camPref);
  const fromRow = normalizeCamList(row?.cams);
  const fromRowLegacy = normalizeCamList(row?.camPref);
  const raw =
    fromSess.length ? fromSess :
    fromSessLegacy.length ? fromSessLegacy :
    fromRow.length ? fromRow :
    fromRowLegacy.length ? fromRowLegacy :
    defaultCamsForExercise(ex);
  if (availableCameras && availableCameras.length > 0) {
    const matched = raw
      .map((c) => availableCameras.find((a) => a.toLowerCase() === c.toLowerCase()))
      .filter((c): c is string => !!c);
    if (matched.length > 0) return matched;
    const fb = availableCameras.find((a) => a.toLowerCase() === DEFAULT_FALLBACK_CAM.toLowerCase()) ?? availableCameras[0];
    return [fb];
  }
  return raw.length ? raw : [DEFAULT_FALLBACK_CAM];
}

/** Smart primary station default inferred from exercise equipment and name. */
export function inferredCamForExercise(
  ex: Partial<Pick<Exercise, 'id' | 'name' | 'equip'>>,
  availableCameras?: readonly string[],
): string {
  return defaultCamsForExercise(ex, availableCameras)[0] ?? DEFAULT_FALLBACK_CAM;
}

/** Resolved primary camera for an exercise: session override > persisted ExRow > smart default > Rack Cam. */
export function preferredCamForExercise(
  ex: Partial<Pick<Exercise, 'id' | 'name' | 'equip'>>,
  row?: Pick<ExRow, 'cams' | 'camPref'> | null,
  sessionCamPref?: string,
  availableCameras?: readonly string[],
): string {
  return camsForExercise(ex, row, sessionCamPref ? { camPref: sessionCamPref } : undefined, availableCameras)[0] ?? DEFAULT_FALLBACK_CAM;
}

/**
 * Toggles `clicked` in an exercise's ordered camera list while preserving `current[0]` (Primary Cam).
 * Removing the current Primary Cam promotes the next selected camera; removing the last remaining camera returns `null`.
 */
export function toggleAssignedCam(current: readonly string[], clicked: string): string[] | null {
  const clean = clicked.trim();
  if (!clean) return normalizeCamList(current);
  const list = normalizeCamList(current);
  const idx = list.findIndex((c) => c.toLowerCase() === clean.toLowerCase());
  if (idx >= 0) {
    if (list.length <= 1) return null;
    return list.filter((_, i) => i !== idx);
  }
  return [...list, clean];
}

/** Moves `primary` to index 0 (Primary Cam) while keeping all other selected cameras in order. */
export function setPrimaryCam(current: readonly string[], primary: string): string[] {
  const clean = primary.trim();
  const list = normalizeCamList(current);
  if (!clean) return list;
  const hit = list.find((c) => c.toLowerCase() === clean.toLowerCase()) ?? clean;
  const rest = list.filter((c) => c.toLowerCase() !== hit.toLowerCase());
  return [hit, ...rest];
}
