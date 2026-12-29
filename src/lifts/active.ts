import { audio, buzz } from '../audio/audio';
import { Emitter } from '../emitter';
import { ensureSensors } from '../ble/sources';
import { hrBeat, hrFresh, live, mergeNativeHr } from '../ble/telemetry';
import { calendar, localDate } from '../intervals/calendar';
import { getNativeTelemetry, isNative, onNativeRestSync, workoutService } from '../native/service';
import { getMeta, getSamples, putMeta, replaceSamples } from '../store/db';
import { getSettings } from '../store/settings';
import { discard as discardWorkout, syncWorkout } from '../workout/sync';
import { workoutKeepAlive } from '../workout/keepAlive';
import { compactSamplesToDuration, Recorder } from '../workout/recorder';
import type { WorkoutMeta } from '../types';
import {
  effectiveRestAuto, elapsedSessionSec, hasLogged, hasSessionActivity, isSessionPaused,
  isSessionStarted, midSuperset, pauseSessionClock, pruneUnlogged, resetSessionClock,
  resumeSessionClock, setSessionElapsedSec, startSessionClock,
} from './logic';
import { liftSettings } from './settings';
import { gymCam } from './gymCam';
import { lifts } from './store';
import type { LiftSession, SessionEx } from './types';
import { uid } from './types';

export interface RestState {
  endMs: number;
  totalSec: number;
  label: string;
  fired: boolean;
}

const mmss = (sec: number): string => {
  const s = Math.max(0, Math.floor(sec));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
};

/**
 * Owns the one in-progress workout: heart-rate recording, the elapsed clock, the rest timer, wake lock and
 * the lock-screen notification. It lives outside any screen so you can wander to history or an exercise's
 * records mid-workout and the session keeps running.
 */
class ActiveWorkout {
  rec: Recorder | null = null;
  rest: RestState | null = null;
  /** ~4 Hz while a workout is running (clock, rest countdown). */
  readonly tick = new Emitter();
  /** Rest timer started / adjusted / cleared. */
  readonly restChanged = new Emitter();

  private timer: ReturnType<typeof setInterval> | null = null;
  private offRec: (() => void) | null = null;
  private offHrSvc: (() => void) | null = null;
  private lastSvc = 0;
  private booting: Promise<void> | null = null;
  private runToken = 0;
  private restSyncOff: (() => void) | null = null;
  private wavCached = false;
  private drainingNativePromise: Promise<void> | null = null;
  private finishingPromise: Promise<{ session: LiftSession; meta: WorkoutMeta; sync: Promise<WorkoutMeta> } | null> | null = null;

  get session(): LiftSession | undefined {
    return lifts.active;
  }

  elapsedSec(): number {
    const s = this.session;
    return s ? elapsedSessionSec(s) : 0;
  }

  /** Call once at app start / when entering the lift tracker: resumes a workout the OS killed (only if started). */
  init(): Promise<void> {
    this.restSyncOff ??= onNativeRestSync((ev) => {
      if (ev.action === 'clear') {
        if (this.rest) {
          this.rest = null;
          this.restChanged.emit();
        }
        return;
      }
      if (ev.action === 'fired') {
        if (this.rest) this.rest.fired = true;
        this.restChanged.emit();
        return;
      }
      if (ev.action === 'adjust' && this.rest) {
        this.rest.endMs = Date.now() + ev.remainingMs;
        this.rest.totalSec = ev.totalSec;
        this.rest.fired = ev.remainingMs <= 0;
        this.restChanged.emit();
      }
    });
    this.booting ??= (async () => {
      await lifts.ready;
      const s = lifts.active;
      if (s && isSessionStarted(s) && !isSessionPaused(s) && !this.timer) {
        if (!s.started) s.started = true;
        await this.attach(s, true);
      }
    })();
    return this.booting;
  }

