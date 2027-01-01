import fs from 'node:fs';
import path from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  MAX_BAR_PATH_POINTS,
  formatLoadReadout,
  sanitizeBarPath,
  validateAnalyticsSidecar,
  validateClipSidecar,
  validateLoadSidecar,
  type BarPathPoint,
  type RackAnalyticsSidecar,
  type RackClipSidecar,
  type RackLoadSidecar,
  type RackRep,
} from '../src/rackclip/types';
import { RackClipClient, RackClipError, describeRackClipError, encodeStoragePath } from '../src/rackclip/client';
import {
  computeVideoContentRect,
  findActiveRep,
  interpolateBarPathAt,
  isDurationMismatch,
  lowerBoundByTime,
  mapNormToBox,
  parseObjectPosition,
  planBarPathOverlay,
  renderBarPathFrame,
  repPhaseAt,
  repStartsWithDown,
  type BarPathCtx,
} from '../src/rackclip/barPathOverlay';
import {
  compactRackAnalytics,
  mergeRackAnalyticsIntoClip,
  normalizeSyncedAnalytics,
  planAnalyticsAndLegacySync,
  stripBarPathForBackup,
} from '../src/lifts/analyticsSync';
import type { ClipAnalytics, VideoMeta } from '../src/lifts/types';

// Real live `POST /api/clips/rackengine/analyze` replies captured from OptiPlex :8766 (2027-01-01):
// Low Bar Squat 365x1 (Rack Cam, marker, 192 pts), Deadlift x6 (marker, 374 pts), Triceps Isometric Hold (hold fast path).
const LIVE = JSON.parse(
  fs.readFileSync(path.join(__dirname, 'fixtures', 'rackengine_live_analyze.json'), 'utf8'),
) as Record<string, { ok: true; clip: RackClipSidecar; analytics: RackAnalyticsSidecar; load: RackLoadSidecar | null; urls: Record<string, string> }>;

const clone = <T>(v: T): T => JSON.parse(JSON.stringify(v)) as T;
const SQUAT = LIVE['low-bar-squat'];
const DEADLIFT = LIVE.deadlift;
const HOLD = LIVE['triceps-isometric-hold'];

const rep = (o: Partial<RackRep> = {}): RackRep => ({
  n: 1, startSec: 2, turnSec: 3, endSec: 4, durSec: 2, upSec: 0.9, downSec: 1, pauseSec: 0.1, ...o,
});
const pt = (t: number, x: number, y: number, conf = 1): BarPathPoint => ({ t, x, y, conf, source: 'marker' });

// ---------------------------------------------------------------------------
// Contracts
// ---------------------------------------------------------------------------

