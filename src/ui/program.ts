import {
  WEEK_THEMES, extraKey, fmtWeekLabel, fmtWeekTab, isLiftItem, isRuckItem, modalityOf, parseExtraKey, parseSlotKey, parseYmd, projectPlan, slotKey,
  type ProjectedStep, type StripModality,
} from '../domain/plan';
import { addDays, calendar, localDate } from '../intervals/calendar';
import { matchRoutineByTitle } from '../lifts/seed';
import { liftSettings } from '../lifts/settings';
import { lifts } from '../lifts/store';
import { allMeta, metaSaved } from '../store/db';
import { activePlan, getSettings, settingsChanged, updateSettings } from '../store/settings';
import { EQUIPMENT_LABEL } from '../types';
import { revFooter, topbar, wireChips } from './chrome';
import {
  groupDayLogs, localYmdFromMs, renderCompletedCardioSlot, renderCompletedLiftSlot,
  renderPlannedSlot, resolveDayZoom, type ZoomLookup,
} from './dayZoom';
import { ICON, esc } from './dom';
import { actionSheet, confirmSheet, mount, openSheet, toast } from './lifts/kit';
import { startWorkout } from './lifts/train';

const DAYS_FULL = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
const DAYS_SHORT = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

export const restDayLabel = (d: number | null, full = false): string =>
  d == null ? (full ? 'No fixed rest day' : 'None') : (full ? DAYS_FULL[d] : DAYS_SHORT[d]);

export function fmtShortDate(ymd: string, today = localDate()): string {
  if (ymd === today) return 'Today';
  if (ymd === addDays(today, 1)) return 'Tomorrow';
  const { y, m, d } = parseYmd(ymd);
  return new Date(y, m - 1, d).toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' });
}

/** Merges finished lifts and saved cardio/ruck workouts by local YYYY-MM-DD date. */
export async function collectLoggedByDate(): Promise<Map<string, { equipment: StripModality; name: string }[]>> {
  const [metas] = await Promise.all([allMeta(), lifts.ready]);
  return groupDayLogs(lifts.finished(), metas).summaryByDate;
}

function statusPillHtml(p: ProjectedStep, today: string): string {
  if (p.status === 'done') return `<span class="p-badge ok">✓ Done${p.date ? ` · ${esc(fmtShortDate(p.date, today))}` : ''}</span>`;
  if (p.status === 'skipped') return `<span class="p-badge sk">Skipped${p.date ? ` · ${esc(fmtShortDate(p.date, today))}` : ''}</span>`;
  if (p.status === 'removed') return `<span class="p-badge">Removed${p.date ? ` · ${esc(fmtShortDate(p.date, today))}` : ''}</span>`;
  if (p.status === 'early') return `<span class="p-badge ok">✓ Done early${p.date ? ` · ${esc(fmtShortDate(p.date, today))}` : ''}</span>`;
  if (p.status === 'current') return `<span class="p-badge cur">● Current · ${esc(p.date ? fmtShortDate(p.date, today) : 'Today')}</span>`;
  return `<span class="p-badge">~${esc(p.date ? fmtShortDate(p.date, today) : 'TBD')}</span>`;
}

export function currentZoomLookup(): ZoomLookup {
  return {
    exOf: lifts.exOrStub,
    rowOf: (id) => lifts.row(id),
    prevOf: (id) => lifts.previous(id),
    e1rmOf: (id) => lifts.bestE1rm(id),
    routines: lifts.sortedRoutines(),
    prs: lifts.prs(),
    unit: liftSettings().unit,
  };
}

/** Shifts the rolling queue to `stepIndex` after user confirmation. */
export async function shiftScheduleToStep(stepIndex: number): Promise<boolean> {
  const step = activePlan().steps[stepIndex];
  if (!step) return false;
  const ok = await confirmSheet(
    `Shift schedule to ${fmtWeekLabel(step.week)} · Day ${step.day}?`,
    'Makes this day Today and projects future weeks forward from here.',
    'Shift schedule to here',
  );
  if (!ok) return false;
  calendar.setStep(stepIndex);
  toast(`Schedule shifted to ${fmtWeekLabel(step.week)} · Day ${step.day}`);
  return true;
}

