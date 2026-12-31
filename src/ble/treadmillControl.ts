import { isNative, nativeHttpJson } from '../native/service';

export const DEFAULT_TREAD_UPPER_URL = 'http://192.168.1.10';
export const TREAD_PRE_RAMP_LEAD_SEC = 5;

export interface PreRampCheckArgs {
  curMph: number | null | undefined;
  nextMph: number | null | undefined;
  curDurationSec: number;
  remainingSec: number;
  waitingOnHr?: boolean;
  leadSec?: number;
}

/**
 * Fires Auto-Tread 5s early ONLY on upward speed transitions (e.g. WALK 3.3 -> JOG 5.5)
 * so the T101 belt reaches jog speed right as the work block starts. Downward transitions
 * (JOG -> WALK / COOL-DOWN) always wait for 0:00 so speed never drops early.
 */
export function shouldPreRampTreadmill(a: PreRampCheckArgs): boolean {
  const lead = a.leadSec ?? TREAD_PRE_RAMP_LEAD_SEC;
  if (a.waitingOnHr) return false;
  if (a.nextMph == null || !Number.isFinite(a.nextMph) || a.nextMph < 0.5) return false;
  const cur = a.curMph != null && Number.isFinite(a.curMph) ? a.curMph : 0;
  if (a.nextMph <= cur + 0.05) return false;
  if (a.curDurationSec < lead + 3) return false;
  return a.remainingSec <= lead && a.remainingSec > 0.15;
}

export type TreadTargetState =
  | 'idle'
  | 'chasing'
  | 'locked'
  | 'manual_override'
  | 'belt_stopped'
  | 'timeout'
  | 'deck_offline';

export interface TreadUpperStatus {
  online: boolean;
  fwRev: string;
  rssi: number | null;
  targetState: TreadTargetState | string;
  targetMph: number | null;
  targetIncline: number | null;
  checkedAt: number;
}

export interface TreadHttpResponse {
  ok: boolean;
  status: number;
  body: string;
}

export type TreadHttpFn = (url: string, method: 'GET' | 'POST', timeoutMs: number) => Promise<TreadHttpResponse>;

export interface TreadmillControllerOptions {
  baseUrl?: () => string;
  debounceMs?: number;
  httpFn?: TreadHttpFn;
  onStatus?: (st: TreadUpperStatus) => void;
}

export interface TreadmillController {
  readonly status: TreadUpperStatus;
  probe(timeoutMs?: number): Promise<TreadUpperStatus>;
  setTarget(
    mph: number | null,
    incline: number | null | undefined,
    opts?: { immediate?: boolean; force?: boolean },
  ): Promise<boolean>;
  releaseTarget(): Promise<boolean>;
  resetDedupe(): void;
  dispose(): void;
}

export function sanitizeTreadUpperUrl(raw?: string | null): string {
  const clean = (raw ?? '').trim().replace(/\/+$/, '');
  return clean || DEFAULT_TREAD_UPPER_URL;
}

export function clampTreadTargetMph(mph: number): number {
  const clamped = Math.max(0.5, Math.min(9.5, mph));
  return Math.round(clamped * 10) / 10;
}

export function clampTreadTargetIncline(incline: number): number {
  const clamped = Math.max(0, Math.min(10, incline));
  return Math.round(clamped * 2) / 2;
}

export function buildTreadTargetUrl(
  baseUrl: string,
  mph: number | null | undefined,
  incline?: number | null,
): string {
  const base = sanitizeTreadUpperUrl(baseUrl);
  const hasMph = mph != null && Number.isFinite(mph) && mph >= 0.4;
  const hasInc = incline != null && Number.isFinite(incline);
  if (hasMph && hasInc) {
    return `${base}/api/target?mph=${clampTreadTargetMph(mph).toFixed(1)}&incline=${clampTreadTargetIncline(incline).toFixed(1)}`;
  }
  if (hasMph) {
    return `${base}/api/target?mph=${clampTreadTargetMph(mph).toFixed(1)}`;
  }
  if (hasInc) {
    return `${base}/api/target?incline=${clampTreadTargetIncline(incline).toFixed(1)}`;
  }
  return `${base}/api/target`;
}

