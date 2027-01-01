import { hrLink } from '../ble/devices';
import { activeBikeLink } from '../ble/sources';
import { linkStatus } from '../ble/telemetry';
import { attachNativeTelemetryTap, isNative, setKeepScreenOn, workoutService } from '../native/service';

export type KeepAliveScreenOwner = 'hud' | 'strength-ui' | 'ruck-ui' | 'hold';
export type KeepAliveWorkoutOwner = 'cardio' | 'strength' | 'ruck' | 'preview';

export interface KeepAliveWorkoutInfo {
  title: string;
  text: string;
  startMs?: number;
  wavBase64?: string;
}

/**
 * Single app-wide workout keep-alive coordinator shared across ALL 5 modalities
 * (AirBike, Spin, Treadmill, Strength Lifting, Indoor & Outdoor Ruck).
 *
 * Ref-counts screen wake-locks and foreground-service owners so leaving one sub-screen
 * or pausing a workout never drops `FLAG_KEEP_SCREEN_ON`, `PARTIAL_WAKE_LOCK`, or
 * `NativeTelemetryTap` while any session or active cockpit remains alive.
 */
class WorkoutKeepAliveController {
  private readonly screenOwners = new Set<KeepAliveScreenOwner>();
  private readonly workoutOwners = new Map<KeepAliveWorkoutOwner, KeepAliveWorkoutInfo>();
  private screenDesired = false;
  private webLock: WakeLockSentinel | null = null;
  private offLinkStatus: (() => void) | null = null;

  hasActiveWorkout(): boolean {
    for (const owner of this.workoutOwners.keys()) {
      if (owner !== 'preview') return true;
    }
    return false;
  }

  hasPreviewKeepAlive(): boolean {
    return this.workoutOwners.has('preview');
  }

  isScreenKeptAwake(): boolean {
    return this.screenOwners.size > 0 || this.hasActiveWorkout();
  }

  private primaryWorkoutInfo(): KeepAliveWorkoutInfo | undefined {
    for (const [owner, info] of this.workoutOwners.entries()) {
      if (owner !== 'preview') return info;
    }
    return this.workoutOwners.get('preview');
  }

  acquireScreen(owner: KeepAliveScreenOwner): void {
    this.screenOwners.add(owner);
    this.syncScreenLock();
  }

  releaseScreen(owner: KeepAliveScreenOwner): void {
    this.screenOwners.delete(owner);
    this.syncScreenLock();
  }

  startWorkout(owner: KeepAliveWorkoutOwner, info: KeepAliveWorkoutInfo): void {
    const hadReal = this.hasActiveWorkout();
    this.workoutOwners.set(owner, info);
    if (owner !== 'preview') this.ensureLinkTapListener();
    this.syncScreenLock();
    if (owner === 'preview' && hadReal) return;
    void workoutService.start(info.title, info.text, info.startMs, info.wavBase64);
    if (owner !== 'preview') void attachNativeTelemetryTap();
  }

  updateWorkout(owner: KeepAliveWorkoutOwner, info: KeepAliveWorkoutInfo): void {
    const prev = this.workoutOwners.get(owner);
    if (!prev) return;
    const merged: KeepAliveWorkoutInfo = {
      ...info,
      startMs: info.startMs !== undefined ? info.startMs : prev.startMs,
    };
    this.workoutOwners.set(owner, merged);
    if (owner === 'preview' && this.hasActiveWorkout()) return;
    void workoutService.update(merged.title, merged.text, merged.startMs);
  }

  endWorkout(owner: KeepAliveWorkoutOwner): void {
    const prevPrimary = this.primaryWorkoutInfo();
    if (!this.workoutOwners.delete(owner)) {
      this.syncScreenLock();
      return;
    }
    if (this.workoutOwners.size === 0) {
      this.offLinkStatus?.();
      this.offLinkStatus = null;
      void workoutService.stop();
    } else {
      if (!this.hasActiveWorkout()) {
        this.offLinkStatus?.();
        this.offLinkStatus = null;
      }
      const next = this.primaryWorkoutInfo();
      if (next && next !== prevPrimary) {
        void workoutService.update(next.title, next.text, next.startMs ?? 0);
      }
    }
    this.syncScreenLock();
  }

  onForegroundResume(): void {
    if (this.isScreenKeptAwake()) {
      if (isNative()) void setKeepScreenOn(true);
      else this.requestWebWakeLock();
    }
    if (this.hasActiveWorkout()) {
      void attachNativeTelemetryTap();
    }
  }

  /** Test-only reset helper. */
  resetForTests(): void {
    this.screenOwners.clear();
    this.workoutOwners.clear();
    this.offLinkStatus?.();
    this.offLinkStatus = null;
    this.screenDesired = false;
    this.webLock = null;
  }

  private ensureLinkTapListener(): void {
    if (this.offLinkStatus) return;
    this.offLinkStatus = linkStatus.on(() => {
      if (!this.hasActiveWorkout() || !isNative()) return;
      if (hrLink.connected || activeBikeLink().connected) {
        void attachNativeTelemetryTap();
      }
    });
  }

  private syncScreenLock(): void {
    const want = this.isScreenKeptAwake();
    if (want) {
      if (!this.screenDesired) {
        this.screenDesired = true;
        if (isNative()) void setKeepScreenOn(true);
        else this.requestWebWakeLock();
      }
    } else if (this.screenDesired) {
      this.screenDesired = false;
      if (isNative()) void setKeepScreenOn(false);
      void this.webLock?.release().catch(() => {});
      this.webLock = null;
    }
  }

  private requestWebWakeLock(): void {
    if (typeof navigator === 'undefined') return;
    void navigator.wakeLock?.request('screen').then((l) => {
      if (this.isScreenKeptAwake()) this.webLock = l;
      else void l.release().catch(() => {});
    }).catch(() => { /* denied */ });
  }
}

export const workoutKeepAlive = new WorkoutKeepAliveController();
