/** Pure helpers for Gym Cam burst selection and tape scrubbing timelines. */

import type { GymCamSavedClip, GymCamTimeline } from './gymCam';
import { labels, supersetGroups } from './logic';

/** Returns the index of the most recent burst ending at/before `checkedMs + 5s`, falling back to closest overall. */
export function pickNearestBurstIndex(
  bursts: readonly { startMs: number; endMs: number }[],
  checkedMs: number,
): number {
  if (!bursts.length) return -1;
  let bestPriorIdx = -1;
  let bestPriorEnd = -Infinity;
  let fallbackIdx = 0;
  let fallbackDiff = Infinity;

  for (let i = 0; i < bursts.length; i++) {
    const end = bursts[i].endMs;
    if (end <= checkedMs + 5000 && end >= bestPriorEnd) {
      bestPriorEnd = end;
      bestPriorIdx = i;
    }
    const diff = Math.abs(end - checkedMs);
    if (diff < fallbackDiff) {
      fallbackDiff = diff;
      fallbackIdx = i;
    }
  }
  return bestPriorIdx >= 0 ? bestPriorIdx : fallbackIdx;
}

/** Computes visible `[winStart, winEnd]` ms window centered on `focusMs` for `5m` / `15m` / `All` zoom. */
export function computeScrubWindow(
  minMs: number,
  maxMs: number,
  focusMs: number,
  zoomMin: number | null,
): { winStart: number; winEnd: number } {
  const lo = Math.min(minMs, maxMs);
  const hi = Math.max(lo + 2000, maxMs);
  if (zoomMin == null || hi - lo <= zoomMin * 60_000) {
    return { winStart: lo, winEnd: hi };
  }
  const span = zoomMin * 60_000;
  const half = Math.round(span / 2);
  const winStart = Math.max(lo, Math.min(hi - span, focusMs - half));
  return { winStart, winEnd: Math.min(hi, winStart + span) };
}

/** Computes zoomed `[winStart, winEnd]` ms range expanding IN/OUT trim markers across the full scrub rail. */
export function computeClipZoomWindow(
  minMs: number,
  maxMs: number,
  inMs: number,
  outMs: number,
  mode: 'in_set' | 'both_set',
): { winStart: number; winEnd: number } {
  const lo = Math.min(minMs, maxMs);
  const hi = Math.max(lo + 2000, maxMs);
  const cIn = Math.max(lo, Math.min(hi, Math.min(inMs, outMs)));
  const cOut = Math.max(Math.min(hi, cIn + 2000), Math.min(hi, Math.max(inMs, outMs)));
  const span = Math.max(3_000, cOut - cIn);
  if (mode === 'in_set') {
    const winStart = Math.max(lo, cIn - 8_000);
    const winEnd = Math.min(hi, Math.max(cOut + 20_000, cIn + Math.max(75_000, Math.round(span * 1.6))));
    return { winStart, winEnd: Math.max(winStart + 4_000, winEnd) };
  }
  const pad = Math.min(15_000, Math.max(4_000, Math.round(span * 0.14)));
  const winStart = Math.max(lo, cIn - pad);
  const winEnd = Math.min(hi, cOut + pad);
  return { winStart, winEnd: Math.max(winStart + 4_000, winEnd) };
}

/** Updates clip IN/OUT marker from `cursorMs`, enforcing a valid `[3s .. 120s]` clip span inside `[minMs, maxMs]`. */
export function applyClipMarker(
  inMs: number,
  outMs: number,
  cursorMs: number,
  side: 'in' | 'out',
  minMs: number,
  maxMs: number,
): { inMs: number; outMs: number } {
  const lo = Math.min(minMs, maxMs);
  const hi = Math.max(lo + 3000, maxMs);
  const cur = Math.max(lo, Math.min(hi, Math.round(cursorMs)));
  if (side === 'in') {
    const nextIn = Math.min(cur, hi - 3000);
    let nextOut = outMs;
    if (nextOut < nextIn + 3000 || nextOut - nextIn > 120_000) {
      nextOut = Math.min(hi, Math.max(nextIn + 3000, nextIn + 45_000));
    }
    return { inMs: nextIn, outMs: nextOut };
  }
  const nextOut = Math.max(cur, lo + 3000);
  let nextIn = inMs;
  if (nextIn > nextOut - 3000 || nextOut - nextIn > 120_000) {
    nextIn = Math.max(lo, Math.min(nextOut - 3000, nextOut - 45_000));
  }
  return { inMs: nextIn, outMs: nextOut };
}

/** Short display label (`"Rack Cam"` -> `"Rack"`, `"Smith Cam"` -> `"Smith"`). */
export function shortCamLabel(name: string): string {
  return name.trim().replace(/\s+cam$/i, '') || name;
}

/** Compact summary highlighting Primary Cam (`cams[0]`) with ★ when 2+ cameras are assigned. */
export function formatCamListSummary(cams: readonly string[]): string {
  const labels = cams.map(shortCamLabel).filter(Boolean);
  if (labels.length <= 1) return labels[0] ?? '';
  return `★ ${labels[0]} + ${labels.slice(1).join(' + ')}`;
}

/** Formats relative offset between `targetMs` and set check time `checkedMs`. */
export function fmtRelativeToCheck(targetMs: number, checkedMs: number): string {
  const dSec = Math.round((checkedMs - targetMs) / 1000);
  if (Math.abs(dSec) <= 3) return 'right at ✓';
  const abs = Math.abs(dSec);
  const m = Math.floor(abs / 60);
  const s = abs % 60;
  const span = m > 0 ? (s ? `${m}m ${s}s` : `${m}m`) : `${abs}s`;
  return dSec > 0 ? `${span} before ✓` : `${span} after ✓`;
}

/** Binary-searches sorted tape frames by `tsMs` and returns index closest to `targetMs` (tie-breaks lower). */
export function findNearestFrameIndex(frames: readonly { tsMs: number }[], targetMs: number): number {
  const n = frames.length;
  if (n === 0) return -1;
  if (n === 1) return 0;
  if (targetMs <= frames[0].tsMs) return 0;
  if (targetMs >= frames[n - 1].tsMs) return n - 1;
  let lo = 0;
  let hi = n - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (frames[mid].tsMs < targetMs) lo = mid + 1;
    else hi = mid;
  }
  if (lo > 0) {
    const dPrev = Math.abs(targetMs - frames[lo - 1].tsMs);
    const dCur = Math.abs(frames[lo].tsMs - targetMs);
    if (dPrev <= dCur) return lo - 1;
  }
  return lo;
}

/** Computes percentage progress, elapsed seconds, and total seconds inside a burst `[startMs, endMs]`. */
export function burstScrubPosition(
  startMs: number,
  endMs: number,
  cursorMs: number,
): { pct: number; elapsedSec: number; totalSec: number } {
  const lo = Math.min(startMs, endMs);
  const hi = Math.max(lo + 1000, endMs);
  const clamped = Math.max(lo, Math.min(hi, cursorMs));
  return {
    pct: ((clamped - lo) / (hi - lo)) * 100,
    elapsedSec: Math.max(0, Math.round((clamped - lo) / 1000)),
    totalSec: Math.max(1, Math.round((hi - lo) / 1000)),
  };
}

