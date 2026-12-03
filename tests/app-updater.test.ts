import { describe, expect, it, vi } from 'vitest';
import {
  createAppUpdater,
  isNewerRelease,
  parseReleaseTag,
  type AppUpdaterDeps,
  type AppUpdateStatus,
} from '../src/native/appUpdater';
import type { AppUpdateProgressEvent, AppUpdateStateEvent } from '../src/native/service';

function makeHarness(overrides: Partial<AppUpdaterDeps> = {}) {
  let progressCb: ((ev: AppUpdateProgressEvent) => void) | null = null;
  let stateCb: ((ev: AppUpdateStateEvent) => void) | null = null;
  let now = 1_796_000_000_000;
  const toasts: string[] = [];
  const barUpdates: (AppUpdateStatus | null)[] = [];

  const deps: AppUpdaterDeps = {
    isNative: () => true,
    autoEnabled: () => true,
    isWorkoutBusy: () => false,
    check: vi.fn(async () => ({
      ok: true,
      currentTag: 'v0.113',
      currentBuild: 113,
      latestTag: 'v0.114',
      latestBuild: 114,
      updateAvailable: true,
      apkUrl: 'https://github.com/davefroriep/armory/releases/download/v0.114/armory-fit.apk',
      canInstall: true,
    })),
    download: vi.fn(async () => ({
      ok: true,
      path: '/cache/updates/armory-fit-v0.114.apk',
      bytes: 18_500_000,
      tag: 'v0.114',
    })),
    install: vi.fn(async () => ({ started: true, mode: 'session' as const })),
    openPermissionSettings: vi.fn(async () => {}),
    onProgress: (cb) => {
      progressCb = cb;
      return () => { progressCb = null; };
    },
    onState: (cb) => {
      stateCb = cb;
      return () => { stateCb = null; };
    },
    toast: (msg) => { toasts.push(msg); },
    promptPermission: vi.fn(async () => true),
    showErrorPrompt: vi.fn(async () => 'cancel' as const),
    renderBar: (st) => { barUpdates.push(st ? { ...st } : null); },
    nowMs: () => now,
    ...overrides,
  };

  const updater = createAppUpdater(deps);
  return {
    updater,
    deps,
    toasts,
    barUpdates,
    emitProgress: (ev: AppUpdateProgressEvent) => progressCb?.(ev),
    emitState: (ev: AppUpdateStateEvent) => stateCb?.(ev),
    advanceTime: (ms: number) => { now += ms; },
  };
}

