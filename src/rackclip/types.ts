// RackEngine locked sidecar contracts (`RC` clip.json / `RA` analytics.json / `RR` load.json) + runtime validators.
//
// ZERO Armory-only imports: this module is shared verbatim with the standalone RackClip Buddy Web Beta.
// Validators mirror `server/armory_cam/rack_engine.py` (`validate_clip_sidecar`, `validate_analytics_sidecar`,
// `validate_load_sidecar`) and additionally enforce the TypeScript shape of every non-optional field so a
// validated value is always safe to use as its declared type.

export type RackSourceKind = 'dvr' | 'phone_stream' | 'upload' | 'legacy';
export type RackAnalyticsMode = 'reps' | 'hold' | 'none';
export type RackBarPathSource = 'marker' | 'flow' | 'wrist' | 'hip' | 'bar_det';
export type RackLoadStatus = 'ok' | 'shadow' | 'occluded' | 'unsupported' | 'pending';
export type RackEquipment = 'bb' | 'smith' | 'cable' | 'machine' | 'db' | 'bw' | 'other';

export const RACK_CLIP_SCHEMA = 'rackengine.clip.v1' as const;
export const RACK_ANALYTICS_SCHEMA = 'rackengine.analytics.v1' as const;
export const RACK_LOAD_SCHEMA = 'rackengine.load.v1' as const;
export const RACK_SCHEMA_VERSION = 1 as const;
/** Server-side cap (`MAX_BAR_PATH_POINTS`) on `RA.barPath[]` samples. */
export const MAX_BAR_PATH_POINTS = 600;

export const RACK_SOURCE_KINDS: readonly RackSourceKind[] = ['dvr', 'phone_stream', 'upload', 'legacy'];
export const RACK_ANALYTICS_MODES: readonly RackAnalyticsMode[] = ['reps', 'hold', 'none'];
export const RACK_BAR_PATH_SOURCES: readonly RackBarPathSource[] = ['marker', 'flow', 'wrist', 'hip', 'bar_det'];
export const RACK_LOAD_STATUSES: readonly RackLoadStatus[] = ['ok', 'shadow', 'occluded', 'unsupported', 'pending'];
export const RACK_EQUIPMENT: readonly RackEquipment[] = ['bb', 'smith', 'cable', 'machine', 'db', 'bw', 'other'];

/** RC: clip.json (`rackengine.clip.v1`) */
export interface RackClipSidecar {
  schema: 'rackengine.clip.v1';
  v: 1;
  module: 'RC';
  clipId: string;
  sessionId: string;
  createdAtMs: number;
  source: {
    kind: RackSourceKind;
    camera: string;
    station: string | null;
    zeroRoi: boolean;
    poseBackend: string;
  };
  media: {
    fileName: string;
    storageKey: string;
    url: string;
    mime: string;
    bytes: number;
    fps: number;
    width: number;
    height: number;
    durationSec: number;
    hasAudio: boolean;
  };
  window: {
    startMs: number | null;
    endMs: number | null;
    trimStartSec: number;
    trimEndSec: number;
    unrackSec: number | null;
    rerackSec: number | null;
  };
  lift: {
    exId: string;
    exName: string;
    setId: string | null;
    loggedReps: number | null;
    loggedWeightLb: number | null;
    equipment: RackEquipment;
  };
  detection: {
    detector: string;
    confidence: number;
    repCount: number;
    lowRepVerified: boolean;
    failedAttempt: boolean;
    isHold: boolean;
    isUnilateral: boolean;
  };
  sidecars: {
    analyticsKey: string | null;
    loadKey: string | null;
  };
}

/** Normalized [0..1] bar-path sample (<=600 pts, optional on RA `analytics.json`) */
export interface BarPathPoint {
  t: number; // >= 0, seconds from clip start
  x: number; // [0..1] normalized frame width
  y: number; // [0..1] normalized frame height
  conf: number; // [0..1]
  source: RackBarPathSource;
}

export interface RackRep {
  n: number;
  startSec: number;
  turnSec: number;
  endSec: number;
  durSec: number;
  upSec: number;
  downSec: number;
  pauseSec: number;
}

