// Typed HTTP client for the RackEngine API (`/api/clips/rackengine/*`, alias `/api/rackclip/*`).
//
// ZERO Armory-only imports (shared with the standalone RackClip Buddy Web Beta). Every call has a finite
// timeout, honours an optional caller `AbortSignal`, and fails with a structured `RackClipError` — never a
// silent catch or an `undefined` result.

import {
  validateAnalyticsSidecar,
  validateClipSidecar,
  validateLoadSidecar,
  type RackAnalyticsSidecar,
  type RackClipSidecar,
  type RackEquipment,
  type RackLoadSidecar,
  type RackSourceKind,
  type RackValidation,
} from './types';

export const RACKENGINE_API_PREFIX = '/api/clips/rackengine';
export const RACKCLIP_API_ALIAS_PREFIX = '/api/rackclip';
export const DEFAULT_RACK_TIMEOUT_MS = 8_000;
/** Real GTX 1650 analyze latency is ~4–8 s per 15–45 s clip (holds < 0.2 s); 60 s covers cold ONNX loads. */
export const DEFAULT_RACK_ANALYZE_TIMEOUT_MS = 60_000;

export type RackClipErrorKind =
  | 'config' // bad client options (e.g. missing baseUrl)
  | 'request' // invalid request arguments rejected before any network I/O
  | 'network' // fetch rejected (offline, DNS, CORS, connection refused)
  | 'timeout' // finite client timeout elapsed
  | 'aborted' // caller AbortSignal fired
  | 'http' // non-2xx status or `{ ok: false }` body
  | 'parse' // response body was not valid JSON
  | 'schema'; // response JSON failed the locked RC / RA / RR contract

export class RackClipError extends Error {
  readonly kind: RackClipErrorKind;
  readonly status?: number;
  readonly url?: string;
  readonly issues?: string[];

  constructor(kind: RackClipErrorKind, message: string, extra?: { status?: number; url?: string; issues?: string[]; cause?: unknown }) {
    super(message);
    this.name = 'RackClipError';
    this.kind = kind;
    if (extra?.status !== undefined) this.status = extra.status;
    if (extra?.url !== undefined) this.url = extra.url;
    if (extra?.issues?.length) this.issues = extra.issues;
    if (extra?.cause !== undefined) (this as { cause?: unknown }).cause = extra.cause;
  }
}

export const isRackClipError = (err: unknown): err is RackClipError => err instanceof RackClipError;

/** Short plain-English description for toasts / status lines. */
export function describeRackClipError(err: unknown): string {
  if (!isRackClipError(err)) return err instanceof Error ? err.message : String(err);
  switch (err.kind) {
    case 'timeout': return 'OptiPlex took too long to answer';
    case 'aborted': return 'Request cancelled';
    case 'network': return 'OptiPlex not reachable';
    case 'schema': return `Server reply failed the RackEngine contract (${err.issues?.[0] ?? err.message})`;
    case 'http': return err.message || `Server error (HTTP ${err.status ?? '?'})`;
    default: return err.message;
  }
}

export interface RackClipClientOptions {
  /** OptiPlex origin (`http://192.168.1.152:8766`) or a getter so settings changes apply live. */
  baseUrl: string | (() => string);
  /** `/api/clips/rackengine` (default) or the `/api/rackclip` alias. */
  apiPrefix?: string;
  timeoutMs?: number;
  analyzeTimeoutMs?: number;
  fetchImpl?: typeof fetch;
}

export interface RackCallOptions {
  signal?: AbortSignal;
  timeoutMs?: number;
}

export interface RackBackendInfo {
  name: string;
  kind: string;
  family?: string;
  license?: string;
  role?: string;
  ready: boolean;
  maxBatch?: number;
  [k: string]: unknown;
}

export interface RackModuleDescriptor { name: string; file: string; schema: string; optional?: boolean }

export interface RackHealth {
  ok: true;
  engine: 'RackEngine';
  liveBackend: string;
  nightlyPass2Default: string;
  backends: RackBackendInfo[];
  storage: { adapter: string; root: string; urlPrefix: string };
  stations: { schema?: string; defaultCamera?: string; roiCount?: number; fallbackRoiCount?: number; configFileLoaded?: boolean };
  schemas: Record<'RC' | 'RA' | 'RR', RackModuleDescriptor>;
}

export type RackRoi = [number, number, number, number];

export interface RackStationConfig {
  schema?: string;
  version?: number;
  defaultCamera?: string;
  fallbackCameras?: string[];
  cameras?: Record<string, { name: string; slug?: string; aliases?: string[]; defaultStation?: string; [k: string]: unknown }>;
  stationRois?: Record<string, RackRoi>;
  stationFallbackRois?: Record<string, RackRoi>;
  barTareWeightsLb?: Record<string, number>;
  [k: string]: unknown;
}

