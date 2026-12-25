import { describe, expect, it } from 'vitest';
import {
  estimateAirbikeZ5Targets,
  extractAirbikeZ5Observation,
  type Z5Observation,
} from '../src/domain/z5Estimator';
import type { Sample, WorkoutMeta } from '../src/types';

function synthAirbikeSession(opts: {
  programId: string;
  startEpochMs: number;
  reps: number;
  workSec: number;
  restSec: number;
  workW: number;
  endHr: number;
  rpe: number;
}): { meta: WorkoutMeta; samples: Sample[] } {
  const samples: Sample[] = [];
  let t = 0;
  // 5 min warmup
  for (let i = 0; i < 300; i++, t++) {
    samples.push({ t, w: 110, cad: 42, hr: 115, dist: t * 5, kcal: t * 0.11, tr: 44 });
  }
  for (let rep = 0; rep < opts.reps; rep++) {
    const startHr = opts.endHr - 30 + rep * 2;
    const peakHr = opts.endHr - (opts.reps - 1 - rep) * 1.5;
    for (let i = 0; i < opts.workSec; i++, t++) {
      const frac = i / Math.max(1, opts.workSec - 1);
      const hr = Math.round(startHr + (peakHr - startHr) * Math.min(1, frac * 1.15));
      samples.push({ t, w: opts.workW, cad: 59, hr, dist: t * 8, kcal: t * 0.25, tr: 59 });
    }
    const restDur = rep < opts.reps - 1 ? opts.restSec : 120;
    for (let i = 0; i < restDur; i++, t++) {
      samples.push({ t, w: 100, cad: 40, hr: 135, dist: t * 5, kcal: t * 0.1, tr: 40 });
    }
  }
  const meta: WorkoutMeta = {
    id: `synth_${opts.programId}_${opts.startEpochMs}`,
    equipment: 'airbike',
    programId: opts.programId,
    name: `AirBike Z5 — ${opts.programId}`,
    startEpochMs: opts.startEpochMs,
    status: 'saved',
    seconds: samples.length,
    kj: 350,
    avgW: 190,
    maxW: opts.workW,
    avgHr: 150,
    maxHr: Math.round(opts.endHr),
    rpe: opts.rpe,
    eventId: null,
    upload: 'done',
    patched: true,
    activityId: null,
    lastError: null,
  };
  return { meta, samples };
}

