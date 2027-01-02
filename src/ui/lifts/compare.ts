import { isWorking, type ExSession } from '../../lifts/calc';
import {
  compareExerciseSessions,
  compareWorkouts,
  findBaselineExerciseSession,
  findBaselineWorkoutSession,
  fmtRestMinSec,
  pickDefaultCompareExercise,
  type ExerciseComparison,
  type SessionHrTrace,
  type SetComparisonRow,
} from '../../lifts/compare';
import { gymCam } from '../../lifts/gymCam';
import { fmtKg, liftSettings, toDisplay } from '../../lifts/settings';
import { lifts } from '../../lifts/store';
import { condenseSets, fmtDuration, fmtVolume } from '../../lifts/summary';
import type { ClipRepAnalytics, Exercise, LiftSession } from '../../lifts/types';
import { getMeta, getSamples } from '../../store/db';
import { esc } from '../dom';
import { mount, tabBar, toast, wireClock } from './kit';
import { openCompareVideoSheet } from './video';

type CompareMode = 'lift' | 'workout';
type RepMetric = 'up' | 'cycle';

const fmtShortDate = (ms: number): string =>
  new Date(ms).toLocaleDateString([], { month: 'short', day: 'numeric', ...(new Date(ms).getFullYear() !== new Date().getFullYear() ? { year: '2-digit' } : {}) });

const fmtSigned = (v: number, digits = 0, suffix = ''): string => {
  const s = digits > 0 ? v.toFixed(digits) : String(Math.round(v));
  return `${v > 0 ? '+' : ''}${s}${suffix}`;
};

const fmtSetShort = (loadKg: number, reps: number, ex: Exercise, unit: 'lb' | 'kg'): string => {
  if (ex.type === 'time') return `${reps}s${loadKg > 0 ? ` @ ${fmtKg(loadKg, unit)}` : ''}`;
  if (ex.type === 'bodyweight' && loadKg <= 0.01) return `BW × ${reps}`;
  return `${fmtKg(loadKg, unit)} × ${reps}`;
};

