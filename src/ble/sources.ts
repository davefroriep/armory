import { bikeLink, hrLink, spinLink, treadmillLink } from './devices';
import { getNativeTelemetry, isNative } from '../native/service';
import { getSettings } from '../store/settings';
import type { GpsStatus } from '../workout/gps';
import { bikeFresh, hrFresh, linkStatus, live, mergeNativeBikeFreshness, mergeNativeHr, treadmillBleFresh } from './telemetry';

export type BikeKind = 'airbike' | 'spin' | 'treadmill';

let bikeKind: BikeKind = 'airbike';
let runSourceActive = false;
let runGpsStatus: GpsStatus = 'idle';

export const activeBikeKind = (): BikeKind => bikeKind;
export const isRunSourceActive = (): boolean => bikeKind === 'treadmill' && runSourceActive;
export const activeBikeLink = () => (
  bikeKind === 'spin' ? spinLink : bikeKind === 'treadmill' ? treadmillLink : bikeLink
);

export function setRunGpsStatus(status: GpsStatus): void {
  if (runGpsStatus === status) return;
  runGpsStatus = status;
  linkStatus.emit();
}

export function getRunGpsStatus(): GpsStatus {
  return runGpsStatus;
}

/** Start (or keep) the sensors this screen needs. Silent: no chooser prompts. */
export function ensureSensors(opts: { bike: false | boolean | BikeKind; useRunSource?: boolean }): void {
  if (opts.bike) {
    bikeKind = opts.bike === 'spin' ? 'spin' : opts.bike === 'treadmill' ? 'treadmill' : 'airbike';
    runSourceActive = bikeKind === 'treadmill' && !!opts.useRunSource;
  } else {
    runSourceActive = false;
    releaseBike();
  }
  void hrLink.ensure();
  if (opts.bike) {
    if (bikeKind === 'spin') {
      bikeLink.release();
      treadmillLink.release();
      void spinLink.ensure();
    } else if (bikeKind === 'treadmill') {
      bikeLink.release();
      spinLink.release();
      if (!runSourceActive || getSettings().runSource === 'smart') void treadmillLink.ensure();
      else treadmillLink.release();
    } else {
      spinLink.release();
      treadmillLink.release();
      void bikeLink.ensure();
    }
  }
}

/** Retry a stalled sensor link right now (app resumed, chip tapped). */
export function kickSensors(): void {
  hrLink.kick();
  activeBikeLink().kick();
}

/**
 * Safe foreground resume recovery: grants a 12s watchdog grace window, syncs live HR/machine
 * freshness from the native BLE ring buffer, then kicks only genuinely disconnected links.
 */
export async function onAppForegroundResume(): Promise<void> {
  hrLink.noteForegroundResume(12_000);
  bikeLink.noteForegroundResume(12_000);
  spinLink.noteForegroundResume(12_000);
  treadmillLink.noteForegroundResume(12_000);
  if (isNative()) {
    try {
      const batch = await getNativeTelemetry(Date.now() - 20_000, 600);
      if (batch) {
        mergeNativeHr(batch.hr);
        mergeNativeBikeFreshness(batch.bike);
      }
    } catch { /* ignore */ }
  }
  kickSensors();
}

export function releaseBike(): void {
  runSourceActive = false;
  bikeLink.release();
  spinLink.release();
  treadmillLink.release();
}

export type ChipKind = 'hr' | 'bike';
export interface ChipView {
  cls: 'on' | 'busy' | 'off' | 'na';
  text: string;
}

export function chipView(kind: ChipKind): ChipView {
  const spin = bikeKind === 'spin';
  const tread = bikeKind === 'treadmill';
  if (kind === 'bike' && isRunSourceActive()) {
    const src = getSettings().runSource;
    if (src === 'manual') return { cls: 'on', text: 'MANUAL' };
    if (src === 'gps') {
      if (runGpsStatus === 'tracking' || runGpsStatus === 'idle') return { cls: 'on', text: 'GPS' };
      if (runGpsStatus === 'denied' || runGpsStatus === 'unavailable') {
        return { cls: 'off', text: runGpsStatus === 'denied' ? 'NO GPS' : 'GPS OFF' };
      }
      return { cls: 'busy', text: 'GPS …' };
    }
  }
  const link = kind === 'hr' ? hrLink : activeBikeLink();
  if (kind === 'bike' && tread && !link.connected && live.dev === 'treadmill' && bikeFresh()) {
    return { cls: 'on', text: `${(live.spd / 1.609344).toFixed(1)} MPH · LAN` };
  }
  if (link.state === 'unsupported') return { cls: 'na', text: kind === 'hr' ? '♥ NO BLE' : 'NO BLE' };
  if (link.connected) {
    if (kind === 'hr') return { cls: 'on', text: hrFresh() ? `♥ ${live.hr}` : '♥ …' };
    // Live watts (Spin), speed MPH (Treadmill), or pedal RPM (AirBike) on the chip doubles as alive confirmation.
    return bikeFresh()
      ? {
          cls: 'on',
          text: tread
            ? `${(live.spd / 1.609344).toFixed(1)} MPH${!treadmillBleFresh() ? ' · LAN' : ''}`
            : spin ? `${Math.round(live.w)} W` : `${Math.round(live.cad)} RPM`,
        }
      : { cls: 'busy', text: tread ? 'TREAD …' : spin ? 'SPIN …' : 'BIKE …' };
  }
  if (link.state === 'connecting' || link.state === 'lost') {
    return { cls: 'busy', text: kind === 'hr' ? '♥ …' : tread ? 'TREAD …' : spin ? 'SPIN …' : 'BIKE …' };
  }
  return { cls: 'off', text: kind === 'hr' ? '♥ CONNECT' : tread ? 'CONNECT TREAD' : spin ? 'CONNECT SPIN' : 'CONNECT BIKE' };
}

/** Tap on a chip: pairs if not connected (needs the user gesture), or recovers a stalled link. */
export function chipTap(kind: ChipKind): void {
  const link = kind === 'hr' ? hrLink : activeBikeLink();
  if (link.state === 'unsupported') return;
  if (link.connected) {
    const fresh = kind === 'hr' ? hrFresh() : bikeFresh();
    if (!fresh) link.kick();
    return;
  }
  // Already paired: just retry now. First time (or after Forget): open the chooser.
  if (link.hasDevice) link.kick(true);
  else void link.pair();
}

/** Status line for the HUD while the machine is not delivering data. */
export function bikeStatusNote(): string {
  if (isRunSourceActive()) {
    const src = getSettings().runSource;
    if (src === 'manual') return '';
    if (src === 'gps') {
      if (runGpsStatus === 'tracking') return '';
      if (runGpsStatus === 'denied') return 'Location permission denied — tap GPS pill to switch source or allow location.';
      if (runGpsStatus === 'unavailable') return 'GPS unavailable — tap GPS pill to switch to Manual or Smart Tread.';
      return 'Acquiring outdoor GPS fix…';
    }
  }
  const link = activeBikeLink();
  if (bikeKind === 'treadmill' && live.dev === 'treadmill' && bikeFresh()) return '';
  if (link.connected) return bikeFresh() ? '' : 'Connected · waiting for the first reading…';
  const raw = link.diag();
  const d = bikeKind === 'treadmill' ? raw.replace('BIKE chip', 'TREAD chip') : raw;
  const label = bikeKind === 'treadmill' ? 'Horizon T101 Pod' : bikeKind === 'spin' ? 'Spin Bike (SS2K)' : 'AirBike';
  return d ? `${label}: ${d}. Tap the chip to retry.` : '';
}

export { linkStatus };
