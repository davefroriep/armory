import { Emitter } from '../emitter';
import {
  PHASE1_DISNEY_10K_PLAN, PHASE1_PLAN, PHASE2_TOUGH_RUCK_PLAN, appendScheduleEvents, isPlanExternalId, modalityOf, parseExtraKey,
  parseSlotKey, projectPlan, reconcileQueue, slotKey, todayItemsFromQueue,
  type ExtraWorkout, type ExtraWorkoutItem, type LocalTodayItem, type PlanStep, type PlanStepOverride,
  type QueueState, type RollingPlan, type ScheduleEvent, type ScheduleEventAction,
} from '../domain/plan';
import { activePlan, getSettings, settingsChanged, updateSettings } from '../store/settings';
import { getMeta, getSamples, putMeta, replaceSamples } from '../store/db';
import { pandolfKcalPerMin } from '../domain/ruckHud';
import type { Sample } from '../types';
import { createManualActivity, deleteEvent, fetchActivities, fetchActivityStreams, fetchEvents, hasKey, syncAthleteFtp } from './api';

export type TodayItem = LocalTodayItem;
export type CalendarStatus = 'nokey' | 'loading' | 'ok' | 'error';

const LEGACY_CLEANUP_KEY = 'armory.cleanup_staged_events.v1';
export const MIG_2026_12_21_DISNEY_10K_KEY = 'armory.mig.disney10k_holiday_compress.v1';
export const MIG_2026_12_31_PHASE2_KEY = 'armory.mig.phase2_toughruck.v1';
const REPAIR_2026_12_05_Z2_KEY = 'armory.repair_2026_12_05_z2_v1';
const REPAIR_2026_12_05_Z2_SAMPLES_KEY = 'armory.repair_2026_12_05_z2_samples_v1';
const REPAIR_2026_12_06_RUCK_KEY = 'armory.repair_2026_12_06_ruck_v1';
const DEC6_RUCK_LOCAL_ID = 'mxcjwdhp3tgh';
const DEC6_RUCK_ACTIVITY_ID = 'i219307885';
const DEC6_RUCK_START_MS = 1796604359493;
const DEC6_RUCK_NOTES =
  'Pack weight: 20 lb · Indoor · 1.0% grade · 21:55 @ 3.0 mph → 9:30 @ 3.5 mph (T101 console + 1:25 warmup HR reconstructed)';
let lastFtpSync = 0;

export interface Dec6RuckRepairResult {
  samples: Sample[];
  avgHr: number;
  maxHr: number;
  distanceM: number;
  kcal: number;
}

/**
 * Deterministically reconstructs the 2026-12-06 indoor ruck (`mxcjwdhp3tgh`) 1 Hz telemetry
 * from the Horizon T101 console photo (31:25, 1.65 mi, 3.0→3.5 mph, 1.0% incline, 20 lb pack)
 * while preserving all 1801 recorded Polar H10 beats and prepending an 85s warmup ramp (74→88 bpm).
 */
export function build20261206RuckRepair(existingSamples: readonly Sample[]): Dec6RuckRepairResult {
  const T_SECS = 1885;
  const PRE = 85;
  const SWITCH_T = 1315;
  const V1_KMH = 3.0 * 1.609344;
  const V2_KMH = 3.5 * 1.609344;
  const BODY_KG = 88.487;
  const PACK_KG = 20.0 * 0.45359237;
  const INC_PCT = 1.0;

  if (
    existingSamples.length >= T_SECS + 1
    && existingSamples[existingSamples.length - 1].dist >= 2600
    && existingSamples[existingSamples.length - 1].inc !== undefined
  ) {
    let hrSum = 0;
    let hrCount = 0;
    let maxHr = 0;
    for (const s of existingSamples) {
      if (s.hr > 30) {
        hrSum += s.hr;
        hrCount++;
        if (s.hr > maxHr) maxHr = s.hr;
      }
    }
    const last = existingSamples[existingSamples.length - 1];
    return {
      samples: [...existingSamples],
      avgHr: hrCount ? hrSum / hrCount : 0,
      maxHr,
      distanceM: last.dist,
      kcal: last.kcal,
    };
  }

  const expectedRecorded = T_SECS + 1 - PRE;
  const recordedHrs: number[] = [];
  if (existingSamples.length >= expectedRecorded) {
    const startIdx = existingSamples.length - expectedRecorded;
    for (let i = startIdx; i < existingSamples.length; i++) {
      recordedHrs.push(Math.round(existingSamples[i].hr));
    }
  } else if (existingSamples.length > 0) {
    for (const s of existingSamples) recordedHrs.push(Math.round(s.hr));
  }

  const firstRealHr = recordedHrs.find((h) => h > 30) ?? 88;
  const denom = 1 - Math.exp(-PRE / 35);
  const samples: Sample[] = [];
  let dist = 0;
  let kcal = 0;
  let hrSum = 0;
  let hrCount = 0;
  let maxHr = 0;

  for (let t = 0; t <= T_SECS; t++) {
    const spdKmh = t <= SWITCH_T ? V1_KMH : V2_KMH;
    if (t > 0) {
      dist += spdKmh / 3.6;
      kcal += pandolfKcalPerMin({
        bodyKg: BODY_KG,
        packKg: PACK_KG,
        spdKmh,
        inclinePct: INC_PCT,
        terrain: 1.0,
      }) / 60;
    }

    let hr: number;
    if (t < PRE) {
      const frac = (1 - Math.exp(-t / 35)) / denom;
      const base = 74 + (firstRealHr - 74) * frac;
      const wobble = Math.sin(t * 0.23) * 0.8 + Math.cos(t * 0.11) * 0.5;
      hr = t >= 82 ? firstRealHr : Math.round(Math.max(73, Math.min(89, base + wobble)));
    } else {
      const idx = t - PRE;
      const raw = idx < recordedHrs.length ? recordedHrs[idx] : 0;
      if (raw > 30) {
        hr = raw;
      } else {
        const prog = (t - PRE) / Math.max(1, T_SECS - PRE);
        hr = Math.round(firstRealHr + prog * 18);
      }
    }

    if (hr > 30) {
      hrSum += hr;
      hrCount++;
      if (hr > maxHr) maxHr = hr;
    }
    samples.push({
      t,
      w: 0,
      cad: 0,
      hr,
      dist,
      kcal,
      tr: 0,
      spd: spdKmh,
      inc: INC_PCT,
    });
  }

  return {
    samples,
    avgHr: hrCount ? hrSum / hrCount : 0,
    maxHr,
    distanceM: dist,
    kcal,
  };
}

