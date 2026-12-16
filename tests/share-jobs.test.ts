import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { gymCam, type CreateSharePageRequest } from '../src/lifts/gymCam';

const sheetState = vi.hoisted(() => ({
  opened: [] as { html: string; closed: boolean; body: unknown; el: unknown; close: () => void }[],
  toasts: [] as string[],
}));

vi.mock('../src/ui/lifts/kit', () => ({
  openSheet: (html: string, o?: { onClose?: () => void }) => {
    const classSet = new Set<string>(['lsheet']);
    const elClassSet = new Set<string>(['modal', 'lmodal']);
    const entry = {
      html,
      closed: false,
      body: {
        classList: { add: (...cs: string[]) => cs.forEach((c) => classSet.add(c)), has: (c: string) => classSet.has(c) },
        querySelector: () => ({ addEventListener: () => {} }),
      },
      el: {
        classList: { add: (...cs: string[]) => cs.forEach((c) => elClassSet.add(c)), has: (c: string) => elClassSet.has(c) },
      },
      close: () => {},
    };
    const close = () => {
      if (!entry.closed) {
        entry.closed = true;
        o?.onClose?.();
      }
    };
    entry.close = close;
    sheetState.opened.push(entry);
    return {
      el: entry.el as unknown as HTMLElement,
      body: entry.body as unknown as HTMLElement,
      close,
    };
  },
  toast: (msg: string) => {
    sheetState.toasts.push(msg);
  },
}));

import { ShareJobController } from '../src/lifts/shareJobs';
import {
  applyPeekPreset,
  buildUniqueShareSlug,
  createPeekState,
  formatPeekStatus,
  nudgePeekBounds,
  selectHighlightClips,
  shiftPeekRep,
} from '../src/lifts/share';
import type { LiftSession, VideoMeta } from '../src/lifts/types';

function makeReq(overrides: Partial<CreateSharePageRequest> = {}): CreateSharePageRequest {
  return {
    sessionId: 'sess-share-1',
    slug: 'upper-1-2026-12-10',
    title: 'Upper 1',
    dateLabel: 'Thu, Dec 10, 2026',
    summaryMeta: '12 sets · 14,500 lb',
    includeAudio: false,
    items: [
      {
        exName: 'Bench Press',
        subLabel: 'Set 3 / 3 · Top Set',
        loadLabel: '225 lb × 5',
        lanUrl: '/clips/2026-12-10/bench.mp4',
        fileName: 'bench.mp4',
        durationSec: 18,
      },
    ],
    ...overrides,
  };
}

function makeFakeStorage() {
  const map = new Map<string, string>();
  return {
    getItem: (k: string) => map.get(k) ?? null,
    setItem: (k: string, v: string) => { map.set(k, v); },
    removeItem: (k: string) => { map.delete(k); },
    clear: () => { map.clear(); },
  };
}

function makeFakeDoc(opts: { hidden?: boolean; hasModal?: boolean } = {}) {
  return {
    hidden: !!opts.hidden,
    querySelector: (sel: string) => (opts.hasModal && sel.includes('modal') ? {} : null),
  };
}

