import { Emitter } from '../emitter';
import type { Equipment, Sample, WorkoutMeta } from '../types';
import type { HeartRatePacket } from './parsers';

export const POLAR_LOG_STORAGE_KEY = 'armory.polar.forever.v1';

export interface PolarDropoutWindow {
  /** Seconds from session start (or epoch ms if outside a workout). */
  t: number;
  /** Duration in seconds. */
  durSec: number;
  /** 'contact' = strap reported no skin contact / HR=0 while BLE stayed up; 'ble' = GATT disconnect/watchdog silence. */
  kind: 'contact' | 'ble';
}

export interface PolarForeverEntry {
  /** Matches `WorkoutMeta.id` (deduplication key). */
  id: string;
  date: string;
  startEpochMs: number;
  equipment: Equipment;
  programId: string;
  name: string;
  durationSec: number;
  activeHrSpanSec: number;
  packetsRx: number;
  /** Distinct times the strap reported `contactDetected = false` or `hr = 0` while BLE stayed connected. */
  contactLossCount: number;
  contactLossSec: number;
  /** Distinct GATT disconnects reported by the OS. */
  bleDisconnects: number;
  /** Distinct times the 10s silence watchdog tore down & rebuilt BLE. */
  watchdogReconnects: number;
  /** Mid-workout zero-HR runs counted from the finalized 1 Hz sample stream. */
  midDropoutCount: number;
  midDropoutSec: number;
  /** Single-second |dHR| >= 8 bpm/s spikes/drops inside active HR span. */
  jumpsGe8: number;
  /** Longest constant-HR plateau (seconds) inside active HR span. */
  maxFlatlineSec: number;
  validHrPct: number;
  avgHr: number;
  maxHr: number;
  batteryStartPct: number | null;
  batteryEndPct: number | null;
  firmware: string | null;
  /** Up to 12 detailed dropout windows for post-hoc inspection. */
  events: PolarDropoutWindow[];
  source: 'armory_live' | 'intervals_backfill';
}

export interface LivePolarState {
  batteryPct: number | null;
  batteryAt: number;
  firmware: string | null;
  contactSupported: boolean;
  contactDetected: boolean;
  lastPacketAt: number;
  sessionContactDrops: number;
  sessionBleDrops: number;
}

export interface PolarWindowStats {
  sessions: number;
  cleanSessions: number;
  cleanPct: number;
  totalHours: number;
  contactDrops: number;
  bleDrops: number;
  midDropoutCount: number;
  midDropoutSec: number;
  avgValidHrPct: number;
  dropsPerHour: number;
}

export interface PolarTrendReport {
  totalSessions: number;
  w7: PolarWindowStats;
  w30: PolarWindowStats;
  all: PolarWindowStats;
  cardioCleanPct30d: number | null;
  strengthCleanPct30d: number | null;
  latestBatteryPct: number | null;
  batteryDelta30d: number | null;
  verdictLevel: 'ok' | 'warn' | 'alert';
  verdict: string;
  recent: PolarForeverEntry[];
}

export const polarDiagChanged = new Emitter();

export const livePolar: LivePolarState = {
  batteryPct: null,
  batteryAt: 0,
  firmware: null,
  contactSupported: false,
  contactDetected: true,
  lastPacketAt: 0,
  sessionContactDrops: 0,
  sessionBleDrops: 0,
};

interface ActiveAcc {
  id: string;
  equipment: Equipment;
  programId: string;
  name: string;
  startEpochMs: number;
  packetsRx: number;
  contactLossCount: number;
  contactLossSec: number;
  inContactLoss: boolean;
  contactLossStartAt: number;
  bleDisconnects: number;
  watchdogReconnects: number;
  bleDropStartAt: number;
  batteryStartPct: number | null;
  events: PolarDropoutWindow[];
}

let activeAcc: ActiveAcc | null = null;
let memLog: PolarForeverEntry[] | null = null;

const localYmd = (ms: number): string => {
  const d = new Date(ms);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
};

