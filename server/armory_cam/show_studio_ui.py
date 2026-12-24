"""Armory Show Studio UI sidecar module.

Provides modular CSS, HTML fragments, and JS injected cleanly into Show Lab
(`armory_cam_server.py`) without bloating the main server file:
  - AI Show Architect toolbar (+ New Show / Clone / Blank)
  - Dynamic 3-screen "Plays On" routing bar (Wallboard | Spin | Hisense)
    with honest `HDMI 0ms` vs `Wi-Fi Sync` vs `Off` badges
  - "Main video" status strip (what the preview MP4 was built from + stale warning)
  - Audio waveform `<canvas>` with BPM, beat/bar ticks, drop line & click-to-seek
  - 4-lane clickable cue timeline (Lights, RGB Bar, Fog/WS M0..M3, Speech)
    + inline Cue Inspector (edit, nudge, color picker, wsMode 0..3, save)
  - 1-line AI Tweak + Auto-FX in Post copilot strip
  - Single Show Editor (Video / Voice / Settings tabs) bound to the show selected in
    the Room Preview, plus the compact show library list (`renderShows`)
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
  .rs-copilot{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:10px;padding-top:10px;border-top:1px solid #1e293b}
  .rs-copilot-cues,.rs-copilot-ai{display:flex;flex-wrap:wrap;gap:6px;align-items:center;min-width:0}
  .rs-copilot-ai{flex:1 1 280px}
  .rs-copilot input[type=text]{flex:1 1 200px;min-width:0;padding:6px 10px;font-size:12px;border-radius:8px;background:#060a11;border:1px solid #334155;color:#f8fafc}
  .rs-fast{background:#0f172a;border:1px solid #26374e;border-radius:8px;padding:4px 8px;font-size:11px;font-weight:700;color:#e2e8f0;display:inline-flex;align-items:center;gap:4px;white-space:nowrap;cursor:pointer;margin:0}
  .rs-fast input{width:auto;margin:0}
  @media(max-width:520px){.rs-copilot-cues,.rs-copilot-ai{width:100%}.rs-copilot input[type=text]{flex:1 1 100%}.rs-title{width:100%;min-width:0;max-width:100%;flex-wrap:wrap}#rsShowSelect{width:100%!important;min-width:0!important;max-width:100%!important}}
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
  /* Main-video status strip + single Show Editor + compact show library */
  .st-vstatus{font-size:12px;color:#cbd5e1;background:#0b1220;border:1px solid #22344d;border-radius:10px;padding:7px 10px;margin-bottom:10px;line-height:1.45;overflow-wrap:anywhere}
  .st-vstatus.stale{border-color:rgba(245,158,11,.6);background:rgba(245,158,11,.08)}
  .st-vstatus:empty{display:none}
  .st-vstale{margin-top:6px;color:#fcd34d;display:flex;flex-wrap:wrap;gap:6px;align-items:center}
  .st-editor{background:#090d14;border:1px solid #2b405c;border-radius:16px;padding:12px 14px;margin-bottom:16px;box-shadow:0 12px 30px rgba(0,0,0,.35)}
  .st-ed-head{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between;margin-bottom:8px}
  .st-ed-title{font-size:15px;font-weight:900;color:#f8fafc;overflow-wrap:anywhere;min-width:0}
  .st-tabs{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px;border-bottom:1px solid #1e293b;padding-bottom:8px}
  .st-tab{background:#0f172a;border:1px solid #26374e;color:#cbd5e1;border-radius:999px;padding:6px 14px;font-size:12px;font-weight:800;cursor:pointer}
  .st-tab.on{background:#1d4ed8;border-color:#3b82f6;color:#fff}
  .st-tabs[hidden]{display:none}
  .st-pane{display:flex;flex-direction:column;gap:10px}
  .st-pane[hidden]{display:none}
  .st-sec{background:#0b111b;border:1px solid #1c2a3d;border-radius:12px;padding:10px;display:flex;flex-direction:column;gap:8px;min-width:0}
  .st-sec-h{font-size:12px;font-weight:900;color:#e2e8f0}
  .st-sub{font-size:11px;color:#94a3b8;font-weight:500;line-height:1.4;overflow-wrap:anywhere}
  .st-hint{font-size:11px;color:#93c5fd;line-height:1.4}
  .st-seg{display:flex;flex-wrap:wrap;gap:6px}
  .st-seg-opt{display:inline-flex!important;align-items:center;gap:6px;margin:0!important;padding:6px 10px;border:1px solid #26374e;border-radius:9px;background:#0f172a;color:#e2e8f0!important;font-size:12px!important;font-weight:700;cursor:pointer}
  .st-seg-opt input{width:auto;margin:0}
  .st-seg-opt:has(input:checked){border-color:#3b82f6;background:rgba(59,130,246,.18)}
  .st-slots{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px}
  .st-slot{background:#080d16;border:1px solid #223247;border-radius:10px;padding:8px;display:flex;flex-direction:column;gap:4px;min-width:0}
  .st-slot.has{border-color:rgba(16,185,129,.45)}
  .st-slot.unused{opacity:.55}
  .st-slot-h{display:flex;justify-content:space-between;gap:4px;align-items:center;font-size:11px;font-weight:900;color:#f1f5f9}
  .st-slot-hint{font-size:10px;color:#94a3b8;line-height:1.35}
  .st-slot-file{font-size:11px;color:#e2e8f0;overflow-wrap:anywhere;min-height:30px}
  .st-slot-file span{color:#94a3b8;font-size:10px}
  .st-slot-acts{display:flex;gap:4px;flex-wrap:wrap;margin-top:auto}
  .st-clip-player{position:relative;background:#000;border-radius:10px;overflow:hidden}
  .st-clip-player[hidden]{display:none}
  .st-clip-player video{width:100%;max-height:260px;display:block;background:#000}
  .st-clip-player .st-clip-x{position:absolute;top:6px;right:6px;z-index:2}
  .st-clip-player .st-clip-cap{position:absolute;left:8px;top:8px;font-size:11px;font-weight:800;color:#fff;background:rgba(0,0,0,.6);padding:2px 7px;border-radius:999px}
  .st-grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:8px}
  .st-grid3{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:8px}
  .st-checks{display:flex;flex-wrap:wrap;gap:8px 16px}
  .st-check{display:inline-flex!important;align-items:center;gap:6px;margin:0!important;font-size:12px!important;color:#e2e8f0!important;cursor:pointer}
  .st-check input{width:auto;margin:0}
  .st-banner{font-size:12px;border-radius:10px;padding:8px 10px;background:rgba(59,130,246,.1);border:1px solid rgba(59,130,246,.4);color:#bfdbfe;display:flex;flex-wrap:wrap;gap:6px;align-items:center;overflow-wrap:anywhere}
  .st-banner[hidden]{display:none}
  .st-takes{display:flex;flex-direction:column;gap:6px}
  .st-take{display:flex;align-items:center;gap:6px;flex-wrap:wrap;background:rgba(255,255,255,.04);padding:6px;border-radius:8px;font-size:11px}
  .st-take audio{height:30px;flex:1;min-width:150px}
  .st-lib-row{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between;background:#0c1118;border:1px solid var(--line);border-radius:12px;padding:8px 10px}
  .st-lib-row.sel{border-color:#3b82f6;box-shadow:0 0 0 1px rgba(59,130,246,.35)}
  .st-lib-main{all:unset;box-sizing:border-box;cursor:pointer;display:flex;flex-direction:column;gap:3px;min-width:0;flex:1 1 220px}
  .st-lib-main:focus-visible{outline:2px solid #3b82f6;border-radius:6px}
  .st-lib-name{font-weight:900;font-size:13px;color:#f8fafc;overflow-wrap:anywhere}
  .st-lib-sub{font-size:11px;color:#94a3b8;overflow-wrap:anywhere}
  .st-lib-pills{display:flex;flex-wrap:wrap;gap:4px}
  .st-lib-acts{display:inline-flex;gap:6px;flex-wrap:wrap}
  .st-tl-head{display:flex;flex-wrap:wrap;gap:4px 10px;align-items:baseline;justify-content:space-between;margin-top:12px;font-size:12px;font-weight:900;color:#e2e8f0}
  .api-cost{display:inline-flex;align-items:center;gap:3px;font-size:10px;font-weight:800;padding:1px 6px;border-radius:999px;background:rgba(245,158,11,.18);color:#fcd34d;border:1px solid rgba(245,158,11,.48);white-space:nowrap;vertical-align:middle;line-height:1.35}
  .api-cost.hi{background:rgba(239,68,68,.2);color:#fca5a5;border-color:rgba(239,68,68,.55)}
  .api-free{display:inline-flex;align-items:center;gap:3px;font-size:10px;font-weight:800;padding:1px 6px;border-radius:999px;background:rgba(16,185,129,.14);color:#6ee7b7;border:1px solid rgba(16,185,129,.4);white-space:nowrap;vertical-align:middle;line-height:1.35}
  .btn .api-cost{margin-left:4px;font-size:9px;padding:1px 5px}
  .studio-cost-note{font-size:11px;color:#94a3b8;font-weight:600}
  .st-drops{display:flex;flex-direction:column;gap:8px}
  .st-drop-row{background:#080d16;border:1px solid #223247;border-radius:10px;padding:8px;display:flex;flex-direction:column;gap:6px;min-width:0}
  .st-drop-top,.st-drop-body,.st-drop-bot{display:flex;flex-wrap:wrap;gap:6px;align-items:center;min-width:0}
  .st-drop-top select,.st-drop-body select,.st-drop-bot input[type=number]{width:auto;min-width:0;max-width:100%;font-size:11px;padding:4px 6px}
  .st-drop-body input[type=text]{flex:1 1 180px;min-width:0;font-size:12px;padding:5px 8px}
  .st-drop-audio{height:28px;flex:1 1 140px;min-width:0;max-width:260px}
  .rs-comp-txt.ov-bg .rs-comp-eye,.rs-comp-txt.ov-bg .rs-comp-head,.rs-comp-txt.ov-bg .rs-comp-foot{background:rgba(0,0,0,.62);padding:2px 10px;border-radius:10px;box-shadow:0 0 12px rgba(0,0,0,.55)}
  @media(max-width:520px){.st-slots{grid-template-columns:repeat(2,minmax(0,1fr))}.st-slot-acts .btn{padding:5px 8px}.st-lib-acts .btn{padding:5px 8px;font-size:11px}.st-editor{padding:10px}.st-sec{padding:8px}}
"""

SHOW_STUDIO_TOP_HTML = """
        <div class="studio-bar">
          <div class="studio-bar-title">
            <span>🎬 Armory Show Studio</span>
            <span class="pill ok">Pro Latest + Veo 3.1</span>
            <span class="studio-cost-note"><span class="api-cost">💳 API</span> = uses API credits · all other edits &amp; bakes are local</span>
          </div>
          <div class="studio-bar-acts">
            <button class="btn sm ok" id="stOpenArchBtn" type="button">✨ + AI Show Architect</button>
            <button class="btn sm sec" id="stNewBlankBtn" type="button">＋ Blank Show</button>
            <button class="btn sm sec" id="stCloneCurBtn" type="button">📋 Clone Selected</button>
          </div>
        </div>
        <div id="rsArchitectDrawer" class="arch-drawer">
          <div style="font-size:13px;font-weight:900;color:#f8fafc;margin-bottom:8px">✨ AI Show Architect (uses Gemini API credits only when you click Generate)</div>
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
              <label class="rs-fast" title="OFF = gemini-pro-latest (High Thinking, best quality). ON = gemini-flash-latest (instant, lower quality)."><input id="archFastToggle" type="checkbox" aria-label="Fast mode"> ⚡ Fast <span style="opacity:.65">(off = Pro High)</span></label>
            </div>
          </div>
          <div style="margin-bottom:8px">
            <label>Unified Multi-Screen Director Brief (optional — coordinates Main + Side/Companion monitors &amp; flashes)</label>
            <textarea id="archBrief" rows="2" placeholder="e.g. Main: spinning dark emerald tunnel -> smash-cut golden fireworks on drop -> ember fade. Side screens: matched dark emerald/gold glow with synced flashes."></textarea>
          </div>
          <div class="ctrl-row" style="margin-top:0;flex-wrap:wrap;gap:6px">
            <button class="btn sm ok" id="archGenBtn" type="button" title="Calls Gemini API (uses API credits)">✨ Generate &amp; Create Show <span class="api-cost">💳 Gemini API</span></button>
            <button class="btn sm sec" id="archCloseBtn" type="button">Close</button>
            <span id="archStatus" style="font-size:11px;color:var(--mut)"></span>
          </div>
        </div>
"""