describe('APK Auto-Updater', () => {
  it('parses release tags and compares versions accurately', () => {
    expect(parseReleaseTag('v0.114')).toEqual({ major: 0, build: 114 });
    expect(parseReleaseTag('0.113')).toEqual({ major: 0, build: 113 });
    expect(parseReleaseTag('invalid')).toBeNull();

    expect(isNewerRelease('v0.114', 'v0.113')).toBe(true);
    expect(isNewerRelease('v1.0', 'v0.113')).toBe(true);
    expect(isNewerRelease('v0.113', 'v0.113')).toBe(false);
    expect(isNewerRelease('v0.112', 'v0.113')).toBe(false);
  });

  it('automatically downloads and installs a newer APK when install permission is granted', async () => {
    const h = makeHarness();
    h.updater.init();

    const st = await h.updater.checkNow({ auto: true, silent: true });
    expect(h.deps.check).toHaveBeenCalledTimes(1);
    expect(h.deps.download).toHaveBeenCalledWith({
      apkUrl: 'https://github.com/davefroriep/armory/releases/download/v0.114/armory-fit.apk',
      tag: 'v0.114',
      expectedBuild: 114,
    });
    expect(h.deps.install).toHaveBeenCalledWith({
      path: '/cache/updates/armory-fit-v0.114.apk',
      tag: 'v0.114',
    });
    expect(st.phase).toBe('installing');
    h.updater.destroy();
  });

  it('prompts once for Allow from this source when missing, then auto-installs on resume once granted', async () => {
    let canInstall = false;
    const check = vi.fn(async () => ({
      ok: true,
      currentTag: 'v0.113',
      currentBuild: 113,
      latestTag: 'v0.114',
      latestBuild: 114,
      updateAvailable: true,
      apkUrl: 'https://github.com/davefroriep/armory/releases/download/v0.114/armory-fit.apk',
      canInstall,
    }));

    const h = makeHarness({ check });
    h.updater.init();

    const st1 = await h.updater.checkNow({ auto: true, silent: true });
    expect(h.deps.download).toHaveBeenCalledTimes(1);
    expect(h.deps.promptPermission).toHaveBeenCalledWith('v0.114');
    expect(h.deps.openPermissionSettings).toHaveBeenCalledTimes(1);
    expect(h.deps.install).not.toHaveBeenCalled();
    expect(st1.phase).toBe('needs_permission');

    // User enables "Allow from this source" in Android Settings and switches back to Armory Fit.
    canInstall = true;
    await h.updater.onAppResume();
    expect(h.deps.install).toHaveBeenCalledWith({
      path: '/cache/updates/armory-fit-v0.114.apk',
      tag: 'v0.114',
    });
    expect(h.updater.status.phase).toBe('installing');
    h.updater.destroy();
  });

  it('skips downloading or installing while an active workout is running', async () => {
    const h = makeHarness({ isWorkoutBusy: () => true });
    h.updater.init();

    const st = await h.updater.checkNow({ auto: true, silent: true });
    expect(h.deps.check).toHaveBeenCalledTimes(1);
    expect(h.deps.download).not.toHaveBeenCalled();
    expect(h.deps.install).not.toHaveBeenCalled();
    expect(st.phase).toBe('available');
    h.updater.destroy();
  });

  it('allows manual force-check and installReady even while a workout is active or paused', async () => {
    const h = makeHarness({ isWorkoutBusy: () => true });
    h.updater.init();

    const st = await h.updater.checkNow({ auto: true, force: true, silent: false });
    expect(h.deps.download).toHaveBeenCalledTimes(1);
    expect(h.deps.install).toHaveBeenCalledTimes(1);
    expect(st.phase).toBe('installing');

    await h.updater.installReady();
    expect(h.deps.install).toHaveBeenCalledTimes(2);
    h.updater.destroy();
  });

  it('stops auto-prompting a cancelled tag on resume until a newer release or manual force check', async () => {
    let remoteBuild = 114;
    const check = vi.fn(async () => ({
      ok: true,
      currentTag: 'v0.113',
      currentBuild: 113,
      latestTag: `v0.${remoteBuild}`,
      latestBuild: remoteBuild,
      updateAvailable: true,
      apkUrl: `https://github.com/davefroriep/armory/releases/download/v0.${remoteBuild}/armory-fit.apk`,
      canInstall: true,
    }));

    const h = makeHarness({ check });
    h.updater.init();

    await h.updater.checkNow({ auto: true, silent: true });
    expect(h.deps.install).toHaveBeenCalledTimes(1);

    h.emitState({ state: 'cancelled', tag: 'v0.114' });
    expect(h.toasts).toContain('Update postponed — install anytime in Settings');

    // Throttled resume window passes, same tag v0.114 must NOT nag again automatically.
    h.advanceTime(35 * 60_000);
    await h.updater.onAppResume();
    expect(h.deps.install).toHaveBeenCalledTimes(1);

    // Manual force check triggers install even for previously dismissed tag.
    await h.updater.checkNow({ auto: true, force: true, silent: false });
    expect(h.deps.install).toHaveBeenCalledTimes(2);

    // Newer release v0.115 bypasses dismissal for v0.114.
    remoteBuild = 115;
    h.advanceTime(35 * 60_000);
    await h.updater.onAppResume();
    expect(h.deps.install).toHaveBeenCalledTimes(3);
    h.updater.destroy();
  });

  it('toasts post-update confirmation when justInstalledTag is returned and handles offline errors cleanly', async () => {
    const check = vi.fn()
      .mockResolvedValueOnce({
        ok: true,
        currentTag: 'v0.114',
        currentBuild: 114,
        latestTag: 'v0.114',
        latestBuild: 114,
        updateAvailable: false,
        canInstall: true,
        justInstalledTag: 'v0.114',
      })
      .mockResolvedValueOnce({
        ok: false,
        currentTag: 'v0.114',
        currentBuild: 114,
        updateAvailable: false,
        canInstall: true,
        error: 'Network unreachable',
      });

    const h = makeHarness({ check });
    h.updater.init();

    const st1 = await h.updater.checkNow({ auto: true, silent: true });
    expect(st1.phase).toBe('up_to_date');
    expect(h.toasts).toContain('Updated to Armory Fit v0.114 ✓');
    expect(h.deps.download).not.toHaveBeenCalled();

    const st2 = await h.updater.checkNow({ auto: true, force: true, silent: false });
    expect(st2.phase).toBe('error');
    expect(st2.error).toBe('Network unreachable');
    expect(h.toasts).toContain('Update check failed (Network unreachable)');
    h.updater.destroy();
  });
});