  async start(o: { name: string; routineId: string | null; eventId: number | null; planSlot?: string | null; exs: SessionEx[] }): Promise<LiftSession> {
    await this.init();
    const existing = this.session;
    if (existing) return existing;
    const s: LiftSession = {
      id: uid(), name: o.name, routineId: o.routineId, eventId: o.eventId,
      ...(o.planSlot ? { planSlot: o.planSlot } : {}),
      ...(getSettings().gymCamBuddyMode ? { buddyMode: true } : {}),
      startMs: Date.now(), endMs: null,
      status: 'active', started: false, exs: o.exs, rpe: null, bwKg: getSettings().weightKg,
    };
    lifts.saveSession(s, true);
    return s;
  }

  /** Start the workout clock, HR recorder, wake lock and foreground service (via Start button, set check, or camera). */
  ensureStarted(s: LiftSession, manual = false): boolean {
    if (isSessionPaused(s)) return this.resume();
    const prevManual = !!s.manualStart;
    if (!startSessionClock(s, Date.now(), manual)) {
      if (manual && !prevManual) lifts.saveSession(s, true);
      if (!this.timer) void this.attach(s, true);
      return false;
    }
    lifts.saveSession(s, true);
    void this.attach(s, false);
    void gymCam.sessionEnter(s);
    this.tick.emit();
    return true;
  }

  /** Pause the workout clock and HR/foreground recording (e.g. for a multi-hour break), keeping all logged sets. */
  pause(): boolean {
    const s = this.session;
    const now = Date.now();
    if (!s || !pauseSessionClock(s, now)) return false;
    this.rec?.tick(elapsedSessionSec(s, now), 0, now);
    lifts.saveSession(s, true);
    this.teardown();
    void gymCam.sessionPause(s);
    return true;
  }

  /** Resume a paused workout clock without counting the paused break time. */
  resume(): boolean {
    const s = this.session;
    if (!s || !resumeSessionClock(s, Date.now())) return false;
    lifts.saveSession(s, true);
    void this.attach(s, true);
    void gymCam.sessionResume(s);
    this.tick.emit();
    return true;
  }

  /** Adjust the active workout's elapsed duration and compact any long idle gap in recorded HR samples. */
  async setElapsedSec(targetSec: number): Promise<boolean> {
    const s = this.session;
    if (!s) return false;
    const now = Date.now();
    const wasStarted = isSessionStarted(s);
    if (!setSessionElapsedSec(s, targetSec, now)) return false;
    const targetFloor = Math.max(0, Math.floor(targetSec));
    if (this.rec) {
      this.rec.meta.startEpochMs = s.startMs;
      this.rec.trimTo(targetFloor);
    } else if (wasStarted && typeof indexedDB !== 'undefined') {
      const [prevMeta, prevSamples] = await Promise.all([getMeta(s.id), getSamples(s.id)]);
      if (prevSamples.length > targetFloor) {
        await replaceSamples(s.id, compactSamplesToDuration(prevSamples, targetFloor));
      }
      if (prevMeta) {
        prevMeta.startEpochMs = s.startMs;
        prevMeta.seconds = Math.round(targetSec);
        await putMeta(prevMeta, false);
      }
    }
    lifts.saveSession(s, true);
    if (!wasStarted && isSessionStarted(s) && !isSessionPaused(s)) {
      void this.attach(s, false);
      void gymCam.sessionEnter(s);
    } else if (isSessionStarted(s) && !isSessionPaused(s)) {
      this.lastSvc = 0;
      this.pushServiceStatus(0);
    }
    this.tick.emit();
    return true;
  }

  /** If nothing is logged or video-linked, stop the clock/HR recording and return to 0:00 preview mode. */
  async resetIfNoneLogged(s: LiftSession): Promise<boolean> {
    if (hasSessionActivity(s) || s.manualStart) return false;
    if (!s.started && !this.timer && !this.rec && !this.rest) return false;
    resetSessionClock(s);
    this.teardown();
    void gymCam.sessionDiscard(s);
    lifts.saveSession(s, true);
    await discardWorkout(s.id);
    return true;
  }

