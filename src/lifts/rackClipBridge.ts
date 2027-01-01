// Armory Fit ↔ RackEngine bridge: on-demand bar-path fetch + IndexedDB persistence for saved Gym-Cam clips.
//
// Isolation: every call is `persist: false` / `copyVideoToStore: false`, so analyzing Dave's personal
// `S:\ArmoryCam\clips\` MP4s never writes into `rackclip_sessions` (or mutates the clip) on the OptiPlex.

import { describeRackClipError, RackClipClient, type RackAnalyzeRequest } from '../rackclip/client';
import { RACK_EQUIPMENT, type BarPathPoint, type RackEquipment } from '../rackclip/types';
import { mergeRackAnalyticsIntoClip } from './analyticsSync';
import { gymCamBaseUrl } from './gymCam';
import { KG_PER_LB } from './settings';
import { lifts } from './store';
import type { ClipAnalytics, Exercise, VideoMeta } from './types';

/** Shared RackEngine client bound live to the active OptiPlex origin (`settings.gymCamUrl`). */
export const rackClient = new RackClipClient({ baseUrl: gymCamBaseUrl });

export type BarPathIneligibleReason = 'hold' | 'no-source';
export type BarPathEligibility = { ok: true } | { ok: false; reason: BarPathIneligibleReason };

export type BarPathResult =
  | { status: 'ready'; analytics: ClipAnalytics; barPath: BarPathPoint[]; fromCache: boolean }
  | { status: 'empty'; analytics: ClipAnalytics; fromCache: boolean }
  | { status: 'hold' }
  | { status: 'no-source' }
  | { status: 'error'; message: string; error: unknown };

const isHoldExercise = (ex: Pick<Exercise, 'type'> | null | undefined): boolean => ex?.type === 'time';

/** Static holds (timed exercises / `mode: 'hold'`) never get a bar path; other clips need an OptiPlex source. */
export function barPathEligibility(vm: VideoMeta, ex?: Pick<Exercise, 'type'> | null): BarPathEligibility {
  const an = vm.analytics;
  if (isHoldExercise(ex) || an?.mode === 'hold') return { ok: false, reason: 'hold' };
  if (Array.isArray(an?.barPath)) return { ok: true };
  if (!vm.lanUrl) return { ok: false, reason: 'no-source' };
  return { ok: true };
}

/** `null` = never fetched · `[]` = analyzed, no usable path · otherwise the cached samples. */
export function cachedBarPath(vm: VideoMeta | null | undefined): BarPathPoint[] | null {
  const bp = vm?.analytics?.barPath;
  return Array.isArray(bp) ? bp : null;
}

const toRackEquipment = (equip: string | undefined): RackEquipment =>
  (RACK_EQUIPMENT as readonly string[]).includes(String(equip)) ? (equip as RackEquipment) : 'other';

/** Server resolves clips by path inside `clips_root`; strip any origin so Tailscale / LAN hosts both work. */
export function lanPathOf(lanUrl: string | undefined): string {
  const raw = String(lanUrl ?? '').trim();
  if (!raw) return '';
  if (!/^https?:\/\//i.test(raw)) return raw;
  try {
    return new URL(raw).pathname;
  } catch {
    return raw;
  }
}

/** Builds the `POST /analyze` body for a saved Armory clip (always passes exId/exName/exType for the fast hold path). */
export function buildAnalyzeRequest(vm: VideoMeta, ex: Pick<Exercise, 'name' | 'type' | 'equip'>): RackAnalyzeRequest {
  const sess = lifts.sessions.get(vm.sessionId);
  const set = sess?.exs.flatMap((e) => e.sets).find((s) => s.id === vm.setId);
  const req: RackAnalyzeRequest = {
    lanUrl: lanPathOf(vm.lanUrl),
    exId: vm.exId,
    exName: ex.name,
    exType: ex.type,
    equipment: toRackEquipment(ex.equip),
    sourceKind: vm.legacyClipId ? 'legacy' : 'dvr',
    includeBarPath: true,
    includeLoadSeam: true,
    persist: false,
    copyVideoToStore: false,
  };
  if (vm.fileName) req.fileName = vm.fileName;
  if (vm.camera) req.camera = vm.camera;
  if (vm.setId) req.setId = vm.setId;
  if (set?.done && typeof set.r === 'number' && Number.isFinite(set.r) && set.r > 0 && ex.type !== 'time') req.loggedReps = Math.round(set.r);
  if (set?.done && typeof set.w === 'number' && Number.isFinite(set.w) && set.w >= 0) {
    req.loggedWeightLb = Math.round((set.w / KG_PER_LB) * 10) / 10;
  }
  return req;
}

const resultFromAnalytics = (an: ClipAnalytics, fromCache: boolean): BarPathResult => {
  if (an.mode === 'hold') return { status: 'hold' };
  const bp = Array.isArray(an.barPath) ? an.barPath : [];
  return bp.length >= 2 ? { status: 'ready', analytics: an, barPath: bp, fromCache } : { status: 'empty', analytics: an, fromCache };
};

const inflight = new Map<string, Promise<BarPathResult>>();

/** True while a RackEngine analysis for this clip is in flight (survives sheet close; result still persists). */
export const isBarPathPending = (videoId: string): boolean => inflight.has(videoId);

/**
 * Returns the clip's bar path, fetching it once from RackEngine when not cached. Concurrent callers share one
 * request (rapid toggles / Compare both sides never double-queue GPU work). Never throws — failures come back
 * as `{ status: 'error', message }` for honest UI status.
 */
export function ensureBarPath(vm: VideoMeta, opts?: { force?: boolean; ex?: Exercise }): Promise<BarPathResult> {
  const latest = lifts.videos.get(vm.id) ?? vm;
  const ex = opts?.ex ?? lifts.exOrStub(latest.exId);
  const elig = barPathEligibility(latest, ex);
  if (!elig.ok) return Promise.resolve({ status: elig.reason });
  if (!opts?.force && latest.analytics && Array.isArray(latest.analytics.barPath)) {
    return Promise.resolve(resultFromAnalytics(latest.analytics, true));
  }
  if (!latest.lanUrl) return Promise.resolve({ status: 'no-source' });
  const pending = inflight.get(latest.id);
  if (pending) return pending;

  const run = (async (): Promise<BarPathResult> => {
    try {
      const res = await rackClient.analyze(buildAnalyzeRequest(latest, ex));
      const cur = lifts.videos.get(latest.id);
      const merged = mergeRackAnalyticsIntoClip(cur?.analytics ?? latest.analytics, res.analytics, res.load);
      if (cur) await lifts.saveVideoMeta({ ...cur, analytics: merged });
      return resultFromAnalytics(merged, false);
    } catch (err) {
      return { status: 'error', message: describeRackClipError(err), error: err };
    } finally {
      inflight.delete(latest.id);
    }
  })();
  inflight.set(latest.id, run);
  return run;
}