export function buildTreadClearUrl(baseUrl: string): string {
  return `${sanitizeTreadUpperUrl(baseUrl)}/api/target?clear=1`;
}

async function defaultHttp(url: string, method: 'GET' | 'POST', timeoutMs: number): Promise<TreadHttpResponse> {
  if (isNative()) {
    const res = await nativeHttpJson({ url, method, timeoutMs });
    if (!res) return { ok: false, status: 0, body: '' };
    return { ok: res.ok, status: res.status, body: res.body };
  }
  if (typeof fetch === 'undefined') return { ok: false, status: 0, body: '' };
  const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
  const tid = ctrl ? setTimeout(() => ctrl.abort(), timeoutMs) : null;
  try {
    const res = await fetch(url, {
      method,
      cache: 'no-store',
      ...(ctrl ? { signal: ctrl.signal } : {}),
    });
    const body = await res.text().catch(() => '');
    return { ok: res.ok, status: res.status, body };
  } catch {
    return { ok: false, status: 0, body: '' };
  } finally {
    if (tid) clearTimeout(tid);
  }
}

export function createTreadmillController(opts: TreadmillControllerOptions = {}): TreadmillController {
  const getBase = opts.baseUrl ?? (() => DEFAULT_TREAD_UPPER_URL);
  const debounceMs = opts.debounceMs ?? 260;
  const http = opts.httpFn ?? defaultHttp;

  let status: TreadUpperStatus = {
    online: false,
    fwRev: '',
    rssi: null,
    targetState: 'idle',
    targetMph: null,
    targetIncline: null,
    checkedAt: 0,
  };
  let debounceTimer: ReturnType<typeof setTimeout> | null = null;
  let debounceResolve: ((ok: boolean) => void) | null = null;
  let lastSentKey = '';
  let gen = 0;
  let disposed = false;

  const emitStatus = (next: TreadUpperStatus): TreadUpperStatus => {
    status = next;
    opts.onStatus?.(status);
    return status;
  };

  const cancelDebounce = (): void => {
    if (debounceTimer) {
      clearTimeout(debounceTimer);
      debounceTimer = null;
    }
    if (debounceResolve) {
      const resolveSuperseded = debounceResolve;
      debounceResolve = null;
      resolveSuperseded(false);
    }
  };

  const parseStatusBody = (body: string, now: number): TreadUpperStatus | null => {
    try {
      const d = JSON.parse(body) as {
        fw_rev?: unknown;
        rssi?: unknown;
        target?: { state?: unknown; mph?: unknown; incline?: unknown };
      };
      if (!d || typeof d !== 'object' || typeof d.fw_rev !== 'string') return null;
      const t = d.target;
      return {
        online: true,
        fwRev: d.fw_rev,
        rssi: typeof d.rssi === 'number' && Number.isFinite(d.rssi) ? d.rssi : null,
        targetState: typeof t?.state === 'string' ? t.state : 'idle',
        targetMph: typeof t?.mph === 'number' && Number.isFinite(t.mph) ? t.mph : null,
        targetIncline: typeof t?.incline === 'number' && Number.isFinite(t.incline) ? t.incline : null,
        checkedAt: now,
      };
    } catch {
      return null;
    }
  };

  const sendTargetNow = async (
    myGen: number,
    mph: number | null,
    incline: number | null | undefined,
    key: string,
  ): Promise<boolean> => {
    if (disposed || myGen !== gen) return false;
    const url = buildTreadTargetUrl(getBase(), mph, incline);
    const res = await http(url, 'POST', 2200);
    if (disposed || myGen !== gen) return false;
    try {
      const d = JSON.parse(res.body) as {
        state?: unknown;
        mph?: unknown;
        incline?: unknown;
        target?: { state?: unknown; mph?: unknown; incline?: unknown };
      };
      if (d && typeof d === 'object') {
        const tgt = d.target && typeof d.target === 'object' ? d.target : null;
        const parsedState = typeof tgt?.state === 'string'
          ? tgt.state
          : typeof d.state === 'string'
            ? d.state
            : (res.ok ? 'chasing' : status.targetState);
        const hasMphField = tgt ? Object.prototype.hasOwnProperty.call(tgt, 'mph') : Object.prototype.hasOwnProperty.call(d, 'mph');
        const rawMph = tgt && Object.prototype.hasOwnProperty.call(tgt, 'mph') ? tgt.mph : d.mph;
        const parsedMph = typeof rawMph === 'number' && Number.isFinite(rawMph)
          ? rawMph
          : hasMphField && rawMph === null
            ? null
            : (res.ok && mph != null ? clampTreadTargetMph(mph) : status.targetMph);
        const hasIncField = tgt ? Object.prototype.hasOwnProperty.call(tgt, 'incline') : Object.prototype.hasOwnProperty.call(d, 'incline');
        const rawInc = tgt && Object.prototype.hasOwnProperty.call(tgt, 'incline') ? tgt.incline : d.incline;
        const parsedInc = typeof rawInc === 'number' && Number.isFinite(rawInc)
          ? rawInc
          : hasIncField && rawInc === null
            ? null
            : (res.ok && incline != null ? clampTreadTargetIncline(incline) : status.targetIncline);
        emitStatus({
          ...status,
          online: true,
          targetState: parsedState,
          targetMph: parsedMph,
          targetIncline: parsedInc,
          checkedAt: Date.now(),
        });
      }
    } catch {
      // ignore malformed response
    }
    if (!res.ok) return false;
    lastSentKey = key;
    return true;
  };

  return {
    get status(): TreadUpperStatus {
      return status;
    },

    async probe(timeoutMs = 1200): Promise<TreadUpperStatus> {
      const now = Date.now();
      const base = sanitizeTreadUpperUrl(getBase());
      const res = await http(`${base}/api/status`, 'GET', timeoutMs);
      if (disposed) return status;
      if (res.ok) {
        const parsed = parseStatusBody(res.body, now);
        if (parsed) return emitStatus(parsed);
      }
      return emitStatus({
        ...status,
        online: false,
        checkedAt: now,
      });
    },

    setTarget(
      mph: number | null,
      incline: number | null | undefined,
      callOpts: { immediate?: boolean; force?: boolean } = {},
    ): Promise<boolean> {
      if (disposed) return Promise.resolve(false);
      const hasMph = mph != null && Number.isFinite(mph) && mph >= 0.4;
      const hasInc = incline != null && Number.isFinite(incline);
      if (!hasMph && !hasInc) return Promise.resolve(false);
      const cleanMph = hasMph ? clampTreadTargetMph(mph) : null;
      const cleanInc = hasInc ? clampTreadTargetIncline(incline) : null;
      const key = `${cleanMph != null ? cleanMph.toFixed(1) : ''}:${cleanInc != null ? cleanInc.toFixed(1) : ''}`;
      if (!callOpts.force && key === lastSentKey && !debounceTimer) {
        return Promise.resolve(true);
      }
      cancelDebounce();
      const myGen = ++gen;
      if (callOpts.immediate || debounceMs <= 0) {
        return sendTargetNow(myGen, cleanMph, cleanInc, key);
      }
      return new Promise<boolean>((resolve) => {
        debounceResolve = resolve;
        debounceTimer = setTimeout(() => {
          debounceTimer = null;
          debounceResolve = null;
          void sendTargetNow(myGen, cleanMph, cleanInc, key).then(resolve);
        }, debounceMs);
      });
    },

    async releaseTarget(): Promise<boolean> {
      cancelDebounce();
      gen++;
      lastSentKey = '';
      if (disposed) return false;
      const res = await http(buildTreadClearUrl(getBase()), 'POST', 2000);
      if (!disposed && res.ok) {
        emitStatus({
          ...status,
          online: true,
          targetState: 'idle',
          targetMph: null,
          targetIncline: null,
          checkedAt: Date.now(),
        });
      }
      return res.ok;
    },

    resetDedupe(): void {
      cancelDebounce();
      lastSentKey = '';
    },

    dispose(): void {
      disposed = true;
      cancelDebounce();
      gen++;
    },
  };
}
