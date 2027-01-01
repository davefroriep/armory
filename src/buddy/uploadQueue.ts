// Ordered, single-worker progressive chunk upload queue with exponential back-off.
// Each MediaRecorder slice is PUT as soon as it lands and its Blob is released right after the server ACK,
// so RAM only ever holds chunks that are still waiting on the network.

import { isRackClipError, rackClipRetryAfterMs, type BuddyChunkAck } from '../rackclip';

export type ChunkUploader = (index: number, blob: Blob, signal: AbortSignal) => Promise<BuddyChunkAck>;

/**
 * idle      — nothing to send (or waiting for more chunks)
 * uploading — a PUT is in flight
 * backoff   — last PUT failed transiently; retrying after a short delay
 * stalled   — `maxAttempts` consecutive failures; still auto-retrying slowly (every `stalledRetryMs`) + `resume()`
 * failed    — permanent server rejection (400/401/403/404/409/410/413); `whenDrained()` rejects
 * aborted   — `abort()` was called (clip deleted / session reset)
 */
export type UploadQueueState = 'idle' | 'uploading' | 'backoff' | 'stalled' | 'failed' | 'aborted';

export interface UploadQueueSnapshot {
  state: UploadQueueState;
  /** Chunks pushed so far (next index). */
  pushed: number;
  /** Chunks acknowledged (always contiguous from 0 because the worker is strictly ordered). */
  acked: number;
  pendingCount: number;
  pendingBytes: number;
  uploadedBytes: number;
  /** Consecutive failed attempts on the head chunk. */
  attempt: number;
  /** Epoch ms of the next scheduled retry (backoff / stalled), else null. */
  nextRetryAtMs: number | null;
  lastError: unknown;
  sealed: boolean;
}

export interface UploadQueueOptions {
  upload: ChunkUploader;
  /** Consecutive failures before switching to the slow `stalled` cadence (default 6 ≈ 0.5+1+2+4+8 s). */
  maxAttempts?: number;
  baseDelayMs?: number;
  maxDelayMs?: number;
  stalledRetryMs?: number;
  sleep?: (ms: number, signal: AbortSignal) => Promise<void>;
  now?: () => number;
  onChange?: (snap: UploadQueueSnapshot) => void;
  onAck?: (ack: BuddyChunkAck, snap: UploadQueueSnapshot) => void;
}

/** Transient = worth retrying the same idempotent PUT. */
export function isRetryableUploadError(err: unknown): boolean {
  if (!isRackClipError(err)) return true; // unknown runtime error (e.g. fetch polyfill) — retry, never silently drop
  if (err.kind === 'network' || err.kind === 'timeout' || err.kind === 'parse') return true;
  if (err.kind === 'http') {
    const s = err.status ?? 0;
    return s === 408 || s === 425 || s === 429 || s >= 500;
  }
  return false; // request / schema / aborted / config
}

/** Exponential back-off: base·2^(attempt-1), capped. `attempt` is 1-based. */
export function backoffDelayMs(attempt: number, baseDelayMs = 500, maxDelayMs = 8_000): number {
  const a = Math.max(1, Math.floor(attempt));
  return Math.min(maxDelayMs, baseDelayMs * Math.pow(2, a - 1));
}

const defaultSleep = (ms: number, signal: AbortSignal): Promise<void> =>
  new Promise((resolve) => {
    if (signal.aborted) { resolve(); return; }
    const t = setTimeout(done, Math.max(0, ms));
    function done(): void {
      clearTimeout(t);
      signal.removeEventListener('abort', done);
      resolve();
    }
    signal.addEventListener('abort', done, { once: true });
  });

interface Waiter { resolve: (s: UploadQueueSnapshot) => void; reject: (e: unknown) => void }

export class ChunkUploadQueue {
  private readonly o: Required<Omit<UploadQueueOptions, 'onChange' | 'onAck'>> & Pick<UploadQueueOptions, 'onChange' | 'onAck'>;
  private readonly pending: Array<{ index: number; blob: Blob }> = [];
  private nextIndex = 0;
  private ackedCount = 0;
  private uploadedBytes = 0;
  private state: UploadQueueState = 'idle';
  private attempt = 0;
  private nextRetryAtMs: number | null = null;
  private lastError: unknown = null;
  private sealed = false;
  private running = false;
  private readonly abortCtrl = new AbortController();
  /** Wakes a sleeping back-off early (resume() / online). */
  private wakeCtrl: AbortController | null = null;
  private waiters: Waiter[] = [];

  constructor(opts: UploadQueueOptions) {
    this.o = {
      maxAttempts: 6,
      baseDelayMs: 500,
      maxDelayMs: 8_000,
      stalledRetryMs: 15_000,
      sleep: defaultSleep,
      now: () => Date.now(),
      ...opts,
    };
  }

