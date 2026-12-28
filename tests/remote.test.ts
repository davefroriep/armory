import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Exercise, LiftSession, Routine } from '../src/lifts/types';
import { KG_PER_LB } from '../src/lifts/settings';
import { buildWallboardSnapshot } from '../src/wallboard/snapshot';
import { getSettings, updateSettings } from '../src/store/settings';

const BASE_SETTINGS = { ...getSettings() };

const mockState = vi.hoisted(() => {
  const exBench: Exercise = {
    id: 'barbell-bench-press',
    name: 'Barbell Bench Press',
    equip: 'bb',
    type: 'weight',
    primary: ['ch'],
    secondary: ['tr'],
  };
  const exIncline: Exercise = {
    id: 'incline-dumbbell-press',
    name: 'Incline Dumbbell Press',
    equip: 'db',
    type: 'weight',
    primary: ['ch'],
    secondary: ['fd', 'tri'],
  };
  const exCurl: Exercise = {
    id: 'dumbbell-curl',
    name: 'Dumbbell Curl',
    equip: 'db',
    type: 'weight',
    primary: ['bi'],
    secondary: ['fa'],
  };
  const exMap = new Map<string, Exercise>([
    [exBench.id, exBench],
    [exIncline.id, exIncline],
    [exCurl.id, exCurl],
  ]);
  const videos = new Map<string, { id: string; lanUrl: string; camera: string; durationSec: number; trimStartSec?: number; trimEndSec?: number }>([
    ['vid_bench_1', { id: 'vid_bench_1', lanUrl: '/clips/2026-12-28/bench_1.mp4', camera: 'Rack Cam', durationSec: 18, trimStartSec: 1, trimEndSec: 16 }],
  ]);
  let activeSess: LiftSession | undefined;
  const routines = new Map<string, Routine>([
    [
      'r-upper-1',
      {
        id: 'r-upper-1',
        name: 'Upper 1',
        createdMs: 1_000_000,
        order: 0,
        items: [{ exId: 'barbell-bench-press', sets: 2, rx: { reps: '8–10', rpe: 8 } }],
      },
    ],
  ]);
  return {
    exBench,
    exIncline,
    exCurl,
    exMap,
    videos,
    routines,
    get activeSess() { return activeSess; },
    set activeSess(v: LiftSession | undefined) { activeSess = v; },
    pushNowCalls: 0,
    finishCalls: 0,
    lastFinishOpts: null as { rpe?: number | null } | null,
    lastSleepDelaySec: null as number | null,
    resyncCalls: [] as string[],
    sessions: new Map<string, LiftSession>(),
    discardCalls: 0,
    restAdjusts: [] as number[],
    restCleared: 0,
    lastReplay: null as Record<string, unknown> | null,
  };
});

vi.mock('../src/audio/audio', () => ({ buzz: vi.fn(), audio: { unlock: vi.fn(), chime: vi.fn() } }));

vi.mock('../src/native/service', () => ({
  isNative: () => false,
  ensureNativeVoicePermission: vi.fn(async () => true),
  getNativeVoiceStatus: vi.fn(async () => ({ listening: false, granted: false, available: false })),
  onNativeVoiceResult: vi.fn(() => () => {}),
  setNativeVoiceListening: vi.fn(async () => ({ listening: false, granted: false, available: false })),
  speakNativeVoice: vi.fn(async () => {}),
  setNativeRoomVoiceStream: vi.fn(async () => {}),
  onNativeRoomSse: vi.fn(() => () => {}),
  setNativeWallboardRelayActive: vi.fn(async () => {}),
  onNativeRelayTick: vi.fn(() => () => {}),
  nativeHttpJson: vi.fn(async () => null),
}));

vi.mock('../src/wallboard/sync', () => ({
  wallboard: {
    pushNow: () => { mockState.pushNowCalls += 1; },
    setNextSleepDelaySec: (sec: number) => { mockState.lastSleepDelaySec = sec; },
  },
}));

vi.mock('../src/lifts/intervals', () => ({
  resyncSession: vi.fn(async (sid: string) => {
    mockState.resyncCalls.push(sid);
    return { id: sid, upload: 'done', activityId: 'i999001', lastError: null };
  }),
}));

vi.mock('../src/wallboard/state', () => ({
  setWallboardHoldState: vi.fn(),
  setWallboardReplay: vi.fn((snap: Record<string, unknown> | null) => { mockState.lastReplay = snap; }),
}));

