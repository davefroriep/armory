import { bikeFrame, hrBeat, linkStatus } from '../ble/telemetry';
import { Emitter } from '../emitter';
import { calendar } from '../intervals/calendar';
import { active } from '../lifts/active';
import { gymCam } from '../lifts/gymCam';
import { lifts } from '../lifts/store';
import { voice } from '../lifts/voice';
import * as nativeService from '../native/service';
import { isNative, nativeHttpJson, onNativeRelayTick, setNativeWallboardRelayActive } from '../native/service';
import { getSettings, settingsChanged } from '../store/settings';
import { workoutKeepAlive } from '../workout/keepAlive';
import { isWallboardPassiveMirror, isWallboardWorkoutActive } from './snapshot';
import {
  buildWallboardState, getWallboardReplay, refreshWallboardCardioCache, setWallboardReplay, wallboardSnapChanged,
  type WallboardState,
} from './state';

export { isWallboardPassiveMirror, isWallboardWorkoutActive };

const PREVIEW_KEEPALIVE_MS = 30 * 60 * 1000;
const PASSIVE_LIFT_HEARTBEAT_MS = 60_000;

/** Suppresses auto-wake when a stale, unmonitored lift sits in a backgrounded app (e.g., walking home later). */
export function shouldSuppressBackgroundAutoWake(st: WallboardState, isHidden: boolean): boolean {
  if (!isHidden || st.mode !== 'lift' || !st.lift) return false;
  if (st.hr.fresh || st.lift.rest.active || st.lift.hold?.active) return false;
  const idleSec = st.lift.sinceLastSetSec ?? st.lift.elapsedSec;
  return idleSec >= 1200;
}

class WallboardController {
  latestState: WallboardState = buildWallboardState();
  relayOnline = false;
  readonly changed = new Emitter<void>();

  private inited = false;
  private lastPushMs = 0;
  private pushTimer: ReturnType<typeof setTimeout> | null = null;
  private heartbeat: ReturnType<typeof setInterval> | null = null;
  private passiveHeartbeat: ReturnType<typeof setInterval> | null = null;
  private previewKeepAliveSince = 0;
  private previewKeepAliveActive = false;
  private previewKeepAliveTitle = '';
  private previewKeepAliveTimer: ReturnType<typeof setTimeout> | null = null;

  private relayWasActive = false;
  private relayBusy = false;
  private relayBackoffUntil = 0;
  private relayHtmlSynced = false;
  private lastRelayJson = '';
  private lastRelayPushMs = 0;
  private lastStandbySig = '';
  private lastStandbyPushMs = 0;
  private lastSnapKey = '';
  private lastSnapEvalMs = 0;
  private snapDebounceTimer: ReturnType<typeof setTimeout> | null = null;
  private cachedSnap: { state: WallboardState; builtAt: number } | null = null;
  private nextSleepDelaySec: number | null = null;

  /** Overrides the auto-sleep delay once for the upcoming workout-end transition (e.g. Wallboard finish modal). */
  setNextSleepDelaySec(sec: number): void {
    const n = Number(sec);
    if (Number.isFinite(n) && n >= 0) this.nextSleepDelaySec = Math.round(n);
  }

  private relayBaseUrl(): string {
    return (getSettings().gymCamUrl || 'http://192.168.1.152:8766').trim().replace(/\/+$/, '');
  }

  relayUrl(): string {
    return `${this.relayBaseUrl()}/wallboard`;
  }