function loadLog(): PolarForeverEntry[] {
  if (memLog) return memLog;
  if (typeof localStorage === 'undefined') {
    memLog = [];
    return memLog;
  }
  try {
    const raw = localStorage.getItem(POLAR_LOG_STORAGE_KEY);
    if (!raw) {
      memLog = [];
      return memLog;
    }
    const parsed = JSON.parse(raw);
    memLog = Array.isArray(parsed)
      ? parsed.filter((x): x is PolarForeverEntry => !!x && typeof x.id === 'string' && typeof x.startEpochMs === 'number')
      : [];
  } catch {
    memLog = [];
  }
  return memLog;
}

function saveLog(entries: PolarForeverEntry[]): void {
  const sorted = [...entries].sort((a, b) => a.startEpochMs - b.startEpochMs);
  memLog = sorted;
  if (typeof localStorage !== 'undefined') {
    try {
      localStorage.setItem(POLAR_LOG_STORAGE_KEY, JSON.stringify(sorted));
    } catch {
      // ignore quota errors
    }
  }
  polarDiagChanged.emit();
}

/** Returns the complete forever log sorted chronologically (oldest -> newest). */
export function getPolarForeverLog(): PolarForeverEntry[] {
  return [...loadLog()];
}

/** Formats the forever log as newline-delimited JSON for `Documents/ArmoryFit Backup/polar-forever-log.jsonl`. */
export function serializePolarForeverJsonl(entries: readonly PolarForeverEntry[] = loadLog()): string {
  return entries.map((e) => JSON.stringify(e)).join('\n') + (entries.length ? '\n' : '');
}

/** Merges incoming entries (e.g. from backup restore) without ever discarding existing history. */
export function mergePolarForeverLog(incoming: readonly PolarForeverEntry[]): number {
  if (!Array.isArray(incoming) || !incoming.length) return 0;
  const byId = new Map<string, PolarForeverEntry>();
  for (const e of loadLog()) byId.set(e.id, e);
  let added = 0;
  for (const item of incoming) {
    if (!item?.id || typeof item.startEpochMs !== 'number') continue;
    const prev = byId.get(item.id);
    // Prefer richer live BLE records over backfill records when IDs match.
    if (!prev || (prev.source === 'intervals_backfill' && item.source === 'armory_live')) {
      byId.set(item.id, { ...item });
      if (!prev) added++;
    }
  }
  saveLog(Array.from(byId.values()));
  return added;
}

/** Records a BLE Battery Service (0x2A19) reading from Polar H10. */
export function recordPolarBattery(pct: number, at = Date.now()): void {
  if (!Number.isFinite(pct) || pct < 0 || pct > 100) return;
  const rounded = Math.round(pct);
  livePolar.batteryPct = rounded;
  livePolar.batteryAt = at;
  if (activeAcc && activeAcc.batteryStartPct == null) {
    activeAcc.batteryStartPct = rounded;
  }
  polarDiagChanged.emit();
}

/** Records Device Information Service firmware revision (0x2A26) from Polar H10. */
export function recordPolarFirmware(fw: string): void {
  const clean = (fw || '').trim();
  if (!clean) return;
  livePolar.firmware = clean;
  polarDiagChanged.emit();
}

/** Records every 1 Hz BLE 0x2A37 notification (including Sensor Contact flags). */
export function recordPolarPacket(pkt: HeartRatePacket, at = Date.now()): void {
  const contactBad = (pkt.contactSupported && !pkt.contactDetected) || pkt.hr <= 0;
  livePolar.contactSupported = pkt.contactSupported;
  livePolar.contactDetected = !contactBad;
  livePolar.lastPacketAt = at;

  if (!activeAcc) return;
  activeAcc.packetsRx++;

  if (contactBad) {
    if (!activeAcc.inContactLoss) {
      activeAcc.inContactLoss = true;
      activeAcc.contactLossStartAt = at;
      activeAcc.contactLossCount++;
      livePolar.sessionContactDrops = activeAcc.contactLossCount;
      polarDiagChanged.emit();
    }
  } else if (activeAcc.inContactLoss) {
    const dur = Math.max(1, Math.round((at - activeAcc.contactLossStartAt) / 1000));
    activeAcc.contactLossSec += dur;
    if (activeAcc.events.length < 12) {
      activeAcc.events.push({
        t: Math.max(0, Math.round((activeAcc.contactLossStartAt - activeAcc.startEpochMs) / 1000)),
        durSec: dur,
        kind: 'contact',
      });
    }
    activeAcc.inContactLoss = false;
    polarDiagChanged.emit();
  }
}