vi.mock('../src/lifts/store', async () => {
  const { Emitter } = await import('../src/emitter');
  return {
    lifts: {
      changed: new Emitter<void>(),
      get active() { return mockState.activeSess; },
      sessions: mockState.sessions,
      routines: mockState.routines,
      videos: mockState.videos,
      sortedRoutines: () => [...mockState.routines.values()],
      exercise: (id: string) => mockState.exMap.get(id),
      exOrStub: (id: string) => mockState.exMap.get(id) ?? mockState.exBench,
      row: () => undefined,
      bestE1rm: () => null,
      previous: () => null,
      prs: () => new Map(),
      saveSession: vi.fn(),
    },
  };
});

vi.mock('../src/lifts/active', async () => {
  const { Emitter } = await import('../src/emitter');
  return {
    active: {
      tick: new Emitter<void>(),
      restChanged: new Emitter<void>(),
      rest: { endMs: Date.now() + 90_000, totalSec: 90, label: 'Barbell Bench Press', fired: false },
      start: vi.fn(async (o: { name: string; routineId: string | null; planSlot?: string | null; exs: LiftSession['exs'] }) => {
        const s: LiftSession = {
          id: 'sess_remote_started',
          name: o.name,
          routineId: o.routineId,
          eventId: null,
          planSlot: o.planSlot ?? null,
          startMs: Date.now(),
          endMs: null,
          status: 'active',
          started: false,
          bwKg: 88.5,
          exs: o.exs,
          rpe: null,
        };
        mockState.activeSess = s;
        return s;
      }),
      ensureStarted: vi.fn((s: LiftSession) => { s.started = true; return true; }),
      pause: vi.fn(() => true),
      resume: vi.fn(() => true),
      afterSetLogged: vi.fn(),
      adjustRest: vi.fn((d: number) => { mockState.restAdjusts.push(d); }),
      clearRest: vi.fn(() => { mockState.restCleared += 1; }),
      startRest: vi.fn(),
      resetIfNoneLogged: vi.fn(async () => false),
      finish: vi.fn(async (opts?: { rpe?: number | null }) => {
        mockState.finishCalls += 1;
        mockState.lastFinishOpts = opts ?? null;
        const s = mockState.activeSess!;
        if (opts?.rpe != null) s.rpe = opts.rpe;
        s.status = 'done';
        s.endMs = s.startMs + 2400_000;
        mockState.sessions.set(s.id, s);
        mockState.activeSess = undefined;
        return {
          session: s,
          sync: Promise.resolve({ id: s.id, upload: 'done' as const, activityId: 'i888001', lastError: null }),
        };
      }),
      discard: vi.fn(async () => {
        mockState.discardCalls += 1;
        mockState.activeSess = undefined;
      }),
    },
  };
});

vi.mock('../src/lifts/gymCam', async () => {
  const { Emitter } = await import('../src/emitter');
  return {
    gymCam: {
      changed: new Emitter<void>(),
      online: false,
      cameras: ['Rack Cam'],
      isArmed: () => false,
      isSaving: () => false,
      cancelArm: vi.fn(),
      resolveLanUrl: (u?: string) => (u ? `http://192.168.1.152:8766${u}` : ''),
      stopAndSaveArmed: vi.fn(async () => []),
      autoClipRecent: vi.fn(async () => []),
      discardSetClips: vi.fn(async () => 0),
    },
  };
});

import { executeRemoteCommand } from '../src/lifts/remote';
import { voice } from '../src/lifts/voice';

