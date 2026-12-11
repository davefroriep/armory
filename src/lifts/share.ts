import { isNative } from '../native/service';
import { getSettings } from '../store/settings';
import { DEFAULT_HR_MAX, hrZone, ZONE_COLOR } from '../ui/hr';
import { isWorking, sessionStats, setVolumeKg, type ExOf, type PRHit } from './calc';
import { fmtDuration, fmtVolume, sessionPRs, setText, shortLine, topSet } from './summary';
import { fmtNum, liftSettings, toDisplay, type Unit } from './settings';
import { lifts } from './store';
import type { RepCycleInfo, SuggestedRepWindow } from './gymCam';
import type { Exercise, LiftSession, LiftSet, VideoMeta } from './types';

export type ShareHighlightPreset = 'top' | 'work' | 'all';

export interface ShareHighlightAngle {
  videoId: string;
  camera: string;
  lanUrl: string;
  fileName: string;
  thumb: string;
  durationSec: number;
  bytes: number;
  trimStartSec?: number;
  trimEndSec?: number;
  hasAudio?: boolean;
}

export interface ShareHighlightClip {
  key: string;
  exUid: string;
  exId: string;
  exType?: Exercise['type'];
  loggedReps?: number;
  setId: string;
  videoId: string;
  thumb: string;
  camera?: string;
  trimStartSec?: number;
  trimEndSec?: number;
  angles: ShareHighlightAngle[];
  exName: string;
  subLabel: string;
  loadLabel: string;
  rpe?: string;
  prLabel?: string;
  lanUrl: string;
  fileName: string;
  durationSec: number;
  bytes: number;
  isTop: boolean;
  isWork: boolean;
  selected: boolean;
}

function formatLoadPill(set: LiftSet, ex: Exercise | undefined, unit: Unit): string {
  const w = toDisplay(set.w ?? 0, unit);
  if (ex?.type === 'time') return w ? `${fmtNum(w)} ${unit} × ${set.r ?? 0}s` : `${set.r ?? 0}s`;
  if (ex?.type === 'bodyweight') return `${w ? `+${fmtNum(w)} ${unit}` : 'BW'} × ${set.r ?? 0}`;
  return `${fmtNum(w)} ${unit} × ${set.r ?? 0}`;
}

function effectiveClipDurationSec(v: VideoMeta): number {
  const tStart = typeof v.trimStartSec === 'number' && Number.isFinite(v.trimStartSec) && v.trimStartSec > 0 ? v.trimStartSec : 0;
  const tEnd = typeof v.trimEndSec === 'number' && Number.isFinite(v.trimEndSec) && v.trimEndSec > tStart + 0.25 ? v.trimEndSec : null;
  if (tEnd != null) return Math.max(1, Math.round(tEnd - tStart));
  return Math.max(1, Math.round(v.durationSec || 30));
}

function shareableVideosForSet(set: LiftSet, videos: Map<string, VideoMeta>): ShareHighlightAngle[] {
  const seen = new Set<string>();
  const primary: ShareHighlightAngle[] = [];
  const secondary: ShareHighlightAngle[] = [];
  for (const vid of set.vids ?? []) {
    if (!vid || seen.has(vid)) continue;
    const m = videos.get(vid);
    if (!m || (!m.lanUrl && !(m.source === 'gymcam' && m.fileName))) continue;
    seen.add(vid);
    const angle: ShareHighlightAngle = {
      videoId: m.id,
      camera: (m.camera || '').trim() || `Angle ${primary.length + secondary.length + 1}`,
      lanUrl: m.lanUrl || '',
      fileName: m.fileName || '',
      thumb: m.thumb || '',
      durationSec: effectiveClipDurationSec(m),
      bytes: Number(m.bytes || 0),
      ...(typeof m.trimStartSec === 'number' && Number.isFinite(m.trimStartSec) && m.trimStartSec > 0 ? { trimStartSec: m.trimStartSec } : {}),
      ...(typeof m.trimEndSec === 'number' && Number.isFinite(m.trimEndSec) && m.trimEndSec > 0 ? { trimEndSec: m.trimEndSec } : {}),
      ...(m.hasAudio !== undefined ? { hasAudio: m.hasAudio } : {}),
    };
    if (m.source === 'gymcam' && m.lanUrl) primary.push(angle);
    else secondary.push(angle);
  }
  return [...primary, ...secondary];
}

/** Honest duration-based share bundle size estimate in MB. */
export function estimateShareMb(clips: Pick<ShareHighlightClip, 'durationSec'>[], includeAudio: boolean): number {
  const mbPerSec = includeAudio ? 0.13 : 0.11;
  return clips.reduce((sum, c) => sum + Math.max(1, c.durationSec) * mbPerSec, 0);
}

/** Build a local-date unique share slug so concurrent or custom shares never overwrite older links. */
export function buildUniqueShareSlug(
  title: string,
  startMs: number,
  mode: 'highlights' | 'peek' = 'highlights',
  randHex?: string,
): string {
  const d = new Date(startMs || Date.now());
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  const base = (title || 'workout')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-|-$/g, '')
    .slice(0, 36) || 'workout';
  const suffix = (randHex || Math.random().toString(36).slice(2, 6).padEnd(4, '0'))
    .toLowerCase()
    .replace(/[^a-z0-9]/g, '0')
    .slice(0, 6);
  const modeSeg = mode === 'peek' ? '-peek' : '';
  return `${base}-${y}-${m}-${day}${modeSeg}-${suffix}`;
}