export interface RackUnilateralSide {
  reps: number;
  avgUpSec: number | null;
  avgCycleSec: number | null;
  slowdownPct: number | null;
}

/** RA: analytics.json (`rackengine.analytics.v1`, backward-compatible superset of `ClipAnalytics` in `src/lifts/types.ts`) */
export interface RackAnalyticsSidecar {
  schema?: 'rackengine.analytics.v1';
  v: number;
  module?: 'RA';
  clipId?: string;
  poseBackend?: string;
  clipFile?: string;
  clipMtimeNs?: number; // disk-side cache key emitted by server, stripped in Phone compact sync
  clipSize?: number; // disk-side cache key emitted by server, stripped in Phone compact sync
  clipDurSec?: number;
  exId?: string;
  camera?: string;
  method: string;
  mode: RackAnalyticsMode;
  loggedReps?: number | null;
  detectedReps: number;
  confidence?: number | null;
  firstRepStartSec?: number | null;
  lastRepEndSec?: number | null;
  workDurSec?: number | null;
  avgCycleSec?: number | null;
  avgUpSec?: number | null;
  avgDownSec?: number | null;
  avgPauseSec?: number | null;
  fastestUpSec?: number | null;
  lastUpSec?: number | null;
  slowdownPct?: number | null;
  unilateral?: {
    splitIndex: number;
    sideA: RackUnilateralSide;
    sideB: RackUnilateralSide;
  } | null;
  reps: RackRep[];
  analyzedAtMs: number;
  /** Optional normalized bar path (omitted on `mode: 'hold'` and default compact Phone sync unless requested). */
  barPath?: BarPathPoint[];
}

/** RR: load.json (`rackengine.load.v1`, optional read-only weight-reader seam) */
export interface RackLoadSidecar {
  schema: 'rackengine.load.v1';
  v: 1;
  module: 'RR';
  clipId: string;
  analyzedAtMs: number;
  status: RackLoadStatus;
  readOnly: boolean;
  station: string | null;
  equipment: RackEquipment;
  unit: string;
  barTareLb: number;
  platesPerSideLb: number[];
  totalLb: number | null;
  rawLb: number | null;
  confidence: number;
  method: string;
  loggedWeightLb: number | null;
  mismatchDeltaLb: number | null;
  mismatchFlag: boolean;
  notes: string[];
}

export type RackValidation<T> = { ok: true; value: T; errors: [] } | { ok: false; errors: string[] };

// ---------------------------------------------------------------------------
// Primitive guards (reject bool / NaN / ±Infinity exactly like `_is_finite_number`)
// ---------------------------------------------------------------------------

type Obj = Record<string, unknown>;

export const isFiniteNumber = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);
const isNonNegInt = (v: unknown): v is number => isFiniteNumber(v) && Number.isInteger(v) && v >= 0;
const isObj = (v: unknown): v is Obj => typeof v === 'object' && v !== null && !Array.isArray(v);
const isStr = (v: unknown): v is string => typeof v === 'string';
const isNonEmptyStr = (v: unknown): v is string => typeof v === 'string' && v.trim().length > 0;
const isBool = (v: unknown): v is boolean => typeof v === 'boolean';
const inUnit = (v: number): boolean => v >= 0 && v <= 1;
const oneOf = <T extends string>(list: readonly T[], v: unknown): v is T => typeof v === 'string' && (list as readonly string[]).includes(v);

const done = <T>(errs: string[], doc: unknown): RackValidation<T> =>
  errs.length ? { ok: false, errors: errs } : { ok: true, value: doc as T, errors: [] };

/** `null`/`undefined` allowed, else finite number (optionally `>= 0`). */
const checkOptNum = (errs: string[], label: string, v: unknown, nonNeg = true): void => {
  if (v == null) return;
  if (!isFiniteNumber(v) || (nonNeg && v < 0)) errs.push(`${label} must be a finite number${nonNeg ? ' >= 0' : ''}`);
};

const checkOptStr = (errs: string[], label: string, v: unknown, nullable = false): void => {
  if (v === undefined || (nullable && v === null)) return;
  if (!isStr(v)) errs.push(`${label} must be a string${nullable ? ' or null' : ''}`);
};

