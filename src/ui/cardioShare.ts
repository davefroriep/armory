import { shareImage } from '../lifts/share';
import {
  buildRuckMapBackdrop,
  getRuckSharePrefs,
  setRuckSharePrefs,
  type MapBackdrop,
  type RuckMapStyle,
} from '../workout/mapTiles';
import { drawCardioShareCard, type CardioShareModel } from '../workout/share';
import { openSheet, toast } from './lifts/kit';

export function cardioShareFilename(m: CardioShareModel, startEpochMs: number): string {
  const ymd = new Date(startEpochMs || Date.now()).toISOString().slice(0, 10);
  const slug = m.title.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'workout';
  return `cardio-${ymd}-${slug}.png`;
}

export function isOutdoorRuckCard(m: CardioShareModel): boolean {
  return m.mode === 'hr' && !m.isIndoorRuck && m.route.length >= 2;
}

/**
 * Draws `m` synchronously right away (offline vector fallback), then upgrades the canvas
 * to the live map backdrop once raster tiles load (unless `signal?.cancelled` is set).
 */
export async function paintCardioShareCanvas(
  ctx: CanvasRenderingContext2D,
  m: CardioShareModel,
  signal?: { cancelled: boolean },
): Promise<MapBackdrop | null> {
  drawCardioShareCard(ctx, m);
  if (!isOutdoorRuckCard(m)) return null;
  const prefs = getRuckSharePrefs();
  if (prefs.style === 'off') return null;

  const backdrop = await buildRuckMapBackdrop(m.route, prefs);
  if (signal?.cancelled || !backdrop) return null;
  drawCardioShareCard(ctx, m, { mapBackdrop: backdrop, routeColorMode: prefs.colorMode });
  return backdrop;
}

