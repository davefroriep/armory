import { App } from '@capacitor/app';
import { Capacitor, registerPlugin, type PluginListenerHandle } from '@capacitor/core';

export interface PickedNativeVideo {
  picked?: boolean;
  error?: string;
  uri?: string;
  fileName?: string;
  bytes?: number;
  fileMs?: number;
  mime?: string;
  durationSec?: number;
  thumb?: string;
}

export interface DeviceVideoEntry {
  uri: string;
  fileName: string;
  bytes: number;
  fileMs: number;
  durationSec: number;
  mime: string;
  bucket?: string;
  thumb: string;
}

export interface DeviceVideoListResult {
  granted: boolean;
  hasMore?: boolean;
  videos: DeviceVideoEntry[];
  error?: string;
}

export interface NativeRestEvent {
  action: 'fired' | 'adjust' | 'clear';
  remainingMs: number;
  totalSec: number;
}

export interface NativeCardioEvent {
  action: 'transition' | 'complete' | 'preramp';
  segIndex: number;
  watts: number;
  background: boolean;
}

export interface NativeAppVisibilityEvent {
  visible: boolean;
}

export interface NativeBleSilenceEvent {
  deviceId?: string;
  kind?: 'hr' | 'bike' | 'airbike' | 'spin' | 'treadmill' | 'all' | string;
  silentMs?: number;
}

export interface NativeHrSample {
  at: number;
  hr: number;
}

export interface NativeBikeBucket {
  secMs: number;
  dev: 'airbike' | 'spin' | 'treadmill';
  w: number;
  cad: number;
  spd: number;
  inc: number;
  dist: number;
  kcal: number;
}

export interface NativeTelemetryBatch {
  hr: NativeHrSample[];
  bike: NativeBikeBucket[];
}

export interface NativeBackupWriteResult {
  saved: boolean;
  path?: string;
  error?: string;
}

export interface NativeBackupPickResult {
  picked: boolean;
  fileName?: string;
  content?: string;
  error?: string;
}

export interface NativeVoiceStatus {
  listening: boolean;
  granted: boolean;
  available: boolean;
  onDevice?: boolean;
  error?: string;
}

export interface NativeVoiceEvent {
  transcript: string;
  candidates?: string[];
  isFinal: boolean;
  source: 'mic' | 'lan' | 'room';
  state: string;
  wakeWord?: string;
  error?: string;
}

export interface AppUpdateCheckResult {
  ok: boolean;
  currentTag: string;
  currentBuild: number;
  latestTag?: string;
  latestBuild?: number;
  updateAvailable: boolean;
  apkUrl?: string;
  canInstall: boolean;
  cachedPath?: string;
  justInstalledTag?: string;
  justInstalledFromTag?: string;
  error?: string;
}

export interface AppUpdateDownloadResult {
  ok: boolean;
  path?: string;
  bytes?: number;
  tag?: string;
  error?: string;
}

export interface AppUpdateInstallResult {
  started: boolean;
  needsPermission?: boolean;
  mode?: 'session' | 'view';
  error?: string;
}

export interface AppUpdateProgressEvent {
  phase: 'downloading';
  tag: string;
  bytesRead: number;
  totalBytes: number;
  pct: number;
}

export interface AppUpdateStateEvent {
  state: 'confirm' | 'installed' | 'cancelled' | 'error';
  tag?: string;
  error?: string;
}

export interface AppWhatsNewEvent {
  tag: string;
  fromTag?: string;
}

export interface PendingWhatsNewResult {
  open: boolean;
  tag?: string;
  fromTag?: string;
}

export interface NativeNetworkInfo {
  onWifi: boolean;
  onCellular: boolean;
  onVpn: boolean;
  ipv4s: string[];
}

export interface NativeRoomSseEvent {
  connected: boolean;
  frameJson?: string;
  error?: string;
}

export interface NativeHttpJsonResult {
  ok: boolean;
  status: number;
  body: string;
  error?: string;
}

