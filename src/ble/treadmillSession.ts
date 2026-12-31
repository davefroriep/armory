import { buzz } from '../audio/audio';
import { getSettings, updateSettings } from '../store/settings';
import {
  createTreadmillController,
  sanitizeTreadUpperUrl,
  type TreadHttpFn,
  type TreadUpperStatus,
  type TreadmillController,
} from './treadmillControl';

export interface TreadmillDeckSessionOptions {
  /** True when the current screen/source is allowed to drive the Horizon T101 Upper Master. */
  isEligible: () => boolean;
  /** Optional custom HTTP transport (unit tests). */
  httpFn?: TreadHttpFn;
  /** Optional debounce window override (ms). */
  debounceMs?: number;
  /** Fires whenever Upper Master probe/target status updates. */
  onStatus?: (st: TreadUpperStatus) => void;
  /** Fires when Upper Master transitions from offline -> online. */
  onCameOnline?: (st: TreadUpperStatus) => void;
}

/**
 * Shared Horizon T101 Auto-Tread deck session wrapping `TreadmillController` (`192.168.1.10`)
 * so BOTH Cardio Treadmill Runs (`hud.ts`) and Indoor Ruck (`strength.ts`) drive speed & incline
 * targets and safely release control on pause, finish, or unmount.
 */
export class TreadmillDeckSession {
  private ctrl: TreadmillController | null = null;
  private lastProbeAt = 0;
  private disposed = false;
  private pendingTarget: { mph: number | null; incline: number | null } | null = null;
  private beltMovingSinceMs = 0;
  private retryInFlight = false;

  constructor(private readonly opts: TreadmillDeckSessionOptions) {}

  attach(): void {
    if (this.disposed || this.ctrl) return;
    this.ctrl = createTreadmillController({
      baseUrl: () => getSettings().treadUpperUrl,
      ...(this.opts.debounceMs !== undefined ? { debounceMs: this.opts.debounceMs } : {}),
      ...(this.opts.httpFn ? { httpFn: this.opts.httpFn } : {}),
      onStatus: (st) => {
        if (!this.disposed) this.opts.onStatus?.(st);
      },
    });
  }

  get online(): boolean {
    return this.ctrl?.status.online === true;
  }

  get status(): TreadUpperStatus | null {
    return this.ctrl?.status ?? null;
  }

  /** True when a belt-stopped target is queued or actively retrying on belt start. */
  hasPendingTarget(): boolean {
    return this.pendingTarget !== null || this.retryInFlight;
  }

  isAutoActive(): boolean {
    return this.opts.isEligible() && getSettings().autoTreadEnabled && this.online;
  }

  /** Returns the sanitized Upper Master base URL when Auto-Tread is active, else empty string. */
  activeBaseUrl(): string {
    return this.isAutoActive() ? sanitizeTreadUpperUrl(getSettings().treadUpperUrl) : '';
  }

  /** Probes `/api/status` (throttled to 18s unless `force` is true). */
  probe(force = false, timeoutMs = 1200): Promise<TreadUpperStatus | null> {
    if (this.disposed || !this.opts.isEligible()) return Promise.resolve(null);
    if (!this.ctrl) this.attach();
    if (!this.ctrl) return Promise.resolve(null);
    const now = Date.now();
    if (!force && now - this.lastProbeAt < 18_000) return Promise.resolve(this.ctrl.status);
    this.lastProbeAt = now;
    const wasOnline = this.ctrl.status.online;
    return this.ctrl.probe(timeoutMs).then((st) => {
      if (this.disposed) return st;
      if (!wasOnline && st.online) this.opts.onCameOnline?.(st);
      return st;
    });
  }

  /** Sends a speed + optional incline (or incline-only) target to the T101 Upper Master when running and Auto-Tread is active. */
  applyTarget(
    mph: number | null | undefined,
    incline?: number | null,
    opts: { immediate?: boolean; force?: boolean; running?: boolean; retryOnBeltStart?: boolean; beltMoving?: boolean } = {},
  ): Promise<boolean> {
    if (this.disposed || opts.running === false || !this.isAutoActive() || !this.ctrl) {
      return Promise.resolve(false);
    }
    const cleanMph = mph != null && Number.isFinite(mph) && mph >= 0.4 ? mph : null;
    const cleanInc = incline != null && Number.isFinite(incline) ? incline : null;
    if (cleanMph == null && cleanInc == null) {
      return Promise.resolve(false);
    }
    // Never lift an un-running belt on incline-only commands (Upper Master only checks belt_stopped when mph is present).
    if (cleanMph == null && opts.beltMoving === false) {
      if (opts.retryOnBeltStart !== false) {
        // Preserve any queued belt-start speed so mid-wait incline edits (cap clamp / INC +/-) never drop startup speed.
        this.pendingTarget = { mph: this.pendingTarget?.mph ?? null, incline: cleanInc };
        this.beltMovingSinceMs = 0;
      }
      return Promise.resolve(false);
    }
    return this.ctrl.setTarget(cleanMph, cleanInc, {
      immediate: opts.immediate,
      force: opts.force,
    }).then((ok) => {
      if (this.disposed) return false;
      if (ok) {
        if (cleanMph == null && this.pendingTarget?.mph != null) {
          // Incline-only command succeeded during the 2s belt-start window; keep queued startup speed intact.
          this.pendingTarget = { mph: this.pendingTarget.mph, incline: cleanInc ?? this.pendingTarget.incline };
        } else {
          this.pendingTarget = null;
          this.beltMovingSinceMs = 0;
        }
      } else if (opts.retryOnBeltStart !== false && this.ctrl?.status.targetState === 'belt_stopped') {
        this.pendingTarget = { mph: cleanMph, incline: cleanInc };
        this.beltMovingSinceMs = 0;
      }
      return ok;
    });
  }

