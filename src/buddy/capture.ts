// Recording -> progressive upload -> finalize pipeline (DOM-free so it is unit-testable).
//
// CaptureController owns the ONE live MediaRecorder and its busy guard (start/stop double-tap spam, tab
// backgrounding, page hide). Each stopped recording hands off to its own ClipUpload, which drains the ordered
// chunk queue and finalizes exactly once (missing-chunk re-upload, 409/429/network retries) in the background,
// so the buddy can start filming the next set immediately.

import {
  isRackClipError,
  rackClipMissingChunks,
  rackClipRetryAfterMs,
  type BuddyFinalizeResult,
  type RackClipClient,
} from '../rackclip';
import { MAX_RECORDING_SEC, MIN_ACTION_GAP_MS, MIN_CLIP_SEC, RECORDER_TIMESLICE_MS, RECORDER_VIDEO_BPS } from './config';
import { BuddyRecorder, baseMime, type RecorderFactory } from './recorder';
import type { BuddyStorage, ClipTags, PendingClip } from './storage';
import { ChunkUploadQueue, type UploadQueueOptions, type UploadQueueSnapshot } from './uploadQueue';

export interface SessionCreds { sessionId: string; token: string }

type BuddyClientLike = Pick<RackClipClient, 'createBuddyClip' | 'uploadBuddyChunk' | 'finalizeBuddyClip' | 'deleteBuddyClip'>;

/**
 * recording  — recorder running, chunks streaming up
 * uploading  — recorder stopped, draining remaining chunks
 * finalizing — POST /finalize in flight (server concatenates + NVENC transcodes)
 * finalized  — server accepted; hand off to job polling
 * discarded  — too short / deleted
 * error      — finalize/upload failed permanently (see `error`, `retryFinalize()`)
 */
export type ClipUploadPhase = 'recording' | 'uploading' | 'finalizing' | 'finalized' | 'discarded' | 'error';

const sleep = (ms: number): Promise<void> => new Promise((r) => setTimeout(r, Math.max(0, ms)));

export interface ClipUploadDeps {
  client: BuddyClientLike;
  creds: SessionCreds;
  clipId: string;
  mime: string;
  tags: ClipTags;
  autoTrim?: boolean;
  startedAtMs: number;
  storage?: BuddyStorage | null;
  onChange?: (clip: ClipUpload) => void;
  queueOptions?: Partial<Omit<UploadQueueOptions, 'upload' | 'onChange' | 'onAck'>>;
  /** Finalize network/timeout/5xx retry budget (default 6). 409 "still transcoding" has its own time budget. */
  finalizeAttempts?: number;
  /** How long to keep re-asking while the server reports 409 (another finalize is transcoding). Default 150 s. */
  finalize409BudgetMs?: number;
  /** Longest server-advised 429 wait we honour before surfacing an error (default 30 s). */
  max429WaitMs?: number;
  /** Server per-chunk cap: oversized recorder blobs are split so one slice never 413s the whole clip. */
  maxChunkBytes?: number;
  now?: () => number;
  /** Injectable delay for tests. */
  wait?: (ms: number) => Promise<void>;
}

export class ClipUpload {
  readonly clipId: string;
  readonly creds: SessionCreds;
  readonly startedAtMs: number;
  mime: string;
  tags: ClipTags;
  autoTrim: boolean;
  phase: ClipUploadPhase = 'recording';
  durationSec = 0;
  error: unknown = null;
  /** Honest note shown on the card (e.g. partial save after server-side chunk loss). */
  note: string | null = null;
  result: BuddyFinalizeResult | null = null;
  readonly queue: ChunkUploadQueue;
  queueSnap: UploadQueueSnapshot;
  private completePromise: Promise<BuddyFinalizeResult | null> | null = null;
  private stopped = false;
  private readonly wait: (ms: number) => Promise<void>;

