import { buildTcx } from '../domain/tcx';
import { bodyProfile, kcalFromSamples } from '../domain/energy';
import { fmtPace, paceSecPerMile } from '../domain/gps';
import { computeRuckVertGainFt } from '../domain/ruckHud';
import { patchActivity, syncAthleteFtp, uploadActivity } from '../intervals/api';
import { getSettings } from '../store/settings';
import { calendar, localDate } from '../intervals/calendar';
import { allMeta, deleteWorkout, getSamples, putMeta } from '../store/db';
import type { WorkoutMeta } from '../types';
import { syncLiftWorkout } from '../lifts/intervals';
import { lifts } from '../lifts/store';

const inflightSync = new Map<string, Promise<WorkoutMeta>>();

/**
 * Uploads a saved workout to Intervals.icu. Two idempotent steps (TCX upload, then RPE/type patch)
 * so a failure at either one is retried later without duplicating the activity.
 * Concurrent calls for the same workout id coalesce on the active promise.
 */
export function syncWorkout(meta: WorkoutMeta): Promise<WorkoutMeta> {
  const active = inflightSync.get(meta.id);
  if (active) return active;
  const run = runSyncWorkout(meta).finally(() => {
    inflightSync.delete(meta.id);
  });
  inflightSync.set(meta.id, run);
  return run;
}

async function runSyncWorkout(meta: WorkoutMeta): Promise<WorkoutMeta> {
  // Lift-tracker sessions carry a full set-by-set log: they have their own (HR or manual) upload path.
  if (meta.equipment === 'strength') {
    await lifts.ready;
    const lift = lifts.sessions.get(meta.id);
    if (lift) return syncLiftWorkout(meta, lift);
  }
  const m = { ...meta };
  try {
    if (!m.activityId) {
      const samples = await getSamples(m.id);
      let kcal: number | undefined;
      if (m.equipment === 'strength') {
        // HR-only session: estimate energy from heart rate (Keytel et al. 2005). Needs weight / age / sex
        // from the Intervals.icu profile; fetch it now if this device has not synced it yet.
        let prof = bodyProfile(getSettings());
        if (!prof) {
          await syncAthleteFtp(false).catch(() => {});
          prof = bodyProfile(getSettings());
        }
        if (prof) kcal = kcalFromSamples(samples, prof);
      } else if (m.equipment === 'treadmill') {
        const lastKcal = samples.length ? Math.round(samples[samples.length - 1].kcal) : 0;
        if (lastKcal > 0) {
          kcal = lastKcal;
        } else {
          let prof = bodyProfile(getSettings());
          if (!prof) {
            await syncAthleteFtp(false).catch(() => {});
            prof = bodyProfile(getSettings());
          }
          if (prof) kcal = kcalFromSamples(samples, prof);
        }
      }
      const tcxKind = m.equipment === 'strength' ? 'hr' : m.equipment === 'treadmill' ? 'run' : 'bike';
      const tcx = buildTcx(
        { startEpochMs: m.startEpochMs, seconds: m.seconds, kj: m.kj, kcal, samples, kind: tcxKind },
        m.name,
      );
      let desc = '';
      if (m.equipment === 'strength') {
        desc = `Armory Fit • ${m.name} • ${fmt(m.seconds)} • avg HR ${Math.round(m.avgHr)} • max HR ${Math.round(m.maxHr)}` + (kcal ? ` • ~${kcal} kcal` : '') + (m.rpe ? ` • RPE ${m.rpe}/10` : '') + (m.distanceM ? ` • ${(m.distanceM / 1609.344).toFixed(2)} mi` : '') + (m.notes ? ` • ${m.notes}` : '');
      } else if (m.equipment === 'treadmill') {
        const hasGps = !!m.outdoor || samples.some((s) => s.lat !== undefined);
        if (hasGps && !m.outdoor) m.outdoor = true;
        const distM = m.distanceM ?? (samples.length ? samples[samples.length - 1].dist : 0);
        const distMi = distM / 1609.344;
        const avgMph = m.seconds > 0 && distM > 0 ? (distM / m.seconds) * 2.236936 : 0;
        const pace = fmtPace(paceSecPerMile(m.seconds, distM));
        const incSamps = samples.filter((s) => s.inc !== undefined);
        const avgInc = incSamps.length ? incSamps.reduce((a, s) => a + (s.inc ?? 0), 0) / incSamps.length : 0;
        const elevFt = computeRuckVertGainFt(samples);
        desc = [
          `Armory Fit • ${fmt(m.seconds)}`,
          distMi > 0 ? `${distMi.toFixed(2)} mi` : '',
          avgMph > 0 ? `${avgMph.toFixed(1)} mph (${pace}/mi)` : '',
          !hasGps && avgInc > 0.05 ? `avg ${avgInc.toFixed(1)}%` : '',
          elevFt > 0 ? `+${elevFt} ft` : '',
          m.avgHr > 0 ? `avg HR ${Math.round(m.avgHr)}` : '',
          m.rpe ? `RPE ${m.rpe}/10` : '',
          m.notes ?? '',
        ].filter(Boolean).join(' • ');
      } else {
        desc = `Armory Fit • ${fmt(m.seconds)} • avg ${Math.round(m.avgW)} W • ${Math.round(m.kj)} kJ` + (m.rpe ? ` • RPE ${m.rpe}/10` : '') + (m.notes ? ` • ${m.notes}` : '');
      }
      m.activityId = await uploadActivity({
        tcx, name: m.name, description: desc, externalId: `armory-${m.id}`, pairedEventId: m.eventId,
      });
      await putMeta(m);
    }
    if (!m.patched) {
      const iType = m.programId === 'ruck'
        ? 'Walk'
        : m.equipment === 'strength'
          ? 'WeightTraining'
          : m.equipment === 'treadmill'
            ? (m.outdoor ? 'Run' : 'VirtualRun')
            : 'VirtualRide';
      await patchActivity(m.activityId, { type: iType, ...(m.rpe ? { icu_rpe: m.rpe } : {}) });
      m.patched = true;
    }
    m.upload = 'done';
    m.lastError = null;
  } catch (e) {
    m.upload = 'pending';
    m.lastError = (e as Error).message;
  }
  await putMeta(m);
  if (m.upload === 'done') {
    if (m.planSlot) calendar.markSlotDoneEarly(m.planSlot, m.activityId, localDate(new Date(m.startEpochMs)));
    void calendar.refresh();
  }
  return m;
}

/** Retries anything saved but not yet uploaded (offline at the gym, bad key, ...). */
export async function retryPending(): Promise<number> {
  let done = 0;
  for (const m of await allMeta()) {
    if (m.status === 'saved' && m.upload === 'pending') {
      const r = await syncWorkout(m);
      if (r.upload === 'done') done++;
      else if (r.lastError && /HTTP (?:401|403)\b/.test(r.lastError)) break;
    }
  }
  return done;
}

export async function pendingCount(): Promise<number> {
  return (await allMeta()).filter((m) => m.status === 'saved' && m.upload === 'pending').length;
}

export async function discard(id: string): Promise<void> {
  await deleteWorkout(id);
}

function fmt(sec: number): string {
  return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, '0')}`;
}
