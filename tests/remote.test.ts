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
    routines,
    get activeSess() { return activeSess; },
    set activeSess(v: LiftSession | undefined) { activeSess = v; },
    pushNowCalls: 0,
    finishCalls: 0,
    discardCalls: 0,
    restAdjusts: [] as number[],
    restCleared: 0,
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
  wallboard: { pushNow: () => { mockState.pushNowCalls += 1; } },
}));

vi.mock('../src/wallboard/state', () => ({
  setWallboardHoldState: vi.fn(),
  setWallboardReplay: vi.fn(),
}));

vi.mock('../src/lifts/store', async () => {
  const { Emitter } = await import('../src/emitter');
  return {
    lifts: {
      changed: new Emitter<void>(),
      get active() { return mockState.activeSess; },
      routines: mockState.routines,
      sortedRoutines: () => [...mockState.routines.values()],
      exercise: () => mockState.exBench,
      exOrStub: () => mockState.exBench,
      row: () => undefined,
      bestE1rm: () => null,
      previous: () => null,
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
      finish: vi.fn(async () => {
        mockState.finishCalls += 1;
        const s = mockState.activeSess!;
        s.status = 'done';
        mockState.activeSess = undefined;
        return { session: s };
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
});
