import {
  classifyLocalModality,
  computeModalityPrs,
  computeModalityWeekly,
  computeProgramProgressions,
  extractSampleMetrics,
  mergeCardioHistory,
  trendMetricForRecord,
  type AnalyticsModality,
  type CardioSessionRecord,
  type ModalityPrTile,
  type ProgramProgressionRow,
  type SampleMetrics,
} from '../domain/cardioAnalytics';
import { M_PER_MILE, fmtPace } from '../domain/gps';
import { fmtDur } from '../domain/programs';
import { fetchFullActivities, hasKey, type IntervalsActivityFull } from '../intervals/api';
import { shareImage } from '../lifts/share';
import { allMeta, getSamples, metaSaved } from '../store/db';
import { getSettings } from '../store/settings';
import type { WorkoutMeta } from '../types';
import { revFooter, topbar, wireChips } from './chrome';
import { ICON, esc, hms } from './dom';
import { barChart, lineChart } from './lifts/charts';
import { LI, openSheet, toast } from './lifts/kit';

export const MODALITY_LABEL: Record<AnalyticsModality, string> = {
  airbike: 'AirBike',
  spin: 'Spin Bike',
  treadmill: 'Run',
  ruck: 'Ruck',
};

export const MODALITY_BASE_HASH: Record<AnalyticsModality, string> = {
  airbike: '#/airbike',
  spin: '#/spin',
  treadmill: '#/treadmill',
  ruck: '#/strength/hr',
};

const MODALITY_ACCENT: Record<AnalyticsModality, string> = {
  airbike: '#1e9bff',
  spin: '#22c55e',
  treadmill: '#38bdf8',
  ruck: '#f59e0b',
};

const CACHE_KEY = 'armory.intervals.analytics.v1';
const CACHE_TTL_MS = 5 * 60 * 1000;
const sampleMetricsCache = new Map<string, SampleMetrics>();
metaSaved.on((m) => { sampleMetricsCache.delete(m.id); });

interface CachedIntervals {
  fetchedAt: number;
  activities: IntervalsActivityFull[];
}

function readIntervalsCache(): CachedIntervals {
  if (typeof localStorage === 'undefined') return { fetchedAt: 0, activities: [] };
  try {
    const raw = localStorage.getItem(CACHE_KEY);
    if (!raw) return { fetchedAt: 0, activities: [] };
    const p = JSON.parse(raw) as Partial<CachedIntervals>;
    if (!Array.isArray(p.activities)) return { fetchedAt: 0, activities: [] };
    return { fetchedAt: Number(p.fetchedAt) || 0, activities: p.activities };
  } catch {
    return { fetchedAt: 0, activities: [] };
  }
}

function writeIntervalsCache(activities: IntervalsActivityFull[]): void {
  if (typeof localStorage === 'undefined') return;
  try {
    localStorage.setItem(CACHE_KEY, JSON.stringify({ fetchedAt: Date.now(), activities }));
  } catch {
    // ignore storage quota
  }
}

const ymdOffset = (days: number): string => {
  const d = new Date();
  d.setDate(d.getDate() + days);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
};

export function cardioTabBar(modality: AnalyticsModality, active: 'train' | 'history' | 'progress'): string {
  const base = MODALITY_BASE_HASH[modality];
  const tabs: [typeof active, string, string, string][] = [
    ['train', 'Train', base, ICON[modality]],
    ['history', 'History', `${base}/history`, LI.history],
    ['progress', 'Progress', `${base}/progress`, LI.progress],
  ];
  return `<nav class="ctabs">${tabs.map(([id, label, href, ico]) =>
    `<a href="${href}" class="${id === active ? 'on' : ''}">${ico}<span>${label}</span></a>`).join('')}</nav>`;
}

async function enrichLocalSampleMetrics(metas: readonly WorkoutMeta[], hrMax: number): Promise<Map<string, SampleMetrics>> {
  const out = new Map<string, SampleMetrics>();
  const missing: WorkoutMeta[] = [];
  for (const m of metas) {
    if (m.status !== 'saved' || !classifyLocalModality(m)) continue;
    const hit = sampleMetricsCache.get(m.id);
    if (hit) out.set(m.id, hit);
    else missing.push(m);
  }
  const chunkSize = 8;
  for (let i = 0; i < missing.length; i += chunkSize) {
    const chunk = missing.slice(i, i + chunkSize);
    await Promise.all(chunk.map(async (m) => {
      try {
        const samps = await getSamples(m.id);
        if (samps.length) {
          const metrics = extractSampleMetrics(samps, hrMax);
          sampleMetricsCache.set(m.id, metrics);
          out.set(m.id, metrics);
        }
      } catch {
        // ignore unreadable sample record
      }
    }));
  }
  return out;
}

