import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { WindowAvg } from '../src/domain/smooth';
import { RPE_STEPS, rpeLabel } from '../src/domain/rpe';
import { buildTcx } from '../src/domain/tcx';
import { intensityColor, profileBar } from '../src/domain/profile';
import { PROGRAMS, resolveProgram, BASE_FTP } from '../src/domain/programs';
import { clearHrLog, currentStrapBeats, pushHr, recentHrPoints } from '../src/ble/telemetry';
import { PHASE1_PLAN, UPPER1_FINISH_ITEMS, defaultQueueState, projectPlan, type ExtraWorkout } from '../src/domain/plan';
import { msUntilNextLocalMidnight } from '../src/intervals/calendar';
import { PHASE1_ROUTINES } from '../src/lifts/seed';
import { KG_PER_LB, liftSettings } from '../src/lifts/settings';
import type { LiftSession } from '../src/lifts/types';
import {
  DEFAULTS, METRO_TIMING_MIG_KEY, TIMED_RECOVERY_MIG_KEY,
  migrateMetroTimingDefault, migrateTimedRecoveryDefault,
} from '../src/store/settings';
import { groupDayLogs, renderDayZoomCard, todayCompletedItems, type ZoomLookup } from '../src/ui/dayZoom';
import { hrDropStats, hrZone } from '../src/ui/hr';
import { computeTreadHudModel, spinErgAction } from '../src/domain/pacer';

describe('3 s smoothing', () => {
  it('averages the trailing window and drops old samples', () => {
    const a = new WindowAvg(3000);
    a.push(0, 50);
    a.push(1000, 56);
    a.push(2000, 53);
    expect(a.value(2000)).toBeCloseTo(53);
    expect(a.value(3500)).toBeCloseTo(54.5); // t=0 sample fell out of the window
    expect(a.value(10000)).toBeNull(); // sensor went silent
  });
  it('a single hard pedal stroke barely moves the smoothed number', () => {
    const a = new WindowAvg(3000);
    for (let t = 0; t < 3000; t += 200) a.push(t, 55);
    a.push(3000, 62);
    expect(Math.round(a.value(3000)!)).toBe(55); // +7 RPM spike moves the average by ~0.4
  });
  it('can read a shorter sub-window of the same samples (needle smoothing)', () => {
    const a = new WindowAvg(3000);
    for (let t = 0; t <= 2000; t += 1000) a.push(t, 50);
    for (let t = 2200; t <= 3000; t += 200) a.push(t, 56);
    expect(a.value(3000, 800)).toBeCloseTo(56); // last 0.8 s: only the 56s
    expect(a.value(3000, 2000)).toBeCloseTo((2 * 50 + 5 * 56) / 7); // last 2 s: t=1000..3000
    expect(a.value(3000)).toBeCloseTo((50 * 3 + 56 * 5) / 8); // full 3 s window
    expect(a.value(3000, 99999)).toBeCloseTo(a.value(3000)!); // never wider than the window
  });
});

describe('effort scale', () => {
  it('has 8 plain-language steps mapping to RPE 3-10', () => {
    expect(RPE_STEPS.map((s) => s.value)).toEqual([3, 4, 5, 6, 7, 8, 9, 10]);
    expect(RPE_STEPS.map((s) => s.label)).toEqual([
      'Very easy', 'Easy', 'Sort of easy', 'Medium effort', 'Sort of hard', 'Hard', 'Very hard', 'Extreme',
    ]);
    expect(rpeLabel(6)).toBe('Medium effort');
  });
});

describe('HR-only TCX (strength)', () => {
  it('has no power, cadence or distance', () => {
    const xml = buildTcx(
      { startEpochMs: Date.UTC(2026, 10, 14, 20), seconds: 2, kj: 0, kind: 'hr', samples: [
        { t: 0, w: 0, cad: 0, hr: 110, dist: 0 }, { t: 1, w: 0, cad: 0, hr: 112, dist: 0 }] },
      'Strength Train',
    );
    expect(xml).toContain('Sport="Other"');
    expect(xml).not.toContain('Watts');
    expect(xml).not.toContain('Cadence');
    expect(xml).not.toContain('DistanceMeters');
    expect(xml.match(/<HeartRateBpm>/g)!.length).toBe(2);
  });
});

