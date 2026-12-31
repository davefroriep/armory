import {
  PHASE1_PLAN, dayOfWeek, extraKey, isLiftItem, isRuckItem, modalityOf, parseYmd, shiftYmd, slotKey,
  type ExtraWorkout, type PlanSlot, type ProjectedStep, type SlotState, type StripModality,
} from '../domain/plan';
import { effectivePlannedDistanceMiles, fmtMiles } from '../domain/programs';
import { ruckTargetLabel } from '../domain/ruckTarget';
import { getSettings } from '../store/settings';
import { sessionStats, type ExOf, type PRHit } from '../lifts/calc';
import { labels } from '../lifts/logic';
import { resolvePrescription } from '../lifts/prescriptions';
import { matchRoutineByTitle } from '../lifts/seed';
import type { Unit } from '../lifts/settings';
import { condenseSets, fmtDuration, fmtVolume, sessionPRs } from '../lifts/summary';
import type { ExRow, ExerciseRx, LiftSession, Routine, SessionEx } from '../lifts/types';
import { EQUIPMENT_LABEL, type WorkoutMeta } from '../types';
import { ICON, esc, hms } from './dom';

const modalityLabel = (mod: StripModality): string => (mod === 'ruck' ? 'Ruck' : EQUIPMENT_LABEL[mod]);

function plannedTreadDistLabel(programId?: string | null): string {
  if (!programId) return '';
  const st = getSettings();
  const mi = effectivePlannedDistanceMiles(programId, st.programTargets, st.programPhaseOverrides);
  return mi > 0 ? fmtMiles(mi, true) : '';
}

export interface TodayCompletedItem {
  equipment: StripModality;
  name: string;
  sub: string;
  compactSub?: string;
}

export interface DayLogs {
  lifts: LiftSession[];
  cardio: WorkoutMeta[];
}

export interface ZoomLookup {
  exOf: ExOf;
  rowOf: (exId: string) => ExRow | undefined;
  prevOf: (exId: string) => SessionEx | null;
  e1rmOf?: (exId: string) => number | null;
  routines: Routine[];
  prs: Map<string, PRHit>;
  unit: Unit;
}

export interface ResolvedDayZoom {
  liftsDone: LiftSession[];
  cardioDone: WorkoutMeta[];
  externalDoneSlots: { p: ProjectedStep; slot: PlanSlot; slotIndex: number }[];
  skippedSlots: { p: ProjectedStep; slot: PlanSlot; slotIndex: number }[];
  pendingSlots: { p: ProjectedStep; slot: PlanSlot; slotIndex: number }[];
  pendingExtras: ExtraWorkout[];
  doneExtras: ExtraWorkout[];
  skippedExtras: ExtraWorkout[];
  associatedStep: ProjectedStep | undefined;
  canShift: boolean;
  afterPlanEnd: boolean;
  week: number;
}