interface WorkoutServicePlugin {
  start(o: { title: string; text: string; startMs?: number; wavBase64?: string }): Promise<void>;
  update(o: { title: string; text: string; startMs?: number }): Promise<void>;
  stop(): Promise<void>;
  setRest(o: { remainingMs: number; totalSec: number; label: string; sound: boolean; volume: number; wavBase64?: string }): Promise<void>;
  clearRest(): Promise<void>;
  setCardio(o: { scheduleJson: string; wavBase64?: string; downWavBase64?: string; endWavBase64?: string; warnWavBase64?: string }): Promise<void>;
  clearCardio(): Promise<void>;
  attachTelemetryTap(): Promise<void>;
  getNativeTelemetry(o: { sinceMs: number }): Promise<{
    hr?: [number, number][];
    bike?: [number, string, number, number, number, number, number, number][];
  }>;
  canOverlay(): Promise<{ granted: boolean }>;
  requestOverlayPermission(): Promise<void>;
  openAppSettings(): Promise<void>;
  addListener(event: 'restSync', cb: (ev: NativeRestEvent) => void): Promise<PluginListenerHandle>;
  addListener(event: 'cardioSync', cb: (ev: NativeCardioEvent) => void): Promise<PluginListenerHandle>;
  addListener(event: 'appVisibilityChanged', cb: (ev: NativeAppVisibilityEvent) => void): Promise<PluginListenerHandle>;
  addListener(event: 'bleSilenceDetected', cb: (ev: NativeBleSilenceEvent) => void): Promise<PluginListenerHandle>;
  addListener(event: 'voiceResult', cb: (ev: NativeVoiceEvent) => void): Promise<PluginListenerHandle>;
  addListener(event: 'roomSse', cb: (ev: NativeRoomSseEvent) => void): Promise<PluginListenerHandle>;
  addListener(event: 'relayTick', cb: () => void): Promise<PluginListenerHandle>;
  addListener(event: 'appUpdateProgress', cb: (ev: AppUpdateProgressEvent) => void): Promise<PluginListenerHandle>;
  addListener(event: 'appUpdateState', cb: (ev: AppUpdateStateEvent) => void): Promise<PluginListenerHandle>;
  addListener(event: 'openWhatsNew', cb: (ev: AppWhatsNewEvent) => void): Promise<PluginListenerHandle>;
  getAppVisibility(): Promise<{ visible: boolean }>;
  setKeepScreenOn(o: { on: boolean }): Promise<void>;
  isBatteryOptimizationIgnored(): Promise<{ ignored: boolean }>;
  requestIgnoreBatteryOptimization(): Promise<void>;
  setMetronome(o: { play: boolean; bpm: number; volume: number }): Promise<void>;
  setVoiceListening(o: { enabled: boolean; biasPhrases: string[]; forceRestart?: boolean }): Promise<NativeVoiceStatus>;
  getVoiceStatus(): Promise<NativeVoiceStatus>;
  ensureVoicePermission(): Promise<{ granted: boolean }>;
  speakVoice(o: { text: string }): Promise<void>;
  setRoomVoiceStream(o: { enabled: boolean; baseUrl?: string; wakeWord?: string; afterId?: number; reconnect?: boolean }): Promise<void>;
  setWallboardRelayActive(o: { active: boolean; hrMax?: number }): Promise<void>;
  httpJson(o: { url: string; method?: 'GET' | 'POST'; bodyJson?: string; timeoutMs?: number }): Promise<NativeHttpJsonResult>;
  launchVideoCamera(): Promise<{ opened: boolean }>;
  recordVideo(): Promise<PickedNativeVideo>;
  listDeviceVideos(o: { limit?: number }): Promise<DeviceVideoListResult>;
  pickDcimVideo(): Promise<PickedNativeVideo>;
  openVideoUri(o: { uri: string }): Promise<{ opened: boolean }>;
  getPlayableVideoUrl(o: { uri: string; mime?: string }): Promise<{ url?: string; error?: string }>;
  exportVideo(o: {
    uri?: string;
    httpUrl?: string;
    base64?: string;
    fileName?: string;
    title?: string;
    startMs?: number;
    endMs?: number;
    stripAudio?: boolean;
    action: 'share' | 'save';
  }): Promise<{ ok: boolean; savedPath?: string; error?: string }>;
  playChime(o: { wavBase64?: string; volume: number }): Promise<void>;
  writeBackupFile(o: { fileName: string; content: string }): Promise<NativeBackupWriteResult>;
  pickBackupFile(): Promise<NativeBackupPickResult>;
  updateCalendarWidget(o: { payloadJson: string }): Promise<{ updated: boolean }>;
  checkAppUpdate(): Promise<AppUpdateCheckResult>;
  downloadAppUpdate(o: { apkUrl: string; tag: string; expectedBuild?: number }): Promise<AppUpdateDownloadResult>;
  installAppUpdate(o: { path: string; tag?: string }): Promise<AppUpdateInstallResult>;
  openInstallPermissionSettings(): Promise<void>;
  consumePendingWhatsNew(): Promise<PendingWhatsNewResult>;
  getNetworkInfo(): Promise<NativeNetworkInfo>;
  showShareNotification(o: { title: string; text: string; pct: number; done: boolean }): Promise<void>;
  clearShareNotification(): Promise<void>;
  forceClose(): Promise<void>;
}