/** Returns the next frame index (wrapping at the end) for inline burst fast-preview playback. */
export function nextBurstPlayIndex(frames: readonly { tsMs: number }[], currentCursorMs: number): number {
  if (!frames.length) return -1;
  const cur = findNearestFrameIndex(frames, currentCursorMs);
  return (cur + 1) % frames.length;
}

const DAY_MS = 86_400_000;

/** Returns true while a Gym-Cam clip/session timestamp is still within OptiPlex tape retention (`retentionDays`). */
export function isTapeWithinRetention(
  refMs: number | null | undefined,
  retentionDays = 14,
  nowMs = Date.now(),
): boolean {
  if (refMs == null || !Number.isFinite(refMs) || refMs <= 0) return false;
  const days = Math.max(1, Number.isFinite(retentionDays) ? retentionDays : 14);
  return nowMs - refMs < days * DAY_MS;
}

/** Whole remaining days (rounded up, min 0) before raw 2-week tape auto-prunes on OptiPlex. */
export function tapeDaysRemaining(
  refMs: number | null | undefined,
  retentionDays = 14,
  nowMs = Date.now(),
): number {
  if (refMs == null || !Number.isFinite(refMs) || refMs <= 0) return 0;
  const days = Math.max(1, Number.isFinite(retentionDays) ? retentionDays : 14);
  return Math.max(0, Math.ceil((refMs + days * DAY_MS - nowMs) / DAY_MS));
}

export interface CoachAngleOption {
  camera: string;
  label: string;
  kind: 'primary' | 'saved' | 'tape';
}

/** Builds deduplicated, configured-order angle switcher options across primary, saved siblings, and raw tape. */
export function buildCoachAngleOptions(opts: {
  primaryCamera?: string;
  savedSiblingCameras?: readonly string[];
  tapeCameras?: readonly string[];
  configuredCameras?: readonly string[];
}): CoachAngleOption[] {
  const clean = (s?: string): string => (s ?? '').trim();
  const primary = clean(opts.primaryCamera);
  const savedSet = new Set<string>();
  const availSet = new Set<string>();

  if (primary) availSet.add(primary);
  for (const raw of opts.savedSiblingCameras ?? []) {
    const cam = clean(raw);
    if (cam) {
      savedSet.add(cam);
      availSet.add(cam);
    }
  }
  for (const raw of opts.tapeCameras ?? []) {
    const cam = clean(raw);
    if (cam) availSet.add(cam);
  }
  if (!availSet.size) return [];

  const ordered: string[] = [];
  const seen = new Set<string>();
  const push = (cam: string): void => {
    if (!cam || !availSet.has(cam) || seen.has(cam)) return;
    seen.add(cam);
    ordered.push(cam);
  };

  for (const raw of opts.configuredCameras ?? []) push(clean(raw));
  push(primary);
  for (const raw of opts.savedSiblingCameras ?? []) push(clean(raw));
  for (const raw of opts.tapeCameras ?? []) push(clean(raw));

  return ordered.map((camera) => ({
    camera,
    label: shortCamLabel(camera),
    kind: camera === primary ? 'primary' : savedSet.has(camera) ? 'saved' : 'tape',
  }));
}

export interface ReplayableClipView {
  id: string;
  camera?: string;
  lanUrl?: string;
}

/**
 * Returns the deduplicated, preferred-order list of recorded Gym-Cam views for a set
 * (keeping only clips with a playable `lanUrl`, letting the newest clip win per camera).
 */
export function orderedRecordedViews<T extends ReplayableClipView>(
  clips: readonly T[],
  preferredCameras?: readonly string[],
): T[] {
  const byKey = new Map<string, T>();
  const keyOrder: string[] = [];
  for (const clip of clips) {
    if (!clip?.lanUrl?.trim()) continue;
    const camKey = (clip.camera ?? '').trim().toLowerCase() || `id:${clip.id}`;
    if (!byKey.has(camKey)) keyOrder.push(camKey);
    byKey.set(camKey, clip);
  }
  const out: T[] = [];
  const used = new Set<string>();
  for (const rawCam of preferredCameras ?? []) {
    const key = rawCam.trim().toLowerCase();
    if (!key || used.has(key)) continue;
    const hit = byKey.get(key);
    if (hit) {
      used.add(key);
      out.push(hit);
    }
  }
  for (const key of keyOrder) {
    if (used.has(key)) continue;
    const hit = byKey.get(key);
    if (hit) {
      used.add(key);
      out.push(hit);
    }
  }
  return out;
}

/**
 * Picks the next recorded view after the currently replaying clip/camera (wrapping around).
 * Returns `null` when fewer than 2 distinct recorded views exist.
 */
export function nextRecordedView<T extends ReplayableClipView>(
  clips: readonly T[],
  current: { id?: string; camera?: string },
  preferredCameras?: readonly string[],
): { next: T; index: number; total: number } | null {
  const views = orderedRecordedViews(clips, preferredCameras);
  if (views.length < 2) return null;
  const curId = current.id ?? '';
  const curCam = (current.camera ?? '').trim().toLowerCase();
  let curIdx = curId ? views.findIndex((v) => v.id === curId) : -1;
  if (curIdx < 0 && curCam) {
    curIdx = views.findIndex((v) => (v.camera ?? '').trim().toLowerCase() === curCam);
  }
  const nextIdx = curIdx >= 0 ? (curIdx + 1) % views.length : 0;
  return { next: views[nextIdx], index: nextIdx, total: views.length };
}

/**
 * Orders Gym-Cam sheet switcher pills with the exercise's Primary Cam (`assigned[0]`) first,
 * followed by any other assigned angles and then remaining station cameras (deduplicated).
 */
export function orderSheetCameras(
  assigned: readonly string[],
  available: readonly string[],
): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  const push = (raw?: string): void => {
    const cam = (raw ?? '').trim();
    if (!cam) return;
    const key = cam.toLowerCase();
    if (seen.has(key)) return;
    seen.add(key);
    out.push(cam);
  };
  for (const c of assigned) push(c);
  for (const c of available) push(c);
  return out;
}

export interface ClaimedClipRange {
  setId: string;
  startMs: number;
  endMs: number;
}

export interface SetSearchContext {
  targetSetId: string;
  checkedMs: number;
  windowStartMs: number;
  windowEndMs: number;
  batchSize: number;
  batchIndex: number;
  batchSetIds: string[];
  unattachedBatchSetIds: string[];
  claimedRanges: ClaimedClipRange[];
}

export interface SetCandidateLike {
  startMs: number;
  endMs: number;
}

export interface CandidateMatchResult<T extends SetCandidateLike> {
  selectedIdx: number;
  claimedFlags: boolean[];
  batchMatches: { setId: string; candidate: T }[];
}

const BATCH_CHECK_GAP_MS = 20_000;

/**
 * Computes search window bounds, batch-check grouping (e.g. `✓✓` or rapid check-check-check <= 20s apart),
 * and already-claimed clip intervals for attaching missed clips to an unrecorded set.
 */
