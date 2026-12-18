import type { IntervalsActivityFull } from '../intervals/api';
import { addWeeks, weekStart } from '../lifts/calc';
import type { Sample, WorkoutMeta } from '../types';
import { M_PER_MILE, fmtPace, paceSecPerMile } from './gps';
import { fmtDur, programById } from './programs';
import { computeRuckVertGainFt } from './ruckHud';

export type AnalyticsModality = 'airbike' | 'spin' | 'treadmill' | 'ruck';

export interface SampleMetrics {
  maxRpm: number | null;
  avgRpm: number | null;
  maxMph: number | null;
  vertFt: number;
  z5Sec: number;
  kcal: number;
}

export interface CardioSessionRecord {
  key: string;
  localId: string | null;
  activityId: string | null;
  modality: AnalyticsModality;
  programKey: string;
  programLabel: string;
  name: string;
  startEpochMs: number;
  seconds: number;
  avgW: number | null;
  npW: number | null;
  workAvgW: number | null;
  maxW: number | null;
  avgRpm: number | null;
  maxRpm: number | null;
  avgHr: number | null;
  maxHr: number | null;
  z5Sec: number | null;
  distanceM: number | null;
  paceSecPerMi: number | null;
  maxMph: number | null;
  vertFt: number | null;
  kcal: number | null;
  packLb: number | null;
  rpe: number | null;
  outdoor: boolean;
  notes: string | null;
  source: 'local' | 'merged' | 'intervals';
}

export interface ModalityPrTile {
  id: string;
  label: string;
  value: string;
  sub: string;
  dateMs: number | null;
  localId: string | null;
  recordKey: string | null;
  modality: AnalyticsModality;
}

export interface ProgramProgressionRow {
  programKey: string;
  label: string;
  count: number;
  latest: CardioSessionRecord;
  prev: CardioSessionRecord | null;
  primaryText: string;
  deltaText: string;
  sessions: CardioSessionRecord[];
}

export interface ModalityWeeklySummary {
  weekLabel: string;
  sessionsCount: number;
  totalSec: number;
  stat3Label: string;
  stat3Value: string;
  bars: { label: string; v: number; cur?: boolean }[];
}

const DEFAULT_HR_MAX = 186;
const DUP_WINDOW_MS = 5 * 60 * 1000;

/** Extracts 1 Hz peak/cumulative telemetry from recorded session samples. */
export function extractSampleMetrics(samples: readonly Sample[], hrMax = DEFAULT_HR_MAX): SampleMetrics {
  const z5Floor = Math.round(Math.max(100, hrMax || DEFAULT_HR_MAX) * 0.9);
  let maxRpm = 0;
  let cadSum = 0;
  let cadCount = 0;
  let maxMph = 0;
  let z5Sec = 0;
  for (const s of samples) {
    if (s.cad > 0 && s.cad < 250) {
      if (s.cad > maxRpm) maxRpm = s.cad;
      cadSum += s.cad;
      cadCount++;
    }
    if (s.spd != null && s.spd > 0) {
      const mph = s.spd / 1.609344;
      if (mph > maxMph) maxMph = mph;
    }
    if (s.hr >= z5Floor) z5Sec++;
  }
  const lastKcal = samples.length ? Math.round(samples[samples.length - 1].kcal || 0) : 0;
  return {
    maxRpm: maxRpm > 0 ? Math.round(maxRpm) : null,
    avgRpm: cadCount > 0 ? Math.round(cadSum / cadCount) : null,
    maxMph: maxMph > 0 ? Math.round(maxMph * 10) / 10 : null,
    vertFt: computeRuckVertGainFt(samples),
    z5Sec,
    kcal: lastKcal > 0 ? lastKcal : 0,
  };
}

/** Parses average work-interval watts from Armory Fit summary notes (e.g. `Reps 262W@155 · 266W@165`). */
export function parseWorkAvgWatts(notes?: string | null): number | null {
  if (!notes) return null;
  const idx = notes.indexOf('Reps ');
  const scope = idx >= 0 ? notes.slice(idx) : notes;
  const matches = [...scope.matchAll(/(\d{2,4})W@/g)];
  if (!matches.length) return null;
  let sum = 0;
  for (const m of matches) sum += Number(m[1]);
  return Math.round(sum / matches.length);
}

