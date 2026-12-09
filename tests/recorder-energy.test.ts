import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ putMeta: vi.fn(), putSample: vi.fn(), putSamples: vi.fn(), replaceSamples: vi.fn() }));
vi.mock('../src/store/db', () => mocks);

import { ageOn, bodyProfile, kcalFromSamples, keytelKcalPerMin } from '../src/domain/energy';
import { buildTcx } from '../src/domain/tcx';
import { clearHrLog, hrAtTime, live, pushBike, pushHr, pushTreadmill, resetSpinOdometer, resetTreadmillOdometer } from '../src/ble/telemetry';
import { compactSamplesToDuration, Recorder } from '../src/workout/recorder';

const T0 = 1_800_000_000_000;

describe('timestamped heart-rate log', () => {
  beforeEach(clearHrLog);

  it('returns the nearest beat and 0 when no beat is close enough', () => {
    pushHr(100, T0);
    pushHr(110, T0 + 1000);
    pushHr(120, T0 + 2000);
    expect(hrAtTime(T0 + 1100)).toBe(110);
    expect(hrAtTime(T0 + 1600)).toBe(120);
    expect(hrAtTime(T0 + 2000 + 3000)).toBe(120); // exactly at the match window edge
    expect(hrAtTime(T0 + 2000 + 3001)).toBe(0); // sensor silent: a gap, not a guess
    expect(hrAtTime(T0 - 5000)).toBe(0);
  });

  it('treats a 0 bpm beat (lost contact) as a gap', () => {
    pushHr(0, T0);
    expect(hrAtTime(T0)).toBe(0);
  });
});

describe('Recorder back-fill after a stalled UI timer', () => {
  beforeEach(clearHrLog);

  it('fills a late tick with the real per-second beats instead of a flat plateau', () => {
    // 2 minutes of live beats arrive while the page timer is throttled (no tick calls)
    for (let i = 0; i <= 120; i++) pushHr(100 + (i % 40), T0 + i * 1000);
    const rec = new Recorder('t1', 'strength', 'strength', 'Strength Train', null, 180);
    rec.tick(120, 0, T0 + 120_000); // one late tick catches up
    expect(rec.samples).toHaveLength(121);
    expect(rec.samples.map((s) => s.hr)).toEqual(Array.from({ length: 121 }, (_, i) => 100 + (i % 40)));
    expect(new Set(rec.samples.map((s) => s.hr)).size).toBe(40);
  });

  it('records 0 (not the latest value) for a stretch where the sensor sent nothing', () => {
    for (let i = 0; i <= 20; i++) pushHr(120, T0 + i * 1000);
    for (let i = 60; i <= 80; i++) pushHr(140, T0 + i * 1000); // 40 s silent in between
    const rec = new Recorder('t2', 'strength', 'strength', 'Strength Train', null, 180);
    rec.tick(80, 0, T0 + 80_000);
    const hr = rec.samples.map((s) => s.hr);
    expect(hr[10]).toBe(120);
    expect(hr[40]).toBe(0);
    expect(hr[70]).toBe(140);
    expect(rec.meta.maxHr).toBe(140);
    // average only over seconds that had a reading
    const real = hr.filter((x) => x > 0);
    expect(rec.avgHr).toBeCloseTo(real.reduce((a, b) => a + b, 0) / real.length);
  });

  it('attach(): every heart-rate beat advances the recording without any timer', () => {
    const rec = new Recorder('t3', 'strength', 'strength', 'Strength Train', null, 180);
    let elapsed = 0;
    let running = true;
    const off = rec.attach(() => (running ? { elapsed, targetRpm: 0 } : null));
    const now = Date.now();
    for (let i = 0; i < 5; i++) {
      elapsed = i;
      pushHr(90 + i, now - (4 - i) * 1000 + 0);
    }
    expect(rec.samples.length).toBe(5);
    running = false;
    elapsed = 99;
    pushHr(95);
    expect(rec.samples.length).toBe(5); // paused / finished: ignored
    off();
    running = true;
    pushHr(96);
    expect(rec.samples.length).toBe(5); // detached
  });
});

