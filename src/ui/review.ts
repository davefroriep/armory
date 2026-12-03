import { parseYmd, shiftYmd, type StripModality } from '../domain/plan';
import {
  analyzePatterns, buildWeekPulse, formatExceptionLine, weekSunOf,
  type MoveConnector, type PatternFinding, type WeekItem, type WeekPulse, type WeeklyReport,
} from '../domain/weeklyReview';
import { calendar, localDate } from '../intervals/calendar';
import { liftSettings } from '../lifts/settings';
import { lifts } from '../lifts/store';
import { fmtVolume } from '../lifts/summary';
import { allMeta, metaSaved } from '../store/db';
import { activePlan, getSettings, settingsChanged } from '../store/settings';
import type { WorkoutMeta } from '../types';
import { revFooter, topbar, wireChips } from './chrome';
import { ICON, esc } from './dom';
import { mount } from './lifts/kit';

const DOW_UPPER = ['SUN', 'MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT'];
const SEEN_PREFIX = 'armory.review.seen.';

export function markReviewSeen(weekSunYmd: string): void {
  if (typeof localStorage === 'undefined') return;
  try {
    localStorage.setItem(`${SEEN_PREFIX}${weekSunYmd}`, '1');
  } catch { /* ignore */ }
}

export function isReviewSeen(weekSunYmd: string): boolean {
  if (typeof localStorage === 'undefined') return true;
  try {
    return localStorage.getItem(`${SEEN_PREFIX}${weekSunYmd}`) === '1';
  } catch {
    return false;
  }
}

function shortTag(it: WeekItem): string {
  const n = it.rawName.toLowerCase();
  if (n.includes('lower 1')) return 'L1';
  if (n.includes('upper 1')) return 'U1';
  if (n.includes('lower 2')) return 'L2';
  if (n.includes('upper 2')) return 'U2';
  if (/\bz5\b|4[x×]4|5[x×]3|60\/30|vo2/.test(n)) return 'Z5';
  if (/\bz2\b|zone\s*2/.test(n)) return 'Z2';
  if (n.includes('galloway')) return 'GAL';
  if (it.equipment === 'ruck') return 'RCK';
  if (it.id.startsWith('extra:makeup-') || it.outcome === 'split_makeup') return 'MK';
  return it.equipment === 'strength' ? 'STR' : it.equipment === 'airbike' ? 'BIKE' : it.equipment === 'spin' ? 'SPIN' : 'RUN';
}

function outcomeClass(o: WeekItem['outcome']): string {
  if (o === 'on_time') return 'ok';
  if (o === 'moved_done') return 'moved';
  if (o === 'done_early' || o === 'adhoc_done') return 'early';
  if (o === 'split_makeup') return 'split';
  if (o === 'skipped') return 'skip';
  if (o === 'removed') return 'rem';
  if (o === 'missed') return 'miss';
  return 'pend';
}

function outcomeGlyph(o: WeekItem['outcome']): string {
  if (o === 'on_time') return '✓';
  if (o === 'moved_done') return '↗';
  if (o === 'done_early' || o === 'adhoc_done') return '⚡';
  if (o === 'split_makeup') return '½';
  if (o === 'skipped') return '⊘';
  if (o === 'removed') return '✕';
  if (o === 'missed') return '!';
  return '·';
}

function headlineBadge(r: WeeklyReport): { text: string; cls: string } {
  const { counts } = r;
  if (counts.planned === 0 && counts.adhocDone === 0) return { text: 'Rest / Empty', cls: '' };
  if (r.isCurrentWeek && counts.pending > 0) return { text: `${counts.completed}/${counts.planned} So Far`, cls: 'cur' };
  if (counts.planned > 0 && counts.completed >= counts.planned && counts.movedDone === 0 && counts.skipped === 0 && counts.removed === 0) {
    return { text: `✓ ${counts.completed}/${counts.planned} Clean`, cls: 'ok' };
  }
  if (counts.planned > 0 && counts.completed >= counts.planned) {
    return { text: `${counts.completed}/${counts.planned} · ${counts.movedDone} Moved`, cls: 'moved' };
  }
  if (counts.planned > 0) {
    return { text: `${counts.completed}/${counts.planned} Hit`, cls: counts.skipped + counts.removed + counts.missed > 0 ? 'sk' : 'cur' };
  }
  return { text: `${counts.adhocDone} Logged`, cls: 'ok' };
}

