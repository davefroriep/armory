import { describe, expect, it } from 'vitest';
import {
  PHASE1_PLAN, appendScheduleEvents, defaultQueueState, reconcileQueue,
  type QueueState, type ScheduleEvent,
} from '../src/domain/plan';
import {
  analyzePatterns, buildWeekPulse, buildWeeklyReport, weekSunOf,
} from '../src/domain/weeklyReview';
import type { Exercise, LiftSession } from '../src/lifts/types';
import type { WorkoutMeta } from '../src/types';

const stubEx = (id: string): Exercise => ({
  id,
  name: id,
  equip: 'bb',
  type: 'weight',
  primary: ['qu'],
  secondary: [],
});

const makeEv = (partial: Omit<ScheduleEvent, 'id' | 'ts'> & { ts?: number }): ScheduleEvent => ({
  id: `ev-${partial.action}-${partial.planSlot}-${partial.ymd}`,
  ts: partial.ts ?? Date.parse(`${partial.ymd}T12:00:00Z`),
  ...partial,
});

const makeLift = (id: string, name: string, ymd: string, planSlot?: string): LiftSession => ({
  id,
  name,
  routineId: null,
  eventId: null,
  planSlot,
  startMs: new Date(`${ymd}T09:00:00`).getTime(),
  endMs: new Date(`${ymd}T09:50:00`).getTime(),
  status: 'done',
  exs: [
    {
      uid: `${id}-e1`,
      exId: 'low-bar-squat',
      sets: [
        { id: `${id}-s1`, kind: 'n', w: 100, r: 5, done: true },
        { id: `${id}-s2`, kind: 'n', w: 100, r: 5, done: true },
      ],
    },
  ],
  note: '',
  rpe: 7,
  bwKg: 88.5,
});

const makeCardio = (id: string, name: string, ymd: string, eq: 'airbike' | 'spin' | 'treadmill' | 'strength', programId = '', planSlot?: string): WorkoutMeta => ({
  id,
  startEpochMs: new Date(`${ymd}T10:00:00`).getTime(),
  equipment: eq,
  programId,
  name,
  seconds: eq === 'airbike' ? 1980 : 2700,
  avgW: eq === 'airbike' ? 205 : 129,
  maxW: eq === 'airbike' ? 245 : 140,
  avgHr: eq === 'airbike' ? 162 : 128,
  maxHr: eq === 'airbike' ? 174 : 136,
  kj: 320,
  eventId: null,
  status: 'saved',
  upload: 'done',
  patched: true,
  activityId: id,
  lastError: null,
  planSlot,
  rpe: eq === 'airbike' ? 8 : 5,
});

describe('scheduleLog & rollover tracking', () => {
  it('deduplicates identical same-day transitions and bounds length', () => {
    const ev = makeEv({
      ymd: '2026-11-18',
      action: 'pushed',
      planSlot: '1:1',
      slotName: 'AirBike Z5 — Classic VO2 5×3',
      equipment: 'airbike',
      fromYmd: '2026-11-18',
      toYmd: '2026-11-19',
    });
    const once = appendScheduleEvents([], [ev, ev]);
    expect(once).toHaveLength(1);
    const twice = appendScheduleEvents(once, [{ ...ev, id: 'different-id' }]);
    expect(twice).toHaveLength(1);
  });

  it('records passive missed_rollover exactly once per skipped day on reconcileQueue', () => {
    const state: QueueState = {
      ...defaultQueueState(),
      stepIndex: 1,
      stagedDate: '2026-11-16',
      completedSlots: [0],
      scheduleLog: [],
    };
    const r1 = reconcileQueue({
      plan: PHASE1_PLAN,
      state,
      activities: [],
      today: '2026-11-18',
      tomorrow: '2026-11-19',
      restDay: 0,
    });
    expect(r1.nextState.scheduleLog).toHaveLength(1);
    expect(r1.nextState.scheduleLog![0].action).toBe('missed_rollover');
    expect(r1.nextState.scheduleLog![0].planSlot).toBe('1:1');
    expect(r1.nextState.scheduleLog![0].fromYmd).toBe('2026-11-16');
    expect(r1.nextState.scheduleLog![0].toYmd).toBe('2026-11-18');

    // Re-running reconcileQueue on the same day must not duplicate or mutate
    const r2 = reconcileQueue({
      plan: PHASE1_PLAN,
      state: r1.nextState,
      activities: [],
      today: '2026-11-18',
      tomorrow: '2026-11-19',
      restDay: 0,
    });
    expect(r2.nextState.scheduleLog).toHaveLength(1);
  });
});

