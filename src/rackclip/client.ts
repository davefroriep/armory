// Typed HTTP client for the RackEngine API (`/api/clips/rackengine/*`, alias `/api/rackclip/*`).
//
// ZERO Armory-only imports (shared with the standalone RackClip Buddy Web Beta). Every call has a finite
// timeout, honours an optional caller `AbortSignal`, and fails with a structured `RackClipError` — never a
// silent catch or an `undefined` result.

import {
  validateAnalyticsSidecar,
  validateBuddyJobStatus,
  validateBuddyLimits,
  validateClipSidecar,
  validateLoadSidecar,
  type BuddyArtifactUrls,
  type BuddyChunkAck,
  type BuddyClipCreated,
  type BuddyDeleteClipResult,
  type BuddyFinalizeResult,
  type BuddyJobStatus,
  type BuddySessionClipSummary,
  type BuddySessionCreated,
  type BuddySessionListing,
  type RackAnalyticsSidecar,
  type RackClipSidecar,
  type RackEquipment,
  type RackLoadSidecar,
  type RackSourceKind,
  type RackValidation,
} from './types';

export const RACKENGINE_API_PREFIX = '/api/clips/rackengine';
export const RACKCLIP_API_ALIAS_PREFIX = '/api/rackclip';
export const RACKCLIP_BUDDY_API_PREFIX = '/api/rackclip/buddy';
export const DEFAULT_RACK_TIMEOUT_MS = 8_000;
/** Real GTX 1650 analyze latency is ~4–8 s per 15–45 s clip (holds < 0.2 s); 60 s covers cold ONNX loads. */
export const DEFAULT_RACK_ANALYZE_TIMEOUT_MS = 60_000;
export const DEFAULT_BUDDY_CHUNK_TIMEOUT_MS = 30_000;
export const DEFAULT_BUDDY_FINALIZE_TIMEOUT_MS = 120_000;
export const DEFAULT_BUDDY_POLL_INTERVAL_MS = 1_000;
export const DEFAULT_BUDDY_POLL_MAX_WAIT_MS = 180_000;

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
  /** Structured server extras from an error reply (e.g. `missingChunks`, `retryAfterSec`), minus `ok`/`error`. */
  readonly details?: Record<string, unknown>;

  constructor(
    kind: RackClipErrorKind,
    message: string,
    extra?: { status?: number; url?: string; issues?: string[]; details?: Record<string, unknown>; cause?: unknown },
  ) {
    super(message);
    this.name = 'RackClipError';
    this.kind = kind;
    if (extra?.status !== undefined) this.status = extra.status;
    if (extra?.url !== undefined) this.url = extra.url;
    if (extra?.issues?.length) this.issues = extra.issues;
    if (extra?.details && Object.keys(extra.details).length) this.details = extra.details;
    if (extra?.cause !== undefined) (this as { cause?: unknown }).cause = extra.cause;
  }
}

export const isRackClipError = (err: unknown): err is RackClipError => err instanceof RackClipError;

/** Chunk indices the Buddy finalize endpoint reported as missing (`400 { missingChunks }`), else `null`. */
export function rackClipMissingChunks(err: unknown): number[] | null {
  if (!isRackClipError(err) || err.kind !== 'http' || !err.details) return null;
  const raw = err.details.missingChunks;
  if (!Array.isArray(raw)) return null;
  const out = raw.filter((v): v is number => typeof v === 'number' && Number.isInteger(v) && v >= 0);
  return out.length ? [...new Set(out)].sort((a, b) => a - b) : null;
}

