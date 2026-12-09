import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const transportMocks = vi.hoisted(() => {
  const subs = new Map<string, (dv: DataView) => void>();
  return {
    subs,
    transport: {
      kind: 'native' as const,
      supported: vi.fn(() => true),
      pick: vi.fn(async () => 'polar-mac'),
      known: vi.fn(async (_spec: unknown, storedId: string | null) => storedId),
      connect: vi.fn(async () => {}),
      disconnect: vi.fn(async () => {}),
      subscribe: vi.fn(async (_id: string, _svc: string, char: string, cb: (dv: DataView) => void) => {
        subs.set(char, cb);
      }),
      write: vi.fn(async () => {}),
      name: vi.fn(() => 'Polar H10'),
      forgetAll: vi.fn(async () => {}),
    },
  };
});

vi.mock('../src/ble/transport', () => ({ transport: transportMocks.transport }));

import { hrLink } from '../src/ble/devices';
import { chipView, ensureSensors, isRunSourceActive, releaseBike } from '../src/ble/sources';
import {
  live, mergeNativeBikeFreshness, pushHr, pushTreadmill, resetTreadmillOdometer, treadmillBleFresh,
} from '../src/ble/telemetry';
import { createTreadmillLanFailover } from '../src/ble/treadmillLan';
import { updateSettings } from '../src/store/settings';

