import { loadRuckTarget } from '../domain/ruckTarget';
import { Emitter } from '../emitter';
import { gymCam } from '../lifts/gymCam';
import { isNative, nativeHttpJson } from '../native/service';
import { getSettings } from '../store/settings';
import { wallboard } from '../wallboard/sync';

export type RoomAudioPresetId = 'music_5ch' | 'tv_movie' | 'treadmill' | 'night';
export type RoomModality = 'home' | 'airbike' | 'spin' | 'treadmill' | 'outdoor_run' | 'strength' | 'ruck' | 'outdoor_ruck';
export type MainTvInput = 'hdmi1' | 'hdmi2' | 'home' | '';

export interface RoomPresetMeta {
  id: RoomAudioPresetId;
  label: string;
  shortLabel: string;
}

export interface RoomAudioState {
  ok: boolean;
  disabled?: boolean;
  error?: string;
  host?: string;
  power?: string;
  input?: string;
  volumeDb?: number | null;
  volumeAbs?: number | null;
  volumeMaxAbs?: number;
  volumeMaxDb?: number;
  muted?: boolean;
  surround?: string;
  psMode?: string;
  dco?: string;
  monitorOut?: string;
  activePreset?: string;
  presets?: RoomPresetMeta[];
}

export interface RoomLightState {
  id: string;
  label: string;
  type: 'toggle';
  on: boolean | null;
  available: boolean;
}

export interface RoomFanState {
  id: string;
  label: string;
  type: 'toggle' | 'levels';
  on: boolean | null;
  available: boolean;
  level?: string;
  levels?: string[];
}

export interface RoomDisplayState {
  hdmiOut: string;
  mainTv: { label: string; available: boolean; input?: MainTvInput; power?: string };
  spinTv: { label: string; available: boolean; power?: string };
  wallboard: { label: string; available: boolean; power?: string };
}

export interface GymFanSlot {
  slot: 'tread' | 'bike';
  id: string;
  label: string;
  paired: boolean;
  on: boolean | null;
  type: 'toggle' | 'levels';
  level?: string;
  levels?: string[];
}

export interface RoomMusicState {
  available: boolean;
  target?: 'cube' | 'pc';
  online?: boolean;
  title?: string;
  artist?: string;
  videoId?: string;
  isPaused?: boolean;
  liked?: boolean;
}

export interface RoomState {
  ok: boolean;
  audio: RoomAudioState;
  lights: RoomLightState[];
  fans: RoomFanState[];
  displays: RoomDisplayState;
  music?: RoomMusicState;
  fullRemotePath?: string;
}

export type RoomActionPayload =
  | { domain: 'gym'; action: 'open' | 'close' }
  | { domain: 'audio'; action: 'preset'; preset: RoomAudioPresetId; blastGuard?: boolean }
  | { domain: 'audio'; action: 'volume_set'; value: number }
  | { domain: 'audio'; action: 'volume_step'; delta: number; baseAbs?: number }
  | { domain: 'audio'; action: 'mute'; muted: boolean }
  | { domain: 'audio'; action: 'power'; on: boolean }
  | { domain: 'lights'; action: 'on' | 'off' | 'toggle'; id?: string }
  | { domain: 'displays'; action: 'monitor1' | 'monitor2' | 'monitor_auto' | 'wallboard_on' | 'wallboard_off' | 'wallboard_reload' | 'spin_on' | 'spin_off' | 'tv_on' | 'tv_off' | 'tv_hdmi1' | 'tv_hdmi2' | 'tv_home' }
  | { domain: 'fans'; action: 'on' | 'off' | 'toggle' | 'level'; id: string; level?: string }
  | { domain: 'music'; action: 'toggle' | 'next' | 'previous' | 'quick_mix' | 'like' | 'dislike'; mixId?: string };

export interface RoomActionResult {
  ok: boolean;
  message?: string;
  error?: string;
  blastGuarded?: boolean;
  previousVolumeAbs?: number | null;
  guardedVolumeAbs?: number | null;
  room?: RoomState;
}