/**
 * Pure one-time migration for the Dec 21 colonoscopy → Fri Jan 8 Disney 10K finish:
 * switches an active `phase1` queue (Steps 25–31, plus cleanly-finished Step 31 -> 32
 * before Step 32 diverges) onto the 42-step `phase1-disney10k` plan, clears stale
 * `phase1` step overrides >= 26 so old indices cannot clobber the compressed steps,
 * stages Step 26 cleanly for Tue Dec 22 (preventing bogus colonoscopy-day rollovers),
 * and prunes any colonoscopy-day `26:0` push/rollover event from `2026-12-21 -> 2026-12-22`.
 */
export function build20261221Disney10kMigration(args: {
  queue: QueueState;
  planStepOverrides?: Record<number, PlanStepOverride>;
  today: string;
}): { queue: QueueState; planStepOverrides: Record<number, PlanStepOverride>; migrated: boolean } {
  const { queue, today } = args;
  const overrides = args.planStepOverrides ?? {};
  if (today > '2027-01-08') {
    return { queue, planStepOverrides: overrides, migrated: false };
  }
  if (queue.planId !== PHASE1_PLAN.id) {
    return { queue, planStepOverrides: overrides, migrated: false };
  }
  if (
    queue.stepIndex < 25
    || queue.stepIndex > 32
    || (queue.stepIndex === 31 && queue.completedSlots.length > 0)
    || (queue.stepIndex === 32 && queue.completedSlots.length > 0)
  ) {
    return { queue, planStepOverrides: overrides, migrated: false };
  }

  const hasDivergentFutureKey = (keys: Iterable<string>): boolean => {
    for (const k of keys) {
      const p = parseSlotKey(k);
      if (p && p.stepIndex >= 32) return true;
    }
    return false;
  };
  if (
    hasDivergentFutureKey(Object.keys(queue.doneEarly ?? {}))
    || hasDivergentFutureKey(Object.keys(queue.skippedSlots ?? {}))
    || hasDivergentFutureKey(Object.keys(queue.removedSlots ?? {}))
    || hasDivergentFutureKey((queue.carryOver ?? []).map((c) => c.planSlot))
  ) {
    return { queue, planStepOverrides: overrides, migrated: false };
  }

  const nextOverrides: Record<number, PlanStepOverride> = {};
  for (const [k, ov] of Object.entries(overrides)) {
    const idx = Number(k);
    if (Number.isInteger(idx) && idx >= 0 && idx < 26) {
      nextOverrides[idx] = ov;
    }
  }

  // If `v0.241` already completed 1-slot `phase1` Step 31 (Upper 1) and auto-advanced to Step 32,
  // remap cleanly back to `phase1-disney10k` Step 31 with slot 0 resolved so 31:1 (Peak 48m) is up next.
  let nextStepIndex = queue.stepIndex;
  let nextCompletedSlots = queue.completedSlots;
  let nextCompletedSlotDates = queue.completedSlotDates;
  let nextStepDates = queue.stepDates;
  let nextStagedDate = queue.stagedDate;
  let nextSlotDates = queue.slotDates;
  if (queue.stepIndex === 32) {
    const prev31Date = queue.stepDates?.[31];
    const wasSkippedOrRemoved = !!(queue.skippedSlots?.['31:0'] || queue.removedSlots?.['31:0']);
    nextStepIndex = 31;
    nextCompletedSlots = wasSkippedOrRemoved ? [] : [0];
    nextCompletedSlotDates = wasSkippedOrRemoved ? {} : { 0: prev31Date ?? today };
    if (queue.stepDates && 31 in queue.stepDates) {
      nextStepDates = { ...queue.stepDates };
      delete nextStepDates[31];
    }
    if (prev31Date && prev31Date === today) {
      nextStagedDate = today;
    }
    nextSlotDates = {};
  }

  const stageTueDec22 = today <= '2026-12-21' && nextStepIndex === 26 && nextCompletedSlots.length === 0;
  const normalizeTueDec22 = today === '2026-12-22'
    && nextStepIndex === 26
    && nextCompletedSlots.length === 0
    && (!nextStagedDate || nextStagedDate <= '2026-12-21');
  if (stageTueDec22 || normalizeTueDec22) {
    nextStagedDate = '2026-12-22';
    if (nextSlotDates && nextSlotDates[0] && nextSlotDates[0] <= '2026-12-22') {
      nextSlotDates = { ...nextSlotDates };
      delete nextSlotDates[0];
    }
  }

  const nextExtras = stageTueDec22 && Array.isArray(queue.extras)
    ? queue.extras.map((x) => (!x.doneDate && !x.skippedDate && x.date <= '2026-12-21' ? { ...x, date: '2026-12-22' } : x))
    : queue.extras;

  const nextScheduleLog = Array.isArray(queue.scheduleLog)
    ? queue.scheduleLog.filter((ev) => !(
        ev.planSlot === '26:0'
        && (ev.action === 'missed_rollover' || ev.action === 'pushed')
        && ev.fromYmd === '2026-12-21'
        && ev.toYmd === '2026-12-22'
      ))
    : queue.scheduleLog;

  const nextQueue: QueueState = {
    ...queue,
    planId: PHASE1_DISNEY_10K_PLAN.id,
    stepIndex: nextStepIndex,
    completedSlots: nextCompletedSlots,
    ...(nextCompletedSlotDates !== undefined ? { completedSlotDates: nextCompletedSlotDates } : {}),
    ...(nextStepDates !== undefined ? { stepDates: nextStepDates } : {}),
    stagedDate: nextStagedDate,
    ...(nextSlotDates !== undefined ? { slotDates: nextSlotDates } : {}),
    ...(nextExtras !== undefined ? { extras: nextExtras } : {}),
    ...(nextScheduleLog !== undefined ? { scheduleLog: nextScheduleLog } : {}),
  };
  return { queue: nextQueue, planStepOverrides: nextOverrides, migrated: true };
}