SHOW_STUDIO_ROUTING_HTML = """
          <div id="stVidStatus" class="st-vstatus" aria-live="polite"></div>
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
          <div class="st-tl-head"><span>💡 Lights &amp; FX timeline</span><span class="st-sub">Tap a chip to edit it · double-click a lane (or ＋ Stamp) to add a cue at the playhead · cue edits never re-bake the video</span></div>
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
            <div class="rs-copilot-cues">
              <select id="rsStampType" style="width:auto;min-width:104px;font-size:11px" aria-label="New cue type">
                <option value="flash">Light Flash</option>
                <option value="rgb">RGB Bar</option>
                <option value="ws">WS Strip</option>
                <option value="fog">Fog Burst</option>
                <option value="drop">🎙 Audio / Voice Drop</option>
              </select>
              <button class="btn sm sec" id="rsStampBtn" type="button">＋ Stamp</button>
              <button class="btn sm ok" id="rsSaveCuesBtn" type="button" title="Saves light, LED, and fog timings locally — 0 API credits">💾 Save Cues</button>
            </div>
            <div class="rs-copilot-ai">
              <input id="rsAiTweakInput" type="text" placeholder="AI Tweak: e.g. 'flash every 4 bars, shift Act 2 LEDs to cyan'">
              <label class="rs-fast" title="OFF = gemini-pro-latest (High Thinking). ON = gemini-flash-latest (instant)."><input id="rsFastToggle" type="checkbox" aria-label="Fast mode"> ⚡ Fast</label>
              <button class="btn sm" id="rsAiTweakBtn" type="button" title="Sends your instruction to Gemini API (uses API credits)">✨ AI Tweak <span class="api-cost">💳 Gemini API</span></button>
              <button class="btn sm sec" id="rsAutoFxBtn" type="button" title="Sends a compressed 360p video to Gemini API to generate cues (uses API credits)">🪄 Auto-FX in Post <span class="api-cost">💳 Gemini API</span></button>
            </div>
          </div>
          <div id="rsStudioStatus" class="rs-studio-status"></div>
"""