describe('rackclip/types — locked RC / RA / RR validators', () => {
  it('accepts the real live RackEngine squat, deadlift and hold replies', () => {
    for (const doc of [SQUAT, DEADLIFT, HOLD]) {
      expect(validateClipSidecar(doc.clip).errors).toEqual([]);
      expect(validateAnalyticsSidecar(doc.analytics).errors).toEqual([]);
      expect(validateLoadSidecar(doc.load).errors).toEqual([]);
    }
    expect(SQUAT.analytics.barPath!.length).toBe(192);
    expect(HOLD.analytics.mode).toBe('hold');
    expect(HOLD.analytics.barPath).toBeUndefined();
  });

  it('accepts legacy ClipAnalytics v1 documents without schema/module', () => {
    const legacy = clone(SQUAT.analytics) as Partial<RackAnalyticsSidecar>;
    delete legacy.schema;
    delete legacy.module;
    delete legacy.barPath;
    expect(validateAnalyticsSidecar(legacy).ok).toBe(true);
  });

  it('rejects NaN / Infinity / booleans in numeric fields', () => {
    const a = clone(SQUAT.analytics) as unknown as Record<string, unknown>;
    a.avgUpSec = Number.NaN;
    a.confidence = Number.POSITIVE_INFINITY;
    a.detectedReps = true;
    const r = validateAnalyticsSidecar(a);
    expect(r.ok).toBe(false);
    expect(r.errors.join('|')).toMatch(/avgUpSec/);
    expect(r.errors.join('|')).toMatch(/confidence/);
    expect(r.errors.join('|')).toMatch(/detectedReps/);

    const c = clone(SQUAT.clip) as unknown as { media: Record<string, unknown>; detection: Record<string, unknown> };
    c.media.bytes = 1.5;
    c.media.fps = Number.NEGATIVE_INFINITY;
    c.detection.confidence = 1.2;
    const rc = validateClipSidecar(c);
    expect(rc.ok).toBe(false);
    expect(rc.errors).toEqual(expect.arrayContaining([
      'media.bytes must be an integer >= 0',
      'media.fps must be a finite number >= 0',
      'detection.confidence must be a finite number in [0, 1]',
    ]));

    const l = clone(SQUAT.load) as unknown as Record<string, unknown>;
    l.barTareLb = Number.NaN;
    l.platesPerSideLb = [45, 0];
    l.mismatchFlag = 'no';
    const rr = validateLoadSidecar(l);
    expect(rr.ok).toBe(false);
    expect(rr.errors).toEqual(expect.arrayContaining([
      'barTareLb must be a finite number >= 0',
      'platesPerSideLb[1] must be a finite number > 0',
      'mismatchFlag must be a boolean',
    ]));
  });

  it('rejects out-of-range [0..1] bar-path coordinates and bad sources', () => {
    const a = clone(SQUAT.analytics);
    a.barPath![3] = { ...a.barPath![3], x: 1.2 };
    a.barPath![4] = { ...a.barPath![4], y: -0.01 };
    a.barPath![5] = { ...a.barPath![5], conf: Number.NaN };
    (a.barPath![6] as { source: string }).source = 'laser';
    const r = validateAnalyticsSidecar(a);
    expect(r.ok).toBe(false);
    expect(r.errors).toEqual(expect.arrayContaining([
      'barPath[3].x must be in [0, 1]',
      'barPath[4].y must be in [0, 1]',
      'barPath[5].conf must be a finite number',
      'barPath[6].source invalid: "laser"',
    ]));
  });

  it('rejects inverted clip windows and inverted reps', () => {
    const c = clone(SQUAT.clip);
    c.window.trimStartSec = 10;
    c.window.trimEndSec = 4;
    c.window.unrackSec = 9;
    c.window.rerackSec = 3;
    const rc = validateClipSidecar(c);
    expect(rc.errors).toEqual(expect.arrayContaining([
      'window.trimEndSec must be >= window.trimStartSec >= 0',
      'window.rerackSec must be >= window.unrackSec',
    ]));

    const a = clone(DEADLIFT.analytics);
    a.reps[2] = { ...a.reps[2], startSec: 20, endSec: 19 };
    expect(validateAnalyticsSidecar(a).errors).toContain('reps[2].endSec must be >= reps[2].startSec');
  });

  it('enforces enums and schema ids', () => {
    const c = clone(SQUAT.clip) as unknown as { source: { kind: string }; lift: { equipment: string }; schema: string };
    c.source.kind = 'webcam';
    c.lift.equipment = 'kettlebell';
    c.schema = 'rackengine.clip.v2';
    const rc = validateClipSidecar(c);
    expect(rc.ok).toBe(false);
    expect(rc.errors.length).toBeGreaterThanOrEqual(3);
    expect(validateLoadSidecar({ ...clone(SQUAT.load), status: 'guess' }).ok).toBe(false);
    expect(validateAnalyticsSidecar({ ...clone(SQUAT.analytics), mode: 'sets' }).ok).toBe(false);
    expect(validateClipSidecar(null).ok).toBe(false);
    expect(validateAnalyticsSidecar([]).ok).toBe(false);
  });

  it('sanitizeBarPath drops invalid samples, sorts, and caps at 600 points', () => {
    const raw = [pt(0.2, 0.5, 0.5), pt(0.1, 0.4, 0.4), { t: 0.3, x: 2, y: 0.5, conf: 1, source: 'marker' }, null, pt(0.4, 0.5, Number.NaN)];
    const { points, dropped } = sanitizeBarPath(raw);
    expect(points.map((p) => p.t)).toEqual([0.1, 0.2]);
    expect(dropped).toBe(3);
    const many = Array.from({ length: 1500 }, (_, i) => pt(i / 10, 0.5, 0.5));
    const capped = sanitizeBarPath(many);
    expect(capped.points.length).toBe(MAX_BAR_PATH_POINTS);
    expect(capped.points[0].t).toBe(0);
    expect(capped.points[MAX_BAR_PATH_POINTS - 1].t).toBe(149.9);
    expect(sanitizeBarPath('nope')).toEqual({ points: [], dropped: 0 });
  });

  it('formats RR readouts only when the reader produced a real number', () => {
    expect(formatLoadReadout(SQUAT.load)).toBeNull(); // live engine emits `pending`
    const ok: RackLoadSidecar = { ...clone(SQUAT.load!), status: 'ok', totalLb: 365, confidence: 0.95, loggedWeightLb: 365 };
    expect(formatLoadReadout(ok)).toEqual({ text: 'Read 365 lb', mismatch: false, tentative: false });
    const mm: RackLoadSidecar = { ...ok, totalLb: 375, mismatchFlag: true, mismatchDeltaLb: 10 };
    expect(formatLoadReadout(mm)).toEqual({ text: 'Read 375 lb · logged 365', mismatch: true, tentative: false });
    expect(formatLoadReadout({ ...ok, status: 'shadow', totalLb: 92.5 })?.text).toBe('Read 92.5 lb');
    expect(formatLoadReadout({ ...ok, status: 'occluded' })).toBeNull();
    expect(formatLoadReadout(null)).toBeNull();
  });
});

// ---------------------------------------------------------------------------
// HTTP client
// ---------------------------------------------------------------------------

type FetchArgs = [string, RequestInit | undefined];
const jsonRes = (body: unknown, status = 200): Response =>
  ({ ok: status >= 200 && status < 300, status, text: async () => JSON.stringify(body) }) as unknown as Response;
const textRes = (text: string, status = 200): Response =>
  ({ ok: status >= 200 && status < 300, status, text: async () => text }) as unknown as Response;

const mkClient = (impl: (...a: FetchArgs) => Promise<Response>, extra: Partial<ConstructorParameters<typeof RackClipClient>[0]> = {}) => {
  const calls: FetchArgs[] = [];
  const fetchImpl = (async (url: string, init?: RequestInit) => {
    calls.push([url, init]);
    return impl(url, init);
  }) as unknown as typeof fetch;
  return { client: new RackClipClient({ baseUrl: 'http://192.168.1.152:8766/', fetchImpl, ...extra }), calls };
};

const abortable = (init?: RequestInit): Promise<Response> =>
  new Promise((_, reject) => {
    init?.signal?.addEventListener('abort', () => reject(Object.assign(new Error('aborted'), { name: 'AbortError' })));
  });

