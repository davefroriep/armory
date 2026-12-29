import { fmtPace, paceSecPerMile } from '../domain/gps';
import { type ProgressionAdvice } from '../domain/programs';
import type { Segment } from '../domain/programs';
import { RPE_STEPS, rpeLabel } from '../domain/rpe';
import { computeRuckVertGainFt } from '../domain/ruckHud';
import { patchActivity } from '../intervals/api';
import { calendar, localDate } from '../intervals/calendar';
import { putMeta } from '../store/db';
import { getSettings } from '../store/settings';
import type { Sample, WorkoutMeta } from '../types';
import { buildCardioShareModel } from '../workout/share';
import { discard, syncWorkout } from '../workout/sync';
import { allowNextRoute } from '../main';
import { openCardioShareCard, paintCardioShareCanvas } from './cardioShare';
import { revFooter } from './chrome';
import { esc, hms } from './dom';
import { confirmSheet } from './lifts/kit';

export interface SummaryOpts {
  title: string;
  meta: WorkoutMeta;
  /** [label, value] cards. */
  stats: [string, string][];
  /** Extra HTML between stats and the RPE picker (e.g. HR zone bars). */
  extra?: string;
  backHref?: string;
  /** True for Guest Mode sessions (no save, no RPE upload, no schedule mutation). */
  guest?: boolean;
  /** Optional 1 Hz samples for rendering the live 1080×1350 shareable card preview. */
  samples?: readonly Sample[];
  /** Optional real post-gate segments for accurate interval splits & phase bars. */
  segments?: readonly Segment[];
  /** Optional estimated/measured energy expenditure (kcal). */
  kcal?: number | null;
  /** Optional target progression advice evaluated once the user taps an RPE. */
  progression?: (rpe: number) => ProgressionAdvice | null;
  /** Persists accepted progression when the user taps Save. */
  onApplyProgression?: (adv: ProgressionAdvice) => void;
}