describe('workout remote command executor and snapshot state', () => {
  beforeEach(() => {
    mockState.activeSess = undefined;
    mockState.pushNowCalls = 0;
    mockState.finishCalls = 0;
    mockState.discardCalls = 0;
    mockState.restAdjusts = [];
    mockState.restCleared = 0;
    updateSettings({ ...BASE_SETTINGS });
  });

  it('starts a routine workout, edits/toggles sets, adjusts/skips rest, adds/deletes sets, and prompts before dropping unfinished sets', async () => {
    const startRes = await executeRemoteCommand({
      cmdId: 'rc_1',
      action: 'start_workout',
      payload: { routineId: 'r-upper-1' },
    });
    expect(startRes.ok).toBe(true);
    expect(mockState.activeSess?.name).toBe('Upper 1');
    expect(mockState.activeSess?.started).toBe(true);
    expect(mockState.activeSess?.exs[0].sets).toHaveLength(2);

    const exUid = mockState.activeSess!.exs[0].uid;
    const setId0 = mockState.activeSess!.exs[0].sets[0].id;

    const editRes = await executeRemoteCommand({
      cmdId: 'rc_2',
      action: 'edit_set',
      payload: { exUid, setId: setId0, weight: 225, reps: 10, rpe: 8.5 },
    });
    expect(editRes.ok).toBe(true);
    expect(Math.round((mockState.activeSess!.exs[0].sets[0].w ?? 0) / KG_PER_LB)).toBe(225);
    expect(mockState.activeSess!.exs[0].sets[0].r).toBe(10);
    expect(mockState.activeSess!.exs[0].sets[0].rpe).toBe(8.5);

    const togRes = await executeRemoteCommand({
      cmdId: 'rc_3',
      action: 'toggle_set',
      payload: { exUid, setId: setId0 },
    });
    expect(togRes.ok).toBe(true);
    expect(mockState.activeSess!.exs[0].sets[0].done).toBe(true);

    const addRes = await executeRemoteCommand({ cmdId: 'rc_4', action: 'add_set', payload: { exUid } });
    expect(addRes.ok).toBe(true);
    expect(mockState.activeSess!.exs[0].sets).toHaveLength(3);

    const delRes = await executeRemoteCommand({ cmdId: 'rc_5', action: 'delete_set', payload: { exUid } });
    expect(delRes.ok).toBe(true);
    expect(mockState.activeSess!.exs[0].sets).toHaveLength(2);

    await executeRemoteCommand({ cmdId: 'rc_6', action: 'rest_adjust', payload: { deltaSec: 15 } });
    await executeRemoteCommand({ cmdId: 'rc_7', action: 'rest_skip', payload: {} });
    expect(mockState.restAdjusts).toEqual([15]);
    expect(mockState.restCleared).toBe(1);

    // Unfinished set 2 -> finish check asks for confirmation
    const finCheck = await executeRemoteCommand({
      cmdId: 'rc_8',
      action: 'finish_workout',
      payload: { unfinishedMode: 'check' },
    });
    expect(finCheck.ok).toBe(false);
    expect(finCheck.needsConfirm).toBe(true);
    expect(finCheck.unfinishedCount).toBe(1);
    expect(mockState.finishCalls).toBe(0);

    // Drop unfinished -> finishes cleanly
    const finDrop = await executeRemoteCommand({
      cmdId: 'rc_9',
      action: 'finish_workout',
      payload: { unfinishedMode: 'drop' },
    });
    expect(finDrop.ok).toBe(true);
    expect(mockState.finishCalls).toBe(1);
  });

  it('builds remote snapshot fields cleanly in standby and lift modes without RIR or notes', () => {
    const standbySnap = buildWallboardSnapshot({
      now: Date.now(),
      settings: { ...BASE_SETTINGS },
      unit: 'lb',
      hr: { bpm: 0, fresh: false, recentPoints: [] },
      voice: { listening: false, armed: false, wakeWord: 'armory', banner: null, cursor: null },
      todayItems: [
        {
          planSlot: '0:0',
          stepIndex: 0,
          slotIndex: 0,
          programId: 'prog_1',
          equipment: 'strength',
          slot: { equipment: 'strength', name: 'Upper 1', seconds: 2400, intervalsType: 'WeightTraining', description: '' },
          carried: false,
        },
      ],
      routines: [...mockState.routines.values()],
      cardioSnap: null,
      holdSnap: null,
      activeSession: undefined,
      exOf: () => mockState.exBench,
      prevOf: () => null,
      elapsedSec: 0,
      rest: null,
    });
    expect(standbySnap.remote?.todayStrength?.[0]?.title).toBe('Upper 1');
    expect(standbySnap.remote?.routines?.[0]?.id).toBe('r-upper-1');

    const liftSnap = buildWallboardSnapshot({
      now: Date.now(),
      settings: { ...BASE_SETTINGS },
      unit: 'lb',
      hr: { bpm: 120, fresh: true, recentPoints: [] },
      voice: { listening: true, armed: false, wakeWord: 'armory', banner: null, cursor: null },
      cardioSnap: null,
      holdSnap: null,
      todayItems: [],
      routines: [...mockState.routines.values()],
      activeSession: {
        id: 'sess_snap_1',
        name: 'Upper 1',
        routineId: 'r-upper-1',
        eventId: null,
        startMs: Date.now(),
        endMs: null,
        status: 'active',
        started: true,
        bwKg: 88.5,
        exs: [
          {
            uid: 'u1',
            exId: 'barbell-bench-press',
            note: 'keep elbows tucked',
            rx: { reps: '8–10', rpe: 8 },
            sets: [{ id: 's1', w: 225 * KG_PER_LB, r: 10, done: false, kind: 'n' }],
          },
        ],
        rpe: null,
      },
      elapsedSec: 120,
      rest: null,
      exOf: () => mockState.exBench,
      prevOf: () => null,
    });
    expect(liftSnap.remote?.sessionId).toBe('sess_snap_1');
    expect(liftSnap.remote?.exercises?.[0]?.sets?.[0]?.wDisp).toBe(225);
    expect(JSON.stringify(liftSnap.remote)).not.toContain('RIR');
    expect(JSON.stringify(liftSnap.remote)).not.toContain('elbows tucked');
  });

  it('routes remote_cmd SSE frames to remoteCmdHandler and posts /api/remote/ack', async () => {
    const fetchMock = vi.fn(async () => ({ ok: true, json: async () => ({ ok: true }) }));
    vi.stubGlobal('fetch', fetchMock);
    voice.remoteCmdHandler = vi.fn(async () => ({ ok: true, message: 'Started Upper 1' }));
    try {
      voice.receiveRoomSseFrame(JSON.stringify({
        type: 'remote_cmd',
        id: 777,
        tsMs: Date.now(),
        cmdId: 'rc_test_777',
        action: 'start_workout',
        payload: { routineId: 'r-upper-1' },
      }));
      await new Promise((r) => setTimeout(r, 20));
      expect(voice.remoteCmdHandler).toHaveBeenCalledTimes(1);
      expect(fetchMock).toHaveBeenCalledTimes(1);
      const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
      expect(url).toContain('/api/remote/ack');
      expect(JSON.parse(String(init.body))).toEqual({
        cmdId: 'rc_test_777',
        ok: true,
        message: 'Started Upper 1',
      });
    } finally {
      voice.remoteCmdHandler = null;
      vi.unstubAllGlobals();
    }
  });

  it('edit_set delta-shifts weight and reps on remaining untouched sets for ramped exercises', async () => {
    mockState.activeSess = {
      id: 'sess_remote_delta',
      name: 'Upper 2',
      routineId: 'r-upper-1',
      eventId: null,
      startMs: Date.now(),
      endMs: null,
      status: 'active',
      started: true,
      bwKg: 88.5,
      rpe: null,
      exs: [
        {
          uid: 'u_ramp',
          exId: 'barbell-bench-press',
          sets: [
            { id: 'rs1', w: 100 * KG_PER_LB, r: 8, done: false, kind: 'n', wAuto: true, rAuto: true, wSrc: 'prev', rSrc: 'prev' },
            { id: 'rs2', w: 110 * KG_PER_LB, r: 10, done: false, kind: 'n', wAuto: true, rAuto: true, wSrc: 'prev', rSrc: 'prev' },
            { id: 'rs3', w: 120 * KG_PER_LB, r: 12, done: false, kind: 'n', wAuto: true, rAuto: true, wSrc: 'prev', rSrc: 'prev' },
          ],
        },
      ],
    };

    const res = await executeRemoteCommand({
      cmdId: 'rc_delta_1',
      action: 'edit_set',
      payload: { exUid: 'u_ramp', setId: 'rs1', weight: 110, reps: 10 },
    });
    expect(res.ok).toBe(true);
    expect(mockState.activeSess.exs[0].sets.map((s) => Math.round((s.w ?? 0) / KG_PER_LB))).toEqual([110, 120, 130]);
    expect(mockState.activeSess.exs[0].sets.map((s) => s.r)).toEqual([10, 12, 14]);
  });

  it('supports swap_exercise, add_exercise, and replay_set (1x loop) plus snapshot station/set IDs', async () => {
    mockState.lastReplay = null;
    mockState.activeSess = {
      id: 'sess_remote_extra',
      name: 'Upper 1',
      routineId: 'r-upper-1',
      eventId: null,
      startMs: Date.now(),
      endMs: null,
      status: 'active',
      started: true,
      bwKg: 88.5,
      rpe: null,
      exs: [
        {
          uid: 'u_b1',
          exId: 'barbell-bench-press',
          sets: [
            { id: 'set_b1', w: 225 * KG_PER_LB, r: 8, done: true, kind: 'n', vids: ['vid_bench_1'] },
            { id: 'set_b2', w: 225 * KG_PER_LB, r: 8, done: false, kind: 'n' },
          ],
        },
      ],
    };

    // Snapshot includes exUid/exId and setId/rawWeight/rawReps for Wallboard interactive controls
    const snap = buildWallboardSnapshot({
      now: Date.now(),
      settings: { ...BASE_SETTINGS },
      unit: 'lb',
      hr: { bpm: 115, fresh: true, recentPoints: [] },
      voice: { listening: true, armed: false, wakeWord: 'armory', banner: null, cursor: null },
      cardioSnap: null,
      holdSnap: null,
      todayItems: [],
      routines: [...mockState.routines.values()],
      activeSession: mockState.activeSess,
      elapsedSec: 60,
      rest: null,
      exOf: (id) => mockState.exMap.get(id) ?? mockState.exBench,
      prevOf: () => null,
    });
    expect(snap.lift?.stage?.stations[0].exUid).toBe('u_b1');
    expect(snap.lift?.stage?.stations[0].exId).toBe('barbell-bench-press');
    expect(snap.lift?.stage?.stations[0].sets[0].setId).toBe('set_b1');
    expect(snap.lift?.stage?.stations[0].sets[0].rawWeight).toBe(225);
    expect(snap.lift?.stage?.stations[0].sets[0].rawReps).toBe(8);

    // replay_set plays the saved set clip 1x
    const repRes = await executeRemoteCommand({
      cmdId: 'rc_rep_1',
      action: 'replay_set',
      payload: { exUid: 'u_b1', setId: 'set_b1', loops: 1 },
    });
    expect(repRes.ok).toBe(true);
    const replaySnap = mockState.lastReplay as { loops?: number; url?: string } | null;
    expect(replaySnap?.loops).toBe(1);
    expect(replaySnap?.url).toContain('/clips/2026-12-28/bench_1.mp4');

    // add_exercise appends a new exercise with default 3 sets
    const addExRes = await executeRemoteCommand({
      cmdId: 'rc_addex_1',
      action: 'add_exercise',
      payload: { exId: 'dumbbell-curl', sets: 3 },
    });
    expect(addExRes.ok).toBe(true);
    expect(mockState.activeSess.exs).toHaveLength(2);
    expect(mockState.activeSess.exs[1].exId).toBe('dumbbell-curl');
    expect(mockState.activeSess.exs[1].sets).toHaveLength(3);

    // swap_exercise replaces exercise cleanly preserving set count
    const swapRes = await executeRemoteCommand({
      cmdId: 'rc_swap_1',
      action: 'swap_exercise',
      payload: { exUid: 'u_b1', newExId: 'incline-dumbbell-press' },
    });
    expect(swapRes.ok).toBe(true);
    expect(mockState.activeSess.exs[0].exId).toBe('incline-dumbbell-press');
    expect(mockState.activeSess.exs[0].sets).toHaveLength(2);
  });

  it('finish_workout forwards RPE, defers Wallboard sleep, returns Intervals.icu upload status, and supports post-finish set_session_rpe', async () => {
    const { executeRemoteCommand } = await import('../src/lifts/remote');
    mockState.finishCalls = 0;
    mockState.lastFinishOpts = null;
    mockState.lastSleepDelaySec = null;
    mockState.resyncCalls = [];
    mockState.sessions.clear();
    mockState.activeSess = {
      id: 'sess_wb_fin',
      name: 'Upper 1',
      routineId: 'r-upper-1',
      eventId: null,
      startMs: Date.now() - 2400_000,
      endMs: null,
      status: 'active',
      started: true,
      bwKg: 88.5,
      rpe: null,
      exs: [
        {
          uid: 'u_fin1',
          exId: 'barbell-bench-press',
          sets: [
            { id: 'sf1', w: 225 * KG_PER_LB, r: 5, done: true, kind: 'n' },
            { id: 'sf2', w: 225 * KG_PER_LB, r: 5, done: true, kind: 'n' },
          ],
        },
      ],
    };

    const finRes = await executeRemoteCommand({
      cmdId: 'rc_fin_rpe',
      action: 'finish_workout',
      payload: { unfinishedMode: 'delete', rpe: 8, deferWallboardSleepSec: 180 },
    });
    expect(finRes.ok).toBe(true);
    expect(mockState.finishCalls).toBe(1);
    expect(mockState.lastFinishOpts).toEqual({ rpe: 8 });
    expect(mockState.lastSleepDelaySec).toBe(180);
    expect(finRes.sessionId).toBe('sess_wb_fin');
    expect(finRes.rpe).toBe(8);
    expect(finRes.upload).toBe('done');
    expect(finRes.activityId).toBe('i888001');
    expect(finRes.summary?.sets).toBe(2);

    // Post-finish RPE adjustment works when lifts.active is undefined and triggers resyncSession
    const rpeRes = await executeRemoteCommand({
      cmdId: 'rc_rpe_post',
      action: 'set_session_rpe',
      payload: { sessionId: 'sess_wb_fin', rpe: 9 },
    });
    expect(rpeRes.ok).toBe(true);
    expect(rpeRes.rpe).toBe(9);
    expect(rpeRes.upload).toBe('done');
    expect(mockState.sessions.get('sess_wb_fin')?.rpe).toBe(9);
    expect(mockState.resyncCalls).toEqual(['sess_wb_fin']);
  });
});