  constructor(private readonly d: ClipUploadDeps) {
    this.clipId = d.clipId;
    this.creds = d.creds;
    this.mime = d.mime;
    this.tags = { ...d.tags };
    this.autoTrim = d.autoTrim ?? true;
    this.startedAtMs = d.startedAtMs;
    this.wait = d.wait ?? sleep;
    this.queue = new ChunkUploadQueue({
      ...(d.queueOptions ?? {}),
      upload: (index, blob, signal) =>
        d.client.uploadBuddyChunk(d.creds.sessionId, d.creds.token, d.clipId, index, blob, {
          signal,
          retries: 0, // the queue owns ordered retry/back-off
          ...(blob.type ? { contentType: blob.type } : {}),
        }),
      onChange: (snap) => {
        this.queueSnap = snap;
        this.changed();
      },
      onAck: () => this.persist(),
    });
    this.queueSnap = this.queue.snapshot();
    this.persist();
  }

  get uploadedBytes(): number { return this.queueSnap.uploadedBytes; }
  get totalBytes(): number { return this.queueSnap.uploadedBytes + this.queueSnap.pendingBytes; }

  addChunk(blob: Blob): number {
    if (this.stopped) {
      console.warn(`[buddy] late recorder slice (${blob.size} B) after stop — dropped`);
      return -1;
    }
    // The server just concatenates raw bytes, so an oversized slice (browser ignored timeslice/bitrate) can be split.
    const cap = this.d.maxChunkBytes ? Math.floor(this.d.maxChunkBytes * 0.9) : 0;
    let idx = -1;
    if (cap > 0 && blob.size > cap) {
      for (let off = 0; off < blob.size; off += cap) idx = this.queue.push(blob.slice(off, Math.min(blob.size, off + cap), blob.type));
    } else {
      idx = this.queue.push(blob);
    }
    if (idx >= 0) this.persist();
    return idx;
  }

  /** Recorder stopped: seal the queue and persist recovery metadata. */
  markStopped(durationSec: number): void {
    if (this.stopped) return;
    this.stopped = true;
    this.durationSec = durationSec;
    this.queue.seal();
    if (this.phase === 'recording') this.phase = 'uploading';
    this.persist();
    this.changed();
  }

  /** Drains + finalizes exactly once (concurrent callers share the same promise). */
  complete(): Promise<BuddyFinalizeResult | null> {
    if (!this.completePromise) {
      this.completePromise = this.runComplete().finally(() => {
        // allow an explicit retryFinalize() after a permanent error
        if (this.phase === 'error') this.completePromise = null;
      });
    }
    return this.completePromise;
  }

  /**
   * Manual retry after `error`. If the upload queue itself failed permanently (e.g. 413/403), the unsent tail is
   * unrecoverable, so save the contiguous part the server already acknowledged instead of retrying forever.
   */
  retryFinalize(): Promise<BuddyFinalizeResult | null> {
    if (this.phase !== 'error') return this.complete();
    this.error = null;
    this.changed();
    if (this.queue.isTerminal) {
      const acked = this.queue.acked;
      if (acked < 1) return Promise.resolve(this.fail(new Error('Nothing reached the server for this clip.')));
      this.note = `Saved the ${acked} part${acked === 1 ? '' : 's'} that uploaded before the error.`;
      this.completePromise = this.finalizeWithRecovery(acked, true).finally(() => {
        if (this.phase === 'error') this.completePromise = null;
      });
      return this.completePromise;
    }
    this.phase = 'uploading';
    this.queue.resume();
    return this.complete();
  }

  /** Server confirmed the clip was deleted: stop local work without another DELETE. */
  markDeleted(): void {
    this.queue.abort();
    this.phase = 'discarded';
    this.d.storage?.removePending(this.clipId);
    this.changed();
  }

  /** Aborts uploads and deletes the server clip (best effort, errors surfaced). */
  async discard(reason: string): Promise<void> {
    this.queue.abort();
    this.phase = 'discarded';
    this.note = reason;
    this.d.storage?.removePending(this.clipId);
    this.changed();
    try {
      await this.d.client.deleteBuddyClip(this.creds.sessionId, this.creds.token, this.clipId);
    } catch (err) {
      if (!(isRackClipError(err) && err.status === 404)) {
        console.warn('[buddy] discard: server delete failed', err);
        throw err;
      }
    }
  }