// ---------------------------------------------------------------------------
// BarPath
// ---------------------------------------------------------------------------

/** Returns the list of problems with a single bar-path sample (empty = valid). */
export function barPathPointErrors(pt: unknown, label = 'barPath[]'): string[] {
  if (!isObj(pt)) return [`${label} must be an object`];
  const errs: string[] = [];
  for (const k of ['t', 'x', 'y', 'conf'] as const) {
    if (!isFiniteNumber(pt[k])) errs.push(`${label}.${k} must be a finite number`);
  }
  if (isFiniteNumber(pt.t) && pt.t < 0) errs.push(`${label}.t must be >= 0`);
  if (isFiniteNumber(pt.x) && !inUnit(pt.x)) errs.push(`${label}.x must be in [0, 1]`);
  if (isFiniteNumber(pt.y) && !inUnit(pt.y)) errs.push(`${label}.y must be in [0, 1]`);
  if (isFiniteNumber(pt.conf) && !inUnit(pt.conf)) errs.push(`${label}.conf must be in [0, 1]`);
  if (!oneOf(RACK_BAR_PATH_SOURCES, pt.source)) errs.push(`${label}.source invalid: ${JSON.stringify(pt.source)}`);
  return errs;
}

export const isBarPathPoint = (pt: unknown): pt is BarPathPoint => barPathPointErrors(pt).length === 0;

/**
 * Tolerant normalizer for stored / legacy bar paths: drops invalid samples instead of rejecting the
 * whole path, sorts by time, and caps at `MAX_BAR_PATH_POINTS` (uniform decimation).
 */
export function sanitizeBarPath(raw: unknown): { points: BarPathPoint[]; dropped: number } {
  if (!Array.isArray(raw)) return { points: [], dropped: 0 };
  const kept: BarPathPoint[] = [];
  let dropped = 0;
  for (const pt of raw) {
    if (isBarPathPoint(pt)) kept.push({ t: pt.t, x: pt.x, y: pt.y, conf: pt.conf, source: pt.source });
    else dropped += 1;
  }
  let sorted = true;
  for (let i = 1; i < kept.length; i++) {
    if (kept[i].t < kept[i - 1].t) { sorted = false; break; }
  }
  if (!sorted) kept.sort((a, b) => a.t - b.t);
  if (kept.length > MAX_BAR_PATH_POINTS) {
    const step = (kept.length - 1) / (MAX_BAR_PATH_POINTS - 1);
    const out: BarPathPoint[] = [];
    for (let i = 0; i < MAX_BAR_PATH_POINTS; i++) out.push(kept[Math.round(i * step)]);
    dropped += kept.length - out.length;
    return { points: out, dropped };
  }
  return { points: kept, dropped };
}

// ---------------------------------------------------------------------------
// RC — clip.json
// ---------------------------------------------------------------------------

