import { Capacitor } from '@capacitor/core';
import { Geolocation, type PositionOptions } from '@capacitor/geolocation';
import { TrackAccumulator, type GpsFix } from '../domain/gps';
import { Emitter } from '../emitter';

export type GpsStatus = 'idle' | 'acquiring' | 'tracking' | 'denied' | 'unavailable';

/** Fires on every accepted GPS fix so background recorders stay driven at 1 Hz even without BLE HR. */
export const gpsFix = new Emitter<void>();

interface AndroidWatchOptions extends PositionOptions {
  /** Requested update interval in ms (`@capacitor/geolocation` Android defaults to `timeout` if omitted!). */
  interval?: number;
  /** Fastest allowed update interval in ms (`@capacitor/geolocation` Android defaults to 5000 ms if omitted!). */
  minimumUpdateInterval?: number;
}

/**
 * Live GPS for outdoor ruck. Wraps `@capacitor/geolocation` (native fused location, kept alive by the
 * workout foreground service's `location` type) and feeds `TrackAccumulator`. Falls back to the browser
 * Geolocation API on the web build.
 */
export class GpsTracker {
  readonly track = new TrackAccumulator();
  status: GpsStatus = 'idle';
  private watchId: string | null = null;
  private onStatus: ((s: GpsStatus) => void) | null = null;

  get distM(): number { return this.track.distM; }
  get latest(): GpsFix | null { return this.track.latest; }

  private setStatus(s: GpsStatus): void {
    if (this.status === s) return;
    this.status = s;
    this.onStatus?.(s);
  }

  /** Count distance only while the workout is actually running (re-anchors cleanly on resume). */
  setActive(on: boolean): void { this.track.setActive(on); }
  seed(distM: number): void { this.track.seed(distM); }

  /** Requests permission (once) and starts watching. Resolves with the resulting status. */
  async start(onStatus?: (s: GpsStatus) => void): Promise<GpsStatus> {
    if (onStatus) this.onStatus = onStatus;
    if (this.watchId) {
      this.onStatus?.(this.status);
      return this.status;
    }
    this.setStatus('acquiring');
    try {
      if (Capacitor.isNativePlatform()) {
        let perm = await Geolocation.checkPermissions();
        if (perm.location !== 'granted') perm = await Geolocation.requestPermissions({ permissions: ['location'] });
        if (perm.location !== 'granted') { this.setStatus('denied'); return this.status; }
      }
      const watchOpts: AndroidWatchOptions = {
        enableHighAccuracy: true,
        timeout: 20_000,
        maximumAge: 0,
        interval: 1000,
        minimumUpdateInterval: 1000,
      };
      this.watchId = await Geolocation.watchPosition(
        watchOpts,
        (pos, err) => {
          if (err) {
            if (/denied|permission/i.test(String((err as { message?: string }).message ?? ''))) this.setStatus('denied');
            return;
          }
          if (!pos) return;
          const ok = this.track.ingest({
            lat: pos.coords.latitude,
            lon: pos.coords.longitude,
            alt: pos.coords.altitude ?? null,
            acc: pos.coords.accuracy ?? 999,
            ms: pos.timestamp || Date.now(),
            spdMs: pos.coords.speed ?? null,
          });
          if (ok) {
            this.setStatus('tracking');
            gpsFix.emit();
          }
        },
      );
    } catch {
      this.setStatus(this.status === 'denied' ? 'denied' : 'unavailable');
    }
    return this.status;
  }

  async stop(): Promise<void> {
    const id = this.watchId;
    this.watchId = null;
    this.track.active = false;
    if (id) await Geolocation.clearWatch({ id }).catch(() => {});
    if (this.status === 'tracking' || this.status === 'acquiring') this.setStatus('idle');
  }
}
