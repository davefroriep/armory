import { $, ICON, esc, hms } from './dom';
import { chipView, linkStatus, type ChipKind } from '../ble/sources';
import { bikeFrame, hrBeat, hrFresh, live } from '../ble/telemetry';
import { fmtWeekSpan, isRuckItem, modalityOf, nextEquipmentSlot, parseExtraKey, parseYmd, projectPlan, sortStripModalities, type StripModality, type WeekDayCell } from '../domain/plan';
import { effectivePlannedDistanceMiles, fmtMiles, programById } from '../domain/programs';
import { addDays, calendar, localDate, type TodayItem } from '../intervals/calendar';
import { active } from '../lifts/active';
import { gymCam } from '../lifts/gymCam';
import { shareJobs } from '../lifts/shareJobs';
import { isSessionPaused, isSessionStarted } from '../lifts/logic';
import { matchRoutineByTitle } from '../lifts/seed';
import { lifts } from '../lifts/store';
import { REV, REV_STAMP } from '../rev';
import { inferRoomModality, isGymActive, isRoomAvailable, roomStore } from '../room/api';
import { activePlan, getSettings } from '../store/settings';
import { EQUIPMENT_LABEL, type Equipment } from '../types';
import { wallboard } from '../wallboard/sync';
import type { TodayCompletedItem } from './dayZoom';
import { openBikeSheet } from './bikeSheet';
import { openHrSheet } from './hrSheet';
import { openRoomSheet } from './roomSheet';
import { openProgramTargetsSheet } from './targetSheet';
import { actionSheet, toast } from './lifts/kit';

export interface BarOpts {
  title?: string;
  back?: string;
  bike?: boolean;
  room?: boolean;
  cog?: boolean;
  more?: boolean;
  share?: boolean;
}

export function topbar(o: BarOpts): string {
  return `<header class="bar">
    ${o.back ? `<a class="icon-btn" href="${o.back}" aria-label="Back">${ICON.back}</a>` : '<span class="brandmark">ARMORY<b>FIT</b></span>'}
    ${o.back && o.title ? `<h1>${esc(o.title)}</h1>` : '<span class="grow"></span>'}
    <div class="chips">
      ${o.room === false ? '' : '<button class="chip chip-room" type="button" data-room-chip hidden aria-label="Room controls">Room</button>'}
      ${o.bike ? '<button class="chip" data-chip="bike"></button>' : ''}
      <button class="chip" data-chip="hr"></button>
      ${o.share ? `<button class="icon-btn" type="button" data-act="share" aria-label="Share workout card">${ICON.share}</button>` : ''}
      ${o.more ? '<button class="icon-btn bar-more" type="button" id="barMore" aria-label="Targets and setpoints">⋯</button>' : ''}
      ${o.cog ? `<a class="icon-btn" href="#/settings" aria-label="Settings">${ICON.gear}</a>` : ''}
    </div>
  </header>`;
}

const mountedResumeHosts = new WeakSet<HTMLElement>();
const mountedShareHosts = new WeakSet<HTMLElement>();

