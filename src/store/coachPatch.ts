import {
  registerCustomPlans,
  sanitizeCustomPlans,
  type ExtraWorkout,
  type PlanStepOverride,
  type RollingPlan,
} from '../domain/plan';
import {
  clampProgramTarget,
  programById,
  pruneProgramPhaseOverrides,
  registerCustomPrograms,
  sanitizeCustomPrograms,
  type Program,
  type ProgramPhaseOverrides,
} from '../domain/programs';
import { sanitizeFreestyleTreadPrefs } from '../domain/treadmillCockpit';
import { normalizeCamList } from '../lifts/logic';
import { lifts } from '../lifts/store';
import type { ExRow, LiftSession, LiftSet, Routine, SetKind, VideoMeta } from '../lifts/types';
import { REV } from '../rev';
import { toast } from '../ui/lifts/kit';
import {
  pullCardioFromIntervals,
  smoothCardioHr,
  smoothCardioSamples,
  type CoachPullIntervals,
  type CardioRepairSpec,
} from '../workout/repair';
import { deleteWorkout, getMeta, getSamples, putMeta, replaceSamples } from './db';
import {
  DEFAULT_COACH_SYNC_URL,
  getSettings,
  sanitizeProgramPhaseOverrides,
  updateSettings,
  type Settings,
} from './settings';

const LB_PER_KG = 2.20462262;

/** Parses the integer build number from `REV` (e.g. `"v0.255"` -> `255`). */
export function parseAppBuild(rev = REV): number {
  const m = /^v\d+\.(\d+)/.exec((rev || '').trim());
  return m ? Number(m[1]) : 0;
}

export interface CoachPatchLiftSet {
  /** Match an existing set by `id` or 0-based `setIndex` inside the exercise. */
  setId?: string;
  setIndex?: number;
  /** Weight in lb (converted to canonical kg) or kg. `null` clears weight. */
  wLb?: number | null;
  wKg?: number | null;
  /** Reps (or seconds for time exercises). `null` clears reps. */
  r?: number | null;
  done?: boolean;
  kind?: SetKind;
  rpe?: number | null;
  /** Remove this set from the exercise. */
  delete?: boolean;
}

export interface CoachPatchLiftEx {
  /** Match an existing exercise in `session.exs` by `uid`, `exId`, or 0-based `exIndex`. */
  uid?: string;
  exId?: string;
  exIndex?: number;
  /** Retag this exercise to another library `exId`. */
  newExId?: string;
  /** Remove this exercise from the session. */
  delete?: boolean;
  /** Patch or delete individual sets inside this exercise. */
  sets?: CoachPatchLiftSet[];
  /** Append new sets to the end of this exercise. */
  appendSets?: { wLb?: number | null; wKg?: number | null; r?: number | null; done?: boolean; kind?: SetKind; rpe?: number }[];
}

export interface CoachPatchLiftSession {
  sessionId: string;
  /** Delete this completed Strength session from the phone. */
  delete?: boolean;
  name?: string;
  startMs?: number;
  endMs?: number | null;
  rpe?: number | null;
  note?: string | null;
  exs?: CoachPatchLiftEx[];
}

/**
 * Pure helper applying a `CoachPatchLiftSession` onto a finished `LiftSession` without
 * mutating the input. Never modifies an `'active'` in-progress workout.
 */