describe('AirBike Z5 HR/Duration Target Estimator', () => {
  const dayMs = 86_400_000;
  const baseMs = Date.UTC(2026, 11, 25, 21, 38, 0);

  it('extracts late-rep settled watts and end-30s HR, and filters redline/sub-Z5/incomplete outliers', () => {
    const clean = synthAirbikeSession({
      programId: 'n4x4', startEpochMs: baseMs, reps: 4, workSec: 240, restSec: 180, workW: 277, endHr: 176, rpe: 7,
    });
    const obs = extractAirbikeZ5Observation({ meta: clean.meta, samples: clean.samples, hrMax: 186 });
    expect(obs).not.toBeNull();
    expect(obs!.lateAvgW).toBeCloseTo(277, 1);
    expect(obs!.end30Hr).toBeGreaterThan(174);
    expect(obs!.wNorm240Hr).toBeGreaterThan(272);
    expect(obs!.wNorm240Hr).toBeLessThan(282);

    // Fatigued RPE 9 redline is filtered out
    const redline = extractAirbikeZ5Observation({ meta: clean.meta, samples: clean.samples, hrMax: 186, rpeOverride: 9 });
    expect(redline).toBeNull();

    // Near-max HR spike (>= 98.5% HRmax = 183+) is filtered out even at RPE 8
    const spiked = synthAirbikeSession({
      programId: 'v5x3', startEpochMs: baseMs, reps: 5, workSec: 180, restSec: 120, workW: 264, endHr: 185, rpe: 8,
    });
    expect(extractAirbikeZ5Observation({ meta: spiked.meta, samples: spiked.samples, hrMax: 186 })).toBeNull();

    // Sub-Z5 easy calibration ride (end HR < 87.5% HRmax) is filtered out
    const easy = synthAirbikeSession({
      programId: 'v5x3', startEpochMs: baseMs, reps: 5, workSec: 180, restSec: 120, workW: 220, endHr: 158, rpe: 6,
    });
    expect(extractAirbikeZ5Observation({ meta: easy.meta, samples: easy.samples, hrMax: 186 })).toBeNull();
  });

  it('calibrates stale sibling Z5 formats automatically (walk-forward reproduces Dec 17 -> Dec 25 4x4 bump to 59 RPM)', () => {
    const obsDec4: Z5Observation = {
      startEpochMs: baseMs - 21 * dayMs, programId: 'n4x4', workSec: 240, lateAvgW: 264.7, end30Hr: 178.0, wNorm240Hr: 260.2,
    };
    const obsDec9: Z5Observation = {
      startEpochMs: baseMs - 16 * dayMs, programId: 'b6030', workSec: 60, lateAvgW: 273.6, end30Hr: 167.0, wNorm240Hr: 295.7,
    };
    const obsDec17: Z5Observation = {
      startEpochMs: baseMs - 8 * dayMs, programId: 'v5x3', workSec: 180, lateAvgW: 276.3, end30Hr: 172.2, wNorm240Hr: 285.3,
    };

    // Right after finishing Dec 17 5x3 at 59 RPM, stale n4x4 (still stored at 58) is pulled up to 59 RPM!
    const afterDec17 = estimateAirbikeZ5Targets({
      observations: [obsDec4, obsDec9, obsDec17],
      storedTargets: { n4x4: 58, v5x3: 59, b6030: 59 },
      hrMax: 186,
      nowMs: obsDec17.startEpochMs,
      excludeProgramId: 'v5x3',
      anchorTarget: { programId: 'v5x3', rpm: 59 },
    })!;

    expect(afterDec17.targets.n4x4).toBe(59);
    expect(afterDec17.targets.b6030).toBe(60);
    expect(afterDec17.siblingUpdates.map((u) => `${u.programId}:${u.nextTarget}`)).toEqual(
      expect.arrayContaining(['n4x4:59', 'b6030:60']),
    );
    // Duration order stays strictly non-decreasing: 4x4 <= 5x3 <= 6x2 <= 60/30
    expect(afterDec17.targets.n4x4).toBeLessThanOrEqual(afterDec17.targets.v5x3);
    expect(afterDec17.targets.v5x3).toBeLessThanOrEqual(afterDec17.targets.p6x2);
    expect(afterDec17.targets.p6x2).toBeLessThanOrEqual(afterDec17.targets.b6030);
  });

  it('caps single-session jumps to [-1, +2] RPM and keeps slopeK within physiological bounds', () => {
    const hugeJump: Z5Observation[] = [
      { startEpochMs: baseMs - 2 * dayMs, programId: 'n4x4', workSec: 240, lateAvgW: 250, end30Hr: 176, wNorm240Hr: 250 },
      { startEpochMs: baseMs, programId: 'b6030', workSec: 60, lateAvgW: 360, end30Hr: 170, wNorm240Hr: 378 },
    ];
    const est = estimateAirbikeZ5Targets({
      observations: hugeJump,
      storedTargets: { n4x4: 56, v5x3: 56, p6x2: 56, b6030: 57 },
      hrMax: 186,
      nowMs: baseMs,
    })!;
    expect(est.slopeK).toBeGreaterThanOrEqual(10);
    expect(est.slopeK).toBeLessThanOrEqual(26);
    expect(est.targets.n4x4).toBeLessThanOrEqual(58); // max +2 from stored 56
    expect(est.targets.b6030).toBeLessThanOrEqual(59); // max +2 from stored 57
  });
});