/** Pins a sticky "Resume ›" strip directly below `.bar` across screens whenever a lift session has started. */
export function mountTopResume(root: HTMLElement): () => void {
  if (mountedResumeHosts.has(root)) return () => {};
  mountedResumeHosts.add(root);

  let dead = false;
  let strip: HTMLAnchorElement | null = null;
  let observedBar: HTMLElement | null = null;
  const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(() => sync()) : null;

  const sync = (): void => {
    if (dead) return;
    const act = lifts.active;
    const running = act && isSessionStarted(act) ? act : undefined;
    if (!running) {
      strip?.remove();
      return;
    }
    if (!strip) {
      strip = document.createElement('a');
      strip.className = 'top-resume';
      strip.href = '#/strength/session';
      strip.innerHTML = '<i class="rec-dot"></i><b></b><span></span><em>Resume Workout ›</em>';
    }
    const nameEl = strip.children[1] as HTMLElement;
    const clockEl = strip.children[2] as HTMLElement;
    const dotEl = strip.children[0] as HTMLElement;
    const paused = isSessionPaused(running);
    dotEl.classList.toggle('paused', paused);
    if (nameEl.textContent !== running.name) nameEl.textContent = running.name;
    const elapsed = paused ? `${hms(active.elapsedSec())} · paused` : hms(active.elapsedSec());
    if (clockEl.textContent !== elapsed) clockEl.textContent = elapsed;

    const bar = root.querySelector<HTMLElement>('header.bar');
    if (ro && bar && bar !== observedBar) {
      if (observedBar) ro.unobserve(observedBar);
      ro.observe(bar);
      observedBar = bar;
    }
    if (bar) {
      const h = Math.round(bar.getBoundingClientRect().height);
      if (h > 0 && strip.style.top !== `${h}px`) strip.style.top = `${h}px`;
      if (bar.nextElementSibling !== strip) bar.after(strip);
    } else if (strip.parentElement !== root) {
      root.prepend(strip);
    }
  };

  const offTick = active.tick.on(sync);
  const offLifts = lifts.changed.on(sync);
  const obs = new MutationObserver(sync);
  obs.observe(root, { childList: true });
  sync();

  const wantShare = mountedShareHosts.has(root);
  const offShare = wantShare ? null : mountTopSharePill(root);

  return () => {
    dead = true;
    mountedResumeHosts.delete(root);
    offTick();
    offLifts();
    obs.disconnect();
    ro?.disconnect();
    strip?.remove();
    offShare?.();
  };
}

