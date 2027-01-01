import {
  DEFAULT_ROOM_PRESETS,
  clampDenonVolAbs,
  displaysFirstForModality,
  formatRoomVol,
  isDisplayOn,
  isGymActive,
  modalityLabel,
  recommendedPresetForModality,
  resolveGymFanSlots,
  roomBaseUrl,
  roomStore,
  type RoomAudioPresetId,
  type RoomModality,
  type RoomState,
} from '../room/api';
import { esc } from './dom';
import { openSheet, toast } from './lifts/kit';

let activeRoomSheet: { close: () => void } | null = null;

export function openRoomSheet(opts?: { modality?: RoomModality }): void {
  if (activeRoomSheet) return;
  const modality: RoomModality = opts?.modality ?? 'home';
  const recPreset = recommendedPresetForModality(modality);
  const modLbl = modalityLabel(modality);
  const dispFirst = displaysFirstForModality(modality);
  const recFanSlot: 'tread' | 'bike' | null =
    modality === 'treadmill' || modality === 'ruck'
      ? 'tread'
      : modality === 'spin' || modality === 'airbike'
        ? 'bike'
        : null;

  let dead = false;
  let advOpen = false;
  let editingUntil = 0;
  let curVolAbs: number | null =
    roomStore.state?.audio?.volumeAbs != null && Number.isFinite(Number(roomStore.state.audio.volumeAbs))
      ? clampDenonVolAbs(Number(roomStore.state.audio.volumeAbs), Number(roomStore.state.audio.volumeMaxAbs || 80))
      : null;
  let curMaxAbs =
    roomStore.state?.audio?.volumeMaxAbs != null && Number.isFinite(Number(roomStore.state.audio.volumeMaxAbs))
      ? Math.max(40, Math.min(98, Number(roomStore.state.audio.volumeMaxAbs)))
      : 80;
  let volInFlight = false;
  let pendingVolTarget: number | null = null;
  let pendingVolDelta = 0;
  let pwrArmTimer: ReturnType<typeof setTimeout> | null = null;
  let pwrArmed = false;
  let closeGymArmTimer: ReturnType<typeof setTimeout> | null = null;
  let closeGymArmed = false;
  let gymBusy = false;

  const pumpVolumeQueue = (): void => {
    if (volInFlight) return;
    if (pendingVolTarget === null && pendingVolDelta === 0) return;
    volInFlight = true;
    const run = async (): Promise<void> => {
      try {
        while (pendingVolTarget !== null || pendingVolDelta !== 0) {
          let payload: { domain: 'audio'; action: 'volume_set'; value: number } | { domain: 'audio'; action: 'volume_step'; delta: number };
          if (pendingVolTarget !== null) {
            const tgt = pendingVolTarget;
            pendingVolTarget = null;
            pendingVolDelta = 0;
            payload = { domain: 'audio', action: 'volume_set', value: tgt };
          } else {
            const d = pendingVolDelta;
            pendingVolDelta = 0;
            payload = { domain: 'audio', action: 'volume_step', delta: d };
          }
          editingUntil = Date.now() + 2000;
          const r = await roomStore.send(payload);
          if (!dead) {
            if (r.ok) {
              const liveAbs = r.room?.audio?.volumeAbs;
              if (liveAbs != null && Number.isFinite(Number(liveAbs))) {
                const confirmed = clampDenonVolAbs(Number(liveAbs), curMaxAbs);
                if (pendingVolTarget === null && pendingVolDelta === 0) {
                  curVolAbs = confirmed;
                  paintVol(curVolAbs, false);
                } else if (curVolAbs === null && pendingVolDelta !== 0) {
                  curVolAbs = clampDenonVolAbs(confirmed + pendingVolDelta, curMaxAbs);
                  pendingVolTarget = curVolAbs;
                  pendingVolDelta = 0;
                  paintVol(curVolAbs, false);
                }
              }
            } else if (pendingVolTarget === null && pendingVolDelta === 0) {
              toast(r.error || 'Volume failed');
            }
          }
        }
      } finally {
        volInFlight = false;
        editingUntil = Date.now() + 800;
      }
    };
    void run();
  };

  const clearPwrArm = (): void => {
    if (pwrArmTimer) clearTimeout(pwrArmTimer);
    pwrArmTimer = null;
    pwrArmed = false;
  };

  const clearCloseGymArm = (): void => {
    if (closeGymArmTimer) clearTimeout(closeGymArmTimer);
    closeGymArmTimer = null;
    closeGymArmed = false;
  };

  let pollTimer: ReturnType<typeof setInterval> | null = null;
  let followUpRefreshTimer: ReturnType<typeof setTimeout> | null = null;
  let musicRefreshTimer: ReturnType<typeof setTimeout> | null = null;
  let offStore = (): void => {};

  const sh = openSheet('<div id="roomBody"></div>', {
    onClose: () => {
      pumpVolumeQueue();
      dead = true;
      clearPwrArm();
      clearCloseGymArm();
      if (pollTimer) clearInterval(pollTimer);
      if (followUpRefreshTimer) clearTimeout(followUpRefreshTimer);
      if (musicRefreshTimer) clearTimeout(musicRefreshTimer);
      offStore();
      activeRoomSheet = null;
    },
  });
  sh.body.classList.add('room-sheet');
  activeRoomSheet = sh;

  const host = sh.body.querySelector<HTMLElement>('#roomBody')!;
  const baseUrl = roomBaseUrl();
  const fullUrl = `${baseUrl}/denon`;
  const musicUrl = `${baseUrl}/music`;
  const remoteUrl = `${baseUrl}/remote`;
  const presets = roomStore.state?.audio?.presets?.length ? roomStore.state.audio.presets : DEFAULT_ROOM_PRESETS;

  host.innerHTML = `
    <div class="rm-head">
      <div class="rm-title-wrap">
        <div class="rm-eyebrow">THE ARMORY${modLbl ? ` · ${esc(modLbl.toUpperCase())}` : ''}</div>
        <div class="rm-sub" id="rmSub">Syncing room…</div>
      </div>
      <div class="rm-head-acts">
        <button class="rm-more-btn" id="rmMoreBtn" type="button" aria-expanded="false">More ▸</button>
        <button class="rm-x" id="rmCloseBtn" type="button" aria-label="Close">✕</button>
      </div>
    </div>

    <div class="rm-err" id="rmErr" hidden>
      <span id="rmErrTxt">OptiPlex unreachable</span>
      <button class="btn sm" id="rmRetryBtn" type="button">Retry</button>
    </div>

    <div class="rm-stage">
      <div id="rmMainView" class="rm-stack rm-pane">
      <!-- 1. Gym & Environment (Always Top, Zero Scrolling) -->
      <section class="rm-sec rm-sec-tight">
        <div class="rm-top-grid">
          <button class="rm-ebtn" id="rmLightBtn" type="button" data-light="toggle">
            <span>💡 Lights</span><em id="rmLightState">--</em>
          </button>
          <button class="rm-gym-btn" id="rmGymBtn" type="button">
            <span id="rmGymLbl">Close Gym</span><em id="rmGymSub">2-tap</em>
          </button>
        </div>
        <div class="rm-fan-slots" id="rmFanSlots"></div>
        <div id="rmExtraFans"></div>
      </section>

      <!-- 2. Master Volume & Compact 1-Line Audio Preset Strip -->
      <section class="rm-sec">
        <div class="rm-sec-h"><span>VOLUME &amp; SOUND</span><button class="rm-mute" id="rmMuteBtn" type="button">🔇 Mute</button></div>
        <div class="rm-vol-row">
          <button class="rm-vstep" type="button" data-vstep="-3">−3</button>
          <button class="rm-vstep" type="button" data-vstep="-1">−1</button>
          <div class="rm-vread"><b id="rmVolAbs">--</b><small id="rmVolDb">-- dB</small></div>
          <button class="rm-vstep" type="button" data-vstep="1">+1</button>
          <button class="rm-vstep" type="button" data-vstep="3">+3</button>
        </div>
        <div class="rm-vbar-row" aria-hidden="true">
          <span>20</span>
          <div class="rm-vbar"><i id="rmVolFill" style="width:0%"></i></div>
          <span id="rmVolMax">80</span>
        </div>
        <div class="rm-presets-row" id="rmPresets">
          ${presets.map((p) => {
            const isRec = recPreset === p.id;
            return `<button class="rm-pchip${isRec ? ' rec' : ''}" type="button" data-preset="${esc(p.id)}" title="${esc(p.label)}">${esc(p.label)}</button>`;
          }).join('')}
        </div>
      </section>

      <!-- 3. Modality-Smart Priority Stack (Displays vs Music) -->
      <div class="rm-stack" id="rmSmartStack">
        <section class="rm-sec" id="rmDispSec" style="order:${dispFirst ? 1 : 2}">
          <div class="rm-sec-h"><span>DISPLAYS</span><b id="rmDispLbl">--</b></div>
          <div class="rm-tv-block" id="rmTvBlock">
            <div class="rm-disp-line">
              <span class="rm-disp-name">Hisense</span>
              <div class="rm-pwr-pair">
                <button class="rm-dbtn sm" type="button" data-disp="tv_on">On</button>
                <button class="rm-dbtn sm" type="button" data-disp="tv_off">Off</button>
              </div>
              <div class="rm-seg-mini">
                <button class="rm-dbtn sm" type="button" data-disp="tv_hdmi1">PC</button>
                <button class="rm-dbtn sm" type="button" data-disp="tv_hdmi2">Cube</button>
                <button class="rm-dbtn sm" type="button" data-disp="tv_home">Home</button>
              </div>
            </div>
          </div>
          <div class="rm-disp-pair">
            <div class="rm-disp-card" id="rmSpinRow">
              <span class="rm-disp-name">Spin TV</span>
              <div class="rm-pwr-pair">
                <button class="rm-dbtn sm" type="button" data-disp="spin_on">On</button>
                <button class="rm-dbtn sm" type="button" data-disp="spin_off">Off</button>
              </div>
            </div>
            <div class="rm-disp-card" id="rmWbRow">
              <span class="rm-disp-name">Wallboard</span>
              <div class="rm-pwr-pair">
                <button class="rm-dbtn sm" type="button" data-disp="wallboard_on">On</button>
                <button class="rm-dbtn sm" type="button" data-disp="wallboard_off">Off</button>
              </div>
            </div>
          </div>
        </section>

        <section class="rm-sec" id="rmMusicSec" style="order:${dispFirst ? 2 : 1}">
          <div class="rm-sec-h">
            <span class="rm-sec-hl"><span>MUSIC</span><b id="rmMusicLbl">YouTube</b></span>
            <a class="rm-sec-lnk" id="rmMusicPageLnk" href="${esc(musicUrl)}" target="_blank" rel="noopener">Music ↗</a>
          </div>
          <div class="rm-music-now" id="rmMusicNow"><span class="rm-m-idle">Idle — tap ▶ or Mix to start</span></div>
          <div class="rm-music-row" id="rmMusicRow">
            <button class="rm-mbtn" type="button" data-music="previous" aria-label="Previous track">⏮</button>
            <button class="rm-mbtn" id="rmMusicToggle" type="button" data-music="toggle" aria-label="Play or pause">▶</button>
            <button class="rm-mbtn" type="button" data-music="next" aria-label="Next track">⏭</button>
            <button class="rm-mbtn rm-mbtn-mix" type="button" data-music="quick_mix">🔥 Mix</button>
            <button class="rm-mbtn" id="rmMusicLike" type="button" data-music="like" aria-label="Like track">👍</button>
            <button class="rm-mbtn" type="button" data-music="dislike" aria-label="Dislike track">👎</button>
          </div>
        </section>
      </div>
    </div>

      <!-- 20% Advanced / Troubleshooting Drawer -->
      <div id="rmAdvView" class="rm-stack rm-pane rm-pane-hidden" aria-hidden="true">
      <section class="rm-sec">
        <div class="rm-sec-h"><span>GYM MACROS</span><b>All Hardware</b></div>
        <div class="rm-adv-2">
          <button class="rm-dbtn ok" type="button" data-gym="open">Open Gym</button>
          <button class="rm-dbtn dng" type="button" data-gym="close">Close Gym</button>
        </div>
      </section>

      <section class="rm-sec">
        <div class="rm-sec-h"><span>AVR &amp; HDMI ROUTING</span><b id="rmHdmiLbl">--</b></div>
        <div class="rm-sub-row">
          <span class="rm-row-lbl">Denon Out</span>
          <div class="rm-seg">
            <button class="rm-dbtn" type="button" data-disp="monitor1">Main TV</button>
            <button class="rm-dbtn" type="button" data-disp="monitor2">Spin TV</button>
            <button class="rm-dbtn" type="button" data-disp="monitor_auto">Both</button>
          </div>
        </div>
        <div class="rm-adv-2">
          <button class="rm-pwr" id="rmPwrBtn" type="button" disabled>Denon …</button>
          <button class="rm-dbtn" type="button" data-disp="wallboard_reload">↻ Reload Wallboard</button>
        </div>
      </section>

      <section class="rm-sec">
        <div class="rm-sec-h"><span>FULL PAGES</span><b>OptiPlex Web</b></div>
        <div class="rm-adv-3">
          <a class="rm-full-card" href="${esc(fullUrl)}" target="_blank" rel="noopener">Full AVR ↗</a>
          <a class="rm-full-card" href="${esc(musicUrl)}" target="_blank" rel="noopener">Music Deck ↗</a>
          <a class="rm-full-card" href="${esc(remoteUrl)}" target="_blank" rel="noopener">Remote ↗</a>
        </div>
      </section>
      </div>
    </div>`;

  const q = <T extends HTMLElement = HTMLElement>(id: string): T => host.querySelector<T>(`#${id}`)!;

  const paintVol = (absVal: number | null | undefined, standbyText = false): void => {
    const fmt = formatRoomVol(absVal);
    q('rmVolAbs').textContent = fmt.absText;
    q('rmVolDb').textContent = standbyText && absVal == null ? 'Standby' : fmt.dbText;
    q('rmVolMax').textContent = Number.isInteger(curMaxAbs) ? String(curMaxAbs) : curMaxAbs.toFixed(1);
    if (absVal == null || !Number.isFinite(Number(absVal))) {
      q('rmVolFill').style.width = '0%';
      return;
    }
    const span = Math.max(1, curMaxAbs - 20);
    const pct = Math.max(0, Math.min(100, ((Number(absVal) - 20) / span) * 100));
    q('rmVolFill').style.width = `${pct.toFixed(1)}%`;
  };

  const paintPower = (st: RoomState | null): void => {
    const btn = q<HTMLButtonElement>('rmPwrBtn');
    const a = st?.audio;
    if (!st || !a || !a.ok) {
      clearPwrArm();
      btn.disabled = true;
      btn.className = 'rm-pwr err';
      btn.textContent = roomStore.online ? 'AVR Offline' : 'Offline';
      return;
    }
    btn.disabled = false;
    if (a.power === 'ON') {
      if (pwrArmed) {
        btn.className = 'rm-pwr armed';
        btn.textContent = 'Tap: AVR Standby';
      } else {
        btn.className = 'rm-pwr on';
        btn.textContent = `AVR ON${a.input ? ` · ${a.input}` : ''}`;
      }
    } else {
      clearPwrArm();
      btn.className = 'rm-pwr standby';
      btn.textContent = 'AVR Power ON';
    }
  };

  const paintGymBtn = (st: RoomState | null): void => {
    const btn = q<HTMLButtonElement>('rmGymBtn');
    const lbl = q('rmGymLbl');
    const sub = q('rmGymSub');
    if (gymBusy) {
      btn.disabled = true;
      btn.className = 'rm-gym-btn busy';
      lbl.textContent = 'Working…';
      sub.textContent = '';
      return;
    }
    btn.disabled = !roomStore.online && !st;
    const active = isGymActive(st);
    if (!active) {
      clearCloseGymArm();
      btn.className = 'rm-gym-btn open';
      lbl.textContent = 'Open Gym';
      sub.textContent = '1-tap';
    } else if (closeGymArmed) {
      btn.className = 'rm-gym-btn armed';
      lbl.textContent = 'Confirm Close?';
      sub.textContent = 'Tap';
    } else {
      btn.className = 'rm-gym-btn close';
      lbl.textContent = 'Close Gym';
      sub.textContent = '2-tap';
    }
  };

  const runGymMacro = (action: 'open' | 'close'): void => {
    if (gymBusy) return;
    clearCloseGymArm();
    gymBusy = true;
    paintGymBtn(roomStore.state);
    toast(action === 'open' ? 'Opening gym (Lights, Denon, Cube & TVs)…' : 'Closing gym (Denon, Cube & TVs)…');
    void roomStore.send({ domain: 'gym', action }).then((r) => {
      toast(r.ok ? (r.message || (action === 'open' ? 'Gym opened' : 'Gym closed')) : (r.error || 'Gym action failed'));
    }).finally(() => {
      gymBusy = false;
      if (!dead) paint();
    });
  };

  const paint = (): void => {
    if (dead) return;
    const st = roomStore.state;
    const errBox = q('rmErr');
    if (!roomStore.online && roomStore.error) {
      errBox.hidden = false;
      q('rmErrTxt').textContent = roomStore.error;
    } else {
      errBox.hidden = true;
    }

    const mainView = q('rmMainView');
    const advView = q('rmAdvView');
    mainView.classList.toggle('rm-pane-hidden', advOpen);
    mainView.setAttribute('aria-hidden', advOpen ? 'true' : 'false');
    advView.classList.toggle('rm-pane-hidden', !advOpen);
    advView.setAttribute('aria-hidden', advOpen ? 'false' : 'true');
    const moreBtn = q<HTMLButtonElement>('rmMoreBtn');
    moreBtn.textContent = advOpen ? '◂ Back' : 'More ▸';
    moreBtn.setAttribute('aria-expanded', advOpen ? 'true' : 'false');
    moreBtn.classList.toggle('on', advOpen);

    paintPower(st);
    paintGymBtn(st);

    if (!st) {
      q('rmSub').textContent = roomStore.loading ? 'Querying OptiPlex…' : (roomStore.error || 'Waiting for OptiPlex');
      // Still render the 2 greyed-out master fan slots cleanly before first sync
      const { slots } = resolveGymFanSlots([]);
      q('rmFanSlots').innerHTML = slots.map((s) =>
        `<button class="rm-fan-slot unpaired" type="button" disabled title="Pair smart plug on Matter Bridge to enable"><span>${esc(s.label)}</span><em>Not paired</em></button>`,
      ).join('');
      return;
    }

    const a = st.audio;
    if (a.volumeMaxAbs != null && Number.isFinite(Number(a.volumeMaxAbs))) {
      curMaxAbs = Math.max(40, Math.min(98, Number(a.volumeMaxAbs)));
    }

    const light = st.lights?.[0];
    const mainOn = isDisplayOn(st.displays?.mainTv?.power);
    const spinOn = isDisplayOn(st.displays?.spinTv?.power);
    const wbOn = isDisplayOn(st.displays?.wallboard?.power);
    const tvOnCount = (mainOn === true ? 1 : 0) + (spinOn === true ? 1 : 0) + (wbOn === true ? 1 : 0);

    if (!a.ok) {
      q('rmSub').textContent = a.error || 'Denon unreachable';
    } else {
      const parts: string[] = [];
      if (light?.on === true) parts.push('Lights ON');
      if (tvOnCount > 0) parts.push(`${tvOnCount} TV${tvOnCount === 1 ? '' : 's'} ON`);
      if (a.power === 'ON') {
        const volPart = a.volumeAbs != null ? ` ${Math.round(Number(a.volumeAbs))}` : '';
        parts.push(`Denon${volPart}`);
      }
      q('rmSub').textContent = parts.length ? parts.join(' · ') : 'All Off · Standby';
    }

    const actPreset = String(a.activePreset || '').toLowerCase();
    host.querySelectorAll<HTMLElement>('[data-preset]').forEach((b) => {
      b.classList.toggle('on', a.power === 'ON' && b.dataset.preset === actPreset);
    });

    const editingActive = volInFlight || pendingVolTarget !== null || pendingVolDelta !== 0 || Date.now() < editingUntil;
    if (!editingActive) {
      if (a.volumeAbs != null && Number.isFinite(Number(a.volumeAbs))) {
        curVolAbs = clampDenonVolAbs(Number(a.volumeAbs), curMaxAbs);
        paintVol(curVolAbs, false);
      } else {
        curVolAbs = null;
        paintVol(null, a.power !== 'ON');
      }
    }

    const muted = Boolean(a.muted);
    const muteBtn = q('rmMuteBtn');
    muteBtn.classList.toggle('on', muted);
    muteBtn.textContent = muted ? '🔊 Unmute' : '🔇 Mute';

    const m = st.music;
    q('rmMusicSec').hidden = m?.available === false;
    const tgtLbl = m?.target === 'pc' ? 'PC' : m?.target === 'cube' ? 'Cube' : 'YouTube';
    const titleTxt = (m?.title || '').trim();
    const artistTxt = (m?.artist || '').trim();
    const hasTrack = titleTxt.length > 0;
    const isPaused = Boolean(m?.isPaused);
    q('rmMusicLbl').textContent = hasTrack
      ? (isPaused ? `${tgtLbl} · Paused` : tgtLbl)
      : (m?.online === false ? `${tgtLbl} · Idle` : tgtLbl);
    const nowEl = q('rmMusicNow');
    if (hasTrack) {
      nowEl.innerHTML = `<b class="rm-m-title">♫ ${esc(titleTxt)}</b>${artistTxt ? `<span class="rm-m-art"> · ${esc(artistTxt)}</span>` : ''}`;
    } else {
      nowEl.innerHTML = '<span class="rm-m-idle">Idle — tap ▶ or Mix to start</span>';
    }
    const togBtn = q<HTMLButtonElement>('rmMusicToggle');
    const playing = hasTrack && !isPaused;
    togBtn.textContent = playing ? '⏸' : '▶';
    togBtn.setAttribute('aria-label', playing ? 'Pause' : 'Play');
    togBtn.classList.toggle('on', playing);
    q('rmMusicLike').classList.toggle('on', Boolean(m?.liked));

    const hdmi = String(st.displays?.hdmiOut || '').toUpperCase();
    const tvInput = String(st.displays?.mainTv?.input || '').toLowerCase();
    const tvLbl = tvInput === 'hdmi1' ? 'PC' : tvInput === 'hdmi2' ? 'Cube' : tvInput === 'home' ? 'Home' : '';
    const monLbl = hdmi === 'AUTO' ? 'Dual' : hdmi ? `Mon ${hdmi}` : '--';
    q('rmHdmiLbl').textContent = monLbl;
    const dispSummary: string[] = [];
    if (mainOn === true) dispSummary.push(tvLbl ? `Hisense (${tvLbl})` : 'Hisense ON');
    if (spinOn === true) dispSummary.push('Spin ON');
    if (wbOn === true) dispSummary.push('WB ON');
    q('rmDispLbl').textContent = dispSummary.length ? dispSummary.join(' · ') : (tvLbl || 'Tap On / Off');

    host.querySelectorAll<HTMLElement>('[data-disp]').forEach((b) => {
      const act = b.dataset.disp;
      const isActive =
        (act === 'monitor1' && hdmi === '1')
        || (act === 'monitor2' && hdmi === '2')
        || (act === 'monitor_auto' && hdmi === 'AUTO')
        || (act === 'tv_hdmi1' && mainOn !== false && tvInput === 'hdmi1')
        || (act === 'tv_hdmi2' && mainOn !== false && tvInput === 'hdmi2')
        || (act === 'tv_home' && mainOn !== false && tvInput === 'home')
        || (act === 'tv_on' && mainOn === true)
        || (act === 'tv_off' && mainOn === false)
        || (act === 'spin_on' && spinOn === true)
        || (act === 'spin_off' && spinOn === false)
        || (act === 'wallboard_on' && wbOn === true)
        || (act === 'wallboard_off' && wbOn === false);
      b.classList.toggle('on', isActive);
    });
    q('rmTvBlock').hidden = st.displays?.mainTv?.available === false;
    q('rmSpinRow').hidden = st.displays?.spinTv?.available === false;
    q('rmWbRow').hidden = st.displays?.wallboard?.available === false;

    const lightBtn = q<HTMLButtonElement>('rmLightBtn');
    const lightState = q('rmLightState');
    if (light) {
      lightBtn.disabled = !light.available;
      lightBtn.classList.toggle('on', light.on === true);
      lightState.textContent = light.on === true ? 'ON' : light.on === false ? 'OFF' : '--';
    }

    const { slots, extra } = resolveGymFanSlots(st.fans);
    q('rmFanSlots').innerHTML = slots.map((s) => {
      const isRec = recFanSlot === s.slot;
      if (!s.paired) {
        return `<button class="rm-fan-slot unpaired${isRec ? ' rec' : ''}" type="button" disabled title="Pair ${esc(s.label)} on Matter Bridge to enable"><span>${esc(s.label)}</span><em>Not paired</em></button>`;
      }
      const isOn = s.on === true;
      return `<button class="rm-fan-slot${isOn ? ' on' : ''}${isRec ? ' rec' : ''}" type="button" data-fan-id="${esc(s.id)}" data-fan-next="${isOn ? 'off' : 'on'}"><span>🌀 ${esc(s.label)}</span><em>${isOn ? 'ON' : 'OFF'}</em></button>`;
    }).join('');

    const extraHost = q('rmExtraFans');
    if (!extra.length) {
      extraHost.innerHTML = '';
    } else {
      extraHost.innerHTML = extra.map((f) => {
        if (f.type === 'levels' && f.levels?.length) {
          const curLvl = String(f.level || '');
          return `<div class="rm-fan-row">
            <span>🌀 ${esc(f.label)}</span>
            <div class="rm-fan-lvls">
              ${f.levels.map((lv) => `<button class="rm-dbtn sm${lv === curLvl ? ' on' : ''}" type="button" data-fan-id="${esc(f.id)}" data-fan-level="${esc(lv)}">${esc(lv)}</button>`).join('')}
            </div>
          </div>`;
        }
        const isOn = f.on === true;
        return `<div class="rm-env-row"><button class="rm-ebtn${isOn ? ' on' : ''}" type="button" data-fan-id="${esc(f.id)}" data-fan-next="${isOn ? 'off' : 'on'}"><span>🌀 ${esc(f.label)}</span><em>${isOn ? 'ON' : 'OFF'}</em></button></div>`;
      }).join('');
    }
  };

  host.addEventListener('click', (e) => {
    const t = e.target as HTMLElement;
    if (t.closest('#rmCloseBtn')) { sh.close(); return; }
    if (t.closest('#rmRetryBtn')) {
      roomStore.resetReconnectBackoff();
      void roomStore.probeAndRecover().then((ok) => {
        if (!ok) void roomStore.refresh(true);
      });
      return;
    }
    if (t.closest('#rmMoreBtn')) {
      advOpen = !advOpen;
      sh.body.scrollTop = 0;
      paint();
      return;
    }

    if (t.closest('#rmGymBtn')) {
      const active = isGymActive(roomStore.state);
      if (!active) {
        runGymMacro('open');
        return;
      }
      if (!closeGymArmed) {
        closeGymArmed = true;
        paintGymBtn(roomStore.state);
        toast('Tap Confirm Close? within 4s to shut down gym AV & TVs');
        closeGymArmTimer = setTimeout(() => {
          clearCloseGymArm();
          paintGymBtn(roomStore.state);
        }, 4000);
        return;
      }
      runGymMacro('close');
      return;
    }

    const advGymBtn = t.closest<HTMLElement>('[data-gym]');
    if (advGymBtn) {
      const act = advGymBtn.dataset.gym as 'open' | 'close';
      if (act === 'open' || act === 'close') {
        runGymMacro(act);
      }
      return;
    }

    if (t.closest('#rmPwrBtn')) {
      const a = roomStore.state?.audio;
      if (!a?.ok) return;
      if (a.power !== 'ON') {
        clearPwrArm();
        a.power = 'ON';
        paintPower(roomStore.state);
        void roomStore.send({ domain: 'audio', action: 'power', on: true }).then((r) => {
          toast(r.ok ? 'Denon Power ON' : (r.error || 'Power ON failed'));
        });
        return;
      }
      if (!pwrArmed) {
        pwrArmed = true;
        paintPower(roomStore.state);
        toast('Tap again within 3s for Denon Standby');
        pwrArmTimer = setTimeout(() => {
          clearPwrArm();
          paintPower(roomStore.state);
        }, 3000);
        return;
      }
      clearPwrArm();
      a.power = 'STANDBY';
      paintPower(roomStore.state);
      void roomStore.send({ domain: 'audio', action: 'power', on: false }).then((r) => {
        toast(r.ok ? 'Denon Standby' : (r.error || 'Standby failed'));
      });
      return;
    }

    const pBtn = t.closest<HTMLElement>('[data-preset]');
    if (pBtn) {
      const pid = pBtn.dataset.preset as RoomAudioPresetId;
      editingUntil = 0;
      pendingVolTarget = null;
      pendingVolDelta = 0;
      host.querySelectorAll<HTMLElement>('[data-preset]').forEach((b) => b.classList.toggle('on', b === pBtn));
      void roomStore.send({ domain: 'audio', action: 'preset', preset: pid, blastGuard: true }).then((r) => {
        toast(r.ok ? (r.message || pid) : (r.error || 'Preset failed'));
        if (r.ok && pid === 'music_5ch' && !dead) {
          if (followUpRefreshTimer) clearTimeout(followUpRefreshTimer);
          followUpRefreshTimer = setTimeout(() => {
            followUpRefreshTimer = null;
            if (!dead && !document.hidden) void roomStore.refresh(false);
          }, 1800);
        }
      });
      return;
    }

    const vBtn = t.closest<HTMLElement>('[data-vstep]');
    if (vBtn) {
      const delta = Number(vBtn.dataset.vstep || 0);
      if (!delta) return;
      editingUntil = Date.now() + 2500;
      if (curVolAbs !== null) {
        curVolAbs = clampDenonVolAbs(curVolAbs + delta, curMaxAbs);
        pendingVolTarget = curVolAbs;
        pendingVolDelta = 0;
        paintVol(curVolAbs, false);
      } else {
        pendingVolDelta += delta;
      }
      pumpVolumeQueue();
      return;
    }

    if (t.closest('#rmMuteBtn')) {
      const a = roomStore.state?.audio;
      const nextMuted = !(a && a.muted);
      if (a) a.muted = nextMuted;
      paint();
      void roomStore.send({ domain: 'audio', action: 'mute', muted: nextMuted }).then((r) => {
        toast(r.ok ? (nextMuted ? 'Muted' : 'Unmuted') : (r.error || 'Mute failed'));
      });
      return;
    }

    const mBtn = t.closest<HTMLElement>('[data-music]');
    if (mBtn) {
      const act = mBtn.dataset.music as 'toggle' | 'next' | 'previous' | 'quick_mix' | 'like' | 'dislike';
      const m = roomStore.state?.music;
      const prevPaused = m?.isPaused;
      const prevLiked = m?.liked;
      const hadTrack = Boolean(m?.title && m.title.trim());

      if (act === 'toggle' && m && hadTrack) {
        m.isPaused = !m.isPaused;
        paint();
      } else if (act === 'like' && m && hadTrack) {
        m.liked = !m.liked;
        paint();
      } else if (act === 'dislike' && m) {
        m.liked = false;
        paint();
      }

      mBtn.classList.add('busy');
      const payload = act === 'quick_mix'
        ? ({ domain: 'music', action: 'quick_mix', mixId: 'surprise' } as const)
        : ({ domain: 'music', action: act } as const);
      const fallbackMsg: Record<typeof act, string> = {
        previous: 'Previous track',
        toggle: hadTrack ? (prevPaused ? 'Resumed' : 'Paused') : 'Starting music…',
        next: 'Next track',
        quick_mix: 'Starting Surprise Mix…',
        like: prevLiked ? 'Removed like' : 'Liked track',
        dislike: 'Disliked · skipping',
      };

      void roomStore.send(payload).then((r) => {
        if (!r.ok && !r.room && roomStore.state?.music) {
          if (act === 'toggle') roomStore.state.music.isPaused = prevPaused;
          if (act === 'like' || act === 'dislike') roomStore.state.music.liked = prevLiked;
          paint();
        }
        toast(r.ok ? (r.message || fallbackMsg[act]) : (r.error || 'Music action failed'));
        if (
          r.ok
          && !dead
          && (act === 'next' || act === 'previous' || act === 'quick_mix' || act === 'dislike' || (act === 'toggle' && !hadTrack))
        ) {
          if (musicRefreshTimer) clearTimeout(musicRefreshTimer);
          musicRefreshTimer = setTimeout(() => {
            musicRefreshTimer = null;
            if (!dead && !document.hidden) void roomStore.refresh(false);
          }, 1500);
        }
      }).finally(() => {
        if (!dead) mBtn.classList.remove('busy');
      });
      return;
    }

    const dBtn = t.closest<HTMLElement>('[data-disp]');
    if (dBtn) {
      const act = dBtn.dataset.disp as
        | 'monitor1'
        | 'monitor2'
        | 'monitor_auto'
        | 'tv_on'
        | 'tv_off'
        | 'tv_hdmi1'
        | 'tv_hdmi2'
        | 'tv_home'
        | 'spin_on'
        | 'spin_off'
        | 'wallboard_on'
        | 'wallboard_off'
        | 'wallboard_reload';
      const disp = roomStore.state?.displays;
      const prevHdmi = disp?.hdmiOut;
      const prevTvInput = disp?.mainTv?.input;
      const prevTvPower = disp?.mainTv?.power;
      const prevSpinPower = disp?.spinTv?.power;
      const prevWbPower = disp?.wallboard?.power;

      if (disp) {
        if (act === 'monitor1' || act === 'monitor2' || act === 'monitor_auto') {
          disp.hdmiOut = act === 'monitor1' ? '1' : act === 'monitor2' ? '2' : 'AUTO';
        } else if (act === 'tv_hdmi1' || act === 'tv_hdmi2' || act === 'tv_home') {
          disp.mainTv.input = act === 'tv_hdmi1' ? 'hdmi1' : act === 'tv_hdmi2' ? 'hdmi2' : 'home';
          disp.mainTv.power = 'on';
        } else if (act === 'tv_on' || act === 'tv_off') {
          disp.mainTv.power = act === 'tv_on' ? 'on' : 'off';
        } else if (act === 'spin_on' || act === 'spin_off') {
          disp.spinTv.power = act === 'spin_on' ? 'PowerOn' : 'PowerOff';
        } else if (act === 'wallboard_on' || act === 'wallboard_off') {
          disp.wallboard.power = act === 'wallboard_on' ? 'on' : 'off';
        }
        paint();
      }
      const dispFallback: Partial<Record<typeof act, string>> = {
        tv_on: 'Hisense ON',
        tv_off: 'Hisense OFF',
        spin_on: 'Spin TV ON',
        spin_off: 'Spin TV OFF',
        wallboard_on: 'Wallboard ON',
        wallboard_reload: 'Reloading wallboard',
        wallboard_off: 'Wallboard OFF',
      };
      void roomStore.send({ domain: 'displays', action: act }).then((r) => {
        if (!r.ok && !r.room && roomStore.state?.displays) {
          if (prevHdmi !== undefined) roomStore.state.displays.hdmiOut = prevHdmi;
          if (prevTvInput !== undefined) roomStore.state.displays.mainTv.input = prevTvInput;
          if (prevTvPower !== undefined) roomStore.state.displays.mainTv.power = prevTvPower;
          if (prevSpinPower !== undefined) roomStore.state.displays.spinTv.power = prevSpinPower;
          if (prevWbPower !== undefined) roomStore.state.displays.wallboard.power = prevWbPower;
          paint();
        }
        toast(r.ok ? (r.message || dispFallback[act] || act) : (r.error || 'Display action failed'));
      });
      return;
    }

    if (t.closest('#rmLightBtn')) {
      const l = roomStore.state?.lights?.[0];
      const nextOn = !(l && l.on === true);
      if (l) l.on = nextOn;
      paint();
      void roomStore.send({ domain: 'lights', action: nextOn ? 'on' : 'off', id: l?.id || 'armory_lights' }).then((r) => {
        toast(r.ok ? (r.message || (nextOn ? 'Lights ON' : 'Lights OFF')) : (r.error || 'Lights failed'));
      });
      return;
    }

    const fBtn = t.closest<HTMLElement>('[data-fan-id]');
    if (fBtn && !(fBtn as HTMLButtonElement).disabled) {
      const fid = fBtn.dataset.fanId!;
      const lvl = fBtn.dataset.fanLevel;
      const nxt = fBtn.dataset.fanNext as 'on' | 'off' | undefined;
      const liveFan = roomStore.state?.fans?.find((f) => f.id === fid);
      const prevOn = liveFan?.on;
      const prevLvl = liveFan?.level;
      if (liveFan) {
        if (lvl != null) {
          liveFan.level = lvl;
          liveFan.on = lvl.toLowerCase() !== 'off';
        } else {
          liveFan.on = (nxt || 'on') === 'on';
        }
        paint();
      }
      void roomStore.send(
        lvl != null
          ? { domain: 'fans', action: 'level', id: fid, level: lvl }
          : { domain: 'fans', action: nxt || 'on', id: fid },
      ).then((r) => {
        if (!r.ok && !r.room && liveFan) {
          liveFan.on = prevOn ?? null;
          if (prevLvl !== undefined) liveFan.level = prevLvl;
          paint();
        }
        toast(r.ok ? (r.message || 'Fan updated') : (r.error || 'Fan failed'));
      });
    }
  });

  offStore = roomStore.changed.on(paint);
  paint();
  void roomStore.refresh(true);
  pollTimer = setInterval(() => {
    if (!dead && !document.hidden && Date.now() > editingUntil) {
      void roomStore.refresh(false);
    }
  }, 10000);
}
