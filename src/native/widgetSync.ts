import {
  dayOfWeek, extraKey, fmtWeekSpan, modalityOf, projectPlan, shiftYmd, slotKey, stripModalityRank,
  type QueueState, type RollingPlan, type StripModality,
} from '../domain/plan';
import { shortSlotTitle, weekSunOf } from '../domain/weeklyReview';
import { calendar, localDate } from '../intervals/calendar';
import { sessionStats, type ExOf } from '../lifts/calc';
import { liftSettings, type Unit } from '../lifts/settings';
import { lifts } from '../lifts/store';
import { fmtDuration, fmtVolume } from '../lifts/summary';
import type { LiftSession } from '../lifts/types';
import { allMeta, metaSaved } from '../store/db';
import { activePlan, getSettings, settingsChanged } from '../store/settings';
import { EQUIPMENT_LABEL, type Equipment, type WorkoutMeta } from '../types';
import { isNative, updateNativeCalendarWidget } from './service';

const DOW_UPPER = ['SUN', 'MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT'];

export interface WidgetDayItem {
  title: string;
  sub: string;
  modality: StripModality;
  state: 'done' | 'pending' | 'skipped' | 'moved';
}

export interface WidgetDay {
  ymd: string;
  dow: string;
  dayNum: string;
  kind: 'done' | 'today' | 'upcoming' | 'skipped' | 'rest';
  items: WidgetDayItem[];
}

export interface WidgetWeek {
  sunYmd: string;
  span: string;
  wkLabel: string;
  days: WidgetDay[];
}

export interface WidgetCalendarPayload {
  v: 1;
  generatedYmd: string;
  generatedMs: number;
  weeks: WidgetWeek[];
}