export function computeSetSearchContext(
  session: {
    startMs: number;
    endMs: number | null;
    exs: readonly {
      sets: readonly { id: string; done: boolean; at?: number; vids?: readonly string[] }[];
    }[];
  },
  se: {
    sets: readonly { id: string; done: boolean; at?: number; vids?: readonly string[] }[];
  },
  setIdx: number,
  clockOffsetMs = 0,
  videosById?: { get: (id: string) => { clipStartMs?: number; clipEndMs?: number; durationSec?: number } | undefined },
): SetSearchContext {
  const target = se.sets[setIdx] ?? se.sets[0];
  const fallbackNow = session.endMs ?? session.startMs;
  const rawChecked = target?.at ?? fallbackNow;

  // Group contiguous done sets in `se.sets` whose `at` timestamps fall within <= 20s of neighbors
  const doneIndices: number[] = [];
  for (let i = 0; i < se.sets.length; i++) {
    const st = se.sets[i];
    if (st.done && st.at != null) doneIndices.push(i);
  }
  let groupIndices: number[] = [];
  if (target?.done && target.at != null && doneIndices.includes(setIdx)) {
    const pos = doneIndices.indexOf(setIdx);
    let lo = pos;
    while (lo > 0 && Math.abs((se.sets[doneIndices[lo]].at ?? 0) - (se.sets[doneIndices[lo - 1]].at ?? 0)) <= BATCH_CHECK_GAP_MS) {
      lo--;
    }
    let hi = pos;
    while (hi + 1 < doneIndices.length && Math.abs((se.sets[doneIndices[hi + 1]].at ?? 0) - (se.sets[doneIndices[hi]].at ?? 0)) <= BATCH_CHECK_GAP_MS) {
      hi++;
    }
    groupIndices = doneIndices.slice(lo, hi + 1);
  } else if (target) {
    groupIndices = [setIdx];
  }

  const batchAts = groupIndices.map((idx) => se.sets[idx]?.at ?? rawChecked);
  const batchMinAt = batchAts.length ? Math.min(...batchAts) : rawChecked;
  const batchMaxAt = batchAts.length ? Math.max(...batchAts) : rawChecked;
  const batchSetIds = groupIndices.map((idx) => se.sets[idx].id);
  const batchIndex = Math.max(0, groupIndices.indexOf(setIdx));
  const unattachedBatchSetIds = groupIndices
    .map((idx) => se.sets[idx])
    .filter((st) => st && (!st.vids || st.vids.length === 0))
    .map((st) => st.id);

  let prevAnchorAt = 0;
  for (const ex of session.exs) {
    for (const st of ex.sets) {
      if (!st.done || st.at == null) continue;
      if (st.at < batchMinAt - BATCH_CHECK_GAP_MS && st.at > prevAnchorAt) {
        prevAnchorAt = st.at;
      }
    }
  }
  const windowStartMs = (prevAnchorAt > 0 ? prevAnchorAt : Math.max(0, session.startMs - 30_000)) + clockOffsetMs;
  const windowEndMs = batchMaxAt + clockOffsetMs + 10_000;

  const claimedRanges: ClaimedClipRange[] = [];
  if (videosById) {
    for (const ex of session.exs) {
      for (const st of ex.sets) {
        if (!target || st.id === target.id || !st.vids?.length) continue;
        for (const vidId of st.vids) {
          const vm = videosById.get(vidId);
          if (!vm || vm.clipStartMs == null) continue;
          const endMs = vm.clipEndMs ?? (vm.clipStartMs + Math.max(3, vm.durationSec ?? 20) * 1000);
          claimedRanges.push({ setId: st.id, startMs: vm.clipStartMs, endMs });
        }
      }
    }
  }

  return {
    targetSetId: target?.id ?? '',
    checkedMs: rawChecked + clockOffsetMs,
    windowStartMs: Math.min(windowStartMs, windowEndMs),
    windowEndMs: Math.max(windowStartMs + 1000, windowEndMs),
    batchSize: Math.max(1, batchSetIds.length),
    batchIndex,
    batchSetIds,
    unattachedBatchSetIds,
    claimedRanges,
  };
}

function isCandidateClaimed(c: SetCandidateLike, claimed: readonly ClaimedClipRange[]): boolean {
  const dur = Math.max(1000, c.endMs - c.startMs);
  for (const r of claimed) {
    const ov = Math.min(c.endMs, r.endMs) - Math.max(c.startMs, r.startMs);
    if (ov > dur * 0.5) return true;
  }
  return false;
}

/**
 * Matches sorted detected set candidates against `SetSearchContext`, skipping already-claimed ranges
 * and mapping N-set batches 1-to-1 in chronological order.
 */
export function pickCandidateForSet<T extends SetCandidateLike>(
  candidates: readonly T[],
  ctx: SetSearchContext,
): CandidateMatchResult<T> {
  if (!candidates.length) {
    return { selectedIdx: -1, claimedFlags: [], batchMatches: [] };
  }
  const claimedFlags = candidates.map((c) => isCandidateClaimed(c, ctx.claimedRanges));
  const inWindowIndices: number[] = [];
  for (let i = 0; i < candidates.length; i++) {
    if (claimedFlags[i]) continue;
    const c = candidates[i];
    if (c.endMs >= ctx.windowStartMs && c.startMs <= ctx.windowEndMs) {
      inWindowIndices.push(i);
    }
  }

  if (ctx.batchSize > 1) {
    const pool = inWindowIndices.length
      ? inWindowIndices
      : candidates.map((_, i) => i).filter((i) => !claimedFlags[i]);
    const unattachedIds = ctx.unattachedBatchSetIds.length
      ? ctx.unattachedBatchSetIds
      : ctx.batchSetIds;
    let selectedIdx = -1;
    if (pool.length >= ctx.batchSize && inWindowIndices.length >= ctx.batchSize) {
      const slice = pool.slice(pool.length - ctx.batchSize);
      selectedIdx = slice[Math.min(ctx.batchIndex, slice.length - 1)] ?? pool[0];
    } else if (pool.length) {
      const unattachedSlot = unattachedIds.indexOf(ctx.targetSetId);
      const slotIdx = unattachedSlot >= 0 ? unattachedSlot : ctx.batchIndex;
      if (pool.length >= unattachedIds.length) {
        const tail = pool.slice(pool.length - unattachedIds.length);
        selectedIdx = tail[Math.min(slotIdx, tail.length - 1)] ?? pool[0];
      } else {
        selectedIdx = pool[Math.min(slotIdx, pool.length - 1)] ?? pool[0];
      }
    } else {
      selectedIdx = pickNearestBurstIndex(candidates, ctx.checkedMs);
    }

    const batchMatches: { setId: string; candidate: T }[] = [];
    if (unattachedIds.length > 0 && pool.length >= unattachedIds.length) {
      const matchedSlice = pool.slice(pool.length - unattachedIds.length);
      for (let k = 0; k < unattachedIds.length; k++) {
        batchMatches.push({ setId: unattachedIds[k], candidate: candidates[matchedSlice[k]] });
      }
    }
    return { selectedIdx, claimedFlags, batchMatches };
  }

  // Single-set match: prefer unclaimed candidates inside [windowStartMs, windowEndMs]
  const pool = inWindowIndices.length
    ? inWindowIndices
    : candidates.map((_, i) => i).filter((i) => !claimedFlags[i]);
  if (pool.length) {
    const subCands = pool.map((idx) => candidates[idx]);
    const localBest = pickNearestBurstIndex(subCands, ctx.checkedMs);
    const selectedIdx = localBest >= 0 ? pool[localBest] : pool[0];
    return { selectedIdx, claimedFlags, batchMatches: [] };
  }
  return {
    selectedIdx: pickNearestBurstIndex(candidates, ctx.checkedMs),
    claimedFlags,
    batchMatches: [],
  };
}

