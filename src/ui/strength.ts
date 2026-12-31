import { audio, buzz } from '../audio/audio';
import { bikeStatusNote, ensureSensors, releaseBike } from '../ble/sources';
import { bikeFrame, bikeFresh, hrBeat, hrFresh, live, mergeNativeHr, resetTreadmillOdometer, setTreadmillPackKg, treadmillBleFresh } from '../ble/telemetry';
import { createTreadmillLanFailover, type TreadmillLanFailover } from '../ble/treadmillLan';
import { TreadmillDeckSession } from '../ble/treadmillSession';
import { bodyProfile, kcalFromSamples } from '../domain/energy';
import { M_PER_MILE, fmtMiles, fmtPace, paceSecPerMile } from '../domain/gps';
import {
  HrInclineController, clampHrInclinePct, formatHrAutoSummaryNote,
  type HrInclinePrefs, type HrInclineStatus,
} from '../domain/hrIncline';
import { parseExtraKey, parseSlotKey } from '../domain/plan';
import { routeFromSamples, routeSvg } from '../domain/route';
import {
  computeRuckAerobicStats, computeRuckHudModel, computeRuckMileSplits, computeRuckVertGainFt,
} from '../domain/ruckHud';
import {
  RUCK_INDOOR_PRESETS, RUCK_OUTDOOR_PRESETS, clampRuckIncline, clampRuckMph, clampRuckPaceSec,
  loadRuckTarget, parsePlannedRuckSlot, saveRuckTarget, type RuckTarget,
} from '../domain/ruckTarget';
import { allowNextRoute } from '../main';
import { getNativeTelemetry, isAppForeground, isNative, onNativeRelayTick } from '../native/service';
import { allMeta, getMeta, getSamples, putMeta } from '../store/db';
import { activePlan, getSettings, updateSettings } from '../store/settings';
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
import { openHrAutoSheet, paintHrAutoBar } from './hrAutoSheet';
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
  const resolvePlannedSlot = (key: string | null | undefined): { name: string; description?: string; seconds?: number } | null => {
    if (!key) return null;
    const stInit = getSettings();
    const exId = parseExtraKey(key);
    if (exId) {
      return (stInit.queue.extras ?? []).find((x) => x.id === exId) ?? null;
    }
    const parsedKey = parseSlotKey(key);
    if (parsedKey) {
      return activePlan().steps[parsedKey.stepIndex]?.slots[parsedKey.slotIndex] ?? null;
    }
    return null;
  };
  let tgt = loadRuckTarget();
  const planSlot = query?.get('pick') || null;
  let plannedLabel = '';
  if (planSlot && !query?.get('resume')) {
    const matchedSlot = resolvePlannedSlot(planSlot);
    if (matchedSlot) {
      const planned = parsePlannedRuckSlot(matchedSlot, tgt);
      tgt = planned.target;
      plannedLabel = planned.label;
    }
  }
  let liveTargetIncline: number | null = tgt.targetIncline;
  let hrUsedInSession = false;
  let speedDetachedByOverride = false;
  let rec: Recorder | null = null;
  let gps: GpsTracker | null = null;
  let treadLan: TreadmillLanFailover | null = null;
  let starting = false;
  let state: 'ready' | 'running' | 'paused' | 'summary' = 'ready';
  let t0 = 0;
  let accMs = 0;
  let timer: ReturnType<typeof setInterval> | null = null;
  let lastSvc = 0;
  let lastBgTickAt = 0;
  let dead = false;
  let finishing = false;
  let drainingNativePromise: Promise<void> | null = null;
  let completeShown = false;
  let lastMileChimed = 0;
  let pauseCtl: WorkoutPauseController | null = null;
  let closeHrSheet: (() => void) | null = null;
  let recoveredSubActive = false;
  let offChips: (() => void) | null = null;
  let offRec: (() => void) | null = null;
  let offBikeFrame: (() => void) | null = null;
  let offBgDrive: (() => void) | null = null;
  let holdCleanups: (() => void)[] = [];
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
  const hrAuto = new HrInclineController(
    {
      enabled: isIndoor() && tgt.hrAuto,
      minBpm: tgt.hrMin,
      maxBpm: tgt.hrMax,
      minInclinePct: tgt.hrMinIncline,
      maxInclinePct: tgt.hrMaxIncline,
      athleteHrMax: getSettings().hrMax,
    },
    tgt.targetIncline ?? 5.0,
  );
  let lastHrStatus: HrInclineStatus = hrAuto.status;

  const syncHrAutoMeta = (): void => {
    if (!rec) return;
    rec.meta.hrAutoMeta = {
      enabled: isIndoor() && tgt.hrAuto,
      minBpm: tgt.hrMin,
      maxBpm: tgt.hrMax,
      minInclinePct: tgt.hrMinIncline,
      maxInclinePct: tgt.hrMaxIncline,
      liveInclinePct: liveTargetIncline ?? tgt.targetIncline ?? 0,
      nudges: hrAuto.status.nudgeCount,
    };
    void putMeta(rec.meta);
  };

  const clearHoldRepeaters = (): void => {
    for (const off of holdCleanups) off();
    holdCleanups = [];
  };

  const wireHoldRepeat = (btn: HTMLElement, stepFn: () => void): void => {
    let delayId: ReturnType<typeof setTimeout> | null = null;
    let repeatId: ReturnType<typeof setInterval> | null = null;
    let lastPtrAt = 0;
    const stop = (): void => {
      if (delayId) { clearTimeout(delayId); delayId = null; }
      if (repeatId) { clearInterval(repeatId); repeatId = null; }
    };
    const onDown = (e: PointerEvent): void => {
      if (e.button !== 0 || (btn as HTMLButtonElement).disabled) return;
      e.preventDefault();
      lastPtrAt = Date.now();
      stop();
      stepFn();
      if (getSettings().haptics) buzz([15]);
      delayId = setTimeout(() => {
        repeatId = setInterval(() => {
          if ((btn as HTMLButtonElement).disabled) { stop(); return; }
          stepFn();
        }, 110);
      }, 380);
    };
    const onClick = (): void => {
      if (Date.now() - lastPtrAt < 600 || (btn as HTMLButtonElement).disabled) return;
      stepFn();
    };
    btn.addEventListener('pointerdown', onDown);
    btn.addEventListener('pointerup', stop);
    btn.addEventListener('pointercancel', stop);
    btn.addEventListener('pointerleave', stop);
    btn.addEventListener('click', onClick);
    window.addEventListener('blur', stop);
    holdCleanups.push(() => {
      stop();
      btn.removeEventListener('pointerdown', onDown);
      btn.removeEventListener('pointerup', stop);
      btn.removeEventListener('pointercancel', stop);
      btn.removeEventListener('pointerleave', stop);
      btn.removeEventListener('click', onClick);
      window.removeEventListener('blur', stop);
    });
  };

  const treadDeck = new TreadmillDeckSession({
    isEligible: () => isIndoor(),
    onStatus: () => {
      if (dead) return;
      treadDeck.paintPill(root.querySelector<HTMLElement>('#tnAuto'));
      if (state === 'ready') paintReadySensors();
    },
    onCameOnline: () => {
      if (!dead && state === 'running' && getSettings().autoTreadEnabled) {
        if (hrAuto.status.state === 'manual_override') return;
        treadDeck.resetDedupe();
        if (speedDetachedByOverride) {
          const effInc = liveTargetIncline ?? tgt.targetIncline;
          if (effInc != null) {
            const beltMoving = bikeFresh() && (live.spd / 1.609344) >= 0.45;
            void treadDeck.applyTarget(null, effInc, {
              immediate: true,
              force: true,
              running: true,
              beltMoving,
            });
          }
          return;
        }
        pushRuckDeckTarget(true, true);
      }
    },
  });
  const pushRuckDeckTarget = (immediate: boolean, force = false): void => {
    if (!isIndoor() || state !== 'running') return;
    if (tgt.targetMph != null) speedDetachedByOverride = false;
    const effInc = state === 'running' ? liveTargetIncline : tgt.targetIncline;
    if (tgt.targetMph == null && effInc == null) {
      void treadDeck.releaseOnPauseOrFinish();
      return;
    }
    const beltMoving = bikeFresh() && (live.spd / 1.609344) >= 0.45;
    void treadDeck.applyTarget(tgt.targetMph, effInc ?? null, {
      immediate,
      force,
      running: true,
      beltMoving,
    }).then((ok) => {
      if (ok && !dead && effInc != null) {
        hrAuto.notifyCommandedIncline(effInc, bikeFresh() ? live.incline : 0, Date.now());
      }
    });
  };
  const sessionTitle = (): string => (tgt.packLb > 0 ? `Ruck · ${tgt.packLb} lb` : 'Ruck') + (isIndoor() ? ' · Indoor' : '');
  const persist = (): void => saveRuckTarget(tgt);
  const elapsed = (): number => (accMs + (state === 'running' ? Date.now() - t0 : 0)) / 1000;
  const packKg = (): number => (isIndoor() && tgt.packLb > 0 ? tgt.packLb * LB_TO_KG : 0);

  const applyHrAutoSettings = (nextEnabled: boolean, nextPrefs: HrInclinePrefs): void => {
    const rawStartInc = nextEnabled && tgt.targetIncline == null ? 5.0 : tgt.targetIncline;
    const startInc = nextEnabled && rawStartInc != null
      ? Math.max(nextPrefs.minInclinePct, Math.min(nextPrefs.maxInclinePct, clampHrInclinePct(rawStartInc)))
      : rawStartInc;
    tgt = {
      ...tgt,
      hrAuto: nextEnabled,
      hrMin: nextPrefs.minBpm,
      hrMax: nextPrefs.maxBpm,
      hrMinIncline: nextPrefs.minInclinePct,
      hrMaxIncline: nextPrefs.maxInclinePct,
      targetIncline: startInc,
    };
    updateSettings({ hrInclinePrefs: { ...nextPrefs } });
    persist();
    const now = Date.now();
    hrAuto.updateConfig({
      enabled: isIndoor() && nextEnabled,
      minBpm: nextPrefs.minBpm,
      maxBpm: nextPrefs.maxBpm,
      minInclinePct: nextPrefs.minInclinePct,
      maxInclinePct: nextPrefs.maxInclinePct,
      athleteHrMax: getSettings().hrMax,
    }, now);
    if (state === 'running' || state === 'paused') {
      if (nextEnabled) {
        hrUsedInSession = true;
        if (hrAuto.status.state !== 'manual_override') {
          const curInc = liveTargetIncline ?? startInc ?? 5.0;
          const clamped = Math.max(nextPrefs.minInclinePct, Math.min(nextPrefs.maxInclinePct, clampHrInclinePct(curInc)));
          if (clamped !== curInc || liveTargetIncline == null) {
            liveTargetIncline = clamped;
            hrAuto.notifyCommandedIncline(clamped, bikeFresh() ? live.incline : 0, now);
            if (state === 'running') {
              const beltMoving = bikeFresh() && (live.spd / 1.609344) >= 0.45;
              void treadDeck.applyTarget(null, clamped, {
                immediate: false,
                force: true,
                running: true,
                beltMoving,
              });
            }
          }
        }
      }
      lastHrStatus = hrAuto.status;
      syncHrAutoMeta();
      paintLive();
    } else {
      liveTargetIncline = tgt.targetIncline;
      if (tgt.targetIncline != null) {
        hrAuto.notifyCommandedIncline(tgt.targetIncline, 0, now, { trackUsage: false, resetUsageIfIdle: true });
      }
      lastHrStatus = hrAuto.status;
      paintReady();
    }
  };

  const openRuckHrSheet = (): void => {
    if (!isIndoor()) return;
    closeHrSheet?.();
    closeHrSheet = openHrAutoSheet({
      enabled: tgt.hrAuto,
      autoTreadEnabled: getSettings().autoTreadEnabled,
      prefs: {
        minBpm: tgt.hrMin,
        maxBpm: tgt.hrMax,
        minInclinePct: tgt.hrMinIncline,
        maxInclinePct: tgt.hrMaxIncline,
      },
      getLiveStatus: () => (state === 'running' || state === 'paused'
        ? {
            status: lastHrStatus,
            liveHr: hrFresh() ? live.hr : 0,
            hrFresh: hrFresh(),
            liveIncline: bikeFresh() ? live.incline : 0,
            bikeFresh: bikeFresh(),
            running: state === 'running',
            autoTreadEnabled: getSettings().autoTreadEnabled,
            upperOnline: treadDeck.online,
          }
        : null),
      onChange: ({ enabled: nextOn, prefs: nextPrefs }) => {
        applyHrAutoSettings(nextOn, nextPrefs);
      },
      onResumeOverride: () => {
        const phys = bikeFresh() ? live.incline : (liveTargetIncline ?? tgt.targetIncline ?? 0);
        const snapped = hrAuto.resumeFromOverride(phys, Date.now());
        speedDetachedByOverride = true;
        liveTargetIncline = snapped;
        lastHrStatus = hrAuto.status;
        tgt = {
          ...tgt,
          hrMinIncline: hrAuto.config.minInclinePct,
          hrMaxIncline: hrAuto.config.maxInclinePct,
        };
        persist();
        syncHrAutoMeta();
        if (state === 'running') {
          const beltMoving = bikeFresh() && (live.spd / 1.609344) >= 0.45;
          treadDeck.resetDedupe();
          void treadDeck.applyTarget(null, snapped, {
            immediate: true,
            force: true,
            running: true,
            beltMoving,
          });
        }
        toast(`HR Auto resumed at ${snapped.toFixed(1)}%`);
        paintLive();
      },
    });
  };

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
      const autoTag = treadDeck.online && getSettings().autoTreadEnabled ? ' · Auto' : '';
      treadEl.textContent = bf
        ? `${(live.spd / 1.609344).toFixed(1)} mph · ${live.incline.toFixed(1)}%${autoTag}`
        : (treadDeck.online ? 'Auto ready · Start belt' : 'Waiting…');
      treadEl.style.color = bf ? '#86efac' : (treadDeck.online ? '#7dd3fc' : '#94a3b8');
    }
  };

  const presetMatches = (patch: Partial<RuckTarget>): boolean =>
    (Object.entries(patch) as [keyof RuckTarget, RuckTarget[keyof RuckTarget]][]).every(([k, v]) => tgt[k] === v);

  const paintReady = (): void => {
    clearHoldRepeaters();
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
          <span id="rkSpdLbl">Target Speed${tgt.targetMph != null ? ` (${fmtPace(3600 / tgt.targetMph)}/mi)` : ''}</span>
          <div class="rk-step">
            <button class="stp" type="button" data-mph="-0.1" aria-label="Slower speed">−</button>
            <b id="rkMph">${tgt.targetMph != null ? `${tgt.targetMph.toFixed(1)} mph` : 'Free'}</b>
            <button class="stp" type="button" data-mph="0.1" aria-label="Faster speed">+</button>
            <button class="rk-free-btn${tgt.targetMph == null ? ' on' : ''}" type="button" id="rkMphFree">Free</button>
          </div>
        </div>
        <div class="rk-row">
          <span>${tgt.hrAuto ? 'Start Grade' : 'Target Grade'}</span>
          <div class="rk-step">
            <button class="stp" type="button" data-inc="-0.5" aria-label="Lower incline">−</button>
            <b id="rkInc">${tgt.targetIncline != null ? `${tgt.targetIncline.toFixed(1)}%` : 'Free'}</b>
            <button class="stp" type="button" data-inc="0.5" aria-label="Higher incline">+</button>
            ${tgt.hrAuto ? '' : `<button class="rk-free-btn${tgt.targetIncline == null ? ' on' : ''}" type="button" id="rkIncFree">Free</button>`}
          </div>
        </div>
        <div class="rk-row rk-hrauto-row">
          <span class="rk-hrauto-lbl" id="rkHrLbl">
            <b>HR Auto-Incline</b>
            <small id="rkHrSub">${tgt.hrAuto
              ? (getSettings().autoTreadEnabled
                  ? `Holds ${tgt.hrMin}–${tgt.hrMax} bpm · ${tgt.hrMinIncline.toFixed(1)}–${tgt.hrMaxIncline.toFixed(1)}% cap`
                  : `Auto-Tread is OFF · tap AUTO OFF in cockpit to enable`)
              : 'Off · holds fixed grade'}</small>
          </span>
          <div class="rk-step">
            ${tgt.hrAuto ? `<button class="rk-band-btn" type="button" id="rkHrTune" aria-label="Tune HR Auto-Incline">${tgt.hrMin}–${tgt.hrMax} ▾</button>` : ''}
            <button class="switch${tgt.hrAuto ? ' on' : ''}" type="button" id="rkHrTog" role="switch" aria-checked="${tgt.hrAuto}" aria-label="Toggle HR Auto-Incline"><i></i></button>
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
          ${plannedLabel ? `<div class="rk-plan-banner"><b>PLANNED</b><span>${esc(plannedLabel)}</span></div>` : ''}
          <div class="card-h"><span>QUICK PRESETS${planSlot ? ' · PLANNED' : ''}</span></div>
          <div class="rk-presets">${presets.map((p) =>
            `<button type="button" class="rk-preset${presetMatches(p.patch) ? ' on' : ''}" data-preset="${p.id}"><b>${esc(p.label)}</b><small>${esc(p.sub)}</small></button>`).join('')}</div>
          <div class="card-h"><span>PACK WEIGHT${bwPct ? ` · ${bwPct}% BW` : ''}</span></div>
          <div class="chips-row wrap">${chips}</div>
          <div class="rk-row"><span>Time Goal</span><div class="rk-step"><button class="stp" type="button" data-min="-5" aria-label="Less time">−</button><b id="rkMin">${tgt.minutes > 0 ? `${tgt.minutes} min` : 'none'}</b><button class="stp" type="button" data-min="5" aria-label="More time">+</button></div></div>
          <div class="rk-row"><span>Distance Goal</span><div class="rk-step"><input id="rkMi" type="number" inputmode="decimal" min="0" step="0.25" placeholder="none" value="${tgt.miles ?? ''}" aria-label="Distance in miles"><em>mi</em></div></div>
          ${targetRows}
          <p class="hint">${indoor
            ? (tgt.hrAuto
                ? 'HR Auto-Incline nudges grade ±0.5% after a 3:30 warm-up &amp; 2–3 min settles so you can watch TV hands-off.'
                : 'SmartTread: logs live Horizon T101 speed, incline, distance, vertical climb &amp; Pandolf load-carriage kcal + Polar H10 HR.')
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

    const syncPresetHighlights = (): void => {
      root.querySelectorAll<HTMLElement>('[data-preset]').forEach((el) => {
        const p = presets.find((x) => x.id === el.dataset.preset);
        el.classList.toggle('on', !!p && presetMatches(p.patch));
      });
    };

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
        liveTargetIncline = tgt.targetIncline;
        hrAuto.updateConfig({
          enabled: isIndoor() && tgt.hrAuto,
          minBpm: tgt.hrMin,
          maxBpm: tgt.hrMax,
          minInclinePct: tgt.hrMinIncline,
          maxInclinePct: tgt.hrMaxIncline,
          athleteHrMax: getSettings().hrMax,
        }, Date.now());
        if (tgt.targetIncline != null) {
          hrAuto.notifyCommandedIncline(tgt.targetIncline, 0, Date.now(), { trackUsage: false, resetUsageIfIdle: true });
        }
        lastHrStatus = hrAuto.status;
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
      wireHoldRepeat(b, () => {
        if (state !== 'ready') return;
        tgt = { ...tgt, minutes: Math.max(0, tgt.minutes + Number(b.dataset.min)) };
        persist();
        const el = root.querySelector<HTMLElement>('#rkMin');
        if (el) el.textContent = tgt.minutes > 0 ? `${tgt.minutes} min` : 'none';
        syncPresetHighlights();
      }),
    );

    $('#rkMi', root).addEventListener('input', (e) => {
      if (state !== 'ready') return;
      const v = Number((e.target as HTMLInputElement).value);
      tgt = { ...tgt, miles: Number.isFinite(v) && v > 0 ? Math.round(v * 100) / 100 : null };
      persist();
      syncPresetHighlights();
    });

    root.querySelectorAll<HTMLElement>('[data-mph]').forEach((b) =>
      wireHoldRepeat(b, () => {
        if (state !== 'ready') return;
        const base = tgt.targetMph ?? 3.2;
        tgt = { ...tgt, targetMph: clampRuckMph(base + Number(b.dataset.mph)) };
        persist();
        const mphEl = root.querySelector<HTMLElement>('#rkMph');
        if (mphEl) mphEl.textContent = `${tgt.targetMph!.toFixed(1)} mph`;
        const lblEl = root.querySelector<HTMLElement>('#rkSpdLbl');
        if (lblEl) lblEl.textContent = `Target Speed (${fmtPace(3600 / tgt.targetMph!)}/mi)`;
        root.querySelector('#rkMphFree')?.classList.remove('on');
        syncPresetHighlights();
      }),
    );
    root.querySelector('#rkMphFree')?.addEventListener('click', () => {
      if (state !== 'ready') return;
      tgt = { ...tgt, targetMph: tgt.targetMph == null ? 3.2 : null };
      persist();
      paintReady();
    });

    root.querySelectorAll<HTMLElement>('[data-inc]').forEach((b) =>
      wireHoldRepeat(b, () => {
        if (state !== 'ready') return;
        const base = tgt.targetIncline ?? 5.0;
        const nextInc = clampRuckIncline(base + Number(b.dataset.inc));
        tgt = {
          ...tgt,
          targetIncline: nextInc,
          ...(tgt.hrAuto ? {
            hrMinIncline: Math.min(tgt.hrMinIncline, nextInc),
            hrMaxIncline: Math.max(tgt.hrMaxIncline, nextInc),
          } : {}),
        };
        liveTargetIncline = nextInc;
        persist();
        const incEl = root.querySelector<HTMLElement>('#rkInc');
        if (incEl) incEl.textContent = `${nextInc.toFixed(1)}%`;
        const hrSub = root.querySelector<HTMLElement>('#rkHrSub');
        if (hrSub && tgt.hrAuto) {
          hrSub.textContent = `Holds ${tgt.hrMin}–${tgt.hrMax} bpm · ${tgt.hrMinIncline.toFixed(1)}–${tgt.hrMaxIncline.toFixed(1)}% cap`;
        }
        root.querySelector('#rkIncFree')?.classList.remove('on');
        syncPresetHighlights();
      }),
    );
    root.querySelector('#rkIncFree')?.addEventListener('click', () => {
      if (state !== 'ready') return;
      tgt = { ...tgt, targetIncline: tgt.targetIncline == null ? 5.0 : null };
      liveTargetIncline = tgt.targetIncline;
      persist();
      paintReady();
    });

    root.querySelector('#rkHrTog')?.addEventListener('click', () => {
      if (state !== 'ready') return;
      const nextOn = !tgt.hrAuto;
      const shared = getSettings().hrInclinePrefs;
      const prefs: HrInclinePrefs = {
        minBpm: tgt.hrMin || shared.minBpm,
        maxBpm: tgt.hrMax || shared.maxBpm,
        minInclinePct: tgt.hrMinIncline,
        maxInclinePct: tgt.hrMaxIncline,
      };
      applyHrAutoSettings(nextOn, prefs);
    });
    root.querySelector('#rkHrTune')?.addEventListener('click', () => {
      if (state !== 'ready') return;
      openRuckHrSheet();
    });
    root.querySelector('#rkHrLbl')?.addEventListener('click', () => {
      if (state !== 'ready') return;
      openRuckHrSheet();
    });

    root.querySelectorAll<HTMLElement>('[data-pace]').forEach((b) =>
      wireHoldRepeat(b, () => {
        if (state !== 'ready') return;
        const base = tgt.targetPaceSec ?? 1020;
        tgt = { ...tgt, targetPaceSec: clampRuckPaceSec(base + Number(b.dataset.pace)) };
        persist();
        const el = root.querySelector<HTMLElement>('#rkPace');
        if (el) el.textContent = `${fmtPace(tgt.targetPaceSec!)}/mi`;
        root.querySelector('#rkPaceOpen')?.classList.remove('on');
        syncPresetHighlights();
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
    clearHoldRepeaters();
    const indoor = isIndoor();
    const st = getSettings();
    const trimRowHtml = indoor
      ? `<div class="ruck-trim" id="ruckTrim">
          <div class="ruck-trim-grp">
            <button type="button" data-rtrim="spd:-0.1" aria-label="Lower speed target 0.1 mph">−.1</button>
            <button type="button" class="ruck-trim-mid" id="rtSpdLbl" title="Toggle speed target"></button>
            <button type="button" data-rtrim="spd:0.1" aria-label="Raise speed target 0.1 mph">+.1</button>
          </div>
          <div class="ruck-trim-grp">
            <button type="button" data-rtrim="inc:-0.5" aria-label="Lower grade target 0.5%">−.5%</button>
            <button type="button" class="ruck-trim-mid" id="rtIncLbl" title="Grade / HR Auto"></button>
            <button type="button" data-rtrim="inc:0.5" aria-label="Raise grade target 0.5%">+.5%</button>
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
        ${indoor ? '<button type="button" class="tn-hrbar" id="tnHrAuto" data-tone="idle" aria-label="HR Auto-Incline settings"><span class="tn-hrbar-l" data-hra-l>HR AUTO-INCLINE</span><span class="tn-hrbar-r" data-hra-r>OFF · TAP</span></button>' : ''}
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
        const effInc = liveTargetIncline ?? tgt.targetIncline ?? null;
        const nowEnabled = treadDeck.toggleAuto(
          () => (tgt.targetMph != null || effInc != null
            ? {
                mph: tgt.targetMph,
                incline: effInc,
                beltMoving: bikeFresh() && (live.spd / 1.609344) >= 0.45,
              }
            : null),
          state === 'running',
        );
        if (nowEnabled && state === 'running') {
          speedDetachedByOverride = false;
          if (effInc != null) {
            hrAuto.notifyCommandedIncline(effInc, bikeFresh() ? live.incline : 0, Date.now());
            lastHrStatus = hrAuto.status;
          }
        }
        treadDeck.paintPill(root.querySelector<HTMLElement>('#tnAuto'));
        paintLive();
      });
      treadDeck.paintPill(root.querySelector<HTMLElement>('#tnAuto'));
      root.querySelector('#tnHrAuto')?.addEventListener('click', () => openRuckHrSheet());
      paintHrAutoBar(root.querySelector<HTMLElement>('#tnHrAuto'), lastHrStatus, true);
      root.querySelectorAll<HTMLElement>('[data-rtrim]').forEach((b) =>
        wireHoldRepeat(b, () => {
          const [kind, deltaStr] = (b.dataset.rtrim ?? '').split(':');
          const d = Number(deltaStr);
          const now = Date.now();
          if (kind === 'spd') {
            speedDetachedByOverride = false;
            tgt = { ...tgt, targetMph: clampRuckMph((tgt.targetMph ?? 3.2) + d) };
            hrAuto.notifyManualSpeed(now);
            persist();
            pushRuckDeckTarget(false);
          } else if (kind === 'inc') {
            const wasOverride = hrAuto.status.state === 'manual_override';
            const base = liveTargetIncline ?? tgt.targetIncline ?? 5.0;
            const nextInc = clampRuckIncline(base + d);
            liveTargetIncline = nextInc;
            if (tgt.hrAuto) {
              if (wasOverride) speedDetachedByOverride = true;
              hrAuto.notifyManualIncline(nextInc, bikeFresh() ? live.incline : nextInc, now);
              tgt = {
                ...tgt,
                hrMinIncline: hrAuto.config.minInclinePct,
                hrMaxIncline: hrAuto.config.maxInclinePct,
              };
            } else {
              tgt = { ...tgt, targetIncline: nextInc };
            }
            persist();
            syncHrAutoMeta();
            if (state === 'running') {
              const beltMoving = bikeFresh() && (live.spd / 1.609344) >= 0.45;
              void treadDeck.applyTarget(null, nextInc, {
                immediate: false,
                running: true,
                beltMoving,
              });
            }
          }
          paintLive();
        }),
      );
      root.querySelector('#rtSpdLbl')?.addEventListener('click', () => {
        speedDetachedByOverride = false;
        tgt = { ...tgt, targetMph: tgt.targetMph == null ? 3.2 : null };
        hrAuto.notifyManualSpeed(Date.now());
        persist();
        if (tgt.targetMph == null) treadDeck.resetDedupe();
        pushRuckDeckTarget(true, true);
        paintLive();
      });
      root.querySelector('#rtIncLbl')?.addEventListener('click', () => {
        if (tgt.hrAuto) {
          openRuckHrSheet();
          return;
        }
        tgt = { ...tgt, targetIncline: tgt.targetIncline == null ? 5.0 : null };
        liveTargetIncline = tgt.targetIncline;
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
    const nowMs = Date.now();

    if (indoor) {
      if (!treadDeck.online) void treadDeck.probe(false, 1200);
      treadDeck.paintPill(root.querySelector<HTMLElement>('#tnAuto'));
      const beltMoving = bf && mph >= 0.45;
      treadDeck.tickBeltStart(beltMoving, state === 'running', nowMs, (applied) => {
        if (applied.incline != null) hrAuto.notifyCommandedIncline(applied.incline, inc, Date.now());
      });
      const hrRes = hrAuto.tick({
        nowMs,
        running: state === 'running',
        phaseEligible: true,
        standbyLabel: state === 'paused' ? 'PAUSED' : 'READY',
        autoTreadOnline: treadDeck.isAutoActive(),
        targetPending: treadDeck.hasPendingTarget(),
        bikeFresh: bf,
        liveMph: mph,
        liveInclinePct: inc,
        hrBpm: hr,
        hrFresh: hrFresh(nowMs),
      });
      lastHrStatus = hrRes.status;
      if (lastHrStatus.active) hrUsedInSession = true;
      if (hrRes.action.type === 'nudge') {
        const nextInc = hrRes.action.nextInclinePct;
        const delta = hrRes.action.deltaPct;
        void treadDeck.applyTarget(null, nextInc, {
          immediate: true,
          force: true,
          running: true,
          beltMoving,
          retryOnBeltStart: false,
        }).then((ok) => {
          if (dead) return;
          if (ok) {
            if (state !== 'running' || !hrAuto.config.enabled || hrAuto.status.state === 'manual_override') {
              hrAuto.revertNudgeFailed(Date.now());
              lastHrStatus = hrAuto.status;
              return;
            }
            liveTargetIncline = nextInc;
            hrAuto.confirmNudgeApplied(nextInc, Date.now());
            lastHrStatus = hrAuto.status;
            syncHrAutoMeta();
            toast(`HR Auto ${delta > 0 ? '↑' : '↓'} ${nextInc.toFixed(1)}% grade`);
          } else {
            hrAuto.revertNudgeFailed(Date.now());
            lastHrStatus = hrAuto.status;
          }
        });
      } else if (hrRes.action.type === 'console_override') {
        liveTargetIncline = hrRes.action.physicalInclinePct;
        void treadDeck.releaseOnPauseOrFinish();
        syncHrAutoMeta();
        toast(`Console incline changed to ${hrRes.action.physicalInclinePct.toFixed(1)}% — HR Auto paused`);
      } else if (hrRes.action.type === 'belt_restart_resync' && !treadDeck.hasPendingTarget()) {
        speedDetachedByOverride = false;
        treadDeck.resetDedupe();
        pushRuckDeckTarget(true, true);
      }
      paintHrAutoBar(root.querySelector<HTMLElement>('#tnHrAuto'), lastHrStatus, true);
    }

    const effIncline = indoor ? (tgt.hrAuto ? (liveTargetIncline ?? tgt.targetIncline) : tgt.targetIncline) : null;
    const hrBand = indoor && tgt.hrAuto ? { minBpm: tgt.hrMin, maxBpm: tgt.hrMax } : null;

    const samps = rec?.samples ?? [];
    const bodyKg = st.weightKg ?? 88.5;
    const sKey = `${rec?.meta.id ?? ''}:${samps.length}:${Math.round(st.hrMax)}:${tgt.mode}:${Math.round(bodyKg)}:${hrBand ? `${hrBand.minBpm}-${hrBand.maxBpm}` : ''}`;
    if (sKey !== statsCacheKey) {
      statsCacheKey = sKey;
      const prof = !indoor ? bodyProfile(st) : null;
      statsCache = {
        vertGainFt: computeRuckVertGainFt(samps),
        aero: computeRuckAerobicStats(samps, st.hrMax, hrBand),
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
      effectiveIncline: effIncline,
      hrAutoStatus: indoor ? lastHrStatus : null,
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
      indoor && tgt.targetMph != null ? `TGT ${tgt.targetMph.toFixed(1)} MPH${effIncline != null ? ` @ ${effIncline.toFixed(1)}%` : ''}` : '',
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
    $('#hrSub', root).textContent = hz
      ? (indoor && tgt.hrAuto ? `Z${hz.z} · ${tgt.hrMin}–${tgt.hrMax}` : `Z${hz.z} · ${Math.round(hz.pct * 100)}%`)
      : (indoor && tgt.hrAuto ? `tgt ${tgt.hrMin}–${tgt.hrMax}` : 'bpm');

    const mW = $('#mW', root);
    const mCad = $('#mCad', root);
    if (indoor) {
      $('#w', root).textContent = mph.toFixed(1);
      $('#wSub', root).textContent = mph >= 0.4 ? `${livePaceStr} /mi` : 'mph';
      mW.dataset.level = model.speedCue.level;
      $('#cad', root).textContent = `${inc.toFixed(1)}%`;
      $('#cadSub', root).textContent = cadSpm > 0
        ? `${Math.round(cadSpm)} spm`
        : effIncline != null ? `${tgt.hrAuto ? 'auto' : 'tgt'} ${effIncline.toFixed(1)}%` : 'grade';
      mCad.dataset.level = state === 'running' && bf && effIncline != null
        ? (Math.abs(inc - effIncline) >= 0.6 ? (tgt.hrAuto ? 'idle' : 'warn') : 'ok')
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
    if (rtIncLbl) {
      rtIncLbl.textContent = effIncline != null
        ? `${tgt.hrAuto ? 'AUTO' : 'INC'} ${effIncline.toFixed(1)}%`
        : 'INC FREE';
    }

    const go = $('#go', root);
    go.textContent = state === 'paused' ? 'PAUSED' : 'PAUSE';
    $('#sigNote', root).textContent = indoor && !bf ? (bikeStatusNote() || 'Waiting for Horizon T101 Pod signal…') : '';

    // Foreground service notification (every 5s)
    if (state === 'running' && Date.now() - lastSvc > 5000) {
      lastSvc = Date.now();
      const hrAutoTag = indoor && lastHrStatus.active ? ` · ${lastHrStatus.pillText}` : '';
      const svcBody = indoor
        ? `${mmss(el)} · ${mph.toFixed(1)} mph · ${inc.toFixed(1)}% · ${distMi.toFixed(2)} mi · ${hr || '--'} BPM${hrAutoTag}`
        : `${mmss(el)} · ${distMi.toFixed(2)} mi · ${hr || '--'} BPM`;
      workoutKeepAlive.updateWorkout('ruck', { title: `Armory Fit · ${sessionTitle()}`, text: svcBody });
    }

    // TV Wallboard state push (throttled to 1 Hz or immediate meaningful state delta)
    const hrWbSig = indoor && lastHrStatus.active ? `${lastHrStatus.state}:${lastHrStatus.commandedInclinePct}:${lastHrStatus.wallboardLabel}` : '';
    const wbSig = `${state}|${tgt.mode}|${tgt.packLb}|${tgt.targetMph ?? ''}|${effIncline ?? ''}|${tgt.targetPaceSec ?? ''}|${model.clockText}|${model.statusLevel}|${hrWbSig}`;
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
          ? (tgt.targetMph != null ? `${tgt.targetMph.toFixed(1)} mph${effIncline != null ? ` · ${effIncline.toFixed(1)}%` : ''}` : 'Free Treadmill')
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
        hrAuto: indoor && lastHrStatus.active
          ? {
              active: true,
              state: lastHrStatus.state,
              minBpm: lastHrStatus.minBpm,
              maxBpm: lastHrStatus.maxBpm,
              targetInclinePct: lastHrStatus.commandedInclinePct,
              label: lastHrStatus.wallboardLabel,
              tone: lastHrStatus.wallboardTone,
            }
          : null,
        hrZones: mc.hrZones,
        ruck: {
          mode: tgt.mode,
          packLb: tgt.packLb,
          bwPct: model.bwPct,
          targetMph: tgt.targetMph,
          targetInclinePct: effIncline,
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
      if (isIndoor()) {
        speedDetachedByOverride = false;
        liveTargetIncline = tgt.hrAuto ? (tgt.targetIncline ?? 5.0) : tgt.targetIncline;
        hrUsedInSession = tgt.hrAuto;
        hrAuto.updateConfig({
          enabled: tgt.hrAuto,
          minBpm: tgt.hrMin,
          maxBpm: tgt.hrMax,
          minInclinePct: tgt.hrMinIncline,
          maxInclinePct: tgt.hrMaxIncline,
          athleteHrMax: getSettings().hrMax,
        }, t0);
        hrAuto.resetSession(liveTargetIncline ?? 0, bikeFresh() ? live.incline : 0, t0);
        lastHrStatus = hrAuto.status;
        syncHrAutoMeta();
      } else {
        liveTargetIncline = null;
        hrUsedInSession = false;
      }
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
    if (isIndoor()) {
      hrAuto.onPause(now);
      lastHrStatus = hrAuto.status;
      syncHrAutoMeta();
    }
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
      hrAuto.onResume(bikeFresh() ? live.incline : 0, t0);
      lastHrStatus = hrAuto.status;
      syncHrAutoMeta();
      if (hrAuto.status.state !== 'manual_override') {
        speedDetachedByOverride = false;
        treadDeck.resetDedupe();
        pushRuckDeckTarget(true, true);
      }
    }
    paintLive();
  };

  const discardSession = async (): Promise<void> => {
    if (timer) { clearInterval(timer); timer = null; }
    closeHrSheet?.();
    closeHrSheet = null;
    clearHoldRepeaters();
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
    closeHrSheet?.();
    closeHrSheet = null;
    clearHoldRepeaters();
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
    if (rec && isIndoor() && (tgt.hrAuto || hrUsedInSession)) {
      const hrNote = formatHrAutoSummaryNote(lastHrStatus, hrUsedInSession);
      if (hrNote) rec.meta.notes = [rec.meta.notes, hrNote].filter(Boolean).join(' · ');
    }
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
    const aeroFin = computeRuckAerobicStats(
      rec.samples,
      max,
      isIndoor() && (tgt.hrAuto || hrUsedInSession) ? { minBpm: tgt.hrMin, maxBpm: tgt.hrMax } : null,
    );
    const total = Math.max(1, secs.reduce((a, b) => a + b, 0));
    const bars = [1, 2, 3, 4, 5].map((z) =>
      `<div class="zrow"><span>Z${z}</span><i><u style="width:${(secs[z] / total) * 100}%;background:${ZONE_COLOR[z]}"></u></i><b>${mmss(secs[z])}</b></div>`).join('');

    const incs = rec.samples.filter((x) => x.inc !== undefined).map((x) => x.inc as number);
    const avgInc = incs.length ? incs.reduce((a, b) => a + b, 0) / incs.length : null;
    const distM = meta.distanceM ?? (rec.samples.length ? rec.samples[rec.samples.length - 1].dist : 0);

    const hrBandStat: [string, string][] = isIndoor() && (tgt.hrAuto || hrUsedInSession) && aeroFin.z2HrPct != null
      ? [['IN TARGET HR', `${aeroFin.z2HrPct}% (${tgt.hrMin}–${tgt.hrMax})`]]
      : [];

    const stats: [string, string][] = distM > 50
      ? [
          ['DISTANCE', `${fmtMiles(distM)} mi`],
          ['PACE /MI', fmtPace(paceSecPerMile(meta.seconds, distM))],
          ['VERT GAIN', `+${vertFt} ft`],
          ...(avgInc != null ? [['AVG GRADE', `${avgInc.toFixed(1)}%`] as [string, string]] : []),
          ...hrBandStat,
          ['TIME', hms(meta.seconds)],
          ['AVG HR', meta.avgHr ? String(Math.round(meta.avgHr)) : '--'],
          ['MAX HR', meta.maxHr ? String(Math.round(meta.maxHr)) : '--'],
          ['KCAL', kcal != null ? `~${kcal}` : '--'],
        ]
      : [
          ...hrBandStat,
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
    if (meta.planSlot) {
      const plannedSlot = resolvePlannedSlot(meta.planSlot);
      if (plannedSlot) tgt = parsePlannedRuckSlot(plannedSlot, tgt).target;
    }
    const pm = (meta.notes || meta.name || '').match(/(\d+)\s*lb/i);
    if (pm) {
      const p = Number(pm[1]);
      if (PACK_OPTIONS.includes(p)) tgt = { ...tgt, packLb: p };
    }
    const indoorResume = meta.equipment === 'treadmill' || /indoor/i.test(meta.name);
    tgt = { ...tgt, mode: indoorResume ? 'indoor' : 'outdoor' };
    if (indoorResume && meta.hrAutoMeta) {
      const hm = meta.hrAutoMeta;
      tgt = {
        ...tgt,
        hrAuto: hm.enabled,
        hrMin: hm.minBpm,
        hrMax: hm.maxBpm,
        hrMinIncline: hm.minInclinePct,
        hrMaxIncline: hm.maxInclinePct,
      };
      liveTargetIncline = hm.liveInclinePct;
      hrUsedInSession = hm.enabled || (hm.nudges ?? 0) > 0;
      hrAuto.hydrateRecovered({
        enabled: hm.enabled,
        minBpm: hm.minBpm,
        maxBpm: hm.maxBpm,
        minInclinePct: hm.minInclinePct,
        maxInclinePct: hm.maxInclinePct,
        liveInclinePct: hm.liveInclinePct,
        nudges: hm.nudges,
        elapsedSec: samples.length,
        nowMs: Date.now(),
      });
      hrAuto.updateConfig({ athleteHrMax: getSettings().hrMax }, Date.now());
      lastHrStatus = hrAuto.status;
    } else if (indoorResume) {
      tgt = { ...tgt, hrAuto: false };
      liveTargetIncline = tgt.targetIncline;
      hrUsedInSession = false;
      hrAuto.updateConfig({ enabled: false, athleteHrMax: getSettings().hrMax }, Date.now());
      lastHrStatus = hrAuto.status;
    }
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
  const bgTick = (): void => {
    if (dead || state !== 'running') return;
    const fg = typeof isAppForeground === 'function' ? isAppForeground() : !document.hidden;
    if (fg) return;
    const now = Date.now();
    if (now - lastBgTickAt < 500) return;
    lastBgTickAt = now;
    if (isIndoor() && treadLan?.isActive() && !treadmillBleFresh(now)) {
      void treadLan.pollOnce(now);
    }
    paintLive();
  };
  const offBgHr = hrBeat.on(bgTick);
  const offBgBike = bikeFrame.on(bgTick);
  const offBgRelay = onNativeRelayTick(bgTick);
  offBgDrive = () => { offBgHr(); offBgBike(); offBgRelay(); };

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
    closeHrSheet?.();
    closeHrSheet = null;
    clearHoldRepeaters();
    pauseCtl?.dispose();
    pauseCtl = null;
    treadLan?.stop();
    treadDeck.dispose();
    setTreadmillPackKg(0);
    releaseBike();
    void gps?.stop();
    if (timer) clearInterval(timer);
    offBgDrive?.();
    offBgDrive = null;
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