function localYmdFromMs(ms: number): string {
  const d = new Date(ms);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

/** Pure builder producing 7 Sun–Sat weeks (`-2` .. `+4` relative to `today`) for the native Android widget. */
export function buildWidgetCalendarPayload(args: {
  today: string;
  nowMs?: number;
  plan: RollingPlan;
  queue: QueueState;
  restDay: number | null;
  liftSessions: LiftSession[];
  workoutsMeta: WorkoutMeta[];
  exOf: ExOf;
  unit: Unit;
}): WidgetCalendarPayload {
  const { today, plan, queue, restDay, liftSessions, workoutsMeta, exOf, unit } = args;
  const baseSun = weekSunOf(today);
  const proj = projectPlan(plan, queue, today, restDay);

  const movedSlotKeys = new Set<string>();
  for (const ev of queue.scheduleLog ?? []) {
    if (ev.action === 'pushed' || ev.action === 'carried_over' || ev.action === 'missed_rollover') {
      movedSlotKeys.add(ev.planSlot);
    }
  }
  for (const c of queue.carryOver ?? []) movedSlotKeys.add(c.planSlot);
  if (queue.slotDates) {
    for (const si of Object.keys(queue.slotDates)) {
      movedSlotKeys.add(slotKey(queue.stepIndex, Number(si)));
    }
  }

  const finishedLifts = liftSessions.filter((s) => s.status === 'done');
  const savedCardio = workoutsMeta.filter(
    (m) => m.status === 'saved' && (m.equipment !== 'strength' || m.programId === 'ruck'),
  );

  const liftsByDate = new Map<string, LiftSession[]>();
  for (const s of finishedLifts) {
    const ymd = localYmdFromMs(s.startMs);
    const arr = liftsByDate.get(ymd) ?? [];
    arr.push(s);
    liftsByDate.set(ymd, arr);
  }
  const cardioByDate = new Map<string, WorkoutMeta[]>();
  for (const m of savedCardio) {
    const ymd = localYmdFromMs(m.startEpochMs);
    const arr = cardioByDate.get(ymd) ?? [];
    arr.push(m);
    cardioByDate.set(ymd, arr);
  }

  const weeks: WidgetWeek[] = [];
  for (let wOff = -2; wOff <= 4; wOff++) {
    const sunYmd = shiftYmd(baseSun, wOff * 7);
    const weekSet = new Set<number>();
    const days: WidgetDay[] = [];

    for (let d = 0; d < 7; d++) {
      const ymd = shiftYmd(sunYmd, d);
      const items: WidgetDayItem[] = [];
      const dayLifts = liftsByDate.get(ymd) ?? [];
      const dayCardio = cardioByDate.get(ymd) ?? [];
      const donePlanSlots = new Set<string>();
      const untaggedEqs = new Set<StripModality>();

      for (const s of dayLifts) {
        if (s.planSlot) donePlanSlots.add(s.planSlot);
        else untaggedEqs.add('strength');
        const st = sessionStats(s, exOf);
        items.push({
          title: shortSlotTitle(s.name),
          sub: `${st.sets} sets · ${fmtVolume(st.volumeKg, unit)} · ${fmtDuration(st.durationSec)}`,
          modality: 'strength',
          state: 'done',
        });
      }
      for (const m of dayCardio) {
        const mod = modalityOf(m);
        if (m.planSlot) donePlanSlots.add(m.planSlot);
        else untaggedEqs.add(mod);
        const mins = Math.max(1, Math.round(m.seconds / 60));
        const sub = [
          `${mins}m`,
          m.avgW > 0 ? `${Math.round(m.avgW)}W` : '',
          m.avgHr > 0 ? `${Math.round(m.avgHr)} bpm` : '',
        ].filter(Boolean).join(' · ');
        items.push({
          title: shortSlotTitle(m.name),
          sub,
          modality: mod,
          state: 'done',
        });
      }

      const modLabel = (mod: StripModality, eq: Equipment): string => (mod === 'ruck' ? 'Ruck' : EQUIPMENT_LABEL[eq]);

      for (const p of proj) {
        p.step.slots.forEach((slot, si) => {
          const onYmd = p.slotDates[si] === ymd || (p.slotDates[si] == null && p.date === ymd);
          if (!onYmd) return;
          weekSet.add(p.step.week);
          const state = p.slotStates[si];
          const k = slotKey(p.step.index, si);
          const mod = modalityOf(slot);
          const mins = Math.max(1, Math.round(slot.seconds / 60));
          if (state === 'done') {
            if (!donePlanSlots.has(k) && !untaggedEqs.has(mod)) {
              items.push({
                title: shortSlotTitle(slot.name),
                sub: `${modLabel(mod, slot.equipment)} · ${mins}m`,
                modality: mod,
                state: 'done',
              });
            }
          } else if (state === 'skipped') {
            items.push({
              title: shortSlotTitle(slot.name),
              sub: 'Skipped',
              modality: mod,
              state: 'skipped',
            });
          } else if (state === 'pending' && ymd >= today) {
            const isMoved = movedSlotKeys.has(k);
            items.push({
              title: shortSlotTitle(slot.name),
              sub: `${modLabel(mod, slot.equipment)} · ${mins}m`,
              modality: mod,
              state: isMoved ? 'moved' : 'pending',
            });
          }
        });
      }

      for (const x of queue.extras ?? []) {
        const k = extraKey(x.id);
        const mod = modalityOf(x);
        const mins = Math.max(1, Math.round(x.seconds / 60));
        if (x.doneDate === ymd) {
          const hasLocal = dayLifts.some((ls) => ls.planSlot === k || ls.name === x.name)
            || dayCardio.some((cm) => cm.planSlot === k || cm.name === x.name);
          if (!hasLocal) {
            items.push({
              title: shortSlotTitle(x.name),
              sub: `${modLabel(mod, x.equipment)} · ${mins}m`,
              modality: mod,
              state: 'done',
            });
          }
        } else if (x.skippedDate === ymd) {
          items.push({
            title: shortSlotTitle(x.name),
            sub: 'Skipped',
            modality: mod,
            state: 'skipped',
          });
        } else if (!x.doneDate && !x.skippedDate && ((ymd === today && x.date <= today) || (ymd > today && x.date === ymd))) {
          items.push({
            title: shortSlotTitle(x.name),
            sub: `Carry-over · ${mins}m`,
            modality: mod,
            state: 'moved',
          });
        }
      }

      let kind: WidgetDay['kind'] = 'rest';
      if (ymd === today) kind = 'today';
      else if (items.some((i) => i.state === 'pending' || i.state === 'moved')) kind = 'upcoming';
      else if (items.some((i) => i.state === 'done')) kind = 'done';
      else if (items.length > 0 && items.every((i) => i.state === 'skipped')) kind = 'skipped';

      items.sort((a, b) => stripModalityRank(a.modality) - stripModalityRank(b.modality));

      days.push({
        ymd,
        dow: DOW_UPPER[dayOfWeek(ymd)],
        dayNum: String(Number(ymd.slice(8))),
        kind,
        items,
      });
    }

    const sortedWeeks = [...weekSet].sort((a, b) => a - b);
    const wkLabel = sortedWeeks.length === 1
      ? `WK ${sortedWeeks[0]}`
      : sortedWeeks.length > 1
        ? `WK ${sortedWeeks[0]}–${sortedWeeks[sortedWeeks.length - 1]}`
        : '';

    weeks.push({
      sunYmd,
      span: fmtWeekSpan(sunYmd),
      wkLabel,
      days,
    });
  }

  return {
    v: 1,
    generatedYmd: today,
    generatedMs: args.nowMs ?? Date.now(),
    weeks,
  };
}

let timer: ReturnType<typeof setTimeout> | null = null;
let initialized = false;
let pushSeq = 0;

export async function pushWidgetCalendarNow(): Promise<void> {
  if (!isNative()) return;
  const seq = ++pushSeq;
  try {
    const [metas] = await Promise.all([allMeta(), lifts.ready]);
    if (seq !== pushSeq) return;
    const s = getSettings();
    const payload = buildWidgetCalendarPayload({
      today: localDate(),
      plan: activePlan(),
      queue: s.queue,
      restDay: s.restDay,
      liftSessions: lifts.finished(),
      workoutsMeta: metas,
      exOf: lifts.exOrStub,
      unit: liftSettings().unit,
    });
    await updateNativeCalendarWidget(JSON.stringify(payload));
  } catch (e) { console.warn('widget sync failed', e); }
}

function schedulePush(): void {
  if (!isNative()) return;
  if (timer !== null) clearTimeout(timer);
  timer = setTimeout(() => {
    timer = null;
    void pushWidgetCalendarNow();
  }, 220);
}

/** Keeps the native Android 1-week calendar home screen widget synced with local schedule & logs. */
export function initWidgetSync(): void {
  if (initialized || !isNative()) return;
  initialized = true;
  calendar.changed.on(schedulePush);
  settingsChanged.on(schedulePush);
  lifts.changed.on(schedulePush);
  metaSaved.on(schedulePush);
  schedulePush();
}