  snapshot(): UploadQueueSnapshot {
    return {
      state: this.state,
      pushed: this.nextIndex,
      acked: this.ackedCount,
      pendingCount: this.pending.length,
      pendingBytes: this.pending.reduce((n, c) => n + c.blob.size, 0),
      uploadedBytes: this.uploadedBytes,
      attempt: this.attempt,
      nextRetryAtMs: this.nextRetryAtMs,
      lastError: this.lastError,
      sealed: this.sealed,
    };
  }

  get pushed(): number { return this.nextIndex; }
  get acked(): number { return this.ackedCount; }
  get isTerminal(): boolean { return this.state === 'failed' || this.state === 'aborted'; }

  /** True while chunk `index` is still held locally (not yet ACKed). */
  holds(index: number): boolean {
    return this.pending.some((c) => c.index === index);
  }

  /** Enqueues one recorder slice; empty blobs are ignored (no index consumed). Returns the index or -1. */
  push(blob: Blob): number {
    if (this.sealed) throw new Error('ChunkUploadQueue is sealed');
    if (this.isTerminal || !blob || blob.size <= 0) return -1;
    const index = this.nextIndex++;
    this.pending.push({ index, blob });
    this.emit();
    void this.pump();
    return index;
  }

  /** No more chunks will be pushed (recorder stopped). */
  seal(): void {
    if (this.sealed) return;
    this.sealed = true;
    this.emit();
    this.settleWaiters();
  }

  /** Skip the current back-off / stalled wait and retry now. */
  resume(): void {
    if (this.isTerminal) return;
    this.wakeCtrl?.abort();
    void this.pump();
  }

  abort(): void {
    if (this.state === 'aborted') return;
    this.abortCtrl.abort();
    this.wakeCtrl?.abort();
    this.pending.length = 0;
    this.setState('aborted');
    this.settleWaiters();
  }

  /** Resolves once sealed and every pushed chunk is ACKed; rejects on permanent failure / abort. */
  whenDrained(): Promise<UploadQueueSnapshot> {
    return new Promise((resolve, reject) => {
      this.waiters.push({ resolve, reject });
      this.settleWaiters();
    });
  }

  private settleWaiters(): void {
    if (!this.waiters.length) return;
    let outcome: { ok: true } | { ok: false; err: unknown } | null = null;
    if (this.state === 'aborted') outcome = { ok: false, err: new Error('Upload cancelled') };
    else if (this.state === 'failed') outcome = { ok: false, err: this.lastError };
    else if (this.sealed && this.pending.length === 0 && this.ackedCount === this.nextIndex) outcome = { ok: true };
    if (!outcome) return;
    const ws = this.waiters;
    this.waiters = [];
    const snap = this.snapshot();
    for (const w of ws) {
      if (outcome.ok) w.resolve(snap);
      else w.reject(outcome.err);
    }
  }

  private setState(s: UploadQueueState): void {
    this.state = s;
    this.emit();
  }

  private emit(): void {
    this.o.onChange?.(this.snapshot());
  }

  private async pump(): Promise<void> {
    if (this.running) return;
    this.running = true;
    try {
      while (this.pending.length && !this.isTerminal) {
        const head = this.pending[0];
        this.nextRetryAtMs = null;
        this.setState('uploading');
        try {
          const ack = await this.o.upload(head.index, head.blob, this.abortCtrl.signal);
          if (this.isTerminal) break;
          this.pending.shift(); // release the Blob — zero RAM accumulation
          this.ackedCount = head.index + 1;
          this.uploadedBytes += head.blob.size;
          this.attempt = 0;
          this.lastError = null;
          this.setState(this.pending.length ? 'uploading' : 'idle');
          this.o.onAck?.(ack, this.snapshot());
          this.settleWaiters();
        } catch (err) {
          if (this.isTerminal || this.abortCtrl.signal.aborted) break;
          this.lastError = err;
          this.attempt += 1;
          if (!isRetryableUploadError(err)) {
            this.setState('failed');
            this.settleWaiters();
            break;
          }
          const stalled = this.attempt >= this.o.maxAttempts;
          const hinted = rackClipRetryAfterMs(err);
          const delay = stalled
            ? this.o.stalledRetryMs
            : Math.max(hinted ?? 0, backoffDelayMs(this.attempt, this.o.baseDelayMs, this.o.maxDelayMs));
          this.nextRetryAtMs = this.o.now() + delay;
          this.setState(stalled ? 'stalled' : 'backoff');
          this.wakeCtrl = new AbortController();
          const onAbort = (): void => this.wakeCtrl?.abort();
          this.abortCtrl.signal.addEventListener('abort', onAbort, { once: true });
          await this.o.sleep(delay, this.wakeCtrl.signal);
          this.abortCtrl.signal.removeEventListener('abort', onAbort);
          this.wakeCtrl = null;
        }
      }
    } finally {
      this.running = false;
      if (!this.isTerminal && !this.pending.length && this.state !== 'idle') this.setState('idle');
      this.settleWaiters();
    }
  }
}