/** Server-advised back-off (`429 { retryAfterSec }`) in ms, else `null`. */
export function rackClipRetryAfterMs(err: unknown): number | null {
  if (!isRackClipError(err) || !err.details) return null;
  const v = err.details.retryAfterSec;
  return typeof v === 'number' && Number.isFinite(v) && v >= 0 ? Math.round(v * 1000) : null;
}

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
  /** OptiPlex origin (`http://192.168.1.152:8766` or Tailscale Funnel HTTPS) or a live getter. */
  baseUrl: string | (() => string);
  /** `/api/clips/rackengine` (default) or the `/api/rackclip` alias. */
  apiPrefix?: string;
  /** Buddy isolated API prefix (default `/api/rackclip/buddy`). */
  buddyApiPrefix?: string;
  timeoutMs?: number;
  analyzeTimeoutMs?: number;
  chunkTimeoutMs?: number;
  finalizeTimeoutMs?: number;
  fetchImpl?: typeof fetch;
}

export interface BuddyCreateSessionRequest {
  label?: string;
}

export interface BuddyCreateClipRequest {
  mime?: string;
  exId?: string;
  exName?: string;
  exType?: string;
  equipment?: RackEquipment;
  loggedReps?: number;
  loggedWeightLb?: number;
  poseBackend?: string;
}

export interface BuddyUploadChunkOptions extends RackCallOptions {
  contentType?: string;
  /** Number of automatic retries on transient network/timeout/5xx errors (default 2; chunk PUT is idempotent). */
  retries?: number;
  /** Base exponential backoff delay in ms between retries (default 350 ms). */
  retryDelayMs?: number;
}

export interface BuddyFinalizeClipRequest {
  totalChunks?: number;
  /** Save only chunks `[0, totalChunks)` and discard any stranded past a gap (reload / lost-chunk recovery). */
  truncate?: boolean;
  /** Trim dead lead-in/walkout (`[unrackSec - 0.5s .. rerackSec + 0.5s]`) when confident reps save >= 1.5 s. */
  autoTrim?: boolean;
  mime?: string;
  exId?: string;
  exName?: string;
  exType?: string;
  equipment?: RackEquipment;
  loggedReps?: number;
  loggedWeightLb?: number;
  poseBackend?: string;
}

export interface BuddyPollJobOptions {
  intervalMs?: number;
  maxWaitMs?: number;
  requestTimeoutMs?: number;
  signal?: AbortSignal;
  onUpdate?: (job: BuddyJobStatus) => void;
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

const validateSegment = (raw: string, label: string): string => {
  const v = String(raw ?? '').trim();
  if (!v || v === '.' || v === '..' || /[\\/]/.test(v)) {
    throw new RackClipError('request', `Invalid ${label}: ${JSON.stringify(raw)}`);
  }
  return encodeURIComponent(v);
};

const requireToken = (token: string): string => {
  const t = String(token ?? '').trim();
  if (!t) throw new RackClipError('request', 'Buddy session token is required');
  return t;
};

const rejectArmoryFields = (req: unknown): void => {
  if (!isObj(req)) return;
  for (const k of ['lanUrl', 'fileName', 'lan_url', 'file_name']) {
    if (req[k] !== undefined && req[k] !== null && String(req[k]).trim() !== '') {
      throw new RackClipError('request', `Buddy endpoints do not accept ${k}`);
    }
  }
};

const validateBuddyLiftNumbers = (req: { loggedReps?: number; loggedWeightLb?: number } | undefined): void => {
  if (!req) return;
  for (const k of ['loggedReps', 'loggedWeightLb'] as const) {
    const v = req[k];
    if (v === undefined) continue;
    if (typeof v !== 'number' || !Number.isFinite(v) || v < 0 || (k === 'loggedReps' && v === 0)) {
      throw new RackClipError('request', `${k} must be a finite number ${k === 'loggedReps' ? '> 0' : '>= 0'}`);
    }
  }
};

const isRetryableBuddyChunkError = (err: unknown): boolean => {
  if (!isRackClipError(err)) return false;
  if (err.kind === 'network' || err.kind === 'timeout') return true;
  if (err.kind === 'http' && err.status !== undefined) {
    return err.status === 429 || err.status === 502 || err.status === 503 || err.status === 504;
  }
  return false;
};

const sleepWithAbort = (ms: number, signal?: AbortSignal): Promise<void> =>
  new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new RackClipError('aborted', 'Request cancelled'));
      return;
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', onAbort);
      resolve();
    }, Math.max(0, ms));
    const onAbort = (): void => {
      clearTimeout(timer);
      reject(new RackClipError('aborted', 'Request cancelled'));
    };
    signal?.addEventListener('abort', onAbort, { once: true });
  });

