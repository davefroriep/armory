import { bodyProfile, kcalFromSamples } from '../domain/energy';
import { buildTcx } from '../domain/tcx';
import { createManualActivity, patchActivity, syncAthleteFtp, uploadActivity } from '../intervals/api';
import { calendar, localDate } from '../intervals/calendar';
import { getSettings } from '../store/settings';
import { getMeta, getSamples, putMeta, replaceSamples } from '../store/db';
import { compactSamplesToDuration } from '../workout/recorder';
import type { WorkoutMeta } from '../types';
import { sessionStats } from './calc';
import { liftSettings } from './settings';
import { setSessionElapsedSec } from './logic';
import { lifts } from './store';
import { intervalsDescription } from './summary';
import type { LiftSession } from './types';

const localIso = (ms: number): string => {
  const d = new Date(ms);
  const p = (n: number): string => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
};

/** Heart-rate summary for a recorded second-by-second session (null when no strap data). */
export function hrSummary(meta: WorkoutMeta, samples: { hr: number }[]): { avg: number; max: number; kcal: number | null; has: boolean } {
  const hrs = samples.filter((s) => s.hr > 30);
  const has = hrs.length >= 30;
  const prof = bodyProfile(getSettings());
  return {
    has,
    avg: has ? hrs.reduce((a, s) => a + s.hr, 0) / hrs.length : 0,
    max: has ? Math.max(...hrs.map((s) => s.hr)) : 0,
    kcal: has && prof ? kcalFromSamples(samples as never[], prof) : null,
  };
}

/**
 * Uploads a finished lift session to Intervals.icu, fully automatically:
 *  1. activity created (HR strap data -> TCX with the heart-rate trace, otherwise a manual activity),
 *  2. patched with type WeightTraining, the lift log as the description, and the effort rating.
 * Both steps are idempotent so a failure at either is simply retried later (offline at the gym is fine).
 */
type SyncTrackedMeta = WorkoutMeta & {
  syncRev?: number;
  syncedRev?: number;
};

const chain = new Map<string, Promise<unknown>>();
const targetRev = new Map<string, number>();

/** Serialised per session, so tapping an effort rating mid-upload can never create a second activity or drop edits. */
export function syncLiftWorkout(meta: WorkoutMeta, s: LiftSession): Promise<WorkoutMeta> {
  const prev = chain.get(meta.id) ?? Promise.resolve();
  const next = prev.catch(() => {}).then(async () => runSync(((await getMeta(meta.id)) ?? meta) as SyncTrackedMeta, s));
  chain.set(meta.id, next);
  void next.finally(() => { if (chain.get(meta.id) === next) chain.delete(meta.id); });
  return next;
}