export const isNative = (): boolean => Capacitor.isNativePlatform();

const plugin = isNative() ? registerPlugin<WorkoutServicePlugin>('WorkoutService') : null;

let nativeAppVisible = true;
let nativeVisWired = false;

function wireNativeAppVisibility(): void {
  if (nativeVisWired || !plugin) return;
  nativeVisWired = true;
  try {
    void plugin.addListener('appVisibilityChanged', (ev) => {
      if (typeof ev?.visible === 'boolean') nativeAppVisible = ev.visible;
    }).catch(() => {});
  } catch { /* ignore */ }
  try {
    void App.addListener('appStateChange', ({ isActive }) => {
      nativeAppVisible = !!isActive;
    }).catch(() => {});
  } catch { /* ignore */ }
  try {
    void plugin.getAppVisibility().then((res) => {
      if (typeof res?.visible === 'boolean') nativeAppVisible = res.visible;
    }).catch(() => {});
  } catch { /* ignore */ }
}

if (plugin) wireNativeAppVisibility();

/** Authoritative native app visibility (immune to ArmoryWebView keeping document.hidden=false while minimized). */
export function isNativeAppVisible(): boolean {
  if (!isNative()) return typeof document === 'undefined' ? true : !document.hidden;
  return nativeAppVisible;
}

/** Single foreground/background ownership check across native Android and web. */
export function isAppForeground(): boolean {
  return isNative() ? isNativeAppVisible() : (typeof document === 'undefined' || !document.hidden);
}

/** Subscribes to native Java BLE silence alerts (emitted by NativeTelemetryTap after 12s silence in background). */
export function onNativeBleSilence(cb: (ev: NativeBleSilenceEvent) => void): () => void {
  if (!plugin) return () => {};
  let handle: PluginListenerHandle | null = null;
  let dead = false;
  try {
    void plugin.addListener('bleSilenceDetected', cb).then((h) => {
      if (dead) void h.remove();
      else handle = h;
    }).catch(() => {});
  } catch { /* ignore */ }
  return () => {
    dead = true;
    if (handle) void handle.remove();
  };
}

/**
 * Android foreground service (custom plugin, android/.../WorkoutService*.java): keeps the process,
 * Bluetooth link, rest timer notification + overlay and chimes alive with the screen off or app minimized.
 * No-ops in the browser build.
 */
export const workoutService = {
  start: (title: string, text: string, startMs?: number, wavBase64?: string) =>
    plugin?.start({ title, text, ...(startMs ? { startMs } : {}), ...(wavBase64 ? { wavBase64 } : {}) }).catch((e) => console.warn('svc start', e)),
  update: (title: string, text: string, startMs?: number) =>
    plugin?.update({ title, text, ...(startMs ? { startMs } : {}) }).catch(() => {}),
  stop: () => plugin?.stop().catch(() => {}),
  setRest: (o: { remainingMs: number; totalSec: number; label: string; sound: boolean; volume: number; wavBase64?: string }) =>
    plugin?.setRest(o).catch(() => {}),
  clearRest: () => plugin?.clearRest().catch(() => {}),
  setCardio: (o: { scheduleJson: string; wavBase64?: string; downWavBase64?: string; endWavBase64?: string; warnWavBase64?: string }) =>
    plugin?.setCardio(o).catch(() => {}),
  clearCardio: () => plugin?.clearCardio().catch(() => {}),
};

export async function canShowRestOverlay(): Promise<boolean> {
  if (!plugin) return false;
  try { return (await plugin.canOverlay()).granted; } catch { return false; }
}

export async function requestRestOverlayPermission(): Promise<void> {
  if (!plugin) return;
  try { await plugin.requestOverlayPermission(); } catch { /* ignore */ }
}

export async function openAppInfoSettings(): Promise<void> {
  if (!plugin) return;
  try { await plugin.openAppSettings(); } catch { /* ignore */ }
}

