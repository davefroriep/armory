import { audio, buzz } from '../audio/audio';
import { parseExtraKey, parseSlotKey } from '../domain/plan';
import { calendar } from '../intervals/calendar';
import { onNativeRelayTick } from '../native/service';
import { activePlan, getSettings, updateSettings } from '../store/settings';
import { setWallboardHoldState, setWallboardReplay } from '../wallboard/state';
import { wallboard } from '../wallboard/sync';
import { active } from './active';
import { advanceCursorAfterLog, resolveTargetSet } from './cursor';
import { gymCam } from './gymCam';
import {
  addSet, buildExercise, camsForExercise, canLog, collectUnfinishedItems, deleteSet, editReps, editWeight,
  forward, hasLogged, isSessionStarted, toggleDone,
} from './logic';
import { matchRoutineByTitle } from './seed';
import { fromDisplay, liftSettings } from './settings';
import { lifts } from './store';
import type { LiftSession, Routine, RoutineItem, SessionEx } from './types';
import { voice, type RemoteCommandFrame, type RemoteCommandResult } from './voice';

let fallbackHold: {
  sessionId: string;
  exUid: string;
  setId: string;
  endMs: number;
  timer: ReturnType<typeof setInterval> | null;
} | null = null;
let offFallbackHoldTick: (() => void) | null = null;

function clearFallbackHold(): void {
  if (fallbackHold?.timer) clearInterval(fallbackHold.timer);
  fallbackHold = null;
  offFallbackHoldTick?.();
  offFallbackHoldTick = null;
  setWallboardHoldState(null);
}

function tickFallbackHold(): void {
  const fh = fallbackHold;
  if (!fh) return;
  if (Date.now() < fh.endMs) return;
  const s = lifts.active;
  clearFallbackHold();
  if (liftSettings().restSound) audio.chime();
  buzz([220, 90, 220]);
  if (!s || s.id !== fh.sessionId) return;
  const seIdx = s.exs.findIndex((e) => e.uid === fh.exUid);
  if (seIdx < 0) return;
  const se = s.exs[seIdx];
  const setIdx = se.sets.findIndex((x) => x.id === fh.setId);
  if (setIdx < 0) return;
  const set = se.sets[setIdx];
  const ex = lifts.exOrStub(se.exId);
  if (!set.done && canLog(set, ex)) {
    const logged = toggleDone(se, setIdx, ex);
    if (logged) {
      voice.recordLoggedExercise(se.uid);
      active.ensureStarted(s);
      active.afterSetLogged(s, seIdx, setIdx);
      voice.cursor = advanceCursorAfterLog(s.exs, { exIdx: seIdx, setIdx });
      lifts.saveSession(s, true);
    }
  }
  wallboard.pushNow();
}

function startFallbackHold(s: LiftSession, se: SessionEx, setIdx: number, seconds?: number): boolean {
  const set = se.sets[setIdx];
  if (!set) return false;
  clearFallbackHold();
  const sec = Math.max(1, Math.round(seconds ?? set.r ?? 45));
  set.r = sec;
  set.rAuto = false;
  active.ensureStarted(s);
  if (liftSettings().restSound) audio.unlock();
  const endMs = Date.now() + sec * 1000;
  const timer = typeof setInterval !== 'undefined' ? setInterval(tickFallbackHold, 250) : null;
  fallbackHold = { sessionId: s.id, exUid: se.uid, setId: set.id, endMs, timer };
  offFallbackHoldTick = onNativeRelayTick(tickFallbackHold);
  setWallboardHoldState({ exUid: se.uid, setId: set.id, label: lifts.exOrStub(se.exId).name, endMs, totalSec: sec });
  lifts.saveSession(s, true);
  return true;
}

function findSet(s: LiftSession, exUid: string, setId: string): { exIdx: number; setIdx: number } | null {
  const exIdx = s.exs.findIndex((e) => e.uid === exUid);
  if (exIdx < 0) return null;
  const setIdx = s.exs[exIdx].sets.findIndex((x) => x.id === setId);
  if (setIdx < 0) return null;
  return { exIdx, setIdx };
}

