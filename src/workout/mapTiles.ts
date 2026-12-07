import { fitMapViewport, visibleTileRange, type LatLon, type MapViewport } from '../domain/route';

export type RuckMapStyle = 'light' | 'dark' | 'satellite' | 'off';
export type RuckRouteColorMode = 'amber' | 'zone';

export interface RuckSharePrefs {
  style: RuckMapStyle;
  showLabels: boolean;
  colorMode: RuckRouteColorMode;
}

export interface MapBackdrop {
  canvas: HTMLCanvasElement;
  viewport: MapViewport;
  style: Exclude<RuckMapStyle, 'off'>;
  showLabels: boolean;
  attribution: string;
}

const PREFS_KEY = 'armory.ruck.share.v1';
const DEFAULT_PREFS: RuckSharePrefs = {
  style: 'light',
  showLabels: true,
  colorMode: 'amber',
};

const VALID_STYLES = new Set<RuckMapStyle>(['light', 'dark', 'satellite', 'off']);
const VALID_COLORS = new Set<RuckRouteColorMode>(['amber', 'zone']);

export function getRuckSharePrefs(): RuckSharePrefs {
  if (typeof localStorage === 'undefined') return { ...DEFAULT_PREFS };
  try {
    const raw = localStorage.getItem(PREFS_KEY);
    if (!raw) return { ...DEFAULT_PREFS };
    const parsed = JSON.parse(raw) as Partial<RuckSharePrefs>;
    return {
      style: parsed.style && VALID_STYLES.has(parsed.style) ? parsed.style : DEFAULT_PREFS.style,
      showLabels: typeof parsed.showLabels === 'boolean' ? parsed.showLabels : DEFAULT_PREFS.showLabels,
      colorMode: parsed.colorMode && VALID_COLORS.has(parsed.colorMode) ? parsed.colorMode : DEFAULT_PREFS.colorMode,
    };
  } catch {
    return { ...DEFAULT_PREFS };
  }
}

export function setRuckSharePrefs(patch: Partial<RuckSharePrefs>): RuckSharePrefs {
  const cur = getRuckSharePrefs();
  const next: RuckSharePrefs = {
    style: patch.style && VALID_STYLES.has(patch.style) ? patch.style : cur.style,
    showLabels: typeof patch.showLabels === 'boolean' ? patch.showLabels : cur.showLabels,
    colorMode: patch.colorMode && VALID_COLORS.has(patch.colorMode) ? patch.colorMode : cur.colorMode,
  };
  if (typeof localStorage !== 'undefined') {
    try {
      localStorage.setItem(PREFS_KEY, JSON.stringify(next));
    } catch {
      // ignore storage quota / private mode failures
    }
  }
  return next;
}

interface TileSpec {
  maxTileZoom: number;
  attribution: string;
  baseColor: string;
  baseUrl: (z: number, x: number, y: number) => string;
  fallbackUrl?: (z: number, x: number, y: number) => string;
  overlayUrl?: (z: number, x: number, y: number) => string;
}

function tileSpecFor(style: Exclude<RuckMapStyle, 'off'>, showLabels: boolean): TileSpec {
  if (style === 'light') {
    if (showLabels) {
      return {
        maxTileZoom: 16,
        attribution: '© Esri · OpenStreetMap',
        baseColor: '#f2efe9',
        baseUrl: (z, x, y) => `https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/${z}/${y}/${x}`,
        fallbackUrl: (z, x, y) => `https://tile.openstreetmap.org/${z}/${x}/${y}.png`,
      };
    }
    return {
      maxTileZoom: 16,
      attribution: '© Esri',
      baseColor: '#f2efe9',
      baseUrl: (z, x, y) => `https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/${z}/${y}/${x}`,
    };
  }

  if (style === 'dark') {
    return {
      maxTileZoom: 16,
      attribution: '© Esri',
      baseColor: '#0b1118',
      baseUrl: (z, x, y) => `https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/${z}/${y}/${x}`,
      overlayUrl: showLabels
        ? (z, x, y) => `https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/${z}/${y}/${x}`
        : undefined,
    };
  }

  // satellite
  return {
    maxTileZoom: showLabels ? 16 : 17,
    attribution: '© Esri',
    baseColor: '#0b1118',
    baseUrl: (z, x, y) => `https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/${z}/${y}/${x}`,
    overlayUrl: showLabels
      ? (z, x, y) => `https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/${z}/${y}/${x}`
      : undefined,
  };
}