function renderConnectorSvg(r: WeeklyReport): string {
  const paths: string[] = [];

  // Straight subtle vertical ticks for on-time completions
  r.days.forEach((d, dow) => {
    const hasOnTime = d.planned.some((p) => p.outcome === 'on_time');
    if (!hasOnTime) return;
    const x = dow * 100 + 50;
    paths.push(`<line x1="${x}" y1="2" x2="${x}" y2="30" stroke="#22c55e" stroke-opacity="0.45" stroke-width="2" stroke-dasharray="3 3" />`);
  });

  // Curved directional arrows for moved / rolled / early workouts
  r.connectors.forEach((c: MoveConnector, idx: number) => {
    const offset = (idx % 3 - 1) * 6;
    const x1 = c.fromDow * 100 + 50 + offset;
    const x2 = c.toDow * 100 + 50 + offset;
    const stroke = c.outcome === 'missed'
      ? '#f59e0b'
      : c.outcome === 'done_early'
        ? '#38bdf8'
        : '#1e9bff';
    const dash = c.outcome === 'missed' ? ' stroke-dasharray="5 3"' : '';
    const marker = c.outcome === 'missed'
      ? 'url(#rvArrAmber)'
      : c.outcome === 'done_early'
        ? 'url(#rvArrCyan)'
        : 'url(#rvArrBlue)';
    paths.push(
      `<path d="M ${x1} 3 C ${x1} 19, ${x2} 15, ${x2} 28" fill="none" stroke="${stroke}" stroke-width="2.6" stroke-linecap="round"${dash} marker-end="${marker}" />`,
    );
  });

  return `<svg class="rv-svg" viewBox="0 0 700 34" preserveAspectRatio="none" aria-hidden="true">
    <defs>
      <marker id="rvArrBlue" viewBox="0 0 8 8" refX="6" refY="4" markerWidth="5" markerHeight="5" orient="auto">
        <path d="M0,1 L7,4 L0,7 z" fill="#1e9bff" />
      </marker>
      <marker id="rvArrCyan" viewBox="0 0 8 8" refX="6" refY="4" markerWidth="5" markerHeight="5" orient="auto">
        <path d="M0,1 L7,4 L0,7 z" fill="#38bdf8" />
      </marker>
      <marker id="rvArrAmber" viewBox="0 0 8 8" refX="6" refY="4" markerWidth="5" markerHeight="5" orient="auto">
        <path d="M0,1 L7,4 L0,7 z" fill="#f59e0b" />
      </marker>
    </defs>
    ${paths.join('')}
  </svg>`;
}

function renderFlowGrid(r: WeeklyReport, today: string): string {
  const head = r.days.map((d) => {
    const isToday = d.ymd === today;
    const dayNum = Number(d.ymd.slice(8));
    return `<a class="rv-dh${isToday ? ' today' : ''}" href="#/?date=${d.ymd}" aria-label="Open ${DOW_UPPER[d.dow]} ${dayNum}">
      <b>${DOW_UPPER[d.dow]}</b><span>${dayNum}</span>
    </a>`;
  }).join('');

  const plannedRow = r.days.map((d) => {
    if (!d.planned.length) return `<div class="rv-cell empty" data-rv-day="${d.ymd}"><span>—</span></div>`;
    const chips = d.planned.map((it) => {
      const tag = shortTag(it);
      const outBadge = it.crossWeek === 'out_next' ? '<em class="rv-xw">→</em>' : '';
      return `<span class="rv-chip ${it.equipment} ${outcomeClass(it.outcome)}" title="${esc(it.title)}">
        <i>${ICON[it.equipment as StripModality]}</i><b>${esc(tag)}</b>${outBadge}
      </span>`;
    }).join('');
    return `<div class="rv-cell" data-rv-day="${d.ymd}">${chips}</div>`;
  }).join('');

  const actualRow = r.days.map((d) => {
    if (!d.actual.length) return `<div class="rv-cell empty" data-rv-day="${d.ymd}"><span>—</span></div>`;
    const chips = d.actual.map((it) => {
      const tag = shortTag(it);
      const cls = outcomeClass(it.outcome);
      const glyph = outcomeGlyph(it.outcome);
      return `<span class="rv-chip ${it.equipment} ${cls}" title="${esc(it.title)}">
        <b>${esc(tag)}</b><em>${esc(glyph)}</em>
      </span>`;
    }).join('');
    return `<div class="rv-cell" data-rv-day="${d.ymd}">${chips}</div>`;
  }).join('');

  return `<div class="rv-flow">
    <div class="rv-row rv-head">${head}</div>
    <div class="rv-lane-lbl">PLANNED</div>
    <div class="rv-row">${plannedRow}</div>
    ${renderConnectorSvg(r)}
    <div class="rv-lane-lbl">REALITY</div>
    <div class="rv-row">${actualRow}</div>
    <div class="rv-legend">
      <span><i class="dot ok"></i>On time</span>
      <span><i class="dot moved"></i>Moved</span>
      <span><i class="dot skip"></i>Skipped</span>
      <span><i class="dot rem"></i>Deleted</span>
    </div>
  </div>`;
}

