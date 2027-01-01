import { dayKey, isWorking } from './calc';
import { KG_PER_LB } from './settings';
import type { ClipAnalytics, LiftSession, LiftSet, SessionEx, SetKind, VideoMeta } from './types';
import {
  isFiniteNumber, sanitizeBarPath, type RackAnalyticsSidecar, type RackLoadSidecar,
} from '../rackclip/types';

export interface PromotedLegacyClipItem {
  legacyClipId: string;
  exId: string;
  date: string;
  weightLb?: number | null;
  weightUnknown?: boolean;
  loggedReps?: number | null;
  setKind?: string;
  lanUrl: string;
  fileName: string;
  camera?: string;
  durationSec?: number | null;
  startMs?: number | null;
  endMs?: number | null;
  bytes?: number | null;
  thumb?: string | null;
  analytics?: ClipAnalytics | null;
}

export interface ClipAnalyticsSyncPayload {
  ok?: boolean;
  serverMs?: number;
  analytics?: Record<string, ClipAnalytics>;
  legacyClips?: PromotedLegacyClipItem[];
}

export interface AnalyticsSyncOutcome {
  updatedVideos: VideoMeta[];
  addedVideos: VideoMeta[];
  changedSessions: LiftSession[];
  deletedSessionIds: string[];
}

const HOUR_MS = 3_600_000;
const EXACT_MATCH_WINDOW_MS = 30 * HOUR_MS; // covers Boostcamp UTC-as-local midnight shift (+3.5h..+18h)
const SAME_SESSION_RAMP_MIN_MS = -6 * HOUR_MS;
const SAME_SESSION_RAMP_MAX_MS = 12 * HOUR_MS;

const safeSlug = (raw: string): string =>
  raw.replace(/[^a-zA-Z0-9_-]+/g, '_').replace(/^_+|_+$/g, '') || 'clip';

const baseNameOf = (pathOrUrl?: string): string => {
  if (!pathOrUrl) return '';
  const clean = pathOrUrl.split('?')[0];
  const parts = clean.split('/').filter(Boolean);
  return parts[parts.length - 1] ?? '';
};

const shouldReplaceAnalytics = (cur: ClipAnalytics | undefined, next: ClipAnalytics | undefined | null): next is ClipAnalytics => {
  if (!next || typeof next !== 'object') return false;
  if (!cur) return true;
  if ((next.analyzedAtMs ?? 0) > (cur.analyzedAtMs ?? 0)) return true;
  if ((cur.reps?.length ?? 0) === 0 && (next.reps?.length ?? 0) > 0) return true;
  // Same-or-newer analysis that carries a bar path the phone does not have yet (opt-in `includeBarPath` sync).
  if (!cur.barPath?.length && (next.barPath?.length ?? 0) > 0 && (next.analyzedAtMs ?? 0) >= (cur.analyzedAtMs ?? 0)) return true;
  return false;
};

/**
 * Normalizes an incoming synced `ClipAnalytics`: an optional `barPath` is sanitized (invalid samples dropped,
 * sorted, capped) only when the server actually sent one — the key is never added to default compact payloads.
 */
export function normalizeSyncedAnalytics(an: ClipAnalytics): ClipAnalytics;
export function normalizeSyncedAnalytics(an: ClipAnalytics | null | undefined): ClipAnalytics | undefined;
export function normalizeSyncedAnalytics(an: ClipAnalytics | null | undefined): ClipAnalytics | undefined {
  if (!an || typeof an !== 'object') return undefined;
  if (!('barPath' in an)) return an;
  const out: ClipAnalytics = { ...an };
  if (an.mode === 'hold' || an.barPath == null) {
    delete out.barPath;
    return out;
  }
  out.barPath = sanitizeBarPath(an.barPath).points;
  return out;
}

const normalizeAnalyticsMap = (raw: Record<string, ClipAnalytics> | undefined): Record<string, ClipAnalytics> => {
  if (!raw || typeof raw !== 'object') return {};
  let touched = false;
  const out: Record<string, ClipAnalytics> = {};
  for (const [k, v] of Object.entries(raw)) {
    const n = normalizeSyncedAnalytics(v);
    if (!n) continue;
    if (n !== v) touched = true;
    out[k] = n;
  }
  return touched ? out : raw;
};

