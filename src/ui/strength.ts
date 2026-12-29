import { audio, buzz } from '../audio/audio';
import { bikeStatusNote, ensureSensors, releaseBike } from '../ble/sources';
import { bikeFrame, bikeFresh, hrFresh, live, mergeNativeHr, resetTreadmillOdometer, setTreadmillPackKg } from '../ble/telemetry';
import { createTreadmillLanFailover, type TreadmillLanFailover } from '../ble/treadmillLan';
import { TreadmillDeckSession } from '../ble/treadmillSession';
import { bodyProfile, kcalFromSamples } from '../domain/energy';
import { M_PER_MILE, fmtMiles, fmtPace, paceSecPerMile } from '../domain/gps';
import { routeFromSamples, routeSvg } from '../domain/route';
import {
  computeRuckAerobicStats, computeRuckHudModel, computeRuckMileSplits, computeRuckVertGainFt,
} from '../domain/ruckHud';
import {
  RUCK_INDOOR_PRESETS, RUCK_OUTDOOR_PRESETS, clampRuckIncline, clampRuckMph, clampRuckPaceSec,
  loadRuckTarget, saveRuckTarget, type RuckTarget,
} from '../domain/ruckTarget';
import { allowNextRoute } from '../main';
import { getNativeTelemetry, isNative } from '../native/service';
import { allMeta, getMeta, getSamples } from '../store/db';
import { getSettings, updateSettings } from '../store/settings';
import { buildCardioHrTrace, buildCardioHrZones } from '../wallboard/cardioMetrics';
import { setWallboardCardioState } from '../wallboard/state';
import { GpsTracker } from '../workout/gps';
import { workoutKeepAlive } from '../workout/keepAlive';
import { Recorder } from '../workout/recorder';
import { discard } from '../workout/sync';
import { revFooter, topbar, wireChips } from './chrome';
import { cardioTabBar } from './cardioAnalytics';
import { $, ICON, esc, hms, mmss } from './dom';
import { ZONE_COLOR, hrZone } from './hr';
import { toast } from './lifts/kit';
import { WorkoutPauseController } from './pauseModal';
import { renderSummary } from './summaryView';
import { LeaveGuard } from './leaveGuard';

const PACK_OPTIONS = [0, 10, 15, 20, 25, 30, 35, 45];
const LB_TO_KG = 0.45359237;

/**
 * Indoor SmartTread & Outdoor GPS Ruck cockpit (`#/strength/hr`).
 * Indoor connects to the Horizon T101 Pod (BLE + LAN failover) + Polar H10 using Pandolf load-carriage kcal.
 * Outdoor connects to Polar H10 + native GPS distance/route tracking.
 */
