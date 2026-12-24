import { PR_MAX_REPS, e1rmTrend, exerciseSessions, findPrComparisonClip, repBests, isWorking } from '../../lifts/calc';
import { gymCam } from '../../lifts/gymCam';
import { camsForExercise, DEFAULT_CAM_OPTIONS, normalizeCamList, setPrimaryCam, toggleAssignedCam } from '../../lifts/logic';
import { EQUIP_LABEL, MUSCLE_LABEL } from '../../lifts/muscles';
import { fmtKg, liftSettings, toDisplay } from '../../lifts/settings';
import { lifts } from '../../lifts/store';
import { condenseSets, setText } from '../../lifts/summary';
import { formatCamListSummary, shortCamLabel } from '../../lifts/tape';
import { esc } from '../dom';
import { lineChart } from './charts';
import { LI, actionSheet, clock, confirmSheet, mount, openSheet, relDay, resumeBar, tabBar, toast, wireClock } from './kit';
import { exerciseForm } from './picker';
import { openCompareVideoSheet, playVideo } from './video';

const DAY = 86_400_000;
const RANGES: [string, number][] = [['3M', 90], ['6M', 180], ['1Y', 365], ['All', 0]];

/** Everything about one lift: rep records (1RM-5RM and beyond), est. 1RM trend, clips, history. */
export function exerciseScreen(root: HTMLElement, args: string[]): () => void {
  return mount(() => {
    const exId = args[0];
    let ex = lifts.exercise(exId);
    if (!ex) {
      location.replace('#/strength/exercises');
      return;
    }
    let dead = false;
    let range = 1;
    let more = false;

    const paint = (): void => {
      if (dead) return;
      ex = lifts.exercise(exId)!;
      const unit = liftSettings().unit;
      const hist = exerciseSessions(lifts.finished(), exId);
      const bests = repBests(hist);
      const trend = e1rmTrend(hist, ex);
      const prs = lifts.prs();
      const isTime = ex.type === 'time';
      const row = lifts.row(exId);

      let heaviest = 0;
      let heaviestReps = 0;
      let bestHold = 0;
      for (const { e } of hist) for (const s of e.sets) {
        if (!isWorking(s)) continue;
        if (isTime) bestHold = Math.max(bestHold, s.r ?? 0);
        else if ((s.r ?? 0) >= 1 && ((s.w ?? 0) > heaviest || ((s.w ?? 0) === heaviest && (s.r ?? 0) > heaviestReps))) { heaviest = s.w ?? 0; heaviestReps = s.r ?? 0; }
      }
      const bestE1 = trend.length ? Math.max(...trend.map((t) => t.e1rm)) : 0;

      const recRow = (n: number): string => {
        const b = bests[n];
        const vid = b?.vidId;
        const val = b ? (ex!.type === 'bodyweight' && b.kg === 0 ? 'BW' : `${fmtKg(b.kg)} <small>${unit}</small>`) : '–';
        const dateStr = b ? new Date(b.ms).toLocaleDateString([], { month: 'short', day: 'numeric', year: '2-digit' }) : '';
        return `<div class="rec-row${b ? '' : ' none'}">
          <button class="rec-main" ${b ? `data-sess="${b.sessionId}"` : 'disabled'}>
            <span class="rm">${n}RM</span><b>${val}</b><small>${dateStr}</small>
          </button>
          ${vid && lifts.videos.has(vid) ? `<button class="vmini" data-play="${vid}" aria-label="Play video">${LI.video}</button>` : '<span></span>'}
        </div>`;
      };

      const days = RANGES[range][1];
      const cut = days ? Date.now() - days * DAY : 0;
      const prSessions = new Set(hist.filter(({ e }) => e.sets.some((s) => prs.has(s.id))).map(({ s }) => s.startMs));
      const pts = trend.filter((t) => t.ms >= cut).map((t) => ({ x: t.ms, y: toDisplay(t.e1rm), hi: prSessions.has(t.ms) }));
      const clips = lifts.videosForExercise(exId);
      const cmpLatest = clips[0] ? findPrComparisonClip(lifts.finished(), lifts.videos, clips[0], undefined, ex, unit) : null;
      const sessList = [...hist].reverse().slice(0, 25);

      const rmList = more
        ? [
            ...Array.from({ length: 12 }, (_, i) => i + 1),
            ...Array.from({ length: PR_MAX_REPS - 12 }, (_, i) => i + 13).filter((n) => bests[n] != null && bests[n]!.reps === n),
          ]
        : [1, 2, 3, 4, 5];

      root.innerHTML = `<header class="bar"><button class="icon-btn" data-act="back" aria-label="Back"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M15 5l-7 7 7 7"/></svg></button><h1>${esc(ex.name)}</h1>
          <div class="chips"><button class="icon-btn" data-act="menu" aria-label="More">${LI.more}</button></div></header>
        <main class="page has-tabs">
          <div class="mtags">${ex.primary.map((m) => `<span class="mtag p">${MUSCLE_LABEL[m]}</span>`).join('')}${ex.secondary.map((m) => `<span class="mtag">${MUSCLE_LABEL[m]}</span>`).join('')}<span class="mtag eq">${EQUIP_LABEL[ex.equip]}</span></div>
          <section class="stats four">
            <div><small>${isTime ? 'BEST HOLD' : 'EST 1RM'}</small><b>${isTime ? (bestHold ? `${bestHold}s` : '–') : bestE1 ? Math.round(toDisplay(bestE1)) : '–'}</b></div>
            <div><small>HEAVIEST</small><b>${heaviest ? `${fmtKg(heaviest)}<em>×${heaviestReps}</em>` : isTime ? '–' : hist.length ? 'BW' : '–'}</b></div>
            <div><small>SESSIONS</small><b>${hist.length}</b></div>
            <div><small>LAST</small><b class="sm">${hist.length ? relDay(hist[hist.length - 1].s.startMs) : '–'}</b></div></section>
          ${isTime ? '' : `<section class="card"><div class="card-h"><span>REP RECORDS</span><button class="link" data-act="more">${more ? 'Show less' : 'Show more'}</button></div>
            <div class="recs">${rmList.map((n) => recRow(n)).join('')}</div>
            <p class="hint">Heaviest load for at least that many reps (1RM–${PR_MAX_REPS}RM). Tap a record to open that workout (or play its video).</p></section>
            <section class="card"><div class="card-h"><span>EST 1RM · ${unit.toUpperCase()}</span><div class="seg mini">${RANGES.map(([l], i) => `<button class="${i === range ? 'on' : ''}" data-range="${i}">${l}</button>`).join('')}</div></div>${lineChart(pts)}</section>`}
          ${clips.length ? `<section class="card"><div class="card-h"><span>VIDEOS</span><div class="ex-vid-links">${hist.length >= 2 ? `<a class="link" href="#/strength/compare/exercise/${esc(exId)}">⇄ Compare Sessions</a>` : ''}${cmpLatest ? '<button class="link" data-act="compare">⇄ Video vs PR</button>' : ''}</div></div><div class="vgrid">${clips.map((v) => {
            const set = v.guest ? undefined : lifts.sessions.get(v.sessionId)?.exs.flatMap((x) => x.sets).find((x) => x.id === v.setId);
            const lbl = v.guest ? 'Guest' : set ? setText(set, ex, unit) : (v.fileName ?? '');
            return `<button class="vthumb lg" data-play="${v.id}" style="${v.thumb ? `background-image:url(${v.thumb})` : ''}"><i>▶</i><small>${esc(lbl)} · ${new Date(v.ms).toLocaleDateString([], { month: 'short', day: 'numeric' })}</small></button>`;
          }).join('')}</div></section>` : ''}
          <section class="card"><div class="card-h"><span>HISTORY</span>${!clips.length && hist.length >= 2 ? `<a class="link" href="#/strength/compare/exercise/${esc(exId)}">⇄ Compare Sessions</a>` : ''}</div>${sessList.length ? sessList.map(({ s, e }) => `<a class="ehr" href="#/strength/workout/${s.id}"><b>${new Date(s.startMs).toLocaleDateString([], { month: 'short', day: 'numeric', year: 'numeric' })}</b><span>${esc(condenseSets(e, ex, unit))}</span></a>`).join('') : '<div class="empty">Not logged yet.</div>'}</section>
          <section class="card">
            <div class="line"><span>Rest timer<small>For this exercise</small></span><button class="btn sm" data-act="rest">${clock(row?.restSec ?? liftSettings().restSec)}</button></div>
            <div class="line"><span>Cameras<small>Required · 1+ stations for this lift</small></span><button class="btn sm" data-act="cam">${esc(formatCamListSummary(camsForExercise(ex, row, undefined, gymCam.cameras)))}</button></div>
          </section>
        </main>${resumeBar()}${tabBar('exercises')}`;
    };
    paint();
    if (gymCam.online) {
      void gymCam.syncClipAnalytics().then((r) => {
        if (!dead && r.addedVault > 0) {
          toast(`Synced ${r.addedVault} Lifting Vault clip${r.addedVault === 1 ? '' : 's'}`);
        }
      });
    }
    const offClock = wireClock(root);
    const offStore = lifts.changed.on(paint);

    root.addEventListener('click', async (e) => {
      const t = e.target as HTMLElement;
      const p = t.closest<HTMLElement>('[data-play]');
      if (p) return void (await playVideo(p.dataset.play!));
      const sess = t.closest<HTMLElement>('[data-sess]');
      if (sess) { location.hash = `#/strength/workout/${sess.dataset.sess}`; return; }
      const r = t.closest<HTMLElement>('[data-range]');
      if (r) { range = Number(r.dataset.range); return paint(); }
      const a = t.closest<HTMLElement>('[data-act]')?.dataset.act;
      if (a === 'back') { if (history.length > 1) history.back(); else location.hash = '#/strength/exercises'; return; }
      if (a === 'compare') {
        const list = lifts.videosForExercise(exId);
        if (!list.length) return;
        const m = findPrComparisonClip(lifts.finished(), lifts.videos, list[0], undefined, lifts.exercise(exId), liftSettings().unit);
        if (!m) { toast('Need at least 2 clips for this lift'); return; }
        void openCompareVideoSheet(list[0], m.video, { exName: lifts.exOrStub(exId).name, rightBadge: m.rmLabel });
        return;
      }
      if (a === 'more') { more = !more; return paint(); }
      if (a === 'rest') {
        const opts = [30, 45, 60, 90, 120, 150, 180, 240, 300];
        const k = await actionSheet('Rest timer', opts.map((o) => ({ key: String(o), label: clock(o), on: o === (lifts.row(exId)?.restSec ?? liftSettings().restSec) })));
        if (k) await lifts.saveRow({ ...(lifts.row(exId) ?? { id: exId }), restSec: Number(k) });
        return;
      }
      if (a === 'cam') {
        const curEx = lifts.exercise(exId)!;
        const curRow = lifts.row(exId);
        const allCams: string[] = [...DEFAULT_CAM_OPTIONS];
        for (const c of gymCam.cameras) {
          if (!allCams.some((x) => x.toLowerCase() === c.toLowerCase())) allCams.push(c);
        }
        let selected = camsForExercise(curEx, curRow);
        const sh = openSheet(
          `<h3 class="sh-title">Cameras · ${esc(curEx.name)}</h3>
           <div class="fl">PICK 1 OR MORE STATIONS (REQUIRED)</div>
           <div class="chips-row wrap" id="exCamChips"></div>
           <div id="exCamPriWrap" hidden>
             <div class="fl">PRIMARY CAM <small>REPLAYS FIRST ON TV &amp; PHONE</small></div>
             <div class="chips-row wrap" id="exCamPri"></div>
           </div>
           <button class="btn primary big" type="button" data-cam-save style="margin-top:14px">Save</button>
           <button class="btn big" type="button" data-cam-no>Cancel</button>`,
        );
        const chipsEl = sh.body.querySelector<HTMLElement>('#exCamChips')!;
        const priWrapEl = sh.body.querySelector<HTMLElement>('#exCamPriWrap')!;
        const priEl = sh.body.querySelector<HTMLElement>('#exCamPri')!;
        const saveBtn = sh.body.querySelector<HTMLButtonElement>('[data-cam-save]')!;
        const renderChips = (): void => {
          const primaryCam = selected[0] ?? '';
          chipsEl.innerHTML = allCams
            .map((c) => {
              const on = selected.includes(c);
              const isPri = selected.length > 1 && c === primaryCam;
              return `<button class="fchip${on ? ' on' : ''}" type="button" data-excam="${esc(c)}">${isPri ? '★ ' : ''}${esc(shortCamLabel(c))}</button>`;
            })
            .join('');
          priWrapEl.hidden = selected.length <= 1;
          priEl.innerHTML = selected.length > 1
            ? selected
                .map((c, ci) => `<button class="fchip${ci === 0 ? ' pri' : ''}" type="button" data-expri="${esc(c)}">${ci === 0 ? '★ ' : ''}${esc(shortCamLabel(c))}</button>`)
                .join('')
            : '';
          saveBtn.disabled = selected.length === 0;
        };
        renderChips();
        sh.body.addEventListener('click', async (ev) => {
          const el = ev.target as HTMLElement;
          const btn = el.closest<HTMLElement>('[data-excam]');
          if (btn) {
            const next = toggleAssignedCam(selected, btn.dataset.excam!);
            if (!next) { toast('Select at least 1 camera'); return; }
            selected = next;
            renderChips();
            return;
          }
          const priBtn = el.closest<HTMLElement>('[data-expri]');
          if (priBtn) {
            selected = setPrimaryCam(selected, priBtn.dataset.expri!);
            renderChips();
            return;
          }
          if (el.closest('[data-cam-no]')) { sh.close(); return; }
          if (el.closest('[data-cam-save]')) {
            if (selected.length === 0) return;
            const nextRow = { ...(lifts.row(exId) ?? { id: exId }), cams: normalizeCamList(selected) };
            delete nextRow.camPref;
            await lifts.saveRow(nextRow);
            sh.close();
          }
        });
        return;
      }
      if (a === 'menu') {
        const cur = lifts.exercise(exId)!;
        const k = await actionSheet(cur.name, [
          ...(cur.custom ? [{ key: 'edit', label: 'Edit exercise' }, { key: 'del', label: 'Delete exercise', danger: true }] : [{ key: 'muscles', label: 'Edit muscle mapping', sub: 'Changes how its sets count toward each muscle' }]),
        ]);
        if (k === 'edit' || k === 'muscles') await exerciseForm(cur);
        else if (k === 'del' && (await confirmSheet(`Delete ${cur.name}?`, lifts.isUsed(exId) ? 'It has history, so it is hidden from pickers but past workouts keep it.' : '', 'Delete', true))) {
          await lifts.deleteCustom(exId);
          toast('Exercise deleted');
          location.hash = '#/strength/exercises';
        }
      }
    });
    return () => { dead = true; offClock(); offStore(); };
  });
}
