import { sessionStats } from '../../lifts/calc';
import { gymCam } from '../../lifts/gymCam';
import { getPlayableNativeVideoUrl, isNative } from '../../native/service';
import { getSamples, getMeta } from '../../store/db';
import { hrSummary } from '../../lifts/intervals';
import { renderShareCard, selectHighlightClips, shareImage, shareUrl, type ShareHighlightPreset } from '../../lifts/share';
import { liftSettings } from '../../lifts/settings';
import { lifts } from '../../lifts/store';
import { fmtDuration, fmtVolume, sessionPRs } from '../../lifts/summary';
import type { LiftSession } from '../../lifts/types';
import type { WorkoutMeta } from '../../types';
import { ICON, esc, hms } from '../dom';
import { openSheet, toast } from './kit';

export const stat = (label: string, value: string): string => `<div><small>${label}</small><b>${value}</b></div>`;

/** Compact history row for a finished session. */
export function sessionRow(s: LiftSession): string {
  const unit = liftSettings().unit;
  const st = sessionStats(s, lifts.exOrStub);
  const pr = sessionPRs(s, lifts.prs()).count;
  const names = s.exs.filter((e) => e.sets.some((x) => x.done)).map((e) => lifts.exOrStub(e.exId).name);
  const d = new Date(s.startMs);
  return `<a class="hrow" href="#/strength/workout/${s.id}">
    <span class="hdate"><b>${d.getDate()}</b><small>${d.toLocaleDateString([], { month: 'short' })}</small></span>
    <span class="hmain"><b>${esc(s.name)}${pr ? ` <em class="prpill">★ ${pr}</em>` : ''}</b>
      <small>${esc(names.slice(0, 3).join(' · '))}${names.length > 3 ? ` · +${names.length - 3}` : ''}</small>
      <small class="hstats">${fmtDuration(st.durationSec)} · ${st.sets} sets · ${fmtVolume(st.volumeKg, unit)}</small></span>
    <span class="chev">›</span></a>`;
}

/** Compact history row for a saved Ruck session. */
export function ruckRow(m: WorkoutMeta): string {
  const d = new Date(m.startEpochMs);
  const details = [
    hms(m.seconds),
    m.avgHr > 0 ? `${Math.round(m.avgHr)} bpm` : '',
    m.notes ? m.notes : '',
  ].filter(Boolean).join(' · ');
  return `<a class="hrow" href="#/airbike/w/${m.id}">
    <span class="cal-ico sm ruck">${ICON.ruck}</span>
    <span class="hmain"><b>${esc(m.name)} <em class="prpill" style="background:rgba(245,158,11,.16);color:#fbbf24">Ruck</em></b>
      <small>${d.toLocaleDateString([], { month: 'short', day: 'numeric' })}${details ? ` · ${esc(details)}` : ''}</small></span>
    <span class="chev">›</span></a>`;
}

/** Preview + share the condensed lift card for a session. */
export async function openShareCard(s: LiftSession): Promise<void> {
  const sh = openSheet(`<h3 class="sh-title">Lift card</h3><div class="sc-wrap"><div class="sc-load"><span class="spinner"></span></div></div>
    <button class="btn primary big" data-share disabled>Share</button><button class="btn big" data-ok>Close</button>`);
  const wrap = sh.body.querySelector<HTMLElement>('.sc-wrap')!;
  const btn = sh.body.querySelector<HTMLButtonElement>('[data-share]')!;
  sh.body.querySelector('[data-ok]')!.addEventListener('click', () => sh.close());
  let blob: Blob;
  try {
    const meta = await getMeta(s.id);
    const hr = meta ? hrSummary(meta, await getSamples(s.id)) : null;
    blob = await renderShareCard(s, hr?.has ? { avg: hr.avg, max: hr.max } : undefined);
  } catch (e) {
    wrap.innerHTML = `<div class="empty">${esc((e as Error).message)}</div>`;
    return;
  }
  const url = URL.createObjectURL(blob);
  wrap.innerHTML = `<img class="sc-img" src="${url}" alt="Lift card">`;
  btn.disabled = false;
  const name = `lift-${new Date(s.startMs).toISOString().slice(0, 10)}-${s.name.toLowerCase().replace(/[^a-z0-9]+/g, '-')}.png`;
  btn.addEventListener('click', async () => {
    try {
      const r = await shareImage(blob, name, `${s.name} · Armory Fit`);
      if (r === 'saved') toast('Card saved to downloads');
    } catch (e) {
      if ((e as Error).name !== 'AbortError') toast('Could not share the card');
    }
  });
  const obs = new MutationObserver(() => { if (!document.body.contains(sh.el)) { URL.revokeObjectURL(url); obs.disconnect(); } });
  obs.observe(document.body, { childList: true });
}

