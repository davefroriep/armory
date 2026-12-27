import { describe, expect, it } from 'vitest';
import { bpmForRpm, rpmForWatts, wattsForRpm } from '../src/domain/airbikeCurve';
import {
  PROGRAMS, SPIN_PROGRAMS, TREADMILL_PROGRAMS, adjustProgramReps, applyProgramPhaseOverrides, applyProgramTarget,
  canAdjustProgramReps, clampEdgeDuration, clampPhaseTarget, clampTreadIncline, countWorkReps, defaultProgramTarget,
  effectiveProgramTarget, evaluateCardioProgression, extractProgramPhaseOverrides, formatHudRepLabel,
  formatHudTrimLabel, formatProgramTarget, fmtRpm, programById, programPhaseOverridesEqual,
  pruneProgramPhaseOverrides, repBounds, resolveProgram, scaleSpinTargetsForFtp, summarizeProgramPhases,
  targetWatts, totalSeconds, workSeconds,
} from '../src/domain/programs';
import { sanitizeProgramPhaseOverrides } from '../src/store/settings';
import { locate } from '../src/domain/timeline';
import { Emitter } from '../src/emitter';
import { WorkoutEngine } from '../src/domain/engine';
import { gateOpen } from '../src/domain/gate';
import { arrange, moveProgram, restoreOrder, toggleHidden } from '../src/domain/library';
import { computeTransitionBeacon } from '../src/domain/beacon';
import { repNote, repStats } from '../src/domain/reps';
import {
  computeGaugeModel, cueFor, hrCue, isRampUpTransition, pacerDecision,
  rampCueFor, rampSpeedCueFor, rampWattsCueFor, speedCueFor, wattsCueFor, type PacerConfig,
} from '../src/domain/pacer';
import { buildTcx } from '../src/domain/tcx';

describe('Assault curve', () => {
  it('matches the documented targets', () => {
    expect(Math.round(wattsForRpm(54.5))).toBe(223);
    expect(Math.round(wattsForRpm(55))).toBe(228);
    expect(Math.round(wattsForRpm(56))).toBe(240);
    expect(Math.round(wattsForRpm(57))).toBe(252);
    expect(Math.round(wattsForRpm(40))).toBe(99);
    expect(Math.round(wattsForRpm(44))).toBe(127);
    expect(Math.round(wattsForRpm(100))).toBe(1205);
  });
  it('extrapolates cubically above 100 RPM', () => {
    expect(Math.round(wattsForRpm(110))).toBe(1604);
  });
  it('inverts', () => {
    for (const r of [20, 44.5, 54.5, 66, 95]) expect(rpmForWatts(wattsForRpm(r))).toBeCloseTo(r, 6);
    expect(rpmForWatts(0)).toBe(0);
  });
  it('metronome is 2 beats per revolution', () => {
    expect(bpmForRpm(55)).toBe(110);
  });
});