export const DEFAULT_ROOM_PRESETS: RoomPresetMeta[] = [
  { id: 'music_5ch', label: 'Music 5ch', shortLabel: 'Music' },
  { id: 'tv_movie', label: 'TV / Movie', shortLabel: 'TV / Movie' },
  { id: 'treadmill', label: 'Treadmill', shortLabel: 'Treadmill' },
  { id: 'night', label: 'Night', shortLabel: 'Night' },
];

export function roomBaseUrl(): string {
  const raw = (getSettings().gymCamUrl || 'http://192.168.1.152:8766').trim().replace(/\/+$/, '');
  return /^https?:\/\//i.test(raw) ? raw : 'http://192.168.1.152:8766';
}

export function inferRoomModality(
  hash: string = typeof location !== 'undefined' ? location.hash : '',
  ruckMode?: 'indoor' | 'outdoor',
  runSource?: 'smart' | 'manual' | 'gps',
): RoomModality {
  const clean = hash.replace(/^#\/?/, '').split('?')[0].toLowerCase();
  if (clean.startsWith('airbike')) return 'airbike';
  if (clean.startsWith('spin')) return 'spin';
  if (clean.startsWith('treadmill')) {
    const src = runSource ?? getSettings().runSource;
    return src === 'gps' ? 'outdoor_run' : 'treadmill';
  }
  if (clean.startsWith('strength/hr')) {
    const mode = ruckMode ?? loadRuckTarget().mode;
    return mode === 'indoor' ? 'ruck' : 'outdoor_ruck';
  }
  if (clean.startsWith('strength')) return 'strength';
  return 'home';
}

export function recommendedPresetForModality(modality: RoomModality): RoomAudioPresetId | null {
  if (modality === 'airbike' || modality === 'strength') return 'music_5ch';
  if (modality === 'spin') return 'tv_movie';
  if (modality === 'treadmill' || modality === 'ruck') return 'treadmill';
  return null;
}

export function modalityLabel(modality: RoomModality): string {
  switch (modality) {
    case 'airbike': return 'AirBike';
    case 'spin': return 'Spin';
    case 'treadmill': return 'Treadmill';
    case 'strength': return 'Strength';
    case 'ruck': return 'Indoor Ruck';
    default: return '';
  }
}

export function isRoomAvailable(modality: RoomModality = inferRoomModality()): boolean {
  if (modality === 'outdoor_ruck' || modality === 'outdoor_run') return false;
  return Boolean(gymCam.online || wallboard.relayOnline || roomStore.online);
}

/** Displays belong ahead of Music when watching TV or checking Standby/Remote; Music belongs ahead on Strength/AirBike. */
export function displaysFirstForModality(modality: RoomModality): boolean {
  return modality === 'treadmill' || modality === 'ruck' || modality === 'spin' || modality === 'home';
}

export function isDisplayOn(power: string | undefined | null): boolean | null {
  const p = String(power || '').trim().toLowerCase();
  if (!p) return null;
  if (p === 'on' || p === 'poweron' || p === 'awake' || p === 'active') return true;
  if (p === 'off' || p === 'poweroff' || p === 'asleep' || p === 'standby' || p === 'displayoff') return false;
  return null;
}

export function isGymActive(st: RoomState | null | undefined): boolean {
  if (!st) return false;
  if (st.audio?.ok && String(st.audio.power || '').toUpperCase() === 'ON') return true;
  if ((st.lights || []).some((l) => l.on === true)) return true;
  if ((st.fans || []).some((f) => f.on === true)) return true;
  if (isDisplayOn(st.displays?.mainTv?.power) === true) return true;
  if (isDisplayOn(st.displays?.spinTv?.power) === true) return true;
  if (isDisplayOn(st.displays?.wallboard?.power) === true) return true;
  return false;
}

/**
 * Maps live Matter Bridge fans into the 2 permanent master gym fan slots (`Tread Fan` & `Spin / Air Fan`)
 * so both slots live cleanly in the layout (greyed out when unpaired) and bind automatically once paired.
 */
export function resolveGymFanSlots(fans: RoomFanState[] | undefined): {
  slots: [GymFanSlot, GymFanSlot];
  extra: RoomFanState[];
} {
  const list = Array.isArray(fans) ? fans : [];
  const used = new Set<string>();
  const match = (rx: RegExp): RoomFanState | undefined =>
    list.find((f) => !used.has(f.id) && (rx.test(f.id) || rx.test(f.label)));

  const tread = match(/tread|run/i);
  if (tread) used.add(tread.id);
  const bike = match(/spin|bike|air/i);
  if (bike) used.add(bike.id);

  const toSlot = (slot: 'tread' | 'bike', fallbackId: string, fallbackLbl: string, live?: RoomFanState): GymFanSlot =>
    live && live.available
      ? {
          slot,
          id: live.id,
          label: live.label || fallbackLbl,
          paired: true,
          on: live.on,
          type: live.type,
          level: live.level,
          levels: live.levels,
        }
      : {
          slot,
          id: fallbackId,
          label: fallbackLbl,
          paired: false,
          on: null,
          type: 'toggle',
        };

  return {
    slots: [
      toSlot('tread', 'tread_fan', 'Tread Fan', tread),
      toSlot('bike', 'bike_fan', 'Spin / Air Fan', bike),
    ],
    extra: list.filter((f) => !used.has(f.id)),
  };
}

export function clampDenonVolAbs(absVal: number, maxAbs = 80): number {
  const hi = Math.max(40, Math.min(98, Number.isFinite(maxAbs) ? maxAbs : 80));
  const clamped = Math.max(20, Math.min(hi, absVal));
  return Math.round(clamped * 2) / 2;
}

export function formatRoomVol(absVal: number | null | undefined): { absText: string; dbText: string } {
  if (absVal == null || !Number.isFinite(Number(absVal))) {
    return { absText: '--', dbText: '-- dB' };
  }
  const n = Math.round(Number(absVal) * 2) / 2;
  const db = Math.round((n - 80) * 10) / 10;
  const absText = Number.isInteger(n) ? String(n) : n.toFixed(1);
  const dbStr = Number.isInteger(db) ? String(db) : db.toFixed(1);
  return { absText, dbText: `${db > 0 ? '+' : ''}${dbStr} dB` };
}

async function requestJson<T>(
  path: string,
  method: 'GET' | 'POST',
  body?: unknown,
  timeoutMs = 3500,
): Promise<{ ok: boolean; status: number; data: T | null; error?: string }> {
  const url = `${roomBaseUrl()}${path}`;
  if (isNative()) {
    const res = await nativeHttpJson({
      url,
      method,
      ...(body !== undefined ? { bodyJson: JSON.stringify(body) } : {}),
      timeoutMs,
    });
    if (res) {
      let data: T | null = null;
      if (res.body) {
        try { data = JSON.parse(res.body) as T; } catch { /* ignore */ }
      }
      return { ok: res.ok, status: res.status, data, error: res.error };
    }
  }
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const resp = await fetch(url, {
      method,
      cache: 'no-store',
      signal: ctrl.signal,
      ...(body !== undefined
        ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
        : {}),
    });
    let data: T | null = null;
    try { data = (await resp.json()) as T; } catch { /* ignore */ }
    return { ok: resp.ok, status: resp.status, data };
  } catch (e) {
    return { ok: false, status: 0, data: null, error: (e as Error).message || 'Network error' };
  } finally {
    clearTimeout(timer);
  }
}

