import { describe, expect, it } from 'vitest';
import {
  DEFAULT_HR_INCLINE_CONFIG,
  DEFAULT_HR_INCLINE_PREFS,
  HrInclineController,
  clampHrBand,
  clampHrInclinePct,
  defaultHrInclineEnabledForProgram,
  formatHrAutoSummaryNote,
  isHrInclineEligibleProgram,
  sanitizeHrInclinePrefs,
  type HrInclineAction,
} from '../src/domain/hrIncline';
import { PROGRAMS, programById } from '../src/domain/programs';
import { PHASE2_TOUGH_RUCK_PLAN } from '../src/domain/plan';
import { DEFAULT_RUCK_TARGET, parsePlannedRuckSlot } from '../src/domain/ruckTarget';

const T0 = 1_800_000_000_000;

interface SimOpts {
  hrBpm: number | ((sec: number) => number);
  liveMph?: number | ((sec: number) => number);
  liveInclinePct?: number | ((sec: number, commanded: number) => number);
  hrFresh?: boolean | ((sec: number) => boolean);
  bikeFresh?: boolean | ((sec: number) => boolean);
  autoTreadOnline?: boolean | ((sec: number) => boolean);
  phaseEligible?: boolean | ((sec: number) => boolean);
  autoConfirmNudges?: boolean;
  startSec?: number;
  durationSec: number;
}

function runSim(ctrl: HrInclineController, opts: SimOpts): {
  actions: { sec: number; action: HrInclineAction }[];
  endSec: number;
} {
  const actions: { sec: number; action: HrInclineAction }[] = [];
  const startSec = opts.startSec ?? 0;
  const endSec = startSec + opts.durationSec;
  for (let sec = startSec; sec < endSec; sec++) {
    const nowMs = T0 + sec * 1000;
    const hr = typeof opts.hrBpm === 'function' ? opts.hrBpm(sec) : opts.hrBpm;
    const mph = typeof opts.liveMph === 'function' ? opts.liveMph(sec) : (opts.liveMph ?? 3.2);
    const inc = typeof opts.liveInclinePct === 'function'
      ? opts.liveInclinePct(sec, ctrl.commandedIncline)
      : (opts.liveInclinePct ?? ctrl.commandedIncline);
    const hFresh = typeof opts.hrFresh === 'function' ? opts.hrFresh(sec) : (opts.hrFresh ?? true);
    const bFresh = typeof opts.bikeFresh === 'function' ? opts.bikeFresh(sec) : (opts.bikeFresh ?? true);
    const autoOn = typeof opts.autoTreadOnline === 'function' ? opts.autoTreadOnline(sec) : (opts.autoTreadOnline ?? true);
    const phaseOk = typeof opts.phaseEligible === 'function' ? opts.phaseEligible(sec) : (opts.phaseEligible ?? true);

    const res = ctrl.tick({
      nowMs,
      running: true,
      phaseEligible: phaseOk,
      autoTreadOnline: autoOn,
      bikeFresh: bFresh,
      liveMph: mph,
      liveInclinePct: inc,
      hrBpm: hr,
      hrFresh: hFresh,
    });
    if (res.action.type !== 'none') {
      actions.push({ sec, action: res.action });
      if (res.action.type === 'nudge' && opts.autoConfirmNudges !== false) {
        ctrl.confirmNudgeApplied(res.action.nextInclinePct, nowMs + 100);
      }
    }
  }
  return { actions, endSec };
}

