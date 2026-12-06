import { LeaveGuard } from './leaveGuard';
import { hrFresh, live, mergeNativeHr } from '../ble/telemetry';
import { ensureSensors } from '../ble/sources';
import { attachNativeTelemetryTap, getNativeTelemetry, isNative, workoutService } from '../native/service';
import { bodyProfile, kcalFromSamples } from '../domain/energy';
import { fmtMiles, fmtPace, paceSecPerMile } from '../domain/gps';
import { routeFromSamples, routeSvg } from '../domain/route';
import { formatRuckTarget, loadRuckTarget, saveRuckTarget } from '../domain/ruckTarget';
import { GpsTracker } from '../workout/gps';
import { allMeta, getMeta, getSamples } from '../store/db';
import { getSettings } from '../store/settings';
import { discard } from '../workout/sync';
import { Recorder } from '../workout/recorder';
import { allowNextRoute } from '../main';
import { revFooter, topbar, wireChips } from './chrome';
import { $, esc, hms, mmss } from './dom';
import { ZONE_COLOR, hrZone } from './hr';
import { confirmSheet, toast } from './lifts/kit';
import { renderSummary } from './summaryView';
import { buildCardioHrZones } from '../wallboard/cardioMetrics';
import { setWallboardCardioState } from '../wallboard/state';

const PACK_OPTIONS = [0, 10, 15, 20, 25, 30, 35, 45];

/**
 * Outdoor Ruck / HR-only logger (`#/strength/hr`) powered by the Polar H10 chest strap.
 * Records 1 Hz HR + Keytel kcal and uploads to Intervals.icu as a Walk/Hike activity.
 */
