import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ putMeta: vi.fn(), putSample: vi.fn(), putSamples: vi.fn(), replaceSamples: vi.fn() }));
vi.mock('../src/store/db', () => mocks);

import {
  clearHrLog, hrAtTime, live, mergeNativeHr, pushBike, pushHr, pushTreadmill,
  resetSpinOdometer, resetTreadmillOdometer,
} from '../src/ble/telemetry';
import type { NativeTelemetryBatch } from '../src/native/service';
import { Recorder } from '../src/workout/recorder';

const T0 = 1_800_000_000_000;

describe('mergeNativeHr', () => {
  beforeEach(() => {
    clearHrLog();
    live.hr = 0;
    live.hrAt = 0;
  });

  it('merges native beats chronologically across a 7m 48s background gap and deduplicates', () => {
    for (let s = 0; s < 10; s++) pushHr(118 + s, T0 + s * 1000);
    // Resume after 468s freeze
    for (let s = 478; s < 485; s++) pushHr(138, T0 + s * 1000);
    expect(hrAtTime(T0 + 250_000)).toBe(0);

    const nativePts = [];
    for (let s = 8; s < 480; s++) {
      nativePts.push({ at: T0 + s * 1000 + 50, hr: 125 + (s % 15) });
    }
    const added = mergeNativeHr(nativePts);
    expect(added).toBeGreaterThan(460);
    expect(hrAtTime(T0 + 250_000)).toBe(125 + (250 % 15));
    expect(hrAtTime(T0 + 478_000)).toBe(138); // existing live beat kept over duplicate within 250ms
  });
});