function resolveStartSpec(payload: Record<string, unknown>): {
  name: string;
  routine?: Routine;
  items?: RoutineItem[];
  planSlot?: string | null;
} {
  const planSlot = typeof payload.planSlot === 'string' && payload.planSlot.trim() ? payload.planSlot.trim() : null;
  const routineId = typeof payload.routineId === 'string' && payload.routineId.trim() ? payload.routineId.trim() : null;
  if (planSlot) {
    const todayIt = calendar.items.find((it) => it.planSlot === planSlot);
    if (todayIt) {
      if (todayIt.items?.length) {
        return { name: todayIt.slot.name, items: todayIt.items, planSlot };
      }
      const matched = matchRoutineByTitle(todayIt.slot.name, lifts.sortedRoutines());
      return { name: matched?.name ?? todayIt.slot.name, routine: matched, planSlot };
    }
    const extraId = parseExtraKey(planSlot);
    if (extraId) {
      const ex = getSettings().queue.extras?.find((x) => x.id === extraId);
      if (ex) {
        const matched = !ex.items?.length ? matchRoutineByTitle(ex.name, lifts.sortedRoutines()) : undefined;
        return { name: matched?.name ?? ex.name, routine: matched, items: ex.items, planSlot };
      }
    }
    const parsed = parseSlotKey(planSlot);
    const slot = parsed ? activePlan().steps[parsed.stepIndex]?.slots[parsed.slotIndex] : undefined;
    if (slot) {
      const matched = matchRoutineByTitle(slot.name, lifts.sortedRoutines());
      return { name: matched?.name ?? slot.name, routine: matched, planSlot };
    }
  }
  if (routineId) {
    const r = lifts.routines.get(routineId);
    if (r) {
      const match = calendar.forEquipment('strength').find((it) => !it.items?.length && matchRoutineByTitle(it.slot.name, [r]));
      return { name: r.name, routine: r, planSlot: match?.planSlot ?? null };
    }
  }
  return { name: 'Custom Workout' };
}

function buildSessionExs(routine?: Routine, items?: RoutineItem[]): SessionEx[] {
  const src = items ?? routine?.items ?? [];
  const unit = liftSettings().unit;
  const exs = src.flatMap((it, i) => {
    const ex = lifts.exercise(it.exId);
    return ex
      ? [buildExercise(it.exId, it.sets, lifts.previous(it.exId), !!it.ss, routine ? i : undefined, {
          rx: it.rx,
          ex,
          base1RmKg: lifts.bestE1rm(it.exId),
          unit,
        })]
      : [];
  });
  if (exs.length) delete exs[exs.length - 1].ss;
  return exs;
}

