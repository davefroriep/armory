import { ensureSensors } from '../ble/sources';
import { buildWeekGlimpse, dayOfWeek, modalityOf, projectPlan, shiftYmd, type StripModality } from '../domain/plan';
import { calendar, localDate } from '../intervals/calendar';
import { hasKey } from '../intervals/api';
import { retryPending, syncWorkout, discard } from '../workout/sync';
import { allMeta, getSamples, metaSaved, putMeta } from '../store/db';
import { BACKUP_DIR_LABEL, lastBackupStatus, runBackupNow } from '../store/backup';
import { isBatteryOptimizationIgnored, isNative, requestIgnoreBatteryOptimization } from '../native/service';
import { activePlan, getSettings, settingsChanged } from '../store/settings';
import { summarize } from '../workout/summary';
import type { WorkoutMeta } from '../types';
import { lifts } from '../lifts/store';
import { liftSettings } from '../lifts/settings';
import { esc, mmss } from './dom';
import { confirmSheet, toast } from './lifts/kit';
import { machineDock, programHeroCard, revFooter, topbar, weekStripCard, wireCalendar, wireChips } from './chrome';
import { groupDayLogs, renderDayZoomCard, todayCompletedItems, type DayLogs } from './dayZoom';
import { currentZoomLookup, launchDayZoomSlot, launchDayZoomWorkout, openStepSheet, shiftScheduleToStep } from './program';

