import { active } from '../../lifts/active';
import { findPrComparisonClip } from '../../lifts/calc';
import { resolveCompareRepWindow } from '../../lifts/compare';
import {
  gymCam, type GymCamPreviewResult, type GymCamSavedClip, type GymCamTapeFrame, type GymCamTimeline,
} from '../../lifts/gymCam';
import {
  camsForExercise, DEFAULT_CAM_OPTIONS, DEFAULT_FALLBACK_CAM, driveUrlFor, normalizeCamList,
} from '../../lifts/logic';
import {
  extractMp4CreationMs, formatPixelFilename, inferPixelVideoLink, sortDeviceVideosNewestFirst,
} from '../../lifts/mp4';
import { shareImage } from '../../lifts/share';
import { lifts } from '../../lifts/store';
import { fmtKg, fromDisplay, KG_PER_LB, liftSettings, toDisplay } from '../../lifts/settings';
import {
  applyClipMarker, buildCoachAngleOptions, buildTimelineCandidates, computeClipZoomWindow,
  computeScrubWindow, computeSetBracketContext, dragScrubTrimHandle, findNearestFrameIndex,
  fmtRelativeToCheck, formatCandidateLabel, isTapeWithinRetention, nextRecordedView, orderedRecordedViews,
  orderSheetCameras, resolveClipSoundState, resolveShareExportAudioState, resolveStagePlaySource, shortCamLabel,
  shortExerciseName, tapeDaysRemaining,
  type SetBracketContext, type SmartSetCandidateLike, type TimelineCandidate,
} from '../../lifts/tape';
import {
  computeCompareSyncWindow, computeTrimViewport, createTrimState, dragTrimHandle, fmtPreciseTime,
  FRAME_FPS, isTrimDirty, isTrimmed, resolvePlayStart, resolveTrimBarAction, revertUnsavedTrim,
  roundMs, stepLockedCompareTimes, stepTrimFrames,
  type CompareFocus, type TrimFocus, type TrimState, type TrimViewport,
} from '../../lifts/trimmer';
import type { LiftSession, LiftSet, SessionEx, VideoMeta } from '../../lifts/types';
import { uid } from '../../lifts/types';
import {
  exportNativeVideo, getPlayableNativeVideoUrl, isNative, listNativeDeviceVideos,
  openNativeVideoUri, pickNativeDcimVideo, recordNativeVideo, type DeviceVideoEntry,
} from '../../native/service';
import { getSettings } from '../../store/settings';
import { getWallboardReplay, setWallboardReplay } from '../../wallboard/state';
import { wallboard } from '../../wallboard/sync';
import { esc } from '../dom';
import { BarPathController, offerBarPath, type BarPathUiState } from './barPath';
import { confirmSheet, openSheet, promptSheet, toast, type Sheet } from './kit';
import { formatLoadReadout } from '../../rackclip/types';
import { cachedBarPath } from '../../lifts/rackClipBridge';

export { driveUrlFor };

export interface VideoTarget {
  session: LiftSession;
  se: SessionEx;
  set: LiftSet;
}

const VIDEO_EXT = /\.(mp4|mov|webm|mkv|m4v|3gp)$/i;
const sessionFiles = new Map<string, Blob>();
const MAX_LOCAL_CACHE_BYTES = 64 * 1024 * 1024;
const MAX_BLOB_PREFETCH_BYTES = 8 * 1024 * 1024;
const SHORT_RETRO_LOOP_MAX_SEC = 45;
const MAX_SESSION_BLOBS = 6;
const cacheSessionBlob = (id: string, blob: Blob): void => {
  if (sessionFiles.has(id)) sessionFiles.delete(id);
  sessionFiles.set(id, blob);
  while (sessionFiles.size > MAX_SESSION_BLOBS) {
    const oldest = sessionFiles.keys().next().value;
    if (oldest !== undefined) sessionFiles.delete(oldest);
    else break;
  }
};
const isMobileWeb = (): boolean => !isNative() && /Android|iPhone|iPad|iPod/i.test(navigator.userAgent);

const clamp = (v: number, lo: number, hi: number): number => Math.min(hi, Math.max(lo, v));

const fmtEpochClock = (ms: number): string =>
  new Date(ms).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', second: '2-digit', hour12: true });

const blobToBase64 = (blob: Blob): Promise<string> =>
  new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(',')[1] ?? '');
    r.onerror = () => reject(r.error);
    r.readAsDataURL(blob);
  });

const startTimerForVideo = (s: LiftSession): void => {
  if (s.status === 'active') active.ensureStarted(s, true);
};

const resetTimerIfIdle = async (s: LiftSession | undefined): Promise<void> => {
  if (s?.status === 'active') await active.resetIfNoneLogged(s);
};

const pickMime = (): string => {
  const c = ['video/mp4;codecs=avc1', 'video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm'];
  return c.find((m) => typeof MediaRecorder !== 'undefined' && MediaRecorder.isTypeSupported(m)) ?? '';
};

/** Poster frame (small JPEG data URL) + duration so lists don't have to decode or store large videos. */
async function probeBlob(blob: Blob): Promise<{ thumb: string; durationSec: number }> {
  return new Promise((resolve) => {
    const url = URL.createObjectURL(blob);
    const v = document.createElement('video');
    v.muted = true;
    v.playsInline = true;
    v.preload = 'metadata';
    let durationSec = 0;
    const done = (thumb: string): void => { URL.revokeObjectURL(url); resolve({ thumb, durationSec }); };
    const timer = setTimeout(() => done(''), 5000);
    v.onloadeddata = () => {
      if (Number.isFinite(v.duration) && v.duration > 0) durationSec = Math.round(v.duration);
      v.currentTime = Math.min(0.4, (v.duration || 1) / 2);
    };
    v.onseeked = () => {
      clearTimeout(timer);
      const c = document.createElement('canvas');
      const w = 200;
      c.width = w;
      c.height = Math.max(1, Math.round((w * (v.videoHeight || 9)) / (v.videoWidth || 16)));
      c.getContext('2d')!.drawImage(v, 0, 0, c.width, c.height);
      done(c.toDataURL('image/jpeg', 0.6));
    };
    v.onerror = () => { clearTimeout(timer); done(''); };
    v.src = url;
  });
}

async function storeBlobClip(t: VideoTarget, blob: Blob, mime: string, fileName?: string): Promise<VideoMeta> {
  void navigator.storage?.persist?.();
  startTimerForVideo(t.session);
  const { thumb, durationSec } = await probeBlob(blob);
  const meta: VideoMeta = {
    id: uid(), sessionId: t.session.id, exId: t.se.exId, setId: t.set.id, ms: Date.now(),
    mime: mime || blob.type || 'video/mp4', bytes: blob.size, thumb, source: 'phone',
    ...(fileName ? { fileName } : {}),
    ...(durationSec ? { durationSec } : {}),
  };
  await lifts.addVideo(meta, blob);
  t.set.vids = [...(t.set.vids ?? []), meta.id];
  lifts.saveSession(t.session, true);
  return meta;
}

async function storeLinkClip(t: VideoTarget, o: Partial<VideoMeta> & { fileName?: string }): Promise<VideoMeta> {
  startTimerForVideo(t.session);
  const meta: VideoMeta = {
    id: uid(),
    sessionId: t.session.id,
    exId: t.se.exId,
    setId: t.set.id,
    ms: Date.now(),
    mime: o.mime || 'video/mp4',
    bytes: o.bytes ?? 0,
    thumb: o.thumb ?? '',
    linkOnly: true,
    source: o.source ?? 'dcim',
    ...(o.fileName ? { fileName: o.fileName } : {}),
    ...(o.driveQuery ? { driveQuery: o.driveQuery } : {}),
    ...(o.fileMs ? { fileMs: o.fileMs } : {}),
    ...(o.durationSec ? { durationSec: o.durationSec } : {}),
    ...(o.uri ? { uri: o.uri } : {}),
  };
  await lifts.addVideo(meta);
  t.set.vids = [...(t.set.vids ?? []), meta.id];
  lifts.saveSession(t.session, true);
  return meta;
}

async function handlePickedFile(t: VideoTarget, f: File, mode: 'capture' | 'pick'): Promise<VideoMeta | null> {
  if (!(f.type.startsWith('video/') || VIDEO_EXT.test(f.name))) {
    toast('Pick a video file (.mp4, .mov, .webm)');
    await resetTimerIfIdle(t.session);
    return null;
  }
  startTimerForVideo(t.session);
  const { thumb, durationSec } = await probeBlob(f);
  if (mode === 'capture') {
    const startMs = Math.max(0, (f.lastModified || Date.now()) - durationSec * 1000);
    const fileName = /^PXL_/i.test(f.name) ? f.name : formatPixelFilename(startMs);
    const meta = await storeBlobClip(t, f, f.type, fileName);
    if (!meta.thumb && thumb) { meta.thumb = thumb; await lifts.saveVideoMeta(meta); }
    return meta;
  }
  const endMs = (await extractMp4CreationMs(f)) ?? (f.lastModified || Date.now());
  const { fileName, driveQuery } = inferPixelVideoLink(f.name, endMs, durationSec);
  const meta = await storeLinkClip(t, {
    fileName,
    driveQuery,
    bytes: f.size,
    fileMs: f.lastModified || endMs,
    mime: f.type || 'video/mp4',
    durationSec,
    thumb,
    source: 'dcim',
  });
  sessionFiles.set(meta.id, f);
  return meta;
}