  private async attach(s: LiftSession, resume: boolean): Promise<void> {
    if (isSessionPaused(s)) return;
    const tok = ++this.runToken;
    const hrMax = getSettings().hrMax;
    let rec: Recorder | null = null;
    if (resume) {
      const meta = await getMeta(s.id);
      if (tok !== this.runToken || this.session?.id !== s.id || !s.started) return;
      if (meta) rec = new Recorder(s.id, 'strength', 'strength', s.name, s.eventId, hrMax, { meta, samples: await getSamples(s.id) });
      if (tok !== this.runToken || this.session?.id !== s.id || !s.started) return;
    }
    if (!rec) {
      rec = new Recorder(s.id, 'strength', 'strength', s.name, s.eventId, hrMax, undefined, s.planSlot ?? null);
      rec.meta.startEpochMs = s.startMs;
      void putMeta(rec.meta);
    }
    if (this.timer) clearInterval(this.timer);
    this.offRec?.();
    this.offHrSvc?.();
    document.removeEventListener('visibilitychange', this.onVis);
    this.rec = rec;
    rec.onGapDetected = (gapStartMs) => {
      void this.drainNativeTelemetry(gapStartMs - 5000);
    };
    // Beat-driven so heart rate keeps logging while Android throttles this page's timers in the background.
    this.offRec = rec.attach(() => ({ elapsed: this.elapsedSec(), targetRpm: 0 }));
    this.offHrSvc = hrBeat.on(() => this.pushServiceStatus(2000));
    this.timer = setInterval(() => this.onTick(), 250);
    ensureSensors({ bike: false });
    const wav = isNative() && !this.wavCached ? audio.getWavBase64('chime') : undefined;
    if (wav) this.wavCached = true;
    const effStart = s.startMs + (s.pausedMs ?? 0);
    workoutKeepAlive.startWorkout('strength', {
      title: `Armory Fit · ${s.name}`,
      text: 'Lifting…',
      startMs: effStart,
      wavBase64: wav,
    });
    document.addEventListener('visibilitychange', this.onVis);
    this.tick.emit();
  }

  private drainNativeTelemetry(sinceMs?: number, timeoutMs = 1000): Promise<void> {
    if (!isNative() || !this.rec) return Promise.resolve();
    if (this.drainingNativePromise) return this.drainingNativePromise;
    let job!: Promise<void>;
    job = (async () => {
      try {
        if (!this.rec) return;
        const batch = await getNativeTelemetry(sinceMs ?? this.rec.meta.startEpochMs, timeoutMs);
        if (!batch || !this.rec) return;
        mergeNativeHr(batch.hr);
        this.rec.applyNativeTelemetry(batch, getSettings().weightKg ?? 88.5);
      } finally {
        if (this.drainingNativePromise === job) this.drainingNativePromise = null;
      }
    })();
    this.drainingNativePromise = job;
    return job;
  }

  private onVis = (): void => {
    if (!document.hidden && this.session && isNative()) {
      void this.drainNativeTelemetry();
    }
  };

  private pushServiceStatus(minIntervalMs: number): void {
    const s = this.session;
    if (!s || !s.started) return;
    const now = Date.now();
    if (now - this.lastSvc < minIntervalMs) return;
    this.lastSvc = now;
    const el = this.elapsedSec();
    const r = this.rest;
    const hr = hrFresh() ? live.hr : 0;
    const txt = isNative()
      ? (hr ? `♥ ${hr} BPM · Recording` : 'Workout active')
      : (r && !r.fired ? `Rest ${mmss((r.endMs - now) / 1000)} · ${mmss(el)}` : `${mmss(el)} · ${hr || '--'} BPM`);
    const effStart = s.startMs + (s.pausedMs ?? 0);
    workoutKeepAlive.updateWorkout('strength', {
      title: `Armory Fit · ${s.name}`,
      text: txt,
      startMs: effStart,
    });
  }