export type ClipSoundMode = 'baked' | 'preview' | 'checking' | 'unavailable';

export interface ClipSoundStateInput {
  hasBaked: boolean;
  legacyMaybe: boolean;
  tapeAvail: boolean;
  tapeAudioAvail: boolean;
  tapeChecked: boolean;
  gymCamOnline: boolean;
  withinRetention: boolean;
  hasTimestamp?: boolean;
  daysLeft: number;
  viewIsPreview: boolean;
  soundPreviewOn?: boolean;
}

export interface ClipSoundState {
  mode: ClipSoundMode;
  disabled: boolean;
  label: string;
  unavailableReason: string;
  showExpiryBanner: boolean;
  canBake: boolean;
}

/** Resolves Coach View `🔊 Sound` button state, disable reason, and 14-day preview warning. */
export function resolveClipSoundState(input: ClipSoundStateInput): ClipSoundState {
  if (input.hasBaked || input.legacyMaybe) {
    return {
      mode: 'baked',
      disabled: false,
      label: '🔊 Sound',
      unavailableReason: '',
      showExpiryBanner: false,
      canBake: false,
    };
  }
  if (input.tapeAvail && input.tapeAudioAvail) {
    const showExpiryBanner = !!input.soundPreviewOn;
    return {
      mode: 'preview',
      disabled: false,
      label: '🔊 Sound',
      unavailableReason: '',
      showExpiryBanner,
      canBake: showExpiryBanner && !input.viewIsPreview,
    };
  }
  const hasTs = input.hasTimestamp !== false;
  if (input.gymCamOnline && input.withinRetention && hasTs && !input.tapeChecked) {
    return {
      mode: 'checking',
      disabled: true,
      label: '🔊 …',
      unavailableReason: 'Checking OptiPlex room audio…',
      showExpiryBanner: false,
      canBake: false,
    };
  }
  let unavailableReason = 'No room audio recorded for this clip';
  if (!hasTs) {
    unavailableReason = 'No room audio recorded for this clip';
  } else if (!input.withinRetention) {
    unavailableReason = 'Room audio expired (>14d) — clip was saved silent';
  } else if (!input.gymCamOnline) {
    unavailableReason = 'Connect to Gym Wi-Fi to preview room audio';
  }
  return {
    mode: 'unavailable',
    disabled: true,
    label: '🔇 No audio',
    unavailableReason,
    showExpiryBanner: false,
    canBake: false,
  };
}

export interface ShareExportAudioInput {
  hasBaked: boolean;
  legacyMaybe: boolean;
  viewIsPreview: boolean;
  soundPreviewOn: boolean;
  shareAudioOverride: boolean | null;
  tapeAudioAvail?: boolean;
}

export interface ShareExportAudioState {
  interactive: boolean;
  includeAudio: boolean;
  label: string;
  statusText: string;
}

/** Resolves Export & Share audio toggle state and whether shared/saved MP4 keeps or strips audio. */
export function resolveShareExportAudioState(input: ShareExportAudioInput): ShareExportAudioState {
  if (input.viewIsPreview) {
    return {
      interactive: false,
      includeAudio: false,
      label: '',
      statusText: '🔇 Temp angle preview — silent MP4',
    };
  }
  if (input.hasBaked || input.legacyMaybe) {
    const includeAudio = input.shareAudioOverride !== null ? input.shareAudioOverride : input.soundPreviewOn;
    return {
      interactive: true,
      includeAudio,
      label: 'Include sound',
      statusText: includeAudio
        ? (input.legacyMaybe ? '🔊 Original MP4 audio' : '🔊 Room audio')
        : '🔇 Silent MP4 (stripped)',
    };
  }
  if (input.soundPreviewOn && input.tapeAudioAvail) {
    return {
      interactive: false,
      includeAudio: false,
      label: '',
      statusText: '🔇 Silent MP4 — tap + Bake Audio above to export sound',
    };
  }
  return {
    interactive: false,
    includeAudio: false,
    label: '',
    statusText: '🔇 Silent MP4 — safe to share',
  };
}

export interface WorkoutLinkedSpan {
  setId: string;
  exLabel: string;
  exName: string;
  shortName: string;
  setLabel: string;
  shortTag: string;
  displayTag: string;
  startMs: number;
  endMs: number;
  camera: string;
  isSameEx: boolean;
  isTargetSet: boolean;
}

export interface SetBracketAnchor {
  ms: number;
  label: string;
  displayLabel?: string;
  kind: 'clip' | 'check';
}

export interface SetBracketContext {
  targetSetId: string;
  checkedMs: number;
  estimatedMs: number;
  prevAnchor: SetBracketAnchor | null;
  nextAnchor: SetBracketAnchor | null;
  bracketStartMs: number;
  bracketEndMs: number;
  linkedSpans: WorkoutLinkedSpan[];
  sameExLinkedSpans: WorkoutLinkedSpan[];
}

export interface TimelineCandidate {
  id: string;
  kind: 'saved_orphan' | 'smart_set' | 'burst';
  startMs: number;
  endMs: number;
  durationSec: number;
  peakEnergy: number;
  inBracket: boolean;
  ownerTag: string | null;
  note?: string;
  repCount?: number | null;
  source?: string;
  thumb?: string;
  posture?: string;
  exId?: string;
  exName?: string;
  weightLb?: number | null;
  isWarmup?: boolean;
  aiIdentified?: boolean;
  matchScore?: number;
  afterCheck?: boolean;
  savedClip?: GymCamSavedClip;
}

const SHORT_EX_OVERRIDES: readonly [RegExp, string][] = [
  [/\btriceps?\s+isometric\s+hold\b/i, 'Tri Iso'],
  [/\bleg\s+machine\s+sit\s*up\b/i, 'Sit-Up'],
  [/\bstanding\s+calf\s+raise\b/i, 'Calf Raise'],
  [/\bbulgarian\s+split\s+squat\b/i, 'Split Squat'],
  [/\bromanian\s+deadlift\b/i, 'RDL'],
  [/\blow\s+bar\s+squat\b/i, 'Squat'],
  [/\bbarbell\s+back\s+squat\b/i, 'Squat'],
  [/\bdeadlift\b/i, 'Deadlift'],
  [/\bbarbell\s+bench\s+press\b/i, 'Bench'],
  [/\bsmith\s+machine\s+row\b/i, 'Smith Row'],
  [/\bsmith\s+machine\s+overhead\s+press\b/i, 'Smith OHP'],
  [/\bseated\s+dumbbell\s+shoulder\s+press\b/i, 'DB OHP'],
  [/\bdumbbell\s+lateral\s+raise\b/i, 'Lat Raise'],
  [/\bcable\s+triceps?\s+pushdown\b/i, 'Pushdown'],
  [/\bneutral[- ]grip\s+lat\s+pulldown\b/i, 'Pulldown'],
  [/\blat\s+pulldown\b/i, 'Pulldown'],
  [/\bchest\s+fly\s+machine\b/i, 'Chest Fly'],
  [/\bdumbbell\s+row\b/i, 'DB Row'],
  [/\brear\s+delt\s+fly\b/i, 'Rear Delt'],
  [/\bdumbbell\s+curl\b/i, 'DB Curl'],
  [/\bcable\s+crunch\b/i, 'Crunch'],
  [/\bpull[- ]?up\b/i, 'Pull-Up'],
  [/\bchin[- ]?up\b/i, 'Chin-Up'],
  [/\boverhead\s+press\b/i, 'OHP'],
];

