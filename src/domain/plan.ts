import type { Equipment } from '../types';
import type { ExerciseRx } from '../lifts/types';

export type StripModality = Equipment | 'ruck';

export const STRIP_MODALITY_ORDER: readonly StripModality[] = ['strength', 'ruck', 'treadmill', 'airbike', 'spin'];

export function stripModalityRank(m: StripModality): number {
  const idx = STRIP_MODALITY_ORDER.indexOf(m);
  return idx === -1 ? 99 : idx;
}

export function sortStripModalities(modalities: Iterable<StripModality>): StripModality[] {
  const seen = new Set<StripModality>(modalities);
  return STRIP_MODALITY_ORDER.filter((m) => seen.has(m));
}

export function modalityOf(item: { equipment: Equipment; programId?: string | null }): StripModality {
  return item.programId === 'ruck' ? 'ruck' : item.equipment;
}

export const isRuckItem = (x: { equipment: Equipment; programId?: string | null }): boolean => x.programId === 'ruck';
/** True for planned/extra items that are real lifting sessions (ruck rides on `equipment: 'strength'` + `programId: 'ruck'`). */
export const isLiftItem = (x: { equipment: Equipment; programId?: string | null }): boolean => x.equipment === 'strength' && x.programId !== 'ruck';

export interface PlanSlot {
  equipment: Equipment;
  /** Optional AirBike program id when applicable. */
  programId?: string;
  intervalsType: 'WeightTraining' | 'VirtualRide' | 'VirtualRun' | 'Walk';
  name: string;
  description: string;
  seconds: number;
}

export interface PlanStep {
  index: number;
  week: number;
  day: number;
  title: string;
  slots: PlanSlot[];
  /** Optional pinned YYYY-MM-DD date (e.g. a Sunday Race Day that must land even when Sunday is restDay). */
  fixedDate?: string;
}

export interface RollingPlan {
  id: string;
  title: string;
  steps: PlanStep[];
}

export type ScheduleEventAction =
  | 'pushed'
  | 'carried_over'
  | 'pulled_early'
  | 'skipped'
  | 'removed'
  | 'shifted'
  | 'missed_rollover'
  | 'completed'
  | 'done_early'
  | 'unfinished_split'
  | 'unfinished_deleted';

export interface ScheduleEvent {
  id: string;
  ts: number;
  /** Local YYYY-MM-DD when this event was recorded. */
  ymd: string;
  action: ScheduleEventAction;
  /** `"stepIndex:slotIndex"`, `"extra:<id>"`, or `"step:<index>"`. */
  planSlot: string;
  stepIndex?: number;
  slotIndex?: number;
  slotName: string;
  equipment: StripModality;
  programId?: string | null;
  /** Prior/original scheduled date (`YYYY-MM-DD`). */
  fromYmd?: string | null;
  /** Destination/actual date (`YYYY-MM-DD`). */
  toYmd?: string | null;
  detail?: string;
}

export interface QueueState {
  planId: string;
  /** 0-based index into `plan.steps` (`plan.steps.length` when finished). */
  stepIndex: number;
  /** Slot indices already completed within `stepIndex`. */
  completedSlots: number[];
  /** Actual completion dates (YYYY-MM-DD) by slot index within the active `stepIndex`. */
  completedSlotDates?: Record<number, string>;
  /** YYYY-MM-DD the active `stepIndex` is currently staged for (can be tomorrow if today finished). */
  stagedDate: string | null;
  /** Optional per-slot YYYY-MM-DD override when individual slots are pushed to tomorrow. */
  slotDates?: Record<number, string>;
  /** Future slots completed out of order: key `"${stepIndex}:${slotIndex}"` -> `"YYYY-MM-DD"`. */
  doneEarly?: Record<string, string>;
  /** Actual completion dates by `stepIndex` -> `"YYYY-MM-DD"`. */
  stepDates?: Record<number, string>;
  /** Skipped slots: key `"${stepIndex}:${slotIndex}"` -> `"YYYY-MM-DD"`. */
  skippedSlots?: Record<string, string>;
  /** Removed slots (dropped cleanly without `(skipped)` badge): key `"${stepIndex}:${slotIndex}"` -> `"YYYY-MM-DD"`. */
  removedSlots?: Record<string, string>;
  /** Individual slots carried forward ("Add to tomorrow") independently of queue advancement. */
  carryOver?: { planSlot: string; date: string }[];
  /** One-off carry-over / make-up workouts attached to specific dates (e.g. skipped exercises). */
  extras?: ExtraWorkout[];
  /** Intervals.icu activity IDs already consumed so we never double-advance. */
  consumedIds: string[];
  /** Append-only audit stream of schedule moves, skips, removals, rollovers, and completions. */
  scheduleLog?: ScheduleEvent[];
}

export interface ExtraWorkoutItem {
  exId: string;
  sets: number;
  ss?: boolean;
  rx?: ExerciseRx;
}

export interface ExtraWorkout {
  id: string;
  name: string;
  date: string;
  equipment: Equipment;
  /** `'ruck'` for carry-over / ad-hoc ruck sessions. */
  programId?: string;
  seconds: number;
  description: string;
  items?: ExtraWorkoutItem[];
  doneDate?: string;
  skippedDate?: string;
}

export const UPPER1_FINISH_ITEMS: ExtraWorkoutItem[] = [
  { exId: 'seated-dumbbell-shoulder-press', sets: 3, ss: true, rx: { reps: '8–10', rpe: 7.5 } },
  { exId: 'pull-up', sets: 3, rx: { reps: '6–10', rpe: 7.5 } },
  { exId: 'dumbbell-lateral-raise', sets: 3, ss: true, rx: { reps: '12–15', rpe: 8 } },
  { exId: 'cable-triceps-pushdown', sets: 3, rx: { reps: '12–15', rpe: '7–7.5' } },
];

export interface IntervalsActivityLite {
  id: string;
  name?: string;
  type?: string;
  start_date_local?: string;
  external_id?: string | null;
  paired_event_id?: number | null;
}

export type SlotState = 'pending' | 'done' | 'skipped' | 'removed';
export type StepStatus = 'done' | 'skipped' | 'removed' | 'early' | 'current' | 'upcoming';

export interface LocalTodayItem {
  planSlot: string;
  stepIndex: number;
  slotIndex: number;
  slot: PlanSlot;
  equipment: Equipment;
  programId: string | null;
  carried?: boolean;
  items?: ExtraWorkoutItem[];
}

export interface QueueOps {
  nextState: QueueState;
}

export const extraKey = (id: string): string => `extra:${id}`;

export function parseExtraKey(key: string | null | undefined): string | null {
  return key && key.startsWith('extra:') ? key.slice(6) : null;
}

const intervalsTypeFor = (eq: Equipment): PlanSlot['intervalsType'] =>
  eq === 'strength' ? 'WeightTraining' : eq === 'treadmill' ? 'VirtualRun' : 'VirtualRide';

const PREFIX = 'armory-q-';

export function isPlanExternalId(extId: string | null | undefined, planId?: string): boolean {
  if (!extId || !extId.startsWith(PREFIX)) return false;
  if (!planId) return true;
  return extId.startsWith(`${PREFIX}${planId}-s`);
}

export function parsePlanExternalId(extId: string | null | undefined): { planId: string; stepIndex: number; slotIndex: number } | null {
  if (!extId || !extId.startsWith(PREFIX)) return null;
  const m = extId.match(/^armory-q-(.+)-s(\d+)-(\d+)$/);
  if (!m) return null;
  return { planId: m[1], stepIndex: Number(m[2]), slotIndex: Number(m[3]) };
}

export function activityMatchesSlot(act: Pick<IntervalsActivityLite, 'type' | 'name'>, slot: PlanSlot): boolean {
  const t = (act.type ?? '').toLowerCase();
  if (slot.programId === 'ruck') return t === 'walk' || t === 'hike' || t === 'rucking';
  if (slot.equipment === 'strength') return t === 'weighttraining' || t === 'workout' || t === 'strengthtraining';
  if (slot.equipment === 'airbike' || slot.equipment === 'spin') return t === 'virtualride' || t === 'ride' || t === 'indoorcycling';
  if (slot.equipment === 'treadmill') return t === 'virtualrun' || t === 'run' || t === 'walk';
  return false;
}

export const slotKey = (stepIndex: number, slotIndex: number): string => `${stepIndex}:${slotIndex}`;

export function parseSlotKey(key: string | null | undefined): { stepIndex: number; slotIndex: number } | null {
  if (!key) return null;
  const m = key.match(/^(\d+):(\d+)$/);
  return m ? { stepIndex: Number(m[1]), slotIndex: Number(m[2]) } : null;
}

export const WEEK_THEMES: Record<number, string> = {
  1: '~60% Ramp · Base & Joint Tolerance (No Impact)',
  2: '~65% Ramp · Aerobic Volume (Final No-Impact Week)',
  3: '~70% Ramp · First Galloway 30s/90s Intro',
  4: '~75% Ramp · 1:1 Galloway (1m/1m) · 1× Z5',
  5: 'Disney Bridge Wk 1 · 2:1 Galloway (2m/1m) · 40m Long',
  6: 'Disney Bridge Wk 2 (Peak) · 3:1 Galloway (3m/1m) · 48m Peak',
  7: 'Taper & Dress Rehearsal · 4:1 Test · Drop Z5',
  8: 'Disney 10K Race Day (Fri Jan 8) & Post-Race Recovery',
  9: 'P2 Wk 1 · 25 lb Pack Intro · 4 mi Sat · 1× Z5 · Full P2 Hypertrophy',
  10: 'P2 Wk 2 · 25 lb Pack Build · 5 mi Sat · 1× Z5 · Full P2 Hypertrophy',
  11: 'P2 Wk 3 · 30 lb Pack Step-Up · 6 mi Sat · 1× Z5 · Full P2 Hypertrophy',
  12: 'P2 Wk 4 (Cutback) · 30 lb · 4 mi Sat · 1× Z5 · Absorb Block 1',
  13: 'P2 Wk 5 · Race Weight 35 lb · 7 mi Sat · 1× Z5 · Full P2 Hypertrophy',
  14: 'P2 Wk 6 · 35 lb Distance Build · 9 mi Sat · 1× Z5 · Full P2 Hypertrophy',
  15: 'P2 Wk 7 · 35 lb Endurance Push · 11 mi Sat · 1× Z5 · Full P2 Hypertrophy',
  16: 'P2 Wk 8 (Cutback) · 35 lb · 6 mi Sat · Crisp Z5 · Absorb 11-mi Jump',
  17: 'P2 Wk 9 · 35 lb Kit & Fuel Test · 13 mi Sat · 1× Z5 · Full Upper + Lower',
  18: 'P2 Wk 10 · 35 lb Long Build · 15 mi Sat · 1× Z5 · Full Upper + Lower Maint',
  19: 'P2 Wk 11 (PEAK) · 18 mi Dress Rehearsal @ 35 lb · Drop Z5 · Skip Thu DL',
  20: 'P2 Wk 12 · Absorb Peak · 12 mi @ 35 lb · No Z5 · Full Upper + Lower Maint',
  21: 'P2 Wk 13 (Taper Wk 1) · 8 mi Final Loaded Ruck · Final Lower Thu Apr 8',
  22: 'P2 Wk 14 · Race Week Taper → Tough Ruck Boston (Sun Apr 18 · 26.2 mi)',
};

/** Human-friendly week label (`Wk 1..8` for Phase 1, `P2 Wk 1..14` for Phase 2 weeks 9–22). */
export function fmtWeekLabel(week: number): string {
  return week > 8 ? `P2 Wk ${week - 8}` : `Wk ${week}`;
}

