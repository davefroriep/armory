import { Emitter, sleep } from '../emitter';
import * as nativeService from '../native/service';
import { transport, type DeviceSpec } from './transport';
import { linkStatus } from './telemetry';

export type LinkState = 'unsupported' | 'idle' | 'connecting' | 'connected' | 'lost';

const CONNECT_TIMEOUT_MS = 10000;
const RETRY_BACKOFF_MS = [1500, 3000, 6000, 12000, 20000] as const;
/** A disconnect that never completes (device already gone) must not stall the next attempt. */
const DISCONNECT_WAIT_MS = 1500;
const WATCHDOG_MS = 1000;
/** Let Android finish closing the old GATT client before opening a new one. */
const SETTLE_MS = 400;

/**
 * One BLE peripheral that reconnects by itself, on top of whichever transport is active.
 *
 * Web: `ensure()` silently re-attaches to a device the browser already granted; the first pairing
 * needs one tap (`pair()`). Native (Android app): the stored device id is connected directly.
 *
 * Self-healing:
 *  - failed attempts retry quickly (short timeout, fire-and-forget disconnect) so a bike that just
 *    rebooted (its radio comes up ~15 s after power) is picked up within a couple of seconds;
 *  - a "connected" link that stops delivering data (`isHealthy()`) is torn down and rebuilt;
 *  - `kick()` skips the retry wait (app resumed, chip tapped).
 */
export abstract class BleLink {
  state: LinkState = 'idle';
  deviceName = '';
  readonly changed = new Emitter();
  /** Connect attempts since the last successful connection. */
  attempts = 0;
  lastError = '';
  connectedAt = 0;

  protected id: string | null = null;
  protected wanted = false;
  protected silenceLabel = 'sensor';
  private looping = false;
  private wake: (() => void) | null = null;
  /** Bumped on every attempt / release so disconnect events from an older session are ignored. */
  private gen = 0;
  /** A disconnect still settling; the next connect waits for it (Android reports "Characteristic not found" otherwise). */
  private dropping: Promise<void> | null = null;
  private watchdog: ReturnType<typeof setInterval> | null = null;
  private resumeGraceUntil = 0;
  private retryStep = 0;

  private static readonly instances = new Set<BleLink>();
  private static silenceWired = false;

  constructor(private readonly storeKey: string, protected readonly spec: DeviceSpec) {
    if (!transport.supported()) this.state = 'unsupported';
    BleLink.instances.add(this);
    BleLink.ensureNativeSilenceListener();
  }

  private static ensureNativeSilenceListener(): void {
    if (BleLink.silenceWired) return;
    let subscribe: typeof nativeService.onNativeBleSilence | undefined;
    try {
      subscribe = nativeService.onNativeBleSilence;
    } catch {
      return;
    }
    if (typeof subscribe !== 'function') return;
    BleLink.silenceWired = true;
    subscribe((ev) => {
      const targetId = (ev?.deviceId ?? '').trim();
      const kind = (ev?.kind ?? 'all').toLowerCase();
      for (const link of BleLink.instances) {
        if (!link.wanted) continue;
        const isHr = link.storeKey.includes('polar') || link.storeKey.includes('hr');
        const matches = targetId
          ? link.deviceId === targetId
          : (kind === 'all'
              || (kind === 'hr' && isHr)
              || (kind === 'bike' && !isHr)
              || (!isHr && link.storeKey.includes(kind)));
        if (!matches) continue;
        link.retryStep = 0;
        if (link.connected) {
          if (!link.isHealthy() || Date.now() - link.connectedAt >= 10_000) {
            link.forceReconnect(`Native BLE silence (${link.silenceLabel})`);
          }
        } else {
          link.kick(true);
        }
      }
    });
  }

  protected abstract subscribe(id: string): Promise<void>;

  /** Connected links that return false for too long are treated as dead and reconnected. */
  protected isHealthy(): boolean {
    return true;
  }

  /** Optional lifecycle telemetry hook for subclasses (e.g. Polar H10 forever diagnostics). */
  protected onLinkEvent(_ev: 'connected' | 'disconnected' | 'watchdog_reconnect', _detail?: string): void {}

  protected setState(s: LinkState): void {
    if (this.state === s) return;
    this.state = s;
    if (s === 'connected') {
      this.attempts = 0;
      this.retryStep = 0;
      this.lastError = '';
      this.connectedAt = Date.now();
      this.startWatchdog();
      this.onLinkEvent('connected');
    } else {
      this.stopWatchdog();
    }
    this.changed.emit();
    linkStatus.emit();
  }

  get connected(): boolean {
    return this.state === 'connected';
  }

  get hasDevice(): boolean {
    return this.id != null || localStorage.getItem(this.storeKey) != null;
  }

  get deviceId(): string | null {
    return this.id ?? (typeof localStorage !== 'undefined' ? localStorage.getItem(this.storeKey) : null);
  }

  /** Human-readable status for the HUD ("try 3 · Connection timeout"). */
  diag(): string {
    if (this.state === 'unsupported') return 'Bluetooth is not available here';
    if (this.connected) return '';
    if (!this.hasDevice) return 'Tap the BIKE chip to pair';
    const why = this.lastError ? ` · ${this.lastError.replace(/\.$/, '')}` : '';
    return this.attempts ? `Reconnecting (try ${this.attempts}${why})` : 'Connecting…';
  }

  /** Start (or keep) trying to be connected, without any prompt. */
  async ensure(): Promise<void> {
    if (this.state === 'unsupported') return;
    this.wanted = true;
    if (this.connected || this.looping) return;
    this.retryStep = 0;
    if (!this.id) {
      this.id = await transport.known(this.spec, localStorage.getItem(this.storeKey));
      if (!this.id) {
        this.setState('idle');
        return;
      }
    }
    void this.connectLoop();
  }

