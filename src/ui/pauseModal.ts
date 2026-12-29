import { putMeta } from '../store/db';
import type { WorkoutMeta } from '../types';
import { mmss, wireModalBackdrop } from './dom';
import { confirmSheet } from './lifts/kit';

export interface PauseModalConfig {
  root: HTMLElement;
  pauseModal: HTMLElement;
  pauseTitle: HTMLElement;
  pauseSub: HTMLElement;
  resumeBtn: HTMLElement;
  resumeAltBtn?: HTMLElement | null;
  finishBtn: HTMLElement;
  discardBtn: HTMLElement;
  doneModal?: HTMLElement | null;
  doneFinishBtn?: HTMLElement | null;
  doneKeepBtn?: HTMLElement | null;
  /** Returns true while a workout is actively running or paused (for topbar back interception). */
  isActive: () => boolean;
  /** Invoked when tapping the topbar back arrow mid-workout. */
  onPauseRequest: () => void;
  /** Invoked when resuming from the pause modal (button or hardware Back / backdrop dismiss). */
  onResume: () => void;
  /** Optional secondary resume action (e.g. Restart JOG / Start JOG now). */
  onResumeAlt?: () => void;
  /** Invoked after explicit 2-step confirmation to finish the workout. */
  onFinish: () => void | Promise<void>;
  /** Invoked after explicit confirmation to discard the workout. */
  onDiscard: () => void | Promise<void>;
  /** Invoked when tapping Finish & Rate on #doneModal. */
  onDoneFinish?: () => void | Promise<void>;
  /** Invoked when dismissing #doneModal (Keep riding/running/rucking or Back). */
  onDoneKeep?: () => void;
  /** Supplies the 2-step Finish confirmation copy. */
  getFinishConfirm: () => { title?: string; sub: string; okLabel?: string };
  /** Optional crash-recovery metadata snapshot to flush to IDB whenever the workout pauses. */
  getMetaForFlush?: () => WorkoutMeta | null;
  /** Called immediately on open and at 1 Hz while #pauseModal is visible to refresh subtitles/buttons. */
  onRenderPause?: (now: number, pausedSec: number) => void;
}

/**
 * Shared hardened pause/completion modal controller for Cardio HUD (AirBike, Spin, Treadmill)
 * and Indoor/Outdoor Ruck (`strength.ts`):
 *  - live `Paused · MM:SS` 1 Hz ticker
 *  - automatic `putMeta` crash-recovery flush on pause
 *  - explicit 2-step `Finish workout` confirmation (`confirmFinish`)
 *  - `wireModalBackdrop` + `armory:dismiss` handling on `#pauseModal` and `#doneModal`
 *  - topbar `.bar a.icon-btn` click interception so tapping back mid-workout opens Pause
 */
export class WorkoutPauseController {
  private pausedAtMs: number | null = null;
  private ticker: ReturnType<typeof setInterval> | null = null;
  private confirming = false;
  private disposed = false;
  private cleanups: (() => void)[] = [];

  constructor(private readonly cfg: PauseModalConfig) {
    this.bind();
  }

  get isOpen(): boolean {
    return !this.cfg.pauseModal.hidden;
  }

  get pausedSinceMs(): number | null {
    return this.pausedAtMs;
  }

