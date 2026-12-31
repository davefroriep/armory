import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  PHASE1_DISNEY_10K_PLAN,
  PHASE1_PLAN,
  PHASE2_TOUGH_RUCK_PLAN,
  applyPlanOverrides,
  defaultQueueState,
  planById,
  projectPlan,
  registerCustomPlans,
} from '../src/domain/plan';
import {
  programById,
  programsForEquipment,
  registerCustomPrograms,
} from '../src/domain/programs';
import {
  applyCoachPatches,
  applyLiftSessionPatch,
  parseAppBuild,
  type CoachAttachVideo,
  type CoachPatchDeps,
  type CoachPatchFeed,
  type CoachPatchLiftSession,
  type CoachPullIntervals,
  type CoachRepairCardio,
} from '../src/store/coachPatch';
import { DEFAULTS, type Settings } from '../src/store/settings';
import type { LiftSession, Routine } from '../src/lifts/types';
import type { Sample, WorkoutMeta } from '../src/types';
import {
  DEC_25_AIRBIKE_HR_RANGES,
  mergeIntervalsStreamsIntoSamples,
  recomputeCardioMetaFromSamples,
  smoothCardioHr,
  smoothCardioSamples,
} from '../src/workout/repair';

function makeHarness(initial?: Partial<Settings>) {
  let state: Settings = {
    ...DEFAULTS,
    ...initial,
    programTargets: { ...(initial?.programTargets ?? {}) },
    appliedCoachPatches: [...(initial?.appliedCoachPatches ?? [])],
    planStepOverrides: { ...(initial?.planStepOverrides ?? {}) },
    queue: { ...DEFAULTS.queue, ...(initial?.queue ?? {}), extras: [...(initial?.queue?.extras ?? [])] },
  };
  const routines = new Map<string, Routine>();
  const cams = new Map<string, string[]>();
  const attached: CoachAttachVideo[] = [];
  const repaired: CoachRepairCardio[] = [];
  const pulled: CoachPullIntervals[] = [];
  const deletedCardio: string[] = [];
  const liftPatches: CoachPatchLiftSession[] = [];
  const deps: CoachPatchDeps = {
    getSettings: () => state,
    updateSettings: (patch) => {
      state = { ...state, ...patch };
      return state;
    },
    todayYmd: () => '2026-11-25',
    nowMs: () => 1_795_600_000_000,
    appBuild: () => 255,
    upsertRoutine: async (r) => { routines.set(r.id, r); },
    updateExerciseCams: async (exId, list) => { cams.set(exId, list); },
    attachVideo: async (v) => { attached.push(v); },
    repairCardio: async (spec) => { repaired.push(spec); },
    pullFromIntervals: async (spec) => { pulled.push(spec); },
    deleteCardio: async (wid) => { deletedCardio.push(wid); },
    patchLiftSession: async (spec) => { liftPatches.push(spec); },
  };
  return { deps, getState: () => state, routines, cams, attached, repaired, pulled, deletedCardio, liftPatches };
}