describe('Recorder.applyNativeTelemetry', () => {
  beforeEach(() => {
    clearHrLog();
    resetSpinOdometer();
    resetTreadmillOdometer();
    live.hr = 0;
    live.hrAt = 0;
    live.bikeAt = 0;
  });

  it('repairs a 468s background Spin gap (HR=0 & frozen 128W/92rpm) and re-integrates distance/kcal', () => {
    const rec = new Recorder('spin1', 'spin', 'spin-z2', 'Spin Bike Z2', null, 180);
    rec.meta.startEpochMs = T0;
    const onGap = vi.fn();
    rec.onGapDetected = onGap;

    // 10s live foreground before minimizing
    for (let s = 0; s < 10; s++) {
      pushHr(115, T0 + s * 1000);
      pushBike({ dev: 'spin', w: 100, cad: 82, dist: 0, kcal: 0, spd: 0 }, T0 + s * 1000);
      rec.onFrame();
      rec.tick(s, 82, T0 + s * 1000);
    }
    expect(onGap).not.toHaveBeenCalled();

    // 468s background freeze -> WebView throttled, then resumes at t = 478s with a single 128W/92rpm frame
    const resumeMs = T0 + 478_000;
    pushHr(142, resumeMs);
    pushBike({ dev: 'spin', w: 128, cad: 92, dist: 0, kcal: 0, spd: 0 }, resumeMs);
    rec.onFrame();
    rec.tick(478, 85, resumeMs);

    expect(onGap).toHaveBeenCalledTimes(1);
    expect(rec.samples[200].hr).toBe(0);
    expect(rec.samples[200].w).toBe(128);

    // 5s more live after resume
    for (let s = 479; s <= 483; s++) {
      const ms = T0 + s * 1000;
      pushHr(143, ms);
      pushBike({ dev: 'spin', w: 130, cad: 85, dist: 0, kcal: 0, spd: 0 }, ms);
      rec.onFrame();
      rec.tick(s, 85, ms);
    }

    const nativeBatch: NativeTelemetryBatch = { hr: [], bike: [] };
    for (let s = 10; s <= 478; s++) {
      const ms = T0 + s * 1000;
      const w = s < 300 ? 105 : 132;
      const cad = s < 300 ? 84 : 88;
      nativeBatch.hr.push({ at: ms, hr: 122 + (s % 12) });
      nativeBatch.bike.push({ secMs: ms, dev: 'spin', w, cad, spd: 0, inc: 0, dist: 0, kcal: 0 });
    }

    const repaired = rec.applyNativeTelemetry(nativeBatch);
    expect(repaired).toBe(468);
    expect(rec.samples[100].hr).toBe(122 + (100 % 12));
    expect(rec.samples[100].w).toBe(105);
    expect(rec.samples[100].cad).toBe(84);
    expect(rec.samples[400].w).toBe(132);
    expect(rec.samples[400].cad).toBe(88);
    expect(rec.samples[483].w).toBe(130);
    expect(rec.avgHr).toBeGreaterThan(120);
    expect(rec.lastDist).toBeGreaterThan(3000);
    expect(rec.lastKcal).toBeGreaterThan(50);
  });

  it('repairs Treadmill speed/incline/cadence/HR and preserves ACSM distance/kcal', () => {
    const rec = new Recorder('tr1', 'treadmill', 'tread-galloway-30-90', 'Galloway', null, 180);
    rec.meta.startEpochMs = T0;

    for (let s = 0; s < 5; s++) {
      const ms = T0 + s * 1000;
      pushHr(110, ms);
      pushTreadmill({ spdKmh: 4.8, inclinePct: 1.0, cadenceSpm: 115, weightKg: 88.5 }, ms);
      rec.onFrame();
      rec.tick(s, 0, ms);
    }

    const resumeMs = T0 + 35_000;
    pushHr(148, resumeMs);
    pushTreadmill({ spdKmh: 8.0, inclinePct: 2.0, cadenceSpm: 162, weightKg: 88.5 }, resumeMs);
    rec.onFrame();
    rec.tick(35, 0, resumeMs);

    const nativeBatch: NativeTelemetryBatch = { hr: [], bike: [] };
    for (let s = 5; s <= 35; s++) {
      const ms = T0 + s * 1000;
      nativeBatch.hr.push({ at: ms, hr: 135 });
      nativeBatch.bike.push({ secMs: ms, dev: 'treadmill', w: 0, cad: 158, spd: 8.2, inc: 1.5, dist: 0, kcal: 0 });
    }
    const repaired = rec.applyNativeTelemetry(nativeBatch, 88.5);
    expect(repaired).toBe(30);
    expect(rec.samples[20]).toMatchObject({ hr: 135, spd: 8.2, inc: 1.5, cad: 158 });
    expect(rec.samples[35].dist).toBeGreaterThan(60);
    expect(rec.samples[35].kcal).toBeGreaterThan(3);
  });

  it('repairs Strength / Outdoor Ruck HR=0 gaps without touching machine fields', () => {
    const rec = new Recorder('str1', 'strength', 'strength', 'Upper 1', null, 180);
    rec.meta.startEpochMs = T0;
    pushHr(112, T0);
    rec.tick(0, 0, T0);
    // 60s background rest
    pushHr(98, T0 + 60_000);
    rec.tick(60, 0, T0 + 60_000);
    expect(rec.samples[30].hr).toBe(0);

    const nativeBatch: NativeTelemetryBatch = {
      hr: Array.from({ length: 61 }, (_, s) => ({ at: T0 + s * 1000, hr: 105 })),
      bike: [],
    };
    const repaired = rec.applyNativeTelemetry(nativeBatch);
    expect(repaired).toBe(59);
    expect(rec.samples[30].hr).toBe(105);
    expect(rec.samples[30].w).toBe(0);
  });

  it('repairs foreground Treadmill speed=0 gaps when NativeTelemetryTap captured live speed', () => {
    const rec = new Recorder('tr_fg', 'treadmill', 'tread-galloway-30-90', 'Galloway', null, 180);
    rec.meta.startEpochMs = T0;

    // 5s live foreground
    for (let s = 0; s < 5; s++) {
      const ms = T0 + s * 1000;
      pushHr(104, ms);
      pushTreadmill({ spdKmh: 4.83, inclinePct: 1.0, cadenceSpm: 120, weightKg: 88.5 }, ms);
      rec.onFrame();
      rec.tick(s, 0, ms);
    }

    // 5s foreground BLE stall (live.bikeAt stuck at T0 + 0, ticker keeps running at 1 Hz so backfilled is NOT set; >= 4s stale -> spd=0)
    live.bikeAt = T0;
    for (let s = 5; s < 10; s++) {
      const ms = T0 + s * 1000;
      pushHr(108, ms);
      rec.tick(s, 0, ms);
    }
    expect(rec.samples[7].spd).toBe(0);

    const nativeBatch: NativeTelemetryBatch = {
      hr: [],
      bike: [
        { secMs: T0 + 5000, dev: 'treadmill', w: 0, cad: 140, spd: 8.05, inc: 1.0, dist: 0, kcal: 0 },
        { secMs: T0 + 6000, dev: 'treadmill', w: 0, cad: 142, spd: 8.05, inc: 1.0, dist: 0, kcal: 0 },
        { secMs: T0 + 7000, dev: 'treadmill', w: 0, cad: 144, spd: 8.05, inc: 1.0, dist: 0, kcal: 0 },
        { secMs: T0 + 8000, dev: 'treadmill', w: 0, cad: 145, spd: 8.05, inc: 1.0, dist: 0, kcal: 0 },
        { secMs: T0 + 9000, dev: 'treadmill', w: 0, cad: 145, spd: 8.05, inc: 1.0, dist: 0, kcal: 0 },
      ],
    };

    const repaired = rec.applyNativeTelemetry(nativeBatch, 88.5);
    expect(repaired).toBe(5);
    expect(rec.samples[7].spd).toBe(8.05);
    expect(rec.samples[7].cad).toBe(144);
    expect(rec.samples[9].dist).toBeGreaterThan(10);
  });
});