/** Records BLE link-level connect, disconnect, and 10s silence watchdog reconnects. */
export function recordPolarLinkEvent(
  ev: 'connected' | 'disconnected' | 'watchdog_reconnect',
  at = Date.now(),
): void {
  if (!activeAcc) return;
  if (ev === 'disconnected') {
    activeAcc.bleDisconnects++;
    if (!activeAcc.bleDropStartAt) activeAcc.bleDropStartAt = at;
    livePolar.sessionBleDrops = activeAcc.bleDisconnects + activeAcc.watchdogReconnects;
    polarDiagChanged.emit();
  } else if (ev === 'watchdog_reconnect') {
    activeAcc.watchdogReconnects++;
    if (!activeAcc.bleDropStartAt) activeAcc.bleDropStartAt = at;
    livePolar.sessionBleDrops = activeAcc.bleDisconnects + activeAcc.watchdogReconnects;
    polarDiagChanged.emit();
  } else if (ev === 'connected' && activeAcc.bleDropStartAt > 0) {
    const dur = Math.max(1, Math.round((at - activeAcc.bleDropStartAt) / 1000));
    if (activeAcc.events.length < 12) {
      activeAcc.events.push({
        t: Math.max(0, Math.round((activeAcc.bleDropStartAt - activeAcc.startEpochMs) / 1000)),
        durSec: dur,
        kind: 'ble',
      });
    }
    activeAcc.bleDropStartAt = 0;
    polarDiagChanged.emit();
  }
}

/** Starts live Polar H10 event tracking for a persisted workout session (shared across all 5 modalities). */
export function beginPolarSession(meta: Pick<WorkoutMeta, 'id' | 'equipment' | 'programId' | 'name' | 'startEpochMs'>): void {
  if (activeAcc && activeAcc.id === meta.id) return;
  const recentBatt = livePolar.batteryPct != null && Date.now() - livePolar.batteryAt < 3_600_000
    ? livePolar.batteryPct
    : null;
  activeAcc = {
    id: meta.id,
    equipment: meta.equipment,
    programId: meta.programId,
    name: meta.name,
    startEpochMs: meta.startEpochMs,
    packetsRx: 0,
    contactLossCount: 0,
    contactLossSec: 0,
    inContactLoss: false,
    contactLossStartAt: 0,
    bleDisconnects: 0,
    watchdogReconnects: 0,
    bleDropStartAt: 0,
    batteryStartPct: recentBatt,
    events: [],
  };
  livePolar.sessionContactDrops = 0;
  livePolar.sessionBleDrops = 0;
}