  private async runComplete(): Promise<BuddyFinalizeResult | null> {
    if (this.phase === 'finalized' && this.result) return this.result;
    if (this.phase === 'discarded') return null;
    try {
      await this.queue.whenDrained();
    } catch (err) {
      if (this.isDiscarded()) return null;
      return this.fail(err);
    }
    if (this.queue.pushed === 0) {
      await this.discard('Nothing was recorded — clip discarded.').catch(() => undefined);
      return null;
    }
    return this.finalizeWithRecovery(this.queue.pushed);
  }

  private async finalizeWithRecovery(totalChunks: number, truncateFirst = false): Promise<BuddyFinalizeResult | null> {
    const attempts = Math.max(1, this.d.finalizeAttempts ?? 6);
    const now = this.d.now ?? (() => Date.now());
    const busyDeadline = now() + (this.d.finalize409BudgetMs ?? 150_000);
    let total = totalChunks;
    let truncate = truncateFirst;
    let missingRetried = false;
    for (let attempt = 1; attempt <= attempts; attempt++) {
      if (this.phase === 'discarded') return null;
      this.phase = 'finalizing';
      this.changed();
      try {
        const res = await this.d.client.finalizeBuddyClip(this.creds.sessionId, this.creds.token, this.clipId, {
          totalChunks: total,
          autoTrim: this.autoTrim,
          ...(truncate ? { truncate: true } : {}),
          ...(this.mime ? { mime: baseMime(this.mime) } : {}),
          ...this.tags,
        });
        this.result = res;
        this.phase = 'finalized';
        this.d.storage?.removePending(this.clipId);
        this.changed();
        return res;
      } catch (err) {
        if (this.isDiscarded()) return null;
        const missing = rackClipMissingChunks(err);
        if (missing) {
          const held = missing.filter((i) => this.queue.holds(i));
          if (held.length && !missingRetried) {
            // Still queued locally: let the ordered queue re-send them, then finalize again.
            missingRetried = true;
            this.phase = 'uploading';
            this.changed();
            this.queue.resume();
            try {
              await this.queue.whenDrained();
            } catch (qErr) {
              return this.fail(qErr);
            }
            continue;
          }
          const prefix = missing[0];
          if (prefix >= 1 && prefix < total) {
            // The server lost a chunk we already released: save the intact head instead of losing the whole set.
            total = prefix;
            truncate = true;
            this.note = `Server was missing part ${prefix + 1} — saved the first ${prefix} part${prefix === 1 ? '' : 's'} of the clip.`;
            continue;
          }
          return this.fail(err);
        }
        if (isRackClipError(err) && err.kind === 'http' && err.status === 409 && now() < busyDeadline) {
          // Another finalize (Wi-Fi blip retry / reload recovery) is transcoding right now. Re-asking is safe: once it
          // lands the server answers `alreadyFinalized`. Doesn't consume the network retry budget.
          attempt -= 1;
          await this.wait(2_000);
          continue;
        }
        const hinted = rackClipRetryAfterMs(err);
        if (isRackClipError(err) && err.status === 429 && hinted !== null && hinted > (this.d.max429WaitMs ?? 30_000)) {
          return this.fail(new Error(`The server is busy — tap Retry in about ${Math.max(1, Math.ceil(hinted / 60_000))} min.`));
        }
        const transient = isRackClipError(err)
          && (err.kind === 'network' || err.kind === 'timeout' || (err.kind === 'http' && (err.status === 429 || (err.status ?? 0) >= 502)));
        if (transient && attempt < attempts) {
          await this.wait(hinted ?? Math.min(8_000, 1_000 * Math.pow(2, attempt - 1)));
          continue;
        }
        return this.fail(err);
      }
    }
    return this.fail(new Error('Finalize did not complete after several attempts'));
  }