describe('ShareJobController non-blocking UX & guards', () => {
  const prevOnline = gymCam.online;
  const prevRecording = gymCam.recording;
  const prevFetch = globalThis.fetch;
  const prevLS = (globalThis as { localStorage?: unknown }).localStorage;
  const prevDoc = (globalThis as { document?: unknown }).document;

  beforeEach(() => {
    sheetState.opened.length = 0;
    sheetState.toasts.length = 0;
    gymCam.online = true;
    gymCam.recording = false;
    (globalThis as { localStorage?: unknown }).localStorage = makeFakeStorage();
    (globalThis as { document?: unknown }).document = makeFakeDoc();
  });

  afterEach(() => {
    gymCam.online = prevOnline;
    gymCam.recording = prevRecording;
    globalThis.fetch = prevFetch;
    (globalThis as { localStorage?: unknown }).localStorage = prevLS;
    (globalThis as { document?: unknown }).document = prevDoc;
  });

  it('tracks pct progression, persists active job, and auto-opens Share Ready when safe', async () => {
    const ctrl = new ShareJobController();
    const seenPcts: number[] = [];
    ctrl.changed.on((v) => {
      if (v.phase === 'running' || v.phase === 'done') seenPcts.push(v.pct);
    });

    let pollIdx = 0;
    globalThis.fetch = (async (input: string) => {
      if (input.endsWith('/api/shares/start')) {
        return {
          ok: true,
          status: 202,
          json: async () => ({
            ok: true,
            jobId: 'job-ok-1',
            status: 'running',
            stage: 'Starting share build…',
            clipDone: 0,
            clipTotal: 1,
            pct: 5,
          }),
        };
      }
      if (input.endsWith('/api/shares/job/job-ok-1')) {
        pollIdx++;
        if (pollIdx === 1) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              ok: true,
              jobId: 'job-ok-1',
              status: 'running',
              stage: 'Prepared 1 / 1 · Bench Press',
              clipDone: 1,
              clipTotal: 1,
              pct: 92,
            }),
          };
        }
        return {
          ok: true,
          status: 200,
          json: async () => ({
            ok: true,
            jobId: 'job-ok-1',
            status: 'done',
            stage: 'Ready',
            clipDone: 1,
            clipTotal: 1,
            pct: 100,
            result: {
              ok: true,
              slug: 'upper-1-2026-12-10',
              title: 'Upper 1',
              includeAudio: false,
              clipCount: 1,
              totalBytes: 4_000_000,
              totalMb: 3.81,
              totalDurSec: 18,
              shareUrl: '/shares/upper-1-2026-12-10/',
              publicUrl: 'https://optiplex.tail985e99.ts.net:8443/shares/upper-1-2026-12-10/',
              publicReady: true,
            },
          }),
        };
      }
      return { ok: false, status: 404, json: async () => ({ ok: false }) };
    }) as unknown as typeof fetch;

    const ok = await ctrl.start(makeReq(), 1);
    expect(ok).toBe(true);
    expect(ctrl.state.phase).toBe('done');
    expect(ctrl.state.pct).toBe(100);
    expect(ctrl.state.autoOpened).toBe(true);
    expect(seenPcts).toContain(5);
    expect(seenPcts).toContain(92);
    expect(seenPcts[seenPcts.length - 1]).toBe(100);
    expect(sheetState.opened.length).toBe(1);
    expect(sheetState.opened[0].html).toContain('Share Ready');
    expect(sheetState.opened[0].html).toContain('Share Link');
    expect(localStorage.getItem('armory.share.active_job.v1')).toBeNull();
  });

  it('suppresses auto-open during Red camera recording or open modal and opens on tap / foreground resume', async () => {
    const ctrl = new ShareJobController();
    gymCam.recording = true;

    globalThis.fetch = (async (input: string) => {
      if (input.endsWith('/api/shares/start')) {
        return {
          ok: true,
          status: 202,
          json: async () => ({ ok: true, jobId: 'job-guard', status: 'running', clipDone: 0, clipTotal: 1, pct: 5 }),
        };
      }
      return {
        ok: true,
        status: 200,
        json: async () => ({
          ok: true,
          jobId: 'job-guard',
          status: 'done',
          pct: 100,
          result: {
            ok: true,
            slug: 'upper-1-guard',
            title: 'Upper 1',
            includeAudio: false,
            clipCount: 1,
            totalBytes: 2_000_000,
            totalMb: 1.9,
            totalDurSec: 15,
            shareUrl: '/shares/upper-1-guard/',
            publicUrl: 'https://optiplex.tail985e99.ts.net:8443/shares/upper-1-guard/',
          },
        }),
      };
    }) as unknown as typeof fetch;

    const ok = await ctrl.start(makeReq(), 1);
    expect(ok).toBe(true);
    expect(ctrl.state.phase).toBe('done');
    expect(ctrl.state.autoOpened).toBe(false);
    expect(sheetState.opened.length).toBe(0);

    // Also suppressed if a modal is open even after recording stops
    gymCam.recording = false;
    (globalThis as { document?: unknown }).document = makeFakeDoc({ hasModal: true });
    ctrl.onForegroundResume();
    expect(sheetState.opened.length).toBe(0);

    // Safe now -> onForegroundResume (or tapping pill) opens once
    (globalThis as { document?: unknown }).document = makeFakeDoc({ hasModal: false });
    ctrl.onForegroundResume();
    expect(ctrl.state.autoOpened).toBe(true);
    expect(sheetState.opened.length).toBe(1);
  });

  it('prevents concurrent duplicate starts while running', async () => {
    const ctrl = new ShareJobController();
    let releaseStart!: () => void;
    let startCalls = 0;

    globalThis.fetch = (async (input: string) => {
      if (input.endsWith('/api/shares/start')) {
        startCalls++;
        await new Promise<void>((r) => { releaseStart = r; });
        return {
          ok: true,
          status: 202,
          json: async () => ({ ok: true, jobId: 'job-dup', status: 'running', clipDone: 0, clipTotal: 1, pct: 5 }),
        };
      }
      return {
        ok: true,
        status: 200,
        json: async () => ({
          ok: true,
          jobId: 'job-dup',
          status: 'done',
          pct: 100,
          result: {
            ok: true,
            slug: 's',
            title: 'Upper 1',
            includeAudio: false,
            clipCount: 1,
            totalBytes: 1000,
            totalMb: 0.1,
            totalDurSec: 5,
            shareUrl: '/shares/s/',
            publicUrl: 'https://example.com/s/',
          },
        }),
      };
    }) as unknown as typeof fetch;

    const p1 = ctrl.start(makeReq(), 1);
    const p2 = await ctrl.start(makeReq(), 1);
    expect(p2).toBe(false);
    expect(sheetState.toasts).toContain('Share already building — check top bar');
    expect(startCalls).toBe(1);

    releaseStart();
    expect(await p1).toBe(true);
  });

  it('resumes persisted job after reload and supports error retry', async () => {
    const req = makeReq();
    localStorage.setItem(
      'armory.share.active_job.v1',
      JSON.stringify({ jobId: 'job-resume', title: 'Upper 1', clipTotal: 1, startedAtMs: Date.now(), req }),
    );

    let failOnce = true;
    globalThis.fetch = (async (input: string) => {
      if (input.endsWith('/api/shares/job/job-resume')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            ok: true,
            jobId: 'job-resume',
            status: 'done',
            pct: 100,
            result: {
              ok: true,
              slug: 'resumed',
              title: 'Upper 1',
              includeAudio: false,
              clipCount: 1,
              totalBytes: 1000,
              totalMb: 1.0,
              totalDurSec: 12,
              shareUrl: '/shares/resumed/',
              publicUrl: 'https://optiplex.tail985e99.ts.net:8443/shares/resumed/',
            },
          }),
        };
      }
      if (input.endsWith('/api/shares/start')) {
        if (failOnce) {
          failOnce = false;
          return { ok: false, status: 500, json: async () => ({ ok: false, error: 'NVENC busy' }) };
        }
        return {
          ok: true,
          status: 202,
          json: async () => ({ ok: true, jobId: 'job-retry', status: 'running', pct: 5 }),
        };
      }
      if (input.endsWith('/api/shares/job/job-retry')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            ok: true,
            jobId: 'job-retry',
            status: 'done',
            pct: 100,
            result: {
              ok: true,
              slug: 'retried',
              title: 'Upper 1',
              includeAudio: false,
              clipCount: 1,
              totalBytes: 1000,
              totalMb: 1.0,
              totalDurSec: 12,
              shareUrl: '/shares/retried/',
              publicUrl: 'https://optiplex.tail985e99.ts.net:8443/shares/retried/',
            },
          }),
        };
      }
      return { ok: false, status: 404, json: async () => ({ ok: false }) };
    }) as unknown as typeof fetch;

    const ctrl = new ShareJobController();
    ctrl.resumePending(1);
    expect(ctrl.state.phase).toBe('running');
    expect(ctrl.state.jobId).toBe('job-resume');

    await vi.waitFor(() => expect(ctrl.state.phase).toBe('done'));
    expect(sheetState.opened.length).toBe(1);

    // Now test error + retry
    ctrl.dismiss();
    const okFail = await ctrl.start(makeReq(), 1);
    expect(okFail).toBe(false);
    expect(ctrl.state.phase).toBe('error');
    expect(ctrl.state.error).toContain('NVENC busy');

    const okRetry = await ctrl.retry();
    expect(okRetry).toBe(true);
    expect(ctrl.state.phase).toBe('done');
  });

  it('clears share state when Share Ready closes via X/backdrop/Back and survives fresh start while open', async () => {
    const ctrl = new ShareJobController();
    globalThis.fetch = (async (input: string) => {
      if (input.endsWith('/api/shares/start')) {
        return {
          ok: true,
          status: 202,
          json: async () => ({ ok: true, jobId: 'job-close-1', status: 'running', clipDone: 0, clipTotal: 1, pct: 5 }),
        };
      }
      return {
        ok: true,
        status: 200,
        json: async () => ({
          ok: true,
          jobId: 'job-close-1',
          status: 'done',
          pct: 100,
          result: {
            ok: true,
            slug: 'upper-1-close',
            title: 'Upper 1',
            includeAudio: false,
            clipCount: 1,
            totalBytes: 2_000_000,
            totalMb: 1.9,
            totalDurSec: 12,
            shareUrl: '/shares/upper-1-close/',
            publicUrl: 'https://optiplex.tail985e99.ts.net:8443/shares/upper-1-close/',
          },
        }),
      };
    }) as unknown as typeof fetch;

    expect(await ctrl.start(makeReq(), 1)).toBe(true);
    expect(ctrl.state.phase).toBe('done');
    expect(ctrl.state.autoOpened).toBe(true);
    expect(sheetState.opened.length).toBe(1);

    // Simulating X, backdrop tap, or Android Back closing Share Ready clears phase back to idle
    sheetState.opened[0].close();
    expect(ctrl.state.phase).toBe('idle');

    // Starting a new share while an older Share Ready sheet is open must not abort the fresh run
    expect(await ctrl.start(makeReq(), 1)).toBe(true);
    expect(sheetState.opened.length).toBe(2);
    expect(await ctrl.start(makeReq({ slug: 'upper-1-second' }), 1)).toBe(true);
    expect(ctrl.state.phase).toBe('done');
    expect(sheetState.opened[1].closed).toBe(true);
    expect(sheetState.opened.length).toBe(3);
  });
});

