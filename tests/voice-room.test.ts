import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Exercise, LiftSession } from '../src/lifts/types';
import { KG_PER_LB } from '../src/lifts/settings';

const mockState = vi.hoisted(() => {
  const speakCalls: string[] = [];
  const exBench: Exercise = {
    id: 'barbell-bench-press',
    name: 'Barbell Bench Press',
    equip: 'bb',
    type: 'weight',
    primary: ['ch'],
    secondary: ['tr'],
  };
  let activeSess: LiftSession | undefined;
  return {
    speakCalls,
    exBench,
    get activeSess() { return activeSess; },
    set activeSess(v: LiftSession | undefined) { activeSess = v; },
    saveCalls: 0,
  };
});

vi.mock('../src/audio/audio', () => ({ buzz: vi.fn(), audio: { unlock: vi.fn(), chime: vi.fn() } }));

vi.mock('../src/native/service', () => ({
  isNative: () => false,
  ensureNativeVoicePermission: vi.fn(async () => true),
  getNativeVoiceStatus: vi.fn(async () => ({ listening: false, granted: false, available: false })),
  onNativeVoiceResult: vi.fn(() => () => {}),
  setNativeVoiceListening: vi.fn(async () => ({ listening: false, granted: false, available: false })),
  speakNativeVoice: vi.fn(async (text: string) => { mockState.speakCalls.push(text); }),
  setNativeRoomVoiceStream: vi.fn(async () => {}),
  onNativeRoomSse: vi.fn(() => () => {}),
  setNativeWallboardRelayActive: vi.fn(async () => {}),
  onNativeRelayTick: vi.fn(() => () => {}),
  nativeHttpJson: vi.fn(async () => null),
}));

vi.mock('../src/lifts/store', async () => {
  const { Emitter } = await import('../src/emitter');
  return {
    lifts: {
      changed: new Emitter<void>(),
      get active() { return mockState.activeSess; },
      exOrStub: (exId?: string) => {
        if (exId === 'smith-machine-row') {
          return { id: 'smith-machine-row', name: 'Smith Machine Row', equip: 'sm', type: 'weight', primary: ['bk'], secondary: ['bi'] };
        }
        if (exId === 'triceps-isometric-hold') {
          return { id: 'triceps-isometric-hold', name: 'Triceps Isometric Hold', equip: 'cb', type: 'time', primary: ['tr'], secondary: [] };
        }
        return mockState.exBench;
      },
      previous: () => null,
      saveSession: () => { mockState.saveCalls += 1; },
    },
  };
});

vi.mock('../src/lifts/active', async () => {
  const { Emitter } = await import('../src/emitter');
  return {
    active: {
      tick: new Emitter<void>(),
      restChanged: new Emitter<void>(),
      rest: null,
      ensureStarted: vi.fn(),
      afterSetLogged: vi.fn(),
      clearRest: vi.fn(),
      adjustRest: vi.fn(),
      pause: vi.fn(() => false),
      resume: vi.fn(() => false),
      resetIfNoneLogged: vi.fn(),
      restSecFor: () => 90,
      startRest: vi.fn(),
    },
  };
});

vi.mock('../src/lifts/gymCam', async () => {
  const { Emitter } = await import('../src/emitter');
  return {
    gymCam: {
      changed: new Emitter<void>(),
      online: false,
      isArmed: () => false,
      isSaving: () => false,
      stopAndSaveArmed: vi.fn(async () => []),
      autoClipRecent: vi.fn(async () => []),
      discardSetClips: vi.fn(async () => 0),
      syncPendingAttachments: vi.fn(async () => 0),
    },
  };
});

import { gymCam } from '../src/lifts/gymCam';
import { getSettings, updateSettings } from '../src/store/settings';
import { formatWakeDisplay, voice, type AbMicSample } from '../src/lifts/voice';
import { SET_CONFIRM_TAGS, parseVoiceTranscript } from '../src/lifts/voiceParser';

function makeBenchSession(id: string): LiftSession {
  return {
    id,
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
        { id: 's1', w: 185 * KG_PER_LB, r: 8, done: false, kind: 'n', wAuto: true, rAuto: true },
        { id: 's2', w: 185 * KG_PER_LB, r: 8, done: false, kind: 'n', wAuto: true, rAuto: true },
      ],
    }],
    rpe: null,
    bwKg: 88.5,
  };
}