export function applyLiftSessionPatch(session: LiftSession, patch: CoachPatchLiftSession): LiftSession | null {
  if (!session || session.status === 'active') return null;
  const next: LiftSession = {
    ...session,
    exs: session.exs.map((ex) => ({ ...ex, sets: ex.sets.map((st) => ({ ...st })) })),
  };
  if (typeof patch.name === 'string' && patch.name.trim()) next.name = patch.name.trim();
  if (typeof patch.startMs === 'number' && Number.isFinite(patch.startMs) && patch.startMs > 0) next.startMs = patch.startMs;
  if (patch.endMs !== undefined) next.endMs = patch.endMs;
  if (patch.rpe !== undefined) {
    next.rpe = patch.rpe == null ? null : Math.max(3, Math.min(10, Math.round(patch.rpe)));
  }
  if (patch.note !== undefined) {
    if (patch.note == null || !patch.note.trim()) delete next.note;
    else next.note = patch.note.trim();
  }

  const resolveWeightKg = (p: { wLb?: number | null; wKg?: number | null }): number | null | undefined => {
    if (p.wKg !== undefined) return p.wKg == null ? null : Math.max(0, Number(p.wKg));
    if (p.wLb !== undefined) return p.wLb == null ? null : Math.max(0, Math.round((p.wLb / LB_PER_KG) * 1000) / 1000);
    return undefined;
  };

  if (Array.isArray(patch.exs)) {
    const deleteExUids = new Set<string>();
    for (const exPatch of patch.exs) {
      let targetIdx = -1;
      if (exPatch.uid) targetIdx = next.exs.findIndex((e) => e.uid === exPatch.uid);
      else if (typeof exPatch.exIndex === 'number' && exPatch.exIndex >= 0 && exPatch.exIndex < next.exs.length) targetIdx = exPatch.exIndex;
      else if (exPatch.exId) targetIdx = next.exs.findIndex((e) => e.exId === exPatch.exId);
      if (targetIdx < 0) continue;

      const target = next.exs[targetIdx];
      if (exPatch.delete) {
        deleteExUids.add(target.uid);
        continue;
      }
      if (typeof exPatch.newExId === 'string' && exPatch.newExId.trim()) {
        target.exId = exPatch.newExId.trim();
      }
      if (Array.isArray(exPatch.sets)) {
        const delSetIds = new Set<string>();
        for (const sp of exPatch.sets) {
          let sIdx = -1;
          if (sp.setId) sIdx = target.sets.findIndex((st) => st.id === sp.setId);
          else if (typeof sp.setIndex === 'number' && sp.setIndex >= 0 && sp.setIndex < target.sets.length) sIdx = sp.setIndex;
          if (sIdx < 0) continue;
          const st = target.sets[sIdx];
          if (sp.delete) {
            delSetIds.add(st.id);
            continue;
          }
          const wKg = resolveWeightKg(sp);
          if (wKg !== undefined) {
            st.w = wKg;
            st.wAuto = false;
          }
          if (sp.r !== undefined) {
            st.r = sp.r == null ? null : Math.max(0, Math.round(sp.r));
            st.rAuto = false;
          }
          if (typeof sp.done === 'boolean') st.done = sp.done;
          if (sp.kind) st.kind = sp.kind;
          if (sp.rpe !== undefined) {
            if (sp.rpe == null) delete st.rpe;
            else st.rpe = Math.max(3, Math.min(10, Math.round(sp.rpe)));
          }
        }
        if (delSetIds.size > 0) {
          target.sets = target.sets.filter((st) => !delSetIds.has(st.id));
        }
      }
      if (Array.isArray(exPatch.appendSets)) {
        for (let ai = 0; ai < exPatch.appendSets.length; ai++) {
          const ap = exPatch.appendSets[ai];
          const wKg = resolveWeightKg(ap) ?? null;
          const newSet: LiftSet = {
            id: `cp_${target.uid}_${Date.now().toString(36)}_${ai}`,
            w: wKg,
            r: ap.r == null ? null : Math.max(0, Math.round(ap.r)),
            done: ap.done ?? true,
            kind: ap.kind ?? 'n',
            ...(typeof ap.rpe === 'number' ? { rpe: Math.max(3, Math.min(10, Math.round(ap.rpe))) } : {}),
          };
          target.sets.push(newSet);
        }
      }
    }
    if (deleteExUids.size > 0) {
      next.exs = next.exs.filter((e) => !deleteExUids.has(e.uid));
    }
  }
  return next;
}

export type CoachPatchableSettings = Partial<Pick<
  Settings,
  | 'ftp'
  | 'hrMax'
  | 'recoveryMode'
  | 'recoveryHrPct'
  | 'restDay'
  | 'wallboardRelayEnabled'
  | 'gymCamEnabled'
  | 'voiceRoomEnabled'
  | 'freestyleTread'
  | 'programOrder'
  | 'programHidden'
  | 'spinProgramOrder'
  | 'spinProgramHidden'
  | 'treadmillProgramOrder'
  | 'treadmillProgramHidden'
>>;

