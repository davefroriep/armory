import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { parentHash } from '../src/nav';
import { LIBRARY_BY_ID } from '../src/lifts/library';
import { PHASE1_ROUTINES } from '../src/lifts/seed';
import { defaultQueueState } from '../src/domain/plan';
import { DEFAULTS, ROOM_VOICE_MIG_KEY, migrateRoomVoiceDefault } from '../src/store/settings';
import { KG_PER_LB } from '../src/lifts/settings';
import {
  advanceCursorAfterLog, applyAddSet, applyAddSetToLastEx, applyDeleteEmptySets,
  jumpToExerciseCursor, peekNextTargetSet, plannedSetSequence, resolveTargetSet, stepExerciseCursor,
} from '../src/lifts/cursor';
import { buildExercise, driveUrlFor, secondsSinceLastSet } from '../src/lifts/logic';
import {
  AB_SHOOTOUT_PHRASES, SET_CONFIRM_TAGS, defaultReadbackForIntent, hasCommandTailAfterWake, hasWakeWord,
  parseVoiceTranscript, pickSetConfirmTag, stripWakePrefix, voiceIntentKey, voiceTokenMatchPct,
} from '../src/lifts/voiceParser';
import { prescriptionFor, resolvePrescription } from '../src/lifts/prescriptions';
import { TV_H, TV_W, WALLBOARD_HTML, computeTvPreviewFit } from '../src/wallboard/page';
import {
  buildCardioHrTrace, buildCardioHrZones, buildCardioRepSplits, buildCardioZ2Stats,
} from '../src/wallboard/cardioMetrics';
import { buildWallboardSnapshot, isWallboardPassiveMirror, isWallboardWorkoutActive, type WallboardReplayState } from '../src/wallboard/snapshot';
import { shouldSuppressBackgroundAutoWake } from '../src/wallboard/sync';
import { buildWallboardState } from '../src/wallboard/state';
import { programById } from '../src/domain/programs';
import { gymCam } from '../src/lifts/gymCam';
import { lifts } from '../src/lifts/store';
import { voice } from '../src/lifts/voice';
import type { Exercise, LiftSession, LiftSet, SessionEx } from '../src/lifts/types';

const exOf = (id: string): Exercise =>
  LIBRARY_BY_ID.get(id) ?? { id, name: id, equip: 'other', type: 'weight', primary: ['ch'], secondary: [] };

let seq = 0;
const mkSet = (wLb: number | null, r: number | null, o: Partial<LiftSet> = {}): LiftSet => ({
  id: `vs${++seq}`,
  w: wLb == null ? null : wLb * KG_PER_LB,
  r,
  done: false,
  kind: 'n',
  ...o,
});

const mkUpper1 = (): SessionEx[] => [
  { uid: 'u_iso', exId: 'triceps-isometric-hold', sets: [mkSet(50, 45), mkSet(50, 45)] },
  { uid: 'u_bench', exId: 'barbell-bench-press', ss: true, sets: [mkSet(225, 8), mkSet(225, 8), mkSet(225, 8)] },
  { uid: 'u_row', exId: 'smith-machine-row', sets: [mkSet(100, 15), mkSet(100, 15), mkSet(100, 15)] },
  { uid: 'u_ohp', exId: 'seated-dumbbell-shoulder-press', ss: true, sets: [mkSet(50, 10), mkSet(50, 10)] },
  { uid: 'u_pull', exId: 'pull-up', sets: [mkSet(0, 10), mkSet(0, 10)] },
];

describe('superset cursor & alternation', () => {
  it('interleaves superset pairs round-by-round (1 -> 2A -> 2B -> 2A -> 2B -> 3A -> 3B)', () => {
    const exs = mkUpper1();
    const order = plannedSetSequence(exs).map((p) => `${exs[p.exIdx].uid}:${p.setIdx}`);
    expect(order).toEqual([
      'u_iso:0', 'u_iso:1',
      'u_bench:0', 'u_row:0',
      'u_bench:1', 'u_row:1',
      'u_bench:2', 'u_row:2',
      'u_ohp:0', 'u_pull:0',
      'u_ohp:1', 'u_pull:1',
    ]);

    // Finish Iso Holds so 2A Bench Set 1 is UP NOW and 2B Row Set 1 is UP NEXT
    exs[0].sets[0].done = true;
    exs[0].sets[1].done = true;
    const p1 = resolveTargetSet(exs, null)!;
    expect(p1.label).toBe('2A');
    expect(p1.setNumber).toBe(1);
    const n1 = peekNextTargetSet(exs, p1)!;
    expect(n1.label).toBe('2B');
    expect(n1.setNumber).toBe(1);

    // Logging 2A Set 1 advances cursor cleanly to 2B Set 1, then back to 2A Set 2
    exs[1].sets[0].done = true;
    const cur2 = advanceCursorAfterLog(exs, { exIdx: 1, setIdx: 0 });
    const p2 = resolveTargetSet(exs, cur2)!;
    expect(p2.label).toBe('2B');
    expect(p2.setNumber).toBe(1);

    exs[2].sets[0].done = true;
    const cur3 = advanceCursorAfterLog(exs, { exIdx: 2, setIdx: 0 });
    const p3 = resolveTargetSet(exs, cur3)!;
    expect(p3.label).toBe('2A');
    expect(p3.setNumber).toBe(2);
  });

  it('interleaves warm-up sets before working sets inside a superset', () => {
    const exs: SessionEx[] = [
      { uid: 'a', exId: 'barbell-bench-press', ss: true, sets: [mkSet(135, 8, { kind: 'w' }), mkSet(225, 8)] },
      { uid: 'b', exId: 'smith-machine-row', sets: [mkSet(70, 10, { kind: 'w' }), mkSet(100, 12)] },
    ];
    expect(plannedSetSequence(exs)).toEqual([
      { exIdx: 0, setIdx: 0 },
      { exIdx: 1, setIdx: 0 },
      { exIdx: 0, setIdx: 1 },
      { exIdx: 1, setIdx: 1 },
    ]);
  });

  it('supports next/previous exercise stepping and jumping to spoken label or name', () => {
    const exs = mkUpper1();
    const cur0 = resolveTargetSet(exs, { exUid: 'u_bench', setId: exs[1].sets[0].id });
    const step1 = stepExerciseCursor(exs, cur0, 1);
    expect(resolveTargetSet(exs, step1)!.label).toBe('2B');
    const step2 = stepExerciseCursor(exs, resolveTargetSet(exs, step1), 1);
    expect(resolveTargetSet(exs, step2)!.label).toBe('3A');

    // Jump by spoken label ("two b") or exercise name ("pull ups")
    const j2b = jumpToExerciseCursor(exs, 'two b', exOf);
    expect(resolveTargetSet(exs, j2b)!.label).toBe('2B');
    const jPull = jumpToExerciseCursor(exs, 'pull ups', exOf);
    const pPull = resolveTargetSet(exs, jPull)!;
    expect(pPull.label).toBe('3B');
    expect(pPull.setNumber).toBe(1);

    // Logging 3B Set 1 moves to 3A Set 1 (never skipping undone Set 1), and wraps back to 2A later
    exs[4].sets[0].done = true;
    const afterPull = advanceCursorAfterLog(exs, { exIdx: 4, setIdx: 0 });
    const afterPullPtr = resolveTargetSet(exs, afterPull)!;
    expect(afterPullPtr.label).toBe('3A');
    expect(afterPullPtr.setNumber).toBe(1);
  });

  it('handles add set, add set to last exercise (focused), and delete empty sets with advance', () => {
    const exs = mkUpper1();
    exs[0].sets.forEach((s) => { s.done = true; });
    exs[1].sets.forEach((s) => { s.done = true; });
    exs[2].sets[0].done = true;
    // Current target is 2B Row Set 2, last logged was 2B Row (or user switched after 2A Bench)
    let cur = { exUid: 'u_row', setId: exs[2].sets[1].id };

    // "armory add set" adds set 4 to 2B Row while keeping focus on open Set 2
    const rAdd = applyAddSet(exs, cur, 'u_row', () => null);
    expect(rAdd.changed).toBe(true);
    expect(exs[2].sets).toHaveLength(4);
    expect(rAdd.cursor).toEqual({ exUid: 'u_row', setId: exs[2].sets[1].id });

    // User just finished 2A Bench and cursor advanced to 2B Row, then says "armory add set to last exercise"
    const rPrev = applyAddSetToLastEx(exs, rAdd.cursor, 'u_bench', () => null);
    expect(rPrev.changed).toBe(true);
    expect(exs[1].sets).toHaveLength(4);
    expect(rPrev.added).toBeDefined();
    expect(rPrev.cursor).toEqual({ exUid: 'u_bench', setId: rPrev.added!.id });
    expect(resolveTargetSet(exs, rPrev.cursor)!.label).toBe('2A');
    expect(resolveTargetSet(exs, rPrev.cursor)!.setId).toBe(rPrev.added!.id);

    // Move back to 2B Row and say "armory delete empty sets": removes 3 empty sets on Row ONLY, keeps Set 1, advances to 3A
    const rDel = applyDeleteEmptySets(exs, { exUid: 'u_row', setId: exs[2].sets[1].id });
    expect(rDel.changed).toBe(true);
    expect(rDel.deletedCount).toBe(3);
    expect(exs[2].sets).toHaveLength(1);
    expect(exs[2].sets[0].done).toBe(true);
    // Remaining empty set on 2A Bench (the newly added Set 4!) or next open exercise is focused cleanly
    expect(resolveTargetSet(exs, rDel.cursor)!.label).toBe('3A');

    // Delete empty sets when all sets of an exercise are unlogged drops that card cleanly and advances
    const rDropAll = applyDeleteEmptySets(exs, { exUid: 'u_ohp', setId: exs[3].sets[0].id });
    expect(rDropAll.changed).toBe(true);
    expect(rDropAll.deletedCount).toBe(2);
    expect(exs.some((e) => e.uid === 'u_ohp')).toBe(false);
    expect(resolveTargetSet(exs, rDropAll.cursor)!.exUid).toBe('u_pull');
  });

  it('keeps straight-set cursor on current exercise (e.g. Deadlifts) until every set is done before moving to Bulgarians', () => {
    const lower2: SessionEx[] = [
      { uid: 'u_dl', exId: 'deadlift', sets: [mkSet(135, 10), mkSet(225, 10), mkSet(225, 10)] },
      { uid: 'u_bss', exId: 'bulgarian-split-squat', sets: [mkSet(30, 10), mkSet(30, 10), mkSet(30, 10)] },
      { uid: 'u_calf', exId: 'standing-calf-raise', ss: true, sets: [mkSet(140, 12), mkSet(140, 12)] },
      { uid: 'u_crunch', exId: 'cable-crunch', sets: [mkSet(80, 15), mkSet(80, 15)] },
    ];
    // Even if Set 3 on Deadlift is checked while Set 1 or Set 2 is still open, cursor stays on Deadlift (NOT Bulgarians!)
    lower2[0].sets[0].done = true;
    lower2[0].sets[2].done = true;
    const stayOnDl = advanceCursorAfterLog(lower2, { exIdx: 0, setIdx: 2 });
    const dlPtr = resolveTargetSet(lower2, stayOnDl)!;
    expect(dlPtr.exUid).toBe('u_dl');
    expect(dlPtr.setId).toBe(lower2[0].sets[1].id);
    expect(dlPtr.label).toBe('1');

    // Once all 3 Deadlift sets are done, cursor moves to Bulgarian Split Squat Set 1
    lower2[0].sets[1].done = true;
    const moveToBss = advanceCursorAfterLog(lower2, { exIdx: 0, setIdx: 1 });
    const bssPtr = resolveTargetSet(lower2, moveToBss)!;
    expect(bssPtr.exUid).toBe('u_bss');
    expect(bssPtr.label).toBe('2');
    expect(bssPtr.setNumber).toBe(1);
  });

  it('never advances to or targets Set N while an earlier set of that exercise is undone', () => {
    // 1. Dave's exact bug: 1A Set 1 then 1A Set 2 (skipped swap to 1B) -> must land on 1B Set 1, not 1B Set 2
    const ss: SessionEx[] = [
      { uid: 'a', exId: 'barbell-bench-press', ss: true, sets: [mkSet(225, 8), mkSet(225, 8), mkSet(225, 8)] },
      { uid: 'b', exId: 'smith-machine-row', sets: [mkSet(100, 12), mkSet(100, 12), mkSet(100, 12)] },
    ];
    ss[0].sets[0].done = true;
    ss[0].sets[1].done = true;
    const after1aS2 = advanceCursorAfterLog(ss, { exIdx: 0, setIdx: 1 });
    const p1b1 = resolveTargetSet(ss, after1aS2)!;
    expect(p1b1.label).toBe('1B');
    expect(p1b1.setNumber).toBe(1);

    // peekNextTargetSet on 1B Set 1 previews 1B Set 2
    const peekAfter1b1 = peekNextTargetSet(ss, p1b1)!;
    expect(peekAfter1b1.label).toBe('1B');
    expect(peekAfter1b1.setNumber).toBe(2);

    // Logging 1B Set 1 -> 1B Set 2 -> 1A Set 3 -> 1B Set 3 completes cleanly
    ss[1].sets[0].done = true;
    const after1b1 = advanceCursorAfterLog(ss, { exIdx: 1, setIdx: 0 });
    expect(resolveTargetSet(ss, after1b1)).toMatchObject({ label: '1B', setNumber: 2 });
    ss[1].sets[1].done = true;
    const after1b2 = advanceCursorAfterLog(ss, { exIdx: 1, setIdx: 1 });
    expect(resolveTargetSet(ss, after1b2)).toMatchObject({ label: '1A', setNumber: 3 });
    ss[0].sets[2].done = true;
    const after1a3 = advanceCursorAfterLog(ss, { exIdx: 0, setIdx: 2 });
    expect(resolveTargetSet(ss, after1a3)).toMatchObject({ label: '1B', setNumber: 3 });
    ss[1].sets[2].done = true;
    expect(advanceCursorAfterLog(ss, { exIdx: 1, setIdx: 2 })).toBeNull();

    // 2. All sets of 1A done before touching 1B -> lands on 1B Set 1 (not 1B Set 3)
    const allA: SessionEx[] = [
      { uid: 'a', exId: 'barbell-bench-press', ss: true, sets: [mkSet(225, 8, { done: true }), mkSet(225, 8, { done: true }), mkSet(225, 8, { done: true })] },
      { uid: 'b', exId: 'smith-machine-row', sets: [mkSet(100, 12), mkSet(100, 12), mkSet(100, 12)] },
    ];
    expect(resolveTargetSet(allA, advanceCursorAfterLog(allA, { exIdx: 0, setIdx: 2 }))).toMatchObject({ label: '1B', setNumber: 1 });

    // 3. Skipped Set 2 on 1A: 1A [done, open, justLogged] + 1B [done, open, open] -> lands on 1B Set 2 (not 1B Set 3)
    const skipMid: SessionEx[] = [
      { uid: 'a', exId: 'barbell-bench-press', ss: true, sets: [mkSet(225, 8, { done: true }), mkSet(225, 8), mkSet(225, 8, { done: true })] },
      { uid: 'b', exId: 'smith-machine-row', sets: [mkSet(100, 12, { done: true }), mkSet(100, 12), mkSet(100, 12)] },
    ];
    expect(resolveTargetSet(skipMid, advanceCursorAfterLog(skipMid, { exIdx: 0, setIdx: 2 }))).toMatchObject({ label: '1B', setNumber: 2 });

    // 4. Straight-set out-of-order: [open, justLogged, open] -> lands on Set 1, then Set 3
    const straight: SessionEx[] = [
      { uid: 's', exId: 'deadlift', sets: [mkSet(225, 5), mkSet(225, 5, { done: true }), mkSet(225, 5)] },
    ];
    expect(resolveTargetSet(straight, advanceCursorAfterLog(straight, { exIdx: 0, setIdx: 1 }))).toMatchObject({ label: '1', setNumber: 1 });
    straight[0].sets[0].done = true;
    expect(resolveTargetSet(straight, advanceCursorAfterLog(straight, { exIdx: 0, setIdx: 0 }))).toMatchObject({ label: '1', setNumber: 3 });

    // 5a. Straight-set with skipped warm-up: [W(open), S1(justLogged), S2(open)] -> advances to Set 2
    const straightWarm: SessionEx[] = [
      { uid: 'sw', exId: 'deadlift', sets: [mkSet(135, 5, { kind: 'w' }), mkSet(225, 5, { done: true }), mkSet(225, 5)] },
    ];
    expect(resolveTargetSet(straightWarm, advanceCursorAfterLog(straightWarm, { exIdx: 0, setIdx: 1 }))).toMatchObject({
      label: '1',
      setNumber: 2,
      isWarmup: false,
    });

    // 5b. Superset where 1A finished W/S1/S2 and 1B is untouched with warm-up -> advances to 1B warm-up first
    const ssWarm: SessionEx[] = [
      { uid: 'aw', exId: 'barbell-bench-press', ss: true, sets: [mkSet(135, 8, { kind: 'w', done: true }), mkSet(225, 8, { done: true }), mkSet(225, 8, { done: true })] },
      { uid: 'bw', exId: 'smith-machine-row', sets: [mkSet(70, 10, { kind: 'w' }), mkSet(100, 12), mkSet(100, 12)] },
    ];
    expect(resolveTargetSet(ssWarm, advanceCursorAfterLog(ssWarm, { exIdx: 0, setIdx: 2 }))).toMatchObject({
      label: '1B',
      setId: ssWarm[1].sets[0].id,
      isWarmup: true,
    });

    // 6. peekNextTargetSet with explicit cursor on 1A Set 2 (1A Set 1 done, 1B untouched) -> previews 1B Set 1
    const peekSs: SessionEx[] = [
      { uid: 'pa', exId: 'barbell-bench-press', ss: true, sets: [mkSet(225, 8, { done: true }), mkSet(225, 8), mkSet(225, 8)] },
      { uid: 'pb', exId: 'smith-machine-row', sets: [mkSet(100, 12), mkSet(100, 12), mkSet(100, 12)] },
    ];
    const exp1a2 = resolveTargetSet(peekSs, { exUid: 'pa', setId: peekSs[0].sets[1].id, explicit: true })!;
    expect(peekNextTargetSet(peekSs, exp1a2)).toMatchObject({ label: '1B', setNumber: 1 });

    // Straight-set on Set 1 ([open, open, open]) previews Set 2 (not Set 1)
    const peekStraight: SessionEx[] = [
      { uid: 'ps', exId: 'deadlift', sets: [mkSet(225, 5), mkSet(225, 5), mkSet(225, 5)] },
    ];
    const ps1 = resolveTargetSet(peekStraight, null)!;
    expect(peekNextTargetSet(peekStraight, ps1)).toMatchObject({ label: '1', setNumber: 2 });

    // 7. resolveTargetSet: non-explicit clamps to Set 1; explicit preserves Set 2; working Set 1 skips open warm-up
    const resSs: SessionEx[] = [
      { uid: 'ra', exId: 'barbell-bench-press', ss: true, sets: [mkSet(135, 8, { kind: 'w' }), mkSet(225, 8), mkSet(225, 8)] },
      { uid: 'rb', exId: 'smith-machine-row', sets: [mkSet(100, 12), mkSet(100, 12), mkSet(100, 12)] },
    ];
    expect(resolveTargetSet(resSs, { exUid: 'rb', setId: resSs[1].sets[1].id })).toMatchObject({
      label: '1B',
      setId: resSs[1].sets[0].id,
      setNumber: 1,
    });
    expect(resolveTargetSet(resSs, { exUid: 'rb', setId: resSs[1].sets[1].id, explicit: true })).toMatchObject({
      label: '1B',
      setId: resSs[1].sets[1].id,
      setNumber: 2,
    });
    expect(resolveTargetSet(resSs, { exUid: 'ra', setId: resSs[0].sets[1].id })).toMatchObject({
      label: '1A',
      setId: resSs[0].sets[1].id,
      setNumber: 1,
      isWarmup: false,
    });
  });
});

