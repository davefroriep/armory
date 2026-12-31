import { beforeEach, describe, expect, it, vi } from 'vitest';

const dbMocks = vi.hoisted(() => ({
  getMeta: vi.fn().mockResolvedValue(undefined),
  getSamples: vi.fn().mockResolvedValue([]),
  putMeta: vi.fn(),
  putSample: vi.fn(),
  putSamples: vi.fn(),
  replaceSamples: vi.fn(),
}));
vi.mock('../src/store/db', () => dbMocks);

import {
  clearHrLog, live, pushTreadmill, resetTreadmillOdometer, setTreadmillPackKg,
} from '../src/ble/telemetry';
import {
  computeRuckAerobicStats, computeRuckHudModel, computeRuckMileSplits, computeRuckVertGainFt,
  pandolfKcalPerMin,
} from '../src/domain/ruckHud';
import { build20261206RuckRepair } from '../src/intervals/calendar';
import { DEFAULT_RUCK_TARGET, formatRuckTarget, type RuckTarget } from '../src/domain/ruckTarget';
import { HrInclineController } from '../src/domain/hrIncline';
import { WALLBOARD_HTML } from '../src/wallboard/page';
import { buildWallboardSnapshot } from '../src/wallboard/snapshot';
import { DEFAULTS } from '../src/store/settings';
import { Recorder } from '../src/workout/recorder';
import { buildCardioShareModel } from '../src/workout/share';
import type { Sample, WorkoutMeta } from '../src/types';

const T0 = 1_800_000_000_000;

describe('Pandolf load-carriage kcal & SmartTread integration', () => {
  beforeEach(() => {
    clearHrLog();
    resetTreadmillOdometer();
    setTreadmillPackKg(0);
  });

  it('computes Pandolf kcal/min accurately across speed, grade, and pack weight', () => {
    expect(pandolfKcalPerMin({ bodyKg: 88.5, packKg: 15.88, spdKmh: 0, inclinePct: 4 })).toBe(0);
    const flatNoPack = pandolfKcalPerMin({ bodyKg: 88.5, packKg: 0, spdKmh: 5.15, inclinePct: 0 });
    const flat35Lb = pandolfKcalPerMin({ bodyKg: 88.5, packKg: 15.88, spdKmh: 5.15, inclinePct: 0 });
    const climb35Lb = pandolfKcalPerMin({ bodyKg: 88.5, packKg: 15.88, spdKmh: 5.15, inclinePct: 8 });
    expect(flatNoPack).toBeGreaterThan(4.5);
    expect(flat35Lb).toBeGreaterThan(flatNoPack + 0.75);
    expect(climb35Lb).toBeGreaterThan(flat35Lb + 4.0);
  });

  it('uses Pandolf equation in pushTreadmill when packKg is active', () => {
    setTreadmillPackKg(0);
    for (let i = 0; i <= 60; i++) {
      pushTreadmill({ spdKmh: 5.15, inclinePct: 6.0, weightKg: 88.5 }, T0 + i * 1000);
    }
    const noPackKcal = live.kcal;

    resetTreadmillOdometer();
    setTreadmillPackKg(35 * 0.45359237);
    for (let i = 0; i <= 60; i++) {
      pushTreadmill({ spdKmh: 5.15, inclinePct: 6.0, weightKg: 88.5 }, T0 + 100_000 + i * 1000);
    }
    const packKcal = live.kcal;
    expect(packKcal).toBeGreaterThan(noPackKcal * 1.15);
    expect(live.dist).toBeCloseTo((5.15 / 3.6) * 60, 1);
  });

  it('re-integrates Pandolf kcal during native telemetry gap repair', () => {
    const rec = new Recorder('rk1', 'treadmill', 'ruck', 'Ruck · 35 lb · Indoor', null, 180);
    rec.tick(0, 0, T0);
    rec.tick(10, 0, T0 + 10_000);
    const bike = Array.from({ length: 11 }, (_, i) => ({
      secMs: T0 + i * 1000,
      dev: 'treadmill' as const,
      w: 0,
      cad: 114,
      spd: 5.15,
      inc: 6.0,
      dist: i * 1.43,
      kcal: 0,
    }));
    const hr = Array.from({ length: 11 }, (_, i) => ({ at: T0 + i * 1000, hr: 132 }));
    const repaired = rec.applyNativeTelemetry({ hr, bike }, 88.5, 35 * 0.45359237);
    expect(repaired).toBeGreaterThan(0);
    expect(rec.lastKcal).toBeGreaterThan(1.4);
    expect(rec.lastDist).toBeGreaterThan(12);
  });
});