/** Collect every shareable filmed set in session order with preset-driven default selection. */
export function selectHighlightClips(
  s: LiftSession,
  preset: ShareHighlightPreset,
  args?: {
    unit?: Unit;
    exOf?: ExOf;
    prs?: Map<string, PRHit>;
    videos?: Map<string, VideoMeta>;
  },
): ShareHighlightClip[] {
  const unit = args?.unit ?? liftSettings().unit;
  const exOf = args?.exOf ?? lifts.exOrStub;
  const prs = args?.prs ?? lifts.prs();
  const videos = args?.videos ?? lifts.videos;
  const out: ShareHighlightClip[] = [];

  for (const se of s.exs) {
    const ex = exOf(se.exId);
    const filmed = se.sets
      .map((set, idx) => ({ set, idx, angles: shareableVideosForSet(set, videos) }))
      .filter((x) => x.angles.length > 0 && x.set.done);
    if (!filmed.length) continue;

    const totalWork = se.sets.filter((x) => x.kind !== 'w').length;
    const unfilmedTop = topSet(se, ex);
    let topId = filmed.find((x) => x.set.id === unfilmedTop?.id)?.set.id ?? '';
    if (!topId) {
      const workFilmed = filmed.filter((x) => x.set.kind !== 'w');
      const pool = workFilmed.length ? workFilmed : filmed;
      const best = pool.reduce((a, b) => {
        if (ex?.type === 'time') return (b.set.r ?? 0) > (a.set.r ?? 0) ? b : a;
        const aw = a.set.w ?? 0;
        const bw = b.set.w ?? 0;
        if (bw !== aw) return bw > aw ? b : a;
        return (b.set.r ?? 0) > (a.set.r ?? 0) ? b : a;
      });
      topId = best.set.id;
    }

    let workIdx = 0;
    for (let i = 0; i < se.sets.length; i++) {
      const set = se.sets[i];
      if (set.kind !== 'w') workIdx++;
      const entry = filmed.find((x) => x.set.id === set.id);
      if (!entry) continue;
      const lead = entry.angles[0];
      const isWork = set.kind !== 'w';
      const isTop = set.id === topId;
      const baseLbl = set.kind === 'w'
        ? 'Warm-up'
        : set.kind === 'd'
          ? `Set ${workIdx} / ${totalWork} · Drop`
          : set.kind === 'f'
            ? `Set ${workIdx} / ${totalWork} · Failure`
            : `Set ${workIdx} / ${Math.max(workIdx, totalWork)}`;
      const subLabel = isTop ? `${baseLbl} · Top Set` : baseLbl;
      const pr = prs.get(set.id);
      const selected = preset === 'all' ? true : preset === 'work' ? isWork : isTop;
      out.push({
        key: `${se.uid}:${set.id}`,
        exUid: se.uid,
        exId: se.exId,
        ...(ex?.type ? { exType: ex.type } : {}),
        ...(typeof set.r === 'number' && Number.isFinite(set.r) && set.r > 0 ? { loggedReps: set.r } : {}),
        setId: set.id,
        videoId: lead.videoId,
        thumb: lead.thumb,
        camera: lead.camera,
        ...(lead.trimStartSec != null ? { trimStartSec: lead.trimStartSec } : {}),
        ...(lead.trimEndSec != null ? { trimEndSec: lead.trimEndSec } : {}),
        angles: entry.angles,
        exName: ex?.name || se.exId,
        subLabel,
        loadLabel: formatLoadPill(set, ex, unit),
        ...(set.rpe ? { rpe: String(set.rpe) } : {}),
        ...(pr ? { prLabel: `${pr.n}RM` } : {}),
        lanUrl: lead.lanUrl,
        fileName: lead.fileName,
        durationSec: lead.durationSec,
        bytes: lead.bytes,
        isTop,
        isWork,
        selected,
      });
    }
  }
  return out;
}

export interface LiftShareHr {
  avg: number;
  max: number;
  kcal?: number | null;
}

export interface LiftShareRow {
  num: string;
  name: string;
  summary: string;
  detail: string;
  prLabel?: string;
}

export interface LiftShareModel {
  title: string;
  dateLabel: string;
  timeLabel: string;
  unit: Unit;
  sets: number;
  reps: number;
  exercises: number;
  volumeVal: string;
  durationLabel: string;
  prCount: number;
  rpe: number | null;
  hr: LiftShareHr | null;
  hrMax: number;
  rows: LiftShareRow[];
  extraCount: number;
}

const W = 1080;
const PAD = 72;
const BLUE = '#1e9bff';
const ACCENT = '#38bdf8';
const MUT = '#8a94a3';
const MAX_CARD_ROWS = 12;

const font = (w: number, px: number): string =>
  `${w} ${px}px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif`;

function roundRectPath(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number): void {
  const rad = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  if (typeof ctx.roundRect === 'function') {
    ctx.roundRect(x, y, w, h, rad);
    return;
  }
  ctx.moveTo(x + rad, y);
  ctx.arcTo(x + w, y, x + w, y + h, rad);
  ctx.arcTo(x + w, y + h, x, y + h, rad);
  ctx.arcTo(x, y + h, x, y, rad);
  ctx.arcTo(x, y, x + w, y, rad);
  ctx.closePath();
}

function trunc(ctx: CanvasRenderingContext2D, text: string, max: number): string {
  if (max <= 0) return '…';
  if (ctx.measureText(text).width <= max) return text;
  let lo = 0;
  let hi = text.length;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (ctx.measureText(text.slice(0, mid) + '…').width <= max) lo = mid;
    else hi = mid - 1;
  }
  return text.slice(0, Math.max(1, lo)) + '…';
}

function fitFontSize(
  ctx: CanvasRenderingContext2D,
  text: string,
  weight: number,
  maxPx: number,
  minPx: number,
  maxWidth: number,
): number {
  for (let px = maxPx; px >= minPx; px -= 2) {
    ctx.font = font(weight, px);
    if (ctx.measureText(text).width <= maxWidth) return px;
  }
  ctx.font = font(weight, minPx);
  return minPx;
}