  private onTick(): void {
    const s = this.session;
    if (!s) { this.teardown(); return; }
    const el = this.elapsedSec();
    this.rec?.tick(el, 0);
    const r = this.rest;
    if (r && !r.fired && Date.now() >= r.endMs) {
      if (!isNative()) {
        r.fired = true;
        if (liftSettings().restSound) { audio.unlock(); audio.chime(); }
        buzz([220, 90, 220]);
      } else if (Date.now() >= r.endMs + 650) {
        // Fallback only if the native foreground service didn't already report 'fired' within 650ms.
        r.fired = true;
        if (liftSettings().restSound) audio.chime();
        buzz([220, 90, 220]);
      }
    }
    this.pushServiceStatus(5000);
    this.tick.emit();
  }

  // ---------- rest timer ----------
  /** Rest length for an exercise: this-session override, then the exercise's own, then the default. */
  restSecFor(se: SessionEx): number {
    return se.rest ?? lifts.row(se.exId)?.restSec ?? liftSettings().restSec;
  }

  /** Effective auto-rest state for card `i`. */
  restAutoFor(s: LiftSession, i: number): boolean {
    const se = s.exs[i];
    if (!se) return false;
    return effectiveRestAuto(s.exs, i, lifts.row(se.exId)?.restAuto, liftSettings().restAuto);
  }

  private syncNativeRest(): void {
    if (!isNative()) return;
    const r = this.rest;
    if (!r) {
      void workoutService.clearRest();
      return;
    }
    const wav = this.wavCached ? undefined : audio.getWavBase64('chime');
    this.wavCached = true;
    void workoutService.setRest({
      remainingMs: Math.round(r.endMs - Date.now()),
      totalSec: Math.round(r.totalSec),
      label: r.label,
      sound: liftSettings().restSound,
      volume: audio.volume,
      ...(wav ? { wavBase64: wav } : {}),
    });
  }

  startRest(sec: number, label: string): void {
    this.rest = { endMs: Date.now() + sec * 1000, totalSec: sec, label, fired: false };
    this.syncNativeRest();
    this.restChanged.emit();
  }

  adjustRest(deltaSec: number): void {
    const r = this.rest;
    if (!r) return;
    r.endMs += deltaSec * 1000;
    r.totalSec = Math.max(5, r.totalSec + deltaSec);
    r.fired = Date.now() >= r.endMs;
    this.syncNativeRest();
    this.restChanged.emit();
  }

  clearRest(): void {
    this.rest = null;
    this.syncNativeRest();
    this.restChanged.emit();
  }

  /** A set was just logged: start the rest timer unless warm-up or disabled for this card (e.g. mid-superset or Auto off). */
  afterSetLogged(s: LiftSession, i: number, setIdx?: number): void {
    if (setIdx != null && s.exs[i]?.sets[setIdx]?.kind === 'w') return;
    if (!this.restAutoFor(s, i)) {
      if (midSuperset(s.exs, i) ? this.rest : this.rest?.fired) this.clearRest();
      return;
    }
    if (liftSettings().restSound) audio.unlock();
    const e = s.exs[i];
    this.startRest(this.restSecFor(e), lifts.exOrStub(e.exId).name);
  }

