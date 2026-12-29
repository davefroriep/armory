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

  /** Sends a speed + optional incline target to the T101 Upper Master when running and Auto-Tread is active. */
  applyTarget(
    mph: number | null | undefined,
    incline?: number | null,
    opts: { immediate?: boolean; force?: boolean; running?: boolean } = {},
  ): Promise<boolean> {
    if (this.disposed || opts.running === false || !this.isAutoActive() || !this.ctrl) {
      return Promise.resolve(false);
    }
    if (mph == null || !Number.isFinite(mph) || mph < 0.4) {
      return Promise.resolve(false);
    }
    return this.ctrl.setTarget(mph, incline ?? null, {
      immediate: opts.immediate,
      force: opts.force,
    });
  }

  /** Releases active target chasing safely on pause, finish, discard, mode switch, or unmount. */
  releaseOnPauseOrFinish(): Promise<boolean> {
    if (!this.ctrl) return Promise.resolve(false);
    if (!this.ctrl.status.online) {
      this.ctrl.resetDedupe();
      return Promise.resolve(false);
    }
    return this.ctrl.releaseTarget();
  }

  resetDedupe(): void {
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
    getCurrentTarget?: () => { mph: number | null | undefined; incline?: number | null } | null,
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
      if (cur) void this.applyTarget(cur.mph, cur.incline, { immediate: true, force: true, running: true });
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
