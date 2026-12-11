import { describe, expect, it } from 'vitest';
import { buildLiftShareModel, computeLiftCardHeight, hrZoneColor, nativeShareCacheFilename } from '../src/lifts/share';
import { KG_PER_LB } from '../src/lifts/settings';
import type { PRHit } from '../src/lifts/calc';
import type { Exercise, LiftSession, LiftSet, SessionEx } from '../src/lifts/types';

const lb = (v: number): number => v * KG_PER_LB;

const EXS: Record<string, Exercise> = {
  calf: { id: 'calf', name: 'Standing Calf Raise', type: 'weight', equip: 'smith', primary: ['ca'], secondary: [] },
  situp: { id: 'situp', name: 'Leg machine sit up', type: 'bodyweight', equip: 'machine', primary: ['ab'], secondary: [] },
  bench: { id: 'bench', name: 'Barbell Bench Press', type: 'weight', equip: 'bb', primary: ['ch'], secondary: ['tri'] },
  row: { id: 'row', name: 'Smith Machine Row', type: 'weight', equip: 'smith', primary: ['ub'], secondary: ['bi'] },
  hold: { id: 'hold', name: 'Triceps Isometric Hold', type: 'time', equip: 'cable', primary: ['tri'], secondary: [] },
};

const exOf = (id: string): Exercise =>
  EXS[id] ?? { id, name: id, type: 'weight', equip: 'bb', primary: ['ch'], secondary: [] };

let seq = 0;
const mkSet = (wLb: number | null, r: number, kind: LiftSet['kind'] = 'n'): LiftSet => ({
  id: `set_${++seq}`,
  w: wLb == null ? null : lb(wLb),
  r,
  done: true,
  kind,
});

const mkEx = (exId: string, sets: LiftSet[]): SessionEx => ({
  uid: `uid_${++seq}`,
  exId,
  sets,
});

describe('lift share card model & layout', () => {
  it('builds a compact card for a 2-exercise session without dead space', () => {
    const startMs = new Date('2026-12-02T16:34:00').getTime();
    const s: LiftSession = {
      id: 'lower2_finish',
      name: 'Lower 2 (Finish)',
      routineId: null,
      eventId: null,
      startMs,
      endMs: startMs + 31 * 60_000,
      status: 'done',
      rpe: 4,
      bwKg: lb(195),
      exs: [
        mkEx('calf', [mkSet(140, 12), mkSet(140, 12), mkSet(140, 12)]),
        mkEx('situp', [mkSet(null, 12), mkSet(null, 12), mkSet(null, 12)]),
      ],
    };

    const m = buildLiftShareModel(s, {
      unit: 'lb',
      exOf,
      prs: new Map(),
      hr: { avg: 91, max: 121, kcal: 211 },
      hrMax: 180,
    });

    expect(m.sets).toBe(6);
    expect(m.reps).toBe(72);
    expect(m.exercises).toBe(2);
    expect(m.durationLabel).toBe('31m');
    expect(m.volumeVal).toBe('12,060');
    expect(m.hr).toEqual({ avg: 91, max: 121, kcal: 211 });
    expect(m.hrMax).toBe(180);
    expect(hrZoneColor(91, 180)).toBe('#8a94a3');
    expect(hrZoneColor(121, 180)).toBe('#38bdf8');
    expect(hrZoneColor(170, 180)).toBe('#ff4d2e');
    expect(m.rows).toHaveLength(2);
    expect(m.rows[0]).toMatchObject({
      num: '01',
      name: 'Standing Calf Raise',
      summary: '3×12 @ 140 lb',
      detail: '3 sets · 36 reps · 5,040 lb',
    });
    expect(m.rows[1]).toMatchObject({
      num: '02',
      name: 'Leg machine sit up',
      summary: '3×12 BW',
      detail: '3 sets · 36 reps',
    });
    expect(m.extraCount).toBe(0);

    const h = computeLiftCardHeight(m);
    expect(h).toBeLessThan(860);
    expect(h).toBeGreaterThanOrEqual(750);
  });

  it('includes PR badges, ramped top sets, and time exercises accurately', () => {
    const startMs = new Date('2026-12-01T17:15:00').getTime();
    const benchSets = [mkSet(135, 8, 'w'), mkSet(185, 8), mkSet(205, 8), mkSet(225, 5)];
    const s: LiftSession = {
      id: 'upper1',
      name: 'Upper 1',
      routineId: null,
      eventId: null,
      startMs,
      endMs: startMs + 52 * 60_000,
      status: 'done',
      rpe: 8,
      bwKg: lb(195),
      exs: [
        mkEx('hold', [mkSet(0, 45), mkSet(0, 45)]),
        mkEx('bench', benchSets),
        mkEx('row', [mkSet(185, 10), mkSet(185, 10), mkSet(185, 10)]),
      ],
    };

    const prs = new Map<string, PRHit>([[benchSets[3].id, { n: 5, kg: lb(225) }]]);
    const m = buildLiftShareModel(s, { unit: 'lb', exOf, prs });

    expect(m.prCount).toBe(1);
    expect(m.rows).toHaveLength(3);
    expect(m.rows[0].detail).toBe('2 sets · 90s total');
    expect(m.rows[1].prLabel).toBe('5RM');
    expect(m.rows[1].detail).toContain('Top 225×5 lb');
    expect(m.rows[2].summary).toBe('3×10 @ 185 lb');
  });

  it('caps breakdown rows at 12 and reports extraCount for marathon sessions', () => {
    const startMs = new Date('2026-12-01T18:00:00').getTime();
    const exs: SessionEx[] = Array.from({ length: 14 }, (_, idx) =>
      mkEx(`ex_${idx + 1}`, [mkSet(100 + idx * 5, 10)]),
    );
    const s: LiftSession = {
      id: 'marathon',
      name: 'Full Body',
      routineId: null,
      eventId: null,
      startMs,
      endMs: startMs + 75 * 60_000,
      status: 'done',
      rpe: 7,
      bwKg: lb(195),
      exs,
    };

    const m = buildLiftShareModel(s, { unit: 'lb', exOf, prs: new Map() });
    expect(m.rows).toHaveLength(12);
    expect(m.extraCount).toBe(2);
    expect(computeLiftCardHeight(m)).toBeLessThanOrEqual(1650);
  });

  it('generates strictly unique cache-busted native share filenames preserving extensions', () => {
    expect(nativeShareCacheFilename('cardio-2026-12-10-galloway.png', 1000)).toBe(
      `cardio-2026-12-10-galloway-${(1000).toString(36)}.png`,
    );
    expect(nativeShareCacheFilename('armory-fit-2026-12-10.json', 2000)).toBe(
      `armory-fit-2026-12-10-${(2000).toString(36)}.json`,
    );
    expect(nativeShareCacheFilename('sharefile', 36)).toBe('sharefile-10');

    const a = nativeShareCacheFilename('cardio-2026-12-10-galloway.png');
    const b = nativeShareCacheFilename('cardio-2026-12-10-galloway.png');
    expect(a).not.toBe(b);
    expect(a.endsWith('.png')).toBe(true);
    expect(b.endsWith('.png')).toBe(true);
  });
});
