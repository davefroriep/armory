import fs from 'node:fs';
import path from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { RackClipClient, RackClipError, rackClipMissingChunks, rackClipRetryAfterMs, type BuddyChunkAck, type BuddyFinalizeResult, type BuddyJobStatus } from '../src/rackclip';
import { BUDDY_FUNNEL_ORIGIN, normalizeOrigin, resolveApiOrigin, type LocationLike } from '../src/buddy/config';
import { CaptureController, ClipUpload, finalizeUploadedPrefix } from '../src/buddy/capture';
import { JobWatcher } from '../src/buddy/jobs';
import { BuddyRecorder, RECORDER_MIME_CANDIDATES, baseMime, classifyCameraError, openCameraStream, pickRecorderMime, type RecorderLike } from '../src/buddy/recorder';
import { BUDDY_STORAGE_PREFIX, BuddyStorage, MemoryKV, PENDING_KEY, PREFS_KEY, SESSION_EXPIRY_MARGIN_MS, SESSION_KEY, type StoredSession } from '../src/buddy/storage';
import { buildRepRows, describeClipStatus, summarizeAnalytics, summarizeReadyPill } from '../src/buddy/status';
import { ChunkUploadQueue, backoffDelayMs, isRetryableUploadError } from '../src/buddy/uploadQueue';

const SID = 'buddy-AAAAAAAAAAAAAAAA';
const CID = 'clip-0123456789abcdef';
const TOKEN = 'tok-secret';

const blob = (n: number, type = 'video/webm'): Blob => new Blob([new Uint8Array(n)], { type });
const flush = async (n = 8): Promise<void> => {
  for (let i = 0; i < n; i++) await Promise.resolve();
};
const ack = (index: number, bytes = 1): BuddyChunkAck => ({
  sessionId: SID, clipId: CID, index, bytes, sha256: 'x', duplicate: false, totalBytes: bytes, chunkCount: index + 1,
});
const job = (state: BuddyJobStatus['state'], extra: Partial<BuddyJobStatus> = {}): BuddyJobStatus => ({
  sessionId: SID, clipId: CID, state, deferredForWorkout: false, ...extra,
});
const finalizeRes = (): BuddyFinalizeResult => ({
  sessionId: SID, clipId: CID, alreadyFinalized: false, storageKey: `sessions/${SID}/${CID}/clip.mp4`,
  videoUrl: `/api/rackclip/buddy/files/sessions/${SID}/${CID}/clip.mp4`, job: job('queued', { queuePosition: 1 }),
});
const httpErr = (status: number, details?: Record<string, unknown>): RackClipError =>
  new RackClipError('http', `HTTP ${status}`, { status, ...(details ? { details } : {}) });

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

// ---------------------------------------------------------------------------
// 1. Strict isolation (non-negotiable)
// ---------------------------------------------------------------------------

