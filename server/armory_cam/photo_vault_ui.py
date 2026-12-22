"""Local Photo Vault Strict Search, Interactive Map, Friendly Places, People & Ask AI UI (`/photo-search`).

Registered on `ArmoryCamDVR` (`http://192.168.1.152:8766/photo-search`) with zero Docker/DB servers.
Queries `S:\\PhotoArchive\\photo_index.sqlite` + `photo_ai.sqlite` + `siglip_embeddings.npy` via `photo_ai_index.py`.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from flask import Flask, Response, abort, jsonify, request, send_file

SKILL_SCRIPTS_DIR = Path(r"C:\Users\davef\.gemini\config\skills\pixel-media-grabber\scripts")
DEFAULT_ARCHIVE_ROOT = Path(r"S:\PhotoArchive")
DEFAULT_SECRETS_PATH = Path(r"S:\ArmoryCam\tts_secrets.json")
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
    import photo_places as ppl  # type: ignore
    import sync_photo_archive as spa  # type: ignore

    return spa, pai, ppl


def _load_gemini_key(secrets_path: Path = DEFAULT_SECRETS_PATH) -> str:
    if secrets_path.exists():
        try:
            d = json.loads(secrets_path.read_text(encoding="utf-8"))
            k = str(d.get("geminiKey") or "").strip()
            if k:
                return k
        except Exception:
            pass
    return str(os.environ.get("GEMINI_API_KEY") or "").strip()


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
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" crossorigin="">
<link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.css" crossorigin="">
<link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.Default.css" crossorigin="">
<style>
:root{
  --bg:#0d1117;--card:#161b22;--card2:#1c2330;--bd:#2a3342;--tx:#e6edf3;--mut:#8b949e;
  --acc:#38bdf8;--ok:#34d399;--warn:#f59e0b;--bad:#f87171;--purp:#a78bfa;
}
*{box-sizing:border-box}
html,body{margin:0;padding:0;background:var(--bg);color:var(--tx);font:14px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;overflow-x:hidden}
header{position:sticky;top:0;z-index:25;background:rgba(13,17,23,.96);backdrop-filter:blur(8px);border-bottom:1px solid var(--bd);padding:10px 12px}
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
.grid-form{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:8px;margin-top:10px}
label{display:flex;flex-direction:column;gap:4px;font-size:11px;color:var(--mut);font-weight:600}
input[type=text],input[type=date],input[type=search],input[type=number],select{width:100%;background:var(--bg);color:var(--tx);border:1px solid var(--bd);border-radius:8px;padding:8px 10px;font-size:13px;min-width:0}
input[type=range]{width:100%;accent-color:var(--acc)}
.chips{display:flex;gap:6px;flex-wrap:wrap;margin-top:6px}
.chip{border:1px solid var(--bd);background:var(--card2);color:var(--tx);border-radius:999px;padding:5px 10px;font-size:12px;cursor:pointer;user-select:none;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.chip.on{background:var(--ok);color:#052016;border-color:var(--ok);font-weight:700}
.chip.excl{background:var(--bad);color:#2a0606;border-color:var(--bad);font-weight:700}
.chip.acc{background:var(--acc);color:#06121c;border-color:var(--acc);font-weight:700}
.btn{border:1px solid var(--bd);background:var(--card2);color:var(--tx);border-radius:8px;padding:8px 12px;font-size:13px;font-weight:600;cursor:pointer;white-space:nowrap}
.btn.acc{background:var(--acc);color:#06121c;border-color:var(--acc)}
.btn.ok{background:var(--ok);color:#052016;border-color:var(--ok)}
.btn.purp{background:var(--purp);color:#14092a;border-color:var(--purp)}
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

/* Sticky sub-view Back Banner (Similar / Burst Stack) */
#subViewBanner{
  position:sticky;top:86px;z-index:20;display:none;align-items:center;justify-content:space-between;
  gap:8px;flex-wrap:wrap;background:rgba(22,27,34,.97);backdrop-filter:blur(8px);
  border:1px solid var(--acc);border-radius:10px;padding:8px 10px;margin-bottom:10px;
  box-shadow:0 6px 20px rgba(0,0,0,.45);
}
#subViewBanner.on{display:flex}
.sv-left{display:flex;align-items:center;gap:8px;min-width:0;flex:1 1 180px}
.sv-thumb{width:38px;height:38px;border-radius:6px;object-fit:cover;border:1px solid var(--bd);flex:0 0 auto;display:none}
.sv-title{font-size:12px;font-weight:700;color:var(--tx);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sv-acts{display:flex;gap:6px;flex-wrap:wrap}

/* Ask AI inline card */
#askAiBox{display:none;background:var(--card);border:1px solid var(--purp);border-radius:12px;padding:12px;margin-bottom:12px}
#askAiBox.on{display:block}
.ask-row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.ask-row input{flex:1 1 200px;min-width:0}
#askAiAns{margin-top:10px;font-size:13px;line-height:1.5;white-space:pre-wrap;word-break:break-word;background:var(--bg);border:1px solid var(--bd);border-radius:8px;padding:10px;display:none}
#askAiRefs{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}

.results{display:grid;grid-template-columns:repeat(auto-fill,minmax(155px,1fr));gap:10px}
.card{background:var(--card);border:1px solid var(--bd);border-radius:10px;overflow:hidden;display:flex;flex-direction:column}
.card-img-wrap{position:relative}
.card img{width:100%;aspect-ratio:1/1;object-fit:cover;background:#080b10;cursor:pointer;display:block}
.sim-btn{position:absolute;right:6px;bottom:6px;background:rgba(13,17,23,.86);color:var(--tx);border:1px solid var(--bd);border-radius:6px;padding:2px 6px;font-size:10px;font-weight:600;cursor:pointer}
.sim-btn:hover{border-color:var(--acc);color:var(--acc)}
.burst-btn{position:absolute;left:6px;bottom:6px;background:rgba(167,139,250,.92);color:#14092a;border:none;border-radius:6px;padding:2px 6px;font-size:10px;font-weight:700;cursor:pointer}
.card-b{padding:8px;display:flex;flex-direction:column;gap:4px}
.card-top{display:flex;justify-content:space-between;align-items:center;gap:4px}
.card-date{font-size:11px;color:var(--acc);font-weight:700;white-space:nowrap}
.card-place{font-size:10px;color:var(--mut);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:65%}
.card-tags{display:flex;gap:4px;flex-wrap:wrap}
.tag{font-size:10px;background:var(--card2);border:1px solid var(--bd);border-radius:6px;padding:1px 6px;color:var(--tx)}
.tag.p{border-color:var(--ok);color:var(--ok)}
.tag.fav{border-color:var(--warn);color:var(--warn)}
.ocr-snip{font-size:11px;color:var(--mut);overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;word-break:break-word}
.filter-drawers{display:flex;gap:8px 14px;flex-wrap:wrap;margin-top:8px}
.filter-drawers details{flex:0 1 auto}
.filter-drawers details[open]{flex:1 1 100%}
.filter-drawers summary{margin-top:0;display:inline-flex;align-items:center;gap:4px;padding:4px 9px;border:1px solid var(--bd);border-radius:999px;background:var(--card2);color:var(--tx);font-size:12px;list-style:none}
.filter-drawers summary::-webkit-details-marker{display:none}
.filter-drawers details[open] > summary{border-color:var(--acc);color:var(--acc);margin-bottom:6px}
.sort-sel{width:auto;padding:4px 8px;font-size:12px;border-radius:8px;background:var(--card2);border:1px solid var(--bd);color:var(--tx);cursor:pointer;font-weight:600}
.sort-sel.active{border-color:var(--acc);color:var(--acc)}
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

/* Map Tab */
#vaultMap{width:100%;height:62vh;min-height:360px;border-radius:10px;border:1px solid var(--bd);background:#0b1220}
.leaflet-popup-content{margin:8px 10px;color:#111}
.mp-pop{display:flex;flex-direction:column;gap:6px;max-width:210px}
.mp-pop img{width:190px;height:130px;object-fit:cover;border-radius:6px;cursor:pointer}

/* Lightbox */
#lb{position:fixed;inset:0;z-index:50;background:rgba(0,0,0,.95);display:none;align-items:center;justify-content:center;flex-direction:column;padding:10px}
#lb.on{display:flex}
#lb .lb-inner{width:100%;max-width:960px;max-height:95vh;display:flex;flex-direction:column;align-items:center;gap:8px;overflow-y:auto;padding:4px}
.lb-stage{position:relative;width:100%;display:flex;align-items:center;justify-content:center}
#lb img{max-width:92vw;max-height:58vh;border-radius:8px;object-fit:contain;user-select:none}
.lb-nav{position:absolute;top:50%;transform:translateY(-50%);background:rgba(22,27,34,.82);color:#fff;border:1px solid var(--bd);border-radius:999px;width:40px;height:40px;font-size:20px;font-weight:700;cursor:pointer;display:flex;align-items:center;justify-content:center}
.lb-nav:hover{border-color:var(--acc);color:var(--acc)}
#lbPrev{left:6px}#lbNext{right:6px}
#lb .lb-cap{max-width:92vw;font-size:12px;color:var(--tx);text-align:center;display:flex;gap:6px;flex-wrap:wrap;justify-content:center;align-items:center}
.lb-place-btn{background:rgba(56,189,248,.14);color:var(--acc);border:1px solid rgba(56,189,248,.45);border-radius:999px;padding:2px 9px;font-size:12px;font-weight:600;cursor:pointer;line-height:1.3}
.lb-place-btn:hover{background:rgba(56,189,248,.26);border-color:var(--acc)}
.lb-jump-chip{cursor:pointer;font-family:inherit}
.lb-jump-chip:hover{border-color:var(--acc);color:var(--acc)}
#lb .lb-nearby{display:flex;gap:5px;flex-wrap:wrap;justify-content:center;max-width:92vw}
#lb .lb-ocr{max-width:92vw;max-height:110px;overflow-y:auto;background:var(--card);border:1px solid var(--bd);border-radius:8px;padding:6px 10px;font-size:11px;color:var(--mut);white-space:pre-wrap;word-break:break-word}
#lb .lb-acts{display:flex;gap:6px;flex-wrap:wrap;justify-content:center}
.lb-subpanel{width:100%;max-width:540px;background:var(--card);border:1px solid var(--bd);border-radius:10px;padding:10px;display:none}
.lb-subpanel.on{display:block}
.lb-inline-row{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-top:6px}
.lb-inline-row input{flex:1 1 130px;min-width:110px}
#toast{position:fixed;bottom:14px;left:50%;transform:translateX(-50%);background:#1f2937;color:#fff;border:1px solid var(--acc);border-radius:10px;padding:8px 14px;font-size:13px;z-index:60;display:none}
footer.rev{text-align:center;font-size:11px;color:var(--mut);padding:14px 8px 20px}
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
    <button class="tab" data-tab="map">🗺️ Map</button>
    <button class="tab" data-tab="people">👤 People &amp; Faces</button>
    <button class="tab" data-tab="sync">📱 Pixel Syncthing</button>
  </div>
</header>

<main>
  <section class="panel on" id="tab-search">
    <div class="box">
      <div class="smart-row">
        <input id="fSmart" type="search" placeholder='Try: "Jenna at Target", "Ferguson of Brielle", "receipt from Woodhaven", "last summer without Brynn"'>
        <button class="btn acc" id="btnSearch" type="button">Search</button>
        <button class="btn purp" id="btnToggleAskAi" type="button" title="Ask Gemini Pro about the current filtered results">✨ Ask AI</button>
        <button class="btn" id="btnClear" type="button">Clear</button>
      </div>
      <div class="pill-bar" id="activePills" style="display:none"></div>

      <div class="filter-drawers">
        <details id="peopleDrawer">
          <summary id="peopleDrawerSum">👤 People</summary>
          <div class="meta">1 tap = <strong style="color:var(--ok)">Include AND</strong>, 2 taps = <strong style="color:var(--bad)">Exclude NOT</strong>:</div>
          <div class="chips" id="peopleChips"><span class="meta">Loading named people…</span></div>
        </details>

        <details id="placesDrawer" style="display:none">
          <summary id="placesDrawerSum">📍 Places</summary>
          <div class="chips" id="placeChips"></div>
        </details>

        <details id="advDrawer">
          <summary>⚙️ Filters</summary>
          <div class="grid-form">
            <label>Visual Scene (SigLIP)
              <input id="fVisual" type="search" placeholder="house framing, at the beach…">
            </label>
            <label>Exact Printed Text / Album
              <input id="fOcr" type="search" placeholder="woodhaven cabinets">
            </label>
            <label>Place / Venue / Street
              <input id="fPlace" type="search" placeholder="Home, Ferguson Brielle, Hooper Ave…">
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
            <label>Visual Floor: <strong id="minVisVal">0.08</strong>
              <input id="fMinVis" type="range" min="0.02" max="0.22" step="0.01" value="0.08">
            </label>
          </div>
          <div class="bar">
            <div style="display:flex;gap:14px;flex-wrap:wrap;align-items:center">
              <label style="flex-direction:row;align-items:center;gap:6px;cursor:pointer">
                <input id="fFav" type="checkbox"> <span>★ Favorites Only</span>
              </label>
              <label style="flex-direction:row;align-items:center;gap:6px;cursor:pointer">
                <input id="fCollapseBursts" type="checkbox" checked> <span>Collapse Burst Stacks</span>
              </label>
            </div>
            <button class="btn acc xs" id="btnApplyAdv" type="button">Apply Filters</button>
          </div>
        </details>
      </div>
    </div>

    <div id="askAiBox">
      <div style="font-weight:700;font-size:13px;margin-bottom:6px">✨ Ask AI About Current Shortlist (top 16 visible results)</div>
      <div class="ask-row">
        <input id="fAskQuestion" type="search" placeholder='e.g. "Which photo shows the blue trophy on the left?" or "Total all receipts shown"'>
        <select id="fAskModel" style="width:auto;min-width:130px">
          <option value="pro" selected>Gemini Pro (Best)</option>
          <option value="flash">Gemini Flash (Fast)</option>
        </select>
        <button class="btn purp" id="btnRunAskAi" type="button">Ask</button>
      </div>
      <div id="askAiAns"></div>
      <div id="askAiRefs"></div>
    </div>

    <div id="subViewBanner">
      <div class="sv-left">
        <img id="svThumb" class="sv-thumb" src="" alt="">
        <div class="sv-title" id="svTitle">Similar Photos</div>
      </div>
      <div class="sv-acts">
        <button class="btn acc xs" id="btnSubBack" type="button">← Back</button>
        <button class="btn xs" id="btnSubExit" type="button">Return to Search</button>
      </div>
    </div>

    <div class="bar" style="margin:0 0 8px">
      <div class="meta" id="resMeta"></div>
      <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap">
        <select id="fSort" class="sort-sel" aria-label="Sort results" title="Sort order">
          <option value="relevance">↕ Best Match</option>
          <option value="newest">↓ Newest First</option>
          <option value="oldest">↑ Oldest First</option>
        </select>
        <button class="btn xs" id="btnOcrHint" type="button" style="display:none;border-color:var(--purp);color:var(--purp)"></button>
        <button class="btn xs" id="btnClearNear" type="button" style="display:none;border-color:var(--warn);color:var(--warn)">✕ Clear Map Radius</button>
      </div>
    </div>
    <div class="results" id="resGrid"></div>
    <div id="loadMoreWrap" style="text-align:center;margin:14px 0 4px;display:none">
      <button class="btn acc" id="btnLoadMore" type="button">Load More</button>
    </div>
  </section>

  <section class="panel" id="tab-map">
    <div class="box">
      <div class="bar" style="margin-top:0;margin-bottom:8px">
        <div>
          <div style="font-weight:700">Interactive Photo Map (Respects Active Strict Filters)</div>
          <div class="meta" id="mapMeta">Open the map to load GPS &amp; recovered-GPS pins for your current filters.</div>
        </div>
        <div style="display:flex;gap:6px;flex-wrap:wrap">
          <button class="btn acc xs" id="btnReloadMap" type="button">Refresh Pins</button>
        </div>
      </div>
      <div id="vaultMap"></div>
    </div>
    <div class="box">
      <div style="font-weight:700;margin-bottom:4px">Saved Friendly Places (Custom Geofences)</div>
      <div class="meta" style="margin-bottom:8px">Tip: Open any GPS photo in the Lightbox and tap <strong>📌 Pin Place</strong> to add a friendly address/jobsite in 1 tap.</div>
      <div class="chips" id="savedPlacesList"><span class="meta">Loading…</span></div>
    </div>
  </section>

  <section class="panel" id="tab-people">
    <div class="box">
      <div style="font-weight:700;margin-bottom:4px">People Roster (Google Takeout Import + Local InsightFace)</div>
      <div class="meta">Google Photos' learned people tags are imported automatically and used to auto-train local InsightFace with 2-year age-bucket sub-centroids. Any remaining unnamed recurring clusters appear below.</div>
      <div class="chips" id="namedSummary" style="margin-top:8px"></div>
    </div>
    <div id="clusterList"><div class="meta">Loading face clusters…</div></div>
  </section>

  <section class="panel" id="tab-sync">
    <div class="box">
      <div style="font-weight:700;margin-bottom:8px">Pair Pixel Syncthing-Fork → OptiPlex (Instant Sync, Zero DriveSync)</div>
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
          <tr><td><code>pixel-dcim</code></td><td><code>/DCIM</code> (Send Only)</td><td><code>DCIM Backup</code> + <code>PhotoArchive</code> (~2–5s instant watcher)</td></tr>
          <tr><td><code>pixel-pictures</code></td><td><code>/Pictures</code> (Send Only)</td><td><code>Screenshot / Messages Backup</code> + <code>PhotoArchive</code></td></tr>
          <tr><td><code>pixel-movies</code></td><td><code>/Movies</code> (Send Only)</td><td><code>Phone Movies Backup</code></td></tr>
          <tr><td><code>pixel-download-media</code></td><td><code>/Download</code> (Full, Send Only)</td><td><code>Phone Downloads Backup</code> + stills → <code>PhotoArchive</code></td></tr>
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

<footer class="rev">Photo Vault Rev v2.3 — 2026-12-22 · Local Strict AI Search, Map &amp; Friendly Places</footer>

<div id="lb">
  <div class="lb-inner" id="lbInner">
    <div class="lb-stage" id="lbStage">
      <button type="button" class="lb-nav" id="lbPrev" aria-label="Previous photo">‹</button>
      <img id="lbImg" src="" alt="Full resolution preview">
      <button type="button" class="lb-nav" id="lbNext" aria-label="Next photo">›</button>
    </div>
    <div class="lb-cap" id="lbCap"></div>
    <div class="lb-nearby" id="lbNearby"></div>
    <div class="lb-ocr" id="lbOcr" style="display:none"></div>
    <div class="lb-acts">
      <button class="btn acc xs" id="lbSimilar" type="button">Find Visually Similar</button>
      <button class="btn xs" id="lbBurstBtn" type="button" style="display:none;border-color:var(--purp);color:var(--purp)">View Burst</button>
      <button class="btn xs" id="lbTagPeopleBtn" type="button">👤 Edit People</button>
      <button class="btn xs" id="lbPinPlaceBtn" type="button" style="display:none">📌 Pin Place</button>
      <a class="btn xs" id="lbDownload" download style="text-decoration:none">⬇ Download</a>
      <a class="btn xs" id="lbMaps" target="_blank" rel="noopener" style="display:none;text-decoration:none">🗺 Maps</a>
      <button class="btn xs" id="lbClose" type="button">Close</button>
    </div>

    <div class="lb-subpanel" id="lbPeoplePanel">
      <div class="meta">Tagged People (tap ✕ to remove, or add below):</div>
      <div class="chips" id="lbPeopleChips"></div>
      <div class="lb-inline-row">
        <input id="lbAddPersonInp" type="text" placeholder="Add person name…" list="knownPeopleDatalist">
        <datalist id="knownPeopleDatalist"></datalist>
        <button type="button" class="btn ok xs" id="lbAddPersonBtn">+ Tag</button>
      </div>
    </div>

    <div class="lb-subpanel" id="lbPinPanel">
      <div class="meta">Pin this GPS spot as a permanent Friendly Place (auto re-tags matching photos):</div>
      <div class="lb-inline-row">
        <input id="lbPinName" type="text" placeholder="Friendly name (e.g. Home, 1208 Ocean Jobsite)">
        <input id="lbPinTown" type="text" placeholder="Town (e.g. Toms River, NJ)">
        <input id="lbPinRad" type="number" value="80" min="20" max="2000" step="10" style="max-width:85px" title="Radius (meters)">
        <button type="button" class="btn ok xs" id="lbPinSaveBtn">Save Pin</button>
      </div>
    </div>
  </div>
</div>
<div id="toast"></div>

<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" crossorigin=""></script>
<script src="https://unpkg.com/leaflet.markercluster@1.5.3/dist/leaflet.markercluster.js" crossorigin=""></script>
<script>
const $ = (s, r=document) => r.querySelector(s);
let INCLUDE_PEOPLE = new Set();
let EXCLUDE_PEOPLE = new Set();
let NAMED_PEOPLE = [];
let TOP_PLACES = [];
let SAVED_PLACES = [];
let SELECTED_PLACE = '';
let NEAR_FILTER = null; // { lat, lon, radius_m, label }
let CURRENT_LB_IDX = -1;
let LAST_ITEMS = [];
let LAST_HAS_MORE = false;
let LAST_NEXT_OFFSET = 0;
let LAST_TOTAL = 0;
let LAST_OCR_HINT_Q = '';
let SEARCH_ABORT = null;
let SEARCH_SEQ = 0;

// Real navigation stack for Search -> Similar A -> Similar B -> Burst -> Back!
let VIEW_STACK = [];
let SUB_VIEW = null; // { type: 'similar'|'burst', label, thumbUrl }
let MAP_INST = null;
let MAP_CLUSTER = null;
let MAP_LOADED = false;

function toast(msg){
  const t = $('#toast'); t.textContent = msg; t.style.display = 'block';
  clearTimeout(window._tt); window._tt = setTimeout(() => t.style.display = 'none', 2800);
}
function esc(s){ return String(s ?? '').replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m])); }
function mediaUrl(relPath, w){
  const safe = String(relPath || '').split('/').map(seg => encodeURIComponent(seg)).join('/');
  return `/api/photo-vault/media/${safe}` + (w ? `?w=${w}` : '');
}

document.querySelectorAll('.tab').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('.tab').forEach(b => b.classList.remove('on'));
    document.querySelectorAll('.panel').forEach(p => p.classList.remove('on'));
    btn.classList.add('on');
    $('#tab-' + btn.dataset.tab).classList.add('on');
    if (btn.dataset.tab === 'people') loadClusters();
    if (btn.dataset.tab === 'map') {
      loadMapPins();
      renderSavedPlacesList();
      setTimeout(() => { if (MAP_INST) MAP_INST.invalidateSize(); }, 80);
    }
  });
});

$('#fMinVis').addEventListener('input', () => { $('#minVisVal').textContent = Number($('#fMinVis').value).toFixed(2); });
$('#fCollapseBursts').addEventListener('change', () => runSearch({ reset: true }));
function syncSortStyle(){
  const s = $('#fSort');
  s.classList.toggle('active', s.value !== 'relevance');
}
$('#fSort').addEventListener('change', () => { syncSortStyle(); runSearch({ reset: true }); });
$('#lb').addEventListener('click', e => { if (e.target === $('#lb')) closeLightbox(); });
$('#lbClose').addEventListener('click', () => closeLightbox());
$('#lbPrev').addEventListener('click', () => stepLightbox(-1));
$('#lbNext').addEventListener('click', () => stepLightbox(1));

// Touch swipe inside Lightbox
let _tx0 = 0;
$('#lbStage').addEventListener('touchstart', e => { _tx0 = e.changedTouches[0].clientX; }, {passive:true});
$('#lbStage').addEventListener('touchend', e => {
  const dx = e.changedTouches[0].clientX - _tx0;
  if (Math.abs(dx) > 45) stepLightbox(dx < 0 ? 1 : -1);
}, {passive:true});

document.addEventListener('keydown', e => {
  if (!$('#lb').classList.contains('on')) return;
  if (e.target && (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA')) return;
  if (e.key === 'Escape') closeLightbox();
  else if (e.key === 'ArrowLeft') stepLightbox(-1);
  else if (e.key === 'ArrowRight') stepLightbox(1);
});

// Browser/Phone Back button integration!
window.addEventListener('popstate', () => {
  if ($('#lb').classList.contains('on')) {
    $('#lb').classList.remove('on');
    return;
  }
  if (VIEW_STACK.length > 0) {
    popViewState(true);
  }
});

function updateSubViewBanner(){
  const ban = $('#subViewBanner');
  const sortEl = $('#fSort');
  if (!SUB_VIEW){
    ban.classList.remove('on');
    if (sortEl) sortEl.style.display = 'inline-block';
    return;
  }
  ban.classList.add('on');
  if (sortEl) sortEl.style.display = 'none';
  $('#svTitle').textContent = SUB_VIEW.label || 'Sub-view';
  const th = $('#svThumb');
  if (SUB_VIEW.thumbUrl){
    th.src = SUB_VIEW.thumbUrl;
    th.style.display = 'block';
  } else {
    th.style.display = 'none';
  }
}

function pushCurrentView(nextSubView){
  VIEW_STACK.push({
    subView: SUB_VIEW ? { ...SUB_VIEW } : null,
    items: LAST_ITEMS.slice(),
    hasMore: LAST_HAS_MORE,
    nextOffset: LAST_NEXT_OFFSET,
    total: LAST_TOTAL,
    metaText: $('#resMeta').textContent,
    scrollY: window.scrollY || 0,
  });
  SUB_VIEW = nextSubView;
  updateSubViewBanner();
  try { history.pushState({ pvDepth: VIEW_STACK.length }, ''); } catch(_){}
}

function popViewState(fromPopState){
  if (!VIEW_STACK.length){
    SUB_VIEW = null;
    updateSubViewBanner();
    return;
  }
  const prev = VIEW_STACK.pop();
  SUB_VIEW = prev.subView;
  updateSubViewBanner();
  LAST_ITEMS = prev.items || [];
  LAST_HAS_MORE = !!prev.hasMore;
  LAST_NEXT_OFFSET = prev.nextOffset || 0;
  LAST_TOTAL = prev.total || LAST_ITEMS.length;
  $('#resMeta').textContent = prev.metaText || '';
  renderCards(LAST_ITEMS, false);
  updateLoadMore();
  requestAnimationFrame(() => window.scrollTo(0, prev.scrollY || 0));
  if (!fromPopState && history.state && history.state.pvDepth != null) {
    // Keep URL state clean without triggering double-pop
  }
}

$('#btnSubBack').addEventListener('click', () => popViewState(false));
$('#btnSubExit').addEventListener('click', () => {
  while (VIEW_STACK.length > 1) VIEW_STACK.pop();
  if (VIEW_STACK.length === 1) popViewState(false);
  else { SUB_VIEW = null; updateSubViewBanner(); runSearch({ reset: true }); }
});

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
    <span class="kpi">${Number(d.total_photos||0).toLocaleString()} photos · ${Number((d.named_people||[]).length)} people · ${Number(d.places_indexed||0).toLocaleString()} places</span>`;
  $('#stDevId').textContent = d.syncthing_device_id || 'Not configured';
  NAMED_PEOPLE = d.named_people || [];
  TOP_PLACES = d.top_places || [];
  SAVED_PLACES = d.saved_places || [];
  $('#knownPeopleDatalist').innerHTML = NAMED_PEOPLE.map(p => `<option value="${esc(p.name)}">`).join('');
  renderPeopleChips();
  renderPlaceChips();
  renderSavedPlacesList();
}

function renderPeopleChips(){
  const box = $('#peopleChips');
  const activeCnt = INCLUDE_PEOPLE.size + EXCLUDE_PEOPLE.size;
  $('#peopleDrawerSum').textContent = `👤 People (${NAMED_PEOPLE.length})${activeCnt ? ' · ' + activeCnt + ' active' : ''}`;
  if (!NAMED_PEOPLE.length){
    box.innerHTML = '<span class="meta">No named people yet — name clusters in 👤 People &amp; Faces.</span>';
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
      runSearch({ reset: true });
    });
  });
}

function renderPlaceChips(){
  const drawer = $('#placesDrawer');
  const box = $('#placeChips');
  if (!TOP_PLACES.length){ drawer.style.display = 'none'; return; }
  drawer.style.display = 'block';
  $('#placesDrawerSum').textContent = `📍 Places (${Math.min(14, TOP_PLACES.length)})${SELECTED_PLACE ? ' · ' + SELECTED_PLACE : ''}`;
  box.innerHTML = TOP_PLACES.slice(0, 14).map(pl => {
    const label = pl.place_name || pl.place_city || '';
    const qval = pl.venue_name || pl.place_city || pl.place_name || '';
    const on = SELECTED_PLACE && SELECTED_PLACE.toLowerCase() === qval.toLowerCase();
    return `<button type="button" class="chip ${on?'acc':''}" data-pl="${esc(qval)}">📍 ${esc(label)} (${pl.photos})</button>`;
  }).join('');
  box.querySelectorAll('[data-pl]').forEach(el => {
    el.addEventListener('click', () => {
      const val = el.dataset.pl;
      SELECTED_PLACE = (SELECTED_PLACE.toLowerCase() === val.toLowerCase()) ? '' : val;
      $('#fPlace').value = SELECTED_PLACE;
      renderPlaceChips();
      runSearch({ reset: true });
    });
  });
}

function renderSavedPlacesList(){
  const box = $('#savedPlacesList');
  if (!box) return;
  if (!SAVED_PLACES.length){
    box.innerHTML = '<span class="meta">No saved places yet.</span>';
    return;
  }
  box.innerHTML = SAVED_PLACES.map(sp => `
    <span class="pill acc" style="display:inline-flex;align-items:center;gap:6px">
      <button type="button" style="background:none;border:none;color:inherit;cursor:pointer;padding:0;font:inherit" data-spjump="${esc(sp.name)}">📌 ${esc(sp.name)} (${Math.round(sp.radius_m)}m)</button>
      <button type="button" style="background:none;border:none;color:var(--bad);cursor:pointer;padding:0;font-weight:700" data-spdel="${esc(sp.id)}" title="Remove">×</button>
    </span>
  `).join('');
  box.querySelectorAll('[data-spjump]').forEach(btn => {
    btn.addEventListener('click', () => {
      $('#fPlace').value = btn.dataset.spjump;
      SELECTED_PLACE = btn.dataset.spjump;
      document.querySelector('[data-tab="search"]').click();
      runSearch({ reset: true });
    });
  });
  box.querySelectorAll('[data-spdel]').forEach(btn => {
    btn.addEventListener('click', async () => {
      const r = await (await fetch(`/api/photo-vault/saved-places/${encodeURIComponent(btn.dataset.spdel)}`, {method:'DELETE'})).json();
      if (r.ok){ toast('Removed saved place & refreshed tags'); loadSummary(); }
    });
  });
}

function renderActivePills(eff){
  const bar = $('#activePills');
  if (!eff){ bar.innerHTML = ''; bar.style.display = 'none'; return; }
  const pills = [];
  (eff.people || []).forEach(n => pills.push(`<span class="pill ok">✓ Person: ${esc(n)}</span>`));
  (eff.exclude_people || []).forEach(n => pills.push(`<span class="pill bad">✕ Exclude: ${esc(n)}</span>`));
  if (eff.place) pills.push(`<span class="pill acc">📍 Place: ${esc(eff.place)}</span>`);
  if (NEAR_FILTER) pills.push(`<span class="pill" style="border-color:var(--warn);color:var(--warn)">🎯 Near ${esc(NEAR_FILTER.label)} (${NEAR_FILTER.radius_m}m)</span>`);
  if (eff.ocr) pills.push(`<span class="pill purp">🔤 Text: ${esc(eff.ocr)}</span>`);
  if (eff.visual) pills.push(`<span class="pill acc">🎨 Visual ≥ ${Number(eff.min_visual||0.08).toFixed(2)}: ${esc(eff.visual)}</span>`);
  if (eff.since || eff.until) pills.push(`<span class="pill">📅 ${esc(eff.since||'…')} → ${esc(eff.until||'…')}</span>`);
  if (eff.media_kind) pills.push(`<span class="pill">Type: ${esc(eff.media_kind)}</span>`);
  else if (eff.hide_screenshots) pills.push(`<span class="pill">Hide Screenshots</span>`);
  if (eff.favorited_only) pills.push(`<span class="pill">★ Favorites</span>`);
  bar.innerHTML = pills.join('');
  bar.style.display = pills.length ? 'flex' : 'none';
}

function cardHtml(it, idx){
  const src = mediaUrl(it.rel_path, 420);
  const ppl = (it.people || []).map(n => `<span class="tag p">${esc(n)}</span>`).join('');
  const vtag = it.visual_score != null ? `<span class="tag">vis ${Number(it.visual_score).toFixed(2)}</span>` : '';
  const ftag = it.favorited ? `<span class="tag fav">★</span>` : '';
  const pl = it.place_name ? `<div class="card-place" title="${esc(it.place_name)}">📍 ${esc(it.place_name)}</div>` : '';
  const ocr = it.ocr_text ? `<div class="ocr-snip">${esc(it.ocr_text.slice(0,120))}</div>` : '';
  const canSim = it.siglip_idx != null && it.siglip_idx >= 0;
  const bsz = Number(it.burst_size || 1);
  const bbtn = (!SUB_VIEW && bsz > 1 && it.burst_group_id)
    ? `<button type="button" class="burst-btn" data-burst="${it.burst_group_id}" data-bidx="${idx}">+${bsz - 1} burst</button>` : '';
  return `<div class="card">
    <div class="card-img-wrap">
      <img loading="lazy" src="${src}" data-idx="${idx}" alt="${esc(it.orig_name)}">
      ${bbtn}
      ${canSim ? `<button type="button" class="sim-btn" data-sim="${esc(it.sha256)}" data-sidx="${idx}">Similar</button>` : ''}
    </div>
    <div class="card-b">
      <div class="card-top"><div class="card-date">${esc(it.local_date)}</div>${pl}</div>
      <div class="card-tags">${ftag}${ppl}${vtag}</div>
      ${ocr}
    </div>
  </div>`;
}

function wireGridEvents(){
  $('#resGrid').querySelectorAll('img[data-idx]').forEach(img => {
    img.onclick = () => openLightboxAt(Number(img.dataset.idx));
  });
  $('#resGrid').querySelectorAll('[data-sim]').forEach(btn => {
    btn.onclick = e => {
      e.stopPropagation();
      const srcIt = LAST_ITEMS[Number(btn.dataset.sidx)];
      runSimilar(btn.dataset.sim, srcIt);
    };
  });
  $('#resGrid').querySelectorAll('[data-burst]').forEach(btn => {
    btn.onclick = e => {
      e.stopPropagation();
      const srcIt = LAST_ITEMS[Number(btn.dataset.bidx)];
      openBurstStack(Number(btn.dataset.burst), srcIt);
    };
  });
}

function renderCards(items, append=false){
  if (!append){
    LAST_ITEMS = items || [];
    $('#resGrid').innerHTML = LAST_ITEMS.map((it, idx) => cardHtml(it, idx)).join('') ||
      '<div class="meta">0 matches under these strict constraints (no loose filler padded).</div>';
  } else {
    const base = LAST_ITEMS.length;
    const chunk = items || [];
    LAST_ITEMS = LAST_ITEMS.concat(chunk);
    $('#resGrid').insertAdjacentHTML('beforeend', chunk.map((it, i) => cardHtml(it, base + i)).join(''));
  }
  wireGridEvents();
}

function updateLoadMore(){
  const wrap = $('#loadMoreWrap');
  if (LAST_HAS_MORE && !SUB_VIEW){
    const rem = Math.max(0, LAST_TOTAL - LAST_ITEMS.length);
    $('#btnLoadMore').textContent = `Load More (${rem.toLocaleString()} remaining)`;
    wrap.style.display = 'block';
  } else {
    wrap.style.display = 'none';
  }
}

function buildPlaceJumpQuery(it){
  if (!it) return '';
  if (it.place_source === 'saved_place' && it.venue_name) return it.venue_name;
  const primary = (it.venue_name || it.street_name || '').trim();
  const city = (it.place_city || '').trim();
  if (primary && city && !primary.toLowerCase().includes(city.toLowerCase())) return `${primary} ${city}`;
  if (primary) return primary;
  if (city) return city;
  return String(it.place_name || '').replace(/·/g, ' ').replace(/,\s*[A-Z]{2}\b/, '').trim();
}

function jumpToPlace(placeQuery, label){
  const q = String(placeQuery || '').trim();
  if (!q) return;
  closeLightbox();
  $('#fSmart').value = ''; $('#fVisual').value = ''; $('#fOcr').value = '';
  $('#fSince').value = ''; $('#fUntil').value = ''; $('#fKind').value = '';
  $('#fFav').checked = false;
  INCLUDE_PEOPLE.clear(); EXCLUDE_PEOPLE.clear(); NEAR_FILTER = null;
  $('#askAiBox').classList.remove('on');
  SELECTED_PLACE = q;
  $('#fPlace').value = q;
  renderPeopleChips();
  renderPlaceChips();
  document.querySelector('[data-tab="search"]').click();
  window.scrollTo({ top: 0, behavior: 'smooth' });
  toast(`Showing all photos at ${label || q}`);
  runSearch({ reset: true });
}

function openLightboxAt(idx){
  if (idx < 0 || idx >= LAST_ITEMS.length) return;
  CURRENT_LB_IDX = idx;
  const it = LAST_ITEMS[idx];
  const wasClosed = !$('#lb').classList.contains('on');
  $('#lbImg').src = mediaUrl(it.rel_path);
  $('#lbPrev').style.display = idx > 0 ? 'flex' : 'none';
  $('#lbNext').style.display = idx < LAST_ITEMS.length - 1 ? 'flex' : 'none';

  const gpsTag = (it.gps_source && it.gps_source !== 'exif') ? ` (${it.gps_source} GPS)` : '';
  const capParts = [
    `<span>${esc(`${idx + 1}/${LAST_ITEMS.length}`)}</span>`,
    it.local_date ? `<span>· ${esc(it.local_date)}</span>` : '',
  ];
  if (it.place_name){
    const pq = buildPlaceJumpQuery(it);
    capParts.push(`<button type="button" class="lb-place-btn" data-jplace="${esc(pq)}" data-jlabel="${esc(it.place_name)}" title="Show all photos taken here">📍 ${esc(it.place_name + gpsTag)}</button>`);
  }
  const tail = [it.album_name ? ('Album: ' + it.album_name) : '', (it.people||[]).join(', '), it.orig_name].filter(Boolean);
  if (tail.length) capParts.push(`<span class="meta">· ${esc(tail.join(' · '))}</span>`);
  $('#lbCap').innerHTML = capParts.filter(Boolean).join(' ');
  $('#lbCap').querySelectorAll('[data-jplace]').forEach(btn => {
    btn.addEventListener('click', () => jumpToPlace(btn.dataset.jplace, btn.dataset.jlabel));
  });

  // Nearby strip-mall venue & street pills (all clickable to show photos there)
  const nbBox = $('#lbNearby');
  const nbParts = String(it.nearby_places || '').split('|').map(s => s.trim()).filter(Boolean);
  const city = (it.place_city || '').trim();
  if (nbParts.length || it.street_name){
    const chips = [];
    if (it.street_name){
      const sq = (city && !it.street_name.toLowerCase().includes(city.toLowerCase())) ? `${it.street_name} ${city}` : it.street_name;
      chips.push(`<button type="button" class="pill lb-jump-chip" data-jplace="${esc(sq)}" data-jlabel="${esc(it.street_name)}" title="Show all photos on this street">🛣 ${esc(it.street_name)}</button>`);
    }
    nbParts.forEach(v => {
      const vq = (city && !v.toLowerCase().includes(city.toLowerCase())) ? `${v} ${city}` : v;
      chips.push(`<button type="button" class="pill acc lb-jump-chip" data-jplace="${esc(vq)}" data-jlabel="${esc(v)}" title="Show all photos near ${esc(v)}">Nearby: ${esc(v)}</button>`);
    });
    nbBox.innerHTML = chips.join('');
    nbBox.style.display = 'flex';
    nbBox.querySelectorAll('[data-jplace]').forEach(btn => {
      btn.addEventListener('click', () => jumpToPlace(btn.dataset.jplace, btn.dataset.jlabel));
    });
  } else {
    nbBox.innerHTML = '';
    nbBox.style.display = 'none';
  }

  if (it.ocr_text){
    $('#lbOcr').textContent = it.ocr_text;
    $('#lbOcr').style.display = 'block';
  } else {
    $('#lbOcr').style.display = 'none';
  }
  $('#lbDownload').href = mediaUrl(it.rel_path);
  $('#lbDownload').setAttribute('download', it.orig_name || 'photo.jpg');

  const hasGps = it.lat != null && it.lon != null;
  if (hasGps){
    $('#lbMaps').href = `https://www.google.com/maps?q=${encodeURIComponent(it.lat + ',' + it.lon)}`;
    $('#lbMaps').style.display = 'inline-block';
    $('#lbPinPlaceBtn').style.display = 'inline-block';
    $('#lbPinName').value = '';
    $('#lbPinTown').value = it.place_city ? `${it.place_city}, NJ` : (it.place_name || '');
  } else {
    $('#lbMaps').style.display = 'none';
    $('#lbPinPlaceBtn').style.display = 'none';
  }
  const bsz = Number(it.burst_size || 1);
  if (bsz > 1 && it.burst_group_id){
    $('#lbBurstBtn').textContent = `View Burst (${bsz})`;
    $('#lbBurstBtn').style.display = 'inline-block';
  } else {
    $('#lbBurstBtn').style.display = 'none';
  }
  $('#lbSimilar').style.display = (it.siglip_idx != null && it.siglip_idx >= 0) ? 'inline-block' : 'none';
  $('#lbPeoplePanel').classList.remove('on');
  $('#lbPinPanel').classList.remove('on');
  renderLbPeopleChips(it);
  $('#lb').classList.add('on');
  if (wasClosed){
    try { history.pushState({ lbOpen: true }, ''); } catch(_){}
  }
}

function closeLightbox(){
  $('#lb').classList.remove('on');
}

function stepLightbox(delta){
  const n = CURRENT_LB_IDX + delta;
  if (n >= 0 && n < LAST_ITEMS.length) openLightboxAt(n);
}

function renderLbPeopleChips(it){
  const box = $('#lbPeopleChips');
  const ppl = it.people || [];
  box.innerHTML = ppl.map(n =>
    `<span class="pill ok" style="display:inline-flex;align-items:center;gap:5px">${esc(n)} <button type="button" data-rmp="${esc(n)}" style="background:none;border:none;color:var(--bad);cursor:pointer;font-weight:700;padding:0">×</button></span>`
  ).join('') || '<span class="meta">No people tagged on this photo yet.</span>';
  box.querySelectorAll('[data-rmp]').forEach(btn => {
    btn.addEventListener('click', async () => {
      const r = await (await fetch(`/api/photo-vault/photos/${encodeURIComponent(it.sha256)}/people`, {
        method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({ name: btn.dataset.rmp, remove: true })
      })).json();
      if (r.ok){
        it.people = r.people || [];
        renderLbPeopleChips(it);
        openLightboxAt(CURRENT_LB_IDX);
        $('#lbPeoplePanel').classList.add('on');
        toast(`Removed ${btn.dataset.rmp}`);
        loadSummary();
      }
    });
  });
}

$('#lbTagPeopleBtn').addEventListener('click', () => {
  $('#lbPinPanel').classList.remove('on');
  $('#lbPeoplePanel').classList.toggle('on');
  if ($('#lbPeoplePanel').classList.contains('on')) $('#lbAddPersonInp').focus();
});

$('#lbAddPersonBtn').addEventListener('click', async () => {
  const it = LAST_ITEMS[CURRENT_LB_IDX];
  const nm = $('#lbAddPersonInp').value.trim();
  if (!it || !nm){ toast('Enter a person name first'); return; }
  const r = await (await fetch(`/api/photo-vault/photos/${encodeURIComponent(it.sha256)}/people`, {
    method:'POST', headers:{'Content-Type':'application/json'},
    body:JSON.stringify({ name: nm, remove: false })
  })).json();
  if (r.ok){
    $('#lbAddPersonInp').value = '';
    it.people = r.people || [];
    openLightboxAt(CURRENT_LB_IDX);
    $('#lbPeoplePanel').classList.add('on');
    toast(`Tagged ${r.name}`);
    loadSummary();
  }
});

$('#lbPinPlaceBtn').addEventListener('click', () => {
  $('#lbPeoplePanel').classList.remove('on');
  $('#lbPinPanel').classList.toggle('on');
  if ($('#lbPinPanel').classList.contains('on')) $('#lbPinName').focus();
});

$('#lbPinSaveBtn').addEventListener('click', async () => {
  const it = LAST_ITEMS[CURRENT_LB_IDX];
  const nm = $('#lbPinName').value.trim();
  if (!it || !nm){ toast('Enter a friendly place name first'); return; }
  const r = await (await fetch('/api/photo-vault/saved-places', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body:JSON.stringify({
      name: nm,
      lat: it.lat,
      lon: it.lon,
      radius_m: Number($('#lbPinRad').value || 80),
      town: $('#lbPinTown').value.trim(),
    })
  })).json();
  if (r.ok){
    toast(`Pinned "${nm}" & re-tagged ${r.retagged || 0} photo(s)`);
    $('#lbPinPanel').classList.remove('on');
    loadSummary();
    runSearch({ reset: true });
  } else {
    toast(r.error || 'Could not save pin');
  }
});

$('#lbSimilar').addEventListener('click', () => {
  const it = LAST_ITEMS[CURRENT_LB_IDX];
  closeLightbox();
  if (it) runSimilar(it.sha256, it);
});

$('#lbBurstBtn').addEventListener('click', () => {
  const it = LAST_ITEMS[CURRENT_LB_IDX];
  closeLightbox();
  if (it && it.burst_group_id) openBurstStack(it.burst_group_id, it);
});

async function runSimilar(sha, srcItem){
  pushCurrentView({
    type: 'similar',
    label: `Visually Similar to ${srcItem ? (srcItem.local_date + (srcItem.place_name ? ' · ' + srcItem.place_name : '')) : sha.slice(0,8)}`,
    thumbUrl: srcItem ? mediaUrl(srcItem.rel_path, 120) : '',
  });
  $('#resMeta').textContent = 'Finding visually similar photos…';
  $('#btnOcrHint').style.display = 'none';
  $('#loadMoreWrap').style.display = 'none';
  window.scrollTo({ top: 0, behavior: 'smooth' });
  const d = await (await fetch(`/api/photo-vault/similar/${encodeURIComponent(sha)}?limit=60`)).json();
  if (d.error){
    $('#resMeta').textContent = 'Visual similarity unavailable: ' + d.error;
    renderCards([], false);
    return;
  }
  $('#resMeta').textContent = `${d.total_matching || d.count} visually similar photo(s) (showing ${d.count})`;
  renderCards(d.items || [], false);
}

async function openBurstStack(gid, srcItem){
  pushCurrentView({
    type: 'burst',
    label: `Burst Stack · ${srcItem ? srcItem.local_date : ''} (${srcItem ? srcItem.burst_size : ''} shots)`,
    thumbUrl: srcItem ? mediaUrl(srcItem.rel_path, 120) : '',
  });
  $('#resMeta').textContent = 'Loading burst stack…';
  $('#loadMoreWrap').style.display = 'none';
  window.scrollTo({ top: 0, behavior: 'smooth' });
  const d = await (await fetch(`/api/photo-vault/burst/${encodeURIComponent(gid)}`)).json();
  $('#resMeta').textContent = `Showing all ${d.count || 0} shot(s) in this burst`;
  renderCards(d.items || [], false);
}

function buildSearchPayload(offsetVal=0, limitVal=60){
  const kindVal = $('#fKind').value;
  const p = {
    smart: $('#fSmart').value.trim(),
    people: Array.from(INCLUDE_PEOPLE),
    exclude_people: Array.from(EXCLUDE_PEOPLE),
    ocr: $('#fOcr').value.trim(),
    visual: $('#fVisual').value.trim(),
    place: $('#fPlace').value.trim() || SELECTED_PLACE,
    media_kind: (kindVal === 'photo' || kindVal === 'document' || kindVal === 'screenshot') ? kindVal : '',
    hide_screenshots: kindVal === 'hide_screenshots',
    favorited_only: $('#fFav').checked,
    collapse_bursts: $('#fCollapseBursts').checked,
    sort: $('#fSort').value || 'relevance',
    min_visual: Number($('#fMinVis').value || 0.08),
    since: $('#fSince').value,
    until: $('#fUntil').value,
    limit: limitVal,
    offset: offsetVal,
  };
  if (NEAR_FILTER){
    p.near_lat = NEAR_FILTER.lat;
    p.near_lon = NEAR_FILTER.lon;
    p.radius_m = NEAR_FILTER.radius_m;
  }
  return p;
}

async function runSearch(opts={}){
  const reset = opts.reset !== false;
  if (reset){
    VIEW_STACK = [];
    SUB_VIEW = null;
    updateSubViewBanner();
  }
  const seq = ++SEARCH_SEQ;
  if (SEARCH_ABORT) { try { SEARCH_ABORT.abort(); } catch(_){} }
  SEARCH_ABORT = new AbortController();

  const offset = reset ? 0 : LAST_NEXT_OFFSET;
  const payload = buildSearchPayload(offset, 60);
  if (reset){
    $('#resMeta').textContent = 'Searching strictly…';
    $('#btnOcrHint').style.display = 'none';
    $('#loadMoreWrap').style.display = 'none';
  } else {
    $('#btnLoadMore').disabled = true;
    $('#btnLoadMore').textContent = 'Loading…';
  }
  $('#btnClearNear').style.display = NEAR_FILTER ? 'inline-block' : 'none';

  let d;
  try {
    const resp = await fetch('/api/photo-vault/search', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify(payload), signal: SEARCH_ABORT.signal,
    });
    d = await resp.json();
  } catch(err){
    if (err && err.name === 'AbortError') return;
    $('#resMeta').textContent = 'Search failed: ' + err;
    $('#btnLoadMore').disabled = false;
    return;
  }
  if (seq !== SEARCH_SEQ) return;
  $('#btnLoadMore').disabled = false;

  renderActivePills(d.effective_filters || null);
  if (d.strict_note){
    $('#resMeta').textContent = d.strict_note;
    LAST_HAS_MORE = false; LAST_TOTAL = 0; LAST_NEXT_OFFSET = 0;
    renderCards([], false); updateLoadMore();
    return;
  }
  LAST_HAS_MORE = !!d.has_more;
  LAST_NEXT_OFFSET = Number(d.next_offset || 0);
  LAST_TOTAL = Number(d.total_matching || 0);
  renderCards(d.items || [], !reset);
  const ms = d.elapsed_ms != null ? ` · ${d.elapsed_ms} ms` : '';
  $('#resMeta').textContent = `${LAST_TOTAL.toLocaleString()} exact match(es) (showing ${LAST_ITEMS.length.toLocaleString()} of ${Number(d.hard_pool_count||0).toLocaleString()} filtered${ms})`;

  const hcnt = Number(d.ocr_hint_count || 0);
  if (hcnt > 0 && d.ocr_hint_query){
    LAST_OCR_HINT_Q = d.ocr_hint_query;
    $('#btnOcrHint').textContent = `🔤 Also ${hcnt.toLocaleString()} exact text match(es) → Switch to Text`;
    $('#btnOcrHint').style.display = 'inline-block';
  } else {
    $('#btnOcrHint').style.display = 'none';
  }
  updateLoadMore();
  MAP_LOADED = false;
}

$('#btnOcrHint').addEventListener('click', () => {
  if (!LAST_OCR_HINT_Q) return;
  $('#fSmart').value = ''; $('#fVisual').value = ''; $('#fOcr').value = LAST_OCR_HINT_Q;
  $('#advDrawer').open = true;
  runSearch({ reset: true });
});
$('#btnClearNear').addEventListener('click', () => {
  NEAR_FILTER = null;
  $('#btnClearNear').style.display = 'none';
  runSearch({ reset: true });
});
$('#btnLoadMore').addEventListener('click', () => runSearch({ reset: false }));
$('#btnSearch').addEventListener('click', () => runSearch({ reset: true }));
$('#btnApplyAdv').addEventListener('click', () => runSearch({ reset: true }));
$('#btnClear').addEventListener('click', () => {
  $('#fSmart').value = ''; $('#fVisual').value = ''; $('#fOcr').value = ''; $('#fPlace').value = '';
  $('#fSince').value = ''; $('#fUntil').value = ''; $('#fKind').value = ''; $('#fSort').value = 'relevance'; syncSortStyle();
  $('#fFav').checked = false; $('#fCollapseBursts').checked = true;
  INCLUDE_PEOPLE.clear(); EXCLUDE_PEOPLE.clear(); SELECTED_PLACE = ''; NEAR_FILTER = null;
  $('#askAiBox').classList.remove('on');
  renderPeopleChips(); renderPlaceChips(); renderActivePills(null); runSearch({ reset: true });
});
['#fSmart','#fVisual','#fOcr','#fPlace'].forEach(sel => $(sel).addEventListener('keydown', e => { if (e.key === 'Enter') runSearch({ reset: true }); }));

// Ask AI Panel
$('#btnToggleAskAi').addEventListener('click', () => {
  $('#askAiBox').classList.toggle('on');
  if ($('#askAiBox').classList.contains('on')) $('#fAskQuestion').focus();
});
$('#fAskQuestion').addEventListener('keydown', e => { if (e.key === 'Enter') runAskAi(); });
$('#btnRunAskAi').addEventListener('click', runAskAi);

async function runAskAi(){
  const q = $('#fAskQuestion').value.trim();
  if (!q){ toast('Type a question for Gemini first'); return; }
  if (!LAST_ITEMS.length){ toast('No photos in current shortlist to inspect'); return; }
  const topShas = LAST_ITEMS.slice(0, 16).map(it => it.sha256);
  const modelTier = $('#fAskModel').value || 'pro';
  $('#btnRunAskAi').disabled = true;
  $('#btnRunAskAi').textContent = 'Thinking…';
  $('#askAiAns').style.display = 'block';
  $('#askAiAns').textContent = `Inspecting top ${topShas.length} shortlisted photo(s) with Gemini ${modelTier === 'pro' ? 'Pro' : 'Flash'}…`;
  $('#askAiRefs').innerHTML = '';
  try {
    const r = await (await fetch('/api/photo-vault/ask-ai', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({ question: q, shas: topShas, model: modelTier }),
    })).json();
    if (!r.ok){
      $('#askAiAns').textContent = 'Ask AI error: ' + (r.error || 'unknown error');
      return;
    }
    $('#askAiAns').textContent = `[${r.model} · ${r.images_sent} photos · ${r.elapsed_ms} ms]\n\n${r.answer}`;
    // Make clickable #1..#16 photo jump chips for any referenced photo numbers
    const refs = new Set();
    const reRef = /#(\d{1,2})\b/g;
    let m;
    while ((m = reRef.exec(r.answer || '')) !== null){
      const n = Number(m[1]);
      if (n >= 1 && n <= topShas.length) refs.add(n);
    }
    $('#askAiRefs').innerHTML = Array.from(refs).sort((a,b) => a-b).map(n => {
      const it = LAST_ITEMS[n - 1];
      return `<button type="button" class="chip acc" data-jumpidx="${n - 1}">Open #${n} (${esc(it.local_date)})</button>`;
    }).join('');
    $('#askAiRefs').querySelectorAll('[data-jumpidx]').forEach(btn => {
      btn.addEventListener('click', () => openLightboxAt(Number(btn.dataset.jumpidx)));
    });
  } catch(err){
    $('#askAiAns').textContent = 'Ask AI request failed: ' + err;
  } finally {
    $('#btnRunAskAi').disabled = false;
    $('#btnRunAskAi').textContent = 'Ask';
  }
}

// Interactive Map Tab
$('#btnReloadMap').addEventListener('click', () => { MAP_LOADED = false; loadMapPins(); });

async function loadMapPins(){
  if (typeof L === 'undefined'){
    $('#mapMeta').textContent = 'Leaflet map library unavailable offline — use Place search or Lightbox Maps links.';
    return;
  }
  if (!MAP_INST){
    MAP_INST = L.map('vaultMap', { preferCanvas: true }).setView([39.976, -74.167], 11);
    L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}', {
      maxZoom: 19, attribution: 'Esri'
    }).addTo(MAP_INST);
    MAP_CLUSTER = L.markerClusterGroup({ chunkedLoading: true, maxClusterRadius: 48 });
    MAP_INST.addLayer(MAP_CLUSTER);
  }
  if (MAP_LOADED) return;
  $('#mapMeta').textContent = 'Loading filtered GPS pins…';
  const payload = buildSearchPayload(0, 8000);
  const d = await (await fetch('/api/photo-vault/map-points', {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)
  })).json();
  MAP_CLUSTER.clearLayers();
  const pts = d.points || [];
  const bounds = [];
  pts.forEach((pt, idx) => {
    const mk = L.marker([pt.lat, pt.lon]);
    mk.bindPopup(() => {
      const div = document.createElement('div');
      div.className = 'mp-pop';
      div.innerHTML = `
        <img src="${mediaUrl(pt.rel_path, 320)}" alt="${esc(pt.orig_name)}">
        <div style="font-weight:700;font-size:12px">${esc(pt.local_date)} · ${esc(pt.place_name || '')}</div>
        <div style="display:flex;gap:6px;flex-wrap:wrap">
          <button type="button" class="btn acc xs" data-mopen="1">Open Photo</button>
          <button type="button" class="btn xs" data-mnear="1">Near Here (250m)</button>
        </div>`;
      div.querySelector('img').onclick = div.querySelector('[data-mopen]').onclick = () => {
        LAST_ITEMS = pts;
        openLightboxAt(idx);
      };
      div.querySelector('[data-mnear]').onclick = () => {
        NEAR_FILTER = { lat: pt.lat, lon: pt.lon, radius_m: 250, label: pt.place_name || `${pt.lat.toFixed(4)},${pt.lon.toFixed(4)}` };
        document.querySelector('[data-tab="search"]').click();
        runSearch({ reset: true });
      };
      return div;
    });
    MAP_CLUSTER.addLayer(mk);
    bounds.push([pt.lat, pt.lon]);
  });
  if (bounds.length){
    MAP_INST.fitBounds(bounds, { padding: [24, 24], maxZoom: 15 });
  }
  $('#mapMeta').textContent = `Showing ${pts.length.toLocaleString()} pinned GPS photo(s) matching current filters (${d.elapsed_ms || 0} ms)`;
  MAP_LOADED = true;
}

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
      runSearch({ reset: true });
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

loadSummary().then(() => runSearch({ reset: true }));
</script>
</body>
</html>
"""