describe('rackclip/client — typed RackEngine API client', () => {
  afterEach(() => vi.useRealTimers());

  it('posts analyze to /api/clips/rackengine/analyze and returns validated RC/RA/RR', async () => {
    const { client, calls } = mkClient(async () => jsonRes(SQUAT));
    const res = await client.analyze({ lanUrl: '/clips/2026-12-31/Low_Bar_Squat_193054_bf7072.mp4', exId: 'low-bar-squat', exName: 'Low Bar Squat', exType: 'weight', persist: false });
    expect(calls[0][0]).toBe('http://192.168.1.152:8766/api/clips/rackengine/analyze');
    expect(calls[0][1]?.method).toBe('POST');
    expect((calls[0][1]?.headers as Record<string, string>)['Content-Type']).toBe('application/json');
    expect(JSON.parse(String(calls[0][1]?.body))).toMatchObject({ exId: 'low-bar-squat', exType: 'weight', persist: false });
    expect(res.clip.module).toBe('RC');
    expect(res.analytics.barPath?.length).toBe(192);
    expect(res.load?.status).toBe('pending');
  });

  it('supports the /api/rackclip alias and a live baseUrl getter', async () => {
    let base = 'http://a.local:1';
    const { client, calls } = mkClient(async () => jsonRes({ ok: true, engine: 'RackEngine', backends: [], schemas: {}, liveBackend: 'yolo11n-pose' }), {
      baseUrl: () => base, apiPrefix: '/api/rackclip/',
    });
    await client.health();
    base = 'http://b.local:2/';
    await client.health();
    expect(calls.map((c) => c[0])).toEqual(['http://a.local:1/api/rackclip/health', 'http://b.local:2/api/rackclip/health']);
    expect(calls[0][1]?.headers).toBeUndefined(); // GETs stay simple requests (no CORS preflight)
  });

  it('surfaces server JSON errors as structured http errors (never silent)', async () => {
    const { client } = mkClient(async () => jsonRes({ ok: false, error: 'Clip file not found' }, 404));
    await expect(client.analyze({ fileName: 'nope.mp4' })).rejects.toMatchObject({ kind: 'http', status: 404, message: 'Clip file not found' });
    const { client: c2 } = mkClient(async () => textRes('<html>502</html>', 502));
    await expect(c2.health()).rejects.toMatchObject({ kind: 'http', status: 502 });
    const { client: c3 } = mkClient(async () => textRes('{not json', 200));
    await expect(c3.health()).rejects.toMatchObject({ kind: 'parse' });
    const { client: c4 } = mkClient(async () => jsonRes({ ok: false, error: 'boom' }, 200));
    await expect(c4.schemas()).rejects.toMatchObject({ kind: 'http', message: 'boom' });
  });

  it('rejects replies that break the locked contract with schema issues', async () => {
    const bad = clone(SQUAT);
    bad.analytics.barPath![0].x = 7;
    const { client } = mkClient(async () => jsonRes(bad));
    const err = await client.analyze({ lanUrl: '/clips/x.mp4' }).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(RackClipError);
    expect((err as RackClipError).kind).toBe('schema');
    expect((err as RackClipError).issues?.[0]).toBe('barPath[0].x must be in [0, 1]');
    expect(describeRackClipError(err)).toMatch(/contract/);
  });

  it('validates requests before any network I/O', async () => {
    const { client, calls } = mkClient(async () => jsonRes(SQUAT));
    await expect(client.analyze({})).rejects.toMatchObject({ kind: 'request' });
    await expect(client.analyze({ lanUrl: '/clips/a.mp4', loggedReps: Number.NaN })).rejects.toMatchObject({ kind: 'request' });
    await expect(client.analyze({ lanUrl: '/clips/a.mp4', loggedReps: 0 })).rejects.toMatchObject({ kind: 'request' });
    await expect(client.deleteClip('../etc', 'x')).rejects.toMatchObject({ kind: 'request' });
    expect(() => client.fileUrl('sessions/../../clips/a.mp4')).toThrow(RackClipError);
    expect(calls.length).toBe(0);
    expect(() => new RackClipClient({ baseUrl: 'ftp://x', fetchImpl: fetch }).baseUrl()).toThrow(/http/);
  });

  it('times out with a finite timeout and reports kind=timeout', async () => {
    vi.useFakeTimers();
    const { client } = mkClient((_u, init) => abortable(init), { timeoutMs: 1500 });
    const p = client.health().catch((e: unknown) => e);
    await vi.advanceTimersByTimeAsync(1600);
    const err = (await p) as RackClipError;
    expect(err.kind).toBe('timeout');
    expect(describeRackClipError(err)).toBe('OptiPlex took too long to answer');
  });

  it('honours a caller AbortSignal (before and during the request)', async () => {
    const { client, calls } = mkClient((_u, init) => abortable(init));
    const pre = new AbortController();
    pre.abort();
    await expect(client.health({ signal: pre.signal })).rejects.toMatchObject({ kind: 'aborted' });
    expect(calls.length).toBe(0);
    const mid = new AbortController();
    const p = client.analyze({ lanUrl: '/clips/a.mp4' }, { signal: mid.signal });
    mid.abort();
    await expect(p).rejects.toMatchObject({ kind: 'aborted' });
  });

  it('maps fetch rejections (offline) to kind=network', async () => {
    const { client } = mkClient(async () => { throw new TypeError('Failed to fetch'); });
    await expect(client.stations()).rejects.toMatchObject({ kind: 'network' });
  });

  it('builds encoded file URLs and validates fetched sidecars', async () => {
    const { client, calls } = mkClient(async () => jsonRes(SQUAT.analytics));
    expect(client.fileUrl('sessions/s 1/c#2/clip.mp4')).toBe('http://192.168.1.152:8766/api/clips/rackengine/files/sessions/s%201/c%232/clip.mp4');
    expect(encodeStoragePath('\\sessions\\a\\b.json')).toBe('sessions/a/b.json');
    const ra = await client.fetchSidecar('sessions/s1/c1/analytics.json', 'RA');
    expect(ra.barPath?.length).toBe(192);
    expect(calls[0][0]).toMatch(/\/files\/sessions\/s1\/c1\/analytics\.json$/);
    await expect(client.fetchSidecar('sessions/s1/c1/analytics.json', 'RC')).rejects.toMatchObject({ kind: 'schema' });
    expect(client.resolveUrl('/api/clips/rackengine/files/sessions/a/clip.mp4')).toBe('http://192.168.1.152:8766/api/clips/rackengine/files/sessions/a/clip.mp4');
  });

  it('parses delete replies strictly', async () => {
    const { client, calls } = mkClient(async () => jsonRes({ ok: true, deleted: { 'clip.mp4': true, 'clip.json': true, 'analytics.json': false } }));
    const res = await client.deleteClip('sess1', 'clipA');
    expect(calls[0][1]?.method).toBe('DELETE');
    expect(calls[0][0]).toBe('http://192.168.1.152:8766/api/clips/rackengine/sessions/sess1/clipA');
    expect(res.deleted).toEqual({ 'clip.mp4': true, 'clip.json': true, 'analytics.json': false, 'load.json': false });
  });
});