describe('workout profile bars', () => {
  const n4x4 = PROGRAMS.find((p) => p.id === 'n4x4')!;
  it('draws work taller and hotter than rest, warm-up and cool-down', () => {
    const bars = resolveProgram(n4x4, BASE_FTP).segments.map((g) => ({ k: g.kind, ...profileBar(g, BASE_FTP) }));
    const work = bars.filter((b) => b.k === 'work');
    const easy = bars.filter((b) => b.k !== 'work');
    expect(work).toHaveLength(4);
    for (const w of work) for (const e of easy) expect(w.h).toBeGreaterThan(e.h);
    expect(work.every((w) => w.color === intensityColor(120))).toBe(true); // 54 RPM = 218 W = 120 % FTP -> Z5 orange
    expect(easy.every((e) => e.pct < 76)).toBe(true);
  });
  it('puts all-out efforts at full height and in the top colour', () => {
    const sprint = PROGRAMS.find((p) => p.id === 'sprint1020')!;
    const hard = sprint.segments.find((g) => g.allOut)!;
    expect(profileBar(hard, BASE_FTP)).toMatchObject({ h: 1, color: intensityColor(0, true) });
  });
  it('uses the athlete FTP, so a higher FTP lowers the same target to a cooler colour', () => {
    const w = n4x4.segments.find((g) => g.kind === 'work')!;
    expect(profileBar(w, 182).pct).toBeGreaterThan(profileBar(w, 260).pct);
    expect(profileBar(w, 182).h).toBeGreaterThan(profileBar(w, 260).h);
  });
  it('colours by power zone edges', () => {
    expect([40, 60, 80, 100, 115, 130].map((p) => intensityColor(p))).toEqual(
      ['#6b7a90', '#3b9cff', '#22c55e', '#facc15', '#fb923c', '#ef4444']);
  });
});