/** Zone color for a given HR relative to hrMax, matching Armory Fit HR zone colors. */
export function hrZoneColor(hr: number, hrMax: number): string {
  const safeMax = hrMax > 0 ? hrMax : DEFAULT_HR_MAX;
  return ZONE_COLOR[hrZone(hr, safeMax).z] || MUT;
}

function drawDualZoneHr(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  avg: number,
  max: number,
  hrMax: number,
  maxPx: number,
  minPx: number,
  maxWidth: number,
): void {
  const avgTxt = String(avg);
  const sepTxt = ' / ';
  const maxTxt = String(max);
  const px = fitFontSize(ctx, `${avgTxt}${sepTxt}${maxTxt}`, 800, maxPx, minPx, maxWidth);
  ctx.font = font(800, px);
  let cx = x;
  ctx.fillStyle = hrZoneColor(avg, hrMax);
  ctx.fillText(avgTxt, cx, y);
  cx += ctx.measureText(avgTxt).width;
  ctx.fillStyle = '#64748b';
  ctx.fillText(sepTxt, cx, y);
  cx += ctx.measureText(sepTxt).width;
  ctx.fillStyle = hrZoneColor(max, hrMax);
  ctx.fillText(maxTxt, cx, y);
}

/** Build the pure data model for the strength lift share card. */
export function buildLiftShareModel(
  s: LiftSession,
  args?: {
    unit?: Unit;
    exOf?: ExOf;
    prs?: Map<string, PRHit>;
    hr?: LiftShareHr | null;
    hrMax?: number;
  },
): LiftShareModel {
  const unit = args?.unit ?? liftSettings().unit;
  const exOf = args?.exOf ?? lifts.exOrStub;
  const prsMap = args?.prs ?? lifts.prs();
  const hrMax = args?.hrMax && args.hrMax > 0 ? args.hrMax : (getSettings().hrMax || DEFAULT_HR_MAX);
  const st = sessionStats(s, exOf);
  const prs = sessionPRs(s, prsMap);
  const d = new Date(s.startMs);
  const dateLabel = d.toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' });
  const timeLabel = d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  const durationLabel = fmtDuration(st.durationSec).replace(' min', 'm');
  const volumeVal = fmtVolume(st.volumeKg, unit).replace(` ${unit}`, '');

  const hr = args?.hr && args.hr.avg > 0 && args.hr.max > 0
    ? {
        avg: Math.round(args.hr.avg),
        max: Math.round(args.hr.max),
        ...(args.hr.kcal != null && args.hr.kcal > 0 ? { kcal: Math.round(args.hr.kcal) } : {}),
      }
    : null;

  const workExs = s.exs.filter((e) => e.sets.some(isWorking));
  const shown = workExs.slice(0, MAX_CARD_ROWS);
  const extraCount = Math.max(0, workExs.length - shown.length);

  const rows: LiftShareRow[] = shown.map((e, i) => {
    const ex = exOf(e.exId);
    const workSets = e.sets.filter(isWorking);
    const nSets = workSets.length;
    const setWord = nSets === 1 ? 'set' : 'sets';
    const exReps = ex?.type === 'time' ? 0 : workSets.reduce((sum, x) => sum + (x.r ?? 0), 0);
    const exVolKg = workSets.reduce((sum, x) => sum + setVolumeKg(x, ex, s.bwKg), 0);
    const exVolDisp = Math.round(toDisplay(exVolKg, unit)).toLocaleString('en-US');
    const summary = shortLine(e, ex, unit);
    const pr = prs.byEx.get(e.uid);
    const allSame = workSets.every((x) => (x.w ?? 0) === (workSets[0].w ?? 0) && x.r === workSets[0].r);
    const top = topSet(e, ex);

    let detail: string;
    if (ex?.type === 'time') {
      const totalSec = workSets.reduce((sum, x) => sum + (x.r ?? 0), 0);
      detail = `${nSets} ${setWord} · ${totalSec}s total`;
    } else if (ex?.type === 'bodyweight') {
      detail = !allSame && top && !summary.includes('top ')
        ? `${nSets} ${setWord} · ${exReps} reps · top ${setText(top, ex, unit)}`
        : `${nSets} ${setWord} · ${exReps} reps`;
    } else if (!allSame && top && !summary.includes('top ')) {
      detail = `Top ${setText(top, ex, unit)} ${unit} · ${exVolDisp} ${unit}`;
    } else if (exVolKg > 0) {
      detail = `${nSets} ${setWord} · ${exReps} reps · ${exVolDisp} ${unit}`;
    } else {
      detail = `${nSets} ${setWord} · ${exReps} reps`;
    }

    return {
      num: String(i + 1).padStart(2, '0'),
      name: ex?.name ?? e.exId,
      summary,
      detail,
      ...(pr ? { prLabel: `${pr.n}RM` } : {}),
    };
  });

  return {
    title: s.name || 'Strength Workout',
    dateLabel,
    timeLabel,
    unit,
    sets: st.sets,
    reps: st.reps,
    exercises: st.exercises,
    volumeVal,
    durationLabel,
    prCount: prs.count,
    rpe: s.rpe ?? null,
    hr,
    hrMax,
    rows,
    extraCount,
  };
}

function rowHeightForCount(n: number): number {
  if (n <= 7) return 96;
  if (n <= 9) return 88;
  return 80;
}

