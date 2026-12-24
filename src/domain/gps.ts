/** Pure GPS track maths (no Capacitor imports so it is unit-testable in Node). */

export interface GpsFix {
  lat: number;
  lon: number;
  alt: number | null;
  /** Horizontal accuracy in metres. */
  acc: number;
  /** Epoch ms of the fix. */
  ms: number;
  /** Optional native GPS speed in m/s (`>= 0`). */
  spdMs?: number | null;
}

export const M_PER_MILE = 1609.344;
const EARTH_R = 6371008.8;

export function haversineM(a: { lat: number; lon: number }, b: { lat: number; lon: number }): number {
  const rad = Math.PI / 180;
  const dLat = (b.lat - a.lat) * rad;
  const dLon = (b.lon - a.lon) * rad;
  const s = Math.sin(dLat / 2) ** 2 + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dLon / 2) ** 2;
  return 2 * EARTH_R * Math.asin(Math.min(1, Math.sqrt(s)));
}

/** Fixes worse than this (m) are dropped (tunnels, urban canyons, cold start). */
export const MAX_ACCURACY_M = 35;
/** Movement below this (m) from the last anchor is treated as GPS jitter while standing still. */
export const MIN_STEP_M = 4;
/** Implied speeds above this (m/s ≈ 18 mph) are teleports, not rucking. */
export const MAX_SPEED_MS = 8;
/** A fix older than this (ms) is not written into 1 Hz samples. */
export const FIX_STALE_MS = 20_000;

/**
 * Accumulates distance from a stream of fixes with jitter / accuracy / teleport filtering.
 * While not `active` (paused / not started) the anchor follows the user but no distance is added,
 * so walking to the trailhead or pausing at a light never inflates the ruck.
 */
export class TrackAccumulator {
  distM = 0;
  latest: GpsFix | null = null;
  private anchor: GpsFix | null = null;
  active = false;
  /** Fixes accepted (for UI "tracking" state). */
  accepted = 0;
  /** Smoothed instantaneous speed in m/s (for Outdoor Run HUD). */
  speedMs = 0;

  seed(distM: number): void {
    this.distM = Math.max(0, distM);
  }

  /**
   * Toggle active distance recording. Re-anchors cleanly when resuming from pause so
   * indoor GPS drop-outs (e.g. restroom stops) never cause a straight-line teleport jump.
   */
  setActive(on: boolean): void {
    if (on && !this.active) {
      this.anchor = null;
      this.speedMs = 0;
    }
    this.active = on;
  }

  ingest(fix: GpsFix): boolean {
    if (!Number.isFinite(fix.lat) || !Number.isFinite(fix.lon)) return false;
    if (!(fix.acc <= MAX_ACCURACY_M)) return false;
    this.latest = fix;
    this.accepted++;
    const hasNativeSpd = typeof fix.spdMs === 'number' && Number.isFinite(fix.spdMs) && fix.spdMs >= 0 && fix.spdMs <= MAX_SPEED_MS;
    if (hasNativeSpd) {
      this.speedMs = this.speedMs > 0 ? this.speedMs * 0.4 + fix.spdMs! * 0.6 : fix.spdMs!;
    }
    if (!this.anchor || !this.active) {
      this.anchor = fix;
      return true;
    }
    const d = haversineM(this.anchor, fix);
    const dt = Math.max(0.001, (fix.ms - this.anchor.ms) / 1000);
    if (d < Math.max(MIN_STEP_M, fix.acc * 0.25)) {
      if (!hasNativeSpd && dt > 4) this.speedMs = 0;
      return true;
    }
    if (d / dt > MAX_SPEED_MS) return false;
    if (!hasNativeSpd) {
      const inst = d / dt;
      this.speedMs = this.speedMs > 0 ? this.speedMs * 0.4 + inst * 0.6 : inst;
    }
    this.distM += d;
    this.anchor = fix;
    return true;
  }

  /** Position + cumulative distance + instantaneous speed for a 1 Hz sample, or null if no usable fix yet. */
  sample(nowMs: number): { lat: number; lon: number; alt: number | null; dist: number; speedMs: number; fresh: boolean } | null {
    if (!this.latest) return null;
    const fresh = nowMs - this.latest.ms <= FIX_STALE_MS;
    return {
      lat: this.latest.lat,
      lon: this.latest.lon,
      alt: this.latest.alt,
      dist: this.distM,
      speedMs: fresh ? this.speedMs : 0,
      fresh,
    };
  }
}

/** Average pace in seconds per mile, or null until there is a meaningful distance. */
export function paceSecPerMile(elapsedSec: number, distM: number): number | null {
  if (distM < 80 || elapsedSec <= 0) return null;
  return elapsedSec / (distM / M_PER_MILE);
}

export const fmtMiles = (distM: number): string => (distM / M_PER_MILE).toFixed(2);

export function fmtPace(secPerMile: number | null): string {
  if (secPerMile == null || !Number.isFinite(secPerMile) || secPerMile > 3600) return '--:--';
  const s = Math.round(secPerMile);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}