export interface CoachQueuePatch {
  /** Switch active training block (built-in or pushed via `customPlans`). */
  planId?: string;
  /** Jump to a specific 0-based step index inside the active plan. */
  stepIndex?: number;
  /** Stage the active step on a specific date (`YYYY-MM-DD`) or `null` for today. */
  stagedDate?: string | null;
  /** Reset `completedSlots` / `slotDates` when switching plans or jumping steps. */
  resetStepProgress?: boolean;
  /** Clear existing `planStepOverrides` (recommended when switching to a brand-new mesocycle). */
  clearPlanStepOverrides?: boolean;
}

export interface CoachAttachVideo {
  id: string;
  sessionId: string;
  exId: string;
  setId: string;
  lanUrl: string;
  camera?: string;
  fileName?: string;
  durationSec?: number;
  bytes?: number;
  clipStartMs?: number;
  clipEndMs?: number;
  hasAudio?: boolean;
  uri?: string;
  thumb?: string;
  ms?: number;
}

export type CoachRepairCardio = CardioRepairSpec;
export type { CoachPullIntervals };

export interface CoachPatch {
  /** Globally unique patch id (e.g. "2026-11-25-z5-targets-v1"). Applied at most once per device. */
  id: string;
  /** Short human-readable summary shown in the 1-line confirmation toast. */
  label?: string;
  /** Minimum APK build number required to apply this patch; older builds leave it untouched for retry after update. */
  minBuild?: number;
  /** Optional YYYY-MM-DD expiration date; patches past this date are marked skipped without applying. */
  expiresAfter?: string;
  /** Optional RollingPlan id; when set, `planStepOverrides` only apply if `queue.planId` matches. */
  planId?: string;
  /** Upsert custom cardio programs (AirBike, Spin, Treadmill) without an APK rebuild. */
  customPrograms?: Program[];
  /** Upsert custom rolling training plans (e.g. Phase 2 / Phase 3 mesocycles) without an APK rebuild. */
  customPlans?: RollingPlan[];
  /** Switch active plan or reposition the rolling queue without an APK rebuild. */
  queuePatch?: CoachQueuePatch;
  /** Direct per-program work targets (whole RPM for AirBike, watts for Spin ERG, mph for Treadmill). */
  programTargets?: Record<string, number>;
  /** Per-program non-primary phase overrides (walk/rest speed, incline, warmup/cooldown duration). */
  programPhaseOverrides?: Record<string, ProgramPhaseOverrides>;
  /** Safe non-secret preference updates (never touches apiKey or athleteId). */
  settings?: CoachPatchableSettings;
  /** Upsert lifting routines by `id` into IndexedDB (`lift_routines`). */
  routines?: Routine[];
  /** Update assigned camera arrays per `exId` in IndexedDB (`lift_ex`). */
  exerciseCams?: Record<string, string[]>;
  /** Append one-off carry-over / extra workouts (deduplicated by `id`). */
  extras?: ExtraWorkout[];
  /** Declarative per-step overrides applied on top of the active RollingPlan. */
  planStepOverrides?: Record<number, PlanStepOverride>;
  /** Attach recovered or server-cut Gym Cam clips onto existing sets by `(sessionId, setId)`. */
  attachVideos?: CoachAttachVideo[];
  /** Smooth dropped/zeroed speed, incline, or HR windows inside saved cardio workouts (`workouts_meta` + `workout_samples`). */
  repairCardio?: CoachRepairCardio[];
  /** Pull clean repaired 1 Hz streams & summary stats from Intervals.icu into saved local cardio workouts. */
  pullFromIntervals?: CoachPullIntervals[];
  /** Delete accidental or duplicate saved cardio workouts by `workoutId`. */
  deleteCardio?: string[];
  /** Modify or delete completed Strength workouts (`lift_sessions`) without an APK rebuild. */
  patchLiftSessions?: CoachPatchLiftSession[];
}

export interface CoachPatchFeed {
  schema: number;
  patches: CoachPatch[];
}

export interface CoachPatchDeps {
  getSettings: () => Settings;
  updateSettings: (patch: Partial<Settings>) => Settings;
  todayYmd: () => string;
  nowMs: () => number;
  appBuild?: () => number;
  upsertRoutine: (r: Routine) => Promise<void>;
  updateExerciseCams: (exId: string, cams: string[]) => Promise<void>;
  attachVideo?: (v: CoachAttachVideo) => Promise<void>;
  repairCardio?: (spec: CoachRepairCardio) => Promise<void>;
  pullFromIntervals?: (spec: CoachPullIntervals) => Promise<void>;
  deleteCardio?: (workoutId: string) => Promise<void>;
  patchLiftSession?: (spec: CoachPatchLiftSession) => Promise<void>;
}

