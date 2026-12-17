import { describe, expect, it, vi } from 'vitest';
import { ALERT_SPECS, encodeWav, synthesizeBellPcm } from '../src/audio/audio';
import { BleLink } from '../src/ble/link';
import {
  buildNativeCardioSchedule, hexColorToArgb, shouldSuppressLateJsChime,
} from '../src/domain/cardioSchedule';
import { WorkoutEngine } from '../src/domain/engine';
import { programById } from '../src/domain/programs';

describe('native cardio schedule builder', () => {
  it('encodes Spin Z2 with ERG wattage and cumulative timestamps', () => {
    const p = programById('spin-z2')!;
    const sched = buildNativeCardioSchedule({
      title: p.name,
      program: p,
      segments: p.segments,
      elapsedSec: 120,
      equipment: 'spin',
      spinDeviceId: 'AA:BB:CC:DD:EE:FF',
      sound: true,
      volume: 0.85,
    });
    expect(sched).not.toBeNull();
    expect(sched!.equipment).toBe('spin');
    expect(sched!.spinDeviceId).toBe('AA:BB:CC:DD:EE:FF');
    expect(sched!.elapsedMs).toBe(120_000);
    expect(sched!.warnSec).toBe(5);
    expect(sched!.segments).toHaveLength(3);
    expect(sched!.segments[0]).toMatchObject({
      index: 0,
      label: 'WARM-UP',
      startMs: 0,
      endMs: 300_000,
      watts: 100,
      targetText: '100 W',
      openGate: false,
      color: hexColorToArgb('#f59e0b'),
    });
    expect(sched!.segments[1]).toMatchObject({
      index: 1,
      label: 'ZONE 2',
      startMs: 300_000,
      endMs: 2_400_000,
      watts: 129,
      rpm: 85,
      mph: -1,
      allOut: false,
      targetText: '129 W',
    });
    expect(sched!.segments[2]).toMatchObject({
      index: 2,
      label: 'COOL-DOWN',
      startMs: 2_400_000,
      endMs: 2_700_000,
      watts: 95,
      targetText: '95 W',
    });
  });

  it('marks open HR-gated recovery segment cleanly on Spin Z5', () => {
    const p = programById('spin-n4x4')!;
    const engine = new WorkoutEngine(p);
    engine.setRecoveryMode('gated');
    engine.start(0);
    // 5m warmup + 4m work = 540s -> inside first EASY SPIN gated recovery
    const elapsedSec = 545;
    const segs = engine.segments(elapsedSec);
    const loc = engine.locate(elapsedSec * 1000);
    expect(engine.waitingOnGate(elapsedSec * 1000)).toBe(true);
    const sched = buildNativeCardioSchedule({
      title: p.name,
      program: p,
      segments: segs,
      elapsedSec,
      equipment: 'spin',
      spinDeviceId: '11:22:33:44:55:66',
      sound: true,
      volume: 0.8,
      openGateIndex: loc.index,
    });
    expect(sched).not.toBeNull();
    expect(sched!.segments[loc.index].openGate).toBe(true);
    expect(sched!.segments[loc.index].watts).toBe(105);
    expect(sched!.segments[loc.index + 1].openGate).toBe(false);
  });

  it('encodes AirBike RPM+W and Treadmill MPH targets', () => {
    const ab = programById('n4x4')!;
    const abSched = buildNativeCardioSchedule({
      title: ab.name,
      program: ab,
      segments: ab.segments,
      elapsedSec: 0,
      equipment: 'airbike',
      spinDeviceId: null,
      sound: true,
      volume: 0.8,
    });
    expect(abSched!.segments[1].watts).toBe(-1);
    expect(abSched!.segments[1].rpm).toBe(54);
    expect(abSched!.segments[1].mph).toBe(-1);
    expect(abSched!.segments[1].allOut).toBe(false);
    expect(abSched!.segments[1].targetText).toContain('54 RPM');

    const sp = programById('sprint1020')!;
    const spSched = buildNativeCardioSchedule({
      title: sp.name,
      program: sp,
      segments: sp.segments,
      elapsedSec: 0,
      equipment: 'airbike',
      spinDeviceId: null,
      sound: true,
      volume: 0.8,
    });
    expect(spSched!.segments[0]).toMatchObject({ rpm: 65, watts: -1, mph: -1, allOut: true });

    const b60 = programById('b6030')!;
    const b60Sched = buildNativeCardioSchedule({
      title: b60.name,
      program: b60,
      segments: b60.segments,
      elapsedSec: 0,
      equipment: 'airbike',
      spinDeviceId: null,
      sound: true,
      volume: 0.8,
    });
    const setRest = b60Sched!.segments.find((x) => x.label === 'SET REST')!;
    expect(setRest).toMatchObject({ rpm: -1, watts: -1, mph: -1, allOut: false });

    const tr = programById('tread-galloway-30-90')!;
    const trSched = buildNativeCardioSchedule({
      title: tr.name,
      program: tr,
      segments: tr.segments,
      elapsedSec: 0,
      equipment: 'treadmill',
      spinDeviceId: null,
      sound: true,
      volume: 0.8,
    });
    expect(trSched!.segments[1].watts).toBe(-1);
    expect(trSched!.segments[1].rpm).toBe(-1);
    expect(trSched!.segments[1].mph).toBe(5.0);
    expect(trSched!.segments[1].allOut).toBe(false);
    expect(trSched!.segments[1].targetText).toBe('5.0 mph');
  });

  it('builds a single goal segment for timed goals and null for Free Ride', () => {
    const free = programById('spin-free')!;
    expect(buildNativeCardioSchedule({
      title: free.name,
      program: free,
      segments: [],
      elapsedSec: 0,
      equipment: 'spin',
      spinDeviceId: 'AA',
      sound: true,
      volume: 0.8,
    })).toBeNull();

    const goalSched = buildNativeCardioSchedule({
      title: 'Time Goal',
      program: { ...free, goal: { type: 'time', unit: 'min', def: 30, min: 5, max: 120, step: 5 } },
      segments: [],
      elapsedSec: 0,
      goalMinutes: 30,
      equipment: 'airbike',
      spinDeviceId: null,
      sound: true,
      volume: 0.8,
    });
    expect(goalSched!.segments).toHaveLength(1);
    expect(goalSched!.segments[0].endMs).toBe(1_800_000);
  });
});