// ---------------------------------------------------------------------------
// Isolated Buddy Phone-Cam client methods
// ---------------------------------------------------------------------------

describe('rackclip/client — Buddy Phone-Cam upload & job polling API', () => {
  afterEach(() => vi.useRealTimers());

  const buddyLimits = {
    maxChunkBytes: 8 * 1024 * 1024,
    maxClipBytes: 120 * 1024 * 1024,
    maxChunksPerClip: 300,
    maxClipsPerSession: 40,
    ttlSec: 604800,
  };

  it('runs session create -> clip create -> chunk PUT -> finalize -> poll -> list -> delete', async () => {
    const sid = 'buddy-abcdefghijklmnop';
    const tok = 'secret-buddy-token-1234';
    const cid = 'clip-0123456789abcdef';
    let pollCalls = 0;

    const { client, calls } = mkClient(async (url, init) => {
      if (url.endsWith('/api/rackclip/buddy/sessions') && init?.method === 'POST') {
        return jsonRes({ ok: true, sessionId: sid, token: tok, createdAtMs: 1000, expiresAtMs: 999999, ttlSec: 604800, limits: buddyLimits }, 201);
      }
      if (url.endsWith(`/sessions/${sid}/clips`) && init?.method === 'POST') {
        return jsonRes({
          ok: true, sessionId: sid, clipId: cid,
          chunkUrl: `/api/rackclip/buddy/sessions/${sid}/clips/${cid}/chunks/{n}`,
          finalizeUrl: `/api/rackclip/buddy/sessions/${sid}/clips/${cid}/finalize`,
          jobUrl: `/api/rackclip/buddy/sessions/${sid}/clips/${cid}/job`,
          maxChunkBytes: buddyLimits.maxChunkBytes, maxClipBytes: buddyLimits.maxClipBytes, maxChunksPerClip: 300,
        }, 201);
      }
      if (url.includes(`/chunks/0`) && init?.method === 'PUT') {
        return jsonRes({ ok: true, sessionId: sid, clipId: cid, index: 0, bytes: 4, sha256: 'abc', duplicate: false, totalBytes: 4, chunkCount: 1 });
      }
      if (url.endsWith('/finalize') && init?.method === 'POST') {
        return jsonRes({
          ok: true, sessionId: sid, clipId: cid, alreadyFinalized: false,
          storageKey: `sessions/${sid}/${cid}/clip.mp4`,
          videoUrl: `/api/rackclip/buddy/files/sessions/${sid}/${cid}/clip.mp4`,
          transcodeCodec: 'h264_nvenc', transcodeMs: 420,
          job: { sessionId: sid, clipId: cid, state: 'queued', deferredForWorkout: true, queuePosition: 1, pct: 0 },
        }, 202);
      }
      if (url.endsWith('/job') && init?.method === 'GET') {
        pollCalls += 1;
        if (pollCalls === 1) {
          return jsonRes({ ok: true, sessionId: sid, clipId: cid, state: 'queued', deferredForWorkout: true, queuePosition: 1, pct: 0 });
        }
        if (pollCalls === 2) {
          return jsonRes({ ok: true, sessionId: sid, clipId: cid, state: 'running', deferredForWorkout: false, pct: 15 });
        }
        return jsonRes({
          ok: true, sessionId: sid, clipId: cid, state: 'done', deferredForWorkout: false, pct: 100, analyzeMs: 5200,
          result: {
            clip: SQUAT.clip, analytics: SQUAT.analytics, load: SQUAT.load,
            urls: { video: `/api/rackclip/buddy/files/sessions/${sid}/${cid}/clip.mp4` },
          },
        });
      }
      if (url.endsWith(`/sessions/${sid}`) && init?.method === 'GET') {
        return jsonRes({
          ok: true, sessionId: sid, createdAtMs: 1000, expiresAtMs: 999999, label: 'Gym', limits: buddyLimits,
          clips: [{
            clipId: cid, status: 'done', createdAtMs: 1005, mime: 'video/webm', totalBytes: 4, chunkCount: 0,
            clip: SQUAT.clip,
            job: { sessionId: sid, clipId: cid, state: 'done', deferredForWorkout: false, pct: 100 },
            urls: { video: `/api/rackclip/buddy/files/sessions/${sid}/${cid}/clip.mp4` },
          }],
        });
      }
      if (url.endsWith(`/sessions/${sid}/clips/${cid}`) && init?.method === 'DELETE') {
        return jsonRes({
          ok: true, sessionId: sid, clipId: cid,
          deleted: { 'clip.mp4': true, 'clip.json': true, 'analytics.json': true, 'load.json': true, chunks: 0 },
        });
      }
      return jsonRes({ ok: false, error: `unexpected ${init?.method} ${url}` }, 404);
    });

    const sess = await client.createBuddySession({ label: 'Gym' });
    expect(sess.sessionId).toBe(sid);
    expect(sess.token).toBe(tok);

    const clip = await client.createBuddyClip(sid, tok, { mime: 'video/webm', exName: 'Squat' });
    expect(clip.clipId).toBe(cid);

    const ack = await client.uploadBuddyChunk(sid, tok, cid, 0, new Uint8Array([1, 2, 3, 4]), { contentType: 'video/webm', retries: 0 });
    expect(ack.bytes).toBe(4);
    expect((calls[2][1]?.headers as Record<string, string>).Authorization).toBe(`Bearer ${tok}`);
    expect((calls[2][1]?.headers as Record<string, string>)['Content-Type']).toBe('video/webm');

    const fin = await client.finalizeBuddyClip(sid, tok, cid, { totalChunks: 1 });
    expect(fin.transcodeCodec).toBe('h264_nvenc');
    expect(fin.job.deferredForWorkout).toBe(true);

    const seenStates: string[] = [];
    const done = await client.pollBuddyJob(sid, tok, cid, {
      intervalMs: 50,
      maxWaitMs: 5000,
      onUpdate: (j) => seenStates.push(`${j.state}:${j.deferredForWorkout}`),
    });
    expect(seenStates).toEqual(['queued:true', 'running:false', 'done:false']);
    expect(done.result?.analytics.barPath?.length).toBe(192);

    const listed = await client.listBuddySession(sid, tok);
    expect(listed.clips.length).toBe(1);
    expect(listed.clips[0].clip?.module).toBe('RC');

    const urlFromRel = client.buddyFileUrl(done.result!.urls.video!, tok);
    expect(urlFromRel).toBe(`http://192.168.1.152:8766/api/rackclip/buddy/files/sessions/${sid}/${cid}/clip.mp4?token=${tok}`);
    const urlFromKey = client.buddyFileUrl(`sessions/${sid}/${cid}/clip.mp4`, tok);
    expect(urlFromKey).toBe(urlFromRel);

    const del = await client.deleteBuddyClip(sid, tok, cid);
    expect(del.deleted['clip.mp4']).toBe(true);
  });

  it('retries idempotent chunk PUT on transient 503/network and stops immediately on 403/413', async () => {
    let attempts = 0;
    const { client } = mkClient(async () => {
      attempts += 1;
      if (attempts === 1) throw new TypeError('Failed to fetch');
      if (attempts === 2) return jsonRes({ ok: false, error: 'Temporarily busy' }, 503);
      return jsonRes({ ok: true, sessionId: 'buddy-123456789012', clipId: 'clip-12345678', index: 3, bytes: 3, sha256: 'hh', duplicate: true, totalBytes: 12, chunkCount: 4 });
    });
    const ack = await client.uploadBuddyChunk('buddy-123456789012', 'tok', 'clip-12345678', 3, new ArrayBuffer(3), {
      retries: 2,
      retryDelayMs: 1,
    });
    expect(attempts).toBe(3);
    expect(ack.duplicate).toBe(true);

    let authCalls = 0;
    const { client: cAuth } = mkClient(async () => {
      authCalls += 1;
      return jsonRes({ ok: false, error: 'Invalid session token' }, 403);
    });
    await expect(
      cAuth.uploadBuddyChunk('buddy-123456789012', 'bad', 'clip-12345678', 0, new Uint8Array([9]), { retries: 3, retryDelayMs: 1 }),
    ).rejects.toMatchObject({ kind: 'http', status: 403 });
    expect(authCalls).toBe(1);
  });

  it('enforces client-side validation, rejects Armory fields, and handles poll abort/timeout', async () => {
    const { client, calls } = mkClient(async () => jsonRes({
      ok: true, sessionId: 'buddy-123456789012', clipId: 'clip-12345678', state: 'queued', deferredForWorkout: true, pct: 0,
    }));

    // Validation before network I/O
    await expect(client.listBuddySession('buddy-123456789012', '')).rejects.toMatchObject({ kind: 'request' });
    await expect(client.uploadBuddyChunk('buddy-123456789012', 'tok', 'clip-12345678', -1, new Uint8Array([1]))).rejects.toMatchObject({ kind: 'request' });
    await expect(client.uploadBuddyChunk('buddy-123456789012', 'tok', 'clip-12345678', 0, new Uint8Array([]))).rejects.toMatchObject({ kind: 'request' });
    await expect(client.createBuddyClip('buddy-123456789012', 'tok', { lanUrl: '/clips/x.mp4' } as never)).rejects.toMatchObject({ kind: 'request' });
    await expect(client.finalizeBuddyClip('buddy-123456789012', 'tok', 'clip-12345678', { fileName: 'x.mp4' } as never)).rejects.toMatchObject({ kind: 'request' });
    expect(() => client.buddyFileUrl('sessions/../../clips/x.mp4', 'tok')).toThrow(RackClipError);
    expect(() => client.buddyFileUrl('/api/rackclip/buddy/files/../secret', 'tok')).toThrow(RackClipError);
    expect(() => client.buddyFileUrl('sessions/buddy-123456789012/clip-12345678/clip.mp4', '')).toThrow(RackClipError);
    expect(calls.length).toBe(0);

    // Abort poll during sleep
    const ctrl = new AbortController();
    const pollP = client.pollBuddyJob('buddy-123456789012', 'tok', 'clip-12345678', {
      intervalMs: 5000,
      maxWaitMs: 60_000,
      signal: ctrl.signal,
      onUpdate: () => ctrl.abort(),
    });
    await expect(pollP).rejects.toMatchObject({ kind: 'aborted' });

    // Bounded poll timeout
    await expect(
      client.pollBuddyJob('buddy-123456789012', 'tok', 'clip-12345678', { intervalMs: 50, maxWaitMs: 120 }),
    ).rejects.toMatchObject({ kind: 'timeout' });
  });

  it('rejects malformed RC/RA sidecars inside Buddy job results with kind=schema', async () => {
    const badAnalytics = clone(SQUAT.analytics);
    badAnalytics.barPath![0].y = 9.9;
    const { client } = mkClient(async () => jsonRes({
      ok: true, sessionId: 'buddy-123456789012', clipId: 'clip-12345678', state: 'done', deferredForWorkout: false, pct: 100,
      result: { clip: SQUAT.clip, analytics: badAnalytics, load: SQUAT.load, urls: {} },
    }));
    await expect(client.getBuddyJob('buddy-123456789012', 'tok', 'clip-12345678')).rejects.toMatchObject({ kind: 'schema' });
  });
});

