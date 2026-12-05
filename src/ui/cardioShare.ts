import { shareImage } from '../lifts/share';
import { drawCardioShareCard, type CardioShareModel } from '../workout/share';
import { openSheet, toast } from './lifts/kit';

export function cardioShareFilename(m: CardioShareModel, startEpochMs: number): string {
  const ymd = new Date(startEpochMs || Date.now()).toISOString().slice(0, 10);
  const slug = m.title.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'workout';
  return `cardio-${ymd}-${slug}.png`;
}

/** Preview + share the 1080×1350 cardio/HR shareable PNG card (draws instantly onto inline canvas). */
export async function openCardioShareCard(m: CardioShareModel, startEpochMs: number): Promise<void> {
  const sh = openSheet(`<h3 class="sh-title">Workout card</h3><div class="sc-wrap"><canvas class="sc-cvs" width="1080" height="1350" aria-label="Workout share card"></canvas></div>
    <button class="btn primary big" data-share>Share</button><button class="btn big" data-ok>Close</button>`);
  const cvs = sh.body.querySelector<HTMLCanvasElement>('.sc-cvs')!;
  cvs.style.aspectRatio = '1080 / 1350';
  const btn = sh.body.querySelector<HTMLButtonElement>('[data-share]')!;
  sh.body.querySelector('[data-ok]')!.addEventListener('click', () => sh.close());

  const ctx = cvs.getContext('2d');
  if (ctx) drawCardioShareCard(ctx, m);

  let cachedBlob: Blob | null = null;
  let blobPromise: Promise<Blob> | null = null;
  const encodePng = (): Promise<Blob> =>
    new Promise((resolve, reject) =>
      cvs.toBlob((b) => (b ? resolve(b) : reject(new Error('Could not render cardio share card'))), 'image/png'),
    );

  const warmTimer = setTimeout(() => {
    if (!document.body.contains(sh.el) || cachedBlob || blobPromise) return;
    const p = encodePng();
    blobPromise = p;
    void p
      .then((b) => { cachedBlob = b; })
      .catch(() => {})
      .finally(() => { if (blobPromise === p) blobPromise = null; });
  }, 60);

  const filename = cardioShareFilename(m, startEpochMs);
  btn.addEventListener('click', async () => {
    if (btn.disabled) return;
    btn.disabled = true;
    try {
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
      clearTimeout(warmTimer);
      obs.disconnect();
    }
  });
  obs.observe(document.body, { childList: true });
}