const TRANSIENT_GRACE_MS = 15_000;
const RECONNECT_TICK_MS = 5_000;

class RoomStore {
  state: RoomState | null = null;
  online = false;
  loading = false;
  error = '';
  readonly changed = new Emitter<void>();

  private gen = 0;
  private inFlightCmds = 0;
  private lastOkMs = 0;
  private consecutiveNetFails = 0;
  private monitorRefs = 0;
  private monitorTimer: ReturnType<typeof setInterval> | null = null;
  private retryTimer: ReturnType<typeof setTimeout> | null = null;
  private reconnectInFlight = false;
  private reconnectMisses = 0;
  private nextReconnectAtMs = 0;

  private isTransientStatus(status: number): boolean {
    return status === 0 || status === 502 || status === 503 || status === 504;
  }

  private scheduleFastRetry(delayMs = 3000): void {
    if (this.retryTimer || typeof setTimeout === 'undefined') return;
    this.retryTimer = setTimeout(() => {
      this.retryTimer = null;
      if (typeof document !== 'undefined' && document.hidden) return;
      const mod = inferRoomModality();
      if (mod === 'outdoor_ruck' || mod === 'outdoor_run') return;
      void this.probeAndRecover();
    }, delayMs);
  }

  private handleRequestFailure(status: number, errText: string): void {
    if (this.isTransientStatus(status)) {
      this.consecutiveNetFails += 1;
      const withinGrace = this.lastOkMs > 0 && (Date.now() - this.lastOkMs) < TRANSIENT_GRACE_MS;
      if (status === 0 && this.consecutiveNetFails < 2 && withinGrace) {
        // Hold the Room pill steady across a brief 2-6s OptiPlex worker restart and auto-retry immediately.
        this.online = true;
        this.error = 'Reconnecting to OptiPlex…';
        this.scheduleFastRetry(3000);
      } else if (status === 0) {
        this.online = false;
        this.error = errText || 'OptiPlex unreachable';
        this.nextReconnectAtMs = Date.now() + 5_000;
      } else {
        // HTTP 502/503/504: gateway responded, worker is mid-restart — keep pill visible and retry shortly.
        this.online = true;
        this.error = errText || `HTTP ${status} (reconnecting…)`;
        this.scheduleFastRetry(3000);
      }
      return;
    }
    this.online = true;
    this.error = errText || `HTTP ${status}`;
  }