function renderSparkline(values: number[], color: string): string {
  const max = Math.max(1, ...values);
  const pts = values.map((v, idx) => {
    const x = values.length === 1 ? 50 : Math.round((idx / (values.length - 1)) * 92 + 4);
    const y = Math.round(24 - (Math.max(0, v) / max) * 18);
    return `${x},${y}`;
  });
  const last = pts[pts.length - 1]?.split(',') ?? ['96', '24'];
  return `<svg class="rv-spark" viewBox="0 0 100 28" preserveAspectRatio="none" aria-hidden="true">
    <polyline fill="none" stroke="${color}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" points="${pts.join(' ')}" />
    <circle cx="${last[0]}" cy="${last[1]}" r="3.2" fill="${color}" />
  </svg>`;
}

function renderPulseGrid(pulse: WeekPulse, unit: 'lb' | 'kg'): string {
  const cur = pulse.weeks[3];
  const r = pulse.current;
  const execSub = r.counts.planned > 0
    ? `${r.counts.completed}/${r.counts.planned} done${r.counts.movedDone ? ` · ${r.counts.movedDone} moved` : ''}`
    : r.counts.adhocDone > 0 ? `${r.counts.adhocDone} ad-hoc` : 'No sessions';

  const volStr = r.strength.volumeKg > 0 ? fmtVolume(r.strength.volumeKg, unit) : '—';
  const strSub = r.strength.sessions > 0
    ? `${volStr}${r.strength.prs > 0 ? ` · ★ ${r.strength.prs} PR${r.strength.prs > 1 ? 's' : ''}` : ''}`
    : 'No lifting logged';

  const carSub = r.cardio.sessions > 0
    ? `Z2 ${r.cardio.z2Min}m · Z5 ${r.cardio.z5Min}m`
    : 'No cardio logged';

  const fricSub = `Skips ${r.counts.skipped} · Del ${r.counts.removed + r.counts.unfinishedDeletes} · 4wk avg ${pulse.avgFriction}`;

  return `<div class="rv-pulse-grid">
    <div class="rv-tile">
      <div class="rv-tile-h"><span>EXECUTION</span>${renderSparkline(pulse.weeks.map((w) => w.execPct), '#22c55e')}</div>
      <b>${cur.execPct}%</b>
      <small>${esc(execSub)}</small>
    </div>
    <div class="rv-tile">
      <div class="rv-tile-h"><span>STRENGTH</span>${renderSparkline(pulse.weeks.map((w) => w.sets), '#1e9bff')}</div>
      <b>${r.strength.sets} sets</b>
      <small>${esc(strSub)}</small>
    </div>
    <div class="rv-tile">
      <div class="rv-tile-h"><span>CARDIO</span>${renderSparkline(pulse.weeks.map((w) => w.cardioMin), '#ff4d2e')}</div>
      <b>${r.cardio.totalMin}m</b>
      <small>${esc(carSub)}</small>
    </div>
    <div class="rv-tile">
      <div class="rv-tile-h"><span>FRICTION</span>${renderSparkline(pulse.weeks.map((w) => w.friction), '#f59e0b')}</div>
      <b>${cur.friction} event${cur.friction === 1 ? '' : 's'}</b>
      <small>${esc(fricSub)}</small>
    </div>
  </div>`;
}

function renderPatternCard(f: PatternFinding): string {
  const pill = f.tier === 'confirmed'
    ? '<span class="p-badge sk">PATTERN CONFIRMED</span>'
    : f.tier === 'watchlist'
      ? '<span class="p-badge cur">WATCHING</span>'
      : '<span class="p-badge ok">STREAK</span>';
  return `<div class="rv-pat ${f.tier}">
    <div class="rv-pat-h">${pill}<small>${esc(f.evidence)}</small></div>
    <b>${esc(f.title)}</b>
    <p>${esc(f.summary)}</p>
    ${f.recommendation ? `<div class="rv-pat-rec">${esc(f.recommendation)}</div>` : ''}
  </div>`;
}

function fmtShortHeading(sunYmd: string, todaySun: string): string {
  if (sunYmd === todaySun) return 'This Week';
  if (sunYmd === shiftYmd(todaySun, -7)) return 'Last Week';
  const { y, m, d } = parseYmd(sunYmd);
  return `Wk of ${new Date(y, m - 1, d).toLocaleDateString([], { month: 'short', day: 'numeric' })}`;
}

