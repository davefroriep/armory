import { describe, expect, it } from 'vitest';
import { planAnalyticsAndLegacySync } from '../src/lifts/analyticsSync';
import {
  compareExerciseSessions,
  compareWorkouts,
  findBaselineExerciseSession,
  findBaselineWorkoutSession,
} from '../src/lifts/compare';
import { LIBRARY_BY_ID } from '../src/lifts/library';
import { KG_PER_LB } from '../src/lifts/settings';
import type { ClipAnalytics, Exercise, LiftSession, VideoMeta } from '../src/lifts/types';

const exOrStub = (id: string): Exercise =>
  LIBRARY_BY_ID.get(id) ?? { id, name: id, type: 'weight', equip: 'bb', primary: [], secondary: [] };

const mkAnalytics = (avgUp: number, slowdownPct: number, firstRepStartSec = 3.0, lastRepEndSec = 26.0): ClipAnalytics => ({
  v: 1,
  method: 'bar_tracker:rack_barbell',
  mode: 'reps',
  detectedReps: 6,
  confidence: 0.96,
  firstRepStartSec,
  lastRepEndSec,
  workDurSec: lastRepEndSec - firstRepStartSec,
  avgCycleSec: 4.1,
  avgUpSec: avgUp,
  avgDownSec: 0.9,
  avgPauseSec: 2.1,
  fastestUpSec: Math.max(0.5, avgUp - 0.15),
  lastUpSec: avgUp + 0.18,
  slowdownPct,
  reps: [
    { n: 1, startSec: firstRepStartSec, turnSec: firstRepStartSec + avgUp, endSec: firstRepStartSec + 2.2, durSec: 4.2, upSec: avgUp, downSec: 0.9, pauseSec: 2.1 },
    { n: 2, startSec: firstRepStartSec + 4.2, turnSec: firstRepStartSec + 4.2 + avgUp, endSec: firstRepStartSec + 6.4, durSec: 4.0, upSec: avgUp - 0.1, downSec: 0.9, pauseSec: 2.0 },
  ],
  analyzedAtMs: 1_798_075_000_000,
});