// ---------------------------------------------------------------------------
// Overlay math + renderer
// ---------------------------------------------------------------------------

describe('rackclip/barPathOverlay — letterbox math, timing, rendering', () => {
  it('computes object-fit contain letterbox for the real 904x980 Rack Cam clip in a 360px phone player', () => {
    // `.pv` at 360px wide capped to 48dvh (~355px) on a 740px-tall phone.
    const r = computeVideoContentRect(360, 355, 904, 980, 'contain')!;
    expect(r.h).toBeCloseTo(355, 6);
    expect(r.w).toBeCloseTo((355 * 904) / 980, 6);
    expect(r.x).toBeCloseTo((360 - r.w) / 2, 6);
    expect(r.y).toBe(0);
    const p = mapNormToBox({ x: 0, y: 1 }, r);
    expect(p.x).toBeCloseTo(r.x, 6);
    expect(p.y).toBeCloseTo(355, 6);
  });

  it('handles pillarbox / cover crop / fill / none / scale-down and object-position', () => {
    const compare = computeVideoContentRect(177, 133, 904, 980, 'contain')!; // 4:3 Compare pane
    expect(compare.y).toBe(0);
    expect(compare.x).toBeGreaterThan(0);
    const cover = computeVideoContentRect(360, 200, 1920, 1080, 'cover')!;
    expect(cover.w).toBeCloseTo(360, 6);
    expect(cover.y).toBeLessThan(0); // cropped top/bottom
    expect(computeVideoContentRect(300, 100, 1920, 1080, 'fill')).toEqual({ x: 0, y: 0, w: 300, h: 100 });
    expect(computeVideoContentRect(2000, 2000, 1920, 1080, 'none')).toMatchObject({ w: 1920, h: 1080, x: 40, y: 460 });
    expect(computeVideoContentRect(2000, 2000, 1920, 1080, 'scale-down')).toMatchObject({ w: 1920, h: 1080 });
    const topLeft = computeVideoContentRect(360, 355, 904, 980, 'contain', parseObjectPosition('left top'))!;
    expect(topLeft.x).toBe(0);
    const px = computeVideoContentRect(360, 355, 904, 980, 'contain', parseObjectPosition('12px 50%'))!;
    expect(px.x).toBe(12);
    expect(computeVideoContentRect(0, 355, 904, 980)).toBeNull();
    expect(computeVideoContentRect(360, 355, 0, 0)).toBeNull(); // before loadedmetadata
  });

  it('parses computed object-position strings', () => {
    expect(parseObjectPosition('50% 50%')).toEqual({ x: { frac: 0.5 }, y: { frac: 0.5 } });
    expect(parseObjectPosition('bottom')).toEqual({ x: { frac: 0.5 }, y: { frac: 1 } });
    expect(parseObjectPosition('top right')).toEqual({ x: { frac: 1 }, y: { frac: 0 } });
    expect(parseObjectPosition('')).toEqual({ x: { frac: 0.5 }, y: { frac: 0.5 } });
    expect(parseObjectPosition('calc(10%)')).toEqual({ x: { frac: 0.5 }, y: { frac: 0.5 } });
  });

  it('plans idle / hold / empty / ready and drops invalid coordinates', () => {
    expect(planBarPathOverlay(null).status).toBe('idle');
    expect(planBarPathOverlay({ mode: 'hold', barPath: SQUAT.analytics.barPath }).status).toBe('hold');
    expect(planBarPathOverlay({ barPath: [] }).status).toBe('empty');
    expect(planBarPathOverlay({ barPath: [pt(0, 0.5, 0.5)] }).status).toBe('empty');
    const dirty = planBarPathOverlay({ barPath: [pt(0, 0.5, 0.5), pt(0.1, 1.5, 0.5), pt(0.2, 0.5, Number.POSITIVE_INFINITY), pt(0.3, 0.6, 0.6)] });
    expect(dirty.status).toBe('ready');
    expect(dirty.dropped).toBe(2);
    expect(dirty.points.length).toBe(2);
    const live = planBarPathOverlay({ barPath: DEADLIFT.analytics.barPath, reps: DEADLIFT.analytics.reps, clipDurSec: DEADLIFT.analytics.clipDurSec });
    expect(live).toMatchObject({ status: 'ready', dropped: 0, clipDurSec: 31.12 });
    expect(live.reps.length).toBe(6);
    expect(planBarPathOverlay({ barPath: SQUAT.analytics.barPath, reps: [rep({ startSec: 5, endSec: 4 })] }).reps).toEqual([]);
  });

  it('interpolates the playhead and breaks across tracking gaps', () => {
    const pts = [pt(0, 0.2, 0.2), pt(1, 0.4, 0.6), pt(3, 0.9, 0.9)];
    expect(lowerBoundByTime(pts, 0.5)).toBe(1);
    const mid = interpolateBarPathAt(pts, 0.5, 1.5)!;
    expect(mid.x).toBeCloseTo(0.3, 9);
    expect(mid.y).toBeCloseTo(0.4, 9);
    expect(interpolateBarPathAt(pts, 2, 0.5)).toBeNull(); // 2 s gap
    expect(interpolateBarPathAt(pts, 10, 0.5)).toBeNull();
    expect(interpolateBarPathAt([], 1)).toBeNull();
    expect(interpolateBarPathAt(pts, Number.NaN)).toBeNull();
  });

  it('derives down/up phase order from real RA reps (squat = down first, deadlift = up first)', () => {
    const sq = SQUAT.analytics.reps[0];
    const dl = DEADLIFT.analytics.reps[0];
    expect(repStartsWithDown(sq)).toBe(true);
    expect(repStartsWithDown(dl)).toBe(false);
    expect(repPhaseAt(sq, sq.startSec + 0.1)).toBe('down');
    expect(repPhaseAt(sq, sq.endSec - 0.05)).toBe('up');
    expect(repPhaseAt(dl, dl.startSec + 0.1)).toBe('up');
    expect(repPhaseAt(dl, dl.endSec + 1)).toBeNull();
    expect(findActiveRep(DEADLIFT.analytics.reps, DEADLIFT.analytics.reps[3].turnSec)).toBe(3);
    expect(findActiveRep(DEADLIFT.analytics.reps, 0.1)).toBe(-1);
  });

  it('flags a stale cached path when the playing file duration changed', () => {
    expect(isDurationMismatch(31.15, 31.12)).toBe(false);
    expect(isDurationMismatch(14.0, 31.12)).toBe(true);
    expect(isDurationMismatch(Number.NaN, 31.12)).toBe(false);
    expect(isDurationMismatch(14, null)).toBe(false);
  });

  const mockCtx = () => {
    const log: string[] = [];
    const ctx: BarPathCtx = {
      strokeStyle: '', fillStyle: '', lineWidth: 1, lineJoin: 'miter', lineCap: 'butt', font: '', textBaseline: 'alphabetic',
      setTransform: (a) => { log.push(`T${a}`); },
      clearRect: () => { log.push('clear'); },
      fillRect: () => { log.push('fillRect'); },
      beginPath: () => { log.push('begin'); },
      moveTo: () => { log.push('M'); },
      lineTo: () => { log.push('L'); },
      arc: () => { log.push('arc'); },
      stroke: () => { log.push(`stroke:${String(ctx.strokeStyle)}`); },
      fill: () => { log.push('fill'); },
      fillText: (t) => { log.push(`text:${t}`); },
      measureText: (t) => ({ width: t.length * 7 }),
    };
    return { ctx, log };
  };

  it('renders the real deadlift path with active-rep phase colors, dot and rep chip', () => {
    const { ctx, log } = mockCtx();
    const reps = DEADLIFT.analytics.reps;
    const rect = computeVideoContentRect(360, 355, 904, 980, 'contain')!;
    const t = reps[1].startSec + 0.2; // early in rep 2 → concentric (deadlift pulls first)
    const res = renderBarPathFrame(ctx, { cssW: 360, cssH: 355, dpr: 2, rect, points: DEADLIFT.analytics.barPath!, reps, time: t });
    expect(log[0]).toBe('T2');
    expect(log).toContain('clear');
    expect(res.activeRep).toBe(1);
    expect(res.phase).toBe('up');
    expect(res.label).toBe('R2/6 ↑');
    expect(res.dot).not.toBeNull();
    expect(res.dot!.x).toBeGreaterThanOrEqual(rect.x);
    expect(res.dot!.x).toBeLessThanOrEqual(rect.x + rect.w);
    expect(log).toContain('stroke:#22c55e');
    expect(log).toContain('text:R2/6 ↑');
  });

  it('renders nothing but a clear for empty paths and a trail between reps', () => {
    const { ctx, log } = mockCtx();
    const rect = { x: 0, y: 0, w: 100, h: 100 };
    const empty = renderBarPathFrame(ctx, { cssW: 100, cssH: 100, dpr: 1, rect, points: [], reps: [], time: 1 });
    expect(empty).toEqual({ segments: 0, dot: null, activeRep: -1, phase: null, label: null });
    expect(log.filter((l) => l.startsWith('stroke'))).toEqual([]);

    const between = mockCtx();
    const res = renderBarPathFrame(between.ctx, {
      cssW: 100, cssH: 100, dpr: 1, rect, points: SQUAT.analytics.barPath!, reps: SQUAT.analytics.reps, time: 3, opts: { showRepLabel: true },
    });
    expect(res.activeRep).toBe(-1);
    expect(res.label).toBeNull();
    expect(between.log).toContain('stroke:rgba(255, 255, 255, 0.9)');
  });
});

