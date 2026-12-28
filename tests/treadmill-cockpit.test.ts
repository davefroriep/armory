import { describe, expect, it } from 'vitest';
import { ALERT_SPECS, synthesizeBellPcm } from '../src/audio/audio';
import { TrackAccumulator } from '../src/domain/gps';
import { PHASE1_DISNEY_10K_PLAN } from '../src/domain/plan';
import {
  applyProgramTarget, effectivePlannedDistanceMiles, fmtMiles, formatProgramOverview,
  plannedDistanceMiles, programById, remainingDistanceMiles, totalSeconds,
} from '../src/domain/programs';
import { renderCompletedCardioSlot, renderPlannedSlot, todayCompletedItems, type ZoomLookup } from '../src/ui/dayZoom';
import {
  DEFAULT_FREESTYLE_TREAD_PREFS,
  adjustFreestyleIncline,
  adjustFreestyleRestTime,
  adjustFreestyleSpeed,
  adjustPlannedTreadDuration,
  adjustPlannedTreadIncline,
  adjustPlannedTreadSpeed,
  checkFreestyleTick,
  computePauseModalPlan,
  createFreestyleState,
  detectGallowayRatio,
  freestyleActiveIncline,
  freestyleActiveMph,
  freestyleCurrentSegment,
  freestyleToSegments,
  isGallowayProgram,
  resolveFreestyleManualPace,
  restartPlannedActiveBlock,
  sanitizeFreestyleTreadPrefs,
  switchGallowayRatio,
  toggleFreestyleMode,
  toggleFreestyleRestOpenEnded,
} from '../src/domain/treadmillCockpit';
import { DEC_24_GALLOWAY_RANGES, smoothCardioSamples } from '../src/workout/repair';

describe('Planned treadmill live adjustments', () => {
  it('freezes past bars and updates current + future segments of the same phase only', () => {
    const galloway = programById('tread-galloway-1-1-20')!;
    // Segment layout: 0=WARM-UP, 1=JOG1, 2=WALK1, 3=JOG2, 4=WALK2, ..., 15=JOG8, 16=WALK8, 17=COOL-DOWN
    // Active index 15 = JOG 8/8: bumping +0.2 mph should leave JOG 1..7 at 5.5 and bump JOG 8 to 5.7
    const r1 = adjustPlannedTreadSpeed(galloway.segments, 15, 0.2);
    expect(r1.changed).toBe(true);
    expect(r1.nextMph).toBe(5.7);
    expect(r1.segments[1].mph).toBe(5.5); // past JOG 1 frozen
    expect(r1.segments[13].mph).toBe(5.5); // past JOG 7 frozen
    expect(r1.segments[15].mph).toBe(5.7); // active JOG 8 updated
    expect(r1.segments[16].mph).toBe(3.1); // WALK 8 untouched

    // Active index 16 = final WALK 8/8: bumping to 5.5 mph turns final rest into extended jog without touching any past walks or jogs!
    const r2 = adjustPlannedTreadSpeed(r1.segments, 16, 2.4);
    expect(r2.changed).toBe(true);
    expect(r2.nextMph).toBe(5.5);
    expect(r2.segments[2].mph).toBe(3.1); // past WALK 1 frozen
    expect(r2.segments[14].mph).toBe(3.1); // past WALK 7 frozen
    expect(r2.segments[15].mph).toBe(5.7); // past JOG 8 frozen
    expect(r2.segments[16].mph).toBe(5.5); // active WALK 8 updated
    expect(r2.segments[17].mph).toBe(2.5); // COOL-DOWN untouched
  });

  it('adjusts incline for current + remaining blocks of same kind and clamps safely', () => {
    const galloway = programById('tread-galloway-1-1-20')!;
    const r = adjustPlannedTreadIncline(galloway.segments, 3, 0.5);
    expect(r.changed).toBe(true);
    expect(r.nextIncline).toBe(1.5);
    expect(r.segments[1].incline).toBe(1.0); // past JOG 1 frozen
    expect(r.segments[2].incline).toBe(1.0); // WALK 1 untouched
    expect(r.segments[3].incline).toBe(1.5); // active JOG 2 updated
    expect(r.segments[5].incline).toBe(1.5); // future JOG 3 updated
  });

  it('adjusts duration ONLY on the active block and protects elapsed + 5s buffer', () => {
    const galloway = programById('tread-galloway-1-1-20')!;
    const up = adjustPlannedTreadDuration(galloway.segments, 3, 15, 20, false);
    expect(up.changed).toBe(true);
    expect(up.nextSec).toBe(75);
    expect(up.segments[1].seconds).toBe(60); // past JOG 1 untouched
    expect(up.segments[3].seconds).toBe(75); // active JOG 2 updated
    expect(up.segments[5].seconds).toBe(60); // future JOG 3 untouched

    // When already 50s into a 60s block, minAllowed = 55s -> subtracting 15s clamps to 55s
    const down = adjustPlannedTreadDuration(galloway.segments, 3, -15, 50, false);
    expect(down.changed).toBe(true);
    expect(down.nextSec).toBe(55);

    // At 56s into a 60s block (minAllowed = 61 > 60), subtracting 15s is a safe no-op (never jumps duration UP!)
    const noop = adjustPlannedTreadDuration(galloway.segments, 3, -15, 56, false);
    expect(noop.changed).toBe(false);
    expect(noop.nextSec).toBe(60);
  });

  it('applyProgramTarget(fromIndex) preserves completed past bars', () => {
    const galloway = programById('tread-galloway-1-1-20')!;
    const patched = applyProgramTarget(galloway, 5.8, 5);
    expect(patched.segments[1].mph).toBe(5.5);
    expect(patched.segments[3].mph).toBe(5.5);
    expect(patched.segments[5].mph).toBe(5.8);
    expect(patched.segments[7].mph).toBe(5.8);
  });
});