export function onNativeRestSync(cb: (ev: NativeRestEvent) => void): () => void {
  if (!plugin) return () => {};
  let handle: PluginListenerHandle | null = null;
  let dead = false;
  void plugin.addListener('restSync', cb).then((h) => {
    if (dead) void h.remove();
    else handle = h;
  }).catch(() => {});
  return () => {
    dead = true;
    if (handle) void handle.remove();
  };
}

export function onNativeCardioSync(cb: (ev: NativeCardioEvent) => void): () => void {
  if (!plugin) return () => {};
  let handle: PluginListenerHandle | null = null;
  let dead = false;
  void plugin.addListener('cardioSync', cb).then((h) => {
    if (dead) void h.remove();
    else handle = h;
  }).catch(() => {});
  return () => {
    dead = true;
    if (handle) void handle.remove();
  };
}

export async function attachNativeTelemetryTap(): Promise<void> {
  if (!plugin) return;
  try { await plugin.attachTelemetryTap(); } catch { /* ignore */ }
}

export async function getNativeTelemetry(sinceMs: number, timeoutMs = 1000): Promise<NativeTelemetryBatch | null> {
  if (!plugin) return null;
  try {
    const raw = await Promise.race([
      plugin.getNativeTelemetry({ sinceMs }),
      new Promise<null>((resolve) => setTimeout(() => resolve(null), timeoutMs)),
    ]);
    if (!raw) return null;
    const hr: NativeHrSample[] = [];
    for (const entry of raw.hr ?? []) {
      if (Array.isArray(entry) && entry.length >= 2) {
        const at = Number(entry[0]);
        const val = Number(entry[1]);
        if (Number.isFinite(at) && Number.isFinite(val) && val > 0) hr.push({ at, hr: val });
      }
    }
    const bike: NativeBikeBucket[] = [];
    for (const entry of raw.bike ?? []) {
      if (Array.isArray(entry) && entry.length >= 8) {
        const devRaw = String(entry[1]);
        const dev = devRaw === 'spin' || devRaw === 'treadmill' ? devRaw : 'airbike';
        bike.push({
          secMs: Number(entry[0]) || 0,
          dev,
          w: Number(entry[2]) || 0,
          cad: Number(entry[3]) || 0,
          spd: Number(entry[4]) || 0,
          inc: Number(entry[5]) || 0,
          dist: Number(entry[6]) || 0,
          kcal: Number(entry[7]) || 0,
        });
      }
    }
    return { hr, bike };
  } catch {
    return null;
  }
}

export async function setKeepScreenOn(on: boolean): Promise<void> {
  if (!plugin) return;
  try { await plugin.setKeepScreenOn({ on }); } catch { /* ignore */ }
}

export async function isBatteryOptimizationIgnored(): Promise<boolean> {
  if (!plugin) return true;
  try { return (await plugin.isBatteryOptimizationIgnored()).ignored !== false; } catch { return true; }
}

export async function requestIgnoreBatteryOptimization(): Promise<void> {
  if (!plugin) return;
  try { await plugin.requestIgnoreBatteryOptimization(); } catch { /* ignore */ }
}

export async function setNativeMetronome(play: boolean, bpm: number, volume: number): Promise<void> {
  if (!plugin) return;
  try { await plugin.setMetronome({ play, bpm, volume }); } catch { /* ignore */ }
}

export async function launchNativeVideoCamera(): Promise<boolean> {
  if (!plugin) return false;
  try { return (await plugin.launchVideoCamera()).opened; } catch { return false; }
}

export async function recordNativeVideo(): Promise<PickedNativeVideo | null> {
  if (!plugin) return null;
  try { return await plugin.recordVideo(); } catch { return { picked: false, error: 'Camera launch failed' }; }
}

export async function listNativeDeviceVideos(limit = 48): Promise<DeviceVideoListResult | null> {
  if (!plugin) return null;
  try { return await plugin.listDeviceVideos({ limit }); } catch { return null; }
}

export async function pickNativeDcimVideo(): Promise<PickedNativeVideo | null> {
  if (!plugin) return null;
  try { return await plugin.pickDcimVideo(); } catch { return null; }
}

export async function openNativeVideoUri(uri: string): Promise<boolean> {
  if (!plugin || !uri) return false;
  try { return (await plugin.openVideoUri({ uri })).opened; } catch { return false; }
}