export const localDate = (d = new Date()): string =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

const localIsoNow = (d = new Date()): string => {
  const p = (n: number): string => String(n).padStart(2, '0');
  return `${localDate(d)}T${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
};

export function addDays(ymd: string, days: number): string {
  const [y, m, d] = ymd.split('-').map(Number);
  const dt = new Date(y, m - 1, d + days);
  return localDate(dt);
}

/** Milliseconds until 2 seconds past the next local midnight (minimum 1s). */
export function msUntilNextLocalMidnight(now = new Date()): number {
  const next = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1, 0, 0, 2, 0);
  return Math.max(1_000, next.getTime() - now.getTime());
}

class Calendar {
  items: TodayItem[] = [];
  status: CalendarStatus = 'ok';
  error = '';
  readonly changed = new Emitter();
  private inflight: Promise<void> | null = null;
  private activeDay = localDate();
  private lastRefreshMs = 0;
  private midnightTimer: ReturnType<typeof setTimeout> | null = null;
  private markingSlots = new Set<string>();

  private plan(q: QueueState = getSettings().queue): RollingPlan {
    return activePlan(q.planId);
  }

  constructor() {
    this.migrate20261221Disney10k();
    this.migrate20261231Phase2ToughRuck();
    this.repair20261205DoubledZ2();
    this.repair20261206Ruck();
    this.syncLocalState();
    settingsChanged.on(() => {
      const q = getSettings().queue;
      this.items = todayItemsFromQueue(this.plan(q), q, localDate());
    });
    if (typeof window !== 'undefined' && typeof document !== 'undefined') {
      this.scheduleMidnightRollover();
      document.addEventListener('visibilitychange', () => {
        if (!document.hidden) this.checkDayRollover(true);
      });
      window.addEventListener('focus', () => {
        this.checkDayRollover(true);
      });
    }
  }

  private scheduleMidnightRollover(): void {
    if (typeof window === 'undefined') return;
    if (this.midnightTimer !== null) clearTimeout(this.midnightTimer);
    this.midnightTimer = setTimeout(() => {
      this.checkDayRollover(true);
    }, msUntilNextLocalMidnight());
  }

  /** Reconciles the local rolling queue synchronously with zero network latency. Returns true if state/items changed. */
  private syncLocalState(overrideQueue?: QueueState): boolean {
    const today = localDate();
    const s = getSettings();
    const inputQ = overrideQueue ?? s.queue;
    const plan = this.plan(inputQ);
    const ops = reconcileQueue({
      plan,
      state: inputQ,
      activities: [],
      today,
      tomorrow: addDays(today, 1),
      restDay: s.restDay,
    });
    const queueChanged = JSON.stringify(ops.nextState) !== JSON.stringify(s.queue);
    if (queueChanged) {
      updateSettings({ queue: ops.nextState });
    }
    const nextItems = todayItemsFromQueue(plan, ops.nextState, today);
    const itemsChanged = JSON.stringify(nextItems) !== JSON.stringify(this.items);
    this.items = nextItems;
    return queueChanged || itemsChanged;
  }

  /** Rolls over Today if the local calendar date changed (e.g. left open overnight) and refreshes when stale. */
  checkDayRollover(refreshIfStale = false): boolean {
    this.scheduleMidnightRollover();
    const today = localDate();
    if (today !== this.activeDay) {
      this.activeDay = today;
      this.syncLocalState();
      this.changed.emit();
      void this.refresh();
      return true;
    }
    if (refreshIfStale && Date.now() - this.lastRefreshMs > 5 * 60_000) {
      void this.refresh();
    }
    return false;
  }

  /** Today's planned workouts, for one equipment tab. */
  forEquipment(eq: string): TodayItem[] {
    return this.items.filter((i) => modalityOf(i) === eq);
  }

  /** Active rolling-plan step (or null if active block is complete). */
  currentStep(): PlanStep | null {
    const q = getSettings().queue;
    return this.plan(q).steps[q.stepIndex] ?? null;
  }

  /** Non-null when today's remaining work is pushed/staged to tomorrow (or a future date). */
  upcomingStep(): { title: string; date: string } | null {
    const s = getSettings();
    const step = this.plan(s.queue).steps[s.queue.stepIndex];
    if (!step) return null;
    const today = localDate();
    if (s.queue.stagedDate && s.queue.stagedDate > today) {
      return { title: step.title, date: s.queue.stagedDate };
    }
    const pending = step.slots
      .map((sl, si) => ({ sl, si, k: slotKey(s.queue.stepIndex, si) }))
      .filter((x) =>
        !s.queue.completedSlots.includes(x.si)
        && !s.queue.doneEarly?.[x.k]
        && !s.queue.skippedSlots?.[x.k]
        && !s.queue.removedSlots?.[x.k]
        && !(s.queue.carryOver ?? []).some((c) => c.planSlot === x.k),
      );
    const dates = pending.map((x) => s.queue.slotDates?.[x.si] ?? '');
    if (pending.length && dates.every((d) => d > today)) {
      return { title: pending.map((x) => x.sl.name).join(' + '), date: dates.sort()[0] };
    }
    return null;
  }

  refresh(): Promise<void> {
    if (this.inflight) return this.inflight;
    this.inflight = this.runRefresh().finally(() => {
      this.inflight = null;
    });
    return this.inflight;
  }

  private async runRefresh(): Promise<void> {
    const today = localDate();
    const dayChanged = this.activeDay !== today;
    this.activeDay = today;
    if (this.syncLocalState() || dayChanged) {
      this.changed.emit();
    }

    if (!hasKey()) {
      this.status = 'ok';
      this.error = '';
      return;
    }
    this.lastRefreshMs = Date.now();
    const tomorrow = addDays(today, 1);

    try {
      // One-time cleanup of legacy armory-q-* / armory-carry-* staged events on Intervals.icu
      if (typeof localStorage !== 'undefined' && !localStorage.getItem(LEGACY_CLEANUP_KEY)) {
        const oldEvents = await fetchEvents(addDays(today, -14), addDays(today, 21));
        for (const ev of oldEvents) {
          if (!ev.paired_activity_id && (isPlanExternalId(ev.external_id) || (ev.external_id ?? '').startsWith('armory-carry-'))) {
            await deleteEvent(ev.id).catch(() => {});
          }
        }
        localStorage.setItem(LEGACY_CLEANUP_KEY, '1');
      }

      if (typeof localStorage !== 'undefined' && typeof indexedDB !== 'undefined' && !localStorage.getItem(REPAIR_2026_12_05_Z2_SAMPLES_KEY)) {
        await this.sync20261205Z2Samples();
      }

      const activities = await fetchActivities(addDays(today, -3), tomorrow);
      const s = getSettings();
      const plan = this.plan(s.queue);
      const ops = reconcileQueue({
        plan,
        state: s.queue,
        activities,
        today,
        tomorrow,
        restDay: s.restDay,
      });
      if (JSON.stringify(ops.nextState) !== JSON.stringify(s.queue)) {
        updateSettings({ queue: ops.nextState });
      }
      this.items = todayItemsFromQueue(plan, ops.nextState, today);
      this.status = 'ok';
      this.error = '';

      if (Date.now() - lastFtpSync > 10 * 60_000) {
        lastFtpSync = Date.now();
        void syncAthleteFtp(false).catch(() => {});
      }
    } catch {
      // Offline / Intervals unreachable never blocks the local schedule
      this.status = 'ok';
      this.error = '';
    }
    this.changed.emit();
  }

  /** Marks one planned slot (or extra carry-over workout) complete locally and logs to Intervals.icu if configured. */
  async markSlotDone(planSlot: string): Promise<void> {
    if (this.markingSlots.has(planSlot)) return;
    this.markingSlots.add(planSlot);
    try {
      const today = localDate();
      const exId = parseExtraKey(planSlot);
      if (exId) {
        const ex = getSettings().queue.extras?.find((x) => x.id === exId);
        if (!ex) return;
        this.markSlotDoneEarly(planSlot, null, today);
        if (hasKey()) {
          try {
            const actId = await createManualActivity({
              startLocalIso: localIsoNow(),
              name: ex.name,
              description: 'Marked done in Armory Fit',
              seconds: ex.seconds || 1800,
              type: 'WeightTraining',
              externalId: `armory-done-extra-${exId}-${today}`,
              pairedEventId: null,
            });
            const cur = getSettings();
            const consumedIds = Array.from(new Set([...cur.queue.consumedIds, String(actId)])).slice(-40);
            updateSettings({ queue: { ...cur.queue, consumedIds } });
          } catch { /* offline fallback already recorded locally */ }
        }
        return;
      }

      const plan = this.plan();
      const parsed = parseSlotKey(planSlot);
      const slot = parsed ? plan.steps[parsed.stepIndex]?.slots[parsed.slotIndex] : undefined;
      if (!parsed || !slot) return;
      this.markSlotDoneEarly(planSlot, null, today);
      if (hasKey()) {
        try {
          const actId = await createManualActivity({
            startLocalIso: localIsoNow(),
            name: slot.name,
            description: 'Marked done in Armory Fit',
            seconds: slot.seconds || 2400,
            type: slot.intervalsType,
            externalId: `armory-done-${plan.id}-${parsed.stepIndex}-${parsed.slotIndex}-${today}`,
            pairedEventId: null,
          });
          const cur = getSettings();
          const consumedIds = Array.from(new Set([...cur.queue.consumedIds, String(actId)])).slice(-40);
          updateSettings({ queue: { ...cur.queue, consumedIds } });
        } catch { /* offline fallback already recorded locally */ }
      }
    } finally {
      this.markingSlots.delete(planSlot);
    }
  }

  /** Resolves display metadata and current scheduled date for a `step:slot` or `extra:<id>` key. */
  private describeSlot(
    q: QueueState,
    planSlot: string,
    today: string,
    restDay: number | null,
  ): {
    slotName: string;
    equipment: ScheduleEvent['equipment'];
    programId: string | null;
    stepIndex?: number;
    slotIndex?: number;
    scheduledYmd: string | null;
    originYmd: string | null;
  } | null {
    const plan = this.plan(q);
    const exId = parseExtraKey(planSlot);
    const earliestMovedFrom = (q.scheduleLog ?? []).find(
      (ev) => ev.planSlot === planSlot && (ev.action === 'pushed' || ev.action === 'carried_over' || ev.action === 'missed_rollover') && !!ev.fromYmd,
    )?.fromYmd ?? null;

    if (exId) {
      const ex = (q.extras ?? []).find((x) => x.id === exId);
      if (!ex) return null;
      return {
        slotName: ex.name,
        equipment: modalityOf(ex),
        programId: null,
        scheduledYmd: ex.date,
        originYmd: earliestMovedFrom ?? ex.date,
      };
    }

    const parsed = parseSlotKey(planSlot);
    if (!parsed) return null;
    const slot = plan.steps[parsed.stepIndex]?.slots[parsed.slotIndex];
    if (!slot) return null;
    const proj = projectPlan(plan, q, today, restDay);
    const scheduledYmd = proj[parsed.stepIndex]?.slotDates[parsed.slotIndex] ?? proj[parsed.stepIndex]?.date ?? null;
    return {
      slotName: slot.name,
      equipment: modalityOf(slot),
      programId: slot.programId ?? null,
      stepIndex: parsed.stepIndex,
      slotIndex: parsed.slotIndex,
      scheduledYmd,
      originYmd: earliestMovedFrom ?? scheduledYmd,
    };
  }

  private buildEvent(
    q: QueueState,
    planSlot: string,
    action: ScheduleEventAction,
    opts: { ymd?: string; fromYmd?: string | null; toYmd?: string | null; detail?: string } = {},
  ): ScheduleEvent | null {
    const s = getSettings();
    const today = opts.ymd ?? localDate();
    const meta = this.describeSlot(q, planSlot, today, s.restDay);
    if (!meta) return null;
    return {
      id: `ev-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      ts: Date.now(),
      ymd: today,
      action,
      planSlot,
      ...(meta.stepIndex != null ? { stepIndex: meta.stepIndex } : {}),
      ...(meta.slotIndex != null ? { slotIndex: meta.slotIndex } : {}),
      slotName: meta.slotName,
      equipment: meta.equipment,
      programId: meta.programId,
      fromYmd: opts.fromYmd !== undefined ? opts.fromYmd : meta.scheduledYmd,
      toYmd: opts.toYmd !== undefined ? opts.toYmd : today,
      ...(opts.detail ? { detail: opts.detail } : {}),
    };
  }

  private appendLog(q: QueueState, events: (ScheduleEvent | null)[]): QueueState {
    const valid = events.filter((e): e is ScheduleEvent => !!e);
    if (!valid.length) return q;
    return { ...q, scheduleLog: appendScheduleEvents(q.scheduleLog, valid) };
  }

  /** Marks a planned slot or extra carry-over workout `(skipped)` locally. */
  skipSlot(planSlot: string): void {
    const s = getSettings();
    const today = localDate();
    const ev = this.buildEvent(s.queue, planSlot, 'skipped', { ymd: today, toYmd: today });
    const exId = parseExtraKey(planSlot);
    if (exId) {
      const extras = (s.queue.extras ?? []).map((x) => (x.id === exId ? { ...x, skippedDate: today } : x));
      this.syncLocalState(this.appendLog({ ...s.queue, extras }, [ev]));
      this.changed.emit();
      return;
    }
    const skippedSlots = { ...(s.queue.skippedSlots ?? {}), [planSlot]: today };
    const removedSlots = { ...(s.queue.removedSlots ?? {}) };
    delete removedSlots[planSlot];
    const doneEarly = { ...(s.queue.doneEarly ?? {}) };
    delete doneEarly[planSlot];
    const carryOver = (s.queue.carryOver ?? []).filter((c) => c.planSlot !== planSlot);
    const parsed = parseSlotKey(planSlot);
    let completedSlots = s.queue.completedSlots;
    const completedSlotDates = { ...(s.queue.completedSlotDates ?? {}) };
    const slotDates = { ...(s.queue.slotDates ?? {}) };
    if (parsed?.stepIndex === s.queue.stepIndex) {
      completedSlots = completedSlots.filter((idx) => idx !== parsed.slotIndex);
      delete completedSlotDates[parsed.slotIndex];
      delete slotDates[parsed.slotIndex];
    }
    this.syncLocalState(this.appendLog({ ...s.queue, completedSlots, completedSlotDates, slotDates, skippedSlots, removedSlots, doneEarly, carryOver }, [ev]));
    this.changed.emit();
  }

  /** Drops a planned slot or carry-over extra cleanly without marking `(skipped)` or logging externally. */
  removeSlot(planSlot: string): void {
    const s = getSettings();
    const today = localDate();
    const ev = this.buildEvent(s.queue, planSlot, 'removed', { ymd: today, toYmd: today });
    const exId = parseExtraKey(planSlot);
    if (exId) {
      const extras = (s.queue.extras ?? []).filter((x) => x.id !== exId);
      this.syncLocalState(this.appendLog({ ...s.queue, extras }, [ev]));
      this.changed.emit();
      return;
    }
    const removedSlots = { ...(s.queue.removedSlots ?? {}), [planSlot]: today };
    const skippedSlots = { ...(s.queue.skippedSlots ?? {}) };
    delete skippedSlots[planSlot];
    const doneEarly = { ...(s.queue.doneEarly ?? {}) };
    delete doneEarly[planSlot];
    const carryOver = (s.queue.carryOver ?? []).filter((c) => c.planSlot !== planSlot);
    const parsed = parseSlotKey(planSlot);
    const slotDates = { ...(s.queue.slotDates ?? {}) };
    let completedSlots = s.queue.completedSlots;
    const completedSlotDates = { ...(s.queue.completedSlotDates ?? {}) };
    if (parsed?.stepIndex === s.queue.stepIndex) {
      completedSlots = completedSlots.filter((idx) => idx !== parsed.slotIndex);
      delete completedSlotDates[parsed.slotIndex];
      delete slotDates[parsed.slotIndex];
    }
    this.syncLocalState(this.appendLog({ ...s.queue, completedSlots, completedSlotDates, removedSlots, skippedSlots, doneEarly, carryOver, slotDates }, [ev]));
    this.changed.emit();
  }

  /** Moves just this workout to tomorrow and holds the rolling schedule back until it finishes. */
  pushSlotToTomorrow(planSlot: string): void {
    const today = localDate();
    const tomorrow = addDays(today, 1);
    const s = getSettings();
    const ev = this.buildEvent(s.queue, planSlot, 'pushed', { ymd: today, toYmd: tomorrow });
    const exId = parseExtraKey(planSlot);
    if (exId) {
      const extras = (s.queue.extras ?? []).map((x) => (x.id === exId ? { ...x, date: tomorrow } : x));
      this.syncLocalState(this.appendLog({ ...s.queue, extras }, [ev]));
      this.changed.emit();
      return;
    }
    const parsed = parseSlotKey(planSlot);
    if (!parsed) return;
    const carryIdx = (s.queue.carryOver ?? []).findIndex((c) => c.planSlot === planSlot);
    if (carryIdx >= 0) {
      const carryOver = (s.queue.carryOver ?? []).map((c, idx) => (idx === carryIdx ? { ...c, date: tomorrow } : c));
      this.syncLocalState(this.appendLog({ ...s.queue, carryOver }, [ev]));
    } else if (parsed.stepIndex === s.queue.stepIndex) {
      const slotDates = { ...(s.queue.slotDates ?? {}), [parsed.slotIndex]: tomorrow };
      this.syncLocalState(this.appendLog({ ...s.queue, slotDates }, [ev]));
    } else {
      return;
    }
    this.changed.emit();
  }

  /** Carries this workout to tomorrow independently while letting tomorrow's regular schedule advance normally. */
  addSlotToTomorrow(planSlot: string): void {
    const today = localDate();
    const tomorrow = addDays(today, 1);
    const s = getSettings();
    const exId = parseExtraKey(planSlot);
    if (exId) {
      this.pushSlotToTomorrow(planSlot);
      return;
    }
    const parsed = parseSlotKey(planSlot);
    if (!parsed) return;
    const ev = this.buildEvent(s.queue, planSlot, 'carried_over', { ymd: today, toYmd: tomorrow });
    const carryOver = (s.queue.carryOver ?? []).filter((c) => c.planSlot !== planSlot);
    carryOver.push({ planSlot, date: tomorrow });
    const slotDates = { ...(s.queue.slotDates ?? {}) };
    if (parsed.stepIndex === s.queue.stepIndex) delete slotDates[parsed.slotIndex];
    this.syncLocalState(this.appendLog({ ...s.queue, carryOver, slotDates }, [ev]));
    this.changed.emit();
  }

  /** Pulls tomorrow's scheduled or carried-over work onto today. */
  pullTomorrowToToday(): void {
    const today = localDate();
    const s = getSettings();
    const plan = this.plan(s.queue);
    const evs: (ScheduleEvent | null)[] = [];
    for (const c of s.queue.carryOver ?? []) {
      if (c.date > today) evs.push(this.buildEvent(s.queue, c.planSlot, 'pulled_early', { ymd: today, fromYmd: c.date, toYmd: today }));
    }
    for (const x of s.queue.extras ?? []) {
      if (!x.doneDate && !x.skippedDate && x.date > today) {
        evs.push(this.buildEvent(s.queue, `extra:${x.id}`, 'pulled_early', { ymd: today, fromYmd: x.date, toYmd: today }));
      }
    }
    const activeStep = plan.steps[s.queue.stepIndex];
    if (activeStep) {
      activeStep.slots.forEach((_, si) => {
        const k = slotKey(s.queue.stepIndex, si);
        const ov = s.queue.slotDates?.[si] ?? (s.queue.stagedDate && s.queue.stagedDate > today ? s.queue.stagedDate : null);
        if (ov && ov > today && !s.queue.completedSlots.includes(si) && !s.queue.skippedSlots?.[k] && !s.queue.removedSlots?.[k]) {
          evs.push(this.buildEvent(s.queue, k, 'pulled_early', { ymd: today, fromYmd: ov, toYmd: today }));
        }
      });
    }
    const carryOver = (s.queue.carryOver ?? []).map((c) => (c.date > today ? { ...c, date: today } : c));
    const extras = (s.queue.extras ?? []).map((x) => (!x.doneDate && !x.skippedDate && x.date > today ? { ...x, date: today } : x));
    this.syncLocalState(this.appendLog({
      ...s.queue,
      stagedDate: today,
      slotDates: {},
      carryOver,
      extras,
    }, evs));
    this.changed.emit();
  }

  /** Shifts the rolling queue to `stepIndex` starting Today (marking bypassed incomplete slots `(skipped)`). */
  setStep(stepIndex: number): void {
    const s = getSettings();
    const plan = this.plan(s.queue);
    const clamped = Math.max(0, Math.min(stepIndex, plan.steps.length));
    const today = localDate();
    const proj = projectPlan(plan, s.queue, today, s.restDay);
    const targetStep = plan.steps[clamped];
    const shiftDetail = targetStep ? `Shifted to Wk ${targetStep.week} · Day ${targetStep.day}` : 'Shifted past end of block';
    const doneEarly = { ...(s.queue.doneEarly ?? {}) };
    const skippedSlots = { ...(s.queue.skippedSlots ?? {}) };
    const removedSlots = { ...(s.queue.removedSlots ?? {}) };
    let carryOver = [...(s.queue.carryOver ?? [])];
    const evs: (ScheduleEvent | null)[] = [];

    if (clamped > s.queue.stepIndex) {
      for (let i = s.queue.stepIndex; i < clamped; i++) {
        const step = plan.steps[i];
        if (!step) continue;
        for (let si = 0; si < step.slots.length; si++) {
          const k = slotKey(i, si);
          const wasDone = (i === s.queue.stepIndex && s.queue.completedSlots.includes(si)) || !!doneEarly[k];
          const carried = carryOver.some((c) => c.planSlot === k);
          if (!wasDone && !carried && !skippedSlots[k] && !removedSlots[k]) {
            skippedSlots[k] = today;
            const fromYmd = proj[i]?.slotDates[si] ?? proj[i]?.date ?? today;
            evs.push(this.buildEvent(s.queue, k, 'shifted', { ymd: today, fromYmd, toYmd: today, detail: shiftDetail }));
          }
        }
      }
    }

    if (targetStep) {
      for (let si = 0; si < targetStep.slots.length; si++) {
        const k = slotKey(clamped, si);
        delete doneEarly[k];
        delete skippedSlots[k];
        delete removedSlots[k];
        carryOver = carryOver.filter((c) => c.planSlot !== k);
      }
    }

    this.syncLocalState(this.appendLog({
      ...s.queue,
      stepIndex: clamped,
      completedSlots: [],
      completedSlotDates: {},
      stagedDate: clamped < plan.steps.length ? today : null,
      slotDates: {},
      doneEarly,
      skippedSlots,
      removedSlots,
      carryOver,
    }, evs));
    this.changed.emit();
  }

  /** Marks a specific plan slot (`stepIndex:slotIndex` or `extra:<id>`) done locally and reconciles. */
  markSlotDoneEarly(planSlot: string, activityId?: string | null, date = localDate()): void {
    const s = getSettings();
    const meta = this.describeSlot(s.queue, planSlot, date, s.restDay);
    const consumedIds = activityId
      ? Array.from(new Set([...s.queue.consumedIds, String(activityId)])).slice(-40)
      : s.queue.consumedIds;
    const exId = parseExtraKey(planSlot);
    if (exId) {
      const ev = this.buildEvent(s.queue, planSlot, 'completed', {
        ymd: date,
        fromYmd: meta?.originYmd ?? date,
        toYmd: date,
      });
      const extras = (s.queue.extras ?? []).map((x) => {
        if (x.id !== exId) return x;
        const { skippedDate: _ignored, ...rest } = x;
        return { ...rest, doneDate: date };
      });
      this.syncLocalState(this.appendLog({ ...s.queue, extras, consumedIds }, [ev]));
      this.changed.emit();
      return;
    }

    const parsed = parseSlotKey(planSlot);
    if (!parsed) return;
    const isEarly = parsed.stepIndex > s.queue.stepIndex
      || (!!meta?.scheduledYmd && date < meta.scheduledYmd);
    const ev = this.buildEvent(s.queue, planSlot, isEarly ? 'done_early' : 'completed', {
      ymd: date,
      fromYmd: meta?.originYmd ?? date,
      toYmd: date,
    });
    const skippedSlots = { ...(s.queue.skippedSlots ?? {}) };
    delete skippedSlots[planSlot];
    const removedSlots = { ...(s.queue.removedSlots ?? {}) };
    delete removedSlots[planSlot];
    const carryOver = (s.queue.carryOver ?? []).filter((c) => c.planSlot !== planSlot);

    if (parsed.stepIndex === s.queue.stepIndex) {
      const completedSlots = Array.from(new Set([...s.queue.completedSlots, parsed.slotIndex])).sort((a, b) => a - b);
      const completedSlotDates = { ...(s.queue.completedSlotDates ?? {}), [parsed.slotIndex]: date };
      const slotDates = { ...(s.queue.slotDates ?? {}) };
      delete slotDates[parsed.slotIndex];
      this.syncLocalState(this.appendLog({ ...s.queue, completedSlots, completedSlotDates, slotDates, skippedSlots, removedSlots, carryOver, consumedIds }, [ev]));
    } else {
      const doneEarly = { ...(s.queue.doneEarly ?? {}), [planSlot]: date };
      this.syncLocalState(this.appendLog({ ...s.queue, doneEarly, skippedSlots, removedSlots, carryOver, consumedIds }, [ev]));
    }
    this.changed.emit();
  }

  /** Marks a cherry-picked future cardio slot done locally and logs to Intervals.icu when available. */
  async completeFutureSlotExternally(stepIndex: number, slotIndex: number): Promise<void> {
    await this.markSlotDone(slotKey(stepIndex, slotIndex));
  }

  /** Returns any existing make-up ExtraWorkout linked to a finished session's skipped exercises. */
  makeupForSession(sessionId: string): ExtraWorkout | undefined {
    return (getSettings().queue.extras ?? []).find((x) => x.id === `makeup-${sessionId}`);
  }

  /** Schedules skipped exercises from a strength session as an ExtraWorkout for today or tomorrow. */
  scheduleSkippedMakeup(args: {
    sessionId: string;
    name: string;
    items: ExtraWorkoutItem[];
    when: 'today' | 'tomorrow';
    description: string;
  }): ExtraWorkout {
    const today = localDate();
    const date = args.when === 'today' ? today : addDays(today, 1);
    const id = `makeup-${args.sessionId}`;
    const seconds = Math.max(900, args.items.reduce((n, it) => n + it.sets * 180, 0));
    const entry: ExtraWorkout = {
      id,
      name: `${args.name} (Finish)`,
      date,
      equipment: 'strength',
      seconds,
      description: args.description,
      items: args.items.map((it) => ({ ...it })),
    };
    const s = getSettings();
    const extras = (s.queue.extras ?? []).filter((x) => x.id !== id);
    extras.push(entry);
    const ev: ScheduleEvent = {
      id: `ev-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      ts: Date.now(),
      ymd: today,
      action: 'unfinished_split',
      planSlot: `extra:${id}`,
      slotName: entry.name,
      equipment: 'strength',
      programId: null,
      fromYmd: today,
      toYmd: date,
      detail: args.description,
    };
    this.syncLocalState(this.appendLog({ ...s.queue, extras }, [ev]));
    this.changed.emit();
    return entry;
  }

  /** Logs when unfinished sets from a strength session are intentionally deleted at Finish time. */
  logUnfinishedDeleted(args: {
    sessionId: string;
    name: string;
    planSlot?: string | null;
    setsCount: number;
    summary: string;
  }): void {
    const today = localDate();
    const s = getSettings();
    const parsed = args.planSlot ? parseSlotKey(args.planSlot) : null;
    const ev: ScheduleEvent = {
      id: `ev-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      ts: Date.now(),
      ymd: today,
      action: 'unfinished_deleted',
      planSlot: args.planSlot || `session:${args.sessionId}`,
      ...(parsed ? { stepIndex: parsed.stepIndex, slotIndex: parsed.slotIndex } : {}),
      slotName: args.name,
      equipment: 'strength',
      programId: null,
      fromYmd: today,
      toYmd: today,
      detail: `${args.setsCount} set${args.setsCount === 1 ? '' : 's'} deleted: ${args.summary}`,
    };
    this.syncLocalState(this.appendLog(s.queue, [ev]));
    this.changed.emit();
  }

  /** One-time cleanup: undoes the 2026-12-05 dual-logged Z2 stealing future slot 20:1 and aligns mxb4nq7r7r7i meta to i218857661. */
  private repair20261205DoubledZ2(): void {
    if (typeof localStorage === 'undefined' || localStorage.getItem(REPAIR_2026_12_05_Z2_KEY)) return;
    const s = getSettings();
    const q = s.queue;
    let changed = false;

    let nextDoneEarly = q.doneEarly;
    if (q.doneEarly?.['20:1'] === '2026-12-05') {
      nextDoneEarly = { ...q.doneEarly };
      delete nextDoneEarly['20:1'];
      changed = true;
    }

    const prevLog = q.scheduleLog ?? [];
    const nextLog = prevLog.filter(
      (ev) => !(ev.ymd === '2026-12-05' && ev.planSlot === '20:1' && ev.action === 'done_early'),
    );
    if (nextLog.length !== prevLog.length) changed = true;

    const prevConsumed = q.consumedIds ?? [];
    const nextConsumed = prevConsumed.includes('i218857661')
      ? prevConsumed
      : [...prevConsumed, 'i218857661'].slice(-40);
    if (nextConsumed !== prevConsumed) changed = true;

    if (changed) {
      updateSettings({
        queue: {
          ...q,
          ...(nextDoneEarly ? { doneEarly: nextDoneEarly } : {}),
          scheduleLog: nextLog,
          consumedIds: nextConsumed,
        },
      });
    }
    localStorage.setItem(REPAIR_2026_12_05_Z2_KEY, '1');

    if (typeof indexedDB !== 'undefined') {
      void getMeta('mxb4nq7r7r7i')
        .then((m) => {
          if (!m) {
            localStorage.setItem(REPAIR_2026_12_05_Z2_SAMPLES_KEY, '1');
            return;
          }
          return putMeta({
            ...m,
            startEpochMs: 1796518324000,
            seconds: 1610,
            avgW: 117.9,
            maxW: 160,
            avgHr: 112.91,
            maxHr: 124,
            kj: 189.9,
            rpe: 4,
            activityId: 'i218857661',
            upload: 'done',
            patched: true,
            lastError: null,
          }, true);
        })
        .catch(() => {});
    }
  }

  /** One-time online hydration: replaces mxb4nq7r7r7i 1 Hz samples with the repaired Intervals.icu i218857661 streams. */
  private async sync20261205Z2Samples(): Promise<void> {
    if (typeof localStorage === 'undefined' || typeof indexedDB === 'undefined') return;
    try {
      const meta = await getMeta('mxb4nq7r7r7i');
      if (!meta) {
        localStorage.setItem(REPAIR_2026_12_05_Z2_SAMPLES_KEY, '1');
        return;
      }
      const streams = await fetchActivityStreams('i218857661');
      const times = streams.time;
      if (!Array.isArray(times) || times.length < 1600) return;

      const watts = streams.watts ?? [];
      const cadences = streams.cadence ?? [];
      const hrs = streams.heartrate ?? [];
      const dists = streams.distance ?? [];

      const samples: Sample[] = [];
      let kcalAcc = 0;
      let wSum = 0;
      let maxW = 0;
      let hrSum = 0;
      let hrCount = 0;
      let maxHr = 0;

      for (let i = 0; i < times.length; i++) {
        const w = typeof watts[i] === 'number' ? Number(watts[i]) : 0;
        const cad = typeof cadences[i] === 'number' ? Number(cadences[i]) : 0;
        const hr = typeof hrs[i] === 'number' ? Number(hrs[i]) : 0;
        const dist = typeof dists[i] === 'number' ? Number(dists[i]) : (samples.length ? samples[samples.length - 1].dist : 0);
        kcalAcc += w / 1000;
        wSum += w;
        if (w > maxW) maxW = w;
        if (hr > 0) {
          hrSum += hr;
          hrCount++;
          if (hr > maxHr) maxHr = hr;
        }
        samples.push({ t: times[i], w, cad, hr, dist, kcal: kcalAcc, tr: 0 });
      }

      await replaceSamples('mxb4nq7r7r7i', samples);
      await putMeta({
        ...meta,
        startEpochMs: 1796518324000,
        seconds: samples.length,
        avgW: samples.length ? wSum / samples.length : 0,
        maxW,
        avgHr: hrCount ? hrSum / hrCount : 0,
        maxHr,
        kj: kcalAcc,
        rpe: 4,
        activityId: 'i218857661',
        upload: 'done',
        patched: true,
        lastError: null,
      }, true);
      localStorage.setItem(REPAIR_2026_12_05_Z2_SAMPLES_KEY, '1');
    } catch {
      /* retry on next online refresh */
    }
  }

  /** One-time local migration: upgrades active Phase 1 queue onto the 42-step holiday-compressed Disney 10K schedule. */
  private migrate20261221Disney10k(): void {
    if (typeof localStorage === 'undefined' || localStorage.getItem(MIG_2026_12_21_DISNEY_10K_KEY)) return;
    const s = getSettings();
    const res = build20261221Disney10kMigration({
      queue: s.queue,
      planStepOverrides: s.planStepOverrides,
      today: localDate(),
    });
    if (res.migrated) {
      updateSettings({
        queue: res.queue,
        planStepOverrides: res.planStepOverrides,
      });
    }
    localStorage.setItem(MIG_2026_12_21_DISNEY_10K_KEY, '1');
  }

  /**
   * One-time local migration: upgrades an active `phase1-disney10k` queue onto the unified
   * `phase2-toughruck` plan (Steps 0–41 Disney 10K preserved 1:1 + Sat Jan 9 recovery +
   * 14-week Tough Ruck Boston build through Sun Apr 18, 2027) without touching live stepIndex or progress.
   */
  private migrate20261231Phase2ToughRuck(): void {
    if (typeof localStorage === 'undefined' || localStorage.getItem(MIG_2026_12_31_PHASE2_KEY)) return;
    const s = getSettings();
    if (s.queue.planId === PHASE1_DISNEY_10K_PLAN.id) {
      updateSettings({
        queue: { ...s.queue, planId: PHASE2_TOUGH_RUCK_PLAN.id },
      });
    }
    localStorage.setItem(MIG_2026_12_31_PHASE2_KEY, '1');
  }

  /** One-time local repair: upgrades Dec 6 indoor ruck (`mxcjwdhp3tgh`) to T101 console telemetry + Intervals `i219307885`. */
  private repair20261206Ruck(): void {
    if (typeof localStorage === 'undefined' || localStorage.getItem(REPAIR_2026_12_06_RUCK_KEY)) return;
    const s = getSettings();
    const q = s.queue;
    const prevConsumed = q.consumedIds ?? [];
    if (!prevConsumed.includes(DEC6_RUCK_ACTIVITY_ID)) {
      updateSettings({
        queue: {
          ...q,
          consumedIds: [...prevConsumed, DEC6_RUCK_ACTIVITY_ID].slice(-40),
        },
      });
    }

    if (typeof indexedDB === 'undefined') {
      localStorage.setItem(REPAIR_2026_12_06_RUCK_KEY, '1');
      return;
    }

    void Promise.all([getMeta(DEC6_RUCK_LOCAL_ID), getSamples(DEC6_RUCK_LOCAL_ID)])
      .then(async ([meta, existingSamples]) => {
        if (!meta) {
          localStorage.setItem(REPAIR_2026_12_06_RUCK_KEY, '1');
          return;
        }
        const built = build20261206RuckRepair(existingSamples);
        await replaceSamples(DEC6_RUCK_LOCAL_ID, built.samples);
        await putMeta({
          ...meta,
          equipment: 'treadmill',
          programId: 'ruck',
          startEpochMs: DEC6_RUCK_START_MS,
          seconds: 1885,
          distanceM: Number(built.distanceM.toFixed(1)),
          avgHr: built.avgHr,
          maxHr: built.maxHr,
          rpe: 4,
          activityId: DEC6_RUCK_ACTIVITY_ID,
          upload: 'done',
          patched: true,
          lastError: null,
          notes: DEC6_RUCK_NOTES,
        }, true);
        localStorage.setItem(REPAIR_2026_12_06_RUCK_KEY, '1');
      })
      .catch(() => {
        /* retry on next launch if IndexedDB is unavailable */
      });
  }
}

export const calendar = new Calendar();