/** Compact week tab label (`Wk 1..8` or `W1..W14` inside the Phase 2 tab strip). */
export function fmtWeekTab(week: number): string {
  return week > 8 ? `W${week - 8}` : `Wk ${week}`;
}

export function ymdOf(y: number, m: number, d: number): string {
  const dt = new Date(y, m - 1, d);
  return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, '0')}-${String(dt.getDate()).padStart(2, '0')}`;
}

export function parseYmd(ymd: string): { y: number; m: number; d: number } {
  const [y, m, d] = ymd.split('-').map(Number);
  return { y, m, d };
}

export function shiftYmd(ymd: string, deltaDays: number): string {
  const { y, m, d } = parseYmd(ymd);
  return ymdOf(y, m, d + deltaDays);
}

/** Local day of week: 0 = Sun .. 6 = Sat. */
export function dayOfWeek(ymd: string): number {
  const { y, m, d } = parseYmd(ymd);
  return new Date(y, m - 1, d).getDay();
}

/** Skips `restDay` when scheduling future days (`0` = Sun .. `6` = Sat, `null` = none). */
export function nextTrainingDate(ymd: string, restDay: number | null): string {
  return restDay != null && dayOfWeek(ymd) === restDay ? shiftYmd(ymd, 1) : ymd;
}

type RoutineTag =
  | 'p2 lower 1'
  | 'p2 upper 1'
  | 'p2 lower 2'
  | 'p2 upper 2'
  | 'lower 1'
  | 'upper 1'
  | 'lower 2'
  | 'upper 2';
type CardioTag = 'z2' | 'z5';

function routineTag(name?: string): RoutineTag | null {
  const n = (name ?? '').toLowerCase();
  if (n.includes('p2 lower 1')) return 'p2 lower 1';
  if (n.includes('p2 upper 1')) return 'p2 upper 1';
  if (n.includes('p2 lower 2')) return 'p2 lower 2';
  if (n.includes('p2 upper 2')) return 'p2 upper 2';
  if (n.includes('lower 1')) return 'lower 1';
  if (n.includes('upper 1')) return 'upper 1';
  if (n.includes('lower 2')) return 'lower 2';
  if (n.includes('upper 2')) return 'upper 2';
  return null;
}

function cardioTag(name?: string): CardioTag | null {
  const n = (name ?? '').toLowerCase();
  if (/\bz2\b|zone\s*2/.test(n)) return 'z2';
  if (/\bz5\b|vo2|4[x×]4|5[x×]3|60\/30|billat|norwegian/.test(n)) return 'z5';
  return null;
}

function hasExplicitConflict(actName: string | undefined, slotName: string): boolean {
  const ar = routineTag(actName);
  const sr = routineTag(slotName);
  if (ar && sr && ar !== sr) return true;
  const ac = cardioTag(actName);
  const sc = cardioTag(slotName);
  return !!(ac && sc && ac !== sc);
}

function matchesExplicitTag(actName: string | undefined, slotName: string): boolean {
  const ar = routineTag(actName);
  const sr = routineTag(slotName);
  if (ar && sr && ar === sr) return true;
  const ac = cardioTag(actName);
  const sc = cardioTag(slotName);
  return !!(ac && sc && ac === sc);
}

/**
 * Default state starts at Step 2 (index 1: Wk 1 · Day 2 Upper 1 + Z5 #1)
 * because Day 1 was already completed on 2026-11-15.
 */
export const defaultQueueState = (): QueueState => ({
  planId: PHASE1_PLAN.id,
  stepIndex: 1,
  completedSlots: [],
  completedSlotDates: {},
  stagedDate: null,
  slotDates: {},
  consumedIds: [],
  scheduleLog: [],
});

/** Resolves the completion date of a slot on `stepIndex`, falling back through `doneEarly` and `scheduleLog`. */
export function inferSlotDoneDate(
  state: Pick<QueueState, 'completedSlotDates' | 'doneEarly' | 'scheduleLog'>,
  stepIndex: number,
  slotIndex: number,
  fallback: string,
): string {
  const direct = state.completedSlotDates?.[slotIndex];
  if (direct) return direct;
  const k = slotKey(stepIndex, slotIndex);
  const early = state.doneEarly?.[k];
  if (early) return early;
  const log = state.scheduleLog ?? [];
  for (let i = log.length - 1; i >= 0; i--) {
    const ev = log[i];
    if (ev.planSlot === k && (ev.action === 'completed' || ev.action === 'done_early')) {
      return ev.ymd;
    }
  }
  return fallback;
}

const scheduleEventDedupKey = (e: ScheduleEvent): string =>
  `${e.action}|${e.planSlot}|${e.fromYmd ?? ''}|${e.toYmd ?? ''}|${e.ymd}`;

/** Appends schedule events without duplicating identical same-day transitions, capped at `maxLen`. */
export function appendScheduleEvents(
  existing: ScheduleEvent[] | undefined,
  incoming: ScheduleEvent[],
  maxLen = 500,
): ScheduleEvent[] {
  const base = existing ? [...existing] : [];
  if (!incoming.length) return base.slice(-maxLen);
  const seen = new Set(base.map(scheduleEventDedupKey));
  for (const ev of incoming) {
    const dk = scheduleEventDedupKey(ev);
    if (seen.has(dk)) continue;
    seen.add(dk);
    base.push(ev);
  }
  return base.length > maxLen ? base.slice(-maxLen) : base;
}

const strengthSlot = (week: number, day: number, label: string, desc: string, mins = 50): PlanSlot => ({
  equipment: 'strength',
  intervalsType: 'WeightTraining',
  name: `Strength Train — Wk ${week} · Day ${day} ${label}`,
  description: desc,
  seconds: mins * 60,
});

const z5Slot = (programId: 'v5x3' | 'n4x4' | 'b6030', label: string, desc: string, mins: number): PlanSlot => ({
  equipment: 'airbike',
  programId,
  intervalsType: 'VirtualRide',
  name: label,
  description: desc,
  seconds: mins * 60,
});

const z2Slot = (mins: number, desc: string): PlanSlot => ({
  equipment: 'spin',
  programId: mins === 25 ? 'spin-z2-25' : mins === 20 ? 'spin-z2-20' : 'spin-z2',
  intervalsType: 'VirtualRide',
  name: `Spin Bike Z2 (${mins}m)`,
  description: desc,
  seconds: mins * 60,
});

/** Weekly ruck slot. Duration / distance / pack weight / indoor-outdoor are edited on the ruck screen (`#/strength/hr`). */
const ruckSlot = (name = 'Ruck', mins = 30, desc = 'Weekly ruck. Set time or distance, pack weight and indoor/outdoor on the ruck screen.'): PlanSlot => ({
  equipment: 'strength',
  programId: 'ruck',
  intervalsType: 'Walk',
  name,
  description: desc,
  seconds: mins * 60,
});

const p2StrengthSlot = (p2Week: number, day: number, label: string, desc: string, mins = 50): PlanSlot => ({
  equipment: 'strength',
  intervalsType: 'WeightTraining',
  name: `Strength Train — P2 Wk ${p2Week} · Day ${day} ${label}`,
  description: desc,
  seconds: mins * 60,
});

const runSlot = (programId: string, name: string, mins: number, desc: string): PlanSlot => ({
  equipment: 'treadmill',
  programId,
  intervalsType: 'VirtualRun',
  name,
  description: desc,
  seconds: mins * 60,
});