export async function getPlayableNativeVideoUrl(uri: string, mime?: string): Promise<string | null> {
  if (!plugin || !uri) return null;
  try {
    const res = await plugin.getPlayableVideoUrl({ uri, ...(mime ? { mime } : {}) });
    return res.url ?? null;
  } catch {
    return null;
  }
}

export async function exportNativeVideo(o: {
  uri?: string;
  httpUrl?: string;
  base64?: string;
  fileName?: string;
  title?: string;
  startMs?: number;
  endMs?: number;
  stripAudio?: boolean;
  action: 'share' | 'save';
}): Promise<{ ok: boolean; savedPath?: string; error?: string }> {
  if (!plugin) return { ok: false, error: 'not native' };
  try { return await plugin.exportVideo(o); } catch (e) { return { ok: false, error: (e as Error).message }; }
}

export async function updateNativeCalendarWidget(payloadJson: string): Promise<boolean> {
  if (!plugin || !payloadJson) return false;
  try { return (await plugin.updateCalendarWidget({ payloadJson })).updated; } catch { return false; }
}

/** Terminates any foreground workout service, removes the Android Recents task, and exits the process. */
export async function forceCloseApp(): Promise<void> {
  if (plugin) await plugin.forceClose();
}

export async function playNativeChime(wavBase64: string, volume: number): Promise<boolean> {
  if (!plugin || !wavBase64) return false;
  try { await plugin.playChime({ wavBase64, volume }); return true; } catch { return false; }
}

export async function writeNativeBackupFile(fileName: string, content: string): Promise<NativeBackupWriteResult> {
  if (!plugin) return { saved: false, error: 'not native' };
  try { return await plugin.writeBackupFile({ fileName, content }); } catch (e) { return { saved: false, error: (e as Error).message }; }
}

export async function pickNativeBackupFile(): Promise<NativeBackupPickResult> {
  if (!plugin) return { picked: false };
  try { return await plugin.pickBackupFile(); } catch (e) { return { picked: false, error: (e as Error).message }; }
}

export async function setNativeVoiceListening(enabled: boolean, biasPhrases: string[], forceRestart = false): Promise<NativeVoiceStatus> {
  if (!plugin) return { listening: false, granted: false, available: false, error: 'Android APK required' };
  try { return await plugin.setVoiceListening({ enabled, biasPhrases, forceRestart }); }
  catch (e) { return { listening: false, granted: false, available: false, error: (e as Error).message }; }
}

export async function getNativeVoiceStatus(): Promise<NativeVoiceStatus> {
  if (!plugin) return { listening: false, granted: false, available: false };
  try { return await plugin.getVoiceStatus(); }
  catch { return { listening: false, granted: false, available: false }; }
}

export async function ensureNativeVoicePermission(): Promise<boolean> {
  if (!plugin) return true;
  try { return (await plugin.ensureVoicePermission()).granted; }
  catch { return false; }
}

export function onNativeVoiceResult(cb: (ev: NativeVoiceEvent) => void): () => void {
  if (!plugin) return () => {};
  let handle: PluginListenerHandle | null = null;
  let dead = false;
  void plugin.addListener('voiceResult', cb).then((h) => {
    if (dead) void h.remove();
    else handle = h;
  }).catch(() => {});
  return () => {
    dead = true;
    if (handle) void handle.remove();
  };
}

export async function speakNativeVoice(text: string): Promise<void> {
  const clean = text.trim();
  if (!clean) return;
  if (plugin) {
    try { await plugin.speakVoice({ text: clean }); } catch { /* ignore */ }
    return;
  }
  if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
    try {
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(clean);
      u.rate = 1.1;
      window.speechSynthesis.speak(u);
    } catch { /* ignore */ }
  }
}

export async function checkNativeAppUpdate(): Promise<AppUpdateCheckResult | null> {
  if (!plugin) return null;
  try { return await plugin.checkAppUpdate(); }
  catch (e) { return { ok: false, currentTag: '', currentBuild: 0, updateAvailable: false, canInstall: false, error: (e as Error).message }; }
}

export async function downloadNativeAppUpdate(o: { apkUrl: string; tag: string; expectedBuild?: number }): Promise<AppUpdateDownloadResult> {
  if (!plugin) return { ok: false, error: 'Android APK required' };
  try { return await plugin.downloadAppUpdate(o); }
  catch (e) { return { ok: false, error: (e as Error).message }; }
}

