import { Emitter } from '../emitter';
import { detectAndRecordAppUpgrade, normalizeReleaseTag } from '../domain/changelog';
import { isSessionStarted } from '../lifts/logic';
import { lifts } from '../lifts/store';
import { REV } from '../rev';
import { getSettings } from '../store/settings';
import { esc } from '../ui/dom';
import { openSheet, toast } from '../ui/lifts/kit';
import { openWhatsNewSheet } from '../ui/whatsNew';
import {
  checkNativeAppUpdate,
  consumeNativePendingWhatsNew,
  downloadNativeAppUpdate,
  installNativeAppUpdate,
  isNative,
  onNativeAppUpdateProgress,
  onNativeAppUpdateState,
  onNativeOpenWhatsNew,
  openNativeInstallPermissionSettings,
  type AppUpdateCheckResult,
  type AppUpdateDownloadResult,
  type AppUpdateInstallResult,
  type AppUpdateProgressEvent,
  type AppUpdateStateEvent,
  type AppWhatsNewEvent,
  type PendingWhatsNewResult,
} from './service';

export const LATEST_APK_FALLBACK_URL = 'https://github.com/davefroriep/armory/releases/latest/download/armory-fit.apk';

export type AppUpdatePhase =
  | 'idle'
  | 'checking'
  | 'up_to_date'
  | 'available'
  | 'downloading'
  | 'ready'
  | 'needs_permission'
  | 'installing'
  | 'confirm'
  | 'error';

export interface AppUpdateStatus {
  phase: AppUpdatePhase;
  currentTag: string;
  latestTag: string | null;
  pct: number;
  bytesRead: number;
  totalBytes: number;
  canInstall: boolean;
  cachedPath: string | null;
  apkUrl: string | null;
  lastCheckedMs: number | null;
  error: string | null;
}

export interface ParsedTag {
  major: number;
  build: number;
}

export function parseReleaseTag(raw?: string | null): ParsedTag | null {
  if (!raw) return null;
  const m = raw.trim().match(/v?(\d+)\.(\d+)/);
  if (!m) return null;
  const major = Number(m[1]);
  const build = Number(m[2]);
  if (!Number.isInteger(major) || !Number.isInteger(build)) return null;
  return { major, build };
}

export function isNewerRelease(remoteTag?: string | null, localTag?: string | null): boolean {
  const r = parseReleaseTag(remoteTag);
  const l = parseReleaseTag(localTag);
  if (!r || !l) return false;
  return r.major > l.major || (r.major === l.major && r.build > l.build);
}

export interface AppUpdaterDeps {
  isNative: () => boolean;
  autoEnabled: () => boolean;
  isWorkoutBusy: () => boolean;
  check: () => Promise<AppUpdateCheckResult | null>;
  download: (o: { apkUrl: string; tag: string; expectedBuild?: number }) => Promise<AppUpdateDownloadResult>;
  install: (o: { path: string; tag?: string }) => Promise<AppUpdateInstallResult>;
  openPermissionSettings: () => Promise<void>;
  onProgress: (cb: (ev: AppUpdateProgressEvent) => void) => () => void;
  onState: (cb: (ev: AppUpdateStateEvent) => void) => () => void;
  consumePendingWhatsNew?: () => Promise<PendingWhatsNewResult>;
  onOpenWhatsNew?: (cb: (ev: AppWhatsNewEvent) => void) => () => void;
  detectUpgrade?: (currentTag: string) => { fromTag: string; toTag: string } | null;
  openWhatsNew?: (opts: { tag?: string | null; fromTag?: string | null }) => void;
  toast: (msg: string, opts?: { action?: { label: string; onClick: () => void }; ms?: number }) => void;
  promptPermission: (tag: string) => Promise<boolean>;
  showErrorPrompt: (msg: string, apkUrl: string) => Promise<'retry' | 'cancel'>;
  renderBar: (st: AppUpdateStatus | null, onDismiss: () => void) => void;
  nowMs: () => number;
}

export interface AppUpdaterController {
  readonly changed: Emitter<AppUpdateStatus>;
  readonly status: AppUpdateStatus;
  init(): void;
  onAppResume(): Promise<void>;
  checkNow(opts?: { auto?: boolean; force?: boolean; silent?: boolean }): Promise<AppUpdateStatus>;
  installReady(): Promise<void>;
  openPermissionSettings(): Promise<void>;
  destroy(): void;
}

