import {
  DEFAULT_ROOM_PRESETS,
  clampDenonVolAbs,
  formatRoomVol,
  modalityLabel,
  recommendedPresetForModality,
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

  let dead = false;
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
                  // Server gave us real baseline while extra deltas queued — convert cleanly to absolute target!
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

  let pollTimer: ReturnType<typeof setInterval> | null = null;
  let followUpRefreshTimer: ReturnType<typeof setTimeout> | null = null;
  let musicRefreshTimer: ReturnType<typeof setTimeout> | null = null;
  let offStore = (): void => {};

  const sh = openSheet('<div id="roomBody"></div>', {
    onClose: () => {
      // Flush any queued volume change even if the user closes the sheet immediately after tapping!
      pumpVolumeQueue();
      dead = true;
      clearPwrArm();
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
  const fullUrl = `${roomBaseUrl()}/denon`;
  const presets = roomStore.state?.audio?.presets?.length ? roomStore.state.audio.presets : DEFAULT_ROOM_PRESETS;

  host.innerHTML = `
    <div class="rm-head">
      <div class="rm-title-wrap">
        <div class="rm-eyebrow">THE ARMORY${modLbl ? ` · ${esc(modLbl.toUpperCase())}` : ''}</div>
        <div class="rm-sub" id="rmSub">Syncing room…</div>
      </div>
      <div class="rm-head-acts">
        <button class="rm-pwr" id="rmPwrBtn" type="button" disabled>…</button>
        <a class="rm-full" href="${esc(fullUrl)}" target="_blank" rel="noopener">Full AVR ↗</a>
        <button class="rm-x" id="rmCloseBtn" type="button" aria-label="Close">✕</button>
      </div>
    </div>

    <div class="rm-err" id="rmErr" hidden>
      <span id="rmErrTxt">OptiPlex unreachable</span>
      <button class="btn sm" id="rmRetryBtn" type="button">Retry</button>
    </div>

    <section class="rm-sec">
      <div class="rm-sec-h"><span>AUDIO PRESET</span><b id="rmSurrLbl">--</b></div>
      <div class="rm-presets" id="rmPresets">
        ${presets.map((p) => {
          const isRec = recPreset === p.id;
          return `<button class="rm-pbtn${isRec ? ' rec' : ''}" type="button" data-preset="${esc(p.id)}">
            <b>${esc(p.label)}</b>${isRec ? '<em>SUGGESTED</em>' : ''}
          </button>`;
        }).join('')}
      </div>
    </section>

    <section class="rm-sec">
      <div class="rm-sec-h"><span>MASTER VOLUME</span><button class="rm-mute" id="rmMuteBtn" type="button">🔇 Mute</button></div>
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
    </section>

    <section class="rm-sec" id="rmMusicSec">
      <div class="rm-sec-h"><span>MUSIC</span><b id="rmMusicLbl">YouTube</b></div>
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

    <section class="rm-sec">
      <div class="rm-sec-h"><span>DISPLAYS &amp; WALLBOARD</span><b id="rmHdmiLbl">--</b></div>
      <div class="rm-sub-row" id="rmTvRow">
        <span class="rm-row-lbl">Hisense</span>
        <div class="rm-seg">
          <button class="rm-dbtn" type="button" data-disp="tv_hdmi1">OptiPlex</button>
          <button class="rm-dbtn" type="button" data-disp="tv_hdmi2">Fire TV Cube</button>
          <button class="rm-dbtn" type="button" data-disp="tv_home">Hisense</button>
        </div>
      </div>
      <div class="rm-sub-row">
        <span class="rm-row-lbl">Denon Out</span>
        <div class="rm-seg">
          <button class="rm-dbtn" type="button" data-disp="monitor1">Main TV</button>
          <button class="rm-dbtn" type="button" data-disp="monitor2">Spin TV</button>
          <button class="rm-dbtn" type="button" data-disp="monitor_auto">Both</button>
        </div>
      </div>
      <div class="rm-wb-row" id="rmWbRow">
        <button class="rm-dbtn" type="button" data-disp="wallboard_on">📺 Wake / Relaunch</button>
        <button class="rm-dbtn" type="button" data-disp="wallboard_reload">↻ Reload</button>
        <button class="rm-dbtn" type="button" data-disp="wallboard_off">🌙 Sleep</button>
      </div>
    </section>

    <section class="rm-sec">
      <div class="rm-sec-h"><span>ENVIRONMENT</span><b id="rmEnvLbl">Lights</b></div>
      <div class="rm-env-row" id="rmEnvRow">
        <button class="rm-ebtn" id="rmLightBtn" type="button" data-light="toggle">💡 Gym Lights</button>
      </div>
      <div id="rmFansHost"></div>
    </section>`;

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
        btn.textContent = 'Tap: Standby';
      } else {
        btn.className = 'rm-pwr on';
        btn.textContent = `⏻ ON${a.input ? ` · ${a.input}` : ''}`;
      }
    } else {
      clearPwrArm();
      btn.className = 'rm-pwr standby';
      btn.textContent = '⏻ Power ON';
    }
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

    paintPower(st);
    if (!st) {
      q('rmSub').textContent = roomStore.loading ? 'Querying OptiPlex…' : (roomStore.error || 'Waiting for OptiPlex');
      return;
    }

    const a = st.audio;
    if (a.volumeMaxAbs != null && Number.isFinite(Number(a.volumeMaxAbs))) {
      curMaxAbs = Math.max(40, Math.min(98, Number(a.volumeMaxAbs)));
    }

    if (!a.ok) {
      q('rmSub').textContent = a.error || 'Denon unreachable';
      q('rmSurrLbl').textContent = '--';
    } else {
      const pTxt = a.power === 'ON' ? (a.activePreset ? a.activePreset.replace('_', ' ') : 'ON') : 'Standby';
      q('rmSub').textContent = `Denon ${pTxt}${a.surround ? ` · ${a.surround}` : ''}`;
      q('rmSurrLbl').textContent = a.surround || '--';
    }

    const actPreset = String(a.activePreset || '').toLowerCase();
    host.querySelectorAll<HTMLElement>('[data-preset]').forEach((b) => {
      b.classList.toggle('on', b.dataset.preset === actPreset);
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
    const tvLbl = tvInput === 'hdmi1' ? 'OptiPlex' : tvInput === 'hdmi2' ? 'Cube' : tvInput === 'home' ? 'Hisense' : '';
    const monLbl = hdmi === 'AUTO' ? 'Dual' : hdmi ? `Mon ${hdmi}` : '--';
    q('rmHdmiLbl').textContent = tvLbl ? `${tvLbl} · ${monLbl}` : (hdmi === 'AUTO' ? 'Dual' : hdmi ? `Monitor ${hdmi}` : '--');
    host.querySelectorAll<HTMLElement>('[data-disp]').forEach((b) => {
      const act = b.dataset.disp;
      const isHdmi =
        (act === 'monitor1' && hdmi === '1')
        || (act === 'monitor2' && hdmi === '2')
        || (act === 'monitor_auto' && hdmi === 'AUTO')
        || (act === 'tv_hdmi1' && tvInput === 'hdmi1')
        || (act === 'tv_hdmi2' && tvInput === 'hdmi2')
        || (act === 'tv_home' && tvInput === 'home');
      b.classList.toggle('on', isHdmi);
    });
    q('rmTvRow').hidden = st.displays?.mainTv?.available === false;
    q('rmWbRow').hidden = st.displays?.wallboard?.available === false;

    const light = st.lights?.[0];
    const lightBtn = q<HTMLButtonElement>('rmLightBtn');
    if (light) {
      lightBtn.disabled = !light.available;
      lightBtn.classList.toggle('on', light.on === true);
      lightBtn.textContent = light.on === true ? '💡 Gym Lights · ON' : light.on === false ? '💡 Gym Lights · OFF' : '💡 Gym Lights';
    }

    const fans = st.fans || [];
    const fansHost = q('rmFansHost');
    q('rmEnvLbl').textContent = fans.length ? 'Lights & Fans' : 'Lights';
    if (!fans.length) {
      fansHost.innerHTML = '';
    } else {
      fansHost.innerHTML = fans.map((f) => {
        if (f.type === 'levels' && f.levels?.length) {
          const curLvl = String(f.level || '');
          return `<div class="rm-fan-row">
            <span>🌀 ${esc(f.label)}</span>
            <div class="rm-fan-lvls">
              ${f.levels.map((lv) => `<button class="rm-dbtn${lv === curLvl ? ' on' : ''}" type="button" data-fan-id="${esc(f.id)}" data-fan-level="${esc(lv)}">${esc(lv)}</button>`).join('')}
            </div>
          </div>`;
        }
        const isOn = f.on === true;
        return `<div class="rm-env-row"><button class="rm-ebtn${isOn ? ' on' : ''}" type="button" data-fan-id="${esc(f.id)}" data-fan-next="${isOn ? 'off' : 'on'}">🌀 ${esc(f.label)} · ${isOn ? 'ON' : 'OFF'}</button></div>`;
      }).join('');
    }
  };

  host.addEventListener('click', (e) => {
    const t = e.target as HTMLElement;
    if (t.closest('#rmCloseBtn')) { sh.close(); return; }
    if (t.closest('#rmRetryBtn')) { void roomStore.refresh(true); return; }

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
        toast('Tap again within 3s for Standby');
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
        // Real AVR volume not synced yet — send relative step instead of guessing 60!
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
        | 'tv_hdmi1'
        | 'tv_hdmi2'
        | 'tv_home'
        | 'wallboard_on'
        | 'wallboard_off'
        | 'wallboard_reload';
      const prevHdmi = roomStore.state?.displays?.hdmiOut;
      const prevTvInput = roomStore.state?.displays?.mainTv?.input;
      if (act === 'monitor1' || act === 'monitor2' || act === 'monitor_auto') {
        if (roomStore.state?.displays) {
          roomStore.state.displays.hdmiOut = act === 'monitor1' ? '1' : act === 'monitor2' ? '2' : 'AUTO';
        }
        paint();
      } else if (act === 'tv_hdmi1' || act === 'tv_hdmi2' || act === 'tv_home') {
        if (roomStore.state?.displays?.mainTv) {
          roomStore.state.displays.mainTv.input = act === 'tv_hdmi1' ? 'hdmi1' : act === 'tv_hdmi2' ? 'hdmi2' : 'home';
        }
        paint();
      }
      const dispFallback: Partial<Record<typeof act, string>> = {
        wallboard_on: 'Wallboard waking / relaunching',
        wallboard_reload: 'Reloading wallboard',
        wallboard_off: 'Wallboard sleeping',
      };
      void roomStore.send({ domain: 'displays', action: act }).then((r) => {
        if (!r.ok && !r.room && roomStore.state?.displays) {
          if (prevHdmi !== undefined) roomStore.state.displays.hdmiOut = prevHdmi;
          if (roomStore.state.displays.mainTv && prevTvInput !== undefined) {
            roomStore.state.displays.mainTv.input = prevTvInput;
          }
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
    if (fBtn) {
      const fid = fBtn.dataset.fanId!;
      const lvl = fBtn.dataset.fanLevel;
      const nxt = fBtn.dataset.fanNext as 'on' | 'off' | undefined;
      void roomStore.send(
        lvl != null
          ? { domain: 'fans', action: 'level', id: fid, level: lvl }
          : { domain: 'fans', action: nxt || 'on', id: fid },
      ).then((r) => {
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