describe('HR Auto-Incline sanitization & program eligibility', () => {
  it('clamps HR bands (enforcing >= 6 bpm minimum width) and 0.5% T101 incline steps', () => {
    expect(clampHrBand(120, 135)).toEqual({ minBpm: 120, maxBpm: 135 });
    expect(clampHrBand(132, 135, 'min')).toEqual({ minBpm: 132, maxBpm: 138 });
    expect(clampHrBand(120, 122, 'max')).toEqual({ minBpm: 116, maxBpm: 122 });
    expect(clampHrBand(60, 210)).toEqual({ minBpm: 85, maxBpm: 190 });
    expect(clampHrInclinePct(-1)).toBe(0);
    expect(clampHrInclinePct(12.4)).toBe(10);
    expect(clampHrInclinePct(5.3)).toBe(5.5);

    expect(sanitizeHrInclinePrefs(null)).toEqual(DEFAULT_HR_INCLINE_PREFS);
    expect(sanitizeHrInclinePrefs({ minBpm: 126, maxBpm: 140, minInclinePct: 2.3, maxInclinePct: 8.7 })).toEqual({
      minBpm: 126,
      maxBpm: 140,
      minInclinePct: 2.5,
      maxInclinePct: 8.5,
    });
  });

  it('strictly restricts HR Auto-Incline to steady/freestyle treadmill programs (zero interference on Galloway, Disney 10K, Z5, AirBike, Spin)', () => {
    expect(isHrInclineEligibleProgram(programById('tread-incline-z2')!)).toBe(true);
    expect(isHrInclineEligibleProgram(programById('tread-ruck-climb')!)).toBe(true);
    expect(isHrInclineEligibleProgram(programById('tread-free')!)).toBe(true);

    expect(defaultHrInclineEnabledForProgram(programById('tread-incline-z2')!)).toBe(true);
    expect(defaultHrInclineEnabledForProgram(programById('tread-ruck-climb')!)).toBe(true);
    expect(defaultHrInclineEnabledForProgram(programById('tread-free')!)).toBe(false);

    for (const p of PROGRAMS) {
      if (p.equipment !== 'treadmill' || p.zone === 'Z5' || /galloway|10k|n4x4/i.test(p.id)) {
        expect(isHrInclineEligibleProgram(p), `unexpected eligibility for ${p.id}`).toBe(false);
      }
    }
  });
});

