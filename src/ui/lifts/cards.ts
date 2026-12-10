import { bodyProfile, keytelKcalPerMin } from '../../domain/energy';
import { sessionStats } from '../../lifts/calc';
import { gymCam } from '../../lifts/gymCam';
import { getPlayableNativeVideoUrl, isNative } from '../../native/service';
import { getMeta } from '../../store/db';
import { getSettings } from '../../store/settings';
import {
  buildLiftShareModel,
  computeLiftCardHeight,
  drawShareCard,
  estimateShareMb,
  selectHighlightClips,
  shareImage,
  shareUrl,
  type LiftShareHr,
  type ShareHighlightAngle,
  type ShareHighlightClip,
  type ShareHighlightPreset,
} from '../../lifts/share';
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

/** Preview + share the condensed lift card for a session (draws instantly onto inline canvas). */
export async function openShareCard(s: LiftSession, preloadedHr?: LiftShareHr | null): Promise<void> {
  const sh = openSheet(`<h3 class="sh-title">Lift card</h3><div class="sc-wrap"><canvas class="sc-cvs" aria-label="Lift card"></canvas></div>
    <button class="btn primary big" data-share>Share</button><button class="btn big" data-ok>Close</button>`);
  const cvs = sh.body.querySelector<HTMLCanvasElement>('.sc-cvs')!;
  const btn = sh.body.querySelector<HTMLButtonElement>('[data-share]')!;
  sh.body.querySelector('[data-ok]')!.addEventListener('click', () => sh.close());

  let renderGen = 0;
  let cachedBlob: Blob | null = null;
  let blobPromise: Promise<Blob> | null = null;
  let warmTimer: ReturnType<typeof setTimeout> | null = null;

  const encodePng = (): Promise<Blob> =>
    new Promise((resolve, reject) =>
      cvs.toBlob((b) => (b ? resolve(b) : reject(new Error('Could not render card'))), 'image/png'),
    );

  const scheduleWarm = (gen: number): void => {
    if (warmTimer !== null) clearTimeout(warmTimer);
    warmTimer = setTimeout(() => {
      warmTimer = null;
      if (!document.body.contains(sh.el) || gen !== renderGen || cachedBlob || blobPromise) return;
      const p = encodePng();
      blobPromise = p;
      void p
        .then((b) => { if (gen === renderGen) cachedBlob = b; })
        .catch(() => {})
        .finally(() => { if (blobPromise === p) blobPromise = null; });
    }, 60);
  };

  const paint = (hr?: LiftShareHr | null): void => {
    const gen = ++renderGen;
    cachedBlob = null;
    blobPromise = null;
    const model = buildLiftShareModel(s, { hr });
    cvs.width = 1080;
    cvs.height = computeLiftCardHeight(model);
    cvs.style.aspectRatio = `1080 / ${cvs.height}`;
    const ctx = cvs.getContext('2d');
    if (ctx) drawShareCard(ctx, model);
    scheduleWarm(gen);
  };

  paint(preloadedHr ?? undefined);

  if (preloadedHr === undefined) {
    void getMeta(s.id)
      .then((meta) => {
        if (!document.body.contains(sh.el) || !meta || meta.avgHr <= 0 || meta.maxHr <= 0) return;
        const prof = bodyProfile(getSettings());
        const kcal = prof && meta.seconds > 0
          ? Math.round(keytelKcalPerMin(meta.avgHr, prof) * (meta.seconds / 60))
          : null;
        paint({ avg: meta.avgHr, max: meta.maxHr, kcal });
      })
      .catch(() => {});
  }

  const name = `lift-${new Date(s.startMs).toISOString().slice(0, 10)}-${s.name.toLowerCase().replace(/[^a-z0-9]+/g, '-')}.png`;
  btn.addEventListener('click', async () => {
    if (btn.disabled) return;
    btn.disabled = true;
    try {
      const blob = cachedBlob ?? (blobPromise ? await blobPromise : await encodePng());
      cachedBlob = blob;
      const r = await shareImage(blob, name, `${s.name} · Armory Fit`);
      if (r === 'saved') toast('Card saved to downloads');
    } catch (e) {
      if ((e as Error).name !== 'AbortError') toast('Could not share the card');
    } finally {
      if (document.body.contains(sh.el)) btn.disabled = false;
    }
  });

  const obs = new MutationObserver(() => {
    if (!document.body.contains(sh.el)) {
      if (warmTimer !== null) clearTimeout(warmTimer);
      obs.disconnect();
    }
  });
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
  const items = selectHighlightClips(s, 'top', { unit });
  if (!items.length) {
    toast('No filmed clips in this workout yet');
    return;
  }
  const selected = new Set<string>(items.filter((x) => x.selected).map((x) => x.key));
  const angleIdxByKey = new Map<string, number>();

  const topCount = items.filter((x) => x.isTop).length;
  const workCount = items.filter((x) => x.isWork).length;
  const allCount = items.length;
  const presetHtml = [
    `<button class="chipbtn on" type="button" data-preset="top">Top (${topCount})</button>`,
    `<button class="chipbtn" type="button" data-preset="work">Work (${workCount})</button>`,
    allCount !== workCount ? `<button class="chipbtn" type="button" data-preset="all">All (${allCount})</button>` : '',
  ].join('');

  const sh = openSheet(
    `<div class="shl-head">
       <h3 class="sh-title">Share video highlights</h3>
       <button class="shl-pv-close" type="button" data-ok aria-label="Close">✕</button>
     </div>
     <div class="shl-presets">${presetHtml}</div>
     <div class="shl-preview" data-preview hidden>
       <div class="shl-pv-head">
         <div class="shl-pv-title">
           <b data-ptitle></b>
           <small data-psub></small>
         </div>
         <button class="chipbtn shl-pv-inc" type="button" data-pinc></button>
         <button class="shl-pv-close" type="button" data-pclose aria-label="Close preview">✕</button>
       </div>
       <div class="shl-pv-angles" data-pangles hidden></div>
       <div class="shl-pv-stage">
         <video class="shl-pv-vid" playsinline controls autoplay muted loop></video>
         <div class="shl-pv-busy" data-pbusy><span class="spinner"></span><span>Loading clip…</span></div>
       </div>
       <div class="shl-pv-bar">
         <div class="shl-pv-nav">
           <button class="chipbtn" type="button" data-pnav="-1" aria-label="Previous clip">‹</button>
           <span class="shl-pv-idx" data-pidx>1 / 1</span>
           <button class="chipbtn" type="button" data-pnav="1" aria-label="Next clip">›</button>
         </div>
         <div class="shl-pv-spds">
           <button class="chipbtn" type="button" data-pspd="0.5">0.5×</button>
           <button class="chipbtn on" type="button" data-pspd="1">1×</button>
           <button class="chipbtn" type="button" data-pspd="2">2×</button>
         </div>
         <button class="chipbtn" type="button" data-pmute>🔇 Muted</button>
       </div>
     </div>
     <div class="shl-list" data-list></div>
     <div class="shl-foot">
       <label class="shl-sound">
         <input type="checkbox" id="shareSoundChk">
         <span>Include gym room sound</span>
       </label>
       <div class="shl-meta" data-meta></div>
       <div data-res></div>
       <button class="btn primary big" type="button" data-build>${gymCam.online ? 'Publish share link' : 'Checking OptiPlex connection…'}</button>
     </div>`,
    { full: true },
  );
  sh.body.classList.add('shl-sheet');

  const previewEl = sh.body.querySelector<HTMLElement>('[data-preview]')!;
  const pTitleEl = previewEl.querySelector<HTMLElement>('[data-ptitle]')!;
  const pSubEl = previewEl.querySelector<HTMLElement>('[data-psub]')!;
  const pIncBtn = previewEl.querySelector<HTMLButtonElement>('[data-pinc]')!;
  const pAnglesEl = previewEl.querySelector<HTMLElement>('[data-pangles]')!;
  const pVid = previewEl.querySelector<HTMLVideoElement>('.shl-pv-vid')!;
  const pBusyEl = previewEl.querySelector<HTMLElement>('[data-pbusy]')!;
  const pIdxEl = previewEl.querySelector<HTMLElement>('[data-pidx]')!;
  const pMuteBtn = previewEl.querySelector<HTMLButtonElement>('[data-pmute]')!;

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
  let activeTrimStart = 0;
  let activeTrimEnd: number | null = null;
  let previewAbort: AbortController | null = null;
  let previewTimer: ReturnType<typeof setTimeout> | null = null;
  let previewSettleCleanup: (() => void) | null = null;
  const thumbAbort = new AbortController();
  const thumbBlobs = new Map<string, string>();
  const thumbInFlight = new Set<string>();
  const thumbQueue: { clipKey: string; mediaKey: string; lanUrl: string; fileName: string }[] = [];
  let thumbActive = 0;
  const MAX_THUMB_CONCURRENCY = 2;
  const videoBlobs = new Map<string, string>();

  const getActiveAngle = (c: ShareHighlightClip): ShareHighlightAngle | null => {
    const idx = angleIdxByKey.get(c.key) ?? 0;
    return c.angles[idx] ?? c.angles[0] ?? null;
  };

  const getEffectiveClip = (c: ShareHighlightClip) => {
    const a = getActiveAngle(c);
    if (!a) {
      return {
        mediaKey: c.videoId || c.key,
        camera: c.camera || '',
        lanUrl: c.lanUrl,
        fileName: c.fileName,
        thumb: c.thumb,
        durationSec: c.durationSec,
        trimStartSec: c.trimStartSec,
        trimEndSec: c.trimEndSec,
      };
    }
    return {
      mediaKey: a.videoId || `${c.key}:${a.camera}`,
      camera: a.camera,
      lanUrl: a.lanUrl,
      fileName: a.fileName,
      thumb: a.thumb,
      durationSec: a.durationSec,
      trimStartSec: a.trimStartSec,
      trimEndSec: a.trimEndSec,
    };
  };

  const syncBuildBtn = (): void => {
    if (building) {
      buildBtn.hidden = false;
      buildBtn.disabled = true;
      return;
    }
    if (hasResult) {
      buildBtn.hidden = true;
      return;
    }
    buildBtn.hidden = false;
    if (probing && !gymCam.online) {
      buildBtn.disabled = true;
      buildBtn.textContent = 'Checking OptiPlex connection…';
      return;
    }
    if (gymCam.online) {
      const pickedCount = items.filter((x) => selected.has(x.key)).length;
      buildBtn.disabled = pickedCount === 0;
      buildBtn.textContent = resEl.childElementCount > 0 ? 'Republish share link' : 'Publish share link';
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
    syncBuildBtn();
  };

  const syncPreviewIncludeBtn = (): void => {
    if (!activePreviewKey) return;
    const on = selected.has(activePreviewKey);
    pIncBtn.classList.toggle('on', on);
    pIncBtn.textContent = on ? '✓ Included' : '+ Include';
  };

  const clearPreviewTimer = (): void => {
    if (previewTimer !== null) {
      clearTimeout(previewTimer);
      previewTimer = null;
    }
    previewSettleCleanup?.();
    previewSettleCleanup = null;
  };

  const closeClipPreview = (): void => {
    previewSeq += 1;
    clearPreviewTimer();
    previewAbort?.abort();
    previewAbort = null;
    activePreviewKey = null;
    activeTrimStart = 0;
    activeTrimEnd = null;
    pVid.pause();
    pVid.removeAttribute('src');
    pVid.removeAttribute('poster');
    pVid.load();
    previewEl.hidden = true;
    listEl.classList.remove('has-preview');
    listEl.querySelectorAll<HTMLElement>('[data-row]').forEach((row) => row.classList.remove('previewing'));
  };

  const getThumbForClip = (c: ShareHighlightClip): string => {
    const eff = getEffectiveClip(c);
    return thumbBlobs.get(eff.mediaKey) || eff.thumb || '';
  };

  const patchRowThumbDom = (clipKey: string, bUrl: string, durationSec?: number): void => {
    const btn = [...listEl.querySelectorAll<HTMLButtonElement>('[data-prev]')].find((b) => b.dataset.prev === clipKey);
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
    if (durationSec != null) {
      const durEl = [...listEl.querySelectorAll<HTMLElement>('[data-row]')].find((r) => r.dataset.row === clipKey)?.querySelector<HTMLElement>('.shl-row-top small');
      if (durEl) durEl.textContent = `${durationSec}s`;
    }
  };

  const pumpThumbQueue = (): void => {
    if (!gymCam.online || typeof fetch === 'undefined' || thumbAbort.signal.aborted) return;
    while (thumbActive < MAX_THUMB_CONCURRENCY && thumbQueue.length > 0) {
      const job = thumbQueue.shift()!;
      const thumbUrl = gymCam.clipThumbUrl(job.lanUrl, 200, job.fileName);
      if (!thumbUrl || thumbBlobs.has(job.mediaKey)) {
        thumbInFlight.delete(job.mediaKey);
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
          thumbBlobs.set(job.mediaKey, bUrl);
          patchRowThumbDom(job.clipKey, bUrl);
          if (activePreviewKey === job.clipKey && !pVid.poster) {
            pVid.poster = bUrl;
          }
        })
        .catch(() => {})
        .finally(() => {
          clearTimeout(reqTimer);
          thumbAbort.signal.removeEventListener('abort', onSheetAbort);
          thumbActive = Math.max(0, thumbActive - 1);
          thumbInFlight.delete(job.mediaKey);
          pumpThumbQueue();
        });
    }
  };

  const enqueueThumb = (c: ShareHighlightClip): void => {
    if (!gymCam.online || typeof fetch === 'undefined') return;
    const eff = getEffectiveClip(c);
    if (thumbBlobs.has(eff.mediaKey) || eff.thumb || thumbInFlight.has(eff.mediaKey)) return;
    if (!gymCam.clipThumbUrl(eff.lanUrl, 200, eff.fileName)) return;
    thumbInFlight.add(eff.mediaKey);
    thumbQueue.push({ clipKey: c.key, mediaKey: eff.mediaKey, lanUrl: eff.lanUrl, fileName: eff.fileName });
  };

  const loadRowThumbs = (): void => {
    if (!gymCam.online || typeof fetch === 'undefined') return;
    for (const r of items) enqueueThumb(r);
    pumpThumbQueue();
  };

  pVid.addEventListener('timeupdate', () => {
    if (activeTrimEnd != null && pVid.currentTime >= activeTrimEnd) {
      pVid.currentTime = activeTrimStart;
    }
  });

  const openClipPreview = async (key: string, opts?: { forceReload?: boolean }): Promise<void> => {
    if (!opts?.forceReload && activePreviewKey === key) {
      closeClipPreview();
      return;
    }
    const idx = items.findIndex((x) => x.key === key);
    if (idx < 0) return;
    const clip = items[idx];
    const eff = getEffectiveClip(clip);

    clearPreviewTimer();
    previewAbort?.abort();
    previewAbort = null;
    const seq = ++previewSeq;
    activePreviewKey = key;
    activeTrimStart = eff.trimStartSec ?? 0;
    activeTrimEnd = (eff.trimEndSec != null && eff.trimEndSec > activeTrimStart + 0.25) ? eff.trimEndSec : null;

    listEl.classList.add('has-preview');
    listEl.querySelectorAll<HTMLElement>('[data-row]').forEach((row) => {
      const match = row.dataset.row === key;
      row.classList.toggle('previewing', match);
      if (match) row.scrollIntoView({ block: 'nearest' });
    });

    const trimTag = activeTrimEnd != null ? ` · ${eff.durationSec}s trim` : '';
    pTitleEl.textContent = clip.exName;
    pSubEl.textContent = `${clip.subLabel} · ${clip.loadLabel}${trimTag}`;
    pIdxEl.textContent = `${idx + 1} / ${items.length}`;
    syncPreviewIncludeBtn();

    if (clip.angles.length > 1) {
      const curAngleIdx = angleIdxByKey.get(key) ?? 0;
      pAnglesEl.hidden = false;
      pAnglesEl.innerHTML = clip.angles
        .map((a, ai) => `<button class="chipbtn${ai === curAngleIdx ? ' on' : ''}" type="button" data-pangle="${ai}">${esc(a.camera)}</button>`)
        .join('');
    } else {
      pAnglesEl.hidden = true;
      pAnglesEl.innerHTML = '';
    }

    const poster = getThumbForClip(clip);
    if (poster) pVid.poster = poster;
    else pVid.removeAttribute('poster');
    pBusyEl.hidden = false;
    pBusyEl.innerHTML = '<span class="spinner"></span><span>Loading clip…</span>';
    previewEl.hidden = false;

    const showPreviewError = (msg: string): void => {
      if (seq !== previewSeq || !document.body.contains(sh.el)) return;
      clearPreviewTimer();
      pBusyEl.hidden = false;
      pBusyEl.innerHTML = `<span>${esc(msg)}</span><button class="chipbtn" type="button" data-pretry>Retry</button>`;
      pBusyEl.querySelector('[data-pretry]')?.addEventListener('click', () => {
        void openClipPreview(key, { forceReload: true });
      });
    };

    const attachVideoSrc = (srcUrl: string, onFail: () => void): void => {
      if (seq !== previewSeq || !document.body.contains(sh.el)) return;
      clearPreviewTimer();
      let settled = false;
      const cleanup = () => {
        pVid.removeEventListener('loadedmetadata', onMeta);
        pVid.removeEventListener('loadeddata', onReady);
        pVid.removeEventListener('canplay', onReady);
        pVid.removeEventListener('playing', onReady);
        pVid.removeEventListener('error', onErr);
      };
      previewSettleCleanup = cleanup;
      const onMeta = () => {
        if (seq !== previewSeq || !document.body.contains(sh.el)) return;
        if (activeTrimStart > 0.05 && pVid.currentTime < activeTrimStart - 0.1) {
          try { pVid.currentTime = activeTrimStart; } catch { /* ignore */ }
        }
      };
      const onReady = () => {
        if (settled || seq !== previewSeq || !document.body.contains(sh.el)) return;
        settled = true;
        clearPreviewTimer();
        pBusyEl.hidden = true;
        if (activeTrimStart > 0.05 && pVid.currentTime < activeTrimStart - 0.1) {
          try { pVid.currentTime = activeTrimStart; } catch { /* ignore */ }
        }
        pVid.playbackRate = previewRate;
        void pVid.play().catch(() => {});
      };
      const onErr = () => {
        if (settled || seq !== previewSeq || !document.body.contains(sh.el)) return;
        settled = true;
        clearPreviewTimer();
        onFail();
      };
      pVid.addEventListener('loadedmetadata', onMeta);
      pVid.addEventListener('loadeddata', onReady);
      pVid.addEventListener('canplay', onReady);
      pVid.addEventListener('playing', onReady);
      pVid.addEventListener('error', onErr);
      previewTimer = setTimeout(() => {
        if (settled || seq !== previewSeq || !document.body.contains(sh.el)) return;
        if (pVid.readyState >= 2) onReady();
        else onErr();
      }, 8_000);
      pVid.muted = previewMuted;
      pVid.src = srcUrl;
      pVid.playbackRate = previewRate;
      pVid.load();
      void pVid.play().catch(() => {});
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
        videoBlobs.set(eff.mediaKey, bUrl);
        attachVideoSrc(bUrl, () => showPreviewError('Could not play clip'));
      } catch (err) {
        if (seq !== previewSeq || !document.body.contains(sh.el)) return;
        const msg = (err as Error).name === 'AbortError' ? 'Clip load timed out' : 'Could not load clip';
        showPreviewError(msg);
      } finally {
        clearTimeout(fetchTimer);
        if (previewAbort === ctrl) previewAbort = null;
      }
    };

    const cached = videoBlobs.get(eff.mediaKey);
    if (cached) {
      attachVideoSrc(cached, () => showPreviewError('Could not play clip'));
      return;
    }

    const rawLan = eff.lanUrl || (eff.fileName ? `/clips/${eff.fileName}` : '');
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

  previewEl.querySelector('[data-pclose]')!.addEventListener('click', () => closeClipPreview());
  pIncBtn.addEventListener('click', () => {
    if (!activePreviewKey) return;
    if (selected.has(activePreviewKey)) selected.delete(activePreviewKey);
    else selected.add(activePreviewKey);
    const chk = [...listEl.querySelectorAll<HTMLInputElement>('input[data-clip]')].find((c) => c.dataset.clip === activePreviewKey);
    if (chk) chk.checked = selected.has(activePreviewKey);
    sh.body.querySelectorAll('.shl-presets [data-preset]').forEach((b) => b.classList.remove('on'));
    clearResult();
    paintMeta();
    syncPreviewIncludeBtn();
  });
  previewEl.querySelectorAll<HTMLButtonElement>('[data-pnav]').forEach((btn) => {
    btn.addEventListener('click', () => {
      if (!activePreviewKey || items.length < 2) return;
      const curIdx = items.findIndex((x) => x.key === activePreviewKey);
      if (curIdx < 0) return;
      const delta = Number(btn.dataset.pnav || 0);
      const nextIdx = (curIdx + delta + items.length) % items.length;
      void openClipPreview(items[nextIdx].key, { forceReload: true });
    });
  });
  pAnglesEl.addEventListener('click', (e) => {
    const ab = (e.target as HTMLElement).closest<HTMLButtonElement>('[data-pangle]');
    if (!ab || !activePreviewKey) return;
    const clip = items.find((x) => x.key === activePreviewKey);
    if (!clip) return;
    const nextIdx = Number(ab.dataset.pangle || 0);
    if ((angleIdxByKey.get(clip.key) ?? 0) === nextIdx) return;
    angleIdxByKey.set(clip.key, nextIdx);
    const eff = getEffectiveClip(clip);
    const curThumb = getThumbForClip(clip);
    if (curThumb) patchRowThumbDom(clip.key, curThumb, eff.durationSec);
    else enqueueThumb(clip), pumpThumbQueue();
    clearResult();
    paintMeta();
    void openClipPreview(clip.key, { forceReload: true });
  });
  previewEl.querySelectorAll<HTMLButtonElement>('[data-pspd]').forEach((b) => {
    b.addEventListener('click', () => {
      previewRate = Number(b.dataset.pspd || 1) || 1;
      previewEl.querySelectorAll('[data-pspd]').forEach((x) => x.classList.toggle('on', x === b));
      pVid.playbackRate = previewRate;
    });
  });
  pMuteBtn.addEventListener('click', () => {
    previewMuted = !previewMuted;
    pVid.muted = previewMuted;
    pMuteBtn.classList.toggle('on', !previewMuted);
    pMuteBtn.textContent = previewMuted ? '🔇 Muted' : '🔊 Sound';
  });

  const offCam = gymCam.changed.on(() => {
    syncBuildBtn();
    if (gymCam.online) loadRowThumbs();
  });

  const obs = new MutationObserver(() => {
    if (!document.body.contains(sh.el)) {
      offCam();
      clearPreviewTimer();
      thumbQueue.length = 0;
      thumbAbort.abort();
      previewAbort?.abort();
      revokeAllMediaBlobs();
      obs.disconnect();
    }
  });
  obs.observe(document.body, { childList: true });

  const paintList = (): void => {
    const groups = new Map<string, ShareHighlightClip[]>();
    for (const it of items) {
      const arr = groups.get(it.exName) ?? [];
      arr.push(it);
      groups.set(it.exName, arr);
    }
    listEl.innerHTML = [...groups.entries()]
      .map(([exName, rows]) => {
        const rowsHtml = rows
          .map((r) => {
            const eff = getEffectiveClip(r);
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
                <span class="shl-row-top"><b>${esc(r.subLabel)}</b><small>${eff.durationSec}s</small></span>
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
    const picked = items.filter((x) => selected.has(x.key)).map((x) => getEffectiveClip(x));
    const estMb = estimateShareMb(picked, includeAudio);
    metaEl.textContent = `${picked.length} clip${picked.length === 1 ? '' : 's'} · ~${estMb.toFixed(1)} MB · ${includeAudio ? 'Audio On' : 'Audio Off'} · Expires in 7d`;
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
      sh.body.querySelectorAll('.shl-presets [data-preset]').forEach((b) => b.classList.toggle('on', b === btn));
      selected.clear();
      for (const it of items) {
        const pick = preset === 'all' ? true : preset === 'work' ? it.isWork : it.isTop;
        if (pick) selected.add(it.key);
      }
      listEl.querySelectorAll<HTMLInputElement>('input[data-clip]').forEach((chk) => {
        chk.checked = selected.has(chk.dataset.clip || '');
      });
      clearResult();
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
    sh.body.querySelectorAll('.shl-presets [data-preset]').forEach((b) => b.classList.remove('on'));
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
    if (activePreviewKey) closeClipPreview();
    clearResult();
    building = true;
    buildBtn.disabled = true;
    buildBtn.textContent = `Preparing ${picked.length} clip${picked.length === 1 ? '' : 's'}…`;
    const setBusy = (msg: string) => {
      resEl.innerHTML = `<div class="status busy"><span class="spinner"></span> ${esc(msg)}</div>`;
    };
    setBusy(`Preparing ${picked.length} clip${picked.length === 1 ? '' : 's'}…`);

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
        items: picked.map((p) => {
          const eff = getEffectiveClip(p);
          return {
            exName: p.exName,
            subLabel: p.subLabel,
            loadLabel: p.loadLabel,
            ...(p.rpe ? { rpe: p.rpe } : {}),
            ...(p.prLabel ? { prLabel: p.prLabel } : {}),
            lanUrl: eff.lanUrl,
            fileName: eff.fileName,
            durationSec: eff.durationSec,
            ...(eff.trimStartSec != null ? { trimStartSec: eff.trimStartSec } : {}),
            ...(eff.trimEndSec != null ? { trimEndSec: eff.trimEndSec } : {}),
          };
        }),
      },
      (prog) => {
        if (prog.stage) setBusy(prog.stage);
      },
    );

    building = false;
    if (!res?.ok || (!res.publicUrl && !res.shareUrl)) {
      hasResult = false;
      syncBuildBtn();
      resEl.innerHTML = `<div class="status warn">${esc(res?.error || 'Could not build highlight share page on OptiPlex')}</div>`;
      return;
    }

    hasResult = true;
    syncBuildBtn();
    const primaryUrl = res.publicError && res.shareUrl ? res.shareUrl : (res.publicUrl || res.shareUrl);
    const expLabel = res.expiresAtMs
      ? new Date(res.expiresAtMs).toLocaleDateString([], { month: 'short', day: 'numeric' })
      : '';
    const pubStatus = res.publicError
      ? `LAN link only (${res.publicError})`
      : res.publicUrl
        ? `Live public link${expLabel ? ` · expires ${expLabel}` : ''}`
        : 'LAN preview ready';
    const localPreviewLink = res.publicError && res.publicUrl && res.shareUrl && primaryUrl !== res.shareUrl
      ? `<a class="link" style="font-size:.76rem;align-self:flex-start" href="${esc(res.shareUrl)}" target="_blank" rel="noopener">Local LAN preview ↗</a>`
      : '';

    resEl.innerHTML = `
      <div class="shl-result">
        <div class="shl-res-top">
          <b>✓ ${res.clipCount} clip${res.clipCount === 1 ? '' : 's'} · ${res.totalMb.toFixed(1)} MB · ${res.includeAudio ? 'Audio On' : 'Audio Off'}</b>
          <small>${esc(pubStatus)}</small>
        </div>
        <div class="shl-url-row">
          <span class="shl-url" title="${esc(primaryUrl)}">${esc(primaryUrl)}</span>
          <button class="chipbtn shl-copy" type="button" data-copyurl>Copy</button>
        </div>
        <div class="shl-res-acts">
          <a class="btn" href="${esc(primaryUrl)}" target="_blank" rel="noopener">Preview ↗</a>
          <button class="btn primary" type="button" data-sharelink>Share Link</button>
        </div>
        ${localPreviewLink}
      </div>`;
    resEl.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    resEl.querySelector<HTMLButtonElement>('[data-copyurl]')?.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(primaryUrl);
        toast('Link copied');
      } catch {
        toast('Could not copy link');
      }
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