describe('Freestyle treadmill state machine', () => {
  it('maintains strictly independent Run vs Rest speed & incline memory', () => {
    let st = createFreestyleState();
    expect(freestyleActiveMph(st)).toBe(5.5);
    expect(freestyleActiveIncline(st)).toBe(1.0);

    st = adjustFreestyleSpeed(st, 0.4).state;
    st = adjustFreestyleIncline(st, 1.0).state;
    expect(st.runMph).toBe(5.9);
    expect(st.runIncline).toBe(2.0);
    expect(st.restMph).toBe(3.1);
    expect(st.restIncline).toBe(1.0);

    // Ready-state preview toggle flips without pushing history
    st = toggleFreestyleMode(st, 0, false);
    expect(st.mode).toBe('rest');
    expect(st.history).toHaveLength(0);
    expect(freestyleActiveMph(st)).toBe(3.1);
    expect(st.restCountdownSec).toBe(60);

    st = adjustFreestyleSpeed(st, -0.1).state;
    st = adjustFreestyleIncline(st, -0.5).state;
    expect(st.restMph).toBe(3.0);
    expect(st.restIncline).toBe(0.5);
    expect(st.runMph).toBe(5.9);
    expect(st.runIncline).toBe(2.0);
  });

  it('records active blocks on toggle and resolves historical manual pace accurately', () => {
    let st = createFreestyleState({ runMph: 6.0, runIncline: 1.5, restMph: 3.2, restIncline: 0.5 });
    // Run 0..90s
    st = toggleFreestyleMode(st, 90, true);
    expect(st.mode).toBe('rest');
    expect(st.blockStartSec).toBe(90);
    expect(st.restCountdownSec).toBe(60);
    expect(st.history).toHaveLength(1);
    expect(st.history[0]).toMatchObject({ mode: 'run', mph: 6.0, incline: 1.5, startSec: 0, durationSec: 90 });

    // Rest 90..150s
    expect(resolveFreestyleManualPace(st, 45)).toEqual({ mph: 6.0, incline: 1.5 });
    expect(resolveFreestyleManualPace(st, 100)).toEqual({ mph: 3.2, incline: 0.5 });

    const segs = freestyleToSegments(st, 110, false);
    expect(segs).toHaveLength(2);
    expect(segs[0].kind).toBe('work');
    expect(segs[0].seconds).toBe(90);
    expect(segs[1].kind).toBe('rest');
    expect(segs[1].seconds).toBe(60);
  });

  it('supports rest timer +-15s, open-ended infinity toggle, 5s warning, and auto-return to Run', () => {
    let st = createFreestyleState();
    st = toggleFreestyleMode(st, 120, true); // enter REST at t=120s, default 60s countdown
    expect(st.restCountdownSec).toBe(60);

    // Bump +15s while resting -> updates current countdown AND remembered restTimerSec
    st = adjustFreestyleRestTime(st, 15, 10, true).state;
    expect(st.restCountdownSec).toBe(75);
    expect(st.restTimerSec).toBe(75);

    // Check 5s warning and expiry
    const tWarn = checkFreestyleTick(st, 120 + 70.2);
    expect(tWarn.warning5s).toBe(true);
    expect(tWarn.expired).toBe(false);

    const tExp = checkFreestyleTick(st, 120 + 75.0);
    expect(tExp.expired).toBe(true);

    // Toggle open-ended while already 80s into rest, then re-arm timed -> must not expire instantly!
    st = toggleFreestyleRestOpenEnded(st, 80, true);
    expect(st.restCountdownSec).toBeNull();
    expect(st.restOpenEnded).toBe(true);
    expect(checkFreestyleTick(st, 120 + 80).expired).toBe(false);

    st = toggleFreestyleRestOpenEnded(st, 80, true);
    expect(st.restOpenEnded).toBe(false);
    expect(st.restCountdownSec).toBe(95); // ceil(80) + 15 > 75

    const curSeg = freestyleCurrentSegment(st, 120 + 80, false);
    expect(curSeg.label).toBe('REST');
    expect(curSeg.tag).toBe('REST 1');
  });

  it('sanitizes persisted freestyle preferences cleanly', () => {
    expect(sanitizeFreestyleTreadPrefs(null)).toEqual(DEFAULT_FREESTYLE_TREAD_PREFS);
    expect(
      sanitizeFreestyleTreadPrefs({
        runMph: 99,
        runIncline: -3,
        restMph: 0.2,
        restIncline: 4.3,
        restTimerSec: 5,
        restOpenEnded: true,
      }),
    ).toEqual({
      runMph: 12.0,
      runIncline: 0.0,
      restMph: 1.0,
      restIncline: 4.5,
      restTimerSec: 15,
      restOpenEnded: true,
    });
  });
});