def _parse_search_filters(pai: Any, archive_root: Path, body: dict[str, Any]) -> dict[str, Any]:
    smart_q = str(body.get("smart") or "").strip()
    parsed = pai.parse_smart_query(archive_root, smart_q) if smart_q else {}

    people = list(dict.fromkeys([*(parsed.get("people") or []), *(body.get("people") or [])]))
    exclude_people = list(dict.fromkeys([*(parsed.get("exclude_people") or []), *(body.get("exclude_people") or [])]))
    excl_low = {p.lower() for p in exclude_people}
    people = [p for p in people if p.lower() not in excl_low]

    near_lat = body.get("near_lat")
    near_lon = body.get("near_lon")
    try:
        near_lat_f = float(near_lat) if near_lat is not None and str(near_lat) != "" else None
        near_lon_f = float(near_lon) if near_lon is not None and str(near_lon) != "" else None
    except (TypeError, ValueError):
        near_lat_f, near_lon_f = None, None

    return {
        "parsed": parsed,
        "people": people,
        "exclude_people": exclude_people,
        "ocr": str(body.get("ocr") or "").strip() or str(parsed.get("ocr") or ""),
        "visual": str(body.get("visual") or "").strip() or str(parsed.get("visual") or ""),
        "place": str(body.get("place") or "").strip() or str(parsed.get("place") or ""),
        "media_kind": str(body.get("media_kind") or "").strip() or str(parsed.get("media_kind") or ""),
        "hide_screenshots": bool(body.get("hide_screenshots")) or bool(parsed.get("hide_screenshots")),
        "favorited_only": bool(body.get("favorited_only")) or bool(parsed.get("favorited_only")),
        "collapse_bursts": bool(body.get("collapse_bursts", False)),
        "since": str(body.get("since") or "").strip() or str(parsed.get("since") or ""),
        "until": str(body.get("until") or "").strip() or str(parsed.get("until") or ""),
        "min_visual": _safe_float(body.get("min_visual"), 0.08, 0.0, 1.0),
        "sort": str(body.get("sort") or "relevance"),
        "date": str(body.get("date") or ""),
        "filename": str(body.get("filename") or ""),
        "near_lat": near_lat_f,
        "near_lon": near_lon_f,
        "radius_m": _safe_float(body.get("radius_m"), 250.0, 10.0, 50_000.0),
    }


