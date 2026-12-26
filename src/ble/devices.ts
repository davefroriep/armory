import { BleLink } from './link';
import { parseBikeLine, parseFtmsTreadmill, parseHeartRatePacket, parseRscMeasurement, LineBuffer } from './parsers';
import { recordPolarBattery, recordPolarFirmware, recordPolarLinkEvent, recordPolarPacket } from './polarDiag';
import { live, pushBike, pushHr, pushTreadmill } from './telemetry';
import { transport } from './transport';
import { getSettings } from '../store/settings';

const HR_SERVICE = '0000180d-0000-1000-8000-00805f9b34fb';
const HR_CHAR = '00002a37-0000-1000-8000-00805f9b34fb';
const BATT_SERVICE = '0000180f-0000-1000-8000-00805f9b34fb';
const BATT_CHAR = '00002a19-0000-1000-8000-00805f9b34fb';
const DEVINFO_SERVICE = '0000180a-0000-1000-8000-00805f9b34fb';
const FW_REV_CHAR = '00002a26-0000-1000-8000-00805f9b34fb';
const HR_SILENCE_MS = 10_000;

class PolarLink extends BleLink {
  protected silenceLabel = 'Polar H10';

  constructor() {
    super('armory.ble.polar', {
      services: [HR_SERVICE],
      optionalServices: [BATT_SERVICE, DEVINFO_SERVICE],
      matches: (n) => /polar/i.test(n),
    });
  }

  /** Polar H10 streams 1 Hz HR continuously; 10 s of silence means a dead/zombie GATT link. */
  protected isHealthy(): boolean {
    return Date.now() - Math.max(this.connectedAt, live.hrAt) < HR_SILENCE_MS;
  }

  protected override onLinkEvent(ev: 'connected' | 'disconnected' | 'watchdog_reconnect'): void {
    recordPolarLinkEvent(ev);
  }

  /** Reads standard BLE Battery Service (0x180F/0x2A19) if currently connected. */
  async readBatteryNow(): Promise<number | null> {
    if (!this.id || !this.connected || !transport.read) return null;
    try {
      const dv = await transport.read(this.id, BATT_SERVICE, BATT_CHAR);
      if (dv && dv.byteLength >= 1) {
        const pct = dv.getUint8(0);
        recordPolarBattery(pct);
        return pct;
      }
    } catch { /* optional service */ }
    return null;
  }

  protected async subscribe(id: string): Promise<void> {
    await transport.subscribe(id, HR_SERVICE, HR_CHAR, (dv) => {
      const pkt = parseHeartRatePacket(dv);
      recordPolarPacket(pkt);
      pushHr(pkt.hr);
    });
    // Non-blocking battery & firmware probe for the Polar H10 forever diagnostic log.
    if (transport.read) {
      void transport.read(id, BATT_SERVICE, BATT_CHAR).then((dv) => {
        if (dv && dv.byteLength >= 1) recordPolarBattery(dv.getUint8(0));
      }).catch(() => {});
      void transport.read(id, DEVINFO_SERVICE, FW_REV_CHAR).then((dv) => {
        if (dv && dv.byteLength > 0) {
          const fw = new TextDecoder().decode(new Uint8Array(dv.buffer, dv.byteOffset, dv.byteLength)).replace(/\0/g, '').trim();
          if (fw) recordPolarFirmware(fw);
        }
      }).catch(() => {});
    }
  }
}

export const NUS_SERVICE = '6e400001-b5a3-f393-e0a9-e50e24dcca9e';
const NUS_TX = '6e400003-b5a3-f393-e0a9-e50e24dcca9e';
const NUS_RX = '6e400002-b5a3-f393-e0a9-e50e24dcca9e';

const BIKE_SILENCE_MS = 6000;
const CMD_PACE_MS = 35;

class NusBikeLink extends BleLink {
  protected silenceLabel = this.spec.namePrefix || 'bike';
  private lines = new LineBuffer();
  private txChain: Promise<void> = Promise.resolve();
  private lastTxAt = 0;