export function homeScreen(root: HTMLElement, _args: string[] = [], query?: URLSearchParams): () => void {
  root.classList.add('home-app');
  ensureSensors({ bike: false });
  void calendar.refresh();

  let dead = false;
  let banners = '';
  let lastToday = localDate();
  const qDate = query?.get('date');
  let selectedYmd = qDate && /^\d{4}-\d{2}-\d{2}$/.test(qDate) ? qDate : lastToday;
  let zoomAnim: '' | 'from-right' | 'from-left' | 'fade-in' = '';
  let weekAnim: '' | 'from-right' | 'from-left' = '';
  let dayLogsByDate = new Map<string, DayLogs>();
  let loggedByDate = new Map<string, { equipment: StripModality; name: string }[]>();
  let lastSwipeAt = 0;
  let loadSeq = 0;

  const paint = () => {
    if (dead) return;
    const s = getSettings();
    const today = localDate();
    if (today !== lastToday) {
      if (selectedYmd === lastToday) selectedYmd = today;
      lastToday = today;
    }
    const proj = projectPlan(activePlan(), s.queue, today, s.restDay);
    const todayModalities = calendar.items.map((i) => modalityOf(i));
    const lookup = currentZoomLookup();
    const completedToday = todayCompletedItems(dayLogsByDate.get(today), lookup, { today, proj, extras: s.queue.extras });
    const weekCells = buildWeekGlimpse({ today, anchorYmd: selectedYmd, proj, todayEquipment: todayModalities, extras: s.queue.extras, loggedByDate });
    const zoomHtml = renderDayZoomCard({
      ymd: selectedYmd,
      today,
      proj,
      dayLog: dayLogsByDate.get(selectedYmd),
      extras: s.queue.extras,
      restDay: s.restDay,
      anim: zoomAnim,
      lookup,
    });
    zoomAnim = '';
    const scheduled = new Set<StripModality>(todayModalities);

    root.innerHTML = `${topbar({ cog: true })}
      ${weekStripCard(weekCells, selectedYmd, today, weekAnim)}
      <div class="home-today-dock">${programHeroCard(calendar.items, completedToday)}</div>
      <main class="page home-scroll">
        ${banners}
        ${zoomHtml}
        ${revFooter()}
      </main>
      ${machineDock(scheduled)}`;
    weekAnim = '';
  };

  const selectDay = (nextYmd: string): void => {
    if (nextYmd === selectedYmd) return;
    const prevWeek = shiftYmd(selectedYmd, -dayOfWeek(selectedYmd));
    const nextWeek = shiftYmd(nextYmd, -dayOfWeek(nextYmd));
    if (nextWeek !== prevWeek) {
      weekAnim = nextYmd > selectedYmd ? 'from-right' : 'from-left';
    }
    zoomAnim = nextYmd > selectedYmd ? 'from-right' : 'from-left';
    selectedYmd = nextYmd;
    paint();
    root.querySelector('.home-scroll')?.scrollTo({ top: 0 });
  };

  const loadDynamic = async () => {
    const seq = ++loadSeq;
    const [metas] = await Promise.all([allMeta(), lifts.ready]);
    if (dead || seq !== loadSeq) return;
    const grouped = groupDayLogs(lifts.finished(), metas);
    dayLogsByDate = grouped.byDate;
    loggedByDate = grouped.summaryByDate;
    // A lift-tracker workout in progress is resumed from the top banner, never "recovered" as a bare HR file.
    const activeIncomplete = metas.filter((m) => (m.status === 'active' || m.status === 'finished') && !lifts.sessions.has(m.id));
    const pendingMetas = metas.filter((m) => m.status === 'saved' && m.upload === 'pending');
    const pend = pendingMetas.length;
    let h = '';
    for (const m of activeIncomplete) {
      const canRuckResume = m.status === 'active' && m.programId === 'ruck';
      const canCardioResume = !canRuckResume && m.status === 'active' && (m.equipment === 'airbike' || m.equipment === 'spin' || m.equipment === 'treadmill') && !!m.programId;
      const resumeHref = canRuckResume
        ? `#/strength/hr?resume=${esc(m.id)}`
        : canCardioResume
          ? `#/${esc(m.equipment)}/p/${esc(m.programId)}?resume=${esc(m.id)}`
          : '';
      const whenTxt = new Date(m.startEpochMs).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', hour12: true });
      const msgTxt = m.status === 'finished'
        ? `${esc(m.name)} — finished at ${whenTxt} before saving.`
        : `${esc(m.name)} — started ${whenTxt}. The app closed before you finished.`;
      h += `<section class="card warn"><b>Unfinished workout</b>
        <p>${msgTxt}</p>
        <div class="row">${resumeHref ? `<a class="btn primary sm" href="${resumeHref}">Resume</a>` : ''}<button class="btn ${resumeHref ? '' : 'primary '}sm" data-recover="${m.id}">Save &amp; upload</button><button class="btn sm" data-drop="${m.id}">Discard</button></div></section>`;
    }
    if (pend) {
      const why = pendingMetas[0]?.lastError;
      const fallbackWhy = hasKey() ? 'Intervals.icu wasn’t reachable.' : 'Set your Intervals.icu API key in Settings to sync.';
      h += `<section class="card warn"><b>${pend} workout${pend > 1 ? 's' : ''} waiting to upload</b>
        <p>Saved on this phone. ${esc(why ?? fallbackWhy)}</p><div class="row"><button class="btn primary sm" data-retry>Retry now</button></div></section>`;
    }
    if (isNative()) {
      const battIgnored = await isBatteryOptimizationIgnored().catch(() => true);
      if (dead || seq !== loadSeq) return;
      if (!battIgnored) {
        h += `<section class="card warn"><b>Unrestricted battery recommended</b>
          <p>Allow Unrestricted battery for Armory Fit so Polar H10, SmartTread, and timers never drop when the phone is locked.</p>
          <div class="row"><button class="btn primary sm" type="button" data-batt-fix>Fix now</button></div></section>`;
      }
      const bk = lastBackupStatus();
      const stale = !!bk && !bk.error && Date.now() - bk.atMs > 2 * 86_400_000;
      if (bk?.error || stale) {
        h += `<section class="card warn"><b>${bk.error ? 'Auto-backup failed' : 'Backup needs refresh'}</b>
          <p>${bk.error ? esc(bk.error) : `Last DriveSync backup was on ${esc(bk.ymd)}.`}</p>
          <div class="row"><button class="btn primary sm" type="button" data-bk-home-now>Back up now</button></div></section>`;
      }
    }
    const nowDt = new Date();
    const nowDow = nowDt.getDay();
    if (nowDow === 1 || (nowDow === 0 && nowDt.getHours() >= 18)) {
      const [{ buildWeeklyReport, weekSunOf }, { isReviewSeen }] = await Promise.all([
        import('../domain/weeklyReview'),
        import('./review'),
      ]);
      if (dead || seq !== loadSeq) return;
      const todayYmd = localDate(nowDt);
      const lastSun = shiftYmd(weekSunOf(todayYmd), -7);
      if (!isReviewSeen(lastSun)) {
        const s = getSettings();
        const rep = buildWeeklyReport({
          weekSunYmd: lastSun,
          today: todayYmd,
          plan: activePlan(),
          queue: s.queue,
          restDay: s.restDay,
          liftSessions: lifts.finished(),
          workoutsMeta: metas,
          exOf: lifts.exOrStub,
          prs: lifts.prs(),
          unit: liftSettings().unit,
        });
        if (rep.counts.planned + rep.counts.adhocDone > 0) {
          h += `<section class="card review-ready">
            <div class="rv-banner-h"><b>Weekly Review Ready · ${esc(rep.span)}</b><button class="rv-dismiss" type="button" data-rv-dismiss="${esc(lastSun)}" aria-label="Dismiss review prompt">×</button></div>
            <p>${esc(rep.debrief)}</p>
            <div class="row"><a class="btn primary sm" href="#/review?w=${esc(lastSun)}">Open Weekly Review ›</a></div>
          </section>`;
        }
      }
    }
    banners = h;
    paint();
  };

  const click = async (e: Event) => {
    if (Date.now() - lastSwipeAt < 260) {
      e.preventDefault();
      return;
    }
    const t = e.target as HTMLElement;
    const wkDay = t.closest<HTMLElement>('[data-wk-ymd]');
    if (wkDay) {
      selectDay(wkDay.dataset.wkYmd!);
      return;
    }
    if (t.closest('[data-open-month]')) {
      location.hash = `#/calendar?date=${selectedYmd}`;
      return;
    }
    const wkShift = t.closest<HTMLElement>('[data-wk-shift]');
    if (wkShift) {
      selectDay(shiftYmd(selectedYmd, Number(wkShift.dataset.wkShift)));
      return;
    }
    if (t.closest('[data-back-today]') || t.closest('[data-snap-today]') || t.closest('[data-today-zoom]')) {
      selectDay(localDate());
      root.querySelector('.home-scroll')?.scrollTo({ top: 0, behavior: 'smooth' });
      return;
    }
    const znav = t.closest<HTMLElement>('[data-znav]');
    if (znav) {
      selectDay(shiftYmd(selectedYmd, Number(znav.dataset.znav)));
      return;
    }
    const zact = t.closest<HTMLElement>('[data-zact]');
    if (zact) {
      const act = zact.dataset.zact!;
      if (act === 'do-slot' && zact.dataset.slot) {
        await launchDayZoomSlot(zact.dataset.slot);
      } else if (act === 'do-now') {
        await launchDayZoomWorkout(selectedYmd);
      } else if (act === 'shift') {
        const idx = Number(zact.dataset.stepIdx);
        if (await shiftScheduleToStep(idx)) {
          const today = localDate();
          selectedYmd = today;
          zoomAnim = 'fade-in';
          paint();
        }
      }
      return;
    }
    const peek = t.closest<HTMLElement>('[data-step-peek]');
    if (peek) {
      await openStepSheet(Number(peek.dataset.stepPeek));
      return;
    }
    const rec = t.closest<HTMLButtonElement>('[data-recover]');
    if (rec) {
      if (rec.disabled) return;
      rec.disabled = true;
      rec.textContent = 'Saving…';
      try {
        const m = (await allMeta()).find((x) => x.id === rec.dataset.recover);
        if (m) await recover(m);
      } finally {
        await loadDynamic();
      }
      return;
    }
    const drop = t.closest<HTMLElement>('[data-drop]');
    if (drop) {
      if (await confirmSheet('Discard unfinished workout?', 'Drops any saved samples from this crashed session.', 'Discard', true)) {
        await discard(drop.dataset.drop!);
        await loadDynamic();
      }
      return;
    }
    const retryBtn = t.closest<HTMLButtonElement>('[data-retry]');
    if (retryBtn) {
      if (retryBtn.disabled) return;
      retryBtn.disabled = true;
      retryBtn.textContent = 'Retrying…';
      try {
        const done = await retryPending();
        toast(done > 0 ? `Uploaded ${done} workout${done > 1 ? 's' : ''}` : 'Upload still pending — saved locally');
      } finally {
        await loadDynamic();
      }
      return;
    }
    const bkBtn = t.closest<HTMLButtonElement>('[data-bk-home-now]');
    if (bkBtn) {
      if (bkBtn.disabled) return;
      bkBtn.disabled = true;
      bkBtn.textContent = 'Backing up…';
      try {
        const st = await runBackupNow();
        toast(st.error ? `Backup failed: ${st.error}` : `Saved to ${BACKUP_DIR_LABEL}`);
      } finally {
        await loadDynamic();
      }
      return;
    }
    if (t.closest('[data-batt-fix]')) {
      await requestIgnoreBatteryOptimization();
      return;
    }
    const rvDis = t.closest<HTMLElement>('[data-rv-dismiss]');
    if (rvDis?.dataset.rvDismiss) {
      const { markReviewSeen } = await import('./review');
      markReviewSeen(rvDis.dataset.rvDismiss);
      await loadDynamic();
    }
  };
  root.addEventListener('click', click);

  let swipe: { zone: 'week' | 'day'; id: number; startX: number; startY: number; startT: number; lastX: number; locked: 'x' | 'y' | null } | null = null;
  const swipeTargetEl = (zone: 'week' | 'day') =>
    root.querySelector<HTMLElement>(zone === 'week' ? '#wkStrip' : '#dayZoom');
  const resetSwipeEl = (zone: 'week' | 'day') => {
    const el = swipeTargetEl(zone);
    if (el) {
      el.style.transition = 'transform .16s ease, opacity .16s ease';
      el.style.transform = '';
      el.style.opacity = '';
    }
  };
  const onTouchStart = (e: TouchEvent) => {
    if (e.touches.length !== 1) { swipe = null; return; }
    const tgt = e.target as HTMLElement;
    const zone = tgt.closest('#calDock') ? 'week' : tgt.closest('#dayZoom') ? 'day' : null;
    if (!zone) { swipe = null; return; }
    const t = e.touches[0];
    swipe = { zone, id: t.identifier, startX: t.clientX, startY: t.clientY, startT: Date.now(), lastX: t.clientX, locked: null };
  };
  const onTouchMove = (e: TouchEvent) => {
    if (!swipe) return;
    const t = Array.from(e.touches).find((x) => x.identifier === swipe!.id);
    if (!t) return;
    const dx = t.clientX - swipe.startX;
    const dy = t.clientY - swipe.startY;
    swipe.lastX = t.clientX;
    if (!swipe.locked) {
      if (Math.abs(dx) < 10 && Math.abs(dy) < 10) return;
      swipe.locked = Math.abs(dx) > Math.abs(dy) * 1.25 ? 'x' : 'y';
    }
    if (swipe.locked !== 'x') return;
    const el = swipeTargetEl(swipe.zone);
    if (el) {
      el.style.transition = 'none';
      el.style.transform = `translateX(${(dx * 0.55).toFixed(1)}px)`;
      el.style.opacity = String(Math.max(0.45, 1 - Math.abs(dx) / 360));
    }
  };
  const onTouchEnd = () => {
    if (!swipe) return;
    const st = swipe;
    swipe = null;
    const dx = st.lastX - st.startX;
    const dt = Math.max(1, Date.now() - st.startT);
    if (st.locked === 'x' && (Math.abs(dx) >= 46 || (Math.abs(dx) >= 24 && Math.abs(dx) / dt > 0.45))) {
      lastSwipeAt = Date.now();
      const dir = dx < 0 ? 1 : -1;
      selectDay(shiftYmd(selectedYmd, st.zone === 'week' ? dir * 7 : dir));
      return;
    }
    if (st.locked === 'x') {
      if (Math.abs(dx) > 12) lastSwipeAt = Date.now();
      resetSwipeEl(st.zone);
    }
  };
  const onTouchCancel = () => {
    if (swipe?.locked === 'x') resetSwipeEl(swipe.zone);
    swipe = null;
  };
  root.addEventListener('touchstart', onTouchStart, { passive: true });
  root.addEventListener('touchmove', onTouchMove, { passive: true });
  root.addEventListener('touchend', onTouchEnd, { passive: true });
  root.addEventListener('touchcancel', onTouchCancel, { passive: true });

  const onSelectDate = (ev: Event) => {
    const ymd = (ev as CustomEvent<{ ymd?: string }>).detail?.ymd;
    if (ymd && /^\d{4}-\d{2}-\d{2}$/.test(ymd)) {
      selectDay(ymd);
      root.querySelector('.home-scroll')?.scrollTo({ top: 0, behavior: 'smooth' });
    }
  };
  window.addEventListener('armory:select-date', onSelectDate);

  const onVisRefresh = () => {
    if (!document.hidden && !dead) void loadDynamic();
  };
  document.addEventListener('visibilitychange', onVisRefresh);

  paint();
  void loadDynamic();
  const offChips = wireChips(root);
  const offCal = wireCalendar(root, () => void loadDynamic());
  const offSet = settingsChanged.on(paint);
  const offLifts = lifts.changed.on(() => void loadDynamic());
  const offMeta = metaSaved.on(() => void loadDynamic());

  return () => {
    dead = true;
    root.classList.remove('home-app');
    document.removeEventListener('visibilitychange', onVisRefresh);
    root.removeEventListener('click', click);
    window.removeEventListener('armory:select-date', onSelectDate);
    root.removeEventListener('touchstart', onTouchStart);
    root.removeEventListener('touchmove', onTouchMove);
    root.removeEventListener('touchend', onTouchEnd);
    root.removeEventListener('touchcancel', onTouchCancel);
    offChips();
    offCal();
    offSet();
    offLifts();
    offMeta();
  };
}