/** Safe read-only inspection sheet for any step in the 4-week block, with out-of-order controls. */
export async function openStepSheet(stepIndex: number): Promise<void> {
  const [metas] = await Promise.all([allMeta(), lifts.ready]);
  const s = getSettings();
  const today = localDate();
  const proj = projectPlan(activePlan(), s.queue, today, s.restDay);
  const p = proj[stepIndex];
  if (!p) return;

  const lookup = currentZoomLookup();
  const routines = lookup.routines;
  const finishedLifts = lifts.finished();
  const savedCardio = metas.filter((m) => m.status === 'saved' && (m.equipment !== 'strength' || m.programId === 'ruck'));

  const slotsHtml = p.step.slots.map((slot, si) => {
    const state = p.slotStates[si];
    const slotDate = p.slotDates[si] ?? p.date;
    const key = slotKey(stepIndex, si);
    if (state === 'done') {
      if (isLiftItem(slot)) {
        const ls = finishedLifts.find((x) => x.planSlot === key)
          ?? finishedLifts.find((x) => !x.planSlot && !!slotDate && localYmdFromMs(x.startMs) === slotDate);
        if (ls) return renderCompletedLiftSlot(ls, lookup);
      } else {
        const mod = modalityOf(slot);
        const cm = savedCardio.find((x) => modalityOf(x) === mod && x.planSlot === key)
          ?? savedCardio.find((x) => modalityOf(x) === mod && !x.planSlot && !!slotDate && localYmdFromMs(x.startEpochMs) === slotDate);
        if (cm) return renderCompletedCardioSlot(cm);
      }
    }
    return renderPlannedSlot(slot, state, lookup, undefined, p.step.week);
  }).join('');

  const acts: string[] = [];
  if (p.status === 'current') {
    p.step.slots.forEach((slot, si) => {
      if (p.slotStates[si] !== 'pending') return;
      const r = isLiftItem(slot) ? matchRoutineByTitle(slot.name, routines) : undefined;
      const lbl = isLiftItem(slot) ? (r?.name ?? 'Lifting') : slot.name;
      acts.push(`<button class="btn primary big" type="button" data-sact="cur:${si}">Start ${esc(lbl)}</button>`);
    });
  } else if (p.status === 'upcoming') {
    p.step.slots.forEach((slot, si) => {
      if (p.slotStates[si] !== 'pending') return;
      const r = isLiftItem(slot) ? matchRoutineByTitle(slot.name, routines) : undefined;
      if (isLiftItem(slot)) {
        acts.push(`<button class="btn primary big" type="button" data-sact="early:${si}">Do ${esc(r?.name ?? 'Lifting')} Today</button>`);
      } else if (slot.equipment === 'airbike' || slot.equipment === 'spin' || slot.equipment === 'treadmill' || isRuckItem(slot)) {
        acts.push(`<button class="btn primary big" type="button" data-sact="early:${si}">Do ${esc(slot.name)} Today</button>`);
      } else {
        acts.push(`<button class="btn primary big" type="button" data-sact="ext:${si}">Mark ${esc(slot.name)} Done Today</button>`);
      }
    });
    acts.push('<button class="btn big" type="button" data-sact="move">Shift schedule to here</button>');
  } else {
    acts.push('<button class="btn big" type="button" data-sact="move">Shift schedule to here</button>');
  }
  acts.push('<button class="btn big" type="button" data-sact="close">Close</button>');

  const sh = openSheet(
    `<div class="sh-meta">${statusPillHtml(p, today)}<span class="sh-week">${esc(fmtWeekLabel(p.step.week))} · ${esc(WEEK_THEMES[p.step.week] ?? '')}</span></div>
     <h3 class="sh-title">${esc(p.step.title)}</h3>
     ${slotsHtml}
     <div class="sh-acts">${acts.join('')}</div>`,
    { full: p.step.slots.some((sl) => isLiftItem(sl)) },
  );

  sh.body.addEventListener('click', async (e) => {
    const t = e.target as HTMLElement;
    if (t.closest('a')) { sh.close(); return; }
    const b = t.closest<HTMLElement>('[data-sact]');
    if (!b) return;
    const act = b.dataset.sact!;
    if (act === 'close') { sh.close(); return; }

    if (act.startsWith('cur:')) {
      const si = Number(act.slice(4));
      const slot = p.step.slots[si];
      const pick = slotKey(stepIndex, si);
      const qPick = encodeURIComponent(pick);
      sh.close();
      if (isLiftItem(slot)) {
        const r = matchRoutineByTitle(slot.name, routines);
        await startWorkout({ name: r?.name ?? slot.name, routine: r, planSlot: pick });
      } else if (isRuckItem(slot)) {
        location.hash = `#/strength/hr?pick=${qPick}`;
      } else if (slot.equipment === 'airbike' || slot.equipment === 'spin' || slot.equipment === 'treadmill') {
        location.hash = slot.programId ? `#/${slot.equipment}/p/${slot.programId}?pick=${qPick}` : `#/${slot.equipment}?pick=${qPick}`;
      } else {
        location.hash = `#/${slot.equipment}?pick=${qPick}`;
      }
      return;
    }

    if (act.startsWith('early:')) {
      const si = Number(act.slice(6));
      const slot = p.step.slots[si];
      const pick = slotKey(stepIndex, si);
      const qPick = encodeURIComponent(pick);
      sh.close();
      if (isLiftItem(slot)) {
        const r = matchRoutineByTitle(slot.name, routines);
        await startWorkout({ name: r?.name ?? slot.name, routine: r, planSlot: pick });
      } else if (isRuckItem(slot)) {
        location.hash = `#/strength/hr?pick=${qPick}`;
      } else if (slot.equipment === 'airbike' || slot.equipment === 'spin' || slot.equipment === 'treadmill') {
        location.hash = slot.programId ? `#/${slot.equipment}/p/${slot.programId}?pick=${qPick}` : `#/${slot.equipment}?pick=${qPick}`;
      }
      return;
    }

    if (act.startsWith('ext:')) {
      const si = Number(act.slice(4));
      const slot = p.step.slots[si];
      sh.close();
      const ok = await confirmSheet(
        `Mark “${slot.name}” done today?`,
        'Logs it for today and automatically skips this slot when your rolling schedule catches up.',
        'Mark Done Today',
      );
      if (ok) {
        await calendar.completeFutureSlotExternally(stepIndex, si);
        toast('Marked done early');
      }
      return;
    }

    if (act === 'move') {
      sh.close();
      await shiftScheduleToStep(stepIndex);
    }
  });
}