function buildPhase1Steps(): PlanStep[] {
  const baseWeeks = [
    {
      w: 1, pct: '~60%',
      z5a: z5Slot('v5x3', 'AirBike Z5 — Classic VO2 5×3', '5m WU + 5x3m @ 55 RPM (228 W) / 2m easy. Chase HR ≥ 90%.', 30),
      mid: [z2Slot(45, 'Zone 2 Spin: 45m @ 128-130 W (82-88 RPM, HR 122-132 bpm). No impact.')],
      z5b: [z5Slot('b6030', 'AirBike Z5 — Billat 60/30', '2x8x(60s @ 56 RPM / 30s float @ 40 RPM). Or 11.5m Z5 Snack.', 33)],
    },
    {
      w: 2, pct: '~65%',
      z5a: z5Slot('n4x4', 'AirBike Z5 — Norwegian 4×4', '5m WU + 4x4m @ 54 RPM (218 W) / 3m easy. Chase HR ≥ 90%.', 33),
      mid: [z2Slot(45, 'Zone 2 Spin: 45m @ 128-130 W (82-88 RPM, HR 122-132 bpm). Final no-impact week.')],
      z5b: [z5Slot('v5x3', 'AirBike Z5 — Classic VO2 5×3', '5m WU + 5x3m @ 55 RPM (228 W) / 2m easy. Or 10.5m express Z5 snack.', 30)],
    },
    {
      w: 3, pct: '~70%',
      z5a: z5Slot('n4x4', 'AirBike Z5 — Norwegian 4×4', '5m WU + 4x4m @ 54 RPM (218 W) / 3m easy. Chase HR ≥ 90%.', 33),
      mid: [
        runSlot('tread-galloway-30-90', 'Treadmill Galloway 30s/90s (20m)', 20, 'FIRST GALLOWAY: 30s easy jog / 90s walk x 8 @ 1.0% incline, 170-180 spm.'),
        z2Slot(25, 'Zone 2 Spin Top-Off: 25m @ 128-130 W (82-88 RPM, HR 122-132 bpm).'),
      ],
      z5b: [z5Slot('b6030', 'AirBike Z5 — Billat 60/30', '2x8x(60s @ 56 RPM / 30s float @ 40 RPM).', 33)],
    },
  ];

  const steps: PlanStep[] = [];
  const pushStep = (week: number, day: number, title: string, slots: PlanSlot[]) => {
    steps.push({ index: steps.length, week, day, title, slots });
  };

  for (const cfg of baseWeeks) {
    const w = cfg.w;
    pushStep(w, 1, `Wk ${w} · Day 1 — Lower 1 (Squat + Smith RDL)`, [
      strengthSlot(w, 1, 'Lower 1', `Low Bar Squat · Smith RDL · Calf Raise / Cable Crunch (${cfg.pct} ramp).`, 55),
    ]);
    pushStep(w, 2, `Wk ${w} · Day 2 — Upper 1 + Z5 #1`, [
      strengthSlot(w, 2, 'Upper 1', `Triceps Iso Primer · Bench / Smith Row · DB OHP / Pull-Up · Lat Raise / Pushdown (${cfg.pct}).`, 45),
      cfg.z5a,
    ]);
    pushStep(w, 3, `Wk ${w} · Day 3 — ${w < 3 ? 'Zone 2 Base' : 'Galloway + Zone 2'}`, cfg.mid);
    pushStep(w, 4, `Wk ${w} · Day 4 — Lower 2 (Deadlift + Split Squat)`, [
      strengthSlot(w, 4, 'Lower 2', `Deadlift · DB Bulgarian Split Squat · Calf Raise / Cable Crunch (${cfg.pct}).`, 55),
    ]);
    pushStep(w, 5, `Wk ${w} · Day 5 — Upper 2`, [
      strengthSlot(w, 5, 'Upper 2', `Triceps Iso Primer · Smith OHP / Lat Pulldown · Chest Fly / DB Row · Rear Delt / Curl (${cfg.pct}).`, 45),
    ]);
    // Step 17 (Wk 3 · Day 6): drop Ruck until after Disney 10K; keep AirBike Z5 Billat 60/30.
    pushStep(
      w,
      6,
      w < 3 ? `Wk ${w} · Day 6 — Z5 #2 + Ruck` : `Wk ${w} · Day 6 — Z5 #2`,
      w < 3 ? [...cfg.z5b, ruckSlot()] : cfg.z5b,
    );
  }

  // Week 4 (Steps 18–23): 1:1 Galloway (1m/1m), Spin Z2 & Rucks dropped, Z5 1×/wk
  pushStep(4, 1, 'Wk 4 · Day 1 — Lower 1 + Galloway 1:1 (20m)', [
    strengthSlot(4, 1, 'Lower 1', 'Low Bar Squat · Smith RDL · Calf Raise / Cable Crunch (~75% ramp · crisp RPE 7-8).', 55),
    runSlot('tread-galloway-1-1-20', 'Galloway 1:1 (20m)', 20, '1:1 intro · 8 × (1:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph).'),
  ]);
  pushStep(4, 2, 'Wk 4 · Day 2 — Upper 1', [
    strengthSlot(4, 2, 'Upper 1', 'Triceps Iso Primer · Bench / Smith Row · DB OHP / Pull-Up · Lat Raise / Pushdown (~75%).', 45),
  ]);
  pushStep(4, 3, 'Wk 4 · Day 3 — Galloway 1:1 Long (28m)', [
    runSlot('tread-galloway-1-1-28', 'Galloway 1:1 (28m)', 28, '1:1 long · 12 × (1:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph).'),
  ]);
  pushStep(4, 4, 'Wk 4 · Day 4 — Lower 2 (Deadlift + Split Squat)', [
    strengthSlot(4, 4, 'Lower 2', 'Deadlift · DB Bulgarian Split Squat · Calf Raise / Cable Crunch (~75% · crisp RPE 7-8).', 55),
  ]);
  pushStep(4, 5, 'Wk 4 · Day 5 — Upper 2 + Galloway 1:1 (25m)', [
    strengthSlot(4, 5, 'Upper 2', 'Triceps Iso Primer · Smith OHP / Lat Pulldown · Chest Fly / DB Row · Rear Delt / Curl (~75%).', 45),
    runSlot('tread-galloway-1-1-25', 'Galloway 1:1 (25m)', 25, '1:1 consolidation · 10 × (1:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph).'),
  ]);
  pushStep(4, 6, 'Wk 4 · Day 6 — Z5 (Classic VO2 5×3)', [
    z5Slot('v5x3', 'AirBike Z5 — Classic VO2 5×3', '5m WU + 5x3m @ 58 RPM / 2m easy. Weekly VO2 stimulus.', 30),
  ]);

  // Week 5 (Steps 24–29): Disney Bridge Wk 1 — 2:1 Galloway (2m/1m), 40m Long
  pushStep(5, 1, 'Wk 5 · Day 1 — Lower 1 + Galloway 2:1 (25m)', [
    strengthSlot(5, 1, 'Lower 1', 'Low Bar Squat · Smith RDL · Calf Raise / Cable Crunch (crisp RPE 7-8).', 55),
    runSlot('tread-galloway-2-1-25', 'Galloway 2:1 (25m)', 25, '2:1 intro · 7 × (2:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph).'),
  ]);
  pushStep(5, 2, 'Wk 5 · Day 2 — Upper 1', [
    strengthSlot(5, 2, 'Upper 1', 'Triceps Iso Primer · Bench / Smith Row · DB OHP / Pull-Up · Lat Raise / Pushdown.', 45),
  ]);
  pushStep(5, 3, 'Wk 5 · Day 3 — Galloway 2:1 Long (40m)', [
    runSlot('tread-galloway-2-1-40', 'Galloway 2:1 Long (40m)', 40, '2:1 long run · 12 × (2:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph).'),
  ]);
  pushStep(5, 4, 'Wk 5 · Day 4 — Lower 2 (Deadlift + Split Squat)', [
    strengthSlot(5, 4, 'Lower 2', 'Deadlift · DB Bulgarian Split Squat · Calf Raise / Cable Crunch (crisp RPE 7-8).', 55),
  ]);
  pushStep(5, 5, 'Wk 5 · Day 5 — Upper 2 + Galloway 2:1 (30m)', [
    strengthSlot(5, 5, 'Upper 2', 'Triceps Iso Primer · Smith OHP / Lat Pulldown · Chest Fly / DB Row · Rear Delt / Curl.', 45),
    runSlot('tread-galloway-2-1-30', 'Galloway 2:1 (30m)', 30, '2:1 consolidation · 9 × (2:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph).'),
  ]);
  pushStep(5, 6, 'Wk 5 · Day 6 — Z5 (Norwegian 4×4)', [
    z5Slot('n4x4', 'AirBike Z5 — Norwegian 4×4', '5m WU + 4x4m @ 58 RPM / 3m easy. Weekly VO2 stimulus.', 33),
  ]);

  // Week 6 (Steps 30–35): Disney Bridge Wk 2 (Peak) — 3:1 Galloway (3m/1m), 48m Peak
  pushStep(6, 1, 'Wk 6 · Day 1 — Lower 1 + Galloway 3:1 (25m)', [
    strengthSlot(6, 1, 'Lower 1', 'Low Bar Squat · Smith RDL · Calf Raise / Cable Crunch (crisp RPE 7-8).', 55),
    runSlot('tread-galloway-3-1-25', 'Galloway 3:1 (25m)', 25, '3:1 intro · 5 × (3:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph).'),
  ]);
  pushStep(6, 2, 'Wk 6 · Day 2 — Upper 1', [
    strengthSlot(6, 2, 'Upper 1', 'Triceps Iso Primer · Bench / Smith Row · DB OHP / Pull-Up · Lat Raise / Pushdown.', 45),
  ]);
  pushStep(6, 3, 'Wk 6 · Day 3 — Galloway 3:1 Peak (48m)', [
    runSlot('tread-galloway-3-1-48', 'Galloway 3:1 Peak (48m)', 48, 'Peak long run · 11 × (3:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph).'),
  ]);
  pushStep(6, 4, 'Wk 6 · Day 4 — Lower 2 (Deadlift + Split Squat)', [
    strengthSlot(6, 4, 'Lower 2', 'Deadlift · DB Bulgarian Split Squat · Calf Raise / Cable Crunch (crisp RPE 7-8).', 55),
  ]);
  pushStep(6, 5, 'Wk 6 · Day 5 — Upper 2 + Galloway 3:1 (30m)', [
    strengthSlot(6, 5, 'Upper 2', 'Triceps Iso Primer · Smith OHP / Lat Pulldown · Chest Fly / DB Row · Rear Delt / Curl.', 45),
    runSlot('tread-galloway-3-1-30', 'Galloway 3:1 (30m)', 30, '3:1 consolidation · 6 × (3:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph).'),
  ]);
  pushStep(6, 6, 'Wk 6 · Day 6 — Z5 (Classic VO2 5×3)', [
    z5Slot('v5x3', 'AirBike Z5 — Classic VO2 5×3', '5m WU + 5x3m @ 58 RPM / 2m easy. Final pre-race VO2 stimulus.', 30),
  ]);

  // Week 7 (Steps 36–41): Taper & Dress Rehearsal — 4:1 Test, Drop Z5, Crisp Lower
  pushStep(7, 1, 'Wk 7 · Day 1 — Lower 1 (Taper) + Galloway 4:1 Test (25m)', [
    strengthSlot(7, 1, 'Lower 1', 'Taper · Low Bar Squat · Smith RDL · Calf Raise / Cable Crunch (2-3 crisp sets @ RPE 7).', 45),
    runSlot('tread-galloway-4-1-25', 'Galloway 4:1 Test (25m)', 25, '4:1 test · 4 × (4:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph).'),
  ]);
  pushStep(7, 2, 'Wk 7 · Day 2 — Upper 1', [
    strengthSlot(7, 2, 'Upper 1', 'Triceps Iso Primer · Bench / Smith Row · DB OHP / Pull-Up · Lat Raise / Pushdown.', 45),
  ]);
  pushStep(7, 3, 'Wk 7 · Day 3 — Galloway 4:1 Dress Rehearsal (35m)', [
    runSlot('tread-galloway-4-1-35', 'Galloway 4:1 Dress (35m)', 35, 'Dress rehearsal · 6 × (4:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph).'),
  ]);
  pushStep(7, 4, 'Wk 7 · Day 4 — Lower 2 (Taper)', [
    strengthSlot(7, 4, 'Lower 2', 'Taper · Deadlift · DB Bulgarian Split Squat · Calf Raise / Cable Crunch (2 crisp sets @ RPE 7).', 40),
  ]);
  pushStep(7, 5, 'Wk 7 · Day 5 — Upper 2', [
    strengthSlot(7, 5, 'Upper 2', 'Triceps Iso Primer · Smith OHP / Lat Pulldown · Chest Fly / DB Row · Rear Delt / Curl.', 45),
  ]);
  pushStep(7, 6, 'Wk 7 · Day 6 — Galloway 3:1 Shakeout (20m)', [
    runSlot('tread-galloway-3-1-20', 'Galloway 3:1 Shakeout (20m)', 20, 'Race-week shakeout · 4 × (3:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph).'),
  ]);

  // Week 8 (Steps 42–43): Race Eve & Disney 10K
  pushStep(8, 1, 'Wk 8 · Day 1 — Pre-Race Walk / Shakeout (15m)', [
    runSlot('tread-free', 'Free Run / Walk (15m)', 15, 'Easy 15m leg flush / walk before Disney 10K.'),
  ]);
  pushStep(8, 2, 'Wk 8 · Day 2 — Disney 10K Race Day (6.2 mi)', [
    runSlot('tread-disney-10k', 'Disney 10K Race (4:1)', 74, 'Race day 6.2 mi · Switch Source Pill to Outdoor GPS (3:1 or 4:1 per feel).'),
  ]);

  return steps;
}

export const PHASE1_PLAN: RollingPlan = {
  id: 'phase1',
  title: 'Armory Hybrid: Phase 1 → Disney 10K',
  steps: buildPhase1Steps(),
};

/**
 * Holiday-compressed Disney 10K finish (42 steps): preserves Steps 0–25 identically, keeps
 * Sunday rest days (Dec 27 & Jan 3), and folds Wk 6 Upper 1 + Peak 48m (Mon Dec 28) and
 * Wk 7 Lower 2 Taper + Dress Rehearsal 35m (Mon Jan 4) into AM/PM two-a-days so every
 * workout is retained and Disney 10K lands cleanly on Fri Jan 8, 2027 starting Tue Dec 22.
 */