describe('programs', () => {
  const dur = (id: string) => totalSeconds(programById(id)!);
  it('totals match the Armory primer', () => {
    expect(dur('n4x4')).toBe(33 * 60);
    expect(dur('v5x3')).toBe(30 * 60);
    expect(dur('p6x2')).toBe(29 * 60);
    expect(dur('b6030')).toBe(33 * 60);
    expect(workSeconds(programById('n4x4')!)).toBe(16 * 60);
    expect(workSeconds(programById('v5x3')!)).toBe(15 * 60);
    expect(workSeconds(programById('p6x2')!)).toBe(12 * 60);
    expect(workSeconds(programById('b6030')!)).toBe(16 * 60);
  });
  it('4th recovery of Norwegian is the cool-down; Billat has 7 floats per set', () => {
    const n = programById('n4x4')!.segments;
    expect(n[n.length - 1].kind).toBe('cooldown');
    const b = programById('b6030')!.segments;
    expect(b.filter((g) => g.kind === 'float').length).toBe(14);
    expect(b.filter((g) => g.label === 'SET REST').length).toBe(1);
  });
  it('tabata / sprint are 4:00 and 4:00', () => {
    expect(dur('tabata')).toBe(240);
    expect(dur('sprint1020')).toBe(240);
  });
  it('ids are unique; default order is preferred-first and the weak programs ship hidden', () => {
    expect(new Set(PROGRAMS.map((p) => p.id)).size).toBe(PROGRAMS.length);
    expect(PROGRAMS.filter((p) => p.group === 'z5' && !p.hidden).map((p) => p.id)).toEqual(['n4x4', 'v5x3', 'b6030']);
    expect(PROGRAMS.filter((p) => p.hidden).map((p) => p.id).sort()).toEqual(['p6x2', 'tabata', 'z2']);
    expect([56, 55, 57, 54.5, 53.5].map(fmtRpm)).toEqual(['56', '55', '57', '55', '54']);
  });
  it('whole-integer AirBike targets: 4x4=54 (218W), 5x3=55 (228W), 60/30=56 (240W), Z2/Free=45', () => {
    const rpm = (id: string) => programById(id)!.segments.find((g) => g.kind === 'work' || g.kind === 'steady')!.rpm!;
    expect(rpm('n4x4')).toBe(54);
    expect(rpm('v5x3')).toBe(55);
    expect(rpm('b6030')).toBe(56);
    expect(rpm('p6x2')).toBe(56);
    expect(rpm('z2')).toBe(45);
    expect(programById('free')!.paceRpm).toBe(45);
    expect(targetWatts(programById('n4x4')!.segments.find((g) => g.kind === 'work')!)).toBe(218);
    expect(targetWatts(programById('v5x3')!.segments.find((g) => g.kind === 'work')!)).toBe(228);
    expect(targetWatts(programById('b6030')!.segments.find((g) => g.kind === 'work')!)).toBe(240);
  });
  it('recoveries between reps are HR-gated, warm-up / cool-down / floats are not', () => {
    for (const id of ['n4x4', 'v5x3', 'p6x2']) {
      const segs = programById(id)!.segments;
      for (const g of segs) expect(!!g.gate).toBe(g.kind === 'rest');
      for (const g of segs.filter((x) => x.gate)) expect(g.gate!.minSec).toBe(g.seconds);
    }
    const b = programById('b6030')!.segments;
    expect(b.filter((g) => g.gate).map((g) => g.label)).toEqual(['SET REST']);
    expect(b.filter((g) => g.kind === 'float').every((g) => !g.gate)).toBe(true);
  });
  it('resolveProgram snaps AirBike targets to whole RPMs and applies stored programTargets directly', () => {
    const p = programById('p6x2')!;
    const baseWork = resolveProgram(p, 182, 0).segments.find((g) => g.kind === 'work')!;
    expect(baseWork.rpm).toBe(56);
    const trimmedDown = resolveProgram(p, 182, -12).segments.find((g) => g.kind === 'work')!;
    expect(Number.isInteger(trimmedDown.rpm)).toBe(true);
    expect(trimmedDown.rpm).toBe(55);
    const scaled = resolveProgram(p, 165, 0);
    const scaledWork = scaled.segments.find((g) => g.kind === 'work')!;
    expect(Number.isInteger(scaledWork.rpm)).toBe(true);
    expect(scaledWork.rpm).toBe(54);
    expect(scaled.segments.find((g) => g.kind === 'rest')!.rpm!).toBeGreaterThanOrEqual(36);

    const direct = resolveProgram(programById('v5x3')!, 210, 0, { v5x3: 57 });
    expect(direct.segments.find((g) => g.kind === 'work')!.rpm).toBe(57);
  });
  it('direct program target helpers & automatic Z5 progression evaluator', () => {
    const v5x3 = programById('v5x3')!;
    const spin4 = programById('spin-n4x4')!;
    expect(defaultProgramTarget(v5x3)).toBe(55);
    expect(defaultProgramTarget(spin4)).toBe(220);
    expect(defaultProgramTarget(programById('sprint1020')!)).toBeNull();
    expect(effectiveProgramTarget(v5x3, { v5x3: 56 })).toBe(56);
    expect(applyProgramTarget(v5x3, 56).segments.find((g) => g.kind === 'work')!.rpm).toBe(56);
    expect(scaleSpinTargetsForFtp(200)['spin-n4x4']).toBe(240);

    // Mid-ride manual bump -> adopt new target
    expect(evaluateCardioProgression({
      program: v5x3, storedTarget: 55, sessionTarget: 56, elapsedSec: 1800, totalPlannedSec: 1800,
      z5Seconds: 200, maxHr: 165, hrMax: 180, rpe: 7,
    })).toMatchObject({ kind: 'adopt', nextTarget: 56, defaultApply: true });

    // Under-cooked Z5 (like 5x3 @ RPE 6, peak 162, 20s Z5) -> auto-bump +1 RPM
    expect(evaluateCardioProgression({
      program: v5x3, storedTarget: 55, sessionTarget: 55, elapsedSec: 1800, totalPlannedSec: 1800,
      z5Seconds: 20, maxHr: 162, hrMax: 180, rpe: 6,
    })).toMatchObject({ kind: 'bump', nextTarget: 56, defaultApply: true });

    // Dialed-in Z5 (like Spin 4x4 @ RPE 8, peak 169, 4:34 Z5) -> hold
    expect(evaluateCardioProgression({
      program: spin4, storedTarget: 220, sessionTarget: 220, elapsedSec: 1720, totalPlannedSec: 1980,
      z5Seconds: 274, maxHr: 169, hrMax: 180, rpe: 8,
    })).toMatchObject({ kind: 'hold', nextTarget: 220, defaultApply: false });

    // Redlined RPE 10 -> optional ease (not auto-applied)
    expect(evaluateCardioProgression({
      program: spin4, storedTarget: 225, sessionTarget: 225, elapsedSec: 1980, totalPlannedSec: 1980,
      z5Seconds: 420, maxHr: 176, hrMax: 180, rpe: 10,
    })).toMatchObject({ kind: 'ease', nextTarget: 220, defaultApply: false });

    // Aborted early (<50%) -> no progression
    expect(evaluateCardioProgression({
      program: v5x3, storedTarget: 55, sessionTarget: 55, elapsedSec: 500, totalPlannedSec: 1800,
      z5Seconds: 0, maxHr: 140, hrMax: 180, rpe: 5,
    })).toBeNull();
  });

  it('formatHudTrimLabel reflects mid-workout AirBike & Spin ERG bumps even when Rep 1 is frozen', () => {
    const n4x4 = programById('n4x4')!;
    expect(formatHudTrimLabel(n4x4, 54, 54)).toBe('WORK 54 RPM · 218 W ▾');

    // Mid-workout Rest 1 (index 2): Rep 1 stays 54 RPM while Rep 2+ become 55 RPM (228 W).
    const bumped = applyProgramTarget(n4x4, 55, 2);
    expect(bumped.segments[1].rpm).toBe(54);
    expect(bumped.segments[3].rpm).toBe(55);
    expect(targetWatts(bumped.segments[3])).toBe(228);
    expect(formatHudTrimLabel(bumped, 55, 54)).toBe('WORK 55 RPM · 228 W (+1 RPM) ▾');

    // Multi-step up & down, plus cooldown (fromIndex at last segment).
    const bumped2 = applyProgramTarget(bumped, 56, 2);
    expect(formatHudTrimLabel(bumped2, 56, 54)).toBe('WORK 56 RPM · 240 W (+2 RPM) ▾');
    const trimmedDown = applyProgramTarget(n4x4, 53, 2);
    expect(formatHudTrimLabel(trimmedDown, 53, 54)).toBe('WORK 53 RPM · 207 W (−1 RPM) ▾');
    const atCooldown = applyProgramTarget(n4x4, 55, n4x4.segments.length - 1);
    expect(formatHudTrimLabel(atCooldown, 55, 54)).toBe('WORK 55 RPM · 228 W (+1 RPM) ▾');

    // Spin ERG mid-workout rest bump keeps Rep 1 frozen at 220 W while trim label shows 225 W.
    const spin = programById('spin-n4x4')!;
    const spinBumped = applyProgramTarget(spin, 225, 2);
    expect(spinBumped.segments[1].watts).toBe(220);
    expect(spinBumped.segments[3].watts).toBe(225);
    expect(formatHudTrimLabel(spinBumped, 225, 220)).toBe('WORK 225 W · ERG (+5 W) ▾');
  });

  it('canAdjustProgramReps & formatHudRepLabel cover interval vs steady/free programs', () => {
    for (const id of ['n4x4', 'v5x3', 'b6030', 'sprint1020', 'spin-n4x4', 'tread-galloway-1-1-20', 'tread-n4x4']) {
      expect(canAdjustProgramReps(programById(id)!)).toBe(true);
    }
    for (const id of ['z2', 'spin-z2', 'free', 'tread-free', 'tread-incline-z2']) {
      expect(canAdjustProgramReps(programById(id)!)).toBe(false);
    }
    expect(formatHudRepLabel(5, 5)).toEqual({ main: '5 REPS', delta: '', text: '5 REPS' });
    expect(formatHudRepLabel(6, 5)).toEqual({ main: '6 REPS', delta: '+1 REP', text: '6 REPS · +1 REP' });
    expect(formatHudRepLabel(4, 5)).toEqual({ main: '4 REPS', delta: '−1 REP', text: '4 REPS · −1 REP' });
  });

  it('adjustProgramReps handles Z5 repeats, Galloway, Billat 60/30, and rounds cleanly', () => {
    // 1) AirBike Classic VO2 5x3 (repeats shape)
    const v5x3 = programById('v5x3')!;
    const add1 = adjustProgramReps(v5x3, 1, { activeIndex: -1, intoSec: 0, ready: true, defaultReps: 5 });
    expect(add1.changed).toBe(true);
    expect(add1.reps).toBe(6);
    expect(add1.program.segments).toHaveLength(13);
    expect(add1.program.segments[12].kind).toBe('cooldown');
    expect(add1.program.segments[11].tag).toBe('REP 6/6');

    const backTo5 = adjustProgramReps(add1.program, -1, { activeIndex: -1, intoSec: 0, ready: true, defaultReps: 5 });
    expect(backTo5.changed).toBe(true);
    expect(backTo5.reps).toBe(5);
    expect(backTo5.program.segments).toHaveLength(11);

    // Mid-workout Rest 2 (index 4: WU, W1, R1, W2, R2) -> floor is 2, cannot drop below 2
    let trimmed = v5x3;
    for (let i = 0; i < 5; i++) {
      trimmed = adjustProgramReps(trimmed, -1, { activeIndex: 4, intoSec: 30, ready: false, defaultReps: 5 }).program;
    }
    expect(countWorkReps(trimmed)).toBe(2);
    expect(repBounds(trimmed, 5, 4, false).minReps).toBe(2);
    expect(adjustProgramReps(trimmed, -1, { activeIndex: 4, intoSec: 30, ready: false, defaultReps: 5 }).changed).toBe(false);

    // Inside Cool-down (index 10) -> +1 converts Cool-down into EASY SPIN (>= intoSec + 5) + Rep 6 + Cool-down
    const fromCd = adjustProgramReps(v5x3, 1, { activeIndex: 10, intoSec: 42, ready: false, defaultReps: 5 });
    expect(fromCd.changed).toBe(true);
    expect(fromCd.reps).toBe(6);
    expect(fromCd.program.segments[10].kind).toBe('rest');
    expect(fromCd.program.segments[10].seconds).toBe(120);
    expect(fromCd.program.segments[11]).toMatchObject({ kind: 'work', tag: 'REP 6/6' });
    expect(fromCd.program.segments[12].kind).toBe('cooldown');

    // 2) Treadmill Galloway 1:1 (20m) (work + rest before cooldown)
    const gal = programById('tread-galloway-1-1-20')!;
    const bumpedGal = {
      ...gal,
      segments: gal.segments.map((g, i) => (i >= 1 && g.kind === 'work' ? { ...g, mph: 5.8, incline: 1.5 } : g)),
    };
    const galPlus = adjustProgramReps(bumpedGal, 1, { activeIndex: 2, intoSec: 15, ready: false, defaultReps: 8 });
    expect(galPlus.changed).toBe(true);
    expect(galPlus.reps).toBe(9);
    const lenG = galPlus.program.segments.length;
    expect(galPlus.program.segments[lenG - 1].kind).toBe('cooldown');
    expect(galPlus.program.segments[lenG - 2]).toMatchObject({ kind: 'rest', tag: 'REP 9/9' });
    expect(galPlus.program.segments[lenG - 3]).toMatchObject({ kind: 'work', mph: 5.8, incline: 1.5, tag: 'REP 9/9' });
    const galMinus = adjustProgramReps(galPlus.program, -1, { activeIndex: 2, intoSec: 15, ready: false, defaultReps: 8 });
    expect(galMinus.reps).toBe(8);
    expect(galMinus.program.segments[galMinus.program.segments.length - 1].kind).toBe('cooldown');

    const galCd = adjustProgramReps(gal, 1, { activeIndex: gal.segments.length - 1, intoSec: 20, ready: false, defaultReps: 8 });
    expect(galCd.reps).toBe(9);
    expect(galCd.program.segments[gal.segments.length - 1].kind).toBe('rest');
    expect(galCd.program.segments[galCd.program.segments.length - 1].kind).toBe('cooldown');

    // 3) Billat 60/30 -> adds/removes Set 2 float+work before cooldown
    const b60 = programById('b6030')!;
    const b60Plus = adjustProgramReps(b60, 1, { activeIndex: -1, intoSec: 0, ready: true, defaultReps: 16 });
    expect(b60Plus.reps).toBe(17);
    expect(b60Plus.program.segments[b60Plus.program.segments.length - 1].kind).toBe('cooldown');
    expect(b60Plus.program.segments[b60Plus.program.segments.length - 2].tag).toBe('SET 2/2 - REP 9/9');
    expect(b60Plus.program.segments[b60Plus.program.segments.length - 3].kind).toBe('float');
    const b60Minus = adjustProgramReps(b60Plus.program, -1, { activeIndex: -1, intoSec: 0, ready: true, defaultReps: 16 });
    expect(b60Minus.reps).toBe(16);

    // 4) Sprint 10/20 (no trailing cooldown)
    const sp = programById('sprint1020')!;
    const spPlus = adjustProgramReps(sp, 1, { activeIndex: -1, intoSec: 0, ready: true, defaultReps: 8 });
    expect(spPlus.reps).toBe(9);
    expect(spPlus.program.segments[spPlus.program.segments.length - 2]).toMatchObject({ kind: 'work', allOut: true, tag: 'ROUND 9/9' });
    expect(spPlus.program.segments[spPlus.program.segments.length - 1]).toMatchObject({ kind: 'rest', tag: 'ROUND 9/9' });
    const spMinus = adjustProgramReps(spPlus.program, -1, { activeIndex: -1, intoSec: 0, ready: true, defaultReps: 8 });
    expect(spMinus.reps).toBe(8);
  });
});