/**
 * Converts a RackEngine `RA` sidecar into the compact Phone `ClipAnalytics` shape: drops disk-only cache keys
 * (`clipMtimeNs`, `clipSize`, `clipFile`, `camera`, `exId`, `loggedReps`, `clipId`, `module`) and non-contract
 * per-rep debug fields, keeps `schema` / `poseBackend` / `clipDurSec`, and stores `barPath` (empty array = analyzed,
 * no path found) for every non-hold clip.
 */
export function compactRackAnalytics(ra: RackAnalyticsSidecar): ClipAnalytics {
  const out: ClipAnalytics = {
    v: ra.v,
    method: ra.method,
    mode: ra.mode,
    detectedReps: ra.detectedReps,
    confidence: ra.confidence ?? null,
    firstRepStartSec: ra.firstRepStartSec ?? null,
    lastRepEndSec: ra.lastRepEndSec ?? null,
    workDurSec: ra.workDurSec ?? null,
    avgCycleSec: ra.avgCycleSec ?? null,
    avgUpSec: ra.avgUpSec ?? null,
    avgDownSec: ra.avgDownSec ?? null,
    avgPauseSec: ra.avgPauseSec ?? null,
    fastestUpSec: ra.fastestUpSec ?? null,
    lastUpSec: ra.lastUpSec ?? null,
    slowdownPct: ra.slowdownPct ?? null,
    unilateral: ra.unilateral ?? null,
    reps: ra.reps.map((r) => ({
      n: r.n, startSec: r.startSec, turnSec: r.turnSec, endSec: r.endSec,
      durSec: r.durSec, upSec: r.upSec, downSec: r.downSec, pauseSec: r.pauseSec,
    })),
    analyzedAtMs: ra.analyzedAtMs,
  };
  if (ra.schema) out.schema = ra.schema;
  if (ra.poseBackend) out.poseBackend = ra.poseBackend;
  if (isFiniteNumber(ra.clipDurSec) && ra.clipDurSec > 0) out.clipDurSec = ra.clipDurSec;
  if (ra.mode !== 'hold') out.barPath = sanitizeBarPath(ra.barPath ?? []).points;
  return out;
}

/**
 * Merges an on-demand RackEngine analysis into a clip's existing analytics without discarding richer synced
 * kinematics: existing reps (e.g. nightly Pass-2) win unless they are empty, while `barPath` + `clipDurSec`
 * always come from the fresh `RA` (both describe the same MP4). `RR` is stored only once it holds a real read
 * (`pending` is never persisted, keeping IndexedDB lean).
 */
export function mergeRackAnalyticsIntoClip(
  existing: ClipAnalytics | null | undefined,
  ra: RackAnalyticsSidecar,
  rr?: RackLoadSidecar | null,
): ClipAnalytics {
  const fresh = compactRackAnalytics(ra);
  let out: ClipAnalytics;
  if (!existing || ((existing.reps?.length ?? 0) === 0 && fresh.reps.length > 0)) {
    out = fresh;
  } else {
    out = { ...existing, barPath: fresh.barPath ?? [] };
    if (fresh.clipDurSec != null) out.clipDurSec = fresh.clipDurSec;
    else delete out.clipDurSec;
    if (existing.mode === 'hold') delete out.barPath;
  }
  if (rr && rr.status !== 'pending') out.loadSidecar = rr;
  else if (existing?.loadSidecar && !out.loadSidecar) out.loadSidecar = existing.loadSidecar;
  return out;
}

/** Backup exports drop the re-derivable `barPath` so daily Drive backups never bloat. */
export function stripBarPathForBackup(v: VideoMeta): VideoMeta {
  if (!v.analytics || !('barPath' in v.analytics)) return v;
  const an: ClipAnalytics = { ...v.analytics };
  delete an.barPath;
  return { ...v, analytics: an };
}

const fmtVaultDateName = (ymd: string): string => {
  const m = ymd.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!m) return `Vault · ${ymd}`;
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]), 12, 0, 0);
  const label = d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
  return `Vault · ${label}`;
};

const parseDayFallbackMs = (ymd: string): number => {
  const m = ymd.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!m) return Date.now();
  return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]), 18, 0, 0).getTime();
};

const resolveVaultSetKind = (rawKind: string | undefined, weightKg: number | null): SetKind => {
  if (rawKind === 'f') return 'f';
  if (rawKind === 'w' || weightKg == null) return 'w';
  return 'n';
};

interface NormalizedLegacyItem {
  lc: PromotedLegacyClipItem;
  lid: string;
  fn: string;
  resolvedUrl: string;
  exId: string;
  dateStr: string;
  startMs: number;
  endMs: number;
  durSec: number;
  weightKg: number | null;
  reps: number | null;
  kind: SetKind;
  thumb: string;
  incomingAn: ClipAnalytics | undefined;
}