export function validateClipSidecar(doc: unknown): RackValidation<RackClipSidecar> {
  if (!isObj(doc)) return { ok: false, errors: ['clip.json must be a JSON object'] };
  const errs: string[] = [];
  if (doc.schema !== RACK_CLIP_SCHEMA) errs.push(`schema must be '${RACK_CLIP_SCHEMA}'`);
  if (doc.v !== RACK_SCHEMA_VERSION) errs.push(`v must be ${RACK_SCHEMA_VERSION}`);
  if (doc.module !== 'RC') errs.push("module must be 'RC'");
  if (!isNonEmptyStr(doc.clipId)) errs.push('clipId is required');
  if (!isNonEmptyStr(doc.sessionId)) errs.push('sessionId is required');
  if (!isFiniteNumber(doc.createdAtMs) || doc.createdAtMs < 0) errs.push('createdAtMs must be a finite number >= 0');

  const src = doc.source;
  if (!isObj(src) || !oneOf(RACK_SOURCE_KINDS, src.kind)) {
    errs.push(`source.kind must be one of ${RACK_SOURCE_KINDS.join(', ')}`);
  } else {
    if (!isStr(src.camera)) errs.push('source.camera must be a string');
    if (!(src.station === null || isStr(src.station))) errs.push('source.station must be a string or null');
    if (!isBool(src.zeroRoi)) errs.push('source.zeroRoi must be a boolean');
    if (!isStr(src.poseBackend)) errs.push('source.poseBackend must be a string');
  }

  const media = doc.media;
  if (!isObj(media) || !isNonEmptyStr(media.fileName)) {
    errs.push('media.fileName is required');
  } else {
    for (const k of ['bytes', 'width', 'height'] as const) {
      if (!isNonNegInt(media[k])) errs.push(`media.${k} must be an integer >= 0`);
    }
    for (const k of ['fps', 'durationSec'] as const) {
      if (!isFiniteNumber(media[k]) || (media[k] as number) < 0) errs.push(`media.${k} must be a finite number >= 0`);
    }
    for (const k of ['storageKey', 'url', 'mime'] as const) {
      if (!isStr(media[k])) errs.push(`media.${k} must be a string`);
    }
    if (!isBool(media.hasAudio)) errs.push('media.hasAudio must be a boolean');
  }

  const win = doc.window;
  if (!isObj(win)) {
    errs.push('window object is required');
  } else {
    for (const k of ['startMs', 'endMs'] as const) {
      if (win[k] !== null && !isFiniteNumber(win[k])) errs.push(`window.${k} must be a finite number or null`);
    }
    const ts = win.trimStartSec;
    const te = win.trimEndSec;
    if (!isFiniteNumber(ts) || !isFiniteNumber(te)) {
      errs.push('window.trimStartSec and window.trimEndSec must be finite numbers');
    } else if (ts < 0 || te < ts) {
      errs.push('window.trimEndSec must be >= window.trimStartSec >= 0');
    }
    for (const k of ['unrackSec', 'rerackSec'] as const) {
      const v = win[k];
      if (v !== null && (!isFiniteNumber(v) || v < 0)) errs.push(`window.${k} must be a finite number >= 0 or null`);
    }
    if (isFiniteNumber(win.unrackSec) && isFiniteNumber(win.rerackSec) && win.rerackSec < win.unrackSec) {
      errs.push('window.rerackSec must be >= window.unrackSec');
    }
  }

  const lift = doc.lift;
  if (!isObj(lift)) {
    errs.push('lift object is required');
  } else {
    if (!oneOf(RACK_EQUIPMENT, lift.equipment)) errs.push(`lift.equipment must be one of ${RACK_EQUIPMENT.join(', ')}`);
    for (const k of ['loggedReps', 'loggedWeightLb'] as const) {
      const v = lift[k];
      if (v !== null && (!isFiniteNumber(v) || v < 0)) errs.push(`lift.${k} must be a finite number >= 0 or null`);
    }
    if (!isStr(lift.exId)) errs.push('lift.exId must be a string');
    if (!isStr(lift.exName)) errs.push('lift.exName must be a string');
    if (!(lift.setId === null || isStr(lift.setId))) errs.push('lift.setId must be a string or null');
  }

  const det = doc.detection;
  if (!isObj(det)) {
    errs.push('detection object is required');
  } else {
    if (!isFiniteNumber(det.confidence) || !inUnit(det.confidence)) errs.push('detection.confidence must be a finite number in [0, 1]');
    if (!isFiniteNumber(det.repCount) || det.repCount < 0) errs.push('detection.repCount must be a finite number >= 0');
    if (!isStr(det.detector)) errs.push('detection.detector must be a string');
    for (const k of ['lowRepVerified', 'failedAttempt', 'isHold', 'isUnilateral'] as const) {
      if (!isBool(det[k])) errs.push(`detection.${k} must be a boolean`);
    }
  }

  const sc = doc.sidecars;
  if (!isObj(sc)) {
    errs.push('sidecars object is required');
  } else {
    for (const k of ['analyticsKey', 'loadKey'] as const) {
      if (!(sc[k] === null || isStr(sc[k]))) errs.push(`sidecars.${k} must be a string or null`);
    }
  }
  return done<RackClipSidecar>(errs, doc);
}

// ---------------------------------------------------------------------------
// RA — analytics.json (legacy `ClipAnalytics` v1 docs without `schema` are accepted)
// ---------------------------------------------------------------------------