const fmtVideoDuration = (sec: number): string => {
  const s = Math.max(0, Math.round(sec));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${m}:${String(r).padStart(2, '0')}`;
};

const fmtVideoTimestamp = (ms: number): string => {
  if (!ms) return 'Recent video';
  const d = new Date(ms);
  const now = new Date();
  const ymd = (x: Date) => `${x.getFullYear()}-${x.getMonth()}-${x.getDate()}`;
  const yest = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1);
  const time = d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', hour12: true });
  if (ymd(d) === ymd(now)) return `Today · ${time}`;
  if (ymd(d) === ymd(yest)) return `Yesterday · ${time}`;
  const date = d.toLocaleDateString([], {
    month: 'short',
    day: 'numeric',
    ...(d.getFullYear() !== now.getFullYear() ? { year: 'numeric' } : {}),
  });
  return `${date} · ${time}`;
};

async function pickDcimFromSaf(t: VideoTarget): Promise<VideoMeta | null> {
  const p = await pickNativeDcimVideo();
  if (p?.error) {
    toast('Pick a video file (.mp4, .mov, .webm)');
    await resetTimerIfIdle(t.session);
    return null;
  }
  if (!p?.picked || !p.fileName) return null;
  return storeLinkClip(t, {
    fileName: p.fileName,
    bytes: p.bytes ?? 0,
    fileMs: p.fileMs,
    mime: p.mime || 'video/mp4',
    durationSec: p.durationSec,
    thumb: p.thumb ?? '',
    uri: p.uri,
    source: 'dcim',
  });
}

async function openNativeVideoPickerSheet(t: VideoTarget): Promise<VideoMeta | null> {
  const initial = await listNativeDeviceVideos(48);
  if (!initial?.granted) {
    return pickDcimFromSaf(t);
  }
  return new Promise((resolve) => {
    let resolved: VideoMeta | null = null;
    let done = false;
    let deferResolve = false;
    let loadingMore = false;
    let entries: DeviceVideoEntry[] = sortDeviceVideosNewestFirst(initial.videos);
    let hasMore = !!initial.hasMore;
    let selectedIdx = -1;
    let previewGen = 0;
    let previewLoading = false;
    let previewUrl = '';
    let previewErr = '';
    let dragPickRail = false;

    const sh = openSheet(
      `<h3 class="sh-title">Select Video</h3>
       <div class="vpick-sub">Tap a clip to scrub &amp; preview · Newest first</div>
       <div class="vpick-preview" id="vpickPreview" hidden></div>
       <div id="vpickList"></div>
       <div class="vpick-foot" id="vpickFoot"></div>`,
      {
        full: true,
        onClose: () => {
          releasePreviewVideo();
          if (!done && !deferResolve) {
            done = true;
            resolve(resolved);
          }
        },
      },
    );

    const releasePreviewVideo = (): void => {
      dragPickRail = false;
      const vid = sh.body.querySelector<HTMLVideoElement>('#vpickVid');
      if (vid) {
        vid.pause();
        vid.removeAttribute('src');
        vid.load();
      }
    };

    const syncCardSel = (): void => {
      sh.body.querySelectorAll<HTMLElement>('[data-vidx]').forEach((card) => {
        card.classList.toggle('sel', Number(card.dataset.vidx) === selectedIdx);
      });
    };

    const syncPickScrub = (): void => {
      const vid = sh.body.querySelector<HTMLVideoElement>('#vpickVid');
      const fill = sh.body.querySelector<HTMLElement>('#vpickFill');
      const head = sh.body.querySelector<HTMLElement>('#vpickHead');
      const timeEl = sh.body.querySelector<HTMLElement>('#vpickTime');
      const playBtn = sh.body.querySelector<HTMLButtonElement>('[data-pplay]');
      const entry = entries[selectedIdx];
      const fallbackDur = entry?.durationSec ?? 0;
      const dur = vid && Number.isFinite(vid.duration) && vid.duration > 0 ? vid.duration : fallbackDur;
      const cur = vid && Number.isFinite(vid.currentTime) ? vid.currentTime : 0;
      const pct = dur > 0 ? clamp((cur / dur) * 100, 0, 100) : 0;
      if (fill) fill.style.width = `${pct.toFixed(2)}%`;
      if (head) head.style.left = `${pct.toFixed(2)}%`;
      if (timeEl) timeEl.textContent = `${fmtVideoDuration(cur)} / ${fmtVideoDuration(dur)}`;
      if (playBtn) {
        const playing = !!vid && !vid.paused && !vid.ended;
        playBtn.classList.toggle('on', playing);
        playBtn.textContent = playing ? '⏸' : '▶';
      }
    };

    const renderList = (): void => {
      const listEl = sh.body.querySelector<HTMLElement>('#vpickList');
      const footEl = sh.body.querySelector<HTMLElement>('#vpickFoot');
      if (listEl) {
        listEl.innerHTML = entries.length
          ? `<div class="vpick-grid">${entries.map((v, idx) => `<button class="vpick-card${idx === selectedIdx ? ' sel' : ''}" type="button" data-vidx="${idx}">
              <span class="vpick-th" style="${v.thumb ? `background-image:url(${v.thumb})` : ''}">
                ${v.durationSec ? `<em class="vpick-dur">${esc(fmtVideoDuration(v.durationSec))}</em>` : ''}
              </span>
              <span class="vpick-meta">
                <b>${esc(fmtVideoTimestamp(v.fileMs))}</b>
                <small>${esc([v.bucket, v.bytes ? `${(v.bytes / 1048576).toFixed(1)} MB` : ''].filter(Boolean).join(' · ') || v.fileName)}</small>
              </span>
            </button>`).join('')}</div>`
          : '<p class="sh-text" style="text-align:center;padding:18px 0">No device videos found.</p>';
      }
      if (footEl) {
        footEl.innerHTML = `${hasMore ? `<button class="btn" type="button" data-vmore ${loadingMore ? 'disabled' : ''}>${loadingMore ? 'Loading…' : 'Show older videos'}</button>` : ''}
          <button class="btn" type="button" data-vsaf>Browse system files…</button>
          <button class="btn" type="button" data-vcancel>Cancel</button>`;
      }
    };

    const renderPreview = (): void => {
      const box = sh.body.querySelector<HTMLElement>('#vpickPreview');
      if (!box) return;
      const entry = entries[selectedIdx];
      if (!entry) {
        releasePreviewVideo();
        box.hidden = true;
        box.innerHTML = '';
        return;
      }
      releasePreviewVideo();
      box.hidden = false;
      const metaLine = [
        entry.bucket,
        entry.bytes ? `${(entry.bytes / 1048576).toFixed(1)} MB` : '',
        entry.durationSec ? fmtVideoDuration(entry.durationSec) : '',
      ].filter(Boolean).join(' · ') || entry.fileName;
      box.innerHTML = `
        <div class="vpick-phead">
          <span><b>${esc(fmtVideoTimestamp(entry.fileMs))}</b><small>${esc(metaLine)}</small></span>
          <button class="vpick-pclose" type="button" data-pclose aria-label="Close preview">✕</button>
        </div>
        <video class="vpick-vid" id="vpickVid" playsinline muted preload="auto"${entry.thumb ? ` poster="${esc(entry.thumb)}"` : ''}${previewUrl ? ` src="${esc(previewUrl)}"` : ''}></video>
        ${previewLoading ? '<div class="hint" style="text-align:center">Loading clip preview…</div>' : previewErr ? `<div class="hint" style="text-align:center">${esc(previewErr)}</div>` : ''}
        <div class="vburst-scrub-row">
          <button class="vburst-play" type="button" data-pplay aria-label="Play or pause preview" ${previewUrl ? '' : 'disabled'}>▶</button>
          <div class="vscrub-rail vburst-rail" id="vpickRail" data-prail>
            <div class="vburst-fill" id="vpickFill" style="width:0%"></div>
            <div class="vscrub-head" id="vpickHead" style="left:0%"></div>
          </div>
          <span class="vpick-ptime" id="vpickTime">0:00 / ${fmtVideoDuration(entry.durationSec || 0)}</span>
        </div>
        <button class="btn primary big" type="button" data-puse>Link This Clip</button>`;

      const vid = box.querySelector<HTMLVideoElement>('#vpickVid');
      if (vid) {
        const genAtRender = previewGen;
        const onSync = () => syncPickScrub();
        vid.addEventListener('loadedmetadata', onSync);
        vid.addEventListener('timeupdate', onSync);
        vid.addEventListener('play', onSync);
        vid.addEventListener('pause', onSync);
        vid.addEventListener('ended', onSync);
        vid.addEventListener('error', () => {
          if (genAtRender === previewGen && !done && entries[selectedIdx] === entry && previewUrl) {
            previewUrl = '';
            previewErr = 'Inline preview unavailable — tap Link This Clip to attach it.';
            renderPreview();
          }
        });
      }
      syncPickScrub();
    };

    const selectPreviewClip = async (idx: number): Promise<void> => {
      const entry = entries[idx];
      if (!entry) return;
      const gen = ++previewGen;
      selectedIdx = idx;
      previewLoading = true;
      previewUrl = '';
      previewErr = '';
      syncCardSel();
      renderPreview();
      sh.body.scrollTo({ top: 0, behavior: 'smooth' });

      const url = await getPlayableNativeVideoUrl(entry.uri, entry.mime);
      if (gen !== previewGen || done || selectedIdx !== idx) return;
      previewLoading = false;
      if (url) {
        previewUrl = url;
        previewErr = '';
      } else {
        previewUrl = '';
        previewErr = 'Inline preview unavailable — tap Link This Clip to attach it.';
      }
      renderPreview();
    };

    const applyPickRailPointer = (clientX: number): void => {
      const rail = sh.body.querySelector<HTMLElement>('#vpickRail');
      const vid = sh.body.querySelector<HTMLVideoElement>('#vpickVid');
      const entry = entries[selectedIdx];
      if (!rail || !entry) return;
      const rect = rail.getBoundingClientRect();
      const pct = clamp((clientX - rect.left) / Math.max(1, rect.width), 0, 1);
      const fill = sh.body.querySelector<HTMLElement>('#vpickFill');
      const head = sh.body.querySelector<HTMLElement>('#vpickHead');
      const timeEl = sh.body.querySelector<HTMLElement>('#vpickTime');
      if (fill) fill.style.width = `${(pct * 100).toFixed(2)}%`;
      if (head) head.style.left = `${(pct * 100).toFixed(2)}%`;
      if (vid && Number.isFinite(vid.duration) && vid.duration > 0) {
        const nextSec = pct * vid.duration;
        vid.currentTime = nextSec;
        if (timeEl) timeEl.textContent = `${fmtVideoDuration(nextSec)} / ${fmtVideoDuration(vid.duration)}`;
      }
    };

    const finish = (meta: VideoMeta | null): void => {
      if (done) return;
      done = true;
      resolved = meta;
      releasePreviewVideo();
      sh.close();
      resolve(resolved);
    };

    renderList();

    sh.body.addEventListener('pointerdown', (e) => {
      const rail = (e.target as HTMLElement).closest<HTMLElement>('[data-prail]');
      if (!rail) return;
      const vid = sh.body.querySelector<HTMLVideoElement>('#vpickVid');
      if (vid && Number.isFinite(vid.duration) && vid.duration > 0) {
        vid.pause();
      }
      e.preventDefault();
      dragPickRail = true;
      rail.setPointerCapture(e.pointerId);
      applyPickRailPointer(e.clientX);
    });
    sh.body.addEventListener('pointermove', (e) => {
      if (!dragPickRail) return;
      applyPickRailPointer(e.clientX);
    });
    const endPickDrag = (): void => {
      dragPickRail = false;
    };
    sh.body.addEventListener('pointerup', endPickDrag);
    sh.body.addEventListener('pointercancel', endPickDrag);

    sh.body.addEventListener('click', async (e) => {
      const el = e.target as HTMLElement;
      const card = el.closest<HTMLElement>('[data-vidx]');
      if (card) {
        const idx = Number(card.dataset.vidx);
        if (idx === selectedIdx && !previewLoading) return;
        void selectPreviewClip(idx);
        return;
      }
      if (el.closest('[data-pclose]')) {
        ++previewGen;
        selectedIdx = -1;
        previewLoading = false;
        previewUrl = '';
        previewErr = '';
        syncCardSel();
        renderPreview();
        return;
      }
      if (el.closest('[data-pplay]') || el.id === 'vpickVid') {
        const vid = sh.body.querySelector<HTMLVideoElement>('#vpickVid');
        if (!vid || !previewUrl) return;
        if (vid.paused || vid.ended) {
          if (vid.ended) vid.currentTime = 0;
          await vid.play().catch(() => {});
        } else {
          vid.pause();
        }
        syncPickScrub();
        return;
      }
      const useBtn = el.closest<HTMLButtonElement>('[data-puse]');
      if (useBtn) {
        const entry = entries[selectedIdx];
        if (!entry) return;
        useBtn.disabled = true;
        useBtn.textContent = 'Linking…';
        releasePreviewVideo();
        const meta = await storeLinkClip(t, {
          fileName: entry.fileName,
          bytes: entry.bytes,
          fileMs: entry.fileMs || undefined,
          mime: entry.mime || 'video/mp4',
          durationSec: entry.durationSec || undefined,
          thumb: entry.thumb,
          uri: entry.uri,
          source: 'dcim',
        });
        finish(meta);
        return;
      }
      if (el.closest('[data-vmore]') && !loadingMore) {
        loadingMore = true;
        renderList();
        const next = await listNativeDeviceVideos(200);
        loadingMore = false;
        if (next?.granted) {
          const curUri = entries[selectedIdx]?.uri;
          entries = sortDeviceVideosNewestFirst(next.videos);
          hasMore = !!next.hasMore;
          selectedIdx = curUri ? entries.findIndex((x) => x.uri === curUri) : -1;
        }
        if (!done) renderList();
        return;
      }
      if (el.closest('[data-vsaf]')) {
        deferResolve = true;
        releasePreviewVideo();
        sh.close();
        const meta = await pickDcimFromSaf(t);
        finish(meta);
        return;
      }
      if (el.closest('[data-vcancel]')) {
        finish(null);
      }
    });
  });
}

/**
 * Pick a video from the phone (newest-first native video gallery on APK, or Video picker on Web)
 * preserving filename & Google Drive DCIM Backup link without copying the file into IndexedDB.
 */
export async function linkDcimVideo(t: VideoTarget): Promise<VideoMeta | null> {
  if (isNative()) {
    return openNativeVideoPickerSheet(t);
  }
  return new Promise((resolve) => {
    const inp = document.createElement('input');
    inp.type = 'file';
    inp.accept = 'video/*';
    inp.onchange = async () => resolve(inp.files?.[0] ? await handlePickedFile(t, inp.files[0], 'pick') : null);
    inp.addEventListener('cancel', () => resolve(null));
    inp.click();
  });
}

/** Legacy alias for callers. */
export const attachVideo = (t: VideoTarget): Promise<VideoMeta | null> => linkDcimVideo(t);

/** Quick 1-tap chooser asking which station camera(s) to arm, highlighting assigned angles and offering Record All when 2+ are assigned. */
export function pickRecordCameraSheet(
  exName: string,
  setLabel: string,
  preferredCams?: string | string[],
  buddyMode = false,
): Promise<{ kind: 'cam'; cameras: string[] } | { kind: 'link' } | { kind: 'cancel' }> {
  const prefNorm = normalizeCamList(preferredCams);
  const prefList = prefNorm.length ? prefNorm : [DEFAULT_FALLBACK_CAM];
  const baseCams = gymCam.cameras.length ? gymCam.cameras : [...DEFAULT_CAM_OPTIONS];
  const cams = [...new Set([...baseCams, ...prefList])];
  return new Promise((resolve) => {
    let out: { kind: 'cam'; cameras: string[] } | { kind: 'link' } | { kind: 'cancel' } = { kind: 'cancel' };
    const sh = openSheet(
      `<h3 class="sh-title">${esc(exName)} · ${esc(setLabel)}</h3>
       <div class="fl">${buddyMode ? 'WHICH CAMERA(S) TO RECORD? · 👥 BUDDY MODE' : 'WHICH CAMERA(S) TO RECORD?'}</div>
       ${prefList.length > 1
         ? `<button class="btn primary big" type="button" data-rcamall style="margin-bottom:8px">Record All Assigned (${esc(prefList.map(shortCamLabel).join(' + '))})</button>`
         : ''}
       <div class="vcam-pick${cams.length > 2 ? ' many' : ''}">
         ${cams.map((c) => {
           const assigned = prefList.includes(c);
           const isPrimary = prefList[0] === c;
           const role = isPrimary ? '★ Primary' : 'Assigned';
           const sub = assigned
             ? (buddyMode ? `${role} · Buddy lock · stops on ✓` : `${role} · stops on ✓`)
             : 'Record this angle · stops on ✓';
           return `
           <button class="vcam-btn${assigned ? ' sel' : ''}" type="button" data-rcam="${esc(c)}">
             <b>${esc(shortCamLabel(c))}</b>
             <small>${sub}</small>
           </button>`;
         }).join('')}
       </div>
       <button class="btn big" type="button" data-rlink>Link Existing Tape / Phone Video…</button>
       <button class="btn big" type="button" data-rcancel>Cancel</button>`,
      { onClose: () => resolve(out) },
    );
    sh.body.addEventListener('click', (e) => {
      const el = e.target as HTMLElement;
      if (el.closest('[data-rcamall]')) {
        out = { kind: 'cam', cameras: [...prefList] };
        sh.close();
        return;
      }
      const camBtn = el.closest<HTMLElement>('[data-rcam]');
      if (camBtn) {
        const picked = camBtn.dataset.rcam?.trim() || DEFAULT_FALLBACK_CAM;
        out = { kind: 'cam', cameras: [picked] };
        sh.close();
        return;
      }
      if (el.closest('[data-rlink]')) {
        out = { kind: 'link' };
        sh.close();
        return;
      }
      if (el.closest('[data-rcancel]')) {
        sh.close();
      }
    });
  });
}

/**
 * Per-row video sheet: explicit Rack/Smith Gym-Cam linking (30s+ bursts + live tape scrubber),
 * linked clips, Record Video & Select Video.
 */
export async function openSetVideoSheet(
  t: VideoTarget,
  setLabel: string,
  _opts: { fromCoachView?: boolean } = {},
): Promise<void> {
  const ex = lifts.exOrStub(t.se.exId);
  const shortExTitle = shortExerciseName(ex.name);
  const native = isNative();
  const mobile = isMobileWeb();
  const tapeAgeOk = isTapeWithinRetention(t.session.endMs ?? t.session.startMs, gymCam.retentionDays);
  let camAvail = gymCam.online && tapeAgeOk;
  const sid = t.session.camSessionId ?? t.session.id;
  const setIdx = Math.max(0, t.se.sets.findIndex((x) => x.id === t.set.id));
  const initialBracket = computeSetBracketContext(
    t.session,
    t.se,
    setIdx,
    (id) => lifts.exOrStub(id).name,
    gymCam.clockOffsetMs,
    lifts.videos,
  );
  const checkedMs = initialBracket.checkedMs;

  let resolveClosed: () => void = () => {};
  const closed = new Promise<void>((res) => { resolveClosed = res; });

  const linkedRows = (): string => {
    const items = (t.set.vids ?? []).map((id) => lifts.videos.get(id)).filter((v): v is VideoMeta => !!v);
    if (!items.length) return '';
    return `<div class="fl">LINKED ON THIS SET</div>
      ${items.map((v) => `<div class="vlink-row">
        <button class="vlink-main" type="button" data-play="${v.id}">
          <span class="vlink-th" style="${v.thumb ? `background-image:url(${v.thumb})` : ''}"><i>▶</i></span>
          <span class="vlink-meta"><b>${esc(v.fileName || v.camera || 'Recorded clip')}</b><small>${v.camera ? `${esc(v.camera)} · ` : ''}${v.durationSec ? `${v.durationSec}s · ` : ''}${v.bytes ? `${(v.bytes / 1048576).toFixed(1)} MB · ` : ''}Tap for slow-mo</small></span>
        </button>
        <button class="vlink-rm" type="button" data-unlink="${v.id}" aria-label="Unlink video">✕</button>
      </div>`).join('')}`;
  };

  const assignedCams = (): string[] => {
    const base = gymCam.cameras.length ? gymCam.cameras : [...DEFAULT_CAM_OPTIONS];
    return camsForExercise(ex, lifts.row(t.se.exId), t.se, base);
  };

  const camList = (): string[] => {
    const base = gymCam.cameras.length ? gymCam.cameras : [...DEFAULT_CAM_OPTIONS];
    return orderSheetCameras(assignedCams(), base);
  };

  const gymArmHtml = () => {
    if (!camAvail || t.session.status !== 'active' || t.set.done) return '';
    const assigned = camsForExercise(ex, lifts.row(t.se.exId), t.se, gymCam.cameras);
    const multi = assigned.length > 1
      ? `<button class="aitem on" type="button" data-varmall><b>Record All Assigned (${esc(assigned.map(shortCamLabel).join(' + '))})</b><small>Arms all assigned stations and auto-stops on ✓</small></button>`
      : '';
    return multi + camList().map((c) => {
      const isAssigned = assigned.includes(c);
      const isPrimary = assigned[0] === c;
      const badge = isPrimary ? ' ★ Primary' : isAssigned ? ' · Assigned' : '';
      return `<button class="aitem${isAssigned ? ' on' : ''}" type="button" data-varmcam="${esc(c)}"><b>Record on ${esc(shortCamLabel(c))}${badge}</b><small>Arms this set and auto-stops when you tap ✓</small></button>`;
    }).join('');
  };

  const actionsHtml = () => native
    ? `<div class="alist">
         ${gymArmHtml()}
         <button class="aitem" type="button" data-vact="cam"><b>Record Video</b><small>Phone camera</small></button>
         <button class="aitem" type="button" data-vact="pick"><b>Select Video</b><small>Newest phone videos</small></button>
       </div>`
    : mobile
      ? `<div class="alist">
           ${gymArmHtml()}
           <label class="aitem" data-vact="cam"><input type="file" accept="video/*" capture="environment" data-vinp="cam" hidden><b>Record Video</b></label>
           <label class="aitem" data-vact="pick"><input type="file" accept="video/*" data-vinp="pick" hidden><b>Select Video</b></label>
         </div>`
      : `<div class="alist">
           ${gymArmHtml()}
           <button class="aitem" type="button" data-vact="cam"><b>Record Video</b></button>
           <label class="aitem" data-vact="pick"><input type="file" accept="video/*" data-vinp="pick" hidden><b>Select Video</b></label>
         </div>`;

  let selectedCam: string | null = null;
  let loadingCam = false;
  let scanningLifts = false;
  let identifyingLifts = false;
  let showAfterCheck = false;
  let hiddenAfterCount = 0;
  let autoIdGen = -1;
  let capToastShown = false;
  let loadGen = 0;
  let timelineErr: string | null = null;
  let probingOffline = !camAvail && tapeAgeOk && getSettings().gymCamEnabled;

  let timeline: GymCamTimeline | null = null;
  let smartSetsList: SmartSetCandidateLike[] = [];
  let bracket: SetBracketContext = initialBracket;
  let candidates: TimelineCandidate[] = [];
  let selectedCandIdx = -1;
  let selectionEdited = false;
  let sheetStep: 'browse' | 'trim' = 'browse';
  let prevBrowseZoom: 'bracket' | 'clip' | '5' | '15' | 'all' = 'bracket';
  let lastLiveFrameReqAt = 0;

  let minMs = 0;
  let maxMs = 0;
  let winCenterMs = 0;
  let cursorMs = 0;
  let inMs = 0;
  let outMs = 0;
  let zoomMode: 'bracket' | 'clip' | '5' | '15' | 'all' = 'bracket';
  let customWin: { winStart: number; winEnd: number } | null = null;
  let dragMode: 'scrub' | 'in' | 'out' | null = null;
  let liveFrameTimer: ReturnType<typeof setTimeout> | null = null;

  let packFrames: GymCamTapeFrame[] = [];
  let packKey = '';
  let packLoading = false;
  let packAbort: AbortController | null = null;
  let lastPackIdx = -1;
  let activeFrameUrl = '';
  let immediateFrameUrl = '';
  let immediateFrameTsMs = 0;
  let immediateFrameAbort: AbortController | null = null;

  let stagePlaying = false;
  let playGen = 0;
  let playStreamId = '';
  let stageHasEmbeddedAudio = false;
  let playSpeed = 1;
  let previewAudioOn = false;
  let saveWithSound = true;
  let saveAllAngles = true;
  let scrubListenOn = false;
  let previewAudioEl: HTMLAudioElement | null = null;
  let previewAudioKey = '';
  let previewAudioStartMs = 0;
  let previewAudioAbort: AbortController | null = null;
  const previewAudioBlobs = new Map<string, string>();
  let stageBlobAbort: AbortController | null = null;
  const stageBlobCache = new Map<string, string>();

  const stopPreviewAudio = (resetSrc = false): void => {
    scrubListenOn = false;
    previewAudioAbort?.abort();
    previewAudioAbort = null;
    if (previewAudioEl) {
      try {
        previewAudioEl.pause();
      } catch {
        // ignore pause errors
      }
      if (resetSrc) {
        previewAudioEl.removeAttribute('src');
        previewAudioEl.load();
        previewAudioKey = '';
        previewAudioStartMs = 0;
      }
    }
    if (resetSrc) {
      for (const blobUrl of previewAudioBlobs.values()) URL.revokeObjectURL(blobUrl);
      previewAudioBlobs.clear();
    }
    const lbtn = sh?.body.querySelector<HTMLButtonElement>('[data-slisten]');
    if (lbtn) lbtn.textContent = '▶ Listen';
  };

  const playPreviewAudioRange = (startMs: number, endMs: number, atMs = startMs, autoplay = true): void => {
    if (!previewAudioOn || !gymCam.online || endMs <= startMs) return;
    if (!previewAudioEl) {
      previewAudioEl = document.createElement('audio');
      previewAudioEl.preload = 'auto';
      previewAudioEl.addEventListener('ended', () => {
        scrubListenOn = false;
        const lbtn = sh?.body.querySelector<HTMLButtonElement>('[data-slisten]');
        if (lbtn) lbtn.textContent = '▶ Listen';
      });
    }
    const key = `${Math.round(startMs)}|${Math.round(endMs)}`;
    const url = gymCam.roomAudioUrl(startMs, endMs);
    const maxSec = Math.max(0, (endMs - startMs) / 1000 - 0.05);
    const applyTime = () => {
      if (!previewAudioEl || !previewAudioOn) return;
      previewAudioEl.playbackRate = playSpeed;
      if (stagePlaying && !stageHasEmbeddedAudio) {
        const vid = sh?.body.querySelector<HTMLVideoElement>('#vtlVid');
        if (!vid || vid.readyState < 3 || vid.paused) {
          if (!previewAudioEl.paused) previewAudioEl.pause();
          return;
        }
        const startOffset = Math.max(0, (inMs - previewAudioStartMs) / 1000);
        const liveTarget = clamp(startOffset + (vid.currentTime || 0), 0, maxSec);
        try {
          if (Math.abs((previewAudioEl.currentTime || 0) - liveTarget) > 0.12) {
            previewAudioEl.currentTime = liveTarget;
          }
        } catch {
          // ignore seek before metadata
        }
        if (autoplay) void previewAudioEl.play().catch(() => {});
        return;
      }
      const offsetSec = clamp((atMs - startMs) / 1000, 0, maxSec);
      try {
        if (Math.abs((previewAudioEl.currentTime || 0) - offsetSec) > 0.25) {
          previewAudioEl.currentTime = offsetSec;
        }
      } catch {
        // ignore seek before metadata
      }
      if (autoplay) void previewAudioEl.play().catch(() => {});
    };

    const cachedBlob = previewAudioBlobs.get(key);
    if (cachedBlob) {
      previewAudioStartMs = startMs;
      if (previewAudioKey !== key || previewAudioEl.getAttribute('src') !== cachedBlob) {
        previewAudioKey = key;
        previewAudioEl.src = cachedBlob;
        previewAudioEl.load();
      }
      if (previewAudioEl.readyState >= 1) applyTime();
      else previewAudioEl.addEventListener('loadedmetadata', applyTime, { once: true });
      return;
    }

    previewAudioAbort?.abort();
    const ctrl = new AbortController();
    previewAudioAbort = ctrl;
    const timer = setTimeout(() => ctrl.abort(), 15_000);
    void (async () => {
      try {
        const res = await fetch(url, { signal: ctrl.signal, cache: 'no-store' });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const blob = await res.blob();
        if (!blob.size || ctrl.signal.aborted || !previewAudioOn || !previewAudioEl) return;
        const blobUrl = URL.createObjectURL(blob);
        while (previewAudioBlobs.size >= 6) {
          const oldest = previewAudioBlobs.keys().next().value;
          if (oldest === undefined) break;
          const oldUrl = previewAudioBlobs.get(oldest);
          if (oldUrl) URL.revokeObjectURL(oldUrl);
          previewAudioBlobs.delete(oldest);
        }
        previewAudioBlobs.set(key, blobUrl);
        previewAudioKey = key;
        previewAudioStartMs = startMs;
        previewAudioEl.src = blobUrl;
        previewAudioEl.load();
        if (previewAudioEl.readyState >= 1) applyTime();
        else previewAudioEl.addEventListener('loadedmetadata', applyTime, { once: true });
      } catch (err) {
        if ((err as { name?: string } | null)?.name !== 'AbortError' && previewAudioOn) {
          toast('Could not load room audio preview');
        }
      } finally {
        clearTimeout(timer);
        if (previewAudioAbort === ctrl) previewAudioAbort = null;
      }
    })();
  };

  const syncStagePreviewAudio = (vid: HTMLVideoElement, forceSeek = false): void => {
    if (!previewAudioOn || stageHasEmbeddedAudio || !stagePlaying) return;
    if (vid.readyState < 3 || vid.paused) {
      if (previewAudioEl && !previewAudioEl.paused) {
        try { previewAudioEl.pause(); } catch { /* ignore */ }
      }
      return;
    }
    const key = `${Math.round(inMs)}|${Math.round(outMs)}`;
    if (!previewAudioEl || previewAudioKey !== key || !previewAudioBlobs.has(key)) {
      playPreviewAudioRange(inMs, outMs, inMs + Math.round((vid.currentTime || 0) * 1000), true);
      return;
    }
    if (previewAudioEl.readyState < 1) return;
    const startOffset = Math.max(0, (inMs - previewAudioStartMs) / 1000);
    const maxSec = Math.max(0, (outMs - inMs) / 1000 - 0.05);
    const targetSec = clamp(startOffset + (vid.currentTime || 0), 0, maxSec);
    previewAudioEl.playbackRate = playSpeed;
    if (forceSeek || Math.abs((previewAudioEl.currentTime || 0) - targetSec) > 0.12) {
      try {
        previewAudioEl.currentTime = targetSec;
      } catch {
        // ignore seek before ready
      }
    }
    if (previewAudioEl.paused) {
      void previewAudioEl.play().catch(() => {});
    }
  };

  const clearImmediateFrame = (): void => {
    immediateFrameAbort?.abort();
    immediateFrameAbort = null;
    if (immediateFrameUrl) {
      URL.revokeObjectURL(immediateFrameUrl);
      immediateFrameUrl = '';
    }
    immediateFrameTsMs = 0;
  };

  const clearPack = (): void => {
    packAbort?.abort();
    packAbort = null;
    packLoading = false;
    packKey = '';
    lastPackIdx = -1;
    activeFrameUrl = '';
    clearImmediateFrame();
    for (const f of packFrames) URL.revokeObjectURL(f.url);
    packFrames = [];
  };

  let sh: ReturnType<typeof openSheet>;

  const stopStagePlay = (notifyServer = true): void => {
    playGen++;
    stageBlobAbort?.abort();
    stageBlobAbort = null;
    const oldSid = playStreamId;
    playStreamId = '';
    stagePlaying = false;
    stageHasEmbeddedAudio = false;
    stopPreviewAudio(false);
    const v = sh?.body.querySelector<HTMLVideoElement>('#vtlVid');
    if (v) {
      v.onplaying = null;
      v.onseeked = null;
      v.onwaiting = null;
      v.onpause = null;
      v.ontimeupdate = null;
      v.onended = null;
      v.onerror = null;
      v.loop = false;
      try {
        v.pause();
        v.removeAttribute('src');
        v.load();
      } catch {
        // ignore video cleanup
      }
      v.hidden = true;
    }
    const playBtn = sh?.body.querySelector<HTMLButtonElement>('[data-splay]');
    if (playBtn) {
      playBtn.classList.remove('on');
      playBtn.textContent = '▶ Play';
    }
    if (notifyServer && oldSid) {
      void gymCam.stopTapeStream(oldSid);
    }
  };

  const cleanupResources = (): void => {
    if (liveFrameTimer) { clearTimeout(liveFrameTimer); liveFrameTimer = null; }
    clearPack();
    stopStagePlay(true);
    stopPreviewAudio(true);
    for (const blobUrl of stageBlobCache.values()) URL.revokeObjectURL(blobUrl);
    stageBlobCache.clear();
    previewAudioEl = null;
  };

  let renderGymCamFn: () => void = () => {};
  let zoomToClipFn: (mode: 'in_set' | 'both_set') => void = () => {};

  const handleBackStep = (): boolean => {
    if (sheetStep === 'trim') {
      stopStagePlay(true);
      sheetStep = 'browse';
      zoomMode = prevBrowseZoom === 'clip' ? 'bracket' : prevBrowseZoom;
      customWin = null;
      lastPackIdx = -1;
      renderGymCamFn();
      return true;
    }
    return false;
  };

  sh = openSheet(
    `<div class="vtl-hdr">
       <button class="vtl-back" type="button" data-vback aria-label="Back">← Back</button>
       <h3 class="sh-title">${esc(shortExTitle)} · ${esc(setLabel)}</h3>
     </div>
     <div id="vlinked">${linkedRows()}</div>
     <div id="vgymcam"></div>
     <div id="vactions">${actionsHtml()}</div>
     <button class="btn big" type="button" data-vok>Done</button>`,
    {
      full: camAvail,
      onBack: handleBackStep,
      onClose: () => {
        cleanupResources();
        resolveClosed();
      },
    },
  );

  const redrawLinked = (): void => { sh.body.querySelector('#vlinked')!.innerHTML = linkedRows(); };
  const redrawActions = (): void => { sh.body.querySelector('#vactions')!.innerHTML = actionsHtml(); };

  const sessionLinkedRefs = (): Set<string> => {
    const out = new Set<string>();
    for (const itemEx of t.session.exs) {
      for (const st of itemEx.sets) {
        if (st.id === t.set.id || !st.vids?.length) continue;
        for (const vidId of st.vids) {
          const vm = lifts.videos.get(vidId);
          if (!vm) continue;
          if (vm.lanUrl) out.add(vm.lanUrl);
          if (vm.fileName) {
            out.add(vm.fileName);
            out.add(vm.fileName.toLowerCase());
          }
        }
      }
    }
    return out;
  };

  const activeOrphanClip = (): GymCamSavedClip | null => {
    if (selectionEdited || selectedCandIdx < 0) return null;
    const c = candidates[selectedCandIdx];
    return c?.kind === 'saved_orphan' && c.savedClip ? c.savedClip : null;
  };

  const currentWindow = (): { winStart: number; winEnd: number } => {
    if (zoomMode === 'bracket' && minMs && maxMs) {
      return {
        winStart: clamp(bracket.bracketStartMs, minMs, Math.max(minMs, maxMs - 3_000)),
        winEnd: clamp(bracket.bracketEndMs, Math.min(maxMs, minMs + 3_000), maxMs),
      };
    }
    if (zoomMode === 'clip' && customWin) return customWin;
    return computeScrubWindow(minMs, maxMs, winCenterMs || cursorMs, zoomMode === 'all' ? null : Number(zoomMode));
  };

  const zoomToClip = (mode: 'in_set' | 'both_set'): void => {
    if (!minMs || !maxMs) return;
    customWin = computeClipZoomWindow(minMs, maxMs, inMs, outMs, mode);
    zoomMode = 'clip';
    winCenterMs = Math.round((customWin.winStart + customWin.winEnd) / 2);
    lastPackIdx = -1;
  };
  zoomToClipFn = zoomToClip;

  const startStagePlay = async (forceTape = false): Promise<void> => {
    const cam = selectedCam;
    if (!cam || !minMs || !maxMs || outMs <= inMs) return;
    const vid = sh.body.querySelector<HTMLVideoElement>('#vtlVid');
    const img = sh.body.querySelector<HTMLImageElement>('#vscrubImg');
    const spin = sh.body.querySelector<HTMLElement>('#vscrubSpin');
    const playBtn = sh.body.querySelector<HTMLButtonElement>('[data-splay]');
    if (!vid) return;

    const gen = ++playGen;
    const oldSid = playStreamId;
    playStreamId = '';
    if (oldSid) void gymCam.stopTapeStream(oldSid);

    const srcSpec = resolveStagePlaySource({
      selectedCam: cam,
      orphan: activeOrphanClip(),
      selectionEdited,
      forceTape,
    });
    stagePlaying = true;
    stageHasEmbeddedAudio = srcSpec.kind === 'saved' && srcSpec.hasAudio;

    if (playBtn) {
      playBtn.classList.add('on');
      playBtn.textContent = '⏸ Scrub';
    }
    if (spin) {
      spin.hidden = false;
      spin.textContent = srcSpec.kind === 'saved' ? 'Loading clip…' : 'Streaming selection…';
    }
    if (img) img.hidden = true;
    vid.hidden = false;

    const selectionSec = Math.max(1, (outMs - inMs) / 1000);
    const totalSec = Math.max(3, Math.round(selectionSec));
    const isShortRetro = srcSpec.kind === 'tape' && selectionSec <= SHORT_RETRO_LOOP_MAX_SEC;
    const tapeCacheKey = isShortRetro ? `${sid}|${cam}|${Math.round(inMs)}|${Math.round(outMs)}` : '';
    let isLocalBlob = false;
    let newSid = '';
    let rawUrl = '';
    let playUrl = '';
    if (srcSpec.kind === 'saved') {
      rawUrl = gymCam.resolveLanUrl(srcSpec.lanUrl);
    } else if (tapeCacheKey && stageBlobCache.has(tapeCacheKey)) {
      playUrl = stageBlobCache.get(tapeCacheKey)!;
      isLocalBlob = true;
    } else {
      newSid = `vtl_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`;
      playStreamId = newSid;
      rawUrl = gymCam.tapeStreamUrl(sid, cam, inMs, {
        maxSec: Math.max(15, Math.min(300, totalSec + 4)),
        streamId: newSid,
        audio: false,
      });
    }
    if (!playUrl) {
      if (!rawUrl) {
        stopStagePlay(true);
        paintScrubFrameLocal();
        toast('Preview URL unavailable');
        return;
      }
      const proxied = isNative() ? await getPlayableNativeVideoUrl(rawUrl, 'video/mp4') : null;
      if (gen !== playGen || !stagePlaying || !sh.el.isConnected) {
        if (newSid) void gymCam.stopTapeStream(newSid);
        return;
      }
      playUrl = proxied || rawUrl;
    }

    const canSeekLocalLoop = (): boolean => {
      if (srcSpec.kind === 'saved' || isLocalBlob) return true;
      try {
        if (vid.buffered.length > 0 && vid.buffered.start(0) <= 0.25
          && vid.seekable.length > 0 && vid.seekable.start(0) <= 0.25) {
          return true;
        }
      } catch {
        // ignore TimeRanges error
      }
      return false;
    };

    const promoteShortTapeToBlobLoop = async (): Promise<boolean> => {
      if (!isShortRetro || !tapeCacheKey || typeof fetch === 'undefined') return false;
      const existing = stageBlobCache.get(tapeCacheKey);
      if (existing) {
        isLocalBlob = true;
        vid.loop = true;
        vid.src = existing;
        vid.load();
        void vid.play().catch(() => {});
        return true;
      }
      stageBlobAbort?.abort();
      const ctrl = new AbortController();
      stageBlobAbort = ctrl;
      const fetchSid = `vtlb_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`;
      const fetchRaw = gymCam.tapeStreamUrl(sid, cam, inMs, {
        maxSec: Math.max(15, Math.min(60, Math.ceil(selectionSec) + 2)),
        streamId: fetchSid,
        audio: false,
      });
      const fetchUrl = (isNative() ? await getPlayableNativeVideoUrl(fetchRaw, 'video/mp4') : null) || fetchRaw;
      try {
        const res = await fetch(fetchUrl, { signal: ctrl.signal, cache: 'no-store' });
        if (!res.ok) return false;
        const blob = await res.blob();
        if (!blob.size || ctrl.signal.aborted || gen !== playGen || !stagePlaying || !sh.el.isConnected) return false;
        const blobUrl = URL.createObjectURL(blob);
        while (stageBlobCache.size >= 3) {
          const oldest = stageBlobCache.keys().next().value;
          if (oldest === undefined) break;
          const oldUrl = stageBlobCache.get(oldest);
          if (oldUrl) URL.revokeObjectURL(oldUrl);
          stageBlobCache.delete(oldest);
        }
        stageBlobCache.set(tapeCacheKey, blobUrl);
        isLocalBlob = true;
        if (playStreamId) {
          const sOld = playStreamId;
          playStreamId = '';
          void gymCam.stopTapeStream(sOld);
        }
        vid.loop = true;
        vid.src = blobUrl;
        vid.load();
        void vid.play().catch(() => {});
        return true;
      } catch {
        return false;
      } finally {
        if (stageBlobAbort === ctrl) stageBlobAbort = null;
      }
    };

    let restarting = false;
    let lastLocalWrapMs = 0;
    const loopRetroSelection = (): void => {
      if (canSeekLocalLoop()) {
        const now = performance.now();
        if (now - lastLocalWrapMs < 350) return;
        lastLocalWrapMs = now;
        vid.currentTime = 0;
        if (vid.paused) void vid.play().catch(() => {});
        syncStagePreviewAudio(vid, true);
        return;
      }
      if (restarting) return;
      restarting = true;
      if (isShortRetro) {
        void promoteShortTapeToBlobLoop().then((ok) => {
          restarting = false;
          if (!ok && gen === playGen && stagePlaying) void startStagePlay(forceTape);
        });
      } else {
        void startStagePlay(forceTape);
      }
    };

    vid.loop = srcSpec.kind === 'saved' || isShortRetro;
    vid.onplaying = () => {
      if (gen !== playGen || !stagePlaying) return;
      if (spin) spin.hidden = true;
      vid.playbackRate = playSpeed;
      if (previewAudioEl) previewAudioEl.playbackRate = playSpeed;
      syncStagePreviewAudio(vid, true);
    };
    vid.onseeked = () => {
      if (gen !== playGen || !stagePlaying) return;
      syncStagePreviewAudio(vid, true);
    };
    vid.onwaiting = () => {
      if (gen !== playGen || !stagePlaying) return;
      if (!stageHasEmbeddedAudio && previewAudioEl && !previewAudioEl.paused) {
        try { previewAudioEl.pause(); } catch { /* ignore */ }
      }
    };
    vid.onpause = () => {
      if (!stageHasEmbeddedAudio && previewAudioEl && !previewAudioEl.paused) {
        try { previewAudioEl.pause(); } catch { /* ignore */ }
      }
    };
    vid.ontimeupdate = () => {
      if (gen !== playGen || !stagePlaying) return;
      const cur = clamp(inMs + Math.round((vid.currentTime || 0) * 1000), inMs, outMs);
      cursorMs = cur;
      paintSelectionDomOnly();
      if (!stageHasEmbeddedAudio && previewAudioOn && vid.readyState >= 3 && !vid.paused) {
        syncStagePreviewAudio(vid, false);
      }
      if (!vid.seeking && cur >= outMs - 180) {
        loopRetroSelection();
      }
    };
    vid.onended = () => {
      if (gen !== playGen || !stagePlaying) return;
      loopRetroSelection();
    };
    vid.onerror = () => {
      if (gen !== playGen || !stagePlaying) return;
      if (srcSpec.kind === 'saved' && !forceTape) {
        void startStagePlay(true);
        return;
      }
      stopStagePlay(true);
      paintScrubFrameLocal();
      toast('Could not play clip preview from Gym Cam');
    };

    if (stageHasEmbeddedAudio) {
      vid.muted = !previewAudioOn;
      stopPreviewAudio(false);
    } else {
      vid.muted = true;
      // Prefetch room audio without playing early; vid.onplaying starts it once vid.readyState >= 3.
      if (previewAudioOn) playPreviewAudioRange(inMs, outMs, inMs, false);
    }
    vid.playbackRate = playSpeed;
    vid.src = playUrl;
    vid.load();
    void vid.play().catch((err) => {
      if (gen !== playGen || !stagePlaying) return;
      if (!vid.muted && (err as { name?: string } | null)?.name === 'NotAllowedError') {
        vid.muted = true;
        void vid.play().catch(() => {});
      }
    });
  };

  const requestImmediateScrubFrame = (camReq: string, targetMs: number): void => {
    lastLiveFrameReqAt = Date.now();
    immediateFrameAbort?.abort();
    const ctrl = new AbortController();
    immediateFrameAbort = ctrl;
    void gymCam.fetchTapeFrameBlobUrl(sid, camReq, targetMs, ctrl.signal, 360).then((url) => {
      if (!url) return;
      if (ctrl.signal.aborted || !sh.el.isConnected || camReq !== selectedCam) {
        URL.revokeObjectURL(url);
        return;
      }
      if (immediateFrameUrl) URL.revokeObjectURL(immediateFrameUrl);
      immediateFrameUrl = url;
      immediateFrameTsMs = targetMs;
      if (!stagePlaying) paintScrubFrameLocal();
    });
  };

  const scheduleLiveScrubFrame = (immediate = false): void => {
    if (!selectedCam || !minMs || !maxMs || stagePlaying) return;
    const camReq = selectedCam;
    const target = cursorMs;
    if (liveFrameTimer) { clearTimeout(liveFrameTimer); liveFrameTimer = null; }
    if (immediate) {
      requestImmediateScrubFrame(camReq, target);
      return;
    }
    const elapsed = Date.now() - lastLiveFrameReqAt;
    if (elapsed >= 140) {
      requestImmediateScrubFrame(camReq, target);
    } else {
      liveFrameTimer = setTimeout(() => {
        liveFrameTimer = null;
        if (sh.el.isConnected && selectedCam === camReq && !stagePlaying) {
          requestImmediateScrubFrame(camReq, cursorMs);
        }
      }, Math.max(20, 140 - elapsed));
    }
  };

  const paintRailFilmstrip = (): void => {
    const strip = sh.body.querySelector<HTMLElement>('#vtlStrip');
    if (!strip || !packFrames.length) return;
    const { winStart, winEnd } = currentWindow();
    const inWin = packFrames.filter((f) => f.tsMs >= winStart - 5_000 && f.tsMs <= winEnd + 5_000);
    const pool = inWin.length >= 4 ? inWin : packFrames;
    const count = Math.min(8, pool.length);
    if (!count) return;
    const picked: GymCamTapeFrame[] = [];
    for (let i = 0; i < count; i++) {
      const idx = count === 1 ? 0 : Math.round((i / (count - 1)) * (pool.length - 1));
      picked.push(pool[idx]);
    }
    strip.innerHTML = picked.map((f) => `<img src="${f.url}" alt="" loading="eager">`).join('');
  };

  const paintScrubFrameLocal = (): void => {
    if (stagePlaying) return;
    const img = sh.body.querySelector<HTMLImageElement>('#vscrubImg');
    const spin = sh.body.querySelector<HTMLElement>('#vscrubSpin');
    const idx = findNearestFrameIndex(packFrames, cursorMs);
    const packDist = idx >= 0 ? Math.abs(packFrames[idx].tsMs - cursorMs) : Infinity;
    const immDist = immediateFrameUrl ? Math.abs(immediateFrameTsMs - cursorMs) : Infinity;
    if (immediateFrameUrl && immDist < packDist) {
      activeFrameUrl = immediateFrameUrl;
      if (img && (img.getAttribute('src') !== immediateFrameUrl || img.hidden)) {
        lastPackIdx = -1;
        img.src = immediateFrameUrl;
        img.hidden = false;
      }
      if (spin) spin.hidden = true;
      return;
    }
    if (idx >= 0 && (!packLoading || packDist <= immDist)) {
      const url = packFrames[idx].url;
      activeFrameUrl = url;
      if (img && (lastPackIdx !== idx || img.getAttribute('src') !== url || img.hidden)) {
        lastPackIdx = idx;
        img.src = url;
        img.hidden = false;
      }
      if (spin) spin.hidden = true;
      return;
    }
    if (immediateFrameUrl) {
      activeFrameUrl = immediateFrameUrl;
      if (img && (img.getAttribute('src') !== immediateFrameUrl || img.hidden)) {
        lastPackIdx = -1;
        img.src = immediateFrameUrl;
        img.hidden = false;
      }
      if (spin) spin.hidden = true;
      return;
    }
    if (img && !activeFrameUrl) img.hidden = true;
    if (spin) {
      spin.hidden = false;
      spin.textContent = packLoading ? 'Loading filmstrip frames…' : 'Scrubbing tape';
    }
  };

  const ensurePackForCurrentWindow = (): void => {
    if (!selectedCam || !minMs || !maxMs) return;
    const { winStart, winEnd } = currentWindow();
    const packCount = zoomMode === 'all' ? 42 : 64;
    const key = `${selectedCam}|${winStart}|${winEnd}|${packCount}`;
    if (packKey === key && (packFrames.length || packLoading)) {
      paintScrubFrameLocal();
      if (packFrames.length) paintRailFilmstrip();
      return;
    }
    packAbort?.abort();
    const ctrl = new AbortController();
    packAbort = ctrl;
    packKey = key;
    packLoading = true;
    const camReq = selectedCam;
    const curIdx = findNearestFrameIndex(packFrames, cursorMs);
    const nearestGap = curIdx >= 0 ? Math.abs(packFrames[curIdx].tsMs - cursorMs) : Infinity;
    if (!packFrames.length || nearestGap > 4_000) {
      requestImmediateScrubFrame(camReq, cursorMs);
    }
    paintScrubFrameLocal();
    void gymCam.fetchTapePack(sid, camReq, winStart, winEnd, packCount, ctrl.signal).then((frames) => {
      if (ctrl.signal.aborted || !sh.el.isConnected || camReq !== selectedCam || packKey !== key) {
        for (const f of frames) URL.revokeObjectURL(f.url);
        return;
      }
      for (const oldF of packFrames) URL.revokeObjectURL(oldF.url);
      packFrames = frames;
      packLoading = false;
      lastPackIdx = -1;
      paintScrubFrameLocal();
      paintRailFilmstrip();
    });
  };

  const targetSaveCameras = (): string[] => {
    const assigned = assignedCams();
    if (selectedCam && assigned.length > 1 && assigned.includes(selectedCam) && saveAllAngles) {
      return [selectedCam, ...assigned.filter((c) => c !== selectedCam)];
    }
    return selectedCam ? [selectedCam] : [];
  };

  const paintSelectionDomOnly = (): void => {
    const timePill = sh.body.querySelector<HTMLElement>('#vscrubTime');
    if (timePill) {
      const rel = t.set.at != null ? ` · ${fmtRelativeToCheck(cursorMs, checkedMs)}` : '';
      timePill.textContent = `${fmtEpochClock(cursorMs)}${rel}`;
    }
    const { winStart, winEnd } = currentWindow();
    const span = Math.max(1, winEnd - winStart);
    const head = sh.body.querySelector<HTMLElement>('#vscrubHead');
    if (head) {
      const pct = clamp(((cursorMs - winStart) / span) * 100, 0, 100);
      head.style.left = `${pct.toFixed(2)}%`;
    }
    const selBox = sh.body.querySelector<HTMLElement>('#vtlSel');
    if (selBox) {
      const inPct = clamp(((inMs - winStart) / span) * 100, 0, 100);
      const outPct = clamp(((outMs - winStart) / span) * 100, 0, 100);
      selBox.style.left = `${Math.min(inPct, outPct).toFixed(2)}%`;
      selBox.style.width = `${Math.max(1.5, Math.abs(outPct - inPct)).toFixed(2)}%`;
    }
    const inEl = sh.body.querySelector<HTMLElement>('#vtlInTime');
    if (inEl) inEl.textContent = fmtEpochClock(inMs);
    const outEl = sh.body.querySelector<HTMLElement>('#vtlOutTime');
    if (outEl) outEl.textContent = fmtEpochClock(outMs);
    const clipSec = Math.max(1, Math.round((outMs - inMs) / 1000));
    const sumEl = sh.body.querySelector<HTMLElement>('#vtlSum');
    if (sumEl) {
      sumEl.innerHTML = `Clip: <b>${clipSec}s</b> · <span>${fmtEpochClock(inMs)} → ${fmtEpochClock(outMs)}</span>`;
    }
    const setInBtn = sh.body.querySelector<HTMLElement>('[data-smark="in"] small');
    if (setInBtn) setInBtn.textContent = fmtEpochClock(inMs);
    const setOutBtn = sh.body.querySelector<HTMLElement>('[data-smark="out"] small');
    if (setOutBtn) setOutBtn.textContent = fmtEpochClock(outMs);
    const orphan = activeOrphanClip();
    const selCand = !selectionEdited && selectedCandIdx >= 0 ? candidates[selectedCandIdx] : null;
    const nAngles = targetSaveCameras().length;
    const angleTag = nAngles > 1 ? ` · ${nAngles} Angles` : '';
    const saveBtn = sh.body.querySelector<HTMLButtonElement>('[data-ssave]');
    if (saveBtn && !saveBtn.disabled) {
      if (orphan) {
        saveBtn.className = 'btn big vtl-cta-link';
        saveBtn.textContent = `⚡ Link Saved Clip (${orphan.durationSec}s) to ${setLabel}`;
      } else if (sheetStep === 'browse' && selCand?.kind === 'smart_set' && !selCand.ownerTag) {
        saveBtn.className = 'btn primary big';
        saveBtn.textContent = `Save Detected Set${angleTag} (${clipSec}s) to ${setLabel}`;
      } else {
        saveBtn.className = 'btn primary big';
        saveBtn.textContent = `${saveWithSound ? `Save Clip w/ Sound${angleTag} (${clipSec}s)` : `Save Clip${angleTag} (${clipSec}s)`} to ${setLabel}`;
      }
    }
    const recutBtn = sh.body.querySelector<HTMLButtonElement>('[data-srecut]');
    if (recutBtn && !recutBtn.disabled) {
      recutBtn.textContent = `${saveWithSound ? `Save Clip w/ Sound${angleTag} (${clipSec}s)` : `Save Clip${angleTag} (${clipSec}s)`} to ${setLabel}`;
    }
  };

  const renderGymCam = (): void => {
    const box = sh.body.querySelector<HTMLElement>('#vgymcam');
    if (!box) return;
    if (!camAvail) {
      if (tapeAgeOk && getSettings().gymCamEnabled) {
        box.hidden = false;
        box.innerHTML = probingOffline
          ? `<div class="fl">GYM CAM</div><div class="vburst-card"><div class="hint" style="padding:14px 4px;text-align:center">Connecting to OptiPlex…</div></div>`
          : `<div class="fl">GYM CAM</div><div class="vburst-card"><div class="hint" style="padding:12px 4px;text-align:center">Can't connect to OptiPlex — check home Wi-Fi or Tailscale.</div><button class="btn primary big" type="button" data-retryprobe>Retry Connection</button></div>`;
      } else {
        box.hidden = true;
        box.innerHTML = '';
      }
      return;
    }
    box.hidden = false;
    const cams = camList();

    if (!selectedCam) {
      box.innerHTML = `
        <div class="fl">GYM CAM · PICK STATION</div>
        <div class="vcam-pick${cams.length > 2 ? ' many' : ''}">
          ${cams.map((c) => `
            <button class="vcam-btn" type="button" data-pickcam="${esc(c)}">
              <b>${esc(shortCamLabel(c))}</b>
              <small>Instant filmstrip &amp; bracket timeline</small>
            </button>`).join('')}
        </div>`;
      return;
    }

    const headHtml = `
      <div class="vcam-head">
        <div class="vcam-pills">
          ${cams.map((c) => `<button class="vcam-pill${c === selectedCam ? ' on' : ''}" type="button" data-pickcam="${esc(c)}">${esc(shortCamLabel(c))}</button>`).join('')}
        </div>
        <div class="vscrub-zpills">
          ${minMs && maxMs ? (sheetStep === 'trim'
            ? `<button class="vscrub-z on" type="button" data-sbackbrowse>← Gap View</button>
               <button class="vscrub-z" type="button" data-szoom="clip">Re-fit</button>`
            : `<button class="vscrub-z${zoomMode === 'bracket' ? ' on' : ''}" type="button" data-szoom="bracket">Gap</button>
               ${(maxMs - minMs) / 60_000 > 5 ? `<button class="vscrub-z${zoomMode === '5' ? ' on' : ''}" type="button" data-szoom="5">5m</button>` : ''}
               <button class="vscrub-z${zoomMode === 'all' ? ' on' : ''}" type="button" data-szoom="all">All</button>
               ${t.set.at != null ? `<button class="vscrub-z" type="button" data-sjmp="chk" title="Jump to check time">✓</button>` : ''}`
          ) : ''}
        </div>
      </div>`;

    if (loadingCam) {
      box.innerHTML = `${headHtml}<div class="vburst-card"><div class="hint" style="padding:18px 4px;text-align:center">Opening ${esc(shortCamLabel(selectedCam))} timeline…</div></div>`;
      return;
    }

    if (timelineErr) {
      box.innerHTML = `${headHtml}<div class="vburst-card"><div class="hint" style="padding:14px 4px;text-align:center">${esc(timelineErr)}</div><button class="btn primary big" type="button" data-retrycam>Retry Connection</button></div>`;
      return;
    }

    if (!minMs || !maxMs || (timeline?.segmentCount ?? 0) === 0) {
      box.innerHTML = `${headHtml}<div class="vburst-card"><div class="hint" style="padding:16px 4px;text-align:center">No recorded segments on ${esc(shortCamLabel(selectedCam))} for this session yet.</div></div>`;
      return;
    }

    const { winStart, winEnd } = currentWindow();
    const span = Math.max(1, winEnd - winStart);
    const curPct = clamp(((cursorMs - winStart) / span) * 100, 0, 100);
    const inPct = clamp(((inMs - winStart) / span) * 100, 0, 100);
    const outPct = clamp(((outMs - winStart) / span) * 100, 0, 100);
    const winLeft = Math.min(inPct, outPct);
    const winWidth = Math.max(1.5, Math.abs(outPct - inPct));
    const chkInView = t.set.at != null && checkedMs >= winStart && checkedMs <= winEnd;
    const chkPct = clamp(((checkedMs - winStart) / span) * 100, 0, 100);

    const prevTxt = bracket.prevAnchor
      ? `${bracket.prevAnchor.displayLabel || bracket.prevAnchor.label} (${fmtEpochClock(bracket.prevAnchor.ms).replace(/:\d{2}(?=\s|$)/, '')})`
      : 'Start';
    const nextTxt = bracket.nextAnchor
      ? `${bracket.nextAnchor.displayLabel || bracket.nextAnchor.label} (${fmtEpochClock(bracket.nextAnchor.ms).replace(/:\d{2}(?=\s|$)/, '')})`
      : 'Latest';
    const bracketBanner = sheetStep === 'trim'
      ? `Trimming ${shortExTitle} · ${setLabel}`
      : `Gap: ${prevTxt} → ${nextTxt}`;
    const unclaimedInGap = candidates.filter((c) => !c.ownerTag && c.inBracket).length;
    const verifiedCount = candidates.filter((c) => !c.ownerTag && (c.kind === 'smart_set' || c.kind === 'saved_orphan')).length;
    const unIdentifiedCount = candidates.filter((c) => !c.ownerTag && c.kind === 'smart_set' && !c.aiIdentified).length;
    const showIdentifyBtn = sheetStep === 'browse' && !loadingCam && !scanningLifts && unIdentifiedCount > 0;
    const bracketMeta = sheetStep === 'trim'
      ? `${Math.max(1, Math.round((outMs - inMs) / 1000))}s clip`
      : scanningLifts
        ? 'Scanning lifts…'
        : verifiedCount > 0
          ? `${verifiedCount} lift${verifiedCount === 1 ? '' : 's'}${unclaimedInGap > 0 && unclaimedInGap !== verifiedCount ? ` (${unclaimedInGap} in gap)` : ''}`
          : '0 unclaimed lifts';
    const selCamL = selectedCam.trim().toLowerCase();

    const visActivity = (timeline?.activity ?? []).filter((pt) => pt.tMs >= winStart && pt.tMs <= winEnd);
    const maxEnergy = Math.max(4, ...visActivity.map((pt) => pt.e));
    const barsHtml = visActivity.map((pt) => {
      const leftPct = clamp(((pt.tMs - winStart) / span) * 100, 0, 100);
      const hPct = pt.e > 0.3 ? clamp((pt.e / maxEnergy) * 100, 12, 100) : 6;
      const hot = pt.e >= 2.2 ? ' hot' : '';
      return `<i class="vscrub-bar${hot}" style="left:${leftPct.toFixed(2)}%;height:${hPct.toFixed(0)}%"></i>`;
    }).join('');

    const linkedBandsHtml = bracket.linkedSpans
      .filter((sp) => !sp.isTargetSet && sp.endMs >= winStart && sp.startMs <= winEnd)
      .map((sp) => {
        const lPct = clamp(((Math.max(sp.startMs, winStart) - winStart) / span) * 100, 0, 96);
        const rPct = clamp(((Math.min(sp.endMs, winEnd) - winStart) / span) * 100, lPct + 2, 100);
        const isSameCam = !sp.camera || sp.camera.trim().toLowerCase() === selCamL;
        return `<span class="vtl-linked-band${isSameCam ? '' : ' other'}" style="left:${lPct.toFixed(2)}%;width:${Math.max(6, rPct - lPct).toFixed(2)}%" title="${esc(`${sp.displayTag} (${sp.camera || 'Cam'})`)}">${esc(sp.displayTag)}</span>`;
      }).join('');

    const candTicksHtml = candidates
      .filter((c) => !c.ownerTag && c.endMs >= winStart && c.startMs <= winEnd)
      .map((c) => {
        const lPct = clamp(((Math.max(c.startMs, winStart) - winStart) / span) * 100, 0, 99);
        const rPct = clamp(((Math.min(c.endMs, winEnd) - winStart) / span) * 100, lPct + 1, 100);
        const cls = c.kind === 'saved_orphan' ? ' orphan' : c.kind === 'smart_set' ? ' smart' : '';
        return `<i class="vtl-cand-tick${cls}" style="left:${lPct.toFixed(2)}%;width:${Math.max(1.5, rPct - lPct).toFixed(2)}%"></i>`;
      }).join('');

    // Build unified chronological strip of unclaimed bursts/orphans/smart-sets + linked workout sets
    const scopeToWin = zoomMode !== 'all';
    const inScope = (sMs: number, eMs: number): boolean => !scopeToWin || (eMs >= winStart && sMs <= winEnd);
    type EventPill =
      | { kind: 'cand'; startMs: number; endMs: number; idx: number; c: TimelineCandidate }
      | { kind: 'linked'; startMs: number; endMs: number; tag: string; cam: string; sameCam: boolean };
    const eventPills: EventPill[] = [];
    candidates.forEach((c, idx) => {
      if (!c.ownerTag && (inScope(c.startMs, c.endMs) || idx === selectedCandIdx)) {
        eventPills.push({ kind: 'cand', startMs: c.startMs, endMs: c.endMs, idx, c });
      }
    });
    for (const sp of bracket.linkedSpans) {
      if (sp.isTargetSet || !inScope(sp.startMs, sp.endMs)) continue;
      eventPills.push({
        kind: 'linked',
        startMs: sp.startMs,
        endMs: sp.endMs,
        tag: sp.displayTag,
        cam: shortCamLabel(sp.camera),
        sameCam: !sp.camera || sp.camera.trim().toLowerCase() === selCamL,
      });
    }
    eventPills.sort((a, b) => a.startMs - b.startMs);

    const candEventsHtml = candidates
      .map((c, idx) => ({ c, idx }))
      .filter(({ c }) => !c.ownerTag && (c.kind === 'saved_orphan' || c.kind === 'smart_set' || inScope(c.startMs, c.endMs)))
      .sort((a, b) => a.c.startMs - b.c.startMs)
      .map(({ c, idx }) => {
        const tShort = fmtEpochClock(c.startMs).replace(/:\d{2}(?=\s|$)/, '');
        const active = idx === selectedCandIdx && !selectionEdited;
        const lbl = formatCandidateLabel(c);
        const cls = c.kind === 'saved_orphan' ? 'is-orphan' : c.kind === 'smart_set' ? `is-smart${c.inBracket ? ' inb' : ''}${c.isWarmup ? ' is-warm' : ''}` : `is-cand${c.inBracket ? ' inb' : ''}`;
        const thumbHtml = c.thumb ? `<img class="vtl-ev-thumb" src="${c.thumb}" alt="">` : '';
        const badgeHtml = lbl.badge ? `<span class="vtl-ev-badge${lbl.badge === 'Match' ? ' match' : lbl.badge === 'Warm-up' ? ' warm' : ''}">${esc(lbl.badge)}</span>` : '';
        return `<button class="vtl-ev ${cls}${active ? ' on' : ''}" type="button" data-evcand="${idx}">${thumbHtml}<span class="vtl-ev-txt"><b>${esc(lbl.title)}</b><small>${esc(tShort)} · ${c.durationSec}s ${badgeHtml}</small></span></button>`;
      });

    const linkedEventsHtml = eventPills
      .filter((ev): ev is Extract<EventPill, { kind: 'linked' }> => ev.kind === 'linked')
      .map((ev) => {
        const tShort = fmtEpochClock(ev.startMs).replace(/:\d{2}(?=\s|$)/, '');
        return `<button class="vtl-ev is-linked" type="button" data-evjump="${ev.startMs}"><b>✓ ${esc(ev.tag)}</b><small>${esc(tShort)}${ev.cam ? ` · ${esc(ev.cam)}` : ''}</small></button>`;
      });

    const laterBtnHtml = !showAfterCheck && hiddenAfterCount > 0
      ? `<button class="vtl-ev is-later" type="button" data-sshowlater><b>+ ${hiddenAfterCount} later</b><small>After ✓</small></button>`
      : showAfterCheck
        ? `<button class="vtl-ev is-later on" type="button" data-shidelater><b>Hide later</b><small>Before ✓</small></button>`
        : '';

    const allEventsHtml = [...candEventsHtml, ...(laterBtnHtml ? [laterBtnHtml] : []), ...linkedEventsHtml];
    const eventsHtml = allEventsHtml.length
      ? allEventsHtml.join('')
      : scanningLifts
        ? `<span class="hint">Scanning unclaimed lifts on ${esc(shortCamLabel(selectedCam))}…</span>`
        : `<span class="hint">No unclaimed lifts detected — scrub timeline below to set IN / OUT</span>`;

    const rel = t.set.at != null ? ` · ${fmtRelativeToCheck(cursorMs, checkedMs)}` : '';
    const clipSec = Math.max(1, Math.round((outMs - inMs) / 1000));
    const orphan = activeOrphanClip();
    const selCand = !selectionEdited && selectedCandIdx >= 0 ? candidates[selectedCandIdx] : null;
    const initIdx = findNearestFrameIndex(packFrames, cursorMs);
    const immDist = immediateFrameUrl ? Math.abs(immediateFrameTsMs - cursorMs) : Infinity;
    const packDist = initIdx >= 0 ? Math.abs(packFrames[initIdx].tsMs - cursorMs) : Infinity;
    const initUrl = (immediateFrameUrl && immDist < packDist)
      ? immediateFrameUrl
      : (initIdx >= 0 ? packFrames[initIdx].url : (immediateFrameUrl || ''));
    lastPackIdx = initIdx;
    if (initUrl) activeFrameUrl = initUrl;

    const selHandlesHtml = sheetStep === 'trim'
      ? `<i class="vtl-handle l" data-shandle="in" title="Drag IN"><span>IN</span></i>
         <i class="vtl-handle r" data-shandle="out" title="Drag OUT"><span>OUT</span></i>`
      : '';

    const assignedList = assignedCams();
    const showAllAnglesToggle = assignedList.length > 1 && assignedList.includes(selectedCam);
    const nAngles = targetSaveCameras().length;
    const angleTag = nAngles > 1 ? ` · ${nAngles} Angles` : '';

    const controlsHtml = sheetStep === 'trim'
      ? `<div class="vtl-trim-btns">
           <button class="btn sm mk" type="button" data-smark="in"><b>Set IN</b><small>${fmtEpochClock(inMs)}</small></button>
           <button class="btn sm" type="button" data-sjmp="-5000">−5s</button>
           <button class="btn sm" type="button" data-sjmp="-1000">−1s</button>
           <button class="btn sm" type="button" data-sjmp="1000">+1s</button>
           <button class="btn sm" type="button" data-sjmp="5000">+5s</button>
           <button class="btn sm mk" type="button" data-smark="out"><b>Set OUT</b><small>${fmtEpochClock(outMs)}</small></button>
         </div>
         <div class="vscrub-sum" id="vtlSum">Clip: <b>${clipSec}s</b> · <span>${fmtEpochClock(inMs)} → ${fmtEpochClock(outMs)}</span></div>
         <div class="vsnd-opts">
           <label class="vsnd-chk"><input type="checkbox" data-vsnd-prev${previewAudioOn ? ' checked' : ''}><span>🔊 Preview</span></label>
           <button class="btn sm" type="button" data-slisten${previewAudioOn ? '' : ' hidden'}>${scrubListenOn ? '⏸ Stop Audio' : '▶ Listen'}</button>
           <label class="vsnd-chk"><input type="checkbox" data-vsnd-save${saveWithSound ? ' checked' : ''}><span>🎙 Include room audio</span></label>
           ${showAllAnglesToggle ? `<label class="vsnd-chk"><input type="checkbox" data-vallcams${saveAllAngles ? ' checked' : ''}><span>📷 All ${assignedList.length} angles (${esc(assignedList.map(shortCamLabel).join(' + '))})</span></label>` : ''}
         </div>
         <button class="btn primary big" type="button" data-srecut>${saveWithSound ? `Save Clip w/ Sound${angleTag} (${clipSec}s)` : `Save Clip${angleTag} (${clipSec}s)`} to ${esc(setLabel)}</button>
         <button class="btn big" type="button" data-sbackbrowse>← Back to Timeline</button>`
      : `<div class="vtl-nudge">
           <button class="btn sm" type="button" data-sjmp="-15000">−15s</button>
           <button class="btn sm" type="button" data-sjmp="-5000">−5s</button>
           <button class="btn sm" type="button" data-sjmp="-1000">−1s</button>
           <button class="btn sm" type="button" data-sjmp="1000">+1s</button>
           <button class="btn sm" type="button" data-sjmp="5000">+5s</button>
           <button class="btn sm" type="button" data-sjmp="15000">+15s</button>
         </div>
         ${showAllAnglesToggle ? `<div class="vsnd-opts"><label class="vsnd-chk"><input type="checkbox" data-vallcams${saveAllAngles ? ' checked' : ''}><span>📷 Save all ${assignedList.length} angles (${esc(assignedList.map(shortCamLabel).join(' + '))})</span></label></div>` : ''}
         ${orphan || (selCand?.kind === 'smart_set' && !selCand.ownerTag)
           ? `<button class="${orphan ? 'btn big vtl-cta-link' : 'btn primary big'}" type="button" data-ssave>${
                orphan
                  ? `⚡ Link Saved Clip (${orphan.durationSec}s) to ${esc(setLabel)}`
                  : `Save Detected Set${angleTag} (${clipSec}s) to ${esc(setLabel)}`
              }</button>
              <button class="btn big" type="button" data-sgotrim>✂ Adjust IN / OUT (${clipSec}s)</button>`
           : `<button class="btn primary big" type="button" data-sgotrim>✂ Set Clip IN / OUT Here</button>`}`;

    box.innerHTML = `
      ${headHtml}
      <div class="vtl-bracket"><span>${esc(bracketBanner)}</span><span class="vtl-bracket-r">${showIdentifyBtn ? `<button class="vtl-id-btn" type="button" data-sidentify${identifyingLifts ? ' disabled' : ''}>${identifyingLifts ? 'Identifying…' : '✨ Identify'}</button>` : ''}<small>${esc(bracketMeta)}</small></span></div>
      <div class="vburst-card vscrub-card">
        <div class="vscrub-stage">
          <img class="vscrub-img" id="vscrubImg" alt="${esc(shortCamLabel(selectedCam))} frame" ${initUrl && !stagePlaying ? `src="${initUrl}"` : 'hidden'}>
          <video class="vburst-vid" id="vtlVid" playsinline muted ${stagePlaying ? '' : 'hidden'}></video>
          <div class="vscrub-spin" id="vscrubSpin" ${initUrl || stagePlaying ? 'hidden' : ''}>Loading filmstrip frames…</div>
          <div class="vscrub-ov l">${esc(shortCamLabel(selectedCam))}</div>
          <div class="vscrub-ov r" id="vscrubTime">${fmtEpochClock(cursorMs)}${esc(rel)}</div>
          <button class="vtl-stage-play${stagePlaying ? ' on' : ''}" type="button" data-splay>${stagePlaying ? '⏸ Scrub' : '▶ Play'}</button>
          <div class="vburst-speeds vtl-stage-spd">
            ${[0.5, 1, 2].map((sp) => `<button class="vburst-spd${playSpeed === sp ? ' on' : ''}" type="button" data-pspeed="${sp}">${sp}×</button>`).join('')}
          </div>
        </div>

        ${sheetStep === 'browse' ? `<div class="vtl-events">${eventsHtml}</div>` : ''}

        <div class="vtl-rail${sheetStep === 'trim' ? ' trim' : ''}" id="vscrubRail" data-srail>
          <div class="vtl-strip" id="vtlStrip"></div>
          <div class="vtl-bars">${barsHtml}</div>
          ${linkedBandsHtml}
          ${candTicksHtml}
          ${chkInView ? `<div class="vscrub-chk" style="left:${chkPct.toFixed(2)}%"><span>✓</span></div>` : ''}
          <div class="vtl-sel${sheetStep === 'browse' ? ' browse' : ''}" id="vtlSel" style="left:${winLeft.toFixed(2)}%;width:${winWidth.toFixed(2)}%">
            ${selHandlesHtml}
          </div>
          <div class="vscrub-head" id="vscrubHead" style="left:${curPct.toFixed(2)}%"></div>
        </div>
        <div class="vscrub-edges"><span>${fmtEpochClock(winStart)}</span><span id="vtlInTime">${fmtEpochClock(inMs)}</span><span>–</span><span id="vtlOutTime">${fmtEpochClock(outMs)}</span><span>${fmtEpochClock(winEnd)}</span></div>

        ${controlsHtml}
      </div>`;

    ensurePackForCurrentWindow();
    const onEv = box.querySelector<HTMLElement>('.vtl-ev.on');
    if (onEv && typeof onEv.scrollIntoView === 'function') {
      onEv.scrollIntoView({ inline: 'center', block: 'nearest' });
    }
  };
  renderGymCamFn = renderGymCam;

  const maxStartMsForSet = (): number | null =>
    t.set.at != null ? Math.round(t.set.at + gymCam.clockOffsetMs + 15_000) : null;

  const rebuildCandidates = (tl: GymCamTimeline | null, camName: string): { bestIdx: number } => {
    const targetWeightLb = t.set.w != null ? Math.round(t.set.w / KG_PER_LB) : null;
    const built = buildTimelineCandidates(tl, camName, bracket, sessionLinkedRefs(), smartSetsList, {
      includeRawMotion: false,
      targetExId: ex.id,
      targetExName: ex.name,
      targetReps: t.set.r ?? null,
      targetWeightLb,
      maxStartMs: maxStartMsForSet(),
      includeAfterCheck: showAfterCheck,
    });
    candidates = built.candidates;
    hiddenAfterCount = built.hiddenAfterCount;
    return { bestIdx: built.bestIdx };
  };

  const runIdentifyCandidates = async (camNow: string, gen: number, silent: boolean): Promise<void> => {
    if (identifyingLifts || !timeline) return;
    const toId = candidates
      .filter((c) => !c.ownerTag && c.kind === 'smart_set' && !c.aiIdentified)
      .map((c) => ({
        startMs: c.startMs,
        endMs: c.endMs,
        ...(c.repCount != null ? { repCount: c.repCount } : {}),
        ...(c.posture ? { posture: c.posture } : {}),
      }));
    if (!toId.length) return;
    identifyingLifts = true;
    renderGymCam();
    const workoutExercises = t.session.exs.map((se) => {
      const meta = lifts.exOrStub(se.exId);
      const wStrs = se.sets
        .filter((st) => st.done && st.kind !== 'w')
        .map((st) => {
          const wLb = st.w != null ? Math.round(st.w / KG_PER_LB) : null;
          if (wLb && st.r) return `${wLb}x${st.r}`;
          return st.r ? `${st.r} reps` : '';
        })
        .filter(Boolean)
        .slice(0, 5);
      return {
        exId: se.exId,
        exName: meta.name,
        equip: meta.equip,
        workingSummary: wStrs.join(', '),
      };
    });
    const res = await gymCam.identifySmartSets(sid, {
      camera: camNow,
      candidates: toId,
      workoutExercises,
      targetSet: {
        exId: ex.id,
        exName: ex.name,
        reps: t.set.r ?? null,
        weightLb: t.set.w != null ? Math.round(t.set.w / KG_PER_LB) : null,
      },
    });
    if (gen !== loadGen || !sh.el.isConnected || selectedCam !== camNow) return;
    identifyingLifts = false;
    if (res.results.length) {
      const updated: SmartSetCandidateLike[] = [];
      for (const sm of smartSetsList) {
        const hit = res.results.find((r) => Math.abs(r.startMs - sm.startMs) < 1500 && Math.abs(r.endMs - sm.endMs) < 1500);
        if (!hit) { updated.push(sm); continue; }
        if (!hit.isLift) continue; // Remove AI-confirmed non-lifts
        updated.push({
          ...sm,
          aiIdentified: true,
          exId: hit.exId,
          exName: hit.exName,
          isWarmup: hit.isWarmup,
          weightLb: hit.estimatedWeightLb ?? null,
          ...(hit.matchScore != null ? { matchScore: hit.matchScore } : {}),
        });
      }
      smartSetsList = updated;
      const nextBuilt = rebuildCandidates(timeline, camNow);
      if (!selectionEdited && nextBuilt.bestIdx >= 0) {
        selectedCandIdx = nextBuilt.bestIdx;
        const picked = candidates[selectedCandIdx];
        if (picked) {
          inMs = clamp(picked.startMs, minMs, maxMs);
          outMs = clamp(picked.endMs, inMs + 3_000, maxMs);
          cursorMs = Math.round((inMs + outMs) / 2);
          const { winStart, winEnd } = currentWindow();
          if (inMs < winStart || outMs > winEnd) zoomToClip('both_set');
        }
      }
    }
    if (res.dailyCapHit || res.quotaPaused) {
      if (!silent || !capToastShown) {
        capToastShown = true;
        toast(res.error || 'Gemini API spend cap reached — showing local verified lifts');
      }
    } else if (!silent && !res.ok && res.error) {
      toast(res.error);
    } else if (!silent && res.results.length) {
      toast(`Labeled ${res.results.length} lift${res.results.length === 1 ? '' : 's'}`);
    }
    renderGymCam();
  };

  const selectCamera = async (camName: string): Promise<void> => {
    const gen = ++loadGen;
    stopStagePlay(true);
    selectedCam = camName;
    loadingCam = true;
    scanningLifts = false;
    identifyingLifts = false;
    showAfterCheck = false;
    hiddenAfterCount = 0;
    timelineErr = null;
    sheetStep = 'browse';
    smartSetsList = [];
    clearPack();
    timeline = null;
    candidates = [];
    selectedCandIdx = -1;
    selectionEdited = false;
    sh.body.classList.add('full');
    renderGymCam();

    const tlRes = await gymCam.getTapeTimelineResult(sid, camName);
    if (gen !== loadGen || !sh.el.isConnected) return;
    if (!tlRes.ok) {
      timeline = null;
      minMs = 0;
      maxMs = 0;
      timelineErr = tlRes.error;
      loadingCam = false;
      renderGymCam();
      return;
    }
    const tl = tlRes.timeline;

    timeline = tl;
    minMs = tl?.minMs ?? 0;
    maxMs = tl?.maxMs ?? 0;
    bracket = computeSetBracketContext(
      t.session,
      t.se,
      setIdx,
      (id) => lifts.exOrStub(id).name,
      gymCam.clockOffsetMs,
      lifts.videos,
      minMs,
      maxMs,
    );
    const targetWeightLb = t.set.w != null ? Math.round(t.set.w / KG_PER_LB) : null;
    const maxStartMs = maxStartMsForSet();
    const built = rebuildCandidates(tl, camName);
    selectedCandIdx = built.bestIdx;
    customWin = null;
    zoomMode = minMs && maxMs ? 'bracket' : 'all';
    prevBrowseZoom = zoomMode;

    if (selectedCandIdx >= 0 && candidates[selectedCandIdx]) {
      const c = candidates[selectedCandIdx];
      inMs = minMs ? clamp(c.startMs, minMs, maxMs) : c.startMs;
      outMs = maxMs ? clamp(c.endMs, inMs + 3_000, maxMs) : c.endMs;
      cursorMs = Math.round((inMs + outMs) / 2);
      if (inMs < bracket.bracketStartMs || outMs > bracket.bracketEndMs) {
        zoomToClip('both_set');
      }
    } else if (minMs && maxMs) {
      outMs = clamp(bracket.estimatedMs + 15_000, Math.min(maxMs, minMs + 3_000), maxMs);
      inMs = clamp(outMs - 40_000, minMs, Math.max(minMs, outMs - 3_000));
      cursorMs = Math.round((inMs + outMs) / 2);
    }
    winCenterMs = cursorMs;
    loadingCam = false;
    const canScanLifts = !!(minMs && maxMs && (tl?.segmentCount ?? 0) > 0);
    scanningLifts = canScanLifts;
    renderGymCam();

    // Enrich gap candidates asynchronously with Layer 1 Verified-Lifts-Only YOLO scan across unclaimed gaps
    if (canScanLifts) {
      const camL = camName.trim().toLowerCase();
      const sameCamClaimedSpans = bracket.linkedSpans
        .filter((sp) => !sp.isTargetSet && (!sp.camera || sp.camera.trim().toLowerCase() === camL) && sp.endMs > sp.startMs)
        .map((sp) => ({ startMs: sp.startMs, endMs: sp.endMs }));
      void gymCam.detectSmartSets(sid, {
        camera: camName,
        equip: ex.equip,
        exId: ex.id,
        exName: ex.name,
        exType: ex.type,
        targetReps: t.set.r ?? null,
        targetWeightLb,
        aroundMs: bracket.estimatedMs,
        windowStartMs: bracket.bracketStartMs,
        windowEndMs: bracket.bracketEndMs,
        maxStartMs,
        minDurSec: 5,
        claimedSpans: sameCamClaimedSpans,
        verifiedOnly: true,
      }).then((smart) => {
        if (gen !== loadGen || !sh.el.isConnected || selectedCam !== camName) return;
        scanningLifts = false;
        smartSetsList = smart as SmartSetCandidateLike[];
        const nextBuilt = rebuildCandidates(tl, camName);
        if (!selectionEdited && sheetStep === 'browse' && nextBuilt.bestIdx >= 0) {
          const picked = candidates[nextBuilt.bestIdx];
          if (picked && picked.kind !== 'burst') {
            selectedCandIdx = nextBuilt.bestIdx;
            inMs = clamp(picked.startMs, minMs, maxMs);
            outMs = clamp(picked.endMs, inMs + 3_000, maxMs);
            cursorMs = Math.round((inMs + outMs) / 2);
            if (inMs < bracket.bracketStartMs || outMs > bracket.bracketEndMs) {
              zoomToClip('both_set');
            }
          }
        }
        renderGymCam();
        // Auto-ID any unlabeled verified lifts via 5-frame JPEG strip (once per camera load, cached on OptiPlex)
        const needsId = candidates.some((c) => !c.ownerTag && c.kind === 'smart_set' && !c.aiIdentified);
        if (needsId && autoIdGen !== gen && !capToastShown) {
          autoIdGen = gen;
          void runIdentifyCandidates(camName, gen, true);
        }
      }).catch(() => {
        if (gen !== loadGen || !sh.el.isConnected || selectedCam !== camName) return;
        scanningLifts = false;
        renderGymCam();
      });
    }
  };

  const defaultPrimaryCam = (): string => assignedCams()[0] || camList()[0] || DEFAULT_FALLBACK_CAM;

  if (camAvail) {
    void selectCamera(defaultPrimaryCam());
  } else {
    renderGymCam();
  }
  if (!camAvail && tapeAgeOk && getSettings().gymCamEnabled) {
    void gymCam.probe(1500).then((r) => {
      if (!sh.el.isConnected) return;
      probingOffline = false;
      if (!r.online) {
        renderGymCam();
        return;
      }
      camAvail = true;
      sh.body.classList.add('full');
      redrawActions();
      if (!selectedCam) void selectCamera(defaultPrimaryCam());
      else renderGymCam();
    });
  }

  // Timeline drag scrubbing & IN/OUT handle dragging (60 fps local RAM frame + throttled live exact frame)
  const applyRailPointer = (clientX: number, liveFetch = true): void => {
    const rail = sh.body.querySelector<HTMLElement>('#vscrubRail');
    if (!rail || !minMs || !maxMs) return;
    if (stagePlaying) stopStagePlay(true);
    const rect = rail.getBoundingClientRect();
    const pct = clamp((clientX - rect.left) / Math.max(1, rect.width), 0, 1);
    const { winStart, winEnd } = currentWindow();
    const targetMs = clamp(Math.round(winStart + pct * (winEnd - winStart)), minMs, maxMs);
    if (dragMode === 'in' || dragMode === 'out') {
      selectionEdited = true;
      const upd = dragScrubTrimHandle(inMs, outMs, targetMs, dragMode, minMs, maxMs);
      inMs = upd.inMs;
      outMs = upd.outMs;
      cursorMs = upd.cursorMs;
    } else {
      cursorMs = targetMs;
    }
    paintSelectionDomOnly();
    paintScrubFrameLocal();
    if (liveFetch) scheduleLiveScrubFrame(false);
  };

  sh.body.addEventListener('pointerdown', (e) => {
    const el = e.target as HTMLElement;
    const h = el.closest<HTMLElement>('[data-shandle]');
    const sRail = el.closest<HTMLElement>('[data-srail]');
    if (h) {
      e.preventDefault();
      e.stopPropagation();
      dragMode = h.dataset.shandle as 'in' | 'out';
      h.setPointerCapture(e.pointerId);
      applyRailPointer(e.clientX, false);
      return;
    }
    if (sRail) {
      e.preventDefault();
      dragMode = 'scrub';
      sRail.setPointerCapture(e.pointerId);
      applyRailPointer(e.clientX, false);
      return;
    }
  });
  sh.body.addEventListener('pointermove', (e) => {
    if (dragMode) applyRailPointer(e.clientX, true);
  });
  const endScrubDrag = (): void => {
    if (dragMode) {
      dragMode = null;
      scheduleLiveScrubFrame(true);
    }
  };
  sh.body.addEventListener('pointerup', endScrubDrag);
  sh.body.addEventListener('pointercancel', endScrubDrag);

  let pickingBusy = false;
  sh.body.querySelectorAll<HTMLInputElement>('[data-vinp]').forEach((inp) => {
    const kind = inp.dataset.vinp as 'cam' | 'pick';
    if (kind === 'cam') inp.addEventListener('click', () => startTimerForVideo(t.session));
    inp.addEventListener('cancel', () => { if (kind === 'cam') void resetTimerIfIdle(t.session); });
    inp.addEventListener('change', async () => {
      const f = inp.files?.[0];
      if (!f) {
        if (kind === 'cam') await resetTimerIfIdle(t.session);
        return;
      }
      if (pickingBusy) return;
      pickingBusy = true;
      try {
        const meta = await handlePickedFile(t, f, kind === 'cam' ? 'capture' : 'pick');
        if (meta) {
          toast(kind === 'cam' ? 'Video recorded & linked' : `Linked ${meta.fileName ?? 'video'}`);
          sh.close();
        }
      } finally {
        pickingBusy = false;
        inp.value = '';
      }
    });
  });

  sh.body.addEventListener('click', async (e) => {
    const el = e.target as HTMLElement;
    if (el instanceof HTMLInputElement) return;

    if (el.closest('[data-vback]')) {
      if (!handleBackStep()) sh.close();
      return;
    }

    if (el.closest('[data-sgotrim]') && minMs && maxMs) {
      stopStagePlay(true);
      if (zoomMode !== 'clip') prevBrowseZoom = zoomMode;
      const selCand = !selectionEdited && selectedCandIdx >= 0 ? candidates[selectedCandIdx] : null;
      if (!selectionEdited && (!selCand || cursorMs < inMs || cursorMs > outMs)) {
        inMs = clamp(cursorMs - 20_000, minMs, Math.max(minMs, maxMs - 3_000));
        outMs = clamp(cursorMs + 20_000, inMs + 3_000, maxMs);
      }
      sheetStep = 'trim';
      zoomToClipFn('both_set');
      renderGymCam();
      return;
    }

    if (el.closest('[data-sbackbrowse]')) {
      handleBackStep();
      return;
    }

    const play = el.closest<HTMLElement>('[data-play]');
    if (play) { await playVideo(play.dataset.play!, { target: t, setLabel }); redrawLinked(); return; }

    const unlink = el.closest<HTMLElement>('[data-unlink]');
    if (unlink) {
      const vidId = unlink.dataset.unlink!;
      const oldMeta = lifts.videos.get(vidId);
      await lifts.deleteVideo(vidId);
      if (oldMeta?.source === 'gymcam') void gymCam.deleteClip(oldMeta);
      await resetTimerIfIdle(t.session);
      redrawLinked();
      if (timeline && oldMeta?.source === 'gymcam') {
        const delUrl = oldMeta.lanUrl ? gymCam.resolveLanUrl(oldMeta.lanUrl) : '';
        const delName = (oldMeta.fileName || '').toLowerCase();
        if (Array.isArray(timeline.savedClips)) {
          timeline.savedClips = timeline.savedClips.filter((sc) => {
            const scUrl = sc.lanUrl ? gymCam.resolveLanUrl(sc.lanUrl) : '';
            const scName = (sc.fileName || '').toLowerCase();
            if (delUrl && scUrl && scUrl === delUrl) return false;
            if (delName && scName && scName === delName) return false;
            return true;
          });
        }
        bracket = computeSetBracketContext(
          t.session,
          t.se,
          setIdx,
          (id) => lifts.exOrStub(id).name,
          gymCam.clockOffsetMs,
          lifts.videos,
          minMs,
          maxMs,
        );
        const nextBuilt = buildTimelineCandidates(timeline, selectedCam || '', bracket, sessionLinkedRefs(), smartSetsList);
        candidates = nextBuilt.candidates;
        selectedCandIdx = nextBuilt.bestIdx >= 0 ? nextBuilt.bestIdx : Math.min(selectedCandIdx, candidates.length - 1);
        renderGymCam();
      }
      toast(oldMeta?.source === 'gymcam' ? 'Clip deleted from set, OptiPlex & Drive' : 'Video unlinked');
      return;
    }

    if (el.closest('[data-retryprobe]')) {
      probingOffline = true;
      renderGymCam();
      const r = await gymCam.probe(2500, true);
      if (!sh.el.isConnected) return;
      probingOffline = false;
      if (r.online) {
        camAvail = true;
        sh.body.classList.add('full');
        redrawActions();
        void selectCamera(defaultPrimaryCam());
      } else {
        renderGymCam();
      }
      return;
    }

    if (el.closest('[data-retrycam]')) {
      loadingCam = true;
      timelineErr = null;
      renderGymCam();
      const r = await gymCam.probe(2500, true);
      if (!sh.el.isConnected) return;
      if (!r.online) {
        loadingCam = false;
        timelineErr = 'OptiPlex offline — check home Wi-Fi or Tailscale';
        renderGymCam();
      } else {
        void selectCamera(selectedCam || defaultPrimaryCam());
      }
      return;
    }

    const pickCam = el.closest<HTMLElement>('[data-pickcam]');
    if (pickCam) {
      const picked = pickCam.dataset.pickcam!;
      if (picked === selectedCam && !loadingCam) return;
      void selectCamera(picked);
      return;
    }

    if (el.closest('[data-splay]')) {
      if (stagePlaying) {
        stopStagePlay(true);
        paintScrubFrameLocal();
      } else {
        void startStagePlay();
      }
      return;
    }

    const pspd = el.closest<HTMLElement>('[data-pspeed]');
    if (pspd) {
      playSpeed = Number(pspd.dataset.pspeed) || 1;
      const vid = sh.body.querySelector<HTMLVideoElement>('#vtlVid');
      if (vid) vid.playbackRate = playSpeed;
      if (previewAudioEl) previewAudioEl.playbackRate = playSpeed;
      sh.body.querySelectorAll<HTMLElement>('[data-pspeed]').forEach((btn) => {
        btn.classList.toggle('on', Number(btn.dataset.pspeed) === playSpeed);
      });
      return;
    }

    const evCand = el.closest<HTMLElement>('[data-evcand]');
    if (evCand && minMs && maxMs) {
      const idx = Number(evCand.dataset.evcand);
      const c = candidates[idx];
      if (!c) return;
      stopStagePlay(true);
      selectedCandIdx = idx;
      selectionEdited = false;
      inMs = clamp(c.startMs, minMs, maxMs);
      outMs = clamp(c.endMs, inMs + 3_000, maxMs);
      cursorMs = Math.round((inMs + outMs) / 2);
      const { winStart, winEnd } = currentWindow();
      if (inMs < winStart || outMs > winEnd) {
        zoomToClip('both_set');
      }
      renderGymCam();
      return;
    }

    if (el.closest('[data-sshowlater]') && timeline && selectedCam) {
      showAfterCheck = true;
      const nextBuilt = rebuildCandidates(timeline, selectedCam);
      if (selectedCandIdx < 0 && nextBuilt.bestIdx >= 0) selectedCandIdx = nextBuilt.bestIdx;
      renderGymCam();
      return;
    }

    if (el.closest('[data-shidelater]') && timeline && selectedCam) {
      showAfterCheck = false;
      const nextBuilt = rebuildCandidates(timeline, selectedCam);
      if (selectedCandIdx >= candidates.length) selectedCandIdx = nextBuilt.bestIdx;
      renderGymCam();
      return;
    }

    if (el.closest('[data-sidentify]') && !identifyingLifts && selectedCam && timeline) {
      void runIdentifyCandidates(selectedCam, loadGen, false);
      return;
    }

    const evJump = el.closest<HTMLElement>('[data-evjump]');
    if (evJump && minMs && maxMs) {
      stopStagePlay(true);
      cursorMs = clamp(Number(evJump.dataset.evjump) || cursorMs, minMs, maxMs);
      const { winStart, winEnd } = currentWindow();
      if (cursorMs >= winStart && cursorMs <= winEnd) {
        paintSelectionDomOnly();
        paintScrubFrameLocal();
      } else {
        winCenterMs = cursorMs;
        if (zoomMode === 'bracket' || zoomMode === 'clip') zoomMode = '5';
        lastPackIdx = -1;
        renderGymCam();
      }
      return;
    }

    const szoom = el.closest<HTMLElement>('[data-szoom]');
    if (szoom) {
      const raw = szoom.dataset.szoom! as 'bracket' | 'clip' | '5' | '15' | 'all';
      if (raw === 'clip') {
        zoomToClip('both_set');
      } else {
        zoomMode = raw;
        prevBrowseZoom = raw;
        customWin = null;
        winCenterMs = cursorMs;
        lastPackIdx = -1;
      }
      renderGymCam();
      return;
    }

    const sjmp = el.closest<HTMLElement>('[data-sjmp]');
    if (sjmp && minMs && maxMs) {
      stopStagePlay(true);
      const v = sjmp.dataset.sjmp!;
      cursorMs = v === 'chk' ? clamp(checkedMs, minMs, maxMs) : clamp(cursorMs + Number(v), minMs, maxMs);
      const { winStart, winEnd } = currentWindow();
      if (cursorMs >= winStart && cursorMs <= winEnd) {
        paintSelectionDomOnly();
        paintScrubFrameLocal();
        scheduleLiveScrubFrame(true);
      } else {
        if (zoomMode === 'clip' && customWin) {
          const wSpan = customWin.winEnd - customWin.winStart;
          const ns = clamp(cursorMs - Math.round(wSpan / 2), minMs, Math.max(minMs, maxMs - wSpan));
          customWin = { winStart: ns, winEnd: Math.min(maxMs, ns + wSpan) };
        } else {
          if (zoomMode === 'bracket') zoomMode = '5';
          winCenterMs = cursorMs;
        }
        lastPackIdx = -1;
        renderGymCam();
      }
      return;
    }

    const smark = el.closest<HTMLElement>('[data-smark]');
    if (smark && minMs && maxMs) {
      stopStagePlay(true);
      selectionEdited = true;
      const side = smark.dataset.smark as 'in' | 'out';
      const next = applyClipMarker(inMs, outMs, cursorMs, side, minMs, maxMs);
      inMs = next.inMs;
      outMs = next.outMs;
      paintSelectionDomOnly();
      return;
    }

    const ssave = el.closest<HTMLButtonElement>('[data-ssave]');
    if (ssave && selectedCam && minMs && maxMs) {
      stopStagePlay(true);
      stopPreviewAudio(false);
      const orphan = activeOrphanClip();
      ssave.disabled = true;
      ssave.textContent = orphan ? 'Linking…' : 'Saving…';
      let meta: VideoMeta | null = null;
      let savedCount = 0;
      let errMsg = '';
      try {
        if (orphan) {
          meta = await gymCam.linkSavedClip(t, orphan);
          savedCount = meta ? 1 : 0;
        } else {
          const res = await gymCam.saveWindowClipResult(t, targetSaveCameras(), inMs, outMs, { includeAudio: saveWithSound });
          meta = res.meta;
          savedCount = res.metas?.length ?? (meta ? 1 : 0);
          errMsg = res.error || '';
        }
      } catch {
        meta = null;
      }
      if (meta) {
        toast(orphan ? 'Saved clip linked' : savedCount > 1 ? `${savedCount} angles saved & linked` : meta.hasAudio ? 'Clip + room audio saved & linked' : 'Clip saved & linked');
        sh.close();
      } else {
        ssave.disabled = false;
        paintSelectionDomOnly();
        toast(errMsg || 'Could not save clip from Gym Cam');
      }
      return;
    }

    const srecut = el.closest<HTMLButtonElement>('[data-srecut]');
    if (srecut && selectedCam && minMs && maxMs) {
      stopStagePlay(true);
      stopPreviewAudio(false);
      selectionEdited = true;
      srecut.disabled = true;
      srecut.textContent = 'Cutting…';
      let meta: VideoMeta | null = null;
      let savedCount = 0;
      let errMsg = '';
      try {
        const res = await gymCam.saveWindowClipResult(t, targetSaveCameras(), inMs, outMs, { includeAudio: saveWithSound });
        meta = res.meta;
        savedCount = res.metas?.length ?? (meta ? 1 : 0);
        errMsg = res.error || '';
      } catch {
        meta = null;
      }
      if (meta) {
        toast(savedCount > 1 ? `Trimmed ${savedCount} angles saved & linked` : meta.hasAudio ? 'Trimmed clip + audio saved & linked' : 'Trimmed clip saved & linked');
        sh.close();
      } else {
        srecut.disabled = false;
        paintSelectionDomOnly();
        toast(errMsg || 'Could not cut clip from Gym Cam');
      }
      return;
    }

    const sListen = el.closest<HTMLButtonElement>('[data-slisten]');
    if (sListen && minMs && maxMs) {
      if (scrubListenOn) {
        stopPreviewAudio(false);
      } else {
        scrubListenOn = true;
        sListen.textContent = '⏸ Stop Audio';
        playPreviewAudioRange(inMs, outMs, inMs);
      }
      return;
    }

    if (el.closest('[data-varmall]')) {
      const assigned = camsForExercise(ex, lifts.row(t.se.exId), t.se, gymCam.cameras);
      startTimerForVideo(t.session);
      t.se.cams = [...assigned];
      delete t.se.camPref;
      lifts.saveSession(t.session, true);
      gymCam.armSet(t.session, t.se, t.set, assigned);
      sh.close();
      toast(`Recording ${assigned.map(shortCamLabel).join(' + ')} · ${setLabel} — tap ✓ or red camera to stop`);
      return;
    }

    const warmCam = el.closest<HTMLElement>('[data-varmcam]')?.dataset.varmcam;
    if (warmCam) {
      startTimerForVideo(t.session);
      t.se.cams = [warmCam];
      delete t.se.camPref;
      lifts.saveSession(t.session, true);
      gymCam.armSet(t.session, t.se, t.set, [warmCam]);
      sh.close();
      toast(`Recording ${shortCamLabel(warmCam)} · ${setLabel} — tap ✓ or red camera to stop`);
      return;
    }

    const act = el.closest<HTMLElement>('[data-vact]')?.dataset.vact;
    if (act === 'gymarm') {
      const assigned = camsForExercise(ex, lifts.row(t.se.exId), t.se, gymCam.cameras);
      startTimerForVideo(t.session);
      gymCam.armSet(t.session, t.se, t.set, assigned);
      sh.close();
      toast(`Recording ${assigned.map(shortCamLabel).join(' + ')} · ${setLabel} — tap ✓ or camera to stop`);
      return;
    }
    if (act === 'cam') {
      if (pickingBusy) return;
      pickingBusy = true;
      try {
        if (native) {
          startTimerForVideo(t.session);
          const p = await recordNativeVideo();
          if (p?.picked && p.uri && p.fileName) {
            const meta = await storeLinkClip(t, {
              fileName: p.fileName,
              bytes: p.bytes ?? 0,
              fileMs: p.fileMs,
              mime: p.mime || 'video/mp4',
              durationSec: p.durationSec,
              thumb: p.thumb ?? '',
              uri: p.uri,
              source: 'phone',
            });
            toast(`Video recorded & linked (${meta.fileName ?? 'clip'})`);
            sh.close();
          } else {
            await resetTimerIfIdle(t.session);
            if (p?.error) toast(p.error);
          }
        } else if (!mobile) {
          startTimerForVideo(t.session);
          sh.el.style.visibility = 'hidden';
          const meta = await recordVideo(t);
          sh.el.style.visibility = '';
          if (meta) { toast('Video recorded & linked'); sh.close(); }
          else await resetTimerIfIdle(t.session);
        }
      } finally {
        pickingBusy = false;
      }
    } else if (act === 'pick' && native) {
      if (pickingBusy) return;
      pickingBusy = true;
      try {
        const meta = await linkDcimVideo(t);
        if (meta) { toast(`Linked ${meta.fileName ?? 'video'}`); sh.close(); }
      } finally {
        pickingBusy = false;
      }
    } else if (el.closest('[data-vok]')) {
      sh.close();
    }
  });

  sh.body.addEventListener('change', (e) => {
    const inp = e.target as HTMLInputElement;
    if (inp.matches('[data-vsnd-prev]')) {
      previewAudioOn = inp.checked;
      const lbtn = sh.body.querySelector<HTMLButtonElement>('[data-slisten]');
      if (lbtn) lbtn.hidden = !previewAudioOn;
      if (stagePlaying && stageHasEmbeddedAudio) {
        const vid = sh.body.querySelector<HTMLVideoElement>('#vtlVid');
        if (vid) vid.muted = !previewAudioOn;
        stopPreviewAudio(false);
        return;
      }
      if (!previewAudioOn) {
        stopPreviewAudio(false);
      } else if (stagePlaying) {
        const vid = sh.body.querySelector<HTMLVideoElement>('#vtlVid');
        if (vid) syncStagePreviewAudio(vid, true);
      }
      return;
    }
    if (inp.matches('[data-vsnd-save]')) {
      saveWithSound = inp.checked;
      paintSelectionDomOnly();
      return;
    }
    if (inp.matches('[data-vallcams]')) {
      saveAllAngles = inp.checked;
      paintSelectionDomOnly();
    }
  });
  await closed;
}