describe('Remote Coach Patch Sync (zero-APK config & programming)', () => {
  it('applies cardio targets, settings, routines, cams, extras, and plan overrides exactly once', async () => {
    const h = makeHarness({ apiKey: 'secret-key-untouched', programTargets: { b6030: 59 } });
    const feed: CoachPatchFeed = {
      schema: 1,
      patches: [
        {
          id: '2026-11-25-z5-targets-v1',
          label: 'Updated AirBike Z5 targets',
          programTargets: { n4x4: 56, v5x3: 57, b6030: 59, 'spin-n4x4': 225 },
          settings: { ftp: 190, hrMax: 180, restDay: 0 },
          exerciseCams: { 'rear-delt-fly': ['Rack Cam'] },
          routines: [{
            id: 'day-upper-2',
            name: 'Upper 2',
            createdMs: 1_795_600_000_000,
            order: 3,
            items: [{ exId: 'triceps-isometric-hold', sets: 2, rx: { reps: '45s', rpe: 5 } }],
          }],
          extras: [{
            id: 'extra-z2-walk',
            name: 'Incline Treadmill Z2 (35m)',
            date: '2026-11-25',
            equipment: 'treadmill',
            seconds: 2100,
            description: '3.2 mph @ 5% incline, HR 122-132 bpm',
          }],
          planStepOverrides: {
            8: {
              title: 'Wk 2 · Day 3 — Zone 2 Base (Spin + Incline Walk)',
              slots: [{
                equipment: 'spin',
                programId: 'spin-z2',
                intervalsType: 'VirtualRide',
                name: 'Spin Bike Z2 (45m)',
                description: '45m @ 129 W',
                seconds: 2700,
              }],
            },
          },
        },
      ],
    };

    const r1 = await applyCoachPatches(feed, h.deps);
    expect(r1.applied).toHaveLength(1);
    expect(r1.latestLabel).toBe('Updated AirBike Z5 targets');
    expect(h.getState().programTargets).toEqual({ n4x4: 56, v5x3: 57, b6030: 59, 'spin-n4x4': 225 });
    expect(h.getState().ftp).toBe(190);
    expect(h.getState().apiKey).toBe('secret-key-untouched');
    expect(h.getState().appliedCoachPatches).toEqual(['2026-11-25-z5-targets-v1']);
    expect(h.routines.get('day-upper-2')?.name).toBe('Upper 2');
    expect(h.cams.get('rear-delt-fly')).toEqual(['Rack Cam']);
    expect(h.getState().queue.extras?.map((x) => x.id)).toEqual(['extra-z2-walk']);

    const overriddenPlan = applyPlanOverrides(PHASE1_PLAN, h.getState().planStepOverrides);
    expect(overriddenPlan.steps[8].title).toBe('Wk 2 · Day 3 — Zone 2 Base (Spin + Incline Walk)');
    expect(PHASE1_PLAN.steps[8].title).not.toBe(overriddenPlan.steps[8].title);

    // Athlete manually adjusts n4x4 on phone to 58 RPM; re-running the same feed must NOT overwrite it!
    h.deps.updateSettings({ programTargets: { ...h.getState().programTargets, n4x4: 58 } });
    const r2 = await applyCoachPatches(feed, h.deps);
    expect(r2.applied).toHaveLength(0);
    expect(h.getState().programTargets.n4x4).toBe(58);
  });

  it('attaches recovered Gym Cam clips once via attachVideos and ignores duplicates on re-sync', async () => {
    const h = makeHarness();
    const feed: CoachPatchFeed = {
      schema: 1,
      patches: [
        {
          id: '2026-11-26-bench-set3-clip-v1',
          label: 'Attached Barbell Bench Press Set 3 clip',
          attachVideos: [
            {
              id: 'vid_test_1',
              sessionId: 'sess_1',
              exId: 'barbell-bench-press',
              setId: 'set_3',
              camera: 'Rack Cam',
              fileName: 'Barbell_Bench_Press_140248_abc123.mp4',
              lanUrl: 'http://192.168.1.152:8766/clips/2026-11-26/Barbell_Bench_Press_140248_abc123.mp4',
              durationSec: 50,
            },
          ],
        },
      ],
    };
    const r1 = await applyCoachPatches(feed, h.deps);
    expect(r1.applied).toHaveLength(1);
    expect(h.attached).toHaveLength(1);
    expect(h.attached[0].setId).toBe('set_3');
    const r2 = await applyCoachPatches(feed, h.deps);
    expect(r2.applied).toHaveLength(0);
    expect(h.attached).toHaveLength(1);
  });

  it('skips expired patches without applying and clamps out-of-range targets', async () => {
    const h = makeHarness();
    const feed: CoachPatchFeed = {
      schema: 1,
      patches: [
        {
          id: 'expired-patch',
          expiresAfter: '2026-11-20',
          programTargets: { n4x4: 60 },
        },
        {
          id: 'clamped-patch',
          programTargets: { n4x4: 999, 'spin-n4x4': 10 },
        },
      ],
    };
    const res = await applyCoachPatches(feed, h.deps);
    expect(res.skippedExpired).toBe(1);
    expect(res.applied.map((p) => p.id)).toEqual(['clamped-patch']);
    expect(h.getState().programTargets.n4x4).toBe(85);
    expect(h.getState().programTargets['spin-n4x4']).toBe(50);
  });

  it('smoothCardioSamples repairs zero-speed drops and repairCardio applies once via coach patches', async () => {
    const raw: Sample[] = [];
    let dist = 0;
    let kcal = 0;
    for (let t = 0; t < 200; t++) {
      const inDrop1 = t >= 60 && t <= 89;
      const inDrop2 = t >= 140 && t <= 159;
      const spd = (inDrop1 || inDrop2) ? 0 : (t < 100 ? 5.31 : 8.85);
      dist += spd / 3.6;
      kcal += (spd > 0 ? 0.12 : 0);
      raw.push({
        t,
        w: 0,
        cad: 0,
        hr: 120 + (t % 10),
        dist,
        kcal,
        tr: 0,
        spd,
        inc: 1.0,
      });
    }

    const smoothed = smoothCardioSamples(
      raw,
      [
        { t0: 60, t1: 89, mph: 3.3, inclinePct: 1.0 },
        { t0: 140, t1: 159 },
      ],
      88.5,
    );

    expect(smoothed).toHaveLength(raw.length);
    // Original samples remain unmutated
    expect(raw[70].spd).toBe(0);
    // Drop 1 filled at 3.3 mph (~5.31 km/h), Drop 2 interpolated (~8.85 km/h)
    expect(smoothed[70].spd).toBeCloseTo(3.3 * 1.609344, 1);
    expect(smoothed[150].spd).toBeCloseTo(8.85, 1);
    // Untouched seconds keep exact speed and HR
    expect(smoothed[30].spd).toBe(raw[30].spd);
    expect(smoothed[70].hr).toBe(raw[70].hr);
    // Distance and kcal are strictly monotonic and reflect repaired running time
    for (let i = 1; i < smoothed.length; i++) {
      expect(smoothed[i].dist).toBeGreaterThanOrEqual(smoothed[i - 1].dist);
      expect(smoothed[i].kcal).toBeGreaterThanOrEqual(smoothed[i - 1].kcal);
    }
    expect(smoothed[smoothed.length - 1].dist).toBeGreaterThan(raw[raw.length - 1].dist + 80);
    expect(smoothed[smoothed.length - 1].kcal).toBeGreaterThan(raw[raw.length - 1].kcal + 4);

    const h = makeHarness();
    const feed: CoachPatchFeed = {
      schema: 1,
      patches: [
        {
          id: '2026-12-10-galloway-smooth-drops-v1',
          label: 'Smoothed 2 treadmill drops',
          repairCardio: [
            { workoutId: 'mxica7qw222p', smoothRanges: [{ t0: 60, t1: 89, mph: 3.3 }] },
          ],
        },
      ],
    };
    const r1 = await applyCoachPatches(feed, h.deps);
    expect(r1.applied).toHaveLength(1);
    expect(h.repaired).toHaveLength(1);
    expect(h.repaired[0].workoutId).toBe('mxica7qw222p');

    const r2 = await applyCoachPatches(feed, h.deps);
    expect(r2.applied).toHaveLength(0);
    expect(h.repaired).toHaveLength(1);
  });

  it('smoothCardioHr interpolates HR dropouts and dips without mutating watts or untouched beats, and repairCardio accepts hrRanges', async () => {
    const raw: Sample[] = [];
    for (let t = 0; t <= 1200; t++) {
      let hr = 150;
      if (t <= 603) hr = 125;
      else if (t >= 604 && t <= 617) hr = 116;
      else if (t >= 618 && t <= 930) hr = 144;
      else if (t >= 931 && t <= 933) hr = 144;
      else if (t >= 934 && t <= 936) hr = 0;
      else if (t >= 937 && t <= 942) hr = 137;
      else if (t >= 943 && t <= 1132) hr = 169;
      else if (t >= 1133 && t <= 1135) hr = 169;
      else if (t >= 1136 && t <= 1138) hr = 0;
      else if (t >= 1139 && t <= 1172) hr = 162;
      else hr = 169;
      raw.push({ t, w: 275, cad: 59, hr, dist: t * 8, kcal: t * 0.25, tr: 59 });
    }

    const fixed = smoothCardioHr(raw, DEC_25_AIRBIKE_HR_RANGES);
    expect(fixed).toHaveLength(raw.length);
    // Original samples remain unmutated
    expect(raw[935].hr).toBe(0);
    expect(raw[1137].hr).toBe(0);
    expect(raw[1161].hr).toBe(162);
    // Rep 2 wobble linearly bridges 125 -> 144 (synthetic anchor at 618 = 144)
    expect(fixed[604].hr).toBeGreaterThan(125);
    expect(fixed[617].hr).toBeLessThan(144);
    // Recovery 2 gap fills smoothly between 144 and 137 (zero dropouts left)
    expect(fixed[934].hr).toBeGreaterThanOrEqual(137);
    expect(fixed[934].hr).toBeLessThanOrEqual(144);
    expect(fixed[935].hr).toBeGreaterThan(0);
    // Block 3 dropout + dip holds steady 169 across 1133..1172
    for (let t = 1133; t <= 1172; t++) {
      expect(fixed[t].hr).toBe(169);
      expect(fixed[t].w).toBe(275);
    }
    // Untouched seconds preserved exactly
    expect(fixed[500].hr).toBe(raw[500].hr);
    expect(fixed[1180].hr).toBe(raw[1180].hr);

    const h = makeHarness();
    const feed: CoachPatchFeed = {
      schema: 1,
      patches: [
        {
          id: '2026-12-25-hr-repair-test-v1',
          label: 'Normalized AirBike Z5 Polar HR',
          repairCardio: [
            { workoutId: 'my3ii3bdejhh', activityId: 'i227811058', hrRanges: [...DEC_25_AIRBIKE_HR_RANGES] },
          ],
        },
      ],
    };
    const r1 = await applyCoachPatches(feed, h.deps);
    expect(r1.applied).toHaveLength(1);
    expect(h.repaired).toHaveLength(1);
    expect(h.repaired[0].hrRanges).toHaveLength(3);
  });

  it('scopes planStepOverrides by optional planId and prevents live coach-patch.json from clobbering phase1-disney10k Step 41', async () => {
    const h = makeHarness({
      queue: { ...DEFAULTS.queue, planId: PHASE1_DISNEY_10K_PLAN.id, stepIndex: 26, stagedDate: '2026-12-22' },
    });
    const scopedFeed: CoachPatchFeed = {
      schema: 1,
      patches: [
        {
          id: 'phase1-only-override',
          planId: PHASE1_PLAN.id,
          programTargets: { 'tread-disney-10k': 5.5 },
          planStepOverrides: {
            41: { slots: PHASE1_PLAN.steps[41].slots },
          },
        },
      ],
    };
    const r = await applyCoachPatches(scopedFeed, { ...h.deps, todayYmd: () => '2026-12-21' });
    expect(r.applied).toHaveLength(1);
    expect(h.getState().programTargets['tread-disney-10k']).toBe(5.5);
    expect(h.getState().planStepOverrides[41]).toBeUndefined();

    // Live config/coach-patch.json applied to an unpatched phase1-disney10k device must leave Step 41 as Disney 10K Race on Fri Jan 8!
    const liveFeed = JSON.parse(
      readFileSync(resolve(process.cwd(), 'config/coach-patch.json'), 'utf8'),
    ) as CoachPatchFeed;
    const h2 = makeHarness({
      queue: { ...DEFAULTS.queue, planId: PHASE1_DISNEY_10K_PLAN.id, stepIndex: 26, stagedDate: '2026-12-22' },
      appliedCoachPatches: [],
    });
    await applyCoachPatches(liveFeed, { ...h2.deps, todayYmd: () => '2026-12-28' });
    const resolved = applyPlanOverrides(PHASE1_DISNEY_10K_PLAN, h2.getState().planStepOverrides);
    expect(h2.getState().queue.stepIndex).toBe(33);
    expect(h2.getState().queue.stagedDate).toBe('2026-12-30');
    expect(resolved.steps[33].slots[0].name).toContain('Lower 2');
    expect(resolved.steps[34].slots[0].programId).toBe('tread-galloway-3-1-30');
    expect(resolved.steps[36].slots[0].programId).toBe('tread-galloway-3-1-35');
    expect(resolved.steps[39].slots[0].programId).toBe('tread-galloway-3-1-20');
    expect(resolved.steps[41].slots[0].programId).toBe('tread-disney-10k');
    const proj = projectPlan(resolved, h2.getState().queue, '2026-12-29', 0);
    expect(proj[33].date).toBe('2026-12-30');
    expect(proj[34].date).toBe('2026-12-31');
    expect(proj[35].date).toBe('2027-01-01');
    expect(proj[36].date).toBe('2027-01-02');
    expect(proj[37].date).toBe('2027-01-04');
    expect(proj[38].date).toBe('2027-01-05');
    expect(proj[39].date).toBe('2027-01-06');
    expect(proj[40].date).toBe('2027-01-07');
    expect(proj[41].date).toBe('2027-01-08');

    // Live patch also upgrades queue cleanly onto phase2-toughruck while keeping Disney 10K intact
    expect(h2.getState().queue.planId).toBe('phase2-toughruck');
    expect(h2.routines.has('day-p2-lower-1')).toBe(true);
    expect(h2.routines.has('day-p2-upper-1')).toBe(true);
    expect(h2.routines.has('day-p2-lower-2')).toBe(true);
    expect(h2.routines.has('day-p2-upper-2')).toBe(true);
    expect(h2.cams.get('lying-leg-curl')).toEqual(['Leg Machine Cam']);
    expect(h2.cams.get('barbell-back-squat')).toEqual(['Rack Cam']);
    const p2Resolved = applyPlanOverrides(planById(h2.getState().queue.planId), h2.getState().planStepOverrides);
    const p2Proj = projectPlan(p2Resolved, h2.getState().queue, '2026-12-29', 0);
    expect(p2Proj[41].date).toBe('2027-01-08');
    expect(p2Proj[43].date).toBe('2027-01-11');
    expect(p2Proj[127].date).toBe('2027-04-18');
  });

  it('defers minBuild patches without marking seen and retries failed pullFromIntervals cleanly when back online', async () => {
    expect(parseAppBuild('v0.255')).toBe(255);
    expect(parseAppBuild('v1.310-beta')).toBe(310);

    const h = makeHarness();
    let online = false;
    const feed: CoachPatchFeed = {
      schema: 1,
      patches: [
        {
          id: 'future-build-patch',
          minBuild: 260,
          programTargets: { n4x4: 60 },
        },
        {
          id: '2026-12-26-pull-z5',
          minBuild: 255,
          label: 'Pulled clean Z5 from Intervals.icu',
          pullFromIntervals: [{ workoutId: 'my3ii3bdejhh', activityId: 'i227811058' }],
          programTargets: { n4x4: 59 },
        },
        {
          id: '2026-12-26-cleanup-and-lift',
          deleteCardio: ['dup_cardio_1'],
          patchLiftSessions: [{ sessionId: 'sess_done_1', rpe: 8 }],
        },
      ],
    };

    const offlineDeps: CoachPatchDeps = {
      ...h.deps,
      pullFromIntervals: async (spec) => {
        if (!online) throw new Error('Network error (offline?)');
        // Simulate real pullCardioFromIntervals appending to consumedIds mid-apply
        const cur = h.deps.getSettings();
        h.deps.updateSettings({
          queue: { ...cur.queue, consumedIds: [...cur.queue.consumedIds, spec.activityId] },
        });
        h.pulled.push(spec);
      },
    };

    // Pass 1 (offline): future-build deferred, pull patch deferred on network error, cleanup patch applied
    const r1 = await applyCoachPatches(feed, offlineDeps);
    expect(r1.deferredMinBuild).toBe(1);
    expect(r1.deferredFailed).toBe(1);
    expect(r1.applied.map((p) => p.id)).toEqual(['2026-12-26-cleanup-and-lift']);
    expect(h.deletedCardio).toEqual(['dup_cardio_1']);
    expect(h.liftPatches).toHaveLength(1);
    expect(h.getState().appliedCoachPatches).not.toContain('future-build-patch');
    expect(h.getState().appliedCoachPatches).not.toContain('2026-12-26-pull-z5');

    // Pass 2 (back online, still build 255): pull patch succeeds and preserves consumedIds alongside programTargets
    online = true;
    const r2 = await applyCoachPatches(feed, offlineDeps);
    expect(r2.applied.map((p) => p.id)).toEqual(['2026-12-26-pull-z5']);
    expect(h.pulled).toHaveLength(1);
    expect(h.getState().programTargets.n4x4).toBe(59);
    expect(h.getState().queue.consumedIds).toContain('i227811058');
    expect(h.getState().appliedCoachPatches).toContain('2026-12-26-pull-z5');
    expect(h.getState().appliedCoachPatches).not.toContain('future-build-patch');

    // Pass 3 (after APK update to build 260): future-build patch now applies automatically!
    const r3 = await applyCoachPatches(feed, { ...offlineDeps, appBuild: () => 260 });
    expect(r3.applied.map((p) => p.id)).toEqual(['future-build-patch']);
    expect(h.getState().programTargets.n4x4).toBe(60);
  });

  it('applies, merges, and prunes programPhaseOverrides cleanly from remote coach patches', async () => {
    const h = makeHarness();
    const r1 = await applyCoachPatches({
      schema: 1,
      patches: [
        {
          id: '2026-12-28-phase-ov-v1',
          programPhaseOverrides: {
            'tread-galloway-3-1-48': { rest: { target: 3.0 }, warmup: { seconds: 120 } },
          },
        },
      ],
    }, h.deps);
    expect(r1.applied).toHaveLength(1);
    expect(h.getState().programPhaseOverrides['tread-galloway-3-1-48']).toEqual({
      rest: { target: 3.0 },
      warmup: { seconds: 120 },
    });

    // Reverting rest back to factory default (3.1) prunes rest while keeping warmup duration
    const r2 = await applyCoachPatches({
      schema: 1,
      patches: [
        {
          id: '2026-12-28-phase-ov-v2',
          programPhaseOverrides: {
            'tread-galloway-3-1-48': { rest: { target: 3.1 } },
          },
        },
      ],
    }, h.deps);
    expect(r2.applied).toHaveLength(1);
    expect(h.getState().programPhaseOverrides['tread-galloway-3-1-48']).toEqual({
      warmup: { seconds: 120 },
    });
  });

  it('registers customPrograms, customPlans, queuePatch, and freestyle/program-list settings OTA without APK rebuild', async () => {
    try {
      const h = makeHarness({
        planStepOverrides: { 30: { slots: [{ equipment: 'treadmill', intervalsType: 'VirtualRun', name: 'Old', description: 'Old', seconds: 600 }] } },
      });
      const res = await applyCoachPatches({
        schema: 1,
        patches: [
          {
            id: '2027-01-09-phase2-tough-ruck-v1',
            label: 'Rolled out Phase 2 Tough Ruck Boston plan + 45m Ruck Climb',
            customPrograms: [
              {
                id: 'tread-ruck-climb-45',
                name: 'Indoor Ruck Climb (45m)',
                intervalsName: 'Treadmill Indoor Ruck Climb (45m)',
                group: 'z2',
                zone: 'Z2',
                equipment: 'treadmill',
                blurb: 'Tough Ruck build · 39m @ 3.1 mph · 8.0% grade + 3m WU/CD.',
                segments: [
                  { kind: 'warmup', label: 'WARM-UP', seconds: 180, rpm: null, mph: 2.8, incline: 2.0 },
                  { kind: 'steady', label: 'RUCK CLIMB', seconds: 2340, rpm: null, mph: 3.1, incline: 8.0 },
                  { kind: 'cooldown', label: 'COOL-DOWN', seconds: 180, rpm: null, mph: 2.5, incline: 0 },
                ],
              },
            ],
            programTargets: { 'tread-ruck-climb-45': 3.2 },
            customPlans: [
              {
                id: 'phase2-tough-ruck',
                title: 'Phase 2 · Tough Ruck Boston',
                steps: [
                  {
                    index: 0,
                    week: 1,
                    day: 1,
                    title: 'Wk 1 · Day 1 — Indoor Ruck Climb (45m)',
                    slots: [
                      {
                        equipment: 'treadmill',
                        programId: 'tread-ruck-climb-45',
                        intervalsType: 'Walk',
                        name: 'Indoor Ruck Climb (45m)',
                        description: '35 lb pack · 3.2 mph @ 8.0% incline.',
                        seconds: 2700,
                      },
                    ],
                  },
                ],
              },
            ],
            queuePatch: {
              planId: 'phase2-tough-ruck',
              stepIndex: 0,
              stagedDate: '2027-01-11',
              resetStepProgress: true,
              clearPlanStepOverrides: true,
            },
            settings: {
              freestyleTread: { runMph: 5.4, runIncline: 1.0, restMph: 3.0, restIncline: 1.0, restTimerSec: 60, restOpenEnded: false },
              treadmillProgramHidden: ['tread-galloway-1-1-20'],
              treadmillProgramOrder: ['tread-ruck-climb-45', 'tread-galloway-3-1-48'],
            },
          },
        ],
      }, h.deps);

      expect(res.applied).toHaveLength(1);
      const st = h.getState();
      // Custom program registered & placed before tread-free
      expect(programById('tread-ruck-climb-45')?.name).toBe('Indoor Ruck Climb (45m)');
      const treadList = programsForEquipment('treadmill');
      const customIdx = treadList.findIndex((p) => p.id === 'tread-ruck-climb-45');
      const freeIdx = treadList.findIndex((p) => p.id === 'tread-free');
      expect(customIdx).toBeGreaterThanOrEqual(0);
      expect(customIdx).toBeLessThan(freeIdx);
      expect(st.programTargets['tread-ruck-climb-45']).toBe(3.2);

      // Custom plan registered & queue switched cleanly
      expect(planById('phase2-tough-ruck').title).toBe('Phase 2 · Tough Ruck Boston');
      expect(st.queue.planId).toBe('phase2-tough-ruck');
      expect(st.queue.stepIndex).toBe(0);
      expect(st.queue.stagedDate).toBe('2027-01-11');
      expect(st.queue.completedSlots).toEqual([]);
      expect(st.planStepOverrides).toEqual({});

      // Freestyle & list visibility settings applied
      expect(st.freestyleTread.restMph).toBe(3.0);
      expect(st.freestyleTread.runMph).toBe(5.4);
      expect(st.treadmillProgramHidden).toEqual(['tread-galloway-1-1-20']);
      expect(st.treadmillProgramOrder).toEqual(['tread-ruck-climb-45', 'tread-galloway-3-1-48']);
    } finally {
      registerCustomPrograms([]);
      registerCustomPlans([]);
    }
  });

  it('mergeIntervalsStreamsIntoSamples & recomputeCardioMetaFromSamples preserve local tr/inc/GPS while replacing HR/watts/speed', () => {
    const existingBike: Sample[] = [
      { t: 0, w: 260, cad: 58, hr: 0, dist: 0, kcal: 0, tr: 59 },
      { t: 1, w: 270, cad: 59, hr: 162, dist: 8, kcal: 0.27, tr: 59 },
      { t: 2, w: 280, cad: 60, hr: 162, dist: 16, kcal: 0.55, tr: 59 },
    ];
    const bikeStreams = {
      time: [0, 1, 2],
      watts: [265, 275, 285],
      cadence: [58, 59, 60],
      heartrate: [169, 169, 170],
      distance: [0, 8.2, 16.5],
    };
    const mergedBike = mergeIntervalsStreamsIntoSamples(existingBike, bikeStreams, { equipment: 'airbike' }, 88.5);
    expect(mergedBike).toHaveLength(3);
    expect(mergedBike.map((s) => s.hr)).toEqual([169, 169, 170]);
    expect(mergedBike.map((s) => s.w)).toEqual([265, 275, 285]);
    expect(mergedBike.map((s) => s.tr)).toEqual([59, 59, 59]);
    expect(mergedBike[2].dist).toBe(16.5);

    const bikeMeta: WorkoutMeta = {
      id: 'my3ii3bdejhh',
      equipment: 'airbike',
      programId: 'n4x4',
      name: 'AirBike Z5 — Norwegian 4×4',
      startEpochMs: 1_798_234_685_000,
      status: 'saved',
      seconds: 3,
      kj: 0.5,
      avgW: 200,
      maxW: 270,
      avgHr: 150,
      maxHr: 162,
      rpe: 7,
      eventId: null,
      upload: 'done',
      patched: true,
      activityId: 'i227808687',
      lastError: null,
      notes: 'Reps 265W@165',
    };
    const nextMeta = recomputeCardioMetaFromSamples(bikeMeta, mergedBike, { activityId: 'i227811058' });
    expect(nextMeta.activityId).toBe('i227811058');
    expect(nextMeta.avgW).toBeCloseTo(275, 5);
    expect(nextMeta.maxW).toBe(285);
    expect(nextMeta.avgHr).toBeCloseTo((169 + 169 + 170) / 3, 5);
    expect(nextMeta.maxHr).toBe(170);
    expect(nextMeta.notes).toBe('Reps 265W@165');

    // Treadmill run preserves indoor `inc` grade and converts m/s velocity_smooth -> km/h
    const existingRun: Sample[] = [
      { t: 0, w: 0, cad: 164, hr: 140, dist: 0, kcal: 0, tr: 0, spd: 0, inc: 1.0 },
      { t: 1, w: 0, cad: 166, hr: 142, dist: 0, kcal: 0, tr: 0, spd: 0, inc: 1.0 },
    ];
    const runStreams = {
      time: [0, 1],
      heartrate: [141, 143],
      cadence: [82, 83], // half-cadence TCX strides/min
      distance: [2.46, 4.92],
      velocity_smooth: [2.459, 2.459], // 5.5 mph in m/s
    };
    const mergedRun = mergeIntervalsStreamsIntoSamples(existingRun, runStreams, { equipment: 'treadmill' }, 88.5);
    expect(mergedRun[0].inc).toBe(1.0);
    expect(mergedRun[0].spd).toBeCloseTo(8.85, 1);
    expect(mergedRun[0].cad).toBe(164); // restored full spm
    expect(mergedRun[1].kcal).toBeGreaterThan(0);
  });

  it('applyLiftSessionPatch edits finished Strength sessions safely and refuses active sessions', () => {
    const base: LiftSession = {
      id: 'sess_upper_1',
      name: 'Upper 1',
      routineId: 'day-upper-1',
      eventId: null,
      startMs: 1_798_000_000_000,
      endMs: 1_798_003_600_000,
      status: 'done',
      rpe: 6,
      bwKg: 88.5,
      exs: [
        {
          uid: 'ex_1',
          exId: 'paused-squat',
          sets: [
            { id: 's1', w: 100, r: 5, done: true, kind: 'n' },
            { id: 's2', w: 100, r: 5, done: true, kind: 'n' },
            { id: 's3', w: 100, r: 0, done: false, kind: 'n' },
          ],
        },
        {
          uid: 'ex_2',
          exId: 'cable-crunch',
          sets: [{ id: 's4', w: 30, r: 12, done: true, kind: 'n' }],
        },
      ],
    };

    // Never mutates active workout
    expect(applyLiftSessionPatch({ ...base, status: 'active' }, { sessionId: base.id, rpe: 9 })).toBeNull();

    const patched = applyLiftSessionPatch(base, {
      sessionId: base.id,
      rpe: 7,
      exs: [
        {
          exId: 'paused-squat',
          newExId: 'low-bar-squat',
          sets: [
            { setIndex: 0, wLb: 315, r: 5 },
            { setId: 's3', delete: true },
          ],
          appendSets: [{ wLb: 315, r: 10, done: true }],
        },
        { uid: 'ex_2', delete: true },
      ],
    })!;

    expect(patched.rpe).toBe(7);
    expect(patched.exs).toHaveLength(1);
    expect(patched.exs[0].exId).toBe('low-bar-squat');
    expect(patched.exs[0].sets).toHaveLength(3);
    expect(patched.exs[0].sets[0].w).toBeCloseTo(315 / 2.20462262, 2);
    expect(patched.exs[0].sets[2].r).toBe(10);
    // Input session untouched
    expect(base.exs).toHaveLength(2);
    expect(base.exs[0].exId).toBe('paused-squat');
  });

  it('live config/coach-patch.json Option B patch mirrors PHASE2_TOUGH_RUCK_PLAN with minBuild 277 and preserves live stepIndex', async () => {
    const raw = readFileSync(resolve(process.cwd(), 'config/coach-patch.json'), 'utf8');
    const feed = JSON.parse(raw) as CoachPatchFeed;
    const optB = feed.patches.find((p) => p.id === '2026-12-31-disney-10k-option-b-sun-dress-v1');
    expect(optB).toBeDefined();
    expect(optB?.minBuild).toBe(277);
    expect(optB?.queuePatch?.planId).toBe('phase2-toughruck');
    expect(optB?.queuePatch?.stepIndex).toBeUndefined();
    expect(optB?.queuePatch?.stagedDate).toBeUndefined();
    expect(optB?.customPlans?.[0]?.steps).toEqual(PHASE2_TOUGH_RUCK_PLAN.steps);

    // Simulating live phone on v0.278 at Step 33 with stale Dec 28 planStepOverrides -> projects Option B cleanly!
    const h = makeHarness({
      appliedCoachPatches: feed.patches.filter((p) => p.id !== '2026-12-31-disney-10k-option-b-sun-dress-v1').map((p) => p.id),
      planStepOverrides: { 36: { title: 'Stale', slots: PHASE2_TOUGH_RUCK_PLAN.steps[36].slots } },
      queue: {
        ...defaultQueueState(),
        planId: 'phase1-disney10k',
        stepIndex: 33,
        stagedDate: '2026-12-30',
      },
    });
    const res = await applyCoachPatches(feed, { ...h.deps, todayYmd: () => '2026-12-31', appBuild: () => 278 });
    expect(res.applied.map((p) => p.id)).toEqual(['2026-12-31-disney-10k-option-b-sun-dress-v1']);
    const after = h.getState();
    expect(after.queue.planId).toBe('phase2-toughruck');
    expect(after.queue.stepIndex).toBe(33);
    expect(after.planStepOverrides).toEqual({});
    const proj = projectPlan(after.customPlans[0], after.queue, '2026-12-31', 0);
    expect(proj[33].date).toBe('2026-12-31');
    expect(proj[36].date).toBe('2027-01-03');
    expect(proj[41].date).toBe('2027-01-08');
    expect(proj[43].date).toBe('2027-01-11');
  });
});
