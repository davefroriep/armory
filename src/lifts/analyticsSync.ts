import { dayKey, isWorking } from './calc';
import { KG_PER_LB } from './settings';
import type { ClipAnalytics, LiftSession, LiftSet, SessionEx, VideoMeta } from './types';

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
}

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
  return false;
};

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

/**
 * Pure, idempotent merge of OptiPlex `<clip>.analytics.json` sidecars AND promoted Lifting Vault
 * clips into Phone `LiftStore` state (mutates the provided maps only via returned delta lists
 * so callers can persist atomically to IndexedDB).
 */
export function planAnalyticsAndLegacySync(args: {
  payload: ClipAnalyticsSyncPayload;
  sessions: ReadonlyMap<string, LiftSession>;
  videos: ReadonlyMap<string, VideoMeta>;
  resolveLanUrl: (rel: string) => string;
}): AnalyticsSyncOutcome {
  const { payload, sessions, videos, resolveLanUrl } = args;
  const analyticsMap = payload.analytics ?? {};
  const legacyList = Array.isArray(payload.legacyClips) ? payload.legacyClips : [];

  const updatedVideosMap = new Map<string, VideoMeta>();
  const addedVideosMap = new Map<string, VideoMeta>();
  const changedSessionsMap = new Map<string, LiftSession>();

  const getMutableSession = (id: string): LiftSession | undefined => {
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

  // 2. Idempotently bridge promoted Lifting Vault clips into matching sessions or `vault-YYYY-MM-DD`
  for (const lc of legacyList) {
    const lid = String(lc.legacyClipId || '').trim();
    const fn = String(lc.fileName || '').trim();
    const lu = String(lc.lanUrl || '').trim();
    const exId = String(lc.exId || '').trim();
    if (!lid || !fn || !lu || !exId) continue;

    const resolvedUrl = resolveLanUrl(lu);
    const incomingAn = lc.analytics ?? analyticsMap[fn] ?? undefined;

    const existingVid = videoByLegacyId.get(lid) ?? videoByFileName.get(fn);
    if (existingVid) {
      const cur = updatedVideosMap.get(existingVid.id) ?? existingVid;
      const needAn = shouldReplaceAnalytics(cur.analytics, incomingAn);
      const needUrl = cur.lanUrl !== resolvedUrl;
      const needLid = !cur.legacyClipId;
      if (needAn || needUrl || needLid) {
        updatedVideosMap.set(cur.id, {
          ...cur,
          lanUrl: resolvedUrl,
          legacyClipId: lid,
          ...(needAn ? { analytics: incomingAn! } : {}),
        });
      }
      continue;
    }

    const vidId = `vault_vid_${safeSlug(lid)}`;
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

    // Try attaching to a matching-day existing finished session (e.g. Boostcamp seed on 2025-10-27)
    let matchedSessionId: string | null = null;
    let matchedSetId: string | null = null;

    const allSessionIds = new Set<string>([...sessions.keys(), ...changedSessionsMap.keys()]);
    for (const sid of allSessionIds) {
      const s = changedSessionsMap.get(sid) ?? sessions.get(sid);
      if (!s || s.status !== 'done') continue;
      if (dayKey(s.startMs) !== dateStr) continue;
      const se = s.exs.find((e) => e.exId === exId);
      if (!se) continue;

      const mut = getMutableSession(sid)!;
      const mutEx = mut.exs.find((e) => e.exId === exId)!;
      const candidate = mutEx.sets.find((st) => {
        if (!isWorking(st) || (st.vids && st.vids.length > 0)) return false;
        const repOk = reps == null || st.r === reps;
        const wOk = weightKg == null || st.w == null || Math.abs(st.w - weightKg) <= 1.2; // ~2.5 lb tolerance
        return repOk && wOk;
      });
      if (candidate) {
        candidate.vids = [...(candidate.vids ?? []), vidId];
        matchedSessionId = mut.id;
        matchedSetId = candidate.id;
        break;
      }
    }

    // Fallback: deterministic `vault-YYYY-MM-DD` session for non-Boostcamp dates or extra unlogged sets
    if (!matchedSessionId || !matchedSetId) {
      const vaultSid = `vault-${dateStr}`;
      let vaultSess = getMutableSession(vaultSid);
      if (!vaultSess) {
        vaultSess = {
          id: vaultSid,
          name: fmtVaultDateName(dateStr),
          routineId: null,
          eventId: null,
          startMs,
          endMs,
          status: 'done',
          started: true,
          manualStart: false,
          exs: [],
          rpe: null,
          bwKg: 88.5,
        };
        changedSessionsMap.set(vaultSid, vaultSess);
      } else {
        if (startMs < vaultSess.startMs) vaultSess.startMs = startMs;
        if (vaultSess.endMs == null || endMs > vaultSess.endMs) vaultSess.endMs = endMs;
      }

      let exEntry: SessionEx | undefined = vaultSess.exs.find((e) => e.exId === exId);
      if (!exEntry) {
        exEntry = {
          uid: `vault-${dateStr}-${exId}`,
          exId,
          sets: [],
        };
        vaultSess.exs.push(exEntry);
      }
      const setId = `vault-set-${safeSlug(lid)}`;
      if (!exEntry.sets.some((st) => st.id === setId)) {
        const newSet: LiftSet = {
          id: setId,
          w: weightKg,
          r: reps,
          done: true,
          kind: lc.setKind === 'f' ? 'f' : 'n',
          vids: [vidId],
          at: endMs,
        };
        exEntry.sets.push(newSet);
      }
      matchedSessionId = vaultSess.id;
      matchedSetId = setId;
    }

    const newMeta: VideoMeta = {
      id: vidId,
      sessionId: matchedSessionId,
      exId,
      setId: matchedSetId,
      ms: startMs,
      fileMs: startMs,
      mime: 'video/mp4',
      bytes: typeof lc.bytes === 'number' ? lc.bytes : 0,
      thumb: '',
      linkOnly: true,
      source: 'gymcam',
      camera: lc.camera || 'Phone Cam',
      lanUrl: resolvedUrl,
      fileName: fn,
      durationSec: durSec,
      clipStartMs: startMs,
      clipEndMs: endMs,
      hasAudio: true,
      legacyClipId: lid,
      ...(incomingAn ? { analytics: incomingAn } : {}),
    };
    addedVideosMap.set(vidId, newMeta);
    videoByLegacyId.set(lid, newMeta);
    videoByFileName.set(fn, newMeta);
  }

  return {
    updatedVideos: [...updatedVideosMap.values()],
    addedVideos: [...addedVideosMap.values()],
    changedSessions: [...changedSessionsMap.values()],
  };
}