/** Parses pack weight in pounds from a Ruck title/notes string (`Ruck · 35 lb`). */
export function parsePackLb(text?: string | null): number | null {
  if (!text) return null;
  const m = text.match(/(\d+(?:\.\d+)?)\s*lb\b/i);
  if (!m) return null;
  const v = Number(m[1]);
  return Number.isFinite(v) && v >= 0 ? v : null;
}

function parseKcalFromNotes(text?: string | null): number | null {
  if (!text) return null;
  const m = text.match(/(\d+)\s*(?:kcal|cal)\b/i);
  if (m) return Number(m[1]);
  const kj = text.match(/(\d+)\s*kJ\b/);
  return kj ? Number(kj[1]) : null;
}

function z5SecondsFromIntervals(act: IntervalsActivityFull, hrMax = DEFAULT_HR_MAX): number | null {
  const times = act.icu_hr_zone_times;
  const zones = act.icu_hr_zones;
  if (!Array.isArray(times) || !times.length) return null;
  const z5Target = Math.round(Math.max(100, hrMax || DEFAULT_HR_MAX) * 0.9);
  if (Array.isArray(zones) && zones.length >= 5) {
    // Sum all zone buckets whose lower bound (previous zone top + 1) reaches ~90% HRmax.
    let total = 0;
    for (let i = 0; i < times.length; i++) {
      const floorBpm = i === 0 ? 0 : (zones[i - 1] ?? 999) + 1;
      if (floorBpm >= z5Target - 2) total += Number(times[i] || 0);
    }
    return total;
  }
  return times.length >= 5 ? times.slice(4).reduce((a, b) => a + Number(b || 0), 0) : null;
}

export function classifyLocalModality(m: Pick<WorkoutMeta, 'equipment' | 'programId' | 'name'>): AnalyticsModality | null {
  if (m.programId === 'ruck' || /\bruck\b/i.test(m.name || '')) return 'ruck';
  if (m.equipment === 'airbike' || m.equipment === 'spin' || m.equipment === 'treadmill') return m.equipment;
  return null;
}

export function classifyIntervalsModality(act: IntervalsActivityFull): AnalyticsModality | null {
  const t = (act.type ?? '').toLowerCase();
  const name = act.name ?? '';
  if (t === 'weighttraining' || t === 'strengthtraining') return null;
  if (/\bruck\b/i.test(name) || ((t === 'walk' || t === 'hike') && !/galloway|treadmill|\brun\b/i.test(name))) {
    return 'ruck';
  }
  if (t === 'virtualrun' || t === 'run' || /galloway|treadmill|\brun\b/i.test(name)) {
    return 'treadmill';
  }
  if (/airbike|assault/i.test(name)) return 'airbike';
  if (t === 'virtualride' || t === 'ride' || t === 'indoorcycling') return 'spin';
  return null;
}

