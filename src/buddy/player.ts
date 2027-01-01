// Clip player sheet: Range-206 seekable playback + bar-path overlay, rep pills, speed, load badge, delete.

import {
  attachBarPathOverlay,
  formatLoadReadout,
  type BarPathOverlay,
  type BarPathOverlayStatus,
  type RackAnalyticsSidecar,
  type RackLoadSidecar,
} from '../rackclip';
import { armConfirm, h, openSheet, type SheetHandle } from './dom';
import { buildRepRows, describeBuddyError, summarizeAnalytics } from './status';

export interface PlayerData {
  videoUrl: string;
  analytics: RackAnalyticsSidecar | null;
  load: RackLoadSidecar | null;
}

export interface PlayerOptions {
  title: string;
  load: () => Promise<PlayerData>;
  pathOn: boolean;
  speed: 0.5 | 1;
  onPrefs: (patch: { pathOn?: boolean; speed?: 0.5 | 1 }) => void;
  onDelete: () => Promise<void>;
}

export interface PlayerHandle { close(): void; readonly video: HTMLVideoElement }

export function openPlayer(opts: PlayerOptions): PlayerHandle {
  const video = h('video', { class: 'rb-pvideo', playsinline: true, 'webkit-playsinline': true, controls: true, preload: 'metadata' });
  video.muted = false;
  const vwrap = h('div', { class: 'rb-vwrap' }, video);
  const msg = h('p', { class: 'rb-player-msg', role: 'status', 'aria-live': 'polite' }, 'Loading clip…');
  const pathBtn = h('button', { class: 'rb-pill', type: 'button', 'aria-pressed': 'false', hidden: true, 'data-testid': 'path-toggle' }, '〰 Path');
  const speedBtns = ([0.5, 1] as const).map((s) =>
    h('button', { class: 'rb-pill', type: 'button', 'aria-pressed': String(s === opts.speed), 'data-speed': String(s) }, `${s}x`),
  );
  const loadBadge = h('span', { class: 'rb-load', hidden: true });
  const summary = h('p', { class: 'rb-summary' });
  const reps = h('div', { class: 'rb-reps', role: 'group', 'aria-label': 'Reps' });
  const delBtn = h('button', { class: 'rb-btn rb-btn-danger', type: 'button', 'data-testid': 'player-delete' }, 'Delete clip');
  const closeBtn = h('button', { class: 'rb-icon-btn', type: 'button', 'aria-label': 'Close player' }, '✕');

  const card = h('div', { class: 'rb-sheet-card rb-player' },
    h('header', { class: 'rb-sheet-head' }, h('h2', null, opts.title), closeBtn),
    vwrap,
    h('div', { class: 'rb-pbar' }, pathBtn, h('span', { class: 'rb-seg' }, ...speedBtns), loadBadge),
    summary,
    reps,
    msg,
    h('footer', { class: 'rb-sheet-foot' }, delBtn),
  );

  let overlay: BarPathOverlay | null = null;
  let pathOn = opts.pathOn;
  let closed = false;
  let rows: ReturnType<typeof buildRepRows> = [];
  const repBtns: HTMLButtonElement[] = [];

  const sheet: SheetHandle = openSheet(card, {
    label: 'Clip player',
    className: 'rb-sheet-player',
    onClose: () => {
      closed = true;
      overlay?.destroy();
      overlay = null;
      video.pause();
      video.removeAttribute('src');
      video.load();
    },
  });
  closeBtn.addEventListener('click', () => sheet.close());

  const setSpeed = (s: 0.5 | 1): void => {
    video.defaultPlaybackRate = s;
    video.playbackRate = s;
    for (const b of speedBtns) b.setAttribute('aria-pressed', String(Number(b.dataset.speed) === s));
  };
  for (const b of speedBtns) {
    b.addEventListener('click', () => {
      const s = Number(b.dataset.speed) === 0.5 ? 0.5 : 1;
      setSpeed(s);
      opts.onPrefs({ speed: s });
    });
  }
  setSpeed(opts.speed);

  const onOverlayStatus = (st: BarPathOverlayStatus): void => {
    if (st === 'stale') {
      pathBtn.disabled = true;
      pathBtn.textContent = '〰 Path unavailable';
    }
  };

  pathBtn.addEventListener('click', () => {
    if (!overlay || pathBtn.disabled) return;
    pathOn = !pathOn;
    overlay.setVisible(pathOn);
    pathBtn.setAttribute('aria-pressed', String(pathOn));
    opts.onPrefs({ pathOn });
  });

  const highlightRep = (): void => {
    const t = video.currentTime;
    let active = -1;
    rows.forEach((r, i) => {
      if (t >= r.startSec - 0.05 && t <= r.endSec + 0.05) active = i;
    });
    repBtns.forEach((b, i) => b.classList.toggle('is-active', i === active));
  };
  video.addEventListener('timeupdate', highlightRep);
  video.addEventListener('seeked', highlightRep);

  delBtn.addEventListener('click', async () => {
    if (!armConfirm(delBtn, 'Delete clip', 'Tap again to delete')) return;
    delBtn.disabled = true;
    delBtn.textContent = 'Deleting…';
    try {
      await opts.onDelete();
      sheet.close();
    } catch (err) {
      delBtn.disabled = false;
      delBtn.textContent = 'Delete clip';
      msg.textContent = `Delete failed: ${describeBuddyError(err)}`;
      msg.classList.add('is-err');
    }
  });

  video.addEventListener('error', () => {
    if (closed || !video.getAttribute('src')) return;
    const code = video.error?.code ?? 0;
    msg.textContent = `Video failed to load${code ? ` (media error ${code})` : ''}. Check your connection and reopen the clip.`;
    msg.classList.add('is-err');
  });

  void (async () => {
    let data: PlayerData;
    try {
      data = await opts.load();
    } catch (err) {
      if (closed) return;
      msg.textContent = `Could not load this clip: ${describeBuddyError(err)}`;
      msg.classList.add('is-err');
      return;
    }
    if (closed) return;
    video.src = data.videoUrl;
    msg.textContent = '';
    const a = data.analytics;
    summary.textContent = summarizeAnalytics(a) || 'Analysis not available for this clip.';
    const readout = formatLoadReadout(data.load);
    if (readout) {
      loadBadge.hidden = false;
      loadBadge.textContent = readout.text;
      loadBadge.classList.toggle('is-tentative', readout.tentative);
      loadBadge.classList.toggle('is-mismatch', readout.mismatch);
    }
    rows = buildRepRows(a);
    for (const r of rows) {
      const b = h('button', { class: 'rb-rep', type: 'button', 'data-rep': String(r.n), title: `Jump to ${r.label}` },
        h('b', null, r.label), ' ', r.text);
      b.addEventListener('click', () => {
        video.currentTime = Math.max(0, r.startSec - 0.2);
        void video.play().catch((e) => console.warn('[buddy] play() blocked', e));
      });
      repBtns.push(b);
      reps.appendChild(b);
    }
    if (a && a.mode !== 'hold') {
      try {
        overlay = attachBarPathOverlay(video, { onStatus: onOverlayStatus, zIndex: 2 });
        const plan = overlay.setData({ barPath: a.barPath, reps: a.reps, mode: a.mode, clipDurSec: a.clipDurSec ?? null });
        if (plan.status === 'ready') {
          pathBtn.hidden = false;
          pathBtn.setAttribute('aria-pressed', String(pathOn));
          overlay.setVisible(pathOn);
        } else if (plan.status === 'empty') {
          pathBtn.hidden = false;
          pathBtn.disabled = true;
          pathBtn.textContent = '〰 No bar path';
        }
      } catch (err) {
        console.error('[buddy] bar path overlay failed', err);
        pathBtn.hidden = false;
        pathBtn.disabled = true;
        pathBtn.textContent = '〰 Path failed';
      }
    }
  })();

  return { close: () => sheet.close(), video };
}
