import { describe, expect, it } from 'vitest';
import { planAnalyticsAndLegacySync, type PromotedLegacyClipItem } from '../src/lifts/analyticsSync';
import { buildBoostcampSessions } from '../src/lifts/boostcampSeed';
import { computePRs, exerciseSessions, repBests } from '../src/lifts/calc';
import {
  compareExerciseSessions,
  compareWorkouts,
  findBaselineExerciseSession,
  findBaselineWorkoutSession,
  resolveCompareRepWindow,
} from '../src/lifts/compare';
import { LIBRARY_BY_ID } from '../src/lifts/library';
import { KG_PER_LB, toDisplay } from '../src/lifts/settings';
import { topSet } from '../src/lifts/summary';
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

  it('locks Compare playback strictly to 1 rep without bleeding into Rep N+1 on unequal bench sets', () => {
    const mkReps = (n: number) => Array.from({ length: n }, (_, i) => ({
      n: i + 1,
      startSec: 2.0 + i * 2.2,
      turnSec: 3.1 + i * 2.2,
      endSec: 4.1 + i * 2.2,
      durSec: 2.1,
      upSec: 1.0,
      downSec: 1.1,
      pauseSec: 0.1,
    }));
    const reps6 = mkReps(6); // R6: 13.0..15.1
    const reps7 = mkReps(7); // R6: 13.0..15.1, R7: 15.2..17.3

    // Selecting R6 ('5') stops Clip B strictly before R7 starts (15.16 < 15.2), never playing 2 reps!
    const wR6 = resolveCompareRepWindow({
      repsA: reps6,
      repsB: reps7,
      key: '5',
      trimStartA: 0,
      trimEndA: 19,
      trimStartB: 0,
      trimEndB: 21,
    });
    expect(wR6.a.startSec).toBeCloseTo(12.88, 2);
    expect(wR6.a.endSec).toBeCloseTo(15.25, 2);
    expect(wR6.b.startSec).toBeCloseTo(12.88, 2);
    expect(wR6.b.endSec).toBeLessThan(reps7[6].startSec); // Strictly stops before R7 begins!
    expect(wR6.b.endSec).toBeCloseTo(15.16, 2);

    // Selecting 'last' aligns R6 on 6-rep set against R7 on 7-rep set (1 single final rep each)
    const wLast = resolveCompareRepWindow({
      repsA: reps6,
      repsB: reps7,
      key: 'last',
      trimStartA: 0,
      trimEndA: 19,
      trimStartB: 0,
      trimEndB: 21,
    });
    expect(wLast.a.rep?.n).toBe(6);
    expect(wLast.b.rep?.n).toBe(7);
    expect(wLast.b.startSec).toBeCloseTo(15.08, 2);
    expect(wLast.b.endSec).toBeCloseTo(17.45, 2);

    // Selecting 'full' clears strict rep-end caps so the full clip plays cleanly
    const wFull = resolveCompareRepWindow({
      repsA: reps6,
      repsB: reps7,
      key: 'full',
      trimStartA: 1.0,
      trimEndA: 19,
      trimStartB: 0.5,
      trimEndB: 21,
    });
    expect(wFull.a.startSec).toBe(1.0);
    expect(wFull.a.endSec).toBeNull();
    expect(wFull.b.startSec).toBe(0.5);
    expect(wFull.b.endSec).toBeNull();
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
    expect(plan2.deletedSessionIds).toHaveLength(0);
  });

  it('self-heals re-tagged paused-squat -> low-bar-squat, backfills thumbs, and avoids unknown-weight stealing', () => {
    const sessions = new Map<string, LiftSession>();
    for (const s of buildBoostcampSessions()) sessions.set(s.id, s);
    const videos = new Map<string, VideoMeta>();

    // Simulate an older v0.251 sync where 415x1 was paused-squat, None x 1 stole 365x1, and thumbs were empty
    const staleVaultSess: LiftSession = {
      id: 'vault-2025-04-06',
      name: 'Vault · Apr 6, 2025',
      routineId: null,
      eventId: null,
      startMs: 1743981417000,
      endMs: 1743981432000,
      status: 'done',
      exs: [{ uid: 'vault-2025-04-06-paused-squat', exId: 'paused-squat', sets: [{ id: 'vault-set-leg_375', w: 170.097, r: 1, done: true, kind: 'n', vids: ['vault_vid_leg_375'] }] }],
      rpe: null,
      bwKg: 88.5,
    };
    sessions.set(staleVaultSess.id, staleVaultSess);
    videos.set('vault_vid_leg_375', {
      id: 'vault_vid_leg_375',
      sessionId: 'vault-2025-04-06',
      exId: 'paused-squat',
      setId: 'vault-set-leg_375',
      ms: 1743981417000,
      mime: 'video/mp4',
      bytes: 1000,
      thumb: '',
      linkOnly: true,
      source: 'gymcam',
      fileName: 'Paused_Squat_191657_leg_daaad0.mp4',
      lanUrl: 'http://192.168.1.152:8766/clips/2025-04-06/Paused_Squat_191657_leg_daaad0.mp4',
      legacyClipId: 'leg_375',
    });

    // Simulate None x 1 previously stealing Oct 29 [365, 1]
    const oct29 = sessions.get('bc-KVh2NWKv6RFwhXRI')!;
    const set365 = oct29.exs.find((e) => e.exId === 'low-bar-squat')!.sets[0];
    set365.vids = ['vault_vid_leg_unk'];
    videos.set('vault_vid_leg_unk', {
      id: 'vault_vid_leg_unk',
      sessionId: oct29.id,
      exId: 'low-bar-squat',
      setId: set365.id,
      ms: 1761775077000,
      mime: 'video/mp4',
      bytes: 1000,
      thumb: '',
      linkOnly: true,
      source: 'gymcam',
      fileName: 'Low_Bar_Squat_175757_leg_cb457f.mp4',
      lanUrl: 'http://192.168.1.152:8766/clips/2025-10-29/Low_Bar_Squat_175757_leg_cb457f.mp4',
      legacyClipId: 'leg_unk',
    });

    const sampleThumb = 'data:image/jpeg;base64,/9j/4AAQSkZJRg==';
    const legacyClips: PromotedLegacyClipItem[] = [
      { legacyClipId: 'leg_375', exId: 'low-bar-squat', date: '2025-04-06', weightLb: 375, loggedReps: 1, lanUrl: '/clips/2025-04-06/Low_Bar_Squat_191657_leg_daaad0.mp4', fileName: 'Low_Bar_Squat_191657_leg_daaad0.mp4', startMs: 1743981417000, endMs: 1743981432000, thumb: sampleThumb },
      { legacyClipId: 'leg_unk', exId: 'low-bar-squat', date: '2025-10-29', weightLb: null, weightUnknown: true, loggedReps: 1, lanUrl: '/clips/2025-10-29/Low_Bar_Squat_175757_leg_cb457f.mp4', fileName: 'Low_Bar_Squat_175757_leg_cb457f.mp4', startMs: 1761775077000, endMs: 1761775092000, thumb: sampleThumb },
      { legacyClipId: 'leg_365', exId: 'low-bar-squat', date: '2025-10-29', weightLb: 365, loggedReps: 1, lanUrl: '/clips/2025-10-29/Low_Bar_Squat_180317_leg_72ac49.mp4', fileName: 'Low_Bar_Squat_180317_leg_72ac49.mp4', startMs: 1761775397000, endMs: 1761775412000, thumb: sampleThumb },
      { legacyClipId: 'leg_415', exId: 'low-bar-squat', date: '2025-10-29', weightLb: 415, loggedReps: 1, lanUrl: '/clips/2025-10-29/Low_Bar_Squat_180927_leg_0a55a5.mp4', fileName: 'Low_Bar_Squat_180927_leg_0a55a5.mp4', startMs: 1761775767000, endMs: 1761775782000, thumb: sampleThumb },
    ];

    const plan = planAnalyticsAndLegacySync({
      payload: { ok: true, legacyClips },
      sessions,
      videos,
      resolveLanUrl: (rel) => `http://192.168.1.152:8766${rel}`,
    });

    // Stale vault-2025-04-06 pruned because 375x1 moved into Boostcamp bc-33fsrH1ZUufw9Zk8 (+7.7h)
    expect(plan.deletedSessionIds).toContain('vault-2025-04-06');
    const moved375 = plan.updatedVideos.find((v) => v.legacyClipId === 'leg_375')!;
    expect(moved375.exId).toBe('low-bar-squat');
    expect(moved375.sessionId).toBe('bc-33fsrH1ZUufw9Zk8');
    expect(moved375.thumb).toBe(sampleThumb);

    // 365x1 reclaimed Oct 29 [365, 1] and None x 1 moved to a warmup vault-set inside Oct 29
    const v365 = plan.addedVideos.find((v) => v.legacyClipId === 'leg_365')!;
    const v415 = plan.addedVideos.find((v) => v.legacyClipId === 'leg_415')!;
    const vUnk = plan.updatedVideos.find((v) => v.legacyClipId === 'leg_unk')!;
    expect(v365.sessionId).toBe('bc-KVh2NWKv6RFwhXRI');
    expect(v365.setId).toBe(set365.id);
    expect(v415.sessionId).toBe('bc-KVh2NWKv6RFwhXRI');
    expect(vUnk.sessionId).toBe('bc-KVh2NWKv6RFwhXRI');
    expect(vUnk.setId).toBe('vault-set-leg_unk');
    expect(vUnk.thumb).toBe(sampleThumb);
  });

  it('siphons all 28 real promoted Vault clips cleanly onto 136 Boostcamp sessions with exact 1RMs, zero duplicates, and failed 500x0 safety', () => {
    const sessions = new Map<string, LiftSession>();
    for (const s of buildBoostcampSessions()) sessions.set(s.id, s);
    const videos = new Map<string, VideoMeta>();
    const thumb = 'data:image/jpeg;base64,/9j/4AAQSkZJRg==';

    const real28: PromotedLegacyClipItem[] = [
      { legacyClipId: 'c01', exId: 'low-bar-squat', date: '2025-04-06', weightLb: 375, loggedReps: 1, setKind: 'n', startMs: 1743981417000, lanUrl: '/clips/2025-04-06/Low_Bar_Squat_191657_leg_daaad0.mp4', fileName: 'Low_Bar_Squat_191657_leg_daaad0.mp4', thumb },
      { legacyClipId: 'c02', exId: 'barbell-bench-press', date: '2025-04-07', weightLb: 315, loggedReps: 1, setKind: 'n', startMs: 1744066504000, lanUrl: '/clips/2025-04-07/Barbell_Bench_Press_185504_leg_991b4e.mp4', fileName: 'Barbell_Bench_Press_185504_leg_991b4e.mp4', thumb },
      { legacyClipId: 'c03', exId: 'low-bar-squat', date: '2025-05-27', weightLb: 345, loggedReps: 5, setKind: 'n', startMs: 1748387961000, lanUrl: '/clips/2025-05-27/Low_Bar_Squat_191921_leg_a0f74b.mp4', fileName: 'Low_Bar_Squat_191921_leg_a0f74b.mp4', thumb },
      { legacyClipId: 'c04', exId: 'low-bar-squat', date: '2025-05-27', weightLb: 345, loggedReps: 6, setKind: 'n', startMs: 1748388335000, lanUrl: '/clips/2025-05-27/Low_Bar_Squat_192535_leg_174876.mp4', fileName: 'Low_Bar_Squat_192535_leg_174876.mp4', thumb },
      { legacyClipId: 'c05', exId: 'low-bar-squat', date: '2025-08-18', weightLb: 315, loggedReps: 8, setKind: 'n', startMs: 1755555715000, lanUrl: '/clips/2025-08-18/Low_Bar_Squat_182155_leg_f3eca6.mp4', fileName: 'Low_Bar_Squat_182155_leg_f3eca6.mp4', thumb },
      { legacyClipId: 'c06', exId: 'low-bar-squat', date: '2025-08-21', weightLb: 325, loggedReps: 6, setKind: 'n', startMs: 1755813810000, lanUrl: '/clips/2025-08-21/Low_Bar_Squat_180330_leg_ec8cb4.mp4', fileName: 'Low_Bar_Squat_180330_leg_ec8cb4.mp4', thumb },
      { legacyClipId: 'c07', exId: 'low-bar-squat', date: '2025-08-26', weightLb: 225, loggedReps: 2, setKind: 'n', startMs: 1756221935000, lanUrl: '/clips/2025-08-26/Low_Bar_Squat_112535_leg_c16c9a.mp4', fileName: 'Low_Bar_Squat_112535_leg_c16c9a.mp4', thumb },
      { legacyClipId: 'c08', exId: 'low-bar-squat', date: '2025-08-26', weightLb: 275, loggedReps: 1, setKind: 'n', startMs: 1756222042000, lanUrl: '/clips/2025-08-26/Low_Bar_Squat_112722_leg_2c1618.mp4', fileName: 'Low_Bar_Squat_112722_leg_2c1618.mp4', thumb },
      { legacyClipId: 'c09', exId: 'low-bar-squat', date: '2025-08-26', weightLb: 315, loggedReps: 1, setKind: 'n', startMs: 1756222149000, lanUrl: '/clips/2025-08-26/Low_Bar_Squat_112909_leg_4cb02d.mp4', fileName: 'Low_Bar_Squat_112909_leg_4cb02d.mp4', thumb },
      { legacyClipId: 'c10', exId: 'low-bar-squat', date: '2025-08-26', weightLb: 320, loggedReps: 8, setKind: 'n', startMs: 1756222391000, lanUrl: '/clips/2025-08-26/Low_Bar_Squat_113311_leg_a3b7c3.mp4', fileName: 'Low_Bar_Squat_113311_leg_a3b7c3.mp4', thumb },
      { legacyClipId: 'c11', exId: 'deadlift', date: '2025-10-27', weightLb: 405, loggedReps: 1, setKind: 'n', startMs: 1761609211000, lanUrl: '/clips/2025-10-27/Deadlift_195331_leg_32264d.mp4', fileName: 'Deadlift_195331_leg_32264d.mp4', thumb },
      { legacyClipId: 'c12', exId: 'deadlift', date: '2025-10-27', weightLb: 455, loggedReps: 1, setKind: 'n', startMs: 1761609552000, lanUrl: '/clips/2025-10-27/Deadlift_195912_leg_2b7f6d.mp4', fileName: 'Deadlift_195912_leg_2b7f6d.mp4', thumb },
      { legacyClipId: 'c13', exId: 'low-bar-squat', date: '2025-10-29', weightLb: null, weightUnknown: true, loggedReps: 1, setKind: 'n', startMs: 1761775077000, lanUrl: '/clips/2025-10-29/Low_Bar_Squat_175757_leg_cb457f.mp4', fileName: 'Low_Bar_Squat_175757_leg_cb457f.mp4', thumb },
      { legacyClipId: 'c14', exId: 'low-bar-squat', date: '2025-10-29', weightLb: 365, loggedReps: 1, setKind: 'n', startMs: 1761775397000, lanUrl: '/clips/2025-10-29/Low_Bar_Squat_180317_leg_72ac49.mp4', fileName: 'Low_Bar_Squat_180317_leg_72ac49.mp4', thumb },
      { legacyClipId: 'c15', exId: 'low-bar-squat', date: '2025-10-29', weightLb: 415, loggedReps: 1, setKind: 'n', startMs: 1761775767000, lanUrl: '/clips/2025-10-29/Low_Bar_Squat_180927_leg_0a55a5.mp4', fileName: 'Low_Bar_Squat_180927_leg_0a55a5.mp4', thumb },
      { legacyClipId: 'c16', exId: 'low-bar-squat', date: '2025-11-08', weightLb: 320, loggedReps: 8, setKind: 'n', startMs: 1762644278000, lanUrl: '/clips/2025-11-08/Low_Bar_Squat_182438_leg_fcc7b5.mp4', fileName: 'Low_Bar_Squat_182438_leg_fcc7b5.mp4', thumb },
      { legacyClipId: 'c17', exId: 'deadlift', date: '2025-11-15', weightLb: 460, loggedReps: 1, setKind: 'n', startMs: 1763254770000, lanUrl: '/clips/2025-11-15/Deadlift_195930_leg_996e48.mp4', fileName: 'Deadlift_195930_leg_996e48.mp4', thumb },
      { legacyClipId: 'c18', exId: 'deadlift', date: '2025-11-15', weightLb: 500, loggedReps: 0, setKind: 'f', startMs: 1763255142000, lanUrl: '/clips/2025-11-15/Deadlift_200542_leg_5e2579.mp4', fileName: 'Deadlift_200542_leg_5e2579.mp4', thumb },
      { legacyClipId: 'c19', exId: 'deadlift', date: '2025-11-15', weightLb: 475, loggedReps: 1, setKind: 'n', startMs: 1763255641000, lanUrl: '/clips/2025-11-15/Deadlift_201401_leg_c7bb7c.mp4', fileName: 'Deadlift_201401_leg_c7bb7c.mp4', thumb },
      { legacyClipId: 'c20', exId: 'low-bar-squat', date: '2025-12-10', weightLb: 420, loggedReps: 1, setKind: 'n', startMs: 1765416346000, lanUrl: '/clips/2025-12-10/Low_Bar_Squat_202546_leg_b25370.mp4', fileName: 'Low_Bar_Squat_202546_leg_b25370.mp4', thumb },
      { legacyClipId: 'c21', exId: 'low-bar-squat', date: '2025-12-10', weightLb: 315, loggedReps: 10, setKind: 'n', startMs: 1765416706000, lanUrl: '/clips/2025-12-10/Low_Bar_Squat_203146_leg_df00c6.mp4', fileName: 'Low_Bar_Squat_203146_leg_df00c6.mp4', thumb },
      { legacyClipId: 'c22', exId: 'low-bar-squat', date: '2025-12-16', weightLb: 225, loggedReps: 30, setKind: 'n', startMs: 1765926848000, lanUrl: '/clips/2025-12-16/Low_Bar_Squat_181408_leg_359ae1.mp4', fileName: 'Low_Bar_Squat_181408_leg_359ae1.mp4', thumb },
      { legacyClipId: 'c23', exId: 'barbell-bench-press', date: '2026-01-04', weightLb: 350, loggedReps: 1, setKind: 'n', startMs: 1767555096000, lanUrl: '/clips/2026-01-04/Barbell_Bench_Press_143136_leg_16a62e.mp4', fileName: 'Barbell_Bench_Press_143136_leg_16a62e.mp4', thumb },
      { legacyClipId: 'c24', exId: 'paused-bench-press', date: '2026-01-04', weightLb: 365, loggedReps: 1, setKind: 'n', startMs: 1767555698000, lanUrl: '/clips/2026-01-04/Paused_Bench_Press_144138_leg_570fd5.mp4', fileName: 'Paused_Bench_Press_144138_leg_570fd5.mp4', thumb },
      { legacyClipId: 'c25', exId: 'barbell-bench-press', date: '2026-01-04', weightLb: 225, loggedReps: 23, setKind: 'f', startMs: 1767556114000, lanUrl: '/clips/2026-01-04/Barbell_Bench_Press_144834_leg_55542c.mp4', fileName: 'Barbell_Bench_Press_144834_leg_55542c.mp4', thumb },
      { legacyClipId: 'c26', exId: 'barbell-bench-press', date: '2026-05-23', weightLb: 370, loggedReps: 1, setKind: 'n', startMs: 1779549706000, lanUrl: '/clips/2026-05-23/Barbell_Bench_Press_112146_leg_79e6f3.mp4', fileName: 'Barbell_Bench_Press_112146_leg_79e6f3.mp4', thumb },
      { legacyClipId: 'c27', exId: 'barbell-bench-press', date: '2026-05-23', weightLb: 315, loggedReps: 7, setKind: 'f', startMs: 1779550384000, lanUrl: '/clips/2026-05-23/Barbell_Bench_Press_113304_leg_44f7fb.mp4', fileName: 'Barbell_Bench_Press_113304_leg_44f7fb.mp4', thumb },
      { legacyClipId: 'c28', exId: 'barbell-bench-press', date: '2026-05-23', weightLb: 225, loggedReps: 22, setKind: 'n', startMs: 1779551375000, lanUrl: '/clips/2026-05-23/Barbell_Bench_Press_114935_leg_2c5ca7.mp4', fileName: 'Barbell_Bench_Press_114935_leg_2c5ca7.mp4', thumb },
    ];

    const plan = planAnalyticsAndLegacySync({
      payload: { ok: true, legacyClips: real28 },
      sessions,
      videos,
      resolveLanUrl: (rel) => `http://192.168.1.152:8766${rel}`,
    });

    for (const s of plan.changedSessions) sessions.set(s.id, s);
    for (const v of plan.addedVideos) videos.set(v.id, v);
    for (const v of plan.updatedVideos) videos.set(v.id, v);
    for (const sid of plan.deletedSessionIds) sessions.delete(sid);

    expect(videos.size).toBe(28);
    expect([...videos.values()].every((v) => v.thumb.startsWith('data:image/jpeg;base64,'))).toBe(true);
    expect([...videos.values()].some((v) => v.exId === 'paused-squat')).toBe(false);

    // Zero duplicate vault-* sessions on Boostcamp days
    const vaultIds = [...sessions.keys()].filter((k) => k.startsWith('vault-')).sort();
    expect(vaultIds).toEqual([
      'vault-2025-11-15',
      'vault-2025-12-10',
      'vault-2025-12-16',
      'vault-2026-01-04',
      'vault-2026-05-23',
    ]);

    // Check exact 1RM records + clips across all 4 lifts
    const allDone = [...sessions.values()].filter((s) => s.status === 'done');
    const sq1 = repBests(exerciseSessions(allDone, 'low-bar-squat'))[1]!;
    const dl1 = repBests(exerciseSessions(allDone, 'deadlift'))[1]!;
    const bp1 = repBests(exerciseSessions(allDone, 'barbell-bench-press'))[1]!;
    const pbp1 = repBests(exerciseSessions(allDone, 'paused-bench-press'))[1]!;

    expect(Math.round(toDisplay(sq1.kg, 'lb'))).toBe(420);
    expect(sq1.vidId).toBe('vault_vid_c20');
    expect(Math.round(toDisplay(dl1.kg, 'lb'))).toBe(475);
    expect(dl1.vidId).toBe('vault_vid_c19');
    expect(Math.round(toDisplay(bp1.kg, 'lb'))).toBe(370);
    expect(bp1.vidId).toBe('vault_vid_c26');
    expect(Math.round(toDisplay(pbp1.kg, 'lb'))).toBe(365);
    expect(pbp1.vidId).toBe('vault_vid_c24');

    // Failed 500x0 must NOT win PRs or topSet or compare topLoadKg
    const nov15 = sessions.get('vault-2025-11-15')!;
    const dlEx = nov15.exs[0];
    const prs = computePRs(allDone, exOrStub);
    const failed500 = dlEx.sets.find((st) => st.id === 'vault-set-c18')!;
    expect(prs.has(failed500.id)).toBe(false);
    expect(topSet(dlEx, exOrStub('deadlift'))?.id).toBe('vault-set-c19');
    const cmp = compareExerciseSessions({
      exId: 'deadlift',
      ex: exOrStub('deadlift'),
      sessionA: { s: nov15, e: dlEx },
      sessionB: null,
      videos,
    });
    expect(Math.round(toDisplay(cmp.a.topLoadKg, 'lb'))).toBe(475);
    expect(cmp.a.topReps).toBe(1);

    // 100% idempotent on repeat sync
    const repeat = planAnalyticsAndLegacySync({
      payload: { ok: true, legacyClips: real28 },
      sessions,
      videos,
      resolveLanUrl: (rel) => `http://192.168.1.152:8766${rel}`,
    });
    expect(repeat.addedVideos).toHaveLength(0);
    expect(repeat.updatedVideos).toHaveLength(0);
    expect(repeat.changedSessions).toHaveLength(0);
    expect(repeat.deletedSessionIds).toHaveLength(0);

    // Extending a Vault clip on OptiPlex (new durationSec + bytes, same fileName) refreshes phone VideoMeta
    const extended28 = real28.map((c) =>
      c.legacyClipId === 'c19' ? { ...c, durationSec: 9.0, bytes: 24_500_000 } : c,
    );
    const extPlan = planAnalyticsAndLegacySync({
      payload: { ok: true, legacyClips: extended28 },
      sessions,
      videos,
      resolveLanUrl: (rel) => `http://192.168.1.152:8766${rel}`,
    });
    expect(extPlan.updatedVideos).toHaveLength(1);
    expect(extPlan.updatedVideos[0].legacyClipId).toBe('c19');
    expect(extPlan.updatedVideos[0].durationSec).toBe(9);
    expect(extPlan.updatedVideos[0].bytes).toBe(24_500_000);
  });

  it('replaces a stale 12-rep cached sidecar when OptiPlex syncs a newer healed 6-rep sidecar', () => {
    const staleReps = Array.from({ length: 12 }, (_, i) => ({
      n: i + 1, startSec: i * 0.6, turnSec: i * 0.6 + 0.3, endSec: i * 0.6 + 0.55,
      durSec: 0.55, upSec: 0.23, downSec: 0.29, pauseSec: 0.03,
    }));
    const healedReps = Array.from({ length: 6 }, (_, i) => ({
      n: i + 1, startSec: 2 + i * 2.3, turnSec: 3.1 + i * 2.3, endSec: 4.1 + i * 2.3,
      durSec: 2.2, upSec: 1.03, downSec: 1.15, pauseSec: 0.1,
    }));
    const staleClip: VideoMeta = {
      id: 'v-bench-s3',
      sessionId: 's-dec28',
      exId: 'barbell-bench-press',
      setId: 'st-3',
      ms: Date.UTC(2026, 11, 28, 18, 25),
      mime: 'video/mp4',
      bytes: 12_000_000,
      thumb: '',
      linkOnly: true,
      source: 'gymcam',
      camera: 'Rack Cam',
      fileName: 'Barbell_Bench_Press_132535_f4cb50.mp4',
      lanUrl: 'http://192.168.1.152:8766/clips/2026-12-28/Barbell_Bench_Press_132535_f4cb50.mp4',
      analytics: {
        ...mkAnalytics(0.23, 12),
        detectedReps: 12,
        reps: staleReps,
        analyzedAtMs: 1000,
        barPath: [{ t: 1.0, x: 0.5, y: 0.5, conf: 0.9, source: 'marker' }],
      },
    };
    const healed: ClipAnalytics = {
      ...mkAnalytics(1.03, 18),
      detectedReps: 6,
      reps: healedReps,
      analyzedAtMs: 2000,
    };
    const plan = planAnalyticsAndLegacySync({
      payload: {
        ok: true,
        analytics: { 'Barbell_Bench_Press_132535_f4cb50.mp4': healed },
      },
      sessions: new Map(),
      videos: new Map([[staleClip.id, staleClip]]),
      resolveLanUrl: (rel) => `http://192.168.1.152:8766${rel}`,
    });
    expect(plan.updatedVideos).toHaveLength(1);
    expect(plan.updatedVideos[0].analytics?.detectedReps).toBe(6);
    expect(plan.updatedVideos[0].analytics?.reps).toHaveLength(6);
    expect(plan.updatedVideos[0].analytics?.analyzedAtMs).toBe(2000);
    expect(plan.updatedVideos[0].analytics?.barPath).toBeUndefined();
  });
});