function buildPhase1Disney10kSteps(): PlanStep[] {
  const steps: PlanStep[] = PHASE1_PLAN.steps.slice(0, 26).map((st) => ({
    ...st,
    slots: st.slots.map((sl) => ({ ...sl })),
  }));
  const pushStep = (week: number, day: number, title: string, slots: PlanSlot[]) => {
    steps.push({ index: steps.length, week, day, title, slots });
  };

  // Week 5 remainder (Steps 26–29 · Tue Dec 22 – Fri Dec 25): 2:1 Galloway + Z5 #1
  pushStep(5, 3, 'Wk 5 · Day 3 — Galloway 2:1 Long (40m)', [
    runSlot('tread-galloway-2-1-40', 'Galloway 2:1 Long (40m)', 40, '2:1 long run · 12 × (2:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph).'),
  ]);
  pushStep(5, 4, 'Wk 5 · Day 4 — Lower 2 (Deadlift + Split Squat)', [
    strengthSlot(5, 4, 'Lower 2', 'Deadlift · DB Bulgarian Split Squat · Calf Raise / Cable Crunch (crisp RPE 7-8).', 55),
  ]);
  pushStep(5, 5, 'Wk 5 · Day 5 — Upper 2 + Galloway 2:1 (30m)', [
    strengthSlot(5, 5, 'Upper 2', 'Triceps Iso Primer · Smith OHP / Lat Pulldown · Chest Fly / DB Row · Rear Delt / Curl.', 45),
    runSlot('tread-galloway-2-1-30', 'Galloway 2:1 (30m)', 30, '2:1 consolidation · 9 × (2:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph).'),
  ]);
  pushStep(5, 6, 'Wk 5 · Day 6 — Z5 (Norwegian 4×4)', [
    z5Slot('n4x4', 'AirBike Z5 — Norwegian 4×4', '5m WU + 4x4m @ 58 RPM / 3m easy. Weekly VO2 stimulus.', 33),
  ]);

  // Week 6 (Steps 30–34 · Sat Dec 26, [Sun Dec 27 REST], Mon Dec 28 – Thu Dec 31): Option C Peak 3:1
  pushStep(6, 1, 'Wk 6 · Day 1 — Galloway 3:1 (25m) + Lower 1', [
    runSlot('tread-galloway-3-1-25', 'Galloway 3:1 (25m)', 25, 'Run FIRST (ideal outdoor GPS test) · 5 × (3:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph).'),
    strengthSlot(6, 1, 'Lower 1', 'Low Bar Squat · Smith RDL · Calf Raise / Cable Crunch (cap 3 crisp sets @ RPE 7, no PRs).', 50),
  ]);
  pushStep(6, 2, 'Wk 6 · Day 2 — Galloway 3:1 Peak (48m) + Upper 1', [
    runSlot('tread-galloway-3-1-48', 'Galloway 3:1 Peak (48m)', 48, 'KEYSTONE RUN FIRST · 11 × (3:00/1:00 @ 5.5/3.1 mph) · test race shoes, sodium & 1 gel @ ~30m.'),
    strengthSlot(6, 2, 'Upper 1', 'Triceps Iso Primer · Bench / Smith Row · DB OHP / Pull-Up · Lat Raise / Pushdown.', 45),
  ]);
  pushStep(6, 3, 'Wk 6 · Day 3 — Lower 2 (Trimmed)', [
    strengthSlot(6, 3, 'Lower 2', 'Deadlift 2-3×5 @ 275-295 (RPE 6.5-7) · drop/halve Split Squats · light 2×10 calves · Cable Crunch.', 40),
  ]);
  pushStep(6, 4, 'Wk 6 · Day 4 — Upper 2 + Galloway 3:1 (30m)', [
    strengthSlot(6, 4, 'Upper 2', 'Triceps Iso Primer · Smith OHP / Lat Pulldown · Chest Fly / DB Row · Rear Delt / Curl.', 45),
    runSlot('tread-galloway-3-1-30', 'Galloway 3:1 (30m)', 30, '3:1 consolidation · 6 × (3:00 jog @ 5.5 mph / 1:00 walk @ 3.1 mph).'),
  ]);
  pushStep(6, 5, 'Wk 6 · Day 5 — Z5 Sharpener (3–4×3)', [
    z5Slot('v5x3', 'AirBike Z5 — Short Sharpener (3–4×3)', '3–4 × 3:00 @ RPE 7.5 (~56–57 RPM) — or swap to 20m Z2 Spin if work steps are high.', 24),
  ]);

  // Week 7 (Steps 35–39 · Fri Jan 1 – Sat Jan 2, [Sun Jan 3 REST], Mon Jan 4 – Wed Jan 6): Option C Race-Peak Taper
  pushStep(7, 1, 'Wk 7 · Day 1 — Final Lower 1 (Taper) + Galloway 3:1 (25m)', [
    strengthSlot(7, 1, 'Lower 1', 'FINAL LOWER LIFT (T-7d) · 2 crisp sets @ 75–80% RPE 6.5–7, skip/light calves.', 35),
    runSlot('tread-galloway-3-1-25', 'Galloway 3:1 (25m)', 25, '3:1 taper run · 5 × (3:00/1:00) · 2:1 / 3:1 / 4:1 toggle live.'),
  ]);
  pushStep(7, 2, 'Wk 7 · Day 2 — Upper 1 (Taper)', [
    strengthSlot(7, 2, 'Upper 1', 'Taper · 2 crisp sets/ex @ RPE 7 (~30–35m).', 35),
  ]);
  pushStep(7, 3, 'Wk 7 · Day 3 — Galloway 3:1 Dress Rehearsal (35m)', [
    runSlot('tread-galloway-3-1-35', 'Galloway 3:1 Dress (35m)', 35, 'Outdoor GPS dress rehearsal (Lower 2 dropped) · 8 × (3:00/1:00) · race kit, earbuds & sodium.'),
  ]);
  pushStep(7, 4, 'Wk 7 · Day 4 — Upper 2 (Taper)', [
    strengthSlot(7, 4, 'Upper 2', 'Taper · 2 crisp sets/ex @ RPE 6.5–7 (~25–30m, zero grind).', 30),
  ]);
  pushStep(7, 5, 'Wk 7 · Day 5 — Galloway 3:1 Shakeout (20m)', [
    runSlot('tread-galloway-3-1-20', 'Galloway 3:1 Shakeout (20m)', 20, 'Race-week shakeout · 4 × (3:00/1:00) · finish snappier · start carb/sodium top-off · bank 8+ h sleep.'),
  ]);

  // Week 8 (Steps 40–41 · Thu Jan 7 – Fri Jan 8): Race Eve & Disney 10K
  pushStep(8, 1, 'Wk 8 · Day 1 — Travel / Expo (Optional 15m Walk)', [
    runSlot('tread-free', 'Free Run / Walk (15m)', 15, 'Skip if flying/doing Expo · compression socks, electrolytes, low-fiber high-carb dinner by 6 PM.'),
  ]);
  pushStep(8, 2, 'Wk 8 · Day 2 — Disney 10K Race Day (6.2 mi)', [
    runSlot('tread-disney-10k', 'Disney 10K Race (3:1)', 100, 'Race day 6.2 mi · Switch to Outdoor GPS · 100m buffer, 3:1 default (2:1/3:1/4:1 live toggle), 0s WU.'),
  ]);

  return steps;
}

export const PHASE1_DISNEY_10K_PLAN: RollingPlan = {
  id: 'phase1-disney10k',
  title: 'Armory Hybrid: Phase 1 → Disney 10K',
  steps: buildPhase1Disney10kSteps(),
};

/**
 * Unified Phase 1 (Disney 10K) + 14-week Phase 2 (Tough Ruck Boston, Sun Apr 18, 2027) rolling block:
 * preserves Steps 0–41 identically (with the live Dec 28 peak taper baked into Steps 33–41 so switching
 * from `phase1-disney10k` keeps active stepIndex & completed history 1:1 intact), adds Sat Jan 9 post-Disney
 * recovery (Step 42), then runs 14 Mon–Sat weeks (Steps 43–126, Wk 9–22) into pinned Sunday Race Day (Step 127).
 */
