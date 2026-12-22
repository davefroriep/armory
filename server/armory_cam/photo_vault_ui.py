"""Local Photo Vault Strict Search, Google-People-Seeded Face Naming & Syncthing Pairing UI (`/photo-search`).

Registered on `ArmoryCamDVR` (`http://192.168.1.152:8766/photo-search`) with zero Docker/DB servers.
Queries `S:\\PhotoArchive\\photo_index.sqlite` + `photo_ai.sqlite` + `siglip_embeddings.npy` via `photo_ai_index.py`.
"""

from __future__ import annotations

import io
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from flask import Flask, Response, abort, jsonify, request, send_file

SKILL_SCRIPTS_DIR = Path(r"C:\Users\davef\.gemini\config\skills\pixel-media-grabber\scripts")
DEFAULT_ARCHIVE_ROOT = Path(r"S:\PhotoArchive")
SYNCTHING_CONFIG_PATH = Path(r"C:\Users\davef\Tools\syncthing\config\config.xml")
_SERVABLE_MEDIA_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".gif", ".bmp", ".tif", ".tiff"}


def _safe_int(val: Any, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(val)))
    except (TypeError, ValueError):
        return default


def _safe_float(val: Any, default: float, lo: float, hi: float) -> float:
    try:
        return max(lo, min(hi, float(val)))
    except (TypeError, ValueError):
        return default

try:
    import pillow_heif  # type: ignore

    pillow_heif.register_heif_opener()
    _HEIF_READY = True
except Exception:
    _HEIF_READY = False


def _load_photo_modules():
    sdir = str(SKILL_SCRIPTS_DIR)
    if sdir not in sys.path:
        sys.path.insert(0, sdir)
    import photo_ai_index as pai  # type: ignore
    import sync_photo_archive as spa  # type: ignore

    return spa, pai


def _read_syncthing_device_id(cfg_path: Path = SYNCTHING_CONFIG_PATH) -> str:
    if not cfg_path.exists():
        return ""
    try:
        root = ET.parse(cfg_path).getroot()
        dev = root.find("device")
        return str(dev.attrib.get("id") or "") if dev is not None else ""
    except Exception:
        return ""