  /** Both bikes stream at 5 Hz even when idle, so 6 s of silence means the link is dead. */
  protected isHealthy(): boolean {
    return Date.now() - Math.max(this.connectedAt, live.bikeAt) < BIKE_SILENCE_MS;
  }

  protected async subscribe(id: string): Promise<void> {
    this.lines.reset();
    await transport.subscribe(id, NUS_SERVICE, NUS_TX, (dv) => {
      for (const line of this.lines.push(new Uint8Array(dv.buffer, dv.byteOffset, dv.byteLength))) {
        const f = parseBikeLine(line);
        if (f) pushBike(f);
      }
    });
  }

  /** ASCII command to the bike, serialized & paced so Android GATT / ESP32 BLE RX never drop back-to-back writes. */
  command(cmd: string): Promise<void> {
    const run = async (): Promise<void> => {
      if (!this.id || !this.connected) return;
      const wait = CMD_PACE_MS - (Date.now() - this.lastTxAt);
      const hidden = typeof document !== 'undefined' && document.hidden;
      if (wait > 0 && !hidden) await new Promise((r) => setTimeout(r, wait));
      if (!this.id || !this.connected) return;
      this.lastTxAt = Date.now();
      await transport.write(this.id, NUS_SERVICE, NUS_RX, new TextEncoder().encode(cmd + '\n'));
    };
    const next = this.txChain.then(run, run);
    this.txChain = next.catch(() => {});
    return next;
  }
}

export const hrLink = new PolarLink();
export const bikeLink = new NusBikeLink('armory.ble.airbike', {
  services: [NUS_SERVICE],
  names: ['AssaultBike'],
  namePrefix: 'AssaultBike',
  matches: (n) => n === 'AssaultBike',
});
export const spinLink = new NusBikeLink('armory.ble.spin', {
  services: [NUS_SERVICE],
  names: ['SS2K_Tuner'],
  namePrefix: 'SS2K',
  matches: (n) => /^SS2K/i.test(n),
});

export const FTMS_SERVICE = '00001826-0000-1000-8000-00805f9b34fb';
const FTMS_TREADMILL_CHAR = '00002acd-0000-1000-8000-00805f9b34fb';
export const RSC_SERVICE = '00001814-0000-1000-8000-00805f9b34fb';
const RSC_MEAS_CHAR = '00002a53-0000-1000-8000-00805f9b34fb';

const TREADMILL_SILENCE_MS = 8000;

class TreadmillLink extends BleLink {
  protected silenceLabel = 'Horizon T101 Pod';
  private lastCadSpm = 0;

  protected isHealthy(): boolean {
    return Date.now() - Math.max(this.connectedAt, live.bleBikeAt) < TREADMILL_SILENCE_MS;
  }

  protected async subscribe(id: string): Promise<void> {
    this.lastCadSpm = 0;
    await transport.subscribe(id, FTMS_SERVICE, FTMS_TREADMILL_CHAR, (dv) => {
      const f = parseFtmsTreadmill(dv);
      if (!f) return;
      pushTreadmill({
        spdKmh: f.spdKmh,
        inclinePct: f.inclinePct,
        cadenceSpm: this.lastCadSpm,
        weightKg: getSettings().weightKg ?? undefined,
      });
    });
    try {
      await transport.subscribe(id, RSC_SERVICE, RSC_MEAS_CHAR, (dv) => {
        const r = parseRscMeasurement(dv);
        if (r) this.lastCadSpm = r.cadenceSpm;
      });
    } catch {
      /* RSC cadence is optional */
    }
  }
}

export const treadmillLink = new TreadmillLink('armory.ble.treadmill', {
  services: [FTMS_SERVICE],
  optionalServices: [RSC_SERVICE],
  names: ['Horizon T101 Pod'],
  namePrefix: 'Horizon',
  matches: (n) => /horizon|t101|treadmill/i.test(n),
});