/** Analyzes finalized 1 Hz workout samples and appends the immutable Polar session entry to the forever log. */
export function finishPolarSession(
  meta: WorkoutMeta,
  samples: readonly Sample[],
  nowMs = Date.now(),
): PolarForeverEntry | null {
  const acc = activeAcc && activeAcc.id === meta.id ? activeAcc : null;
  if (acc) activeAcc = null;
  livePolar.sessionContactDrops = 0;
  livePolar.sessionBleDrops = 0;

  if (!samples.length || meta.seconds < 60) return null;

  let firstValid = -1;
  let lastValid = -1;
  let hrSum = 0;
  let hrCnt = 0;
  let maxHr = 0;
  for (let i = 0; i < samples.length; i++) {
    const h = samples[i].hr;
    if (h > 30) {
      if (firstValid < 0) firstValid = i;
      lastValid = i;
      hrSum += h;
      hrCnt++;
      if (h > maxHr) maxHr = h;
    }
  }
  // Skip strap-less sessions (no HR received at all and no Polar packets recorded).
  if (hrCnt < 10 && (!acc || acc.packetsRx === 0)) return null;

  let midDropoutCount = 0;
  let midDropoutSec = 0;
  let jumpsGe8 = 0;
  let maxFlatlineSec = 0;
  let flatRun = 1;
  const derivedEvents: PolarDropoutWindow[] = [];

  if (firstValid >= 0 && lastValid >= firstValid) {
    let i = firstValid;
    while (i <= lastValid) {
      if (samples[i].hr <= 30) {
        let j = i;
        while (j <= lastValid && samples[j].hr <= 30) j++;
        const len = j - i;
        midDropoutCount++;
        midDropoutSec += len;
        if (derivedEvents.length < 12) {
          derivedEvents.push({ t: samples[i].t, durSec: len, kind: 'contact' });
        }
        i = j;
      } else {
        i++;
      }
    }
    for (let k = firstValid + 1; k <= lastValid; k++) {
      const prev = samples[k - 1].hr;
      const cur = samples[k].hr;
      if (prev > 30 && cur > 30) {
        if (Math.abs(cur - prev) >= 8) jumpsGe8++;
        if (cur === prev) {
          flatRun++;
          if (flatRun > maxFlatlineSec) maxFlatlineSec = flatRun;
        } else {
          flatRun = 1;
        }
      } else {
        flatRun = 1;
      }
    }
  }

  const activeSpan = firstValid >= 0 && lastValid >= firstValid ? lastValid - firstValid + 1 : 0;
  const validHrPct = activeSpan > 0
    ? Math.round((1 - midDropoutSec / activeSpan) * 10_000) / 100
    : 0;

  let contactLossSec = acc?.contactLossSec ?? 0;
  if (acc?.inContactLoss && acc.contactLossStartAt > 0) {
    contactLossSec += Math.max(1, Math.round((nowMs - acc.contactLossStartAt) / 1000));
  }

  const battEnd = livePolar.batteryPct != null && nowMs - livePolar.batteryAt < 3_600_000
    ? livePolar.batteryPct
    : acc?.batteryStartPct ?? null;

  const entry: PolarForeverEntry = {
    id: meta.id,
    date: localYmd(meta.startEpochMs),
    startEpochMs: meta.startEpochMs,
    equipment: meta.equipment,
    programId: meta.programId,
    name: meta.name,
    durationSec: meta.seconds || samples.length,
    activeHrSpanSec: activeSpan,
    packetsRx: acc?.packetsRx ?? hrCnt,
    contactLossCount: acc ? acc.contactLossCount : midDropoutCount,
    contactLossSec: acc ? contactLossSec : midDropoutSec,
    bleDisconnects: acc?.bleDisconnects ?? 0,
    watchdogReconnects: acc?.watchdogReconnects ?? 0,
    midDropoutCount,
    midDropoutSec,
    jumpsGe8,
    maxFlatlineSec,
    validHrPct,
    avgHr: hrCnt > 0 ? Math.round((hrSum / hrCnt) * 10) / 10 : 0,
    maxHr: Math.round(maxHr),
    batteryStartPct: acc?.batteryStartPct ?? battEnd,
    batteryEndPct: battEnd,
    firmware: livePolar.firmware,
    events: acc && acc.events.length ? acc.events : derivedEvents,
    source: 'armory_live',
  };

  const cur = loadLog().filter((e) => e.id !== entry.id);
  cur.push(entry);
  saveLog(cur);
  return entry;
}

function summarizeWindow(entries: readonly PolarForeverEntry[]): PolarWindowStats {
  const sessions = entries.length;
  if (!sessions) {
    return {
      sessions: 0, cleanSessions: 0, cleanPct: 100, totalHours: 0,
      contactDrops: 0, bleDrops: 0, midDropoutCount: 0, midDropoutSec: 0,
      avgValidHrPct: 100, dropsPerHour: 0,
    };
  }
  let cleanSessions = 0;
  let totalSec = 0;
  let contactDrops = 0;
  let bleDrops = 0;
  let midDropoutCount = 0;
  let midDropoutSec = 0;
  let validSum = 0;
  for (const e of entries) {
    const isClean = e.midDropoutCount === 0 && e.bleDisconnects === 0 && e.watchdogReconnects === 0;
    if (isClean) cleanSessions++;
    totalSec += Math.max(0, e.activeHrSpanSec || e.durationSec);
    contactDrops += e.contactLossCount;
    bleDrops += e.bleDisconnects + e.watchdogReconnects;
    midDropoutCount += e.midDropoutCount;
    midDropoutSec += e.midDropoutSec;
    validSum += e.validHrPct;
  }
  const totalHours = Math.round((totalSec / 3600) * 100) / 100;
  return {
    sessions,
    cleanSessions,
    cleanPct: Math.round((cleanSessions / sessions) * 100),
    totalHours,
    contactDrops,
    bleDrops,
    midDropoutCount,
    midDropoutSec,
    avgValidHrPct: Math.round((validSum / sessions) * 100) / 100,
    dropsPerHour: totalHours > 0 ? Math.round(((midDropoutCount + bleDrops) / totalHours) * 100) / 100 : 0,
  };
}