export interface CoachApplyResult {
  applied: CoachPatch[];
  skippedExpired: number;
  deferredMinBuild?: number;
  deferredFailed?: number;
  latestLabel: string | null;
}

export interface CoachSyncResult {
  ok: boolean;
  throttled?: boolean;
  offline?: boolean;
  appliedCount: number;
  latestLabel: string | null;
  error?: string;
}

const THROTTLE_MS = 5 * 60_000;
const FETCH_TIMEOUT_MS = 6_000;
let lastAttemptMs = 0;
let inflight: Promise<CoachSyncResult> | null = null;

const localYmd = (d = new Date()): string =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

const defaultDeps: CoachPatchDeps = {
  getSettings,
  updateSettings,
  todayYmd: () => localYmd(),
  nowMs: () => Date.now(),
  appBuild: () => parseAppBuild(),
  upsertRoutine: async (r) => {
    await lifts.ready;
    await lifts.saveRoutine(r);
  },
  updateExerciseCams: async (exId, cams) => {
    await lifts.ready;
    const prev = lifts.row(exId);
    const next: ExRow = { ...(prev ?? { id: exId }), cams: [...cams] };
    delete next.camPref;
    await lifts.saveRow(next);
  },
  attachVideo: async (v) => {
    await lifts.ready;
    const s = lifts.sessions.get(v.sessionId);
    if (!s) return;
    let targetSet: LiftSet | undefined;
    for (const se of s.exs) {
      const hit = se.sets.find((st) => st.id === v.setId);
      if (hit) { targetSet = hit; break; }
    }
    if (!targetSet) return;
    const meta: VideoMeta = {
      id: v.id,
      sessionId: v.sessionId,
      exId: v.exId,
      setId: v.setId,
      ms: v.ms ?? Date.now(),
      mime: 'video/mp4',
      bytes: v.bytes ?? 0,
      thumb: v.thumb ?? '',
      linkOnly: true,
      source: 'gymcam',
      camera: v.camera || 'Rack Cam',
      lanUrl: v.lanUrl,
      ...(v.fileName ? { fileName: v.fileName } : {}),
      ...(v.durationSec ? { durationSec: v.durationSec } : {}),
      ...(v.clipStartMs != null ? { clipStartMs: v.clipStartMs } : {}),
      ...(v.clipEndMs != null ? { clipEndMs: v.clipEndMs } : {}),
      ...(v.hasAudio !== undefined ? { hasAudio: !!v.hasAudio } : {}),
      ...(v.uri ? { uri: v.uri } : {}),
    };
    await lifts.addVideo(meta);
    if (!(targetSet.vids ?? []).includes(meta.id)) {
      targetSet.vids = [...(targetSet.vids ?? []), meta.id];
      lifts.saveSession(s, true);
    }
  },
  repairCardio: async (spec) => {
    const hasSpeed = Array.isArray(spec.smoothRanges) && spec.smoothRanges.length > 0;
    const hasHr = Array.isArray(spec.hrRanges) && spec.hrRanges.length > 0;
    if (!hasSpeed && !hasHr) return;
    const [meta, samples] = await Promise.all([getMeta(spec.workoutId), getSamples(spec.workoutId)]);
    if (!meta || !samples.length) return;
    const wt = getSettings().weightKg ?? 88.5;
    let repaired = samples;
    if (hasSpeed) repaired = smoothCardioSamples(repaired, spec.smoothRanges!, wt);
    if (hasHr) repaired = smoothCardioHr(repaired, spec.hrRanges!);
    await replaceSamples(spec.workoutId, repaired);
    const nextMeta = { ...meta };
    if (hasSpeed && (nextMeta.distanceM != null || nextMeta.equipment === 'treadmill')) {
      nextMeta.distanceM = Math.round(repaired[repaired.length - 1].dist);
    }
    if (hasHr) {
      let hrSum = 0;
      let hrCnt = 0;
      let hrMax = 0;
      for (const s of repaired) {
        if (s.hr > 30) {
          hrSum += s.hr;
          hrCnt++;
          if (s.hr > hrMax) hrMax = s.hr;
        }
      }
      if (hrCnt > 0) {
        nextMeta.avgHr = hrSum / hrCnt;
        nextMeta.maxHr = hrMax;
      }
    }
    if (spec.activityId) {
      nextMeta.activityId = spec.activityId;
      const cur = getSettings();
      const prevConsumed = cur.queue.consumedIds ?? [];
      if (!prevConsumed.includes(spec.activityId)) {
        updateSettings({
          queue: { ...cur.queue, consumedIds: [...prevConsumed, spec.activityId].slice(-40) },
        });
      }
    }
    if (spec.notesReplace && nextMeta.notes) {
      const [from, to] = spec.notesReplace;
      if (from) nextMeta.notes = nextMeta.notes.split(from).join(to);
    }
    await putMeta(nextMeta, true);
  },
  pullFromIntervals: async (spec) => {
    await pullCardioFromIntervals(spec);
  },
  deleteCardio: async (workoutId) => {
    await deleteWorkout(workoutId);
  },
  patchLiftSession: async (spec) => {
    await lifts.ready;
    const existing = lifts.sessions.get(spec.sessionId);
    if (!existing || existing.status === 'active') return;
    if (spec.delete) {
      await lifts.deleteSession(spec.sessionId);
      return;
    }
    const updated = applyLiftSessionPatch(existing, spec);
    if (updated) lifts.saveSession(updated, true);
  },
};