describe('timeline + engine', () => {
  const segs = programById('n4x4')!.segments;
  it('locates segments and the next transition', () => {
    const a = locate(segs, 0);
    expect(a.index).toBe(0);
    expect(a.remaining).toBe(300);
    const b = locate(segs, 300);
    expect(b.seg!.kind).toBe('work');
    expect(b.into).toBe(0);
    expect(b.next!.kind).toBe('rest');
    expect(locate(segs, 33 * 60).complete).toBe(true);
  });
  it('excludes paused time', () => {
    const e = new WorkoutEngine(programById('n4x4')!);
    e.start(1000);
    expect(e.elapsed(11000)).toBe(10);
    e.pause(11000);
    expect(e.elapsed(500000)).toBe(10);
    e.resume(500000);
    expect(e.elapsed(505000)).toBe(15);
    e.finish(505000);
    expect(e.state).toBe('finished');
    expect(e.elapsed(900000)).toBe(15);
  });
  it('hydrates paused elapsed time for crash resume', () => {
    const e = new WorkoutEngine(programById('n4x4')!);
    e.hydratePaused(420);
    expect(e.state).toBe('paused');
    expect(e.elapsed(999_999)).toBe(420);
    e.resume(10_000);
    expect(e.state).toBe('running');
    expect(e.elapsed(25_000)).toBe(435);
  });
});

describe('pacer (metronome)', () => {
  const p = programById('n4x4')!;
  const cfg = (o: Partial<PacerConfig> = {}): PacerConfig => ({ mode: 'transitions', lead: 3, tail: 10, autoMute: false, ...o });
  const at = (t: number, c: PacerConfig, enabled = true, locked = false) => pacerDecision(p, locate(p.segments, t), c, enabled, locked);

  it('is silent when disabled', () => {
    expect(at(297, cfg(), false).play).toBe(false);
    expect(at(297, cfg({ mode: 'whole' }), false).play).toBe(false);
  });
  it('transitions mode: 3 s lead-in before work at UPCOMING tempo, then 10 s after', () => {
    expect(at(100, cfg()).play).toBe(false); // mid warm-up
    expect(at(296, cfg()).play).toBe(false); // 4 s out
    const lead = at(297, cfg()); // 3 s out before work
    expect(lead.play).toBe(true);
    expect(lead.bpm).toBe(108); // 2 x 54, tempo of the work block that is coming
    expect(at(300, cfg()).bpm).toBe(108);
    expect(at(309.9, cfg()).play).toBe(true);
    expect(at(310.1, cfg()).play).toBe(false);
  });
  it('never plays rest/float/cooldown metronome during an effort interval — only 10 s intro on rest', () => {
    // End of work rep 1 (t=300..540) heading into EASY SPIN (40 RPM)
    expect(at(537, cfg()).play).toBe(false); // 3 s before rest: SILENT during work!
    expect(at(539.5, cfg()).play).toBe(false);
    // Whole mode keeps work tempo right up to 0:00 (never drops early to rest tempo)
    expect(at(538, cfg({ mode: 'whole' })).bpm).toBe(108);
    // Once rest actually starts (t=540), play 10 s intro metronome at rest tempo (80 BPM)
    expect(at(540, cfg())).toMatchObject({ play: true, bpm: 80 });
    expect(at(549.9, cfg())).toMatchObject({ play: true, bpm: 80 });
    expect(at(550.1, cfg()).play).toBe(false);
    // Billat 60/30: work -> float has NO lead-in during work, 10 s intro on float, 3 s lead-in before next work
    const b = programById('b6030')!;
    const bAt = (t: number) => pacerDecision(b, locate(b.segments, t), cfg(), true, false);
    expect(bAt(358).play).toBe(false); // 2 s left in WORK Rep 1 -> silent
    expect(bAt(360)).toMatchObject({ play: true, bpm: 80 }); // FLOAT starts -> 10 s intro @ 40 RPM
    expect(bAt(370.1).play).toBe(false); // past 10 s intro
    expect(bAt(386).play).toBe(false); // 4 s left in FLOAT
    expect(bAt(387)).toMatchObject({ play: true, bpm: 112 }); // 3 s left in FLOAT -> lead-in @ 56 RPM
  });
  it('does not fire for the start of the workout or the end', () => {
    expect(at(0, cfg()).play).toBe(false);
    expect(at(5, cfg()).play).toBe(false);
    expect(at(33 * 60 - 2, cfg()).play).toBe(false);
  });
  it('auto-mute stops the tail once locked in, but never the lead-in', () => {
    expect(at(305, cfg({ autoMute: true }), true, true).play).toBe(false);
    expect(at(305, cfg({ autoMute: true }), true, false).play).toBe(true);
    expect(at(298, cfg({ autoMute: true }), true, true).play).toBe(true);
  });
  it('whole mode plays continuously and switches tempo in the ramp-up lead window', () => {
    expect(at(100, cfg({ mode: 'whole' })).bpm).toBe(88); // warm-up 44 RPM
    expect(at(298, cfg({ mode: 'whole' })).bpm).toBe(108);
  });
  it('free ride only plays in whole mode', () => {
    const f = programById('free')!;
    const loc = locate(f.segments, 60);
    expect(pacerDecision(f, loc, cfg(), true, false).play).toBe(false);
    expect(pacerDecision(f, loc, cfg({ mode: 'whole' }), true, false).bpm).toBe(90);
  });
  it('no tempo for full-rest segments, but still leads into Set 2 work', () => {
    const b = programById('b6030')!;
    const idx = b.segments.findIndex((g) => g.label === 'SET REST');
    const start = b.segments.slice(0, idx).reduce((a, g) => a + g.seconds, 0);
    const dur = b.segments[idx].seconds;
    expect(pacerDecision(b, locate(b.segments, start + 2), cfg(), true, false).play).toBe(false);
    expect(pacerDecision(b, locate(b.segments, start + dur - 2), cfg(), true, false)).toMatchObject({ play: true, bpm: 112 });
  });
});