describe('voice transcript parser', () => {
  it('parses wake-word gated lift, navigation, rest & hold commands and rejects ambient noise', () => {
    expect(parseVoiceTranscript('225 for 8')).toBeNull();
    expect(parseVoiceTranscript('turn the volume up')).toBeNull();

    expect(parseVoiceTranscript('Armory 225 for 8')).toEqual({ kind: 'log_current', weight: 225, reps: 8 });
    expect(parseVoiceTranscript('Armory, log to 25 for 10')).toEqual({ kind: 'log_current', weight: 225, reps: 10 });
    expect(parseVoiceTranscript('Armory, vlog 225 for 8')).toEqual({ kind: 'log_current', weight: 225, reps: 8 });
    expect(parseVoiceTranscript('Armory to 25 for 10')).toEqual({ kind: 'log_current', weight: 225, reps: 10 });
    expect(parseVoiceTranscript('to 25 for 10', { armed: true })).toEqual({ kind: 'log_current', weight: 225, reps: 10 });
    expect(parseVoiceTranscript('Armory log to 05 for 8')).toEqual({ kind: 'log_current', weight: 205, reps: 8 });
    expect(parseVoiceTranscript('Armory set weight to 25')).toEqual({ kind: 'set_only', weight: 25 });
    expect(parseVoiceTranscript('armory - two twenty five by eight')).toEqual({ kind: 'log_current', weight: 225, reps: 8 });
    expect(parseVoiceTranscript('Hey Armory, check')).toEqual({ kind: 'log_current' });
    expect(parseVoiceTranscript('armory 185 four 10 rpe 8.5')).toEqual({ kind: 'log_current', weight: 185, reps: 10, rpe: 8.5 });
    expect(parseVoiceTranscript('armory 300 to 20')).toEqual({ kind: 'log_current', weight: 300, reps: 20 });
    expect(parseVoiceTranscript('armory 225 or 12')).toEqual({ kind: 'log_current', weight: 225, reps: 12 });
    expect(parseVoiceTranscript('armory go to 12')).toEqual({ kind: 'jump_ex', target: '12' });
    expect(parseVoiceTranscript('armory bodyweight for 12')).toEqual({ kind: 'log_current', bodyweight: true, weight: 0, reps: 12 });
    expect(parseVoiceTranscript('armory 45 seconds')).toEqual({ kind: 'log_current', seconds: 45 });
    expect(parseVoiceTranscript('armory next exercise')).toEqual({ kind: 'next_ex' });
    expect(parseVoiceTranscript('armory 2b')).toEqual({ kind: 'jump_ex', target: '2b' });
    expect(parseVoiceTranscript('armory go to pull ups')).toEqual({ kind: 'jump_ex', target: 'pull ups' });
    expect(parseVoiceTranscript('armory skip rest')).toEqual({ kind: 'rest_skip' });
    expect(parseVoiceTranscript('armory add 30 seconds')).toEqual({ kind: 'rest_add', deltaSec: 30 });
    expect(parseVoiceTranscript('armory start hold 45')).toEqual({ kind: 'start_hold', seconds: 45 });
    expect(parseVoiceTranscript('armory start the hold')).toEqual({ kind: 'start_hold' });
    expect(parseVoiceTranscript('armory start a hold')).toEqual({ kind: 'start_hold' });
    expect(parseVoiceTranscript('armory start the hold 45')).toEqual({ kind: 'start_hold', seconds: 45 });
    expect(parseVoiceTranscript('armory start a timer 30 seconds')).toEqual({ kind: 'start_hold', seconds: 30 });
    expect(parseVoiceTranscript('armory start the hold lets go')).toEqual({ kind: 'start_hold' });
    expect(parseVoiceTranscript('armory skip the rest')).toEqual({ kind: 'rest_skip' });
    expect(parseVoiceTranscript('armory pause the workout')).toEqual({ kind: 'pause_workout' });
    expect(parseVoiceTranscript('armory resume the workout')).toEqual({ kind: 'resume_workout' });
    expect(parseVoiceTranscript('armory finish the workout')).toEqual({ kind: 'finish_workout' });
    expect(parseVoiceTranscript('armory check the set')).toEqual({ kind: 'log_current' });
    expect(parseVoiceTranscript('armory log the set')).toEqual({ kind: 'log_current' });
    expect(parseVoiceTranscript('armory set the weight to 185')).toEqual({ kind: 'set_only', weight: 185 });
    expect(parseVoiceTranscript('armory set the reps to 8')).toEqual({ kind: 'set_only', reps: 8 });
    expect(parseVoiceTranscript('armory start the camera')).toEqual({ kind: 'cam_arm' });
    expect(parseVoiceTranscript('armory skip the exercise')).toEqual({ kind: 'next_ex' });
    expect(parseVoiceTranscript('armory 2 a')).toEqual({ kind: 'jump_ex', target: '2a' });
    expect(parseVoiceTranscript('armory go to 2 a')).toEqual({ kind: 'jump_ex', target: '2 a' });
    expect(parseVoiceTranscript('armory two hundred and twenty five for eight')).toEqual({ kind: 'log_current', weight: 225, reps: 8 });
    expect(parseVoiceTranscript('armory 185 for 8 rpe eight and a half')).toEqual({ kind: 'log_current', weight: 185, reps: 8, rpe: 8.5 });
    expect(parseVoiceTranscript('armory 185 and 10')).toBeNull();
    expect(parseVoiceTranscript('armory go to the bench')).toEqual({ kind: 'jump_ex', target: 'the bench' });
    expect(parseVoiceTranscript('armory add set')).toEqual({ kind: 'add_set' });
    expect(parseVoiceTranscript('armory one more set')).toEqual({ kind: 'add_set' });
    expect(parseVoiceTranscript('armory add set to last exercise')).toEqual({ kind: 'add_set_prev_ex' });
    expect(parseVoiceTranscript('armory one more set on previous exercise')).toEqual({ kind: 'add_set_prev_ex' });
    expect(parseVoiceTranscript('armory delete empty sets')).toEqual({ kind: 'delete_empty_sets' });
    expect(parseVoiceTranscript('armory finish workout')).toEqual({ kind: 'finish_workout' });
    expect(parseVoiceTranscript('Armory camera')).toEqual({ kind: 'cam_arm' });
    expect(parseVoiceTranscript('armory record set')).toEqual({ kind: 'cam_arm' });
    expect(parseVoiceTranscript('armory record this')).toEqual({ kind: 'cam_arm' });
    expect(parseVoiceTranscript('armory record me')).toEqual({ kind: 'cam_arm' });
    expect(parseVoiceTranscript('armory record this set')).toEqual({ kind: 'cam_arm' });
    expect(parseVoiceTranscript('armory record my set')).toEqual({ kind: 'cam_arm' });
    expect(parseVoiceTranscript('armory film this')).toEqual({ kind: 'cam_arm' });
    expect(parseVoiceTranscript('armory film me')).toEqual({ kind: 'cam_arm' });
    expect(parseVoiceTranscript('armory film this set')).toEqual({ kind: 'cam_arm' });
    expect(parseVoiceTranscript('armory film my set')).toEqual({ kind: 'cam_arm' });
    expect(parseVoiceTranscript('armory start recording')).toEqual({ kind: 'cam_arm' });
    expect(parseVoiceTranscript('armory stop recording')).toEqual({ kind: 'cam_arm' });
    expect(parseVoiceTranscript('armory start camera')).toEqual({ kind: 'cam_arm' });
    expect(parseVoiceTranscript('Armory record smith')).toEqual({ kind: 'cam_arm', camera: 'Smith Cam' });
    expect(parseVoiceTranscript('armory record this on smith')).toEqual({ kind: 'cam_arm', camera: 'Smith Cam' });
    expect(parseVoiceTranscript('armory film me on rack')).toEqual({ kind: 'cam_arm', camera: 'Rack Cam' });
    expect(parseVoiceTranscript('armory record this lets go')).toEqual({ kind: 'cam_arm' });
    expect(parseVoiceTranscript('armory record this on smith lets go')).toEqual({ kind: 'cam_arm', camera: 'Smith Cam' });
    expect(parseVoiceTranscript('Armory record smith wide')).toEqual({ kind: 'cam_arm', camera: 'Smith Cam' });
    expect(parseVoiceTranscript('Armory record fly machine')).toEqual({ kind: 'cam_arm', camera: 'Fly Machine Cam' });
    expect(parseVoiceTranscript('armory rack camera')).toEqual({ kind: 'cam_arm', camera: 'Rack Cam' });
    expect(parseVoiceTranscript('Armory clip that')).toEqual({ kind: 'cam_clip_last' });
    expect(parseVoiceTranscript('armory save clip')).toEqual({ kind: 'cam_clip_last' });
    expect(parseVoiceTranscript('armory clip smith')).toEqual({ kind: 'cam_clip_last', camera: 'Smith Cam' });
    expect(parseVoiceTranscript('armory clip leg machine')).toEqual({ kind: 'cam_clip_last', camera: 'Leg Machine Cam' });
    expect(parseVoiceTranscript('armory undo')).toEqual({ kind: 'undo' });
    expect(parseVoiceTranscript('Armory, back')).toEqual({ kind: 'undo' });
    expect(parseVoiceTranscript('Armory go back')).toEqual({ kind: 'undo' });
    expect(parseVoiceTranscript('Armory back one')).toEqual({ kind: 'undo' });
    expect(parseVoiceTranscript('Armory undo that')).toEqual({ kind: 'undo' });
    expect(parseVoiceTranscript('Armory undo last set')).toEqual({ kind: 'undo' });
    expect(parseVoiceTranscript('Armory back exercise')).toEqual({ kind: 'prev_ex' });
    expect(parseVoiceTranscript('Armory go to back extension')).toEqual({ kind: 'jump_ex', target: 'back extension' });
    expect(parseVoiceTranscript('Armory back squat')).toBeNull();

    // Two-beat wake flow & natural dumbbell/same shortcuts
    expect(parseVoiceTranscript('Armory')).toEqual({ kind: 'arm_wake' });
    expect(parseVoiceTranscript('one thirty five for twelve', { armed: true })).toEqual({ kind: 'log_current', weight: 135, reps: 12 });
    expect(parseVoiceTranscript('armory same')).toEqual({ kind: 'log_current' });
    expect(parseVoiceTranscript('armory repeat')).toEqual({ kind: 'log_current' });
    expect(parseVoiceTranscript('armory 50s for 10')).toEqual({ kind: 'log_current', weight: 50, reps: 10 });
    expect(parseVoiceTranscript('armory fifties for ten')).toEqual({ kind: 'log_current', weight: 50, reps: 10 });
    expect(parseVoiceTranscript('armory thirty fives for twelve')).toEqual({ kind: 'log_current', weight: 35, reps: 12 });
    expect(parseVoiceTranscript('armory 45s')).toEqual({ kind: 'log_current', seconds: 45 });
    expect(parseVoiceTranscript('Armory, Done!')).toEqual({ kind: 'log_current' });
    expect(parseVoiceTranscript('Armory, 135 for 12')).toEqual({ kind: 'log_current', weight: 135, reps: 12 });
    expect(parseVoiceTranscript('Armory, for 15')).toEqual({ kind: 'log_current', reps: 15 });
    expect(parseVoiceTranscript("Armory's 225 for 8")).toEqual({ kind: 'log_current', weight: 225, reps: 8 });
    expect(parseVoiceTranscript('army')).toEqual({ kind: 'arm_wake' });
    expect(parseVoiceTranscript('amory done')).toEqual({ kind: 'log_current' });
    expect(hasWakeWord('Armory 22', 'armory')).toBe(true);
    expect(hasWakeWord("Armory's", 'armory')).toBe(true);
    expect(hasWakeWord('just talking', 'armory')).toBe(false);
  });

  it('supports by/for/did reps-only phrases, completion synonyms, custom aliases, and spoken readback helpers', () => {
    // Reps-only variations & homophones
    expect(parseVoiceTranscript('Armory for 10')).toEqual({ kind: 'log_current', reps: 10 });
    expect(parseVoiceTranscript('Armory by 10')).toEqual({ kind: 'log_current', reps: 10 });
    expect(parseVoiceTranscript('Armory buy 10')).toEqual({ kind: 'log_current', reps: 10 });
    expect(parseVoiceTranscript('Armory four 10')).toEqual({ kind: 'log_current', reps: 10 });
    expect(parseVoiceTranscript('Armory four ten')).toEqual({ kind: 'log_current', reps: 10 });
    expect(parseVoiceTranscript('Armory did 5')).toEqual({ kind: 'log_current', reps: 5 });
    expect(parseVoiceTranscript('Armory got 8')).toEqual({ kind: 'log_current', reps: 8 });
    expect(parseVoiceTranscript('Armory hit 6')).toEqual({ kind: 'log_current', reps: 6 });
    expect(parseVoiceTranscript('Armory x 8')).toEqual({ kind: 'log_current', reps: 8 });
    expect(parseVoiceTranscript('Armory times 10')).toEqual({ kind: 'log_current', reps: 10 });
    expect(parseVoiceTranscript('Armory by 5 rpe 8.5')).toEqual({ kind: 'log_current', reps: 5, rpe: 8.5 });
    // Ensure "N reps" logs identically to "for N" across single/multi-digit, spoken numbers, RPE, armed, and noisy tails
    expect(parseVoiceTranscript('Armory 10 reps')).toEqual({ kind: 'log_current', reps: 10 });
    expect(parseVoiceTranscript('Armory ten reps')).toEqual({ kind: 'log_current', reps: 10 });
    expect(parseVoiceTranscript('Armory 12 reps')).toEqual({ kind: 'log_current', reps: 12 });
    expect(parseVoiceTranscript('Armory 15 reps')).toEqual({ kind: 'log_current', reps: 15 });
    expect(parseVoiceTranscript('Armory 8 reps')).toEqual({ kind: 'log_current', reps: 8 });
    expect(parseVoiceTranscript('Armory 1 rep')).toEqual({ kind: 'log_current', reps: 1 });
    expect(parseVoiceTranscript('Armory four reps')).toEqual({ kind: 'log_current', reps: 4 });
    expect(parseVoiceTranscript('Armory ate reps')).toEqual({ kind: 'log_current', reps: 8 });
    expect(parseVoiceTranscript('Armory, log 10 reps')).toEqual({ kind: 'log_current', reps: 10 });
    expect(parseVoiceTranscript('Armory 10 reps rpe 8.5')).toEqual({ kind: 'log_current', reps: 10, rpe: 8.5 });
    expect(parseVoiceTranscript('10 reps', { armed: true })).toEqual({ kind: 'log_current', reps: 10 });
    expect(parseVoiceTranscript('Armory 10 reps see you on the screen')).toEqual({ kind: 'log_current', reps: 10 });
    expect(parseVoiceTranscript('Armory 10 reps rpe 8.5 see you later')).toEqual({ kind: 'log_current', reps: 10, rpe: 8.5 });
    // Bare numbers without "reps" or a connector must not split digits into weight+reps
    expect(parseVoiceTranscript('Armory 10')).toBeNull();
    expect(parseVoiceTranscript('Armory 12')).toBeNull();
    expect(parseVoiceTranscript('Armory 225')).toBeNull();
    // Weight + reps combinations with/without spaces and "N reps at W"
    expect(parseVoiceTranscript('Armory 8 reps at 225')).toEqual({ kind: 'log_current', weight: 225, reps: 8 });
    expect(parseVoiceTranscript('Armory 10 reps at 185 see you later')).toEqual({ kind: 'log_current', weight: 185, reps: 10 });
    expect(parseVoiceTranscript('Armory 225 8')).toEqual({ kind: 'log_current', weight: 225, reps: 8 });
    expect(parseVoiceTranscript('Armory 225x8')).toEqual({ kind: 'log_current', weight: 225, reps: 8 });
    expect(parseVoiceTranscript('Armory 225 lbs 8')).toEqual({ kind: 'log_current', weight: 225, reps: 8 });
    // Ensure 400+ weights like "four ten for five" don't break
    expect(parseVoiceTranscript('Armory four ten for five')).toEqual({ kind: 'log_current', weight: 410, reps: 5 });

    // Natural set-completion synonyms
    expect(parseVoiceTranscript('Armory crushed it')).toEqual({ kind: 'log_current' });
    expect(parseVoiceTranscript('Armory nailed it')).toEqual({ kind: 'log_current' });
    expect(parseVoiceTranscript('Armory good set')).toEqual({ kind: 'log_current' });
    expect(parseVoiceTranscript('Armory boom')).toEqual({ kind: 'log_current' });

    // Punctuated Whisper transcripts & trailing TV/music bleed under noisy gym rooms
    expect(parseVoiceTranscript('Armory, 225 for five.')).toEqual({ kind: 'log_current', weight: 225, reps: 5 });
    expect(parseVoiceTranscript('Armory. 135. For ten!')).toEqual({ kind: 'log_current', weight: 135, reps: 10 });
    expect(parseVoiceTranscript('Armory, 22.5 for 8 rpe 8.5.')).toEqual({ kind: 'log_current', weight: 22.5, reps: 8, rpe: 8.5 });
    expect(parseVoiceTranscript('Armory 225 for 10 see you on the screen')).toEqual({ kind: 'log_current', weight: 225, reps: 10 });
    expect(parseVoiceTranscript('Armory skip rest please')).toEqual({ kind: 'rest_skip' });
    expect(parseVoiceTranscript('Armory please check thanks')).toEqual({ kind: 'log_current' });
    expect(parseVoiceTranscript('Armory done alright guys')).toEqual({ kind: 'log_current' });
    expect(parseVoiceTranscript('Armery 185 for 8')).toEqual({ kind: 'log_current', weight: 185, reps: 8 });
    expect(parseVoiceTranscript('Armory purple banana')).toBeNull();

    // Custom user variations
    const customAliases = {
      check_set: ['send it'],
      reps_only: ['knocked out #', 'pushed'],
      undo: ['my bad'],
    };
    expect(parseVoiceTranscript('Armory send it', { customAliases })).toEqual({ kind: 'log_current' });
    expect(parseVoiceTranscript('Armory knocked out 12', { customAliases })).toEqual({ kind: 'log_current', reps: 12 });
    expect(parseVoiceTranscript('Armory pushed 8', { customAliases })).toEqual({ kind: 'log_current', reps: 8 });
    expect(parseVoiceTranscript('Armory my bad', { customAliases })).toEqual({ kind: 'undo' });

    // Wake tail gating for "Didn't catch that" & concise spoken readback strings
    expect(hasCommandTailAfterWake('just chatting in the gym', 'armory', false)).toBe(false);
    expect(hasCommandTailAfterWake('Armory', 'armory', false)).toBe(false);
    expect(hasCommandTailAfterWake('Armory purple banana', 'armory', false)).toBe(true);
    expect(hasCommandTailAfterWake('purple banana', 'armory', true)).toBe(true);
    expect(stripWakePrefix('Hey Jarvis, be 15 for 6', 'hey jarvis')).toBe('be 15 for 6');
    expect(stripWakePrefix('Hey Pixel, be 15 for 6', 'hey pixel')).toBe('be 15 for 6');
    expect(stripWakePrefix('Armory, purple banana', 'armory')).toBe('purple banana');
    expect(stripWakePrefix('be 15 for 6', 'hey jarvis')).toBe('be 15 for 6');
    expect(WALLBOARD_HTML).toContain('formatVoiceBannerText');
    const scriptMatch = WALLBOARD_HTML.match(/<script>([\s\S]*)<\/script>/);
    expect(scriptMatch).toBeTruthy();
    const fnMatch = scriptMatch![1].match(/function formatVoiceBannerText[\s\S]*?\n\}/);
    expect(fnMatch).toBeTruthy();
    const formatBanner = new Function(`${fnMatch![0]}; return formatVoiceBannerText;`)() as (raw: string, wake?: string) => string;
    expect(formatBanner('Didn’t catch “Hey Pixel, be 15 for 6”', 'hey jarvis')).toBe('Didn’t catch “be 15 for 6”');
    expect(formatBanner('Didn’t catch “Hey Jarvis, be 15 for 6”', 'hey jarvis')).toBe('Didn’t catch “be 15 for 6”');
    expect(formatBanner('Didn’t catch “Armory, purple banana”', 'armory')).toBe('Didn’t catch “purple banana”');
    expect(formatBanner('✓ 1 Deadlift · 315 lb × 6', 'hey jarvis')).toBe('✓ 1 Deadlift · 315 lb × 6');

    expect(defaultReadbackForIntent({ kind: 'arm_wake' })).toBeNull();
    expect(defaultReadbackForIntent({ kind: 'log_current', reps: 10 })).toBe('For 10, got it');
    expect(defaultReadbackForIntent({ kind: 'log_current', weight: 225, reps: 8 })).toBe('225 for 8, got it');
    expect(defaultReadbackForIntent({ kind: 'log_current', weight: 225, reps: 10 }, 'locked in')).toBe('225 for 10, locked in');
    expect(defaultReadbackForIntent({ kind: 'log_current' })).toBe('Checked, got it');
    expect(defaultReadbackForIntent({ kind: 'log_current' }, 'check')).toBe('Set checked');
    expect(defaultReadbackForIntent({ kind: 'undo' })).toBe('Undid last');

    expect([...SET_CONFIRM_TAGS]).toEqual(['check', 'got it']);
    let prevTag: string | null = null;
    for (let i = 0; i < 20; i++) {
      const next = pickSetConfirmTag(prevTag);
      expect(SET_CONFIRM_TAGS).toContain(next);
      expect(next).not.toBe(prevTag);
      prevTag = next;
    }
  });
});

