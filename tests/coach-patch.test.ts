import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { PHASE1_DISNEY_10K_PLAN, PHASE1_PLAN, applyPlanOverrides } from '../src/domain/plan';
import { applyCoachPatches, type CoachAttachVideo, type CoachPatchDeps, type CoachPatchFeed, type CoachRepairCardio } from '../src/store/coachPatch';
import { DEFAULTS, type Settings } from '../src/store/settings';
import type { Routine } from '../src/lifts/types';
import type { Sample } from '../src/types';
import { DEC_25_AIRBIKE_HR_RANGES, smoothCardioHr, smoothCardioSamples } from '../src/workout/repair';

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
  const deps: CoachPatchDeps = {
    getSettings: () => state,
    updateSettings: (patch) => {
      state = { ...state, ...patch };
      return state;
    },
    todayYmd: () => '2026-11-25',
    nowMs: () => 1_795_600_000_000,
    upsertRoutine: async (r) => { routines.set(r.id, r); },
    updateExerciseCams: async (exId, list) => { cams.set(exId, list); },
    attachVideo: async (v) => { attached.push(v); },
    repairCardio: async (spec) => { repaired.push(spec); },
  };
  return { deps, getState: () => state, routines, cams, attached, repaired };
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

    // Live config/coach-patch.json applied to an unpatched phase1-disney10k device must leave Step 41 as Disney 10K Race!
    const liveFeed = JSON.parse(
      readFileSync(resolve(process.cwd(), 'config/coach-patch.json'), 'utf8'),
    ) as CoachPatchFeed;
    const h2 = makeHarness({
      queue: { ...DEFAULTS.queue, planId: PHASE1_DISNEY_10K_PLAN.id, stepIndex: 26, stagedDate: '2026-12-22' },
      appliedCoachPatches: [],
    });
    await applyCoachPatches(liveFeed, { ...h2.deps, todayYmd: () => '2026-12-21' });
    const resolved = applyPlanOverrides(PHASE1_DISNEY_10K_PLAN, h2.getState().planStepOverrides);
    expect(resolved.steps[41].slots[0].programId).toBe('tread-disney-10k');
    expect(resolved.steps[32].slots[0].name).toContain('Lower 2');
    expect(resolved.steps[34].slots[0].programId).toBe('v5x3');
  });
});
