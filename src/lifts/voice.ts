import { buzz } from '../audio/audio';
import { Emitter } from '../emitter';
import {
  ensureNativeVoicePermission, getNativeVoiceStatus, isNative, nativeHttpJson, onNativeRoomSse, onNativeVoiceResult,
  setNativeRoomVoiceStream, setNativeVoiceListening, speakNativeVoice, type NativeVoiceEvent,
} from '../native/service';
import { getSettings, settingsChanged, updateSettings, type Settings } from '../store/settings';
import { active } from './active';
import {
  advanceCursorAfterLog, applyAddSet, applyAddSetToLastEx, applyDeleteEmptySets,
  jumpToExerciseCursor, jumpToSetInCurrentExercise, resolveTargetSet, stepExerciseCursor, type CursorRef,
} from './cursor';
import { gymCam } from './gymCam';
import { camsForExercise, canLog, editReps, editWeight, forward, labels, toggleDone } from './logic';
import { fmtKg, fromDisplay, liftSettings, toDisplay } from './settings';
import { lifts } from './store';
import type { LiftSet } from './types';
import {
  defaultReadbackForIntent, describeVoiceIntent, hasCommandTailAfterWake, hasWakeWord,
  parseVoiceTranscript, pickSetConfirmTag, stripWakePrefix, voiceIntentKey, type VoiceIntent,
} from './voiceParser';

export interface VoiceActionNotice {
  text: string;
  kind: 'ok' | 'info' | 'warn';
  atMs: number;
  speech?: string | null;
}

export interface AbMicSample {
  source: NativeVoiceEvent['source'];
  tsMs: number;
  transcript: string;
  matched: boolean;
  intentKey: string;
  intentLabel: string;
  hasWake: boolean;
  station?: string;
  executed?: boolean;
}

export interface AbSummary {
  totalTrials: number;
  bothMatch: number;
  roomOnly: number;
  phoneOnly: number;
  disagree: number;
  bothMissed: number;
  roomWins: number;
  phoneWins: number;
  roomCatchPct: number;
  phoneCatchPct: number;
  deltaPts: number;
  relativeGainPct: number | null;
  agreementPct: number | null;
  byStation: { station: string; trials: number; roomCatchPct: number; phoneCatchPct: number; deltaPts: number }[];
}

export interface AbShootoutRun {
  id: string;
  tsMs: number;
  label: string;
  phrasesCount: number;
  roomIntentPct: number;
  phoneIntentPct: number;
  deltaPts: number;
  roomWordPct: number;
  phoneWordPct: number;
  items?: unknown[];
}

type UndoSetFieldSnap = {
  id: string;
  w: number | null;
  r: number | null;
  wAuto?: boolean;
  rAuto?: boolean;
  wSrc?: LiftSet['wSrc'];
  rSrc?: LiftSet['rSrc'];
  rxLock?: boolean;
};

type UndoEntry =
  | {
      type: 'set';
      sessionId: string;
      exUid: string;
      setId: string;
      w: number | null;
      r: number | null;
      wAuto?: boolean;
      rAuto?: boolean;
      wSrc?: LiftSet['wSrc'];
      rSrc?: LiftSet['rSrc'];
      rxLock?: boolean;
      rpe?: number;
      prevLastLoggedExUid: string | null;
      forwardSnap?: UndoSetFieldSnap[];
    }
  | {
      type: 'exs';
      sessionId: string;
      exsJson: string;
      prevCursor: CursorRef | null;
      prevLastLoggedExUid: string | null;
      label: string;
    };