describe('Disney 10K race mode, Galloway 2:1/3:1/4:1 toggle, Option C taper & Dec 24 repair', () => {
  it('configures Disney 10K as a 100-min buffered 3:1 race preset with 0s warm-up', () => {
    const race = programById('tread-disney-10k')!;
    expect(race).toBeTruthy();
    expect(isGallowayProgram(race)).toBe(true);
    expect(race.segments[0].kind).toBe('work');
    expect(race.segments[0].seconds).toBe(180);
    expect(race.segments[1].kind).toBe('rest');
    expect(race.segments[1].seconds).toBe(60);
    expect(totalSeconds(race)).toBe(6000); // 100:00 buffer
    expect(detectGallowayRatio(race.segments, 0)).toBe('3:1');
  });

  it('switches Disney 10K between 3:1, 4:1, and 2:1 while preserving the ~100-min buffer', () => {
    const race = programById('tread-disney-10k')!;
    const to4 = switchGallowayRatio(race.segments, 0, 0, true, '4:1');
    expect(to4.changed).toBe(true);
    expect(detectGallowayRatio(to4.segments, 0)).toBe('4:1');
    expect(to4.segments[0].seconds).toBe(240);
    expect(to4.segments.filter((g) => g.kind === 'work').length).toBe(20);
    expect(totalSeconds({ ...race, segments: to4.segments })).toBe(6000);

    const to2 = switchGallowayRatio(to4.segments, 0, 0, true, '2:1');
    expect(to2.changed).toBe(true);
    expect(detectGallowayRatio(to2.segments, 0)).toBe('2:1');
    expect(to2.segments[0].seconds).toBe(120);
    expect(to2.segments.filter((g) => g.kind === 'work').length).toBe(33);
    expect(totalSeconds({ ...race, segments: to2.segments })).toBe(5940);
  });

  it('freezes past blocks, preserves live speeds, and never snaps backward when toggling mid-jog', () => {
    const g3 = programById('tread-galloway-3-1-30')!;
    // Customize jog speed to 5.3 mph before toggling
    const custom = adjustPlannedTreadSpeed(g3.segments, 1, -0.2).segments;
    // Active at Rep 2 JOG (index 3), already 135s into 180s jog -> toggle to 2:1 (120s)
    const switched = switchGallowayRatio(custom, 3, 135, false, '2:1');
    expect(switched.changed).toBe(true);
    // Warm-up (0), Rep 1 JOG (1, 180s) and Rep 1 WALK (2, 60s) stay untouched
    expect(switched.segments[0].kind).toBe('warmup');
    expect(switched.segments[1].seconds).toBe(180);
    expect(switched.segments[2].seconds).toBe(60);
    // Active JOG clamps cleanly to ceil(135) + 5 = 140s instead of snapping to 120s
    expect(switched.segments[3].seconds).toBe(140);
    // Future JOG blocks use 120s AND preserve customized 5.3 mph speed
    expect(switched.segments[4].kind).toBe('rest');
    expect(switched.segments[5].kind).toBe('work');
    expect(switched.segments[5].seconds).toBe(120);
    expect(switched.segments[5].mph).toBe(5.3);
    // Trailing cooldown stays preserved
    expect(switched.segments[switched.segments.length - 1].kind).toBe('cooldown');
  });

  it('synthesizes distinct ascending chime vs descending chimeDown PCM buffers', () => {
    const up = synthesizeBellPcm(ALERT_SPECS.chime.durSec, ALERT_SPECS.chime.hits);
    const dn = synthesizeBellPcm(ALERT_SPECS.chimeDown.durSec, ALERT_SPECS.chimeDown.hits);
    expect(up.length).toBeGreaterThan(10_000);
    expect(dn.length).toBeGreaterThan(10_000);
    expect(ALERT_SPECS.chime.hits[0].freq).toBeLessThan(ALERT_SPECS.chime.hits[2].freq);
    expect(ALERT_SPECS.chimeDown.hits[0].freq).toBeGreaterThan(ALERT_SPECS.chimeDown.hits[2].freq);
  });

  it('applies Option C taper in PHASE1_DISNEY_10K_PLAN (drops Jan 4 Lower 2, 3:1 runs)', () => {
    // Step index 37 = Wk 7 Day 3 (Mon Jan 4) -> Dress Rehearsal only, no Lower 2
    const jan4 = PHASE1_DISNEY_10K_PLAN.steps[37];
    expect(jan4.slots.some((sl) => sl.equipment === 'strength')).toBe(false);
    expect(jan4.slots[0].programId).toBe('tread-galloway-3-1-35');
    // Step index 41 = Fri Jan 8 Disney 10K Race
    const raceDay = PHASE1_DISNEY_10K_PLAN.steps[41];
    expect(raceDay.slots[0].programId).toBe('tread-disney-10k');
    expect(raceDay.slots[0].seconds).toBe(6000);
  });

  it('repairs Dec 24 Galloway samples to ~2.25 mi & 1.0% incline while preserving HR', () => {
    const broken = Array.from({ length: 1744 }, (_, t) => ({
      t,
      w: 0,
      cad: 0,
      hr: 120 + (t % 40),
      dist: t * 0.39,
      kcal: t * 0.04,
      tr: 0,
      spd: 1.43,
      inc: 0.0,
    }));
    const fixed = smoothCardioSamples(broken, DEC_24_GALLOWAY_RANGES, 88.5);
    expect(fixed.length).toBe(1744);
    expect(fixed[0].hr).toBe(broken[0].hr);
    expect(fixed[500].hr).toBe(broken[500].hr);
    expect(fixed[200].spd).toBeCloseTo(5.5 * 1.609344, 1);
    expect(fixed[200].inc).toBe(1.0);
    expect(fixed[260].spd).toBeCloseTo(3.3 * 1.609344, 1);
    const miles = fixed[fixed.length - 1].dist / 1609.344;
    expect(miles).toBeGreaterThan(2.2);
    expect(miles).toBeLessThan(2.3);
  });
});