export function localYmdFromMs(ms: number): string {
  const d = new Date(ms);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

/** Groups finished lift sessions and saved cardio/ruck sessions by local YYYY-MM-DD date. */
export function groupDayLogs(
  liftSessions: LiftSession[],
  metas: WorkoutMeta[],
): { byDate: Map<string, DayLogs>; summaryByDate: Map<string, { equipment: StripModality; name: string }[]> } {
  const byDate = new Map<string, DayLogs>();
  const summaryByDate = new Map<string, { equipment: StripModality; name: string }[]>();

  const ensure = (ymd: string): DayLogs => {
    let entry = byDate.get(ymd);
    if (!entry) {
      entry = { lifts: [], cardio: [] };
      byDate.set(ymd, entry);
    }
    return entry;
  };
  const pushSum = (ymd: string, equipment: StripModality, name: string): void => {
    const arr = summaryByDate.get(ymd) ?? [];
    arr.push({ equipment, name });
    summaryByDate.set(ymd, arr);
  };

  for (const s of [...liftSessions].filter((x) => x.status === 'done').sort((a, b) => a.startMs - b.startMs)) {
    const ymd = localYmdFromMs(s.startMs);
    ensure(ymd).lifts.push(s);
    pushSum(ymd, 'strength', s.name);
  }
  for (const m of [...metas].filter((x) => x.status === 'saved' && (x.equipment !== 'strength' || x.programId === 'ruck')).sort((a, b) => a.startEpochMs - b.startEpochMs)) {
    const ymd = localYmdFromMs(m.startEpochMs);
    ensure(ymd).cardio.push(m);
    pushSum(ymd, modalityOf(m), m.name);
  }
  return { byDate, summaryByDate };
}

/** Compact summary rows for Today's hero card when sessions are already completed today. */
export function todayCompletedItems(
  dayLog: DayLogs | undefined,
  lookup: Pick<ZoomLookup, 'exOf' | 'prs' | 'unit'>,
  opts?: { today?: string; proj?: ProjectedStep[]; extras?: ExtraWorkout[] },
): TodayCompletedItem[] {
  const liftsDone = dayLog?.lifts ?? [];
  const cardioDone = dayLog?.cardio ?? [];
  const donePlanSlots = new Set<string>();
  const untaggedEqs = new Set<StripModality>();
  const out: TodayCompletedItem[] = [];
  for (const s of liftsDone) {
    if (s.planSlot) donePlanSlots.add(s.planSlot);
    else untaggedEqs.add('strength');
    const st = sessionStats(s, lookup.exOf);
    const pr = sessionPRs(s, lookup.prs);
    const sub = [
      'Strength',
      fmtDuration(st.durationSec),
      `${st.sets} sets`,
      fmtVolume(st.volumeKg, lookup.unit),
      pr.count ? `★ ${pr.count} PR${pr.count > 1 ? 's' : ''}` : '',
    ].filter(Boolean).join(' · ');
    out.push({ equipment: 'strength', name: s.name, sub });
  }
  for (const m of cardioDone) {
    const mod = modalityOf(m);
    if (m.planSlot) donePlanSlots.add(m.planSlot);
    else untaggedEqs.add(mod);
    const distMi = (mod === 'treadmill' || mod === 'ruck') && m.distanceM ? fmtMiles(m.distanceM / 1609.344) : '';
    const sub = [
      modalityLabel(mod),
      distMi,
      `${Math.max(1, Math.round(m.seconds / 60))} min`,
      m.avgW > 0 ? `${m.avgW} W` : '',
      m.avgHr > 0 ? `${m.avgHr} bpm` : '',
    ].filter(Boolean).join(' · ');
    out.push({ equipment: mod, name: m.name, sub, ...(mod === 'treadmill' && distMi ? { compactSub: distMi } : {}) });
  }
  if (opts?.today) {
    for (const p of opts.proj ?? []) {
      p.step.slots.forEach((slot, si) => {
        const k = slotKey(p.step.index, si);
        const onToday = p.slotDates[si] === opts.today || (p.slotDates[si] == null && p.date === opts.today);
        if (p.slotStates[si] === 'done' && onToday && !donePlanSlots.has(k) && !untaggedEqs.has(modalityOf(slot))) {
          const mod = modalityOf(slot);
          const planDist = mod === 'treadmill' ? plannedTreadDistLabel(slot.programId) : '';
          out.push({
            equipment: slot.equipment,
            name: slot.name,
            sub: [modalityLabel(mod), planDist, `${Math.max(1, Math.round(slot.seconds / 60))} min`].filter(Boolean).join(' · '),
            ...(planDist ? { compactSub: planDist } : {}),
          });
        }
      });
    }
    for (const x of opts.extras ?? []) {
      if (x.doneDate === opts.today) {
        const k = extraKey(x.id);
        const hasLocal = liftsDone.some((ls) => ls.planSlot === k || ls.name === x.name)
          || cardioDone.some((cm) => cm.planSlot === k || cm.name === x.name);
        if (!hasLocal) {
          const mod = modalityOf(x);
          const planDist = mod === 'treadmill' ? plannedTreadDistLabel(x.programId) : '';
          out.push({
            equipment: x.equipment,
            name: x.name,
            sub: [modalityLabel(mod), planDist, `${Math.max(1, Math.round(x.seconds / 60))} min`].filter(Boolean).join(' · '),
            ...(planDist ? { compactSub: planDist } : {}),
          });
        }
      }
    }
  }
  return out;
}

/** Rich completed strength slot showing logged exercises, sets, weights/reps and PRs. */
export function renderCompletedLiftSlot(
  s: LiftSession,
  lookup: Pick<ZoomLookup, 'exOf' | 'prs' | 'unit'>,
): string {
  const st = sessionStats(s, lookup.exOf);
  const pr = sessionPRs(s, lookup.prs);
  const sub = [
    'Strength',
    fmtDuration(st.durationSec),
    `${st.sets} sets`,
    fmtVolume(st.volumeKg, lookup.unit),
    pr.count ? `★ ${pr.count} PR${pr.count > 1 ? 's' : ''}` : '',
  ].filter(Boolean).join(' · ');
  const labs = labels(s.exs);
  const rows = s.exs.map((e, idx) => {
    const ex = lookup.exOf(e.exId);
    const summary = condenseSets(e, ex, lookup.unit);
    const hit = pr.byEx.get(e.uid);
    return `<div class="sh-ex">
      <span class="xlab">${labs[idx]}</span>
      <span class="sh-ex-m"><b>${esc(ex?.name ?? e.exId)}</b><small>${esc(summary || `${e.sets.length} sets`)}</small></span>
      ${hit ? `<em>★ ${hit.n}RM</em>` : ''}
    </div>`;
  }).join('');
  return `<div class="sh-slot done">
    <div class="sh-slot-h">
      <span class="cal-ico strength">${ICON.strength}</span>
      <span><b>${esc(s.name)}</b><small>${esc(sub)}</small></span>
      <span class="p-badge ok">✓ Done</span>
    </div>
    ${rows ? `<div class="sh-exlist">${rows}</div>` : ''}
    ${s.note ? `<p class="sh-text">${esc(s.note)}</p>` : ''}
    <div class="sh-subrow"><a class="link" href="#/strength/workout/${s.id}">Full workout &amp; edit ›</a></div>
  </div>`;
}

/** Rich completed cardio/ruck slot showing duration, average/max power, HR, energy and RPE. */
export function renderCompletedCardioSlot(m: WorkoutMeta): string {
  const mod = modalityOf(m);
  const mins = Math.max(1, Math.round(m.seconds / 60));
  const avgW = Math.round(m.avgW);
  const maxW = Math.round(m.maxW);
  const avgHr = Math.round(m.avgHr);
  const maxHr = Math.round(m.maxHr);
  const kj = Math.round(m.kj);
  const distMi = (mod === 'treadmill' || mod === 'ruck') && m.distanceM ? fmtMiles(m.distanceM / 1609.344) : '';
  const pills = [
    hms(m.seconds),
    distMi,
    avgW > 0 ? `${avgW} W avg${maxW > 0 ? ` · ${maxW} W max` : ''}` : '',
    avgHr > 0 ? `${avgHr} bpm avg${maxHr > 0 ? ` · ${maxHr} max` : ''}` : '',
    kj > 0 ? `${kj} kJ` : '',
    m.rpe != null ? `RPE ${m.rpe}` : '',
  ].filter(Boolean);
  const detailHref = `#/${m.equipment === 'spin' ? 'spin' : m.equipment === 'treadmill' ? 'treadmill' : 'airbike'}/w/${m.id}`;
  return `<div class="sh-slot done">
    <div class="sh-slot-h">
      <span class="cal-ico ${mod}">${ICON[mod]}</span>
      <span><b>${esc(m.name)}</b><small>${modalityLabel(mod)}${distMi ? ` · ${distMi}` : ''} · ${mins} min</small></span>
      <span class="p-badge ok">✓ Done</span>
    </div>
    ${pills.length ? `<div class="dz-stats">${pills.map((x) => `<i>${esc(x)}</i>`).join('')}</div>` : ''}
    ${m.notes ? `<p class="sh-text">${esc(m.notes)}</p>` : ''}
    <div class="sh-subrow"><a class="link" href="${detailHref}">Details &amp; share ›</a></div>
  </div>`;
}

function renderItemList(items: { exId: string; sets: number; ss?: boolean; rx?: ExerciseRx }[], lookup: ZoomLookup, templateId?: string, week?: number): string {
  const labs = labels(items);
  const rows = items.map((it, idx) => {
    const ex = lookup.exOf(it.exId);
    const rx = resolvePrescription(ex, { rx: it.rx, sets: it.sets, week, base1RmKg: lookup.e1rmOf?.(it.exId) ?? null, unit: lookup.unit });
    const prev = lookup.prevOf(it.exId);
    const prevTxt = prev ? condenseSets(prev, ex, lookup.unit) : '';
    return `<div class="sh-ex">
      <span class="xlab">${labs[idx]}</span>
      <span class="sh-ex-m"><b>${esc(ex?.name ?? it.exId)}</b><small>${esc(rx.roadmapLine)}</small>${prevTxt ? `<em class="sh-last">Last: ${esc(prevTxt)}</em>` : ''}</span>
    </div>`;
  }).join('');
  return `<div class="sh-exlist">${rows}</div>${templateId ? `<div class="sh-subrow"><a class="link" href="#/strength/routine/${templateId}">Edit template ›</a></div>` : ''}`;
}

function slotBadgeAndClass(state: SlotState): { badge: string; cls: string } {
  return {
    badge: state === 'done'
      ? '<span class="p-badge ok">✓ Done</span>'
      : state === 'skipped'
        ? '<span class="p-badge sk">(skipped)</span>'
        : state === 'removed'
          ? '<span class="p-badge">(removed)</span>'
          : '',
    cls: state === 'done' ? ' done' : (state === 'skipped' || state === 'removed') ? ' skipped' : '',
  };
}

/** Planned, externally completed, or skipped slot view with matched local routine exercises/sets. */
export function renderPlannedSlot(
  slot: PlanSlot,
  state: SlotState,
  lookup: ZoomLookup,
  planSlot?: string,
  week?: number,
  actionLabel = 'Do this workout',
): string {
  const mins = Math.round(slot.seconds / 60);
  const { badge, cls } = slotBadgeAndClass(state);
  const doBtn = state === 'pending' && planSlot
    ? `<button class="btn primary sh-do-btn" type="button" data-zact="do-slot" data-slot="${esc(planSlot)}">${esc(actionLabel)}</button>`
    : '';
  if (isLiftItem(slot)) {
    const r = matchRoutineByTitle(slot.name, lookup.routines);
    const detail = r ? renderItemList(r.items, lookup, r.id, week) : `<p class="sh-text">${esc(slot.description)}</p>`;
    return `<div class="sh-slot${cls}">
      <div class="sh-slot-h">
        <span class="cal-ico strength">${ICON.strength}</span>
        <span><b>${esc(r?.name ?? slot.name)}</b><small>Strength · ${mins} min</small></span>
        ${badge}
      </div>
      ${detail}
      ${doBtn}
    </div>`;
  }
  const ruck = isRuckItem(slot);
  const mod = modalityOf(slot);
  const planDist = mod === 'treadmill' ? plannedTreadDistLabel(slot.programId) : '';
  const hasCustomRuckDesc = ruck && !!slot.description && !slot.description.startsWith('Weekly ruck.');
  const metaSub = ruck
    ? (hasCustomRuckDesc ? `${mins} min` : esc(ruckTargetLabel()))
    : `${planDist ? `${esc(planDist)} · ` : ''}${mins} min`;
  return `<div class="sh-slot${cls}">
    <div class="sh-slot-h">
      <span class="cal-ico ${mod}">${ICON[mod]}</span>
      <span><b>${esc(slot.name)}</b><small>${modalityLabel(mod)} · ${metaSub}</small></span>
      ${badge}
    </div>
    ${ruck && !hasCustomRuckDesc ? '' : `<p class="sh-text">${esc(slot.description)}</p>`}
    ${doBtn}
  </div>`;
}

function renderExtraSlot(x: ExtraWorkout, state: SlotState, lookup: ZoomLookup, planSlot?: string): string {
  const mins = Math.round(x.seconds / 60);
  const { badge, cls } = slotBadgeAndClass(state);
  const detail = x.items?.length
    ? renderItemList(x.items, lookup)
    : `<p class="sh-text">${esc(x.description)}</p>`;
  const doBtn = state === 'pending' && planSlot
    ? `<button class="btn primary sh-do-btn" type="button" data-zact="do-slot" data-slot="${esc(planSlot)}">Do this workout</button>`
    : '';
  const mod = modalityOf(x);
  const planDist = mod === 'treadmill' ? plannedTreadDistLabel(x.programId) : '';
  return `<div class="sh-slot${cls}">
    <div class="sh-slot-h">
      <span class="cal-ico ${mod}">${ICON[mod]}</span>
      <span><b>${esc(x.name)}</b><small>${modalityLabel(mod)} · Carry-over${planDist ? ` · ${esc(planDist)}` : ''} · ${mins} min</small></span>
      ${badge || '<span class="p-badge cur">Carry-over</span>'}
    </div>
    ${detail}
    ${doBtn}
  </div>`;
}

/** Resolves completed workouts, externally completed slots, skipped slots, extras, and pending slots for a date. */
export function resolveDayZoom(args: {
  ymd: string;
  today: string;
  proj: ProjectedStep[];
  dayLog?: DayLogs;
  extras?: ExtraWorkout[];
  restDay: number | null;
}): ResolvedDayZoom {
  const { ymd, today, proj, dayLog, extras = [] } = args;
  const liftsDone = dayLog?.lifts ?? [];
  const cardioDone = dayLog?.cardio ?? [];
  const donePlanSlots = new Set<string>();
  const untaggedEqs = new Set<StripModality>();
  for (const s of liftsDone) {
    if (s.planSlot) donePlanSlots.add(s.planSlot);
    else untaggedEqs.add('strength');
  }
  for (const m of cardioDone) {
    if (m.planSlot) donePlanSlots.add(m.planSlot);
    else untaggedEqs.add(modalityOf(m));
  }

  const externalDoneSlots: ResolvedDayZoom['externalDoneSlots'] = [];
  const skippedSlots: ResolvedDayZoom['skippedSlots'] = [];
  const pendingSlots: ResolvedDayZoom['pendingSlots'] = [];
  for (const p of proj) {
    p.step.slots.forEach((slot, slotIndex) => {
      const k = slotKey(p.step.index, slotIndex);
      const state = p.slotStates[slotIndex];
      const onYmd = p.slotDates[slotIndex] === ymd || (p.slotDates[slotIndex] == null && p.date === ymd);
      if (state === 'done' && onYmd && !donePlanSlots.has(k) && !untaggedEqs.has(modalityOf(slot))) {
        externalDoneSlots.push({ p, slot, slotIndex });
      } else if (state === 'skipped' && onYmd) {
        skippedSlots.push({ p, slot, slotIndex });
      }
      if (ymd >= today && state === 'pending' && p.slotDates[slotIndex] === ymd) {
        pendingSlots.push({ p, slot, slotIndex });
      }
    });
  }

  const pendingExtras: ExtraWorkout[] = [];
  const doneExtras: ExtraWorkout[] = [];
  const skippedExtras: ExtraWorkout[] = [];
  for (const x of extras) {
    if (x.doneDate === ymd) {
      const k = extraKey(x.id);
      const hasLocal = liftsDone.some((ls) => ls.planSlot === k || ls.name === x.name)
        || cardioDone.some((cm) => cm.planSlot === k || cm.name === x.name);
      if (!hasLocal) doneExtras.push(x);
    } else if (x.skippedDate === ymd) {
      skippedExtras.push(x);
    } else if (!x.doneDate && !x.skippedDate && ymd >= today && (x.date === ymd || (ymd === today && x.date <= today))) {
      pendingExtras.push(x);
    }
  }

  const associatedStep = pendingSlots[0]?.p
    ?? externalDoneSlots[0]?.p
    ?? skippedSlots[0]?.p
    ?? proj.find((p) => p.slotDates.some((d) => d === ymd) || p.date === ymd);
  const canShift = !!associatedStep && (
    associatedStep.status === 'upcoming'
    || (associatedStep.status === 'current' && associatedStep.date != null && associatedStep.date > today)
    || ((associatedStep.status === 'done' || associatedStep.status === 'early' || associatedStep.status === 'skipped' || associatedStep.status === 'removed') && ymd < today)
  );
  const futureDates = proj
    .flatMap((p) => p.slotDates)
    .filter((d): d is string => !!d && d > today);
  const maxFutureDate = futureDates.length ? futureDates.sort()[futureDates.length - 1] : null;
  const afterPlanEnd = ymd > today
    && !pendingSlots.length
    && !pendingExtras.length
    && !externalDoneSlots.length
    && !doneExtras.length
    && !skippedSlots.length
    && !skippedExtras.length
    && maxFutureDate != null
    && ymd > maxFutureDate;

  const curStep = proj.find((p) => p.status === 'current');
  const week = associatedStep?.step.week
    ?? curStep?.step.week
    ?? proj[proj.length - 1]?.step.week
    ?? PHASE1_PLAN.steps[PHASE1_PLAN.steps.length - 1]?.week
    ?? 1;

  return {
    liftsDone,
    cardioDone,
    externalDoneSlots,
    skippedSlots,
    pendingSlots,
    pendingExtras,
    doneExtras,
    skippedExtras,
    associatedStep,
    canShift,
    afterPlanEnd,
    week,
  };
}

function dayStatusPill(ymd: string, today: string, res: ResolvedDayZoom): string {
  const hasDone = res.liftsDone.length > 0 || res.cardioDone.length > 0 || res.externalDoneSlots.length > 0 || res.doneExtras.length > 0;
  if (ymd === today) {
    return res.pendingSlots.length === 0 && res.pendingExtras.length === 0 && hasDone
      ? '<span class="p-badge ok">✓ Today · Done</span>'
      : '<span class="p-badge cur">● Today</span>';
  }
  if (ymd === shiftYmd(today, 1)) return '<span class="p-badge">Tomorrow</span>';
  if (hasDone) return '<span class="p-badge ok">✓ Done</span>';
  if (res.skippedSlots.length > 0 || res.skippedExtras.length > 0) return '<span class="p-badge sk">Skipped</span>';
  if (ymd < today) return '<span class="p-badge">Past</span>';
  return '<span class="p-badge">Projected</span>';
}

/** Inline always-open day-zoom card shown below the Today bar on Home. */
export function renderDayZoomCard(args: {
  ymd: string;
  today: string;
  proj: ProjectedStep[];
  dayLog?: DayLogs;
  extras?: ExtraWorkout[];
  restDay: number | null;
  anim?: '' | 'from-right' | 'from-left' | 'fade-in';
  lookup: ZoomLookup;
}): string {
  const { ymd, today, proj, dayLog, extras = [], restDay, anim = '', lookup } = args;
  const res = resolveDayZoom({ ymd, today, proj, dayLog, extras, restDay });
  const { y, m, d } = parseYmd(ymd);
  const fullDate = new Date(y, m - 1, d).toLocaleDateString([], { weekday: 'long', month: 'short', day: 'numeric' });
  const isRestPref = restDay != null && dayOfWeek(ymd) === restDay;

  const pendingList = [
    ...res.pendingExtras.map((x) => ({ kind: 'extra' as const, x, key: extraKey(x.id), week: res.week, actionLabel: 'Do this workout' })),
    ...res.pendingSlots.map(({ p, slot, slotIndex }) => ({
      kind: 'plan' as const,
      slot,
      key: slotKey(p.step.index, slotIndex),
      week: p.step.week,
      actionLabel: 'Do this workout',
    })),
  ];
  const singlePending = pendingList.length === 1 ? pendingList[0] : null;
  const singlePendingKey = singlePending?.key ?? null;

  const slotCards = [
    ...res.liftsDone.map((s) => renderCompletedLiftSlot(s, lookup)),
    ...res.cardioDone.map((cm) => renderCompletedCardioSlot(cm)),
    ...res.doneExtras.map((x) => renderExtraSlot(x, 'done', lookup)),
    ...res.externalDoneSlots.map(({ p, slot }) => renderPlannedSlot(slot, 'done', lookup, undefined, p.step.week)),
    ...res.skippedExtras.map((x) => renderExtraSlot(x, 'skipped', lookup)),
    ...res.skippedSlots.map(({ p, slot }) => renderPlannedSlot(slot, 'skipped', lookup, undefined, p.step.week)),
    ...pendingList.map((item) => item.kind === 'extra'
      ? renderExtraSlot(item.x, 'pending', lookup, singlePendingKey ? undefined : item.key)
      : renderPlannedSlot(item.slot, 'pending', lookup, singlePendingKey ? undefined : item.key, item.week, item.actionLabel)),
  ];

  const body = slotCards.length
    ? slotCards.join('')
    : res.afterPlanEnd
      ? `<div class="sh-rest">
          <b>End of Training Block</b>
          <small>All scheduled weeks finish before this date.</small>
        </div>`
      : `<div class="sh-rest">
          <b>${ymd < today ? 'Rest · Nothing logged' : 'Rest · Nothing scheduled'}</b>
          <small>${isRestPref ? 'Configured weekly rest day — skipped in future projections.' : ymd < today ? 'No workouts saved on this date.' : 'Open training day — tap or swipe to pull a future day ahead.'}</small>
        </div>`;

  const topRowActs: string[] = [];
  if (singlePending) {
    topRowActs.push(`<button class="btn primary dz-btn" type="button" data-zact="do-slot" data-slot="${esc(singlePending.key)}">${esc(singlePending.actionLabel)}</button>`);
  }
  if (res.canShift && res.associatedStep) {
    const shiftCls = singlePending ? 'btn dz-btn' : 'btn primary dz-btn';
    topRowActs.push(`<button class="${shiftCls}" type="button" data-zact="shift" data-step-idx="${res.associatedStep.step.index}">Shift schedule to here</button>`);
  }
  const actsHtml = `${topRowActs.length ? `<div class="dz-row">${topRowActs.join('')}</div>` : ''}<a class="btn dz-btn dz-full" href="#/program?w=${res.week}">View Full Program</a>`;

  const overloadBar = pendingList.length >= 3
    ? (() => {
        const totMin = pendingList.reduce((acc, item) => {
          const sec = item.kind === 'extra' ? item.x.seconds : item.slot.seconds;
          return acc + (sec > 0 ? Math.max(1, Math.round(sec / 60)) : 30);
        }, 0);
        const h = Math.floor(totMin / 60);
        const mRem = totMin % 60;
        const est = h > 0 ? (mRem > 0 ? `${h}h ${mRem}m` : `${h}h`) : `${mRem}m`;
        return `<div class="dz-overload">⚡ ${pendingList.length} sessions scheduled · ~${est} total</div>`;
      })()
    : '';

  return `<section class="card day-zoom${anim ? ` ${anim}` : ''}" id="dayZoom" data-zoom-ymd="${ymd}">
    <div class="dz-top">
      <div class="dz-top-l">
        ${dayStatusPill(ymd, today, res)}
        ${res.associatedStep ? `<span class="sh-week">Wk ${res.associatedStep.step.week} · Day ${res.associatedStep.step.day}</span>` : ''}
        ${ymd !== today ? '<button class="link dz-today-jump" type="button" data-back-today>Today ↩</button>' : ''}
      </div>
      <div class="dz-navs">
        <button class="dz-nav" type="button" data-znav="-1" aria-label="Previous day">‹</button>
        <button class="dz-nav" type="button" data-znav="1" aria-label="Next day">›</button>
      </div>
    </div>
    <div class="dz-head">
      <h3 class="sh-title">${esc(fullDate)}</h3>
      ${res.associatedStep ? `<small class="dz-sub">${esc(res.associatedStep.step.title)}</small>` : ''}
    </div>
    ${overloadBar}
    ${body}
    <div class="dz-acts">${actsHtml}</div>
  </section>`;
}