describe('HrInclineController closed-loop damping & safety', () => {
  it('holds UP nudges during 3:30 warm-up, then nudges +0.5% after dwell once HR stays below floor', () => {
    const ctrl = new HrInclineController({ enabled: true, minBpm: 120, maxBpm: 135 }, 5.0);
    ctrl.resetSession(5.0, 5.0, T0);

    // 209s at 114 bpm: strictly warmup hold, ZERO nudges
    const w = runSim(ctrl, { hrBpm: 114, durationSec: 210 });
    expect(w.actions).toHaveLength(0);
    expect(ctrl.status.state).toBe('warmup');

    // Continue at 114 bpm: dwellLowSec needs 35s after warmup -> nudge +0.5% around sec 244–246
    const after = runSim(ctrl, { hrBpm: 114, startSec: 210, durationSec: 45 });
    expect(after.actions).toHaveLength(1);
    expect(after.actions[0].action).toMatchObject({ type: 'nudge', nextInclinePct: 5.5, deltaPct: 0.5, reason: 'low' });
    expect(after.actions[0].sec).toBeGreaterThanOrEqual(244);
    expect(after.actions[0].sec).toBeLessThanOrEqual(246);
  });

  it('uses +1.0% catch-up step ONLY when far below floor (<= minBpm - 8) with flat slope, never when already climbing', () => {
    const ctrl = new HrInclineController({ enabled: true, minBpm: 120, maxBpm: 135 }, 2.0);
    ctrl.resetSession(2.0, 2.0, T0);

    // Flat 110 bpm (10 bpm below 120) -> +1.0% catch-up after warmup + 35s dwell
    const res = runSim(ctrl, { hrBpm: 110, durationSec: 260 });
    expect(res.actions).toHaveLength(1);
    expect(res.actions[0].action).toMatchObject({ type: 'nudge', nextInclinePct: 3.0, deltaPct: 1.0, reason: 'far_low' });

    // Now test rising slope guard: HR is 110 -> climbing +4 bpm/min -> MUST hold (slope_wait), zero UP nudge
    const ctrl2 = new HrInclineController({ enabled: true, minBpm: 120, maxBpm: 135 }, 2.0);
    ctrl2.resetSession(2.0, 2.0, T0);
    const rising = runSim(ctrl2, {
      hrBpm: (sec) => (sec < 210 ? 105 : 105 + (sec - 210) * 0.09), // +5.4 bpm/min rise while still < 118
      durationSec: 270,
    });
    expect(rising.actions).toHaveLength(0);
    expect(ctrl2.status.state).toBe('monitoring');
    expect(ctrl2.status.pillText).toContain('RISING');
  });

  it('fires early safety DOWN after 60s during warm-up if start incline is already too hot', () => {
    const ctrl = new HrInclineController({ enabled: true, minBpm: 120, maxBpm: 135 }, 8.0);
    ctrl.resetSession(8.0, 8.0, T0);

    // 140 bpm (>= 135 + 3) right out of the gate: must ease down after 60s + 30s dwell (~90s), well before 210s warmup
    const res = runSim(ctrl, { hrBpm: 140, durationSec: 110 });
    expect(res.actions).toHaveLength(1);
    expect(res.actions[0].action).toMatchObject({ type: 'nudge', nextInclinePct: 7.5, deltaPct: -0.5, reason: 'high' });
    expect(res.actions[0].sec).toBeGreaterThanOrEqual(89);
    expect(res.actions[0].sec).toBeLessThanOrEqual(92);
  });

  it('rejects brief 5-second HR sensor spikes via 10%-trimmed 60s mean and continuous dwell', () => {
    const ctrl = new HrInclineController({ enabled: true, minBpm: 120, maxBpm: 135 }, 5.0);
    ctrl.resetSession(5.0, 5.0, T0);
    runSim(ctrl, { hrBpm: 128, durationSec: 220 });

    // 5-second wild Polar strap artifact spike to 195 bpm while real HR is 128
    const spiked = runSim(ctrl, {
      startSec: 220,
      durationSec: 40,
      hrBpm: (s) => (s >= 230 && s < 235 ? 195 : 128),
    });
    expect(spiked.actions).toHaveLength(0);
    expect(ctrl.status.state).toBe('in_zone');
    expect(ctrl.status.avgHr60).toBeCloseTo(128, 0);
  });

  it('enforces multi-minute asymmetric anti-hunting cooldowns (180s after DOWN before any UP reversal)', () => {
    const ctrl = new HrInclineController({ enabled: true, minBpm: 120, maxBpm: 135 }, 6.0);
    ctrl.resetSession(6.0, 6.0, T0);
    runSim(ctrl, { hrBpm: 128, durationSec: 220 });

    // Push above ceiling (138 bpm) -> triggers -0.5% DOWN
    const downRes = runSim(ctrl, { hrBpm: 138, startSec: 220, durationSec: 80 });
    expect(downRes.actions).toHaveLength(1);
    const downSec = downRes.actions[0].sec;
    expect(downRes.actions[0].action).toMatchObject({ type: 'nudge', nextInclinePct: 5.5, deltaPct: -0.5 });

    // Immediately drop HR to 114 bpm: must stay in cooldown for full 180s (plus 35s dwell) before reversing UP!
    const rev = runSim(ctrl, { hrBpm: 114, startSec: 300, durationSec: 220 });
    expect(rev.actions).toHaveLength(1);
    const upSec = rev.actions[0].sec;
    expect(rev.actions[0].action).toMatchObject({ type: 'nudge', nextInclinePct: 6.0, deltaPct: 0.5 });
    expect(upSec - downSec).toBeGreaterThanOrEqual(DEFAULT_HR_INCLINE_CONFIG.cooldownReverseUpSec + 30);
  });

  it('fires urgent -1.0% relief in 15s when HR surges >= maxBpm + 8 or >= 85% HRmax (158 bpm)', () => {
    const ctrl = new HrInclineController({ enabled: true, minBpm: 120, maxBpm: 135, athleteHrMax: 186 }, 7.0);
    ctrl.resetSession(7.0, 7.0, T0);
    runSim(ctrl, { hrBpm: 130, durationSec: 220 });

    // Surge to 150 bpm (avg60 crosses 143+ and triggers urgent -1.0%)
    const res = runSim(ctrl, { hrBpm: 155, startSec: 220, durationSec: 70 });
    expect(res.actions).toHaveLength(1);
    expect(res.actions[0].action).toMatchObject({ type: 'nudge', nextInclinePct: 6.0, deltaPct: -1.0, reason: 'urgent_high' });
  });

  it('holds safely on Polar H10 strap drop (no_hr), AUTO OFF, grade caps, and failed HTTP backoff', () => {
    const ctrl = new HrInclineController({ enabled: true, minBpm: 120, maxBpm: 135, minInclinePct: 0, maxInclinePct: 6.0 }, 6.0);
    ctrl.resetSession(6.0, 6.0, T0);
    runSim(ctrl, { hrBpm: 112, durationSec: 260 });
    // At max cap (6.0%), low HR must report at_max with zero nudges
    expect(ctrl.status.state).toBe('at_max');
    expect(ctrl.commandedIncline).toBe(6.0);

    // Strap drop -> no_hr, zero nudges
    runSim(ctrl, { hrBpm: 0, hrFresh: false, startSec: 260, durationSec: 20 });
    expect(ctrl.status.state).toBe('no_hr');

    // AUTO OFF -> auto_off, zero nudges
    runSim(ctrl, { hrBpm: 145, autoTreadOnline: false, startSec: 280, durationSec: 50 });
    expect(ctrl.status.state).toBe('auto_off');

    // Failed HTTP call -> revertNudgeFailed preserves commanded incline & applies 30s retry backoff
    const ctrlFail = new HrInclineController({ enabled: true, minBpm: 120, maxBpm: 135 }, 5.0);
    ctrlFail.resetSession(5.0, 5.0, T0);
    const first = runSim(ctrlFail, { hrBpm: 114, durationSec: 250, autoConfirmNudges: false });
    expect(first.actions).toHaveLength(1);
    ctrlFail.revertNudgeFailed(T0 + 250_000);
    expect(ctrlFail.commandedIncline).toBe(5.0);
    // Next 29s: zero retries
    const retryWait = runSim(ctrlFail, { hrBpm: 114, startSec: 250, durationSec: 29, autoConfirmNudges: false });
    expect(retryWait.actions).toHaveLength(0);
  });

  it('disarms on belt stop >= 3s, requests belt_restart_resync after 2s moving, and enforces 90s re-settle', () => {
    const ctrl = new HrInclineController({ enabled: true, minBpm: 120, maxBpm: 135 }, 5.0);
    ctrl.resetSession(5.0, 5.0, T0);
    runSim(ctrl, { hrBpm: 128, durationSec: 240 });

    // Belt stops for 15s (bathroom break)
    const stopped = runSim(ctrl, { hrBpm: 95, liveMph: 0, startSec: 240, durationSec: 15 });
    expect(stopped.actions).toHaveLength(0);
    expect(ctrl.status.state).toBe('belt_stopped');

    // Belt restarts at 3.2 mph -> after 2s moving, emits belt_restart_resync, then holds for 90s re-settle even with low HR
    const restarted = runSim(ctrl, { hrBpm: 105, liveMph: 3.2, startSec: 255, durationSec: 85 });
    expect(restarted.actions).toHaveLength(1);
    expect(restarted.actions[0].action).toEqual({ type: 'belt_restart_resync', inclinePct: 5.0 });
    expect(ctrl.status.state).toBe('settling');
  });

  it('detects physical T101 console incline override (>= 1.3% for 15s after motor settle) and resumes cleanly', () => {
    const ctrl = new HrInclineController({ enabled: true, minBpm: 120, maxBpm: 135 }, 5.0);
    ctrl.resetSession(5.0, 5.0, T0);
    // Walk 60s past the initial 40s motor-settle guard
    runSim(ctrl, { hrBpm: 128, liveInclinePct: 5.0, durationSec: 60 });

    // User presses physical T101 INC+ button up to 7.0% (+2.0% discrepancy) -> triggers console_override after 15s
    const ov = runSim(ctrl, { hrBpm: 128, liveInclinePct: 7.0, startSec: 60, durationSec: 20 });
    expect(ov.actions).toHaveLength(1);
    expect(ov.actions[0].action).toEqual({ type: 'console_override', physicalInclinePct: 7.0 });
    expect(ctrl.status.state).toBe('manual_override');

    // Even if HR drops to 110, HR Auto stays paused until explicitly resumed
    const ignored = runSim(ctrl, { hrBpm: 110, liveInclinePct: 7.0, startSec: 80, durationSec: 180 });
    expect(ignored.actions).toHaveLength(0);

    // Resume from override anchors to 7.0%
    expect(ctrl.resumeFromOverride(7.0, T0 + 260_000)).toBe(7.0);
    expect(ctrl.commandedIncline).toBe(7.0);

    // Re-enter override and confirm revertNudgeFailed preserves manual_override state (never flashes settling)
    runSim(ctrl, { hrBpm: 128, liveInclinePct: 7.0, startSec: 260, durationSec: 40 });
    const ov2 = runSim(ctrl, { hrBpm: 128, liveInclinePct: 9.0, startSec: 300, durationSec: 20 });
    expect(ov2.actions[0]?.action).toEqual({ type: 'console_override', physicalInclinePct: 9.0 });
    ctrl.revertNudgeFailed(T0 + 321_000);
    expect(ctrl.status.state).toBe('manual_override');
  });

  it('respects manual phone incline (180s hold + cap expansion) and manual speed (120s hold)', () => {
    const ctrl = new HrInclineController({ enabled: true, minBpm: 120, maxBpm: 135, maxInclinePct: 8.0 }, 5.0);
    ctrl.resetSession(5.0, 5.0, T0);
    runSim(ctrl, { hrBpm: 128, durationSec: 220 });

    // User taps phone +0.5% up to 8.5% (above 8.0% cap) -> expands max cap to 8.5% and holds 180s (220..400s)
    ctrl.notifyManualIncline(8.5, 8.5, T0 + 220_000);
    expect(ctrl.config.maxInclinePct).toBe(8.5);
    const held = runSim(ctrl, { hrBpm: 139, liveInclinePct: 8.5, startSec: 220, durationSec: 60 });
    expect(held.actions).toHaveLength(0);
    expect(ctrl.status.state).toBe('manual_hold');

    // Hard safety cap (>= 85% HRmax = 158 bpm) breaks through EVEN while still inside the 180s manual_hold (280..360 < 400)!
    const safety = runSim(ctrl, { hrBpm: 165, liveInclinePct: 8.5, startSec: 280, durationSec: 80 });
    expect(safety.actions.length).toBeGreaterThanOrEqual(1);
    expect(safety.actions[0].sec).toBeLessThan(400);
    expect(safety.actions[0].action).toMatchObject({ type: 'nudge', deltaPct: -1.0, reason: 'hard_cap' });

    // Manual speed change enforces 120s hold
    ctrl.notifyManualSpeed(T0 + 360_000);
    const spdHeld = runSim(ctrl, { hrBpm: 112, liveInclinePct: ctrl.commandedIncline, startSec: 360, durationSec: 110 });
    expect(spdHeld.actions).toHaveLength(0);
    expect(ctrl.status.state).toBe('manual_hold');
  });

  it('holds HR cleanly inside 120–135 bpm across a 2-hour cardiac-drift simulation without hunting', () => {
    // Simple realistic physiology model:
    // Steady-state HR = 96 + 4.8 * incline + cardiacDrift(t) (drifting +14 bpm over 2 hours)
    // First-order cardiac lag tau = 45s
    const ctrl = new HrInclineController({ enabled: true, minBpm: 120, maxBpm: 135, minInclinePct: 0, maxInclinePct: 10 }, 4.0);
    ctrl.resetSession(4.0, 4.0, T0);

    let physHr = 102;
    let inZoneSec = 0;
    let nudgesUp = 0;
    let nudgesDown = 0;
    const totalSec = 7200; // 2 hours

    for (let sec = 0; sec < totalSec; sec++) {
      const drift = (sec / totalSec) * 14; // +14 bpm drift across 2 hours
      const targetHr = 96 + 4.8 * ctrl.commandedIncline + drift;
      physHr += (targetHr - physHr) / 45;
      const noisyHr = physHr + Math.sin(sec * 0.7) * 1.5;

      const nowMs = T0 + sec * 1000;
      const res = ctrl.tick({
        nowMs,
        running: true,
        phaseEligible: true,
        autoTreadOnline: true,
        bikeFresh: true,
        liveMph: 3.2,
        liveInclinePct: ctrl.commandedIncline,
        hrBpm: noisyHr,
        hrFresh: true,
      });
      if (sec >= 300 && physHr >= 120 && physHr <= 135) inZoneSec++;
      if (res.action.type === 'nudge') {
        if (res.action.deltaPct > 0) nudgesUp++;
        else nudgesDown++;
        ctrl.confirmNudgeApplied(res.action.nextInclinePct, nowMs + 100);
      }
    }

    const pctInZone = (inZoneSec / (totalSec - 300)) * 100;
    expect(pctInZone).toBeGreaterThanOrEqual(88);
    expect(nudgesUp + nudgesDown).toBeLessThanOrEqual(16); // calm, no hunting over 2 full hours
    expect(ctrl.commandedIncline).toBeLessThan(6.5); // backed off as cardiac drift rose
    const summaryNote = formatHrAutoSummaryNote(ctrl.status);
    expect(summaryNote).toContain('HR Auto-Incline 120–135 bpm');
    expect(summaryNote).toContain('nudges');
  });
});

