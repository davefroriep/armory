import { describe, expect, it, vi } from 'vitest';
import {
  DEFAULT_TREAD_UPPER_URL,
  buildTreadClearUrl,
  buildTreadTargetUrl,
  clampTreadTargetIncline,
  clampTreadTargetMph,
  createTreadmillController,
  shouldPreRampTreadmill,
  type TreadHttpFn,
} from '../src/ble/treadmillControl';
import { buildNativeCardioSchedule } from '../src/domain/cardioSchedule';
import { programById } from '../src/domain/programs';

describe('Treadmill Upper Master Auto-Tread controller', () => {
  it('clamps and builds target and clear URLs cleanly', () => {
    expect(clampTreadTargetMph(0.1)).toBe(0.5);
    expect(clampTreadTargetMph(12.4)).toBe(9.5);
    expect(clampTreadTargetMph(5.46)).toBe(5.5);
    expect(clampTreadTargetIncline(-2)).toBe(0);
    expect(clampTreadTargetIncline(14)).toBe(10);
    expect(clampTreadTargetIncline(1.26)).toBe(1.5);

    expect(buildTreadTargetUrl('http://192.168.1.10/', 5.5, 1.0)).toBe(
      'http://192.168.1.10/api/target?mph=5.5&incline=1.0',
    );
    expect(buildTreadTargetUrl('', 3.3, null)).toBe(
      `${DEFAULT_TREAD_UPPER_URL}/api/target?mph=3.3`,
    );
    expect(buildTreadClearUrl('http://192.168.1.10/')).toBe(
      'http://192.168.1.10/api/target?clear=1',
    );
  });

  it('probes online/offline status and parses target state', async () => {
    const http = vi.fn<TreadHttpFn>(async () => ({
      ok: true,
      status: 200,
      body: JSON.stringify({
        fw_rev: '1.1',
        rssi: -49,
        target: { state: 'locked', mph: 5.5, incline: 1.0 },
      }),
    }));
    const ctrl = createTreadmillController({ httpFn: http, debounceMs: 50 });
    const st = await ctrl.probe();
    expect(st.online).toBe(true);
    expect(st.fwRev).toBe('1.1');
    expect(st.rssi).toBe(-49);
    expect(st.targetState).toBe('locked');
    expect(st.targetMph).toBe(5.5);
    expect(st.targetIncline).toBe(1.0);

    http.mockResolvedValueOnce({ ok: false, status: 0, body: '' });
    const stOff = await ctrl.probe();
    expect(stOff.online).toBe(false);
    ctrl.dispose();
  });

  it('debounces rapid speed taps and guarantees releaseTarget cancels pending targets (Pause safety)', async () => {
    vi.useFakeTimers();
    try {
      const calls: { url: string; method: string }[] = [];
      const http: TreadHttpFn = async (url, method) => {
        calls.push({ url, method });
        return { ok: true, status: 200, body: JSON.stringify({ ok: true, state: 'chasing' }) };
      };
      const ctrl = createTreadmillController({ httpFn: http, debounceMs: 250 });

      // Rapid +0.1 taps should coalesce into one outbound POST
      void ctrl.setTarget(5.1, 1.0);
      void ctrl.setTarget(5.2, 1.0);
      const p3 = ctrl.setTarget(5.3, 1.0);
      await vi.advanceTimersByTimeAsync(260);
      expect(await p3).toBe(true);
      expect(calls).toHaveLength(1);
      expect(calls[0].url).toBe('http://192.168.1.10/api/target?mph=5.3&incline=1.0');

      // Duplicate identical target is skipped without force
      expect(await ctrl.setTarget(5.3, 1.0, { immediate: true })).toBe(true);
      expect(calls).toHaveLength(1);

      // Pause while a debounced target is queued must cancel the target and send clear=1 ONLY
      void ctrl.setTarget(5.5, 1.0);
      await ctrl.releaseTarget();
      await vi.advanceTimersByTimeAsync(400);
      expect(calls).toHaveLength(2);
      expect(calls[1].url).toBe('http://192.168.1.10/api/target?clear=1');

      // After release, re-sending 5.3 on Resume must NOT be deduplicated
      expect(await ctrl.setTarget(5.3, 1.0, { immediate: true })).toBe(true);
      expect(calls).toHaveLength(3);
      expect(calls[2].url).toBe('http://192.168.1.10/api/target?mph=5.3&incline=1.0');
      ctrl.dispose();
    } finally {
      vi.useRealTimers();
    }
  });

  it('encodes treadTargetUrl and per-segment incline into NativeCardioSchedule', () => {
    const tr = programById('tread-galloway-30-90')!;
    const sched = buildNativeCardioSchedule({
      title: tr.name,
      program: tr,
      segments: tr.segments,
      elapsedSec: 0,
      equipment: 'treadmill',
      spinDeviceId: null,
      treadTargetUrl: 'http://192.168.1.10/',
      sound: true,
      volume: 0.8,
    });
    expect(sched).not.toBeNull();
    expect(sched!.treadTargetUrl).toBe('http://192.168.1.10');
    expect(sched!.segments[1].mph).toBe(5.0);
    expect(sched!.segments[1].incline).toBe(tr.segments[1].incline ?? -1);
  });

  it('pre-ramps 5s early ONLY on upward speed transitions, never downward or short blocks', () => {
    // WALK 3.3 -> JOG 5.5 at 5.0s remaining -> YES
    expect(shouldPreRampTreadmill({
      curMph: 3.3, nextMph: 5.5, curDurationSec: 60, remainingSec: 4.9,
    })).toBe(true);
    // Earlier than 5s remaining -> NO
    expect(shouldPreRampTreadmill({
      curMph: 3.3, nextMph: 5.5, curDurationSec: 60, remainingSec: 5.2,
    })).toBe(false);
    // JOG 5.5 -> WALK 3.3 (downward) -> NEVER pre-ramp early
    expect(shouldPreRampTreadmill({
      curMph: 5.5, nextMph: 3.3, curDurationSec: 180, remainingSec: 3.0,
    })).toBe(false);
    // Same speed (incline-only) -> NO
    expect(shouldPreRampTreadmill({
      curMph: 5.5, nextMph: 5.5, curDurationSec: 180, remainingSec: 3.0,
    })).toBe(false);
    // Waiting on HR gate or ultra-short block -> NO
    expect(shouldPreRampTreadmill({
      curMph: 3.3, nextMph: 5.5, curDurationSec: 60, remainingSec: 3.0, waitingOnHr: true,
    })).toBe(false);
    expect(shouldPreRampTreadmill({
      curMph: 3.3, nextMph: 5.5, curDurationSec: 6, remainingSec: 3.0,
    })).toBe(false);
  });
});
