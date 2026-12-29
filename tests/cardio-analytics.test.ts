import { describe, expect, it } from 'vitest';
import {
  classifyIntervalsModality,
  computeModalityPrs,
  computeModalityWeekly,
  computeProgramProgressions,
  extractSampleMetrics,
  mergeCardioHistory,
  parsePackLb,
  parseWorkAvgWatts,
} from '../src/domain/cardioAnalytics';
import type { IntervalsActivityFull } from '../src/intervals/api';
import { parentHash } from '../src/nav';
import type { Sample, WorkoutMeta } from '../src/types';

function makeMeta(over: Partial<WorkoutMeta>): WorkoutMeta {
  return {
    id: 'm1',
    equipment: 'airbike',
    programId: 'v5x3',
    name: 'AirBike Z5 — Classic VO2 5×3',
    startEpochMs: Date.parse('2026-12-17T17:55:33'),
    status: 'saved',
    seconds: 1800,
    kj: 346,
    avgW: 192,
    maxW: 365,
    avgHr: 145,
    maxHr: 174,
    rpe: 7,
    eventId: null,
    upload: 'done',
    patched: true,
    activityId: 'i224241510',
    lastError: null,
    ...over,
  };
}

describe('cardioAnalytics helpers', () => {
  it('parses work-rep average watts and ruck pack weight cleanly', () => {
    expect(parseWorkAvgWatts('Armory Fit • Reps 262W@155 · 266W@165 · 277W@171 · 277W@173 · 278W@174')).toBe(272);
    expect(parseWorkAvgWatts('No rep summary')).toBeNull();
    expect(parsePackLb('Ruck · 35 lb · Outdoor')).toBe(35);
    expect(parsePackLb('Outdoor Ruck · 20lb')).toBe(20);
    expect(parsePackLb('Indoor Ruck')).toBeNull();
  });

  it('extracts 1 Hz max RPM, max MPH, Z5 bank, vert, and kcal from samples', () => {
    const samples: Sample[] = [
      { t: 0, w: 120, cad: 45, hr: 130, dist: 10, kcal: 1, tr: 45, spd: 5.0 * 1.609344, inc: 4.0 },
      { t: 1, w: 380, cad: 64, hr: 172, dist: 20, kcal: 4, tr: 58, spd: 5.8 * 1.609344, inc: 4.0 },
      { t: 2, w: 260, cad: 56, hr: 176, dist: 30, kcal: 9, tr: 58, spd: 5.5 * 1.609344, inc: 4.0 },
    ];
    const m = extractSampleMetrics(samples, 186);
    expect(m.maxRpm).toBe(64);
    expect(m.avgRpm).toBe(55);
    expect(m.maxMph).toBe(5.8);
    expect(m.z5Sec).toBe(2);
    expect(m.kcal).toBe(9);
    expect(m.vertFt).toBeGreaterThanOrEqual(0);
  });

  it('merges local + Intervals history, drops Samsung Watch duplicates within ±5m, and separates Ruck/Spin/Run/AirBike', () => {
    const localMetas: WorkoutMeta[] = [
      makeMeta({
        id: 'ab-dec17',
        activityId: 'i224241510',
        notes: 'Armory Fit • Reps 262W@155 · 266W@165 · 277W@171 · 277W@173 · 278W@174',
      }),
      makeMeta({
        id: 'ruck-out',
        equipment: 'strength',
        programId: 'ruck',
        name: 'Ruck · 35 lb',
        startEpochMs: Date.parse('2026-12-14T10:00:00'),
        seconds: 3600,
        avgW: 0,
        maxW: 0,
        avgHr: 122,
        maxHr: 138,
        distanceM: 4828,
        outdoor: true,
        activityId: null,
      }),
      makeMeta({
        id: 'lift-skip',
        equipment: 'strength',
        programId: 'lower-1',
        name: 'Lower 1',
        activityId: 'i-lift',
      }),
    ];

    const smMap = new Map([
      ['ab-dec17', { maxRpm: 63, avgRpm: 50, maxMph: null, vertFt: 0, z5Sec: 340, kcal: 346 }],
      ['ruck-out', { maxRpm: null, avgRpm: null, maxMph: 3.4, vertFt: 245, z5Sec: 0, kcal: 510 }],
    ]);

    const intervals: IntervalsActivityFull[] = [
      {
        id: 'i224241510',
        type: 'VirtualRide',
        name: 'AirBike Z5 — Classic VO2 5×3',
        start_date_local: '2026-12-17T17:55:33',
        source: 'UPLOAD',
        moving_time: 1800,
        icu_average_watts: 192,
        icu_weighted_avg_watts: 229,
        average_heartrate: 145,
        max_heartrate: 174,
        calories: 346,
      },
      // Duplicate Samsung Watch ride 10s later -> must be filtered out
      {
        id: 'i224243824',
        type: 'VirtualRide',
        name: 'Afternoon Virtual Ride',
        start_date_local: '2026-12-17T17:55:43',
        source: 'OAUTH_CLIENT',
        moving_time: 1812,
        average_heartrate: 146,
        max_heartrate: 176,
        calories: 332,
      },
      // Older Intervals-only AirBike 5x3
      {
        id: 'i-dec02',
        type: 'VirtualRide',
        name: 'AirBike Z5 — Classic VO2 5×3',
        start_date_local: '2026-12-02T17:12:00',
        source: 'UPLOAD',
        moving_time: 1800,
        icu_average_watts: 187,
        icu_weighted_avg_watts: 220,
        average_heartrate: 157,
        max_heartrate: 186,
        calories: 336,
        description: 'Armory Fit • Reps 257W@168 · 261W@177 · 264W@180 · 264W@186 · 261W@181',
      },
      // Pre-Armory Bowflex ride -> classified under 'spin'
      {
        id: 'i-bowflex',
        type: 'VirtualRide',
        name: 'Bowflex C7 Z2',
        start_date_local: '2026-10-20T18:00:00',
        source: 'OAUTH_CLIENT',
        moving_time: 2700,
        icu_average_watts: 129,
        average_heartrate: 125,
        max_heartrate: 136,
        calories: 310,
      },
      // Strength workout -> ignored by cardio analytics
      {
        id: 'i-lift',
        type: 'WeightTraining',
        name: 'Lower 1',
        start_date_local: '2026-12-15T18:00:00',
      },
    ];

    const merged = mergeCardioHistory({ localMetas, sampleMetricsById: smMap, intervalsActivities: intervals, hrMax: 186 });
    expect(merged.some((r) => r.activityId === 'i224243824')).toBe(false);
    expect(merged.map((r) => r.modality)).toEqual(['airbike', 'ruck', 'airbike', 'spin']);

    const dec17 = merged[0];
    expect(dec17.source).toBe('merged');
    expect(dec17.maxRpm).toBe(63);
    expect(dec17.maxW).toBe(365);
    expect(dec17.npW).toBe(229);
    expect(dec17.workAvgW).toBe(272);

    const ruck = merged[1];
    expect(ruck.packLb).toBe(35);
    expect(ruck.vertFt).toBe(245);

    const prsAb = computeModalityPrs(merged, 'airbike');
    expect(prsAb.find((t) => t.id === 'max-w')?.value).toBe('365 W');
    expect(prsAb.find((t) => t.id === 'max-rpm')?.value).toBe('63 RPM');
    expect(prsAb.find((t) => t.id === 'max-hr')?.value).toBe('186 bpm');

    const prsSpin = computeModalityPrs(merged, 'spin');
    expect(prsSpin.find((t) => t.id === 'ef')?.value).toBe('1.03');

    const prsRuck = computeModalityPrs(merged, 'ruck');
    expect(prsRuck.find((t) => t.id === 'pack')?.value).toBe('35 lb');
    expect(prsRuck.find((t) => t.id === 'vert')?.value).toBe('+245 ft');

    const progs = computeProgramProgressions(merged, 'airbike');
    expect(progs).toHaveLength(1);
    expect(progs[0].programKey).toBe('v5x3');
    expect(progs[0].count).toBe(2);
    expect(progs[0].deltaText).toBe('+11 W · −12 bpm vs prev');

    const wk = computeModalityWeekly(merged, 'airbike', 0, Date.parse('2026-12-17T20:00:00'));
    expect(wk.sessionsCount).toBe(1);
    expect(wk.stat3Label).toBe('Z5 BANK');
    expect(wk.bars).toHaveLength(12);
  });

  it('routes classifyIntervalsModality and parentHash for History/Progress cleanly', () => {
    expect(classifyIntervalsModality({ id: '1', type: 'VirtualRun', name: 'Run Galloway 1:1 (20m)' })).toBe('treadmill');
    expect(classifyIntervalsModality({ id: '2', type: 'Walk', name: 'Ruck · 35 lb' })).toBe('ruck');
    expect(classifyIntervalsModality({ id: '3', type: 'WeightTraining', name: 'Upper 1' })).toBeNull();

    expect(parentHash('#/airbike/history')).toBe('#/airbike');
    expect(parentHash('#/treadmill/history')).toBe('#/treadmill');
    expect(parentHash('#/treadmill/progress')).toBe('#/treadmill');
    expect(parentHash('#/spin/history')).toBe('#/spin');
    expect(parentHash('#/airbike/w/abc123')).toBe('#/airbike/history');
    expect(parentHash('#/spin/w/abc123')).toBe('#/spin/history');
    expect(parentHash('#/treadmill/w/abc123')).toBe('#/treadmill/history');
    expect(parentHash('#/strength/hr/w/abc123')).toBe('#/strength/hr/history');
    expect(parentHash('#/strength/hr/history')).toBe('#/strength/hr');
    expect(parentHash('#/strength/hr/progress')).toBe('#/strength/hr');
  });
});