PHOTO_SEARCH_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Photo Vault — Strict Local AI Search</title>
<style>
:root{
  --bg:#0d1117;--card:#161b22;--card2:#1c2330;--bd:#2a3342;--tx:#e6edf3;--mut:#8b949e;
  --acc:#38bdf8;--ok:#34d399;--warn:#f59e0b;--bad:#f87171;--purp:#a78bfa;
}
*{box-sizing:border-box}
html,body{margin:0;padding:0;background:var(--bg);color:var(--tx);font:14px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;overflow-x:hidden}
header{position:sticky;top:0;z-index:20;background:rgba(13,17,23,.95);backdrop-filter:blur(8px);border-bottom:1px solid var(--bd);padding:10px 12px}
.hdr-row{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;max-width:1240px;margin:0 auto}
.brand{font-weight:700;font-size:15px;letter-spacing:.2px;display:flex;align-items:center;gap:6px}
.kpis{display:flex;gap:5px;flex-wrap:wrap;font-size:11px;color:var(--mut)}
.kpi{background:var(--card2);border:1px solid var(--bd);border-radius:999px;padding:2px 8px;white-space:nowrap}
.kpi.live{border-color:var(--warn);color:var(--warn)}
.tabs{display:flex;gap:6px;max-width:1240px;margin:8px auto 0;overflow-x:auto}
.tab{border:1px solid var(--bd);background:var(--card);color:var(--tx);border-radius:8px;padding:7px 11px;font-size:13px;font-weight:600;cursor:pointer;white-space:nowrap}
.tab.on{background:var(--acc);color:#06121c;border-color:var(--acc)}
main{max-width:1240px;margin:0 auto;padding:12px}
.panel{display:none}.panel.on{display:block}
.box{background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:12px;margin-bottom:12px}
.smart-row{display:flex;gap:8px;flex-wrap:wrap}
.smart-row input{flex:1 1 210px;min-width:0;font-size:14px;padding:10px 12px}
.grid-form{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px;margin-top:10px}
label{display:flex;flex-direction:column;gap:4px;font-size:11px;color:var(--mut);font-weight:600}
input[type=text],input[type=date],input[type=search],select{width:100%;background:var(--bg);color:var(--tx);border:1px solid var(--bd);border-radius:8px;padding:8px 10px;font-size:13px;min-width:0}
input[type=range]{width:100%;accent-color:var(--acc)}
.chips{display:flex;gap:6px;flex-wrap:wrap;margin-top:6px}
.chip{border:1px solid var(--bd);background:var(--card2);color:var(--tx);border-radius:999px;padding:5px 10px;font-size:12px;cursor:pointer;user-select:none;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.chip.on{background:var(--ok);color:#052016;border-color:var(--ok);font-weight:700}
.chip.excl{background:var(--bad);color:#2a0606;border-color:var(--bad);font-weight:700}
.chip.acc{background:var(--acc);color:#06121c;border-color:var(--acc);font-weight:700}
.btn{border:1px solid var(--bd);background:var(--card2);color:var(--tx);border-radius:8px;padding:8px 12px;font-size:13px;font-weight:600;cursor:pointer;white-space:nowrap}
.btn.acc{background:var(--acc);color:#06121c;border-color:var(--acc)}
.btn.ok{background:var(--ok);color:#052016;border-color:var(--ok)}
.btn.bad{background:transparent;color:var(--bad);border-color:var(--bad)}
.btn.xs{padding:4px 8px;font-size:11px}
.bar{display:flex;gap:8px;align-items:center;justify-content:space-between;flex-wrap:wrap;margin-top:10px}
.meta{font-size:12px;color:var(--mut)}
.pill-bar{display:flex;gap:6px;flex-wrap:wrap;margin:8px 0 0}
.pill{font-size:11px;border-radius:999px;padding:3px 9px;border:1px solid var(--bd);background:var(--card2);color:var(--tx)}
.pill.ok{border-color:var(--ok);color:var(--ok)}
.pill.bad{border-color:var(--bad);color:var(--bad)}
.pill.acc{border-color:var(--acc);color:var(--acc)}
.pill.purp{border-color:var(--purp);color:var(--purp)}
.results{display:grid;grid-template-columns:repeat(auto-fill,minmax(155px,1fr));gap:10px}
.card{background:var(--card);border:1px solid var(--bd);border-radius:10px;overflow:hidden;display:flex;flex-direction:column}
.card-img-wrap{position:relative}
.card img{width:100%;aspect-ratio:1/1;object-fit:cover;background:#080b10;cursor:pointer;display:block}
.sim-btn{position:absolute;right:6px;bottom:6px;background:rgba(13,17,23,.82);color:var(--tx);border:1px solid var(--bd);border-radius:6px;padding:2px 6px;font-size:10px;font-weight:600;cursor:pointer}
.sim-btn:hover{border-color:var(--acc);color:var(--acc)}
.card-b{padding:8px;display:flex;flex-direction:column;gap:4px}
.card-top{display:flex;justify-content:space-between;align-items:center;gap:4px}
.card-date{font-size:11px;color:var(--acc);font-weight:700}
.card-place{font-size:10px;color:var(--mut);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.card-tags{display:flex;gap:4px;flex-wrap:wrap}
.tag{font-size:10px;background:var(--card2);border:1px solid var(--bd);border-radius:6px;padding:1px 6px;color:var(--tx)}
.tag.p{border-color:var(--ok);color:var(--ok)}
.tag.fav{border-color:var(--warn);color:var(--warn)}
.ocr-snip{font-size:11px;color:var(--mut);overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;word-break:break-word}
details summary{cursor:pointer;font-size:12px;color:var(--acc);font-weight:600;user-select:none;margin-top:8px}
.cluster-card{background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:10px;margin-bottom:10px}
.crop-strip{display:flex;gap:6px;overflow-x:auto;padding-bottom:6px}
.crop-strip img{width:76px;height:76px;border-radius:10px;object-fit:cover;border:1px solid var(--bd);flex:0 0 auto}
.assign-row{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-top:8px}
.assign-row input{flex:1 1 130px;min-width:120px}
.qr-wrap{display:flex;gap:14px;flex-wrap:wrap;align-items:flex-start}
.qr-wrap img{width:180px;height:180px;border-radius:10px;background:#fff;padding:8px}
.code{font-family:ui-monospace,Consolas,monospace;font-size:12px;background:var(--bg);border:1px solid var(--bd);border-radius:6px;padding:6px 8px;word-break:break-all;white-space:pre-wrap}
.tbl{width:100%;border-collapse:collapse;font-size:12px;margin-top:8px}
.tbl th,.tbl td{border-bottom:1px solid var(--bd);padding:6px;text-align:left;word-break:break-word}
.tbl th{color:var(--mut);font-weight:600}
#lb{position:fixed;inset:0;z-index:50;background:rgba(0,0,0,.94);display:none;align-items:center;justify-content:center;flex-direction:column;padding:12px}
#lb.on{display:flex}
#lb .lb-inner{max-width:96vw;max-height:92vh;display:flex;flex-direction:column;align-items:center;gap:8px;overflow-y:auto}
#lb img{max-width:94vw;max-height:66vh;border-radius:8px;object-fit:contain}
#lb .lb-cap{max-width:92vw;font-size:12px;color:var(--tx);text-align:center}
#lb .lb-ocr{max-width:92vw;max-height:110px;overflow-y:auto;background:var(--card);border:1px solid var(--bd);border-radius:8px;padding:6px 10px;font-size:11px;color:var(--mut);white-space:pre-wrap;word-break:break-word}
#lb .lb-acts{display:flex;gap:8px;flex-wrap:wrap;justify-content:center}
#toast{position:fixed;bottom:14px;left:50%;transform:translateX(-50%);background:#1f2937;color:#fff;border:1px solid var(--acc);border-radius:10px;padding:8px 14px;font-size:13px;z-index:60;display:none}
</style>
</head>
<body>
<header>
  <div class="hdr-row">
    <div class="brand">📷 Photo Vault <span class="meta" style="font-weight:400">Strict Local AI</span></div>
    <div class="kpis" id="kpiBar">Loading…</div>
  </div>
  <div class="tabs">
    <button class="tab on" data-tab="search">🔍 Strict Search</button>
    <button class="tab" data-tab="people">👤 People &amp; Faces</button>
    <button class="tab" data-tab="sync">📱 Pixel Syncthing</button>
  </div>
</header>

<main>
  <section class="panel on" id="tab-search">
    <div class="box">
      <div class="smart-row">
        <input id="fSmart" type="search" placeholder='Smart strict query: "Jenna and Avenleigh at the beach 2024", "receipt for cabinets from Woodhaven", "house framing Manasquan"'>
        <button class="btn acc" id="btnSearch" type="button">Search Strictly</button>
        <button class="btn" id="btnClear" type="button">Clear</button>
      </div>
      <div class="pill-bar" id="activePills"></div>

      <div style="margin-top:10px">
        <div class="meta">People Filter (tap once = <strong style="color:var(--ok)">Must Include AND</strong>, tap twice = <strong style="color:var(--bad)">Exclude NOT</strong>):</div>
        <div class="chips" id="peopleChips"><span class="meta">Loading named people…</span></div>
      </div>

      <div id="placesRow" style="margin-top:8px;display:none">
        <div class="meta">Top Places (Offline GPS):</div>
        <div class="chips" id="placeChips"></div>
      </div>

      <details id="advDrawer">
        <summary>Precision Filters (Visual, Exact OCR, Place, Date, Media Kind, Strictness)</summary>
        <div class="grid-form">
          <label>Visual Scene (SigLIP)
            <input id="fVisual" type="search" placeholder="house framing, at the beach…">
          </label>
          <label>Exact Printed Text / Album
            <input id="fOcr" type="search" placeholder="woodhaven cabinets">
          </label>
          <label>Place / Town
            <input id="fPlace" type="search" placeholder="Manasquan, NJ">
          </label>
          <label>Media Type
            <select id="fKind">
              <option value="">All Media</option>
              <option value="hide_screenshots">Hide Screenshots</option>
              <option value="photo">Camera Photos Only</option>
              <option value="document">Docs &amp; Receipts Only</option>
              <option value="screenshot">Screenshots Only</option>
            </select>
          </label>
          <label>From Date
            <input id="fSince" type="date">
          </label>
          <label>To Date
            <input id="fUntil" type="date">
          </label>
          <label>Sort Order
            <select id="fSort">
              <option value="relevance">Best Visual Match</option>
              <option value="newest">Newest First</option>
              <option value="oldest">Oldest First</option>
            </select>
          </label>
          <label>Visual Floor: <strong id="minVisVal">0.08</strong>
            <input id="fMinVis" type="range" min="0.02" max="0.22" step="0.01" value="0.08">
          </label>
        </div>
        <div class="bar">
          <label style="flex-direction:row;align-items:center;gap:6px;cursor:pointer">
            <input id="fFav" type="checkbox"> <span>★ Google Favorites Only</span>
          </label>
          <button class="btn acc xs" id="btnApplyAdv" type="button">Apply Filters</button>
        </div>
      </details>
    </div>

    <div class="bar" style="margin:0 0 8px">
      <div class="meta" id="resMeta"></div>
      <div style="display:flex;gap:6px;flex-wrap:wrap">
        <button class="btn xs" id="btnOcrHint" type="button" style="display:none;border-color:var(--purp);color:var(--purp)"></button>
        <button class="btn xs" id="btnExitSimilar" type="button" style="display:none">← Back to Search</button>
      </div>
    </div>
    <div class="results" id="resGrid"></div>
    <div id="loadMoreWrap" style="display:none;text-align:center;margin:14px 0">
      <button class="btn acc" id="btnLoadMore" type="button">Load More</button>
    </div>
  </section>

  <section class="panel" id="tab-people">
    <div class="box">
      <div style="font-weight:700;margin-bottom:4px">People Roster (Google Takeout Import + Local InsightFace)</div>
      <div class="meta">Google Photos' learned people tags are imported automatically and used to auto-train local InsightFace with 2-year age-bucket sub-centroids for future Pixel photos. Any remaining unnamed recurring clusters appear below.</div>
      <div class="chips" id="namedSummary" style="margin-top:8px"></div>
    </div>
    <div id="clusterList"><div class="meta">Loading face clusters…</div></div>
  </section>

  <section class="panel" id="tab-sync">
    <div class="box">
      <div style="font-weight:700;margin-bottom:8px">Pair Pixel Syncthing-Fork → OptiPlex (Zero DriveSync)</div>
      <div class="qr-wrap">
        <img src="/api/photo-vault/syncthing-qr.png" alt="OptiPlex Syncthing QR">
        <div style="flex:1 1 200px;min-width:190px;display:flex;flex-direction:column;gap:8px">
          <div class="meta">OptiPlex Device ID (scan QR in Syncthing-Fork → Add Device):</div>
          <div class="code" id="stDevId">Loading…</div>
          <div class="meta">Device Addresses (direct LAN + Tailscale):</div>
          <div class="code">tcp://192.168.1.152:22000, quic://192.168.1.152:22000, tcp://100.77.163.101:22000</div>
        </div>
      </div>
      <table class="tbl">
        <thead><tr><th>Folder ID</th><th>Pixel Folder</th><th>OptiPlex &amp; Drive Destination</th></tr></thead>
        <tbody>
          <tr><td><code>pixel-dcim</code></td><td><code>/DCIM</code> (Send Only)</td><td><code>DCIM Backup</code> + <code>PhotoArchive</code></td></tr>
          <tr><td><code>pixel-pictures</code></td><td><code>/Pictures</code> (Send Only)</td><td><code>Screenshot / Messages Backup</code> + <code>PhotoArchive</code></td></tr>
          <tr><td><code>pixel-movies</code></td><td><code>/Movies</code> (Send Only)</td><td><code>Phone Movies Backup</code></td></tr>
          <tr><td><code>pixel-download-media</code></td><td><code>/Download</code> (Full, Send Only)</td><td><code>Phone Downloads Backup</code> (PDFs/docs/media) + stills → <code>PhotoArchive</code></td></tr>
          <tr><td><code>pixel-timeline</code></td><td><code>/Download/TimelineSync</code> (Send Only)</td><td><code>Timeline Backup</code></td></tr>
          <tr><td><code>pixel-armoryfit</code></td><td><code>/Documents/ArmoryFit Backup</code> (Send &amp; Recv)</td><td><code>ArmoryFit Backup</code> (JSON 2-way)</td></tr>
        </tbody>
      </table>
      <div style="margin-top:10px">
        <div class="meta" style="margin-bottom:4px">Recommended Pixel <code>.stignore</code> for <code>pixel-download-media</code> (<code>/Download</code>):</div>
        <div class="code">/TimelineSync
(?i)*.crdownload
(?i)*.tmp
(?i)*.part
(?i)*.download
.pending-*</div>
      </div>
    </div>
  </section>
</main>

<div id="lb">
  <div class="lb-inner" id="lbInner">
    <img id="lbImg" src="" alt="Full resolution preview">
    <div class="lb-cap" id="lbCap"></div>
    <div class="lb-ocr" id="lbOcr" style="display:none"></div>
    <div class="lb-acts">
      <button class="btn acc xs" id="lbSimilar" type="button">Find Visually Similar</button>
      <a class="btn xs" id="lbMaps" target="_blank" rel="noopener" style="display:none;text-decoration:none">Open GPS in Maps</a>
      <button class="btn xs" id="lbClose" type="button">Close</button>
    </div>
  </div>
</div>
<div id="toast"></div>

<script>
const $ = (s, r=document) => r.querySelector(s);
let INCLUDE_PEOPLE = new Set();
let EXCLUDE_PEOPLE = new Set();
let NAMED_PEOPLE = [];
let TOP_PLACES = [];
let SELECTED_PLACE = '';
let CURRENT_LB_SHA = '';
let LAST_ITEMS = [];
let NEXT_OFFSET = 0;
let TOTAL_MATCHING = 0;
let LAST_HARD_POOL = 0;
let SEARCH_SEQ = 0;
let SEARCH_ABORT = null;
let OCR_HINT_QUERY = '';

function toast(msg){
  const t = $('#toast'); t.textContent = msg; t.style.display = 'block';
  clearTimeout(window._tt); window._tt = setTimeout(() => t.style.display = 'none', 2600);
}
function esc(s){ return String(s ?? '').replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m])); }
function mediaUrl(relPath, qs=''){
  const enc = String(relPath || '').split('/').map(seg => encodeURIComponent(seg)).join('/');
  return `/api/photo-vault/media/${enc}${qs}`;
}

document.querySelectorAll('.tab').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('.tab').forEach(b => b.classList.remove('on'));
    document.querySelectorAll('.panel').forEach(p => p.classList.remove('on'));
    btn.classList.add('on');
    $('#tab-' + btn.dataset.tab).classList.add('on');
    if (btn.dataset.tab === 'people') loadClusters();
  });
});

$('#fMinVis').addEventListener('input', () => { $('#minVisVal').textContent = Number($('#fMinVis').value).toFixed(2); });
$('#lb').addEventListener('click', e => { if (e.target === $('#lb')) $('#lb').classList.remove('on'); });
$('#lbClose').addEventListener('click', () => $('#lb').classList.remove('on'));
document.addEventListener('keydown', e => { if (e.key === 'Escape') $('#lb').classList.remove('on'); });

async function loadSummary(){
  const d = await (await fetch('/api/photo-vault/summary')).json();
  const ls = d.live_status || {};
  let livePill = '';
  if (ls.layer && ls.layer !== 'complete' && ls.total){
    const pct = Math.min(100, Math.round((Number(ls.done||0) * 100) / Math.max(1, Number(ls.total||1))));
    livePill = `<span class="kpi live">Indexing ${esc(ls.layer)}: ${pct}%${ls.eta_min ? ' · ' + ls.eta_min + 'm' : ''}</span>`;
  }
  $('#kpiBar').innerHTML = `
    ${livePill}
    <span class="kpi">Photos: ${Number(d.total_photos||0).toLocaleString()}</span>
    <span class="kpi">People: ${Number((d.named_people||[]).length)}</span>
    <span class="kpi">Places: ${Number(d.places_indexed||0).toLocaleString()}</span>
    <span class="kpi">SigLIP: ${Number(d.siglip_indexed||0).toLocaleString()}</span>
    <span class="kpi">OCR: ${Number(d.ocr_with_text||0).toLocaleString()}</span>`;
  $('#stDevId').textContent = d.syncthing_device_id || 'Not configured';
  NAMED_PEOPLE = d.named_people || [];
  TOP_PLACES = d.top_places || [];
  renderPeopleChips();
  renderPlaceChips();
}

function renderPeopleChips(){
  const box = $('#peopleChips');
  if (!NAMED_PEOPLE.length){
    box.innerHTML = '<span class="meta">No named people yet — import Google Takeout people or name clusters in 👤 People &amp; Faces.</span>';
    return;
  }
  box.innerHTML = NAMED_PEOPLE.slice(0, 24).map(p => {
    const inc = INCLUDE_PEOPLE.has(p.name);
    const exc = EXCLUDE_PEOPLE.has(p.name);
    const cls = inc ? 'on' : (exc ? 'excl' : '');
    const pref = inc ? '✓ ' : (exc ? '✕ ' : '');
    return `<button type="button" class="chip ${cls}" data-p="${esc(p.name)}">${pref}${esc(p.name)} (${p.photos})</button>`;
  }).join('');
  box.querySelectorAll('[data-p]').forEach(el => {
    el.addEventListener('click', () => {
      const n = el.dataset.p;
      if (!INCLUDE_PEOPLE.has(n) && !EXCLUDE_PEOPLE.has(n)){
        INCLUDE_PEOPLE.add(n);
      } else if (INCLUDE_PEOPLE.has(n)){
        INCLUDE_PEOPLE.delete(n); EXCLUDE_PEOPLE.add(n);
      } else {
        EXCLUDE_PEOPLE.delete(n);
      }
      renderPeopleChips();
      runSearch();
    });
  });
}

function renderPlaceChips(){
  const row = $('#placesRow');
  const box = $('#placeChips');
  if (!TOP_PLACES.length){ row.style.display = 'none'; return; }
  row.style.display = 'block';
  box.innerHTML = TOP_PLACES.slice(0, 12).map(pl => {
    const on = SELECTED_PLACE.toLowerCase() === String(pl.place_city || pl.place_name).toLowerCase();
    return `<button type="button" class="chip ${on?'acc':''}" data-pl="${esc(pl.place_city || pl.place_name)}">📍 ${esc(pl.place_name)} (${pl.photos})</button>`;
  }).join('');
  box.querySelectorAll('[data-pl]').forEach(el => {
    el.addEventListener('click', () => {
      const val = el.dataset.pl;
      SELECTED_PLACE = (SELECTED_PLACE.toLowerCase() === val.toLowerCase()) ? '' : val;
      $('#fPlace').value = SELECTED_PLACE;
      renderPlaceChips();
      runSearch();
    });
  });
}

function renderActivePills(eff){
  const bar = $('#activePills');
  if (!eff){ bar.innerHTML = ''; return; }
  const pills = [];
  (eff.people || []).forEach(n => pills.push(`<span class="pill ok">✓ Person: ${esc(n)}</span>`));
  (eff.exclude_people || []).forEach(n => pills.push(`<span class="pill bad">✕ Exclude: ${esc(n)}</span>`));
  if (eff.place) pills.push(`<span class="pill acc">📍 Place: ${esc(eff.place)}</span>`);
  if (eff.ocr) pills.push(`<span class="pill purp">🔤 Text: ${esc(eff.ocr)}</span>`);
  if (eff.visual) pills.push(`<span class="pill acc">🎨 Visual ≥ ${Number(eff.min_visual||0.08).toFixed(2)}: ${esc(eff.visual)}</span>`);
  if (eff.since || eff.until) pills.push(`<span class="pill">📅 ${esc(eff.since||'…')} → ${esc(eff.until||'…')}</span>`);
  if (eff.media_kind) pills.push(`<span class="pill">Type: ${esc(eff.media_kind)}</span>`);
  else if (eff.hide_screenshots) pills.push(`<span class="pill">Hide Screenshots</span>`);
  if (eff.favorited_only) pills.push(`<span class="pill">★ Favorites</span>`);
  bar.innerHTML = pills.join('');
}

function _cardHtml(it, idx){
  const src = mediaUrl(it.rel_path, '?w=420');
  const ppl = (it.people || []).map(n => `<span class="tag p">${esc(n)}</span>`).join('');
  const vtag = it.visual_score != null ? `<span class="tag">vis ${Number(it.visual_score).toFixed(2)}</span>` : '';
  const ftag = it.favorited ? `<span class="tag fav">★</span>` : '';
  const pl = it.place_name ? `<div class="card-place">📍 ${esc(it.place_name)}</div>` : '';
  const ocr = it.ocr_text ? `<div class="ocr-snip">${esc(it.ocr_text.slice(0,120))}</div>` : '';
  const canSim = it.siglip_idx != null && it.siglip_idx >= 0;
  return `<div class="card">
    <div class="card-img-wrap">
      <img loading="lazy" src="${src}" data-idx="${idx}" alt="${esc(it.orig_name)}">
      ${canSim ? `<button type="button" class="sim-btn" data-sim="${esc(it.sha256)}">Similar</button>` : ''}
    </div>
    <div class="card-b">
      <div class="card-top"><div class="card-date">${esc(it.local_date)}</div>${pl}</div>
      <div class="card-tags">${ftag}${ppl}${vtag}</div>
      ${ocr}
    </div>
  </div>`;
}

function _bindCardEvents(container){
  container.querySelectorAll('img[data-idx]').forEach(img => {
    if (img.dataset.bound) return;
    img.dataset.bound = '1';
    img.addEventListener('click', () => openLightbox(LAST_ITEMS[Number(img.dataset.idx)]));
  });
  container.querySelectorAll('[data-sim]').forEach(btn => {
    if (btn.dataset.bound) return;
    btn.dataset.bound = '1';
    btn.addEventListener('click', e => { e.stopPropagation(); runSimilar(btn.dataset.sim); });
  });
}

function renderCards(items, append=false){
  const grid = $('#resGrid');
  if (append){
    const startIdx = LAST_ITEMS.length;
    LAST_ITEMS = LAST_ITEMS.concat(items || []);
    if (items && items.length){
      grid.insertAdjacentHTML('beforeend', items.map((it, i) => _cardHtml(it, startIdx + i)).join(''));
    }
  } else {
    LAST_ITEMS = items || [];
    grid.innerHTML = LAST_ITEMS.map((it, idx) => _cardHtml(it, idx)).join('')
      || '<div class="meta">0 matches under these strict constraints (no loose filler padded).</div>';
  }
  _bindCardEvents(grid);
}

function openLightbox(it){
  if (!it) return;
  CURRENT_LB_SHA = it.sha256;
  $('#lbImg').src = mediaUrl(it.rel_path);
  const parts = [it.local_date, it.place_name, it.album_name ? ('Album: ' + it.album_name) : '', (it.people||[]).join(', '), it.orig_name].filter(Boolean);
  $('#lbCap').textContent = parts.join(' · ');
  if (it.ocr_text){
    $('#lbOcr').textContent = it.ocr_text;
    $('#lbOcr').style.display = 'block';
  } else {
    $('#lbOcr').style.display = 'none';
  }
  if (it.lat != null && it.lon != null){
    $('#lbMaps').href = `https://www.google.com/maps?q=${encodeURIComponent(it.lat + ',' + it.lon)}`;
    $('#lbMaps').style.display = 'inline-block';
  } else {
    $('#lbMaps').style.display = 'none';
  }
  $('#lbSimilar').style.display = (it.siglip_idx != null && it.siglip_idx >= 0) ? 'inline-block' : 'none';
  $('#lb').classList.add('on');
}

$('#lbSimilar').addEventListener('click', () => {
  $('#lb').classList.remove('on');
  if (CURRENT_LB_SHA) runSimilar(CURRENT_LB_SHA);
});

async function runSimilar(sha){
  $('#resMeta').textContent = 'Finding visually similar photos…';
  $('#btnExitSimilar').style.display = 'inline-block';
  $('#btnOcrHint').style.display = 'none';
  $('#loadMoreWrap').style.display = 'none';
  const d = await (await fetch(`/api/photo-vault/similar/${encodeURIComponent(sha)}?limit=60`)).json();
  if (d.error){
    $('#resMeta').textContent = 'Visual similarity unavailable: ' + d.error;
    renderCards([]);
    return;
  }
  $('#resMeta').textContent = `${d.total_matching || d.count} visually similar photo(s) (showing ${d.count})`;
  renderCards(d.items || []);
}

$('#btnExitSimilar').addEventListener('click', () => {
  $('#btnExitSimilar').style.display = 'none';
  runSearch();
});

$('#btnOcrHint').addEventListener('click', () => {
  if (!OCR_HINT_QUERY) return;
  $('#fSmart').value = '';
  $('#fVisual').value = '';
  $('#fOcr').value = OCR_HINT_QUERY;
  $('#advDrawer').open = true;
  runSearch(false);
});

$('#btnLoadMore').addEventListener('click', () => runSearch(true));

async function runSearch(append=false){
  $('#btnExitSimilar').style.display = 'none';
  if (!append){
    NEXT_OFFSET = 0;
    $('#btnOcrHint').style.display = 'none';
    $('#loadMoreWrap').style.display = 'none';
  }
  if (SEARCH_ABORT){ try { SEARCH_ABORT.abort(); } catch(_){} }
  SEARCH_ABORT = new AbortController();
  const seq = ++SEARCH_SEQ;

  const kindVal = $('#fKind').value;
  const payload = {
    smart: $('#fSmart').value.trim(),
    people: Array.from(INCLUDE_PEOPLE),
    exclude_people: Array.from(EXCLUDE_PEOPLE),
    ocr: $('#fOcr').value.trim(),
    visual: $('#fVisual').value.trim(),
    place: $('#fPlace').value.trim() || SELECTED_PLACE,
    media_kind: (kindVal === 'photo' || kindVal === 'document' || kindVal === 'screenshot') ? kindVal : '',
    hide_screenshots: kindVal === 'hide_screenshots',
    favorited_only: $('#fFav').checked,
    sort: $('#fSort').value || 'relevance',
    min_visual: Number($('#fMinVis').value || 0.08),
    since: $('#fSince').value,
    until: $('#fUntil').value,
    limit: 60,
    offset: append ? NEXT_OFFSET : 0,
  };
  if (append){
    $('#btnLoadMore').disabled = true;
    $('#btnLoadMore').textContent = 'Loading…';
  } else {
    $('#resMeta').textContent = 'Searching strictly…';
  }
  let d;
  try {
    const resp = await fetch('/api/photo-vault/search', {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload),
      signal: SEARCH_ABORT.signal,
    });
    d = await resp.json();
  } catch (err) {
    if (err && err.name === 'AbortError') return;
    $('#resMeta').textContent = 'Search failed: ' + (err && err.message ? err.message : 'network error');
    $('#btnLoadMore').disabled = false;
    return;
  }
  if (seq !== SEARCH_SEQ) return;

  renderActivePills(d.effective_filters || null);
  if (d.strict_note){
    $('#resMeta').textContent = d.strict_note;
    renderCards([]);
    $('#loadMoreWrap').style.display = 'none';
    return;
  }
  renderCards(d.items || [], append);
  TOTAL_MATCHING = Number(d.total_matching || 0);
  LAST_HARD_POOL = Number(d.hard_pool_count || 0);
  NEXT_OFFSET = Number(d.next_offset || LAST_ITEMS.length);
  const msStr = d.elapsed_ms != null ? ` · ${Math.round(Number(d.elapsed_ms))} ms` : '';
  $('#resMeta').textContent = `${TOTAL_MATCHING.toLocaleString()} exact match(es) (from ${LAST_HARD_POOL.toLocaleString()} hard-filtered photos; showing ${LAST_ITEMS.length.toLocaleString()})${msStr}`;

  if (d.ocr_hint_count && d.ocr_hint_query){
    OCR_HINT_QUERY = d.ocr_hint_query;
    $('#btnOcrHint').textContent = `🔤 Also ${Number(d.ocr_hint_count).toLocaleString()} exact printed-text match(es) → Switch to Text`;
    $('#btnOcrHint').style.display = 'inline-block';
  } else {
    OCR_HINT_QUERY = '';
    $('#btnOcrHint').style.display = 'none';
  }

  const remaining = Math.max(0, TOTAL_MATCHING - LAST_ITEMS.length);
  if (d.has_more && remaining > 0){
    $('#btnLoadMore').disabled = false;
    $('#btnLoadMore').textContent = `Load More (${remaining.toLocaleString()} remaining)`;
    $('#loadMoreWrap').style.display = 'block';
  } else {
    $('#loadMoreWrap').style.display = 'none';
  }
}

$('#btnSearch').addEventListener('click', () => runSearch(false));
$('#btnApplyAdv').addEventListener('click', () => runSearch(false));
$('#btnClear').addEventListener('click', () => {
  $('#fSmart').value = ''; $('#fVisual').value = ''; $('#fOcr').value = ''; $('#fPlace').value = '';
  $('#fSince').value = ''; $('#fUntil').value = ''; $('#fKind').value = ''; $('#fSort').value = 'relevance';
  $('#fFav').checked = false;
  INCLUDE_PEOPLE.clear(); EXCLUDE_PEOPLE.clear(); SELECTED_PLACE = '';
  renderPeopleChips(); renderPlaceChips(); renderActivePills(null); runSearch(false);
});
['#fSmart','#fVisual','#fOcr','#fPlace'].forEach(sel => $(sel).addEventListener('keydown', e => { if (e.key === 'Enter') runSearch(false); }));

async function loadClusters(){
  const d = await (await fetch('/api/photo-vault/clusters')).json();
  NAMED_PEOPLE = d.named_people || [];
  renderPeopleChips();
  $('#namedSummary').innerHTML = NAMED_PEOPLE.map(p =>
    `<button type="button" class="chip on" data-jump="${esc(p.name)}">${esc(p.name)} (${p.photos})</button>`
  ).join('') || '<span class="meta">No named people yet.</span>';
  $('#namedSummary').querySelectorAll('[data-jump]').forEach(btn => {
    btn.addEventListener('click', () => {
      INCLUDE_PEOPLE = new Set([btn.dataset.jump]);
      EXCLUDE_PEOPLE.clear();
      document.querySelector('[data-tab="search"]').click();
      renderPeopleChips();
      runSearch();
    });
  });

  const cl = d.clusters || [];
  if (!cl.length){
    $('#clusterList').innerHTML = '<div class="box meta">No unnamed recurring face clusters waiting right now.</div>';
    return;
  }
  const presets = [...NAMED_PEOPLE.slice(0, 10).map(p => p.name), 'David Froriep', 'Jenna Froriep', 'Avenleigh Froriep', 'Brynn Froriep', 'Hunter Froriep']
    .filter((v,i,a) => a.indexOf(v) === i);
  $('#clusterList').innerHTML = cl.map(c => `
    <div class="cluster-card" data-cid="${c.cluster_id}">
      <div class="meta" style="margin-bottom:6px"><strong>Cluster #${c.cluster_id}</strong> · ${c.face_count} photo(s)</div>
      <div class="crop-strip">${(c.crops||[]).map(cr => `<img loading="lazy" src="${mediaUrl(cr)}">`).join('')}</div>
      <div class="chips">${presets.map(n => `<button type="button" class="chip" data-quick="${esc(n)}">${esc(n)}</button>`).join('')}</div>
      <div class="assign-row">
        <input type="text" placeholder="Type name (or tap chip above)">
        <button type="button" class="btn ok xs" data-act="save">Save</button>
        <button type="button" class="btn bad xs" data-act="ignore">Ignore</button>
      </div>
    </div>
  `).join('');

  $('#clusterList').querySelectorAll('.cluster-card').forEach(card => {
    const cid = Number(card.dataset.cid);
    const inp = $('input', card);
    card.querySelectorAll('[data-quick]').forEach(q => q.addEventListener('click', () => { inp.value = q.dataset.quick; }));
    $('[data-act="save"]', card).addEventListener('click', async () => {
      const nm = inp.value.trim(); if (!nm){ toast('Enter or tap a name first'); return; }
      const r = await (await fetch(`/api/photo-vault/clusters/${cid}/assign`, {
        method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({name:nm})
      })).json();
      if (r.ok){ toast(`Assigned ${r.faces_updated} faces to ${r.name}`); loadSummary(); loadClusters(); }
    });
    $('[data-act="ignore"]', card).addEventListener('click', async () => {
      const r = await (await fetch(`/api/photo-vault/clusters/${cid}/ignore`, {method:'POST'})).json();
      if (r.ok){ toast(`Ignored cluster #${cid}`); loadClusters(); }
    });
  });
}

loadSummary().then(runSearch);
</script>
</body>
</html>
"""


def register_photo_vault_routes(
    app: Flask,
    *,
    archive_root: Path = DEFAULT_ARCHIVE_ROOT,
    syncthing_cfg: Path = SYNCTHING_CONFIG_PATH,
    prewarm: bool = True,
) -> None:
    if prewarm:
        try:
            _, pai = _load_photo_modules()
            pai.warm_siglip_text_async(archive_root)
        except Exception:
            pass

    @app.get("/photo-search")
    def photo_search_page() -> Response:
        return Response(PHOTO_SEARCH_HTML, mimetype="text/html; charset=utf-8")

    @app.get("/api/photo-vault/summary")
    def api_photo_vault_summary() -> Response:
        spa, pai = _load_photo_modules()
        summ = pai.get_ai_summary(archive_root)
        st = spa.get_archive_status(archive_root)
        summ["unpack_status"] = st.get("unpack_status") or {}
        summ["syncthing_device_id"] = _read_syncthing_device_id(syncthing_cfg)
        return jsonify(summ)

    @app.post("/api/photo-vault/search")
    def api_photo_vault_search() -> Response:
        _, pai = _load_photo_modules()
        body = request.get_json(silent=True) or {}
        smart_q = str(body.get("smart") or "").strip()
        parsed = pai.parse_smart_query(archive_root, smart_q) if smart_q else {}

        # Merge explicit UI controls with transparently parsed smart filters (explicit controls take precedence/union)
        people = list(dict.fromkeys([*(parsed.get("people") or []), *(body.get("people") or [])]))
        exclude_people = list(dict.fromkeys([*(parsed.get("exclude_people") or []), *(body.get("exclude_people") or [])]))
        # Never simultaneously include and exclude the same person (explicit exclude wins if clicked)
        excl_low = {p.lower() for p in exclude_people}
        people = [p for p in people if p.lower() not in excl_low]

        ocr = str(body.get("ocr") or "").strip() or str(parsed.get("ocr") or "")
        visual = str(body.get("visual") or "").strip() or str(parsed.get("visual") or "")
        place = str(body.get("place") or "").strip() or str(parsed.get("place") or "")
        media_kind = str(body.get("media_kind") or "").strip() or str(parsed.get("media_kind") or "")
        hide_screenshots = bool(body.get("hide_screenshots")) or bool(parsed.get("hide_screenshots"))
        favorited_only = bool(body.get("favorited_only")) or bool(parsed.get("favorited_only"))
        since = str(body.get("since") or "").strip() or str(parsed.get("since") or "")
        until = str(body.get("until") or "").strip() or str(parsed.get("until") or "")
        min_visual = _safe_float(body.get("min_visual"), 0.08, 0.0, 1.0)
        sort_mode = str(body.get("sort") or "relevance")
        limit = _safe_int(body.get("limit"), 60, 1, 120)
        offset = _safe_int(body.get("offset"), 0, 0, 500_000)

        res = pai.hard_constraint_search(
            archive_root,
            people=people,
            exclude_people=exclude_people,
            ocr=ocr,
            visual=visual,
            min_visual=min_visual,
            place=place,
            media_kind=media_kind,
            hide_screenshots=hide_screenshots,
            favorited_only=favorited_only,
            sort=sort_mode,
            date=str(body.get("date") or ""),
            since=since,
            until=until,
            filename=str(body.get("filename") or ""),
            limit=limit,
            offset=offset,
        )
        res["effective_filters"] = {
            "people": res.get("resolved_people") or people,
            "exclude_people": exclude_people,
            "ocr": ocr,
            "visual": visual,
            "min_visual": min_visual,
            "place": place,
            "media_kind": media_kind,
            "hide_screenshots": hide_screenshots,
            "favorited_only": favorited_only,
            "since": since,
            "until": until,
            "sort": sort_mode,
        }
        if parsed:
            res["parsed"] = parsed
        return jsonify(res)

    @app.get("/api/photo-vault/similar/<sha256>")
    def api_photo_vault_similar(sha256: str) -> Response:
        _, pai = _load_photo_modules()
        limit = min(120, max(1, request.args.get("limit", default=40, type=int)))
        min_sim = max(0.20, min(0.99, request.args.get("min_sim", default=0.55, type=float)))
        return jsonify(pai.find_similar_photos(archive_root, sha256, limit=limit, min_sim=min_sim))

    @app.get("/api/photo-vault/clusters")
    def api_photo_vault_clusters() -> Response:
        _, pai = _load_photo_modules()
        conn = pai.open_ai_db(archive_root)
        rows = conn.execute(
            """
            SELECT cluster_id, COUNT(*) AS face_count
            FROM faces
            WHERE person_id IS NULL AND cluster_id IS NOT NULL
            GROUP BY cluster_id
            HAVING COUNT(*) >= 2
            ORDER BY face_count DESC
            LIMIT 40
            """
        ).fetchall()
        clusters: list[dict[str, Any]] = []
        for r in rows:
            cid = int(r["cluster_id"])
            crops = [
                str(cr["crop_rel"])
                for cr in conn.execute(
                    "SELECT crop_rel FROM faces WHERE cluster_id=? AND crop_rel IS NOT NULL ORDER BY det_score DESC LIMIT 6",
                    (cid,),
                ).fetchall()
            ]
            clusters.append({"cluster_id": cid, "face_count": int(r["face_count"]), "crops": crops})
        named = [
            dict(r)
            for r in conn.execute(
                """
                SELECT p.person_id, p.name, COUNT(DISTINCT u.sha256) AS photos
                FROM people p
                LEFT JOIN (
                    SELECT sha256, person_id FROM faces WHERE person_id IS NOT NULL
                    UNION
                    SELECT sha256, person_id FROM photo_people
                ) u ON u.person_id = p.person_id
                WHERE p.ignored = 0
                GROUP BY p.person_id
                HAVING photos > 0
                ORDER BY photos DESC, p.name ASC
                """
            ).fetchall()
        ]
        conn.close()
        return jsonify({"clusters": clusters, "named_people": named})

    @app.post("/api/photo-vault/clusters/<int:cluster_id>/assign")
    def api_photo_vault_assign(cluster_id: int) -> Response:
        _, pai = _load_photo_modules()
        body = request.get_json(silent=True) or {}
        res = pai.assign_cluster_to_person(archive_root, cluster_id, str(body.get("name") or ""))
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.post("/api/photo-vault/clusters/<int:cluster_id>/ignore")
    def api_photo_vault_ignore(cluster_id: int) -> Response:
        _, pai = _load_photo_modules()
        return jsonify(pai.ignore_cluster(archive_root, cluster_id))

    @app.get("/api/photo-vault/media/<path:rel_path>")
    def api_photo_vault_media(rel_path: str) -> Response:
        base = archive_root.resolve()
        target = (base / rel_path).resolve()
        try:
            rel_norm = target.relative_to(base)
        except ValueError:
            abort(404)
        # Strict allowlist: NEVER serve SQLite DBs, JSON status/shas, .npy embeddings, ONNX models, or hidden dotfiles (except .face_crops/*)
        suf = target.suffix.lower()
        if suf not in _SERVABLE_MEDIA_EXTS:
            abort(404)
        parts = rel_norm.parts
        if any(pt.startswith(".") and not (i == 0 and pt == ".face_crops") for i, pt in enumerate(parts)):
            abort(404)
        if not target.exists() or not target.is_file():
            abort(404)
        w_req = request.args.get("w", type=int)
        is_heic = suf in (".heic", ".heif") and _HEIF_READY
        if (w_req and 64 <= w_req <= 1200 and suf in (".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif")) or is_heic:
            try:
                from PIL import Image, ImageOps

                with Image.open(target) as im:
                    im = ImageOps.exif_transpose(im)
                    if im.mode != "RGB":
                        im = im.convert("RGB")
                    if w_req and 64 <= w_req <= 1200:
                        im.thumbnail((w_req, w_req), Image.Resampling.BILINEAR)
                    elif max(im.size) > 2200:
                        im.thumbnail((2200, 2200), Image.Resampling.BILINEAR)
                    buf = io.BytesIO()
                    im.save(buf, format="JPEG", quality=84)
                    buf.seek(0)
                    return send_file(buf, mimetype="image/jpeg", max_age=86400)
            except Exception:
                pass
        return send_file(target, max_age=86400)

    @app.get("/api/photo-vault/syncthing-qr.png")
    def api_syncthing_qr() -> Response:
        dev_id = _read_syncthing_device_id(syncthing_cfg)
        if not dev_id:
            abort(404)
        import qrcode  # type: ignore

        img = qrcode.make(dev_id)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        buf.seek(0)
        return send_file(buf, mimetype="image/png", max_age=3600)