/** Pins a sticky Share build / Share Ready pill below `.bar` / `.top-resume` across every screen. */
export function mountTopSharePill(root: HTMLElement): () => void {
  if (mountedShareHosts.has(root)) return () => {};
  mountedShareHosts.add(root);

  let dead = false;
  let pill: HTMLDivElement | null = null;
  let lastClickPhase = '';
  let observedBar: HTMLElement | null = null;
  let observedResume: HTMLElement | null = null;
  const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(() => sync()) : null;

  const onPillClick = (e: Event): void => {
    const t = e.target as HTMLElement;
    if (t.closest('[data-share-dismiss]')) {
      e.preventDefault();
      e.stopPropagation();
      shareJobs.dismiss();
      return;
    }
    if (t.closest('[data-share-retry]')) {
      e.preventDefault();
      e.stopPropagation();
      void shareJobs.retry();
      return;
    }
    if (lastClickPhase === 'done') {
      e.preventDefault();
      shareJobs.openReadySheet();
    } else if (lastClickPhase === 'error') {
      e.preventDefault();
      void shareJobs.retry();
    }
  };

  const sync = (): void => {
    if (dead) return;
    const st = shareJobs.state;
    if (st.phase === 'idle' || (st.phase === 'done' && st.autoOpened)) {
      pill?.remove();
      lastClickPhase = '';
      return;
    }
    if (!pill) {
      pill = document.createElement('div');
      pill.className = 'top-share';
      pill.setAttribute('role', 'status');
      pill.addEventListener('click', onPillClick);
    }

    lastClickPhase = st.phase;
    const isReady = st.phase === 'done';
    const isError = st.phase === 'error';
    const isRunning = st.phase === 'running';
    pill.className = [
      'top-share',
      isRunning ? 'running' : isReady ? 'ready' : 'error',
      isReady && !st.autoOpened ? 'unseen' : '',
    ]
      .filter(Boolean)
      .join(' ');

    const pct = Math.max(0, Math.min(100, Math.round(st.pct || 0)));
    if (isRunning) {
      pill.innerHTML = `<span class="top-share-row">
          <span class="spinner" aria-hidden="true"></span>
          <span class="top-share-txt">
            <b>Building Share · ${pct}%</b>
            <small>${esc(st.stage || 'Encoding highlights…')}</small>
          </span>
          <button class="top-share-x" type="button" data-share-dismiss aria-label="Hide share progress">✕</button>
        </span>
        <span class="top-share-bar"><i style="width:${pct}%"></i></span>`;
    } else if (isReady) {
      pill.innerHTML = `<span class="top-share-row">
          <span class="top-share-chk" aria-hidden="true">✓</span>
          <span class="top-share-txt">
            <b>Share Ready · ${esc(st.title || 'Highlights')}</b>
            <small>${st.result ? `${st.result.clipCount} clip${st.result.clipCount === 1 ? '' : 's'} · ${st.result.totalMb.toFixed(1)} MB` : 'Tap to send'}</small>
          </span>
          <button class="top-share-act" type="button">Send ›</button>
          <button class="top-share-x" type="button" data-share-dismiss aria-label="Dismiss share ready">✕</button>
        </span>`;
    } else if (isError) {
      pill.innerHTML = `<span class="top-share-row">
          <span class="top-share-warn" aria-hidden="true">!</span>
          <span class="top-share-txt">
            <b>Share failed</b>
            <small>${esc(st.error || 'Could not build share link')}</small>
          </span>
          <button class="top-share-act retry" type="button" data-share-retry>Retry</button>
          <button class="top-share-x" type="button" data-share-dismiss aria-label="Dismiss error">✕</button>
        </span>`;
    }

    const bar = root.querySelector<HTMLElement>('header.bar');
    const resume = root.querySelector<HTMLElement>('.top-resume');
    if (ro) {
      if (bar !== observedBar) {
        if (observedBar) ro.unobserve(observedBar);
        if (bar) ro.observe(bar);
        observedBar = bar;
      }
      if (resume !== observedResume) {
        if (observedResume) ro.unobserve(observedResume);
        if (resume) ro.observe(resume);
        observedResume = resume;
      }
    }
    const barH = bar ? Math.round(bar.getBoundingClientRect().height) : 0;
    const resH = resume ? Math.round(resume.getBoundingClientRect().height) : 0;
    const topPx = barH + resH;
    const nextTop = topPx > 0 ? `${topPx}px` : '0px';
    if (pill.style.top !== nextTop) pill.style.top = nextTop;

    if (resume) {
      if (resume.nextElementSibling !== pill) resume.after(pill);
    } else if (bar) {
      if (bar.nextElementSibling !== pill) bar.after(pill);
    } else if (pill.parentElement !== root) {
      root.prepend(pill);
    }
  };

  const offShare = shareJobs.changed.on(sync);
  const offLifts = lifts.changed.on(sync);
  const obs = new MutationObserver(sync);
  obs.observe(root, { childList: true });
  sync();

  return () => {
    dead = true;
    mountedShareHosts.delete(root);
    offShare();
    offLifts();
    obs.disconnect();
    ro?.disconnect();
    pill?.removeEventListener('click', onPillClick);
    pill?.remove();
  };
}