const parseArtifactUrls = (raw: unknown): BuddyArtifactUrls => {
  const urls: BuddyArtifactUrls = {};
  if (!isObj(raw)) return urls;
  for (const k of ['video', 'clip', 'analytics', 'load'] as const) {
    const v = raw[k];
    if (typeof v === 'string' && v) urls[k] = v;
  }
  return urls;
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
      buddyApiPrefix: trimSlash(opts.buddyApiPrefix ?? RACKCLIP_BUDDY_API_PREFIX) || RACKCLIP_BUDDY_API_PREFIX,
      timeoutMs: opts.timeoutMs ?? DEFAULT_RACK_TIMEOUT_MS,
      analyzeTimeoutMs: opts.analyzeTimeoutMs ?? DEFAULT_RACK_ANALYZE_TIMEOUT_MS,
      chunkTimeoutMs: opts.chunkTimeoutMs ?? DEFAULT_BUDDY_CHUNK_TIMEOUT_MS,
      finalizeTimeoutMs: opts.finalizeTimeoutMs ?? DEFAULT_BUDDY_FINALIZE_TIMEOUT_MS,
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

  /** Absolute URL for an isolated Buddy API path (`/sessions`) under `/api/rackclip/buddy`. */
  buddyApiUrl(path: string): string {
    return `${this.baseUrl()}${this.opts.buddyApiPrefix}${path.startsWith('/') ? '' : '/'}${path}`;
  }

  /**
   * Token-aware Buddy media/sidecar URL suitable for `<video src>` Range-206 playback or JSON fetch.
   * Accepts a storage key (`sessions/buddy-.../clip-.../clip.mp4`), a relative server URL
   * (`/api/rackclip/buddy/files/...`), or an absolute http(s) URL.
   */
  buddyFileUrl(pathOrStorageKey: string, token: string): string {
    const tok = requireToken(token);
    const raw = String(pathOrStorageKey ?? '').trim();
    if (!raw) throw new RackClipError('request', 'Buddy file path or storageKey is required');
    let absUrl: string;
    if (/^https?:\/\//i.test(raw)) {
      absUrl = raw;
    } else if (raw.startsWith('/')) {
      const cleanPath = raw.split('?', 1)[0];
      const parts = cleanPath.replace(/^\/+/, '').split('/');
      if (parts.some((p) => p === '' || p === '.' || p === '..')) {
        throw new RackClipError('request', `Invalid Buddy file path: ${JSON.stringify(raw)}`);
      }
      absUrl = `${this.baseUrl()}${raw}`;
    } else {
      absUrl = this.buddyApiUrl(`/files/${encodeStoragePath(raw)}`);
    }
    const u = new URL(absUrl);
    u.searchParams.set('token', tok);
    return u.toString();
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
    const path = `/sessions/${validateSegment(sessionId, 'sessionId')}/${validateSegment(clipId, 'clipId')}`;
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
  // Isolated Buddy Phone-Cam API (`/api/rackclip/buddy/*`)
  // ---------------------------------------------------------------------------

  /** `POST /api/rackclip/buddy/sessions` — mints an unguessable Buddy session + bearer token. */
  async createBuddySession(req?: BuddyCreateSessionRequest, o?: RackCallOptions): Promise<BuddySessionCreated> {
    if (req !== undefined) {
      if (!isObj(req)) throw new RackClipError('request', 'createBuddySession() expects an object');
      rejectArmoryFields(req);
    }
    const { body, url } = await this.requestJsonAbsolute(this.buddyApiUrl('/sessions'), {
      method: 'POST',
      body: JSON.stringify(req ?? {}),
      timeoutMs: o?.timeoutMs ?? this.opts.timeoutMs,
      ...(o?.signal ? { signal: o.signal } : {}),
    });
    if (
      typeof body.sessionId !== 'string' || !body.sessionId.trim() ||
      typeof body.token !== 'string' || !body.token.trim() ||
      typeof body.expiresAtMs !== 'number' || !Number.isFinite(body.expiresAtMs) ||
      typeof body.ttlSec !== 'number' || !Number.isFinite(body.ttlSec)
    ) {
      throw new RackClipError('schema', 'createBuddySession reply missing sessionId/token/expiresAtMs', { url });
    }
    const limits = unwrap(validateBuddyLimits(body.limits), 'buddy limits', url);
    return {
      sessionId: body.sessionId,
      token: body.token,
      createdAtMs: typeof body.createdAtMs === 'number' && Number.isFinite(body.createdAtMs) ? body.createdAtMs : Date.now(),
      expiresAtMs: body.expiresAtMs,
      ttlSec: body.ttlSec,
      limits,
    };
  }

  /** `GET /api/rackclip/buddy/sessions/<sid>` — returns ONLY that session's clips & job states. */
  async listBuddySession(sessionId: string, token: string, o?: RackCallOptions): Promise<BuddySessionListing> {
    const sid = validateSegment(sessionId, 'sessionId');
    const tok = requireToken(token);
    const { body, url } = await this.requestJsonAbsolute(this.buddyApiUrl(`/sessions/${sid}`), {
      method: 'GET',
      headers: { Authorization: `Bearer ${tok}` },
      timeoutMs: o?.timeoutMs ?? this.opts.timeoutMs,
      ...(o?.signal ? { signal: o.signal } : {}),
    });
    if (
      typeof body.sessionId !== 'string' ||
      typeof body.expiresAtMs !== 'number' || !Number.isFinite(body.expiresAtMs) ||
      !Array.isArray(body.clips)
    ) {
      throw new RackClipError('schema', 'listBuddySession reply failed schema validation', { url });
    }
    const clips: BuddySessionClipSummary[] = body.clips.map((raw, idx) => {
      if (!isObj(raw) || typeof raw.clipId !== 'string') {
        throw new RackClipError('schema', `clips[${idx}] must be an object with clipId`, { url });
      }
      const clip = raw.clip == null ? null : unwrap(validateClipSidecar(raw.clip), `clips[${idx}].clip (RC)`, url);
      const job = raw.job == null ? null : unwrap(validateBuddyJobStatus(raw.job), `clips[${idx}].job`, url);
      return {
        clipId: raw.clipId,
        status: typeof raw.status === 'string' ? raw.status : 'uploading',
        createdAtMs: typeof raw.createdAtMs === 'number' && Number.isFinite(raw.createdAtMs) ? raw.createdAtMs : 0,
        mime: typeof raw.mime === 'string' ? raw.mime : '',
        totalBytes: typeof raw.totalBytes === 'number' && Number.isFinite(raw.totalBytes) ? raw.totalBytes : 0,
        chunkCount: typeof raw.chunkCount === 'number' && Number.isFinite(raw.chunkCount) ? raw.chunkCount : 0,
        clip,
        job,
        urls: parseArtifactUrls(raw.urls),
      };
    });
    const limits = body.limits !== undefined ? unwrap(validateBuddyLimits(body.limits), 'buddy limits', url) : undefined;
    return {
      sessionId: body.sessionId,
      createdAtMs: typeof body.createdAtMs === 'number' && Number.isFinite(body.createdAtMs) ? body.createdAtMs : 0,
      expiresAtMs: body.expiresAtMs,
      label: typeof body.label === 'string' ? body.label : '',
      ...(limits ? { limits } : {}),
      clips,
    };
  }

  /** `POST /api/rackclip/buddy/sessions/<sid>/clips` — opens a progressive chunked clip upload. */
  async createBuddyClip(
    sessionId: string,
    token: string,
    req?: BuddyCreateClipRequest,
    o?: RackCallOptions,
  ): Promise<BuddyClipCreated> {
    const sid = validateSegment(sessionId, 'sessionId');
    const tok = requireToken(token);
    if (req !== undefined) {
      if (!isObj(req)) throw new RackClipError('request', 'createBuddyClip() expects an object');
      rejectArmoryFields(req);
      validateBuddyLiftNumbers(req);
    }
    const { body, url } = await this.requestJsonAbsolute(this.buddyApiUrl(`/sessions/${sid}/clips`), {
      method: 'POST',
      headers: { Authorization: `Bearer ${tok}` },
      body: JSON.stringify(req ?? {}),
      timeoutMs: o?.timeoutMs ?? this.opts.timeoutMs,
      ...(o?.signal ? { signal: o.signal } : {}),
    });
    if (
      typeof body.sessionId !== 'string' ||
      typeof body.clipId !== 'string' || !body.clipId.trim() ||
      typeof body.chunkUrl !== 'string' || !body.chunkUrl.trim() ||
      typeof body.maxChunkBytes !== 'number' || !Number.isFinite(body.maxChunkBytes) ||
      typeof body.maxClipBytes !== 'number' || !Number.isFinite(body.maxClipBytes)
    ) {
      throw new RackClipError('schema', 'createBuddyClip reply missing clipId/chunkUrl/caps', { url });
    }
    return {
      sessionId: body.sessionId,
      clipId: body.clipId,
      chunkUrl: body.chunkUrl,
      finalizeUrl: typeof body.finalizeUrl === 'string' ? body.finalizeUrl : '',
      jobUrl: typeof body.jobUrl === 'string' ? body.jobUrl : '',
      maxChunkBytes: body.maxChunkBytes,
      maxClipBytes: body.maxClipBytes,
      maxChunksPerClip: typeof body.maxChunksPerClip === 'number' && Number.isFinite(body.maxChunksPerClip) ? body.maxChunksPerClip : 300,
    };
  }

  /**
   * `PUT /api/rackclip/buddy/sessions/<sid>/clips/<cid>/chunks/<n>` — idempotent binary chunk upload
   * with automatic retry on transient network/timeout/5xx errors and full `AbortSignal` support.
   */
  async uploadBuddyChunk(
    sessionId: string,
    token: string,
    clipId: string,
    chunkIndex: number,
    data: Blob | ArrayBuffer | Uint8Array,
    o?: BuddyUploadChunkOptions,
  ): Promise<BuddyChunkAck> {
    const sid = validateSegment(sessionId, 'sessionId');
    const tok = requireToken(token);
    const cid = validateSegment(clipId, 'clipId');
    if (typeof chunkIndex !== 'number' || !Number.isInteger(chunkIndex) || chunkIndex < 0) {
      throw new RackClipError('request', `chunkIndex must be an integer >= 0 (got ${JSON.stringify(chunkIndex)})`);
    }
    const byteLen = data instanceof Uint8Array
      ? data.byteLength
      : data instanceof ArrayBuffer
        ? data.byteLength
        : typeof Blob !== 'undefined' && data instanceof Blob
          ? data.size
          : -1;
    if (byteLen <= 0) {
      throw new RackClipError('request', 'uploadBuddyChunk requires non-empty Blob, ArrayBuffer, or Uint8Array');
    }

    const contentType = o?.contentType
      || (typeof Blob !== 'undefined' && data instanceof Blob && data.type ? data.type : 'application/octet-stream');
    const bodyPayload: BodyInit = data instanceof Uint8Array
      ? (data.buffer instanceof ArrayBuffer ? new Uint8Array(data.buffer, data.byteOffset, data.byteLength) : new Uint8Array(data))
      : data;
    const url = this.buddyApiUrl(`/sessions/${sid}/clips/${cid}/chunks/${chunkIndex}`);
    const maxRetries = Math.max(0, Math.min(5, Math.floor(o?.retries ?? 2)));
    const baseDelayMs = Math.max(0, o?.retryDelayMs ?? 350);

    let lastErr: unknown = null;
    for (let attempt = 0; attempt <= maxRetries; attempt++) {
      if (o?.signal?.aborted) throw new RackClipError('aborted', 'Request cancelled', { url });
      try {
        const { body } = await this.requestJsonAbsolute(url, {
          method: 'PUT',
          headers: {
            Authorization: `Bearer ${tok}`,
            'Content-Type': contentType,
          },
          body: bodyPayload,
          timeoutMs: o?.timeoutMs ?? this.opts.chunkTimeoutMs,
          ...(o?.signal ? { signal: o.signal } : {}),
        });
        if (
          typeof body.clipId !== 'string' ||
          typeof body.index !== 'number' ||
          typeof body.bytes !== 'number' ||
          typeof body.sha256 !== 'string'
        ) {
          throw new RackClipError('schema', 'uploadBuddyChunk reply failed schema validation', { url });
        }
        return {
          sessionId: typeof body.sessionId === 'string' ? body.sessionId : sessionId,
          clipId: body.clipId,
          index: body.index,
          bytes: body.bytes,
          sha256: body.sha256,
          duplicate: body.duplicate === true,
          totalBytes: typeof body.totalBytes === 'number' && Number.isFinite(body.totalBytes) ? body.totalBytes : body.bytes,
          chunkCount: typeof body.chunkCount === 'number' && Number.isFinite(body.chunkCount) ? body.chunkCount : chunkIndex + 1,
        };
      } catch (err) {
        lastErr = err;
        if (attempt >= maxRetries || !isRetryableBuddyChunkError(err)) throw err;
        const delayMs = Math.min(4_000, baseDelayMs * Math.pow(2, attempt));
        await sleepWithAbort(delayMs, o?.signal);
      }
    }
    throw lastErr;
  }

  /** `POST /api/rackclip/buddy/sessions/<sid>/clips/<cid>/finalize` — transcodes chunks & enqueues analysis. */
  async finalizeBuddyClip(
    sessionId: string,
    token: string,
    clipId: string,
    req?: BuddyFinalizeClipRequest,
    o?: RackCallOptions,
  ): Promise<BuddyFinalizeResult> {
    const sid = validateSegment(sessionId, 'sessionId');
    const tok = requireToken(token);
    const cid = validateSegment(clipId, 'clipId');
    if (req !== undefined) {
      if (!isObj(req)) throw new RackClipError('request', 'finalizeBuddyClip() expects an object');
      rejectArmoryFields(req);
      validateBuddyLiftNumbers(req);
      if (req.totalChunks !== undefined && (typeof req.totalChunks !== 'number' || !Number.isInteger(req.totalChunks) || req.totalChunks < 1)) {
        throw new RackClipError('request', 'totalChunks must be an integer >= 1');
      }
      if (req.truncate !== undefined && typeof req.truncate !== 'boolean') {
        throw new RackClipError('request', 'truncate must be a boolean');
      }
      if (req.autoTrim !== undefined && typeof req.autoTrim !== 'boolean') {
        throw new RackClipError('request', 'autoTrim must be a boolean');
      }
    }
    const { body, url } = await this.requestJsonAbsolute(this.buddyApiUrl(`/sessions/${sid}/clips/${cid}/finalize`), {
      method: 'POST',
      headers: { Authorization: `Bearer ${tok}` },
      body: JSON.stringify(req ?? {}),
      timeoutMs: o?.timeoutMs ?? this.opts.finalizeTimeoutMs,
      ...(o?.signal ? { signal: o.signal } : {}),
    });
    const job = unwrap(validateBuddyJobStatus(body.job), 'finalize job', url);
    if (typeof body.storageKey !== 'string' || typeof body.videoUrl !== 'string') {
      throw new RackClipError('schema', 'finalizeBuddyClip reply missing storageKey/videoUrl', { url });
    }
    return {
      sessionId: typeof body.sessionId === 'string' ? body.sessionId : sessionId,
      clipId: typeof body.clipId === 'string' ? body.clipId : clipId,
      alreadyFinalized: body.alreadyFinalized === true,
      storageKey: body.storageKey,
      videoUrl: body.videoUrl,
      ...(typeof body.transcodeCodec === 'string' ? { transcodeCodec: body.transcodeCodec } : {}),
      ...(typeof body.transcodeMs === 'number' && Number.isFinite(body.transcodeMs) ? { transcodeMs: body.transcodeMs } : {}),
      job,
    };
  }

  /** `GET /api/rackclip/buddy/sessions/<sid>/clips/<cid>/job` — validates state & any `RC`/`RA`/`RR` result. */
  async getBuddyJob(
    sessionId: string,
    token: string,
    clipId: string,
    o?: RackCallOptions,
  ): Promise<BuddyJobStatus> {
    const sid = validateSegment(sessionId, 'sessionId');
    const tok = requireToken(token);
    const cid = validateSegment(clipId, 'clipId');
    const { body, url } = await this.requestJsonAbsolute(this.buddyApiUrl(`/sessions/${sid}/clips/${cid}/job`), {
      method: 'GET',
      headers: { Authorization: `Bearer ${tok}` },
      timeoutMs: o?.timeoutMs ?? this.opts.timeoutMs,
      ...(o?.signal ? { signal: o.signal } : {}),
    });
    return unwrap(validateBuddyJobStatus(body), 'buddy job', url);
  }

  /** Bounded polling helper over `getBuddyJob()` with live status callback and immediate `AbortSignal` wakeup. */
  async pollBuddyJob(
    sessionId: string,
    token: string,
    clipId: string,
    o?: BuddyPollJobOptions,
  ): Promise<BuddyJobStatus> {
    // Validate inputs upfront before entering poll loop
    validateSegment(sessionId, 'sessionId');
    requireToken(token);
    validateSegment(clipId, 'clipId');
    const intervalMs = Math.max(50, o?.intervalMs ?? DEFAULT_BUDDY_POLL_INTERVAL_MS);
    const maxWaitMs = Math.max(100, o?.maxWaitMs ?? DEFAULT_BUDDY_POLL_MAX_WAIT_MS);
    const deadline = Date.now() + maxWaitMs;

    while (true) {
      if (o?.signal?.aborted) throw new RackClipError('aborted', 'Polling cancelled');
      const remainingMs = deadline - Date.now();
      if (remainingMs <= 0) {
        throw new RackClipError('timeout', `Buddy job polling timed out after ${maxWaitMs} ms`);
      }
      const reqTimeout = Math.min(o?.requestTimeoutMs ?? this.opts.timeoutMs, remainingMs);
      const job = await this.getBuddyJob(sessionId, token, clipId, {
        timeoutMs: Math.max(100, reqTimeout),
        ...(o?.signal ? { signal: o.signal } : {}),
      });
      o?.onUpdate?.(job);
      if (job.state === 'done' || job.state === 'error') {
        return job;
      }
      const sleepMs = Math.min(intervalMs, deadline - Date.now());
      if (sleepMs <= 0) {
        throw new RackClipError('timeout', `Buddy job polling timed out after ${maxWaitMs} ms`);
      }
      await sleepWithAbort(sleepMs, o?.signal);
    }
  }

  /** `DELETE /api/rackclip/buddy/sessions/<sid>/clips/<cid>` — deletes clip, sidecars, and leftover chunks. */
  async deleteBuddyClip(
    sessionId: string,
    token: string,
    clipId: string,
    o?: RackCallOptions,
  ): Promise<BuddyDeleteClipResult> {
    const sid = validateSegment(sessionId, 'sessionId');
    const tok = requireToken(token);
    const cid = validateSegment(clipId, 'clipId');
    const { body, url } = await this.requestJsonAbsolute(this.buddyApiUrl(`/sessions/${sid}/clips/${cid}`), {
      method: 'DELETE',
      headers: { Authorization: `Bearer ${tok}` },
      timeoutMs: o?.timeoutMs ?? this.opts.timeoutMs,
      ...(o?.signal ? { signal: o.signal } : {}),
    });
    if (!isObj(body.deleted)) throw new RackClipError('schema', 'deleteBuddyClip reply is missing `deleted`', { url });
    const d = body.deleted;
    return {
      sessionId: typeof body.sessionId === 'string' ? body.sessionId : sessionId,
      clipId: typeof body.clipId === 'string' ? body.clipId : clipId,
      deleted: {
        'clip.mp4': d['clip.mp4'] === true,
        'clip.json': d['clip.json'] === true,
        'analytics.json': d['analytics.json'] === true,
        'load.json': d['load.json'] === true,
        chunks: typeof d.chunks === 'number' && Number.isFinite(d.chunks) ? d.chunks : 0,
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

  private requestJson(
    path: string,
    init: { method: 'GET' | 'POST' | 'DELETE'; body?: string; timeoutMs: number; signal?: AbortSignal; expectOkField?: boolean },
  ): Promise<{ body: Record<string, unknown>; url: string }> {
    return this.requestJsonAbsolute(this.apiUrl(path), init);
  }

  private async requestJsonAbsolute(
    url: string,
    init: {
      method: 'GET' | 'POST' | 'PUT' | 'DELETE';
      body?: BodyInit;
      headers?: Record<string, string>;
      timeoutMs: number;
      signal?: AbortSignal;
      expectOkField?: boolean;
    },
  ): Promise<{ body: Record<string, unknown>; url: string }> {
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

    const mergedHeaders: Record<string, string> = { ...(init.headers ?? {}) };
    if (typeof init.body === 'string' && !Object.keys(mergedHeaders).some((k) => k.toLowerCase() === 'content-type')) {
      mergedHeaders['Content-Type'] = 'application/json';
    }
    const hasHeaders = Object.keys(mergedHeaders).length > 0;

    try {
      let res: Response;
      try {
        res = await fetchFn(url, {
          method: init.method,
          cache: 'no-store',
          signal: ctrl.signal,
          ...(init.body !== undefined ? { body: init.body } : {}),
          ...(hasHeaders ? { headers: mergedHeaders } : {}),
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
      const errDetails = (): Record<string, unknown> | undefined => {
        if (!body) return undefined;
        const { ok: _ok, error: _error, ...rest } = body;
        return Object.keys(rest).length ? rest : undefined;
      };

      if (!res.ok) {
        const details = errDetails();
        throw new RackClipError('http', serverMsg || `Server error (HTTP ${res.status})`, {
          url, status: res.status, ...(details ? { details } : {}),
        });
      }
      if (!body) {
        throw new RackClipError('parse', parseErr ? 'Reply was not valid JSON' : 'Reply was empty or not a JSON object', {
          url, status: res.status, ...(parseErr ? { cause: parseErr } : {}),
        });
      }
      if (init.expectOkField !== false && body.ok !== true) {
        const details = errDetails();
        throw new RackClipError('http', serverMsg || 'Server reported ok=false', {
          url, status: res.status, ...(details ? { details } : {}),
        });
      }
      return { body, url };
    } finally {
      clearTimeout(timer);
      init.signal?.removeEventListener('abort', onCallerAbort);
    }
  }
}
