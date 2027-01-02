// Pure status / formatting helpers for clip cards, badges, and the rep breakdown.

import { isRackClipError, type BuddyJobStatus, type RackAnalyticsSidecar } from '../rackclip';
import type { ClipUploadPhase } from './capture';
import type { UploadQueueSnapshot } from './uploadQueue';

export type BadgeTone = 'busy' | 'wait' | 'ok' | 'err' | 'muted';

export interface ClipBadge {
  label: string;
  tone: BadgeTone;
  /** Optional second line (progress / honest error text). */
  detail?: string;
}

export interface ClipStatusInput {
  local?: {
    phase: ClipUploadPhase;
    queue: UploadQueueSnapshot;
    error?: unknown;
    note?: string | null;
  } | null;
  job?: BuddyJobStatus | null;
  /** `status` string from the session listing when no job view exists (`uploading`, `finalizing`, `error`). */
  serverStatus?: string | null;
  /** Transient poll problem (offline / timeout) — shown instead of a frozen spinner. */
  pollIssue?: string | null;
  now?: number;
}

/** Buddy-facing (no "OptiPlex" jargon) error text. */
export function describeBuddyError(err: unknown): string {
  if (isRackClipError(err)) {
    switch (err.kind) {
      case 'network': return "Can't reach the PhoneClip server — check your connection.";
      case 'timeout': return 'The server took too long to answer.';
      case 'aborted': return 'Cancelled.';
      case 'schema':
      case 'parse': return 'The server sent an unexpected reply.';
      case 'http':
        if (err.status === 410) return 'This session expired (sessions last 7 days).';
        if (err.status === 401 || err.status === 403) return 'This session is no longer valid.';
        if (err.status === 404) return 'Not found on the server (it may have been deleted).';
        if (err.status === 413) return 'Clip is too large for the server.';
        return err.message || `Server error (HTTP ${err.status ?? '?'})`;
      default: return err.message;
    }
  }
  if (err instanceof Error) return err.message;
  return String(err ?? 'Unknown error');
}

export function formatBytes(n: number): string {
  if (!Number.isFinite(n) || n <= 0) return '0 KB';
  if (n < 1024 * 1024) return `${Math.max(1, Math.round(n / 1024))} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

/** `75.4` -> `1:15`. */
export function formatClock(sec: number): string {
  const s = Math.max(0, Math.floor(Number.isFinite(sec) ? sec : 0));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

export const formatSec = (v: number | null | undefined): string =>
  typeof v === 'number' && Number.isFinite(v) ? `${v.toFixed(1)} s` : '–';

export function describeExpiry(expiresAtMs: number, now = Date.now()): string {
  const ms = expiresAtMs - now;
  if (!Number.isFinite(ms) || ms <= 0) return 'expired';
  const h = ms / 3_600_000;
  if (h >= 48) return `${Math.floor(h / 24)} days left`;
  if (h >= 1) return `${Math.floor(h)} h left`;
  return `${Math.max(1, Math.floor(ms / 60_000))} min left`;
}

function uploadDetail(q: UploadQueueSnapshot): string {
  return `${q.acked}/${q.pushed} parts · ${formatBytes(q.uploadedBytes)}`;
}

/** Single source of truth for the per-clip status badge. */
export function describeClipStatus(input: ClipStatusInput): ClipBadge {
  const now = input.now ?? Date.now();
  const local = input.local;
  if (local && local.phase !== 'finalized') {
    const q = local.queue;
    switch (local.phase) {
      case 'recording':
      case 'uploading': {
        if (q.state === 'backoff' || q.state === 'stalled') {
          const wait = q.nextRetryAtMs ? Math.max(0, Math.ceil((q.nextRetryAtMs - now) / 1000)) : 0;
          return {
            label: q.state === 'stalled' ? 'Offline — waiting' : 'Retrying upload',
            tone: 'wait',
            detail: `${describeBuddyError(q.lastError)} Retry in ${wait}s · ${q.pendingCount} part${q.pendingCount === 1 ? '' : 's'} waiting`,
          };
        }
        if (q.state === 'failed') return { label: 'Error', tone: 'err', detail: describeBuddyError(q.lastError) };
        if (local.phase === 'recording') return { label: 'Recording', tone: 'busy', detail: uploadDetail(q) };
        return { label: q.pendingCount ? 'Uploading' : 'Uploaded', tone: 'busy', detail: uploadDetail(q) };
      }
      case 'finalizing':
        return { label: 'Transcoding', tone: 'busy', detail: local.note ?? `${formatBytes(q.uploadedBytes)} uploaded` };
      case 'discarded':
        return { label: 'Discarded', tone: 'muted', ...(local.note ? { detail: local.note } : {}) };
      case 'error':
        return { label: 'Error', tone: 'err', detail: describeBuddyError(local.error) };
    }
  }
  const job = input.job;
  if (job) {
    if (input.pollIssue && job.state !== 'done' && job.state !== 'error') {
      return { label: 'Reconnecting', tone: 'wait', detail: input.pollIssue };
    }
    switch (job.state) {
      case 'queued':
        if (job.deferredForWorkout) return { label: 'Waiting for basement cut (3–8 s)', tone: 'wait' };
        if (typeof job.queuePosition === 'number' && job.queuePosition > 1) return { label: `Queued (#${job.queuePosition})`, tone: 'wait' };
        return { label: 'Queued', tone: 'wait', detail: 'Starting analysis…' };
      case 'running':
        return { label: 'Analyzing (~10–15 s)', tone: 'busy', ...(typeof job.pct === 'number' && job.pct > 0 ? { detail: `${Math.round(job.pct)}%` } : {}) };
      case 'done':
        return { label: 'Ready', tone: 'ok', ...(local?.note ? { detail: local.note } : {}) };
      case 'error':
        return { label: 'Error', tone: 'err', detail: job.error || 'Analysis failed on the server.' };
    }
  }
  if (input.pollIssue) return { label: 'Reconnecting', tone: 'wait', detail: input.pollIssue };
  switch (input.serverStatus) {
    case 'finalizing': return { label: 'Transcoding', tone: 'busy' };
    case 'uploading': return { label: 'Incomplete upload', tone: 'wait', detail: 'This clip never finished uploading.' };
    case 'error': return { label: 'Error', tone: 'err', detail: 'The server could not process this clip.' };
    default: return { label: 'Checking…', tone: 'muted' };
  }
}