describe('BLE resilience watchdogs & treadmill LAN failover', () => {
  const storage = new Map<string, string>();

  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(1_800_000_000_000);
    storage.clear();
    storage.set('armory.ble.polar', 'AA:BB:CC:DD:EE:FF');
    vi.stubGlobal('localStorage', {
      getItem: (k: string) => storage.get(k) ?? null,
      setItem: (k: string, v: string) => { storage.set(k, v); },
      removeItem: (k: string) => { storage.delete(k); },
    });
    transportMocks.subs.clear();
    transportMocks.transport.connect.mockClear();
    transportMocks.transport.disconnect.mockClear();
    transportMocks.transport.subscribe.mockClear();
    live.hr = 0;
    live.hrAt = 0;
    live.bikeAt = 0;
    live.bleBikeAt = 0;
    resetTreadmillOdometer();
  });

  afterEach(async () => {
    hrLink.release();
    await vi.advanceTimersByTimeAsync(2500);
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('PolarLink stays connected while beats arrive and reconnects after 10s silence', async () => {
    await hrLink.ensure();
    await vi.advanceTimersByTimeAsync(50);
    expect(hrLink.connected).toBe(true);
    expect(transportMocks.transport.connect).toHaveBeenCalledTimes(1);

    // Keep beats flowing for 12s -> stays healthy, no disconnect
    for (let s = 1; s <= 12; s++) {
      await vi.advanceTimersByTimeAsync(1000);
      pushHr(120 + s, Date.now());
    }
    expect(hrLink.connected).toBe(true);
    expect(transportMocks.transport.disconnect).not.toHaveBeenCalled();

    // Go silent for 12s -> watchdog triggers disconnect + reconnect
    await vi.advanceTimersByTimeAsync(12_000);
    expect(transportMocks.transport.disconnect).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(600);
    expect(transportMocks.transport.connect).toHaveBeenCalledTimes(2);
    expect(hrLink.connected).toBe(true);
  });

  it('BleLink.kick() recovers a stalled connected link and is a no-op when healthy', async () => {
    await hrLink.ensure();
    await vi.advanceTimersByTimeAsync(50);
    expect(hrLink.connected).toBe(true);

    // Fresh beat -> kick() is a no-op
    pushHr(132, Date.now());
    hrLink.kick();
    await vi.advanceTimersByTimeAsync(50);
    expect(transportMocks.transport.disconnect).not.toHaveBeenCalled();

    // Advance past 10s silence without waiting for next watchdog tick, then kick()
    vi.setSystemTime(Date.now() + 10_500);
    hrLink.kick();
    expect(hrLink.state).toBe('lost');
    await vi.advanceTimersByTimeAsync(600);
    expect(transportMocks.transport.disconnect).toHaveBeenCalledTimes(1);
    expect(transportMocks.transport.connect).toHaveBeenCalledTimes(2);
  });

  it('treadmillLan failover stays silent when BLE is fresh, takes over when stale, and yields back to BLE', async () => {
    const fetchMock = vi.fn(async () => ({
      ok: true,
      json: async () => ({ speed_kmh: 8.05, incline_pct: 1.5, cadence_spm: 162 }),
    })) as unknown as typeof fetch;

    const lan = createTreadmillLanFailover({
      url: 'http://192.168.1.9/api/telemetry',
      staleMs: 4000,
      pollMs: 1000,
      fetchFn: fetchMock,
    });

    // Fresh BLE frame -> zero HTTP fetches
    pushTreadmill({ spdKmh: 5.0, inclinePct: 1.0, cadenceSpm: 120 }, Date.now(), 'ble');
    lan.start();
    expect(lan.isActive()).toBe(true);
    await vi.advanceTimersByTimeAsync(3000);
    expect(fetchMock).not.toHaveBeenCalled();
    expect(treadmillBleFresh(Date.now())).toBe(true);

    // Advance past 4s BLE silence -> LAN failover polls and updates live.bikeAt WITHOUT touching live.bleBikeAt
    await vi.advanceTimersByTimeAsync(2500);
    expect(fetchMock).toHaveBeenCalled();
    const callCountAfterFailover = (fetchMock as unknown as ReturnType<typeof vi.fn>).mock.calls.length;
    expect(live.spd).toBeCloseTo(8.05, 2);
    expect(live.incline).toBeCloseTo(1.5, 1);
    expect(live.cad).toBe(162);
    expect(treadmillBleFresh(Date.now())).toBe(false);
    expect(Date.now() - live.bikeAt).toBeLessThan(1500);

    // BLE recovers -> LAN failover immediately stops fetching
    pushTreadmill({ spdKmh: 8.2, inclinePct: 1.0, cadenceSpm: 165 }, Date.now(), 'ble');
    expect(treadmillBleFresh(Date.now())).toBe(true);
    await vi.advanceTimersByTimeAsync(2500);
    expect((fetchMock as unknown as ReturnType<typeof vi.fn>).mock.calls.length).toBe(callCountAfterFailover);

    lan.stop();
    expect(lan.isActive()).toBe(false);
  });

  it('watchdog suppresses false disconnect while backgrounded or inside 12s resume grace window, while kick(true) forces reconnect', async () => {
    vi.stubGlobal('document', { hidden: true });
    await hrLink.ensure();
    await vi.advanceTimersByTimeAsync(50);
    expect(hrLink.connected).toBe(true);

    // Silence for 15s while document.hidden === true -> must NOT drop link
    await vi.advanceTimersByTimeAsync(15_000);
    expect(hrLink.connected).toBe(true);
    expect(transportMocks.transport.disconnect).not.toHaveBeenCalled();

    // Foreground with 12s grace window -> must NOT drop during first 10s
    vi.stubGlobal('document', { hidden: false });
    hrLink.noteForegroundResume(12_000);
    hrLink.kick();
    await vi.advanceTimersByTimeAsync(5_000);
    expect(hrLink.connected).toBe(true);
    expect(transportMocks.transport.disconnect).not.toHaveBeenCalled();

    // Manual chip tap kick(true) still forces immediate reconnect when silent
    hrLink.kick(true);
    expect(hrLink.state).toBe('lost');
    await vi.advanceTimersByTimeAsync(600);
    expect(transportMocks.transport.disconnect).toHaveBeenCalledTimes(1);
    expect(transportMocks.transport.connect).toHaveBeenCalledTimes(2);
  });

  it('mergeNativeBikeFreshness restores machine freshness timestamps from native ring buffer', () => {
    const now = Date.now();
    live.bikeAt = now - 30_000;
    live.bleBikeAt = now - 30_000;
    mergeNativeBikeFreshness([{ secMs: now - 500, dev: 'spin' }]);
    expect(live.bikeAt).toBe(now - 500);
    expect(live.bleBikeAt).toBe(now - 500);
  });

  it('isolates Indoor Ruck treadmillLink/chipView from Run runSource mode', () => {
    updateSettings({ runSource: 'gps' });
    ensureSensors({ bike: 'treadmill', useRunSource: true });
    expect(isRunSourceActive()).toBe(true);
    expect(chipView('bike')).toEqual({ cls: 'on', text: 'GPS' });

    updateSettings({ runSource: 'manual' });
    expect(chipView('bike')).toEqual({ cls: 'on', text: 'MANUAL' });

    // Switching to Indoor Ruck (useRunSource omitted/false) ignores runSource and uses SmartTread Pod
    ensureSensors({ bike: 'treadmill' });
    expect(isRunSourceActive()).toBe(false);
    expect(chipView('bike').text).not.toBe('MANUAL');
    expect(chipView('bike').text).not.toBe('GPS');

    releaseBike();
    updateSettings({ runSource: 'smart' });
  });
});
