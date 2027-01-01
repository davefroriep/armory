import { Emitter } from '../emitter';
import { getNativeNetworkInfo, isNative, nativeHttpJson, type NativeNetworkInfo } from '../native/service';
import { getSettings, updateSettings } from '../store/settings';
import { planAnalyticsAndLegacySync, type ClipAnalyticsSyncPayload } from './analyticsSync';
import { DEFAULT_FALLBACK_CAM, camsForExercise, normalizeCamList, resolveTrackPolicy } from './logic';
import { KG_PER_LB } from './settings';
import { lifts } from './store';
import { uid, type LiftSession, type LiftSet, type SessionEx, type VideoMeta } from './types';

export type OptiPlexRoute = 'offline' | 'local' | 'vpn_fast_probe' | 'probe';

/**
 * Classifies whether OptiPlex at `baseUrl` can be reached locally without waiting for a 192.168.x.x timeout.
 * Uses Android `ConnectivityManager` Wi-Fi + /24 IPv4 subnet hints (zero location/SSID permission needed).
 */
export function classifyOptiPlexRoute(baseUrl: string, net: NativeNetworkInfo | null): OptiPlexRoute {
  if (!net) return 'probe';
  let host = '';
  try {
    host = new URL(baseUrl).hostname;
  } catch {
    return 'probe';
  }
  const m = host.match(/^(\d+)\.(\d+)\.(\d+)\.(\d+)$/);
  if (!m) return 'probe';
  const a = Number(m[1]);
  const b = Number(m[2]);
  const isPrivate = a === 10 || (a === 192 && b === 168) || (a === 172 && b >= 16 && b <= 31);
  if (!isPrivate) return 'probe';

  const prefix = `${m[1]}.${m[2]}.${m[3]}.`;
  const hasSameSubnet = net.ipv4s.some((ip) => ip.startsWith(prefix));
  if (!net.onWifi && !net.onVpn) return 'offline';
  if (net.onWifi && !net.onVpn) {
    return net.ipv4s.length > 0 && !hasSameSubnet ? 'offline' : 'local';
  }
  return net.onWifi && hasSameSubnet ? 'local' : 'vpn_fast_probe';
}

export const GYM_CAM_PREVIEW_DRIVE_FALLBACK = 'https://drive.google.com/drive/search?q=Armory_Cam_Preview.jpg';
export const DEFAULT_GYM_CAM_URL = 'http://192.168.1.152:8766';

/**
 * Active OptiPlex Gym-Cam origin (`settings.gymCamUrl`, no trailing slash). Single source of truth for
 * `GymCamController.baseUrl()` and the shared `src/rackclip/` `RackClipClient` (pass the function itself so
 * Settings changes apply live without rebuilding the client).
 */
export function gymCamBaseUrl(): string {
  return (getSettings().gymCamUrl || DEFAULT_GYM_CAM_URL).trim().replace(/\/+$/, '');
}

export function formatPreviewAge(updatedMs: number | null, nowMs = Date.now()): string {
  if (updatedMs == null || !Number.isFinite(updatedMs) || updatedMs <= 0) {
    return 'Current camera views on Google Drive';
  }
  const diffMs = Math.max(0, nowMs - updatedMs);
  if (diffMs < 90_000) return 'Updated just now';
  const diffMin = Math.round(diffMs / 60_000);
  if (diffMin < 60) return `Updated ${diffMin}m ago`;
  const diffHr = Math.round(diffMs / 3_600_000);
  if (diffHr < 36) return `Updated ${diffHr}h ago`;
  const monDay = new Date(updatedMs).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
  return `Updated ${monDay}`;
}

export interface GymCamConfigLinkState {
  mode: 'local' | 'offline';
  href: string;
  btnLabel: string;
  btnPrimary: boolean;
  showOfflineBanner: boolean;
  previewHref: string;
  bannerSub: string;
}

export function gymCamConfigLinkState(args: {
  online: boolean;
  probing: boolean;
  enabled: boolean;
  baseUrl: string;
  previewUrl: string;
  previewUpdatedMs: number | null;
  nowMs?: number;
}): GymCamConfigLinkState {
  const rawBase = (args.baseUrl || '').trim().replace(/\/+$/, '');
  const configHref = /^https?:\/\//i.test(rawBase) ? rawBase : 'http://192.168.1.152:8766';
  const rawPrev = (args.previewUrl || '').trim();
  const previewHref = /^https?:\/\//i.test(rawPrev) ? rawPrev : GYM_CAM_PREVIEW_DRIVE_FALLBACK;
  if (args.enabled && args.online) {
    return {
      mode: 'local',
      href: configHref,
      btnLabel: 'Config ↗',
      btnPrimary: true,
      showOfflineBanner: false,
      previewHref,
      bannerSub: '',
    };
  }
  const updatedMs =
    args.previewUpdatedMs != null && Number.isFinite(args.previewUpdatedMs) && args.previewUpdatedMs > 0
      ? args.previewUpdatedMs
      : null;
  const bannerSub = updatedMs
    ? `${formatPreviewAge(updatedMs, args.nowMs)} · Google Drive`
    : 'Current camera views on Google Drive';
  return {
    mode: 'offline',
    href: previewHref,
    btnLabel: 'Preview ↗',
    btnPrimary: false,
    showOfflineBanner: !args.probing || !args.enabled,
    previewHref,
    bannerSub,
  };
}

export interface GymCamBurst {
  id: string | number;
  camera: string;
  startMs: number;
  endMs: number;
  durationSec: number;
  thumb?: string;
  note?: string;
  source?: 'equipment' | 'db_pose' | 'db_rack' | 'motion' | 'pose_lift' | 'pose_hold';
  station?: string;
  posture?: string;
  repCount?: number | null;
  markerUsed?: boolean;
  exId?: string;
  exName?: string;
  weightLb?: number | null;
  isWarmup?: boolean;
  aiIdentified?: boolean;
  matchScore?: number;
  afterCheck?: boolean;
}

export interface IdentifyCandidateResultItem {
  camera: string;
  startMs: number;
  endMs: number;
  isLift: boolean;
  isWarmup: boolean;
  exId: string;
  exName: string;
  estimatedWeightLb?: number | null;
  confidence: number;
  reason?: string;
  aiIdentified?: boolean;
  matchScore?: number;
  afterCheck?: boolean;
}

export interface IdentifySmartSetsResponse {
  ok: boolean;
  quotaPaused?: boolean;
  dailyCapHit?: boolean;
  error?: string;
  results: IdentifyCandidateResultItem[];
}

export interface GymCamSavedClip {
  fileName: string;
  camera: string;
  lanUrl: string;
  startMs: number;
  endMs: number;
  durationSec: number;
  bytes?: number;
  exName?: string;
  hasAudio?: boolean;
  driveUrl?: string;
}

export interface SharePageItemInput {
  exName: string;
  subLabel: string;
  loadLabel: string;
  rpe?: string;
  prLabel?: string;
  peekLabel?: string;
  lanUrl: string;
  fileName?: string;
  durationSec?: number;
  trimStartSec?: number;
  trimEndSec?: number;
}

export interface ShareWorkoutRow {
  exName: string;
  summary: string;
  prLabel?: string;
}

export interface CreateSharePageRequest {
  sessionId: string;
  slug?: string;
  title: string;
  dateLabel?: string;
  summaryMeta?: string;
  includeAudio: boolean;
  shareMode?: 'highlights' | 'peek';
  peekRepCount?: number;
  uniqueSlug?: boolean;
  workoutRows?: ShareWorkoutRow[];
  prCount?: number;
  items: SharePageItemInput[];
}

export interface RepCycleInfo {
  num: number;
  startSec: number;
  midSec: number;
  endSec: number;
  durSec: number;
}

export interface RepWindowPreset {
  startIdx?: number;
  endIdx?: number;
  startSec: number;
  endSec: number;
  durSec: number;
  avgRepSec?: number | null;
  cadenceScore?: number | null;
  label: string;
}

export interface SuggestedRepWindow {
  ok: boolean;
  key?: string;
  clipDurSec?: number;
  baseStartSec?: number;
  baseEndSec?: number;
  mode?: 'reps' | 'hold' | 'full' | 'estimate';
  method?: string;
  totalReps?: number;
  reps?: RepCycleInfo[];
  presets?: {
    first?: RepWindowPreset;
    middle?: RepWindowPreset;
    last?: RepWindowPreset;
    full?: RepWindowPreset;
  };
  suggested?: RepWindowPreset;
  isEstimate?: boolean;
  cached?: boolean;
  error?: string;
}

export interface SuggestRepWindowsItemInput {
  key: string;
  lanUrl: string;
  fileName?: string;
  exName?: string;
  exId?: string;
  camera?: string;
  loggedReps?: number;
  exType?: string;
  trimStartSec?: number;
  trimEndSec?: number;
}

export interface SuggestRepWindowsResult {
  ok: boolean;
  repCount?: number;
  items?: SuggestedRepWindow[];
  error?: string;
}

export interface CreateSharePageResultItem {
  num: string;
  exName: string;
  subLabel: string;
  loadLabel: string;
  srcRel: string;
  posterRel?: string;
  thumbDataUrl?: string;
  durSec: number;
  mb: number;
}

export interface CreateSharePageResult {
  ok: boolean;
  slug: string;
  title: string;
  includeAudio: boolean;
  clipCount: number;
  totalBytes: number;
  totalMb: number;
  totalDurSec: number;
  shareUrl: string;
  publicUrl?: string;
  publicReady?: boolean;
  publicError?: string;
  expiresAtMs?: number;
  retentionDays?: number;
  items?: CreateSharePageResultItem[];
  error?: string;
}

export interface ShareJobStatus {
  ok: boolean;
  jobId?: string;
  status: 'running' | 'done' | 'error';
  stage?: string;
  clipDone?: number;
  clipTotal?: number;
  pct?: number;
  result?: CreateSharePageResult;
  error?: string;
}

export interface GymCamTimeline {
  ok: boolean;
  camera: string;
  minMs: number;
  maxMs: number;
  segmentCount: number;
  recordedSec?: number;
  scanStatus?: string;
  scanPct?: number;
  activity: { tMs: number; e: number }[];
  bursts?: { startMs: number; endMs: number; durationSec: number; peakEnergy?: number }[];
  bursts30: { startMs: number; endMs: number; durationSec: number }[];
  savedClips?: GymCamSavedClip[];
}

export type GymCamTimelineResult =
  | { ok: true; timeline: GymCamTimeline }
  | { ok: false; reason: 'offline' | 'timeout' | 'http' | 'network'; error: string };

export interface GymCamClipSaveResult {
  meta: VideoMeta | null;
  metas?: VideoMeta[];
  error?: string;
}

export interface GymCamTapeFrame {
  tsMs: number;
  url: string;
}

export interface GymCamProbeInfo {
  online: boolean;
  recording: boolean;
  paused: boolean;
  retentionDays: number;
  cameras: string[];
  latencyMs: number;
  previewDriveUrl?: string;
  previewUpdatedMs?: number | null;
}

export interface GymCamPreviewResult {
  lanUrl: string;
  fileName: string;
  camera: string;
  durationSec: number;
  startMs: number;
  endMs: number;
  bytes: number;
  cached?: boolean;
}

export interface GymCamTarget {
  session: LiftSession;
  se: SessionEx;
  set: LiftSet;
}

interface ClipApiResponse {
  ok?: boolean;
  lanUrl?: string;
  fileName?: string;
  camera?: string;
  thumb?: string;
  durationSec?: number;
  startMs?: number;
  endMs?: number;
  bytes?: number;
  hasAudio?: boolean;
  audioSource?: string;
  driveFileId?: string;
  driveUrl?: string;
  skipped?: boolean;
  reason?: string;
  error?: string;
  autoClip?: boolean;
  methodUsed?: string;
  auditSuggested?: boolean;
  clips?: ClipApiResponse[];
}