const RA_NON_NEG_KEYS = [
  'clipDurSec', 'loggedReps', 'firstRepStartSec', 'lastRepEndSec', 'workDurSec', 'avgCycleSec',
  'avgUpSec', 'avgDownSec', 'avgPauseSec', 'fastestUpSec', 'lastUpSec',
] as const;

const REP_KEYS = ['n', 'startSec', 'turnSec', 'endSec', 'durSec', 'upSec', 'downSec', 'pauseSec'] as const;

export function validateAnalyticsSidecar(doc: unknown): RackValidation<RackAnalyticsSidecar> {
  if (!isObj(doc)) return { ok: false, errors: ['analytics.json must be a JSON object'] };
  const errs: string[] = [];
  if (!(doc.schema === undefined || doc.schema === null || doc.schema === RACK_ANALYTICS_SCHEMA)) {
    errs.push(`schema must be '${RACK_ANALYTICS_SCHEMA}' (or omitted for legacy v1)`);
  }
  if (!isNonNegInt(doc.v) || doc.v < 1) errs.push('v must be an integer >= 1');
  if (!(doc.module === undefined || doc.module === 'RA')) errs.push("module must be 'RA' when provided");
  if (!oneOf(RACK_ANALYTICS_MODES, doc.mode)) errs.push(`mode must be one of ${RACK_ANALYTICS_MODES.join(', ')}`);
  if (!isStr(doc.method)) errs.push('method must be a string');
  if (!isNonNegInt(doc.detectedReps)) errs.push('detectedReps must be an integer >= 0');
  const conf = doc.confidence;
  if (conf != null && (!isFiniteNumber(conf) || !inUnit(conf))) errs.push('confidence must be a finite number in [0, 1]');
  for (const k of RA_NON_NEG_KEYS) checkOptNum(errs, k, doc[k]);
  checkOptNum(errs, 'slowdownPct', doc.slowdownPct, false);
  checkOptNum(errs, 'clipMtimeNs', doc.clipMtimeNs);
  checkOptNum(errs, 'clipSize', doc.clipSize);
  if (!isFiniteNumber(doc.analyzedAtMs) || doc.analyzedAtMs < 0) errs.push('analyzedAtMs must be a finite number >= 0');
  for (const k of ['clipId', 'poseBackend', 'clipFile', 'exId', 'camera'] as const) checkOptStr(errs, k, doc[k]);

  const reps = doc.reps;
  if (!Array.isArray(reps)) {
    errs.push('reps must be a list');
  } else {
    reps.forEach((r, idx) => {
      if (!isObj(r)) {
        errs.push(`reps[${idx}] must be an object`);
        return;
      }
      for (const k of REP_KEYS) {
        const v = r[k];
        if (!isFiniteNumber(v)) errs.push(`reps[${idx}].${k} must be a finite number`);
        else if (k !== 'n' && v < 0) errs.push(`reps[${idx}].${k} must be >= 0`);
      }
      if (isFiniteNumber(r.startSec) && isFiniteNumber(r.endSec) && r.endSec < r.startSec) {
        errs.push(`reps[${idx}].endSec must be >= reps[${idx}].startSec`);
      }
    });
  }

  const uni = doc.unilateral;
  if (uni != null) {
    if (!isObj(uni) || !isFiniteNumber(uni.splitIndex) || !isObj(uni.sideA) || !isObj(uni.sideB)) {
      errs.push('unilateral must be null or { splitIndex, sideA, sideB }');
    }
  }

  const bp = doc.barPath;
  if (bp !== undefined && bp !== null) {
    if (!Array.isArray(bp)) errs.push('barPath must be a list when provided');
    else {
      if (bp.length > MAX_BAR_PATH_POINTS) errs.push(`barPath must have <= ${MAX_BAR_PATH_POINTS} points`);
      bp.forEach((pt, idx) => errs.push(...barPathPointErrors(pt, `barPath[${idx}]`)));
    }
  }
  return done<RackAnalyticsSidecar>(errs, doc);
}

// ---------------------------------------------------------------------------
// RR — load.json
// ---------------------------------------------------------------------------

