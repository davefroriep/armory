import { beforeEach, describe, expect, it } from 'vitest';
import { parseHeartRate, parseHeartRatePacket } from '../src/ble/parsers';
import {
  analyzePolarTrends,
  beginPolarSession,
  finishPolarSession,
  getPolarForeverLog,
  livePolar,
  mergePolarForeverLog,
  recordPolarBattery,
  recordPolarFirmware,
  recordPolarLinkEvent,
  recordPolarPacket,
  resetPolarDiagForTests,
  serializePolarForeverJsonl,
  type PolarForeverEntry,
} from '../src/ble/polarDiag';
import { assembleFullBackup } from '../src/store/backupCodec';
import { DEFAULTS as APP_DEFAULTS } from '../src/store/settings';
import { liftSettings } from '../src/lifts/settings';
import type { Sample, WorkoutMeta } from '../src/types';

function mkDv(bytes: number[]): DataView {
  return new DataView(new Uint8Array(bytes).buffer);
}

function mkMeta(id: string, startEpochMs: number, equipment: WorkoutMeta['equipment'] = 'airbike'): WorkoutMeta {
  return {
    id,
    equipment,
    programId: equipment === 'airbike' ? 'n4x4' : 'strength',
    name: equipment === 'airbike' ? 'AirBike Z5' : 'Upper 1',
    startEpochMs,
    status: 'saved',
    seconds: 120,
    kj: 20,
    avgW: 180,
    maxW: 270,
    avgHr: 150,
    maxHr: 175,
    rpe: 7,
    eventId: null,
    upload: 'done',
    patched: true,
    activityId: null,
    lastError: null,
  };
}

