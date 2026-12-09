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
});
