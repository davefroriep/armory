import { bodyProfile, kcalFromSamples } from '../domain/energy';
import { fmtPace, paceSecPerMile } from '../domain/gps';
import { routeFromSamples, routeSvg } from '../domain/route';
import { computeRuckMileSplits, computeRuckVertGainFt } from '../domain/ruckHud';
import { RPE_STEPS, rpeLabel } from '../domain/rpe';
import { hasKey } from '../intervals/api';
import { getMeta, getSamples, metaSaved, putMeta } from '../store/db';
import { getSettings } from '../store/settings';
import { EQUIPMENT_LABEL } from '../types';
import { pullCardioFromIntervals } from '../workout/repair';
import { buildCardioShareModel, type CardioShareModel } from '../workout/share';
import { discard, syncWorkout } from '../workout/sync';
import { openCardioShareCard, paintCardioShareCanvas } from './cardioShare';
import { revFooter, topbar } from './chrome';
import { esc, hms } from './dom';
import { ZONE_COLOR, hrZone } from './hr';
import { confirmSheet, mount, toast } from './lifts/kit';

/** Detailed cardio / outdoor HR workout view with shareable card, HR zones, RPE editing, Intervals link, and Delete. */
export function cardioWorkoutScreen(root: HTMLElement, args: string[]): () => void {
  const id = args[0];
  let dead = false;
  let shareModel: CardioShareModel | null = null;
  let shareStartMs = 0;
  let paintSig: { cancelled: boolean } | null = null;

  const paintPreview = (): void => {
    if (!shareModel) return;
    const ctx = root.querySelector<HTMLCanvasElement>('#shareCvs')?.getContext('2d');
    if (!ctx) return;
    if (paintSig) paintSig.cancelled = true;
    paintSig = { cancelled: false };
    void paintCardioShareCanvas(ctx, shareModel, paintSig);
  };

  return mount(() => {
    const offMeta = metaSaved.on((updated) => {
      if (!dead && updated.id === id) void paint();
    });
    const paint = async (): Promise<void> => {
      const [m, samples] = await Promise.all([getMeta(id), getSamples(id)]);
      if (dead) return;
      if (!m || m.status !== 'saved') {
        location.replace('#/airbike');
        return;
      }
      const settings = getSettings();
      const hrs = samples.filter((x) => x.hr > 30);
      const maxHrCfg = settings.hrMax;
      const secs = [0, 0, 0, 0, 0, 0];
      for (const x of hrs) secs[hrZone(x.hr, maxHrCfg).z]++;
      const totalHr = Math.max(1, secs.slice(1).reduce((a, b) => a + b, 0));
      const zoneBars = hrs.length >= 10
        ? `<section class="card zones"><div class="card-h"><span>HEART RATE ZONES</span></div>${
            [1, 2, 3, 4, 5].map((z) => `<div class="zrow"><span>Z${z}</span><i><u style="width:${(secs[z] / totalHr) * 100}%;background:${ZONE_COLOR[z]}"></u></i><b>${hms(secs[z])}</b></div>`).join('')
          }</section>`
        : '';

      const avgCad = samples.length ? Math.round(samples.reduce((a, x) => a + x.cad, 0) / samples.length) : 0;
      const distM = m.distanceM ?? (samples.length ? samples[samples.length - 1].dist : 0);
      const distMi = distM / 1609.344;
      const avgW = Math.round(m.avgW);
      const maxW = Math.round(m.maxW);
      const avgHr = Math.round(m.avgHr);
      const maxHr = Math.round(m.maxHr);
      const kj = Math.round(m.kj);
      const lastKcal = samples.length ? Math.round(samples[samples.length - 1].kcal) : 0;
      const vertFt = computeRuckVertGainFt(samples);
      const isIndoorRuck = m.programId === 'ruck' && m.equipment === 'treadmill';
      const route = !isIndoorRuck && (m.programId === 'ruck' || m.equipment === 'treadmill')
        ? routeFromSamples(samples, 300)
        : [];
      const hasGps = !!m.outdoor || route.length >= 2;
      const ruckSplits = (m.programId === 'ruck' || (m.equipment === 'treadmill' && distM >= 1609.344))
        ? computeRuckMileSplits(samples)
        : [];
      let statCards: [string, string][];
      if (m.equipment === 'treadmill') {
        const avgMph = m.seconds > 0 && distM > 0 ? (distM / m.seconds) * 2.236936 : 0;
        const incSamps = samples.filter((x) => x.inc !== undefined);
        const avgInc = incSamps.length ? incSamps.reduce((a, x) => a + (x.inc ?? 0), 0) / incSamps.length : 0;
        statCards = [
          ['TIME', hms(m.seconds)],
          ['DIST', `${distMi.toFixed(2)} mi`],
          ['AVG MPH', avgMph > 0 ? `${avgMph.toFixed(1)} mph` : '--'],
          ['PACE /MI', fmtPace(paceSecPerMile(m.seconds, distM))],
          ...(vertFt > 0 || m.programId === 'ruck' || hasGps ? [['VERT GAIN', `+${vertFt} ft`] as [string, string]] : []),
          ...(hasGps ? [] : [['AVG INCLINE', `${avgInc.toFixed(1)}%`] as [string, string]]),
          ['AVG HR', avgHr > 0 ? `${avgHr}` : '--'],
          ['MAX HR', maxHr > 0 ? `${maxHr}` : '--'],
          ['CAL', lastKcal > 0 ? `${lastKcal}` : '--'],
        ];
      } else {
        statCards = [
          ['TIME', hms(m.seconds)],
          avgW > 0 ? ['AVG W', `${avgW} W`] : ['CADENCE', avgCad ? `${avgCad} rpm` : '--'],
          maxW > 0 ? ['MAX W', `${maxW} W`] : ['WORK', kj > 0 ? `${kj} kJ` : '--'],
          avgHr > 0 ? ['AVG HR', `${avgHr}`] : ['MAX HR', maxHr ? `${maxHr}` : '--'],
        ];
        if (avgW > 0 && kj > 0) statCards.push(['WORK', `${kj} kJ`]);
        if (distMi >= 0.05) statCards.push(['DIST', `${distMi.toFixed(2)} mi`]);
        if (route.length >= 2 && distMi >= 0.05) statCards.push(['PACE /MI', fmtPace(paceSecPerMile(m.seconds, distMi * 1609.344))]);
        if (m.programId === 'ruck' && vertFt > 0) statCards.push(['ELEV FT', `+${vertFt} ft`]);
      }
      const routeHtml = route.length >= 2 ? `<section class="card route-card"><div class="card-h"><span>ROUTE</span></div>${routeSvg(route, 340, 220)}</section>` : '';
      const splitsHtml = ruckSplits.length
        ? `<section class="card"><div class="card-h"><span>MILE SPLITS</span></div><div class="rk-splits-list">${ruckSplits.map((sp) =>
            `<div class="rk-split-row"><b>Mile ${sp.mile}</b><span>${sp.paceText} /mi${sp.avgInc != null ? ` · ${sp.avgInc.toFixed(1)}%` : ''}</span><span>${sp.avgHr ? `${sp.avgHr} bpm` : '--'}</span></div>`).join('')}</div></section>`
        : '';

      const prof = bodyProfile(settings);
      const kcal = m.equipment === 'treadmill' && lastKcal > 0
        ? lastKcal
        : m.programId === 'ruck' && prof && samples.length
          ? kcalFromSamples(samples, prof)
          : null;
      shareModel = samples.length
        ? buildCardioShareModel({
            meta: m,
            samples,
            ftp: settings.ftp,
            hrMax: settings.hrMax,
            kcal,
          })
        : null;
      shareStartMs = m.startEpochMs;

      const syncHtml = m.upload === 'done'
        ? `<div class="status ok">✓ Synced to Intervals.icu${m.rpe ? ` · ${esc(rpeLabel(m.rpe))} (RPE ${m.rpe})` : ''}${m.activityId ? ` · <a class="link" target="_blank" rel="noopener" href="https://intervals.icu/activities/${esc(m.activityId)}">Open ↗</a>` : ''}</div>`
        : `<div class="status warn">Saved on this phone.${m.lastError ? ` ${esc(m.lastError)}` : ''} <button class="btn sm" data-act="retry">Retry upload</button></div>`;

      const backTo = m.programId === 'ruck' ? '#/calendar' : m.equipment === 'strength' ? '#/strength/history' : (m.equipment === 'airbike' || m.equipment === 'spin' || m.equipment === 'treadmill') ? `#/${m.equipment}` : '#/';
      const titleLbl = m.programId === 'ruck' ? 'Ruck' : EQUIPMENT_LABEL[m.equipment];
      const detailsHtml = `<section class="stats${statCards.length === 4 ? ' four' : ''}">${statCards.map(([l, v]) => `<div><small>${l}</small><b>${esc(v)}</b></div>`).join('')}</section>
        ${m.notes ? `<section class="card"><div class="card-h"><span>SPLITS &amp; RECOVERY</span></div><p class="note-p">${esc(m.notes)}</p></section>` : ''}
        ${routeHtml}
        ${splitsHtml}
        ${zoneBars}`;

      const canResync = !!m.activityId && hasKey();
      const actionRowHtml = shareModel && canResync
        ? `<div class="sum-sec-row"><button class="btn" type="button" data-act="share">Share card</button><button class="btn" type="button" data-act="resync">Re-sync Intervals</button></div>`
        : shareModel
          ? `<button class="btn big" type="button" data-act="share">Share workout card</button>`
          : canResync
            ? `<button class="btn big" type="button" data-act="resync">Re-sync from Intervals.icu</button>`
            : '';

      root.innerHTML = `${topbar({ back: backTo, title: titleLbl, share: !!shareModel })}
        <main class="page summary">
          ${shareModel
            ? `<div class="share-preview-card" id="sharePreview" role="button" tabindex="0" aria-label="Preview and share workout card">
                <canvas class="share-preview-cvs" id="shareCvs" width="1080" height="1350"></canvas>
                <span class="share-preview-hint">Tap card to share</span>
              </div>
              <details class="card sum-details"><summary>Detailed stats &amp; splits</summary><div class="sum-details-body">${detailsHtml}</div></details>`
            : `<h1 class="sum-title">${esc(m.name)}</h1>
              <div class="sum-sub">${new Date(m.startEpochMs).toLocaleString([], { weekday: 'long', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}</div>
              ${detailsHtml}`}
          ${syncHtml}
          <h2 class="sec">EFFORT RATING (RPE)</h2>
          <section class="rpe" id="rpe">${RPE_STEPS.map((r) => `<button data-rpe="${r.value}" class="rpe-${r.value}${m.rpe === r.value ? ' on' : ''}">${r.label}</button>`).join('')}</section>
          ${actionRowHtml}
          <button class="btn danger big" type="button" data-act="del">Delete workout</button>
          ${revFooter()}
        </main>`;

      paintPreview();
    };
    void paint();

    const onKeydown = (e: KeyboardEvent): void => {
      if (dead) return;
      if ((e.key === 'Enter' || e.key === ' ') && (e.target as HTMLElement).closest('#sharePreview') && shareModel) {
        e.preventDefault();
        void openCardioShareCard(shareModel, shareStartMs, paintPreview);
      }
    };
    root.addEventListener('keydown', onKeydown);

    let busy = false;
    const onClick = async (e: MouseEvent): Promise<void> => {
      if (dead) return;
      const t = e.target as HTMLElement;
      if ((t.closest('#sharePreview') || t.closest('[data-act="share"]')) && shareModel) {
        void openCardioShareCard(shareModel, shareStartMs, paintPreview);
        return;
      }
      if (busy) return;
      const rpe = t.closest<HTMLElement>('[data-rpe]');
      const actBtn = t.closest<HTMLButtonElement>('[data-act]');
      const act = actBtn?.dataset.act;
      if (!rpe && !act) return;
      busy = true;
      try {
        const m = await getMeta(id);
        if (dead || !m) return;
        if (rpe) {
          m.rpe = Number(rpe.dataset.rpe);
          m.patched = false;
          m.upload = 'pending';
          await putMeta(m);
          if (dead) return;
          root.querySelectorAll('#rpe button').forEach((b) => b.classList.toggle('on', b === rpe));
          await syncWorkout(m);
          if (dead) return;
          toast(`Saved RPE ${m.rpe}/10`);
          void paint();
          return;
        }
        if (act === 'retry') {
          if (actBtn) {
            actBtn.disabled = true;
            actBtn.textContent = 'Uploading…';
          }
          try {
            const res = await syncWorkout(m);
            if (dead) return;
            toast(res.upload === 'done' ? 'Synced to Intervals.icu' : (res.lastError || 'Sync failed'));
            void paint();
          } finally {
            if (!dead && actBtn?.isConnected) {
              actBtn.disabled = false;
              actBtn.textContent = 'Retry upload';
            }
          }
          return;
        }
        if (act === 'resync' && m.activityId) {
          const origText = actBtn?.textContent ?? 'Re-sync Intervals';
          if (actBtn) {
            actBtn.disabled = true;
            actBtn.textContent = 'Syncing…';
          }
          try {
            const out = await pullCardioFromIntervals({ workoutId: m.id, activityId: m.activityId });
            if (dead) return;
            if (out) {
              toast('Updated from Intervals.icu');
              void paint();
            } else {
              toast('Nothing new returned from Intervals.icu');
            }
          } catch (err) {
            if (!dead) toast((err as Error)?.message || 'Intervals.icu sync failed');
          } finally {
            if (!dead && actBtn?.isConnected) {
              actBtn.disabled = false;
              actBtn.textContent = origText;
            }
          }
          return;
        }
        if (act === 'del') {
          const backTo = m.programId === 'ruck' ? '#/calendar' : m.equipment === 'strength' ? '#/strength/history' : (m.equipment === 'airbike' || m.equipment === 'spin' || m.equipment === 'treadmill') ? `#/${m.equipment}` : '#/';
          if (await confirmSheet('Delete workout?', 'Removes this workout and its 1 Hz samples from your phone. Any Intervals.icu copy stays.', 'Delete', true)) {
            await discard(id);
            if (dead) return;
            toast('Workout deleted');
            location.hash = backTo;
          }
        }
      } finally {
        busy = false;
      }
    };
    root.addEventListener('click', onClick);
    return () => {
      dead = true;
      offMeta();
      root.removeEventListener('keydown', onKeydown);
      root.removeEventListener('click', onClick);
      if (paintSig) paintSig.cancelled = true;
    };
  });
}
