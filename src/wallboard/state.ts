import { Emitter } from '../emitter';
import { hrFresh, live, recentHrPoints } from '../ble/telemetry';
import { active } from '../lifts/active';
import { gymCam } from '../lifts/gymCam';
import { liftSettings } from '../lifts/settings';
import { lifts } from '../lifts/store';
import { shortCamLabel } from '../lifts/tape';
import { voice } from '../lifts/voice';
import { calendar } from '../intervals/calendar';
import { isSessionStarted } from '../lifts/logic';
import { allMeta } from '../store/db';
import { getSettings } from '../store/settings';
import type { WorkoutMeta } from '../types';
import type { LiftSet } from '../lifts/types';
import {
  buildWallboardSnapshot, type ActiveHoldSnapshot, type WallboardCameraState, type WallboardCardioGauge,
  type WallboardCardioProfileSeg, type WallboardCardioRepSplit, type WallboardCardioSnapshot,
  type WallboardCardioZ2Stats, type WallboardHrAutoState, type WallboardHrState, type WallboardLiftExerciseSummary,
  type WallboardReplayState, type WallboardRuckSplit, type WallboardRuckStats,
  type WallboardSetClip, type WallboardStandbyCompletedItem, type WallboardState,
} from './snapshot';

export type {
  ActiveHoldSnapshot, WallboardCameraState, WallboardCardioGauge, WallboardCardioProfileSeg,
  WallboardCardioRepSplit, WallboardCardioSnapshot, WallboardCardioZ2Stats, WallboardHrAutoState, WallboardHrState,
  WallboardLiftExerciseSummary, WallboardReplayState, WallboardRuckSplit, WallboardRuckStats,
  WallboardSetClip, WallboardStandbyCompletedItem, WallboardState,
};

let cardioSnap: WallboardCardioSnapshot | null = null;
let holdSnap: ActiveHoldSnapshot | null = null;
let replaySnap: WallboardReplayState | null = null;
let cachedCardioMetas: WorkoutMeta[] = [];
let cachedCardioSig = '';
let lastLiveClip: { setId: string; cam: string; savedAtMs: number } | null = null;
export const wallboardSnapChanged = new Emitter<void>();

/** Refreshes cached saved cardio metas from IndexedDB so Standby reflects completed cardio today synchronously. */
export async function refreshWallboardCardioCache(): Promise<void> {
  try {
    const metas = await allMeta();
    const saved = metas.filter((m) => m.status === 'saved' && (m.equipment !== 'strength' || m.programId === 'ruck'));
    const sig = saved.map((m) => `${m.id}:${m.startEpochMs}:${m.seconds}`).join('|');
    cachedCardioMetas = saved;
    if (sig !== cachedCardioSig) {
      cachedCardioSig = sig;
      wallboardSnapChanged.emit();
    }
  } catch {
    /* IndexedDB unavailable in Node test environments */
  }
}

export function setWallboardCardioState(snap: WallboardCardioSnapshot | null): void {
  cardioSnap = snap;
  wallboardSnapChanged.emit();
}

export function setWallboardHoldState(snap: ActiveHoldSnapshot | null): void {
  holdSnap = snap;
  wallboardSnapChanged.emit();
}

export function getWallboardReplay(): WallboardReplayState | null {
  return replaySnap;
}

export function setWallboardReplay(snap: WallboardReplayState | null): void {
  replaySnap = snap;
  wallboardSnapChanged.emit();
}

/** Reads live store/BLE singletons and builds the current TV wallboard snapshot. */
export function buildWallboardState(now = Date.now()): WallboardState {
  const rawActive = lifts.active;
  const s = rawActive && (isSessionStarted(rawActive) || voice.isLiftScreenMounted()) ? rawActive : undefined;
  const camArmed = gymCam.armed;
  const camGuest = gymCam.guestArmed;
  const savingCams = gymCam.savingCameras().map(shortCamLabel).filter(Boolean);
  const camSaving = !!gymCam.savingSetId || gymCam.savingGuest;
  const camera: WallboardCameraState | null = (camArmed || camGuest || camSaving)
    ? {
        recording: !!(camArmed || camGuest),
        saving: camSaving,
        guest: !!(camGuest || gymCam.savingGuest),
        cameras: camGuest
          ? (camGuest.camera ? [shortCamLabel(camGuest.camera)] : [])
          : camArmed
            ? (camArmed.cameras.length ? camArmed.cameras : [camArmed.camera]).map(shortCamLabel).filter(Boolean)
            : savingCams,
        ...(camGuest?.startEpochMs || camArmed?.startEpochMs
          ? { startedAtMs: camGuest?.startEpochMs ?? camArmed?.startEpochMs }
          : {}),
      }
    : null;

  if (camArmed) lastLiveClip = { setId: camArmed.setId, cam: camArmed.camera || camArmed.cameras[0] || '', savedAtMs: 0 };
  const clipOf = (set: LiftSet): WallboardSetClip | null => {
    if (gymCam.isArmed(set.id) && camArmed) {
      const cam = camArmed.camera || camArmed.cameras[0] || '';
      return cam ? { state: 'rec', setId: set.id, camera: shortCamLabel(cam), liveUrl: gymCam.streamUrl(cam) } : null;
    }
    if (gymCam.isSaving(set.id)) {
      const savingInfo = gymCam.savingInfo(set.id);
      const fallback = lastLiveClip?.setId === set.id ? lastLiveClip : null;
      const cam = savingInfo?.cam || fallback?.cam || '';
      if (cam) {
        const ts = savingInfo?.startedAtMs || (fallback ? (fallback.savedAtMs ||= now) : now);
        return {
          state: 'saving',
          setId: set.id,
          camera: shortCamLabel(cam),
          freezeUrl: gymCam.croppedSnapshotUrl(cam, ts),
        };
      }
    }
    for (const vid of set.vids ?? []) {
      const m = lifts.videos.get(vid);
      const url = m ? gymCam.resolveLanUrl(m.lanUrl) : '';
      if (m && url) {
        const thumbUrl = gymCam.clipThumbUrl(m.lanUrl || url, 360) || m.thumb || '';
        return {
          state: 'ready',
          setId: set.id,
          camera: shortCamLabel(m.camera || ''),
          url,
          ...(thumbUrl ? { thumbUrl } : {}),
          ...(m.trimStartSec ? { trimStartSec: m.trimStartSec } : {}),
          ...(m.trimEndSec ? { trimEndSec: m.trimEndSec } : {}),
        };
      }
    }
    return null;
  };

  const st = getSettings();
  return buildWallboardSnapshot({
    now,
    settings: st,
    unit: liftSettings().unit,
    hr: { bpm: live.hr, fresh: hrFresh(now), recentPoints: recentHrPoints(60_000, now) },
    voice: {
      listening: voice.isAnyListening(),
      armed: voice.isArmed(now),
      wakeWord: voice.activeWakeWord(st),
      banner: voice.lastAction,
      cursor: voice.cursor,
    },
    camera,
    clipOf,
    cardioSnap,
    holdSnap,
    replaySnap,
    activeSession: s,
    elapsedSec: s ? active.elapsedSec() : 0,
    rest: active.rest,
    todayItems: calendar.items,
    finishedTodayLifts: lifts.finished(),
    finishedTodayCardio: cachedCardioMetas,
    routines: [...lifts.routines.values()],
    exOf: lifts.exOrStub,
    e1rmOf: (exId) => lifts.bestE1rm(exId),
    prevOf: (se) => (s ? lifts.previous(se.exId, s.startMs, s.id) : null),
  });
}
