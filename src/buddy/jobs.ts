// Resilient per-clip job poller: transient failures back off visibly (never a frozen spinner),
// 404/401/403/410 end it as "gone", and `poke()` re-polls immediately on tab return / back online.

import { isRackClipError, type BuddyJobStatus } from '../rackclip';
import { describeBuddyError, isJobTerminal } from './status';

export interface JobWatcherOptions {
  fetchJob: (signal: AbortSignal) => Promise<BuddyJobStatus>;
  onUpdate: (job: BuddyJobStatus) => void;
  /** Transient issue (offline/timeout/5xx/429/not-yet-finalized) + ms until the next attempt. `null` clears it. */
  onIssue?: (message: string | null, retryInMs: number) => void;
  /** Permanent end: clip or session gone. */
  onGone?: (err: unknown) => void;
  /** Consecutive 409 "not finalized yet" replies before giving up (default 100 ≈ 2.5 min); fires onStuck. */
  max409?: number;
  onStuck?: () => void;
  intervalMs?: number;
  maxBackoffMs?: number;
  sleep?: (ms: number, signal: AbortSignal) => Promise<void>;
  /** When true, polling pauses (e.g. tab hidden) until `poke()`. */
  isPaused?: () => boolean;
}

const sleepAbortable = (ms: number, signal: AbortSignal): Promise<void> =>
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

export function isGoneError(err: unknown): boolean {
  return isRackClipError(err) && err.kind === 'http' && [401, 403, 404, 410].includes(err.status ?? 0);
}

export class JobWatcher {
  private stopped = false;
  private running = false;
  private readonly stopCtrl = new AbortController();
  private wake: AbortController | null = null;
  private failures = 0;
  private notReady = 0;

  constructor(private readonly o: JobWatcherOptions) {}

  get active(): boolean { return this.running && !this.stopped; }

  start(): void {
    if (this.running || this.stopped) return;
    this.running = true;
    void this.loop();
  }

  stop(): void {
    this.stopped = true;
    this.stopCtrl.abort();
    this.wake?.abort();
  }

  /** Skip the current wait and poll now. */
  poke(): void {
    this.wake?.abort();
    if (!this.running && !this.stopped) this.start();
  }

  private async loop(): Promise<void> {
    const interval = Math.max(50, this.o.intervalMs ?? 1_000);
    const maxBackoff = Math.max(interval, this.o.maxBackoffMs ?? 15_000);
    const sleep = this.o.sleep ?? sleepAbortable;
    try {
      while (!this.stopped) {
        if (this.o.isPaused?.()) {
          await this.nap(sleep, 60_000);
          continue;
        }
        let delay = interval;
        try {
          const job = await this.o.fetchJob(this.stopCtrl.signal);
          if (this.stopped) return;
          if (this.failures) this.o.onIssue?.(null, 0);
          this.failures = 0;
          this.notReady = 0;
          this.o.onUpdate(job);
          if (isJobTerminal(job)) return;
          delay = job.state === 'queued' && job.deferredForWorkout ? Math.max(interval, 1_500) : interval;
        } catch (err) {
          if (this.stopped) return;
          if (isGoneError(err)) {
            this.o.onGone?.(err);
            return;
          }
          if (isRackClipError(err) && err.kind === 'http' && err.status === 409) {
            // Not finalized yet (still transcoding / uploading): keep checking quietly, but never forever.
            this.notReady += 1;
            if (this.notReady >= (this.o.max409 ?? 100)) {
              this.o.onStuck?.();
              return;
            }
            delay = Math.max(interval, 1_500);
          } else {
            this.failures += 1;
            delay = Math.min(maxBackoff, interval * Math.pow(2, this.failures));
            this.o.onIssue?.(describeBuddyError(err), delay);
          }
        }
        await this.nap(sleep, delay);
      }
    } finally {
      this.running = false;
    }
  }

  private async nap(sleep: NonNullable<JobWatcherOptions['sleep']>, ms: number): Promise<void> {
    this.wake = new AbortController();
    const onStop = (): void => this.wake?.abort();
    this.stopCtrl.signal.addEventListener('abort', onStop, { once: true });
    await sleep(ms, this.wake.signal);
    this.stopCtrl.signal.removeEventListener('abort', onStop);
    this.wake = null;
  }
}