/** Strength Analytics Comparison hub: Single-Lift (set/rep speed & density) + Full-Workout comparisons. */
export function compareScreen(root: HTMLElement, args: string[], query: URLSearchParams): () => void {
  return mount(() => {
    let dead = false;
    let mode: CompareMode = args[0] === 'session' || args[0] === 'workout' ? 'workout' : 'lift';
    let selectedExId: string | null = args[0] === 'exercise' && args[1] ? args[1] : (query.get('ex') || null);
    let liftSessAId: string | null = mode === 'lift' ? (query.get('a') || null) : null;
    let liftSessBId: string | null = mode === 'lift' ? (query.get('b') || null) : null;
    let baselinePreset: 'prev' | 'best' | 'custom' = liftSessBId ? 'custom' : 'prev';

    let wkSessAId: string | null = mode === 'workout' ? (args[1] || query.get('a') || null) : null;
    let wkSessBId: string | null = mode === 'workout' ? (query.get('b') || null) : null;

    let activeSetIdx = 0; // 0-based index into cmp.rows
    let activeRepIdx: number | null = null;
    let repMetric: RepMetric = 'up';
    let lastAutoSetKey = '';
    const hrCache = new Map<string, SessionHrTrace | null>();
    const hrLoading = new Set<string>();

    const ensureHrLoaded = (sessionIds: readonly (string | null | undefined)[]): void => {
      for (const sid of sessionIds) {
        if (!sid || hrCache.has(sid) || hrLoading.has(sid)) continue;
        hrLoading.add(sid);
        void Promise.all([getMeta(sid), getSamples(sid)])
          .then(([meta, samples]) => {
            if (dead) return;
            if (meta && samples.length >= 20 && samples.some((x) => x.hr > 35)) {
              hrCache.set(sid, { startEpochMs: meta.startEpochMs, samples });
              paint();
            } else {
              hrCache.set(sid, null);
            }
          })
          .catch(() => {
            hrCache.set(sid, null);
          })
          .finally(() => {
            hrLoading.delete(sid);
          });
      }
    };

    const activeHrMap = (): Map<string, SessionHrTrace> => {
      const m = new Map<string, SessionHrTrace>();
      for (const [k, v] of hrCache.entries()) {
        if (v) m.set(k, v);
      }
      return m;
    };

    const renderRepChart = (row: SetComparisonRow, cmp: ExerciseComparison): string => {
      const repsA: ClipRepAnalytics[] = row.a?.analytics?.reps ?? [];
      const fallbackRowB = !row.b && row.fallbackVideoB?.analytics?.reps?.length ? row.fallbackVideoB : null;
      const repsB: ClipRepAnalytics[] = row.b?.analytics?.reps ?? fallbackRowB?.analytics?.reps ?? [];
      const maxReps = Math.max(repsA.length, repsB.length);
      if (maxReps === 0) {
        return `<div class="cmp-no-reps">No per-rep clip data for Set ${row.setNum} yet.${gymCam.online ? ' <button class="link" type="button" data-act="sync">Sync clips</button>' : ''}</div>`;
      }

      const valOf = (r?: ClipRepAnalytics): number | null => {
        if (!r) return null;
        return repMetric === 'up' ? (r.upSec > 0 ? r.upSec : r.durSec) : r.durSec;
      };
      const allVals: number[] = [];
      for (let i = 0; i < maxReps; i++) {
        const va = valOf(repsA[i]);
        const vb = valOf(repsB[i]);
        if (va != null) allVals.push(va);
        if (vb != null) allVals.push(vb);
      }
      const scaleMax = Math.max(1.5, ...allVals) * 1.12;
      if (activeRepIdx == null || activeRepIdx >= maxReps) {
        activeRepIdx = maxReps - 1;
      }

      const barsHtml = Array.from({ length: maxReps }, (_, i) => {
        const va = valOf(repsA[i]);
        const vb = valOf(repsB[i]);
        const hA = va != null ? Math.max(14, Math.min(100, Math.round((va / scaleMax) * 100))) : 0;
        const hB = vb != null ? Math.max(14, Math.min(100, Math.round((vb / scaleMax) * 100))) : 0;
        const on = i === activeRepIdx;
        return `<button type="button" class="cmp-rcol${on ? ' on' : ''}" data-rep="${i}">
          <span class="cmp-rval">${va != null ? `${va.toFixed(2)}` : (vb != null ? `${vb.toFixed(2)}` : '–')}</span>
          <span class="cmp-rbars">
            ${va != null ? `<i class="cmp-bar-a" style="height:${hA}%"></i>` : ''}
            ${vb != null ? `<i class="cmp-bar-b" style="height:${hB}%"></i>` : ''}
          </span>
          <span class="cmp-rlbl">R${i + 1}</span>
        </button>`;
      }).join('');

      const selA = repsA[activeRepIdx];
      const selB = repsB[activeRepIdx];
      const detailBits: string[] = [];
      if (selA) {
        detailBits.push(`A: ${selA.upSec.toFixed(2)}s drive${selA.pauseSec >= 0.35 ? ` · ${selA.pauseSec.toFixed(1)}s reset` : ''}`);
      }
      if (selB) {
        detailBits.push(`B: ${selB.upSec.toFixed(2)}s drive${selB.pauseSec >= 0.35 ? ` · ${selB.pauseSec.toFixed(1)}s reset` : ''}`);
      }
      if (selA && selB) {
        const diff = selA.upSec - selB.upSec;
        const cls = diff <= 0.04 ? 'good' : diff >= 0.12 ? 'warn' : 'flat';
        detailBits.push(`<b class="cmp-d ${cls}">${fmtSigned(diff, 2, 's')}</b>`);
      }

      const leftVid = row.a?.video;
      const rightVid = row.b?.video ?? row.fallbackVideoB;
      const canVideo = !!(leftVid && rightVid);
      const uniA = row.a?.analytics?.unilateral;
      const uniB = row.b?.analytics?.unilateral;
      const uniHtml = uniA
        ? `<div class="cmp-uni-row">
            <span>L/R Split (A): <b>Side 1 ${uniA.sideA.avgUpSec?.toFixed(2) ?? '–'}s</b> (${uniA.sideA.reps}) vs <b>Side 2 ${uniA.sideB.avgUpSec?.toFixed(2) ?? '–'}s</b> (${uniA.sideB.reps})</span>
            ${uniB ? `<small>Prev: ${uniB.sideA.avgUpSec?.toFixed(2) ?? '–'}s / ${uniB.sideB.avgUpSec?.toFixed(2) ?? '–'}s</small>` : ''}
          </div>`
        : '';

      const isUnequalLast = activeRepIdx === maxReps - 1 && repsA.length > 0 && repsB.length > 0 && repsA.length !== repsB.length;
      const vidRepAttr = isUnequalLast ? 'last' : String(activeRepIdx ?? 0);
      const vidRepLabel = isUnequalLast ? 'Last' : `R${(activeRepIdx ?? 0) + 1}`;
      const bTag = !row.b && row.fallbackLabelB ? ` vs B ${row.fallbackLabelB}` : '';
      return `<div class="cmp-rep-box">
        <div class="cmp-rep-head">
          <div class="cmp-rep-legend">
            <b>Set ${row.setNum}${esc(bTag)}</b>
            <span><i class="dot-a"></i>${esc(fmtShortDate(cmp.a.startMs))}</span>
            ${cmp.b ? `<span><i class="dot-b"></i>${esc(fmtShortDate(cmp.b.startMs))}</span>` : ''}
          </div>
          <div class="seg mini" role="tablist" aria-label="Rep speed metric">
            <button type="button" class="${repMetric === 'up' ? 'on' : ''}" data-rmet="up">Drive</button>
            <button type="button" class="${repMetric === 'cycle' ? 'on' : ''}" data-rmet="cycle">Cycle</button>
          </div>
        </div>
        <div class="cmp-rep-strip">${barsHtml}</div>
        <div class="cmp-rep-foot">
          <div class="cmp-rep-detail"><b>Rep ${(activeRepIdx ?? 0) + 1}</b> · ${detailBits.join(' · ')}</div>
          ${canVideo ? `<button class="btn sm primary" type="button" data-vidpair="${row.setNum}" data-vidrep="${vidRepAttr}">⇄ Watch ${vidRepLabel}</button>` : ''}
        </div>
        ${uniHtml}
      </div>`;
    };

    const renderLiftMode = (sessions: LiftSession[], unit: 'lb' | 'kg'): { html: string; cmp: ExerciseComparison | null } => {
      const exOf = lifts.exOrStub;
      // Build exercise list of every lift with >=1 finished session (non-time first, then time)
      const histByEx = new Map<string, ExSession[]>();
      for (const s of sessions) {
        for (const e of s.exs) {
          if (!e.sets.some(isWorking)) continue;
          const arr = histByEx.get(e.exId) ?? [];
          if (!arr.some((x) => x.s.id === s.id)) {
            arr.push({ s, e });
            histByEx.set(e.exId, arr);
          }
        }
      }
      const exOptions = [...histByEx.entries()]
        .map(([id, h]) => ({
          id,
          ex: exOf(id),
          hist: h.sort((x, y) => x.s.startMs - y.s.startMs),
          lastMs: h[h.length - 1]?.s.startMs ?? 0,
        }))
        .sort((a, b) => {
          const aTime = a.ex.type === 'time' ? 1 : 0;
          const bTime = b.ex.type === 'time' ? 1 : 0;
          if (aTime !== bTime) return aTime - bTime;
          return b.lastMs - a.lastMs;
        });

      if (!exOptions.length) {
        return { html: '<div class="empty big">Finish a workout first to start comparing sessions.</div>', cmp: null };
      }

      if (!selectedExId || !histByEx.has(selectedExId)) {
        selectedExId = pickDefaultCompareExercise(sessions, lifts.videos, (id) => lifts.exercise(id)) ?? exOptions[0].id;
      }
      const ex = exOf(selectedExId);
      const hist = [...(histByEx.get(selectedExId) ?? [])].sort((a, b) => a.s.startMs - b.s.startMs);
      const histDesc = [...hist].reverse();

      let sessA = hist.find((h) => h.s.id === liftSessAId) ?? hist[hist.length - 1];
      liftSessAId = sessA.s.id;

      let sessB: ExSession | null = null;
      if (hist.length >= 2) {
        if (baselinePreset === 'custom' && liftSessBId && liftSessBId !== sessA.s.id) {
          sessB = hist.find((h) => h.s.id === liftSessBId) ?? null;
        }
        if (!sessB) {
          sessB = findBaselineExerciseSession(hist, sessA.s.id, baselinePreset === 'best' ? 'best' : 'prev', ex);
        }
      }
      liftSessBId = sessB?.s.id ?? null;
      ensureHrLoaded([sessA.s.id, sessB?.s.id]);

      const cmp = compareExerciseSessions({
        exId: selectedExId,
        ex,
        sessionA: sessA,
        sessionB: sessB,
        videos: lifts.videos,
        hrBySession: activeHrMap(),
      });

      // Default activeSetIdx to the highest-index set that has rep analytics when pair changes
      const pairKey = `${selectedExId}|${sessA.s.id}|${sessB?.s.id ?? ''}`;
      if (pairKey !== lastAutoSetKey) {
        lastAutoSetKey = pairKey;
        activeRepIdx = null;
        let bestIdx = 0;
        for (let i = cmp.rows.length - 1; i >= 0; i--) {
          if (cmp.rows[i].a?.analytics?.reps.length) {
            bestIdx = i;
            break;
          }
        }
        activeSetIdx = bestIdx;
      }
      if (activeSetIdx >= cmp.rows.length) activeSetIdx = Math.max(0, cmp.rows.length - 1);

      // Build 4-KPI headline strip
      const volStr = fmtVolume(cmp.a.volumeKg, unit);
      const volDeltaHtml = cmp.deltas.volumePct != null
        ? `<em class="cmp-d ${cmp.deltas.volumePct >= 0 ? 'good' : 'warn'}">${fmtSigned(cmp.deltas.volumePct, 0, '%')}</em>`
        : (cmp.deltas.sets != null ? `<em class="cmp-d ${cmp.deltas.sets >= 0 ? 'good' : 'warn'}">${fmtSigned(cmp.deltas.sets, 0, ' sets')}</em>` : '');

      const topVal = cmp.a.bestE1rmKg != null
        ? `${Math.round(toDisplay(cmp.a.bestE1rmKg))} ${unit}`
        : fmtSetShort(cmp.a.topLoadKg, cmp.a.topReps, ex, unit);
      const e1Delta = cmp.deltas.bestE1rmKg != null ? Math.round(toDisplay(cmp.deltas.bestE1rmKg)) : null;
      const topDeltaHtml = e1Delta != null
        ? `<em class="cmp-d ${e1Delta > 0 ? 'good' : e1Delta < 0 ? 'warn' : 'flat'}">${e1Delta === 0 ? 'Even' : fmtSigned(e1Delta, 0, ` ${unit}`)}</em>`
        : '';

      const driveVal = cmp.a.avgUpSec != null ? `${cmp.a.avgUpSec.toFixed(2)}s` : `${cmp.a.sets} × ${Math.round(cmp.a.totalReps / Math.max(1, cmp.a.sets))}`;
      const driveLbl = cmp.a.avgUpSec != null ? 'AVG DRIVE' : 'WORK SETS';
      const driveDeltaHtml = cmp.deltas.avgUpSec != null
        ? `<em class="cmp-d ${cmp.deltas.avgUpSec <= 0.04 ? 'good' : 'warn'}">${fmtSigned(cmp.deltas.avgUpSec, 2, 's')}</em>`
        : (cmp.a.avgSlowdownPct != null ? `<em class="cmp-d flat">${cmp.a.avgSlowdownPct >= 0 ? '+' : ''}${cmp.a.avgSlowdownPct}% grind</em>` : '');

      const restVal = fmtRestMinSec(cmp.a.avgRestSec);
      const restDeltaHtml = cmp.deltas.avgRestSec != null
        ? `<em class="cmp-d ${cmp.deltas.avgRestSec <= 0 ? 'good' : 'flat'}">${cmp.deltas.avgRestSec <= 0 ? '−' : '+'}${fmtRestMinSec(Math.abs(cmp.deltas.avgRestSec))}</em>`
        : (cmp.a.spanSec != null ? `<em class="cmp-d flat">${Math.round(cmp.a.spanSec / 60)}m span</em>` : '');

      const hrNote = (cmp.a.avgPeakHr != null || cmp.b?.avgPeakHr != null)
        ? `<div class="cmp-hr-note">♥ Peak set HR: <b>${cmp.a.avgPeakHr ?? '–'} bpm</b>${cmp.b?.avgPeakHr != null ? ` vs ${cmp.b.avgPeakHr} bpm` : ''}</div>`
        : '';

      const setPills = cmp.rows.map((r, idx) => {
        const isBonus = !r.b && !!r.a;
        const hasRep = !!(r.a?.analytics?.reps.length || r.b?.analytics?.reps.length);
        return `<button type="button" class="fchip${idx === activeSetIdx ? ' on' : ''}" data-setidx="${idx}">S${r.setNum}${isBonus ? '+' : ''}${hasRep ? '' : ' ·'}</button>`;
      }).join('');

      const activeRow = cmp.rows[activeSetIdx];
      const setTableRows = cmp.rows.map((r) => {
        const cellA = r.a
          ? `<b>${esc(fmtSetShort(r.a.loadKg, r.a.reps, ex, unit))}</b><small>${[
            r.a.analytics?.avgUpSec != null ? `${r.a.analytics.avgUpSec.toFixed(2)}s` : '',
            r.a.analytics?.slowdownPct != null ? `${r.a.analytics.slowdownPct >= 0 ? '+' : ''}${r.a.analytics.slowdownPct}%` : '',
            r.a.restBeforeSec != null ? `${fmtRestMinSec(r.a.restBeforeSec)}` : '',
          ].filter(Boolean).join(' · ') || 'Logged'}</small>`
          : '<b class="mut">–</b>';
        const cellB = r.b
          ? `<b>${esc(fmtSetShort(r.b.loadKg, r.b.reps, ex, unit))}</b><small>${[
            r.b.analytics?.avgUpSec != null ? `${r.b.analytics.avgUpSec.toFixed(2)}s` : '',
            r.b.analytics?.slowdownPct != null ? `${r.b.analytics.slowdownPct >= 0 ? '+' : ''}${r.b.analytics.slowdownPct}%` : '',
            r.b.restBeforeSec != null ? `${fmtRestMinSec(r.b.restBeforeSec)}` : '',
          ].filter(Boolean).join(' · ') || 'Logged'}</small>`
          : (r.fallbackLabelB ? `<b class="mut">Bonus</b><small>vs ${esc(r.fallbackLabelB)}</small>` : '<b class="mut">–</b>');
        const canVid = !!(r.a?.video && (r.b?.video || r.fallbackVideoB));
        return `<div class="cmp-trow${r.setNum - 1 === activeSetIdx ? ' sel' : ''}" data-setidx="${r.setNum - 1}">
          <span class="cmp-ts">S${r.setNum}</span>
          <span class="cmp-tc">${cellA}</span>
          <span class="cmp-tc b">${cellB}</span>
          <span class="cmp-tv">${canVid ? `<button class="btn sm" type="button" data-vidpair="${r.setNum}" aria-label="Compare Set ${r.setNum} videos">⇄</button>` : '<span class="mut">–</span>'}</span>
        </div>`;
      }).join('');

      const html = `
        <section class="card cmp-pickers">
          <div class="cmp-sel-row">
            <label for="cmpExSel">LIFT</label>
            <select id="cmpExSel">
              ${exOptions.map((o) => `<option value="${esc(o.id)}"${o.id === selectedExId ? ' selected' : ''}>${esc(o.ex.name)} (${o.hist.length})</option>`).join('')}
            </select>
          </div>
          <div class="cmp-ab-grid">
            <div class="cmp-sel-col">
              <label for="cmpSessASel">CURRENT (A)</label>
              <select id="cmpSessASel">
                ${histDesc.map((h) => `<option value="${esc(h.s.id)}"${h.s.id === sessA.s.id ? ' selected' : ''}>${esc(fmtShortDate(h.s.startMs))} · ${esc(condenseSets(h.e, ex, unit))}</option>`).join('')}
              </select>
            </div>
            <div class="cmp-sel-col">
              <div class="cmp-sel-hdr">
                <label for="cmpSessBSel">COMPARE VS (B)</label>
                <span class="cmp-preset-pills">
                  <button type="button" class="cmp-mini-p${baselinePreset === 'prev' ? ' on' : ''}" data-preset="prev"${hist.length < 2 ? ' disabled' : ''}>Prev</button>
                  <button type="button" class="cmp-mini-p${baselinePreset === 'best' ? ' on' : ''}" data-preset="best"${hist.length < 2 ? ' disabled' : ''}>Best</button>
                </span>
              </div>
              ${hist.length >= 2 ? `<select id="cmpSessBSel">
                ${histDesc.filter((h) => h.s.id !== sessA.s.id).map((h) => `<option value="${esc(h.s.id)}"${h.s.id === sessB?.s.id ? ' selected' : ''}>${esc(fmtShortDate(h.s.startMs))} · ${esc(condenseSets(h.e, ex, unit))}</option>`).join('')}
              </select>` : '<div class="cmp-one-note">Only 1 session logged yet</div>'}
            </div>
          </div>
        </section>

        <section class="cmp-kpis">
          <div class="cmp-kpi"><small>VOLUME</small><b>${esc(volStr)}</b>${volDeltaHtml}</div>
          <div class="cmp-kpi"><small>${cmp.a.bestE1rmKg != null ? 'EST 1RM' : 'TOP SET'}</small><b>${esc(topVal)}</b>${topDeltaHtml}</div>
          <div class="cmp-kpi"><small>${driveLbl}</small><b>${esc(driveVal)}</b>${driveDeltaHtml}</div>
          <div class="cmp-kpi"><small>AVG REST${cmp.a.restSource === 'clip' ? ' · CLIP' : ''}</small><b>${esc(restVal)}</b>${restDeltaHtml}</div>
        </section>
        ${hrNote}

        <section class="card">
          <div class="card-h">
            <span>REP-BY-REP SPEED</span>
            ${cmp.topPairVideos ? `<button class="link" type="button" data-vidpair="${cmp.topPairVideos.setNum}">⇄ Top Set Video</button>` : ''}
          </div>
          <div class="chips-row">${setPills}</div>
          ${activeRow ? renderRepChart(activeRow, cmp) : ''}
        </section>

        <section class="card">
          <div class="card-h"><span>SET-BY-SET</span><span class="legend">Drive · Grind · Rest</span></div>
          <div class="cmp-thdr"><span>SET</span><span>${esc(fmtShortDate(cmp.a.startMs))}</span><span>${cmp.b ? esc(fmtShortDate(cmp.b.startMs)) : '—'}</span><span>VID</span></div>
          <div class="cmp-table">${setTableRows}</div>
        </section>`;

      return { html, cmp };
    };

    const renderWorkoutMode = (sessions: LiftSession[], unit: 'lb' | 'kg'): { html: string; matched: ExerciseComparison[] } => {
      const doneDesc = [...sessions].sort((a, b) => b.startMs - a.startMs);
      if (!doneDesc.length) {
        return { html: '<div class="empty big">Finish a workout first to compare sessions.</div>', matched: [] };
      }
      const sessA = doneDesc.find((s) => s.id === wkSessAId) ?? doneDesc[0];
      wkSessAId = sessA.id;
      let sessB = wkSessBId && wkSessBId !== sessA.id ? doneDesc.find((s) => s.id === wkSessBId) ?? null : null;
      if (!sessB && doneDesc.length >= 2) {
        sessB = findBaselineWorkoutSession(sessions, sessA);
      }
      wkSessBId = sessB?.id ?? null;
      ensureHrLoaded([sessA.id, sessB?.id]);

      const wk = compareWorkouts({
        sessionA: sessA,
        sessionB: sessB,
        exOf: (id) => lifts.exercise(id),
        exOrStub: lifts.exOrStub,
        videos: lifts.videos,
        hrBySession: activeHrMap(),
      });

      const durDelta = wk.deltas.durationSec != null
        ? `<em class="cmp-d ${wk.deltas.durationSec <= 0 ? 'good' : 'flat'}">${wk.deltas.durationSec <= 0 ? '−' : '+'}${fmtDuration(Math.abs(wk.deltas.durationSec))}</em>`
        : '';
      const setDelta = wk.deltas.sets != null
        ? `<em class="cmp-d ${wk.deltas.sets >= 0 ? 'good' : 'warn'}">${fmtSigned(wk.deltas.sets, 0)}</em>`
        : '';
      const volDelta = wk.deltas.volumePct != null
        ? `<em class="cmp-d ${wk.deltas.volumePct >= 0 ? 'good' : 'warn'}">${fmtSigned(wk.deltas.volumePct, 0, '%')}</em>`
        : '';
      const restDelta = wk.deltas.avgRestSec != null
        ? `<em class="cmp-d ${wk.deltas.avgRestSec <= 0 ? 'good' : 'flat'}">${wk.deltas.avgRestSec <= 0 ? '−' : '+'}${fmtRestMinSec(Math.abs(wk.deltas.avgRestSec))}</em>`
        : '';

      const matchedHtml = wk.matched.map((m) => {
        const seA = sessA.exs.find((x) => x.exId === m.exId)!;
        const seB = sessB?.exs.find((x) => x.exId === m.exId);
        const bits: string[] = [];
        if (m.deltas.volumePct != null) bits.push(`Vol ${fmtSigned(m.deltas.volumePct, 0, '%')}`);
        if (m.a.avgUpSec != null) {
          bits.push(`Drive ${m.a.avgUpSec.toFixed(2)}s${m.deltas.avgUpSec != null ? ` (${fmtSigned(m.deltas.avgUpSec, 2, 's')})` : ''}`);
        }
        if (m.a.avgRestSec != null) {
          bits.push(`Rest ${fmtRestMinSec(m.a.avgRestSec)}`);
        }
        return `<div class="cmp-wk-ex">
          <div class="cmp-wk-top">
            <b>${esc(m.ex.name)}</b>
            <div class="cmp-wk-acts">
              ${m.topPairVideos ? `<button class="btn sm" type="button" data-wkvid="${esc(m.exId)}">⇄ Video</button>` : ''}
              <button class="btn sm primary" type="button" data-drill="${esc(m.exId)}">Reps ›</button>
            </div>
          </div>
          <div class="cmp-wk-lines">
            <div><span class="tag-a">A</span> ${esc(condenseSets(seA, m.ex, unit))}</div>
            ${seB ? `<div><span class="tag-b">B</span> ${esc(condenseSets(seB, m.ex, unit))}</div>` : ''}
          </div>
          ${bits.length ? `<div class="cmp-wk-meta">${esc(bits.join(' · '))}</div>` : ''}
        </div>`;
      }).join('');

      const swapsHtml = (wk.addedInA.length || wk.onlyInB.length)
        ? `<section class="card">
            <div class="card-h"><span>EXERCISE SWAPS</span></div>
            ${wk.addedInA.map((x) => `<div class="cmp-swap"><span class="tag-a">+A</span><b>${esc(x.ex.name)}</b><small>${esc(condenseSets(x.se, x.ex, unit))}</small></div>`).join('')}
            ${wk.onlyInB.map((x) => `<div class="cmp-swap"><span class="tag-b">B only</span><b>${esc(x.ex.name)}</b><small>${esc(condenseSets(x.se, x.ex, unit))}</small></div>`).join('')}
          </section>`
        : '';

      const html = `
        <section class="card cmp-pickers">
          <div class="cmp-ab-grid">
            <div class="cmp-sel-col">
              <label for="cmpWkASel">WORKOUT A</label>
              <select id="cmpWkASel">
                ${doneDesc.slice(0, 60).map((s) => `<option value="${esc(s.id)}"${s.id === sessA.id ? ' selected' : ''}>${esc(fmtShortDate(s.startMs))} · ${esc(s.name)}</option>`).join('')}
              </select>
            </div>
            <div class="cmp-sel-col">
              <div class="cmp-sel-hdr">
                <label for="cmpWkBSel">COMPARE VS (B)</label>
                <button type="button" class="cmp-mini-p" data-act="wk-auto"${doneDesc.length < 2 ? ' disabled' : ''}>Prev Match</button>
              </div>
              ${doneDesc.length >= 2 ? `<select id="cmpWkBSel">
                ${doneDesc.filter((s) => s.id !== sessA.id).slice(0, 60).map((s) => `<option value="${esc(s.id)}"${s.id === sessB?.id ? ' selected' : ''}>${esc(fmtShortDate(s.startMs))} · ${esc(s.name)}</option>`).join('')}
              </select>` : '<div class="cmp-one-note">Only 1 workout logged yet</div>'}
            </div>
          </div>
        </section>

        <section class="cmp-kpis">
          <div class="cmp-kpi"><small>TIME</small><b>${fmtDuration(wk.statsA.durationSec)}</b>${durDelta}</div>
          <div class="cmp-kpi"><small>SETS</small><b>${wk.statsA.sets}</b>${setDelta}</div>
          <div class="cmp-kpi"><small>VOLUME</small><b>${esc(fmtVolume(wk.statsA.volumeKg, unit))}</b>${volDelta}</div>
          <div class="cmp-kpi"><small>AVG REST</small><b>${esc(fmtRestMinSec(wk.avgRestSecA))}</b>${restDelta}</div>
        </section>

        <section class="card">
          <div class="card-h"><span>MATCHED EXERCISES (${wk.matched.length})</span></div>
          ${matchedHtml || '<div class="empty">No overlapping exercises between these two workouts.</div>'}
        </section>
        ${swapsHtml}`;

      return { html, matched: wk.matched };
    };

    let lastLiftCmp: ExerciseComparison | null = null;
    let lastWkMatched: ExerciseComparison[] = [];

    const paint = (): void => {
      if (dead) return;
      const unit = liftSettings().unit;
      const sessions = lifts.finished();
      const body = mode === 'lift' ? renderLiftMode(sessions, unit) : renderWorkoutMode(sessions, unit);
      lastLiftCmp = mode === 'lift' ? (body as { html: string; cmp: ExerciseComparison | null }).cmp : null;
      lastWkMatched = mode === 'workout' ? (body as { html: string; matched: ExerciseComparison[] }).matched : [];

      root.innerHTML = `<header class="bar">
          <button class="icon-btn" data-act="back" aria-label="Back"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M15 5l-7 7 7 7"/></svg></button>
          <h1>Compare</h1>
          <div class="chips">${gymCam.online ? '<button class="icon-btn" data-act="sync" aria-label="Sync clip analytics">↻</button>' : ''}</div>
        </header>
        <main class="page has-tabs">
          <div class="seg" role="tablist" aria-label="Comparison scope">
            <button type="button" class="${mode === 'lift' ? 'on' : ''}" data-mode="lift">By Lift</button>
            <button type="button" class="${mode === 'workout' ? 'on' : ''}" data-mode="workout">Full Workout</button>
          </div>
          ${body.html}
        </main>${tabBar('progress')}`;
    };

    paint();
    if (gymCam.online) {
      void gymCam.syncClipAnalytics();
    }
    const offClock = wireClock(root);
    const offStore = lifts.changed.on(paint);
    const offCam = gymCam.changed.on(paint);

    root.addEventListener('change', (e) => {
      const el = e.target as HTMLSelectElement;
      if (el.id === 'cmpExSel') {
        selectedExId = el.value;
        liftSessAId = null;
        liftSessBId = null;
        baselinePreset = 'prev';
        paint();
      } else if (el.id === 'cmpSessASel') {
        liftSessAId = el.value;
        if (liftSessBId === liftSessAId) {
          liftSessBId = null;
          baselinePreset = 'prev';
        }
        paint();
      } else if (el.id === 'cmpSessBSel') {
        liftSessBId = el.value;
        baselinePreset = 'custom';
        paint();
      } else if (el.id === 'cmpWkASel') {
        wkSessAId = el.value;
        wkSessBId = null;
        paint();
      } else if (el.id === 'cmpWkBSel') {
        wkSessBId = el.value;
        paint();
      }
    });

    root.addEventListener('click', async (e) => {
      const t = e.target as HTMLElement;
      const act = t.closest<HTMLElement>('[data-act]')?.dataset.act;
      if (act === 'back') {
        if (history.length > 1) history.back();
        else location.hash = '#/strength/progress';
        return;
      }
      if (act === 'sync') {
        const res = await gymCam.syncClipAnalytics({ force: true });
        if (res.updated || res.addedVault) {
          toast(`Synced ${res.updated} clip${res.updated === 1 ? '' : 's'}${res.addedVault ? ` + ${res.addedVault} Vault` : ''}`);
        } else {
          toast('Clip analytics up to date');
        }
        paint();
        return;
      }
      if (act === 'wk-auto') {
        wkSessBId = null;
        paint();
        return;
      }
      const modeBtn = t.closest<HTMLElement>('[data-mode]');
      if (modeBtn) {
        const next = modeBtn.dataset.mode === 'workout' ? 'workout' : 'lift';
        if (next !== mode) {
          mode = next;
          paint();
        }
        return;
      }
      const preBtn = t.closest<HTMLElement>('[data-preset]');
      if (preBtn && !preBtn.hasAttribute('disabled')) {
        baselinePreset = preBtn.dataset.preset === 'best' ? 'best' : 'prev';
        liftSessBId = null;
        paint();
        return;
      }
      const rmBtn = t.closest<HTMLElement>('[data-rmet]');
      if (rmBtn) {
        repMetric = rmBtn.dataset.rmet === 'cycle' ? 'cycle' : 'up';
        paint();
        return;
      }
      const repBtn = t.closest<HTMLElement>('[data-rep]');
      if (repBtn) {
        activeRepIdx = Number(repBtn.dataset.rep);
        paint();
        return;
      }
      const vidBtn = t.closest<HTMLElement>('[data-vidpair]');
      if (vidBtn && lastLiftCmp) {
        const setNum = Number(vidBtn.dataset.vidpair);
        const row = lastLiftCmp.rows.find((r) => r.setNum === setNum);
        const left = row?.a?.video;
        const right = row?.b?.video ?? row?.fallbackVideoB;
        if (!left || !right) {
          toast('Need clips on both sets to compare videos');
          return;
        }
        const rawRep = vidBtn.dataset.vidrep;
        const repKeyOpt = rawRep === 'last' || rawRep === 'full' ? { initialRepKey: rawRep } : {};
        const repParam = rawRep != null && rawRep !== 'last' && rawRep !== 'full' ? Number(rawRep) : undefined;
        await openCompareVideoSheet(left, right, {
          exName: lastLiftCmp.ex.name,
          leftSubtitle: `SET ${setNum} · ${fmtShortDate(lastLiftCmp.a.startMs)}`,
          rightBadge: row?.b ? `SET ${setNum}` : (row?.fallbackLabelB ?? 'PRIOR'),
          ...repKeyOpt,
          ...(repParam != null && Number.isFinite(repParam) ? { initialRepIdx: repParam } : {}),
        });
        return;
      }
      const wkVidBtn = t.closest<HTMLElement>('[data-wkvid]');
      if (wkVidBtn) {
        const m = lastWkMatched.find((x) => x.exId === wkVidBtn.dataset.wkvid);
        if (m?.topPairVideos) {
          await openCompareVideoSheet(m.topPairVideos.left, m.topPairVideos.right, {
            exName: m.ex.name,
            leftSubtitle: `SET ${m.topPairVideos.setNum} · ${fmtShortDate(m.a.startMs)}`,
            rightBadge: `SET ${m.topPairVideos.setNum}`,
          });
        }
        return;
      }
      const drillBtn = t.closest<HTMLElement>('[data-drill]');
      if (drillBtn) {
        selectedExId = drillBtn.dataset.drill!;
        liftSessAId = wkSessAId;
        liftSessBId = wkSessBId;
        baselinePreset = wkSessBId ? 'custom' : 'prev';
        mode = 'lift';
        paint();
        return;
      }
      const setBtn = t.closest<HTMLElement>('[data-setidx]');
      if (setBtn) {
        const nextIdx = Number(setBtn.dataset.setidx);
        if (Number.isFinite(nextIdx) && nextIdx !== activeSetIdx) {
          activeSetIdx = nextIdx;
          activeRepIdx = null;
          paint();
        }
      }
    });

    return () => {
      dead = true;
      offClock();
      offStore();
      offCam();
    };
  });
}