class GymCamController {
  online = false;
  recording = false;
  paused = false;
  retentionDays = 14;
  cameras: string[] = [];
  clockOffsetMs = 0;
  armed: { sessionId: string; exUid: string; setId: string; startEpochMs: number; camera: string; cameras: string[] } | null = null;
  serverArmedClip: { armedAtMs?: number; camera?: string | null; guest?: boolean; sessionId?: string } | null = null;
  private savingSets = new Map<string, { cam: string; startedAtMs: number; gen: number }>();
  private setClipEpoch = new Map<string, number>();
  lastAutoClipReason: string | null = null;
  lastExtendError: string | null = null;
  guestArmed: { sessionId: string; startEpochMs: number; camera?: string } | null = null;
  savingGuest = false;
  lastSkippedShort = false;
  private probeMisses = 0;
  lastOkMs = 0;
  private driveSyncInFlight = false;
  private pendingAttachInFlight = false;
  private analyticsSyncInFlight = false;
  private lastAnalyticsSyncMs = 0;
  private lastSyncMs = 0;

  readonly changed = new Emitter<void>();
  readonly clipSaved = new Emitter<{ sessionId: string; exUid: string; setId: string; clips: VideoMeta[] }>();
  readonly clipDiscarded = new Emitter<{ sessionId: string; exUid: string; setId: string; videoIds: string[] }>();

  private clipEpochFor(setId: string): number {
    return this.setClipEpoch.get(setId) ?? 0;
  }

  private bumpClipEpoch(setId: string): number {
    const next = this.clipEpochFor(setId) + 1;
    this.setClipEpoch.set(setId, next);
    return next;
  }

  get savingSetId(): string | null {
    for (const id of this.savingSets.keys()) return id;
    return null;
  }

  private beginSaving(setId: string, cam: string, gen = this.clipEpochFor(setId)): void {
    this.savingSets.set(setId, { cam, startedAtMs: Date.now(), gen });
    this.changed.emit();
  }

  private endSaving(setId: string, gen?: number): void {
    if (gen !== undefined) {
      const cur = this.savingSets.get(setId);
      if (!cur || cur.gen !== gen) return;
    }
    if (!this.savingSets.delete(setId)) return;
    this.changed.emit();
  }

  savingInfo(setId: string): { cam: string; startedAtMs: number } | null {
    return this.savingSets.get(setId) ?? null;
  }

  savingCameras(): string[] {
    const out: string[] = [];
    for (const info of this.savingSets.values()) {
      if (info.cam && !out.includes(info.cam)) out.push(info.cam);
    }
    return out;
  }

  baseUrl(): string {
    return gymCamBaseUrl();
  }

  configUrl(): string {
    return this.baseUrl();
  }

  previewDriveUrl(): string {
    const u = (getSettings().gymCamPreviewUrl || '').trim();
    return /^https?:\/\//i.test(u) ? u : GYM_CAM_PREVIEW_DRIVE_FALLBACK;
  }

  previewUpdatedMs(): number | null {
    const v = getSettings().gymCamPreviewUpdatedMs;
    return typeof v === 'number' && Number.isFinite(v) && v > 0 ? v : null;
  }

  serverNowMs(): number {
    return Date.now() + this.clockOffsetMs;
  }

  isArmed(setId: string): boolean {
    return this.armed?.setId === setId;
  }

  isSaving(setId: string): boolean {
    return this.savingSets.has(setId);
  }

  isFreshOnline(maxAgeMs = 10_000): boolean {
    return this.online && this.lastOkMs > 0 && Date.now() - this.lastOkMs <= maxAgeMs;
  }

  /** Resolves once no clip is saving (or after maxMs). Used so ending a workout never orphans an in-flight clip. */
  async waitUntilSaved(maxMs = 120_000): Promise<boolean> {
    const t0 = Date.now();
    while ((this.savingSetId || this.savingGuest) && Date.now() - t0 < maxMs) {
      await new Promise((r) => setTimeout(r, 250));
    }
    return !(this.savingSetId || this.savingGuest);
  }

  cancelArm(): void {
    if (!this.armed) return;
    this.armed = null;
    this.changed.emit();
  }

  /** Live MJPEG (station-cropped) stream URL for the Wallboard TV set tiles. */
  streamUrl(camera: string): string {
    return `${this.baseUrl()}/api/stream?camera=${encodeURIComponent(camera)}&cropped=1`;
  }

  /** Station-cropped single JPEG snapshot URL used to freeze a set tile while saving. */
  croppedSnapshotUrl(camera: string, ts = Date.now()): string {
    return `${this.baseUrl()}/api/snapshot?camera=${encodeURIComponent(camera)}&t=${ts}`;
  }

  /** Server-extracted mid-set JPEG thumbnail URL for a saved MP4 clip. */
  clipThumbUrl(lanUrl: string, width = 360, fileName = ''): string {
    if (!lanUrl && !fileName) return '';
    const q = new URLSearchParams();
    if (lanUrl) q.set('lanUrl', lanUrl);
    q.set('w', String(width));
    if (fileName) q.set('file', fileName);
    return `${this.baseUrl()}/api/clip/thumb?${q.toString()}`;
  }

  snapshotUrl(camera?: string): string {
    const q = camera ? `?camera=${encodeURIComponent(camera)}&t=${Date.now()}` : `?t=${Date.now()}`;
    return `${this.baseUrl()}/api/snapshot${q}`;
  }