describe('HR-based calories (Keytel et al. 2005)', () => {
  it('matches the published male / female equations', () => {
    // male: (-55.0969 + 0.6309*109 + 0.1988*89.7 + 0.2017*45) / 4.184 = 9.70 kcal/min
    expect(keytelKcalPerMin(109, { sex: 'M', weightKg: 89.7, ageYears: 45 })).toBeCloseTo(9.7, 1);
    // female: (-20.4022 + 0.4472*130 - 0.1263*65 + 0.074*30) / 4.184 = 7.59 kcal/min
    expect(keytelKcalPerMin(130, { sex: 'F', weightKg: 65, ageYears: 30 })).toBeCloseTo(7.59, 1);
    expect(keytelKcalPerMin(30, { sex: 'F', weightKg: 150, ageYears: 20 })).toBe(0); // never negative
  });

  it('sums per second, skipping sensor gaps', () => {
    const p = { sex: 'M' as const, weightKg: 90, ageYears: 45 };
    const per = keytelKcalPerMin(110, p);
    const samples = [...Array(600).fill({ hr: 110 }), ...Array(600).fill({ hr: 0 })];
    expect(kcalFromSamples(samples, p)).toBe(Math.round(per * 10));
  });

  it('computes age from an ISO birth date and builds a profile only when complete', () => {
    expect(ageOn('1981-10-25', new Date(2026, 10, 15))).toBe(45);
    expect(ageOn('1981-10-25', new Date(2026, 9, 24))).toBe(44);
    expect(ageOn(null)).toBeNull();
    expect(ageOn('garbage')).toBeNull();
    expect(bodyProfile({ sex: 'M', weightKg: null, birthDate: '1981-10-25' })).toBeNull();
    expect(bodyProfile({ sex: 'M', weightKg: 89.7, birthDate: null })).toBeNull();
    expect(bodyProfile({ sex: 'M', weightKg: 89.7, birthDate: '1981-10-25' }, new Date(2026, 10, 15)))
      .toEqual({ sex: 'M', weightKg: 89.7, ageYears: 45 });
  });

  it('writes the estimate into the TCX <Calories> (strength) instead of 0 kJ', () => {
    const samples = [{ t: 0, w: 0, cad: 0, hr: 110, dist: 0 }];
    const hrTcx = buildTcx({ startEpochMs: T0, seconds: 1, kj: 0, kcal: 412, samples, kind: 'hr' }, 'Strength Train');
    expect(hrTcx).toContain('<Calories>412</Calories>');
    const bikeTcx = buildTcx({ startEpochMs: T0, seconds: 1, kj: 250.4, samples, kind: 'bike' }, 'Ride');
    expect(bikeTcx).toContain('<Calories>250</Calories>');
  });

  it('integrates virtual distance and 1:1 kJ=kcal odometer for SS2K Spin frames', () => {
    resetSpinOdometer();
    pushBike({ dev: 'spin', w: 200, cad: 85, dist: 0, kcal: 0, spd: 0, tgt_w: 200, mode: 1 }, T0);
    pushBike({ dev: 'spin', w: 200, cad: 85, dist: 0, kcal: 0, spd: 0, tgt_w: 200, mode: 1 }, T0 + 1000);
    expect(live.dev).toBe('spin');
    expect(live.spd).toBeGreaterThan(25);
    expect(live.dist).toBeGreaterThan(7);
    expect(live.kcal).toBeCloseTo(0.2, 2); // 200 W * 1 s = 0.2 kJ = 0.2 kcal
  });

  it('integrates Spin virtual odometer even when spd carries stepper Hz and ignores >2s idle gaps', () => {
    resetSpinOdometer();
    pushBike({ dev: 'spin', w: 200, cad: 85, dist: 0, kcal: 0, spd: 3000, tgt_w: 200, mode: 1 }, T0);
    pushBike({ dev: 'spin', w: 200, cad: 85, dist: 0, kcal: 0, spd: 3000, tgt_w: 200, mode: 1 }, T0 + 1000);
    expect(live.spd).toBeGreaterThan(25);
    expect(live.spd).toBeLessThan(60);
    expect(live.dist).toBeGreaterThan(7);
    expect(live.kcal).toBeCloseTo(0.2, 2);
    const distAfter1s = live.dist;
    const kcalAfter1s = live.kcal;
    // >2s gap must not add phantom distance or kcal
    pushBike({ dev: 'spin', w: 200, cad: 85, dist: 0, kcal: 0, spd: 3000, tgt_w: 200, mode: 1 }, T0 + 10_000);
    expect(live.dist).toBe(distAfter1s);
    expect(live.kcal).toBe(kcalAfter1s);
  });

  it('preserves monotonic distance and kcal across a mid-ride bike counter reset to 0', () => {
    const now = Date.now();
    const rec = new Recorder('rec-reset', 'airbike', 'free', 'Free', null, 185);
    pushBike({ dev: 'airbike', w: 200, cad: 55, spd: 28, dist: 0, kcal: 0 }, now);
    rec.onFrame();
    pushBike({ dev: 'airbike', w: 200, cad: 55, spd: 28, dist: 200, kcal: 14 }, now);
    rec.onFrame();
    // Simulate AirBike console sleep/reset back to 0, then climbing again
    pushBike({ dev: 'airbike', w: 180, cad: 50, spd: 25, dist: 0, kcal: 0 }, now);
    rec.onFrame();
    pushBike({ dev: 'airbike', w: 190, cad: 52, spd: 26, dist: 35, kcal: 3 }, now);
    rec.onFrame();
    rec.tick(0, 0, now);
    expect(rec.lastDist).toBe(235);
    expect(rec.lastKcal).toBe(17);
  });

  it('counts Z5 bank at >= 90% HRmax and skips IndexedDB writes when persist is false (Guest Mode)', () => {
    mocks.putMeta.mockClear();
    mocks.putSample.mockClear();
    pushHr(161, T0);
    pushHr(162, T0 + 1000);
    pushHr(165, T0 + 2000);
    const guestRec = new Recorder('guest-1', 'airbike', 'v5x3', 'Guest · AirBike Z5', null, 180, undefined, null, false);
    guestRec.tick(2, 55, T0 + 2000);
    expect(guestRec.z5Seconds).toBe(2); // 162 & 165 (>= 90% of 180), not 161
    const meta = guestRec.finalize();
    expect(meta.seconds).toBe(3);
    expect(mocks.putMeta).not.toHaveBeenCalled();
    expect(mocks.putSample).not.toHaveBeenCalled();
  });

  it('compacts trailing and middle zero-HR idle gaps and recalculates Recorder stats on trimTo', () => {
    clearHrLog();
    mocks.replaceSamples.mockClear();
    const mk = (t: number, hr: number) => ({ t, w: 0, cad: 0, hr, dist: 0, kcal: 0, tr: 0 });

    // Trailing 100s zero-HR idle gap after 30s active lifting -> keep 30s preserves all 30 HR samples
    const trailing = [
      ...Array.from({ length: 30 }, (_, i) => mk(i, 120 + (i % 10))),
      ...Array.from({ length: 100 }, (_, i) => mk(30 + i, 0)),
    ];
    const compactTrail = compactSamplesToDuration(trailing, 30);
    expect(compactTrail).toHaveLength(30);
    expect(compactTrail.every((s, idx) => s.t === idx && s.hr >= 120)).toBe(true);

    // Middle 60s zero-HR break between two 20s active segments -> keep 40s preserves both segments
    const middle = [
      ...Array.from({ length: 20 }, (_, i) => mk(i, 115)),
      ...Array.from({ length: 60 }, (_, i) => mk(20 + i, 0)),
      ...Array.from({ length: 20 }, (_, i) => mk(80 + i, 145)),
    ];
    const compactMid = compactSamplesToDuration(middle, 40);
    expect(compactMid).toHaveLength(40);
    expect(compactMid.slice(0, 20).every((s, idx) => s.t === idx && s.hr === 115)).toBe(true);
    expect(compactMid.slice(20, 40).every((s, idx) => s.t === 20 + idx && s.hr === 145)).toBe(true);

    // Live Recorder.trimTo shrinks 6h back to active duration, updates stats, and continues ticking cleanly
    for (let i = 0; i < 60; i++) pushHr(130, T0 + i * 1000);
    const rec = new Recorder('trim-rec', 'strength', 'strength', 'Upper 1', null, 180);
    rec.tick(300, 0, T0 + 300_000);
    expect(rec.samples.length).toBe(301);
    expect(rec.trimTo(60)).toBe(true);
    expect(rec.samples).toHaveLength(60);
    expect(rec.meta.seconds).toBe(60);
    expect(rec.avgHr).toBe(130);
    expect(rec.meta.maxHr).toBe(130);
    expect(mocks.replaceSamples).toHaveBeenCalledTimes(1);

    pushHr(165, T0 + 301_000); // >= 90% of 180 -> Z5
    rec.tick(60, 0, T0 + 301_000);
    expect(rec.samples).toHaveLength(61);
    expect(rec.samples[60].t).toBe(60);
    expect(rec.samples[60].hr).toBe(165);
    expect(rec.z5Seconds).toBe(1);
    expect(rec.meta.maxHr).toBe(165);
  });

  it('logs prescribed distance, speed, incline, and ACSM kcal for Manual Treadmill across background gaps', () => {
    clearHrLog();
    for (let i = 0; i <= 30; i++) pushHr(122, T0 + i * 1000);
    const rec = new Recorder('man-1', 'treadmill', 'tread-galloway-1-1-20', 'Run Galloway 1:1 (20m)', null, 186);
    rec.manualPaceSource = (tSec) => ({
      spdKmh: (tSec < 15 ? 3.0 : 5.5) * 1.609344,
      inclinePct: 1.0,
      weightKg: 87.2,
    });
    // Simulate a 30s gap where WebView was asleep: single tick fills 0..30 accurately
    rec.tick(30, 0, T0 + 30_000);
    expect(rec.samples).toHaveLength(31);
    expect(rec.samples[0].spd).toBeCloseTo(4.83, 1);
    expect(rec.samples[20].spd).toBeCloseTo(8.85, 1);
    expect(rec.samples[20].inc).toBe(1.0);
    // 16 ticks @ 3.0 mph (0..14 = 15s) + 16 ticks @ 5.5 mph (15..30 = 16s)
    const expectedDist = 15 * (3.0 * 1.609344 / 3.6) + 16 * (5.5 * 1.609344 / 3.6);
    expect(rec.lastDist).toBeCloseTo(expectedDist, 1);
    expect(rec.lastKcal).toBeGreaterThan(2.5);
    const meta = rec.finalize();
    expect(meta.distanceM).toBeCloseTo(expectedDist, 0);
  });

  it('logs Outdoor GPS Run distance, lat/lon/alt, speed, and kcal while omitting treadmill incline', () => {
    clearHrLog();
    pushHr(138, T0);
    pushHr(140, T0 + 1000);
    const rec = new Recorder('gps-run-1', 'treadmill', 'tread-galloway-2-1-25', 'Run Galloway 2:1 (25m)', null, 186);
    rec.meta.outdoor = true;
    rec.gpsWeightKg = 87.2;
    let step = 0;
    rec.gpsSource = () => {
      const idx = step++;
      return {
        lat: 40.345 + idx * 0.00002,
        lon: -74.065 + idx * 0.00002,
        alt: 12 + idx * 0.5,
        dist: idx * 2.5,
        speedMs: 2.5,
        fresh: true,
      };
    };
    rec.tick(1, 0, T0 + 1000);
    expect(rec.samples).toHaveLength(2);
    expect(rec.samples[1].lat).toBeCloseTo(40.34502, 5);
    expect(rec.samples[1].inc).toBeUndefined();
    expect(rec.samples[1].spd).toBeCloseTo(9.0, 1);
    expect(rec.lastDist).toBe(2.5);
    expect(rec.lastKcal).toBeGreaterThan(0.1);
  });

  it('never double-counts distance or kcal when pushTreadmill(manual) and onFrame run alongside manualPaceSource', () => {
    clearHrLog();
    resetTreadmillOdometer();
    const rec = new Recorder('man-nodup', 'treadmill', 'tread-galloway-1-1-20', 'Run Galloway 1:1 (20m)', null, 186);
    const spdKmh = 5.5 * 1.609344; // 8.851392 km/h
    rec.manualPaceSource = () => ({ spdKmh, inclinePct: 1.0, weightKg: 88.5 });
    for (let s = 0; s < 20; s++) {
      const tNow = T0 + s * 1000;
      pushTreadmill({ spdKmh, inclinePct: 1.0, weightKg: 88.5 }, tNow, 'manual');
      rec.onFrame();
      rec.tick(s, 0, tNow);
    }
    expect(rec.samples).toHaveLength(20);
    const expectedDist = 20 * (spdKmh / 3.6); // ~49.17 m (NOT ~98 m!)
    expect(rec.lastDist).toBeCloseTo(expectedDist, 1);
    const avgMph = (rec.lastDist / rec.samples.length) * 2.236936;
    expect(avgMph).toBeCloseTo(5.5, 1);
  });

  it('keeps distance and kcal strictly monotonic across mid-run GPS -> Manual -> GPS source switches', () => {
    clearHrLog();
    const rec = new Recorder('mix-1', 'treadmill', 'tread-galloway-1-1-20', 'Run Galloway 1:1 (20m)', null, 186);
    let gpsDist = 0;
    rec.gpsSource = () => {
      gpsDist += 2.5;
      return { lat: 40.345, lon: -74.065, alt: 10, dist: gpsDist, speedMs: 2.5, fresh: true };
    };
    for (let s = 0; s < 4; s++) rec.tick(s, 0, T0 + s * 1000);
    const distAfterGps = rec.lastDist;
    expect(distAfterGps).toBe(10);

    // Switch mid-run GPS -> Manual
    rec.gpsSource = null;
    const spdKmh = 5.5 * 1.609344; // ~2.459 m/s
    rec.manualPaceSource = () => ({ spdKmh, inclinePct: 1.0, weightKg: 88.5 });
    for (let s = 4; s < 8; s++) rec.tick(s, 0, T0 + s * 1000);
    expect(rec.lastDist).toBeCloseTo(10 + 4 * (spdKmh / 3.6), 1);

    // Switch back Manual -> GPS (seeded from rec.lastDist)
    gpsDist = rec.lastDist;
    rec.manualPaceSource = null;
    rec.gpsSource = () => {
      gpsDist += 2.5;
      return { lat: 40.346, lon: -74.066, alt: 12, dist: gpsDist, speedMs: 2.5, fresh: true };
    };
    for (let s = 8; s < 10; s++) rec.tick(s, 0, T0 + s * 1000);

    for (let i = 1; i < rec.samples.length; i++) {
      expect(rec.samples[i].dist).toBeGreaterThanOrEqual(rec.samples[i - 1].dist);
      expect(rec.samples[i].kcal).toBeGreaterThanOrEqual(rec.samples[i - 1].kcal);
    }
  });

  it('resets lastRawDist/lastRawKcal on Manual/GPS ticks so switching to Smart never jumps distance', () => {
    clearHrLog();
    resetTreadmillOdometer();
    // Seed a pre-existing live odometer before switching to Manual
    pushTreadmill({ spdKmh: 8.85, inclinePct: 1.0, weightKg: 88.5 }, T0 - 5000, 'ble');
    live.dist = 500;
    live.kcal = 40;

    const rec = new Recorder('mix-smart', 'treadmill', 'tread-free', 'Free Run', null, 186);
    const spdKmh = 5.0 * 1.609344;
    rec.manualPaceSource = () => ({ spdKmh, inclinePct: 0, weightKg: 88.5 });
    for (let s = 0; s < 4; s++) rec.tick(s, 0, T0 + s * 1000);
    const distAfterMan = rec.lastDist;

    // Switch mid-run Manual -> Smart where live.dist is already 500m
    rec.manualPaceSource = null;
    live.bikeAt = T0 + 4000;
    live.dist = 500;
    live.kcal = 40;
    rec.tick(4, 0, T0 + 4000);
    expect(rec.lastDist).toBeCloseTo(distAfterMan, 2);

    // Next Smart odometer delta (+5m, +0.5 kcal) adds cleanly from distAfterMan
    live.bikeAt = T0 + 5000;
    live.dist = 505;
    live.kcal = 40.5;
    rec.tick(5, 0, T0 + 5000);
    expect(rec.lastDist).toBeCloseTo(distAfterMan + 5, 2);
    expect(rec.lastKcal).toBeGreaterThan(0.5);
  });
});