function loadMergedStream(
  modality: AnalyticsModality,
  onUpdate: (records: CardioSessionRecord[], syncing: boolean) => void,
  isDead: () => boolean,
): void {
  const hrMax = getSettings().hrMax || 186;
  const cached = readIntervalsCache();

  void (async () => {
    const metas = await allMeta();
    if (isDead()) return;
    const smMap = await enrichLocalSampleMetrics(metas, hrMax);
    if (isDead()) return;

    const initial = mergeCardioHistory({
      localMetas: metas,
      sampleMetricsById: smMap,
      intervalsActivities: cached.activities,
      hrMax,
    }).filter((r) => r.modality === modality);

    const shouldSync = hasKey() && Date.now() - cached.fetchedAt > CACHE_TTL_MS;
    onUpdate(initial, shouldSync);

    if (!shouldSync) return;
    try {
      const fresh = await fetchFullActivities('2020-01-01', ymdOffset(1));
      if (isDead()) return;
      writeIntervalsCache(fresh);
      const merged = mergeCardioHistory({
        localMetas: metas,
        sampleMetricsById: smMap,
        intervalsActivities: fresh,
        hrMax,
      }).filter((r) => r.modality === modality);
      onUpdate(merged, false);
    } catch {
      if (!isDead()) onUpdate(initial, false);
    }
  })();
}

function formatRecordSub(r: CardioSessionRecord): string {
  const dateStr = new Date(r.startEpochMs).toLocaleDateString([], { month: 'short', day: 'numeric', year: 'numeric' });
  const durStr = hms(r.seconds);
  const parts: string[] = [dateStr, durStr];
  if (r.modality === 'airbike' || r.modality === 'spin') {
    if (r.avgW != null) parts.push(`${r.avgW} W`);
    if (r.maxRpm != null) parts.push(`${r.maxRpm} max RPM`);
    if (r.maxHr != null) parts.push(`${r.maxHr} max bpm`);
  } else if (r.modality === 'treadmill') {
    if (r.distanceM != null) parts.push(`${(r.distanceM / M_PER_MILE).toFixed(2)} mi`);
    if (r.paceSecPerMi != null) parts.push(`${fmtPace(r.paceSecPerMi)}/mi`);
    if (r.avgHr != null) parts.push(`${r.avgHr} bpm`);
  } else {
    if (r.packLb != null) parts.push(`${r.packLb} lb`);
    if (r.distanceM != null) parts.push(`${(r.distanceM / M_PER_MILE).toFixed(2)} mi`);
    if (r.paceSecPerMi != null) parts.push(`${fmtPace(r.paceSecPerMi)}/mi`);
    if (r.vertFt != null && r.vertFt > 0) parts.push(`+${r.vertFt} ft`);
  }
  return parts.join(' · ');
}