/** Launches a specific pending workout slot (`step:slot` or `extra:<id>`) directly from Day Zoom. */
export async function launchDayZoomSlot(planSlot: string): Promise<void> {
  await lifts.ready;
  const s = getSettings();
  const today = localDate();
  const routines = lifts.sortedRoutines();

  const exId = parseExtraKey(planSlot);
  if (exId) {
    const x = (s.queue.extras ?? []).find((e) => e.id === exId);
    if (!x) return;
    if (isLiftItem(x)) {
      await startWorkout({ name: x.name, items: x.items, planSlot });
    } else {
      location.hash = isRuckItem(x) ? `#/strength/hr?pick=${encodeURIComponent(planSlot)}` : `#/${x.equipment}?pick=${encodeURIComponent(planSlot)}`;
    }
    return;
  }

  const parsed = parseSlotKey(planSlot);
  if (!parsed) return;
  const proj = projectPlan(activePlan(), s.queue, today, s.restDay);
  const p = proj[parsed.stepIndex];
  const slot = p?.step.slots[parsed.slotIndex];
  if (!p || !slot) return;

  if (isLiftItem(slot)) {
    const r = matchRoutineByTitle(slot.name, routines);
    await startWorkout({ name: r?.name ?? slot.name, routine: r, planSlot });
  } else if (isRuckItem(slot)) {
    location.hash = `#/strength/hr?pick=${encodeURIComponent(planSlot)}`;
  } else if (slot.equipment === 'airbike' || slot.equipment === 'spin' || slot.equipment === 'treadmill') {
    location.hash = slot.programId
      ? `#/${slot.equipment}/p/${slot.programId}?pick=${encodeURIComponent(planSlot)}`
      : `#/${slot.equipment}?pick=${encodeURIComponent(planSlot)}`;
  } else if (p.status === 'current') {
    location.hash = `#/${slot.equipment}?pick=${encodeURIComponent(planSlot)}`;
  } else {
    const ok = await confirmSheet(
      `Mark “${slot.name}” done today?`,
      'Logs it for today and automatically skips this slot when your rolling schedule catches up.',
      'Mark Done Today',
    );
    if (ok) {
      await calendar.completeFutureSlotExternally(parsed.stepIndex, parsed.slotIndex);
      toast('Marked done early');
    }
  }
}