  async probe(timeoutMs = 2500, strict = false): Promise<GymCamProbeInfo> {
    if (!getSettings().gymCamEnabled || typeof fetch === 'undefined' || typeof AbortController === 'undefined') {
      const was = this.online || this.recording;
      this.probeMisses = 0;
      this.lastOkMs = 0;
      this.online = false;
      this.recording = false;
      this.paused = false;
      this.cameras = [];
      this.serverArmedClip = null;
      if (was) this.changed.emit();
      return {
        online: false,
        recording: false,
        paused: false,
        retentionDays: this.retentionDays,
        cameras: [],
        latencyMs: 0,
        previewDriveUrl: this.previewDriveUrl(),
        previewUpdatedMs: this.previewUpdatedMs(),
      };
    }

    const net = await getNativeNetworkInfo().catch(() => null);
    const route = classifyOptiPlexRoute(this.baseUrl(), net);
    if (route === 'offline') {
      const was = this.online || this.recording;
      this.probeMisses = 0;
      this.lastOkMs = 0;
      this.online = false;
      this.recording = false;
      this.paused = false;
      this.cameras = [];
      this.serverArmedClip = null;
      if (was) this.changed.emit();
      return {
        online: false,
        recording: false,
        paused: false,
        retentionDays: this.retentionDays,
        cameras: [],
        latencyMs: 0,
        previewDriveUrl: this.previewDriveUrl(),
        previewUpdatedMs: this.previewUpdatedMs(),
      };
    }

    const effTimeout = route === 'vpn_fast_probe'
      ? Math.min(timeoutMs, 750)
      : route === 'local'
        ? Math.min(timeoutMs, 1200)
        : timeoutMs;
    const effStrict = strict || route === 'vpn_fast_probe';

    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), effTimeout);
    const t0 = Date.now();
    try {
      const res = await fetch(`${this.baseUrl()}/api/ping`, { signal: ctrl.signal, cache: 'no-store' });
      const latencyMs = Math.max(1, Date.now() - t0);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = (await res.json()) as {
        service?: string;
        serverEpochMs?: number;
        recording?: boolean;
        paused?: boolean;
        retentionDays?: number;
        cameras?: string[];
        previewDriveUrl?: string;
        previewUpdatedMs?: number | null;
        armedClip?: { armedAtMs?: number; camera?: string | null; guest?: boolean; sessionId?: string } | null;
      };
      if (data?.service !== 'armory-cam') throw new Error('Not armory-cam');
      this.probeMisses = 0;
      this.lastOkMs = Date.now();
      this.clockOffsetMs = typeof data.serverEpochMs === 'number' ? data.serverEpochMs - Date.now() : 0;
      this.online = true;
      this.recording = !!data.recording;
      this.paused = !!data.paused;
      this.serverArmedClip = data.armedClip?.armedAtMs ? data.armedClip : null;
      if (typeof data.retentionDays === 'number' && Number.isFinite(data.retentionDays) && data.retentionDays >= 1) {
        this.retentionDays = Math.round(data.retentionDays);
      }
      this.cameras = Array.isArray(data.cameras) ? data.cameras : [];
      const curSettings = getSettings();
      const nextPreviewUrl =
        typeof data.previewDriveUrl === 'string' && /^https?:\/\//i.test(data.previewDriveUrl.trim())
          ? data.previewDriveUrl.trim()
          : '';
      const nextUpdatedMs =
        typeof data.previewUpdatedMs === 'number' && Number.isFinite(data.previewUpdatedMs) && data.previewUpdatedMs > 0
          ? Math.round(data.previewUpdatedMs)
          : null;
      const patch: Partial<Pick<typeof curSettings, 'gymCamPreviewUrl' | 'gymCamPreviewUpdatedMs'>> = {};
      if (nextPreviewUrl && nextPreviewUrl !== curSettings.gymCamPreviewUrl) {
        patch.gymCamPreviewUrl = nextPreviewUrl;
      }
      if (nextUpdatedMs !== null && nextUpdatedMs !== curSettings.gymCamPreviewUpdatedMs) {
        patch.gymCamPreviewUpdatedMs = nextUpdatedMs;
      }
      if (patch.gymCamPreviewUrl !== undefined || patch.gymCamPreviewUpdatedMs !== undefined) {
        updateSettings(patch);
      }
      this.changed.emit();
      if (Date.now() - this.lastSyncMs > 60_000) {
        this.lastSyncMs = Date.now();
        void this.syncDriveLinks();
        void this.syncPendingAttachments();
        void this.syncClipAnalytics();
      }
      return {
        online: true,
        recording: this.recording,
        paused: this.paused,
        retentionDays: this.retentionDays,
        cameras: this.cameras,
        latencyMs,
        previewDriveUrl: this.previewDriveUrl(),
        previewUpdatedMs: this.previewUpdatedMs(),
      };
    } catch {
      this.probeMisses += 1;
      if (effStrict || !this.online || this.probeMisses >= 2) {
        const was = this.online || this.recording;
        this.lastOkMs = 0;
        this.online = false;
        this.recording = false;
        this.paused = false;
        this.cameras = [];
        this.serverArmedClip = null;
        if (was) this.changed.emit();
      }
      return {
        online: this.online,
        recording: this.recording,
        paused: this.paused,
        retentionDays: this.retentionDays,
        cameras: this.cameras,
        latencyMs: 0,
        previewDriveUrl: this.previewDriveUrl(),
        previewUpdatedMs: this.previewUpdatedMs(),
      };
    } finally {
      clearTimeout(timer);
    }
  }

  private async postJsonResult<T>(
    path: string,
    body: unknown,
    timeoutMs = 6000,
  ): Promise<{ ok: true; data: T } | { ok: false; status?: number; timedOut?: boolean; error: string }> {
    if (isNative()) {
      const res = await nativeHttpJson({
        url: `${this.baseUrl()}${path}`,
        method: 'POST',
        bodyJson: JSON.stringify(body),
        timeoutMs,
      });
      if (!res) return { ok: false, error: 'OptiPlex not reachable' };
      let parsed: (T & { error?: string }) | null = null;
      if (res.body) {
        try {
          parsed = JSON.parse(res.body) as T & { error?: string };
        } catch {
          parsed = null;
        }
      }
      if (!res.ok || !parsed) {
        const timedOut = res.status === 504 || /timed out|timeout/i.test(res.error || '');
        return {
          ok: false,
          status: res.status || undefined,
          timedOut,
          error:
            (typeof parsed?.error === 'string' && parsed.error.trim()) ||
            res.error ||
            (res.status ? `Server error (HTTP ${res.status})` : 'OptiPlex not reachable'),
        };
      }
      return { ok: true, data: parsed };
    }
    if (typeof fetch === 'undefined' || typeof AbortController === 'undefined') {
      return { ok: false, error: 'Network client unavailable' };
    }
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      const res = await fetch(`${this.baseUrl()}${path}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
        signal: ctrl.signal,
      });
      let parsed: (T & { error?: string }) | null = null;
      try {
        parsed = (await res.json()) as T & { error?: string };
      } catch {
        parsed = null;
      }
      if (!res.ok || !parsed) {
        return {
          ok: false,
          status: res.status,
          timedOut: res.status === 504,
          error: (typeof parsed?.error === 'string' && parsed.error.trim()) || `Server error (HTTP ${res.status})`,
        };
      }
      return { ok: true, data: parsed };
    } catch (err) {
      const timedOut = (err as { name?: string } | null)?.name === 'AbortError';
      return {
        ok: false,
        timedOut,
        error: timedOut ? 'OptiPlex request timed out' : 'OptiPlex not reachable',
      };
    } finally {
      clearTimeout(timer);
    }
  }

  private async postJson<T>(path: string, body: unknown, timeoutMs = 6000): Promise<T | null> {
    const res = await this.postJsonResult<T>(path, body, timeoutMs);
    return res.ok ? res.data : null;
  }

  async sessionEnter(s: LiftSession): Promise<void> {
    if (!this.online || !getSettings().gymCamEnabled) return;
    s.camSessionId ??= s.id;
    const r = await this.postJson<{ ok?: boolean }>('/api/session/start', { sessionId: s.camSessionId, name: s.name });
    if (r?.ok) {
      this.recording = true;
      this.paused = false;
      this.changed.emit();
    }
  }

  async sessionPause(s: LiftSession): Promise<void> {
    if (!this.online) return;
    await this.postJson('/api/session/pause', { sessionId: s.camSessionId ?? s.id });
    this.paused = true;
    this.changed.emit();
  }

  async sessionResume(s: LiftSession): Promise<void> {
    if (!this.online) return;
    await this.postJson('/api/session/resume', { sessionId: s.camSessionId ?? s.id });
    this.paused = false;
    this.recording = true;
    this.changed.emit();
  }

  async sessionFinish(s: LiftSession): Promise<void> {
    this.armed = null;
    this.guestArmed = null;
    this.changed.emit();
    if (!this.online) return;
    // Wait in the background so any in-flight clip finishes encoding before closing OptiPlex session segments.
    if (this.savingSetId || this.savingGuest) {
      await this.waitUntilSaved(120_000);
    }
    await this.postJson('/api/session/stop', { sessionId: s.camSessionId ?? s.id, discard: false });
    this.recording = false;
    this.paused = false;
    this.changed.emit();
    void this.reconcileSessionClips(s);
  }

  /** Fire-and-forget post-workout reconciliation for completed working sets missing clips. */
  async reconcileSessionClips(s: LiftSession): Promise<boolean> {
    if (!this.online || typeof fetch === 'undefined') return false;
    const hasMissingWorking = s.exs.some((se) =>
      se.sets.some((st) => st.done && st.kind !== 'w' && !(st.vids?.length)),
    );
    if (!hasMissingWorking) return false;
    const sid = s.camSessionId ?? s.id;
    const linkedSpans: Array<{ camera: string; startMs: number; endMs: number; fileName?: string; lanUrl?: string }> = [];
    for (const se of s.exs) {
      for (const st of se.sets) {
        for (const vid of st.vids ?? []) {
          const vm = lifts.videos.get(vid);
          if (!vm || vm.source !== 'gymcam') continue;
          if (vm.clipStartMs && vm.clipEndMs && vm.clipEndMs > vm.clipStartMs) {
            linkedSpans.push({
              camera: vm.camera || DEFAULT_FALLBACK_CAM,
              startMs: Math.round(vm.clipStartMs),
              endMs: Math.round(vm.clipEndMs),
              ...(vm.fileName ? { fileName: vm.fileName } : {}),
              ...(vm.lanUrl ? { lanUrl: vm.lanUrl } : {}),
            });
          }
        }
      }
    }
    const exsPayload = s.exs.map((se) => {
      const ex = lifts.exOrStub(se.exId);
      const cams = camsForExercise(ex, lifts.row(se.exId), se, this.cameras);
      return {
        exId: se.exId,
        exName: ex.name,
        exType: ex.type,
        equip: ex.equip,
        cams,
        sets: se.sets.map((st) => ({
          setId: st.id,
          kind: st.kind,
          done: !!st.done,
          hasClip: !!(st.vids?.length),
          reps: st.r ?? null,
          weightLb: st.w != null ? Math.round(st.w / KG_PER_LB) : null,
          atMs: st.at != null ? Math.round(st.at + this.clockOffsetMs) : null,
        })),
      };
    });
    const res = await this.postJson(
      '/api/session/reconcile',
      { sessionId: sid, exs: exsPayload, linkedSpans },
      8000,
    );
    if (res && typeof setTimeout !== 'undefined') {
      const t = setTimeout(() => { void this.syncPendingAttachments(); }, 12_000);
      if (typeof (t as { unref?: () => void }).unref === 'function') {
        (t as { unref: () => void }).unref();
      }
    }
    return !!res;
  }

  async sessionDiscard(s: LiftSession): Promise<void> {
    this.armed = null;
    this.guestArmed = null;
    if (!this.online) return;
    await this.postJson('/api/session/stop', { sessionId: s.camSessionId ?? s.id, discard: true });
    this.recording = false;
    this.paused = false;
    this.changed.emit();
  }

  armSet(s: LiftSession, se: SessionEx, set: LiftSet, cameras?: string | string[], startEpochMs?: number): boolean {
    const raw = normalizeCamList(cameras);
    const list = raw.length ? raw : [DEFAULT_FALLBACK_CAM];
    const startMs = startEpochMs ?? (this.online ? this.serverNowMs() : Date.now());
    this.armed = { sessionId: s.id, exUid: se.uid, setId: set.id, startEpochMs: startMs, camera: list[0], cameras: list };
    this.changed.emit();
    return true;
  }

  /** Adopts an active OptiPlex `serverArmedClip` latch onto `set` if the phone missed the voice arm event. */
  adoptServerArmedForSet(s: LiftSession, se: SessionEx, set: LiftSet, cameras?: string | string[]): boolean {
    const srv = this.serverArmedClip;
    if (!srv?.armedAtMs || srv.guest || this.isArmed(set.id)) return false;
    const raw = normalizeCamList(
      cameras ?? (srv.camera ? [srv.camera] : camsForExercise(lifts.exOrStub(se.exId), lifts.row(se.exId), se, this.cameras)),
    );
    const list = raw.length ? raw : [DEFAULT_FALLBACK_CAM];
    this.armed = { sessionId: s.id, exUid: se.uid, setId: set.id, startEpochMs: srv.armedAtMs, camera: list[0], cameras: list };
    this.serverArmedClip = null;
    this.changed.emit();
    return true;
  }

  resolveLanUrl(raw?: string): string {
    if (!raw) return '';
    return /^https?:\/\//i.test(raw) ? raw : `${this.baseUrl()}${raw.startsWith('/') ? '' : '/'}${raw}`;
  }

  /** Upgrade Gym-Cam VideoMeta rows with Drive URLs, `hasAudio` status & byte size resolved on OptiPlex. */
  async syncDriveLinks(): Promise<number> {
    if (!this.online || this.driveSyncInFlight || typeof fetch === 'undefined') return 0;
    const candidates = [...lifts.videos.values()].filter(
      (v) => v.source === 'gymcam' && !!v.fileName,
    );
    if (!candidates.length) return 0;
    this.driveSyncInFlight = true;
    const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), 5000) : null;
    try {
      const res = await fetch(`${this.baseUrl()}/api/clips?limit=200`, {
        ...(ctrl ? { signal: ctrl.signal } : {}),
        cache: 'no-store',
      });
      if (!res.ok) return 0;
      const body = (await res.json()) as { clips?: { fileName?: string; driveUrl?: string; hasAudio?: boolean; bytes?: number }[] };
      const byFile = new Map<string, { driveUrl?: string; hasAudio?: boolean; bytes?: number }>();
      for (const c of body.clips ?? []) {
        if (c.fileName) {
          byFile.set(c.fileName, {
            ...(c.driveUrl && /^https?:\/\//i.test(c.driveUrl) ? { driveUrl: c.driveUrl } : {}),
            ...(c.hasAudio !== undefined ? { hasAudio: !!c.hasAudio } : {}),
            ...(typeof c.bytes === 'number' && c.bytes > 0 ? { bytes: c.bytes } : {}),
          });
        }
      }
      let updated = 0;
      for (const v of candidates) {
        const info = byFile.get(v.fileName!);
        if (!info) continue;
        const nextUri = info.driveUrl && info.driveUrl !== v.uri ? info.driveUrl : v.uri;
        const nextAudio = info.hasAudio !== undefined ? info.hasAudio : v.hasAudio;
        const nextBytes = info.bytes !== undefined && nextAudio !== v.hasAudio ? info.bytes : v.bytes;
        if (nextUri !== v.uri || nextAudio !== v.hasAudio || nextBytes !== v.bytes) {
          await lifts.saveVideoMeta({
            ...v,
            ...(nextUri ? { uri: nextUri } : {}),
            ...(nextAudio !== undefined ? { hasAudio: nextAudio } : {}),
            ...(nextBytes !== undefined ? { bytes: nextBytes } : {}),
          });
          updated++;
        }
      }
      if (updated) this.changed.emit();
      return updated;
    } catch {
      return 0;
    } finally {
      if (timer) clearTimeout(timer);
      this.driveSyncInFlight = false;
    }
  }

  /** Pull approved or trust-gated backfilled clips + unattach requests from OptiPlex LAN and ack delivery. */
  async syncPendingAttachments(force = false): Promise<number> {
    if ((!this.online && !force) || this.pendingAttachInFlight || typeof fetch === 'undefined') return 0;
    this.pendingAttachInFlight = true;
    const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), 5000) : null;
    try {
      const res = await fetch(`${this.baseUrl()}/api/clips/pending-attach`, {
        ...(ctrl ? { signal: ctrl.signal } : {}),
        cache: 'no-store',
      });
      if (!res.ok) return 0;
      const body = (await res.json()) as {
        attachments?: Array<{
          id?: string;
          sessionId?: string;
          exId?: string;
          setId?: string;
          camera?: string;
          fileName?: string;
          lanUrl?: string;
          durationSec?: number;
          bytes?: number;
          clipStartMs?: number;
          clipEndMs?: number;
          hasAudio?: boolean;
          uri?: string;
          thumb?: string;
          ms?: number;
        }>;
        unattach?: Array<{ id?: string; sessionId?: string; setId?: string; videoId?: string }>;
      };
      const atts = Array.isArray(body.attachments) ? body.attachments : [];
      const unatts = Array.isArray(body.unattach) ? body.unattach : [];
      if (!atts.length && !unatts.length) return 0;

      await lifts.ready;
      const ackIds: string[] = [];
      const ackUnIds: string[] = [];
      let attachedCount = 0;
      let changedAny = false;

      for (const v of atts) {
        const vid = String(v.id ?? '').trim();
        const sid = String(v.sessionId ?? '').trim();
        const setId = String(v.setId ?? '').trim();
        const lanUrl = String(v.lanUrl ?? '').trim();
        if (!vid || !sid || !setId || !lanUrl) continue;
        const sess = lifts.sessions.get(sid);
        if (!sess) continue;
        let targetSet: LiftSet | undefined;
        for (const se of sess.exs) {
          const hit = se.sets.find((st) => st.id === setId);
          if (hit) {
            targetSet = hit;
            break;
          }
        }
        if (!targetSet) continue;
        const resolvedUrl = this.resolveLanUrl(lanUrl) ?? lanUrl;
        const cleanFileName = String(v.fileName ?? '').trim();
        const alreadyAttached = (targetSet.vids ?? []).some((existingId) => {
          if (existingId === vid) return true;
          const existing = lifts.videos.get(existingId);
          if (!existing) return false;
          const exUrl = existing.lanUrl ? (this.resolveLanUrl(existing.lanUrl) ?? existing.lanUrl) : '';
          if (exUrl && exUrl === resolvedUrl) return true;
          if (cleanFileName && existing.fileName && existing.fileName === cleanFileName) return true;
          return false;
        });
        if (alreadyAttached) {
          ackIds.push(vid);
          continue;
        }
        const meta: VideoMeta = {
          id: vid,
          sessionId: sid,
          exId: String(v.exId ?? ''),
          setId,
          ms: typeof v.ms === 'number' ? v.ms : Date.now(),
          mime: 'video/mp4',
          bytes: typeof v.bytes === 'number' ? v.bytes : 0,
          thumb: String(v.thumb ?? ''),
          linkOnly: true,
          source: 'gymcam',
          camera: String(v.camera || 'Rack Cam'),
          lanUrl: resolvedUrl,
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
          lifts.saveSession(sess, true);
          attachedCount += 1;
        }
        changedAny = true;
        ackIds.push(vid);
      }

      for (const u of unatts) {
        const uidVal = String(u.id ?? '').trim();
        const sid = String(u.sessionId ?? '').trim();
        const setId = String(u.setId ?? '').trim();
        const vid = String(u.videoId ?? '').trim();
        if (!vid) continue;
        const sess = sid ? lifts.sessions.get(sid) : undefined;
        if (sess && setId) {
          for (const se of sess.exs) {
            const hit = se.sets.find((st) => st.id === setId);
            if (hit && Array.isArray(hit.vids) && hit.vids.includes(vid)) {
              hit.vids = hit.vids.filter((x) => x !== vid);
              lifts.saveSession(sess, true);
              changedAny = true;
            }
          }
        }
        if (typeof lifts.deleteVideo === 'function') {
          await lifts.deleteVideo(vid, true);
          changedAny = true;
        }
        if (uidVal) ackUnIds.push(uidVal);
      }

      if (ackIds.length || ackUnIds.length) {
        await fetch(`${this.baseUrl()}/api/clips/pending-attach/ack`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ids: ackIds, unattachIds: ackUnIds }),
        }).catch(() => {});
      }
      if (changedAny) this.changed.emit();
      if (attachedCount > 0 && typeof document !== 'undefined') {
        void import('../ui/lifts/kit')
          .then(({ toast }) => toast(`Attached ${attachedCount} backfilled clip${attachedCount === 1 ? '' : 's'}`))
          .catch(() => {});
      }
      return ackIds.length + ackUnIds.length;
    } catch {
      return 0;
    } finally {
      if (timer) clearTimeout(timer);
      this.pendingAttachInFlight = false;
    }
  }

  /** Pull `<clip>.analytics.json` per-rep kinematics + promoted Lifting Vault clips from OptiPlex into Phone IndexedDB. */
  async syncClipAnalytics(opts?: {
    fileNames?: string[];
    includeLegacyPromoted?: boolean;
    force?: boolean;
  }): Promise<{ updated: number; addedVault: number }> {
    const force = !!opts?.force;
    const fileNames = opts?.fileNames?.filter((n) => !!n && n.trim().length > 0);
    if ((!this.online && !force) || this.analyticsSyncInFlight || typeof fetch === 'undefined') {
      return { updated: 0, addedVault: 0 };
    }
    const now = Date.now();
    if (!force && !fileNames?.length && now - this.lastAnalyticsSyncMs < 45_000) {
      return { updated: 0, addedVault: 0 };
    }
    this.analyticsSyncInFlight = true;
    const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), 20_000) : null;
    try {
      await lifts.ready;
      const includeLegacy = opts?.includeLegacyPromoted ?? (!fileNames || fileNames.length === 0);
      const wantSet = fileNames?.length ? new Set(fileNames) : null;
      const loggedRepsByFile: Record<string, number> = {};
      for (const s of lifts.sessions.values()) {
        if (s.status !== 'done' || s.id.startsWith('vault-')) continue;
        for (const se of s.exs) {
          const ex = lifts.exOrStub(se.exId);
          if (ex.type === 'time') continue;
          for (const st of se.sets) {
            if (!st.done || !st.r || st.r < 1 || !st.vids?.length) continue;
            for (const vidId of st.vids) {
              const vm = lifts.videos.get(vidId);
              if (!vm || vm.guest) continue;
              const fn = vm.fileName || (vm.lanUrl ? vm.lanUrl.split('?')[0].split('/').filter(Boolean).pop() : '');
              if (!fn) continue;
              if (wantSet && !wantSet.has(fn)) continue;
              loggedRepsByFile[fn] = Math.round(st.r);
            }
          }
        }
      }
      const res = await fetch(`${this.baseUrl()}/api/clips/analytics/sync`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ...(fileNames?.length ? { fileNames } : {}),
          ...(Object.keys(loggedRepsByFile).length ? { loggedRepsByFile } : {}),
          includeLegacyPromoted: includeLegacy,
        }),
        ...(ctrl ? { signal: ctrl.signal } : {}),
        cache: 'no-store',
      });
      if (!res.ok) return { updated: 0, addedVault: 0 };
      const payload = (await res.json()) as ClipAnalyticsSyncPayload;
      if (!payload || payload.ok === false) return { updated: 0, addedVault: 0 };

      const plan = planAnalyticsAndLegacySync({
        payload,
        sessions: lifts.sessions,
        videos: lifts.videos,
        resolveLanUrl: (rel) => this.resolveLanUrl(rel) ?? rel,
      });

      await lifts.applyAnalyticsSyncBatch(plan);

      this.lastAnalyticsSyncMs = Date.now();
      if (plan.updatedVideos.length || plan.addedVideos.length || plan.changedSessions.length || plan.deletedSessionIds.length) {
        this.changed.emit();
      }
      return {
        updated: plan.updatedVideos.length,
        addedVault: plan.addedVideos.length,
      };
    } catch {
      return { updated: 0, addedVault: 0 };
    } finally {
      if (timer) clearTimeout(timer);
      this.analyticsSyncInFlight = false;
    }
  }

  armGuest(s: LiftSession, camera?: string): void {
    const cam = camera?.trim();
    this.guestArmed = {
      sessionId: s.camSessionId ?? s.id,
      startEpochMs: this.serverNowMs(),
      ...(cam ? { camera: cam } : {}),
    };
    this.changed.emit();
  }

  cancelGuest(): void {
    if (!this.guestArmed) return;
    this.guestArmed = null;
    this.changed.emit();
  }

  async stopAndSaveGuest(s: LiftSession): Promise<VideoMeta | null> {
    if (!this.guestArmed || this.savingGuest) return null;
    const { startEpochMs: startMs, camera, sessionId } = this.guestArmed;
    const endMs = Math.max(startMs + 1000, this.serverNowMs());
    this.guestArmed = null;
    this.savingGuest = true;
    this.changed.emit();
    try {
      const requestId = `guest_${Math.round(startMs)}_${Math.round(endMs)}_${camera || 'auto'}`;
      const body = {
        sessionId: sessionId || (s.camSessionId ?? s.id),
        exId: '_guest',
        exName: 'Guest Clip',
        setId: `_guest_${uid()}`,
        startMs,
        endMs,
        requestId,
        includeAudio: true,
        ...(camera ? { camera } : {}),
      };
      let res = await this.postJson<ClipApiResponse>('/api/clip', body, 120_000);
      if (!res) {
        await new Promise((r) => setTimeout(r, 1200));
        res = await this.postJson<ClipApiResponse>('/api/clip', body, 120_000);
      }
      const lanUrl = this.resolveLanUrl(res?.lanUrl);
      if (!lanUrl || !res) return null;
      this.online = true;
      this.probeMisses = 0;
      const meta: VideoMeta = {
        id: uid(),
        sessionId: s.id,
        exId: '_guest',
        setId: '_guest',
        ms: Date.now(),
        mime: 'video/mp4',
        bytes: res.bytes ?? 0,
        thumb: res.thumb ?? '',
        linkOnly: true,
        guest: true,
        source: 'gymcam',
        camera: res.camera || camera || 'Rack Cam',
        lanUrl,
        ...(res.fileName ? { fileName: res.fileName } : {}),
        ...(res.durationSec ? { durationSec: res.durationSec } : {}),
        ...(res.startMs != null ? { clipStartMs: res.startMs } : {}),
        ...(res.endMs != null ? { clipEndMs: res.endMs } : {}),
        ...(res.hasAudio !== undefined ? { hasAudio: !!res.hasAudio } : {}),
        ...(res.driveUrl ? { uri: res.driveUrl } : {}),
      };
      await lifts.addVideo(meta);
      this.changed.emit();
      return meta;
    } finally {
      this.savingGuest = false;
      this.changed.emit();
    }
  }

  private async persistClipFromServer(target: GymCamTarget, clip: ClipApiResponse): Promise<VideoMeta | null> {
    const lanUrl = this.resolveLanUrl(clip.lanUrl);
    if (!lanUrl) return null;
    const liveSession = lifts.sessions.get(target.session.id) ?? target.session;
    const liveSe = liveSession.exs.find((x) => x.uid === target.se.uid) ?? target.se;
    const liveSet = liveSe.sets.find((x) => x.id === target.set.id) ?? target.set;
    const meta: VideoMeta = {
      id: uid(),
      sessionId: liveSession.id,
      exId: liveSe.exId,
      setId: liveSet.id,
      ms: Date.now(),
      mime: 'video/mp4',
      bytes: clip.bytes ?? 0,
      thumb: clip.thumb ?? '',
      linkOnly: true,
      source: 'gymcam',
      camera: clip.camera || 'Rack Cam',
      lanUrl,
      ...(clip.fileName ? { fileName: clip.fileName } : {}),
      ...(clip.durationSec ? { durationSec: clip.durationSec } : {}),
      ...(clip.startMs != null ? { clipStartMs: clip.startMs } : {}),
      ...(clip.endMs != null ? { clipEndMs: clip.endMs } : {}),
      ...(clip.hasAudio !== undefined ? { hasAudio: !!clip.hasAudio } : {}),
      ...(clip.driveUrl ? { uri: clip.driveUrl } : {}),
    };
    await lifts.addVideo(meta);
    if (!(liveSet.vids ?? []).includes(meta.id)) {
      liveSet.vids = [...(liveSet.vids ?? []), meta.id];
    }
    lifts.saveSession(liveSession, true);
    this.changed.emit();
    return meta;
  }

  private isLiveSetDone(s: LiftSession, se: SessionEx, set: LiftSet): boolean {
    const liveSession = lifts.sessions.get(s.id) ?? s;
    const liveSe = liveSession.exs.find((x) => x.uid === se.uid) ?? se;
    const liveSet = liveSe.sets.find((x) => x.id === set.id) ?? set;
    return !!liveSet.done;
  }

  private deleteReturnedClips(res: ClipApiResponse | null): void {
    const rawClips = res?.clips?.length ? res.clips : (res?.lanUrl ? [res] : []);
    const liveFiles = new Set<string>();
    const liveUrls = new Set<string>();
    if (lifts.videos) {
      for (const v of lifts.videos.values()) {
        if (v.fileName) liveFiles.add(v.fileName);
        if (v.lanUrl) liveUrls.add(this.resolveLanUrl(v.lanUrl));
      }
    }
    for (const item of rawClips) {
      const lanUrl = this.resolveLanUrl(item.lanUrl);
      const fileName = item.fileName || '';
      if ((fileName && liveFiles.has(fileName)) || (lanUrl && liveUrls.has(lanUrl))) {
        continue;
      }
      if (lanUrl || fileName) {
        void this.deleteClip({
          source: 'gymcam',
          ...(lanUrl ? { lanUrl } : {}),
          ...(fileName ? { fileName } : {}),
        });
      }
    }
  }

  /**
   * Synchronously detaches any Gym Cam clips, active arm, or in-flight save state from a set
   * (used on undo/uncheck so phantom clips never remain linked or block re-check auto-clipping).
   */
  detachSetClipsForUndo(s: LiftSession, se: SessionEx, set: LiftSet): VideoMeta[] {
    this.bumpClipEpoch(set.id);
    const wasSaving = this.savingSets.delete(set.id);
    const wasArmed = this.armed?.setId === set.id;
    let hadChange = wasSaving;
    if (wasArmed) {
      this.armed = null;
      hadChange = true;
    }
    if (wasArmed || wasSaving) {
      void this.postJson(
        '/api/clip/cancel',
        {
          sessionId: s.camSessionId ?? s.id,
          setId: set.id,
          ...(wasArmed ? { clearArmed: true } : {}),
        },
        3000,
      );
    }

    const liveSession = lifts.sessions.get(s.id) ?? s;
    const liveSe = liveSession.exs.find((x) => x.uid === se.uid) ?? se;
    const liveSet = liveSe.sets.find((x) => x.id === set.id) ?? set;

    const candidateIds = new Set<string>([...(liveSet.vids ?? []), ...(set.vids ?? [])]);
    const removedIds: string[] = [];
    const detached: VideoMeta[] = [];
    for (const vidId of candidateIds) {
      const meta = lifts.videos?.get(vidId);
      if (!meta || meta.source === 'gymcam') {
        removedIds.push(vidId);
        if (meta) detached.push(meta);
      }
    }

    if (removedIds.length > 0) {
      const removedSet = new Set(removedIds);
      if (liveSet.vids?.length) {
        const next = liveSet.vids.filter((id) => !removedSet.has(id));
        if (next.length) liveSet.vids = next;
        else delete liveSet.vids;
      }
      if (set !== liveSet && set.vids?.length) {
        const next = set.vids.filter((id) => !removedSet.has(id));
        if (next.length) set.vids = next;
        else delete set.vids;
      }
      this.clipDiscarded.emit({
        sessionId: liveSession.id,
        exUid: liveSe.uid,
        setId: liveSet.id,
        videoIds: removedIds,
      });
      hadChange = true;
    }

    if (hadChange) this.changed.emit();
    return detached;
  }

  /** Permanently deletes previously detached Gym Cam clips from IndexedDB and the OptiPlex DVR. */
  async commitDetachedClips(metas: readonly VideoMeta[]): Promise<void> {
    for (const meta of metas) {
      if (meta.source === 'gymcam') void this.deleteClip(meta);
      await lifts.deleteVideo?.(meta.id, false);
    }
  }

  /** Cancels any armed/in-flight clip and deletes any attached Gym Cam clips for an unchecked/undone set. */
  async discardSetClips(s: LiftSession, se: SessionEx, set: LiftSet): Promise<number> {
    const detached = this.detachSetClipsForUndo(s, se, set);
    await this.commitDetachedClips(detached);
    return detached.length;
  }

  async stopAndSaveArmed(s: LiftSession, se: SessionEx, set: LiftSet): Promise<VideoMeta[]> {
    this.lastSkippedShort = false;
    if (!this.armed || this.armed.setId !== set.id || this.isSaving(set.id)) return [];
    const { startEpochMs: rawStartMs, camera, cameras } = this.armed;
    const rawNowMs = this.serverNowMs();
    if (rawNowMs - rawStartMs < 3000) {
      this.armed = null;
      this.lastSkippedShort = true;
      this.changed.emit();
      void this.postJson('/api/clip/cancel', {}, 3000);
      return [];
    }
    const maxArmedMs = 180_000;
    const startMs = rawNowMs - rawStartMs > maxArmedMs ? rawNowMs - 75_000 : rawStartMs;
    const camList = normalizeCamList(cameras?.length ? cameras : camera);
    const effCams = camList.length ? camList : [DEFAULT_FALLBACK_CAM];
    const endMs = Math.max(startMs + 1000, rawNowMs);
    this.armed = null;
    const gen = this.clipEpochFor(set.id);
    this.beginSaving(set.id, effCams[0], gen);
    try {
      const ex = lifts.exOrStub(se.exId);
      const exName = ex.name;
      const requestId = `set_${set.id}_${Math.round(startMs)}_${Math.round(endMs)}`;
      const body = {
        sessionId: s.camSessionId ?? s.id,
        exId: se.exId,
        exName,
        exType: ex.type,
        setId: set.id,
        startMs,
        endMs,
        requestId,
        ...(ex.type !== 'time' && set.r && set.r > 0 ? { loggedReps: set.r } : {}),
        camera: effCams[0],
        cameras: effCams,
        includeAudio: true,
      };
      let res = await this.postJson<ClipApiResponse>('/api/clip', body, 240_000);
      if (!res && this.clipEpochFor(set.id) === gen) {
        await new Promise((r) => setTimeout(r, 1200));
        if (this.clipEpochFor(set.id) === gen) {
          res = await this.postJson<ClipApiResponse>('/api/clip', body, 240_000);
        }
      }
      if (this.clipEpochFor(set.id) !== gen) {
        this.deleteReturnedClips(res);
        return [];
      }
      const rawClips = res?.clips?.length ? res.clips : (res?.lanUrl ? [res] : []);
      if (!rawClips.length) return [];
      this.online = true;
      this.probeMisses = 0;
      return await this.persistClipsFromRes(s, se, set, res);
    } finally {
      this.endSaving(set.id, gen);
    }
  }

  private recentPrevSetAtMs(s: LiftSession, setId: string, atMs: number, gapMs: number): number {
    let prevLocalAt = 0;
    for (const ex of s.exs) {
      for (const st of ex.sets) {
        if (st.id !== setId && st.done && st.at != null && st.at < atMs - gapMs && st.at > prevLocalAt) {
          prevLocalAt = st.at;
        }
      }
    }
    return prevLocalAt;
  }

  private async persistClipsFromRes(s: LiftSession, se: SessionEx, set: LiftSet, res: ClipApiResponse | null): Promise<VideoMeta[]> {
    const rawClips = res?.clips?.length ? res.clips : (res?.lanUrl ? [res] : []);
    const saved: VideoMeta[] = [];
    for (const item of rawClips) {
      const meta = await this.persistClipFromServer({ session: s, se, set }, item);
      if (meta) saved.push(meta);
    }
    if (saved.length > 0) {
      this.clipSaved.emit({ sessionId: s.id, exUid: se.uid, setId: set.id, clips: saved });
      const fns = saved.map((c) => c.fileName || '').filter(Boolean);
      if (fns.length) {
        setTimeout(() => {
          void this.syncClipAnalytics({ fileNames: fns, includeLegacyPromoted: false, force: true });
        }, 9_000);
      }
    }
    return saved;
  }

  /**
   * Auto-clips a PR set across all assigned cameras using server motion-burst alignment while
   * filtering out rapid batch check-check-check timestamps (<20s apart).
   */
  async autoClipPr(
    s: LiftSession,
    se: SessionEx,
    set: LiftSet,
    cameras?: string | string[],
    force = false,
  ): Promise<VideoMeta[]> {
    if ((!force && !getSettings().gymCamAutoPr) || this.isSaving(set.id)) return [];
    if (!this.online && getSettings().gymCamEnabled) {
      await this.probe(1500);
    }
    if (!this.online) return [];
    const atMs = set.at ?? Date.now();
    const prevLocalAt = this.recentPrevSetAtMs(s, set.id, atMs, 20_000);
    const raw = normalizeCamList(cameras);
    const effCams = raw.length ? raw : [DEFAULT_FALLBACK_CAM];
    const gen = this.clipEpochFor(set.id);
    this.beginSaving(set.id, effCams[0], gen);
    try {
      const ex = lifts.exOrStub(se.exId);
      const res = await this.postJson<ClipApiResponse>('/api/clip/auto-pr', {
        sessionId: s.camSessionId ?? s.id,
        exId: se.exId,
        exName: ex.name,
        exType: ex.type,
        setId: set.id,
        setAtMs: atMs + this.clockOffsetMs,
        ...(prevLocalAt > 0 ? { prevSetAtMs: prevLocalAt + this.clockOffsetMs } : {}),
        ...(ex.type !== 'time' && set.r && set.r > 0 ? { loggedReps: set.r } : {}),
        camera: effCams[0],
        cameras: effCams,
        includeAudio: true,
      }, 90_000);
      if (this.clipEpochFor(set.id) !== gen || !this.isLiveSetDone(s, se, set)) {
        this.deleteReturnedClips(res);
        return [];
      }
      return await this.persistClipsFromRes(s, se, set, res);
    } finally {
      this.endSaving(set.id, gen);
    }
  }

  /**
   * Opt-in Track 3 auto-clip for working sets checked off without an armed recording.
   * Respects per-exercise TrackPolicy (`primary: 'none'` skips immediately) and batch-check suppression.
   */
  async autoClipRecent(
    s: LiftSession,
    se: SessionEx,
    set: LiftSet,
    cameras?: string | string[],
  ): Promise<VideoMeta[]> {
    this.lastAutoClipReason = null;
    if (
      !getSettings().gymCamAutoClipUnarmed
      || set.kind === 'w'
      || set.vids?.length
      || this.isArmed(set.id)
      || this.isSaving(set.id)
    ) {
      return [];
    }
    if (!this.online && getSettings().gymCamEnabled) {
      await this.probe(1500);
    }
    if (!this.online) return [];
    const ex = lifts.exOrStub(se.exId);
    const policy = resolveTrackPolicy(ex, lifts.row(se.exId));
    if (policy.primary === 'none') return [];

    const atMs = set.at ?? Date.now();
    for (const item of s.exs) {
      for (const st of item.sets) {
        if (st.id !== set.id && st.done && st.at != null && Math.abs(atMs - st.at) < 15_000) {
          return [];
        }
      }
    }
    const prevLocalAt = this.recentPrevSetAtMs(s, set.id, atMs, 15_000);
    const raw = normalizeCamList(cameras);
    const effCams = raw.length ? raw : [DEFAULT_FALLBACK_CAM];
    const gen = this.clipEpochFor(set.id);
    this.beginSaving(set.id, effCams[0], gen);
    try {
      const res = await this.postJson<ClipApiResponse>('/api/clip/auto-recent', {
        sessionId: s.camSessionId ?? s.id,
        exId: se.exId,
        exName: ex.name,
        equip: ex.equip,
        exType: ex.type,
        setId: set.id,
        setAtMs: atMs + this.clockOffsetMs,
        ...(prevLocalAt > 0 ? { prevSetAtMs: prevLocalAt + this.clockOffsetMs } : {}),
        ...(ex.type === 'time' && set.r ? { holdSec: set.r } : {}),
        ...(ex.type !== 'time' && set.r && set.r > 0 ? { loggedReps: set.r } : {}),
        camera: effCams[0],
        cameras: effCams,
        includeAudio: true,
        trackPolicy: policy,
      }, 240_000);
      if (this.clipEpochFor(set.id) !== gen || !this.isLiveSetDone(s, se, set)) {
        this.deleteReturnedClips(res);
        return [];
      }
      if (!res) {
        this.lastAutoClipReason = 'timeout';
        setTimeout(() => { void this.syncPendingAttachments(); }, 15_000);
        return [];
      }
      if (res.skipped) {
        this.lastAutoClipReason = res.reason || 'no_set_detected';
        return [];
      }
      return await this.persistClipsFromRes(s, se, set, res);
    } finally {
      this.endSaving(set.id, gen);
    }
  }

  async listBursts(
    sessionId: string,
    aroundMs?: number,
    opts?: { camera?: string; minDurSec?: number },
  ): Promise<GymCamBurst[]> {
    if (!this.online || typeof fetch === 'undefined' || typeof AbortController === 'undefined') return [];
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 15_000);
    try {
      const q = new URLSearchParams({ sessionId });
      if (aroundMs != null) q.set('aroundMs', String(Math.round(aroundMs)));
      if (opts?.camera) q.set('camera', opts.camera);
      if (opts?.minDurSec != null) q.set('minDurSec', String(opts.minDurSec));
      const res = await fetch(`${this.baseUrl()}/api/bursts?${q.toString()}`, { signal: ctrl.signal, cache: 'no-store' });
      if (!res.ok) return [];
      const data = (await res.json()) as { bursts?: GymCamBurst[] };
      return Array.isArray(data?.bursts) ? data.bursts : [];
    } catch {
      return [];
    } finally {
      clearTimeout(timer);
    }
  }

  async detectSmartSets(
    sessionId: string,
    opts?: {
      camera?: string;
      equip?: string;
      exId?: string;
      exName?: string;
      exType?: string;
      targetReps?: number | null;
      targetWeightLb?: number | null;
      aroundMs?: number;
      windowStartMs?: number;
      windowEndMs?: number;
      maxStartMs?: number | null;
      minDurSec?: number;
      claimedSpans?: Array<{ startMs: number; endMs: number }>;
      verifiedOnly?: boolean;
    },
  ): Promise<GymCamBurst[]> {
    if (!this.online || typeof fetch === 'undefined' || typeof AbortController === 'undefined') return [];
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 90_000);
    try {
      const body: Record<string, unknown> = {
        sessionId,
        verifiedOnly: opts?.verifiedOnly ?? true,
        ...(opts?.camera ? { camera: opts.camera } : {}),
        ...(opts?.equip ? { equip: opts.equip } : {}),
        ...(opts?.exId ? { exId: opts.exId } : {}),
        ...(opts?.exName ? { exName: opts.exName } : {}),
        ...(opts?.exType ? { exType: opts.exType } : {}),
        ...(opts?.targetReps != null ? { targetReps: opts.targetReps } : {}),
        ...(opts?.targetWeightLb != null ? { targetWeightLb: opts.targetWeightLb } : {}),
        ...(opts?.aroundMs != null ? { aroundMs: Math.round(opts.aroundMs) } : {}),
        ...(opts?.windowStartMs != null ? { windowStartMs: Math.round(opts.windowStartMs) } : {}),
        ...(opts?.windowEndMs != null ? { windowEndMs: Math.round(opts.windowEndMs) } : {}),
        ...(opts?.maxStartMs != null ? { maxStartMs: Math.round(opts.maxStartMs) } : {}),
        ...(opts?.minDurSec != null ? { minDurSec: opts.minDurSec } : {}),
        ...(opts?.claimedSpans?.length ? { claimedSpans: opts.claimedSpans } : {}),
      };
      const res = await fetch(`${this.baseUrl()}/api/sets/detect`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
        signal: ctrl.signal,
        cache: 'no-store',
      });
      if (!res.ok) return [];
      const data = (await res.json()) as { sets?: GymCamBurst[]; bursts?: GymCamBurst[] };
      const list = Array.isArray(data?.sets) ? data.sets : data?.bursts;
      return Array.isArray(list) ? list : [];
    } catch {
      return [];
    } finally {
      clearTimeout(timer);
    }
  }

  async identifySmartSets(
    sessionId: string,
    payload: {
      camera: string;
      candidates: Array<{ startMs: number; endMs: number; repCount?: number | null; posture?: string }>;
      workoutExercises: Array<{ exId: string; exName: string; equip?: string; workingSummary?: string }>;
      targetSet?: { exId: string; exName: string; reps?: number | null; weightLb?: number | null };
    },
  ): Promise<IdentifySmartSetsResponse> {
    if (!this.online || typeof fetch === 'undefined') {
      return { ok: false, error: 'OptiPlex offline', results: [] };
    }
    const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), 60_000) : null;
    try {
      const res = await fetch(`${this.baseUrl()}/api/sets/identify`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ sessionId, ...payload }),
        ...(ctrl ? { signal: ctrl.signal } : {}),
        cache: 'no-store',
      });
      const data = (await res.json().catch(() => null)) as Partial<IdentifySmartSetsResponse> | null;
      if (!data) return { ok: false, error: `HTTP ${res.status}`, results: [] };
      return {
        ok: !!data.ok,
        quotaPaused: !!data.quotaPaused,
        dailyCapHit: !!data.dailyCapHit,
        ...(data.error ? { error: String(data.error) } : {}),
        results: Array.isArray(data.results) ? data.results : [],
      };
    } catch (err) {
      return { ok: false, error: err instanceof Error ? err.message : 'Identify failed', results: [] };
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  tapeStreamUrl(
    sessionId: string,
    camera: string,
    startMs: number,
    opts?: { maxSec?: number; streamId?: string; audio?: boolean },
  ): string {
    const q = new URLSearchParams({
      sessionId,
      camera,
      source: 'all',
      startMs: String(Math.round(startMs)),
      maxSec: String(Math.max(15, Math.min(600, Math.round(opts?.maxSec ?? 90)))),
      audio: opts?.audio ? '1' : '0',
    });
    if (opts?.streamId) q.set('streamId', opts.streamId);
    return `${this.baseUrl()}/api/tape/stream.mp4?${q.toString()}`;
  }

  async stopTapeStream(streamId: string): Promise<void> {
    if (!this.online || !streamId) return;
    await this.postJson('/api/tape/stream/stop', { streamId }, 2500);
  }

  async getTapeTimelineResult(sessionId: string, camera: string): Promise<GymCamTimelineResult> {
    if (!this.online) {
      return { ok: false, reason: 'offline', error: 'OptiPlex offline — check home Wi-Fi or Tailscale' };
    }
    if (typeof fetch === 'undefined' || typeof AbortController === 'undefined') {
      return { ok: false, reason: 'network', error: 'Could not connect to OptiPlex' };
    }
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 12_000);
    try {
      const q = new URLSearchParams({ sessionId, camera });
      const res = await fetch(`${this.baseUrl()}/api/tape/timeline?${q.toString()}`, { signal: ctrl.signal, cache: 'no-store' });
      if (!res.ok) {
        let msg = '';
        try {
          const j = (await res.json()) as { error?: string };
          if (typeof j?.error === 'string') msg = j.error.trim();
        } catch {
          // ignore non-json error body
        }
        return { ok: false, reason: 'http', error: msg || `Server error (HTTP ${res.status})` };
      }
      return { ok: true, timeline: (await res.json()) as GymCamTimeline };
    } catch (err) {
      if ((err as { name?: string } | null)?.name === 'AbortError') {
        return { ok: false, reason: 'timeout', error: 'OptiPlex timed out loading timeline' };
      }
      return { ok: false, reason: 'network', error: 'Could not connect to OptiPlex' };
    } finally {
      clearTimeout(timer);
    }
  }

  async getTapeTimeline(sessionId: string, camera: string): Promise<GymCamTimeline | null> {
    const res = await this.getTapeTimelineResult(sessionId, camera);
    return res.ok ? res.timeline : null;
  }

  async fetchTapePack(
    sessionId: string,
    camera: string,
    startMs?: number,
    endMs?: number,
    count = 80,
    signal?: AbortSignal,
  ): Promise<GymCamTapeFrame[]> {
    if (!this.online || typeof fetch === 'undefined') return [];
    try {
      const q = new URLSearchParams({
        sessionId,
        camera,
        count: String(count),
        w: '280',
      });
      if (startMs != null) q.set('startMs', String(Math.round(startMs)));
      if (endMs != null) q.set('endMs', String(Math.round(endMs)));
      const res = await fetch(`${this.baseUrl()}/api/tape/pack?${q.toString()}`, { signal, cache: 'no-store' });
      if (!res.ok) return [];
      const data = (await res.json()) as { frames?: { tsMs?: number; jpg?: string }[] };
      const rawFrames = Array.isArray(data?.frames) ? data.frames : [];
      const out: GymCamTapeFrame[] = [];
      for (const item of rawFrames) {
        if (typeof item?.tsMs !== 'number' || typeof item?.jpg !== 'string' || !item.jpg) continue;
        const bin = atob(item.jpg);
        const bytes = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
        const blob = new Blob([bytes], { type: 'image/jpeg' });
        out.push({ tsMs: item.tsMs, url: URL.createObjectURL(blob) });
      }
      out.sort((a, b) => a.tsMs - b.tsMs);
      return out;
    } catch {
      return [];
    }
  }

  async fetchTapeFrameBlobUrl(
    sessionId: string,
    camera: string,
    tsMs: number,
    signal?: AbortSignal,
    width = 280,
  ): Promise<string | null> {
    if (!this.online || typeof fetch === 'undefined') return null;
    try {
      const q = new URLSearchParams({
        sessionId,
        camera,
        tsMs: String(Math.round(tsMs)),
        w: String(width),
      });
      const res = await fetch(`${this.baseUrl()}/api/tape/frame?${q.toString()}`, { signal });
      if (!res.ok) return null;
      const blob = await res.blob();
      return URL.createObjectURL(blob);
    } catch {
      return null;
    }
  }

  async saveBurstClip(
    target: GymCamTarget,
    burst: GymCamBurst,
    startDeltaSec = 0,
    endDeltaSec = 0,
    cameraOverride?: string,
    opts?: { includeAudio?: boolean },
  ): Promise<VideoMeta | null> {
    return this.saveWindowClip(
      target,
      cameraOverride || burst.camera,
      burst.startMs + startDeltaSec * 1000,
      burst.endMs + endDeltaSec * 1000,
      opts,
    );
  }

  async linkSavedClip(target: GymCamTarget, clip: GymCamSavedClip): Promise<VideoMeta | null> {
    if (!this.online || !clip.lanUrl) return null;
    return this.persistClipFromServer(target, {
      lanUrl: clip.lanUrl,
      fileName: clip.fileName,
      camera: clip.camera,
      startMs: clip.startMs,
      endMs: clip.endMs,
      durationSec: clip.durationSec,
      bytes: clip.bytes,
      hasAudio: clip.hasAudio,
      driveUrl: clip.driveUrl,
    });
  }

  async saveWindowClipResult(
    target: GymCamTarget,
    camera: string | string[],
    startMs: number,
    endMs: number,
    opts?: { includeAudio?: boolean },
  ): Promise<GymCamClipSaveResult> {
    if (!this.online) return { meta: null, error: 'OptiPlex offline — check home Wi-Fi or Tailscale' };
    const cams = (Array.isArray(camera) ? camera : [camera]).map((c) => c.trim()).filter(Boolean);
    const res = await this.postJsonResult<ClipApiResponse>('/api/clip', {
      sessionId: target.session.camSessionId ?? target.session.id,
      exId: target.se.exId,
      exName: lifts.exOrStub(target.se.exId).name,
      setId: target.set.id,
      startMs: Math.round(startMs),
      endMs: Math.round(endMs),
      ...(cams.length > 1 ? { cameras: cams } : cams[0] ? { camera: cams[0] } : {}),
      includeAudio: opts?.includeAudio ?? true,
    }, 120_000);
    if (!res.ok) return { meta: null, error: res.error };
    const rawClips = res.data?.clips?.length ? res.data.clips : (res.data?.lanUrl ? [res.data] : []);
    if (!rawClips.length) return { meta: null, error: res.data?.error || 'Could not cut clip from Gym Cam' };
    const metas: VideoMeta[] = [];
    for (const item of rawClips) {
      const m = await this.persistClipFromServer(target, item);
      if (m) metas.push(m);
    }
    return {
      meta: metas[0] ?? null,
      metas,
      ...(metas.length ? {} : { error: 'Could not save clip locally' }),
    };
  }

  async saveWindowClip(
    target: GymCamTarget,
    camera: string | string[],
    startMs: number,
    endMs: number,
    opts?: { includeAudio?: boolean },
  ): Promise<VideoMeta | null> {
    const res = await this.saveWindowClipResult(target, camera, startMs, endMs, opts);
    return res.meta;
  }

  async extendTapeClip(meta: VideoMeta, addBeforeSec: number, addAfterSec: number): Promise<VideoMeta | null> {
    this.lastExtendError = null;
    if (!this.online) {
      this.lastExtendError = 'OptiPlex not reachable';
      return null;
    }
    if (meta.legacyClipId) {
      const extRes = await this.postJsonResult<ClipApiResponse>(
        `/api/legacy/extend/${encodeURIComponent(meta.legacyClipId)}`,
        { addBeforeSec, addAfterSec },
        90_000,
      );
      if (!extRes.ok || !extRes.data?.ok || !extRes.data.lanUrl) {
        this.lastExtendError = !extRes.ok ? extRes.error : (extRes.data?.error || 'Could not extend raw clip');
        return null;
      }
      const res = extRes.data;
      const next: VideoMeta = {
        ...meta,
        lanUrl: this.resolveLanUrl(res.lanUrl),
        fileName: res.fileName || meta.fileName,
        camera: res.camera || meta.camera,
        bytes: res.bytes ?? meta.bytes,
        thumb: res.thumb || meta.thumb,
        durationSec: res.durationSec ?? meta.durationSec,
        ...(res.startMs != null ? { clipStartMs: res.startMs } : {}),
        ...(res.endMs != null ? { clipEndMs: res.endMs } : {}),
        ...(res.hasAudio !== undefined ? { hasAudio: !!res.hasAudio } : {}),
      };
      delete next.trimStartSec;
      delete next.trimEndSec;
      await lifts.saveVideoMeta(next);
      this.changed.emit();
      if (next.fileName) {
        setTimeout(() => {
          void this.syncClipAnalytics({ fileNames: [next.fileName!], includeLegacyPromoted: false, force: true });
        }, 4_000);
      }
      return next;
    }
    if (meta.clipStartMs == null || meta.clipEndMs == null) return null;
    const nextStartMs = Math.max(0, meta.clipStartMs - addBeforeSec * 1000);
    const nextEndMs = Math.max(nextStartMs + 2000, meta.clipEndMs + addAfterSec * 1000);
    const s = lifts.sessions.get(meta.sessionId);
    const res = await this.postJson<ClipApiResponse>('/api/clip', {
      sessionId: s?.camSessionId ?? meta.sessionId,
      exId: meta.exId,
      exName: meta.guest ? 'Guest Clip' : lifts.exOrStub(meta.exId).name,
      setId: meta.setId,
      startMs: nextStartMs,
      endMs: nextEndMs,
      includeAudio: meta.hasAudio !== false,
      ...(meta.camera ? { camera: meta.camera } : {}),
    }, 120_000);
    if (!res?.lanUrl) return null;
    const next: VideoMeta = {
      ...meta,
      lanUrl: this.resolveLanUrl(res.lanUrl),
      fileName: res.fileName || meta.fileName,
      camera: res.camera || meta.camera,
      bytes: res.bytes ?? meta.bytes,
      thumb: res.thumb || meta.thumb,
      durationSec: res.durationSec ?? meta.durationSec,
      clipStartMs: res.startMs ?? nextStartMs,
      clipEndMs: res.endMs ?? nextEndMs,
      ...(res.hasAudio !== undefined ? { hasAudio: !!res.hasAudio } : {}),
      ...(res.driveUrl ? { uri: res.driveUrl } : {}),
    };
    if (addBeforeSec !== 0) {
      if (next.trimStartSec != null) next.trimStartSec = Math.max(0, next.trimStartSec + addBeforeSec);
      if (next.trimEndSec != null) next.trimEndSec = Math.max(0.5, next.trimEndSec + addBeforeSec);
    }
    await lifts.saveVideoMeta(next);
    this.changed.emit();
    if (meta.fileName && res.fileName && res.fileName !== meta.fileName) {
      void this.deleteClip(meta);
    }
    return next;
  }

  async trimClip(meta: VideoMeta, startSec: number, endSec: number): Promise<VideoMeta | null> {
    if (!this.online || meta.source !== 'gymcam' || (!meta.lanUrl && !meta.fileName)) return null;
    const res = await this.postJson<ClipApiResponse>('/api/clip/trim', {
      lanUrl: meta.lanUrl ?? '',
      fileName: meta.fileName ?? '',
      startSec,
      endSec,
    }, 120_000);
    if (!res?.ok) return null;
    const next: VideoMeta = {
      ...meta,
      ...(res.lanUrl ? { lanUrl: this.resolveLanUrl(res.lanUrl) } : {}),
      ...(res.fileName ? { fileName: res.fileName } : {}),
      bytes: res.bytes ?? meta.bytes,
      thumb: res.thumb || meta.thumb,
      durationSec: res.durationSec ?? meta.durationSec,
      ...(res.startMs != null ? { clipStartMs: res.startMs } : {}),
      ...(res.endMs != null ? { clipEndMs: res.endMs } : {}),
      ...(res.hasAudio !== undefined ? { hasAudio: !!res.hasAudio } : {}),
      ...(res.driveUrl ? { uri: res.driveUrl } : {}),
    };
    delete next.trimStartSec;
    delete next.trimEndSec;
    await lifts.saveVideoMeta(next);
    this.changed.emit();
    return next;
  }

  async trimSetClips(
    primary: VideoMeta,
    siblings: readonly VideoMeta[],
    startSec: number,
    endSec: number,
  ): Promise<VideoMeta | null> {
    const others = siblings.filter((sib) => sib.id !== primary.id && sib.source === 'gymcam');
    const [trimmedPrimary, ...trimmedOthers] = await Promise.all([
      this.trimClip(primary, startSec, endSec),
      ...others.map((sib) => this.trimClip(sib, startSec, endSec)),
    ]);
    const trimmedNames = [trimmedPrimary, ...trimmedOthers]
      .map((c) => c?.fileName || '')
      .filter(Boolean);
    if (trimmedNames.length) {
      setTimeout(() => {
        void this.syncClipAnalytics({ fileNames: trimmedNames, includeLegacyPromoted: false, force: true });
      }, 7_000);
    }
    return trimmedPrimary;
  }

  async extendSetClips(
    primary: VideoMeta,
    siblings: readonly VideoMeta[],
    addBeforeSec: number,
    addAfterSec: number,
  ): Promise<VideoMeta | null> {
    const updatedPrimary = await this.extendTapeClip(primary, addBeforeSec, addAfterSec);
    if (!updatedPrimary) return null;
    for (const sib of siblings) {
      if (sib.id === primary.id || sib.source !== 'gymcam') continue;
      await this.extendTapeClip(sib, addBeforeSec, addAfterSec);
    }
    return updatedPrimary;
  }

  async autoTrimClip(
    meta: Pick<VideoMeta, 'lanUrl' | 'fileName' | 'camera' | 'source'>,
    opts?: { equip?: string; exName?: string },
  ): Promise<{
    ok: boolean;
    trimmed: boolean;
    startSec: number;
    endSec: number;
    durationSec: number;
    method?: string;
    repCount?: number | null;
  } | null> {
    if (!this.online || meta.source !== 'gymcam' || (!meta.lanUrl && !meta.fileName)) return null;
    const res = await this.postJson<{
      ok?: boolean;
      trimmed?: boolean;
      startSec?: number;
      endSec?: number;
      durationSec?: number;
      method?: string;
      repCount?: number | null;
    }>(
      '/api/clip/auto-trim',
      {
        lanUrl: meta.lanUrl ?? '',
        fileName: meta.fileName ?? '',
        camera: meta.camera ?? '',
        equip: opts?.equip ?? '',
        exName: opts?.exName ?? '',
      },
      35_000,
    );
    if (!res?.ok || typeof res.startSec !== 'number' || typeof res.endSec !== 'number') return null;
    return {
      ok: true,
      trimmed: !!res.trimmed,
      startSec: res.startSec,
      endSec: res.endSec,
      durationSec: Number(res.durationSec) || 0,
      method: res.method,
      repCount: res.repCount ?? null,
    };
  }

  async suggestRepWindows(
    items: SuggestRepWindowsItemInput[],
    repCount = 3,
    signal?: AbortSignal,
  ): Promise<SuggestRepWindowsResult | null> {
    if (!this.online || !items.length || typeof fetch === 'undefined' || typeof AbortController === 'undefined') return null;
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 45_000);
    const onAbort = () => ctrl.abort();
    signal?.addEventListener('abort', onAbort, { once: true });
    try {
      const resp = await fetch(`${this.baseUrl()}/api/clips/suggest_rep_windows`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ repCount, items }),
        signal: ctrl.signal,
      });
      const json = (await resp.json().catch(() => null)) as SuggestRepWindowsResult | null;
      if (!resp.ok || !json?.ok) return json || { ok: false, error: `HTTP ${resp.status}` };
      return json;
    } catch (err) {
      if ((err as Error).name === 'AbortError') return null;
      return { ok: false, error: (err as Error).message || 'Could not analyze clips' };
    } finally {
      clearTimeout(timer);
      signal?.removeEventListener('abort', onAbort);
    }
  }

  async deleteClip(meta: Pick<VideoMeta, 'lanUrl' | 'fileName' | 'source'>): Promise<boolean> {
    if (!this.online || meta.source !== 'gymcam' || (!meta.lanUrl && !meta.fileName)) return false;
    const res = await this.postJson<{ ok?: boolean }>('/api/clip/delete', {
      lanUrl: meta.lanUrl ?? '',
      fileName: meta.fileName ?? '',
    }, 8000);
    return !!res?.ok;
  }

  async switchClipCamera(meta: VideoMeta, nextCamera: string): Promise<VideoMeta | null> {
    const cam = nextCamera.trim();
    if (!this.online || !cam || meta.clipStartMs == null || meta.clipEndMs == null) return null;
    const s = lifts.sessions.get(meta.sessionId);
    const res = await this.postJson<ClipApiResponse>('/api/clip', {
      sessionId: s?.camSessionId ?? meta.sessionId,
      exId: meta.exId,
      exName: meta.guest ? 'Guest Clip' : lifts.exOrStub(meta.exId).name,
      setId: meta.setId,
      startMs: meta.clipStartMs,
      endMs: meta.clipEndMs,
      camera: cam,
      includeAudio: meta.hasAudio !== false,
    }, 45_000);
    if (!res?.lanUrl) return null;
    const next: VideoMeta = {
      ...meta,
      lanUrl: this.resolveLanUrl(res.lanUrl),
      fileName: res.fileName || meta.fileName,
      camera: res.camera || cam,
      thumb: res.thumb || meta.thumb,
      bytes: res.bytes ?? meta.bytes,
      durationSec: res.durationSec ?? meta.durationSec,
      ...(res.hasAudio !== undefined ? { hasAudio: !!res.hasAudio } : {}),
      ...(res.driveUrl ? { uri: res.driveUrl } : {}),
    };
    await lifts.saveVideoMeta(next);
    this.changed.emit();
    if (meta.fileName && res.fileName && res.fileName !== meta.fileName) {
      void this.deleteClip(meta);
    }
    return next;
  }

  roomAudioUrl(startMs: number, endMs: number): string {
    return `${this.baseUrl()}/api/audio/clip?startMs=${Math.round(startMs)}&endMs=${Math.round(endMs)}`;
  }

  async checkRoomAudio(startMs: number, endMs: number): Promise<boolean> {
    if (!this.online || typeof fetch === 'undefined' || typeof AbortController === 'undefined') return false;
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 3500);
    try {
      const q = new URLSearchParams({
        startMs: String(Math.round(startMs)),
        endMs: String(Math.round(endMs)),
      });
      const res = await fetch(`${this.baseUrl()}/api/audio/availability?${q.toString()}`, {
        signal: ctrl.signal,
        cache: 'no-store',
      });
      if (!res.ok) return false;
      const data = (await res.json()) as { available?: boolean; retentionDays?: number };
      if (typeof data.retentionDays === 'number' && Number.isFinite(data.retentionDays) && data.retentionDays >= 1) {
        this.retentionDays = Math.round(data.retentionDays);
      }
      return !!data.available;
    } catch {
      return false;
    } finally {
      clearTimeout(timer);
    }
  }

  async getTapeMediaInfo(
    sessionId: string,
    startMs: number,
    endMs: number,
  ): Promise<{ cameras: string[]; audioAvailable: boolean } | null> {
    if (!this.online || typeof fetch === 'undefined' || typeof AbortController === 'undefined') return null;
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 3500);
    try {
      const q = new URLSearchParams({
        sessionId,
        startMs: String(Math.round(startMs)),
        endMs: String(Math.round(endMs)),
      });
      const res = await fetch(`${this.baseUrl()}/api/tape/angles?${q.toString()}`, {
        signal: ctrl.signal,
        cache: 'no-store',
      });
      if (!res.ok) return null;
      const data = (await res.json()) as { retentionDays?: number; cameras?: string[]; audioAvailable?: boolean };
      if (typeof data.retentionDays === 'number' && Number.isFinite(data.retentionDays) && data.retentionDays >= 1) {
        this.retentionDays = Math.round(data.retentionDays);
      }
      return {
        cameras: Array.isArray(data.cameras) ? data.cameras : [],
        audioAvailable: !!data.audioAvailable,
      };
    } catch {
      return null;
    } finally {
      clearTimeout(timer);
    }
  }

  async getTapeAngles(sessionId: string, startMs: number, endMs: number): Promise<string[] | null> {
    const info = await this.getTapeMediaInfo(sessionId, startMs, endMs);
    return info ? info.cameras : null;
  }

  async setClipAudio(meta: VideoMeta, includeAudio: boolean): Promise<VideoMeta | null> {
    if (!this.online || meta.source !== 'gymcam' || (!meta.lanUrl && !meta.fileName)) return null;
    const res = await this.postJson<ClipApiResponse>(
      '/api/clip/audio',
      {
        lanUrl: meta.lanUrl ?? '',
        fileName: meta.fileName ?? '',
        ...(meta.clipStartMs != null ? { startMs: meta.clipStartMs } : {}),
        ...(meta.clipEndMs != null ? { endMs: meta.clipEndMs } : {}),
        includeAudio,
      },
      45_000,
    );
    if (!res?.ok) return null;
    const next: VideoMeta = {
      ...meta,
      ...(res.lanUrl ? { lanUrl: this.resolveLanUrl(res.lanUrl) } : {}),
      ...(res.fileName ? { fileName: res.fileName } : {}),
      bytes: res.bytes ?? meta.bytes,
      hasAudio: !!res.hasAudio,
      ...(res.driveUrl ? { uri: res.driveUrl } : {}),
    };
    await lifts.saveVideoMeta(next);
    this.changed.emit();
    return next;
  }

  async previewClipCamera(meta: VideoMeta, nextCamera: string): Promise<GymCamPreviewResult | null> {
    const cam = nextCamera.trim();
    if (!this.online || !cam || meta.clipStartMs == null || meta.clipEndMs == null) return null;
    const s = lifts.sessions.get(meta.sessionId);
    const res = await this.postJson<ClipApiResponse & { cached?: boolean }>(
      '/api/tape/preview',
      {
        sessionId: s?.camSessionId ?? meta.sessionId,
        startMs: meta.clipStartMs,
        endMs: meta.clipEndMs,
        camera: cam,
      },
      45_000,
    );
    const lanUrl = this.resolveLanUrl(res?.lanUrl);
    if (!res?.ok || !lanUrl) return null;
    return {
      lanUrl,
      fileName: res.fileName || '',
      camera: res.camera || cam,
      durationSec: res.durationSec ?? meta.durationSec ?? 0,
      startMs: res.startMs ?? meta.clipStartMs,
      endMs: res.endMs ?? meta.clipEndMs,
      bytes: res.bytes ?? 0,
      ...(res.cached !== undefined ? { cached: res.cached } : {}),
    };
  }

  async saveAdditionalAngle(target: GymCamTarget, meta: VideoMeta, nextCamera: string): Promise<VideoMeta | null> {
    const cam = nextCamera.trim();
    if (!this.online || !cam || meta.clipStartMs == null || meta.clipEndMs == null) return null;
    const saved = await this.saveWindowClip(target, cam, meta.clipStartMs, meta.clipEndMs, {
      includeAudio: meta.hasAudio !== false,
    });
    if (saved && (meta.trimStartSec != null || meta.trimEndSec != null)) {
      if (meta.trimStartSec != null) saved.trimStartSec = meta.trimStartSec;
      if (meta.trimEndSec != null) saved.trimEndSec = meta.trimEndSec;
      await lifts.saveVideoMeta(saved);
    }
    return saved;
  }

  async createSharePage(req: CreateSharePageRequest): Promise<CreateSharePageResult | null> {
    if (!this.online || !req.items.length || typeof fetch === 'undefined' || typeof AbortController === 'undefined') return null;
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 240_000);
    try {
      const resp = await fetch(`${this.baseUrl()}/api/shares/create`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(req),
        signal: ctrl.signal,
      });
      const res = (await resp.json().catch(() => null)) as CreateSharePageResult | null;
      if (!res) return { ok: false, slug: '', title: req.title, includeAudio: req.includeAudio, clipCount: 0, totalBytes: 0, totalMb: 0, totalDurSec: 0, shareUrl: '', error: `HTTP ${resp.status}` };
      const resolvedUrl = res.shareUrl ? (this.resolveLanUrl(res.shareUrl) || res.shareUrl) : '';
      return { ...res, shareUrl: resolvedUrl };
    } catch (err) {
      return { ok: false, slug: '', title: req.title, includeAudio: req.includeAudio, clipCount: 0, totalBytes: 0, totalMb: 0, totalDurSec: 0, shareUrl: '', error: (err as Error).message || 'Network error' };
    } finally {
      clearTimeout(timer);
    }
  }

  async startShareJob(
    req: CreateSharePageRequest,
  ): Promise<{ ok: boolean; jobId?: string; status?: ShareJobStatus; fallbackResult?: CreateSharePageResult; error?: string }> {
    if (!this.online || !req.items.length || typeof fetch === 'undefined' || typeof AbortController === 'undefined') {
      return { ok: false, error: !this.online ? 'OptiPlex not reachable' : 'No clips selected' };
    }
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 15_000);
    try {
      const startResp = await fetch(`${this.baseUrl()}/api/shares/start`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(req),
        signal: ctrl.signal,
      });
      const startJson = (await startResp.json().catch(() => null)) as ShareJobStatus | null;
      if (startResp.status === 404) {
        const fb = await this.createSharePage(req);
        if (fb) return { ok: fb.ok, fallbackResult: fb, error: fb.error };
        return { ok: false, error: 'Share endpoint unavailable on OptiPlex' };
      }
      if (!startResp.ok || !startJson?.jobId) {
        return { ok: false, error: startJson?.error || `Share start failed (HTTP ${startResp.status})` };
      }
      return { ok: true, jobId: startJson.jobId, status: startJson };
    } catch (err) {
      return { ok: false, error: (err as Error).message || 'Could not reach OptiPlex' };
    } finally {
      clearTimeout(timer);
    }
  }

  async pollShareJob(
    jobId: string,
  ): Promise<{ ok: boolean; status?: ShareJobStatus; lost?: boolean; httpStatus?: number; error?: string }> {
    if (!jobId || typeof fetch === 'undefined' || typeof AbortController === 'undefined') {
      return { ok: false, error: 'Unavailable' };
    }
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 8_000);
    try {
      const jr = await fetch(`${this.baseUrl()}/api/shares/job/${encodeURIComponent(jobId)}`, {
        cache: 'no-store',
        signal: ctrl.signal,
      });
      const jData = (await jr.json().catch(() => null)) as ShareJobStatus | null;
      if (!jr.ok || !jData) {
        if (jr.status === 404) {
          return { ok: false, lost: true, httpStatus: 404, error: 'Share job lost (OptiPlex restarted mid-build)' };
        }
        return { ok: false, httpStatus: jr.status, error: jData?.error || `Poll failed (HTTP ${jr.status})` };
      }
      if (jData.status === 'done' && jData.result) {
        const res = jData.result;
        const resolvedUrl = res.shareUrl ? (this.resolveLanUrl(res.shareUrl) || res.shareUrl) : '';
        return { ok: true, status: { ...jData, result: { ...res, shareUrl: resolvedUrl } } };
      }
      return { ok: true, status: jData };
    } catch (err) {
      return { ok: false, error: (err as Error).message || 'Network poll failure' };
    } finally {
      clearTimeout(timer);
    }
  }

  async createSharePageWithProgress(
    req: CreateSharePageRequest,
    onProgress?: (st: ShareJobStatus) => void,
    pollMs = 300,
  ): Promise<CreateSharePageResult | null> {
    if (!this.online || !req.items.length || typeof fetch === 'undefined' || typeof AbortController === 'undefined') return null;
    const emptyErr = (msg: string): CreateSharePageResult => ({
      ok: false,
      slug: '',
      title: req.title,
      includeAudio: req.includeAudio,
      clipCount: 0,
      totalBytes: 0,
      totalMb: 0,
      totalDurSec: 0,
      shareUrl: '',
      error: msg,
    });
    const started = await this.startShareJob(req);
    if (started.fallbackResult) return started.fallbackResult;
    if (!started.ok || !started.jobId) {
      return emptyErr(started.error || 'Share start failed');
    }
    if (started.status) onProgress?.(started.status);
    const jobId = started.jobId;
    const deadline = Date.now() + 240_000;
    let pollMisses = 0;

    while (Date.now() < deadline) {
      await new Promise((r) => setTimeout(r, Math.max(1, pollMs)));
      const polled = await this.pollShareJob(jobId);
      if (!polled.ok || !polled.status) {
        if (polled.lost) return emptyErr(polled.error || 'Share job lost (OptiPlex restarted mid-build)');
        pollMisses++;
        if (pollMisses >= (polled.httpStatus ? 8 : 10)) {
          return emptyErr(polled.error || 'Lost connection to OptiPlex while building share');
        }
        continue;
      }
      pollMisses = 0;
      const jData = polled.status;
      onProgress?.(jData);
      if (jData.status === 'done' && jData.result) {
        return jData.result;
      }
      if (jData.status === 'error') {
        return emptyErr(jData.error || jData.stage || 'Share build failed on OptiPlex');
      }
    }
    return emptyErr('Share build timed out on OptiPlex');
  }
}

export const gymCam = new GymCamController();