/**
 * Pure, idempotent merge of OptiPlex `<clip>.analytics.json` sidecars AND promoted Lifting Vault
 * clips into Phone `LiftStore` state (mutates nothing directly; returns delta lists so callers
 * can persist atomically to IndexedDB).
 *
 * Handles:
 *  - Per-clip analytics updates on existing phone clips
 *  - Thumbnail propagation + backfill onto Vault clips
 *  - ±30h Boostcamp midnight-boundary matching (exact day preferred) + [-6h..+12h] same-workout ramp sets
 *  - Known-weight priority so weight-unknown warmups never steal logged working sets
 *  - Live re-tag / weight / rep migrations (e.g. paused-squat -> low-bar-squat) with empty `vault-*` pruning
 */
export function planAnalyticsAndLegacySync(args: {
  payload: ClipAnalyticsSyncPayload;
  sessions: ReadonlyMap<string, LiftSession>;
  videos: ReadonlyMap<string, VideoMeta>;
  resolveLanUrl: (rel: string) => string;
}): AnalyticsSyncOutcome {
  const { payload, sessions, videos, resolveLanUrl } = args;
  const analyticsMap = normalizeAnalyticsMap(payload.analytics);
  const legacyList = Array.isArray(payload.legacyClips) ? payload.legacyClips : [];

  const updatedVideosMap = new Map<string, VideoMeta>();
  const addedVideosMap = new Map<string, VideoMeta>();
  const changedSessionsMap = new Map<string, LiftSession>();
  const deletedSessionIdsSet = new Set<string>();

  const readSession = (id: string): LiftSession | undefined => {
    if (deletedSessionIdsSet.has(id)) return undefined;
    return changedSessionsMap.get(id) ?? sessions.get(id);
  };

  const getMutableSession = (id: string): LiftSession | undefined => {
    if (deletedSessionIdsSet.has(id)) return undefined;
    const existing = changedSessionsMap.get(id);
    if (existing) return existing;
    const orig = sessions.get(id);
    if (!orig) return undefined;
    const clone: LiftSession = {
      ...orig,
      exs: orig.exs.map((e) => ({ ...e, sets: e.sets.map((st) => ({ ...st, ...(st.vids ? { vids: [...st.vids] } : {}) })) })),
    };
    changedSessionsMap.set(id, clone);
    return clone;
  };

  const allActiveSessionIds = (): string[] => {
    const ids = new Set<string>();
    for (const id of sessions.keys()) if (!deletedSessionIdsSet.has(id)) ids.add(id);
    for (const id of changedSessionsMap.keys()) if (!deletedSessionIdsSet.has(id)) ids.add(id);
    return [...ids];
  };

  const findSessionCandidates = (exId: string, startMs: number, dateStr: string, maxWindowMs: number): LiftSession[] => {
    const out: LiftSession[] = [];
    for (const sid of allActiveSessionIds()) {
      const s = readSession(sid);
      if (!s || s.status !== 'done' || s.id.startsWith('vault-')) continue;
      if (Math.abs(s.startMs - startMs) > maxWindowMs) continue;
      if (!s.exs.some((e) => e.exId === exId)) continue;
      out.push(s);
    }
    return out.sort((a, b) => {
      const aExact = dayKey(a.startMs) === dateStr ? 0 : 1;
      const bExact = dayKey(b.startMs) === dateStr ? 0 : 1;
      if (aExact !== bExact) return aExact - bExact;
      return Math.abs(a.startMs - startMs) - Math.abs(b.startMs - startMs);
    });
  };

  const hasBetterNonVaultHome = (item: NormalizedLegacyItem): boolean => {
    if (item.weightKg != null) {
      for (const s of findSessionCandidates(item.exId, item.startMs, item.dateStr, EXACT_MATCH_WINDOW_MS)) {
        const se = s.exs.find((e) => e.exId === item.exId);
        if (!se) continue;
        const hit = se.sets.some((st) => {
          if (!isWorking(st) || (st.vids && st.vids.length > 0)) return false;
          const repOk = item.reps == null || st.r === item.reps;
          const wOk = st.w != null && Math.abs(st.w - item.weightKg!) <= 1.2;
          return repOk && wOk;
        });
        if (hit) return true;
      }
    }
    for (const s of findSessionCandidates(item.exId, item.startMs, item.dateStr, SAME_SESSION_RAMP_MAX_MS)) {
      const delta = s.startMs - item.startMs;
      if (delta >= SAME_SESSION_RAMP_MIN_MS && delta <= SAME_SESSION_RAMP_MAX_MS) return true;
    }
    return false;
  };

  const detachVideoFromSession = (vm: VideoMeta): void => {
    const mut = getMutableSession(vm.sessionId);
    if (!mut) return;
    let touched = false;
    for (let ei = mut.exs.length - 1; ei >= 0; ei--) {
      const exEntry = mut.exs[ei];
      for (let si = exEntry.sets.length - 1; si >= 0; si--) {
        const st = exEntry.sets[si];
        if (!st.vids?.includes(vm.id)) continue;
        touched = true;
        st.vids = st.vids.filter((id) => id !== vm.id);
        if (st.vids.length === 0) delete st.vids;
        if (st.id.startsWith('vault-set-') && (!st.vids || st.vids.length === 0)) {
          exEntry.sets.splice(si, 1);
        }
      }
      if (exEntry.sets.length === 0 && (exEntry.uid.startsWith('vault-') || mut.id.startsWith('vault-'))) {
        mut.exs.splice(ei, 1);
      }
    }
    if (touched && mut.id.startsWith('vault-') && mut.exs.length === 0) {
      changedSessionsMap.delete(mut.id);
      deletedSessionIdsSet.add(mut.id);
    }
  };

  // 1. Update analytics on every existing phone VideoMeta
  for (const vm of videos.values()) {
    const fn = vm.fileName || baseNameOf(vm.lanUrl);
    if (!fn) continue;
    const nextAn = analyticsMap[fn];
    if (shouldReplaceAnalytics(vm.analytics, nextAn)) {
      updatedVideosMap.set(vm.id, { ...vm, analytics: nextAn });
    }
  }

  // Build quick lookup tables for already-synced legacy clips
  const videoByLegacyId = new Map<string, VideoMeta>();
  const videoByFileName = new Map<string, VideoMeta>();
  for (const vm of videos.values()) {
    if (vm.legacyClipId) videoByLegacyId.set(vm.legacyClipId, vm);
    const fn = vm.fileName || baseNameOf(vm.lanUrl);
    if (fn) videoByFileName.set(fn, vm);
  }

  // Normalize incoming promoted Vault items
  const normalized: NormalizedLegacyItem[] = [];
  for (const lc of legacyList) {
    const lid = String(lc.legacyClipId || '').trim();
    const fn = String(lc.fileName || '').trim();
    const lu = String(lc.lanUrl || '').trim();
    const exId = String(lc.exId || '').trim();
    if (!lid || !fn || !lu || !exId) continue;
    const dateStr = /^\d{4}-\d{2}-\d{2}$/.test(lc.date || '')
      ? lc.date
      : (lc.startMs ? dayKey(lc.startMs) : '');
    if (!dateStr) continue;

    const startMs = typeof lc.startMs === 'number' && lc.startMs > 0 ? lc.startMs : parseDayFallbackMs(dateStr);
    const durSec = typeof lc.durationSec === 'number' && lc.durationSec > 0 ? Math.round(lc.durationSec) : 15;
    const endMs = typeof lc.endMs === 'number' && lc.endMs > startMs ? lc.endMs : startMs + durSec * 1000;
    const weightKg = lc.weightLb != null && !lc.weightUnknown && Number.isFinite(lc.weightLb)
      ? Math.round(lc.weightLb * KG_PER_LB * 10000) / 10000
      : null;
    const reps = lc.loggedReps != null && Number.isFinite(lc.loggedReps) && lc.loggedReps > 0
      ? Math.round(lc.loggedReps)
      : null;

    normalized.push({
      lc,
      lid,
      fn,
      resolvedUrl: resolveLanUrl(lu),
      exId,
      dateStr,
      startMs,
      endMs,
      durSec,
      weightKg,
      reps,
      kind: resolveVaultSetKind(lc.setKind, weightKg),
      thumb: typeof lc.thumb === 'string' && lc.thumb.startsWith('data:image/') ? lc.thumb : '',
      incomingAn: normalizeSyncedAnalytics(lc.analytics) ?? analyticsMap[fn] ?? undefined,
    });
  }

  // Phase A: inspect already-synced Vault clips; update metadata in place or detach if re-tagged / relocatable
  const toPlace: { item: NormalizedLegacyItem; existing?: VideoMeta }[] = [];

  for (const item of normalized) {
    const existingVid = videoByLegacyId.get(item.lid) ?? videoByFileName.get(item.fn);
    if (!existingVid) {
      toPlace.push({ item });
      continue;
    }

    const cur = updatedVideosMap.get(existingVid.id) ?? existingVid;
    const curSess = readSession(cur.sessionId);
    const curSet = curSess?.exs.flatMap((e) => e.sets).find((st) => st.id === cur.setId);

    const exChanged = cur.exId !== item.exId;
    const fnChanged = (cur.fileName || '') !== item.fn;
    const missingHost = !curSess || !curSet;
    const unknownStoleWeightedSet = item.weightKg == null && !!curSet && !curSet.id.startsWith('vault-set-') && curSet.w != null;
    const syntheticSetDrifted = !!curSet && curSet.id.startsWith('vault-set-') && (
      Math.abs((curSet.w ?? -1) - (item.weightKg ?? -1)) > 0.05
      || (curSet.r ?? null) !== item.reps
      || curSet.kind !== item.kind
    );
    const canUpgradeFromVaultSession = cur.sessionId.startsWith('vault-') && hasBetterNonVaultHome(item);

    if (exChanged || fnChanged || missingHost || unknownStoleWeightedSet || syntheticSetDrifted || canUpgradeFromVaultSession) {
      detachVideoFromSession(cur);
      toPlace.push({ item, existing: cur });
      continue;
    }

    const incomingBytes = typeof item.lc.bytes === 'number' && item.lc.bytes > 0 ? item.lc.bytes : 0;
    const needMediaMeta = (incomingBytes > 0 && cur.bytes !== incomingBytes)
      || (cur.durationSec != null && cur.durationSec !== item.durSec)
      || (cur.durationSec == null && item.durSec > 0);
    const needAn = shouldReplaceAnalytics(cur.analytics, item.incomingAn);
    const needUrl = cur.lanUrl !== item.resolvedUrl;
    const needLid = cur.legacyClipId !== item.lid;
    const needThumb = !!item.thumb && (!cur.thumb || needMediaMeta);
    if (needAn || needUrl || needLid || needThumb || needMediaMeta) {
      const nextVid: VideoMeta = {
        ...cur,
        lanUrl: item.resolvedUrl,
        legacyClipId: item.lid,
        ...(incomingBytes > 0 ? { bytes: incomingBytes } : {}),
        ...(needMediaMeta ? { durationSec: item.durSec, clipStartMs: item.startMs, clipEndMs: item.endMs } : {}),
        ...(needThumb ? { thumb: item.thumb } : {}),
        ...(needAn ? { analytics: item.incomingAn! } : {}),
      };
      if (needMediaMeta) {
        delete nextVid.trimStartSec;
        delete nextVid.trimEndSec;
      }
      updatedVideosMap.set(cur.id, nextVid);
    }
  }

  // Phase B: place new and migrated clips — known-weight clips FIRST so unknown-weight warmups never steal sets
  toPlace.sort((a, b) => {
    const aKnown = a.item.weightKg != null ? 0 : 1;
    const bKnown = b.item.weightKg != null ? 0 : 1;
    if (aKnown !== bKnown) return aKnown - bKnown;
    return a.item.startMs - b.item.startMs;
  });

  for (const { item, existing } of toPlace) {
    const vidId = existing ? existing.id : `vault_vid_${safeSlug(item.lid)}`;
    let matchedSessionId: string | null = null;
    let matchedSetId: string | null = null;

    // Step A: Exact working-set match on an existing non-Vault session within ±30h (known weight only)
    if (item.weightKg != null) {
      for (const cand of findSessionCandidates(item.exId, item.startMs, item.dateStr, EXACT_MATCH_WINDOW_MS)) {
        const mut = getMutableSession(cand.id)!;
        const mutEx = mut.exs.find((e) => e.exId === item.exId);
        if (!mutEx) continue;
        const hit = mutEx.sets.find((st) => {
          if (!isWorking(st) || (st.vids && st.vids.length > 0)) return false;
          const repOk = item.reps == null || st.r === item.reps;
          const wOk = st.w != null && Math.abs(st.w - item.weightKg!) <= 1.2; // ~2.5 lb tolerance
          return repOk && wOk;
        });
        if (hit) {
          hit.vids = [...(hit.vids ?? []), vidId];
          matchedSessionId = mut.id;
          matchedSetId = hit.id;
          break;
        }
      }
    }

    // Step B: Same-workout ramp/warmup/extra filmed set inside an existing non-Vault session (-6h..+12h)
    if (!matchedSessionId || !matchedSetId) {
      for (const cand of findSessionCandidates(item.exId, item.startMs, item.dateStr, SAME_SESSION_RAMP_MAX_MS)) {
        const delta = cand.startMs - item.startMs;
        if (delta < SAME_SESSION_RAMP_MIN_MS || delta > SAME_SESSION_RAMP_MAX_MS) continue;
        const mut = getMutableSession(cand.id)!;
        const mutEx = mut.exs.find((e) => e.exId === item.exId);
        if (!mutEx) continue;
        const setId = `vault-set-${safeSlug(item.lid)}`;
        let st = mutEx.sets.find((x) => x.id === setId);
        if (!st) {
          st = {
            id: setId,
            w: item.weightKg,
            r: item.reps,
            done: true,
            kind: item.kind,
            vids: [vidId],
            at: item.endMs,
          };
          mutEx.sets.push(st);
        } else if (!st.vids?.includes(vidId)) {
          st.vids = [...(st.vids ?? []), vidId];
        }
        matchedSessionId = mut.id;
        matchedSetId = setId;
        break;
      }
    }

    // Step C: Fallback deterministic `vault-YYYY-MM-DD` session for non-Boostcamp dates
    if (!matchedSessionId || !matchedSetId) {
      const vaultSid = `vault-${item.dateStr}`;
      deletedSessionIdsSet.delete(vaultSid);
      let vaultSess = getMutableSession(vaultSid);
      if (!vaultSess) {
        vaultSess = {
          id: vaultSid,
          name: fmtVaultDateName(item.dateStr),
          routineId: null,
          eventId: null,
          startMs: item.startMs,
          endMs: item.endMs,
          status: 'done',
          started: true,
          manualStart: false,
          exs: [],
          rpe: null,
          bwKg: 88.5,
        };
        changedSessionsMap.set(vaultSid, vaultSess);
      } else {
        if (item.startMs < vaultSess.startMs) vaultSess.startMs = item.startMs;
        if (vaultSess.endMs == null || item.endMs > vaultSess.endMs) vaultSess.endMs = item.endMs;
      }

      let exEntry: SessionEx | undefined = vaultSess.exs.find((e) => e.exId === item.exId);
      if (!exEntry) {
        exEntry = {
          uid: `vault-${item.dateStr}-${item.exId}`,
          exId: item.exId,
          sets: [],
        };
        vaultSess.exs.push(exEntry);
      }
      const setId = `vault-set-${safeSlug(item.lid)}`;
      if (!exEntry.sets.some((st) => st.id === setId)) {
        const newSet: LiftSet = {
          id: setId,
          w: item.weightKg,
          r: item.reps,
          done: true,
          kind: item.kind,
          vids: [vidId],
          at: item.endMs,
        };
        exEntry.sets.push(newSet);
      }
      matchedSessionId = vaultSess.id;
      matchedSetId = setId;
    }

    const nextMeta: VideoMeta = {
      ...(existing ?? {}),
      id: vidId,
      sessionId: matchedSessionId,
      exId: item.exId,
      setId: matchedSetId,
      ms: item.startMs,
      fileMs: item.startMs,
      mime: 'video/mp4',
      bytes: typeof item.lc.bytes === 'number' ? item.lc.bytes : (existing?.bytes ?? 0),
      thumb: item.thumb || existing?.thumb || '',
      linkOnly: true,
      source: 'gymcam',
      camera: item.lc.camera || existing?.camera || 'Phone Cam',
      lanUrl: item.resolvedUrl,
      fileName: item.fn,
      durationSec: item.durSec,
      clipStartMs: item.startMs,
      clipEndMs: item.endMs,
      hasAudio: true,
      legacyClipId: item.lid,
      ...(item.incomingAn ? { analytics: item.incomingAn } : (existing?.analytics ? { analytics: existing.analytics } : {})),
    };

    if (existing) {
      updatedVideosMap.set(vidId, nextMeta);
    } else {
      addedVideosMap.set(vidId, nextMeta);
    }
    videoByLegacyId.set(item.lid, nextMeta);
    videoByFileName.set(item.fn, nextMeta);
  }

  return {
    updatedVideos: [...updatedVideosMap.values()],
    addedVideos: [...addedVideosMap.values()],
    changedSessions: [...changedSessionsMap.values()],
    deletedSessionIds: [...deletedSessionIdsSet],
  };
}