  /** Re-reads `phase` after an await (TS control-flow narrowing can't see concurrent discard()). */
  private isDiscarded(): boolean {
    return this.phase === 'discarded';
  }

  private fail(err: unknown): null {
    this.error = err;
    this.phase = 'error';
    this.persist();
    this.changed();
    return null;
  }

  private persist(): void {
    const st = this.d.storage;
    if (!st || this.phase === 'finalized' || this.phase === 'discarded') return;
    const p: PendingClip = {
      sessionId: this.creds.sessionId,
      clipId: this.clipId,
      mime: this.mime,
      recordedChunks: this.queue.pushed,
      ackedChunks: this.queue.acked,
      stopped: this.stopped,
      durationSec: this.stopped ? this.durationSec : 0,
      startedAtMs: this.startedAtMs,
      updatedAtMs: Date.now(),
      autoTrim: this.autoTrim,
      ...(Object.keys(this.tags).length ? { tags: this.tags } : {}),
    };
    st.upsertPending(p);
  }

  private changed(): void {
    this.d.onChange?.(this);
  }
}

/**
 * Reload recovery: finalize whatever contiguous prefix of an interrupted clip reached the server
 * (the chunks left in the old tab's RAM are gone). Returns null when nothing usable was uploaded.
 */
export async function finalizeUploadedPrefix(
  client: Pick<RackClipClient, 'finalizeBuddyClip'>,
  creds: SessionCreds,
  clipId: string,
  serverChunkCount: number,
  req: { mime?: string; autoTrim?: boolean } & ClipTags,
  wait: (ms: number) => Promise<void> = sleep,
): Promise<{ result: BuddyFinalizeResult; totalChunks: number } | null> {
  let total = Math.floor(serverChunkCount);
  if (!Number.isFinite(total) || total < 1) return null;
  for (let attempt = 1; attempt <= 6; attempt++) {
    try {
      // `truncate` lets the server ignore any chunks stranded past a gap (they are cleaned up server-side).
      const result = await client.finalizeBuddyClip(creds.sessionId, creds.token, clipId, { totalChunks: total, truncate: true, ...req });
      return { result, totalChunks: total };
    } catch (err) {
      const missing = rackClipMissingChunks(err);
      if (missing) {
        const prefix = missing[0];
        if (prefix >= 1 && prefix < total) {
          total = prefix;
          continue;
        }
        return null;
      }
      if (isRackClipError(err) && err.kind === 'http' && err.status === 409) {
        await wait(1_500);
        continue;
      }
      throw err;
    }
  }
  throw new Error('Recovery finalize did not complete');
}

// ---------------------------------------------------------------------------
// CaptureController — single live recorder + busy guard
// ---------------------------------------------------------------------------

export type CaptureState = 'idle' | 'starting' | 'recording' | 'stopping';
export type StopReason = 'user' | 'background' | 'pagehide' | 'limit' | 'error';

export interface CaptureControllerDeps {
  client: BuddyClientLike;
  getSession: () => Promise<SessionCreds>;
  storage?: BuddyStorage | null;
  recorderFactory?: RecorderFactory;
  now?: () => number;
  timesliceMs?: number;
  videoBitsPerSecond?: number;
  maxRecordingSec?: number;
  /** Stop automatically before the server's per-clip byte/chunk caps are hit (read live — limits arrive with the session). */
  getLimits?: () => { maxClipBytes?: number; maxChunksPerClip?: number };
  minActionGapMs?: number;
  minClipSec?: number;
  onState?: (state: CaptureState, ctl: CaptureController) => void;
  onClip?: (clip: ClipUpload) => void;
  onClipChange?: (clip: ClipUpload) => void;
  onNotice?: (msg: string, tone: 'info' | 'warn' | 'error') => void;
  queueOptions?: ClipUploadDeps['queueOptions'];
  clipWait?: ClipUploadDeps['wait'];
}

export interface StartOptions {
  mime: string;
  tags: ClipTags;
  autoTrim?: boolean;
  getTags?: () => ClipTags;
  getAutoTrim?: () => boolean;
}