/** Content-fitted height for a 1080px-wide lift card so short sessions have zero dead void. */
export function computeLiftCardHeight(m: LiftShareModel): number {
  const panelY = 444;
  const panelHeaderH = 66;
  const rowH = rowHeightForCount(m.rows.length);
  const rowCount = Math.max(1, m.rows.length);
  const extraH = m.extraCount > 0 ? 52 : 0;
  const panelH = panelHeaderH + rowCount * rowH + extraH + 14;
  const footY = panelY + panelH + 46;
  return footY + 38;
}

/** Draw the 1080px-wide strength share card directly onto any 2D canvas context. */
export function drawShareCard(ctx: CanvasRenderingContext2D, m: LiftShareModel): void {
  const H = computeLiftCardHeight(m);

  // Rich dark background + soft radial glow matching cardio cards
  const bg = ctx.createLinearGradient(0, 0, 0, H);
  bg.addColorStop(0, '#0e1826');
  bg.addColorStop(0.5, '#070c13');
  bg.addColorStop(1, '#04070b');
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, W, H);

  const glow = ctx.createRadialGradient(210, 110, 10, 210, 110, 520);
  glow.addColorStop(0, 'rgba(30,155,255,0.14)');
  glow.addColorStop(1, 'rgba(0,0,0,0)');
  ctx.fillStyle = glow;
  ctx.fillRect(0, 0, W, Math.min(H, 520));

  ctx.fillStyle = BLUE;
  ctx.fillRect(0, 0, W, 6);

  // Header brand + date
  ctx.textBaseline = 'alphabetic';
  ctx.textAlign = 'left';
  ctx.fillStyle = '#fff';
  ctx.font = font(900, 38);
  ctx.fillText('ARMORY', PAD, 88);
  const aw = ctx.measureText('ARMORY').width;
  ctx.fillStyle = BLUE;
  ctx.fillText('FIT', PAD + aw + 10, 88);

  ctx.fillStyle = MUT;
  ctx.font = font(600, 30);
  ctx.textAlign = 'right';
  ctx.fillText(m.dateLabel, W - PAD, 88);
  ctx.textAlign = 'left';

  // STRENGTH pill + session meta strip
  const badge = 'STRENGTH';
  ctx.font = font(800, 22);
  const bw = ctx.measureText(badge).width + 32;
  ctx.fillStyle = 'rgba(30,155,255,0.16)';
  ctx.strokeStyle = 'rgba(30,155,255,0.5)';
  ctx.lineWidth = 1.5;
  roundRectPath(ctx, PAD, 118, bw, 38, 19);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = '#60a5fa';
  ctx.fillText(badge, PAD + 16, 144);

  const metaBits = [
    m.timeLabel,
    m.hr?.kcal ? `~${m.hr.kcal} kcal` : '',
    m.rpe ? `RPE ${m.rpe}/10` : '',
  ].filter(Boolean);
  ctx.fillStyle = '#b3becd';
  ctx.font = font(600, 25);
  ctx.fillText(trunc(ctx, metaBits.join('  ·  '), W - PAD * 2 - bw - 18), PAD + bw + 18, 145);

  // Workout Title
  const titlePx = fitFontSize(ctx, m.title, 800, 76, 54, W - PAD * 2);
  ctx.fillStyle = '#fff';
  ctx.font = font(800, titlePx);
  ctx.fillText(trunc(ctx, m.title, W - PAD * 2), PAD, 234);

  // 4 Hero Stat Tiles
  interface Tile {
    label: string;
    val: string;
    sub: string;
    color: string;
    dualHr?: { avg: number; max: number };
  }
  const liftWord = m.exercises === 1 ? 'lift' : 'lifts';
  const tile4: Tile = m.prCount > 0
    ? { label: 'PRs', val: String(m.prCount), sub: m.prCount === 1 ? 'new record' : 'new records', color: '#fbbf24' }
    : m.hr
      ? {
          label: 'HEART RATE',
          val: `${m.hr.avg} / ${m.hr.max}`,
          sub: `avg / max · Z${hrZone(m.hr.max, m.hrMax).z} peak`,
          color: hrZoneColor(m.hr.max, m.hrMax),
          dualHr: { avg: m.hr.avg, max: m.hr.max },
        }
      : { label: 'REPS', val: String(m.reps), sub: 'working reps', color: ACCENT };

  const tiles: Tile[] = [
    { label: 'VOLUME', val: m.volumeVal, sub: `${m.unit} total`, color: ACCENT },
    { label: 'SETS', val: String(m.sets), sub: m.reps > 0 ? `${m.reps} reps · ${m.exercises} ${liftWord}` : `${m.exercises} ${liftWord}`, color: '#fff' },
    { label: 'TIME', val: m.durationLabel, sub: m.rpe ? `RPE ${m.rpe}/10` : m.hr?.kcal ? `~${m.hr.kcal} kcal` : 'Strength', color: '#fff' },
    tile4,
  ];

  const tileY = 270;
  const tileH = 148;
  const gap = 18;
  const tw = (W - PAD * 2 - 3 * gap) / 4;
  tiles.forEach((t, i) => {
    const x = PAD + i * (tw + gap);
    ctx.fillStyle = '#111a24';
    ctx.strokeStyle = 'rgba(255,255,255,0.08)';
    ctx.lineWidth = 1.5;
    roundRectPath(ctx, x, tileY, tw, tileH, 22);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = MUT;
    ctx.font = font(800, 20);
    ctx.fillText(t.label, x + 20, tileY + 38);

    if (t.dualHr) {
      drawDualZoneHr(ctx, x + 20, tileY + 96, t.dualHr.avg, t.dualHr.max, m.hrMax, 48, 28, tw - 38);
    } else {
      const valPx = fitFontSize(ctx, t.val, 800, 48, 28, tw - 38);
      ctx.fillStyle = t.color;
      ctx.font = font(800, valPx);
      ctx.fillText(t.val, x + 20, tileY + 96);
    }

    ctx.fillStyle = '#94a3b8';
    ctx.font = font(600, 18);
    ctx.fillText(trunc(ctx, t.sub, tw - 36), x + 20, tileY + 130);
  });

  // Workout Breakdown Panel
  const panelX = PAD;
  const panelY = 444;
  const panelW = W - PAD * 2;
  const panelHeaderH = 66;
  const rowH = rowHeightForCount(m.rows.length);
  const rowCount = Math.max(1, m.rows.length);
  const extraH = m.extraCount > 0 ? 52 : 0;
  const panelH = panelHeaderH + rowCount * rowH + extraH + 14;

  ctx.fillStyle = '#0b121b';
  ctx.strokeStyle = 'rgba(255,255,255,0.08)';
  ctx.lineWidth = 1.5;
  roundRectPath(ctx, panelX, panelY, panelW, panelH, 24);
  ctx.fill();
  ctx.stroke();

  ctx.fillStyle = MUT;
  ctx.font = font(800, 20);
  ctx.fillText('WORKOUT BREAKDOWN', panelX + 24, panelY + 40);

  ctx.textAlign = 'right';
  ctx.fillStyle = '#94a3b8';
  ctx.font = font(700, 20);
  ctx.fillText(`${m.exercises} EXERCISE${m.exercises === 1 ? '' : 'S'}  ·  ${m.sets} SETS`, panelX + panelW - 24, panelY + 40);
  ctx.textAlign = 'left';

  if (m.rows.length === 0) {
    ctx.strokeStyle = 'rgba(255,255,255,0.06)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(panelX + 24, panelY + panelHeaderH);
    ctx.lineTo(panelX + panelW - 24, panelY + panelHeaderH);
    ctx.stroke();

    ctx.fillStyle = MUT;
    ctx.font = font(600, 26);
    ctx.fillText('No working sets logged', panelX + 24, panelY + panelHeaderH + Math.round(rowH * 0.56));
  } else {
    const namePx = rowH >= 92 ? 28 : 26;
    const detailPx = rowH >= 92 ? 21 : 19;

    m.rows.forEach((r, i) => {
      const ry = panelY + panelHeaderH + i * rowH;
      ctx.strokeStyle = 'rgba(255,255,255,0.06)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(panelX + 24, ry);
      ctx.lineTo(panelX + panelW - 24, ry);
      ctx.stroke();

      // Left numbered badge
      const bx = panelX + 24;
      const bSize = 42;
      const by = ry + Math.round((rowH - bSize) / 2);
      ctx.fillStyle = 'rgba(56,189,248,0.14)';
      ctx.strokeStyle = 'rgba(56,189,248,0.28)';
      ctx.lineWidth = 1;
      roundRectPath(ctx, bx, by, bSize, bSize, 12);
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = ACCENT;
      ctx.font = font(800, 19);
      ctx.textAlign = 'center';
      ctx.fillText(r.num, bx + bSize / 2, by + 28);
      ctx.textAlign = 'left';

      // Right summary pill
      const sumPx = fitFontSize(ctx, r.summary, 800, 25, 20, 320);
      ctx.font = font(800, sumPx);
      const sumText = trunc(ctx, r.summary, 320);
      const sumW = ctx.measureText(sumText).width;
      const pillW = Math.min(356, Math.ceil(sumW) + 32);
      const pillH = 44;
      const pillX = panelX + panelW - 24 - pillW;
      const pillY = ry + Math.round((rowH - pillH) / 2);

      ctx.fillStyle = 'rgba(30,155,255,0.11)';
      ctx.strokeStyle = 'rgba(30,155,255,0.28)';
      ctx.lineWidth = 1.25;
      roundRectPath(ctx, pillX, pillY, pillW, pillH, 14);
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = '#60a5fa';
      ctx.textAlign = 'center';
      ctx.fillText(sumText, pillX + pillW / 2, pillY + 29);
      ctx.textAlign = 'left';

      // Middle exercise name + optional PR pill + detail line
      const textX = bx + bSize + 18;
      const maxTextW = pillX - textX - 18;
      const nameY = ry + Math.round(rowH * 0.44);
      const detailY = ry + Math.round(rowH * 0.76);

      let prBadgeW = 0;
      let prText = '';
      if (r.prLabel) {
        prText = `★ ${r.prLabel}`;
        ctx.font = font(800, 17);
        prBadgeW = Math.ceil(ctx.measureText(prText).width) + 18;
      }

      ctx.fillStyle = '#f8fafc';
      ctx.font = font(700, namePx);
      const nameMaxW = prBadgeW ? maxTextW - prBadgeW - 12 : maxTextW;
      const nm = trunc(ctx, r.name, nameMaxW);
      ctx.fillText(nm, textX, nameY);

      if (prBadgeW) {
        const nmW = ctx.measureText(nm).width;
        const prX = textX + nmW + 12;
        const prY = nameY - 22;
        ctx.fillStyle = 'rgba(251,191,36,0.16)';
        ctx.strokeStyle = 'rgba(251,191,36,0.45)';
        ctx.lineWidth = 1;
        roundRectPath(ctx, prX, prY, prBadgeW, 28, 14);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = '#fbbf24';
        ctx.font = font(800, 17);
        ctx.fillText(prText, prX + 9, prY + 20);
      }

      ctx.fillStyle = '#94a3b8';
      ctx.font = font(600, detailPx);
      ctx.fillText(trunc(ctx, r.detail, maxTextW), textX, detailY);
    });

    if (m.extraCount > 0) {
      const ey = panelY + panelHeaderH + m.rows.length * rowH;
      ctx.strokeStyle = 'rgba(255,255,255,0.06)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(panelX + 24, ey);
      ctx.lineTo(panelX + panelW - 24, ey);
      ctx.stroke();

      ctx.fillStyle = MUT;
      ctx.font = font(700, 22);
      ctx.fillText(`+ ${m.extraCount} more exercise${m.extraCount === 1 ? '' : 's'}`, panelX + 24, ey + 34);
    }
  }

  // Footer
  const footY = H - 38;
  const footLeft = m.hr && m.prCount > 0
    ? `♥ avg ${m.hr.avg} · max ${m.hr.max} bpm${m.hr.kcal ? ` · ~${m.hr.kcal} kcal` : ''}`
    : `${m.exercises} exercise${m.exercises === 1 ? '' : 's'} · ${m.sets} working sets`;
  ctx.fillStyle = '#4b5563';
  ctx.font = font(700, 24);
  ctx.fillText(trunc(ctx, footLeft, W - PAD * 2 - 320), PAD, footY);

  ctx.fillStyle = '#475569';
  ctx.font = font(700, 26);
  ctx.textAlign = 'right';
  ctx.fillText('logged with Armory Fit', W - PAD, footY);
  ctx.textAlign = 'left';
}