/** Short readable athlete-facing exercise label for timeline bands and pills (never cryptic `3B S2`). */
export function shortExerciseName(name: string): string {
  const raw = (name || '').trim();
  if (!raw) return 'Set';
  for (const [re, label] of SHORT_EX_OVERRIDES) {
    if (re.test(raw)) return label;
  }
  const stripped = raw
    .replace(/\b(barbell|smith\s+machine|standing|seated|machine|cable)\b/gi, '')
    .replace(/\bdumbbell\b/gi, 'DB')
    .replace(/\s+/g, ' ')
    .trim();
  const base = stripped || raw;
  if (base.length <= 13) return base;
  const words = base.split(' ').filter(Boolean);
  if (words.length >= 2 && `${words[0]} ${words[1]}`.length <= 13) return `${words[0]} ${words[1]}`;
  return `${base.slice(0, 12).trim()}…`;
}

type BracketSessionInput = {
  startMs: number;
  endMs: number | null;
  exs: readonly {
    exId: string;
    ss?: boolean;
    sets: readonly { id: string; kind?: string; done: boolean; at?: number; vids?: readonly string[] }[];
  }[];
};

type BracketVideoMetaLike = {
  clipStartMs?: number;
  clipEndMs?: number;
  durationSec?: number;
  camera?: string;
  lanUrl?: string;
  fileName?: string;
};

/**
 * Computes chronological workout neighbors and `[bracketStartMs, bracketEndMs]` around a target set,
 * mapping all already-linked clips across exercises (`2A S1`, `2B S2`, `3A S1`, etc.) so the clip picker
 * opens zoomed directly to the gap between neighboring sets.
 */
