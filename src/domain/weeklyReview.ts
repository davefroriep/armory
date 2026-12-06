import {
  dayOfWeek, fmtWeekSpan, modalityOf, projectPlan, shiftYmd, slotKey,
  type ExtraWorkout, type ProjectedStep, type QueueState, type RollingPlan, type ScheduleEvent, type StripModality,
} from './plan';
import { sessionStats, type ExOf, type PRHit } from '../lifts/calc';
import type { Unit } from '../lifts/settings';
import { fmtDuration, fmtVolume, sessionPRs } from '../lifts/summary';
import type { LiftSession } from '../lifts/types';
import type { WorkoutMeta } from '../types';

export type WeekItemOutcome =
  | 'on_time'
  | 'moved_done'
  | 'done_early'
  | 'adhoc_done'
  | 'split_makeup'
  | 'skipped'
  | 'removed'
  | 'missed'
  | 'pending';

export interface WeekItem {
  id: string;
  planSlot?: string;
  stepIndex?: number;
  slotIndex?: number;
  stepSlotCount?: number;
  title: string;
  rawName: string;
  equipment: StripModality;
  programId?: string | null;
  plannedYmd: string | null;
  actualYmd: string | null;
  outcome: WeekItemOutcome;
  shiftDays: number;
  crossWeek: 'out_next' | 'in_prev' | null;
  moves: number;
  rollovers: number;
  unfinishedDeleted?: string;
  detail?: string;
  statsLine?: string;
}

export interface ReviewDay {
  ymd: string;
  dow: number;
  planned: WeekItem[];
  actual: WeekItem[];
}

export interface MoveConnector {
  itemId: string;
  fromDow: number;
  toDow: number;
  title: string;
  equipment: StripModality;
  outcome: WeekItemOutcome;
  shiftDays: number;
}

export interface WeeklyReport {
  weekSunYmd: string;
  weekSatYmd: string;
  span: string;
  isCurrentWeek: boolean;
  isFutureWeek: boolean;
  days: ReviewDay[];
  items: WeekItem[];
  connectors: MoveConnector[];
  exceptions: WeekItem[];
  counts: {
    planned: number;
    completed: number;
    onTime: number;
    movedDone: number;
    doneEarly: number;
    adhocDone: number;
    splitMakeup: number;
    skipped: number;
    removed: number;
    missed: number;
    pending: number;
    totalMoves: number;
    rollovers: number;
    unfinishedDeletes: number;
  };
  strength: {
    sessions: number;
    sets: number;
    volumeKg: number;
    prs: number;
  };
  cardio: {
    sessions: number;
    z2Min: number;
    z5Min: number;
    z5Sessions: number;
    totalMin: number;
    avgRpe: number | null;
  };
  debrief: string;
}

export interface WeekPulse {
  weeks: {
    weekSunYmd: string;
    span: string;
    execPct: number;
    completed: number;
    planned: number;
    onTime: number;
    movedDone: number;
    sets: number;
    volumeKg: number;
    cardioMin: number;
    z2Min: number;
    z5Min: number;
    friction: number;
  }[];
  current: WeeklyReport;
  avgVolumeKg: number;
  avgFriction: number;
  avgExecPct: number;
}

export type PatternTier = 'confirmed' | 'watchlist' | 'positive';

export interface PatternFinding {
  id: string;
  tier: PatternTier;
  title: string;
  evidence: string;
  summary: string;
  recommendation?: string;
  weeksAffected: number;
  exposures: number;
}

export interface PatternAnalysis {
  findings: PatternFinding[];
  trackedWeeksCount: number;
  hasSufficientHistory: boolean;
}

export interface WeeklyReportArgs {
  weekSunYmd: string;
  today: string;
  plan: RollingPlan;
  queue: QueueState;
  restDay: number | null;
  liftSessions: LiftSession[];
  workoutsMeta: WorkoutMeta[];
  exOf: ExOf;
  prs: Map<string, PRHit>;
  unit: Unit;
}

const DOW_SHORT = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

/** Returns Sunday (`YYYY-MM-DD`) of the Sun–Sat week containing `ymd`. */
export function weekSunOf(ymd: string): string {
  return shiftYmd(ymd, -dayOfWeek(ymd));
}

