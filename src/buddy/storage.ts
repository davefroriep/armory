// RackClip Buddy local persistence — ONLY `rackclip.buddy.*` localStorage keys.
// Never touches Armory Fit's IndexedDB or any Armory localStorage key (enforced by tests/buddy.test.ts).

import type { RackEquipment } from '../rackclip';

export const BUDDY_STORAGE_PREFIX = 'rackclip.buddy.';
export const SESSION_KEY = 'rackclip.buddy.session.v1';
export const PENDING_KEY = 'rackclip.buddy.pending.v1';
export const PREFS_KEY = 'rackclip.buddy.prefs.v1';
/** Treat a session as expired this long before the server TTL so a recording never starts on a dying token. */
export const SESSION_EXPIRY_MARGIN_MS = 5 * 60_000;
/** Pending upload-recovery records older than this are dropped (server TTL is 7 days anyway). */
export const PENDING_MAX_AGE_MS = 7 * 86_400_000;

const SESSION_ID_RE = /^buddy-[A-Za-z0-9_-]{12,64}$/;
const CLIP_ID_RE = /^clip-[A-Za-z0-9_-]{8,64}$/;

export interface KVStore {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

export interface StoredSession {
  sessionId: string;
  token: string;
  createdAtMs: number;
  expiresAtMs: number;
  label: string;
  /** API origin the session was minted on — a session is only valid against that server. */
  apiOrigin: string;
}

export interface ClipTags {
  exId?: string;
  exName?: string;
  exType?: string;
  equipment?: RackEquipment;
}

/** In-flight upload recovery metadata (no media bytes are ever stored locally). */
export interface PendingClip {
  sessionId: string;
  clipId: string;
  mime: string;
  /** Chunks handed to the upload queue so far. */
  recordedChunks: number;
  /** Contiguous chunks the server has acknowledged. */
  ackedChunks: number;
  /** Recorder stopped cleanly (final chunk pushed). */
  stopped: boolean;
  durationSec: number;
  startedAtMs: number;
  updatedAtMs: number;
  autoTrim?: boolean;
  tags?: ClipTags;
}

export type FormatPref = 'auto' | 'mp4' | 'webm';

export interface BuddyPrefs {
  displayName: string;
  apiOriginOverride: string;
  pathOn: boolean;
  autoTrim: boolean;
  speed: 0.5 | 1;
  format: FormatPref;
  liftTag: string;
  equipmentTag: string;
  facing: 'environment' | 'user';
}

export const DEFAULT_PREFS: BuddyPrefs = {
  displayName: '',
  apiOriginOverride: '',
  pathOn: true,
  autoTrim: true,
  speed: 1,
  format: 'auto',
  liftTag: '',
  equipmentTag: '',
  facing: 'environment',
};

export type SessionLoadReason = 'ok' | 'none' | 'expired' | 'origin' | 'corrupt';

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v);
const finite = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);

/** In-memory fallback (Safari private mode / storage disabled) so the app still works for this tab. */
export class MemoryKV implements KVStore {
  private readonly m = new Map<string, string>();
  getItem(k: string): string | null { return this.m.has(k) ? (this.m.get(k) as string) : null; }
  setItem(k: string, v: string): void { this.m.set(k, v); }
  removeItem(k: string): void { this.m.delete(k); }
}

/** Returns browser localStorage if it is writable, else null (caller falls back to MemoryKV + warns the user). */
export function resolveBrowserKV(): KVStore | null {
  try {
    const ls = (globalThis as { localStorage?: Storage }).localStorage;
    if (!ls) return null;
    const probe = `${BUDDY_STORAGE_PREFIX}__probe`;
    ls.setItem(probe, '1');
    ls.removeItem(probe);
    return ls;
  } catch (err) {
    console.warn('[buddy] localStorage unavailable — session will not survive a reload', err);
    return null;
  }
}

export function validateStoredSession(raw: unknown): StoredSession | null {
  if (!isObj(raw)) return null;
  const { sessionId, token, createdAtMs, expiresAtMs, label, apiOrigin } = raw;
  if (typeof sessionId !== 'string' || !SESSION_ID_RE.test(sessionId)) return null;
  if (typeof token !== 'string' || !token.trim()) return null;
  if (!finite(expiresAtMs) || typeof apiOrigin !== 'string' || !apiOrigin) return null;
  return {
    sessionId,
    token,
    createdAtMs: finite(createdAtMs) ? createdAtMs : 0,
    expiresAtMs,
    label: typeof label === 'string' ? label : '',
    apiOrigin,
  };
}

function validatePending(raw: unknown): PendingClip | null {
  if (!isObj(raw)) return null;
  if (typeof raw.sessionId !== 'string' || !SESSION_ID_RE.test(raw.sessionId)) return null;
  if (typeof raw.clipId !== 'string' || !CLIP_ID_RE.test(raw.clipId)) return null;
  const int = (v: unknown): number => (finite(v) && v >= 0 ? Math.floor(v) : 0);
  const tags = isObj(raw.tags) ? (raw.tags as ClipTags) : undefined;
  return {
    sessionId: raw.sessionId,
    clipId: raw.clipId,
    mime: typeof raw.mime === 'string' ? raw.mime : '',
    recordedChunks: int(raw.recordedChunks),
    ackedChunks: int(raw.ackedChunks),
    stopped: raw.stopped === true,
    durationSec: finite(raw.durationSec) && raw.durationSec >= 0 ? raw.durationSec : 0,
    startedAtMs: int(raw.startedAtMs),
    updatedAtMs: int(raw.updatedAtMs),
    ...(typeof raw.autoTrim === 'boolean' ? { autoTrim: raw.autoTrim } : {}),
    ...(tags ? { tags } : {}),
  };
}