export class CaptureController {
  state: CaptureState = 'idle';
  current: ClipUpload | null = null;
  private recorder: BuddyRecorder | null = null;
  private lastActionAt = -Infinity;
  private startGen = 0;
  private limitTimer: ReturnType<typeof setInterval> | null = null;
  private getTags: (() => ClipTags) | null = null;
  private getAutoTrim: (() => boolean) | null = null;
  private readonly now: () => number;

  constructor(private readonly d: CaptureControllerDeps) {
    this.now = d.now ?? (() => Date.now());
  }

  get elapsedSec(): number {
    return this.recorder?.elapsedSec ?? 0;
  }

  get busy(): boolean {
    return this.state === 'starting' || this.state === 'stopping';
  }

  private isState(s: CaptureState): boolean {
    return this.state === s;
  }

  private setState(s: CaptureState): void {
    this.state = s;
    this.d.onState?.(s, this);
  }

  /** Debounce: ignore taps that land within `minActionGapMs` of the last accepted action. */
  private acceptTap(): boolean {
    const t = this.now();
    if (t - this.lastActionAt < (this.d.minActionGapMs ?? MIN_ACTION_GAP_MS)) return false;
    this.lastActionAt = t;
    return true;
  }

  /** Record button: start when idle, stop when recording, ignore while a transition is in flight. */
  toggle(stream: MediaStream | null, opts: StartOptions): Promise<ClipUpload | null> {
    if (this.state === 'recording') return this.stop('user');
    if (this.state === 'idle' && stream) return this.start(stream, opts);
    return Promise.resolve(null);
  }

  async start(stream: MediaStream, opts: StartOptions): Promise<ClipUpload | null> {
    if (this.state !== 'idle' || !this.acceptTap()) return null;
    const tracks = typeof stream.getVideoTracks === 'function' ? stream.getVideoTracks() : null;
    if (tracks && (tracks.length === 0 || tracks.every((tr) => tr.readyState === 'ended'))) {
      throw new Error('The camera is off — tap Start camera first.');
    }
    // Generation token: a start cancelled by backgrounding must never resume on a later start's 'starting' state.
    const gen = ++this.startGen;
    this.setState('starting');
    let clip: ClipUpload | null = null;
    try {
      const creds = await this.d.getSession();
      const tags = { ...opts.tags };
      const created = await this.d.client.createBuddyClip(creds.sessionId, creds.token, {
        ...(opts.mime ? { mime: baseMime(opts.mime) } : {}),
        ...tags,
      });
      if (gen !== this.startGen || !this.isState('starting')) {
        // Page hidden / torn down while we were waiting on the server: don't leave an orphan open.
        await this.d.client.deleteBuddyClip(creds.sessionId, creds.token, created.clipId).catch((e) => console.warn('[buddy] orphan delete failed', e));
        return null;
      }
      clip = new ClipUpload({
        client: this.d.client,
        creds,
        clipId: created.clipId,
        mime: opts.mime,
        tags,
        autoTrim: opts.getAutoTrim ? opts.getAutoTrim() : (opts.autoTrim ?? true),
        startedAtMs: this.now(),
        storage: this.d.storage ?? null,
        maxChunkBytes: created.maxChunkBytes,
        now: this.now,
        onChange: (c) => this.d.onClipChange?.(c),
        ...(this.d.queueOptions ? { queueOptions: this.d.queueOptions } : {}),
        ...(this.d.clipWait ? { wait: this.d.clipWait } : {}),
      });
      const rec = new BuddyRecorder(stream, {
        mime: opts.mime,
        videoBitsPerSecond: this.d.videoBitsPerSecond ?? RECORDER_VIDEO_BPS,
        timesliceMs: this.d.timesliceMs ?? RECORDER_TIMESLICE_MS,
        ...(this.d.recorderFactory ? { factory: this.d.recorderFactory } : {}),
        now: this.now,
        onChunk: (blob) => {
          clip?.addChunk(blob);
          this.checkLimits();
        },
        onError: (err) => {
          console.warn('[buddy] MediaRecorder error', err);
          this.d.onNotice?.('The recorder hit an error — saving what was captured.', 'error');
          void this.stop('error');
        },
      });
      const actualMime = rec.start();
      if (actualMime) clip.mime = actualMime;
      this.recorder = rec;
      this.current = clip;
      this.getTags = opts.getTags ?? null;
      this.getAutoTrim = opts.getAutoTrim ?? null;
      this.d.onClip?.(clip);
      this.setState('recording');
      this.limitTimer = setInterval(() => this.checkLimits(), 500);
      return clip;
    } catch (err) {
      if (clip) await clip.discard('Recording could not start.').catch(() => undefined);
      if (gen === this.startGen) {
        this.recorder = null;
        this.current = null;
        this.setState('idle');
      }
      throw err;
    }
  }