/** Salvage a workout from its stored 1 Hz samples after a crash, then upload it. */
async function recover(m: WorkoutMeta): Promise<void> {
  const samples = await getSamples(m.id);
  if (samples.length < 10) {
    await discard(m.id);
    toast(`Only ${mmss(samples.length)} recorded — discarded`);
    return;
  }
  const lastDist = samples[samples.length - 1]?.dist ?? 0;
  const hasGps = !!m.outdoor || samples.some((x) => x.lat !== undefined);
  const roundedDist = Math.round(lastDist * 10) / 10;
  const distanceM = m.distanceM != null && m.distanceM > 0
    ? Math.max(m.distanceM, roundedDist)
    : ((hasGps || m.equipment === 'treadmill' || m.programId === 'ruck') && roundedDist > 0)
      ? roundedDist
      : m.distanceM;
  const rec: WorkoutMeta = {
    ...m,
    ...summarize(samples),
    ...(distanceM !== undefined ? { distanceM } : {}),
    ...(hasGps ? { outdoor: true } : {}),
    rpe: m.rpe ?? null,
    patched: false,
    status: 'saved',
    upload: 'pending',
  };
  await putMeta(rec);
  if (rec.planSlot) {
    calendar.markSlotDoneEarly(rec.planSlot, rec.activityId, localDate(new Date(rec.startEpochMs)));
  }
  await syncWorkout(rec);
}