/** In-App Weekly Review & Pattern Radar (`#/review`). */
export function reviewScreen(root: HTMLElement, _args: string[], query: URLSearchParams): () => void {
  const today = localDate();
  const currentSun = weekSunOf(today);
  const qWeek = query.get('w');
  let selectedSun = qWeek && /^\d{4}-\d{2}-\d{2}$/.test(qWeek) ? weekSunOf(qWeek) : currentSun;
  if (selectedSun > currentSun) selectedSun = currentSun;
  let anim: '' | 'from-right' | 'from-left' = '';

  return mount(() => {
    let dead = false;
    let loadSeq = 0;
    let lastSwipeAt = 0;
    let cachedMetas: WorkoutMeta[] = [];
    let swipe: { id: number; startX: number; startY: number; startT: number; lastX: number; locked: 'x' | 'y' | null } | null = null;

    const paint = (): void => {
      if (dead) return;

      const s = getSettings();
      const nowToday = localDate();
      const nowSun = weekSunOf(nowToday);
      if (selectedSun < nowSun) markReviewSeen(selectedSun);

      const unit = liftSettings().unit;
      const args = {
        weekSunYmd: selectedSun,
        today: nowToday,
        plan: activePlan(),
        queue: s.queue,
        restDay: s.restDay,
        liftSessions: lifts.finished(),
        workoutsMeta: cachedMetas,
        exOf: lifts.exOrStub,
        prs: lifts.prs(),
        unit,
      };
      const pulse = buildWeekPulse(args);
      const r = pulse.current;
      const patterns = analyzePatterns(args);
      const badge = headlineBadge(r);
      const canNext = selectedSun < nowSun;
      const offCurrent = selectedSun !== nowSun;

      const excHtml = r.exceptions.length
        ? r.exceptions.map((it) => {
            const targetYmd = it.actualYmd ?? it.plannedYmd ?? selectedSun;
            const line = formatExceptionLine(it);
            const subBits = [line, it.unfinishedDeleted ?? '', it.statsLine ?? ''].filter(Boolean).join(' · ');
            return `<a class="rv-exc" href="#/?date=${targetYmd}">
              <span class="cal-ico sm ${it.equipment}">${ICON[it.equipment]}</span>
              <span class="rv-exc-m"><b>${esc(it.title)}</b><small>${esc(subBits)}</small></span>
              <span class="chev">›</span>
            </a>`;
          }).join('')
        : r.counts.completed > 0
          ? `<div class="rv-clean">All completed sessions hit their planned days cleanly.</div>`
          : '';

      const patHtml = patterns.findings.length
        ? patterns.findings.map(renderPatternCard).join('')
        : patterns.hasSufficientHistory
          ? `<div class="rv-clean">No recurring shift or skip patterns across ${patterns.trackedWeeksCount} tracked weeks — schedule fits cleanly.</div>`
          : `<div class="rv-clean">Building multi-week baseline (${patterns.trackedWeeksCount} wk tracked). Recommendations stay quiet until a pattern repeats across 2–3+ cycles.</div>`;

      const animCls = anim ? ` ${anim}` : '';
      anim = '';

      root.innerHTML = `${topbar({ title: 'Weekly Review', back: '#/' })}
        <main class="page rv-page">
          <section class="card rv-nav">
            <div class="rv-nav-l">
              <span class="rv-nav-k">${esc(fmtShortHeading(selectedSun, nowSun))}</span>
              <b>${esc(r.span)}</b>
            </div>
            <div class="rv-nav-r">
              ${offCurrent ? '<button class="wk-today-btn" type="button" data-rv-now>This Wk ↩</button>' : ''}
              <button class="wk-arr" type="button" data-rv-shift="-7" aria-label="Previous week">‹</button>
              <button class="wk-arr" type="button" data-rv-shift="7" aria-label="Next week"${canNext ? '' : ' disabled'}>›</button>
            </div>
          </section>

          <section class="card rv-debrief${animCls}" id="rvSwipeArea">
            <div class="card-h"><span>WEEKLY DEBRIEF</span><span class="p-badge ${badge.cls}">${esc(badge.text)}</span></div>
            <p class="rv-debrief-p">${esc(r.debrief)}</p>
          </section>

          <section class="card">
            <div class="card-h"><span>PLAN VS. REALITY (SUN–SAT)</span><span class="rv-hint">Tap day to zoom</span></div>
            ${renderFlowGrid(r, nowToday)}
            ${excHtml ? `<div class="rv-exc-list">${excHtml}</div>` : ''}
          </section>

          <section class="card">
            <div class="card-h"><span>4-WEEK PULSE</span><span>Avg Exec ${pulse.avgExecPct}%</span></div>
            ${renderPulseGrid(pulse, unit)}
          </section>

          <section class="card">
            <div class="card-h"><span>PATTERN RADAR · SIGNAL VS. NOISE</span><span class="rv-win">${patterns.trackedWeeksCount} wk window</span></div>
            <div class="rv-pats">${patHtml}</div>
          </section>
          ${revFooter()}
        </main>`;
    };

    const loadData = async (): Promise<void> => {
      const seq = ++loadSeq;
      const [metas] = await Promise.all([allMeta(), lifts.ready]);
      if (dead || seq !== loadSeq) return;
      cachedMetas = metas;
      paint();
    };

    const shiftWeek = (deltaDays: number): void => {
      const next = shiftYmd(selectedSun, deltaDays);
      const nowSun = weekSunOf(localDate());
      if (next > nowSun) return;
      anim = deltaDays < 0 ? 'from-left' : 'from-right';
      selectedSun = next;
      paint();
    };

    const onClick = (e: Event): void => {
      if (Date.now() - lastSwipeAt < 260) {
        e.preventDefault();
        return;
      }
      const t = e.target as HTMLElement;
      const sh = t.closest<HTMLElement>('[data-rv-shift]');
      if (sh) { shiftWeek(Number(sh.dataset.rvShift)); return; }
      if (t.closest('[data-rv-now]')) {
        const nowSun = weekSunOf(localDate());
        if (selectedSun !== nowSun) {
          anim = 'from-right';
          selectedSun = nowSun;
          paint();
        }
        return;
      }
      const rvDay = t.closest<HTMLElement>('[data-rv-day]');
      if (rvDay?.dataset.rvDay) {
        location.hash = `#/?date=${rvDay.dataset.rvDay}`;
      }
    };

    const onTouchStart = (e: TouchEvent): void => {
      if (e.touches.length !== 1) { swipe = null; return; }
      const t = e.touches[0];
      swipe = { id: t.identifier, startX: t.clientX, startY: t.clientY, startT: Date.now(), lastX: t.clientX, locked: null };
    };
    const onTouchMove = (e: TouchEvent): void => {
      if (!swipe) return;
      const t = Array.from(e.touches).find((x) => x.identifier === swipe!.id);
      if (!t) return;
      const dx = t.clientX - swipe.startX;
      const dy = t.clientY - swipe.startY;
      swipe.lastX = t.clientX;
      if (!swipe.locked) {
        if (Math.abs(dx) < 12 && Math.abs(dy) < 12) return;
        swipe.locked = Math.abs(dx) > Math.abs(dy) * 1.3 ? 'x' : 'y';
      }
    };
    const onTouchEnd = (): void => {
      if (!swipe) return;
      const st = swipe;
      swipe = null;
      const dx = st.lastX - st.startX;
      const dt = Math.max(1, Date.now() - st.startT);
      if (st.locked === 'x' && (Math.abs(dx) >= 52 || (Math.abs(dx) >= 28 && Math.abs(dx) / dt > 0.5))) {
        lastSwipeAt = Date.now();
        shiftWeek(dx < 0 ? 7 : -7);
      } else if (st.locked === 'x' && Math.abs(dx) > 12) {
        lastSwipeAt = Date.now();
      }
    };
    const onTouchCancel = (): void => { swipe = null; };

    root.addEventListener('click', onClick);
    root.addEventListener('touchstart', onTouchStart, { passive: true });
    root.addEventListener('touchmove', onTouchMove, { passive: true });
    root.addEventListener('touchend', onTouchEnd, { passive: true });
    root.addEventListener('touchcancel', onTouchCancel, { passive: true });
    const offChips = wireChips(root);
    const offSet = settingsChanged.on(paint);
    const offCal = calendar.changed.on(paint);
    const offLifts = lifts.changed.on(() => void loadData());
    const offMeta = metaSaved.on(() => void loadData());
    paint();
    void loadData();

    return () => {
      dead = true;
      root.removeEventListener('click', onClick);
      root.removeEventListener('touchstart', onTouchStart);
      root.removeEventListener('touchmove', onTouchMove);
      root.removeEventListener('touchend', onTouchEnd);
      root.removeEventListener('touchcancel', onTouchCancel);
      offChips();
      offSet();
      offCal();
      offLifts();
      offMeta();
    };
  });
}