export function normalizeProgramIdentity(
  modality: AnalyticsModality,
  name: string,
  programId?: string | null,
  outdoor?: boolean,
): { programKey: string; programLabel: string } {
  const low = (name || '').toLowerCase();
  if (modality === 'ruck') {
    if (outdoor || (!/indoor/i.test(low) && programId === 'ruck' && /outdoor/i.test(low))) {
      return { programKey: 'ruck-outdoor', programLabel: 'Outdoor Ruck' };
    }
    if (/indoor/i.test(low)) return { programKey: 'ruck-indoor', programLabel: 'Indoor Ruck' };
    return { programKey: 'ruck', programLabel: 'Ruck' };
  }

  if (programId && programId !== 'ruck') {
    const prog = programById(programId);
    if (prog) return { programKey: prog.id, programLabel: prog.name };
  }

  if (modality === 'airbike' || modality === 'spin') {
    const pfx = modality === 'spin' ? 'spin-' : '';
    if (/norwegian|4×4|4x4/.test(low)) return { programKey: `${pfx}n4x4`, programLabel: modality === 'spin' ? 'Norwegian 4×4 (ERG)' : 'Norwegian 4×4' };
    if (/5×3|5x3/.test(low)) return { programKey: `${pfx}v5x3`, programLabel: modality === 'spin' ? 'Classic VO2 5×3 (ERG)' : 'Classic VO2 5×3' };
    if (/billat|60\/30/.test(low)) return { programKey: `${pfx}b6030`, programLabel: modality === 'spin' ? 'Billat 60/30 (ERG)' : 'Billat 60/30' };
    if (/6×2|6x2/.test(low)) return { programKey: `${pfx}p6x2`, programLabel: modality === 'spin' ? 'Cardiac Power 6×2 (ERG)' : 'Cardiac Power 6×2' };
    if (/sprint|10\/20/.test(low)) return { programKey: 'sprint1020', programLabel: 'Sprint 10/20' };
    if (/tabata|20\/10/.test(low)) return { programKey: 'tabata', programLabel: 'Tabata 20/10' };
    if (/z2|zone 2/.test(low)) return { programKey: `${pfx}z2`, programLabel: 'Zone 2 Base' };
    if (/calibrat/.test(low)) return { programKey: 'calibration', programLabel: 'Calibration' };
    if (/free/.test(low)) return { programKey: `${pfx}free`, programLabel: 'Free Ride' };
    return { programKey: `${pfx}other`, programLabel: modality === 'spin' ? 'Spin Ride' : 'AirBike Ride' };
  }

  if (/norwegian|4×4|4x4/.test(low)) return { programKey: 'tread-n4x4', programLabel: 'Norwegian 4×4 Run' };
  if (/disney/.test(low)) return { programKey: 'tread-disney-10k', programLabel: 'Disney 10K Race (4:1)' };
  if (/galloway/.test(low)) {
    const clean = name.replace(/^run\s+/i, '').trim();
    return { programKey: `gal-${clean.toLowerCase().replace(/[^a-z0-9]+/g, '-')}`, programLabel: clean };
  }
  if (/incline/.test(low)) return { programKey: 'tread-incline-z2', programLabel: 'Zone 2 Incline Walk' };
  if (/free/.test(low)) return { programKey: 'tread-free', programLabel: 'Free Run / Walk' };
  return { programKey: 'run-other', programLabel: name.trim() || 'Run' };
}

function parseStartMs(iso?: string): number {
  if (!iso) return 0;
  const ms = Date.parse(iso);
  return Number.isFinite(ms) ? ms : 0;
}

/**
 * Merges local Armory Fit saved sessions with all-inclusive Intervals.icu history,
 * enriching matched Armory uploads with 1 Hz metrics and dropping watch duplicates within ±5 min.
 */
