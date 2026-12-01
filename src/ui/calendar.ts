import { buildWeekGlimpse, dayOfWeek, modalityOf, parseYmd, projectPlan, shiftYmd, type StripModality } from '../domain/plan';
import { calendar, localDate } from '../intervals/calendar';
import { lifts } from '../lifts/store';
import { allMeta } from '../store/db';
import { activePlan, getSettings, settingsChanged } from '../store/settings';
import { revFooter, topbar, wireChips } from './chrome';
import { groupDayLogs } from './dayZoom';
import { esc } from './dom';
import { mount } from './lifts/kit';

/** Global modality colour groups: Strength = blue, Cardio (AirBike / Spin / Treadmill) = green, Ruck = amber. */
export type CalKind = 'strength' | 'cardio' | 'ruck';
const KIND_ORDER: CalKind[] = ['strength', 'cardio', 'ruck'];
const KIND_LABEL: Record<CalKind, string> = { strength: 'Strength', cardio: 'Cardio', ruck: 'Ruck' };

export const calKindOf = (m: StripModality): CalKind => (m === 'strength' ? 'strength' : m === 'ruck' ? 'ruck' : 'cardio');

const ymdOf = (y: number, m0: number, d: number): string =>
  `${y}-${String(m0 + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`;

/** Global month calendar (`#/calendar`): logged (solid) and planned (hollow) sessions, colour-coded by modality. */
export function calendarScreen(root: HTMLElement, _args: string[], query: URLSearchParams): () => void {
  return mount(() => {
    const qd = query.get('date');
    const start = qd && /^\d{4}-\d{2}-\d{2}$/.test(qd) ? parseYmd(qd) : parseYmd(localDate());
    let y = start.y;
    let m = start.m - 1;
    let dead = false;
    let summaryByDate = new Map<string, { equipment: StripModality; name: string }[]>();

    const paint = (): void => {
      if (dead) return;
      const s = getSettings();
      const today = localDate();
      const proj = projectPlan(activePlan(), s.queue, today, s.restDay);
      const todayModalities = calendar.items.map((i) => modalityOf(i));
      const first = ymdOf(y, m, 1);
      const days = new Date(y, m + 1, 0).getDate();
      const gridStart = shiftYmd(first, -dayOfWeek(first));
      const weeks = Math.ceil((dayOfWeek(first) + days) / 7);

      let cells = '';
      for (let w = 0; w < weeks; w++) {
        const row = buildWeekGlimpse({
          today, anchorYmd: shiftYmd(gridStart, w * 7), proj, todayEquipment: todayModalities,
          extras: s.queue.extras, loggedByDate: summaryByDate,
        });
        for (const c of row) {
          const inMonth = c.ymd.slice(0, 7) === first.slice(0, 7);
          const logged = new Set((summaryByDate.get(c.ymd) ?? []).map((l) => calKindOf(l.equipment)));
          const all = new Set(c.equipments.map(calKindOf));
          const dots = KIND_ORDER.filter((k) => all.has(k) || logged.has(k))
            .map((k) => `<u class="mc-dot ${k}${logged.has(k) || c.ymd < today ? '' : ' plan'}"></u>`).join('');
          const rest = inMonth && c.kind === 'rest' && c.ymd >= today ? '<em class="mc-rest">rest</em>' : '';
          cells += `<button class="mc-d${inMonth ? '' : ' out'}${c.ymd === today ? ' today' : ''}" type="button" data-mc-day="${c.ymd}" aria-label="${c.ymd}">
            <b>${Number(c.ymd.slice(8))}</b><span class="mc-dots">${dots}</span>${rest}</button>`;
        }
      }

      const counts: Record<CalKind, number> = { strength: 0, cardio: 0, ruck: 0 };
      for (const [ymd, arr] of summaryByDate) {
        if (ymd.slice(0, 7) !== first.slice(0, 7)) continue;
        for (const l of arr) counts[calKindOf(l.equipment)]++;
      }
      const title = new Date(y, m, 1).toLocaleDateString([], { month: 'long', year: 'numeric' });
      const stats = KIND_ORDER.map((k) => `<span class="mc-stat"><u class="mc-dot ${k}"></u>${KIND_LABEL[k]} <b>${counts[k]}</b></span>`).join('');

      root.innerHTML = `${topbar({ back: '#/', title: 'Calendar', cog: true })}
        <main class="page">
          <section class="card mc">
            <div class="mc-h">
              <button class="stp" type="button" data-mc-nav="-1" aria-label="Previous month">‹</button>
              <b>${esc(title)}</b>
              <button class="stp" type="button" data-mc-nav="1" aria-label="Next month">›</button>
            </div>
            <div class="mc-dow"><span>S</span><span>M</span><span>T</span><span>W</span><span>T</span><span>F</span><span>S</span></div>
            <div class="mc-grid">${cells}</div>
            <div class="mc-legend">${stats}</div>
            <div class="mc-legend sub"><span><u class="mc-dot strength"></u> logged</span><span><u class="mc-dot strength plan"></u> planned</span>
              <button class="link" type="button" data-mc-today>Today</button></div>
          </section>
          ${revFooter()}
        </main>`;
    };

    const click = (e: Event): void => {
      const t = e.target as HTMLElement;
      const nav = t.closest<HTMLElement>('[data-mc-nav]');
      if (nav) {
        m += Number(nav.dataset.mcNav);
        if (m < 0) { m = 11; y--; }
        if (m > 11) { m = 0; y++; }
        paint();
        return;
      }
      if (t.closest('[data-mc-today]')) {
        const n = parseYmd(localDate());
        y = n.y; m = n.m - 1;
        paint();
        return;
      }
      const d = t.closest<HTMLElement>('[data-mc-day]');
      if (d?.dataset.mcDay) location.hash = `#/?date=${d.dataset.mcDay}`;
    };
    root.addEventListener('click', click);

    paint();
    void allMeta().then((metas) => {
      summaryByDate = groupDayLogs(lifts.finished(), metas).summaryByDate;
      paint();
    });
    const offChips = wireChips(root);
    const offSet = settingsChanged.on(paint);
    const offLifts = lifts.changed.on(() => void allMeta().then((metas) => {
      summaryByDate = groupDayLogs(lifts.finished(), metas).summaryByDate;
      paint();
    }));
    return () => { dead = true; root.removeEventListener('click', click); offSet(); offLifts(); offChips(); };
  });
}