/**
 * The shareable "lift card": condensed exercise breakdown, headline numbers, PR badges, and HR.
 */
export async function renderShareCard(s: LiftSession, hr?: LiftShareHr): Promise<Blob> {
  const model = buildLiftShareModel(s, { hr });
  const c = document.createElement('canvas');
  c.width = W;
  c.height = computeLiftCardHeight(model);
  const ctx = c.getContext('2d');
  if (!ctx) throw new Error('Canvas 2D unavailable');
  drawShareCard(ctx, model);
  return new Promise((resolve, reject) => c.toBlob((b) => (b ? resolve(b) : reject(new Error('Could not render card'))), 'image/png'));
}

const toBase64 = (blob: Blob): Promise<string> =>
  new Promise((res, rej) => {
    const r = new FileReader();
    r.onload = () => res(String(r.result).split(',')[1] ?? '');
    r.onerror = () => rej(r.error);
    r.readAsDataURL(blob);
  });

let lastShareStamp = 0;

/** Appends a unique base-36 stamp before the file extension so Android FileProvider URIs never serve stale share-sheet/Messages thumbnails. */
export function nativeShareCacheFilename(filename: string, stamp?: number): string {
  const raw = stamp !== undefined ? stamp : Math.max(Date.now(), lastShareStamp + 1);
  if (stamp === undefined) lastShareStamp = raw;
  const safe = filename.replace(/[/\\]+/g, '_') || 'armory-share.png';
  const dot = safe.lastIndexOf('.');
  const stem = dot > 0 ? safe.slice(0, dot) : safe;
  const ext = dot > 0 ? safe.slice(dot) : '';
  return `${stem}-${Math.max(0, Math.floor(raw)).toString(36)}${ext}`;
}

