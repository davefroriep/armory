// RackClip Buddy Web Beta — constants + API-origin resolution.
// Isolation invariant: src/buddy/* imports ONLY ./* and ../rackclip/* (enforced by tests/buddy.test.ts).

/** Public HTTPS Funnel origin (required for iOS Safari / Android Chrome `getUserMedia`). */
export const BUDDY_FUNNEL_ORIGIN = 'https://optiplex.tail985e99.ts.net:8443';
/** Path the built Buddy UI is served from (same origin as the Buddy API on :8443 and :8766). */
export const BUDDY_APP_PATH = '/api/rackclip/buddy/app/';
export const BUDDY_PUBLIC_APP_URL = `${BUDDY_FUNNEL_ORIGIN}${BUDDY_APP_PATH}`;

/** MediaRecorder timeslice (1.0–2.0 s window): each slice is uploaded immediately, never accumulated. */
export const RECORDER_TIMESLICE_MS = 1500;
/** ~4.5 Mbps target (4–6 Mbps band) keeps 720p30 lifts crisp while staying far under the 8 MiB chunk cap. */
export const RECORDER_VIDEO_BPS = 4_500_000;
/** Hard recording cap: 120 MiB/clip ÷ ~4.6 Mbps ≈ 210 s, so 180 s leaves margin for VBR spikes. */
export const MAX_RECORDING_SEC = 180;
/** Anything shorter is discarded (no chunks / accidental double-tap). */
export const MIN_CLIP_SEC = 1;
/** Taps closer together than this on Record/Stop are ignored (double-tap spam guard). */
export const MIN_ACTION_GAP_MS = 350;

export interface LocationLike {
  origin: string;
  protocol: string;
  hostname: string;
  port: string;
  pathname: string;
}

/** Normalizes a user-typed origin (`optiplex.x.ts.net:8443`, `http://192.168.1.152:8766/`) or returns null. */
export function normalizeOrigin(raw: string | null | undefined): string | null {
  let s = String(raw ?? '').trim();
  if (!s) return null;
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(s)) s = `https://${s}`;
  try {
    const u = new URL(s);
    if ((u.protocol !== 'http:' && u.protocol !== 'https:') || !u.hostname) return null;
    return u.origin;
  } catch {
    return null;
  }
}

/** True when the page itself is served by the OptiPlex gateway / Funnel (or Vite dev proxy), so the API is same-origin. */
export function isSameOriginApiHost(loc: LocationLike, isDev: boolean): boolean {
  if (!/^https?:$/.test(loc.protocol)) return false;
  if (isDev) return true; // vite.config.ts proxies /api/rackclip/buddy -> OptiPlex :8766
  if (loc.pathname.startsWith('/api/rackclip/buddy/')) return true;
  return loc.port === '8443' || loc.port === '8766';
}

/** Override (settings drawer) > same-origin when served on :8443 / :8766 > public Funnel fallback for static hosts. */
export function resolveApiOrigin(loc: LocationLike, override: string | null | undefined, isDev: boolean): string {
  const o = normalizeOrigin(override);
  if (o) return o;
  if (isSameOriginApiHost(loc, isDev)) return loc.origin;
  return BUDDY_FUNNEL_ORIGIN;
}
