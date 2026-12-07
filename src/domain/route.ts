import type { Sample } from '../types';
import { haversineM } from './gps';

export type LatLon = [lat: number, lon: number];

export interface RouteStroke {
  pts: LatLon[];
  hrs: number[];
}

export interface MapViewport {
  tileZoom: number;
  zoom: number;
  originX: number;
  originY: number;
  width: number;
  height: number;
}

const MAX_MERC_LAT = 85.05112878;
const STROKE_GAP_SEC = 12;
const STROKE_GAP_M = 45;

/** Positions from 1 Hz samples, thinned to at most `maxPts` (always keeps first + last). */
export function routeFromSamples(samples: readonly Sample[], maxPts = 300): LatLon[] {
  const pts: LatLon[] = [];
  for (const s of samples) {
    if (typeof s.lat === 'number' && typeof s.lon === 'number') pts.push([s.lat, s.lon]);
  }
  if (pts.length <= maxPts) return pts;
  const step = (pts.length - 1) / (maxPts - 1);
  const out: LatLon[] = [];
  for (let i = 0; i < maxPts; i++) out.push(pts[Math.round(i * step)]);
  return out;
}

function thinStroke(stroke: RouteStroke, targetPts: number): RouteStroke {
  const len = stroke.pts.length;
  if (len <= targetPts || targetPts < 2) return stroke;
  const step = (len - 1) / (targetPts - 1);
  const pts: LatLon[] = [];
  const hrs: number[] = [];
  for (let i = 0; i < targetPts; i++) {
    const idx = Math.round(i * step);
    pts.push(stroke.pts[idx]);
    hrs.push(stroke.hrs[idx]);
  }
  return { pts, hrs };
}

/**
 * Splits GPS samples into clean strokes at pause gaps (>12s between fixes or >45m jump),
 * keeping multi-letter GPS art (e.g. HI / JENNA) separated instead of slashing across letters.
 */
export function routeStrokesFromSamples(samples: readonly Sample[], maxPts = 320): RouteStroke[] {
  const raw: RouteStroke[] = [];
  let cur: RouteStroke | null = null;
  let prevT = 0;
  let prevLat = 0;
  let prevLon = 0;

  for (const s of samples) {
    if (typeof s.lat !== 'number' || typeof s.lon !== 'number') continue;
    if (!Number.isFinite(s.lat) || !Number.isFinite(s.lon)) continue;
    const hr = typeof s.hr === 'number' && Number.isFinite(s.hr) ? s.hr : 0;
    const split =
      cur !== null &&
      (s.t - prevT > STROKE_GAP_SEC || haversineM({ lat: prevLat, lon: prevLon }, { lat: s.lat, lon: s.lon }) > STROKE_GAP_M);
    if (!cur || split) {
      cur = { pts: [], hrs: [] };
      raw.push(cur);
    }
    cur.pts.push([s.lat, s.lon]);
    cur.hrs.push(hr);
    prevT = s.t;
    prevLat = s.lat;
    prevLon = s.lon;
  }

  if (!raw.length) return [];
  const multi = raw.filter((st) => st.pts.length >= 2);
  const strokes = multi.length ? multi : raw;
  const totalPts = strokes.reduce((sum, st) => sum + st.pts.length, 0);
  if (totalPts <= maxPts) return strokes;

  // Allocate budget proportionally across strokes, always preserving at least 2 endpoints per multi-point stroke
  const out: RouteStroke[] = [];
  let remainingBudget = maxPts;
  for (let i = 0; i < strokes.length; i++) {
    const st = strokes[i];
    if (st.pts.length <= 2) {
      out.push(st);
      remainingBudget = Math.max(0, remainingBudget - st.pts.length);
      continue;
    }
    const strokesLeft = strokes.length - i - 1;
    const minReserved = strokesLeft * 2;
    const share = i === strokes.length - 1
      ? remainingBudget
      : Math.round((st.pts.length / totalPts) * maxPts);
    const target = Math.max(2, Math.min(st.pts.length, Math.max(2, remainingBudget - minReserved), share));
    const thinned = thinStroke(st, target);
    out.push(thinned);
    remainingBudget = Math.max(0, remainingBudget - thinned.pts.length);
  }
  return out;
}

/** Web Mercator projection from WGS84 lat/lon to world pixel coordinates at `zoom`. */
export function latLonToWorldPx(lat: number, lon: number, zoom: number): [number, number] {
  const cLat = Math.max(-MAX_MERC_LAT, Math.min(MAX_MERC_LAT, lat));
  const scale = 256 * Math.pow(2, zoom);
  const x = ((lon + 180) / 360) * scale;
  const sinLat = Math.sin((cLat * Math.PI) / 180);
  const y = (0.5 - Math.log((1 + sinLat) / (1 - sinLat)) / (4 * Math.PI)) * scale;
  return [x, y];
}

export interface FitMapViewportOpts {
  width: number;
  height: number;
  safeTop: number;
  safeBottom: number;
  safeX: number;
  minZoom?: number;
  maxZoom?: number;
  maxTileZoom?: number;
}

