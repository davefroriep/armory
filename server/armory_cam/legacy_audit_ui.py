"""Stage 3/4 Review UI (`/legacy-audit`) + Flask route registration for Legacy Lift Archive.

Mounts cleanly on `ArmoryCamDVR` (`http://192.168.1.152:8766/legacy-audit`) with zero
impact on live `S:\\ArmoryCam\\clips\\`.
"""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any

from flask import Flask, Response, jsonify, request, send_file
import cv2
import numpy as np

try:
    from . import legacy_pipeline as lp
    from . import legacy_rep_verifier as lrv
    from . import legacy_takeout_pull as ltp
except ImportError:
    import legacy_pipeline as lp
    import legacy_rep_verifier as lrv
    import legacy_takeout_pull as ltp

_PULL_LOCK = threading.Lock()
_PULL_STATE: dict[str, Any] = {
    "running": False,
    "status": "idle",
    "message": "",
    "last_check": None,
    "zips": [],
    "last_result": None,
    "error": None,
}

LEGACY_AUDIT_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="robots" content="noindex, nofollow">
<title>Armory Fit · Legacy Lift Review</title>
<style>
:root{
  --bg:#070b11;--card:#0e1520;--card2:#131d2b;--line:#1e293b;
  --fg:#f1f5f9;--mut:#94a3b8;--acc:#38bdf8;--ok:#22c55e;--warn:#f59e0b;--bad:#ef4444;--star:#eab308;
}
*{box-sizing:border-box}
body{
  margin:0;background:var(--bg);color:var(--fg);
  font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;
  line-height:1.35;-webkit-font-smoothing:antialiased;overflow-x:hidden;
}
.wrap{max-width:1380px;margin:0 auto;padding:8px 12px 60px}
button,input,select{font:inherit;color:inherit}
.hero{
  background:linear-gradient(135deg,#0f172a,#090e17);
  border:1px solid var(--line);border-radius:14px;padding:12px 14px;margin-bottom:10px;
}
.hero-top{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.eyebrow{font-size:10.5px;font-weight:800;letter-spacing:.1em;text-transform:uppercase;color:var(--acc)}
h1{margin:2px 0;font-size:clamp(18px,2.4vw,22px);line-height:1.15}
.sub{color:var(--mut);font-size:12px}
.takeout-box{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.kpis{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px;margin-top:10px}
@media (min-width:720px){.kpis{grid-template-columns:repeat(6,minmax(0,1fr));gap:8px}}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:7px 9px;min-width:0}
.kpi .lbl{font-size:9.5px;text-transform:uppercase;letter-spacing:.05em;color:var(--mut);font-weight:700}
.kpi .val{font-size:18px;font-weight:800;margin-top:1px}
.btn{
  appearance:none;display:inline-flex;align-items:center;justify-content:center;gap:4px;
  background:var(--card2);color:var(--fg);border:1px solid var(--line);
  border-radius:8px;padding:6px 10px;font-size:12px;font-weight:700;cursor:pointer;
  white-space:nowrap;-webkit-tap-highlight-color:transparent;
}
.btn:hover{border-color:var(--acc);color:var(--acc)}
.btn:disabled{opacity:.45;cursor:not-allowed}
.btn.sm{padding:4px 8px;font-size:11.5px;border-radius:7px}
.btn.xs{padding:3px 6px;font-size:11px;border-radius:6px}
.btn.acc{background:rgba(56,189,248,.16);border-color:rgba(56,189,248,.5);color:#7dd3fc}
.btn.ok{background:rgba(34,197,94,.18);border-color:rgba(34,197,94,.55);color:#86efac}
.btn.star{background:rgba(234,179,8,.16);border-color:rgba(234,179,8,.5);color:#fde047}
.btn.warn{background:rgba(245,158,11,.16);border-color:rgba(245,158,11,.5);color:#fcd34d}
.btn.bad{background:rgba(239,68,68,.16);border-color:rgba(239,68,68,.5);color:#fca5a5}
.pill{
  display:inline-flex;align-items:center;gap:4px;padding:2px 7px;border-radius:999px;
  font-size:10.5px;font-weight:800;border:1px solid var(--line);background:#172338;color:#cbd5e1;white-space:nowrap;
}
.pill.ok{background:rgba(34,197,94,.16);border-color:rgba(34,197,94,.5);color:#86efac}
.pill.warn{background:rgba(245,158,11,.16);border-color:rgba(245,158,11,.5);color:#fcd34d}
.pill.bad{background:rgba(239,68,68,.16);border-color:rgba(239,68,68,.5);color:#fca5a5}
.pill.acc{background:rgba(56,189,248,.15);border-color:rgba(56,189,248,.45);color:#7dd3fc}
.pill.star{background:rgba(234,179,8,.16);border-color:rgba(234,179,8,.5);color:#fde047}
.toolbar{
  position:sticky;top:0;z-index:20;background:rgba(7,11,17,.94);backdrop-filter:blur(10px);
  border-bottom:1px solid var(--line);padding:8px 0;margin-bottom:10px;
  display:flex;align-items:center;gap:8px;flex-wrap:wrap;
}
.tabs{display:flex;gap:4px;overflow-x:auto;scrollbar-width:none;max-width:100%}
.tabs::-webkit-scrollbar{display:none}
.tab{
  appearance:none;border:1px solid var(--line);background:var(--card);color:var(--mut);
  border-radius:999px;padding:5px 10px;font-size:11.5px;font-weight:700;cursor:pointer;white-space:nowrap;
}
.tab.on{background:rgba(56,189,248,.18);border-color:rgba(56,189,248,.55);color:#7dd3fc}
.search{
  flex:1;min-width:140px;max-width:260px;background:var(--card2);border:1px solid var(--line);
  border-radius:8px;padding:5px 9px;font-size:12px;color:var(--fg);
}
.list{display:flex;flex-direction:column;gap:12px}
.card{
  background:var(--card);border:1px solid var(--line);border-radius:14px;padding:10px 12px;
  display:flex;flex-direction:column;gap:9px;min-width:0;
}
.card.approved{border-color:rgba(34,197,94,.45)}
.card.active-card{box-shadow:0 0 0 1px rgba(56,189,248,.45)}
.card-head{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.title{font-size:14.5px;font-weight:800;display:flex;align-items:center;gap:6px;flex-wrap:wrap;min-width:0}
.meta{font-size:11.5px;color:var(--mut)}
.badges{display:flex;gap:4px;flex-wrap:wrap}
.body-grid{display:grid;grid-template-columns:1fr;gap:10px;min-width:0}
@media (max-width:859px){
  body.mode-weight .crop-box{order:-1}
}
@media (min-width:860px){
  .body-grid{grid-template-columns:minmax(280px,360px) minmax(260px,1fr) minmax(260px,340px);align-items:start}
}
.lock-btn{width:100%;margin-top:3px;justify-content:center}
.vid-box{background:#05080d;border:1px solid var(--line);border-radius:10px;overflow:hidden}
video{display:block;width:100%;max-height:380px;background:#000;object-fit:contain}
.vid-ctrls{display:flex;align-items:center;justify-content:space-between;gap:5px;padding:6px 8px;flex-wrap:wrap;background:var(--card2)}
.spd-grp{display:inline-flex;gap:2px;background:var(--bg);border:1px solid var(--line);border-radius:999px;padding:2px}
.spd{appearance:none;border:0;background:transparent;border-radius:999px;padding:3px 7px;font-size:10.5px;font-weight:800;color:var(--mut);cursor:pointer}
.spd.on{background:rgba(56,189,248,.2);color:var(--acc)}
.crop-box{background:var(--card2);border:1px solid var(--line);border-radius:10px;padding:6px;display:flex;flex-direction:column;gap:6px;min-width:0}
.crop-box img{width:100%;height:auto;border-radius:6px;cursor:zoom-in;display:block;background:#05080d}
.math-line{font-size:11.5px;color:#cbd5e1;background:var(--bg);border:1px solid var(--line);border-radius:7px;padding:5px 8px;word-break:break-word}
.reason{font-size:11px;color:var(--mut);word-break:break-word}
.edit-box{background:var(--card2);border:1px solid var(--line);border-radius:10px;padding:9px;display:flex;flex-direction:column;gap:8px;min-width:0}
.fld{display:flex;flex-direction:column;gap:3px}
.fld label{font-size:10px;text-transform:uppercase;letter-spacing:.05em;color:var(--mut);font-weight:700}
.fld select,.fld input{
  width:100%;background:var(--bg);border:1px solid var(--line);border-radius:8px;
  padding:6px 8px;font-size:13px;font-weight:700;color:var(--fg);min-width:0;
}
.row2{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.actions{display:flex;gap:6px;flex-wrap:wrap;padding-top:4px;border-top:1px solid var(--line)}
.actions .btn{flex:1 1 auto}
.empty{text-align:center;color:var(--mut);padding:36px 12px;border:1px dashed var(--line);border-radius:12px}
.lightbox{
  position:fixed;inset:0;z-index:99;background:rgba(3,6,11,.96);display:none;
  align-items:center;justify-content:center;overflow:hidden;touch-action:none;
  user-select:none;-webkit-user-select:none;
}
.lightbox.open{display:flex}
.lb-stage{
  position:relative;width:100%;height:100%;display:flex;align-items:center;justify-content:center;
  overflow:hidden;touch-action:none;cursor:grab;
}
.lb-stage.dragging{cursor:grabbing}
.lb-stage img{
  max-width:100vw;max-height:100vh;width:auto;height:auto;display:block;
  border-radius:4px;transform-origin:50% 50%;will-change:transform;
  touch-action:none;user-select:none;-webkit-user-drag:none;pointer-events:none;
}
.lb-stage img.anim{transition:transform .16s ease-out}
.lb-bar{
  position:fixed;left:50%;bottom:max(12px,env(safe-area-inset-bottom));transform:translateX(-50%);
  z-index:101;display:flex;align-items:center;justify-content:center;gap:5px;flex-wrap:wrap;
  width:max-content;max-width:calc(100vw - 16px);padding:6px 8px;border-radius:14px;
  background:rgba(14,21,32,.92);border:1px solid var(--line);backdrop-filter:blur(10px);
  box-shadow:0 8px 28px rgba(0,0,0,.55);
}
.lb-pct{
  min-width:44px;text-align:center;font-size:11.5px;font-weight:800;color:var(--fg);
  font-variant-numeric:tabular-nums;
}
.lb-hint{
  position:fixed;top:max(10px,env(safe-area-inset-top));left:50%;transform:translateX(-50%);
  z-index:101;padding:4px 10px;border-radius:999px;font-size:11px;font-weight:700;
  color:#cbd5e1;background:rgba(14,21,32,.82);border:1px solid var(--line);
  max-width:calc(100vw - 24px);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
  pointer-events:none;
}
.crop-actions{display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap}
.crop-note{font-size:10.5px;font-weight:700;color:var(--ok)}
.toast{
  position:fixed;left:50%;bottom:16px;transform:translateX(-50%);z-index:90;
  background:#172338;border:1px solid var(--acc);color:#fff;border-radius:999px;
  padding:7px 14px;font-size:12px;font-weight:700;opacity:0;pointer-events:none;transition:opacity .2s;
}
.toast.show{opacity:1}
.sort-sel{
  background:var(--panel);color:var(--fg);border:1px solid var(--line);border-radius:8px;
  padding:7px 10px;font-size:12px;font-weight:700;max-width:100%;
}
.pager{
  display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;
  background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:7px 10px;
  margin-bottom:10px;font-size:12px;font-weight:700;color:var(--mut);
}
.pager.bottom{margin-top:10px;margin-bottom:0}
.pager-btns{display:flex;gap:6px;align-items:center}
.session-hdr{
  display:flex;align-items:center;justify-content:space-between;gap:8px;
  padding:6px 10px;margin-top:4px;background:rgba(56,189,248,.08);
  border-left:3px solid var(--acc);border-radius:6px;font-size:12px;font-weight:800;color:var(--fg);
}
.session-hdr span{color:var(--mut);font-weight:600;font-size:11px}
.filter-bar{display:flex;gap:6px;flex-wrap:wrap;align-items:center;width:100%;min-width:0}
.filter-bar select,.filter-bar input{min-width:0;max-width:100%}
.sort-sel{background:var(--card2)}
.day-card{
  background:var(--card);border:1px solid var(--line);border-radius:14px;padding:10px 12px;
  display:flex;flex-direction:column;gap:10px;min-width:0;
}
.day-card.all-done{border-color:rgba(34,197,94,.45)}
.day-head{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.day-title{font-size:15px;font-weight:800;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.speed-grid{display:grid;grid-template-columns:1fr;gap:10px;min-width:0}
@media (min-width:680px){.speed-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media (min-width:1060px){.speed-grid{grid-template-columns:repeat(3,minmax(0,1fr))}}
.st-tile{
  background:var(--card2);border:1px solid var(--line);border-radius:11px;padding:8px;
  display:flex;flex-direction:column;gap:7px;min-width:0;
}
.st-tile.approved{border-color:rgba(34,197,94,.5);background:rgba(34,197,94,.05)}
.st-img-wrap{position:relative;background:#05080d;border-radius:8px;overflow:hidden;border:1px solid var(--line)}
.st-img-wrap img{width:100%;height:210px;object-fit:contain;display:block;cursor:zoom-in;background:#05080d}
.st-vid-slot video{width:100%;max-height:240px;display:block;border-radius:8px 8px 0 0;background:#000}
.st-vid-bar{display:flex;align-items:center;justify-content:space-between;gap:4px;flex-wrap:wrap;padding:5px 7px;background:var(--bg);border:1px solid var(--line);border-top:0;border-radius:0 0 8px 8px}
.st-ex-row{display:flex;align-items:center;gap:5px;min-width:0;flex:1 1 170px}
.st-ex-sel{
  flex:1 1 120px;min-width:0;max-width:100%;background:var(--bg);border:1px solid var(--line);
  border-radius:7px;padding:3px 6px;font-size:12px;font-weight:800;color:var(--fg);
}
.chip-row{display:flex;flex-wrap:wrap;gap:4px}
.wchip{
  appearance:none;border:1px solid var(--line);background:var(--bg);color:var(--fg);
  border-radius:7px;padding:5px 7px;font-size:11.5px;font-weight:800;cursor:pointer;
  flex:1 1 auto;text-align:center;min-width:38px;-webkit-tap-highlight-color:transparent;
}
.wchip:hover,.wchip.on{border-color:var(--acc);background:rgba(56,189,248,.18);color:#7dd3fc}
.wchip.delta{color:#cbd5e1;background:#111927;font-size:11px;padding:4px 6px}
.wchip.unk{color:#fcd34d;border-color:rgba(245,158,11,.45);background:rgba(245,158,11,.1);font-size:11px;padding:4px 7px}
.wchip.unk.on{background:rgba(245,158,11,.26);border-color:var(--warn);color:#fef08a}
.st-inp-row{display:flex;gap:5px;flex-wrap:wrap;align-items:center}
.st-inp-row input[data-st-fld="weight"]{
  flex:1 1 82px;width:82px;background:var(--bg);border:1px solid var(--line);border-radius:8px;
  padding:6px 7px;font-size:13px;font-weight:800;color:var(--fg);min-width:0;
}
.st-inp-row input[data-st-fld="reps"]{
  flex:0 0 58px;width:58px;background:var(--bg);border:1px solid var(--line);border-radius:8px;
  padding:6px 7px;font-size:13px;font-weight:800;color:var(--fg);min-width:0;
}
</style>
</head>
<body>
<div class="wrap">
  <section class="hero">
    <div class="hero-top">
      <div>
        <div class="eyebrow">Armory Fit · Legacy Video Archive</div>
        <h1>4-Second Lift &amp; Plate Review</h1>
        <div class="sub">Shortcuts: <b>W</b> lock weight · <b>R</b> lock reps · <b>A</b> golden · <b>N</b> next · <b>Space</b> play/pause</div>
      </div>
      <div class="takeout-box">
        <button class="btn sm ok" id="btnPromoteClips" title="Copy Golden clips into S:\ArmoryCam\clips &amp; mirror to Google Drive">⬆ Sync Golden → Clips &amp; Drive</button>
        <span class="pill" id="takeoutPill">Takeout: checking…</span>
        <button class="btn sm acc" id="btnCheckTakeout">Check Drive</button>
        <button class="btn sm ok" id="btnPullTakeout" style="display:none">Pull Takeout ZIPs</button>
      </div>
    </div>
    <div class="kpis">
      <div class="kpi"><div class="lbl">Total Videos</div><div class="val" id="kTotal">0</div></div>
      <div class="kpi"><div class="lbl">Detected Lifts</div><div class="val" id="kLifts">0</div></div>
      <div class="kpi"><div class="lbl">Approved</div><div class="val" id="kApproved" style="color:var(--ok)">0</div></div>
      <div class="kpi"><div class="lbl">Pending</div><div class="val" id="kPending" style="color:var(--warn)">0</div></div>
      <div class="kpi"><div class="lbl">Non-Lifts</div><div class="val" id="kNonLifts">0</div></div>
      <div class="kpi"><div class="lbl">Plate Refs</div><div class="val" id="kRefs" style="color:var(--star)">0</div></div>
    </div>
  </section>

  <div class="toolbar">
    <div class="tabs" id="tabs">
      <button class="tab on" data-tab="speed_days">⚡ Speed-Tag Days</button>
      <button class="tab" data-tab="all_lifts">📚 Clip Vault</button>
      <button class="tab" data-tab="pending">Pending</button>
      <button class="tab" data-tab="sbd_singles">SBD Singles</button>
      <button class="tab" data-tab="needs_weight">Needs Weight</button>
      <button class="tab" data-tab="unknown_weight">Unknown lb</button>
      <button class="tab" data-tab="failed_reps">⚡ Failed Reps</button>
      <button class="tab" data-tab="needs_reps">Needs Reps</button>
      <button class="tab" data-tab="high_reps">7+ Reps</button>
      <button class="tab" data-tab="approved">Golden</button>
      <button class="tab" data-tab="non_lifts">Non-Lifts</button>
      <button class="tab" data-tab="commercial">Commercial</button>
      <button class="tab" data-tab="unprocessed">Unprocessed</button>
    </div>
    <div class="filter-bar">
      <select class="sort-sel" id="exFilter" aria-label="Filter by exercise">
        <option value="">All Exercises</option>
      </select>
      <select class="sort-sel" id="yearFilter" aria-label="Filter by year">
        <option value="">All Years</option>
      </select>
      <select class="sort-sel" id="sortMode" aria-label="Sort order">
        <option value="session_chrono">Session Days (Newest → Set 1..N)</option>
        <option value="oldest_chrono">Session Days (Oldest → Set 1..N)</option>
        <option value="ex_az">Exercise A–Z</option>
        <option value="heavy_first">Heaviest First</option>
        <option value="newest">Newest Timestamp</option>
      </select>
      <input class="search" id="searchBox" type="search" placeholder="Search exercise, weight, date…">
    </div>
  </div>

  <div class="pager" id="pagerTop" style="display:none"></div>
  <div class="list" id="clipList"><div class="empty">Loading legacy clips…</div></div>
  <div class="pager bottom" id="pagerBot" style="display:none"></div>
</div>

<div class="lightbox" id="lightbox" role="dialog" aria-modal="true" aria-label="Full-resolution frame zoom and crop">
  <div class="lb-hint" id="lbHint">Pinch or wheel to zoom · drag to pan · double-tap 3×</div>
  <div class="lb-stage" id="lbStage"><img id="lbImg" src="" alt="Full-resolution lift frame"></div>
  <div class="lb-bar" id="lbBar">
    <button class="btn sm" id="lbZoomOut" type="button" aria-label="Zoom out">−</button>
    <span class="lb-pct" id="lbPct">100%</span>
    <button class="btn sm" id="lbZoomIn" type="button" aria-label="Zoom in">+</button>
    <button class="btn sm" id="lbReset" type="button">Reset</button>
    <button class="btn sm acc" id="lbSaveCrop" type="button">✂ Save Zoom as Crop</button>
    <button class="btn sm" id="lbClose" type="button">✕ Close</button>
  </div>
</div>
<div class="toast" id="toast"></div>

<script>
const PAGE_SIZE = 25;
const DAY_PAGE_SIZE = 8;
let STATE = { clips: [], exercises: [], refsCount: 0, summary: {} };
let ACTIVE_TAB = 'speed_days';
let ACTIVE_ID = null;
let SORT_MODE = 'session_chrono';
let EX_FILTER = '';
let YEAR_FILTER = '';
let SPEED_ONLY_UNWEIGHED = true;
let PAGE = 1;
const SPEED_STEPS = [0.5, 1, 1.5, 2, 2.5, 3];
let PLAY_SPEED = (() => {
  try {
    const v = Number(localStorage.getItem('armory.legacy.speed') || '2');
    return SPEED_STEPS.includes(v) ? v : 2;
  } catch (_) { return 2; }
})();
function setGlobalPlaySpeed(spd){
  const v = Number(spd);
  if (!SPEED_STEPS.includes(v)) return;
  PLAY_SPEED = v;
  try { localStorage.setItem('armory.legacy.speed', String(v)); } catch (_) {}
  document.querySelectorAll('video').forEach(el => { try { el.playbackRate = PLAY_SPEED; } catch (_) {} });
  document.querySelectorAll('[data-spd]').forEach(b => b.classList.toggle('on', Number(b.dataset.spd) === PLAY_SPEED));
}
function renderSpeedButtonsHtml(includeHalf=true){
  const arr = includeHalf ? SPEED_STEPS : [1, 1.5, 2, 2.5, 3];
  return arr.map(s => `<button class="spd${PLAY_SPEED === s ? ' on' : ''}" type="button" data-spd="${s}">${s}×</button>`).join('');
}

const $ = (s, r=document) => r.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function toast(msg, ms=2200){
  const el = $('#toast'); el.textContent = msg; el.classList.add('show');
  clearTimeout(window._tt); window._tt = setTimeout(() => el.classList.remove('show'), ms);
}
function fmtSec(v){ return (v == null || isNaN(v)) ? '–' : Number(v).toFixed(1) + 's'; }

function effExId(c){ return c.final_ex_id || c.ex_id || 'other'; }
function effWeight(c){ return c.weight_unknown ? '' : (c.final_weight_lb !== undefined && c.final_weight_lb !== null ? c.final_weight_lb : (c.estimated_total_lb ?? '')); }
function effReps(c){ return c.final_reps !== undefined && c.final_reps !== null ? c.final_reps : (c.estimated_reps ?? ''); }
function effStart(c){ return c.final_start_sec != null ? Number(c.final_start_sec) : (c.start_sec != null ? Number(c.start_sec) : 0); }
function effEnd(c){ return c.final_end_sec != null ? Number(c.final_end_sec) : (c.end_sec != null ? Number(c.end_sec) : Number(c.duration_sec || 0)); }
function isWeightLocked(c){ return c.weight_locked === true || c.weight_unknown === true || (c.weight_locked !== false && c.review_status === 'approved'); }
function isRepsLocked(c){ return c.reps_locked === true || (c.reps_locked !== false && c.review_status === 'approved'); }
function fmtRepsDisplay(repsVal, hadFail){
  const rStr = repsVal !== '' && repsVal != null ? String(repsVal) : '?';
  if (!hadFail) return rStr;
  const nextRep = (repsVal !== '' && repsVal != null && !isNaN(Number(repsVal))) ? (Number(repsVal) + 1) : '?';
  return `${rStr} + Fail (#${nextRep})`;
}
function isSbdSingle(c){
  const ex = String(effExId(c) || '').toLowerCase();
  const isSbd = ex.includes('squat') || ex.includes('bench') || ex.includes('deadlift') || ex.includes('rack-pull');
  const rVal = effReps(c);
  return isSbd && rVal !== '' && rVal != null && Number(rVal) === 1;
}

function exName(id){
  const hit = STATE.exercises.find(e => e.id === id);
  return hit ? hit.name : (id || 'Other');
}

function buildExOptionsHtml(selected){
  const groups = {};
  for (const e of STATE.exercises){
    const g = e.group || 'Other';
    (groups[g] = groups[g] || []).push(e);
  }
  let html = `<option value="other"${selected==='other'?' selected':''}>Other / Unmapped</option>`;
  for (const [g, arr] of Object.entries(groups)){
    html += `<optgroup label="${esc(g)}">`;
    for (const e of arr){
      html += `<option value="${esc(e.id)}"${selected===e.id?' selected':''}>${esc(e.name)}</option>`;
    }
    html += `</optgroup>`;
  }
  return html;
}

function populateDynamicFilters(){
  const lifts = STATE.clips.filter(c => c.is_lift === true && c.review_status !== 'non_lift');
  const exCounts = {};
  const yrCounts = {};
  for (const c of lifts){
    const ex = effExId(c);
    exCounts[ex] = (exCounts[ex] || 0) + 1;
    const yr = String(c.date || '').slice(0, 4);
    if (/^\d{4}$/.test(yr)) yrCounts[yr] = (yrCounts[yr] || 0) + 1;
  }
  const exSel = $('#exFilter');
  if (exSel){
    const sortedEx = Object.entries(exCounts).sort((a, b) => b[1] - a[1] || exName(a[0]).localeCompare(exName(b[0])));
    let h = `<option value="">All Exercises (${lifts.length})</option>`;
    for (const [id, cnt] of sortedEx){
      h += `<option value="${esc(id)}"${EX_FILTER === id ? ' selected' : ''}>${esc(exName(id))} (${cnt})</option>`;
    }
    exSel.innerHTML = h;
  }
  const yrSel = $('#yearFilter');
  if (yrSel){
    const sortedYr = Object.entries(yrCounts).sort((a, b) => b[0].localeCompare(a[0]));
    let h = `<option value="">All Years</option>`;
    for (const [yr, cnt] of sortedYr){
      h += `<option value="${esc(yr)}"${YEAR_FILTER === yr ? ' selected' : ''}>${esc(yr)} (${cnt})</option>`;
    }
    yrSel.innerHTML = h;
  }
}

function filterClips(){
  const q = ($('#searchBox').value || '').trim().toLowerCase();
  return STATE.clips.filter(c => {
    const isUnprocessed = c.stage2_status !== 'done' && c.review_status === 'pending';
    const isLift = c.is_lift === true && c.review_status !== 'non_lift';
    const isNonLift = c.is_lift === false || c.review_status === 'non_lift';
    const isApproved = c.review_status === 'approved';
    const isCommercial = c.venue === 'commercial';
    const wLocked = isWeightLocked(c);
    const rLocked = isRepsLocked(c);
    const rVal = effReps(c);
    const rNum = rVal === '' || rVal == null ? 0 : Number(rVal);
    if (ACTIVE_TAB === 'speed_days' && !isLift) return false;
    if (ACTIVE_TAB === 'pending' && !(isLift && !isApproved)) return false;
    if (ACTIVE_TAB === 'sbd_singles' && !(isLift && !isApproved && isSbdSingle(c))) return false;
    if (ACTIVE_TAB === 'needs_weight' && !(isLift && !wLocked)) return false;
    if (ACTIVE_TAB === 'unknown_weight' && !(isLift && c.weight_unknown === true)) return false;
    if (ACTIVE_TAB === 'failed_reps' && !(isLift && c.had_failed_rep === true)) return false;
    if (ACTIVE_TAB === 'needs_reps' && !(isLift && !rLocked)) return false;
    if (ACTIVE_TAB === 'high_reps' && !(isLift && !rLocked && rNum >= 7)) return false;
    if (ACTIVE_TAB === 'unprocessed' && !isUnprocessed) return false;
    if (ACTIVE_TAB === 'approved' && !isApproved) return false;
    if (ACTIVE_TAB === 'all_lifts' && !isLift) return false;
    if (ACTIVE_TAB === 'non_lifts' && !isNonLift) return false;
    if (ACTIVE_TAB === 'commercial' && !(isLift && isCommercial)) return false;
    if (EX_FILTER && effExId(c) !== EX_FILTER) return false;
    if (YEAR_FILTER && String(c.date || '').slice(0, 4) !== YEAR_FILTER) return false;
    if (q){
      const failTok = c.had_failed_rep ? 'fail failed miss' : '';
      const unkTok = c.weight_unknown ? 'unknown' : '';
      const hay = `${c.original_name} ${c.date} ${effExId(c)} ${exName(effExId(c))} ${c.ex_name_guess || ''} ${c.venue || ''} ${effWeight(c)}lb ${failTok} ${unkTok}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  }).sort((a,b) => {
    if (SORT_MODE === 'session_chrono'){
      const da = String(a.date || '');
      const db = String(b.date || '');
      if (da !== db) return db.localeCompare(da);
      return (a.captured_ms || 0) - (b.captured_ms || 0);
    }
    if (SORT_MODE === 'oldest_chrono'){
      const da = String(a.date || '');
      const db = String(b.date || '');
      if (da !== db) return da.localeCompare(db);
      return (a.captured_ms || 0) - (b.captured_ms || 0);
    }
    if (SORT_MODE === 'ex_az'){
      const ea = exName(effExId(a));
      const eb = exName(effExId(b));
      if (ea !== eb) return ea.localeCompare(eb);
      return (b.captured_ms || 0) - (a.captured_ms || 0);
    }
    if (SORT_MODE === 'heavy_first'){
      const wa = Number(effWeight(a) || -1);
      const wb = Number(effWeight(b) || -1);
      if (wb !== wa) return wb - wa;
      return (b.captured_ms || 0) - (a.captured_ms || 0);
    }
    return (b.captured_ms || 0) - (a.captured_ms || 0);
  });
}

function updateKpis(){
  const clips = STATE.clips;
  const lifts = clips.filter(c => c.is_lift === true && c.review_status !== 'non_lift');
  const approved = lifts.filter(c => c.review_status === 'approved');
  const pending = lifts.filter(c => c.review_status !== 'approved');
  const sbdSingles = lifts.filter(c => c.review_status !== 'approved' && isSbdSingle(c));
  const needsW = lifts.filter(c => !isWeightLocked(c));
  const unkW = lifts.filter(c => c.weight_unknown === true);
  const failR = lifts.filter(c => c.had_failed_rep === true);
  const needsR = lifts.filter(c => !isRepsLocked(c));
  const highR = lifts.filter(c => !isRepsLocked(c) && Number(effReps(c) || 0) >= 7);
  const nonLifts = clips.filter(c => c.is_lift === false || c.review_status === 'non_lift');
  const unprocessed = clips.filter(c => c.stage2_status !== 'done' && c.review_status === 'pending');
  $('#kTotal').textContent = clips.length;
  $('#kLifts').textContent = lifts.length;
  $('#kApproved').textContent = approved.length;
  $('#kPending').textContent = pending.length;
  $('#kNonLifts').textContent = nonLifts.length;
  $('#kRefs').textContent = STATE.refsCount;
  const setTabLbl = (t, txt) => { const b = $(`.tab[data-tab="${t}"]`); if (b) b.textContent = txt; };
  const unweighedDays = new Set(needsW.map(c => c.date || 'unknown')).size;
  setTabLbl('speed_days', `⚡ Speed-Tag (${unweighedDays}d)`);
  setTabLbl('all_lifts', `📚 Clip Vault (${lifts.length})`);
  setTabLbl('pending', `Pending (${pending.length})`);
  setTabLbl('sbd_singles', `SBD Singles (${sbdSingles.length})`);
  setTabLbl('needs_weight', `Needs Weight (${needsW.length})`);
  setTabLbl('unknown_weight', `Unknown lb (${unkW.length})`);
  setTabLbl('failed_reps', `⚡ Failed (${failR.length})`);
  setTabLbl('needs_reps', `Needs Reps (${needsR.length})`);
  setTabLbl('high_reps', `7+ Reps (${highR.length})`);
  setTabLbl('approved', `Golden (${approved.length})`);
  setTabLbl('unprocessed', unprocessed.length ? `Unprocessed (${unprocessed.length})` : 'Unprocessed');
  const promCnt = approved.filter(c => c.promoted_to_clips).length;
  const pBtn = $('#btnPromoteClips');
  if (pBtn) pBtn.textContent = `⬆ Sync Golden → Clips & Drive (${promCnt}/${approved.length})`;
  document.body.classList.toggle('mode-weight', ACTIVE_TAB === 'needs_weight' || ACTIVE_TAB === 'sbd_singles');
}

function mediaUrlFor(c, preferTrimmed){
  if (preferTrimmed && c.trimmed_rel){
    const bust = c.trimmed_bytes ? `?b=${encodeURIComponent(c.trimmed_bytes)}` : '';
    return `/api/legacy/media/${c.trimmed_rel}${bust}`;
  }
  if (c.raw_rel) return `/api/legacy/media/${c.raw_rel}`;
  return '';
}

function renderCard(c){
  const id = c.clip_id;
  const isLift = !!c.is_lift && c.review_status !== 'non_lift';
  const approved = c.review_status === 'approved';
  const s = effStart(c);
  const e = effEnd(c);
  const useTrimmed = !!c.trimmed_rel;
  const vUrl = mediaUrlFor(c, false);
  const posterUrl = c.thumb_rel ? `/api/legacy/media/${c.thumb_rel}` : '';
  const frameUrl = c.frame_rel ? `/api/legacy/media/${c.frame_rel}` : posterUrl;
  const sleeveCropUrl = c.sleeve_crop_rel ? `/api/legacy/media/${c.sleeve_crop_rel}` : '';
  const cropTs = c.manual_crop_ts ? `?t=${encodeURIComponent(c.manual_crop_ts)}` : '';
  const manualCropUrl = c.manual_crop_rel ? `/api/legacy/media/${c.manual_crop_rel}${cropTs}` : '';
  const displayImgUrl = manualCropUrl || sleeveCropUrl || frameUrl;
  const hasManualCrop = !!manualCropUrl;
  const hasSleeveCrop = !!sleeveCropUrl && !hasManualCrop;
  const isUnprocessed = c.stage2_status !== 'done' && c.review_status === 'pending';
  const wLocked = isWeightLocked(c);
  const rLocked = isRepsLocked(c);
  const wUnk = c.weight_unknown === true;
  const hadFail = c.had_failed_rep === true;
  const wDisp = wUnk ? 'Unknown' : (effWeight(c) || '?');
  const wLockPill = !isLift ? '' : (wUnk ? '<span class="pill warn">⚖ Unknown lb</span>' : `<span class="pill ${wLocked ? 'ok' : 'warn'}">${wLocked ? '⚖ Weight ✓' : '⚖ Weight ?'}</span>`);
  const rLockPill = !isLift ? '' : `<span class="pill ${rLocked ? 'ok' : 'warn'}">${rLocked ? '🔢 Reps ✓' : '🔢 Reps ?'}</span>`;
  const failPill = (isLift && hadFail) ? `<span class="pill warn">⚡ ${esc(fmtRepsDisplay(effReps(c), true))}</span>` : '';
  const solverPill = !isLift ? '' : (c.venue === 'commercial' ? '<span class="pill warn">Commercial</span>' : (c.solver_valid ? '<span class="pill ok">Home Plate OK</span>' : '<span class="pill bad">Check Plates</span>'));
  const visPill = !isLift ? '' : `<span class="pill ${c.plate_visibility==='clear'?'ok':c.plate_visibility==='partial'?'warn':'bad'}">${esc(c.plate_visibility || 'no plate read')}</span>`;
  const refPill = c.is_plate_ref ? '<span class="pill star">★ Plate Ref</span>' : '';
  const ownerPill = c.is_owner === false ? '<span class="pill bad">Not Owner</span>' : '';
  const stPill = approved ? '<span class="pill ok">✓ Golden</span>' : (isLift ? `<span class="pill acc">${esc(c.verdict || 'PENDING')}</span>` : (isUnprocessed ? '<span class="pill warn">Unprocessed</span>' : '<span class="pill">Non-Lift</span>'));
  const trimPill = useTrimmed ? `<span class="pill ok">Trimmed ${fmtSec(c.trimmed_duration_sec)}</span>` : '';
  const activeCls = id === ACTIVE_ID ? ' active-card' : '';

  return `<article class="card${approved ? ' approved' : ''}${activeCls}" data-id="${esc(id)}" data-fail="${hadFail ? '1' : '0'}" data-unk="${wUnk ? '1' : '0'}">
    <div class="card-head">
      <div>
        <div class="title">${esc(isLift ? exName(effExId(c)) : (isUnprocessed ? 'Unprocessed Video' : (c.ex_name_guess || 'Non-Lift Video')))} ${isLift ? `· ${esc(wDisp)}${wUnk ? '' : ' lb'} × ${esc(fmtRepsDisplay(effReps(c), hadFail))}` : ''}</div>
        <div class="meta">${esc(c.date)} · ${esc(c.original_name)} · ${fmtSec(c.duration_sec)} · Trim ${fmtSec(s)}–${fmtSec(e)}</div>
      </div>
      <div class="badges">${stPill}${wLockPill}${rLockPill}${failPill}${ownerPill}${solverPill}${visPill}${refPill}${trimPill}</div>
    </div>
    <div class="body-grid">
      <div class="vid-box">
        <video controls playsinline preload="none" data-role="vid" data-src-raw="${esc(vUrl)}" data-src-trim="${esc(c.trimmed_rel ? '/api/legacy/media/' + c.trimmed_rel : '')}" data-s="${s}" data-e="${e}" ${posterUrl ? `poster="${esc(posterUrl)}"` : ''} src="${esc(vUrl)}"></video>
        <div class="vid-ctrls">
          <div class="spd-grp">
            ${renderSpeedButtonsHtml(true)}
          </div>
          <div style="display:flex;gap:4px;flex-wrap:wrap">
            <button class="btn xs" data-act="set-start">Start</button>
            <button class="btn xs" data-act="set-end">End</button>
            <button class="btn xs acc" data-act="render-trim">Trim</button>
            ${c.trimmed_rel ? '<button class="btn xs" data-act="toggle-src">Raw/Trim</button>' : ''}
          </div>
        </div>
      </div>

      <div class="crop-box">
        ${displayImgUrl ? `<img src="${esc(displayImgUrl)}" alt="${hasManualCrop ? 'Manual plate crop' : (hasSleeveCrop ? 'Auto sleeve zoom' : 'Full-resolution frame')} for ${esc(c.original_name)}" loading="lazy" data-zoom="${esc(frameUrl || displayImgUrl)}" data-clip-id="${esc(id)}">` : '<div class="meta">No frame extracted yet.</div>'}
        ${frameUrl ? `<div class="crop-actions">
          <button class="btn xs acc" type="button" data-zoom="${esc(frameUrl)}" data-clip-id="${esc(id)}">${(hasManualCrop || hasSleeveCrop) ? '🔍 Full Frame / Re-Crop' : '🔍 Full Frame / Crop'}</button>
          ${hasManualCrop ? '<span class="crop-note">✓ Manual crop</span>' : (hasSleeveCrop ? '<span class="crop-note">✓ Sleeve zoom</span>' : '<span class="meta">Full-res · tap to zoom</span>')}
        </div>` : ''}
        ${c.plate_math_str ? `<div class="math-line"><b>Plate Math:</b> ${esc(c.plate_math_str)}${c.solver_notes ? `<br><span style="color:var(--warn)">${esc(c.solver_notes)}</span>` : ''}</div>` : ''}
        ${c.plate_reason ? `<div class="reason"><b>Plate AI:</b> ${esc(c.plate_reason)}</div>` : ''}
        ${c.reason ? `<div class="reason"><b>Stage 2:</b> ${esc(c.reason)}</div>` : ''}
      </div>

      <div class="edit-box">
        <div class="fld">
          <label>Exercise</label>
          <select data-fld="ex_id">${buildExOptionsHtml(effExId(c))}</select>
        </div>
        <div class="row2">
          <div class="fld">
            <label>Weight (lb)</label>
            <input type="number" inputmode="decimal" step="0.5" min="0" data-fld="weight_lb" value="${(!wUnk && c.final_weight_lb != null) ? esc(c.final_weight_lb) : ''}" placeholder="${wUnk ? 'Unknown lb' : (c.estimated_total_lb != null ? 'est ' + esc(c.estimated_total_lb) : 'lb')}">
            ${isLift ? `<div style="display:flex;gap:4px;margin-top:3px">
              <button class="btn xs ${wLocked && !wUnk ? 'ok' : 'acc'}" style="flex:1" type="button" data-act="toggle-weight-lock">${wLocked && !wUnk ? '✓ Locked' : '🔒 Lock [W]'}</button>
              <button class="btn xs ${wUnk ? 'warn' : ''}" type="button" data-act="mark-unknown-weight" title="Unreadable weight — clears to-do without guessing">${wUnk ? '✓ Unknown' : '? Unknown'}</button>
            </div>` : ''}
          </div>
          <div class="fld">
            <label>Completed Reps</label>
            <input type="number" inputmode="numeric" step="1" min="0" data-fld="reps" value="${c.final_reps != null ? esc(c.final_reps) : ''}" placeholder="${c.estimated_reps != null ? 'est ' + esc(c.estimated_reps) : 'reps'}">
            ${isLift ? `<div style="display:flex;gap:4px;margin-top:3px">
              <button class="btn xs ${rLocked ? 'ok' : 'acc'}" style="flex:1" type="button" data-act="toggle-reps-lock">${rLocked ? '✓ Locked' : '🔒 Lock [R]'}</button>
              <button class="btn xs ${hadFail ? 'warn' : ''}" type="button" data-act="toggle-card-fail" title="Failed next rep onto safeties / spotter">${hadFail ? '⚡ +Fail ✓' : '+Fail'}</button>
            </div>` : ''}
          </div>
        </div>
        <div class="row2">
          <div class="fld">
            <label>Trim Start (s)</label>
            <input type="number" step="0.1" min="0" data-fld="start_sec" value="${s.toFixed(2)}">
          </div>
          <div class="fld">
            <label>Trim End (s)</label>
            <input type="number" step="0.1" min="0" data-fld="end_sec" value="${e.toFixed(2)}">
          </div>
        </div>
        <div class="fld">
          <label>Venue</label>
          <select data-fld="venue">
            <option value="home"${c.venue==='home'?' selected':''}>Home Gym</option>
            <option value="commercial"${c.venue==='commercial'?' selected':''}>Commercial Gym</option>
            <option value="unknown"${(!c.venue||c.venue==='unknown')?' selected':''}>Unknown</option>
          </select>
        </div>
        <div class="actions">
          ${isLift ? `
            <button class="btn sm ok" data-act="approve">✓ Golden</button>
            <button class="btn sm star" data-act="approve-ref">★ Approve + Ref</button>
            <button class="btn sm acc" data-act="reread">↻ Re-Read</button>
            <button class="btn sm bad" data-act="not-me" title="Not Dave (buddy/other lifter)">👤 Not Me</button>
            <button class="btn sm bad" data-act="not-lift">✗ Not Lift</button>
          ` : `
            <button class="btn sm ok" data-act="restore">↩ Restore as Lift</button>
          `}
        </div>
      </div>
    </div>
  </article>`;
}

function renderPager(el, page, totalPages, total, unit='clips', pageSize=PAGE_SIZE){
  if (!el) return;
  if (total <= pageSize){
    el.style.display = 'none';
    el.innerHTML = '';
    return;
  }
  const start = (page - 1) * pageSize + 1;
  const end = Math.min(total, page * pageSize);
  el.style.display = 'flex';
  el.innerHTML = `<span>Showing ${start}–${end} of ${total} ${esc(unit)}</span>
    <div class="pager-btns">
      <button class="btn xs" data-page="${page - 1}"${page <= 1 ? ' disabled' : ''}>← Prev</button>
      <span>Page ${page} / ${totalPages}</span>
      <button class="btn xs" data-page="${page + 1}"${page >= totalPages ? ' disabled' : ''}>Next →</button>
    </div>`;
}

function quickChipsForEquip(equip){
  const eq = String(equip || 'bb').toLowerCase();
  if (eq === 'smith') return [100, 140, 190, 230, 280, 320];
  if (eq === 'bw') return [0, 25, 45, 70, 90];
  if (eq === 'db') return [25, 40, 50, 65, 75, 90, 100];
  if (eq === 'cable' || eq === 'machine') return [40, 60, 80, 100, 120, 150, 180, 200];
  return [135, 185, 225, 275, 315, 365, 405, 455, 495];
}

function renderSpeedTile(c, setIdx, prevWeight){
  const id = c.clip_id;
  const wLocked = isWeightLocked(c);
  const rLocked = isRepsLocked(c);
  const wUnk = c.weight_unknown === true;
  const hadFail = c.had_failed_rep === true;
  const approved = c.review_status === 'approved';
  const curW = (!wUnk && c.final_weight_lb != null) ? c.final_weight_lb : '';
  const curR = effReps(c);
  const posterUrl = c.thumb_rel ? `/api/legacy/media/${c.thumb_rel}` : '';
  const frameUrl = c.frame_rel ? `/api/legacy/media/${c.frame_rel}` : posterUrl;
  const sleeveUrl = c.sleeve_crop_rel ? `/api/legacy/media/${c.sleeve_crop_rel}` : '';
  const cropTs = c.manual_crop_ts ? `?t=${encodeURIComponent(c.manual_crop_ts)}` : '';
  const manualUrl = c.manual_crop_rel ? `/api/legacy/media/${c.manual_crop_rel}${cropTs}` : '';
  const imgUrl = manualUrl || sleeveUrl || frameUrl;
  const playUrl = mediaUrlFor(c, true) || mediaUrlFor(c, false);
  const chips = quickChipsForEquip(c.equip);
  const repWarn = c.needs_rep_verify ? `<span class="pill warn" title="S2:${c.estimated_reps ?? '?'} / CV:${c.cv_reps ?? '?'} / TB:${c.tiebreak_reps ?? '?'}">⚠ Check Reps</span>` : '';
  const syncPill = c.promoted_to_clips ? `<span class="pill ok">☁ Synced</span>` : '';
  const wBadge = wUnk ? '<span class="pill warn">⚖ Unknown</span>' : (approved ? '<span class="pill ok">✓ Golden</span>' : (wLocked ? '<span class="pill ok">⚖ ✓</span>' : '<span class="pill warn">⚖ Needs lb</span>'));

  return `<div class="st-tile${approved ? ' approved' : ''}" data-speed-id="${esc(id)}" data-prev-w="${prevWeight != null ? esc(prevWeight) : ''}" data-fail="${hadFail ? '1' : '0'}" data-unk="${wUnk ? '1' : '0'}">
    <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap">
      <div class="st-ex-row">
        <span style="font-size:12px;font-weight:800;white-space:nowrap">Set ${setIdx}</span>
        <select class="st-ex-sel" data-st-fld="ex_id" aria-label="Exercise">${buildExOptionsHtml(effExId(c))}</select>
      </div>
      <div style="display:flex;gap:4px;flex-wrap:wrap">
        ${wBadge}
        <span class="pill ${hadFail ? 'warn' : (rLocked ? 'ok' : 'warn')}" data-st-rep-pill>${esc(fmtRepsDisplay(curR, hadFail))}${(!hadFail && rLocked) ? ' reps ✓' : (!hadFail ? ' reps' : '')}</span>
        ${repWarn}${syncPill}
      </div>
    </div>
    <div class="st-img-wrap">
      ${imgUrl ? `<img src="${esc(imgUrl)}" alt="Plate zoom for ${esc(c.original_name)}" loading="lazy" data-zoom="${esc(frameUrl || imgUrl)}" data-clip-id="${esc(id)}">` : '<div class="meta" style="padding:20px">No frame</div>'}
    </div>
    <div class="st-vid-slot"></div>
    <div style="display:flex;gap:5px;justify-content:space-between;align-items:center;flex-wrap:wrap">
      <span class="meta">${esc(c.equip || 'bb').toUpperCase()} · ${fmtSec(c.trimmed_duration_sec || c.duration_sec)}</span>
      <div style="display:flex;gap:4px;flex-wrap:wrap">
        ${playUrl ? `<button class="btn xs" type="button" data-st-act="play" data-src="${esc(playUrl)}">▶ Clip</button>` : ''}
        ${frameUrl ? `<button class="btn xs" type="button" data-zoom="${esc(frameUrl)}" data-clip-id="${esc(id)}">🔍 Full</button>` : ''}
        <button class="btn xs bad" type="button" data-st-act="not-me" title="Not Dave (buddy/other lifter)">👤 Not Me</button>
        <button class="btn xs bad" type="button" data-st-act="not-lift" title="Mark Non-Lift">✗</button>
      </div>
    </div>
    <div class="chip-row">
      ${chips.map(v => `<button class="wchip${Number(curW) === v && curW !== '' ? ' on' : ''}" type="button" data-wset="${v}">${v}</button>`).join('')}
    </div>
    <div class="chip-row">
      ${prevWeight != null ? `<button class="wchip delta" type="button" data-wset="${esc(prevWeight)}">= Prev (${esc(prevWeight)})</button>` : ''}
      <button class="wchip delta" type="button" data-wadd="-10">−10</button>
      <button class="wchip delta" type="button" data-wadd="-5">−5</button>
      <button class="wchip delta" type="button" data-wadd="5">+5</button>
      <button class="wchip delta" type="button" data-wadd="10">+10</button>
      <button class="wchip delta" type="button" data-wadd="20">+20</button>
      <button class="wchip unk${wUnk ? ' on' : ''}" type="button" data-st-act="unknown" title="Can't read weight for sure — marks done without guessing">? Unknown</button>
    </div>
    <div class="st-inp-row">
      <input type="number" inputmode="decimal" step="0.5" min="0" data-st-fld="weight" value="${esc(curW)}" placeholder="${wUnk ? 'Unknown lb' : 'Weight lb'}">
      <input type="number" inputmode="numeric" step="1" min="0" data-st-fld="reps" value="${esc(curR)}" placeholder="Reps" aria-label="Completed Reps">
      <button class="btn sm ${hadFail ? 'warn' : ''}" type="button" data-st-act="toggle-fail" title="Completed these reps + failed the next rep">${hadFail ? '⚡ +Fail' : '+Fail'}</button>
      <button class="btn sm ${approved ? 'ok' : 'acc'}" type="button" data-st-act="save">${approved ? '✓ Saved' : '✓ Lock'}</button>
    </div>
  </div>`;
}

function renderSpeedDays(list, root, pTop, pBot){
  const byDay = new Map();
  for (const c of list){
    const d = c.date || 'unknown';
    if (!byDay.has(d)) byDay.set(d, []);
    byDay.get(d).push(c);
  }
  let days = [...byDay.entries()];
  // Within each day always sort Set 1 -> N chronologically
  for (const [, arr] of days){
    arr.sort((a, b) => (a.captured_ms || 0) - (b.captured_ms || 0));
  }
  const totalDaysAll = days.length;
  if (SPEED_ONLY_UNWEIGHED){
    days = days.filter(([, arr]) => arr.some(c => !isWeightLocked(c) || !isRepsLocked(c)));
  }
  const toggleBar = `<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:4px">
    <span class="meta"><b>${days.length}</b> workout day${days.length === 1 ? '' : 's'} shown (${totalDaysAll} total matching filters) · Tap base plate chip → optional +5/+10/+20 → <b>✓ Lock</b></span>
    <button class="btn xs ${SPEED_ONLY_UNWEIGHED ? 'acc' : ''}" type="button" id="btnToggleUnweighedDays">${SPEED_ONLY_UNWEIGHED ? 'Showing Unfinished Days Only' : 'Showing All Workout Days'}</button>
  </div>`;

  if (!days.length){
    if (pTop) pTop.style.display = 'none';
    if (pBot) pBot.style.display = 'none';
    root.innerHTML = toggleBar + `<div class="empty">All matching workout days are 100% locked &amp; Golden! Switch to <b>📚 Clip Vault</b> or show all days.</div>`;
    return;
  }
  const totalPages = Math.max(1, Math.ceil(days.length / DAY_PAGE_SIZE));
  if (PAGE > totalPages) PAGE = totalPages;
  if (PAGE < 1) PAGE = 1;
  const sliceDays = days.slice((PAGE - 1) * DAY_PAGE_SIZE, PAGE * DAY_PAGE_SIZE);
  renderPager(pTop, PAGE, totalPages, days.length, 'workout days', DAY_PAGE_SIZE);
  renderPager(pBot, PAGE, totalPages, days.length, 'workout days', DAY_PAGE_SIZE);

  const htmlDays = sliceDays.map(([day, arr]) => {
    const doneCnt = arr.filter(c => c.review_status === 'approved').length;
    const allDone = doneCnt === arr.length;
    let runPrevW = null;
    const tiles = arr.map((c, idx) => {
      const tile = renderSpeedTile(c, idx + 1, runPrevW);
      if (c.final_weight_lb != null) runPrevW = c.final_weight_lb;
      return tile;
    }).join('');
    return `<section class="day-card${allDone ? ' all-done' : ''}" data-day="${esc(day)}">
      <div class="day-head">
        <div class="day-title">${esc(day)} <span class="pill ${allDone ? 'ok' : 'acc'}">${doneCnt}/${arr.length} Golden</span></div>
      </div>
      <div class="speed-grid">${tiles}</div>
    </section>`;
  }).join('');
  root.innerHTML = toggleBar + htmlDays;
}

function render(){
  const keepScrollY = window.scrollY;
  updateKpis();
  populateDynamicFilters();
  const list = filterClips();
  const root = $('#clipList');
  const pTop = $('#pagerTop');
  const pBot = $('#pagerBot');
  if (ACTIVE_TAB === 'speed_days'){
    renderSpeedDays(list, root, pTop, pBot);
    window.scrollTo(0, keepScrollY);
    return;
  }
  if (!list.length){
    if (pTop) pTop.style.display = 'none';
    if (pBot) pBot.style.display = 'none';
    root.innerHTML = `<div class="empty">No clips match this view.</div>`;
    return;
  }
  const totalPages = Math.max(1, Math.ceil(list.length / PAGE_SIZE));
  if (PAGE > totalPages) PAGE = totalPages;
  if (PAGE < 1) PAGE = 1;
  const slice = list.slice((PAGE - 1) * PAGE_SIZE, PAGE * PAGE_SIZE);
  if (!ACTIVE_ID || !slice.some(c => c.clip_id === ACTIVE_ID)) ACTIVE_ID = slice[0].clip_id;
  renderPager(pTop, PAGE, totalPages, list.length, 'clips', PAGE_SIZE);
  renderPager(pBot, PAGE, totalPages, list.length, 'clips', PAGE_SIZE);

  if (SORT_MODE === 'session_chrono' || SORT_MODE === 'oldest_chrono'){
    const dayCounts = {};
    for (const c of list){ const d = c.date || 'unknown'; dayCounts[d] = (dayCounts[d] || 0) + 1; }
    let lastDay = null;
    const chunks = [];
    for (const c of slice){
      const d = c.date || 'unknown';
      if (d !== lastDay){
        chunks.push(`<div class="session-hdr">${esc(d)}<span>${dayCounts[d]} clip${dayCounts[d] === 1 ? '' : 's'}</span></div>`);
        lastDay = d;
      }
      chunks.push(renderCard(c));
    }
    root.innerHTML = chunks.join('');
  } else {
    root.innerHTML = slice.map(renderCard).join('');
  }
}

async function loadManifest(){
  const res = await fetch('/api/legacy/manifest', { cache: 'no-store' });
  const data = await res.json();
  if (!data.ok) throw new Error(data.error || 'Failed to load manifest');
  STATE = {
    clips: data.clips || [],
    exercises: data.exercises || [],
    refsCount: data.plate_refs_count || 0,
    summary: data.summary || {},
  };
  render();
}

function readCardPayload(card){
  const clip = STATE.clips.find(c => c.clip_id === card.dataset.id);
  const wVal = $('[data-fld="weight_lb"]', card).value;
  const rVal = $('[data-fld="reps"]', card).value;
  const sVal = $('[data-fld="start_sec"]', card).value;
  const eVal = $('[data-fld="end_sec"]', card).value;
  const repsFallback = (clip && clip.estimated_reps != null) ? Number(clip.estimated_reps) : null;
  const isUnk = card.dataset.unk === '1' && wVal === '';
  return {
    final_ex_id: $('[data-fld="ex_id"]', card).value,
    final_weight_lb: wVal === '' ? null : Number(wVal),
    weight_unknown: isUnk,
    final_reps: rVal === '' ? repsFallback : Number(rVal),
    had_failed_rep: card.dataset.fail === '1',
    final_start_sec: sVal === '' ? null : Number(sVal),
    final_end_sec: eVal === '' ? null : Number(eVal),
    venue: $('[data-fld="venue"]', card).value,
  };
}

async function submitPartialReview(card, payload, msgFn){
  const id = card.dataset.id;
  const res = await fetch(`/api/legacy/review/${encodeURIComponent(id)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!data.ok){ toast('Save failed: ' + (data.error || 'error')); return; }
  const idx = STATE.clips.findIndex(c => c.clip_id === id);
  if (idx >= 0) STATE.clips[idx] = data.clip;
  if (typeof data.plate_refs_count === 'number') STATE.refsCount = data.plate_refs_count;
  toast(msgFn ? msgFn(data) : 'Updated');
  render();
}

async function submitReview(card, extra){
  const id = card.dataset.id;
  const payload = Object.assign(readCardPayload(card), extra);
  const res = await fetch(`/api/legacy/review/${encodeURIComponent(id)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!data.ok){ toast('Save failed: ' + (data.error || 'error')); return; }
  const idx = STATE.clips.findIndex(c => c.clip_id === id);
  if (idx >= 0) STATE.clips[idx] = data.clip;
  if (typeof data.plate_refs_count === 'number') STATE.refsCount = data.plate_refs_count;
  if (extra.review_status === 'approved'){
    if (extra.is_plate_ref){
      toast(data.ref_saved ? 'Golden + saved Plate Ref' : 'Golden (no plate crop available)');
    } else {
      toast('Golden ✓');
    }
  } else {
    toast('Updated');
  }
  render();
}

async function checkTakeout(){
  try{
    const res = await fetch('/api/legacy/takeout-status', { cache: 'no-store' });
    const data = await res.json();
    const pill = $('#takeoutPill');
    const pullBtn = $('#btnPullTakeout');
    if (data.running){
      pill.className = 'pill acc';
      pill.textContent = 'Takeout pulling… ' + (data.message || '');
      pullBtn.style.display = 'none';
      setTimeout(checkTakeout, 4000);
    } else if (data.zips && data.zips.length){
      const gb = (data.zips.reduce((a,z) => a + Number(z.size||0), 0) / 1e9).toFixed(1);
      pill.className = 'pill ok';
      pill.textContent = `Takeout ready: ${data.zips.length} ZIP (${gb} GB)`;
      pullBtn.style.display = 'inline-flex';
    } else if (data.error){
      pill.className = 'pill bad';
      pill.textContent = 'Takeout err: ' + data.error.slice(0,40);
      pullBtn.style.display = 'none';
    } else {
      pill.className = 'pill warn';
      pill.textContent = 'Takeout: still preparing';
      pullBtn.style.display = 'none';
    }
  }catch(e){
    $('#takeoutPill').textContent = 'Takeout: offline';
  }
}

$('#btnCheckTakeout').addEventListener('click', checkTakeout);
$('#btnPullTakeout').addEventListener('click', async () => {
  $('#btnPullTakeout').disabled = true;
  await fetch('/api/legacy/takeout-pull', { method: 'POST' });
  toast('Started Drive Range video-only pull');
  setTimeout(checkTakeout, 1500);
});

$('#tabs').addEventListener('click', (ev) => {
  const btn = ev.target.closest('.tab');
  if (!btn) return;
  document.querySelectorAll('.tab').forEach(b => b.classList.remove('on'));
  btn.classList.add('on');
  ACTIVE_TAB = btn.dataset.tab;
  ACTIVE_ID = null;
  PAGE = 1;
  render();
});

$('#searchBox').addEventListener('input', () => { PAGE = 1; render(); });
$('#sortMode').addEventListener('change', (ev) => { SORT_MODE = ev.target.value; PAGE = 1; render(); });
$('#exFilter').addEventListener('change', (ev) => { EX_FILTER = ev.target.value; PAGE = 1; render(); });
$('#yearFilter').addEventListener('change', (ev) => { YEAR_FILTER = ev.target.value; PAGE = 1; render(); });
$('#btnPromoteClips').addEventListener('click', async () => {
  const btn = $('#btnPromoteClips');
  btn.disabled = true;
  toast('Syncing Golden clips to S:\\ArmoryCam\\clips & Google Drive…', 3500);
  try{
    const res = await fetch('/api/legacy/promote', { method: 'POST' });
    const d = await res.json();
    if (!d.ok) toast('Sync failed: ' + (d.error || 'error'));
    else {
      toast(`Synced ${d.promoted_new} new + ${d.updated_existing} existing → Clips & Drive ✓`, 3200);
      await loadManifest();
    }
  }catch(e){
    toast('Sync failed: ' + e.message);
  }finally{
    btn.disabled = false;
  }
});
for (const pid of ['#pagerTop', '#pagerBot']){
  $(pid).addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-page]');
    if (!b || b.disabled) return;
    PAGE = Number(b.dataset.page);
    ACTIVE_ID = null;
    render();
    window.scrollTo({ top: 0, behavior: 'smooth' });
  });
}

const LB_MIN = 1.0, LB_MAX = 6.0;
let LB_ZOOM = 1.0, LB_TX = 0, LB_TY = 0, LB_CLIP_ID = null;
let LB_PANNING = false, LB_DRAG_X = 0, LB_DRAG_Y = 0, LB_DRAG_TX = 0, LB_DRAG_TY = 0;
let LB_PINCH_DIST = 0, LB_PINCH_MX = 0, LB_PINCH_MY = 0;
let LB_LAST_TAP_MS = 0, LB_LAST_TAP_X = 0, LB_LAST_TAP_Y = 0;

function lbClampPan(){
  const stage = $('#lbStage');
  const im = $('#lbImg');
  if (!stage || !im) return;
  const sw = stage.clientWidth || window.innerWidth;
  const sh = stage.clientHeight || window.innerHeight;
  const bw = im.offsetWidth || sw;
  const bh = im.offsetHeight || sh;
  const maxTx = Math.max(0, (bw * LB_ZOOM - sw) / 2);
  const maxTy = Math.max(0, (bh * LB_ZOOM - sh) / 2);
  LB_TX = Math.max(-maxTx, Math.min(maxTx, LB_TX));
  LB_TY = Math.max(-maxTy, Math.min(maxTy, LB_TY));
}

function lbApply(animate=false){
  const im = $('#lbImg');
  const pct = $('#lbPct');
  if (!im) return;
  lbClampPan();
  im.classList.toggle('anim', !!animate);
  im.style.transform = `translate(${LB_TX.toFixed(1)}px, ${LB_TY.toFixed(1)}px) scale(${LB_ZOOM.toFixed(3)})`;
  if (pct) pct.textContent = `${Math.round(LB_ZOOM * 100)}%`;
}

function lbZoomAt(nextZoom, clientX, clientY, animate=false){
  const stage = $('#lbStage');
  if (!stage) return;
  const z0 = LB_ZOOM;
  const z1 = Math.max(LB_MIN, Math.min(LB_MAX, nextZoom));
  if (z1 <= 1.02){
    LB_ZOOM = 1.0; LB_TX = 0; LB_TY = 0;
    lbApply(animate);
    return;
  }
  const sr = stage.getBoundingClientRect();
  const cx = sr.left + sr.width / 2;
  const cy = sr.top + sr.height / 2;
  const dx = (clientX != null ? clientX : cx) - cx;
  const dy = (clientY != null ? clientY : cy) - cy;
  const ratio = z1 / Math.max(0.01, z0);
  LB_TX = dx - (dx - LB_TX) * ratio;
  LB_TY = dy - (dy - LB_TY) * ratio;
  LB_ZOOM = z1;
  lbApply(animate);
}

function resetLightboxZoom(animate=false){
  LB_ZOOM = 1.0; LB_TX = 0; LB_TY = 0;
  lbApply(animate);
}

function openLightbox(url, clipId){
  const im = $('#lbImg');
  LB_CLIP_ID = clipId || null;
  $('#lbSaveCrop').disabled = !LB_CLIP_ID;
  resetLightboxZoom(false);
  im.src = url;
  $('#lightbox').classList.add('open');
  document.body.style.overflow = 'hidden';
}

function closeLightbox(){
  $('#lightbox').classList.remove('open');
  document.body.style.overflow = '';
  LB_CLIP_ID = null;
  LB_PANNING = false;
  LB_PINCH_DIST = 0;
  resetLightboxZoom(false);
}

function lbVisibleCropNorm(){
  const stage = $('#lbStage');
  const im = $('#lbImg');
  if (!stage || !im) return null;
  const sr = stage.getBoundingClientRect();
  const ir = im.getBoundingClientRect();
  if (ir.width < 10 || ir.height < 10) return null;
  const visL = Math.max(ir.left, sr.left);
  const visT = Math.max(ir.top, sr.top);
  const visR = Math.min(ir.right, sr.right);
  const visB = Math.min(ir.bottom, sr.bottom);
  const x = Math.max(0, Math.min(1, (visL - ir.left) / ir.width));
  const y = Math.max(0, Math.min(1, (visT - ir.top) / ir.height));
  const w = Math.max(0.01, Math.min(1 - x, (visR - visL) / ir.width));
  const h = Math.max(0.01, Math.min(1 - y, (visB - visT) / ir.height));
  return { x, y, w, h };
}

for (const evName of ['click', 'touchstart', 'touchmove', 'touchend', 'mousedown', 'wheel']){
  $('#lbBar').addEventListener(evName, (ev) => ev.stopPropagation(), { passive: evName !== 'wheel' });
}
$('#lbClose').addEventListener('click', () => closeLightbox());
$('#lbReset').addEventListener('click', () => resetLightboxZoom(true));
$('#lbZoomIn').addEventListener('click', () => lbZoomAt(LB_ZOOM * 1.4, null, null, true));
$('#lbZoomOut').addEventListener('click', () => lbZoomAt(LB_ZOOM / 1.4, null, null, true));
$('#lbSaveCrop').addEventListener('click', async () => {
  if (!LB_CLIP_ID) return;
  const rect = lbVisibleCropNorm();
  if (!rect){ toast('Frame still loading…'); return; }
  const btn = $('#lbSaveCrop');
  const prevTxt = btn.textContent;
  btn.disabled = true;
  btn.textContent = 'Saving…';
  try{
    const res = await fetch(`/api/legacy/crop/${encodeURIComponent(LB_CLIP_ID)}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(rect),
    });
    const d = await res.json();
    if (!d.ok){
      toast('Crop failed: ' + (d.error || 'err'));
    } else {
      const idx = STATE.clips.findIndex(c => c.clip_id === LB_CLIP_ID);
      if (idx >= 0) STATE.clips[idx] = d.clip;
      toast(`Saved your crop (${d.width}×${d.height})`);
      closeLightbox();
      render();
    }
  }catch(e){
    toast('Crop failed: ' + e.message);
  }finally{
    btn.textContent = prevTxt;
    btn.disabled = !LB_CLIP_ID;
  }
});

$('#lbImg').addEventListener('load', () => { resetLightboxZoom(false); });

// Mouse wheel zoom anchored to pointer
$('#lbStage').addEventListener('wheel', (ev) => {
  if (!$('#lightbox').classList.contains('open')) return;
  ev.preventDefault();
  const factor = ev.deltaY < 0 ? 1.25 : 0.8;
  lbZoomAt(LB_ZOOM * factor, ev.clientX, ev.clientY, false);
}, { passive: false });

// Mouse drag pan when zoomed
$('#lbStage').addEventListener('mousedown', (ev) => {
  if (ev.button !== 0 || LB_ZOOM <= 1.05) return;
  ev.preventDefault();
  LB_PANNING = true;
  LB_DRAG_X = ev.clientX;
  LB_DRAG_Y = ev.clientY;
  LB_DRAG_TX = LB_TX;
  LB_DRAG_TY = LB_TY;
  $('#lbStage').classList.add('dragging');
});
window.addEventListener('mousemove', (ev) => {
  if (!LB_PANNING) return;
  LB_TX = LB_DRAG_TX + (ev.clientX - LB_DRAG_X);
  LB_TY = LB_DRAG_TY + (ev.clientY - LB_DRAG_Y);
  lbApply(false);
});
window.addEventListener('mouseup', () => {
  if (!LB_PANNING) return;
  LB_PANNING = false;
  $('#lbStage').classList.remove('dragging');
});

// Mouse double-click toggle 1x <-> 3x
$('#lbStage').addEventListener('dblclick', (ev) => {
  ev.preventDefault();
  if (LB_ZOOM <= 1.05) lbZoomAt(3.0, ev.clientX, ev.clientY, true);
  else resetLightboxZoom(true);
});

// Touch: 2-finger pinch + pan, 1-finger drag pan when zoomed, double-tap 1x <-> 3x
function _touchDist(t0, t1){ return Math.hypot(t1.clientX - t0.clientX, t1.clientY - t0.clientY); }
$('#lbStage').addEventListener('touchstart', (ev) => {
  if (ev.touches.length === 2){
    ev.preventDefault();
    LB_PANNING = false;
    const t0 = ev.touches[0], t1 = ev.touches[1];
    LB_PINCH_DIST = Math.max(10, _touchDist(t0, t1));
    LB_PINCH_MX = (t0.clientX + t1.clientX) / 2;
    LB_PINCH_MY = (t0.clientY + t1.clientY) / 2;
  } else if (ev.touches.length === 1){
    const t = ev.touches[0];
    const now = Date.now();
    if (now - LB_LAST_TAP_MS < 300 && Math.hypot(t.clientX - LB_LAST_TAP_X, t.clientY - LB_LAST_TAP_Y) < 28){
      ev.preventDefault();
      LB_LAST_TAP_MS = 0;
      if (LB_ZOOM <= 1.05) lbZoomAt(3.0, t.clientX, t.clientY, true);
      else resetLightboxZoom(true);
      return;
    }
    LB_LAST_TAP_MS = now;
    LB_LAST_TAP_X = t.clientX;
    LB_LAST_TAP_Y = t.clientY;
    if (LB_ZOOM > 1.05){
      LB_PANNING = true;
      LB_DRAG_X = t.clientX;
      LB_DRAG_Y = t.clientY;
      LB_DRAG_TX = LB_TX;
      LB_DRAG_TY = LB_TY;
    }
  }
}, { passive: false });
$('#lbStage').addEventListener('touchmove', (ev) => {
  if (ev.touches.length === 2 && LB_PINCH_DIST > 0){
    ev.preventDefault();
    const t0 = ev.touches[0], t1 = ev.touches[1];
    const d = Math.max(10, _touchDist(t0, t1));
    const mx = (t0.clientX + t1.clientX) / 2;
    const my = (t0.clientY + t1.clientY) / 2;
    LB_TX += (mx - LB_PINCH_MX);
    LB_TY += (my - LB_PINCH_MY);
    lbZoomAt(LB_ZOOM * (d / LB_PINCH_DIST), mx, my, false);
    LB_PINCH_DIST = d;
    LB_PINCH_MX = mx;
    LB_PINCH_MY = my;
  } else if (ev.touches.length === 1 && LB_PANNING && LB_ZOOM > 1.05){
    ev.preventDefault();
    const t = ev.touches[0];
    LB_TX = LB_DRAG_TX + (t.clientX - LB_DRAG_X);
    LB_TY = LB_DRAG_TY + (t.clientY - LB_DRAG_Y);
    lbApply(false);
  }
}, { passive: false });
$('#lbStage').addEventListener('touchend', (ev) => {
  if (ev.touches.length < 2) LB_PINCH_DIST = 0;
  if (ev.touches.length === 1 && LB_ZOOM > 1.05){
    const t = ev.touches[0];
    LB_PANNING = true;
    LB_DRAG_X = t.clientX;
    LB_DRAG_Y = t.clientY;
    LB_DRAG_TX = LB_TX;
    LB_DRAG_TY = LB_TY;
  } else if (ev.touches.length === 0){
    LB_PANNING = false;
  }
}, { passive: true });
$('#lbStage').addEventListener('touchcancel', () => { LB_PINCH_DIST = 0; LB_PANNING = false; }, { passive: true });
document.addEventListener('keydown', (ev) => {
  if (ev.key === 'Escape' && $('#lightbox').classList.contains('open')) closeLightbox();
});
window.addEventListener('resize', () => {
  if ($('#lightbox').classList.contains('open')) lbApply(false);
});

// Enforce sticky PLAY_SPEED whenever any video starts playing
$('#clipList').addEventListener('play', (ev) => {
  if (ev.target && ev.target.tagName === 'VIDEO'){
    try { ev.target.playbackRate = PLAY_SPEED; } catch (_) {}
  }
}, true);

// Live-update rep pill on Speed-Tag tiles as reps are typed
$('#clipList').addEventListener('input', (ev) => {
  const rInp = ev.target.closest('[data-st-fld="reps"]');
  if (!rInp) return;
  const tile = rInp.closest('[data-speed-id]');
  if (!tile) return;
  const pill = $('[data-st-rep-pill]', tile);
  if (!pill) return;
  const hadFail = tile.dataset.fail === '1';
  const rCur = rInp.value.trim();
  pill.textContent = hadFail ? fmtRepsDisplay(rCur, true) : `${rCur || '?'} reps`;
});

// Auto-save inline Exercise dropdown changes on Speed-Tag tiles immediately
$('#clipList').addEventListener('change', async (ev) => {
  const exSel = ev.target.closest('[data-st-fld="ex_id"]');
  if (!exSel) return;
  const tile = exSel.closest('[data-speed-id]');
  if (!tile) return;
  const cid = tile.dataset.speedId;
  const res = await fetch(`/api/legacy/review/${encodeURIComponent(cid)}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ final_ex_id: exSel.value }),
  });
  const d = await res.json();
  if (d.ok){
    const idx = STATE.clips.findIndex(c => c.clip_id === cid);
    if (idx >= 0) STATE.clips[idx] = d.clip;
    toast(`Exercise → ${exName(exSel.value)}`);
    render();
  }
});

$('#clipList').addEventListener('click', async (ev) => {
  if (ev.target.id === 'btnToggleUnweighedDays'){
    SPEED_ONLY_UNWEIGHED = !SPEED_ONLY_UNWEIGHED;
    PAGE = 1;
    render();
    return;
  }
  const anySpd = ev.target.closest('[data-spd]');
  if (anySpd){
    setGlobalPlaySpeed(Number(anySpd.dataset.spd));
    toast(`Playback speed: ${PLAY_SPEED}×`);
    return;
  }
  const zEl = ev.target.closest('[data-zoom]');
  if (zEl){
    openLightbox(zEl.dataset.zoom, zEl.dataset.clipId || zEl.closest('.card')?.dataset.id || zEl.closest('[data-speed-id]')?.dataset.speedId || null);
    return;
  }
  const speedTile = ev.target.closest('[data-speed-id]');
  if (speedTile){
    const cid = speedTile.dataset.speedId;
    const wInp = $('[data-st-fld="weight"]', speedTile);
    const rInp = $('[data-st-fld="reps"]', speedTile);
    const exSel = $('[data-st-fld="ex_id"]', speedTile);
    const wSetBtn = ev.target.closest('[data-wset]');
    if (wSetBtn && wInp){
      wInp.value = wSetBtn.dataset.wset;
      speedTile.dataset.unk = '0';
      speedTile.querySelectorAll('.wchip[data-wset]').forEach(b => b.classList.toggle('on', b === wSetBtn));
      const uBtn = $('[data-st-act="unknown"]', speedTile);
      if (uBtn) uBtn.classList.remove('on');
      return;
    }
    const wAddBtn = ev.target.closest('[data-wadd]');
    if (wAddBtn && wInp){
      const base = wInp.value === '' ? Number(speedTile.dataset.prevW || 0) : Number(wInp.value);
      wInp.value = Math.max(0, base + Number(wAddBtn.dataset.wadd));
      speedTile.dataset.unk = '0';
      speedTile.querySelectorAll('.wchip[data-wset]').forEach(b => b.classList.toggle('on', Number(b.dataset.wset) === Number(wInp.value)));
      const uBtn = $('[data-st-act="unknown"]', speedTile);
      if (uBtn) uBtn.classList.remove('on');
      return;
    }
    const stTrim = ev.target.closest('[data-st-trim]');
    if (stTrim){
      const clip = STATE.clips.find(x => x.clip_id === cid);
      const v = $('.st-vid-slot video', speedTile);
      if (!clip || !v) return;
      const mode = stTrim.dataset.stTrim;
      const rawUrl = mediaUrlFor(clip, false);
      const trimUrl = mediaUrlFor(clip, true) || rawUrl;
      const showingRaw = v.dataset.showingRaw === '1';
      if (mode === 'toggle-raw'){
        const nextRaw = !showingRaw;
        v.dataset.showingRaw = nextRaw ? '1' : '0';
        v.src = nextRaw ? rawUrl : trimUrl;
        v.load();
        v.play().catch(() => {});
        stTrim.classList.toggle('acc', nextRaw);
        stTrim.textContent = nextRaw ? 'Trim' : 'Raw';
        toast(nextRaw ? `Playing full uncut video (${fmtSec(clip.duration_sec)})` : `Playing trimmed clip (${fmtSec(clip.trimmed_duration_sec)})`);
        return;
      }
      const sSec = effStart(clip);
      const curEnd = effEnd(clip);
      const dur = Number(clip.duration_sec || curEnd || 0);
      let newEnd = curEnd;
      if (mode === 'plus4'){
        newEnd = Math.min(dur, curEnd + 4.0);
      } else if (mode === 'end-here'){
        const absT = showingRaw ? v.currentTime : (sSec + v.currentTime);
        newEnd = Math.min(dur, Math.max(sSec + 1.0, absT + 0.5));
      }
      stTrim.disabled = true;
      toast(`Re-cutting trim (${sSec.toFixed(1)}s–${newEnd.toFixed(1)}s)…`, 3000);
      const res = await fetch(`/api/legacy/trim/${encodeURIComponent(cid)}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ start_sec: sSec, end_sec: newEnd }),
      });
      const d = await res.json();
      stTrim.disabled = false;
      if (!d.ok){ toast('Trim failed: ' + (d.error || 'err')); return; }
      const idx = STATE.clips.findIndex(x => x.clip_id === cid);
      if (idx >= 0) STATE.clips[idx] = d.clip;
      toast(`Re-trimmed to ${fmtSec(d.trimmed_duration_sec)} ✓`);
      render();
      // Re-open the freshly trimmed player automatically
      const freshBtn = $(`[data-speed-id="${CSS.escape(cid)}"] [data-st-act="play"]`);
      if (freshBtn) freshBtn.click();
      return;
    }
    const stAct = ev.target.closest('[data-st-act]');
    if (!stAct) return;
    const act = stAct.dataset.act || stAct.dataset.stAct;
    if (act === 'play'){
      const slot = $('.st-vid-slot', speedTile);
      if (slot.innerHTML){ slot.innerHTML = ''; stAct.textContent = '▶ Clip'; return; }
      slot.innerHTML = `<video controls autoplay playsinline data-showing-raw="0" src="${esc(stAct.dataset.src)}"></video>
        <div class="st-vid-bar">
          <div class="spd-grp">${renderSpeedButtonsHtml(false)}</div>
          <div style="display:flex;gap:4px;flex-wrap:wrap">
            <button class="btn xs" type="button" data-st-trim="toggle-raw" title="Switch between trimmed clip and full uncut video">Raw</button>
            <button class="btn xs acc" type="button" data-st-trim="plus4" title="Extend trim end by +4s and re-cut">+4s</button>
            <button class="btn xs" type="button" data-st-trim="end-here" title="Set trim end right here (+0.5s) and re-cut">End Here</button>
          </div>
        </div>`;
      const v = $('video', slot);
      if (v){
        const applySpd = () => { try { v.playbackRate = PLAY_SPEED; } catch (_) {} };
        v.addEventListener('loadedmetadata', applySpd);
        applySpd();
      }
      stAct.textContent = '✕ Hide';
      return;
    }
    if (act === 'toggle-fail'){
      const nextFail = speedTile.dataset.fail !== '1';
      speedTile.dataset.fail = nextFail ? '1' : '0';
      stAct.classList.toggle('warn', nextFail);
      stAct.textContent = nextFail ? '⚡ +Fail' : '+Fail';
      const pill = $('[data-st-rep-pill]', speedTile);
      const rCur = rInp ? rInp.value.trim() : '';
      if (pill) pill.textContent = nextFail ? fmtRepsDisplay(rCur, true) : `${rCur || '?'} reps`;
      // If tile is already approved, persist immediately
      if (speedTile.classList.contains('approved')){
        const res = await fetch(`/api/legacy/review/${encodeURIComponent(cid)}`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ had_failed_rep: nextFail }),
        });
        const d = await res.json();
        if (d.ok){
          const idx = STATE.clips.findIndex(c => c.clip_id === cid);
          if (idx >= 0) STATE.clips[idx] = d.clip;
          toast(nextFail ? 'Logged +Fail ✓' : 'Cleared +Fail');
          render();
        }
      }
      return;
    }
    if (act === 'unknown'){
      const rVal = rInp ? rInp.value.trim() : '';
      if (rVal === '' || isNaN(Number(rVal)) || Number(rVal) < 0){
        toast('Confirm completed reps first');
        return;
      }
      stAct.disabled = true;
      const hadFail = speedTile.dataset.fail === '1';
      const res = await fetch(`/api/legacy/review/${encodeURIComponent(cid)}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          final_ex_id: exSel ? exSel.value : undefined,
          final_weight_lb: null,
          weight_unknown: true,
          weight_locked: true,
          final_reps: Number(rVal),
          had_failed_rep: hadFail,
          reps_locked: true,
          review_status: 'approved',
          is_lift: true,
        }),
      });
      const d = await res.json();
      stAct.disabled = false;
      if (!d.ok){ toast('Save failed: ' + (d.error || 'err')); return; }
      const idx = STATE.clips.findIndex(c => c.clip_id === cid);
      if (idx >= 0) STATE.clips[idx] = d.clip;
      toast(`Marked Unknown lb × ${fmtRepsDisplay(rVal, hadFail)} → Clips & Drive ✓`);
      render();
      return;
    }
    if (act === 'not-me'){
      stAct.disabled = true;
      const res = await fetch(`/api/legacy/review/${encodeURIComponent(cid)}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ review_status: 'non_lift', is_lift: false, is_owner: false }),
      });
      const d = await res.json();
      stAct.disabled = false;
      if (d.ok){
        const idx = STATE.clips.findIndex(c => c.clip_id === cid);
        if (idx >= 0) STATE.clips[idx] = d.clip;
        toast('Marked Not Me → moved to Non-Lifts');
        render();
      }
      return;
    }
    if (act === 'not-lift'){
      stAct.disabled = true;
      const res = await fetch(`/api/legacy/review/${encodeURIComponent(cid)}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ review_status: 'non_lift', is_lift: false }),
      });
      const d = await res.json();
      stAct.disabled = false;
      if (d.ok){
        const idx = STATE.clips.findIndex(c => c.clip_id === cid);
        if (idx >= 0) STATE.clips[idx] = d.clip;
        toast('Moved to Non-Lifts');
        render();
      }
      return;
    }
    if (act === 'save'){
      const wVal = wInp ? wInp.value.trim() : '';
      const rVal = rInp ? rInp.value.trim() : '';
      if (wVal === '' || isNaN(Number(wVal)) || Number(wVal) < 0){
        toast('Tap a plate chip, enter weight, or tap ? Unknown');
        return;
      }
      if (rVal === '' || isNaN(Number(rVal)) || Number(rVal) < 0){
        toast('Enter reps first');
        return;
      }
      stAct.disabled = true;
      const hadFail = speedTile.dataset.fail === '1';
      const res = await fetch(`/api/legacy/review/${encodeURIComponent(cid)}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          final_ex_id: exSel ? exSel.value : undefined,
          final_weight_lb: Number(wVal),
          weight_unknown: false,
          final_reps: Number(rVal),
          had_failed_rep: hadFail,
          weight_locked: true,
          reps_locked: true,
          review_status: 'approved',
          is_lift: true,
        }),
      });
      const d = await res.json();
      stAct.disabled = false;
      if (!d.ok){ toast('Save failed: ' + (d.error || 'err')); return; }
      const idx = STATE.clips.findIndex(c => c.clip_id === cid);
      if (idx >= 0) STATE.clips[idx] = d.clip;
      const rDisp = fmtRepsDisplay(rVal, hadFail);
      toast(d.promoted ? `Golden ✓ (${wVal} × ${rDisp}) → Clips & Drive` : `Golden ✓ (${wVal} × ${rDisp})`);
      render();
      return;
    }
  }
  const card = ev.target.closest('.card');
  if (!card) return;
  ACTIVE_ID = card.dataset.id;
  document.querySelectorAll('.card').forEach(el => el.classList.toggle('active-card', el === card));
  const vid = $('[data-role="vid"]', card);

  const spd = ev.target.closest('[data-spd]');
  if (spd && vid){
    vid.playbackRate = Number(spd.dataset.spd);
    card.querySelectorAll('[data-spd]').forEach(b => b.classList.toggle('on', b === spd));
    return;
  }

  const actBtn = ev.target.closest('[data-act]');
  if (!actBtn) return;
  const act = actBtn.dataset.act;
  if (act === 'set-start' && vid){
    $('[data-fld="start_sec"]', card).value = vid.currentTime.toFixed(2);
    vid.dataset.s = vid.currentTime.toFixed(2);
    toast('Start set to ' + vid.currentTime.toFixed(2) + 's');
  } else if (act === 'set-end' && vid){
    $('[data-fld="end_sec"]', card).value = vid.currentTime.toFixed(2);
    vid.dataset.e = vid.currentTime.toFixed(2);
    toast('End set to ' + vid.currentTime.toFixed(2) + 's');
  } else if (act === 'toggle-src' && vid){
    const raw = vid.dataset.srcRaw;
    const trm = vid.dataset.srcTrim;
    if (trm){
      const next = vid.getAttribute('src') === trm ? raw : trm;
      vid.setAttribute('src', next);
      vid.load();
      toast(next === trm ? 'Showing Trimmed MP4' : 'Showing Raw MP4');
    }
  } else if (act === 'render-trim'){
    actBtn.disabled = true;
    const p = readCardPayload(card);
    const res = await fetch(`/api/legacy/trim/${encodeURIComponent(card.dataset.id)}`, {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ start_sec: p.final_start_sec, end_sec: p.final_end_sec }),
    });
    const d = await res.json();
    actBtn.disabled = false;
    if (!d.ok) return toast('Trim failed: ' + (d.error || 'err'));
    const idx = STATE.clips.findIndex(c => c.clip_id === card.dataset.id);
    if (idx >= 0) STATE.clips[idx] = d.clip;
    toast(`Trimmed (${d.mode}, ${fmtSec(d.trimmed_duration_sec)})`);
    render();
  } else if (act === 'toggle-weight-lock'){
    const clip = STATE.clips.find(c => c.clip_id === card.dataset.id);
    const lockedNow = clip ? (isWeightLocked(clip) && !clip.weight_unknown) : false;
    if (lockedNow){
      await submitPartialReview(card, { weight_locked: false, weight_unknown: false }, () => 'Weight unlocked');
    } else {
      const wVal = $('[data-fld="weight_lb"]', card).value;
      if (wVal === '' || isNaN(Number(wVal)) || Number(wVal) < 0){
        toast('Enter a weight or click ? Unknown');
        return;
      }
      const payload = {
        final_ex_id: $('[data-fld="ex_id"]', card).value,
        final_weight_lb: Number(wVal),
        weight_unknown: false,
        venue: $('[data-fld="venue"]', card).value,
        weight_locked: true,
        is_lift: true,
      };
      await submitPartialReview(card, payload, (d) => d.clip && d.clip.review_status === 'approved' ? 'Weight locked (Golden!)' : 'Weight locked ✓');
    }
  } else if (act === 'mark-unknown-weight'){
    const clip = STATE.clips.find(c => c.clip_id === card.dataset.id);
    const nextUnk = !(clip && clip.weight_unknown);
    if (nextUnk){
      $('[data-fld="weight_lb"]', card).value = '';
      card.dataset.unk = '1';
      await submitPartialReview(card, { final_weight_lb: null, weight_unknown: true, weight_locked: true, is_lift: true }, (d) => d.clip && d.clip.review_status === 'approved' ? 'Unknown lb locked (Golden!)' : 'Marked Unknown lb ✓');
    } else {
      card.dataset.unk = '0';
      await submitPartialReview(card, { weight_unknown: false, weight_locked: false }, () => 'Cleared Unknown lb');
    }
  } else if (act === 'toggle-card-fail'){
    const nextFail = card.dataset.fail !== '1';
    card.dataset.fail = nextFail ? '1' : '0';
    await submitPartialReview(card, { had_failed_rep: nextFail }, () => nextFail ? 'Logged +Fail ✓' : 'Cleared +Fail');
  } else if (act === 'toggle-reps-lock'){
    const clip = STATE.clips.find(c => c.clip_id === card.dataset.id);
    const lockedNow = clip ? isRepsLocked(clip) : false;
    if (lockedNow){
      await submitPartialReview(card, { reps_locked: false }, () => 'Reps unlocked');
    } else {
      const rVal = $('[data-fld="reps"]', card).value;
      const sVal = $('[data-fld="start_sec"]', card).value;
      const eVal = $('[data-fld="end_sec"]', card).value;
      const repsFallback = (clip && clip.estimated_reps != null) ? Number(clip.estimated_reps) : null;
      const payload = {
        final_reps: rVal === '' ? repsFallback : Number(rVal),
        final_start_sec: sVal === '' ? null : Number(sVal),
        final_end_sec: eVal === '' ? null : Number(eVal),
        reps_locked: true,
        is_lift: true,
      };
      await submitPartialReview(card, payload, (d) => d.clip && d.clip.review_status === 'approved' ? 'Reps locked (Golden!)' : 'Reps locked ✓');
    }
  } else if (act === 'approve'){
    await submitReview(card, { review_status: 'approved', is_lift: true });
  } else if (act === 'approve-ref'){
    await submitReview(card, { review_status: 'approved', is_lift: true, is_plate_ref: true });
  } else if (act === 'not-me'){
    await submitReview(card, { review_status: 'non_lift', is_lift: false, is_owner: false });
  } else if (act === 'not-lift'){
    await submitReview(card, { review_status: 'non_lift', is_lift: false });
  } else if (act === 'restore'){
    await submitReview(card, { review_status: 'pending', is_lift: true, is_owner: true });
  } else if (act === 'reread'){
    actBtn.disabled = true;
    toast('Re-reading plates with Gemini Pro…', 3500);
    const res = await fetch(`/api/legacy/reread-plates/${encodeURIComponent(card.dataset.id)}`, { method: 'POST' });
    const d = await res.json();
    actBtn.disabled = false;
    if (!d.ok) return toast('Re-read failed: ' + (d.error || 'err'));
    const idx = STATE.clips.findIndex(c => c.clip_id === card.dataset.id);
    if (idx >= 0) STATE.clips[idx] = d.clip;
    toast(`Re-read: ${d.clip.estimated_total_lb ?? '?'} lb (${d.clip.refs_used || 0} refs)`);
    render();
  }
});

// Keyboard shortcuts on desktop (skip when lightbox open or typing inside inputs/selects)
document.addEventListener('keydown', (ev) => {
  if ($('#lightbox').classList.contains('open')) return;
  const tag = (ev.target.tagName || '').toLowerCase();
  if (tag === 'input' || tag === 'select' || tag === 'textarea') return;
  const cards = [...document.querySelectorAll('.card')];
  if (!cards.length) return;
  let idx = cards.findIndex(el => el.dataset.id === ACTIVE_ID);
  if (idx < 0) idx = 0;
  const cur = cards[idx];
  if (ev.code === 'Space'){
    ev.preventDefault();
    const vid = $('[data-role="vid"]', cur);
    if (vid){ if (vid.paused) vid.play(); else vid.pause(); }
  } else if (ev.key === 'w' || ev.key === 'W'){
    const btn = $('[data-act="toggle-weight-lock"]', cur);
    if (btn) btn.click();
  } else if (ev.key === 'r' || ev.key === 'R'){
    const btn = $('[data-act="toggle-reps-lock"]', cur);
    if (btn) btn.click();
  } else if (ev.key === 'a' || ev.key === 'A'){
    const btn = $('[data-act="approve"]', cur);
    if (btn) btn.click();
  } else if (ev.key === 'n' || ev.key === 'N'){
    const nxt = cards[(idx + 1) % cards.length];
    if (nxt){
      ACTIVE_ID = nxt.dataset.id;
      cards.forEach(el => el.classList.toggle('active-card', el === nxt));
      nxt.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }
});

loadManifest().catch(e => { $('#clipList').innerHTML = `<div class="empty">Error: ${esc(e.message)}</div>`; });
checkTakeout();
</script>
</body>
</html>
"""


def _safe_media_path(root: Path, relpath: str) -> Path | None:
    clean = str(relpath or "").replace("\\", "/").lstrip("/")
    if not clean or ".." in clean.split("/"):
        return None
    allowed_roots = ("raw/", "trimmed/", "crops/", "plate_refs/")
    if not any(clean.startswith(p) for p in allowed_roots):
        return None
    base = root.resolve()
    target = (base / clean).resolve()
    try:
        target.relative_to(base)
    except ValueError:
        return None
    return target if target.is_file() else None


def _is_weight_locked(clip: dict[str, Any]) -> bool:
    if clip.get("weight_locked") is True or clip.get("weight_unknown") is True:
        return True
    return clip.get("weight_locked") is not False and clip.get("review_status") == "approved"


def _is_reps_locked(clip: dict[str, Any]) -> bool:
    if clip.get("reps_locked") is True:
        return True
    return clip.get("reps_locked") is not False and clip.get("review_status") == "approved"


def _eff_reps(clip: dict[str, Any]) -> float | None:
    for k in ("final_reps", "estimated_reps"):
        val = clip.get(k)
        if val is not None and val != "":
            try:
                return float(val)
            except (TypeError, ValueError):
                pass
    return None


def _is_sbd_single(clip: dict[str, Any]) -> bool:
    ex = str(clip.get("final_ex_id") or clip.get("ex_id") or "").lower()
    if not any(tok in ex for tok in ("squat", "bench", "deadlift", "rack-pull")):
        return False
    return _eff_reps(clip) == 1.0


def _compute_summary(clips: list[dict[str, Any]], refs_count: int) -> dict[str, Any]:
    lifts = [c for c in clips if c.get("is_lift") is True and c.get("review_status") != "non_lift"]
    approved = [c for c in lifts if c.get("review_status") == "approved"]
    sbd_singles_pending = [c for c in lifts if c.get("review_status") != "approved" and _is_sbd_single(c)]
    weight_locked = [c for c in lifts if _is_weight_locked(c)]
    weight_unknown = [c for c in lifts if c.get("weight_unknown") is True]
    failed_reps = [c for c in lifts if c.get("had_failed_rep") is True]
    reps_locked = [c for c in lifts if _is_reps_locked(c)]
    needs_weight = [c for c in lifts if not _is_weight_locked(c)]
    needs_reps = [c for c in lifts if not _is_reps_locked(c)]
    high_reps_pending = [c for c in needs_reps if (_eff_reps(c) or 0.0) >= 7.0]
    non_lifts = [c for c in clips if c.get("is_lift") is False or c.get("review_status") == "non_lift"]
    unprocessed = [c for c in clips if c.get("stage2_status") != "done" and c.get("review_status") == "pending"]
    commercial = [c for c in lifts if c.get("venue") == "commercial"]
    return {
        "total": len(clips),
        "lifts": len(lifts),
        "approved": len(approved),
        "pending": len(lifts) - len(approved),
        "sbd_singles_pending": len(sbd_singles_pending),
        "weight_locked": len(weight_locked),
        "weight_unknown": len(weight_unknown),
        "failed_reps": len(failed_reps),
        "reps_locked": len(reps_locked),
        "needs_weight": len(needs_weight),
        "needs_reps": len(needs_reps),
        "high_reps_pending": len(high_reps_pending),
        "unprocessed": len(unprocessed),
        "non_lifts": len(non_lifts),
        "commercial": len(commercial),
        "plate_refs": refs_count,
    }


def register_legacy_routes(
    app: Flask,
    legacy_root: Path = ltp.DEFAULT_LEGACY_ROOT,
    clips_root: Path | None = None,
    drive_clips_root: Path | None = None,
    drive_meta_root: Path | None = None,
) -> None:
    """Register `/legacy-audit` and `/api/legacy/*` routes on ArmoryCamDVR Flask app."""
    root = Path(legacy_root)
    is_live_default_root = False
    try:
        is_live_default_root = root.resolve() == ltp.DEFAULT_LEGACY_ROOT.resolve()
    except Exception:
        is_live_default_root = False
    eff_clips_root = clips_root if clips_root is not None else (lrv.DEFAULT_ARMORY_CLIPS_ROOT if is_live_default_root else (root / "_promoted_clips"))
    eff_drive_clips_root = drive_clips_root if drive_clips_root is not None else (lrv.DEFAULT_DRIVE_CLIPS_ROOT if is_live_default_root else (root / "_no_drive_mount" / "Clips"))
    eff_drive_meta_root = drive_meta_root if drive_meta_root is not None else (lrv.DEFAULT_DRIVE_META_ROOT if is_live_default_root else (root / "_no_drive_mount" / "Legacy_Meta"))
    exercises_cache = lp.load_armory_library()

    @app.get("/legacy-audit")
    def legacy_audit_page() -> Response:
        resp = Response(LEGACY_AUDIT_HTML, mimetype="text/html; charset=utf-8")
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/legacy/manifest")
    def api_legacy_manifest() -> Response:
        doc = ltp.load_manifest(root)
        clips = list(doc.get("clips", {}).values())
        refs = lp.load_plate_refs(root)
        resp = jsonify({
            "ok": True,
            "updated_at": doc.get("updated_at"),
            "clips": clips,
            "exercises": exercises_cache,
            "plate_refs_count": len(refs),
            "summary": _compute_summary(clips, len(refs)),
        })
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/legacy/media/<path:relpath>")
    def api_legacy_media(relpath: str) -> Response:
        target = _safe_media_path(root, relpath)
        if target is None:
            return Response("Not found", status=404, mimetype="text/plain")
        resp = send_file(str(target), conditional=True)
        if target.suffix.lower() in (".mp4", ".mov", ".m4v", ".webm"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/legacy/review/<clip_id>")
    def api_legacy_review(clip_id: str) -> Response:
        body = request.get_json(silent=True) or {}
        doc_read = ltp.load_manifest(root)
        clip_read = doc_read.get("clips", {}).get(clip_id)
        if not clip_read:
            return jsonify({"ok": False, "error": "Clip not found"}), 404

        patch: dict[str, Any] = {}
        for fld in ("final_ex_id", "venue", "review_status"):
            if fld in body and body[fld] is not None:
                patch[fld] = str(body[fld])
        for nf in ("final_weight_lb", "final_reps", "final_start_sec", "final_end_sec"):
            if nf in body:
                val = body[nf]
                if val is None or val == "":
                    patch[nf] = None
                else:
                    try:
                        patch[nf] = float(val)
                    except (TypeError, ValueError):
                        pass
        if "is_lift" in body:
            patch["is_lift"] = bool(body["is_lift"])
        if "is_owner" in body:
            patch["is_owner"] = bool(body["is_owner"])
        if "weight_locked" in body:
            patch["weight_locked"] = bool(body["weight_locked"])
        if "weight_unknown" in body:
            patch["weight_unknown"] = bool(body["weight_unknown"])
            if patch["weight_unknown"]:
                patch["final_weight_lb"] = None
                patch["weight_locked"] = True
        elif patch.get("final_weight_lb") is not None:
            patch["weight_unknown"] = False
        if "had_failed_rep" in body:
            patch["had_failed_rep"] = bool(body["had_failed_rep"])
        if "reps_locked" in body:
            patch["reps_locked"] = bool(body["reps_locked"])
        if body.get("review_status") == "non_lift":
            patch["is_lift"] = False
        if body.get("review_status") == "approved":
            patch.setdefault("weight_locked", True)
            patch.setdefault("reps_locked", True)
            patch["reviewed_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        merged_state = {**clip_read, **patch}
        w_locked = _is_weight_locked(merged_state)
        r_locked = _is_reps_locked(merged_state)
        if (
            merged_state.get("is_lift") is not False
            and body.get("review_status") != "non_lift"
            and "review_status" not in body
            and ("weight_locked" in body or "reps_locked" in body)
        ):
            if w_locked and r_locked:
                patch["review_status"] = "approved"
                patch["reviewed_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            elif clip_read.get("review_status") == "approved":
                patch["review_status"] = "pending"

        refs = lp.load_plate_refs(root)
        ref_saved = False
        if body.get("is_plate_ref") and not patch.get("weight_unknown") and not clip_read.get("weight_unknown"):
            merged_preview = {**clip_read, **patch}
            crop_rel = merged_preview.get("manual_crop_rel") or merged_preview.get("sleeve_crop_rel") or merged_preview.get("plate_crop_rel")
            crop_src = (root / crop_rel) if crop_rel else None
            if (not crop_src or not crop_src.exists()) and merged_preview.get("raw_path"):
                raw_p = Path(str(merged_preview["raw_path"]))
                if raw_p.exists():
                    sheet_p = root / "crops" / f"{clip_id}_plates.jpg"
                    dur = float(merged_preview.get("duration_sec") or 0.0)
                    s_sec = float(merged_preview.get("final_start_sec") if merged_preview.get("final_start_sec") is not None else (merged_preview.get("start_sec") or 0.0))
                    e_sec = float(merged_preview.get("final_end_sec") if merged_preview.get("final_end_sec") is not None else (merged_preview.get("end_sec") or dur))
                    info = lp.build_plate_inspection_sheet(raw_p, sheet_p, start_sec=s_sec, end_sec=e_sec, equip=str(merged_preview.get("equip") or "bb"))
                    if info.get("ok"):
                        crop_rel = f"crops/{sheet_p.name}"
                        patch["plate_crop_rel"] = crop_rel
                        crop_src = sheet_p
            if crop_src and crop_src.exists():
                ref_dir = root / "plate_refs"
                ref_dir.mkdir(parents=True, exist_ok=True)
                ref_dst = ref_dir / f"{clip_id}_ref.jpg"
                shutil.copy2(crop_src, ref_dst)
                ex_map = {e["id"]: e["name"] for e in exercises_cache}
                ex_id = merged_preview.get("final_ex_id") or merged_preview.get("ex_id") or "other"
                final_w = merged_preview.get("final_weight_lb")
                est_w = merged_preview.get("estimated_total_lb")
                eff_w = final_w if final_w is not None else est_w
                # Auto-decompose home-gym weight instead of leaving plates blank or storing stale AI plates
                ai_plates = merged_preview.get("plates_per_side_lb") or []
                eq_ref = str(merged_preview.get("equip") or "bb").lower()
                venue_ref = str(merged_preview.get("venue") or "unknown").lower()
                if final_w is not None and (est_w is None or abs(float(final_w) - float(est_w)) > 0.1):
                    ref_plates = lp.decompose_home_gym_weight(eff_w, equip=eq_ref) if venue_ref != "commercial" else []
                else:
                    ref_plates = list(ai_plates) or (lp.decompose_home_gym_weight(eff_w, equip=eq_ref) if venue_ref != "commercial" else [])
                entry = {
                    "clip_id": clip_id,
                    "ex_id": ex_id,
                    "ex_name": ex_map.get(ex_id, ex_id),
                    "equip": merged_preview.get("equip") or "bb",
                    "weight_lb": eff_w,
                    "plates_per_side_lb": ref_plates,
                    "image_path": str(ref_dst),
                    "image_rel": f"plate_refs/{ref_dst.name}",
                }
                refs = [r for r in refs if r.get("clip_id") != clip_id]
                refs.append(entry)
                lp.save_plate_refs(refs, root)
                patch["is_plate_ref"] = True
                ref_saved = True

        def _apply_review(disk_doc: dict[str, Any]) -> dict[str, Any] | None:
            c = disk_doc.get("clips", {}).get(clip_id)
            if not c:
                return None
            c.update(patch)
            return dict(c)

        updated_clip = ltp.update_manifest_atomic(_apply_review, root)
        if not updated_clip:
            return jsonify({"ok": False, "error": "Clip not found"}), 404
        promoted = False
        if updated_clip.get("review_status") == "approved" and is_live_default_root:
            try:
                pres = lrv.promote_approved_to_armory_clips(
                    legacy_root=root,
                    clips_root=eff_clips_root,
                    drive_clips_root=eff_drive_clips_root,
                    drive_meta_root=eff_drive_meta_root,
                )
                promoted = bool(pres.get("ok"))
                if promoted:
                    fresh = ltp.load_manifest(root).get("clips", {}).get(clip_id)
                    if fresh:
                        updated_clip = fresh
            except Exception:
                promoted = False
        return jsonify({"ok": True, "clip": updated_clip, "plate_refs_count": len(refs), "ref_saved": ref_saved, "promoted": promoted})

    @app.post("/api/legacy/promote")
    def api_legacy_promote() -> Response:
        try:
            res = lrv.promote_approved_to_armory_clips(
                legacy_root=root,
                clips_root=eff_clips_root,
                drive_clips_root=eff_drive_clips_root,
                drive_meta_root=eff_drive_meta_root,
            )
            return jsonify(res)
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)[:220]}), 500

    @app.get("/api/legacy/vault")
    def api_legacy_vault() -> Response:
        """Structured Clip Vault endpoint for Armory Fit browsing, filtering, and PR lookup."""
        doc = ltp.load_manifest(root)
        ex_map = {e["id"]: e for e in exercises_cache}
        items = []
        for c in doc.get("clips", {}).values():
            if c.get("is_lift") is not True or c.get("review_status") == "non_lift":
                continue
            ex_id = str(c.get("final_ex_id") or c.get("ex_id") or "other")
            ex_meta = ex_map.get(ex_id) or {}
            w_locked = _is_weight_locked(c)
            w_unk = bool(c.get("weight_unknown"))
            had_fail = bool(c.get("had_failed_rep"))
            r_locked = _is_reps_locked(c)
            wt = None if w_unk else (float(c["final_weight_lb"]) if (w_locked and c.get("final_weight_lb") is not None) else None)
            reps = float(_eff_reps(c)) if (r_locked and _eff_reps(c) is not None) else None
            e1rm = round(wt * (1.0 + reps / 30.0), 1) if (wt and reps and reps >= 1) else None
            items.append({
                "clipId": c.get("clip_id"),
                "date": c.get("date"),
                "year": str(c.get("date") or "")[:4],
                "capturedMs": c.get("captured_ms"),
                "exId": ex_id,
                "exName": ex_meta.get("name") or ex_id,
                "muscleGroup": ex_meta.get("group") or "Other",
                "equip": c.get("equip") or "bb",
                "venue": c.get("venue") or "home",
                "approved": c.get("review_status") == "approved",
                "weightLocked": w_locked,
                "weightUnknown": w_unk,
                "repsLocked": r_locked,
                "hadFailedRep": had_fail,
                "setKind": "f" if had_fail else "n",
                "weightLb": wt,
                "estimatedReps": _eff_reps(c),
                "reps": reps,
                "e1rmLb": e1rm,
                "durationSec": c.get("trimmed_duration_sec") or c.get("duration_sec"),
                "promotedLanUrl": c.get("promoted_lan_url"),
                "videoUrl": c.get("promoted_lan_url") or (f"/api/legacy/media/{c['trimmed_rel']}" if c.get("trimmed_rel") else f"/api/legacy/media/{c.get('raw_rel')}"),
                "sleeveUrl": f"/api/legacy/media/{c['manual_crop_rel']}" if c.get("manual_crop_rel") else (f"/api/legacy/media/{c['sleeve_crop_rel']}" if c.get("sleeve_crop_rel") else None),
                "thumbUrl": f"/api/legacy/media/{c['thumb_rel']}" if c.get("thumb_rel") else None,
            })
        items.sort(key=lambda x: (str(x.get("date") or ""), int(x.get("capturedMs") or 0)), reverse=True)
        resp = jsonify({"ok": True, "count": len(items), "items": items})
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/legacy/crop/<clip_id>")
    def api_legacy_crop(clip_id: str) -> Response:
        if not clip_id or "/" in clip_id or "\\" in clip_id or ".." in clip_id:
            return jsonify({"ok": False, "error": "Invalid clip id"}), 400
        body = request.get_json(silent=True) or {}
        try:
            nx = float(body.get("x", 0.0))
            ny = float(body.get("y", 0.0))
            nw = float(body.get("w", 1.0))
            nh = float(body.get("h", 1.0))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "Invalid crop coordinates"}), 400

        doc_read = ltp.load_manifest(root)
        clip_read = doc_read.get("clips", {}).get(clip_id)
        if not clip_read:
            return jsonify({"ok": False, "error": "Clip not found"}), 404

        frame_rel = str(clip_read.get("frame_rel") or f"crops/{clip_id}_frame.jpg")
        frame_p = root / frame_rel
        if not frame_p.exists():
            raw_path = clip_read.get("raw_path")
            if not raw_path or not Path(str(raw_path)).exists():
                return jsonify({"ok": False, "error": "Full-res frame not available"}), 404
            dur = float(clip_read.get("duration_sec") or 0.0)
            s_sec = float(clip_read["final_start_sec"]) if clip_read.get("final_start_sec") is not None else float(clip_read.get("start_sec") or 0.0)
            e_sec = float(clip_read["final_end_sec"]) if clip_read.get("final_end_sec") is not None else float(clip_read.get("end_sec") or dur)
            frame_p = root / "crops" / f"{clip_id}_frame.jpg"
            info = lp.extract_best_fullres_frame(Path(str(raw_path)), frame_p, start_sec=s_sec, end_sec=e_sec)
            if not info.get("ok"):
                return jsonify({"ok": False, "error": info.get("error") or "Failed to extract frame"}), 500
            frame_rel = f"crops/{clip_id}_frame.jpg"

        img = cv2.imdecode(np.frombuffer(frame_p.read_bytes(), dtype=np.uint8), cv2.IMREAD_COLOR)
        if img is None or img.size == 0:
            return jsonify({"ok": False, "error": "Failed to decode full-res frame"}), 500
        ih, iw = img.shape[:2]

        # Clamp normalized coordinates to [0, 1] and enforce min 32x32 px crop within bounds
        nx = max(0.0, min(1.0, nx))
        ny = max(0.0, min(1.0, ny))
        nw = max(0.0, min(1.0 - nx, nw))
        nh = max(0.0, min(1.0 - ny, nh))

        x1 = int(round(nx * iw))
        y1 = int(round(ny * ih))
        x2 = int(round((nx + nw) * iw))
        y2 = int(round((ny + nh) * ih))

        min_w = min(32, iw)
        min_h = min(32, ih)
        if x2 - x1 < min_w:
            cx = (x1 + x2) // 2
            x1 = max(0, min(iw - min_w, cx - min_w // 2))
            x2 = x1 + min_w
        if y2 - y1 < min_h:
            cy = (y1 + y2) // 2
            y1 = max(0, min(ih - min_h, cy - min_h // 2))
            y2 = y1 + min_h

        x1 = max(0, min(iw - 1, x1))
        y1 = max(0, min(ih - 1, y1))
        x2 = max(x1 + 1, min(iw, x2))
        y2 = max(y1 + 1, min(ih, y2))

        crop = img[y1:y2, x1:x2]
        out_p = root / "crops" / f"{clip_id}_manual_crop.jpg"
        out_p.parent.mkdir(parents=True, exist_ok=True)
        ok_enc, buf = cv2.imencode(".jpg", crop, [int(cv2.IMWRITE_JPEG_QUALITY), 94])
        if not ok_enc:
            return jsonify({"ok": False, "error": "Failed to encode crop"}), 500
        tmp_p = out_p.with_suffix(".tmp.jpg")
        tmp_p.write_bytes(buf.tobytes())
        tmp_p.replace(out_p)

        manual_rel = f"crops/{out_p.name}"
        crop_ts = int(time.time() * 1000)
        ch, cw = crop.shape[:2]

        # Keep plate reference image in sync if this clip is already starred as a ref
        if clip_read.get("is_plate_ref"):
            ref_dir = root / "plate_refs"
            ref_dir.mkdir(parents=True, exist_ok=True)
            ref_dst = ref_dir / f"{clip_id}_ref.jpg"
            shutil.copy2(out_p, ref_dst)

        patch = {
            "frame_rel": frame_rel,
            "manual_crop_rel": manual_rel,
            "plate_crop_rel": manual_rel,
            "manual_crop_ts": crop_ts,
        }

        def _apply_crop(disk_doc: dict[str, Any]) -> dict[str, Any] | None:
            c = disk_doc.get("clips", {}).get(clip_id)
            if not c:
                return None
            c.update(patch)
            return dict(c)

        updated_clip = ltp.update_manifest_atomic(_apply_crop, root)
        if not updated_clip:
            return jsonify({"ok": False, "error": "Clip not found"}), 404
        return jsonify({"ok": True, "clip": updated_clip, "width": int(cw), "height": int(ch)})

    @app.post("/api/legacy/trim/<clip_id>")
    def api_legacy_trim(clip_id: str) -> Response:
        body = request.get_json(silent=True) or {}
        doc = ltp.load_manifest(root)
        clip = doc.get("clips", {}).get(clip_id)
        if not clip:
            return jsonify({"ok": False, "error": "Clip not found"}), 404
        s_sec = body.get("start_sec", clip.get("final_start_sec", clip.get("start_sec")))
        e_sec = body.get("end_sec", clip.get("final_end_sec", clip.get("end_sec")))
        tres = lp.render_trimmed_clip(clip, s_sec, e_sec, root)
        if not tres.get("ok"):
            return jsonify(tres), 500
        patch = {
            **tres,
            "final_start_sec": tres["trim_start_sec"],
            "final_end_sec": tres["trim_end_sec"],
        }

        def _apply_trim(disk_doc: dict[str, Any]) -> dict[str, Any] | None:
            c = disk_doc.get("clips", {}).get(clip_id)
            if not c:
                return None
            c.update(patch)
            return dict(c)

        updated_clip = ltp.update_manifest_atomic(_apply_trim, root)
        if not updated_clip:
            return jsonify({"ok": False, "error": "Clip not found"}), 404
        if updated_clip.get("review_status") == "approved" and is_live_default_root:
            try:
                lrv.promote_approved_to_armory_clips(
                    legacy_root=root,
                    clips_root=eff_clips_root,
                    drive_clips_root=eff_drive_clips_root,
                    drive_meta_root=eff_drive_meta_root,
                )
            except Exception:
                pass
        return jsonify({"ok": True, "mode": tres["mode"], "trimmed_duration_sec": tres["trimmed_duration_sec"], "clip": updated_clip})

    @app.post("/api/legacy/reread-plates/<clip_id>")
    def api_legacy_reread_plates(clip_id: str) -> Response:
        doc = ltp.load_manifest(root)
        clip = doc.get("clips", {}).get(clip_id)
        if not clip:
            return jsonify({"ok": False, "error": "Clip not found"}), 404
        try:
            client = lp._make_genai_client()
            patch = lp.run_stage3_for_clip(client, clip, root, force_sheet=True)
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)[:200]}), 500
        if patch.get("stage3_status") != "done":
            return jsonify({"ok": False, "error": patch.get("stage3_error") or "stage3_failed"}), 500

        def _apply_s3(disk_doc: dict[str, Any]) -> dict[str, Any] | None:
            c = disk_doc.get("clips", {}).get(clip_id)
            if not c:
                return None
            c.update(patch)
            return dict(c)

        updated_clip = ltp.update_manifest_atomic(_apply_s3, root)
        if not updated_clip:
            return jsonify({"ok": False, "error": "Clip not found"}), 404
        return jsonify({"ok": True, "clip": updated_clip})

    @app.get("/api/legacy/takeout-status")
    def api_legacy_takeout_status() -> Response:
        with _PULL_LOCK:
            st = dict(_PULL_STATE)
        if not st["running"]:
            try:
                drive = ltp.DriveAuthClient()
                zips = drive.list_takeout_zips()
                with _PULL_LOCK:
                    _PULL_STATE["zips"] = zips
                    _PULL_STATE["last_check"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                    _PULL_STATE["error"] = None
                    st = dict(_PULL_STATE)
            except Exception as exc:
                st["error"] = str(exc)[:180]
        return jsonify({"ok": True, **st})

    @app.post("/api/legacy/takeout-pull")
    def api_legacy_takeout_pull() -> Response:
        with _PULL_LOCK:
            if _PULL_STATE["running"]:
                return jsonify({"ok": True, "status": "already_running"})
            _PULL_STATE["running"] = True
            _PULL_STATE["status"] = "running"
            _PULL_STATE["message"] = "Scanning Drive Takeout ZIPs…"
            _PULL_STATE["error"] = None

        def _worker() -> None:
            try:
                def _prog(msg: str) -> None:
                    with _PULL_LOCK:
                        _PULL_STATE["message"] = msg
                res = ltp.pull_takeout_zips(root=root, progress_cb=_prog)
                with _PULL_LOCK:
                    _PULL_STATE["last_result"] = res
                    _PULL_STATE["status"] = "done"
                    _PULL_STATE["message"] = f"Pulled {res.get('added', 0)} new video(s)"
            except Exception as exc:
                with _PULL_LOCK:
                    _PULL_STATE["status"] = "error"
                    _PULL_STATE["error"] = str(exc)[:240]
            finally:
                with _PULL_LOCK:
                    _PULL_STATE["running"] = False

        threading.Thread(target=_worker, daemon=True, name="LegacyTakeoutPull").start()
        return jsonify({"ok": True, "status": "started"})