describe('buddy isolation', () => {
  const dir = path.resolve(__dirname, '../src/buddy');
  const files = fs.readdirSync(dir).filter((n) => n.endsWith('.ts'));

  it('has the expected module set', () => {
    for (const f of ['main.ts', 'recorder.ts', 'storage.ts', 'capture.ts', 'uploadQueue.ts']) expect(files).toContain(f);
    expect(fs.existsSync(path.join(dir, 'styles.css'))).toBe(true);
  });

  it('imports ONLY ./* and ../rackclip — zero Armory modules', () => {
    const banned = /(^|\/)(lifts|ui|store|native|domain|wallboard|ble|intervals|workout|voice|remote)(\/|$)/;
    for (const f of files) {
      const src = fs.readFileSync(path.join(dir, f), 'utf8');
      const specs = [...src.matchAll(/(?:import|export)\s[^'"]*?from\s*['"]([^'"]+)['"]|import\s*['"]([^'"]+)['"]|import\(\s*['"]([^'"]+)['"]\s*\)/g)]
        .map((m) => m[1] ?? m[2] ?? m[3]);
      if (f === 'main.ts') expect(specs.length, 'main.ts should import modules').toBeGreaterThan(3);
      for (const spec of specs) {
        const ok = (/^\.\/[\w.-]+$/.test(spec)) || spec === '../rackclip' || /^\.\.\/rackclip\/[\w.-]+$/.test(spec);
        expect(ok, `${f} imports forbidden module "${spec}"`).toBe(true);
        expect(banned.test(spec.replace(/^\.\.?\//, '')), `${f} -> ${spec}`).toBe(false);
      }
    }
  });

  it('never references Armory IndexedDB or armory.* localStorage keys', () => {
    for (const f of files) {
      const src = fs.readFileSync(path.join(dir, f), 'utf8');
      expect(src, `${f} mentions armory-fit`).not.toMatch(/armory-fit/i);
      expect(src, `${f} touches indexedDB`).not.toMatch(/indexedDB|IDBDatabase|idbPut|idbGet/);
      expect(src, `${f} uses an armory.* storage key`).not.toMatch(/['"`]armory\./i);
      expect(src, `${f} uses a non-buddy storage key`).not.toMatch(/localStorage\.(get|set|remove)Item\(\s*['"`](?!rackclip\.buddy\.)/);
    }
    for (const k of [SESSION_KEY, PENDING_KEY, PREFS_KEY]) expect(k.startsWith('rackclip.buddy.')).toBe(true);
    expect(BUDDY_STORAGE_PREFIX).toBe('rackclip.buddy.');
  });

  it('buddy/index.html boots only src/buddy/main.ts and the default build is untouched', () => {
    const html = fs.readFileSync(path.resolve(__dirname, '../buddy/index.html'), 'utf8');
    const scripts = [...html.matchAll(/<script[^>]*src="([^"]+)"/g)].map((m) => m[1]);
    expect(scripts).toEqual(['../src/buddy/main.ts']);
    const root = fs.readFileSync(path.resolve(__dirname, '../index.html'), 'utf8');
    expect(root).not.toMatch(/buddy/i);
    const cfg = fs.readFileSync(path.resolve(__dirname, '../vite.config.ts'), 'utf8');
    expect(cfg).toMatch(/mode === 'buddy'/);
    expect(cfg).toMatch(/dist-buddy/);
  });

  it('src/rackclip stays independent of src/buddy', () => {
    const rc = path.resolve(__dirname, '../src/rackclip');
    for (const f of fs.readdirSync(rc).filter((n) => n.endsWith('.ts'))) {
      expect(fs.readFileSync(path.join(rc, f), 'utf8')).not.toMatch(/from\s+['"]\.\.\/buddy/);
    }
  });
});

// ---------------------------------------------------------------------------
// 2. MediaRecorder MIME probe order + camera fallbacks
// ---------------------------------------------------------------------------

describe('pickRecorderMime', () => {
  it('locks the probe order mp4/avc1 > mp4 > webm/vp9 > webm/vp8 > webm', () => {
    expect([...RECORDER_MIME_CANDIDATES]).toEqual([
      'video/mp4;codecs=avc1', 'video/mp4', 'video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm',
    ]);
    const probed: string[] = [];
    const pick = pickRecorderMime((m) => { probed.push(m); return false; });
    expect(pick).toBe('');
    expect(probed).toEqual([...RECORDER_MIME_CANDIDATES]);
  });

  it('returns the first supported type for iOS Safari, Chrome 126+, and Chromium/Firefox', () => {
    const safari = new Set(['video/mp4', 'video/mp4;codecs=avc1']);
    expect(pickRecorderMime((m) => safari.has(m))).toBe('video/mp4;codecs=avc1');
    const chromium = new Set(['video/webm', 'video/webm;codecs=vp8', 'video/webm;codecs=vp9']);
    expect(pickRecorderMime((m) => chromium.has(m))).toBe('video/webm;codecs=vp9');
    expect(pickRecorderMime((m) => m === 'video/webm')).toBe('video/webm');
  });

  it('honours a container preference and survives a throwing probe', () => {
    const all = () => true;
    expect(pickRecorderMime(all, 'webm')).toBe('video/webm;codecs=vp9');
    expect(pickRecorderMime(all, 'mp4')).toBe('video/mp4;codecs=avc1');
    vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    expect(pickRecorderMime((m) => { if (m.includes('mp4')) throw new Error('boom'); return true; })).toBe('video/webm;codecs=vp9');
    expect(pickRecorderMime(undefined)).toBe('');
    expect(baseMime('video/webm;codecs=vp8,opus')).toBe('video/webm');
  });

  it('openCameraStream: insecure / unsupported / mic-denied fallback / camera denied', async () => {
    await expect(openCameraStream(undefined, false)).rejects.toMatchObject({ kind: 'insecure' });
    await expect(openCameraStream(undefined, true)).rejects.toMatchObject({ kind: 'unsupported' });
    const stream = { getAudioTracks: () => [], getTracks: () => [] } as unknown as MediaStream;
    const calls: MediaStreamConstraints[] = [];
    const micDenied = {
      getUserMedia: async (c: MediaStreamConstraints) => {
        calls.push(c);
        if (c.audio) throw Object.assign(new Error('denied'), { name: 'NotAllowedError' });
        return stream;
      },
    };
    const res = await openCameraStream(micDenied, true);
    expect(res.audio).toBe(false);
    expect(res.audioNote).toMatch(/without sound/);
    expect(calls[0]).toMatchObject({ audio: true, video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 30 } } });
    const camDenied = { getUserMedia: async () => { throw Object.assign(new Error('no'), { name: 'NotAllowedError' }); } };
    await expect(openCameraStream(camDenied, true)).rejects.toMatchObject({ kind: 'denied' });
    expect(classifyCameraError(Object.assign(new Error(), { name: 'NotReadableError' })).kind).toBe('busy');
  });
});

// ---------------------------------------------------------------------------
// 3. Ordered chunk upload queue with retry / back-off
// ---------------------------------------------------------------------------

describe('ChunkUploadQueue', () => {
  it('uploads strictly in order, one at a time, and releases blobs after ACK', async () => {
    const order: number[] = [];
    let inFlight = 0;
    let maxInFlight = 0;
    const q = new ChunkUploadQueue({
      upload: async (i) => {
        inFlight++;
        maxInFlight = Math.max(maxInFlight, inFlight);
        await new Promise((r) => setTimeout(r, i === 0 ? 15 : 1)); // chunk 0 slowest
        order.push(i);
        inFlight--;
        return ack(i);
      },
    });
    q.push(blob(100));
    q.push(blob(200));
    expect(q.push(blob(0))).toBe(-1); // empty slice ignored, no index consumed
    q.push(blob(300));
    q.seal();
    const snap = await q.whenDrained();
    expect(order).toEqual([0, 1, 2]);
    expect(maxInFlight).toBe(1);
    expect(snap).toMatchObject({ pushed: 3, acked: 3, pendingCount: 0, pendingBytes: 0, uploadedBytes: 600, state: 'idle' });
  });

  it('retries transient errors with exponential back-off and never skips a chunk', async () => {
    const delays: number[] = [];
    let fails = 3;
    const seen: number[] = [];
    const q = new ChunkUploadQueue({
      baseDelayMs: 500,
      maxDelayMs: 8000,
      sleep: async (ms) => { delays.push(ms); },
      upload: async (i) => {
        seen.push(i);
        if (i === 1 && fails-- > 0) throw new RackClipError('network', 'offline');
        return ack(i);
      },
    });
    q.push(blob(1)); q.push(blob(1)); q.push(blob(1)); q.seal();
    await q.whenDrained();
    expect(seen).toEqual([0, 1, 1, 1, 1, 2]);
    expect(delays).toEqual([500, 1000, 2000]);
    expect(backoffDelayMs(10)).toBe(8000);
  });

  it('honours 429 retryAfterSec and enters the slow stalled cadence after maxAttempts', async () => {
    const delays: number[] = [];
    const states: string[] = [];
    let n = 0;
    const q = new ChunkUploadQueue({
      maxAttempts: 3,
      stalledRetryMs: 15000,
      sleep: async (ms) => { delays.push(ms); },
      onChange: (s) => states.push(s.state),
      upload: async (i) => {
        n++;
        if (n === 1) throw httpErr(429, { retryAfterSec: 5 });
        if (n <= 3) throw new RackClipError('timeout', 'slow');
        return ack(i);
      },
    });
    q.push(blob(1)); q.seal();
    await q.whenDrained();
    expect(delays).toEqual([5000, 1000, 15000]);
    expect(states).toContain('stalled');
  });

  it('fails permanently on 403/410 and rejects whenDrained (no endless spinner)', async () => {
    const q = new ChunkUploadQueue({ upload: async () => { throw httpErr(410); }, sleep: async () => undefined });
    q.push(blob(1)); q.seal();
    await expect(q.whenDrained()).rejects.toMatchObject({ status: 410 });
    expect(q.snapshot().state).toBe('failed');
    expect(isRetryableUploadError(httpErr(503))).toBe(true);
    expect(isRetryableUploadError(httpErr(413))).toBe(false);
  });

  it('resume() cuts a stalled wait short; abort() rejects waiters and drops blobs', async () => {
    let online = false;
    let sleeping: (() => void) | null = null;
    const q = new ChunkUploadQueue({
      maxAttempts: 1,
      sleep: (_ms, signal) => new Promise<void>((r) => { sleeping = r; signal.addEventListener('abort', () => r(), { once: true }); }),
      upload: async (i) => { if (!online) throw new RackClipError('network', 'offline'); return ack(i); },
    });
    q.push(blob(5)); q.seal();
    const drained = q.whenDrained();
    await flush();
    expect(q.snapshot().state).toBe('stalled');
    expect(sleeping).not.toBeNull();
    online = true;
    q.resume();
    await expect(drained).resolves.toMatchObject({ acked: 1 });

    const q2 = new ChunkUploadQueue({ upload: () => new Promise(() => undefined) });
    q2.push(blob(5));
    const w = q2.whenDrained();
    q2.abort();
    await expect(w).rejects.toThrow(/cancelled/i);
    expect(q2.snapshot()).toMatchObject({ state: 'aborted', pendingBytes: 0 });
  });
});

// ---------------------------------------------------------------------------
// 4. Capture controller: busy guard, visibility stop + finalize, recovery
// ---------------------------------------------------------------------------

class FakeRecorder implements RecorderLike {
  state: RecorderLike['state'] = 'inactive';
  readonly mimeType: string;
  ondataavailable: RecorderLike['ondataavailable'] = null;
  onstop: RecorderLike['onstop'] = null;
  onerror: RecorderLike['onerror'] = null;
  timeslice = 0;
  static last: FakeRecorder | null = null;
  constructor(readonly opts: MediaRecorderOptions) {
    this.mimeType = opts.mimeType ?? 'video/webm';
    FakeRecorder.last = this;
  }
  start(ts?: number): void { this.state = 'recording'; this.timeslice = ts ?? 0; }
  emit(n: number): void { this.ondataavailable?.({ data: blob(n, this.mimeType) }); }
  stop(): void {
    this.state = 'inactive';
    setTimeout(() => { this.emit(7); this.onstop?.(); }, 0); // final slice precedes `stop`
  }
}

function makeClient() {
  let clipSeq = 0;
  return {
    createBuddyClip: vi.fn(async () => ({
      sessionId: SID, clipId: `clip-fakeclip${String(++clipSeq).padStart(4, '0')}`, chunkUrl: 'x', finalizeUrl: '', jobUrl: '',
      maxChunkBytes: 8 << 20, maxClipBytes: 120 << 20, maxChunksPerClip: 300,
    })),
    uploadBuddyChunk: vi.fn(async (_s: string, _t: string, _c: string, i: number, _data?: Blob) => ack(i)),
    finalizeBuddyClip: vi.fn(async (_s: string, _t: string, _c: string, _req?: Record<string, unknown>) => finalizeRes()),
    deleteBuddyClip: vi.fn(async () => ({ sessionId: SID, clipId: CID, deleted: { 'clip.mp4': false, 'clip.json': false, 'analytics.json': false, 'load.json': false, chunks: 0 } })),
  };
}

function makeCapture(client = makeClient(), storage: BuddyStorage | null = null) {
  let t = 1_000_000;
  const clock = { advance: (ms: number) => { t += ms; } };
  const notices: string[] = [];
  const ctl = new CaptureController({
    client: client as never,
    getSession: async () => ({ sessionId: SID, token: TOKEN }),
    storage,
    recorderFactory: (_s, o) => new FakeRecorder(o),
    now: () => t,
    onNotice: (m) => notices.push(m),
    queueOptions: { sleep: async () => undefined },
    clipWait: async () => undefined,
  });
  return { ctl, client, clock, notices };
}

const stream = {} as MediaStream;

describe('CaptureController', () => {
  it('records with 1500 ms timeslice / 4.5 Mbps and finalizes once with the exact chunk count', async () => {
    const { ctl, client, clock } = makeCapture();
    const clip = await ctl.start(stream, { mime: 'video/webm;codecs=vp9', tags: { exName: 'Squat' } });
    expect(clip).not.toBeNull();
    expect(FakeRecorder.last?.timeslice).toBe(1500);
    expect(FakeRecorder.last?.opts).toMatchObject({ mimeType: 'video/webm;codecs=vp9', videoBitsPerSecond: 4_500_000 });
    FakeRecorder.last!.emit(100);
    FakeRecorder.last!.emit(100);
    clock.advance(4000);
    await ctl.stop('user');
    await clip!.complete();
    expect(client.finalizeBuddyClip).toHaveBeenCalledTimes(1);
    expect(client.finalizeBuddyClip.mock.calls[0][3]).toMatchObject({ totalChunks: 3, mime: 'video/webm', exName: 'Squat' });
    expect(clip!.phase).toBe('finalized');
    expect(ctl.state).toBe('idle');
  });

  it('double-tap spam creates exactly one clip and one finalize', async () => {
    const { ctl, client, clock } = makeCapture();
    const opts = { mime: 'video/webm', tags: {} };
    const taps = [ctl.toggle(stream, opts), ctl.toggle(stream, opts), ctl.toggle(stream, opts)];
    await Promise.all(taps);
    expect(client.createBuddyClip).toHaveBeenCalledTimes(1);
    expect(ctl.state).toBe('recording');
    FakeRecorder.last!.emit(50);
    clock.advance(100); // inside the 350 ms debounce window -> ignored
    expect(await ctl.toggle(stream, opts)).toBeNull();
    expect(ctl.state).toBe('recording');
    clock.advance(3000);
    const stopped = [ctl.toggle(stream, opts), ctl.toggle(stream, opts), ctl.stop('user')];
    const [clip] = await Promise.all(stopped);
    await clip!.complete();
    await clip!.complete();
    expect(client.createBuddyClip).toHaveBeenCalledTimes(1);
    expect(client.finalizeBuddyClip).toHaveBeenCalledTimes(1);
  });

  it('visibilitychange -> hidden mid-recording safely stops, flushes the final slice, and finalizes', async () => {
    const { ctl, client, clock } = makeCapture();
    const clip = await ctl.start(stream, { mime: 'video/mp4;codecs=avc1', tags: {} });
    FakeRecorder.last!.emit(64);
    clock.advance(2500);
    ctl.handleVisibility(true);
    await vi.waitFor(() => expect(client.finalizeBuddyClip).toHaveBeenCalledTimes(1));
    expect(client.finalizeBuddyClip.mock.calls[0][3]).toMatchObject({ totalChunks: 2, mime: 'video/mp4' });
    expect(clip!.durationSec).toBeCloseTo(2.5, 1);
    expect(ctl.state).toBe('idle');
    ctl.handleVisibility(true); // no-op when idle
    expect(client.finalizeBuddyClip).toHaveBeenCalledTimes(1);
  });

  it('discards clips shorter than 1 s instead of finalizing garbage', async () => {
    const { ctl, client, clock, notices } = makeCapture();
    await ctl.start(stream, { mime: 'video/webm', tags: {} });
    clock.advance(400);
    const clip = await ctl.stop('user');
    await vi.waitFor(() => expect(client.deleteBuddyClip).toHaveBeenCalledTimes(1));
    expect(client.finalizeBuddyClip).not.toHaveBeenCalled();
    expect(clip!.phase).toBe('discarded');
    expect(notices.join(' ')).toMatch(/shorter than 1 second/);
  });

  it('hidden while the clip is still being created cancels cleanly (no orphan clip)', async () => {
    const client = makeClient();
    let release!: () => void;
    client.createBuddyClip.mockImplementationOnce(() => new Promise((r) => {
      release = () => r({ sessionId: SID, clipId: CID, chunkUrl: 'x', finalizeUrl: '', jobUrl: '', maxChunkBytes: 1, maxClipBytes: 1, maxChunksPerClip: 300 });
    }));
    const { ctl } = makeCapture(client);
    const p = ctl.start(stream, { mime: 'video/webm', tags: {} });
    await flush();
    ctl.handleVisibility(true);
    release();
    expect(await p).toBeNull();
    expect(client.deleteBuddyClip).toHaveBeenCalledWith(SID, TOKEN, CID);
    expect(ctl.state).toBe('idle');
  });

  it('auto-stops at the recording cap', async () => {
    const client = makeClient();
    let t = 0;
    const ctl = new CaptureController({
      client: client as never, getSession: async () => ({ sessionId: SID, token: TOKEN }),
      recorderFactory: (_s, o) => new FakeRecorder(o), now: () => t, maxRecordingSec: 10,
      queueOptions: { sleep: async () => undefined }, clipWait: async () => undefined,
    });
    await ctl.start(stream, { mime: 'video/webm', tags: {} });
    t += 11_000;
    FakeRecorder.last!.emit(10); // onChunk triggers the limit check
    await vi.waitFor(() => expect(ctl.state).toBe('idle'));
    await vi.waitFor(() => expect(client.finalizeBuddyClip).toHaveBeenCalledTimes(1));
  });
});

describe('ClipUpload finalize recovery', () => {
  const mk = (client: ReturnType<typeof makeClient>, storage: BuddyStorage | null = null) => new ClipUpload({
    client: client as never, creds: { sessionId: SID, token: TOKEN }, clipId: CID, mime: 'video/webm', tags: {},
    startedAtMs: 1, storage, queueOptions: { sleep: async () => undefined }, wait: async () => undefined,
  });

  it('server-side missing chunk already released -> saves the intact prefix with truncate + honest note', async () => {
    const client = makeClient();
    client.finalizeBuddyClip
      .mockRejectedValueOnce(httpErr(400, { missingChunks: [2], unexpectedChunks: [], expectedChunks: 4 }))
      .mockResolvedValueOnce(finalizeRes());
    const c = mk(client);
    for (let i = 0; i < 4; i++) c.addChunk(blob(10));
    c.markStopped(6);
    await c.complete();
    expect(client.finalizeBuddyClip.mock.calls[1][3]).toMatchObject({ totalChunks: 2, truncate: true });
    expect(c.phase).toBe('finalized');
    expect(c.note).toMatch(/first 2 parts/);
  });

  it('retries 409 (already finalizing) and network errors, then succeeds exactly once', async () => {
    const client = makeClient();
    client.finalizeBuddyClip
      .mockRejectedValueOnce(httpErr(409))
      .mockRejectedValueOnce(new RackClipError('network', 'offline'))
      .mockResolvedValueOnce(finalizeRes());
    const c = mk(client);
    c.addChunk(blob(10));
    c.markStopped(3);
    const [a, b] = await Promise.all([c.complete(), c.complete()]);
    expect(a).toBe(b);
    expect(client.finalizeBuddyClip).toHaveBeenCalledTimes(3);
    expect(c.phase).toBe('finalized');
  });

  it('permanent failure surfaces error and retryFinalize() recovers', async () => {
    const client = makeClient();
    client.finalizeBuddyClip.mockRejectedValueOnce(httpErr(422)).mockResolvedValueOnce(finalizeRes());
    const storage = new BuddyStorage(new MemoryKV());
    const c = mk(client, storage);
    c.addChunk(blob(10));
    c.markStopped(3);
    expect(await c.complete()).toBeNull();
    expect(c.phase).toBe('error');
    expect(storage.listPending(SID)).toHaveLength(1);
    await c.retryFinalize();
    expect(c.phase).toBe('finalized');
    expect(storage.listPending(SID)).toHaveLength(0);
  });

  it('finalizeUploadedPrefix (reload recovery) walks back to the contiguous prefix', async () => {
    const client = makeClient();
    client.finalizeBuddyClip
      .mockRejectedValueOnce(httpErr(400, { missingChunks: [3, 5] }))
      .mockResolvedValueOnce(finalizeRes());
    const out = await finalizeUploadedPrefix(client as never, { sessionId: SID, token: TOKEN }, CID, 6, { mime: 'video/webm' }, async () => undefined);
    expect(out?.totalChunks).toBe(3);
    expect(client.finalizeBuddyClip.mock.calls[1][3]).toMatchObject({ totalChunks: 3, truncate: true });
    expect(await finalizeUploadedPrefix(client as never, { sessionId: SID, token: TOKEN }, CID, 0, {})).toBeNull();
  });
});

describe('review hardening (P0/P1 regressions)', () => {
  const mk = (client: ReturnType<typeof makeClient>, over: Record<string, unknown> = {}) => new ClipUpload({
    client: client as never, creds: { sessionId: SID, token: TOKEN }, clipId: CID, mime: 'video/webm', tags: {},
    startedAtMs: 1, queueOptions: { sleep: async () => undefined }, wait: async () => undefined, ...over,
  });

  it('splits an oversized recorder blob so one slice can never 413 the whole clip', async () => {
    const client = makeClient();
    const c = mk(client, { maxChunkBytes: 100 });
    c.addChunk(blob(250));
    c.markStopped(3);
    await c.complete();
    const sizes = client.uploadBuddyChunk.mock.calls.map((call) => (call[4] as Blob).size);
    expect(sizes).toEqual([90, 90, 70]);
    expect(client.finalizeBuddyClip.mock.calls[0][3]).toMatchObject({ totalChunks: 3 });
  });

  it('409 "still transcoding" does not burn the network retry budget (bounded by time instead)', async () => {
    const client = makeClient();
    for (let i = 0; i < 12; i++) client.finalizeBuddyClip.mockRejectedValueOnce(httpErr(409));
    client.finalizeBuddyClip.mockResolvedValueOnce(finalizeRes());
    const c = mk(client, { finalizeAttempts: 2 });
    c.addChunk(blob(10));
    c.markStopped(3);
    await c.complete();
    expect(c.phase).toBe('finalized');
    expect(client.finalizeBuddyClip).toHaveBeenCalledTimes(13);
    let t = 0;
    const client2 = makeClient();
    client2.finalizeBuddyClip.mockRejectedValue(httpErr(409));
    const c2 = mk(client2, { finalize409BudgetMs: 5_000, now: () => t, wait: async (ms: number) => { t += ms; } });
    c2.addChunk(blob(10));
    c2.markStopped(3);
    await c2.complete();
    expect(c2.phase).toBe('error');
  });

  it('caps an hour-long 429 finalize back-off with an honest error instead of a frozen badge', async () => {
    const client = makeClient();
    client.finalizeBuddyClip.mockRejectedValueOnce(httpErr(429, { retryAfterSec: 1800 }));
    const c = mk(client);
    c.addChunk(blob(10));
    c.markStopped(3);
    await c.complete();
    expect(c.phase).toBe('error');
    expect(String((c.error as Error).message)).toMatch(/busy.*30 min/);
  });

  it('Retry after a permanent queue failure saves the acknowledged prefix with truncate', async () => {
    const client = makeClient();
    client.uploadBuddyChunk.mockImplementation(async (_s: string, _t: string, _c: string, i: number) => {
      if (i === 2) throw httpErr(413);
      return ack(i);
    });
    const c = mk(client);
    for (let i = 0; i < 4; i++) c.addChunk(blob(10));
    c.markStopped(6);
    expect(await c.complete()).toBeNull();
    expect(c.phase).toBe('error');
    expect(c.queue.isTerminal).toBe(true);
    await c.retryFinalize();
    expect(c.phase).toBe('finalized');
    expect(client.finalizeBuddyClip.mock.calls[0][3]).toMatchObject({ totalChunks: 2, truncate: true });
  });

  it('a start cancelled by backgrounding never resumes on a later start (generation guard)', async () => {
    const client = makeClient();
    const pending: Array<(v: unknown) => void> = [];
    client.createBuddyClip.mockImplementation(() => new Promise((r) => pending.push(r as (v: unknown) => void)));
    const { ctl, clock } = makeCapture(client);
    const first = ctl.start(stream, { mime: 'video/webm', tags: {} });
    await flush();
    await ctl.handleVisibility(true); // cancels the in-flight start
    clock.advance(1000);
    const second = ctl.start(stream, { mime: 'video/webm', tags: {} });
    await flush();
    const mkClip = (id: string) => ({ sessionId: SID, clipId: id, chunkUrl: 'x', finalizeUrl: '', jobUrl: '', maxChunkBytes: 1 << 20, maxClipBytes: 1 << 30, maxChunksPerClip: 300 });
    pending[0](mkClip('clip-first000000000'));
    expect(await first).toBeNull();
    expect(client.deleteBuddyClip).toHaveBeenCalledWith(SID, TOKEN, 'clip-first000000000');
    pending[1](mkClip('clip-second00000000'));
    const clip = await second;
    expect(clip?.clipId).toBe('clip-second00000000');
    expect(ctl.state).toBe('recording');
    expect(client.deleteBuddyClip).toHaveBeenCalledTimes(1);
  });

  it('refuses to record on a dead (ended) camera stream', async () => {
    const { ctl, client } = makeCapture();
    const dead = { getVideoTracks: () => [{ readyState: 'ended' }] } as unknown as MediaStream;
    await expect(ctl.start(dead, { mime: 'video/webm', tags: {} })).rejects.toThrow(/camera is off/i);
    expect(client.createBuddyClip).not.toHaveBeenCalled();
    expect(ctl.state).toBe('idle');
  });

  it('JobWatcher gives up after max409 not-ready replies and fires onStuck', async () => {
    const stuck = vi.fn();
    const w = new JobWatcher({ fetchJob: async () => { throw httpErr(409); }, onUpdate: () => undefined, onStuck: stuck, max409: 3, sleep: async () => undefined });
    w.start();
    await vi.waitFor(() => expect(stuck).toHaveBeenCalledTimes(1));
  });
});

describe('BuddyRecorder', () => {
  it('stop() is idempotent and resolves even if the browser never fires stop', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    const chunks: Blob[] = [];
    const silent: RecorderLike = {
      state: 'inactive', mimeType: 'video/webm', ondataavailable: null, onstop: null, onerror: null,
      start() { (this as { state: string }).state = 'recording'; }, stop() { /* never fires */ },
    };
    const r = new BuddyRecorder(stream, { mime: 'video/webm', videoBitsPerSecond: 1, timesliceMs: 1500, factory: () => silent, onChunk: (b) => chunks.push(b), stopTimeoutMs: 20 });
    r.start();
    const a = r.stop();
    expect(r.stop()).toBe(a);
    await a;
  });
});

// ---------------------------------------------------------------------------
// 5. Session restore / expiry + storage hygiene
// ---------------------------------------------------------------------------

describe('BuddyStorage', () => {
  const ORIGIN = 'https://optiplex.tail985e99.ts.net:8443';
  const sess = (over: Partial<StoredSession> = {}): StoredSession => ({
    sessionId: SID, token: TOKEN, createdAtMs: 1, expiresAtMs: Date.now() + 7 * 86_400_000, label: 'Mike', apiOrigin: ORIGIN, ...over,
  });

  it('restores a live session, rejects expired / other-origin / corrupt ones', () => {
    const kv = new MemoryKV();
    const st = new BuddyStorage(kv);
    expect(st.loadSession(ORIGIN).reason).toBe('none');
    st.saveSession(sess());
    expect(st.loadSession(ORIGIN)).toMatchObject({ reason: 'ok', session: { sessionId: SID, token: TOKEN } });
    expect(st.loadSession('http://192.168.1.152:8766').reason).toBe('origin');
    st.saveSession(sess({ expiresAtMs: Date.now() + SESSION_EXPIRY_MARGIN_MS - 1000 }));
    expect(st.loadSession(ORIGIN).reason).toBe('expired');
    expect(kv.getItem(SESSION_KEY)).toBeNull();
    kv.setItem(SESSION_KEY, '{not json');
    vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    expect(st.loadSession(ORIGIN).reason).toBe('corrupt');
    kv.setItem(SESSION_KEY, JSON.stringify({ ...sess(), sessionId: '../../etc' }));
    expect(st.loadSession(ORIGIN).reason).toBe('corrupt');
  });

  it('tracks pending uploads per session and clears them with the session', () => {
    const st = new BuddyStorage(new MemoryKV());
    st.saveSession(sess());
    const base = { sessionId: SID, clipId: CID, mime: 'video/webm', recordedChunks: 3, ackedChunks: 2, stopped: false, durationSec: 0, startedAtMs: 1, updatedAtMs: Date.now() };
    st.upsertPending(base);
    st.upsertPending({ ...base, ackedChunks: 3 });
    st.upsertPending({ ...base, sessionId: 'buddy-BBBBBBBBBBBBBBBB', clipId: 'clip-ffffffffffff0000' });
    expect(st.listPending(SID)).toEqual([expect.objectContaining({ ackedChunks: 3 })]);
    st.clearSession();
    expect(st.listPending(SID)).toEqual([]);
    expect(st.listPending()).toHaveLength(1);
  });

  it('only ever writes rackclip.buddy.* keys', () => {
    const written: string[] = [];
    const kv = new MemoryKV();
    const spy = { getItem: (k: string) => kv.getItem(k), setItem: (k: string, v: string) => { written.push(k); kv.setItem(k, v); }, removeItem: (k: string) => { written.push(k); kv.removeItem(k); } };
    const st = new BuddyStorage(spy);
    st.saveSession(sess());
    st.savePrefs({ pathOn: false, speed: 0.5 });
    st.upsertPending({ sessionId: SID, clipId: CID, mime: '', recordedChunks: 1, ackedChunks: 1, stopped: true, durationSec: 2, startedAtMs: 1, updatedAtMs: Date.now() });
    st.clearSession();
    expect(written.length).toBeGreaterThan(0);
    expect(written.every((k) => k.startsWith('rackclip.buddy.'))).toBe(true);
    expect(st.loadPrefs()).toMatchObject({ pathOn: false, speed: 0.5, format: 'auto' });
  });
});

describe('resolveApiOrigin', () => {
  const loc = (href: string): LocationLike => {
    const u = new URL(href);
    return { origin: u.origin, protocol: u.protocol, hostname: u.hostname, port: u.port, pathname: u.pathname };
  };
  it('same-origin on :8443 / :8766 / app path, Funnel fallback on static hosts, override wins', () => {
    expect(resolveApiOrigin(loc('https://optiplex.tail985e99.ts.net:8443/api/rackclip/buddy/app/'), '', false)).toBe('https://optiplex.tail985e99.ts.net:8443');
    expect(resolveApiOrigin(loc('http://192.168.1.152:8766/api/rackclip/buddy/app/'), '', false)).toBe('http://192.168.1.152:8766');
    expect(resolveApiOrigin(loc('https://davefroriep.github.io/rackclip/'), '', false)).toBe(BUDDY_FUNNEL_ORIGIN);
    expect(resolveApiOrigin(loc('http://localhost:5173/buddy/'), '', true)).toBe('http://localhost:5173');
    expect(resolveApiOrigin(loc('https://davefroriep.github.io/x/'), '192.168.1.152:8766', false)).toBe('https://192.168.1.152:8766');
    expect(normalizeOrigin('javascript:alert(1)')).toBeNull();
    expect(normalizeOrigin('http://192.168.1.152:8766/some/path')).toBe('http://192.168.1.152:8766');
  });
});

// ---------------------------------------------------------------------------
// 6. Honest status badges, rep rows, job watcher
// ---------------------------------------------------------------------------

describe('describeClipStatus', () => {
  const q = { state: 'uploading' as const, pushed: 4, acked: 3, pendingCount: 1, pendingBytes: 10, uploadedBytes: 3 * 1024 * 1024, attempt: 0, nextRetryAtMs: null, lastError: null, sealed: true };
  it('maps every pipeline stage to the agreed labels', () => {
    expect(describeClipStatus({ local: { phase: 'uploading', queue: q } })).toMatchObject({ label: 'Uploading', detail: '3/4 parts · 3.0 MB' });
    expect(describeClipStatus({ local: { phase: 'finalizing', queue: q } }).label).toBe('Transcoding');
    expect(describeClipStatus({ job: job('queued', { queuePosition: 3 }) }).label).toBe('Queued (#3)');
    expect(describeClipStatus({ job: job('queued', { deferredForWorkout: true, queuePosition: 1 }) }).label).toBe('Waiting for basement cut (3–8 s)');
    expect(describeClipStatus({ job: job('running') }).label).toBe('Analyzing (~10–15 s)');
    expect(describeClipStatus({ job: job('done') })).toMatchObject({ label: 'Ready', tone: 'ok' });
    expect(describeClipStatus({ job: job('error', { error: 'ffmpeg exploded' }) })).toMatchObject({ label: 'Error', detail: 'ffmpeg exploded' });
    expect(describeClipStatus({ job: job('running'), pollIssue: 'offline' }).label).toBe('Reconnecting');
    expect(describeClipStatus({ serverStatus: 'uploading' }).label).toBe('Incomplete upload');
    const offline = describeClipStatus({ local: { phase: 'uploading', queue: { ...q, state: 'stalled', lastError: new RackClipError('network', 'x'), nextRetryAtMs: 15_000 } }, now: 5_000 });
    expect(offline.label).toBe('Offline — waiting');
    expect(offline.detail).toMatch(/Retry in 10s/);
  });

  it('builds tap-to-jump rep rows and a measured-only summary', () => {
    const a = {
      v: 1, method: 'x', mode: 'reps' as const, detectedReps: 2, analyzedAtMs: 1, avgDownSec: 1.2, avgUpSec: 0.9, slowdownPct: 18.4,
      reps: [
        { n: 1, startSec: 1, turnSec: 2.2, endSec: 3.1, durSec: 2.1, upSec: 0.9, downSec: 1.2, pauseSec: 0.3 },
        { n: 2, startSec: 3.5, turnSec: 4.6, endSec: 5.6, durSec: 2.1, upSec: 1.0, downSec: 1.1, pauseSec: 0 },
      ],
    };
    const rows = buildRepRows(a);
    expect(rows.map((r) => r.label)).toEqual(['R1', 'R2']);
    expect(rows[0]).toMatchObject({ startSec: 1, endSec: 3.1, text: '↓1.2 ↑0.9 ⏸0.3' });
    expect(summarizeAnalytics(a)).toBe('2 reps · avg ↓1.2 s · ↑0.9 s · slowdown +18%');
    expect(buildRepRows({ ...a, mode: 'hold' })).toEqual([]);
  });
});

describe('JobWatcher', () => {
  it('backs off visibly on network errors, then delivers done', async () => {
    const issues: Array<string | null> = [];
    const updates: string[] = [];
    const delays: number[] = [];
    const seq: Array<() => Promise<BuddyJobStatus>> = [
      async () => job('queued', { deferredForWorkout: true }),
      async () => { throw new RackClipError('network', 'x'); },
      async () => { throw new RackClipError('timeout', 'x'); },
      async () => { throw httpErr(409); },
      async () => job('running'),
      async () => job('done'),
    ];
    await new Promise<void>((resolve) => {
      const w = new JobWatcher({
        fetchJob: () => seq.shift()!(),
        onUpdate: (j) => { updates.push(j.state); if (j.state === 'done') resolve(); },
        onIssue: (m) => issues.push(m),
        intervalMs: 1000,
        sleep: async (ms) => { delays.push(ms); },
      });
      w.start();
    });
    expect(updates).toEqual(['queued', 'running', 'done']);
    expect(delays).toEqual([1500, 2000, 4000, 1500, 1000]);
    expect(issues[0]).toMatch(/reach/);
    expect(issues.at(-1)).toBeNull();
  });

  it('stops as gone on 404/410 and stop() ends polling', async () => {
    const gone = vi.fn();
    const w = new JobWatcher({ fetchJob: async () => { throw httpErr(404); }, onUpdate: () => undefined, onGone: gone, sleep: async () => undefined });
    w.start();
    await vi.waitFor(() => expect(gone).toHaveBeenCalledTimes(1));
    let calls = 0;
    const w2 = new JobWatcher({ fetchJob: async () => { calls++; return job('running'); }, onUpdate: () => undefined, sleep: (_ms, s) => new Promise((r) => s.addEventListener('abort', () => r(), { once: true })) });
    w2.start();
    await flush();
    w2.stop();
    await flush();
    expect(calls).toBe(1);
    expect(w2.active).toBe(false);
  });
});

// ---------------------------------------------------------------------------
// 7. Shared client: structured error details (missingChunks / retryAfterSec)
// ---------------------------------------------------------------------------

describe('RackClipClient buddy error details', () => {
  it('exposes missingChunks from a finalize 400 and retryAfterSec from 429', async () => {
    const replies = [
      { status: 400, body: { ok: false, error: 'Uploaded chunks are not contiguous', missingChunks: [4, 2, 2], unexpectedChunks: [], expectedChunks: 6 } },
      { status: 429, body: { ok: false, error: 'slow down', retryAfterSec: 7 } },
    ];
    const fetchImpl = (async () => {
      const r = replies.shift()!;
      return new Response(JSON.stringify(r.body), { status: r.status, headers: { 'Content-Type': 'application/json' } });
    }) as typeof fetch;
    const client = new RackClipClient({ baseUrl: 'http://192.168.1.152:8766', fetchImpl });
    const e1 = await client.finalizeBuddyClip(SID, TOKEN, CID, { totalChunks: 6, truncate: true }).catch((e) => e);
    expect(e1).toBeInstanceOf(RackClipError);
    expect(rackClipMissingChunks(e1)).toEqual([2, 4]);
    expect((e1 as RackClipError).details).toMatchObject({ expectedChunks: 6 });
    const e2 = await client.createBuddySession().catch((e) => e);
    expect(rackClipRetryAfterMs(e2)).toBe(7000);
    await expect(client.finalizeBuddyClip(SID, TOKEN, CID, { truncate: 'yes' as unknown as boolean })).rejects.toMatchObject({ kind: 'request' });
    await expect(client.finalizeBuddyClip(SID, TOKEN, CID, { autoTrim: 'yes' as unknown as boolean })).rejects.toMatchObject({ kind: 'request' });
  });
});

// ---------------------------------------------------------------------------
// 8. Step 3C: autoTrim preference & finalize wiring + compact ready pill
// ---------------------------------------------------------------------------

describe('Step 3C Buddy v2 prefs, autoTrim & pill summary', () => {
  it('defaults autoTrim=true, persists false, and sends autoTrim on /finalize', async () => {
    const st = new BuddyStorage(new MemoryKV());
    expect(st.loadPrefs().autoTrim).toBe(true);
    expect(st.savePrefs({ autoTrim: false }).autoTrim).toBe(false);
    expect(st.loadPrefs().autoTrim).toBe(false);

    const { ctl, client, clock } = makeCapture(makeClient(), st);
    const clip = await ctl.start(stream, {
      mime: 'video/webm',
      tags: {},
      autoTrim: false,
      getAutoTrim: () => st.loadPrefs().autoTrim,
    });
    FakeRecorder.last!.emit(100);
    clock.advance(3000);
    await ctl.stop('user');
    await clip!.complete();
    expect(client.finalizeBuddyClip).toHaveBeenCalledTimes(1);
    expect(client.finalizeBuddyClip.mock.calls[0][3]).toMatchObject({ autoTrim: false });

    // Toggle back ON for Set 2
    st.savePrefs({ autoTrim: true });
    clock.advance(1000);
    const clip2 = await ctl.start(stream, {
      mime: 'video/webm',
      tags: {},
      getAutoTrim: () => st.loadPrefs().autoTrim,
    });
    FakeRecorder.last!.emit(100);
    clock.advance(3000);
    await ctl.stop('user');
    await clip2!.complete();
    expect(client.finalizeBuddyClip.mock.calls[1][3]).toMatchObject({ autoTrim: true });
  });

  it('formats compact set-to-set ready pill summaries cleanly', () => {
    const reps = { v: 1, method: 'pose_v2:sh_y', mode: 'reps' as const, detectedReps: 3, analyzedAtMs: 1, reps: [] };
    expect(summarizeReadyPill('Air Squat', reps)).toBe('Air Squat · 3 reps ✓');
    expect(summarizeReadyPill('', reps)).toBe('3 reps ✓');
    expect(summarizeReadyPill('Plank', { ...reps, mode: 'hold', detectedReps: 0, workDurSec: 32.4 })).toBe('Plank · Hold · 32.4 s ✓');
    expect(summarizeReadyPill('Deadlift', { ...reps, detectedReps: 1 })).toBe('Deadlift · 1 rep ✓');
  });
});