describe('Strength Comparison Engine', () => {
  const lb315 = Math.round(315 * KG_PER_LB * 10000) / 10000;
  const lb100 = Math.round(100 * KG_PER_LB * 10000) / 10000;

  const sPrev: LiftSession = {
    id: 'sess-dec15',
    name: 'Lower 2',
    routineId: 'day-lower-2',
    eventId: null,
    startMs: new Date(2026, 11, 15, 18, 30, 0).getTime(),
    endMs: new Date(2026, 11, 15, 19, 55, 0).getTime(),
    status: 'done',
    exs: [
      {
        uid: 'e1',
        exId: 'deadlift',
        sets: [
          { id: 'p1', w: lb315, r: 6, done: true, kind: 'n', vids: ['vp1'], at: new Date(2026, 11, 15, 18, 33, 20).getTime() },
          { id: 'p2', w: lb315, r: 6, done: true, kind: 'n', vids: ['vp2'], at: new Date(2026, 11, 15, 18, 40, 0).getTime() },
          { id: 'p3', w: lb315, r: 6, done: true, kind: 'n', vids: ['vp3'], at: new Date(2026, 11, 15, 18, 56, 30).getTime() },
        ],
      },
      {
        uid: 'e2',
        exId: 'leg-machine-sit-up',
        sets: [{ id: 'p4', w: 11.3, r: 12, done: true, kind: 'n' }],
      },
    ],
    rpe: 7,
    bwKg: 88.5,
  };

  const sCur: LiftSession = {
    id: 'sess-dec23',
    name: 'Lower 2',
    routineId: 'day-lower-2',
    eventId: null,
    startMs: new Date(2026, 11, 23, 19, 8, 0).getTime(),
    endMs: new Date(2026, 11, 23, 20, 26, 0).getTime(),
    status: 'done',
    exs: [
      {
        uid: 'c1',
        exId: 'deadlift',
        sets: [
          { id: 'c1s1', w: lb315, r: 6, done: true, kind: 'n', vids: ['vc1'], at: new Date(2026, 11, 23, 19, 34, 0).getTime() },
          { id: 'c1s2', w: lb315, r: 6, done: true, kind: 'n', vids: ['vc2'], at: new Date(2026, 11, 23, 19, 39, 30).getTime() },
          { id: 'c1s3', w: lb315, r: 6, done: true, kind: 'n', vids: ['vc3'], at: new Date(2026, 11, 23, 19, 45, 40).getTime() },
          { id: 'c1s4', w: lb315, r: 6, done: true, kind: 'n', vids: ['vc4'], at: new Date(2026, 11, 23, 19, 50, 10).getTime() },
        ],
      },
      {
        uid: 'c2',
        exId: 'cable-crunch',
        sets: [{ id: 'c2s1', w: lb100, r: 10, done: true, kind: 'n' }],
      },
    ],
    rpe: 7,
    bwKg: 88.5,
  };

  const videos = new Map<string, VideoMeta>([
    ['vp1', { id: 'vp1', sessionId: 'sess-dec15', exId: 'deadlift', setId: 'p1', ms: 1, mime: 'video/mp4', bytes: 100, thumb: '', source: 'gymcam', camera: 'Rack Cam', fileName: 'dl_p1.mp4', clipStartMs: new Date(2026, 11, 15, 18, 32, 44).getTime(), clipEndMs: new Date(2026, 11, 15, 18, 33, 12).getTime(), durationSec: 28, analytics: mkAnalytics(1.05, 25) }],
    ['vp2', { id: 'vp2', sessionId: 'sess-dec15', exId: 'deadlift', setId: 'p2', ms: 2, mime: 'video/mp4', bytes: 100, thumb: '', source: 'gymcam', camera: 'Rack Cam', fileName: 'dl_p2.mp4', clipStartMs: new Date(2026, 11, 15, 18, 39, 17).getTime(), clipEndMs: new Date(2026, 11, 15, 18, 39, 41).getTime(), durationSec: 24, analytics: mkAnalytics(0.95, 40) }],
    ['vp3', { id: 'vp3', sessionId: 'sess-dec15', exId: 'deadlift', setId: 'p3', ms: 3, mime: 'video/mp4', bytes: 100, thumb: '', source: 'gymcam', camera: 'Rack Cam', fileName: 'dl_p3.mp4', clipStartMs: new Date(2026, 11, 15, 18, 55, 56).getTime(), clipEndMs: new Date(2026, 11, 15, 18, 56, 24).getTime(), durationSec: 28, analytics: mkAnalytics(1.20, 32) }],
    ['vc1', { id: 'vc1', sessionId: 'sess-dec23', exId: 'deadlift', setId: 'c1s1', ms: 4, mime: 'video/mp4', bytes: 100, thumb: '', source: 'gymcam', camera: 'Rack Cam', fileName: 'dl_c1.mp4', clipStartMs: new Date(2026, 11, 23, 19, 33, 4).getTime(), clipEndMs: new Date(2026, 11, 23, 19, 33, 41).getTime(), durationSec: 37, analytics: mkAnalytics(1.0, 23) }],
    ['vc2', { id: 'vc2', sessionId: 'sess-dec23', exId: 'deadlift', setId: 'c1s2', ms: 5, mime: 'video/mp4', bytes: 100, thumb: '', source: 'gymcam', camera: 'Rack Cam', fileName: 'dl_c2.mp4', clipStartMs: new Date(2026, 11, 23, 19, 38, 33).getTime(), clipEndMs: new Date(2026, 11, 23, 19, 39, 13).getTime(), durationSec: 40, analytics: mkAnalytics(1.15, 12) }],
    ['vc3', { id: 'vc3', sessionId: 'sess-dec23', exId: 'deadlift', setId: 'c1s3', ms: 6, mime: 'video/mp4', bytes: 100, thumb: '', source: 'gymcam', camera: 'Rack Cam', fileName: 'dl_c3.mp4', clipStartMs: new Date(2026, 11, 23, 19, 44, 52).getTime(), clipEndMs: new Date(2026, 11, 23, 19, 45, 30).getTime(), durationSec: 38, analytics: mkAnalytics(1.21, 27) }],
    ['vc4', { id: 'vc4', sessionId: 'sess-dec23', exId: 'deadlift', setId: 'c1s4', ms: 7, mime: 'video/mp4', bytes: 100, thumb: '', source: 'gymcam', camera: 'Rack Cam', fileName: 'dl_c4.mp4', clipStartMs: new Date(2026, 11, 23, 19, 49, 26).getTime(), clipEndMs: new Date(2026, 11, 23, 19, 49, 57).getTime(), durationSec: 31, analytics: mkAnalytics(1.17, 28) }],
  ]);

  it('compares 4x6 vs 3x6 deadlift sessions with true clip rest, volume delta, and bonus-set fallback video', () => {
    const cmp = compareExerciseSessions({
      exId: 'deadlift',
      ex: exOrStub('deadlift'),
      sessionA: { s: sCur, e: sCur.exs[0] },
      sessionB: { s: sPrev, e: sPrev.exs[0] },
      videos,
    });

    expect(cmp.deltas.sets).toBe(1);
    expect(cmp.deltas.volumePct).toBe(33);
    expect(cmp.a.restSource).toBe('clip');
    expect(cmp.b?.restSource).toBe('clip');
    expect(cmp.a.avgRestSec!).toBeLessThan(cmp.b!.avgRestSec!);
    expect(cmp.deltas.avgRestSec!).toBeLessThan(-300); // >5 min tighter avg rest
    expect(cmp.rows).toHaveLength(4);
    // Bonus Set 4 gets Session B's final filmed set (Set 3) as fallback video
    expect(cmp.rows[3].b).toBeNull();
    expect(cmp.rows[3].fallbackVideoB?.id).toBe('vp3');
    expect(cmp.rows[3].fallbackLabelB).toBe('Set 3');
  });

  it('matches prior routine for full-workout comparison and tracks exercise swaps', () => {
    const base = findBaselineWorkoutSession([sPrev, sCur], sCur);
    expect(base?.id).toBe('sess-dec15');
    const wk = compareWorkouts({
      sessionA: sCur,
      sessionB: base,
      exOf: (id) => LIBRARY_BY_ID.get(id),
      exOrStub,
      videos,
    });
    expect(wk.matched.map((m) => m.exId)).toEqual(['deadlift']);
    expect(wk.addedInA.map((x) => x.exId)).toEqual(['cable-crunch']);
    expect(wk.onlyInB.map((x) => x.exId)).toEqual(['leg-machine-sit-up']);
  });

  it('resolves prev and best exercise baselines cleanly', () => {
    const hist = [
      { s: sPrev, e: sPrev.exs[0] },
      { s: sCur, e: sCur.exs[0] },
    ];
    expect(findBaselineExerciseSession(hist, sCur.id, 'prev', exOrStub('deadlift'))?.s.id).toBe('sess-dec15');
    expect(findBaselineExerciseSession(hist, sCur.id, 'best', exOrStub('deadlift'))?.s.id).toBe('sess-dec15');
  });
});