/** Native share sheet on Android (Capacitor), Web Share with files in the browser, else a download. */
export async function shareImage(blob: Blob, filename: string, title: string): Promise<'shared' | 'saved'> {
  if (isNative()) {
    const [{ Filesystem, Directory }, { Share }] = await Promise.all([import('@capacitor/filesystem'), import('@capacitor/share')]);
    const cachePath = nativeShareCacheFilename(filename);
    const w = await Filesystem.writeFile({ path: cachePath, data: await toBase64(blob), directory: Directory.Cache });
    await Share.share({ title, files: [w.uri] });
    return 'shared';
  }
  const file = new File([blob], filename, { type: blob.type || 'image/png' });
  if (navigator.canShare?.({ files: [file] })) {
    await navigator.share({ files: [file], title });
    return 'shared';
  }
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  return 'saved';
}

/** Share a generated workout URL via native share sheet, Web Share, or clipboard fallback. */
export async function shareUrl(url: string, title: string, text?: string): Promise<'shared' | 'copied'> {
  if (isNative()) {
    const { Share } = await import('@capacitor/share');
    await Share.share({ title, text: text ?? title, url });
    return 'shared';
  }
  if (typeof navigator !== 'undefined' && navigator.share) {
    await navigator.share({ title, text: text ?? title, url });
    return 'shared';
  }
  if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(url);
  }
  return 'copied';
}

export type PeekPresetKind = 'first' | 'middle' | 'last' | 'full' | 'custom';

export interface PeekEditState {
  clipKey: string;
  mediaKey: string;
  baseStartSec: number;
  baseEndSec: number;
  reps: RepCycleInfo[];
  mode: 'reps' | 'hold' | 'full' | 'estimate';
  preset: PeekPresetKind;
  repStartIdx: number;
  repEndIdx: number;
  startSec: number;
  endSec: number;
  avgRepSec?: number | null;
  cadenceScore?: number | null;
  peekLabel: string;
}

const r2 = (v: number): number => Math.round(v * 100) / 100;

function computeCadenceMetrics(reps: RepCycleInfo[], i0: number, i1: number): { avgRepSec: number | null; cadenceScore: number | null } {
  const slice = reps.slice(i0, i1 + 1).filter((r) => r.durSec > 0);
  if (!slice.length) return { avgRepSec: null, cadenceScore: null };
  const mean = slice.reduce((sum, r) => sum + r.durSec, 0) / slice.length;
  const avgRepSec = Math.round(mean * 10) / 10;
  if (slice.length < 2 || mean <= 0.05) return { avgRepSec, cadenceScore: null };
  const variance = slice.reduce((sum, r) => sum + (r.durSec - mean) ** 2, 0) / slice.length;
  const cv = Math.sqrt(variance) / mean;
  const cadenceScore = Math.max(0, Math.min(100, Math.round(100 * (1 - cv))));
  return { avgRepSec, cadenceScore };
}