export interface RackSchemas {
  ok: true;
  engine: 'RackEngine';
  version: number;
  modules: Record<'RC' | 'RA' | 'RR', RackModuleDescriptor>;
  enums: Record<string, string[]>;
  storageAdapter: { methods: string[]; defaultRoot: string; keyLayout: string };
}

export interface RackAnalyzeRequest {
  storageKey?: string;
  lanUrl?: string;
  fileName?: string;
  clipId?: string;
  sessionId?: string;
  sourceKind?: RackSourceKind;
  camera?: string;
  exId?: string;
  exName?: string;
  /** Armory `ExType` (`weight` | `bodyweight` | `time`) — `time` routes static holds to the < 0.2 s no-GPU path. */
  exType?: string;
  equipment?: RackEquipment;
  setId?: string;
  loggedReps?: number;
  loggedWeightLb?: number;
  zeroRoi?: boolean;
  poseBackend?: string;
  includeBarPath?: boolean;
  includeLoadSeam?: boolean;
  persist?: boolean;
  copyVideoToStore?: boolean;
}

export interface RackAnalyzeResult {
  clip: RackClipSidecar;
  analytics: RackAnalyticsSidecar;
  load: RackLoadSidecar | null;
  urls: Partial<Record<'video' | 'clip' | 'analytics' | 'load', string>>;
}

export interface RackDeleteResult {
  deleted: Record<'clip.mp4' | 'clip.json' | 'analytics.json' | 'load.json', boolean>;
}

type SidecarKind = 'RC' | 'RA' | 'RR';
type SidecarOf<K extends SidecarKind> = K extends 'RC' ? RackClipSidecar : K extends 'RA' ? RackAnalyticsSidecar : RackLoadSidecar;

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v);
const trimSlash = (s: string): string => s.trim().replace(/\/+$/, '');

/** Encodes a storage-relative path segment-by-segment and rejects traversal / empty segments client-side. */
export function encodeStoragePath(relpath: string): string {
  const clean = String(relpath ?? '').replace(/\\/g, '/').replace(/^\/+/, '');
  const parts = clean.split('/');
  if (!clean || parts.some((p) => p === '' || p === '.' || p === '..')) {
    throw new RackClipError('request', `Invalid storage path: ${JSON.stringify(relpath)}`);
  }
  return parts.map((p) => encodeURIComponent(p)).join('/');
}

const validateAnalyzeRequest = (req: RackAnalyzeRequest): void => {
  if (!isObj(req)) throw new RackClipError('request', 'analyze() requires a request object');
  const hasSrc = [req.storageKey, req.lanUrl, req.fileName].some((v) => typeof v === 'string' && v.trim().length > 0);
  if (!hasSrc) throw new RackClipError('request', 'Provide storageKey, lanUrl, or fileName');
  for (const k of ['loggedReps', 'loggedWeightLb'] as const) {
    const v = req[k];
    if (v === undefined) continue;
    if (typeof v !== 'number' || !Number.isFinite(v) || v < 0 || (k === 'loggedReps' && v === 0)) {
      throw new RackClipError('request', `${k} must be a finite number ${k === 'loggedReps' ? '> 0' : '>= 0'}`);
    }
  }
};

const unwrap = <T>(res: RackValidation<T>, label: string, url: string): T => {
  if (res.ok) return res.value;
  throw new RackClipError('schema', `${label} failed contract validation`, { url, issues: res.errors.slice(0, 12) });
};

export class RackClipClient {
  private readonly opts: Required<Omit<RackClipClientOptions, 'fetchImpl'>> & { fetchImpl?: typeof fetch };

  constructor(opts: RackClipClientOptions) {
    if (!opts || (typeof opts.baseUrl !== 'string' && typeof opts.baseUrl !== 'function')) {
      throw new RackClipError('config', 'RackClipClient requires a baseUrl');
    }
    this.opts = {
      baseUrl: opts.baseUrl,
      apiPrefix: trimSlash(opts.apiPrefix ?? RACKENGINE_API_PREFIX) || RACKENGINE_API_PREFIX,
      timeoutMs: opts.timeoutMs ?? DEFAULT_RACK_TIMEOUT_MS,
      analyzeTimeoutMs: opts.analyzeTimeoutMs ?? DEFAULT_RACK_ANALYZE_TIMEOUT_MS,
      ...(opts.fetchImpl ? { fetchImpl: opts.fetchImpl } : {}),
    };
  }