describe('ramp-up transitions, cues & dual-target gauge', () => {
  const b = programById('b6030')!;
  const warm = b.segments[0];
  const work = b.segments[1];
  const float = b.segments[2];
  const setRest = b.segments.find((g) => g.label === 'SET REST')!;
  const cool = b.segments[b.segments.length - 1];

  it('identifies ramp-up transitions only when moving into higher intensity', () => {
    expect(isRampUpTransition(warm, work)).toBe(true);
    expect(isRampUpTransition(float, work)).toBe(true);
    expect(isRampUpTransition(setRest, work)).toBe(true);
    expect(isRampUpTransition(work, float)).toBe(false);
    expect(isRampUpTransition(work, setRest)).toBe(false);
    expect(isRampUpTransition(work, cool)).toBe(false);
    expect(isRampUpTransition(cool, null)).toBe(false);
  });

  it('blocks all slow-down / TOO HOT warnings during the 5 s ramp-up countdown', () => {
    // Mid-float normal cue complains when ramping up to 52 RPM
    expect(cueFor(float, 52, 10)).toMatchObject({ level: 'bad' });
    expect(cueFor(float, 52, 10).text).toContain('TOO HOT');
    // During 5 s ramp-up transition, ramping from 40 -> 56 (or even surging to 60) NEVER complains
    expect(rampCueFor(float, work, 40)).toMatchObject({ level: 'ok', text: 'RAMP → 56 RPM', chirp: false });
    expect(rampCueFor(float, work, 50)).toMatchObject({ level: 'ok', text: 'RAMPING → 56 RPM', chirp: false });
    expect(rampCueFor(float, work, 56)).toMatchObject({ level: 'ok', text: 'ON WORK TARGET', chirp: false });
    expect(rampCueFor(float, work, 62)).toMatchObject({ level: 'ok', text: 'ON WORK TARGET', chirp: false });
    // Spin ERG ramp-up also never complains
    const spinWork = programById('spin-n4x4')!.segments[1];
    const spinRest = programById('spin-n4x4')!.segments[2];
    expect(rampWattsCueFor(spinRest, spinWork, 175, 85)).toMatchObject({ level: 'ok', text: 'RAMPING → 220 W', chirp: false });
    expect(rampWattsCueFor(spinRest, spinWork, 250, 88)).toMatchObject({ level: 'ok', text: 'ON WORK TARGET', chirp: false });
  });

  it('switches gauge to dual-target low/high endpoints only on ramp-up transitions', () => {
    const ramp = computeGaugeModel(float, work, 48, 0, true);
    expect(ramp.off).toBe(false);
    expect(ramp.ramp).toBe(true);
    expect(ramp.loLabel).toBe('40');
    expect(ramp.hiLabel).toBe('56');
    expect(ramp.loMarkPct!).toBeGreaterThan(5);
    expect(ramp.loMarkPct!).toBeLessThan(35);
    expect(ramp.hiMarkPct!).toBeGreaterThan(65);
    expect(ramp.hiMarkPct!).toBeLessThan(95);
    expect(ramp.needlePct).toBeGreaterThan(ramp.loMarkPct!);
    expect(ramp.needlePct).toBeLessThan(ramp.hiMarkPct!);

    // Full rest -> work still activates the ramp gauge with REST -> 56
    const fromFullRest = computeGaugeModel(setRest, work, 45, 0, true);
    expect(fromFullRest.off).toBe(false);
    expect(fromFullRest.ramp).toBe(true);
    expect(fromFullRest.loLabel).toBe('REST');
    expect(fromFullRest.hiLabel).toBe('56');

    // Leaving work -> float NEVER activates dual-target ramp mode even if flag is passed
    const leavingWork = computeGaugeModel(work, float, 56, 0, true);
    expect(leavingWork.ramp).toBe(false);
    expect(leavingWork.needlePct).toBeCloseTo(50, 3);
  });
});

describe('cadence cues', () => {
  const work = programById('n4x4')!.segments[1];
  const float = programById('b6030')!.segments[2];
  it('on target / hot / low', () => {
    expect(cueFor(work, 54, 30).level).toBe('ok');
    expect(cueFor(work, 55.4, 30).level).toBe('ok');
    const hot = cueFor(work, 58, 5);
    expect(hot.level).toBe('bad');
    expect(hot.chirp).toBe(true);
    expect(hot.text).toContain('TOO HOT');
    expect(cueFor(work, 58, 60).chirp).toBe(false); // only the first 15 s
    expect(cueFor(work, 48, 30).level).toBe('warn');
  });
  it('float floor protects the moving fan', () => {
    expect(float.kind).toBe('float');
    expect(cueFor(float, 30, 5).text).toContain('KEEP FAN SPINNING');
    expect(cueFor(float, 40, 5).level).toBe('ok');
  });
  it('all-out blocks only demand a minimum', () => {
    const t = programById('tabata')!.segments[0];
    expect(cueFor(t, 90, 3).level).toBe('ok');
    expect(cueFor(t, 50, 3).level).toBe('warn');
  });
});

describe('TCX', () => {
  it('exports mechanical kJ as calories and schema-ordered trackpoints', () => {
    const xml = buildTcx(
      { startEpochMs: Date.UTC(2026, 10, 14, 20, 0, 0), seconds: 2, kj: 56.7, samples: [
        { t: 0, w: 100, cad: 40, hr: 90, dist: 0 }, { t: 1, w: 227.6, cad: 54.5, hr: 0, dist: 4.2 } ] },
      'AirBike Z5 <test>',
    );
    expect(xml).toContain('<Calories>57</Calories>');
    expect(xml).toContain('<ns3:Watts>228</ns3:Watts>');
    expect(xml).toContain('&lt;test&gt;');
    expect(xml.match(/<Trackpoint>/g)!.length).toBe(2);
    expect(xml.match(/<HeartRateBpm>/g)!.length).toBe(1); // hr=0 omitted
    expect(xml.indexOf('<DistanceMeters>4.2')).toBeLessThan(xml.indexOf('<Cadence>55'));
  });
});

describe('HR gate', () => {
  const gate = { minSec: 180, maxSec: 300 };
  const base = { gate, nominal: 180, hrLimit: 130, mode: 'gated' as const };
  it('never opens before the floor, even with a fully recovered HR', () => {
    expect(gateOpen({ ...base, into: 120, hr: 100 })).toBe(false);
  });
  it('opens at the floor when HR is recovered, waits while it is not, and always opens at the ceiling', () => {
    expect(gateOpen({ ...base, into: 180, hr: 129 })).toBe(true);
    expect(gateOpen({ ...base, into: 200, hr: 150 })).toBe(false);
    expect(gateOpen({ ...base, into: 299, hr: 160 })).toBe(false);
    expect(gateOpen({ ...base, into: 300, hr: 160 })).toBe(true);
  });
  it('is a plain timer without HR or in timed mode', () => {
    expect(gateOpen({ ...base, into: 179, hr: null })).toBe(false);
    expect(gateOpen({ ...base, into: 180, hr: null })).toBe(true);
    expect(gateOpen({ ...base, into: 180, hr: 170, mode: 'timed' })).toBe(true);
  });
});