describe('Ruck vertical gain, mile splits & aerobic stats', () => {
  it('computes indoor treadmill vert gain from incline & distance', () => {
    const samples: Sample[] = Array.from({ length: 101 }, (_, i) => ({
      t: i,
      w: 0,
      cad: 114,
      hr: 128,
      dist: i * 10, // 1000 m total
      kcal: i * 0.1,
      tr: 0,
      spd: 5.0,
      inc: 10.0, // 10% grade -> 100 m gain = 328 ft
    }));
    expect(computeRuckVertGainFt(samples)).toBe(328);
  });

  it('filters outdoor GPS altitude jitter below 2m threshold', () => {
    const samples: Sample[] = [
      { t: 0, w: 0, cad: 0, hr: 120, dist: 0, kcal: 0, tr: 0, alt: 10.0 },
      { t: 1, w: 0, cad: 0, hr: 120, dist: 2, kcal: 0, tr: 0, alt: 11.2 }, // jitter < 2m -> ignored
      { t: 2, w: 0, cad: 0, hr: 120, dist: 4, kcal: 0, tr: 0, alt: 10.1 },
      { t: 3, w: 0, cad: 0, hr: 120, dist: 6, kcal: 0, tr: 0, alt: 15.0 }, // +5.0m -> +16 ft
    ];
    expect(computeRuckVertGainFt(samples)).toBe(16);
  });

  it('extracts mile splits and computes Z2 HR % + aerobic drift', () => {
    const samples: Sample[] = [];
    for (let i = 0; i < 2005; i++) {
      // ~1.61 m/s (~3.6 mph) -> crosses 1 mile around t=1000 and 2 miles around t=2000
      samples.push({
        t: i,
        w: 0,
        cad: 118,
        hr: i < 1000 ? 124 : 132, // inside 60-75% of 180 (108..135)
        dist: i * 1.61,
        kcal: i * 0.15,
        tr: 0,
        spd: 5.8,
        inc: 2.0,
      });
    }
    const splits = computeRuckMileSplits(samples);
    expect(splits).toHaveLength(2);
    expect(splits[0].mile).toBe(1);
    expect(splits[0].paceSec).toBe(1000);
    expect(splits[0].avgInc).toBe(2.0);
    const aero = computeRuckAerobicStats(samples, 180);
    expect(aero.z2HrPct).toBe(100);
    expect(aero.hrDriftPct).toBeGreaterThan(4);

    // Custom HR band (120–130): first half (124) is in band, second half (132) is above
    const customAero = computeRuckAerobicStats(samples, 180, { minBpm: 120, maxBpm: 130 });
    expect(customAero.z2HrPct).toBe(50);
  });
});

