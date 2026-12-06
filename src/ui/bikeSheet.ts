import { bikeLink, spinLink } from '../ble/devices';
import { activeBikeKind, activeBikeLink, chipTap } from '../ble/sources';
import { bikeFrame, bikeFresh, linkStatus, live, resetTreadmillOdometer } from '../ble/telemetry';
import { fmtPace } from '../domain/gps';
import { wallboard } from '../wallboard/sync';
import { esc } from './dom';
import { confirmSheet, openSheet, toast } from './lifts/kit';

let activeBikeSheet: { close: () => void } | null = null;

/** Opens AirBike or Spin Bike (SS2K) BLE diagnostics & controls when connected, or pairs on tap. */
export function openBikeSheet(): void {
  const link = activeBikeLink();
  if (!link.connected) {
    chipTap('bike');
    return;
  }
  if (activeBikeSheet) return;

  let dead = false;
  let offFrame = () => {};
  let offLink = () => {};
  let layoutKey = '';

  const sh = openSheet('<div id="bkBody"></div>', {
    onClose: () => {
      dead = true;
      offFrame();
      offLink();
      activeBikeSheet = null;
    },
  });
  activeBikeSheet = sh;
  const host = sh.body.querySelector<HTMLElement>('#bkBody')!;

  const mountLayout = (kind: 'air' | 'spin' | 'tread'): void => {
    const statLabels = kind === 'tread'
      ? [['SPEED', 'bkV0'], ['PACE', 'bkV1'], ['INCLINE', 'bkV2'], ['CADENCE', 'bkV3'], ['DIST', 'bkV4'], ['CAL', 'bkV5']]
      : kind === 'spin'
        ? [['POWER', 'bkV0'], ['PEDAL', 'bkV1'], ['LEVEL', 'bkV2'], ['CONTROL', 'bkV3'], ['POT ADC', 'bkV4'], ['STEPS', 'bkV5']]
        : [['POWER', 'bkV0'], ['PEDAL', 'bkV1'], ['FAN RPM', 'bkV2'], ['PULSES', 'bkV3'], ['DT (µs)', 'bkV4'], ['RATIO', 'bkV5']];
    const row = (items: string[][]): string =>
      `<div class="stats three flat">${items.map(([lbl, id]) => `<div><small>${lbl}</small><b id="${id}">--</b></div>`).join('')}</div>`;
    const actBtns = kind === 'tread'
      ? '<button class="btn primary big" type="button" data-bk="zero-tread">Reset Pod Odometer</button><button class="btn big" type="button" data-bk="drop">Disconnect Treadmill</button>'
      : kind === 'spin'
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
    const nextLayout: 'air' | 'spin' | 'tread' = isTread ? 'tread' : isSpin ? 'spin' : 'air';
    if (nextLayout !== layoutKey) {
      layoutKey = nextLayout;
      mountLayout(nextLayout);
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

    const q = (id: string) => host.querySelector<HTMLElement>('#' + id);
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
    const btn = (e.target as HTMLElement).closest<HTMLButtonElement>('[data-bk]');
    const b = btn?.dataset.bk;
    if (!b || btn?.disabled) return;
    const curLink = activeBikeLink();
    if (b === 'close') { sh.close(); return; }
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
  render();
}