function pickAllowedSettings(raw?: CoachPatchableSettings): Partial<Settings> {
  if (!raw || typeof raw !== 'object') return {};
  const out: Partial<Settings> = {};
  if (typeof raw.ftp === 'number' && Number.isFinite(raw.ftp) && raw.ftp >= 80 && raw.ftp <= 450) {
    out.ftp = Math.round(raw.ftp);
  }
  if (typeof raw.hrMax === 'number' && Number.isFinite(raw.hrMax) && raw.hrMax >= 120 && raw.hrMax <= 230) {
    out.hrMax = Math.round(raw.hrMax);
  }
  if (raw.recoveryMode === 'timed' || raw.recoveryMode === 'gated') {
    out.recoveryMode = raw.recoveryMode;
  }
  if (typeof raw.recoveryHrPct === 'number' && Number.isFinite(raw.recoveryHrPct) && raw.recoveryHrPct >= 50 && raw.recoveryHrPct <= 90) {
    out.recoveryHrPct = Math.round(raw.recoveryHrPct);
  }
  if (raw.restDay === null || (typeof raw.restDay === 'number' && Number.isInteger(raw.restDay) && raw.restDay >= 0 && raw.restDay <= 6)) {
    out.restDay = raw.restDay;
  }
  if (typeof raw.wallboardRelayEnabled === 'boolean') out.wallboardRelayEnabled = raw.wallboardRelayEnabled;
  if (typeof raw.gymCamEnabled === 'boolean') out.gymCamEnabled = raw.gymCamEnabled;
  if (typeof raw.voiceRoomEnabled === 'boolean') out.voiceRoomEnabled = raw.voiceRoomEnabled;
  if (raw.freestyleTread && typeof raw.freestyleTread === 'object') {
    out.freestyleTread = sanitizeFreestyleTreadPrefs(raw.freestyleTread);
  }
  const cleanIdList = (v: unknown): string[] | undefined =>
    Array.isArray(v) ? Array.from(new Set(v.map((x) => (typeof x === 'string' ? x.trim() : '')).filter(Boolean))) : undefined;
  const cleanHidden = (v: unknown): string[] | null | undefined => (v === null ? null : cleanIdList(v));
  const po = cleanIdList(raw.programOrder);
  if (po) out.programOrder = po;
  const ph = cleanHidden(raw.programHidden);
  if (ph !== undefined) out.programHidden = ph;
  const spo = cleanIdList(raw.spinProgramOrder);
  if (spo) out.spinProgramOrder = spo;
  const sph = cleanHidden(raw.spinProgramHidden);
  if (sph !== undefined) out.spinProgramHidden = sph;
  const tpo = cleanIdList(raw.treadmillProgramOrder);
  if (tpo) out.treadmillProgramOrder = tpo;
  const tph = cleanHidden(raw.treadmillProgramHidden);
  if (tph !== undefined) out.treadmillProgramHidden = tph;
  return out;
}

