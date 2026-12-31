import {
  HR_BAND_MAX_BPM,
  HR_BAND_MIN_BPM,
  HR_INCLINE_HW_MAX,
  HR_INCLINE_HW_MIN,
  HR_INCLINE_PRESETS,
  HR_INCLINE_STEP,
  clampHrBand,
  clampHrInclinePct,
  type HrInclinePrefs,
  type HrInclineStatus,
} from '../domain/hrIncline';
import { esc, syncModalInert, wireModalBackdrop } from './dom';

/**
 * Shared height-locked `.tn-hrbar` strip painter for BOTH Indoor Ruck (`strength.ts`)
 * and steady/freestyle Smart Treadmill (`hud.ts`). Mutates DOM only when strings/classes change.
 */
export function paintHrAutoBar(
  btn: HTMLElement | null | undefined,
  status: HrInclineStatus | null,
  visible: boolean,
): void {
  if (!btn) return;
  if (btn.hidden !== !visible) btn.hidden = !visible;
  if (!visible || !status) return;

  let leftEl = btn.querySelector<HTMLElement>('[data-hra-l]');
  let rightEl = btn.querySelector<HTMLElement>('[data-hra-r]');
  if (!leftEl || !rightEl) {
    btn.innerHTML = '<span class="tn-hrbar-l" data-hra-l></span><span class="tn-hrbar-r" data-hra-r></span>';
    leftEl = btn.querySelector<HTMLElement>('[data-hra-l]');
    rightEl = btn.querySelector<HTMLElement>('[data-hra-r]');
  }
  const leftTxt = status.enabled
    ? `HR AUTO · ${status.minBpm}–${status.maxBpm} bpm`
    : 'HR AUTO-INCLINE';
  const rightTxt = status.enabled ? status.pillText : 'OFF · TAP';

  if (leftEl && leftEl.textContent !== leftTxt) leftEl.textContent = leftTxt;
  if (rightEl && rightEl.textContent !== rightTxt) rightEl.textContent = rightTxt;

  const tone = status.enabled ? status.pillTone : 'idle';
  if (btn.dataset.tone !== tone) btn.dataset.tone = tone;
  const pressed = status.enabled ? 'true' : 'false';
  if (btn.getAttribute('aria-pressed') !== pressed) btn.setAttribute('aria-pressed', pressed);
}

export interface HrAutoSheetOpts {
  enabled: boolean;
  prefs: HrInclinePrefs;
  /** Optional live status getter (refreshes every 500ms while sheet is open during an active workout). */
  getLiveStatus?: () => {
    status: HrInclineStatus;
    liveHr: number;
    hrFresh: boolean;
    liveIncline: number;
    bikeFresh: boolean;
    running: boolean;
    autoTreadEnabled?: boolean;
    upperOnline?: boolean;
  } | null;
  /** Optional Ready-state Auto-Tread status so the sheet surfaces a clear hint when Auto-Tread is OFF. */
  autoTreadEnabled?: boolean;
  /** Called immediately when user edits band, grade caps, or toggles enabled ON/OFF. */
  onChange: (next: { enabled: boolean; prefs: HrInclinePrefs }) => void;
  /** Called when user taps "Resume HR Auto" after a physical T101 console override. */
  onResumeOverride?: () => void;
}

/**
 * Shared HR Auto-Incline bottom sheet for BOTH Indoor Ruck (`strength.ts`) and Smart Treadmill (`hud.ts`).
 */
