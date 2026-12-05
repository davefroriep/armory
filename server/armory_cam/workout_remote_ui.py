"""Interactive two-way Armory Fit Workout Remote UI served at `/remote`."""

WORKOUT_REMOTE_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Armory Workout Remote · The Armory</title>
<style>
  :root{
    --bg:#080c12;--card:#111824;--inset:#0b1018;--line:#223044;
    --fg:#eef4fb;--mut:#8ca0b8;--blue:#2ea0ff;--green:#22c55e;
    --amber:#f59e0b;--red:#ef4444;--purple:#a855f7;
  }
  *{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
  [hidden]{display:none!important}
  body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.42 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;padding-bottom:44px}
  a{color:inherit;text-decoration:none}
  .head{position:sticky;top:0;z-index:30;background:rgba(8,12,18,.94);backdrop-filter:blur(10px);border-bottom:1px solid var(--line);padding:10px 16px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
  .head-l{display:flex;align-items:center;gap:10px;min-width:0;flex-wrap:wrap}
  .brand{font-weight:950;font-size:16px;letter-spacing:.04em;color:#fff;white-space:nowrap}
  .pill{display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border-radius:999px;font-size:11px;font-weight:800;letter-spacing:.03em;background:#182232;color:var(--mut);border:1px solid var(--line);white-space:nowrap}
  .pill.ok{background:rgba(34,197,94,.16);border-color:rgba(34,197,94,.45);color:#86efac}
  .pill.warn{background:rgba(245,158,11,.18);border-color:rgba(245,158,11,.45);color:#fde68a}
  .pill.err{background:rgba(239,68,68,.16);border-color:rgba(239,68,68,.45);color:#fca5a5}
  .pill.live{background:rgba(46,160,255,.16);border-color:rgba(46,160,255,.45);color:#93c5fd}
  .pill.hr{background:rgba(239,68,68,.14);border-color:rgba(239,68,68,.38);color:#fda4af;font-variant-numeric:tabular-nums}
  .clk{font-weight:900;font-size:15px;font-variant-numeric:tabular-nums;color:#dbeafe;background:var(--inset);border:1px solid var(--line);border-radius:8px;padding:4px 10px}
  .head-r{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
  .btn{border:1px solid var(--line);background:#162233;color:var(--fg);font:700 13px/1.2 inherit;border-radius:10px;padding:8px 12px;min-height:38px;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:6px;transition:transform .06s ease,border-color .14s ease,background-color .14s ease;user-select:none;white-space:nowrap}
  .btn:hover{border-color:#3a5273;background:#1c2b40}
  .btn:active{transform:scale(.97)}
  .btn:disabled{opacity:.48;cursor:not-allowed;transform:none}
  .btn.sm{min-height:32px;padding:5px 10px;font-size:12px;border-radius:8px}
  .btn.ok{background:rgba(34,197,94,.18);border-color:rgba(34,197,94,.52);color:#bbf7d0}
  .btn.ok:hover{background:rgba(34,197,94,.28)}
  .btn.pri{background:rgba(46,160,255,.20);border-color:rgba(46,160,255,.55);color:#e0f2fe}
  .btn.pri:hover{background:rgba(46,160,255,.30)}
  .btn.amber{background:rgba(245,158,11,.18);border-color:rgba(245,158,11,.52);color:#fde68a}
  .btn.red{background:rgba(239,68,68,.16);border-color:rgba(239,68,68,.50);color:#fecaca}
  .wrap{max-width:1040px;margin:0 auto;padding:14px 16px}
  .banner{background:rgba(245,158,11,.12);border:1px solid rgba(245,158,11,.4);color:#fde68a;border-radius:12px;padding:11px 14px;margin-bottom:14px;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;font-weight:700}
  .card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 15px;margin-bottom:14px}
  .card-hd{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:10px}
  .eyebrow{font-size:11px;font-weight:900;letter-spacing:.08em;text-transform:uppercase;color:#7cc4ff}
  .sub{font-size:12px;color:var(--mut)}
  .slot-list{display:flex;flex-direction:column;gap:8px}
  .slot-row{display:flex;align-items:center;justify-content:space-between;gap:12px;background:var(--inset);border:1px solid var(--line);border-radius:11px;padding:10px 12px;flex-wrap:wrap}
  .slot-row.done{opacity:.78;border-color:rgba(34,197,94,.32)}
  .slot-info{min-width:0;flex:1}
  .slot-title{font-weight:850;font-size:15px;color:#fff}
  .slot-meta{font-size:12px;color:var(--mut);margin-top:2px}
  .routine-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:10px}
  .r-card{background:var(--inset);border:1px solid var(--line);border-radius:12px;padding:11px 12px;display:flex;flex-direction:column;justify-content:space-between;gap:10px}
  .r-name{font-weight:850;font-size:15px;color:#fff}
  .r-prev{font-size:12px;color:var(--mut);margin-top:3px;line-height:1.35}
  .act-bar{position:sticky;top:56px;z-index:25;background:rgba(17,24,36,.95);backdrop-filter:blur(10px);border:1px solid var(--line);border-radius:14px;padding:11px 13px;margin-bottom:12px;display:flex;flex-direction:column;gap:10px;box-shadow:0 10px 26px rgba(0,0,0,.35)}
  .act-top{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
  .sess-title{font-size:18px;font-weight:950;color:#fff;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
  .act-btns{display:flex;align-items:center;gap:7px;flex-wrap:wrap}
  .timer-bar{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;background:#0d1828;border:1px solid rgba(46,160,255,.45);border-radius:10px;padding:8px 11px}
  .timer-bar.over{background:#221216;border-color:rgba(245,158,11,.6)}
  .timer-bar.hold{background:#121f18;border-color:rgba(34,197,94,.55)}
  .timer-lbl{font-weight:850;font-size:13px;display:flex;align-items:center;gap:8px}
  .timer-val{font-size:18px;font-weight:950;font-variant-numeric:tabular-nums;color:#fff}
  .ex-card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px 14px;margin-bottom:12px}
  .ex-card.cur{border-color:rgba(46,160,255,.5)}
  .ex-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:8px}
  .ex-name{font-size:16px;font-weight:900;color:#fff;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
  .ss-badge{font-size:10px;font-weight:900;letter-spacing:.06em;padding:2px 7px;border-radius:999px;background:rgba(168,85,247,.2);border:1px solid rgba(168,85,247,.45);color:#e9d5ff}
  .rx-line{font-size:12px;color:#93c5fd;font-weight:700}
  .set-head,.set-row{display:grid;grid-template-columns:44px minmax(92px,1.1fr) 88px 88px 74px 44px;gap:7px;align-items:center}
  .set-head{font-size:10px;font-weight:900;letter-spacing:.07em;text-transform:uppercase;color:var(--mut);padding:0 4px 6px}
  .set-row{background:var(--inset);border:1px solid var(--line);border-radius:10px;padding:6px;margin-bottom:6px;transition:border-color .14s ease,background-color .14s ease}
  .set-row.cur{border-color:var(--blue);background:#0f1d30}
  .set-row.done{border-color:rgba(34,197,94,.42);background:rgba(34,197,94,.07)}
  .set-lbl{font-weight:900;font-size:13px;text-align:center;color:#cbd5e1;display:flex;align-items:center;justify-content:center;gap:4px;cursor:pointer}
  .cam-dot{width:8px;height:8px;border-radius:50%;display:inline-block;flex-shrink:0}
  .cam-dot.rec{background:var(--red);box-shadow:0 0 8px rgba(239,68,68,.9)}
  .cam-dot.saving{background:var(--amber)}
  .cam-dot.ready{background:var(--blue)}
  .prev-txt{font-size:12px;color:var(--mut);font-variant-numeric:tabular-nums;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding:0 4px}
  .num-inp,.rpe-sel{width:100%;height:36px;border-radius:8px;border:1px solid var(--line);background:#121b29;color:#fff;font:800 14px/1 inherit;text-align:center;font-variant-numeric:tabular-nums;padding:0 4px;outline:none}
  .num-inp.auto{color:#93a5bc;border-style:dashed}
  .num-inp:focus,.rpe-sel:focus{border-color:var(--blue);background:#152438}
  .chk-btn{height:36px;width:44px;border-radius:9px;border:1px solid var(--line);background:#182334;color:#cbd5e1;font-weight:900;font-size:16px;cursor:pointer;display:flex;align-items:center;justify-content:center}
  .chk-btn.on{background:var(--green);border-color:#4ade80;color:#052e16}
  .hold-btn{height:36px;border-radius:8px;border:1px solid rgba(46,160,255,.45);background:rgba(46,160,255,.15);color:#bae6fd;font:800 12px/1 inherit;cursor:pointer}
  .hold-btn.on{background:rgba(34,197,94,.24);border-color:var(--green);color:#bbf7d0}
  .ex-foot{display:flex;align-items:center;gap:8px;margin-top:8px;flex-wrap:wrap}
  .cmd-bar{display:flex;gap:8px;align-items:center;margin-top:8px}
  .cmd-inp{flex:1;height:40px;border-radius:10px;border:1px solid var(--line);background:var(--inset);color:#fff;font:600 14px/1.2 inherit;padding:0 12px;outline:none}
  .cmd-inp:focus{border-color:var(--blue)}
  .modal-bg{position:fixed;inset:0;background:rgba(0,0,0,.72);z-index:60;display:flex;align-items:center;justify-content:center;padding:16px}
  .modal{width:100%;max-width:420px;background:var(--card);border:1px solid var(--line);border-radius:16px;padding:18px;box-shadow:0 20px 50px rgba(0,0,0,.6)}
  .modal h3{margin:0 0 6px;font-size:18px;font-weight:900}
  .modal p{margin:0 0 14px;color:var(--mut);font-size:13px}
  .modal-btns{display:flex;flex-direction:column;gap:8px}
  .toast{position:fixed;left:50%;bottom:18px;transform:translateX(-50%);background:#0f172a;border:1px solid var(--blue);color:#fff;padding:9px 16px;border-radius:999px;font-size:13px;font-weight:750;z-index:70;opacity:0;pointer-events:none;transition:opacity .18s ease;box-shadow:0 10px 26px rgba(0,0,0,.55);max-width:92vw;text-align:center}
  .toast.show{opacity:1}
  @media (max-width:640px){
    .set-head,.set-row{grid-template-columns:36px minmax(68px,1fr) 72px 72px 62px 40px;gap:5px}
    .prev-txt{font-size:11px}
    .chk-btn{width:40px}
  }
</style>
</head>
<body>
<header class="head">
  <div class="head-l">
    <span class="brand">ARMORY WORKOUT REMOTE</span>
    <span id="connPill" class="pill">Connecting…</span>
    <span id="hrPill" class="pill hr" hidden>♥ --</span>
    <span id="clkPill" class="clk" hidden>0:00</span>
  </div>
  <div class="head-r">
    <a class="btn sm" href="/">⚙ Config</a>
    <a class="btn sm" href="/calendar">📅 Calendar</a>
    <a class="btn sm" href="/wallboard" target="_blank">📺 Wallboard</a>
    <a class="btn sm" href="/denon" target="_blank">🔊 Denon</a>
  </div>
</header>

<main class="wrap">
  <div id="offlineBanner" class="banner" hidden>
    <span>Phone not connected to OptiPlex SSE — open Armory Fit on your Pixel (on gym Wi-Fi) to enable live control.</span>
    <button class="btn sm" type="button" onclick="pollState()">↻ Retry</button>
  </div>

  <section id="standbyView" hidden></section>
  <section id="liftView" hidden></section>

  <section class="card" id="cmdCard">
    <div class="card-hd" style="margin-bottom:4px">
      <div class="eyebrow">Quick Command</div>
      <span class="sub">Runs the same parser as voice (<code>225 for 10</code>, <code>skip rest</code>, <code>add set</code>, <code>replay slow</code>)</span>
    </div>
    <form class="cmd-bar" id="cmdForm">
      <input id="cmdInp" class="cmd-inp" type="text" autocomplete="off" placeholder="Type command… e.g. 225 for 10">
      <button class="btn pri" type="submit">Send</button>
    </form>
  </section>
</main>

<div id="finishModal" class="modal-bg" hidden>
  <div class="modal" role="dialog" aria-modal="true">
    <h3>Finish workout?</h3>
    <p id="finishModalMsg">Some sets are still unfinished.</p>
    <div class="modal-btns">
      <button class="btn ok" type="button" data-fin="drop">Delete unfinished sets &amp; finish</button>
      <button class="btn pri" type="button" data-fin="later_today">Do unfinished later today</button>
      <button class="btn pri" type="button" data-fin="tomorrow">Do unfinished tomorrow</button>
      <button class="btn red" type="button" data-fin="discard">Discard entire workout</button>
      <button class="btn" type="button" data-fin="cancel">Keep lifting</button>
    </div>
  </div>
</div>

<div id="toast" class="toast"></div>

<script>
let state = null;
let stateRxMs = Date.now();
let lastHash = '';
let pendingOps = 0;

function esc(v) {
  return String(v == null ? '' : v)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

function mmss(sec) {
  const s = Math.max(0, Math.floor(sec || 0));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  return h > 0 ? h + ':' + String(m).padStart(2, '0') + ':' + String(r).padStart(2, '0')
    : m + ':' + String(r).padStart(2, '0');
}

let toastTimer = null;
function showToast(msg) {
  if (!msg) return;
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.classList.add('show');
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 2600);
}

async function sendCmd(action, payload) {
  pendingOps++;
  try {
    const r = await fetch('/api/remote/cmd', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action, payload: payload || {} }),
    });
    const d = await r.json().catch(() => ({}));
    if (d && d.needsConfirm && action === 'finish_workout') {
      openFinishModal(d.unfinishedCount || 0, d.message);
      return d;
    }
    if (!r.ok || !d.ok) {
      showToast((d && (d.error || d.message)) || ('Command failed (' + r.status + ')'));
    } else if (d.message) {
      showToast(d.message);
    }
    await pollState();
    return d;
  } catch (e) {
    showToast('OptiPlex unreachable');
    return { ok: false };
  } finally {
    pendingOps = Math.max(0, pendingOps - 1);
  }
}

function openFinishModal(unfinishedCount, msg) {
  const el = document.getElementById('finishModal');
  const p = document.getElementById('finishModalMsg');
  p.textContent = msg || (unfinishedCount > 0
    ? unfinishedCount + ' unfinished set(s)/exercise(s) remain. How would you like to finish?'
    : 'Save and upload this workout to Intervals.icu?');
  el.hidden = false;
}

document.getElementById('finishModal').addEventListener('click', (ev) => {
  if (ev.target.id === 'finishModal') {
    ev.target.hidden = true;
    return;
  }
  const btn = ev.target.closest('[data-fin]');
  if (!btn) return;
  const mode = btn.getAttribute('data-fin');
  document.getElementById('finishModal').hidden = true;
  if (mode === 'cancel') return;
  if (mode === 'discard') {
    void sendCmd('discard_workout', {});
    return;
  }
  void sendCmd('finish_workout', { unfinishedMode: mode });
});

document.getElementById('cmdForm').addEventListener('submit', (ev) => {
  ev.preventDefault();
  const inp = document.getElementById('cmdInp');
  const txt = (inp.value || '').trim();
  if (!txt) return;
  inp.value = '';
  void sendCmd('voice_text', { transcript: txt });
});

function hasFocusedInput(container) {
  const act = document.activeElement;
  return !!(act && container.contains(act) && (act.tagName === 'INPUT' || act.tagName === 'SELECT'));
}

function liveElapsedSec() {
  if (!state || !state.lift) return 0;
  const base = Number(state.lift.elapsedSec || 0);
  if (!state.lift.started || state.lift.paused) return base;
  return base + Math.max(0, Math.floor((Date.now() - stateRxMs) / 1000));
}

function updateHeaderAndTimers() {
  const meta = (state && state.remoteMeta) || {};
  const connected = !!meta.phoneConnected;
  const connEl = document.getElementById('connPill');
  connEl.className = 'pill ' + (connected ? 'ok' : 'err');
  connEl.textContent = connected ? '● Pixel Live' : '● Phone Offline';
  document.getElementById('offlineBanner').hidden = connected;

  const hrEl = document.getElementById('hrPill');
  const bpm = state && state.hr && state.hr.fresh ? Number(state.hr.bpm || 0) : 0;
  if (bpm > 0) {
    hrEl.hidden = false;
    hrEl.textContent = '♥ ' + Math.round(bpm);
  } else {
    hrEl.hidden = true;
  }

  const clkEl = document.getElementById('clkPill');
  if (state && state.mode === 'lift' && state.lift) {
    clkEl.hidden = false;
    clkEl.textContent = (state.lift.paused ? '⏸ ' : '') + mmss(liveElapsedSec());
  } else {
    clkEl.hidden = true;
  }

  const timerBar = document.getElementById('liveTimerBar');
  const timerVal = document.getElementById('liveTimerVal');
  if (timerBar && timerVal && state && state.lift) {
    const dt = Math.floor((Date.now() - stateRxMs) / 1000);
    if (state.lift.hold && state.lift.hold.active) {
      const rem = Math.max(0, Number(state.lift.hold.remainingSec || 0) - dt);
      timerVal.textContent = rem + 's';
    } else if (state.lift.rest && state.lift.rest.active) {
      const rem = Number(state.lift.rest.remainingSec || 0) - dt;
      timerBar.classList.toggle('over', rem <= 0);
      timerVal.textContent = rem >= 0 ? mmss(rem) : ('+' + mmss(Math.abs(rem)));
    }
  }
}

function render(nextState, forceRender) {
  if (!nextState) return;
  state = nextState;
  stateRxMs = Date.now();
  updateHeaderAndTimers();

  const meta = state.remoteMeta || {};
  const connected = !!meta.phoneConnected;
  const rem = state.remote || {};
  const isLift = state.mode === 'lift' && state.lift && rem.sessionId;
  const sbEl = document.getElementById('standbyView');
  const lfEl = document.getElementById('liftView');

  if (!isLift) {
    lfEl.hidden = true;
    lfEl.innerHTML = '';
    sbEl.hidden = false;

    const todayList = Array.isArray(rem.todayStrength) ? rem.todayStrength : [];
    const doneList = (state.standby && Array.isArray(state.standby.completedItems)) ? state.standby.completedItems : [];
    const routines = Array.isArray(rem.routines) ? rem.routines : [];

    const todayHtml = (todayList.length || doneList.length)
      ? (doneList.map((c) => '<div class="slot-row done"><div class="slot-info"><div class="slot-title">✓ ' + esc(c.title) + '</div><div class="slot-meta">' + esc([c.equipmentLabel, c.summary].filter(Boolean).join(' · ')) + '</div></div><span class="pill ok">DONE</span></div>').join('')
        + todayList.map((it) => '<div class="slot-row"><div class="slot-info"><div class="slot-title">' + esc(it.title) + (it.carried ? ' · Carry-over' : '') + '</div><div class="slot-meta">' + esc([it.equipmentLabel, it.preview].filter(Boolean).join(' · ')) + '</div></div><button class="btn ok" type="button" data-start-slot="' + esc(it.planSlot) + '"' + (connected ? '' : ' disabled') + '>▶ Start</button></div>').join(''))
      : '<div class="sub">No strength workout scheduled today — pick any routine below.</div>';

    const routinesHtml = routines.length
      ? routines.map((r) => '<div class="r-card"><div><div class="r-name">' + esc(r.name) + '</div><div class="r-prev">' + esc(r.preview || (r.exCount + ' exercises')) + '</div></div><button class="btn pri sm" type="button" data-start-routine="' + esc(r.id) + '"' + (connected ? '' : ' disabled') + '>▶ Start</button></div>').join('')
      : '<div class="sub">Waiting for Phone routine list…</div>';

    const wkLbl = (state.standby && state.standby.weekLabel) ? state.standby.weekLabel : 'Standby';
    const dtLbl = (state.standby && state.standby.dateLabel) ? state.standby.dateLabel : '';
    sbEl.innerHTML = ''
      + '<section class="card"><div class="card-hd"><div><div class="eyebrow">Today on the Schedule</div><div class="sub">' + esc([dtLbl, wkLbl].filter(Boolean).join(' · ')) + '</div></div><button class="btn sm" type="button" data-start-custom="1"' + (connected ? '' : ' disabled') + '>+ Custom Workout</button></div><div class="slot-list">' + todayHtml + '</div></section>'
      + '<section class="card"><div class="card-hd"><div class="eyebrow">Routines</div><span class="sub">' + routines.length + ' saved</span></div><div class="routine-grid">' + routinesHtml + '</div></section>';
    return;
  }

  sbEl.hidden = true;
  sbEl.innerHTML = '';
  lfEl.hidden = false;

  if (!forceRender && hasFocusedInput(lfEl)) return;

  const lift = state.lift;
  const unit = rem.unit || lift.unit || 'lb';
  const started = !!(rem.started != null ? rem.started : lift.started);
  const paused = !!(rem.paused != null ? rem.paused : lift.paused);
  const buddy = !!rem.buddyMode;
  const camRec = !!(state.camera && state.camera.recording);
  const rep = state.replay;

  let timerHtml = '';
  if (lift.hold && lift.hold.active) {
    timerHtml = '<div id="liveTimerBar" class="timer-bar hold"><div class="timer-lbl"><span>HOLD · ' + esc(lift.hold.label) + '</span><span id="liveTimerVal" class="timer-val">' + Math.max(0, Number(lift.hold.remainingSec || 0)) + 's</span></div><div class="act-btns"><button class="btn sm red" type="button" data-act="stop_hold">Stop Hold</button></div></div>';
  } else if (lift.rest && lift.rest.active) {
    const rSec = Number(lift.rest.remainingSec || 0);
    timerHtml = '<div id="liveTimerBar" class="timer-bar' + (rSec <= 0 ? ' over' : '') + '"><div class="timer-lbl"><span>REST · ' + esc(lift.rest.label) + '</span><span id="liveTimerVal" class="timer-val">' + (rSec >= 0 ? mmss(rSec) : ('+' + mmss(Math.abs(rSec)))) + '</span></div><div class="act-btns"><button class="btn sm" type="button" data-rest="-15">−15s</button><button class="btn sm" type="button" data-rest="15">+15s</button><button class="btn sm pri" type="button" data-act="rest_skip">Skip</button></div></div>';
  }

  let replayHtml = '';
  if (rep && rep.url) {
    replayHtml = '<div class="timer-bar"><div class="timer-lbl"><span>📺 TV Replay · ' + esc(rep.exName || '') + ' ' + esc(rep.setLabel || '') + '</span></div><div class="act-btns">'
      + (Number(rep.viewCount || 1) > 1 ? '<button class="btn sm" type="button" data-act="replay_switch">Switch Angle</button>' : '')
      + '<button class="btn sm red" type="button" data-act="replay_close">Close Video</button></div></div>';
  }

  const startPauseBtn = !started
    ? '<button class="btn ok sm" type="button" data-act="ensure_started">▶ Start Clock</button>'
    : (paused
        ? '<button class="btn ok sm" type="button" data-act="resume_workout">▶ Resume</button>'
        : '<button class="btn amber sm" type="button" data-act="pause_workout">⏸ Pause</button>');

  const camBtn = camRec
    ? '<button class="btn red sm" type="button" data-act="cam_arm">⏹ Stop &amp; Save Clip</button>'
    : '<button class="btn sm" type="button" data-act="cam_arm">🎥 Record</button>';

  const actBarHtml = '<div class="act-bar"><div class="act-top"><div><div class="sess-title">' + esc(lift.title) + ' <span class="pill live">' + lift.setsDone + '/' + lift.setsTotal + ' sets</span></div><div class="sub">' + esc(lift.volumeText || '') + '</div></div>'
    + '<div class="act-btns">'
    + startPauseBtn
    + '<button class="btn sm" type="button" data-act="undo">↶ Undo</button>'
    + camBtn
    + '<button class="btn sm" type="button" data-act="cam_clip_last">✂ Clip Last</button>'
    + '<button class="btn sm' + (buddy ? ' pri' : '') + '" type="button" data-act="buddy_toggle">👥 Buddy</button>'
    + '<button class="btn ok sm" type="button" data-act="finish_check">✓ Finish</button>'
    + '</div></div>' + timerHtml + replayHtml + '</div>';

  const exs = Array.isArray(rem.exercises) ? rem.exercises : [];
  const cardsHtml = exs.map((ex) => {
    const isTime = ex.exType === 'time';
    const isBw = ex.exType === 'bodyweight';
    const wHead = isTime ? 'HOLD' : (isBw ? '+WT (' + unit + ')' : 'WT (' + unit + ')');
    const rHead = isTime ? 'SEC' : 'REPS';
    const rows = (ex.sets || []).map((st) => {
      const dot = st.camState ? '<span class="cam-dot ' + esc(st.camState) + '"></span>' : '';
      const wVal = st.wDisp != null ? esc(st.wDisp) : '';
      const rVal = st.r != null ? esc(st.r) : '';
      const rpeOpts = [''].concat([6, 7, 7.5, 8, 8.5, 9, 9.5, 10]).map((v) => {
        const sel = (v === '' && st.rpe == null) || (v !== '' && Number(st.rpe) === v) ? ' selected' : '';
        return '<option value="' + esc(v) + '"' + sel + '>' + (v === '' ? '—' : ('@' + v)) + '</option>';
      }).join('');
      const col3 = isTime
        ? '<button class="hold-btn' + (lift.hold && lift.hold.active ? ' on' : '') + '" type="button" data-hold-ex="' + esc(ex.uid) + '" data-hold-sid="' + esc(st.id) + '" data-hold-sec="' + esc(st.r || 45) + '">▶ ' + esc(st.r || 45) + 's</button>'
        : '<input class="num-inp' + (st.wAuto ? ' auto' : '') + '" type="number" step="any" inputmode="decimal" data-field="w" data-ex="' + esc(ex.uid) + '" data-sid="' + esc(st.id) + '" value="' + wVal + '" placeholder="' + (isBw ? 'BW' : '—') + '">';
      return '<div class="set-row' + (st.isCurrent ? ' cur' : '') + (st.done ? ' done' : '') + '">'
        + '<div class="set-lbl" title="Target this set" data-cur-ex="' + esc(ex.uid) + '" data-cur-sid="' + esc(st.id) + '">' + dot + esc(st.label) + '</div>'
        + '<div class="prev-txt">' + esc(st.prevText || '—') + '</div>'
        + col3
        + '<input class="num-inp' + (st.rAuto ? ' auto' : '') + '" type="number" step="1" inputmode="numeric" data-field="r" data-ex="' + esc(ex.uid) + '" data-sid="' + esc(st.id) + '" value="' + rVal + '" placeholder="' + (isTime ? 'sec' : '—') + '">'
        + '<select class="rpe-sel" data-field="rpe" data-ex="' + esc(ex.uid) + '" data-sid="' + esc(st.id) + '">' + rpeOpts + '</select>'
        + '<button class="chk-btn' + (st.done ? ' on' : '') + '" type="button" data-tog-ex="' + esc(ex.uid) + '" data-tog-sid="' + esc(st.id) + '">' + (st.done ? '✓' : '') + '</button>'
        + '</div>';
    }).join('');
    const hasCur = (ex.sets || []).some((st) => st.isCurrent);
    return '<section class="ex-card' + (hasCur ? ' cur' : '') + '">'
      + '<div class="ex-hd"><div class="ex-name"><span>' + esc(ex.name) + '</span>' + (ex.ss ? '<span class="ss-badge">SS</span>' : '') + '</div>'
      + (ex.rxText ? '<div class="rx-line">' + esc(ex.rxText) + '</div>' : '')
      + '</div>'
      + '<div class="set-head"><span>SET</span><span>PREV</span><span>' + esc(wHead) + '</span><span>' + esc(rHead) + '</span><span>RPE</span><span></span></div>'
      + rows
      + '<div class="ex-foot">'
      + '<button class="btn sm" type="button" data-add-ex="' + esc(ex.uid) + '">+ Add Set</button>'
      + '<button class="btn sm" type="button" data-del-ex="' + esc(ex.uid) + '">− Remove Empty/Last</button>'
      + '</div></section>';
  }).join('');

  lfEl.innerHTML = actBarHtml + cardsHtml;
}

document.addEventListener('click', (ev) => {
  const t = ev.target;
  const startSlot = t.closest('[data-start-slot]');
  if (startSlot) { void sendCmd('start_workout', { planSlot: startSlot.getAttribute('data-start-slot') }); return; }
  const startRout = t.closest('[data-start-routine]');
  if (startRout) { void sendCmd('start_workout', { routineId: startRout.getAttribute('data-start-routine') }); return; }
  if (t.closest('[data-start-custom]')) { void sendCmd('start_workout', { custom: true }); return; }

  const actBtn = t.closest('[data-act]');
  if (actBtn) {
    const a = actBtn.getAttribute('data-act');
    if (a === 'finish_check') { void sendCmd('finish_workout', { unfinishedMode: 'check' }); return; }
    if (a === 'stop_hold') { void sendCmd('start_hold', { stop: true }); return; }
    void sendCmd(a, {});
    return;
  }

  const restBtn = t.closest('[data-rest]');
  if (restBtn) { void sendCmd('rest_adjust', { deltaSec: Number(restBtn.getAttribute('data-rest')) }); return; }

  const togBtn = t.closest('[data-tog-ex]');
  if (togBtn) {
    const exUid = togBtn.getAttribute('data-tog-ex');
    const setId = togBtn.getAttribute('data-tog-sid');
    const rowEl = togBtn.closest('.set-row');
    const p = { exUid, setId };
    if (rowEl) {
      const wInp = rowEl.querySelector('[data-field="w"]');
      const rInp = rowEl.querySelector('[data-field="r"]');
      if (wInp && document.activeElement === wInp) {
        const wRaw = (wInp.value || '').trim();
        p.weight = wRaw === '' ? null : Number(wRaw);
      }
      if (rInp && document.activeElement === rInp) {
        const rRaw = (rInp.value || '').trim();
        p.reps = rRaw === '' ? null : Number(rRaw);
      }
    }
    void sendCmd('toggle_set', p);
    return;
  }

  const curBtn = t.closest('[data-cur-ex]');
  if (curBtn) {
    void sendCmd('set_cursor', { exUid: curBtn.getAttribute('data-cur-ex'), setId: curBtn.getAttribute('data-cur-sid') });
    return;
  }

  const holdBtn = t.closest('[data-hold-ex]');
  if (holdBtn) {
    void sendCmd('start_hold', {
      exUid: holdBtn.getAttribute('data-hold-ex'),
      setId: holdBtn.getAttribute('data-hold-sid'),
      seconds: Number(holdBtn.getAttribute('data-hold-sec') || 45),
    });
    return;
  }

  const addBtn = t.closest('[data-add-ex]');
  if (addBtn) { void sendCmd('add_set', { exUid: addBtn.getAttribute('data-add-ex') }); return; }

  const delBtn = t.closest('[data-del-ex]');
  if (delBtn) { void sendCmd('delete_set', { exUid: delBtn.getAttribute('data-del-ex') }); return; }
});

document.addEventListener('change', (ev) => {
  const el = ev.target;
  if (!el || !el.getAttribute) return;
  const field = el.getAttribute('data-field');
  const exUid = el.getAttribute('data-ex');
  const setId = el.getAttribute('data-sid');
  if (!field || !exUid || !setId) return;
  const raw = (el.value || '').trim();
  const payload = { exUid, setId };
  if (field === 'w') payload.weight = raw === '' ? null : Number(raw);
  else if (field === 'r') payload.reps = raw === '' ? null : Number(raw);
  else if (field === 'rpe') payload.rpe = raw === '' ? null : Number(raw);
  void sendCmd('edit_set', payload);
});

async function pollState() {
  try {
    const r = await fetch('/api/remote/state?t=' + Date.now(), { cache: 'no-store' });
    if (!r.ok) return;
    const txt = await r.text();
    if (txt && txt !== lastHash) {
      lastHash = txt;
      render(JSON.parse(txt), false);
    }
  } catch {}
}

let wbEs = null;
function connectSse() {
  if (wbEs) { try { wbEs.close(); } catch {} }
  try {
    wbEs = new EventSource('/wallboard/events');
    wbEs.onmessage = (e) => {
      if (!e.data) return;
      try {
        const parsed = JSON.parse(e.data);
        const curMeta = (state && state.remoteMeta) ? state.remoteMeta : { phoneConnected: true };
        parsed.remoteMeta = parsed.remoteMeta || curMeta;
        render(parsed, false);
        if (!curMeta.phoneConnected) void pollState();
      } catch {}
    };
    wbEs.onerror = () => {
      if (wbEs && wbEs.readyState === EventSource.CLOSED) {
        wbEs = null;
        setTimeout(connectSse, 3500);
      }
    };
  } catch {
    wbEs = null;
  }
}

void pollState();
connectSse();
setInterval(pollState, 5000);
setInterval(updateHeaderAndTimers, 1000);
</script>
</body>
</html>
"""
