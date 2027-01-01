// Full-screen 100dvh native-camera clip player: edge-to-edge Range-206 playback + letterbox-aware
// bar-path overlay, floating translucent pill HUD, tappable R1..RN pills, Rep Details bottom sheet,
// 0.5x/1x speed, load badge, and 2-tap delete.

import {
  attachBarPathOverlay,
  formatLoadReadout,
  type BarPathOverlay,
  type BarPathOverlayStatus,
  type RackAnalyticsSidecar,
  type RackLoadSidecar,
} from '../rackclip';
import { append, armConfirm, h, openSheet, type SheetHandle } from './dom';
import { buildRepRows, describeBuddyError, formatClock, formatSec, summarizeAnalytics } from './status';

export interface PlayerData {
  videoUrl: string;
  analytics: RackAnalyticsSidecar | null;
  load: RackLoadSidecar | null;
  exName?: string;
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
  const video = h('video', {
    class: 'rb-pvideo',
    playsinline: true,
    'webkit-playsinline': true,
    preload: 'metadata',
  });
  video.muted = false;

  const centerPlay = h('button', {
    class: 'rb-center-play',
    type: 'button',
    'aria-label': 'Play or pause',
    hidden: true,
  }, '▶');
  const vwrap = h('div', { class: 'rb-vwrap' }, video, centerPlay);

  const titleEl = h('span', { class: 'rb-p-title', 'data-testid': 'player-title' }, opts.title);
  const loadBadge = h('span', { class: 'rb-load', hidden: true });
  const delBtn = h('button', {
    class: 'rb-fpill rb-fpill-danger',
    type: 'button',
    'data-testid': 'player-delete',
  }, 'Delete');
  const closeBtn = h('button', {
    class: 'rb-fpill rb-fpill-icon',
    type: 'button',
    'aria-label': 'Close player',
  }, '✕');

  const topBar = h('header', { class: 'rb-p-top' },
    h('div', { class: 'rb-p-top-left' }, h('div', { class: 'rb-fpill rb-fpill-title' }, titleEl), loadBadge),
    h('div', { class: 'rb-p-top-right' }, delBtn, closeBtn),
  );

  const msg = h('p', { class: 'rb-player-msg', role: 'status', 'aria-live': 'polite' }, 'Loading clip…');
  const playBtn = h('button', {
    class: 'rb-fpill rb-fpill-icon rb-p-playbtn',
    type: 'button',
    'aria-label': 'Play',
    'data-testid': 'player-play',
  }, '▶');
  const scrubber = h('input', {
    class: 'rb-scrubber',
    type: 'range',
    min: '0',
    max: '100',
    step: '0.01',
    value: '0',
    'aria-label': 'Seek video',
  });
  const timeEl = h('span', { class: 'rb-p-time' }, '0:00 / 0:00');
  const scrubRow = h('div', { class: 'rb-p-scrub' }, playBtn, scrubber, timeEl);

  const repScroll = h('div', { class: 'rb-p-reps', role: 'group', 'aria-label': 'Reps' });
  const detailsBtn = h('button', {
    class: 'rb-fpill rb-fpill-sm',
    type: 'button',
    hidden: true,
    'data-testid': 'rep-details-btn',
  }, 'Details ▾');
  const repRow = h('div', { class: 'rb-p-repbar', hidden: true }, repScroll, detailsBtn);

  const pathBtn = h('button', {
    class: 'rb-fpill rb-fpill-sm',
    type: 'button',
    'aria-pressed': 'false',
    hidden: true,
    'data-testid': 'path-toggle',
  }, '〰 Path');
  const speedBtns = ([0.5, 1] as const).map((s) =>
    h('button', {
      class: 'rb-fpill rb-fpill-sm',
      type: 'button',
      'aria-pressed': String(s === opts.speed),
      'data-speed': String(s),
    }, `${s}x`),
  );
  const summaryPill = h('span', { class: 'rb-p-summary', hidden: true });
  const actionRow = h('div', { class: 'rb-p-actions' },
    pathBtn,
    h('span', { class: 'rb-seg' }, ...speedBtns),
    summaryPill,
  );

  const bottomBar = h('div', { class: 'rb-p-bottom' }, msg, repRow, scrubRow, actionRow);

  const stage = h('div', { class: 'rb-player-full', 'data-testid': 'player-stage' },
    vwrap,
    h('div', { class: 'rb-scrim-top', 'aria-hidden': 'true' }),
    h('div', { class: 'rb-scrim-bottom', 'aria-hidden': 'true' }),
    topBar,
    bottomBar,
  );

  let overlay: BarPathOverlay | null = null;
  let pathOn = opts.pathOn;
  let closed = false;
  let seeking = false;
  let analytics: RackAnalyticsSidecar | null = null;
  let rows: ReturnType<typeof buildRepRows> = [];
  const repBtns: HTMLButtonElement[] = [];