/** Keeps the chips live and tappable. Returns a cleanup. */
export function wireChips(root: HTMLElement, opts?: { resume?: boolean }): () => void {
  const paint = () => {
    root.querySelectorAll<HTMLElement>('[data-chip]').forEach((el) => {
      const v = chipView(el.dataset.chip as ChipKind);
      el.className = `chip ${v.cls}`;
      el.textContent = v.text;
    });
    const mod = inferRoomModality();
    const avail = isRoomAvailable(mod);
    const a = roomStore.state?.audio;
    const avrOn = Boolean(a?.ok && a.power === 'ON');
    const roomOn = avrOn || isGymActive(roomStore.state);
    const volStr = avrOn && a?.volumeAbs != null ? String(Math.round(Number(a.volumeAbs))) : '';
    root.querySelectorAll<HTMLElement>('[data-room-chip]').forEach((el) => {
      el.hidden = !avail;
      el.classList.toggle('on', roomOn);
      el.textContent = volStr ? `Room · ${volStr}` : 'Room';
    });
  };
  const click = (e: Event) => {
    const target = e.target as HTMLElement;
    if (target.closest('[data-room-chip]')) {
      openRoomSheet({ modality: inferRoomModality() });
      return;
    }
    const el = target.closest<HTMLElement>('[data-chip]');
    if (!el) return;
    const kind = el.dataset.chip as ChipKind;
    if (kind === 'hr') openHrSheet();
    else openBikeSheet();
  };
  root.addEventListener('click', click);
  const off = linkStatus.on(paint);
  const offHr = hrBeat.on(paint);
  const offCam = gymCam.changed.on(paint);
  const offWb = wallboard.changed.on(paint);
  const offRoom = roomStore.changed.on(paint);
  const offMonitor = roomStore.acquireMonitor();
  const t = setInterval(paint, 1000);
  // Live RPM on the bike chip: repaint on bike frames, at most ~4x a second.
  let lastPaint = 0;
  const offBike = bikeFrame.on(() => {
    const n = performance.now();
    if (n - lastPaint < 250) return;
    lastPaint = n;
    paint();
  });
  // screens re-render their header on every repaint; repaint the chips right away
  const obs = new MutationObserver(paint);
  obs.observe(root, { childList: true });
  paint();
  const wantResume = opts?.resume ?? !root.classList.contains('hud');
  const offResume = wantResume ? mountTopResume(root) : null;
  const offShare = mountTopSharePill(root);
  return () => {
    root.removeEventListener('click', click);
    off();
    offHr();
    offCam();
    offWb();
    offRoom();
    offMonitor();
    offBike();
    obs.disconnect();
    clearInterval(t);
    offResume?.();
    offShare();
  };
}

export const hrLive = () => (hrFresh() ? live.hr : 0);

const href = (it: TodayItem): string => {
  const pick = `?pick=${encodeURIComponent(it.planSlot)}`;
  if (isRuckItem(it)) return `#/strength/hr${pick}`;
  if (it.equipment === 'strength') return `#/strength${pick}&start=1`;
  if (it.equipment === 'airbike' || it.equipment === 'spin' || it.equipment === 'treadmill') {
    return it.programId ? `#/${it.equipment}/p/${it.programId}${pick}` : `#/${it.equipment}${pick}`;
  }
  return `#/${it.equipment}${pick}`;
};

const DOW = ['SUN', 'MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT'];

function fmtPlanDate(ymd: string): string {
  const today = localDate();
  if (ymd === today) return 'Today';
  if (ymd === addDays(today, 1)) return 'Tomorrow';
  const { y, m, d } = parseYmd(ymd);
  return new Date(y, m - 1, d).toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' });
}

function calItemRow(it: TodayItem, actionMode: 'link' | 'strength' = 'link', compact = false): string {
  const eq = modalityOf(it);
  const r = eq === 'strength' && !it.items ? matchRoutineByTitle(it.slot.name, lifts.sortedRoutines()) : undefined;
  const title = compact ? (r ? r.name : it.slot.name) : it.slot.name;
  const st = eq === 'treadmill' ? getSettings() : null;
  const treadDistMi = eq === 'treadmill'
    ? effectivePlannedDistanceMiles(it.programId, st?.programTargets, st?.programPhaseOverrides)
    : 0;
  let sub = '';
  if (!compact) {
    const mins = it.slot.seconds ? Math.round(it.slot.seconds / 60) : 0;
    const subParts = [
      eq === 'strength'
        ? `Strength${it.items ? ` · ${it.items.length} exercises` : r ? ` · ${r.name}` : ''}`
        : (eq === 'ruck' ? 'Ruck' : EQUIPMENT_LABEL[eq]) + ((eq === 'airbike' || eq === 'spin' || eq === 'treadmill') && !it.programId ? ' · pick a program' : ''),
      treadDistMi > 0 ? fmtMiles(treadDistMi, true) : '',
      mins ? `${mins} min` : '',
      it.carried ? 'carry-over' : '',
    ].filter(Boolean);
    sub = `<small>${esc(subParts.join(' · '))}</small>`;
  } else if (treadDistMi > 0) {
    sub = `<small class="cal-dist">${esc(fmtMiles(treadDistMi, true))}</small>`;
  }
  const inner = `<span class="cal-ico ${compact ? 'sm ' : ''}${eq}">${ICON[eq]}</span>
    <span class="cal-txt"><b>${esc(title)}</b>${sub}</span>`;
  const menu = `<button class="cal-more" type="button" data-cal-menu="${esc(it.planSlot)}" aria-label="Workout options">⋯</button>`;
  if (actionMode === 'strength') {
    return `<div class="cal-item" data-plan-card="${esc(it.planSlot)}"><div class="cal-link">${inner}</div><button class="btn sm primary" data-plan="${esc(it.planSlot)}">Start</button>${menu}</div>`;
  }
  return `<div class="cal-item${compact ? ' cal-compact' : ''}"><a class="cal-link" href="${href(it)}">${inner}<span class="btn sm primary">Start</span></a>${menu}</div>`;
}