function buildRepWindowFromIndices(
  reps: RepCycleInfo[],
  i0: number,
  i1: number,
  baseStartSec: number,
  baseEndSec: number,
): {
  repStartIdx: number;
  repEndIdx: number;
  startSec: number;
  endSec: number;
  avgRepSec: number | null;
  cadenceScore: number | null;
  peekLabel: string;
} {
  const n = reps.length;
  const sIdx = Math.max(0, Math.min(n - 1, i0));
  const eIdx = Math.max(sIdx, Math.min(n - 1, i1));
  const startSec = Math.max(baseStartSec, r2(reps[sIdx].startSec - 0.5));
  let endSec = Math.min(baseEndSec, r2(reps[eIdx].endSec + 0.5));
  if (endSec <= startSec + 0.25) endSec = Math.min(baseEndSec, r2(startSec + 1.0));
  const { avgRepSec, cadenceScore } = computeCadenceMetrics(reps, sIdx, eIdx);
  const repRangeLabel = sIdx === eIdx ? `Rep ${sIdx + 1} of ${n}` : `Reps ${sIdx + 1}\u2013${eIdx + 1} of ${n}`;
  return {
    repStartIdx: sIdx,
    repEndIdx: eIdx,
    startSec,
    endSec,
    avgRepSec,
    cadenceScore,
    peekLabel: repRangeLabel,
  };
}

/** Initialize a clip's rep-peek edit state from OptiPlex analysis or safe fallback bounds. */
export function createPeekState(
  clipKey: string,
  mediaKey: string,
  fallbackDurSec: number,
  fallbackTrimStart?: number,
  fallbackTrimEnd?: number,
  win?: SuggestedRepWindow | null,
  targetReps = 3,
): PeekEditState {
  const k = Math.max(1, Math.min(3, Math.round(targetReps || 3)));
  const fStart = Math.max(0, fallbackTrimStart ?? 0);
  const fEnd = (fallbackTrimEnd != null && fallbackTrimEnd > fStart + 0.5)
    ? fallbackTrimEnd
    : Math.max(fStart + 1, fallbackDurSec || 20);
  if (!win || !win.ok) {
    const span = fEnd - fStart;
    if (span <= 9.0) {
      return {
        clipKey,
        mediaKey,
        baseStartSec: r2(fStart),
        baseEndSec: r2(fEnd),
        reps: [],
        mode: 'full',
        preset: 'full',
        repStartIdx: 0,
        repEndIdx: 0,
        startSec: r2(fStart),
        endSec: r2(fEnd),
        peekLabel: '',
      };
    }
    const wDur = Math.min(9, span);
    const s = r2(Math.max(fStart, fStart + (span - wDur) * 0.5));
    const e = r2(Math.min(fEnd, s + wDur));
    return {
      clipKey,
      mediaKey,
      baseStartSec: r2(fStart),
      baseEndSec: r2(fEnd),
      reps: [],
      mode: 'estimate',
      preset: 'custom',
      repStartIdx: 0,
      repEndIdx: 0,
      startSec: s,
      endSec: e,
      peekLabel: `${Math.round(e - s)}s peek`,
    };
  }

  const baseStartSec = r2(win.baseStartSec ?? fStart);
  const baseEndSec = r2(win.baseEndSec ?? fEnd);
  const reps = Array.isArray(win.reps) ? win.reps : [];
  const winMode = win.mode ?? (reps.length > k ? 'reps' : 'full');
  const sug = win.suggested;

  if (winMode !== 'hold' && winMode !== 'estimate' && reps.length > k) {
    const midStart = Math.max(0, Math.floor((reps.length - k) / 2));
    const sugSpan = sug?.startIdx != null && sug?.endIdx != null ? sug.endIdx - sug.startIdx + 1 : 0;
    const i0 = sugSpan === k ? sug!.startIdx! : midStart;
    const i1 = sugSpan === k ? sug!.endIdx! : Math.min(reps.length - 1, i0 + k - 1);
    const built = buildRepWindowFromIndices(reps, i0, i1, baseStartSec, baseEndSec);
    return {
      clipKey,
      mediaKey,
      baseStartSec,
      baseEndSec,
      reps,
      mode: 'reps',
      preset: 'middle',
      ...built,
    };
  }

  if (winMode === 'hold' && sug) {
    return {
      clipKey,
      mediaKey,
      baseStartSec,
      baseEndSec,
      reps: [],
      mode: 'hold',
      preset: 'custom',
      repStartIdx: 0,
      repEndIdx: 0,
      startSec: r2(sug.startSec),
      endSec: r2(sug.endSec),
      peekLabel: sug.label || `${Math.round(sug.endSec - sug.startSec)}s hold peek`,
    };
  }

  if (winMode === 'estimate' && sug) {
    return {
      clipKey,
      mediaKey,
      baseStartSec,
      baseEndSec,
      reps: [],
      mode: 'estimate',
      preset: 'custom',
      repStartIdx: 0,
      repEndIdx: 0,
      startSec: r2(sug.startSec),
      endSec: r2(sug.endSec),
      peekLabel: sug.label || `${Math.round(sug.endSec - sug.startSec)}s peek`,
    };
  }

  return {
    clipKey,
    mediaKey,
    baseStartSec,
    baseEndSec,
    reps,
    mode: 'full',
    preset: 'full',
    repStartIdx: 0,
    repEndIdx: Math.max(0, reps.length - 1),
    startSec: baseStartSec,
    endSec: baseEndSec,
    peekLabel: '',
  };
}