describe('wallboard snapshot & routing', () => {
  it('builds Lift mode with 2A up now, 2B up next, HR readiness & voice confirmation', () => {
    const exs = mkUpper1();
    exs[0].sets[0].done = true;
    exs[0].sets[1].done = true;
    const session: LiftSession = {
      id: 's1',
      name: 'Upper 1',
      routineId: null,
      eventId: null,
      startMs: 1_000_000,
      endMs: null,
      status: 'active',
      started: true,
      exs,
      rpe: null,
      bwKg: 88.5,
    };
    const settings = {
      hrMax: 180,
      recoveryHrPct: 72,
      voiceEnabled: true,
      voiceWakeWord: 'armory',
      queue: defaultQueueState(),
    };
    const now = 2_000_000;
    const snapReady = buildWallboardSnapshot({
      now,
      settings,
      unit: 'lb',
      hr: { bpm: 118, fresh: true, recentPoints: [{ at: now - 30_000, hr: 145 }, { at: now, hr: 118 }] },
      voice: { listening: true, armed: false, banner: { text: '✓ 2B Row · 100 lb × 15', kind: 'ok', atMs: now - 1000 }, cursor: null },
      cardioSnap: null,
      holdSnap: null,
      activeSession: session,
      elapsedSec: 600,
      rest: null,
      todayItems: [],
      routines: PHASE1_ROUTINES,
      exOf,
      prevOf: () => null,
    });
    expect(snapReady.mode).toBe('lift');
    expect(snapReady.hr.readiness).toBe('ready');
    expect(snapReady.hr.readyLimitBpm).toBe(130);
    expect(snapReady.hr.drop60).toBe(27);
    expect(snapReady.voice.banner?.text).toContain('100 lb');
    expect(snapReady.lift!.current!.label).toBe('2A');
    expect(snapReady.lift!.current!.note).toBe('');
    expect(snapReady.lift!.next!.label).toBe('2B');

    // Recovering state when HR > 130 and no active rest timer
    const snapRec = buildWallboardSnapshot({
      now,
      settings,
      unit: 'lb',
      hr: { bpm: 148, fresh: true, recentPoints: [{ at: now, hr: 148 }] },
      voice: { listening: true, armed: true, banner: null, cursor: null },
      cardioSnap: null,
      holdSnap: null,
      activeSession: session,
      elapsedSec: 600,
      rest: null,
      todayItems: [],
      routines: PHASE1_ROUTINES,
      exOf,
      prevOf: () => null,
    });
    expect(snapRec.hr.readiness).toBe('recovering');
    expect(snapRec.voice.armed).toBe(true);
    expect(parentHash('#/wallboard')).toBe('#/settings');
  });

  it('attaches per-set Gym Cam clip tiles (rec / saving / ready) to wallboard set rows', () => {
    const exs = mkUpper1();
    exs[0].sets[0].done = true;
    const session = {
      id: 's2', name: 'Upper 1', routineId: null, eventId: null, startMs: 1_000_000, endMs: null,
      status: 'active', started: true, exs, rpe: null, bwKg: 88.5,
    } as LiftSession;
    const ids = exs[0].sets.map((x) => x.id);
    const clipOf = (set: { id: string }) =>
      set.id === ids[0]
        ? {
            state: 'ready' as const,
            setId: set.id,
            camera: 'Rack',
            url: 'http://192.168.1.152:8766/clips/a.mp4',
            thumbUrl: 'http://192.168.1.152:8766/api/clip/thumb?lanUrl=%2Fclips%2Fa.mp4&w=360',
          }
        : set.id === ids[1]
          ? { state: 'rec' as const, setId: set.id, camera: 'Rack', liveUrl: 'http://192.168.1.152:8766/api/stream?camera=Rack%20Cam&cropped=1' }
          : null;
    const snap = buildWallboardSnapshot({
      now: 2_000_000,
      settings: { hrMax: 180, recoveryHrPct: 72, voiceEnabled: true, voiceWakeWord: 'armory', queue: defaultQueueState() },
      unit: 'lb',
      hr: { bpm: 118, fresh: true, recentPoints: [] },
      voice: { listening: true, armed: false, banner: null, cursor: null },
      clicker: { connected: true, lastSeenMs: 1_990_000, timeoutSec: 600, battPct: 27 },
      cardioSnap: null, holdSnap: null, activeSession: session, elapsedSec: 600, rest: null,
      todayItems: [], routines: PHASE1_ROUTINES, exOf, prevOf: () => null, clipOf,
    });
    expect(snap.clicker).toEqual({ connected: true, lastSeenMs: 1_990_000, timeoutSec: 600, battPct: 27 });
    const rows = snap.lift!.stage!.stations.flatMap((s) => s.sets);
    expect(rows.some((r) => r.clip?.state === 'ready' && r.clip.url?.endsWith('a.mp4') && r.clip.thumbUrl?.includes('/api/clip/thumb'))).toBe(true);
    expect(rows.some((r) => r.clip?.state === 'rec' && r.clip.liveUrl?.includes('/api/stream'))).toBe(true);
    expect(rows.filter((r) => r.clip).length).toBe(2);

    // gymCam URL builders include baseUrl and encoded camera / lanUrl
    expect(gymCam.streamUrl('Rack Cam')).toBe('http://192.168.1.152:8766/api/stream?camera=Rack%20Cam&cropped=1');
    expect(gymCam.croppedSnapshotUrl('Smith Cam', 12345)).toBe('http://192.168.1.152:8766/api/snapshot?camera=Smith%20Cam&t=12345');
    expect(gymCam.clipThumbUrl('/clips/2026-12-01/a.mp4', 360)).toBe('http://192.168.1.152:8766/api/clip/thumb?lanUrl=%2Fclips%2F2026-12-01%2Fa.mp4&w=360');

    // WALLBOARD_HTML includes clicker pill, clean halo-only set cam tiles (no text overlay or <video> in syncClips),
    // and places clipPlaceholder BEFORE the far-right wb-chk checkbox
    expect(WALLBOARD_HTML).toContain('ck-pill');
    expect(WALLBOARD_HTML).toContain('clickerPillInfo');
    expect(WALLBOARD_HTML).toContain('freezeImgToDataUrl');
    expect(WALLBOARD_HTML).toContain("html.lastIndexOf('<span class=\"wb-chk')");
    expect(WALLBOARD_HTML).not.toContain('CLIP_TAG');
    expect(WALLBOARD_HTML).not.toContain("document.createElement(live ? 'img' : 'video')");
  });
  it('builds Cardio & Standby modes cleanly', () => {
    const settings = {
      hrMax: 180,
      recoveryHrPct: 72,
      voiceEnabled: false,
      voiceWakeWord: 'armory',
      queue: defaultQueueState(),
    };
    const now = Date.UTC(2026, 10, 17, 17, 0, 0);
    const cardio = buildWallboardSnapshot({
      now,
      settings,
      unit: 'lb',
      hr: { bpm: 162, fresh: true, recentPoints: [{ at: now, hr: 162 }] },
      voice: { listening: false, armed: false, banner: null, cursor: null },
      cardioSnap: {
        title: 'Norwegian 4×4', phase: 'WORK', phaseTone: 'work', repText: 'REP 2/4',
        countdownText: '2:15', targetText: '52.5 RPM · 202 W', watts: 205, targetWatts: 202,
        rpm: 52.8, targetRpm: 52.5, elapsedSec: 720, kcal: 180, z5Sec: 210, paused: false,
      },
      holdSnap: null,
      activeSession: undefined,
      elapsedSec: 0,
      rest: null,
      todayItems: [],
      routines: PHASE1_ROUTINES,
      exOf,
      prevOf: () => null,
    });
    expect(cardio.mode).toBe('cardio');
    expect(cardio.cardio!.phase).toBe('WORK');

    const standby = buildWallboardSnapshot({
      now,
      settings,
      unit: 'lb',
      hr: { bpm: 0, fresh: false, recentPoints: [] },
      voice: { listening: false, armed: false, banner: null, cursor: null },
      cardioSnap: null,
      holdSnap: null,
      activeSession: undefined,
      elapsedSec: 0,
      rest: null,
      todayItems: [],
      routines: PHASE1_ROUTINES,
      exOf,
      prevOf: () => null,
    });
    expect(standby.mode).toBe('standby');
    expect(standby.standby!.weekLabel).toContain('Wk 1');
  });

  it('hardens WALLBOARD_HTML overflow & compact TV heights and computes 16:9 preview scaling', () => {
    expect(WALLBOARD_HTML).toMatch(/\.card\s*\{[^}]*overflow:\s*hidden/);
    expect(WALLBOARD_HTML).toMatch(/\.cur-body\s*\{[^}]*overflow:\s*hidden/);
    expect(WALLBOARD_HTML).toContain('@media (max-width:1420px)');
    expect(WALLBOARD_HTML).toContain('@media (max-height:760px)');
    expect(WALLBOARD_HTML).toContain('.ex-ss');
    expect(WALLBOARD_HTML).toContain('.ex-main');
    expect(WALLBOARD_HTML).toContain('.wb-chk');
    expect(WALLBOARD_HTML).toContain('.hr-slim');
    expect(WALLBOARD_HTML).not.toContain("' ?'");
    expect(WALLBOARD_HTML).not.toContain('SUGGESTED');
    expect(WALLBOARD_HTML).not.toContain('PARTNER');
    expect(WALLBOARD_HTML).not.toContain('Start a workout');
    expect(WALLBOARD_HTML).not.toContain('Start any workout');
    expect(WALLBOARD_HTML).not.toContain('Finish workout on your Pixel');
    expect(WALLBOARD_HTML).not.toContain('Connect Polar H10');
    expect(WALLBOARD_HTML).not.toContain('Waiting for chest strap');
    expect(WALLBOARD_HTML).not.toContain('Say “Armory close video”');
    expect(WALLBOARD_HTML).not.toContain('.note {');
    expect(WALLBOARD_HTML).toContain('connectSse');
    expect(WALLBOARD_HTML).toContain('scheduleSynced === false');

    expect(TV_W).toBe(1600);
    expect(TV_H).toBe(900);

    const inlineFit = computeTvPreviewFit(360, 0, false);
    expect(inlineFit.rotated).toBe(false);
    expect(inlineFit.scale).toBeCloseTo(360 / 1600, 5);
    expect(inlineFit.boxW).toBe(360);
    expect(inlineFit.boxH).toBe(203);

    const portraitFs = computeTvPreviewFit(412, 915, true);
    expect(portraitFs.rotated).toBe(true);
    expect(portraitFs.scale).toBeCloseTo((412 - 20) / 900, 5);
    expect(portraitFs.boxW).toBe(392);
    expect(portraitFs.boxH).toBe(697);

    const landscapeFs = computeTvPreviewFit(915, 412, true);
    expect(landscapeFs.rotated).toBe(false);
    expect(landscapeFs.scale).toBeCloseTo((412 - 48) / 900, 5);
  });

  it('provides week-aware RPE/rep prescriptions (zero RIR/cues) and builds single vs superset cockpit stages', () => {
    expect(prescriptionFor(exOf('seated-dumbbell-shoulder-press'), 1).rpeTarget).toBe('RPE 7');
    expect(prescriptionFor(exOf('seated-dumbbell-shoulder-press'), 2)).toEqual({
      repTarget: '8–10 reps',
      rpeTarget: 'RPE 7.5',
      sampleRep: 10,
    });
    expect(prescriptionFor(exOf('triceps-isometric-hold'), 3).rpeTarget).toBe('RPE 5');
    expect(prescriptionFor(exOf('cable-triceps-pushdown'), 4)).toEqual({
      repTarget: '12–15 reps',
      rpeTarget: 'RPE 7–7.5',
      sampleRep: 12,
    });
    expect(prescriptionFor(exOf('low-bar-squat'), 4)).toEqual({
      repTarget: '6–8 reps',
      rpeTarget: 'RPE 8',
      sampleRep: 8,
    });
    expect(prescriptionFor(exOf('dumbbell-curl'), 2)).toEqual({
      repTarget: '10–12 reps',
      rpeTarget: 'RPE 8',
      sampleRep: 12,
    });

    const now = 3_000_000;
    const settings = {
      hrMax: 180,
      recoveryHrPct: 72,
      voiceEnabled: true,
      voiceWakeWord: 'armory',
      queue: defaultQueueState(),
    };

    // 1. Straight-set single stage (Triceps Iso Primer) with On-Deck superset pair 2A + 2B
    const singleExs = mkUpper1();
    const singleSession: LiftSession = {
      id: 's_single',
      name: 'Upper 1',
      routineId: null,
      eventId: null,
      startMs: 1_000_000,
      endMs: null,
      status: 'active',
      started: false,
      exs: singleExs,
      rpe: null,
      bwKg: 88.5,
    };
    const singleSnap = buildWallboardSnapshot({
      now,
      settings,
      unit: 'lb',
      hr: { bpm: 92, fresh: true, recentPoints: [{ at: now, hr: 92 }] },
      voice: { listening: true, armed: false, banner: null, cursor: null },
      cardioSnap: null,
      holdSnap: null,
      activeSession: singleSession,
      elapsedSec: 0,
      rest: null,
      todayItems: [],
      routines: PHASE1_ROUTINES,
      exOf,
      prevOf: () => null,
    });
    expect(JSON.stringify(singleSnap)).not.toContain('RIR');
    const stSingle = singleSnap.lift!.stage!;
    expect(stSingle.kind).toBe('single');
    expect(stSingle.stations).toHaveLength(1);
    expect(stSingle.stations[0].label).toBe('1');
    expect(stSingle.stations[0].voiceHint!.chips.map((c) => c.say)).toEqual([
      '"Armory, start hold"',
      '"Armory, Done!"',
    ]);
    expect(stSingle.onDeck!.isSuperset).toBe(true);
    expect(stSingle.onDeck!.label).toBe('2A + 2B');

    // 2. Superset shared workspace (2A + 2B) with distinct delta voice chips & deeper ghost state
    const ssExs = mkUpper1();
    ssExs[0].sets.forEach((s) => { s.done = true; });
    ssExs[1].sets.forEach((s) => { s.wAuto = true; s.rAuto = true; });
    ssExs[2].sets.forEach((s) => { s.wAuto = true; s.rAuto = true; });
    const ssSession: LiftSession = { ...singleSession, id: 's_ss', started: true, exs: ssExs };
    const ssSnap = buildWallboardSnapshot({
      now,
      settings,
      unit: 'lb',
      hr: { bpm: 120, fresh: true, recentPoints: [{ at: now, hr: 120 }] },
      voice: { listening: true, armed: false, banner: null, cursor: null },
      cardioSnap: null,
      holdSnap: null,
      activeSession: ssSession,
      elapsedSec: 240,
      rest: null,
      todayItems: [],
      routines: PHASE1_ROUTINES,
      exOf,
      prevOf: () => null,
    });
    expect(JSON.stringify(ssSnap)).not.toContain('RIR');
    const stSs = ssSnap.lift!.stage!;
    expect(stSs.kind).toBe('superset');
    expect(stSs.stations).toHaveLength(2);
    expect(stSs.stations[0].isActive).toBe(true);
    expect(stSs.stations[0].voiceHint!.chips.map((c) => c.say)).toEqual([
      '"Armory, Done!"',
      '"Armory, for 9"',
      '"Armory, 230 for 8"',
    ]);
    expect(stSs.stations[0].sets[0].state).toBe('active');
    expect(stSs.stations[0].sets[0].isGhost).toBe(true);
    expect(stSs.stations[1].isActive).toBe(false);
    expect(stSs.stations[1].voiceHint).toBeNull();
    expect(stSs.stations[1].sets[0].state).toBe('queued');
    expect(stSs.stations[1].sets[0].isGhost).toBe(true);

    // 3. Blank un-prefilled weighted exercise shows single clean prompt & never suggests "done"
    const blankExs: SessionEx[] = [
      { uid: 'b_ohp', exId: 'seated-dumbbell-shoulder-press', sets: [mkSet(null, null), mkSet(null, null)] },
    ];
    const blankSession: LiftSession = { ...singleSession, id: 's_blank', exs: blankExs };
    const blankSnap = buildWallboardSnapshot({
      now,
      settings,
      unit: 'lb',
      hr: { bpm: 112, fresh: true, recentPoints: [] },
      voice: { listening: true, armed: false, banner: null, cursor: null },
      cardioSnap: null,
      holdSnap: null,
      activeSession: blankSession,
      elapsedSec: 30,
      rest: null,
      todayItems: [],
      routines: PHASE1_ROUTINES,
      exOf,
      prevOf: () => null,
    });
    const blankStation = blankSnap.lift!.stage!.stations[0];
    expect(blankStation.sets[0].weightVal).toBe('');
    expect(blankStation.sets[0].repsVal).toBe('');
    expect(blankStation.sets[0].isGhost).toBe(false);
    expect(blankStation.voiceHint!.chips.map((c) => c.say)).toEqual([
      '"Armory, 50 for 10"',
    ]);
    expect(blankStation.voiceHint!.chips.some((c) => /done/i.test(c.say))).toBe(false);
  });

  it('resolves Universal ExerciseRx across RPE, % 1RM, and fixed/ramp setsRx in exercises & Wallboard 2-line roadmap', () => {
    const squat = exOf('low-bar-squat');
    const bench = exOf('barbell-bench-press');
    const ohp = exOf('seated-dumbbell-shoulder-press');

    // 1. RPE mode
    const rpeRx = resolvePrescription(ohp, { rx: { reps: '8–10', rpe: 7.5 }, sets: 3, unit: 'lb' });
    expect(rpeRx.repTarget).toBe('8–10 reps');
    expect(rpeRx.rpeTarget).toBe('RPE 7.5');
    expect(rpeRx.roadmapLine).toBe('3 × 8–10 · RPE 7.5');
    expect(rpeRx.prescribedSets).toBeNull();

    // 2. Percentage mode (75% of 420 lb = 315 lb x 12)
    const pctSe = buildExercise('barbell-bench-press', 3, null, false, 0, {
      rx: { pct: 75, reps: 12 },
      ex: bench,
      base1RmKg: 420 * KG_PER_LB,
      unit: 'lb',
    });
    expect(pctSe.rx).toEqual({ pct: 75, reps: 12 });
    expect(pctSe.sets).toHaveLength(3);
    expect(Math.round((pctSe.sets[0].w ?? 0) / KG_PER_LB)).toBe(315);
    expect(pctSe.sets[0].r).toBe(12);
    expect(pctSe.sets[0].wAuto).toBe(true);
    expect(pctSe.sets[0].rAuto).toBe(true);

    // 3. Fixed/ramp setsRx mode (275x5, 295x5, 315x12)
    const rampRx = {
      setsRx: [
        { loadLb: 275, reps: 5 },
        { loadLb: 295, reps: 5 },
        { loadLb: 315, reps: 12 },
      ],
    };
    const rampSe = buildExercise('low-bar-squat', 3, null, false, 1, { rx: rampRx, ex: squat, unit: 'lb' });
    expect(rampSe.sets.map((s) => [Math.round((s.w ?? 0) / KG_PER_LB), s.r])).toEqual([
      [275, 5],
      [295, 5],
      [315, 12],
    ]);

    // 4. Right-column 2-line Wallboard roadmap shows completed, RPE, %, and ramp sets from 0:00
    const completedOhp = buildExercise('seated-dumbbell-shoulder-press', 2, null, false, 2, {
      rx: { reps: '8–10', rpe: 7.5 },
      ex: ohp,
      unit: 'lb',
    });
    completedOhp.sets[0] = { ...completedOhp.sets[0], w: 55 * KG_PER_LB, r: 10, done: true, wAuto: false, rAuto: false };
    completedOhp.sets[1] = { ...completedOhp.sets[1], w: 55 * KG_PER_LB, r: 10, done: true, wAuto: false, rAuto: false };

    const pendingRpe = buildExercise('seated-dumbbell-shoulder-press', 3, null, false, 3, {
      rx: { reps: '8–10', rpe: 7.5 },
      ex: ohp,
      unit: 'lb',
    });

    const snap = buildWallboardSnapshot({
      now: 4_000_000,
      settings: {
        hrMax: 180,
        recoveryHrPct: 72,
        voiceEnabled: true,
        voiceWakeWord: 'armory',
        queue: defaultQueueState(),
      },
      unit: 'lb',
      hr: { bpm: 110, fresh: true, recentPoints: [] },
      voice: { listening: true, armed: false, banner: null, cursor: null },
      cardioSnap: null,
      holdSnap: null,
      activeSession: {
        id: 's_rx',
        name: 'Upper / Power Mix',
        routineId: null,
        eventId: null,
        startMs: 3_500_000,
        endMs: null,
        status: 'active',
        started: true,
        exs: [pctSe, rampSe, completedOhp, pendingRpe],
        rpe: null,
        bwKg: 88.5,
      },
      elapsedSec: 120,
      rest: null,
      todayItems: [],
      routines: PHASE1_ROUTINES,
      exOf,
      e1rmOf: (id) => (id === 'barbell-bench-press' ? 420 * KG_PER_LB : null),
      prevOf: () => null,
    });

    const roadmap = snap.lift!.exercises;
    expect(roadmap[0].isPrescribedLoad).toBe(true);
    expect(roadmap[0].subText).toBe('3 × 12 @ 315 lb (75%)');
    expect(roadmap[1].isPrescribedLoad).toBe(true);
    expect(roadmap[1].subText).toBe('275×5 · 295×5 · 315×12 lb');
    expect(roadmap[2].isDone).toBe(true);
    expect(roadmap[2].subText).toBe('2×10 @ 55 lb');
    expect(roadmap[3].isPrescribedLoad).toBe(false);
    expect(roadmap[3].subText).toBe('3 × 8–10 · RPE 7.5');
    expect(JSON.stringify(snap)).not.toContain('RIR');
  });

  it('detects active workout transitions cleanly for OptiPlex relay and supports dual-mount WALLBOARD_HTML paths', () => {
    expect(WALLBOARD_HTML).toContain("wbUrl('/state')");
    expect(WALLBOARD_HTML).toContain("wbUrl('/events')");
    expect(WALLBOARD_HTML).toContain("location.pathname.endsWith('/wallboard')");
    expect(WALLBOARD_HTML).toContain('<div class="top-mid">\' + banner + \'</div>');
    expect(WALLBOARD_HTML).not.toContain("</div>' + banner + main");
    expect(WALLBOARD_HTML).toContain("'READY · LIFT'");
    expect(WALLBOARD_HTML).toContain("'LIVE · LIFT · '");

    const standby = buildWallboardSnapshot({
      now: 1_000,
      settings: { hrMax: 180, recoveryHrPct: 72, voiceEnabled: false, voiceWakeWord: 'armory', queue: defaultQueueState() },
      unit: 'lb',
      hr: { bpm: 0, fresh: false, recentPoints: [] },
      voice: { listening: false, armed: false, banner: null, cursor: null },
      cardioSnap: null,
      holdSnap: null,
      activeSession: undefined,
      elapsedSec: 0,
      rest: null,
      todayItems: [],
      routines: PHASE1_ROUTINES,
      exOf,
      prevOf: () => null,
    });
    expect(isWallboardWorkoutActive(standby)).toBe(false);

    const previewLift = buildWallboardSnapshot({
      now: 1_000,
      settings: { hrMax: 180, recoveryHrPct: 72, voiceEnabled: false, voiceWakeWord: 'armory', queue: defaultQueueState() },
      unit: 'lb',
      hr: { bpm: 0, fresh: false, recentPoints: [] },
      voice: { listening: false, armed: false, banner: null, cursor: null },
      cardioSnap: null,
      holdSnap: null,
      activeSession: { id: 'p1', name: 'Upper 1', routineId: null, eventId: null, startMs: 1_000, endMs: null, status: 'active', started: false, exs: mkUpper1(), rpe: null, bwKg: 88.5 },
      elapsedSec: 0,
      rest: null,
      todayItems: [],
      routines: PHASE1_ROUTINES,
      exOf,
      prevOf: () => null,
    });
    expect(isWallboardWorkoutActive(previewLift)).toBe(false);
    expect(isWallboardPassiveMirror(previewLift)).toBe(true);

    const activeLift = { ...previewLift, lift: { ...previewLift.lift!, started: true, paused: false } };
    expect(isWallboardWorkoutActive(activeLift)).toBe(true);
    expect(isWallboardPassiveMirror(activeLift)).toBe(false);

    const pausedLift = { ...previewLift, lift: { ...previewLift.lift!, started: true, paused: true } };
    expect(isWallboardWorkoutActive(pausedLift)).toBe(false);
    expect(isWallboardPassiveMirror(pausedLift)).toBe(false);

    const standbyReplay = {
      ...standby,
      replay: {
        id: 'r1', url: 'http://192.168.1.152:8766/clips/a.mp4', title: 'Squat', subtitle: 'Set 1',
        camera: 'Rack', rate: 1, trimStartSec: 0, trimEndSec: 10, startedAtMs: 1_000, expiresAtMs: 20_000,
      },
    };
    expect(isWallboardWorkoutActive(standbyReplay)).toBe(false);
    expect(isWallboardPassiveMirror(standbyReplay)).toBe(true);

    const activeCardio = {
      ...standby,
      mode: 'cardio' as const,
      cardio: {
        title: 'AirBike Z2', phase: 'STEADY', phaseTone: 'work' as const, repText: '1/1',
        countdownText: '25:00', targetText: '129 W', watts: 129, targetWatts: 129,
        rpm: 50, targetRpm: 50, elapsedSec: 30, kcal: 5, z5Sec: 0, paused: false,
      },
    };
    expect(isWallboardWorkoutActive(activeCardio)).toBe(true);
    expect(isWallboardWorkoutActive({ ...activeCardio, cardio: { ...activeCardio.cardio, paused: true } })).toBe(false);

    const sessId = 'wb_preview_open_test';
    const unstartedSess: LiftSession = {
      id: sessId,
      name: 'Lower 2',
      routineId: null,
      eventId: null,
      startMs: 1_000,
      endMs: null,
      status: 'active',
      started: false,
      exs: mkUpper1(),
      rpe: null,
      bwKg: 88.5,
    };
    lifts.sessions.set(sessId, unstartedSess);
    try {
      voice.setLiftScreenMounted(true);
      const mountedUnstarted = buildWallboardState(2_000);
      expect(mountedUnstarted.mode).toBe('lift');
      expect(mountedUnstarted.lift?.started).toBe(false);
      expect(isWallboardWorkoutActive(mountedUnstarted)).toBe(false);
      expect(isWallboardPassiveMirror(mountedUnstarted)).toBe(true);

      voice.setLiftScreenMounted(false);
      const unmountedUnstarted = buildWallboardState(3_000);
      expect(unmountedUnstarted.mode).toBe('standby');
      expect(isWallboardWorkoutActive(unmountedUnstarted)).toBe(false);
      expect(isWallboardPassiveMirror(unmountedUnstarted)).toBe(false);

      unstartedSess.started = true;
      const unmountedStarted = buildWallboardState(4_000);
      expect(unmountedStarted.mode).toBe('lift');
      expect(unmountedStarted.lift?.started).toBe(true);
      expect(isWallboardWorkoutActive(unmountedStarted)).toBe(true);
      expect(isWallboardPassiveMirror(unmountedStarted)).toBe(false);
    } finally {
      voice.setLiftScreenMounted(false);
      lifts.sessions.delete(sessId);
    }

    // Background auto-wake suppression: stale unmonitored backgrounded workout stays asleep,
    // while foreground, freshly started, HR-monitored, or active-rest workouts still auto-wake.
    const staleBgLift = {
      ...activeLift,
      hr: { ...activeLift.hr, fresh: false },
      lift: { ...activeLift.lift!, elapsedSec: 1500, sinceLastSetSec: 1500, rest: { ...activeLift.lift!.rest, active: false }, hold: null },
    };
    expect(shouldSuppressBackgroundAutoWake(staleBgLift, true)).toBe(true);
    expect(shouldSuppressBackgroundAutoWake(staleBgLift, false)).toBe(false);
    expect(shouldSuppressBackgroundAutoWake({ ...staleBgLift, lift: { ...staleBgLift.lift!, elapsedSec: 5, sinceLastSetSec: null } }, true)).toBe(false);
    expect(shouldSuppressBackgroundAutoWake({ ...staleBgLift, hr: { ...staleBgLift.hr, fresh: true } }, true)).toBe(false);
    expect(shouldSuppressBackgroundAutoWake({ ...staleBgLift, lift: { ...staleBgLift.lift!, rest: { ...staleBgLift.lift!.rest, active: true } } }, true)).toBe(false);
  });

  it('tracks since-last-set timer, Wallboard TV replay snapshots & expiry, Drive fallback suppression, and v0.70 voice intents', () => {
    const sess: LiftSession = {
      id: 's_v70',
      name: 'Upper 1',
      routineId: null,
      eventId: null,
      startMs: 100_000,
      endMs: null,
      status: 'active',
      started: true,
      exs: mkUpper1(),
      rpe: null,
      bwKg: 88.5,
    };
    expect(secondsSinceLastSet(sess, 120_000)).toBeNull();

    sess.exs[0].sets[0] = { ...sess.exs[0].sets[0], done: true, at: 150_000 };
    expect(secondsSinceLastSet(sess, 195_500)).toBe(45);

    sess.exs[0].sets[1] = { ...sess.exs[0].sets[1], done: true, at: 210_000 };
    expect(secondsSinceLastSet(sess, 212_000)).toBe(2);

    expect(secondsSinceLastSet({ ...sess, pausedAt: 220_000 }, 999_000)).toBe(10);
    expect(secondsSinceLastSet({ ...sess, endMs: 250_000 }, 300_000)).toBeNull();

    expect(driveUrlFor({ fileName: 'Squat_Set1.mp4', source: 'gymcam' })).toBe('https://drive.google.com/drive/search?q=Squat_Set1.mp4');
    expect(driveUrlFor({ fileName: 'Squat_Set1.mp4', source: 'gymcam', uri: 'https://drive.google.com/file/d/direct123/view' })).toBe('https://drive.google.com/file/d/direct123/view');

    const replaySnap: WallboardReplayState = {
      id: 'v1',
      url: 'http://192.168.1.152:8766/api/clip/Squat_Set1.mp4',
      title: 'Barbell Bench Press',
      subtitle: 'Set 2 · Rack Cam',
      camera: 'Rack Cam',
      rate: 0.5,
      trimStartSec: 4.5,
      trimEndSec: 18.2,
      startedAtMs: 210_000,
      expiresAtMs: 250_000,
    };
    const wbActive = buildWallboardSnapshot({
      now: 225_000,
      settings: { hrMax: 180, recoveryHrPct: 72, voiceEnabled: true, voiceWakeWord: 'armory', queue: defaultQueueState() },
      unit: 'lb',
      hr: { bpm: 132, fresh: true, recentPoints: [] },
      voice: { listening: true, armed: false, banner: null, cursor: null },
      cardioSnap: null,
      holdSnap: null,
      replaySnap,
      activeSession: sess,
      elapsedSec: 125,
      rest: null,
      todayItems: [],
      routines: PHASE1_ROUTINES,
      exOf,
      prevOf: () => null,
    });
    expect(wbActive.lift?.sinceLastSetSec).toBe(15);
    expect(wbActive.replay).toEqual(replaySnap);
    expect(WALLBOARD_HTML).toContain('SINCE LAST SET');
    expect(WALLBOARD_HTML).toContain('id="wbReplay"');
    expect(WALLBOARD_HTML).toContain('id="wbRepVidB"');
    expect(WALLBOARD_HTML).toContain('id="wbRepRefLine"');
    expect(WALLBOARD_HTML).toContain('applyDualCompareFrame');
    expect(WALLBOARD_HTML).toContain('replayPaused');
    expect(WALLBOARD_HTML).toContain('.wb-replay.dual');

    const cmpSnap: WallboardReplayState = {
      ...replaySnap,
      id: 'cmp_1_2',
      compare: {
        url: 'http://192.168.1.152:8766/clips/pr.mp4',
        title: '5RM PR · 225 lb × 5',
        subtitle: 'Nov 12 · Rack',
        camera: 'Rack Cam',
        trimStartSec: 1.5,
        trimEndSec: 14,
        offsetSec: 0,
        anchorA: 4.2,
        anchorB: 5.5,
        paused: true,
        refLinePct: 58.5,
        rev: 3,
      },
    };
    const wbDual = buildWallboardSnapshot({
      now: 225_000,
      settings: { hrMax: 180, recoveryHrPct: 72, voiceEnabled: true, voiceWakeWord: 'armory', queue: defaultQueueState() },
      unit: 'lb',
      hr: { bpm: 132, fresh: true, recentPoints: [] },
      voice: { listening: true, armed: false, banner: null, cursor: null },
      cardioSnap: null,
      holdSnap: null,
      replaySnap: cmpSnap,
      activeSession: sess,
      elapsedSec: 125,
      rest: null,
      todayItems: [],
      routines: PHASE1_ROUTINES,
      exOf,
      prevOf: () => null,
    });
    expect(wbDual.replay?.compare?.url).toBe('http://192.168.1.152:8766/clips/pr.mp4');
    expect(wbDual.replay?.compare?.paused).toBe(true);
    expect(wbDual.replay?.compare?.refLinePct).toBe(58.5);
    expect(wbDual.replay?.compare?.rev).toBe(3);

    const wbExpired = buildWallboardSnapshot({
      now: 255_000,
      settings: { hrMax: 180, recoveryHrPct: 72, voiceEnabled: true, voiceWakeWord: 'armory', queue: defaultQueueState() },
      unit: 'lb',
      hr: { bpm: 132, fresh: true, recentPoints: [] },
      voice: { listening: true, armed: false, banner: null, cursor: null },
      cardioSnap: null,
      holdSnap: null,
      replaySnap,
      activeSession: sess,
      elapsedSec: 155,
      rest: null,
      todayItems: [],
      routines: PHASE1_ROUTINES,
      exOf,
      prevOf: () => null,
    });
    expect(wbExpired.replay).toBeUndefined();

    expect(parseVoiceTranscript('Armory replay')).toEqual({ kind: 'wb_replay' });
    expect(parseVoiceTranscript('Armory replay slow')).toEqual({ kind: 'wb_replay', slow: true });
    expect(parseVoiceTranscript('Armory play set 2')).toEqual({ kind: 'wb_replay', setNum: 2 });
    expect(parseVoiceTranscript('Armory play bench set three slow mo')).toEqual({ kind: 'wb_replay', exQuery: 'bench', setNum: 3, slow: true });
    expect(parseVoiceTranscript('Armory switch views')).toEqual({ kind: 'wb_switch_view' });
    expect(parseVoiceTranscript('Armory switch view')).toEqual({ kind: 'wb_switch_view' });
    expect(parseVoiceTranscript('Armory next view')).toEqual({ kind: 'wb_switch_view' });
    expect(parseVoiceTranscript('Armory other view')).toEqual({ kind: 'wb_switch_view' });
    expect(parseVoiceTranscript('Armory switch angles')).toEqual({ kind: 'wb_switch_view' });
    expect(parseVoiceTranscript('Armory switch camera')).toEqual({ kind: 'wb_switch_view' });
    expect(parseVoiceTranscript('Armory switch to next view')).toEqual({ kind: 'wb_switch_view' });
    expect(parseVoiceTranscript('Armory switch views alright guys')).toEqual({ kind: 'wb_switch_view' });
    expect(parseVoiceTranscript('Armory switch to bench')).toEqual({ kind: 'jump_ex', target: 'bench' });
    expect(parseVoiceTranscript('Armory close video')).toEqual({ kind: 'wb_close_replay' });
    expect(parseVoiceTranscript('Armory cancel playback')).toEqual({ kind: 'wb_close_replay' });
    expect(parseVoiceTranscript('Armory stop playback')).toEqual({ kind: 'wb_close_replay' });
    expect(parseVoiceTranscript('stop the playback', { armed: true })).toEqual({ kind: 'wb_close_replay' });
    for (const verb of ['cancel', 'stop', 'close', 'end', 'exit', 'hide', 'dismiss', 'kill']) {
      for (const noun of ['playback', 'play back', 'video', 'replay', 'clip', 'tv']) {
        expect(parseVoiceTranscript('Armory ' + verb + ' ' + noun), verb + ' ' + noun).toEqual({ kind: 'wb_close_replay' });
        expect(parseVoiceTranscript(verb + ' the ' + noun, { armed: true }), verb + ' the ' + noun).toEqual({ kind: 'wb_close_replay' });
      }
    }
    expect(parseVoiceTranscript('Armory stop playback please')).toEqual({ kind: 'wb_close_replay' });
    expect(parseVoiceTranscript('Armory cancel')).toEqual({ kind: 'cancel_listen' });
    expect(parseVoiceTranscript('Armory guest record')).toEqual({ kind: 'cam_guest' });
    expect(parseVoiceTranscript('Armory guest smith')).toEqual({ kind: 'cam_guest', camera: 'Smith Cam' });
    expect(parseVoiceTranscript('Armory guest fly')).toEqual({ kind: 'cam_guest', camera: 'Fly Machine Cam' });
    expect(defaultReadbackForIntent({ kind: 'wb_replay', slow: true })).toBe('Replaying slow motion on TV');
    expect(defaultReadbackForIntent({ kind: 'wb_switch_view' })).toBe('Switching views');
    expect(voiceIntentKey({ kind: 'wb_switch_view' })).toBe('wb_switch_view');
    expect(defaultReadbackForIntent({ kind: 'wb_close_replay' })).toBe('Closing video');
    expect(defaultReadbackForIntent({ kind: 'cam_arm' })).toBe('Recording');
    expect(defaultReadbackForIntent({ kind: 'cam_arm', camera: 'Rack Cam' })).toBe('Recording Rack');
    expect(defaultReadbackForIntent({ kind: 'cam_guest' })).toBe('Guest recording');
    expect(defaultReadbackForIntent({ kind: 'cam_guest', camera: 'Smith Cam' })).toBe('Guest camera Smith');

    expect(DEFAULTS.gymCamBuddyMode).toBe(false);
    expect(parseVoiceTranscript('Armory buddy mode on')).toEqual({ kind: 'buddy_mode', on: true });
    expect(parseVoiceTranscript('Armory enable buddy mode')).toEqual({ kind: 'buddy_mode', on: true });
    expect(parseVoiceTranscript('Armory lifting with a buddy')).toEqual({ kind: 'buddy_mode', on: true });
    expect(parseVoiceTranscript('Armory buddy mode off')).toEqual({ kind: 'buddy_mode', on: false });
    expect(parseVoiceTranscript('Armory solo mode')).toEqual({ kind: 'buddy_mode', on: false });
    expect(parseVoiceTranscript('Armory buddy mode')).toEqual({ kind: 'buddy_mode' });
    expect(parseVoiceTranscript('Armory toggle buddy mode')).toEqual({ kind: 'buddy_mode' });
    expect(defaultReadbackForIntent({ kind: 'buddy_mode', on: true })).toBe('Buddy mode on');
    expect(defaultReadbackForIntent({ kind: 'buddy_mode', on: false })).toBe('Buddy mode off');
    expect(defaultReadbackForIntent({ kind: 'buddy_mode' })).toBe('Buddy mode toggled');
  });

  it('defaults to Room Mic ON + Phone Mic OFF, runs one-time migration cleanly, and reflects Room Mic ready on Wallboard', () => {
    expect(DEFAULTS.voiceRoomEnabled).toBe(true);
    expect(DEFAULTS.voiceEnabled).toBe(false);

    const store = new Map<string, string>();
    const memStorage = {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => { store.set(k, v); },
    };

    const existing = { ...DEFAULTS, voiceEnabled: true, voiceRoomEnabled: false };
    const first = migrateRoomVoiceDefault(existing, memStorage);
    expect(first.migrated).toBe(true);
    expect(first.settings.voiceEnabled).toBe(false);
    expect(first.settings.voiceRoomEnabled).toBe(true);
    expect(memStorage.getItem(ROOM_VOICE_MIG_KEY)).toBe('1');

    // Subsequent launches do NOT override explicit user toggle once migration key is set
    const reEnabled = { ...first.settings, voiceEnabled: true };
    const second = migrateRoomVoiceDefault(reEnabled, memStorage);
    expect(second.migrated).toBe(false);
    expect(second.settings.voiceEnabled).toBe(true);

    const now = 5_000_000;
    const roomSess: LiftSession = {
      id: 's_room',
      name: 'Upper 1',
      routineId: null,
      eventId: null,
      startMs: now - 60_000,
      endMs: null,
      status: 'active',
      started: true,
      exs: mkUpper1(),
      rpe: null,
      bwKg: 88.5,
    };
    const wbRoom = buildWallboardSnapshot({
      now,
      settings: {
        hrMax: 180,
        recoveryHrPct: 72,
        voiceEnabled: false,
        voiceRoomEnabled: true,
        voiceWakeWord: 'armory',
        queue: defaultQueueState(),
      },
      unit: 'lb',
      hr: { bpm: 112, fresh: true, recentPoints: [] },
      voice: { listening: true, armed: false, banner: null, cursor: null },
      cardioSnap: null,
      holdSnap: null,
      activeSession: roomSess,
      elapsedSec: 60,
      rest: null,
      todayItems: [],
      routines: PHASE1_ROUTINES,
      exOf,
      prevOf: () => null,
    });
    expect(wbRoom.voice.enabled).toBe(true);
    expect(wbRoom.voice.listening).toBe(true);
    expect(wbRoom.lift!.stage!.stations[0].voiceHint!.micState).toBe('ready');
    expect(DEFAULTS.voiceAbCompare).toBe(false);

    // Every guided shootout phrase parses cleanly to its canonical expectedIntentKey
    expect(AB_SHOOTOUT_PHRASES).toHaveLength(10);
    for (const item of AB_SHOOTOUT_PHRASES) {
      const parsed = parseVoiceTranscript(item.phrase);
      expect(voiceIntentKey(parsed)).toBe(item.expectedIntentKey);
      expect(voiceTokenMatchPct(item.phrase, item.phrase)).toBe(100);
    }
    expect(voiceTokenMatchPct('armory two twenty five for eight', 'Armory 225 for 8')).toBe(100);
    expect(voiceTokenMatchPct('armory skip rest', 'Armory next exercise')).toBeLessThan(60);
  });
});