describe('Planned Phase 2 Tough Ruck slot auto-population', () => {
  it('auto-populates Wednesday Z2 Incline Ruck as Indoor + HR Auto ON (120–135 bpm) and Saturday Long Ruck as Outdoor', () => {
    const wed = parsePlannedRuckSlot({
      name: 'W1 Wed · Z2 Incline Ruck (30m · 25 lb)',
      description: 'Indoor SmartTread Zone 2 incline ruck (HR 120–135 bpm) @ 3.2 mph, 5% grade.',
      seconds: 1800,
    }, DEFAULT_RUCK_TARGET);
    expect(wed.target.mode).toBe('indoor');
    expect(wed.target.packLb).toBe(25);
    expect(wed.target.minutes).toBe(30);
    expect(wed.target.miles).toBeNull();
    expect(wed.target.targetMph).toBe(3.2);
    expect(wed.target.targetIncline).toBe(5.0);
    expect(wed.target.hrAuto).toBe(true);
    expect(wed.target.hrMin).toBe(120);
    expect(wed.target.hrMax).toBe(135);

    const sat = parsePlannedRuckSlot({
      name: 'W3 Sat · Long Ruck (6 mi · 30 lb)',
      description: 'Outdoor GPS ruck · 30 lb pack, steady conversational effort.',
      seconds: 6600,
    }, DEFAULT_RUCK_TARGET);
    expect(sat.target.mode).toBe('outdoor');
    expect(sat.target.packLb).toBe(30);
    expect(sat.target.miles).toBe(6);
    expect(sat.target.minutes).toBe(0);
    expect(sat.target.hrAuto).toBe(false);
  });

  it('auto-populates EVERY real Phase 2 Tough Ruck planned ruck slot accurately', () => {
    const ruckSlots = PHASE2_TOUGH_RUCK_PLAN.steps.flatMap((step) =>
      step.slots.filter((it) => it.programId === 'ruck'),
    );
    expect(ruckSlots.length).toBeGreaterThanOrEqual(20);
    let indoorCount = 0;
    let outdoorCount = 0;
    for (const slot of ruckSlots) {
      const parsed = parsePlannedRuckSlot(slot, DEFAULT_RUCK_TARGET);
      if (/Z2 Incline Ruck/i.test(slot.name)) {
        indoorCount++;
        expect(parsed.target.mode, slot.name).toBe('indoor');
        expect(parsed.target.hrAuto, slot.name).toBe(true);
        expect(parsed.target.hrMin, slot.name).toBe(120);
        expect(parsed.target.hrMax, slot.name).toBe(135);
        expect(parsed.target.targetMph, slot.name).toBeGreaterThanOrEqual(3.0);
        expect(parsed.target.targetIncline, slot.name).toBeGreaterThanOrEqual(3.0);
        expect(parsed.target.packLb, slot.name).toBeGreaterThanOrEqual(15);
        expect(parsed.target.minutes, slot.name).toBeGreaterThanOrEqual(25);
      } else if (/Long Ruck|Tough Ruck Boston/i.test(slot.name)) {
        outdoorCount++;
        expect(parsed.target.mode, slot.name).toBe('outdoor');
        expect(parsed.target.hrAuto, slot.name).toBe(false);
        expect(parsed.target.miles, slot.name).toBeGreaterThanOrEqual(3);
      }
    }
    expect(indoorCount).toBeGreaterThanOrEqual(10);
    expect(outdoorCount).toBeGreaterThanOrEqual(10);

    // Saved restrictive cap (max 4.0%) must auto-expand when planned slot starts at 5.0%
    const wedSlot = ruckSlots.find((s) => /Z2 Incline Ruck/i.test(s.name))!;
    const tightCap = parsePlannedRuckSlot(wedSlot, { ...DEFAULT_RUCK_TARGET, hrMinIncline: 0, hrMaxIncline: 4.0 });
    expect(tightCap.target.hrMaxIncline).toBeGreaterThanOrEqual(tightCap.target.targetIncline!);

    // Phase 2 Wk 14 Day 2 'Flat & easy' Shakeout Ruck resets indoor incline to 0.0% instead of carrying 6.0%
    const shakeout = ruckSlots.find((s) => /Shakeout Ruck/i.test(s.name))!;
    const parsedShake = parsePlannedRuckSlot(shakeout, { ...DEFAULT_RUCK_TARGET, mode: 'indoor', targetIncline: 6.0 });
    expect(parsedShake.target.targetIncline).toBe(0.0);
    expect(parsedShake.target.hrAuto).toBe(false);
  });
});

