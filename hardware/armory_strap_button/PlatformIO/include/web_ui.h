#pragma once
#include <Arduino.h>

static const char WEB_UI_HTML[] PROGMEM = R"rawlit(<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>ArmoryClicker</title>
<style>
  :root{--bg:#0b0f17;--card:#131a26;--bd:#232f44;--tx:#e6edf7;--mu:#8ea0b8;--ac:#38bdf8;--ok:#22c55e;--wn:#f59e0b;--er:#ef4444;--vi:#a78bfa;}
  *{box-sizing:border-box;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
  body{margin:0;padding:16px;background:var(--bg);color:var(--tx);display:flex;justify-content:center}
  .wrap{width:100%;max-width:760px;display:grid;gap:14px}
  .top{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}
  h1{margin:0;font-size:1.3rem}
  .pill{font-size:.78rem;padding:4px 10px;border-radius:999px;border:1px solid var(--bd);background:var(--card);color:var(--ac);font-weight:600}
  .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px}
  .card{background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:14px}
  .lbl{font-size:.75rem;color:var(--mu);text-transform:uppercase;letter-spacing:.06em}
  .val{font-size:1.4rem;font-weight:700;margin-top:4px}
  .sub{font-size:.82rem;color:var(--mu);margin-top:4px;line-height:1.35}
  .row{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px;align-items:center}
  button{background:#1d2738;color:var(--tx);border:1px solid var(--bd);border-radius:8px;padding:8px 12px;font-weight:600;cursor:pointer;font-size:.84rem}
  button:hover{border-color:var(--ac)}
  button.pri{background:#0284c7;border-color:#0284c7;color:#fff}
  button.act{background:#0f3a52;border-color:var(--ac);color:var(--ac)}
  button.dan{background:#3b1820;border-color:#7f1d1d;color:#fecaca}
  button.trn{background:#422006;border-color:#f59e0b;color:#fde68a}
  label.fld{font-size:.78rem;color:var(--mu);display:flex;flex-direction:column;gap:3px}
  input[type=number],select{width:82px;background:#0b111c;color:var(--tx);border:1px solid var(--bd);border-radius:6px;padding:6px 8px;font-weight:600}
  select{width:auto}
  input[type=file]{color:var(--mu);font-size:.84rem;max-width:100%}
  .vu{height:14px;background:#0b111c;border:1px solid var(--bd);border-radius:999px;overflow:hidden;margin-top:10px}
  .vu>div{height:100%;width:0%;background:linear-gradient(90deg,var(--ok) 0%,var(--wn) 72%,var(--er) 100%);transition:width .10s ease-out}
  canvas.wave{width:100%;height:54px;display:block;margin-top:10px;background:#0b111c;border:1px solid var(--bd);border-radius:8px}
  .gest{margin-top:10px;border:2px solid var(--bd);border-radius:12px;padding:16px;text-align:center;background:#0b111c;transition:transform .12s,border-color .15s,background .15s}
  .gest.pop{transform:scale(1.02)}
  .gest-big{font-size:1.8rem;font-weight:800;letter-spacing:.04em}
  .gest-sub{font-size:.84rem;color:var(--mu);margin-top:4px}
  .hist{margin-top:8px;display:flex;flex-wrap:wrap;gap:6px}
  .chip{font-size:.75rem;padding:3px 8px;border-radius:999px;border:1px solid var(--bd);background:#0f172a;font-weight:600}
  .log{margin-top:8px;max-height:110px;overflow:auto;background:#0b111c;border:1px solid var(--bd);border-radius:8px;padding:8px;font-family:ui-monospace,monospace;font-size:.77rem;color:#cbd5e1}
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
    </div>
  </div>
  <div class="card">
    <div class="lbl">Live Gesture Simulator &amp; Timing Trainer (75 ms Poll)</div>
    <div class="sub" id="trnStat">Start Silent Trainer to flash exact <b>Single Click / Double Click / Triple Click / Long Hold</b> the instant Armory would receive it — zero OptiPlex triggers.</div>
    <div class="row">
      <button id="trnBtn" onclick="toggleTrain()">Start Silent Trainer</button>
      <button onclick="post('/api/train','Cleared',{clear:true});$('gestHist').innerHTML=''">Clear</button>
      <button id="recBtn" class="pri" onclick="applyRec()" style="display:none">Apply Recommended</button>
    </div>
    <div class="gest" id="gestBox">
      <div class="gest-big" id="gestBig" style="color:var(--mu)">IDLE</div>
      <div class="gest-sub" id="gestSub">Turn on Silent Trainer, then click to simulate live command latency</div>
    </div>
    <div class="hist" id="gestHist"></div>
    <div class="row">
      <label class="fld">Multi-Tap Gap (ms)<input id="inTap" type="number" min="100" max="650" /></label>
      <button style="margin-top:14px" onclick="nudgeTap(-20)">-20 ms</button>
      <button style="margin-top:14px" onclick="nudgeTap(20)">+20 ms</button>
      <label class="fld">Long Hold (ms)<input id="inHold" type="number" min="250" max="1500" /></label>
      <label class="fld">Deep Sleep (min)<input id="inSleep" type="number" min="2" max="60" /></label>
      <label class="fld">Transport<select id="inTx"><option value="wifi">Wi-Fi (Router)</option><option value="espnow_ptt">ESP-NOW Push-to-Talk (Max Battery)</option><option value="espnow_hot">ESP-NOW Always-Hot Mic (Live Voice)</option></select></label>
      <button class="pri" style="margin-top:14px" onclick="saveCfg()">Save Timings</button>
    </div>
    <div class="log" id="tapLog">No raw taps captured yet.</div>
    <div class="toast" id="msg"></div>
  </div>
  <div class="card">
    <div class="lbl">Live INMP441 Mic Test (D2=SCK • D3=WS • D4=SD • L/R=GND)</div>
    <div class="sub" id="micStat">Mic driver: checking...</div>
    <div class="row">
      <button id="micMeterBtn" onclick="toggleMicMeter()">Start Live Meter</button>
      <label class="fld">Length<select id="micSec"><option value="2">2s</option><option value="3" selected>3s</option><option value="5">5s</option></select></label>
      <label class="fld">Gain<select id="micGain" onchange="saveMicGain()"><option value="2">2x (+6 dB)</option><option value="4">4x (+12 dB)</option><option value="8" selected>8x (+18 dB, Rec)</option><option value="12">12x (+21 dB)</option></select></label>
      <button id="micRecBtn" class="pri" style="margin-top:14px" onclick="recMic()">Record &amp; Play WAV</button>
      <a id="micDl" style="display:none;margin-top:14px;color:var(--ac);font-size:.84rem;font-weight:600;text-decoration:none" download="armory_mic.wav">Download WAV</a>
    </div>
    <div class="vu"><div id="micVu"></div></div>
    <div class="sub" id="micDb">RMS: -- dBFS • Peak: -- dBFS • Non-zero: --%</div>
    <canvas id="micWave" class="wave" width="700" height="54"></canvas>
    <audio id="micAudio" controls style="width:100%;margin-top:8px;display:none"></audio>
  </div>
  <div class="card">
    <div class="lbl">Test Triggers &amp; Browser OTA (/update)</div>
    <div class="row">
      <button onclick="testAct('check')">1x Check</button>
      <button onclick="testAct('record')">2x Record</button>
      <button onclick="testAct('undo')">3x Undo</button>
      <button onclick="testAct('voice')">Hold Voice</button>
    </div>
    <div class="row" style="margin-top:8px">
      <span class="lbl" style="margin-right:4px">Haptic (D10)</span>
      <button id="hapBtn" onclick="toggleHaptic()">Enabled</button>
      <button onclick="testHaptic('single')">Single</button>
      <button onclick="testHaptic('double')">Double</button>
      <button onclick="testHaptic('triple')">Triple</button>
      <button onclick="testHaptic('voice')">Voice</button>
      <button onclick="testHaptic('error')">Error</button>
      <label class="fld" style="flex-direction:row;align-items:center;gap:4px">Duration (ms)<input id="hapMs" type="number" min="40" max="300" step="10" value="110" oninput="dirtyHapMs=true" style="width:72px" /></label>
      <button class="pri" onclick="saveHapticMs()">Save ms</button>
    </div>
    <form id="otaForm" class="row">
      <input type="file" id="bin" accept=".bin" required />
      <button type="submit" class="pri">Flash .bin OTA</button>
    </form>
    <div class="bar" id="pbar"><div id="pfill"></div></div>
    <div class="toast" id="otaMsg"></div>
  </div>
  <div class="card">
    <div class="lbl">Boot &amp; Wake Diagnostics Log</div>
    <div class="sub" id="diagSum">Reset: -- • Wi-Fi: -- ms • Page Ready: -- ms • Trigger POST: -- ms • Boots: 0 / Sleeps: 0 / Panics: 0</div>
    <div class="log" id="diagLog">Waiting for status...</div>
  </div>
</div>
<script>
const $ = id => document.getElementById(id);
let curTrain = false, dirtyInputs = false, recTap = 280, lastEvSeq = null, evRunning = false;
let micMeterOn = false, micTimer = null, micRecording = false, micBlobUrl = null, statusFails = 0, micFails = 0, dirtyMicGain = false, hapOn = true, dirtyHapMs = false;
let apiQ = Promise.resolve();
function qFetch(url, opts){
  const p = apiQ.then(() => fetch(url, Object.assign({cache:'no-store'}, opts||{})));
  apiQ = p.then(()=>{}, ()=>{});
  return p;
}
function saveMicGain(){ dirtyMicGain = true; post('/api/config','Saved mic gain ('+$('micGain').value+'x)', {mic_gain: +$('micGain').value}).then(ok=>{ if(ok) dirtyMicGain = false; }); }
function drawWave(pcm){
  const c = $('micWave'), ctx = c.getContext('2d'), w = c.width, h = c.height;
  ctx.clearRect(0,0,w,h);
  ctx.strokeStyle = '#1f2937'; ctx.beginPath(); ctx.moveTo(0,h/2); ctx.lineTo(w,h/2); ctx.stroke();
  if(!pcm.length) return;
  const step = Math.max(1, Math.floor(pcm.length / w));
  ctx.strokeStyle = '#38bdf8'; ctx.lineWidth = 1.4; ctx.beginPath();
  for(let x=0; x<w; x++){
    const i0 = Math.min(pcm.length-1, x*step), i1 = Math.min(pcm.length, i0+step);
    let mn = 0, mx = 0;
    for(let i=i0; i<i1; i++){ const v = pcm[i]/32768; if(v<mn) mn=v; if(v>mx) mx=v; }
    const y0 = (0.5 - mx*0.48)*h, y1 = (0.5 - mn*0.48)*h;
    ctx.moveTo(x+0.5, y0); ctx.lineTo(x+0.5, Math.max(y0+1, y1));
  }
  ctx.stroke();
}
async function pollMic(){
  if(!micMeterOn || micRecording) return;
  try{
    const g = $('micGain').value || 4;
    const r = await qFetch('/api/mic/level?gain='+encodeURIComponent(g));
    if(!r.ok) throw new Error('HTTP '+r.status);
    const d = await r.json();
    micFails = 0;
    $('micVu').style.width = (d.peak_pct||0) + '%';
    const st = String(d.status||'err').toUpperCase();
    $('micStat').textContent = 'Wiring Health: ' + st + (st==='ALL_ZEROS'?' (check SD/SCK/WS or 3.3V)':st==='RAILING'?' (check SD/L-R->GND)':' (16 kHz I2S OK)');
    $('micDb').textContent = 'RMS: '+d.rms_dbfs+' dBFS • Peak: '+d.peak_dbfs+' dBFS • Non-zero: '+d.nonzero_pct+'%';
  }catch(e){ if(++micFails >= 3) $('micStat').textContent = 'Mic poll error'; }
  if(micMeterOn && !micRecording) micTimer = setTimeout(pollMic, 220);
}
function toggleMicMeter(){
  micMeterOn = !micMeterOn;
  micFails = 0;
  $('micMeterBtn').className = micMeterOn ? 'act' : '';
  $('micMeterBtn').textContent = micMeterOn ? 'Stop Live Meter' : 'Start Live Meter';
  if(micTimer){ clearTimeout(micTimer); micTimer = null; }
  if(micMeterOn) pollMic();
}
async function recMic(){
  if(micRecording) return;
  const wasMeter = micMeterOn;
  if(micTimer){ clearTimeout(micTimer); micTimer = null; }
  micRecording = true; $('micRecBtn').disabled = true;
  const sec = +($('micSec').value||3), gain = +($('micGain').value||4);
  $('micStat').textContent = 'Recording ' + sec + 's (' + gain + 'x)... SPEAK NOW!';
  try{
    await apiQ;
    const r = await fetch('/api/mic/record?sec='+sec+'&gain='+gain, {cache:'no-store'});
    if(!r.ok) throw new Error('HTTP '+r.status);
    const buf = await r.arrayBuffer();
    if(buf.byteLength <= 44) throw new Error('Empty WAV');
    const pcm = new Int16Array(buf, 44);
    let pk = 0, sq = 0;
    for(let i=0; i<pcm.length; i++){ const a = Math.abs(pcm[i]); if(a>pk) pk=a; sq += pcm[i]*pcm[i]; }
    const rmsDb = (20*Math.log10(Math.max(Math.sqrt(sq/pcm.length),0.5)/32768)).toFixed(1);
    const pkDb = (20*Math.log10(Math.max(pk,0.5)/32768)).toFixed(1);
    drawWave(pcm);
    if(micBlobUrl) URL.revokeObjectURL(micBlobUrl);
    micBlobUrl = URL.createObjectURL(new Blob([buf], {type:'audio/wav'}));
    const au = $('micAudio'); au.src = micBlobUrl; au.style.display = 'block';
    const dl = $('micDl'); dl.href = micBlobUrl; dl.style.display = 'inline';
    au.play().catch(()=>{});
    $('micStat').textContent = 'Captured ' + sec + 's WAV (' + (buf.byteLength/1024).toFixed(1) + ' KB) — Peak ' + pkDb + ' dBFS / RMS ' + rmsDb + ' dBFS';
    $('micDb').textContent = 'Clip RMS: ' + rmsDb + ' dBFS • Peak: ' + pkDb + ' dBFS • Samples: ' + pcm.length;
  }catch(e){ $('micStat').textContent = 'Record failed: ' + e.message; }
  micRecording = false; $('micRecBtn').disabled = false;
  if(wasMeter && micMeterOn) pollMic();
}
function fmtSec(s){s=Math.max(0,s|0);return Math.floor(s/60)+'m '+(s%60)+'s';}
['inTap','inHold','inSleep','inTx'].forEach(id=>$(id).addEventListener('input',()=>{dirtyInputs=true;}));
function flashGesture(ev){
  const colMap = {'Single Click':'var(--ac)','Double Click':'var(--ok)','Triple Click':'var(--wn)','Long Hold':'var(--vi)'};
  const col = colMap[ev.label] || 'var(--tx)';
  $('gestBig').textContent = ev.label.toUpperCase() + '  (' + ev.action + ')';
  $('gestBig').style.color = col;
  $('gestSub').textContent = 'Trigger delay: ' + ev.decide_ms + ' ms • Tap gap: ' + ev.gap_ms + ' ms • Hold: ' + ev.hold_ms + ' ms';
  $('gestBox').style.borderColor = col;
  $('gestBox').classList.add('pop');
  setTimeout(()=>$('gestBox').classList.remove('pop'), 180);
  const chip = document.createElement('span');
  chip.className = 'chip'; chip.style.borderColor = col; chip.style.color = col;
  chip.textContent = '#' + ev.seq + ' ' + ev.label + (ev.gap_ms ? ' ('+ev.gap_ms+'ms)' : '');
  const h = $('gestHist'); h.prepend(chip);
  while(h.children.length > 10) h.removeChild(h.lastChild);
}
async function evLoop(){
  if(!curTrain){ evRunning = false; return; }
  evRunning = true;
  if(!micRecording){
    try{
      const r = await qFetch('/api/event');
      const ev = await r.json();
      if(lastEvSeq === null) lastEvSeq = ev.seq;
      else if(ev.seq > lastEvSeq){ lastEvSeq = ev.seq; flashGesture(ev); }
    }catch(e){}
  }
  if(curTrain) setTimeout(evLoop, micRecording ? 500 : 75); else evRunning = false;
}
async function pollStatus(){
  if(micRecording){ setTimeout(pollStatus, 600); return; }
  try{
    const r = await qFetch('/api/status');
    const d = await r.json();
    statusFails = 0;
    if(lastEvSeq === null && d.last_event_seq !== undefined) lastEvSeq = d.last_event_seq;
    const wasTrain = curTrain;
    curTrain = !!d.training;
    if(curTrain && !evRunning) evLoop();
    if(curTrain && !wasTrain){ $('gestBig').textContent='WAITING FOR CLICK...'; $('gestBig').style.color='var(--wn)'; }
    if(!curTrain && wasTrain){ $('gestBig').textContent='IDLE (LIVE WORKOUT MODE)'; $('gestBig').style.color='var(--mu)'; }
    $('rev').textContent = (d.rev||'Rev ?') + ' • ' + (d.wifi_ps||'min_modem');
    if(d.haptic_enabled !== undefined){ hapOn = !!d.haptic_enabled; $('hapBtn').className = hapOn ? 'act' : ''; $('hapBtn').textContent = hapOn ? 'Haptic: ON' : 'Haptic: OFF'; }
    if(!dirtyHapMs && d.haptic_ms) $('hapMs').value = d.haptic_ms;
    if(!dirtyMicGain && d.mic_gain) $('micGain').value = String(d.mic_gain);
    if(!micMeterOn && !micRecording && $('micStat').textContent==='Mic driver: checking...') $('micStat').textContent = d.mic_ready ? 'I2S driver READY — click Start Live Meter or Record & Play WAV' : 'I2S driver NOT READY (check Safe Rescue or pin init)';
    $('net').textContent = (d.ip||'') + ' (' + (d.mdns||'armoryclicker.local') + ') • TX: ' + (d.transport||'wifi').toUpperCase();
    $('battPct').textContent = d.batt_pct + '%';
    $('battPct').style.color = d.batt_pct<=15?'var(--er)':d.batt_pct<=35?'var(--wn)':'var(--ok)';
    $('battSub').textContent = (d.batt_v>0?d.batt_v.toFixed(2)+' V':'Estimated') + ' • ' + (d.batt_source==='adc_a0'?'ADC A0':'Est. (250 mAh / 22 mA)');
    $('rssi').textContent = d.rssi + ' dBm';
    $('sleepSub').textContent = (d.usb_plugged ? 'USB connected — deep sleep paused' : ('Sleep in '+fmtSec(d.sleep_in_sec)+' ('+d.sleep_min+'m)')) + ' • Drops: '+d.wifi_drops + ' • RX: ' + (d.rx_mac||'unpaired');
    $('diagSum').textContent = 'Reset: '+(d.reset_reason||'--')+(d.safe_rescue?' [SAFE RESCUE]':'')+' • Wi-Fi: '+(d.wifi_ms||0)+' ms • Ready: '+(d.ready_ms||0)+' ms • POST: '+(d.last_http_ms||0)+' ms • Boots: '+(d.boot_count||0)+' / Sleeps: '+(d.sleep_count||0)+' / Panics: '+(d.panic_count||0);
    const dl = d.diag_log || [];
    $('diagLog').innerHTML = dl.length ? dl.slice().reverse().map(x=>x.replace(/&/g,'&amp;').replace(/</g,'&lt;')).join('<br>') : 'No boot/wake events logged yet.';
    $('trig').textContent = d.triggers_sent + ' triggers';
    $('lastAct').textContent = 'Last: ' + d.last_action;
    $('trnBtn').className = curTrain ? 'trn' : '';
    $('trnBtn').textContent = curTrain ? 'TRAINING ACTIVE (Click to Stop)' : 'Start Silent Trainer';
    if(!dirtyInputs){
      $('inTap').value = d.multi_tap_ms;
      $('inHold').value = d.long_press_ms;
      $('inSleep').value = d.sleep_min;
      if(d.transport) $('inTx').value = (d.transport==='espnow' ? 'espnow_ptt' : d.transport);
    }
    const smps = d.samples || [];
    if(smps.length){
      const gaps = smps.map(s=>s.gap_ms).filter(g=>g>0 && g<=450);
      const holds = smps.map(s=>s.hold_ms).filter(h=>h>=260);
      const maxG = gaps.length ? Math.max(...gaps) : 0;
      const minH = holds.length ? Math.min(...holds) : 0;
      if(maxG > 0){
        recTap = Math.min(450, Math.max(120, maxG + 45));
        $('recBtn').style.display = '';
        $('recBtn').textContent = 'Apply Rec (' + recTap + ' ms)';
      } else { $('recBtn').style.display = 'none'; }
      $('trnStat').textContent = 'Slowest rapid gap (pauses >450 ms ignored): ' + (maxG?maxG+' ms':'--') + ' (Rec: '+(maxG?recTap+' ms':'--')+') • Shortest hold (>=260ms): '+(minH?minH+' ms':'--');
      $('tapLog').innerHTML = smps.slice().reverse().map(s=>{
        const gTxt = s.gap_ms > 450 ? '<span style="color:var(--mu)">'+s.gap_ms+' ms (pause)</span>' : '<b>'+s.gap_ms+' ms</b>';
        return '#'+s.seq+': gap '+gTxt+' • hold <b>'+s.hold_ms+' ms</b>';
      }).join('<br>');
    } else {
      $('recBtn').style.display = 'none';
      $('tapLog').textContent = curTrain ? 'Listening silently for button taps...' : 'No raw taps captured yet.';
    }
  }catch(e){ if(++statusFails >= 3) $('net').textContent='Offline / Reconnecting...'; }
  setTimeout(pollStatus, curTrain ? 800 : micMeterOn ? 2500 : 2000);
}
async function post(url, txt, body){
  $('msg').textContent = 'Sending...';
  try{
    const r = await qFetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):'{}'});
    $('msg').textContent = r.ok ? txt : ('Error '+r.status);
    return !!r.ok;
  }catch(e){
    $('msg').textContent = 'Error: ' + (e && e.message ? e.message : 'network');
    return false;
  }
}
function toggleTrain(){ post('/api/train', curTrain?'Trainer stopped':'Silent Trainer ACTIVE — click to test speed!', {enabled: !curTrain}); }
function nudgeTap(delta){
  const cur = +$('inTap').value || 280;
  $('inTap').value = Math.min(650, Math.max(100, cur + delta));
  saveCfg();
}
function applyRec(){ $('inTap').value = recTap; saveCfg(); }
async function saveCfg(){
  dirtyInputs = true;
  const ok = await post('/api/config','Saved settings to NVS (reboot if transport changed)', {
    multi_tap_ms: +$('inTap').value, long_press_ms: +$('inHold').value, sleep_min: +$('inSleep').value, transport: $('inTx').value
  });
  if(ok) dirtyInputs = false;
}
function testAct(a){ post('/api/test','Sent action: '+a,{action:a}); }
function toggleHaptic(){ post('/api/config','Haptic '+(hapOn?'OFF':'ON'),{haptic_enabled:!hapOn}); }
function testHaptic(p){ const ms = Math.max(40, Math.min(300, +$('hapMs').value||110)); post('/api/haptic','Haptic '+p+' ('+ms+' ms)',{pattern:p, ms:ms}); }
function saveHapticMs(){ const ms = Math.max(40, Math.min(300, +$('hapMs').value||110)); $('hapMs').value = ms; post('/api/config','Saved haptic duration: '+ms+' ms',{haptic_ms:ms}).then(ok=>{ if(ok) dirtyHapMs = false; }); }
$('otaForm').onsubmit = ev => {
  ev.preventDefault();
  const f = $('bin').files[0]; if(!f) return;
  const fd = new FormData(); fd.append('update', f, f.name);
  const xhr = new XMLHttpRequest();
  $('pbar').style.display='block'; $('pfill').style.width='0%'; $('otaMsg').textContent='Uploading...';
  xhr.upload.onprogress = e => { if(e.lengthComputable) $('pfill').style.width=Math.round(e.loaded*100/e.total)+'%'; };
  xhr.onload = () => { $('otaMsg').textContent = xhr.status===200?'Flash complete! Rebooting...':'Upload failed: '+xhr.status; if(xhr.status===200) setTimeout(()=>location.reload(),8500); };
  xhr.onerror = () => { $('otaMsg').textContent='Connection lost during reboot...'; setTimeout(()=>location.reload(),8500); };
  xhr.open('POST','/update',true); xhr.send(fd);
};
pollStatus();
</script>
</body>
</html>)rawlit";