function openSessionDetail(r: CardioSessionRecord): void {
  if (r.localId) {
    if (r.modality === 'ruck') {
      location.hash = `#/strength/hr/w/${r.localId}`;
      return;
    }
    if (r.modality === 'airbike' || r.modality === 'spin' || r.modality === 'treadmill') {
      location.hash = `#/${r.modality}/w/${r.localId}`;
      return;
    }
  }
  const dateTxt = new Date(r.startEpochMs).toLocaleString([], { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
  const cells: [string, string][] = [
    ['DURATION', hms(r.seconds)],
    ...(r.distanceM != null ? [['DISTANCE', `${(r.distanceM / M_PER_MILE).toFixed(2)} mi`] as [string, string]] : []),
    ...(r.paceSecPerMi != null ? [['AVG PACE', `${fmtPace(r.paceSecPerMi)}/mi`] as [string, string]] : []),
    ...(r.avgW != null ? [['AVG WATTS', `${r.avgW} W`] as [string, string]] : []),
    ...(r.maxW != null ? [['MAX WATTS', `${r.maxW} W`] as [string, string]] : []),
    ...(r.maxRpm != null ? [['MAX RPM', `${r.maxRpm}`] as [string, string]] : []),
    ...(r.avgHr != null ? [['AVG HR', `${r.avgHr} bpm`] as [string, string]] : []),
    ...(r.maxHr != null ? [['MAX HR', `${r.maxHr} bpm`] as [string, string]] : []),
    ...(r.z5Sec != null && r.z5Sec > 0 ? [['Z5 BANK', fmtDur(r.z5Sec)] as [string, string]] : []),
    ...(r.packLb != null ? [['PACK', `${r.packLb} lb`] as [string, string]] : []),
    ...(r.vertFt != null && r.vertFt > 0 ? [['VERT GAIN', `+${r.vertFt} ft`] as [string, string]] : []),
    ...(r.kcal != null ? [['KCAL', `${r.kcal}`] as [string, string]] : []),
  ];
  const gridHtml = cells.slice(0, 6).map(([k, v]) => `<div><small>${k}</small><b>${esc(v)}</b></div>`).join('');
  const sh = openSheet(`
    <h3 class="sh-title">${esc(r.name)}</h3>
    <p class="hint" style="margin:0">${esc(dateTxt)}${r.source === 'intervals' ? ' · Intervals.icu' : ''}</p>
    <div class="stats three flat">${gridHtml}</div>
    ${r.notes ? `<p class="hint" style="word-break:break-word">${esc(r.notes)}</p>` : ''}
    <button class="btn primary big" type="button" data-close>Done</button>
  `);
  sh.body.querySelector('[data-close]')?.addEventListener('click', () => sh.close());
}

/** Unified History screen for AirBike, Spin Bike, Run, and Ruck. */
export function cardioHistoryScreen(root: HTMLElement, modality: AnalyticsModality): () => void {
  let dead = false;
  let records: CardioSessionRecord[] = [];
  let syncing = true;
  let filterKey = 'all';

  const paint = (): void => {
    if (dead) return;
    const progMap = new Map<string, string>();
    for (const r of records) {
      if (!progMap.has(r.programKey)) progMap.set(r.programKey, r.programLabel);
    }
    if (filterKey !== 'all' && !progMap.has(filterKey)) filterKey = 'all';

    const shown = filterKey === 'all' ? records : records.filter((r) => r.programKey === filterKey);
    const pillsHtml = progMap.size > 1
      ? `<div class="cp-filters">
          <button type="button" class="cp-pill${filterKey === 'all' ? ' on' : ''}" data-filter="all">All (${records.length})</button>
          ${[...progMap.entries()].map(([k, lbl]) =>
            `<button type="button" class="cp-pill${filterKey === k ? ' on' : ''}" data-filter="${esc(k)}">${esc(lbl)}</button>`).join('')}
        </div>`
      : '';

    const listHtml = shown.length
      ? `<section class="card cal">${shown.map((r) => {
          const icoKey = r.modality;
          const badge = r.source === 'intervals' ? '<span class="cp-badge">Intervals</span>' : '';
          return `<div class="cal-item">
            <button type="button" class="cal-link cp-sess-btn" data-rec="${esc(r.key)}">
              <span class="cal-ico ${icoKey}">${ICON[icoKey]}</span>
              <span class="cal-txt"><b>${esc(r.name)}${badge}</b><small>${esc(formatRecordSub(r))}</small></span>
              <span class="chev">›</span>
            </button>
          </div>`;
        }).join('')}</section>`
      : `<div class="empty big">${syncing ? 'Loading workouts…' : `No ${MODALITY_LABEL[modality]} workouts logged yet.`}</div>`;

    root.innerHTML = `${topbar({ back: MODALITY_BASE_HASH[modality], title: `${MODALITY_LABEL[modality]} History`, bike: false, room: false, cog: false })}
      <main class="page has-tabs">
        ${pillsHtml}
        ${syncing && records.length ? '<p class="hint c" style="margin:0">Syncing Intervals.icu…</p>' : ''}
        ${listHtml}
        ${revFooter()}
      </main>
      ${cardioTabBar(modality, 'history')}`;
  };

  paint();
  loadMergedStream(modality, (recs, isSync) => {
    records = recs;
    syncing = isSync;
    paint();
  }, () => dead);

  const onClick = (e: Event): void => {
    const t = e.target as HTMLElement;
    const fBtn = t.closest<HTMLElement>('[data-filter]');
    if (fBtn) {
      filterKey = fBtn.dataset.filter ?? 'all';
      paint();
      return;
    }
    const rBtn = t.closest<HTMLElement>('[data-rec]');
    if (rBtn) {
      const rec = records.find((x) => x.key === rBtn.dataset.rec);
      if (rec) openSessionDetail(rec);
    }
  };

  root.addEventListener('click', onClick);
  const offChips = wireChips(root);
  return () => {
    dead = true;
    root.removeEventListener('click', onClick);
    offChips();
  };
}

function drawProgressShareCard(
  ctx: CanvasRenderingContext2D,
  modality: AnalyticsModality,
  prs: readonly ModalityPrTile[],
  progs: readonly ProgramProgressionRow[],
  totalCount: number,
): void {
  const W = 1080;
  const H = 1350;
  const accent = MODALITY_ACCENT[modality];

  ctx.fillStyle = '#0b0e12';
  ctx.fillRect(0, 0, W, H);

  // Subtle top accent glow
  const grad = ctx.createRadialGradient(540, 120, 40, 540, 120, 640);
  grad.addColorStop(0, `${accent}30`);
  grad.addColorStop(1, 'transparent');
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, W, 520);

  // Brand + title
  ctx.fillStyle = '#8a94a3';
  ctx.font = '800 26px system-ui, sans-serif';
  ctx.fillText('ARMORY FIT · ANALYTICS', 72, 102);

  ctx.fillStyle = '#ffffff';
  ctx.font = '900 64px system-ui, sans-serif';
  ctx.fillText(`${MODALITY_LABEL[modality]} Progress`, 72, 174);

  ctx.fillStyle = accent;
  ctx.font = '700 28px system-ui, sans-serif';
  ctx.fillText(`${totalCount} tracked ${totalCount === 1 ? 'session' : 'sessions'} · ${new Date().toLocaleDateString([], { month: 'short', day: 'numeric', year: 'numeric' })}`, 72, 222);

  // PR section header
  ctx.fillStyle = '#8a94a3';
  ctx.font = '800 24px system-ui, sans-serif';
  ctx.fillText('ALL-TIME RECORDS', 72, 294);

  const cols = 2;
  const gap = 24;
  const cardW = (W - 144 - gap) / cols;
  const cardH = 148;
  prs.slice(0, 6).forEach((pr, idx) => {
    const col = idx % cols;
    const row = Math.floor(idx / cols);
    const x = 72 + col * (cardW + gap);
    const y = 320 + row * (cardH + 20);
    ctx.fillStyle = '#141920';
    ctx.beginPath();
    ctx.roundRect(x, y, cardW, cardH, 24);
    ctx.fill();
    ctx.strokeStyle = '#232a33';
    ctx.lineWidth = 2;
    ctx.stroke();

    ctx.fillStyle = '#8a94a3';
    ctx.font = '800 21px system-ui, sans-serif';
    ctx.fillText(pr.label, x + 28, y + 42);

    ctx.fillStyle = '#ffffff';
    ctx.font = '900 48px system-ui, sans-serif';
    ctx.fillText(pr.value, x + 28, y + 98);

    ctx.fillStyle = '#94a3b8';
    ctx.font = '600 21px system-ui, sans-serif';
    ctx.fillText(pr.sub.slice(0, 32), x + 28, y + 130);
  });

  // Same-workout progression
  const progTop = 852;
  ctx.fillStyle = '#8a94a3';
  ctx.font = '800 24px system-ui, sans-serif';
  ctx.fillText('BY WORKOUT PROGRESSION', 72, progTop);

  progs.slice(0, 4).forEach((pg, idx) => {
    const y = progTop + 26 + idx * 96;
    ctx.fillStyle = '#141920';
    ctx.beginPath();
    ctx.roundRect(72, y, W - 144, 82, 20);
    ctx.fill();

    ctx.fillStyle = '#ffffff';
    ctx.font = '800 27px system-ui, sans-serif';
    ctx.fillText(pg.label, 98, y + 36);

    ctx.fillStyle = '#94a3b8';
    ctx.font = '600 22px system-ui, sans-serif';
    ctx.fillText(`${pg.count}× · ${pg.primaryText}`, 98, y + 66);

    if (pg.deltaText) {
      ctx.fillStyle = accent;
      ctx.font = '800 24px system-ui, sans-serif';
      ctx.textAlign = 'right';
      ctx.fillText(pg.deltaText, W - 98, y + 50);
      ctx.textAlign = 'left';
    }
  });
}

async function openModalityProgressShareCard(
  modality: AnalyticsModality,
  prs: readonly ModalityPrTile[],
  progs: readonly ProgramProgressionRow[],
  totalCount: number,
): Promise<void> {
  const sh = openSheet(`<h3 class="sh-title">${esc(MODALITY_LABEL[modality])} Progress Card</h3>
    <div class="sc-wrap"><canvas class="sc-cvs" width="1080" height="1350" aria-label="Progress share card"></canvas></div>
    <button class="btn primary big" data-share>Share</button>
    <button class="btn big" data-ok>Close</button>`);
  const cvs = sh.body.querySelector<HTMLCanvasElement>('.sc-cvs')!;
  cvs.style.aspectRatio = '1080 / 1350';
  const ctx = cvs.getContext('2d');
  if (ctx) drawProgressShareCard(ctx, modality, prs, progs, totalCount);
  sh.body.querySelector('[data-ok]')?.addEventListener('click', () => sh.close());
  const btn = sh.body.querySelector<HTMLButtonElement>('[data-share]')!;
  btn.addEventListener('click', async () => {
    btn.disabled = true;
    try {
      const blob = await new Promise<Blob>((resolve, reject) =>
        cvs.toBlob((b) => (b ? resolve(b) : reject(new Error('Canvas encode failed'))), 'image/png'));
      const r = await shareImage(blob, `armory-${modality}-progress.png`, `${MODALITY_LABEL[modality]} Progress · Armory Fit`);
      if (r === 'saved') toast('Card saved to downloads');
    } catch (e) {
      if ((e as Error).name !== 'AbortError') toast('Could not share the card');
    } finally {
      if (document.body.contains(sh.el)) btn.disabled = false;
    }
  });
}

function openProgramDrilldown(row: ProgramProgressionRow, modality: AnalyticsModality): void {
  const chrono = [...row.sessions].sort((a, b) => a.startEpochMs - b.startEpochMs);
  let bestY = -Infinity;
  const rawPts = chrono.map((r) => {
    const m = trendMetricForRecord(r, modality);
    if (m && m.y > bestY) bestY = m.y;
    return m ? { r, m } : null;
  }).filter((x): x is NonNullable<typeof x> => !!x);

  const pts = rawPts.map(({ r, m }) => ({
    x: r.startEpochMs,
    y: m.y,
    hi: m.y === bestY,
  }));
  const chartHtml = pts.length >= 2
    ? lineChart(pts, { fmtY: rawPts[0].m.fmt })
    : '<div class="empty">Complete this workout twice to chart your trend.</div>';

  const sessHtml = row.sessions.map((r) => `
    <button type="button" class="lrow cp-sess-btn" data-rec="${esc(r.key)}">
      <span class="lr-main">
        <b>${esc(new Date(r.startEpochMs).toLocaleDateString([], { month: 'short', day: 'numeric', year: 'numeric' }))}</b>
        <small>${esc(formatRecordSub(r))}</small>
      </span>
      <span class="chev">›</span>
    </button>
  `).join('');

  const sh = openSheet(`
    <h3 class="sh-title">${esc(row.label)}</h3>
    <p class="hint" style="margin:0">${row.count} ${row.count === 1 ? 'session' : 'sessions'} · same-workout comparison</p>
    ${chartHtml}
    <div class="cp-drill-list">${sessHtml}</div>
    <button class="btn primary big" type="button" data-close>Done</button>
  `);
  sh.body.querySelector('[data-close]')?.addEventListener('click', () => sh.close());
  sh.body.addEventListener('click', (e) => {
    const btn = (e.target as HTMLElement).closest<HTMLElement>('[data-rec]');
    if (!btn) return;
    const hit = row.sessions.find((s) => s.key === btn.dataset.rec);
    if (hit) {
      sh.close();
      openSessionDetail(hit);
    }
  });
}

/** Unified Progress screen for AirBike, Spin Bike, Run, and Ruck. */
export function cardioProgressScreen(root: HTMLElement, modality: AnalyticsModality): () => void {
  let dead = false;
  let records: CardioSessionRecord[] = [];
  let syncing = true;
  let wkOffset = 0;

  const paint = (): void => {
    if (dead) return;
    const wk = computeModalityWeekly(records, modality, wkOffset);
    const prs = computeModalityPrs(records, modality);
    const progs = computeProgramProgressions(records, modality);

    const prsHtml = `<section class="card">
      <div class="card-h"><span>ALL-TIME RECORDS</span><span>${records.length} ${records.length === 1 ? 'session' : 'sessions'}</span></div>
      <div class="cp-prs">${prs.map((t) =>
        `<button type="button" class="cp-pr" data-pr="${esc(t.recordKey ?? '')}" ${t.recordKey ? '' : 'disabled'}>
          <small>${esc(t.label)}</small>
          <b>${esc(t.value)}</b>
          <em>${esc(t.sub)}</em>
        </button>`).join('')}</div>
    </section>`;

    const progsHtml = progs.length
      ? `<section class="card">
          <div class="card-h"><span>BY WORKOUT PROGRESSION</span><span>tap to inspect</span></div>
          ${progs.map((pg) => `<button type="button" class="lrow cp-prog-btn" data-prog="${esc(pg.programKey)}">
            <span class="lr-main">
              <b>${esc(pg.label)}</b>
              <small>${pg.count}× · ${esc(pg.primaryText)}</small>
            </span>
            <span class="lr-e1">${pg.deltaText ? `<span class="cp-delta">${esc(pg.deltaText)}</span>` : ''}</span>
            <span class="chev">›</span>
          </button>`).join('')}
        </section>`
      : '';

    root.innerHTML = `${topbar({ back: MODALITY_BASE_HASH[modality], title: `${MODALITY_LABEL[modality]} Progress`, bike: false, room: false, cog: false, share: records.length > 0 })}
      <main class="page has-tabs">
        ${syncing && !records.length ? '<div class="empty big">Loading analytics…</div>' : `
          <section class="card">
            <div class="cm-h">
              <button class="stp" data-wk="-1" aria-label="Previous week">‹</button>
              <b>${esc(wk.weekLabel)}</b>
              <button class="stp" data-wk="1" aria-label="Next week" ${wkOffset >= 0 ? 'disabled' : ''}>›</button>
            </div>
            <div class="stats three flat">
              <div><small>SESSIONS</small><b>${wk.sessionsCount}</b></div>
              <div><small>TIME</small><b>${fmtDur(wk.totalSec)}</b></div>
              <div><small>${esc(wk.stat3Label)}</small><b>${esc(wk.stat3Value)}</b></div>
            </div>
          </section>
          <section class="card">
            <div class="card-h"><span>SESSIONS PER WEEK</span></div>
            ${barChart(wk.bars)}
          </section>
          ${prsHtml}
          ${progsHtml}
          ${records.length ? '' : `<div class="empty big">Nothing to chart yet.<br>Complete your first ${esc(MODALITY_LABEL[modality])} workout to see PRs &amp; trends.</div>`}
        `}
        ${revFooter()}
      </main>
      ${cardioTabBar(modality, 'progress')}`;
  };

  paint();
  loadMergedStream(modality, (recs, isSync) => {
    records = recs;
    syncing = isSync;
    paint();
  }, () => dead);

  const onClick = (e: Event): void => {
    const t = e.target as HTMLElement;
    const wkBtn = t.closest<HTMLElement>('[data-wk]');
    if (wkBtn && !wkBtn.hasAttribute('disabled')) {
      wkOffset = Math.min(0, wkOffset + Number(wkBtn.dataset.wk));
      paint();
      return;
    }
    if (t.closest('[data-act="share"]')) {
      const prs = computeModalityPrs(records, modality);
      const progs = computeProgramProgressions(records, modality);
      void openModalityProgressShareCard(modality, prs, progs, records.length);
      return;
    }
    const prBtn = t.closest<HTMLElement>('[data-pr]');
    if (prBtn && prBtn.dataset.pr) {
      const rec = records.find((r) => r.key === prBtn.dataset.pr);
      if (rec) openSessionDetail(rec);
      return;
    }
    const progBtn = t.closest<HTMLElement>('[data-prog]');
    if (progBtn && progBtn.dataset.prog) {
      const progs = computeProgramProgressions(records, modality);
      const hit = progs.find((p) => p.programKey === progBtn.dataset.prog);
      if (hit) openProgramDrilldown(hit, modality);
    }
  };

  root.addEventListener('click', onClick);
  const offChips = wireChips(root);
  return () => {
    dead = true;
    root.removeEventListener('click', onClick);
    offChips();
  };
}
