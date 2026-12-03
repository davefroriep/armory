import { shareImage } from '../lifts/share';
import { renderCardioShareCard, type CardioShareModel } from '../workout/share';
import { esc } from './dom';
import { openSheet, toast } from './lifts/kit';

export function cardioShareFilename(m: CardioShareModel, startEpochMs: number): string {
  const ymd = new Date(startEpochMs || Date.now()).toISOString().slice(0, 10);
  const slug = m.title.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'workout';
  return `cardio-${ymd}-${slug}.png`;
}

/** Preview + share the 1080×1350 cardio/HR shareable PNG card. */
export async function openCardioShareCard(m: CardioShareModel, startEpochMs: number): Promise<void> {
  const sh = openSheet(`<h3 class="sh-title">Workout card</h3><div class="sc-wrap"><div class="sc-load"><span class="spinner"></span></div></div>
    <button class="btn primary big" data-share disabled>Share</button><button class="btn big" data-ok>Close</button>`);
  const wrap = sh.body.querySelector<HTMLElement>('.sc-wrap')!;
  const btn = sh.body.querySelector<HTMLButtonElement>('[data-share]')!;
  sh.body.querySelector('[data-ok]')!.addEventListener('click', () => sh.close());

  let blob: Blob;
  try {
    blob = await renderCardioShareCard(m);
  } catch (e) {
    wrap.innerHTML = `<div class="empty">${esc((e as Error).message)}</div>`;
    return;
  }

  if (!document.body.contains(sh.el)) return;
  const url = URL.createObjectURL(blob);
  wrap.innerHTML = `<img class="sc-img" src="${url}" alt="Workout share card">`;
  btn.disabled = false;

  const filename = cardioShareFilename(m, startEpochMs);
  btn.addEventListener('click', async () => {
    if (btn.disabled) return;
    btn.disabled = true;
    try {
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
      URL.revokeObjectURL(url);
      obs.disconnect();
    }
  });
  obs.observe(document.body, { childList: true });
}