export function validateLoadSidecar(doc: unknown): RackValidation<RackLoadSidecar> {
  if (!isObj(doc)) return { ok: false, errors: ['load.json must be a JSON object'] };
  const errs: string[] = [];
  if (doc.schema !== RACK_LOAD_SCHEMA) errs.push(`schema must be '${RACK_LOAD_SCHEMA}'`);
  if (doc.v !== RACK_SCHEMA_VERSION) errs.push(`v must be ${RACK_SCHEMA_VERSION}`);
  if (doc.module !== 'RR') errs.push("module must be 'RR'");
  if (!isNonEmptyStr(doc.clipId)) errs.push('clipId is required');
  if (!isFiniteNumber(doc.analyzedAtMs) || doc.analyzedAtMs < 0) errs.push('analyzedAtMs must be a finite number >= 0');
  if (!oneOf(RACK_LOAD_STATUSES, doc.status)) errs.push(`status must be one of ${RACK_LOAD_STATUSES.join(', ')}`);
  if (!oneOf(RACK_EQUIPMENT, doc.equipment)) errs.push(`equipment must be one of ${RACK_EQUIPMENT.join(', ')}`);
  if (!isFiniteNumber(doc.barTareLb) || doc.barTareLb < 0) errs.push('barTareLb must be a finite number >= 0');
  const plates = doc.platesPerSideLb;
  if (!Array.isArray(plates)) errs.push('platesPerSideLb must be a list');
  else plates.forEach((pv, idx) => {
    if (!isFiniteNumber(pv) || pv <= 0) errs.push(`platesPerSideLb[${idx}] must be a finite number > 0`);
  });
  for (const k of ['totalLb', 'rawLb', 'loggedWeightLb'] as const) {
    const v = doc[k];
    if (v !== null && (!isFiniteNumber(v) || v < 0)) errs.push(`${k} must be a finite number >= 0 or null`);
  }
  if (doc.mismatchDeltaLb !== null && !isFiniteNumber(doc.mismatchDeltaLb)) errs.push('mismatchDeltaLb must be a finite number or null');
  if (!isFiniteNumber(doc.confidence) || !inUnit(doc.confidence)) errs.push('confidence must be a finite number in [0, 1]');
  if (!isBool(doc.readOnly)) errs.push('readOnly must be a boolean');
  if (!isBool(doc.mismatchFlag)) errs.push('mismatchFlag must be a boolean');
  if (!(doc.station === null || isStr(doc.station))) errs.push('station must be a string or null');
  if (!isStr(doc.unit)) errs.push('unit must be a string');
  if (!isStr(doc.method)) errs.push('method must be a string');
  if (!Array.isArray(doc.notes) || !doc.notes.every(isStr)) errs.push('notes must be a list of strings');
  return done<RackLoadSidecar>(errs, doc);
}

// ---------------------------------------------------------------------------
// RR display readiness (pure formatter — UI-agnostic)
// ---------------------------------------------------------------------------

export interface RackLoadReadout {
  /** Short label, e.g. `Read 185 lb` or `Read 185 lb · logged 175`. */
  text: string;
  /** True when the reader confidently disagrees with the logged weight (`mismatchFlag`). */
  mismatch: boolean;
  /** True for shadow-mode reads that should be styled as tentative. */
  tentative: boolean;
}

const fmtLb = (v: number): string => (Math.abs(v - Math.round(v)) < 0.05 ? String(Math.round(v)) : v.toFixed(1));

/**
 * Returns a display readout ONLY when the read-only weight reader produced a usable number
 * (`ok` / `shadow` with `totalLb`). `pending`, `occluded`, and `unsupported` render nothing.
 */
export function formatLoadReadout(rr: RackLoadSidecar | null | undefined): RackLoadReadout | null {
  if (!rr || (rr.status !== 'ok' && rr.status !== 'shadow')) return null;
  if (!isFiniteNumber(rr.totalLb) || rr.totalLb < 0) return null;
  const unit = rr.unit || 'lb';
  const base = `Read ${fmtLb(rr.totalLb)} ${unit}`;
  const mismatch = rr.status === 'ok' && rr.mismatchFlag && isFiniteNumber(rr.loggedWeightLb);
  return {
    text: mismatch ? `${base} · logged ${fmtLb(rr.loggedWeightLb as number)}` : base,
    mismatch,
    tentative: rr.status === 'shadow',
  };
}