  async refresh(force = false): Promise<RoomState | null> {
    if (this.inFlightCmds > 0 && !force) return this.state;
    const myGen = this.gen;
    this.loading = true;
    this.changed.emit();
    try {
      const res = await requestJson<RoomState>(`/api/room/state${force ? '?force=1' : ''}`, 'GET', undefined, 3500);
      if (myGen !== this.gen || this.inFlightCmds > 0) return this.state;
      if (res.ok && res.data && res.data.ok) {
        this.state = res.data;
        this.online = true;
        this.error = '';
        this.lastOkMs = Date.now();
        this.consecutiveNetFails = 0;
        this.reconnectMisses = 0;
        this.nextReconnectAtMs = 0;
        if (!gymCam.online && getSettings().gymCamEnabled) {
          void gymCam.probe(1500);
        }
        return res.data;
      }
      const errMsg = (res.data as { error?: string } | null)?.error || res.error || (res.status ? `HTTP ${res.status}` : 'OptiPlex unreachable');
      this.handleRequestFailure(res.status, errMsg);
      return this.state;
    } finally {
      this.loading = false;
      this.changed.emit();
    }
  }

  async send(payload: RoomActionPayload): Promise<RoomActionResult> {
    const myGen = ++this.gen;
    this.inFlightCmds++;
    try {
      const timeoutMs = payload.domain === 'gym' ? 18000 : 6500;
      const res = await requestJson<RoomActionResult>('/api/room/action', 'POST', payload, timeoutMs);
      if (res.data && res.data.room && myGen === this.gen) {
        this.state = res.data.room;
        this.online = true;
        this.error = '';
        this.lastOkMs = Date.now();
        this.consecutiveNetFails = 0;
        this.reconnectMisses = 0;
        this.nextReconnectAtMs = 0;
        this.changed.emit();
      } else if (this.isTransientStatus(res.status)) {
        const errMsg = (res.data as { error?: string } | null)?.error || res.error || (res.status ? `HTTP ${res.status}` : 'OptiPlex unreachable');
        this.handleRequestFailure(res.status, errMsg);
        this.changed.emit();
      }
      if (res.data) return res.data;
      return { ok: false, error: res.error || (res.status ? `HTTP ${res.status}` : 'OptiPlex unreachable') };
    } finally {
      this.inFlightCmds = Math.max(0, this.inFlightCmds - 1);
    }
  }