export function strengthHrScreen(root: HTMLElement, query?: URLSearchParams): () => void {
  let tgt = loadRuckTarget();
  const planSlot = query?.get('pick') || null;
  let rec: Recorder | null = null;
  let gps: GpsTracker | null = null;
  let treadLan: TreadmillLanFailover | null = null;
  let starting = false;
  let state: 'ready' | 'running' | 'paused' | 'summary' = 'ready';
  let t0 = 0;
  let accMs = 0;
  let timer: ReturnType<typeof setInterval> | null = null;
  let lastSvc = 0;
  let dead = false;
  let finishing = false;
  let drainingNativePromise: Promise<void> | null = null;
  let completeShown = false;
  let lastMileChimed = 0;
  let pauseCtl: WorkoutPauseController | null = null;
  let recoveredSubActive = false;
  let offChips: (() => void) | null = null;
  let offRec: (() => void) | null = null;
  let offBikeFrame: (() => void) | null = null;
  let statsCacheKey = '';
  let statsCache: {
    vertGainFt: number;
    aero: ReturnType<typeof computeRuckAerobicStats>;
    splits: ReturnType<typeof computeRuckMileSplits>;
    outdoorKcal: number;
  } = {
    vertGainFt: 0,
    aero: { z2HrPct: null, hrDriftPct: null },
    splits: [],
    outdoorKcal: 0,
  };
  let lastWbPushAt = 0;
  let lastWbSig = '';
  let wbMetricsKey = '';
  let wbMetricsCache: {
    hrZones: [number, number, number, number, number];
    hrTrace: { pts: [number, number][]; min: number; max: number } | null;
  } | null = null;
  const guard = new LeaveGuard(() => state === 'running' || state === 'paused');

  const isIndoor = (): boolean => tgt.mode === 'indoor';
  const treadDeck = new TreadmillDeckSession({
    isEligible: () => isIndoor(),
    onStatus: () => { if (!dead) treadDeck.paintPill(root.querySelector<HTMLElement>('#tnAuto')); },
    onCameOnline: () => {
      if (!dead && state === 'running' && getSettings().autoTreadEnabled) {
        treadDeck.resetDedupe();
        pushRuckDeckTarget(true, true);
      }
    },
  });
  const pushRuckDeckTarget = (immediate: boolean, force = false): void => {
    if (!isIndoor() || state !== 'running') return;
    if (tgt.targetMph == null) {
      void treadDeck.releaseOnPauseOrFinish();
      return;
    }
    void treadDeck.applyTarget(tgt.targetMph, tgt.targetIncline ?? null, { immediate, force, running: true });
  };
  const sessionTitle = (): string => (tgt.packLb > 0 ? `Ruck · ${tgt.packLb} lb` : 'Ruck') + (isIndoor() ? ' · Indoor' : '');
  const persist = (): void => saveRuckTarget(tgt);
  const elapsed = (): number => (accMs + (state === 'running' ? Date.now() - t0 : 0)) / 1000;
  const packKg = (): number => (isIndoor() && tgt.packLb > 0 ? tgt.packLb * LB_TO_KG : 0);

  const syncSensorsForMode = (mode: 'indoor' | 'outdoor'): void => {
    if (mode === 'indoor') {
      ensureSensors({ bike: 'treadmill' });
      if (!treadLan) treadLan = createTreadmillLanFailover();
      treadLan.start();
      treadDeck.attach();
      void treadDeck.probe(true, 1200);
    } else {
      treadLan?.stop();
      void treadDeck.releaseOnPauseOrFinish();
      releaseBike();
      ensureSensors({ bike: false });
      setTreadmillPackKg(0);
    }
  };

  workoutKeepAlive.acquireScreen('ruck-ui');
  syncSensorsForMode(tgt.mode);
  offBikeFrame = bikeFrame.on(() => {
    if (!dead && state === 'running' && isIndoor()) rec?.onFrame();
  });

  const paintReadySensors = (): void => {
    if (state !== 'ready') return;
    const hrEl = root.querySelector<HTMLElement>('#rkReadyHr');
    const treadEl = root.querySelector<HTMLElement>('#rkReadyTread');
    const hr = hrFresh() ? live.hr : 0;
    if (hrEl) {
      const z = hr ? hrZone(hr, getSettings().hrMax) : null;
      hrEl.textContent = hr ? `${hr} bpm · Z${z!.z}` : 'Waiting…';
      hrEl.style.color = z ? ZONE_COLOR[z.z] : '#94a3b8';
    }
    if (treadEl) {
      const bf = bikeFresh();
      treadEl.textContent = bf ? `${(live.spd / 1.609344).toFixed(1)} mph · ${live.incline.toFixed(1)}%` : 'Waiting…';
      treadEl.style.color = bf ? '#86efac' : '#94a3b8';
    }
  };

  const presetMatches = (patch: Partial<RuckTarget>): boolean =>
    (Object.entries(patch) as [keyof RuckTarget, RuckTarget[keyof RuckTarget]][]).every(([k, v]) => tgt[k] === v);

  const paintReady = (): void => {
    const indoor = isIndoor();
    const bodyKg = getSettings().weightKg ?? 88.5;
    const bodyLb = bodyKg > 30 ? bodyKg * 2.20462262 : 195;
    const bwPct = tgt.packLb > 0 ? Math.round((tgt.packLb / bodyLb) * 100) : 0;
    const presets = indoor ? RUCK_INDOOR_PRESETS : RUCK_OUTDOOR_PRESETS;
    const chips = PACK_OPTIONS.map((w) =>
      `<button class="fchip${tgt.packLb === w ? ' on' : ''}" type="button" data-pack="${w}">${w === 0 ? 'No pack' : `${w} lb`}</button>`,
    ).join('');

    const targetRows = indoor
      ? `<div class="rk-row">
          <span>Target Speed${tgt.targetMph != null ? ` (${fmtPace(3600 / tgt.targetMph)}/mi)` : ''}</span>
          <div class="rk-step">
            <button class="stp" type="button" data-mph="-0.2" aria-label="Slower speed">−</button>
            <b id="rkMph">${tgt.targetMph != null ? `${tgt.targetMph.toFixed(1)} mph` : 'Free'}</b>
            <button class="stp" type="button" data-mph="0.2" aria-label="Faster speed">+</button>
            <button class="rk-free-btn${tgt.targetMph == null ? ' on' : ''}" type="button" id="rkMphFree">Free</button>
          </div>
        </div>
        <div class="rk-row">
          <span>Target Grade</span>
          <div class="rk-step">
            <button class="stp" type="button" data-inc="-1" aria-label="Lower incline">−</button>
            <b id="rkInc">${tgt.targetIncline != null ? `${tgt.targetIncline.toFixed(1)}%` : 'Free'}</b>
            <button class="stp" type="button" data-inc="1" aria-label="Higher incline">+</button>
            <button class="rk-free-btn${tgt.targetIncline == null ? ' on' : ''}" type="button" id="rkIncFree">Free</button>
          </div>
        </div>`
      : `<div class="rk-row">
          <span>Target Pace</span>
          <div class="rk-step">
            <button class="stp" type="button" data-pace="-30" aria-label="Faster pace">−</button>
            <b id="rkPace">${tgt.targetPaceSec != null ? `${fmtPace(tgt.targetPaceSec)}/mi` : 'Open'}</b>
            <button class="stp" type="button" data-pace="30" aria-label="Slower pace">+</button>
            <button class="rk-free-btn${tgt.targetPaceSec == null ? ' on' : ''}" type="button" id="rkPaceOpen">Open</button>
          </div>
        </div>`;

    const titleText = indoor
      ? (tgt.packLb > 0 ? `START INDOOR · ${tgt.packLb} LB` : 'START INDOOR RUCK')
      : (tgt.packLb > 0 ? `START OUTDOOR · ${tgt.packLb} LB` : 'START OUTDOOR RUCK');
    root.innerHTML = `${topbar({ back: '#/', title: indoor ? 'Indoor Ruck' : 'Outdoor Ruck', bike: indoor, room: indoor, cog: true })}
      <main class="page has-tabs">
        <div class="seg" role="tablist" aria-label="Ruck environment">
          <button type="button" class="${indoor ? 'on' : ''}" data-mode="indoor">Indoor · SmartTread</button>
          <button type="button" class="${!indoor ? 'on' : ''}" data-mode="outdoor">Outdoor · GPS</button>
        </div>
        <section class="card" id="tgtCard">
          <div class="card-h"><span>QUICK PRESETS${planSlot ? ' · PLANNED' : ''}</span></div>
          <div class="rk-presets">${presets.map((p) =>
            `<button type="button" class="rk-preset${presetMatches(p.patch) ? ' on' : ''}" data-preset="${p.id}"><b>${esc(p.label)}</b><small>${esc(p.sub)}</small></button>`).join('')}</div>
          <div class="card-h"><span>PACK WEIGHT${bwPct ? ` · ${bwPct}% BW` : ''}</span></div>
          <div class="chips-row wrap">${chips}</div>
          <div class="rk-row"><span>Time Goal</span><div class="rk-step"><button class="stp" type="button" data-min="-5" aria-label="Less time">−</button><b id="rkMin">${tgt.minutes > 0 ? `${tgt.minutes} min` : 'none'}</b><button class="stp" type="button" data-min="5" aria-label="More time">+</button></div></div>
          <div class="rk-row"><span>Distance Goal</span><div class="rk-step"><input id="rkMi" type="number" inputmode="decimal" min="0" step="0.25" placeholder="none" value="${tgt.miles ?? ''}" aria-label="Distance in miles"><em>mi</em></div></div>
          ${targetRows}
          <p class="hint">${indoor
            ? 'SmartTread: logs live Horizon T101 speed, incline, distance, vertical climb &amp; Pandolf load-carriage kcal + Polar H10 HR.'
            : 'Outdoor GPS: logs 1 Hz Polar H10 HR, GPS pace, elevation gain, mile splits &amp; route map.'}</p>
        </section>
        <section class="rk-live-ready">
          <div><small>POLAR H10</small><br><b id="rkReadyHr">Waiting…</b></div>
          ${indoor ? `<div style="text-align:right"><small>SMARTTREAD</small><br><b id="rkReadyTread">Waiting…</b></div>` : `<div style="text-align:right"><small>GPS</small><br><b>Ready on start</b></div>`}
        </section>
        <div class="ctrl nopad">
          <button class="go rk-go" id="go">${esc(titleText)}</button>
        </div>
        <p class="hint c">Syncs to Intervals.icu as a Walk activity + streams live Ruck Coach view to TV Wallboard.</p>
        ${revFooter()}
      </main>
      ${cardioTabBar('ruck', 'train')}`;

    offChips?.();
    offChips = wireChips(root);
    paintReadySensors();

    root.querySelectorAll<HTMLElement>('[data-mode]').forEach((b) =>
      b.addEventListener('click', () => {
        if (state !== 'ready') return;
        const nextMode = b.dataset.mode === 'indoor' ? 'indoor' : 'outdoor';
        if (nextMode === tgt.mode) return;
        tgt = { ...tgt, mode: nextMode };
        persist();
        syncSensorsForMode(nextMode);
        paintReady();
      }),
    );

    root.querySelectorAll<HTMLElement>('[data-preset]').forEach((b) =>
      b.addEventListener('click', () => {
        if (state !== 'ready') return;
        const preset = presets.find((x) => x.id === b.dataset.preset);
        if (!preset) return;
        tgt = { ...tgt, ...preset.patch };
        persist();
        paintReady();
      }),
    );

    root.querySelectorAll<HTMLElement>('[data-pack]').forEach((b) =>
      b.addEventListener('click', () => {
        if (state !== 'ready') return;
        tgt = { ...tgt, packLb: Number(b.dataset.pack) };
        persist();
        paintReady();
      }),
    );

    root.querySelectorAll<HTMLElement>('[data-min]').forEach((b) =>
      b.addEventListener('click', () => {
        if (state !== 'ready') return;
        tgt = { ...tgt, minutes: Math.max(0, tgt.minutes + Number(b.dataset.min)) };
        persist();
        paintReady();
      }),
    );

    $('#rkMi', root).addEventListener('input', (e) => {
      if (state !== 'ready') return;
      const v = Number((e.target as HTMLInputElement).value);
      tgt = { ...tgt, miles: Number.isFinite(v) && v > 0 ? Math.round(v * 100) / 100 : null };
      persist();
    });

    root.querySelectorAll<HTMLElement>('[data-mph]').forEach((b) =>
      b.addEventListener('click', () => {
        if (state !== 'ready') return;
        const base = tgt.targetMph ?? 3.2;
        tgt = { ...tgt, targetMph: clampRuckMph(base + Number(b.dataset.mph)) };
        persist();
        paintReady();
      }),
    );
    root.querySelector('#rkMphFree')?.addEventListener('click', () => {
      if (state !== 'ready') return;
      tgt = { ...tgt, targetMph: tgt.targetMph == null ? 3.2 : null };
      persist();
      paintReady();
    });

    root.querySelectorAll<HTMLElement>('[data-inc]').forEach((b) =>
      b.addEventListener('click', () => {
        if (state !== 'ready') return;
        const base = tgt.targetIncline ?? 4.0;
        tgt = { ...tgt, targetIncline: clampRuckIncline(base + Number(b.dataset.inc)) };
        persist();
        paintReady();
      }),
    );
    root.querySelector('#rkIncFree')?.addEventListener('click', () => {
      if (state !== 'ready') return;
      tgt = { ...tgt, targetIncline: tgt.targetIncline == null ? 4.0 : null };
      persist();
      paintReady();
    });

    root.querySelectorAll<HTMLElement>('[data-pace]').forEach((b) =>
      b.addEventListener('click', () => {
        if (state !== 'ready') return;
        const base = tgt.targetPaceSec ?? 1020;
        tgt = { ...tgt, targetPaceSec: clampRuckPaceSec(base + Number(b.dataset.pace)) };
        persist();
        paintReady();
      }),
    );
    root.querySelector('#rkPaceOpen')?.addEventListener('click', () => {
      if (state !== 'ready') return;
      tgt = { ...tgt, targetPaceSec: tgt.targetPaceSec == null ? 1020 : null };
      persist();
      paintReady();
    });

    $('#go', root).addEventListener('click', () => void start());
  };

  const paintCockpit = (): void => {
    const indoor = isIndoor();
    const st = getSettings();
    const trimRowHtml = indoor
      ? `<div class="ruck-trim" id="ruckTrim">
          <div class="ruck-trim-grp">
            <button type="button" data-rtrim="spd:-0.2" aria-label="Lower speed target 0.2 mph">−.2</button>
            <button type="button" class="ruck-trim-mid" id="rtSpdLbl" title="Toggle speed target"></button>
            <button type="button" data-rtrim="spd:0.2" aria-label="Raise speed target 0.2 mph">+.2</button>
          </div>
          <div class="ruck-trim-grp">
            <button type="button" data-rtrim="inc:-1" aria-label="Lower grade target 1%">−1%</button>
            <button type="button" class="ruck-trim-mid" id="rtIncLbl" title="Toggle grade target"></button>
            <button type="button" data-rtrim="inc:1" aria-label="Raise grade target 1%">+1%</button>
          </div>
        </div>`
      : '';

    root.innerHTML = `<div class="hud tread tread-plan ruck-hud">
      ${topbar({ back: '#/', title: sessionTitle(), bike: indoor, room: indoor, cog: false })}
      <div class="hud-top">
        <div class="overview"><span id="ovLeft"></span><span id="ovRight">0:00</span></div>
        <div class="tl plain" id="tl"><span class="tl-fill" id="tlFill"></span></div>
      </div>
      <div class="tread-now ruck-now" id="banner">
        <div class="tn-top">
          <div class="tn-phase">
            <span class="ph" id="ph">${indoor ? 'INDOOR RUCK' : 'OUTDOOR RUCK'}</span>
            <span class="tag" id="tag"></span>
          </div>
          <span class="tn-status" id="tnStatus">READY</span>
        </div>
        <div class="tn-speed">
          <b class="tn-mph" id="tnMph">--</b>
          <span class="tn-unit" id="tnUnit">${indoor ? 'MPH' : '/MI'}</span>
        </div>
        <div class="tn-pills">
          <span class="tn-pill" id="tnPace"></span>
          <span class="tn-pill" id="tnGrade"></span>
          ${indoor ? '<button type="button" class="tn-pill tn-auto" id="tnAuto" hidden aria-label="Toggle Auto-Tread control">AUTO ON</button>' : ''}
        </div>
        <div class="tn-clock">
          <b class="cd" id="cd">0:00</b>
          <small id="cdLabel">ELAPSED</small>
        </div>
        <div class="tn-prog"><i id="tnProgFill"></i></div>
      </div>
      <div class="tread-next ruck-coach" id="ruckCoach" data-stage="idle">
        <div class="tx-l">
          <span class="tx-kicker" id="txKicker">RUCK COACH</span>
          <b class="tx-phase" id="txPhase"></b>
          <span class="tx-meta" id="txMeta"></span>
        </div>
        <div class="tx-r">
          <b class="tx-mph" id="txRightVal">0.00</b>
          <span class="tx-unit" id="txRightUnit">MI</span>
        </div>
      </div>
      <div class="tiles3">
        <div class="metric" id="mHr"><small>HEART RATE</small><b id="hr">--</b><em id="hrSub">bpm</em></div>
        <div class="metric" id="mW"><small>${indoor ? 'BELT SPEED' : 'PACE /MI'}</small><b id="w">${indoor ? '0.0' : '--:--'}</b><em id="wSub">${indoor ? 'mph' : 'live'}</em></div>
        <div class="metric" id="mCad"><small>${indoor ? 'INCLINE' : 'DISTANCE'}</small><b id="cad">${indoor ? '0.0%' : '0.00'}</b><em id="cadSub">${indoor ? 'grade' : 'miles'}</em></div>
      </div>
      <div class="strip">
        <div><small>${indoor ? 'DIST MI' : 'ELAPSED'}</small><b id="s1">${indoor ? '0.00' : '0:00'}</b></div>
        <div><small>${indoor ? 'VERT FT' : 'AVG PACE'}</small><b id="s2">${indoor ? '+0' : '--:--'}</b></div>
        <div><small>${indoor ? 'ELAPSED' : 'ELEV FT'}</small><b id="s3">${indoor ? '0:00' : '+0'}</b></div>
        <div><small>${indoor ? 'AVG PACE' : 'MAX HR'}</small><b id="s4">${indoor ? '--:--' : '--'}</b></div>
        <div><small>KCAL</small><b id="s5">0</b></div>
      </div>
      ${trimRowHtml}
      <div class="ctrl">
        <button class="metro${st.chime ? ' on' : ''}" type="button" id="chimeBtn">${ICON.note}<span id="chimeTxt">${st.chime ? 'CHIME ON' : 'CHIME OFF'}</span></button>
        <button class="go pause" type="button" id="go">PAUSE</button>
      </div>
      <div class="rt-note" id="sigNote"></div>
    </div>
    <div class="modal" id="pauseModal" hidden>
      <div class="sheet" role="dialog" aria-modal="true"><h2 id="pauseTitle">Paused</h2><p id="pauseSub"></p>
        <button class="btn primary big" id="resume">Resume</button>
        <div class="pause-sep" aria-hidden="true"></div>
        <button class="btn big" id="finish">Finish session</button>
        <button class="btn danger big" id="discardRuck">Discard workout</button></div></div>
    <div class="modal" id="doneModal" hidden>
      <div class="sheet" role="dialog" aria-modal="true"><h2>Goal reached 🎉</h2><p>Nice ruck! Finish to rate it and save.</p>
        <button class="btn primary big" id="doneFinish">Finish &amp; rate</button>
        <button class="btn big" id="doneKeep">Keep rucking</button></div></div>`;

    offChips?.();
    offChips = wireChips(root);
    $('#go', root).addEventListener('click', () => pause());
    pauseCtl?.dispose();
    pauseCtl = new WorkoutPauseController({
      root,
      pauseModal: $('#pauseModal', root),
      pauseTitle: $('#pauseTitle', root),
      pauseSub: $('#pauseSub', root),
      resumeBtn: $('#resume', root),
      finishBtn: $('#finish', root),
      discardBtn: $('#discardRuck', root),
      doneModal: $('#doneModal', root),
      doneFinishBtn: $('#doneFinish', root),
      doneKeepBtn: $('#doneKeep', root),
      isActive: () => state === 'running' || state === 'paused',
      onPauseRequest: () => pause(),
      onResume: () => resume(),
      onFinish: () => finish(),
      onDiscard: () => discardSession(),
      onDoneFinish: () => finish(),
      getFinishConfirm: () => {
        const el = elapsed();
        const distM = isIndoor() ? (rec?.lastDist ?? 0) : (gps ? gps.distM : (rec?.lastDist ?? 0));
        const sub = distM > 16
          ? `${hms(el)} · ${fmtMiles(distM)} mi recorded. End now and go to summary?`
          : `${hms(el)} recorded. End now and go to summary?`;
        return { title: 'Finish ruck?', sub, okLabel: 'Finish' };
      },
      getMetaForFlush: () => {
        if (!rec) return null;
        rec.meta.seconds = Math.round(elapsed());
        const distM = isIndoor() ? rec.lastDist : (gps ? gps.distM : rec.lastDist);
        if (distM > 0) rec.meta.distanceM = Math.round(distM);
        return rec.meta;
      },
      onRenderPause: () => {
        if (!recoveredSubActive) {
          const el = root.querySelector<HTMLElement>('#pauseSub');
          if (el) el.textContent = `${hms(elapsed())} elapsed`;
        }
      },
    });
    $('#chimeBtn', root).addEventListener('click', () => {
      const next = !getSettings().chime;
      updateSettings({ chime: next });
      $('#chimeBtn', root).classList.toggle('on', next);
      $('#chimeTxt', root).textContent = next ? 'CHIME ON' : 'CHIME OFF';
    });

    if (indoor) {
      root.querySelector('#tnAuto')?.addEventListener('click', () => {
        treadDeck.toggleAuto(
          () => (tgt.targetMph != null ? { mph: tgt.targetMph, incline: tgt.targetIncline ?? null } : null),
          state === 'running',
        );
        treadDeck.paintPill(root.querySelector<HTMLElement>('#tnAuto'));
      });
      treadDeck.paintPill(root.querySelector<HTMLElement>('#tnAuto'));
      root.querySelectorAll<HTMLElement>('[data-rtrim]').forEach((b) =>
        b.addEventListener('click', () => {
          const [kind, deltaStr] = (b.dataset.rtrim ?? '').split(':');
          const d = Number(deltaStr);
          if (kind === 'spd') {
            tgt = { ...tgt, targetMph: clampRuckMph((tgt.targetMph ?? 3.2) + d) };
          } else if (kind === 'inc') {
            tgt = { ...tgt, targetIncline: clampRuckIncline((tgt.targetIncline ?? 4.0) + d) };
          }
          persist();
          pushRuckDeckTarget(false);
          paintLive();
        }),
      );
      root.querySelector('#rtSpdLbl')?.addEventListener('click', () => {
        tgt = { ...tgt, targetMph: tgt.targetMph == null ? 3.2 : null };
        persist();
        pushRuckDeckTarget(true, true);
        paintLive();
      });
      root.querySelector('#rtIncLbl')?.addEventListener('click', () => {
        tgt = { ...tgt, targetIncline: tgt.targetIncline == null ? 4.0 : null };
        persist();
        pushRuckDeckTarget(false);
        paintLive();
      });
    }
  };

  const paintLive = (): void => {
    if (state === 'summary') return;
    if (state === 'ready') {
      paintReadySensors();
      return;
    }
    const indoor = isIndoor();
    const st = getSettings();
    const el = elapsed();
    if (rec) rec.tick(el, 0);
    if (gps) gps.setActive(state === 'running');

    const hr = hrFresh() ? live.hr : 0;
    const bf = indoor ? bikeFresh() : false;
    const mph = indoor && bf ? live.spd / 1.609344 : 0;
    const inc = indoor && bf ? live.incline : 0;
    const cadSpm = indoor && bf ? live.cad : 0;
    const distM = indoor ? (rec?.lastDist ?? 0) : (gps ? gps.distM : (rec?.lastDist ?? 0));
    const distMi = distM / M_PER_MILE;

    const samps = rec?.samples ?? [];
    const bodyKg = st.weightKg ?? 88.5;
    const sKey = `${rec?.meta.id ?? ''}:${samps.length}:${Math.round(st.hrMax)}:${tgt.mode}:${Math.round(bodyKg)}`;
    if (sKey !== statsCacheKey) {
      statsCacheKey = sKey;
      const prof = !indoor ? bodyProfile(st) : null;
      statsCache = {
        vertGainFt: computeRuckVertGainFt(samps),
        aero: computeRuckAerobicStats(samps, st.hrMax),
        splits: computeRuckMileSplits(samps),
        outdoorKcal: !indoor && prof && samps.length ? kcalFromSamples(samps, prof) : 0,
      };
    }
    const { vertGainFt, aero, splits, outdoorKcal } = statsCache;
    const lastSplit = splits.length ? splits[splits.length - 1] : null;

    if (state === 'running' && splits.length > lastMileChimed) {
      lastMileChimed = splits.length;
      if (st.chime) audio.chime();
      if (st.haptics) buzz([120, 60, 120]);
      toast(`Mile ${lastSplit!.mile} · ${lastSplit!.paceText}/mi`);
    }

    const liveKcal = indoor ? Math.round(rec?.lastKcal ?? 0) : outdoorKcal;

    if (indoor) {
      if (!treadDeck.online) void treadDeck.probe(false, 1200);
      treadDeck.paintPill(root.querySelector<HTMLElement>('#tnAuto'));
    }

    const model = computeRuckHudModel({
      target: tgt,
      bodyWeightKg: bodyKg,
      state,
      elapsedSec: el,
      mph,
      liveIncline: inc,
      bikeFresh: bf,
      distM,
      cadenceSpm: cadSpm,
      gpsStatus: gps?.status ?? 'idle',
      gpsAccM: gps?.latest?.acc ?? null,
      vertGainFt,
      z2HrPct: aero.z2HrPct,
      lastSplit,
    });

    if (state === 'running' && !completeShown && model.goalReached) {
      completeShown = true;
      audio.end();
      if (st.haptics) buzz([300, 100, 300, 100, 300]);
      pauseCtl?.openDone();
    }

    const avgPaceStr = fmtPace(paceSecPerMile(el, distM));
    const livePaceStr = mph >= 0.4 ? fmtPace(3600 / mph) : avgPaceStr;
    const hz = hr ? hrZone(hr, st.hrMax) : null;

    // Header & Timeline
    const ovLeftParts = [
      tgt.packLb > 0 ? `${tgt.packLb} LB${model.bwPct ? ` (${model.bwPct}% BW)` : ''}` : 'NO PACK',
      indoor && tgt.targetMph != null ? `TGT ${tgt.targetMph.toFixed(1)} MPH${tgt.targetIncline != null ? ` @ ${tgt.targetIncline.toFixed(1)}%` : ''}` : '',
      !indoor && tgt.targetPaceSec != null ? `TGT ${fmtPace(tgt.targetPaceSec)}/MI` : '',
    ].filter(Boolean);
    $('#ovLeft', root).textContent = ovLeftParts.join(' · ');
    $('#ovRight', root).textContent = tgt.miles
      ? `${distMi.toFixed(2)} / ${tgt.miles} mi`
      : tgt.minutes > 0
        ? `${mmss(el)} / ${mmss(tgt.minutes * 60)}`
        : hms(el);
    $('#tlFill', root).style.width = `${model.hasGoal ? model.progressPct.toFixed(1) : Math.min(100, (el / 1800) * 100).toFixed(1)}%`;

    // Hero card
    const banner = $('#banner', root);
    banner.style.setProperty('--ph', state === 'paused' ? '#64748b' : '#f59e0b');
    $('#ph', root).textContent = state === 'paused' ? 'PAUSED' : indoor ? 'INDOOR RUCK' : 'OUTDOOR RUCK';
    $('#tag', root).textContent = tgt.packLb > 0 ? `${tgt.packLb} LB` : 'NO PACK';
    const tnStatus = $('#tnStatus', root);
    tnStatus.textContent = model.statusText;
    tnStatus.dataset.level = model.statusLevel;
    $('#tnMph', root).textContent = model.heroVal;
    $('#tnUnit', root).textContent = model.heroUnit;
    $('#tnPace', root).textContent = model.pillA;
    const tnGrade = $('#tnGrade', root);
    tnGrade.textContent = model.pillB;
    tnGrade.classList.toggle('ok', model.pillBState === 'ok');
    tnGrade.classList.toggle('warn', model.pillBState === 'warn');
    const cd = $('#cd', root);
    cd.textContent = model.clockText;
    cd.classList.toggle('hot', model.clockHot);
    $('#cdLabel', root).textContent = model.clockLabel;
    $('#tnProgFill', root).style.width = `${model.progressPct.toFixed(1)}%`;

    // Coach card
    const coach = $('#ruckCoach', root);
    coach.dataset.stage = model.coachStage;
    $('#txKicker', root).textContent = model.coachKicker;
    $('#txPhase', root).textContent = model.coachTitle;
    $('#txMeta', root).textContent = model.coachMeta || 'Steady aerobic load';
    $('#txRightVal', root).textContent = model.coachRightVal;
    $('#txRightUnit', root).textContent = model.coachRightUnit;

    // 3 Metric Tiles
    const mHr = $('#mHr', root);
    mHr.style.setProperty('--c', hz ? ZONE_COLOR[hz.z] : '#8a94a3');
    $('#hr', root).textContent = hr ? String(hr) : '--';
    $('#hrSub', root).textContent = hz ? `Z${hz.z} · ${Math.round(hz.pct * 100)}%` : 'bpm';

    const mW = $('#mW', root);
    const mCad = $('#mCad', root);
    if (indoor) {
      $('#w', root).textContent = mph.toFixed(1);
      $('#wSub', root).textContent = mph >= 0.4 ? `${livePaceStr} /mi` : 'mph';
      mW.dataset.level = model.speedCue.level;
      $('#cad', root).textContent = `${inc.toFixed(1)}%`;
      $('#cadSub', root).textContent = cadSpm > 0
        ? `${Math.round(cadSpm)} spm`
        : tgt.targetIncline != null ? `tgt ${tgt.targetIncline.toFixed(1)}%` : 'grade';
      mCad.dataset.level = state === 'running' && bf && tgt.targetIncline != null
        ? (Math.abs(inc - tgt.targetIncline) >= 0.5 ? 'warn' : 'ok')
        : 'idle';
    } else {
      $('#w', root).textContent = avgPaceStr;
      $('#wSub', root).textContent = tgt.targetPaceSec != null ? `tgt ${fmtPace(tgt.targetPaceSec)}` : '/mi avg';
      mW.dataset.level = model.statusLevel === 'warn' ? 'warn' : model.statusLevel === 'ok' ? 'ok' : 'idle';
      $('#cad', root).textContent = distMi.toFixed(2);
      $('#cadSub', root).textContent = gps?.latest ? `±${Math.round(gps.latest.acc)} m` : gps?.status ?? 'miles';
      mCad.dataset.level = gps?.status === 'tracking' ? 'ok' : 'idle';
    }

    // 5-col bottom strip
    if (indoor) {
      $('#s1', root).textContent = distMi.toFixed(2);
      $('#s2', root).textContent = `+${vertGainFt}`;
      $('#s3', root).textContent = hms(el);
      $('#s4', root).textContent = avgPaceStr;
      $('#s5', root).textContent = String(liveKcal);
    } else {
      $('#s1', root).textContent = hms(el);
      $('#s2', root).textContent = avgPaceStr;
      $('#s3', root).textContent = `+${vertGainFt}`;
      $('#s4', root).textContent = rec?.meta.maxHr ? String(Math.round(rec.meta.maxHr)) : '--';
      $('#s5', root).textContent = String(liveKcal);
    }

    // Indoor target trim labels
    const rtSpdLbl = root.querySelector<HTMLElement>('#rtSpdLbl');
    if (rtSpdLbl) rtSpdLbl.textContent = tgt.targetMph != null ? `SPD ${tgt.targetMph.toFixed(1)}` : 'SPD FREE';
    const rtIncLbl = root.querySelector<HTMLElement>('#rtIncLbl');
    if (rtIncLbl) rtIncLbl.textContent = tgt.targetIncline != null ? `INC ${tgt.targetIncline.toFixed(1)}%` : 'INC FREE';

    const go = $('#go', root);
    go.textContent = state === 'paused' ? 'PAUSED' : 'PAUSE';
    $('#sigNote', root).textContent = indoor && !bf ? (bikeStatusNote() || 'Waiting for Horizon T101 Pod signal…') : '';

    // Foreground service notification (every 5s)
    if (state === 'running' && Date.now() - lastSvc > 5000) {
      lastSvc = Date.now();
      const svcBody = indoor
        ? `${mmss(el)} · ${mph.toFixed(1)} mph · ${inc.toFixed(1)}% · ${distMi.toFixed(2)} mi · ${hr || '--'} BPM`
        : `${mmss(el)} · ${distMi.toFixed(2)} mi · ${hr || '--'} BPM`;
      workoutKeepAlive.updateWorkout('ruck', { title: `Armory Fit · ${sessionTitle()}`, text: svcBody });
    }

    // TV Wallboard state push (throttled to 1 Hz or immediate meaningful state delta)
    const nowMs = Date.now();
    const wbSig = `${state}|${tgt.mode}|${tgt.packLb}|${tgt.targetMph ?? ''}|${tgt.targetIncline ?? ''}|${tgt.targetPaceSec ?? ''}|${model.clockText}|${model.statusLevel}`;
    if (wbSig !== lastWbSig || nowMs - lastWbPushAt >= 1000) {
      lastWbSig = wbSig;
      lastWbPushAt = nowMs;
      const mKey = `${samps.length}:${tgt.mode}:${tgt.packLb}:${Math.round(st.hrMax)}`;
      if (mKey !== wbMetricsKey || !wbMetricsCache) {
        wbMetricsKey = mKey;
        const goalDenom = tgt.minutes > 0 ? tgt.minutes * 60 : el;
        wbMetricsCache = {
          hrZones: buildCardioHrZones(samps, st.hrMax),
          hrTrace: buildCardioHrTrace(samps, Math.max(goalDenom, el, samps.length, 1), st.hrMax),
        };
      }
      const mc = wbMetricsCache;
      const avgMph = el > 0 && distM > 0 ? (distM / el) * 2.236936 : 0;
      const goalText = tgt.miles
        ? `${distMi.toFixed(2)} / ${tgt.miles} mi${model.etaText ? ` · ${model.etaText}` : ''}`
        : tgt.minutes > 0
          ? `${mmss(el)} / ${mmss(tgt.minutes * 60)}`
          : model.coachMeta;

      setWallboardCardioState({
        title: sessionTitle(),
        phase: state === 'paused' ? 'PAUSED' : indoor ? 'INDOOR RUCK' : 'OUTDOOR RUCK',
        phaseTone: state === 'paused' ? 'done' : 'warm',
        repText: tgt.packLb > 0 ? `${tgt.packLb} LB · ${model.bwPct ?? ''}% BW`.replace(' · % BW', '') : 'BODYWEIGHT',
        countdownText: model.clockText,
        targetText: indoor
          ? (tgt.targetMph != null ? `${tgt.targetMph.toFixed(1)} mph${tgt.targetIncline != null ? ` · ${tgt.targetIncline.toFixed(1)}%` : ''}` : 'Free Treadmill')
          : (tgt.targetPaceSec != null ? `Target ${fmtPace(tgt.targetPaceSec)} /mi` : 'GPS Ruck'),
        watts: 0,
        targetWatts: null,
        rpm: cadSpm,
        targetRpm: null,
        ...(indoor ? {
          speedMph: Number(mph.toFixed(1)),
          inclinePct: Number(inc.toFixed(1)),
          avgMph: Number(avgMph.toFixed(1)),
          paceText: livePaceStr,
        } : {
          paceText: avgPaceStr,
        }),
        elapsedSec: el,
        kcal: liveKcal,
        z5Sec: rec?.z5Seconds ?? 0,
        paused: state === 'paused',
        equipment: indoor ? 'treadmill' : 'hr',
        phaseColor: state === 'paused' ? '#64748b' : '#f59e0b',
        overviewLeft: ovLeftParts.join(' · '),
        overviewRight: $('#ovRight', root).textContent || hms(el),
        countdownLabel: model.clockLabel,
        countdownHot: model.clockHot,
        nextText: model.coachTitle,
        cueText: model.speedCue.text || model.statusText,
        cueLevel: model.speedCue.text ? model.speedCue.level : model.statusLevel,
        gauge: model.gauge,
        profile: {
          segs: [],
          curIndex: 0,
          headPct: 0,
          ftpLinePct: 66.67,
          ftpW: Math.round(st.ftp),
          ...(model.hasGoal ? { plainFillPct: Number(model.progressPct.toFixed(2)) } : {}),
          ...(mc.hrTrace ? { hrTrace: mc.hrTrace.pts, hrMin: mc.hrTrace.min, hrMax: mc.hrTrace.max } : {}),
        },
        powerSub: indoor
          ? (tgt.targetMph != null ? `target ${tgt.targetMph.toFixed(1)} mph · ${livePaceStr} /mi` : `${livePaceStr} /mi`)
          : (tgt.targetPaceSec != null ? `target ${fmtPace(tgt.targetPaceSec)} /mi` : '/mi pace'),
        cadSub: indoor
          ? `+${vertGainFt} ft climb${cadSpm > 0 ? ` · ${Math.round(cadSpm)} spm` : ''}`
          : (gps?.latest ? `GPS ±${Math.round(gps.latest.acc)} m` : 'GPS distance'),
        remainingSec: tgt.minutes > 0 ? Math.max(0, tgt.minutes * 60 - el) : null,
        distMi: Number(distMi.toFixed(2)),
        avgHr: Math.round(rec?.avgHr ?? 0),
        maxHr: Math.round(rec?.meta.maxHr ?? 0),
        hrZones: mc.hrZones,
        ruck: {
          mode: tgt.mode,
          packLb: tgt.packLb,
          bwPct: model.bwPct,
          targetMph: tgt.targetMph,
          targetInclinePct: tgt.targetIncline,
          targetPaceSec: tgt.targetPaceSec,
          vertGainFt,
          vertRateFtHr: model.vertRateFtHr,
          goalText,
          goalPct: model.goalPct != null ? Number(model.goalPct.toFixed(1)) : null,
          etaText: model.etaText,
          livePaceText: livePaceStr,
          avgPaceText: avgPaceStr,
          cadenceSpm: Math.round(cadSpm),
          splits: splits.map((sp) => ({
            mile: sp.mile,
            paceText: sp.paceText,
            avgHr: sp.avgHr,
            avgInc: sp.avgInc,
          })),
          z2Pct: aero.z2HrPct,
          hrDriftPct: aero.hrDriftPct,
        },
      });
    }
  };

  const drainNativeTelemetry = (sinceMs?: number, timeoutMs = 1000): Promise<void> => {
    if (!isNative() || !rec) return Promise.resolve();
    if (drainingNativePromise) return drainingNativePromise;
    const curRec = rec;
    let run!: Promise<void>;
    run = (async () => {
      try {
        const batch = await getNativeTelemetry(sinceMs ?? curRec.meta.startEpochMs, timeoutMs);
        if (!batch || dead || !rec) return;
        mergeNativeHr(batch.hr);
        rec.applyNativeTelemetry(batch, getSettings().weightKg ?? 88.5, packKg());
      } finally {
        if (drainingNativePromise === run) drainingNativePromise = null;
      }
    })();
    drainingNativePromise = run;
    return run;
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
      go.textContent = isIndoor() ? 'STARTING SMARTTREAD…' : 'LOCATING GPS…';
    }
    try {
      audio.unlock();
      if (isIndoor()) {
        resetTreadmillOdometer();
        setTreadmillPackKg(packKg());
        syncSensorsForMode('indoor');
      } else {
        setTreadmillPackKg(0);
        gps = new GpsTracker();
        const st = await gps.start();
        if (st === 'denied') toast('Location denied: logging heart rate only. Enable it in Android settings for distance & route.');
        else if (st === 'unavailable') toast('GPS unavailable: logging heart rate only.');
      }
      if (dead) { void gps?.stop(); return; }
      const id = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
      const title = sessionTitle();
      const equip = isIndoor() ? 'treadmill' : 'strength';
      rec = new Recorder(id, equip, 'ruck', title, null, getSettings().hrMax, undefined, planSlot);
      if (gps) rec.gpsSource = (now) => gps!.track.sample(now);
      rec.meta.notes = [
        tgt.packLb > 0 ? `Pack weight: ${tgt.packLb} lb` : '',
        isIndoor() ? 'Indoor SmartTread' : 'Outdoor GPS',
        tgt.miles ? `Target ${tgt.miles} mi` : '',
      ].filter(Boolean).join(' · ');
      state = 'running';
      completeShown = false;
      lastMileChimed = 0;
      attachRecorder(rec);
      guard.arm();
      t0 = Date.now();
      accMs = 0;
      workoutKeepAlive.startWorkout('ruck', {
        title: `Armory Fit · ${title}`,
        text: isIndoor() ? 'Logging SmartTread + HR…' : 'Logging GPS + HR…',
        startMs: t0,
      });
      if (isIndoor()) {
        treadDeck.resetDedupe();
        pushRuckDeckTarget(true, true);
      }
      paintCockpit();
      paintLive();
    } finally {
      starting = false;
      if (!dead && go?.isConnected) go.disabled = false;
    }
  };

  const pause = (): void => {
    if (state !== 'running') return;
    const now = Date.now();
    accMs += now - t0;
    state = 'paused';
    recoveredSubActive = false;
    void treadDeck.releaseOnPauseOrFinish();
    pauseCtl?.open({ now });
    workoutKeepAlive.updateWorkout('ruck', {
      title: `Armory Fit · ${sessionTitle()}`,
      text: `PAUSED · ${hms(elapsed())}`,
    });
    paintLive();
  };

  const resume = (): void => {
    recoveredSubActive = false;
    pauseCtl?.close();
    t0 = Date.now();
    state = 'running';
    workoutKeepAlive.startWorkout('ruck', {
      title: `Armory Fit · ${sessionTitle()}`,
      text: isIndoor() ? 'Logging SmartTread + HR…' : 'Logging GPS + HR…',
      startMs: Math.round(t0 - accMs),
    });
    if (isIndoor()) {
      treadDeck.resetDedupe();
      pushRuckDeckTarget(true, true);
    }
    paintLive();
  };

  const discardSession = async (): Promise<void> => {
    if (timer) { clearInterval(timer); timer = null; }
    rec?.tick(elapsed(), 0);
    offRec?.();
    offRec = null;
    state = 'summary';
    treadLan?.stop();
    void treadDeck.releaseOnPauseOrFinish();
    setTreadmillPackKg(0);
    void gps?.stop();
    guard.dispose();
    lastWbPushAt = 0;
    lastWbSig = '';
    setWallboardCardioState(null);
    workoutKeepAlive.endWorkout('ruck');
    pauseCtl?.close();
    pauseCtl?.closeDone();
    if (rec) {
      await discard(rec.meta.id);
      rec = null;
    }
    allowNextRoute();
    location.hash = '#/';
  };

  const finish = async (): Promise<void> => {
    if (finishing) return;
    finishing = true;
    if (state === 'running') accMs += Date.now() - t0;
    rec?.tick(elapsed(), 0);
    await drainNativeTelemetry(rec?.meta.startEpochMs, 900);
    if (dead) return;
    offRec?.();
    offRec = null;
    state = 'summary';
    treadLan?.stop();
    void treadDeck.releaseOnPauseOrFinish();
    setTreadmillPackKg(0);
    void gps?.stop();
    guard.disarm();
    pauseCtl?.close();
    pauseCtl?.closeDone();
    lastWbPushAt = 0;
    lastWbSig = '';
    setWallboardCardioState(null);
    workoutKeepAlive.endWorkout('ruck');
    offChips?.();
    offChips = null;
    const meta = rec ? await rec.finalizeAsync() : undefined;
    if (dead) return;
    if (!rec || !meta || meta.seconds < 5) {
      allowNextRoute();
      root.innerHTML = `${topbar({})}<main class="page"><section class="card"><h3>Nothing recorded</h3><p>No ruck telemetry was captured.</p><a class="btn primary" href="#/">Back to Home</a></section>${revFooter()}</main>`;
      if (meta) void discard(meta.id);
      return;
    }

    const st = getSettings();
    const max = st.hrMax;
    const secs = [0, 0, 0, 0, 0, 0];
    for (const s of rec.samples) if (s.hr > 0) secs[hrZone(s.hr, max).z]++;
    const prof = bodyProfile(st);
    const pandolfKcal = meta.equipment === 'treadmill' && rec.lastKcal > 0 ? Math.round(rec.lastKcal) : null;
    const kcal = pandolfKcal ?? (prof ? kcalFromSamples(rec.samples, prof) : null);
    const vertFt = computeRuckVertGainFt(rec.samples);
    const splits = computeRuckMileSplits(rec.samples);
    const total = Math.max(1, secs.reduce((a, b) => a + b, 0));
    const bars = [1, 2, 3, 4, 5].map((z) =>
      `<div class="zrow"><span>Z${z}</span><i><u style="width:${(secs[z] / total) * 100}%;background:${ZONE_COLOR[z]}"></u></i><b>${mmss(secs[z])}</b></div>`).join('');

    const incs = rec.samples.filter((x) => x.inc !== undefined).map((x) => x.inc as number);
    const avgInc = incs.length ? incs.reduce((a, b) => a + b, 0) / incs.length : null;
    const distM = meta.distanceM ?? (rec.samples.length ? rec.samples[rec.samples.length - 1].dist : 0);

    const stats: [string, string][] = distM > 50
      ? [
          ['DISTANCE', `${fmtMiles(distM)} mi`],
          ['PACE /MI', fmtPace(paceSecPerMile(meta.seconds, distM))],
          ['VERT GAIN', `+${vertFt} ft`],
          ...(avgInc != null ? [['AVG GRADE', `${avgInc.toFixed(1)}%`] as [string, string]] : []),
          ['TIME', hms(meta.seconds)],
          ['AVG HR', meta.avgHr ? String(Math.round(meta.avgHr)) : '--'],
          ['MAX HR', meta.maxHr ? String(Math.round(meta.maxHr)) : '--'],
          ['KCAL', kcal != null ? `~${kcal}` : '--'],
        ]
      : [
          ['AVG HR', meta.avgHr ? String(Math.round(meta.avgHr)) : '--'],
          ['MAX HR', meta.maxHr ? String(Math.round(meta.maxHr)) : '--'],
          ['TIME', hms(meta.seconds)],
          ['KCAL', kcal != null ? `~${kcal}` : '--'],
        ];

    const splitsHtml = splits.length
      ? `<section class="card"><div class="card-h"><span>MILE SPLITS</span></div><div class="rk-splits-list">${splits.map((sp) =>
          `<div class="rk-split-row"><b>Mile ${sp.mile}</b><span>${sp.paceText} /mi${sp.avgInc != null ? ` · ${sp.avgInc.toFixed(1)}%` : ''}</span><span>${sp.avgHr ? `${sp.avgHr} bpm` : '--'}</span></div>`).join('')}</div></section>`
      : '';
    const routePts = meta.equipment !== 'treadmill' && meta.distanceM ? routeFromSamples(rec.samples, 300) : [];
    const routeHtml = routePts.length >= 2
      ? `<section class="card route-card"><div class="card-h"><span>ROUTE</span></div>${routeSvg(routePts, 340, 220)}</section>`
      : '';

    renderSummary(root, {
      title: meta.name,
      meta,
      stats,
      extra: `${routeHtml}${splitsHtml}<section class="card zones"><div class="card-h"><span>TIME IN HR ZONE</span></div>${bars}</section>`,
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
    const indoorResume = meta.equipment === 'treadmill' || /indoor/i.test(meta.name);
    tgt = { ...tgt, mode: indoorResume ? 'indoor' : 'outdoor' };
    workoutKeepAlive.acquireScreen('ruck-ui');
  syncSensorsForMode(tgt.mode);
    if (indoorResume) setTreadmillPackKg(packKg());

    rec = new Recorder(meta.id, indoorResume ? 'treadmill' : 'strength', 'ruck', meta.name, meta.eventId, getSettings().hrMax, { meta, samples }, meta.planSlot ?? null);
    if (!indoorResume) {
      gps = new GpsTracker();
      gps.seed(samples.length ? samples[samples.length - 1].dist : 0);
      rec.gpsSource = (now) => gps!.track.sample(now);
      void gps.start();
    }
    accMs = samples.length * 1000;
    t0 = Date.now();
    state = 'paused';
    lastMileChimed = computeRuckMileSplits(samples).length;
    attachRecorder(rec);
    guard.arm();
    paintCockpit();
    recoveredSubActive = true;
    (pauseCtl as WorkoutPauseController | null)?.open({
      flush: false,
      initialSub: `${hms(samples.length)} recovered · ready to resume`,
    });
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
    pauseCtl?.dispose();
    pauseCtl = null;
    treadLan?.stop();
    treadDeck.dispose();
    setTreadmillPackKg(0);
    releaseBike();
    void gps?.stop();
    if (timer) clearInterval(timer);
    offBikeFrame?.();
    offRec?.();
    guard.dispose();
    lastWbPushAt = 0;
    lastWbSig = '';
    setWallboardCardioState(null);
    offChips?.();
    workoutKeepAlive.endWorkout('ruck');
    workoutKeepAlive.releaseScreen('ruck-ui');
    window.removeEventListener('beforeunload', unload);
  };
}