/** Locked Sunday–Saturday swipable week strip header on Home. */
export function weekStripCard(cells: WeekDayCell[], selectedYmd?: string | null, today = localDate(), anim = ''): string {
  const cols = cells.map((c) => {
    const dayNum = Number(c.ymd.slice(8));
    const sel = selectedYmd === c.ymd;
    const icos = sortStripModalities(c.equipments);
    const chk = c.kind === 'done' ? '<em class="wk-chk" aria-hidden="true">✓</em>' : '';
    let mid = '';
    if (c.kind === 'rest') {
      mid = '<span class="wk-lanes wk-lanes-rest"><span class="wk-rest">REST</span></span>';
    } else {
      const hasStrength = icos.includes('strength');
      const endurance = icos.filter((eq) => eq !== 'strength');
      const l1 = hasStrength
        ? `<span class="wk-lane wk-l1"><i class="wk-ico strength">${ICON.strength}</i></span>`
        : '<span class="wk-lane wk-l1 wk-lane-empty" aria-hidden="true"></span>';
      let l2 = '<span class="wk-lane wk-l2 wk-lane-empty" aria-hidden="true"></span>';
      if (endurance.length === 1) {
        const eq = endurance[0];
        l2 = `<span class="wk-lane wk-l2"><i class="wk-ico ${eq}">${ICON[eq]}</i></span>`;
      } else if (endurance.length === 2) {
        l2 = `<span class="wk-lane wk-l2 pair">${endurance.map((eq) => `<i class="wk-ico ${eq}">${ICON[eq]}</i>`).join('')}</span>`;
      } else if (endurance.length === 3) {
        l2 = `<span class="wk-lane wk-l2 trio">${endurance.map((eq) => `<i class="wk-ico ${eq}">${ICON[eq]}</i>`).join('')}</span>`;
      } else if (endurance.length >= 4) {
        const shown = endurance.slice(0, 2);
        const more = `<i class="wk-ico wk-more">+${endurance.length - 2}</i>`;
        l2 = `<span class="wk-lane wk-l2 trio">${shown.map((eq) => `<i class="wk-ico ${eq}">${ICON[eq]}</i>`).join('')}${more}</span>`;
      }
      mid = `<span class="wk-lanes">${l1}${l2}</span>`;
    }
    return `<button class="wk-d ${c.kind}${c.isToday ? ' today' : ''}${sel ? ' sel' : ''}" type="button" data-wk-ymd="${c.ymd}" aria-pressed="${sel}" aria-label="${DOW[c.dow]} ${dayNum}">
      <span class="wk-dow">${DOW[c.dow]}</span>
      <span class="wk-num">${dayNum}${chk}</span>
      ${mid}
    </button>`;
  }).join('');
  const spanTxt = cells.length ? fmtWeekSpan(cells[0].ymd) : '';
  const offToday = selectedYmd != null && selectedYmd !== today;
  return `<section class="cal-dock" id="calDock" aria-label="Calendar strip">
    <div class="wk-bar-h">
      <button class="wk-span" type="button" data-open-month aria-label="Open month calendar">${esc(spanTxt)} <i aria-hidden="true">▾</i></button>
      <div class="wk-bar-r">
        ${offToday ? '<button class="wk-today-btn" type="button" data-back-today>Today ↩</button>' : ''}
        <button class="wk-arr" type="button" data-wk-shift="-7" aria-label="Previous week">‹</button>
        <button class="wk-arr" type="button" data-wk-shift="7" aria-label="Next week">›</button>
      </div>
    </div>
    <div class="wk-strip${anim ? ` ${anim}` : ''}" id="wkStrip">${cols}</div>
  </section>`;
}