// ---------------------------------------------------------------------------
// Buddy Phone-Cam isolated session / chunk upload / async job contracts
// ---------------------------------------------------------------------------

export type BuddyJobState = 'queued' | 'running' | 'done' | 'error';

export const BUDDY_JOB_STATES: readonly BuddyJobState[] = ['queued', 'running', 'done', 'error'];

export interface BuddyLimits {
  maxChunkBytes: number;
  maxClipBytes: number;
  maxChunksPerClip: number;
  maxClipsPerSession: number;
  ttlSec: number;
}

export interface BuddySessionCreated {
  sessionId: string;
  token: string;
  createdAtMs: number;
  expiresAtMs: number;
  ttlSec: number;
  limits: BuddyLimits;
}

export interface BuddyClipCreated {
  sessionId: string;
  clipId: string;
  chunkUrl: string;
  finalizeUrl: string;
  jobUrl: string;
  maxChunkBytes: number;
  maxClipBytes: number;
  maxChunksPerClip: number;
}

export interface BuddyChunkAck {
  sessionId: string;
  clipId: string;
  index: number;
  bytes: number;
  sha256: string;
  duplicate: boolean;
  totalBytes: number;
  chunkCount: number;
}

export type BuddyArtifactUrls = Partial<Record<'video' | 'clip' | 'analytics' | 'load', string>>;

export interface BuddyJobResult {
  clip: RackClipSidecar;
  analytics: RackAnalyticsSidecar;
  load: RackLoadSidecar | null;
  urls: BuddyArtifactUrls;
}

export interface BuddyJobStatus {
  sessionId: string;
  clipId: string;
  state: BuddyJobState;
  deferredForWorkout: boolean;
  queuePosition?: number | null;
  pct?: number;
  createdAtMs?: number;
  startedAtMs?: number | null;
  finishedAtMs?: number | null;
  transcodeCodec?: string | null;
  transcodeMs?: number | null;
  analyzeMs?: number | null;
  result?: BuddyJobResult;
  error?: string | null;
}

export interface BuddyFinalizeResult {
  sessionId: string;
  clipId: string;
  alreadyFinalized: boolean;
  storageKey: string;
  videoUrl: string;
  transcodeCodec?: string;
  transcodeMs?: number;
  job: BuddyJobStatus;
}

export interface BuddySessionClipSummary {
  clipId: string;
  status: string;
  createdAtMs: number;
  mime: string;
  totalBytes: number;
  chunkCount: number;
  clip: RackClipSidecar | null;
  job: BuddyJobStatus | null;
  urls: BuddyArtifactUrls;
}

export interface BuddySessionListing {
  sessionId: string;
  createdAtMs: number;
  expiresAtMs: number;
  label: string;
  limits?: BuddyLimits;
  clips: BuddySessionClipSummary[];
}

export interface BuddyDeleteClipResult {
  sessionId: string;
  clipId: string;
  deleted: {
    'clip.mp4': boolean;
    'clip.json': boolean;
    'analytics.json': boolean;
    'load.json': boolean;
    chunks: number;
  };
}

export function validateBuddyLimits(doc: unknown): RackValidation<BuddyLimits> {
  if (!isObj(doc)) return { ok: false, errors: ['limits must be an object'] };
  const errs: string[] = [];
  for (const k of ['maxChunkBytes', 'maxClipBytes', 'maxChunksPerClip', 'maxClipsPerSession', 'ttlSec'] as const) {
    if (!isNonNegInt(doc[k]) || (doc[k] as number) < 1) errs.push(`limits.${k} must be an integer >= 1`);
  }
  return done<BuddyLimits>(errs, doc);
}

function parseArtifactUrls(raw: unknown): BuddyArtifactUrls {
  const urls: BuddyArtifactUrls = {};
  if (!isObj(raw)) return urls;
  for (const k of ['video', 'clip', 'analytics', 'load'] as const) {
    const v = raw[k];
    if (typeof v === 'string' && v) urls[k] = v;
  }
  return urls;
}

