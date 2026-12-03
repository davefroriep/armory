import { sessionStats } from '../../lifts/calc';
import { gymCam } from '../../lifts/gymCam';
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

  const listEl = sh.body.querySelector<HTMLElement>('[data-list]')!;
  const metaEl = sh.body.querySelector<HTMLElement>('[data-meta]')!;
  const resEl = sh.body.querySelector<HTMLElement>('[data-res]')!;
  const buildBtn = sh.body.querySelector<HTMLButtonElement>('[data-build]')!;
  const soundChk = sh.body.querySelector<HTMLInputElement>('#shareSoundChk')!;

  let building = false;
  let hasResult = false;
  let probing = !gymCam.online;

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

  const offCam = gymCam.changed.on(() => syncBuildBtn());

  const blobUrls: string[] = [];
  const revokeBlobs = (): void => {
    while (blobUrls.length) URL.revokeObjectURL(blobUrls.pop()!);
  };
  const clearResult = (): void => {
    hasResult = false;
    revokeBlobs();
    resEl.innerHTML = '';
  };
  const obs = new MutationObserver(() => {
    if (!document.body.contains(sh.el)) {
      offCam();
      revokeBlobs();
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
          .map(
            (r) =>
              `<label class="shl-row">
                <input type="checkbox" data-clip="${esc(r.key)}"${selected.has(r.key) ? ' checked' : ''}>
                <span class="shl-row-main"><span><b>${esc(r.subLabel)}</b> · ${esc(r.loadLabel)}</span><small>${r.durationSec}s</small></span>
              </label>`,
          )
          .join('');
        return `<div class="shl-ex"><div class="shl-ex-h">${esc(exName)}</div>${rowsHtml}</div>`;
      })
      .join('');
  };

  const paintMeta = (): void => {
    const picked = items.filter((x) => selected.has(x.key));
    const estMb = picked.length * 7.2;
    metaEl.textContent = `${picked.length} clip${picked.length === 1 ? '' : 's'} selected · ~${estMb.toFixed(1)} MB · ${includeAudio ? 'Audio On' : 'Audio Off'} · Auto-deletes in 7 days (re-share anytime from History)`;
    syncBuildBtn();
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
      clearResult();
      paintList();
      paintMeta();
    });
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