export function mergeCardioHistory(args: {
  localMetas: readonly WorkoutMeta[];
  sampleMetricsById?: ReadonlyMap<string, SampleMetrics>;
  intervalsActivities: readonly IntervalsActivityFull[];
  hrMax?: number;
}): CardioSessionRecord[] {
  const { localMetas, sampleMetricsById, intervalsActivities, hrMax = DEFAULT_HR_MAX } = args;
  const intervalsById = new Map<string, IntervalsActivityFull>();
  for (const a of intervalsActivities) {
    if (a?.id) intervalsById.set(String(a.id), a);
  }

  const out: CardioSessionRecord[] = [];
  const consumedIntervalsIds = new Set<string>();
  const armoryTimestamps: { modality: AnalyticsModality; startMs: number }[] = [];

  for (const m of localMetas) {
    if (m.status !== 'saved') continue;
    const modality = classifyLocalModality(m);
    if (!modality) continue;

    const act = m.activityId ? intervalsById.get(String(m.activityId)) : undefined;
    if (act) consumedIntervalsIds.add(String(act.id));

    const sm = sampleMetricsById?.get(m.id);
    const idMeta = normalizeProgramIdentity(modality, m.name, m.programId, m.outdoor);
    const seconds = Math.max(1, Math.round(m.seconds || act?.moving_time || act?.elapsed_time || 0));
    const distM = m.distanceM && m.distanceM > 0
      ? m.distanceM
      : act?.distance && act.distance > 0
        ? act.distance
        : null;
    const pace = distM && distM > 20 ? paceSecPerMile(seconds, distM) : null;
    const avgW = m.avgW > 0
      ? Math.round(m.avgW)
      : act?.icu_average_watts ?? act?.average_watts ?? null;
    const maxW = m.maxW > 0
      ? Math.round(m.maxW)
      : act?.max_watts ?? null;
    const avgHr = m.avgHr > 0
      ? Math.round(m.avgHr)
      : act?.average_heartrate ? Math.round(act.average_heartrate) : null;
    const maxHr = m.maxHr > 0
      ? Math.round(m.maxHr)
      : act?.max_heartrate ? Math.round(act.max_heartrate) : null;
    const notes = m.notes ?? act?.description ?? null;
    const workAvgW = parseWorkAvgWatts(notes);
    const z5Sec = sm ? sm.z5Sec : z5SecondsFromIntervals(act ?? { id: '' }, hrMax);
    const kcal = sm?.kcal && sm.kcal > 0
      ? sm.kcal
      : act?.calories && act.calories > 0
        ? Math.round(act.calories)
        : m.kj > 0
          ? Math.round(m.kj)
          : parseKcalFromNotes(notes);
    const packLb = modality === 'ruck' ? parsePackLb(m.name) ?? parsePackLb(notes) : null;
    const vertFt = sm ? sm.vertFt : (act?.total_elevation_gain ? Math.round(act.total_elevation_gain * 3.28084) : null);

    armoryTimestamps.push({ modality, startMs: m.startEpochMs });
    out.push({
      key: `local:${m.id}`,
      localId: m.id,
      activityId: m.activityId ? String(m.activityId) : null,
      modality,
      programKey: idMeta.programKey,
      programLabel: idMeta.programLabel,
      name: m.name,
      startEpochMs: m.startEpochMs,
      seconds,
      avgW: avgW != null && avgW > 0 ? Math.round(avgW) : null,
      npW: act?.icu_weighted_avg_watts ? Math.round(act.icu_weighted_avg_watts) : null,
      workAvgW,
      maxW: maxW != null && maxW > 0 ? Math.round(maxW) : null,
      avgRpm: sm?.avgRpm ?? (act?.average_cadence ? Math.round(act.average_cadence) : null),
      maxRpm: sm?.maxRpm ?? (act?.max_cadence ? Math.round(act.max_cadence) : null),
      avgHr,
      maxHr,
      z5Sec,
      distanceM: distM,
      paceSecPerMi: pace && pace > 0 ? Math.round(pace) : null,
      maxMph: sm?.maxMph ?? null,
      vertFt,
      kcal,
      packLb,
      rpe: m.rpe ?? (act?.icu_rpe ?? null),
      outdoor: !!m.outdoor,
      notes,
      source: act ? 'merged' : 'local',
    });
  }

  for (const act of intervalsActivities) {
    const id = String(act.id);
    if (consumedIntervalsIds.has(id)) continue;
    const modality = classifyIntervalsModality(act);
    if (!modality) continue;
    const startMs = parseStartMs(act.start_date_local);
    if (!startMs) continue;

    const isArmoryDesc = (act.description ?? '').includes('Armory Fit');
    const isUpload = act.source === 'UPLOAD' || isArmoryDesc;

    if (isUpload) {
      armoryTimestamps.push({ modality, startMs });
    } else {
      // Drop HR-only watch duplicates recorded alongside an Armory Fit session within ±5 minutes.
      const isWatchDup = armoryTimestamps.some(
        (t) => Math.abs(t.startMs - startMs) <= DUP_WINDOW_MS && (t.modality === modality || ((t.modality === 'airbike' || t.modality === 'spin') && (modality === 'airbike' || modality === 'spin'))),
      );
      if (isWatchDup) continue;
    }

    const seconds = Math.max(1, Math.round(act.moving_time || act.elapsed_time || 0));
    const name = act.name ?? 'Workout';
    const idMeta = normalizeProgramIdentity(modality, name, null, /outdoor/i.test(name) || act.type === 'Run' || act.type === 'Walk');
    const distM = act.distance && act.distance > 0 ? act.distance : null;
    const pace = distM && distM > 20 ? paceSecPerMile(seconds, distM) : null;
    const avgW = act.icu_average_watts ?? act.average_watts ?? null;
    const notes = act.description ?? null;
    const kcal = act.calories && act.calories > 0
      ? Math.round(act.calories)
      : act.icu_joules && act.icu_joules > 0
        ? Math.round(act.icu_joules / 1000)
        : parseKcalFromNotes(notes);

    out.push({
      key: `icu:${id}`,
      localId: null,
      activityId: id,
      modality,
      programKey: idMeta.programKey,
      programLabel: idMeta.programLabel,
      name,
      startEpochMs: startMs,
      seconds,
      avgW: avgW != null && avgW > 0 ? Math.round(avgW) : null,
      npW: act.icu_weighted_avg_watts ? Math.round(act.icu_weighted_avg_watts) : null,
      workAvgW: parseWorkAvgWatts(notes),
      maxW: act.max_watts && act.max_watts > 0 ? Math.round(act.max_watts) : null,
      avgRpm: act.average_cadence && act.average_cadence > 0 ? Math.round(act.average_cadence) : null,
      maxRpm: act.max_cadence && act.max_cadence > 0 ? Math.round(act.max_cadence) : null,
      avgHr: act.average_heartrate ? Math.round(act.average_heartrate) : null,
      maxHr: act.max_heartrate ? Math.round(act.max_heartrate) : null,
      z5Sec: z5SecondsFromIntervals(act, hrMax),
      distanceM: distM,
      paceSecPerMi: pace && pace > 0 ? Math.round(pace) : null,
      maxMph: null,
      vertFt: act.total_elevation_gain ? Math.round(act.total_elevation_gain * 3.28084) : null,
      kcal,
      packLb: modality === 'ruck' ? parsePackLb(name) ?? parsePackLb(notes) : null,
      rpe: act.icu_rpe ?? null,
      outdoor: act.type === 'Run' || act.type === 'Walk' || /outdoor/i.test(name),
      notes,
      source: 'intervals',
    });
  }

  return out.sort((a, b) => b.startEpochMs - a.startEpochMs);
}