async function runSync(meta: SyncTrackedMeta, fallbackSession: LiftSession): Promise<WorkoutMeta> {
  const s = lifts.sessions.get(meta.id) ?? fallbackSession;
  const wantRev = Math.max(meta.syncRev ?? 0, targetRev.get(meta.id) ?? 0);
  const doneRev = meta.syncedRev ?? (meta.patched ? (meta.syncRev ?? 0) : -1);
  if (meta.upload === 'done' && meta.patched && meta.activityId && doneRev >= wantRev) return meta;
  const m: SyncTrackedMeta = { ...meta, syncRev: wantRev };
  const revAtStart = wantRev;
  try {
    const samples = await getSamples(m.id);
    let hr = hrSummary(m, samples);
    if (hr.has && hr.kcal == null && !bodyProfile(getSettings())) {
      await syncAthleteFtp(false).catch(() => {});
      hr = hrSummary(m, samples);
    }
    const liveSession = lifts.sessions.get(m.id) ?? s;
    const unit = liftSettings().unit;
    const effRpe = liveSession.rpe ?? m.rpe;
    if (effRpe != null) m.rpe = effRpe;
    const desc = intervalsDescription({ ...liveSession, rpe: effRpe }, { unit, exOf: lifts.exOrStub, prs: lifts.prs(), avgHr: hr.avg, maxHr: hr.max, kcal: hr.kcal });
    const stats = sessionStats(liveSession, lifts.exOrStub);
    const secs = Math.max(60, stats.durationSec);
    const kgLifted = Math.round(stats.volumeKg);

    if (!m.activityId) {
      const ext = `armory-${m.id}`;
      if (hr.has) {
        const tcx = buildTcx({ startEpochMs: m.startEpochMs, seconds: m.seconds, kj: 0, kcal: hr.kcal ?? undefined, samples, kind: 'hr' }, m.name);
        m.activityId = await uploadActivity({ tcx, name: m.name, description: `Armory Fit · ${m.name}`, externalId: ext, pairedEventId: m.eventId });
      } else {
        m.activityId = await createManualActivity({ startLocalIso: localIso(m.startEpochMs), name: m.name, description: `Armory Fit · ${m.name}`, seconds: secs, type: 'WeightTraining', externalId: ext, pairedEventId: m.eventId, kgLifted });
      }
      // Intermediate save skips metaSaved emit so auto-backup doesn't fire twice for one upload.
      await putMeta(m, false);
    }
    if (!m.patched || doneRev < revAtStart) {
      const patchSession = lifts.sessions.get(m.id) ?? liveSession;
      const patchRpe = patchSession.rpe ?? m.rpe;
      if (patchRpe != null) m.rpe = patchRpe;
      const patchDesc = patchSession === liveSession
        ? desc
        : intervalsDescription({ ...patchSession, rpe: patchRpe }, { unit, exOf: lifts.exOrStub, prs: lifts.prs(), avgHr: hr.avg, maxHr: hr.max, kcal: hr.kcal });
      const patchStats = patchSession === liveSession ? stats : sessionStats(patchSession, lifts.exOrStub);
      const patchSecs = Math.max(60, patchStats.durationSec);
      const patchKg = Math.round(patchStats.volumeKg);
      await patchActivity(m.activityId, { type: 'WeightTraining', name: m.name, description: patchDesc, ...(m.rpe ? { icu_rpe: m.rpe } : {}) });
      m.syncedRev = revAtStart;
      // Intervals.icu has a native "kg lifted" field; best-effort so an unexpected rejection never blocks the log.
      if (patchKg > 0) await patchActivity(m.activityId, { kg_lifted: patchKg }).catch(() => {});
      if (patchSecs > 0) await patchActivity(m.activityId, { moving_time: patchSecs, elapsed_time: patchSecs }).catch(() => {});
    }
    const latestWant = Math.max(revAtStart, targetRev.get(m.id) ?? 0);
    m.syncRev = latestWant;
    if (latestWant > revAtStart) {
      m.patched = false;
      m.upload = 'pending';
    } else {
      m.patched = true;
      m.upload = 'done';
      m.lastError = null;
    }
  } catch (e) {
    m.upload = 'pending';
    m.lastError = (e as Error).message;
  }
  await putMeta(m, m.upload === 'done');
  if (m.upload === 'done') {
    const doneSession = lifts.sessions.get(m.id) ?? s;
    if (doneSession.planSlot) calendar.markSlotDoneEarly(doneSession.planSlot, m.activityId, localDate(new Date(doneSession.startMs)));
    void calendar.refresh();
  }
  return m;
}

/** After the effort rating or an edit to a saved session: re-send the description / RPE. */
export async function resyncSession(sessionId: string): Promise<WorkoutMeta | null> {
  const meta = (await getMeta(sessionId)) as SyncTrackedMeta | undefined;
  const s = lifts.sessions.get(sessionId);
  if (!meta || !s || meta.status !== 'saved') return null;
  const nextRev = Math.max(meta.syncRev ?? 0, meta.syncedRev ?? 0, targetRev.get(sessionId) ?? 0) + 1;
  targetRev.set(sessionId, nextRev);
  meta.syncRev = nextRev;
  meta.rpe = s.rpe;
  meta.seconds = Math.max(0, sessionStats(s, lifts.exOrStub).durationSec);
  meta.patched = false;
  meta.upload = 'pending';
  await putMeta(meta, false);
  return syncLiftWorkout(meta, s);
}

/** Updates a finished session's duration, compacts any idle HR gaps, and re-syncs Intervals.icu. */
export async function updateFinishedDuration(sessionId: string, targetSec: number): Promise<boolean> {
  const s = lifts.sessions.get(sessionId);
  if (!s || s.status !== 'done') return false;
  if (!setSessionElapsedSec(s, targetSec)) return false;
  lifts.saveSession(s, true);
  if (typeof indexedDB !== 'undefined') {
    const prevSamples = await getSamples(s.id);
    const targetCount = Math.max(0, Math.round(targetSec));
    if (prevSamples.length > targetCount + 1) {
      await replaceSamples(s.id, compactSamplesToDuration(prevSamples, targetCount));
    }
  }
  void resyncSession(s.id);
  return true;
}