describe('Polar H10 packet parser & forever diagnostic log', () => {
  beforeEach(() => {
    resetPolarDiagForTests();
  });

  it('parses 0x2A37 Sensor Contact bits, 8/16-bit HR, and R-R interval counts', () => {
    // flags = 0x16 -> 8-bit HR, contact supported (0x04), contact detected (0x02), RR present (0x10)
    const p1 = parseHeartRatePacket(mkDv([0x16, 169, 0x5e, 0x01, 0x62, 0x01]));
    expect(p1).toEqual({ hr: 169, contactSupported: true, contactDetected: true, rrCount: 2 });
    expect(parseHeartRate(mkDv([0x16, 169, 0x5e, 0x01]))).toBe(169);

    // flags = 0x04 -> contact supported, NOT detected, HR = 0
    const p2 = parseHeartRatePacket(mkDv([0x04, 0]));
    expect(p2).toEqual({ hr: 0, contactSupported: true, contactDetected: false, rrCount: 0 });

    // flags = 0x01 -> 16-bit HR, contact unsupported
    const p3 = parseHeartRatePacket(mkDv([0x01, 0xb2, 0x00]));
    expect(p3).toEqual({ hr: 178, contactSupported: false, contactDetected: true, rrCount: 0 });
  });

  it('separates strap skin-contact loss from BLE radio disconnects and persists forever with battery & FW', () => {
    const t0 = Date.UTC(2026, 11, 25, 21, 38, 0);
    recordPolarBattery(90, t0);
    recordPolarFirmware('3.3.1');
    const meta = mkMeta('sess_polar_1', t0, 'airbike');
    beginPolarSession(meta);

    // 20s clean -> 3s contact loss -> 20s clean -> 1 BLE disconnect -> reconnect
    recordPolarPacket({ hr: 169, contactSupported: true, contactDetected: true, rrCount: 1 }, t0 + 10_000);
    recordPolarPacket({ hr: 0, contactSupported: true, contactDetected: false, rrCount: 0 }, t0 + 20_000);
    recordPolarPacket({ hr: 0, contactSupported: true, contactDetected: false, rrCount: 0 }, t0 + 22_000);
    recordPolarPacket({ hr: 168, contactSupported: true, contactDetected: true, rrCount: 1 }, t0 + 23_000);
    recordPolarLinkEvent('disconnected', t0 + 50_000);
    recordPolarLinkEvent('connected', t0 + 54_000);

    const samples: Sample[] = [];
    for (let t = 0; t < 120; t++) {
      const hr = (t >= 20 && t <= 22) ? 0 : 165;
      samples.push({ t, w: 270, cad: 59, hr, dist: t * 8, kcal: t * 0.25, tr: 59 });
    }

    const entry = finishPolarSession(meta, samples, t0 + 120_000)!;
    expect(entry).not.toBeNull();
    expect(entry.contactLossCount).toBe(1);
    expect(entry.contactLossSec).toBe(3);
    expect(entry.bleDisconnects).toBe(1);
    expect(entry.watchdogReconnects).toBe(0);
    expect(entry.midDropoutCount).toBe(1);
    expect(entry.midDropoutSec).toBe(3);
    expect(entry.batteryStartPct).toBe(90);
    expect(entry.batteryEndPct).toBe(90);
    expect(entry.firmware).toBe('3.3.1');
    expect(entry.events.map((e) => e.kind)).toEqual(['contact', 'ble']);
    expect(getPolarForeverLog()).toHaveLength(1);
    expect(serializePolarForeverJsonl()).toContain('"firmware":"3.3.1"');
    expect(livePolar.firmware).toBe('3.3.1');

    // Included cleanly in FullBackup codec
    const bak = assembleFullBackup({
      exportedMs: t0 + 130_000,
      liftBackup: { app: 'armory-lifts', v: 1, exportedMs: t0, sessions: [], routines: [], exercises: [], videos: [] },
      workoutsMeta: [meta],
      workoutSamples: { [meta.id]: samples },
      polarLog: getPolarForeverLog(),
      liftSettings: liftSettings(),
      appSettings: APP_DEFAULTS,
    });
    expect(bak.polarLog).toHaveLength(1);
  });

  it('merges forever log non-destructively (preferring live BLE over backfill) and identifies trends', () => {
    const now = Date.UTC(2026, 11, 25, 22, 0, 0);
    const day = 86_400_000;
    const backfill: PolarForeverEntry = {
      id: 'w1', date: '2026-12-20', startEpochMs: now - 5 * day, equipment: 'airbike', programId: 'n4x4',
      name: 'AirBike Z5', durationSec: 1800, activeHrSpanSec: 1800, packetsRx: 1800,
      contactLossCount: 0, contactLossSec: 0, bleDisconnects: 0, watchdogReconnects: 0,
      midDropoutCount: 0, midDropoutSec: 0, jumpsGe8: 0, maxFlatlineSec: 12,
      validHrPct: 100, avgHr: 150, maxHr: 176, batteryStartPct: null, batteryEndPct: null,
      firmware: null, events: [], source: 'intervals_backfill',
    };
    const liveUpgrade: PolarForeverEntry = {
      ...backfill, batteryStartPct: 90, batteryEndPct: 90, firmware: '3.3.1', source: 'armory_live',
    };
    mergePolarForeverLog([backfill]);
    mergePolarForeverLog([liveUpgrade]);
    expect(getPolarForeverLog()).toHaveLength(1);
    expect(getPolarForeverLog()[0].source).toBe('armory_live');
    expect(getPolarForeverLog()[0].batteryEndPct).toBe(90);

    // Healthy trend
    const okReport = analyzePolarTrends(getPolarForeverLog(), now);
    expect(okReport.verdictLevel).toBe('ok');
    expect(okReport.w7.cleanPct).toBe(100);

    // Low battery alert overrides when battery <= 25%
    recordPolarBattery(20, now);
    const lowBatt = analyzePolarTrends(getPolarForeverLog(), now);
    expect(lowBatt.verdictLevel).toBe('alert');
    expect(lowBatt.verdict).toContain('20%');
  });
});