/** Computes weekly rollup stats and 12-week bar chart series for a modality. */
export function computeModalityWeekly(
  records: readonly CardioSessionRecord[],
  modality: AnalyticsModality,
  weekOffset: number,
  nowMs = Date.now(),
): ModalityWeeklySummary {
  const scoped = records.filter((r) => r.modality === modality);
  const thisWk = weekStart(nowMs);
  const wk0 = addWeeks(thisWk, weekOffset);
  const wk1 = addWeeks(wk0, 1);
  const inWk = scoped.filter((r) => r.startEpochMs >= wk0 && r.startEpochMs < wk1);

  const weekLabel = weekOffset === 0
    ? 'This week'
    : weekOffset === -1
      ? 'Last week'
      : `${new Date(wk0).toLocaleDateString([], { month: 'short', day: 'numeric' })} – ${new Date(wk1 - 1).toLocaleDateString([], { month: 'short', day: 'numeric' })}`;

  const totalSec = inWk.reduce((a, r) => a + r.seconds, 0);
  let stat3Label = 'KCAL';
  let stat3Value = '0';
  if (modality === 'airbike') {
    const z5 = inWk.reduce((a, r) => a + (r.z5Sec ?? 0), 0);
    stat3Label = 'Z5 BANK';
    stat3Value = fmtDur(z5);
  } else if (modality === 'spin') {
    const kcal = inWk.reduce((a, r) => a + (r.kcal ?? 0), 0);
    stat3Label = 'KCAL';
    stat3Value = String(Math.round(kcal));
  } else {
    const mi = inWk.reduce((a, r) => a + ((r.distanceM ?? 0) / M_PER_MILE), 0);
    stat3Label = 'MILES';
    stat3Value = mi.toFixed(1);
  }

  const bars = Array.from({ length: 12 }, (_, i) => {
    const a = addWeeks(thisWk, i - 11);
    const b = addWeeks(a, 1);
    const n = scoped.filter((r) => r.startEpochMs >= a && r.startEpochMs < b).length;
    return {
      label: i === 11 ? 'now' : new Date(a).toLocaleDateString([], { month: 'numeric', day: 'numeric' }),
      v: n,
      cur: i === 11,
    };
  });

  return {
    weekLabel,
    sessionsCount: inWk.length,
    totalSec,
    stat3Label,
    stat3Value,
    bars,
  };
}

function shortDate(ms: number | null): string {
  if (!ms) return '';
  return new Date(ms).toLocaleDateString([], { month: 'short', day: 'numeric' });
}