/** Preview + share the 1080×1350 cardio/HR shareable PNG card (draws instantly onto inline canvas). */
export async function openCardioShareCard(
  m: CardioShareModel,
  startEpochMs: number,
  onPrefsChanged?: () => void,
): Promise<void> {
  const hasMapControls = isOutdoorRuckCard(m);
  const mapBarHtml = hasMapControls
    ? `<div class="sc-map-bar" role="group" aria-label="Map style">
        <button type="button" class="sc-pill" data-map-style="light">Light</button>
        <button type="button" class="sc-pill" data-map-style="dark">Dark</button>
        <button type="button" class="sc-pill" data-map-style="satellite">Sat</button>
        <button type="button" class="sc-pill" data-map-style="off">Off</button>
        <button type="button" class="sc-pill" data-map-toggle="labels">Labels</button>
        ${m.hasHr ? `<button type="button" class="sc-pill" data-map-toggle="color">HR Color</button>` : ''}
      </div>`
    : '';

  const sh = openSheet(`<h3 class="sh-title">Workout card</h3><div class="sc-wrap"><canvas class="sc-cvs" width="1080" height="1350" aria-label="Workout share card"></canvas></div>
    ${mapBarHtml}
    <button class="btn primary big" data-share>Share</button><button class="btn big" data-ok>Close</button>`);
  const cvs = sh.body.querySelector<HTMLCanvasElement>('.sc-cvs')!;
  cvs.style.aspectRatio = '1080 / 1350';
  const btn = sh.body.querySelector<HTMLButtonElement>('[data-share]')!;
  sh.body.querySelector('[data-ok]')!.addEventListener('click', () => sh.close());

  const ctx = cvs.getContext('2d');
  let prefs = getRuckSharePrefs();
  let cachedBlob: Blob | null = null;
  let blobPromise: Promise<Blob> | null = null;
  let pendingMapPromise: Promise<void> | null = null;
  let paintGen = 0;
  let warmTimer: ReturnType<typeof setTimeout> | null = null;
  const backdropCache = new Map<string, MapBackdrop | null>();

  const encodePng = (): Promise<Blob> =>
    new Promise((resolve, reject) =>
      cvs.toBlob((b) => (b ? resolve(b) : reject(new Error('Could not render cardio share card'))), 'image/png'),
    );

  const scheduleWarmBlob = (): void => {
    if (warmTimer) clearTimeout(warmTimer);
    warmTimer = setTimeout(() => {
      if (!document.body.contains(sh.el) || cachedBlob || blobPromise) return;
      const p = encodePng();
      blobPromise = p;
      void p
        .then((b) => { cachedBlob = b; })
        .catch(() => {})
        .finally(() => { if (blobPromise === p) blobPromise = null; });
    }, 60);
  };

  const syncMapPills = (): void => {
    if (!hasMapControls) return;
    sh.body.querySelectorAll<HTMLButtonElement>('[data-map-style]').forEach((el) => {
      el.classList.toggle('on', el.dataset.mapStyle === prefs.style);
    });
    const labelsBtn = sh.body.querySelector<HTMLButtonElement>('[data-map-toggle="labels"]');
    if (labelsBtn) {
      labelsBtn.classList.toggle('on', prefs.style !== 'off' && prefs.showLabels);
      labelsBtn.disabled = prefs.style === 'off';
    }
    const colorBtn = sh.body.querySelector<HTMLButtonElement>('[data-map-toggle="color"]');
    if (colorBtn) {
      colorBtn.classList.toggle('on', prefs.style !== 'off' && prefs.colorMode === 'zone');
      colorBtn.disabled = prefs.style === 'off';
    }
  };

  const renderCard = (): void => {
    if (!ctx) return;
    const gen = ++paintGen;
    cachedBlob = null;
    blobPromise = null;
    syncMapPills();

    if (!hasMapControls || prefs.style === 'off') {
      drawCardioShareCard(ctx, m);
      pendingMapPromise = null;
      scheduleWarmBlob();
      return;
    }

    const cacheKey = `${prefs.style}:${prefs.showLabels ? 1 : 0}`;
    if (backdropCache.has(cacheKey)) {
      const hit = backdropCache.get(cacheKey) ?? null;
      drawCardioShareCard(ctx, m, hit ? { mapBackdrop: hit, routeColorMode: prefs.colorMode } : undefined);
      pendingMapPromise = null;
      scheduleWarmBlob();
      return;
    }

    // Immediate offline vector draw while tiles stream in
    drawCardioShareCard(ctx, m);
    const curStyle = prefs.style;
    const curLabels = prefs.showLabels;
    const curColor = prefs.colorMode;
    const task = buildRuckMapBackdrop(m.route, { style: curStyle, showLabels: curLabels })
      .then((backdrop) => {
        backdropCache.set(cacheKey, backdrop);
        if (!document.body.contains(sh.el) || gen !== paintGen) return;
        if (backdrop) {
          drawCardioShareCard(ctx, m, { mapBackdrop: backdrop, routeColorMode: curColor });
        }
        scheduleWarmBlob();
      })
      .finally(() => {
        if (pendingMapPromise === task) pendingMapPromise = null;
      });
    pendingMapPromise = task;
  };

  if (hasMapControls) {
    sh.body.querySelector('.sc-map-bar')?.addEventListener('click', (ev) => {
      const t = (ev.target as HTMLElement).closest<HTMLButtonElement>('button');
      if (!t || t.disabled) return;
      if (t.dataset.mapStyle) {
        prefs = setRuckSharePrefs({ style: t.dataset.mapStyle as RuckMapStyle });
        onPrefsChanged?.();
        renderCard();
      } else if (t.dataset.mapToggle === 'labels') {
        prefs = setRuckSharePrefs({ showLabels: !prefs.showLabels });
        onPrefsChanged?.();
        renderCard();
      } else if (t.dataset.mapToggle === 'color') {
        prefs = setRuckSharePrefs({ colorMode: prefs.colorMode === 'zone' ? 'amber' : 'zone' });
        onPrefsChanged?.();
        renderCard();
      }
    });
  }

  renderCard();

  const filename = cardioShareFilename(m, startEpochMs);
  btn.addEventListener('click', async () => {
    if (btn.disabled) return;
    btn.disabled = true;
    try {
      if (pendingMapPromise) await pendingMapPromise;
      const blob = cachedBlob ?? (blobPromise ? await blobPromise : await encodePng());
      cachedBlob = blob;
      const r = await shareImage(blob, filename, `${m.title} · Armory Fit`);
      if (r === 'saved') toast('Card saved to downloads');
    } catch (e) {
      if ((e as Error).name !== 'AbortError') toast('Could not share the card');
    } finally {
      if (document.body.contains(sh.el)) btn.disabled = false;
    }
  });

  const obs = new MutationObserver(() => {
    if (!document.body.contains(sh.el)) {
      if (warmTimer) clearTimeout(warmTimer);
      paintGen++;
      obs.disconnect();
    }
  });
  obs.observe(document.body, { childList: true });
}
