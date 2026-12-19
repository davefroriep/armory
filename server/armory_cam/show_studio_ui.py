"""Armory Show Studio UI sidecar module (Phases 1–3).

Provides modular CSS, HTML fragments, and JS injected cleanly into Show Lab
(`armory_cam_server.py`) without bloating the main server file:
  - AI Show Architect toolbar (+ New Show / Clone / Blank)
  - Dynamic 3-screen "Plays On" routing bar (Wallboard | Spin | Hisense)
    with honest `HDMI 0ms` vs `Wi-Fi Sync` vs `Off` badges
  - Audio waveform `<canvas>` with BPM, beat/bar ticks, drop line & click-to-seek
  - 4-lane clickable cue timeline (Lights, RGB Bar, Fog/WS M0..M3, Speech)
    + inline Cue Inspector (edit, nudge, color picker, wsMode 0..3, save)
  - 1-line AI Tweak + Auto-FX in Post copilot strip
  - Flow Inbox drag-and-drop uploader & editable 4-act Veo prompt / single-act regen
"""

from __future__ import annotations

SHOW_STUDIO_CSS = """
  .studio-bar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between;background:#0c131f;border:1px solid #263952;border-radius:14px;padding:10px 12px;margin-bottom:12px}
  .studio-bar-title{font-size:13px;font-weight:900;color:#f8fafc;display:flex;align-items:center;gap:6px;flex-wrap:wrap}
  .studio-bar-acts{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
  .arch-drawer{background:#0a101b;border:1px solid #355070;border-radius:14px;padding:12px;margin-bottom:12px;display:none}
  .arch-drawer.open{display:block}
  .arch-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(175px,1fr));gap:8px;margin-bottom:8px}
  .rs-routing-bar{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin-bottom:10px}
  @media(max-width:740px){.rs-routing-bar{grid-template-columns:1fr;gap:6px}}
  .rs-route-box{background:#0f172a;border:1px solid #26374e;border-radius:10px;padding:6px 8px;display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:5px;min-width:0}
  .rs-route-box .lbl{font-size:10px;font-weight:800;color:#cbd5e1;letter-spacing:.04em;text-transform:uppercase;white-space:nowrap}
  .rs-route-box .ctrl{display:flex;align-items:center;gap:5px;min-width:0}
  .rs-route-box select{width:auto;min-width:96px;padding:3px 6px;font-size:11px;font-weight:700;border-radius:7px;background:#090d14;color:#f8fafc;border:1px solid #334155}
  .rs-sync-badge{font-size:9px;font-weight:800;letter-spacing:.04em;padding:2px 6px;border-radius:999px;text-transform:uppercase;white-space:nowrap;border:1px solid transparent}
  .rs-sync-badge.hdmi{background:rgba(16,185,129,.16);color:#6ee7b7;border-color:rgba(16,185,129,.45)}
  .rs-sync-badge.wifi{background:rgba(245,158,11,.16);color:#fcd34d;border-color:rgba(245,158,11,.45)}
  .rs-sync-badge.off{background:rgba(100,116,139,.18);color:#94a3b8;border-color:rgba(100,116,139,.35)}
  .rs-off-plate{position:absolute;inset:0;display:none;flex-direction:column;align-items:center;justify-content:center;background:#05070b;color:#475569;font-size:11px;font-weight:800;letter-spacing:.08em;text-transform:uppercase;z-index:5}
  .rs-wave-wrap{position:relative;margin-top:10px;background:#06090f;border:1px solid #1e293b;border-radius:10px;padding:4px;overflow:hidden}
  #rsWaveCanvas{display:block;width:100%;height:58px;cursor:pointer;touch-action:none}
  .rs-wave-badge{position:absolute;top:6px;left:8px;font-size:9px;font-weight:800;color:#fde68a;background:rgba(0,0,0,.65);border:1px solid rgba(250,204,21,.3);border-radius:999px;padding:1px 7px;pointer-events:none}
  .rs-lanes{display:flex;flex-direction:column;gap:4px;margin-top:8px}
  .rs-lane{display:grid;grid-template-columns:68px minmax(0,1fr);gap:6px;align-items:center;min-height:24px}
  .rs-lane-lbl{font-size:9px;font-weight:800;color:#94a3b8;text-transform:uppercase;letter-spacing:.04em;white-space:nowrap}
  .rs-lane-track{position:relative;height:24px;background:#070b12;border:1px solid #1e293b;border-radius:6px;overflow:hidden;cursor:crosshair}
  .rs-chip{position:absolute;top:2px;height:18px;min-width:12px;border-radius:4px;border:1px solid rgba(255,255,255,.35);padding:0 3px;font-size:8px;font-weight:900;line-height:16px;color:#05070b;cursor:pointer;white-space:nowrap;overflow:hidden;transform:translateX(-2px);z-index:2;max-width:74px;box-sizing:border-box}
  .rs-chip.sel{outline:2px solid #fff;z-index:5}
  .rs-chip.lt-on{background:#fef08a;color:#0f172a}
  .rs-chip.lt-scr{background:#475569;color:#f8fafc;border-style:dashed}
  .rs-chip.lt-off{background:#0f172a;color:#94a3b8;border-color:#475569}
  .rs-chip.fog{background:#22d3ee;color:#052e3a}
  .rs-chip.ws{background:#fb923c;color:#1f0a00}
  .rs-chip.sp{background:#a78bfa;color:#1e1b4b}
  .rs-cue-editor{display:none;flex-wrap:wrap;gap:6px;align-items:center;background:#0f172a;border:1px solid #38bdf8;border-radius:10px;padding:8px;margin-top:8px;font-size:11px}
  .rs-cue-editor.open{display:flex}
  .rs-cue-editor input[type=number],.rs-cue-editor select{width:auto;min-width:64px;padding:3px 6px;font-size:11px}
  .rs-cue-editor input[type=color]{width:34px;height:26px;padding:1px;border-radius:6px;border:1px solid #334155;background:#000;cursor:pointer}
  .rs-copilot{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:10px;padding-top:10px;border-top:1px solid #1e293b}
  .rs-copilot input[type=text]{flex:1;min-width:170px;padding:6px 10px;font-size:12px;border-radius:8px;background:#060a11;border:1px solid #334155;color:#f8fafc}
  .rs-studio-status{font-size:11px;color:#94a3b8;margin-top:6px;min-height:15px;overflow-wrap:anywhere}
  .rs-studio-status.ok{color:#6ee7b7}
  .rs-studio-status.warn{color:#fcd34d}
  .rs-studio-status.err{color:#fca5a5}
  .inb-dropzone{border:1.5px dashed #3b5978;border-radius:10px;padding:10px;background:#070c14;display:flex;flex-wrap:wrap;gap:6px;align-items:center;justify-content:space-between;font-size:11px;color:#94a3b8}
  .inb-dropzone.drag{border-color:#38bdf8;background:#0c1c2e;color:#e0f2fe}
  .veo-prompt-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:8px;margin-top:6px}
  .veo-prompt-card{background:#080d16;border:1px solid #223247;border-radius:8px;padding:7px;display:flex;flex-direction:column;gap:4px}
  .veo-prompt-card textarea{font-size:11px;line-height:1.35;min-height:66px;resize:vertical}
  .veo-prompt-head{display:flex;justify-content:space-between;align-items:center;gap:4px;font-size:10px;font-weight:800;color:#cbd5e1;text-transform:uppercase}
  /* Firmware parity: real fx.local wsMode 0..3 only (0=off, 1=solid, 2=comet, 3=strobe) */
  .rs-ws-bar.ws-m1 .rs-ws-dot{background:rgb(var(--ws-rgb));box-shadow:0 0 8px rgba(var(--ws-rgb),.85)}
  .rs-ws-bar.ws-m2 .rs-ws-dot{background:rgb(var(--ws-rgb));box-shadow:0 0 8px rgba(var(--ws-rgb),.85);animation:rsWsChase .9s linear infinite}
  .rs-ws-bar.ws-m2 .rs-ws-dot:nth-child(4n+1){animation-delay:0s}
  .rs-ws-bar.ws-m2 .rs-ws-dot:nth-child(4n+2){animation-delay:.22s}
  .rs-ws-bar.ws-m2 .rs-ws-dot:nth-child(4n+3){animation-delay:.44s}
  .rs-ws-bar.ws-m2 .rs-ws-dot:nth-child(4n){animation-delay:.66s}
  .rs-ws-bar.ws-m3 .rs-ws-dot{background:rgb(var(--ws-rgb));box-shadow:0 0 10px rgba(var(--ws-rgb),.95)}
  .rs-ws-bar.ws-m3{animation:rsWsStrobe .18s steps(2) infinite}
"""

