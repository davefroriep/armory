import fs from 'node:fs';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const svcMocks = vi.hoisted(() => ({
  isNative: vi.fn(() => true),
  setKeepScreenOn: vi.fn(async () => {}),
  attachNativeTelemetryTap: vi.fn(async () => {}),
  workoutService: {
    start: vi.fn(async () => {}),
    update: vi.fn(async () => {}),
    stop: vi.fn(async () => {}),
  },
}));

vi.mock('../src/native/service', () => svcMocks);

import { workoutKeepAlive } from '../src/workout/keepAlive';

describe('WorkoutKeepAlive unified global coordinator', () => {
  beforeEach(() => {
    workoutKeepAlive.resetForTests();
    svcMocks.setKeepScreenOn.mockClear();
    svcMocks.attachNativeTelemetryTap.mockClear();
    svcMocks.workoutService.start.mockClear();
    svcMocks.workoutService.update.mockClear();
    svcMocks.workoutService.stop.mockClear();
  });

  afterEach(() => {
    workoutKeepAlive.resetForTests();
  });

  it('keeps screen ON when strength-ui unmounts while strength workout is active, and stops only when workout ends', () => {
    workoutKeepAlive.acquireScreen('strength-ui');
    expect(workoutKeepAlive.isScreenKeptAwake()).toBe(true);
    expect(svcMocks.setKeepScreenOn).toHaveBeenLastCalledWith(true);

    workoutKeepAlive.startWorkout('strength', { title: 'Armory Fit · Lower 1', text: 'Lifting…' });
    expect(workoutKeepAlive.hasActiveWorkout()).toBe(true);
    expect(svcMocks.workoutService.start).toHaveBeenCalledTimes(1);
    expect(svcMocks.attachNativeTelemetryTap).toHaveBeenCalledTimes(1);

    // User navigates to History / Exercise Progress mid-workout -> screen UI unmounts, workout stays alive!
    workoutKeepAlive.releaseScreen('strength-ui');
    expect(workoutKeepAlive.isScreenKeptAwake()).toBe(true);
    expect(svcMocks.setKeepScreenOn).not.toHaveBeenLastCalledWith(false);
    expect(svcMocks.workoutService.stop).not.toHaveBeenCalled();

    // Workout ends -> service stops and screen lock releases
    workoutKeepAlive.endWorkout('strength');
    expect(workoutKeepAlive.hasActiveWorkout()).toBe(false);
    expect(workoutKeepAlive.isScreenKeptAwake()).toBe(false);
    expect(svcMocks.workoutService.stop).toHaveBeenCalledTimes(1);
    expect(svcMocks.setKeepScreenOn).toHaveBeenLastCalledWith(false);
  });

  it('keeps cardio screen awake while paused and across foreground resume', () => {
    workoutKeepAlive.acquireScreen('hud');
    workoutKeepAlive.startWorkout('cardio', { title: 'Armory Fit · Spin Z2', text: 'Starting…' });
    workoutKeepAlive.updateWorkout('cardio', { title: 'Armory Fit · Spin Z2', text: 'PAUSED · 12:00' });

    expect(workoutKeepAlive.hasActiveWorkout()).toBe(true);
    expect(workoutKeepAlive.isScreenKeptAwake()).toBe(true);
    expect(svcMocks.workoutService.stop).not.toHaveBeenCalled();

    svcMocks.setKeepScreenOn.mockClear();
    svcMocks.attachNativeTelemetryTap.mockClear();
    workoutKeepAlive.onForegroundResume();
    expect(svcMocks.setKeepScreenOn).toHaveBeenCalledWith(true);
    expect(svcMocks.attachNativeTelemetryTap).toHaveBeenCalledTimes(1);

    workoutKeepAlive.endWorkout('cardio');
    expect(workoutKeepAlive.isScreenKeptAwake()).toBe(true); // still on HUD summary
    workoutKeepAlive.releaseScreen('hud');
    expect(workoutKeepAlive.isScreenKeptAwake()).toBe(false);
    expect(svcMocks.setKeepScreenOn).toHaveBeenLastCalledWith(false);
  });

  it('keeps ruck active across hold/multi-owner overlaps until all owners finish', () => {
    workoutKeepAlive.acquireScreen('ruck-ui');
    workoutKeepAlive.startWorkout('ruck', { title: 'Armory Fit · Ruck · 35 lb · Indoor', text: 'Logging SmartTread + HR…' });
    workoutKeepAlive.acquireScreen('hold');
    workoutKeepAlive.releaseScreen('hold');
    expect(workoutKeepAlive.isScreenKeptAwake()).toBe(true);
    expect(svcMocks.workoutService.stop).not.toHaveBeenCalled();

    workoutKeepAlive.endWorkout('ruck');
    workoutKeepAlive.releaseScreen('ruck-ui');
    expect(svcMocks.workoutService.stop).toHaveBeenCalledTimes(1);
    expect(svcMocks.setKeepScreenOn).toHaveBeenLastCalledWith(false);
  });

  it('supports unstarted lift preview keep-alive with seamless handover to strength workout', () => {
    workoutKeepAlive.startWorkout('preview', {
      title: 'Armory Fit · Lower 1',
      text: 'Ready · Room voice & clicker active',
      startMs: 0,
    });
    expect(workoutKeepAlive.hasPreviewKeepAlive()).toBe(true);
    expect(workoutKeepAlive.hasActiveWorkout()).toBe(false);
    expect(workoutKeepAlive.isScreenKeptAwake()).toBe(false);
    expect(svcMocks.workoutService.start).toHaveBeenCalledWith(
      'Armory Fit · Lower 1',
      'Ready · Room voice & clicker active',
      0,
      undefined,
    );
    expect(svcMocks.attachNativeTelemetryTap).not.toHaveBeenCalled();

    // First set logged -> real strength owner starts and preview releases without stopping FGS
    workoutKeepAlive.startWorkout('strength', {
      title: 'Armory Fit · Lower 1',
      text: 'Lifting…',
      startMs: 1_700_000_000_000,
    });
    expect(workoutKeepAlive.hasActiveWorkout()).toBe(true);
    expect(svcMocks.workoutService.start).toHaveBeenCalledTimes(2);
    expect(svcMocks.attachNativeTelemetryTap).toHaveBeenCalledTimes(1);

    workoutKeepAlive.endWorkout('preview');
    expect(workoutKeepAlive.hasPreviewKeepAlive()).toBe(false);
    expect(workoutKeepAlive.hasActiveWorkout()).toBe(true);
    expect(svcMocks.workoutService.stop).not.toHaveBeenCalled();

    // Preview must never overwrite an already-active real workout notification
    svcMocks.workoutService.start.mockClear();
    svcMocks.workoutService.update.mockClear();
    workoutKeepAlive.startWorkout('preview', {
      title: 'Armory Fit · Lower 1',
      text: 'Ready · Room voice & clicker active',
      startMs: 0,
    });
    expect(svcMocks.workoutService.start).not.toHaveBeenCalled();
    workoutKeepAlive.updateWorkout('preview', {
      title: 'Armory Fit · Lower 2',
      text: 'Ready · Room voice & clicker active',
      startMs: 0,
    });
    expect(svcMocks.workoutService.update).not.toHaveBeenCalled();

    // Ending real strength workout while preview remains demotes cleanly back to preview (startMs: 0)
    workoutKeepAlive.endWorkout('strength');
    expect(workoutKeepAlive.hasActiveWorkout()).toBe(false);
    expect(workoutKeepAlive.hasPreviewKeepAlive()).toBe(true);
    expect(svcMocks.workoutService.stop).not.toHaveBeenCalled();
    expect(svcMocks.workoutService.update).toHaveBeenCalledWith(
      'Armory Fit · Lower 2',
      'Ready · Room voice & clicker active',
      0,
    );

    // Ending preview stops FGS cleanly
    workoutKeepAlive.endWorkout('preview');
    expect(svcMocks.workoutService.stop).toHaveBeenCalledTimes(1);
  });

  it('Android native WorkoutMetronome is lazy-initialized and releases SoundPool on idle/background/destroy', () => {
    const javaDir = path.resolve(__dirname, '../android/app/src/main/java/com/froriep/armoryfit');
    const metro = fs.readFileSync(path.join(javaDir, 'WorkoutMetronome.java'), 'utf8');
    const plugin = fs.readFileSync(path.join(javaDir, 'WorkoutServicePlugin.java'), 'utf8');
    const fgs = fs.readFileSync(path.join(javaDir, 'WorkoutForegroundService.java'), 'utf8');

    // Never allocate SoundPool eagerly on app startup (prevents idle AudioService/AudioMix wakelock leaks)
    expect(plugin).not.toMatch(/WorkoutMetronome\.warm\s*\(/);
    // SoundPool must be released cleanly with synchronized pool teardown + idle grace release
    expect(metro).toMatch(/static synchronized void release\s*\(\)/);
    expect(metro).toMatch(/p\.release\(\)/);
    expect(metro).toMatch(/IDLE_RELEASE_MS/);
    // All lifecycle teardown hooks must call release() rather than stop()-only
    expect(fgs).toMatch(/WorkoutMetronome\.release\(\)/);
    expect(fgs).not.toMatch(/WorkoutMetronome\.stop\(\)/);
    expect(plugin).not.toMatch(/WorkoutMetronome\.stop\(\)/);
    expect((plugin.match(/WorkoutMetronome\.release\(\)/g) ?? []).length).toBeGreaterThanOrEqual(3);
  });
});