describe('Ruck HUD view model, share card & TV Wallboard', () => {
  it('computes Indoor Ruck cockpit state with speed corridor, grade check & goal ETA', () => {
    const target: RuckTarget = {
      ...DEFAULT_RUCK_TARGET,
      mode: 'indoor',
      minutes: 0,
      miles: 2,
      packLb: 35,
      targetMph: 3.2,
      targetIncline: 4.0,
    };
    const m = computeRuckHudModel({
      target,
      bodyWeightKg: 88.5,
      state: 'running',
      elapsedSec: 600,
      mph: 3.2,
      liveIncline: 2.0,
      bikeFresh: true,
      distM: 1609.344, // 1.00 mi done -> 50%
      cadenceSpm: 112,
      gpsStatus: 'idle',
      gpsAccM: null,
      vertGainFt: 120,
      z2HrPct: 88,
      lastSplit: { mile: 1, paceSec: 1125, paceText: '18:45', avgHr: 128, avgInc: 4.0 },
    });
    expect(m.bwPct).toBe(18);
    expect(m.heroVal).toBe('3.2');
    expect(m.statusText).toBe('✓ ON PACE');
    expect(m.statusLevel).toBe('ok');
    expect(m.pillB).toBe('SET 4.0% GRADE');
    expect(m.pillBState).toBe('warn');
    expect(m.goalPct).toBeCloseTo(50, 1);
    expect(m.coachRightVal).toBe('50%');
    expect(m.etaText).toMatch(/^ETA /);
    expect(m.gauge.off).toBe(false);
    expect(formatRuckTarget(target)).toContain('3.2 mph @ 4.0%');

    // When HR Auto-Incline is active, pillB displays live grade without nagging SET GRADE
    const hrCtrl = new HrInclineController({ enabled: true, minBpm: 120, maxBpm: 135 }, 5.5);
    hrCtrl.resetSession(5.5, 5.5, T0);
    let hrTick = hrCtrl.tick({
      nowMs: T0 + 1000,
      running: true,
      phaseEligible: true,
      autoTreadOnline: true,
      bikeFresh: true,
      liveMph: 3.2,
      liveInclinePct: 5.5,
      hrBpm: 128,
      hrFresh: true,
    });
    // Early tick (< 25s HR buffer) surfaces HR building message cleanly
    const mHrWarm = computeRuckHudModel({
      target: { ...target, hrAuto: true, hrMin: 120, hrMax: 135 },
      bodyWeightKg: 88.5,
      state: 'running',
      elapsedSec: 10,
      mph: 3.2,
      liveIncline: 4.5,
      bikeFresh: true,
      distM: 100,
      cadenceSpm: 112,
      gpsStatus: 'idle',
      gpsAccM: null,
      vertGainFt: 5,
      z2HrPct: 92,
      lastSplit: null,
      effectiveIncline: 5.5,
      hrAutoStatus: hrTick.status,
    });
    expect(mHrWarm.pillB).toBe('5.5% GRADE');
    expect(mHrWarm.coachMeta).toContain('60s HR average');

    // Steady in-zone after 240s shows % in target HR band cleanly
    for (let s = 2; s <= 240; s++) {
      hrTick = hrCtrl.tick({
        nowMs: T0 + s * 1000,
        running: true,
        phaseEligible: true,
        autoTreadOnline: true,
        bikeFresh: true,
        liveMph: 3.2,
        liveInclinePct: 5.5,
        hrBpm: 128,
        hrFresh: true,
      });
    }
    const mHr = computeRuckHudModel({
      target: { ...target, hrAuto: true, hrMin: 120, hrMax: 135 },
      bodyWeightKg: 88.5,
      state: 'running',
      elapsedSec: 600,
      mph: 3.2,
      liveIncline: 4.5,
      bikeFresh: true,
      distM: 1609.344,
      cadenceSpm: 112,
      gpsStatus: 'idle',
      gpsAccM: null,
      vertGainFt: 120,
      z2HrPct: 92,
      lastSplit: null,
      effectiveIncline: 5.5,
      hrAutoStatus: hrTick.status,
    });
    expect(mHr.pillB).toBe('5.5% GRADE');
    expect(mHr.pillBState).toBe('idle');
    expect(mHr.coachMeta).toContain('In-band 92%');
    expect(formatRuckTarget({ ...target, hrAuto: true, hrMin: 120, hrMax: 135 })).toContain('HR 120–135');
    expect(WALLBOARD_HTML).toContain('.cw-gate.info');
  });

  it('builds Indoor Ruck share model with distance, vert gain and INDOOR RUCK badge', () => {
    const meta: WorkoutMeta = {
      id: 'rk_share',
      equipment: 'treadmill',
      programId: 'ruck',
      name: 'Ruck · 35 lb · Indoor',
      startEpochMs: T0,
      status: 'saved',
      seconds: 1800,
      kj: 0,
      avgW: 0,
      maxW: 0,
      avgHr: 130,
      maxHr: 144,
      rpe: 6,
      eventId: null,
      upload: 'done',
      patched: true,
      activityId: 'i99',
      lastError: null,
      notes: 'Pack weight: 35 lb · Indoor SmartTread',
    };
    const samples: Sample[] = Array.from({ length: 1800 }, (_, i) => ({
      t: i,
      w: 0,
      cad: 116,
      hr: 130,
      dist: i * 1.43,
      kcal: i * 0.16,
      tr: 0,
      spd: 5.15,
      inc: 6.0,
    }));
    const model = buildCardioShareModel({ meta, samples, ftp: 182, hrMax: 180 });
    expect(model.isIndoorRuck).toBe(true);
    expect(model.badge).toBe('INDOOR RUCK · 35 LB');
    expect(model.vertGainFt).toBeGreaterThan(450);
    expect(model.avgInclinePct).toBe(6);
    expect(model.kcal).toBeGreaterThan(250);
  });

  it('includes Ruck Coach Wallboard HUD template & Standby Ruck completion support', () => {
    expect(WALLBOARD_HTML).toContain('.pill.ruck');
    expect(WALLBOARD_HTML).toContain('RUCK COACH');
    expect(WALLBOARD_HTML).toContain('cw-ruck-splits');

    const standby = buildWallboardSnapshot({
      now: T0,
      settings: DEFAULTS,
      unit: 'lb',
      hr: { bpm: 0, fresh: false, recentPoints: [] },
      voice: { listening: false, armed: false, wakeWord: 'jarvis', banner: null, cursor: null },
      camera: null,
      clipOf: () => null,
      cardioSnap: null,
      holdSnap: null,
      replaySnap: null,
      activeSession: undefined,
      elapsedSec: 0,
      rest: null,
      todayItems: [],
      finishedTodayLifts: [],
      finishedTodayCardio: [{
        id: 'rk_done',
        equipment: 'strength',
        programId: 'ruck',
        name: 'Ruck · 35 lb',
        startEpochMs: T0,
        status: 'saved',
        seconds: 1800,
        kj: 0,
        avgW: 0,
        maxW: 0,
        avgHr: 128,
        maxHr: 140,
        rpe: 6,
        eventId: null,
        upload: 'done',
        patched: true,
        activityId: null,
        lastError: null,
        distanceM: 3218.7,
      }],
      routines: [],
      exOf: (id) => ({ id, name: id, equip: 'other', type: 'weight', primary: [], secondary: [] }),
      e1rmOf: () => null,
      prevOf: () => null,
    });
    expect(standby.standby?.completedItems).toHaveLength(1);
    expect(standby.standby!.completedItems![0].equipmentLabel).toBe('Ruck');
    expect(standby.standby!.completedItems![0].summary).toContain('2.00 mi');
  });

  it('reconstructs Dec 6 indoor ruck (mxcjwdhp3tgh) from T101 console + preserves Polar H10 HR idempotently', () => {
    const raw: Sample[] = Array.from({ length: 1801 }, (_, i) => ({
      t: i,
      w: 0,
      cad: 0,
      hr: i === 1200 ? 114 : Math.round(88 + (i / 1800) * 18),
      dist: 0,
      kcal: 0,
      tr: 0,
    }));
    const repaired = build20261206RuckRepair(raw);
    expect(repaired.samples).toHaveLength(1886);
    expect(repaired.samples[0].t).toBe(0);
    expect(repaired.samples[1885].t).toBe(1885);
    expect(repaired.distanceM).toBeCloseTo(2655.42, 1);
    expect(computeRuckVertGainFt(repaired.samples)).toBe(87);
    const splits = computeRuckMileSplits(repaired.samples);
    expect(splits).toHaveLength(1);
    expect(splits[0].paceSec).toBe(1200);
    expect(splits[0].avgInc).toBe(1.0);
    expect(Math.round(repaired.kcal)).toBe(214);
    expect(repaired.samples.every((s) => s.hr >= 73)).toBe(true);
    expect(repaired.samples[85].hr).toBe(raw[0].hr);
    expect(repaired.samples[1885].hr).toBe(raw[1800].hr);
    expect(repaired.samples[1315].spd).toBeCloseTo(3.0 * 1.609344, 4);
    expect(repaired.samples[1316].spd).toBeCloseTo(3.5 * 1.609344, 4);

    // Idempotent second pass preserves already-repaired samples identically
    const second = build20261206RuckRepair(repaired.samples);
    expect(second.samples).toHaveLength(1886);
    expect(second.distanceM).toBeCloseTo(repaired.distanceM, 2);
    expect(second.maxHr).toBe(repaired.maxHr);
  });
});
