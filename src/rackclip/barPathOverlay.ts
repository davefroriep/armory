// Reusable <canvas> bar-path overlay synchronized to any <video> element.
//
// ZERO Armory-only imports (shared with the standalone RackClip Buddy Web Beta). The canvas is absolutely
// positioned over the video's own box (no wrapper, zero layout shift), maps normalized `[0..1]` samples
// through the element's real `object-fit` / `object-position` letterbox, highlights the active rep by phase
// using `RA.reps[]`, and draws a time-synced playhead trail + dot. Pure helpers are exported for tests.

import { isFiniteNumber, sanitizeBarPath, type BarPathPoint, type RackAnalyticsMode, type RackRep } from './types';

// ---------------------------------------------------------------------------
// Letterbox geometry
// ---------------------------------------------------------------------------

export type ObjectFit = 'contain' | 'cover' | 'fill' | 'none' | 'scale-down';
export interface ContentRect { x: number; y: number; w: number; h: number }
/** One axis of `object-position`: a fraction of the free space, or an absolute pixel offset. */
export type PosComponent = { frac: number } | { px: number };
export interface ObjectPosition { x: PosComponent; y: PosComponent }

export const CENTER_POSITION: ObjectPosition = { x: { frac: 0.5 }, y: { frac: 0.5 } };

const parseFit = (raw: string | null | undefined): ObjectFit => {
  const v = String(raw ?? '').trim().toLowerCase();
  return v === 'cover' || v === 'fill' || v === 'none' || v === 'scale-down' ? v : 'contain';
};

/** Parses a computed `object-position` (`50% 50%`, `left top`, `right 10px`, `center`) into per-axis offsets. */
export function parseObjectPosition(raw: string | null | undefined): ObjectPosition {
  const toks = String(raw ?? '').trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (!toks.length) return CENTER_POSITION;
  const kw: Record<string, { axis: 'x' | 'y' | 'any'; frac: number }> = {
    left: { axis: 'x', frac: 0 }, right: { axis: 'x', frac: 1 },
    top: { axis: 'y', frac: 0 }, bottom: { axis: 'y', frac: 1 }, center: { axis: 'any', frac: 0.5 },
  };
  const comp = (t: string): PosComponent | null => {
    if (t in kw) return { frac: kw[t].frac };
    const pct = t.match(/^(-?\d*\.?\d+)%$/);
    if (pct) return { frac: Number(pct[1]) / 100 };
    const px = t.match(/^(-?\d*\.?\d+)px$/);
    if (px) return { px: Number(px[1]) };
    return null;
  };
  if (toks.length === 1) {
    const t = toks[0];
    const c = comp(t);
    if (!c) return CENTER_POSITION;
    if (t in kw && kw[t].axis === 'y') return { x: { frac: 0.5 }, y: c };
    return { x: c, y: { frac: 0.5 } };
  }
  let [a, b] = toks;
  // `top left` / `bottom right` keyword order swap
  if ((a in kw && kw[a].axis === 'y') || (b in kw && kw[b].axis === 'x')) [a, b] = [b, a];
  return { x: comp(a) ?? { frac: 0.5 }, y: comp(b) ?? { frac: 0.5 } };
}

/**
 * Where the decoded frame actually lands inside a `boxW × boxH` element for a given `object-fit`
 * and `object-position`. Returns `null` until both the box and the intrinsic video size are known.
 */
export function computeVideoContentRect(
  boxW: number,
  boxH: number,
  mediaW: number,
  mediaH: number,
  fit: ObjectFit = 'contain',
  pos: ObjectPosition = CENTER_POSITION,
): ContentRect | null {
  if (![boxW, boxH, mediaW, mediaH].every((v) => isFiniteNumber(v) && v > 0)) return null;
  if (fit === 'fill') return { x: 0, y: 0, w: boxW, h: boxH };
  const contain = Math.min(boxW / mediaW, boxH / mediaH);
  const s = fit === 'cover' ? Math.max(boxW / mediaW, boxH / mediaH)
    : fit === 'none' ? 1
      : fit === 'scale-down' ? Math.min(1, contain)
        : contain;
  const w = mediaW * s;
  const h = mediaH * s;
  const off = (c: PosComponent, free: number): number => ('px' in c ? c.px : free * c.frac);
  return { x: off(pos.x, boxW - w), y: off(pos.y, boxH - h), w, h };
}