  // ---------- end ----------
  /** Finish: drop unlogged sets, freeze the HR recording, save, and kick off the Intervals.icu upload. */
  async finish(opts?: { rpe?: number | null }): Promise<{ session: LiftSession; meta: WorkoutMeta; sync: Promise<WorkoutMeta> } | null> {
    if (this.finishingPromise) return this.finishingPromise;
    const s = this.session;
    if (!s || s.status === 'done') return null;
    if (!s.exs.some(hasLogged)) {
      await this.discard();
      return null;
    }
    const rawRpe = opts?.rpe;
    const cleanRpe = typeof rawRpe === 'number' && Number.isFinite(rawRpe) && rawRpe >= 3 && rawRpe <= 10
      ? Math.round(rawRpe)
      : null;
    const job = (async (): Promise<{ session: LiftSession; meta: WorkoutMeta; sync: Promise<WorkoutMeta> } | null> => {
      s.endMs = Date.now();
      resumeSessionClock(s, s.endMs);
      if (!s.bwKg) s.bwKg = getSettings().weightKg;
      if (cleanRpe != null) s.rpe = cleanRpe;
      if (gymCam.armed && !s.exs.some((e) => e.sets.some((st) => st.id === gymCam.armed?.setId && st.done))) {
        gymCam.cancelArm();
      }
      if (gymCam.guestArmed) gymCam.cancelGuest();
      pruneUnlogged(s);
      s.status = 'done';
      const rec = this.rec;
      const el = elapsedSessionSec(s, s.endMs);
      const elSec = Math.round(el);
      let meta: WorkoutMeta;
      if (rec) {
        rec.meta.startEpochMs = s.startMs;
        if (rec.samples.length > elSec + 1) rec.trimTo(elSec);
        rec.tick(el, 0, s.endMs);
        await this.drainNativeTelemetry(s.startMs, 900);
        meta = await rec.finalizeAsync();
        meta.seconds = elSec;
      } else {
        const prevMeta = await getMeta(s.id);
        if (prevMeta) {
          const prevSamples = await getSamples(s.id);
          const trimmed = prevSamples.length > elSec + 1 ? compactSamplesToDuration(prevSamples, elSec) : prevSamples;
          if (trimmed.length !== prevSamples.length) await replaceSamples(s.id, trimmed);
          meta = await new Recorder(
            s.id, 'strength', 'strength', s.name, s.eventId, getSettings().hrMax,
            { meta: prevMeta, samples: trimmed },
          ).finalizeAsync();
          meta.startEpochMs = s.startMs;
          meta.seconds = elSec;
        } else {
          meta = {
            id: s.id, equipment: 'strength', programId: 'strength', name: s.name,
            startEpochMs: s.startMs, status: 'saved', seconds: elSec,
            kj: 0, avgW: 0, maxW: 0, avgHr: 0, maxHr: 0, rpe: cleanRpe,
            eventId: s.eventId, upload: 'pending', patched: false, activityId: null, lastError: null,
          };
        }
      }
      meta.name = s.name;
      meta.planSlot = s.planSlot ?? null;
      meta.status = 'saved';
      meta.upload = 'pending';
      meta.rpe = cleanRpe;
      meta.patched = false;
      await putMeta(meta);
      lifts.saveSession(s, true);
      if (s.planSlot) calendar.markSlotDoneEarly(s.planSlot, null, localDate(new Date(s.startMs)));
      this.teardown();
      void gymCam.sessionFinish(s);
      const sync = syncWorkout(meta);
      return { session: s, meta, sync };
    })();
    this.finishingPromise = job;
    try {
      return await job;
    } finally {
      if (this.finishingPromise === job) this.finishingPromise = null;
    }
  }

  async discard(): Promise<void> {
    const s = this.session;
    if (!s) return;
    const id = s.id;
    this.teardown();
    void gymCam.sessionDiscard(s);
    await lifts.deleteSession(id);
    await discardWorkout(id);
  }

  private teardown(): void {
    this.runToken++;
    if (this.timer) clearInterval(this.timer);
    this.timer = null;
    this.offRec?.();
    this.offRec = null;
    this.offHrSvc?.();
    this.offHrSvc = null;
    this.rec = null;
    this.rest = null;
    document.removeEventListener('visibilitychange', this.onVis);
    if (isNative()) void workoutService.clearRest();
    workoutKeepAlive.endWorkout('strength');
    this.restChanged.emit();
    this.tick.emit();
  }
}

export const active = new ActiveWorkout();