/**
 * In-app camera: preview, countdown (time to step back to the bar), record, review, then link to the set.
 * Used as fallback on desktop browsers without native camera capture.
 */
export function recordVideo(t: VideoTarget): Promise<VideoMeta | null> {
  return new Promise((resolve) => {
    const ex = lifts.exOrStub(t.se.exId);
    const label = `${ex.name} · ${t.set.w != null ? fmtKg(t.set.w) : ''}${t.set.r != null ? ` × ${t.set.r}` : ''}`;
    const el = document.createElement('div');
    el.className = 'camera';
    el.innerHTML = `<video class="cam-v" autoplay muted playsinline></video>
      <div class="cam-top"><button class="cam-x" data-x aria-label="Close">✕</button><span>${esc(label)}</span><button class="cam-x" data-flip aria-label="Flip camera">⟲</button></div>
      <div class="cam-count" hidden></div>
      <div class="cam-msg" hidden></div>
      <div class="cam-bar"><button class="cam-rec" data-rec aria-label="Record"><i></i></button></div>
      <div class="cam-review" hidden><button class="btn" data-retake>Retake</button><button class="btn primary" data-save>Save to set</button></div>`;
    document.body.appendChild(el);
    const vid = el.querySelector<HTMLVideoElement>('.cam-v')!;
    const q = <T extends HTMLElement>(s: string): T => el.querySelector<T>(s)!;

    let stream: MediaStream | null = null;
    let rec: MediaRecorder | null = null;
    let chunks: Blob[] = [];
    let facing: 'environment' | 'user' = 'environment';
    let blob: Blob | null = null;
    let mime = '';
    let tick: ReturnType<typeof setInterval> | null = null;
    let stopTimer: ReturnType<typeof setTimeout> | null = null;
    let count: ReturnType<typeof setInterval> | null = null;
    let finished = false;

    const stopStream = (): void => { stream?.getTracks().forEach((x) => x.stop()); stream = null; };
    const end = (m: VideoMeta | null): void => {
      if (finished) return;
      finished = true;
      if (tick) clearInterval(tick);
      if (count) clearInterval(count);
      if (stopTimer) clearTimeout(stopTimer);
      stopStream();
      if (vid.src.startsWith('blob:')) URL.revokeObjectURL(vid.src);
      el.remove();
      resolve(m);
    };

    const msg = (m: string): void => { const b = q('.cam-msg'); b.textContent = m; b.hidden = !m; };

    const open = async (): Promise<void> => {
      stopStream();
      try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: facing, width: { ideal: 1280 }, height: { ideal: 720 } }, audio: false });
        vid.srcObject = stream;
        msg('');
      } catch {
        msg('Camera unavailable. Allow camera access, or use Select Video.');
      }
    };

    const startRecording = (): void => {
      if (!stream) return;
      mime = pickMime();
      chunks = [];
      rec = new MediaRecorder(stream, { ...(mime ? { mimeType: mime } : {}), videoBitsPerSecond: 3_000_000 });
      rec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
      rec.onstop = () => {
        blob = new Blob(chunks, { type: mime || 'video/mp4' });
        stopStream();
        vid.srcObject = null;
        vid.muted = false;
        vid.controls = true;
        vid.loop = true;
        vid.src = URL.createObjectURL(blob);
        void vid.play().catch(() => {});
        q('.cam-bar').hidden = true;
        q('.cam-review').hidden = false;
      };
      rec.start(1000);
      el.classList.add('recording');
      const t0 = Date.now();
      const clockEl = q('.cam-count');
      clockEl.hidden = false;
      clockEl.classList.add('rec');
      tick = setInterval(() => { const s = Math.floor((Date.now() - t0) / 1000); clockEl.textContent = `● ${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; }, 250);
      stopTimer = setTimeout(stopRecording, 120_000);
    };
    const stopRecording = (): void => {
      if (tick) clearInterval(tick);
      if (stopTimer) clearTimeout(stopTimer);
      el.classList.remove('recording');
      q('.cam-count').hidden = true;
      if (rec && rec.state !== 'inactive') rec.stop();
    };

    q('[data-rec]').addEventListener('click', () => {
      if (el.classList.contains('recording')) return stopRecording();
      if (count) return;
      const delay = liftSettings().videoDelay;
      if (!delay) return startRecording();
      let n = delay;
      const c = q('.cam-count');
      c.hidden = false;
      c.classList.remove('rec');
      c.textContent = String(n);
      count = setInterval(() => {
        n--;
        if (n <= 0) { clearInterval(count!); count = null; c.hidden = true; startRecording(); } else c.textContent = String(n);
      }, 1000);
    });
    q('[data-flip]').addEventListener('click', () => { if (!rec || rec.state === 'inactive') { facing = facing === 'environment' ? 'user' : 'environment'; void open(); } });
    q('[data-x]').addEventListener('click', async () => {
      if (blob && !(await confirmSheet('Discard this video?', '', 'Discard', true, 'Keep'))) return;
      end(null);
    });
    q('[data-retake]').addEventListener('click', () => {
      blob = null;
      if (vid.src.startsWith('blob:')) URL.revokeObjectURL(vid.src);
      vid.removeAttribute('src');
      vid.controls = false;
      vid.loop = false;
      vid.muted = true;
      q('.cam-bar').hidden = false;
      q('.cam-review').hidden = true;
      void open();
    });
    q('[data-save]').addEventListener('click', async () => {
      if (!blob) return;
      (q('[data-save]') as HTMLButtonElement).disabled = true;
      end(await storeBlobClip(t, blob, mime, formatPixelFilename(Date.now())));
    });

    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') msg('Recording isn’t supported here. Use Select Video.');
    else void open();
  });
}

let wbReplayTimer: ReturnType<typeof setTimeout> | null = null;
let lastWbReplayCtx: {
  meta: VideoMeta;
  exName: string;
  setLabel?: string;
  rate: number;
  expiresAtMs: number;
} | null = null;

const WB_SWITCH_GRACE_MS = 30_000;

/** Clear any active form replay overlay on the Gym Wallboard TV. */
export function closeWallboardReplay(): void {
  if (wbReplayTimer) { clearTimeout(wbReplayTimer); wbReplayTimer = null; }
  lastWbReplayCtx = null;
  setWallboardReplay(null);
  void wallboard.pushNow();
}

/** Cast a Gym-Cam clip onto the Fire TV Wallboard overlay for 2 auto-looped plays. */
export function castClipToWallboard(
  meta: VideoMeta,
  opts?: {
    rate?: number;
    exName?: string;
    setLabel?: string;
    trimStartSec?: number;
    trimEndSec?: number;
    viewIndex?: number;
    viewCount?: number;
  },
): boolean {
  const url = gymCam.resolveLanUrl(meta.lanUrl);
  if (!url) return false;
  const trimStartSec = Math.max(0, opts?.trimStartSec ?? meta.trimStartSec ?? 0);
  const trimEndSec = opts?.trimEndSec ?? meta.trimEndSec ?? (meta.durationSec ?? 0);
  const rate = opts?.rate && opts.rate > 0 ? opts.rate : 1;
  const rawSpan = trimEndSec > trimStartSec + 0.15 ? trimEndSec - trimStartSec : (meta.durationSec || 20);
  const durMs = Math.max(12_000, Math.min(180_000, Math.round(((rawSpan * 2) / rate) * 1000) + 4000));
  const title = opts?.exName || (meta.guest ? 'Guest Clip' : lifts.exOrStub(meta.exId).name);
  const subtitle = [opts?.setLabel, meta.camera].filter(Boolean).join(' · ');
  const now = Date.now();
  const expiresAtMs = now + durMs;
  lastWbReplayCtx = {
    meta,
    exName: title,
    ...(opts?.setLabel ? { setLabel: opts.setLabel } : {}),
    rate,
    expiresAtMs,
  };
  setWallboardReplay({
    id: meta.id,
    url,
    title,
    subtitle,
    camera: meta.camera || 'Gym Cam',
    rate,
    trimStartSec,
    trimEndSec,
    startedAtMs: now,
    expiresAtMs,
    ...(opts?.viewCount && opts.viewCount > 1 && opts?.viewIndex ? { viewIndex: opts.viewIndex, viewCount: opts.viewCount } : {}),
  });
  void wallboard.pushNow();
  if (wbReplayTimer) clearTimeout(wbReplayTimer);
  wbReplayTimer = setTimeout(() => {
    wbReplayTimer = null;
    setWallboardReplay(null);
    void wallboard.pushNow();
  }, durMs + 250);
  return true;
}

/** Cast two Gym-Cam clips side-by-side onto the 32" TV Wallboard for aligned comparison or frozen depth inspection. */
export function castCompareToWallboard(
  left: VideoMeta,
  right: VideoMeta,
  opts?: {
    rate?: number;
    exName?: string;
    leftSubtitle?: string;
    rightTitle?: string;
    rightSubtitle?: string;
    trimStartA?: number;
    trimEndA?: number;
    trimStartB?: number;
    trimEndB?: number;
    offsetSec?: number;
    anchorA?: number;
    anchorB?: number;
    paused?: boolean;
    refLinePct?: number | null;
    rev?: number;
    startedAtMs?: number;
    durMs?: number;
  },
): boolean {
  const urlA = gymCam.resolveLanUrl(left.lanUrl);
  const urlB = gymCam.resolveLanUrl(right.lanUrl);
  if (!urlA || !urlB) return false;
  const baseStartA = Math.max(0, opts?.trimStartA ?? left.trimStartSec ?? 0);
  const baseEndA = opts?.trimEndA ?? left.trimEndSec ?? (left.durationSec ?? 0);
  const baseStartB = Math.max(0, opts?.trimStartB ?? right.trimStartSec ?? 0);
  const baseEndB = opts?.trimEndB ?? right.trimEndSec ?? (right.durationSec ?? 0);
  const hasAnchors = opts?.anchorA != null && opts?.anchorB != null;
  const win = hasAnchors
    ? computeCompareSyncWindow({
        anchorA: opts!.anchorA!,
        anchorB: opts!.anchorB!,
        t0A: baseStartA,
        t1A: baseEndA,
        t0B: baseStartB,
        t1B: baseEndB,
      })
    : null;
  const trimStartA = win ? win.startA : baseStartA;
  const trimEndA = win ? win.endA : baseEndA;
  const trimStartB = win ? win.startB : baseStartB;
  const trimEndB = win ? win.endB : baseEndB;
  const offsetSec = win ? 0 : (opts?.offsetSec ?? 0);
  const rate = opts?.rate && opts.rate > 0 ? opts.rate : 1;
  const spanA = trimEndA > trimStartA + 0.15 ? trimEndA - trimStartA : (left.durationSec || 20);
  const spanB = trimEndB > trimStartB + 0.15 ? trimEndB - trimStartB : (right.durationSec || 20);
  const span = Math.max(spanA, spanB);
  const durMs = opts?.durMs ?? (opts?.paused
    ? 90_000
    : Math.max(12_000, Math.min(180_000, Math.round(((span * 2) / rate) * 1000) + 4000)));
  const title = opts?.exName || (left.guest ? 'Form Compare' : lifts.exOrStub(left.exId).name);
  const leftSub = opts?.leftSubtitle || `Current · ${new Date(left.fileMs ?? left.ms).toLocaleDateString([], { month: 'short', day: 'numeric' })}`;
  const rightTitle = opts?.rightTitle || 'PR';
  const rightSub = opts?.rightSubtitle || new Date(right.fileMs ?? right.ms).toLocaleDateString([], { month: 'short', day: 'numeric' });
  const now = Date.now();
  const startedAtMs = opts?.startedAtMs ?? now;
  const expiresAtMs = now + durMs;
  lastWbReplayCtx = null;
  setWallboardReplay({
    id: `cmp_${left.id}_${right.id}`,
    url: urlA,
    title,
    subtitle: leftSub,
    camera: left.camera || 'Current',
    rate,
    trimStartSec: trimStartA,
    trimEndSec: trimEndA,
    startedAtMs,
    expiresAtMs,
    compare: {
      url: urlB,
      title: rightTitle,
      subtitle: rightSub,
      camera: right.camera || 'PR',
      trimStartSec: trimStartB,
      trimEndSec: trimEndB,
      offsetSec,
      ...(opts?.anchorA != null ? { anchorA: roundMs(opts.anchorA) } : {}),
      ...(opts?.anchorB != null ? { anchorB: roundMs(opts.anchorB) } : {}),
      ...(opts?.paused != null ? { paused: opts.paused } : {}),
      ...(opts?.refLinePct !== undefined ? { refLinePct: opts.refLinePct } : {}),
      ...(opts?.rev != null ? { rev: opts.rev } : {}),
    },
  });
  void wallboard.pushNow();
  if (wbReplayTimer) clearTimeout(wbReplayTimer);
  wbReplayTimer = setTimeout(() => {
    wbReplayTimer = null;
    setWallboardReplay(null);
    void wallboard.pushNow();
  }, durMs + 250);
  return true;
}

/** Edge-to-edge form comparison player (over/under in portrait, side-by-side in landscape), click-to-play once (no looping), frame alignment, Lock Here sync, and live TV mirror. */
export async function openCompareVideoSheet(
  leftInit: VideoMeta,
  rightInit: VideoMeta,
  ctx?: { exName?: string; leftSubtitle?: string; rightBadge?: string; initialRepIdx?: number; initialRepKey?: string },
): Promise<void> {
  const ex = lifts.exOrStub(leftInit.exId);
  const exName = ctx?.exName || ex.name;
  const allOther = lifts.videosForExercise(leftInit.exId).filter((v) => !v.guest && v.id !== leftInit.id);
  const options = allOther.some((v) => v.id === rightInit.id) ? allOther : [rightInit, ...allOther];
  const prBest = findPrComparisonClip(lifts.finished(), lifts.videos, leftInit, undefined, ex, liftSettings().unit);

  const labelForVideo = (vm: VideoMeta, isLeft = false): { title: string; sub: string } => {
    const sess = lifts.sessions.get(vm.sessionId);
    const sSet = sess?.exs.flatMap((x) => x.sets).find((x) => x.id === vm.setId);
    const u = liftSettings().unit;
    const setStr = sSet
      ? (ex.type === 'time' ? `${sSet.r ?? 0}s` : `${sSet.w ? `${fmtKg(sSet.w, u)} ${u}` : ex.type === 'bodyweight' ? 'BW' : '–'} × ${sSet.r ?? 0}`)
      : '';
    const dateStr = new Date(vm.fileMs ?? vm.ms).toLocaleDateString([], { month: 'short', day: 'numeric', year: '2-digit' });
    if (isLeft) {
      const title = ctx?.leftSubtitle || (setStr ? `CURRENT · ${setStr}` : 'CURRENT');
      const dupDate = title.includes(dateStr);
      return {
        title,
        sub: [dupDate ? '' : dateStr, vm.camera ? shortCamLabel(vm.camera) : ''].filter(Boolean).join(' · '),
      };
    }
    const isTopPr = prBest && prBest.video.id === vm.id;
    const tag = isTopPr ? prBest.rmLabel : (ctx?.rightBadge && vm.id === rightInit.id ? ctx.rightBadge : 'PRIOR');
    const title = `${tag}${setStr ? ` · ${setStr}` : ''}`;
    const dupDate = title.includes(dateStr);
    return {
      title,
      sub: [dupDate ? '' : dateStr, vm.camera ? shortCamLabel(vm.camera) : ''].filter(Boolean).join(' · '),
    };
  };

  let rightMeta = rightInit;
  let focus: CompareFocus = 'left';
  let speed = 1;
  let hasAnchor = false;
  let anchorA = Math.max(0, leftInit.trimStartSec ?? 0);
  let anchorB = Math.max(0, rightInit.trimStartSec ?? 0);
  let repEndA: number | null = null;
  let repEndB: number | null = null;
  let activeRepKey: string | null = null;
  let pendingInitRepKey: string | null = ctx?.initialRepKey
    ? ctx.initialRepKey
    : (ctx?.initialRepIdx != null && Number.isFinite(ctx.initialRepIdx) ? String(Math.max(0, Math.round(ctx.initialRepIdx))) : null);
  let autoSyncedFirstRep = false;
  let metaLoadedA = false;
  let metaLoadedB = false;
  let refLineOn = false;
  let refLinePct = 55;
  let tvLive = false;
  let tvRev = 0;
  let tvStartedAtMs = Date.now();
  let rafId = 0;
  let wantDualPlay = false;
  let dualPlayGen = 0;
  let lastDriftNudgeMs = 0;
  let draggingLine = false;
  let suppressPaneClickUntil = 0;
  let tvDragPushMs = 0;
  let closed = false;
  const objUrls: string[] = [];

  const resolvePlayUrl = async (vm: VideoMeta): Promise<string> => {
    const mem = sessionFiles.get(vm.id) ?? (vm.linkOnly ? null : await lifts.videoBlob(vm.id));
    if (mem) {
      const u = URL.createObjectURL(mem);
      objUrls.push(u);
      return u;
    }
    if (isNative() && vm.uri?.startsWith('content://')) {
      const nat = await getPlayableNativeVideoUrl(vm.uri, vm.mime);
      if (nat) return nat;
    }
    if (vm.lanUrl) {
      const absUrl = gymCam.resolveLanUrl(vm.lanUrl);
      if (isNative() && absUrl) {
        const nat = await getPlayableNativeVideoUrl(absUrl, vm.mime || 'video/mp4');
        if (nat) return nat;
      }
      return absUrl;
    }
    return '';
  };

  const leftInfo = labelForVideo(leftInit, true);
  const rightInfo = labelForVideo(rightMeta, false);
  const canTvCast = (): boolean => !!(gymCam.online && leftInit.lanUrl && rightMeta.lanUrl);
  const pathOffered = offerBarPath(leftInit) || options.some((v) => offerBarPath(v));
  let pathA: BarPathController | null = null;
  let pathB: BarPathController | null = null;

  const isLandscapeCompare = (): boolean =>
    typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      ? window.matchMedia('(orientation: landscape) and (min-width: 600px)').matches
      : false;

  let onViewportResize = () => {};

  const sh = openSheet(
    `<div class="cmp-topbar">
       <h3 class="cmp-title">${esc(exName)}</h3>
       <div class="cmp-tools">
         ${pathOffered ? '<button class="vp-pill" type="button" id="cmpPathBtn" data-cmp="path" aria-pressed="false" title="Bar path overlay">〰 Path</button>' : ''}
         <button class="vp-pill" type="button" id="cmpLineBtn" data-cmp="line">📏 Line</button>
         <button class="vp-pill" type="button" id="cmpTvBtn" data-cmp="tv"${canTvCast() ? '' : ' hidden'}>📺 TV</button>
         <button class="cmp-close-btn" type="button" data-ok aria-label="Close compare">✕</button>
       </div>
     </div>
     <div class="cmp-stage">
       <div class="cmp-pane focus-active" id="cmpPaneA">
         <div class="cmp-vidwrap" data-cpane="left">
           <video id="cmpVidA" playsinline muted preload="auto"></video>
           <div class="cmp-hud">
             <span class="cmp-tag"><b>${esc(leftInfo.title)}</b><small>${esc(leftInfo.sub)}</small></span>
             <span class="cmp-time" id="cmpTimeA">0:00.00</span>
           </div>
           <div class="cmp-play-overlay" id="cmpOverlayA" aria-hidden="true"><span>▶</span></div>
           <div class="cmp-refline" id="cmpRefA" hidden style="top:55%"><i class="cmp-ref-tab"></i></div>
         </div>
         <div class="cmp-scrub"><input class="cmp-range" id="cmpRangeA" type="range" min="0" max="10" step="0.01" value="0" aria-label="Top clip frame scrub"></div>
       </div>
       <div class="cmp-pane" id="cmpPaneB">
         <div class="cmp-vidwrap" data-cpane="right">
           <video id="cmpVidB" playsinline muted preload="auto"></video>
           <div class="cmp-hud">
             <span class="cmp-tag pr">
               ${options.length > 1
                 ? `<select id="cmpRightSel" class="cmp-tag-sel" aria-label="Compare clip">${options.map((v) => {
                     const lbl = labelForVideo(v, false);
                     return `<option value="${esc(v.id)}"${v.id === rightMeta.id ? ' selected' : ''}>${esc(lbl.title)}</option>`;
                   }).join('')}</select>`
                 : `<b id="cmpLblBT">${esc(rightInfo.title)}</b>`}
               <small id="cmpLblBS">${esc(rightInfo.sub)}</small>
             </span>
             <span class="cmp-time" id="cmpTimeB">0:00.00</span>
           </div>
           <div class="cmp-play-overlay" id="cmpOverlayB" aria-hidden="true"><span>▶</span></div>
           <div class="cmp-refline" id="cmpRefB" hidden style="top:55%"><i class="cmp-ref-tab"></i></div>
         </div>
         <div class="cmp-scrub"><input class="cmp-range" id="cmpRangeB" type="range" min="0" max="10" step="0.01" value="0" aria-label="Bottom clip frame scrub"></div>
       </div>
     </div>
     <div class="cmp-dock">
       <div class="cmp-rep-jump" id="cmpRepRow" hidden></div>
       <div class="cmp-controls-grid">
         <div class="cmp-focus-bar">
           <button class="cmp-fbtn on" type="button" id="cmpFocusL" data-cfocus="left">Top</button>
           <button class="cmp-fbtn" type="button" id="cmpFocusR" data-cfocus="right">Bottom</button>
           <button class="cmp-fbtn lock" type="button" id="cmpFocusLock" data-cfocus="both">🔒 Lock</button>
         </div>
         <div class="vp-step-row">
           <button class="vp-btn step" type="button" data-cstep="-5">−5f</button>
           <button class="vp-btn step" type="button" data-cstep="-1">−1f</button>
           <button class="vp-btn play" type="button" id="cmpPlayBtn" data-cmp="play">▶</button>
           <button class="vp-btn step" type="button" data-cstep="1">+1f</button>
           <button class="vp-btn step" type="button" data-cstep="5">+5f</button>
         </div>
         <div class="vp-sub-bar">
           <div class="vp-speeds">
             <button class="vp-spd" type="button" data-cspeed="0.25">0.25×</button>
             <button class="vp-spd" type="button" data-cspeed="0.5">0.5×</button>
             <button class="vp-spd on" type="button" data-cspeed="1">1×</button>
           </div>
           <span class="cmp-status" id="cmpStatus">Tap video to play</span>
           <button class="vp-qbtn" type="button" id="cmpResetBtn" data-cmp="restart">↺ Start</button>
         </div>
       </div>
     </div>`,
    {
      full: true,
      cls: 'cmp-sheet',
      modalCls: 'cmp-modal',
      onClose: () => {
        closed = true;
        wantDualPlay = false;
        dualPlayGen++;
        if (typeof window !== 'undefined') window.removeEventListener('resize', onViewportResize);
        pathA?.destroy();
        pathB?.destroy();
        if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
        for (const idSel of ['#cmpVidA', '#cmpVidB']) {
          const v = sh.body.querySelector<HTMLVideoElement>(idSel);
          if (v) {
            try { v.pause(); } catch { /* ignore */ }
            v.removeAttribute('src');
            try { v.load(); } catch { /* ignore */ }
          }
        }
        for (const u of objUrls) URL.revokeObjectURL(u);
      },
    },
  );

  const vidA = sh.body.querySelector<HTMLVideoElement>('#cmpVidA')!;
  const vidB = sh.body.querySelector<HTMLVideoElement>('#cmpVidB')!;
  const paneA = sh.body.querySelector<HTMLElement>('#cmpPaneA')!;
  const paneB = sh.body.querySelector<HTMLElement>('#cmpPaneB')!;
  const rangeA = sh.body.querySelector<HTMLInputElement>('#cmpRangeA')!;
  const rangeB = sh.body.querySelector<HTMLInputElement>('#cmpRangeB')!;
  const timeAEl = sh.body.querySelector<HTMLElement>('#cmpTimeA')!;
  const timeBEl = sh.body.querySelector<HTMLElement>('#cmpTimeB')!;
  const statusEl = sh.body.querySelector<HTMLElement>('#cmpStatus')!;
  const playBtn = sh.body.querySelector<HTMLButtonElement>('#cmpPlayBtn')!;
  const lineBtn = sh.body.querySelector<HTMLButtonElement>('#cmpLineBtn')!;
  const tvBtn = sh.body.querySelector<HTMLButtonElement>('#cmpTvBtn');
  const focusLBtn = sh.body.querySelector<HTMLButtonElement>('#cmpFocusL')!;
  const focusRBtn = sh.body.querySelector<HTMLButtonElement>('#cmpFocusR')!;
  const focusLockBtn = sh.body.querySelector<HTMLButtonElement>('#cmpFocusLock')!;
  const resetBtn = sh.body.querySelector<HTMLButtonElement>('#cmpResetBtn')!;
  const refA = sh.body.querySelector<HTMLElement>('#cmpRefA')!;
  const refB = sh.body.querySelector<HTMLElement>('#cmpRefB')!;
  const repRowEl = sh.body.querySelector<HTMLElement>('#cmpRepRow')!;
  const pathBtn = sh.body.querySelector<HTMLButtonElement>('#cmpPathBtn');
  const rightSel = sh.body.querySelector<HTMLSelectElement>('#cmpRightSel');

  // Ensure tapping the inline clip selector never triggers click-to-play on the video behind it.
  rightSel?.addEventListener('pointerdown', (ev) => ev.stopPropagation());
  rightSel?.addEventListener('click', (ev) => ev.stopPropagation());

  const latestMeta = (vm: VideoMeta): VideoMeta => lifts.videos.get(vm.id) ?? vm;
  const repsOf = (vm: VideoMeta) => latestMeta(vm).analytics?.reps ?? [];

  const syncCmpPath = (): void => {
    if (!pathBtn || closed) return;
    const on = !!pathA?.state.on;
    const busy = !!(pathA?.state.busy || pathB?.state.busy);
    pathBtn.classList.toggle('on', on);
    pathBtn.classList.toggle('busy', busy);
    pathBtn.setAttribute('aria-pressed', on ? 'true' : 'false');
    // A fresh RackEngine analysis can add reps to a clip that had none — keep REP SYNC in step.
    if (on && !busy) renderRepJumpBar();
  };
  pathA = new BarPathController(vidA, { label: 'Top', quietStart: true, onChange: syncCmpPath });
  pathB = new BarPathController(vidB, { label: 'Bottom', quietStart: true, onChange: syncCmpPath });

  const durOf = (v: HTMLVideoElement, fallback?: number): number => (Number.isFinite(v.duration) && v.duration > 0 ? v.duration : Math.max(0, fallback ?? 0));
  const t0A = (): number => Math.max(0, leftInit.trimStartSec ?? 0);
  const t1A = (): number => {
    const d = durOf(vidA, leftInit.durationSec);
    const te = leftInit.trimEndSec;
    return te != null && te > t0A() + 0.05 ? Math.min(d > 0 ? d : te, te) : d;
  };
  const t0B = (): number => Math.max(0, rightMeta.trimStartSec ?? 0);
  const t1B = (): number => {
    const d = durOf(vidB, rightMeta.durationSec);
    const te = rightMeta.trimEndSec;
    return te != null && te > t0B() + 0.05 ? Math.min(d > 0 ? d : te, te) : d;
  };
  const stopEndA = (): number => (repEndA != null ? Math.min(t1A() || repEndA, repEndA) : t1A());
  const stopEndB = (): number => (repEndB != null ? Math.min(t1B() || repEndB, repEndB) : t1B());
  const isAtEnd = (v: HTMLVideoElement, endSec: number): boolean =>
    endSec > 0.1 && (v.ended || (v.currentTime || 0) >= endSec - 0.08);

  const renderRepJumpBar = (): void => {
    const rA = repsOf(leftInit);
    const rB = repsOf(rightMeta);
    const maxN = Math.max(rA.length, rB.length);
    if (maxN < 1) {
      repRowEl.hidden = true;
      repRowEl.innerHTML = '';
      return;
    }
    const pills: string[] = [
      `<button class="cmp-rp${activeRepKey === 'full' ? ' on' : ''}" type="button" data-crep="full">Full</button>`,
    ];
    for (let i = 0; i < maxN; i++) {
      const k = String(i);
      const isLast = i === maxN - 1 && maxN >= 2 && rA.length === rB.length;
      pills.push(`<button class="cmp-rp${activeRepKey === k ? ' on' : ''}" type="button" data-crep="${k}">R${i + 1}${isLast ? ' ★' : ''}</button>`);
    }
    if (rA.length >= 2 && rB.length >= 2 && rA.length !== rB.length) {
      pills.push(`<button class="cmp-rp${activeRepKey === 'last' ? ' on' : ''}" type="button" data-crep="last">Last ↔ Last</button>`);
    }
    repRowEl.innerHTML = `<span class="cmp-rp-lbl">REP</span><div class="cmp-rp-list">${pills.join('')}</div>`;
    repRowEl.hidden = false;
  };

  const jumpToRepSync = (key: string, pushTv = true): void => {
    const rA = repsOf(leftInit);
    const rB = repsOf(rightMeta);
    if (key !== 'full' && !rA.length && !rB.length) return;
    pauseAll();
    const dA = durOf(vidA, leftInit.durationSec);
    const dB = durOf(vidB, rightMeta.durationSec);
    const win = resolveCompareRepWindow({
      repsA: rA,
      repsB: rB,
      key,
      trimStartA: t0A(),
      trimEndA: t1A() || dA,
      trimStartB: t0B(),
      trimEndB: t1B() || dB,
    });
    if (dA > 0) vidA.currentTime = roundMs(win.a.startSec);
    if (dB > 0) vidB.currentTime = roundMs(win.b.startSec);
    anchorA = roundMs(win.a.startSec);
    anchorB = roundMs(win.b.startSec);
    repEndA = win.a.endSec;
    repEndB = win.b.endSec;
    hasAnchor = true;
    focus = 'both';
    activeRepKey = win.key;
    renderRepJumpBar();
    syncUi();
    if (win.key === 'full') {
      statusEl.textContent = 'Full set · tap video to play';
    } else if (win.a.rep && win.b.rep) {
      const diff = win.a.rep.upSec - win.b.rep.upSec;
      const lbl = win.key === 'last' ? `R${win.a.rep.n} vs R${win.b.rep.n}` : `R${(Number(win.key) || 0) + 1}`;
      statusEl.textContent = `${lbl} (1 rep) · ${win.a.rep.upSec.toFixed(2)}s vs ${win.b.rep.upSec.toFixed(2)}s (${diff > 0 ? '+' : ''}${diff.toFixed(2)}s)`;
    }
    if (pushTv && tvLive) pushTvState(true);
  };

  const isFocusedPlaying = (): boolean => {
    if (focus === 'left') return !vidA.paused;
    if (focus === 'right') return !vidB.paused;
    return wantDualPlay || !vidA.paused || !vidB.paused;
  };

  const syncTimeAndRange = (): void => {
    const curA = vidA.currentTime || 0;
    const curB = vidB.currentTime || 0;
    const dA = durOf(vidA, leftInit.durationSec);
    const dB = durOf(vidB, rightMeta.durationSec);
    if (dA > 0 && Number(rangeA.max) !== roundMs(dA)) rangeA.max = String(roundMs(dA));
    if (dB > 0 && Number(rangeB.max) !== roundMs(dB)) rangeB.max = String(roundMs(dB));
    rangeA.value = String(clamp(roundMs(curA), 0, Math.max(0.01, Number(rangeA.max) || 10)));
    rangeB.value = String(clamp(roundMs(curB), 0, Math.max(0.01, Number(rangeB.max) || 10)));
    timeAEl.textContent = fmtPreciseTime(curA);
    timeBEl.textContent = fmtPreciseTime(curB);
  };

  const syncOrientationLabels = (): void => {
    const land = isLandscapeCompare();
    focusLBtn.textContent = land ? 'Left' : 'Top';
    focusRBtn.textContent = land ? 'Right' : 'Bottom';
  };

  const syncUi = (): void => {
    paneA.classList.toggle('focus-active', focus === 'left' || focus === 'both');
    paneB.classList.toggle('focus-active', focus === 'right' || focus === 'both');
    paneA.classList.toggle('focus-locked', focus === 'both');
    paneB.classList.toggle('focus-locked', focus === 'both');
    paneA.classList.toggle('playing', !vidA.paused);
    paneB.classList.toggle('playing', !vidB.paused);
    syncOrientationLabels();
    focusLBtn.classList.toggle('on', focus === 'left');
    focusRBtn.classList.toggle('on', focus === 'right');
    focusLockBtn.classList.toggle('on', focus === 'both');
    focusLockBtn.textContent = focus === 'both' ? '🔒 Locked' : '🔒 Lock';
    playBtn.textContent = isFocusedPlaying() ? '⏸' : '▶';
    resetBtn.textContent = hasAnchor ? '↺ Sync' : '↺ Start';
    lineBtn.classList.toggle('on', refLineOn);
    refA.hidden = !refLineOn;
    refB.hidden = !refLineOn;
    refA.style.top = `${refLinePct}%`;
    refB.style.top = `${refLinePct}%`;
    if (tvBtn) {
      tvBtn.classList.toggle('on', tvLive);
      tvBtn.textContent = tvLive ? '📺 Live' : '📺 TV';
      tvBtn.hidden = !canTvCast();
    }
    statusEl.textContent = focus === 'both' && hasAnchor
      ? `Locked · ${fmtPreciseTime(anchorA)} ↔ ${fmtPreciseTime(anchorB)}`
      : 'Tap video to play';
    syncTimeAndRange();
  };

  onViewportResize = () => { if (!closed) syncOrientationLabels(); };
  if (typeof window !== 'undefined') window.addEventListener('resize', onViewportResize);

  const pushTvState = (forceRev = true): void => {
    if (!tvLive || !canTvCast()) return;
    if (forceRev) tvRev += 1;
    const paused = focus === 'both' ? (vidA.paused && vidB.paused) : true;
    const lInfo = labelForVideo(leftInit, true);
    const rInfo = labelForVideo(rightMeta, false);
    const curA = roundMs(vidA.currentTime || t0A());
    const curB = roundMs(vidB.currentTime || t0B());
    castCompareToWallboard(leftInit, rightMeta, {
      rate: speed,
      exName,
      leftSubtitle: lInfo.title,
      rightTitle: rInfo.title,
      rightSubtitle: rInfo.sub,
      trimStartA: t0A(),
      trimEndA: stopEndA(),
      trimStartB: t0B(),
      trimEndB: stopEndB(),
      anchorA: paused ? curA : (hasAnchor ? anchorA : curA),
      anchorB: paused ? curB : (hasAnchor ? anchorB : curB),
      paused,
      refLinePct: refLineOn ? Math.round(refLinePct * 10) / 10 : null,
      rev: tvRev,
      startedAtMs: tvStartedAtMs,
    });
  };

  const stopRaf = (): void => {
    if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
  };

  const pauseAll = (): void => {
    dualPlayGen++;
    wantDualPlay = false;
    vidA.pause();
    vidB.pause();
    vidA.playbackRate = speed;
    vidB.playbackRate = speed;
    stopRaf();
    syncUi();
  };

  const startRaf = (): void => {
    if (rafId || closed) return;
    const tick = (): void => {
      rafId = 0;
      if (closed) return;
      if (focus === 'both' && (!vidA.paused || !vidB.paused)) {
        const eA = stopEndA();
        const eB = stopEndB();
        const hasRepCap = repEndA != null || repEndB != null;
        if (hasRepCap) {
          // Strict 1-rep mode: each pane freezes cleanly on its own rep finish without bleeding into Rep N+1.
          if (!vidA.paused && eA > 0.1 && vidA.currentTime >= eA - 0.04) {
            vidA.pause();
            vidA.currentTime = roundMs(eA);
            vidA.playbackRate = speed;
            vidB.playbackRate = speed;
          }
          if (!vidB.paused && eB > 0.1 && vidB.currentTime >= eB - 0.04) {
            vidB.pause();
            vidB.currentTime = roundMs(eB);
            vidB.playbackRate = speed;
            vidA.playbackRate = speed;
          }
          if (vidA.paused && vidB.paused) {
            pauseAll();
            if (tvLive) pushTvState(true);
            return;
          }
        } else if ((eA > 0.1 && vidA.currentTime >= eA - 0.04) || (eB > 0.1 && vidB.currentTime >= eB - 0.04)) {
          // Full-set mode: stop cleanly at end — never loop.
          pauseAll();
          if (tvLive) pushTvState(true);
          return;
        }
        const dB = durOf(vidB, rightMeta.durationSec);
        if (!vidA.paused && !vidB.paused && dB > 0 && !vidA.seeking && !vidB.seeking) {
          const drift = (vidB.currentTime - anchorB) - (vidA.currentTime - anchorA);
          const nowMs = performance.now();
          if (Math.abs(drift) > 0.35 && nowMs - lastDriftNudgeMs > 600) {
            vidB.currentTime = clamp(anchorB + (vidA.currentTime - anchorA), 0, Math.max(0, dB - 0.04));
            vidB.playbackRate = speed;
            lastDriftNudgeMs = nowMs;
          } else if (Math.abs(drift) > 0.05) {
            // Smooth rate micro-trim keeps clips locked without keyframe seek stutter.
            vidB.playbackRate = clamp(speed * (drift > 0 ? 0.94 : 1.06), 0.2, 2.0);
          } else if (Math.abs(vidB.playbackRate - speed) > 0.005) {
            vidB.playbackRate = speed;
          }
        }
      } else {
        if (focus === 'left' && !vidA.paused) {
          const eA = stopEndA();
          if (eA > 0.1 && vidA.currentTime >= eA - 0.04) {
            pauseAll();
            return;
          }
        }
        if (focus === 'right' && !vidB.paused) {
          const eB = stopEndB();
          if (eB > 0.1 && vidB.currentTime >= eB - 0.04) {
            pauseAll();
            return;
          }
        }
      }
      syncTimeAndRange();
      if (!vidA.paused || !vidB.paused) {
        rafId = requestAnimationFrame(tick);
      }
    };
    rafId = requestAnimationFrame(tick);
  };

  const tryStartBothWhenReady = (gen: number): void => {
    if (closed || !wantDualPlay || focus !== 'both' || gen !== dualPlayGen) return;
    if (vidA.readyState < 2 || vidB.readyState < 2) {
      if (!vidA.paused) vidA.pause();
      if (!vidB.paused) vidB.pause();
      syncUi();
      return;
    }
    const dB = durOf(vidB, rightMeta.durationSec);
    if (dB > 0) {
      const drift = (vidB.currentTime - anchorB) - (vidA.currentTime - anchorA);
      if (Math.abs(drift) > 0.06) {
        vidB.currentTime = clamp(anchorB + (vidA.currentTime - anchorA), 0, Math.max(0, dB - 0.04));
      }
    }
    vidA.playbackRate = speed;
    vidB.playbackRate = speed;
    lastDriftNudgeMs = performance.now();
    void Promise.all([vidA.play(), vidB.play()]).catch(() => {
      if (!closed && gen === dualPlayGen && vidA.paused && vidB.paused) pauseAll();
    });
    startRaf();
    syncUi();
  };

  const playFocused = (): void => {
    vidA.playbackRate = speed;
    vidB.playbackRate = speed;
    if (focus === 'left') {
      dualPlayGen++;
      wantDualPlay = false;
      vidB.pause();
      const eA = stopEndA();
      if (isAtEnd(vidA, eA)) {
        const dA = durOf(vidA, leftInit.durationSec);
        const startA = repEndA != null && hasAnchor ? anchorA : t0A();
        if (dA > 0) vidA.currentTime = clamp(startA, 0, Math.max(0, dA - 0.04));
      }
      void vidA.play().catch(() => {});
      startRaf();
      syncUi();
    } else if (focus === 'right') {
      dualPlayGen++;
      wantDualPlay = false;
      vidA.pause();
      const eB = stopEndB();
      if (isAtEnd(vidB, eB)) {
        const dB = durOf(vidB, rightMeta.durationSec);
        const startB = repEndB != null && hasAnchor ? anchorB : t0B();
        if (dB > 0) vidB.currentTime = clamp(startB, 0, Math.max(0, dB - 0.04));
      }
      void vidB.play().catch(() => {});
      startRaf();
      syncUi();
    } else {
      const dA = durOf(vidA, leftInit.durationSec);
      const dB = durOf(vidB, rightMeta.durationSec);
      const eA = stopEndA();
      const eB = stopEndB();
      if (isAtEnd(vidA, eA) || isAtEnd(vidB, eB)) {
        const startA = hasAnchor ? anchorA : t0A();
        const startB = hasAnchor ? anchorB : t0B();
        if (dA > 0) vidA.currentTime = clamp(startA, 0, Math.max(0, dA - 0.04));
        if (dB > 0) vidB.currentTime = clamp(startB, 0, Math.max(0, dB - 0.04));
      }
      const gen = ++dualPlayGen;
      wantDualPlay = true;
      tryStartBothWhenReady(gen);
    }
  };

  const setFocus = (next: CompareFocus): void => {
    pauseAll();
    if (next === 'both') {
      anchorA = roundMs(vidA.currentTime || t0A());
      anchorB = roundMs(vidB.currentTime || t0B());
      hasAnchor = true;
    }
    focus = next;
    syncUi();
    if (tvLive) pushTvState(true);
  };

  const maybeInitialRepAlign = (): void => {
    if (!metaLoadedA || !metaLoadedB) return;
    if (pendingInitRepKey != null) {
      const k = pendingInitRepKey;
      pendingInitRepKey = null;
      autoSyncedFirstRep = true;
      jumpToRepSync(k, false);
      return;
    }
    if (!autoSyncedFirstRep && !hasAnchor && repsOf(leftInit).length > 0 && repsOf(rightMeta).length > 0) {
      autoSyncedFirstRep = true;
      jumpToRepSync('0', false);
    }
  };

  vidA.addEventListener('play', () => { syncUi(); startRaf(); });
  vidA.addEventListener('pause', syncUi);
  vidA.addEventListener('ended', () => { if (!closed) { pauseAll(); if (tvLive) pushTvState(true); } });
  vidB.addEventListener('play', () => { syncUi(); startRaf(); });
  vidB.addEventListener('pause', syncUi);
  vidB.addEventListener('ended', () => { if (!closed) { pauseAll(); if (tvLive) pushTvState(true); } });
  vidA.addEventListener('waiting', () => {
    if (!closed && wantDualPlay && focus === 'both' && !vidB.paused) vidB.pause();
  });
  vidB.addEventListener('waiting', () => {
    if (!closed && wantDualPlay && focus === 'both' && !vidA.paused) vidA.pause();
  });
  for (const evName of ['loadeddata', 'canplay', 'canplaythrough'] as const) {
    vidA.addEventListener(evName, () => {
      if (!closed && wantDualPlay && focus === 'both') tryStartBothWhenReady(dualPlayGen);
    });
    vidB.addEventListener(evName, () => {
      if (!closed && wantDualPlay && focus === 'both') tryStartBothWhenReady(dualPlayGen);
    });
  }
  vidA.addEventListener('timeupdate', syncTimeAndRange);
  vidB.addEventListener('timeupdate', syncTimeAndRange);
  vidA.addEventListener('loadedmetadata', () => {
    vidA.pause();
    metaLoadedA = true;
    const dA = durOf(vidA, leftInit.durationSec);
    if (dA > 0) rangeA.max = String(roundMs(dA));
    const initA = clamp(t0A(), 0, Math.max(0, dA - 0.04));
    if (dA > 0) vidA.currentTime = initA;
    if (!hasAnchor) anchorA = roundMs(initA);
    maybeInitialRepAlign();
    syncUi();
  });
  vidB.addEventListener('loadedmetadata', () => {
    vidB.pause();
    metaLoadedB = true;
    const dB = durOf(vidB, rightMeta.durationSec);
    if (dB > 0) rangeB.max = String(roundMs(dB));
    const initB = clamp(t0B(), 0, Math.max(0, dB - 0.04));
    if (dB > 0) vidB.currentTime = initB;
    if (!hasAnchor) anchorB = roundMs(initB);
    maybeInitialRepAlign();
    syncUi();
  });

  renderRepJumpBar();
  if (gymCam.online && (!repsOf(leftInit).length || !repsOf(rightMeta).length)) {
    const needNames = [leftInit.fileName || '', rightMeta.fileName || ''].filter(Boolean);
    if (needNames.length) {
      void gymCam.syncClipAnalytics({ fileNames: needNames, includeLegacyPromoted: false, force: true }).then(() => {
        if (closed) return;
        renderRepJumpBar();
        pathA?.refreshReps();
        pathB?.refreshReps();
      });
    }
  }

  const loadBoth = async (reloadA = true): Promise<void> => {
    const [urlA, urlB] = await Promise.all([
      reloadA ? resolvePlayUrl(leftInit) : Promise.resolve(vidA.src),
      resolvePlayUrl(rightMeta),
    ]);
    if (closed) return;
    if (reloadA && urlA) {
      vidA.src = urlA;
      vidA.load();
    }
    if (urlB) {
      vidB.src = urlB;
      vidB.load();
    } else {
      toast('Comparison clip needs Gym Wi-Fi or local file');
    }
    syncUi();
  };
  void loadBoth(true);

  rangeA.addEventListener('input', () => {
    dualPlayGen++;
    wantDualPlay = false;
    vidA.pause();
    vidB.pause();
    stopRaf();
    focus = 'left';
    activeRepKey = null;
    repEndA = null;
    repEndB = null;
    const dA = durOf(vidA, leftInit.durationSec);
    const tgt = clamp(Number(rangeA.value) || 0, 0, Math.max(0, dA - 0.02));
    if (dA > 0) vidA.currentTime = tgt;
    timeAEl.textContent = fmtPreciseTime(tgt);
    paneA.classList.add('focus-active');
    paneA.classList.remove('focus-locked', 'playing');
    paneB.classList.remove('focus-active', 'focus-locked', 'playing');
    focusLBtn.classList.add('on');
    focusRBtn.classList.remove('on');
    focusLockBtn.classList.remove('on');
    focusLockBtn.textContent = '🔒 Lock';
    playBtn.textContent = '▶';
  });
  rangeA.addEventListener('change', () => {
    syncUi();
    if (tvLive) pushTvState(true);
  });

  rangeB.addEventListener('input', () => {
    dualPlayGen++;
    wantDualPlay = false;
    vidA.pause();
    vidB.pause();
    stopRaf();
    focus = 'right';
    activeRepKey = null;
    repEndA = null;
    repEndB = null;
    const dB = durOf(vidB, rightMeta.durationSec);
    const tgt = clamp(Number(rangeB.value) || 0, 0, Math.max(0, dB - 0.02));
    if (dB > 0) vidB.currentTime = tgt;
    timeBEl.textContent = fmtPreciseTime(tgt);
    paneB.classList.add('focus-active');
    paneB.classList.remove('focus-locked', 'playing');
    paneA.classList.remove('focus-active', 'focus-locked', 'playing');
    focusRBtn.classList.add('on');
    focusLBtn.classList.remove('on');
    focusLockBtn.classList.remove('on');
    focusLockBtn.textContent = '🔒 Lock';
    playBtn.textContent = '▶';
  });
  rangeB.addEventListener('change', () => {
    syncUi();
    if (tvLive) pushTvState(true);
  });

  for (const lineEl of [refA, refB]) {
    lineEl.addEventListener('pointerdown', (ev) => {
      if (!refLineOn) return;
      ev.preventDefault();
      ev.stopPropagation();
      draggingLine = true;
      lineEl.setPointerCapture(ev.pointerId);
    });
    lineEl.addEventListener('pointermove', (ev) => {
      if (!draggingLine) return;
      const wrap = lineEl.parentElement;
      if (!wrap) return;
      const rect = wrap.getBoundingClientRect();
      if (rect.height <= 0) return;
      refLinePct = clamp(((ev.clientY - rect.top) / rect.height) * 100, 8, 92);
      refA.style.top = `${refLinePct}%`;
      refB.style.top = `${refLinePct}%`;
      const now = Date.now();
      if (tvLive && now - tvDragPushMs >= 160) {
        tvDragPushMs = now;
        pushTvState(true);
      }
    });
    const finishLineDrag = (ev: PointerEvent): void => {
      if (!draggingLine) return;
      draggingLine = false;
      suppressPaneClickUntil = Date.now() + 250;
      try { lineEl.releasePointerCapture(ev.pointerId); } catch { /* ignore */ }
      if (tvLive) pushTvState(true);
    };
    lineEl.addEventListener('pointerup', finishLineDrag);
    lineEl.addEventListener('pointercancel', finishLineDrag);
  }

  rightSel?.addEventListener('change', (ev) => {
    const nextId = (ev.target as HTMLSelectElement).value;
    const found = options.find((x) => x.id === nextId);
    if (!found) return;
    pauseAll();
    rightMeta = found;
    hasAnchor = false;
    autoSyncedFirstRep = false;
    activeRepKey = null;
    repEndA = null;
    repEndB = null;
    metaLoadedB = false;
    focus = 'right';
    anchorB = t0B();
    tvStartedAtMs = Date.now();
    const info = labelForVideo(rightMeta, false);
    const lblT = sh.body.querySelector('#cmpLblBT');
    const lblS = sh.body.querySelector('#cmpLblBS');
    if (lblT) lblT.textContent = info.title;
    if (lblS) lblS.textContent = info.sub;
    renderRepJumpBar();
    pathB?.setClip(rightMeta);
    void loadBoth(false);
    if (tvLive) pushTvState(true);
  });

  sh.body.addEventListener('click', (ev) => {
    const el = ev.target as HTMLElement;
    if (el.closest('[data-ok]')) {
      sh.close();
      return;
    }
    if (el.closest('.cmp-scrub') || el.closest('select')) return;
    const crep = el.closest<HTMLElement>('[data-crep]')?.dataset.crep;
    if (crep != null) {
      jumpToRepSync(crep, true);
      return;
    }
    // Click directly on a video pane -> click-to-play / pause (never loops)
    const cpaneEl = el.closest<HTMLElement>('[data-cpane]');
    if (cpaneEl) {
      if (Date.now() < suppressPaneClickUntil || el.closest('.cmp-refline')) return;
      const clicked = cpaneEl.dataset.cpane as 'left' | 'right';
      if (focus === 'both') {
        if (isFocusedPlaying()) pauseAll();
        else playFocused();
      } else if (focus === clicked) {
        if (isFocusedPlaying()) pauseAll();
        else playFocused();
      } else {
        pauseAll();
        focus = clicked;
        playFocused();
      }
      if (tvLive) pushTvState(true);
      return;
    }
    const fEl = el.closest<HTMLElement>('[data-cfocus]');
    if (fEl) {
      const next = fEl.dataset.cfocus as CompareFocus;
      setFocus(next);
      return;
    }
    const act = el.closest<HTMLElement>('[data-cmp]')?.dataset.cmp;
    if (act === 'path') {
      if (!pathA || !pathB) return;
      if (pathA.state.on) {
        pathA.hide();
        pathB.hide();
        return;
      }
      const needsFetch = [leftInit, rightMeta].some((v) => offerBarPath(v) && cachedBarPath(latestMeta(v)) === null);
      if (needsFetch) toast('Tracing bar paths on OptiPlex…');
      pathA.show(leftInit);
      pathB.show(rightMeta);
      return;
    }
    if (act === 'line') {
      refLineOn = !refLineOn;
      syncUi();
      if (tvLive) pushTvState(true);
      return;
    }
    if (act === 'play') {
      if (isFocusedPlaying()) pauseAll();
      else playFocused();
      if (tvLive) pushTvState(true);
      return;
    }
    if (act === 'restart') {
      pauseAll();
      const dA = durOf(vidA, leftInit.durationSec);
      const dB = durOf(vidB, rightMeta.durationSec);
      if (hasAnchor) {
        if (dA > 0) vidA.currentTime = clamp(anchorA, 0, Math.max(0, dA - 0.04));
        if (dB > 0) vidB.currentTime = clamp(anchorB, 0, Math.max(0, dB - 0.04));
        focus = 'both';
      } else if (focus === 'left') {
        if (dA > 0) vidA.currentTime = clamp(t0A(), 0, Math.max(0, dA - 0.04));
      } else {
        if (dB > 0) vidB.currentTime = clamp(t0B(), 0, Math.max(0, dB - 0.04));
      }
      syncUi();
      if (tvLive) pushTvState(true);
      return;
    }
    if (act === 'tv') {
      if (!canTvCast()) {
        toast('TV compare requires OptiPlex clips on Wi-Fi');
        return;
      }
      if (tvLive) {
        tvLive = false;
        closeWallboardReplay();
        syncUi();
        toast('TV compare cleared');
        return;
      }
      tvLive = true;
      tvStartedAtMs = Date.now();
      pushTvState(true);
      syncUi();
      toast('Side-by-side live on TV Wallboard');
      return;
    }
    const cstep = el.closest<HTMLElement>('[data-cstep]')?.dataset.cstep;
    if (cstep) {
      pauseAll();
      const frames = Number(cstep);
      const dA = durOf(vidA, leftInit.durationSec);
      const dB = durOf(vidB, rightMeta.durationSec);
      if (focus === 'left') {
        const nextA = roundMs(clamp((vidA.currentTime || 0) + frames / FRAME_FPS, 0, Math.max(0, dA > 0 ? dA : 9999)));
        if (dA > 0 || Number.isFinite(vidA.duration)) vidA.currentTime = nextA;
      } else if (focus === 'right') {
        const nextB = roundMs(clamp((vidB.currentTime || 0) + frames / FRAME_FPS, 0, Math.max(0, dB > 0 ? dB : 9999)));
        if (dB > 0 || Number.isFinite(vidB.duration)) vidB.currentTime = nextB;
      } else {
        const { nextA, nextB } = stepLockedCompareTimes({
          curA: vidA.currentTime || 0,
          curB: vidB.currentTime || 0,
          durA: dA,
          durB: dB,
          anchorA,
          anchorB,
          frames,
        });
        if (dA > 0 || Number.isFinite(vidA.duration)) vidA.currentTime = nextA;
        if (dB > 0 || Number.isFinite(vidB.duration)) vidB.currentTime = nextB;
      }
      syncUi();
      if (tvLive) pushTvState(true);
      return;
    }
    const cspd = el.closest<HTMLElement>('[data-cspeed]')?.dataset.cspeed;
    if (cspd) {
      speed = Number(cspd);
      vidA.playbackRate = speed;
      vidB.playbackRate = speed;
      sh.body.querySelectorAll<HTMLElement>('[data-cspeed]').forEach((b) => b.classList.toggle('on', Number(b.dataset.cspeed) === speed));
      if (tvLive) pushTvState(true);
    }
  });
}

/**
 * Toggles the currently replaying Wallboard clip to the next recorded camera view for that set
 * and plays it 2x. Reports "No other views" when no alternate recorded view exists.
 */
export function switchWallboardReplayView(sessionId?: string): { ok: boolean; text: string; speech: string } {
  const now = Date.now();
  const activeSnap = getWallboardReplay();
  const isLive = !!(activeSnap && activeSnap.expiresAtMs > now);
  const ctx = lastWbReplayCtx;
  const graceOk = !!(
    ctx &&
    now - ctx.expiresAtMs <= WB_SWITCH_GRACE_MS &&
    (!sessionId || ctx.meta.sessionId === sessionId)
  );
  if (!isLive && !graceOk) {
    return { ok: false, text: 'No video playing on TV', speech: 'No video playing' };
  }

  const curMeta = (activeSnap?.id ? lifts.videos.get(activeSnap.id) : undefined) ?? ctx?.meta ?? null;
  if (!curMeta) {
    return { ok: false, text: 'No other views', speech: 'No other views' };
  }

  const sess = lifts.sessions.get(curMeta.sessionId);
  let foundSe: SessionEx | undefined;
  let foundSet: LiftSet | undefined;
  if (sess) {
    for (const se of sess.exs) {
      const st = se.sets.find((x) => x.id === curMeta.setId || x.vids?.includes(curMeta.id));
      if (st) {
        foundSe = se;
        foundSet = st;
        break;
      }
    }
  }

  const clips: VideoMeta[] = [];
  for (const vidId of foundSet?.vids ?? []) {
    const v = lifts.videos.get(vidId);
    if (v) clips.push(v);
  }
  if (!clips.some((v) => v.id === curMeta.id)) {
    clips.push(curMeta);
  }

  const preferredCams = foundSe
    ? camsForExercise(lifts.exOrStub(foundSe.exId), lifts.row(foundSe.exId), foundSe, gymCam.cameras)
    : undefined;
  const hit = nextRecordedView(
    clips,
    { id: activeSnap?.id ?? curMeta.id, camera: activeSnap?.camera ?? curMeta.camera },
    preferredCams,
  );
  if (!hit) {
    return { ok: false, text: 'No other views', speech: 'No other views' };
  }

  const rate = activeSnap?.rate ?? ctx?.rate ?? 1;
  const exName = activeSnap?.title || ctx?.exName || (hit.next.guest ? 'Guest Clip' : lifts.exOrStub(hit.next.exId).name);
  const setLabel = ctx?.setLabel;
  const castOk = castClipToWallboard(hit.next, {
    rate,
    exName,
    setLabel,
    viewIndex: hit.index + 1,
    viewCount: hit.total,
  });
  if (!castOk) {
    return { ok: false, text: 'No other views', speech: 'No other views' };
  }
  const camLbl = shortCamLabel(hit.next.camera || 'Next view');
  return {
    ok: true,
    text: `TV view → ${camLbl} (${hit.index + 1}/${hit.total})`,
    speech: `Switching to ${camLbl}`,
  };
}

/** Play, slow-mo analyze, frame-jog, precision-trim, and export/share a lift clip. */
export async function playVideo(id: string, ctx?: { target?: VideoTarget; setLabel?: string }): Promise<void> {
  let meta = lifts.videos.get(id);
  if (!meta) return;
  let primaryBlob: Blob | null = sessionFiles.get(id) ?? (meta.linkOnly ? null : await lifts.videoBlob(id));
  if (!primaryBlob && !meta.linkOnly && !meta.fileName && !meta.uri && !meta.driveQuery && !meta.lanUrl) {
    toast('Video file is missing');
    return;
  }

  let primaryObjectUrl = primaryBlob ? URL.createObjectURL(primaryBlob) : '';
  let primaryPlayUrl = primaryObjectUrl || '';
  if (!primaryPlayUrl && isNative() && meta.uri?.startsWith('content://')) {
    primaryPlayUrl = (await getPlayableNativeVideoUrl(meta.uri, meta.mime)) ?? '';
  }
  const needsLanLoad = !primaryPlayUrl && !!meta.lanUrl;
  const canHaveDeck = !!(primaryPlayUrl || meta.lanUrl);

  const s = lifts.sessions.get(meta.sessionId);
  const se = ctx?.target?.se ?? s?.exs.find((e) => e.sets.some((x) => x.id === meta!.setId));
  const set = ctx?.target?.set ?? se?.sets.find((x) => x.id === meta!.setId);
  const resolvedTarget: VideoTarget | undefined =
    ctx?.target ?? (s && se && set ? { session: s, se, set } : undefined);
  const ex = lifts.exOrStub(meta.exId);
  const prMatch = !meta.guest ? findPrComparisonClip(lifts.finished(), lifts.videos, meta, set, ex, liftSettings().unit) : null;
  const clipTitle = meta.guest ? 'Guest Clip' : ex.name;
  const driveUrl = driveUrlFor(meta);
  const isDirectDrive = !!(meta.uri && /^https?:\/\/drive\.google\.com\/file\/d\//i.test(meta.uri));
  const driveBtnLabel = isDirectDrive ? '▶ Play in Google Drive ↗' : '▶ Open in Google Drive ↗';
  const hasLocalUri = isNative() && !!meta.uri?.startsWith('content://');
  const formatSetTxt = (): string => {
    if (!set) return '';
    const u = liftSettings().unit;
    const wPart = set.w ? `${fmtKg(set.w, u)} ${u}` : (ex.type === 'bodyweight' ? 'BW' : '–');
    const rUnit = ex.type === 'time' ? 's' : '';
    return `${wPart} × ${set.r ?? 0}${rUnit}`;
  };
  let setTxt = formatSetTxt();
  const dateTxt = new Date(meta.fileMs ?? meta.ms).toLocaleDateString([], { month: 'short', day: 'numeric', year: 'numeric' });

  // Recorded sets within the same exercise for instant ◀ Set 1 · Set 3 ▶ stepping
  const recordedSetEntries: { set: LiftSet; vidId: string; setLabel: string }[] = [];
  if (se) {
    const prefCams = camsForExercise(ex, lifts.row(se.exId), se, gymCam.cameras);
    let wNum = 0;
    for (const stItem of se.sets) {
      if (stItem.kind !== 'w') wNum++;
      const clips = (stItem.vids ?? []).map((vidId) => lifts.videos.get(vidId)).filter((v): v is VideoMeta => !!v);
      if (!clips.length) continue;
      const primaryClipId = orderedRecordedViews(clips, prefCams)[0]?.id ?? clips[0].id;
      const lbl = stItem.kind === 'w' ? 'Warm-up' : `Set ${wNum}`;
      recordedSetEntries.push({ set: stItem, vidId: primaryClipId, setLabel: lbl });
    }
  }
  const curRecIdx = set ? recordedSetEntries.findIndex((entry) => entry.set.id === set.id) : -1;
  const prevRecEntry = curRecIdx > 0 ? recordedSetEntries[curRecIdx - 1] : null;
  const nextRecEntry = curRecIdx >= 0 && curRecIdx + 1 < recordedSetEntries.length ? recordedSetEntries[curRecIdx + 1] : null;

  let st: TrimState = createTrimState(meta.durationSec ?? 0, meta.trimStartSec, meta.trimEndSec);
  let railZoomed = isTrimmed(st);
  let railView: TrimViewport = computeTrimViewport(st, railZoomed);
  let speed = 1;
  let editMode = false;
  let pendingEdge: 'in' | 'out' | null = null;
  let startConfirmed = false;
  let saveTrimBusy = false;
  let setEditOpen = false;
  let activeShareSheet: Sheet | null = null;
  let uiTicker: ReturnType<typeof setInterval> | null = null;
  let pathCtl: BarPathController | null = null;
  let closed = false;
  const dlCtrl = new AbortController();

  let viewCam = meta.camera || '';
  let viewLanUrl = meta.lanUrl || '';
  let viewBlob: Blob | null = primaryBlob;
  let viewFileName = meta.fileName || '';
  let viewIsPreview = false;
  let viewSiblingMeta: VideoMeta | null = null;
  let loadingCam: string | null = null;
  let switchGen = 0;
  let restoreAfterLoad: { time: number; paused: boolean } | null = null;
  let tapeAnglesChecked = false;
  let tapeAngles: string[] = [];
  let tapeAudioAvail = false;
  let soundPreviewOn = false;
  let shareAudioOverride: boolean | null = null;
  let loadedAudUrl = '';
  let audLoading = false;
  let audFetchUrl = '';
  let audAbort: AbortController | null = null;
  const audBlobCache = new Map<string, string>();
  let lastAnglesSig = '';
  const angleCache = new Map<string, { playUrl: string; objectUrl: string; blob: Blob | null; lanUrl: string; fileName: string }>();

  const clearAngleCache = (): void => {
    for (const entry of angleCache.values()) {
      if (entry.objectUrl) URL.revokeObjectURL(entry.objectUrl);
    }
    angleCache.clear();
  };

  const setAngleCache = (
    key: string,
    entry: { playUrl: string; objectUrl: string; blob: Blob | null; lanUrl: string; fileName: string },
  ): void => {
    if (angleCache.has(key)) {
      const prev = angleCache.get(key)!;
      if (prev.objectUrl && prev.objectUrl !== entry.objectUrl) URL.revokeObjectURL(prev.objectUrl);
      angleCache.delete(key);
    }
    while (angleCache.size >= 2) {
      const curSrc = vid?.getAttribute('src') || vid?.src || '';
      const evictKey = [...angleCache.keys()].find((k) => angleCache.get(k)?.playUrl !== curSrc) ?? angleCache.keys().next().value;
      if (!evictKey) break;
      const old = angleCache.get(evictKey);
      if (old?.objectUrl) URL.revokeObjectURL(old.objectUrl);
      angleCache.delete(evictKey);
    }
    angleCache.set(key, entry);
  };

  const refreshRailView = (wantZoom: boolean): void => {
    railView = computeTrimViewport(st, wantZoom);
    railZoomed = railView.zoomed;
  };

  const posterHtml = meta.thumb
    ? `<div class="pv-poster" id="vpPoster"${primaryPlayUrl ? ' hidden' : ''} style="background-image:url(${meta.thumb})"><span class="pv-badge">${needsLanLoad ? 'Connecting to OptiPlex…' : (meta.source === 'gymcam' ? 'Gym Cam · Google Drive Backup' : 'DCIM Backup · Google Drive')}</span></div>`
    : `<div class="pv-poster" id="vpPoster" hidden><span class="pv-badge">Google Drive Backup</span></div>`;

  const clipRefMs = (): number | null => meta!.clipEndMs ?? meta!.clipStartMs ?? null;
  const withinRetention = (): boolean => isTapeWithinRetention(clipRefMs(), gymCam.retentionDays);
  const tapeAvail = (): boolean =>
    meta!.source === 'gymcam' &&
    gymCam.online &&
    meta!.clipStartMs != null &&
    withinRetention() &&
    (!tapeAnglesChecked || tapeAngles.length > 0);
  const legacyRawAvail = (): boolean => !!meta!.legacyClipId && gymCam.online && !viewIsPreview;

  const getSavedSiblings = (): Map<string, VideoMeta> => {
    const out = new Map<string, VideoMeta>();
    for (const vidId of set?.vids ?? []) {
      if (vidId === meta!.id) continue;
      const v = lifts.videos.get(vidId);
      if (v && v.source === 'gymcam' && v.camera && v.camera !== meta!.camera && v.lanUrl) {
        if (!out.has(v.camera)) out.set(v.camera, v);
      }
    }
    return out;
  };

  const initEditW = set?.w ? toDisplay(set.w, liftSettings().unit) : 0;
  const initEditR = set?.r ?? 0;
  const showSetNav = recordedSetEntries.length > 1;
  const setNavHtml = showSetNav
    ? `<div class="vp-setnav">
         <button class="vp-setnav-btn" type="button" data-vsetnav="prev" ${prevRecEntry ? '' : 'disabled'} aria-label="Previous recorded set">◀</button>
         <span class="vp-setnav-lbl">${esc(ctx?.setLabel || recordedSetEntries[Math.max(0, curRecIdx)]?.setLabel || 'Set')}</span>
         <button class="vp-setnav-btn" type="button" data-vsetnav="next" ${nextRecEntry ? '' : 'disabled'} aria-label="Next recorded set">▶</button>
       </div>`
    : '';

  const sh = openSheet(
    `<div class="vp-head">
       <div class="vp-title">
         <h3 class="sh-title">${esc(clipTitle)}</h3>
         <div class="vp-subline">
           ${set && resolvedTarget ? `<button class="vp-editset-pill" type="button" id="vpEditSetBtn" data-vp="editset">${esc(setTxt)} ✎</button>` : ''}
           <span id="vpSub">${esc([set ? '' : setTxt, dateTxt, meta.camera].filter(Boolean).join(' · '))}</span>
           <span class="vp-load-chip" id="vpLoadChip" hidden></span>
           ${setNavHtml}
         </div>
       </div>
       <div class="vp-pills">
         ${prMatch ? '<button class="vp-pill" type="button" id="vpCompareBtn" data-vp="compare">⇄ Compare PR</button>' : ''}
         ${meta.source === 'gymcam' ? `<button class="vp-pill" type="button" id="vpTvBtn" data-vp="tv"${meta.lanUrl && gymCam.online ? '' : ' hidden'}>📺 TV</button>` : ''}
         ${canHaveDeck ? '<button class="vp-pill" type="button" id="vpEditBtn" data-vp="edit">✂ Edit</button>' : ''}
         ${canHaveDeck && offerBarPath(meta) ? '<button class="vp-pill" type="button" id="vpPathBtn" data-vp="path" aria-pressed="false" title="Bar path overlay">〰 Path</button>' : ''}
         <button class="vp-pill" type="button" data-vp="share">Share ↗</button>
       </div>
     </div>
     ${set && resolvedTarget ? `
     <div class="vp-setedit-box" id="vpSetEditBox" hidden>
       <div class="vp-setedit-row">
         <label class="vp-setedit-fld">
           <span>${ex.type === 'bodyweight' ? `+${liftSettings().unit.toUpperCase()}` : liftSettings().unit.toUpperCase()}</span>
           <div class="vp-setedit-inp-row">
             <button class="vp-setedit-step" type="button" data-vset-step="w:-5">−</button>
             <input id="vpSetWInp" type="number" step="0.5" inputmode="decimal" value="${initEditW || ''}" placeholder="${ex.type === 'bodyweight' ? '0' : '–'}">
             <button class="vp-setedit-step" type="button" data-vset-step="w:5">+</button>
           </div>
         </label>
         <label class="vp-setedit-fld">
           <span>${ex.type === 'time' ? 'SECONDS' : 'REPS'}</span>
           <div class="vp-setedit-inp-row">
             <button class="vp-setedit-step" type="button" data-vset-step="r:-1">−</button>
             <input id="vpSetRInp" type="number" inputmode="numeric" value="${initEditR}">
             <button class="vp-setedit-step" type="button" data-vset-step="r:1">+</button>
           </div>
         </label>
       </div>
       <div class="vp-setedit-acts">
         <button class="btn sm" type="button" data-vsetedit="cancel">Cancel</button>
         <button class="btn sm primary" type="button" data-vsetedit="save">Save Log</button>
       </div>
     </div>` : ''}
     <div class="vp-stage">
       ${canHaveDeck ? `<video class="pv" id="vpVid"${primaryPlayUrl ? ` src="${esc(primaryPlayUrl)}"` : ' hidden'} playsinline muted autoplay loop preload="auto"></video><audio id="vpAud" preload="auto" loop hidden></audio>` : ''}
       ${posterHtml}
       <p class="hint" id="vpLoadMsg"${needsLanLoad ? '' : ' hidden'} style="text-align:center">Loading from OptiPlex on Gym Wi-Fi…</p>
       <p class="hint" id="vpLanErr" hidden style="text-align:center">Away from Gym Wi-Fi — stream this clip from Google Drive below.</p>
     </div>
     ${canHaveDeck ? `
     <div class="vp-deck" id="vpDeck"${primaryPlayUrl ? '' : ' hidden'}>
       <div class="vp-readout">
         <span><span class="vp-time" id="vpTime">0:00.00 / 0:00.00</span> · <span class="vp-frame" id="vpFrame">f 0</span></span>
         <span class="vp-rbtns">
           <label class="vp-snd-chk" id="vpSoundLbl"><input type="checkbox" id="vpSoundChk"><span id="vpSoundTxt">🔊 Sound</span></label>
           <button class="vp-zoom" type="button" id="vpZoomBtn" data-vzoom hidden>⤢ Full</button>
           <button class="vp-focus" type="button" id="vpFocus" data-vfocus-cycle>Full clip</button>
         </span>
       </div>
       <div class="vp-audio-warn" id="vpAudioWarn" hidden>
         <span id="vpAudioWarnTxt"></span>
         <button class="vp-qbtn pri" type="button" id="vpAudioBakeBtn" data-vaudio-bake>+ Bake Audio</button>
       </div>
       <div class="vp-rail" id="vpSeek">
         <div class="vp-track" id="vpTrack">
           <div class="vp-shade l" id="vpShadeL" hidden></div>
           <div class="vp-shade r" id="vpShadeR" hidden></div>
           <div class="vp-window" id="vpKeep" hidden></div>
           <div class="vp-head-line" id="vpHead"></div>
           <button class="vp-bar-h in" id="vpInH" type="button" aria-label="Trim start bar" hidden><span>‹</span></button>
           <button class="vp-bar-h out" id="vpOutH" type="button" aria-label="Trim end bar" hidden><span>›</span></button>
         </div>
       </div>
       <div class="vp-edges" id="vpEdges" hidden><span id="vpEdgeL"></span><span id="vpEdgeR"></span></div>
       <div class="vp-trim-confirm" id="vpTrimConfirm" hidden>
         <button class="vp-tconfirm-btn" type="button" id="vpTrimConfirmBtn" data-vtrim-confirm="start">Set Start</button>
       </div>
       <div class="vp-trim-saving" id="vpTrimSaving" hidden>Saving trimmed clip…</div>
       <div class="vp-step-row">
         <button class="vp-btn step" type="button" data-vstep="-5">−5f</button>
         <button class="vp-btn step" type="button" data-vstep="-1">−1f</button>
         <button class="vp-btn play" type="button" data-vplay>⏸</button>
         <button class="vp-btn step" type="button" data-vstep="1">+1f</button>
         <button class="vp-btn step" type="button" data-vstep="5">+5f</button>
       </div>
       <div class="vp-sub-bar">
         <div class="vp-speeds">
           <button class="vp-spd" type="button" data-vspeed="0.25">0.25×</button>
           <button class="vp-spd" type="button" data-vspeed="0.5">0.5×</button>
           <button class="vp-spd on" type="button" data-vspeed="1">1×</button>
           <button class="vp-spd" type="button" data-vspeed="2">2×</button>
         </div>
       </div>
       <div class="vp-angle-row" id="vpAngleRow" hidden>
         <div class="vp-angle-top">
           <small id="vpAngleLbl">Angles</small>
           <div class="vp-angle-pills" id="vpAnglePills"></div>
         </div>
         <div class="vp-angle-acts" id="vpAngleActs" hidden>
           <span class="vp-angle-note" id="vpAngleNote">Temp preview</span>
           <div class="vp-angle-btns">
             <button class="vp-nbtn" type="button" id="vpSwapPrimary" data-vcam-swap>Swap Primary</button>
             <button class="vp-nbtn pri" type="button" id="vpSaveBoth" data-vcam-saveboth>+ Save Both</button>
           </div>
         </div>
       </div>
       <div class="vp-edit-drawer" id="vpEditDrawer" hidden>
         <div class="vp-trim-row">
           <span class="vp-trim-hint" id="vpTrimHint">Drag <b>‹</b> or <b>›</b> bars above to trim</span>
           <div class="vp-trim-quick" id="vpTrimQuick">
             <button class="vp-qbtn" type="button" id="vpAutoTrim" data-vtrim="auto" hidden>⚡ Tighten to lift</button>
             <button class="vp-qbtn" type="button" id="vpTrimReset" data-vtrim="reset" hidden>Reset</button>
             <button class="vp-qbtn pri" type="button" id="vpTrimSave" data-vtrim="save" hidden>Save Trim</button>
           </div>
         </div>
         <div class="vp-tape-row" id="vpTapeRow"${(tapeAvail() || legacyRawAvail()) ? '' : ' hidden'}>
           <small id="vpTapeLbl">${meta.legacyClipId ? 'Raw Video' : '2-Wk Tape'}</small>
           <button class="vp-nbtn" type="button" data-vtape="5:0">−5s Earlier</button>
           <button class="vp-nbtn" type="button" data-vtape="0:5">+5s Later</button>
         </div>
         <div class="vp-audio-row" id="vpAudioRow" hidden>
           <small id="vpAudioLbl">🔇 Silent clip</small>
           <button class="vp-nbtn pri" type="button" id="vpAudioToggle" data-vaudio>+ Add Room Audio</button>
         </div>
       </div>
     </div>` : ''}
     ${meta.fileName ? `<div class="vfile"><small>LINKED FILE${meta.driveQuery ? ' · TIMESTAMP MATCHED' : ''}</small><b id="vpFileName">${esc(meta.fileName)}</b></div>` : ''}
     ${driveUrl ? `<a class="btn primary big" id="vpDriveFallback"${canHaveDeck ? ' hidden' : ''} href="${esc(driveUrl)}" target="_blank" rel="noopener" data-vdrive>${driveBtnLabel}</a>` : ''}
     ${hasLocalUri && !primaryPlayUrl ? '<button class="btn big" type="button" data-vlocal>▶ Play from phone DCIM</button>' : ''}
     ${ctx?.target ? '<button class="btn big" type="button" data-vmanage>+ Add / Manage Clips</button>' : ''}
     <div class="vp-foot-row">
       <button class="btn sm" type="button" data-vedit>Edit filename / URL</button>
       <button class="btn sm danger" type="button" data-del>${meta.linkOnly && meta.source !== 'gymcam' ? 'Unlink' : 'Delete'}</button>
     </div>
     <button class="btn big" type="button" data-ok>Close</button>`,
    {
      onBack: () => {
        if (setEditOpen) {
          setEditOpen = false;
          syncUi();
          return true;
        }
        if (editMode) {
          editMode = false;
          pendingEdge = null;
          startConfirmed = false;
          if (isTrimDirty(st)) st = revertUnsavedTrim(st);
          else st = { ...st, focus: 'playhead' };
          refreshRailView(false);
          syncUi();
          return true;
        }
        return false;
      },
      onClose: () => {
        closed = true;
        pathCtl?.destroy();
        activeShareSheet?.close();
        activeShareSheet = null;
        dlCtrl.abort();
        audAbort?.abort();
        audAbort = null;
        if (uiTicker) clearInterval(uiTicker);
        const a = sh.body.querySelector<HTMLAudioElement>('#vpAud');
        if (a) {
          a.pause();
          a.removeAttribute('src');
          a.load();
        }
        for (const blobUrl of audBlobCache.values()) URL.revokeObjectURL(blobUrl);
        audBlobCache.clear();
        if (primaryObjectUrl) URL.revokeObjectURL(primaryObjectUrl);
        clearAngleCache();
      },
    },
  );

  const vid = sh.body.querySelector<HTMLVideoElement>('#vpVid');
  const aud = sh.body.querySelector<HTMLAudioElement>('#vpAud');
  const q = <T extends HTMLElement>(sel: string): T | null => sh.body.querySelector<T>(sel);

  const activeClipMeta = (): VideoMeta => (!viewIsPreview && viewSiblingMeta ? viewSiblingMeta : meta!);
  const activeHasBakedAudio = (): boolean => {
    if (viewIsPreview) return false;
    const am = activeClipMeta();
    return am.source !== 'gymcam' || am.hasAudio === true;
  };
  const activeLegacyMaybeAudio = (): boolean => {
    if (viewIsPreview || viewSiblingMeta) return false;
    return meta!.source === 'gymcam' && meta!.hasAudio === undefined;
  };

  // Bar path overlay (shared RackClip canvas) — follows the active saved angle; temp tape previews get none.
  const pathBtn = q<HTMLButtonElement>('#vpPathBtn');
  const syncPathPill = (s: BarPathUiState): void => {
    if (!pathBtn) return;
    pathBtn.classList.toggle('on', s.on);
    pathBtn.classList.toggle('busy', s.busy);
    pathBtn.setAttribute('aria-pressed', s.on ? 'true' : 'false');
    pathBtn.title = s.message || 'Bar path overlay';
  };
  pathCtl = vid && pathBtn ? new BarPathController(vid, { onChange: syncPathPill }) : null;
  const pathClip = (): VideoMeta | null => (viewIsPreview ? null : activeClipMeta());
  const applyAudReadyState = (forceSeek: boolean): void => {
    if (!vid || !aud || !soundPreviewOn || closed) return;
    aud.playbackRate = speed;
    const targetT = Math.max(0, vid.currentTime || 0);
    if (forceSeek || Math.abs((aud.currentTime || 0) - targetT) > 0.25) {
      try {
        if (aud.readyState >= 1) aud.currentTime = targetT;
      } catch {
        // ignore seek before ready
      }
    }
    if (vid.paused) {
      if (!aud.paused) aud.pause();
    } else if (aud.paused) {
      void aud.play().catch((err) => {
        if ((err as { name?: string } | null)?.name !== 'AbortError' && !closed && soundPreviewOn) {
          soundPreviewOn = false;
          toast('Could not play room audio');
          syncUi();
        }
      });
    }
  };

  const loadRoomAudioBlob = async (url: string): Promise<void> => {
    if (audBlobCache.has(url) || (audLoading && audFetchUrl === url)) return;
    audAbort?.abort();
    const ctrl = new AbortController();
    audAbort = ctrl;
    audLoading = true;
    audFetchUrl = url;
    syncUi();
    const timer = setTimeout(() => ctrl.abort(), 15_000);
    try {
      const res = await fetch(url, { signal: ctrl.signal, cache: 'no-store' });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const blob = await res.blob();
      if (!blob.size) throw new Error('Empty audio response');
      if (closed || ctrl.signal.aborted) return;
      const blobUrl = URL.createObjectURL(blob);
      audBlobCache.set(url, blobUrl);
      if (aud && soundPreviewOn) {
        loadedAudUrl = blobUrl;
        aud.src = blobUrl;
        aud.load();
        if (aud.readyState >= 1) applyAudReadyState(true);
        else aud.addEventListener('loadedmetadata', () => applyAudReadyState(true), { once: true });
      }
    } catch (err) {
      if (!closed && !ctrl.signal.aborted && soundPreviewOn && (err as { name?: string } | null)?.name !== 'AbortError') {
        soundPreviewOn = false;
        toast('Could not load room audio preview');
      }
    } finally {
      clearTimeout(timer);
      if (audFetchUrl === url) {
        audLoading = false;
        audAbort = null;
        if (!closed) syncUi();
      }
    }
  };

  const syncSoundPlayback = (forceSeek = false): void => {
    if (!vid) return;
    if (!soundPreviewOn) {
      vid.muted = true;
      if (aud && !aud.paused) aud.pause();
      return;
    }
    if (activeHasBakedAudio() || activeLegacyMaybeAudio()) {
      vid.muted = false;
      if (aud && !aud.paused) aud.pause();
      return;
    }
    vid.muted = true;
    const cStart = meta!.clipStartMs;
    const cEnd = meta!.clipEndMs ?? (cStart != null ? cStart + Math.max(5, meta!.durationSec ?? 20) * 1000 : null);
    if (!aud || !gymCam.online || cStart == null || cEnd == null || !tapeAudioAvail) {
      if (aud && !aud.paused) aud.pause();
      return;
    }
    const url = gymCam.roomAudioUrl(cStart, cEnd);
    const cachedBlob = audBlobCache.get(url);
    if (!cachedBlob) {
      void loadRoomAudioBlob(url);
      return;
    }
    if (loadedAudUrl !== cachedBlob || aud.getAttribute('src') !== cachedBlob) {
      loadedAudUrl = cachedBlob;
      aud.src = cachedBlob;
      aud.load();
      aud.addEventListener('loadedmetadata', () => applyAudReadyState(true), { once: true });
      return;
    }
    if (aud.readyState >= 1) {
      applyAudReadyState(forceSeek);
    }
  };

  let pendingSeekSec: number | null = null;
  const seekVid = (sec: number): void => {
    if (!vid) return;
    const target = st.dur > 0 ? clamp(sec, 0, st.dur) : Math.max(0, sec);
    if (!vid.seeking) {
      pendingSeekSec = null;
      vid.currentTime = target;
    } else {
      pendingSeekSec = target;
    }
    if (soundPreviewOn && aud && loadedAudUrl && aud.readyState >= 1) {
      try {
        aud.currentTime = target;
      } catch {
        // ignore seek before ready
      }
    }
  };

  const fetchBlobUrl = async (
    lanUrl: string,
    bytesHint = 0,
  ): Promise<{ playUrl: string; objectUrl: string; blob: Blob | null } | null> => {
    const baseAbsUrl = gymCam.resolveLanUrl(lanUrl);
    if (!baseAbsUrl) return null;
    const absUrl = bytesHint > 0
      ? `${baseAbsUrl}${baseAbsUrl.includes('?') ? '&' : '?'}b=${encodeURIComponent(String(bytesHint))}`
      : baseAbsUrl;
    const resolveDirectStream = async (): Promise<{ playUrl: string; objectUrl: string; blob: Blob | null } | null> => {
      if (closed) return null;
      const directUrl = isNative() ? ((await getPlayableNativeVideoUrl(absUrl, meta!.mime)) ?? absUrl) : absUrl;
      return { playUrl: directUrl, objectUrl: '', blob: null };
    };
    // Stream large (>8 MB) remote clips directly via Range requests for instant <300ms TTFF instead of downloading 100% into RAM.
    if (bytesHint > MAX_BLOB_PREFETCH_BYTES) {
      return resolveDirectStream();
    }
    if (typeof fetch !== 'undefined') {
      const tCtrl = new AbortController();
      const onParentAbort = () => tCtrl.abort();
      dlCtrl.signal.addEventListener('abort', onParentAbort, { once: true });
      let timer = setTimeout(() => tCtrl.abort(), 3_500);
      try {
        // When bytesHint is unknown, probe headers first so large or Range-capable clips stream immediately.
        if (bytesHint <= 0) {
          try {
            const headRes = await fetch(absUrl, { method: 'HEAD', signal: tCtrl.signal, cache: 'no-store' });
            if (headRes.ok) {
              const cl = Number(headRes.headers.get('content-length') || '0');
              const ar = (headRes.headers.get('accept-ranges') || '').toLowerCase();
              if (cl > MAX_BLOB_PREFETCH_BYTES || (cl <= 0 && ar.includes('bytes'))) {
                return await resolveDirectStream();
              }
            } else if (headRes.status !== 405) {
              return null;
            }
          } catch {
            if (tCtrl.signal.aborted || closed) return null;
          }
        }
        clearTimeout(timer);
        timer = setTimeout(() => tCtrl.abort(), 4_000);
        const res = await fetch(absUrl, { signal: tCtrl.signal, cache: 'no-store' });
        if (!res.ok) return null;
        const cl = Number(res.headers.get('content-length') || '0');
        const ar = (res.headers.get('accept-ranges') || '').toLowerCase();
        if (cl > MAX_BLOB_PREFETCH_BYTES || (cl <= 0 && ar.includes('bytes'))) {
          tCtrl.abort();
          return await resolveDirectStream();
        }
        clearTimeout(timer);
        timer = setTimeout(() => tCtrl.abort(), 20_000);
        const dlBlob = await res.blob();
        if (closed) return null;
        if (dlBlob.size > 0 && dlBlob.size <= MAX_LOCAL_CACHE_BYTES) {
          const objectUrl = URL.createObjectURL(dlBlob);
          return { playUrl: objectUrl, objectUrl, blob: dlBlob };
        }
        if (dlBlob.size > MAX_LOCAL_CACHE_BYTES) {
          return await resolveDirectStream();
        }
      } catch {
        // LAN unreachable — return null so off-LAN falls back cleanly
      } finally {
        clearTimeout(timer);
        dlCtrl.signal.removeEventListener('abort', onParentAbort);
      }
    }
    return null;
  };

  const resolveLanPlayable = async (lanUrl: string, bytesHint = 0): Promise<string> => {
    const res = await fetchBlobUrl(lanUrl, bytesHint);
    if (!res) return '';
    if (res.blob) {
      cacheSessionBlob(id, res.blob);
      primaryBlob = res.blob;
    }
    if (res.objectUrl) {
      if (primaryObjectUrl && primaryObjectUrl !== res.objectUrl) URL.revokeObjectURL(primaryObjectUrl);
      primaryObjectUrl = res.objectUrl;
    }
    primaryPlayUrl = res.playUrl;
    if (!viewIsPreview && !viewSiblingMeta) {
      viewBlob = primaryBlob;
      viewLanUrl = meta!.lanUrl || '';
      viewFileName = meta!.fileName || '';
      viewCam = meta!.camera || '';
    }
    return res.playUrl;
  };

  const refreshTapeAngles = async (): Promise<void> => {
    if (meta!.source !== 'gymcam' || !gymCam.online || meta!.clipStartMs == null || !withinRetention()) {
      tapeAngles = [];
      tapeAudioAvail = false;
      tapeAnglesChecked = false;
      syncUi();
      return;
    }
    const sid = s?.camSessionId ?? meta!.sessionId;
    const endMs = meta!.clipEndMs ?? (meta!.clipStartMs + Math.max(5, meta!.durationSec ?? 20) * 1000);
    const res = await gymCam.getTapeMediaInfo(sid, meta!.clipStartMs, endMs);
    if (closed) return;
    if (res !== null) {
      tapeAngles = res.cameras;
      tapeAudioAvail = res.audioAvailable;
      tapeAnglesChecked = true;
      syncUi();
    }
  };

  const restorePrimaryView = (): void => {
    if (!vid || !primaryPlayUrl) return;
    const resumeTime = Number.isFinite(vid.currentTime) ? vid.currentTime : st.playhead;
    const wasPaused = vid.paused;
    viewCam = meta!.camera || '';
    viewLanUrl = meta!.lanUrl || '';
    viewBlob = primaryBlob;
    viewFileName = meta!.fileName || '';
    viewIsPreview = false;
    viewSiblingMeta = null;
    loadingCam = null;
    restoreAfterLoad = { time: resumeTime, paused: wasPaused };
    vid.autoplay = !wasPaused;
    vid.src = primaryPlayUrl;
    vid.load();
    syncUi();
  };

  const switchToAngle = async (cam: string): Promise<void> => {
    if (!vid || !cam || (cam === viewCam && !loadingCam) || closed) return;
    const resumeTime = Number.isFinite(vid.currentTime) ? vid.currentTime : st.playhead;
    const wasPaused = vid.paused;
    const gen = ++switchGen;

    if (cam === (meta!.camera || '')) {
      if (!primaryPlayUrl) return;
      viewCam = meta!.camera || '';
      viewLanUrl = meta!.lanUrl || '';
      viewBlob = primaryBlob;
      viewFileName = meta!.fileName || '';
      viewIsPreview = false;
      viewSiblingMeta = null;
      loadingCam = null;
      restoreAfterLoad = { time: resumeTime, paused: wasPaused };
      vid.autoplay = !wasPaused;
      vid.src = primaryPlayUrl;
      vid.load();
      syncUi();
      return;
    }

    const sib = getSavedSiblings().get(cam);
    if (sib?.lanUrl) {
      const cKey = `sib|${sib.id}|${sib.lanUrl}`;
      let hit = angleCache.get(cKey);
      if (!hit) {
        loadingCam = cam;
        syncUi();
        const dl = await fetchBlobUrl(sib.lanUrl, sib.bytes);
        if (closed || gen !== switchGen) {
          if (dl?.objectUrl) URL.revokeObjectURL(dl.objectUrl);
          return;
        }
        if (!dl) {
          loadingCam = null;
          syncUi();
          toast(`Could not load ${shortCamLabel(cam)} clip`);
          return;
        }
        hit = { ...dl, lanUrl: sib.lanUrl, fileName: sib.fileName || '' };
        setAngleCache(cKey, hit);
      }
      viewCam = cam;
      viewLanUrl = hit.lanUrl;
      viewBlob = hit.blob;
      viewFileName = hit.fileName;
      viewIsPreview = false;
      viewSiblingMeta = sib;
      loadingCam = null;
      restoreAfterLoad = { time: resumeTime, paused: wasPaused };
      vid.autoplay = !wasPaused;
      vid.src = hit.playUrl;
      vid.load();
      syncUi();
      return;
    }

    if (!tapeAvail() || meta!.clipStartMs == null || meta!.clipEndMs == null) return;
    const cKey = `prev|${cam}|${meta!.clipStartMs}|${meta!.clipEndMs}`;
    let hit = angleCache.get(cKey);
    if (!hit) {
      loadingCam = cam;
      syncUi();
      const prev: GymCamPreviewResult | null = await gymCam.previewClipCamera(meta!, cam);
      if (closed || gen !== switchGen) return;
      if (!prev?.lanUrl) {
        loadingCam = null;
        syncUi();
        toast(`No ${shortCamLabel(cam)} tape for this timestamp`);
        return;
      }
      const dl = await fetchBlobUrl(prev.lanUrl, prev.bytes);
      if (closed || gen !== switchGen) {
        if (dl?.objectUrl) URL.revokeObjectURL(dl.objectUrl);
        return;
      }
      if (!dl) {
        loadingCam = null;
        syncUi();
        toast(`Could not load ${shortCamLabel(cam)} preview`);
        return;
      }
      hit = { ...dl, lanUrl: prev.lanUrl, fileName: prev.fileName };
      setAngleCache(cKey, hit);
    }
    viewCam = cam;
    viewLanUrl = hit.lanUrl;
    viewBlob = hit.blob;
    viewFileName = hit.fileName;
    viewIsPreview = true;
    viewSiblingMeta = null;
    loadingCam = null;
    restoreAfterLoad = { time: resumeTime, paused: wasPaused };
    vid.autoplay = !wasPaused;
    vid.src = hit.playUrl;
    vid.load();
    syncUi();
  };

  const syncUi = (): void => {
    if (closed) return;
    setTxt = formatSetTxt();
    const editSetPill = q('#vpEditSetBtn');
    if (editSetPill) editSetPill.textContent = `${setTxt} ✎`;
    const setEditBox = q('#vpSetEditBox');
    if (setEditBox) setEditBox.hidden = !setEditOpen;

    const subEl = q('#vpSub');
    if (subEl) {
      const camSub = viewCam ? (viewIsPreview ? `${viewCam} · preview` : viewCam) : '';
      subEl.textContent = [set ? '' : setTxt, dateTxt, camSub].filter(Boolean).join(' · ');
    }
    const tvBtn = q<HTMLButtonElement>('#vpTvBtn');
    if (tvBtn) tvBtn.hidden = !(gymCam.online && !!(viewLanUrl || meta!.lanUrl));

    pathCtl?.setClip(pathClip());
    const loadChip = q('#vpLoadChip');
    if (loadChip) {
      const rd = viewIsPreview ? null : formatLoadReadout(activeClipMeta().analytics?.loadSidecar);
      loadChip.hidden = !rd;
      if (rd && loadChip.textContent !== rd.text) loadChip.textContent = rd.text;
      loadChip.classList.toggle('warn', !!rd?.mismatch);
      loadChip.classList.toggle('tentative', !!rd?.tentative);
    }

    const editPill = q('[data-vp="edit"]');
    const editDrawer = q('#vpEditDrawer');
    editPill?.classList.toggle('on', editMode);
    if (editDrawer) editDrawer.hidden = !editMode;

    const trimmed = isTrimmed(st);
    const dirty = isTrimDirty(st);

    if (!vid) return;
    const total = st.dur > 0 ? st.dur : (Number.isFinite(vid.duration) ? roundMs(vid.duration) : 0);
    const cur = st.dur > 0 ? clamp(st.playhead, 0, total || 0) : (vid.currentTime || 0);
    const edgeFocus = st.focus === 'in' || st.focus === 'out';
    const winDur = Math.max(0, roundMs(st.end - st.start));

    const timeEl = q('#vpTime');
    const frameEl = q('#vpFrame');
    const focusEl = q('#vpFocus');
    const railEl = q('#vpSeek');
    const shadeL = q('#vpShadeL');
    const shadeR = q('#vpShadeR');
    const keepEl = q('#vpKeep');
    const headEl = q('#vpHead');
    const inH = q('#vpInH');
    const outH = q('#vpOutH');
    const playBtn = q('[data-vplay]');
    const showTrimControls = editMode;

    if (timeEl) timeEl.textContent = `${fmtPreciseTime(cur)} / ${fmtPreciseTime(total)}`;
    if (frameEl) frameEl.textContent = `f ${Math.round(cur * FRAME_FPS)}`;

    if (focusEl) {
      focusEl.classList.toggle('edge', edgeFocus);
      if (st.focus === 'in') focusEl.textContent = `◀ Start · ${fmtPreciseTime(st.start)} (${winDur.toFixed(1)}s)`;
      else if (st.focus === 'out') focusEl.textContent = `End ▶ · ${fmtPreciseTime(st.end)} (${winDur.toFixed(1)}s)`;
      else focusEl.textContent = trimmed ? `Clip · ${winDur.toFixed(1)}s` : 'Full clip';
    }

    if (total > 0) {
      const vStart = railView.end > railView.start ? railView.start : 0;
      const vEnd = railView.end > railView.start ? railView.end : total;
      const vSpan = Math.max(0.001, vEnd - vStart);
      const inPct = clamp(((st.start - vStart) / vSpan) * 100, 0, 100);
      const outPct = clamp(((st.end - vStart) / vSpan) * 100, inPct, 100);
      const headPct = clamp(((cur - vStart) / vSpan) * 100, 0, 100);
      if (railEl) {
        railEl.classList.toggle('trimmed', trimmed);
        railEl.classList.toggle('trim-vis', showTrimControls);
      }
      if (shadeL) { shadeL.hidden = !showTrimControls; shadeL.style.width = `${inPct}%`; }
      if (shadeR) { shadeR.hidden = !showTrimControls; shadeR.style.left = `${outPct}%`; shadeR.style.width = `${Math.max(0, 100 - outPct)}%`; }
      if (keepEl) { keepEl.hidden = !showTrimControls; keepEl.style.left = `${inPct}%`; keepEl.style.width = `${Math.max(1, outPct - inPct)}%`; }
      if (headEl) headEl.style.left = `${headPct}%`;
      if (inH) { inH.hidden = !showTrimControls; inH.style.left = `${inPct}%`; inH.classList.toggle('active', st.focus === 'in'); }
      if (outH) { outH.hidden = !showTrimControls; outH.style.left = `${outPct}%`; outH.classList.toggle('active', st.focus === 'out'); }

      const zoomBtn = q<HTMLButtonElement>('#vpZoomBtn');
      if (zoomBtn) {
        zoomBtn.hidden = !showTrimControls || !trimmed || st.end - st.start >= total * 0.85;
        zoomBtn.textContent = railView.zoomed ? '⤢ Full' : '⤡ Fit Trim';
      }
      const edgesEl = q('#vpEdges');
      const edgeL = q('#vpEdgeL');
      const edgeR = q('#vpEdgeR');
      if (edgesEl) edgesEl.hidden = !showTrimControls || !railView.zoomed;
      if (edgeL) edgeL.textContent = fmtPreciseTime(vStart);
      if (edgeR) edgeR.textContent = fmtPreciseTime(vEnd);
    }

    const confirmBox = q('#vpTrimConfirm');
    const confirmBtn = q<HTMLButtonElement>('#vpTrimConfirmBtn');
    const barAct = resolveTrimBarAction({ editMode, pendingEdge, start: st.start, end: st.end });
    if (confirmBox && confirmBtn) {
      confirmBox.hidden = !barAct || saveTrimBusy;
      if (barAct) {
        confirmBtn.dataset.vtrimConfirm = barAct.kind;
        confirmBtn.textContent = barAct.label;
        confirmBtn.disabled = saveTrimBusy;
      }
    }
    const savingBox = q('#vpTrimSaving');
    if (savingBox) {
      savingBox.hidden = !saveTrimBusy;
      if (saveTrimBusy) {
        const angCount = 1 + getSavedSiblings().size;
        savingBox.textContent = angCount > 1 ? `Saving trimmed clip (${angCount} angles)…` : 'Saving trimmed clip…';
      }
    }
    const editBtn = q<HTMLButtonElement>('[data-vp="edit"]');
    if (editBtn) editBtn.disabled = saveTrimBusy;
    const shareBtn = q<HTMLButtonElement>('[data-vp="share"]');
    if (shareBtn) shareBtn.disabled = saveTrimBusy;

    if (playBtn) playBtn.textContent = vid.paused ? '▶' : '⏸';

    sh.body.querySelectorAll<HTMLElement>('[data-vstep]').forEach((b) => {
      b.classList.toggle('edge', edgeFocus);
    });
    sh.body.querySelectorAll<HTMLElement>('[data-vspeed]').forEach((b) => {
      b.classList.toggle('on', Number(b.dataset.vspeed) === speed);
    });

    const showActs = trimmed || dirty;
    const canAutoTighten = meta!.source === 'gymcam' && gymCam.online && !viewIsPreview && !!meta!.lanUrl;
    const hintEl = q('#vpTrimHint');
    const autoEl = q<HTMLButtonElement>('#vpAutoTrim');
    const resetEl = q('#vpTrimReset');
    const saveEl = q<HTMLButtonElement>('#vpTrimSave');
    if (hintEl) hintEl.hidden = showActs || canAutoTighten;
    if (autoEl) { autoEl.hidden = !canAutoTighten; autoEl.disabled = saveTrimBusy; }
    if (resetEl) { resetEl.hidden = !showActs; (resetEl as HTMLButtonElement).disabled = saveTrimBusy; }
    if (saveEl) {
      saveEl.hidden = !showActs;
      saveEl.disabled = saveTrimBusy || (showActs && !dirty);
      saveEl.textContent = saveTrimBusy ? 'Saving…' : dirty ? 'Save Trim' : '✓ Saved';
    }

    const tapeOk = tapeAvail();
    const rawOk = legacyRawAvail();
    const daysLeft = tapeDaysRemaining(clipRefMs(), gymCam.retentionDays);
    const tapeRow = q('#vpTapeRow');
    const tapeLbl = q('#vpTapeLbl');
    if (tapeRow) tapeRow.hidden = !(tapeOk || rawOk);
    if (tapeLbl) tapeLbl.textContent = tapeOk ? `Tape · ${daysLeft}d left` : 'Raw Video';

    const angleOpts =
      meta!.source === 'gymcam' && gymCam.online && !!primaryPlayUrl
        ? buildCoachAngleOptions({
            primaryCamera: meta!.camera,
            savedSiblingCameras: [...getSavedSiblings().keys()],
            tapeCameras: tapeOk ? (tapeAnglesChecked ? tapeAngles : gymCam.cameras) : [],
            configuredCameras: gymCam.cameras,
          })
        : [];
    const showAngles = angleOpts.length > 1;
    const angleRow = q('#vpAngleRow');
    const angleLbl = q('#vpAngleLbl');
    const anglePills = q('#vpAnglePills');
    const angleActs = q('#vpAngleActs');
    const angleNote = q('#vpAngleNote');
    const saveBothBtn = q<HTMLButtonElement>('#vpSaveBoth');
    if (angleRow) angleRow.hidden = !showAngles;
    if (angleLbl) angleLbl.textContent = tapeOk ? `Angles · ${daysLeft}d left` : 'Saved Angles';
    if (anglePills && showAngles) {
      const sig = angleOpts
        .map((o) => `${o.camera}:${o.kind}:${o.camera === viewCam ? 1 : 0}:${o.camera === loadingCam ? 1 : 0}`)
        .join('|');
      if (sig !== lastAnglesSig) {
        lastAnglesSig = sig;
        anglePills.innerHTML = angleOpts
          .map((o) => {
            const active = o.camera === viewCam;
            const loading = o.camera === loadingCam;
            const cls = `vp-ang${active ? ' on' : ''}${o.kind === 'saved' ? ' saved' : ''}`;
            const tag = o.kind === 'saved' ? ' ✓' : '';
            const txt = loading ? `${o.label}…` : `${o.label}${tag}`;
            return `<button class="${cls}" type="button" data-vangle="${esc(o.camera)}"${loading ? ' disabled' : ''}>${esc(txt)}</button>`;
          })
          .join('');
      }
    } else if (anglePills && lastAnglesSig !== '') {
      lastAnglesSig = '';
      anglePills.innerHTML = '';
    }
    if (angleActs) angleActs.hidden = !viewIsPreview;
    if (angleNote && viewIsPreview) angleNote.textContent = `Temp preview · expires in ${daysLeft}d`;
    if (saveBothBtn) saveBothBtn.hidden = !resolvedTarget;

    const soundLbl = q<HTMLElement>('#vpSoundLbl');
    const soundChk = q<HTMLInputElement>('#vpSoundChk');
    const soundTxt = q<HTMLElement>('#vpSoundTxt');
    const warnEl = q<HTMLElement>('#vpAudioWarn');
    const warnTxt = q<HTMLElement>('#vpAudioWarnTxt');
    const bakeBtn = q<HTMLButtonElement>('#vpAudioBakeBtn');
    const hasBaked = activeHasBakedAudio();
    const legacyMaybe = activeLegacyMaybeAudio();
    const soundState = resolveClipSoundState({
      hasBaked,
      legacyMaybe,
      tapeAvail: tapeAvail(),
      tapeAudioAvail,
      tapeChecked: tapeAnglesChecked,
      gymCamOnline: gymCam.online,
      withinRetention: withinRetention(),
      hasTimestamp: meta!.clipStartMs != null,
      daysLeft,
      viewIsPreview,
      soundPreviewOn,
    });
    if (soundState.mode === 'unavailable' && soundPreviewOn) {
      soundPreviewOn = false;
    }
    if (soundLbl) {
      soundLbl.hidden = false;
      soundLbl.classList.toggle('disabled', soundState.disabled);
      soundLbl.dataset.reason = soundState.unavailableReason;
    }
    if (soundChk) {
      soundChk.disabled = soundState.disabled;
      soundChk.checked = !soundState.disabled && soundPreviewOn;
    }
    if (soundTxt) {
      soundTxt.textContent = audLoading ? '🔊 Loading…' : soundState.label;
    }
    if (warnEl) warnEl.hidden = !soundState.showExpiryBanner;
    if (warnTxt && soundState.showExpiryBanner) {
      const dTxt = daysLeft > 0 ? `${daysLeft}d` : '<1d';
      warnTxt.textContent = viewIsPreview
        ? `⏳ Temp angle · room audio expires in ${dTxt}`
        : `⏳ Preview only · room audio expires in ${dTxt}`;
    }
    if (bakeBtn) bakeBtn.hidden = !soundState.canBake;
    if (soundPreviewOn) syncSoundPlayback(false);
    else if (vid) {
      vid.muted = true;
      if (aud && !aud.paused) aud.pause();
    }

    const audioRow = q<HTMLElement>('#vpAudioRow');
    const audioLbl = q<HTMLElement>('#vpAudioLbl');
    const audioBtn = q<HTMLButtonElement>('#vpAudioToggle');
    const am = activeClipMeta();
    const canToggleAudio = !viewIsPreview && am.source === 'gymcam' && gymCam.online && !!(am.lanUrl || am.fileName);
    const canAddRoom = !hasBaked && !legacyMaybe && tapeAvail() && tapeAudioAvail;
    const canStrip = hasBaked || legacyMaybe;
    if (audioRow) audioRow.hidden = !(canToggleAudio && (canAddRoom || canStrip));
    if (audioLbl && audioBtn && canToggleAudio) {
      if (canStrip) {
        audioLbl.textContent = hasBaked ? '🔊 Includes room audio' : '🔊 Legacy clip may have audio';
        audioBtn.classList.remove('pri');
        audioBtn.textContent = 'Strip Sound';
      } else if (canAddRoom) {
        audioLbl.textContent = `🔇 Silent clip · ${daysLeft}d audio left`;
        audioBtn.classList.add('pri');
        audioBtn.textContent = '+ Add Room Audio';
      }
    }
  };

  if (vid) {
    vid.addEventListener('seeked', () => {
      if (closed || pendingSeekSec == null) return;
      const next = pendingSeekSec;
      pendingSeekSec = null;
      vid.currentTime = next;
    });
    vid.onloadedmetadata = () => {
      const actualDur = Number.isFinite(vid.duration) && vid.duration > 0 ? vid.duration : 0;
      if (restoreAfterLoad) {
        const restore = restoreAfterLoad;
        restoreAfterLoad = null;
        if (st.dur <= 0 && actualDur > 0) {
          st = createTrimState(actualDur, meta!.trimStartSec, meta!.trimEndSec);
          refreshRailView(isTrimmed(st));
        }
        const capDur = actualDur > 0 ? actualDur : st.dur;
        const maxT = capDur > 0.05 ? capDur - 0.03 : capDur;
        const target = maxT > 0 ? clamp(restore.time, 0, maxT) : Math.max(0, restore.time);
        st = { ...st, playhead: target };
        vid.playbackRate = speed;
        seekVid(target);
        if (restore.paused) vid.pause();
        else void vid.play().catch(() => {});
        syncUi();
        return;
      }
      if (actualDur > 0) {
        st = createTrimState(actualDur, meta!.trimStartSec, meta!.trimEndSec);
        refreshRailView(isTrimmed(st));
        if (st.start > 0.015 && vid.currentTime < st.start) seekVid(st.start);
      }
      vid.playbackRate = speed;
      syncSoundPlayback(true);
      syncUi();
    };
    vid.onerror = () => {
      if ((viewIsPreview || viewSiblingMeta) && primaryPlayUrl) {
        const failedCam = viewCam || 'alternate';
        toast(`Could not load ${shortCamLabel(failedCam)} angle`);
        restorePrimaryView();
        return;
      }
      const deck = q('#vpDeck');
      const poster = q('#vpPoster');
      const err = q('#vpLanErr');
      const loadMsg = q('#vpLoadMsg');
      const drv = q('#vpDriveFallback');
      vid.hidden = true;
      if (loadMsg) loadMsg.hidden = true;
      if (deck) deck.hidden = true;
      if (poster) poster.hidden = false;
      if (err) err.hidden = false;
      if (drv) drv.hidden = false;
    };
    vid.onclick = () => {
      if (vid.paused) {
        st = resolvePlayStart(st);
        seekVid(st.playhead);
        void vid.play().catch(() => {});
      } else {
        vid.pause();
      }
      syncUi();
    };
    vid.addEventListener('play', () => {
      if (!closed && soundPreviewOn) syncSoundPlayback(true);
    });
    vid.addEventListener('pause', () => {
      if (aud && !aud.paused) aud.pause();
    });
    vid.ontimeupdate = () => {
      if (vid.paused) return;
      if (isTrimmed(st) && vid.currentTime >= st.end - 0.025) {
        vid.currentTime = st.start;
        if (soundPreviewOn) syncSoundPlayback(true);
      } else if (soundPreviewOn && !activeHasBakedAudio() && !activeLegacyMaybeAudio() && aud && !aud.paused && aud.readyState >= 1) {
        syncSoundPlayback(false);
      }
      st = { ...st, playhead: st.dur > 0 ? clamp(vid.currentTime, 0, st.dur) : vid.currentTime };
      syncUi();
    };
    uiTicker = setInterval(() => {
      if (closed || !vid || vid.paused) return;
      if (isTrimmed(st) && vid.currentTime >= st.end - 0.025) {
        vid.currentTime = st.start;
        if (soundPreviewOn) syncSoundPlayback(true);
      }
      st = { ...st, playhead: st.dur > 0 ? clamp(vid.currentTime, 0, st.dur) : vid.currentTime };
      syncUi();
    }, 45);

    // Bracketed Start / End grab rails + seek track (zero-jump handle offset & coalesced seek)
    const railEl = q('#vpSeek');
    const trackEl = q('#vpTrack');
    const inH = q('#vpInH');
    const outH = q('#vpOutH');
    let dragMode: TrimFocus | null = null;
    let dragGrabOffsetPx = 0;

    const viewBounds = (): { vStart: number; vEnd: number; vSpan: number } => {
      const vStart = railView.end > railView.start ? railView.start : 0;
      const vEnd = railView.end > railView.start ? railView.end : st.dur;
      return { vStart, vEnd, vSpan: Math.max(0.001, vEnd - vStart) };
    };

    const timeAtPtr = (clientX: number): number => {
      if (!trackEl || st.dur <= 0) return 0;
      const rect = trackEl.getBoundingClientRect();
      const { vStart, vEnd, vSpan } = viewBounds();
      return clamp(vStart + ((clientX - rect.left) / Math.max(1, rect.width)) * vSpan, vStart, vEnd);
    };

    const startSeekDrag = (mode: TrimFocus, e: PointerEvent): void => {
      if (!railEl || !trackEl || st.dur <= 0) return;
      e.stopPropagation();
      dragMode = mode;
      railEl.setPointerCapture(e.pointerId);
      vid.pause();
      const rect = trackEl.getBoundingClientRect();
      const { vStart, vSpan } = viewBounds();
      if (mode === 'in') {
        pendingEdge = 'in';
        dragGrabOffsetPx = e.clientX - (rect.left + ((st.start - vStart) / vSpan) * rect.width);
        st = { ...st, focus: 'in', playhead: st.start };
      } else if (mode === 'out') {
        pendingEdge = 'out';
        dragGrabOffsetPx = e.clientX - (rect.left + ((st.end - vStart) / vSpan) * rect.width);
        st = { ...st, focus: 'out', playhead: st.end };
      } else {
        dragGrabOffsetPx = 0;
        st = dragTrimHandle(st, 'playhead', timeAtPtr(e.clientX));
      }
      seekVid(st.playhead);
      syncUi();
    };

    inH?.addEventListener('pointerdown', (e) => startSeekDrag('in', e));
    outH?.addEventListener('pointerdown', (e) => startSeekDrag('out', e));
    trackEl?.addEventListener('pointerdown', (e) => startSeekDrag('playhead', e));
    railEl?.addEventListener('pointermove', (e) => {
      if (!dragMode || !railEl.hasPointerCapture(e.pointerId)) return;
      st = dragTrimHandle(st, dragMode, timeAtPtr(e.clientX - dragGrabOffsetPx));
      seekVid(st.playhead);
      syncUi();
    });
    const endSeekDrag = (): void => {
      const finished = dragMode;
      dragMode = null;
      dragGrabOffsetPx = 0;
      if ((finished === 'in' || finished === 'out') && st.dur > 0) {
        syncUi();
      }
    };
    railEl?.addEventListener('pointerup', endSeekDrag);
    railEl?.addEventListener('pointercancel', endSeekDrag);

    if (needsLanLoad && meta.lanUrl) {
      const showDriveOfflineFallback = (): void => {
        const poster = q('#vpPoster');
        const badge = poster?.querySelector<HTMLElement>('.pv-badge');
        if (badge) {
          badge.textContent = meta!.source === 'gymcam' ? 'Gym Cam · Google Drive Backup' : 'DCIM Backup · Google Drive';
        }
        const tvBtn = q('#vpTvBtn');
        if (tvBtn) tvBtn.hidden = true;
        const loadMsg = q('#vpLoadMsg');
        const err = q('#vpLanErr');
        const drv = q('#vpDriveFallback');
        if (loadMsg) loadMsg.hidden = true;
        if (poster) poster.hidden = false;
        if (err) err.hidden = false;
        if (drv) drv.hidden = false;
      };
      void (async () => {
        if (!gymCam.isFreshOnline(8_000)) {
          const pr = await gymCam.probe(800, true);
          if (closed) return;
          if (!pr.online) {
            showDriveOfflineFallback();
            return;
          }
          void refreshTapeAngles();
        }
        const nextUrl = await resolveLanPlayable(meta!.lanUrl!, meta!.bytes);
        if (closed) return;
        const loadMsg = q('#vpLoadMsg');
        if (loadMsg) loadMsg.hidden = true;
        if (!nextUrl) {
          showDriveOfflineFallback();
          return;
        }
        const poster = q('#vpPoster');
        const deck = q('#vpDeck');
        vid.hidden = false;
        if (poster) poster.hidden = true;
        if (deck) deck.hidden = false;
        vid.src = nextUrl;
        vid.load();
        void vid.play().catch(() => {});
        syncUi();
      })();
    }
    if (gymCam.online && meta.source === 'gymcam' && meta.clipStartMs != null && withinRetention()) {
      void refreshTapeAngles();
    }
  }

  const persistTrim = async (): Promise<void> => {
    const next: VideoMeta = { ...meta! };
    if (isTrimmed(st)) {
      next.trimStartSec = roundMs(st.start);
      next.trimEndSec = roundMs(st.end);
    } else {
      delete next.trimStartSec;
      delete next.trimEndSec;
    }
    meta = next;
    st = { ...st, savedStart: st.start, savedEnd: st.end };
    await lifts.saveVideoMeta(next);
  };

  const saveCurrentTrim = async (btn?: HTMLButtonElement | null): Promise<void> => {
    if (!vid || saveTrimBusy) return;
    editMode = false;
    pendingEdge = null;
    startConfirmed = false;
    st = { ...st, focus: 'playhead' };
    refreshRailView(false);
    syncUi();
    if (!isTrimDirty(st)) return;

    saveTrimBusy = true;
    syncUi();
    try {
      if (meta!.source === 'gymcam' && gymCam.online && !viewIsPreview && meta!.lanUrl) {
        vid.pause();
        if (btn) { btn.disabled = true; btn.textContent = 'Cutting MP4…'; }
        toast('Cutting trimmed clip…');
        const origDur = meta!.durationSec;
        const sibs = [...getSavedSiblings().values()];
        sessionFiles.delete(meta!.id);
        for (const sb of sibs) sessionFiles.delete(sb.id);
        const updated = await gymCam.trimSetClips(meta!, sibs, st.start, st.end);
        // Evict stale RAM blobs even if user closed the sheet mid-trim so next open fetches fresh cut MP4.
        sessionFiles.delete(meta!.id);
        for (const sb of sibs) sessionFiles.delete(sb.id);
        if (updated?.id) sessionFiles.delete(updated.id);
        clearAngleCache();
        if (closed) return;
        if (updated?.lanUrl) {
          meta = updated;
          viewIsPreview = false;
          viewSiblingMeta = null;
          viewCam = updated.camera || '';
          viewLanUrl = updated.lanUrl;
          viewFileName = updated.fileName || '';
          st = createTrimState(updated.durationSec ?? Math.max(1, st.end - st.start));
          refreshRailView(false);
          pendingSeekSec = null;
          restoreAfterLoad = { time: 0, paused: false };
          const freshUrl = await resolveLanPlayable(`${updated.lanUrl}?v=${Date.now()}`, updated.bytes);
          if (!closed && freshUrl) {
            vid.autoplay = true;
            vid.src = freshUrl;
            vid.load();
          }
          toast(sibs.length ? 'Trimmed MP4 saved across all angles & Drive' : 'Trimmed MP4 saved & synced to Drive');
        } else if (lifts.videos.get(meta!.id)?.durationSec === origDur) {
          await persistTrim();
          toast('Trim saved locally');
        }
      } else {
        await persistTrim();
        toast('Trim saved');
      }
    } finally {
      saveTrimBusy = false;
      if (btn) btn.disabled = false;
      if (!closed) syncUi();
    }
  };

  const runExport = async (action: 'share' | 'save', btn?: HTMLButtonElement | null): Promise<boolean> => {
    if (saveTrimBusy) { toast('Wait for trim to finish saving…'); return false; }
    if (vid && !vid.paused) vid.pause();
    const orig = btn?.textContent ?? '';
    if (btn) { btn.disabled = true; btn.textContent = action === 'save' ? 'Saving…' : 'Preparing…'; }
    try {
      if (!viewIsPreview && !saveTrimBusy && isTrimDirty(st)) await persistTrim();
      const startMs = isTrimmed(st) ? Math.round(st.start * 1000) : undefined;
      const endMs = isTrimmed(st) ? Math.round(st.end * 1000) : undefined;
      const title = `${clipTitle}${setTxt ? ` · ${setTxt}` : ''}`;
      const expFileName = viewFileName || meta!.fileName || `${ex.id}-clip.mp4`;
      const expBlob = viewBlob;
      const expLanUrl = viewLanUrl || meta!.lanUrl;
      const shareAud = resolveShareExportAudioState({
        hasBaked: activeHasBakedAudio(),
        legacyMaybe: activeLegacyMaybeAudio(),
        viewIsPreview,
        soundPreviewOn,
        shareAudioOverride,
        tapeAudioAvail,
      });
      const stripAudio = (activeHasBakedAudio() || activeLegacyMaybeAudio()) && !shareAud.includeAudio;
      if (isNative()) {
        const uri = !viewIsPreview && !viewSiblingMeta && meta!.uri?.startsWith('content://') ? meta!.uri : undefined;
        const httpUrl = !uri && expLanUrl ? gymCam.resolveLanUrl(expLanUrl) : undefined;
        const base64 = !uri && !httpUrl && expBlob ? await blobToBase64(expBlob) : undefined;
        if (!uri && !httpUrl && !base64) {
          toast('Clip not cached offline yet — connect to Gym Wi-Fi or Google Drive');
          return false;
        }
        const res = await exportNativeVideo({
          uri,
          httpUrl,
          base64,
          fileName: expFileName,
          title,
          startMs,
          endMs,
          stripAudio,
          action,
        });
        if (res.ok) {
          toast(
            action === 'save'
              ? `Saved${stripAudio ? ' silent MP4' : ''} to ${res.savedPath || 'Movies/ArmoryFit'}`
              : `Share sheet opened${stripAudio ? ' (silent MP4)' : ''}`,
          );
          return true;
        }
        toast(res.error || 'Export failed');
        return false;
      } else if (expBlob) {
        await shareImage(expBlob, expFileName, title);
        return true;
      } else {
        toast('Install APK on Pixel to trim or share this clip');
        return false;
      }
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = orig; }
      syncUi();
    }
  };

  const openClipShareSheet = (): void => {
    if (saveTrimBusy) { toast('Wait for trim to finish saving…'); return; }
    if (activeShareSheet) return;
    if (vid && !vid.paused) {
      vid.pause();
      syncUi();
    }
    const totalDur = st.dur > 0 ? st.dur : (vid && Number.isFinite(vid.duration) ? roundMs(vid.duration) : 0);
    const durTxt = isTrimmed(st)
      ? `Trimmed ${(st.end - st.start).toFixed(1)}s`
      : (totalDur > 0 ? `${totalDur.toFixed(1)}s` : '');
    const shareSub = [clipTitle, setTxt, viewCam ? shortCamLabel(viewCam) : '', durTxt].filter(Boolean).join(' · ');
    const activeDriveUrl = driveUrlFor(activeClipMeta()) || driveUrl;
    const activeDriveLabel = activeDriveUrl && /^https?:\/\/drive\.google\.com\/file\/d\//i.test(activeDriveUrl)
      ? '▶ Play in Google Drive ↗'
      : '▶ Open in Google Drive ↗';

    const shareSh = openSheet(
      `<div class="vp-share-head">
         <div class="vp-share-title">
           <h3 class="sh-title">Export &amp; Share</h3>
           ${shareSub ? `<small class="vp-share-sub">${esc(shareSub)}</small>` : ''}
         </div>
         <button class="shl-pv-close" type="button" data-ok aria-label="Close share">✕</button>
       </div>
       <label class="vp-share-aud" id="vpShareAudioRow">
         <span class="vp-share-aud-l">
           <input type="checkbox" id="vpShareAudioChk" hidden>
           <span id="vpShareAudioLbl">🔇 Silent MP4 — safe to share</span>
         </span>
         <span class="vp-share-aud-tag" id="vpShareAudioTag" hidden></span>
       </label>
       <button class="btn primary big" type="button" data-vexp="share">Share Video…</button>
       <button class="btn big" type="button" data-vexp="save">Save MP4 to Gallery</button>
       ${activeDriveUrl ? `<a class="btn big" href="${esc(activeDriveUrl)}" target="_blank" rel="noopener" data-vdrive>${activeDriveLabel}</a>` : ''}`,
      {
        onClose: () => {
          if (activeShareSheet === shareSh) activeShareSheet = null;
        },
      },
    );
    activeShareSheet = shareSh;

    const sq = <T extends HTMLElement>(sel: string): T | null => shareSh.body.querySelector<T>(sel);
    const syncShareSheet = (): void => {
      const shareAudRow = sq<HTMLElement>('#vpShareAudioRow');
      const shareAudChk = sq<HTMLInputElement>('#vpShareAudioChk');
      const shareAudLbl = sq<HTMLElement>('#vpShareAudioLbl');
      const shareAudTag = sq<HTMLElement>('#vpShareAudioTag');
      const shareAudState = resolveShareExportAudioState({
        hasBaked: activeHasBakedAudio(),
        legacyMaybe: activeLegacyMaybeAudio(),
        viewIsPreview,
        soundPreviewOn,
        shareAudioOverride,
        tapeAudioAvail,
      });
      if (shareAudRow) {
        shareAudRow.classList.toggle('interactive', shareAudState.interactive);
        shareAudRow.classList.toggle('on', shareAudState.interactive && shareAudState.includeAudio);
        shareAudRow.classList.toggle('silent', shareAudState.interactive && !shareAudState.includeAudio);
      }
      if (shareAudChk) {
        shareAudChk.hidden = !shareAudState.interactive;
        shareAudChk.disabled = !shareAudState.interactive;
        shareAudChk.checked = shareAudState.interactive && shareAudState.includeAudio;
      }
      if (shareAudLbl) {
        shareAudLbl.textContent = shareAudState.interactive ? shareAudState.label : shareAudState.statusText;
      }
      if (shareAudTag) {
        shareAudTag.hidden = !shareAudState.interactive;
        shareAudTag.textContent = shareAudState.statusText;
      }
    };
    syncShareSheet();

    sq<HTMLInputElement>('#vpShareAudioChk')?.addEventListener('change', (e) => {
      shareAudioOverride = (e.target as HTMLInputElement).checked;
      syncShareSheet();
    });

    shareSh.body.addEventListener('click', async (e) => {
      const stTarget = e.target as HTMLElement;
      if (stTarget.closest('[data-ok]')) { shareSh.close(); return; }
      const vexpBtn = stTarget.closest<HTMLButtonElement>('[data-vexp]');
      if (vexpBtn) {
        const ok = await runExport(vexpBtn.dataset.vexp as 'share' | 'save', vexpBtn);
        if (ok && activeShareSheet === shareSh) shareSh.close();
      }
    });
  };

  syncUi();

  q<HTMLElement>('#vpSoundLbl')?.addEventListener('click', (e) => {
    const chk = q<HTMLInputElement>('#vpSoundChk');
    if (chk?.disabled) {
      e.preventDefault();
      const reason = q<HTMLElement>('#vpSoundLbl')?.dataset.reason;
      if (reason) toast(reason);
    }
  });

  q<HTMLInputElement>('#vpSoundChk')?.addEventListener('change', (e) => {
    soundPreviewOn = (e.target as HTMLInputElement).checked;
    shareAudioOverride = null;
    if (!soundPreviewOn) {
      audAbort?.abort();
      audAbort = null;
      audLoading = false;
    }
    syncSoundPlayback(true);
    syncUi();
  });

  const runClipAudioToggle = async (nextInclude: boolean, btn?: HTMLButtonElement | null): Promise<void> => {
    if (!vid || viewIsPreview) return;
    const targetMeta = activeClipMeta();
    const origTxt = btn?.textContent ?? '';
    if (btn) {
      btn.disabled = true;
      btn.textContent = nextInclude ? 'Muxing…' : 'Stripping…';
    }
    try {
      const updated = await gymCam.setClipAudio(targetMeta, nextInclude);
      if (closed) return;
      if (updated?.lanUrl) {
        shareAudioOverride = null;
        if (targetMeta.id === meta!.id) meta = updated;
        else viewSiblingMeta = updated;
        sessionFiles.delete(updated.id);
        clearAngleCache();
        if (updated.hasAudio) {
          if (aud && !aud.paused) aud.pause();
        }
        const resumeTime = Number.isFinite(vid.currentTime) ? vid.currentTime : st.playhead;
        const wasPaused = vid.paused;
        const freshUrl = await fetchBlobUrl(`${updated.lanUrl}?v=${Date.now()}`, updated.bytes);
        if (!closed && freshUrl) {
          if (targetMeta.id === meta!.id) {
            if (freshUrl.objectUrl) {
              if (primaryObjectUrl && primaryObjectUrl !== freshUrl.objectUrl) URL.revokeObjectURL(primaryObjectUrl);
              primaryObjectUrl = freshUrl.objectUrl;
            }
            primaryBlob = freshUrl.blob;
            primaryPlayUrl = freshUrl.playUrl;
          } else {
            setAngleCache(`sib|${updated.id}|${updated.lanUrl}`, {
              ...freshUrl,
              lanUrl: updated.lanUrl,
              fileName: updated.fileName || '',
            });
          }
          viewBlob = freshUrl.blob;
          viewLanUrl = updated.lanUrl;
          restoreAfterLoad = { time: resumeTime, paused: wasPaused };
          vid.autoplay = !wasPaused;
          vid.src = freshUrl.playUrl;
          vid.load();
        }
        toast(updated.hasAudio ? 'Room audio added to clip' : 'Sound stripped — silent MP4 saved');
      } else {
        if (btn) btn.textContent = origTxt;
        toast(nextInclude ? 'Room audio unavailable for this clip' : 'Could not strip audio');
      }
    } finally {
      if (btn) btn.disabled = false;
    }
    syncUi();
  };

  sh.body.addEventListener('click', async (e) => {
    const t = e.target as HTMLElement;
    if (t.closest('[data-ok]')) { sh.close(); return; }

    const setNav = t.closest<HTMLElement>('[data-vsetnav]')?.dataset.vsetnav;
    if (setNav && resolvedTarget) {
      const targetEntry = setNav === 'prev' ? prevRecEntry : nextRecEntry;
      if (targetEntry) {
        sh.close();
        void playVideo(targetEntry.vidId, {
          target: { session: resolvedTarget.session, se: resolvedTarget.se, set: targetEntry.set },
          setLabel: targetEntry.setLabel,
        });
      }
      return;
    }

    const vsetStep = t.closest<HTMLElement>('[data-vset-step]')?.dataset.vsetStep;
    if (vsetStep) {
      const [fld, dStr] = vsetStep.split(':');
      const delta = Number(dStr) || 0;
      if (fld === 'w') {
        const wInp = q<HTMLInputElement>('#vpSetWInp');
        if (wInp) wInp.value = String(Math.max(0, (Number(wInp.value) || 0) + delta));
      } else if (fld === 'r') {
        const rInp = q<HTMLInputElement>('#vpSetRInp');
        if (rInp) rInp.value = String(Math.max(0, Math.round((Number(rInp.value) || 0) + delta)));
      }
      return;
    }

    const vsetEditAct = t.closest<HTMLElement>('[data-vsetedit]')?.dataset.vsetedit;
    if (vsetEditAct && set && resolvedTarget) {
      if (vsetEditAct === 'cancel') {
        setEditOpen = false;
        syncUi();
        return;
      }
      if (vsetEditAct === 'save') {
        const wInp = q<HTMLInputElement>('#vpSetWInp');
        const rInp = q<HTMLInputElement>('#vpSetRInp');
        const u = liftSettings().unit;
        const wDisp = wInp && wInp.value.trim() !== '' ? Math.max(0, Number(wInp.value)) : null;
        const rVal = rInp && rInp.value.trim() !== '' ? Math.max(0, Math.round(Number(rInp.value))) : null;
        set.w = wDisp != null && Number.isFinite(wDisp) && wDisp > 0 ? fromDisplay(wDisp, u) : (ex.type === 'bodyweight' ? 0 : null);
        set.wAuto = false;
        set.r = rVal != null && Number.isFinite(rVal) ? rVal : set.r;
        set.rAuto = false;
        lifts.saveSession(resolvedTarget.session, true);
        setEditOpen = false;
        syncUi();
        toast(`Updated log · ${formatSetTxt()}`);
        return;
      }
    }

    const vp = t.closest<HTMLElement>('[data-vp]')?.dataset.vp;
    if (vp === 'path') {
      pathCtl?.toggle(pathClip());
      return;
    }
    if (vp === 'edit') {
      editMode = !editMode;
      if (editMode) {
        pendingEdge = null;
        startConfirmed = false;
      } else {
        if (startConfirmed && isTrimDirty(st)) {
          void saveCurrentTrim();
          return;
        }
        pendingEdge = null;
        startConfirmed = false;
        if (isTrimDirty(st)) st = revertUnsavedTrim(st);
        else st = { ...st, focus: 'playhead' };
        refreshRailView(false);
      }
      syncUi();
      return;
    }

    const trimConfirm = t.closest<HTMLElement>('[data-vtrim-confirm]')?.dataset.vtrimConfirm;
    if (trimConfirm && vid) {
      if (trimConfirm === 'start') {
        startConfirmed = true;
        pendingEdge = null;
        st = { ...st, focus: 'playhead' };
        toast(`Start set · ${fmtPreciseTime(st.start)}`);
        syncUi();
      } else if (trimConfirm === 'end') {
        void saveCurrentTrim();
      }
      return;
    }
    if (vp === 'editset' && set && resolvedTarget) {
      setEditOpen = !setEditOpen;
      if (setEditOpen) {
        const wInp = q<HTMLInputElement>('#vpSetWInp');
        const rInp = q<HTMLInputElement>('#vpSetRInp');
        if (wInp) wInp.value = set.w ? String(toDisplay(set.w, liftSettings().unit)) : '';
        if (rInp) rInp.value = String(set.r ?? 0);
      }
      syncUi();
      return;
    }
    if (vp === 'compare') {
      const curMeta = activeClipMeta();
      const match = findPrComparisonClip(lifts.finished(), lifts.videos, curMeta, set, ex, liftSettings().unit) ?? prMatch;
      if (!match) { toast('No PR comparison clip found'); return; }
      if (vid && !vid.paused) vid.pause();
      void openCompareVideoSheet(curMeta, match.video, {
        exName: clipTitle,
        leftSubtitle: setTxt ? `CURRENT · ${setTxt}` : 'CURRENT',
        rightBadge: match.rmLabel,
      });
      return;
    }
    if (vp === 'tv') {
      const castMeta = viewSiblingMeta ?? { ...meta!, lanUrl: viewLanUrl || meta!.lanUrl, camera: viewCam || meta!.camera };
      const setClips = (set?.vids ?? []).map((vidId) => lifts.videos.get(vidId)).filter((v): v is VideoMeta => !!v);
      const prefCams = se ? camsForExercise(ex, lifts.row(se.exId), se, gymCam.cameras) : undefined;
      const views = orderedRecordedViews(setClips.length ? setClips : [castMeta], prefCams);
      const vIdx = views.findIndex(
        (v) => v.id === castMeta.id || (v.camera ?? '').trim().toLowerCase() === (castMeta.camera ?? '').trim().toLowerCase(),
      );
      const ok = castClipToWallboard(
        castMeta,
        {
          rate: speed,
          exName: clipTitle,
          setLabel: ctx?.setLabel || setTxt,
          trimStartSec: isTrimmed(st) ? roundMs(st.start) : castMeta.trimStartSec,
          trimEndSec: isTrimmed(st) ? roundMs(st.end) : castMeta.trimEndSec,
          ...(views.length > 1 ? { viewIndex: (vIdx >= 0 ? vIdx : 0) + 1, viewCount: views.length } : {}),
        },
      );
      toast(ok ? 'Playing on Wallboard TV' : 'TV replay requires a Gym Cam clip');
      return;
    }
    if (vp === 'share') {
      openClipShareSheet();
      return;
    }

    if (t.closest('[data-vzoom]') && vid) {
      refreshRailView(!railView.zoomed);
      syncUi();
      return;
    }

    if (t.closest('[data-vfocus-cycle]') && vid) {
      vid.pause();
      const nextFocus: TrimFocus = st.focus === 'playhead' ? 'in' : st.focus === 'in' ? 'out' : 'playhead';
      const jump = nextFocus === 'in' ? st.start : nextFocus === 'out' ? st.end : st.playhead;
      st = { ...st, focus: nextFocus, playhead: jump };
      seekVid(st.playhead);
      syncUi();
      return;
    }

    const spd = t.closest<HTMLElement>('[data-vspeed]');
    if (spd && vid) {
      speed = Number(spd.dataset.vspeed);
      vid.playbackRate = speed;
      syncUi();
      return;
    }
    if (t.closest('[data-vplay]') && vid) {
      if (vid.paused) {
        st = resolvePlayStart(st);
        seekVid(st.playhead);
        void vid.play().catch(() => {});
      } else {
        vid.pause();
      }
      syncUi();
      return;
    }
    const step = t.closest<HTMLElement>('[data-vstep]');
    if (step && vid) {
      vid.pause();
      st = stepTrimFrames(st, Number(step.dataset.vstep), FRAME_FPS);
      if (railZoomed && (st.start < railView.start || st.end > railView.end)) {
        refreshRailView(true);
      }
      seekVid(st.playhead);
      syncUi();
      return;
    }

    const vtrim = t.closest<HTMLElement>('[data-vtrim]')?.dataset.vtrim;
    if (vtrim && vid) {
      if (vtrim === 'auto') {
        const autoBtn = q<HTMLButtonElement>('#vpAutoTrim');
        if (autoBtn?.disabled) return;
        const origLabel = autoBtn?.textContent || '⚡ Tighten to lift';
        if (autoBtn) { autoBtn.disabled = true; autoBtn.textContent = 'Detecting lift…'; }
        vid.pause();
        try {
          const res = await gymCam.autoTrimClip(meta!, { equip: ex.equip, exName: ex.name });
          if (closed) return;
          if (!res) {
            toast('OptiPlex offline or clip unavailable');
          } else if (!res.trimmed) {
            toast('Clip is already tight');
          } else {
            const totalDur = st.dur > 0 ? st.dur : (res.durationSec || (Number.isFinite(vid.duration) ? roundMs(vid.duration) : 0));
            const sNew = clamp(roundMs(res.startSec), 0, Math.max(0, totalDur - 0.6));
            const eNew = clamp(roundMs(res.endSec), sNew + 0.5, Math.max(sNew + 0.5, totalDur));
            st = { ...st, dur: totalDur, start: sNew, end: eNew, playhead: sNew, focus: 'playhead' };
            refreshRailView(false);
            seekVid(st.start);
            vid.play().catch(() => {});
            toast(`Tightened to ${(eNew - sNew).toFixed(1)}s — tap Save Trim`);
          }
        } finally {
          if (!closed && autoBtn) { autoBtn.disabled = false; autoBtn.textContent = origLabel; }
        }
      } else if (vtrim === 'reset') {
        const resetBtn = q<HTMLButtonElement>('#vpTrimReset');
        if (resetBtn?.disabled) return;
        if (resetBtn) resetBtn.disabled = true;
        vid.pause();
        st = { ...createTrimState(st.dur), savedStart: 0, savedEnd: st.dur };
        editMode = false;
        pendingEdge = null;
        startConfirmed = false;
        refreshRailView(false);
        seekVid(st.playhead);
        try {
          await persistTrim();
          toast('Trim reset');
        } finally {
          if (resetBtn) resetBtn.disabled = false;
        }
      } else if (vtrim === 'save') {
        await saveCurrentTrim(q<HTMLButtonElement>('#vpTrimSave'));
      }
      syncUi();
      return;
    }

    const angleBtn = t.closest<HTMLButtonElement>('[data-vangle]');
    if (angleBtn?.dataset.vangle) {
      void switchToAngle(angleBtn.dataset.vangle);
      return;
    }

    if (t.closest('[data-vaudio-bake]') && vid && !viewIsPreview) {
      await runClipAudioToggle(true, t.closest<HTMLButtonElement>('button'));
      return;
    }

    if (t.closest('[data-vaudio]') && vid && !viewIsPreview) {
      const targetMeta = activeClipMeta();
      const currentlyBaked = targetMeta.hasAudio === true || (targetMeta.source === 'gymcam' && targetMeta.hasAudio === undefined && targetMeta.id === meta!.id);
      await runClipAudioToggle(!currentlyBaked, t.closest<HTMLButtonElement>('button'));
      return;
    }

    if (t.closest('[data-vcam-saveboth]') && resolvedTarget && viewIsPreview && viewCam) {
      const btn = t.closest<HTMLButtonElement>('button');
      if (btn) { btn.disabled = true; btn.textContent = 'Saving…'; }
      try {
        const saved = await gymCam.saveAdditionalAngle(resolvedTarget, meta!, viewCam);
        if (closed) return;
        if (saved?.lanUrl) {
          viewIsPreview = false;
          viewSiblingMeta = saved;
          viewLanUrl = saved.lanUrl;
          viewFileName = saved.fileName || viewFileName;
          toast(`Saved ${shortCamLabel(viewCam)} angle to set`);
        } else {
          toast(`Could not save ${shortCamLabel(viewCam)} angle`);
        }
      } finally {
        if (btn) { btn.disabled = false; btn.textContent = '+ Save Both'; }
      }
      syncUi();
      return;
    }

    if (t.closest('[data-vcam-swap]') && vid && viewIsPreview && viewCam && meta!.clipStartMs != null && meta!.clipEndMs != null) {
      const targetCam = viewCam;
      const oldShort = shortCamLabel(meta!.camera || 'current');
      const newShort = shortCamLabel(targetCam);
      const ok = await confirmSheet(
        `Replace ${oldShort} with ${newShort}?`,
        'Saves this angle permanently to OptiPlex & Google Drive and removes the old saved clip (14-day raw tape stays intact).',
        'Swap Primary',
        false,
      );
      if (!ok || closed) return;
      const resumeTime = Number.isFinite(vid.currentTime) ? vid.currentTime : st.playhead;
      const wasPaused = vid.paused;
      const btn = t.closest<HTMLButtonElement>('button');
      if (btn) { btn.disabled = true; btn.textContent = 'Swapping…'; }
      try {
        const updated = await gymCam.switchClipCamera(meta!, targetCam);
        if (closed) return;
        if (updated?.lanUrl) {
          meta = updated;
          sessionFiles.delete(id);
          clearAngleCache();
          viewIsPreview = false;
          viewSiblingMeta = null;
          viewCam = updated.camera || targetCam;
          viewLanUrl = updated.lanUrl;
          viewFileName = updated.fileName || '';
          const fileEl = q('#vpFileName');
          if (fileEl) fileEl.textContent = viewFileName;
          pendingSeekSec = null;
          const nextPlayUrl = await resolveLanPlayable(updated.lanUrl, updated.bytes);
          if (!closed && nextPlayUrl) {
            restoreAfterLoad = { time: resumeTime, paused: wasPaused };
            vid.autoplay = !wasPaused;
            vid.src = nextPlayUrl;
            vid.load();
          }
          toast(`Primary angle switched to ${newShort}`);
          void refreshTapeAngles();
        } else {
          toast(`Could not switch primary to ${newShort}`);
        }
      } finally {
        if (btn) { btn.disabled = false; btn.textContent = 'Swap Primary'; }
      }
      syncUi();
      return;
    }

    const vtape = t.closest<HTMLElement>('[data-vtape]');
    if (vtape && vid) {
      const [bStr, aStr] = vtape.dataset.vtape!.split(':');
      const addBefore = Number(bStr);
      const addAfter = Number(aStr);
      const wasPaused = vid.paused;
      const isLegacy = !!meta!.legacyClipId;
      const allTapeBtns = [...sh.body.querySelectorAll<HTMLButtonElement>('[data-vtape]')];
      const clickedBtn = t.closest<HTMLButtonElement>('button');
      const origTxt = clickedBtn?.textContent || '';
      allTapeBtns.forEach((b) => { b.disabled = true; });
      if (clickedBtn) clickedBtn.textContent = 'Extending…';
      const sibs = isLegacy ? [] : [...getSavedSiblings().values()];
      const updated = await gymCam.extendSetClips(meta!, sibs, addBefore, addAfter);
      allTapeBtns.forEach((b) => { b.disabled = false; });
      if (clickedBtn) clickedBtn.textContent = origTxt;
      if (closed) return;
      if (updated?.lanUrl) {
        meta = updated;
        sessionFiles.delete(id);
        for (const sb of sibs) sessionFiles.delete(sb.id);
        clearAngleCache();
        viewIsPreview = false;
        viewSiblingMeta = null;
        viewCam = updated.camera || '';
        viewLanUrl = updated.lanUrl;
        viewFileName = updated.fileName || '';
        const fileEl = q('#vpFileName');
        if (fileEl) fileEl.textContent = viewFileName;
        st = createTrimState(updated.durationSec ?? st.dur, updated.trimStartSec, updated.trimEndSec);
        pendingSeekSec = null;
        restoreAfterLoad = addBefore > 0 ? { time: 0, paused: wasPaused } : null;
        const nextPlayUrl = await resolveLanPlayable(updated.lanUrl, updated.bytes);
        if (!closed && nextPlayUrl) {
          vid.autoplay = !wasPaused;
          vid.src = nextPlayUrl;
          vid.load();
          if (!wasPaused) void vid.play().catch(() => {});
        }
        toast(isLegacy ? 'Extended clip from Raw Video' : (sibs.length ? 'Extended all saved angles from 2-Week Tape' : 'Extended clip from 2-Week Tape'));
        if (!isLegacy) void refreshTapeAngles();
      } else {
        toast(gymCam.lastExtendError || (isLegacy ? 'Raw video unavailable on OptiPlex' : 'Tape window unavailable on OptiPlex'));
      }
      syncUi();
      return;
    }

    if (t.closest('[data-vmanage]') && ctx?.target) {
      if (vid && !vid.paused) vid.pause();
      const beforeIds = [...(ctx.target.set.vids ?? [])].join(',');
      await openSetVideoSheet(ctx.target, ctx.setLabel ?? 'Set', { fromCoachView: true });
      if (closed) return;
      const curIds = (ctx.target.set.vids ?? []).filter((vidId) => lifts.videos.has(vidId));
      const curSig = curIds.join(',');
      if (curSig !== beforeIds) {
        const nextId = curIds.includes(meta!.id) ? meta!.id : curIds[0];
        sh.close();
        if (nextId) void playVideo(nextId, ctx);
      }
      return;
    }

    if (t.closest('[data-vlocal]')) {
      const ok = await openNativeVideoUri(meta!.uri!);
      if (!ok) toast('Local file moved or unavailable — use Google Drive above');
    } else if (t.closest('[data-vedit]')) {
      const v = await promptSheet('Filename or Drive URL', meta!.uri && /^https?:\/\//i.test(meta!.uri) ? meta!.uri : (meta!.fileName ?? ''), 'PXL_20261116_173012345.mp4');
      if (!v) return;
      const isUrl = /^https?:\/\//i.test(v);
      const next: VideoMeta = {
        ...meta!,
        linkOnly: true,
        fileName: isUrl ? v.split('/').pop()?.split('?')[0] || 'Drive video' : v,
        ...(isUrl ? { uri: v } : {}),
      };
      delete next.driveQuery;
      await lifts.saveVideoMeta(next);
      sh.close();
      toast('Video link updated');
      void playVideo(meta!.id, ctx);
    } else if (t.closest('[data-del]')) {
      const targetMeta = activeClipMeta();
      const isGym = targetMeta.source === 'gymcam';
      const angleLbl = targetMeta.camera ? `${shortCamLabel(targetMeta.camera)} ` : '';
      const title = isGym
        ? (targetMeta.guest ? 'Delete Guest Clip?' : `Delete ${angleLbl}clip?`)
        : (targetMeta.linkOnly ? 'Unlink this video?' : 'Delete this video?');
      const msg = isGym
        ? (targetMeta.guest
          ? 'Removes this guest clip from this session, OptiPlex, and Google Drive (your 14-day raw tape stays intact).'
          : `Removes this ${angleLbl}clip from the set, OptiPlex, and Google Drive (any other saved angles & your 14-day raw tape stay intact).`)
        : (targetMeta.linkOnly ? 'Removes this link from the set (keeps the file on your phone & Drive).' : 'It is removed from this phone.');
      const okLbl = (targetMeta.linkOnly && !isGym) ? 'Unlink' : 'Delete';
      if (await confirmSheet(title, msg, okLbl, true)) {
        sessionFiles.delete(targetMeta.id);
        if (isGym) void gymCam.deleteClip(targetMeta);
        await lifts.deleteVideo(targetMeta.id);
        await resetTimerIfIdle(lifts.sessions.get(targetMeta.sessionId));
        const nextVidId = (set?.vids ?? []).find((vidId) => vidId !== targetMeta.id && lifts.videos.has(vidId));
        sh.close();
        toast(isGym ? (targetMeta.guest ? 'Guest clip deleted from session, OptiPlex & Drive' : `${angleLbl}clip deleted from set, OptiPlex & Drive`) : (targetMeta.linkOnly ? 'Video unlinked' : 'Video deleted'));
        if (nextVidId) void playVideo(nextVidId, ctx);
      }
    }
  });
}