function buildPhase2ToughRuckSteps(): PlanStep[] {
  const steps: PlanStep[] = PHASE1_DISNEY_10K_PLAN.steps.slice(0, 33).map((st) => ({
    ...st,
    slots: st.slots.map((sl) => ({ ...sl })),
  }));
  const pushStep = (week: number, day: number, title: string, slots: PlanSlot[], fixedDate?: string) => {
    steps.push({
      index: steps.length,
      week,
      day,
      title,
      slots,
      ...(fixedDate ? { fixedDate } : {}),
    });
  };

  // Steps 33–41: Option B Disney 10K peak taper (Thu Dec 31 Final Lower → Sun Jan 3 Outdoor Dress Rehearsal → Mon Jan 4 Rest → Fri Jan 8 Race Day)
  pushStep(6, 3, 'Wk 6 · Day 3 — Final Lower (Lower 2 Trimmed)', [
    strengthSlot(6, 3, 'Lower 2', 'FINAL LOWER LIFT (8d out) · Deadlift 2×5 @ 275–295 (RPE 6.5–7) · skip Split Squats · light 2×10 calves · 2×10 Cable Crunch (~30m).', 30),
  ]);
  pushStep(6, 4, 'Wk 6 · Day 4 — Taper Run #1 · Galloway 3:1 (30m)', [
    runSlot('tread-galloway-3-1-30', 'Galloway 3:1 (30m)', 30, 'Taper Run #1 (Treadmill) · 6 × (3:00/1:00) · cap HR < 158 (5.0–5.2 mph on 3:1 or 2:1 @ 5.5) · includes last-rest T101 0%→1% deck check.'),
  ]);
  pushStep(7, 1, 'Wk 7 · Day 1 — Upper 1 (Taper)', [
    strengthSlot(7, 1, 'Upper 1', 'Holiday taper · 2 crisp working sets/ex @ RPE 7 (275×5, 5 bench · zero AMRAP grind · ~30m).', 30),
  ]);
  pushStep(7, 2, 'Wk 7 · Day 2 — Taper Run #2 · Dress Rehearsal (35m)', [
    runSlot('tread-galloway-3-1-35', 'Galloway 3:1 Dress (35m)', 35, 'Taper Run #2 · Outdoor GPS in daylight (Sun Jan 3) · 8 × (3:00/1:00) · race shoes, kit & sodium · cap HR < 160.'),
  ], '2027-01-03');
  pushStep(7, 3, 'Wk 7 · Day 3 — Full Rest (Optional 15m Walk)', [
    runSlot('tread-free', 'Rest Day (Optional 15m Walk)', 15, 'Absorb Dress Rehearsal · tap ⋯ → Remove workout for full rest (keeps Tue–Fri locked) or log an easy 15m walk.'),
  ]);
  pushStep(7, 4, 'Wk 7 · Day 4 — Upper 2 (Light Taper)', [
    strengthSlot(7, 4, 'Upper 2', 'Light taper · 2 crisp sets/ex @ RPE 6.5 (~25m, zero grind or soreness).', 25),
  ]);
  pushStep(7, 5, 'Wk 7 · Day 5 — Taper Run #3 · Shakeout (20m)', [
    runSlot('tread-galloway-3-1-20', 'Galloway 3:1 Shakeout (20m)', 20, 'Taper Run #3 · 4 × (3:00/1:00) easy (~5.0–5.2 mph, HR < 148) · start carb + sodium top-off · bank 8h sleep.'),
  ]);
  pushStep(8, 1, 'Wk 8 · Day 1 — Travel / Expo (Optional 15m Walk)', [
    runSlot('tread-free', 'Travel / Expo (Optional 15m Walk)', 15, 'Skip if flying/doing Expo · stay off feet, electrolytes + carbs, low-fiber dinner by 6 PM, early bed.'),
  ]);
  pushStep(8, 2, 'Wk 8 · Day 2 — Disney 10K Race Day (6.2 mi)', [
    runSlot('tread-disney-10k', 'Disney 10K Race (3:1)', 100, 'Race day 6.2 mi · Outdoor GPS · start easy (2:1 or 3:1 @ ~5.1–5.3 mph, HR < 160 Miles 1–3), open up after Mile 4 if fresh.'),
  ]);

  // Step 42 (Sat Jan 9, 2027): Post-Disney Recovery (Sun Jan 10 = automatic Rest → Mon Jan 11 Phase 2 Wk 1)
  pushStep(8, 3, 'Wk 8 · Day 3 — Post-Disney Recovery (Optional 15m Walk)', [
    runSlot('tread-free', 'Post-Disney Flush Walk (15m)', 15, 'Absorb Disney 10K · tap ⋯ → Remove workout for a full weekend off before Phase 2 starts Mon Jan 11.'),
  ]);

  // Phase 2 Weeks 1–13 (Calendar Weeks 9–21 · Mon Jan 11 – Sat Apr 10, 2027)
  type Z5Choice = 'v5x3' | 'n4x4' | 'b6030' | 'v5x3_short' | null;
  interface P2WeekCfg {
    p2: number;
    packLb: number;
    midMin: number;
    midGrade: string;
    satMiles: number;
    satMin: number;
    satTag?: string;
    z5: Z5Choice;
    lowerMode: 'full' | 'cutback' | 'maint' | 'peak' | 'taper';
  }

  const p2Weeks: P2WeekCfg[] = [
    { p2: 1, packLb: 25, midMin: 30, midGrade: '5–6%', satMiles: 4, satMin: 65, z5: 'v5x3', lowerMode: 'full' },
    { p2: 2, packLb: 25, midMin: 35, midGrade: '5–7%', satMiles: 5, satMin: 80, z5: 'n4x4', lowerMode: 'full' },
    { p2: 3, packLb: 30, midMin: 35, midGrade: '5–7%', satMiles: 6, satMin: 95, z5: 'b6030', lowerMode: 'full' },
    { p2: 4, packLb: 30, midMin: 30, midGrade: '4–5%', satMiles: 4, satMin: 65, satTag: 'Cutback', z5: 'v5x3', lowerMode: 'cutback' },
    { p2: 5, packLb: 35, midMin: 40, midGrade: '5–7%', satMiles: 7, satMin: 115, satTag: 'Race Weight', z5: 'n4x4', lowerMode: 'full' },
    { p2: 6, packLb: 35, midMin: 40, midGrade: '6–7%', satMiles: 9, satMin: 145, z5: 'v5x3', lowerMode: 'full' },
    { p2: 7, packLb: 35, midMin: 45, midGrade: '6–8%', satMiles: 11, satMin: 180, z5: 'b6030', lowerMode: 'full' },
    { p2: 8, packLb: 35, midMin: 30, midGrade: '5%', satMiles: 6, satMin: 95, satTag: 'Cutback', z5: 'v5x3_short', lowerMode: 'cutback' },
    { p2: 9, packLb: 35, midMin: 45, midGrade: '6–8%', satMiles: 13, satMin: 210, satTag: 'Kit & Fuel', z5: 'n4x4', lowerMode: 'full' },
    { p2: 10, packLb: 35, midMin: 40, midGrade: '5–7%', satMiles: 15, satMin: 245, z5: 'v5x3', lowerMode: 'maint' },
    { p2: 11, packLb: 35, midMin: 35, midGrade: '5%', satMiles: 18, satMin: 295, satTag: 'PEAK Dress', z5: null, lowerMode: 'peak' },
    { p2: 12, packLb: 35, midMin: 35, midGrade: '5%', satMiles: 12, satMin: 195, satTag: 'Absorb Peak', z5: null, lowerMode: 'maint' },
    { p2: 13, packLb: 35, midMin: 30, midGrade: '4–5%', satMiles: 8, satMin: 130, satTag: 'Final Loaded', z5: null, lowerMode: 'taper' },
  ];

  const makeZ5 = (z: Z5Choice): PlanSlot | null => {
    if (z === 'v5x3') return z5Slot('v5x3', 'AirBike Z5 — Classic VO2 5×3', '5m WU + 5×3m @ target RPM / 2m easy. Weekly VO2 stimulus.', 30);
    if (z === 'v5x3_short') return z5Slot('v5x3', 'AirBike Z5 — Short Sharpener (3–4×3)', 'Cutback sharpener · 3–4 × 3:00 @ RPE 7.5–8 (or swap to 20m Z2 Spin).', 24);
    if (z === 'n4x4') return z5Slot('n4x4', 'AirBike Z5 — Norwegian 4×4', '5m WU + 4×4m @ target RPM / 3m easy. Weekly VO2 stimulus.', 33);
    if (z === 'b6030') return z5Slot('b6030', 'AirBike Z5 — Billat 60/30', '2×8×(60s work / 30s float). Weekly VO2 stimulus.', 33);
    return null;
  };

  for (const cfg of p2Weeks) {
    const calWk = 8 + cfg.p2;
    const l1Desc = cfg.lowerMode === 'cutback'
      ? 'Cutback · Low Bar 1×3–5 · High Bar 2×8–10 · Leg Curl & Leg Ext trimmed to 2 sets · Calf / Abs.'
      : cfg.lowerMode === 'maint' || cfg.lowerMode === 'peak'
        ? 'Lower Maint · Low Bar 1×3–5 · High Bar 2×8 · Leg Curl 2 · Leg Ext 2 · light Calf / Abs (~35m).'
        : cfg.lowerMode === 'taper'
          ? 'Taper · Low Bar 1×3 @ RPE 7 · High Bar 1×8 · 2 crisp sets Leg Curl & Leg Ext (~30m).'
          : 'Low Bar 1×3–5 → High Bar 2×8–10 · Lying Leg Curl 3 · Leg Ext 3 · Calf / Abs.';
    const l1Mins = cfg.lowerMode === 'full' ? 45 : cfg.lowerMode === 'taper' ? 30 : 35;

    const l2Desc = cfg.lowerMode === 'cutback'
      ? 'Cutback · Deadlift 1×3–5 · Smith RDL 2 · Smith BSS 2 · Leg Curl 2 · Calf / Abs.'
      : cfg.lowerMode === 'maint'
        ? 'Lower Maint · Deadlift 1×3–5 · Smith RDL 2 · skip BSS · Leg Curl 2 · light Calf / Abs (~35m).'
        : cfg.lowerMode === 'peak'
          ? 'PEAK WEEK · Skip Deadlift before Sat 18-mi ruck · Smith RDL 2×8 · Leg Curl 2 · light Abs (~25m).'
          : cfg.lowerMode === 'taper'
            ? 'FINAL LOWER LIFT (T-10d) · Deadlift 1×3 @ RPE 6.5–7 · Smith RDL 2×8 · skip BSS · light Abs (~25m).'
            : 'Deadlift 1×3–5 · Smith RDL 3 · Smith BSS 3 · Lying Leg Curl 2 · Calf / Abs.';
    const l2Mins = cfg.lowerMode === 'full' ? 45 : cfg.lowerMode === 'cutback' ? 38 : 30;

    const z5 = makeZ5(cfg.z5);
    const satSuffix = cfg.satTag ? ` (${cfg.satTag})` : '';

    // Mon — Day 1: P2 Lower 1
    pushStep(calWk, 1, `P2 Wk ${cfg.p2} · Day 1 — P2 Lower 1${cfg.lowerMode !== 'full' ? ` (${cfg.lowerMode === 'cutback' ? 'Cutback' : cfg.lowerMode === 'taper' ? 'Taper' : 'Maint'})` : ''}`, [
      p2StrengthSlot(cfg.p2, 1, 'P2 Lower 1', l1Desc, l1Mins),
    ]);

    // Tue — Day 2: P2 Upper 1 (+ 1×/wk AirBike Z5 in Wks 1–10)
    pushStep(calWk, 2, `P2 Wk ${cfg.p2} · Day 2 — P2 Upper 1${z5 ? ' + AirBike Z5' : ''}`, [
      p2StrengthSlot(cfg.p2, 2, 'P2 Upper 1', 'Triceps Iso · Bench 1×3–5 · Smith Incline / Row · Chest Fly / Pull-Up · Cable Lat Raise · Pushdown / Cable Curl.', 55),
      ...(z5 ? [z5] : []),
    ]);

    // Wed — Day 3: Midweek Z2 Incline Ruck
    pushStep(calWk, 3, `P2 Wk ${cfg.p2} · Day 3 — Midweek Z2 Incline Ruck (${cfg.midMin}m · ${cfg.packLb} lb)`, [
      ruckSlot(
        `Z2 Incline Ruck (${cfg.midMin}m · ${cfg.packLb} lb)`,
        cfg.midMin,
        `Indoor Treadmill · ${cfg.midMin}m @ 3.0–3.3 mph · ${cfg.midGrade} grade · ${cfg.packLb} lb pack · HR Auto-Incline holds Z2 120–135 bpm (or swap to Spin Z2 45m if feet feel beat up).`,
      ),
    ]);

    // Thu — Day 4: P2 Lower 2 (48h before Sat Long Ruck)
    pushStep(calWk, 4, `P2 Wk ${cfg.p2} · Day 4 — P2 Lower 2${cfg.lowerMode !== 'full' ? ` (${cfg.lowerMode === 'cutback' ? 'Cutback' : cfg.lowerMode === 'peak' ? 'No DL' : cfg.lowerMode === 'taper' ? 'Final Lower' : 'Maint'})` : ''}`, [
      p2StrengthSlot(cfg.p2, 4, 'P2 Lower 2', l2Desc, l2Mins),
    ]);

    // Fri — Day 5: P2 Upper 2 (standalone — zero leg/cardio load heading into Sat)
    pushStep(calWk, 5, `P2 Wk ${cfg.p2} · Day 5 — P2 Upper 2`, [
      p2StrengthSlot(cfg.p2, 5, 'P2 Upper 2', 'Triceps Iso · Smith OHP / Lat Pulldown · Chest Fly / Cable Row · DB Lat Raise / Rear Delt · DB Curl / Pushdown.', 50),
    ]);

    // Sat — Day 6: Weekend Long Outdoor Ruck
    pushStep(calWk, 6, `P2 Wk ${cfg.p2} · Day 6 — Long Ruck ${cfg.satMiles} mi @ ${cfg.packLb} lb${satSuffix}`, [
      ruckSlot(
        `Long Ruck — ${cfg.satMiles} mi @ ${cfg.packLb} lb${satSuffix}`,
        cfg.satMin,
        `Outdoor GPS · ${cfg.satMiles} mi @ ${cfg.packLb} lb (~15:30–16:30/mi, Z2 feel 115–138 bpm)${cfg.satMiles >= 12 ? ' · practice race boots, socks, 250–300 kcal/hr carbs & sodium' : ''}.`,
      ),
    ]);
  }

  // Phase 2 Week 14 (Calendar Week 22 · Mon Apr 12 – Sun Apr 18, 2027): Race Week Taper → Tough Ruck Boston!
  pushStep(22, 1, 'P2 Wk 14 · Day 1 — P2 Upper 1 (Race Taper)', [
    p2StrengthSlot(22 - 8, 1, 'P2 Upper 1', 'Race-week taper · 2 crisp sets/ex @ RPE 6.5–7 (~30m, zero grind).', 30),
  ]);
  pushStep(22, 2, 'P2 Wk 14 · Day 2 — Easy Shakeout Ruck (30m · 20 lb)', [
    ruckSlot('Shakeout Ruck (30m · 20 lb)', 30, 'Flat & easy 30m @ 20 lb · keep legs loose, HR < 120 bpm.'),
  ]);
  pushStep(22, 3, 'P2 Wk 14 · Day 3 — P2 Upper 2 (Light Taper)', [
    p2StrengthSlot(22 - 8, 3, 'P2 Upper 2', 'Light race-week flush · 2 crisp sets/ex @ RPE 6.5 (~25m, zero soreness).', 25),
  ]);
  pushStep(22, 4, 'P2 Wk 14 · Day 4 — Easy Unloaded Walk (20m)', [
    runSlot('tread-free', 'Easy Unloaded Walk (20m)', 20, '20m easy leg flush · begin carb + sodium loading · bank 8+ h sleep.'),
  ]);
  pushStep(22, 5, 'P2 Wk 14 · Day 5 — Full Rest / Travel to Boston', [
    runSlot('tread-free', 'Rest / Travel (Optional 15m Walk)', 15, 'Tap ⋯ → Remove workout for full rest · hydrate, electrolytes, stay off feet.'),
  ]);
  pushStep(22, 6, 'P2 Wk 14 · Day 6 — Boston Expo & Gear Check (15m)', [
    runSlot('tread-free', 'Expo / Gear Check Walk (15m)', 15, 'Weigh pack (35 lb dry), check boots/socks/blister tape, low-fiber high-carb dinner early, lights out.'),
  ]);
  pushStep(22, 7, 'P2 Wk 14 · Day 7 — Tough Ruck Boston (26.2 mi @ 35 lb)', [
    ruckSlot('Tough Ruck Boston — 26.2 mi @ 35 lb', 435, 'RACE DAY · Outdoor GPS · 26.2 mi w/ 35 lb pack · steady 15:30–16:30/mi pace, fuel every 45m, stay ahead of sodium & water.'),
  ], '2027-04-18');

  return steps;
}