/** True when at least one completed set in the workout has a shareable OptiPlex clip. */
export function sessionHasShareableClips(s: LiftSession): boolean {
  return selectHighlightClips(s, 'all').length > 0;
}

/** Build and share an Option-B web highlights page grouped by exercise, with opt-in room audio. */
export async function openShareHighlightsSheet(s: LiftSession): Promise<void> {
  const unit = liftSettings().unit;
  const st = sessionStats(s, lifts.exOrStub);
  let preset: ShareHighlightPreset = 'top';
  let includeAudio = false;
  let items = selectHighlightClips(s, preset, { unit });
  if (!items.length) {
    toast('No filmed clips in this workout yet');
    return;
  }
  const selected = new Set<string>(items.filter((x) => x.selected).map((x) => x.key));

  const sh = openSheet(
    `<h3 class="sh-title">Share video highlights</h3>
     <div class="shl-presets">
       <button class="chipbtn on" type="button" data-preset="top">Top sets</button>
       <button class="chipbtn" type="button" data-preset="work">All work sets</button>
       <button class="chipbtn" type="button" data-preset="all">All filmed sets</button>
     </div>
     <div class="shl-preview" data-preview hidden></div>
     <div class="shl-list" data-list></div>
     <label class="shl-sound">
       <input type="checkbox" id="shareSoundChk">
       <span>Include gym room sound<small>Off by default (strips audio track · ~7 MB/clip)</small></span>
     </label>
     <div class="shl-meta" data-meta></div>
     <div data-res></div>
     <button class="btn primary big" type="button" data-build>${gymCam.online ? 'Publish share link' : 'Connect to home Wi-Fi to publish'}</button>
     <button class="btn big" type="button" data-ok>Close</button>`,
    { full: true },
  );

  const previewEl = sh.body.querySelector<HTMLElement>('[data-preview]')!;
  const listEl = sh.body.querySelector<HTMLElement>('[data-list]')!;
  const metaEl = sh.body.querySelector<HTMLElement>('[data-meta]')!;
  const resEl = sh.body.querySelector<HTMLElement>('[data-res]')!;
  const buildBtn = sh.body.querySelector<HTMLButtonElement>('[data-build]')!;
  const soundChk = sh.body.querySelector<HTMLInputElement>('#shareSoundChk')!;

  let building = false;
  let hasResult = false;
  let probing = !gymCam.online;
  let activePreviewKey: string | null = null;
  let previewRate = 1;
  let previewMuted = true;
  let previewSeq = 0;
  let previewAbort: AbortController | null = null;
  let previewTimer: ReturnType<typeof setTimeout> | null = null;
  const thumbAbort = new AbortController();
  const thumbBlobs = new Map<string, string>();
  const thumbInFlight = new Set<string>();
  const thumbQueue: (typeof items)[number][] = [];
  let thumbActive = 0;
  const MAX_THUMB_CONCURRENCY = 2;
  const videoBlobs = new Map<string, string>();

  const syncBuildBtn = (): void => {
    if (building) {
      buildBtn.disabled = true;
      return;
    }
    if (probing && !gymCam.online) {
      buildBtn.disabled = true;
      buildBtn.textContent = 'Checking OptiPlex connection…';
      return;
    }
    if (gymCam.online) {
      const pickedCount = items.filter((x) => selected.has(x.key)).length;
      buildBtn.disabled = pickedCount === 0;
      buildBtn.textContent = hasResult ? 'Republish share link' : 'Publish share link';
      return;
    }
    buildBtn.disabled = false;
    buildBtn.textContent = 'Connect to home Wi-Fi · Tap to retry';
  };

  const blobUrls: string[] = [];
  const revokeBlobs = (): void => {
    while (blobUrls.length) URL.revokeObjectURL(blobUrls.pop()!);
  };
  const revokeAllMediaBlobs = (): void => {
    revokeBlobs();
    for (const u of thumbBlobs.values()) URL.revokeObjectURL(u);
    thumbBlobs.clear();
    for (const u of videoBlobs.values()) URL.revokeObjectURL(u);
    videoBlobs.clear();
  };
  const clearResult = (): void => {
    hasResult = false;
    revokeBlobs();
    resEl.innerHTML = '';
  };

  const syncPreviewIncludeBtn = (): void => {
    if (!activePreviewKey) return;
    const incBtn = previewEl.querySelector<HTMLButtonElement>('[data-pinc]');
    if (!incBtn) return;
    const on = selected.has(activePreviewKey);
    incBtn.classList.toggle('on', on);
    incBtn.textContent = on ? '✓ Included' : '+ Include';
  };

  const clearPreviewTimer = (): void => {
    if (previewTimer !== null) {
      clearTimeout(previewTimer);
      previewTimer = null;
    }
  };

  const closeClipPreview = (): void => {
    previewSeq += 1;
    clearPreviewTimer();
    previewAbort?.abort();
    previewAbort = null;
    activePreviewKey = null;
    previewEl.hidden = true;
    previewEl.innerHTML = '';
    listEl.classList.remove('has-preview');
    listEl.querySelectorAll<HTMLElement>('[data-row]').forEach((row) => row.classList.remove('previewing'));
  };

  const getThumbForClip = (r: (typeof items)[number]): string => thumbBlobs.get(r.key) || r.thumb || '';

  const pumpThumbQueue = (): void => {
    if (!gymCam.online || typeof fetch === 'undefined' || thumbAbort.signal.aborted) return;
    while (thumbActive < MAX_THUMB_CONCURRENCY && thumbQueue.length > 0) {
      const r = thumbQueue.shift()!;
      const thumbUrl = gymCam.clipThumbUrl(r.lanUrl, 200, r.fileName);
      if (!thumbUrl || getThumbForClip(r)) {
        thumbInFlight.delete(r.key);
        continue;
      }
      thumbActive += 1;
      const reqCtrl = new AbortController();
      const onSheetAbort = () => reqCtrl.abort();
      thumbAbort.signal.addEventListener('abort', onSheetAbort, { once: true });
      const reqTimer = setTimeout(() => reqCtrl.abort(), 8_000);
      void fetch(thumbUrl, { signal: reqCtrl.signal })
        .then((resp) => (resp.ok ? resp.blob() : null))
        .then((blob) => {
          if (!blob || !blob.size || thumbAbort.signal.aborted || !document.body.contains(sh.el)) return;
          const bUrl = URL.createObjectURL(blob);
          thumbBlobs.set(r.key, bUrl);
          const btn = [...listEl.querySelectorAll<HTMLButtonElement>('[data-prev]')].find((b) => b.dataset.prev === r.key);
          if (btn) {
            const existingImg = btn.querySelector('img');
            if (existingImg) {
              existingImg.src = bUrl;
            } else {
              btn.querySelector('.shl-row-thumb-ph')?.remove();
              const img = document.createElement('img');
              img.src = bUrl;
              img.alt = '';
              img.loading = 'eager';
              btn.prepend(img);
            }
          }
          if (activePreviewKey === r.key) {
            const vid = previewEl.querySelector<HTMLVideoElement>('.shl-pv-vid');
            if (vid && !vid.poster) vid.poster = bUrl;
          }
        })
        .catch(() => {})
        .finally(() => {
          clearTimeout(reqTimer);
          thumbAbort.signal.removeEventListener('abort', onSheetAbort);
          thumbActive = Math.max(0, thumbActive - 1);
          thumbInFlight.delete(r.key);
          pumpThumbQueue();
        });
    }
  };

  const loadRowThumbs = (): void => {
    if (!gymCam.online || typeof fetch === 'undefined') return;
    for (const r of items) {
      if (getThumbForClip(r) || thumbInFlight.has(r.key)) continue;
      if (!gymCam.clipThumbUrl(r.lanUrl, 200, r.fileName)) continue;
      thumbInFlight.add(r.key);
      thumbQueue.push(r);
    }
    pumpThumbQueue();
  };

  const openClipPreview = async (key: string): Promise<void> => {
    if (activePreviewKey === key) {
      closeClipPreview();
      return;
    }
    const clip = items.find((x) => x.key === key);
    if (!clip) return;
    clearPreviewTimer();
    previewAbort?.abort();
    previewAbort = null;
    const seq = ++previewSeq;
    activePreviewKey = key;
    listEl.classList.add('has-preview');
    listEl.querySelectorAll<HTMLElement>('[data-row]').forEach((row) => {
      row.classList.toggle('previewing', row.dataset.row === key);
    });

    const poster = getThumbForClip(clip);
    const isInc = selected.has(key);
    previewEl.hidden = false;
    previewEl.innerHTML = `
      <div class="shl-pv-head">
        <div class="shl-pv-title">
          <b>${esc(clip.exName)}</b>
          <small>${esc(clip.subLabel)} · ${esc(clip.loadLabel)}</small>
        </div>
        <button class="chipbtn shl-pv-inc${isInc ? ' on' : ''}" type="button" data-pinc>${isInc ? '✓ Included' : '+ Include'}</button>
        <button class="shl-pv-close" type="button" data-pclose aria-label="Close preview">✕</button>
      </div>
      <div class="shl-pv-stage">
        <video class="shl-pv-vid" playsinline controls autoplay ${previewMuted ? 'muted' : ''} loop${poster ? ` poster="${esc(poster)}"` : ''}></video>
        <div class="shl-pv-busy" data-pbusy><span class="spinner"></span> Loading clip…</div>
      </div>
      <div class="shl-pv-bar">
        <div class="shl-pv-spds">
          ${[1, 1.5, 2].map((spd) => `<button class="chipbtn${previewRate === spd ? ' on' : ''}" type="button" data-pspd="${spd}">${spd}×</button>`).join('')}
        </div>
        <button class="chipbtn${previewMuted ? '' : ' on'}" type="button" data-pmute>${previewMuted ? '🔇 Muted' : '🔊 Sound'}</button>
      </div>`;

    const vid = previewEl.querySelector<HTMLVideoElement>('.shl-pv-vid')!;
    const busyEl = previewEl.querySelector<HTMLElement>('[data-pbusy]')!;

    previewEl.querySelector('[data-pclose]')!.addEventListener('click', () => closeClipPreview());
    previewEl.querySelector('[data-pinc]')!.addEventListener('click', () => {
      if (selected.has(key)) selected.delete(key);
      else selected.add(key);
      const chk = [...listEl.querySelectorAll<HTMLInputElement>('input[data-clip]')].find((c) => c.dataset.clip === key);
      if (chk) chk.checked = selected.has(key);
      clearResult();
      paintMeta();
      syncPreviewIncludeBtn();
    });
    previewEl.querySelectorAll<HTMLButtonElement>('[data-pspd]').forEach((b) => {
      b.addEventListener('click', () => {
        previewRate = Number(b.dataset.pspd || 1) || 1;
        previewEl.querySelectorAll('[data-pspd]').forEach((x) => x.classList.toggle('on', x === b));
        vid.playbackRate = previewRate;
      });
    });
    previewEl.querySelector<HTMLButtonElement>('[data-pmute]')!.addEventListener('click', (e) => {
      const btn = e.currentTarget as HTMLButtonElement;
      previewMuted = !previewMuted;
      vid.muted = previewMuted;
      btn.classList.toggle('on', !previewMuted);
      btn.textContent = previewMuted ? '🔇 Muted' : '🔊 Sound';
    });

    const showPreviewError = (msg: string): void => {
      if (seq !== previewSeq || !document.body.contains(sh.el)) return;
      clearPreviewTimer();
      busyEl.hidden = false;
      busyEl.innerHTML = `<span>${esc(msg)}</span><button class="chipbtn" type="button" data-pretry>Retry</button>`;
      busyEl.querySelector('[data-pretry]')?.addEventListener('click', () => {
        activePreviewKey = null;
        void openClipPreview(key);
      });
    };

    const attachVideoSrc = (srcUrl: string, onFail: () => void): void => {
      if (seq !== previewSeq || !document.body.contains(sh.el)) return;
      clearPreviewTimer();
      let settled = false;
      const cleanup = () => {
        vid.removeEventListener('loadeddata', onReady);
        vid.removeEventListener('canplay', onReady);
        vid.removeEventListener('playing', onReady);
        vid.removeEventListener('error', onErr);
      };
      const onReady = () => {
        if (settled || seq !== previewSeq || !document.body.contains(sh.el)) return;
        settled = true;
        clearPreviewTimer();
        cleanup();
        busyEl.hidden = true;
        vid.playbackRate = previewRate;
        void vid.play().catch(() => {});
      };
      const onErr = () => {
        if (settled || seq !== previewSeq || !document.body.contains(sh.el)) return;
        settled = true;
        clearPreviewTimer();
        cleanup();
        onFail();
      };
      vid.addEventListener('loadeddata', onReady);
      vid.addEventListener('canplay', onReady);
      vid.addEventListener('playing', onReady);
      vid.addEventListener('error', onErr);
      previewTimer = setTimeout(() => {
        if (settled || seq !== previewSeq || !document.body.contains(sh.el)) return;
        if (vid.readyState >= 2) {
          onReady();
        } else {
          onErr();
        }
      }, 8_000);
      vid.muted = previewMuted;
      vid.src = srcUrl;
      vid.playbackRate = previewRate;
      vid.load();
      void vid.play().catch(() => {});
    };

    const loadViaBlob = async (url: string): Promise<void> => {
      if (typeof fetch === 'undefined') {
        showPreviewError('Clip URL unavailable');
        return;
      }
      const ctrl = new AbortController();
      previewAbort = ctrl;
      const fetchTimer = setTimeout(() => ctrl.abort(), 12_000);
      try {
        const resp = await fetch(url, { signal: ctrl.signal, cache: 'no-store' });
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const blob = await resp.blob();
        if (seq !== previewSeq || ctrl.signal.aborted || !document.body.contains(sh.el)) return;
        if (!blob.size) throw new Error('Empty clip');
        const bUrl = URL.createObjectURL(blob);
        videoBlobs.set(key, bUrl);
        attachVideoSrc(bUrl, () => showPreviewError('Could not play clip'));
      } catch (err) {
        if (seq !== previewSeq || !document.body.contains(sh.el)) return;
        const msg = (err as Error).name === 'AbortError'
          ? 'Clip load timed out'
          : 'Could not load clip';
        showPreviewError(msg);
      } finally {
        clearTimeout(fetchTimer);
        if (previewAbort === ctrl) previewAbort = null;
      }
    };

    const cached = videoBlobs.get(key);
    if (cached) {
      attachVideoSrc(cached, () => showPreviewError('Could not play clip'));
      return;
    }

    const rawLan = clip.lanUrl || (clip.fileName ? `/clips/${clip.fileName}` : '');
    const url = gymCam.resolveLanUrl(rawLan);
    if (!url) {
      showPreviewError('Clip URL unavailable');
      return;
    }
    if (isNative()) {
      const nativeUrl = await getPlayableNativeVideoUrl(url, 'video/mp4');
      if (seq !== previewSeq || !document.body.contains(sh.el)) return;
      if (nativeUrl) {
        attachVideoSrc(nativeUrl, () => {
          if (seq === previewSeq) void loadViaBlob(url);
        });
        return;
      }
    }
    await loadViaBlob(url);
  };

  const offCam = gymCam.changed.on(() => {
    syncBuildBtn();
    if (gymCam.online) loadRowThumbs();
  });

  const obs = new MutationObserver(() => {
    if (!document.body.contains(sh.el)) {
      offCam();
      clearPreviewTimer();
      thumbAbort.abort();
      previewAbort?.abort();
      revokeAllMediaBlobs();
      obs.disconnect();
    }
  });
  obs.observe(document.body, { childList: true });

  const paintList = (): void => {
    const groups = new Map<string, typeof items>();
    for (const it of items) {
      const arr = groups.get(it.exName) ?? [];
      arr.push(it);
      groups.set(it.exName, arr);
    }
    listEl.innerHTML = [...groups.entries()]
      .map(([exName, rows]) => {
        const rowsHtml = rows
          .map((r) => {
            const thumbSrc = getThumbForClip(r);
            return `<div class="shl-row${activePreviewKey === r.key ? ' previewing' : ''}" data-row="${esc(r.key)}">
              <label class="shl-chk">
                <input type="checkbox" data-clip="${esc(r.key)}"${selected.has(r.key) ? ' checked' : ''}>
              </label>
              <button class="shl-row-thumb" type="button" data-prev="${esc(r.key)}" aria-label="Preview ${esc(r.exName)} ${esc(r.subLabel)}">
                ${thumbSrc ? `<img src="${esc(thumbSrc)}" alt="" loading="eager">` : '<span class="shl-row-thumb-ph"></span>'}
                <span class="shl-row-play">▶</span>
              </button>
              <div class="shl-row-main" data-toggle-clip="${esc(r.key)}">
                <span class="shl-row-top"><b>${esc(r.subLabel)}</b><small>${r.durationSec}s</small></span>
                <small class="shl-row-sub">${esc(r.loadLabel)}${r.rpe ? ` · RPE ${esc(r.rpe)}` : ''}</small>
              </div>
            </div>`;
          })
          .join('');
        return `<div class="shl-ex"><div class="shl-ex-h">${esc(exName)}</div>${rowsHtml}</div>`;
      })
      .join('');
    loadRowThumbs();
  };

  const paintMeta = (): void => {
    const picked = items.filter((x) => selected.has(x.key));
    const estMb = picked.length * 7.2;
    metaEl.textContent = `${picked.length} clip${picked.length === 1 ? '' : 's'} selected · ~${estMb.toFixed(1)} MB · ${includeAudio ? 'Audio On' : 'Audio Off'} · Auto-deletes in 7 days (re-share anytime from History)`;
    syncBuildBtn();
    syncPreviewIncludeBtn();
  };

  paintList();
  paintMeta();
  if (!gymCam.online) {
    void gymCam.probe(2000, true).finally(() => {
      probing = false;
      syncBuildBtn();
    });
  }

  sh.body.querySelector('[data-ok]')!.addEventListener('click', () => sh.close());
  soundChk.addEventListener('change', () => {
    includeAudio = soundChk.checked;
    clearResult();
    paintMeta();
  });

  sh.body.querySelectorAll<HTMLButtonElement>('[data-preset]').forEach((btn) => {
    btn.addEventListener('click', () => {
      preset = (btn.dataset.preset as ShareHighlightPreset) || 'top';
      sh.body.querySelectorAll('[data-preset]').forEach((b) => b.classList.toggle('on', b === btn));
      items = selectHighlightClips(s, preset, { unit });
      selected.clear();
      for (const it of items) {
        if (it.selected) selected.add(it.key);
      }
      if (activePreviewKey && !items.some((x) => x.key === activePreviewKey)) {
        closeClipPreview();
      }
      clearResult();
      paintList();
      paintMeta();
    });
  });

  listEl.addEventListener('click', (e) => {
    const t = e.target as HTMLElement;
    const prevBtn = t.closest<HTMLButtonElement>('[data-prev]');
    if (prevBtn) {
      const key = prevBtn.dataset.prev || '';
      if (key) void openClipPreview(key);
      return;
    }
    const rowMain = t.closest<HTMLElement>('[data-toggle-clip]');
    if (rowMain) {
      const chk = rowMain.closest('.shl-row')?.querySelector<HTMLInputElement>('input[data-clip]');
      if (chk) {
        chk.checked = !chk.checked;
        chk.dispatchEvent(new Event('change', { bubbles: true }));
      }
    }
  });

  listEl.addEventListener('change', (e) => {
    const chk = (e.target as HTMLElement).closest<HTMLInputElement>('input[data-clip]');
    if (!chk) return;
    const key = chk.dataset.clip || '';
    if (chk.checked) selected.add(key);
    else selected.delete(key);
    clearResult();
    paintMeta();
  });

  buildBtn.addEventListener('click', async () => {
    if (!gymCam.online) {
      probing = true;
      syncBuildBtn();
      const info = await gymCam.probe(2000, true);
      probing = false;
      syncBuildBtn();
      if (!info.online) toast('OptiPlex not reachable — check home Wi-Fi or Tailscale');
      return;
    }
    const picked = items.filter((x) => selected.has(x.key));
    if (!picked.length) return;
    clearResult();
    building = true;
    buildBtn.disabled = true;
    buildBtn.textContent = `Publishing ${picked.length} clip${picked.length === 1 ? '' : 's'}…`;
    const setBusy = (msg: string) => {
      resEl.innerHTML = `<div class="status busy"><span class="spinner"></span> ${esc(msg)}</div>`;
    };
    setBusy(`Encoding 720p clips (${includeAudio ? 'with sound' : 'no sound'})…`);

    const d = new Date(s.startMs);
    const dateIso = d.toISOString().slice(0, 10);
    const slugBase = `${s.name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')}-${dateIso}`;
    const res = await gymCam.createSharePageWithProgress(
      {
        sessionId: s.id,
        slug: slugBase,
        title: s.name,
        dateLabel: d.toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' }),
        summaryMeta: `${st.sets} sets · ${fmtVolume(st.volumeKg, unit)}`,
        includeAudio,
        items: picked.map((p) => ({
          exName: p.exName,
          subLabel: p.subLabel,
          loadLabel: p.loadLabel,
          ...(p.rpe ? { rpe: p.rpe } : {}),
          ...(p.prLabel ? { prLabel: p.prLabel } : {}),
          lanUrl: p.lanUrl,
          fileName: p.fileName,
          durationSec: p.durationSec,
        })),
      },
      (prog) => {
        if (prog.stage) setBusy(prog.stage);
      },
    );

    building = false;
    hasResult = !!(res?.ok && (res.publicUrl || res.shareUrl));
    syncBuildBtn();

    if (!res?.ok || (!res.publicUrl && !res.shareUrl)) {
      resEl.innerHTML = `<div class="status warn">${esc(res?.error || 'Could not build highlight share page on OptiPlex')}</div>`;
      return;
    }

    const primaryUrl = res.publicError && res.shareUrl ? res.shareUrl : (res.publicUrl || res.shareUrl);
    const expLabel = res.expiresAtMs
      ? new Date(res.expiresAtMs).toLocaleDateString([], { month: 'short', day: 'numeric' })
      : '';
    const pubStatus = res.publicError
      ? `Public link unavailable (${res.publicError}) · LAN link ready`
      : res.publicUrl
        ? (res.publicReady
            ? `Live public link${expLabel ? ` · expires ${expLabel}` : ''}`
            : `Public link ready${expLabel ? ` · expires ${expLabel}` : ''}`)
        : 'LAN preview ready';
    const publicBase = (res.publicUrl || '').replace(/\/+$/, '');
    const lanBase = (res.shareUrl || '').replace(/\/+$/, '');
    const thumbItems = Array.isArray(res.items)
      ? res.items.filter((it) => it.thumbDataUrl || it.posterRel)
      : [];
    const thumbStrip = thumbItems.length
      ? `<div class="shl-thumbs">${thumbItems
          .map((it) => {
            const lanSrc = it.posterRel && lanBase ? `${lanBase}/${it.posterRel}` : '';
            const directSrc = it.thumbDataUrl
              || (res.publicReady && publicBase && it.posterRel ? `${publicBase}/${it.posterRel}` : '')
              || lanSrc;
            const lanAttr = !it.thumbDataUrl && lanSrc ? ` data-lan-src="${esc(lanSrc)}"` : '';
            return (
              `<a class="shl-th" href="${esc(primaryUrl)}" target="_blank" rel="noopener">` +
              `<img src="${esc(directSrc)}"${lanAttr} alt="${esc(it.exName)}" loading="eager">` +
              `<small>${esc(it.exName)}</small></a>`
            );
          })
          .join('')}</div>`
      : '';
    const localPreviewLink = res.publicUrl && res.shareUrl && primaryUrl !== res.shareUrl
      ? `<a class="link" style="font-size:.76rem;align-self:flex-start" href="${esc(res.shareUrl)}" target="_blank" rel="noopener">Local LAN preview ↗</a>`
      : '';

    resEl.innerHTML = `
      <div class="shl-result">
        <b>${res.clipCount} clips · ${res.totalMb.toFixed(1)} MB · ${res.includeAudio ? 'Audio On' : 'Audio Off'}</b>
        <small style="color:var(--mut)">${esc(pubStatus)}</small>
        ${thumbStrip}
        <div class="shl-url">${esc(primaryUrl)}</div>
        <div class="shl-res-acts">
          <a class="btn" href="${esc(primaryUrl)}" target="_blank" rel="noopener">Preview Page ↗</a>
          <button class="btn primary" type="button" data-sharelink>Share Link</button>
        </div>
        ${localPreviewLink}
      </div>`;
    resEl.querySelectorAll<HTMLImageElement>('.shl-th img[data-lan-src]').forEach((img) => {
      img.addEventListener('error', async () => {
        const lanSrc = img.dataset.lanSrc;
        if (!lanSrc) return;
        delete img.dataset.lanSrc;
        try {
          const r = await fetch(lanSrc);
          if (!r.ok) return;
          const bUrl = URL.createObjectURL(await r.blob());
          blobUrls.push(bUrl);
          img.src = bUrl;
        } catch { /* ignore */ }
      }, { once: true });
    });
    resEl.querySelector<HTMLButtonElement>('[data-sharelink]')?.addEventListener('click', async () => {
      try {
        const how = await shareUrl(primaryUrl, `${s.name} · Armory Fit Highlights`);
        if (how === 'copied') toast('Share link copied');
      } catch (err) {
        if ((err as Error).name !== 'AbortError') toast('Could not share link');
      }
    });
  });
}