const RESUME_THROTTLE_MS = 30 * 60_000;
const STARTUP_DELAY_MS = 1_200;

function fmtMb(bytes: number): string {
  return `${(bytes / 1_048_576).toFixed(1)} MB`;
}

function defaultRenderBar(st: AppUpdateStatus | null, onDismiss: () => void): void {
  if (typeof document === 'undefined') return;
  const existing = document.getElementById('appUpdateBar');
  if (!st || (st.phase !== 'downloading' && st.phase !== 'installing' && st.phase !== 'confirm')) {
    existing?.remove();
    return;
  }

  let el = existing;
  if (!el) {
    el = document.createElement('div');
    el.id = 'appUpdateBar';
    el.className = 'upd-bar';
    el.innerHTML = `<div class="upd-row">
      <div class="upd-txt"><b></b><small></small></div>
      <button class="upd-x" type="button" aria-label="Dismiss update banner">×</button>
    </div>
    <div class="upd-track"><div class="upd-fill"></div></div>`;
    el.querySelector('.upd-x')?.addEventListener('click', onDismiss);
    document.body.appendChild(el);
  }

  const titleEl = el.querySelector<HTMLElement>('.upd-txt b')!;
  const subEl = el.querySelector<HTMLElement>('.upd-txt small')!;
  const fillEl = el.querySelector<HTMLElement>('.upd-fill')!;
  const tag = st.latestTag || '';

  if (st.phase === 'downloading') {
    titleEl.textContent = `Downloading Armory Fit ${tag}`;
    if (st.totalBytes > 0 && st.pct >= 0) {
      subEl.textContent = `${st.pct}% · ${fmtMb(st.bytesRead)} / ${fmtMb(st.totalBytes)}`;
      fillEl.classList.remove('indet');
      fillEl.style.width = `${Math.max(4, Math.min(100, st.pct))}%`;
    } else if (st.bytesRead > 0) {
      subEl.textContent = fmtMb(st.bytesRead);
      fillEl.classList.add('indet');
      fillEl.style.width = '38%';
    } else {
      subEl.textContent = 'Connecting to GitHub…';
      fillEl.classList.add('indet');
      fillEl.style.width = '28%';
    }
  } else if (st.phase === 'installing') {
    titleEl.textContent = `Installing Armory Fit ${tag}…`;
    subEl.textContent = 'Applying update package';
    fillEl.classList.add('indet');
    fillEl.style.width = '100%';
  } else {
    titleEl.textContent = `Tap Update to install ${tag}`;
    subEl.textContent = 'Confirm the Android installer prompt';
    fillEl.classList.remove('indet');
    fillEl.style.width = '100%';
  }
}

async function defaultPromptPermission(tag: string): Promise<boolean> {
  if (typeof document === 'undefined') return false;
  return new Promise((resolve) => {
    let allow = false;
    const sh = openSheet(
      `<h3 class="sh-title">Update Ready · ${esc(tag)}</h3>
      <p class="sh-text">One-time Android step: enable <b>Allow from this source</b> for Armory Fit. Future updates will download and install automatically.</p>
      <button class="btn primary big" type="button" data-upd-allow="1">Allow &amp; Install</button>
      <button class="btn big" type="button" data-upd-allow="0">Later</button>`,
      { onClose: () => resolve(allow) },
    );
    sh.body.addEventListener('click', (e) => {
      const btn = (e.target as HTMLElement).closest<HTMLElement>('[data-upd-allow]');
      if (!btn) return;
      allow = btn.dataset.updAllow === '1';
      sh.close();
    });
  });
}

async function defaultShowErrorPrompt(msg: string, apkUrl: string): Promise<'retry' | 'cancel'> {
  if (typeof document === 'undefined') return 'cancel';
  return new Promise((resolve) => {
    let choice: 'retry' | 'cancel' = 'cancel';
    const sh = openSheet(
      `<h3 class="sh-title">App Update Failed</h3>
      <p class="sh-text">${esc(msg)}</p>
      <button class="btn primary big" type="button" data-upd-err="retry">Retry update</button>
      <a class="btn big" href="${esc(apkUrl || LATEST_APK_FALLBACK_URL)}" target="_blank" rel="noopener">Open APK in Browser ↗</a>
      <button class="btn big" type="button" data-upd-err="cancel">Dismiss</button>`,
      { onClose: () => resolve(choice) },
    );
    sh.body.addEventListener('click', (e) => {
      const btn = (e.target as HTMLElement).closest<HTMLElement>('[data-upd-err]');
      if (!btn) return;
      choice = btn.dataset.updErr === 'retry' ? 'retry' : 'cancel';
      sh.close();
    });
  });
}