describe('VoiceController room source relay', () => {
  beforeEach(() => {
    mockState.speakCalls.length = 0;
    mockState.saveCalls = 0;
    vi.mocked(gymCam.discardSetClips).mockClear();
    vi.mocked(gymCam.autoClipRecent).mockClear();
    vi.mocked(gymCam.stopAndSaveArmed).mockClear();
    voice.listening = false;
    voice.roomOnline = false;
    voice.roomListening = false;
    voice.roomWakeWord = '';
    voice.roomWakeEngine = '';
    voice.armedUntilMs = 0;
    voice.lastAction = null;
    voice.lastHeard = '';
    (voice as unknown as { lastSpokenText: string; lastSpokenAt: number }).lastSpokenText = '';
    (voice as unknown as { lastSpokenText: string; lastSpokenAt: number }).lastSpokenAt = 0;
    (voice as unknown as { lastCommitModeLocalAt: number }).lastCommitModeLocalAt = 0;
    updateSettings({
      voiceSetCommitMode: 'voice',
      voiceEnabled: false,
      voiceRoomEnabled: true,
      voiceWakeWord: 'armory',
      voiceRoomWakeWord: '',
      voiceRoomWakeEngine: '',
    });
  });

  it('logs set from room source without turning on phone listening, deduplicates, and skips Pixel TTS when OptiPlex ack speaks', async () => {
    const sess = makeBenchSession('sess_room_1');
    mockState.activeSess = sess;
    const fetchMock = vi.fn(async () => ({
      ok: true,
      json: async () => ({ ok: true, spoke: true }),
    }));
    vi.stubGlobal('fetch', fetchMock);
    try {
      voice.receiveExternalEvent({
        transcript: 'Armory 225 for 8',
        isFinal: true,
        source: 'room',
        state: 'room',
      });
      await new Promise((r) => setTimeout(r, 15));

      expect(voice.listening).toBe(false);
      expect(sess.exs[0].sets[0].done).toBe(true);
      expect(Math.round((sess.exs[0].sets[0].w ?? 0) / KG_PER_LB)).toBe(225);
      expect(sess.exs[0].sets[0].r).toBe(8);
      expect(mockState.saveCalls).toBe(1);
      expect(fetchMock).toHaveBeenCalledTimes(1);
      const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
      expect(url).toContain('/api/voice/ack');
      const ackBody = JSON.parse(String(init.body)) as { armed?: boolean; speech?: string };
      expect(ackBody.armed).toBe(false);
      expect(ackBody.speech).toMatch(new RegExp(`^225 for 8, (${SET_CONFIRM_TAGS.join('|')})$`));
      expect(mockState.speakCalls).toEqual([]);

      // Immediate duplicate from room source is ignored
      voice.receiveExternalEvent({
        transcript: 'Armory 225 for 8',
        isFinal: true,
        source: 'room',
        state: 'room',
      });
      expect(sess.exs[0].sets[1].done).toBe(false);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('falls back to Pixel TTS readback if OptiPlex ack returns spoke=false or fails', async () => {
    const sess = makeBenchSession('sess_room_2');
    mockState.activeSess = sess;
    const fetchMock = vi.fn(async () => ({
      ok: true,
      json: async () => ({ ok: true, spoke: false }),
    }));
    vi.stubGlobal('fetch', fetchMock);
    try {
      voice.receiveExternalEvent({
        transcript: 'Armory 195 for 10',
        isFinal: true,
        source: 'room',
        state: 'room',
      });
      await new Promise((r) => setTimeout(r, 20));
      expect(sess.exs[0].sets[0].done).toBe(true);
      expect(mockState.speakCalls).toHaveLength(1);
      const re1 = new RegExp(`^195 for 10, (${SET_CONFIRM_TAGS.join('|')})$`);
      const m1 = mockState.speakCalls[0].match(re1);
      expect(m1).not.toBeNull();

      voice.receiveExternalEvent({
        transcript: 'Armory 205 for 8',
        isFinal: true,
        source: 'room',
        state: 'room',
      });
      await new Promise((r) => setTimeout(r, 20));
      expect(sess.exs[0].sets[1].done).toBe(true);
      expect(mockState.speakCalls).toHaveLength(2);
      const re2 = new RegExp(`^205 for 8, (${SET_CONFIRM_TAGS.join('|')})$`);
      const m2 = mockState.speakCalls[1].match(re2);
      expect(m2).not.toBeNull();
      expect(m2![1]).not.toBe(m1![1]);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('logs set once during passive Dual-Mic A/B Benchmark while posting both samples and isolates Shootout capture', async () => {
    const sess = makeBenchSession('sess_ab_1');
    mockState.activeSess = sess;
    const abPosts: Record<string, unknown>[] = [];
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url).includes('/api/voice/ab/sample') && init?.body) {
        abPosts.push(JSON.parse(String(init.body)));
        return { ok: true, json: async () => ({ ok: true }) };
      }
      return { ok: true, json: async () => ({ ok: true, spoke: true }) };
    });
    vi.stubGlobal('fetch', fetchMock);
    updateSettings({ voiceAbCompare: true });
    try {
      voice.receiveExternalEvent({
        transcript: 'Armory 225 for 8',
        isFinal: true,
        source: 'mic',
        state: 'listening',
      });
      voice.receiveExternalEvent({
        transcript: 'Armory 225 for 8',
        isFinal: true,
        source: 'room',
        state: 'room',
      });
      await new Promise((r) => setTimeout(r, 20));

      // Only Set 1 is logged; Set 2 was NOT double-logged by the second mic!
      expect(sess.exs[0].sets[0].done).toBe(true);
      expect(sess.exs[0].sets[1].done).toBe(false);
      expect(abPosts).toHaveLength(2);
      expect(abPosts[0]).toMatchObject({ source: 'mic', matched: true, intentKey: 'log:225:8:_', executed: true });
      expect(abPosts[1]).toMatchObject({ source: 'room', matched: true, intentKey: 'log:225:8:_', executed: false });

      // Shootout mode captures both mics without modifying workout sets
      const captured: AbMicSample[] = [];
      await voice.startShootout((smp) => captured.push(smp));
      voice.receiveExternalEvent({ transcript: 'Armory skip rest', isFinal: true, source: 'mic', state: 'listening' });
      voice.receiveExternalEvent({ transcript: 'Armory skip rest', isFinal: true, source: 'room', state: 'room' });
      expect(captured).toHaveLength(2);
      expect(captured.map((c) => c.source)).toEqual(['mic', 'room']);
      expect(sess.exs[0].sets[1].done).toBe(false);
    } finally {
      voice.stopShootout();
      updateSettings({ voiceAbCompare: false });
      vi.unstubAllGlobals();
    }
  });

  it('commits stable phone mic partial transcripts after 650ms under background noise and dedups late isFinal', () => {
    const sess = makeBenchSession('sess_partial_commit');
    mockState.activeSess = sess;
    vi.useFakeTimers();
    try {
      voice.receiveExternalEvent({
        transcript: 'Armory 225 for 8',
        isFinal: false,
        source: 'mic',
        state: 'listening',
      });
      expect(sess.exs[0].sets[0].done).toBe(false);

      vi.advanceTimersByTime(700);
      expect(sess.exs[0].sets[0].done).toBe(true);
      expect(Math.round((sess.exs[0].sets[0].w ?? 0) / KG_PER_LB)).toBe(225);
      expect(sess.exs[0].sets[0].r).toBe(8);
      expect(mockState.saveCalls).toBe(1);

      // Late final arrival for the same command must not double-log Set 2
      voice.receiveExternalEvent({
        transcript: 'Armory 225 for 8 please',
        isFinal: true,
        source: 'mic',
        state: 'listening',
      });
      expect(sess.exs[0].sets[1].done).toBe(false);
    } finally {
      vi.useRealTimers();
    }
  });

  it('routes phone-mic readback to OptiPlex Andrew speaker when room stream is online and deduplicates identical speech within 2.5s', async () => {
    const sess = makeBenchSession('sess_unified_voice');
    mockState.activeSess = sess;
    voice.roomOnline = true;
    updateSettings({ voiceRoomEnabled: true, gymCamEnabled: true });
    const ackBodies: { speech?: string; setCommitMode?: string }[] = [];
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url).includes('/api/voice/ack') && init?.body) {
        ackBodies.push(JSON.parse(String(init.body)) as { speech?: string; setCommitMode?: string });
        return { ok: true, json: async () => ({ ok: true, spoke: true }) };
      }
      return { ok: true, json: async () => ({ ok: true }) };
    });
    vi.stubGlobal('fetch', fetchMock);
    try {
      voice.receiveExternalEvent({
        transcript: 'Armory 225 for 5',
        isFinal: true,
        source: 'mic',
        state: 'listening',
      });
      await new Promise((r) => setTimeout(r, 15));

      expect(sess.exs[0].sets[0].done).toBe(true);
      expect(ackBodies).toHaveLength(1);
      expect(ackBodies[0].speech).toMatch(new RegExp(`^225 for 5, (${SET_CONFIRM_TAGS.join('|')})$`));
      expect(ackBodies[0].setCommitMode).toBe('voice');
      expect(mockState.speakCalls).toEqual([]);

      // Repeating identical confirmation text within 2.5s via direct mic fallback does not double-speak
      voice.roomOnline = false;
      (voice as unknown as { speakWithSource: (s: string | null, src: 'mic' | 'room', n: { text: string; kind: 'ok'; atMs: number }) => void })
        .speakWithSource(ackBodies[0].speech!, 'mic', { text: 'dup', kind: 'ok', atMs: Date.now() });
      expect(mockState.speakCalls).toEqual([]);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('syncs setCommitMode to /api/voice/config, forwards setCommitMode in /api/voice/ack, and skips Pixel TTS on logged sets when chime mode is active offline', async () => {
    const sess = makeBenchSession('sess_commit_mode');
    mockState.activeSess = sess;
    updateSettings({ voiceRoomEnabled: true, gymCamEnabled: true, voiceReadback: true });
    const configBodies: { setCommitMode?: string }[] = [];
    const ackBodies: { speech?: string; text?: string; kind?: string; setCommitMode?: string }[] = [];
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url).includes('/api/voice/config') && init?.body) {
        configBodies.push(JSON.parse(String(init.body)) as { setCommitMode?: string });
        return { ok: true, json: async () => ({ ok: true }) };
      }
      if (String(url).includes('/api/voice/ack') && init?.body) {
        ackBodies.push(JSON.parse(String(init.body)) as { speech?: string; text?: string; kind?: string; setCommitMode?: string });
        return { ok: true, json: async () => ({ ok: true, spoke: false }) };
      }
      return { ok: true, json: async () => ({ ok: true }) };
    });
    vi.stubGlobal('fetch', fetchMock);
    try {
      voice.setCommitMode('chime');
      await new Promise((r) => setTimeout(r, 15));
      expect(getSettings().voiceSetCommitMode).toBe('chime');
      expect(configBodies).toEqual([{ setCommitMode: 'chime' }]);

      // Online room set log forwards setCommitMode:'chime' and does NOT fall back to Pixel TTS even if spoke=false
      voice.roomOnline = true;
      voice.receiveExternalEvent({
        transcript: 'Armory 225 for 6',
        isFinal: true,
        source: 'mic',
        state: 'listening',
      });
      await new Promise((r) => setTimeout(r, 15));
      expect(ackBodies).toHaveLength(1);
      expect(ackBodies[0].setCommitMode).toBe('chime');
      expect(mockState.speakCalls).toEqual([]);

      // Offline logged set in chime mode skips Pixel TTS; switching back to voice enables spoken readback
      voice.roomOnline = false;
      (voice as unknown as { lastSpokenText: string; lastSpokenAt: number }).lastSpokenAt = 0;
      voice.receiveExternalEvent({
        transcript: 'Armory 225 for 7',
        isFinal: true,
        source: 'mic',
        state: 'listening',
      });
      await new Promise((r) => setTimeout(r, 15));
      expect(sess.exs[0].sets[1].done).toBe(true);
      expect(mockState.speakCalls).toEqual([]);

      voice.setCommitMode('voice');
      expect(getSettings().voiceSetCommitMode).toBe('voice');
      (voice as unknown as { speakWithSource: (s: string | null, src: 'mic' | 'room', n: { text: string; kind: 'ok'; atMs: number }) => void })
        .speakWithSource('225 for 9, check', 'mic', { text: '✓ 2 Barbell Bench Press · 225 lb × 9', kind: 'ok', atMs: Date.now() });
      expect(mockState.speakCalls).toEqual(['225 for 9, check']);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('goes back to previous edited set on "Armory, back" / "Armory, undo" and restores pre-action snapshot + forward suggestions', () => {
    const sess = makeBenchSession('sess_back_undo');
    mockState.activeSess = sess;
    voice.cursor = null;

    // 1. Log Set 1 with RPE -> forward-fills Set 2 and advances cursor to Set 2
    voice.receiveExternalEvent({
      transcript: 'Armory 225 for 8 rpe 8.5',
      isFinal: true,
      source: 'mic',
      state: 'listening',
    });
    expect(sess.exs[0].sets[0].done).toBe(true);
    expect(Math.round((sess.exs[0].sets[0].w ?? 0) / KG_PER_LB)).toBe(225);
    expect(sess.exs[0].sets[0].r).toBe(8);
    expect(sess.exs[0].sets[0].rpe).toBe(8.5);
    expect(Math.round((sess.exs[0].sets[1].w ?? 0) / KG_PER_LB)).toBe(225);
    expect(voice.cursor).toEqual({ exUid: 'u1', setId: 's2' });

    // 2. "Armory, back" returns cursor to s1, restores s1 pre-log hint (185x8), restores s2 auto suggestion, and clears rest timer
    voice.receiveExternalEvent({
      transcript: 'Armory, back',
      isFinal: true,
      source: 'mic',
      state: 'listening',
    });
    expect(voice.cursor).toEqual({ exUid: 'u1', setId: 's1' });
    expect(Math.round((sess.exs[0].sets[0].w ?? 0) / KG_PER_LB)).toBe(185);
    expect(sess.exs[0].sets[0]).toMatchObject({ id: 's1', r: 8, done: false, wAuto: true, rAuto: true });
    expect(sess.exs[0].sets[0].rpe).toBeUndefined();
    expect(sess.exs[0].sets[0].at).toBeUndefined();
    expect(Math.round((sess.exs[0].sets[1].w ?? 0) / KG_PER_LB)).toBe(185);
    expect(sess.exs[0].sets[1].wAuto).toBe(true);
    expect(sess.exs[0].sets[1].r).toBe(8);
    expect(sess.exs[0].sets[1].rAuto).toBe(true);

    // 3. Re-speaking the corrected numbers logs directly onto s1 (and carries 205x10 to s2)
    voice.receiveExternalEvent({
      transcript: 'Armory 205 for 10',
      isFinal: true,
      source: 'mic',
      state: 'listening',
    });
    expect(sess.exs[0].sets[0].done).toBe(true);
    expect(Math.round((sess.exs[0].sets[0].w ?? 0) / KG_PER_LB)).toBe(205);
    expect(sess.exs[0].sets[0].r).toBe(10);

    // 4. Manual touch edit tracked via recordEditedSet + "Armory, undo" restores s2 to carried 205x10 (not blank null)
    voice.recordEditedSet(sess.id, 'u1', 's2', sess.exs[0].sets);
    sess.exs[0].sets[1].w = 215 * KG_PER_LB;
    sess.exs[0].sets[1].r = 9;
    sess.exs[0].sets[1].done = true;
    sess.exs[0].sets[1].at = Date.now();
    voice.receiveExternalEvent({
      transcript: 'Armory, undo',
      isFinal: true,
      source: 'mic',
      state: 'listening',
    });
    expect(voice.cursor).toEqual({ exUid: 'u1', setId: 's2' });
    expect(Math.round((sess.exs[0].sets[1].w ?? 0) / KG_PER_LB)).toBe(205);
    expect(sess.exs[0].sets[1]).toMatchObject({ id: 's2', r: 10, done: false, wAuto: true, rAuto: true });

    // 5. Next undo pops Step 3's snapshot -> restores s1 to 185x8 (pre-action hint)
    voice.receiveExternalEvent({
      transcript: 'Armory go back',
      isFinal: true,
      source: 'mic',
      state: 'listening',
    });
    expect(voice.cursor).toEqual({ exUid: 'u1', setId: 's1' });
    expect(Math.round((sess.exs[0].sets[0].w ?? 0) / KG_PER_LB)).toBe(185);
    expect(sess.exs[0].sets[0]).toMatchObject({ id: 's1', r: 8, done: false });

    // 6. True empty-stack fallback still unchecks the latest completed set while keeping 210x11
    sess.exs[0].sets[0].w = 210 * KG_PER_LB;
    sess.exs[0].sets[0].r = 11;
    sess.exs[0].sets[0].wAuto = false;
    sess.exs[0].sets[0].rAuto = false;
    sess.exs[0].sets[0].done = true;
    sess.exs[0].sets[0].at = Date.now();
    voice.receiveExternalEvent({
      transcript: 'Armory, undo',
      isFinal: true,
      source: 'mic',
      state: 'listening',
    });
    expect(voice.cursor).toEqual({ exUid: 'u1', setId: 's1' });
    expect(Math.round((sess.exs[0].sets[0].w ?? 0) / KG_PER_LB)).toBe(210);
    expect(sess.exs[0].sets[0]).toMatchObject({ id: 's1', r: 11, done: false });
  });

  it('handles "Armory switch views" synchronously, speaking "No other views" when none exist and switching view otherwise', async () => {
    const sess = makeBenchSession('sess_switch_views');
    mockState.activeSess = sess;
    const ackBodies: { speech?: string; text?: string; kind?: string }[] = [];
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url).includes('/api/voice/ack') && init?.body) {
        ackBodies.push(JSON.parse(String(init.body)) as { speech?: string; text?: string; kind?: string });
        return { ok: true, json: async () => ({ ok: true, spoke: true }) };
      }
      return { ok: true, json: async () => ({ ok: true }) };
    });
    vi.stubGlobal('fetch', fetchMock);
    try {
      voice.switchViewHandler = () => ({ ok: false, text: 'No other views', speech: 'No other views' });
      voice.receiveExternalEvent({
        transcript: 'Armory switch views',
        isFinal: true,
        source: 'room',
        state: 'room',
      });
      await new Promise((r) => setTimeout(r, 15));
      expect(voice.lastAction?.text).toBe('No other views');
      expect(voice.lastAction?.kind).toBe('warn');
      expect(ackBodies).toHaveLength(1);
      expect(ackBodies[0].speech).toBe('No other views');

      // Wait past same-source 450ms dedup window (by resetting lastFinalAt) and test multi-view switch
      (voice as unknown as { lastFinalAt: number }).lastFinalAt = 0;
      voice.switchViewHandler = () => ({
        ok: true,
        text: 'TV view → Smith Wide (2/2)',
        speech: 'Switching to Smith Wide',
      });
      voice.receiveExternalEvent({
        transcript: 'Armory switch views',
        isFinal: true,
        source: 'room',
        state: 'room',
      });
      await new Promise((r) => setTimeout(r, 15));
      expect(voice.lastAction?.text).toBe('TV view → Smith Wide (2/2)');
      expect(voice.lastAction?.kind).toBe('info');
      expect(ackBodies).toHaveLength(2);
      expect(ackBodies[1].speech).toBe('Switching to Smith Wide');
    } finally {
      voice.switchViewHandler = null;
      vi.unstubAllGlobals();
    }
  });

  it('handles go to exercise N set N, uncheck (preserving numbers), relog advancing past done sets, clear, and silent cancel/nevermind', async () => {
    const sess: LiftSession = {
      id: 'sess_nav_uncheck',
      name: 'Upper 1',
      routineId: null,
      eventId: null,
      startMs: Date.now() - 60_000,
      endMs: null,
      status: 'active',
      started: true,
      exs: [
        {
          uid: 'u1',
          exId: 'barbell-bench-press',
          ss: true,
          sets: [
            { id: 's1', w: 135 * KG_PER_LB, r: 10, done: true, at: 1_001_000, kind: 'n' },
            { id: 's2', w: 185 * KG_PER_LB, r: 8, done: true, at: 1_002_000, kind: 'n' },
            { id: 's3', w: 185 * KG_PER_LB, r: 8, done: false, kind: 'n' },
          ],
        },
        {
          uid: 'u2',
          exId: 'barbell-row',
          sets: [
            { id: 'r1', w: 155 * KG_PER_LB, r: 8, done: true, at: 1_003_000, kind: 'n' },
            { id: 'r2', w: 155 * KG_PER_LB, r: 8, done: false, kind: 'n' },
          ],
        },
      ],
      rpe: null,
      bwKg: 88.5,
    };
    mockState.activeSess = sess;
    mockState.speakCalls.length = 0;

    // 1. Go to exercise 1, set 2 (checked) -> cursor lands explicitly on s2
    const jRes = voice.runTextCommand('go to exercise 1, set 2');
    expect(jRes?.text).toContain('Set 2');
    expect(voice.cursor).toEqual({ exUid: 'u1', setId: 's2', explicit: true });

    // 2. Uncheck -> pulls ONLY the checkmark, keeps 185 x 8, keeps cursor on s2
    voice.runTextCommand('uncheck');
    expect(sess.exs[0].sets[1].done).toBe(false);
    expect(Math.round((sess.exs[0].sets[1].w ?? 0) / KG_PER_LB)).toBe(185);
    expect(sess.exs[0].sets[1].r).toBe(8);
    expect(voice.cursor).toEqual({ exUid: 'u1', setId: 's2' });

    // 3. Log "50 for 10" -> updates s2 to 50 x 10, marks checked, advances to next undone set (r2 in superset)
    voice.runTextCommand('50 for 10');
    expect(sess.exs[0].sets[1].done).toBe(true);
    expect(Math.round((sess.exs[0].sets[1].w ?? 0) / KG_PER_LB)).toBe(50);
    expect(sess.exs[0].sets[1].r).toBe(10);
    expect(voice.cursor).toEqual({ exUid: 'u2', setId: 'r2' });

    // 4. Jump to exercise 1, set 1 and say "clear" -> clears w/r/done and keeps cursor on s1
    voice.runTextCommand('go to exercise 1, set 1');
    expect(voice.cursor).toEqual({ exUid: 'u1', setId: 's1', explicit: true });
    voice.runTextCommand('clear');
    expect(sess.exs[0].sets[0].done).toBe(false);
    expect(sess.exs[0].sets[0].w).toBeNull();
    expect(sess.exs[0].sets[0].r).toBeNull();
    expect(voice.cursor).toEqual({ exUid: 'u1', setId: 's1' });

    // 5. Silent cancel / nevermind while armed -> disarms with ZERO toast, ZERO TTS, ZERO ackRoom, ZERO undo
    const fetchMock = vi.fn(async () => ({ ok: true, json: async () => ({ ok: true, spoke: false }) }));
    vi.stubGlobal('fetch', fetchMock);
    const toasts: string[] = [];
    const offToast = voice.toasted.on((t) => toasts.push(t.msg));
    try {
      voice.receiveExternalEvent({ transcript: 'Armory', isFinal: true, source: 'room', state: 'room' });
      expect(voice.isArmed()).toBe(true);
      const armedNotice = voice.lastAction;
      const callsBefore = fetchMock.mock.calls.length;
      mockState.speakCalls.length = 0;

      voice.receiveExternalEvent({ transcript: 'nevermind', isFinal: true, source: 'room', state: 'room' });
      await new Promise((r) => setTimeout(r, 15));
      expect(voice.isArmed()).toBe(false);
      expect(toasts).toEqual([]);
      expect(mockState.speakCalls).toEqual([]);
      expect(voice.lastAction).toBe(armedNotice);
      expect(fetchMock.mock.calls.length).toBe(callsBefore);
      expect(sess.exs[0].sets[1].done).toBe(true); // Did NOT undo s2!
    } finally {
      offToast();
      vi.unstubAllGlobals();
    }
  });

  it('auto-syncs Room Mic wakeWord and wakeEngine from /api/voice/status, preserves fallback for Phone Mic, and tests both phrases', async () => {
    const sess = makeBenchSession('sess_wake_sync');
    mockState.activeSess = sess;
    updateSettings({ gymCamEnabled: true, voiceRoomEnabled: true, voiceEnabled: false, voiceWakeWord: 'armory' });
    const fetchMock = vi.fn(async (url: string) => {
      if (String(url).includes('/api/voice/status')) {
        return {
          ok: true,
          json: async () => ({
            ready: true,
            listening: true,
            device: 'Anker PowerConf S330',
            wakeWord: 'hey jarvis',
            wakeEngine: 'openwakeword',
            setCommitMode: 'voice',
          }),
        };
      }
      return { ok: true, json: async () => ({ ok: true }) };
    });
    vi.stubGlobal('fetch', fetchMock);
    try {
      await voice.refreshRoomStatus();
      expect(voice.roomOnline).toBe(true);
      expect(voice.roomWakeWord).toBe('hey jarvis');
      expect(voice.roomWakeEngine).toBe('openwakeword');
      expect(getSettings().voiceRoomWakeWord).toBe('hey jarvis');
      expect(getSettings().voiceRoomWakeEngine).toBe('openwakeword');
      expect(voice.activeWakeWord()).toBe('hey jarvis');
      expect(formatWakeDisplay(voice.activeWakeWord())).toBe('Hey Jarvis');

      // Settings testPhrase accepts both the synced Room Mic wake word and the Phone Mic fallback
      mockState.activeSess = undefined;
      expect(voice.testPhrase('hey jarvis 225 for 8').matched).toBe(true);
      expect(voice.testPhrase('armory 225 for 8').matched).toBe(true);

      // Away fallback: when Phone Mic is enabled and Room Mic is offline, activeWakeWord uses voiceWakeWord
      voice.roomOnline = false;
      voice.roomListening = false;
      updateSettings({ voiceEnabled: true, voiceRoomEnabled: true });
      expect(voice.activeWakeWord()).toBe('armory');
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('discards attached/in-flight Gym Cam clips on clicker uncheck, voice undo, and voice clear', async () => {
    const sess = makeBenchSession('sess_discard_voice');
    mockState.activeSess = sess;
    const fetchMock = vi.fn(async () => ({ ok: true, json: async () => ({ ok: true, spoke: true }) }));
    vi.stubGlobal('fetch', fetchMock);
    try {
      // 1. Check s1 via clicker/voice, then triple-click ("uncheck")
      voice.receiveExternalEvent({ transcript: 'Armory, done', isFinal: true, source: 'room', state: 'room' });
      expect(sess.exs[0].sets[0].done).toBe(true);
      voice.receiveExternalEvent({ transcript: 'Armory, uncheck', isFinal: true, source: 'room', state: 'room' });
      expect(sess.exs[0].sets[0].done).toBe(false);
      expect(gymCam.discardSetClips).toHaveBeenCalledTimes(1);
      expect(vi.mocked(gymCam.discardSetClips).mock.calls[0][2].id).toBe('s1');

      // 2. Check s1 again, then voice "undo"
      voice.receiveExternalEvent({ transcript: 'Armory, done', isFinal: true, source: 'room', state: 'room' });
      expect(sess.exs[0].sets[0].done).toBe(true);
      voice.receiveExternalEvent({ transcript: 'Armory, undo', isFinal: true, source: 'room', state: 'room' });
      expect(sess.exs[0].sets[0].done).toBe(false);
      expect(gymCam.discardSetClips).toHaveBeenCalledTimes(2);
      expect(vi.mocked(gymCam.discardSetClips).mock.calls[1][2].id).toBe('s1');

      // 3. Check s1 again, jump cursor back to s1, then voice "clear"
      voice.receiveExternalEvent({ transcript: 'Armory, done', isFinal: true, source: 'room', state: 'room' });
      expect(sess.exs[0].sets[0].done).toBe(true);
      voice.receiveExternalEvent({ transcript: 'Armory, go to set 1', isFinal: true, source: 'room', state: 'room' });
      voice.receiveExternalEvent({ transcript: 'Armory, clear', isFinal: true, source: 'room', state: 'room' });
      expect(sess.exs[0].sets[0].done).toBe(false);
      expect(gymCam.discardSetClips).toHaveBeenCalledTimes(3);
      expect(vi.mocked(gymCam.discardSetClips).mock.calls[2][2].id).toBe('s1');
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('amends the most recently checked set in-place via "last set was / change last set to / modify last set" while preserving check, clip, rest, and cursor', async () => {
    const sess = makeBenchSession('sess_amend_last');
    sess.exs[0].sets[0].vids = ['vid_s1'];
    mockState.activeSess = sess;
    const fetchMock = vi.fn(async () => ({ ok: true, json: async () => ({ ok: true, spoke: true }) }));
    vi.stubGlobal('fetch', fetchMock);
    try {
      // Check s1 with pre-filled 185 x 8 -> cursor moves to s2
      voice.receiveExternalEvent({ transcript: 'Armory, done', isFinal: true, source: 'room', state: 'room' });
      const origAt = sess.exs[0].sets[0].at;
      expect(sess.exs[0].sets[0].done).toBe(true);
      expect(origAt).toBeTypeOf('number');
      expect(voice.cursor).toEqual({ exUid: 'u1', setId: 's2' });
      vi.mocked(gymCam.autoClipRecent).mockClear();

      // 1. "last set was 225 for 10" -> updates s1 to 225 x 10, carries to s2, keeps check/at/clip/cursor, zero discard/autoClip
      voice.receiveExternalEvent({ transcript: 'Armory, last set was 225 for 10', isFinal: true, source: 'room', state: 'room' });
      expect(sess.exs[0].sets[0].done).toBe(true);
      expect(sess.exs[0].sets[0].at).toBe(origAt);
      expect(sess.exs[0].sets[0].vids).toEqual(['vid_s1']);
      expect(Math.round((sess.exs[0].sets[0].w ?? 0) / KG_PER_LB)).toBe(225);
      expect(sess.exs[0].sets[0].r).toBe(10);
      expect(Math.round((sess.exs[0].sets[1].w ?? 0) / KG_PER_LB)).toBe(225);
      expect(sess.exs[0].sets[1].r).toBe(10);
      expect(voice.cursor).toEqual({ exUid: 'u1', setId: 's2' });
      expect(gymCam.discardSetClips).not.toHaveBeenCalled();
      expect(gymCam.autoClipRecent).not.toHaveBeenCalled();

      // 2. "change last set to 235 for 6"
      voice.receiveExternalEvent({ transcript: 'Armory, change last set to 235 for 6', isFinal: true, source: 'room', state: 'room' });
      expect(Math.round((sess.exs[0].sets[0].w ?? 0) / KG_PER_LB)).toBe(235);
      expect(sess.exs[0].sets[0].r).toBe(6);

      // 3. "modify last set 225 for 9"
      voice.receiveExternalEvent({ transcript: 'Armory, modify last set 225 for 9', isFinal: true, source: 'room', state: 'room' });
      expect(Math.round((sess.exs[0].sets[0].w ?? 0) / KG_PER_LB)).toBe(225);
      expect(sess.exs[0].sets[0].r).toBe(9);

      // 4. "last set was 10 reps" (keeps 225) + "last set was rpe 8.5"
      voice.receiveExternalEvent({ transcript: 'Armory, last set was 10 reps', isFinal: true, source: 'room', state: 'room' });
      expect(Math.round((sess.exs[0].sets[0].w ?? 0) / KG_PER_LB)).toBe(225);
      expect(sess.exs[0].sets[0].r).toBe(10);
      voice.receiveExternalEvent({ transcript: 'Armory, last set was rpe 8.5', isFinal: true, source: 'room', state: 'room' });
      expect(sess.exs[0].sets[0].rpe).toBe(8.5);
      expect(sess.exs[0].sets[0].done).toBe(true);
      expect(sess.exs[0].sets[0].vids).toEqual(['vid_s1']);

      // 5. Voice "undo" reverts the RPE edit without unchecking s1 or discarding its clip
      voice.receiveExternalEvent({ transcript: 'Armory, undo', isFinal: true, source: 'room', state: 'room' });
      expect(sess.exs[0].sets[0].rpe).toBeUndefined();
      expect(sess.exs[0].sets[0].done).toBe(true);
      expect(sess.exs[0].sets[0].vids).toEqual(['vid_s1']);
      expect(gymCam.discardSetClips).not.toHaveBeenCalled();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('logs "10 reps" identically to "for 10" (keeps prefilled weight, updates reps, marks done, advances cursor, matches readback)', async () => {
    const sess = makeBenchSession('sess_n_reps_parity');
    mockState.activeSess = sess;
    voice.cursor = null;
    const ackBodies: { speech?: string; text?: string }[] = [];
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url).includes('/api/voice/ack') && init?.body) {
        ackBodies.push(JSON.parse(String(init.body)) as { speech?: string; text?: string });
        return { ok: true, json: async () => ({ ok: true, spoke: true }) };
      }
      return { ok: true, json: async () => ({ ok: true }) };
    });
    vi.stubGlobal('fetch', fetchMock);
    try {
      voice.receiveExternalEvent({
        transcript: 'Armory, 10 reps',
        isFinal: true,
        source: 'room',
        state: 'room',
      });
      await new Promise((r) => setTimeout(r, 15));

      expect(sess.exs[0].sets[0].done).toBe(true);
      expect(Math.round((sess.exs[0].sets[0].w ?? 0) / KG_PER_LB)).toBe(185);
      expect(sess.exs[0].sets[0].r).toBe(10);
      expect(voice.cursor).toEqual({ exUid: 'u1', setId: 's2' });
      expect(ackBodies).toHaveLength(1);
      expect(ackBodies[0].speech).toMatch(new RegExp(`^For 10, (${SET_CONFIRM_TAGS.join('|')})$`));

      voice.receiveExternalEvent({
        transcript: 'Armory, for 10',
        isFinal: true,
        source: 'room',
        state: 'room',
      });
      await new Promise((r) => setTimeout(r, 15));

      expect(sess.exs[0].sets[1].done).toBe(true);
      expect(Math.round((sess.exs[0].sets[1].w ?? 0) / KG_PER_LB)).toBe(185);
      expect(sess.exs[0].sets[1].r).toBe(10);
      expect(ackBodies).toHaveLength(2);
      expect(ackBodies[1].speech).toMatch(new RegExp(`^For 10, (${SET_CONFIRM_TAGS.join('|')})$`));
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('suppresses silentArm and stale lone-wake SSE frames while processing fresh command transcripts', async () => {
    const sess = makeBenchSession('sess_sse_guard');
    mockState.activeSess = sess;
    const fetchMock = vi.fn(async () => ({
      ok: true,
      json: async () => ({ ok: true, spoke: true }),
    }));
    vi.stubGlobal('fetch', fetchMock);
    try {
      // 1. silentArm: true from clicker/manual wake must NOT arm or post /api/voice/ack
      voice.receiveRoomSseFrame(JSON.stringify({
        type: 'transcript',
        id: 9001,
        tsMs: Date.now(),
        transcript: 'Hey Jarvis',
        candidates: ['Hey Jarvis'],
        wakeWord: 'hey jarvis',
        silentArm: true,
      }));
      await new Promise((r) => setTimeout(r, 15));
      expect(voice.isArmed()).toBe(false);
      expect(fetchMock).not.toHaveBeenCalled();

      // 2. Stale lone-wake frame (>4s old) must NOT arm or post /api/voice/ack
      voice.receiveRoomSseFrame(JSON.stringify({
        type: 'transcript',
        id: 9002,
        tsMs: Date.now() - 10_000,
        transcript: 'Hey Jarvis',
        candidates: ['Hey Jarvis'],
        wakeWord: 'hey jarvis',
      }));
      await new Promise((r) => setTimeout(r, 15));
      expect(voice.isArmed()).toBe(false);
      expect(fetchMock).not.toHaveBeenCalled();

      // 3. Real command transcript still logs set & posts /api/voice/ack
      voice.receiveRoomSseFrame(JSON.stringify({
        type: 'transcript',
        id: 9003,
        tsMs: Date.now(),
        transcript: 'Armory, 225 for 10',
        candidates: ['Armory, 225 for 10'],
        wakeWord: 'armory',
      }));
      await new Promise((r) => setTimeout(r, 15));
      expect(sess.exs[0].sets[0].done).toBe(true);
      expect(Math.round((sess.exs[0].sets[0].w ?? 0) / KG_PER_LB)).toBe(225);
      expect(sess.exs[0].sets[0].r).toBe(10);
      expect(fetchMock).toHaveBeenCalledTimes(1);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('delta-shifts remaining sets on voice amend_last_set and log_current for ramped prev weights & reps, and restores cleanly on undo', () => {
    // (a) amend_last_set on checked Set 1 of ramped prev (100x15, 110x15, 120x15)
    const amendSess: LiftSession = {
      id: 'sess_voice_delta_amend',
      name: 'Upper 2',
      routineId: null,
      eventId: null,
      startMs: Date.now(),
      endMs: null,
      status: 'active',
      bwKg: 88.5,
      rpe: null,
      exs: [
        {
          uid: 'u_fly',
          exId: 'barbell-bench-press',
          sets: [
            { id: 'f1', w: 100 * KG_PER_LB, r: 15, done: true, at: Date.now() - 5000, kind: 'n', wAuto: false, rAuto: false },
            { id: 'f2', w: 110 * KG_PER_LB, r: 15, done: false, kind: 'n', wAuto: true, rAuto: true, wSrc: 'prev', rSrc: 'prev' },
            { id: 'f3', w: 120 * KG_PER_LB, r: 15, done: false, kind: 'n', wAuto: true, rAuto: true, wSrc: 'prev', rSrc: 'prev' },
          ],
        },
      ],
    };
    mockState.activeSess = amendSess;
    voice.cursor = { exUid: 'u_fly', setId: 'f2' };

    voice.receiveExternalEvent({
      transcript: 'Armory last set was 110 for 17',
      isFinal: true,
      source: 'mic',
      state: 'listening',
    });
    expect(Math.round((amendSess.exs[0].sets[0].w ?? 0) / KG_PER_LB)).toBe(110);
    expect(amendSess.exs[0].sets[0].r).toBe(17);
    expect(Math.round((amendSess.exs[0].sets[1].w ?? 0) / KG_PER_LB)).toBe(120);
    expect(amendSess.exs[0].sets[1].r).toBe(17);
    expect(Math.round((amendSess.exs[0].sets[2].w ?? 0) / KG_PER_LB)).toBe(130);
    expect(amendSess.exs[0].sets[2].r).toBe(17);

    voice.receiveExternalEvent({
      transcript: 'Armory undo',
      isFinal: true,
      source: 'mic',
      state: 'listening',
    });
    expect(Math.round((amendSess.exs[0].sets[0].w ?? 0) / KG_PER_LB)).toBe(100);
    expect(amendSess.exs[0].sets[0].r).toBe(15);
    expect(Math.round((amendSess.exs[0].sets[1].w ?? 0) / KG_PER_LB)).toBe(110);
    expect(Math.round((amendSess.exs[0].sets[2].w ?? 0) / KG_PER_LB)).toBe(120);

    // (b) log_current on Set 2 of 120x12, 120x12, 130x12 delta-shifts Set 3 to 140x14 without toggleDone overwriting it
    const logSess: LiftSession = {
      id: 'sess_voice_delta_log',
      name: 'Upper 2',
      routineId: null,
      eventId: null,
      startMs: Date.now(),
      endMs: null,
      status: 'active',
      bwKg: 88.5,
      rpe: null,
      exs: [
        {
          uid: 'u_row',
          exId: 'barbell-bench-press',
          sets: [
            { id: 'r1', w: 120 * KG_PER_LB, r: 12, done: true, at: Date.now() - 5000, kind: 'n', wAuto: false, rAuto: false },
            { id: 'r2', w: 120 * KG_PER_LB, r: 12, done: false, kind: 'n', wAuto: true, rAuto: true, wSrc: 'prev', rSrc: 'prev' },
            { id: 'r3', w: 130 * KG_PER_LB, r: 12, done: false, kind: 'n', wAuto: true, rAuto: true, wSrc: 'prev', rSrc: 'prev' },
          ],
        },
      ],
    };
    mockState.activeSess = logSess;
    voice.cursor = { exUid: 'u_row', setId: 'r2' };

    voice.receiveExternalEvent({
      transcript: 'Armory 130 for 14',
      isFinal: true,
      source: 'mic',
      state: 'listening',
    });
    expect(logSess.exs[0].sets[1].done).toBe(true);
    expect(Math.round((logSess.exs[0].sets[1].w ?? 0) / KG_PER_LB)).toBe(130);
    expect(logSess.exs[0].sets[1].r).toBe(14);
    expect(Math.round((logSess.exs[0].sets[2].w ?? 0) / KG_PER_LB)).toBe(140);
    expect(logSess.exs[0].sets[2].r).toBe(14);

    voice.receiveExternalEvent({
      transcript: 'Armory undo',
      isFinal: true,
      source: 'mic',
      state: 'listening',
    });
    expect(logSess.exs[0].sets[1].done).toBe(false);
    expect(Math.round((logSess.exs[0].sets[1].w ?? 0) / KG_PER_LB)).toBe(120);
    expect(logSess.exs[0].sets[1].r).toBe(12);
    expect(Math.round((logSess.exs[0].sets[2].w ?? 0) / KG_PER_LB)).toBe(130);
    expect(logSess.exs[0].sets[2].r).toBe(12);
  });

  it('honors incoming SSE wakeWord when phone voiceWakeWord and roomWakeWord differ (e.g. hey pixel vs armory)', async () => {
    const sess = makeBenchSession('sess_wake_mismatch');
    mockState.activeSess = sess;
    updateSettings({ voiceWakeWord: 'hey pixel', voiceRoomWakeWord: 'hey jarvis' });
    const fetchMock = vi.fn(async () => ({
      ok: true,
      json: async () => ({ ok: true, spoke: true }),
    }));
    vi.stubGlobal('fetch', fetchMock);
    try {
      voice.receiveRoomSseFrame(JSON.stringify({
        type: 'transcript',
        id: 9101,
        tsMs: Date.now(),
        transcript: 'Armory, done',
        candidates: ['Armory, done'],
        wakeWord: 'armory',
      }));
      await new Promise((r) => setTimeout(r, 15));

      expect(sess.exs[0].sets[0].done).toBe(true);
      expect(fetchMock).toHaveBeenCalledTimes(1);
      const [url] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
      expect(url).toContain('/api/voice/ack');
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('parses and executes targeted amend_set without moving the active cursor or colliding with jump/replay', () => {
    // Non-collision parser checks
    expect(parseVoiceTranscript('Hey Jarvis, go to 2B set 1', { wakeWord: 'hey jarvis' }))
      .toEqual({ kind: 'jump_ex', target: '2b', setNum: 1 });
    expect(parseVoiceTranscript('Hey Jarvis, replay 2B set 1', { wakeWord: 'hey jarvis' }))
      .toEqual({ kind: 'wb_replay', exQuery: '2b', setNum: 1 });
    expect(parseVoiceTranscript('Hey Jarvis, 2B, set 1, 12 reps', { wakeWord: 'hey jarvis' }))
      .toEqual({ kind: 'amend_set', target: '2b', setNum: 1, reps: 12 });
    expect(parseVoiceTranscript('Hey Jarvis, Smith Machine Row set 1 was 160 for 12', { wakeWord: 'hey jarvis' }))
      .toEqual({ kind: 'amend_set', target: 'smith machine row', setNum: 1, weight: 160, reps: 12 });
    expect(parseVoiceTranscript('Hey Jarvis, set 1 was 12 reps', { wakeWord: 'hey jarvis' }))
      .toEqual({ kind: 'amend_set', setNum: 1, reps: 12 });

    const sess: LiftSession = {
      id: 'sess_amend_set',
      name: 'Upper 1',
      routineId: null,
      eventId: null,
      startMs: Date.now(),
      endMs: null,
      status: 'active',
      bwKg: 88.5,
      rpe: null,
      exs: [
        {
          uid: 'u_primer',
          exId: 'triceps-isometric-hold',
          sets: [
            { id: 'p1', w: 50 * KG_PER_LB, r: 45, done: true, at: Date.now() - 120000, kind: 'n' },
          ],
        },
        {
          uid: 'u_bench',
          exId: 'barbell-bench-press',
          ss: true,
          sets: [
            { id: 'b1', w: 275 * KG_PER_LB, r: 5, done: true, at: Date.now() - 60000, kind: 'n' },
            { id: 'b2', w: 275 * KG_PER_LB, r: 5, done: false, kind: 'n', wAuto: true, rAuto: true, wSrc: 'rx', rSrc: 'rx' },
          ],
        },
        {
          uid: 'u_row',
          exId: 'smith-machine-row',
          sets: [
            { id: 'r1', w: 150 * KG_PER_LB, r: 10, done: true, at: Date.now() - 30000, kind: 'n' },
            { id: 'r2', w: 150 * KG_PER_LB, r: 10, done: false, kind: 'n', wAuto: true, rAuto: true, wSrc: 'rx', rSrc: 'rx' },
          ],
        },
      ],
    };
    mockState.activeSess = sess;
    updateSettings({ voiceWakeWord: 'hey jarvis' });
    voice.setCursor({ exUid: 'u_bench', setId: 'b2' });

    // 1. Target superset 2B set 1 by label while cursor stays on 2A set 2
    voice.receiveExternalEvent({
      transcript: 'Hey Jarvis, 2B, set 1, 12 reps',
      isFinal: true,
      source: 'room',
      state: 'listening',
    });
    expect(sess.exs[2].sets[0].r).toBe(12);
    expect(sess.exs[2].sets[1].r).toBe(12); // delta-shifted to untouched set 2
    expect(voice.cursor).toEqual({ exUid: 'u_bench', setId: 'b2' });

    // 2. Target by exercise name with weight & reps
    voice.receiveExternalEvent({
      transcript: 'Hey Jarvis, Smith Machine Row set 1 was 160 for 12',
      isFinal: true,
      source: 'room',
      state: 'listening',
    });
    expect(Math.round((sess.exs[2].sets[0].w ?? 0) / KG_PER_LB)).toBe(160);
    expect(Math.round((sess.exs[2].sets[1].w ?? 0) / KG_PER_LB)).toBe(160);
    expect(voice.cursor).toEqual({ exUid: 'u_bench', setId: 'b2' });

    // 3. Current exercise set 1 without target ("set 1 was 280 for 6")
    voice.receiveExternalEvent({
      transcript: 'Hey Jarvis, set 1 was 280 for 6',
      isFinal: true,
      source: 'room',
      state: 'listening',
    });
    expect(Math.round((sess.exs[1].sets[0].w ?? 0) / KG_PER_LB)).toBe(280);
    expect(sess.exs[1].sets[0].r).toBe(6);
    expect(voice.cursor).toEqual({ exUid: 'u_bench', setId: 'b2' });
  });

  it('strips wake-word prefix from Didn’t catch notices and logs Hey Jarvis commands even when phone voiceWakeWord is hey pixel', async () => {
    const sess = makeBenchSession('sess_strip_wake_didnt_catch');
    mockState.activeSess = sess;
    updateSettings({ voiceWakeWord: 'hey pixel', voiceRoomWakeWord: 'hey jarvis' });
    const fetchMock = vi.fn(async () => ({
      ok: true,
      json: async () => ({ ok: true, spoke: true }),
    }));
    vi.stubGlobal('fetch', fetchMock);
    try {
      voice.receiveRoomSseFrame(JSON.stringify({
        type: 'transcript',
        id: 9201,
        tsMs: Date.now(),
        transcript: 'Hey Jarvis, be 15 for 6',
        candidates: ['Hey Jarvis, be 15 for 6'],
        wakeWord: 'hey jarvis',
      }));
      await new Promise((r) => setTimeout(r, 15));

      expect(voice.lastAction?.text).toBe('Didn’t catch “be 15 for 6”');
      expect(voice.lastAction?.text).not.toContain('Hey Pixel');
      expect(voice.lastAction?.text).not.toContain('Hey Jarvis');

      voice.receiveRoomSseFrame(JSON.stringify({
        type: 'transcript',
        id: 9202,
        tsMs: Date.now(),
        transcript: 'Hey Jarvis, 315 for 6',
        candidates: ['Hey Jarvis, 315 for 6'],
        wakeWord: 'hey jarvis',
      }));
      await new Promise((r) => setTimeout(r, 15));

      expect(sess.exs[0].sets[0].done).toBe(true);
      expect(Math.round((sess.exs[0].sets[0].w ?? 0) / KG_PER_LB)).toBe(315);
      expect(sess.exs[0].sets[0].r).toBe(6);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('triggers gymCam.syncPendingAttachments(true) when a pending_attach SSE frame arrives', async () => {
    const syncMock = vi.mocked(gymCam.syncPendingAttachments);
    syncMock.mockClear();
    voice.receiveRoomSseFrame(JSON.stringify({
      type: 'pending_attach',
      id: 9301,
      tsMs: Date.now(),
      count: 1,
    }));
    await new Promise((r) => setTimeout(r, 10));
    expect(syncMock).toHaveBeenCalledWith(true);
  });
});