/** Compact 5-icon machine dock pinned along the bottom of Home. */
export function machineDock(scheduled: Set<StripModality>): string {
  const SHORT: Record<StripModality, string> = { strength: 'Strength', treadmill: 'Run', spin: 'Spin', airbike: 'AirBike', ruck: 'Ruck' };
  const btns = (['spin', 'strength', 'treadmill', 'ruck', 'airbike'] as StripModality[]).map((eq) =>
    `<a class="hd-btn ${eq}${scheduled.has(eq) ? ' has-today' : ''}" href="#/${eq === 'ruck' ? 'strength/hr' : eq}" aria-label="${SHORT[eq]}">
      <span class="hd-ico">${ICON[eq]}</span>
    </a>`,
  ).join('');
  return `<nav class="home-dock" aria-label="Equipment">${btns}</nav>`;
}

/** Local-first TODAY bar pinned above the scrollable Day Zoom card. */
export function programHeroCard(items: TodayItem[], completedToday: TodayCompletedItem[] = []): string {
  const s = getSettings();
  const plan = activePlan();
  const cur = calendar.currentStep();
  const up = calendar.upcomingStep();
  const wk = cur?.week ?? plan.steps[Math.min(s.queue.stepIndex, plan.steps.length - 1)]?.week ?? 1;
  const stepNum = Math.min(s.queue.stepIndex + 1, plan.steps.length);
  const completedRows = completedToday.map((c) => `<button class="cal-item cal-compact cal-done-btn" type="button" data-today-zoom>
    <span class="cal-link">
      <span class="cal-ico sm done ${c.equipment}">${ICON[c.equipment]}</span>
      <span class="cal-txt"><b>${esc(c.name)}</b>${c.compactSub ? `<small class="cal-dist">${esc(c.compactSub)}</small>` : ''}</span>
    </span>
    <span class="p-badge ok">✓ Done</span>
  </button>`).join('');

  let body = '';
  let foot = '';
  if (items.length > 0 || completedToday.length > 0) {
    body = completedRows + items.map((it) => calItemRow(it, 'link', true)).join('');
    if (items.length === 0 && up) {
      foot = `<div class="cal-foot"><span class="cal-sub">Next: ${esc(up.title)} (${esc(fmtPlanDate(up.date))})</span><button class="link" data-cal-pull>Pull to Today</button></div>`;
    }
  } else if (up) {
    const isRestToday = s.restDay != null && new Date().getDay() === s.restDay;
    const prefix = isRestToday ? 'Rest day' : 'Today clear';
    body = `<button class="cal-empty cal-done-empty" type="button" data-today-zoom><b>${prefix}</b> · Next: ${esc(up.title)}</button>`;
    foot = `<div class="cal-foot"><span class="cal-sub">${esc(fmtPlanDate(up.date))}</span><button class="link" data-cal-pull>Pull to Today</button></div>`;
  } else {
    body = `<div class="cal-empty"><b>Rest · Nothing scheduled</b></div>`;
  }
  return `<section class="card cal prog-hero">
    <div class="card-h"><button class="today-snap" type="button" data-snap-today aria-label="Jump calendar to today"><b class="today-pill">TODAY</b> · WK ${wk} · ${stepNum}/${plan.steps.length}</button><span class="hero-links"><a class="prog-link" href="#/review">Review</a><span class="hero-sep">·</span><a class="prog-link" href="#/program?w=${wk}">Program ›</a></span></div>
    ${body}${foot}
  </section>`;
}