function pickMax(
  records: readonly CardioSessionRecord[],
  valFn: (r: CardioSessionRecord) => number | null,
): { r: CardioSessionRecord; v: number } | null {
  let best: { r: CardioSessionRecord; v: number } | null = null;
  for (const r of records) {
    const v = valFn(r);
    if (v == null || !Number.isFinite(v) || v <= 0) continue;
    if (!best || v > best.v) best = { r, v };
  }
  return best;
}

function pickMin(
  records: readonly CardioSessionRecord[],
  valFn: (r: CardioSessionRecord) => number | null,
): { r: CardioSessionRecord; v: number } | null {
  let best: { r: CardioSessionRecord; v: number } | null = null;
  for (const r of records) {
    const v = valFn(r);
    if (v == null || !Number.isFinite(v) || v <= 0) continue;
    if (!best || v < best.v) best = { r, v };
  }
  return best;
}

function mkPrTile(
  id: string,
  label: string,
  modality: AnalyticsModality,
  hit: { r: CardioSessionRecord; v: number } | null,
  fmtVal: (v: number, r: CardioSessionRecord) => string,
  fmtSub?: (r: CardioSessionRecord) => string,
): ModalityPrTile {
  if (!hit) {
    return { id, label, value: '—', sub: 'No data yet', dateMs: null, localId: null, recordKey: null, modality };
  }
  const dateTxt = shortDate(hit.r.startEpochMs);
  const extra = fmtSub ? fmtSub(hit.r) : '';
  return {
    id,
    label,
    value: fmtVal(hit.v, hit.r),
    sub: extra ? `${dateTxt} · ${extra}` : dateTxt,
    dateMs: hit.r.startEpochMs,
    localId: hit.r.localId,
    recordKey: hit.r.key,
    modality,
  };
}