export function computeSetBracketContext(
  session: BracketSessionInput,
  se: BracketSessionInput['exs'][number],
  setIdx: number,
  exNameOf: (exId: string) => string,
  clockOffsetMs = 0,
  videosById?: { get: (id: string) => BracketVideoMetaLike | undefined },
  tapeMinMs = 0,
  tapeMaxMs = 0,
): SetBracketContext {
  const target = se.sets[setIdx] ?? se.sets[0];
  const ssArg = session.exs.map((e) => ({ ss: e.ss }));
  const exLabs = labels(ssArg);
  const groups = supersetGroups(ssArg);
  const linkedSpans: WorkoutLinkedSpan[] = [];
  const anchors: { ms: number; label: string; displayLabel: string; kind: 'clip' | 'check'; order: number; setId: string; exI: number }[] = [];

  // Build chronological workout execution order (interleaving superset warmups/working sets round-by-round)
  const orderedSetIds: { setId: string; exI: number; setI: number }[] = [];
  for (const g of groups) {
    if (g.ssIdx !== null && g.end > g.start) {
      let maxSets = 0;
      for (let k = g.start; k <= g.end; k++) maxSets = Math.max(maxSets, session.exs[k].sets.length);
      for (let si = 0; si < maxSets; si++) {
        for (let k = g.start; k <= g.end; k++) {
          const st = session.exs[k].sets[si];
          if (st) orderedSetIds.push({ setId: st.id, exI: k, setI: si });
        }
      }
    } else {
      for (let k = g.start; k <= g.end; k++) {
        session.exs[k].sets.forEach((st, si) => orderedSetIds.push({ setId: st.id, exI: k, setI: si }));
      }
    }
  }
  const orderOf = new Map<string, number>();
  orderedSetIds.forEach((row, idx) => orderOf.set(row.setId, idx));
  const targetOrder = target ? (orderOf.get(target.id) ?? -1) : -1;

  // Detect whether target was batch-checked rapidly (<20s apart with unattached sibling)
  const batchCtx = computeSetSearchContext(session, se, setIdx, clockOffsetMs, videosById);
  const targetInUnattachedBatch = batchCtx.batchSize > 1 && batchCtx.unattachedBatchSetIds.includes(target?.id ?? '');

  session.exs.forEach((itemEx, i) => {
    const exLab = exLabs[i] ?? String(i + 1);
    const exName = exNameOf(itemEx.exId);
    const shortName = shortExerciseName(exName);
    let wc = 0;
    itemEx.sets.forEach((st) => {
      const sLab = st.kind === 'w' ? 'W' : String(++wc);
      const shortTag = `${exLab} S${sLab}`;
      const displayTag = `${shortName} S${sLab}`;
      const ord = orderOf.get(st.id) ?? 0;
      let clipStart = 0;
      let clipEnd = 0;
      if (videosById && st.vids?.length) {
        for (const vidId of st.vids) {
          const vm = videosById.get(vidId);
          if (!vm || vm.clipStartMs == null) continue;
          const sMs = vm.clipStartMs;
          const eMs = vm.clipEndMs ?? (sMs + Math.max(3, vm.durationSec ?? 20) * 1000);
          if (!clipStart || sMs < clipStart) clipStart = sMs;
          if (eMs > clipEnd) clipEnd = eMs;
          linkedSpans.push({
            setId: st.id,
            exLabel: exLab,
            exName,
            shortName,
            setLabel: sLab,
            shortTag,
            displayTag,
            startMs: sMs,
            endMs: eMs,
            camera: vm.camera || '',
            isSameEx: itemEx === se,
            isTargetSet: !!target && st.id === target.id,
          });
        }
      }
      if (target && st.id === target.id) return;
      if (clipStart > 0 && clipEnd > clipStart) {
        anchors.push({ ms: clipEnd, label: shortTag, displayLabel: displayTag, kind: 'clip', order: ord, setId: st.id, exI: i });
      } else if (st.done && st.at != null) {
        const atServer = st.at + clockOffsetMs;
        // Skip sibling sets inside a <20s unattached batch so they don't collapse the search bracket
        if (batchCtx.batchSetIds.includes(st.id) && Math.abs(atServer - batchCtx.checkedMs) <= 20_000) return;
        anchors.push({ ms: atServer, label: shortTag, displayLabel: displayTag, kind: 'check', order: ord, setId: st.id, exI: i });
      }
    });
  });

  // Sort linkedSpans chronologically for display on rail & event strip
  linkedSpans.sort((a, b) => a.startMs - b.startMs);

  const rawCheckedMs = target?.at != null ? target.at + clockOffsetMs : (session.endMs ?? session.startMs) + clockOffsetMs;

  // Pick nearest preceding & succeeding anchors using timestamp when reliable, or workout round order when unchecked/batched/late
  let prevAnchor: (SetBracketAnchor & { order: number }) | null = null;
  let nextAnchor: (SetBracketAnchor & { order: number }) | null = null;

  const spanBySetId = new Map<string, { startMs: number; endMs: number; shortTag: string; displayTag: string }>();
  for (const sp of linkedSpans) {
    if (sp.isTargetSet) continue;
    const cur = spanBySetId.get(sp.setId);
    if (!cur) spanBySetId.set(sp.setId, { startMs: sp.startMs, endMs: sp.endMs, shortTag: sp.shortTag, displayTag: sp.displayTag });
    else {
      cur.startMs = Math.min(cur.startMs, sp.startMs);
      cur.endMs = Math.max(cur.endMs, sp.endMs);
    }
  }

  // Check workout-order linked neighbors first so late clicks / misheard unchecks cannot escape the real gap!
  let orderPrevLinked: (SetBracketAnchor & { order: number }) | null = null;
  let orderNextLinked: (SetBracketAnchor & { order: number }) | null = null;
  for (const a of anchors) {
    if (a.kind !== 'clip') continue;
    const sp = spanBySetId.get(a.setId);
    const prevTime = sp ? sp.endMs : a.ms;
    const nextTime = sp ? sp.startMs : a.ms;
    if (a.order < targetOrder && (!orderPrevLinked || prevTime > orderPrevLinked.ms)) {
      orderPrevLinked = { ms: prevTime, label: a.label, displayLabel: a.displayLabel, kind: a.kind, order: a.order };
    }
    if (a.order > targetOrder && (!orderNextLinked || nextTime < orderNextLinked.ms)) {
      orderNextLinked = { ms: nextTime, label: a.label, displayLabel: a.displayLabel, kind: a.kind, order: a.order };
    }
  }

  const checkOutOfOrder =
    (orderPrevLinked != null && rawCheckedMs < orderPrevLinked.ms - 10_000) ||
    (orderNextLinked != null && rawCheckedMs > orderNextLinked.ms + 10_000) ||
    (orderPrevLinked != null && orderNextLinked == null && rawCheckedMs > orderPrevLinked.ms + 20 * 60_000);
  const hasReliableCheck = !!target?.done && target.at != null && !targetInUnattachedBatch && !checkOutOfOrder;

  if (hasReliableCheck) {
    for (const a of anchors) {
      const sp = spanBySetId.get(a.setId);
      const prevTime = sp ? sp.endMs : a.ms;
      const nextTime = sp ? sp.startMs : a.ms;
      if (prevTime <= rawCheckedMs - 5_000 && (!prevAnchor || prevTime > prevAnchor.ms)) {
        prevAnchor = { ms: prevTime, label: a.label, displayLabel: a.displayLabel, kind: a.kind, order: a.order };
      }
      if (nextTime >= rawCheckedMs + 5_000 && (!nextAnchor || nextTime < nextAnchor.ms)) {
        nextAnchor = { ms: nextTime, label: a.label, displayLabel: a.displayLabel, kind: a.kind, order: a.order };
      }
    }
  } else {
    // Use workout round order so unchecked, late-clicked, or batch-checked sets land right between neighbors!
    for (const a of anchors) {
      const sp = spanBySetId.get(a.setId);
      const prevTime = sp ? sp.endMs : a.ms;
      const nextTime = sp ? sp.startMs : a.ms;
      if (a.order < targetOrder && (!prevAnchor || prevTime > prevAnchor.ms)) {
        prevAnchor = { ms: prevTime, label: a.label, displayLabel: a.displayLabel, kind: a.kind, order: a.order };
      }
      if (a.order > targetOrder && (!nextAnchor || nextTime < nextAnchor.ms)) {
        nextAnchor = { ms: nextTime, label: a.label, displayLabel: a.displayLabel, kind: a.kind, order: a.order };
      }
    }
  }

  // Also ensure order respected when two anchors invert
  if (prevAnchor && nextAnchor && prevAnchor.ms > nextAnchor.ms) {
    nextAnchor = null;
  }

  const estimatedMs = hasReliableCheck
    ? rawCheckedMs
    : prevAnchor && nextAnchor
      ? Math.round((prevAnchor.ms + nextAnchor.ms) / 2)
      : prevAnchor
        ? prevAnchor.ms + 120_000
        : nextAnchor
          ? nextAnchor.ms - 120_000
          : rawCheckedMs;

  const loBound = tapeMinMs > 0 ? tapeMinMs : Math.max(0, Math.min(session.startMs, estimatedMs - 600_000));
  const hiBound = tapeMaxMs > loBound ? tapeMaxMs : Math.max(loBound + 60_000, estimatedMs + 600_000);

  let bStart = prevAnchor ? prevAnchor.ms - 45_000 : estimatedMs - 240_000;
  let bEnd = nextAnchor ? nextAnchor.ms + 45_000 : estimatedMs + 120_000;
  // Cap absurdly wide gaps (e.g. missing 30-min mid-workout anchors) around estimatedMs +- 8m
  if (bEnd - bStart > 18 * 60_000) {
    bStart = Math.max(bStart, estimatedMs - 8 * 60_000);
    bEnd = Math.min(bEnd, estimatedMs + 8 * 60_000);
  }
  bStart = Math.max(loBound, bStart);
  bEnd = Math.min(hiBound, bEnd);
  if (bEnd - bStart < 90_000 && hiBound - loBound >= 90_000) {
    const mid = Math.round((bStart + bEnd) / 2);
    bStart = Math.max(loBound, mid - 45_000);
    bEnd = Math.min(hiBound, bStart + 90_000);
    if (bEnd - bStart < 90_000) bStart = Math.max(loBound, bEnd - 90_000);
  }

  const prevOut = prevAnchor ? { ms: prevAnchor.ms, label: prevAnchor.label, displayLabel: prevAnchor.displayLabel, kind: prevAnchor.kind } : null;
  const nextOut = nextAnchor ? { ms: nextAnchor.ms, label: nextAnchor.label, displayLabel: nextAnchor.displayLabel, kind: nextAnchor.kind } : null;

  return {
    targetSetId: target?.id ?? '',
    checkedMs: rawCheckedMs,
    estimatedMs,
    prevAnchor: prevOut,
    nextAnchor: nextOut,
    bracketStartMs: Math.round(bStart),
    bracketEndMs: Math.max(Math.round(bStart) + 3_000, Math.round(bEnd)),
    linkedSpans,
    sameExLinkedSpans: linkedSpans.filter((sp) => sp.isSameEx),
  };
}

export interface SmartSetCandidateLike {
  id?: string;
  camera?: string;
  startMs: number;
  endMs: number;
  durationSec?: number;
  peakEnergy?: number;
  source?: string;
  repCount?: number | null;
  note?: string;
  thumb?: string;
  posture?: string;
  exId?: string;
  exName?: string;
  weightLb?: number | null;
  isWarmup?: boolean;
  aiIdentified?: boolean;
  matchScore?: number;
  afterCheck?: boolean;
}

export interface BuildTimelineCandidatesOpts {
  includeRawMotion?: boolean;
  targetExId?: string;
  targetExName?: string;
  targetReps?: number | null;
  targetWeightLb?: number | null;
  maxStartMs?: number | null;
  includeAfterCheck?: boolean;
}