describe('late JS chime suppression', () => {
  it('suppresses when backgrounded, already handled natively, or >3s late on resume', () => {
    expect(shouldSuppressLateJsChime({
      isNative: false, hidden: true, nativeScheduleActive: true, locIndex: 2, locIntoSec: 120, nativeHandledIndex: -1,
    })).toBe(false);

    expect(shouldSuppressLateJsChime({
      isNative: true, hidden: true, nativeScheduleActive: true, locIndex: 2, locIntoSec: 0.1, nativeHandledIndex: -1,
    })).toBe(true);

    expect(shouldSuppressLateJsChime({
      isNative: true, hidden: false, nativeScheduleActive: true, locIndex: 2, locIntoSec: 0.2, nativeHandledIndex: 2,
    })).toBe(true);

    expect(shouldSuppressLateJsChime({
      isNative: true, hidden: false, nativeScheduleActive: true, locIndex: 2, locIntoSec: 120, nativeHandledIndex: 1,
    })).toBe(true);

    expect(shouldSuppressLateJsChime({
      isNative: true, hidden: false, nativeScheduleActive: true, locIndex: 2, locIntoSec: 0.4, nativeHandledIndex: 1,
    })).toBe(false);
  });
});

describe('warn audio spec & BleLink.deviceId', () => {
  it('synthesizes a valid RIFF WAVE header for the 5s pre-warn chime', () => {
    const spec = ALERT_SPECS.warn;
    const pcm = synthesizeBellPcm(spec.durSec, spec.hits);
    const wav = encodeWav(pcm);
    expect(String.fromCharCode(...wav.slice(0, 4))).toBe('RIFF');
    expect(String.fromCharCode(...wav.slice(8, 12))).toBe('WAVE');
    expect(wav.length).toBe(44 + pcm.length);
  });

  it('reads stored deviceId from localStorage when disconnected', () => {
    const store = new Map<string, string>([['armory.ble.test', 'DE:AD:BE:EF:00:01']]);
    vi.stubGlobal('localStorage', {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => { store.set(k, v); },
      removeItem: (k: string) => { store.delete(k); },
    });
    class TestLink extends BleLink {
      protected async subscribe(): Promise<void> {}
    }
    const link = new TestLink('armory.ble.test', { services: [], matches: () => true });
    expect(link.deviceId).toBe('DE:AD:BE:EF:00:01');
    vi.unstubAllGlobals();
  });
});