  /** Current origin (no trailing slash). Throws `config` when it is not an http(s) URL. */
  baseUrl(): string {
    const raw = typeof this.opts.baseUrl === 'function' ? this.opts.baseUrl() : this.opts.baseUrl;
    const b = trimSlash(String(raw ?? ''));
    if (!/^https?:\/\//i.test(b)) throw new RackClipError('config', `RackEngine baseUrl must be http(s): ${JSON.stringify(raw)}`);
    return b;
  }

  /** Absolute URL for an API path (`/health`) relative to the configured prefix. */
  apiUrl(path: string): string {
    return `${this.baseUrl()}${this.opts.apiPrefix}${path.startsWith('/') ? '' : '/'}${path}`;
  }

  /** Absolute streaming URL for a storage key (`sessions/<sid>/<cid>/clip.mp4`) — Range-206 MP4 or JSON. */
  fileUrl(storageKey: string): string {
    return this.apiUrl(`/files/${encodeStoragePath(storageKey)}`);
  }

  /** Makes a server-returned relative URL (`/api/clips/rackengine/files/...`, `/clips/...`) absolute. */
  resolveUrl(pathOrUrl: string): string {
    const raw = String(pathOrUrl ?? '').trim();
    if (!raw) return '';
    if (/^https?:\/\//i.test(raw)) return raw;
    return `${this.baseUrl()}${raw.startsWith('/') ? '' : '/'}${raw}`;
  }

  health(o?: RackCallOptions): Promise<RackHealth> {
    return this.getJson('/health', o).then(({ body, url }) => {
      if (body.engine !== 'RackEngine' || !Array.isArray(body.backends) || !isObj(body.schemas)) {
        throw new RackClipError('schema', 'Health reply is not a RackEngine health document', { url });
      }
      return body as unknown as RackHealth;
    });
  }

  stations(o?: RackCallOptions): Promise<RackStationConfig> {
    return this.getJson('/stations', o).then(({ body, url }) => {
      if (!isObj(body.config)) throw new RackClipError('schema', 'Stations reply is missing `config`', { url });
      return body.config as RackStationConfig;
    });
  }

  schemas(o?: RackCallOptions): Promise<RackSchemas> {
    return this.getJson('/schemas', o).then(({ body, url }) => {
      if (body.engine !== 'RackEngine' || !isObj(body.modules) || !isObj(body.enums)) {
        throw new RackClipError('schema', 'Schemas reply is not a RackEngine descriptor', { url });
      }
      return body as unknown as RackSchemas;
    });
  }

  /** `POST /analyze` — validates the returned `RC` + `RA` (+ optional `RR`) against the locked contracts. */
  async analyze(req: RackAnalyzeRequest, o?: RackCallOptions): Promise<RackAnalyzeResult> {
    validateAnalyzeRequest(req);
    const { body, url } = await this.requestJson('/analyze', {
      method: 'POST',
      body: JSON.stringify(req),
      timeoutMs: o?.timeoutMs ?? this.opts.analyzeTimeoutMs,
      ...(o?.signal ? { signal: o.signal } : {}),
    });
    const clip = unwrap(validateClipSidecar(body.clip), 'clip.json (RC)', url);
    const analytics = unwrap(validateAnalyticsSidecar(body.analytics), 'analytics.json (RA)', url);
    const load = body.load == null ? null : unwrap(validateLoadSidecar(body.load), 'load.json (RR)', url);
    const urls: RackAnalyzeResult['urls'] = {};
    if (isObj(body.urls)) {
      for (const k of ['video', 'clip', 'analytics', 'load'] as const) {
        const v = body.urls[k];
        if (typeof v === 'string' && v) urls[k] = v;
      }
    }
    return { clip, analytics, load, urls };
  }

  /** `GET /files/<storageKey>` for a JSON sidecar, validated against its locked contract. */
  async fetchSidecar<K extends SidecarKind>(storageKey: string, kind: K, o?: RackCallOptions): Promise<SidecarOf<K>> {
    const { body, url } = await this.requestJson(`/files/${encodeStoragePath(storageKey)}`, {
      method: 'GET',
      timeoutMs: o?.timeoutMs ?? this.opts.timeoutMs,
      expectOkField: false,
      ...(o?.signal ? { signal: o.signal } : {}),
    });
    const res = kind === 'RC' ? validateClipSidecar(body) : kind === 'RA' ? validateAnalyticsSidecar(body) : validateLoadSidecar(body);
    return unwrap(res as RackValidation<SidecarOf<K>>, `${kind} sidecar`, url);
  }

  /** `DELETE /sessions/<sessionId>/<clipId>` (isolated `rackclip_sessions` store only). */
  async deleteClip(sessionId: string, clipId: string, o?: RackCallOptions): Promise<RackDeleteResult> {
    const seg = (s: string, label: string): string => {
      const v = String(s ?? '').trim();
      if (!v || v === '.' || v === '..' || /[\\/]/.test(v)) throw new RackClipError('request', `Invalid ${label}: ${JSON.stringify(s)}`);
      return encodeURIComponent(v);
    };
    const path = `/sessions/${seg(sessionId, 'sessionId')}/${seg(clipId, 'clipId')}`;
    const { body, url } = await this.requestJson(path, {
      method: 'DELETE',
      timeoutMs: o?.timeoutMs ?? this.opts.timeoutMs,
      ...(o?.signal ? { signal: o.signal } : {}),
    });
    if (!isObj(body.deleted)) throw new RackClipError('schema', 'Delete reply is missing `deleted`', { url });
    const d = body.deleted;
    return {
      deleted: {
        'clip.mp4': d['clip.mp4'] === true,
        'clip.json': d['clip.json'] === true,
        'analytics.json': d['analytics.json'] === true,
        'load.json': d['load.json'] === true,
      },
    };
  }

  // ---------------------------------------------------------------------------

  private getJson(path: string, o?: RackCallOptions): Promise<{ body: Record<string, unknown>; url: string }> {
    return this.requestJson(path, {
      method: 'GET',
      timeoutMs: o?.timeoutMs ?? this.opts.timeoutMs,
      ...(o?.signal ? { signal: o.signal } : {}),
    });
  }

  private async requestJson(
    path: string,
    init: { method: 'GET' | 'POST' | 'DELETE'; body?: string; timeoutMs: number; signal?: AbortSignal; expectOkField?: boolean },
  ): Promise<{ body: Record<string, unknown>; url: string }> {
    const url = this.apiUrl(path);
    const fetchFn = this.opts.fetchImpl ?? (typeof fetch === 'function' ? fetch : undefined);
    if (!fetchFn) throw new RackClipError('config', 'No fetch implementation available', { url });
    if (typeof AbortController === 'undefined') throw new RackClipError('config', 'AbortController unavailable', { url });
    if (init.signal?.aborted) throw new RackClipError('aborted', 'Request cancelled', { url });

    const timeoutMs = Number.isFinite(init.timeoutMs) && init.timeoutMs > 0 ? init.timeoutMs : DEFAULT_RACK_TIMEOUT_MS;
    const ctrl = new AbortController();
    let timedOut = false;
    const timer = setTimeout(() => { timedOut = true; ctrl.abort(); }, timeoutMs);
    const onCallerAbort = (): void => ctrl.abort();
    init.signal?.addEventListener('abort', onCallerAbort, { once: true });

    const failAbort = (cause: unknown): RackClipError => (timedOut
      ? new RackClipError('timeout', `RackEngine request timed out after ${timeoutMs} ms`, { url, cause })
      : new RackClipError('aborted', 'Request cancelled', { url, cause }));

    try {
      let res: Response;
      try {
        res = await fetchFn(url, {
          method: init.method,
          cache: 'no-store',
          signal: ctrl.signal,
          ...(init.body !== undefined ? { body: init.body, headers: { 'Content-Type': 'application/json' } } : {}),
        });
      } catch (err) {
        if (ctrl.signal.aborted) throw failAbort(err);
        throw new RackClipError('network', `OptiPlex not reachable (${err instanceof Error ? err.message : String(err)})`, { url, cause: err });
      }

      let text: string;
      try {
        text = await res.text();
      } catch (err) {
        if (ctrl.signal.aborted) throw failAbort(err);
        throw new RackClipError('network', 'Connection dropped while reading the reply', { url, status: res.status, cause: err });
      }

      let parsed: unknown = undefined;
      let parseErr: unknown = null;
      if (text.trim()) {
        try { parsed = JSON.parse(text); } catch (err) { parseErr = err; }
      }
      const body = isObj(parsed) ? parsed : null;
      const serverMsg = body && typeof body.error === 'string' && body.error.trim() ? body.error.trim() : '';

      if (!res.ok) {
        throw new RackClipError('http', serverMsg || `Server error (HTTP ${res.status})`, { url, status: res.status });
      }
      if (!body) {
        throw new RackClipError('parse', parseErr ? 'Reply was not valid JSON' : 'Reply was empty or not a JSON object', {
          url, status: res.status, ...(parseErr ? { cause: parseErr } : {}),
        });
      }
      if (init.expectOkField !== false && body.ok !== true) {
        throw new RackClipError('http', serverMsg || 'Server reported ok=false', { url, status: res.status });
      }
      return { body, url };
    } finally {
      clearTimeout(timer);
      init.signal?.removeEventListener('abort', onCallerAbort);
    }
  }
}