describe('engine with gated recoveries', () => {
  const ctx = (hr: number | null, over: object = {}) => ({ hr, hrLimit: 130, mode: 'gated' as const, lead: 5, ...over });
  const REST1_START = 300 + 240; // warm-up + first 4:00 work rep (Norwegian 4x4)
  it('holds the rest open until HR recovers, then gives a 5 s get-ready and shifts the timeline', () => {
    const e = new WorkoutEngine(programById('n4x4')!);
    e.start(0);
    // inside the rest, after the nominal 3:00, HR still high: stays open
    const t1 = (REST1_START + 190) * 1000;
    expect(e.checkGate(t1, ctx(160))).toBeNull();
    expect(e.locate(t1).seg!.kind).toBe('rest');
    expect(e.waitingOnGate(t1)).toBe(true);
    // HR recovered 40 s after the floor
    const tOpen = (REST1_START + 220) * 1000;
    expect(e.checkGate(tOpen, ctx(125))).toBe(2);
    expect(e.waitingOnGate(tOpen)).toBe(false);
    expect(e.locate(tOpen).remaining).toBeCloseTo(5, 5);
    expect(e.locate(tOpen + 5000).seg!.kind).toBe('work');
    expect(e.locate(tOpen + 5000).into).toBeCloseTo(0, 5);
  });
  it('ceiling releases a stubborn HR, timed mode behaves like the old timer', () => {
    const e = new WorkoutEngine(programById('v5x3')!);
    e.start(0);
    const restStart = 300 + 180;
    expect(e.checkGate((restStart + 239) * 1000, ctx(170))).toBeNull();
    expect(e.checkGate((restStart + 240) * 1000, ctx(170))).toBe(2);
    const t = new WorkoutEngine(programById('v5x3')!);
    t.start(0);
    expect(t.checkGate((restStart + 119) * 1000, ctx(100, { mode: 'timed' }))).toBeNull();
    expect(t.checkGate((restStart + 120) * 1000, ctx(170, { mode: 'timed' }))).toBe(2);
  });
  it('skip ends the current block immediately and tracks nominal time left', () => {
    const e = new WorkoutEngine(programById('n4x4')!);
    e.start(0);
    expect(e.skip(60_000)).toBe(true);
    expect(e.locate(60_000).seg!.kind).toBe('work');
    expect(e.remainingNominal(60_000)).toBe(33 * 60 - 300);
  });
  it('an open gate counts only its nominal rest in the time left', () => {
    const e = new WorkoutEngine(programById('n4x4')!);
    e.start(0);
    const t = (REST1_START + 100) * 1000;
    expect(e.remainingNominal(t)).toBe(33 * 60 - (REST1_START + 100));
    expect(e.remainingNominal((REST1_START + 250) * 1000)).toBe(33 * 60 - (REST1_START + 180));
  });
  it('timed recovery keeps exact protocol duration without +5s lead overhang', () => {
    const e = new WorkoutEngine(programById('v5x3')!);
    e.setRecoveryMode('timed');
    e.start(0);
    const restStart = 300 + 180;
    expect(e.waitingOnGate((restStart + 115) * 1000)).toBe(false);
    expect(e.locate((restStart + 115) * 1000).remaining).toBeCloseTo(5, 5);
    expect(e.locate((restStart + 120) * 1000).seg!.kind).toBe('work');
    expect(e.locate((restStart + 120) * 1000).into).toBeCloseTo(0, 5);
  });
  it('gated mode tracks debounce before minSec so early HR recovery finishes right on minSec without flashing', () => {
    const e = new WorkoutEngine(programById('v5x3')!);
    e.start(0);
    const restStart = 300 + 180; // Rest 1 minSec = 120s, lead = 5s
    // HR hits <= 130 at 1:40 (into=100s), held steady past 1:55 (into=115s)
    expect(e.checkGate((restStart + 100) * 1000, ctx(128, { debounceMs: 2500 }))).toBeNull();
    expect(e.checkGate((restStart + 103) * 1000, ctx(128, { debounceMs: 2500 }))).toBeNull();
    // At minSec - lead (115s), gate pre-releases at exact minSec (120s) for one clean 5s countdown
    expect(e.checkGate((restStart + 115) * 1000, ctx(128, { debounceMs: 2500 }))).toBe(2);
    expect(e.waitingOnGate((restStart + 115) * 1000)).toBe(false);
    expect(e.locate((restStart + 115) * 1000).remaining).toBeCloseTo(5, 5);
    expect(e.locate((restStart + 120) * 1000).seg!.kind).toBe('work');
    expect(e.locate((restStart + 120) * 1000).into).toBeCloseTo(0, 5);

    // Late pre-floor recovery (into=118s) preserves 2s of debounce across minSec=120s
    const e2 = new WorkoutEngine(programById('v5x3')!);
    e2.start(0);
    expect(e2.checkGate((restStart + 118) * 1000, ctx(129, { debounceMs: 2500 }))).toBeNull();
    expect(e2.checkGate((restStart + 120) * 1000, ctx(129, { debounceMs: 2500 }))).toBeNull();
    expect(e2.checkGate((restStart + 120.5) * 1000, ctx(129, { debounceMs: 2500 }))).toBe(2);
    expect(e2.exportReleased()[2]).toBeCloseTo(125.5, 5);
  });
});

describe('Wave 2 engine hydration, gate debounce & Emitter isolation', () => {
  it('debounces HR gate recovery across 2500ms and resets if HR spikes back up', () => {
    const prog: ConstructorParameters<typeof WorkoutEngine>[0] = {
      id: 'test-gated',
      name: 'Test Gated',
      intervalsName: 'Test Gated',
      blurb: 'test',
      group: 'z5',
      zone: 'Z5',
      segments: [
        { kind: 'work', label: 'WORK', seconds: 60, rpm: 60 },
        { kind: 'rest', label: 'REST', seconds: 60, rpm: null, gate: { minSec: 60, maxSec: 180 } },
        { kind: 'work', label: 'WORK', seconds: 60, rpm: 60 },
      ],
    };
    const e = new WorkoutEngine(prog);
    e.start(0);
    // Enter gated window at 130s (70s into rest; minSec=60, maxSec=180)
    expect(e.checkGate(130_000, { hr: 115, hrLimit: 120, mode: 'gated', lead: 5, debounceMs: 2500 })).toBeNull();
    expect(e.checkGate(131_000, { hr: 115, hrLimit: 120, mode: 'gated', lead: 5, debounceMs: 2500 })).toBeNull();
    // Spike above hrLimit resets debounce window
    expect(e.checkGate(131_500, { hr: 128, hrLimit: 120, mode: 'gated', lead: 5, debounceMs: 2500 })).toBeNull();
    expect(e.checkGate(132_000, { hr: 115, hrLimit: 120, mode: 'gated', lead: 5, debounceMs: 2500 })).toBeNull();
    expect(e.checkGate(134_000, { hr: 115, hrLimit: 120, mode: 'gated', lead: 5, debounceMs: 2500 })).toBeNull();
    // Full 2500ms sustained below hrLimit releases gate
    expect(e.checkGate(134_500, { hr: 115, hrLimit: 120, mode: 'gated', lead: 5, debounceMs: 2500 })).toBe(1);
    const released = e.exportReleased();
    expect(released[1]).toBeCloseTo(79.5, 5);

    const resumed = new WorkoutEngine(prog);
    resumed.hydratePaused(140, released);
    expect(resumed.state).toBe('paused');
    expect(resumed.elapsed(999_000)).toBe(140);
    expect(resumed.exportReleased()).toEqual(released);
  });

  it('isolates failing listeners inside Emitter.emit', () => {
    const em = new Emitter<number>();
    const seen: number[] = [];
    const origErr = console.error;
    console.error = () => {};
    try {
      em.on(() => { throw new Error('boom'); });
      em.on((v) => { seen.push(v); });
      expect(() => em.emit(42)).not.toThrow();
      expect(seen).toEqual([42]);
    } finally {
      console.error = origErr;
    }
  });
});

describe('HR cues', () => {
  const work = programById('n4x4')!.segments.find((g) => g.kind === 'work')!;
  const rest = programById('n4x4')!.segments.find((g) => g.kind === 'rest')!;
  it('warns when HR runs past the work ceiling', () => {
    expect(hrCue(work, 150, 180, null)).toBeNull();
    expect(hrCue(work, 174, 180, null)?.level).toBe('bad');
  });
  it('shows recovery progress on a gated rest', () => {
    expect(hrCue(rest, 150, 180, 130)).toMatchObject({ level: 'warn' });
    expect(hrCue(rest, 128, 180, 130)).toMatchObject({ level: 'ok' });
    expect(hrCue(rest, 0, 180, 130)).toBeNull();
  });
});

describe('program library (order / hide)', () => {
  const ids = (a: { visible: { id: string }[] }) => a.visible.map((p) => p.id);
  it('defaults: preferred first, weak programs hidden, Free Ride is not part of the list', () => {
    const a = arrange(PROGRAMS, [], null);
    expect(ids(a)).toEqual(['n4x4', 'v5x3', 'b6030', 'sprint1020']);
    expect(a.hidden.map((p) => p.id).sort()).toEqual(['p6x2', 'tabata', 'z2']);
  });
  it('moves, pins and hides without losing anything', () => {
    let a = arrange(PROGRAMS, [], null);
    const order = moveProgram(a, 'sprint1020', 'top');
    a = arrange(PROGRAMS, order, a.hidden.map((p) => p.id));
    expect(ids(a)[0]).toBe('sprint1020');
    const down = moveProgram(a, 'sprint1020', 'down');
    expect(ids(arrange(PROGRAMS, down, a.hidden.map((p) => p.id))).slice(0, 2)).toEqual(['n4x4', 'sprint1020']);
    const hid = toggleHidden(a, 'b6030', true);
    expect(ids(arrange(PROGRAMS, order, hid))).not.toContain('b6030');
    expect(arrange(PROGRAMS, order, hid).hidden.map((p) => p.id)).toContain('b6030');
  });
  it('restoring puts the program at the bottom of the visible list', () => {
    const a = arrange(PROGRAMS, [], null);
    const hidden = toggleHidden(a, 'tabata', false);
    const order = restoreOrder(a, 'tabata');
    const b = arrange(PROGRAMS, order, hidden);
    expect(ids(b)[ids(b).length - 1]).toBe('tabata');
    expect(b.hidden.map((p) => p.id).sort()).toEqual(['p6x2', 'z2']);
  });
});