  /** Re-probe OptiPlex when offline on home Wi-Fi/VPN so the Room pill self-recovers after server restarts. */
  async probeAndRecover(): Promise<boolean> {
    if (this.reconnectInFlight) return this.online;
    if (!getSettings().gymCamEnabled) return false;
    const mod = inferRoomModality();
    if (mod === 'outdoor_ruck' || mod === 'outdoor_run') return false;
    this.reconnectInFlight = true;
    try {
      const info = await gymCam.probe(1500);
      if (info.online) {
        this.reconnectMisses = 0;
        this.nextReconnectAtMs = 0;
        this.consecutiveNetFails = 0;
        this.lastOkMs = Date.now();
        if (!this.online) {
          this.online = true;
          this.error = '';
          this.changed.emit();
        }
        await this.refresh(false);
        return true;
      }
      this.reconnectMisses += 1;
      const delayMs = this.reconnectMisses <= 3 ? 5_000 : this.reconnectMisses <= 6 ? 15_000 : 30_000;
      this.nextReconnectAtMs = Date.now() + delayMs;
      if (this.online && !gymCam.online && !wallboard.relayOnline) {
        const expired = !this.lastOkMs || (Date.now() - this.lastOkMs) >= TRANSIENT_GRACE_MS;
        if (expired) this.markOffline();
      }
      return false;
    } finally {
      this.reconnectInFlight = false;
    }
  }

  /** Ref-counted foreground reconnect monitor shared by all screens via wireChips(). */
  acquireMonitor(): () => void {
    this.monitorRefs += 1;
    if (this.monitorRefs === 1 && !this.monitorTimer && typeof setInterval !== 'undefined') {
      this.monitorTimer = setInterval(() => {
        if (typeof document !== 'undefined' && document.hidden) return;
        const mod = inferRoomModality();
        if (mod === 'outdoor_ruck' || mod === 'outdoor_run') return;
        const avail = isRoomAvailable(mod);
        if (avail && !this.error) {
          this.reconnectMisses = 0;
          this.nextReconnectAtMs = 0;
          return;
        }
        if (Date.now() < this.nextReconnectAtMs) return;
        void this.probeAndRecover();
      }, RECONNECT_TICK_MS);
    }
    let released = false;
    return () => {
      if (released) return;
      released = true;
      this.monitorRefs = Math.max(0, this.monitorRefs - 1);
      if (this.monitorRefs === 0 && this.monitorTimer) {
        clearInterval(this.monitorTimer);
        this.monitorTimer = null;
      }
    };
  }

  resetReconnectBackoff(): void {
    this.reconnectMisses = 0;
    this.nextReconnectAtMs = 0;
  }

  markOffline(): void {
    if (!this.online) return;
    this.online = false;
    this.changed.emit();
  }

  /** Test/helper reset for unit tests. */
  _resetForTest(): void {
    if (this.monitorTimer) {
      clearInterval(this.monitorTimer);
      this.monitorTimer = null;
    }
    if (this.retryTimer) {
      clearTimeout(this.retryTimer);
      this.retryTimer = null;
    }
    this.state = null;
    this.online = false;
    this.loading = false;
    this.error = '';
    this.gen = 0;
    this.inFlightCmds = 0;
    this.lastOkMs = 0;
    this.consecutiveNetFails = 0;
    this.monitorRefs = 0;
    this.reconnectInFlight = false;
    this.reconnectMisses = 0;
    this.nextReconnectAtMs = 0;
  }
}

export const roomStore = new RoomStore();

gymCam.changed.on(() => {
  if (gymCam.online) {
    roomStore.resetReconnectBackoff();
    if (!roomStore.state && !roomStore.loading) {
      void roomStore.refresh(false);
    }
    return;
  }
  if (!gymCam.online && !wallboard.relayOnline && roomStore.online) {
    roomStore.markOffline();
  }
});