function isWorkoutActiveNow(): boolean {
  if (lifts.active && isSessionStarted(lifts.active)) return true;
  if (typeof location !== 'undefined') {
    const h = location.hash || '';
    if (h.startsWith('#/airbike/p/') || h.startsWith('#/spin/p/') || h.startsWith('#/strength/hr')) return true;
  }
  return false;
}

const defaultDeps: AppUpdaterDeps = {
  isNative,
  autoEnabled: () => getSettings().autoUpdateApk !== false,
  isWorkoutBusy: isWorkoutActiveNow,
  check: checkNativeAppUpdate,
  download: downloadNativeAppUpdate,
  install: installNativeAppUpdate,
  openPermissionSettings: openNativeInstallPermissionSettings,
  onProgress: onNativeAppUpdateProgress,
  onState: onNativeAppUpdateState,
  consumePendingWhatsNew: consumeNativePendingWhatsNew,
  onOpenWhatsNew: onNativeOpenWhatsNew,
  detectUpgrade: (currentTag) => detectAndRecordAppUpgrade(currentTag),
  openWhatsNew: (opts) => { openWhatsNewSheet(opts); },
  toast: (msg, opts) => toast(msg, opts),
  promptPermission: defaultPromptPermission,
  showErrorPrompt: defaultShowErrorPrompt,
  renderBar: defaultRenderBar,
  nowMs: () => Date.now(),
};