/** Executes a two-way command received from the OptiPlex `/remote` web interface against live Pixel state. */
export async function executeRemoteCommand(cmd: RemoteCommandFrame): Promise<RemoteCommandResult> {
  const action = cmd.action.trim();
  const payload = cmd.payload ?? {};

  if (action === 'start_workout') {
    if (lifts.active) {
      if (!isSessionStarted(lifts.active)) {
        await active.discard();
      } else {
        wallboard.pushNow();
        return { ok: true, message: `Resumed ${lifts.active.name}` };
      }
    }
    const spec = resolveStartSpec(payload);
    const exs = buildSessionExs(spec.routine, spec.items);
    const sess = await active.start({
      name: spec.name,
      routineId: spec.routine?.id ?? null,
      eventId: null,
      planSlot: spec.planSlot ?? null,
      exs,
    });
    active.ensureStarted(sess, true);
    if (typeof location !== 'undefined') location.hash = '#/strength/session';
    wallboard.pushNow();
    return { ok: true, message: `Started ${sess.name}` };
  }

  const s = lifts.active;
  if (!s) {
    return { ok: false, error: 'No active workout' };
  }

  if (action === 'ensure_started') {
    active.ensureStarted(s, true);
    wallboard.pushNow();
    return { ok: true, message: `${s.name} clock running` };
  }

  if (action === 'pause_workout') {
    clearFallbackHold();
    const ok = active.pause();
    wallboard.pushNow();
    return ok ? { ok: true, message: 'Workout paused' } : { ok: false, error: 'Workout already paused or not started' };
  }

  if (action === 'resume_workout') {
    const ok = active.resume();
    wallboard.pushNow();
    return ok ? { ok: true, message: 'Workout resumed' } : { ok: false, error: 'Workout is not paused' };
  }

  if (action === 'discard_workout') {
    clearFallbackHold();
    await active.discard();
    if (typeof location !== 'undefined' && location.hash.startsWith('#/strength/session')) {
      location.replace('#/strength');
    }
    wallboard.pushNow();
    return { ok: true, message: 'Workout discarded' };
  }

  if (action === 'finish_workout') {
    clearFallbackHold();
    if (!s.exs.some(hasLogged)) {
      await active.discard();
      if (typeof location !== 'undefined' && location.hash.startsWith('#/strength/session')) {
        location.replace('#/strength');
      }
      wallboard.pushNow();
      return { ok: true, message: 'Discarded empty workout' };
    }
    const mode = String(payload.unfinishedMode ?? 'check').toLowerCase();
    const unfinished = collectUnfinishedItems(s);
    if (unfinished.length > 0 && mode === 'check') {
      const leftSets = unfinished.reduce((n, x) => n + x.sets, 0);
      const summary = unfinished.map((u) => `${lifts.exOrStub(u.exId).name} (${u.sets})`).join(' · ');
      return {
        ok: false,
        needsConfirm: true,
        unfinishedCount: leftSets,
        message: `${leftSets} unfinished set${leftSets === 1 ? '' : 's'}: ${summary}`,
      };
    }
    if (unfinished.length > 0 && (mode === 'later_today' || mode === 'tomorrow')) {
      const summary = unfinished.map((u) => `${lifts.exOrStub(u.exId).name} (${u.sets})`).join(' · ');
      calendar.scheduleSkippedMakeup({
        sessionId: s.id,
        name: s.name,
        items: unfinished,
        when: mode === 'later_today' ? 'today' : 'tomorrow',
        description: `Remaining from ${s.name}: ${summary}`,
      });
    }
    const res = await active.finish();
    if (typeof location !== 'undefined' && res) {
      location.hash = `#/strength/workout/${res.session.id}`;
    }
    wallboard.pushNow();
    return res ? { ok: true, message: `Finished ${res.session.name}` } : { ok: false, error: 'Could not finish workout' };
  }

  if (action === 'edit_set') {
    const ptr = findSet(s, String(payload.exUid ?? ''), String(payload.setId ?? ''));
    if (!ptr) return { ok: false, error: 'Set not found' };
    const se = s.exs[ptr.exIdx];
    const set = se.sets[ptr.setIdx];
    const u = liftSettings().unit;
    voice.recordEditedSet(s.id, se.uid, set.id, se.sets);
    if ('weight' in payload) {
      const wRaw = payload.weight;
      if (wRaw == null || wRaw === '') {
        editWeight(se, ptr.setIdx, null);
      } else {
        const wNum = Number(wRaw);
        if (!Number.isFinite(wNum) || wNum < 0) return { ok: false, error: 'Invalid weight' };
        editWeight(se, ptr.setIdx, fromDisplay(wNum, u));
      }
      forward(se, ptr.setIdx, { w: true });
    }
    if ('reps' in payload) {
      const rRaw = payload.reps;
      if (rRaw == null || rRaw === '') {
        editReps(se, ptr.setIdx, null);
      } else {
        const rNum = Math.round(Number(rRaw));
        if (!Number.isFinite(rNum) || rNum < 0) return { ok: false, error: 'Invalid reps' };
        editReps(se, ptr.setIdx, rNum);
      }
      forward(se, ptr.setIdx, { r: true });
    }
    if ('rpe' in payload) {
      const rpeRaw = payload.rpe;
      if (rpeRaw == null || rpeRaw === '') delete set.rpe;
      else {
        const rpeNum = Number(rpeRaw);
        if (Number.isFinite(rpeNum) && rpeNum >= 3 && rpeNum <= 10) set.rpe = rpeNum;
      }
    }
    voice.cursor = { exUid: se.uid, setId: set.id };
    lifts.saveSession(s, true);
    wallboard.pushNow();
    return { ok: true };
  }

  if (action === 'toggle_set') {
    const ptr = findSet(s, String(payload.exUid ?? ''), String(payload.setId ?? ''));
    if (!ptr) return { ok: false, error: 'Set not found' };
    const se = s.exs[ptr.exIdx];
    const set = se.sets[ptr.setIdx];
    const ex = lifts.exOrStub(se.exId);
    const u = liftSettings().unit;
    voice.recordEditedSet(s.id, se.uid, set.id, se.sets);
    if ('weight' in payload && payload.weight != null && payload.weight !== '') {
      const wNum = Number(payload.weight);
      if (Number.isFinite(wNum) && wNum >= 0) editWeight(se, ptr.setIdx, fromDisplay(wNum, u));
    }
    if ('reps' in payload && payload.reps != null && payload.reps !== '') {
      const rNum = Math.round(Number(payload.reps));
      if (Number.isFinite(rNum) && rNum >= 0) editReps(se, ptr.setIdx, rNum);
    }
    const wasDone = !!set.done;
    const wasArmed = !wasDone && (gymCam.isArmed(set.id) || !!gymCam.adoptServerArmedForSet?.(s, se, set));
    const res = toggleDone(se, ptr.setIdx, ex);
    if (res === null) {
      return { ok: false, error: `Enter ${ex.type === 'time' ? 'seconds' : 'reps'} first` };
    }
    if (res === true) {
      if (fallbackHold?.setId === set.id) clearFallbackHold();
      voice.recordLoggedExercise(se.uid);
      active.ensureStarted(s);
      active.afterSetLogged(s, ptr.exIdx, ptr.setIdx);
      voice.cursor = advanceCursorAfterLog(s.exs, { exIdx: ptr.exIdx, setIdx: ptr.setIdx });
      lifts.saveSession(s, true);
      if (wasArmed) {
        void gymCam.stopAndSaveArmed(s, se, set);
      } else if (set.kind !== 'w' && !set.vids?.length && getSettings().gymCamAutoClipUnarmed) {
        void gymCam.autoClipRecent(s, se, set, camsForExercise(ex, lifts.row(se.exId), se, gymCam.cameras));
      }
      buzz(25);
    } else {
      void gymCam.discardSetClips?.(s, se, set);
      active.clearRest();
      void active.resetIfNoneLogged(s);
      voice.cursor = { exUid: se.uid, setId: set.id };
      lifts.saveSession(s, true);
      buzz(20);
    }
    wallboard.pushNow();
    return { ok: true };
  }

  if (action === 'set_cursor') {
    const ptr = findSet(s, String(payload.exUid ?? ''), String(payload.setId ?? ''));
    if (!ptr) return { ok: false, error: 'Set not found' };
    voice.setCursor({ exUid: s.exs[ptr.exIdx].uid, setId: s.exs[ptr.exIdx].sets[ptr.setIdx].id });
    wallboard.pushNow();
    return { ok: true };
  }

  if (action === 'add_set') {
    const exUid = String(payload.exUid ?? '');
    const se = s.exs.find((e) => e.uid === exUid);
    if (!se) return { ok: false, error: 'Exercise not found' };
    const added = addSet(se, lifts.previous(se.exId, s.startMs, s.id));
    const focusSet = se.sets.find((x) => !x.done) ?? added;
    voice.setCursor({ exUid: se.uid, setId: focusSet.id });
    lifts.saveSession(s, true);
    wallboard.pushNow();
    return { ok: true, message: `+ Set on ${lifts.exOrStub(se.exId).name}` };
  }

  if (action === 'delete_set') {
    const exUid = String(payload.exUid ?? '');
    const se = s.exs.find((e) => e.uid === exUid);
    if (!se) return { ok: false, error: 'Exercise not found' };
    if (se.sets.length <= 1) return { ok: false, error: 'An exercise needs at least one set' };
    const lastIdx = se.sets.length - 1;
    if (se.sets[lastIdx].done) {
      return { ok: false, error: 'Last set is checked — uncheck it first' };
    }
    deleteSet(se, lastIdx);
    const ptr = resolveTargetSet(s.exs, voice.cursor);
    if (ptr) {
      voice.cursor = { exUid: s.exs[ptr.exIdx].uid, setId: s.exs[ptr.exIdx].sets[ptr.setIdx].id };
    }
    lifts.saveSession(s, true);
    wallboard.pushNow();
    return { ok: true, message: `Removed last set on ${lifts.exOrStub(se.exId).name}` };
  }

  if (action === 'rest_adjust') {
    const delta = Math.round(Number(payload.deltaSec ?? 0));
    if (!Number.isFinite(delta) || delta === 0) return { ok: false, error: 'Invalid rest adjustment' };
    if (!active.rest) {
      const cur = resolveTargetSet(s.exs, voice.cursor);
      const se = cur ? s.exs[cur.exIdx] : s.exs[0];
      if (!se) return { ok: false, error: 'No active rest timer' };
      active.startRest(Math.max(15, delta), lifts.exOrStub(se.exId).name);
    } else {
      active.adjustRest(delta);
    }
    wallboard.pushNow();
    return { ok: true };
  }

  if (action === 'rest_skip') {
    active.clearRest();
    wallboard.pushNow();
    return { ok: true, message: 'Rest skipped' };
  }

  if (action === 'rest_start') {
    const sec = Math.max(5, Math.round(Number(payload.seconds ?? 90)));
    const cur = resolveTargetSet(s.exs, voice.cursor);
    const se = cur ? s.exs[cur.exIdx] : s.exs[0];
    const lbl = se ? lifts.exOrStub(se.exId).name : s.name;
    active.ensureStarted(s);
    active.startRest(sec, lbl);
    wallboard.pushNow();
    return { ok: true, message: `Rest ${sec}s` };
  }

  if (action === 'start_hold') {
    if (payload.stop) {
      clearFallbackHold();
      wallboard.pushNow();
      return { ok: true, message: 'Hold stopped' };
    }
    const ptr = findSet(s, String(payload.exUid ?? ''), String(payload.setId ?? ''));
    const cur = ptr ?? resolveTargetSet(s.exs, voice.cursor);
    if (!cur) return { ok: false, error: 'No target set for hold' };
    const se = s.exs[cur.exIdx];
    const set = se.sets[cur.setIdx];
    const seconds = payload.seconds != null ? Number(payload.seconds) : undefined;
    const started = voice.holdStarter?.(se.uid, set.id, seconds) || startFallbackHold(s, se, cur.setIdx, seconds);
    wallboard.pushNow();
    return started ? { ok: true, message: `Hold started (${seconds ?? set.r ?? 45}s)` } : { ok: false, error: 'Could not start hold' };
  }

  if (action === 'undo') {
    const notice = voice.runTextCommand('undo', false);
    wallboard.pushNow();
    return notice ? { ok: notice.kind !== 'warn', message: notice.text } : { ok: false, error: 'Nothing to undo' };
  }

  if (action === 'buddy_toggle') {
    const next = !s.buddyMode;
    s.buddyMode = next;
    lifts.saveSession(s, true);
    if (getSettings().gymCamBuddyMode !== next) updateSettings({ gymCamBuddyMode: next });
    wallboard.pushNow();
    return { ok: true, message: next ? 'Buddy mode on' : 'Buddy mode off' };
  }

  if (action === 'cam_arm') {
    if (!gymCam.online) return { ok: false, error: 'Gym Cam offline' };
    const ptr = resolveTargetSet(s.exs, voice.cursor);
    if (!ptr) return { ok: false, error: 'No open set to record' };
    const se = s.exs[ptr.exIdx];
    const set = se.sets[ptr.setIdx];
    if (gymCam.isArmed(set.id)) {
      const clips = await gymCam.stopAndSaveArmed(s, se, set);
      lifts.saveSession(s, true);
      wallboard.pushNow();
      return clips.length ? { ok: true, message: 'Clip saved' } : { ok: false, error: 'Could not save clip' };
    }
    active.ensureStarted(s, true);
    const effCams = camsForExercise(lifts.exOrStub(se.exId), lifts.row(se.exId), se, gymCam.cameras);
    gymCam.armSet(s, se, set, effCams);
    wallboard.pushNow();
    return { ok: true, message: `Recording ${lifts.exOrStub(se.exId).name}` };
  }

  if (action === 'cam_clip_last') {
    if (!gymCam.online) return { ok: false, error: 'Gym Cam offline' };
    const notice = voice.runTextCommand('clip that', false);
    wallboard.pushNow();
    return notice ? { ok: notice.kind !== 'warn', message: notice.text } : { ok: false, error: 'No recent set to clip' };
  }

  if (action === 'replay_close') {
    setWallboardReplay(null);
    wallboard.pushNow();
    return { ok: true, message: 'Closed TV replay' };
  }

  if (action === 'replay_switch') {
    if (voice.switchViewHandler) {
      const res = voice.switchViewHandler();
      wallboard.pushNow();
      return { ok: res.ok, message: res.text };
    }
    const notice = voice.runTextCommand('switch views', false);
    wallboard.pushNow();
    return notice ? { ok: notice.kind !== 'warn', message: notice.text } : { ok: false, error: 'No alternate camera view' };
  }

  if (action === 'voice_text') {
    const txt = String(payload.transcript ?? '').trim();
    if (!txt) return { ok: false, error: 'Empty command' };
    const notice = voice.runTextCommand(txt, false);
    wallboard.pushNow();
    return notice
      ? { ok: notice.kind !== 'warn', message: notice.text }
      : { ok: false, error: `Didn't catch "${txt}"` };
  }

  return { ok: false, error: `Unknown remote action: ${action}` };
}

let inited = false;
export function initRemoteCommands(): void {
  if (inited) return;
  inited = true;
  voice.remoteCmdHandler = (cmd) => executeRemoteCommand(cmd);
}