/** Launches any pending workout (regular or carry-over extra) scheduled on `ymd`. */
export async function launchDayZoomWorkout(ymd: string): Promise<void> {
  await lifts.ready;
  const s = getSettings();
  const today = localDate();
  const proj = projectPlan(activePlan(), s.queue, today, s.restDay);
  const res = resolveDayZoom({ ymd, today, proj, extras: s.queue.extras, restDay: s.restDay });
  const routines = lifts.sortedRoutines();

  const options: { label: string; sub: string; run: () => Promise<void> }[] = [
    ...res.pendingExtras.map((x) => ({
      label: x.name,
      sub: `${isRuckItem(x) ? 'Ruck' : EQUIPMENT_LABEL[x.equipment]} · Carry-over · ${Math.round(x.seconds / 60)} min`,
      run: async () => {
        const pick = extraKey(x.id);
        if (isLiftItem(x)) {
          await startWorkout({ name: x.name, items: x.items, planSlot: pick });
        } else {
          location.hash = isRuckItem(x) ? `#/strength/hr?pick=${encodeURIComponent(pick)}` : `#/${x.equipment}?pick=${encodeURIComponent(pick)}`;
        }
      },
    })),
    ...res.pendingSlots.map(({ p, slot, slotIndex }) => ({
      label: isLiftItem(slot)
        ? (matchRoutineByTitle(slot.name, routines)?.name ?? slot.name)
        : slot.name,
      sub: `${isRuckItem(slot) ? 'Ruck' : EQUIPMENT_LABEL[slot.equipment]} · ${Math.round(slot.seconds / 60)} min`,
      run: async () => {
        const pick = slotKey(p.step.index, slotIndex);
        const qPick = encodeURIComponent(pick);
        if (isLiftItem(slot)) {
          const r = matchRoutineByTitle(slot.name, routines);
          await startWorkout({ name: r?.name ?? slot.name, routine: r, planSlot: pick });
        } else if (isRuckItem(slot)) {
          location.hash = `#/strength/hr?pick=${qPick}`;
        } else if (slot.equipment === 'airbike' || slot.equipment === 'spin' || slot.equipment === 'treadmill') {
          location.hash = slot.programId ? `#/${slot.equipment}/p/${slot.programId}?pick=${qPick}` : `#/${slot.equipment}?pick=${qPick}`;
        } else if (p.status === 'current') {
          location.hash = `#/${slot.equipment}?pick=${qPick}`;
        } else {
          const ok = await confirmSheet(
            `Mark “${slot.name}” done today?`,
            'Logs it for today and automatically skips this slot when your rolling schedule catches up.',
            'Mark Done Today',
          );
          if (ok) {
            await calendar.completeFutureSlotExternally(p.step.index, slotIndex);
            toast('Marked done early');
          }
        }
      },
    })),
  ];

  if (!options.length) return;
  let chosen = options[0];
  if (options.length > 1) {
    const k = await actionSheet(
      'Do which workout now?',
      options.map((opt, idx) => ({ key: String(idx), label: opt.label, sub: opt.sub })),
    );
    if (!k) return;
    chosen = options[Number(k)] ?? chosen;
  }
  await chosen.run();
}

