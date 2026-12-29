import { describe, expect, it } from 'vitest';
import { parentHash } from '../src/nav';
import { inferRoomModality, isRoomAvailable } from '../src/room/api';
import { gymCam } from '../src/lifts/gymCam';
import { buildNativeCardioSchedule } from '../src/domain/cardioSchedule';
import {
  CORRIDOR_MPH,
  CORRIDOR_RPM,
  CORRIDOR_WATTS,
  OVERSHOOT_MPH,
  OVERSHOOT_RPM,
  OVERSHOOT_WATTS,
  SPIN_LOW_CADENCE,
} from '../src/domain/pacer';
import { FRAME_FPS } from '../src/lifts/trimmer';
import { live, pushTreadmill, resetTreadmillOdometer } from '../src/ble/telemetry';
import { programById } from '../src/domain/programs';

describe('Boost overhaul hardening & cross-modality parity', () => {
  it('enforces uniform hierarchical Back flow across all 5 modalities (Card -> History -> Modality -> Home)', () => {
    const modalities = [
      { train: '#/treadmill', history: '#/treadmill/history', progress: '#/treadmill/progress', card: '#/treadmill/w/run1' },
      { train: '#/spin', history: '#/spin/history', progress: '#/spin/progress', card: '#/spin/w/spin1' },
      { train: '#/airbike', history: '#/airbike/history', progress: '#/airbike/progress', card: '#/airbike/w/ab1' },
      { train: '#/strength/hr', history: '#/strength/hr/history', progress: '#/strength/hr/progress', card: '#/strength/hr/w/rk1' },
      { train: '#/strength', history: '#/strength/history', progress: '#/strength/progress', card: '#/strength/workout/st1' },
    ];
    for (const m of modalities) {
      expect(parentHash(m.card)).toBe(m.history);
      expect(parentHash(m.history)).toBe(m.train);
      expect(parentHash(m.progress)).toBe(m.train);
      expect(parentHash(m.train)).toBe('#/');
    }
    expect(parentHash('#/strength/exercises')).toBe('#/strength');
  });

  it('excludes Outdoor GPS Run from Room pill & basement auto-wake just like Outdoor Ruck', () => {
    gymCam.online = true;
    try {
      expect(inferRoomModality('#/treadmill/p/tread-free', undefined, 'gps')).toBe('outdoor_run');
      expect(inferRoomModality('#/treadmill', undefined, 'gps')).toBe('outdoor_run');
      expect(isRoomAvailable('outdoor_run')).toBe(false);
      expect(isRoomAvailable('outdoor_ruck')).toBe(false);
      expect(inferRoomModality('#/treadmill/p/tread-free', undefined, 'smart')).toBe('treadmill');
      expect(isRoomAvailable('treadmill')).toBe(true);
    } finally {
      gymCam.online = false;
    }
  });

  it('embeds single-source TS->Java target-strip constants and per-segment rampUp on NativeCardioSchedule', () => {
    const p = programById('n4x4')!;
    expect(p).toBeTruthy();
    const sched = buildNativeCardioSchedule({
      title: p.name,
      program: p,
      segments: p.segments,
      elapsedSec: 0,
      equipment: 'airbike',
      spinDeviceId: null,
      sound: true,
      volume: 0.9,
    })!;
    expect(sched).toBeTruthy();
    expect(sched.corridorWatts).toBe(CORRIDOR_WATTS);
    expect(sched.corridorRpm).toBe(CORRIDOR_RPM);
    expect(sched.corridorMph).toBe(CORRIDOR_MPH);
    expect(sched.overshootWatts).toBe(OVERSHOOT_WATTS);
    expect(sched.overshootMph).toBe(OVERSHOOT_MPH);
    expect(sched.overshootRpm).toBe(OVERSHOOT_RPM);
    expect(sched.spinLowCadence).toBe(SPIN_LOW_CADENCE);
    expect(sched.segments.length).toBeGreaterThan(2);
    expect(sched.segments.some((s) => typeof s.rampUp === 'boolean')).toBe(true);
  });

  it('matches Thingino 24fps lock in trimmer and clamps 4s treadmill BLE->LAN failover odometer gaps', () => {
    expect(FRAME_FPS).toBe(24);
    resetTreadmillOdometer();
    pushTreadmill({ spdKmh: 9.656, inclinePct: 1.0 }, 10_000, 'ble');
    // 4.5s gap (BLE->LAN failover) should integrate cleanly rather than dropping dtSec to 0
    pushTreadmill({ spdKmh: 9.656, inclinePct: 1.0 }, 14_500, 'lan');
    expect(live.dist).toBeGreaterThan(10);
    expect(live.dist).toBeLessThan(15);
    resetTreadmillOdometer();
  });
});
