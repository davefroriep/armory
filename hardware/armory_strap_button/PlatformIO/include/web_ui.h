#pragma once
#include <Arduino.h>

static const char WEB_UI_HTML[] PROGMEM = R"rawlit(<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>ArmoryClicker</title>
<style>
  :root{--bg:#0b0f17;--card:#131a26;--bd:#232f44;--tx:#e6edf7;--mu:#8ea0b8;--ac:#38bdf8;--ok:#22c55e;--wn:#f59e0b;--er:#ef4444;}
  *{box-sizing:border-box;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
  body{margin:0;padding:16px;background:var(--bg);color:var(--tx);display:flex;justify-content:center}
  .wrap{width:100%;max-width:720px;display:grid;gap:14px}
  .top{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}
  h1{margin:0;font-size:1.3rem;letter-spacing:.02em}
  .pill{font-size:.78rem;padding:4px 10px;border-radius:999px;border:1px solid var(--bd);background:var(--card);color:var(--ac);font-weight:600}
  .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px}
  .card{background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:14px}
  .lbl{font-size:.75rem;color:var(--mu);text-transform:uppercase;letter-spacing:.06em}
  .val{font-size:1.45rem;font-weight:700;margin-top:4px}
  .sub{font-size:.82rem;color:var(--mu);margin-top:4px}
  .row{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
  button{background:#1d2738;color:var(--tx);border:1px solid var(--bd);border-radius:8px;padding:8px 12px;font-weight:600;cursor:pointer;font-size:.86rem}
  button:hover{border-color:var(--ac)}
  button.pri{background:#0284c7;border-color:#0284c7;color:#fff}
  button.act{background:#0f3a52;border-color:var(--ac);color:var(--ac)}
  button.dan{background:#3b1820;border-color:#7f1d1d;color:#fecaca}
  input[type=file]{color:var(--mu);font-size:.85rem;max-width:100%}
  .bar{height:8px;background:#0f172a;border-radius:999px;overflow:hidden;margin-top:8px;display:none}
  .bar>div{height:100%;width:0%;background:var(--ok);transition:width .15s}
  .toast{font-size:.84rem;color:var(--ok);min-height:18px;margin-top:6px}
</style>
</head>
<body>
<div class="wrap">
  <div class="top">
    <h1>ArmoryClicker <span id="rev" class="pill">...</span></h1>
    <span id="net" class="pill">Connecting...</span>
  </div>
  <div class="grid">
    <div class="card">
      <div class="lbl">Battery Life</div>
      <div class="val" id="battPct">--%</div>
      <div class="sub" id="battSub">--</div>
      <div class="row"><button onclick="post('/api/batt-reset','Marked 100% charged')">Mark Charged 100%</button></div>
    </div>
    <div class="card">
      <div class="lbl">Wi-Fi &amp; Sleep Timer</div>
      <div class="val" id="rssi">-- dBm</div>
      <div class="sub" id="sleepSub">--</div>
      <div class="row">
        <button onclick="post('/api/reboot','Rebooting...')">Reboot</button>
        <button class="dan" onclick="post('/api/sleep','Entering deep sleep...')">Sleep Now</button>
      </div>
    </div>
    <div class="card">
      <div class="lbl">Activity</div>
      <div class="val" id="trig">0 triggers</div>
      <div class="sub" id="lastAct">Last: none</div>
      <div class="row">
        <button id="m1" onclick="setMode('one_button')">1-Button Mode</button>
        <button id="m2" onclick="setMode('two_button')">2-Button Mode</button>
      </div>
    </div>
  </div>
  <div class="card">
    <div class="lbl">Test Triggers (Sends Live HTTP Action to OptiPlex)</div>
    <div class="row">
      <button class="pri" onclick="testAct('check')">1x Check</button>
      <button onclick="testAct('record')">2x Record</button>
      <button onclick="testAct('undo')">3x Undo</button>
      <button onclick="testAct('voice')">Hold Voice</button>
    </div>
    <div class="toast" id="msg"></div>
  </div>
  <div class="card">
    <div class="lbl">Firmware Recovery &amp; Browser OTA Update (/update)</div>
    <div class="sub">Upload compiled PlatformIO <code>firmware.bin</code>. Normal boots also hold a 5s ArduinoOTA rescue window; panics lock in safe OTA mode automatically.</div>
    <form id="otaForm" class="row">
      <input type="file" id="bin" accept=".bin" required />
      <button type="submit" class="pri">Flash Firmware</button>
    </form>
    <div class="bar" id="pbar"><div id="pfill"></div></div>
    <div class="toast" id="otaMsg"></div>
  </div>
</div>
<script>
const $ = id => document.getElementById(id);
function fmtSec(s){s=Math.max(0,s|0);return Math.floor(s/60)+'m '+(s%60)+'s';}
async function poll(){
  try{
    const r = await fetch('/api/status',{cache:'no-store'});
    const d = await r.json();
    $('rev').textContent = d.rev || 'Rev ?';
    $('net').textContent = (d.ip||'') + ' (' + (d.mdns||'armoryclicker.local') + ')';
    $('battPct').textContent = d.batt_pct + '%';
    $('battPct').style.color = d.batt_pct <= 15 ? 'var(--er)' : d.batt_pct <= 35 ? 'var(--wn)' : 'var(--ok)';
    const vTxt = d.batt_v > 0 ? d.batt_v.toFixed(2)+' V' : 'Estimated';
    const src = d.batt_source === 'adc_a0' ? 'ADC A0 Divider' : 'Est. (250 mAh runtime)';
    $('battSub').textContent = vTxt + ' • ' + src;
    $('rssi').textContent = d.rssi + ' dBm';
    $('sleepSub').textContent = 'Awake '+fmtSec(d.awake_sec)+' • Sleep in '+fmtSec(d.sleep_in_sec)+' • Drops: '+d.wifi_drops;
    $('trig').textContent = d.triggers_sent + ' triggers';
    $('lastAct').textContent = 'Last: ' + d.last_action;
    $('m1').className = d.mode === 'one_button' ? 'act' : '';
    $('m2').className = d.mode === 'two_button' ? 'act' : '';
  }catch(e){ $('net').textContent='Offline / Reconnecting...'; }
}
async function post(url, txt, body){
  $('msg').textContent = 'Sending...';
  const r = await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):'{}'});
  $('msg').textContent = r.ok ? txt : ('Error '+r.status);
  setTimeout(poll, 350);
}
function testAct(a){ post('/api/test','Sent action: '+a,{action:a}); }
function setMode(m){ post('/api/config','Mode -> '+m,{mode:m}); }
$('otaForm').onsubmit = ev => {
  ev.preventDefault();
  const f = $('bin').files[0]; if(!f) return;
  const fd = new FormData(); fd.append('update', f, f.name);
  const xhr = new XMLHttpRequest();
  $('pbar').style.display='block'; $('pfill').style.width='0%'; $('otaMsg').textContent='Uploading...';
  xhr.upload.onprogress = e => { if(e.lengthComputable) $('pfill').style.width=Math.round(e.loaded*100/e.total)+'%'; };
  xhr.onload = () => {
    $('otaMsg').textContent = xhr.status===200 ? 'Flash complete! Rebooting (5s rescue window)...' : ('Upload failed: '+xhr.status);
    if(xhr.status===200) setTimeout(()=>location.reload(), 8500);
  };
  xhr.onerror = () => { $('otaMsg').textContent='Connection lost during reboot...'; setTimeout(()=>location.reload(), 8500); };
  xhr.open('POST','/update',true); xhr.send(fd);
};
poll(); setInterval(poll, 2000);
</script>
</body>
</html>)rawlit";