describe('Wave 2 Wallboard & Voice bounds hardening', () => {
  it('compiles WALLBOARD_HTML inline script cleanly and includes the stale stream watchdog', () => {
    const match = WALLBOARD_HTML.match(/<script>([\s\S]*?)<\/script>/);
    expect(match).not.toBeNull();
    expect(() => new Function(match![1])).not.toThrow();
    expect(WALLBOARD_HTML).toContain('replayLoading');
    expect(WALLBOARD_HTML).toContain("VIEW ' + replayMeta.viewIndex");
    expect(WALLBOARD_HTML).toContain('staleBanner');
    expect(WALLBOARD_HTML).toContain('PHONE IN BACKGROUND');
    expect(WALLBOARD_HTML).not.toMatch(/\.stale-banner\s*\{[^}]*position\s*:\s*fixed/);
  });

  it('populates Standby completedItems & nextUp instead of Rest Day after finishing today, and includes camera REC halo state', () => {
    const now = new Date(2026, 10, 25, 19, 40, 0).getTime(); // Wed Nov 25, 2026 (restDay = 0 Sun)
    const doneLower1: LiftSession = {
      id: 'done_l1',
      name: 'Lower 1',
      routineId: 'day-lower-1',
      eventId: null,
      startMs: new Date(2026, 10, 25, 18, 35, 0).getTime(),
      endMs: new Date(2026, 10, 25, 19, 32, 0).getTime(),
      status: 'done',
      started: true,
      exs: [
        { uid: 'sq', exId: 'low-bar-squat', sets: [mkSet(225, 8, { done: true }), mkSet(225, 8, { done: true })] },
      ],
      rpe: 8,
      bwKg: 88.5,
    };
    const settings = {
      hrMax: 180,
      recoveryHrPct: 72,
      voiceEnabled: false,
      voiceWakeWord: 'armory',
      restDay: 0,
      queue: {
        ...defaultQueueState(),
        stepIndex: 1,
        stagedDate: '2026-11-26',
      },
    };
    const sbDone = buildWallboardSnapshot({
      now,
      settings,
      unit: 'lb',
      hr: { bpm: 0, fresh: false, recentPoints: [] },
      voice: { listening: false, armed: false, banner: null, cursor: null },
      cardioSnap: null,
      holdSnap: null,
      activeSession: undefined,
      elapsedSec: 0,
      rest: null,
      todayItems: [],
      finishedTodayLifts: [doneLower1],
      routines: PHASE1_ROUTINES,
      exOf,
      prevOf: () => null,
    });
    expect(sbDone.mode).toBe('standby');
    expect(sbDone.standby!.isRestDay).toBe(false);
    expect(sbDone.standby!.completedItems).toHaveLength(1);
    expect(sbDone.standby!.completedItems![0].title).toBe('Lower 1');
    expect(sbDone.standby!.completedItems![0].equipmentLabel).toBe('Strength');
    expect(sbDone.standby!.completedItems![0].summary).toContain('2 sets');
    expect(sbDone.standby!.nextUp).toEqual({ title: 'Day 2 — Upper 1 + Z5 #1', dateLabel: 'Tomorrow' });
    // 7-day upcomingDays standby projection lets OptiPlex auto-roll over at midnight without Pixel open
    expect(Object.keys(sbDone.standby!.upcomingDays ?? {})).toHaveLength(7);
    expect(sbDone.standby!.upcomingDays!['2026-11-26'].isRestDay).toBe(false);
    expect(sbDone.standby!.upcomingDays!['2026-11-26'].todayItems.length).toBeGreaterThan(0);
    expect(sbDone.standby!.upcomingDays!['2026-11-29'].isRestDay).toBe(true);
    expect(sbDone.standby!.upcomingDays!['2026-11-29'].todayItems).toHaveLength(0);
    expect(WALLBOARD_HTML).toContain('__WB_HTML_VER');

    // True Sunday rest day sets isRestDay: true and empty completedItems
    const sunNow = new Date(2026, 10, 29, 10, 0, 0).getTime(); // Sun Nov 29, 2026
    const sbRest = buildWallboardSnapshot({
      now: sunNow,
      settings,
      unit: 'lb',
      hr: { bpm: 0, fresh: false, recentPoints: [] },
      voice: { listening: false, armed: false, banner: null, cursor: null },
      cardioSnap: null,
      holdSnap: null,
      activeSession: undefined,
      elapsedSec: 0,
      rest: null,
      todayItems: [],
      finishedTodayLifts: [doneLower1],
      routines: PHASE1_ROUTINES,
      exOf,
      prevOf: () => null,
    });
    expect(sbRest.standby!.isRestDay).toBe(true);
    expect(sbRest.standby!.completedItems).toHaveLength(0);

    // Active camera recording passes through camera state & WALLBOARD_HTML includes rec-halo + TODAY COMPLETE
    const sessRec: LiftSession = { ...doneLower1, id: 'act_rec', status: 'active', endMs: null };
    const wbRec = buildWallboardSnapshot({
      now,
      settings,
      unit: 'lb',
      hr: { bpm: 124, fresh: true, recentPoints: [] },
      voice: { listening: true, armed: false, banner: null, cursor: null },
      camera: { recording: true, saving: false, guest: false, cameras: ['Smith'], startedAtMs: now - 5000 },
      cardioSnap: null,
      holdSnap: null,
      activeSession: sessRec,
      elapsedSec: 120,
      rest: null,
      todayItems: [],
      routines: PHASE1_ROUTINES,
      exOf,
      prevOf: () => null,
    });
    expect(wbRec.camera).toEqual({ recording: true, saving: false, guest: false, cameras: ['Smith'], startedAtMs: now - 5000 });
    expect(WALLBOARD_HTML).toContain('id="recHalo"');
    expect(WALLBOARD_HTML).toContain("document.body.classList.toggle('cam-rec', isCamRec)");
    expect(WALLBOARD_HTML).toContain('TODAY COMPLETE');
    expect(WALLBOARD_HTML).toContain('✓ DONE');
  });

  it('rejects extreme out-of-range numeric voice arguments and noisy armed-mode tails', () => {
    expect(parseVoiceTranscript('armory 5000 for 8')).toBeNull();
    expect(parseVoiceTranscript('armory 225 for 999')).toBeNull();
    expect(parseVoiceTranscript('armory 9999 seconds')).toBeNull();
    expect(parseVoiceTranscript('armory add 999 seconds')).toBeNull();
    expect(parseVoiceTranscript('check out that song', { armed: true })).toBeNull();
  });

  it('supports go to exercise N set N, uncheck, clear, and completely silent cancel/nevermind', async () => {
    // 1. Parser coverage for new navigation, uncheck, clear, and cancel commands
    expect(parseVoiceTranscript('Armory, go to exercise 1, set 2')).toEqual({ kind: 'jump_ex', target: '1', setNum: 2 });
    expect(parseVoiceTranscript('Armory, go to exercise two b, set three')).toEqual({ kind: 'jump_ex', target: '2 b', setNum: 3 });
    expect(parseVoiceTranscript('Armory, go to 2B set 3')).toEqual({ kind: 'jump_ex', target: '2b', setNum: 3 });
    expect(parseVoiceTranscript('Armory, go to bench set 2')).toEqual({ kind: 'jump_ex', target: 'bench', setNum: 2 });
    expect(parseVoiceTranscript('Armory, go to set 2')).toEqual({ kind: 'jump_set', setNum: 2 });
    expect(parseVoiceTranscript('Armory, set 2')).toEqual({ kind: 'jump_set', setNum: 2 });
    expect(parseVoiceTranscript('Armory, uncheck')).toEqual({ kind: 'uncheck_set' });
    expect(parseVoiceTranscript('Armory, pull the check')).toEqual({ kind: 'uncheck_set' });
    expect(parseVoiceTranscript('Armory, clear')).toEqual({ kind: 'clear_set' });
    expect(parseVoiceTranscript('Armory, clear this set')).toEqual({ kind: 'clear_set' });
    expect(parseVoiceTranscript('Armory, clear empty sets')).toEqual({ kind: 'delete_empty_sets' });
    expect(parseVoiceTranscript('Armory, clear rest')).toEqual({ kind: 'rest_skip' });
    expect(parseVoiceTranscript('Armory, cancel')).toEqual({ kind: 'cancel_listen' });
    expect(parseVoiceTranscript('Armory, nevermind')).toEqual({ kind: 'cancel_listen' });
    expect(parseVoiceTranscript('Armory, never mind')).toEqual({ kind: 'cancel_listen' });
    expect(voiceIntentKey({ kind: 'jump_ex', target: '1', setNum: 2 })).toBe('jump:1:s2');
    expect(voiceIntentKey({ kind: 'jump_set', setNum: 2 })).toBe('jump_set:2');
    expect(defaultReadbackForIntent({ kind: 'cancel_listen' })).toBeNull();

    // 2. Cursor + Wallboard snapshot targeted state on checked set
    const { jumpToExerciseCursor, resolveTargetSet } = await import('../src/lifts/cursor');
    const sess: LiftSession = {
      id: 's_nav_uncheck',
      name: 'Upper Test',
      routineId: null,
      eventId: null,
      startMs: 1_000_000,
      endMs: null,
      status: 'active',
      started: true,
      exs: [
        {
          uid: 'ex1',
          exId: 'barbell-bench-press',
          ss: true,
          sets: [
            mkSet(135, 10, { id: 'e1s1', done: true, at: 1_001_000 }),
            mkSet(185, 8, { id: 'e1s2', done: true, at: 1_002_000 }),
            mkSet(185, 8, { id: 'e1s3', done: false }),
          ],
        },
        {
          uid: 'ex2',
          exId: 'barbell-row',
          sets: [
            mkSet(155, 8, { id: 'e2s1', done: true, at: 1_003_000 }),
            mkSet(155, 8, { id: 'e2s2', done: false }),
          ],
        },
      ],
      rpe: null,
      bwKg: 88.5,
    };
    const jumped = jumpToExerciseCursor(sess.exs, '1', exOf, 2);
    expect(resolveTargetSet(sess.exs, jumped)?.setId).toBe('e1s2');

    const wbJump = buildWallboardSnapshot({
      now: 1_005_000,
      settings: { hrMax: 180, recoveryHrPct: 72, voiceEnabled: false, voiceRoomEnabled: true, voiceWakeWord: 'armory', queue: defaultQueueState() },
      unit: 'lb',
      hr: { bpm: 110, fresh: true, recentPoints: [] },
      voice: { listening: true, armed: false, banner: null, cursor: jumped },
      cardioSnap: null,
      holdSnap: null,
      activeSession: sess,
      elapsedSec: 60,
      rest: null,
      todayItems: [],
      routines: PHASE1_ROUTINES,
      exOf,
      prevOf: () => null,
    });
    expect(wbJump.lift!.stage!.stations[0].sets[1].targeted).toBe(true);
  });

  it('uses auto-synced Room Mic wake word in Wallboard badge and title-cased voice hint chips', () => {
    const sess: LiftSession = {
      id: 's-wake',
      name: 'Upper 1',
      routineId: null,
      eventId: null,
      startMs: 1_000_000,
      endMs: null,
      status: 'active',
      started: true,
      exs: [{
        uid: 'ex1',
        exId: 'barbell-bench-press',
        sets: [mkSet(225, 8, { id: 'e1s1', done: false })],
      }],
      rpe: null,
      bwKg: 88.5,
    };

    const wb = buildWallboardSnapshot({
      now: 1_005_000,
      settings: {
        hrMax: 180,
        recoveryHrPct: 72,
        voiceEnabled: false,
        voiceRoomEnabled: true,
        voiceWakeWord: 'armory',
        voiceRoomWakeWord: 'hey jarvis',
        queue: defaultQueueState(),
      },
      unit: 'lb',
      hr: { bpm: 110, fresh: true, recentPoints: [] },
      voice: { listening: true, armed: false, banner: null, cursor: null },
      cardioSnap: null,
      holdSnap: null,
      activeSession: sess,
      elapsedSec: 60,
      rest: null,
      todayItems: [],
      routines: PHASE1_ROUTINES,
      exOf,
      prevOf: () => null,
    });
    expect(wb.voice.wakeWord).toBe('hey jarvis');
    expect(wb.lift!.stage!.stations[0].voiceHint!.chips[0].say).toMatch(/^"Hey Jarvis, /);
  });

  it('defaults Wallboard clip indicator to Camera Icon and toggles cleanly to Video Preview', () => {
    expect(DEFAULTS.wallboardClipStyle).toBe('icon');
    expect(WALLBOARD_HTML).toContain('.s-cam-ic.rec');
    expect(WALLBOARD_HTML).toContain('.s-cam-ic.saving');
    expect(WALLBOARD_HTML).toContain('.s-cam-ic.ready');
    expect(WALLBOARD_HTML).toContain('M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z');
    expect(WALLBOARD_HTML).toContain("clipStyle === 'preview' ? clipPlaceholder(slot.clip) : clipIconHtml(slot.clip)");
    expect(WALLBOARD_HTML).toContain('.slot-box.rx');
    expect(WALLBOARD_HTML).toContain('.slot-box.carry');
    expect(WALLBOARD_HTML).toContain('.s-queued.rx');
    expect(WALLBOARD_HTML).toContain('.s-queued.carry');

    const sess: LiftSession = {
      id: 's-clip-style',
      name: 'Upper 2',
      routineId: null,
      eventId: null,
      startMs: 1_000_000,
      endMs: null,
      status: 'active',
      started: true,
      exs: [
        {
          uid: 'ex1',
          exId: 'barbell-bench-press',
          sets: [
            mkSet(185, 8, { id: 'cs1', done: true, at: 1_004_000 }),
            mkSet(185, 8, { id: 'cs2', done: false, wAuto: true, rAuto: true }),
            mkSet(195, 10, { id: 'cs3', done: false, wAuto: true, rAuto: true, wSrc: 'carry', rSrc: 'rx' }),
            mkSet(205, 5, { id: 'cs4', done: false, wAuto: true, rAuto: true, rxLock: true }),
          ],
        },
      ],
      rpe: null,
      bwKg: 88.5,
    };

    const wbIcon = buildWallboardSnapshot({
      now: 1_005_000,
      settings: { hrMax: 180, recoveryHrPct: 72, voiceEnabled: false, voiceWakeWord: 'armory', queue: defaultQueueState() },
      unit: 'lb',
      hr: { bpm: 110, fresh: true, recentPoints: [] },
      voice: { listening: true, armed: false, banner: null, cursor: null },
      cardioSnap: null,
      holdSnap: null,
      activeSession: sess,
      elapsedSec: 60,
      rest: null,
      todayItems: [],
      routines: PHASE1_ROUTINES,
      exOf,
      prevOf: () => null,
    });
    expect(wbIcon.clipStyle).toBe('icon');
    expect(wbIcon.lift!.stage!.stations[0].sets[0].valueSource).toBe('logged');
    expect(wbIcon.lift!.stage!.stations[0].sets[1].valueSource).toBe('prev');
    expect(wbIcon.lift!.stage!.stations[0].sets[2].valueSource).toBe('carry');
    expect(wbIcon.lift!.stage!.stations[0].sets[2].wSource).toBe('carry');
    expect(wbIcon.lift!.stage!.stations[0].sets[2].rSource).toBe('rx');
    expect(wbIcon.lift!.stage!.stations[0].sets[3].valueSource).toBe('rx');

    const wbPrev = buildWallboardSnapshot({
      now: 1_005_000,
      settings: {
        hrMax: 180,
        recoveryHrPct: 72,
        voiceEnabled: false,
        voiceWakeWord: 'armory',
        queue: defaultQueueState(),
        wallboardClipStyle: 'preview',
      },
      unit: 'lb',
      hr: { bpm: 110, fresh: true, recentPoints: [] },
      voice: { listening: true, armed: false, banner: null, cursor: null },
      cardioSnap: null,
      holdSnap: null,
      activeSession: sess,
      elapsedSec: 60,
      rest: null,
      todayItems: [],
      routines: PHASE1_ROUTINES,
      exOf,
      prevOf: () => null,
    });
    expect(wbPrev.clipStyle).toBe('preview');
  });

  it('emits quiet rxDriftText only on active drifted sets and hides duplicate Last pill on pure Prev boxes', () => {
    expect(WALLBOARD_HTML).toContain('.s-rx-drift');
    const prevBench: SessionEx = {
      uid: 'prev-b',
      exId: 'barbell-bench-press',
      sets: [
        mkSet(225, 10, { id: 'pb1', done: true, at: 500_000 }),
        mkSet(225, 10, { id: 'pb2', done: true, at: 600_000 }),
      ],
    };

    // 1. Pure prev active box matches last set -> lastBenchmark suppressed cleanly; no rxDriftText
    const prevOnlySess: LiftSession = {
      id: 's-prev-dedup',
      name: 'Upper 1',
      routineId: null,
      eventId: null,
      startMs: 1_000_000,
      endMs: null,
      status: 'active',
      started: true,
      exs: [{
        uid: 'u1',
        exId: 'barbell-bench-press',
        sets: [
          mkSet(225, 10, { id: 'sp1', done: false, wAuto: true, rAuto: true, wSrc: 'prev', rSrc: 'prev' }),
          mkSet(225, 10, { id: 'sp2', done: false, wAuto: true, rAuto: true, wSrc: 'prev', rSrc: 'prev' }),
        ],
      }],
      rpe: null,
      bwKg: null,
    };
    const wbDedup = buildWallboardSnapshot({
      now: 1_005_000,
      settings: { hrMax: 180, recoveryHrPct: 72, voiceEnabled: false, voiceWakeWord: 'armory', queue: defaultQueueState() },
      unit: 'lb',
      hr: { bpm: 110, fresh: true, recentPoints: [] },
      voice: { listening: true, armed: false, banner: null, cursor: null },
      cardioSnap: null,
      holdSnap: null,
      activeSession: prevOnlySess,
      elapsedSec: 60,
      rest: null,
      todayItems: [],
      routines: PHASE1_ROUTINES,
      exOf,
      prevOf: () => prevBench,
    });
    expect(wbDedup.lift!.stage!.stations[0].lastBenchmark).toBe('');
    expect(wbDedup.lift!.stage!.stations[0].sets[0].rxDriftText).toBeUndefined();

    // 2. Active set delta-shifted from rxW shows quiet Rx drift pill while queued drifted set does not
    const rxkg = (lbv: number) => lbv * 0.45359237;
    const rxDriftSess: LiftSession = {
      id: 's-rx-drift',
      name: 'Upper 1',
      routineId: null,
      eventId: null,
      startMs: 1_000_000,
      endMs: null,
      status: 'active',
      started: true,
      exs: [{
        uid: 'u2',
        exId: 'barbell-bench-press',
        sets: [
          mkSet(235, 10, { id: 'rd1', done: true, at: 1_004_000, rxW: rxkg(225), rxR: 10 }),
          mkSet(245, 10, { id: 'rd2', done: false, wAuto: true, rAuto: true, wSrc: 'carry', rSrc: 'rx', rxW: rxkg(235), rxR: 10 }),
          mkSet(255, 10, { id: 'rd3', done: false, wAuto: true, rAuto: true, wSrc: 'carry', rSrc: 'rx', rxW: rxkg(245), rxR: 10 }),
        ],
      }],
      rpe: null,
      bwKg: null,
    };
    const wbDrift = buildWallboardSnapshot({
      now: 1_005_000,
      settings: { hrMax: 180, recoveryHrPct: 72, voiceEnabled: false, voiceWakeWord: 'armory', queue: defaultQueueState() },
      unit: 'lb',
      hr: { bpm: 110, fresh: true, recentPoints: [] },
      voice: { listening: true, armed: false, banner: null, cursor: null },
      cardioSnap: null,
      holdSnap: null,
      activeSession: rxDriftSess,
      elapsedSec: 60,
      rest: null,
      todayItems: [],
      routines: PHASE1_ROUTINES,
      exOf,
      prevOf: () => prevBench,
    });
    expect(wbDrift.lift!.stage!.stations[0].lastBenchmark).toBe('225×10 lb');
    expect(wbDrift.lift!.stage!.stations[0].sets[1].state).toBe('active');
    expect(wbDrift.lift!.stage!.stations[0].sets[1].rxDriftText).toBe('Rx 235 lb');
    expect(wbDrift.lift!.stage!.stations[0].sets[2].state).toBe('queued');
    expect(wbDrift.lift!.stage!.stations[0].sets[2].rxDriftText).toBeUndefined();
  });

  it('renders Boostcamp 1-to-1 per-set PREV on Wallboard (blank on 4th set) and full multi-set summaries on On Deck & Roadmap', () => {
    expect(WALLBOARD_HTML).toContain('.s-prev');
    expect(WALLBOARD_HTML).toContain('.s-hdr');
    expect(WALLBOARD_HTML).not.toContain('rx-pill last');

    const prevBench: SessionEx = {
      uid: 'pb-3',
      exId: 'barbell-bench-press',
      sets: [
        mkSet(185, 8, { id: 'pb1', done: true, at: 100_000 }),
        mkSet(225, 12, { id: 'pb2', done: true, at: 200_000 }),
        mkSet(245, 8, { id: 'pb3', done: true, at: 300_000 }),
      ],
    };
    const prevRow: SessionEx = {
      uid: 'pr-3',
      exId: 'smith-machine-row',
      sets: [
        mkSet(100, 15, { id: 'pr1', done: true, at: 150_000 }),
        mkSet(190, 8, { id: 'pr2', done: true, at: 250_000 }),
        mkSet(190, 8, { id: 'pr3', done: true, at: 350_000 }),
      ],
    };
    const prevByEx: Record<string, SessionEx> = {
      'barbell-bench-press': prevBench,
      'smith-machine-row': prevRow,
    };

    const isoHold: SessionEx = {
      uid: 'u-iso',
      exId: 'triceps-isometric-hold',
      rx: { reps: 45, rpe: 5 },
      sets: [
        { id: 'ih1', w: 50 * 0.45359237, r: 45, done: false, kind: 'n', wAuto: true, rAuto: true },
        { id: 'ih2', w: 50 * 0.45359237, r: 45, done: false, kind: 'n', wAuto: true, rAuto: true },
      ],
    };
    const bench4: SessionEx = {
      uid: 'u-bench',
      exId: 'barbell-bench-press',
      ss: true,
      rx: { reps: '8–10', rpe: 8 },
      sets: [
        mkSet(185, 8, { id: 'b1', done: false, wAuto: true, rAuto: true, wSrc: 'prev', rSrc: 'prev' }),
        mkSet(225, 12, { id: 'b2', done: false, wAuto: true, rAuto: true, wSrc: 'prev', rSrc: 'prev' }),
        mkSet(245, 8, { id: 'b3', done: false, wAuto: true, rAuto: true, wSrc: 'prev', rSrc: 'prev' }),
        mkSet(245, 8, { id: 'b4', done: false, wAuto: true, rAuto: true, wSrc: 'carry', rSrc: 'carry' }),
      ],
    };
    const row3: SessionEx = {
      uid: 'u-row',
      exId: 'smith-machine-row',
      rx: { reps: '8–12', rpe: 8 },
      sets: [
        mkSet(100, 15, { id: 'r1', done: false, wAuto: true, rAuto: true, wSrc: 'prev', rSrc: 'prev' }),
        mkSet(190, 8, { id: 'r2', done: false, wAuto: true, rAuto: true, wSrc: 'prev', rSrc: 'prev' }),
        mkSet(190, 8, { id: 'r3', done: false, wAuto: true, rAuto: true, wSrc: 'prev', rSrc: 'prev' }),
      ],
    };

    const settings = { hrMax: 180, recoveryHrPct: 72, voiceEnabled: true, voiceWakeWord: 'armory', queue: defaultQueueState() };

    // 1. Single stage (Iso Hold active) -> On Deck & Roadmap show full multi-set Bench & Row
    const onDeckSnap = buildWallboardSnapshot({
      now: 1_000_000,
      settings,
      unit: 'lb',
      hr: { bpm: 105, fresh: true, recentPoints: [] },
      voice: { listening: true, armed: false, banner: null, cursor: null },
      cardioSnap: null,
      holdSnap: null,
      activeSession: {
        id: 's-ondeck',
        name: 'Upper 1',
        routineId: 'day-upper-1',
        eventId: null,
        startMs: 900_000,
        endMs: null,
        status: 'active',
        started: true,
        exs: [isoHold, bench4, row3],
        rpe: null,
        bwKg: 88.5,
      },
      elapsedSec: 60,
      rest: null,
      todayItems: [],
      routines: PHASE1_ROUTINES,
      exOf,
      prevOf: (se) => prevByEx[se.exId] ?? null,
    });
    expect(onDeckSnap.lift!.stage!.onDeck!.items.map((x) => x.lastText)).toEqual([
      '185×8 · 225×12 · 245×8 lb',
      '100×15 · 190×8 · 190×8 lb',
    ]);
    expect(onDeckSnap.lift!.exercises[1].subText).toBe('4 × 8–10 · RPE 8 · 185×8 · 225×12 · 245×8 · 245×8 lb');
    expect(onDeckSnap.lift!.exercises[2].subText).toBe('3 × 8–12 · RPE 8 · 100×15 · 190×8 · 190×8 lb');

    // 2. Superset stage (Bench 4 sets + Row 3 sets) -> 1-to-1 prevText per row, Set 4 blank!
    const ssBenchSets = bench4.sets.map((s, idx) => (idx < 3 ? { ...s, done: true, at: 910_000 + idx * 1000 } : s));
    const ssSnap = buildWallboardSnapshot({
      now: 1_000_000,
      settings,
      unit: 'lb',
      hr: { bpm: 120, fresh: true, recentPoints: [] },
      voice: { listening: true, armed: false, banner: null, cursor: null },
      cardioSnap: null,
      holdSnap: null,
      activeSession: {
        id: 's-ss-prev',
        name: 'Upper 1',
        routineId: 'day-upper-1',
        eventId: null,
        startMs: 900_000,
        endMs: null,
        status: 'active',
        started: true,
        exs: [{ ...bench4, sets: ssBenchSets }, row3],
        rpe: null,
        bwKg: 88.5,
      },
      elapsedSec: 200,
      rest: null,
      todayItems: [],
      routines: PHASE1_ROUTINES,
      exOf,
      prevOf: (se) => prevByEx[se.exId] ?? null,
    });
    const stBench = ssSnap.lift!.stage!.stations[0];
    const stRow = ssSnap.lift!.stage!.stations[1];
    expect(stBench.sets.map((s) => [s.hasPrev, s.prevText])).toEqual([
      [true, '185×8'],
      [true, '225×12'],
      [true, '245×8'],
      [false, ''],
    ]);
    expect(stBench.lastBenchmark).toBe(''); // Set 4 is active and has no previous set
    expect(stRow.sets.map((s) => [s.hasPrev, s.prevText])).toEqual([
      [true, '100×15'],
      [true, '190×8'],
      [true, '190×8'],
    ]);
  });

  it('surfaces missed auto-clip warning on phone toast and Wallboard banner via voice.showBanner', () => {
    const toasts: string[] = [];
    const unsub = voice.toasted.on((ev) => toasts.push(ev.msg));
    try {
      const notice = voice.showBanner('Auto-clip missed Barbell Bench Press — saved for review', 'warn');
      expect(notice.kind).toBe('warn');
      expect(voice.lastAction?.text).toBe('Auto-clip missed Barbell Bench Press — saved for review');
      expect(toasts).toEqual(['Auto-clip missed Barbell Bench Press — saved for review']);
    } finally {
      unsub();
    }
  });

  it('computes cardio Wallboard metrics (Z5 splits, Billat sets, Z2 durability, HR zones & trace) and ships Phone-HUD cardio layout', () => {
    const n4x4 = programById('n4x4')!;
    // 300s WU + 240s R1 + 180s Rec1 + 120s into R2 (elapsed = 840s, curIndex = 3)
    const samps = [];
    for (let t = 0; t < 840; t++) {
      const w = t < 300 ? 125 : t < 540 ? 255 : t < 720 ? 105 : 265;
      const hr = t < 300 ? 120 : t < 540 ? 162 : t < 720 ? (t > 710 ? 128 : 142) : 168;
      samps.push({ t, w, cad: 54, hr, dist: t * 8, kcal: t * 0.2, tr: 54 });
    }
    const splits = buildCardioRepSplits({
      segments: n4x4.segments,
      curIndex: 3,
      samples: samps,
      elapsedSec: 840,
      isBillat: false,
    });
    expect(splits).toHaveLength(4);
    expect(splits[0]).toMatchObject({ label: 'R1', state: 'done', avgW: 255, peakHr: 162, sub: 'Rec 128' });
    expect(splits[1]).toMatchObject({ label: 'R2', state: 'cur', avgW: 265, peakHr: 168, sub: 'LIVE' });
    expect(splits[2]).toMatchObject({ label: 'R3', state: 'next', avgW: null, peakHr: null });

    const zones = buildCardioHrZones(samps, 180);
    expect(zones.reduce((a, b) => a + b, 0)).toBe(840);
    expect(zones[4]).toBe(360);
    const trace = buildCardioHrTrace(samps, 1980, 180, 40);
    expect(trace).not.toBeNull();
    expect(trace!.pts.length).toBeGreaterThan(5);
    expect(trace!.pts[0][0]).toBeGreaterThanOrEqual(0);
    expect(trace!.pts[trace!.pts.length - 1][0]).toBeLessThanOrEqual(100);

    // Billat 60/30 condensed sets
    const b6030 = programById('b6030')!;
    const bSamps = Array.from({ length: 420 }, (_, t) => ({ t, w: 240, cad: 56, hr: 155, dist: t * 8, kcal: t * 0.2, tr: 56 }));
    const bSplits = buildCardioRepSplits({
      segments: b6030.segments,
      curIndex: 3,
      samples: bSamps,
      elapsedSec: 420,
      isBillat: true,
    });
    expect(bSplits.map((s) => s.label)).toEqual(['SET 1', 'SET 2', 'NOW · WORK']);

    // Z2 durability stats (10+ min triggers drift)
    const z2Samps = Array.from({ length: 700 }, (_, t) => ({
      t,
      w: 129,
      cad: 85,
      hr: t < 350 ? 124 : 128,
      dist: t * 7,
      kcal: t * 0.15,
      tr: 85,
    }));
    const z2 = buildCardioZ2Stats({ samples: z2Samps, ftp: 182, avgW: 129, avgHr: 126, hasHr: true });
    expect(z2.inZonePct).toBe(100);
    expect(z2.ftpPct).toBe(71);
    expect(z2.ef).toBe(1.02);
    expect(z2.driftPct).toBeCloseTo(3.1, 1);

    // WALLBOARD_HTML cardio HUD markers & script syntax check
    expect(WALLBOARD_HTML).toContain('cw-tl');
    expect(WALLBOARD_HTML).toContain('cw-gauge');
    expect(WALLBOARD_HTML).toContain('cw-g-needle');
    expect(WALLBOARD_HTML).toContain('patchCardioDom');
    expect(WALLBOARD_HTML).toContain('mountCardioShell');
    const scriptMatch = WALLBOARD_HTML.match(/<script>([\s\S]*?)<\/script>/);
    expect(scriptMatch).not.toBeNull();
    expect(() => new Function(scriptMatch![1])).not.toThrow();
  });

  it('enlarges active set .slot-box numbers in bright white and strips lb/kg/reps units', () => {
    expect(WALLBOARD_HTML).toMatch(/\.s-row\.active\s+\.slot-box\s*\{[^}]*color:#ffffff;[^}]*font-weight:900;/);
    expect(WALLBOARD_HTML).toMatch(/\.st-card\.single\s+\.s-row\.active\s+\.slot-box\s*\{[^}]*clamp\(34px,3\.8vw,56px\)/);
    expect(WALLBOARD_HTML).toMatch(/@media\s*\(max-height:760px\)[\s\S]*?\.s-row\.active\s+\.slot-box\s*\{[^}]*clamp\(24px,4\.0vh,34px\)/);
    expect(WALLBOARD_HTML).toMatch(/@media\s*\(max-height:760px\)[\s\S]*?\.st-card\.single\s+\.s-row\.active\s+\.slot-box\s*\{[^}]*clamp\(28px,4\.8vh,40px\)/);

    const stripMatch = WALLBOARD_HTML.match(/const stripSlotUnit = ([^;]+);/);
    expect(stripMatch).not.toBeNull();
    const stripSlotUnit = new Function(`return (${stripMatch![1]});`)() as (s: string) => string;

    expect(stripSlotUnit('225 lb')).toBe('225');
    expect(stripSlotUnit('225 lbs')).toBe('225');
    expect(stripSlotUnit('100 kg')).toBe('100');
    expect(stripSlotUnit('12 reps')).toBe('12');
    expect(stripSlotUnit('1 rep')).toBe('1');
    expect(stripSlotUnit('___ lb')).toBe('___');
    expect(stripSlotUnit('___ reps')).toBe('___');
    expect(stripSlotUnit('+25 lb')).toBe('+25');
    expect(stripSlotUnit('BW')).toBe('BW');
    expect(stripSlotUnit('HOLD')).toBe('HOLD');
    expect(stripSlotUnit('45s')).toBe('45s');

    // Also verify raw .ts source extraction (used by OptiPlex :8766/wallboard relay) matches compiled export
    const rawTs = readFileSync(resolve(__dirname, '../src/wallboard/page.ts'), 'utf8');
    const marker = 'export const WALLBOARD_HTML = `';
    const rawStart = rawTs.indexOf(marker) + marker.length;
    const rawEnd = rawTs.lastIndexOf('`;');
    const rawSlice = rawTs.slice(rawStart, rawEnd);
    const rawStripMatch = rawSlice.match(/const stripSlotUnit = ([^;]+);/);
    expect(rawStripMatch).not.toBeNull();
    const rawStripSlotUnit = new Function(`return (${rawStripMatch![1]});`)() as (s: string) => string;
    for (const sample of ['225 lb', '225 lbs', '100 kg', '12 reps', '1 rep', '___ lb', '___ reps', '+25 lb', 'BW', 'HOLD', '45s']) {
      expect(rawStripSlotUnit(sample)).toBe(stripSlotUnit(sample));
    }

    const scriptMatch = WALLBOARD_HTML.match(/<script>([\s\S]*?)<\/script>/);
    expect(scriptMatch).not.toBeNull();
    expect(() => new Function(scriptMatch![1])).not.toThrow();
  });

  it('locks TV Cardio Wallboard HUD transitions and scales the green target bar taller without hiding on rest', () => {
    expect(WALLBOARD_HTML).toMatch(/\.cw-gauge\s*\{[^}]*height:\s*clamp\(50px,6\.8vh,72px\);/);
    expect(WALLBOARD_HTML).toMatch(/\.cw-gauge\.off\s*\{[^}]*opacity:\s*\.2;/);
    expect(WALLBOARD_HTML).not.toMatch(/\.cw-gauge\.off\s*\{[^}]*display:\s*none;/);
    expect(WALLBOARD_HTML).toMatch(/\.cw-cue\s*\{[^}]*height:\s*1\.3em;[^}]*white-space:\s*nowrap;/);
    expect(WALLBOARD_HTML).toMatch(/\.cw-next\s*\{[^}]*white-space:\s*nowrap;[^}]*height:\s*1\.35em;/);
    expect(WALLBOARD_HTML).toContain('c.pacer.hidden = isHrOnly;');
    expect(WALLBOARD_HTML).toContain('c.cue.hidden = false;');
    expect(WALLBOARD_HTML).toContain('c.next.hidden = false;');
  });
});