describe('rep stats', () => {
  it('reports per-rep power / peak HR and the real recovery length', () => {
    const segs = [
      { kind: 'work' as const, label: 'WORK', seconds: 4, rpm: 54 },
      { kind: 'rest' as const, label: 'EASY', seconds: 5, rpm: 40 },
      { kind: 'work' as const, label: 'WORK', seconds: 4, rpm: 54 },
    ];
    const hr = [150, 160, 170, 172, 160, 150, 140, 132, 126, 168, 170, 171, 171];
    const samples = hr.map((h, t) => ({ t, w: t < 4 ? 200 : t < 9 ? 90 : 210, cad: 50, hr: h, dist: 0, kcal: 0, tr: 0 }));
    const r = repStats(segs, samples);
    expect(r.map((x) => [x.kind, x.n, x.sec])).toEqual([['work', 1, 4], ['rest', 1, 5], ['work', 2, 4]]);
    expect(Math.round(r[0].avgW)).toBe(200);
    expect(r[0].hrPeak).toBe(172);
    expect(r[1].hrEnd).toBeLessThan(r[1].hrStart);
    expect(repNote(r)).toContain('Reps 200W@172 · 210W@171');
    expect(repNote(r)).toContain('Recoveries 0:05');
  });
});

describe('Spin Bike ERG programs & cues', () => {
  it('defines Z2 and Z5 Spin ERG programs matching the calibrated primer targets', () => {
    expect(SPIN_PROGRAMS.every((p) => p.equipment === 'spin')).toBe(true);
    expect(new Set(SPIN_PROGRAMS.map((p) => p.id)).size).toBe(SPIN_PROGRAMS.length);
    const z2 = programById('spin-z2')!;
    expect(totalSeconds(z2)).toBe(45 * 60);
    expect(targetWatts(z2.segments.find((g) => g.kind === 'steady')!)).toBe(129);
    const n4 = programById('spin-n4x4')!;
    expect(totalSeconds(n4)).toBe(33 * 60);
    expect(targetWatts(n4.segments.find((g) => g.kind === 'work')!)).toBe(220);
    const scaled = resolveProgram(n4, 200, -10);
    expect(targetWatts(scaled.segments.find((g) => g.kind === 'work')!)).toBe(Math.round(220 * (200 / 182)) - 10);
  });

  it('wattsCueFor tracks ERG target corridor, low cadence risk, and overshoot', () => {
    const seg = { kind: 'work' as const, label: 'WORK', seconds: 240, rpm: 85, watts: 220 };
    expect(wattsCueFor(seg, 220, 85, 30)).toMatchObject({ level: 'ok', text: 'ERG ON TARGET' });
    expect(wattsCueFor(seg, 180, 50, 30)).toMatchObject({ level: 'warn' });
    expect(wattsCueFor(seg, 260, 90, 5)).toMatchObject({ level: 'bad', chirp: true });
    expect(wattsCueFor(seg, 0, 2, 10)).toMatchObject({ level: 'warn', text: 'START PEDALING' });
  });
});

describe('summarizeProgramPhases (Targets & Setpoints sheet)', () => {
  it('condenses AirBike Billat 60/30 into chronological phase setpoints, keeping Full rest read-only', () => {
    const base = programById('b6030')!;
    expect(base.name).toBe('Billat 60/30');
    expect(programById('spin-b6030')!.name).toBe('Billat 60/30 (ERG)');
    const fixed = summarizeProgramPhases(base, { hrGated: false });
    expect(fixed.map((r) => [r.label, r.durationText, r.targetText, r.editable, r.primary, r.canEditDuration])).toEqual([
      ['WARM-UP', '5:00', '44 RPM · 127 W', true, false, true],
      ['WORK', '16 × 1:00', '56 RPM · 240 W', true, true, false],
      ['FLOAT', '14 × 0:30', '40 RPM · 99 W', true, false, false],
      ['SET REST', '3:00', 'Full rest', false, false, false],
      ['COOL-DOWN', '2:00', '40 RPM · 99 W', true, false, true],
    ]);

    const gatedAdjusted = summarizeProgramPhases(applyProgramTarget(base, 54), { hrGated: true });
    expect(gatedAdjusted.find((r) => r.label === 'WORK')?.targetText).toBe('54 RPM · 218 W');
    expect(gatedAdjusted.find((r) => r.label === 'SET REST')?.durationText).toBe('3:00–5:00');
  });

  it('summarizes Spin Bike ERG protocols with watts, cadence, and editable non-work phases', () => {
    const n4 = programById('spin-n4x4')!;
    const rows = summarizeProgramPhases(applyProgramTarget(n4, 230), { hrGated: false });
    expect(rows.map((r) => [r.label, r.durationText, r.targetText, r.editable, r.primary, r.canEditDuration])).toEqual([
      ['WARM-UP', '5:00', '105 W · ~82 RPM', true, false, true],
      ['WORK', '4 × 4:00', '230 W · ~85 RPM', true, true, false],
      ['EASY SPIN', '3 × 3:00', '105 W · ~80 RPM', true, false, false],
      ['COOL-DOWN', '3:00', '95 W · ~78 RPM', true, false, true],
    ]);
  });

  it('keeps HIIT all-out rounds read-only while allowing Easy Spin edits', () => {
    const sprint = programById('sprint1020')!;
    const rows = summarizeProgramPhases(sprint);
    expect(rows.map((r) => [r.label, r.editable, r.primary])).toEqual([
      ['ALL OUT', false, false],
      ['EASY SPIN', true, false],
    ]);
  });

  it('applies, extracts, prunes, reverts, and clamps multi-phase overrides across Treadmill, AirBike, and Spin', () => {
    // Treadmill Galloway 3:1 (25m): speed + grade on all phases + WU/CD duration
    const tread = programById('tread-galloway-3-1-25')!;
    const treadEdited = applyProgramPhaseOverrides(tread, 5.7, {
      warmup: { target: 2.8, incline: 0.5, seconds: 120 },
      work: { incline: 1.5 },
      rest: { target: 3.5, incline: 1.5 },
      cooldown: { target: 2.2, incline: 0.5, seconds: 180 },
    });
    expect(totalSeconds(treadEdited)).toBe(totalSeconds(tread) - 60 + 60);
    expect(treadEdited.segments[0]).toMatchObject({ kind: 'warmup', mph: 2.8, incline: 0.5, seconds: 120 });
    expect(treadEdited.segments[1]).toMatchObject({ kind: 'work', mph: 5.7, incline: 1.5, seconds: 180 });
    expect(treadEdited.segments[2]).toMatchObject({ kind: 'rest', mph: 3.5, incline: 1.5, seconds: 60 });
    expect(treadEdited.segments[treadEdited.segments.length - 1]).toMatchObject({ kind: 'cooldown', mph: 2.2, incline: 0.5, seconds: 180 });

    // Extraction omits primary work target (stored in programTargets) and retains non-default overrides
    const extracted = extractProgramPhaseOverrides(tread, treadEdited);
    expect(extracted).toEqual({
      warmup: { target: 2.8, incline: 0.5, seconds: 120 },
      work: { incline: 1.5 },
      rest: { target: 3.5, incline: 1.5 },
      cooldown: { target: 2.2, incline: 0.5, seconds: 180 },
    });

    // Reverting overrides with resetToBase restores factory values cleanly from fromIndex forward
    const reverted = applyProgramPhaseOverrides(treadEdited, 5.5, {}, 0, { resetToBase: tread });
    expect(extractProgramPhaseOverrides(tread, reverted)).toEqual({});
    expect(reverted.segments[2]).toMatchObject({ mph: 3.3, incline: 1.0 });

    // Active-block guard: never shrink an active warm-up below already-elapsed time + 5s
    const midWarmup = applyProgramPhaseOverrides(tread, 5.5, { warmup: { seconds: 60 } }, 0, {
      activeIndex: 0,
      intoSec: 95,
      resetToBase: tread,
    });
    expect(midWarmup.segments[0].seconds).toBe(100);

    // AirBike Z5 (Norwegian 4x4): warm-up/easy/cool-down RPM + WU/CD duration
    const air = programById('n4x4')!;
    const airEdited = applyProgramPhaseOverrides(air, 58, {
      warmup: { target: 42, seconds: 180 },
      rest: { target: 38 },
      cooldown: { target: 35, seconds: 120 },
    });
    expect(airEdited.segments[0]).toMatchObject({ rpm: 42, seconds: 180 });
    expect(airEdited.segments[1]).toMatchObject({ rpm: 58, seconds: 240 });
    expect(airEdited.segments[2]).toMatchObject({ rpm: 38, seconds: 180 });
    expect(airEdited.segments[airEdited.segments.length - 1]).toMatchObject({ rpm: 35, seconds: 120 });

    // Spin Z5 (Norwegian 4x4 ERG): watts + WU/CD duration
    const spin = programById('spin-n4x4')!;
    const spinEdited = applyProgramPhaseOverrides(spin, 235, {
      warmup: { target: 115, seconds: 240 },
      rest: { target: 115 },
      cooldown: { target: 85, seconds: 150 },
    });
    expect(spinEdited.segments[0]).toMatchObject({ watts: 115, seconds: 240 });
    expect(spinEdited.segments[1]).toMatchObject({ watts: 235, seconds: 240 });
    expect(spinEdited.segments[2]).toMatchObject({ watts: 115, seconds: 180 });
    expect(spinEdited.segments[spinEdited.segments.length - 1]).toMatchObject({ watts: 85, seconds: 150 });

    // Clamping, pruning, equality, and settings sanitization
    expect(clampPhaseTarget(tread, 'cooldown', 0.1)).toBe(0.5);
    expect(clampPhaseTarget(spin, 'cooldown', 20)).toBe(40);
    expect(clampPhaseTarget(air, 'rest', 10)).toBe(25);
    expect(clampTreadIncline(12.3)).toBe(10);
    expect(clampEdgeDuration(10)).toBe(30);
    expect(clampEdgeDuration(1200)).toBe(900);
    expect(pruneProgramPhaseOverrides(tread, { rest: { target: 3.3, incline: 1.0 } })).toEqual({});
    expect(programPhaseOverridesEqual({ rest: { target: 3.5 } }, { rest: { target: 3.5 } })).toBe(true);
    expect(programPhaseOverridesEqual({ rest: { target: 3.5 } }, { rest: { target: 3.4 } })).toBe(false);
    expect(sanitizeProgramPhaseOverrides({
      'tread-galloway-3-1-25': {
        work: { target: 9.9, incline: 2.3, seconds: 120 },
        warmup: { target: 2.74, seconds: 130 },
        bad: { target: 5 },
      },
    })).toEqual({
      'tread-galloway-3-1-25': {
        work: { incline: 2.5 },
        warmup: { target: 2.7, seconds: 120 },
      },
    });
  });
});

