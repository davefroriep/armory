import { isNative, nativeHttpJson } from '../native/service';
import { getSettings } from '../store/settings';
import { TREADMILL_STALE_MS, live, pushTreadmill, treadmillBleFresh } from './telemetry';

export interface TreadmillLanFailoverOptions {
  url?: string;
  staleMs?: number;
  pollMs?: number;
  timeoutMs?: number;
  fetchFn?: typeof fetch;
}

export interface TreadmillLanFailover {
  start(): void;
  stop(): void;
  pollOnce(now?: number): Promise<boolean>;
  isActive(): boolean;
}

const DEFAULT_POD_URL = 'http://192.168.1.9/api/telemetry';

export function resolveTreadPodUrl(explicitUrl?: string): string {
  if (explicitUrl?.trim()) return explicitUrl.trim();
  const st = getSettings() as { treadPodUrl?: string };
  const raw = typeof st?.treadPodUrl === 'string' ? st.treadPodUrl.trim() : '';
  if (raw) {
    const clean = raw.replace(/\/+$/, '');
    return /\/api\/telemetry$/i.test(clean) ? clean : `${clean}/api/telemetry`;
  }
  return DEFAULT_POD_URL;
}

/**
 * Automatic LAN HTTP failover for the Horizon T101 Pod: stays silent (zero HTTP traffic)
 * whenever FTMS BLE telemetry is fresh, and polls `/api/telemetry` at 1 Hz whenever BLE drops.
 */
export function createTreadmillLanFailover(opts: TreadmillLanFailoverOptions = {}): TreadmillLanFailover {
  const staleMs = opts.staleMs ?? TREADMILL_STALE_MS;
  const pollMs = opts.pollMs ?? 1000;
  const timeoutMs = opts.timeoutMs ?? 900;
  const customFetch = opts.fetchFn;

  let timer: ReturnType<typeof setInterval> | null = null;
  let running = false;
  let inFlight = false;

  const isBleHealthy = (now: number): boolean =>
    staleMs === TREADMILL_STALE_MS ? treadmillBleFresh(now) : now - live.bleBikeAt < staleMs;

  const fetchTelemetryJson = async (url: string): Promise<{
    speed_kmh?: unknown;
    incline_pct?: unknown;
    cadence_spm?: unknown;
  } | null> => {
    if (!customFetch && isNative()) {
      const res = await nativeHttpJson({ url, method: 'GET', timeoutMs });
      if (!res?.ok || !res.body) return null;
      return JSON.parse(res.body) as {
        speed_kmh?: unknown;
        incline_pct?: unknown;
        cadence_spm?: unknown;
      };
    }
    const fn = customFetch ?? (typeof fetch !== 'undefined' ? fetch : undefined);
    if (!fn) return null;
    const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
    const timerId = ctrl ? setTimeout(() => ctrl.abort(), timeoutMs) : null;
    try {
      const res = await fn(url, {
        cache: 'no-store',
        ...(ctrl ? { signal: ctrl.signal } : {}),
      });
      if (!res.ok) return null;
      return (await res.json()) as {
        speed_kmh?: unknown;
        incline_pct?: unknown;
        cadence_spm?: unknown;
      };
    } finally {
      if (timerId) clearTimeout(timerId);
    }
  };

  const pollOnce = async (now = Date.now()): Promise<boolean> => {
    if (!running || inFlight || isBleHealthy(now)) return false;
    inFlight = true;
    try {
      const url = resolveTreadPodUrl(opts.url);
      const d = await fetchTelemetryJson(url);
      if (!d || typeof d.speed_kmh !== 'number' || !Number.isFinite(d.speed_kmh)) return false;
      const inclinePct = typeof d.incline_pct === 'number' && Number.isFinite(d.incline_pct) ? d.incline_pct : 0;
      const cadenceSpm = typeof d.cadence_spm === 'number' && Number.isFinite(d.cadence_spm) ? d.cadence_spm : 0;
      pushTreadmill(
        {
          spdKmh: d.speed_kmh,
          inclinePct,
          cadenceSpm,
          weightKg: getSettings().weightKg ?? undefined,
        },
        Date.now(),
        'lan',
      );
      return true;
    } catch {
      return false;
    } finally {
      inFlight = false;
    }
  };

  return {
    start(): void {
      if (running) return;
      running = true;
      timer = setInterval(() => {
        void pollOnce();
      }, pollMs);
    },
    stop(): void {
      running = false;
      if (timer) {
        clearInterval(timer);
        timer = null;
      }
    },
    pollOnce,
    isActive(): boolean {
      return running;
    },
  };
}