SHOW_STUDIO_TOP_HTML = """
        <div class="studio-bar">
          <div class="studio-bar-title">
            <span>🎬 Armory Show Studio</span>
            <span class="pill ok">Pro Latest + Veo 3.1</span>
          </div>
          <div class="studio-bar-acts">
            <button class="btn sm ok" id="stOpenArchBtn" type="button">✨ + AI Show Architect</button>
            <button class="btn sm sec" id="stNewBlankBtn" type="button">＋ Blank Show</button>
            <button class="btn sm sec" id="stCloneCurBtn" type="button">📋 Clone Selected</button>
          </div>
        </div>
        <div id="rsArchitectDrawer" class="arch-drawer">
          <div style="font-size:13px;font-weight:900;color:#f8fafc;margin-bottom:8px">✨ AI Show Architect (0 Antigravity tokens — uses your Gemini API key)</div>
          <div class="arch-grid">
            <div><label>Guest Name</label><input id="archGuest" type="text" placeholder="e.g. Marcus"></div>
            <div><label>Theme / Vibe</label><input id="archVibe" type="text" placeholder="e.g. dark cyber emerald lightning"></div>
            <div><label>Song / Artist Hint (optional)</label><input id="archSong" type="text" placeholder="e.g. Enter Sandman"></div>
            <div><label>Drop Sec / Duration (s)</label>
              <div style="display:flex;gap:6px">
                <input id="archDrop" type="number" min="2" max="24" step="0.25" value="13.67" aria-label="Drop seconds">
                <input id="archDur" type="number" min="8" max="90" step="1" value="37" aria-label="Total duration seconds">
              </div>
            </div>
            <div><label>AI Brain</label>
              <label class="rs-fast" title="OFF = gemini-pro-latest (High Thinking, best quality). ON = gemini-flash-latest (instant, lower quality)." style="display:flex;align-items:center;gap:6px;font-size:12px;cursor:pointer"><input id="archFastToggle" type="checkbox" aria-label="Fast mode"> ⚡ Fast <span style="opacity:.65">(off = Pro High Thinking)</span></label>
            </div>
          </div>
          <div style="margin-bottom:8px">
            <label>Unified Multi-Screen Director Brief (optional — coordinates Main + Side/Companion monitors &amp; flashes)</label>
            <textarea id="archBrief" rows="2" placeholder="e.g. Main: spinning dark emerald tunnel -> smash-cut golden fireworks on drop -> ember fade. Side screens: matched dark emerald/gold glow with synced flashes."></textarea>
          </div>
          <div class="ctrl-row" style="margin-top:0;flex-wrap:wrap;gap:6px">
            <button class="btn sm ok" id="archGenBtn" type="button">✨ Generate &amp; Create Show</button>
            <button class="btn sm sec" id="archCloseBtn" type="button">Close</button>
            <span id="archStatus" style="font-size:11px;color:var(--mut)"></span>
          </div>
        </div>
"""

SHOW_STUDIO_ROUTING_HTML = """
          <div class="rs-routing-bar" id="rsRoutingBar">
            <div class="rs-route-box">
              <span class="lbl">Wallboard · .204</span>
              <span class="ctrl">
                <select id="rsRouteWallboard" aria-label="Wallboard role">
                  <option value="main">Main</option>
                  <option value="companion">Companion</option>
                  <option value="off">Off</option>
                </select>
                <span id="rsBadgeWallboard" class="rs-sync-badge wifi">Wi-Fi Sync</span>
              </span>
            </div>
            <div class="rs-route-box">
              <span class="lbl">Spin Bike · .220</span>
              <span class="ctrl">
                <select id="rsRouteSpin" aria-label="Spin Bike TV role">
                  <option value="main">Main</option>
                  <option value="companion">Companion</option>
                  <option value="off">Off</option>
                </select>
                <span id="rsBadgeSpin" class="rs-sync-badge hdmi">HDMI 0ms</span>
              </span>
            </div>
            <div class="rs-route-box">
              <span class="lbl">Hisense 43" · .230</span>
              <span class="ctrl">
                <select id="rsRouteHisense" aria-label="Hisense TV role">
                  <option value="main">Main</option>
                  <option value="companion">Companion</option>
                  <option value="off">Off</option>
                </select>
                <span id="rsBadgeHisense" class="rs-sync-badge wifi">Wi-Fi Sync</span>
              </span>
            </div>
          </div>
"""