export async function installNativeAppUpdate(o: { path: string; tag?: string }): Promise<AppUpdateInstallResult> {
  if (!plugin) return { started: false, error: 'Android APK required' };
  try { return await plugin.installAppUpdate(o); }
  catch (e) { return { started: false, error: (e as Error).message }; }
}

export async function openNativeInstallPermissionSettings(): Promise<void> {
  if (!plugin) return;
  try { await plugin.openInstallPermissionSettings(); } catch { /* ignore */ }
}

export async function consumeNativePendingWhatsNew(): Promise<PendingWhatsNewResult> {
  if (!plugin) return { open: false };
  try { return await plugin.consumePendingWhatsNew(); }
  catch { return { open: false }; }
}

export function onNativeOpenWhatsNew(cb: (ev: AppWhatsNewEvent) => void): () => void {
  if (!plugin) return () => {};
  let handle: PluginListenerHandle | null = null;
  let dead = false;
  void plugin.addListener('openWhatsNew', cb).then((h) => {
    if (dead) void h.remove();
    else handle = h;
  }).catch(() => {});
  return () => {
    dead = true;
    if (handle) void handle.remove();
  };
}

export function onNativeAppUpdateProgress(cb: (ev: AppUpdateProgressEvent) => void): () => void {
  if (!plugin) return () => {};
  let handle: PluginListenerHandle | null = null;
  let dead = false;
  void plugin.addListener('appUpdateProgress', cb).then((h) => {
    if (dead) void h.remove();
    else handle = h;
  }).catch(() => {});
  return () => {
    dead = true;
    if (handle) void handle.remove();
  };
}

export async function getNativeNetworkInfo(): Promise<NativeNetworkInfo | null> {
  if (!plugin) return null;
  try { return await plugin.getNetworkInfo(); }
  catch { return null; }
}

export async function setNativeRoomVoiceStream(o: {
  enabled: boolean;
  baseUrl?: string;
  wakeWord?: string;
  afterId?: number;
  reconnect?: boolean;
}): Promise<void> {
  if (!plugin) return;
  try { await plugin.setRoomVoiceStream(o); } catch { /* ignore */ }
}

export function onNativeRoomSse(cb: (ev: NativeRoomSseEvent) => void): () => void {
  if (!plugin) return () => {};
  let handle: PluginListenerHandle | null = null;
  let dead = false;
  void plugin.addListener('roomSse', cb).then((h) => {
    if (dead) void h.remove();
    else handle = h;
  }).catch(() => {});
  return () => {
    dead = true;
    if (handle) void handle.remove();
  };
}

export async function setNativeWallboardRelayActive(active: boolean, hrMax?: number): Promise<void> {
  if (!plugin) return;
  try { await plugin.setWallboardRelayActive({ active, ...(hrMax ? { hrMax } : {}) }); } catch { /* ignore */ }
}

export function onNativeRelayTick(cb: () => void): () => void {
  if (!plugin) return () => {};
  let handle: PluginListenerHandle | null = null;
  let dead = false;
  void plugin.addListener('relayTick', cb).then((h) => {
    if (dead) void h.remove();
    else handle = h;
  }).catch(() => {});
  return () => {
    dead = true;
    if (handle) void handle.remove();
  };
}

export async function nativeHttpJson(o: {
  url: string;
  method?: 'GET' | 'POST';
  bodyJson?: string;
  timeoutMs?: number;
}): Promise<NativeHttpJsonResult | null> {
  if (!plugin) return null;
  try { return await plugin.httpJson(o); }
  catch (e) { return { ok: false, status: 0, body: '', error: (e as Error).message }; }
}

export function onNativeAppUpdateState(cb: (ev: AppUpdateStateEvent) => void): () => void {
  if (!plugin) return () => {};
  let handle: PluginListenerHandle | null = null;
  let dead = false;
  void plugin.addListener('appUpdateState', cb).then((h) => {
    if (dead) void h.remove();
    else handle = h;
  }).catch(() => {});
  return () => {
    dead = true;
    if (handle) void handle.remove();
  };
}

export async function showNativeShareNotification(o: {
  title: string;
  text: string;
  pct: number;
  done: boolean;
}): Promise<void> {
  if (!plugin) return;
  try { await plugin.showShareNotification(o); } catch { /* ignore */ }
}

export async function clearNativeShareNotification(): Promise<void> {
  if (!plugin) return;
  try { await plugin.clearShareNotification(); } catch { /* ignore */ }
}