/** Computes a fractional Web Mercator viewport centering the GPS track inside the safe map window. */
export function fitMapViewport(points: readonly LatLon[], opts: FitMapViewportOpts): MapViewport | null {
  if (points.length < 2) return null;
  let minX0 = Infinity;
  let maxX0 = -Infinity;
  let minY0 = Infinity;
  let maxY0 = -Infinity;

  for (const [lat, lon] of points) {
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) continue;
    const [x0, y0] = latLonToWorldPx(lat, lon, 0);
    if (x0 < minX0) minX0 = x0;
    if (x0 > maxX0) maxX0 = x0;
    if (y0 < minY0) minY0 = y0;
    if (y0 > maxY0) maxY0 = y0;
  }
  if (!Number.isFinite(minX0)) return null;

  const spanX0 = Math.max(maxX0 - minX0, 1e-6);
  const spanY0 = Math.max(maxY0 - minY0, 1e-6);
  const boxW = Math.max(40, opts.width - opts.safeX * 2);
  const boxH = Math.max(40, opts.height - opts.safeTop - opts.safeBottom);
  const rawZoom = Math.log2(Math.min(boxW / spanX0, boxH / spanY0));
  const minZ = opts.minZoom ?? 3;
  const maxZ = opts.maxZoom ?? 17.5;
  const zoom = Number.isFinite(rawZoom) ? Math.min(maxZ, Math.max(minZ, rawZoom)) : minZ;
  const tileZoom = Math.max(1, Math.min(opts.maxTileZoom ?? 16, Math.ceil(zoom)));

  const scale = Math.pow(2, zoom);
  const centerX = ((minX0 + maxX0) / 2) * scale;
  const centerY = ((minY0 + maxY0) / 2) * scale;
  const originX = centerX - opts.width / 2;
  const originY = centerY - (opts.safeTop + boxH / 2);

  return { tileZoom, zoom, originX, originY, width: opts.width, height: opts.height };
}

/** Projects a WGS84 lat/lon pair into canvas pixel coordinates for a fitted `MapViewport`. */
export function projectLatLonToViewport(lat: number, lon: number, vp: MapViewport): [number, number] {
  const [wx, wy] = latLonToWorldPx(lat, lon, vp.zoom);
  return [wx - vp.originX, wy - vp.originY];
}

/** Computes the tile grid covering `vp` and pixel offset/size to draw each tile seamlessly. */
export function visibleTileRange(vp: MapViewport): {
  z: number;
  minX: number;
  maxX: number;
  minY: number;
  maxY: number;
  tilePx: number;
  offsetX: number;
  offsetY: number;
} {
  const tilePx = 256 * Math.pow(2, vp.zoom - vp.tileZoom);
  const n = 1 << vp.tileZoom;
  const minX = Math.floor(vp.originX / tilePx);
  const maxX = Math.floor((vp.originX + vp.width) / tilePx);
  const minY = Math.max(0, Math.floor(vp.originY / tilePx));
  const maxY = Math.min(n - 1, Math.floor((vp.originY + vp.height) / tilePx));
  return {
    z: vp.tileZoom,
    minX,
    maxX,
    minY,
    maxY,
    tilePx,
    offsetX: -vp.originX,
    offsetY: -vp.originY,
  };
}

export interface ProjectedRoute {
  pts: [number, number][];
  start: [number, number];
  end: [number, number];
}

/**
 * Equirectangular projection fitted into a `w`×`h` box with `pad`, preserving the true aspect ratio
 * (longitude scaled by cos(lat)). Returns null for tracks with fewer than 2 points or no extent.
 */
export function projectRoute(route: readonly LatLon[], w: number, h: number, pad: number): ProjectedRoute | null {
  if (route.length < 2) return null;
  const lat0 = route.reduce((a, p) => a + p[0], 0) / route.length;
  const k = Math.cos((lat0 * Math.PI) / 180);
  const xs = route.map((p) => p[1] * k);
  const ys = route.map((p) => -p[0]);
  const minX = Math.min(...xs), maxX = Math.max(...xs);
  const minY = Math.min(...ys), maxY = Math.max(...ys);
  const spanX = maxX - minX, spanY = maxY - minY;
  if (spanX <= 0 && spanY <= 0) return null;
  const scale = Math.min((w - pad * 2) / Math.max(spanX, 1e-9), (h - pad * 2) / Math.max(spanY, 1e-9));
  const offX = (w - spanX * scale) / 2;
  const offY = (h - spanY * scale) / 2;
  const pts = route.map((_, i) => [offX + (xs[i] - minX) * scale, offY + (ys[i] - minY) * scale] as [number, number]);
  return { pts, start: pts[0], end: pts[pts.length - 1] };
}

/** Inline SVG route (no map tiles, works offline). Amber to match the Ruck colour. */
export function routeSvg(route: readonly LatLon[], w = 320, h = 200): string {
  const pr = projectRoute(route, w, h, 18);
  if (!pr) return '';
  const d = pr.pts.map((p, i) => `${i ? 'L' : 'M'}${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join('');
  return `<svg class="route-svg" viewBox="0 0 ${w} ${h}" role="img" aria-label="Route map" xmlns="http://www.w3.org/2000/svg">
    <path d="${d}" fill="none" stroke="rgba(245,158,11,.28)" stroke-width="9" stroke-linecap="round" stroke-linejoin="round"/>
    <path d="${d}" fill="none" stroke="#f59e0b" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/>
    <circle cx="${pr.start[0].toFixed(1)}" cy="${pr.start[1].toFixed(1)}" r="6" fill="#22c55e" stroke="#0b121b" stroke-width="2"/>
    <circle cx="${pr.end[0].toFixed(1)}" cy="${pr.end[1].toFixed(1)}" r="6" fill="#ef4444" stroke="#0b121b" stroke-width="2"/>
  </svg>`;
}