  private bind(): void {
    const { cfg } = this;
    const listen = (el: HTMLElement | null | undefined, ev: string, fn: EventListener): void => {
      if (!el) return;
      el.addEventListener(ev, fn);
      this.cleanups.push(() => el.removeEventListener(ev, fn));
    };

    listen(cfg.resumeBtn, 'click', () => cfg.onResume());
    if (cfg.resumeAltBtn && cfg.onResumeAlt) {
      listen(cfg.resumeAltBtn, 'click', () => cfg.onResumeAlt?.());
    }
    listen(cfg.finishBtn, 'click', () => void this.confirmFinish());
    listen(cfg.discardBtn, 'click', () => void this.confirmDiscard());
    listen(cfg.doneFinishBtn, 'click', () => {
      this.closeDone();
      void (cfg.onDoneFinish ? cfg.onDoneFinish() : cfg.onFinish());
    });
    listen(cfg.doneKeepBtn, 'click', () => {
      this.closeDone();
      cfg.onDoneKeep?.();
    });

    // Topbar back arrow mid-workout opens the pause modal instead of orphaning the session.
    const backBtn = cfg.root.querySelector<HTMLAnchorElement>('.bar a.icon-btn');
    listen(backBtn, 'click', (e) => {
      if (cfg.isActive()) {
        e.preventDefault();
        cfg.onPauseRequest();
      }
    });

    // Android hardware Back (`armory:dismiss`), Escape, and backdrop tap dismiss pause/done modals cleanly.
    this.cleanups.push(
      wireModalBackdrop(cfg.pauseModal, () => {
        if (!cfg.pauseModal.hidden && !this.confirming) {
          cfg.onResume();
        }
      }),
    );

    if (cfg.doneModal) {
      this.cleanups.push(
        wireModalBackdrop(cfg.doneModal, () => {
          if (cfg.doneModal && !cfg.doneModal.hidden) {
            this.closeDone();
            cfg.onDoneKeep?.();
          }
        }),
      );
    }
  }

  /** Opens #pauseModal, starts the live 1 Hz `Paused · MM:SS` ticker, and flushes crash-recovery metadata. */
  open(opts: { now?: number; flush?: boolean; initialSub?: string } = {}): void {
    if (this.disposed) return;
    const now = opts.now ?? Date.now();
    this.pausedAtMs = now;
    if (opts.flush !== false) {
      const m = this.cfg.getMetaForFlush?.();
      if (m) void putMeta(m);
    }
    if (opts.initialSub != null) {
      this.cfg.pauseSub.textContent = opts.initialSub;
    }
    this.render(now);
    this.cfg.pauseModal.hidden = false;
    this.startTicker();
  }

  /** Refreshes `Paused · MM:SS` title and delegates modal copy update to `onRenderPause`. */
  render(now = Date.now()): void {
    if (this.disposed || this.pausedAtMs == null) return;
    const pausedSec = Math.max(0, Math.floor((now - this.pausedAtMs) / 1000));
    this.cfg.pauseTitle.textContent = pausedSec > 0 ? `Paused · ${mmss(pausedSec)}` : 'Paused';
    this.cfg.onRenderPause?.(now, pausedSec);
  }

  /** Closes #pauseModal and halts the 1 Hz pause ticker. */
  close(): void {
    this.stopTicker();
    this.pausedAtMs = null;
    this.cfg.pauseModal.hidden = true;
  }

  openDone(): void {
    if (this.disposed || !this.cfg.doneModal) return;
    this.cfg.doneModal.hidden = false;
  }

  closeDone(): void {
    if (!this.cfg.doneModal) return;
    this.cfg.doneModal.hidden = true;
  }

  /** Explicit 2-step confirmation before ending a workout from the pause modal. */
  async confirmFinish(): Promise<void> {
    if (this.disposed || this.confirming) return;
    this.confirming = true;
    try {
      const { title = 'Finish workout?', sub, okLabel = 'Finish' } = this.cfg.getFinishConfirm();
      if (!(await confirmSheet(title, sub, okLabel))) return;
      if (this.disposed) return;
      this.close();
      this.closeDone();
      await this.cfg.onFinish();
    } finally {
      this.confirming = false;
    }
  }

  /** Explicit destructive confirmation before discarding an active workout. */
  async confirmDiscard(): Promise<void> {
    if (this.disposed || this.confirming) return;
    this.confirming = true;
    try {
      if (!(await confirmSheet('Discard workout?', 'Everything recorded so far is lost.', 'Discard', true))) return;
      if (this.disposed) return;
      this.close();
      this.closeDone();
      await this.cfg.onDiscard();
    } finally {
      this.confirming = false;
    }
  }

  private startTicker(): void {
    this.stopTicker();
    this.ticker = setInterval(() => {
      if (this.disposed || this.cfg.pauseModal.hidden) {
        this.stopTicker();
        return;
      }
      this.render(Date.now());
    }, 1000);
  }

  private stopTicker(): void {
    if (this.ticker) {
      clearInterval(this.ticker);
      this.ticker = null;
    }
  }

  dispose(): void {
    this.disposed = true;
    this.stopTicker();
    for (const off of this.cleanups) off();
    this.cleanups = [];
  }
}