SHOW_STUDIO_SCREENS_HTML = """
            <div id="rsScreensGrid" class="rs-screens">
              <div class="rs-screen-wrap" data-screen="wallboard">
                <div class="rs-screen-lbl"><span>Wallboard · .204</span><span class="role" id="rsRoleLblWallboard">Main · Left</span></div>
                <div class="rs-frame">
                  <video id="rsMainVid" playsinline preload="metadata"></video>
                  <div id="rsCompCanvasWallboard" class="rs-comp-canvas" style="display:none">
                    <video id="rsCompVidWallboard" playsinline muted loop preload="auto"></video>
                    <div class="rs-comp-ring"></div>
                    <div class="rs-comp-txt">
                      <div class="rs-comp-eye"></div>
                      <div class="rs-comp-head"></div>
                      <div class="rs-comp-foot"></div>
                    </div>
                  </div>
                  <div id="rsAudioPlateWallboard" class="rs-audio-plate"></div>
                  <div id="rsOffPlateWallboard" class="rs-off-plate">Screen Off</div>
                  <div id="rsFlashWallboard" class="rs-flash"></div>
                </div>
              </div>
              <div class="rs-screen-wrap" data-screen="spin">
                <div class="rs-screen-lbl"><span>Spin Bike TV · .220</span><span class="role" id="rsRoleLblSpin">Companion · Center</span></div>
                <div class="rs-frame">
                  <video id="rsSpinMainVid" playsinline muted preload="metadata" style="display:none"></video>
                  <div id="rsCompCanvas" class="rs-comp-canvas">
                    <video id="rsCompVid" playsinline muted loop preload="auto"></video>
                    <div class="rs-comp-ring"></div>
                    <div class="rs-comp-txt">
                      <div id="rsCompEye" class="rs-comp-eye"></div>
                      <div id="rsCompHead" class="rs-comp-head"></div>
                      <div id="rsCompFoot" class="rs-comp-foot"></div>
                    </div>
                  </div>
                  <div id="rsAudioPlateSpin" class="rs-audio-plate"></div>
                  <div id="rsOffPlateSpin" class="rs-off-plate">Screen Off</div>
                  <div id="rsFlashComp" class="rs-flash"></div>
                </div>
              </div>
              <div class="rs-screen-wrap" data-screen="hisense">
                <div class="rs-screen-lbl"><span>Hisense 43" · .230</span><span class="role" id="rsRoleLblHisense">Main · Right</span></div>
                <div class="rs-frame">
                  <video id="rsHisenseVid" playsinline muted preload="metadata"></video>
                  <div id="rsCompCanvasHisense" class="rs-comp-canvas" style="display:none">
                    <video id="rsCompVidHisense" playsinline muted loop preload="auto"></video>
                    <div class="rs-comp-ring"></div>
                    <div class="rs-comp-txt">
                      <div class="rs-comp-eye"></div>
                      <div class="rs-comp-head"></div>
                      <div class="rs-comp-foot"></div>
                    </div>
                  </div>
                  <div id="rsAudioPlateHisense" class="rs-audio-plate"></div>
                  <div id="rsOffPlateHisense" class="rs-off-plate">Screen Off</div>
                  <div id="rsFlashHisense" class="rs-flash"></div>
                </div>
              </div>
            </div>
"""

SHOW_STUDIO_TIMELINE_HTML = """
          <div class="rs-wave-wrap">
            <canvas id="rsWaveCanvas" width="960" height="58" aria-label="Show audio waveform"></canvas>
            <span id="rsWaveBadge" class="rs-wave-badge">BPM: --</span>
          </div>
          <div class="rs-lanes" id="rsTimelineLanes">
            <div class="rs-lane">
              <span class="rs-lane-lbl">💡 Lights</span>
              <div class="rs-lane-track" id="rsLaneLights" data-lane="lights" title="Double-click to stamp flash cue"></div>
            </div>
            <div class="rs-lane">
              <span class="rs-lane-lbl">🌈 RGB Bar</span>
              <div class="rs-lane-track" id="rsLaneRgb" data-lane="rgb" title="Double-click to stamp RGB cue"></div>
            </div>
            <div class="rs-lane">
              <span class="rs-lane-lbl">🌫 Fog / WS</span>
              <div class="rs-lane-track" id="rsLaneFogWs" data-lane="fogws" title="Double-click to stamp Fog/WS cue"></div>
            </div>
            <div class="rs-lane">
              <span class="rs-lane-lbl">🎙 Speech</span>
              <div class="rs-lane-track" id="rsLaneSpeech" data-lane="speech"></div>
            </div>
          </div>
          <div id="rsCueEditor" class="rs-cue-editor">
            <strong id="rsCueEdTitle" style="color:#38bdf8">Cue</strong>
            <select id="rsCueTarget" aria-label="Cue anchor target">
              <option value="intro">intro (0s)</option>
              <option value="video">video (drop+)</option>
            </select>
            <button class="btn sm sec" type="button" id="rsCueNudgeMinus">-0.25s</button>
            <input id="rsCueAt" type="number" step="0.05" min="0" max="300" aria-label="Cue time seconds">
            <button class="btn sm sec" type="button" id="rsCueNudgePlus">+0.25s</button>
            <label style="margin:0;display:inline-flex;align-items:center;gap:3px">Dur <input id="rsCueDur" type="number" step="0.05" min="0.1" max="15"></label>
            <span id="rsCueFlashOpts" style="display:inline-flex;gap:8px;align-items:center">
              <label style="margin:0;display:inline-flex;align-items:center;gap:3px"><input id="rsCueLightFl" type="checkbox" style="width:auto;margin:0"> House</label>
              <label style="margin:0;display:inline-flex;align-items:center;gap:3px"><input id="rsCueScrFl" type="checkbox" style="width:auto;margin:0"> Screen</label>
            </span>
            <span id="rsCueRgbOpts" style="display:inline-flex;gap:5px;align-items:center">
              <input id="rsCueColor" type="color" value="#ffc84e" aria-label="Cue RGB color">
            </span>
            <span id="rsCueWsOpts" style="display:inline-flex;gap:4px;align-items:center">
              <select id="rsCueWsMode" aria-label="WS2812E mode">
                <option value="0">M0 Off</option>
                <option value="1">M1 Solid</option>
                <option value="2">M2 Comet</option>
                <option value="3">M3 Strobe</option>
              </select>
            </span>
            <button class="btn sm ok" type="button" id="rsCueApplyBtn">Apply</button>
            <button class="btn sm danger" type="button" id="rsCueDelBtn">Delete</button>
            <button class="btn sm sec" type="button" id="rsCueCloseBtn">✕</button>
          </div>
          <div class="rs-copilot">
            <select id="rsStampType" style="width:auto;min-width:104px;font-size:11px" aria-label="New cue type">
              <option value="flash">Light Flash</option>
              <option value="rgb">RGB Bar</option>
              <option value="ws">WS Strip</option>
              <option value="fog">Fog Burst</option>
            </select>
            <button class="btn sm sec" id="rsStampBtn" type="button">＋ Stamp</button>
            <button class="btn sm ok" id="rsSaveCuesBtn" type="button">💾 Save Cues</button>
            <input id="rsAiTweakInput" type="text" placeholder="AI Tweak: e.g. 'flash every 4 bars, shift Act 2 LEDs to cyan'">
            <label class="rs-fast" title="OFF = gemini-pro-latest (High Thinking). ON = gemini-flash-latest (instant)." style="display:flex;align-items:center;gap:4px;font-size:11px;white-space:nowrap;cursor:pointer"><input id="rsFastToggle" type="checkbox" aria-label="Fast mode"> ⚡ Fast</label>
            <button class="btn sm" id="rsAiTweakBtn" type="button">✨ AI Tweak</button>
            <button class="btn sm sec" id="rsAutoFxBtn" type="button">🪄 Auto-FX in Post</button>
          </div>
          <div id="rsStudioStatus" class="rs-studio-status"></div>
"""

