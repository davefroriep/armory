import { describe, expect, it } from 'vitest';
import {
  PHASE1_DISNEY_10K_PLAN, PHASE1_PLAN, PHASE2_TOUGH_RUCK_PLAN, UPPER1_FINISH_ITEMS, activityMatchesSlot, applyPlanOverrides,
  buildWeekGlimpse, defaultQueueState, fmtWeekLabel, fmtWeekSpan, isLiftItem, modalityOf, planById, projectPlan,
  reconcileQueue, shiftYmd, slotKey, sortStripModalities, todayItemsFromQueue,
  type ExtraWorkout, type PlanStepOverride, type QueueState, type StripModality, type WeekDayCell,
} from '../src/domain/plan';
import { programById } from '../src/domain/programs';
import { build20261221Disney10kMigration } from '../src/intervals/calendar';
import { LIBRARY_BY_ID } from '../src/lifts/library';
import { PHASE1_ROUTINES, PHASE2_EXERCISE_CAMS, PHASE2_ROUTINES, SEED_EX_ROWS, matchRoutineByTitle } from '../src/lifts/seed';
import { EQUIPMENT_LABEL, type Equipment, type WorkoutMeta } from '../src/types';
import { groupDayLogs, renderCompletedCardioSlot, renderDayZoomCard, resolveDayZoom, todayCompletedItems } from '../src/ui/dayZoom';
import { weekStripCard } from '../src/ui/chrome';

