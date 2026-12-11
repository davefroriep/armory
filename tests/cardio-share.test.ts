import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { buildCardioShareModel, drawCardioShareCard, resolveCardioSegments } from '../src/workout/share';
import { isOutdoorRuckCard } from '../src/ui/cardioShare';
import { fitMapViewport } from '../src/domain/route';
import type { MapBackdrop } from '../src/workout/mapTiles';
import type { Sample, WorkoutMeta } from '../src/types';

function makeMeta(over: Partial<WorkoutMeta> = {}): WorkoutMeta {
  return {
    id: 'w1',
    equipment: 'airbike',
    programId: 'n4x4',
    name: 'AirBike Z5 — Norwegian 4×4',
    startEpochMs: new Date('2026-11-27T20:28:19').getTime(),
    status: 'saved',
    seconds: 1980,
    kj: 360,
    avgW: 182,
    maxW: 290,
    avgHr: 151,
    maxHr: 178,
    rpe: 9,
    eventId: null,
    upload: 'done',
    patched: true,
    activityId: 'i1',
    lastError: null,
    ...over,
  };
}

function samplesFromRanges(ranges: { sec: number; w: number; hr: number; cad?: number }[]): Sample[] {
  const out: Sample[] = [];
  let t = 0;
  for (const r of ranges) {
    for (let i = 0; i < r.sec; i++) {
      out.push({
        t,
        w: r.w,
        cad: r.cad ?? 50,
        hr: r.hr,
        dist: t * 8,
        kcal: t * 0.2,
        tr: 50,
      });
      t++;
    }
  }
  return out;
}