/**
 * Applies any unapplied patches from `feed` in chronological order, recording each processed `id`
 * in `settings.appliedCoachPatches` so local edits made later on the phone are never overwritten.
 */
export async function applyCoachPatches(
  feed: CoachPatchFeed,
  deps: CoachPatchDeps = defaultDeps,
): Promise<CoachApplyResult> {
  if (!feed || feed.schema !== 1 || !Array.isArray(feed.patches)) {
    return { applied: [], skippedExpired: 0, latestLabel: null };
  }
  const today = deps.todayYmd();
  const appBuild = deps.appBuild ? deps.appBuild() : parseAppBuild();
  const applied: CoachPatch[] = [];
  let skippedExpired = 0;
  let deferredMinBuild = 0;
  let deferredFailed = 0;

  const cur0 = deps.getSettings();
  const seen = new Set(cur0.appliedCoachPatches ?? []);
  const nextTargets = { ...(cur0.programTargets ?? {}) };
  const nextPhaseOverrides: Record<string, ProgramPhaseOverrides> = { ...(cur0.programPhaseOverrides ?? {}) };
  let nextOverrides: Record<number, PlanStepOverride> = { ...(cur0.planStepOverrides ?? {}) };
  let nextCustomPrograms: Program[] = [...(cur0.customPrograms ?? [])];
  let nextCustomPlans: RollingPlan[] = [...(cur0.customPlans ?? [])];
  let nextQueue = { ...cur0.queue, extras: [...(cur0.queue.extras ?? [])] };
  let settingsDelta: Partial<Settings> = {};
  let mutatedSettings = false;
  let mutatedSeen = false;

  for (const p of feed.patches) {
    const id = typeof p?.id === 'string' ? p.id.trim() : '';
    if (!id || seen.has(id)) continue;

    if (typeof p.minBuild === 'number' && Number.isFinite(p.minBuild) && p.minBuild > appBuild) {
      deferredMinBuild++;
      continue;
    }

    if (typeof p.expiresAfter === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(p.expiresAfter) && today > p.expiresAfter) {
      seen.add(id);
      mutatedSeen = true;
      skippedExpired++;
      continue;
    }

    // Run network-dependent pulls first so an offline failure leaves `seen` untouched for retry.
    if (Array.isArray(p.pullFromIntervals) && p.pullFromIntervals.length > 0 && deps.pullFromIntervals) {
      let failed = false;
      for (const pull of p.pullFromIntervals) {
        if (!pull?.activityId) continue;
        try {
          await deps.pullFromIntervals(pull);
        } catch {
          failed = true;
          break;
        }
      }
      if (failed) {
        deferredFailed++;
        continue;
      }
    }

    if (Array.isArray(p.customPrograms) && p.customPrograms.length > 0) {
      const incoming = sanitizeCustomPrograms(p.customPrograms);
      if (incoming.length > 0) {
        const byId = new Map(nextCustomPrograms.map((cp) => [cp.id, cp]));
        for (const cp of incoming) byId.set(cp.id, cp);
        nextCustomPrograms = Array.from(byId.values());
        registerCustomPrograms(nextCustomPrograms);
        mutatedSettings = true;
      }
    }

    if (Array.isArray(p.customPlans) && p.customPlans.length > 0) {
      const incoming = sanitizeCustomPlans(p.customPlans);
      if (incoming.length > 0) {
        const byId = new Map(nextCustomPlans.map((pl) => [pl.id, pl]));
        for (const pl of incoming) byId.set(pl.id, pl);
        nextCustomPlans = Array.from(byId.values());
        registerCustomPlans(nextCustomPlans);
        mutatedSettings = true;
      }
    }

    if (p.queuePatch && typeof p.queuePatch === 'object') {
      const qp = p.queuePatch;
      if (typeof qp.planId === 'string' && qp.planId.trim()) {
        nextQueue.planId = qp.planId.trim();
        mutatedSettings = true;
      }
      if (typeof qp.stepIndex === 'number' && Number.isInteger(qp.stepIndex) && qp.stepIndex >= 0) {
        nextQueue.stepIndex = qp.stepIndex;
        mutatedSettings = true;
      }
      if (qp.stagedDate === null || (typeof qp.stagedDate === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(qp.stagedDate))) {
        nextQueue.stagedDate = qp.stagedDate;
        mutatedSettings = true;
      }
      if (qp.resetStepProgress) {
        nextQueue.completedSlots = [];
        nextQueue.completedSlotDates = {};
        nextQueue.slotDates = {};
        mutatedSettings = true;
      }
      if (qp.clearPlanStepOverrides) {
        nextOverrides = {};
        mutatedSettings = true;
      }
    }

    if (p.programTargets && typeof p.programTargets === 'object') {
      for (const [progId, rawVal] of Object.entries(p.programTargets)) {
        if (typeof rawVal !== 'number' || !Number.isFinite(rawVal) || rawVal <= 0) continue;
        const prog = programById(progId);
        nextTargets[progId] = prog ? clampProgramTarget(prog, rawVal) : Math.round(rawVal);
        mutatedSettings = true;
      }
    }

    if (p.programPhaseOverrides && typeof p.programPhaseOverrides === 'object') {
      const sanitized = sanitizeProgramPhaseOverrides(p.programPhaseOverrides);
      for (const [progId, phaseMap] of Object.entries(sanitized)) {
        const prog = programById(progId);
        const merged: ProgramPhaseOverrides = { ...(nextPhaseOverrides[progId] ?? {}) };
        for (const [kind, ov] of Object.entries(phaseMap)) {
          const k = kind as keyof ProgramPhaseOverrides;
          merged[k] = { ...(merged[k] ?? {}), ...ov };
        }
        const pruned = prog ? pruneProgramPhaseOverrides(prog, merged) : merged;
        if (Object.keys(pruned).length > 0) nextPhaseOverrides[progId] = pruned;
        else delete nextPhaseOverrides[progId];
        mutatedSettings = true;
      }
    }

    const safeSet = pickAllowedSettings(p.settings);
    if (Object.keys(safeSet).length > 0) {
      settingsDelta = { ...settingsDelta, ...safeSet };
      mutatedSettings = true;
    }

    if (Array.isArray(p.extras) && p.extras.length > 0) {
      const existingIds = new Set(nextQueue.extras.map((x) => x.id));
      for (const ex of p.extras) {
        if (!ex?.id || !ex?.name || existingIds.has(ex.id)) continue;
        nextQueue.extras.push({ ...ex });
        existingIds.add(ex.id);
        mutatedSettings = true;
      }
    }

    const planIdMatches = !p.planId || p.planId === nextQueue.planId;
    if (planIdMatches && p.planStepOverrides && typeof p.planStepOverrides === 'object') {
      for (const [k, ov] of Object.entries(p.planStepOverrides)) {
        const idx = Number(k);
        if (!Number.isInteger(idx) || idx < 0 || !ov || !Array.isArray(ov.slots) || ov.slots.length === 0) continue;
        nextOverrides[idx] = {
          ...(typeof ov.title === 'string' && ov.title.trim() ? { title: ov.title.trim() } : {}),
          ...(typeof ov.fixedDate === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(ov.fixedDate) ? { fixedDate: ov.fixedDate } : {}),
          slots: ov.slots.map((sl) => ({ ...sl })),
        };
        mutatedSettings = true;
      }
    }

    if (Array.isArray(p.routines)) {
      for (const rt of p.routines) {
        if (!rt?.id || !rt?.name || !Array.isArray(rt.items)) continue;
        await deps.upsertRoutine(rt);
      }
    }

    if (p.exerciseCams && typeof p.exerciseCams === 'object') {
      for (const [exId, rawCams] of Object.entries(p.exerciseCams)) {
        const cams = normalizeCamList(rawCams);
        if (exId && cams.length > 0) {
          await deps.updateExerciseCams(exId, cams);
        }
      }
    }

    if (Array.isArray(p.attachVideos) && deps.attachVideo) {
      for (const vid of p.attachVideos) {
        if (!vid?.id || !vid?.sessionId || !vid?.exId || !vid?.setId || !vid?.lanUrl) continue;
        await deps.attachVideo(vid);
      }
    }

    if (Array.isArray(p.repairCardio) && deps.repairCardio) {
      for (const item of p.repairCardio) {
        const hasSmooth = Array.isArray(item?.smoothRanges) && item.smoothRanges.length > 0;
        const hasHr = Array.isArray(item?.hrRanges) && item.hrRanges.length > 0;
        if (!item?.workoutId || (!hasSmooth && !hasHr)) continue;
        await deps.repairCardio(item);
      }
    }

    if (Array.isArray(p.deleteCardio) && deps.deleteCardio) {
      for (const wid of p.deleteCardio) {
        if (typeof wid === 'string' && wid.trim()) {
          await deps.deleteCardio(wid.trim());
        }
      }
    }

    if (Array.isArray(p.patchLiftSessions) && deps.patchLiftSession) {
      for (const lp of p.patchLiftSessions) {
        if (!lp?.sessionId) continue;
        await deps.patchLiftSession(lp);
      }
    }

    seen.add(id);
    mutatedSeen = true;
    applied.push(p);
  }

  const now = deps.nowMs();
  if (mutatedSettings || mutatedSeen) {
    const latestConsumed = deps.getSettings().queue?.consumedIds ?? [];
    const mergedQueue = {
      ...nextQueue,
      consumedIds: Array.from(new Set([...(nextQueue.consumedIds ?? []), ...latestConsumed])).slice(-40),
    };
    deps.updateSettings({
      ...settingsDelta,
      ...(mutatedSettings
        ? {
            programTargets: nextTargets,
            programPhaseOverrides: nextPhaseOverrides,
            planStepOverrides: nextOverrides,
            customPrograms: nextCustomPrograms,
            customPlans: nextCustomPlans,
            queue: mergedQueue,
          }
        : {}),
      appliedCoachPatches: Array.from(seen),
      coachSyncLastMs: now,
    });
  } else {
    deps.updateSettings({ coachSyncLastMs: now });
  }

  const latestLabel = applied.length
    ? (applied[applied.length - 1].label?.trim() || `Applied ${applied.length} coach update${applied.length > 1 ? 's' : ''}`)
    : null;
  return { applied, skippedExpired, deferredMinBuild, deferredFailed, latestLabel };
}