describe('weeklyReview report, pulse & signal-vs-noise patterns', () => {
  it('computes Sun–Sat flow, within-week move connectors, skips, deletes & split makeups', () => {
    const log: ScheduleEvent[] = [
      makeEv({ ymd: '2026-11-23', action: 'completed', planSlot: '0:0', stepIndex: 0, slotIndex: 0, slotName: 'Strength Train — Wk 1 · Day 1 Lower 1', equipment: 'strength', fromYmd: '2026-11-23', toYmd: '2026-11-23' }),
      makeEv({ ymd: '2026-11-24', action: 'completed', planSlot: '1:0', stepIndex: 1, slotIndex: 0, slotName: 'Strength Train — Wk 1 · Day 2 Upper 1', equipment: 'strength', fromYmd: '2026-11-24', toYmd: '2026-11-24' }),
      makeEv({ ymd: '2026-11-24', action: 'pushed', planSlot: '1:1', stepIndex: 1, slotIndex: 1, slotName: 'AirBike Z5 — Classic VO2 5×3', equipment: 'airbike', fromYmd: '2026-11-24', toYmd: '2026-11-25' }),
      makeEv({ ymd: '2026-11-25', action: 'completed', planSlot: '1:1', stepIndex: 1, slotIndex: 1, slotName: 'AirBike Z5 — Classic VO2 5×3', equipment: 'airbike', fromYmd: '2026-11-24', toYmd: '2026-11-25' }),
      makeEv({ ymd: '2026-11-26', action: 'skipped', planSlot: '2:0', stepIndex: 2, slotIndex: 0, slotName: 'Spin Bike Z2 (45m)', equipment: 'spin', fromYmd: '2026-11-26', toYmd: '2026-11-26' }),
      makeEv({ ymd: '2026-11-27', action: 'removed', planSlot: '3:0', stepIndex: 3, slotIndex: 0, slotName: 'Strength Train — Wk 1 · Day 4 Lower 2', equipment: 'strength', fromYmd: '2026-11-27', toYmd: '2026-11-27' }),
      makeEv({ ymd: '2026-11-24', action: 'unfinished_split', planSlot: 'extra:makeup-u1', slotName: 'Upper 1 (Finish)', equipment: 'strength', fromYmd: '2026-11-24', toYmd: '2026-11-25' }),
      makeEv({ ymd: '2026-11-25', action: 'completed', planSlot: 'extra:makeup-u1', slotName: 'Upper 1 (Finish)', equipment: 'strength', fromYmd: '2026-11-24', toYmd: '2026-11-25' }),
    ];

    const queue: QueueState = {
      planId: 'phase1',
      stepIndex: 4,
      completedSlots: [],
      stagedDate: '2026-11-28',
      stepDates: { 0: '2026-11-23', 1: '2026-11-25', 2: '2026-11-26', 3: '2026-11-27' },
      skippedSlots: { '2:0': '2026-11-26' },
      removedSlots: { '3:0': '2026-11-27' },
      extras: [{
        id: 'makeup-u1',
        name: 'Upper 1 (Finish)',
        date: '2026-11-25',
        equipment: 'strength',
        seconds: 900,
        description: 'Remaining sets',
        doneDate: '2026-11-25',
      }],
      consumedIds: [],
      scheduleLog: log,
    };

    const rep = buildWeeklyReport({
      weekSunYmd: '2026-11-22',
      today: '2026-11-28',
      plan: PHASE1_PLAN,
      queue,
      restDay: 0,
      liftSessions: [
        makeLift('l1', 'Lower 1', '2026-11-23', '0:0'),
        makeLift('u1', 'Upper 1', '2026-11-24', '1:0'),
        makeLift('u1f', 'Upper 1 (Finish)', '2026-11-25', 'extra:makeup-u1'),
      ],
      workoutsMeta: [makeCardio('c1', 'AirBike Z5 5×3', '2026-11-25', 'airbike', 'v5x3', '1:1')],
      exOf: stubEx,
      prs: new Map(),
      unit: 'lb',
    });

    expect(rep.weekSunYmd).toBe('2026-11-22');
    expect(rep.counts.onTime).toBe(2);
    expect(rep.counts.movedDone).toBe(1);
    expect(rep.counts.skipped).toBe(1);
    expect(rep.counts.removed).toBe(1);
    expect(rep.counts.splitMakeup).toBe(1);
    expect(rep.connectors).toHaveLength(1);
    expect(rep.connectors[0].fromDow).toBe(2); // Tue 24
    expect(rep.connectors[0].toDow).toBe(3);   // Wed 25
    expect(rep.exceptions.length).toBe(4);
    expect(rep.debrief).toContain('shifted Tue → Wed');

    // When viewed as a completed past week, debrief summarizes on-time vs moved & finished breakdown
    const completedView = buildWeeklyReport({
      weekSunYmd: '2026-11-22',
      today: '2026-11-29',
      plan: PHASE1_PLAN,
      queue,
      restDay: 0,
      liftSessions: [
        makeLift('l1', 'Lower 1', '2026-11-23', '0:0'),
        makeLift('u1', 'Upper 1', '2026-11-24', '1:0'),
        makeLift('u1f', 'Upper 1 (Finish)', '2026-11-25', 'extra:makeup-u1'),
      ],
      workoutsMeta: [makeCardio('c1', 'AirBike Z5 5×3', '2026-11-25', 'airbike', 'v5x3', '1:1')],
      exOf: stubEx,
      prs: new Map(),
      unit: 'lb',
    });
    expect(completedView.debrief).toContain('moved & finished');
  });

  it('gates patterns strictly: 1x is noise, 2x is watchlist, 3x+ in 4-6 wks is confirmed', () => {
    // Use a plan fixture where Step 19 still pairs Upper 1 + AirBike Z5 (4 paired Z5 exposures across Wks 1–4)
    const pairedPlan = {
      ...PHASE1_PLAN,
      steps: PHASE1_PLAN.steps.map((st) =>
        st.index === 19
          ? {
              ...st,
              slots: [
                st.slots[0],
                {
                  equipment: 'airbike' as const,
                  programId: 'n4x4',
                  intervalsType: 'VirtualRide' as const,
                  name: 'AirBike Z5 — Norwegian 4×4',
                  description: '4x4',
                  seconds: 1980,
                },
              ],
            }
          : st,
      ),
    };
    const baseArgs = {
      weekSunYmd: '2026-11-22',
      today: '2026-11-28',
      plan: pairedPlan,
      restDay: 0,
      liftSessions: [] as LiftSession[],
      workoutsMeta: [] as WorkoutMeta[],
      exOf: stubEx,
      prs: new Map(),
      unit: 'lb' as const,
    };

    // 1 week with paired Z5 moved -> Noise (suppressed)
    const q1: QueueState = {
      ...defaultQueueState(),
      stepIndex: 3,
      scheduleLog: [
        makeEv({ ymd: '2026-11-24', action: 'pushed', planSlot: '1:1', stepIndex: 1, slotIndex: 1, slotName: 'AirBike Z5 — Classic VO2 5×3', equipment: 'airbike', fromYmd: '2026-11-24', toYmd: '2026-11-25' }),
        makeEv({ ymd: '2026-11-25', action: 'completed', planSlot: '1:1', stepIndex: 1, slotIndex: 1, slotName: 'AirBike Z5 — Classic VO2 5×3', equipment: 'airbike', fromYmd: '2026-11-24', toYmd: '2026-11-25' }),
      ],
    };
    const a1 = analyzePatterns({ ...baseArgs, queue: q1 });
    expect(a1.findings.some((f) => f.tier === 'confirmed' || f.tier === 'watchlist')).toBe(false);

    // 2 weeks with paired Z5 moved -> Watchlist only (not confirmed)
    const q2: QueueState = {
      ...defaultQueueState(),
      stepIndex: 9,
      scheduleLog: [
        ...q1.scheduleLog!,
        makeEv({ ymd: '2026-11-17', action: 'pushed', planSlot: '7:1', stepIndex: 7, slotIndex: 1, slotName: 'AirBike Z5 — Norwegian 4×4', equipment: 'airbike', fromYmd: '2026-11-17', toYmd: '2026-11-18' }),
        makeEv({ ymd: '2026-11-18', action: 'completed', planSlot: '7:1', stepIndex: 7, slotIndex: 1, slotName: 'AirBike Z5 — Norwegian 4×4', equipment: 'airbike', fromYmd: '2026-11-17', toYmd: '2026-11-18' }),
      ],
    };
    const a2 = analyzePatterns({ ...baseArgs, queue: q2 });
    expect(a2.findings.some((f) => f.tier === 'watchlist')).toBe(true);
    expect(a2.findings.some((f) => f.tier === 'confirmed')).toBe(false);

    // 3 weeks with paired Z5 moved (+ solo Z5 on time) -> Confirmed pattern with solo insight
    const q3: QueueState = {
      ...defaultQueueState(),
      stepIndex: 20,
      scheduleLog: [
        ...q2.scheduleLog!,
        makeEv({ ymd: '2026-11-10', action: 'pushed', planSlot: '13:1', stepIndex: 13, slotIndex: 1, slotName: 'AirBike Z5 — Norwegian 4×4', equipment: 'airbike', fromYmd: '2026-11-10', toYmd: '2026-11-11' }),
        makeEv({ ymd: '2026-11-11', action: 'completed', planSlot: '13:1', stepIndex: 13, slotIndex: 1, slotName: 'AirBike Z5 — Norwegian 4×4', equipment: 'airbike', fromYmd: '2026-11-10', toYmd: '2026-11-11' }),
        makeEv({ ymd: '2026-11-13', action: 'pushed', planSlot: '19:1', stepIndex: 19, slotIndex: 1, slotName: 'AirBike Z5 — Norwegian 4×4', equipment: 'airbike', fromYmd: '2026-11-03', toYmd: '2026-11-04' }),
        makeEv({ ymd: '2026-11-04', action: 'completed', planSlot: '19:1', stepIndex: 19, slotIndex: 1, slotName: 'AirBike Z5 — Norwegian 4×4', equipment: 'airbike', fromYmd: '2026-11-03', toYmd: '2026-11-04' }),
        // Solo Z5 days completed on time
        makeEv({ ymd: '2026-11-14', action: 'completed', planSlot: '5:0', stepIndex: 5, slotIndex: 0, slotName: 'AirBike Z5 — Billat 60/30', equipment: 'airbike', fromYmd: '2026-11-14', toYmd: '2026-11-14' }),
        makeEv({ ymd: '2026-11-21', action: 'completed', planSlot: '11:0', stepIndex: 11, slotIndex: 0, slotName: 'AirBike Z5 — Classic VO2 5×3', equipment: 'airbike', fromYmd: '2026-11-21', toYmd: '2026-11-21' }),
      ],
    };
    const a3 = analyzePatterns({ ...baseArgs, queue: q3 });
    const confirmed = a3.findings.find((f) => f.tier === 'confirmed');
    expect(confirmed).toBeTruthy();
    expect(confirmed!.recommendation).toContain('Solo Z5 days finished 100% on time');
  });

  it('builds a 4-week rolling pulse ending on the selected Sunday', () => {
    const pulse = buildWeekPulse({
      weekSunYmd: '2026-11-28',
      today: '2026-11-28',
      plan: PHASE1_PLAN,
      queue: defaultQueueState(),
      restDay: 0,
      liftSessions: [],
      workoutsMeta: [],
      exOf: stubEx,
      prs: new Map(),
      unit: 'lb',
    });
    expect(pulse.weeks).toHaveLength(4);
    expect(pulse.weeks[3].weekSunYmd).toBe(weekSunOf('2026-11-28'));
    expect(pulse.weeks[0].weekSunYmd).toBe('2026-11-01');
  });
});