describe('live HR sheet telemetry helpers', () => {
  it('filters recent HR beats inside the window and ignores zeros', () => {
    clearHrLog();
    pushHr(110, 10_000);
    pushHr(0, 70_000);
    pushHr(142, 95_000);
    pushHr(128, 125_000);
    expect(recentHrPoints(60_000, 130_000)).toEqual([
      { at: 95_000, hr: 142 },
      { at: 125_000, hr: 128 },
    ]);
  });

  it('extracts current contiguous strap session (breaking at >60s gap) at 1 Hz', () => {
    clearHrLog();
    pushHr(95, 1_000);
    pushHr(130, 100_100);
    pushHr(132, 100_800); // same UTC second -> deduplicated to latest
    pushHr(135, 102_000);
    const beats = currentStrapBeats(60_000);
    expect(beats).toEqual([
      { at: 100_800, hr: 132 },
      { at: 102_000, hr: 135 },
    ]);
  });

  it('computes 60s HR drop, peak, and low accurately', () => {
    const pts = [
      { at: 1_000, hr: 170 }, // outside 60s window for now=100_000
      { at: 55_000, hr: 152 },
      { at: 75_000, hr: 138 },
      { at: 95_000, hr: 124 },
    ];
    expect(hrDropStats(pts, 124, 100_000, 60_000)).toEqual({
      peak: 152,
      peakAt: 55_000,
      low: 124,
      drop: 28,
    });
    expect(hrDropStats([], 0, 100_000, 60_000)).toBeNull();
    expect(hrDropStats([{ at: 95_000, hr: 140 }], 145, 100_000, 60_000)).toEqual({
      peak: 145,
      peakAt: 100_000,
      low: 140,
      drop: 0,
    });
  });

  it('defaults lift timer UI & auto-timer to clean off state', () => {
    const s = liftSettings();
    expect(s.restAuto).toBe(false);
    expect(s.showTimer).toBe(false);
    expect(s.showAutoTimer).toBe(false);
  });

  it('computes midnight rollover delay accurately before and after midnight', () => {
    expect(msUntilNextLocalMidnight(new Date(2026, 10, 17, 23, 59, 50, 0))).toBe(12_000);
    expect(msUntilNextLocalMidnight(new Date(2026, 10, 17, 0, 0, 5, 0))).toBe(86_397_000);
  });

  it('renders completed lift sets, upcoming day-zoom actions, and Today omit-shift rules cleanly', () => {
    const today = '2026-11-17';
    const w225Kg = 225 * KG_PER_LB;
    const benchName = 'Barbell Bench Press';
    const lookup: ZoomLookup = {
      exOf: (id) => ({
        id,
        name: id === 'barbell-bench-press' ? benchName : id,
        type: 'weight',
        equip: 'bb',
        primary: ['ch'],
        secondary: [],
      }),
      rowOf: () => undefined,
      prevOf: () => null,
      routines: PHASE1_ROUTINES,
      prs: new Map(),
      unit: 'lb',
    };

    const doneSession: LiftSession = {
      id: 'sess-1',
      name: 'Upper 1',
      routineId: 'day-upper-1',
      eventId: null,
      startMs: new Date(2026, 10, 17, 7, 15, 0).getTime(),
      endMs: new Date(2026, 10, 17, 8, 5, 0).getTime(),
      status: 'done',
      exs: [{
        uid: 'u1',
        exId: 'barbell-bench-press',
        sets: [
          { id: 's1', w: w225Kg, r: 5, done: true, kind: 'n' },
          { id: 's2', w: w225Kg, r: 5, done: true, kind: 'n' },
          { id: 's3', w: w225Kg, r: 5, done: true, kind: 'n' },
        ],
      }],
      skipped: [{ exId: 'pull-up', plannedSets: 3, doneSets: 0 }],
      rpe: 7,
      bwKg: 82,
    };

    const grouped = groupDayLogs([doneSession], []);
    const todayLog = grouped.byDate.get(today);
    const items = todayCompletedItems(todayLog, lookup);
    expect(items).toHaveLength(1);
    expect(items[0].name).toBe('Upper 1');
    expect(items[0].sub).toContain('3 sets');

    const extProj = projectPlan(PHASE1_PLAN, {
      ...defaultQueueState(),
      stepIndex: 3,
      stagedDate: '2026-11-18',
      stepDates: { 0: '2026-11-15', 1: '2026-11-16', 2: '2026-11-17' },
    }, today, 0);
    const extItems = todayCompletedItems(undefined, lookup, { today, proj: extProj });
    expect(extItems).toEqual([
      { equipment: 'spin', name: 'Spin Bike Z2 (45m)', sub: 'Spin Bike · 45 min' },
    ]);

    const projDoneToday = projectPlan(PHASE1_PLAN, { ...defaultQueueState(), stepIndex: 2, stagedDate: '2026-11-18' }, today, 0);
    const doneHtml = renderDayZoomCard({
      ymd: today,
      today,
      proj: projDoneToday,
      dayLog: todayLog,
      restDay: 0,
      lookup,
    });
    expect(doneHtml).toContain(benchName);
    expect(doneHtml).toContain('3×5 @ 225 lb');
    expect(doneHtml).toContain('✓ Done');
    expect(doneHtml).not.toContain('sh-skipped');
    expect(doneHtml).not.toContain('pull-up (0/3 sets)');
    expect(doneHtml).toContain('Full workout &amp; edit ›');

    const projActiveToday = projectPlan(PHASE1_PLAN, { ...defaultQueueState(), stepIndex: 1, stagedDate: today }, today, 0);
    const tomorrowHtml = renderDayZoomCard({
      ymd: '2026-11-18',
      today,
      proj: projActiveToday,
      restDay: 0,
      lookup,
    });
    expect(tomorrowHtml).toContain('Do this workout');
    expect(tomorrowHtml).toContain('Shift schedule to here');
    expect(tomorrowHtml).toContain('<div class="dz-row"><button class="btn primary dz-btn" type="button" data-zact="do-slot"');
    expect(tomorrowHtml).toContain('<button class="btn dz-btn" type="button" data-zact="shift"');
    expect(tomorrowHtml).toContain('class="btn dz-btn dz-full"');
    expect(tomorrowHtml).toContain('View Full Program');
    expect(tomorrowHtml).toContain('data-back-today');
    expect(tomorrowHtml).not.toContain('data-inline-dismiss');
    expect(tomorrowHtml).not.toContain('Move Queue Pointer Here');

    const todayPendingHtml = renderDayZoomCard({
      ymd: today,
      today,
      proj: projActiveToday,
      restDay: 0,
      lookup: {
        ...lookup,
        prevOf: (id) => (id === 'barbell-bench-press'
          ? {
              uid: 'p-bench',
              exId: 'barbell-bench-press',
              sets: [
                { id: 'p1', w: 185 * KG_PER_LB, r: 8, done: true, kind: 'n' },
                { id: 'p2', w: 225 * KG_PER_LB, r: 12, done: true, kind: 'n' },
                { id: 'p3', w: 245 * KG_PER_LB, r: 8, done: true, kind: 'n' },
              ],
            }
          : null),
      },
    });
    expect(todayPendingHtml).toContain('Last: 185×8 · 225×12 · 245×8 lb');
    expect(todayPendingHtml).toContain('Do this workout');
    expect(todayPendingHtml).toContain('data-zact="do-slot" data-slot="1:0"');
    expect(todayPendingHtml).toContain('data-zact="do-slot" data-slot="1:1"');
    expect(todayPendingHtml).not.toContain('data-zact="do-now"');
    expect(todayPendingHtml).toContain('View Full Program');
    expect(todayPendingHtml).not.toContain('Shift schedule to here');
    expect(todayPendingHtml).not.toContain('data-back-today');

    const projMixedSkipped = projectPlan(
      PHASE1_PLAN,
      { ...defaultQueueState(), stepIndex: 2, stagedDate: today, skippedSlots: { '1:1': '2026-11-16' }, stepDates: { 1: '2026-11-16' } },
      today,
      0,
    );
    const mixedHtml = renderDayZoomCard({
      ymd: '2026-11-16',
      today,
      proj: projMixedSkipped,
      restDay: 0,
      lookup,
    });
    expect(mixedHtml).toContain('sh-slot done');
    expect(mixedHtml).toContain('sh-slot skipped');
    expect(mixedHtml).toContain('<span class="p-badge sk">(skipped)</span>');
    const skippedBlock = mixedHtml.split('sh-slot skipped')[1] ?? '';
    expect(skippedBlock).not.toContain('✓ Done');

    const projAllSkipped = projectPlan(
      PHASE1_PLAN,
      { ...defaultQueueState(), stepIndex: 3, stagedDate: today, skippedSlots: { '2:0': '2026-11-16' }, stepDates: { 2: '2026-11-16' } },
      today,
      0,
    );
    const allSkippedHtml = renderDayZoomCard({
      ymd: '2026-11-16',
      today,
      proj: projAllSkipped,
      restDay: 0,
      lookup,
    });
    expect(allSkippedHtml).toContain('(skipped)');
    expect(allSkippedHtml).not.toContain('✓ Done');

    const extra: ExtraWorkout = {
      id: 'u1-finish-2026-11-16',
      name: 'Upper 1 (Finish)',
      date: today,
      equipment: 'strength',
      seconds: 1800,
      description: 'Skipped yesterday',
      items: UPPER1_FINISH_ITEMS,
    };
    const extraHtml = renderDayZoomCard({
      ymd: today,
      today,
      proj: projActiveToday,
      extras: [extra],
      restDay: 0,
      lookup,
    });
    expect(extraHtml).toContain('Upper 1 (Finish)');
    expect(extraHtml).toContain('data-slot="extra:u1-finish-2026-11-16"');
    expect(extraHtml).toContain('seated-dumbbell-shoulder-press');
    expect(extraHtml).toContain('pull-up');
    expect(extraHtml).toContain('dumbbell-lateral-raise');
    expect(extraHtml).toContain('cable-triceps-pushdown');

    const projRemoved = projectPlan(
      PHASE1_PLAN,
      { ...defaultQueueState(), stepIndex: 3, stagedDate: today, removedSlots: { '2:0': '2026-11-16' }, stepDates: { 2: '2026-11-16' } },
      today,
      0,
    );
    const removedHtml = renderDayZoomCard({
      ymd: '2026-11-16',
      today,
      proj: projRemoved,
      restDay: 0,
      lookup,
    });
    expect(removedHtml).not.toContain('(skipped)');
    expect(removedHtml).not.toContain('✓ Done');
    expect(removedHtml).not.toContain('Spin Bike Z2');

    // Completed cardio link routes cleanly by modality with positive CTA text, and future treadmill shows Mark done today
    const spinDoneHtml = renderDayZoomCard({
      ymd: today,
      today,
      proj: projDoneToday,
      dayLog: {
        lifts: [],
        cardio: [{
          id: 'c-spin-1',
          startEpochMs: new Date(2026, 10, 17, 9, 0, 0).getTime(),
          equipment: 'spin',
          programId: 'spin-z2',
          name: 'Spin Bike Z2 (45m)',
          seconds: 2700,
          avgW: 129,
          maxW: 135,
          avgHr: 128,
          maxHr: 135,
          kj: 348,
          eventId: null,
          status: 'saved',
          upload: 'done',
          patched: true,
          activityId: 'i99',
          lastError: null,
          rpe: 5,
        }],
      },
      restDay: 0,
      lookup,
    });
    expect(spinDoneHtml).toContain('#/spin/w/c-spin-1');
    expect(spinDoneHtml).toContain('Details &amp; share ›');

    const treadDoneHtml = renderDayZoomCard({
      ymd: today,
      today,
      proj: projDoneToday,
      dayLog: {
        lifts: [],
        cardio: [{
          id: 'c-tread-1',
          startEpochMs: new Date(2026, 10, 17, 10, 0, 0).getTime(),
          equipment: 'treadmill',
          programId: 'tread-galloway-30-90',
          name: 'Treadmill Galloway 30s/90s (20m)',
          seconds: 1200,
          avgW: 0,
          maxW: 0,
          avgHr: 138,
          maxHr: 152,
          kj: 0,
          distanceM: 3218.7,
          eventId: null,
          status: 'saved',
          upload: 'done',
          patched: true,
          activityId: 'i100',
          lastError: null,
          rpe: 6,
        }],
      },
      restDay: 0,
      lookup,
    });
    expect(treadDoneHtml).toContain('#/treadmill/w/c-tread-1');
    expect(treadDoneHtml).toContain('2.00 mi');
  });

  it('aligns Z5 HR zone to >= 90% HRmax and migrates existing installs to timed recovery once', () => {
    expect(hrZone(161, 180).z).toBe(4);
    expect(hrZone(162, 180).z).toBe(5);

    const store = new Map<string, string>();
    const storage = {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => { store.set(k, v); },
    };
    const first = migrateTimedRecoveryDefault({ ...DEFAULTS, recoveryMode: 'gated' }, storage);
    expect(first.migrated).toBe(true);
    expect(first.settings.recoveryMode).toBe('timed');
    expect(store.get(TIMED_RECOVERY_MIG_KEY)).toBe('1');

    // Subsequent loads respect user switching back to gated
    const second = migrateTimedRecoveryDefault({ ...DEFAULTS, recoveryMode: 'gated' }, storage);
    expect(second.migrated).toBe(false);
    expect(second.settings.recoveryMode).toBe('gated');

    // One-time metronome 3s/10s migration upgrades existing 5s/15s installs once
    expect(DEFAULTS.metroLead).toBe(3);
    expect(DEFAULTS.metroTail).toBe(10);
    const m1 = migrateMetroTimingDefault({ ...DEFAULTS, metroLead: 5, metroTail: 15 }, storage);
    expect(m1.migrated).toBe(true);
    expect(m1.settings.metroLead).toBe(3);
    expect(m1.settings.metroTail).toBe(10);
    expect(store.get(METRO_TIMING_MIG_KEY)).toBe('1');
    const m2 = migrateMetroTimingDefault({ ...DEFAULTS, metroLead: 4, metroTail: 12 }, storage);
    expect(m2.migrated).toBe(false);
    expect(m2.settings.metroLead).toBe(4);
    expect(m2.settings.metroTail).toBe(12);
  });

  it('clears stale SS2K ERG mode when idle, paused, ready, or in free ride', () => {
    expect(spinErgAction({ desiredW: 129, lastErgMode: 0, liveMode: 0, msSinceLastCmd: 5000 })).toBe('set_erg');
    expect(spinErgAction({ desiredW: null, lastErgMode: 1, liveMode: 1, msSinceLastCmd: 100 })).toBe('release_erg');
    expect(spinErgAction({ desiredW: null, lastErgMode: 0, liveMode: 1, msSinceLastCmd: 2500 })).toBe('clear_erg');
    expect(spinErgAction({ desiredW: null, lastErgMode: 0, liveMode: 1, msSinceLastCmd: 500 })).toBe('none');
    expect(spinErgAction({ desiredW: null, lastErgMode: 0, liveMode: 0, msSinceLastCmd: 5000 })).toBe('none');
  });
});