/** Shared end-of-workout screen: share card preview, stats, effort rating, save & upload / discard. */
export function renderSummary(root: HTMLElement, o: SummaryOpts): void {
  const { meta } = o;
  const stats = o.stats.map(([l, v]) => `<div><small>${l}</small><b>${v}</b></div>`).join('');
  const hasCard = !!(o.samples && o.samples.length > 0);
  const settings = getSettings();

  const buildModel = (rpeVal: number | null) =>
    buildCardioShareModel({
      meta,
      samples: o.samples ?? [],
      segments: o.segments,
      ftp: settings.ftp,
      hrMax: settings.hrMax,
      rpeOverride: rpeVal,
      titleOverride: o.title,
      kcal: o.kcal,
    });

  let activePaintSignal: { cancelled: boolean } | null = null;
  const paintCard = (rpeVal: number | null) => {
    if (!hasCard) return;
    const cvs = root.querySelector<HTMLCanvasElement>('#shareCvs');
    const ctx = cvs?.getContext('2d');
    if (!ctx) return;
    if (activePaintSignal) activePaintSignal.cancelled = true;
    activePaintSignal = { cancelled: false };
    void paintCardioShareCanvas(ctx, buildModel(rpeVal), activePaintSignal);
  };

  const cardPreviewHtml = hasCard
    ? `<div class="share-preview-card" id="sharePreview" role="button" tabindex="0" aria-label="Preview and share workout card">
        <canvas class="share-preview-cvs" id="shareCvs" width="1080" height="1350"></canvas>
        <span class="share-preview-hint">Tap card to share</span>
      </div>`
    : '';

  const statsHtml = `<section class="stats${o.stats.length === 4 ? ' four' : ''}">${stats}</section>${o.extra ?? ''}`;
  const metricsBlock = hasCard
    ? `<details class="card sum-details"><summary>Detailed stats &amp; splits</summary><div class="sum-details-body">${statsHtml}</div></details>`
    : statsHtml;

  if (o.guest) {
    root.innerHTML = `<main class="page summary">
      ${hasCard ? cardPreviewHtml : `<h1 class="sum-title">${esc(o.title)}</h1><div class="sum-sub">${new Date(meta.startEpochMs).toLocaleString([], { weekday: 'short', hour: 'numeric', minute: '2-digit' })} · ${hms(meta.seconds)}</div>`}
      ${metricsBlock}
      <div class="status guest-stat">Guest session · Not saved to Dave's log or uploaded to Intervals.icu</div>
      <div class="sum-foot">
        ${hasCard
          ? `<div class="sum-sec-row"><button class="btn" type="button" data-act="share-card">Share workout card</button><a class="btn primary" id="guestDone" href="${esc(o.backHref ?? '#/')}">Done</a></div>`
          : `<a class="btn primary big" id="guestDone" href="${esc(o.backHref ?? '#/')}">Done</a>`}
        ${revFooter()}
      </div>
    </main>`;
    paintCard(null);
    const openGuestShare = () => void openCardioShareCard(buildModel(null), meta.startEpochMs, () => paintCard(null));
    root.querySelector('#sharePreview')?.addEventListener('click', openGuestShare);
    root.querySelector('[data-act="share-card"]')?.addEventListener('click', openGuestShare);
    root.querySelector('#guestDone')?.addEventListener('click', () => allowNextRoute());
    return;
  }

  root.innerHTML = `<main class="page summary">
    ${hasCard ? cardPreviewHtml : `<h1 class="sum-title">${esc(o.title)}</h1><div class="sum-sub">${new Date(meta.startEpochMs).toLocaleString([], { weekday: 'short', hour: 'numeric', minute: '2-digit' })} · ${hms(meta.seconds)}</div>`}
    ${metricsBlock}
    <h2 class="sec">HOW HARD WAS IT?</h2>
    <section class="rpe" id="rpe">
      ${RPE_STEPS.map((s) => `<button data-rpe="${s.value}" class="rpe-${s.value}">${s.label}</button>`).join('')}
    </section>
    <div id="progBox"></div>
    <div class="sum-foot">
      <div id="saveBox">
        <button class="btn primary big" id="save" disabled>Save &amp; upload to Intervals.icu</button>
        ${hasCard
          ? `<div class="sum-sec-row"><button class="btn" type="button" data-act="share-card">Share workout card</button><button class="btn danger" id="discard">Discard workout</button></div>`
          : `<button class="btn danger" id="discard">Discard workout</button>`}
      </div>
      ${revFooter()}
    </div>
  </main>`;

  let rpe = 0;
  let currentAdvice: ProgressionAdvice | null = null;
  let syncChain: Promise<WorkoutMeta> = Promise.resolve(meta);
  let lastProgNote = '';
  paintCard(null);

  const fmtMinSec = (sec: number): string => `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, '0')}`;
  const buildIntervalsDesc = (m: WorkoutMeta): string => {
    const samps = o.samples ?? [];
    if (m.equipment === 'strength') {
      return `Armory Fit • ${m.name} • ${fmtMinSec(m.seconds)} • avg HR ${Math.round(m.avgHr)} • max HR ${Math.round(m.maxHr)}`
        + (o.kcal ? ` • ~${o.kcal} kcal` : '')
        + (m.rpe ? ` • RPE ${m.rpe}/10` : '')
        + (m.distanceM ? ` • ${(m.distanceM / 1609.344).toFixed(2)} mi` : '')
        + (m.notes ? ` • ${m.notes}` : '');
    }
    if (m.equipment === 'treadmill') {
      const hasGps = !!m.outdoor || samps.some((s) => s.lat !== undefined);
      const distM = m.distanceM ?? (samps.length ? samps[samps.length - 1].dist : 0);
      const distMi = distM / 1609.344;
      const avgMph = m.seconds > 0 && distM > 0 ? (distM / m.seconds) * 2.236936 : 0;
      const pace = fmtPace(paceSecPerMile(m.seconds, distM));
      const incSamps = samps.filter((s) => s.inc !== undefined);
      const avgInc = incSamps.length ? incSamps.reduce((a, s) => a + (s.inc ?? 0), 0) / incSamps.length : 0;
      const elevFt = computeRuckVertGainFt(samps);
      return [
        `Armory Fit • ${fmtMinSec(m.seconds)}`,
        distMi > 0 ? `${distMi.toFixed(2)} mi` : '',
        avgMph > 0 ? `${avgMph.toFixed(1)} mph (${pace}/mi)` : '',
        !hasGps && avgInc > 0.05 ? `avg ${avgInc.toFixed(1)}%` : '',
        elevFt > 0 ? `+${elevFt} ft` : '',
        m.avgHr > 0 ? `avg HR ${Math.round(m.avgHr)}` : '',
        m.rpe ? `RPE ${m.rpe}/10` : '',
        m.notes ?? '',
      ].filter(Boolean).join(' • ');
    }
    return `Armory Fit • ${fmtMinSec(m.seconds)} • avg ${Math.round(m.avgW)} W • ${Math.round(m.kj)} kJ`
      + (m.rpe ? ` • RPE ${m.rpe}/10` : '')
      + (m.notes ? ` • ${m.notes}` : '');
  };

  const renderSavedBox = (r: WorkoutMeta, rpeVal: number): void => {
    const box = root.querySelector<HTMLElement>('#saveBox');
    if (!box) return;
    if (r.upload === 'done') {
      box.innerHTML = `<div class="status ok">✓ Synced to Intervals.icu · ${esc(rpeLabel(rpeVal))} (RPE ${rpeVal})${lastProgNote}</div>
        <div class="sum-sec-row">
          ${hasCard ? `<button class="btn" type="button" data-act="share-card">Share workout card</button>` : ''}
          <a class="btn" href="https://intervals.icu/activities/${esc(r.activityId ?? '')}" target="_blank" rel="noopener">Open in Intervals.icu</a>
        </div>
        <a class="btn primary big" href="#/">Done</a>`;
    } else {
      box.innerHTML = `<div class="status warn">Saved on this phone.${lastProgNote ? ` ${lastProgNote}.` : ''} Upload didn’t go through:<br><small>${esc(r.lastError ?? 'unknown error')}</small><br><small>It will retry automatically next time you open the app.</small></div>
        ${hasCard
          ? `<div class="sum-sec-row"><button class="btn" type="button" data-act="share-card">Share workout card</button><a class="btn primary" href="#/">Done</a></div>`
          : `<a class="btn primary big" href="#/">Done</a>`}`;
    }
  };

  const openShare = () => {
    if (!hasCard) return;
    const rpeVal = rpe || meta.rpe;
    void openCardioShareCard(buildModel(rpeVal), meta.startEpochMs, () => paintCard(rpeVal));
  };
  root.querySelector('#sharePreview')?.addEventListener('click', openShare);
  root.querySelector('#sharePreview')?.addEventListener('keydown', (ev) => {
    if ((ev as KeyboardEvent).key === 'Enter' || (ev as KeyboardEvent).key === ' ') {
      ev.preventDefault();
      openShare();
    }
  });
  root.querySelector('main.summary')?.addEventListener('click', (ev) => {
    if ((ev.target as HTMLElement).closest('[data-act="share-card"]')) openShare();
  });

  const q = <T extends HTMLElement>(id: string) => root.querySelector<T>('#' + id)!;
  q('rpe').addEventListener('click', (ev) => {
    const b = (ev.target as HTMLElement).closest<HTMLElement>('[data-rpe]');
    if (!b) return;
    rpe = Number(b.dataset.rpe);
    root.querySelectorAll('#rpe button').forEach((x) => x.classList.toggle('on', x === b));
    paintCard(rpe);
    const saveBtn = root.querySelector<HTMLButtonElement>('#save');
    if (!saveBtn) {
      const nextRpe = rpe;
      syncChain = syncChain.catch(() => meta).then(async () => {
        meta.rpe = nextRpe;
        meta.patched = false;
        meta.upload = 'pending';
        await putMeta(meta, false);
        let r = await syncWorkout(meta);
        if (r.upload === 'done' && r.activityId) {
          try {
            await patchActivity(r.activityId, { description: buildIntervalsDesc(r), icu_rpe: nextRpe });
          } catch (e) {
            r = { ...r, patched: false, upload: 'pending', lastError: (e as Error).message };
            await putMeta(r, false);
          }
        }
        Object.assign(meta, r);
        renderSavedBox(r, nextRpe);
        return r;
      });
      return;
    }
    saveBtn.disabled = false;
    currentAdvice = o.progression ? o.progression(rpe) : null;
    const progBox = q('progBox');
    if (!currentAdvice) {
      progBox.innerHTML = '';
    } else if (currentAdvice.kind === 'hold' && !(currentAdvice.relatedTargets?.length)) {
      progBox.innerHTML = `<div class="prog-note ok">✓ ${esc(currentAdvice.reason)}</div>`;
    } else {
      const rel = currentAdvice.relatedTargets ?? [];
      const relList = rel.map((u) => `${u.shortLabel} → ${u.nextTarget}`).join(' · ');
      const relLine = rel.length ? `Also calibrates: ${relList} RPM` : '';
      const heading = currentAdvice.kind === 'hold'
        ? `Calibrate Z5 targets`
        : `Next ${esc(o.title)}: ${esc(currentAdvice.nextLabel)}`;
      const subText = currentAdvice.kind === 'hold'
        ? (rel.length ? `${relList} RPM (from recent HR & watts)` : currentAdvice.reason)
        : (relLine ? `${currentAdvice.reason} · ${relLine}` : currentAdvice.reason);
      progBox.innerHTML = `<label class="prog-card ${currentAdvice.kind === 'hold' ? 'bump' : currentAdvice.kind}">
        <span class="prog-txt">
          <b>${heading}</b>
          <small>${esc(subText)}</small>
        </span>
        <input type="checkbox" id="progApply" ${currentAdvice.defaultApply ? 'checked' : ''}>
      </label>`;
    }
  });
  q('discard').addEventListener('click', async () => {
    if (!(await confirmSheet('Discard this workout?', 'It will not be saved or uploaded.', 'Discard', true))) return;
    await discard(meta.id);
    allowNextRoute();
    location.hash = '#/';
  });
  q('save').addEventListener('click', async () => {
    const box = q('saveBox');
    const progApplyEl = root.querySelector<HTMLInputElement>('#progApply');
    const hasActionableProg = !!currentAdvice && (currentAdvice.kind !== 'hold' || (currentAdvice.relatedTargets?.length ?? 0) > 0);
    const progApplied = hasActionableProg && !!progApplyEl?.checked;
    if (progApplied && currentAdvice) o.onApplyProgression?.(currentAdvice);
    const relNote = progApplied && currentAdvice?.relatedTargets?.length
      ? ` (${currentAdvice.relatedTargets.map((u) => `${u.shortLabel} ${u.nextTarget}`).join(' · ')})`
      : '';
    const progNote = progApplied && currentAdvice
      ? (currentAdvice.kind === 'hold'
        ? ` · Z5 synced${esc(relNote)}`
        : ` · Next target: ${esc(currentAdvice.nextLabel)}${esc(relNote)}`)
      : '';
    lastProgNote = progNote;
    root.querySelector('#progBox')?.replaceChildren();
    meta.rpe = rpe; // 3-10 on the backend ("Very easy" = 3 ... "Extreme" = 10)
    meta.status = 'saved';
    meta.patched = false;
    meta.upload = 'pending';
    await putMeta(meta);
    if (meta.planSlot) calendar.markSlotDoneEarly(meta.planSlot, null, localDate(new Date(meta.startEpochMs)));
    box.innerHTML = `<div class="status busy"><span class="spinner"></span> Saving &amp; uploading…</div>`;
    const initialRpe = rpe;
    syncChain = syncWorkout(meta).then((r) => {
      Object.assign(meta, r);
      return r;
    });
    const r = await syncChain;
    renderSavedBox(r, meta.rpe ?? initialRpe);
  });
}