describe('Horizon T101 Treadmill programs, cues & Running TCX', () => {
  it('defines Galloway, Incline Z2, Ruck Climb, Norwegian 4x4, and Free Run programs', () => {
    expect(TREADMILL_PROGRAMS.every((p) => p.equipment === 'treadmill')).toBe(true);
    expect(new Set(TREADMILL_PROGRAMS.map((p) => p.id)).size).toBe(TREADMILL_PROGRAMS.length);
    expect(totalSeconds(programById('tread-galloway-30-90')!)).toBe(20 * 60);
    expect(totalSeconds(programById('tread-galloway-30-60')!)).toBe(28 * 60);
    expect(totalSeconds(programById('tread-galloway-15')!)).toBe(15 * 60);
    expect(totalSeconds(programById('tread-incline-z2')!)).toBe(45 * 60);
    expect(totalSeconds(programById('tread-ruck-climb')!)).toBe(30 * 60);
    expect(totalSeconds(programById('tread-n4x4')!)).toBe(33 * 60);

    const g = programById('tread-galloway-30-90')!;
    expect(defaultProgramTarget(g)).toBe(5.0);
    expect(formatProgramTarget(g, 5.0)).toBe('5.0 mph · 12:00/mi');
    const bumped = applyProgramTarget(g, 5.4);
    expect(bumped.segments.find((s) => s.kind === 'work')!.mph).toBe(5.4);
    expect(bumped.segments.find((s) => s.kind === 'rest')!.mph).toBe(3.2);

    const g11 = programById('tread-galloway-1-1-20')!;
    expect(totalSeconds(g11)).toBe(20 * 60);
    expect(g11.segments.find((s) => s.kind === 'work')!).toMatchObject({ seconds: 60, mph: 5.5, incline: 1.0 });
    expect(g11.segments.find((s) => s.kind === 'rest')!).toMatchObject({ seconds: 60, mph: 3.3, incline: 1.0 });
    expect(totalSeconds(programById('tread-galloway-1-1-28')!)).toBe(28 * 60);
    expect(totalSeconds(programById('tread-galloway-2-1-25')!)).toBe(25 * 60);
    expect(totalSeconds(programById('tread-galloway-2-1-40')!)).toBe(40 * 60);
    expect(totalSeconds(programById('tread-galloway-3-1-25')!)).toBe(25 * 60);
    expect(totalSeconds(programById('tread-galloway-3-1-48')!)).toBe(48 * 60);
    expect(totalSeconds(programById('tread-galloway-3-1-35')!)).toBe(35 * 60);
    expect(totalSeconds(programById('tread-galloway-4-1-35')!)).toBe(35 * 60);
    expect(totalSeconds(programById('tread-disney-10k')!)).toBe(100 * 60);
  });

  it('speedCueFor, rampSpeedCueFor & computeGaugeModel track MPH targets', () => {
    const walk = { kind: 'rest' as const, label: 'WALK', seconds: 90, rpm: null, mph: 3.2, incline: 1.0 };
    const jog = { kind: 'work' as const, label: 'JOG', seconds: 30, rpm: null, mph: 5.0, incline: 1.0 };
    expect(speedCueFor(jog, 0)).toMatchObject({ level: 'warn', text: 'START BELT (5.0 MPH)' });
    expect(speedCueFor(jog, 5.0)).toMatchObject({ level: 'ok', text: 'PACE ON TARGET' });
    expect(speedCueFor(jog, 4.6)).toMatchObject({ level: 'warn' });
    expect(speedCueFor(jog, 5.6)).toMatchObject({ level: 'bad' });
    expect(isRampUpTransition(walk, jog)).toBe(true);
    expect(rampSpeedCueFor(walk, jog, 4.0)).toMatchObject({ level: 'ok', text: 'SPEEDING UP → 5.0 MPH' });
    const gSteady = computeGaugeModel(jog, walk, 0, 0, false, 5.0);
    expect(gSteady.off).toBe(false);
    expect(gSteady.needlePct).toBeCloseTo(50, 1);
    const gRamp = computeGaugeModel(walk, jog, 0, 0, true, 4.1);
    expect(gRamp.ramp).toBe(true);
    expect(gRamp.loLabel).toBe('3.2');
    expect(gRamp.hiLabel).toBe('5.0');
  });

  it('builds valid Running TCX XML with Speed, half-cycle RunCadence, and optional outdoor GPS Position', () => {
    const tcx = buildTcx({
      startEpochMs: Date.UTC(2026, 11, 5, 19, 0, 0),
      seconds: 60,
      kj: 0,
      kcal: 18,
      kind: 'run',
      samples: [
        { t: 0, w: 0, cad: 170, hr: 132, dist: 2.2, spd: 8.05, inc: 1.0 },
      ],
    }, 'Treadmill Galloway 30s/90s (20m)');
    expect(tcx).toContain('<Activity Sport="Running">');
    expect(tcx).toContain('<Calories>18</Calories>');
    expect(tcx).toContain('<DistanceMeters>2.2</DistanceMeters>');
    expect(tcx).toContain('<ns3:Speed>2.236</ns3:Speed>');
    expect(tcx).toContain('<ns3:RunCadence>85</ns3:RunCadence>');
    expect(tcx).not.toContain('<Position>');

    const gpsTcx = buildTcx({
      startEpochMs: Date.UTC(2026, 11, 10, 17, 0, 0),
      seconds: 30,
      kj: 0,
      kcal: 12,
      kind: 'run',
      samples: [
        { t: 0, w: 0, cad: 0, hr: 126, dist: 3.0, spd: 8.85, lat: 40.345678, lon: -74.065432, alt: 14.2 },
      ],
    }, 'Run Galloway 1:1 (20m)');
    expect(gpsTcx).toContain('<Activity Sport="Running">');
    expect(gpsTcx).toContain('<Position><LatitudeDegrees>40.345678</LatitudeDegrees><LongitudeDegrees>-74.065432</LongitudeDegrees></Position>');
    expect(gpsTcx).toContain('<AltitudeMeters>14.2</AltitudeMeters>');
    expect(gpsTcx).toContain('<DistanceMeters>3.0</DistanceMeters>');
    expect(gpsTcx).toContain('<ns3:Speed>2.458</ns3:Speed>');

    // Indoor inclined run synthesizes cumulative virtual AltitudeMeters for Intervals.icu elevation & GAP
    const inclineTcx = buildTcx({
      startEpochMs: Date.UTC(2026, 11, 22, 20, 0, 0),
      seconds: 3,
      kj: 0,
      kcal: 5,
      kind: 'run',
      samples: [
        { t: 0, w: 0, cad: 166, hr: 130, dist: 0, spd: 8.85, inc: 1.0 },
        { t: 1, w: 0, cad: 166, hr: 132, dist: 100, spd: 8.85, inc: 1.0 },
        { t: 2, w: 0, cad: 166, hr: 135, dist: 200, spd: 8.85, inc: 2.0 },
      ],
    }, 'Run Galloway 2:1 Long (40m)');
    expect(inclineTcx).toContain('<AltitudeMeters>0.0</AltitudeMeters>');
    expect(inclineTcx).toContain('<AltitudeMeters>1.0</AltitudeMeters>');
    expect(inclineTcx).toContain('<AltitudeMeters>3.0</AltitudeMeters>');
    expect(inclineTcx).not.toContain('<Position>');

    // Flat 0% indoor run omits AltitudeMeters
    const flatTcx = buildTcx({
      startEpochMs: Date.UTC(2026, 11, 22, 20, 0, 0),
      seconds: 2,
      kj: 0,
      kcal: 2,
      kind: 'run',
      samples: [
        { t: 0, w: 0, cad: 160, hr: 120, dist: 0, spd: 8.0, inc: 0 },
        { t: 1, w: 0, cad: 160, hr: 122, dist: 2.2, spd: 8.0, inc: 0 },
      ],
    }, 'Flat Treadmill Run');
    expect(flatTcx).not.toContain('<AltitudeMeters>');
  });

  it('formats treadmill rep notes with mph instead of 0W', () => {
    const segs = [
      { kind: 'work' as const, label: 'RUN', seconds: 3, rpm: null, mph: 5.5, incline: 1.0 },
      { kind: 'rest' as const, label: 'WALK', seconds: 2, rpm: null, mph: 3.3, incline: 1.0 },
      { kind: 'work' as const, label: 'RUN', seconds: 3, rpm: null, mph: 5.5, incline: 1.0 },
    ];
    const samples = [
      { t: 0, w: 0, cad: 166, hr: 130, dist: 0, kcal: 0, tr: 0, spd: 8.85, inc: 1.0 },
      { t: 1, w: 0, cad: 166, hr: 138, dist: 2.5, kcal: 0, tr: 0, spd: 8.85, inc: 1.0 },
      { t: 2, w: 0, cad: 166, hr: 145, dist: 5.0, kcal: 0, tr: 0, spd: 8.85, inc: 1.0 },
      { t: 3, w: 0, cad: 100, hr: 130, dist: 6.5, kcal: 0, tr: 0, spd: 5.31, inc: 1.0 },
      { t: 4, w: 0, cad: 100, hr: 118, dist: 8.0, kcal: 0, tr: 0, spd: 5.31, inc: 1.0 },
      { t: 5, w: 0, cad: 168, hr: 142, dist: 10.5, kcal: 0, tr: 0, spd: 8.85, inc: 1.0 },
      { t: 6, w: 0, cad: 168, hr: 150, dist: 13.0, kcal: 0, tr: 0, spd: 8.85, inc: 1.0 },
      { t: 7, w: 0, cad: 168, hr: 156, dist: 15.5, kcal: 0, tr: 0, spd: 8.85, inc: 1.0 },
    ];
    const stats = repStats(segs, samples);
    const note = repNote(stats);
    expect(note).toBe('Reps 5.5mph@145 · 5.5mph@156 | Recoveries 0:02→124');
    expect(note).not.toContain('0W@');
  });

  it('computeTransitionBeacon drives 5->1 collapsing countdown, 4s transition flash, and calm cruise/idle states', () => {
    const run = { kind: 'work' as const, label: 'RUN', seconds: 120, rpm: null, mph: 5.5, incline: 1.0 };
    const rest = { kind: 'rest' as const, label: 'WALK', seconds: 60, rpm: null, mph: 3.3, incline: 1.0 };

    // Ready & paused stay strictly idle (no screen flash)
    expect(computeTransitionBeacon({
      running: false, ready: true, paused: false, shown: run, next: rest,
      remainingSec: 3, waitingOnHr: false, transitionAgeSec: 0.5,
    })).toMatchObject({ stage: 'idle', tone: 'run', litPerSide: 5, urgent: false });
    expect(computeTransitionBeacon({
      running: false, ready: false, paused: true, shown: run, next: rest,
      remainingSec: 2, waitingOnHr: false, transitionAgeSec: 1.0,
    })).toMatchObject({ stage: 'idle', tone: 'run' });

    // Calm dark-room cruise while > 5s left and not recently transitioned
    expect(computeTransitionBeacon({
      running: true, ready: false, paused: false, shown: run, next: rest,
      remainingSec: 45, waitingOnHr: false, transitionAgeSec: 12,
    })).toMatchObject({ stage: 'cruise', tone: 'run', litPerSide: 5, urgent: false, secLeft: null });

    // 5..1 countdown into REST -> cyan ('down'), collapsing 5 -> 1, urgent at <= 2s
    expect(computeTransitionBeacon({
      running: true, ready: false, paused: false, shown: run, next: rest,
      remainingSec: 4.8, waitingOnHr: false, transitionAgeSec: null,
    })).toMatchObject({ stage: 'countdown', tone: 'down', litPerSide: 5, urgent: false, secLeft: 5 });
    expect(computeTransitionBeacon({
      running: true, ready: false, paused: false, shown: run, next: rest,
      remainingSec: 1.4, waitingOnHr: false, transitionAgeSec: null,
    })).toMatchObject({ stage: 'countdown', tone: 'down', litPerSide: 2, urgent: true, secLeft: 2 });

    // 5..1 countdown into RUN -> amber/red ('up'), collapsing inward
    expect(computeTransitionBeacon({
      running: true, ready: false, paused: false, shown: rest, next: run,
      remainingSec: 3.0, waitingOnHr: false, transitionAgeSec: null,
    })).toMatchObject({ stage: 'countdown', tone: 'up', litPerSide: 3, urgent: false, secLeft: 3 });

    // HR gate suppresses false 5s countdown
    expect(computeTransitionBeacon({
      running: true, ready: false, paused: false, shown: rest, next: run,
      remainingSec: 2.0, waitingOnHr: true, transitionAgeSec: null,
    })).toMatchObject({ stage: 'cruise', tone: 'rest' });

    // Post-transition 4s full-screen flash matches landed phase, expires at 4.0s
    expect(computeTransitionBeacon({
      running: true, ready: false, paused: false, shown: run, next: rest,
      remainingSec: 118, waitingOnHr: false, transitionAgeSec: 1.5,
    })).toMatchObject({ stage: 'flash', tone: 'up', litPerSide: 5, urgent: true });
    expect(computeTransitionBeacon({
      running: true, ready: false, paused: false, shown: rest, next: run,
      remainingSec: 58, waitingOnHr: false, transitionAgeSec: 2.0,
    })).toMatchObject({ stage: 'flash', tone: 'down', litPerSide: 5, urgent: true });
    expect(computeTransitionBeacon({
      running: true, ready: false, paused: false, shown: run, next: rest,
      remainingSec: 115, waitingOnHr: false, transitionAgeSec: 4.1,
    })).toMatchObject({ stage: 'cruise', tone: 'run', urgent: false });
  });
});