describe('treadmill cockpit model', () => {
  const warmupSeg = { kind: 'warmup' as const, label: 'WARM-UP', seconds: 180, rpm: null, mph: 3.0, incline: 1.0 };
  const jogSeg = { kind: 'work' as const, label: 'JOG', tag: 'REP 1/8', seconds: 30, rpm: null, mph: 5.0, incline: 1.0 };
  const walkSeg = { kind: 'rest' as const, label: 'WALK', tag: 'REP 1/8', seconds: 90, rpm: null, mph: 3.2, incline: 1.0 };
  const inclineWarm = { kind: 'warmup' as const, label: 'WARM-UP', seconds: 300, rpm: null, mph: 3.0, incline: 2.0 };
  const inclineZ2 = { kind: 'steady' as const, label: 'INCLINE Z2', seconds: 2100, rpm: null, mph: 3.2, incline: 6.0 };

  it('shows START SPEED, 0% progress, and THEN preview on ready', () => {
    const model = computeTreadHudModel({
      shown: warmupSeg,
      next: jogSeg,
      ready: true,
      running: false,
      paused: false,
      waitingOnHr: false,
      hrWait: false,
      into: 0,
      shownLeft: 180,
      segSeconds: 180,
      mph: 0,
      liveIncline: 0,
      bikeFresh: false,
    });
    expect(model.mphText).toBe('3.0');
    expect(model.paceText).toBe('20:00 /mi');
    expect(model.gradeText).toBe('1.0% GRADE');
    expect(model.gradeState).toBe('idle');
    expect(model.statusText).toBe('START SPEED');
    expect(model.statusLevel).toBe('idle');
    expect(model.blockProgressPct).toBe(0);
    expect(model.nextStage).toBe('idle');
    expect(model.nextKicker).toBe('THEN · 0:30');
    expect(model.nextLabel).toBe('JOG');
    expect(model.nextMphText).toBe('5.0');
    expect(model.nextDir).toBe('up');
    expect(model.nextMetaText).toBe('12:00 /mi · 1.0% GRADE');
    expect(model.nextGradeChanged).toBe(false);
  });

  it('reports live pace cues, pod offline warning, and incline mismatch/match accurately mid-block', () => {
    const base = {
      shown: jogSeg,
      next: walkSeg,
      ready: false,
      running: true,
      paused: false,
      waitingOnHr: false,
      hrWait: false,
      into: 15,
      shownLeft: 15,
      segSeconds: 30,
      liveIncline: 0.0,
      bikeFresh: true,
    };

    const onPace = computeTreadHudModel({ ...base, mph: 5.0, liveIncline: 1.0 });
    expect(onPace.statusText).toBe('✓ ON PACE');
    expect(onPace.statusLevel).toBe('ok');
    expect(onPace.gradeText).toBe('✓ 1.0% GRADE');
    expect(onPace.gradeState).toBe('ok');
    expect(onPace.blockProgressPct).toBe(50);

    const fast = computeTreadHudModel({ ...base, mph: 5.6, liveIncline: 0.0 });
    expect(fast.statusText).toBe('+0.6 FAST');
    expect(fast.statusLevel).toBe('bad');
    expect(fast.gradeText).toBe('SET 1.0% GRADE');
    expect(fast.gradeState).toBe('warn');

    const under = computeTreadHudModel({ ...base, mph: 4.2 });
    expect(under.statusText).toBe('0.8 UNDER');
    expect(under.statusLevel).toBe('warn');

    const stopped = computeTreadHudModel({ ...base, mph: 0 });
    expect(stopped.statusText).toBe('START BELT');
    expect(stopped.statusLevel).toBe('warn');

    const noPod = computeTreadHudModel({ ...base, mph: 0, bikeFresh: false });
    expect(noPod.statusText).toBe('NO POD');
    expect(noPod.statusLevel).toBe('warn');
  });

  it('escalates Up Next card from idle (>10s) to prep (<=10s) to now (<=5s) with ramp grace', () => {
    const idle = computeTreadHudModel({
      shown: walkSeg,
      next: jogSeg,
      ready: false,
      running: true,
      paused: false,
      waitingOnHr: false,
      hrWait: false,
      into: 78,
      shownLeft: 12,
      segSeconds: 90,
      mph: 3.2,
      liveIncline: 1.0,
      bikeFresh: true,
    });
    expect(idle.nextStage).toBe('idle');
    expect(idle.nextKicker).toBe('UP NEXT · 0:30');

    const prep = computeTreadHudModel({
      shown: walkSeg,
      next: jogSeg,
      ready: false,
      running: true,
      paused: false,
      waitingOnHr: false,
      hrWait: false,
      into: 82,
      shownLeft: 8,
      segSeconds: 90,
      mph: 3.2,
      liveIncline: 1.0,
      bikeFresh: true,
    });
    expect(prep.nextStage).toBe('prep');
    expect(prep.nextKicker).toBe('UP IN 8s · 0:30');

    // Early speed-up 3s before JOG: no false "+1.8 FAST" alert!
    const rampUpNow = computeTreadHudModel({
      shown: walkSeg,
      next: jogSeg,
      ready: false,
      running: true,
      paused: false,
      waitingOnHr: false,
      hrWait: false,
      into: 87,
      shownLeft: 3,
      segSeconds: 90,
      mph: 5.0,
      liveIncline: 1.0,
      bikeFresh: true,
    });
    expect(rampUpNow.nextStage).toBe('now');
    expect(rampUpNow.nextKicker).toBe('SET SPEED NOW · 3s');
    expect(rampUpNow.nextDir).toBe('up');
    expect(rampUpNow.statusText).toBe('ON NEXT PACE');
    expect(rampUpNow.statusLevel).toBe('ok');

    // Early ease-down 4s before WALK: no false "UNDER" alert!
    const rampDownNow = computeTreadHudModel({
      shown: jogSeg,
      next: walkSeg,
      ready: false,
      running: true,
      paused: false,
      waitingOnHr: false,
      hrWait: false,
      into: 26,
      shownLeft: 4,
      segSeconds: 30,
      mph: 3.3,
      liveIncline: 1.0,
      bikeFresh: true,
    });
    expect(rampDownNow.nextStage).toBe('now');
    expect(rampDownNow.nextKicker).toBe('EASE DOWN NOW · 4s');
    expect(rampDownNow.nextDir).toBe('down');
    expect(rampDownNow.statusText).toBe('ON NEXT PACE');
    expect(rampDownNow.statusLevel).toBe('ok');
  });

  it('highlights incline changes, handles final block, and suppresses escalation during HR-gated wait', () => {
    const gradeChange = computeTreadHudModel({
      shown: inclineWarm,
      next: inclineZ2,
      ready: false,
      running: true,
      paused: false,
      waitingOnHr: false,
      hrWait: false,
      into: 296,
      shownLeft: 4,
      segSeconds: 300,
      mph: 3.0,
      liveIncline: 2.0,
      bikeFresh: true,
    });
    expect(gradeChange.nextGradeChanged).toBe(true);
    expect(gradeChange.nextMetaText).toBe('18:45 /mi · GRADE → 6.0%');
    expect(gradeChange.nextStage).toBe('now');

    const finalBlk = computeTreadHudModel({
      shown: walkSeg,
      next: null,
      ready: false,
      running: true,
      paused: false,
      waitingOnHr: false,
      hrWait: false,
      into: 30,
      shownLeft: 30,
      segSeconds: 60,
      mph: 2.5,
      liveIncline: 0,
      bikeFresh: true,
    });
    expect(finalBlk.nextStage).toBe('final');
    expect(finalBlk.nextKicker).toBe('FINAL BLOCK');
    expect(finalBlk.nextLabel).toBe('WORKOUT FINISH');
    expect(finalBlk.nextMphText).toBe('');

    const hrGated = computeTreadHudModel({
      shown: walkSeg,
      next: jogSeg,
      ready: false,
      running: true,
      paused: false,
      waitingOnHr: true,
      hrWait: true,
      into: 95,
      shownLeft: 0,
      segSeconds: 90,
      mph: 3.2,
      liveIncline: 1.0,
      bikeFresh: true,
    });
    expect(hrGated.nextStage).toBe('idle');
    expect(hrGated.blockProgressPct).toBe(100);
  });

  it('locks phone cardio HUD cards/transitions across all modalities and scales the green target bar 3x taller (42px)', () => {
    const css = readFileSync(resolve(__dirname, '../src/style.css'), 'utf8');

    // Green target bar is 3x taller (42px vs old 14px) and keeps ramp labels dynamically below the bar
    expect(css).toMatch(/\.gauge\s*\{[^}]*height:\s*42px;/);
    expect(css).toMatch(/\.g-mark em\s*\{[^}]*top:\s*calc\(100% \+ 4px\);/);
    expect(css).not.toMatch(/\.g-mark em\s*\{[^}]*top:\s*19px;/);
    expect(css).toMatch(/\.gauge\.off\s*\{[^}]*opacity:\s*\.22;/);
    expect(css).not.toMatch(/\.gauge\.off\s*\{[^}]*display:\s*none;/);

    // Phase banner uses locked 2-row grid height (no flex-wrap bounce)
    expect(css).toMatch(/\.banner\s*\{[^}]*height:\s*58px;[^}]*display:\s*grid;/);
    expect(css).not.toMatch(/\.banner\s*\{[^}]*flex-wrap:\s*wrap;/);

    // Cue, countdown sub-lines, trim bar, metric tiles, strip, and bottom buttons are all single-line/height-locked
    expect(css).not.toMatch(/(?:^|\n)\.soon\s*\{/);
    expect(css).toMatch(/\.next\.soon\s*\{[^}]*color:\s*#fff;/);
    expect(css).toMatch(/\.cue\s*\{[^}]*height:\s*24px;[^}]*min-height:\s*24px;[^}]*white-space:\s*nowrap;/);
    expect(css).toMatch(/\.next\s*\{[^}]*height:\s*20px;[^}]*min-height:\s*20px;[^}]*white-space:\s*nowrap;/);
    expect(css).toMatch(/\.trim-mid\s*\{[^}]*height:\s*46px;[^}]*white-space:\s*nowrap;/);
    expect(css).toMatch(/\.tiles3\s*\{[^}]*grid-template-columns:\s*repeat\(3,\s*minmax\(0,\s*1fr\)\);/);
    expect(css).toMatch(/\.strip\s*\{[^}]*grid-template-columns:\s*repeat\(5,\s*minmax\(0,\s*1fr\)\);/);
    expect(css).toMatch(/\.metro\s*\{[^}]*height:\s*62px;[^}]*min-height:\s*62px;[^}]*max-height:\s*62px;/);
    expect(css).toMatch(/\.hud \.skip\s*\{[^}]*height:\s*62px;[^}]*min-height:\s*62px;[^}]*max-height:\s*62px;/);
    expect(css).toMatch(/\.go\s*\{[^}]*height:\s*62px;[^}]*min-height:\s*62px;[^}]*max-height:\s*62px;/);

    // Treadmill & Ruck transition card stays locked at 84px (70px compact) with no now-stage font bump or final padding jump
    expect(css).toMatch(/\.tread-next\s*\{[^}]*height:\s*84px;[^}]*min-height:\s*84px;/);
    expect(css).not.toMatch(/\.tread-next\[data-stage='now'\]\s*\.tx-mph\s*\{[^}]*font-size:/);
    expect(css).not.toMatch(/\.tread-next\[data-stage='final'\]/);
    expect(css).toMatch(/\.tn-pills\s*\{[^}]*flex-wrap:\s*nowrap;[^}]*height:\s*28px;/);
    expect(css).toMatch(/\.hud\.ruck-hud \.tn-mph\s*\{[^}]*clamp\(3\.4rem,\s*16vw,\s*5\.2rem\)/);

    const hudTs = readFileSync(resolve(__dirname, '../src/ui/hud.ts'), 'utf8');
    expect(hudTs).not.toContain("'METRONOME OFF'");
    expect(hudTs).not.toContain("'METRONOME ON'");
    expect(hudTs).not.toContain("'ARMED · TRANSITIONS'");
  });
});