/** Switch a clip's peek window to First N / Mid N / Last N / Full. */
export function applyPeekPreset(
  st: PeekEditState,
  preset: 'first' | 'middle' | 'last' | 'full',
  targetReps = 3,
): PeekEditState {
  const k = Math.max(1, Math.min(3, Math.round(targetReps || 3)));
  if (preset === 'full') {
    return {
      ...st,
      mode: st.reps.length > k ? 'reps' : st.mode,
      preset: 'full',
      repStartIdx: 0,
      repEndIdx: Math.max(0, st.reps.length - 1),
      startSec: st.baseStartSec,
      endSec: st.baseEndSec,
      avgRepSec: null,
      cadenceScore: null,
      peekLabel: '',
    };
  }
  if (st.reps.length > k && st.mode !== 'hold' && st.mode !== 'estimate') {
    const n = st.reps.length;
    const i0 = preset === 'first' ? 0 : preset === 'last' ? n - k : Math.max(0, Math.floor((n - k) / 2));
    const i1 = i0 + k - 1;
    const built = buildRepWindowFromIndices(st.reps, i0, i1, st.baseStartSec, st.baseEndSec);
    return {
      ...st,
      mode: 'reps',
      preset,
      ...built,
    };
  }
  if (st.reps.length > 0 && st.reps.length <= k) {
    return {
      ...st,
      mode: 'full',
      preset: 'full',
      repStartIdx: 0,
      repEndIdx: Math.max(0, st.reps.length - 1),
      startSec: st.baseStartSec,
      endSec: st.baseEndSec,
      avgRepSec: null,
      cadenceScore: null,
      peekLabel: '',
    };
  }
  if (st.mode === 'hold' || st.mode === 'estimate') {
    const span = st.baseEndSec - st.baseStartSec;
    const wDur = Math.min(st.mode === 'hold' ? 8 : 9, span);
    const s = r2(Math.max(st.baseStartSec, st.baseStartSec + (span - wDur) * 0.5));
    const e = r2(Math.min(st.baseEndSec, s + wDur));
    return {
      ...st,
      preset: 'custom',
      startSec: s,
      endSec: e,
      peekLabel: st.mode === 'hold' ? `${Math.round(e - s)}s hold peek` : `Auto estimate · ${Math.round(e - s)}s`,
    };
  }
  return st;
}

/** Shift a rep-based peek window forward or backward by 1 rep. */
export function shiftPeekRep(st: PeekEditState, delta: -1 | 1): PeekEditState {
  const k = Math.max(1, st.repEndIdx - st.repStartIdx + 1);
  if (st.mode !== 'reps' || st.preset === 'full' || st.reps.length <= k) return st;
  const maxStart = Math.max(0, st.reps.length - k);
  const next0 = Math.max(0, Math.min(maxStart, st.repStartIdx + delta));
  const next1 = next0 + k - 1;
  const built = buildRepWindowFromIndices(st.reps, next0, next1, st.baseStartSec, st.baseEndSec);
  const preset: PeekPresetKind =
    next0 === 0 ? 'first'
      : next1 === st.reps.length - 1 ? 'last'
        : next0 === Math.max(0, Math.floor((st.reps.length - k) / 2)) ? 'middle'
          : 'custom';
  return {
    ...st,
    preset,
    ...built,
  };
}

/** Fine-nudge start or end bound by +/- seconds while keeping >= 0.5s window inside clip bounds. */
export function nudgePeekBounds(st: PeekEditState, edge: 'start' | 'end', deltaSec: number): PeekEditState {
  let s = st.startSec;
  let e = st.endSec;
  if (edge === 'start') {
    s = r2(Math.max(st.baseStartSec, Math.min(e - 0.5, s + deltaSec)));
  } else {
    e = r2(Math.min(st.baseEndSec, Math.max(s + 0.5, e + deltaSec)));
  }
  const dur = Math.max(0.5, e - s);
  const isFull = s <= st.baseStartSec + 0.05 && e >= st.baseEndSec - 0.05;
  return {
    ...st,
    preset: isFull ? 'full' : 'custom',
    startSec: s,
    endSec: e,
    peekLabel: isFull ? '' : (st.mode === 'hold' ? `${Math.round(dur)}s hold peek` : `${dur.toFixed(1)}s peek`),
  };
}

/** Concise 1-line readout for Step 2 peek cards. */
export function formatPeekStatus(st: PeekEditState): string {
  if (st.preset === 'full') {
    return st.reps.length > 0 ? `Full clip · ${st.reps.length} reps` : 'Full clip';
  }
  if (st.mode === 'hold') {
    return `Hold peek · ${(st.endSec - st.startSec).toFixed(1)}s`;
  }
  if (st.mode === 'estimate') {
    return `Auto estimate · ${(st.endSec - st.startSec).toFixed(1)}s`;
  }
  if (st.reps.length > 0) {
    const repLabel = st.repStartIdx === st.repEndIdx
      ? `Rep ${st.repStartIdx + 1} of ${st.reps.length}`
      : `Reps ${st.repStartIdx + 1}\u2013${st.repEndIdx + 1} of ${st.reps.length}`;
    const base = st.preset === 'custom' && st.peekLabel.endsWith('s peek')
      ? `Custom window · ${st.peekLabel}`
      : repLabel;
    const bits = [base];
    if (st.avgRepSec != null && st.avgRepSec > 0) bits.push(`${st.avgRepSec.toFixed(1)}s/rep`);
    if (st.cadenceScore != null) bits.push(`${st.cadenceScore}% groove`);
    return bits.join(' · ');
  }
  return `${(st.endSec - st.startSec).toFixed(1)}s peek`;
}