SHOW_STUDIO_JS = r"""
const _RS_WS_LABELS = ['OFF', 'M1 SOLID', 'M2 COMET', 'M3 STROBE'];
let _rsWaveData = null;
let _rsSelCueIdx = -1;
let _rsCuesDirty = false;
let _rsPendingCues = null;

function _rsRgbToHex(r, g, b) {
  const h = (n) => Math.max(0, Math.min(255, Math.round(Number(n) || 0))).toString(16).padStart(2, '0');
  return `#${h(r)}${h(g)}${h(b)}`;
}

function _rsHexToRgb(hex) {
  const m = /^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(String(hex || ''));
  if (!m) return [255, 200, 78];
  return [parseInt(m[1], 16), parseInt(m[2], 16), parseInt(m[3], 16)];
}

function _rsSetStudioStatus(msg, cls) {
  const el = $('rsStudioStatus');
  if (!el) return;
  el.textContent = msg || '';
  el.className = 'rs-studio-status' + (cls ? ' ' + cls : '');
}

function _rsGetRouting(spec) {
  const isJenna = spec && spec.id === 'jenna_walkin';
  const def = isJenna
    ? { wallboard: 'main', spin: 'companion', hisense: 'main' }
    : { wallboard: 'companion', spin: 'main', hisense: 'main' };
  const sr = (spec && spec.screenRouting) || {};
  const norm = (v, d) => (['main', 'companion', 'off'].includes(v) ? v : d);
  return {
    wallboard: norm(sr.wallboard, def.wallboard),
    spin: norm(sr.spin, def.spin),
    hisense: norm(sr.hisense, def.hisense),
  };
}

function _rsSyncRoutingUi(spec) {
  const rt = _rsGetRouting(spec);
  if ($('rsRouteWallboard')) $('rsRouteWallboard').value = rt.wallboard;
  if ($('rsRouteSpin')) $('rsRouteSpin').value = rt.spin;
  if ($('rsRouteHisense')) $('rsRouteHisense').value = rt.hisense;

  const setBadge = (id, text, cls) => {
    const el = $(id);
    if (!el) return;
    el.textContent = text;
    el.className = 'rs-sync-badge ' + cls;
  };
  setBadge('rsBadgeWallboard', rt.wallboard === 'off' ? 'Off' : 'Wi-Fi Sync', rt.wallboard === 'off' ? 'off' : 'wifi');
  setBadge('rsBadgeSpin', rt.spin === 'off' ? 'Off' : 'HDMI 0ms', rt.spin === 'off' ? 'off' : 'hdmi');
  const hHdmi = (rt.hisense === 'main' && rt.spin === 'main');
  setBadge(
    'rsBadgeHisense',
    rt.hisense === 'off' ? 'Off' : (hHdmi ? 'HDMI 0ms' : 'Wi-Fi Sync'),
    rt.hisense === 'off' ? 'off' : (hHdmi ? 'hdmi' : 'wifi')
  );

  const cap = (s) => s === 'main' ? 'Main' : (s === 'companion' ? 'Companion' : 'Off');
  if ($('rsRoleLblWallboard')) $('rsRoleLblWallboard').textContent = `${cap(rt.wallboard)} · Left`;
  if ($('rsRoleLblSpin')) $('rsRoleLblSpin').textContent = `${cap(rt.spin)} · Center`;
  if ($('rsRoleLblHisense')) $('rsRoleLblHisense').textContent = `${cap(rt.hisense)} · Right`;
}

function _rsApplyScreenRoutingMedia(spec) {
  if (!spec) return;
  const rt = _rsGetRouting(spec);
  _rsSyncRoutingUi(spec);
  const compSrc = (spec.companionReady && spec.companionUrl) ? `${spec.companionUrl}?t=${_rsState.ver || 1}` : '';
  const mainSrc = _rsState.isVideo ? `/api/shows/${encodeURIComponent(spec.id)}/show.mp4?t=${_rsState.ver || 1}` : '';
  const shortName = escHtml(String(spec.name || spec.id).split('·')[0].trim());

  const eyeTxt = spec.companionEyebrow || 'LIVE AT THE ARMORY';
  const headTxt = spec.companionHeadline || String(spec.name || spec.id).split('·')[0].replace(/Walk-In/i, '').trim().toUpperCase();
  const footTxt = spec.companionFooter || 'THE ARMORY';
  document.querySelectorAll('#rsScreensGrid .rs-comp-eye').forEach(el => { el.textContent = eyeTxt; });
  document.querySelectorAll('#rsScreensGrid .rs-comp-head').forEach(el => { el.textContent = headTxt; });
  document.querySelectorAll('#rsScreensGrid .rs-comp-foot').forEach(el => { el.textContent = footTxt; });

  // Pick single primary audio-bearing media element for master clock
  const masterId = _rsState.isVideo
    ? (rt.wallboard === 'main' ? 'rsMainVid' : (rt.spin === 'main' ? 'rsSpinMainVid' : (rt.hisense === 'main' ? 'rsHisenseVid' : 'rsMainVid')))
    : 'rsAudioOnly';
  _rsState.masterId = masterId;

  const slots = [
    { key: 'wallboard', role: rt.wallboard, vId: 'rsMainVid', cId: 'rsCompCanvasWallboard', cvId: 'rsCompVidWallboard', aId: 'rsAudioPlateWallboard', oId: 'rsOffPlateWallboard' },
    { key: 'spin',      role: rt.spin,      vId: 'rsSpinMainVid', cId: 'rsCompCanvas', cvId: 'rsCompVid', aId: 'rsAudioPlateSpin', oId: 'rsOffPlateSpin' },
    { key: 'hisense',   role: rt.hisense,   vId: 'rsHisenseVid', cId: 'rsCompCanvasHisense', cvId: 'rsCompVidHisense', aId: 'rsAudioPlateHisense', oId: 'rsOffPlateHisense' },
  ];

  slots.forEach(sl => {
    const v = $(sl.vId), cb = $(sl.cId), cv = $(sl.cvId), ap = $(sl.aId), op = $(sl.oId);
    if (op) op.style.display = (sl.role === 'off') ? 'flex' : 'none';
    if (sl.role === 'off') {
      if (v) { v.style.display = 'none'; try { v.pause(); } catch {} }
      if (cb) cb.style.display = 'none';
      if (cv) { try { cv.pause(); } catch {} }
      if (ap) ap.style.display = 'none';
      return;
    }
    if (sl.role === 'companion') {
      if (v) { v.style.display = 'none'; try { v.pause(); } catch {} }
      if (ap) ap.style.display = 'none';
      if (cb) cb.style.display = 'flex';
      if (cv) {
        if (compSrc) {
          if (cv.getAttribute('src') !== compSrc) { cv.src = compSrc; cv.load(); }
          cv.style.display = 'block';
        } else {
          try { cv.removeAttribute('src'); cv.load(); } catch {}
          cv.style.display = 'none';
        }
      }
      return;
    }
    // sl.role === 'main'
    if (cb) cb.style.display = 'none';
    if (cv) { try { cv.pause(); } catch {} }
    if (_rsState.isVideo && v) {
      if (ap) ap.style.display = 'none';
      v.muted = (sl.vId !== masterId);
      v.volume = v.muted ? 0 : 1;
      v.style.display = 'block';
      if (v.getAttribute('src') !== mainSrc) {
        v.src = mainSrc;
        v.load();
      }
    } else {
      if (v) { v.style.display = 'none'; try { v.pause(); v.removeAttribute('src'); v.load(); } catch {} }
      if (ap) {
        ap.style.display = 'flex';
        ap.innerHTML = `<div>${shortName}<div style="font-size:10px;color:#94a3b8;margin-top:4px">${sl.key === 'spin' ? 'Denon Dual HDMI Audio' : 'Audio-only cue (lights + fog)'}</div></div>`;
      }
    }
  });
}

async function _rsSaveRoutingChange() {
  const spec = _rsState.spec;
  if (!spec) return;
  const routing = {
    wallboard: $('rsRouteWallboard') ? $('rsRouteWallboard').value : 'main',
    spin: $('rsRouteSpin') ? $('rsRouteSpin').value : 'companion',
    hisense: $('rsRouteHisense') ? $('rsRouteHisense').value : 'main',
  };
  spec.screenRouting = routing;
  _rsApplyScreenRoutingMedia(spec);
  _rsSetStudioStatus(`Saving screen routing (${routing.wallboard} | ${routing.spin} | ${routing.hisense})…`, '');
  try {
    const r = await fetch(`/api/shows/${encodeURIComponent(spec.id)}/config`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ screenRouting: routing, rebuild: false }),
    }).then(x => x.json());
    if (r && r.ok) {
      _rsSetStudioStatus(`Saved Plays On: Wallboard=${routing.wallboard} · Spin=${routing.spin} · Hisense=${routing.hisense}`, 'ok');
    } else {
      _rsSetStudioStatus(`Routing save failed: ${(r && r.error) || 'error'}`, 'err');
    }
  } catch (e) {
    _rsSetStudioStatus(`Routing save error: ${e}`, 'err');
  }
}

async function _rsLoadWaveform(showId) {
  _rsWaveData = null;
  if ($('rsWaveBadge')) $('rsWaveBadge').textContent = 'BPM: …';
  try {
    const d = await fetch(`/api/shows/${encodeURIComponent(showId)}/waveform`).then(x => x.json());
    if (d && d.ok && _rsState.showId === showId) {
      _rsWaveData = d;
      if ($('rsWaveBadge')) $('rsWaveBadge').textContent = `BPM: ${d.bpm} · Drop: ${Number(d.dropSec || 0).toFixed(2)}s`;
      _rsDrawWaveform(_rsActiveMedia() ? (_rsActiveMedia().currentTime || 0) : 0);
    } else if ($('rsWaveBadge')) {
      $('rsWaveBadge').textContent = 'BPM: n/a';
    }
  } catch {
    if ($('rsWaveBadge')) $('rsWaveBadge').textContent = 'BPM: n/a';
  }
}

function _rsDrawWaveform(tSec) {
  const cv = $('rsWaveCanvas');
  const tl = _rsState.tl;
  if (!cv) return;
  const ctx = cv.getContext('2d');
  if (!ctx) return;
  const w = cv.width, h = cv.height;
  ctx.clearRect(0, 0, w, h);
  ctx.fillStyle = '#06090f';
  ctx.fillRect(0, 0, w, h);
  const dur = Math.max(1, (tl && tl.dur) || (_rsWaveData && _rsWaveData.durationSec) || 37);

  if (_rsWaveData && Array.isArray(_rsWaveData.peaks) && _rsWaveData.peaks.length) {
    const pks = _rsWaveData.peaks;
    const bw = w / pks.length;
    const mid = h / 2;
    pks.forEach((p, i) => {
      const x = i * bw;
      const frac = i / pks.length;
      const isPostDrop = (frac * dur) >= ((tl && tl.dropSec) || 0);
      const bh = Math.max(2, p * (h - 10));
      ctx.fillStyle = isPostDrop ? 'rgba(242,198,104,0.72)' : 'rgba(147,51,234,0.68)';
      ctx.fillRect(x, mid - bh / 2, Math.max(1, bw - 1), bh);
    });
    // Bar ticks
    if (Array.isArray(_rsWaveData.bars)) {
      ctx.strokeStyle = 'rgba(255,255,255,0.16)';
      ctx.lineWidth = 1;
      _rsWaveData.bars.forEach(bt => {
        const bx = (bt / dur) * w;
        ctx.beginPath(); ctx.moveTo(bx, 0); ctx.lineTo(bx, h); ctx.stroke();
      });
    }
  } else {
    ctx.strokeStyle = '#1e293b';
    ctx.beginPath(); ctx.moveTo(0, h / 2); ctx.lineTo(w, h / 2); ctx.stroke();
  }

  // Drop line
  if (tl && tl.dropSec > 0.2 && tl.dropSec < dur) {
    const dx = (tl.dropSec / dur) * w;
    ctx.strokeStyle = '#facc15';
    ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(dx, 0); ctx.lineTo(dx, h); ctx.stroke();
  }
  // Playhead
  const px = Math.max(0, Math.min(w, ((tSec || 0) / dur) * w));
  ctx.strokeStyle = '#ffffff';
  ctx.lineWidth = 2;
  ctx.beginPath(); ctx.moveTo(px, 0); ctx.lineTo(px, h); ctx.stroke();
}

function _rsCueAbsTime(fc, dropSec) {
  const base = Number(fc.atSec || 0);
  return fc.target === 'intro' ? base : (dropSec + base);
}

function _rsActiveCuesList() {
  if (_rsPendingCues) return _rsPendingCues;
  const spec = _rsState.spec;
  return (spec && Array.isArray(spec.fxCues)) ? spec.fxCues : [];
}

function _rsRenderCueLanes() {
  const spec = _rsState.spec;
  const tl = _rsState.tl;
  if (!spec || !tl) return;
  const lL = $('rsLaneLights'), lR = $('rsLaneRgb'), lF = $('rsLaneFogWs'), lS = $('rsLaneSpeech');
  if (!lL || !lR || !lF || !lS) return;
  lL.innerHTML = ''; lR.innerHTML = ''; lF.innerHTML = ''; lS.innerHTML = '';
  const dur = Math.max(1, tl.dur);
  const drop = Number(tl.dropSec || 0);
  const pct = (t) => `${Math.max(0, Math.min(97, (t / dur) * 100)).toFixed(2)}%`;

  const cues = _rsActiveCuesList();
  cues.forEach((fc, idx) => {
    const tAbs = _rsCueAbsTime(fc, drop);
    const chip = document.createElement('button');
    chip.type = 'button';
    chip.className = 'rs-chip' + (idx === _rsSelCueIdx ? ' sel' : '');
    chip.style.left = pct(tAbs);
    chip.title = `${fc.id || fc.type} @ ${tAbs.toFixed(2)}s (${fc.target} ${fc.atSec}s)`;
    chip.onclick = (e) => { e.stopPropagation(); _rsOpenCueEditor(idx); seekRoomSim(tAbs); };

    if (fc.type === 'flash') {
      chip.classList.add(fc.lightFlash === false ? 'lt-scr' : 'lt-on');
      chip.textContent = fc.lightFlash === false ? 'SCR' : 'FL';
      lL.appendChild(chip);
    } else if (fc.type === 'lights_on' || fc.type === 'lights_off') {
      chip.classList.add(fc.type === 'lights_on' ? 'lt-on' : 'lt-off');
      chip.textContent = fc.type === 'lights_on' ? 'ON' : 'OFF';
      lL.appendChild(chip);
    } else if (fc.type === 'rgb') {
      const hex = _rsRgbToHex(fc.r, fc.g, fc.b);
      chip.style.background = hex;
      chip.style.color = ((Number(fc.r || 0) * 0.299 + Number(fc.g || 0) * 0.587 + Number(fc.b || 0) * 0.114) > 135) ? '#05070b' : '#f8fafc';
      chip.textContent = 'RGB';
      lR.appendChild(chip);
    } else if (fc.type === 'fog') {
      chip.classList.add('fog');
      chip.textContent = `FOG ${Number(fc.durationSec || 2).toFixed(1)}s`;
      lF.appendChild(chip);
    } else if (fc.type === 'ws') {
      chip.classList.add('ws');
      const m = Math.max(0, Math.min(3, Number(fc.wsMode || 0)));
      chip.textContent = `M${m}`;
      lF.appendChild(chip);
    }
  });

  const sp = Array.isArray(spec.speechCueTimings) && spec.speechCueTimings.length ? spec.speechCueTimings : (Array.isArray(spec.speechCues) ? spec.speechCues : []);
  sp.forEach(sc => {
    const tAbs = sc.showAtSec != null ? Number(sc.showAtSec) : (sc.target === 'intro' ? Number(sc.atSec || 0) : (drop + Number(sc.atSec || 0)));
    const chip = document.createElement('span');
    chip.className = 'rs-chip sp';
    chip.style.left = pct(tAbs);
    chip.textContent = String(sc.text || 'VOX').slice(0, 10);
    chip.title = `${sc.text || ''} @ ${tAbs.toFixed(2)}s`;
    lS.appendChild(chip);
  });
}

function _rsOpenCueEditor(idx) {
  const cues = _rsActiveCuesList();
  const fc = cues[idx];
  const ed = $('rsCueEditor');
  if (!fc || !ed) return;
  _rsSelCueIdx = idx;
  ed.classList.add('open');
  $('rsCueEdTitle').textContent = `${String(fc.type).toUpperCase()} (${fc.id || idx})`;
  $('rsCueTarget').value = fc.target === 'intro' ? 'intro' : 'video';
  $('rsCueAt').value = Number(fc.atSec || 0).toFixed(2);
  $('rsCueDur').value = Number(fc.durationSec || 0.24).toFixed(2);
  $('rsCueFlashOpts').style.display = fc.type === 'flash' ? 'inline-flex' : 'none';
  $('rsCueLightFl').checked = fc.lightFlash !== false;
  $('rsCueScrFl').checked = fc.screenFlash !== false;
  $('rsCueRgbOpts').style.display = (fc.type === 'rgb' || fc.type === 'ws') ? 'inline-flex' : 'none';
  $('rsCueColor').value = _rsRgbToHex(fc.r || 0, fc.g || 0, fc.b || 0);
  $('rsCueWsOpts').style.display = fc.type === 'ws' ? 'inline-flex' : 'none';
  $('rsCueWsMode').value = String(Math.max(0, Math.min(3, Number(fc.wsMode || 0))));
  _rsRenderCueLanes();
}

function _rsCommitPendingCuesLocal() {
  if (!_rsState.spec || !_rsPendingCues) return;
  _rsState.spec.fxCues = _rsPendingCues;
  _rsState.tl = _rsBuildTimeline(_rsState.spec);
  _rsRenderMarkers(_rsState.tl);
  _rsRenderCueLanes();
  const m = _rsActiveMedia();
  evaluateRoomSimAt(m ? (m.currentTime || 0) : 0);
}

async function _rsSaveCuesToServer() {
  const spec = _rsState.spec;
  if (!spec) return;
  const cues = _rsActiveCuesList();
  _rsSetStudioStatus('Saving FX cues (no video re-bake needed)…', '');
  try {
    const r = await fetch(`/api/shows/${encodeURIComponent(spec.id)}/config`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ fxCues: cues, rebuild: false }),
    }).then(x => x.json());
    if (r && r.ok) {
      _rsCuesDirty = false;
      _rsPendingCues = null;
      spec.fxCues = (r.show && r.show.fxCues) || cues;
      _rsState.tl = _rsBuildTimeline(spec);
      _rsRenderMarkers(_rsState.tl);
      _rsRenderCueLanes();
      _rsSetStudioStatus(`Saved ${spec.fxCues.length} cues for ${spec.id}.`, 'ok');
    } else {
      _rsSetStudioStatus(`Save failed: ${(r && r.error) || 'error'}`, 'err');
    }
  } catch (e) {
    _rsSetStudioStatus(`Save error: ${e}`, 'err');
  }
}

function _rsStampCueAtCurrent(typeOverride) {
  const spec = _rsState.spec;
  const tl = _rsState.tl;
  if (!spec || !tl) return;
  const m = _rsActiveMedia();
  const tAbs = m ? (m.currentTime || 0) : 0;
  const drop = Number(tl.dropSec || 0);
  const ftype = typeOverride || ($('rsStampType') ? $('rsStampType').value : 'flash');
  const target = (drop > 0.2 && tAbs < drop) ? 'intro' : 'video';
  const atSec = Math.max(0, Number((target === 'intro' ? tAbs : (tAbs - drop)).toFixed(2)));
  const entry = {
    id: `c_${ftype}_${Date.now().toString(36).slice(-4)}`,
    target,
    atSec,
    type: ftype,
    count: 1,
    durationSec: ftype === 'fog' ? 2.0 : (ftype === 'flash' ? 0.24 : 0.2),
    offSec: 0.14,
    endOn: false,
    lightFlash: ftype === 'flash' && target === 'video',
    screenFlash: true,
    zone: 'all',
  };
  if (ftype === 'rgb') { entry.r = 255; entry.g = 200; entry.b = 78; }
  if (ftype === 'ws') { entry.wsMode = 2; entry.r = 255; entry.g = 190; entry.b = 65; }
  _rsPendingCues = JSON.parse(JSON.stringify(_rsActiveCuesList()));
  _rsPendingCues.push(entry);
  _rsCuesDirty = true;
  _rsCommitPendingCuesLocal();
  _rsOpenCueEditor(_rsPendingCues.length - 1);
  _rsSetStudioStatus(`Stamped ${ftype.toUpperCase()} at ${tAbs.toFixed(2)}s — click Save Cues to persist.`, 'warn');
}

function _rsWireStudioControlsOnce() {
  if (window._rsStudioWired) return;
  window._rsStudioWired = true;

  ['rsRouteWallboard', 'rsRouteSpin', 'rsRouteHisense'].forEach(id => {
    const el = $(id);
    if (el) el.onchange = () => _rsSaveRoutingChange();
  });

  const wc = $('rsWaveCanvas');
  if (wc) {
    wc.addEventListener('click', (e) => {
      const rect = wc.getBoundingClientRect();
      const frac = Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(1, rect.width)));
      seekRoomSim(frac * (_rsState.dur || 37));
    });
  }

  document.querySelectorAll('#rsTimelineLanes .rs-lane-track').forEach(tr => {
    tr.addEventListener('dblclick', (e) => {
      const lane = tr.getAttribute('data-lane');
      if (lane === 'speech') return;
      const rect = tr.getBoundingClientRect();
      const frac = Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(1, rect.width)));
      seekRoomSim(frac * (_rsState.dur || 37));
      _rsStampCueAtCurrent(lane === 'lights' ? 'flash' : (lane === 'rgb' ? 'rgb' : 'fog'));
    });
  });

  if ($('rsStampBtn')) $('rsStampBtn').onclick = () => _rsStampCueAtCurrent(null);
  if ($('rsSaveCuesBtn')) $('rsSaveCuesBtn').onclick = () => _rsSaveCuesToServer();
  if ($('rsCueCloseBtn')) $('rsCueCloseBtn').onclick = () => { _rsSelCueIdx = -1; $('rsCueEditor').classList.remove('open'); _rsRenderCueLanes(); };
  if ($('rsCueNudgeMinus')) $('rsCueNudgeMinus').onclick = () => { $('rsCueAt').value = Math.max(0, Number($('rsCueAt').value || 0) - 0.25).toFixed(2); };
  if ($('rsCueNudgePlus')) $('rsCueNudgePlus').onclick = () => { $('rsCueAt').value = (Number($('rsCueAt').value || 0) + 0.25).toFixed(2); };
  if ($('rsCueApplyBtn')) $('rsCueApplyBtn').onclick = () => {
    if (_rsSelCueIdx < 0) return;
    _rsPendingCues = JSON.parse(JSON.stringify(_rsActiveCuesList()));
    const fc = _rsPendingCues[_rsSelCueIdx];
    if (!fc) return;
    fc.target = $('rsCueTarget').value;
    fc.atSec = Math.max(0, Number($('rsCueAt').value || 0));
    fc.durationSec = Math.max(0.1, Math.min(15, Number($('rsCueDur').value || 0.24)));
    if (fc.type === 'flash') {
      fc.lightFlash = $('rsCueLightFl').checked;
      fc.screenFlash = $('rsCueScrFl').checked;
    }
    if (fc.type === 'rgb' || fc.type === 'ws') {
      const [r, g, b] = _rsHexToRgb($('rsCueColor').value);
      fc.r = r; fc.g = g; fc.b = b;
    }
    if (fc.type === 'ws') fc.wsMode = Math.max(0, Math.min(3, Number($('rsCueWsMode').value || 0)));
    _rsCuesDirty = true;
    _rsCommitPendingCuesLocal();
    _rsSetStudioStatus('Cue updated locally — click Save Cues to persist.', 'warn');
  };
  if ($('rsCueDelBtn')) $('rsCueDelBtn').onclick = () => {
    if (_rsSelCueIdx < 0) return;
    _rsPendingCues = JSON.parse(JSON.stringify(_rsActiveCuesList()));
    _rsPendingCues.splice(_rsSelCueIdx, 1);
    _rsSelCueIdx = -1;
    $('rsCueEditor').classList.remove('open');
    _rsCuesDirty = true;
    _rsCommitPendingCuesLocal();
    _rsSetStudioStatus('Cue deleted locally — click Save Cues to persist.', 'warn');
  };

  function _rsModelLabel(fast) { return fast ? 'Flash Latest (Fast)' : 'Pro Latest (High Thinking)'; }
  function _rsStartTimer(setter, label) {
    const t0 = Date.now();
    const tick = () => setter(`${label}… ${Math.round((Date.now() - t0) / 1000)}s`);
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }

  if ($('rsAiTweakBtn')) $('rsAiTweakBtn').onclick = async () => {
    const spec = _rsState.spec;
    const inst = ($('rsAiTweakInput') ? $('rsAiTweakInput').value : '').trim();
    if (!spec) return;
    if (!inst) { _rsSetStudioStatus('Type a 1-line tweak instruction first.', 'warn'); return; }
    const fast = !!($('rsFastToggle') && $('rsFastToggle').checked);
    $('rsAiTweakBtn').disabled = true;
    const stopT = _rsStartTimer(m => _rsSetStudioStatus(m, ''), `Updating cues via ${_rsModelLabel(fast)}`);
    try {
      const r = await fetch(`/api/shows/${encodeURIComponent(spec.id)}/ai-tweak`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ instruction: inst, fast, apply: true }),
      }).then(x => x.json());
      if (r && r.ok && r.show) {
        _rsPendingCues = null; _rsCuesDirty = false;
        Object.assign(spec, r.show);
        _rsState.tl = _rsBuildTimeline(spec);
        _rsApplyScreenRoutingMedia(spec);
        _rsRenderMarkers(_rsState.tl);
        _rsRenderCueLanes();
        const w = (r.warnings && r.warnings.length) ? ` (${r.warnings.length} guardrail adjustments)` : '';
        _rsSetStudioStatus(`✨ ${r.summary || 'Updated cues.'}${w}`, 'ok');
        if ($('rsAiTweakInput')) $('rsAiTweakInput').value = '';
      } else {
        _rsSetStudioStatus(`✗ ${(r && r.error) || 'AI Tweak failed'}`, 'err');
      }
    } catch (e) {
      _rsSetStudioStatus(`✗ AI Tweak error: ${e}`, 'err');
    } finally {
      stopT();
      $('rsAiTweakBtn').disabled = false;
    }
  };

  if ($('rsAutoFxBtn')) $('rsAutoFxBtn').onclick = async () => {
    const spec = _rsState.spec;
    if (!spec) return;
    const fast = !!($('rsFastToggle') && $('rsFastToggle').checked);
    $('rsAutoFxBtn').disabled = true;
    const stopT = _rsStartTimer(m => _rsSetStudioStatus(m, ''), `Watching show video via ${_rsModelLabel(fast)}`);
    try {
      const r = await fetch(`/api/shows/${encodeURIComponent(spec.id)}/auto-fx`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ fast, apply: true }),
      }).then(x => x.json());
      if (r && r.ok && r.show) {
        _rsPendingCues = null; _rsCuesDirty = false;
        Object.assign(spec, r.show);
        _rsState.tl = _rsBuildTimeline(spec);
        _rsRenderMarkers(_rsState.tl);
        _rsRenderCueLanes();
        const w = (r.warnings && r.warnings.length) ? ` (${r.warnings.length} guardrail clamps)` : '';
        _rsSetStudioStatus(`🪄 ${r.summary || 'Auto-FX complete.'}${w}`, 'ok');
      } else {
        _rsSetStudioStatus(`✗ ${(r && r.error) || 'Auto-FX failed'}`, 'err');
      }
    } catch (e) {
      _rsSetStudioStatus(`✗ Auto-FX error: ${e}`, 'err');
    } finally {
      stopT();
      $('rsAutoFxBtn').disabled = false;
    }
  };

  // Top Studio Bar buttons
  if ($('stOpenArchBtn')) $('stOpenArchBtn').onclick = () => $('rsArchitectDrawer').classList.toggle('open');
  if ($('archCloseBtn')) $('archCloseBtn').onclick = () => $('rsArchitectDrawer').classList.remove('open');
  if ($('stNewBlankBtn')) $('stNewBlankBtn').onclick = async () => {
    const nm = prompt('New show name (e.g. Alex Walk-In · Cyber Green):');
    if (!nm || !nm.trim()) return;
    const r = await fetch('/api/shows', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: nm.trim(), threeScreenVideo: true }),
    }).then(x => x.json());
    if (r && r.ok && r.show) {
      await loadShows();
      loadRoomSim(r.show.id, false);
      _rsSetStudioStatus(`Created blank show: ${r.show.id}`, 'ok');
    } else {
      _rsSetStudioStatus(`✗ ${(r && r.error) || 'Create failed'}`, 'err');
    }
  };
  if ($('stCloneCurBtn')) $('stCloneCurBtn').onclick = async () => {
    const cur = _rsState.showId;
    if (!cur) return;
    const r = await fetch(`/api/shows/${encodeURIComponent(cur)}/clone`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
    }).then(x => x.json());
    if (r && r.ok && r.show) {
      await loadShows();
      loadRoomSim(r.show.id, false);
      _rsSetStudioStatus(`Cloned ${cur} → ${r.show.id}`, 'ok');
    } else {
      _rsSetStudioStatus(`✗ ${(r && r.error) || 'Clone failed'}`, 'err');
    }
  };
  if ($('archGenBtn')) $('archGenBtn').onclick = async () => {
    const guest = ($('archGuest').value || '').trim();
    if (!guest) { $('archStatus').textContent = 'Enter a guest name first.'; return; }
    const archFast = !!($('archFastToggle') && $('archFastToggle').checked);
    $('archGenBtn').disabled = true;
    const stopT = _rsStartTimer(m => { $('archStatus').textContent = m; }, `Designing multi-screen show via ${_rsModelLabel(archFast)}`);
    try {
      const r = await fetch('/api/shows/ai-architect', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          guestName: guest,
          vibe: ($('archVibe').value || '').trim(),
          songHint: ($('archSong').value || '').trim(),
          directorBrief: ($('archBrief') ? $('archBrief').value : '').trim(),
          fast: archFast,
          dropSec: Number($('archDrop').value || 13.67),
          durationSec: Number($('archDur').value || 37),
          createNow: true,
        }),
      }).then(x => x.json());
      if (r && r.ok && r.show) {
        $('archStatus').textContent = `✓ Created ${r.show.id}! ${r.summary || ''}`;
        $('rsArchitectDrawer').classList.remove('open');
        await loadShows();
        loadRoomSim(r.show.id, false);
        _rsSetStudioStatus(`✨ Created ${r.show.name} — ready for Veo/Flow clips!`, 'ok');
      } else {
        $('archStatus').textContent = `✗ ${(r && r.error) || 'Architect failed'}`;
      }
    } catch (e) {
      $('archStatus').textContent = `✗ ${e}`;
    } finally {
      stopT();
      $('archGenBtn').disabled = false;
    }
  };
}

async function uploadShowInboxFile(showId, file, roleSelId) {
  if (!file) return;
  const role = ($(roleSelId) && $(roleSelId).value) || 'auto';
  const out = $('shBakeOut_' + showId);
  if (out) out.textContent = `Uploading ${file.name} (${role})…`;
  const fd = new FormData();
  fd.append('file', file);
  fd.append('role', role);
  try {
    const r = await fetch(`/api/shows/${encodeURIComponent(showId)}/inbox/upload`, { method: 'POST', body: fd }).then(x => x.json());
    if (r && r.ok) {
      if (out) out.textContent = `✓ Uploaded ${r.savedFile}` + (r.inbox && r.inbox.singleVideoMode ? ' (Single-Video Continuous Mode)' : '');
      scanShowInbox(showId);
    } else if (out) {
      out.textContent = `✗ ${(r && r.error) || 'Upload failed'}`;
    }
  } catch (e) {
    if (out) out.textContent = `✗ Upload error: ${e}`;
  }
}

function handleInboxDrop(ev, showId, roleSelId) {
  ev.preventDefault();
  ev.currentTarget.classList.remove('drag');
  const f = ev.dataTransfer && ev.dataTransfer.files && ev.dataTransfer.files[0];
  if (f) uploadShowInboxFile(showId, f, roleSelId);
}

async function saveVeoPrompts(showId) {
  const prompts = {};
  ['act1', 'act2', 'act3', 'companion'].forEach(r => {
    const el = $(`shVeoP_${showId}_${r}`);
    if (el && el.value.trim()) prompts[r] = el.value.trim();
  });
  const out = $('shBakeOut_' + showId);
  const res = await fetch(`/api/shows/${encodeURIComponent(showId)}/config`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ veoPrompts: prompts, rebuild: false }),
  }).then(x => x.json());
  if (out) out.textContent = (res && res.ok) ? '✓ Saved Veo/Flow prompts.' : `✗ ${(res && res.error) || 'Save failed'}`;
}

async function regenSingleVeoAct(showId, role, btn) {
  const eng = ($('shVidEng_' + showId) && $('shVidEng_' + showId).value) || 'auto';
  const resVal = ($('shVidRes_' + showId) && $('shVidRes_' + showId).value) || (role === 'companion' ? '720p' : '1080p');
  const prompts = {};
  const el = $(`shVeoP_${showId}_${role}`);
  if (el && el.value.trim()) prompts[role] = el.value.trim();
  const out = $('shBakeOut_' + showId);
  if (btn) btn.disabled = true;
  if (out) out.textContent = `Regenerating ${role} via ${eng} (${resVal})…`;
  try {
    const r = await fetch(`/api/shows/${encodeURIComponent(showId)}/inbox/generate`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ engine: eng, resolution: resVal, only: [role], prompts, overwrite: true, autoBake: false }),
    }).then(x => x.json());
    if (out) out.textContent = (r && r.ok) ? `✓ Started ${role} regen job (${eng} @ ${resVal}).` : `✗ ${(r && r.error) || 'Regen failed'}`;
  } catch (e) {
    if (out) out.textContent = `✗ ${e}`;
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function applyCompanionFromLib(showId) {
  const sel = $('shCompLib_' + showId);
  const fname = sel ? sel.value : '';
  const out = $('shBakeOut_' + showId);
  if (!fname) { if (out) out.textContent = 'Select a companion clip from the library first.'; return; }
  if (out) out.textContent = `Applying ${fname}…`;
  try {
    const r = await fetch(`/api/shows/${encodeURIComponent(showId)}/companion/apply`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ filename: fname }),
    }).then(x => x.json());
    if (r && r.ok) {
      if (out) out.textContent = `✓ Applied reusable companion: ${fname}`;
      await loadShows();
      if (_rsState.showId === showId) loadRoomSim(showId, false);
    } else if (out) {
      out.textContent = `✗ ${(r && r.error) || 'Apply failed'}`;
    }
  } catch (e) {
    if (out) out.textContent = `✗ ${e}`;
  }
}

function copyVeoPrompt(showId, role) {
  const el = $(`shVeoP_${showId}_${role}`);
  if (!el) return;
  navigator.clipboard && navigator.clipboard.writeText(el.value || '');
  const out = $('shBakeOut_' + showId);
  if (out) out.textContent = `Copied ${role} prompt for Google Flow.`;
}
"""