SHOW_STUDIO_EDITOR_HTML = """
        <div id="stEditorCard" class="st-editor">
          <div class="st-ed-head">
            <div class="st-ed-title">✏️ Edit show: <span id="stEdName">—</span></div>
            <span id="stEdDirty" class="pill warn" hidden>Unsaved changes</span>
          </div>
          <div class="st-tabs" id="stEdTabs" role="tablist">
            <button class="st-tab on" type="button" role="tab" data-st-tab="video">🎬 Video &amp; Clips</button>
            <button class="st-tab" type="button" role="tab" data-st-tab="voice">🎙 Voice</button>
            <button class="st-tab" type="button" role="tab" data-st-tab="settings">⚙ Settings</button>
          </div>
          <div id="stEdBody"><div class="st-sub">Pick a show in the Room Preview or the list below.</div></div>
          <div id="stEdOut" class="rs-studio-status" aria-live="polite"></div>
        </div>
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
  // Versioned URLs: the <video> only reloads when the rendered file actually changed on disk.
  const compSrc = (spec.companionReady && spec.companionUrl) ? `${spec.companionUrl}?v=${spec.companionVer || 0}` : '';
  const mainSrc = _rsState.isVideo ? `/api/shows/${encodeURIComponent(spec.id)}/show.mp4?v=${spec.showVideoVer || 0}_${spec.showVideoBytes || 0}` : '';
  const shortName = escHtml(String(spec.name || spec.id).split('·')[0].trim());

  const eyeTxt = spec.companionEyebrow || 'LIVE AT THE ARMORY';
  const headTxt = spec.companionHeadline || String(spec.name || spec.id).split('·')[0].replace(/Walk-In/i, '').trim().toUpperCase();
  const footTxt = spec.companionFooter || 'THE ARMORY';
  document.querySelectorAll('#rsScreensGrid .rs-comp-eye').forEach(el => { el.textContent = eyeTxt; });
  document.querySelectorAll('#rsScreensGrid .rs-comp-head').forEach(el => { el.textContent = headTxt; });
  const footPx = Math.max(24, Math.min(64, Number(spec.overlayFooterSize || 32)));
  const footScale = footPx / 32;
  const hasOvBg = Boolean(spec.overlayBackdrop);
  document.querySelectorAll('#rsScreensGrid .rs-comp-foot').forEach(el => {
    el.textContent = footTxt;
    el.style.fontSize = footPx > 32 ? `${Math.min(18, 9 * footScale).toFixed(1)}px` : '';
  });
  document.querySelectorAll('#rsScreensGrid .rs-comp-txt').forEach(el => { el.classList.toggle('ov-bg', hasOvBg); });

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
      const fullComp = Boolean(spec.companionFullVideo);
      if (cb) {
        cb.style.display = 'flex';
        cb.style.background = fullComp ? '#000' : '';
        cb.querySelectorAll('.rs-comp-txt,.rs-comp-ring').forEach(el => { el.style.display = fullComp ? 'none' : ''; });
      }
      if (cv) {
        cv.loop = !fullComp;
        cv.style.opacity = fullComp ? '1' : '';
        cv.style.objectFit = fullComp ? 'contain' : '';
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
    const isFile = sc.kind === 'file' || Boolean(sc.audioFile && !sc.text);
    const label = isFile ? `🔊 ${sc.audioFile || sc.text || 'SFX'}` : String(sc.text || 'VOX');
    const chip = document.createElement('button');
    chip.type = 'button';
    chip.className = 'rs-chip sp';
    chip.style.left = pct(tAbs);
    chip.textContent = label.slice(0, 12);
    chip.title = `${label} @ ${tAbs.toFixed(2)}s (click to edit in Voice tab)`;
    chip.onclick = (e) => {
      e.stopPropagation();
      seekRoomSim(tAbs);
      _stShowTab('voice');
      const wrap = $('stDropsWrap_' + spec.id);
      if (wrap && typeof wrap.scrollIntoView === 'function') wrap.scrollIntoView({ behavior: 'smooth', block: 'center' });
    };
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
  if (ftype === 'drop') {
    if (typeof stAddDropAtPlayhead === 'function') stAddDropAtPlayhead(spec.id);
    return;
  }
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
      if (lane === 'speech') {
        const rect = tr.getBoundingClientRect();
        const frac = Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(1, rect.width)));
        seekRoomSim(frac * (_rsState.dur || 37));
        if (_rsState.spec && typeof stAddDropAtPlayhead === 'function') stAddDropAtPlayhead(_rsState.spec.id);
        return;
      }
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
      stSelectShow(r.show.id, { scrollTo: 'editor', force: true });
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
      stSelectShow(r.show.id, { scrollTo: 'editor', force: true });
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
        stSelectShow(r.show.id, { scrollTo: 'editor', force: true });
        _rsSetStudioStatus(`✨ Created ${r.show.name} — add clips in the Video & Clips tab below.`, 'ok');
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

/* =====================================================================
   Show Editor — ONE place to edit the show selected in the Room Preview.
   The list below the preview only picks / previews / arms / fires shows.
   Every save refreshes the preview automatically (versioned media URLs).
   ===================================================================== */
const _ST_ROLE_INFO = {
  act1: { label: 'Act 1 · Opener', hint: (d) => `0 – ${d.a1}s (before the build)` },
  act2: { label: 'Act 2 · Build-up', hint: (d) => `${d.a1}s – ${d.drop}s (drop)` },
  act3: { label: 'Act 3 · Drop', hint: (d) => `${d.drop}s – end (${d.total}s)` },
  full: { label: 'Full show (1 clip)', hint: () => 'One continuous clip — replaces Acts 1–3 when present' },
  companion: { label: 'Companion loop', hint: () => 'Muted loop for screens set to “Companion”' },
  music: { label: 'Music bed (optional)', hint: () => 'Replaces the song audio under the clips' },
};
const _ST_ROLE_ORDER = ['act1', 'act2', 'act3', 'full', 'companion', 'music'];
const _ST_THEATER_OPTS = [
  ['', 'None'], ['jenna', 'jenna (Missy UV/Gold)'], ['avenleigh', 'avenleigh (Pink VIP)'],
  ['vip_prism', 'vip_prism (Modern Prism)'], ['vip_gold', 'vip_gold (Velvet Gold)'],
  ['walkin', 'walkin (Crimson Comet)'], ['pr', 'pr (PR Gold Burst)'], ['thunder', 'thunder (Storm Indigo)'],
  ['fireworks', 'fireworks (Pyro Sky)'], ['bench_hype', 'bench_hype (Forge Red)'],
];
const _st = {
  renderedFor: '',
  renderedKey: '',
  tab: 'video',
  dirty: { voice: false, settings: false },
  inbox: null,
  inboxFor: '',
  inboxLoading: '',
  busy: '',
  autoBake: true,
  openDet: new Set(),
};
const _clipGenPollTimers = {};

function _stSpec(id) {
  const sid = id || _rsState.showId;
  return (latestShowsList || []).find(s => s.id === sid) || null;
}
function _stIsDirty() { return Boolean(_st.dirty.voice || _st.dirty.settings); }
function _stSetOut(msg, cls) {
  const el = $('stEdOut');
  if (!el) return;
  el.textContent = msg || '';
  el.className = 'rs-studio-status' + (cls ? ' ' + cls : '');
}
function _stFmtClock(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (isNaN(d.getTime())) return '';
  const t = d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  return d.toDateString() === new Date().toDateString() ? t : `${d.toLocaleDateString([], { month: 'short', day: 'numeric' })} ${t}`;
}
function _stTicker(label) {
  const t0 = Date.now();
  const tick = () => _stSetOut(`${label}… ${Math.round((Date.now() - t0) / 1000)}s`, '');
  tick();
  const iv = setInterval(tick, 1000);
  return () => clearInterval(iv);
}
function _stRenderDirtyPill() {
  const p = $('stEdDirty');
  if (p) p.hidden = !_stIsDirty();
}
function _stMarkDirty(pane) {
  if (!pane || !(pane in _st.dirty)) return;
  _st.dirty[pane] = true;
  _stRenderDirtyPill();
}
function _stBusy(kind) {
  _st.busy = kind || '';
  document.querySelectorAll('#stEdBody button, #stEdBody input[type=file], #stVidStatus button').forEach(b => {
    if (b.closest('.tag-bar')) return;
    b.disabled = Boolean(kind);
  });
  document.querySelectorAll('#stEdBody label.btn').forEach(l => { l.style.pointerEvents = kind ? 'none' : ''; l.style.opacity = kind ? '0.55' : ''; });
}
async function _stJson(resp) {
  try { return await resp.json(); } catch { return { ok: false, error: `HTTP ${resp.status}` }; }
}
async function _stPost(url, body) {
  try {
    const resp = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
    return await _stJson(resp);
  } catch (e) {
    return { ok: false, error: String(e && e.message || e) };
  }
}
function _stEditKey(spec) {
  if (!spec) return '';
  const pick = ['name', 'enabled', 'triggers', 'announcerText', 'announcerVoice', 'voiceStyle', 'customIntroVoiceFile',
    'denonVol', 'cubeMode', 'theaterScene', 'lightsOut', 'keepLightsOff', 'triggerFog', 'fogBurstSec', 'addCheer',
    'songStartSec', 'songDurationSec', 'fadeOutSec', 'lightsFlashCount', 'djDropSec', 'videoHoldSec', 'videoMode',
    'youtubeUrl', 'videoSourceFile', 'companionEyebrow', 'companionHeadline', 'companionFooter', 'companionPalette',
    'overlayFooterSize', 'overlayBackdrop', 'speechCues', 'veoPrompts', 'sourceFile', 'threeScreenVideo'];
  return JSON.stringify(pick.map(k => spec[k]));
}

/* ---------- Compact show library (list under the editor) ---------- */
function _stVideoLabel(s) {
  if (!s.threeScreenVideo) return { icon: '🔊', txt: 'Audio + lights only', cls: '' };
  if (!s.showVideoReady) return { icon: '🎬', txt: 'No video yet', cls: 'warn' };
  const src = s.showVideoBuiltFrom === 'clips' ? 'AI/Flow clips' : 'Song video';
  return { icon: '🎬', txt: `${src} · ${s.showVideoMb} MB`, cls: s.videoStale ? 'warn' : 'ok' };
}
function _stLibRowHtml(s, armedInfo) {
  const id = escHtml(s.id);
  const sel = s.id === _rsState.showId ? ' sel' : '';
  const trigs = Array.isArray(s.triggers) ? s.triggers : [];
  const trig = trigs.length ? `“Armory, ${escHtml(trigs[0])}”${trigs.length > 1 ? ` +${trigs.length - 1} more` : ''}` : 'No voice trigger';
  const v = _stVideoLabel(s);
  const isArmed = Boolean(armedInfo && armedInfo.armed && armedInfo.showId === s.id);
  const armed = isArmed ? `<span class="pill ${armedInfo.ready ? 'ok' : 'warn'}">🎯 ${armedInfo.ready ? 'READY' : 'ARMING'}</span>` : '';
  const stale = (s.threeScreenVideo && s.videoStale) ? `<span class="pill warn" title="${escHtml(s.videoStaleReason || '')}">⚠ Video out of date</span>` : '';
  const customEd = s.id === 'ryder_walkin' ? '<span class="pill">Custom editor</span>' : '';
  const off = s.enabled === false ? '<span class="pill">Disabled</span>' : '';
  return `
    <div class="st-lib-row${sel}" data-showid="${id}">
      <button type="button" class="st-lib-main" onclick="stSelectShow('${id}', { scrollTo: 'editor' })" title="Edit this show">
        <span class="st-lib-name">${escHtml(s.name)}</span>
        <span class="st-lib-sub">${trig}</span>
        <span class="st-lib-pills"><span class="pill ${v.cls}">${v.icon} ${escHtml(v.txt)}</span>${customEd}${stale}${armed}${off}</span>
      </button>
      <span class="st-lib-acts">
        <button class="btn sm sec st-lib-edit" type="button" onclick="stSelectShow('${id}', { scrollTo: 'editor' })">✏️ Edit</button>
        <button class="btn sm ok" type="button" title="Play it in the Room Preview (no hardware)" onclick="previewShow('${id}')">▶ Preview</button>
        ${s.threeScreenVideo ? `<button class="btn sm sec" type="button" title="Silently wake TVs onto black standby &amp; buffer the MP4" onclick="armShow('${id}')">🎯 Arm</button>` : ''}
        <button class="btn sm" type="button" title="Fire live in the gym (Denon ${escHtml(s.denonVol)})" onclick="fireShow('${id}')">🔥 Fire</button>
      </span>
    </div>`;
}

function renderShows(data) {
  const grid = $('shGrid');
  if (!grid || !data) return;
  syncShowActiveBadge(data.active || {});
  syncShowArmedBadge(data.armed || {});
  populateFxHookInputs(data.fxHooks || {});
  const allShows = Array.isArray(data.shows) ? data.shows : [];
  latestShowsList = allShows;
  window._stLastStatus = data;
  populateRoomSimSelect(allShows);
  const armedInfo = data.armed || {};
  const ryder = allShows.find(s => s.id === 'ryder_walkin');
  populateRyderDevPanel(ryder, data.voices || [], Boolean(data.kokoroReady), data.stageClients || {}, data.ttsProviders || null);
  const list = allShows;
  if ($('shCountPill')) $('shCountPill').textContent = `${list.length} show${list.length === 1 ? '' : 's'}`;
  grid.innerHTML = list.length
    ? list.map(s => _stLibRowHtml(s, armedInfo)).join('')
    : '<div style="color:var(--mut);font-size:12px">No shows configured.</div>';
  stSyncEditor(false);
}

/* ---------- Selection: the Room Preview, the editor and the list always agree ---------- */
function stSelectShow(id, opts = {}) {
  if (!id) return false;
  const changing = id !== _rsState.showId;
  if (changing && (_stIsDirty() || _rsCuesDirty)) {
    const cur = _stSpec(_rsState.showId);
    if (!confirm(`Discard unsaved changes to “${(cur && cur.name) || _rsState.showId}”?`)) {
      if ($('rsShowSelect')) $('rsShowSelect').value = _rsState.showId;
      return false;
    }
  }
  if (changing) {
    _st.dirty = { voice: false, settings: false };
    _st.dropsFor = ''; _st.dropsDraft = null;
    loadRoomSim(id, Boolean(opts.play));
  } else if (opts.play) {
    playRoomSim();
  }
  stSyncEditor(changing || Boolean(opts.force));
  document.querySelectorAll('#shGrid .st-lib-row').forEach(r => r.classList.toggle('sel', r.getAttribute('data-showid') === id));
  if (opts.scrollTo) {
    const el = $(opts.scrollTo === 'editor' ? 'stEditorCard' : 'roomSimCard');
    if (el && typeof el.scrollIntoView === 'function') el.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
  return true;
}

function _stRenderVideoStatus(spec) {
  const el = $('stVidStatus');
  if (!el) return;
  if (!spec) { el.innerHTML = ''; el.className = 'st-vstatus'; return; }
  const sid = escHtml(spec.id);
  if (!spec.threeScreenVideo) {
    el.className = 'st-vstatus';
    el.innerHTML = `🔊 <b>Audio + lights show</b> (no screens) · ${spec.previewReady ? `${Number(spec.previewDurationSec || 0).toFixed(1)} s mix ready` : 'mix not built yet'}`;
    return;
  }
  let line;
  if (spec.showVideoReady) {
    const src = spec.showVideoBuiltFrom === 'clips' ? 'baked from your AI / Flow clips' : 'built from the song music video';
    const when = spec.showVideoBuiltAt ? ` · built ${_stFmtClock(spec.showVideoBuiltAt)}` : '';
    line = `🎬 <b>Main video</b> ${src} · ${spec.showVideoMb} MB · ${Number(spec.showVideoDurationSec || 0).toFixed(1)} s${when}`;
  } else {
    line = '🎬 <b>No show video has been built yet.</b>';
  }
  let stale = '';
  if (spec.videoStale) {
    const lbl = spec.videoModeResolved === 'clips' ? '⚡ Re-bake from clips' : '↻ Rebuild video';
    stale = `<div class="st-vstale">⚠ ${escHtml(spec.videoStaleReason || 'The show video is out of date.')} The preview is playing the old video. <button class="btn sm ok" type="button" onclick="stRebuildVideo('${sid}', this)">${lbl}</button></div>`;
  }
  el.className = 'st-vstatus' + (spec.videoStale ? ' stale' : '');
  el.innerHTML = line + stale;
}

function stSyncEditor(force) {
  const spec = _stSpec(_rsState.showId);
  _stRenderVideoStatus(spec);
  if (!spec) return;
  if ($('stEdName')) $('stEdName').textContent = spec.name || spec.id;
  const key = _stEditKey(spec);
  const sameShow = _st.renderedFor === spec.id;
  if (force || !sameShow || (!_stIsDirty() && key !== _st.renderedKey)) {
    _stRenderEditorBody(spec);
  } else {
    _stRefreshDynamic(spec);
  }
}

function _stShowTab(tab) {
  _st.tab = tab || 'video';
  document.querySelectorAll('#stEditorCard .st-tab').forEach(b => {
    const on = b.getAttribute('data-st-tab') === _st.tab;
    b.classList.toggle('on', on);
    b.setAttribute('aria-selected', on ? 'true' : 'false');
  });
  document.querySelectorAll('#stEdBody .st-pane').forEach(p => { p.hidden = p.getAttribute('data-st-pane') !== _st.tab; });
}

function _stRenderEditorBody(spec) {
  const body = $('stEdBody');
  if (!body || !spec) return;
  if (_st.renderedFor !== spec.id) _stSetOut('', '');
  _st.renderedFor = spec.id;
  _st.renderedKey = _stEditKey(spec);
  _st.dirty = { voice: false, settings: false };
  _stRenderDirtyPill();
  const tabs = $('stEdTabs');
  if (spec.id === 'ryder_walkin') {
    if (tabs) tabs.hidden = true;
    body.innerHTML = `<div class="st-banner">Ryder's debut has its own detailed editor (speech boxes, timed FX, custom voice uploads).
      <button class="btn sm" type="button" onclick="if ($('devRyderBox')) { $('devRyderBox').open = true; $('devRyderBox').scrollIntoView({ behavior: 'smooth', block: 'start' }); }">Open the Ryder editor ↓</button></div>`;
    return;
  }
  if (tabs) tabs.hidden = false;
  body.innerHTML = `
    <div class="st-pane" data-st-pane="video">${_stVideoPaneHtml(spec)}</div>
    <div class="st-pane" data-st-pane="voice">${_stVoicePaneHtml(spec)}</div>
    <div class="st-pane" data-st-pane="settings">${_stSettingsPaneHtml(spec)}</div>`;
  body.querySelectorAll('[data-st-dirty]').forEach(el => {
    const pane = el.getAttribute('data-st-dirty');
    el.addEventListener('input', () => _stMarkDirty(pane));
    el.addEventListener('change', () => _stMarkDirty(pane));
  });
  body.querySelectorAll('.st-pane[data-st-pane="voice"] .tag-bar').forEach(tb => tb.addEventListener('click', (e) => {
    if (e.target && e.target.closest && e.target.closest('.tag-chip')) _stMarkDirty('voice');
  }));
  body.querySelectorAll('details[data-st-det]').forEach(d => {
    const k = d.getAttribute('data-st-det');
    if (_st.openDet.has(k)) d.open = true;
    d.addEventListener('toggle', () => { if (d.open) _st.openDet.add(k); else _st.openDet.delete(k); });
  });
  _stShowTab(_st.tab);
  _stRefreshDynamic(spec);
  if (_st.dropsFor !== spec.id) {
    _st.dropsFor = spec.id;
    _st.dropsDraft = JSON.parse(JSON.stringify(Array.isArray(spec.speechCues) ? spec.speechCues : []));
  }
  _stRenderDrops(spec);
  if (_st.inboxFor !== spec.id) {
    _st.inbox = null;
    if (_st.inboxLoading !== spec.id) stLoadInbox(spec.id);
  } else {
    _stRenderSlots(spec);
    _stRenderTakes(spec);
  }
  if (_st.busy) _stBusy(_st.busy);
}

function stVoiceCreditMeta(voiceId) {
  const v = String(voiceId || '').toLowerCase();
  if (v.startsWith('elevenlabs:')) return { paid: true, text: '💳 ElevenLabs API', title: 'Uses ElevenLabs API credits when synthesizing uncached text' };
  if (v.startsWith('gemini:')) return { paid: true, text: '💳 Gemini TTS API', title: 'Uses Gemini TTS API credits when synthesizing uncached text' };
  if (v.startsWith('openai:')) return { paid: true, text: '💳 OpenAI TTS API', title: 'Uses OpenAI TTS API credits when synthesizing uncached text' };
  return { paid: false, text: 'Local · Free', title: 'Offline Kokoro / free voice — 0 API credits' };
}
function stTakeEngineCreditMeta(eng) {
  const e = String(eng || '').toLowerCase();
  if (e === 'gemini') return { paid: true, text: '💳 Gemini TTS (3 takes)', title: 'Calls Gemini TTS API 3 times (uses API credits)' };
  if (e === 'elevenlabs') return { paid: true, text: '💳 ElevenLabs (3 takes)', title: 'Calls ElevenLabs API 3 times (uses API credits)' };
  return { paid: false, text: 'Local · Free', title: 'Offline Kokoro local voice — 0 API credits' };
}
function stUpdateVoiceCreditBadges(id) {
  const spec = _stSpec(id);
  const vSel = $('shVoice_' + id);
  const vBadge = $('stVoiceCost_' + id);
  if (vBadge) {
    const vid = vSel ? vSel.value : (spec && spec.announcerVoice) || '';
    const m = stVoiceCreditMeta(vid);
    vBadge.className = m.paid ? 'api-cost' : 'api-free';
    vBadge.textContent = m.text;
    const locked = Boolean(spec && spec.customIntroVoiceFile);
    vBadge.title = locked ? `${m.title}. Note: Save keeps your locked take; Test voice previews the selected voice.` : m.title;
  }
  const tSel = $('shTakeEng_' + id);
  const tBadge = $('stTakeCost_' + id);
  if (tBadge) {
    const eng = tSel ? tSel.value : 'gemini';
    const tm = stTakeEngineCreditMeta(eng);
    tBadge.className = tm.paid ? 'api-cost' : 'api-free';
    tBadge.textContent = tm.text;
    tBadge.title = tm.title;
  }
}

function _stRefreshDynamic(spec) {
  if (!spec) return;
  const id = spec.id;
  const hint = $('stModeHint_' + id);
  if (hint) {
    const mode = spec.videoMode || 'auto';
    const res = spec.videoModeResolved || 'source';
    const using = res === 'clips' ? 'your AI / Flow clips' : 'the song music video';
    hint.textContent = mode === 'auto'
      ? `Auto → using ${using}${res === 'clips' ? ' (this show has clips).' : ' (no clips yet — add one below and Auto switches to clips).'}`
      : `Using ${using}.`;
  }
  const srcInfo = $('stSrcInfo_' + id);
  if (srcInfo) {
    srcInfo.textContent = spec.videoUploaded
      ? `Current song video: ${spec.videoSourceFile}`
      : 'No song video downloaded yet.';
  }
  const lockNote = $('stLockNote_' + id);
  if (lockNote) lockNote.hidden = !spec.customIntroVoiceFile;
  stUpdateVoiceCreditBadges(id);
  _stRenderSlots(spec);
}

/* ---------- Pane markup ---------- */
function _stVideoPaneHtml(spec) {
  const id = escHtml(spec.id);
  if (!spec.threeScreenVideo) {
    return `<div class="st-banner">This is an audio + lights show (it doesn't use the TVs). Edit it in the Voice and Settings tabs.</div>`;
  }
  const st = window._stLastStatus || {};
  const mode = spec.videoMode || 'auto';
  const seg = [
    ['auto', 'Auto', 'Clips when the show has any, otherwise the song video'],
    ['clips', 'AI / Flow clips', 'Bake the main video from the clip slots below'],
    ['source', 'Song music video', 'Classic: intro + the downloaded / uploaded song video'],
  ].map(([v, l, t]) => `<label class="st-seg-opt" title="${t}"><input type="radio" name="stVidMode_${id}" value="${v}" ${mode === v ? 'checked' : ''} onchange="stSetVideoMode('${id}', this.value)"> ${l}</label>`).join('');
  const compLib = Array.isArray(st.companionLibrary) ? st.companionLibrary : [];
  const compOpts = compLib.length
    ? compLib.map(c => `<option value="${escHtml(c.filename)}">${escHtml(c.filename)} (${c.durationSec ? c.durationSec + 's · ' : ''}${c.sizeMb} MB)</option>`).join('')
    : '<option value="">No saved companion clips yet</option>';
  const vp = spec.veoPrompts || {};
  const veoCards = ['act1', 'act2', 'act3', 'companion'].map(role => `
      <div class="veo-prompt-card">
        <div class="veo-prompt-head">
          <span>${role}</span>
          <span style="display:inline-flex;gap:4px">
            <button class="btn sm sec" type="button" title="Copy prompt" onclick="copyVeoPrompt('${id}','${role}')">📋</button>
            <button class="btn sm" type="button" title="Calls Vertex Veo 3.1 / Omni for this 1 clip — uses Video API credits" onclick="regenSingleVeoAct('${id}','${role}',this)">↻ Regen <span class="api-cost hi">💳 Video API</span></button>
          </span>
        </div>
        <textarea id="shVeoP_${id}_${role}" placeholder="Optional custom Veo 3.1 / Flow prompt for ${role}…">${escHtml(vp[role] || '')}</textarea>
      </div>`).join('');
  const pal = spec.companionPalette || 'sphere_gold';
  const palOpts = [['sphere_gold', 'Sphere Gold / UV'], ['pink_vip', 'Pink VIP Stage'], ['prism', 'Modern Prism']]
    .map(([v, l]) => `<option value="${v}" ${pal === v ? 'selected' : ''}>${l}</option>`).join('');
  return `
    <div class="st-sec">
      <div class="st-sec-h">Where the main video comes from</div>
      <div class="st-seg" role="radiogroup" aria-label="Main video source">${seg}</div>
      <div class="st-hint" id="stModeHint_${id}"></div>
    </div>
    <div class="st-sec">
      <div class="st-sec-h">AI / Flow clips <span class="st-sub">— tap Add / Replace on a slot, or drop files named act1…, act2…, act3…, full_show…, companion…, music…</span></div>
      <div class="st-slots" id="stSlots_${id}"><div class="st-sub">Loading clips…</div></div>
      <div id="stClipPlayer_${id}" class="st-clip-player" hidden></div>
      <div class="inb-dropzone" ondragover="event.preventDefault(); this.classList.add('drag');" ondragleave="this.classList.remove('drag');" ondrop="stHandleDrop(event,'${id}')">
        <span>📂 Drop one or more clips here — each goes to the slot its file name matches</span>
        <label class="btn sm sec" style="margin:0;cursor:pointer">Choose files…<input type="file" hidden multiple accept=".mp4,.mov,.mkv,.webm,.wav,.mp3,.m4a,.ogg" onchange="stUploadFiles('${id}', this.files, 'auto'); this.value='';"></label>
      </div>
      <label class="st-check"><input type="checkbox" id="stAutoBake_${id}" ${_st.autoBake ? 'checked' : ''} onchange="_st.autoBake = this.checked"> Re-bake the show video automatically after I add or replace clips</label>
      <div class="ctrl-row" style="margin-top:0">
        <select id="shBakePreset_${id}" style="width:auto;min-width:150px" aria-label="Title overlay palette">${palOpts}</select>
        <button class="btn ok" type="button" id="stBakeBtn_${id}" onclick="stBake('${id}', this)">⚡ Bake show video</button>
        <span class="api-free" title="Runs FFmpeg locally on the OptiPlex — zero Video/Gemini API credits">Local · Free</span>
        <a class="btn sm sec" href="/stage?role=preview&amp;mode=companion&amp;previewShow=${id}&amp;demo=1" target="_blank" rel="noopener">🖥 Open companion screen</a>
      </div>
      <details class="sh-sub" data-st-det="veo">
        <summary>✨ Generate new clips with AI (Veo 3.1) <span class="api-cost hi">💳 Video API</span></summary>
        <div class="sh-sub-body">
          <div class="st-sub">Writes new Act 1–3 + companion clips into this show (the old ones are replaced). Takes several minutes; you can keep editing meanwhile.</div>
          <div class="ctrl-row" style="margin-top:0;flex-wrap:wrap;gap:6px">
            <select id="shVidEng_${id}" style="width:auto;min-width:170px" aria-label="Video engine">
              <option value="veo31" ${st.vertexVeoReady ? 'selected' : ''}>Veo 3.1 Flagship (Vertex AI)</option>
              <option value="veo31_fast">Veo 3.1 Fast (Vertex AI)</option>
              <option value="omni" ${st.vertexVeoReady ? '' : 'selected'}>Gemini Omni 1.2 Flash</option>
            </select>
            <select id="shVidRes_${id}" style="width:auto;min-width:130px" aria-label="Resolution" title="Main clip resolution (Companion auto-uses 720p unless 4K Wide Split is chosen)">
              <option value="1080p" selected>1080p (Recommended)</option>
              <option value="720p">720p (Draft)</option>
              <option value="4k">4K (Wide Split)</option>
            </select>
            ${st.vertexVeoReady ? '<span class="pill ok">VEO 3.1 READY</span>' : ''}
            <button class="btn sm" type="button" id="shGenClipsBtn_${id}" title="Calls Vertex Veo 3.1 / Omni to generate 4 clips — uses Video API credits" onclick="genShowClips('${id}', this)">✨ Generate AI Sphere Clips <span class="api-cost hi">💳 Video API</span></button>
          </div>
          <div class="veo-prompt-grid">${veoCards}</div>
          <div class="ctrl-row" style="margin-top:4px"><button class="btn sm ok" type="button" onclick="saveVeoPrompts('${id}')">💾 Save prompts</button></div>
        </div>
      </details>
      <details class="sh-sub" data-st-det="complib">
        <summary>📚 Reuse a saved companion clip</summary>
        <div class="sh-sub-body">
          <div class="ctrl-row" style="margin-top:0;flex-wrap:wrap;gap:6px">
            <select id="shCompLib_${id}" style="width:auto;min-width:0;max-width:100%;font-size:11px" aria-label="Companion library">${compOpts}</select>
            <button class="btn sm sec" type="button" onclick="applyCompanionFromLib('${id}')">Use this companion</button>
          </div>
        </div>
      </details>
    </div>
    <details class="sh-sub" id="stSrcDet_${id}" ${spec.videoModeResolved === 'source' ? 'open' : ''}>
      <summary>🎵 Song music video <span class="st-sub" style="margin-left:4px">(also the audio under your clips unless a Music file is added)</span></summary>
      <div class="sh-sub-body">
        <div class="st-sub" id="stSrcInfo_${id}"></div>
        <div><label for="shYt_${id}">YouTube link</label><input id="shYt_${id}" type="text" value="${escHtml(spec.youtubeUrl || '')}" placeholder="https://www.youtube.com/watch?v=…"></div>
        <div class="ctrl-row" style="margin-top:0">
          <button class="btn sm" type="button" onclick="stFetchYoutube('${id}', this)">⬇ Download from YouTube &amp; rebuild</button>
          <label class="btn sm sec" style="margin:0;cursor:pointer">Upload a video file…<input type="file" hidden accept=".mp4,.mkv,.mov,.webm" onchange="stUploadSourceVideo('${id}', this)"></label>
          <button class="btn sm sec" type="button" onclick="stRebuildVideo('${id}', this)">↻ Rebuild video</button>
        </div>
      </div>
    </details>`;
}

function _stVoicePaneHtml(spec) {
  const id = escHtml(spec.id);
  const st = window._stLastStatus || {};
  const voices = (Array.isArray(st.voices) && st.voices.length) ? st.voices : devRyVoicesCache;
  const voiceOpts = buildGroupedVoiceOptionsHtml(voices, spec.announcerVoice || 'kokoro:onyx_fenrir_epic');
  const isPr = spec.kind === 'pr_drop';
  return `
    <div class="st-sec">
      <div id="stLockNote_${id}" class="st-banner" ${spec.customIntroVoiceFile ? '' : 'hidden'}>
        🔒 A recorded take is locked in — the show plays that take, so script/voice edits below won't be heard until you stop using it.
        <button class="btn sm sec" type="button" onclick="stUnlockTake('${id}', this)">Stop using the locked take</button>
      </div>
      ${isPr ? '<div class="st-sub">PR drops play the song + crowd; the announcer script is optional.</div>' : ''}
      <div>
        <label for="shAnn_${id}">Announcer script (supports <code>[excited]</code>, <code>[shouting]</code>, <code>[speed:+10%]</code>, <code>[vol:+3dB]</code>, <code>[pause:350ms]</code>)</label>
        <textarea id="shAnn_${id}" rows="3" data-st-dirty="voice">${escHtml(spec.announcerText || '')}</textarea>
        ${buildInlineTagBarHtml('shAnn_' + spec.id)}
      </div>
      <div class="st-grid2">
        <div><label for="shVoice_${id}">Voice</label><select id="shVoice_${id}" data-st-dirty="voice" onchange="stUpdateVoiceCreditBadges('${id}')">${voiceOpts}</select></div>
        <div><label for="shStyle_${id}">Acting style / direction</label><input id="shStyle_${id}" type="text" value="${escHtml(spec.voiceStyle || '')}" placeholder="Electric hype announcer…" data-st-dirty="voice"></div>
      </div>
      <audio class="show-audio" id="shAudio_${id}" controls preload="none" src="/api/shows/${id}/preview.wav"></audio>
      <div class="ctrl-row" style="margin-top:0">
        <button class="btn sm ok" type="button" onclick="auditionShowVoice('${id}', this)">🎙 Test voice (doesn't change the show)</button>
        <button class="btn sm" type="button" id="stSaveVoiceBtn_${id}" onclick="stSaveVoice('${id}', this)">💾 Save voice &amp; update show</button>
        <span id="stVoiceCost_${id}" class="api-free"></span>
        <span id="shOut_${id}" class="st-sub"></span>
      </div>
    </div>
    <div class="st-sec" id="stDropsWrap_${id}">
      <div class="st-sec-h">🔊 Timed audio &amp; voice drops <span class="st-sub">— add a second spoken line or .mp3/.wav sound effect at any timestamp (baked into the show video)</span></div>
      <div id="stDropsList_${id}" class="st-drops"></div>
      <div class="ctrl-row" style="margin-top:0;flex-wrap:wrap;gap:6px">
        <button class="btn sm sec" type="button" onclick="stAddDropAtPlayhead('${id}')">＋ Add drop at playhead</button>
        <button class="btn sm ok" type="button" id="stSaveDropsBtn_${id}" onclick="stSaveDrops('${id}', this)">💾 Save drops &amp; update show</button>
        <span class="st-sub">Audio files are <span class="api-free">Local · Free</span> · spoken lines use the selected voice.</span>
      </div>
    </div>
    <div class="st-sec">
      <div class="st-sec-h">Studio takes <span class="st-sub">— generate 3 versions of the script, listen, then lock your favorite</span></div>
      <div class="ctrl-row" style="margin-top:0">
        <select id="shTakeEng_${id}" style="width:auto;min-width:145px" aria-label="Take engine" onchange="stUpdateVoiceCreditBadges('${id}')">
          <option value="gemini">Gemini HD (3 voices)</option>
          <option value="elevenlabs">ElevenLabs v3 (3 takes)</option>
          <option value="kokoro">Kokoro Local (3 mixes)</option>
        </select>
        <button class="btn sm ok" type="button" onclick="genShowTakes('${id}', this)">🎙 Generate 3 takes</button>
        <span id="stTakeCost_${id}" class="api-cost"></span>
      </div>
      <div id="shTakesList_${id}" class="st-takes"></div>
    </div>`;
}

function _stSettingsPaneHtml(spec) {
  const id = escHtml(spec.id);
  const num = (v, d) => (v == null || v === '' ? d : v);
  const theaterOpts = _ST_THEATER_OPTS.map(([v, l]) => `<option value="${v}" ${(spec.theaterScene || '') === v ? 'selected' : ''}>${l}</option>`).join('');
  const cubeOpts = ['duck', 'takeover', 'overlay'].map(m => `<option value="${m}" ${spec.cubeMode === m ? 'selected' : ''}>${m}</option>`).join('');
  const vid = Boolean(spec.threeScreenVideo);
  return `
    <div class="st-sec">
      <div class="st-grid2">
        <div><label for="shName_${id}">Show name</label><input id="shName_${id}" type="text" value="${escHtml(spec.name || '')}" data-st-dirty="settings"></div>
        <div style="display:flex;align-items:flex-end"><label class="st-check"><input id="shEnabled_${id}" type="checkbox" ${spec.enabled !== false ? 'checked' : ''} data-st-dirty="settings"> Enabled (voice triggers work)</label></div>
      </div>
      <div><label for="shTrig_${id}">Voice triggers — one per line (you say “Armory, …”)</label>
        <textarea id="shTrig_${id}" rows="2" data-st-dirty="settings">${escHtml((spec.triggers || []).join('\n'))}</textarea></div>
    </div>
    <div class="st-sec">
      <div class="st-sec-h">Room</div>
      <div class="st-grid3">
        <div><label for="shVol_${id}">Denon volume (30–75)</label><input id="shVol_${id}" type="number" min="30" max="75" value="${escHtml(num(spec.denonVol, 70))}" data-st-dirty="settings"></div>
        <div><label for="shMode_${id}">Fire TV Cube audio</label><select id="shMode_${id}" data-st-dirty="settings">${cubeOpts}</select></div>
        <div><label for="shTheater_${id}">Fogger LED scene</label><select id="shTheater_${id}" data-st-dirty="settings">${theaterOpts}</select></div>
        <div><label for="shFogSec_${id}">Fog burst at start (s)</label><input id="shFogSec_${id}" type="number" min="0" max="15" step="0.5" value="${escHtml(num(spec.fogBurstSec, 0))}" data-st-dirty="settings"></div>
      </div>
      <div class="st-checks">
        <label class="st-check"><input id="shLightsOut_${id}" type="checkbox" ${spec.lightsOut ? 'checked' : ''} data-st-dirty="settings"> House lights off at start</label>
        <label class="st-check"><input id="shKeepDark_${id}" type="checkbox" ${spec.keepLightsOff ? 'checked' : ''} data-st-dirty="settings"> Keep house lights off during the drop</label>
        <label class="st-check"><input id="shFog_${id}" type="checkbox" ${spec.triggerFog ? 'checked' : ''} data-st-dirty="settings"> Fog at start</label>
        <label class="st-check"><input id="shCheer_${id}" type="checkbox" ${spec.addCheer ? 'checked' : ''} data-st-dirty="settings"> Crowd cheer</label>
      </div>
    </div>
    <div class="st-sec">
      <div class="st-sec-h">Timing</div>
      <div class="st-grid3">
        ${vid ? `<div><label for="shDrop_${id}">Drop at (s)</label><input id="shDrop_${id}" type="number" min="0" max="25" step="0.01" value="${escHtml(num(spec.djDropSec, 0))}" data-st-dirty="settings"></div>
        <div><label for="shHold_${id}">Show length (s)</label><input id="shHold_${id}" type="number" min="5" max="300" step="0.1" value="${escHtml(num(spec.videoHoldSec, 37))}" data-st-dirty="settings"></div>` : ''}
        <div><label for="shStart_${id}">Song start (s)</label><input id="shStart_${id}" type="number" min="0" step="0.25" value="${escHtml(num(spec.songStartSec, 0))}" data-st-dirty="settings"></div>
        <div><label for="shDur_${id}">Song length (s, 0 = auto)</label><input id="shDur_${id}" type="number" min="0" max="65" step="0.5" value="${escHtml(num(spec.songDurationSec, 15))}" data-st-dirty="settings"></div>
        <div><label for="shFade_${id}">Fade out (s)</label><input id="shFade_${id}" type="number" min="0.3" max="10" step="0.2" value="${escHtml(num(spec.fadeOutSec, 2.5))}" data-st-dirty="settings"></div>
        <div><label for="shFlash_${id}">Intro light flashes (0–6)</label><input id="shFlash_${id}" type="number" min="0" max="6" step="1" value="${escHtml(num(spec.lightsFlashCount, 0))}" data-st-dirty="settings"></div>
      </div>
      <div class="ctrl-row" style="margin-top:0">
        <label class="btn sm sec" style="margin:0;cursor:pointer">Swap song (.mp3/.wav)…<input id="shFile_${id}" type="file" hidden accept=".mp3,.wav,.m4a,.ogg" onchange="uploadShowSong('${id}', this)"></label>
        ${spec.sourceUploaded ? `<button class="btn sm sec" type="button" onclick="clearShowSong('${id}')">Revert to demo track</button>` : ''}
        <span class="st-sub">${spec.sourceUploaded ? `Song: ${escHtml(spec.sourceFile)}` : (vid && spec.videoUploaded ? `Show audio comes from the song video (${escHtml(spec.videoSourceFile)}) — change it under Video &amp; Clips → Song music video` : 'Song: built-in demo track')}</span>
      </div>
    </div>
    ${vid ? `<div class="st-sec">
      <div class="st-sec-h">Title text <span class="st-sub">— shown on the companion screens and over the main video</span></div>
      <div class="st-grid3">
        <div><label for="shCompEye_${id}">Small line above</label><input id="shCompEye_${id}" type="text" value="${escHtml(spec.companionEyebrow || '')}" data-st-dirty="settings"></div>
        <div><label for="shCompHead_${id}">Headline</label><input id="shCompHead_${id}" type="text" value="${escHtml(spec.companionHeadline || '')}" data-st-dirty="settings"></div>
        <div><label for="shCompFoot_${id}">Small line below</label><input id="shCompFoot_${id}" type="text" value="${escHtml(spec.companionFooter || '')}" data-st-dirty="settings"></div>
      </div>
      <div class="st-grid2" style="align-items:center">
        <div><label for="shFootSize_${id}">Footer size (px, 24–64)</label><input id="shFootSize_${id}" type="number" min="24" max="64" step="2" value="${escHtml(num(spec.overlayFooterSize, 32))}" data-st-dirty="settings"></div>
        <div style="padding-top:16px"><label class="st-check"><input id="shOvBg_${id}" type="checkbox" ${spec.overlayBackdrop ? 'checked' : ''} data-st-dirty="settings"> Dark backdrop behind text (boosts readability over bright pyro/lights)</label></div>
      </div>
      <div class="st-sub">Overlay text changes bake locally on the OptiPlex (<span class="api-free">Local · Free</span>).</div>
    </div>` : ''}
    <div class="ctrl-row" style="margin-top:0">
      <button class="btn" type="button" id="stSaveSetBtn_${id}" onclick="stSaveSettings('${id}', this)">💾 Save settings</button>
      <span class="api-free" title="Saving timings, volume, triggers, and room toggles uses 0 API credits">Local · Free</span>
      ${spec.isBuiltIn === false ? `<button class="btn sm red" type="button" id="stDelShowBtn_${id}" onclick="stDeleteShow('${id}', this)">🗑 Delete show</button>` : ''}
      <span class="st-sub">The video only re-bakes if you changed something that is part of it (timing, song, title text…).</span>
    </div>`;
}

/* ---------- Clip slots ---------- */
function _stSlotItems() {
  const inb = _st.inbox;
  const byRole = {};
  const extras = [];
  if (!inb) return { byRole, extras };
  (inb.clips || []).forEach(c => {
    if (['act1', 'act2', 'act3', 'full'].includes(c.role) && !byRole[c.role]) byRole[c.role] = c;
    else extras.push(c);
  });
  if (inb.companion) byRole.companion = inb.companion;
  if (Array.isArray(inb.music) && inb.music.length) byRole.music = inb.music[0];
  return { byRole, extras };
}

function _stRenderSlots(spec) {
  if (!spec) return;
  const box = $('stSlots_' + spec.id);
  if (!box) return;
  if (_st.inboxFor !== spec.id || !_st.inbox) {
    box.innerHTML = '<div class="st-sub">Loading clips…</div>';
    if (spec.id === _rsState.showId && _st.inboxLoading !== spec.id) stLoadInbox(spec.id);
    return;
  }
  const id = escHtml(spec.id);
  const { byRole, extras } = _stSlotItems();
  const drop = Number(spec.djDropSec || 13.67);
  const total = Number(spec.videoHoldSec || 37);
  const d = { drop: drop.toFixed(2), total: total.toFixed(1), a1: Math.min(8, drop * 0.58).toFixed(2) };
  const single = Boolean(_st.inbox.singleVideoMode);
  const html = _ST_ROLE_ORDER.map(role => {
    const c = byRole[role];
    const info = _ST_ROLE_INFO[role];
    const unused = single && ['act1', 'act2', 'act3'].includes(role) && c;
    const fileHtml = c
      ? `${escHtml(c.name)}<br><span>${c.durationSec ? `${c.durationSec} s · ` : ''}${c.sizeMb} MB${c.modifiedAt ? ` · ${_stFmtClock(c.modifiedAt)}` : ''}</span>`
      : '<span>Empty</span>';
    const accept = role === 'music' ? '.wav,.mp3,.m4a,.ogg' : '.mp4,.mov,.mkv,.webm';
    return `
      <div class="st-slot ${c ? 'has' : 'empty'}${unused ? ' unused' : ''}" data-role="${role}">
        <div class="st-slot-h"><span>${info.label}</span>${unused ? '<span class="pill">not used</span>' : ''}</div>
        <div class="st-slot-hint">${unused ? 'The Full show clip takes over' : info.hint(d)}</div>
        <div class="st-slot-file">${fileHtml}</div>
        <div class="st-slot-acts">
          ${c && c.url ? `<button class="btn sm sec" type="button" title="Watch / listen" onclick="stPreviewSlot('${id}','${role}')">▶</button>` : ''}
          <label class="btn sm ${c ? 'sec' : 'ok'}" style="margin:0;cursor:pointer">${c ? 'Replace…' : 'Add…'}<input type="file" hidden accept="${accept}" onchange="stUploadFiles('${id}', this.files, '${role}'); this.value='';"></label>
          ${c ? `<button class="btn sm red" type="button" title="Take this clip out of the show (kept in _replaced)" onclick="stRemoveSlot('${id}','${role}')">✕</button>` : ''}
        </div>
      </div>`;
  }).join('');
  const extraHtml = extras.length
    ? `<div class="st-slot" style="grid-column:1/-1"><div class="st-slot-h"><span>Other clips in this show's inbox</span></div>
        <div class="st-slot-hint">${byRole.act1 || byRole.act2 || byRole.act3 || byRole.full ? 'Not used — rename to act1… / act2… / act3… or remove.' : 'Used in name order as Act 1 → 2 → 3.'}</div>
        <div class="st-slot-file">${extras.map(c => `${escHtml(c.name)} <span>(${c.durationSec}s · ${c.sizeMb} MB)</span>`).join('<br>')}</div></div>`
    : '';
  box.innerHTML = html + extraHtml;
  if (_st.busy) _stBusy(_st.busy);
}

function _stRenderTakes(spec) {
  if (!spec) return;
  const el = $('shTakesList_' + spec.id);
  if (!el || _st.inboxFor !== spec.id || !_st.inbox) return;
  const id = escHtml(spec.id);
  const takes = Array.isArray(_st.inbox.takes) ? _st.inbox.takes : [];
  el.innerHTML = takes.length
    ? takes.map((tk, i) => `
        <div class="st-take">
          <span style="font-weight:700;min-width:110px">${escHtml(tk.label)} (${tk.durationSec}s)</span>
          <audio controls preload="none" src="${escHtml(tk.url)}"></audio>
          <button class="btn sm" type="button" onclick="stLockTakeIdx('${id}', ${i}, this)">🔒 Use this take</button>
        </div>`).join('')
    : '<div class="st-sub">No takes yet — generate 3 above.</div>';
}

// The editor holds ONE show's inbox. Responses for a show that is no longer selected
// (e.g. a bake/upload that finished after Dave switched shows) must never replace it,
// otherwise the selected show's clip slots stay stuck on "Loading clips…".
function _stEnsureDropsDraft(id) {
  if (_st.dropsFor !== id || !Array.isArray(_st.dropsDraft)) {
    const spec = _stSpec(id);
    _st.dropsFor = id;
    _st.dropsDraft = JSON.parse(JSON.stringify((spec && Array.isArray(spec.speechCues)) ? spec.speechCues : []));
  }
  return _st.dropsDraft;
}
function _stPlayheadTargetAndSec() {
  const m = typeof _rsActiveMedia === "function" ? _rsActiveMedia() : null;
  const tAbs = m ? Number(m.currentTime || 0) : 0;
  const drop = Number((_rsState && _rsState.tl && _rsState.tl.dropSec) || 0);
  const target = (drop > 0.2 && tAbs < drop) ? "intro" : "video";
  const atSec = Math.max(0, Number((target === "intro" ? tAbs : (tAbs - drop)).toFixed(2)));
  return { target, atSec, tAbs };
}
function _stRenderDrops(spec) {
  if (!spec) return;
  const box = $("stDropsList_" + spec.id);
  if (!box) return;
  const id = escHtml(spec.id);
  const drops = _stEnsureDropsDraft(spec.id);
  if (!drops.length) {
    box.innerHTML = '<div class="st-sub">No extra drops yet — scrub the preview to the spot you want and click <b>＋ Add drop at playhead</b>.</div>';
    return;
  }
  const st = window._stLastStatus || {};
  const voices = (Array.isArray(st.voices) && st.voices.length) ? st.voices : devRyVoicesCache;
  const files = (_st.inboxFor === spec.id && _st.inbox && Array.isArray(_st.inbox.drops)) ? _st.inbox.drops : [];
  box.innerHTML = drops.map((d, i) => {
    const isFile = d.kind === "file";
    const tgt = d.target === "intro" ? "intro" : "video";
    const atVal = Number(d.atSec || 0).toFixed(2);
    const gDb = Number(d.gainDb || 0);
    const duck = d.duckMusic !== false;
    const effVoice = d.voice || spec.announcerVoice || "";
    const vm = isFile ? { paid: false, text: "Local · Free", title: "Uploaded audio file — 0 API credits" } : stVoiceCreditMeta(effVoice);
    const voiceOpts = `<option value="">Show voice (${escHtml(String(spec.announcerVoice || "default").split(":").pop())})</option>` + buildGroupedVoiceOptionsHtml(voices, d.voice || "");
    const fileOpts = files.length
      ? `<option value="">— pick audio file —</option>` + files.map(f => `<option value="${escHtml(f.filename)}" ${d.audioFile === f.filename ? "selected" : ""}>${escHtml(f.filename)} (${f.durationSec}s)</option>`).join("")
      : `<option value="">No uploaded drops yet — upload one →</option>`;
    const selFileObj = files.find(f => f.filename === d.audioFile);
    const bodyHtml = isFile
      ? `<select aria-label="Drop audio file" onchange="stUpdateDropField('${id}', ${i}, 'audioFile', this.value)">${fileOpts}</select>
         <label class="btn sm sec" style="margin:0;cursor:pointer">Upload .mp3/.wav…<input type="file" hidden accept=".mp3,.wav,.m4a,.ogg" onchange="stUploadDropFile('${id}', ${i}, this)"></label>
         ${selFileObj ? `<audio class="st-drop-audio" controls preload="none" src="${escHtml(selFileObj.url)}"></audio>` : ""}`
      : `<input type="text" placeholder="Type spoken line (e.g. And now... the main event!)" value="${escHtml(d.text || "")}" oninput="stUpdateDropField('${id}', ${i}, 'text', this.value)">
         <select aria-label="Drop voice" onchange="stUpdateDropField('${id}', ${i}, 'voice', this.value)">${voiceOpts}</select>`;
    return `
      <div class="st-drop-row" data-drop-idx="${i}">
        <div class="st-drop-top">
          <select aria-label="Drop type" onchange="stUpdateDropField('${id}', ${i}, 'kind', this.value)">
            <option value="tts" ${!isFile ? "selected" : ""}>🎙 Spoken line (TTS)</option>
            <option value="file" ${isFile ? "selected" : ""}>🔊 Audio / SFX file</option>
          </select>
          <select aria-label="Drop anchor" onchange="stUpdateDropField('${id}', ${i}, 'target', this.value)">
            <option value="video" ${tgt === "video" ? "selected" : ""}>After drop (drop+)</option>
            <option value="intro" ${tgt === "intro" ? "selected" : ""}>From start (0s)</option>
          </select>
          <label class="st-check" style="gap:4px">At <input type="number" min="0" max="300" step="0.1" value="${atVal}" style="width:68px" onchange="stUpdateDropField('${id}', ${i}, 'atSec', Number(this.value || 0))">s</label>
          <button class="btn sm sec" type="button" onclick="stStampDropTime('${id}', ${i})">📍 Use playhead</button>
          <span class="${vm.paid ? "api-cost" : "api-free"}" title="${escHtml(vm.title)}">${escHtml(vm.text)}</span>
          <button class="btn sm red" type="button" style="margin-left:auto" title="Remove drop" onclick="stRemoveDrop('${id}', ${i})">✕</button>
        </div>
        <div class="st-drop-body">${bodyHtml}</div>
        <div class="st-drop-bot">
          <label class="st-check"><input type="checkbox" ${duck ? "checked" : ""} onchange="stUpdateDropField('${id}', ${i}, 'duckMusic', this.checked)"> Duck music</label>
          <label class="st-check" style="gap:4px">Gain <input type="number" min="-12" max="6" step="1" value="${gDb}" style="width:58px" onchange="stUpdateDropField('${id}', ${i}, 'gainDb', Number(this.value || 0))"> dB</label>
        </div>
      </div>`;
  }).join("");
}
function stUpdateDropField(id, idx, field, val) {
  const drops = _stEnsureDropsDraft(id);
  if (!drops[idx]) return;
  drops[idx][field] = val;
  _stMarkDirty("voice");
  if (field === "kind" || field === "voice" || field === "audioFile") {
    const spec = _stSpec(id);
    if (spec) _stRenderDrops(spec);
  }
}
function stAddDropAtPlayhead(id) {
  const sid = id || _rsState.showId;
  const spec = _stSpec(sid);
  if (!spec) return;
  _stShowTab("voice");
  const pos = _stPlayheadTargetAndSec();
  const drops = _stEnsureDropsDraft(sid);
  drops.push({
    id: `drop_${Date.now().toString(36).slice(-5)}`,
    kind: "file",
    target: pos.target,
    atSec: pos.atSec,
    text: "",
    audioFile: "",
    voice: "",
    gainDb: 0,
    duckMusic: true,
    duckGain: 0.22,
  });
  _stMarkDirty("voice");
  _stRenderDrops(spec);
  const wrap = $("stDropsWrap_" + sid);
  if (wrap && typeof wrap.scrollIntoView === "function") wrap.scrollIntoView({ behavior: "smooth", block: "center" });
}
function stStampDropTime(id, idx) {
  const drops = _stEnsureDropsDraft(id);
  if (!drops[idx]) return;
  const pos = _stPlayheadTargetAndSec();
  drops[idx].target = pos.target;
  drops[idx].atSec = pos.atSec;
  _stMarkDirty("voice");
  const spec = _stSpec(id);
  if (spec) _stRenderDrops(spec);
}
function stRemoveDrop(id, idx) {
  const drops = _stEnsureDropsDraft(id);
  drops.splice(idx, 1);
  _stMarkDirty("voice");
  const spec = _stSpec(id);
  if (spec) _stRenderDrops(spec);
}
async function stUploadDropFile(id, idx, inputEl) {
  const f = inputEl && inputEl.files && inputEl.files[0];
  if (inputEl) inputEl.value = "";
  if (!f || _st.busy) return;
  _stBusy("upload");
  _stSetOut(`Uploading audio drop ${f.name}…`, "");
  let r;
  try {
    const fd = new FormData();
    fd.append("file", f);
    fd.append("role", "drop");
    r = await _stJson(await fetch(`/api/shows/${encodeURIComponent(id)}/inbox/upload`, { method: "POST", body: fd }));
  } catch (e) {
    r = { ok: false, error: String(e && e.message || e) };
  } finally {
    _stBusy("");
  }
  if (r && r.ok) {
    _stAdoptInbox(id, r.inbox);
    const drops = _stEnsureDropsDraft(id);
    if (drops[idx]) {
      drops[idx].kind = "file";
      drops[idx].audioFile = r.savedFile;
      if (!drops[idx].text) drops[idx].text = "";
    }
    _stMarkDirty("voice");
    const spec = _stSpec(id);
    if (spec) _stRenderDrops(spec);
    _stSetOut(`✓ Uploaded ${r.savedFile} — click “💾 Save drops & update show” to bake it in.`, "ok");
  } else {
    _stSetOut(`✗ ${(r && r.error) || "Drop upload failed"}`, "err");
  }
}
async function stSaveDrops(id, btn) {
  const drops = _stEnsureDropsDraft(id);
  const cleaned = drops.filter(d => (d.kind === "file" ? Boolean(d.audioFile) : Boolean(String(d.text || "").trim())));
  if (cleaned.length !== drops.length) {
    _stSetOut("⚠ Empty drop row(s) skipped — enter text or pick an audio file first.", "warn");
  }
  const res = await _stSaveConfig(id, { speechCues: cleaned }, "voice", "timed drops");
  if (res && res.ok) {
    _st.dropsFor = id;
    _st.dropsDraft = JSON.parse(JSON.stringify((res.show && res.show.speechCues) || cleaned));
    const spec = _stSpec(id);
    if (spec) { _stRenderDrops(spec); if (_rsState.spec && _rsState.spec.id === id) { _rsState.spec.speechCues = spec.speechCues; _rsRenderCueLanes(); } }
  }
  return res;
}

function _stAdoptInbox(sid, inbox) {
  if (!inbox || sid !== _rsState.showId) return false;
  _st.inbox = inbox;
  _st.inboxFor = sid;
  return true;
}
// Status lines for a show that is no longer on screen go to a toast instead of the editor.
function _stOutFor(id, msg, cls) {
  if (id === _rsState.showId) _stSetOut(msg, cls);
  else if (msg) showToast(msg, cls === 'err' ? 'err' : 'ok');
}

async function stLoadInbox(id) {
  const sid = id || _rsState.showId;
  if (!sid) return null;
  _st.inboxLoading = sid;
  try {
    const r = await _stJson(await fetch(`/api/shows/${encodeURIComponent(sid)}/inbox`));
    if (!r || !r.ok) {
      if (_rsState.showId === sid) _stSetOut(`✗ Could not read this show's clips: ${(r && r.error) || 'error'}`, 'err');
      return null;
    }
    if (_stAdoptInbox(sid, r)) {
      const spec = _stSpec(sid);
      if (spec) {
        _stRenderSlots(spec);
        _stRenderTakes(spec);
        _stRenderDrops(spec);
      }
    }
    if (r.clipGenJob && r.clipGenJob.running && !_clipGenPollTimers[sid]) pollShowClipsJob(sid, $('shGenClipsBtn_' + sid));
    return r;
  } catch (e) {
    if (_rsState.showId === sid) _stSetOut(`✗ Inbox scan failed: ${e}`, 'err');
    return null;
  } finally {
    if (_st.inboxLoading === sid) _st.inboxLoading = '';
  }
}
function scanShowInbox(id) { return stLoadInbox(id); }

function stPreviewSlot(id, role) {
  const { byRole } = _stSlotItems();
  const c = byRole[role];
  const box = $('stClipPlayer_' + id);
  if (!c || !c.url || !box) return;
  const isAudio = role === 'music';
  box.hidden = false;
  box.innerHTML = `${isAudio ? `<audio controls autoplay src="${escHtml(c.url)}" style="width:100%;margin-top:30px"></audio>` : `<video controls autoplay playsinline src="${escHtml(c.url)}"></video>`}
    <span class="st-clip-cap">${escHtml(_ST_ROLE_INFO[role].label)} · ${escHtml(c.name)}</span>
    <button class="btn sm sec st-clip-x" type="button" onclick="stClosePreview('${escHtml(id)}')">✕ Close</button>`;
}
function stClosePreview(id) {
  const box = $('stClipPlayer_' + id);
  if (!box) return;
  box.querySelectorAll('video,audio').forEach(m => { try { m.pause(); m.removeAttribute('src'); m.load(); } catch {} });
  box.innerHTML = '';
  box.hidden = true;
}

async function stRemoveSlot(id, role) {
  if (_st.busy) return;
  const { byRole } = _stSlotItems();
  const c = byRole[role];
  if (!c) return;
  if (!confirm(`Take “${c.name}” out of the ${_ST_ROLE_INFO[role].label} slot?\n(It is moved to the inbox's _replaced folder, not deleted.)`)) return;
  stClosePreview(id);
  const r = await _stPost(`/api/shows/${encodeURIComponent(id)}/inbox/remove`, { filename: c.name });
  if (r && r.ok) {
    _stAdoptInbox(id, r.inbox);
    await loadShows();
    const spec = _stSpec(id);
    const auto = $('stAutoBake_' + id) ? $('stAutoBake_' + id).checked : _st.autoBake;
    const hasClips = Boolean(r.inbox && Array.isArray(r.inbox.clips) && r.inbox.clips.length);
    if (auto && hasClips && spec && spec.videoModeResolved === 'clips' && spec.videoStale && id === _rsState.showId) {
      await stBake(id, null, { prefix: `✓ Removed ${c.name} · ` });
    } else if (!hasClips && spec && spec.threeScreenVideo) {
      _stSetOut(`✓ Removed ${c.name}. This show has no clips left — add some, or switch the main video to “Song music video”.`, 'warn');
    } else {
      _stSetOut(`✓ Removed ${c.name}.${spec && spec.videoStale ? ' Click “⚡ Bake show video” when you’re done changing clips.' : ''}`, spec && spec.videoStale ? 'warn' : 'ok');
    }
  } else {
    _stSetOut(`✗ ${(r && r.error) || 'Remove failed'}`, 'err');
  }
}

function stHandleDrop(ev, id) {
  ev.preventDefault();
  if (ev.currentTarget) ev.currentTarget.classList.remove('drag');
  const files = ev.dataTransfer && ev.dataTransfer.files;
  if (files && files.length) stUploadFiles(id, files, 'auto');
}
function handleInboxDrop(ev, showId) { return stHandleDrop(ev, showId); }

async function stUploadFiles(id, fileList, role) {
  const files = Array.from(fileList || []);
  if (!files.length) return;
  if (_st.busy) { _stSetOut('Please wait for the current job to finish…', 'warn'); return; }
  stClosePreview(id);
  _stBusy('upload');
  let changed = 0, unchanged = 0, failed = 0;
  const notes = [];
  try {
    for (let i = 0; i < files.length; i++) {
      const f = files[i];
      _stSetOut(`Uploading ${i + 1}/${files.length}: ${f.name} (${(f.size / 1048576).toFixed(1)} MB)…`, '');
      const fd = new FormData();
      fd.append('file', f);
      fd.append('role', role || 'auto');
      let r;
      try {
        r = await _stJson(await fetch(`/api/shows/${encodeURIComponent(id)}/inbox/upload`, { method: 'POST', body: fd }));
      } catch (e) {
        r = { ok: false, error: String(e && e.message || e) };
      }
      if (r && r.ok) {
        if (r.unchanged) unchanged++; else changed++;
        const lbl = (_ST_ROLE_INFO[r.role] && _ST_ROLE_INFO[r.role].label) || r.savedFile;
        let note = `${f.name} → ${lbl}`;
        if (r.unchanged) note += ' (identical, already there)';
        if (Array.isArray(r.replaced) && r.replaced.length) note += ` (old ${r.replaced.join(', ')} set aside)`;
        notes.push(note);
        if (_stAdoptInbox(id, r.inbox)) _stRenderSlots(_stSpec(id));
      } else {
        failed++;
        notes.push(`✗ ${f.name}: ${(r && r.error) || 'upload failed'}`);
      }
    }
  } finally {
    _stBusy('');
  }
  await loadShows();
  const summary = notes.join(' · ');
  const auto = $('stAutoBake_' + id) ? $('stAutoBake_' + id).checked : _st.autoBake;
  const spec = _stSpec(id);
  // Re-selecting the same clips must still fix an out-of-date show video (that was the
  // original "I picked the MP4s again and the preview never changed" trap).
  const staleClips = Boolean(spec && spec.videoStale && spec.videoModeResolved === 'clips');
  if ((changed > 0 || staleClips) && !failed && auto && id === _rsState.showId) {
    await stBake(id, null, { prefix: `${summary} · ` });
    return;
  }
  let tail = '';
  if (changed > 0) tail = ' — click “⚡ Bake show video” to update the preview.';
  else if (!failed && spec && spec.videoStale) tail = ' — nothing new, but the show video is out of date: click “⚡ Bake show video”.';
  else if (!failed) tail = ' — nothing changed; the show video already uses these clips.';
  _stOutFor(id, summary + tail, failed ? 'err' : (changed ? 'warn' : 'ok'));
}

async function stBake(id, btn, opts = {}) {
  if (_st.busy) return;
  const preset = ($('shBakePreset_' + id) && $('shBakePreset_' + id).value) || 'sphere_gold';
  _stBusy('bake');
  const stop = _stTicker(`${opts.prefix || ''}Baking the show video from your clips (about a minute)`);
  let r;
  try {
    r = await _stPost(`/api/shows/${encodeURIComponent(id)}/inbox/bake`, { preset, force: true });
  } finally {
    stop();
    _stBusy('');
  }
  if (r && r.status) renderShows(r.status); else await loadShows();
  if (id === _rsState.showId) await stLoadInbox(id);
  if (r && r.ok) {
    const where = id === _rsState.showId ? 'the Room Preview now plays the new video' : 'select it to preview';
    if (id === _rsState.showId) _stSetOut(`${opts.prefix || ''}✓ Baked ${r.sizeMb} MB · ${r.totalDurationSec} s — ${where}.`, 'ok');
    showToast(`✓ Baked ${(_stSpec(id) && _stSpec(id).name) || id} (${r.sizeMb} MB)`, 'ok');
  } else {
    if (id === _rsState.showId) _stSetOut(`${opts.prefix || ''}✗ Bake failed: ${(r && r.error) || 'error'}`, 'err');
    showToast(`✗ ${(r && r.error) || 'Bake failed'}`, 'err');
  }
  return r;
}
function bakeShowInbox(id, btn) { return stBake(id, btn); }

async function stRebuildVideo(id, btn) {
  if (_st.busy) return;
  const spec = _stSpec(id);
  const clips = spec && spec.videoModeResolved === 'clips';
  _stBusy('bake');
  const stop = _stTicker(clips ? 'Re-baking the show video from your clips' : 'Rebuilding the show (voice mix + video)');
  let r;
  try {
    r = await _stPost(`/api/shows/${encodeURIComponent(id)}/rebuild`, {});
  } finally {
    stop();
    _stBusy('');
  }
  if (r && r.status) renderShows(r.status); else await loadShows();
  const mm = r && r.multimedia;
  if (r && r.ok && (!mm || mm.ok !== false)) {
    const extra = mm && mm.ok ? ` (${mm.sizeMb} MB · ${mm.totalDurationSec} s)` : '';
    _stSetOut(`✓ Rebuilt${extra} — the Room Preview is up to date.`, 'ok');
  } else {
    _stSetOut(`✗ Rebuild failed: ${(mm && mm.error) || (r && r.error) || 'error'}`, 'err');
  }
  return r;
}
async function rebuildShow(id) { return stRebuildVideo(id, null); }

function _stBuildMsg(r) {
  const b = (r && r.build) || {};
  if (b.skipped) return ' Nothing that affects the audio/video changed, so it was not rebuilt.';
  const mm = b.multimedia;
  if (!mm) return '';
  if (mm.cached) return ' The video was already up to date.';
  if (mm.ok === false) return ` ⚠ Video rebuild failed: ${mm.error || 'error'}`;
  return ` Video rebuilt (${mm.sizeMb || '?'} MB · ${mm.totalDurationSec || '?'} s).`;
}

async function _stSaveConfig(id, body, pane, label) {
  if (_st.busy) return null;
  _stBusy('save');
  const stop = _stTicker(`Saving ${label} (re-voicing / re-baking only if needed)`);
  let r;
  try {
    r = await _stPost(`/api/shows/${encodeURIComponent(id)}/config`, { ...body, rebuild: 'auto' });
  } finally {
    stop();
    _stBusy('');
  }
  if (r && r.ok) {
    if (pane) _st.dirty[pane] = false;
    _stRenderDirtyPill();
    if (r.status) renderShows(r.status); else await loadShows();
    stSyncEditor(true);
    _stSetOut(`✓ Saved ${label}.${_stBuildMsg(r)}`, (r.build && r.build.multimedia && r.build.multimedia.ok === false) ? 'warn' : 'ok');
  } else {
    _stSetOut(`✗ Save failed: ${(r && r.error) || 'error'}`, 'err');
  }
  return r;
}

async function stSaveVoice(id, btn) {
  const body = {};
  if ($('shAnn_' + id)) body.announcerText = $('shAnn_' + id).value.trim();
  if ($('shVoice_' + id) && $('shVoice_' + id).value) body.announcerVoice = $('shVoice_' + id).value;
  if ($('shStyle_' + id)) body.voiceStyle = $('shStyle_' + id).value.trim();
  return _stSaveConfig(id, body, 'voice', 'voice');
}
async function saveShowConfig(id, btn) { return stSaveSettings(id, btn); }

async function stSaveSettings(id, btn) {
  const g = (p) => $(p + id);
  const n = (p, d) => { const el = g(p); if (!el) return undefined; const v = String(el.value).trim(); return v === '' ? d : Number(v); };
  const body = {};
  if (g('shName_') && g('shName_').value.trim()) body.name = g('shName_').value.trim();
  if (g('shEnabled_')) body.enabled = g('shEnabled_').checked;
  if (g('shTrig_')) body.triggersText = g('shTrig_').value;
  if (g('shVol_')) body.denonVol = n('shVol_', 70);
  if (g('shMode_')) body.cubeMode = g('shMode_').value;
  if (g('shTheater_')) body.theaterScene = g('shTheater_').value || '';
  if (g('shFogSec_')) body.fogBurstSec = n('shFogSec_', 0);
  if (g('shLightsOut_')) body.lightsOut = g('shLightsOut_').checked;
  if (g('shKeepDark_')) body.keepLightsOff = g('shKeepDark_').checked;
  if (g('shFog_')) body.triggerFog = g('shFog_').checked;
  if (g('shCheer_')) body.addCheer = g('shCheer_').checked;
  if (g('shDrop_')) body.djDropSec = n('shDrop_', 0);
  if (g('shHold_')) body.videoHoldSec = n('shHold_', 37);
  if (g('shStart_')) body.songStartSec = n('shStart_', 0);
  if (g('shDur_')) body.songDurationSec = n('shDur_', 0);
  if (g('shFade_')) body.fadeOutSec = n('shFade_', 2.5);
  if (g('shFlash_')) body.lightsFlashCount = Math.max(0, Math.min(6, Math.round(n('shFlash_', 0))));
  if (g('shCompEye_')) body.companionEyebrow = g('shCompEye_').value.trim();
  if (g('shCompHead_')) body.companionHeadline = g('shCompHead_').value.trim();
  if (g('shCompFoot_')) body.companionFooter = g('shCompFoot_').value.trim();
  if (g('shFootSize_')) body.overlayFooterSize = Math.max(24, Math.min(64, Math.round(n('shFootSize_', 32))));
  if (g('shOvBg_')) body.overlayBackdrop = g('shOvBg_').checked;
  if (body.denonVol != null && (body.denonVol < 30 || body.denonVol > 75)) {
    _stSetOut('✗ Denon volume must be between 30 and 75.', 'err');
    return null;
  }
  return _stSaveConfig(id, body, 'settings', 'settings');
}

async function stDeleteShow(id, btn) {
  if (_st.busy) return;
  const spec = _stSpec(id);
  const nm = (spec && spec.name) || id;
  if (!confirm(`Delete custom show “${nm}” and its inbox clips/rendered files?\nThis cannot be undone.`)) return;
  _stBusy('save');
  let r;
  try {
    r = await _stJson(await fetch(`/api/shows/${encodeURIComponent(id)}`, { method: 'DELETE' }));
  } catch (e) {
    r = { ok: false, error: String(e && e.message || e) };
  } finally {
    _stBusy('');
  }
  if (r && r.ok) {
    _st.dirty = { voice: false, settings: false };
    _rsCuesDirty = false;
    if (r.status) renderShows(r.status); else await loadShows();
    const next = (latestShowsList.find(s => s.id === 'jenna_walkin') || latestShowsList[0]);
    if (next) stSelectShow(next.id, { force: true });
    showToast(`🗑 Deleted ${nm}`, 'ok');
  } else {
    _stSetOut(`✗ ${(r && r.error) || 'Delete failed'}`, 'err');
  }
}

async function stSetVideoMode(id, mode) {
  if (_st.busy) { stSyncEditor(true); return; }
  const r = await _stPost(`/api/shows/${encodeURIComponent(id)}/config`, { videoMode: mode, rebuild: false });
  if (r && r.ok) {
    if (r.status) renderShows(r.status); else await loadShows();
    const spec = _stSpec(id);
    const lbl = { auto: 'Auto', clips: 'AI / Flow clips', source: 'Song music video' }[mode] || mode;
    _stSetOut(`✓ Main video source: ${lbl}.${spec && spec.videoStale ? ' Click the button in the yellow bar above to rebuild the video with it.' : ''}`, spec && spec.videoStale ? 'warn' : 'ok');
  } else {
    _stSetOut(`✗ ${(r && r.error) || 'Could not change the video source'}`, 'err');
    stSyncEditor(true);
  }
}

async function stFetchYoutube(id, btn) {
  if (_st.busy) return;
  const url = ($('shYt_' + id) && $('shYt_' + id).value.trim()) || '';
  _stBusy('save');
  const stop = _stTicker('Downloading the YouTube video & rebuilding');
  let r;
  try {
    const s = await _stPost(`/api/shows/${encodeURIComponent(id)}/config`, { youtubeUrl: url, rebuild: false });
    r = (s && s.ok) ? await _stPost(`/api/shows/${encodeURIComponent(id)}/fetch-video`, {}) : s;
  } finally {
    stop();
    _stBusy('');
  }
  await loadShows();
  _stSetOut(r && r.ok ? '✓ Downloaded the song video and rebuilt the show.' : `✗ ${(r && r.error) || 'Download failed'}`, r && r.ok ? 'ok' : 'err');
}

async function stUploadSourceVideo(id, inputEl) {
  const f = inputEl && inputEl.files && inputEl.files[0];
  if (inputEl) inputEl.value = '';
  if (!f || _st.busy) return;
  _stBusy('upload');
  const stop = _stTicker(`Uploading ${f.name} & rebuilding the show`);
  let r;
  try {
    const fd = new FormData();
    fd.append('file', f);
    r = await _stJson(await fetch(`/api/shows/${encodeURIComponent(id)}/upload-video`, { method: 'POST', body: fd }));
  } catch (e) {
    r = { ok: false, error: String(e) };
  } finally {
    stop();
    _stBusy('');
  }
  if (r && r.status) renderShows(r.status); else await loadShows();
  _stSetOut(r && r.ok ? `✓ Song video set to ${f.name}.${_stBuildMsg(r)}` : `✗ ${(r && r.error) || 'Upload failed'}`, r && r.ok ? 'ok' : 'err');
}

async function uploadShowSong(id, inputEl) {
  const file = inputEl && inputEl.files && inputEl.files[0];
  if (inputEl) inputEl.value = '';
  if (!file || _st.busy) return;
  _stBusy('upload');
  const stop = _stTicker(`Uploading & trimming ${file.name}`);
  let r;
  try {
    const fd = new FormData();
    fd.append('file', file);
    if ($('shStart_' + id)) fd.append('songStartSec', $('shStart_' + id).value || '0');
    if ($('shDur_' + id)) fd.append('songDurationSec', $('shDur_' + id).value || '15');
    r = await _stJson(await fetch(`/api/shows/${encodeURIComponent(id)}/upload`, { method: 'POST', body: fd }));
  } catch (e) {
    r = { ok: false, error: String(e) };
  } finally {
    stop();
    _stBusy('');
  }
  if (r && r.status) renderShows(r.status); else await loadShows();
  stSyncEditor(true);
  _stSetOut(r && r.ok ? `✓ Song swapped to ${file.name}.${_stBuildMsg(r)}` : `✗ ${(r && r.error) || 'Upload failed'}`, r && r.ok ? 'ok' : 'err');
}

async function clearShowSong(id) {
  if (_st.busy) return;
  if (!confirm('Go back to the built-in demo track for this show?')) return;
  const r = await _stSaveConfig(id, { clearSource: true }, null, 'song');
  return r;
}

/* ---------- Voice takes ---------- */
async function genShowTakes(id, btn) {
  if (_st.busy) return;
  const eng = ($('shTakeEng_' + id) && $('shTakeEng_' + id).value) || 'gemini';
  const txt = ($('shAnn_' + id) && $('shAnn_' + id).value.trim()) || '';
  const style = ($('shStyle_' + id) && $('shStyle_' + id).value.trim()) || '';
  _stBusy('gen');
  const stop = _stTicker(`Generating 3 ${eng} takes`);
  let r;
  try {
    r = await _stPost(`/api/shows/${encodeURIComponent(id)}/inbox/takes`, { engine: eng, text: txt, voiceStyle: style });
  } finally {
    stop();
    _stBusy('');
  }
  await stLoadInbox(id);
  _stSetOut(r && r.ok ? `✓ Generated ${(r.takes || []).length} takes — listen below, then “Use this take”.` : `✗ ${(r && r.error) || 'Take generation failed'}`, r && r.ok ? 'ok' : 'err');
}

async function stLockTakeIdx(id, idx, btn) {
  const tk = _st.inbox && Array.isArray(_st.inbox.takes) ? _st.inbox.takes[idx] : null;
  if (!tk) return;
  return lockShowTake(id, tk.filename, btn);
}

async function lockShowTake(id, filename, btn) {
  if (_st.busy) return;
  _stBusy('save');
  const r = await _stPost(`/api/shows/${encodeURIComponent(id)}/inbox/lock-take`, { filename });
  _stBusy('');
  if (!r || !r.ok) { _stSetOut(`✗ ${(r && r.error) || 'Lock failed'}`, 'err'); return; }
  await loadShows();
  await stLoadInbox(id);
  _stSetOut(`🔒 Locked ${filename}. Updating the show with it…`, 'ok');
  await stRebuildVideo(id, null);
}

async function stUnlockTake(id, btn) {
  if (_st.busy) return;
  if (!confirm('Stop using the locked take? The show goes back to speaking the script with the selected voice. (The take stays in the list so you can lock it again.)')) return;
  return _stSaveConfig(id, { clearCustomIntroVoice: true }, null, 'voice (locked take removed)');
}

/* ---------- AI clip generation (Veo 3.1 / Omni) ---------- */
function _formatClipGenProgress(job) {
  const clips = (job && job.clips) || {};
  const parts = ['act1', 'act2', 'act3', 'companion']
    .filter(k => clips[k])
    .map(k => `${k.toUpperCase()}: ${clips[k].stage}${clips[k].detail ? ' (' + clips[k].detail + ')' : ''}`);
  return parts.length ? `✨ Generating clips… ${parts.join(' · ')}` : '✨ Generating AI clips…';
}

async function pollShowClipsJob(id, btn, failCount = 0) {
  if (_clipGenPollTimers[id]) { clearTimeout(_clipGenPollTimers[id]); delete _clipGenPollTimers[id]; }
  const show = (msg, cls) => { if (_rsState.showId === id) _stSetOut(msg, cls); };
  try {
    const job = await _stJson(await fetch(`/api/shows/${encodeURIComponent(id)}/inbox/generate`));
    const b = $('shGenClipsBtn_' + id) || btn;
    if (job && job.running) {
      if (b) b.disabled = true;
      show(_formatClipGenProgress(job), '');
      _clipGenPollTimers[id] = setTimeout(() => pollShowClipsJob(id, b, 0), 3500);
      return;
    }
    if (b) b.disabled = false;
    if (job && job.status === 'completed') {
      const nClips = ((job.result && job.result.clips) || []).length || 4;
      await stLoadInbox(id);
      await loadShows();
      showToast(`✓ Generated ${nClips} AI clips for ${id}`, 'ok');
      const auto = $('stAutoBake_' + id) ? $('stAutoBake_' + id).checked : _st.autoBake;
      if (auto && _rsState.showId === id && !_st.busy) {
        await stBake(id, null, { prefix: `✓ Generated ${nClips} clips (${job.elapsedSec || 0}s) · ` });
      } else {
        show(`✓ Generated ${nClips} AI clips (${job.elapsedSec || 0}s) — click “⚡ Bake show video”.`, 'ok');
      }
    } else if (job && job.status === 'failed') {
      show(`✗ ${job.error || 'AI clip generation failed'}`, 'err');
      showToast(`✗ ${job.error || 'AI clip generation failed'}`, 'err');
      await stLoadInbox(id);
    }
  } catch {
    const b = $('shGenClipsBtn_' + id) || btn;
    if (failCount < 4) {
      show(`✨ Reconnecting to the clip job (${failCount + 1}/4)…`, 'warn');
      _clipGenPollTimers[id] = setTimeout(() => pollShowClipsJob(id, b, failCount + 1), 4000);
      return;
    }
    if (b) b.disabled = false;
    show('✗ Lost connection while checking the clip job — reopen the show to check again.', 'err');
  }
}

async function genShowClips(id, btn) {
  const preset = ($('shBakePreset_' + id) && $('shBakePreset_' + id).value) || 'sphere_gold';
  const engine = ($('shVidEng_' + id) && $('shVidEng_' + id).value) || 'auto';
  const resolution = ($('shVidRes_' + id) && $('shVidRes_' + id).value) || '1080p';
  const engLabel = engine === 'veo31' ? 'Vertex Veo 3.1 Flagship' : (engine === 'veo31_fast' ? 'Vertex Veo 3.1 Fast' : 'Gemini Omni 1.2 Flash');
  if (!confirm(`Generate 4 new clips with ${engLabel} (${resolution})? This replaces this show's current Act 1–3 and companion clips.`)) return;
  if (btn) btn.disabled = true;
  _stSetOut(`✨ Submitting clips via ${engLabel} (${resolution})…`, '');
  const r = await _stPost(`/api/shows/${encodeURIComponent(id)}/inbox/generate`, { preset, engine, resolution });
  if (!r.ok && !r.running) {
    _stSetOut(`✗ ${r.error || 'AI clip generation failed'}`, 'err');
    if (btn) btn.disabled = false;
    return;
  }
  if (r.running) {
    _stSetOut(_formatClipGenProgress(r), '');
    _clipGenPollTimers[id] = setTimeout(() => pollShowClipsJob(id, btn, 0), 3000);
    return;
  }
  if (btn) btn.disabled = false;
  await stLoadInbox(id);
}

async function saveVeoPrompts(showId) {
  const prompts = {};
  ['act1', 'act2', 'act3', 'companion'].forEach(r => {
    const el = $(`shVeoP_${showId}_${r}`);
    if (el && el.value.trim()) prompts[r] = el.value.trim();
  });
  const res = await _stPost(`/api/shows/${encodeURIComponent(showId)}/config`, { veoPrompts: prompts, rebuild: false });
  if (res && res.ok) {
    const spec = _stSpec(showId);
    if (spec) spec.veoPrompts = (res.show && res.show.veoPrompts) || prompts;
    _st.renderedKey = _stEditKey(spec);
  }
  _stSetOut((res && res.ok) ? '✓ Saved Veo/Flow prompts.' : `✗ ${(res && res.error) || 'Save failed'}`, (res && res.ok) ? 'ok' : 'err');
}

async function regenSingleVeoAct(showId, role, btn) {
  const eng = ($('shVidEng_' + showId) && $('shVidEng_' + showId).value) || 'auto';
  const resVal = ($('shVidRes_' + showId) && $('shVidRes_' + showId).value) || (role === 'companion' ? '720p' : '1080p');
  const prompts = {};
  const el = $(`shVeoP_${showId}_${role}`);
  if (el && el.value.trim()) prompts[role] = el.value.trim();
  if (!confirm(`Regenerate only the ${role} clip with ${eng} (${resVal})? It replaces the current ${role} clip.`)) return;
  if (btn) btn.disabled = true;
  _stSetOut(`Regenerating ${role} via ${eng} (${resVal})…`, '');
  const r = await _stPost(`/api/shows/${encodeURIComponent(showId)}/inbox/generate`, { engine: eng, resolution: resVal, only: [role], prompts, overwrite: true, autoBake: false });
  if (btn) btn.disabled = false;
  if (r && (r.ok || r.running)) {
    _stSetOut(`✓ Started the ${role} regen job (${eng} @ ${resVal}).`, 'ok');
    _clipGenPollTimers[showId] = setTimeout(() => pollShowClipsJob(showId, $('shGenClipsBtn_' + showId), 0), 3000);
  } else {
    _stSetOut(`✗ ${(r && r.error) || 'Regen failed'}`, 'err');
  }
}

async function applyCompanionFromLib(showId) {
  if (_st.busy) return;
  const sel = $('shCompLib_' + showId);
  const fname = sel ? sel.value : '';
  if (!fname) { _stSetOut('Pick a companion clip from the list first.', 'warn'); return; }
  _stSetOut(`Applying ${fname}…`, '');
  const r = await _stPost(`/api/shows/${encodeURIComponent(showId)}/companion/apply`, { filename: fname });
  if (r && r.ok) {
    await loadShows();
    await stLoadInbox(showId);
    _stSetOut(`✓ Companion set to ${fname} — the companion screens in the preview now show it.`, 'ok');
  } else {
    _stSetOut(`✗ ${(r && r.error) || 'Apply failed'}`, 'err');
  }
}

function copyVeoPrompt(showId, role) {
  const el = $(`shVeoP_${showId}_${role}`);
  if (!el) return;
  if (navigator.clipboard) navigator.clipboard.writeText(el.value || '').catch(() => {});
  _stSetOut(`Copied the ${role} prompt.`, 'ok');
}

/* ---------- One-time wiring ---------- */
document.querySelectorAll('#stEditorCard .st-tab').forEach(b => {
  b.addEventListener('click', () => _stShowTab(b.getAttribute('data-st-tab')));
});
window.addEventListener('beforeunload', (e) => {
  if (_stIsDirty() || _rsCuesDirty) { e.preventDefault(); e.returnValue = ''; }
});
"""