describe('Analytics & Lifting Vault Sync Merge', () => {
  it('updates VideoMeta analytics, attaches promoted Vault clip to matching Boostcamp set, creates Vault session for unmatched date, and is idempotent', () => {
    const oct27Ms = new Date(2025, 9, 27, 19, 0, 0).getTime();
    const bcSess: LiftSession = {
      id: 'bc-oct27',
      name: 'Oct 27 Workout',
      routineId: null,
      eventId: null,
      startMs: oct27Ms,
      endMs: oct27Ms + 1_200_000,
      status: 'done',
      exs: [
        {
          uid: 'bc-e1',
          exId: 'deadlift',
          sets: [
            { id: 'bc-s1', w: Math.round(455 * KG_PER_LB * 10000) / 10000, r: 1, done: true, kind: 'n', at: oct27Ms + 600_000 },
          ],
        },
      ],
      rpe: null,
      bwKg: 88.5,
    };

    const existingVid: VideoMeta = {
      id: 'v-live',
      sessionId: 'sess-dec23',
      exId: 'deadlift',
      setId: 's1',
      ms: 1000,
      mime: 'video/mp4',
      bytes: 1000,
      thumb: '',
      source: 'gymcam',
      fileName: 'Deadlift_194926_38b80b.mp4',
      lanUrl: 'http://192.168.1.152:8766/clips/2026-12-23/Deadlift_194926_38b80b.mp4',
    };

    const anLive = mkAnalytics(1.17, 28);
    const anVault = mkAnalytics(1.65, 0, 2.0, 5.5);

    const sessions = new Map<string, LiftSession>([[bcSess.id, bcSess]]);
    const videos = new Map<string, VideoMeta>([[existingVid.id, existingVid]]);

    const payload = {
      ok: true,
      analytics: { 'Deadlift_194926_38b80b.mp4': anLive },
      legacyClips: [
        {
          legacyClipId: 'leg_455',
          exId: 'deadlift',
          date: '2025-10-27',
          weightLb: 455,
          loggedReps: 1,
          lanUrl: '/clips/2025-10-27/Deadlift_190500_leg_abc123.mp4',
          fileName: 'Deadlift_190500_leg_abc123.mp4',
          camera: 'Phone Cam',
          durationSec: 12,
          startMs: oct27Ms + 300_000,
          endMs: oct27Ms + 312_000,
          analytics: anVault,
        },
        {
          legacyClipId: 'leg_unmatched',
          exId: 'paused-squat',
          date: '2025-04-06',
          weightLb: 375,
          loggedReps: 1,
          lanUrl: '/clips/2025-04-06/Paused_Squat_191657_leg_daaad0.mp4',
          fileName: 'Paused_Squat_191657_leg_daaad0.mp4',
          camera: 'Phone Cam',
          durationSec: 15,
          startMs: new Date(2025, 3, 6, 19, 16, 57).getTime(),
          endMs: new Date(2025, 3, 6, 19, 17, 12).getTime(),
          analytics: anVault,
        },
      ],
    };

    const plan1 = planAnalyticsAndLegacySync({
      payload,
      sessions,
      videos,
      resolveLanUrl: (rel) => `http://192.168.1.152:8766${rel}`,
    });

    expect(plan1.updatedVideos).toHaveLength(1);
    expect(plan1.updatedVideos[0].analytics?.avgUpSec).toBe(1.17);
    expect(plan1.addedVideos).toHaveLength(2);
    // Matched onto existing Boostcamp 455x1 set
    const attached = plan1.addedVideos.find((v) => v.legacyClipId === 'leg_455')!;
    expect(attached.sessionId).toBe('bc-oct27');
    expect(attached.setId).toBe('bc-s1');
    // Unmatched date created a Vault session
    const createdSess = plan1.changedSessions.find((s) => s.id === 'vault-2025-04-06');
    expect(createdSess).toBeDefined();
    expect(createdSess?.exs[0].exId).toBe('paused-squat');

    // Apply deltas and re-run to verify 100% idempotency
    for (const s of plan1.changedSessions) sessions.set(s.id, s);
    for (const v of plan1.addedVideos) videos.set(v.id, v);
    for (const v of plan1.updatedVideos) videos.set(v.id, v);

    const plan2 = planAnalyticsAndLegacySync({
      payload,
      sessions,
      videos,
      resolveLanUrl: (rel) => `http://192.168.1.152:8766${rel}`,
    });
    expect(plan2.addedVideos).toHaveLength(0);
    expect(plan2.updatedVideos).toHaveLength(0);
    expect(plan2.changedSessions).toHaveLength(0);
  });
});