/** Equipment-scoped program card for Strength / AirBike / Spin / Treadmill bays. */
export function equipmentProgramCard(eq: Equipment, items: TodayItem[], actionMode: 'link' | 'strength' = 'link'): string {
  const s = getSettings();
  const today = localDate();
  const proj = projectPlan(activePlan(), s.queue, today, s.restDay);
  const nextSlot = nextEquipmentSlot(proj, eq);
  const wk = calendar.currentStep()?.week ?? nextSlot?.p.step.week ?? 1;

  let body = '';
  if (items.length > 0) {
    body = items.map((it) => calItemRow(it, actionMode)).join('');
  } else if (nextSlot) {
    const clean = nextSlot.p.step.title.replace(/^Wk \d+ · /, '');
    body = `<div class="cal-next">
      <span><b>Nothing scheduled today</b><small>Next: Wk ${nextSlot.p.step.week} · ${esc(clean)} (~${esc(fmtPlanDate(nextSlot.p.date ?? today))})</small></span>
      <button class="btn sm" type="button" data-step-peek="${nextSlot.p.step.index}">Preview</button>
    </div>`;
  } else {
    body = `<div class="cal-empty">Nothing scheduled</div>`;
  }
  return `<section class="card cal">
    <div class="card-h"><span>${eq.toUpperCase()} · PROGRAM</span><a class="prog-link" href="#/program?w=${wk}">Wk ${wk} · Full Program ›</a></div>
    ${body}
  </section>`;
}

/** "Today" planner card from the local rolling schedule. */
export function calendarCard(items: TodayItem[], showUnmatched: boolean): string {
  if (!showUnmatched && items.length === 0) {
    return `<section class="card cal"><div class="card-h"><span>TODAY · PROGRAM</span></div><div class="cal-empty">Nothing scheduled today</div></section>`;
  }
  const cur = calendar.currentStep();
  const up = calendar.upcomingStep();
  const pill = cur && showUnmatched ? `<span class="cal-pill">STEP ${cur.index + 1}/${activePlan().steps.length}</span>` : '';
  let body = '';
  let foot = '';
  if (items.length === 0) {
    if (showUnmatched && up) {
      body = `<div class="cal-empty"><b>✓ Today complete</b> · Up next: ${esc(up.title)}</div>`;
      foot = `<div class="cal-foot"><span class="cal-sub">Scheduled ${esc(fmtPlanDate(up.date))}</span><button class="link" data-cal-pull>Pull to Today</button></div>`;
    } else {
      body = `<div class="cal-empty">Nothing planned for today</div>`;
    }
  } else {
    body = items.map((it) => calItemRow(it, 'link')).join('');
  }
  return `<section class="card cal"><div class="card-h"><span>TODAY · PROGRAM ${pill}</span></div>${body}${foot}</section>`;
}