/** Validates a Buddy `/job` reply, including locked `RC`/`RA`/`RR` sidecars when `result` is present. */
export function validateBuddyJobStatus(doc: unknown): RackValidation<BuddyJobStatus> {
  if (!isObj(doc)) return { ok: false, errors: ['Buddy job status must be an object'] };
  const errs: string[] = [];
  if (!isNonEmptyStr(doc.sessionId)) errs.push('sessionId is required');
  if (!isNonEmptyStr(doc.clipId)) errs.push('clipId is required');
  if (!oneOf(BUDDY_JOB_STATES, doc.state)) errs.push(`state must be one of ${BUDDY_JOB_STATES.join(', ')}`);
  if (doc.deferredForWorkout !== undefined && !isBool(doc.deferredForWorkout)) {
    errs.push('deferredForWorkout must be a boolean');
  }
  if (doc.pct !== undefined && (!isFiniteNumber(doc.pct) || doc.pct < 0 || doc.pct > 100)) {
    errs.push('pct must be a finite number in [0, 100]');
  }
  if (doc.queuePosition != null && (!isNonNegInt(doc.queuePosition) || doc.queuePosition < 1)) {
    errs.push('queuePosition must be an integer >= 1 or null');
  }
  for (const k of ['createdAtMs', 'startedAtMs', 'finishedAtMs', 'transcodeMs', 'analyzeMs'] as const) {
    checkOptNum(errs, k, doc[k]);
  }
  checkOptStr(errs, 'transcodeCodec', doc.transcodeCodec, true);
  checkOptStr(errs, 'error', doc.error, true);

  let validatedResult: BuddyJobResult | undefined;
  if (doc.result !== undefined && doc.result !== null) {
    if (!isObj(doc.result)) {
      errs.push('result must be an object when present');
    } else {
      const rc = validateClipSidecar(doc.result.clip);
      if (!rc.ok) errs.push(...rc.errors.map((e) => `result.clip: ${e}`));
      const ra = validateAnalyticsSidecar(doc.result.analytics);
      if (!ra.ok) errs.push(...ra.errors.map((e) => `result.analytics: ${e}`));
      let rrVal: RackLoadSidecar | null = null;
      if (doc.result.load != null) {
        const rr = validateLoadSidecar(doc.result.load);
        if (!rr.ok) errs.push(...rr.errors.map((e) => `result.load: ${e}`));
        else rrVal = rr.value;
      }
      if (rc.ok && ra.ok && (doc.result.load == null || rrVal !== null)) {
        validatedResult = {
          clip: rc.value,
          analytics: ra.value,
          load: rrVal,
          urls: parseArtifactUrls(doc.result.urls),
        };
      }
    }
  }

  if (errs.length) return { ok: false, errors: errs };
  const out: BuddyJobStatus = {
    sessionId: String(doc.sessionId),
    clipId: String(doc.clipId),
    state: doc.state as BuddyJobState,
    deferredForWorkout: Boolean(doc.deferredForWorkout),
    ...(doc.queuePosition !== undefined ? { queuePosition: doc.queuePosition as number | null } : {}),
    ...(doc.pct !== undefined ? { pct: doc.pct as number } : {}),
    ...(doc.createdAtMs !== undefined ? { createdAtMs: doc.createdAtMs as number } : {}),
    ...(doc.startedAtMs !== undefined ? { startedAtMs: doc.startedAtMs as number | null } : {}),
    ...(doc.finishedAtMs !== undefined ? { finishedAtMs: doc.finishedAtMs as number | null } : {}),
    ...(doc.transcodeCodec !== undefined ? { transcodeCodec: doc.transcodeCodec as string | null } : {}),
    ...(doc.transcodeMs !== undefined ? { transcodeMs: doc.transcodeMs as number | null } : {}),
    ...(doc.analyzeMs !== undefined ? { analyzeMs: doc.analyzeMs as number | null } : {}),
    ...(doc.error !== undefined ? { error: doc.error as string | null } : {}),
    ...(validatedResult !== undefined ? { result: validatedResult } : {}),
  };
  return { ok: true, value: out, errors: [] };
}