  const sheet: SheetHandle = openSheet(stage, {
    label: 'Clip player',
    className: 'rb-sheet-fullscreen',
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

  const syncPlayUi = (): void => {
    const paused = video.paused || video.ended;
    playBtn.textContent = paused ? '▶' : '❚❚';
    playBtn.setAttribute('aria-label', paused ? 'Play' : 'Pause');
    centerPlay.hidden = !paused || !video.getAttribute('src');
  };

  const togglePlay = (): void => {
    if (!video.getAttribute('src')) return;
    if (video.paused || video.ended) {
      if (video.ended) video.currentTime = 0;
      void video.play().catch((e) => console.warn('[buddy] play() blocked', e));
    } else {
      video.pause();
    }
  };

  playBtn.addEventListener('click', togglePlay);
  centerPlay.addEventListener('click', togglePlay);
  video.addEventListener('click', togglePlay);

  const syncTimeUi = (): void => {
    const dur = Number.isFinite(video.duration) && video.duration > 0 ? video.duration : 0;
    const cur = Number.isFinite(video.currentTime) ? video.currentTime : 0;
    if (!seeking) {
      scrubber.max = dur > 0 ? String(dur) : '100';
      scrubber.value = dur > 0 ? String(Math.min(dur, cur)) : '0';
    }
    timeEl.textContent = `${formatClock(cur)} / ${formatClock(dur)}`;
  };

  scrubber.addEventListener('pointerdown', () => { seeking = true; });
  scrubber.addEventListener('pointerup', () => { seeking = false; });
  scrubber.addEventListener('input', () => {
    const v = Number(scrubber.value);
    if (Number.isFinite(v)) video.currentTime = v;
    syncTimeUi();
  });
  scrubber.addEventListener('change', () => { seeking = false; });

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
    syncTimeUi();
    const t = video.currentTime;
    let active = -1;
    rows.forEach((r, i) => {
      if (t >= r.startSec - 0.05 && t <= r.endSec + 0.05) active = i;
    });
    repBtns.forEach((b, i) => b.classList.toggle('is-active', i === active));
  };
  video.addEventListener('timeupdate', highlightRep);
  video.addEventListener('seeked', highlightRep);
  video.addEventListener('loadedmetadata', () => {
    syncTimeUi();
    syncPlayUi();
  });
  video.addEventListener('play', syncPlayUi);
  video.addEventListener('pause', syncPlayUi);
  video.addEventListener('ended', syncPlayUi);

  const jumpToRep = (startSec: number): void => {
    video.currentTime = Math.max(0, startSec - 0.15);
    void video.play().catch((e) => console.warn('[buddy] play() blocked', e));
  };

  const openRepDetailsSheet = (): void => {
    if (!analytics) return;
    const closeDetails = h('button', { class: 'rb-icon-btn', type: 'button', 'aria-label': 'Close rep details' }, '✕');
    const summaryText = summarizeAnalytics(analytics);
    const listEl = h('ol', { class: 'rb-rep-detail-list' });
    for (const r of rows) {
      const btn = h('button', { class: 'rb-rep-detail-row', type: 'button', 'data-rep': String(r.n) },
        h('span', { class: 'rb-rep-detail-n' }, r.label),
        h('span', { class: 'rb-rep-detail-vals' }, `↓ ${r.downSec.toFixed(1)} s · ↑ ${r.upSec.toFixed(1)} s${r.pauseSec >= 0.15 ? ` · ⏸ ${r.pauseSec.toFixed(1)} s` : ''}`),
        h('span', { class: 'rb-rep-detail-ts' }, `${formatClock(r.startSec)}`),
      );
      btn.addEventListener('click', () => {
        detailSheet.close();
        jumpToRep(r.startSec);
      });
      listEl.appendChild(h('li', null, btn));
    }

    const uni = analytics.unilateral;
    const uniEl = uni
      ? h('p', { class: 'rb-muted' },
        `Side A: ${uni.sideA.reps} reps (avg ↑${formatSec(uni.sideA.avgUpSec)}) · Side B: ${uni.sideB.reps} reps (avg ↑${formatSec(uni.sideB.avgUpSec)})`)
      : null;

    const card = h('div', { class: 'rb-sheet-card rb-rep-details', 'data-testid': 'rep-details-sheet' },
      h('header', { class: 'rb-sheet-head' }, h('h2', null, 'Rep timing'), closeDetails),
      summaryText ? h('p', { class: 'rb-summary' }, summaryText) : null,
      uniEl,
      listEl,
    );
    const detailSheet = openSheet(card, { label: 'Rep timing details' });
    closeDetails.addEventListener('click', () => detailSheet.close());
  };
  detailsBtn.addEventListener('click', openRepDetailsSheet);

  delBtn.addEventListener('click', async () => {
    if (!armConfirm(delBtn, 'Delete', 'Confirm?')) return;
    delBtn.disabled = true;
    delBtn.textContent = 'Deleting…';
    try {
      await opts.onDelete();
      sheet.close();
    } catch (err) {
      delBtn.disabled = false;
      delBtn.textContent = 'Delete';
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
    analytics = data.analytics;
    if (data.exName && !opts.title.includes(data.exName)) {
      titleEl.textContent = data.exName;
    }
    const a = data.analytics;
    const sum = summarizeAnalytics(a);
    if (sum) {
      summaryPill.hidden = false;
      summaryPill.textContent = sum;
    }
    const readout = formatLoadReadout(data.load);
    if (readout) {
      loadBadge.hidden = false;
      loadBadge.textContent = readout.text;
      loadBadge.classList.toggle('is-tentative', readout.tentative);
      loadBadge.classList.toggle('is-mismatch', readout.mismatch);
    }
    rows = buildRepRows(a);
    if (rows.length) {
      repRow.hidden = false;
      detailsBtn.hidden = false;
      for (const r of rows) {
        const b = h('button', {
          class: 'rb-rep-pill',
          type: 'button',
          'data-rep': String(r.n),
          title: `Jump to ${r.label} (${r.text})`,
        }, r.label);
        b.addEventListener('click', () => jumpToRep(r.startSec));
        repBtns.push(b);
        append(repScroll, b);
      }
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
    syncPlayUi();
  })();

  return { close: () => sheet.close(), video };
}
