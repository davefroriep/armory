import { bodyProfile, keytelKcalPerMin } from '../../domain/energy';
import { sessionStats } from '../../lifts/calc';
import { gymCam, type CreateSharePageRequest, type SuggestedRepWindow } from '../../lifts/gymCam';
import { shareJobs } from '../../lifts/shareJobs';
import { getPlayableNativeVideoUrl, isNative } from '../../native/service';
import { getMeta } from '../../store/db';
import { getSettings } from '../../store/settings';
import {
  applyPeekPreset,
  buildLiftShareModel,
  buildUniqueShareSlug,
  computeLiftCardHeight,
  createPeekState,
  drawShareCard,
  estimateShareMb,
  formatPeekStatus,
  nudgePeekBounds,
  selectHighlightClips,
  shareImage,
  shiftPeekRep,
  type LiftShareHr,
  type PeekEditState,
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

const PEEK_REPS_STORAGE_KEY = 'armory.peek.reps.v1';

function loadSavedPeekRepCount(): 1 | 2 | 3 {
  try {
    const raw = Number(localStorage.getItem(PEEK_REPS_STORAGE_KEY) || 3);
    return raw === 1 ? 1 : raw === 2 ? 2 : 3;
  } catch {
    return 3;
  }
}

/** Build and share an Option-B web highlights or rep-peek page grouped by exercise, with opt-in room audio. */
export async function openShareHighlightsSheet(
  s: LiftSession,
  opts?: { mode?: 'highlights' | 'peek' },
): Promise<void> {
  const mode: 'highlights' | 'peek' = opts?.mode === 'peek' ? 'peek' : 'highlights';
  const unit = liftSettings().unit;
  let preset: ShareHighlightPreset = 'top';
  let step: 'pick' | 'review' = 'pick';
  let peekRepCount: 1 | 2 | 3 = loadSavedPeekRepCount();
  let globalPeekPreset: 'first' | 'middle' | 'last' | 'full' | null = 'middle';
  let analyzingPeeks = false;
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
  const repCountHtml = [1, 2, 3]
    .map((n) => `<button class="chipbtn${peekRepCount === n ? ' on' : ''}" type="button" data-peek-cnt="${n}">${n} ${n === 1 ? 'Rep' : 'Reps'}</button>`)
    .join('');
  const reviewPresetHtml = [
    `<button class="chipbtn" type="button" data-gpeek="first">First ${peekRepCount}</button>`,
    `<button class="chipbtn on" type="button" data-gpeek="middle">Mid ${peekRepCount}</button>`,
    `<button class="chipbtn" type="button" data-gpeek="last">Last ${peekRepCount}</button>`,
    '<button class="chipbtn" type="button" data-gpeek="full">Full</button>',
  ].join('');

  const sh = openSheet(
    `<div class="shl-head">
       <button class="shl-back" type="button" data-back hidden aria-label="Back to clips">←</button>
       <h3 class="sh-title" data-stitle>${mode === 'peek' ? 'Rep peek' : 'Share video highlights'}</h3>
       <button class="shl-pv-close" type="button" data-ok aria-label="Close">✕</button>
     </div>
     <div class="shl-presets" data-presets-pick>${presetHtml}</div>
     <div class="shl-peek-controls" data-presets-review hidden>
       <div class="shl-peek-reps"><span class="shl-peek-reps-lbl">Reps</span>${repCountHtml}</div>
       <div class="shl-presets">${reviewPresetHtml}</div>
     </div>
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
       <label class="shl-sound" data-sound-row>
         <input type="checkbox" id="shareSoundChk">
         <span>Include gym room sound</span>
       </label>
       <div class="shl-meta" data-meta></div>
       <button class="btn primary big" type="button" data-build>${gymCam.online ? (mode === 'peek' ? `Review ${peekRepCount}-rep peeks →` : 'Generate share link') : 'Checking OptiPlex connection…'}</button>
     </div>`,
    { full: true },
  );
  sh.body.classList.add('shl-sheet');

  const backBtn = sh.body.querySelector<HTMLButtonElement>('[data-back]')!;
  const sheetTitleEl = sh.body.querySelector<HTMLElement>('[data-stitle]')!;
  const pickPresetsEl = sh.body.querySelector<HTMLElement>('[data-presets-pick]')!;
  const reviewPresetsEl = sh.body.querySelector<HTMLElement>('[data-presets-review]')!;
  const soundRowEl = sh.body.querySelector<HTMLElement>('[data-sound-row]')!;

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
  const buildBtn = sh.body.querySelector<HTMLButtonElement>('[data-build]')!;
  const soundChk = sh.body.querySelector<HTMLInputElement>('#shareSoundChk')!;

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
  const peekAbort = new AbortController();
  const thumbBlobs = new Map<string, string>();
  const thumbInFlight = new Set<string>();
  const thumbQueue: { clipKey: string; mediaKey: string; lanUrl: string; fileName: string }[] = [];
  let thumbActive = 0;
  const MAX_THUMB_CONCURRENCY = 2;
  const videoBlobs = new Map<string, string>();
  const peekCache = new Map<string, SuggestedRepWindow>();
  const peekStateByKey = new Map<string, PeekEditState>();
  const peekInFlight = new Map<string, Promise<void>>();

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
    buildBtn.hidden = false;
    if (analyzingPeeks) {
      buildBtn.disabled = true;
      buildBtn.textContent = 'Analyzing reps…';
      return;
    }
    if (shareJobs.state.phase === 'running') {
      buildBtn.disabled = false;
      buildBtn.textContent = 'Building share in top bar…';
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
      buildBtn.textContent = mode === 'peek' && step === 'pick' ? `Review ${peekRepCount}-rep peeks →` : 'Generate share link';
      return;
    }
    buildBtn.disabled = false;
    buildBtn.textContent = 'Connect to home Wi-Fi · Tap to retry';
  };

  const revokeAllMediaBlobs = (): void => {
    for (const u of thumbBlobs.values()) URL.revokeObjectURL(u);
    thumbBlobs.clear();
    for (const u of videoBlobs.values()) URL.revokeObjectURL(u);
    videoBlobs.clear();
  };
  const clearResult = (): void => { syncBuildBtn(); };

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

  const getNavList = (): ShareHighlightClip[] =>
    step === 'review' ? items.filter((x) => selected.has(x.key)) : items;

  const clipNeedsPeekFetch = (c: ShareHighlightClip, repCount: number): boolean => {
    const eff = getEffectiveClip(c);
    const cached = peekCache.get(eff.mediaKey);
    if (!cached) return true;
    const hasReps = Array.isArray(cached.reps) && cached.reps.length > 0;
    const logged = c.loggedReps ?? 99;
    return !hasReps && cached.mode === 'full' && logged > repCount;
  };

  const ensurePeeksForClips = async (targets: ShareHighlightClip[], repCount = peekRepCount): Promise<void> => {
    if (!gymCam.online || !targets.length) return;
    const missing: ShareHighlightClip[] = [];
    const waitPromises: Promise<void>[] = [];
    for (const c of targets) {
      const eff = getEffectiveClip(c);
      if (!clipNeedsPeekFetch(c, repCount)) continue;
      const inflight = peekInFlight.get(eff.mediaKey);
      if (inflight) {
        waitPromises.push(inflight);
      } else {
        missing.push(c);
      }
    }
    if (missing.length > 0) {
      const reqItems = missing.map((c) => {
        const eff = getEffectiveClip(c);
        return {
          key: eff.mediaKey,
          lanUrl: eff.lanUrl,
          fileName: eff.fileName,
          exName: c.exName,
          exId: c.exId,
          camera: eff.camera,
          ...(c.loggedReps != null ? { loggedReps: c.loggedReps } : {}),
          ...(c.exType ? { exType: c.exType } : {}),
          ...(eff.trimStartSec != null ? { trimStartSec: eff.trimStartSec } : {}),
          ...(eff.trimEndSec != null ? { trimEndSec: eff.trimEndSec } : {}),
        };
      });
      const batchPromise = gymCam
        .suggestRepWindows(reqItems, repCount, peekAbort.signal)
        .then((res) => {
          if (!res?.ok || !Array.isArray(res.items)) return;
          for (const item of res.items) {
            if (item?.key) peekCache.set(item.key, item);
          }
        })
        .catch(() => {})
        .finally(() => {
          for (const ri of reqItems) peekInFlight.delete(ri.key);
        });
      for (const ri of reqItems) peekInFlight.set(ri.key, batchPromise);
      waitPromises.push(batchPromise);
    }
    if (waitPromises.length) await Promise.all(waitPromises);
  };

  const getPeekState = (c: ShareHighlightClip): PeekEditState => {
    const eff = getEffectiveClip(c);
    const existing = peekStateByKey.get(c.key);
    if (existing && existing.mediaKey === eff.mediaKey) return existing;
    const win = peekCache.get(eff.mediaKey) ?? null;
    const created = createPeekState(
      c.key,
      eff.mediaKey,
      eff.durationSec,
      eff.trimStartSec,
      eff.trimEndSec,
      win,
      peekRepCount,
    );
    peekStateByKey.set(c.key, created);
    return created;
  };

  const syncPreviewToPeek = (clip: ShareHighlightClip, pst: PeekEditState): void => {
    if (step !== 'review' || activePreviewKey !== clip.key) return;
    activeTrimStart = pst.startSec;
    activeTrimEnd = pst.endSec;
    const durStr = `${(pst.endSec - pst.startSec).toFixed(1)}s`;
    pSubEl.textContent = `${clip.subLabel} · ${clip.loadLabel} · ${pst.peekLabel || 'Full clip'} (${durStr})`;
    if (pVid.readyState >= 1 && (pVid.currentTime < activeTrimStart - 0.1 || pVid.currentTime > activeTrimEnd + 0.1)) {
      try { pVid.currentTime = activeTrimStart; } catch { /* ignore */ }
    }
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
    const navList = getNavList();
    const idx = navList.findIndex((x) => x.key === key);
    if (idx < 0) return;
    const clip = navList[idx];
    const eff = getEffectiveClip(clip);

    clearPreviewTimer();
    previewAbort?.abort();
    previewAbort = null;
    const seq = ++previewSeq;
    activePreviewKey = key;
    if (step === 'review') {
      const pst = getPeekState(clip);
      activeTrimStart = pst.startSec;
      activeTrimEnd = pst.endSec;
    } else {
      activeTrimStart = eff.trimStartSec ?? 0;
      activeTrimEnd = (eff.trimEndSec != null && eff.trimEndSec > activeTrimStart + 0.25) ? eff.trimEndSec : null;
    }

    listEl.classList.add('has-preview');
    listEl.querySelectorAll<HTMLElement>('[data-row]').forEach((row) => {
      const match = row.dataset.row === key;
      row.classList.toggle('previewing', match);
      if (match) row.scrollIntoView({ block: 'nearest' });
    });

    pTitleEl.textContent = clip.exName;
    if (step === 'review') {
      const pst = getPeekState(clip);
      const durStr = `${(pst.endSec - pst.startSec).toFixed(1)}s`;
      pSubEl.textContent = `${clip.subLabel} · ${clip.loadLabel} · ${pst.peekLabel || 'Full clip'} (${durStr})`;
      pIncBtn.hidden = true;
      pAnglesEl.hidden = true;
      pAnglesEl.innerHTML = '';
    } else {
      const trimTag = activeTrimEnd != null ? ` · ${eff.durationSec}s trim` : '';
      pSubEl.textContent = `${clip.subLabel} · ${clip.loadLabel}${trimTag}`;
      pIncBtn.hidden = false;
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
    }
    pIdxEl.textContent = `${idx + 1} / ${navList.length}`;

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
      const navList = getNavList();
      if (!activePreviewKey || navList.length < 2) return;
      const curIdx = navList.findIndex((x) => x.key === activePreviewKey);
      if (curIdx < 0) return;
      const delta = Number(btn.dataset.pnav || 0);
      const nextIdx = (curIdx + delta + navList.length) % navList.length;
      void openClipPreview(navList[nextIdx].key, { forceReload: true });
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
    if (gymCam.online) {
      loadRowThumbs();
      if (mode === 'peek') {
        void ensurePeeksForClips(items.filter((x) => selected.has(x.key)));
      }
    }
  });
  const offShareJob = shareJobs.changed.on(() => syncBuildBtn());

  const obs = new MutationObserver(() => {
    if (!document.body.contains(sh.el)) {
      offCam();
      offShareJob();
      clearPreviewTimer();
      thumbQueue.length = 0;
      thumbAbort.abort();
      peekAbort.abort();
      previewAbort?.abort();
      revokeAllMediaBlobs();
      obs.disconnect();
    }
  });
  obs.observe(document.body, { childList: true });

  const renderPeekCardHtml = (r: ShareHighlightClip, pst: PeekEditState): string => {
    const thumbSrc = getThumbForClip(r);
    const durVal = Math.max(0.5, pst.endSec - pst.startSec);
    const hasRepSlices = pst.reps.length > peekRepCount;
    const isRepWindow = hasRepSlices && pst.preset !== 'full';
    const maxStartIdx = Math.max(0, pst.reps.length - Math.max(1, pst.repEndIdx - pst.repStartIdx + 1));
    const pillsHtml = hasRepSlices
      ? [
          `<button class="chipbtn${pst.preset === 'first' ? ' on' : ''}" type="button" data-pset="${esc(r.key)}:first">First ${peekRepCount}</button>`,
          `<button class="chipbtn${pst.preset === 'middle' ? ' on' : ''}" type="button" data-pset="${esc(r.key)}:middle">Mid ${peekRepCount}</button>`,
          `<button class="chipbtn${pst.preset === 'last' ? ' on' : ''}" type="button" data-pset="${esc(r.key)}:last">Last ${peekRepCount}</button>`,
          `<button class="chipbtn${pst.preset === 'full' ? ' on' : ''}" type="button" data-pset="${esc(r.key)}:full">Full</button>`,
        ].join('')
      : (pst.mode === 'hold' || pst.mode === 'estimate')
        ? [
            `<button class="chipbtn${pst.preset !== 'full' ? ' on' : ''}" type="button" data-pset="${esc(r.key)}:middle">Peek</button>`,
            `<button class="chipbtn${pst.preset === 'full' ? ' on' : ''}" type="button" data-pset="${esc(r.key)}:full">Full</button>`,
          ].join('')
        : '<span class="shl-peek-pill-note">Short set · Full clip</span>';

    const repShiftHtml = isRepWindow
      ? `<div class="shl-peek-shift">
           <button class="chipbtn" type="button" data-pshift="${esc(r.key)}:-1"${pst.repStartIdx <= 0 ? ' disabled' : ''}>‹ Rep</button>
           <button class="chipbtn" type="button" data-pshift="${esc(r.key)}:1"${pst.repStartIdx >= maxStartIdx ? ' disabled' : ''}>Rep ›</button>
         </div>`
      : '';

    return `<div class="shl-peek-card${activePreviewKey === r.key ? ' previewing' : ''}" data-row="${esc(r.key)}">
      <div class="shl-peek-top">
        <button class="shl-row-thumb" type="button" data-prev="${esc(r.key)}" aria-label="Preview ${esc(r.exName)} peek">
          ${thumbSrc ? `<img src="${esc(thumbSrc)}" alt="" loading="eager">` : '<span class="shl-row-thumb-ph"></span>'}
          <span class="shl-row-play">▶</span>
        </button>
        <div class="shl-peek-info">
          <div class="shl-peek-title"><b>${esc(r.exName)}</b><small>${durVal.toFixed(1)}s</small></div>
          <small class="shl-row-sub">${esc(r.subLabel)} · ${esc(r.loadLabel)}</small>
          <div class="shl-peek-status">${esc(formatPeekStatus(pst))} · <span>${pst.startSec.toFixed(1)}s–${pst.endSec.toFixed(1)}s</span></div>
        </div>
      </div>
      <div class="shl-peek-pills">${pillsHtml}</div>
      <div class="shl-peek-nudge">
        ${repShiftHtml}
        <div class="shl-peek-fine">
          <span>Start</span>
          <button class="chipbtn" type="button" data-pnudge="${esc(r.key)}:start:-0.5">−.5</button>
          <button class="chipbtn" type="button" data-pnudge="${esc(r.key)}:start:0.5">+.5</button>
        </div>
        <div class="shl-peek-fine">
          <span>End</span>
          <button class="chipbtn" type="button" data-pnudge="${esc(r.key)}:end:-0.5">−.5</button>
          <button class="chipbtn" type="button" data-pnudge="${esc(r.key)}:end:0.5">+.5</button>
        </div>
      </div>
    </div>`;
  };

  const paintList = (): void => {
    if (step === 'review') {
      const picked = items.filter((x) => selected.has(x.key));
      listEl.innerHTML = picked.map((r) => renderPeekCardHtml(r, getPeekState(r))).join('');
      loadRowThumbs();
      return;
    }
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
    const picked = items.filter((x) => selected.has(x.key));
    if (step === 'review') {
      const slices = picked.map((x) => {
        const pst = getPeekState(x);
        return { durationSec: Math.max(1, Math.round(pst.endSec - pst.startSec)) };
      });
      const totalSec = slices.reduce((sum, x) => sum + x.durationSec, 0);
      const estMb = estimateShareMb(slices, includeAudio);
      metaEl.textContent = `${picked.length} peek${picked.length === 1 ? '' : 's'} · ${totalSec}s · ~${estMb.toFixed(1)} MB · ${includeAudio ? 'Audio On' : 'Audio Off'} · Expires in 7d`;
      syncBuildBtn();
      return;
    }
    const effPicked = picked.map((x) => getEffectiveClip(x));
    const estMb = estimateShareMb(effPicked, includeAudio);
    metaEl.textContent = `${picked.length} clip${picked.length === 1 ? '' : 's'} · ~${estMb.toFixed(1)} MB · ${includeAudio ? 'Audio On' : 'Audio Off'} · Expires in 7d`;
    syncBuildBtn();
    syncPreviewIncludeBtn();
  };

  const syncReviewPresetChrome = (): void => {
    reviewPresetsEl.querySelectorAll<HTMLButtonElement>('[data-peek-cnt]').forEach((b) => {
      b.classList.toggle('on', Number(b.dataset.peekCnt) === peekRepCount);
    });
    const lblMap: Record<string, string> = {
      first: `First ${peekRepCount}`,
      middle: `Mid ${peekRepCount}`,
      last: `Last ${peekRepCount}`,
      full: 'Full',
    };
    reviewPresetsEl.querySelectorAll<HTMLButtonElement>('[data-gpeek]').forEach((b) => {
      const k = b.dataset.gpeek || '';
      if (lblMap[k]) b.textContent = lblMap[k];
      b.classList.toggle('on', k === globalPeekPreset);
    });
    if (step === 'review') sheetTitleEl.textContent = `Approve ${peekRepCount}-rep peeks`;
  };

  const syncStepChrome = (): void => {
    const inReview = step === 'review';
    backBtn.hidden = !inReview;
    sheetTitleEl.textContent = inReview ? `Approve ${peekRepCount}-rep peeks` : (mode === 'peek' ? 'Rep peek' : 'Share video highlights');
    pickPresetsEl.hidden = inReview;
    reviewPresetsEl.hidden = !inReview;
    soundRowEl.hidden = inReview;
    if (inReview) syncReviewPresetChrome();
  };

  const enterReviewStep = async (): Promise<void> => {
    const picked = items.filter((x) => selected.has(x.key));
    if (!picked.length) return;
    if (activePreviewKey) closeClipPreview();
    step = 'review';
    syncStepChrome();
    const needsFetch = picked.some((c) => clipNeedsPeekFetch(c, peekRepCount));
    if (needsFetch && gymCam.online) {
      analyzingPeeks = true;
      listEl.innerHTML = `<div class="shl-peek-loading"><span class="spinner"></span><span>Finding ${peekRepCount}-rep windows…</span></div>`;
      metaEl.textContent = `Analyzing ${picked.length} clip${picked.length === 1 ? '' : 's'}…`;
      syncBuildBtn();
      await ensurePeeksForClips(picked, peekRepCount);
      analyzingPeeks = false;
    }
    if (!document.body.contains(sh.el) || step !== 'review') return;
    for (const c of picked) getPeekState(c);
    paintList();
    paintMeta();
  };

  const exitReviewStep = (): void => {
    if (activePreviewKey) closeClipPreview();
    analyzingPeeks = false;
    step = 'pick';
    syncStepChrome();
    paintList();
    paintMeta();
  };

  paintList();
  paintMeta();
  if (mode === 'peek' && gymCam.online) {
    void ensurePeeksForClips(items.filter((x) => selected.has(x.key)));
  }
  if (!gymCam.online) {
    void gymCam.probe(2000, true).finally(() => {
      probing = false;
      syncBuildBtn();
      if (mode === 'peek' && gymCam.online) {
        void ensurePeeksForClips(items.filter((x) => selected.has(x.key)));
      }
    });
  }

  sh.body.querySelector('[data-ok]')!.addEventListener('click', () => sh.close());
  backBtn.addEventListener('click', () => exitReviewStep());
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
      if (mode === 'peek' && gymCam.online) {
        void ensurePeeksForClips(items.filter((x) => selected.has(x.key)));
      }
    });
  });

  reviewPresetsEl.querySelectorAll<HTMLButtonElement>('[data-peek-cnt]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const nextCnt = Number(btn.dataset.peekCnt) === 1 ? 1 : Number(btn.dataset.peekCnt) === 2 ? 2 : 3;
      if (nextCnt === peekRepCount) return;
      peekRepCount = nextCnt;
      try { localStorage.setItem(PEEK_REPS_STORAGE_KEY, String(nextCnt)); } catch { /* ignore */ }
      syncReviewPresetChrome();
      const picked = items.filter((x) => selected.has(x.key));
      for (const c of picked) {
        const cur = getPeekState(c);
        const targetPreset: 'first' | 'middle' | 'last' | 'full' =
          cur.preset === 'first' || cur.preset === 'last' || cur.preset === 'middle'
            ? cur.preset
            : (cur.preset === 'full' && cur.reps.length > nextCnt)
              ? (globalPeekPreset && globalPeekPreset !== 'full' ? globalPeekPreset : 'middle')
              : (cur.preset === 'custom' ? 'middle' : cur.preset);
        const next = applyPeekPreset(cur, targetPreset, peekRepCount);
        peekStateByKey.set(c.key, next);
        syncPreviewToPeek(c, next);
      }
      paintList();
      paintMeta();
      const needsReanalyze = picked.filter((c) => clipNeedsPeekFetch(c, peekRepCount));
      if (needsReanalyze.length && gymCam.online) {
        void ensurePeeksForClips(needsReanalyze, peekRepCount).then(() => {
          if (!document.body.contains(sh.el) || step !== 'review') return;
          for (const c of needsReanalyze) {
            const eff = getEffectiveClip(c);
            const win = peekCache.get(eff.mediaKey);
            if (!win) continue;
            const created = createPeekState(
              c.key,
              eff.mediaKey,
              eff.durationSec,
              eff.trimStartSec,
              eff.trimEndSec,
              win,
              peekRepCount,
            );
            peekStateByKey.set(c.key, created);
            syncPreviewToPeek(c, created);
          }
          paintList();
          paintMeta();
        });
      }
    });
  });

  reviewPresetsEl.querySelectorAll<HTMLButtonElement>('[data-gpeek]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const gPreset = (btn.dataset.gpeek as 'first' | 'middle' | 'last' | 'full') || 'middle';
      globalPeekPreset = gPreset;
      reviewPresetsEl.querySelectorAll('[data-gpeek]').forEach((b) => b.classList.toggle('on', b === btn));
      const picked = items.filter((x) => selected.has(x.key));
      for (const c of picked) {
        const next = applyPeekPreset(getPeekState(c), gPreset, peekRepCount);
        peekStateByKey.set(c.key, next);
        syncPreviewToPeek(c, next);
      }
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
    const psetBtn = t.closest<HTMLButtonElement>('[data-pset]');
    if (psetBtn && step === 'review') {
      const raw = psetBtn.dataset.pset || '';
      const sep = raw.lastIndexOf(':');
      const key = raw.slice(0, sep);
      const kind = raw.slice(sep + 1) as 'first' | 'middle' | 'last' | 'full';
      const clip = items.find((x) => x.key === key);
      if (clip) {
        const next = applyPeekPreset(getPeekState(clip), kind, peekRepCount);
        peekStateByKey.set(clip.key, next);
        globalPeekPreset = null;
        reviewPresetsEl.querySelectorAll('[data-gpeek]').forEach((b) => b.classList.remove('on'));
        syncPreviewToPeek(clip, next);
        paintList();
        paintMeta();
      }
      return;
    }
    const shiftBtn = t.closest<HTMLButtonElement>('[data-pshift]');
    if (shiftBtn && step === 'review') {
      const raw = shiftBtn.dataset.pshift || '';
      const sep = raw.lastIndexOf(':');
      const key = raw.slice(0, sep);
      const delta = Number(raw.slice(sep + 1)) < 0 ? -1 : 1;
      const clip = items.find((x) => x.key === key);
      if (clip) {
        const next = shiftPeekRep(getPeekState(clip), delta);
        peekStateByKey.set(clip.key, next);
        globalPeekPreset = null;
        reviewPresetsEl.querySelectorAll('[data-gpeek]').forEach((b) => b.classList.remove('on'));
        syncPreviewToPeek(clip, next);
        paintList();
        paintMeta();
      }
      return;
    }
    const nudgeBtn = t.closest<HTMLButtonElement>('[data-pnudge]');
    if (nudgeBtn && step === 'review') {
      const raw = nudgeBtn.dataset.pnudge || '';
      const parts = raw.split(':');
      const deltaSec = Number(parts.pop() || 0);
      const edge = parts.pop() === 'start' ? 'start' : 'end';
      const key = parts.join(':');
      const clip = items.find((x) => x.key === key);
      if (clip && Number.isFinite(deltaSec)) {
        const next = nudgePeekBounds(getPeekState(clip), edge, deltaSec);
        peekStateByKey.set(clip.key, next);
        reviewPresetsEl.querySelectorAll('[data-gpeek]').forEach((b) => b.classList.remove('on'));
        syncPreviewToPeek(clip, next);
        paintList();
        paintMeta();
      }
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
    if (analyzingPeeks) return;
    if (shareJobs.state.phase === 'running') {
      toast('Share already building — check top bar');
      return;
    }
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

    if (mode === 'peek' && step === 'pick') {
      await enterReviewStep();
      return;
    }

    if (activePreviewKey) closeClipPreview();

    const d = new Date(s.startMs);
    const shareModel = buildLiftShareModel(s, { unit });
    const req: CreateSharePageRequest = {
      sessionId: s.id,
      slug: buildUniqueShareSlug(s.name, s.startMs, mode),
      title: s.name,
      dateLabel: d.toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' }),
      summaryMeta: `${shareModel.durationLabel} · ${shareModel.sets} sets · ${shareModel.volumeVal} ${shareModel.unit}`,
      includeAudio,
      shareMode: mode,
      ...(mode === 'peek' ? { peekRepCount } : {}),
      uniqueSlug: true,
      workoutRows: shareModel.rows.map((r) => ({
        exName: r.name,
        summary: r.summary,
        ...(r.prLabel ? { prLabel: r.prLabel } : {}),
      })),
      ...(shareModel.prCount > 0 ? { prCount: shareModel.prCount } : {}),
      items: picked.map((p) => {
        const eff = getEffectiveClip(p);
        if (mode === 'peek') {
          const pst = getPeekState(p);
          const durSec = Math.max(1, Math.round(pst.endSec - pst.startSec));
          const isFull = pst.preset === 'full' && pst.startSec <= pst.baseStartSec + 0.05 && pst.endSec >= pst.baseEndSec - 0.05;
          return {
            exName: p.exName,
            subLabel: p.subLabel,
            loadLabel: p.loadLabel,
            ...(p.rpe ? { rpe: p.rpe } : {}),
            ...(p.prLabel ? { prLabel: p.prLabel } : {}),
            ...(pst.peekLabel ? { peekLabel: pst.peekLabel } : {}),
            lanUrl: eff.lanUrl,
            fileName: eff.fileName,
            durationSec: durSec,
            ...(!isFull ? { trimStartSec: pst.startSec, trimEndSec: pst.endSec } : {}),
          };
        }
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
    };

    sh.close();
    void shareJobs.start(req);
  });
}
