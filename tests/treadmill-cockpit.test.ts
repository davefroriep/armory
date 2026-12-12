import { describe, expect, it } from 'vitest';
import { applyProgramTarget, programById } from '../src/domain/programs';
import {
  DEFAULT_FREESTYLE_TREAD_PREFS,
  adjustFreestyleIncline,
  adjustFreestyleRestTime,
  adjustFreestyleSpeed,
  adjustPlannedTreadDuration,
  adjustPlannedTreadIncline,
  adjustPlannedTreadSpeed,
  checkFreestyleTick,
  createFreestyleState,
  freestyleActiveIncline,
  freestyleActiveMph,
  freestyleCurrentSegment,
  freestyleToSegments,
  resolveFreestyleManualPace,
  sanitizeFreestyleTreadPrefs,
  toggleFreestyleMode,
  toggleFreestyleRestOpenEnded,
} from '../src/domain/treadmillCockpit';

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
    expect(r1.segments[16].mph).toBe(3.3); // WALK 8 untouched

    // Active index 16 = final WALK 8/8: bumping to 5.5 mph turns final rest into extended jog without touching any past walks or jogs!
    const r2 = adjustPlannedTreadSpeed(r1.segments, 16, 2.2);
    expect(r2.changed).toBe(true);
    expect(r2.nextMph).toBe(5.5);
    expect(r2.segments[2].mph).toBe(3.3); // past WALK 1 frozen
    expect(r2.segments[14].mph).toBe(3.3); // past WALK 7 frozen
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
    expect(st.restMph).toBe(3.3);
    expect(st.restIncline).toBe(1.0);

    // Ready-state preview toggle flips without pushing history
    st = toggleFreestyleMode(st, 0, false);
    expect(st.mode).toBe('rest');
    expect(st.history).toHaveLength(0);
    expect(freestyleActiveMph(st)).toBe(3.3);
    expect(st.restCountdownSec).toBe(60);

    st = adjustFreestyleSpeed(st, -0.3).state;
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
