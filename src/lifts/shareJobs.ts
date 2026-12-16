import { Emitter } from '../emitter';
import { clearNativeShareNotification, isNative, showNativeShareNotification } from '../native/service';
import { esc } from '../ui/dom';
import { openSheet, toast, type Sheet } from '../ui/lifts/kit';
import {
  gymCam,
  type CreateSharePageRequest,
  type CreateSharePageResult,
  type ShareJobStatus,
} from './gymCam';
import { shareUrl } from './share';

export type ShareJobPhase = 'idle' | 'running' | 'done' | 'error';

export interface ShareJobView {
  phase: ShareJobPhase;
  jobId?: string;
  title: string;
  stage: string;
  pct: number;
  clipDone: number;
  clipTotal: number;
  result?: CreateSharePageResult;
  error?: string;
  lastReq?: CreateSharePageRequest;
  autoOpened: boolean;
}

const ACTIVE_JOB_KEY = 'armory.share.active_job.v1';
const JOB_TTL_MS = 10 * 60_000;
const JOB_TIMEOUT_MS = 240_000;
const DEFAULT_POLL_MS = 350;

interface StoredShareJob {
  jobId: string;
  title: string;
  clipTotal: number;
  startedAtMs: number;
  req: CreateSharePageRequest;
}

function readStoredJob(): StoredShareJob | null {
  if (typeof localStorage === 'undefined') return null;
  try {
    const raw = localStorage.getItem(ACTIVE_JOB_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as StoredShareJob | null;
    if (!parsed || !parsed.jobId || !parsed.req) return null;
    if (Date.now() - (parsed.startedAtMs || 0) > JOB_TTL_MS) {
      localStorage.removeItem(ACTIVE_JOB_KEY);
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

function writeStoredJob(job: StoredShareJob | null): void {
  if (typeof localStorage === 'undefined') return;
  try {
    if (!job) localStorage.removeItem(ACTIVE_JOB_KEY);
    else localStorage.setItem(ACTIVE_JOB_KEY, JSON.stringify(job));
  } catch {
    /* ignore */
  }
}

function computePct(st: Partial<ShareJobStatus>, fallbackPrev: number): number {
  if (typeof st.pct === 'number' && Number.isFinite(st.pct)) {
    return Math.max(fallbackPrev, Math.min(99, Math.round(st.pct)));
  }
  const tot = Math.max(1, Number(st.clipTotal || 1));
  const done = Math.max(0, Number(st.clipDone || 0));
  if (done <= 0) return Math.max(fallbackPrev, 8);
  const derived = Math.min(92, Math.round(10 + 82 * (done / tot)));
  return Math.max(fallbackPrev, derived);
}

/**
 * Shared singleton managing non-blocking OptiPlex highlight share builds,
 * background polling + reload resume, native Android tray alerts, and
 * auto-opening the zero-scroll Share Ready sheet safely.
 */
export class ShareJobController {
  readonly changed = new Emitter<ShareJobView>();
  state: ShareJobView = this.idleState();

  private activeRunToken = 0;
  private pollingJobId = '';
  private readySheet: Sheet | null = null;
  private lastNotifPct = -1;
  private lastNotifStage = '';

  private idleState(): ShareJobView {
    return {
      phase: 'idle',
      title: '',
      stage: '',
      pct: 0,
      clipDone: 0,
      clipTotal: 0,
      autoOpened: false,
    };
  }

  private emit(): void {
    this.changed.emit({ ...this.state });
  }

  /** Returns true when auto-opening a Share Ready sheet won't interrupt a live camera recording or open sheet. */
  isSafeToAutoOpen(): boolean {
    if (typeof document === 'undefined') return false;
    if (document.hidden) return false;
    if (gymCam.recording) return false;
    if (document.querySelector('.modal:not([hidden]), .lmodal:not([hidden]), .camera')) return false;
    return true;
  }

  /** Starts a non-blocking share build in the background; rejects concurrent starts cleanly. */
  async start(req: CreateSharePageRequest, pollMs = DEFAULT_POLL_MS): Promise<boolean> {
    if (!req.items.length) return false;
    if (this.state.phase === 'running') {
      toast('Share already building — check top bar');
      return false;
    }

    const token = ++this.activeRunToken;
    const clipTotal = req.items.length;
    this.lastNotifPct = -1;
    this.lastNotifStage = '';
    if (this.readySheet) {
      const prevSh = this.readySheet;
      this.readySheet = null;
      prevSh.close();
    }

    this.state = {
      phase: 'running',
      title: req.title || 'Workout Highlights',
      stage: `Starting ${clipTotal} clip${clipTotal === 1 ? '' : 's'}…`,
      pct: 5,
      clipDone: 0,
      clipTotal,
      lastReq: req,
      autoOpened: false,
    };
    this.emit();

    const started = await gymCam.startShareJob(req);
    if (token !== this.activeRunToken) return false;

    if (started.fallbackResult) {
      this.finishFromResult(req, started.fallbackResult);
      return started.fallbackResult.ok;
    }

    if (!started.ok || !started.jobId) {
      this.failJob(started.error || 'Could not start highlight share build', req);
      return false;
    }

    const jobId = started.jobId;
    writeStoredJob({
      jobId,
      title: this.state.title,
      clipTotal,
      startedAtMs: Date.now(),
      req,
    });

    const initPct = started.status ? computePct(started.status, 5) : 5;
    this.state = {
      ...this.state,
      jobId,
      stage: started.status?.stage || this.state.stage,
      clipDone: started.status?.clipDone ?? 0,
      clipTotal: started.status?.clipTotal ?? clipTotal,
      pct: initPct,
    };
    this.emit();
    this.maybeNotifyNative();

    await this.pollUntilFinished(token, jobId, Date.now(), req, pollMs);
    return this.state.phase === 'done';
  }

  async retry(): Promise<boolean> {
    const req = this.state.lastReq;
    if (!req) return false;
    this.state = { ...this.idleState(), lastReq: req };
    this.emit();
    return this.start(req);
  }

  /** Reconnects to an in-flight OptiPlex share job persisted across WebView reloads. */
  resumePending(pollMs = DEFAULT_POLL_MS): void {
    const saved = readStoredJob();
    if (!saved) return;
    if (this.state.phase === 'running' && this.pollingJobId === saved.jobId) return;

    const token = ++this.activeRunToken;
    this.state = {
      phase: 'running',
      jobId: saved.jobId,
      title: saved.title || saved.req.title || 'Workout Highlights',
      stage: 'Reconnecting to share build…',
      pct: 12,
      clipDone: 0,
      clipTotal: saved.clipTotal || saved.req.items.length,
      lastReq: saved.req,
      autoOpened: false,
    };
    this.emit();
    void this.pollUntilFinished(token, saved.jobId, saved.startedAtMs || Date.now(), saved.req, pollMs);
  }

  /** Called when the app returns to foreground so completed unseen shares open automatically if safe. */
  onForegroundResume(): void {
    if (this.state.phase === 'done' && !this.state.autoOpened && this.state.result && this.isSafeToAutoOpen()) {
      this.openReadySheet();
      return;
    }
    if (this.state.phase === 'idle') {
      this.resumePending();
    }
  }

  /** Hides/cancels client tracking of the current share pill cleanly. */
  dismiss(): void {
    this.activeRunToken += 1;
    this.pollingJobId = '';
    writeStoredJob(null);
    void clearNativeShareNotification();
    if (this.readySheet) {
      const sh = this.readySheet;
      this.readySheet = null;
      sh.close();
    }
    this.state = this.idleState();
    this.emit();
  }

  openReadySheet(): void {
    const res = this.state.result;
    if (!res || !res.ok || (!res.publicUrl && !res.shareUrl)) return;
    if (this.readySheet) return;

    if (!this.state.autoOpened) {
      this.state = { ...this.state, autoOpened: true };
      this.emit();
    }
    void clearNativeShareNotification();

    const primaryUrl = res.publicError && res.shareUrl ? res.shareUrl : (res.publicUrl || res.shareUrl);
    const expLabel = res.expiresAtMs
      ? new Date(res.expiresAtMs).toLocaleDateString([], { month: 'short', day: 'numeric' })
      : '';
    const pubStatus = res.publicError
      ? `LAN link only (${res.publicError})`
      : res.publicUrl
        ? `Live public link${expLabel ? ` · expires ${expLabel}` : ''}`
        : 'LAN preview ready';
    const localPreviewLink = res.publicError && res.publicUrl && res.shareUrl && primaryUrl !== res.shareUrl
      ? `<a class="link shl-ready-lan" href="${esc(res.shareUrl)}" target="_blank" rel="noopener">Local LAN preview ↗</a>`
      : '';

    const sh = openSheet(
      `<div class="shl-ready-head">
         <div class="shl-ready-badge">
           <span class="shl-ready-chk" aria-hidden="true">✓</span>
           <div class="shl-ready-titles">
             <h3 class="sh-title">Share Ready</h3>
             <small>${esc(res.title || this.state.title)}</small>
           </div>
         </div>
         <button class="shl-pv-close" type="button" data-ok aria-label="Close">✕</button>
       </div>
       <div class="shl-ready-meta">
         <b>${res.clipCount} clip${res.clipCount === 1 ? '' : 's'} · ${res.totalMb.toFixed(1)} MB · ${res.includeAudio ? 'Audio On' : 'Audio Off'}</b>
         <small class="${res.publicError ? 'warn' : ''}">${esc(pubStatus)}</small>
       </div>
       <div class="shl-url-row">
         <span class="shl-url" title="${esc(primaryUrl)}">${esc(primaryUrl)}</span>
         <button class="chipbtn shl-copy" type="button" data-copyurl>Copy</button>
       </div>
       ${localPreviewLink}
       <div class="shl-res-acts">
         <a class="btn big" href="${esc(primaryUrl)}" target="_blank" rel="noopener">Preview ↗</a>
         <button class="btn primary big" type="button" data-sharelink>Share Link</button>
       </div>
       <button class="btn shl-ready-done" type="button" data-dismiss>Done</button>`,
      {
        onClose: () => {
          if (this.readySheet === sh) {
            this.readySheet = null;
            if (this.state.phase === 'done') this.dismiss();
          }
        },
      },
    );
    sh.el.classList.add('shl-ready-modal');
    sh.body.classList.add('shl-ready-sheet');
    this.readySheet = sh;

    sh.body.querySelector('[data-ok]')?.addEventListener('click', () => sh.close());
    sh.body.querySelector('[data-dismiss]')?.addEventListener('click', () => {
      sh.close();
      this.dismiss();
    });
    sh.body.querySelector<HTMLButtonElement>('[data-copyurl]')?.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(primaryUrl);
        toast('Link copied');
      } catch {
        toast('Could not copy link');
      }
    });
    sh.body.querySelector<HTMLButtonElement>('[data-sharelink]')?.addEventListener('click', async () => {
      try {
        const how = await shareUrl(primaryUrl, `${res.title || this.state.title} · Armory Fit Highlights`);
        if (how === 'copied') toast('Share link copied');
      } catch (err) {
        if ((err as Error).name !== 'AbortError') toast('Could not share link');
      }
    });
  }

  private maybeNotifyNative(forceDone = false): void {
    if (!isNative()) return;
    if (!forceDone && (typeof document === 'undefined' || !document.hidden)) return;
    if (this.state.phase === 'done' && this.state.result) {
      const res = this.state.result;
      void showNativeShareNotification({
        title: `Share Ready · ${res.title || this.state.title}`,
        text: `${res.clipCount} clip${res.clipCount === 1 ? '' : 's'} · ${res.totalMb.toFixed(1)} MB · Tap to send`,
        pct: 100,
        done: true,
      });
      return;
    }
    if (this.state.phase === 'running') {
      const pctDelta = this.state.pct - this.lastNotifPct;
      if (this.lastNotifPct >= 0 && pctDelta < 15 && this.state.stage === this.lastNotifStage) return;
      this.lastNotifPct = this.state.pct;
      this.lastNotifStage = this.state.stage;
      void showNativeShareNotification({
        title: `Building Share · ${this.state.title}`,
        text: `${this.state.stage} (${this.state.pct}%)`,
        pct: this.state.pct,
        done: false,
      });
    }
  }

  private finishFromResult(req: CreateSharePageRequest, res: CreateSharePageResult): void {
    writeStoredJob(null);
    if (!res.ok || (!res.publicUrl && !res.shareUrl)) {
      this.failJob(res.error || 'Could not build highlight share page on OptiPlex', req);
      return;
    }
    const safe = this.isSafeToAutoOpen();
    this.state = {
      phase: 'done',
      jobId: this.state.jobId,
      title: res.title || req.title || 'Workout Highlights',
      stage: 'Share Ready',
      pct: 100,
      clipDone: res.clipCount || this.state.clipTotal,
      clipTotal: this.state.clipTotal || res.clipCount,
      result: res,
      lastReq: req,
      autoOpened: safe,
    };
    this.emit();
    if (safe) {
      this.openReadySheet();
    } else if (typeof document !== 'undefined' && document.hidden) {
      this.maybeNotifyNative(true);
    }
  }

  private failJob(errorMsg: string, req: CreateSharePageRequest): void {
    writeStoredJob(null);
    void clearNativeShareNotification();
    this.state = {
      phase: 'error',
      jobId: this.state.jobId,
      title: req.title || 'Workout Highlights',
      stage: errorMsg,
      pct: this.state.pct,
      clipDone: this.state.clipDone,
      clipTotal: this.state.clipTotal || req.items.length,
      error: errorMsg,
      lastReq: req,
      autoOpened: false,
    };
    this.emit();
  }

  private async pollUntilFinished(
    token: number,
    jobId: string,
    startedAtMs: number,
    req: CreateSharePageRequest,
    pollMs: number,
  ): Promise<void> {
    this.pollingJobId = jobId;
    const deadline = startedAtMs + JOB_TIMEOUT_MS;
    let pollMisses = 0;

    try {
      while (token === this.activeRunToken && Date.now() < deadline) {
        await new Promise((r) => setTimeout(r, Math.max(1, pollMs)));
        if (token !== this.activeRunToken) return;

        const polled = await gymCam.pollShareJob(jobId);
        if (token !== this.activeRunToken) return;

        if (!polled.ok || !polled.status) {
          if (polled.lost) {
            this.failJob(polled.error || 'Share job lost (OptiPlex restarted mid-build)', req);
            return;
          }
          pollMisses++;
          if (pollMisses >= (polled.httpStatus ? 8 : 10)) {
            this.failJob(polled.error || 'Lost connection to OptiPlex while building share', req);
            return;
          }
          continue;
        }

        pollMisses = 0;
        const jData = polled.status;
        if (jData.status === 'done' && jData.result) {
          this.finishFromResult(req, jData.result);
          return;
        }
        if (jData.status === 'error') {
          this.failJob(jData.error || jData.stage || 'Share build failed on OptiPlex', req);
          return;
        }

        this.state = {
          ...this.state,
          jobId,
          stage: jData.stage || this.state.stage,
          clipDone: jData.clipDone ?? this.state.clipDone,
          clipTotal: jData.clipTotal ?? this.state.clipTotal,
          pct: computePct(jData, this.state.pct),
        };
        this.emit();
        this.maybeNotifyNative();
      }

      if (token === this.activeRunToken && this.state.phase === 'running') {
        this.failJob('Share build timed out on OptiPlex', req);
      }
    } finally {
      if (this.pollingJobId === jobId) this.pollingJobId = '';
    }
  }
}

export const shareJobs = new ShareJobController();