/** Crisp pill label + optional badge (`Match` / `Warm-up`) for a linker candidate. */
export function formatCandidateLabel(c: TimelineCandidate): { title: string; badge?: string } {
  if (c.kind === 'saved_orphan') {
    const rawEx = c.savedClip?.exName || c.exName || '';
    const shortEx = rawEx ? shortExerciseName(rawEx) : '';
    return {
      title: shortEx ? `Saved · ${shortEx} · ${c.durationSec}s` : `Saved · ${c.durationSec}s`,
      badge: 'Saved',
    };
  }
  if (c.kind === 'smart_set') {
    if (c.aiIdentified && c.exName) {
      const shortEx = shortExerciseName(c.exName);
      const parts = [shortEx];
      if (c.weightLb != null && c.weightLb > 0) {
        const w = Math.round(c.weightLb);
        parts.push(c.repCount != null && c.repCount >= 1.5 ? `${w} lb × ${Math.round(c.repCount)}` : `${w} lb`);
      } else if (c.repCount != null && c.repCount >= 1.5) {
        parts.push(`~${Math.round(c.repCount)} reps`);
      }
      return {
        title: parts.join(' · '),
        ...(c.isWarmup ? { badge: 'Warm-up' } : (c.matchScore ?? 0) >= 60 ? { badge: 'Match' } : {}),
      };
    }
    const base = c.note?.trim()
      || (c.source === 'pose_hold'
        ? `Hold · ${c.durationSec}s`
        : c.repCount != null && c.repCount >= 1.5
          ? `~${Math.round(c.repCount)} reps${c.posture ? ` · ${c.posture}` : ''}`
          : `Lift · ${c.durationSec}s`);
    return {
      title: base,
      ...((c.matchScore ?? 0) >= 35 ? { badge: 'Match' } : {}),
    };
  }
  return { title: `${c.durationSec}s motion` };
}

/**
 * Merges OptiPlex already-saved clips (`saved_orphan`), verified smart set detections (`smart_set`),
 * and (only when `opts.includeRawMotion` is explicitly true) raw motion bursts (`burst`) for `selectedCam`.
 */
export function buildTimelineCandidates(
  timeline: Pick<GymCamTimeline, 'bursts' | 'bursts30' | 'savedClips'> | null | undefined,
  selectedCam: string,
  bracket: SetBracketContext,
  sessionLinkedRefs: ReadonlySet<string> = new Set(),
  smartSets: readonly SmartSetCandidateLike[] = [],
  opts: BuildTimelineCandidatesOpts = {},
): { candidates: TimelineCandidate[]; bestIdx: number; hiddenAfterCount: number } {
  if (!timeline) return { candidates: [], bestIdx: -1, hiddenAfterCount: 0 };
  const includeRawMotion = !!opts.includeRawMotion;
  const maxStartMs = opts.maxStartMs != null && Number.isFinite(opts.maxStartMs) ? opts.maxStartMs : null;
  const includeAfterCheck = !!opts.includeAfterCheck;
  const tgtExId = (opts.targetExId || '').trim().toLowerCase();
  const tgtExShort = opts.targetExName ? shortExerciseName(opts.targetExName).toLowerCase() : '';
  const camL = selectedCam.trim().toLowerCase();
  const findOwnerTag = (startMs: number, endMs: number): string | null => {
    const dur = Math.max(1_000, endMs - startMs);
    for (const sp of bracket.linkedSpans) {
      if (sp.isTargetSet) continue;
      const ov = Math.min(endMs, sp.endMs) - Math.max(startMs, sp.startMs);
      if (ov > Math.min(dur, Math.max(1_000, sp.endMs - sp.startMs)) * 0.45) {
        return sp.displayTag;
      }
    }
    return null;
  };

  const candidates: TimelineCandidate[] = [];
  const savedForCam = (timeline.savedClips ?? []).filter(
    (c) => (c.camera || '').trim().toLowerCase() === camL && c.endMs > c.startMs,
  );
  for (let i = 0; i < savedForCam.length; i++) {
    const c = savedForCam[i];
    const refMatch =
      sessionLinkedRefs.has(c.lanUrl) ||
      sessionLinkedRefs.has(c.fileName) ||
      sessionLinkedRefs.has(c.fileName.toLowerCase());
    const ownerTag = refMatch ? (findOwnerTag(c.startMs, c.endMs) ?? 'Attached') : findOwnerTag(c.startMs, c.endMs);
    if (ownerTag) continue; // Already attached to a set — shown via linkedSpans on timeline
    candidates.push({
      id: `orphan_${i}_${c.startMs}`,
      kind: 'saved_orphan',
      startMs: c.startMs,
      endMs: c.endMs,
      durationSec: c.durationSec || Math.max(1, Math.round((c.endMs - c.startMs) / 1000)),
      peakEnergy: 99,
      inBracket: c.endMs >= bracket.bracketStartMs && c.startMs <= bracket.bracketEndMs,
      ownerTag: null,
      exName: c.exName,
      savedClip: c,
    });
  }

  for (let i = 0; i < smartSets.length; i++) {
    const s = smartSets[i];
    if (!s || s.endMs <= s.startMs) continue;
    if (s.camera && s.camera.trim().toLowerCase() !== camL) continue;
    if (s.source === 'motion') continue; // Never surface raw motion blobs as verified lifts
    const dur = s.durationSec || Math.max(1, Math.round((s.endMs - s.startMs) / 1000));
    if (dur < 5) continue;
    const dupOrphan = candidates.some((o) => {
      const ov = Math.min(s.endMs, o.endMs) - Math.max(s.startMs, o.startMs);
      return ov > Math.min(s.endMs - s.startMs, o.endMs - o.startMs) * 0.6;
    });
    if (dupOrphan) continue;
    const ownerTag = findOwnerTag(s.startMs, s.endMs);
    candidates.push({
      id: s.id || `smart_${i}_${s.startMs}`,
      kind: 'smart_set',
      startMs: s.startMs,
      endMs: s.endMs,
      durationSec: dur,
      peakEnergy: Number(s.peakEnergy ?? 20),
      inBracket: s.endMs >= bracket.bracketStartMs && s.startMs <= bracket.bracketEndMs,
      ownerTag,
      note: s.note,
      repCount: s.repCount ?? null,
      source: s.source,
      ...(s.thumb ? { thumb: s.thumb } : {}),
      ...(s.posture ? { posture: s.posture } : {}),
      ...(s.exId ? { exId: s.exId } : {}),
      ...(s.exName ? { exName: s.exName } : {}),
      ...(s.weightLb !== undefined ? { weightLb: s.weightLb } : {}),
      ...(s.isWarmup !== undefined ? { isWarmup: s.isWarmup } : {}),
      ...(s.aiIdentified !== undefined ? { aiIdentified: s.aiIdentified } : {}),
      ...(s.matchScore !== undefined ? { matchScore: s.matchScore } : {}),
      ...(s.afterCheck !== undefined ? { afterCheck: s.afterCheck } : {}),
    });
  }

  if (includeRawMotion) {
    const rawBursts = (timeline.bursts && timeline.bursts.length ? timeline.bursts : timeline.bursts30) ?? [];
    for (let i = 0; i < rawBursts.length; i++) {
      const b = rawBursts[i];
      if (!b || b.endMs <= b.startMs) continue;
      const dur = b.durationSec || Math.max(1, Math.round((b.endMs - b.startMs) / 1000));
      if (dur < 10) continue;
      const dupExisting = candidates.some((o) => {
        const ov = Math.min(b.endMs, o.endMs) - Math.max(b.startMs, o.startMs);
        return ov > Math.min(b.endMs - b.startMs, o.endMs - o.startMs) * 0.55;
      });
      if (dupExisting) continue;
      const ownerTag = findOwnerTag(b.startMs, b.endMs);
      candidates.push({
        id: `burst_${i}_${b.startMs}`,
        kind: 'burst',
        startMs: b.startMs,
        endMs: b.endMs,
        durationSec: dur,
        peakEnergy: Number((b as { peakEnergy?: number }).peakEnergy ?? 0),
        inBracket: b.endMs >= bracket.bracketStartMs && b.startMs <= bracket.bracketEndMs,
        ownerTag,
      });
    }
  }

  let hiddenAfterCount = 0;
  let finalCandidates = candidates;
  if (maxStartMs != null && !includeAfterCheck) {
    const kept: TimelineCandidate[] = [];
    for (const c of candidates) {
      if (!c.ownerTag && c.startMs > maxStartMs) {
        hiddenAfterCount++;
        continue;
      }
      kept.push(c);
    }
    finalCandidates = kept;
  }

  finalCandidates.sort((a, b) => a.startMs - b.startMs);

  const pickBestOrphan = (indices: number[]): number => {
    if (!indices.length) return -1;
    let best = indices[0];
    let bestScore = -Infinity;
    for (const idx of indices) {
      const c = finalCandidates[idx];
      const exTxt = (c.exName || c.savedClip?.exName || '').toLowerCase();
      const exMatch = tgtExShort && exTxt && (exTxt.includes(tgtExShort) || shortExerciseName(exTxt).toLowerCase() === tgtExShort) ? 100 : 0;
      const inB = c.inBracket ? 40 : 0;
      const distPenalty = Math.min(35, Math.abs((c.startMs + c.endMs) / 2 - bracket.estimatedMs) / 60_000);
      const sc = exMatch + inB - distPenalty;
      if (sc > bestScore) {
        bestScore = sc;
        best = idx;
      }
    }
    return best;
  };

  const pickBestSmart = (indices: number[]): number => {
    if (!indices.length) return -1;
    let best = indices[0];
    let bestScore = -Infinity;
    for (const idx of indices) {
      const c = finalCandidates[idx];
      const exMatch = tgtExId && (c.exId || '').toLowerCase() === tgtExId ? 120 : 0;
      const nonWarm = c.aiIdentified && c.isWarmup ? -50 : (c.aiIdentified ? 30 : 0);
      const mScore = Number(c.matchScore ?? 0);
      const inB = c.inBracket ? 20 : 0;
      const distPenalty = Math.min(30, Math.abs((c.startMs + c.endMs) / 2 - bracket.estimatedMs) / 60_000);
      const sc = exMatch + nonWarm + mScore + inB - distPenalty;
      if (sc > bestScore) {
        bestScore = sc;
        best = idx;
      }
    }
    return best;
  };

  const allOrphans = finalCandidates.map((_, i) => i).filter((i) => finalCandidates[i].kind === 'saved_orphan');
  const inBracketOrphans = allOrphans.filter((i) => finalCandidates[i].inBracket);
  if (inBracketOrphans.length) return { candidates: finalCandidates, bestIdx: pickBestOrphan(inBracketOrphans), hiddenAfterCount };
  if (allOrphans.length) return { candidates: finalCandidates, bestIdx: pickBestOrphan(allOrphans), hiddenAfterCount };

  const allUnclaimedSmart = finalCandidates
    .map((_, i) => i)
    .filter((i) => finalCandidates[i].kind === 'smart_set' && !finalCandidates[i].ownerTag);
  if (allUnclaimedSmart.length) return { candidates: finalCandidates, bestIdx: pickBestSmart(allUnclaimedSmart), hiddenAfterCount };

  if (includeRawMotion) {
    const inBracketUnclaimed = finalCandidates
      .map((_, i) => i)
      .filter((i) => finalCandidates[i].inBracket && !finalCandidates[i].ownerTag);
    const pool = inBracketUnclaimed.length
      ? inBracketUnclaimed
      : finalCandidates.map((_, i) => i).filter((i) => !finalCandidates[i].ownerTag);
    if (pool.length) {
      let best = pool[0];
      let bestDist = Infinity;
      for (const idx of pool) {
        const c = finalCandidates[idx];
        const dist = Math.abs((c.startMs + c.endMs) / 2 - bracket.estimatedMs) + (c.durationSec < 16 ? 45_000 : 0);
        if (dist < bestDist) {
          bestDist = dist;
          best = idx;
        }
      }
      return { candidates: finalCandidates, bestIdx: best, hiddenAfterCount };
    }
  }
  return { candidates: finalCandidates, bestIdx: -1, hiddenAfterCount };
}

