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
  mainTv: { label: string; available: boolean; input?: MainTvInput };
  spinTv: { label: string; available: boolean; power?: string };
  wallboard: { label: string; available: boolean };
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
  | { domain: 'audio'; action: 'preset'; preset: RoomAudioPresetId; blastGuard?: boolean }
  | { domain: 'audio'; action: 'volume_set'; value: number }
  | { domain: 'audio'; action: 'volume_step'; delta: number; baseAbs?: number }
  | { domain: 'audio'; action: 'mute'; muted: boolean }
  | { domain: 'audio'; action: 'power'; on: boolean }
  | { domain: 'lights'; action: 'on' | 'off' | 'toggle'; id?: string }
  | { domain: 'displays'; action: 'monitor1' | 'monitor2' | 'monitor_auto' | 'wallboard_on' | 'wallboard_off' | 'wallboard_reload' | 'spin_on' | 'spin_off' | 'tv_on' | 'tv_off' | 'tv_hdmi1' | 'tv_hdmi2' | 'tv_home' }
  | { domain: 'fans'; action: 'on' | 'off' | 'level'; id: string; level?: string }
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

class RoomStore {
  state: RoomState | null = null;
  online = false;
  loading = false;
  error = '';
  readonly changed = new Emitter<void>();

  private gen = 0;
  private inFlightCmds = 0;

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
        return res.data;
      }
      if (res.status === 0) {
        this.online = false;
        this.error = res.error || 'OptiPlex unreachable';
      } else {
        this.online = true;
        this.error = (res.data as { error?: string } | null)?.error || `HTTP ${res.status}`;
      }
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
      const res = await requestJson<RoomActionResult>('/api/room/action', 'POST', payload, 6500);
      if (res.data && res.data.room && myGen === this.gen) {
        this.state = res.data.room;
        this.online = true;
        this.error = '';
        this.changed.emit();
      } else if (res.status === 0) {
        this.online = false;
        this.error = res.error || 'OptiPlex unreachable';
        this.changed.emit();
      }
      if (res.data) return res.data;
      return { ok: false, error: res.error || (res.status ? `HTTP ${res.status}` : 'OptiPlex unreachable') };
    } finally {
      this.inFlightCmds = Math.max(0, this.inFlightCmds - 1);
    }
  }

  markOffline(): void {
    if (!this.online) return;
    this.online = false;
    this.changed.emit();
  }

  /** Test/helper reset for unit tests. */
  _resetForTest(): void {
    this.state = null;
    this.online = false;
    this.loading = false;
    this.error = '';
    this.gen = 0;
    this.inFlightCmds = 0;
  }
}

export const roomStore = new RoomStore();

gymCam.changed.on(() => {
  if (!gymCam.online && !wallboard.relayOnline && roomStore.online) {
    roomStore.markOffline();
  }
});