const MAX_CACHE_TILES = 250;
const tileCache = new Map<string, HTMLImageElement>();

function cachePut(url: string, img: HTMLImageElement): void {
  if (tileCache.has(url)) {
    tileCache.delete(url);
  } else if (tileCache.size >= MAX_CACHE_TILES) {
    const oldest = tileCache.keys().next().value;
    if (oldest !== undefined) tileCache.delete(oldest);
  }
  tileCache.set(url, img);
}

export function loadTileImage(url: string, timeoutMs = 4500): Promise<HTMLImageElement | null> {
  const cached = tileCache.get(url);
  if (cached) {
    tileCache.delete(url);
    tileCache.set(url, cached);
    return Promise.resolve(cached);
  }
  if (typeof Image === 'undefined') return Promise.resolve(null);

  return new Promise((resolve) => {
    const img = new Image();
    img.crossOrigin = 'anonymous';
    let settled = false;
    const done = (ok: boolean): void => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      img.onload = null;
      img.onerror = null;
      if (ok && img.naturalWidth > 0) {
        cachePut(url, img);
        resolve(img);
      } else {
        resolve(null);
      }
    };
    const timer = setTimeout(() => done(false), timeoutMs);
    img.onload = () => done(true);
    img.onerror = () => done(false);
    img.src = url;
  });
}

/**
 * Fetches CORS-safe raster tiles centered on `route` and composites them into an offscreen
 * `width × height` canvas. Returns `null` when offline, disabled (`style === 'off'`), or <50% of base tiles load.
 */
export async function buildRuckMapBackdrop(
  route: readonly LatLon[],
  prefs: Pick<RuckSharePrefs, 'style' | 'showLabels'>,
  width = 1080,
  height = 1350,
): Promise<MapBackdrop | null> {
  if (typeof document === 'undefined' || prefs.style === 'off' || route.length < 2) return null;

  const spec = tileSpecFor(prefs.style, prefs.showLabels);
  const vp = fitMapViewport(route, {
    width,
    height,
    safeTop: 398,
    safeBottom: 414,
    safeX: 84,
    maxTileZoom: spec.maxTileZoom,
  });
  if (!vp) return null;

  const range = visibleTileRange(vp);
  const cols = range.maxX - range.minX + 1;
  const rows = range.maxY - range.minY + 1;
  const total = cols * rows;
  if (total <= 0 || total > 64) return null;

  const n = 1 << range.z;
  const coords: { tx: number; wx: number; ty: number }[] = [];
  for (let ty = range.minY; ty <= range.maxY; ty++) {
    for (let tx = range.minX; tx <= range.maxX; tx++) {
      const wx = ((tx % n) + n) % n;
      coords.push({ tx, wx, ty });
    }
  }

  const baseImgs = await Promise.all(
    coords.map(async ({ wx, ty }) => {
      const img = await loadTileImage(spec.baseUrl(range.z, wx, ty));
      if (img || !spec.fallbackUrl) return img;
      return loadTileImage(spec.fallbackUrl(range.z, wx, ty));
    }),
  );

  const loaded = baseImgs.filter((im): im is HTMLImageElement => im !== null).length;
  if (loaded < Math.ceil(total / 2)) return null;

  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;

  ctx.fillStyle = spec.baseColor;
  ctx.fillRect(0, 0, width, height);

  const drawSize = range.tilePx + 0.6;
  coords.forEach(({ tx, ty }, idx) => {
    const im = baseImgs[idx];
    if (!im) return;
    const dx = tx * range.tilePx + range.offsetX;
    const dy = ty * range.tilePx + range.offsetY;
    ctx.drawImage(im, dx, dy, drawSize, drawSize);
  });

  if (spec.overlayUrl) {
    const overlayImgs = await Promise.all(coords.map(({ wx, ty }) => loadTileImage(spec.overlayUrl!(range.z, wx, ty))));
    coords.forEach(({ tx, ty }, idx) => {
      const im = overlayImgs[idx];
      if (!im) return;
      const dx = tx * range.tilePx + range.offsetX;
      const dy = ty * range.tilePx + range.offsetY;
      ctx.drawImage(im, dx, dy, drawSize, drawSize);
    });
  }

  return {
    canvas,
    viewport: vp,
    style: prefs.style,
    showLabels: prefs.showLabels,
    attribution: spec.attribution,
  };
}