describe('Unique share slugs & 3-rep peek helpers', () => {
  it('builds local-date unique share slugs for highlights and peek modes', () => {
    const dt = new Date(2026, 11, 10, 21, 15, 0).getTime();
    const s1 = buildUniqueShareSlug('Lower 1', dt, 'highlights', 'a1b2');
    const s2 = buildUniqueShareSlug('Lower 1', dt, 'peek', 'c3d4');
    expect(s1).toBe('lower-1-2026-12-10-a1b2');
    expect(s2).toBe('lower-1-2026-12-10-peek-c3d4');
    expect(buildUniqueShareSlug('Lower 1', dt, 'highlights')).not.toBe(
      buildUniqueShareSlug('Lower 1', dt, 'highlights'),
    );
  });

  it('defaults to Middle 3 reps, shifts 1 rep at a time, nudges cleanly, and formats groove score', () => {
    const reps = Array.from({ length: 10 }, (_, i) => ({
      num: i + 1,
      startSec: 2 + i * 2.5,
      midSec: 3.1 + i * 2.5,
      endSec: 4.5 + i * 2.5,
      durSec: 2.5,
    }));
    let st = createPeekState('k1', 'v1', 30, 0, 30, {
      ok: true,
      clipDurSec: 30,
      baseStartSec: 0,
      baseEndSec: 30,
      mode: 'reps',
      totalReps: 10,
      reps,
      suggested: {
        startIdx: 3,
        endIdx: 5,
        startSec: 9.0,
        endSec: 17.5,
        durSec: 8.5,
        avgRepSec: 2.5,
        cadenceScore: 100,
        label: 'Reps 4–6 of 10',
      },
    });
    expect(st.preset).toBe('middle');
    expect(st.repStartIdx).toBe(3);
    expect(st.repEndIdx).toBe(5);
    expect(st.peekLabel).toBe('Reps 4–6 of 10');
    expect(formatPeekStatus(st)).toBe('Reps 4–6 of 10 · 2.5s/rep · 100% groove');

    st = shiftPeekRep(st, 1);
    expect(st.repStartIdx).toBe(4);
    expect(st.repEndIdx).toBe(6);
    expect(st.peekLabel).toBe('Reps 5–7 of 10');

    st = applyPeekPreset(st, 'last', 3);
    expect(st.preset).toBe('last');
    expect(st.repStartIdx).toBe(7);
    expect(st.repEndIdx).toBe(9);

    st = nudgePeekBounds(st, 'start', -0.5);
    expect(st.preset).toBe('custom');
    expect(st.startSec).toBe(18.5);
    expect(st.peekLabel).toBe('9.0s peek');

    st = applyPeekPreset(st, 'full', 3);
    expect(st.preset).toBe('full');
    expect(st.startSec).toBe(0);
    expect(st.endSec).toBe(30);
    expect(st.peekLabel).toBe('');

    // Re-slice to 1 Rep, shift singular rep, re-slice to 2 Reps, and handle 3-rep short set toggling 3 -> 1 -> 3
    let s1 = applyPeekPreset(st, 'middle', 1);
    expect(s1.mode).toBe('reps');
    expect(s1.repStartIdx).toBe(4);
    expect(s1.repEndIdx).toBe(4);
    expect(s1.peekLabel).toBe('Rep 5 of 10');
    expect(formatPeekStatus(s1)).toBe('Rep 5 of 10 · 2.5s/rep');

    s1 = shiftPeekRep(s1, 1);
    expect(s1.repStartIdx).toBe(5);
    expect(s1.repEndIdx).toBe(5);
    expect(s1.peekLabel).toBe('Rep 6 of 10');

    const s2 = applyPeekPreset(s1, 'middle', 2);
    expect(s2.repStartIdx).toBe(4);
    expect(s2.repEndIdx).toBe(5);
    expect(s2.peekLabel).toBe('Reps 5–6 of 10');

    const reps3 = reps.slice(0, 3);
    let shortSet = createPeekState('k3', 'v3', 12, 0, 12, {
      ok: true,
      clipDurSec: 12,
      baseStartSec: 0,
      baseEndSec: 12,
      mode: 'full',
      totalReps: 3,
      reps: reps3,
    }, 3);
    expect(shortSet.preset).toBe('full');
    shortSet = applyPeekPreset(shortSet, 'middle', 1);
    expect(shortSet.mode).toBe('reps');
    expect(shortSet.peekLabel).toBe('Rep 2 of 3');
    shortSet = applyPeekPreset(shortSet, 'middle', 3);
    expect(shortSet.mode).toBe('full');
    expect(shortSet.preset).toBe('full');
  });

  it('includes exId, exType, and loggedReps on selectHighlightClips', () => {
    const sess: LiftSession = {
      id: 's1',
      name: 'Lower 1',
      routineId: null,
      eventId: null,
      startMs: Date.now(),
      endMs: Date.now(),
      status: 'done',
      rpe: null,
      bwKg: null,
      exs: [
        {
          uid: 'exu1',
          exId: 'low-bar-squat',
          sets: [{ id: 'set1', kind: 'n', w: 125, r: 10, done: true, vids: ['vid1'] }],
        },
      ],
    };
    const vids = new Map<string, VideoMeta>([
      [
        'vid1',
        {
          id: 'vid1',
          sessionId: 's1',
          exId: 'low-bar-squat',
          setId: 'set1',
          ms: Date.now(),
          mime: 'video/mp4',
          bytes: 1000,
          thumb: '',
          source: 'gymcam',
          camera: 'Rack Cam',
          lanUrl: '/clips/2026-12-10/squat.mp4',
          fileName: 'squat.mp4',
          durationSec: 30,
        },
      ],
    ]);
    const out = selectHighlightClips(sess, 'top', {
      unit: 'lb',
      exOf: () => ({
        id: 'low-bar-squat',
        name: 'Low Bar Squat',
        type: 'weight',
        equip: 'bb',
        primary: ['qu'],
        secondary: ['gl'],
        custom: false,
      }),
      prs: new Map(),
      videos: vids,
    });
    expect(out.length).toBe(1);
    expect(out[0].exId).toBe('low-bar-squat');
    expect(out[0].exType).toBe('weight');
    expect(out[0].loggedReps).toBe(10);
  });
});