interface WebSpeechRec {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  onresult: ((e: { resultIndex: number; results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal?: boolean }> }) => void) | null;
  onerror: ((e: { error?: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
}

const ARM_WINDOW_MS = 6500;
const BASE_BIAS = [
  'armory', 'check', 'done', 'log', 'undo', 'uncheck', 'clear', 'cancel', 'nevermind',
  'back', 'go back', 'next exercise', 'previous exercise', 'go to exercise',
  'add set', 'add set to last exercise', 'delete empty sets',
  'skip rest', 'add 30 seconds', 'start hold', 'bodyweight', 'reps', 'pause workout', 'resume workout', 'finish workout', 'rpe',
  'camera', 'record set', 'record rack', 'record smith', 'rack camera', 'smith camera', 'clip that', 'save clip', 'clip rack', 'clip smith',
  'replay', 'replay slow', 'play set', 'switch views', 'close video', 'guest record', 'guest rack', 'guest smith',
  'buddy mode', 'buddy mode on', 'buddy mode off', 'solo mode',
];

/** Formats a wake phrase cleanly for UI/Wallboard display (e.g. `'hey jarvis'` -> `'Hey Jarvis'`). */
export function formatWakeDisplay(raw?: string | null): string {
  const clean = (raw ?? 'armory').trim().replace(/\s+/g, ' ') || 'armory';
  return clean
    .split(' ')
    .map((w) => (w ? w[0].toUpperCase() + w.slice(1) : ''))
    .join(' ');
}

type ReplayHandler = (req: { exQuery?: string; setNum?: number; slow?: boolean; close?: boolean }) => Promise<string | null> | string | null;

export interface RemoteCommandFrame {
  cmdId: string;
  action: string;
  payload: Record<string, unknown>;
}

export interface RemoteCommandResult {
  ok: boolean;
  message?: string;
  error?: string;
  needsConfirm?: boolean;
  unfinishedCount?: number;
  sessionId?: string;
  rpe?: number | null;
  upload?: 'done' | 'pending';
  activityId?: string | null;
  uploadError?: string | null;
  summary?: {
    title: string;
    sets: number;
    volumeText: string;
    durationSec: number;
    prsCount: number;
  };
}

/** A replay asked for before the workout screen/handler was ready is held this long, then run. */
const PENDING_REPLAY_TTL_MS = 240_000;

class VoiceController {
  cursor: CursorRef | null = null;
  armedUntilMs = 0;
  listening = false;
  granted = false;
  roomOnline = false;
  roomListening = false;
  roomReady = false;
  roomDevice = '';
  roomWakeWord = '';
  roomWakeEngine: '' | 'openwakeword' | 'whisper' = '';
  roomError: string | null = null;
  abSummary: AbSummary | null = null;
  abRuns: AbShootoutRun[] = [];
  shootoutActive = false;
  lastSource: NativeVoiceEvent['source'] | null = null;
  lastHeard = '';
  lastError: string | null = null;
  lastAction: VoiceActionNotice | null = null;
  holdStarter: ((exUid: string, setId: string, seconds?: number) => boolean) | null = null;
  finishTrigger: (() => void) | null = null;
  camHandler: ((mode: 'arm' | 'clip_last' | 'guest', camera?: string) => Promise<string | null> | string | null) | null = null;
  private _replayHandler: ReplayHandler | null = null;
  private pendingReplay: { intent: VoiceIntent; atMs: number } | null = null;
  get replayHandler(): ReplayHandler | null { return this._replayHandler; }
  set replayHandler(h: ReplayHandler | null) {
    this._replayHandler = h;
    if (h) setTimeout(() => this.flushPendingReplay(), 0);
  }
  switchViewHandler: (() => { ok: boolean; text: string; speech: string }) | null = null;
  buddyHandler: ((on?: boolean) => string | null) | null = null;
  remoteCmdHandler: ((cmd: RemoteCommandFrame) => Promise<RemoteCommandResult>) | null = null;

  readonly changed = new Emitter<void>();
  readonly toasted = new Emitter<{ msg: string; kind?: 'pr' }>();

  private sessionIdBound = '';
  private lastLoggedExUid: string | null = null;
  private liftScreenMounted = false;
  private undoStack: UndoEntry[] = [];
  private inited = false;
  private lastFinalSig = '';
  private lastFinalAt = 0;
  private nativeDesired = false;
  private webRec: WebSpeechRec | null = null;
  private armTimer: ReturnType<typeof setTimeout> | null = null;
  private roomEs: EventSource | null = null;
  private roomRetryTimer: ReturnType<typeof setTimeout> | null = null;
  private roomRetryMs = 2000;
  private lastRoomEventId = 0;
  private lastRoomCfgSig = '';
  private nativeRoomStreamActive = false;
  private shootoutListener: ((sample: AbMicSample) => void) | null = null;
  private abExecAtMs = 0;
  private abExecSource: NativeVoiceEvent['source'] | null = null;
  private lastConfirmTag: string | null = null;
  private partialCommitTimer: ReturnType<typeof setTimeout> | null = null;
  private lastPartialCommitKey = '';
  private lastPartialCommitAt = 0;
  private lastSpokenText = '';
  private lastSpokenAt = 0;
  private lastCommitModeLocalAt = 0;
  private lastExecIntentKey = '';
  private lastExecSource: NativeVoiceEvent['source'] | null = null;
  private lastExecAtMs = 0;

  isArmed(now = Date.now()): boolean {
    return now < this.armedUntilMs;
  }

  isAnyListening(): boolean {
    return this.listening || this.roomListening;
  }

  roomEffectiveWakeWord(st: Settings = getSettings()): string {
    return (this.roomWakeWord || st.voiceRoomWakeWord || st.voiceWakeWord || 'armory').trim() || 'armory';
  }

  activeWakeWord(st: Settings = getSettings()): string {
    if ((st.voiceRoomEnabled && !st.voiceEnabled) || this.roomListening || (this.roomOnline && st.voiceRoomEnabled)) {
      const rw = (this.roomWakeWord || st.voiceRoomWakeWord || '').trim();
      if (rw) return rw;
    }
    return (st.voiceWakeWord || 'armory').trim() || 'armory';
  }

  init(): void {
    if (this.inited) return;
    this.inited = true;
    onNativeVoiceResult((ev) => this.handleEvent(ev));
    if (isNative()) {
      onNativeRoomSse((ev) => {
        if (!ev.connected) {
          this.roomOnline = false;
          this.roomListening = false;
          this.changed.emit();
          return;
        }
        if (ev.frameJson) {
          this.handleRoomSseFrame(ev.frameJson);
          return;
        }
        this.roomOnline = true;
        this.roomError = null;
        void this.pushRoomContext(this.isWorkoutContextActive());
        void gymCam.syncPendingAttachments(true);
        this.changed.emit();
      });
    }
    gymCam.changed?.on(() => {
      this.syncRoomStream();
    });
    lifts.changed.on(() => {
      this.syncCursorToSession();
      this.syncSessionFromSettings();
    });
    settingsChanged.on(() => {
      this.syncSessionFromSettings();
    });
    if (typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', () => {
        if (!document.hidden && this.shouldWantRoomStream()) this.ensureRoomConnected();
      });
    }
    this.syncSessionFromSettings();
    const st = getSettings();
    if (st.gymCamEnabled && st.voiceRoomEnabled) void this.refreshRoomStatus();
  }

  isLiftScreenMounted(): boolean {
    return this.liftScreenMounted;
  }

  setLiftScreenMounted(mounted: boolean): void {
    const changed = this.liftScreenMounted !== mounted;
    this.liftScreenMounted = mounted;
    this.syncSessionFromSettings();
    if (changed) this.changed.emit();
  }

  recordLoggedExercise(exUid: string): void {
    this.syncCursorToSession();
    this.lastLoggedExUid = exUid;
  }

  private snapshotForward(
    sets: {
      id: string;
      w: number | null;
      r: number | null;
      done: boolean;
      wAuto?: boolean;
      rAuto?: boolean;
      wSrc?: LiftSet['wSrc'];
      rSrc?: LiftSet['rSrc'];
      rxLock?: boolean;
    }[],
    setId: string,
  ): UndoSetFieldSnap[] {
    const idx = sets.findIndex((x) => x.id === setId);
    if (idx < 0) return [];
    return sets
      .slice(idx + 1)
      .filter((x) => !x.done)
      .map((x) => ({
        id: x.id,
        w: x.w,
        r: x.r,
        ...(x.wAuto ? { wAuto: true } : {}),
        ...(x.rAuto ? { rAuto: true } : {}),
        ...(x.wSrc ? { wSrc: x.wSrc } : {}),
        ...(x.rSrc ? { rSrc: x.rSrc } : {}),
        ...(x.rxLock ? { rxLock: true } : {}),
      }));
  }

  recordEditedSet(
    sessionId: string,
    exUid: string,
    setId: string,
    sets: {
      id: string;
      w: number | null;
      r: number | null;
      done: boolean;
      wAuto?: boolean;
      rAuto?: boolean;
      wSrc?: LiftSet['wSrc'];
      rSrc?: LiftSet['rSrc'];
      rxLock?: boolean;
      rpe?: number;
    }[],
  ): void {
    this.syncCursorToSession();
    const top = this.undoStack[this.undoStack.length - 1];
    if (top?.type === 'set' && top.sessionId === sessionId && top.exUid === exUid && top.setId === setId) {
      return;
    }
    const target = sets.find((x) => x.id === setId);
    if (!target) return;
    this.undoStack.push({
      type: 'set',
      sessionId,
      exUid,
      setId,
      w: target.w,
      r: target.r,
      wAuto: target.wAuto,
      rAuto: target.rAuto,
      wSrc: target.wSrc,
      rSrc: target.rSrc,
      rxLock: target.rxLock,
      rpe: target.rpe,
      prevLastLoggedExUid: this.lastLoggedExUid,
      forwardSnap: this.snapshotForward(sets, setId),
    });
    if (this.undoStack.length > 20) this.undoStack.shift();
  }

  setCursor(ref: CursorRef | null): void {
    this.syncCursorToSession();
    this.cursor = ref;
    this.changed.emit();
  }

  /** Computes speech biasing phrases (active workout exercises + user custom aliases FIRST, then static commands). */
  biasPhrases(): string[] {
    const out = new Set<string>();
    const s = lifts.active;
    if (s) {
      for (const se of s.exs) {
        out.add(lifts.exOrStub(se.exId).name);
      }
    }
    const st = getSettings();
    const wake = st.voiceWakeWord.trim().toLowerCase();
    if (wake) out.add(wake);
    for (const list of Object.values(st.voiceCustomAliases ?? {})) {
      for (const raw of list ?? []) {
        const clean = raw.replace(/#/g, '').trim();
        if (clean) out.add(clean);
      }
    }
    for (const b of BASE_BIAS) out.add(b);
    return [...out].slice(0, 80);
  }

  refreshBiasPhrases(): void {
    if (this.listening && isNative()) {
      void setNativeVoiceListening(true, this.biasPhrases(), false);
    }
    if (this.roomOnline && this.liftScreenMounted && getSettings().voiceRoomEnabled) {
      void this.pushRoomContext(true);
    }
  }

  setRoomEnabled(on: boolean): void {
    updateSettings({ voiceRoomEnabled: on });
  }

  setCommitMode(mode: 'voice' | 'chime'): void {
    const clean = mode === 'chime' ? 'chime' : 'voice';
    this.lastCommitModeLocalAt = Date.now();
    updateSettings({ voiceSetCommitMode: clean });
    if (getSettings().gymCamEnabled) {
      void this.postRoomJson('/api/voice/config', { setCommitMode: clean }, 2500);
    }
  }

  async setAbCompare(on: boolean): Promise<boolean> {
    if (on && isNative()) {
      const ok = await ensureNativeVoicePermission();
      if (!ok) {
        this.toasted.emit({ msg: 'Microphone permission needed for Dual-Mic A/B benchmark' });
        return false;
      }
    }
    updateSettings({ voiceAbCompare: on });
    if (on) void this.fetchAbSummary();
    return true;
  }

  async startShootout(cb: (sample: AbMicSample) => void): Promise<boolean> {
    if (isNative()) {
      const ok = await ensureNativeVoicePermission();
      if (!ok) {
        this.toasted.emit({ msg: 'Microphone permission denied' });
        return false;
      }
    }
    this.cancelPartialCommit();
    this.shootoutListener = cb;
    this.shootoutActive = true;
    this.syncSessionFromSettings();
    this.changed.emit();
    return true;
  }

  stopShootout(): void {
    if (!this.shootoutActive && !this.shootoutListener) return;
    this.cancelPartialCommit();
    this.shootoutActive = false;
    this.shootoutListener = null;
    this.syncSessionFromSettings();
    this.changed.emit();
  }

  private cancelPartialCommit(): void {
    if (this.partialCommitTimer) {
      clearTimeout(this.partialCommitTimer);
      this.partialCommitTimer = null;
    }
  }

  async fetchAbSummary(): Promise<AbSummary | null> {
    const s = getSettings();
    if (!s.gymCamEnabled) return null;
    if (isNative()) {
      const res = await nativeHttpJson({ url: `${this.roomBaseUrl()}/api/voice/ab`, method: 'GET', timeoutMs: 1800 });
      if (!res?.ok || !res.body) return null;
      try {
        const d = JSON.parse(res.body) as { summary?: AbSummary; runs?: AbShootoutRun[] };
        if (d.summary) this.abSummary = d.summary;
        if (Array.isArray(d.runs)) this.abRuns = d.runs;
        this.changed.emit();
        return this.abSummary;
      } catch {
        return null;
      }
    }
    if (typeof fetch === 'undefined' || typeof AbortController === 'undefined') return null;
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 1800);
    try {
      const res = await fetch(`${this.roomBaseUrl()}/api/voice/ab`, { signal: ctrl.signal, cache: 'no-store' });
      if (!res.ok) return null;
      const d = (await res.json()) as { summary?: AbSummary; runs?: AbShootoutRun[] };
      if (d.summary) this.abSummary = d.summary;
      if (Array.isArray(d.runs)) this.abRuns = d.runs;
      this.changed.emit();
      return this.abSummary;
    } catch {
      return null;
    } finally {
      clearTimeout(timer);
    }
  }

  async saveShootoutRun(run: Omit<AbShootoutRun, 'id' | 'deltaPts'>): Promise<AbShootoutRun | null> {
    const res = await this.postRoomJson<{ ok?: boolean; run?: AbShootoutRun; runs?: AbShootoutRun[] }>('/api/voice/ab/run', run, 2500);
    if (Array.isArray(res?.runs)) this.abRuns = res!.runs;
    this.changed.emit();
    return res?.run ?? null;
  }

  async resetAbStats(clearRuns = false): Promise<AbSummary | null> {
    const res = await this.postRoomJson<{ ok?: boolean; summary?: AbSummary }>('/api/voice/ab/reset', { clearRuns }, 2000);
    if (res?.summary) this.abSummary = res.summary;
    if (clearRuns) this.abRuns = [];
    this.changed.emit();
    return this.abSummary;
  }

  private recordAbSample(sample: AbMicSample): void {
    void this.postRoomJson<{ ok?: boolean; summary?: AbSummary }>('/api/voice/ab/sample', sample, 1500).then((res) => {
      if (res?.summary) {
        this.abSummary = res.summary;
        this.changed.emit();
      }
    });
  }

  private isWorkoutContextActive(): boolean {
    return this.shootoutActive || this.liftScreenMounted || !!lifts.active;
  }

  private shouldWantRoomStream(s: Settings = getSettings()): boolean {
    const wantWorkout = this.shootoutActive || ((s.voiceRoomEnabled || s.voiceAbCompare) && (this.liftScreenMounted || !!lifts.active));
    const wantStandby = (s.wallboardRelayEnabled || s.voiceRoomEnabled) && s.gymCamEnabled && gymCam.online;
    return (wantWorkout || wantStandby) && s.gymCamEnabled;
  }

  ensureRoomConnected(): void {
    const s = getSettings();
    const nativeMode = isNative();
    const want = this.shouldWantRoomStream(s)
      && (nativeMode || typeof EventSource !== 'undefined');
    if (!want) return;
    if (nativeMode) {
      const wake = (s.voiceWakeWord || 'armory').trim() || 'armory';
      if (!this.nativeRoomStreamActive || !this.roomOnline) {
        this.nativeRoomStreamActive = true;
        void setNativeRoomVoiceStream({
          enabled: true,
          baseUrl: this.roomBaseUrl(),
          wakeWord: wake,
          afterId: this.lastRoomEventId,
          reconnect: !this.roomOnline,
        });
      } else {
        void this.pushRoomContext(this.isWorkoutContextActive());
      }
      return;
    }
    if (!this.roomEs || this.roomEs.readyState === 2) {
      if (this.roomRetryTimer) { clearTimeout(this.roomRetryTimer); this.roomRetryTimer = null; }
      this.openRoomEs();
    } else if (this.roomEs.readyState === 1) {
      void this.pushRoomContext(this.isWorkoutContextActive());
    }
  }

  reconnectRoom(): void {
    if (isNative()) {
      this.nativeRoomStreamActive = false;
      this.lastRoomCfgSig = '';
      this.roomOnline = false;
      this.roomListening = false;
      this.changed.emit();
      const s = getSettings();
      const want = this.shouldWantRoomStream(s);
      if (want) {
        const wake = (s.voiceWakeWord || 'armory').trim() || 'armory';
        this.nativeRoomStreamActive = true;
        this.lastRoomCfgSig = `${this.roomBaseUrl()}|${s.voiceWakeWord}|${s.voiceReadback}|${this.isWorkoutContextActive() ? 1 : 0}`;
        void setNativeRoomVoiceStream({
          enabled: true,
          baseUrl: this.roomBaseUrl(),
          wakeWord: wake,
          afterId: this.lastRoomEventId,
          reconnect: true,
        });
      }
      return;
    }
    this.closeRoomEs(false);
    this.roomRetryMs = 2000;
    this.syncRoomStream();
  }

  private applyRoomStatusPayload(d: {
    ready?: boolean;
    listening?: boolean;
    device?: string;
    error?: string | null;
    setCommitMode?: string;
    wakeWord?: string;
    wakeEngine?: string;
  }): void {
    this.roomOnline = true;
    this.roomReady = !!d.ready;
    this.roomListening = !!d.listening;
    this.roomDevice = d.device || '';
    this.roomError = d.error ?? null;
    const wakeWord = typeof d.wakeWord === 'string' ? d.wakeWord.trim().toLowerCase() : '';
    const wakeEngine: '' | 'openwakeword' | 'whisper' =
      d.wakeEngine === 'openwakeword' || d.wakeEngine === 'whisper' ? d.wakeEngine : '';
    if (wakeWord) this.roomWakeWord = wakeWord;
    if (wakeEngine) this.roomWakeEngine = wakeEngine;
    const cur = getSettings();
    const patch: Partial<Settings> = {};
    if (
      (d.setCommitMode === 'voice' || d.setCommitMode === 'chime') &&
      Date.now() - this.lastCommitModeLocalAt > 2500 &&
      cur.voiceSetCommitMode !== d.setCommitMode
    ) {
      patch.voiceSetCommitMode = d.setCommitMode;
    }
    if (wakeWord && cur.voiceRoomWakeWord !== wakeWord) {
      patch.voiceRoomWakeWord = wakeWord;
    }
    if (wakeEngine && cur.voiceRoomWakeEngine !== wakeEngine) {
      patch.voiceRoomWakeEngine = wakeEngine;
    }
    if (Object.keys(patch).length > 0) updateSettings(patch);
  }

  async refreshRoomStatus(): Promise<void> {
    const s = getSettings();
    if (!s.gymCamEnabled) {
      this.roomOnline = false;
      this.roomListening = false;
      this.roomReady = false;
      this.changed.emit();
      return;
    }
    if (isNative()) {
      try {
        const res = await nativeHttpJson({ url: `${this.roomBaseUrl()}/api/voice/status`, method: 'GET', timeoutMs: 1500 });
        if (!res?.ok || !res.body) throw new Error(res?.error || `HTTP ${res?.status ?? 0}`);
        const d = JSON.parse(res.body) as {
          ready?: boolean;
          listening?: boolean;
          device?: string;
          error?: string | null;
          setCommitMode?: string;
          wakeWord?: string;
          wakeEngine?: string;
        };
        this.applyRoomStatusPayload(d);
      } catch {
        this.roomOnline = false;
        this.roomListening = false;
        this.roomReady = false;
      } finally {
        this.changed.emit();
      }
      return;
    }
    if (typeof fetch === 'undefined' || typeof AbortController === 'undefined') {
      this.roomOnline = false;
      this.roomListening = false;
      this.roomReady = false;
      this.changed.emit();
      return;
    }
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 1500);
    try {
      const res = await fetch(`${this.roomBaseUrl()}/api/voice/status`, { signal: ctrl.signal, cache: 'no-store' });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const d = (await res.json()) as {
        ready?: boolean;
        listening?: boolean;
        device?: string;
        error?: string | null;
        setCommitMode?: string;
        wakeWord?: string;
        wakeEngine?: string;
      };
      this.applyRoomStatusPayload(d);
    } catch {
      this.roomOnline = false;
      this.roomListening = false;
      this.roomReady = false;
    } finally {
      clearTimeout(timer);
      this.changed.emit();
    }
  }

  /** Receives a raw Room Mic SSE JSON frame (used by native RoomRelayBridge and tests). */
  receiveRoomSseFrame(rawData: string): void {
    this.handleRoomSseFrame(rawData);
  }

  /** Receives an external voice event (used by Room Mic SSE and tests). */
  receiveExternalEvent(ev: NativeVoiceEvent): void {
    this.handleEvent(ev);
  }

  async setEnabled(on: boolean): Promise<boolean> {
    updateSettings({ voiceEnabled: on });
    if (on && !this.liftScreenMounted && isNative()) {
      const ok = await ensureNativeVoicePermission();
      if (!ok) {
        updateSettings({ voiceEnabled: false });
        this.toasted.emit({ msg: 'Microphone permission denied' });
        this.changed.emit();
        return false;
      }
      this.changed.emit();
      return true;
    }
    return this.applyListening(on && this.liftScreenMounted);
  }

  async restart(): Promise<boolean> {
    updateSettings({ voiceEnabled: true });
    if (!this.liftScreenMounted) return false;
    const ok = await this.applyListening(true, true);
    this.toasted.emit({ msg: 'Voice mic restarted' });
    return ok;
  }

  async refreshStatus(): Promise<void> {
    if (!isNative()) return;
    const st = await getNativeVoiceStatus();
    this.listening = st.listening;
    this.granted = st.granted;
    this.lastError = st.error ?? null;
    this.changed.emit();
  }

  private parseWithFallbackWake(raw: string, requireWake: boolean): VoiceIntent | null {
    const s = getSettings();
    const primaryWake = this.activeWakeWord(s);
    const armed = this.isArmed();
    let intent = parseVoiceTranscript(raw, {
      wakeWord: primaryWake,
      armed,
      requireWake,
      customAliases: s.voiceCustomAliases,
    });
    if (!intent && s.voiceWakeWord && s.voiceWakeWord.trim().toLowerCase() !== primaryWake.trim().toLowerCase()) {
      intent = parseVoiceTranscript(raw, {
        wakeWord: s.voiceWakeWord,
        armed,
        requireWake,
        customAliases: s.voiceCustomAliases,
      });
    }
    return intent;
  }

  /** Directly executes a phrase (used by `#/settings` test runner and tests). */
  runTextCommand(raw: string, requireWake = false): VoiceActionNotice | null {
    this.lastHeard = raw.trim();
    const intent = this.parseWithFallbackWake(raw, requireWake);
    if (!intent) return null;
    return this.executeIntent(intent, false);
  }

  /** Tests any phrase in `#/settings` (works with or without an active workout) and speaks readback. */
  testPhrase(raw: string): { matched: boolean; text: string; speech: string | null } {
    const trimmed = raw.trim();
    this.lastHeard = trimmed;
    const intent = this.parseWithFallbackWake(trimmed, false);
    if (!intent) {
      this.notice(`Didn’t catch “${trimmed}”`, 'warn', false, "Didn't catch that");
      this.speak("Didn't catch that");
      return { matched: false, text: 'Did not match a lift voice command', speech: "Didn't catch that" };
    }
    if (lifts.active) {
      const res = this.executeIntent(intent, true);
      return { matched: true, text: res.text, speech: res.speech ?? null };
    }
    const text = `✓ Matched: ${describeVoiceIntent(intent)}`;
    const speech = defaultReadbackForIntent(intent);
    this.notice(text, 'info', false, speech);
    if (speech) this.speak(speech);
    return { matched: true, text, speech };
  }

  speak(text: string | null | undefined): void {
    const clean = text?.trim();
    if (!clean || !getSettings().voiceReadback) return;
    void speakNativeVoice(clean);
  }

  /** Surfaces an immediate phone toast + TV Wallboard banner notice without TTS speech. */
  showBanner(text: string, kind: VoiceActionNotice['kind'] = 'warn', toastIt = true): VoiceActionNotice {
    return this.notice(text, kind, toastIt, null);
  }

  private syncCursorToSession(): void {
    const curId = lifts.active?.id ?? '';
    if (curId !== this.sessionIdBound) {
      this.sessionIdBound = curId;
      this.cursor = null;
      this.lastLoggedExUid = null;
      this.undoStack = [];
    }
  }

  private syncSessionFromSettings(): void {
    const s = getSettings();
    const want = this.shootoutActive || ((s.voiceEnabled || s.voiceAbCompare) && this.liftScreenMounted);
    if (want && (!this.listening || (isNative() && !this.nativeDesired)) && (isNative() || typeof window !== 'undefined')) {
      void this.applyListening(true);
    } else if (!want && (this.listening || this.webRec || (isNative() && this.nativeDesired))) {
      void this.applyListening(false);
    }
    this.syncRoomStream();
  }

  private roomBaseUrl(): string {
    return (getSettings().gymCamUrl || 'http://192.168.1.152:8766').trim().replace(/\/+$/, '');
  }

  private syncRoomStream(): void {
    const s = getSettings();
    const nativeMode = isNative();
    const want = this.shouldWantRoomStream(s)
      && (nativeMode || typeof EventSource !== 'undefined');
    const ctxActive = this.isWorkoutContextActive();
    const cfgSig = `${this.roomBaseUrl()}|${s.voiceWakeWord}|${s.voiceReadback}`;
    const fullSig = `${cfgSig}|${ctxActive ? 1 : 0}`;
    if (!want) {
      if (nativeMode) {
        if (this.nativeRoomStreamActive || this.roomOnline || this.roomListening) {
          this.closeRoomEs(true);
        }
      } else if (this.roomEs || this.roomRetryTimer || this.roomOnline || this.roomListening) {
        this.closeRoomEs(true);
      }
      this.lastRoomCfgSig = '';
      return;
    }
    if (nativeMode) {
      const prevStreamSig = this.lastRoomCfgSig.split('|').slice(0, 3).join('|');
      const streamCfgChanged = prevStreamSig !== '' && prevStreamSig !== cfgSig;
      const ctxChanged = this.lastRoomCfgSig !== '' && this.lastRoomCfgSig !== fullSig;
      this.lastRoomCfgSig = fullSig;
      const wake = (s.voiceWakeWord || 'armory').trim() || 'armory';
      if (!this.nativeRoomStreamActive || streamCfgChanged) {
        this.nativeRoomStreamActive = true;
        void setNativeRoomVoiceStream({
          enabled: true,
          baseUrl: this.roomBaseUrl(),
          wakeWord: wake,
          afterId: this.lastRoomEventId,
          reconnect: streamCfgChanged,
        });
      } else if (this.roomOnline && ctxChanged) {
        void this.pushRoomContext(ctxActive);
      }
      return;
    }
    const prevStreamSig = this.lastRoomCfgSig.split('|').slice(0, 3).join('|');
    if (prevStreamSig && prevStreamSig !== cfgSig) {
      this.closeRoomEs(false);
      this.roomRetryMs = 2000;
    }
    this.lastRoomCfgSig = fullSig;
    if (!this.roomEs && !this.roomRetryTimer) {
      this.openRoomEs();
    } else if (this.roomEs?.readyState === 1) {
      void this.pushRoomContext(ctxActive);
    }
  }

  private handleRoomSseFrame(rawData: string): void {
    try {
      const d = JSON.parse(rawData) as {
        type?: string;
        id?: number;
        tsMs?: number;
        cmdId?: string;
        action?: string;
        payload?: Record<string, unknown>;
        transcript?: string;
        candidates?: string[];
        silentArm?: boolean;
        ready?: boolean;
        listening?: boolean;
        device?: string;
        error?: string | null;
        setCommitMode?: string;
        wakeWord?: string;
        wakeEngine?: string;
      };
      if (d.type === 'status') {
        this.applyRoomStatusPayload(d);
        this.changed.emit();
        return;
      }
      if (d.type === 'disarm') {
        this.armedUntilMs = 0;
        if (this.armTimer) {
          clearTimeout(this.armTimer);
          this.armTimer = null;
        }
        this.changed.emit();
        return;
      }
      if (d.type === 'pending_attach') {
        void gymCam.syncPendingAttachments(true);
        return;
      }
      if (d.type === 'remote_cmd' && d.cmdId && d.action) {
        const cmdId = String(d.cmdId);
        const frame: RemoteCommandFrame = {
          cmdId,
          action: String(d.action),
          payload: d.payload && typeof d.payload === 'object' ? d.payload : {},
        };
        const exec = this.remoteCmdHandler
          ? this.remoteCmdHandler(frame)
          : Promise.resolve<RemoteCommandResult>({ ok: false, error: 'Remote handler not ready' });
        void exec
          .catch((err): RemoteCommandResult => ({ ok: false, error: (err as Error)?.message || 'Remote command failed' }))
          .then((res) => this.postRoomJson('/api/remote/ack', { cmdId, ...res }, 3000));
        return;
      }
      if (d.type === 'transcript' && d.transcript) {
        const evId = Number(d.id || 0);
        if (evId > 0) {
          if (evId <= this.lastRoomEventId) return;
          this.lastRoomEventId = evId;
        }
        if (d.silentArm) return;
        const wakeHint = (d.wakeWord || this.activeWakeWord()).trim() || 'armory';
        const tsMs = Number(d.tsMs || 0);
        if (!hasCommandTailAfterWake(d.transcript, wakeHint, false) && tsMs > 0 && Date.now() - tsMs > 4000) {
          return;
        }
        this.handleEvent({
          transcript: d.transcript,
          candidates: Array.isArray(d.candidates) ? d.candidates : [d.transcript],
          isFinal: true,
          source: 'room',
          state: 'room',
          ...(typeof d.wakeWord === 'string' && d.wakeWord.trim() ? { wakeWord: d.wakeWord.trim() } : {}),
        });
      }
    } catch {
      /* ignore malformed SSE frame */
    }
  }

  private openRoomEs(): void {
    const s = getSettings();
    const wake = encodeURIComponent((s.voiceWakeWord || 'armory').trim() || 'armory');
    const url = `${this.roomBaseUrl()}/api/voice/events?wake=${wake}${this.lastRoomEventId ? `&afterId=${this.lastRoomEventId}` : ''}`;
    try {
      const es = new EventSource(url);
      this.roomEs = es;
      es.onopen = () => {
        if (this.roomEs !== es) return;
        this.roomRetryMs = 2000;
        this.roomOnline = true;
        this.roomError = null;
        void this.pushRoomContext(this.isWorkoutContextActive());
        void gymCam.syncPendingAttachments(true);
        this.changed.emit();
      };
      es.onmessage = (msg) => {
        if (this.roomEs !== es) return;
        this.handleRoomSseFrame(msg.data);
      };
      es.onerror = () => {
        if (this.roomEs !== es) return;
        try { es.close(); } catch { /* ignore */ }
        this.roomEs = null;
        this.roomOnline = false;
        this.roomListening = false;
        this.changed.emit();
        if (this.shouldWantRoomStream()) {
          if (this.roomRetryTimer) clearTimeout(this.roomRetryTimer);
          const delay = this.roomRetryMs;
          this.roomRetryMs = Math.min(15_000, Math.round(this.roomRetryMs * 1.8));
          this.roomRetryTimer = setTimeout(() => {
            this.roomRetryTimer = null;
            this.syncRoomStream();
          }, delay);
        }
      };
    } catch {
      this.roomOnline = false;
      this.roomListening = false;
      this.changed.emit();
    }
  }

  private closeRoomEs(notifyInactive: boolean): void {
    if (this.roomRetryTimer) {
      clearTimeout(this.roomRetryTimer);
      this.roomRetryTimer = null;
    }
    if (this.nativeRoomStreamActive) {
      this.nativeRoomStreamActive = false;
      void setNativeRoomVoiceStream({ enabled: false });
    }
    if (this.roomEs) {
      const old = this.roomEs;
      this.roomEs = null;
      try { old.close(); } catch { /* ignore */ }
    }
    this.roomListening = false;
    this.roomOnline = false;
    if (notifyInactive) void this.pushRoomContext(false);
    this.changed.emit();
  }

  private async postRoomJson<T>(path: string, body: unknown, timeoutMs = 1500): Promise<T | null> {
    if (isNative()) {
      const res = await nativeHttpJson({
        url: `${this.roomBaseUrl()}${path}`,
        method: 'POST',
        bodyJson: JSON.stringify(body),
        timeoutMs,
      });
      if (!res?.ok || !res.body) return null;
      try {
        return JSON.parse(res.body) as T;
      } catch {
        return null;
      }
    }
    if (typeof fetch === 'undefined' || typeof AbortController === 'undefined') return null;
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      const res = await fetch(`${this.roomBaseUrl()}${path}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
        signal: ctrl.signal,
      });
      if (!res.ok) return null;
      return (await res.json()) as T;
    } catch {
      return null;
    } finally {
      clearTimeout(timer);
    }
  }

  private activeSetContext(): { exercise: string; weight?: number; reps?: number } | null {
    const sess = lifts.active;
    if (!sess) return null;
    const ptr = resolveTargetSet(sess.exs, this.cursor);
    if (!ptr) return null;
    const se = sess.exs[ptr.exIdx];
    const target = se.sets[ptr.setIdx];
    const exName = lifts.exOrStub(se.exId).name;
    const u = liftSettings().unit;
    const w = target?.w != null && target.w > 0 ? toDisplay(target.w, u) : undefined;
    const r = target?.r != null && target.r > 0 ? target.r : undefined;
    return { exercise: exName, ...(w != null ? { weight: w } : {}), ...(r != null ? { reps: r } : {}) };
  }

  private async pushRoomContext(activeNow: boolean): Promise<void> {
    const s = getSettings();
    const activeSet = activeNow ? this.activeSetContext() : null;
    await this.postRoomJson('/api/voice/context', {
      active: activeNow,
      wakeWord: (s.voiceWakeWord || 'armory').trim() || 'armory',
      biasPhrases: activeNow ? this.biasPhrases() : [],
      readback: s.voiceReadback,
      ...(activeSet ? { activeSet } : {}),
    });
  }

  private async ackRoom(payload: {
    armed: boolean;
    speech: string;
    text: string;
    kind: VoiceActionNotice['kind'];
    setCommitMode?: 'voice' | 'chime';
  }): Promise<boolean> {
    const res = await this.postRoomJson<{ ok?: boolean; spoke?: boolean }>('/api/voice/ack', payload, 4000);
    return !!res?.spoke;
  }

  private async applyListening(on: boolean, forceRestart = false): Promise<boolean> {
    if (!on) this.cancelPartialCommit();
    if (isNative()) {
      this.nativeDesired = on;
      const res = await setNativeVoiceListening(on, on ? this.biasPhrases() : [], forceRestart);
      this.listening = res.listening;
      this.granted = res.granted;
      this.lastError = res.error ?? null;
      if (!res.granted && on && res.error) {
        updateSettings({ voiceEnabled: false });
        this.toasted.emit({ msg: res.error });
      }
      this.changed.emit();
      return res.listening;
    }

    // Desktop browser fallback when running Vite dev preview outside Android APK
    this.stopWebRec();
    if (!on || typeof window === 'undefined') {
      this.listening = false;
      this.changed.emit();
      return false;
    }
    const SR = (window as unknown as { SpeechRecognition?: new () => WebSpeechRec; webkitSpeechRecognition?: new () => WebSpeechRec }).SpeechRecognition
      ?? (window as unknown as { webkitSpeechRecognition?: new () => WebSpeechRec }).webkitSpeechRecognition;
    if (!SR) {
      this.listening = false;
      this.lastError = 'Install Armory Fit APK on Pixel for on-device voice commands';
      this.changed.emit();
      return false;
    }
    try {
      const rec = new SR();
      rec.continuous = true;
      rec.interimResults = true;
      rec.lang = 'en-US';
      rec.onresult = (e) => {
        for (let i = e.resultIndex; i < e.results.length; i++) {
          const item = e.results[i];
          const txt = item?.[0]?.transcript?.trim() ?? '';
          if (txt) this.handleEvent({ transcript: txt, isFinal: !!item.isFinal, source: 'mic', state: 'listening' });
        }
      };
      rec.onerror = (e) => {
        if (e.error === 'not-allowed') {
          updateSettings({ voiceEnabled: false });
          this.listening = false;
          this.lastError = 'Microphone permission denied';
          this.changed.emit();
        }
      };
      rec.onend = () => {
        if (getSettings().voiceEnabled && this.webRec === rec) {
          try { rec.start(); } catch { /* ignore */ }
        }
      };
      rec.start();
      this.webRec = rec;
      this.listening = true;
      this.granted = true;
      this.lastError = null;
      this.changed.emit();
      return true;
    } catch (err) {
      this.listening = false;
      this.lastError = (err as Error).message;
      this.changed.emit();
      return false;
    }
  }

  private stopWebRec(): void {
    if (!this.webRec) return;
    const old = this.webRec;
    this.webRec = null;
    try { old.stop(); } catch { /* ignore */ }
  }

  private armNow(): void {
    this.armedUntilMs = Date.now() + ARM_WINDOW_MS;
    if (this.armTimer) clearTimeout(this.armTimer);
    this.armTimer = setTimeout(() => {
      this.armTimer = null;
      if (!this.isArmed()) this.changed.emit();
    }, ARM_WINDOW_MS + 40);
  }

  private handleEvent(ev: NativeVoiceEvent): void {
    if (ev.source === 'mic') {
      if (ev.state === 'paused_bg' || ev.state === 'stopped') {
        this.cancelPartialCommit();
        this.listening = false;
        this.armedUntilMs = 0;
        this.changed.emit();
        return;
      }
      if (ev.state === 'recovering') {
        this.cancelPartialCommit();
        this.listening = false;
        this.lastError = ev.error ?? 'Recovering mic…';
        this.changed.emit();
        return;
      }
      if (ev.state === 'error') {
        this.cancelPartialCommit();
        this.listening = false;
        this.lastError = ev.error ?? 'Voice recognition error';
        this.changed.emit();
        return;
      }
      if (ev.state === 'listening') {
        this.listening = true;
        this.lastError = null;
      }
    }

    const txt = (ev.transcript ?? '').trim();
    const pool = (ev.candidates?.length ? ev.candidates : [txt])
      .map((s) => s.trim())
      .filter(Boolean);
    if (!pool.length) {
      this.changed.emit();
      return;
    }

    const s = getSettings();
    const roomWake = (this.roomWakeWord || s.voiceRoomWakeWord || '').trim().toLowerCase();
    let wakeWord = s.voiceWakeWord;
    if (ev.source === 'room') {
      const cands = [s.voiceWakeWord, ev.wakeWord, roomWake, 'hey jarvis', 'armory']
        .map((w) => (w ?? '').trim().toLowerCase())
        .filter((w, idx, arr) => !!w && arr.indexOf(w) === idx);
      const hitWake = cands.find((cand) => pool.some((c) => hasWakeWord(c, cand)));
      if (hitWake) {
        wakeWord = hitWake;
      } else if (ev.wakeWord?.trim()) {
        wakeWord = ev.wakeWord.trim();
      }
    }
    if (!ev.isFinal && ev.source !== 'lan' && ev.source !== 'room') {
      this.lastHeard = pool[0];
      if (!this.shootoutActive && !this.isArmed() && pool.some((c) => hasWakeWord(c, wakeWord))) {
        this.armNow();
        buzz(20);
      }
      if (!this.shootoutActive && ev.source === 'mic') {
        this.cancelPartialCommit();
        let candHit: string | null = null;
        let intentHit: VoiceIntent | null = null;
        for (const cand of pool) {
          const hit = parseVoiceTranscript(cand, {
            wakeWord,
            armed: this.isArmed(),
            customAliases: s.voiceCustomAliases,
          });
          if (hit && hit.kind !== 'arm_wake') {
            candHit = cand;
            intentHit = hit;
            break;
          }
        }
        if (candHit && intentHit) {
          const candSnap = candHit;
          const poolSnap = [...pool];
          const keySnap = voiceIntentKey(intentHit);
          this.partialCommitTimer = setTimeout(() => {
            this.partialCommitTimer = null;
            if (this.shootoutActive) return;
            this.handleEvent({
              transcript: candSnap,
              candidates: poolSnap,
              isFinal: true,
              source: 'mic',
              state: 'listening',
            });
            this.lastPartialCommitKey = keySnap;
            this.lastPartialCommitAt = Date.now();
          }, 650);
        }
      }
      this.changed.emit();
      return;
    }

    if (ev.source === 'mic') this.cancelPartialCommit();

    const now = Date.now();
    const sig = pool[0].toLowerCase();
    const abActive = !this.shootoutActive && s.voiceAbCompare;
    const sameSource = ev.source === this.lastSource;
    if (this.shootoutActive || abActive) {
      if (sameSource && sig === this.lastFinalSig && now - this.lastFinalAt < 450) return;
    } else {
      const dedupMs = !sameSource ? 2200 : 450;
      if (sig === this.lastFinalSig && now - this.lastFinalAt < dedupMs) return;
    }
    this.lastFinalSig = sig;
    this.lastFinalAt = now;
    this.lastSource = ev.source;

    const customAliases = s.voiceCustomAliases;
    if (this.shootoutActive && this.shootoutListener) {
      let matchedCand: string | null = null;
      let intent: VoiceIntent | null = null;
      for (const cand of pool) {
        const hit = parseVoiceTranscript(cand, { wakeWord, armed: false, customAliases });
        if (hit) {
          matchedCand = cand;
          intent = hit;
          break;
        }
      }
      const heard = matchedCand ?? pool[0];
      this.lastHeard = heard;
      const sample: AbMicSample = {
        source: ev.source,
        tsMs: now,
        transcript: heard,
        matched: !!intent && intent.kind !== 'arm_wake',
        intentKey: voiceIntentKey(intent),
        intentLabel: intent ? describeVoiceIntent(intent) : 'Unmatched',
        hasWake: pool.some((c) => hasWakeWord(c, wakeWord)),
      };
      this.shootoutListener(sample);
      this.changed.emit();
      return;
    }

    const armed = this.isArmed();
    let matchedCand: string | null = null;
    let intent: VoiceIntent | null = null;
    for (const cand of pool) {
      const hit = parseVoiceTranscript(cand, { wakeWord, armed, customAliases });
      if (hit) {
        matchedCand = cand;
        intent = hit;
        break;
      }
    }
    const heard = matchedCand ?? pool[0];
    this.lastHeard = heard;

    if (
      ev.source === 'mic' &&
      intent &&
      intent.kind !== 'arm_wake' &&
      this.lastPartialCommitAt > 0 &&
      now - this.lastPartialCommitAt < 3000 &&
      voiceIntentKey(intent) === this.lastPartialCommitKey
    ) {
      this.changed.emit();
      return;
    }

    if (
      !this.shootoutActive &&
      !abActive &&
      intent &&
      intent.kind !== 'arm_wake' &&
      ev.source !== this.lastExecSource &&
      voiceIntentKey(intent) === this.lastExecIntentKey &&
      now - this.lastExecAtMs < 2500
    ) {
      this.changed.emit();
      return;
    }

    if (abActive) {
      const matchedCmd = !!intent && intent.kind !== 'arm_wake';
      const hasWake = pool.some((c) => hasWakeWord(c, wakeWord));
      const hasTail = hasCommandTailAfterWake(pool[0], wakeWord, armed);
      const suppressed = this.abExecSource != null && ev.source !== this.abExecSource && (now - this.abExecAtMs) < 4500;
      const sess = lifts.active;
      const curPtr = sess ? resolveTargetSet(sess.exs, this.cursor) : null;
      const station = curPtr && sess ? lifts.exOrStub(sess.exs[curPtr.exIdx].exId).name : '';
      if (matchedCmd || hasTail || hasWake) {
        this.recordAbSample({
          source: ev.source,
          tsMs: now,
          transcript: heard,
          matched: matchedCmd,
          intentKey: voiceIntentKey(intent),
          intentLabel: intent ? describeVoiceIntent(intent) : (hasTail ? 'Unmatched' : 'Wake only'),
          hasWake,
          station,
          executed: !suppressed && matchedCmd,
        });
      }
      if (suppressed) {
        this.changed.emit();
        return;
      }
      if (matchedCmd) {
        this.abExecAtMs = now;
        this.abExecSource = ev.source;
      }
    }

    if (!intent) {
      if (hasCommandTailAfterWake(pool[0], wakeWord, armed)) {
        this.armedUntilMs = 0;
        const cleanTail = stripWakePrefix(pool[0], wakeWord);
        const tailWords = cleanTail.split(/\s+/).filter(Boolean);
        const displayHeard = cleanTail || pool[0];
        const chatterRoom = ev.source === 'room' && tailWords.length > 6;
        const n = this.notice(`Didn’t catch “${displayHeard}”`, 'warn', true, chatterRoom ? null : "Didn't catch that");
        this.speakWithSource(chatterRoom ? null : "Didn't catch that", ev.source, n);
      } else {
        this.changed.emit();
      }
      return;
    }
    if (intent.kind !== 'arm_wake') {
      this.lastExecIntentKey = voiceIntentKey(intent);
      this.lastExecSource = ev.source;
      this.lastExecAtMs = now;
    }
    this.executeIntent(intent, true, ev.source);
  }

  private speakWithSource(
    speech: string | null | undefined,
    source: NativeVoiceEvent['source'],
    notice: VoiceActionNotice,
  ): void {
    const s = getSettings();
    const commitMode: 'voice' | 'chime' = s.voiceSetCommitMode === 'chime' ? 'chime' : 'voice';
    const isSetCommit =
      notice.kind === 'ok' &&
      (notice.text.startsWith('✓') || /(?:,\s*(?:check|got it)|^set checked)$/i.test(speech ?? ''));
    const suppressSpokenForCommit = isSetCommit && commitMode === 'chime';
    const rawSpeech = s.voiceReadback && !suppressSpokenForCommit && speech ? speech.trim() : '';
    const now = Date.now();
    let cleanSpeech = rawSpeech;
    if (cleanSpeech) {
      const norm = cleanSpeech.toLowerCase();
      if (norm === this.lastSpokenText && now - this.lastSpokenAt < 2500) {
        cleanSpeech = '';
      } else {
        this.lastSpokenText = norm;
        this.lastSpokenAt = now;
      }
    }
    const useRoomSpeaker = source === 'room' || (this.roomOnline && s.voiceRoomEnabled && s.gymCamEnabled);
    if (useRoomSpeaker) {
      const roomSpeech = cleanSpeech || (suppressSpokenForCommit && s.voiceReadback && speech ? speech.trim() : '');
      if (source === 'room' || roomSpeech) {
        void this.ackRoom({
          armed: this.isArmed(),
          speech: roomSpeech,
          text: notice.text,
          kind: notice.kind,
          setCommitMode: commitMode,
        }).then((spoke) => {
          if (cleanSpeech && !spoke && !suppressSpokenForCommit) this.speak(cleanSpeech);
        });
      }
      return;
    }
    if (cleanSpeech && !suppressSpokenForCommit) this.speak(cleanSpeech);
  }

  private notice(
    text: string,
    kind: VoiceActionNotice['kind'],
    toastIt = true,
    speech: string | null = null,
  ): VoiceActionNotice {
    const n: VoiceActionNotice = { text, kind, atMs: Date.now(), ...(speech ? { speech } : {}) };
    this.lastAction = n;
    this.changed.emit();
    if (toastIt) this.toasted.emit({ msg: text });
    return n;
  }

  private executeIntent(
    intent: VoiceIntent,
    speakIt = false,
    source: NativeVoiceEvent['source'] = 'mic',
  ): VoiceActionNotice {
    if (intent.kind === 'cancel_listen') {
      this.armedUntilMs = 0;
      if (this.armTimer) {
        clearTimeout(this.armTimer);
        this.armTimer = null;
      }
      this.changed.emit();
      return { text: '', kind: 'info', atMs: Date.now() };
    }
    const n = this.runIntent(intent);
    if (source === 'room' || (speakIt && n.speech)) {
      this.speakWithSource(speakIt ? (n.speech ?? null) : null, source, n);
    }
    return n;
  }

  private flushPendingReplay(): void {
    const p = this.pendingReplay;
    if (!p || !this._replayHandler) return;
    this.pendingReplay = null;
    if (Date.now() - p.atMs > PENDING_REPLAY_TTL_MS) return;
    this.runIntent(p.intent);
  }

  private runIntent(intent: VoiceIntent): VoiceActionNotice {
    this.syncCursorToSession();
    if (intent.kind === 'arm_wake') {
      this.armNow();
      buzz(20);
      return this.notice('Listening… say weight & reps or "check"', 'info', false, null);
    }
    if (intent.kind === 'cancel_listen') {
      this.armedUntilMs = 0;
      if (this.armTimer) {
        clearTimeout(this.armTimer);
        this.armTimer = null;
      }
      this.changed.emit();
      return { text: '', kind: 'info', atMs: Date.now() };
    }

    const fallbackSpeech = defaultReadbackForIntent(intent);
    this.armedUntilMs = 0;
    const s = lifts.active;
    if (s && (intent.kind === 'wb_replay') && !this.replayHandler) {
      this.pendingReplay = { intent, atMs: Date.now() };
      return this.notice('Replay queued…', 'info', false, null);
    }
    if (!s) {
      return this.notice('Start a Strength workout to use voice set commands', 'warn', true, 'Start a workout first');
    }

    if (intent.kind === 'rest_skip') {
      active.clearRest();
      buzz(20);
      return this.notice('Rest timer skipped', 'info', true, fallbackSpeech);
    }
    if (intent.kind === 'rest_add') {
      if (!active.rest) {
        return this.notice('No rest timer running', 'warn', true, 'No rest running');
      }
      active.adjustRest(intent.deltaSec);
      buzz(20);
      return this.notice(`${intent.deltaSec >= 0 ? '+' : ''}${intent.deltaSec}s rest`, 'info', true, fallbackSpeech);
    }
    if (intent.kind === 'pause_workout') {
      if (active.pause()) return this.notice('Workout paused', 'info', true, fallbackSpeech);
      return this.notice('Workout is not running', 'warn', true, 'Not running');
    }
    if (intent.kind === 'resume_workout') {
      if (active.resume()) return this.notice('Workout resumed', 'info', true, fallbackSpeech);
      return this.notice('Workout is not paused', 'warn', true, 'Not paused');
    }
    if (intent.kind === 'finish_workout') {
      if (this.finishTrigger) {
        buzz(25);
        this.finishTrigger();
        return this.notice('Finishing workout…', 'info', false, fallbackSpeech);
      }
      return this.notice('Open active Strength workout to finish', 'warn', true, fallbackSpeech);
    }
    if (intent.kind === 'cam_arm' || intent.kind === 'cam_clip_last' || intent.kind === 'cam_guest') {
      if (!this.camHandler) {
        return this.notice('Open active Strength workout to use camera commands', 'warn', true, 'Open a workout first');
      }
      const mode = intent.kind === 'cam_arm' ? 'arm' : intent.kind === 'cam_guest' ? 'guest' : 'clip_last';
      void Promise.resolve(this.camHandler(mode, intent.camera)).then((msg) => {
        if (msg) this.notice(msg, 'info');
      });
      buzz(25);
      const camShort = intent.camera ? ` ${intent.camera.replace(/ cam$/i, '')}` : '';
      return this.notice(
        mode === 'arm' ? `Recording${camShort}…` : mode === 'guest' ? `Guest recording${camShort}…` : 'Clipping last set…',
        'info',
        false,
        mode === 'clip_last' ? fallbackSpeech : null,
      );
    }
    if (intent.kind === 'wb_switch_view') {
      if (!this.switchViewHandler) {
        return this.notice('Open active Strength workout to switch TV views', 'warn', true, 'Open a workout first');
      }
      const res = this.switchViewHandler();
      buzz(20);
      return this.notice(res.text, res.ok ? 'info' : 'warn', true, res.speech);
    }
    if (intent.kind === 'wb_replay' || intent.kind === 'wb_close_replay') {
      if (!this.replayHandler) {
        if (intent.kind === 'wb_replay') {
          this.pendingReplay = { intent, atMs: Date.now() };
          return this.notice('Replay queued…', 'info', false, null);
        }
        return this.notice('Open active Strength workout to replay on TV', 'warn', true, 'Open a workout first');
      }
      const req = intent.kind === 'wb_close_replay'
        ? { close: true }
        : { exQuery: intent.exQuery, setNum: intent.setNum, slow: intent.slow };
      void Promise.resolve(this.replayHandler(req)).then((msg) => {
        if (msg) this.notice(msg, 'info');
      });
      buzz(20);
      return this.notice(
        intent.kind === 'wb_close_replay' ? 'Closing TV replay…' : 'Sending replay to TV…',
        'info',
        false,
        fallbackSpeech,
      );
    }
    if (intent.kind === 'buddy_mode') {
      if (this.buddyHandler) {
        const msg = this.buddyHandler(intent.on) || fallbackSpeech || 'Buddy mode updated';
        buzz(20);
        return this.notice(msg, 'info', true, msg);
      }
      const next = intent.on ?? !getSettings().gymCamBuddyMode;
      updateSettings({ gymCamBuddyMode: next });
      const act = active.session;
      if (act) {
        act.buddyMode = next;
        lifts.saveSession(act, true);
      }
      buzz(20);
      const speech = next ? 'Buddy mode on' : 'Buddy mode off';
      return this.notice(speech, 'info', true, speech);
    }

    const cur = resolveTargetSet(s.exs, this.cursor);
    const pushExsUndo = (label: string): void => {
      this.undoStack.push({
        type: 'exs',
        sessionId: s.id,
        exsJson: JSON.stringify(s.exs),
        prevCursor: this.cursor,
        prevLastLoggedExUid: this.lastLoggedExUid,
        label,
      });
      if (this.undoStack.length > 20) this.undoStack.shift();
    };
    const prevOf = (exId: string) => lifts.previous(exId, s.startMs, s.id);

    if (intent.kind === 'add_set') {
      const targetSe = cur ? s.exs[cur.exIdx] : (this.lastLoggedExUid ? s.exs.find((e) => e.uid === this.lastLoggedExUid) : undefined) ?? s.exs[s.exs.length - 1];
      if (!targetSe) return this.notice('Add an exercise first', 'warn', true, 'Add an exercise first');
      const name = lifts.exOrStub(targetSe.exId).name;
      pushExsUndo(name);
      const res = applyAddSet(s.exs, this.cursor, this.lastLoggedExUid, prevOf);
      this.cursor = res.cursor;
      lifts.saveSession(s, true);
      buzz(25);
      const setCount = targetSe.sets.filter((x) => x.kind !== 'w').length;
      return this.notice(`+ Set ${setCount} added · ${name}`, 'info', true, `Set ${setCount} added`);
    }

    if (intent.kind === 'add_set_prev_ex') {
      let prevSe = this.lastLoggedExUid ? s.exs.find((e) => e.uid === this.lastLoggedExUid) : undefined;
      if (!prevSe && cur && cur.exIdx > 0) prevSe = s.exs[cur.exIdx - 1];
      if (!prevSe) return this.notice('No previous exercise to add a set to', 'warn', true, 'No previous exercise');
      const name = lifts.exOrStub(prevSe.exId).name;
      pushExsUndo(name);
      const res = applyAddSetToLastEx(s.exs, this.cursor, this.lastLoggedExUid, prevOf);
      if (!res.changed) return this.notice('No previous exercise to add a set to', 'warn', true, 'No previous exercise');
      this.cursor = res.cursor;
      const labs = labels(s.exs);
      lifts.saveSession(s, true);
      buzz(25);
      const setCount = prevSe.sets.filter((x) => x.kind !== 'w').length;
      return this.notice(`+ Set ${setCount} on ${labs[res.exIdx] ?? ''} ${name}`, 'info', true, fallbackSpeech);
    }

    if (intent.kind === 'delete_empty_sets') {
      if (!cur) return this.notice('No empty sets on current exercise', 'warn', true, 'No empty sets');
      const seCur = s.exs[cur.exIdx];
      const nameCur = lifts.exOrStub(seCur.exId).name;
      const snapJson = JSON.stringify(s.exs);
      const snapCursor = this.cursor;
      const snapLast = this.lastLoggedExUid;
      const res = applyDeleteEmptySets(s.exs, this.cursor);
      if (!res.changed || !res.deletedCount) {
        return this.notice('No empty sets on current exercise', 'warn', true, 'No empty sets');
      }
      this.undoStack.push({
        type: 'exs',
        sessionId: s.id,
        exsJson: snapJson,
        prevCursor: snapCursor,
        prevLastLoggedExUid: snapLast,
        label: nameCur,
      });
      if (this.undoStack.length > 20) this.undoStack.shift();
      this.cursor = res.cursor;
      lifts.saveSession(s, true);
      buzz(25);
      const nextPtr = resolveTargetSet(s.exs, this.cursor);
      const nextLabel = nextPtr ? ` → ${nextPtr.label} ${lifts.exOrStub(s.exs[nextPtr.exIdx].exId).name}` : '';
      return this.notice(
        `Deleted ${res.deletedCount} empty set${res.deletedCount === 1 ? '' : 's'} · ${nameCur}${nextLabel}`,
        'info',
        true,
        `Deleted ${res.deletedCount} empty ${res.deletedCount === 1 ? 'set' : 'sets'}`,
      );
    }

    if (intent.kind === 'next_ex' || intent.kind === 'prev_ex') {
      const next = stepExerciseCursor(s.exs, cur, intent.kind === 'next_ex' ? 1 : -1);
      if (!next) return this.notice('All sets already logged', 'info', true, 'All sets logged');
      this.cursor = next;
      const ptr = resolveTargetSet(s.exs, this.cursor);
      const exTitle = ptr ? lifts.exOrStub(s.exs[ptr.exIdx].exId).name : '';
      buzz(20);
      return this.notice(
        ptr ? `Target → ${ptr.label} ${exTitle} (Set ${ptr.setNumber})` : 'Moved exercise',
        'info',
        true,
        exTitle ? `Up now, ${exTitle}` : fallbackSpeech,
      );
    }

    if (intent.kind === 'jump_ex') {
      const jumped = jumpToExerciseCursor(s.exs, intent.target, lifts.exOrStub, intent.setNum);
      if (!jumped) return this.notice(`Could not find "${intent.target}" in workout`, 'warn', true, "Didn't find that exercise");
      this.cursor = jumped;
      const ptr = resolveTargetSet(s.exs, this.cursor);
      const exTitle = ptr ? lifts.exOrStub(s.exs[ptr.exIdx].exId).name : intent.target;
      buzz(20);
      const setSuffix = intent.setNum != null && ptr ? ` · Set ${ptr.setNumber}` : '';
      const spk = intent.setNum != null && ptr ? `${exTitle}, set ${ptr.setNumber}` : `Up now, ${exTitle}`;
      return this.notice(
        ptr ? `Target → ${ptr.label} ${exTitle}${setSuffix}` : 'Jumped exercise',
        'info',
        true,
        spk,
      );
    }

    if (intent.kind === 'jump_set') {
      const jumped = jumpToSetInCurrentExercise(s.exs, this.cursor, intent.setNum);
      if (!jumped) return this.notice(`Could not find set ${intent.setNum}`, 'warn', true, "Didn't find that set");
      this.cursor = jumped;
      const ptr = resolveTargetSet(s.exs, this.cursor);
      const exTitle = ptr ? lifts.exOrStub(s.exs[ptr.exIdx].exId).name : '';
      buzz(20);
      return this.notice(
        ptr ? `Target → ${ptr.label} ${exTitle} · Set ${ptr.setNumber}` : `Set ${intent.setNum}`,
        'info',
        true,
        `Set ${intent.setNum}`,
      );
    }

    if (intent.kind === 'uncheck_set') {
      let targetSe: typeof s.exs[number] | undefined;
      let targetSet: typeof s.exs[number]['sets'][number] | undefined;
      if (cur && s.exs[cur.exIdx]?.sets[cur.setIdx]?.done) {
        targetSe = s.exs[cur.exIdx];
        targetSet = targetSe.sets[cur.setIdx];
      } else {
        let bestAt = -1;
        for (const candSe of s.exs) {
          for (const candSet of candSe.sets) {
            if (!candSet.done) continue;
            const at = candSet.at ?? 0;
            if (at >= bestAt) {
              bestAt = at;
              targetSe = candSe;
              targetSet = candSet;
            }
          }
        }
      }
      if (!targetSe || !targetSet) {
        return this.notice('No checked set to uncheck', 'warn', true, 'Nothing to uncheck');
      }
      const exTitle = lifts.exOrStub(targetSe.exId).name;
      pushExsUndo(exTitle);
      targetSet.done = false;
      delete targetSet.at;
      void gymCam.discardSetClips?.(s, targetSe, targetSet);
      active.clearRest();
      void active.resetIfNoneLogged(s);
      this.cursor = { exUid: targetSe.uid, setId: targetSet.id };
      lifts.saveSession(s, true);
      buzz(20);
      return this.notice(`Unchecked ${exTitle}`, 'info', true, fallbackSpeech);
    }

    if (intent.kind === 'amend_last_set') {
      let targetSe: typeof s.exs[number] | undefined;
      let targetSet: typeof s.exs[number]['sets'][number] | undefined;
      let targetSetIdx = -1;
      let bestAt = -1;
      for (const candSe of s.exs) {
        candSe.sets.forEach((candSet, candIdx) => {
          if (!candSet.done) return;
          const at = candSet.at ?? 0;
          if (at >= bestAt) {
            bestAt = at;
            targetSe = candSe;
            targetSet = candSet;
            targetSetIdx = candIdx;
          }
        });
      }
      if (!targetSe || !targetSet || targetSetIdx < 0) {
        return this.notice('No logged set to update', 'warn', true, 'No previous set');
      }
      const ex = lifts.exOrStub(targetSe.exId);
      const u = liftSettings().unit;
      pushExsUndo(ex.name);

      if (intent.bodyweight) {
        editWeight(targetSe, targetSetIdx, 0);
      } else if (intent.weight != null) {
        editWeight(targetSe, targetSetIdx, fromDisplay(intent.weight, u));
      }
      if (ex.type === 'time') {
        const sec = intent.seconds ?? intent.reps;
        if (sec != null) editReps(targetSe, targetSetIdx, sec);
      } else if (intent.reps != null) {
        editReps(targetSe, targetSetIdx, intent.reps);
      }
      if (intent.rpe != null) targetSet.rpe = intent.rpe;

      lifts.saveSession(s, true);
      buzz(20);

      const valTxt = ex.type === 'time'
        ? `${targetSet.r ?? 0}s${targetSet.w ? ` @ ${fmtKg(targetSet.w)} ${u}` : ''}`
        : ex.type === 'bodyweight' && !targetSet.w
          ? `BW × ${targetSet.r ?? 0}`
          : `${targetSet.w != null ? fmtKg(targetSet.w) : '0'} ${u} × ${targetSet.r ?? 0}`;
      const rpeTxt = intent.rpe != null ? ` · RPE ${intent.rpe}` : '';
      return this.notice(`✎ Last set · ${ex.name} · ${valTxt}${rpeTxt}`, 'info', true, fallbackSpeech);
    }

    if (intent.kind === 'amend_set') {
      const ref = intent.target
        ? jumpToExerciseCursor(s.exs, intent.target, lifts.exOrStub, intent.setNum)
        : jumpToSetInCurrentExercise(s.exs, this.cursor, intent.setNum);
      if (!ref) {
        const label = intent.target ? `"${intent.target}" set ${intent.setNum}` : `set ${intent.setNum}`;
        return this.notice(`Could not find ${label}`, 'warn', true, "Didn't find that set");
      }
      const targetSe = s.exs.find((e) => e.uid === ref.exUid);
      const targetSetIdx = targetSe ? targetSe.sets.findIndex((x) => x.id === ref.setId) : -1;
      const targetSet = targetSe && targetSetIdx >= 0 ? targetSe.sets[targetSetIdx] : undefined;
      if (!targetSe || !targetSet) {
        return this.notice(`Could not find set ${intent.setNum}`, 'warn', true, "Didn't find that set");
      }
      const ex = lifts.exOrStub(targetSe.exId);
      const u = liftSettings().unit;
      pushExsUndo(ex.name);

      if (intent.bodyweight) {
        editWeight(targetSe, targetSetIdx, 0);
      } else if (intent.weight != null) {
        editWeight(targetSe, targetSetIdx, fromDisplay(intent.weight, u));
      }
      if (ex.type === 'time') {
        const sec = intent.seconds ?? intent.reps;
        if (sec != null) editReps(targetSe, targetSetIdx, sec);
      } else if (intent.reps != null) {
        editReps(targetSe, targetSetIdx, intent.reps);
      }
      if (intent.rpe != null) targetSet.rpe = intent.rpe;

      lifts.saveSession(s, true);
      buzz(20);

      const valTxt = ex.type === 'time'
        ? `${targetSet.r ?? 0}s${targetSet.w ? ` @ ${fmtKg(targetSet.w)} ${u}` : ''}`
        : ex.type === 'bodyweight' && !targetSet.w
          ? `BW × ${targetSet.r ?? 0}`
          : `${targetSet.w != null ? fmtKg(targetSet.w) : '0'} ${u} × ${targetSet.r ?? 0}`;
      const rpeTxt = intent.rpe != null ? ` · RPE ${intent.rpe}` : '';
      return this.notice(`✎ ${ex.name} · Set ${intent.setNum} · ${valTxt}${rpeTxt}`, 'info', true, fallbackSpeech);
    }

    if (intent.kind === 'clear_set') {
      if (!cur) return this.notice('No target set to clear', 'warn', true, 'Nothing to clear');
      const targetSe = s.exs[cur.exIdx];
      const targetSet = targetSe.sets[cur.setIdx];
      const exTitle = lifts.exOrStub(targetSe.exId).name;
      pushExsUndo(exTitle);
      const wasDone = !!targetSet.done;
      targetSet.done = false;
      delete targetSet.at;
      void gymCam.discardSetClips?.(s, targetSe, targetSet);
      targetSet.w = null;
      targetSet.r = null;
      delete targetSet.wAuto;
      delete targetSet.rAuto;
      delete targetSet.rpe;
      delete targetSet.rxLock;
      if (wasDone) {
        active.clearRest();
        void active.resetIfNoneLogged(s);
      }
      this.cursor = { exUid: targetSe.uid, setId: targetSet.id };
      lifts.saveSession(s, true);
      buzz(20);
      return this.notice(`Cleared ${cur.label} ${exTitle} · Set ${cur.setNumber}`, 'info', true, fallbackSpeech);
    }

    if (intent.kind === 'undo') {
      while (this.undoStack.length && this.undoStack[this.undoStack.length - 1].sessionId !== s.id) {
        this.undoStack.pop();
      }
      const last = this.undoStack.pop();
      if (last?.type === 'exs') {
        const prevExs = JSON.parse(last.exsJson) as typeof s.exs;
        const prevDoneIds = new Set<string>();
        for (const pe of prevExs) {
          for (const ps of pe.sets) {
            if (ps.done) prevDoneIds.add(ps.id);
          }
        }
        for (const candSe of s.exs) {
          for (const candSet of candSe.sets) {
            if (
              (candSet.done || candSet.vids?.length || gymCam.isSaving?.(candSet.id) || gymCam.isArmed?.(candSet.id))
              && !prevDoneIds.has(candSet.id)
            ) {
              void gymCam.discardSetClips?.(s, candSe, candSet);
            }
          }
        }
        s.exs = prevExs;
        this.cursor = last.prevCursor;
        this.lastLoggedExUid = last.prevLastLoggedExUid;
        void active.resetIfNoneLogged(s);
        lifts.saveSession(s, true);
        buzz(25);
        return this.notice(`↶ Undid ${last.label}`, 'warn', true, `Undid ${last.label}`);
      }

      let targetSe: typeof s.exs[number] | undefined;
      let targetSet: typeof s.exs[number]['sets'][number] | undefined;
      if (last?.type === 'set') {
        targetSe = s.exs.find((e) => e.uid === last.exUid);
        targetSet = targetSe?.sets.find((x) => x.id === last.setId);
      }
      if (!targetSe || !targetSet) {
        let bestAt = -1;
        for (const candSe of s.exs) {
          for (const candSet of candSe.sets) {
            if (!candSet.done) continue;
            const at = candSet.at ?? 0;
            if (at >= bestAt) {
              bestAt = at;
              targetSe = candSe;
              targetSet = candSet;
            }
          }
        }
      }
      if (!targetSe || !targetSet) {
        return this.notice('Nothing to undo', 'warn', true, 'Nothing to undo');
      }

      targetSet.done = false;
      delete targetSet.at;
      void gymCam.discardSetClips?.(s, targetSe, targetSet);
      if (last?.type === 'set') {
        targetSet.w = last.w;
        targetSet.r = last.r;
        if (last.wAuto) targetSet.wAuto = true;
        else delete targetSet.wAuto;
        if (last.rAuto) targetSet.rAuto = true;
        else delete targetSet.rAuto;
        if (last.wSrc) targetSet.wSrc = last.wSrc;
        else delete targetSet.wSrc;
        if (last.rSrc) targetSet.rSrc = last.rSrc;
        else delete targetSet.rSrc;
        if (last.rxLock) targetSet.rxLock = true;
        else delete targetSet.rxLock;
        if (last.rpe != null) targetSet.rpe = last.rpe;
        else delete targetSet.rpe;

        if (last.forwardSnap?.length) {
          for (const snap of last.forwardSnap) {
            const other = targetSe.sets.find((x) => x.id === snap.id);
            if (!other || other.done) continue;
            if (other.wAuto || snap.wAuto || snap.rxLock || other.wSrc === 'carry') {
              other.w = snap.w;
              if (snap.wAuto) other.wAuto = true;
              else delete other.wAuto;
              if (snap.wSrc) other.wSrc = snap.wSrc;
              else delete other.wSrc;
            }
            if (other.rAuto || snap.rAuto || snap.rxLock || other.rSrc === 'carry') {
              other.r = snap.r;
              if (snap.rAuto) other.rAuto = true;
              else delete other.rAuto;
              if (snap.rSrc) other.rSrc = snap.rSrc;
              else delete other.rSrc;
            }
            if (snap.rxLock) other.rxLock = true;
            else delete other.rxLock;
          }
        }
      }

      active.clearRest();
      this.cursor = { exUid: targetSe.uid, setId: targetSet.id };
      if (last?.type === 'set') {
        this.lastLoggedExUid = last.prevLastLoggedExUid;
      } else {
        let latestExUid: string | null = null;
        let latestAt = -1;
        for (const candSe of s.exs) {
          for (const candSet of candSe.sets) {
            if (!candSet.done) continue;
            const at = candSet.at ?? 0;
            if (at >= latestAt) {
              latestAt = at;
              latestExUid = candSe.uid;
            }
          }
        }
        this.lastLoggedExUid = latestExUid;
      }
      void active.resetIfNoneLogged(s);
      lifts.saveSession(s, true);
      buzz(25);
      return this.notice(`↶ Undid ${lifts.exOrStub(targetSe.exId).name}`, 'warn', true, 'Undid last set');
    }

    if (!cur) return this.notice('All sets in this workout are complete!', 'ok', true, 'Workout complete');
    const se = s.exs[cur.exIdx];
    const set = se.sets[cur.setIdx];
    const ex = lifts.exOrStub(se.exId);
    const u = liftSettings().unit;

    if (intent.kind === 'start_hold') {
      if (ex.type !== 'time') {
        active.ensureStarted(s);
        active.startRest(intent.seconds ?? active.restSecFor(se), ex.name);
        return this.notice(`Rest timer started · ${ex.name}`, 'info', true, 'Rest started');
      }
      if (this.holdStarter?.(se.uid, set.id, intent.seconds)) {
        buzz(25);
        return this.notice(`▶ Hold countdown · ${intent.seconds ?? set.r ?? 45}s`, 'info', true, fallbackSpeech);
      }
      return this.notice('Open active workout view to run hold countdown', 'warn', true, 'Open active workout');
    }

    if (intent.kind === 'set_only') {
      this.recordEditedSet(s.id, se.uid, set.id, se.sets);
      if (intent.weight != null) editWeight(se, cur.setIdx, fromDisplay(intent.weight, u));
      if (intent.reps != null) editReps(se, cur.setIdx, intent.reps);
      this.cursor = { exUid: se.uid, setId: set.id };
      lifts.saveSession(s, true);
      return this.notice(`Updated ${cur.label} ${ex.name}`, 'info', true, fallbackSpeech);
    }

    // intent.kind === 'log_current'
    const topUndo = this.undoStack[this.undoStack.length - 1];
    const reuseTopUndo = topUndo?.type === 'set' && topUndo.sessionId === s.id && topUndo.exUid === se.uid && topUndo.setId === set.id;
    const undoSnap: UndoEntry | null = reuseTopUndo
      ? null
      : {
          type: 'set',
          sessionId: s.id,
          exUid: se.uid,
          setId: set.id,
          w: set.w,
          r: set.r,
          wAuto: set.wAuto,
          rAuto: set.rAuto,
          wSrc: set.wSrc,
          rSrc: set.rSrc,
          rxLock: set.rxLock,
          rpe: set.rpe,
          prevLastLoggedExUid: this.lastLoggedExUid,
          forwardSnap: this.snapshotForward(se.sets, set.id),
        };
    if (intent.bodyweight) {
      editWeight(se, cur.setIdx, 0);
    } else if (intent.weight != null) {
      editWeight(se, cur.setIdx, fromDisplay(intent.weight, u));
    }
    if (ex.type === 'time') {
      const sec = intent.seconds ?? intent.reps;
      if (sec != null) editReps(se, cur.setIdx, sec);
    } else if (intent.reps != null) {
      editReps(se, cur.setIdx, intent.reps);
    }
    if (intent.rpe != null) set.rpe = intent.rpe;

    if (!canLog(set, ex)) {
      return this.notice(`Need weight & reps for ${cur.label} ${ex.name} (e.g. "Armory 135 for 10")`, 'warn', true, 'Need weight and reps');
    }
    const wasArmed = gymCam.isArmed(set.id) || !!gymCam.adoptServerArmedForSet?.(s, se, set);
    if (set.done) {
      if (set.w == null) set.w = 0;
      set.at = Date.now();
      set.wAuto = false;
      set.rAuto = false;
      forward(se, cur.setIdx, { w: true, r: true, onlyEmpty: true });
    } else {
      const logged = toggleDone(se, cur.setIdx, ex);
      if (!logged) {
        return this.notice(`Could not log ${ex.name}`, 'warn', true, 'Could not log set');
      }
    }
    if (undoSnap) {
      this.undoStack.push(undoSnap);
      if (this.undoStack.length > 20) this.undoStack.shift();
    }

    this.lastLoggedExUid = se.uid;
    active.ensureStarted(s);
    active.afterSetLogged(s, cur.exIdx, cur.setIdx);
    this.cursor = advanceCursorAfterLog(s.exs, { exIdx: cur.exIdx, setIdx: cur.setIdx });
    lifts.saveSession(s, true);
    if (wasArmed) {
      void gymCam.stopAndSaveArmed(s, se, set);
    } else if (set.kind !== 'w' && !set.vids?.length && getSettings().gymCamAutoClipUnarmed) {
      void gymCam.autoClipRecent(s, se, set, camsForExercise(ex, lifts.row(se.exId), se, gymCam.cameras)).then((clips) => {
        if (set.done && clips.length === 0 && gymCam.lastAutoClipReason) {
          this.showBanner(`Auto-clip missed ${ex.name} — saved for review`, 'warn');
        }
      });
    }
    buzz([35, 30, 50]);

    const valTxt = ex.type === 'time'
      ? `${set.r ?? 0}s${set.w ? ` @ ${fmtKg(set.w)} ${u}` : ''}`
      : ex.type === 'bodyweight' && !set.w
        ? `BW × ${set.r ?? 0}`
        : `${set.w != null ? fmtKg(set.w) : '0'} ${u} × ${set.r ?? 0}`;
    const confirmTag = pickSetConfirmTag(this.lastConfirmTag);
    this.lastConfirmTag = confirmTag;
    const hasSpokenNums = intent.weight != null || intent.reps != null || intent.seconds != null;
    const spokenCheck = ex.type === 'time'
      ? `${set.r ?? 0} seconds, ${confirmTag}`
      : ex.type === 'bodyweight' && !set.w
        ? `Bodyweight for ${set.r ?? 0}, ${confirmTag}`
        : set.w != null
          ? `${fmtKg(set.w)} for ${set.r ?? 0}, ${confirmTag}`
          : `For ${set.r ?? 0}, ${confirmTag}`;
    const spoken = hasSpokenNums ? defaultReadbackForIntent(intent, confirmTag) : spokenCheck;
    return this.notice(`✓ ${cur.label} ${ex.name} · ${valTxt}`, 'ok', true, spoken);
  }
}

export const voice = new VoiceController();