export class BuddyStorage {
  readonly persistent: boolean;
  private readonly kv: KVStore;

  constructor(kv: KVStore | null) {
    this.persistent = kv !== null;
    this.kv = kv ?? new MemoryKV();
  }

  private assertKey(key: string): void {
    if (!key.startsWith(BUDDY_STORAGE_PREFIX)) throw new Error(`Buddy storage refuses non-buddy key ${key}`);
  }

  private readJson(key: string): unknown {
    this.assertKey(key);
    let raw: string | null = null;
    try {
      raw = this.kv.getItem(key);
    } catch (err) {
      console.warn(`[buddy] read ${key} failed`, err);
      return undefined;
    }
    if (raw === null) return undefined;
    try {
      return JSON.parse(raw);
    } catch (err) {
      console.warn(`[buddy] ${key} was corrupt JSON — dropping it`, err);
      this.remove(key);
      return null;
    }
  }

  private writeJson(key: string, value: unknown): boolean {
    this.assertKey(key);
    try {
      this.kv.setItem(key, JSON.stringify(value));
      return true;
    } catch (err) {
      console.warn(`[buddy] write ${key} failed (quota / private mode?)`, err);
      return false;
    }
  }

  private remove(key: string): void {
    this.assertKey(key);
    try {
      this.kv.removeItem(key);
    } catch (err) {
      console.warn(`[buddy] remove ${key} failed`, err);
    }
  }

  // ---- session ----------------------------------------------------------

  loadSession(apiOrigin: string, now = Date.now()): { session: StoredSession | null; reason: SessionLoadReason } {
    const raw = this.readJson(SESSION_KEY);
    if (raw === undefined) return { session: null, reason: 'none' };
    const s = validateStoredSession(raw);
    if (!s) {
      this.clearSession();
      return { session: null, reason: 'corrupt' };
    }
    if (s.apiOrigin !== apiOrigin) return { session: null, reason: 'origin' };
    if (s.expiresAtMs - SESSION_EXPIRY_MARGIN_MS <= now) {
      this.clearSession();
      return { session: null, reason: 'expired' };
    }
    return { session: s, reason: 'ok' };
  }

  saveSession(s: StoredSession): boolean {
    return this.writeJson(SESSION_KEY, s);
  }

  /** Forgets the session AND its pending upload records. */
  clearSession(): void {
    const raw = this.readJson(SESSION_KEY);
    const sid = isObj(raw) && typeof raw.sessionId === 'string' ? raw.sessionId : null;
    this.remove(SESSION_KEY);
    if (sid) this.writePending(this.readPending().filter((p) => p.sessionId !== sid));
  }

  // ---- pending upload recovery ---------------------------------------------

  private readPending(now = Date.now()): PendingClip[] {
    const raw = this.readJson(PENDING_KEY);
    if (!Array.isArray(raw)) return [];
    return raw
      .map(validatePending)
      .filter((p): p is PendingClip => p !== null && now - p.updatedAtMs < PENDING_MAX_AGE_MS);
  }

  private writePending(list: PendingClip[]): void {
    if (!list.length) this.remove(PENDING_KEY);
    else this.writeJson(PENDING_KEY, list);
  }

  listPending(sessionId?: string): PendingClip[] {
    const all = this.readPending();
    return sessionId ? all.filter((p) => p.sessionId === sessionId) : all;
  }

  upsertPending(p: PendingClip): void {
    const list = this.readPending().filter((x) => x.clipId !== p.clipId);
    list.push(p);
    this.writePending(list);
  }

  removePending(clipId: string): void {
    const list = this.readPending();
    const next = list.filter((x) => x.clipId !== clipId);
    if (next.length !== list.length) this.writePending(next);
  }

  // ---- prefs ---------------------------------------------------------------

  loadPrefs(): BuddyPrefs {
    const raw = this.readJson(PREFS_KEY);
    const p: BuddyPrefs = { ...DEFAULT_PREFS };
    if (!isObj(raw)) return p;
    if (typeof raw.displayName === 'string') p.displayName = raw.displayName.slice(0, 80);
    if (typeof raw.apiOriginOverride === 'string') p.apiOriginOverride = raw.apiOriginOverride.slice(0, 200);
    if (typeof raw.pathOn === 'boolean') p.pathOn = raw.pathOn;
    if (typeof raw.autoTrim === 'boolean') p.autoTrim = raw.autoTrim;
    if (raw.speed === 0.5 || raw.speed === 1) p.speed = raw.speed;
    if (raw.format === 'auto' || raw.format === 'mp4' || raw.format === 'webm') p.format = raw.format;
    if (typeof raw.liftTag === 'string') p.liftTag = raw.liftTag.slice(0, 40);
    if (typeof raw.equipmentTag === 'string') p.equipmentTag = raw.equipmentTag.slice(0, 20);
    if (raw.facing === 'user' || raw.facing === 'environment') p.facing = raw.facing;
    return p;
  }

  savePrefs(patch: Partial<BuddyPrefs>): BuddyPrefs {
    const next = { ...this.loadPrefs(), ...patch };
    this.writeJson(PREFS_KEY, next);
    return next;
  }
}