/** Maps a normalized `[0..1]` sample into element-box CSS pixels. */
export const mapNormToBox = (pt: { x: number; y: number }, rect: ContentRect): { x: number; y: number } => ({
  x: rect.x + pt.x * rect.w,
  y: rect.y + pt.y * rect.h,
});

// ---------------------------------------------------------------------------
// Time helpers
// ---------------------------------------------------------------------------

/** First index whose `t >= time` (points sorted by `t`). Returns `points.length` when none. */
export function lowerBoundByTime(points: readonly { t: number }[], time: number): number {
  let lo = 0;
  let hi = points.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (points[mid].t < time) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

/** Linear interpolation of the bar position at `time`; `null` outside the path or across a tracking gap. */
export function interpolateBarPathAt(
  points: readonly BarPathPoint[],
  time: number,
  maxGapSec = 0.5,
): { x: number; y: number; conf: number } | null {
  if (!points.length || !isFiniteNumber(time)) return null;
  const first = points[0];
  const last = points[points.length - 1];
  if (time < first.t - 1e-6) return time >= first.t - maxGapSec / 2 ? { x: first.x, y: first.y, conf: first.conf } : null;
  if (time > last.t + 1e-6) return time <= last.t + maxGapSec / 2 ? { x: last.x, y: last.y, conf: last.conf } : null;
  const i = lowerBoundByTime(points, time);
  const b = points[Math.min(i, points.length - 1)];
  if (b.t === time || i === 0) return { x: b.x, y: b.y, conf: b.conf };
  const a = points[i - 1];
  const span = b.t - a.t;
  if (span > maxGapSec) return null;
  const k = span > 0 ? (time - a.t) / span : 0;
  return { x: a.x + (b.x - a.x) * k, y: a.y + (b.y - a.y) * k, conf: Math.min(a.conf, b.conf) };
}

export type RepPhase = 'down' | 'up';

/** Keeps only finite, non-inverted reps, sorted by start time. */
export function sanitizeReps(raw: readonly RackRep[] | null | undefined): RackRep[] {
  if (!Array.isArray(raw)) return [];
  return raw
    .filter((r) => r && [r.startSec, r.turnSec, r.endSec].every(isFiniteNumber) && r.endSec >= r.startSec && r.startSec >= 0)
    .slice()
    .sort((a, b) => a.startSec - b.startSec);
}

/** Index of the rep whose `[startSec, endSec]` contains `time`, else `-1`. */
export function findActiveRep(reps: readonly RackRep[], time: number): number {
  if (!isFiniteNumber(time)) return -1;
  for (let i = 0; i < reps.length; i++) {
    if (time >= reps[i].startSec && time <= reps[i].endSec) return i;
  }
  return -1;
}

/**
 * Whether the first half (`startSec → turnSec`) of a rep is the lowering (`down`) phase. `RA` reps carry
 * `downSec` / `upSec`, so this is read from the data instead of assumed per lift (squat = down first,
 * deadlift / row = up first).
 */
export function repStartsWithDown(rep: RackRep): boolean {
  const first = rep.turnSec - rep.startSec;
  if (!isFiniteNumber(rep.downSec) || !isFiniteNumber(rep.upSec)) return true;
  return Math.abs(first - rep.downSec) <= Math.abs(first - rep.upSec);
}

export function repPhaseAt(rep: RackRep, time: number): RepPhase | null {
  if (!isFiniteNumber(time) || time < rep.startSec || time > rep.endSec) return null;
  const downFirst = repStartsWithDown(rep);
  const inFirst = time < rep.turnSec;
  return inFirst === downFirst ? 'down' : 'up';
}

/** True when the playing file's duration disagrees with the analyzed clip (re-trimmed / different file). */
export function isDurationMismatch(videoDurSec: number, clipDurSec: number | null | undefined, tolSec?: number): boolean {
  if (!isFiniteNumber(videoDurSec) || videoDurSec <= 0 || !isFiniteNumber(clipDurSec) || clipDurSec <= 0) return false;
  const tol = tolSec ?? Math.max(0.75, clipDurSec * 0.04);
  return Math.abs(videoDurSec - clipDurSec) > tol;
}

// ---------------------------------------------------------------------------
// Data planning
// ---------------------------------------------------------------------------

export type BarPathOverlayStatus = 'idle' | 'ready' | 'empty' | 'hold' | 'stale';

export interface BarPathOverlayData {
  /** Raw (possibly untrusted / legacy) samples — invalid points are dropped, not fatal. */
  barPath?: unknown;
  reps?: readonly RackRep[] | null;
  mode?: RackAnalyticsMode | string | null;
  /** Duration of the analyzed file (`RA.clipDurSec`) used for the stale-file guard. */
  clipDurSec?: number | null;
}

export interface PlannedBarPath {
  status: Exclude<BarPathOverlayStatus, 'stale'>;
  points: BarPathPoint[];
  reps: RackRep[];
  dropped: number;
  clipDurSec: number | null;
}

export function planBarPathOverlay(data: BarPathOverlayData | null | undefined): PlannedBarPath {
  const clipDurSec = data && isFiniteNumber(data.clipDurSec) && data.clipDurSec > 0 ? data.clipDurSec : null;
  if (!data) return { status: 'idle', points: [], reps: [], dropped: 0, clipDurSec };
  if (data.mode === 'hold') return { status: 'hold', points: [], reps: [], dropped: 0, clipDurSec };
  const { points, dropped } = sanitizeBarPath(data.barPath);
  const reps = sanitizeReps(data.reps ?? []);
  if (points.length < 2) return { status: 'empty', points, reps, dropped, clipDurSec };
  return { status: 'ready', points, reps, dropped, clipDurSec };
}

// ---------------------------------------------------------------------------
// Rendering (pure — accepts any 2D-context-like object for tests)
// ---------------------------------------------------------------------------

export interface BarPathColors {
  trail: string;
  recent: string;
  down: string;
  up: string;
  dot: string;
  dotStroke: string;
  labelBg: string;
  labelFg: string;
}

export const DEFAULT_BAR_PATH_COLORS: BarPathColors = {
  trail: 'rgba(255, 255, 255, 0.28)',
  recent: 'rgba(255, 255, 255, 0.9)',
  down: '#38bdf8',
  up: '#22c55e',
  dot: '#facc15',
  dotStroke: 'rgba(0, 0, 0, 0.85)',
  labelBg: 'rgba(0, 0, 0, 0.62)',
  labelFg: '#f8fafc',
};

export interface BarPathRenderOptions {
  trailSec: number;
  minConf: number;
  maxGapSec: number;
  showRepLabel: boolean;
  colors: BarPathColors;
}

export const DEFAULT_RENDER_OPTIONS: BarPathRenderOptions = {
  trailSec: 1.0,
  minConf: 0.2,
  maxGapSec: 0.5,
  showRepLabel: true,
  colors: DEFAULT_BAR_PATH_COLORS,
};

/** Minimal 2D-context surface used by the renderer (satisfied by `CanvasRenderingContext2D`). */
export interface BarPathCtx {
  strokeStyle: string | CanvasGradient | CanvasPattern;
  fillStyle: string | CanvasGradient | CanvasPattern;
  lineWidth: number;
  lineJoin: CanvasLineJoin;
  lineCap: CanvasLineCap;
  font: string;
  textBaseline: CanvasTextBaseline;
  setTransform(a: number, b: number, c: number, d: number, e: number, f: number): void;
  clearRect(x: number, y: number, w: number, h: number): void;
  fillRect(x: number, y: number, w: number, h: number): void;
  beginPath(): void;
  moveTo(x: number, y: number): void;
  lineTo(x: number, y: number): void;
  arc(x: number, y: number, r: number, a0: number, a1: number): void;
  stroke(): void;
  fill(): void;
  fillText(text: string, x: number, y: number): void;
  measureText(text: string): { width: number };
}

export interface BarPathFrameArgs {
  cssW: number;
  cssH: number;
  dpr: number;
  rect: ContentRect;
  points: readonly BarPathPoint[];
  reps: readonly RackRep[];
  time: number;
  opts?: Partial<BarPathRenderOptions>;
}

export interface BarPathFrameResult {
  segments: number;
  dot: { x: number; y: number } | null;
  activeRep: number;
  phase: RepPhase | null;
  label: string | null;
}

/** Strokes samples `[i0, i1]` as one polyline, breaking at tracking gaps / low confidence. Returns sub-path count. */
function strokeRange(
  ctx: BarPathCtx,
  pts: readonly BarPathPoint[],
  i0: number,
  i1: number,
  rect: ContentRect,
  o: BarPathRenderOptions,
  style: string,
  width: number,
  tailTime?: number,
): number {
  if (i1 < i0) return 0;
  ctx.strokeStyle = style;
  ctx.lineWidth = width;
  ctx.beginPath();
  let pen = false;
  let prevT = -Infinity;
  let subpaths = 0;
  for (let i = i0; i <= i1; i++) {
    const p = pts[i];
    if (p.conf < o.minConf) { pen = false; continue; }
    const q = mapNormToBox(p, rect);
    if (!pen || p.t - prevT > o.maxGapSec) {
      ctx.moveTo(q.x, q.y);
      pen = true;
      subpaths += 1;
    } else {
      ctx.lineTo(q.x, q.y);
    }
    prevT = p.t;
  }
  if (pen && tailTime !== undefined) {
    const tip = interpolateBarPathAt(pts, tailTime, o.maxGapSec);
    if (tip && tailTime - prevT <= o.maxGapSec) {
      const q = mapNormToBox(tip, rect);
      ctx.lineTo(q.x, q.y);
    }
  }
  if (subpaths) ctx.stroke();
  return subpaths;
}

export function renderBarPathFrame(ctx: BarPathCtx, a: BarPathFrameArgs): BarPathFrameResult {
  const o: BarPathRenderOptions = { ...DEFAULT_RENDER_OPTIONS, ...(a.opts ?? {}), colors: { ...DEFAULT_BAR_PATH_COLORS, ...(a.opts?.colors ?? {}) } };
  const res: BarPathFrameResult = { segments: 0, dot: null, activeRep: -1, phase: null, label: null };
  ctx.setTransform(a.dpr, 0, 0, a.dpr, 0, 0);
  ctx.clearRect(0, 0, a.cssW, a.cssH);
  const pts = a.points;
  if (pts.length < 2 || a.rect.w <= 0 || a.rect.h <= 0) return res;
  ctx.lineJoin = 'round';
  ctx.lineCap = 'round';

  // 1) Whole-clip faint trail
  res.segments += strokeRange(ctx, pts, 0, pts.length - 1, a.rect, o, o.colors.trail, 1.5);

  const t = isFiniteNumber(a.time) ? a.time : 0;
  const upto = Math.min(pts.length - 1, lowerBoundByTime(pts, t + 1e-6) - 1);
  const repIdx = findActiveRep(a.reps, t);
  res.activeRep = repIdx;

  if (repIdx >= 0) {
    // 2a) Active rep traced so far, colored by phase (data-driven down/up order)
    const rep = a.reps[repIdx];
    const downFirst = repStartsWithDown(rep);
    const iStart = lowerBoundByTime(pts, rep.startSec);
    const iTurn = Math.min(lowerBoundByTime(pts, rep.turnSec), pts.length - 1);
    const firstColor = downFirst ? o.colors.down : o.colors.up;
    const secondColor = downFirst ? o.colors.up : o.colors.down;
    if (t < rep.turnSec) {
      res.segments += strokeRange(ctx, pts, iStart, upto, a.rect, o, firstColor, 3.5, t);
    } else {
      res.segments += strokeRange(ctx, pts, iStart, iTurn, a.rect, o, firstColor, 3.5);
      res.segments += strokeRange(ctx, pts, Math.max(iStart, iTurn), upto, a.rect, o, secondColor, 3.5, t);
    }
    res.phase = repPhaseAt(rep, t);
  } else {
    // 2b) Between reps: short bright playhead trail
    const iTrail = lowerBoundByTime(pts, t - o.trailSec);
    res.segments += strokeRange(ctx, pts, iTrail, upto, a.rect, o, o.colors.recent, 2.5, t);
  }

  // 3) Playhead dot
  const tip = interpolateBarPathAt(pts, t, o.maxGapSec);
  if (tip && tip.conf >= o.minConf) {
    const q = mapNormToBox(tip, a.rect);
    res.dot = q;
    ctx.beginPath();
    ctx.arc(q.x, q.y, 5, 0, Math.PI * 2);
    ctx.fillStyle = o.colors.dot;
    ctx.fill();
    ctx.lineWidth = 2;
    ctx.strokeStyle = o.colors.dotStroke;
    ctx.stroke();
  }

  // 4) Tiny rep/phase chip (pure data: rep index + direction)
  if (o.showRepLabel && repIdx >= 0) {
    const label = `R${repIdx + 1}/${a.reps.length}${res.phase === 'up' ? ' ↑' : res.phase === 'down' ? ' ↓' : ''}`;
    res.label = label;
    ctx.font = '700 12px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif';
    ctx.textBaseline = 'middle';
    const tw = ctx.measureText(label).width;
    const bx = Math.max(0, a.rect.x) + 6;
    const by = Math.max(0, a.rect.y) + 6;
    ctx.fillStyle = o.colors.labelBg;
    ctx.fillRect(bx, by, tw + 12, 20);
    ctx.fillStyle = res.phase === 'up' ? o.colors.up : res.phase === 'down' ? o.colors.down : o.colors.labelFg;
    ctx.fillText(label, bx + 6, by + 10);
  }
  return res;
}

// ---------------------------------------------------------------------------
// DOM controller
// ---------------------------------------------------------------------------

export interface BarPathOverlayOptions extends Partial<Omit<BarPathRenderOptions, 'colors'>> {
  colors?: Partial<BarPathColors>;
  /** Cap on backing-store pixel ratio (default 2) to bound fill cost on 3× phones. */
  maxDpr?: number;
  zIndex?: number;
  className?: string;
  /** Override the stale-file tolerance (seconds); default `max(0.75 s, 4 %)`. */
  durationToleranceSec?: number;
  onStatus?: (status: BarPathOverlayStatus, info: { dropped: number; points: number }) => void;
}

export interface BarPathOverlay {
  readonly canvas: HTMLCanvasElement;
  readonly status: BarPathOverlayStatus;
  readonly visible: boolean;
  setData(data: BarPathOverlayData | null): PlannedBarPath;
  setVisible(on: boolean): void;
  redraw(): void;
  destroy(): void;
}

type RvfcVideo = HTMLVideoElement & {
  requestVideoFrameCallback?: (cb: (now: number, meta: { mediaTime: number }) => void) => number;
  cancelVideoFrameCallback?: (id: number) => void;
};

export function attachBarPathOverlay(video: HTMLVideoElement, options: BarPathOverlayOptions = {}): BarPathOverlay {
  const parent = video.parentElement;
  if (!parent) throw new Error('attachBarPathOverlay: video must be mounted in the DOM');
  const doc = video.ownerDocument;
  const win = doc.defaultView;
  const rv = video as RvfcVideo;
  const renderOpts: Partial<BarPathRenderOptions> = {
    ...(options.trailSec !== undefined ? { trailSec: options.trailSec } : {}),
    ...(options.minConf !== undefined ? { minConf: options.minConf } : {}),
    ...(options.maxGapSec !== undefined ? { maxGapSec: options.maxGapSec } : {}),
    ...(options.showRepLabel !== undefined ? { showRepLabel: options.showRepLabel } : {}),
    colors: { ...DEFAULT_BAR_PATH_COLORS, ...(options.colors ?? {}) },
  };

  const canvas = doc.createElement('canvas');
  canvas.className = options.className ?? 'rc-barpath';
  canvas.setAttribute('aria-hidden', 'true');
  Object.assign(canvas.style, {
    position: 'absolute', left: '0px', top: '0px', width: '0px', height: '0px',
    pointerEvents: 'none', zIndex: String(options.zIndex ?? 2), display: 'none',
  });

  let restorePos: string | null = null;
  if (win && win.getComputedStyle(parent).position === 'static') {
    restorePos = parent.style.position;
    parent.style.position = 'relative';
  }
  video.insertAdjacentElement('afterend', canvas);
  const ctx = canvas.getContext('2d') as (CanvasRenderingContext2D | null);

  let plan = planBarPathOverlay(null);
  let visible = false;
  let destroyed = false;
  let status: BarPathOverlayStatus = 'idle';
  let rafId = 0;
  let rvfcId = 0;
  let pendingDraw = 0;
  let fit: ObjectFit = 'contain';
  let pos: ObjectPosition = CENTER_POSITION;
  let lastBox = { l: -1, t: -1, w: -1, h: -1, bw: -1, bh: -1 };

  const emit = (next: BarPathOverlayStatus): void => {
    if (next === status) return;
    status = next;
    options.onStatus?.(next, { dropped: plan.dropped, points: plan.points.length });
  };

  const readFit = (): void => {
    if (!win) return;
    const cs = win.getComputedStyle(video);
    fit = parseFit(cs.objectFit);
    pos = parseObjectPosition(cs.objectPosition);
  };

  const hideCanvas = (): void => {
    if (canvas.style.display !== 'none') canvas.style.display = 'none';
  };

  /** Syncs canvas box to the video's offset box; returns CSS size or null when not drawable. */
  const layout = (): { w: number; h: number; dpr: number } | null => {
    const w = video.offsetWidth;
    const h = video.offsetHeight;
    if (video.hidden || w < 2 || h < 2) return null;
    const l = video.offsetLeft;
    const t = video.offsetTop;
    const dpr = Math.max(1, Math.min(options.maxDpr ?? 2, win?.devicePixelRatio || 1));
    const bw = Math.round(w * dpr);
    const bh = Math.round(h * dpr);
    if (l !== lastBox.l || t !== lastBox.t || w !== lastBox.w || h !== lastBox.h) {
      canvas.style.left = `${l}px`;
      canvas.style.top = `${t}px`;
      canvas.style.width = `${w}px`;
      canvas.style.height = `${h}px`;
    }
    if (bw !== lastBox.bw || bh !== lastBox.bh) {
      canvas.width = bw;
      canvas.height = bh;
    }
    lastBox = { l, t, w, h, bw, bh };
    return { w, h, dpr };
  };

  const draw = (mediaTime?: number): void => {
    if (destroyed || !ctx) return;
    if (!visible || plan.status !== 'ready') {
      hideCanvas();
      return;
    }
    if (isDurationMismatch(video.duration, plan.clipDurSec, options.durationToleranceSec)) {
      hideCanvas();
      emit('stale');
      return;
    }
    const box = layout();
    const rect = box ? computeVideoContentRect(box.w, box.h, video.videoWidth, video.videoHeight, fit, pos) : null;
    if (!box || !rect) {
      hideCanvas();
      return;
    }
    emit('ready');
    if (canvas.style.display === 'none') canvas.style.display = 'block';
    renderBarPathFrame(ctx, {
      cssW: box.w, cssH: box.h, dpr: box.dpr, rect,
      points: plan.points, reps: plan.reps,
      time: isFiniteNumber(mediaTime) ? mediaTime : (video.currentTime || 0),
      opts: renderOpts,
    });
  };

  const scheduleDraw = (): void => {
    if (destroyed || pendingDraw) return;
    const raf = win?.requestAnimationFrame?.bind(win);
    if (!raf) { draw(); return; }
    pendingDraw = raf(() => { pendingDraw = 0; draw(); });
  };

  const stopLoop = (): void => {
    if (rafId && win) win.cancelAnimationFrame(rafId);
    rafId = 0;
    if (rvfcId && rv.cancelVideoFrameCallback) rv.cancelVideoFrameCallback(rvfcId);
    rvfcId = 0;
  };

  const startLoop = (): void => {
    if (destroyed || !visible || plan.status !== 'ready' || video.paused || rafId || rvfcId) return;
    if (typeof rv.requestVideoFrameCallback === 'function') {
      const onFrame = (_now: number, meta: { mediaTime: number }): void => {
        rvfcId = 0;
        draw(meta?.mediaTime);
        if (visible && !video.paused && !destroyed) rvfcId = rv.requestVideoFrameCallback!(onFrame);
      };
      rvfcId = rv.requestVideoFrameCallback(onFrame);
      return;
    }
    if (!win) return;
    const tick = (): void => {
      rafId = 0;
      draw();
      if (visible && !video.paused && !destroyed) rafId = win.requestAnimationFrame(tick);
    };
    rafId = win.requestAnimationFrame(tick);
  };

  const onPlay = (): void => { scheduleDraw(); startLoop(); };
  const onPauseLike = (): void => { stopLoop(); scheduleDraw(); };
  const onMeta = (): void => { readFit(); lastBox = { l: -1, t: -1, w: -1, h: -1, bw: -1, bh: -1 }; scheduleDraw(); };
  const onEmptied = (): void => { stopLoop(); hideCanvas(); };
  const listeners: [string, EventListener][] = [
    ['play', onPlay], ['playing', onPlay], ['pause', onPauseLike], ['ended', onPauseLike],
    ['seeked', scheduleDraw], ['seeking', scheduleDraw], ['timeupdate', scheduleDraw],
    ['loadedmetadata', onMeta], ['resize', onMeta], ['emptied', onEmptied],
  ];
  for (const [ev, fn] of listeners) video.addEventListener(ev, fn);

  const onWinResize = (): void => { readFit(); scheduleDraw(); };
  let ro: ResizeObserver | null = null;
  if (typeof ResizeObserver !== 'undefined') {
    ro = new ResizeObserver(() => scheduleDraw());
    ro.observe(video);
    ro.observe(parent);
  }
  win?.addEventListener('resize', onWinResize);
  readFit();

  const api: BarPathOverlay = {
    canvas,
    get status() { return status; },
    get visible() { return visible; },
    setData(data) {
      plan = planBarPathOverlay(data);
      status = 'idle';
      emit(plan.status);
      stopLoop();
      if (plan.status !== 'ready') hideCanvas();
      scheduleDraw();
      startLoop();
      return plan;
    },
    setVisible(on) {
      visible = !!on && !destroyed;
      if (!visible) { stopLoop(); hideCanvas(); return; }
      readFit();
      scheduleDraw();
      startLoop();
    },
    redraw() { readFit(); scheduleDraw(); },
    destroy() {
      if (destroyed) return;
      destroyed = true;
      visible = false;
      stopLoop();
      if (pendingDraw && win) win.cancelAnimationFrame(pendingDraw);
      pendingDraw = 0;
      for (const [ev, fn] of listeners) video.removeEventListener(ev, fn);
      win?.removeEventListener('resize', onWinResize);
      ro?.disconnect();
      canvas.remove();
      if (restorePos !== null) parent.style.position = restorePos;
    },
  };
  return api;
}