// ---------------------------------------------------------------------------
// Armory wiring — IndexedDB-compatible analytics merge / sync / backup
// ---------------------------------------------------------------------------

const baseAnalytics = (o: Partial<ClipAnalytics> = {}): ClipAnalytics => ({
  v: 1, method: 'bar_tracker:rack_barbell', mode: 'reps', detectedReps: 1, reps: [rep()], analyzedAtMs: 1000, ...o,
});
const vid = (o: Partial<VideoMeta> = {}): VideoMeta => ({
  id: 'v1', sessionId: 's1', exId: 'low-bar-squat', setId: 'set1', ms: 1, mime: 'video/mp4', bytes: 1, thumb: '',
  fileName: 'Low_Bar_Squat_193054_bf7072.mp4', lanUrl: '/clips/2026-12-31/Low_Bar_Squat_193054_bf7072.mp4', source: 'gymcam', ...o,
});

describe('Armory wiring — ClipAnalytics barPath seams', () => {
  it('RackAnalyticsSidecar stays assignable to ClipAnalytics (backward-compatible superset)', () => {
    const ra: RackAnalyticsSidecar = SQUAT.analytics;
    const asClip: ClipAnalytics = ra;
    expect(asClip.reps.length).toBe(1);
  });

  it('compacts RA for IndexedDB: strips disk-only keys and debug rep fields, keeps barPath + clipDurSec', () => {
    const c = compactRackAnalytics(SQUAT.analytics) as unknown as Record<string, unknown>;
    for (const k of ['clipMtimeNs', 'clipSize', 'clipFile', 'camera', 'exId', 'loggedReps', 'clipId', 'module']) expect(c).not.toHaveProperty(k);
    expect(c.schema).toBe('rackengine.analytics.v1');
    expect(c.poseBackend).toBe('yolo11n-pose');
    expect(c.clipDurSec).toBe(16);
    expect((c.barPath as unknown[]).length).toBe(192);
    expect(Object.keys((c.reps as Record<string, unknown>[])[0]).sort()).toEqual(['downSec', 'durSec', 'endSec', 'n', 'pauseSec', 'startSec', 'turnSec', 'upSec']);
    const hold = compactRackAnalytics(HOLD.analytics);
    expect(hold.barPath).toBeUndefined();
    const noPath = compactRackAnalytics({ ...clone(SQUAT.analytics), barPath: undefined });
    expect(noPath.barPath).toEqual([]); // analyzed, nothing found (negative cache)
  });

  it('merges fresh RA into existing analytics without discarding richer synced reps', () => {
    const existing = baseAnalytics({ reps: [rep(), rep({ n: 2, startSec: 5, turnSec: 6, endSec: 7 })], detectedReps: 2, analyzedAtMs: 500 });
    const merged = mergeRackAnalyticsIntoClip(existing, SQUAT.analytics, SQUAT.load);
    expect(merged.reps.length).toBe(2);
    expect(merged.analyzedAtMs).toBe(500); // next sync of the same sidecar will not clobber the cached path
    expect(merged.barPath?.length).toBe(192);
    expect(merged.clipDurSec).toBe(16);
    expect(merged.loadSidecar).toBeUndefined(); // `pending` RR never persisted
    const withRead = mergeRackAnalyticsIntoClip(existing, SQUAT.analytics, { ...clone(SQUAT.load!), status: 'ok', totalLb: 365 });
    expect(withRead.loadSidecar?.totalLb).toBe(365);
    const fromNothing = mergeRackAnalyticsIntoClip(undefined, DEADLIFT.analytics, null);
    expect(fromNothing.reps.length).toBe(6);
    expect(fromNothing.barPath?.length).toBe(374);
    const emptyReps = mergeRackAnalyticsIntoClip(baseAnalytics({ reps: [], detectedReps: 0, mode: 'none' }), DEADLIFT.analytics, null);
    expect(emptyReps.reps.length).toBe(6);
  });

  it('sync preserves a present barPath, never adds one when absent, and keeps a cached path on same-age sidecars', () => {
    const cached = vid({ analytics: mergeRackAnalyticsIntoClip(baseAnalytics(), SQUAT.analytics, null) });
    const sameAge = planAnalyticsAndLegacySync({
      payload: { analytics: { [cached.fileName!]: baseAnalytics() } },
      sessions: new Map(), videos: new Map([[cached.id, cached]]), resolveLanUrl: (r) => r,
    });
    expect(sameAge.updatedVideos).toEqual([]);

    const newer = planAnalyticsAndLegacySync({
      payload: { analytics: { [cached.fileName!]: baseAnalytics({ analyzedAtMs: 9999 }) } },
      sessions: new Map(), videos: new Map([[cached.id, cached]]), resolveLanUrl: (r) => r,
    });
    expect(newer.updatedVideos[0].analytics).not.toHaveProperty('barPath'); // re-analyzed file → path refetched on demand

    const withPath = baseAnalytics({ analyzedAtMs: 1000, barPath: [pt(0, 0.5, 0.5), pt(0.1, 9, 0.5), pt(0.2, 0.5, 0.6)] });
    const plain = vid({ analytics: baseAnalytics() });
    const opt = planAnalyticsAndLegacySync({
      payload: { analytics: { [plain.fileName!]: withPath } },
      sessions: new Map(), videos: new Map([[plain.id, plain]]), resolveLanUrl: (r) => r,
    });
    expect(opt.updatedVideos[0].analytics?.barPath?.map((p) => p.t)).toEqual([0, 0.2]); // sanitized on ingest

    expect(normalizeSyncedAnalytics(baseAnalytics())).not.toHaveProperty('barPath');
    expect(normalizeSyncedAnalytics(baseAnalytics({ mode: 'hold', barPath: [pt(0, 0.5, 0.5)] }))).not.toHaveProperty('barPath');
  });

  it('strips barPath from backup exports only', () => {
    const v = vid({ analytics: mergeRackAnalyticsIntoClip(baseAnalytics(), SQUAT.analytics, null) });
    const b = stripBarPathForBackup(v);
    expect(b.analytics).not.toHaveProperty('barPath');
    expect(b.analytics?.reps.length).toBe(1);
    expect(v.analytics?.barPath?.length).toBe(192);
    const plain = vid({ analytics: baseAnalytics() });
    expect(stripBarPathForBackup(plain)).toBe(plain);
  });
});

describe('rackclip isolation', () => {
  it('src/rackclip has zero Armory-only imports (Step 3 Buddy Web Beta can import it directly)', () => {
    const dir = path.join(__dirname, '..', 'src', 'rackclip');
    for (const f of fs.readdirSync(dir).filter((n) => n.endsWith('.ts'))) {
      const src = fs.readFileSync(path.join(dir, f), 'utf8');
      const imports = [...src.matchAll(/from\s+['"]([^'"]+)['"]/g)].map((m) => m[1]);
      for (const spec of imports) expect(spec, `${f} imports ${spec}`).toMatch(/^\.\/[a-zA-Z]+$/);
    }
  });
});