/** Clamps a dragged IN or OUT selection handle cleanly within `[minMs, maxMs]` with a `[3s .. 120s]` span. */
export function dragScrubTrimHandle(
  inMs: number,
  outMs: number,
  targetMs: number,
  handle: 'in' | 'out',
  minMs: number,
  maxMs: number,
): { inMs: number; outMs: number; cursorMs: number } {
  const lo = Math.min(minMs, maxMs);
  const hi = Math.max(lo + 3_000, maxMs);
  const cur = Math.max(lo, Math.min(hi, Math.round(targetMs)));
  if (handle === 'in') {
    const clampedOut = Math.max(lo + 3_000, Math.min(hi, Math.round(outMs)));
    const nextIn = Math.max(Math.max(lo, clampedOut - 120_000), Math.min(cur, clampedOut - 3_000));
    return { inMs: nextIn, outMs: clampedOut, cursorMs: nextIn };
  }
  const clampedIn = Math.max(lo, Math.min(hi - 3_000, Math.round(inMs)));
  const nextOut = Math.min(Math.min(hi, clampedIn + 120_000), Math.max(cur, clampedIn + 3_000));
  return { inMs: clampedIn, outMs: nextOut, cursorMs: nextOut };
}

export type StagePlaySource =
  | { kind: 'saved'; lanUrl: string; hasAudio: boolean }
  | { kind: 'tape' };

/** Chooses instant saved-orphan MP4 playback when unedited & camera-matched, otherwise live fMP4 tape streaming. */
export function resolveStagePlaySource(opts: {
  selectedCam: string;
  orphan: Pick<GymCamSavedClip, 'camera' | 'lanUrl' | 'hasAudio'> | null;
  selectionEdited: boolean;
  forceTape?: boolean;
}): StagePlaySource {
  if (
    !opts.forceTape
    && !opts.selectionEdited
    && opts.orphan?.lanUrl
    && (opts.orphan.camera || '').trim().toLowerCase() === opts.selectedCam.trim().toLowerCase()
  ) {
    return { kind: 'saved', lanUrl: opts.orphan.lanUrl, hasAudio: !!opts.orphan.hasAudio };
  }
  return { kind: 'tape' };
}