export async function openCalendarItemMenu(planSlot: string): Promise<void> {
  const it = calendar.items.find((x) => x.planSlot === planSlot);
  if (!it) return;
  const isExtra = !!parseExtraKey(planSlot);
  const cardioProg = (it.equipment === 'airbike' || it.equipment === 'spin' || it.equipment === 'treadmill') && it.programId
    ? programById(it.programId)
    : undefined;
  const s = getSettings();
  const today = localDate();
  const tomorrow = addDays(today, 1);
  const proj = projectPlan(activePlan(), s.queue, today, s.restDay);
  const tomorrowPlanCount = proj.reduce(
    (n, p) => n + p.step.slots.filter((_, si) => p.slotStates[si] === 'pending' && p.slotDates[si] === tomorrow).length,
    0,
  );
  const tomorrowExtraCount = (s.queue.extras ?? []).filter((x) => !x.doneDate && !x.skippedDate && x.date === tomorrow).length;
  const tomorrowCount = tomorrowPlanCount + tomorrowExtraCount;
  const overloadHint = tomorrowCount >= 2 ? ` — heads up: tomorrow already has ${tomorrowCount} sessions` : '';
  const targetOpt: { key: string; label: string; sub?: string; danger?: boolean }[] = cardioProg
    ? [{ key: 'targets', label: 'Targets & setpoints', sub: 'View workout blocks or adjust today’s target' }]
    : [];
  const actions: { key: string; label: string; sub?: string; danger?: boolean }[] = [
    ...targetOpt,
    ...(isExtra
      ? [
          { key: 'done', label: 'Mark done', sub: 'Did it outside Armory — saves locally & logs to Intervals.icu' },
          { key: 'move', label: 'Move to tomorrow', sub: `Moves this carry-over workout to tomorrow${overloadHint}` },
          { key: 'remove', label: 'Remove workout', sub: 'Drops from schedule — not logged or marked skipped', danger: true },
        ]
      : it.carried
        ? [
            { key: 'done', label: 'Mark done', sub: 'Did it outside Armory — saves locally & logs to Intervals.icu' },
            { key: 'skip', label: 'Skip', sub: 'Marks (skipped) & removes from today' },
            { key: 'move', label: 'Move to tomorrow', sub: `Moves this carried-over workout to tomorrow${overloadHint}` },
            { key: 'remove', label: 'Remove workout', sub: 'Drops from schedule — not logged or marked skipped', danger: true },
          ]
        : [
            { key: 'done', label: 'Mark done', sub: 'Did it outside Armory — saves locally & logs to Intervals.icu' },
            { key: 'skip', label: 'Skip', sub: 'Marks (skipped) & removes from today' },
            { key: 'push', label: 'Push to tomorrow (delays next day)', sub: 'Moves to tomorrow and holds schedule back 1 day' },
            {
              key: 'add',
              label: 'Stack onto tomorrow (adds to next day)',
              sub: tomorrowCount >= 2
                ? `Heads up: tomorrow already has ${tomorrowCount} sessions (becomes ${tomorrowCount + 1})`
                : 'Carries to tomorrow and keeps tomorrow’s schedule',
            },
            { key: 'remove', label: 'Remove workout', sub: 'Drops from schedule — not logged or marked skipped', danger: true },
          ]),
  ];
  const k = await actionSheet(it.slot.name, actions);
  if (!k) return;
  if (k === 'targets' && cardioProg) {
    openProgramTargetsSheet({ baseProgram: cardioProg, mode: 'schedule', planSlot });
    return;
  }
  try {
    if (k === 'done') { await calendar.markSlotDone(planSlot); toast('Marked done'); }
    else if (k === 'skip') { calendar.skipSlot(planSlot); toast('Workout skipped'); }
    else if (k === 'push') { calendar.pushSlotToTomorrow(planSlot); toast('Pushed to tomorrow'); }
    else if (k === 'move') { calendar.pushSlotToTomorrow(planSlot); toast('Moved to tomorrow'); }
    else if (k === 'add') { calendar.addSlotToTomorrow(planSlot); toast('Added to tomorrow'); }
    else if (k === 'remove') { calendar.removeSlot(planSlot); toast('Workout removed'); }
  } catch (e) {
    toast((e as Error).message);
  }
}

export function wireCalendar(root: HTMLElement, repaint: () => void): () => void {
  const click = (e: Event) => {
    const t = e.target as HTMLElement;
    const menu = t.closest<HTMLElement>('[data-cal-menu]');
    if (menu) { void openCalendarItemMenu(menu.dataset.calMenu!); return; }
    if (t.closest('[data-refresh]')) void calendar.refresh();
    else if (t.closest('[data-cal-pull]')) calendar.pullTomorrowToToday();
  };
  root.addEventListener('click', click);
  const off = calendar.changed.on(repaint);
  return () => {
    root.removeEventListener('click', click);
    off();
  };
}

export const revFooter = (): string => `<footer class="rev">Rev ${REV} — ${REV_STAMP}</footer>`;

export { $ };