/** Multi-week zoomable block overview screen (`#/program`). */
export function programScreen(root: HTMLElement, _args: string[], query: URLSearchParams): () => void {
  const qW = Number(query.get('w'));
  let selectedWeek = qW >= 1 ? qW : 0;

  return mount(() => {
    let dead = false;
    let loadSeq = 0;

    const paint = (): void => {
      if (dead) return;
      const s = getSettings();
      const today = localDate();
      const plan = activePlan();
      const proj = projectPlan(plan, s.queue, today, s.restDay);
      const weeks = [...new Set(plan.steps.map((st) => st.week))].sort((a, b) => a - b);
      const curIdx = Math.min(s.queue.stepIndex, plan.steps.length - 1);
      const activeWeek = plan.steps[curIdx]?.week ?? weeks[0] ?? 1;
      const w = weeks.includes(selectedWeek) ? selectedWeek : activeWeek;
      selectedWeek = w;

      const hasP2 = weeks.some((wk) => wk > 8);
      const inP2 = hasP2 && w > 8;
      const phaseWeeks = hasP2 ? weeks.filter((wk) => (inP2 ? wk > 8 : wk <= 8)) : weeks;
      const phaseProj = hasP2 ? proj.filter((p) => (inP2 ? p.step.week > 8 : p.step.week <= 8)) : proj;
      const doneCount = phaseProj.filter((p) => p.slotStates.some((st) => st === 'done')).length;
      const total = Math.max(1, phaseProj.length);
      const pct = Math.round((doneCount / total) * 100);
      const blockTitle = inP2 ? 'ARMORY HYBRID · PHASE 2' : 'ARMORY HYBRID · PHASE 1';
      const targetLabel = inP2 ? 'Target Apr 18 Tough Ruck' : 'Target Jan 8 10K';

      const phaseSwitchHtml = hasP2
        ? `<div class="p-phase-row" role="tablist" aria-label="Training phase">
            <button class="p-phase-btn${!inP2 ? ' on' : ''}" type="button" role="tab" aria-selected="${!inP2}" data-phase="1">Phase 1 · Disney 10K</button>
            <button class="p-phase-btn${inP2 ? ' on' : ''}" type="button" role="tab" aria-selected="${inP2}" data-phase="2">Phase 2 · Tough Ruck</button>
          </div>`
        : '';

      const weekTabs = phaseWeeks.map((wk) => {
        const wkSteps = proj.filter((p) => p.step.week === wk);
        const allResolved = wkSteps.every((p) => p.slotStates.every((st) => st !== 'pending'));
        const anyDone = wkSteps.some((p) => p.slotStates.some((st) => st === 'done'));
        const hasCur = wkSteps.some((p) => p.status === 'current');
        return `<button class="p-tab${wk === w ? ' on' : ''}${allResolved && anyDone ? ' done' : ''}" type="button" data-w="${wk}">
          ${esc(fmtWeekTab(wk))}${allResolved && anyDone ? ' ✓' : hasCur ? ' ●' : ''}
        </button>`;
      }).join('');

      const weekSteps = proj.filter((p) => p.step.week === w);
      const wkDates = weekSteps.map((p) => p.date).filter((d): d is string => !!d).sort();
      const wkDateSpan = wkDates.length >= 2
        ? `${fmtShortDate(wkDates[0], today)} – ${fmtShortDate(wkDates[wkDates.length - 1], today)}`
        : wkDates[0]
          ? fmtShortDate(wkDates[0], today)
          : '';

      const stepsHtml = weekSteps.map((p) => {
        const cleanTitle = p.step.title.replace(/^(?:P2 )?Wk \d+ · /, '');
        const slots = p.step.slots.map((sl, si) => {
          const mins = Math.round(sl.seconds / 60);
          const st = p.slotStates[si];
          const cls = (st === 'skipped' || st === 'removed') ? ' skipped' : st === 'done' ? ' done' : '';
          const tag = st === 'skipped'
            ? '<small class="sk-tag">(skipped)</small>'
            : st === 'removed'
              ? '<small>(removed)</small>'
              : `<small>${st === 'done' ? '✓' : `${mins}m`}</small>`;
          return `<div class="p-slot${cls}">
            <span class="p-sico ${sl.equipment}">${ICON[sl.equipment]}</span>
            <span class="p-sname">${esc(sl.name)}</span>
            ${tag}
          </div>`;
        }).join('');
        return `<button class="p-step ${p.status}" type="button" data-step="${p.step.index}">
          <div class="p-step-h"><b>${esc(cleanTitle)}</b>${statusPillHtml(p, today)}</div>
          <div class="p-slots">${slots}</div>
        </button>`;
      }).join('');

      const themeText = (WEEK_THEMES[w] ?? '').replace(/^P2 Wk \d+ · /, '');
      root.innerHTML = `${topbar({ back: '#/', title: 'Full Program', cog: true })}
        <main class="page">
          <section class="card p-block">
            <div class="card-h"><span>${blockTitle}</span><span class="hero-links"><a class="prog-link" href="#/review">Review ›</a><span class="hero-sep">·</span><button class="link" data-rest-pick>Rest: ${esc(restDayLabel(s.restDay))} ▾</button></span></div>
            <div class="p-prog-row"><b>${doneCount} / ${total} days</b><span>${pct}% · ${targetLabel}</span></div>
            <div class="p-bar"><u style="width:${pct}%"></u></div>
          </section>
          ${phaseSwitchHtml}
          <div class="p-tabs${phaseWeeks.length > 8 ? ' p-tabs-scroll' : ''}">${weekTabs}</div>
          <div class="p-theme"><b>${esc(fmtWeekLabel(w))}</b>${wkDateSpan ? ` <span class="p-dates">(${esc(wkDateSpan)})</span>` : ''}${themeText ? ` · ${esc(themeText)}` : ''}</div>
          <div class="p-list">${stepsHtml}</div>
          ${revFooter()}
        </main>`;
      const activeTabEl = root.querySelector<HTMLElement>('.p-tabs-scroll .p-tab.on');
      if (activeTabEl && typeof activeTabEl.scrollIntoView === 'function') {
        activeTabEl.scrollIntoView({ inline: 'center', block: 'nearest' });
      }
    };

    const load = async (): Promise<void> => {
      const seq = ++loadSeq;
      await lifts.ready;
      if (dead || seq !== loadSeq) return;
      paint();
    };
    paint();
    void load();

    const click = async (e: Event): Promise<void> => {
      const t = e.target as HTMLElement;
      const pb = t.closest<HTMLElement>('[data-phase]');
      if (pb) {
        const phase = Number(pb.dataset.phase);
        const s = getSettings();
        const plan = activePlan();
        const curW = plan.steps[Math.min(s.queue.stepIndex, plan.steps.length - 1)]?.week ?? 1;
        selectedWeek = phase === 2 ? (curW > 8 ? curW : 9) : (curW <= 8 ? curW : 8);
        paint();
        return;
      }
      const wb = t.closest<HTMLElement>('[data-w]');
      if (wb) { selectedWeek = Number(wb.dataset.w); paint(); return; }
      const sb = t.closest<HTMLElement>('[data-step]');
      if (sb) { await openStepSheet(Number(sb.dataset.step)); return; }
      if (t.closest('[data-rest-pick]')) {
        const cur = getSettings().restDay;
        const opts = [
          ...DAYS_FULL.map((name, idx) => ({
            key: String(idx),
            label: name,
            sub: 'Shown as Rest · Nothing scheduled in projections',
            on: cur === idx,
          })),
          { key: 'none', label: 'No fixed rest day', sub: 'Project 7 training days/week', on: cur == null },
        ];
        const k = await actionSheet('Weekly Rest Day', opts);
        if (!k) return;
        updateSettings({ restDay: k === 'none' ? null : Number(k) });
        void calendar.refresh();
      }
    };
    root.addEventListener('click', click);
    const offChips = wireChips(root);
    const offCal = calendar.changed.on(paint);
    const offSet = settingsChanged.on(paint);
    const offStore = lifts.changed.on(() => void load());
    const offMeta = metaSaved.on(paint);
    return () => {
      dead = true;
      root.removeEventListener('click', click);
      offChips();
      offCal();
      offSet();
      offStore();
      offMeta();
    };
  });
}