export function openHrAutoSheet(opts: HrAutoSheetOpts): () => void {
  let enabled = opts.enabled;
  let prefs: HrInclinePrefs = { ...opts.prefs };
  let closed = false;
  let offBackdrop = () => {};
  let liveTimer: ReturnType<typeof setInterval> | null = null;

  const el = document.createElement('div');
  el.className = 'modal';
  el.id = 'hrAutoSheet';
  el.innerHTML = `<div class="sheet hra-sheet" role="dialog" aria-modal="true" aria-label="HR Auto-Incline settings">
    <div class="hra-head">
      <div>
        <h2>HR Auto-Incline</h2>
        <p class="hra-sub" id="hraSub"></p>
      </div>
      <span class="hra-badge" id="hraBadge">OFF</span>
    </div>
    <div class="hra-live" id="hraLive" hidden>
      <div><small>60S AVG HR</small><b id="hraAvgHr">--</b></div>
      <div><small>DECK / TGT</small><b id="hraGrade">--</b></div>
      <div><small>NUDGES</small><b id="hraNudges">0</b></div>
    </div>
    <div class="hra-presets" id="hraPresets">
      ${HR_INCLINE_PRESETS.map((p) => `<button type="button" class="hra-preset" data-hrap="${p.id}"><b>${esc(p.label)}</b><small>${esc(p.sub)}</small></button>`).join('')}
    </div>
    <div class="hra-box">
      <div class="hra-row">
        <span class="hra-lbl">HR FLOOR<small>Nudge up below</small></span>
        <div class="hra-ctl">
          <button type="button" data-hrmin="-5">−5</button>
          <button type="button" data-hrmin="-1">−1</button>
          <b id="hraMinVal">120</b>
          <button type="button" data-hrmin="1">+1</button>
          <button type="button" data-hrmin="5">+5</button>
        </div>
      </div>
      <div class="hra-row">
        <span class="hra-lbl">HR CEILING<small>Ease down above</small></span>
        <div class="hra-ctl">
          <button type="button" data-hrmax="-5">−5</button>
          <button type="button" data-hrmax="-1">−1</button>
          <b id="hraMaxVal">135</b>
          <button type="button" data-hrmax="1">+1</button>
          <button type="button" data-hrmax="5">+5</button>
        </div>
      </div>
      <div class="hra-row">
        <span class="hra-lbl">MIN GRADE<small>Floor cap</small></span>
        <div class="hra-ctl cap">
          <button type="button" data-incmin="-${HR_INCLINE_STEP}">−0.5%</button>
          <b id="hraIncMinVal">0.0%</b>
          <button type="button" data-incmin="${HR_INCLINE_STEP}">+0.5%</button>
        </div>
      </div>
      <div class="hra-row">
        <span class="hra-lbl">MAX GRADE<small>Ceiling cap</small></span>
        <div class="hra-ctl cap">
          <button type="button" data-incmax="-${HR_INCLINE_STEP}">−0.5%</button>
          <b id="hraIncMaxVal">10.0%</b>
          <button type="button" data-incmax="${HR_INCLINE_STEP}">+0.5%</button>
        </div>
      </div>
    </div>
    <p class="hra-hint">Nudges incline ±0.5% using your 60s avg HR after a 3:30 warm-up and 2–3 min settle holds. Console edits, strap drops &amp; belt stops pause safely.</p>
    <div class="hra-acts" id="hraActs"></div>
  </div>`;

  const close = (): void => {
    if (closed) return;
    closed = true;
    if (liveTimer) { clearInterval(liveTimer); liveTimer = null; }
    offBackdrop();
    el.remove();
    syncModalInert();
  };

  const commit = (): void => {
    opts.onChange({ enabled, prefs: { ...prefs } });
  };

  const paint = (): void => {
    if (closed) return;
    const snap = opts.getLiveStatus?.() ?? null;
    const st = snap?.status ?? null;
    const isOverride = !!(enabled && st?.state === 'manual_override');

    const badgeEl = el.querySelector<HTMLElement>('#hraBadge')!;
    const subEl = el.querySelector<HTMLElement>('#hraSub')!;
    if (!enabled) {
      badgeEl.textContent = 'OFF';
      badgeEl.dataset.tone = 'idle';
      subEl.textContent = 'Off — treadmill holds fixed grade.';
    } else if (st) {
      badgeEl.textContent = st.pillText;
      badgeEl.dataset.tone = st.pillTone;
      if (st.state === 'auto_off' && snap) {
        subEl.textContent = snap.autoTreadEnabled === false
          ? 'Auto-Tread is switched OFF — tap AUTO OFF in the cockpit to resume treadmill control.'
          : 'Upper Master (192.168.1.10) is offline — holding manual grade until home Wi-Fi reconnects.';
      } else {
        subEl.textContent = st.detailText;
      }
    } else {
      badgeEl.textContent = `${prefs.minBpm}–${prefs.maxBpm}`;
      badgeEl.dataset.tone = opts.autoTreadEnabled === false ? 'warn' : 'ok';
      subEl.textContent = opts.autoTreadEnabled === false
        ? `Armed for ${prefs.minBpm}–${prefs.maxBpm} bpm, but Auto-Tread is currently OFF (re-enable in cockpit or Run Source).`
        : `Holds ${prefs.minBpm}–${prefs.maxBpm} bpm within ${prefs.minInclinePct.toFixed(1)}–${prefs.maxInclinePct.toFixed(1)}% grade.`;
    }

    const liveBox = el.querySelector<HTMLElement>('#hraLive')!;
    if (snap && st) {
      liveBox.hidden = false;
      const avgTxt = st.avgHr60 != null
        ? `${Math.round(st.avgHr60)}${st.slopeBpmPerMin != null && Math.abs(st.slopeBpmPerMin) >= 1.2 ? (st.slopeBpmPerMin > 0 ? ' ↑' : ' ↓') : ''}`
        : (snap.hrFresh && snap.liveHr > 0 ? `${snap.liveHr} (${st.validHrCount}s)` : '--');
      el.querySelector<HTMLElement>('#hraAvgHr')!.textContent = avgTxt;
      const deckTxt = snap.bikeFresh ? `${snap.liveIncline.toFixed(1)}%` : '--';
      el.querySelector<HTMLElement>('#hraGrade')!.textContent = `${deckTxt} / ${st.commandedInclinePct.toFixed(1)}%`;
      el.querySelector<HTMLElement>('#hraNudges')!.textContent = String(st.nudgeCount);
    } else {
      liveBox.hidden = true;
    }

    el.querySelectorAll<HTMLElement>('[data-hrap]').forEach((b) => {
      const p = HR_INCLINE_PRESETS.find((x) => x.id === b.dataset.hrap);
      b.classList.toggle('on', !!p && p.minBpm === prefs.minBpm && p.maxBpm === prefs.maxBpm);
    });

    el.querySelector<HTMLElement>('#hraMinVal')!.textContent = String(prefs.minBpm);
    el.querySelector<HTMLElement>('#hraMaxVal')!.textContent = String(prefs.maxBpm);
    el.querySelector<HTMLElement>('#hraIncMinVal')!.textContent = `${prefs.minInclinePct.toFixed(1)}%`;
    el.querySelector<HTMLElement>('#hraIncMaxVal')!.textContent = `${prefs.maxInclinePct.toFixed(1)}%`;

    el.querySelectorAll<HTMLButtonElement>('[data-hrmin]').forEach((b) => {
      const d = Number(b.dataset.hrmin);
      b.disabled = (d < 0 && prefs.minBpm <= HR_BAND_MIN_BPM) || (d > 0 && prefs.minBpm >= HR_BAND_MAX_BPM - 6);
    });
    el.querySelectorAll<HTMLButtonElement>('[data-hrmax]').forEach((b) => {
      const d = Number(b.dataset.hrmax);
      b.disabled = (d < 0 && prefs.maxBpm <= HR_BAND_MIN_BPM + 6) || (d > 0 && prefs.maxBpm >= HR_BAND_MAX_BPM);
    });
    el.querySelectorAll<HTMLButtonElement>('[data-incmin]').forEach((b) => {
      const d = Number(b.dataset.incmin);
      b.disabled = (d < 0 && prefs.minInclinePct <= HR_INCLINE_HW_MIN) || (d > 0 && prefs.minInclinePct >= prefs.maxInclinePct);
    });
    el.querySelectorAll<HTMLButtonElement>('[data-incmax]').forEach((b) => {
      const d = Number(b.dataset.incmax);
      b.disabled = (d < 0 && prefs.maxInclinePct <= prefs.minInclinePct) || (d > 0 && prefs.maxInclinePct >= HR_INCLINE_HW_MAX);
    });

    const actsEl = el.querySelector<HTMLElement>('#hraActs')!;
    const actKey = isOverride ? 'ov' : !enabled ? `off:${prefs.minBpm}-${prefs.maxBpm}` : 'on';
    if (actsEl.dataset.actKey !== actKey) {
      actsEl.dataset.actKey = actKey;
      if (isOverride) {
        actsEl.innerHTML = `<button class="btn primary big" type="button" data-hra-act="resume">Resume HR Auto</button>
          <button class="btn big" type="button" data-hra-act="off">Turn OFF (Manual Grade)</button>
          <button class="btn big" type="button" data-hra-act="close">Close</button>`;
      } else if (!enabled) {
        actsEl.innerHTML = `<button class="btn primary big" type="button" data-hra-act="on">Turn ON · Hold ${prefs.minBpm}–${prefs.maxBpm} bpm</button>
          <button class="btn big" type="button" data-hra-act="close">Close</button>`;
      } else {
        actsEl.innerHTML = `<button class="btn primary big" type="button" data-hra-act="close">Done</button>
          <button class="btn big" type="button" data-hra-act="off">Turn OFF (Manual Grade)</button>`;
      }
    }
  };

  paint();
  offBackdrop = wireModalBackdrop(el, close);
  if (opts.getLiveStatus) {
    liveTimer = setInterval(paint, 500);
  }

  el.addEventListener('click', (e) => {
    const t = e.target as HTMLElement;

    const presetBtn = t.closest<HTMLElement>('[data-hrap]');
    if (presetBtn) {
      const p = HR_INCLINE_PRESETS.find((x) => x.id === presetBtn.dataset.hrap);
      if (p) {
        prefs = { ...prefs, minBpm: p.minBpm, maxBpm: p.maxBpm };
        commit();
        paint();
      }
      return;
    }

    const minBtn = t.closest<HTMLButtonElement>('[data-hrmin]');
    if (minBtn && !minBtn.disabled) {
      const band = clampHrBand(prefs.minBpm + Number(minBtn.dataset.hrmin), prefs.maxBpm, 'min');
      prefs = { ...prefs, minBpm: band.minBpm, maxBpm: band.maxBpm };
      commit();
      paint();
      return;
    }

    const maxBtn = t.closest<HTMLButtonElement>('[data-hrmax]');
    if (maxBtn && !maxBtn.disabled) {
      const band = clampHrBand(prefs.minBpm, prefs.maxBpm + Number(maxBtn.dataset.hrmax), 'max');
      prefs = { ...prefs, minBpm: band.minBpm, maxBpm: band.maxBpm };
      commit();
      paint();
      return;
    }

    const incMinBtn = t.closest<HTMLButtonElement>('[data-incmin]');
    if (incMinBtn && !incMinBtn.disabled) {
      const next = clampHrInclinePct(prefs.minInclinePct + Number(incMinBtn.dataset.incmin));
      prefs = { ...prefs, minInclinePct: Math.min(next, prefs.maxInclinePct) };
      commit();
      paint();
      return;
    }

    const incMaxBtn = t.closest<HTMLButtonElement>('[data-incmax]');
    if (incMaxBtn && !incMaxBtn.disabled) {
      const next = clampHrInclinePct(prefs.maxInclinePct + Number(incMaxBtn.dataset.incmax));
      prefs = { ...prefs, maxInclinePct: Math.max(next, prefs.minInclinePct) };
      commit();
      paint();
      return;
    }

    const act = t.closest<HTMLElement>('[data-hra-act]')?.dataset.hraAct;
    if (!act) return;
    if (act === 'close') {
      close();
      return;
    }
    if (act === 'on') {
      enabled = true;
      commit();
      close();
      return;
    }
    if (act === 'off') {
      enabled = false;
      commit();
      close();
      return;
    }
    if (act === 'resume') {
      enabled = true;
      if (opts.onResumeOverride) opts.onResumeOverride();
      else commit();
      close();
    }
  });

  document.body.appendChild(el);
  syncModalInert();
  return close;
}