/** Computes 6 modality-specific all-time PR tiles. */
export function computeModalityPrs(
  records: readonly CardioSessionRecord[],
  modality: AnalyticsModality,
): ModalityPrTile[] {
  const list = records.filter((r) => r.modality === modality);

  if (modality === 'airbike') {
    return [
      mkPrTile('max-w', 'MAX WATTS', modality, pickMax(list, (r) => r.maxW), (v) => `${Math.round(v)} W`, (r) => r.programLabel),
      mkPrTile('avg-w', 'BEST AVG W', modality, pickMax(list, (r) => (r.seconds >= 600 ? r.avgW : null)), (v) => `${Math.round(v)} W`, (r) => r.programLabel),
      mkPrTile('max-rpm', 'MAX RPM', modality, pickMax(list, (r) => r.maxRpm), (v) => `${Math.round(v)} RPM`, (r) => r.programLabel),
      mkPrTile('max-hr', 'MAX HR', modality, pickMax(list, (r) => r.maxHr), (v) => `${Math.round(v)} bpm`, (r) => r.programLabel),
      mkPrTile('z5-bank', 'MOST Z5 BANK', modality, pickMax(list, (r) => r.z5Sec), (v) => fmtDur(v), (r) => r.programLabel),
      mkPrTile('max-kcal', 'MOST KCAL', modality, pickMax(list, (r) => r.kcal), (v) => `${Math.round(v)} cal`, (r) => fmtDur(r.seconds)),
    ];
  }

  if (modality === 'spin') {
    const z2Eff = pickMax(list, (r) => {
      if (r.seconds < 900 || !r.avgW || !r.avgHr || r.avgHr <= 0) return null;
      return r.avgW / r.avgHr;
    });
    return [
      mkPrTile('avg-w', 'BEST AVG W', modality, pickMax(list, (r) => (r.seconds >= 600 ? r.avgW : null)), (v) => `${Math.round(v)} W`, (r) => r.programLabel),
      mkPrTile('max-w', 'MAX WATTS', modality, pickMax(list, (r) => r.maxW), (v) => `${Math.round(v)} W`, (r) => r.programLabel),
      mkPrTile('ef', 'AEROBIC EF', modality, z2Eff, (v) => `${v.toFixed(2)}`, () => 'W / bpm'),
      mkPrTile('max-hr', 'MAX HR', modality, pickMax(list, (r) => r.maxHr), (v) => `${Math.round(v)} bpm`, (r) => r.programLabel),
      mkPrTile('longest', 'LONGEST RIDE', modality, pickMax(list, (r) => r.seconds), (v) => fmtDur(v), (r) => r.programLabel),
      mkPrTile('max-kcal', 'MOST KCAL', modality, pickMax(list, (r) => r.kcal), (v) => `${Math.round(v)} cal`, (r) => fmtDur(r.seconds)),
    ];
  }

  if (modality === 'treadmill') {
    const fastest = pickMin(list, (r) => (r.distanceM && r.distanceM >= M_PER_MILE * 0.5 ? r.paceSecPerMi : null));
    return [
      mkPrTile('dist', 'LONGEST RUN', modality, pickMax(list, (r) => r.distanceM), (v) => `${(v / M_PER_MILE).toFixed(2)} mi`, (r) => fmtDur(r.seconds)),
      mkPrTile('dur', 'LONGEST TIME', modality, pickMax(list, (r) => r.seconds), (v) => fmtDur(v), (r) => r.programLabel),
      mkPrTile('pace', 'FASTEST PACE', modality, fastest, (v) => `${fmtPace(v)}/mi`, (r) => r.distanceM ? `${(r.distanceM / M_PER_MILE).toFixed(2)} mi` : ''),
      mkPrTile('mph', 'TOP SPEED', modality, pickMax(list, (r) => r.maxMph), (v) => `${v.toFixed(1)} mph`, (r) => r.programLabel),
      mkPrTile('max-hr', 'MAX HR', modality, pickMax(list, (r) => r.maxHr), (v) => `${Math.round(v)} bpm`, (r) => r.programLabel),
      mkPrTile('max-kcal', 'MOST KCAL', modality, pickMax(list, (r) => r.kcal), (v) => `${Math.round(v)} cal`, (r) => fmtDur(r.seconds)),
    ];
  }

  // Ruck
  const fastestRuck = pickMin(list, (r) => (r.distanceM && r.distanceM >= M_PER_MILE * 0.5 ? r.paceSecPerMi : null));
  const bestHaul = pickMax(list, (r) => (r.distanceM && r.packLb ? (r.distanceM / M_PER_MILE) * r.packLb : null));
  return [
    mkPrTile('pack', 'HEAVIEST PACK', modality, pickMax(list, (r) => r.packLb), (v) => `${Math.round(v)} lb`, (r) => r.distanceM ? `${(r.distanceM / M_PER_MILE).toFixed(2)} mi` : fmtDur(r.seconds)),
    mkPrTile('dist', 'LONGEST RUCK', modality, pickMax(list, (r) => r.distanceM), (v) => `${(v / M_PER_MILE).toFixed(2)} mi`, (r) => r.packLb ? `${r.packLb} lb` : fmtDur(r.seconds)),
    mkPrTile('haul', 'LOADED HAUL', modality, bestHaul, (v, r) => r.distanceM && r.packLb ? `${(r.distanceM / M_PER_MILE).toFixed(1)}mi @ ${r.packLb}lb` : `${Math.round(v)}`, () => 'mi × pack'),
    mkPrTile('pace', 'FASTEST PACE', modality, fastestRuck, (v) => `${fmtPace(v)}/mi`, (r) => r.packLb ? `${r.packLb} lb` : ''),
    mkPrTile('vert', 'MOST VERT', modality, pickMax(list, (r) => r.vertFt), (v) => `+${Math.round(v)} ft`, (r) => r.programLabel),
    mkPrTile('max-kcal', 'MOST KCAL', modality, pickMax(list, (r) => r.kcal), (v) => `${Math.round(v)} cal`, (r) => fmtDur(r.seconds)),
  ];
}

function signedInt(n: number, unit = ''): string {
  const r = Math.round(n);
  if (r === 0) return `0${unit}`;
  return `${r > 0 ? '+' : '−'}${Math.abs(r)}${unit}`;
}

/**
 * Groups sessions by exact workout protocol for apples-to-apples progression
 * (newest session vs. prior session of the same program).
 */