export function createAppUpdater(deps: AppUpdaterDeps = defaultDeps): AppUpdaterController {
  const changed = new Emitter<AppUpdateStatus>();
  let status: AppUpdateStatus = {
    phase: 'idle',
    currentTag: REV,
    latestTag: null,
    pct: 0,
    bytesRead: 0,
    totalBytes: 0,
    canInstall: true,
    cachedPath: null,
    apkUrl: null,
    lastCheckedMs: null,
    error: null,
  };

  let initialized = false;
  let inflight: Promise<AppUpdateStatus> | null = null;
  let startupTimer: ReturnType<typeof setTimeout> | null = null;
  let lastAutoCheckMs = 0;
  let dismissedTag: string | null = null;
  let barDismissed = false;
  let pendingPermissionInstall: { path: string; tag: string } | null = null;
  let offProgress: (() => void) | null = null;
  let offState: (() => void) | null = null;
  let offWhatsNew: (() => void) | null = null;
  let announcedInstalledTag: string | null = null;
  let knownFromTag: string | null = null;

  const showWhatsNew = (tag?: string | null, fromTag?: string | null) => {
    const norm = normalizeReleaseTag(tag) ?? status.currentTag;
    announcedInstalledTag = norm;
    const opener = deps.openWhatsNew ?? ((o) => { openWhatsNewSheet(o); });
    opener({ tag: norm, fromTag: fromTag ?? knownFromTag });
  };

  const announceInstalled = (tag: string, fromTag?: string | null) => {
    const norm = normalizeReleaseTag(tag) ?? tag;
    if (announcedInstalledTag === norm) return;
    announcedInstalledTag = norm;
    if (fromTag) knownFromTag = fromTag;
    const effectiveFrom = fromTag ?? knownFromTag;
    deps.toast(`Updated to Armory Fit ${norm} ✓`, {
      ms: 10_000,
      action: {
        label: "WHAT'S NEW",
        onClick: () => showWhatsNew(norm, effectiveFrom),
      },
    });
  };

  const setStatus = (patch: Partial<AppUpdateStatus>) => {
    status = { ...status, ...patch };
    if (barDismissed) deps.renderBar(null, dismissBar);
    else deps.renderBar(status, dismissBar);
    changed.emit(status);
  };

  const dismissBar = () => {
    barDismissed = true;
    if (status.latestTag) dismissedTag = status.latestTag;
    deps.renderBar(null, dismissBar);
  };

  const triggerInstall = async (path: string, tag: string, silent: boolean, force = false): Promise<void> => {
    if (!force && deps.isWorkoutBusy()) {
      setStatus({ phase: 'ready', cachedPath: path, latestTag: tag });
      return;
    }
    barDismissed = false;
    setStatus({ phase: 'installing', cachedPath: path, latestTag: tag, error: null });
    await lifts.flush?.().catch(() => {});
    const res = await deps.install({ path, tag });
    if (res.needsPermission) {
      pendingPermissionInstall = { path, tag };
      setStatus({ phase: 'needs_permission', canInstall: false });
      const allow = await deps.promptPermission(tag);
      if (allow) {
        await deps.openPermissionSettings();
      } else {
        pendingPermissionInstall = null;
        dismissedTag = tag;
        setStatus({ phase: 'available' });
      }
      return;
    }
    if (!res.started) {
      const err = res.error || 'Could not start APK install';
      setStatus({ phase: 'error', error: err });
      if (!silent) {
        const action = await deps.showErrorPrompt(err, status.apkUrl || LATEST_APK_FALLBACK_URL);
        if (action === 'retry') {
          void triggerInstall(path, tag, false);
        }
      } else {
        deps.toast(err);
      }
    }
  };

  const runCheck = async (opts: { auto?: boolean; force?: boolean; silent?: boolean }): Promise<AppUpdateStatus> => {
    if (!deps.isNative()) return status;
    const auto = !!opts.auto;
    const force = !!opts.force;
    const silent = !!opts.silent;

    if (!force) {
      lastAutoCheckMs = deps.nowMs();
    }

    setStatus({ phase: 'checking', error: null });
    const chk = await deps.check();
    const now = deps.nowMs();

    if (chk?.justInstalledTag) {
      announceInstalled(chk.justInstalledTag, chk.justInstalledFromTag ?? null);
    }

    if (!chk || !chk.ok) {
      const err = chk?.error || 'Could not check GitHub Releases';
      setStatus({
        phase: 'error',
        lastCheckedMs: now,
        error: err,
        ...(chk?.currentTag ? { currentTag: chk.currentTag } : {}),
        ...(chk ? { canInstall: chk.canInstall } : {}),
      });
      if (!silent) deps.toast(`Update check failed (${err})`);
      return status;
    }

    const latestTag = chk.latestTag || null;
    const available = !!chk.updateAvailable && !!latestTag && !!chk.apkUrl;
    setStatus({
      phase: available ? (chk.cachedPath ? 'ready' : 'available') : 'up_to_date',
      currentTag: chk.currentTag || status.currentTag,
      latestTag,
      canInstall: chk.canInstall,
      cachedPath: chk.cachedPath || null,
      apkUrl: chk.apkUrl || null,
      lastCheckedMs: now,
      error: null,
    });

    if (!available || !latestTag || !chk.apkUrl) {
      if (!silent) deps.toast(`Armory Fit ${status.currentTag} is up to date`);
      return status;
    }

    if (!force && deps.isWorkoutBusy()) {
      return status;
    }

    if (!force && (!auto || latestTag === dismissedTag)) {
      return status;
    }

    let apkPath = chk.cachedPath || null;
    if (!apkPath) {
      barDismissed = false;
      setStatus({ phase: 'downloading', pct: 0, bytesRead: 0, totalBytes: 0, error: null });
      const dl = await deps.download({
        apkUrl: chk.apkUrl,
        tag: latestTag,
        ...(chk.latestBuild ? { expectedBuild: chk.latestBuild } : {}),
      });
      if (!dl.ok || !dl.path) {
        const err = dl.error || 'APK download failed';
        setStatus({ phase: 'error', error: err });
        if (!silent) {
          const action = await deps.showErrorPrompt(err, chk.apkUrl);
          if (action === 'retry') return runCheck({ auto, force: true, silent: false });
        } else {
          deps.toast(`Update download failed: ${err}`);
        }
        return status;
      }
      apkPath = dl.path;
      setStatus({ phase: 'ready', cachedPath: apkPath, pct: 100 });
    }

    if (!force && deps.isWorkoutBusy()) {
      return status;
    }

    if (!chk.canInstall) {
      pendingPermissionInstall = { path: apkPath, tag: latestTag };
      setStatus({ phase: 'needs_permission', canInstall: false });
      const allow = await deps.promptPermission(latestTag);
      if (allow) {
        await deps.openPermissionSettings();
      } else {
        pendingPermissionInstall = null;
        dismissedTag = latestTag;
        setStatus({ phase: 'ready' });
      }
      return status;
    }

    await triggerInstall(apkPath, latestTag, silent, force);
    return status;
  };

  const checkNow = (opts: { auto?: boolean; force?: boolean; silent?: boolean } = {}): Promise<AppUpdateStatus> => {
    if (inflight) return inflight;
    inflight = runCheck(opts).finally(() => { inflight = null; });
    return inflight;
  };

  const onAppResume = async (): Promise<void> => {
    if (!deps.isNative()) return;
    if (pendingPermissionInstall) {
      const pending = pendingPermissionInstall;
      const chk = await deps.check();
      if (chk?.canInstall) {
        pendingPermissionInstall = null;
        setStatus({ canInstall: true });
        if (!deps.isWorkoutBusy()) {
          await triggerInstall(pending.path, pending.tag, false);
        }
        return;
      }
    }
    if (!deps.autoEnabled() || deps.isWorkoutBusy()) return;
    if (lastAutoCheckMs > 0 && deps.nowMs() - lastAutoCheckMs < RESUME_THROTTLE_MS) return;
    await checkNow({ auto: true, silent: true });
  };

  const installReady = async (): Promise<void> => {
    if (!deps.isNative()) return;
    if (status.cachedPath && status.latestTag) {
      await triggerInstall(status.cachedPath, status.latestTag, false, true);
    } else {
      await checkNow({ auto: true, force: true, silent: false });
    }
  };

  const init = (): void => {
    if (initialized || !deps.isNative()) return;
    initialized = true;
    offProgress = deps.onProgress((ev) => {
      if (status.phase !== 'downloading') return;
      setStatus({
        pct: ev.pct,
        bytesRead: ev.bytesRead,
        totalBytes: ev.totalBytes,
      });
    });
    offState = deps.onState((ev) => {
      const tag = ev.tag || status.latestTag || '';
      if (ev.state === 'confirm') {
        barDismissed = false;
        setStatus({ phase: 'confirm', ...(tag ? { latestTag: tag } : {}) });
      } else if (ev.state === 'installed') {
        pendingPermissionInstall = null;
        setStatus({ phase: 'up_to_date', error: null });
      } else if (ev.state === 'cancelled') {
        pendingPermissionInstall = null;
        if (tag) dismissedTag = tag;
        setStatus({ phase: status.cachedPath ? 'ready' : 'available' });
        deps.toast('Update postponed — install anytime in Settings');
      } else if (ev.state === 'error') {
        pendingPermissionInstall = null;
        const err = ev.error || 'Update install failed';
        setStatus({ phase: 'error', error: err });
        void deps.showErrorPrompt(err, status.apkUrl || LATEST_APK_FALLBACK_URL).then((act) => {
          if (act === 'retry') void installReady();
        });
      }
    });

    offWhatsNew = (deps.onOpenWhatsNew ?? (() => () => {}))((ev) => {
      showWhatsNew(ev.tag || status.currentTag, ev.fromTag ?? null);
    });

    const consumePending = deps.consumePendingWhatsNew ?? (async () => ({ open: false }));
    void consumePending().then((pending) => {
      if (!initialized) return;
      const localUpgrade = deps.detectUpgrade?.(status.currentTag) ?? null;
      if (localUpgrade?.fromTag) knownFromTag = localUpgrade.fromTag;
      if (pending?.open) {
        showWhatsNew(pending.tag || status.currentTag, pending.fromTag ?? localUpgrade?.fromTag ?? null);
      } else if (localUpgrade) {
        announceInstalled(localUpgrade.toTag, localUpgrade.fromTag);
      }
    }).catch(() => {});

    if (deps.autoEnabled()) {
      startupTimer = setTimeout(() => {
        startupTimer = null;
        if (!deps.isWorkoutBusy() && deps.autoEnabled()) {
          void checkNow({ auto: true, silent: true });
        }
      }, STARTUP_DELAY_MS);
    }
  };

  const destroy = (): void => {
    if (startupTimer) {
      clearTimeout(startupTimer);
      startupTimer = null;
    }
    offProgress?.();
    offProgress = null;
    offState?.();
    offState = null;
    offWhatsNew?.();
    offWhatsNew = null;
    deps.renderBar(null, dismissBar);
    initialized = false;
  };

  return {
    changed,
    get status() { return status; },
    init,
    onAppResume,
    checkNow,
    installReady,
    openPermissionSettings: () => deps.openPermissionSettings(),
    destroy,
  };
}

export const appUpdater = createAppUpdater();