/** Computes rolling 7d / 30d / All-Time Polar H10 reliability trends and a plain-English diagnosis. */
export function analyzePolarTrends(
  entries: readonly PolarForeverEntry[] = loadLog(),
  nowMs = Date.now(),
): PolarTrendReport {
  const sorted = [...entries].sort((a, b) => a.startEpochMs - b.startEpochMs);
  const cut7 = nowMs - 7 * 86_400_000;
  const cut30 = nowMs - 30 * 86_400_000;
  const e7 = sorted.filter((e) => e.startEpochMs >= cut7);
  const e30 = sorted.filter((e) => e.startEpochMs >= cut30);

  const w7 = summarizeWindow(e7);
  const w30 = summarizeWindow(e30);
  const all = summarizeWindow(sorted);

  const cardio30 = e30.filter((e) => e.equipment !== 'strength');
  const strength30 = e30.filter((e) => e.equipment === 'strength');
  const cardioCleanPct30d = cardio30.length ? summarizeWindow(cardio30).cleanPct : null;
  const strengthCleanPct30d = strength30.length ? summarizeWindow(strength30).cleanPct : null;

  const battPts = sorted
    .map((e) => ({ ms: e.startEpochMs, pct: e.batteryEndPct ?? e.batteryStartPct }))
    .filter((x): x is { ms: number; pct: number } => x.pct != null);
  const latestBatteryPct = livePolar.batteryPct ?? (battPts.length ? battPts[battPts.length - 1].pct : null);
  const batt30 = battPts.filter((x) => x.ms >= cut30);
  const batteryDelta30d = batt30.length >= 2 ? batt30[batt30.length - 1].pct - batt30[0].pct : null;

  let verdictLevel: 'ok' | 'warn' | 'alert' = 'ok';
  let verdict = 'No Polar sessions logged yet';

  if (sorted.length > 0) {
    const recentScope = w7.sessions >= 2 ? w7 : w30.sessions > 0 ? w30 : all;
    if (latestBatteryPct != null && latestBatteryPct <= 25) {
      verdictLevel = 'alert';
      verdict = `Battery low (${latestBatteryPct}%) — swap CR2025 coin cell`;
    } else if (recentScope.bleDrops >= 2 && recentScope.bleDrops >= recentScope.contactDrops) {
      verdictLevel = 'warn';
      verdict = `BLE radio drops (${recentScope.bleDrops} recent) — check battery & Bluetooth`;
    } else if (recentScope.midDropoutCount >= 3 || recentScope.avgValidHrPct < 98.5) {
      verdictLevel = 'warn';
      verdict = `Contact drops trending (${recentScope.midDropoutCount} in ${recentScope.sessions} sessions) — gel before start / inspect strap`;
    } else {
      verdictLevel = 'ok';
      verdict = `Healthy · ${w30.sessions ? w30.avgValidHrPct : all.avgValidHrPct}% valid HR (${w30.sessions ? `${w30.sessions} sessions / 30d` : `${all.sessions} all-time`})`;
    }
  }

  return {
    totalSessions: sorted.length,
    w7,
    w30,
    all,
    cardioCleanPct30d,
    strengthCleanPct30d,
    latestBatteryPct,
    batteryDelta30d,
    verdictLevel,
    verdict,
    recent: sorted.slice(-10).reverse(),
  };
}

/** Test hook to clear in-memory and localStorage Polar forever log. */
export function resetPolarDiagForTests(): void {
  activeAcc = null;
  memLog = [];
  livePolar.batteryPct = null;
  livePolar.batteryAt = 0;
  livePolar.firmware = null;
  livePolar.contactSupported = false;
  livePolar.contactDetected = true;
  livePolar.lastPacketAt = 0;
  livePolar.sessionContactDrops = 0;
  livePolar.sessionBleDrops = 0;
  if (typeof localStorage !== 'undefined') {
    localStorage.removeItem(POLAR_LOG_STORAGE_KEY);
  }
}