export const PHASE2_TOUGH_RUCK_PLAN: RollingPlan = {
  id: 'phase2-toughruck',
  title: 'Armory Hybrid: Phase 2 → Tough Ruck Boston',
  steps: buildPhase2ToughRuckSteps(),
};

const PLANS: Record<string, RollingPlan> = {
  [PHASE1_PLAN.id]: PHASE1_PLAN,
  [PHASE1_DISNEY_10K_PLAN.id]: PHASE1_DISNEY_10K_PLAN,
  [PHASE2_TOUGH_RUCK_PLAN.id]: PHASE2_TOUGH_RUCK_PLAN,
};

let CUSTOM_PLANS: Record<string, RollingPlan> = {};

export function sanitizeCustomPlans(raw: unknown): RollingPlan[] {
  if (!Array.isArray(raw)) return [];
  const byId = new Map<string, RollingPlan>();
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue;
    const p = item as Partial<RollingPlan>;
    const id = typeof p.id === 'string' ? p.id.trim() : '';
    const title = typeof p.title === 'string' ? p.title.trim() : '';
    if (!id || !title || !Array.isArray(p.steps) || p.steps.length === 0) continue;
    const steps: PlanStep[] = [];
    for (let i = 0; i < p.steps.length; i++) {
      const st = p.steps[i] as Partial<PlanStep> | null | undefined;
      if (!st || typeof st !== 'object' || !Array.isArray(st.slots) || st.slots.length === 0) continue;
      const slots: PlanSlot[] = st.slots
        .filter((sl): sl is PlanSlot => !!sl && typeof sl === 'object' && typeof sl.name === 'string' && sl.name.trim().length > 0)
        .map((sl) => ({ ...sl, name: sl.name.trim() }));
      if (slots.length === 0) continue;
      steps.push({
        index: typeof st.index === 'number' && Number.isInteger(st.index) && st.index >= 0 ? st.index : steps.length,
        week: typeof st.week === 'number' && Number.isFinite(st.week) ? Math.max(1, Math.round(st.week)) : 1,
        day: typeof st.day === 'number' && Number.isFinite(st.day) ? Math.max(1, Math.round(st.day)) : 1,
        title: typeof st.title === 'string' && st.title.trim() ? st.title.trim() : `Step ${steps.length + 1}`,
        slots,
        ...(typeof st.fixedDate === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(st.fixedDate) ? { fixedDate: st.fixedDate } : {}),
      });
    }
    if (steps.length > 0) byId.set(id, { id, title, steps });
  }
  return Array.from(byId.values());
}

export function registerCustomPlans(plans: RollingPlan[] | null | undefined): void {
  const clean = sanitizeCustomPlans(plans);
  const next: Record<string, RollingPlan> = {};
  for (const p of clean) next[p.id] = p;
  CUSTOM_PLANS = next;
}

export function getCustomPlans(): readonly RollingPlan[] {
  return Object.values(CUSTOM_PLANS);
}

/** Resolves a training block by `planId` (checks OTA custom plans first, then built-ins, defaulting to `PHASE1_PLAN`). */
export function planById(planId?: string | null): RollingPlan {
  if (planId && CUSTOM_PLANS[planId]) return CUSTOM_PLANS[planId];
  return (planId && PLANS[planId]) || PHASE1_PLAN;
}

export interface PlanStepOverride {
  title?: string;
  slots: PlanSlot[];
  fixedDate?: string;
}

/** Returns a RollingPlan with any remote coach step overrides applied immutably. */
export function applyPlanOverrides(
  plan: RollingPlan,
  overrides?: Record<number, PlanStepOverride> | null,
): RollingPlan {
  if (!overrides || Object.keys(overrides).length === 0) return plan;
  let changed = false;
  const steps = plan.steps.map((st) => {
    const ov = overrides[st.index];
    if (!ov || !Array.isArray(ov.slots) || ov.slots.length === 0) return st;
    changed = true;
    return {
      ...st,
      ...(typeof ov.title === 'string' && ov.title.trim() ? { title: ov.title.trim() } : {}),
      ...(typeof ov.fixedDate === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(ov.fixedDate) ? { fixedDate: ov.fixedDate } : {}),
      slots: ov.slots.map((sl) => ({ ...sl })),
    };
  });
  return changed ? { ...plan, steps } : plan;
}

/**
 * Pure rolling-queue reconciliation: matches external completed activities (e.g. MyWhoosh rides) against
 * the local queue, absorbs skipped/early/carried-over slots, and advances `stepIndex` cleanly.
 */