  /** Grants a grace period after returning from lock/background so throttled JS timers never false-kill a live link. */
  noteForegroundResume(graceMs = 12_000): void {
    this.resumeGraceUntil = Math.max(this.resumeGraceUntil, Date.now() + Math.max(0, graceMs));
  }

  /** Skip any retry wait and try right now (app came to the foreground, chip tapped), or recover a stalled link. */
  kick(forceHealthCheck = false): void {
    if (this.state === 'unsupported' || !this.wanted) return;
    this.retryStep = 0;
    if (this.connected) {
      const hidden = typeof document !== 'undefined' && document.hidden;
      const inGrace = Date.now() < this.resumeGraceUntil;
      if ((forceHealthCheck || (!hidden && !inGrace)) && !this.isHealthy()) {
        this.forceReconnect(`No data from ${this.silenceLabel}`);
      }
      return;
    }
    if (this.looping) this.wake?.();
    else void this.ensure();
  }

  /** Chooser (web: needs a user gesture). */
  async pair(): Promise<void> {
    if (this.state === 'unsupported') return;
    this.wanted = true;
    const prevId = this.id;
    const id = await transport.pick(this.spec);
    if (!id) return;
    this.gen++;
    this.retryStep = 0;
    this.id = id;
    this.deviceName = transport.name(id);
    localStorage.setItem(this.storeKey, id);
    if (prevId && (prevId !== id || this.connected)) {
      void this.dropLink(prevId);
    }
    if (this.state === 'connected') {
      this.setState('connecting');
    }
    if (this.looping) {
      this.wake?.();
    } else {
      void this.connectLoop();
    }
  }

  /** Stop reconnecting and drop the link (the stored pairing is kept). */
  release(): void {
    this.wanted = false;
    this.gen++;
    this.wake?.();
    if (this.id) void this.dropLink(this.id);
    if (this.state !== 'unsupported') this.setState('idle');
  }

  forget(): void {
    this.release();
    this.id = null;
    localStorage.removeItem(this.storeKey);
  }

  private dropLink(id: string): Promise<void> {
    const p = Promise.race([transport.disconnect(id).catch(() => {}), sleep(DISCONNECT_WAIT_MS)])
      .then(() => sleep(SETTLE_MS))
      .then(() => { if (this.dropping === p) this.dropping = null; });
    this.dropping = p;
    return p;
  }

  private onDrop(gen: number): void {
    if (gen !== this.gen || !this.wanted) return;
    this.retryStep = 0;
    this.onLinkEvent('disconnected', 'gatt_drop');
    this.setState('lost');
    void this.connectLoop();
  };

  protected forceReconnect(reason: string): void {
    this.lastError = reason;
    this.retryStep = 0;
    this.onLinkEvent('watchdog_reconnect', reason);
    const id = this.id;
    this.gen++;
    this.setState('lost');
    if (id) {
      void this.dropLink(id).then(() => {
        if (this.wanted && !this.connected) void this.connectLoop();
      });
    }
  }

  private startWatchdog(): void {
    this.stopWatchdog();
    this.watchdog = setInterval(() => {
      if (!this.connected || !this.wanted) return;
      if (typeof document !== 'undefined' && document.hidden) return;
      if (Date.now() < this.resumeGraceUntil) return;
      if (this.isHealthy()) return;
      // "Connected" but silent while foregrounded: rebuild the link from scratch.
      this.forceReconnect(`No data from ${this.silenceLabel}`);
    }, WATCHDOG_MS);
  }

  private stopWatchdog(): void {
    if (this.watchdog) clearInterval(this.watchdog);
    this.watchdog = null;
  }

  private nap(ms: number): Promise<void> {
    return new Promise<void>((resolve) => {
      const timer = setTimeout(() => { this.wake = null; resolve(); }, ms);
      this.wake = () => {
        clearTimeout(timer);
        this.wake = null;
        resolve();
      };
    });
  }

  private nextRetryDelayMs(): number {
    const base = RETRY_BACKOFF_MS[Math.min(this.retryStep, RETRY_BACKOFF_MS.length - 1)];
    this.retryStep = Math.min(this.retryStep + 1, RETRY_BACKOFF_MS.length - 1);
    const jitter = Math.round(base * (Math.random() * 0.3 - 0.15));
    return Math.max(500, base + jitter);
  }

  private async connectLoop(): Promise<void> {
    if (this.looping) return;
    this.looping = true;
    try {
      while (this.wanted && this.id && this.state !== 'connected') {
        this.setState(this.state === 'lost' ? 'lost' : 'connecting');
        if (this.dropping) await this.dropping;
        if (!this.wanted || !this.id) break;
        const id = this.id;
        this.attempts++;
        const gen = ++this.gen;
        try {
          await transport.connect(id, () => this.onDrop(gen), CONNECT_TIMEOUT_MS);
          if (!this.wanted || gen !== this.gen) {
            await this.dropLink(id);
            if (!this.wanted || !this.id) return;
            continue;
          }
          await this.subscribe(id);
          if (!this.wanted || gen !== this.gen) {
            await this.dropLink(id);
            if (!this.wanted || !this.id) return;
            continue;
          }
          this.deviceName = transport.name(id);
          this.retryStep = 0;
          this.setState('connected');
          return;
        } catch (e) {
          this.lastError = (e as Error)?.message ?? String(e);
          await this.dropLink(id);
          if (!this.wanted) break;
          if (gen !== this.gen) continue;
          this.setState('lost');
          linkStatus.emit();
          await this.nap(this.nextRetryDelayMs());
          console.debug('retry connect', this.constructor.name, e);
        }
      }
    } finally {
      this.looping = false;
    }
  }
}