  private checkLimits(): void {
    if (this.state !== 'recording' || !this.current) return;
    const maxSec = this.d.maxRecordingSec ?? MAX_RECORDING_SEC;
    const snap = this.current.queueSnap;
    const lim = this.d.getLimits?.() ?? {};
    const bytesCap = lim.maxClipBytes ? lim.maxClipBytes * 0.92 : Infinity;
    const chunkCap = lim.maxChunksPerClip ? lim.maxChunksPerClip - 2 : Infinity;
    const why = this.elapsedSec >= maxSec ? `Clips are capped at ${Math.round(maxSec / 60)} min`
      : this.current.totalBytes >= bytesCap ? 'This clip reached the size limit'
        : snap.pushed >= chunkCap ? 'This clip reached the upload-part limit' : null;
    if (why) {
      this.d.onNotice?.(`${why} — saved it automatically.`, 'info');
      void this.stop('limit');
    }
  }

  async stop(reason: StopReason): Promise<ClipUpload | null> {
    if (this.state === 'starting') {
      // Backgrounded mid-start: cancel the start (generation bump); start() deletes the clip it created.
      if (reason !== 'user') {
        this.startGen++;
        this.setState('idle');
      }
      return null;
    }
    if (this.state !== 'recording') return null;
    if (reason === 'user' && !this.acceptTap()) return null;
    this.setState('stopping');
    if (this.limitTimer) clearInterval(this.limitTimer);
    this.limitTimer = null;
    const rec = this.recorder;
    const clip = this.current;
    try {
      await rec?.stop();
    } finally {
      this.recorder = null;
      this.current = null;
    }
    if (clip) {
      const dur = rec?.elapsedSec ?? 0;
      if (this.getTags) clip.tags = { ...this.getTags() };
      if (this.getAutoTrim) clip.autoTrim = this.getAutoTrim();
      clip.markStopped(dur);
      if (dur < (this.d.minClipSec ?? MIN_CLIP_SEC) || clip.queue.pushed === 0) {
        this.d.onNotice?.(dur < (this.d.minClipSec ?? MIN_CLIP_SEC)
          ? 'Clip was shorter than 1 second — discarded.'
          : 'The recorder produced no video for this clip — discarded.', 'info');
        void clip.discard('Too short — discarded.').catch((e) => console.warn('[buddy] discard failed', e));
      } else {
        void clip.complete();
      }
    }
    this.getTags = null;
    this.getAutoTrim = null;
    this.setState('idle');
    return clip;
  }

  /**
   * `visibilitychange`: hidden while recording -> safe stop + finalize (iOS suspends capture in background).
   * Resolves once the recorder has flushed (so the caller can release the camera), with what was interrupted.
   */
  async handleVisibility(hidden: boolean): Promise<'recording' | 'starting' | null> {
    if (!hidden) return null;
    const was = this.state === 'recording' || this.state === 'starting' ? this.state : null;
    if (was) await this.stop('background');
    return was;
  }

  /** `pagehide`: stop synchronously-ish; the pending record (localStorage) lets the next load finish the clip. */
  handlePageHide(): void {
    if (this.state === 'recording' || this.state === 'starting') void this.stop('pagehide');
  }
}