  init(): void {
    if (this.inited) return;
    this.inited = true;

    const immediate = (): void => this.schedulePush(true);
    const throttled = (): void => this.schedulePush(false);

    lifts.changed.on(() => {
      void refreshWallboardCardioCache();
      immediate();
    });
    voice.changed.on(immediate);
    gymCam.changed.on(immediate);
    gymCam.clipDiscarded?.on((ev) => {
      const rep = getWallboardReplay();
      if (rep && ev.videoIds.includes(rep.id)) {
        setWallboardReplay(null);
        void this.pushNow();
      }
    });
    active.restChanged.on(immediate);
    calendar.changed.on(() => {
      void refreshWallboardCardioCache();
      immediate();
    });
    linkStatus.on(immediate);
    hrBeat.on(throttled);
    bikeFrame.on(throttled);
    active.tick.on(throttled);
    const evalSnapChange = (): void => {
      const now = Date.now();
      this.lastSnapEvalMs = now;
      const s = buildWallboardState(now);
      this.cachedSnap = { state: s, builtAt: now };
      const key = `${s.mode}|${s.cardio?.phase ?? ''}|${s.cardio?.paused ?? ''}|${s.replay?.url ?? ''}|${s.replay?.startedAtMs ?? ''}|${s.replay?.compare?.rev ?? ''}|${s.lift?.hold?.active ?? ''}|${s.camera?.recording ?? ''}|${s.camera?.saving ?? ''}|${s.standby?.completedItems?.length ?? ''}`;
      if (key !== this.lastSnapKey) {
        this.lastSnapKey = key;
        immediate();
      } else {
        throttled();
      }
    };
    wallboardSnapChanged.on(() => {
      const now = Date.now();
      const elapsed = now - this.lastSnapEvalMs;
      if (elapsed >= 120) {
        if (this.snapDebounceTimer) {
          clearTimeout(this.snapDebounceTimer);
          this.snapDebounceTimer = null;
        }
        evalSnapChange();
      } else if (!this.snapDebounceTimer) {
        this.snapDebounceTimer = setTimeout(() => {
          this.snapDebounceTimer = null;
          evalSnapChange();
        }, 120 - elapsed);
      }
    });
    settingsChanged.on(immediate);
    onNativeRelayTick(() => {
      if (this.relayWasActive) this.schedulePush(false);
    });
    if (typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', () => {
        if (!document.hidden && this.latestState.mode === 'lift' && this.latestState.lift && !this.latestState.lift.started && !this.latestState.lift.paused) {
          this.previewKeepAliveSince = Date.now();
          this.schedulePush(true);
        }
      });
    }

    void refreshWallboardCardioCache();
    this.schedulePush(true);
  }

  async wakeRelayTv(): Promise<{ ok: boolean; message: string }> {
    await this.syncRelayHtml();
    const res = await this.postRelayJson('/api/wallboard/wake', {
      mode: this.latestState.mode,
      title: this.latestState.lift?.title ?? this.latestState.cardio?.title ?? 'Manual Wake',
      state: this.latestState,
      force: true,
      sync: true,
    }, 8000);
    if (!res) {
      this.setRelayOnline(false);
      return { ok: false, message: 'OptiPlex unreachable on home Wi-Fi' };
    }
    this.setRelayOnline(res.ok);
    try {
      const data = (res.text ? JSON.parse(res.text) : {}) as { ok?: boolean; adb?: { ok?: boolean; message?: string } };
      const adbOk = data?.adb?.ok;
      return {
        ok: typeof adbOk === 'boolean' ? adbOk : res.ok,
        message: data?.adb?.message || (res.ok ? 'Sent wake & launch to Fire TV' : `HTTP ${res.status}`),
      };
    } catch {
      return { ok: res.ok, message: res.ok ? 'Sent wake & launch to Fire TV' : `HTTP ${res.status}` };
    }
  }

  async sleepRelayTv(): Promise<{ ok: boolean; message: string }> {
    const res = await this.postRelayJson('/api/wallboard/sleep', {
      reason: 'manual',
      delaySec: 0,
      state: this.latestState,
      sync: true,
    }, 6000);
    if (!res) {
      this.setRelayOnline(false);
      return { ok: false, message: 'OptiPlex unreachable on home Wi-Fi' };
    }
    this.setRelayOnline(res.ok);
    try {
      const data = (res.text ? JSON.parse(res.text) : {}) as { ok?: boolean; adb?: { ok?: boolean; message?: string } };
      const adbOk = data?.adb?.ok;
      return {
        ok: typeof adbOk === 'boolean' ? adbOk : res.ok,
        message: data?.adb?.message || (res.ok ? 'Sent sleep command to Fire TV' : `HTTP ${res.status}`),
      };
    } catch {
      return { ok: res.ok, message: res.ok ? 'Sent sleep command to Fire TV' : `HTTP ${res.status}` };
    }
  }

  private startHeartbeat(): void {
    if (this.heartbeat) return;
    this.heartbeat = setInterval(() => {
      if (this.relayWasActive) this.schedulePush(false);
    }, 1000);
  }

  private stopHeartbeat(): void {
    if (!this.heartbeat) return;
    clearInterval(this.heartbeat);
    this.heartbeat = null;
  }

  private setRelayOnline(on: boolean): void {
    if (this.relayOnline === on) return;
    this.relayOnline = on;
    this.syncPreviewKeepAlive(this.latestState, Date.now());
    this.changed.emit();
  }

  private stopPreviewKeepAlive(resetWindow: boolean): void {
    if (this.previewKeepAliveTimer) {
      clearTimeout(this.previewKeepAliveTimer);
      this.previewKeepAliveTimer = null;
    }
    if (this.passiveHeartbeat) {
      clearInterval(this.passiveHeartbeat);
      this.passiveHeartbeat = null;
    }
    if (resetWindow) this.previewKeepAliveSince = 0;
    this.previewKeepAliveTitle = '';
    if (this.previewKeepAliveActive) {
      this.previewKeepAliveActive = false;
      workoutKeepAlive.endWorkout('preview');
    }
  }

  private syncPreviewKeepAlive(st: WallboardState, now: number): void {
    const s = getSettings();
    const isOpenUnstartedLift =
      st.mode === 'lift'
      && !!st.lift
      && !st.lift.started
      && !st.lift.paused;
    const homeConnected = this.relayOnline || voice.roomOnline;
    const want =
      isOpenUnstartedLift
      && (s.wallboardRelayEnabled || s.voiceRoomEnabled)
      && s.gymCamEnabled
      && homeConnected;
    if (!want) {
      this.stopPreviewKeepAlive(!isOpenUnstartedLift);
      return;
    }
    if (this.previewKeepAliveSince === 0) this.previewKeepAliveSince = now;
    const remainingMs = PREVIEW_KEEPALIVE_MS - (now - this.previewKeepAliveSince);
    if (remainingMs <= 0) {
      this.stopPreviewKeepAlive(false);
      return;
    }
    const title = `Armory Fit · ${st.lift!.title}`;
    const text = 'Ready · Room voice & clicker active';
    if (!this.previewKeepAliveActive) {
      this.previewKeepAliveActive = true;
      this.previewKeepAliveTitle = title;
      workoutKeepAlive.startWorkout('preview', { title, text, startMs: 0 });
    } else if (this.previewKeepAliveTitle !== title) {
      this.previewKeepAliveTitle = title;
      workoutKeepAlive.updateWorkout('preview', { title, text, startMs: 0 });
    }
    if (!this.passiveHeartbeat) {
      this.passiveHeartbeat = setInterval(() => {
        if (this.previewKeepAliveActive) this.schedulePush(true);
      }, PASSIVE_LIFT_HEARTBEAT_MS);
    }
    if (!this.previewKeepAliveTimer) {
      this.previewKeepAliveTimer = setTimeout(() => {
        this.previewKeepAliveTimer = null;
        this.syncPreviewKeepAlive(this.latestState, Date.now());
      }, Math.max(1000, remainingMs));
    }
  }

  private async postRelayJson(
    path: string,
    body: unknown,
    timeoutMs: number,
  ): Promise<{ ok: boolean; status: number; text: string } | null> {
    if (isNative()) {
      const res = await nativeHttpJson({
        url: `${this.relayBaseUrl()}${path}`,
        method: 'POST',
        bodyJson: JSON.stringify(body),
        timeoutMs,
      });
      if (!res || res.status <= 0) return null;
      return { ok: res.ok, status: res.status, text: res.body };
    }
    if (typeof fetch === 'undefined' || typeof AbortController === 'undefined') return null;
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      const res = await fetch(`${this.relayBaseUrl()}${path}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
        signal: ctrl.signal,
      });
      const text = await res.text().catch(() => '');
      return { ok: res.ok, status: res.status, text };
    } catch {
      return null;
    } finally {
      clearTimeout(timer);
    }
  }

  private async syncRelayHtml(): Promise<void> {
    if (this.relayHtmlSynced) return;
    const { WALLBOARD_HTML } = await import('./page');
    const r = await this.postRelayJson('/api/wallboard/html', { html: WALLBOARD_HTML }, 2000);
    if (r?.ok) this.relayHtmlSynced = true;
  }

  private async pushRelayWake(state: WallboardState, force: boolean): Promise<void> {
    const r = await this.postRelayJson('/api/wallboard/wake', {
      mode: state.mode,
      title: state.lift?.title ?? state.cardio?.title ?? 'Workout',
      state,
      force,
    }, 2500);
    this.setRelayOnline(!!r?.ok);
    if (!r?.ok) this.relayBackoffUntil = Date.now() + 15_000;
  }

  private async pushRelayState(state: WallboardState, json: string, now: number): Promise<void> {
    this.relayBusy = true;
    try {
      const r = await this.postRelayJson('/api/wallboard/state', {
        state,
        workoutActive: true,
      }, 1500);
      if (r?.ok) {
        this.setRelayOnline(true);
        this.lastRelayJson = json;
        this.lastRelayPushMs = now;
      } else {
        this.setRelayOnline(false);
        this.relayBackoffUntil = Date.now() + 15_000;
      }
    } finally {
      this.relayBusy = false;
    }
  }

  private async pushRelaySleep(state: WallboardState, reason: string, delaySec: number): Promise<void> {
    await this.postRelayJson('/api/wallboard/sleep', { reason, delaySec, state }, 2000);
  }

  private async pushRelayStandby(state: WallboardState, sig: string, now: number): Promise<void> {
    this.relayBusy = true;
    try {
      const r = await this.postRelayJson('/api/wallboard/state', {
        state,
        workoutActive: false,
      }, 1500);
      if (r?.ok) {
        this.setRelayOnline(true);
        this.lastStandbySig = sig;
        this.lastStandbyPushMs = now;
      } else {
        this.setRelayOnline(false);
        this.relayBackoffUntil = Date.now() + 15_000;
      }
    } finally {
      this.relayBusy = false;
    }
  }

  pushNow(): void {
    if (this.pushTimer) { clearTimeout(this.pushTimer); this.pushTimer = null; }
    if (this.snapDebounceTimer) { clearTimeout(this.snapDebounceTimer); this.snapDebounceTimer = null; }
    this.cachedSnap = null;
    this.flushPush(Date.now(), true);
  }

  private schedulePush(immediate: boolean): void {
    const now = Date.now();
    const gap = now - this.lastPushMs;
    if (immediate || gap >= 250) {
      if (this.pushTimer) { clearTimeout(this.pushTimer); this.pushTimer = null; }
      this.flushPush(now, immediate);
      return;
    }
    if (!this.pushTimer) {
      this.pushTimer = setTimeout(() => {
        this.pushTimer = null;
        this.flushPush(Date.now(), false);
      }, 250 - gap);
    }
  }

  private standbySig(st: WallboardState): string {
    const sb = st.standby;
    if (!sb) return '';
    return JSON.stringify({
      d: sb.dateLabel,
      w: sb.weekLabel,
      i: sb.todayItems,
      c: sb.completedItems ?? [],
      n: sb.nextUp ?? null,
      r: !!sb.isRestDay,
      u: sb.upcomingDays ?? {},
      rm: st.remote ?? null,
    });
  }

  private passiveSig(st: WallboardState): string {
    return JSON.stringify({
      m: st.mode,
      r: st.replay ?? null,
      l: st.lift ? { ...st.lift, elapsedSec: 0, sinceLastSetSec: null } : null,
      hr: st.hr.fresh ? st.hr.bpm : 0,
      v: st.voice,
      c: st.camera ?? null,
    });
  }

  private flushPush(now: number, forceRelay = false): void {
    this.lastPushMs = now;
    const cached = this.cachedSnap;
    this.cachedSnap = null;
    const next = cached && now - cached.builtAt <= 150 ? cached.state : buildWallboardState(now);
    this.latestState = next;
    this.changed.emit();

    const json = JSON.stringify(next);
    const s = getSettings();
    if (s.wallboardRelayEnabled && (isNative() || (typeof fetch !== 'undefined' && typeof AbortController !== 'undefined'))) {
      const activeNow = isWallboardWorkoutActive(next);
      const passiveNow = isWallboardPassiveMirror(next);
      let isHidden = typeof document !== 'undefined' && document.visibilityState === 'hidden';
      try {
        if (typeof nativeService.isAppForeground === 'function') isHidden = !nativeService.isAppForeground();
      } catch {
        // Partial test mocks of native/service may omit isAppForeground.
      }
      if (activeNow && !this.relayWasActive) {
        if (!shouldSuppressBackgroundAutoWake(next, isHidden)) {
          this.relayWasActive = true;
          this.lastStandbySig = '';
          this.relayBackoffUntil = 0;
          this.startHeartbeat();
          void setNativeWallboardRelayActive(true, s.hrMax);
          void this.syncRelayHtml();
          this.lastRelayJson = json;
          this.lastRelayPushMs = now;
          void this.pushRelayWake(next, false);
        }
      } else if (activeNow) {
        const minPushGap = next.mode === 'cardio' ? 250 : 400;
        if (!this.relayBusy && now >= this.relayBackoffUntil
          && (forceRelay || (json !== this.lastRelayJson && now - this.lastRelayPushMs >= minPushGap) || now - this.lastRelayPushMs >= 5000)) {
          void this.pushRelayState(next, json, now);
        }
      } else if (this.relayWasActive) {
        this.relayWasActive = false;
        this.lastStandbySig = '';
        this.stopHeartbeat();
        void setNativeWallboardRelayActive(false);
        const sleepDelay = this.nextSleepDelaySec ?? 30;
        this.nextSleepDelaySec = null;
        void this.pushRelaySleep(next, next.mode === 'standby' ? 'workout_finished' : 'workout_paused', sleepDelay);
      } else if (passiveNow) {
        const sig = this.passiveSig(next);
        const heartbeatDue = next.mode === 'lift' && now - this.lastStandbyPushMs >= PASSIVE_LIFT_HEARTBEAT_MS;
        if (!this.relayBusy && now >= this.relayBackoffUntil && now - this.lastStandbyPushMs >= 400
          && (sig !== this.lastStandbySig || heartbeatDue || (forceRelay && now - this.lastStandbyPushMs >= 5000))) {
          void this.pushRelayStandby(next, sig, now);
        }
      } else if (next.mode === 'standby' && next.standby) {
        const sig = this.standbySig(next);
        if (!this.relayBusy && now >= this.relayBackoffUntil
          && (sig !== this.lastStandbySig || (forceRelay && now - this.lastStandbyPushMs >= 5000))) {
          void this.pushRelayStandby(next, sig, now);
        }
      }
    } else if (this.relayWasActive) {
      this.relayWasActive = false;
      this.lastStandbySig = '';
      this.stopHeartbeat();
      void setNativeWallboardRelayActive(false);
    }
    this.syncPreviewKeepAlive(next, now);
  }
}

export const wallboard = new WallboardController();
export function initWallboardSync(): void {
  wallboard.init();
}