  /**
   * Automatically retries a belt-stopped initial target once the T101 belt has been moving
   * (`>= 0.45 mph`) for `>= 2.0 s` — fixes starting Armory Fit before pressing Start on the console.
   */
  tickBeltStart(
    beltMoving: boolean,
    running: boolean,
    nowMs = Date.now(),
    onApplied?: (target: { mph: number | null; incline: number | null }) => void,
  ): boolean {
    if (this.disposed || !running || !this.isAutoActive() || !this.pendingTarget || this.retryInFlight) {
      if (!beltMoving) this.beltMovingSinceMs = 0;
      return false;
    }
    if (!beltMoving) {
      this.beltMovingSinceMs = 0;
      return false;
    }
    if (this.beltMovingSinceMs === 0) {
      this.beltMovingSinceMs = nowMs;
      return false;
    }
    if (nowMs - this.beltMovingSinceMs < 2000) return false;
    const tgt = this.pendingTarget;
    this.retryInFlight = true;
    this.ctrl?.resetDedupe();
    void this.applyTarget(tgt.mph, tgt.incline, { immediate: true, force: true, running: true, beltMoving: true }).then((ok) => {
      this.retryInFlight = false;
      if (ok && !this.disposed) {
        if (this.pendingTarget === tgt) this.pendingTarget = null;
        this.beltMovingSinceMs = 0;
        onApplied?.(tgt);
      } else if (!this.disposed) {
        // Back off another 2s before next belt-start retry attempt
        this.beltMovingSinceMs = nowMs;
      }
    });
    return true;
  }

  /** Releases active target chasing safely on pause, finish, discard, mode switch, or unmount. */
  releaseOnPauseOrFinish(): Promise<boolean> {
    this.pendingTarget = null;
    this.beltMovingSinceMs = 0;
    this.retryInFlight = false;
    if (!this.ctrl) return Promise.resolve(false);
    if (!this.ctrl.status.online) {
      this.ctrl.resetDedupe();
      return Promise.resolve(false);
    }
    return this.ctrl.releaseTarget();
  }

  resetDedupe(): void {
    this.pendingTarget = null;
    this.beltMovingSinceMs = 0;
    this.ctrl?.resetDedupe();
  }

  /** Paints the shared `AUTO ON` / `AUTO OFF` / `AUTO · MAN` cockpit pill button. */
  paintPill(btn: HTMLElement | null | undefined): void {
    if (!btn) return;
    const show = this.opts.isEligible() && this.online;
    btn.hidden = !show;
    if (!show) return;
    const enabled = getSettings().autoTreadEnabled;
    const state = this.ctrl?.status.targetState ?? 'idle';
    const isManual = enabled && state === 'manual_override';
    const txt = !enabled ? 'AUTO OFF' : isManual ? 'AUTO · MAN' : 'AUTO ON';
    if (btn.textContent !== txt) btn.textContent = txt;
    btn.classList.toggle('ok', enabled && !isManual);
    btn.classList.toggle('warn', isManual);
    btn.setAttribute('aria-pressed', enabled ? 'true' : 'false');
  }

  /** Toggles global `autoTreadEnabled`, releasing or immediately re-applying the active target. */
  toggleAuto(
    getCurrentTarget?: () => { mph: number | null | undefined; incline?: number | null; beltMoving?: boolean } | null,
    running = false,
  ): boolean {
    if (!this.opts.isEligible()) return getSettings().autoTreadEnabled;
    const next = !getSettings().autoTreadEnabled;
    updateSettings({ autoTreadEnabled: next });
    if (getSettings().haptics) buzz([20]);
    if (!next) {
      void this.releaseOnPauseOrFinish();
    } else if (running) {
      this.resetDedupe();
      const cur = getCurrentTarget?.();
      if (cur) {
        void this.applyTarget(cur.mph, cur.incline, {
          immediate: true,
          force: true,
          running: true,
          beltMoving: cur.beltMoving,
        });
      }
    }
    return next;
  }

  dispose(): void {
    this.disposed = true;
    void this.releaseOnPauseOrFinish();
    this.ctrl?.dispose();
    this.ctrl = null;
  }
}