export function reconcileQueue(args: {
  plan: RollingPlan;
  state: QueueState;
  activities?: IntervalsActivityLite[];
  today: string;
  tomorrow: string;
  restDay?: number | null;
}): QueueOps {
  const { plan, state, today, tomorrow } = args;
  const activities = args.activities ?? [];
  const restDay = args.restDay ?? null;
  let stepIndex = Math.max(0, Math.min(state.stepIndex, plan.steps.length));
  const consumed = new Set(state.consumedIds);
  let completedSlots = new Set(state.completedSlots);
  let completedSlotDates: Record<number, string> = {};
  const priorStagedDate = state.stagedDate;
  const defaultDoneDate = priorStagedDate && priorStagedDate <= today ? priorStagedDate : today;
  for (const si of completedSlots) {
    completedSlotDates[si] = inferSlotDoneDate(state, stepIndex, si, defaultDoneDate);
  }
  let slotDates: Record<number, string> = { ...(state.slotDates ?? {}) };
  const doneEarly: Record<string, string> = { ...(state.doneEarly ?? {}) };
  const stepDates: Record<number, string> = { ...(state.stepDates ?? {}) };
  const skippedSlots: Record<string, string> = { ...(state.skippedSlots ?? {}) };
  const removedSlots: Record<string, string> = { ...(state.removedSlots ?? {}) };
  const carryOver: { planSlot: string; date: string }[] = (state.carryOver ?? []).map((c) => ({ ...c }));
  const priorSlotDates: Record<number, string> = { ...(state.slotDates ?? {}) };
  const priorCarryDates = new Map((state.carryOver ?? []).map((c) => [c.planSlot, c.date]));
  const priorExtraDates = new Map((state.extras ?? []).map((x) => [x.id, x.date]));
  const incomingEvents: ScheduleEvent[] = [];
  const extras: ExtraWorkout[] = (state.extras ?? []).map((x) =>
    !x.doneDate && !x.skippedDate && x.date < today ? { ...x, date: today } : { ...x },
  );
  let stagedDate = state.stagedDate;
  let justAdvanced = false;
  let evSeq = 0;
  const makeEv = (
    partial: Omit<ScheduleEvent, 'id' | 'ts'>,
  ): ScheduleEvent => ({
    ...partial,
    id: `ev-${today}-${++evSeq}-${partial.action}-${partial.planSlot}`,
    ts: Date.now(),
  });

  const isSlotResolvedOnStep = (si: number): boolean => {
    const k = slotKey(stepIndex, si);
    return completedSlots.has(si) || !!skippedSlots[k] || !!removedSlots[k] || carryOver.some((c) => c.planSlot === k);
  };

  const allSlotsResolved = (): boolean => {
    const step = plan.steps[stepIndex];
    return !!step && step.slots.every((_, si) => isSlotResolvedOnStep(si));
  };

  const absorbEarlyForCurrent = (): string => {
    let latest = '';
    if (stepIndex >= plan.steps.length) return latest;
    const step = plan.steps[stepIndex];
    for (let si = 0; si < step.slots.length; si++) {
      const k = slotKey(stepIndex, si);
      const d = doneEarly[k];
      if (d) {
        completedSlots.add(si);
        completedSlotDates[si] = d;
        delete doneEarly[k];
        delete skippedSlots[k];
        delete removedSlots[k];
        delete slotDates[si];
        const ci = carryOver.findIndex((c) => c.planSlot === k);
        if (ci >= 0) carryOver.splice(ci, 1);
        if (d > latest) latest = d;
      }
    }
    return latest;
  };

  const slotMatchesAct = (sl: PlanSlot | undefined, act: IntervalsActivityLite): boolean =>
    !!sl && activityMatchesSlot(act, sl) && matchesExplicitTag(act.name, sl.name);

  const alreadyDoneSameDay = (act: IntervalsActivityLite, actDate: string): boolean => {
    const curStep = plan.steps[stepIndex];
    if (curStep) {
      for (const si of completedSlots) {
        if ((completedSlotDates[si] ?? slotDates[si] ?? today) === actDate && slotMatchesAct(curStep.slots[si], act)) return true;
      }
    }
    for (let pIdx = 0; pIdx < stepIndex; pIdx++) {
      if (stepDates[pIdx] !== actDate) continue;
      const prevStep = plan.steps[pIdx];
      if (!prevStep) continue;
      for (let si = 0; si < prevStep.slots.length; si++) {
        const k = slotKey(pIdx, si);
        if (!skippedSlots[k] && !removedSlots[k] && slotMatchesAct(prevStep.slots[si], act)) return true;
      }
    }
    for (const [k, d] of Object.entries(doneEarly)) {
      if (d !== actDate) continue;
      const p = parseSlotKey(k);
      if (p && slotMatchesAct(plan.steps[p.stepIndex]?.slots[p.slotIndex], act)) return true;
    }
    for (const ev of [...(state.scheduleLog ?? []), ...incomingEvents]) {
      if (ev.ymd !== actDate || (ev.action !== 'completed' && ev.action !== 'done_early')) continue;
      const p = parseSlotKey(ev.planSlot);
      if (p && slotMatchesAct(plan.steps[p.stepIndex]?.slots[p.slotIndex], act)) return true;
    }
    return false;
  };

  const latestResolvedDateOnStep = (
    idx: number,
    doneDates: Record<number, string>,
    fallback: string,
  ): string => {
    let latest = '';
    const step = plan.steps[idx];
    if (!step) return fallback;
    for (const si of completedSlots) {
      const d = doneDates[si];
      if (d && d > latest) latest = d;
    }
    if (latest) return latest;
    if (completedSlots.size === 0) {
      for (let si = 0; si < step.slots.length; si++) {
        const k = slotKey(idx, si);
        const d = skippedSlots[k] ?? removedSlots[k];
        if (d && d > latest) latest = d;
      }
    }
    return latest || fallback;
  };

  let curLatest = absorbEarlyForCurrent();
  for (const si of completedSlots) {
    const d = completedSlotDates[si];
    if (d && d > curLatest) curLatest = d;
  }

  // Match recent external activities (non-Armory) against carried-over, current, or future audible slots
  const prevStepDate = stepIndex > 0 ? stepDates[stepIndex - 1] : undefined;
  const minAfterPrev = prevStepDate ? shiftYmd(prevStepDate, 1) : today;
  const baseSince = stagedDate && stagedDate <= today ? stagedDate : today;
  const since = minAfterPrev < baseSince ? minAfterPrev : baseSince;
  const recent = activities
    .filter((a) => !(a.external_id ?? '').startsWith('armory-') && !a.paired_event_id && !consumed.has(String(a.id)) && (a.start_date_local ?? '').slice(0, 10) >= since)
    .sort((a, b) => (a.start_date_local ?? '').localeCompare(b.start_date_local ?? ''));

  for (const act of recent) {
    const actDate = (act.start_date_local ?? today).slice(0, 10);
    const carryIdx = carryOver.findIndex((c) => {
      if (c.date > today) return false;
      const p = parseSlotKey(c.planSlot);
      const futSlot = p ? plan.steps[p.stepIndex]?.slots[p.slotIndex] : undefined;
      return !!futSlot && activityMatchesSlot(act, futSlot) && !hasExplicitConflict(act.name, futSlot.name);
    });
    if (carryIdx >= 0) {
      const [hit] = carryOver.splice(carryIdx, 1);
      const p = parseSlotKey(hit.planSlot)!;
      const futSlot = plan.steps[p.stepIndex]?.slots[p.slotIndex];
      if (p.stepIndex === stepIndex) {
        completedSlots.add(p.slotIndex);
        completedSlotDates[p.slotIndex] = actDate;
        delete slotDates[p.slotIndex];
        if (actDate > curLatest) curLatest = actDate;
      } else {
        doneEarly[hit.planSlot] = actDate;
      }
      if (futSlot) {
        incomingEvents.push(makeEv({
          ymd: actDate,
          action: p.stepIndex > stepIndex ? 'done_early' : 'completed',
          planSlot: hit.planSlot,
          stepIndex: p.stepIndex,
          slotIndex: p.slotIndex,
          slotName: futSlot.name,
          equipment: modalityOf(futSlot),
          programId: futSlot.programId ?? null,
          fromYmd: priorCarryDates.get(hit.planSlot) ?? actDate,
          toYmd: actDate,
          ...(act.name ? { detail: act.name } : {}),
        }));
      }
      delete skippedSlots[hit.planSlot];
      delete removedSlots[hit.planSlot];
      consumed.add(String(act.id));
      continue;
    }

    if (stepIndex < plan.steps.length) {
      const step = plan.steps[stepIndex];
      const idx = step.slots.findIndex(
        (sl, si) => !isSlotResolvedOnStep(si) && activityMatchesSlot(act, sl) && !hasExplicitConflict(act.name, sl.name),
      );
      if (idx >= 0) {
        const matchedSlot = step.slots[idx];
        completedSlots.add(idx);
        completedSlotDates[idx] = actDate;
        consumed.add(String(act.id));
        delete slotDates[idx];
        if (actDate > curLatest) curLatest = actDate;
        incomingEvents.push(makeEv({
          ymd: actDate,
          action: 'completed',
          planSlot: slotKey(stepIndex, idx),
          stepIndex,
          slotIndex: idx,
          slotName: matchedSlot.name,
          equipment: modalityOf(matchedSlot),
          programId: matchedSlot.programId ?? null,
          fromYmd: priorSlotDates[idx] ?? priorStagedDate ?? actDate,
          toYmd: actDate,
          ...(act.name ? { detail: act.name } : {}),
        }));
        continue;
      }
      if (alreadyDoneSameDay(act, actDate)) {
        consumed.add(String(act.id));
        continue;
      }
      if (routineTag(act.name) || cardioTag(act.name)) {
        let matched = false;
        for (let sIdx = stepIndex + 1; sIdx < plan.steps.length && !matched; sIdx++) {
          const fut = plan.steps[sIdx];
          for (let slIdx = 0; slIdx < fut.slots.length; slIdx++) {
            const k = slotKey(sIdx, slIdx);
            if (!doneEarly[k] && !skippedSlots[k] && !removedSlots[k] && activityMatchesSlot(act, fut.slots[slIdx]) && matchesExplicitTag(act.name, fut.slots[slIdx].name)) {
              const futSlot = fut.slots[slIdx];
              doneEarly[k] = actDate;
              consumed.add(String(act.id));
              incomingEvents.push(makeEv({
                ymd: actDate,
                action: 'done_early',
                planSlot: k,
                stepIndex: sIdx,
                slotIndex: slIdx,
                slotName: futSlot.name,
                equipment: modalityOf(futSlot),
                programId: futSlot.programId ?? null,
                fromYmd: null,
                toYmd: actDate,
                ...(act.name ? { detail: act.name } : {}),
              }));
              matched = true;
              break;
            }
          }
        }
      }
    }
  }

  // Overnight rollover on a partially-resolved step: carry overdue unfinished slots to today and advance the step
  if (stepIndex < plan.steps.length && !allSlotsResolved()) {
    const step = plan.steps[stepIndex];
    const hasResolved = step.slots.some((_, si) => isSlotResolvedOnStep(si));
    if (hasResolved) {
      for (let si = 0; si < step.slots.length; si++) {
        if (isSlotResolvedOnStep(si)) continue;
        const ovDate = priorSlotDates[si];
        if (ovDate && ovDate >= today) continue;
        const k = slotKey(stepIndex, si);
        let prevDate: string | null = null;
        if (ovDate && ovDate < today) {
          prevDate = ovDate;
        } else if (priorStagedDate && priorStagedDate < today) {
          prevDate = priorStagedDate;
        } else {
          const priorRoll = [...(state.scheduleLog ?? [])]
            .reverse()
            .find((ev) => ev.action === 'missed_rollover' && ev.planSlot === k && ev.ymd === today && !!ev.fromYmd && ev.fromYmd < today);
          if (priorRoll?.fromYmd) prevDate = priorRoll.fromYmd;
        }
        if (prevDate) {
          carryOver.push({ planSlot: k, date: today });
          delete slotDates[si];
          const slot = step.slots[si];
          incomingEvents.push(makeEv({
            ymd: today,
            action: 'missed_rollover',
            planSlot: k,
            stepIndex,
            slotIndex: si,
            slotName: slot.name,
            equipment: modalityOf(slot),
            programId: slot.programId ?? null,
            fromYmd: prevDate,
            toYmd: today,
          }));
        }
      }
    }
  }

  // Advance when every slot of the active step is resolved (completed, skipped, or carried over)
  if (stepIndex < plan.steps.length && allSlotsResolved()) {
    let maxResolvedDate = '';
    const d0 = latestResolvedDateOnStep(stepIndex, completedSlotDates, curLatest || today);
    stepDates[stepIndex] = d0;
    for (const si of completedSlots) {
      const d = completedSlotDates[si];
      if (d && d !== d0) doneEarly[slotKey(stepIndex, si)] = d;
    }
    if (d0 > maxResolvedDate) maxResolvedDate = d0;
    stepIndex = Math.min(stepIndex + 1, plan.steps.length);
    completedSlots = new Set();
    completedSlotDates = {};
    slotDates = {};
    justAdvanced = true;
    while (stepIndex < plan.steps.length) {
      curLatest = absorbEarlyForCurrent();
      if (allSlotsResolved()) {
        const dN = latestResolvedDateOnStep(stepIndex, completedSlotDates, curLatest || today);
        stepDates[stepIndex] = dN;
        for (const si of completedSlots) {
          const d = completedSlotDates[si];
          if (d && d !== dN) doneEarly[slotKey(stepIndex, si)] = d;
        }
        if (dN > maxResolvedDate) maxResolvedDate = dN;
        stepIndex = Math.min(stepIndex + 1, plan.steps.length);
        completedSlots = new Set();
        completedSlotDates = {};
        slotDates = {};
      } else {
        break;
      }
    }
    const nextBase = maxResolvedDate < today ? today : tomorrow;
    const nextStep = plan.steps[stepIndex];
    stagedDate = nextStep
      ? (nextStep.fixedDate && nextStep.fixedDate >= nextBase ? nextStep.fixedDate : nextTrainingDate(nextBase, restDay))
      : null;
  }

  // Detect passive overnight rollovers for slots/carry-overs/extras that were scheduled strictly before today
  if (!justAdvanced && stepIndex === state.stepIndex && stepIndex < plan.steps.length) {
    const step = plan.steps[stepIndex];
    step.slots.forEach((slot, si) => {
      if (isSlotResolvedOnStep(si)) return;
      const prevDate = priorSlotDates[si] ?? priorStagedDate;
      if (prevDate && prevDate < today) {
        incomingEvents.push(makeEv({
          ymd: today,
          action: 'missed_rollover',
          planSlot: slotKey(stepIndex, si),
          stepIndex,
          slotIndex: si,
          slotName: slot.name,
          equipment: modalityOf(slot),
          programId: slot.programId ?? null,
          fromYmd: prevDate,
          toYmd: today,
        }));
      }
    });
  }

  for (const [k, d] of Object.entries(slotDates)) {
    if (d < today) delete slotDates[Number(k)];
  }

  // Decide targetDate for the resulting active step
  if (stepIndex < plan.steps.length) {
    if (!justAdvanced && (!stagedDate || stagedDate <= today)) stagedDate = today;
  } else {
    stagedDate = null;
  }

  const cleanCarry = carryOver
    .filter((c) => !doneEarly[c.planSlot] && !skippedSlots[c.planSlot] && !removedSlots[c.planSlot])
    .map((c) => {
      if (c.date < today) {
        const p = parseSlotKey(c.planSlot);
        const slot = p ? plan.steps[p.stepIndex]?.slots[p.slotIndex] : undefined;
        if (p && slot) {
          incomingEvents.push(makeEv({
            ymd: today,
            action: 'missed_rollover',
            planSlot: c.planSlot,
            stepIndex: p.stepIndex,
            slotIndex: p.slotIndex,
            slotName: slot.name,
            equipment: modalityOf(slot),
            programId: slot.programId ?? null,
            fromYmd: c.date,
            toYmd: today,
          }));
        }
        return { ...c, date: today };
      }
      return c;
    });

  for (const x of extras) {
    const prevD = priorExtraDates.get(x.id);
    if (!x.doneDate && !x.skippedDate && prevD && prevD < today) {
      incomingEvents.push(makeEv({
        ymd: today,
        action: 'missed_rollover',
        planSlot: extraKey(x.id),
        slotName: x.name,
        equipment: modalityOf(x),
        fromYmd: prevD,
        toYmd: today,
      }));
    }
  }

  const scheduleLog = appendScheduleEvents(state.scheduleLog, incomingEvents);
  const consumedList = Array.from(consumed).slice(-40);
  return {
    nextState: {
      planId: plan.id,
      stepIndex,
      completedSlots: Array.from(completedSlots).sort((a, b) => a - b),
      completedSlotDates,
      stagedDate,
      slotDates,
      doneEarly,
      stepDates,
      skippedSlots,
      removedSlots,
      carryOver: cleanCarry,
      extras,
      consumedIds: consumedList,
      scheduleLog,
    },
  };
}