export function strengthHrScreen(root: HTMLElement, query?: URLSearchParams): () => void {
  ensureSensors({ bike: false });

  let tgt = loadRuckTarget();
  const planSlot = query?.get('pick') || null;
  let rec: Recorder | null = null;
  let gps: GpsTracker | null = null;
  let starting = false;
  let state: 'ready' | 'running' | 'paused' | 'summary' = 'ready';
  let t0 = 0;
  let accMs = 0;
  let timer: ReturnType<typeof setInterval> | null = null;
  let lock: WakeLockSentinel | null = null;
  let lastSvc = 0;
  let dead = false;
  let finishing = false;
  let drainingNative = false;
  let offChips: (() => void) | null = null;
  let offRec: (() => void) | null = null;
  const guard = new LeaveGuard(() => state === 'running' || state === 'paused');

  const sessionTitle = (): string => (tgt.packLb > 0 ? `Ruck · ${tgt.packLb} lb` : 'Ruck') + (tgt.mode === 'indoor' ? ' · Indoor' : '');
  const persist = (): void => saveRuckTarget(tgt);
  const elapsed = () => (accMs + (state === 'running' ? Date.now() - t0 : 0)) / 1000;

  const paintReady = () => {
    const chips = PACK_OPTIONS.map((w) =>
      `<button class="fchip${tgt.packLb === w ? ' on' : ''}" type="button" data-pack="${w}">${w === 0 ? 'No pack' : `${w} lb`}</button>`,
    ).join('');
    root.innerHTML = `${topbar({ back: '#/', title: 'Ruck', cog: true })}
      <main class="page">
        <section class="card" id="tgtCard">
          <div class="card-h"><span>RUCK TARGET${planSlot ? ' · PLANNED' : ''}</span></div>
          <div class="chips-row"><button class="fchip${tgt.mode === 'outdoor' ? ' on' : ''}" type="button" data-mode="outdoor">Outdoor</button><button class="fchip${tgt.mode === 'indoor' ? ' on' : ''}" type="button" data-mode="indoor">Indoor</button></div>
          <div class="rk-row"><span>Time</span><div class="rk-step"><button class="stp" type="button" data-min="-5" aria-label="Less time">−</button><b id="rkMin">${tgt.minutes > 0 ? `${tgt.minutes} min` : 'none'}</b><button class="stp" type="button" data-min="5" aria-label="More time">+</button></div></div>
          <div class="rk-row"><span>Distance</span><div class="rk-step"><input id="rkMi" type="number" inputmode="decimal" min="0" step="0.25" placeholder="none" value="${tgt.miles ?? ''}" aria-label="Distance in miles"><em>mi</em></div></div>
          <div class="card-h"><span>PACK WEIGHT</span></div>
          <div class="chips-row wrap">${chips}</div>
          <p class="hint">${tgt.mode === 'outdoor' ? 'Outdoor: logs 1 Hz Polar H10 heart rate + GPS distance &amp; route map.' : 'Indoor: logs 1 Hz Polar H10 heart rate (smart-treadmill speed/incline link pending ESP32 pod).'}</p>
        </section>
        <section class="card strength">
          <small class="lbl">HEART RATE</small>
          <div class="hr-big" id="hrBig">--</div>
          <div class="hr-sub" id="hrSub">connect your Polar H10</div>
          <div class="strip s3">
            <div><small>ELAPSED</small><b id="sEl">0:00</b></div>
            <div><small>AVG HR</small><b id="sAvg">--</b></div>
            <div><small>MAX HR</small><b id="sMax">--</b></div>
          </div>
          <div class="strip s3" id="gpsStrip"${tgt.mode === 'outdoor' ? '' : ' hidden'}>
            <div><small>DISTANCE</small><b id="gDist">--</b></div>
            <div><small>PACE /MI</small><b id="gPace">--:--</b></div>
            <div><small>GPS</small><b id="gSt">ready</b></div>
          </div>
          <div class="hr-sub" id="sTgt"></div>
        </section>
        <div class="ctrl nopad">
          <button class="go" id="go">START ${esc(sessionTitle().toUpperCase())}</button>
        </div>
        <p class="hint c">Logs 1 Hz Polar H10 heart rate + calories to Intervals.icu (Walk activity for ruck/outdoor walks).</p>
        ${revFooter()}
      </main>
      <div class="modal" id="pauseModal" hidden>
        <div class="sheet" role="dialog" aria-modal="true"><h2>Paused</h2><p id="pauseSub"></p>
          <button class="btn primary big" id="resume">Resume</button>
          <button class="btn big" id="finish">Finish session</button>
          <button class="btn danger big" id="discardRuck">Discard workout</button></div></div>`;
    offChips?.();
    offChips = wireChips(root);
    root.querySelectorAll<HTMLElement>('[data-pack]').forEach((b) =>
      b.addEventListener('click', () => {
        if (state !== 'ready') return;
        tgt = { ...tgt, packLb: Number(b.dataset.pack) };
        persist();
        root.querySelectorAll<HTMLElement>('[data-pack]').forEach((x) => x.classList.toggle('on', x === b));
        $('#go', root).textContent = `START ${sessionTitle().toUpperCase()}`;
      }),
    );
    root.querySelectorAll<HTMLElement>('[data-mode]').forEach((b) =>
      b.addEventListener('click', () => {
        if (state !== 'ready') return;
        tgt = { ...tgt, mode: b.dataset.mode === 'indoor' ? 'indoor' : 'outdoor' };
        persist();
        paintReady();
      }),
    );
    root.querySelectorAll<HTMLElement>('[data-min]').forEach((b) =>
      b.addEventListener('click', () => {
        if (state !== 'ready') return;
        tgt = { ...tgt, minutes: Math.max(0, tgt.minutes + Number(b.dataset.min)) };
        persist();
        $('#rkMin', root).textContent = tgt.minutes > 0 ? `${tgt.minutes} min` : 'none';
      }),
    );
    $('#rkMi', root).addEventListener('input', (e) => {
      if (state !== 'ready') return;
      const v = Number((e.target as HTMLInputElement).value);
      tgt = { ...tgt, miles: Number.isFinite(v) && v > 0 ? Math.round(v * 100) / 100 : null };
      persist();
    });
    $('#go', root).addEventListener('click', () => (state === 'ready' ? void start() : pause()));
    $('#resume', root).addEventListener('click', resume);
    $('#finish', root).addEventListener('click', () => void finish());
    $('#discardRuck', root).addEventListener('click', () => void discardSession());
  };

  const paintLive = () => {
    if (state === 'summary') return;
    const hr = hrFresh() ? live.hr : 0;
    const z = hr ? hrZone(hr, getSettings().hrMax) : null;
    const big = $('#hrBig', root);
    big.textContent = hr ? String(hr) : '--';
    big.style.color = z ? ZONE_COLOR[z.z] : '';
    $('#hrSub', root).textContent = z ? `Zone ${z.z} · ${Math.round(z.pct * 100)}% of max` : 'connect your Polar H10';
    const el = elapsed();
    $('#sEl', root).textContent = hms(el);
    if (rec) {
      rec.tick(el, 0);
      $('#sAvg', root).textContent = rec.avgHr ? String(Math.round(rec.avgHr)) : '--';
      $('#sMax', root).textContent = rec.meta.maxHr ? String(Math.round(rec.meta.maxHr)) : '--';
      if (state === 'running' && Date.now() - lastSvc > 5000) {
        lastSvc = Date.now();
        void workoutService.update(`Armory Fit · ${sessionTitle()}`, `${mmss(el)} · ${hr || '--'} BPM`);
      }
    }
    const tg = root.querySelector<HTMLElement>('#sTgt');
    if (tg) {
      const goal = tgt.minutes * 60;
      if (state === 'ready') tg.textContent = '';
      else if (tgt.mode === 'indoor' && goal > 0) {
        // Treadmill: you are standing in one place, so a time-left countdown makes sense.
        tg.textContent = `Target ${formatRuckTarget(tgt)} · ${el >= goal ? 'goal reached' : `${mmss(goal - el)} left`}`;
      } else if (tgt.mode === 'outdoor' && tgt.miles && gps) {
        // Outdoors you may finish anywhere: show progress against the distance target, never a countdown.
        tg.textContent = `${fmtMiles(gps.distM)} of ${tgt.miles} mi · ${formatRuckTarget(tgt)}`;
      } else tg.textContent = `Target ${formatRuckTarget(tgt)}`;
    }
    if (gps) {
      gps.setActive(state === 'running');
      const dm = gps.distM;
      const gd = root.querySelector<HTMLElement>('#gDist');
      if (gd) gd.textContent = `${fmtMiles(dm)} mi`;
      const gp = root.querySelector<HTMLElement>('#gPace');
      if (gp) gp.textContent = fmtPace(paceSecPerMile(el, dm));
      const gs = root.querySelector<HTMLElement>('#gSt');
      if (gs) {
        const fx = gps.latest;
        gs.textContent = gps.status === 'tracking' && fx ? `±${Math.round(fx.acc)} m`
          : gps.status === 'denied' ? 'denied' : gps.status === 'unavailable' ? 'n/a' : 'locating…';
      }
    }
    const go = $('#go', root);
    go.textContent = state === 'ready' ? `START ${sessionTitle().toUpperCase()}` : state === 'paused' ? 'PAUSED' : 'PAUSE';
    go.classList.toggle('pause', state !== 'ready');
    if (state === 'running' || state === 'paused') {
      const samps = rec?.samples ?? [];
      setWallboardCardioState({
        title: sessionTitle(),
        phase: state === 'paused' ? 'PAUSED' : tgt.mode === 'indoor' ? 'INDOOR / RUCK' : 'OUTDOOR / RUCK',
        phaseTone: state === 'paused' ? 'done' : 'work',
        repText: tgt.packLb > 0 ? `${tgt.packLb} lb pack` : 'Bodyweight HR',
        countdownText: hms(el),
        targetText: z ? `Zone ${z.z} · ${Math.round(z.pct * 100)}% HRmax` : 'Polar H10 Live HR',
        watts: 0,
        targetWatts: null,
        rpm: 0,
        targetRpm: null,
        elapsedSec: el,
        kcal: 0,
        z5Sec: 0,
        paused: state === 'paused',
        equipment: 'hr',
        phaseColor: state === 'paused' ? '#64748b' : '#f59e0b',
        countdownLabel: 'ELAPSED',
        nextText: tg?.textContent || '',
        avgHr: Math.round(rec?.avgHr ?? 0),
        maxHr: Math.round(rec?.meta.maxHr ?? 0),
        distMi: gps ? Number((gps.distM / 1609.344).toFixed(2)) : 0,
        hrZones: samps.length ? buildCardioHrZones(samps, getSettings().hrMax) : [0, 0, 0, 0, 0],
      });
    }
  };

  const drainNativeTelemetry = async (sinceMs?: number, timeoutMs = 1000): Promise<void> => {
    if (!isNative() || !rec || drainingNative) return;
    drainingNative = true;
    try {
      const batch = await getNativeTelemetry(sinceMs ?? rec.meta.startEpochMs, timeoutMs);
      if (!batch || dead || !rec) return;
      mergeNativeHr(batch.hr);
      rec.applyNativeTelemetry(batch, getSettings().weightKg ?? 88.5);
    } finally {
      drainingNative = false;
    }
  };

  const attachRecorder = (r: Recorder): void => {
    offRec?.();
    r.onGapDetected = (gapStartMs) => {
      void drainNativeTelemetry(gapStartMs - 5000);
    };
    offRec = r.attach(() => (state === 'running' ? { elapsed: elapsed(), targetRpm: 0 } : null));
  };
  const start = async (): Promise<void> => {
    if (starting || state !== 'ready') return;
    starting = true;
    const go = root.querySelector<HTMLButtonElement>('#go');
    if (go) {
      go.disabled = true;
      go.textContent = tgt.mode === 'outdoor' ? 'LOCATING…' : 'STARTING…';
    }
    try {
      if (tgt.mode === 'outdoor') {
        gps = new GpsTracker();
        const st = await gps.start();
        if (st === 'denied') toast('Location denied: logging heart rate only. Enable it in Android settings for distance & route.');
        else if (st === 'unavailable') toast('GPS unavailable: logging heart rate only.');
      }
      if (dead) { void gps?.stop(); return; }
      const id = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
      const title = sessionTitle();
      rec = new Recorder(id, 'strength', 'ruck', title, null, getSettings().hrMax, undefined, planSlot);
      if (gps) rec.gpsSource = (now) => gps!.track.sample(now);
      rec.meta.notes = [tgt.packLb > 0 ? `Pack weight: ${tgt.packLb} lb` : '', tgt.mode === 'indoor' ? 'Indoor' : 'Outdoor', tgt.miles ? `Target ${tgt.miles} mi` : ''].filter(Boolean).join(' · ');
      const card = root.querySelector<HTMLElement>('#tgtCard');
      if (card) card.hidden = true;
      state = 'running';
      attachRecorder(rec);
      guard.arm();
      t0 = Date.now();
      accMs = 0;
      if (!isNative()) void navigator.wakeLock?.request('screen').then((l) => { lock = l; }).catch(() => {});
      void workoutService.start(`Armory Fit · ${title}`, gps ? 'Logging heart rate + GPS…' : 'Logging heart rate…');
      void attachNativeTelemetryTap();
      paintLive();
    } finally {
      starting = false;
      if (!dead && go?.isConnected) go.disabled = false;
    }
  };
  const pause = () => {
    if (state !== 'running') return;
    accMs += Date.now() - t0;
    state = 'paused';
    $('#pauseSub', root).textContent = `${hms(elapsed())} elapsed`;
    $('#pauseModal', root).hidden = false;
  };
  const resume = () => {
    $('#pauseModal', root).hidden = true;
    t0 = Date.now();
    state = 'running';
    void workoutService.start(`Armory Fit · ${sessionTitle()}`, gps ? 'Logging heart rate + GPS…' : 'Logging heart rate…');
    void attachNativeTelemetryTap();
  };
  const discardSession = async () => {
    if (!(await confirmSheet('Discard workout?', 'Everything recorded so far is lost.', 'Discard', true))) return;
    if (timer) { clearInterval(timer); timer = null; }
    rec?.tick(elapsed(), 0);
    offRec?.();
    offRec = null;
    state = 'summary';
    void gps?.stop();
    guard.dispose();
    setWallboardCardioState(null);
    void workoutService.stop();
    void lock?.release().catch(() => {});
    lock = null;
    $('#pauseModal', root).hidden = true;
    if (rec) {
      await discard(rec.meta.id);
      rec = null;
    }
    allowNextRoute();
    location.hash = '#/';
  };
  const finish = async () => {
    if (finishing) return;
    finishing = true;
    if (state === 'running') accMs += Date.now() - t0;
    rec?.tick(elapsed(), 0);
    await drainNativeTelemetry(rec?.meta.startEpochMs, 900);
    if (dead) return;
    offRec?.();
    offRec = null;
    state = 'summary';
    void gps?.stop();
    guard.disarm();
    setWallboardCardioState(null);
    void workoutService.stop();
    void lock?.release().catch(() => {});
    lock = null;
    offChips?.();
    offChips = null;
    const meta = rec?.finalize();
    if (!rec || !meta || meta.seconds < 5) {
      root.innerHTML = `${topbar({})}<main class="page"><section class="card"><h3>Nothing recorded</h3><p>No heart-rate data was captured.</p><a class="btn primary" href="#/">Back to Home</a></section>${revFooter()}</main>`;
      if (meta) void discard(meta.id);
      return;
    }
    const max = getSettings().hrMax;
    const secs = [0, 0, 0, 0, 0, 0];
    for (const s of rec.samples) if (s.hr > 0) secs[hrZone(s.hr, max).z]++;
    const prof = bodyProfile(getSettings());
    const kcal = prof ? kcalFromSamples(rec.samples, prof) : null;
    const total = Math.max(1, secs.reduce((a, b) => a + b, 0));
    const bars = [1, 2, 3, 4, 5].map((z) =>
      `<div class="zrow"><span>Z${z}</span><i><u style="width:${(secs[z] / total) * 100}%;background:${ZONE_COLOR[z]}"></u></i><b>${mmss(secs[z])}</b></div>`).join('');
    renderSummary(root, {
      title: meta.name,
      meta,
      stats: meta.distanceM
        ? [['DISTANCE', `${fmtMiles(meta.distanceM)} mi`], ['PACE /MI', fmtPace(paceSecPerMile(meta.seconds, meta.distanceM))], ['TIME', hms(meta.seconds)], ['AVG HR', meta.avgHr ? String(Math.round(meta.avgHr)) : '--'], ['MAX HR', meta.maxHr ? String(Math.round(meta.maxHr)) : '--'], ['KCAL', kcal != null ? `~${kcal}` : '--']]
        : [['AVG HR', meta.avgHr ? String(Math.round(meta.avgHr)) : '--'], ['MAX HR', meta.maxHr ? String(Math.round(meta.maxHr)) : '--'], ['TIME', hms(meta.seconds)], ['KCAL', kcal != null ? `~${kcal}` : '--']],
      extra: `${meta.distanceM ? `<section class="card route-card"><div class="card-h"><span>ROUTE</span></div>${routeSvg(routeFromSamples(rec.samples, 300), 340, 220)}</section>` : ''}<section class="card zones"><div class="card-h"><span>TIME IN HR ZONE</span></div>${bars}</section>`,
      backHref: '#/',
      samples: rec.samples,
      kcal,
    });
  };

  paintReady();
  void (async () => {
    const resumeId = query?.get('resume');
    const meta = resumeId
      ? await getMeta(resumeId)
      : (await allMeta()).find((m) => m.status === 'active' && m.programId === 'ruck');
    if (dead || state !== 'ready' || !meta || meta.status !== 'active' || meta.programId !== 'ruck') return;
    const samples = await getSamples(meta.id);
    if (dead || state !== 'ready') return;
    const pm = (meta.notes || meta.name || '').match(/(\d+)\s*lb/i);
    if (pm) {
      const p = Number(pm[1]);
      if (PACK_OPTIONS.includes(p)) tgt = { ...tgt, packLb: p };
    }
    if (/indoor/i.test(meta.name)) tgt = { ...tgt, mode: 'indoor' };
    const outdoorResume = !/indoor/i.test(meta.name);
    root.querySelectorAll<HTMLElement>('[data-pack]').forEach((b) =>
      b.classList.toggle('on', Number(b.dataset.pack) === tgt.packLb),
    );
    rec = new Recorder(meta.id, 'strength', 'ruck', meta.name, meta.eventId, getSettings().hrMax, { meta, samples }, meta.planSlot ?? null);
    const card = root.querySelector<HTMLElement>('#tgtCard');
    if (card) card.hidden = true;
    if (outdoorResume) {
      gps = new GpsTracker();
      gps.seed(samples.length ? samples[samples.length - 1].dist : 0);
      rec.gpsSource = (now) => gps!.track.sample(now);
      void gps.start();
    }
    accMs = samples.length * 1000;
    t0 = Date.now();
    state = 'paused';
    attachRecorder(rec);
    guard.arm();
    $('#pauseSub', root).textContent = `${hms(samples.length)} recovered · ready to resume`;
    $('#pauseModal', root).hidden = false;
    paintLive();
  })();
  timer = setInterval(paintLive, 250);

  const onVis = () => {
    if (!document.hidden && (state === 'running' || state === 'paused')) {
      void drainNativeTelemetry();
    }
  };
  document.addEventListener('visibilitychange', onVis);
  const unload = (e: BeforeUnloadEvent) => { if (state === 'running' || state === 'paused') e.preventDefault(); };
  window.addEventListener('beforeunload', unload);
  return () => {
    dead = true;
    document.removeEventListener('visibilitychange', onVis);
    void gps?.stop();
    if (timer) clearInterval(timer);
    offRec?.();
    guard.dispose();
    setWallboardCardioState(null);
    offChips?.();
    void workoutService.stop();
    void lock?.release().catch(() => {});
    window.removeEventListener('beforeunload', unload);
  };
}