describe('cardio shareable model', () => {
  it('computes Z5 Norwegian 4x4 working/resting watts, NP, HR zones, and 4 rep splits', () => {
    const samples = samplesFromRanges([
      { sec: 300, w: 125, hr: 118 }, // WU
      { sec: 240, w: 245, hr: 155 }, // Rep 1
      { sec: 180, w: 104, hr: 131 }, // Rec 1
      { sec: 240, w: 263, hr: 169 }, // Rep 2
      { sec: 180, w: 105, hr: 137 }, // Rec 2
      { sec: 240, w: 265, hr: 175 }, // Rep 3
      { sec: 180, w: 106, hr: 139 }, // Rec 3
      { sec: 240, w: 264, hr: 178 }, // Rep 4
      { sec: 180, w: 100, hr: 144 }, // CD
    ]);
    const m = buildCardioShareModel({
      meta: makeMeta({ seconds: samples.length }),
      samples,
      ftp: 182,
      hrMax: 186,
    });

    expect(m.mode).toBe('z5');
    expect(m.badge).toBe('Z5 · AIRBIKE');
    expect(m.title).toBe('Norwegian 4×4');
    expect(m.workAvgW).toBe(259);
    expect(m.restAvgW).toBe(105);
    expect(m.npW).toBeGreaterThan(200);
    expect(m.splits).toHaveLength(4);
    expect(m.splits.map((s) => s.w)).toEqual([245, 263, 265, 264]);
    expect(m.splits[0].recSec).toBe(180);
    expect(m.splits[0].recEndHr).toBe(131);
    expect(m.hrZones[4]).toBe(720); // Reps 2, 3, 4 (3 × 240s) >= 90% of 186 (167.4 bpm)
    expect(m.bars.every(([, , , kind]) => ['warmup', 'work', 'rest', 'cooldown'].includes(kind))).toBe(true);
  });

  it('condenses Z5 Billat 60/30 into 3 Set cards with exact 60s work / 30s float bars', () => {
    const ranges: { sec: number; w: number; hr: number }[] = [{ sec: 300, w: 126, hr: 112 }];
    for (let i = 0; i < 8; i++) {
      ranges.push({ sec: 60, w: 246, hr: 140 + i * 2 });
      if (i < 7) ranges.push({ sec: 30, w: 125, hr: 132 + i * 2 });
    }
    ranges.push({ sec: 180, w: 115, hr: 122 });
    for (let i = 0; i < 8; i++) {
      ranges.push({ sec: 60, w: 278, hr: 150 + i * 2 });
      if (i < 7) ranges.push({ sec: 30, w: 128, hr: 144 + i * 2 });
    }
    ranges.push({ sec: 120, w: 102, hr: 140 });

    const samples = samplesFromRanges(ranges);
    const m = buildCardioShareModel({
      meta: makeMeta({ programId: 'b6030', name: 'AirBike Z5 — Billat 60/30', seconds: samples.length }),
      samples,
      ftp: 182,
      hrMax: 186,
    });

    expect(m.isBillat).toBe(true);
    expect(m.billatSets).toHaveLength(3);
    expect(m.billatSets[0].label).toBe('SET 1 · 8 REPS');
    expect(m.billatSets[0].w).toBe(246);
    expect(m.billatSets[1].label).toBe('SET REST · 3:00');
    expect(m.billatSets[2].label).toBe('SET 2 · 8 REPS');
    expect(m.billatSets[2].w).toBe(278);
    expect(m.bars.filter((b) => b[3] === 'work')).toHaveLength(16);
    expect(m.bars.filter((b) => b[3] === 'float')).toHaveLength(14);
  });

  it('reconstructs HR-gated recoveries from releasedGates for Classic VO2 5x3', () => {
    const meta = makeMeta({
      programId: 'v5x3',
      name: 'AirBike Z5 — Classic VO2 5×3',
      releasedGates: { 2: 128, 4: 135, 6: 138, 8: 138 },
    });
    const segs = resolveCardioSegments(meta, []);
    expect(segs[2].seconds).toBe(128);
    expect(segs[4].seconds).toBe(135);

    const samples = samplesFromRanges([
      { sec: 300, w: 124, hr: 118 },
      { sec: 180, w: 212, hr: 156 },
      { sec: 128, w: 104, hr: 128 },
      { sec: 180, w: 212, hr: 160 },
      { sec: 135, w: 99, hr: 130 },
      { sec: 180, w: 215, hr: 161 },
      { sec: 138, w: 95, hr: 128 },
      { sec: 180, w: 220, hr: 162 },
      { sec: 138, w: 85, hr: 130 },
      { sec: 180, w: 223, hr: 161 },
      { sec: 120, w: 75, hr: 128 },
    ]);
    const m = buildCardioShareModel({
      meta: { ...meta, seconds: samples.length },
      samples,
      ftp: 182,
      hrMax: 186,
    });

    expect(m.splits).toHaveLength(5);
    expect(m.splits[0].recSec).toBe(128);
    expect(m.splits[1].recSec).toBe(135);
    expect(m.workAvgW).toBe(216);
  });

  it('computes Z2 aerobic drift, EF halves, and Z2 power compliance', () => {
    const samples = samplesFromRanges([
      { sec: 300, w: 105, hr: 104, cad: 82 },
      { sec: 1050, w: 130, hr: 118, cad: 85 },
      { sec: 1350, w: 130, hr: 126, cad: 85 },
    ]);
    const m = buildCardioShareModel({
      meta: makeMeta({
        equipment: 'spin',
        programId: 'spin-z2',
        name: 'Spin Bike Z2 (45m)',
        seconds: samples.length,
        avgW: 127,
        maxW: 135,
        avgHr: 120,
        maxHr: 126,
        rpe: 4,
      }),
      samples,
      ftp: 182,
      hrMax: 186,
    });

    expect(m.mode).toBe('z2');
    expect(m.badge).toBe('Z2 · SPIN BIKE');
    expect(m.targetW).toBe(129);
    expect(m.z2PowerPct).toBe(100);
    expect(m.half1).not.toBeNull();
    expect(m.half2).not.toBeNull();
    expect(m.decoupling).toBeGreaterThan(0);
    expect(m.ef).toBeGreaterThan(1);
  });

  it('handles Ruck / Outdoor HR, HIIT, Free Ride, no-HR strap, and short 20s workouts cleanly', () => {
    const ruckSamples = samplesFromRanges([{ sec: 600, w: 0, hr: 132, cad: 0 }]);
    const ruck = buildCardioShareModel({
      meta: makeMeta({
        equipment: 'strength',
        programId: 'ruck',
        name: 'Ruck · 35 lb',
        notes: 'Pack weight: 35 lb',
        seconds: 600,
        avgW: 0,
        maxW: 0,
        avgHr: 132,
        maxHr: 132,
        kj: 0,
      }),
      samples: ruckSamples,
      ftp: 182,
      hrMax: 186,
      kcal: 110,
    });
    expect(ruck.mode).toBe('hr');
    expect(ruck.packLb).toBe(35);
    expect(ruck.badge).toBe('RUCK · 35 LB');
    expect(ruck.bars).toHaveLength(0);
    expect(ruck.kcal).toBe(110);

    const hiitSamples = samplesFromRanges([
      { sec: 10, w: 420, hr: 130 },
      { sec: 20, w: 90, hr: 125 },
      { sec: 10, w: 450, hr: 142 },
    ]);
    const hiit = buildCardioShareModel({
      meta: makeMeta({ programId: 'sprint1020', name: 'AirBike Sprint 10/20', seconds: 40, avgW: 262, maxW: 450 }),
      samples: hiitSamples,
      ftp: 182,
      hrMax: 186,
    });
    expect(hiit.mode).toBe('hiit');
    expect(hiit.hiitBestW).toBe(450);

    const noHrSamples = samplesFromRanges([{ sec: 20, w: 160, hr: 0 }]);
    const freeShort = buildCardioShareModel({
      meta: makeMeta({ programId: 'free', name: 'AirBike Free Ride', seconds: 20, avgW: 160, maxW: 160, avgHr: 0, maxHr: 0, rpe: null }),
      samples: noHrSamples,
      ftp: 182,
      hrMax: 186,
    });
    expect(freeShort.mode).toBe('free');
    expect(freeShort.hasHr).toBe(false);
    expect(Number.isNaN(freeShort.npW)).toBe(false);
    expect(freeShort.bars.length).toBeGreaterThan(0);
  });

  it('defines share-card preview and sheet styles eagerly in style.css so cold cardio launches never zoom 1080px', () => {
    const styleCss = readFileSync(resolve(process.cwd(), 'src/style.css'), 'utf8');
    expect(styleCss).toContain('.sc-wrap');
    expect(styleCss).toContain('.sc-cvs');
    expect(styleCss).toContain('.lsheet');
    expect(styleCss).toContain('.ltoast');
    expect(styleCss).toMatch(/\.sc-img,\s*\.sc-cvs\s*\{[^}]*max-width:\s*100%/);
    expect(styleCss).toMatch(/\.sc-img,\s*\.sc-cvs\s*\{[^}]*max-height:\s*58dvh/);
  });

  it('builds routeStrokes for outdoor rucks only and draws indoor, offline, and map-backed cards safely', () => {
    const gpsSamples: Sample[] = Array.from({ length: 40 }, (_, i) => ({
      t: i,
      w: 0,
      cad: 0,
      hr: 128 + (i % 15),
      dist: i * 12,
      kcal: i * 0.25,
      tr: 0,
      lat: 40.345 + (i < 20 ? i * 0.0001 : 0.004 + (i - 20) * 0.0001),
      lon: -74.065 + i * 0.0001,
      alt: 10 + (i % 5),
    }));

    const outdoor = buildCardioShareModel({
      meta: makeMeta({
        equipment: 'strength',
        programId: 'ruck',
        name: 'Outdoor Ruck',
        notes: 'Pack weight: 35 lb',
        seconds: 40,
        avgW: 0,
        maxW: 0,
        avgHr: 134,
        maxHr: 145,
        distanceM: 480,
      }),
      samples: gpsSamples,
      ftp: 182,
      hrMax: 186,
      kcal: 120,
    });
    expect(outdoor.isIndoorRuck).toBe(false);
    expect(outdoor.route.length).toBeGreaterThan(2);
    expect(outdoor.routeStrokes.length).toBeGreaterThanOrEqual(1);

    const indoor = buildCardioShareModel({
      meta: makeMeta({
        equipment: 'treadmill',
        programId: 'ruck',
        name: 'Indoor Ruck',
        notes: 'Pack weight: 35 lb',
        seconds: 40,
        avgW: 0,
        maxW: 0,
        avgHr: 134,
        maxHr: 145,
        distanceM: 480,
      }),
      samples: gpsSamples.map((s) => ({ ...s, inc: 5.0 })),
      ftp: 182,
      hrMax: 186,
      kcal: 120,
    });
    expect(indoor.isIndoorRuck).toBe(true);
    expect(indoor.route).toHaveLength(0);
    expect(indoor.routeStrokes).toHaveLength(0);

    const noopGrad = { addColorStop: () => {} };
    const calls: string[] = [];
    const mockCtx = new Proxy(
      {
        createLinearGradient: () => noopGrad,
        createRadialGradient: () => noopGrad,
        measureText: (txt: string) => ({ width: txt.length * 14 }),
        fillText: (txt: string) => { calls.push(txt); },
      } as Record<string, unknown>,
      {
        get(target, prop) {
          if (prop in target) return target[prop as string];
          return () => {};
        },
        set(target, prop, value) {
          target[prop as string] = value;
          return true;
        },
      },
    ) as unknown as CanvasRenderingContext2D;

    // (a) Indoor treadmill ruck draws HR chart ticks cleanly (regression check)
    drawCardioShareCard(mockCtx, indoor);
    expect(calls).toContain('HEART RATE PROFILE');

    // (b) Outdoor ruck offline fallback
    calls.length = 0;
    drawCardioShareCard(mockCtx, outdoor);
    expect(calls).toContain('ROUTE');

    // (c) Outdoor ruck with mock MapBackdrop across Light/Dark & Amber/Zone
    const vp = fitMapViewport(outdoor.route, {
      width: 1080,
      height: 1350,
      safeTop: 398,
      safeBottom: 414,
      safeX: 84,
    })!;
    const mockBackdropBase: Omit<MapBackdrop, 'style'> = {
      canvas: {} as HTMLCanvasElement,
      viewport: vp,
      showLabels: true,
      attribution: '© Esri · OpenStreetMap',
    };

    calls.length = 0;
    drawCardioShareCard(mockCtx, outdoor, {
      mapBackdrop: { ...mockBackdropBase, style: 'light' },
      routeColorMode: 'amber',
    });
    expect(calls).toContain('DISTANCE');
    expect(calls).toContain('HEART RATE');
    expect(calls).toContain('© Esri · OpenStreetMap');

    calls.length = 0;
    drawCardioShareCard(mockCtx, outdoor, {
      mapBackdrop: { ...mockBackdropBase, style: 'dark' },
      routeColorMode: 'zone',
    });
    expect(calls).toContain('AVG / MAX HR');
    expect(calls).toContain('START');
    expect(calls).toContain('FINISH');

    // (d) Outdoor Run gets the exact same GPS map overlay card & Outdoor Run labels
    const outdoorRun = buildCardioShareModel({
      meta: makeMeta({
        equipment: 'treadmill',
        programId: 'tread-galloway-3-1-48',
        name: 'Run Galloway 3:1 Peak (48m)',
        outdoor: true,
        seconds: 40,
        avgW: 0,
        maxW: 0,
        avgHr: 136,
        maxHr: 148,
        distanceM: 480,
      }),
      samples: gpsSamples,
      ftp: 182,
      hrMax: 186,
      kcal: 95,
    });
    expect(outdoorRun.isIndoorRuck).toBe(false);
    expect(outdoorRun.isOutdoorRun).toBe(true);
    expect(outdoorRun.badge).toBe('Z2 · OUTDOOR RUN');
    expect(outdoorRun.route.length).toBeGreaterThan(2);
    expect(isOutdoorRuckCard(outdoorRun)).toBe(true);

    calls.length = 0;
    drawCardioShareCard(mockCtx, outdoorRun, {
      mapBackdrop: { ...mockBackdropBase, style: 'light' },
      routeColorMode: 'amber',
    });
    expect(calls).toContain('DISTANCE');
    expect(calls).toContain('AVG / MAX HR');
    expect(calls).toContain('START');
    expect(calls).toContain('FINISH');
    expect(calls.some((c) => c.includes('Outdoor Run'))).toBe(true);
    expect(calls.some((c) => c.includes('Outdoor Ruck'))).toBe(false);
  });

  it('builds dedicated Speed+HR run share cards for Galloway, breaker-trip gaps, Z5 4x4, and Incline Z2 / Free Run', () => {
    const buildRunSamples = (
      ranges: { sec: number; mph: number; hr: number; inc?: number }[],
    ): Sample[] => {
      const out: Sample[] = [];
      let t = 0;
      let dist = 0;
      for (const r of ranges) {
        const spdKmh = r.mph * 1.609344;
        const mps = r.mph * 0.44704;
        for (let i = 0; i < r.sec; i++) {
          dist += mps;
          out.push({
            t,
            w: 0,
            cad: 0,
            hr: r.hr,
            dist,
            kcal: t * 0.14,
            tr: 0,
            spd: Number(spdKmh.toFixed(2)),
            inc: r.inc ?? 1.0,
          });
          t++;
        }
      }
      return out;
    };

    const makeMockCtx = () => {
      const calls: string[] = [];
      const noopGrad = { addColorStop: () => {} };
      const ctx = new Proxy(
        {
          createLinearGradient: () => noopGrad,
          createRadialGradient: () => noopGrad,
          measureText: (txt: string) => ({ width: txt.length * 14 }),
          fillText: (txt: string) => { calls.push(txt); },
        } as Record<string, unknown>,
        {
          get(target, prop) {
            if (prop in target) return target[prop as string];
            return () => {};
          },
          set(target, prop, value) {
            target[prop as string] = value;
            return true;
          },
        },
      ) as unknown as CanvasRenderingContext2D;
      return { ctx, calls };
    };

    // (1) Galloway 30s/90s (20m)
    const galRanges: { sec: number; mph: number; hr: number; inc?: number }[] = [
      { sec: 180, mph: 3.0, hr: 88, inc: 0.8 },
    ];
    for (let rep = 0; rep < 8; rep++) {
      galRanges.push({ sec: 30, mph: 5.0, hr: 102 + rep * 2, inc: 0.8 });
      galRanges.push({ sec: 90, mph: 3.2, hr: 95 + rep, inc: 0.8 });
    }
    galRanges.push({ sec: 60, mph: 2.5, hr: 92, inc: 0.0 });
    const galSamples = buildRunSamples(galRanges);
    const gal = buildCardioShareModel({
      meta: makeMeta({
        equipment: 'treadmill',
        programId: 'tread-galloway-30-90',
        name: 'Treadmill Galloway 30s/90s (20m)',
        seconds: galSamples.length,
        avgW: 0,
        maxW: 0,
        avgHr: 100,
        maxHr: 118,
        kj: 0,
        rpe: 4,
        distanceM: Math.round(galSamples[galSamples.length - 1].dist),
      }),
      samples: galSamples,
      ftp: 182,
      hrMax: 186,
      kcal: 165,
    });

    expect(gal.mode).toBe('run');
    expect(gal.isGalloway).toBe(true);
    expect(gal.runZone).toBe('Z2');
    expect(gal.runWorkReps).toBe(8);
    expect(gal.runWorkAvgMph).toBe(5.0);
    expect(gal.runRestAvgMph).toBe(3.2);
    expect(gal.runBars.filter((b) => b[3] === 'work')).toHaveLength(8);
    expect(gal.runBars.filter((b) => b[3] === 'rest')).toHaveLength(8);
    expect(isOutdoorRuckCard(gal)).toBe(false);

    const galDraw = makeMockCtx();
    drawCardioShareCard(galDraw.ctx, gal);
    expect(galDraw.calls).toContain('SPEED PROFILE + HEART RATE');
    expect(galDraw.calls).toContain('RUN / WALK BREAKDOWN');
    expect(galDraw.calls).toContain('JOG · 8 REPS');
    expect(galDraw.calls).toContain('WALK RECOVERY');
    expect(galDraw.calls.some((c) => c.startsWith('Z5 ≥'))).toBe(false);

    // (2) Galloway with mid-run breaker-trip 0 mph gaps (45s twice)
    const tripSamples = galSamples.map((s) => {
      const tripped = (s.t >= 310 && s.t < 355) || (s.t >= 740 && s.t < 785);
      return tripped ? { ...s, spd: 0 } : s;
    });
    const trip = buildCardioShareModel({
      meta: makeMeta({
        equipment: 'treadmill',
        programId: 'tread-galloway-30-90',
        name: 'Treadmill Galloway 30s/90s (20m)',
        seconds: tripSamples.length,
        avgW: 0,
        maxW: 0,
        avgHr: 101,
        maxHr: 118,
        kj: 0,
      }),
      samples: tripSamples,
      ftp: 182,
      hrMax: 186,
    });
    expect(trip.mode).toBe('run');
    expect(trip.runWorkAvgMph).toBeGreaterThanOrEqual(4.8);
    expect(Number.isNaN(trip.avgMph)).toBe(false);
    expect(trip.runDecoupling == null || Number.isFinite(trip.runDecoupling)).toBe(true);

    // (3) Treadmill Z5 Norwegian 4x4 Run
    const z5Samples = buildRunSamples([
      { sec: 300, mph: 3.2, hr: 112, inc: 1.0 },
      { sec: 240, mph: 6.0, hr: 162, inc: 2.0 },
      { sec: 180, mph: 3.0, hr: 132, inc: 1.0 },
      { sec: 240, mph: 6.0, hr: 170, inc: 2.0 },
      { sec: 180, mph: 3.0, hr: 136, inc: 1.0 },
      { sec: 240, mph: 6.1, hr: 175, inc: 2.0 },
      { sec: 180, mph: 3.0, hr: 140, inc: 1.0 },
      { sec: 240, mph: 6.2, hr: 179, inc: 2.0 },
      { sec: 180, mph: 3.0, hr: 142, inc: 1.0 },
    ]);
    const z5Run = buildCardioShareModel({
      meta: makeMeta({
        equipment: 'treadmill',
        programId: 'tread-n4x4',
        name: 'Treadmill Z5 — Norwegian 4×4',
        seconds: z5Samples.length,
        avgW: 0,
        maxW: 0,
        avgHr: 148,
        maxHr: 179,
        kj: 0,
        rpe: 9,
      }),
      samples: z5Samples,
      ftp: 182,
      hrMax: 186,
    });
    expect(z5Run.mode).toBe('run');
    expect(z5Run.runZone).toBe('Z5');
    expect(z5Run.isGalloway).toBe(false);
    expect(z5Run.runSplits).toHaveLength(4);

    const z5Draw = makeMockCtx();
    drawCardioShareCard(z5Draw.ctx, z5Run);
    expect(z5Draw.calls).toContain('INTERVAL SPLITS');
    expect(z5Draw.calls.some((c) => c.startsWith('Z5 ≥'))).toBe(true);

    // (4) Incline Z2 Walk (45m, 2+ miles) & Free Run
    const incSamples = buildRunSamples([
      { sec: 300, mph: 3.0, hr: 105, inc: 2.0 },
      { sec: 2100, mph: 3.2, hr: 124, inc: 6.0 },
      { sec: 300, mph: 2.5, hr: 108, inc: 0.0 },
    ]);
    const incRun = buildCardioShareModel({
      meta: makeMeta({
        equipment: 'treadmill',
        programId: 'tread-incline-z2',
        name: 'Treadmill Z2 Incline Walk (45m)',
        seconds: incSamples.length,
        avgW: 0,
        maxW: 0,
        avgHr: 120,
        maxHr: 129,
        kj: 0,
        rpe: 4,
      }),
      samples: incSamples,
      ftp: 182,
      hrMax: 186,
    });
    expect(incRun.mode).toBe('run');
    expect(incRun.runZone).toBe('Z2');
    expect(incRun.runMileSplits.length).toBeGreaterThanOrEqual(2);
    expect(incRun.vertGainFt).toBeGreaterThan(500);

    const incDraw = makeMockCtx();
    drawCardioShareCard(incDraw.ctx, incRun);
    expect(incDraw.calls).toContain('MILE SPLITS');
    expect(incDraw.calls.some((c) => c.startsWith('Z2 HR '))).toBe(true);
  });

  it('prevents cross-route share listener leaks across cardioWorkout, summaryView, and router hosts', () => {
    const cardioSrc = readFileSync(resolve(process.cwd(), 'src/ui/cardioWorkout.ts'), 'utf8');
    expect(cardioSrc).toContain("root.removeEventListener('keydown', onKeydown)");
    expect(cardioSrc).toContain("root.removeEventListener('click', onClick)");
    expect(cardioSrc).toContain('if (dead) return;');

    const summarySrc = readFileSync(resolve(process.cwd(), 'src/ui/summaryView.ts'), 'utf8');
    expect(summarySrc).not.toMatch(/root\.addEventListener\('click'/);
    expect(summarySrc).toContain("root.querySelector('main.summary')?.addEventListener('click'");

    const mainSrc = readFileSync(resolve(process.cwd(), 'src/main.ts'), 'utf8');
    expect(mainSrc).toContain('root.replaceChildren(screenHost)');
  });
});