def register_photo_vault_routes(
    app: Flask,
    *,
    archive_root: Path = DEFAULT_ARCHIVE_ROOT,
    syncthing_cfg: Path = SYNCTHING_CONFIG_PATH,
    prewarm: bool = True,
) -> None:
    if prewarm:
        try:
            _, pai, _ = _load_photo_modules()
            pai.warm_siglip_text_async(archive_root)
        except Exception:
            pass
        try:
            import phone_sync_backfill as psb  # type: ignore

            psb.start_syncthing_watcher_thread(archive_root=archive_root, syncthing_cfg=syncthing_cfg)
        except Exception:
            pass

    @app.get("/photo-search")
    def photo_search_page() -> Response:
        return Response(PHOTO_SEARCH_HTML, mimetype="text/html; charset=utf-8")

    @app.get("/api/photo-vault/summary")
    def api_photo_vault_summary() -> Response:
        spa, pai, _ = _load_photo_modules()
        summ = pai.get_ai_summary(archive_root)
        st = spa.get_archive_status(archive_root)
        summ["unpack_status"] = st.get("unpack_status") or {}
        summ["syncthing_device_id"] = _read_syncthing_device_id(syncthing_cfg)
        return jsonify(summ)

    @app.post("/api/photo-vault/search")
    def api_photo_vault_search() -> Response:
        _, pai, _ = _load_photo_modules()
        body = request.get_json(silent=True) or {}
        f = _parse_search_filters(pai, archive_root, body)
        limit = _safe_int(body.get("limit"), 60, 1, 120)
        offset = _safe_int(body.get("offset"), 0, 0, 500_000)

        res = pai.hard_constraint_search(
            archive_root,
            people=f["people"],
            exclude_people=f["exclude_people"],
            ocr=f["ocr"],
            visual=f["visual"],
            min_visual=f["min_visual"],
            place=f["place"],
            media_kind=f["media_kind"],
            hide_screenshots=f["hide_screenshots"],
            favorited_only=f["favorited_only"],
            collapse_bursts=f["collapse_bursts"],
            sort=f["sort"],
            date=f["date"],
            since=f["since"],
            until=f["until"],
            filename=f["filename"],
            near_lat=f["near_lat"],
            near_lon=f["near_lon"],
            radius_m=f["radius_m"],
            limit=limit,
            offset=offset,
        )
        res["effective_filters"] = {
            "people": res.get("resolved_people") or f["people"],
            "exclude_people": f["exclude_people"],
            "ocr": f["ocr"],
            "visual": f["visual"],
            "min_visual": f["min_visual"],
            "place": f["place"],
            "media_kind": f["media_kind"],
            "hide_screenshots": f["hide_screenshots"],
            "favorited_only": f["favorited_only"],
            "collapse_bursts": f["collapse_bursts"],
            "since": f["since"],
            "until": f["until"],
            "sort": f["sort"],
        }
        if f["parsed"]:
            res["parsed"] = f["parsed"]
        return jsonify(res)

    @app.post("/api/photo-vault/map-points")
    def api_photo_vault_map_points() -> Response:
        _, pai, _ = _load_photo_modules()
        body = request.get_json(silent=True) or {}
        f = _parse_search_filters(pai, archive_root, body)
        max_pts = _safe_int(body.get("limit"), 8000, 1, 15000)
        return jsonify(
            pai.get_map_points(
                archive_root,
                people=f["people"],
                exclude_people=f["exclude_people"],
                ocr=f["ocr"],
                visual=f["visual"],
                min_visual=f["min_visual"],
                place=f["place"],
                media_kind=f["media_kind"],
                hide_screenshots=f["hide_screenshots"],
                favorited_only=f["favorited_only"],
                since=f["since"],
                until=f["until"],
                max_points=max_pts,
            )
        )

    @app.get("/api/photo-vault/burst/<int:burst_group_id>")
    def api_photo_vault_burst(burst_group_id: int) -> Response:
        _, pai, _ = _load_photo_modules()
        return jsonify(pai.get_burst_members(archive_root, burst_group_id))

    @app.get("/api/photo-vault/similar/<sha256>")
    def api_photo_vault_similar(sha256: str) -> Response:
        _, pai, _ = _load_photo_modules()
        limit = min(120, max(1, request.args.get("limit", default=40, type=int)))
        min_sim = max(0.20, min(0.99, request.args.get("min_sim", default=0.55, type=float)))
        return jsonify(pai.find_similar_photos(archive_root, sha256, limit=limit, min_sim=min_sim))

    @app.post("/api/photo-vault/photos/<sha256>/people")
    def api_photo_vault_tag_person(sha256: str) -> Response:
        _, pai, _ = _load_photo_modules()
        body = request.get_json(silent=True) or {}
        res = pai.tag_photo_person(archive_root, sha256, str(body.get("name") or ""), remove=bool(body.get("remove", False)))
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.get("/api/photo-vault/saved-places")
    def api_photo_vault_saved_places_get() -> Response:
        _, _, ppl = _load_photo_modules()
        return jsonify({"places": ppl.load_saved_places(archive_root, seed_default=False)})

    @app.post("/api/photo-vault/saved-places")
    def api_photo_vault_saved_places_post() -> Response:
        _, pai, ppl = _load_photo_modules()
        body = request.get_json(silent=True) or {}
        try:
            lat = float(body["lat"])
            lon = float(body["lon"])
        except Exception:
            return jsonify({"ok": False, "error": "invalid_lat_lon"}), 400
        rad = _safe_float(body.get("radius_m"), 80.0, 15.0, 5000.0)
        res = ppl.upsert_saved_place(
            archive_root,
            name=str(body.get("name") or ""),
            lat=lat,
            lon=lon,
            radius_m=rad,
            town=str(body.get("town") or ""),
            aliases=body.get("aliases") if isinstance(body.get("aliases"), list) else None,
        )
        if not res.get("ok"):
            return jsonify(res), 400
        # Immediately re-tag affected photos locally (allow_network=False so response stays <1s!)
        retag = pai.index_places_and_kinds(archive_root, recover_gps=False, allow_network=False, force_retag=True, progress_cb=None)
        res["retagged"] = int((retag.get("places_detail") or {}).get("saved_hits") or 0)
        return jsonify(res)

    @app.delete("/api/photo-vault/saved-places/<place_id>")
    def api_photo_vault_saved_places_del(place_id: str) -> Response:
        _, pai, ppl = _load_photo_modules()
        res = ppl.delete_saved_place(archive_root, place_id)
        pai.index_places_and_kinds(archive_root, recover_gps=False, allow_network=False, force_retag=True, progress_cb=None)
        return jsonify(res)

    @app.post("/api/photo-vault/ask-ai")
    def api_photo_vault_ask_ai() -> Response:
        import time as _time
        from PIL import Image, ImageOps

        t0 = _time.perf_counter()
        _, pai, _ = _load_photo_modules()
        body = request.get_json(silent=True) or {}
        question = str(body.get("question") or "").strip()
        shas_in = body.get("shas") or []
        if not question or not isinstance(shas_in, list) or not shas_in:
            return jsonify({"ok": False, "error": "question_and_shas_required"}), 400
        shas = [str(s).strip() for s in shas_in[:16] if str(s).strip()]
        model_tier = str(body.get("model") or "pro").strip().lower()
        model_id = "gemini-flash-latest" if model_tier == "flash" else "gemini-pro-latest"
        api_key = _load_gemini_key()
        if not api_key:
            return jsonify({"ok": False, "error": "gemini_key_missing"}), 500

        conn = pai.open_ai_db(archive_root)
        items = pai._hydrate_photo_rows(conn, archive_root, shas)
        conn.close()
        if not items:
            return jsonify({"ok": False, "error": "no_matching_photos"}), 404

        parts: list[dict[str, Any]] = [
            {
                "text": (
                    "You are inspecting a strict shortlist of personal photos from Dave's Photo Vault. "
                    "Answer the user's question directly and concisely. Always cite specific photo numbers "
                    "like #1, #2, etc. whenever referring to a photo so the UI can link directly to them.\n\n"
                    f"Question: {question}"
                )
            }
        ]
        sent = 0
        for idx, it in enumerate(items, 1):
            p = Path(it["abs_path"])
            if not p.exists():
                continue
            try:
                with Image.open(p) as im:
                    im = ImageOps.exif_transpose(im)
                    if im.mode != "RGB":
                        im = im.convert("RGB")
                    im.thumbnail((768, 768), Image.Resampling.BILINEAR)
                    buf = io.BytesIO()
                    im.save(buf, format="JPEG", quality=80)
                    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            except Exception:
                continue
            meta_line = f"Photo #{idx}: date={it.get('local_date') or ''}"
            if it.get("place_name"):
                meta_line += f", place={it['place_name']}"
            if it.get("people"):
                meta_line += f", people={', '.join(it['people'])}"
            if it.get("ocr_text"):
                meta_line += f", ocr={str(it['ocr_text'])[:220].replace(chr(10), ' ')}"
            parts.append({"text": meta_line})
            parts.append({"inline_data": {"mime_type": "image/jpeg", "data": b64}})
            sent += 1

        if sent == 0:
            return jsonify({"ok": False, "error": "could_not_load_images"}), 500

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent?key={api_key}"
        req = urllib.request.Request(
            url,
            data=json.dumps({"contents": [{"parts": parts}]}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            cands = data.get("candidates") or []
            ans_parts = (cands[0].get("content") or {}).get("parts") or [] if cands else []
            answer = "\n".join(str(pt.get("text") or "") for pt in ans_parts if pt.get("text")).strip() or "(Empty response)"
            return jsonify(
                {
                    "ok": True,
                    "model": model_id,
                    "images_sent": sent,
                    "answer": answer,
                    "elapsed_ms": round((_time.perf_counter() - t0) * 1000.0, 1),
                }
            )
        except urllib.error.HTTPError as e:
            return jsonify({"ok": False, "error": f"HTTP {e.code}: {e.read().decode('utf-8', errors='replace')[:220]}"}), 502
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)[:220]}), 502

    @app.get("/api/photo-vault/clusters")
    def api_photo_vault_clusters() -> Response:
        _, pai, _ = _load_photo_modules()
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
        _, pai, _ = _load_photo_modules()
        body = request.get_json(silent=True) or {}
        res = pai.assign_cluster_to_person(archive_root, cluster_id, str(body.get("name") or ""))
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.post("/api/photo-vault/clusters/<int:cluster_id>/ignore")
    def api_photo_vault_ignore(cluster_id: int) -> Response:
        _, pai, _ = _load_photo_modules()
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
            # Server-side disk thumbnail cache under S:\PhotoArchive\.thumbs\<w>\<hash>.jpg for instant scrolling!
            st = target.stat()
            w_bucket = w_req if (w_req and 64 <= w_req <= 1200) else 2200
            ckey = hashlib.sha1(f"{rel_norm.as_posix()}|{st.st_size}|{int(st.st_mtime)}|{w_bucket}".encode("utf-8")).hexdigest()
            thumb_p = base / ".thumbs" / str(w_bucket) / ckey[:2] / f"{ckey}.jpg"
            if thumb_p.exists() and thumb_p.stat().st_size > 0:
                return send_file(thumb_p, mimetype="image/jpeg", max_age=86400)
            try:
                from PIL import Image, ImageOps

                with Image.open(target) as im:
                    im = ImageOps.exif_transpose(im)
                    if im.mode != "RGB":
                        im = im.convert("RGB")
                    im.thumbnail((w_bucket, w_bucket), Image.Resampling.BILINEAR)
                    thumb_p.parent.mkdir(parents=True, exist_ok=True)
                    tmp_t = thumb_p.with_name(f".{ckey}.{os.getpid()}.tmp")
                    im.save(tmp_t, format="JPEG", quality=84)
                    try:
                        os.replace(tmp_t, thumb_p)
                        return send_file(thumb_p, mimetype="image/jpeg", max_age=86400)
                    except OSError:
                        tmp_t.unlink(missing_ok=True)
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
