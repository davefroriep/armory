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
import { TreadmillDeckSession } from '../src/ble/treadmillSession';
import { updateSettings } from '../src/store/settings';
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

  it('supports incline-only /api/target URLs, parses v1.3.1-log nested responses, and handles HTTP 409 belt_stopped', async () => {
    expect(buildTreadTargetUrl('http://192.168.1.10', null, 5.5)).toBe(
      'http://192.168.1.10/api/target?incline=5.5',
    );

    const calls: string[] = [];
    const http = vi.fn<TreadHttpFn>(async (url) => {
      calls.push(url);
      if (url.includes('/api/status')) {
        return {
          ok: true,
          status: 200,
          body: JSON.stringify({ fw_rev: '1.3.1-log', rssi: -52, target: { state: 'idle', mph: 0, incline: 0 } }),
        };
      }
      if (url.includes('mph=3.2')) {
        return {
          ok: false,
          status: 409,
          body: JSON.stringify({ ok: false, state: 'belt_stopped', error: 'belt_stopped' }),
        };
      }
      return {
        ok: true,
        status: 200,
        body: JSON.stringify({ ok: true, target: { state: 'chasing', mph: 0, incline: 5.5 } }),
      };
    });

    const ctrl = createTreadmillController({ httpFn: http, debounceMs: 10 });
    await ctrl.probe();
    expect(await ctrl.setTarget(3.2, 5.0, { immediate: true })).toBe(false);
    expect(ctrl.status.targetState).toBe('belt_stopped');

    expect(await ctrl.setTarget(null, null, { immediate: true })).toBe(false);
    expect(await ctrl.setTarget(null, 5.5, { immediate: true })).toBe(true);
    expect(ctrl.status.targetState).toBe('chasing');
    expect(calls[calls.length - 1]).toBe('http://192.168.1.10/api/target?incline=5.5');
    ctrl.dispose();
  });

  it('TreadmillDeckSession queues belt-stopped targets and auto-retries after belt moves >= 2s (including incline-only safety gate)', async () => {
    updateSettings({ autoTreadEnabled: true, treadUpperUrl: 'http://192.168.1.10' });
    let beltStopped = true;
    const targetUrls: string[] = [];
    const http = vi.fn<TreadHttpFn>(async (url) => {
      if (url.includes('/api/status')) {
        return { ok: true, status: 200, body: JSON.stringify({ fw_rev: '1.3.1-log', target: { state: 'idle' } }) };
      }
      if (url.includes('/api/target?clear=1')) {
        return { ok: true, status: 200, body: JSON.stringify({ ok: true, state: 'idle' }) };
      }
      targetUrls.push(url);
      if (beltStopped) {
        return { ok: false, status: 409, body: JSON.stringify({ ok: false, state: 'belt_stopped' }) };
      }
      return { ok: true, status: 200, body: JSON.stringify({ ok: true, state: 'chasing' }) };
    });

    const sess = new TreadmillDeckSession({ isEligible: () => true, httpFn: http, debounceMs: 10 });
    sess.attach();
    await sess.probe(true);

    // Case 1: Start in Armory Fit before pressing Start on T101 -> HTTP 409 queues pendingTarget
    const ok1 = await sess.applyTarget(3.2, 5.0, { immediate: true, running: true });
    expect(ok1).toBe(false);
    expect(sess.hasPendingTarget()).toBe(true);
    expect(targetUrls).toHaveLength(1);

    // Belt still stopped -> no retry
    expect(sess.tickBeltStart(false, true, 1000)).toBe(false);

    // Belt starts moving -> needs 2.0s continuous moving before auto-retry
    beltStopped = false;
    const applied: { mph: number | null; incline: number | null }[] = [];
    expect(sess.tickBeltStart(true, true, 2000, (t) => applied.push(t))).toBe(false);
    expect(sess.tickBeltStart(true, true, 3500, (t) => applied.push(t))).toBe(false);
    expect(sess.tickBeltStart(true, true, 4100, (t) => applied.push(t))).toBe(true);
    await vi.waitFor(() => expect(applied).toEqual([{ mph: 3.2, incline: 5.0 }]));
    expect(sess.hasPendingTarget()).toBe(false);
    expect(targetUrls).toHaveLength(2);
    expect(targetUrls[1]).toBe('http://192.168.1.10/api/target?mph=3.2&incline=5.0');

    // Case 2: Incline-only target with beltMoving=false NEVER sends HTTP until belt moves >= 2s
    const ok2 = await sess.applyTarget(null, 6.0, { immediate: true, running: true, beltMoving: false });
    expect(ok2).toBe(false);
    expect(sess.hasPendingTarget()).toBe(true);
    expect(targetUrls).toHaveLength(2); // blocked locally!
    expect(sess.tickBeltStart(true, true, 5000)).toBe(false);
    expect(sess.tickBeltStart(true, true, 7100)).toBe(true);
    await vi.waitFor(() => {
      expect(targetUrls).toHaveLength(3);
      expect(sess.hasPendingTarget()).toBe(false);
    });
    expect(targetUrls[2]).toBe('http://192.168.1.10/api/target?incline=6.0');
    sess.dispose();
  });

  it('keeps console speed untouched (incline-only /api/target, zero mph=) across HR Auto override-resume and nudges', async () => {
    updateSettings({ autoTreadEnabled: true, treadUpperUrl: 'http://192.168.1.10' });

    // Faithful Upper Master target_ctrl.h delta-state model
    let armedMph = false;
    let armedInc = false;
    let trackedMph = 0.5;
    let trackedInc = 0.0;
    let deckMph = 3.2;
    let deckInc = 5.0;
    const targetLog: { url: string; hasMph: boolean; hasInc: boolean; spdClicks: number; incClicks: number }[] = [];

    const http = vi.fn<TreadHttpFn>(async (rawUrl) => {
      const u = new URL(rawUrl);
      if (u.pathname === '/api/status') {
        return { ok: true, status: 200, body: JSON.stringify({ fw_rev: '1.3.1-log', target: { state: 'idle' } }) };
      }
      if (u.searchParams.get('clear') === '1') {
        armedMph = false;
        armedInc = false;
        return { ok: true, status: 200, body: JSON.stringify({ ok: true, state: 'idle', target: { state: 'idle', mph: null, incline: null } }) };
      }
      const mphParam = u.searchParams.get('mph');
      const incParam = u.searchParams.get('incline');
      const wantMph = mphParam != null && mphParam.length > 0;
      const wantInc = incParam != null && incParam.length > 0;
      let spdClicks = 0;
      let incClicks = 0;
      if (wantMph) {
        const refMph = armedMph ? trackedMph : Math.round(deckMph * 10) / 10;
        const nextMph = Number(mphParam);
        spdClicks = Math.round((nextMph - refMph) / 0.1);
        trackedMph = Math.round((refMph + spdClicks * 0.1) * 10) / 10;
        deckMph = trackedMph;
        armedMph = true;
      }
      if (wantInc) {
        const refInc = armedInc ? trackedInc : Math.round(deckInc * 2) / 2;
        const nextInc = Number(incParam);
        incClicks = Math.round((nextInc - refInc) / 0.5);
        trackedInc = Math.round((refInc + incClicks * 0.5) * 2) / 2;
        deckInc = trackedInc;
        armedInc = true;
      }
      targetLog.push({ url: rawUrl, hasMph: wantMph, hasInc: wantInc, spdClicks, incClicks });
      return {
        ok: true,
        status: 200,
        body: JSON.stringify({
          ok: true,
          state: spdClicks !== 0 || incClicks !== 0 ? 'sending' : 'armed',
          target: { state: 'armed', mph: armedMph ? trackedMph : null, incline: armedInc ? trackedInc : null },
        }),
      };
    });

    const sess = new TreadmillDeckSession({ isEligible: () => true, httpFn: http, debounceMs: 10 });
    sess.attach();
    await sess.probe(true);

    // 1. Initial workout start arms speed + incline
    expect(await sess.applyTarget(3.2, 5.0, { immediate: true, force: true, running: true, beltMoving: true })).toBe(true);
    expect(targetLog[0]).toMatchObject({ url: 'http://192.168.1.10/api/target?mph=3.2&incline=5.0', hasMph: true, hasInc: true });

    // 2. User taps physical console speed -> 3.6 mph AND console incline -> 7.5%, triggering console_override clear=1
    deckMph = 3.6;
    deckInc = 7.5;
    expect(await sess.releaseOnPauseOrFinish()).toBe(true);
    expect(armedMph).toBe(false);
    expect(armedInc).toBe(false);

    // 3. Resume HR Auto (incline-only): re-arms incline at 7.5% without sending mph= or yanking 3.6 mph speed
    sess.resetDedupe();
    expect(await sess.applyTarget(null, 7.5, { immediate: true, force: true, running: true, beltMoving: true })).toBe(true);
    expect(targetLog[1]).toEqual({
      url: 'http://192.168.1.10/api/target?incline=7.5',
      hasMph: false,
      hasInc: true,
      spdClicks: 0,
      incClicks: 0,
    });
    expect(deckMph).toBe(3.6);
    expect(armedMph).toBe(false);
    expect(armedInc).toBe(true);

    // 4. Subsequent HR Auto nudge (+0.5% -> 8.0%): pure incline delta, zero mph=, speed remains 3.6 mph
    expect(await sess.applyTarget(null, 8.0, {
      immediate: true,
      force: true,
      running: true,
      beltMoving: true,
      retryOnBeltStart: false,
    })).toBe(true);
    expect(targetLog[2]).toEqual({
      url: 'http://192.168.1.10/api/target?incline=8.0',
      hasMph: false,
      hasInc: true,
      spdClicks: 0,
      incClicks: 1,
    });
    expect(deckMph).toBe(3.6);
    expect(armedMph).toBe(false);

    // 5. Boundary: 0.0% incline-only target still emits ?incline=0.0 with no mph=
    expect(await sess.applyTarget(null, 0.0, {
      immediate: true,
      force: true,
      running: true,
      beltMoving: true,
      retryOnBeltStart: false,
    })).toBe(true);
    expect(targetLog[3].url).toBe('http://192.168.1.10/api/target?incline=0.0');
    expect(targetLog[3].hasMph).toBe(false);
    expect(deckMph).toBe(3.6);

    // 6. Safety: incline-only nudge when beltMoving=false + retryOnBeltStart=false rejects locally with zero HTTP & zero pendingTarget
    expect(await sess.applyTarget(null, 0.5, {
      immediate: true,
      force: true,
      running: true,
      beltMoving: false,
      retryOnBeltStart: false,
    })).toBe(false);
    expect(targetLog).toHaveLength(4);
    expect(sess.hasPendingTarget()).toBe(false);

    // 7. Safety: incline-only Resume HR Auto when beltMoving=false queues incline-only and retries cleanly after belt moves 2s
    expect(await sess.applyTarget(null, 6.5, {
      immediate: true,
      force: true,
      running: true,
      beltMoving: false,
    })).toBe(false);
    expect(targetLog).toHaveLength(4);
    expect(sess.hasPendingTarget()).toBe(true);
    expect(sess.tickBeltStart(true, true, 1000)).toBe(false);
    expect(sess.tickBeltStart(true, true, 3100)).toBe(true);
    await vi.waitFor(() => expect(targetLog).toHaveLength(5));
    expect(targetLog[4].url).toBe('http://192.168.1.10/api/target?incline=6.5');
    expect(targetLog[4].hasMph).toBe(false);
    expect(deckMph).toBe(3.6);

    sess.dispose();
  });

  it('preserves queued belt-start mph across mid-wait incline-only edits, coalesces rapid incline taps, and honors explicit target.mph=null', async () => {
    vi.useFakeTimers();
    try {
      updateSettings({ autoTreadEnabled: true, treadUpperUrl: 'http://192.168.1.10' });
      let beltStopped = true;
      const urls: string[] = [];
      const http = vi.fn<TreadHttpFn>(async (rawUrl) => {
        const u = new URL(rawUrl);
        if (u.pathname === '/api/status') {
          return { ok: true, status: 200, body: JSON.stringify({ fw_rev: '1.3.1-log', target: { state: 'idle', mph: null, incline: null } }) };
        }
        if (u.searchParams.get('clear') === '1') {
          return { ok: true, status: 200, body: JSON.stringify({ ok: true, state: 'idle', target: { state: 'idle', mph: null, incline: null } }) };
        }
        urls.push(rawUrl);
        if (beltStopped && u.searchParams.has('mph')) {
          return { ok: false, status: 409, body: JSON.stringify({ ok: false, state: 'belt_stopped' }) };
        }
        const mphVal = u.searchParams.has('mph') ? Number(u.searchParams.get('mph')) : null;
        const incVal = u.searchParams.has('incline') ? Number(u.searchParams.get('incline')) : null;
        return {
          ok: true,
          status: 200,
          body: JSON.stringify({ ok: true, state: 'armed', target: { state: 'armed', mph: mphVal, incline: incVal } }),
        };
      });

      const sess = new TreadmillDeckSession({ isEligible: () => true, httpFn: http, debounceMs: 250 });
      sess.attach();
      await sess.probe(true);

      // 1. Workout starts while belt is stopped -> queues { mph: 3.2, incline: 6.0 }
      expect(await sess.applyTarget(3.2, 6.0, { immediate: true, force: true, running: true, beltMoving: false })).toBe(false);
      expect(sess.hasPendingTarget()).toBe(true);
      expect(urls).toEqual(['http://192.168.1.10/api/target?mph=3.2&incline=6.0']);

      // 2. User lowers MAX GRADE while belt is still stopped -> must preserve mph: 3.2!
      expect(await sess.applyTarget(null, 5.5, { immediate: false, force: true, running: true, beltMoving: false })).toBe(false);
      expect(sess.hasPendingTarget()).toBe(true);
      expect(urls).toHaveLength(1);

      // 3. Belt starts moving (t=1000ms); inside the 2s belt-start window (t=1500ms), another incline-only edit succeeds
      //    and MUST NOT wipe out the queued mph: 3.2 startup target!
      beltStopped = false;
      expect(sess.tickBeltStart(true, true, 1000)).toBe(false);
      expect(await sess.applyTarget(null, 5.0, { immediate: true, force: true, running: true, beltMoving: true })).toBe(true);
      expect(urls[1]).toBe('http://192.168.1.10/api/target?incline=5.0');
      expect(sess.hasPendingTarget()).toBe(true);
      expect(sess.status?.targetMph).toBeNull();
      expect(sess.status?.targetIncline).toBe(5.0);

      // 4. At t=3100ms (>= 2s moving), tickBeltStart fires with BOTH preserved mph=3.2 and latest incline=5.0
      const applied: { mph: number | null; incline: number | null }[] = [];
      expect(sess.tickBeltStart(true, true, 3100, (t) => applied.push(t))).toBe(true);
      await vi.waitFor(() => expect(applied).toEqual([{ mph: 3.2, incline: 5.0 }]));
      expect(urls[2]).toBe('http://192.168.1.10/api/target?mph=3.2&incline=5.0');
      expect(sess.hasPendingTarget()).toBe(false);
      expect(sess.status?.targetMph).toBe(3.2);

      // 5. Rapid debounced incline-only taps (4 taps in 120ms) coalesce into ONE single POST (zero opto_.stopAll truncation)
      void sess.applyTarget(null, 7.5, { immediate: false, force: true, running: true, beltMoving: true });
      await vi.advanceTimersByTimeAsync(40);
      void sess.applyTarget(null, 7.0, { immediate: false, force: true, running: true, beltMoving: true });
      await vi.advanceTimersByTimeAsync(40);
      void sess.applyTarget(null, 6.5, { immediate: false, force: true, running: true, beltMoving: true });
      await vi.advanceTimersByTimeAsync(40);
      const lastP = sess.applyTarget(null, 6.0, { immediate: false, force: true, running: true, beltMoving: true });
      await vi.advanceTimersByTimeAsync(260);
      expect(await lastP).toBe(true);
      expect(urls).toHaveLength(4);
      expect(urls[3]).toBe('http://192.168.1.10/api/target?incline=6.0');
      // Explicit target.mph: null in Upper Master JSON clears stale targetMph (3.2 -> null)
      expect(sess.status?.targetMph).toBeNull();
      expect(sess.status?.targetIncline).toBe(6.0);

      sess.dispose();
    } finally {
      vi.useRealTimers();
    }
  });
});
