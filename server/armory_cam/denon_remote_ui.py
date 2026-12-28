"""Mobile-first Denon AVR-3313CI live remote control UI served at `/denon`."""

DENON_REMOTE_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Denon AVR-3313CI Remote · The Armory</title>
<style>
  :root{
    --bg:#080c12;--card:#111824;--inset:#0b1018;--line:#223044;
    --fg:#eef4fb;--mut:#8ca0b8;--blue:#2ea0ff;--green:#22c55e;
    --amber:#f59e0b;--red:#ef4444;--purple:#a855f7;
  }
  *{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
  body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.4 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;padding-bottom:36px;touch-action:pan-y}
  .wrap{max-width:640px;margin:0 auto;padding:12px 14px;touch-action:pan-y}
  .head{position:sticky;top:0;z-index:20;background:rgba(8,12,18,.94);backdrop-filter:blur(10px);border-bottom:1px solid var(--line);padding:10px 14px;display:flex;align-items:center;justify-content:space-between;gap:10px}
  .title-wrap{min-width:0}
  .title{font-weight:900;font-size:16px;letter-spacing:.03em;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
  .sub{font-size:12px;color:var(--mut);margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .pill{display:inline-flex;align-items:center;gap:5px;padding:3px 9px;border-radius:999px;font-size:11px;font-weight:800;letter-spacing:.04em;background:#1a2535;color:var(--mut)}
  .pill.ok{background:rgba(34,197,94,.18);color:#86efac}
  .pill.live{background:rgba(46,160,255,.18);color:#7cc4ff}
  .pill.warn{background:rgba(245,158,11,.20);color:#fcd34d}
  .pill.err{background:rgba(239,68,68,.20);color:#fca5a5}
  .pwr-btn{min-height:28px;padding:4px 10px;border-radius:999px;font-size:11px;font-weight:800;letter-spacing:.04em}
  .pwr-btn.standby{background:rgba(34,197,94,.16);border-color:rgba(34,197,94,.55);color:#bbf7d0}
  .pwr-btn.on{background:rgba(34,197,94,.20);border-color:rgba(34,197,94,.6);color:#86efac}
  .pwr-btn.err{background:rgba(239,68,68,.20);border-color:rgba(239,68,68,.45);color:#fca5a5}
  .pwr-btn.armed{background:rgba(245,158,11,.28);border-color:var(--amber);color:#fde68a}
  .card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:13px 14px;margin-top:12px;touch-action:pan-y}
  .card-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px}
  .eyebrow{font-size:11px;font-weight:900;letter-spacing:.08em;text-transform:uppercase;color:#7cc4ff}
  .btn{border:1px solid var(--line);background:#172233;color:var(--fg);font:700 13px/1.2 inherit;border-radius:10px;padding:10px 12px;min-height:42px;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:6px;transition:transform .06s ease,border-color .14s ease,background-color .14s ease;text-decoration:none;touch-action:manipulation;user-select:none;-webkit-user-select:none;max-width:100%}
  .btn:active{transform:scale(.97)}
  .btn.sm{min-height:36px;padding:6px 10px;font-size:12px;border-radius:8px}
  .btn.active{background:rgba(46,160,255,.22);border-color:var(--blue);color:#eaf4ff}
  .btn.ok.active,.btn.ok{background:rgba(34,197,94,.16);border-color:rgba(34,197,94,.5);color:#bbf7d0}
  .btn.night.active{background:rgba(245,158,11,.22);border-color:var(--amber);color:#fde68a}
  .btn.red{background:rgba(239,68,68,.16);border-color:rgba(239,68,68,.5);color:#fecaca}
  .btn.armed{background:rgba(245,158,11,.28);border-color:var(--amber);color:#fde68a}
  .grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
  .grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
  .grid4{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:7px}
  .grid3 .btn,.grid2 .btn,.grid4 .btn{white-space:normal;text-align:center;line-height:1.25;padding:8px 6px;min-width:0}
  .vol-row .btn,.tone-row .btn,.trim-ctrl .btn{white-space:nowrap;flex-shrink:0}
  .vol-row{display:flex;align-items:center;gap:8px}
  .vol-read{flex:1;text-align:center;font-weight:900;font-size:20px;font-variant-numeric:tabular-nums;background:var(--inset);border:1px solid var(--line);border-radius:10px;padding:7px 8px}
  .vol-sub{display:block;font-size:11px;font-weight:600;color:var(--mut)}
  .meter-row{margin-top:10px;display:flex;align-items:center;gap:8px;pointer-events:none}
  .meter{pointer-events:none;position:relative;height:8px;border-radius:999px;background:#1a2535;overflow:hidden;flex:1;min-width:24px;border:1px solid #243247}
  .meter-zero{position:absolute;left:50%;top:0;bottom:0;width:2px;margin-left:-1px;background:rgba(255,255,255,.32);z-index:2;pointer-events:none}
  .meter-fill{position:absolute;top:0;bottom:0;left:0;background:var(--blue);border-radius:999px;transition:width .12s ease;pointer-events:none}
  .meter-bar{position:absolute;top:0;bottom:0;border-radius:999px;transition:left .12s ease,width .12s ease;pointer-events:none}
  .meter-bar.pos{background:var(--blue)}
  .meter-bar.neg{background:var(--amber)}
  .tone-row{margin-top:10px;display:flex;align-items:center;gap:7px}
  .tone-lbl{min-width:46px;font-size:12px;font-weight:800}
  .trim-row{background:var(--inset);border:1px solid var(--line);border-radius:11px;padding:9px 10px;margin-top:8px;touch-action:pan-y}
  .trim-top{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px}
  .trim-lbl{font-weight:800;font-size:13px}
  .trim-sub{font-size:11px;color:var(--mut);font-weight:600}
  .trim-ctrl{display:flex;align-items:center;gap:6px}
  .trim-val{min-width:54px;text-align:right;font-weight:800;font-size:13px;font-variant-numeric:tabular-nums;color:#7cc4ff}
  .toast{position:fixed;left:50%;bottom:18px;transform:translateX(-50%);background:#0f172a;border:1px solid var(--blue);color:#fff;padding:8px 14px;border-radius:999px;font-size:12px;font-weight:700;z-index:50;opacity:0;pointer-events:none;transition:opacity .18s ease;box-shadow:0 8px 24px rgba(0,0,0,.5)}
  .toast.show{opacity:1}
  .sig-bar{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-top:8px}
</style>
</head>
<body>
<header class="head">
  <div class="title-wrap">
    <div class="title">
      <span>DENON AVR-3313CI</span>
      <button id="pwrBtn" class="btn sm pwr-btn" type="button" disabled>CONNECTING…</button>
    </div>
    <div id="subInfo" class="sub">Querying 192.168.1.15…</div>
  </div>
  <div style="display:flex;gap:6px;align-items:center;flex-shrink:0">
    <button id="refreshBtn" class="btn sm" type="button">↻</button>
    <a class="btn sm" href="/">Console</a>
  </div>
</header>

<main class="wrap">
  <!-- Quick Modes & Live Signal -->
  <section class="card">
    <div class="card-hd">
      <div class="eyebrow">Quick Modes</div>
      <span id="sigPill" class="pill live">Signal…</span>
    </div>
    <div class="grid2" id="presetGrid">
      <button class="btn" data-preset="music_5ch" type="button">🎵 Music 5ch</button>
      <button class="btn" data-preset="tv_movie" type="button">🎬 TV / Movie</button>
      <button class="btn" data-preset="treadmill" type="button">🏃 Treadmill</button>
      <button class="btn night" data-preset="night" type="button">🌙 Night</button>
    </div>
    <div class="sig-bar">
      <span id="surrPill" class="pill">Mode: --</span>
      <span id="fmtPill" class="pill">Format: --</span>
      <span id="monPill" class="pill">HDMI: --</span>
    </div>
  </section>

  <!-- Master Volume & Mute -->
  <section class="card">
    <div class="card-hd">
      <div class="eyebrow">Master Volume</div>
      <button id="muteBtn" class="btn sm" type="button">🔇 Mute</button>
    </div>
    <div class="vol-row">
      <button class="btn" id="volDn3" type="button">-3</button>
      <button class="btn" id="volDn1" type="button">-1</button>
      <div class="vol-read"><span id="volAbs">--</span><span id="volDb" class="vol-sub">-- dB</span></div>
      <button class="btn" id="volUp1" type="button">+1</button>
      <button class="btn" id="volUp3" type="button">+3</button>
    </div>
    <div class="meter-row" aria-hidden="true">
      <span style="font-size:11px;color:var(--mut)">20</span>
      <div class="meter"><div id="volMeter" class="meter-fill" style="width:0%"></div></div>
      <span id="volMaxLbl" style="font-size:11px;color:var(--mut)">80</span>
    </div>
  </section>

  <!-- Surround Mode Grid -->
  <section class="card">
    <div class="card-hd">
      <div class="eyebrow">Surround / Sound Mode</div>
      <span id="psModePill" class="pill">--</span>
    </div>
    <div class="grid3">
      <button class="btn" data-cmds="MSDOLBY DIGITAL,PSMODE:CINEMA" data-match="DOLBY_CINEMA" type="button">Dolby Movie</button>
      <button class="btn" data-cmds="MSMCH STEREO" data-match="MCH_STEREO" type="button">Multi-Ch Stereo</button>
      <button class="btn" data-cmds="MSDOLBY DIGITAL,PSMODE:MUSIC" data-match="DOLBY_MUSIC" type="button">Dolby Music</button>
      <button class="btn" data-cmds="MSSTEREO" data-match="STEREO" type="button">Stereo (2ch)</button>
      <button class="btn" data-cmds="MSDIRECT" data-match="DIRECT" type="button">Direct</button>
      <button class="btn" data-cmds="MSPURE DIRECT" data-match="PURE_DIRECT" type="button">Pure Direct</button>
    </div>
  </section>

  <!-- Dynamic Compression, Cinema EQ & Tone -->
  <section class="card">
    <div class="card-hd">
      <div class="eyebrow">Dynamics &amp; Tone (No Audyssey)</div>
      <span id="dcoInfo" class="pill">D.COMP: --</span>
    </div>
    <div style="font-size:12px;color:var(--mut);margin-bottom:6px">D.COMP (Dynamic Range Compression — Dolby Digital / Plus)</div>
    <div class="grid4" id="dcoGroup">
      <button class="btn sm" data-dco="OFF" type="button">OFF</button>
      <button class="btn sm" data-dco="LOW" type="button">Low</button>
      <button class="btn sm" data-dco="MID" type="button">Mid</button>
      <button class="btn sm" data-dco="HIGH" type="button">High</button>
    </div>
    <div class="grid2" style="margin-top:10px">
      <button id="cinemaEqBtn" class="btn sm" type="button">Cinema EQ: OFF</button>
      <button id="toneCtrlBtn" class="btn sm" type="button">Tone Control: ON</button>
    </div>
    <div class="tone-row">
      <span class="tone-lbl">Bass</span>
      <button class="btn sm" id="bassDn" type="button">-1</button>
      <div class="meter" aria-hidden="true"><div class="meter-zero"></div><div id="bassBar" class="meter-bar pos" style="left:50%;width:0%"></div></div>
      <span id="bassVal" class="trim-val">0 dB</span>
      <button class="btn sm" id="bassUp" type="button">+1</button>
      <button class="btn sm" id="bassZero" type="button">0</button>
    </div>
    <div class="tone-row">
      <span class="tone-lbl">Treble</span>
      <button class="btn sm" id="trebleDn" type="button">-1</button>
      <div class="meter" aria-hidden="true"><div class="meter-zero"></div><div id="trebleBar" class="meter-bar pos" style="left:50%;width:0%"></div></div>
      <span id="trebleVal" class="trim-val">+4 dB</span>
      <button class="btn sm" id="trebleUp" type="button">+1</button>
      <button class="btn sm" id="trebleZero" type="button">0</button>
    </div>
  </section>

  <!-- Per-Speaker Trims -->
  <section class="card">
    <div class="card-hd">
      <div class="eyebrow">Speaker Channel Trims</div>
      <button id="cvResetBtn" class="btn sm" type="button">Reset All 0 dB</button>
    </div>
    <div id="trimList"></div>
  </section>

  <!-- HDMI Monitor Out, Hisense Input & Power -->
  <section class="card">
    <div class="card-hd">
      <div class="eyebrow">HDMI Output, Hisense &amp; Power</div>
    </div>
    <div style="font-size:11px;font-weight:800;color:var(--mut);letter-spacing:.06em;margin-bottom:6px">HISENSE MAIN TV INPUT</div>
    <div class="grid3" style="margin-bottom:10px">
      <button class="btn sm" data-tvin="hdmi1" type="button">OptiPlex</button>
      <button class="btn sm" data-tvin="hdmi2" type="button">Fire TV Cube</button>
      <button class="btn sm" data-tvin="home" type="button">Hisense Home</button>
    </div>
    <div style="font-size:11px;font-weight:800;color:var(--mut);letter-spacing:.06em;margin-bottom:6px">DENON HDMI OUT</div>
    <div class="grid3">
      <button class="btn sm" data-mon="monitor_auto" type="button">Auto (Dual)</button>
      <button class="btn sm" data-mon="monitor1" type="button">Monitor 1 (Hisense)</button>
      <button class="btn sm" data-mon="monitor2" type="button">Monitor 2 (Spin)</button>
    </div>
    <div class="grid2" style="margin-top:8px">
      <button class="btn ok sm" data-cmds="PWON" type="button">Power ON</button>
      <button id="standbyBtn" class="btn red sm" type="button">Standby</button>
    </div>
  </section>
</main>

<div id="toast" class="toast"></div>

<script>
const $ = id => document.getElementById(id);
const CHANNELS = [
  { key: 'CVC',  label: 'Center',      sub: 'Yamaha NS-C310 (Spin Bike)' },
  { key: 'CVFL', label: 'Front Left',  sub: 'Polk R30 (Spin Bike L)' },
  { key: 'CVFR', label: 'Front Right', sub: 'Polk R30 (Spin Bike R)' },
  { key: 'CVSL', label: 'Rear Left',   sub: 'AR 318 PS (Rack)' },
  { key: 'CVSR', label: 'Rear Right',  sub: 'AR 318 PS (Smith)' },
];

let live = null;
let toastTimer = null;
let volInFlight = false;
let volPendingAbs = null;
let volDebounce = null;
let toneDebounce = null;
const cvDebounce = {};
let editingUntil = 0;

let curVolDb = -25;
let curVolMaxAbs = 80;
let curBassDb = 0;
let curTrebleDb = 0;
const curCvDb = { CVC: 0, CVFL: 0, CVFR: 0, CVSL: 0, CVSR: 0 };
let pwrArmTimer = null;

function volMaxDb() {
  return Math.max(-40, curVolMaxAbs - 80);
}

const touchStart = { x: 0, y: 0 };
let lastScrollMs = 0;

window.addEventListener('touchstart', e => {
  if (e.touches && e.touches[0]) {
    touchStart.x = e.touches[0].clientX;
    touchStart.y = e.touches[0].clientY;
  }
}, { passive: true });

window.addEventListener('touchmove', e => {
  if (e.touches && e.touches[0]) {
    const dx = e.touches[0].clientX - touchStart.x;
    const dy = e.touches[0].clientY - touchStart.y;
    if (Math.hypot(dx, dy) > 8) lastScrollMs = Date.now();
  }
}, { passive: true });

window.addEventListener('scroll', () => {
  lastScrollMs = Date.now();
}, { passive: true });

function isScrollGuarded() {
  return (Date.now() - lastScrollMs) < 180;
}

function onTap(el, fn) {
  if (!el) return;
  el.addEventListener('click', e => {
    if (isScrollGuarded()) return;
    fn(e);
  });
}

function wireTwoTap(btn, idleLabel, armedLabel, fn) {
  if (!btn) return;
  let timer = null;
  onTap(btn, () => {
    if (!btn.dataset.armed) {
      btn.dataset.armed = '1';
      btn.classList.add('armed');
      btn.textContent = armedLabel;
      toast('Tap again within 3s to confirm');
      clearTimeout(timer);
      timer = setTimeout(() => {
        delete btn.dataset.armed;
        btn.classList.remove('armed');
        btn.textContent = idleLabel;
      }, 3000);
      return;
    }
    clearTimeout(timer);
    delete btn.dataset.armed;
    btn.classList.remove('armed');
    btn.textContent = idleLabel;
    fn();
  });
}

function toast(msg) {
  const el = $('toast');
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 2200);
}

function fmtDb(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return '-- dB';
  const s = Number.isInteger(n) ? String(n) : n.toFixed(1);
  return (n > 0 ? '+' : '') + s + ' dB';
}

function dbToMvCmd(db) {
  const clamped = Math.max(-60, Math.min(volMaxDb(), Math.round(Number(db) * 2) / 2));
  const absVal = 80 + clamped;
  const whole = Math.floor(absVal + 1e-6);
  const half = (absVal - whole) >= 0.4;
  return 'MV' + String(whole).padStart(2, '0') + (half ? '5' : '');
}

function dbToCvCmd(ch, db) {
  const clamped = Math.max(-12, Math.min(12, Math.round(Number(db) * 2) / 2));
  const absVal = 50 + clamped;
  const whole = Math.floor(absVal + 1e-6);
  const half = (absVal - whole) >= 0.4;
  return ch + ' ' + String(whole).padStart(2, '0') + (half ? '5' : '');
}

function fmtVolAbs(v) {
  const n = Math.round(Number(v) * 2) / 2;
  if (!Number.isFinite(n)) return '--';
  return Number.isInteger(n) ? String(n) : n.toFixed(1);
}

function updateVolUI(v, explicitAbs) {
  const maxDb = volMaxDb();
  const clamped = Math.max(-60, Math.min(maxDb, Number(v)));
  const absVal = (explicitAbs != null && Number.isFinite(Number(explicitAbs))) ? Number(explicitAbs) : (80 + clamped);
  $('volAbs').textContent = fmtVolAbs(absVal);
  $('volDb').textContent = fmtDb(clamped);
  const span = Math.max(1, curVolMaxAbs - 20);
  const pct = Math.max(0, Math.min(100, ((absVal - 20) / span) * 100));
  $('volMeter').style.width = pct.toFixed(1) + '%';
}

function updateCenterBar(el, val, maxAbs) {
  if (!el) return;
  const clamped = Math.max(-maxAbs, Math.min(maxAbs, Number(val) || 0));
  const wPct = (Math.abs(clamped) / maxAbs) * 50;
  if (clamped >= 0) {
    el.className = 'meter-bar pos';
    el.style.left = '50%';
    el.style.width = wPct.toFixed(1) + '%';
  } else {
    el.className = 'meter-bar neg';
    el.style.left = (50 - wPct).toFixed(1) + '%';
    el.style.width = wPct.toFixed(1) + '%';
  }
}

function buildTrimRows() {
  const root = $('trimList');
  root.innerHTML = CHANNELS.map(c => `
    <div class="trim-row" data-ch="${c.key}">
      <div class="trim-top">
        <div><span class="trim-lbl">${c.label}</span> <span class="trim-sub">· ${c.sub}</span></div>
        <div style="display:flex;align-items:center;gap:8px">
          <span id="val_${c.key}" class="trim-val">0 dB</span>
          <button class="btn sm" data-solo="${c.key}" type="button">Solo</button>
        </div>
      </div>
      <div class="trim-ctrl">
        <button class="btn sm" data-step="${c.key}:-2" type="button">-2</button>
        <button class="btn sm" data-step="${c.key}:-1" type="button">-1</button>
        <div class="meter" aria-hidden="true"><div class="meter-zero"></div><div id="bar_${c.key}" class="meter-bar pos" style="left:50%;width:0%"></div></div>
        <button class="btn sm" data-step="${c.key}:1" type="button">+1</button>
        <button class="btn sm" data-step="${c.key}:2" type="button">+2</button>
      </div>
    </div>
  `).join('');

  root.querySelectorAll('[data-step]').forEach(btn => {
    onTap(btn, () => {
      const [ch, dStr] = btn.dataset.step.split(':');
      const cur = Number(curCvDb[ch] ?? 0);
      const nxt = Math.max(-12, Math.min(12, Math.round((cur + Number(dStr)) * 2) / 2));
      curCvDb[ch] = nxt;
      editingUntil = Date.now() + 2500;
      $('val_' + ch).textContent = fmtDb(nxt);
      updateCenterBar($('bar_' + ch), nxt, 12);
      clearTimeout(cvDebounce[ch]);
      cvDebounce[ch] = setTimeout(() => sendCmds([dbToCvCmd(ch, nxt)], `${ch} ${fmtDb(nxt)}`), 220);
    });
  });

  root.querySelectorAll('[data-solo]').forEach(btn => {
    onTap(btn, () => {
      const target = btn.dataset.solo;
      const cmds = CHANNELS.map(c => `${c.key} ${c.key === target ? '54' : '38'}`);
      sendCmds(cmds, `Solo ${target} (+4 dB, others -12 dB)`);
    });
  });
}

function clearPwrArm() {
  clearTimeout(pwrArmTimer);
  pwrArmTimer = null;
  const pb = $('pwrBtn');
  if (pb) delete pb.dataset.armed;
}

function renderPowerButton(st) {
  const pb = $('pwrBtn');
  if (!pb) return;
  if (!st || !st.ok) {
    clearPwrArm();
    pb.disabled = true;
    pb.textContent = 'OFFLINE';
    pb.className = 'btn sm pwr-btn err';
    return;
  }
  pb.disabled = false;
  const pOn = st.power === 'ON';
  if (pOn) {
    if (pb.dataset.armed) {
      pb.className = 'btn sm pwr-btn armed';
      pb.textContent = 'Tap again: Standby';
    } else {
      pb.className = 'btn sm pwr-btn on';
      pb.textContent = `⏻ ON · ${st.input || 'MPLAY'}`;
    }
  } else {
    clearPwrArm();
    pb.className = 'btn sm pwr-btn standby';
    pb.textContent = '⏻ Power ON';
  }
}

function renderState(st) {
  if (!st) return;
  live = st;
  renderPowerButton(st);
  if (!st.ok) {
    $('subInfo').textContent = st.error || 'Denon unreachable';
    return;
  }

  if (st.volumeMaxAbs != null && Number.isFinite(Number(st.volumeMaxAbs))) {
    curVolMaxAbs = Math.max(40, Math.min(98, Number(st.volumeMaxAbs)));
    $('volMaxLbl').textContent = fmtVolAbs(curVolMaxAbs);
  }

  const sig = st.signal || 'Unknown';
  const fmt = st.format || '';
  const fmtFriendly = fmt === '3/2/.1' ? '3/2/.1 (5.1)' : (fmt === '2/0/.0' ? '2/0/.0 (2.0 Stereo)' : fmt);
  $('subInfo').textContent = `${st.soundModeLabel || st.surround || ''} · ${sig}${fmtFriendly ? ' · ' + fmtFriendly : ''}`;

  $('sigPill').textContent = sig + (st.fs ? ` · ${st.fs}` : '');
  $('surrPill').textContent = `Mode: ${st.surround || '--'}`;
  $('fmtPill').textContent = `Format: ${fmtFriendly || '--'}`;
  $('monPill').textContent = `HDMI: ${st.monitorOut || 'AUTO'}`;
  $('psModePill').textContent = st.psMode ? `Decoder: ${st.psMode}` : 'Decoder: Auto';

  const activePreset = String(st.activePreset || '').toLowerCase();
  document.querySelectorAll('[data-preset]').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.preset === activePreset);
  });

  if (Date.now() > editingUntil) {
    if (st.volumeDb != null) {
      curVolDb = Math.max(-60, Math.min(volMaxDb(), Number(st.volumeDb)));
      updateVolUI(curVolDb, st.volumeAbs);
    } else {
      $('volAbs').textContent = '--';
      $('volDb').textContent = st.power === 'STANDBY' ? 'Standby' : '-- dB';
      $('volMeter').style.width = '0%';
    }
  }
  $('muteBtn').classList.toggle('active', !!st.muted);
  $('muteBtn').textContent = st.muted ? '🔊 Unmute' : '🔇 Mute';

  document.querySelectorAll('[data-cmds][data-match]').forEach(btn => {
    const m = btn.dataset.match;
    const sur = (st.surround || '').toUpperCase();
    const pm = (st.psMode || '').toUpperCase();
    let on = false;
    if (m === 'MCH_STEREO') on = sur.includes('MCH');
    else if (m === 'DOLBY_CINEMA') on = sur.includes('DOLBY') && pm === 'CINEMA';
    else if (m === 'DOLBY_MUSIC') on = sur.includes('DOLBY') && pm === 'MUSIC';
    else if (m === 'STEREO') on = sur === 'MSSTEREO' || sur === 'STEREO';
    else if (m === 'DIRECT') on = sur === 'MSDIRECT' || sur === 'DIRECT';
    else if (m === 'PURE_DIRECT') on = sur.includes('PURE');
    btn.classList.toggle('active', on);
  });

  const dco = (st.dco || 'OFF').toUpperCase();
  $('dcoInfo').textContent = `D.COMP: ${dco}`;
  document.querySelectorAll('[data-dco]').forEach(b => b.classList.toggle('active', b.dataset.dco === dco));

  const ceqOn = (st.cinemaEq || 'OFF') === 'ON';
  $('cinemaEqBtn').textContent = `Cinema EQ: ${ceqOn ? 'ON' : 'OFF'}`;
  $('cinemaEqBtn').classList.toggle('active', ceqOn);

  const toneOn = (st.toneCtrl || 'OFF') === 'ON';
  $('toneCtrlBtn').textContent = `Tone Control: ${toneOn ? 'ON' : 'OFF'}`;
  $('toneCtrlBtn').classList.toggle('active', toneOn);

  if (Date.now() > editingUntil) {
    curBassDb = Math.max(-6, Math.min(6, Number(st.bassDb ?? 0)));
    curTrebleDb = Math.max(-6, Math.min(6, Number(st.trebleDb ?? 0)));
    $('bassVal').textContent = fmtDb(curBassDb);
    updateCenterBar($('bassBar'), curBassDb, 6);
    $('trebleVal').textContent = fmtDb(curTrebleDb);
    updateCenterBar($('trebleBar'), curTrebleDb, 6);
    const cvDb = st.cvDb || {};
    CHANNELS.forEach(c => {
      const v = Math.max(-12, Math.min(12, Number(cvDb[c.key] ?? 0)));
      curCvDb[c.key] = v;
      $('val_' + c.key).textContent = fmtDb(v);
      updateCenterBar($('bar_' + c.key), v, 12);
    });
  }

  document.querySelectorAll('[data-tvin]').forEach(btn => {
    const tvin = String(st.mainTvInput || '').toLowerCase();
    btn.classList.toggle('active', !!tvin && btn.dataset.tvin === tvin);
  });

  document.querySelectorAll('[data-mon]').forEach(btn => {
    const act = btn.dataset.mon;
    const mon = String(st.monitorOut || '').toUpperCase();
    const on = (act === 'monitor_auto' && mon === 'AUTO') || (act === 'monitor1' && mon === '1') || (act === 'monitor2' && mon === '2');
    btn.classList.toggle('active', on);
  });
}

let pollInFlight = false;
let cmdGen = 0;
let cmdInFlight = 0;

async function pollLive() {
  if (pollInFlight || cmdInFlight > 0) return;
  pollInFlight = true;
  const myGen = cmdGen;
  try {
    const r = await fetch('/api/audio/denon/live', { cache: 'no-store' }).then(x => x.json());
    if (myGen === cmdGen && cmdInFlight === 0) renderState(r);
  } catch {}
  finally {
    pollInFlight = false;
  }
}

async function sendCmds(commands, label) {
  if (label) toast(label);
  const myGen = ++cmdGen;
  cmdInFlight++;
  try {
    const r = await fetch('/api/audio/denon/cmd', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ commands }),
    }).then(x => x.json());
    if (r.ok && r.state && myGen === cmdGen) renderState(r.state);
    else if (!r.ok) toast('Error: ' + (r.error || 'Failed'));
  } catch {
    toast('Request failed');
  } finally {
    cmdInFlight = Math.max(0, cmdInFlight - 1);
  }
}

async function applyPreset(presetId, label) {
  resetPendingEdits();
  document.querySelectorAll('[data-preset]').forEach(b => b.classList.toggle('active', b.dataset.preset === presetId));
  toast(`Switching to ${label}…`);
  const myGen = ++cmdGen;
  cmdInFlight++;
  try {
    const r = await fetch('/api/audio/denon/preset', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ preset: presetId }),
    }).then(x => x.json());
    if (r.ok) {
      if (r.state && myGen === cmdGen) renderState(r.state);
      toast(r.message || label);
      if (presetId === 'music_5ch') {
        setTimeout(() => { if (!document.hidden) pollLive(); }, 1800);
      }
    } else {
      toast('Error: ' + (r.error || 'Failed'));
    }
  } catch {
    toast('Request failed');
  } finally {
    cmdInFlight = Math.max(0, cmdInFlight - 1);
  }
}

async function pumpFastVol() {
  if (volInFlight || volPendingAbs == null) return;
  volInFlight = true;
  cmdInFlight++;
  try {
    while (volPendingAbs != null) {
      const targetAbs = volPendingAbs;
      volPendingAbs = null;
      editingUntil = Date.now() + 1800;
      const r = await fetch('/api/audio/vol', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ value: targetAbs }),
      }).then(x => x.json());
      if (r.ok) {
        if (volPendingAbs == null && r.volumeAbs != null) {
          curVolDb = Math.max(-60, Math.min(volMaxDb(), Math.round((Number(r.volumeAbs) - 80) * 2) / 2));
          updateVolUI(curVolDb, r.volumeAbs);
        }
        if (volPendingAbs == null && r.message) toast(r.message);
      } else if (volPendingAbs == null) {
        toast('Error: ' + (r.error || 'Volume failed'));
      }
    }
  } catch {
    toast('Request failed');
  } finally {
    volInFlight = false;
    cmdInFlight = Math.max(0, cmdInFlight - 1);
    editingUntil = Date.now() + 700;
  }
}

function stepVol(delta) {
  curVolDb = Math.max(-60, Math.min(volMaxDb(), Math.round((curVolDb + delta) * 2) / 2));
  const targetAbs = Math.round((80 + curVolDb) * 2) / 2;
  editingUntil = Date.now() + 2500;
  updateVolUI(curVolDb, targetAbs);
  volPendingAbs = targetAbs;
  void pumpFastVol();
}

function stepTone(kind, nextVal) {
  const clamped = Math.max(-6, Math.min(6, Math.round(nextVal)));
  editingUntil = Date.now() + 2500;
  if (kind === 'bass') {
    curBassDb = clamped;
    $('bassVal').textContent = fmtDb(clamped);
    updateCenterBar($('bassBar'), clamped, 6);
    clearTimeout(toneDebounce);
    toneDebounce = setTimeout(() => sendCmds(['PSTONE CTRL ON', `PSBAS ${String(50 + clamped).padStart(2, '0')}`], `Bass ${fmtDb(clamped)}`), 200);
  } else {
    curTrebleDb = clamped;
    $('trebleVal').textContent = fmtDb(clamped);
    updateCenterBar($('trebleBar'), clamped, 6);
    clearTimeout(toneDebounce);
    toneDebounce = setTimeout(() => sendCmds(['PSTONE CTRL ON', `PSTRE ${String(50 + clamped).padStart(2, '0')}`], `Treble ${fmtDb(clamped)}`), 200);
  }
}

buildTrimRows();

function resetPendingEdits() {
  editingUntil = 0;
  volPendingAbs = null;
  clearTimeout(volDebounce);
  clearTimeout(toneDebounce);
  Object.keys(cvDebounce).forEach(k => clearTimeout(cvDebounce[k]));
}

onTap($('refreshBtn'), () => { resetPendingEdits(); pollLive(); toast('Refreshed'); });
onTap($('pwrBtn'), () => {
  if (!live || !live.ok) return;
  const pb = $('pwrBtn');
  if (live.power !== 'ON') {
    clearPwrArm();
    live.power = 'ON';
    renderPowerButton(live);
    sendCmds(['PWON'], 'Powering ON Denon…');
    return;
  }
  if (!pb.dataset.armed) {
    pb.dataset.armed = '1';
    pb.className = 'btn sm pwr-btn armed';
    pb.textContent = 'Tap again: Standby';
    toast('Tap again within 3s to confirm');
    clearTimeout(pwrArmTimer);
    pwrArmTimer = setTimeout(() => {
      clearPwrArm();
      renderPowerButton(live);
    }, 3000);
    return;
  }
  clearPwrArm();
  live.power = 'STANDBY';
  renderPowerButton(live);
  sendCmds(['PWSTANDBY'], 'Standby');
});
document.querySelectorAll('[data-preset]').forEach(btn => {
  onTap(btn, () => applyPreset(btn.dataset.preset, btn.textContent.trim()));
});

onTap($('volDn3'), () => stepVol(-3));
onTap($('volDn1'), () => stepVol(-1));
onTap($('volUp1'), () => stepVol(1));
onTap($('volUp3'), () => stepVol(3));
onTap($('muteBtn'), () => {
  const nextMuted = !(live && live.muted);
  if (live) live.muted = nextMuted;
  $('muteBtn').classList.toggle('active', nextMuted);
  $('muteBtn').textContent = nextMuted ? '🔊 Unmute' : '🔇 Mute';
  sendCmds([nextMuted ? 'MUON' : 'MUOFF'], nextMuted ? 'Muted' : 'Unmuted');
});

document.querySelectorAll('[data-cmds]').forEach(btn => {
  onTap(btn, () => {
    document.querySelectorAll('[data-cmds][data-match]').forEach(b => b.classList.toggle('active', b === btn));
    $('surrPill').textContent = `Mode: ${btn.textContent.trim()}`;
    sendCmds(btn.dataset.cmds.split(','), btn.textContent.trim());
  });
});
document.querySelectorAll('[data-dco]').forEach(btn => {
  onTap(btn, () => {
    const val = btn.dataset.dco;
    document.querySelectorAll('[data-dco]').forEach(b => b.classList.toggle('active', b === btn));
    $('dcoInfo').textContent = `D.COMP: ${val}`;
    sendCmds([`PSDCO ${val}`], `D.COMP ${val}`);
  });
});
onTap($('cinemaEqBtn'), () => {
  const next = (live && live.cinemaEq === 'ON') ? 'OFF' : 'ON';
  if (live) live.cinemaEq = next;
  $('cinemaEqBtn').textContent = `Cinema EQ: ${next}`;
  $('cinemaEqBtn').classList.toggle('active', next === 'ON');
  sendCmds([`PSCINEMA EQ.${next}`], `Cinema EQ ${next}`);
});
onTap($('toneCtrlBtn'), () => {
  const next = (live && live.toneCtrl === 'ON') ? 'OFF' : 'ON';
  if (live) live.toneCtrl = next;
  $('toneCtrlBtn').textContent = `Tone Control: ${next}`;
  $('toneCtrlBtn').classList.toggle('active', next === 'ON');
  sendCmds([`PSTONE CTRL ${next}`], `Tone Control ${next}`);
});

onTap($('bassDn'), () => stepTone('bass', curBassDb - 1));
onTap($('bassUp'), () => stepTone('bass', curBassDb + 1));
onTap($('bassZero'), () => stepTone('bass', 0));
onTap($('trebleDn'), () => stepTone('treble', curTrebleDb - 1));
onTap($('trebleUp'), () => stepTone('treble', curTrebleDb + 1));
onTap($('trebleZero'), () => stepTone('treble', 0));

wireTwoTap($('cvResetBtn'), 'Reset All 0 dB', 'Tap again: Reset 0 dB', () => {
  resetPendingEdits();
  sendCmds(['CVZRL'], 'All speaker trims reset to 0 dB');
});
wireTwoTap($('standbyBtn'), 'Standby', 'Tap again: Standby', () => {
  sendCmds(['PWSTANDBY'], 'Standby');
});

document.querySelectorAll('[data-tvin]').forEach(btn => {
  onTap(btn, async () => {
    const action = btn.dataset.tvin;
    const prevActive = live ? String(live.mainTvInput || '').toLowerCase() : '';
    document.querySelectorAll('[data-tvin]').forEach(b => b.classList.toggle('active', b === btn));
    toast(`Hisense → ${btn.textContent.trim()}…`);
    try {
      const r = await fetch('/api/displays/action', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ target: 'tv', action }),
      }).then(x => x.json());
      if (r.ok) {
        if (live) live.mainTvInput = action;
        toast(r.message || `Hisense: ${btn.textContent.trim()}`);
      } else {
        document.querySelectorAll('[data-tvin]').forEach(b => b.classList.toggle('active', !!prevActive && b.dataset.tvin === prevActive));
        toast(r.error || 'Failed');
      }
      await pollLive();
    } catch {
      document.querySelectorAll('[data-tvin]').forEach(b => b.classList.toggle('active', !!prevActive && b.dataset.tvin === prevActive));
      toast('Request failed');
    }
  });
});

document.querySelectorAll('[data-mon]').forEach(btn => {
  onTap(btn, async () => {
    const action = btn.dataset.mon;
    document.querySelectorAll('[data-mon]').forEach(b => b.classList.toggle('active', b === btn));
    toast('Switching HDMI Out…');
    try {
      const r = await fetch('/api/displays/action', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ target: 'avr', action }),
      }).then(x => x.json());
      toast(r.ok ? `HDMI Out: ${r.monitorOut || action}` : (r.error || 'Failed'));
      await pollLive();
    } catch {
      toast('Request failed');
    }
  });
});

pollLive();
setInterval(() => { if (!document.hidden) pollLive(); }, 12000);
</script>
</body>
</html>
"""