describe('local rolling schedule & queue reconciliation', () => {
  it('returns today items synchronously for Step 2 (index 1: Upper 1 + Z5 #1) without Intervals events', () => {
    const res = reconcileQueue({
      plan: PHASE1_PLAN,
      state: defaultQueueState(),
      activities: [],
      today: '2026-11-16',
      tomorrow: '2026-11-17',
    });
    expect(res.nextState.stepIndex).toBe(1);
    expect(res.nextState.stagedDate).toBe('2026-11-16');

    const todayItems = todayItemsFromQueue(PHASE1_PLAN, res.nextState, '2026-11-16');
    expect(todayItems).toHaveLength(2);
    expect(todayItems.map((i) => i.planSlot)).toEqual(['1:0', '1:1']);
    expect(todayItems[0].equipment).toBe('strength');
    expect(todayItems[1].equipment).toBe('airbike');
  });

  it('keeps the second slot on Today when only the first slot finishes', () => {
    const res = reconcileQueue({
      plan: PHASE1_PLAN,
      state: { ...defaultQueueState(), completedSlots: [0], stagedDate: '2026-11-16' },
      activities: [],
      today: '2026-11-16',
      tomorrow: '2026-11-17',
    });
    expect(res.nextState.stepIndex).toBe(1);
    const items = todayItemsFromQueue(PHASE1_PLAN, res.nextState, '2026-11-16');
    expect(items.map((i) => i.planSlot)).toEqual(['1:1']);
  });

  it('advances to Step 3 tomorrow once all slots finish', () => {
    const res = reconcileQueue({
      plan: PHASE1_PLAN,
      state: { ...defaultQueueState(), completedSlots: [0, 1], stagedDate: '2026-11-16' },
      activities: [],
      today: '2026-11-16',
      tomorrow: '2026-11-17',
    });
    expect(res.nextState.stepIndex).toBe(2);
    expect(res.nextState.stagedDate).toBe('2026-11-17');
    expect(todayItemsFromQueue(PHASE1_PLAN, res.nextState, '2026-11-16')).toEqual([]);
  });

  it('slides an unfinished day forward to today automatically when a day is missed', () => {
    const res = reconcileQueue({
      plan: PHASE1_PLAN,
      state: { planId: 'phase1', stepIndex: 2, completedSlots: [], stagedDate: '2026-11-17', consumedIds: [] },
      activities: [],
      today: '2026-11-19',
      tomorrow: '2026-11-20',
    });
    expect(res.nextState.stepIndex).toBe(2);
    expect(res.nextState.stagedDate).toBe('2026-11-19');
    expect(todayItemsFromQueue(PHASE1_PLAN, res.nextState, '2026-11-19').map((i) => i.planSlot)).toEqual(['2:0']);
  });

  it('auto-completes a Spin Z2 slot from an external MyWhoosh activity while ignoring Armory uploads', () => {
    const res = reconcileQueue({
      plan: PHASE1_PLAN,
      state: { planId: 'phase1', stepIndex: 2, completedSlots: [], stagedDate: '2026-11-19', consumedIds: [] },
      activities: [
        { id: 'armory-echo', type: 'VirtualRide', external_id: 'armory-abc', start_date_local: '2026-11-19T06:00:00' },
        { id: 'mywhoosh-99', type: 'VirtualRide', name: 'MyWhoosh Free Ride', start_date_local: '2026-11-19T07:30:00' },
      ],
      today: '2026-11-19',
      tomorrow: '2026-11-20',
    });
    expect(res.nextState.stepIndex).toBe(3);
    expect(res.nextState.consumedIds).toEqual(['mywhoosh-99']);
    expect(res.nextState.stagedDate).toBe('2026-11-20');
  });

  it('tracks skipped slots distinctly from completed slots across advance and projection', () => {
    // User skips Z5 (1:1) on Mon while leaving Upper 1 (1:0) pending
    const mid = reconcileQueue({
      plan: PHASE1_PLAN,
      state: { ...defaultQueueState(), stagedDate: '2026-11-16', skippedSlots: { '1:1': '2026-11-16' } },
      activities: [],
      today: '2026-11-16',
      tomorrow: '2026-11-17',
    });
    expect(mid.nextState.stepIndex).toBe(1);
    expect(todayItemsFromQueue(PHASE1_PLAN, mid.nextState, '2026-11-16').map((i) => i.planSlot)).toEqual(['1:0']);

    // Upper 1 (1:0) finishes -> Step 1 advances to Step 2, while 1:1 stays skipped (NOT slotDone)
    const after = reconcileQueue({
      plan: PHASE1_PLAN,
      state: { ...mid.nextState, completedSlots: [0] },
      activities: [],
      today: '2026-11-16',
      tomorrow: '2026-11-17',
    });
    expect(after.nextState.stepIndex).toBe(2);
    const proj = projectPlan(PHASE1_PLAN, after.nextState, '2026-11-17', 0);
    expect(proj[1].slotStates).toEqual(['done', 'skipped']);
    expect(proj[1].slotDone).toEqual([true, false]);
    expect(proj[1].slotDates[1]).toBe('2026-11-16');
  });

  it('handles Push to tomorrow vs Add to tomorrow (carryOver) cleanly', () => {
    // Push slot 1 to tomorrow: holds step 1 until slot 1 completes
    const pushed = reconcileQueue({
      plan: PHASE1_PLAN,
      state: { ...defaultQueueState(), completedSlots: [0], stagedDate: '2026-11-16', slotDates: { 1: '2026-11-17' } },
      activities: [],
      today: '2026-11-16',
      tomorrow: '2026-11-17',
    });
    expect(pushed.nextState.stepIndex).toBe(1);
    expect(todayItemsFromQueue(PHASE1_PLAN, pushed.nextState, '2026-11-17').map((i) => i.planSlot)).toEqual(['1:1']);

    // Add slot 1 to tomorrow (carryOver): advances queue to Step 2 while surfacing 1:1 + 2:0 on tomorrow
    const carried = reconcileQueue({
      plan: PHASE1_PLAN,
      state: { ...defaultQueueState(), completedSlots: [0], stagedDate: '2026-11-16', carryOver: [{ planSlot: '1:1', date: '2026-11-17' }] },
      activities: [],
      today: '2026-11-16',
      tomorrow: '2026-11-17',
    });
    expect(carried.nextState.stepIndex).toBe(2);
    expect(carried.nextState.stagedDate).toBe('2026-11-17');
    const tomorrowItems = todayItemsFromQueue(PHASE1_PLAN, carried.nextState, '2026-11-17');
    expect(tomorrowItems.map((i) => i.planSlot)).toEqual(['1:1', '2:0']);
    expect(tomorrowItems[0].carried).toBe(true);
  });

  it('ignores activities already paired to an external event when matching unpaired slots', () => {
    const res = reconcileQueue({
      plan: PHASE1_PLAN,
      state: { planId: 'phase1', stepIndex: 2, completedSlots: [], stagedDate: '2026-11-17', consumedIds: [] },
      activities: [{ id: 'carry-z5-done', type: 'VirtualRide', start_date_local: '2026-11-17T07:00:00', paired_event_id: 999 }],
      today: '2026-11-17',
      tomorrow: '2026-11-18',
    });
    expect(res.nextState.stepIndex).toBe(2);
    expect(res.nextState.completedSlots).toEqual([]);
  });

  it('projects future weeks skipping restDay (Sunday) and consuming zero days for doneEarly steps', () => {
    const state = {
      ...defaultQueueState(),
      stepIndex: 1, // Mon 2026-11-16 = Step 1 (Wk1 Day 2)
      stagedDate: '2026-11-16',
      doneEarly: { [slotKey(4, 0)]: '2026-11-15' }, // Step 4 (Upper 2) done early
      stepDates: { 0: '2026-11-15' },
    };
    const proj = projectPlan(PHASE1_PLAN, state, '2026-11-16', 0);
    expect(proj[0]).toMatchObject({ status: 'done', date: '2026-11-15' });
    expect(proj[1]).toMatchObject({ status: 'current', date: '2026-11-16' }); // Mon
    expect(proj[2]).toMatchObject({ status: 'upcoming', date: '2026-11-17' }); // Tue
    expect(proj[3]).toMatchObject({ status: 'upcoming', date: '2026-11-18' }); // Wed
    expect(proj[4]).toMatchObject({ status: 'early', date: '2026-11-15' }); // skipped on projection
    expect(proj[5]).toMatchObject({ status: 'upcoming', date: '2026-11-19' }); // Thu (pulled in)
    expect(proj[6]).toMatchObject({ status: 'upcoming', date: '2026-11-20' }); // Fri
    expect(proj[7]).toMatchObject({ status: 'upcoming', date: '2026-11-21' }); // Sat

    const projNormal = projectPlan(PHASE1_PLAN, { ...defaultQueueState(), stepIndex: 1, stagedDate: '2026-11-16' }, '2026-11-16', 0);
    expect(projNormal[6].date).toBe('2026-11-21'); // Sat
    expect(projNormal[7].date).toBe('2026-11-23'); // Sun 22 skipped -> Mon 23
  });

  it('auto-skips completed doneEarly future steps on advance and respects restDay', () => {
    const res = reconcileQueue({
      plan: PHASE1_PLAN,
      state: {
        planId: 'phase1',
        stepIndex: 5,
        completedSlots: [0, 1], // Z5 + weekly Ruck
        stagedDate: '2026-11-21', // Sat
        doneEarly: { [slotKey(6, 0)]: '2026-11-20', [slotKey(7, 0)]: '2026-11-20' },
        consumedIds: [],
      },
      activities: [],
      today: '2026-11-21',
      tomorrow: '2026-11-22', // Sunday!
      restDay: 0,
    });
    expect(res.nextState.stepIndex).toBe(7); // skipped step 6
    expect(res.nextState.completedSlots).toEqual([0]); // slot 0 absorbed from doneEarly
    expect(res.nextState.stagedDate).toBe('2026-11-23'); // Sun 22 rest day skipped -> Mon 23
  });

  it('attributes out-of-order Upper 2 or Z2 audibles to future matching slots without clearing Lower 2 or Z5', () => {
    const rLift = reconcileQueue({
      plan: PHASE1_PLAN,
      state: { planId: 'phase1', stepIndex: 3, completedSlots: [], stagedDate: '2026-11-18', consumedIds: [] },
      activities: [{ id: 'lift-u2', type: 'WeightTraining', name: 'Upper 2', start_date_local: '2026-11-18T18:00:00' }],
      today: '2026-11-18',
      tomorrow: '2026-11-19',
    });
    expect(rLift.nextState.stepIndex).toBe(3);
    expect(rLift.nextState.completedSlots).toEqual([]);
    expect(rLift.nextState.doneEarly?.[slotKey(4, 0)]).toBe('2026-11-18');

    const rCardio = reconcileQueue({
      plan: PHASE1_PLAN,
      state: { planId: 'phase1', stepIndex: 5, completedSlots: [], stagedDate: '2026-11-20', consumedIds: [] },
      activities: [{ id: 'spin-z2', type: 'VirtualRide', name: 'Spin Bike Z2', start_date_local: '2026-11-20T07:00:00' }],
      today: '2026-11-20',
      tomorrow: '2026-11-21',
    });
    expect(rCardio.nextState.stepIndex).toBe(5);
    expect(rCardio.nextState.doneEarly?.[slotKey(8, 0)]).toBe('2026-11-20');
  });

  it('builds a Sunday-Saturday week glimpse, supports week anchors, and formats week spans', () => {
    expect(fmtWeekSpan('2026-11-15')).toBe('NOV 15 – 21');
    expect(fmtWeekSpan('2026-11-29')).toBe('NOV 29 – DEC 5');

    const today = '2026-11-16'; // Mon
    const proj = projectPlan(PHASE1_PLAN, { ...defaultQueueState(), stepIndex: 1, stagedDate: today }, today, 0);
    const logged = new Map<string, { equipment: Equipment; name: string }[]>([
      ['2026-11-15', [{ equipment: 'strength', name: 'Lower 1' }]],
    ]);
    const cells = buildWeekGlimpse({ today, proj, loggedByDate: logged });
    expect(cells).toHaveLength(7);
    expect(cells.map((c) => c.ymd)).toEqual([
      '2026-11-15', '2026-11-16', '2026-11-17', '2026-11-18', '2026-11-19', '2026-11-20', '2026-11-21',
    ]);
    expect(cells[0]).toMatchObject({ kind: 'done', equipments: ['strength'] }); // Sun logged
    expect(cells[1]).toMatchObject({ isToday: true, kind: 'today', equipments: ['strength', 'airbike'] }); // Mon Step 1
    expect(cells[2]).toMatchObject({ kind: 'upcoming', equipments: ['spin'] }); // Tue Step 2
    expect(cells[3]).toMatchObject({ kind: 'upcoming', equipments: ['strength'] }); // Wed Step 3

    const futureCells = buildWeekGlimpse({ today, anchorYmd: '2026-11-25', proj, loggedByDate: new Map() });
    expect(futureCells.map((c) => c.ymd)).toEqual([
      '2026-11-22', '2026-11-23', '2026-11-24', '2026-11-25', '2026-11-26', '2026-11-27', '2026-11-28',
    ]);
    expect(futureCells.every((c) => !c.isToday && !c.isPast)).toBe(true);
    expect(futureCells[0].kind).toBe('rest'); // Sunday rest day
  });

  it('surfaces carry-over ExtraWorkout (Upper 1 skipped exercises) on Today and slides until completed', () => {
    const state = {
      ...defaultQueueState(),
      stepIndex: 2,
      stagedDate: '2026-11-17',
      extras: [{
        id: 'u1-finish-2026-11-16',
        name: 'Upper 1 (Finish)',
        date: '2026-11-17',
        equipment: 'strength' as const,
        seconds: 1800,
        description: 'Skipped yesterday',
        items: UPPER1_FINISH_ITEMS,
      }],
    };
    const items = todayItemsFromQueue(PHASE1_PLAN, state, '2026-11-17');
    expect(items.map((i) => i.planSlot)).toEqual(['extra:u1-finish-2026-11-16', '2:0']);
    expect(items[0].items?.map((x) => x.exId)).toEqual([
      'seated-dumbbell-shoulder-press',
      'pull-up',
      'dumbbell-lateral-raise',
      'cable-triceps-pushdown',
    ]);

    // If not done on Nov 17, reconcileQueue slides date forward to Nov 18
    const rolled = reconcileQueue({ plan: PHASE1_PLAN, state, activities: [], today: '2026-11-18', tomorrow: '2026-11-19' });
    expect(rolled.nextState.extras?.[0].date).toBe('2026-11-18');
  });

  it('tracks removedSlots independently from skippedSlots and advances queue without marking skipped or done', () => {
    const mid = reconcileQueue({
      plan: PHASE1_PLAN,
      state: { ...defaultQueueState(), stagedDate: '2026-11-16', removedSlots: { '1:1': '2026-11-16' } },
      activities: [],
      today: '2026-11-16',
      tomorrow: '2026-11-17',
    });
    expect(todayItemsFromQueue(PHASE1_PLAN, mid.nextState, '2026-11-16').map((i) => i.planSlot)).toEqual(['1:0']);

    const after = reconcileQueue({
      plan: PHASE1_PLAN,
      state: { ...mid.nextState, completedSlots: [0] },
      activities: [],
      today: '2026-11-16',
      tomorrow: '2026-11-17',
    });
    expect(after.nextState.stepIndex).toBe(2);

    const removedAll = reconcileQueue({
      plan: PHASE1_PLAN,
      state: { ...after.nextState, removedSlots: { ...after.nextState.removedSlots, '2:0': '2026-11-17' } },
      activities: [],
      today: '2026-11-17',
      tomorrow: '2026-11-18',
    });
    expect(removedAll.nextState.stepIndex).toBe(3);

    const proj = projectPlan(PHASE1_PLAN, removedAll.nextState, '2026-11-18', 0);
    expect(proj[1].slotStates).toEqual(['done', 'removed']);
    expect(proj[1].slotDone).toEqual([true, false]);
    expect(proj[1].status).toBe('done');
    expect(proj[2].slotStates).toEqual(['removed']);
    expect(proj[2].status).toBe('removed');
  });

  it('shows externally synced and marked-done workouts as done (never REST) in week glimpse and preserves yesterday activity dates on overnight rollover', () => {
    // 1) Past day & today satisfied externally or via Mark done without local IndexedDB logs
    const today = '2026-11-18';
    const logged = new Map<string, { equipment: Equipment; name: string }[]>([
      ['2026-11-15', [{ equipment: 'strength', name: 'Lower 1' }]],
      ['2026-11-16', [{ equipment: 'strength', name: 'Upper 1' }]],
    ]);
    const projPastDone = projectPlan(PHASE1_PLAN, {
      ...defaultQueueState(),
      stepIndex: 3,
      stagedDate: today,
      stepDates: { 0: '2026-11-15', 1: '2026-11-16', 2: '2026-11-17' },
    }, today, 0);
    const cells = buildWeekGlimpse({ today, proj: projPastDone, loggedByDate: logged });
    expect(cells[2]).toMatchObject({ ymd: '2026-11-17', isPast: true, kind: 'done', equipments: ['spin'] });

    // 2) Today finished via external activity or Mark done with zero remaining work renders as done, not rest
    const projTodayDone = projectPlan(PHASE1_PLAN, {
      ...defaultQueueState(),
      stepIndex: 3,
      stagedDate: '2026-11-18',
      stepDates: { 0: '2026-11-15', 1: '2026-11-16', 2: '2026-11-17' },
    }, '2026-11-17', 0);
    const todayDoneCells = buildWeekGlimpse({ today: '2026-11-17', proj: projTodayDone, loggedByDate: logged });
    expect(todayDoneCells[2]).toMatchObject({ ymd: '2026-11-17', isToday: true, kind: 'done', equipments: ['spin'] });

    // 3) ExtraWorkout marked done on a past date without a local log also counts as done
    const extraDoneCells = buildWeekGlimpse({
      today: '2026-11-18',
      proj: projTodayDone,
      loggedByDate: logged,
      extras: [{
        id: 'manual-spin',
        name: 'Spin Calibration',
        date: '2026-11-17',
        doneDate: '2026-11-17',
        equipment: 'spin',
        seconds: 1800,
        description: 'Manual mark done',
      }],
    });
    expect(extraDoneCells[2]).toMatchObject({ ymd: '2026-11-17', kind: 'done', equipments: ['spin'] });

    // 4) Overnight rollover: syncLocalState bumped stagedDate to '2026-11-18' before fetchActivities returned yesterday's VirtualRide
    const overnight = reconcileQueue({
      plan: PHASE1_PLAN,
      state: {
        ...defaultQueueState(),
        stepIndex: 2,
        stagedDate: '2026-11-18',
        stepDates: { 0: '2026-11-15', 1: '2026-11-16' },
      },
      activities: [{
        id: 'i211470269',
        type: 'VirtualRide',
        name: 'Bowflex C7 Calibration',
        start_date_local: '2026-11-17T19:46:20',
      }],
      today: '2026-11-18',
      tomorrow: '2026-11-19',
    });
    expect(overnight.nextState.stepIndex).toBe(3);
    expect(overnight.nextState.stepDates?.[2]).toBe('2026-11-17');
    expect(overnight.nextState.stagedDate).toBe('2026-11-18');
  });

  it('renders 3-4+ unique modalities in the week strip grid, surfaces Ruck as its own modality without checking off Strength, and shows Day Zoom overload warning for 3+ pending sessions', () => {
    const day3: WeekDayCell = {
      ymd: '2026-11-19',
      dow: 4,
      isToday: true,
      isPast: false,
      kind: 'today',
      equipments: ['strength', 'airbike', 'spin'],
      stepIndices: [1, 2],
    };
    const day4: WeekDayCell = {
      ymd: '2026-11-20',
      dow: 5,
      isToday: false,
      isPast: false,
      kind: 'upcoming',
      equipments: ['strength', 'airbike', 'spin', 'ruck'],
      stepIndices: [3],
    };
    const day5: WeekDayCell = {
      ymd: '2026-11-21',
      dow: 6,
      isToday: false,
      isPast: false,
      kind: 'upcoming',
      equipments: ['strength', 'airbike', 'spin', 'treadmill', 'ruck'],
      stepIndices: [4],
    };
    const stripHtml = weekStripCard([day3, day4, day5], '2026-11-19', '2026-11-19');
    expect(stripHtml).toContain('class="wk-lanes"');
    expect(stripHtml).toContain('class="wk-lane wk-l1"');
    expect(stripHtml).toContain('class="wk-lane wk-l2 pair"');
    expect(stripHtml).toContain('class="wk-lane wk-l2 trio"');
    expect(stripHtml).toContain('wk-ico ruck');
    expect(stripHtml).toContain('>+2</i>');

    // Deduplication in buildWeekGlimpse: 2 strength + airbike + spin = 3 unique icons
    const today = '2026-11-19';
    const proj = projectPlan(PHASE1_PLAN, { ...defaultQueueState(), stepIndex: 1, stagedDate: today }, today, 0);
    const cells = buildWeekGlimpse({
      today,
      proj,
      todayEquipment: ['strength', 'strength', 'airbike', 'spin'],
      loggedByDate: new Map<string, { equipment: StripModality; name: string }[]>([
        ['2026-11-18', [{ equipment: 'ruck', name: 'Weighted Ruck' }]],
      ]),
    });
    const wedCell = cells.find((c) => c.ymd === '2026-11-18')!;
    expect(wedCell.kind).toBe('done');
    expect(wedCell.equipments).toEqual(['ruck']);
    const thuCell = cells.find((c) => c.ymd === '2026-11-19')!;
    expect(thuCell.equipments).toEqual(['strength', 'airbike', 'spin']);

    // Saved Ruck meta (stored under equipment='strength', programId='ruck') appears in groupDayLogs & card,
    // AND does NOT falsely mark planned Strength as completed in resolveDayZoom.
    const ruckMeta: WorkoutMeta = {
      id: 'ruck-1',
      equipment: 'strength',
      programId: 'ruck',
      name: 'Morning Ruck',
      startEpochMs: new Date(2026, 10, 19, 8, 0, 0).getTime(),
      status: 'saved',
      seconds: 2400,
      kj: 0,
      avgW: 0,
      maxW: 0,
      avgHr: 128,
      maxHr: 142,
      rpe: 6,
      eventId: null,
      upload: 'done',
      patched: true,
      activityId: 'act-r1',
      lastError: null,
    };
    expect(modalityOf(ruckMeta)).toBe('ruck');
    const grouped = groupDayLogs([], [ruckMeta]);
    expect(grouped.byDate.get('2026-11-19')?.cardio).toHaveLength(1);
    expect(grouped.summaryByDate.get('2026-11-19')).toEqual([{ equipment: 'ruck', name: 'Morning Ruck' }]);
    const cardHtml = renderCompletedCardioSlot(ruckMeta);
    expect(cardHtml).toContain('cal-ico ruck');
    expect(cardHtml).toContain('Ruck · 40 min');

    const res = resolveDayZoom({
      ymd: today,
      today,
      proj,
      dayLog: grouped.byDate.get(today),
      extras: [],
      restDay: 0,
    });
    expect(res.pendingSlots.some((x) => x.slot.equipment === 'strength')).toBe(true);

    // Day Zoom overload banner for 3+ pending sessions, hidden for <3
    const extras: ExtraWorkout[] = [
      { id: 'ex-1', name: 'Extra Bike', date: today, equipment: 'spin', seconds: 1500, description: 'Z2' },
    ];
    const lookup = { exOf: () => undefined, rowOf: () => undefined, prevOf: () => null, routines: [], prs: new Map(), unit: 'lb' as const };
    const zoom3 = renderDayZoomCard({ ymd: today, today, proj, extras, restDay: 0, lookup });
    expect(zoom3).toContain('dz-overload');
    expect(zoom3).toContain('3 sessions scheduled');
    const zoom2 = renderDayZoomCard({ ymd: today, today, proj, extras: [], restDay: 0, lookup });
    expect(zoom2).not.toContain('dz-overload');
    expect(EQUIPMENT_LABEL.strength).toBe('Strength');
  });

  it('keeps Day 6 Ruck in Wks 1–2 and drops Ruck & Spin Z2 from Step 17 through Disney 10K (Steps 17–43)', () => {
    for (const wk of [1, 2]) {
      const step = PHASE1_PLAN.steps.find((x) => x.week === wk && x.day === 6)!;
      const ruck = step.slots.find((sl) => sl.programId === 'ruck')!;
      expect(ruck).toBeTruthy();
      expect(modalityOf(ruck)).toBe('ruck');
      expect(isLiftItem(ruck)).toBe(false);
      expect(activityMatchesSlot({ type: 'Walk' }, ruck)).toBe(true);
      expect(activityMatchesSlot({ type: 'WeightTraining' }, ruck)).toBe(false);
    }

    const tail = PHASE1_PLAN.steps.slice(17);
    expect(tail.some((st) => st.slots.some((sl) => sl.programId === 'ruck'))).toBe(false);
    expect(tail.some((st) => st.slots.some((sl) => sl.equipment === 'spin'))).toBe(false);

    const proj = projectPlan(
      PHASE1_PLAN,
      { ...defaultQueueState(), stepIndex: 17, stagedDate: '2026-12-09' },
      '2026-12-09',
      0,
    );
    const raceStep = proj[43];
    expect(raceStep.step.week).toBe(8);
    expect(raceStep.step.day).toBe(2);
    expect(raceStep.date).toBe('2027-01-08');
    expect(raceStep.step.slots[0].programId).toBe('tread-disney-10k');

    // All Galloway interval runs from Step 17 onward have >= 2 calendar days spacing
    const gallowayDates = proj
      .slice(17)
      .filter((p) => p.step.slots.some((sl) => (sl.programId ?? '').startsWith('tread-galloway-') || sl.programId === 'tread-disney-10k'))
      .map((p) => p.date!);
    expect(gallowayDates.length).toBeGreaterThanOrEqual(10);
    for (let i = 1; i < gallowayDates.length; i++) {
      const d0 = new Date(gallowayDates[i - 1] + 'T00:00:00Z').getTime();
      const d1 = new Date(gallowayDates[i] + 'T00:00:00Z').getTime();
      expect((d1 - d0) / 86_400_000).toBeGreaterThanOrEqual(2);
    }

    // Weekly Z5 count: 1x/wk in Wks 4–6, 0 in Wks 7–8
    for (const wk of [4, 5, 6]) {
      const z5Count = PHASE1_PLAN.steps
        .filter((s) => s.week === wk)
        .reduce((n, s) => n + s.slots.filter((sl) => sl.equipment === 'airbike').length, 0);
      expect(z5Count).toBe(1);
    }
    for (const wk of [7, 8]) {
      const z5Count = PHASE1_PLAN.steps
        .filter((s) => s.week === wk)
        .reduce((n, s) => n + s.slots.filter((sl) => sl.equipment === 'airbike').length, 0);
      expect(z5Count).toBe(0);
    }
  });

  it('prevents a dual-logged external Z2 ride on the same day from stealing future Step 20 Z2 as doneEarly', () => {
    const dupWahoo = {
      id: 'i218853528',
      type: 'VirtualRide',
      name: 'Bowflex C7 Z2',
      start_date_local: '2026-12-05T19:52:04',
    };

    // Case A: Step 14 is still active with slot 1 (Spin Bike Z2 25m) already completed today
    const resMidStep = reconcileQueue({
      plan: PHASE1_PLAN,
      state: {
        planId: 'phase1',
        stepIndex: 14,
        completedSlots: [1],
        slotDates: { 1: '2026-12-05' },
        stagedDate: '2026-12-05',
        consumedIds: [],
      },
      activities: [dupWahoo],
      today: '2026-12-05',
      tomorrow: '2026-12-06',
    });
    expect(resMidStep.nextState.doneEarly?.[slotKey(20, 1)]).toBeUndefined();
    expect(resMidStep.nextState.consumedIds).toContain('i218853528');

    // Case B: Step 14 already finished today and advanced to Step 15
    const resAdvanced = reconcileQueue({
      plan: PHASE1_PLAN,
      state: {
        planId: 'phase1',
        stepIndex: 15,
        completedSlots: [],
        stepDates: { 14: '2026-12-05' },
        stagedDate: '2026-12-07',
        consumedIds: [],
      },
      activities: [dupWahoo],
      today: '2026-12-05',
      tomorrow: '2026-12-06',
    });
    expect(resAdvanced.nextState.doneEarly?.[slotKey(20, 1)]).toBeUndefined();
    expect(resAdvanced.nextState.consumedIds).toContain('i218853528');
  });

  it('orders calendar strip modalities canonically with strength first, ruck second, and cardio bottom across past, today, upcoming, and weekStripCard', () => {
    expect(sortStripModalities(['ruck', 'treadmill', 'airbike', 'strength', 'spin'])).toEqual([
      'strength', 'ruck', 'treadmill', 'airbike', 'spin',
    ]);

    const today = '2026-12-09'; // Wed: Step 17 (AirBike Z5) + carry-over Strength extra
    const proj = projectPlan(PHASE1_PLAN, { ...defaultQueueState(), stepIndex: 17, stagedDate: today }, today, 0);
    const extras: ExtraWorkout[] = [
      { id: 'u2-finish', name: 'Upper 2 (Finish)', date: today, equipment: 'strength', seconds: 1800, description: 'Carry-over' },
      { id: 'u1-extra', name: 'Upper 1 Extra', date: '2026-12-12', equipment: 'strength', seconds: 1800, description: 'Upcoming extra' },
      { id: 'sat-ruck', name: 'Ruck', date: '2026-12-12', equipment: 'strength', programId: 'ruck', seconds: 1800, description: 'Ruck' },
    ];
    const logged = new Map<string, { equipment: StripModality; name: string }[]>([
      ['2026-12-08', [{ equipment: 'treadmill', name: 'Run' }, { equipment: 'strength', name: 'Upper 2' }]],
    ]);
    const cells = buildWeekGlimpse({
      today,
      proj,
      todayEquipment: ['airbike', 'strength'],
      extras,
      loggedByDate: logged,
    });
    expect(cells.find((c) => c.ymd === '2026-12-08')?.equipments).toEqual(['strength', 'treadmill']);
    expect(cells.find((c) => c.ymd === '2026-12-09')?.equipments).toEqual(['strength', 'airbike']);
    expect(cells.find((c) => c.ymd === '2026-12-12')?.equipments).toEqual(['strength', 'ruck', 'treadmill']);

    const unsortedHtml = weekStripCard([{
      ymd: today,
      dow: 3,
      isToday: true,
      isPast: false,
      kind: 'today',
      equipments: ['airbike', 'strength'],
      stepIndices: [17],
    }], today, today);
    expect(unsortedHtml.indexOf('wk-ico strength')).toBeLessThan(unsortedHtml.indexOf('wk-ico airbike'));

    // Ruck + AirBike day keeps Lane 1 blank (using scoped wk-lane-empty, never colliding with global .empty) and puts Ruck left of AirBike in Lane 2 pair
    const ruckCardioHtml = weekStripCard([{
      ymd: '2026-12-12',
      dow: 6,
      isToday: false,
      isPast: false,
      kind: 'upcoming',
      equipments: ['airbike', 'ruck'],
      stepIndices: [],
    }], today, today);
    expect(ruckCardioHtml).toContain('class="wk-lane wk-l1 wk-lane-empty"');
    expect(ruckCardioHtml).not.toMatch(/class="wk-lane[^"]*\sempty(?:\s|")/);
    expect(ruckCardioHtml).toContain('class="wk-lane wk-l2 pair"');
    expect(ruckCardioHtml.indexOf('wk-ico ruck')).toBeLessThan(ruckCardioHtml.indexOf('wk-ico airbike'));

    // Cardio-only day keeps Lane 1 empty and places treadmill in Lane 2
    const cardioOnlyHtml = weekStripCard([{
      ymd: '2026-12-12',
      dow: 6,
      isToday: false,
      isPast: false,
      kind: 'upcoming',
      equipments: ['treadmill'],
      stepIndices: [],
    }], today, today);
    expect(cardioOnlyHtml).toContain('<span class="wk-lane wk-l1 wk-lane-empty" aria-hidden="true"></span><span class="wk-lane wk-l2"><i class="wk-ico treadmill">');

    // Rest days share the exact same .wk-lanes wrapper so all-rest weeks never jump in height,
    // and Strength-only days use wk-lane-empty on Lane 2 without colliding with global .empty
    const restAndStrengthHtml = weekStripCard([
      { ymd: '2026-12-13', dow: 0, isToday: false, isPast: false, kind: 'rest', equipments: [], stepIndices: [] },
      { ymd: '2026-12-14', dow: 1, isToday: false, isPast: false, kind: 'upcoming', equipments: ['strength'], stepIndices: [] },
    ], today, today);
    expect(restAndStrengthHtml).toContain('<span class="wk-lanes wk-lanes-rest"><span class="wk-rest">REST</span></span>');
    expect(restAndStrengthHtml).toContain('<span class="wk-lane wk-l2 wk-lane-empty" aria-hidden="true"></span>');
    expect(restAndStrengthHtml).not.toMatch(/class="wk-lane[^"]*\sempty(?:\s|")/);

    // Exhaustive 2^5 = 32 modality subsets never emit bare .empty on lanes and always render both lanes
    const allMods: StripModality[] = ['strength', 'ruck', 'treadmill', 'airbike', 'spin'];
    for (let mask = 0; mask < 32; mask++) {
      const eqs = allMods.filter((_, i) => (mask & (1 << i)) !== 0);
      const html = weekStripCard([{
        ymd: '2026-12-25',
        dow: 5,
        isToday: false,
        isPast: false,
        kind: eqs.length ? 'upcoming' : 'rest',
        equipments: [...eqs].reverse(),
        stepIndices: [],
      }], today, today);
      expect(html).not.toMatch(/class="wk-lane[^"]*\sempty(?:\s|")/);
      expect(html).toContain('class="wk-lanes');
      if (eqs.length > 0) {
        expect(html).toContain('wk-l1');
        expect(html).toContain('wk-l2');
      }
    }
  });

  it('carries unfinished Galloway over on partial-day rollover, advances to Z5, and never ghosts completed Upper 2 onto today', () => {
    const dec16Upper2Done = {
      ...defaultQueueState(),
      stepIndex: 22,
      completedSlots: [0],
      completedSlotDates: { 0: '2026-12-16' },
      stagedDate: '2026-12-16',
      stepDates: { 21: '2026-12-15' },
    };

    // Reconcile on Dec 17 morning
    const dec17 = reconcileQueue({
      plan: PHASE1_PLAN,
      state: dec16Upper2Done,
      activities: [],
      today: '2026-12-17',
      tomorrow: '2026-12-18',
      restDay: 0,
    });
    expect(dec17.nextState.stepIndex).toBe(23);
    expect(dec17.nextState.stepDates?.[22]).toBe('2026-12-16');
    expect(dec17.nextState.stagedDate).toBe('2026-12-17');
    expect(dec17.nextState.carryOver).toEqual([{ planSlot: '22:1', date: '2026-12-17' }]);

    const todayItems = todayItemsFromQueue(PHASE1_PLAN, dec17.nextState, '2026-12-17');
    expect(todayItems.map((i) => i.planSlot)).toEqual(['22:1', '23:0']);
    expect(todayItems[0].carried).toBe(true);

    const proj = projectPlan(PHASE1_PLAN, dec17.nextState, '2026-12-17', 0);
    expect(proj[22].slotStates).toEqual(['done', 'pending']);
    expect(proj[22].slotDates).toEqual(['2026-12-16', '2026-12-17']);
    expect(proj[23].slotDates).toEqual(['2026-12-17']);

    const lookup = { exOf: () => undefined, rowOf: () => undefined, prevOf: () => null, routines: [], prs: new Map(), unit: 'lb' as const };
    const completedToday = todayCompletedItems(undefined, lookup, { today: '2026-12-17', proj, extras: dec17.nextState.extras });
    expect(completedToday).toEqual([]);

    const zoomToday = resolveDayZoom({ ymd: '2026-12-17', today: '2026-12-17', proj, restDay: 0 });
    expect(zoomToday.externalDoneSlots).toEqual([]);
    expect(zoomToday.pendingSlots.map((x) => slotKey(x.p.step.index, x.slotIndex))).toEqual(['22:1', '23:0']);

    const zoomDec16 = resolveDayZoom({ ymd: '2026-12-16', today: '2026-12-17', proj, restDay: 0 });
    expect(zoomDec16.externalDoneSlots.map((x) => slotKey(x.p.step.index, x.slotIndex))).toEqual(['22:0']);

    const week = buildWeekGlimpse({ today: '2026-12-17', proj, loggedByDate: new Map() });
    expect(week.find((c) => c.ymd === '2026-12-16')?.equipments).toEqual(['strength']);
    expect(week.find((c) => c.ymd === '2026-12-17')?.equipments).toEqual(['treadmill', 'airbike']);

    // Finishing carried-over Galloway (22:1) on Dec 17 stamps 22:1 on Dec 17 while keeping 22:0 on Dec 16
    const afterGalloway = reconcileQueue({
      plan: PHASE1_PLAN,
      state: {
        ...dec17.nextState,
        doneEarly: { ...(dec17.nextState.doneEarly ?? {}), '22:1': '2026-12-17' },
        carryOver: [],
      },
      activities: [],
      today: '2026-12-17',
      tomorrow: '2026-12-18',
      restDay: 0,
    });
    const projAfter = projectPlan(PHASE1_PLAN, afterGalloway.nextState, '2026-12-17', 0);
    expect(projAfter[22].slotDates).toEqual(['2026-12-16', '2026-12-17']);
  });

  it('self-heals an already-rolled-over partial step using scheduleLog completion and rollover dates idempotently', () => {
    const staleDec17State = {
      ...defaultQueueState(),
      stepIndex: 22,
      completedSlots: [0],
      stagedDate: '2026-12-17',
      slotDates: {},
      carryOver: [],
      stepDates: { 21: '2026-12-15' },
      scheduleLog: [
        {
          id: 'ev-1',
          ts: 1797471685598,
          ymd: '2026-12-16',
          action: 'completed' as const,
          planSlot: '22:0',
          stepIndex: 22,
          slotIndex: 0,
          slotName: 'Strength Train — Wk 4 · Day 5 Upper 2',
          equipment: 'strength' as const,
          fromYmd: '2026-12-16',
          toYmd: '2026-12-16',
        },
        {
          id: 'ev-2',
          ts: 1797510464229,
          ymd: '2026-12-17',
          action: 'missed_rollover' as const,
          planSlot: '22:1',
          stepIndex: 22,
          slotIndex: 1,
          slotName: 'Galloway 1:1 (25m)',
          equipment: 'treadmill' as const,
          fromYmd: '2026-12-16',
          toYmd: '2026-12-17',
        },
      ],
    };

    const healed = reconcileQueue({
      plan: PHASE1_PLAN,
      state: staleDec17State,
      activities: [],
      today: '2026-12-17',
      tomorrow: '2026-12-18',
      restDay: 0,
    });
    expect(healed.nextState.stepIndex).toBe(23);
    expect(healed.nextState.carryOver).toEqual([{ planSlot: '22:1', date: '2026-12-17' }]);
    expect(healed.nextState.stepDates?.[22]).toBe('2026-12-16');
    expect(healed.nextState.stagedDate).toBe('2026-12-17');

    // Second pass is 100% idempotent
    const second = reconcileQueue({
      plan: PHASE1_PLAN,
      state: healed.nextState,
      activities: [],
      today: '2026-12-17',
      tomorrow: '2026-12-18',
      restDay: 0,
    });
    expect(second.nextState).toEqual(healed.nextState);
  });

  it('honors explicit Push to tomorrow idempotently without auto-carrying over or ghosting yesterday done slot', () => {
    const pushedState = {
      ...defaultQueueState(),
      stepIndex: 22,
      completedSlots: [0],
      completedSlotDates: { 0: '2026-12-16' },
      stagedDate: '2026-12-16',
      slotDates: { 1: '2026-12-17' },
    };

    const pass1 = reconcileQueue({
      plan: PHASE1_PLAN,
      state: pushedState,
      activities: [],
      today: '2026-12-17',
      tomorrow: '2026-12-18',
      restDay: 0,
    });
    expect(pass1.nextState.stepIndex).toBe(22);
    expect(pass1.nextState.carryOver).toEqual([]);
    expect(pass1.nextState.slotDates).toEqual({ 1: '2026-12-17' });

    const pass2 = reconcileQueue({
      plan: PHASE1_PLAN,
      state: pass1.nextState,
      activities: [],
      today: '2026-12-17',
      tomorrow: '2026-12-18',
      restDay: 0,
    });
    expect(pass2.nextState.stepIndex).toBe(22);
    expect(pass2.nextState.slotDates).toEqual({ 1: '2026-12-17' });

    const proj = projectPlan(PHASE1_PLAN, pass2.nextState, '2026-12-17', 0);
    expect(proj[22].slotDates).toEqual(['2026-12-16', '2026-12-17']);
    expect(proj[23].date).toBe('2026-12-18');
  });

  it('keeps full-day miss (0 of 2 slots done) sliding without piling steps together', () => {
    const fullMiss = reconcileQueue({
      plan: PHASE1_PLAN,
      state: { ...defaultQueueState(), stepIndex: 22, completedSlots: [], stagedDate: '2026-12-16' },
      activities: [],
      today: '2026-12-17',
      tomorrow: '2026-12-18',
      restDay: 0,
    });
    expect(fullMiss.nextState.stepIndex).toBe(22);
    expect(fullMiss.nextState.stagedDate).toBe('2026-12-17');
    expect(fullMiss.nextState.carryOver).toEqual([]);
    expect(todayItemsFromQueue(PHASE1_PLAN, fullMiss.nextState, '2026-12-17').map((i) => i.planSlot)).toEqual(['22:0', '22:1']);
  });

  it('carries partial Saturday unfinished slot onto Sunday restDay while staging next step on Monday', () => {
    const partialSat = reconcileQueue({
      plan: PHASE1_PLAN,
      state: {
        ...defaultQueueState(),
        stepIndex: 24, // Lower 1 + Galloway 2:1 (25m)
        completedSlots: [0],
        completedSlotDates: { 0: '2026-12-19' },
        stagedDate: '2026-12-19',
      },
      activities: [],
      today: '2026-12-20', // Sunday restDay
      tomorrow: '2026-12-21',
      restDay: 0,
    });
    expect(partialSat.nextState.carryOver).toEqual([{ planSlot: '24:1', date: '2026-12-20' }]);
    expect(partialSat.nextState.stepIndex).toBe(25);
    expect(partialSat.nextState.stagedDate).toBe('2026-12-21');
    expect(todayItemsFromQueue(PHASE1_PLAN, partialSat.nextState, '2026-12-20').map((i) => i.planSlot)).toEqual(['24:1']);
  });

  it('preserves early completion date when a partial doneEarly step reaches its scheduled day', () => {
    const arrived = reconcileQueue({
      plan: PHASE1_PLAN,
      state: {
        ...defaultQueueState(),
        stepIndex: 7,
        completedSlots: [0],
        completedSlotDates: { 0: '2026-11-20' },
        stagedDate: '2026-11-23',
      },
      activities: [],
      today: '2026-11-23',
      tomorrow: '2026-11-24',
      restDay: 0,
    });
    expect(arrived.nextState.stepIndex).toBe(7);
    expect(arrived.nextState.carryOver).toEqual([]);
    expect(todayItemsFromQueue(PHASE1_PLAN, arrived.nextState, '2026-11-23').map((i) => i.planSlot)).toEqual(['7:1']);

    const proj = projectPlan(PHASE1_PLAN, arrived.nextState, '2026-11-23', 0);
    expect(proj[7].slotStates).toEqual(['done', 'pending']);
    expect(proj[7].slotDates).toEqual(['2026-11-20', '2026-11-23']);
  });

  it('PHASE1_DISNEY_10K_PLAN preserves Steps 0–25, keeps Sun rest days, and lands Disney 10K on Fri Jan 8, 2027', () => {
    const plan = planById('phase1-disney10k');
    expect(plan).toBe(PHASE1_DISNEY_10K_PLAN);
    expect(plan.steps).toHaveLength(42);
    expect(PHASE1_PLAN.steps).toHaveLength(44);

    // Steps 0..25 match PHASE1_PLAN identically so completed history stays 1:1
    for (let i = 0; i < 26; i++) {
      expect(plan.steps[i]).toEqual(PHASE1_PLAN.steps[i]);
    }

    // Every strength slot resolves to a real Phase 1 routine, and every cardio slot resolves to a valid program
    for (const st of plan.steps.slice(26)) {
      for (const sl of st.slots) {
        if (isLiftItem(sl)) {
          expect(matchRoutineByTitle(sl.name, PHASE1_ROUTINES)).toBeTruthy();
        } else {
          expect(programById(sl.programId)).toBeTruthy();
        }
      }
    }

    // Zero Ruck & Spin Z2 from Step 17 onward; Z5 = 1x/wk in Wks 4–6 and 0 in Wks 7–8
    const tail = plan.steps.slice(17);
    expect(tail.some((st) => st.slots.some((sl) => sl.programId === 'ruck'))).toBe(false);
    expect(tail.some((st) => st.slots.some((sl) => sl.equipment === 'spin'))).toBe(false);
    for (const wk of [4, 5, 6]) {
      const z5 = plan.steps.filter((s) => s.week === wk).reduce((n, s) => n + s.slots.filter((sl) => sl.equipment === 'airbike').length, 0);
      expect(z5).toBe(1);
    }
    for (const wk of [7, 8]) {
      const z5 = plan.steps.filter((s) => s.week === wk).reduce((n, s) => n + s.slots.filter((sl) => sl.equipment === 'airbike').length, 0);
      expect(z5).toBe(0);
    }

    const proj = projectPlan(
      plan,
      { ...defaultQueueState(), planId: plan.id, stepIndex: 26, stagedDate: '2026-12-22' },
      '2026-12-21',
      0,
    );

    const expectedDates: Record<number, string> = {
      26: '2026-12-22', // Tue — Galloway 2:1 Long (40m)
      27: '2026-12-23', // Wed — Lower 2
      28: '2026-12-24', // Thu — Upper 2 + Galloway 2:1 (30m)
      29: '2026-12-25', // Fri — AirBike Z5 4x4
      30: '2026-12-26', // Sat — Lower 1 + Galloway 3:1 (25m)
      // Sun Dec 27 = REST
      31: '2026-12-28', // Mon — Upper 1 + Galloway 3:1 Peak (48m)
      32: '2026-12-29', // Tue — Lower 2
      33: '2026-12-30', // Wed — Upper 2 + Galloway 3:1 (30m)
      34: '2026-12-31', // Thu — AirBike Z5 5x3
      35: '2027-01-01', // Fri — Lower 1 (Taper) + Galloway 4:1 Test (25m)
      36: '2027-01-02', // Sat — Upper 1
      // Sun Jan 3 = REST
      37: '2027-01-04', // Mon — Lower 2 (Taper) + Galloway 4:1 Dress (35m)
      38: '2027-01-05', // Tue — Upper 2
      39: '2027-01-06', // Wed — Galloway 3:1 Shakeout (20m)
      40: '2027-01-07', // Thu — Pre-Race Walk / Shakeout (15m)
      41: '2027-01-08', // Fri — Disney 10K Race Day
    };
    for (const [idxStr, ymd] of Object.entries(expectedDates)) {
      expect(proj[Number(idxStr)].date).toBe(ymd);
    }
    expect(proj[41].step.slots[0].programId).toBe('tread-disney-10k');

    // Every Galloway run from Step 26 through Race Day has >= 2 calendar days spacing
    const runDates = proj
      .slice(26)
      .filter((p) => p.step.slots.some((sl) => (sl.programId ?? '').startsWith('tread-galloway-') || sl.programId === 'tread-disney-10k'))
      .map((p) => p.date!);
    expect(runDates).toEqual([
      '2026-12-22', '2026-12-24', '2026-12-26', '2026-12-28',
      '2026-12-30', '2027-01-01', '2027-01-04', '2027-01-06', '2027-01-08',
    ]);
    for (let i = 1; i < runDates.length; i++) {
      const d0 = new Date(runDates[i - 1] + 'T00:00:00Z').getTime();
      const d1 = new Date(runDates[i] + 'T00:00:00Z').getTime();
      expect((d1 - d0) / 86_400_000).toBeGreaterThanOrEqual(2);
    }
  });

  it('build20261221Disney10kMigration upgrades live Dec 19 phone state, clears stale overrides >= 26, and respects guard rails', () => {
    const staleOverrides: Record<number, PlanStepOverride> = {
      24: { slots: PHASE1_PLAN.steps[24].slots },
      26: { slots: PHASE1_PLAN.steps[26].slots },
      32: { slots: PHASE1_PLAN.steps[32].slots },
      38: { slots: PHASE1_PLAN.steps[38].slots },
      41: { slots: PHASE1_PLAN.steps[41].slots }, // Old phase1 Step 41 was Shakeout 20m — MUST NOT clobber new Step 41 Disney 10K!
    };
    const liveQueue = {
      ...defaultQueueState(),
      planId: 'phase1',
      stepIndex: 26,
      completedSlots: [],
      stagedDate: '2026-12-21',
      extras: [{
        id: 'makeup-mxtl2dmxafzzh',
        name: 'Lower 1 (Finish)',
        date: '2026-12-19',
        equipment: 'strength' as const,
        seconds: 1080,
        description: 'Remaining from Lower 1: Standing Calf Raise (3) · Leg machine sit up (3)',
      }],
    };

    // Opened Mon Dec 21 (colonoscopy day): stages Tue Dec 22 so Mon Dec 21 stays completely clear
    const mon = build20261221Disney10kMigration({ queue: liveQueue, planStepOverrides: staleOverrides, today: '2026-12-21' });
    expect(mon.migrated).toBe(true);
    expect(mon.queue.planId).toBe('phase1-disney10k');
    expect(mon.queue.stagedDate).toBe('2026-12-22');
    expect(mon.queue.extras?.[0].date).toBe('2026-12-22');
    expect(Object.keys(mon.planStepOverrides)).toEqual(['24']);

    const resolvedPlan = applyPlanOverrides(planById(mon.queue.planId), mon.planStepOverrides);
    expect(resolvedPlan.steps[41].slots[0].programId).toBe('tread-disney-10k');
    expect(todayItemsFromQueue(resolvedPlan, mon.queue, '2026-12-21')).toEqual([]);
    expect(todayItemsFromQueue(resolvedPlan, mon.queue, '2026-12-22').map((x) => x.planSlot)).toEqual([
      'extra:makeup-mxtl2dmxafzzh',
      '26:0',
    ]);

    // Opened Tue Dec 22: normalizes stagedDate to 2026-12-22 so reconcileQueue does NOT log a bogus colonoscopy rollover
    const tue = build20261221Disney10kMigration({ queue: liveQueue, planStepOverrides: staleOverrides, today: '2026-12-22' });
    expect(tue.migrated).toBe(true);
    expect(tue.queue.planId).toBe('phase1-disney10k');
    expect(tue.queue.stagedDate).toBe('2026-12-22');
    const tueRec = reconcileQueue({
      plan: applyPlanOverrides(planById(tue.queue.planId), tue.planStepOverrides),
      state: tue.queue,
      activities: [],
      today: '2026-12-22',
      tomorrow: '2026-12-23',
      restDay: 0,
    }).nextState;
    expect((tueRec.scheduleLog ?? []).filter((e) => e.planSlot === '26:0' && e.action === 'missed_rollover')).toEqual([]);

    // Opened v0.241 first on Tue Dec 22 (which already logged a 26:0 missed_rollover) or pushed on Mon Dec 21 -> pruned cleanly
    const v241Rolled = reconcileQueue({
      plan: PHASE1_PLAN,
      state: liveQueue,
      activities: [],
      today: '2026-12-22',
      tomorrow: '2026-12-23',
      restDay: 0,
    }).nextState;
    expect((v241Rolled.scheduleLog ?? []).some((e) => e.planSlot === '26:0' && e.action === 'missed_rollover')).toBe(true);
    const migAfter241 = build20261221Disney10kMigration({
      queue: v241Rolled,
      planStepOverrides: staleOverrides,
      today: '2026-12-22',
    });
    expect(migAfter241.migrated).toBe(true);
    expect((migAfter241.queue.scheduleLog ?? []).filter((e) => e.planSlot === '26:0' && e.action === 'missed_rollover')).toEqual([]);

    // Opened Sat Dec 26 at stepIndex 30 (still identical history): migrates cleanly
    const sat = build20261221Disney10kMigration({
      queue: { ...liveQueue, stepIndex: 30, stagedDate: '2026-12-26' },
      planStepOverrides: staleOverrides,
      today: '2026-12-26',
    });
    expect(sat.migrated).toBe(true);
    expect(sat.queue.stepIndex).toBe(30);

    // Finished 1-slot phase1 Step 31 (Upper 1) on Mon Dec 28 before installing APK (v0.241 auto-advanced to stepIndex 32):
    // seamlessly remaps onto phase1-disney10k Step 31 with slot 0 done so Peak 48m (31:1) stays up next on Mon Dec 28
    const afterUpper1 = build20261221Disney10kMigration({
      queue: {
        ...liveQueue,
        stepIndex: 32,
        completedSlots: [],
        stagedDate: '2026-12-29',
        stepDates: { 31: '2026-12-28' },
      },
      planStepOverrides: staleOverrides,
      today: '2026-12-28',
    });
    expect(afterUpper1.migrated).toBe(true);
    expect(afterUpper1.queue.planId).toBe('phase1-disney10k');
    expect(afterUpper1.queue.stepIndex).toBe(31);
    expect(afterUpper1.queue.completedSlots).toEqual([0]);
    expect(afterUpper1.queue.completedSlotDates).toEqual({ 0: '2026-12-28' });
    expect(afterUpper1.queue.stagedDate).toBe('2026-12-28');
    expect(afterUpper1.queue.stepDates?.[31]).toBeUndefined();
    const peakItems = todayItemsFromQueue(
      applyPlanOverrides(planById(afterUpper1.queue.planId), afterUpper1.planStepOverrides),
      afterUpper1.queue,
      '2026-12-28',
    );
    expect(peakItems.map((x) => x.planSlot)).toContain('31:1');

    // Guard rails: fresh install, already migrated, partial Step 31/32, divergent future slot >= 32, and post-race date are no-ops
    expect(build20261221Disney10kMigration({ queue: defaultQueueState(), today: '2026-12-21' }).migrated).toBe(false);
    expect(build20261221Disney10kMigration({ queue: mon.queue, today: '2026-12-21' }).migrated).toBe(false);
    expect(build20261221Disney10kMigration({ queue: { ...liveQueue, stepIndex: 31, completedSlots: [0] }, today: '2026-12-28' }).migrated).toBe(false);
    expect(build20261221Disney10kMigration({ queue: { ...liveQueue, stepIndex: 32, completedSlots: [0] }, today: '2026-12-28' }).migrated).toBe(false);
    expect(build20261221Disney10kMigration({ queue: { ...liveQueue, doneEarly: { '32:0': '2026-12-25' } }, today: '2026-12-25' }).migrated).toBe(false);
    expect(build20261221Disney10kMigration({ queue: liveQueue, today: '2027-01-09' }).migrated).toBe(false);
  });

  it('walks day-by-day from Mon Dec 21 through Fri Jan 8 completing every slot with zero pushes or rollovers', () => {
    const mig = build20261221Disney10kMigration({
      queue: { ...defaultQueueState(), planId: 'phase1', stepIndex: 26, completedSlots: [], stagedDate: '2026-12-21' },
      planStepOverrides: { 41: { slots: PHASE1_PLAN.steps[41].slots } },
      today: '2026-12-21',
    });
    const plan = applyPlanOverrides(planById(mig.queue.planId), mig.planStepOverrides);
    let q = mig.queue;
    const completedByDate: Record<string, string[]> = {};

    for (let d = '2026-12-21'; d <= '2027-01-08'; d = shiftYmd(d, 1)) {
      const tmrw = shiftYmd(d, 1);
      q = reconcileQueue({ plan, state: q, activities: [], today: d, tomorrow: tmrw, restDay: 0 }).nextState;
      const items = todayItemsFromQueue(plan, q, d);
      if (d === '2026-12-21' || d === '2026-12-27' || d === '2027-01-03') {
        expect(items).toEqual([]);
        continue;
      }
      expect(items.length).toBeGreaterThanOrEqual(1);
      completedByDate[d] = items.map((it) => it.slot.name);
      const doneIndices = items.map((it) => it.slotIndex);
      const doneDates: Record<number, string> = {};
      for (const si of doneIndices) doneDates[si] = d;
      q = reconcileQueue({
        plan,
        state: { ...q, completedSlots: doneIndices, completedSlotDates: doneDates },
        activities: [],
        today: d,
        tomorrow: tmrw,
        restDay: 0,
      }).nextState;
    }

    expect(q.stepIndex).toBe(42);
    expect(q.stagedDate).toBeNull();
    expect(completedByDate['2026-12-22']).toEqual(['Galloway 2:1 Long (40m)']);
    expect(completedByDate['2026-12-28']).toEqual(['Galloway 3:1 Peak (48m)', 'Strength Train — Wk 6 · Day 2 Upper 1']);
    expect(completedByDate['2027-01-04']).toEqual(['Galloway 3:1 Dress (35m)']);
    expect(completedByDate['2027-01-07']).toEqual(['Free Run / Walk (15m)']);
    expect(completedByDate['2027-01-08']).toEqual(['Disney 10K Race (3:1)']);
    expect((q.scheduleLog ?? []).filter((e) => e.action === 'missed_rollover')).toEqual([]);
  });

  it('PHASE2_TOUGH_RUCK_PLAN chains seamlessly after Fri Jan 8 Disney 10K, runs 14 Mon–Sat weeks, and lands Tough Ruck Boston on Sun Apr 18, 2027', () => {
    const plan = planById('phase2-toughruck');
    expect(plan).toBe(PHASE2_TOUGH_RUCK_PLAN);
    expect(plan.steps).toHaveLength(128);

    const state = {
      ...defaultQueueState(),
      planId: plan.id,
      stepIndex: 33,
      stagedDate: '2026-12-30',
    };
    const proj = projectPlan(plan, state, '2026-12-30', 0);

    // Disney 10K taper (Steps 33–41) stays 1:1 intact
    expect(proj[33].date).toBe('2026-12-30');
    expect(proj[34].date).toBe('2026-12-31');
    expect(proj[41].date).toBe('2027-01-08');
    expect(proj[41].step.slots[0].programId).toBe('tread-disney-10k');

    // Sat Jan 9 Post-Disney Recovery -> Sun Jan 10 REST -> Mon Jan 11 Phase 2 Wk 1 Day 1
    expect(proj[42].date).toBe('2027-01-09');
    expect(proj[43].date).toBe('2027-01-11');
    expect(proj[43].step.title).toContain('P2 Wk 1 · Day 1 — P2 Lower 1');
    expect(proj[44].date).toBe('2027-01-12');
    expect(proj[44].step.slots).toHaveLength(2); // P2 Upper 1 + AirBike Z5
    expect(proj[45].date).toBe('2027-01-13'); // Midweek Z2 Incline Ruck
    expect(proj[45].step.slots[0].programId).toBe('ruck');
    expect(proj[48].date).toBe('2027-01-16'); // Sat Wk 1 Long Ruck 4 mi @ 25 lb
    expect(proj[48].step.slots[0].name).toContain('4 mi @ 25 lb');

    // Block 2 Wk 5 (Mon Feb 8): Race Weight 35 lb
    const p2Wk5Sat = proj.find((p) => p.step.title.includes('P2 Wk 5 · Day 6'));
    expect(p2Wk5Sat?.date).toBe('2027-02-13');
    expect(p2Wk5Sat?.step.slots[0].name).toContain('7 mi @ 35 lb');

    // Block 3 Wk 11 PEAK (Sat Mar 27): 18 mi Dress Rehearsal, Z5 dropped
    const p2Wk11Tue = proj.find((p) => p.step.title.includes('P2 Wk 11 · Day 2'));
    expect(p2Wk11Tue?.step.slots).toHaveLength(1); // Z5 dropped in Wk 11
    const p2Wk11Sat = proj.find((p) => p.step.title.includes('P2 Wk 11 · Day 6'));
    expect(p2Wk11Sat?.date).toBe('2027-03-27');
    expect(p2Wk11Sat?.step.slots[0].name).toContain('18 mi @ 35 lb');

    // Block 4 Wk 14 Race Week -> pinned Sunday Apr 18, 2027 Tough Ruck Boston!
    expect(proj[126].date).toBe('2027-04-17');
    expect(proj[127].date).toBe('2027-04-18');
    expect(proj[127].step.slots[0].name).toContain('Tough Ruck Boston');
    expect(proj[127].step.slots[0].programId).toBe('ruck');
    expect(fmtWeekLabel(8)).toBe('Wk 8');
    expect(fmtWeekLabel(9)).toBe('P2 Wk 1');
    expect(fmtWeekLabel(22)).toBe('P2 Wk 14');

    // Routine matching prefers P2 routines over Phase 1 substrings & every P2 exercise has library + camera coverage
    const allRoutines = [...PHASE1_ROUTINES, ...PHASE2_ROUTINES];
    expect(matchRoutineByTitle(proj[43].step.slots[0].name, allRoutines)?.id).toBe('day-p2-lower-1');
    expect(matchRoutineByTitle(proj[44].step.slots[0].name, allRoutines)?.id).toBe('day-p2-upper-1');
    expect(matchRoutineByTitle(proj[46].step.slots[0].name, allRoutines)?.id).toBe('day-p2-lower-2');
    expect(matchRoutineByTitle(proj[47].step.slots[0].name, allRoutines)?.id).toBe('day-p2-upper-2');
    expect(matchRoutineByTitle(proj[35].step.slots[0].name, allRoutines)?.id).toBe('day-upper-1');

    const camMap = new Map(SEED_EX_ROWS.map((r) => [r.id, r.cams]));
    for (const rt of PHASE2_ROUTINES) {
      for (const it of rt.items) {
        expect(LIBRARY_BY_ID.has(it.exId)).toBe(true);
        expect(it.rx).toBeDefined();
        expect((camMap.get(it.exId) ?? []).length).toBeGreaterThanOrEqual(1);
      }
    }
    expect(PHASE2_EXERCISE_CAMS['barbell-back-squat']).toEqual(['Rack Cam']);
    expect(PHASE2_EXERCISE_CAMS['smith-machine-incline-press']).toEqual(['Smith Cam']);
    expect(PHASE2_EXERCISE_CAMS['lying-leg-curl']).toEqual(['Leg Machine Cam']);
    expect(PHASE2_EXERCISE_CAMS['leg-extension']).toEqual(['Leg Machine Cam']);
    expect(PHASE2_EXERCISE_CAMS['cable-lateral-raise']).toEqual(['Rack Cam']);
    expect(PHASE2_EXERCISE_CAMS['cable-curl']).toEqual(['Rack Cam']);
  });

  it('Option B Disney 10K taper + reconcileQueue honors fixedDate on Sunday (Sun Jan 3 Dress Rehearsal & Sun Apr 18 Tough Ruck Boston)', () => {
    const plan = planById('phase2-toughruck');
    let q: QueueState = {
      ...defaultQueueState(),
      planId: plan.id,
      stepIndex: 33,
      stagedDate: '2026-12-30',
    };

    // Missed Wed Dec 30 -> opens on Thu Dec 31: Final Lower rolls to Thu 12/31, Dress Rehearsal stays pinned Sun Jan 3, Race Day stays Fri Jan 8!
    const projThu = projectPlan(plan, q, '2026-12-31', 0);
    expect(projThu[33].date).toBe('2026-12-31'); // Thu: Final Lower
    expect(projThu[34].date).toBe('2027-01-01'); // Fri: Taper Run #1 (30m)
    expect(projThu[35].date).toBe('2027-01-02'); // Sat: Upper 1 Taper
    expect(projThu[36].date).toBe('2027-01-03'); // Sun: Outdoor GPS Dress Rehearsal (35m, fixedDate)
    expect(projThu[37].date).toBe('2027-01-04'); // Mon: Full Rest (Optional 15m Walk)
    expect(projThu[38].date).toBe('2027-01-05'); // Tue: Upper 2 Light Taper
    expect(projThu[39].date).toBe('2027-01-06'); // Wed: Taper Run #3 Shakeout (20m)
    expect(projThu[40].date).toBe('2027-01-07'); // Thu: Travel / Expo
    expect(projThu[41].date).toBe('2027-01-08'); // Fri: Disney 10K Race Day
    expect(projThu[42].date).toBe('2027-01-09'); // Sat: Post-Disney Recovery
    expect(projThu[43].date).toBe('2027-01-11'); // Mon: Phase 2 Wk 1 Day 1

    // Completing Sat Jan 2 Upper 1 (Step 35) must auto-stage Step 36 onto Sun Jan 3 even with restDay = 0!
    q = {
      ...q,
      stepIndex: 35,
      stagedDate: '2027-01-02',
      completedSlots: [0],
      completedSlotDates: { 0: '2027-01-02' },
    };
    q = reconcileQueue({ plan, state: q, today: '2027-01-02', tomorrow: '2027-01-03', restDay: 0 }).nextState;
    expect(q.stepIndex).toBe(36);
    expect(q.stagedDate).toBe('2027-01-03');

    // Completing Sun Jan 3 Dress Rehearsal advances cleanly onto Mon Jan 4 Full Rest (Step 37)
    q = {
      ...q,
      completedSlots: [0],
      completedSlotDates: { 0: '2027-01-03' },
    };
    q = reconcileQueue({ plan, state: q, today: '2027-01-03', tomorrow: '2027-01-04', restDay: 0 }).nextState;
    expect(q.stepIndex).toBe(37);
    expect(q.stagedDate).toBe('2027-01-04');

    // Same root-cause fix for Tough Ruck Boston: completing Sat Apr 17 Expo (Step 126) auto-stages Sun Apr 18 Race Day (Step 127)!
    const expoDone: QueueState = {
      ...defaultQueueState(),
      planId: plan.id,
      stepIndex: 126,
      stagedDate: '2027-04-17',
      completedSlots: [0],
      completedSlotDates: { 0: '2027-04-17' },
    };
    const raceStaged = reconcileQueue({ plan, state: expoDone, today: '2027-04-17', tomorrow: '2027-04-18', restDay: 0 }).nextState;
    expect(raceStaged.stepIndex).toBe(127);
    expect(raceStaged.stagedDate).toBe('2027-04-18');
  });
});
