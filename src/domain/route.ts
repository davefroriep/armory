import type { Sample } from '../types';

export type LatLon = [lat: number, lon: number];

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