export function computeProgramProgressions(
  records: readonly CardioSessionRecord[],
  modality: AnalyticsModality,
): ProgramProgressionRow[] {
  const scoped = records
    .filter((r) => r.modality === modality)
    .sort((a, b) => b.startEpochMs - a.startEpochMs);

  const groups = new Map<string, CardioSessionRecord[]>();
  for (const r of scoped) {
    const arr = groups.get(r.programKey);
    if (arr) arr.push(r);
    else groups.set(r.programKey, [r]);
  }

  const rows: ProgramProgressionRow[] = [];
  for (const [programKey, sessions] of groups.entries()) {
    const latest = sessions[0];
    const prev = sessions[1] ?? null;
    let primaryText = '';
    let deltaText = '';

    if (modality === 'airbike' || modality === 'spin') {
      const curW = latest.workAvgW ?? latest.avgW;
      const prevW = prev ? (prev.workAvgW ?? prev.avgW) : null;
      const bits: string[] = [];
      if (curW != null) bits.push(`${curW} W`);
      else bits.push(fmtDur(latest.seconds));
      if (latest.maxHr != null) bits.push(`${latest.maxHr} bpm`);
      if (latest.z5Sec != null && latest.z5Sec > 0) bits.push(`${fmtDur(latest.z5Sec)} Z5`);
      primaryText = bits.join(' · ');

      if (prev) {
        const dBits: string[] = [];
        if (curW != null && prevW != null && curW !== prevW) dBits.push(signedInt(curW - prevW, ' W'));
        if (latest.maxHr != null && prev.maxHr != null && latest.maxHr !== prev.maxHr) dBits.push(signedInt(latest.maxHr - prev.maxHr, ' bpm'));
        deltaText = dBits.length ? `${dBits.join(' · ')} vs prev` : 'Matched prev';
      }
    } else if (modality === 'treadmill') {
      const distTxt = latest.distanceM ? `${(latest.distanceM / M_PER_MILE).toFixed(2)} mi` : fmtDur(latest.seconds);
      const paceTxt = latest.paceSecPerMi ? `${fmtPace(latest.paceSecPerMi)}/mi` : '';
      const hrTxt = latest.avgHr ? `${latest.avgHr} bpm` : '';
      primaryText = [distTxt, paceTxt, hrTxt].filter(Boolean).join(' · ');
      if (prev && latest.paceSecPerMi && prev.paceSecPerMi) {
        const diff = latest.paceSecPerMi - prev.paceSecPerMi;
        deltaText = diff === 0 ? 'Same pace' : `${diff < 0 ? '−' : '+'}${Math.abs(diff)}s/mi vs prev`;
      }
    } else {
      const distTxt = latest.distanceM ? `${(latest.distanceM / M_PER_MILE).toFixed(2)} mi` : fmtDur(latest.seconds);
      const packTxt = latest.packLb ? `${latest.packLb} lb` : '';
      const paceTxt = latest.paceSecPerMi ? `${fmtPace(latest.paceSecPerMi)}/mi` : '';
      primaryText = [distTxt, packTxt, paceTxt].filter(Boolean).join(' · ');
      if (prev && latest.distanceM && prev.distanceM) {
        const dMi = (latest.distanceM - prev.distanceM) / M_PER_MILE;
        if (Math.abs(dMi) >= 0.05) deltaText = `${dMi > 0 ? '+' : '−'}${Math.abs(dMi).toFixed(2)} mi vs prev`;
      }
    }

    rows.push({
      programKey,
      label: latest.programLabel,
      count: sessions.length,
      latest,
      prev,
      primaryText,
      deltaText,
      sessions,
    });
  }

  return rows.sort((a, b) => b.latest.startEpochMs - a.latest.startEpochMs);
}

/** Primary numeric metric value for plotting a single program's trend chart. */
export function trendMetricForRecord(
  r: CardioSessionRecord,
  modality: AnalyticsModality,
): { y: number; unit: string; fmt: (v: number) => string } | null {
  if (modality === 'airbike' || modality === 'spin') {
    const w = r.workAvgW ?? r.avgW;
    if (w != null && w > 0) return { y: w, unit: 'W', fmt: (v) => `${Math.round(v)}W` };
    if (r.maxHr != null && r.maxHr > 0) return { y: r.maxHr, unit: 'bpm', fmt: (v) => `${Math.round(v)}` };
    return null;
  }
  if (r.distanceM != null && r.distanceM > 0) {
    return { y: Number((r.distanceM / M_PER_MILE).toFixed(2)), unit: 'mi', fmt: (v) => v.toFixed(1) };
  }
  return { y: Math.round(r.seconds / 60), unit: 'min', fmt: (v) => `${Math.round(v)}m` };
}