function localYmdFromMs(ms: number): string {
  const d = new Date(ms);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

function diffDays(a: string, b: string): number {
  const [y1, m1, d1] = a.split('-').map(Number);
  const [y2, m2, d2] = b.split('-').map(Number);
  const t1 = Date.UTC(y1, m1 - 1, d1);
  const t2 = Date.UTC(y2, m2 - 1, d2);
  return Math.round((t2 - t1) / 86_400_000);
}

/** Concise human-friendly title for cards, flow strips, and widgets. */
export function shortSlotTitle(name: string): string {
  const s = name
    .replace(/^Strength Train\s*[—-]\s*Wk\s*\d+\s*·\s*Day\s*\d+\s*/i, '')
    .replace(/^AirBike\s+Z5\s*[—-]\s*Norwegian\s*/i, 'AirBike Z5 ')
    .replace(/^AirBike\s+Z5\s*[—-]\s*Classic\s+VO2\s*/i, 'AirBike Z5 ')
    .replace(/^AirBike\s+Z5\s*[—-]\s*Billat\s*/i, 'AirBike Z5 ')
    .replace(/^AirBike\s+Z5\s*[—-]\s*/i, 'AirBike Z5 ')
    .replace(/^Spin\s+Bike\s+Z2\s*\((\d+m)\)/i, 'Spin Z2 $1')
    .replace(/^Treadmill\s+Galloway\s+Shakeout\s*\((\d+m)\)/i, 'Galloway $1')
    .replace(/^Treadmill\s+Galloway\s+/i, 'Galloway ')
    .trim();
  return s || name;
}

function inWeek(ymd: string | null | undefined, sun: string, sat: string): boolean {
  return !!ymd && ymd >= sun && ymd <= sat;
}

function isZ5Session(m: Pick<WorkoutMeta, 'programId' | 'name'>): boolean {
  if (m.programId && /^(n4x4|v5x3|b6030|sprint1020|p6x2|tabata|spin-n4x4|spin-v5x3|spin-b6030|spin-p6x2|tread-n4x4)$/i.test(m.programId)) {
    return true;
  }
  return /\bz5\b|vo2|4[x×]4|5[x×]3|60\/30|billat|norwegian/i.test(m.name);
}

function isZ2Session(m: Pick<WorkoutMeta, 'programId' | 'name'>): boolean {
  if (m.programId && /^(z2|spin-z2|spin-z2-25|spin-z2-20|tread-galloway-30-90|tread-galloway-30-60|tread-galloway-15|tread-incline-z2|tread-ruck-climb)$/i.test(m.programId)) return true;
  return /\bz2\b|zone\s*2/i.test(m.name);
}

function formatLiftStats(s: LiftSession, exOf: ExOf, prs: Map<string, PRHit>, unit: Unit): string {
  const st = sessionStats(s, exOf);
  const pr = sessionPRs(s, prs);
  return [
    fmtDuration(st.durationSec),
    `${st.sets} sets`,
    fmtVolume(st.volumeKg, unit),
    pr.count ? `★ ${pr.count} PR${pr.count > 1 ? 's' : ''}` : '',
  ].filter(Boolean).join(' · ');
}

function formatCardioStats(m: WorkoutMeta): string {
  const mins = Math.max(1, Math.round(m.seconds / 60));
  return [
    `${mins}m`,
    m.avgW > 0 ? `${Math.round(m.avgW)} W` : '',
    m.avgHr > 0 ? `${Math.round(m.avgHr)} bpm` : '',
    m.rpe != null ? `RPE ${m.rpe}` : '',
  ].filter(Boolean).join(' · ');
}

function formatShortDay(ymd: string): string {
  const d = dayOfWeek(ymd);
  return `${DOW_SHORT[d]} ${Number(ymd.slice(8))}`;
}

export function formatExceptionLine(it: WeekItem): string {
  const fromTxt = it.plannedYmd ? formatShortDay(it.plannedYmd) : '?';
  const toTxt = it.actualYmd ? formatShortDay(it.actualYmd) : '?';
  if (it.outcome === 'moved_done') {
    const delta = it.shiftDays > 0 ? ` (+${it.shiftDays}d)` : it.shiftDays < 0 ? ` (${it.shiftDays}d)` : '';
    return `${fromTxt} → ${toTxt}${delta} · ✓ Done`;
  }
  if (it.outcome === 'done_early') return `${fromTxt} → ${toTxt} · Done early`;
  if (it.outcome === 'split_makeup') return `Split makeup → ${toTxt}`;
  if (it.outcome === 'skipped') return `${fromTxt} · Skipped${it.detail ? ` (${it.detail})` : ''}`;
  if (it.outcome === 'removed') return `${fromTxt} · Deleted from schedule`;
  if (it.outcome === 'missed') {
    return it.rollovers > 0
      ? `${fromTxt} → ${toTxt} · Rolled over (${it.rollovers}×)`
      : `${fromTxt} · Slipped past due`;
  }
  return '';
}

/** Builds a comprehensive Sun–Sat Weekly Report combining scheduleLog, rolling projections, and completed workouts. */
export function buildWeeklyReport(
  args: WeeklyReportArgs,
  precomputedProj?: ProjectedStep[],
): WeeklyReport {
  const weekSunYmd = weekSunOf(args.weekSunYmd);
  const weekSatYmd = shiftYmd(weekSunYmd, 6);
  const todaySun = weekSunOf(args.today);
  const isCurrentWeek = weekSunYmd === todaySun;
  const isFutureWeek = weekSunYmd > todaySun;
  const proj = precomputedProj ?? projectPlan(args.plan, args.queue, args.today, args.restDay);

  const finishedLifts = args.liftSessions.filter((s) => s.status === 'done');
  const savedCardio = args.workoutsMeta.filter(
    (m) => m.status === 'saved' && (m.equipment !== 'strength' || m.programId === 'ruck'),
  );
  const weekLifts = finishedLifts.filter((s) => inWeek(localYmdFromMs(s.startMs), weekSunYmd, weekSatYmd));
  const weekCardio = savedCardio.filter((m) => inWeek(localYmdFromMs(m.startEpochMs), weekSunYmd, weekSatYmd));

  // Group scheduleLog events by planSlot
  const logBySlot = new Map<string, ScheduleEvent[]>();
  for (const ev of args.queue.scheduleLog ?? []) {
    const arr = logBySlot.get(ev.planSlot) ?? [];
    arr.push(ev);
    logBySlot.set(ev.planSlot, arr);
  }
  for (const arr of logBySlot.values()) {
    arr.sort((a, b) => a.ts - b.ts);
  }

  const slotProjMap = new Map<string, { p: ProjectedStep; si: number }>();
  for (const p of proj) {
    p.step.slots.forEach((_, si) => {
      slotProjMap.set(slotKey(p.step.index, si), { p, si });
    });
  }
  const extraMap = new Map<string, ExtraWorkout>();
  for (const x of args.queue.extras ?? []) {
    extraMap.set(`extra:${x.id}`, x);
  }

  // Collect all candidate planSlot keys touching [weekSunYmd .. weekSatYmd]
  const candidateKeys = new Set<string>();
  for (const [k, evs] of logBySlot) {
    if (evs.some((e) => inWeek(e.ymd, weekSunYmd, weekSatYmd) || inWeek(e.fromYmd, weekSunYmd, weekSatYmd) || inWeek(e.toYmd, weekSunYmd, weekSatYmd))) {
      candidateKeys.add(k);
    }
  }
  for (const [k, { p, si }] of slotProjMap) {
    const d = p.slotDates[si] ?? p.date;
    if (inWeek(d, weekSunYmd, weekSatYmd)) candidateKeys.add(k);
  }
  for (const [k, x] of extraMap) {
    if (inWeek(x.date, weekSunYmd, weekSatYmd) || inWeek(x.doneDate, weekSunYmd, weekSatYmd) || inWeek(x.skippedDate, weekSunYmd, weekSatYmd)) {
      candidateKeys.add(k);
    }
  }

  const claimedLiftIds = new Set<string>();
  const claimedCardioIds = new Set<string>();
  const items: WeekItem[] = [];
  let totalMoves = 0;
  let totalRollovers = 0;
  let unfinishedDeletes = 0;

  for (const key of candidateKeys) {
    const evs = logBySlot.get(key) ?? [];
    const projEntry = slotProjMap.get(key);
    const extra = extraMap.get(key);

    // Handle standalone session-level unfinished_deleted events (from freestyle sessions without planSlot)
    if (!projEntry && !extra && key.startsWith('session:')) {
      const delEv = evs.find((e) => e.action === 'unfinished_deleted');
      if (delEv) {
        unfinishedDeletes++;
        const sid = key.slice(8);
        const matchLift = weekLifts.find((l) => l.id === sid);
        if (matchLift) {
          claimedLiftIds.add(matchLift.id);
          const actualYmd = localYmdFromMs(matchLift.startMs);
          items.push({
            id: key,
            title: shortSlotTitle(matchLift.name),
            rawName: matchLift.name,
            equipment: 'strength',
            plannedYmd: actualYmd,
            actualYmd,
            outcome: 'adhoc_done',
            shiftDays: 0,
            crossWeek: null,
            moves: 0,
            rollovers: 0,
            unfinishedDeleted: delEv.detail,
            statsLine: formatLiftStats(matchLift, args.exOf, args.prs, args.unit),
          });
        }
      }
      continue;
    }

    const slot = projEntry ? projEntry.p.step.slots[projEntry.si] : undefined;
    const rawName = slot?.name ?? extra?.name ?? evs[0]?.slotName ?? key;
    const equipment: StripModality = slot ? modalityOf(slot) : extra ? modalityOf(extra) : evs[0]?.equipment ?? 'strength';
    const programId = slot?.programId ?? evs[0]?.programId ?? null;
    const stepIndex = projEntry?.p.step.index ?? evs.find((e) => e.stepIndex != null)?.stepIndex;
    const slotIndex = projEntry?.si ?? evs.find((e) => e.slotIndex != null)?.slotIndex;
    // Ruck rides along on Day 6 but is not a Z5 "double-session" pairing.
    const stepSlotCount = projEntry?.p.step.slots.filter((sl) => sl.programId !== 'ruck').length;

    const moveEvs = evs.filter((e) => e.action === 'pushed' || e.action === 'carried_over' || e.action === 'pulled_early');
    const rolloverEvs = evs.filter((e) => e.action === 'missed_rollover');
    const moves = moveEvs.length;
    const rollovers = rolloverEvs.length;
    const firstOriginEv = evs.find(
      (e) =>
        (e.action === 'pushed'
          || e.action === 'carried_over'
          || e.action === 'missed_rollover'
          || e.action === 'pulled_early'
          || e.action === 'skipped'
          || e.action === 'removed'
          || e.action === 'shifted'
          || e.action === 'unfinished_split')
        && !!e.fromYmd,
    );
    const projDate = projEntry ? (projEntry.p.slotDates[projEntry.si] ?? projEntry.p.date) : null;
    const terminalDoneEv = [...evs].reverse().find((e) => e.action === 'completed' || e.action === 'done_early');
    const terminalSkipEv = [...evs].reverse().find((e) => e.action === 'skipped' || e.action === 'shifted');
    const terminalRemoveEv = [...evs].reverse().find((e) => e.action === 'removed');
    const delSetsEv = evs.find((e) => e.action === 'unfinished_deleted');
    if (delSetsEv && inWeek(delSetsEv.ymd, weekSunYmd, weekSatYmd)) {
      unfinishedDeletes++;
    }

    const slotState = projEntry ? projEntry.p.slotStates[projEntry.si] : undefined;
    const isMakeupExtra = !!extra && extra.id.startsWith('makeup-');
    const isDone = slotState === 'done' || !!extra?.doneDate || !!terminalDoneEv;
    const isRemoved = !isDone && (slotState === 'removed' || !!terminalRemoveEv);
    const isSkipped = !isDone && !isRemoved && (slotState === 'skipped' || !!extra?.skippedDate || !!terminalSkipEv);

    let plannedYmd: string | null = firstOriginEv?.fromYmd
      ?? terminalDoneEv?.fromYmd
      ?? projDate
      ?? extra?.date
      ?? null;
    let actualYmd: string | null = null;

    if (isDone) {
      actualYmd = terminalDoneEv?.toYmd
        ?? extra?.doneDate
        ?? (slotState === 'done' ? projDate : null)
        ?? plannedYmd;
      if (!plannedYmd) plannedYmd = actualYmd;
    } else if (isRemoved) {
      actualYmd = terminalRemoveEv?.toYmd ?? projDate ?? plannedYmd;
    } else if (isSkipped) {
      actualYmd = terminalSkipEv?.toYmd ?? extra?.skippedDate ?? projDate ?? plannedYmd;
    } else {
      actualYmd = evs[evs.length - 1]?.toYmd ?? projDate ?? extra?.date ?? plannedYmd;
    }

    // Only keep items whose planned OR actual date falls in this week
    if (!inWeek(plannedYmd, weekSunYmd, weekSatYmd) && !inWeek(actualYmd, weekSunYmd, weekSatYmd)) {
      continue;
    }

    const shiftDays = plannedYmd && actualYmd ? diffDays(plannedYmd, actualYmd) : 0;
    let outcome: WeekItemOutcome = 'pending';
    if (isRemoved) {
      outcome = 'removed';
    } else if (isSkipped) {
      outcome = 'skipped';
    } else if (isDone) {
      if (isMakeupExtra) outcome = 'split_makeup';
      else if (terminalDoneEv?.action === 'done_early' || shiftDays < 0) outcome = 'done_early';
      else if (shiftDays > 0 || moves > 0 || rollovers > 0) outcome = 'moved_done';
      else outcome = 'on_time';
    } else if (rollovers > 0 || (actualYmd && actualYmd < args.today) || (plannedYmd && plannedYmd < args.today)) {
      outcome = 'missed';
    } else {
      outcome = 'pending';
    }

    const crossWeek: WeekItem['crossWeek'] = inWeek(plannedYmd, weekSunYmd, weekSatYmd) && !inWeek(actualYmd, weekSunYmd, weekSatYmd)
      ? 'out_next'
      : !inWeek(plannedYmd, weekSunYmd, weekSatYmd) && inWeek(actualYmd, weekSunYmd, weekSatYmd)
        ? 'in_prev'
        : null;

    // Match concrete workout log for stats
    let statsLine: string | undefined;
    if (isDone) {
      if (equipment === 'strength') {
        const ls = finishedLifts.find(
          (l) => !claimedLiftIds.has(l.id) && (l.planSlot === key || (!!actualYmd && localYmdFromMs(l.startMs) === actualYmd)),
        );
        if (ls) {
          claimedLiftIds.add(ls.id);
          statsLine = formatLiftStats(ls, args.exOf, args.prs, args.unit);
        }
      } else {
        const cm = savedCardio.find(
          (m) => !claimedCardioIds.has(m.id) && modalityOf(m) === equipment && (m.planSlot === key || (!!actualYmd && localYmdFromMs(m.startEpochMs) === actualYmd)),
        );
        if (cm) {
          claimedCardioIds.add(cm.id);
          statsLine = formatCardioStats(cm);
        }
      }
    }

    if (inWeek(plannedYmd, weekSunYmd, weekSatYmd) || inWeek(actualYmd, weekSunYmd, weekSatYmd)) {
      totalMoves += moveEvs.filter((e) => inWeek(e.ymd, weekSunYmd, weekSatYmd) || inWeek(e.fromYmd, weekSunYmd, weekSatYmd)).length;
      totalRollovers += rolloverEvs.filter((e) => inWeek(e.ymd, weekSunYmd, weekSatYmd) || inWeek(e.fromYmd, weekSunYmd, weekSatYmd)).length;
    }

    items.push({
      id: key,
      planSlot: key,
      stepIndex,
      slotIndex,
      stepSlotCount,
      title: shortSlotTitle(rawName),
      rawName,
      equipment,
      programId,
      plannedYmd,
      actualYmd,
      outcome,
      shiftDays,
      crossWeek,
      moves,
      rollovers,
      ...(delSetsEv ? { unfinishedDeleted: delSetsEv.detail } : {}),
      ...(terminalSkipEv?.detail ? { detail: terminalSkipEv.detail } : {}),
      ...(statsLine ? { statsLine } : {}),
    });
  }

  // Add unclaimed ad-hoc completed workouts inside the week (Rucks, custom lifts, freestyle rides)
  for (const ls of weekLifts) {
    if (claimedLiftIds.has(ls.id)) continue;
    const ymd = localYmdFromMs(ls.startMs);
    items.push({
      id: `lift:${ls.id}`,
      title: shortSlotTitle(ls.name),
      rawName: ls.name,
      equipment: 'strength',
      plannedYmd: ymd,
      actualYmd: ymd,
      outcome: 'adhoc_done',
      shiftDays: 0,
      crossWeek: null,
      moves: 0,
      rollovers: 0,
      statsLine: formatLiftStats(ls, args.exOf, args.prs, args.unit),
    });
  }
  for (const cm of weekCardio) {
    if (claimedCardioIds.has(cm.id)) continue;
    const ymd = localYmdFromMs(cm.startEpochMs);
    items.push({
      id: `cardio:${cm.id}`,
      title: shortSlotTitle(cm.name),
      rawName: cm.name,
      equipment: modalityOf(cm),
      programId: cm.programId ?? null,
      plannedYmd: ymd,
      actualYmd: ymd,
      outcome: 'adhoc_done',
      shiftDays: 0,
      crossWeek: null,
      moves: 0,
      rollovers: 0,
      statsLine: formatCardioStats(cm),
    });
  }

  // Build 7-day lanes & connectors
  const days: ReviewDay[] = Array.from({ length: 7 }, (_, dow) => ({
    ymd: shiftYmd(weekSunYmd, dow),
    dow,
    planned: [],
    actual: [],
  }));
  const connectors: MoveConnector[] = [];

  for (const it of items) {
    if (it.outcome !== 'adhoc_done' && it.outcome !== 'split_makeup' && inWeek(it.plannedYmd, weekSunYmd, weekSatYmd)) {
      const pDow = dayOfWeek(it.plannedYmd!);
      days[pDow].planned.push(it);
    }
    if (inWeek(it.actualYmd, weekSunYmd, weekSatYmd)) {
      const aDow = dayOfWeek(it.actualYmd!);
      days[aDow].actual.push(it);
    }
    if (
      it.outcome !== 'adhoc_done'
      && it.outcome !== 'split_makeup'
      && inWeek(it.plannedYmd, weekSunYmd, weekSatYmd)
      && inWeek(it.actualYmd, weekSunYmd, weekSatYmd)
      && it.plannedYmd !== it.actualYmd
    ) {
      connectors.push({
        itemId: it.id,
        fromDow: dayOfWeek(it.plannedYmd!),
        toDow: dayOfWeek(it.actualYmd!),
        title: it.title,
        equipment: it.equipment,
        outcome: it.outcome,
        shiftDays: it.shiftDays,
      });
    }
  }

  // Aggregate counts
  const plannedItems = items.filter((i) => i.outcome !== 'adhoc_done' && i.outcome !== 'split_makeup');
  const onTime = plannedItems.filter((i) => i.outcome === 'on_time').length;
  const movedDone = plannedItems.filter((i) => i.outcome === 'moved_done').length;
  const doneEarly = plannedItems.filter((i) => i.outcome === 'done_early').length;
  const skipped = plannedItems.filter((i) => i.outcome === 'skipped').length;
  const removed = plannedItems.filter((i) => i.outcome === 'removed').length;
  const missed = plannedItems.filter((i) => i.outcome === 'missed').length;
  const pending = plannedItems.filter((i) => i.outcome === 'pending').length;
  const adhocDone = items.filter((i) => i.outcome === 'adhoc_done').length;
  const splitMakeup = items.filter((i) => i.outcome === 'split_makeup').length;
  const completed = onTime + movedDone + doneEarly;

  const exceptions = items.filter(
    (i) =>
      i.outcome === 'moved_done'
      || i.outcome === 'done_early'
      || i.outcome === 'split_makeup'
      || i.outcome === 'skipped'
      || i.outcome === 'removed'
      || i.outcome === 'missed'
      || !!i.unfinishedDeleted,
  );

  // Strength & Cardio aggregates from actual logged workouts in [weekSun .. weekSat]
  let sets = 0;
  let volumeKg = 0;
  let prsCount = 0;
  for (const s of weekLifts) {
    const st = sessionStats(s, args.exOf);
    sets += st.sets;
    volumeKg += st.volumeKg;
    prsCount += sessionPRs(s, args.prs).count;
  }

  let z2Min = 0;
  let z5Min = 0;
  let z5Sessions = 0;
  let totalMin = 0;
  const rpes: number[] = [];
  for (const m of weekCardio) {
    const min = Math.round(m.seconds / 60);
    totalMin += min;
    if (isZ5Session(m)) {
      z5Min += min;
      z5Sessions++;
    } else if (isZ2Session(m)) {
      z2Min += min;
    }
    if (m.rpe != null) rpes.push(m.rpe);
  }
  for (const s of weekLifts) {
    if (s.rpe != null) rpes.push(s.rpe);
  }
  const avgRpe = rpes.length ? Math.round((rpes.reduce((a, b) => a + b, 0) / rpes.length) * 10) / 10 : null;

  const partialReport: Omit<WeeklyReport, 'debrief'> = {
    weekSunYmd,
    weekSatYmd,
    span: fmtWeekSpan(weekSunYmd),
    isCurrentWeek,
    isFutureWeek,
    days,
    items,
    connectors,
    exceptions,
    counts: {
      planned: plannedItems.length,
      completed,
      onTime,
      movedDone,
      doneEarly,
      adhocDone,
      splitMakeup,
      skipped,
      removed,
      missed,
      pending,
      totalMoves,
      rollovers: totalRollovers,
      unfinishedDeletes,
    },
    strength: {
      sessions: weekLifts.length,
      sets,
      volumeKg,
      prs: prsCount,
    },
    cardio: {
      sessions: weekCardio.length,
      z2Min,
      z5Min,
      z5Sessions,
      totalMin,
      avgRpe,
    },
  };

  return {
    ...partialReport,
    debrief: buildDebriefNarrative(partialReport),
  };
}

/** Concise 2–3 sentence plain-English weekly summary. */
export function buildDebriefNarrative(r: Omit<WeeklyReport, 'debrief'>, avgVolumeKg?: number): string {
  const { counts, strength, cardio } = r;
  if (counts.planned === 0 && counts.adhocDone === 0 && counts.splitMakeup === 0) {
    return r.isFutureWeek
      ? 'Upcoming week has no scheduled sessions in the current block yet.'
      : 'No scheduled or logged workouts in this Sun–Sat window.';
  }

  const parts: string[] = [];
  if (r.isCurrentWeek && counts.pending > 0) {
    const resolved = counts.completed + counts.skipped + counts.removed;
    parts.push(
      `Week in progress: ${counts.completed} of ${counts.planned} planned sessions finished so far`
      + (counts.pending ? ` (${counts.pending} remaining${resolved < counts.planned ? '' : ''}).` : '.'),
    );
  } else if (counts.planned > 0) {
    const pct = Math.round((counts.completed / counts.planned) * 100);
    const breakdown: string[] = [];
    if (counts.onTime > 0) breakdown.push(`${counts.onTime} on time`);
    if (counts.movedDone > 0) breakdown.push(`${counts.movedDone} moved & finished`);
    if (counts.doneEarly > 0) breakdown.push(`${counts.doneEarly} done early`);
    const brStr = breakdown.length ? ` (${breakdown.join(', ')})` : '';
    parts.push(`Completed ${counts.completed} of ${counts.planned} planned sessions (${pct}%)${brStr}.`);
  } else {
    parts.push(`Logged ${counts.adhocDone} unscheduled session${counts.adhocDone === 1 ? '' : 's'} this week.`);
  }

  const frictionBits: string[] = [];
  if (counts.movedDone > 0) {
    const movedEx = r.exceptions.find((e) => e.outcome === 'moved_done' && e.plannedYmd && e.actualYmd);
    if (movedEx?.plannedYmd && movedEx?.actualYmd) {
      frictionBits.push(
        `${movedEx.title} shifted ${DOW_SHORT[dayOfWeek(movedEx.plannedYmd)]} → ${DOW_SHORT[dayOfWeek(movedEx.actualYmd)]}`,
      );
    }
  }
  if (counts.skipped > 0) frictionBits.push(`${counts.skipped} skipped`);
  if (counts.removed > 0) frictionBits.push(`${counts.removed} deleted`);
  if (counts.missed > 0) frictionBits.push(`${counts.missed} slipped`);
  if (counts.unfinishedDeletes > 0) frictionBits.push(`${counts.unfinishedDeletes} session with deleted sets`);
  if (frictionBits.length) {
    parts.push(`Schedule friction: ${frictionBits.join(', ')}.`);
  } else if (counts.completed > 0 && counts.planned > 0 && !r.isCurrentWeek) {
    parts.push('Zero skips, deletions, or unplanned shifts.');
  }

  const loadBits: string[] = [];
  if (strength.sessions > 0) {
    let volNote = `${strength.sets} strength sets`;
    if (avgVolumeKg && avgVolumeKg > 0 && strength.volumeKg > 0) {
      const deltaPct = Math.round(((strength.volumeKg - avgVolumeKg) / avgVolumeKg) * 100);
      if (Math.abs(deltaPct) >= 12) volNote += ` (${deltaPct > 0 ? '+' : ''}${deltaPct}% tonnage vs 4-wk avg)`;
    }
    loadBits.push(volNote);
  }
  if (cardio.totalMin > 0) {
    loadBits.push(`${cardio.totalMin}m cardio`);
  }
  if (loadBits.length) {
    parts.push(`Logged ${loadBits.join(' + ')}${strength.prs > 0 ? ` with ${strength.prs} PR${strength.prs > 1 ? 's' : ''}` : ''}.`);
  }
  return parts.join(' ');
}

/** Computes a 4-week rolling Sun–Sat pulse ending at `weekSunYmd`. */
export function buildWeekPulse(args: WeeklyReportArgs): WeekPulse {
  const anchorSun = weekSunOf(args.weekSunYmd);
  const proj = projectPlan(args.plan, args.queue, args.today, args.restDay);
  const reports: WeeklyReport[] = [];
  for (let offset = -3; offset <= 0; offset++) {
    reports.push(buildWeeklyReport({ ...args, weekSunYmd: shiftYmd(anchorSun, offset * 7) }, proj));
  }

  const weeks = reports.map((r) => {
    const execPct = r.counts.planned > 0
      ? Math.round((r.counts.completed / r.counts.planned) * 100)
      : r.counts.adhocDone > 0 ? 100 : 0;
    const friction = r.counts.movedDone + r.counts.skipped + r.counts.removed + r.counts.missed + r.counts.unfinishedDeletes;
    return {
      weekSunYmd: r.weekSunYmd,
      span: r.span,
      execPct,
      completed: r.counts.completed,
      planned: r.counts.planned,
      onTime: r.counts.onTime,
      movedDone: r.counts.movedDone,
      sets: r.strength.sets,
      volumeKg: r.strength.volumeKg,
      cardioMin: r.cardio.totalMin,
      z2Min: r.cardio.z2Min,
      z5Min: r.cardio.z5Min,
      friction,
    };
  });

  const priorThree = weeks.slice(0, 3);
  const priorVols = priorThree.filter((w) => w.volumeKg > 0).map((w) => w.volumeKg);
  const avgVolumeKg = priorVols.length ? priorVols.reduce((a, b) => a + b, 0) / priorVols.length : 0;
  const priorActive = priorThree.filter((w) => w.planned > 0 || w.sets > 0 || w.cardioMin > 0);
  const avgFriction = priorActive.length
    ? Math.round((priorActive.reduce((a, b) => a + b.friction, 0) / priorActive.length) * 10) / 10
    : 0;
  const avgExecPct = priorActive.length
    ? Math.round(priorActive.reduce((a, b) => a + b.execPct, 0) / priorActive.length)
    : 0;

  const cur = reports[3];
  const current: WeeklyReport = {
    ...cur,
    debrief: buildDebriefNarrative(cur, avgVolumeKg),
  };

  return { weeks, current, avgVolumeKg, avgFriction, avgExecPct };
}

type ArchetypeKey = 'z5_paired' | 'z5_solo' | 'z2_cardio' | 'lower_1' | 'upper_1' | 'lower_2' | 'upper_2';

const ARCHETYPE_LABEL: Record<ArchetypeKey, string> = {
  z5_paired: 'Paired AirBike Z5 (double-session day)',
  z5_solo: 'Solo Z5 Cardio',
  z2_cardio: 'Midweek Zone 2 / Galloway',
  lower_1: 'Lower 1',
  upper_1: 'Upper 1',
  lower_2: 'Lower 2',
  upper_2: 'Upper 2',
};

function slotArchetype(it: WeekItem): ArchetypeKey | null {
  const n = it.rawName.toLowerCase();
  if (it.equipment === 'airbike' || /\bz5\b|vo2|4[x×]4|5[x×]3|60\/30/.test(n)) {
    return (it.stepSlotCount ?? 1) >= 2 ? 'z5_paired' : 'z5_solo';
  }
  if (it.equipment === 'spin' || it.equipment === 'treadmill' || /\bz2\b|galloway/.test(n)) {
    return 'z2_cardio';
  }
  if (n.includes('lower 1')) return 'lower_1';
  if (n.includes('upper 1')) return 'upper_1';
  if (n.includes('lower 2')) return 'lower_2';
  if (n.includes('upper 2')) return 'upper_2';
  return null;
}

/**
 * Multi-week Signal-vs-Noise Pattern Detector across a rolling 6-week window.
 * Suppresses 1-off noise, flags 2-week signals as Watchlist, and confirms patterns only at >= 3 weeks.
 */
export function analyzePatterns(args: WeeklyReportArgs): PatternAnalysis {
  const anchorSun = weekSunOf(args.weekSunYmd);
  const proj = projectPlan(args.plan, args.queue, args.today, args.restDay);
  const reports: WeeklyReport[] = [];
  for (let offset = -5; offset <= 0; offset++) {
    reports.push(buildWeeklyReport({ ...args, weekSunYmd: shiftYmd(anchorSun, offset * 7) }, proj));
  }

  const activeWeeks = reports.filter((r) => r.counts.planned > 0 || r.counts.adhocDone > 0);
  const trackedWeeksCount = activeWeeks.length;
  const findings: PatternFinding[] = [];

  // 1) Archetype friction analysis (moved / skipped / removed / missed)
  interface ArchBucket {
    exposures: number;
    frictionExposures: number;
    weeksWithFriction: Set<string>;
    weeksTotal: Set<string>;
    movedShifts: number[];
    movePairCounts: Map<string, number>;
    skipCount: number;
    onTimeStreak: number;
  }
  const archMap = new Map<ArchetypeKey, ArchBucket>();
  const ensureBucket = (k: ArchetypeKey): ArchBucket => {
    let b = archMap.get(k);
    if (!b) {
      b = {
        exposures: 0,
        frictionExposures: 0,
        weeksWithFriction: new Set(),
        weeksTotal: new Set(),
        movedShifts: [],
        movePairCounts: new Map(),
        skipCount: 0,
        onTimeStreak: 0,
      };
      archMap.set(k, b);
    }
    return b;
  };

  for (const r of activeWeeks) {
    for (const it of r.items) {
      if (it.outcome === 'pending' || it.outcome === 'adhoc_done' || it.outcome === 'split_makeup') continue;
      const arch = slotArchetype(it);
      if (!arch) continue;
      const b = ensureBucket(arch);
      b.exposures++;
      b.weeksTotal.add(r.weekSunYmd);

      const hasFriction =
        it.outcome === 'moved_done'
        || it.outcome === 'skipped'
        || it.outcome === 'removed'
        || it.outcome === 'missed';

      if (hasFriction) {
        b.frictionExposures++;
        b.weeksWithFriction.add(r.weekSunYmd);
        b.onTimeStreak = 0;
        if (it.outcome === 'moved_done' || it.outcome === 'missed') {
          if (it.shiftDays > 0) b.movedShifts.push(it.shiftDays);
          if (it.plannedYmd && it.actualYmd && it.plannedYmd !== it.actualYmd) {
            const pair = `${DOW_SHORT[dayOfWeek(it.plannedYmd)]} → ${DOW_SHORT[dayOfWeek(it.actualYmd)]}`;
            b.movePairCounts.set(pair, (b.movePairCounts.get(pair) ?? 0) + 1);
          }
        } else {
          b.skipCount++;
        }
      } else if (it.outcome === 'on_time' || it.outcome === 'done_early') {
        b.onTimeStreak++;
      }
    }
  }

  for (const [arch, b] of archMap) {
    const wkHits = b.weeksWithFriction.size;
    if (wkHits < 2) continue; // 1-off noise is suppressed

    const frictionPct = Math.round((b.frictionExposures / Math.max(1, b.exposures)) * 100);
    const topPair = [...b.movePairCounts.entries()].sort((a, c) => c[1] - a[1])[0]?.[0];
    const avgShift = b.movedShifts.length
      ? Math.round((b.movedShifts.reduce((a, c) => a + c, 0) / b.movedShifts.length) * 10) / 10
      : 0;

    if (wkHits >= 3 && b.exposures >= 4 && frictionPct >= 60) {
      const soloBucket = arch === 'z5_paired' ? archMap.get('z5_solo') : undefined;
      const soloDoneNote = soloBucket && soloBucket.exposures >= 2 && soloBucket.frictionExposures === 0
        ? ' Solo Z5 days finished 100% on time.'
        : '';
      const suggestion = arch === 'z5_paired'
        ? `Consider separating Z5 #1 from Upper 1 into its own day, or swapping Day 2/Day 3.${soloDoneNote}`
        : topPair
          ? `It repeatedly lands on ${topPair.split(' → ')[1]} (${topPair}) — consider anchoring it there directly.`
          : 'Consider adjusting its weekly slot or volume.';
      findings.push({
        id: `pat-arch-${arch}`,
        tier: 'confirmed',
        title: `${ARCHETYPE_LABEL[arch]} keeps shifting`,
        evidence: `${wkHits} of ${b.weeksTotal.size} weeks · ${frictionPct}% friction`,
        summary: `${ARCHETYPE_LABEL[arch]} moved or slipped in ${b.frictionExposures} of ${b.exposures} scheduled slots${avgShift > 0 ? ` (avg +${avgShift}d)` : ''}${topPair ? `, most often ${topPair}` : ''}.`,
        recommendation: suggestion,
        weeksAffected: wkHits,
        exposures: b.exposures,
      });
    } else if (wkHits >= 2) {
      findings.push({
        id: `watch-arch-${arch}`,
        tier: 'watchlist',
        title: `Watching: ${ARCHETYPE_LABEL[arch]}`,
        evidence: `${wkHits} of ${b.weeksTotal.size} weeks`,
        summary: `${ARCHETYPE_LABEL[arch]} shifted or skipped in ${wkHits} recent weeks${topPair ? ` (${topPair})` : ''}. Gathering another cycle before suggesting a schedule change.`,
        weeksAffected: wkHits,
        exposures: b.exposures,
      });
    }
  }

  // 2) Day-of-Week skip/miss hotspot (independent of archetype)
  const dowStats = Array.from({ length: 7 }, () => ({ exposures: 0, skippedOrMissed: 0, weeksHit: new Set<string>() }));
  for (const r of activeWeeks) {
    for (const it of r.items) {
      if (it.outcome === 'pending' || it.outcome === 'adhoc_done' || it.outcome === 'split_makeup' || !it.plannedYmd) continue;
      const dow = dayOfWeek(it.plannedYmd);
      dowStats[dow].exposures++;
      if (it.outcome === 'skipped' || it.outcome === 'removed' || it.outcome === 'missed') {
        dowStats[dow].skippedOrMissed++;
        dowStats[dow].weeksHit.add(r.weekSunYmd);
      }
    }
  }
  dowStats.forEach((ds, dow) => {
    const wkHits = ds.weeksHit.size;
    if (wkHits >= 3 && ds.exposures >= 4 && ds.skippedOrMissed / ds.exposures >= 0.6) {
      findings.push({
        id: `pat-dow-${dow}`,
        tier: 'confirmed',
        title: `${DOW_SHORT[dow]} slots rarely stick`,
        evidence: `${wkHits} weeks · ${ds.skippedOrMissed}/${ds.exposures} missed/skipped`,
        summary: `Workouts landing on ${DOW_SHORT[dow]} were skipped, deleted, or missed in ${ds.skippedOrMissed} of ${ds.exposures} exposures.`,
        recommendation: `Consider making ${DOW_SHORT[dow]} your fixed Rest Day or keeping it light.`,
        weeksAffected: wkHits,
        exposures: ds.exposures,
      });
    }
  });

  // 3) Positive streak highlight (max 1)
  const fullWeeksStreak = (() => {
    let streak = 0;
    for (let i = activeWeeks.length - 1; i >= 0; i--) {
      const r = activeWeeks[i];
      if (r.isCurrentWeek && r.counts.pending > 0) continue;
      if (r.counts.planned > 0 && r.counts.completed >= r.counts.planned) streak++;
      else break;
    }
    return streak;
  })();
  if (fullWeeksStreak >= 3) {
    findings.push({
      id: 'pos-streak-weeks',
      tier: 'positive',
      title: `${fullWeeksStreak}-week 100% completion streak`,
      evidence: `${fullWeeksStreak} consecutive weeks`,
      summary: `Every planned workout was completed across the last ${fullWeeksStreak} weeks.`,
      weeksAffected: fullWeeksStreak,
      exposures: fullWeeksStreak,
    });
  } else {
    for (const [arch, b] of archMap) {
      if (b.onTimeStreak >= 4 && b.frictionExposures === 0) {
        findings.push({
          id: `pos-arch-${arch}`,
          tier: 'positive',
          title: `${ARCHETYPE_LABEL[arch]} locked in`,
          evidence: `${b.onTimeStreak}/${b.exposures} on time`,
          summary: `${ARCHETYPE_LABEL[arch]} hit on schedule ${b.onTimeStreak} times in a row with zero friction.`,
          weeksAffected: b.weeksTotal.size,
          exposures: b.exposures,
        });
        break;
      }
    }
  }

  const order: Record<PatternTier, number> = { confirmed: 0, watchlist: 1, positive: 2 };
  findings.sort((a, b) => order[a.tier] - order[b.tier] || b.weeksAffected - a.weeksAffected);

  return {
    findings,
    trackedWeeksCount,
    hasSufficientHistory: trackedWeeksCount >= 2,
  };
}