/** Synchronously extracts today's active workouts (extras + carry-overs + unresolved current-step slots). */
export function todayItemsFromQueue(plan: RollingPlan, state: QueueState, today: string): LocalTodayItem[] {
  const out: LocalTodayItem[] = [];
  const seen = new Set<string>();

  for (const x of state.extras ?? []) {
    if (x.doneDate || x.skippedDate || x.date > today) continue;
    const k = extraKey(x.id);
    seen.add(k);
    out.push({
      planSlot: k,
      stepIndex: -1,
      slotIndex: -1,
      slot: {
        equipment: x.equipment,
        ...(x.programId ? { programId: x.programId } : {}),
        intervalsType: x.programId === 'ruck' ? 'Walk' : intervalsTypeFor(x.equipment),
        name: x.name,
        description: x.description,
        seconds: x.seconds,
      },
      equipment: x.equipment,
      programId: x.programId ?? null,
      carried: true,
      items: x.items,
    });
  }

  for (const c of state.carryOver ?? []) {
    if (c.date > today || state.skippedSlots?.[c.planSlot] || state.removedSlots?.[c.planSlot] || state.doneEarly?.[c.planSlot]) continue;
    const p = parseSlotKey(c.planSlot);
    const slot = p ? plan.steps[p.stepIndex]?.slots[p.slotIndex] : undefined;
    if (!p || !slot) continue;
    seen.add(c.planSlot);
    out.push({
      planSlot: c.planSlot,
      stepIndex: p.stepIndex,
      slotIndex: p.slotIndex,
      slot,
      equipment: slot.equipment,
      programId: slot.programId ?? null,
      carried: true,
    });
  }

  if (state.stepIndex < plan.steps.length) {
    const step = plan.steps[state.stepIndex];
    const baseDate = state.stagedDate && state.stagedDate > today ? state.stagedDate : today;
    step.slots.forEach((slot, si) => {
      const k = slotKey(state.stepIndex, si);
      if (seen.has(k) || state.completedSlots.includes(si) || state.doneEarly?.[k] || state.skippedSlots?.[k] || state.removedSlots?.[k]) return;
      if ((state.carryOver ?? []).some((c) => c.planSlot === k)) return;
      const ov = state.slotDates?.[si];
      const d = ov && ov > baseDate ? ov : baseDate;
      if (d <= today) {
        out.push({
          planSlot: k,
          stepIndex: state.stepIndex,
          slotIndex: si,
          slot,
          equipment: slot.equipment,
          programId: slot.programId ?? null,
        });
      }
    });
  }

  return out;
}

export interface ProjectedStep {
  step: PlanStep;
  status: StepStatus;
  date: string | null;
  slotDone: boolean[];
  slotStates: SlotState[];
  slotDates: (string | null)[];
}

/** Projects calendar dates across the entire rolling block, skipping `restDay` and steps finished early. */
export function projectPlan(plan: RollingPlan, state: QueueState, today: string, restDay: number | null): ProjectedStep[] {
  const out: ProjectedStep[] = [];
  let cursor: string | null = null;
  const carryMap = new Map((state.carryOver ?? []).map((c) => [c.planSlot, c.date]));

  for (let i = 0; i < plan.steps.length; i++) {
    const step = plan.steps[i];
    if (i < state.stepIndex) {
      const slotStates: SlotState[] = step.slots.map((_, si) => {
        const k = slotKey(i, si);
        if (state.removedSlots?.[k]) return 'removed';
        if (state.skippedSlots?.[k]) return 'skipped';
        if (carryMap.has(k)) return 'pending';
        return 'done';
      });
      const slotDone = slotStates.map((st) => st === 'done');
      const slotDates = step.slots.map((_, si) => {
        const k = slotKey(i, si);
        if (state.removedSlots?.[k]) return state.removedSlots[k];
        if (state.skippedSlots?.[k]) return state.skippedSlots[k];
        if (carryMap.has(k)) return carryMap.get(k)!;
        return state.doneEarly?.[k] ?? state.stepDates?.[i] ?? null;
      });
      const d = state.stepDates?.[i] ?? slotDates.find((x) => !!x) ?? null;
      const status: StepStatus = slotStates.every((st) => st === 'removed')
        ? 'removed'
        : slotStates.every((st) => st === 'skipped' || st === 'removed')
          ? 'skipped'
          : 'done';
      out.push({ step, status, date: d, slotDone, slotStates, slotDates });
      continue;
    }

    if (i === state.stepIndex) {
      const slotStates: SlotState[] = step.slots.map((_, si) => {
        const k = slotKey(i, si);
        if (state.removedSlots?.[k]) return 'removed';
        if (state.skippedSlots?.[k]) return 'skipped';
        if (state.completedSlots.includes(si) || state.doneEarly?.[k]) return 'done';
        return 'pending';
      });
      const slotDone = slotStates.map((st) => st === 'done');
      const baseDate = state.stagedDate && state.stagedDate > today ? state.stagedDate : today;
      const slotDates = step.slots.map((_, si) => {
        const k = slotKey(i, si);
        if (carryMap.has(k)) return carryMap.get(k)!;
        if (state.removedSlots?.[k]) return state.removedSlots[k];
        if (state.skippedSlots?.[k]) return state.skippedSlots[k];
        const early = state.doneEarly?.[k];
        if (early) return early;
        if (slotStates[si] === 'done') return inferSlotDoneDate(state, i, si, today);
        const ov = state.slotDates?.[si];
        return ov && ov > baseDate ? ov : baseDate;
      });
      const pendingDates = slotDates.filter((_, si) => slotStates[si] === 'pending' && !carryMap.has(slotKey(i, si))) as string[];
      const stepDate = pendingDates.length ? [...pendingDates].sort()[0] : baseDate;
      cursor = pendingDates.length ? [...pendingDates].sort()[pendingDates.length - 1] : baseDate;
      out.push({ step, status: 'current', date: stepDate, slotDone, slotStates, slotDates });
      continue;
    }

    const slotStates: SlotState[] = step.slots.map((_, si) => {
      const k = slotKey(i, si);
      if (state.removedSlots?.[k]) return 'removed';
      if (state.skippedSlots?.[k]) return 'skipped';
      if (state.doneEarly?.[k]) return 'done';
      return 'pending';
    });
    const slotDone = slotStates.map((st) => st === 'done');
    const resolvedDates = step.slots.map((_, si) => {
      const k = slotKey(i, si);
      return state.removedSlots?.[k] ?? state.skippedSlots?.[k] ?? state.doneEarly?.[k] ?? null;
    });
    if (slotStates.every((st) => st !== 'pending')) {
      const latest = resolvedDates.filter((d): d is string => !!d).sort().pop() ?? null;
      const status: StepStatus = slotStates.every((st) => st === 'removed')
        ? 'removed'
        : slotStates.some((st) => st === 'done')
          ? 'early'
          : 'skipped';
      out.push({ step, status, date: latest, slotDone, slotStates, slotDates: resolvedDates });
      continue;
    }

    const anchor: string = cursor ?? today;
    const nextAuto: string = nextTrainingDate(shiftYmd(anchor, 1), restDay);
    cursor = step.fixedDate && step.fixedDate > anchor ? step.fixedDate : nextAuto;
    const slotDates = resolvedDates.map((d, si) => carryMap.get(slotKey(i, si)) ?? d ?? cursor);
    out.push({ step, status: 'upcoming', date: cursor, slotDone, slotStates, slotDates });
  }
  return out;
}

export function nextEquipmentSlot(proj: ProjectedStep[], eq: Equipment): { p: ProjectedStep; slot: PlanSlot; slotIndex: number } | null {
  for (const p of proj) {
    if (p.status === 'early' || p.status === 'skipped' || p.status === 'removed') continue;
    for (let si = 0; si < p.step.slots.length; si++) {
      if (p.slotStates[si] === 'pending' && p.step.slots[si].equipment === eq) {
        return { p, slot: p.step.slots[si], slotIndex: si };
      }
    }
  }
  return null;
}

const MONTHS_UP = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'];

/** Formats a Sun–Sat date span for the locked calendar strip header (e.g. "NOV 15 – 21"). */
export function fmtWeekSpan(sunYmd: string): string {
  const satYmd = shiftYmd(sunYmd, 6);
  const s = parseYmd(sunYmd);
  const e = parseYmd(satYmd);
  const m1 = MONTHS_UP[s.m - 1] ?? '';
  const m2 = MONTHS_UP[e.m - 1] ?? '';
  return s.m === e.m ? `${m1} ${s.d} – ${e.d}` : `${m1} ${s.d} – ${m2} ${e.d}`;
}

export interface WeekDayCell {
  ymd: string;
  dow: number;
  isToday: boolean;
  isPast: boolean;
  kind: 'done' | 'today' | 'upcoming' | 'rest';
  equipments: StripModality[];
  stepIndices: number[];
}

/** Builds a Sunday–Saturday 7-day strip mixing actual logged sessions with rolling-plan projections. */
export function buildWeekGlimpse(args: {
  today: string;
  anchorYmd?: string;
  proj: ProjectedStep[];
  todayEquipment?: StripModality[];
  extras?: ExtraWorkout[];
  loggedByDate: Map<string, { equipment: StripModality; name: string }[]>;
}): WeekDayCell[] {
  const { today, anchorYmd = today, proj, todayEquipment = [], extras = [], loggedByDate } = args;
  const sun = shiftYmd(anchorYmd, -dayOfWeek(anchorYmd));
  const cells: WeekDayCell[] = [];

  for (let d = 0; d < 7; d++) {
    const ymd = shiftYmd(sun, d);
    const logged = loggedByDate.get(ymd) ?? [];
    const stepSet = new Set<number>();
    const eqSet = new Set<StripModality>();

    let doneCount = logged.length;
    if (ymd <= today) {
      for (const l of logged) eqSet.add(l.equipment);
      for (const p of proj) {
        p.step.slots.forEach((sl, si) => {
          const onYmd = p.slotDates[si] === ymd || (p.slotDates[si] == null && p.date === ymd);
          if (p.slotStates[si] === 'done' && onYmd) {
            eqSet.add(modalityOf(sl));
            stepSet.add(p.step.index);
            doneCount++;
          }
        });
      }
      for (const x of extras) {
        if (x.doneDate === ymd) {
          eqSet.add(modalityOf(x));
          doneCount++;
        }
      }
    }

    if (ymd < today) {
      cells.push({
        ymd,
        dow: d,
        isToday: false,
        isPast: true,
        kind: doneCount > 0 ? 'done' : 'rest',
        equipments: sortStripModalities(eqSet),
        stepIndices: Array.from(stepSet),
      });
      continue;
    }

    if (ymd === today) {
      let remaining = 0;
      for (const p of proj) {
        p.step.slots.forEach((sl, si) => {
          if (p.slotStates[si] === 'pending' && p.slotDates[si] === today) {
            eqSet.add(modalityOf(sl));
            stepSet.add(p.step.index);
            remaining++;
          }
        });
      }
      for (const x of extras) {
        if (!x.doneDate && !x.skippedDate && x.date <= today) {
          eqSet.add(modalityOf(x));
          remaining++;
        }
      }
      for (const eq of todayEquipment) {
        eqSet.add(eq);
        remaining++;
      }
      const kind: WeekDayCell['kind'] = remaining > 0 ? 'today' : doneCount > 0 ? 'done' : 'rest';
      cells.push({ ymd, dow: d, isToday: true, isPast: false, kind, equipments: sortStripModalities(eqSet), stepIndices: Array.from(stepSet) });
      continue;
    }

    for (const p of proj) {
      p.step.slots.forEach((sl, si) => {
        if (p.slotStates[si] === 'pending' && p.slotDates[si] === ymd) {
          eqSet.add(modalityOf(sl));
          stepSet.add(p.step.index);
        }
      });
    }
    for (const x of extras) {
      if (!x.doneDate && !x.skippedDate && x.date === ymd) eqSet.add(modalityOf(x));
    }
    cells.push({
      ymd,
      dow: d,
      isToday: false,
      isPast: false,
      kind: eqSet.size ? 'upcoming' : 'rest',
      equipments: sortStripModalities(eqSet),
      stepIndices: Array.from(stepSet),
    });
  }
  return cells;
}