export interface RepRow {
  n: number;
  label: string;
  startSec: number;
  endSec: number;
  downSec: number;
  upSec: number;
  pauseSec: number;
  text: string;
}

const fin = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);

/** Tap-to-jump rep pills (`R1 ↓1.2 ↑0.9`), skipping malformed reps. */
export function buildRepRows(a: RackAnalyticsSidecar | null | undefined): RepRow[] {
  if (!a || a.mode !== 'reps' || !Array.isArray(a.reps)) return [];
  return a.reps
    .filter((r) => fin(r.startSec) && fin(r.downSec) && fin(r.upSec))
    .map((r, i) => {
      const pause = fin(r.pauseSec) ? r.pauseSec : 0;
      const n = fin(r.n) ? r.n : i + 1;
      return {
        n,
        label: `R${i + 1}`,
        startSec: Math.max(0, r.startSec),
        endSec: fin(r.endSec) && r.endSec > r.startSec ? r.endSec : r.startSec + r.downSec + r.upSec + pause,
        downSec: r.downSec,
        upSec: r.upSec,
        pauseSec: pause,
        text: `↓${r.downSec.toFixed(1)} ↑${r.upSec.toFixed(1)}${pause >= 0.15 ? ` ⏸${pause.toFixed(1)}` : ''}`,
      };
    });
}

/** One-line set summary — only measured numbers (no uncalibrated velocities / form scores). */
export function summarizeAnalytics(a: RackAnalyticsSidecar | null | undefined): string {
  if (!a) return '';
  if (a.mode === 'hold') return fin(a.workDurSec) ? `Hold · ${a.workDurSec.toFixed(1)} s` : 'Timed hold';
  if (a.mode !== 'reps') return 'No reps detected';
  const parts: string[] = [`${a.detectedReps} rep${a.detectedReps === 1 ? '' : 's'}`];
  if (fin(a.avgDownSec)) parts.push(`avg ↓${a.avgDownSec.toFixed(1)} s`);
  if (fin(a.avgUpSec)) parts.push(`↑${a.avgUpSec.toFixed(1)} s`);
  if (fin(a.slowdownPct) && a.detectedReps >= 2) parts.push(`slowdown ${a.slowdownPct >= 0 ? '+' : ''}${Math.round(a.slowdownPct)}%`);
  return parts.join(' · ');
}

/** Compact pill summary for the seamless set-to-set floating banner (`Air Squat · 3 reps ✓`). */
export function summarizeReadyPill(exName: string | null | undefined, a: RackAnalyticsSidecar | null | undefined): string {
  const name = (exName || '').trim();
  let metric = '';
  if (a?.mode === 'hold') {
    metric = fin(a.workDurSec) ? `Hold · ${a.workDurSec.toFixed(1)} s` : 'Hold';
  } else if (a?.mode === 'reps') {
    metric = `${a.detectedReps} rep${a.detectedReps === 1 ? '' : 's'}`;
  } else {
    metric = 'Ready';
  }
  return name ? `${name} · ${metric} ✓` : `${metric} ✓`;
}

/** Whether the job reached a terminal state. */
export const isJobTerminal = (job: BuddyJobStatus | null | undefined): boolean => !!job && (job.state === 'done' || job.state === 'error');