/**
 * Fetches the remote `coach-patch.json` feed silently in the background (works over 5G & Wi-Fi,
 * completely offline-safe). Throttled to once per 5 min unless `force: true`.
 */
export function syncCoachPatches(opts: { force?: boolean; silent?: boolean } = {}): Promise<CoachSyncResult> {
  if (inflight) return inflight;
  const now = Date.now();
  if (!opts.force && lastAttemptMs > 0 && now - lastAttemptMs < THROTTLE_MS) {
    return Promise.resolve({ ok: true, throttled: true, appliedCount: 0, latestLabel: null });
  }
  lastAttemptMs = now;

  const run = async (): Promise<CoachSyncResult> => {
    const baseUrl = (getSettings().coachSyncUrl || DEFAULT_COACH_SYNC_URL).trim();
    if (!baseUrl || typeof fetch === 'undefined') {
      return { ok: false, offline: true, appliedCount: 0, latestLabel: null };
    }
    const sep = baseUrl.includes('?') ? '&' : '?';
    const url = `${baseUrl}${sep}t=${Math.floor(Date.now() / 60_000)}`;
    const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), FETCH_TIMEOUT_MS) : null;
    try {
      const res = await fetch(url, { cache: 'no-store', ...(ctrl ? { signal: ctrl.signal } : {}) });
      if (!res.ok) {
        return { ok: false, appliedCount: 0, latestLabel: null, error: `HTTP ${res.status}` };
      }
      const feed = (await res.json()) as CoachPatchFeed;
      const out = await applyCoachPatches(feed);
      if (out.applied.length > 0 && out.latestLabel) {
        toast(out.latestLabel);
      }
      return { ok: true, appliedCount: out.applied.length, latestLabel: out.latestLabel };
    } catch (e) {
      return {
        ok: false,
        offline: true,
        appliedCount: 0,
        latestLabel: null,
        error: (e as Error)?.message || 'Offline',
      };
    } finally {
      if (timer) clearTimeout(timer);
    }
  };

  inflight = run().finally(() => { inflight = null; });
  return inflight;
}