describe('Hardened Pause environment & GPS re-anchor on resume', () => {
  it('plans Resume vs Restart JOG / Start JOG now cleanly by block position', () => {
    const race = programById('tread-disney-10k')!;
    // Early in JOG (<10s in): no redundant Restart button
    const early = computePauseModalPlan({
      isFreeTread: false,
      seg: race.segments[0],
      nextSeg: race.segments[1],
      intoSec: 5,
      remainingSec: 175,
      nominalSegSec: 180,
      isGalloway: true,
      segments: race.segments,
      activeIndex: 0,
    });
    expect(early.primaryLabel).toBe('Resume JOG (2:55 left)');
    expect(early.altAction).toBeNull();

    // Mid-JOG (160s in, 20s left): offers Restart JOG (3:00)
    const midJog = computePauseModalPlan({
      isFreeTread: false,
      seg: race.segments[0],
      nextSeg: race.segments[1],
      intoSec: 160,
      remainingSec: 20,
      nominalSegSec: 180,
      isGalloway: true,
      segments: race.segments,
      activeIndex: 0,
    });
    expect(midJog.primaryLabel).toBe('Resume JOG (0:20 left)');
    expect(midJog.altAction).toBe('restart_work');
    expect(midJog.altLabel).toBe('Restart JOG (3:00)');

    // Mid-WALK (15s in, 45s left): offers Start JOG now (3:00)
    const midWalk = computePauseModalPlan({
      isFreeTread: false,
      seg: race.segments[1],
      nextSeg: race.segments[2],
      intoSec: 15,
      remainingSec: 45,
      nominalSegSec: 60,
      isGalloway: true,
      segments: race.segments,
      activeIndex: 1,
    });
    expect(midWalk.primaryLabel).toBe('Resume WALK (0:45 left)');
    expect(midWalk.altAction).toBe('skip_to_next');
    expect(midWalk.altLabel).toBe('Start JOG now (3:00)');
  });

  it('restarts active jog block to full nominal duration without inflating reps or doubling on repeat', () => {
    const race = programById('tread-disney-10k')!;
    const r1 = restartPlannedActiveBlock(race.segments, 0, 160, 180);
    expect(r1.changed).toBe(true);
    expect(r1.segments.length).toBe(race.segments.length);
    // Remaining at into=160 is 340 - 160 = 180s (exact 3:00!)
    expect(r1.segments[0].seconds).toBe(340);

    // Pausing again 20s later (into=180) and restarting again yields 180 + 180 = 360 (still 3:00 left, not 6:00!)
    const r2 = restartPlannedActiveBlock(r1.segments, 0, 180, 180);
    expect(r2.segments[0].seconds).toBe(360);
  });

  it('re-anchors TrackAccumulator cleanly on resume after an indoor restroom GPS drop', () => {
    const tr = new TrackAccumulator();
    tr.setActive(true);
    tr.ingest({ lat: 28.3747, lon: -81.5494, alt: 30, acc: 5, ms: 1000, spdMs: 2.4 });
    tr.ingest({ lat: 28.3748, lon: -81.5494, alt: 30, acc: 5, ms: 5000, spdMs: 2.4 });
    const distBeforePause = tr.distM;
    expect(distBeforePause).toBeGreaterThan(8);

    // Pause during restroom stop (no valid GPS inside; user walks 40m away while paused)
    tr.setActive(false);
    // Resume outside 40m away -> first post-resume fix MUST re-anchor instead of adding a 40m teleport jump!
    tr.setActive(true);
    expect(tr.speedMs).toBe(0);
    tr.ingest({ lat: 28.3752, lon: -81.5494, alt: 30, acc: 5, ms: 125_000, spdMs: 2.0 });
    expect(tr.distM).toBeCloseTo(distBeforePause, 3);
    // Next real running step adds normal distance cleanly
    tr.ingest({ lat: 28.3753, lon: -81.5494, alt: 30, acc: 5, ms: 129_000, spdMs: 2.4 });
    expect(tr.distM).toBeGreaterThan(distBeforePause + 8);
    expect(tr.distM).toBeLessThan(distBeforePause + 18);
  });

  it('computes planned treadmill distance and overview text accurately across defaults, overrides, and non-treadmill', () => {
    // Galloway 3:1 (30m): 180s @ 3.0 + 6*(180s @ 5.5 + 60s @ 3.1) + 180s @ 2.5 = 8046 / 3600 = 2.235 mi
    const g30 = programById('tread-galloway-3-1-30')!;
    const mi = plannedDistanceMiles(g30);
    expect(mi).toBeCloseTo(2.235, 3);
    expect(fmtMiles(mi, true)).toBe('~2.24 mi');
    expect(formatProgramOverview(g30)).toBe('~2.24 mi · 30:00 · 18:00 work');

    // Raising jog speed increases effectivePlannedDistanceMiles
    const fasterMi = effectivePlannedDistanceMiles('tread-galloway-3-1-30', { 'tread-galloway-3-1-30': 6.0 });
    expect(fasterMi).toBeGreaterThan(mi);
    expect(fasterMi).toBeCloseTo(2.385, 3);

    // Freestyle treadmill and AirBike return 0 planned distance; AirBike overview stays duration-only
    expect(plannedDistanceMiles(programById('tread-free')!)).toBe(0);
    expect(remainingDistanceMiles(programById('tread-free')!.segments, 0, 0)).toBe(0);
    const n4x4 = programById('n4x4')!;
    expect(plannedDistanceMiles(n4x4)).toBe(0);
    expect(formatProgramOverview(n4x4)).toContain('total');
    expect(formatProgramOverview(n4x4)).not.toContain(' mi');

    // Remaining planned distance: full before start, decreases cleanly mid-block, 0 after end
    expect(remainingDistanceMiles(g30.segments, -1, 0)).toBeCloseTo(mi, 4);
    // 90s into warm-up (180s @ 3.0 mph): 0.075 mi elapsed -> 2.255 - 0.075 = 2.180 mi remaining
    expect(remainingDistanceMiles(g30.segments, 0, 90)).toBeCloseTo(mi - 0.075, 4);
    // Past end of schedule -> 0 (never negative)
    expect(remainingDistanceMiles(g30.segments, g30.segments.length, 0)).toBe(0);
    // Over-running active block seconds clamps active remaining to 0 (never negative)
    expect(remainingDistanceMiles(g30.segments, g30.segments.length - 1, 999)).toBe(0);
  });

  it('renders total distance on Today/DayZoom planned and completed treadmill cards', () => {
    const emptyLookup: ZoomLookup = {
      exOf: () => undefined,
      rowOf: () => undefined,
      prevOf: () => null,
      routines: [],
      prs: new Map(),
      unit: 'lb',
    };
    const plannedHtml = renderPlannedSlot({
      name: 'Galloway 3:1 (30m)',
      equipment: 'treadmill',
      programId: 'tread-galloway-3-1-30',
      intervalsType: 'VirtualRun',
      seconds: 1800,
      description: '3:1 consolidation',
    }, 'pending', emptyLookup, 's35:0', 6);
    expect(plannedHtml).toContain('~2.24 mi');
    expect(plannedHtml).toContain('Run · ~2.24 mi · 30 min');

    const doneMeta = {
      id: 'run-1',
      name: 'Galloway 3:1 (30m)',
      equipment: 'treadmill' as const,
      programId: 'tread-galloway-3-1-30',
      startEpochMs: Date.now(),
      seconds: 1800,
      distanceM: 3782, // 2.35 mi
      avgW: 0,
      maxW: 0,
      avgHr: 145,
      maxHr: 160,
      kj: 0,
      rpe: null,
      eventId: null,
      patched: false,
      activityId: null,
      lastError: null,
      status: 'saved' as const,
      upload: 'done' as const,
    };
    const doneHtml = renderCompletedCardioSlot(doneMeta);
    expect(doneHtml).toContain('Run · 2.35 mi · 30 min');
    expect(doneHtml).toContain('<i>2.35 mi</i>');

    const todayDone = todayCompletedItems({ lifts: [], cardio: [doneMeta] }, emptyLookup);
    expect(todayDone).toHaveLength(1);
    expect(todayDone[0].compactSub).toBe('2.35 mi');
    expect(todayDone[0].sub).toContain('2.35 mi');
  });
});
