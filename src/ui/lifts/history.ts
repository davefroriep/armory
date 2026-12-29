import { sessionStats, dayKey } from '../../lifts/calc';
import { liftSettings, fmtKg } from '../../lifts/settings';
import { lifts } from '../../lifts/store';
import { condenseSets, fmtDuration, fmtVolume, sessionPRs } from '../../lifts/summary';
import { startWorkout } from './train';
import { getMeta, getSamples } from '../../store/db';
import { hrSummary } from '../../lifts/intervals';
import { updateFinishedDuration } from '../../lifts/intervals';
import type { LiftSession } from '../../lifts/types';
import { esc } from '../dom';
import { openShareCard, openShareHighlightsSheet, sessionHasShareableClips, sessionRow, stat } from './cards';
import { LI, actionSheet, confirmSheet, mount, resumeBar, tabBar, toast, wireClock } from './kit';
import { openEditTimeSheet } from './timeSheet';
import { openSetVideoSheet, playVideo } from './video';

/** Month grid with a dot on every day you trained, then the list. */
export function historyScreen(root: HTMLElement): () => void {
  return mount(() => {
    let dead = false;
    const now = new Date();
    let y = now.getFullYear();
    let m = now.getMonth();
    let sel: string | null = null;

    const paint = (): void => {
      if (dead) return;
      const allLifts = lifts.finished();
      type HistEntry = { startMs: number; kind: 'lift'; s: LiftSession };
      const all: HistEntry[] = allLifts
        .map((s) => ({ startMs: s.startMs, kind: 'lift' as const, s }))
        .sort((a, b) => b.startMs - a.startMs);
      const byDay = new Map<string, HistEntry[]>();
      for (const entry of all) {
        const k = dayKey(entry.startMs);
        byDay.set(k, [...(byDay.get(k) ?? []), entry]);
      }
      const first = new Date(y, m, 1);
      const lead = (first.getDay() + 6) % 7;
      const days = new Date(y, m + 1, 0).getDate();
      const today = dayKey(Date.now());
      let cells = '';
      for (let i = 0; i < lead; i++) cells += '<i></i>';
      for (let d = 1; d <= days; d++) {
        const k = `${y}-${String(m + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
        const n = byDay.get(k)?.length ?? 0;
        cells += `<button class="cal-d${n ? ' has' : ''}${k === today ? ' today' : ''}${k === sel ? ' sel' : ''}" data-day="${k}" ${n ? '' : 'disabled'}>${d}${n ? '<u></u>' : ''}</button>`;
      }
      const inMonth = all.filter((entry) => { const d = new Date(entry.startMs); return d.getFullYear() === y && d.getMonth() === m; });
      const list = sel ? byDay.get(sel) ?? [] : all;
      let html = '';
      let lastMonth = '';
      for (const entry of list) {
        const mk = new Date(entry.startMs).toLocaleDateString([], { month: 'long', year: 'numeric' });
        if (!sel && mk !== lastMonth) { html += `<h2 class="sec">${mk.toUpperCase()}</h2>`; lastMonth = mk; }
        html += sessionRow(entry.s);
      }
      root.innerHTML = `<header class="bar"><a class="icon-btn" href="#/strength" aria-label="Back"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M15 5l-7 7 7 7"/></svg></a><h1>Strength History</h1></header>
        <main class="page has-tabs">
          <section class="card cal-month">
            <div class="cm-h"><button class="stp" data-nav="-1" aria-label="Previous month">‹</button><b>${new Date(y, m, 1).toLocaleDateString([], { month: 'long', year: 'numeric' })}</b><button class="stp" data-nav="1" aria-label="Next month">›</button></div>
            <div class="cm-dow"><span>M</span><span>T</span><span>W</span><span>T</span><span>F</span><span>S</span><span>S</span></div>
            <div class="cm-grid">${cells}</div>
            <div class="cm-f">${inMonth.length} workout${inMonth.length === 1 ? '' : 's'} this month${sel ? ` · <button class="link" data-clear>Show all</button>` : ''}</div>
          </section>
          ${html || '<div class="empty big">No workouts yet.<br>Finish one and it lands here.</div>'}
        </main>${resumeBar()}${tabBar('history')}`;
    };
    paint();
    const offClock = wireClock(root);
    const offStore = lifts.changed.on(paint);
    root.addEventListener('click', (e) => {
      const t = e.target as HTMLElement;
      const nav = t.closest<HTMLElement>('[data-nav]');
      if (nav) { m += Number(nav.dataset.nav); if (m < 0) { m = 11; y--; } if (m > 11) { m = 0; y++; } sel = null; return paint(); }
      const d = t.closest<HTMLElement>('[data-day]');
      if (d && !d.hasAttribute('disabled')) { sel = sel === d.dataset.day ? null : d.dataset.day!; return paint(); }
      if (t.closest('[data-clear]')) { sel = null; paint(); }
    });
    return () => { dead = true; offClock(); offStore(); };
  });
}

function fmtStrengthDateHeader(ms: number): string {
  const d = new Date(ms);
  const datePart = d.toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' });
  const timePart = d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  return `${datePart} · ${timePart}`;
}

/** One finished workout: every set, PRs, videos, share, edit, repeat, delete. */
export function workoutScreen(root: HTMLElement, args: string[]): () => void {
  return mount(() => {
    let currentId = args[0];
    let dead = false;
    let gen = 0;
    let loadedHr: { avg: number; max: number; kcal?: number | null } | null | undefined;
    let slideAnim: '' | 'slide-l' | 'slide-r' = '';

    const orderedFinished = (): LiftSession[] => [...lifts.finished()].sort((a, b) => b.startMs - a.startMs);

    const switchByDelta = (delta: number): void => {
      const list = orderedFinished();
      const idx = list.findIndex((x) => x.id === currentId);
      if (idx < 0) return;
      const nextIdx = idx + delta;
      if (nextIdx < 0 || nextIdx >= list.length) return;
      currentId = list[nextIdx].id;
      loadedHr = undefined;
      slideAnim = delta > 0 ? 'slide-l' : 'slide-r';
      try {
        history.replaceState(null, '', `#/strength/workout/${currentId}`);
      } catch {
        // ignore history errors in sandboxed frames
      }
      window.scrollTo(0, 0);
      paint();
    };

    const paint = (): void => {
      if (dead) return;
      const s = lifts.sessions.get(currentId);
      if (!s || s.status !== 'done') {
        location.replace('#/strength/history');
        return;
      }
      const myGen = ++gen;
      const unit = liftSettings().unit;
      const st = sessionStats(s, lifts.exOrStub);
      const prs = lifts.prs();
      const pr = sessionPRs(s, prs);
      const list = orderedFinished();
      const curIdx = list.findIndex((x) => x.id === s.id);
      const hasPrev = curIdx > 0;
      const hasNext = curIdx >= 0 && curIdx < list.length - 1;
      const countLabel = list.length > 1 ? `${curIdx + 1} / ${list.length} · Swipe cards` : '1 / 1';

      const exHtml = s.exs.map((e) => {
        const ex = lifts.exOrStub(e.exId);
        let n = 0;
        const rows = e.sets.map((set) => {
          const label = set.kind === 'w' ? 'W' : set.kind === 'd' ? 'D' : set.kind === 'f' ? 'F' : String(++n);
          const h = prs.get(set.id);
          const w = ex.type === 'bodyweight' ? (set.w ? `+${fmtKg(set.w)}` : 'BW') : ex.type === 'time' ? (set.w ? fmtKg(set.w) : '–') : fmtKg(set.w ?? 0);
          const vid = (set.vids ?? []).find((id0) => lifts.videos.has(id0));
          const camBtn = vid
            ? `<button class="vmini" data-play="${vid}" data-set="${e.uid}:${set.id}" aria-label="Play video">${LI.video}</button>`
            : `<button class="vmini empty" data-findvid="${e.uid}:${set.id}" aria-label="Find or attach clip">${LI.video}</button>`;
          return `<div class="wrow k-${set.kind}"><span class="snum">${label}</span><span class="wv">${w} <small>${ex.type === 'time' ? '' : unit}</small></span><span class="wr">× ${set.r ?? 0}${ex.type === 'time' ? 's' : ''}</span>
            <span class="wx">${set.rpe ? `<em>@${set.rpe}</em>` : ''}${h ? `<em class="prpill">★ ${h.n}RM</em>` : ''}</span><span class="wcam">${camBtn}</span></div>`;
        }).join('');
        return `<section class="card wex"><div class="wex-h"><a href="#/strength/exercise/${e.exId}"><b>${esc(ex.name)}</b></a><small>${esc(condenseSets(e, ex, unit))}</small></div>${rows}</section>`;
      }).join('');

      const deckCls = slideAnim ? `wk-card-deck ${slideAnim}` : 'wk-card-deck';
      slideAnim = '';

      root.innerHTML = `<header class="bar"><a class="icon-btn" href="#/strength/history" aria-label="Back"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M15 5l-7 7 7 7"/></svg></a><h1>Strength History</h1>
          <div class="chips"><button class="icon-btn" data-act="share" aria-label="Share">${LI.share}</button><button class="icon-btn" data-act="menu" aria-label="More">${LI.more}</button></div></header>
        <main class="page wk-detail">
          <div class="wk-datebar" aria-label="Browse workouts">
            <button class="wk-nav-btn" type="button" data-wk-step="-1" aria-label="Newer workout" ${hasPrev ? '' : 'disabled'}>‹</button>
            <div class="wk-datebar-mid">
              <b class="wk-db-title">${esc(s.name)}</b>
              <span class="wk-db-date">${esc(fmtStrengthDateHeader(s.startMs))}</span>
              <small class="wk-db-meta">${esc(countLabel)}</small>
            </div>
            <button class="wk-nav-btn" type="button" data-wk-step="1" aria-label="Older workout" ${hasNext ? '' : 'disabled'}>›</button>
          </div>
          <div class="${deckCls}">
            <section class="stats four"><button class="stat-btn" type="button" data-act="edittime" aria-label="Edit workout duration"><small>TIME ✎</small><b>${fmtDuration(st.durationSec)}</b></button>${stat('SETS', String(st.sets))}${stat('VOLUME', fmtVolume(st.volumeKg, unit).replace(` ${unit}`, ''))}${stat('PRs', String(pr.count))}</section>
            <div id="hrline"></div>
            ${s.note ? `<section class="card"><p class="note-p">${esc(s.note)}</p></section>` : ''}
            ${exHtml}
            <a class="btn primary big" href="#/strength/compare/session/${esc(s.id)}">⇄ Compare vs Previous</a>
            <button class="btn big" data-act="repeat">Do this workout again</button>
            <a class="btn big" href="#/strength/session/${s.id}">Edit sets</a>
          </div>
        </main>`;

      void (async () => {
        const [meta, samples] = await Promise.all([getMeta(s.id), getSamples(s.id)]);
        if (dead || myGen !== gen) return;
        const el = root.querySelector('#hrline');
        if (!meta) { loadedHr = null; return; }
        const hr = hrSummary(meta, samples);
        loadedHr = hr.has ? { avg: hr.avg, max: hr.max, kcal: hr.kcal } : null;
        if (!el) return;
        const bits = [
          hr.has ? `♥ avg ${Math.round(hr.avg)} · max ${Math.round(hr.max)}` : '',
          hr.kcal ? `~${hr.kcal} kcal` : '',
          s.rpe ? `effort ${s.rpe}/10` : '',
          meta.activityId ? `<a class="link" target="_blank" rel="noopener" href="https://intervals.icu/activities/${esc(meta.activityId)}">Intervals.icu ↗</a>` : meta.upload === 'pending' ? 'upload pending' : '',
        ].filter(Boolean);
        if (bits.length) el.innerHTML = `<div class="hrline">${bits.join(' · ')}</div>`;
      })();
    };
    paint();
    const offStore = lifts.changed.on(paint);

    let swipeStartX = 0;
    let swipeStartY = 0;
    let swipeActive = false;
    const onTouchStart = (e: TouchEvent): void => {
      if (dead || e.touches.length !== 1) {
        swipeActive = false;
        return;
      }
      const target = e.target as HTMLElement | null;
      if (target?.closest('input, textarea, select, .lmodal, .modal')) {
        swipeActive = false;
        return;
      }
      swipeStartX = e.touches[0].clientX;
      swipeStartY = e.touches[0].clientY;
      swipeActive = true;
    };
    const onTouchEnd = (e: TouchEvent): void => {
      if (dead || !swipeActive || e.changedTouches.length !== 1) return;
      swipeActive = false;
      const dx = e.changedTouches[0].clientX - swipeStartX;
      const dy = e.changedTouches[0].clientY - swipeStartY;
      if (Math.abs(dx) > 56 && Math.abs(dx) > Math.abs(dy) * 1.4) {
        switchByDelta(dx < 0 ? 1 : -1);
      }
    };
    root.addEventListener('touchstart', onTouchStart, { passive: true });
    root.addEventListener('touchend', onTouchEnd, { passive: true });

    const editTime = async (sess: LiftSession): Promise<void> => {
      const nextSec = await openEditTimeSheet(sess, { initialSec: sessionStats(sess, lifts.exOrStub).durationSec });
      if (nextSec != null && (await updateFinishedDuration(sess.id, nextSec))) {
        toast(`Workout time set to ${fmtDuration(nextSec)}`);
      }
    };

    const onClick = async (e: Event): Promise<void> => {
      const t = e.target as HTMLElement;
      const stepBtn = t.closest<HTMLButtonElement>('[data-wk-step]');
      if (stepBtn && !stepBtn.disabled) {
        switchByDelta(Number(stepBtn.dataset.wkStep));
        return;
      }
      const s = lifts.sessions.get(currentId);
      if (!s) return;
      const findTarget = (key?: string) => {
        if (!key) return undefined;
        const [exUid, setId] = key.split(':');
        const se = s.exs.find((x) => x.uid === exUid);
        const set = se?.sets.find((x) => x.id === setId);
        if (!se || !set) return undefined;
        let wn = 0;
        let sl = '';
        for (const x of se.sets) {
          if (x.kind !== 'w') wn++;
          if (x.id === set.id) sl = x.kind === 'w' ? 'Warmup' : x.kind === 'd' ? `Drop ${wn}` : x.kind === 'f' ? `Failure ${wn}` : `Set ${wn}`;
        }
        return { target: { session: s, se, set }, setLabel: sl };
      };
      const p = t.closest<HTMLElement>('[data-play]');
      if (p) return void (await playVideo(p.dataset.play!, findTarget(p.dataset.set)));
      const fv = t.closest<HTMLElement>('[data-findvid]');
      if (fv) {
        const ctx = findTarget(fv.dataset.findvid);
        if (ctx) {
          await openSetVideoSheet(ctx.target, ctx.setLabel);
          paint();
        }
        return;
      }
      const a = t.closest<HTMLElement>('[data-act]')?.dataset.act;
      if (a === 'edittime') return void (await editTime(s));
      if (a === 'share') {
        if (sessionHasShareableClips(s)) {
          const pick = await actionSheet('Share workout', [
            { key: 'highlights', label: 'Video highlights page', sub: 'Full clips · Top sets or selected clips' },
            { key: 'peek', label: 'Rep peek', sub: '1–3 rep sample per exercise · Fast load' },
            { key: 'card', label: 'Lift card image', sub: 'PNG summary card' },
          ]);
          if (pick === 'highlights') return void (await openShareHighlightsSheet(s, { mode: 'highlights' }));
          if (pick === 'peek') return void (await openShareHighlightsSheet(s, { mode: 'peek' }));
          if (pick === 'card') return void (await openShareCard(s, loadedHr));
          return;
        }
        return void (await openShareCard(s, loadedHr));
      }
      if (a === 'repeat') {
        const r = s.routineId ? lifts.routines.get(s.routineId) : undefined;
        if (r) return void (await startWorkout({ name: r.name, routine: r }));
        const items = s.exs.map((x) => ({
          exId: x.exId,
          sets: Math.max(1, x.sets.filter((z) => z.kind !== 'w').length),
          ...(x.ss ? { ss: true } : {}),
          ...(x.rx ? { rx: x.rx } : {}),
        }));
        return void (await startWorkout({ name: s.name, items }));
      }
      if (a === 'menu') {
        const k = await actionSheet(s.name, [
          { key: 'time', label: 'Edit workout time' },
          { key: 'edit', label: 'Edit sets' },
          { key: 'del', label: 'Delete workout', danger: true },
        ]);
        if (k === 'time') await editTime(s);
        if (k === 'edit') location.hash = `#/strength/session/${s.id}`;
        if (k === 'del' && (await confirmSheet('Delete workout?', 'Removes it from History and its videos from this phone. The Intervals.icu activity stays.', 'Delete', true))) {
          await lifts.deleteSession(s.id);
          toast('Workout deleted');
          location.hash = '#/strength/history';
        }
      }
    };
    root.addEventListener('click', onClick);
    return () => {
      dead = true;
      gen++;
      offStore();
      root.removeEventListener('touchstart', onTouchStart);
      root.removeEventListener('touchend', onTouchEnd);
      root.removeEventListener('click', onClick);
    };
  });
}