describe('HrInclineController hardware-hardening & edge-case regressions', () => {
  it('does NOT emit duplicate belt_restart_resync before belt ever moved, and suppresses override while targetPending', () => {
    const ctrl = new HrInclineController({ enabled: true, minBpm: 120, maxBpm: 135 }, 5.0);
    ctrl.resetSession(5.0, 0.0, T0);

    // Belt stays stopped for 15s right after Start (Dave putting on pack)
    const stopped = runSim(ctrl, { hrBpm: 100, liveMph: 0, liveInclinePct: 0, durationSec: 15 });
    expect(stopped.actions).toHaveLength(0);
    expect(ctrl.status.state).toBe('belt_stopped');

    // Belt starts moving for the FIRST time -> TreadmillDeckSession.tickBeltStart owns initial target, so ZERO belt_restart_resync!
    const started = runSim(ctrl, { hrBpm: 105, liveMph: 3.2, liveInclinePct: 5.0, startSec: 15, durationSec: 10 });
    expect(started.actions).toHaveLength(0);

    // If targetPending is true while deck is still at 0.0% past motor settle, NEVER false-trip console_override
    for (let sec = 25; sec < 120; sec++) {
      const res = ctrl.tick({
        nowMs: T0 + sec * 1000,
        running: true,
        phaseEligible: true,
        autoTreadOnline: true,
        targetPending: true,
        bikeFresh: true,
        liveMph: 3.2,
        liveInclinePct: 0.0,
        hrBpm: 125,
        hrFresh: true,
      });
      expect(res.action.type).toBe('none');
      expect(res.status.state).not.toBe('manual_override');
    }
  });

  it('tracks slow 45-min T101 thermal IMU drift (+1.5% gradual) without false override, yet catches sudden +1.5% console tap', () => {
    const ctrl = new HrInclineController({ enabled: true, minBpm: 120, maxBpm: 135 }, 5.0);
    ctrl.resetSession(5.0, 5.0, T0);

    // Simulate real 2026-12-28 motor-bay thermal drift: +0.5% every 15 min up to +1.5% total over 45 min
    const driftSim = runSim(ctrl, {
      hrBpm: 128,
      liveInclinePct: (sec) => (sec < 900 ? 5.0 : sec < 1800 ? 5.5 : sec < 2700 ? 6.0 : 6.5),
      durationSec: 3000,
    });
    expect(driftSim.actions).toHaveLength(0);
    expect(ctrl.status.state).toBe('in_zone');

    // Now Dave taps physical console INC+ 3 times (6.5% -> 8.0%, sudden +1.5% step) -> triggers console_override in 15s!
    const tap = runSim(ctrl, {
      hrBpm: 128,
      liveInclinePct: 8.0,
      startSec: 3000,
      durationSec: 25,
    });
    expect(tap.actions).toHaveLength(1);
    expect(tap.actions[0].action).toEqual({ type: 'console_override', physicalInclinePct: 8.0 });
    expect(ctrl.status.state).toBe('manual_override');
  });

  it('wipes stale REST/WARM-UP HR buffer and enforces 90s re-settle when re-entering RUN after warm-up', () => {
    const ctrl = new HrInclineController({ enabled: true, minBpm: 120, maxBpm: 135 }, 5.0);
    ctrl.resetSession(5.0, 5.0, T0);

    // Complete 5 min steady RUN (past 210s warm-up)
    runSim(ctrl, { hrBpm: 128, durationSec: 300 });
    // Take 2 min Freestyle REST where HR drops to 102 bpm
    runSim(ctrl, { hrBpm: 102, phaseEligible: false, startSec: 300, durationSec: 120 });
    // Re-enter RUN: stale 102 bpm REST samples must be wiped AND 90s re-settle must prevent immediate +1.0% spike!
    const backToRun = runSim(ctrl, { hrBpm: 106, phaseEligible: true, startSec: 420, durationSec: 80 });
    expect(backToRun.actions).toHaveLength(0);
    expect(ctrl.status.state).toBe('settling');
  });

  it('keeps ctrl.status immediately up-to-date across mutators, isolates Warm-Up/Cool-Down grade usage, and preserves summary note after OFF', () => {
    const ctrl = new HrInclineController({ enabled: true, minBpm: 120, maxBpm: 135 }, 6.0);
    ctrl.resetSession(6.0, 0.0, T0);

    // Warm-up (2.0%) and Cool-down (0.0%) with trackUsage: false must NOT pollute minUsedInclinePct
    ctrl.notifyCommandedIncline(2.0, 0.0, T0 + 1000, { trackUsage: false });
    expect(ctrl.status.minUsedInclinePct).toBe(6.0);
    ctrl.notifyCommandedIncline(6.0, 2.0, T0 + 300_000, { trackUsage: true, resetUsageIfIdle: true });
    expect(ctrl.status.commandedInclinePct).toBe(6.0);
    expect(ctrl.status.minUsedInclinePct).toBe(6.0);

    // Confirm nudge -> status MUST immediately reflect 6.5% and nudgeCount=1 BEFORE next tick()!
    ctrl.confirmNudgeApplied(6.5, T0 + 600_000);
    expect(ctrl.status.commandedInclinePct).toBe(6.5);
    expect(ctrl.status.nudgeCount).toBe(1);
    expect(ctrl.status.minUsedInclinePct).toBe(6.0);
    expect(ctrl.status.maxUsedInclinePct).toBe(6.5);

    // Cool-down (0.0%) with trackUsage: false leaves usage range 6.0-6.5%
    ctrl.notifyCommandedIncline(0.0, 6.5, T0 + 2400_000, { trackUsage: false });
    expect(ctrl.status.minUsedInclinePct).toBe(6.0);
    expect(ctrl.status.maxUsedInclinePct).toBe(6.5);

    // Turning HR Auto OFF before finish still emits summary note when forceInclude=true
    ctrl.updateConfig({ enabled: false }, T0 + 2410_000);
    expect(formatHrAutoSummaryNote(ctrl.status)).toBe('');
    expect(formatHrAutoSummaryNote(ctrl.status, true)).toBe('HR Auto-Incline 120–135 bpm (1 nudge · 6.0–6.5%)');
  });

  it('does not delay downward relief when HR bounces across the urgent-high boundary (142 <-> 143 bpm)', () => {
    const ctrl = new HrInclineController({ enabled: true, minBpm: 120, maxBpm: 135 }, 7.0);
    ctrl.resetSession(7.0, 7.0, T0);
    runSim(ctrl, { hrBpm: 130, durationSec: 220 });

    // Ramp avg60 to ~142.5 then alternate 142 and 144 every second
    const res = runSim(ctrl, {
      hrBpm: (s) => (s < 280 ? 142 : (s % 2 === 0 ? 145 : 141)),
      startSec: 220,
      durationSec: 100,
    });
    expect(res.actions.length).toBeGreaterThanOrEqual(1);
    expect(res.actions[0].action.type).toBe('nudge');
    if (res.actions[0].action.type === 'nudge') {
      expect(res.actions[0].action.deltaPct).toBeLessThan(0);
    }
  });
});
