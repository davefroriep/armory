import { bikeLink, spinLink } from '../ble/devices';
import { activeBikeKind, activeBikeLink, chipTap, ensureSensors, getRunGpsStatus, isRunSourceActive } from '../ble/sources';
import { bikeFrame, bikeFresh, linkStatus, live, resetTreadmillOdometer } from '../ble/telemetry';
import { createTreadmillController, type TreadUpperStatus } from '../ble/treadmillControl';
import { fmtPace } from '../domain/gps';
import { getSettings, settingsChanged, updateSettings } from '../store/settings';
import type { RunSourceMode } from '../types';
import { wallboard } from '../wallboard/sync';
import { esc } from './dom';
import { confirmSheet, openSheet, toast } from './lifts/kit';

let activeBikeSheet: { close: () => void } | null = null;

/** Opens AirBike / Spin Bike diagnostics, or the 3-way Run Source Sheet (Smart Tread / Manual Tread / Outdoor GPS). */
export function openBikeSheet(): void {
  const runSrcMode = isRunSourceActive();
  const link = activeBikeLink();
  if (!runSrcMode && !link.connected) {
    chipTap('bike');
    return;
  }
  if (activeBikeSheet) return;

  let dead = false;
  let offFrame = () => {};
  let offLink = () => {};
  let offSettings = () => {};
  let layoutKey = '';
  let upperStatus: TreadUpperStatus | null = null;
  const upperCtrl = runSrcMode
    ? createTreadmillController({ baseUrl: () => getSettings().treadUpperUrl })
    : null;

  const sh = openSheet('<div id="bkBody"></div>', {
    onClose: () => {
      dead = true;
      offFrame();
      offLink();
      offSettings();
      upperCtrl?.dispose();
      activeBikeSheet = null;
    },
  });
  activeBikeSheet = sh;
  const host = sh.body.querySelector<HTMLElement>('#bkBody')!;

  const runSources: { mode: RunSourceMode; label: string; sub: string }[] = [
    { mode: 'smart', label: 'Smart Tread (T101 / FTMS)', sub: 'Live BLE + LAN speed & incline' },
    { mode: 'manual', label: 'Manual Tread (Prescribed)', sub: 'Logs target pace & distance (hotel / non-smart)' },
    { mode: 'gps', label: 'Outdoor GPS Run', sub: 'Live GPS pace, route map & elevation' },
  ];

  const mountLayout = (nextKey: string): void => {
    const [kindPart, srcPart, connPart] = nextKey.split(':');
    if (kindPart === 'tread') {
      const src = srcPart as RunSourceMode;
      const connected = connPart === '1';
      const sourceList = `<div class="alist" style="margin:6px 0 8px">
        ${runSources.map((s) => `<button type="button" class="aitem${src === s.mode ? ' on' : ''}" data-run-src="${s.mode}">
          <b>${esc(s.label)}</b><small>${esc(s.sub)}</small>
        </button>`).join('')}
      </div>`;
      const autoRow = src === 'smart'
        ? `<div class="alist" style="margin:6px 0 8px"><button type="button" class="aitem" id="bkAutoRow" data-bk="toggle-auto"><b id="bkAutoTitle">Auto-Tread Control</b><small id="bkAutoSub">Checking 192.168.1.10…</small></button></div>`
        : '';
      if (src === 'smart' && connected) {
        const statLabels = [['SPEED', 'bkV0'], ['PACE', 'bkV1'], ['INCLINE', 'bkV2'], ['CADENCE', 'bkV3'], ['DIST', 'bkV4'], ['CAL', 'bkV5']];
        const row = (items: string[][]): string =>
          `<div class="stats three flat">${items.map(([lbl, id]) => `<div><small>${lbl}</small><b id="${id}">--</b></div>`).join('')}</div>`;
        host.innerHTML = `<h3 class="sh-title" id="bkTitle"></h3>
          <p class="sh-text" id="bkSub"></p>
          ${sourceList}
          ${autoRow}
          ${row(statLabels.slice(0, 3))}
          ${row(statLabels.slice(3, 6))}
          <p class="sh-text" id="bkOdo"></p>
          <button class="btn primary big" type="button" data-bk="zero-tread">Reset Pod Odometer</button>
          <button class="btn big" type="button" data-bk="drop">Disconnect Treadmill</button>
          <button class="btn big" type="button" data-bk="close">Close</button>`;
      } else if (src === 'smart') {
        host.innerHTML = `<h3 class="sh-title" id="bkTitle"></h3>
          <p class="sh-text" id="bkSub"></p>
          ${sourceList}
          ${autoRow}
          <button class="btn primary big" type="button" data-bk="connect-tread">Connect Smart Treadmill</button>
          <button class="btn big" type="button" data-bk="close">Close</button>`;
      } else {
        host.innerHTML = `<h3 class="sh-title" id="bkTitle"></h3>
          <p class="sh-text" id="bkSub"></p>
          ${sourceList}
          <button class="btn big" type="button" data-bk="close">Done</button>`;
      }
      return;
    }

    const isSpin = kindPart === 'spin';
    const isPodOnly = kindPart === 'tread-pod';
    const statLabels = isPodOnly
      ? [['SPEED', 'bkV0'], ['PACE', 'bkV1'], ['INCLINE', 'bkV2'], ['CADENCE', 'bkV3'], ['DIST', 'bkV4'], ['CAL', 'bkV5']]
      : isSpin
        ? [['POWER', 'bkV0'], ['PEDAL', 'bkV1'], ['LEVEL', 'bkV2'], ['CONTROL', 'bkV3'], ['POT ADC', 'bkV4'], ['STEPS', 'bkV5']]
        : [['POWER', 'bkV0'], ['PEDAL', 'bkV1'], ['FAN RPM', 'bkV2'], ['PULSES', 'bkV3'], ['DT (µs)', 'bkV4'], ['RATIO', 'bkV5']];
    const row = (items: string[][]): string =>
      `<div class="stats three flat">${items.map(([lbl, id]) => `<div><small>${lbl}</small><b id="${id}">--</b></div>`).join('')}</div>`;
    const actBtns = isPodOnly
      ? '<button class="btn primary big" type="button" data-bk="zero-tread">Reset Pod Odometer</button><button class="btn big" type="button" data-bk="drop">Disconnect Treadmill</button>'
      : isSpin
        ? '<button class="btn primary big" type="button" data-bk="easy">Free Spin · Easy Lvl 5</button><button class="btn big" type="button" data-bk="drop">Disconnect Spin Bike</button>'
        : '<button class="btn primary big" type="button" data-bk="zero">Zero Bike Distance &amp; Calories</button><button class="btn big" type="button" data-bk="drop">Disconnect Bike</button>';
    host.innerHTML = `<h3 class="sh-title" id="bkTitle"></h3>
      <p class="sh-text" id="bkSub"></p>
      ${row(statLabels.slice(0, 3))}
      ${row(statLabels.slice(3, 6))}
      <p class="sh-text" id="bkOdo"></p>
      ${actBtns}
      <button class="btn big" type="button" data-bk="close">Close</button>`;
  };

  const render = (): void => {
    if (dead) return;
    const fresh = bikeFresh();
    const curKind = activeBikeKind();
    const curLink = activeBikeLink();
    const isSpin = curKind === 'spin';
    const isTread = curKind === 'treadmill';
    const runSheet = isRunSourceActive();
    const runSrc = getSettings().runSource;
    const nextLayout = runSheet
      ? `tread:${runSrc}:${curLink.connected ? '1' : '0'}`
      : isTread ? 'tread-pod' : isSpin ? 'spin' : 'air';
    if (nextLayout !== layoutKey) {
      layoutKey = nextLayout;
      mountLayout(nextLayout);
    }

    const q = (id: string) => host.querySelector<HTMLElement>('#' + id);
    if (runSheet) {
      const gpsSt = getRunGpsStatus();
      const title = runSrc === 'manual'
        ? 'Manual Treadmill'
        : runSrc === 'gps'
          ? 'Outdoor GPS Run'
          : (curLink.connected ? (curLink.deviceName || 'Horizon T101 Pod') : 'Run Source');
      const sub = runSrc === 'manual'
        ? 'Prescribed pace & incline feed distance, pace & Intervals.icu — ideal for hotel or non-smart treadmills.'
        : runSrc === 'gps'
          ? (gpsSt === 'tracking'
              ? 'GPS locked · recording outdoor route, pace & altitude.'
              : gpsSt === 'denied'
                ? 'Location permission denied — allow location or pick Manual/Smart Tread.'
                : 'GPS starts tracking automatically on the Run HUD.')
          : curLink.connected
            ? (fresh ? 'Connected · 1 Hz FTMS + RSC BLE' : 'Connected · waiting for frames…')
            : (curLink.diag() || 'Connect Horizon T101 Pod or any FTMS treadmill, or switch to Manual / Outdoor GPS.');
      const tEl = q('bkTitle');
      if (tEl) tEl.textContent = title;
      const sEl = q('bkSub');
      if (sEl) sEl.textContent = sub;
      const aRow = q('bkAutoRow');
      if (aRow) {
        const autoOn = getSettings().autoTreadEnabled;
        aRow.classList.toggle('on', autoOn && !!upperStatus?.online);
        const aTitle = q('bkAutoTitle');
        const aSub = q('bkAutoSub');
        if (aTitle) aTitle.textContent = `Auto-Tread Control · ${autoOn ? 'ON' : 'OFF'}`;
        if (aSub) {
          aSub.textContent = !upperStatus
            ? `Checking ${getSettings().treadUpperUrl}…`
            : upperStatus.online
              ? `Online (${upperStatus.fwRev}${upperStatus.rssi != null ? ` · ${upperStatus.rssi} dBm` : ''}) · Pause releases automatically`
              : `Offline (${getSettings().treadUpperUrl}) — home Wi-Fi required`;
        }
      }
      if (runSrc === 'smart' && curLink.connected) {
        const distMi = (live.dist / 1609.344).toFixed(2);
        const mph = live.spd / 1.609344;
        const pace = mph >= 0.5 ? `${fmtPace(3600 / mph)} /mi` : '--:--';
        const vals = [
          `${mph.toFixed(1)} mph`,
          pace,
          `${live.incline.toFixed(1)}%`,
          live.cad > 0 ? `${Math.round(live.cad)} spm` : '--',
          `${distMi} mi`,
          `${Math.round(live.kcal)} kcal`,
        ];
        vals.forEach((v, i) => {
          const el = q(`bkV${i}`);
          if (el) el.textContent = v;
        });
        const oEl = q('bkOdo');
        if (oEl) oEl.textContent = `Pod odometer: ${distMi} mi · ${live.kcal.toFixed(1)} ACSM kcal`;
      }
      return;
    }

    const fallbackTitle = isTread ? 'Horizon T101 Pod' : isSpin ? 'SS2K_Tuner' : 'AssaultBike';
    const title = curLink.deviceName || fallbackTitle;
    const sub = fresh
      ? (isTread ? 'Connected · 1 Hz FTMS + RSC BLE' : 'Connected · 5 Hz Direct BLE (NUS)')
      : 'Connected · waiting for frames…';
    const distMi = (live.dist / 1609.344).toFixed(2);
    const mph = live.spd / 1.609344;
    const pace = mph >= 0.5 ? `${fmtPace(3600 / mph)} /mi` : '--:--';
    const vals = isTread
      ? [
          `${mph.toFixed(1)} mph`,
          pace,
          `${live.incline.toFixed(1)}%`,
          live.cad > 0 ? `${Math.round(live.cad)} spm` : '--',
          `${distMi} mi`,
          `${Math.round(live.kcal)} kcal`,
        ]
      : isSpin
      ? [
          `${Math.round(live.w)} W`,
          `${live.cad.toFixed(1)} RPM`,
          live.lvl > 0 ? live.lvl.toFixed(0) : '--',
          live.mode === 1 ? `ERG ${live.tgtW} W` : `LVL ${live.tlvl || '--'}`,
          live.pot ? String(live.pot) : '--',
          live.pos ? String(live.pos) : '--',
        ]
      : [
          `${Math.round(live.w)} W`,
          live.cad.toFixed(1),
          String(Math.round(live.fan)),
          live.pls ? String(live.pls) : '--',
          live.dt ? String(live.dt) : '--',
          live.ratio.toFixed(2),
        ];
    const odo = isTread
      ? `Pod odometer: ${distMi} mi · ${live.kcal.toFixed(1)} ACSM kcal`
      : isSpin
      ? `Virtual odometer: ${distMi} mi · ${live.kcal.toFixed(1)} kcal (1:1 kJ)`
      : `Bike odometer: ${distMi} mi · ${live.kcal.toFixed(1)} Assault kcal`;

    const tEl = q('bkTitle');
    if (tEl) tEl.textContent = title;
    const sEl = q('bkSub');
    if (sEl) sEl.textContent = sub;
    vals.forEach((v, i) => {
      const el = q(`bkV${i}`);
      if (el) el.textContent = v;
    });
    const oEl = q('bkOdo');
    if (oEl) oEl.textContent = odo;
  };

  sh.body.addEventListener('click', async (e) => {
    const srcBtn = (e.target as HTMLElement).closest<HTMLButtonElement>('[data-run-src]');
    if (srcBtn) {
      const mode = srcBtn.dataset.runSrc as RunSourceMode;
      const curMode = getSettings().runSource;
      if (mode !== curMode) {
        updateSettings({ runSource: mode });
        ensureSensors({ bike: 'treadmill', useRunSource: true });
        linkStatus.emit();
        if (mode === 'manual') {
          toast('Manual treadmill · logging prescribed pace');
        } else if (mode === 'gps') {
          toast('Outdoor GPS Run mode');
        }
      }
      render();
      return;
    }

    const btn = (e.target as HTMLElement).closest<HTMLButtonElement>('[data-bk]');
    const b = btn?.dataset.bk;
    if (!b || btn?.disabled) return;
    const curLink = activeBikeLink();
    if (b === 'close') { sh.close(); return; }
    if (b === 'toggle-auto') {
      const next = !getSettings().autoTreadEnabled;
      updateSettings({ autoTreadEnabled: next });
      if (!next && upperStatus?.online) void upperCtrl?.releaseTarget();
      toast(next ? 'Auto-Tread ON' : 'Auto-Tread OFF (released)');
      render();
      return;
    }
    if (b === 'connect-tread') {
      ensureSensors({ bike: 'treadmill', useRunSource: true });
      chipTap('bike');
      render();
      return;
    }
    if (b === 'zero') {
      if (wallboard.latestState.mode === 'cardio') {
        const ok = await confirmSheet('Zero bike odometer?', 'A workout is currently running. Session totals will keep accumulating, but the bike odometer will reset.', 'Reset');
        if (!ok || dead) return;
      }
      btn.disabled = true;
      try {
        await bikeLink.command('RESET_PULSES');
        toast('Sent RESET_PULSES to AssaultBike');
      } catch (err) {
        toast(`Command failed: ${esc((err as Error).message)}`);
      } finally {
        if (!dead && btn.isConnected) btn.disabled = false;
      }
      return;
    }
    if (b === 'easy') {
      btn.disabled = true;
      try {
        await spinLink.command('SET_MODE:0');
        await spinLink.command('SET_LEVEL:5');
        toast('SS2K set to Free Mode · Level 5');
      } catch (err) {
        toast(`Command failed: ${esc((err as Error).message)}`);
      } finally {
        if (!dead && btn.isConnected) btn.disabled = false;
      }
      return;
    }
    if (b === 'zero-tread') {
      resetTreadmillOdometer();
      toast('Treadmill odometer reset');
      render();
      return;
    }
    if (b === 'drop') {
      curLink.release();
      sh.close();
    }
  });

  offFrame = bikeFrame.on(render);
  offLink = linkStatus.on(render);
  offSettings = settingsChanged.on(render);
  if (upperCtrl && getSettings().runSource === 'smart') {
    void upperCtrl.probe(1200).then((st) => {
      if (dead) return;
      upperStatus = st;
      render();
    });
  }
  render();
}
