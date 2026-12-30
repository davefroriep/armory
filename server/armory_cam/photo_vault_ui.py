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
import threading
import time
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
    import photo_thumbs as pth  # type: ignore
    import sync_photo_archive as spa  # type: ignore

    return spa, pai, ppl, pth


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
<meta name="theme-color" content="#080a0f">
<title>Photo Vault</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" crossorigin="">
<link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.css" crossorigin="">
<style>
:root{
  --bg:#080a0f;
  --surface:rgba(18,22,32,.86);
  --surface-solid:#121620;
  --surface2:#181e2c;
  --surface3:#20283a;
  --bd:rgba(255,255,255,.08);
  --bd-hi:rgba(255,255,255,.17);
  --tx:#f1f5f9;
  --tx2:#cbd5e1;
  --mut:#8c9bb0;
  --acc:#38bdf8;
  --acc-soft:rgba(56,189,248,.14);
  --ok:#34d399;
  --ok-soft:rgba(52,211,153,.14);
  --warn:#fbbf24;
  --bad:#f87171;
  --bad-soft:rgba(248,113,113,.15);
  --purp:#a78bfa;
  --purp-soft:rgba(167,139,250,.16);
  --radius:14px;
  --ease:cubic-bezier(.2,.8,.2,1);
}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{
  margin:0;padding:0;
  background:var(--bg);color:var(--tx);
  font:14px/1.45 -apple-system,BlinkMacSystemFont,"SF Pro Text","Segoe UI",Inter,Roboto,sans-serif;
  overflow-x:hidden;
  -webkit-font-smoothing:antialiased;
  font-variant-numeric:tabular-nums;
}
button,input,select{font-family:inherit;color:inherit}
svg.ic{width:15px;height:15px;stroke:currentColor;fill:none;stroke-width:2;stroke-linecap:round;stroke-linejoin:round;flex:0 0 auto}

/* Sticky Frosted Header */
header{
  position:sticky;top:0;z-index:30;
  background:rgba(8,10,15,.82);
  backdrop-filter:blur(20px) saturate(160%);
  -webkit-backdrop-filter:blur(20px) saturate(160%);
  border-bottom:1px solid var(--bd);
  padding:8px 12px;
}
.hdr-inner{
  max-width:1360px;margin:0 auto;
  display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;
}
.brand{
  display:flex;align-items:center;gap:8px;
  font-weight:700;font-size:15px;letter-spacing:-.2px;white-space:nowrap;
}
.brand-mark{
  width:26px;height:26px;border-radius:8px;
  background:linear-gradient(135deg,#38bdf8,#818cf8);
  display:flex;align-items:center;justify-content:center;
  color:#05101a;box-shadow:0 2px 10px rgba(56,189,248,.28);
}
.nav-seg{
  display:inline-flex;align-items:center;gap:2px;
  background:rgba(255,255,255,.045);border:1px solid var(--bd);
  border-radius:999px;padding:3px;
}
.tab{
  display:inline-flex;align-items:center;gap:5px;
  border:none;background:transparent;color:var(--mut);
  border-radius:999px;padding:6px 11px;font-size:12.5px;font-weight:600;
  cursor:pointer;white-space:nowrap;
  transition:background .16s var(--ease),color .16s var(--ease);
}
.tab:hover{color:var(--tx)}
.tab.on{background:var(--tx);color:#080a0f;box-shadow:0 2px 8px rgba(0,0,0,.35)}
.hdr-right{display:flex;align-items:center;gap:6px}
.live-pill{
  display:none;align-items:center;gap:6px;
  font-size:11px;font-weight:600;color:var(--warn);
  background:rgba(251,191,36,.10);border:1px solid rgba(251,191,36,.32);
  border-radius:999px;padding:3px 9px;white-space:nowrap;
}
.live-pill.on{display:inline-flex}
.live-dot{width:6px;height:6px;border-radius:50%;background:var(--warn);animation:pulse 1.8s infinite}
@keyframes pulse{0%,100%{opacity:1;transform:scale(1)}50%{opacity:.4;transform:scale(.82)}}
.stat-mini{font-size:11.5px;color:var(--mut);white-space:nowrap}
@media (max-width:640px){
  header{padding:6px 8px}
  .brand-txt{display:none}
  .brand-mark{width:24px;height:24px;border-radius:7px}
  .tab{padding:5px 8px;font-size:11.5px;gap:4px}
  .tab svg.ic{width:13px;height:13px}
  .live-pill{padding:2px 7px;font-size:10px}
  .stat-mini{display:none}
}

/* Main container */
main{max-width:1360px;margin:0 auto;padding:10px 10px 28px}
@media (min-width:640px){main{padding:14px 18px 36px}}
.panel{display:none}.panel.on{display:block}

/* Floating Search Bar */
.search-wrap{margin-bottom:10px}
.search-shell{
  display:flex;align-items:center;gap:6px;
  background:var(--surface-solid);
  border:1px solid var(--bd);
  border-radius:999px;
  padding:4px 5px 4px 13px;
  box-shadow:0 4px 20px rgba(0,0,0,.28);
  transition:border-color .16s var(--ease),box-shadow .16s var(--ease);
}
.search-shell:focus-within{
  border-color:rgba(56,189,248,.55);
  box-shadow:0 0 0 3px rgba(56,189,248,.12),0 6px 24px rgba(0,0,0,.38);
}
.search-shell .ic-find{color:var(--mut)}
.search-shell input{
  flex:1 1 auto;min-width:0;border:none;background:transparent;outline:none;
  font-size:14px;padding:7px 4px;color:var(--tx);
}
.search-shell input::placeholder{color:#66758c}
.icon-clear{
  display:none;width:26px;height:26px;border-radius:50%;border:none;
  background:rgba(255,255,255,.08);color:var(--tx2);cursor:pointer;
  align-items:center;justify-content:center;font-size:13px;flex:0 0 auto;
}
.icon-clear.on{display:inline-flex}
.icon-clear:hover{background:rgba(255,255,255,.15)}

.btn{
  display:inline-flex;align-items:center;justify-content:center;gap:5px;
  border:1px solid var(--bd);background:var(--surface2);color:var(--tx);
  border-radius:999px;padding:7px 13px;font-size:12.5px;font-weight:600;
  cursor:pointer;white-space:nowrap;text-decoration:none;
  transition:background .15s var(--ease),border-color .15s var(--ease),transform .12s var(--ease);
}
.btn:hover{background:var(--surface3);border-color:var(--bd-hi)}
.btn:active{transform:scale(.97)}
.btn.acc{background:var(--acc);color:#04121d;border-color:var(--acc)}
.btn.acc:hover{background:#56caf9;border-color:#56caf9}
.btn.ok{background:var(--ok);color:#041e14;border-color:var(--ok)}
.btn.purp{background:var(--purp-soft);color:#d8c8ff;border-color:rgba(167,139,250,.38)}
.btn.purp:hover{background:rgba(167,139,250,.26);border-color:var(--purp)}
.btn.purp.on{background:var(--purp);color:#14092a;border-color:var(--purp)}
.btn.bad{background:var(--bad-soft);color:var(--bad);border-color:rgba(248,113,113,.35)}
.btn.xs{padding:5px 10px;font-size:11.5px}
.btn.ghost{background:transparent;border-color:transparent;color:var(--mut)}
.btn.ghost:hover{background:rgba(255,255,255,.06);color:var(--tx)}

/* Collapsible Drawer Pills (All Closed on Launch) */
.filter-drawers{
  display:flex;gap:6px 8px;flex-wrap:wrap;align-items:flex-start;
  margin-top:8px;
}
.filter-drawers details{flex:0 1 auto;min-width:0;max-width:100%}
.filter-drawers details[open]{flex:1 1 100%;width:100%;min-width:0;max-width:100%}
.filter-drawers summary{
  display:inline-flex;align-items:center;gap:5px;
  padding:5px 11px;border-radius:999px;
  border:1px solid var(--bd);background:rgba(255,255,255,.035);
  color:var(--tx2);font-size:12px;font-weight:600;
  cursor:pointer;user-select:none;list-style:none;
  transition:background .15s var(--ease),border-color .15s var(--ease),color .15s var(--ease);
}
.filter-drawers summary::-webkit-details-marker{display:none}
.filter-drawers summary:hover{background:rgba(255,255,255,.075);color:var(--tx)}
.filter-drawers details[open] > summary{
  background:var(--acc-soft);border-color:rgba(56,189,248,.45);color:var(--acc);
  margin-bottom:8px;
}
.drawer-body{
  background:var(--surface-solid);border:1px solid var(--bd);
  border-radius:var(--radius);padding:12px;
  width:100%;max-width:100%;min-width:0;overflow:hidden;
  box-shadow:0 8px 28px rgba(0,0,0,.32);
}

/* Active filter pills (hidden when empty) */
.pill-bar{display:none;gap:6px;flex-wrap:wrap;align-items:center;margin-top:8px}
.pill-bar.on{display:flex}
.pill{
  display:inline-flex;align-items:center;gap:5px;
  font-size:11.5px;font-weight:600;border-radius:999px;padding:3px 9px;
  border:1px solid var(--bd);background:var(--surface2);color:var(--tx2);
}
.pill.ok{border-color:rgba(52,211,153,.4);background:var(--ok-soft);color:var(--ok)}
.pill.bad{border-color:rgba(248,113,113,.4);background:var(--bad-soft);color:var(--bad)}
.pill.acc{border-color:rgba(56,189,248,.4);background:var(--acc-soft);color:var(--acc)}
.pill.purp{border-color:rgba(167,139,250,.4);background:var(--purp-soft);color:#d8c8ff}
.pill.warn{border-color:rgba(251,191,36,.42);background:rgba(251,191,36,.12);color:var(--warn)}
.pill-x{
  border:none;background:none;color:inherit;cursor:pointer;padding:0 1px;
  font-size:13px;line-height:1;opacity:.75;font-weight:700;
}
.pill-x:hover{opacity:1}

/* Chips inside drawers */
.chips{display:flex;gap:6px;flex-wrap:wrap;margin-top:6px}
.chip{
  display:inline-flex;align-items:center;gap:6px;
  border:1px solid var(--bd);background:var(--surface2);color:var(--tx2);
  border-radius:999px;padding:4px 10px;font-size:12px;font-weight:500;
  cursor:pointer;user-select:none;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
  transition:background .15s var(--ease),border-color .15s var(--ease),color .15s var(--ease);
}
.chip:hover{background:var(--surface3);color:var(--tx);border-color:var(--bd-hi)}
.chip.has-av{padding:3px 10px 3px 3px}
.chip-av{width:22px;height:22px;border-radius:50%;object-fit:cover;background:var(--surface3);flex:0 0 auto}
.chip.on{background:var(--ok);color:#041e14;border-color:var(--ok);font-weight:700}
.chip.excl{background:var(--bad);color:#260505;border-color:var(--bad);font-weight:700}
.chip.acc{background:var(--acc);color:#04121d;border-color:var(--acc);font-weight:700}

/* Form controls */
.grid-form{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:10px}
label{display:flex;flex-direction:column;gap:4px;font-size:11px;color:var(--mut);font-weight:600;letter-spacing:.2px}
input[type=text],input[type=date],input[type=search],input[type=number],select{
  width:100%;background:var(--bg);color:var(--tx);
  border:1px solid var(--bd);border-radius:10px;padding:8px 10px;font-size:13px;min-width:0;
  outline:none;transition:border-color .15s var(--ease);
}
input:focus,select:focus{border-color:rgba(56,189,248,.55)}
input[type=range]{width:100%;accent-color:var(--acc)}
.box{
  background:var(--surface-solid);border:1px solid var(--bd);
  border-radius:var(--radius);padding:14px;margin-bottom:12px;
}
.bar{display:flex;gap:8px;align-items:center;justify-content:space-between;flex-wrap:wrap}
.meta{font-size:12px;color:var(--mut)}

/* Ask AI Glass Card */
#askAiBox{
  display:none;
  background:linear-gradient(180deg,rgba(167,139,250,.09),rgba(18,22,32,.96));
  border:1px solid rgba(167,139,250,.38);
  border-radius:var(--radius);padding:12px;margin-bottom:12px;
  box-shadow:0 8px 28px rgba(0,0,0,.35);
}
#askAiBox.on{display:block}
.ask-row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.ask-row input{flex:1 1 200px;min-width:0}
#askAiAns{
  margin-top:10px;font-size:13px;line-height:1.55;white-space:pre-wrap;word-break:break-word;
  background:rgba(8,10,15,.72);border:1px solid var(--bd);border-radius:10px;padding:10px 12px;display:none;
}
#askAiRefs{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}

/* Sticky Sub-view Back Banner (Similar / Burst) */
#subViewBanner{
  position:sticky;top:54px;z-index:22;display:none;align-items:center;justify-content:space-between;
  gap:8px;flex-wrap:wrap;
  background:rgba(18,22,32,.94);backdrop-filter:blur(16px);
  border:1px solid rgba(56,189,248,.45);border-radius:12px;padding:8px 10px;margin-bottom:10px;
  box-shadow:0 8px 24px rgba(0,0,0,.48);
}
#subViewBanner.on{display:flex}
.sv-left{display:flex;align-items:center;gap:8px;min-width:0;flex:1 1 170px}
.sv-thumb{width:36px;height:36px;border-radius:8px;object-fit:cover;border:1px solid var(--bd-hi);flex:0 0 auto;display:none}
.sv-title{font-size:12.5px;font-weight:700;color:var(--tx);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sv-acts{display:flex;gap:6px;flex-wrap:wrap}

/* Sticky Day Navigator Bar (Google Photos-style Day Jump + Prev/Next Active Day) */
#dayNavBar{
  position:sticky;top:54px;z-index:21;display:none;flex-direction:column;gap:8px;
  background:rgba(16,21,32,.95);backdrop-filter:blur(18px);-webkit-backdrop-filter:blur(18px);
  border:1px solid rgba(56,189,248,.42);border-radius:14px;
  padding:9px 10px;margin-bottom:10px;
  box-shadow:0 8px 26px rgba(0,0,0,.46);
  max-width:100%;min-width:0;overflow:hidden;
}
#dayNavBar.on{display:flex}
.day-nav-top{
  display:flex;align-items:center;justify-content:space-between;gap:6px;min-width:0;
}
.day-step-btn{
  display:inline-flex;align-items:center;gap:4px;flex:0 0 auto;
  border:1px solid var(--bd-hi);background:var(--surface2);color:var(--tx);
  border-radius:999px;padding:5px 10px;font-size:11.5px;font-weight:700;
  cursor:pointer;white-space:nowrap;
  transition:background .14s var(--ease),border-color .14s var(--ease),color .14s var(--ease);
}
.day-step-btn:hover:not(:disabled){border-color:var(--acc);color:var(--acc);background:var(--surface3)}
.day-step-btn:disabled{opacity:.36;cursor:default}
.day-center-wrap{
  position:relative;flex:1 1 auto;min-width:0;display:flex;justify-content:center;
}
.day-center-btn{
  display:inline-flex;align-items:center;justify-content:center;gap:5px;
  max-width:100%;min-width:0;
  border:1px solid rgba(56,189,248,.4);background:var(--acc-soft);color:var(--tx);
  border-radius:999px;padding:5px 11px;font-size:12.5px;font-weight:700;
  cursor:pointer;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
  transition:background .14s var(--ease),border-color .14s var(--ease);
}
.day-center-btn:hover{background:rgba(56,189,248,.24);border-color:var(--acc)}
.day-picker-hidden{
  position:absolute;inset:0;opacity:0;width:100%;height:100%;cursor:pointer;border:0;padding:0;
}
.day-strip{
  display:flex;gap:5px;overflow-x:auto;max-width:100%;padding-bottom:1px;
  scrollbar-width:none;-ms-overflow-style:none;
}
.day-strip::-webkit-scrollbar{display:none}
.day-chip{
  flex:0 0 auto;border:1px solid var(--bd);background:rgba(255,255,255,.04);color:var(--tx2);
  border-radius:999px;padding:3px 9px;font-size:11px;font-weight:600;cursor:pointer;white-space:nowrap;
  transition:background .14s var(--ease),border-color .14s var(--ease),color .14s var(--ease);
}
.day-chip:hover{border-color:var(--bd-hi);color:var(--tx);background:rgba(255,255,255,.09)}
.day-chip.on{background:var(--acc);color:#04121d;border-color:var(--acc);font-weight:700}
.day-nav-acts{
  display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;
}
.day-nav-acts-grp{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.card.jump-hi{
  box-shadow:0 0 0 2.5px var(--acc),0 0 22px rgba(56,189,248,.55) !important;
  animation:jumpPulse 1.8s ease-out;
}
@keyframes jumpPulse{
  0%{box-shadow:0 0 0 3px #7dd3fc,0 0 28px rgba(56,189,248,.85)}
  100%{box-shadow:0 0 0 2px var(--acc),0 0 10px rgba(56,189,248,.25)}
}
@media (max-width:420px){
  .day-step-btn{padding:5px 8px;font-size:11px}
  .day-center-btn{padding:5px 9px;font-size:11.5px}
}

/* Compact Results Toolbar (Count + S/M/L Zoom + Quick Sort) */
.res-bar{
  display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;
  margin:4px 0 8px;
}
.res-right{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.zoom-seg{
  display:inline-flex;align-items:center;gap:1px;
  background:var(--surface-solid);border:1px solid var(--bd);border-radius:999px;padding:2px;
}
.zoom-btn{
  border:none;background:transparent;color:var(--mut);
  border-radius:999px;padding:3px 9px;font-size:11.5px;font-weight:700;
  cursor:pointer;transition:background .14s var(--ease),color .14s var(--ease);
}
.zoom-btn:hover{color:var(--tx)}
.zoom-btn.on{background:rgba(255,255,255,.14);color:var(--tx)}
.vis-seg{
  display:none;align-items:center;gap:1px;
  background:var(--surface-solid);border:1px solid rgba(56,189,248,.32);border-radius:999px;padding:2px;
}
.vis-seg.on{display:inline-flex}
.vis-btn{
  border:none;background:transparent;color:var(--mut);
  border-radius:999px;padding:3px 9px;font-size:11px;font-weight:700;
  cursor:pointer;white-space:nowrap;
  transition:background .14s var(--ease),color .14s var(--ease);
}
.vis-btn:hover{color:var(--tx)}
.vis-btn.on{background:var(--acc);color:#04121d}
.vis-seg-inline{display:inline-flex;width:100%;justify-content:space-between;margin:2px 0 4px}
.vis-seg-inline .vis-btn{flex:1 1 0;text-align:center}
.sort-sel{
  width:auto;padding:4px 10px;font-size:12px;font-weight:600;
  border-radius:999px;background:var(--surface-solid);border:1px solid var(--bd);
  color:var(--tx2);cursor:pointer;
}
.sort-sel.active{border-color:rgba(56,189,248,.55);color:var(--acc);background:var(--acc-soft)}

/* Photo-First Responsive Grid (S / M / L + Pinch-to-Zoom) */
.results{
  display:grid;
  grid-template-columns:repeat(auto-fill,minmax(112px,1fr));
  gap:5px;
  transform-origin:center top;
  transition:transform .16s var(--ease);
  touch-action:pan-y;
}
.results.sz-s{grid-template-columns:repeat(4,minmax(0,1fr));gap:3px}
.results.sz-m{grid-template-columns:repeat(3,minmax(0,1fr));gap:5px}
.results.sz-l{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
@media (min-width:640px){
  .results.sz-s{grid-template-columns:repeat(auto-fill,minmax(104px,1fr));gap:4px}
  .results.sz-m{grid-template-columns:repeat(auto-fill,minmax(164px,1fr));gap:8px}
  .results.sz-l{grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:12px}
}

/* Sticky Month Date Divider */
.date-hdr{
  grid-column:1 / -1;
  position:sticky;top:52px;z-index:8;
  display:flex;align-items:baseline;justify-content:space-between;gap:8px;
  padding:8px 4px 5px;
  margin-top:6px;
  background:linear-gradient(180deg,rgba(8,10,15,.94) 68%,rgba(8,10,15,0));
  font-size:13px;font-weight:700;letter-spacing:-.1px;color:var(--tx);
  pointer-events:none;
}
.date-hdr:first-child{margin-top:0;padding-top:2px}
.date-hdr span.dh-sub{font-size:11px;font-weight:500;color:var(--mut)}

/* Photo Tile */
.card{
  position:relative;
  background:var(--surface-solid);
  border-radius:10px;
  overflow:hidden;
  display:flex;flex-direction:column;
  transition:transform .18s var(--ease),box-shadow .18s var(--ease);
}
.results.sz-s .card{border-radius:6px}
.results.sz-l .card{border-radius:14px;border:1px solid var(--bd)}
@media (hover:hover){
  .card:hover{transform:translateY(-2px);box-shadow:0 10px 26px rgba(0,0,0,.45)}
  .card:hover .tile-img{transform:scale(1.03)}
  .card:hover .sim-btn{opacity:1}
}
.card-img-wrap{
  position:relative;width:100%;aspect-ratio:1/1;
  background:linear-gradient(135deg,#111622,#192030);
  overflow:hidden;cursor:pointer;
}
.tile-img{
  width:100%;height:100%;object-fit:cover;display:block;
  opacity:0;transition:opacity .22s ease,transform .28s var(--ease);
}
.tile-img.ok{opacity:1}

/* Subtle bottom scrim on M tiles */
.tile-scrim{
  position:absolute;left:0;right:0;bottom:0;
  padding:18px 7px 5px;
  background:linear-gradient(180deg,transparent,rgba(4,6,10,.82));
  display:flex;flex-direction:column;gap:1px;
  pointer-events:none;
}
.tile-date{font-size:10.5px;font-weight:700;color:#fff;text-shadow:0 1px 2px rgba(0,0,0,.7)}
.tile-place{font-size:9.5px;color:rgba(241,245,249,.82);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}

.fav-dot{
  position:absolute;left:6px;top:6px;
  font-size:11px;color:var(--warn);text-shadow:0 1px 4px rgba(0,0,0,.85);
  pointer-events:none;
}
.burst-btn{
  position:absolute;right:6px;top:6px;
  background:rgba(15,18,28,.82);backdrop-filter:blur(8px);
  color:#e2d9ff;border:1px solid rgba(167,139,250,.48);
  border-radius:999px;padding:2px 7px;font-size:10px;font-weight:700;cursor:pointer;
}
.sim-btn{
  position:absolute;right:6px;bottom:6px;
  background:rgba(8,10,15,.78);backdrop-filter:blur(8px);
  color:var(--tx);border:1px solid rgba(255,255,255,.16);
  border-radius:999px;padding:3px 7px;font-size:10px;font-weight:600;cursor:pointer;
  transition:opacity .15s var(--ease),border-color .15s var(--ease),color .15s var(--ease);
}
@media (hover:hover){.results.sz-m .sim-btn{opacity:0}}
.sim-btn:hover{border-color:var(--acc);color:var(--acc)}

/* Detail footer (ONLY shown in Large mode) */
.card-b{display:none;padding:9px 10px 10px;flex-direction:column;gap:5px}
.results.sz-s .tile-scrim,.results.sz-s .sim-btn{display:none}
@media (max-width:640px){.results.sz-m .sim-btn{display:none}}
.results.sz-l .tile-scrim{display:none}
.results.sz-l .card-b{display:flex}
.card-top{display:flex;justify-content:space-between;align-items:center;gap:6px}
.card-date{
  font-size:11.5px;color:var(--acc);font-weight:700;white-space:nowrap;
  background:none;border:none;padding:0;cursor:pointer;text-align:left;
}
.card-date:hover{text-decoration:underline;color:#7dd3fc}
.card-place{
  font-size:11px;color:var(--mut);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
  background:none;border:none;padding:0;cursor:pointer;text-align:right;max-width:68%;
}
.card-place:hover{color:var(--acc);text-decoration:underline}
.card-tags{display:flex;gap:4px;flex-wrap:wrap}
.tag{font-size:10px;background:var(--surface2);border:1px solid var(--bd);border-radius:999px;padding:1px 7px;color:var(--tx2)}
.tag.p{border-color:rgba(52,211,153,.38);color:var(--ok);background:var(--ok-soft)}
.tag.fav{border-color:rgba(251,191,36,.4);color:var(--warn)}
.ocr-snip{font-size:11px;color:var(--mut);overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;word-break:break-word}

/* Skeleton shimmer */
.skel{
  aspect-ratio:1/1;border-radius:10px;
  background:linear-gradient(90deg,#121723 25%,#1b2334 50%,#121723 75%);
  background-size:200% 100%;animation:shimmer 1.3s infinite linear;
}
@keyframes shimmer{0%{background-position:200% 0}100%{background-position:-200% 0}}

/* Interactive Photo Map Tab (Google Photos Style) */
.map-shell{
  position:relative;z-index:1;isolation:isolate;
  border-radius:16px;overflow:hidden;
  border:1px solid var(--bd);background:#0c111b;
  box-shadow:0 10px 34px rgba(0,0,0,.42);
}
#vaultMap{width:100%;height:46vh;min-height:290px;max-height:460px;background:#0c111b}
.map-float-bar{
  position:absolute;top:10px;right:10px;z-index:500;
  display:flex;gap:5px;flex-wrap:wrap;justify-content:flex-end;max-width:calc(100% - 62px);
}
.map-pill-btn{
  border:1px solid rgba(255,255,255,.16);
  background:rgba(12,16,24,.86);backdrop-filter:blur(12px);
  color:var(--tx);border-radius:999px;padding:5px 10px;
  font-size:11.5px;font-weight:600;cursor:pointer;white-space:nowrap;
  box-shadow:0 3px 12px rgba(0,0,0,.38);
  transition:background .15s var(--ease),border-color .15s var(--ease);
}
.map-pill-btn:hover{background:rgba(24,31,46,.95);border-color:var(--acc);color:var(--acc)}
.map-pill-btn.on{background:var(--acc);color:#04121d;border-color:var(--acc)}

/* Photo-thumbnail pins & cluster markers on Leaflet Map */
.pv-pin-icon{background:none !important;border:none !important}
.mp-pin{
  position:relative;width:44px;height:44px;border-radius:11px;
  background:#141a26;border:2.5px solid #fff;
  box-shadow:0 4px 14px rgba(0,0,0,.55);
  overflow:visible;cursor:pointer;
  transition:transform .16s var(--ease);
}
.mp-pin:hover{transform:scale(1.1);z-index:999}
#vaultMap .mp-pin img{width:100% !important;height:100% !important;max-width:none !important;object-fit:cover !important;border-radius:8px;display:block !important}
.mp-pin::after{
  content:"";position:absolute;left:50%;bottom:-7px;transform:translateX(-50%);
  width:0;height:0;border-left:5px solid transparent;border-right:5px solid transparent;
  border-top:6px solid #fff;
}
.mp-pin.mp-cluster{width:54px;height:54px;border-radius:14px;border-color:#fff}
.mp-pin.mp-cluster img{border-radius:11px}
.mp-cnt{
  position:absolute;top:-7px;right:-8px;
  min-width:22px;height:20px;padding:0 6px;
  border-radius:999px;background:#0ea5e9;color:#fff;
  border:2px solid #080a0f;
  font-size:10.5px;font-weight:800;
  display:flex;align-items:center;justify-content:center;
  box-shadow:0 2px 8px rgba(0,0,0,.45);
}
.leaflet-popup-content-wrapper{
  background:rgba(16,20,30,.96) !important;color:var(--tx) !important;
  border:1px solid var(--bd-hi);border-radius:14px !important;
  box-shadow:0 12px 32px rgba(0,0,0,.58) !important;
}
.leaflet-popup-tip{background:rgba(16,20,30,.96) !important}
.leaflet-popup-content{margin:8px !important}
.mp-pop{display:flex;flex-direction:column;gap:7px;width:205px}
.mp-pop img{width:100%;height:132px;object-fit:cover;border-radius:9px;cursor:pointer;display:block}
.mp-pop-title{font-weight:700;font-size:12px;color:var(--tx);line-height:1.3}

.map-grid-hdr{
  display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;
  margin:12px 2px 8px;
}
.spot-card{
  background:rgba(255,255,255,.025);border:1px solid var(--bd);
  border-radius:12px;padding:11px;margin-bottom:9px;
  width:100%;max-width:100%;min-width:0;overflow:hidden;
}
.spot-card:last-child{margin-bottom:0}
.spot-hdr{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:8px}
.spot-title{font-size:13px;font-weight:700;color:var(--tx);display:flex;align-items:center;gap:6px;flex-wrap:wrap;min-width:0}
.spot-strip{display:flex;gap:6px;overflow-x:auto;max-width:100%;padding-bottom:6px;margin-bottom:8px}
.spot-strip img{
  width:72px;height:72px;border-radius:10px;object-fit:cover;flex:0 0 auto;
  border:1px solid var(--bd-hi);cursor:pointer;background:var(--surface2);
  transition:transform .14s var(--ease),border-color .14s var(--ease);
}
.spot-strip img:hover{transform:scale(1.04);border-color:var(--acc)}
.spot-form{display:flex;gap:6px;flex-wrap:wrap;align-items:center;max-width:100%}
.spot-form input[data-sf="name"]{flex:1 1 100%;min-width:0}
.spot-form input[data-sf="town"]{flex:1 1 120px;min-width:0}
.spot-form input[data-sf="rad"]{width:68px;flex:0 0 68px}

/* People Tab Face Portrait Grid */
.people-subbar{
  display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;
  margin-bottom:12px;
}
.ppl-seg{
  display:inline-flex;align-items:center;gap:2px;
  background:var(--surface-solid);border:1px solid var(--bd);
  border-radius:999px;padding:3px;
}
.ppl-seg-btn{
  border:none;background:transparent;color:var(--mut);
  border-radius:999px;padding:6px 13px;font-size:12.5px;font-weight:700;
  cursor:pointer;white-space:nowrap;
  transition:background .16s var(--ease),color .16s var(--ease);
}
.ppl-seg-btn.on{background:var(--acc);color:#04121d}
.people-grid{
  display:grid;grid-template-columns:repeat(auto-fill,minmax(98px,1fr));gap:12px;margin-top:10px;
}
@media (min-width:640px){.people-grid{grid-template-columns:repeat(auto-fill,minmax(116px,1fr));gap:14px}}
.person-card{
  display:flex;flex-direction:column;align-items:center;gap:6px;
  background:rgba(255,255,255,.025);border:1px solid var(--bd);border-radius:14px;
  padding:12px 8px 10px;cursor:pointer;text-align:center;
  transition:background .16s var(--ease),border-color .16s var(--ease),transform .16s var(--ease);
}
.person-card:hover{background:var(--surface2);border-color:rgba(56,189,248,.45);transform:translateY(-2px)}
.person-av{
  width:68px;height:68px;border-radius:50%;object-fit:cover;
  border:2px solid rgba(255,255,255,.16);background:var(--surface3);
  box-shadow:0 4px 14px rgba(0,0,0,.4);
}
.person-init{
  width:68px;height:68px;border-radius:50%;
  background:linear-gradient(135deg,#1e293b,#334155);
  border:2px solid rgba(255,255,255,.14);
  display:flex;align-items:center;justify-content:center;
  font-size:20px;font-weight:700;color:var(--acc);
}
.person-nm{font-size:12px;font-weight:700;color:var(--tx);line-height:1.25;word-break:break-word}
.person-cnt{font-size:11px;color:var(--mut)}

.cluster-card{
  background:var(--surface-solid);border:1px solid var(--bd);
  border-radius:var(--radius);padding:12px;margin-bottom:10px;
}
.crop-strip{display:flex;gap:8px;overflow-x:auto;padding-bottom:6px;max-width:100%}
.crop-strip img{
  width:74px;height:74px;border-radius:12px;object-fit:cover;
  border:1px solid var(--bd-hi);flex:0 0 auto;cursor:pointer;
  transition:transform .14s var(--ease),border-color .14s var(--ease);
}
.crop-strip img:hover{transform:scale(1.04);border-color:var(--acc)}
.assign-row{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-top:8px}
.assign-row input{flex:1 1 130px;min-width:120px}

/* Sync Tab */
.qr-wrap{display:flex;gap:16px;flex-wrap:wrap;align-items:flex-start}
.qr-wrap img{width:176px;height:176px;border-radius:12px;background:#fff;padding:8px}
.code-row{display:flex;gap:6px;align-items:stretch}
.code{
  flex:1 1 auto;font-family:ui-monospace,Consolas,monospace;font-size:12px;
  background:var(--bg);border:1px solid var(--bd);border-radius:10px;
  padding:8px 10px;word-break:break-all;white-space:pre-wrap;
}
.tbl{width:100%;border-collapse:collapse;font-size:12px;margin-top:12px}
.tbl th,.tbl td{border-bottom:1px solid var(--bd);padding:8px 6px;text-align:left;word-break:break-word}
.tbl th{color:var(--mut);font-weight:600}

/* Cinema Full-Bleed Lightbox */
#lb{
  position:fixed;inset:0;z-index:2000;
  background:rgba(3,5,9,.97);
  display:none;flex-direction:column;
  opacity:0;transition:opacity .18s var(--ease);
}
#lb.on{display:flex;opacity:1}
.lb-top{
  display:flex;align-items:center;justify-content:space-between;gap:8px;
  padding:10px 12px;
  background:linear-gradient(180deg,rgba(3,5,9,.92),rgba(3,5,9,0));
  z-index:5;flex:0 0 auto;
}
.lb-top-left{display:flex;align-items:center;gap:6px;min-width:0;flex:1 1 auto}
.lb-top-meta{display:flex;align-items:center;gap:6px;font-size:12px;font-weight:600;color:var(--tx);white-space:nowrap;min-width:0;overflow:hidden}
.lb-cnt{color:var(--mut);font-size:11.5px;font-weight:600;flex:0 0 auto}
.lb-date-btn{
  display:inline-flex;align-items:center;gap:4px;min-width:0;max-width:155px;
  height:30px;padding:0 10px;border-radius:999px;
  border:1px solid rgba(56,189,248,.42);background:rgba(56,189,248,.13);
  color:#e0f2fe;font-size:11.5px;font-weight:700;cursor:pointer;
  white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
  transition:background .14s var(--ease),border-color .14s var(--ease);
}
.lb-date-btn:hover{background:rgba(56,189,248,.26);border-color:var(--acc);color:#fff}
.lb-day-row{
  display:none;align-items:center;justify-content:center;gap:6px;flex-wrap:wrap;
}
.lb-day-row.on{display:flex}
@media (max-width:420px){
  .lb-top{padding:8px 8px;gap:5px}
  .lb-icon-btn{height:30px;min-width:30px;padding:0 8px;font-size:11px}
  .lb-date-btn{padding:0 8px;font-size:11px;max-width:128px}
}
.lb-top-right{display:flex;align-items:center;gap:6px;flex:0 0 auto}
.lb-icon-btn{
  display:inline-flex;align-items:center;justify-content:center;gap:5px;
  height:34px;min-width:34px;padding:0 10px;
  border-radius:999px;border:1px solid rgba(255,255,255,.14);
  background:rgba(22,27,38,.78);backdrop-filter:blur(10px);
  color:var(--tx);font-size:12px;font-weight:600;cursor:pointer;text-decoration:none;
}
.lb-icon-btn:hover{border-color:var(--acc);color:var(--acc)}

.lb-stage{
  position:relative;flex:1 1 auto;min-height:0;width:100%;
  display:flex;align-items:center;justify-content:center;
  overflow:hidden;touch-action:none;user-select:none;
}
#lbImg{
  max-width:96vw;max-height:100%;object-fit:contain;
  border-radius:6px;will-change:transform;
  transition:transform .16s var(--ease);
  user-select:none;-webkit-user-drag:none;
}
#lbImg.dragging{transition:none}
.lb-zoom-hint{
  position:absolute;top:8px;left:50%;transform:translateX(-50%);
  background:rgba(15,19,28,.8);border:1px solid var(--bd-hi);
  border-radius:999px;padding:3px 10px;font-size:11px;font-weight:700;color:var(--tx);
  opacity:0;pointer-events:none;transition:opacity .2s ease;
}
.lb-zoom-hint.on{opacity:1}
.lb-face-box{
  position:absolute;display:none;pointer-events:none;z-index:3;
  border:2.5px solid var(--acc);border-radius:10px;
  box-shadow:0 0 0 2px rgba(4,10,18,.75),0 0 18px rgba(56,189,248,.55);
  transition:left .15s var(--ease),top .15s var(--ease),width .15s var(--ease),height .15s var(--ease);
}
.lb-face-box.on{display:block}
.lb-face-box span{
  position:absolute;left:50%;bottom:-22px;transform:translateX(-50%);
  background:rgba(8,12,20,.92);color:var(--acc);border:1px solid rgba(56,189,248,.5);
  border-radius:999px;padding:1px 8px;font-size:10.5px;font-weight:700;white-space:nowrap;
}
.lb-face-strip{display:flex;gap:8px;overflow-x:auto;padding:2px 2px 6px;margin-top:6px;max-width:100%}
.lb-face-tile{
  display:flex;flex-direction:column;align-items:center;gap:4px;flex:0 0 auto;
  width:68px;padding:4px;border-radius:10px;
  border:1.5px solid var(--bd);background:rgba(255,255,255,.03);
  cursor:pointer;text-align:center;
  transition:border-color .14s var(--ease),background .14s var(--ease);
}
.lb-face-tile.sel{border-color:var(--acc);background:var(--acc-soft)}
.lb-face-tile img{width:52px;height:52px;border-radius:8px;object-fit:cover;display:block;background:var(--surface2)}
.lb-face-nm{
  font-size:10px;font-weight:700;max-width:60px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
  color:var(--ok);
}
.lb-face-nm.unk{color:var(--warn)}
.lb-nav{
  position:absolute;top:50%;transform:translateY(-50%);
  width:40px;height:40px;border-radius:50%;
  background:rgba(15,19,28,.72);backdrop-filter:blur(8px);
  border:1px solid rgba(255,255,255,.14);color:#fff;
  font-size:22px;font-weight:600;cursor:pointer;
  display:flex;align-items:center;justify-content:center;z-index:4;
}
.lb-nav:hover{border-color:var(--acc);color:var(--acc);background:rgba(15,19,28,.92)}
#lbPrev{left:10px}#lbNext{right:10px}

.lb-bottom{
  flex:0 0 auto;max-height:42vh;overflow-y:auto;
  padding:8px 12px max(12px,env(safe-area-inset-bottom));
  background:linear-gradient(0deg,rgba(8,10,15,.98) 72%,rgba(8,10,15,.72));
  border-top:1px solid var(--bd);
  display:flex;flex-direction:column;align-items:center;gap:7px;
}
.lb-loc-row{
  display:flex;gap:6px;flex-wrap:wrap;justify-content:center;align-items:center;max-width:920px;
}
.lb-place-btn{
  display:inline-flex;align-items:center;gap:5px;
  background:var(--acc-soft);color:var(--acc);
  border:1px solid rgba(56,189,248,.45);border-radius:999px;
  padding:4px 11px;font-size:12px;font-weight:700;cursor:pointer;
  transition:background .15s var(--ease),border-color .15s var(--ease);
}
.lb-place-btn:hover{background:rgba(56,189,248,.26);border-color:var(--acc)}
.lb-jump-chip{cursor:pointer;transition:border-color .15s var(--ease),color .15s var(--ease)}
.lb-jump-chip:hover{border-color:var(--acc);color:var(--acc)}
.lb-subline{font-size:11.5px;color:var(--mut);text-align:center;max-width:92vw;word-break:break-word}
.lb-acts{display:flex;gap:6px;flex-wrap:wrap;justify-content:center}
.lb-subpanel{
  width:100%;max-width:560px;background:var(--surface-solid);
  border:1px solid var(--bd-hi);border-radius:12px;padding:10px 12px;display:none;
}
.lb-subpanel.on{display:block}
.lb-inline-row{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-top:6px}
.lb-inline-row input{flex:1 1 130px;min-width:110px}
.lb-ocr-pre{
  max-height:130px;overflow-y:auto;font-size:12px;line-height:1.45;color:var(--tx2);
  white-space:pre-wrap;word-break:break-word;margin-top:4px;
}

#toast{
  position:fixed;bottom:18px;left:50%;transform:translateX(-50%) translateY(8px);
  background:rgba(18,22,32,.95);backdrop-filter:blur(14px);
  color:#fff;border:1px solid rgba(56,189,248,.5);
  border-radius:999px;padding:8px 16px;font-size:12.5px;font-weight:600;
  z-index:3000;display:none;box-shadow:0 8px 28px rgba(0,0,0,.55);
  transition:transform .18s var(--ease),opacity .18s var(--ease);
}
#toast.on{display:block;transform:translateX(-50%) translateY(0)}
footer.rev{text-align:center;font-size:11px;color:#627086;padding:18px 8px 24px}
</style>
</head>
<body>
<header>
  <div class="hdr-inner">
    <div class="brand">
      <div class="brand-mark" aria-hidden="true">
        <svg class="ic" viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="4"/><circle cx="9" cy="9" r="2"/><path d="m21 15-5-5L5 21"/></svg>
      </div>
      <span class="brand-txt">Photo Vault</span>
    </div>

    <nav class="nav-seg" aria-label="Views">
      <button class="tab on" data-tab="search" type="button">
        <svg class="ic" viewBox="0 0 24 24"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg>
        Photos
      </button>
      <button class="tab" data-tab="map" type="button">
        <svg class="ic" viewBox="0 0 24 24"><polygon points="3 6 9 3 15 6 21 3 21 18 15 21 9 18 3 21"/><line x1="9" y1="3" x2="9" y2="18"/><line x1="15" y1="6" x2="15" y2="21"/></svg>
        Map
      </button>
      <button class="tab" data-tab="people" type="button">
        <svg class="ic" viewBox="0 0 24 24"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>
        People
      </button>
      <button class="tab" data-tab="sync" type="button">
        <svg class="ic" viewBox="0 0 24 24"><path d="M21 12a9 9 0 0 0-9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M3 12a9 9 0 0 0 9 9 9.75 9.75 0 0 0 6.74-2.74L21 16"/><path d="M16 16h5v5"/></svg>
        Sync
      </button>
    </nav>

    <div class="hdr-right">
      <span class="live-pill" id="kpiLive"><span class="live-dot"></span><span id="kpiLiveTxt">Indexing</span></span>
      <span class="stat-mini" id="kpiTotal"></span>
    </div>
  </div>
</header>

<main>
  <!-- PHOTOS / SEARCH TAB -->
  <section class="panel on" id="tab-search">
    <div class="search-wrap">
      <div class="search-shell">
        <svg class="ic ic-find" viewBox="0 0 24 24"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>
        <input id="fSmart" type="search" autocomplete="off" placeholder='Search photos, people, places, receipts… e.g. "Jenna at Target"'>
        <button class="icon-clear" id="btnInputClear" type="button" aria-label="Clear search text">✕</button>
        <button class="btn purp xs" id="btnToggleAskAi" type="button" title="Ask Gemini Pro about current results">
          <svg class="ic" viewBox="0 0 24 24"><path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3Z"/></svg>
          Ask AI
        </button>
        <button class="btn acc xs" id="btnSearch" type="button">Search</button>
      </div>

      <div class="filter-drawers">
        <details id="peopleDrawer">
          <summary id="peopleDrawerSum">People</summary>
          <div class="drawer-body">
            <div class="meta">1 tap = <strong style="color:var(--ok)">Include</strong> · 2 taps = <strong style="color:var(--bad)">Exclude</strong> · 3 taps = clear</div>
            <div class="chips" id="peopleChips"><span class="meta">Loading people…</span></div>
          </div>
        </details>

        <details id="placesDrawer" style="display:none">
          <summary id="placesDrawerSum">Places</summary>
          <div class="drawer-body">
            <div class="chips" id="placeChips"></div>
          </div>
        </details>

        <details id="advDrawer">
          <summary>Filters</summary>
          <div class="drawer-body">
            <div class="grid-form">
              <label>Visual Scene (SigLIP)
                <input id="fVisual" type="search" placeholder="framing, beach, kitchen…">
              </label>
              <label>Printed Text / Album (OCR)
                <input id="fOcr" type="search" placeholder="woodhaven cabinets">
              </label>
              <label>Place / Venue / Street
                <input id="fPlace" type="search" placeholder="Home, Lowe's, Hooper Ave…">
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
              <label>Visual Match: <strong id="minVisVal">Balanced (0.045)</strong>
                <div class="vis-seg vis-seg-inline" role="group" aria-label="Visual match recall preset">
                  <button type="button" class="vis-btn" data-vmode="strict" title="High precision (0.065)">Strict</button>
                  <button type="button" class="vis-btn on" data-vmode="balanced" title="Default balanced recall (0.045)">Balanced</button>
                  <button type="button" class="vis-btn" data-vmode="broad" title="Broad / loose recall + related terms (0.032)">Broad</button>
                </div>
                <input id="fMinVis" type="range" min="0.020" max="0.150" step="0.001" value="0.045">
              </label>
            </div>
            <div class="bar" style="margin-top:12px">
              <div style="display:flex;gap:14px;flex-wrap:wrap;align-items:center">
                <label style="flex-direction:row;align-items:center;gap:6px;cursor:pointer">
                  <input id="fFav" type="checkbox"> <span>★ Favorites Only</span>
                </label>
                <label style="flex-direction:row;align-items:center;gap:6px;cursor:pointer">
                  <input id="fCollapseBursts" type="checkbox" checked> <span>Collapse Burst Stacks</span>
                </label>
              </div>
              <div style="display:flex;gap:6px">
                <button class="btn xs" id="btnClear" type="button">Reset All</button>
                <button class="btn acc xs" id="btnApplyAdv" type="button">Apply Filters</button>
              </div>
            </div>
          </div>
        </details>
      </div>

      <div class="pill-bar" id="activePills"></div>
    </div>

    <div id="askAiBox">
      <div style="font-weight:700;font-size:13px;margin-bottom:8px;display:flex;align-items:center;gap:6px">
        <span style="color:var(--purp)">✦</span> Ask AI About Current Shortlist <span class="meta" style="font-weight:500">(top 16 visible photos)</span>
      </div>
      <div class="ask-row">
        <input id="fAskQuestion" type="search" placeholder='e.g. "Which photo shows the invoice total?" or "Find the blue tile sample"'>
        <select id="fAskModel" style="width:auto;min-width:136px">
          <option value="pro" selected>Gemini Pro (Best)</option>
          <option value="flash">Gemini Flash (Fast)</option>
        </select>
        <button class="btn acc xs" id="btnRunAskAi" type="button">Ask</button>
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
        <button class="btn xs" id="btnSubExit" type="button">Exit</button>
      </div>
    </div>

    <div id="dayNavBar" aria-label="Day navigation">
      <div class="day-nav-top">
        <button type="button" class="day-step-btn" id="btnDayPrev" disabled title="Previous day with photos">‹ Prev</button>
        <div class="day-center-wrap" title="Tap to pick any date">
          <button type="button" class="day-center-btn" id="btnDayTitle">📅 Select Day</button>
          <input type="date" class="day-picker-hidden" id="dayPickerInp" aria-label="Jump to date">
        </div>
        <button type="button" class="day-step-btn" id="btnDayNext" disabled title="Next day with photos">Next ›</button>
      </div>
      <div class="day-strip" id="dayNearbyStrip"></div>
      <div class="day-nav-acts">
        <div class="day-nav-acts-grp">
          <button type="button" class="btn xs" id="btnDayAround" title="Widen view to ±3 days around this date">±3 Days</button>
          <span class="meta" id="dayNavCount"></span>
        </div>
        <div class="day-nav-acts-grp">
          <button type="button" class="btn acc xs" id="btnDayBack" style="display:none">← Back</button>
          <button type="button" class="btn ghost xs" id="btnDayExit">✕ Exit Day</button>
        </div>
      </div>
    </div>

    <div class="res-bar">
      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;min-width:0">
        <div class="meta" id="resMeta">Loading library…</div>
        <div class="vis-seg" id="visModeSeg" role="group" aria-label="Visual match recall" title="Visual match breadth: Strict (tight), Balanced (default), Broad (loose + related terms)">
          <button type="button" class="vis-btn" data-vmode="strict">Strict</button>
          <button type="button" class="vis-btn on" data-vmode="balanced">Balanced</button>
          <button type="button" class="vis-btn" data-vmode="broad">Broad</button>
        </div>
        <button class="btn xs" id="btnTryBroad" type="button" style="display:none;border-color:rgba(56,189,248,.48);color:var(--acc)">Try Broad Match →</button>
        <button class="btn xs" id="btnOcrHint" type="button" style="display:none;border-color:rgba(167,139,250,.48);color:#d8c8ff"></button>
        <button class="btn xs" id="btnClearNear" type="button" style="display:none;border-color:rgba(251,191,36,.48);color:var(--warn)">✕ Clear Radius</button>
      </div>
      <div class="res-right">
        <div class="zoom-seg" id="zoomSeg" role="group" aria-label="Thumbnail size" title="Thumbnail size (or pinch grid)">
          <button type="button" class="zoom-btn" data-sz="s">S</button>
          <button type="button" class="zoom-btn on" data-sz="m">M</button>
          <button type="button" class="zoom-btn" data-sz="l">L</button>
        </div>
        <select id="fSort" class="sort-sel" aria-label="Sort results" title="Sort order">
          <option value="relevance">↕ Best Match</option>
          <option value="newest">↓ Newest</option>
          <option value="oldest">↑ Oldest</option>
        </select>
      </div>
    </div>

    <div class="results sz-m" id="resGrid"></div>
    <div id="scrollSentinel" style="height:2px"></div>
    <div id="loadMoreWrap" style="text-align:center;margin:16px 0 6px;display:none">
      <button class="btn" id="btnLoadMore" type="button">Load More</button>
    </div>
  </section>

  <!-- INTERACTIVE PHOTO MAP TAB -->
  <section class="panel" id="tab-map">
    <div class="map-shell">
      <div id="vaultMap"></div>
      <div class="map-float-bar">
        <button class="map-pill-btn" id="btnMapLocal" type="button" title="Center on Toms River / Ocean County">Local NJ</button>
        <button class="map-pill-btn" id="btnMapFitAll" type="button" title="Zoom out to fit all trips">Fit All</button>
        <button class="map-pill-btn" id="btnMapStyle" type="button" title="Switch Street / Satellite">Satellite</button>
        <button class="map-pill-btn" id="btnReloadMap" type="button" title="Reload pins">Refresh</button>
      </div>
    </div>

    <div class="filter-drawers" style="margin-top:10px">
      <details id="savedPlacesDrawer">
        <summary id="savedPlacesSum">Saved Friendly Places</summary>
        <div class="drawer-body">
          <div class="meta" style="margin-bottom:6px">Open any GPS photo and tap <strong>Pin Place</strong> to save a permanent geofence (Home, jobsites, etc.).</div>
          <div class="chips" id="savedPlacesList"><span class="meta">Loading…</span></div>
        </div>
      </details>

      <details id="unpinnedSpotsDrawer">
        <summary id="unpinnedSpotsSum">Name Frequent Spots</summary>
        <div class="drawer-body">
          <div class="bar" style="margin-bottom:10px">
            <div class="meta">Your most-photographed unnamed spots — name once to re-tag every photo there instantly.</div>
            <button type="button" class="btn xs" id="btnReloadSpots">Refresh</button>
          </div>
          <div id="unpinnedSpotsList"><div class="meta">Tap to load frequent unpinned spots…</div></div>
        </div>
      </details>
    </div>

    <div class="map-grid-hdr">
      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
        <div style="font-weight:700;font-size:13.5px" id="mapViewTitle">Photos in this area</div>
        <div class="meta" id="mapMeta">Open the map to explore geotagged photos.</div>
        <button class="btn xs acc" id="btnMapClearCluster" type="button" style="display:none">Show Full Map View</button>
      </div>
      <div class="res-right">
        <button class="btn xs" id="btnMapSearchArea" type="button" title="Filter Search tab to this map spot">Search This Area</button>
        <div class="zoom-seg" id="mapZoomSeg" role="group" aria-label="Map thumbnail size">
          <button type="button" class="zoom-btn" data-sz="s">S</button>
          <button type="button" class="zoom-btn on" data-sz="m">M</button>
          <button type="button" class="zoom-btn" data-sz="l">L</button>
        </div>
      </div>
    </div>
    <div class="results sz-m" id="mapGrid"></div>
    <div id="mapMoreWrap" style="text-align:center;margin:14px 0 4px;display:none">
      <button class="btn" id="btnMapMore" type="button">Show More in View</button>
    </div>
  </section>

  <!-- PEOPLE & FACES TAB -->
  <section class="panel" id="tab-people">
    <div class="people-subbar">
      <div class="ppl-seg" role="tablist" aria-label="People view">
        <button type="button" class="ppl-seg-btn on" id="btnPplNamed">Named (0)</button>
        <button type="button" class="ppl-seg-btn" id="btnPplAssign">Name Faces (0)</button>
      </div>
      <div style="display:flex;gap:6px;flex-wrap:wrap">
        <button type="button" class="btn xs" id="btnManagePeople">Merge / Rename</button>
        <button type="button" class="btn xs" id="btnReloadPeople">Refresh</button>
      </div>
    </div>

    <div class="box" id="pplManageBox" style="display:none">
      <div style="font-weight:700;font-size:14px;margin-bottom:8px">Merge Duplicate People or Rename</div>
      <div class="grid-form">
        <label>Merge Duplicate (Removed)
          <select id="selMergeFrom"></select>
        </label>
        <label>Into Person (Kept)
          <select id="selMergeInto"></select>
        </label>
      </div>
      <div class="bar" style="margin-top:8px;margin-bottom:14px">
        <span class="meta">Moves all face tags &amp; photo tags cleanly into the kept person.</span>
        <button type="button" class="btn ok xs" id="btnDoMerge">Merge People</button>
      </div>

      <div class="grid-form" style="padding-top:10px;border-top:1px solid var(--bd)">
        <label>Rename Person
          <select id="selRenamePerson"></select>
        </label>
        <label>New Name (typing an existing name merges them)
          <input id="inpRenameNew" type="text" placeholder="Enter corrected spelling…" list="knownPeopleDatalist">
        </label>
      </div>
      <div class="bar" style="margin-top:8px">
        <span class="meta">Updates every photo &amp; face tagged with this person immediately.</span>
        <button type="button" class="btn acc xs" id="btnDoRename">Rename</button>
      </div>
    </div>

    <div id="pplNamedView">
      <div class="box">
        <div style="font-weight:700;font-size:15px;margin-bottom:4px">Named People</div>
        <div class="meta">Tap anyone to view all their photos. Switch to <strong>Name Faces</strong> above to label your most common unnamed faces.</div>
        <div class="people-grid" id="namedSummary"></div>
      </div>
    </div>

    <div id="pplAssignView" style="display:none">
      <div class="box" style="padding:10px 14px;margin-bottom:10px">
        <div style="font-weight:700;font-size:14px">Most Common Unnamed Faces</div>
        <div class="meta">Sorted by frequency (highest first). Tap any face crop to inspect the full photo, tap an existing name chip or type a new name, then tap <strong>Save</strong> (or <strong>Ignore</strong> for strangers).</div>
      </div>
      <div id="clusterList"><div class="meta">Loading unnamed face clusters…</div></div>
    </div>
  </section>

  <!-- PIXEL SYNCTHING TAB -->
  <section class="panel" id="tab-sync">
    <div class="box">
      <div style="font-weight:700;font-size:15px;margin-bottom:10px">Pixel Syncthing-Fork → OptiPlex (Instant Sync)</div>
      <div class="qr-wrap">
        <img loading="lazy" src="/api/photo-vault/syncthing-qr.png" alt="OptiPlex Syncthing QR">
        <div style="flex:1 1 220px;min-width:190px;display:flex;flex-direction:column;gap:8px">
          <div class="meta">OptiPlex Device ID (scan QR in Syncthing-Fork → Add Device):</div>
          <div class="code-row">
            <div class="code" id="stDevId">Loading…</div>
            <button type="button" class="btn xs" id="btnCopyDevId">Copy</button>
          </div>
          <div class="meta">Device Addresses (LAN + Tailscale):</div>
          <div class="code-row">
            <div class="code" id="stAddrs">tcp://192.168.1.152:22000, quic://192.168.1.152:22000, tcp://100.77.163.101:22000</div>
            <button type="button" class="btn xs" id="btnCopyAddrs">Copy</button>
          </div>
        </div>
      </div>
      <table class="tbl">
        <thead><tr><th>Folder ID</th><th>Pixel Folder</th><th>OptiPlex Destination</th></tr></thead>
        <tbody>
          <tr><td><code>pixel-dcim</code></td><td><code>/DCIM</code> (Send Only)</td><td><code>DCIM Backup</code> + <code>PhotoArchive</code> (~2–5s)</td></tr>
          <tr><td><code>pixel-pictures</code></td><td><code>/Pictures</code> (Send Only)</td><td><code>Screenshot / Messages Backup</code> + <code>PhotoArchive</code></td></tr>
          <tr><td><code>pixel-movies</code></td><td><code>/Movies</code> (Send Only)</td><td><code>Phone Movies Backup</code></td></tr>
          <tr><td><code>pixel-download-media</code></td><td><code>/Download</code> (Send Only)</td><td><code>Phone Downloads Backup</code> + stills</td></tr>
          <tr><td><code>pixel-timeline</code></td><td><code>/Download/TimelineSync</code></td><td><code>Timeline Backup</code></td></tr>
          <tr><td><code>pixel-armoryfit</code></td><td><code>/Documents/ArmoryFit Backup</code></td><td><code>ArmoryFit Backup</code> (2-way)</td></tr>
        </tbody>
      </table>
      <div style="margin-top:12px">
        <div class="meta" style="margin-bottom:4px">Recommended Pixel <code>.stignore</code> for <code>pixel-download-media</code>:</div>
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

<footer class="rev">Photo Vault Rev v3.8 — 2026-12-26 · Clickable Day Jump, Prev/Next Active Day &amp; ±3-Day Context</footer>

<!-- CINEMA FULL-BLEED LIGHTBOX -->
<div id="lb" role="dialog" aria-modal="true" aria-label="Photo viewer">
  <div class="lb-top">
    <div class="lb-top-left">
      <button type="button" class="lb-icon-btn" id="lbClose" aria-label="Close">✕</button>
      <div class="lb-top-meta" id="lbTopMeta"></div>
    </div>
    <div class="lb-top-right">
      <a class="lb-icon-btn" id="lbMaps" target="_blank" rel="noopener" style="display:none" title="Open in Google Maps">Maps</a>
      <a class="lb-icon-btn" id="lbDownload" download title="Download original">Download</a>
    </div>
  </div>

  <div class="lb-stage" id="lbStage">
    <div class="lb-zoom-hint" id="lbZoomHint">2.5×</div>
    <div class="lb-face-box" id="lbFaceBox" aria-hidden="true"><span id="lbFaceTag"></span></div>
    <button type="button" class="lb-nav" id="lbPrev" aria-label="Previous photo">‹</button>
    <img id="lbImg" src="" alt="Full resolution preview">
    <button type="button" class="lb-nav" id="lbNext" aria-label="Next photo">›</button>
  </div>

  <div class="lb-bottom">
    <div class="lb-loc-row" id="lbCap"></div>
    <div class="lb-loc-row" id="lbNearby" style="display:none"></div>
    <div class="lb-subline" id="lbSubline"></div>
    <div class="lb-day-row" id="lbDayRow">
      <button type="button" class="day-step-btn" id="lbDayPrev" disabled>‹ Prev Day</button>
      <button type="button" class="day-step-btn" id="lbDayNext" disabled>Next Day ›</button>
    </div>
    <div class="lb-acts">
      <button class="btn acc xs" id="lbSimilar" type="button">Similar</button>
      <button class="btn purp xs" id="lbBurstBtn" type="button" style="display:none">View Burst</button>
      <button class="btn xs" id="lbTagPeopleBtn" type="button">People</button>
      <button class="btn xs" id="lbPinPlaceBtn" type="button" style="display:none">Pin Place</button>
      <button class="btn xs" id="lbOcrBtn" type="button" style="display:none">Text / OCR</button>
    </div>

    <div class="lb-subpanel" id="lbOcrPanel">
      <div class="meta">Extracted Text (OCR):</div>
      <div class="lb-ocr-pre" id="lbOcr"></div>
    </div>

    <div class="lb-subpanel" id="lbPeoplePanel">
      <div class="meta" id="lbFacePrompt">Tap a face below, then 1-tap a name (keyboard stays hidden):</div>
      <div class="lb-face-strip" id="lbFaceStrip" style="display:none"></div>
      <div class="chips" id="lbQuickPeople" style="margin-top:6px"></div>
      <div class="chips" id="lbPeopleChips" style="margin-top:6px"></div>
      <div class="lb-inline-row">
        <input id="lbAddPersonInp" type="text" placeholder="Or type a new name…" list="knownPeopleDatalist">
        <datalist id="knownPeopleDatalist"></datalist>
        <button type="button" class="btn ok xs" id="lbAddPersonBtn">Save</button>
        <button type="button" class="btn bad xs" id="lbClearFaceBtn" style="display:none">Unassign</button>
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
const $$ = (s, r=document) => Array.from(r.querySelectorAll(s));

let INCLUDE_PEOPLE = new Set();
let EXCLUDE_PEOPLE = new Set();
let NAMED_PEOPLE = [];
let TOP_PLACES = [];
let SAVED_PLACES = [];
let SELECTED_PLACE = '';
let NEAR_FILTER = null;

// Separate item lists so Map Lightbox never clobbers Search grid state
let LAST_ITEMS = [];
let LB_ITEMS = [];
let CURRENT_LB_IDX = -1;
let LAST_HAS_MORE = false;
let LAST_NEXT_OFFSET = 0;
let LAST_TOTAL = 0;
let LAST_OCR_HINT_Q = '';
let LAST_GROUP_KEY = '';
let SEARCH_ABORT = null;
let SEARCH_SEQ = 0;
let LOADING_MORE = false;

// Navigation stack for Search -> Similar -> Burst -> Back
let VIEW_STACK = [];
let SUB_VIEW = null;

// Day View navigation state (clickable Lightbox/card date -> Prev/Next active day + ±3-day context + Back)
let DAY_NAV = null;         // { date, around, prev_date, prev_count, next_date, next_count, around_since, around_until, nearby_days, day_count }
let DAY_RETURN_STATE = null;
let DAY_NAV_SEQ = 0;
let DAY_FOCUS_SHA = '';

// Visual Recall Preset ('strict' | 'balanced' | 'broad' | 'custom')
const VIS_PRESETS = { strict: 0.065, balanced: 0.045, broad: 0.032 };
const VIS_LABELS = { strict: 'Strict', balanced: 'Balanced', broad: 'Broad' };
let VIS_MODE = (() => {
  try {
    const v = localStorage.getItem('pv.visMode');
    return Object.prototype.hasOwnProperty.call(VIS_PRESETS, v) ? v : 'balanced';
  } catch(_) { return 'balanced'; }
})();

// Grid density ('s' | 'm' | 'l') persisted in localStorage
const SIZE_ORDER = ['s', 'm', 'l'];
const SIZE_LABELS = { s: 'Small thumbnails', m: 'Medium thumbnails', l: 'Large thumbnails' };
let GRID_SIZE = (() => {
  try {
    const v = localStorage.getItem('pv.gridSize');
    return SIZE_ORDER.includes(v) ? v : 'm';
  } catch(_) { return 'm'; }
})();

// Map state
let MAP_INST = null;
let MAP_CLUSTER = null;
let MAP_TILE_STREET = null;
let MAP_TILE_SAT = null;
let MAP_IS_SAT = false;
let MAP_LOADED = false;
let MAP_PTS = [];
let MAP_VIEW_ITEMS = [];
let MAP_CLUSTER_FILTER = null;
let MAP_SHOW_LIMIT = 60;
let MAP_SUPPRESS_MOVE = false;
const LOCAL_CENTER = [39.976, -74.167];

const MONTHS = ['January','February','March','April','May','June','July','August','September','October','November','December'];
const MONTHS_S = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
const DAYS_S = ['Sun','Mon','Tue','Wed','Thu','Fri','Sat'];

function fmtDayLong(ymd){
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(ymd || ''));
  if (!m) return ymd || '';
  const dtObj = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  const wd = DAYS_S[dtObj.getDay()] || '';
  return `${wd}, ${MONTHS_S[Number(m[2]) - 1]} ${Number(m[3])}, ${m[1]}`;
}
function fmtDayCompact(ymd, refYear=''){
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(ymd || ''));
  if (!m) return ymd || '';
  const base = `${MONTHS_S[Number(m[2]) - 1]} ${Number(m[3])}`;
  return (refYear && m[1] === refYear) ? base : `${base} '${m[1].slice(2)}`;
}

function toast(msg){
  const t = $('#toast');
  t.textContent = msg;
  t.classList.add('on');
  clearTimeout(window._tt);
  window._tt = setTimeout(() => t.classList.remove('on'), 2600);
}
function esc(s){ return String(s ?? '').replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m])); }
function mediaUrl(relPath, w){
  const safe = String(relPath || '').split('/').map(seg => encodeURIComponent(seg)).join('/');
  return `/api/photo-vault/media/${safe}` + (w ? `?w=${w}` : '');
}
function fmtShortDate(ymd){
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(ymd || ''));
  if (!m) return ymd || '';
  return `${MONTHS_S[Number(m[2]) - 1] || m[2]} ${Number(m[3])}, ${m[1]}`;
}
function fmtMonthKey(ymd){
  const m = /^(\d{4})-(\d{2})/.exec(String(ymd || ''));
  return m ? `${m[1]}-${m[2]}` : '';
}
function fmtMonthLabel(ym){
  const m = /^(\d{4})-(\d{2})$/.exec(String(ym || ''));
  if (!m) return ym || 'Undated';
  return `${MONTHS[Number(m[2]) - 1] || m[2]} ${m[1]}`;
}
function fmtCompactCount(n){
  if (n >= 10000) return Math.round(n / 1000) + 'k';
  if (n >= 1000) return (n / 1000).toFixed(1).replace(/\.0$/, '') + 'k';
  return String(n);
}
function thumbWidthForSize(sz){
  // Unified pre-warmed w=360 WebP across S/M/Map/Spots (zero cache miss when toggling S<->M or Map); L uses w=640
  return sz === 'l' ? 640 : 360;
}
function initialsOf(name){
  const parts = String(name || '').trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return '?';
  return (parts[0][0] + (parts.length > 1 ? parts[parts.length - 1][0] : '')).toUpperCase();
}
function hasActiveSearchFilters(){
  return !!(
    $('#fSmart').value.trim() || $('#fVisual').value.trim() || $('#fOcr').value.trim() ||
    $('#fPlace').value.trim() || SELECTED_PLACE || $('#fSince').value || $('#fUntil').value ||
    $('#fKind').value || $('#fFav').checked || INCLUDE_PEOPLE.size || EXCLUDE_PEOPLE.size || NEAR_FILTER
  );
}

/* ---------- Thumbnail Density (S / M / L + Two-Finger Pinch & Trackpad Zoom) ---------- */
function applyGridSize(sz, announce=false){
  if (!SIZE_ORDER.includes(sz)) return;
  const changed = sz !== GRID_SIZE;
  GRID_SIZE = sz;
  try { localStorage.setItem('pv.gridSize', sz); } catch(_){}
  ['#resGrid', '#mapGrid'].forEach(sel => {
    const el = $(sel);
    if (!el) return;
    el.classList.remove('sz-s', 'sz-m', 'sz-l');
    el.classList.add('sz-' + sz);
  });
  $$('.zoom-btn').forEach(b => b.classList.toggle('on', b.dataset.sz === sz));
  if (changed && sz === 'l'){
    // Upgrade visible thumbs to crisp 640px in Large showcase mode
    $$('#resGrid img.tile-img, #mapGrid img.tile-img').forEach(img => {
      if (img.dataset.rel){
        const hi = mediaUrl(img.dataset.rel, 640);
        if (img.src && !img.src.includes('?w=640')) img.src = hi;
      }
    });
  }
  if (announce && changed) toast(SIZE_LABELS[sz]);
}
$$('.zoom-btn').forEach(btn => {
  btn.addEventListener('click', () => applyGridSize(btn.dataset.sz, false));
});
applyGridSize(GRID_SIZE, false);

function attachGridPinch(gridEl){
  if (!gridEl) return;
  let pinching = false;
  let d0 = 0;
  let wheelAcc = 0;
  let wheelTimer = null;

  gridEl.addEventListener('touchstart', e => {
    if (e.touches.length === 2){
      pinching = true;
      d0 = Math.hypot(e.touches[0].clientX - e.touches[1].clientX, e.touches[0].clientY - e.touches[1].clientY) || 1;
    }
  }, { passive: true });

  gridEl.addEventListener('touchmove', e => {
    if (!pinching || e.touches.length !== 2) return;
    e.preventDefault();
    const d = Math.hypot(e.touches[0].clientX - e.touches[1].clientX, e.touches[0].clientY - e.touches[1].clientY) || 1;
    const ratio = d / d0;
    const visualScale = Math.max(0.92, Math.min(1.08, 1 + (ratio - 1) * 0.25));
    gridEl.style.transform = `scale(${visualScale.toFixed(3)})`;
    const cur = SIZE_ORDER.indexOf(GRID_SIZE);
    if (ratio >= 1.24 && cur < SIZE_ORDER.length - 1){
      applyGridSize(SIZE_ORDER[cur + 1], true);
      d0 = d;
      gridEl.style.transform = '';
    } else if (ratio <= 0.78 && cur > 0){
      applyGridSize(SIZE_ORDER[cur - 1], true);
      d0 = d;
      gridEl.style.transform = '';
    }
  }, { passive: false });

  const endPinch = () => {
    if (pinching){
      pinching = false;
      gridEl.style.transform = '';
    }
  };
  gridEl.addEventListener('touchend', endPinch, { passive: true });
  gridEl.addEventListener('touchcancel', endPinch, { passive: true });

  // Trackpad pinch / Ctrl+Wheel on desktop
  gridEl.addEventListener('wheel', e => {
    if (!e.ctrlKey) return;
    e.preventDefault();
    wheelAcc += e.deltaY;
    clearTimeout(wheelTimer);
    wheelTimer = setTimeout(() => { wheelAcc = 0; }, 220);
    const cur = SIZE_ORDER.indexOf(GRID_SIZE);
    if (wheelAcc <= -35 && cur < SIZE_ORDER.length - 1){
      applyGridSize(SIZE_ORDER[cur + 1], true);
      wheelAcc = 0;
    } else if (wheelAcc >= 35 && cur > 0){
      applyGridSize(SIZE_ORDER[cur - 1], true);
      wheelAcc = 0;
    }
  }, { passive: false });
}
attachGridPinch($('#resGrid'));
attachGridPinch($('#mapGrid'));

/* ---------- Tab Switching ---------- */
$$('.tab').forEach(btn => {
  btn.addEventListener('click', () => {
    $$('.tab').forEach(b => b.classList.remove('on'));
    $$('.panel').forEach(p => p.classList.remove('on'));
    btn.classList.add('on');
    $('#tab-' + btn.dataset.tab).classList.add('on');
    if (btn.dataset.tab === 'people') loadClusters();
    if (btn.dataset.tab === 'map'){
      loadMapPins();
      renderSavedPlacesList();
      setTimeout(() => { if (MAP_INST) MAP_INST.invalidateSize(); }, 90);
    }
  });
});

/* ---------- Input & Sort Wiring ---------- */
function syncInputClear(){
  $('#btnInputClear').classList.toggle('on', $('#fSmart').value.length > 0);
}
$('#fSmart').addEventListener('input', syncInputClear);
$('#btnInputClear').addEventListener('click', () => {
  $('#fSmart').value = '';
  syncInputClear();
  $('#fSmart').focus();
  runSearch({ reset: true });
});

function syncVisControls(){
  const val = Number($('#fMinVis').value || VIS_PRESETS.balanced);
  const lbl = VIS_LABELS[VIS_MODE] ? `${VIS_LABELS[VIS_MODE]} (${val.toFixed(3)})` : `Custom (${val.toFixed(3)})`;
  $('#minVisVal').textContent = lbl;
  $$('.vis-btn').forEach(b => b.classList.toggle('on', b.dataset.vmode === VIS_MODE));
}
function applyVisualMode(mode, runNow=false){
  if (!Object.prototype.hasOwnProperty.call(VIS_PRESETS, mode)) return;
  VIS_MODE = mode;
  $('#fMinVis').value = VIS_PRESETS[mode].toFixed(3);
  try { localStorage.setItem('pv.visMode', mode); } catch(_){}
  syncVisControls();
  if (runNow) runSearch({ reset: true });
}
$$('.vis-btn').forEach(btn => {
  btn.addEventListener('click', () => {
    const inResBar = !!btn.closest('#visModeSeg');
    applyVisualMode(btn.dataset.vmode, inResBar);
  });
});
$('#fMinVis').addEventListener('input', () => {
  const v = Number($('#fMinVis').value);
  let matched = 'custom';
  for (const [k, tv] of Object.entries(VIS_PRESETS)){
    if (Math.abs(v - tv) < 0.001) matched = k;
  }
  VIS_MODE = matched;
  syncVisControls();
});
$('#btnTryBroad').addEventListener('click', () => applyVisualMode('broad', true));
applyVisualMode(VIS_MODE, false);

$('#fCollapseBursts').addEventListener('change', () => {
  if (DAY_NAV) fetchDayNavMeta(DAY_NAV.date);
  runSearch({ reset: true, preserveDayNav: !!DAY_NAV });
});
function syncSortStyle(){
  const s = $('#fSort');
  s.classList.toggle('active', s.value !== 'relevance');
}
$('#fSort').addEventListener('change', () => { syncSortStyle(); runSearch({ reset: true, preserveDayNav: !!DAY_NAV }); });

/* ---------- Back Button & Sub-View Stack ---------- */
window.addEventListener('popstate', () => {
  if ($('#lb').classList.contains('on')){
    closeLightbox();
    return;
  }
  if (VIEW_STACK.length > 0){
    popViewState(true);
    return;
  }
  if (DAY_NAV && DAY_RETURN_STATE){
    restoreDayReturnState(true);
  }
});

function updateSubViewBanner(){
  const ban = $('#subViewBanner');
  const sortEl = $('#fSort');
  if (!SUB_VIEW){
    ban.classList.remove('on');
    if (sortEl) sortEl.style.display = 'inline-block';
    renderDayNavBar();
    return;
  }
  ban.classList.add('on');
  if (sortEl) sortEl.style.display = 'none';
  $('#visModeSeg').classList.remove('on');
  $('#btnTryBroad').style.display = 'none';
  renderDayNavBar();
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
    visSegOn: $('#visModeSeg').classList.contains('on'),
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
  $('#visModeSeg').classList.toggle('on', !SUB_VIEW && !!prev.visSegOn);
  LAST_ITEMS = prev.items || [];
  LAST_HAS_MORE = !!prev.hasMore;
  LAST_NEXT_OFFSET = prev.nextOffset || 0;
  LAST_TOTAL = prev.total || LAST_ITEMS.length;
  $('#resMeta').textContent = prev.metaText || '';
  renderCards(LAST_ITEMS, false);
  updateLoadMore();
  requestAnimationFrame(() => window.scrollTo(0, prev.scrollY || 0));
}

$('#btnSubBack').addEventListener('click', () => popViewState(false));
$('#btnSubExit').addEventListener('click', () => {
  while (VIEW_STACK.length > 1) VIEW_STACK.pop();
  if (VIEW_STACK.length === 1) popViewState(false);
  else { SUB_VIEW = null; updateSubViewBanner(); runSearch({ reset: true }); }
});

/* ---------- Summary, People Chips, Places Chips, Saved Places ---------- */
async function loadSummary(){
  const d = await (await fetch('/api/photo-vault/summary')).json();
  const ls = d.live_status || {};
  const liveEl = $('#kpiLive');
  if (ls.layer && ls.layer !== 'complete' && ls.total){
    const pct = Math.min(100, Math.round((Number(ls.done || 0) * 100) / Math.max(1, Number(ls.total || 1))));
    const tag = ls.layer === 'siglip' ? 'Visual' : (ls.layer === 'faces' ? 'Faces' : 'OCR');
    $('#kpiLiveTxt').textContent = `${tag} ${pct}%`;
    liveEl.classList.add('on');
  } else {
    liveEl.classList.remove('on');
  }
  $('#kpiTotal').textContent = `${Number(d.total_photos || 0).toLocaleString()} photos · ${Number(d.places_indexed || 0).toLocaleString()} located`;
  $('#stDevId').textContent = d.syncthing_device_id || 'Not configured';
  NAMED_PEOPLE = d.named_people || [];
  const bn = $('#btnPplNamed');
  if (bn) bn.textContent = `Named (${NAMED_PEOPLE.length})`;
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
  $('#peopleDrawerSum').textContent = `People (${NAMED_PEOPLE.length})${activeCnt ? ' · ' + activeCnt + ' active' : ''}`;
  if (!NAMED_PEOPLE.length){
    box.innerHTML = '<span class="meta">No named people yet — name clusters in People.</span>';
    return;
  }
  box.innerHTML = NAMED_PEOPLE.slice(0, 24).map(p => {
    const inc = INCLUDE_PEOPLE.has(p.name);
    const exc = EXCLUDE_PEOPLE.has(p.name);
    const cls = (inc ? 'on' : (exc ? 'excl' : '')) + (p.avatar_crop ? ' has-av' : '');
    const pref = inc ? '✓ ' : (exc ? '✕ ' : '');
    const av = p.avatar_crop ? `<img class="chip-av" loading="lazy" src="${mediaUrl(p.avatar_crop)}" alt="">` : '';
    return `<button type="button" class="chip ${cls}" data-p="${esc(p.name)}">${av}${pref}${esc(p.name)} (${p.photos})</button>`;
  }).join('');
  box.querySelectorAll('[data-p]').forEach(el => {
    el.addEventListener('click', () => {
      const n = el.dataset.p;
      if (!INCLUDE_PEOPLE.has(n) && !EXCLUDE_PEOPLE.has(n)) INCLUDE_PEOPLE.add(n);
      else if (INCLUDE_PEOPLE.has(n)){ INCLUDE_PEOPLE.delete(n); EXCLUDE_PEOPLE.add(n); }
      else EXCLUDE_PEOPLE.delete(n);
      renderPeopleChips();
      runSearch({ reset: true });
    });
  });
}

function topPlaceQuery(pl){
  if (pl.venue_name){
    if (pl.place_city && pl.venue_name !== 'Home' && !pl.venue_name.toLowerCase().includes(pl.place_city.toLowerCase())){
      return `${pl.venue_name} ${pl.place_city}`;
    }
    return pl.venue_name;
  }
  if (pl.street_name && pl.place_city) return `${pl.street_name} ${pl.place_city}`;
  return pl.street_name || pl.place_city || pl.place_name || '';
}

function renderPlaceChips(){
  const drawer = $('#placesDrawer');
  const box = $('#placeChips');
  if (!TOP_PLACES.length){ drawer.style.display = 'none'; return; }
  drawer.style.display = 'block';
  $('#placesDrawerSum').textContent = `Places (${Math.min(14, TOP_PLACES.length)})${SELECTED_PLACE ? ' · ' + SELECTED_PLACE : ''}`;
  box.innerHTML = TOP_PLACES.slice(0, 14).map(pl => {
    const label = pl.place_name || pl.place_city || '';
    const qval = topPlaceQuery(pl);
    const on = SELECTED_PLACE && SELECTED_PLACE.toLowerCase() === qval.toLowerCase();
    return `<button type="button" class="chip ${on ? 'acc' : ''}" data-pl="${esc(qval)}">${esc(label)} (${pl.photos})</button>`;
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
  const sum = $('#savedPlacesSum');
  if (sum) sum.textContent = `Saved Friendly Places (${SAVED_PLACES.length})`;
  if (!box) return;
  if (!SAVED_PLACES.length){
    box.innerHTML = '<span class="meta">No saved places yet.</span>';
    return;
  }
  box.innerHTML = SAVED_PLACES.map(sp => `
    <span class="pill acc">
      <button type="button" style="background:none;border:none;color:inherit;cursor:pointer;padding:0;font:inherit" data-spjump="${esc(sp.name)}">📍 ${esc(sp.name)} (${Math.round(sp.radius_m)}m)</button>
      <button type="button" class="pill-x" data-spdel="${esc(sp.id)}" title="Remove">×</button>
    </span>
  `).join('');
  box.querySelectorAll('[data-spjump]').forEach(btn => {
    btn.addEventListener('click', () => jumpToPlace(btn.dataset.spjump, btn.dataset.spjump));
  });
  box.querySelectorAll('[data-spdel]').forEach(btn => {
    btn.addEventListener('click', async () => {
      const r = await (await fetch(`/api/photo-vault/saved-places/${encodeURIComponent(btn.dataset.spdel)}`, { method: 'DELETE' })).json();
      if (r.ok){ toast('Removed saved place & refreshed tags'); loadSummary(); MAP_LOADED = false; }
    });
  });
}

function renderActivePills(eff){
  const bar = $('#activePills');
  if (!eff){ bar.innerHTML = ''; bar.classList.remove('on'); return; }
  const pills = [];
  (eff.people || []).forEach(n => pills.push(`<span class="pill ok">✓ ${esc(n)} <button type="button" class="pill-x" data-rm="inc" data-val="${esc(n)}" aria-label="Remove">×</button></span>`));
  (eff.exclude_people || []).forEach(n => pills.push(`<span class="pill bad">✕ Not ${esc(n)} <button type="button" class="pill-x" data-rm="exc" data-val="${esc(n)}" aria-label="Remove">×</button></span>`));
  if (eff.place) pills.push(`<span class="pill acc">📍 ${esc(eff.place)} <button type="button" class="pill-x" data-rm="place" aria-label="Remove">×</button></span>`);
  if (NEAR_FILTER) pills.push(`<span class="pill warn">Near ${esc(NEAR_FILTER.label)} (${NEAR_FILTER.radius_m}m) <button type="button" class="pill-x" data-rm="near" aria-label="Remove">×</button></span>`);
  if (eff.ocr) pills.push(`<span class="pill purp">Text: ${esc(eff.ocr)} <button type="button" class="pill-x" data-rm="ocr" aria-label="Remove">×</button></span>`);
  if (eff.visual) pills.push(`<span class="pill acc">Visual: ${esc(eff.visual)} <button type="button" class="pill-x" data-rm="visual" aria-label="Remove">×</button></span>`);
  if (eff.since || eff.until) pills.push(`<span class="pill">${esc(eff.since || '…')} → ${esc(eff.until || '…')} <button type="button" class="pill-x" data-rm="date" aria-label="Remove">×</button></span>`);
  if (eff.media_kind) pills.push(`<span class="pill">Type: ${esc(eff.media_kind)} <button type="button" class="pill-x" data-rm="kind" aria-label="Remove">×</button></span>`);
  else if (eff.hide_screenshots) pills.push(`<span class="pill">Hide Screenshots <button type="button" class="pill-x" data-rm="kind" aria-label="Remove">×</button></span>`);
  if (eff.favorited_only) pills.push(`<span class="pill warn">★ Favorites <button type="button" class="pill-x" data-rm="fav" aria-label="Remove">×</button></span>`);
  if (pills.length > 1) pills.push(`<button type="button" class="btn ghost xs" id="btnPillClearAll">Clear all</button>`);
  bar.innerHTML = pills.join('');
  bar.classList.toggle('on', pills.length > 0);
  bar.querySelectorAll('[data-rm]').forEach(btn => {
    btn.addEventListener('click', () => {
      const k = btn.dataset.rm;
      if (k === 'inc') INCLUDE_PEOPLE.delete(btn.dataset.val);
      else if (k === 'exc') EXCLUDE_PEOPLE.delete(btn.dataset.val);
      else if (k === 'place'){ SELECTED_PLACE = ''; $('#fPlace').value = ''; }
      else if (k === 'near') NEAR_FILTER = null;
      else if (k === 'ocr') $('#fOcr').value = '';
      else if (k === 'visual') $('#fVisual').value = '';
      else if (k === 'date'){ $('#fSince').value = ''; $('#fUntil').value = ''; clearDayNavState(); }
      else if (k === 'kind') $('#fKind').value = '';
      else if (k === 'fav') $('#fFav').checked = false;
      if (['inc','exc','place','ocr','visual','date'].includes(k)) { $('#fSmart').value = ''; syncInputClear(); }
      renderPeopleChips(); renderPlaceChips();
      runSearch({ reset: true });
    });
  });
  const clr = $('#btnPillClearAll');
  if (clr) clr.addEventListener('click', clearAllFilters);
}

/* ---------- Photo Cards & Chronological Month Headers ---------- */
function buildPlaceJumpQuery(it){
  if (!it) return '';
  if (it.place_source === 'saved_place' && it.venue_name){
    const vn = it.venue_name.trim();
    const ct = (it.place_city || '').trim();
    if (vn.toLowerCase() === 'home' || !ct || vn.toLowerCase().includes(ct.toLowerCase())) return vn;
    return `${vn} ${ct}`;
  }
  const primary = (it.venue_name || it.street_name || '').trim();
  const city = (it.place_city || '').trim();
  if (primary && city && !primary.toLowerCase().includes(city.toLowerCase())) return `${primary} ${city}`;
  if (primary) return primary;
  if (city) return city;
  return String(it.place_name || '').replace(/·/g, ' ').replace(/,\s*[A-Z]{2}\b/, '').trim();
}

function cardHtml(it, idx, gridScope='search'){
  const w = thumbWidthForSize(GRID_SIZE);
  const src = mediaUrl(it.rel_path, w);
  const ppl = (it.people || []).map(n => `<span class="tag p">${esc(n)}</span>`).join('');
  const vtag = it.visual_score != null ? `<span class="tag">${Math.round(Number(it.visual_score) * 100)}%</span>` : '';
  const ftag = it.favorited ? `<span class="tag fav">★</span>` : '';
  const favDot = it.favorited ? `<span class="fav-dot" aria-label="Favorited">★</span>` : '';
  const shortPlace = it.venue_name || it.place_name || '';
  const pq = buildPlaceJumpQuery(it);
  const plBtn = it.place_name
    ? `<button type="button" class="card-place" data-jplace="${esc(pq)}" data-jlabel="${esc(it.place_name)}" title="Show all photos at ${esc(it.place_name)}">📍 ${esc(it.place_name)}</button>`
    : '';
  const ocr = it.ocr_text ? `<div class="ocr-snip">${esc(it.ocr_text.slice(0, 110))}</div>` : '';
  const canSim = it.siglip_idx != null && it.siglip_idx >= 0;
  const bsz = Number(it.burst_size || 1);
  const bbtn = (!SUB_VIEW && gridScope === 'search' && bsz > 1 && it.burst_group_id)
    ? `<button type="button" class="burst-btn" data-burst="${it.burst_group_id}" data-bidx="${idx}">+${bsz - 1}</button>` : '';
  const simBtn = (canSim && gridScope === 'search')
    ? `<button type="button" class="sim-btn" data-sim="${esc(it.sha256)}" data-sidx="${idx}" title="Find visually similar">Similar</button>` : '';

  return `<div class="card" data-sha="${esc(it.sha256)}">
    <div class="card-img-wrap" data-idx="${idx}">
      <img class="tile-img" loading="lazy" decoding="async" src="${src}" data-rel="${esc(it.rel_path)}" alt="${esc(it.orig_name || 'Photo')}" onload="this.classList.add('ok')">
      ${favDot}${bbtn}${simBtn}
      <div class="tile-scrim">
        <div class="tile-date">${esc(fmtShortDate(it.local_date))}</div>
        ${shortPlace ? `<div class="tile-place">${esc(shortPlace)}</div>` : ''}
      </div>
    </div>
    <div class="card-b">
      <div class="card-top">${it.local_date ? `<button type="button" class="card-date" data-jdate="${esc(it.local_date)}" data-jsha="${esc(it.sha256)}" title="Show all photos from ${esc(fmtShortDate(it.local_date))}">${esc(fmtShortDate(it.local_date))}</button>` : '<div class="card-date"></div>'}${plBtn}</div>
      ${(ftag || ppl || vtag) ? `<div class="card-tags">${ftag}${ppl}${vtag}</div>` : ''}
      ${ocr}
    </div>
  </div>`;
}

function hydrateLoadedImages(container){
  container.querySelectorAll('img.tile-img').forEach(img => {
    if (img.complete && img.naturalWidth > 0) img.classList.add('ok');
  });
}

function wireGridEvents(container, itemSource, gridScope='search'){
  container.querySelectorAll('.card-img-wrap[data-idx]').forEach(wrap => {
    wrap.onclick = () => openLightboxFrom(itemSource(), Number(wrap.dataset.idx));
  });
  container.querySelectorAll('[data-sim]').forEach(btn => {
    btn.onclick = e => {
      e.stopPropagation();
      const srcIt = itemSource()[Number(btn.dataset.sidx)];
      runSimilar(btn.dataset.sim, srcIt);
    };
  });
  container.querySelectorAll('[data-burst]').forEach(btn => {
    btn.onclick = e => {
      e.stopPropagation();
      const srcIt = itemSource()[Number(btn.dataset.bidx)];
      openBurstStack(Number(btn.dataset.burst), srcIt);
    };
  });
  container.querySelectorAll('[data-jplace]').forEach(btn => {
    btn.onclick = e => {
      e.stopPropagation();
      jumpToPlace(btn.dataset.jplace, btn.dataset.jlabel);
    };
  });
  container.querySelectorAll('[data-jdate]').forEach(btn => {
    btn.onclick = e => {
      e.stopPropagation();
      jumpToDay(btn.dataset.jdate, { focusSha: btn.dataset.jsha || '' });
    };
  });
  hydrateLoadedImages(container);
}

function shouldGroupByDate(items){
  if (SUB_VIEW) return false;
  if (DAY_NAV && !DAY_NAV.around) return false;
  const sortMode = $('#fSort').value || 'relevance';
  if (sortMode === 'newest' || sortMode === 'oldest') return true;
  // In default relevance mode, group by month whenever results are chronological (no visual score)
  return !(items && items.length && items[0].visual_score != null);
}

function renderCards(items, append=false){
  const grid = $('#resGrid');
  const chunk = items || [];
  const base = append ? LAST_ITEMS.length : 0;
  if (!append){
    LAST_ITEMS = chunk.slice();
    LAST_GROUP_KEY = '';
  } else {
    LAST_ITEMS = LAST_ITEMS.concat(chunk);
  }
  const groupDates = shouldGroupByDate(LAST_ITEMS);
  const groupByDay = !!(DAY_NAV && DAY_NAV.around);
  let html = '';
  chunk.forEach((it, i) => {
    const idx = base + i;
    if (groupDates){
      const dk = groupByDay ? String(it.local_date || '').slice(0, 10) : fmtMonthKey(it.local_date);
      if (dk && dk !== LAST_GROUP_KEY){
        LAST_GROUP_KEY = dk;
        const lbl = groupByDay ? fmtDayLong(dk) : fmtMonthLabel(dk);
        html += `<div class="date-hdr"><span>${esc(lbl)}</span></div>`;
      }
    }
    html += cardHtml(it, idx, 'search');
  });

  if (!append){
    grid.innerHTML = html || '<div class="meta" style="grid-column:1/-1;padding:24px 4px;text-align:center">No photos match these strict constraints.</div>';
  } else if (html){
    grid.insertAdjacentHTML('beforeend', html);
  }
  wireGridEvents(grid, () => LAST_ITEMS, 'search');
}

function showSkeletons(){
  const n = GRID_SIZE === 's' ? 24 : (GRID_SIZE === 'l' ? 8 : 15);
  $('#resGrid').innerHTML = Array.from({ length: n }, () => '<div class="skel"></div>').join('');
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

// Smooth Infinite Scroll
if ('IntersectionObserver' in window){
  const io = new IntersectionObserver(entries => {
    if (entries.some(e => e.isIntersecting) && LAST_HAS_MORE && !SUB_VIEW && !LOADING_MORE && $('#tab-search').classList.contains('on')){
      runSearch({ reset: false, preserveDayNav: !!DAY_NAV });
    }
  }, { rootMargin: '600px 0px' });
  io.observe($('#scrollSentinel'));
}

/* ---------- Clickable Place Jump ---------- */
function jumpToPlace(placeQuery, label){
  const q = String(placeQuery || '').trim();
  if (!q) return;
  closeLightbox();
  clearDayNavState();
  $('#fSmart').value = ''; syncInputClear();
  $('#fVisual').value = ''; $('#fOcr').value = '';
  $('#fSince').value = ''; $('#fUntil').value = ''; $('#fKind').value = '';
  $('#fFav').checked = false;
  INCLUDE_PEOPLE.clear(); EXCLUDE_PEOPLE.clear(); NEAR_FILTER = null;
  $('#askAiBox').classList.remove('on');
  $('#btnToggleAskAi').classList.remove('on');
  SELECTED_PLACE = q;
  $('#fPlace').value = q;
  renderPeopleChips();
  renderPlaceChips();
  document.querySelector('[data-tab="search"]').click();
  window.scrollTo({ top: 0, behavior: 'smooth' });
  toast(`Showing all photos at ${label || q}`);
  runSearch({ reset: true });
}

/* ---------- Clickable Day View (All Photos That Day + Prev/Next Active Day + ±3 Days + Back) ---------- */
function captureSearchReturnState(){
  const activeTabBtn = document.querySelector('.tab.on');
  return {
    tab: activeTabBtn ? activeTabBtn.dataset.tab : 'search',
    smart: $('#fSmart').value,
    visual: $('#fVisual').value,
    ocr: $('#fOcr').value,
    place: $('#fPlace').value,
    selectedPlace: SELECTED_PLACE,
    since: $('#fSince').value,
    until: $('#fUntil').value,
    kind: $('#fKind').value,
    sort: $('#fSort').value,
    fav: $('#fFav').checked,
    collapseBursts: $('#fCollapseBursts').checked,
    inc: Array.from(INCLUDE_PEOPLE),
    exc: Array.from(EXCLUDE_PEOPLE),
    near: NEAR_FILTER ? { ...NEAR_FILTER } : null,
    scrollY: window.scrollY || 0,
  };
}

function clearDayNavState(){
  DAY_NAV = null;
  DAY_RETURN_STATE = null;
  DAY_FOCUS_SHA = '';
  renderDayNavBar();
}

function renderDayNavBar(){
  const bar = $('#dayNavBar');
  const lbRow = $('#lbDayRow');
  if (!DAY_NAV || SUB_VIEW){
    bar.classList.remove('on');
    if (lbRow) lbRow.classList.remove('on');
    return;
  }
  bar.classList.add('on');
  const ymd = DAY_NAV.date;
  const yr = ymd.slice(0, 4);
  $('#dayPickerInp').value = ymd;
  if (DAY_NAV.around && DAY_NAV.around_since && DAY_NAV.around_until){
    $('#btnDayTitle').textContent = `📅 ${fmtDayCompact(DAY_NAV.around_since, yr)} – ${fmtDayCompact(DAY_NAV.around_until, yr)}`;
    $('#btnDayAround').textContent = 'Single Day';
    $('#btnDayAround').classList.add('acc');
    $('#dayNavCount').textContent = `±3 days around ${fmtDayCompact(ymd, yr)}`;
  } else {
    $('#btnDayTitle').textContent = `📅 ${fmtDayLong(ymd)}`;
    $('#btnDayAround').textContent = '±3 Days';
    $('#btnDayAround').classList.remove('acc');
    const dc = DAY_NAV.day_count;
    $('#dayNavCount').textContent = dc != null ? `${Number(dc).toLocaleString()} photo${dc === 1 ? '' : 's'} on this day` : '';
  }

  const prevBtn = $('#btnDayPrev');
  const nextBtn = $('#btnDayNext');
  if (DAY_NAV.prev_date){
    prevBtn.disabled = false;
    prevBtn.textContent = `‹ ${fmtDayCompact(DAY_NAV.prev_date, yr)}`;
    prevBtn.title = `Previous active day: ${fmtDayLong(DAY_NAV.prev_date)} (${DAY_NAV.prev_count} photo${DAY_NAV.prev_count === 1 ? '' : 's'})`;
  } else {
    prevBtn.disabled = true;
    prevBtn.textContent = '‹ Oldest';
    prevBtn.title = 'No earlier photos in library';
  }
  if (DAY_NAV.next_date){
    nextBtn.disabled = false;
    nextBtn.textContent = `${fmtDayCompact(DAY_NAV.next_date, yr)} ›`;
    nextBtn.title = `Next active day: ${fmtDayLong(DAY_NAV.next_date)} (${DAY_NAV.next_count} photo${DAY_NAV.next_count === 1 ? '' : 's'})`;
  } else {
    nextBtn.disabled = true;
    nextBtn.textContent = 'Newest ›';
    nextBtn.title = 'No later photos in library';
  }

  // Sync optional Lightbox prev/next day bar when viewing a photo inside Day View
  if (lbRow){
    const showLbRow = $('#lb').classList.contains('on') && !DAY_NAV.around;
    lbRow.classList.toggle('on', showLbRow);
    const lbP = $('#lbDayPrev'), lbN = $('#lbDayNext');
    if (lbP){
      lbP.disabled = !DAY_NAV.prev_date;
      lbP.textContent = DAY_NAV.prev_date ? `‹ ${fmtDayCompact(DAY_NAV.prev_date, yr)}` : '‹ Oldest';
    }
    if (lbN){
      lbN.disabled = !DAY_NAV.next_date;
      lbN.textContent = DAY_NAV.next_date ? `${fmtDayCompact(DAY_NAV.next_date, yr)} ›` : 'Newest ›';
    }
  }

  // Nearby active days horizontal pill strip
  const strip = $('#dayNearbyStrip');
  const nb = DAY_NAV.nearby_days || [];
  if (nb.length > 1){
    strip.style.display = 'flex';
    strip.innerHTML = nb.map(item => {
      const isCur = item.date === ymd && !DAY_NAV.around;
      return `<button type="button" class="day-chip ${isCur ? 'on' : ''}" data-daychip="${esc(item.date)}">${esc(fmtDayCompact(item.date, yr))} (${Number(item.count || 0)})</button>`;
    }).join('');
    strip.querySelectorAll('[data-daychip]').forEach(btn => {
      btn.addEventListener('click', () => jumpToDay(btn.dataset.daychip, { preserveReturn: true }));
    });
    const activeEl = strip.querySelector('.day-chip.on');
    if (activeEl && activeEl.scrollIntoView){
      try { activeEl.scrollIntoView({ behavior: 'smooth', inline: 'center', block: 'nearest' }); } catch(_){}
    }
  } else {
    strip.style.display = 'none';
    strip.innerHTML = '';
  }

  $('#btnDayBack').style.display = DAY_RETURN_STATE ? 'inline-flex' : 'none';
}

async function fetchDayNavMeta(ymd){
  const seq = ++DAY_NAV_SEQ;
  const cb = $('#fCollapseBursts').checked ? '1' : '0';
  try {
    const r = await (await fetch(`/api/photo-vault/day-nav?date=${encodeURIComponent(ymd)}&collapse_bursts=${cb}`)).json();
    if (seq !== DAY_NAV_SEQ || !DAY_NAV || DAY_NAV.date !== ymd) return;
    if (r && r.ok){
      DAY_NAV = { ...DAY_NAV, ...r };
      renderDayNavBar();
    }
  } catch(_){}
}

async function jumpToDay(ymd, opts={}){
  const clean = String(ymd || '').trim().slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(clean)) return;
  const keepLbOpen = !!opts.keepLightboxOpen;
  const preserveReturn = !!opts.preserveReturn;
  const wasInDay = !!DAY_NAV;

  if (!preserveReturn && !wasInDay){
    DAY_RETURN_STATE = captureSearchReturnState();
    try { history.pushState({ pvDay: clean }, ''); } catch(_){}
  }
  if (!keepLbOpen) closeLightbox();

  const around = !!opts.around;
  DAY_FOCUS_SHA = opts.focusSha || '';
  DAY_NAV = {
    ...(DAY_NAV && DAY_NAV.date === clean ? DAY_NAV : {}),
    date: clean,
    around,
  };

  // Clear interfering constraints so user sees EVERY photo taken on that day
  $('#fSmart').value = ''; syncInputClear();
  $('#fVisual').value = ''; $('#fOcr').value = '';
  $('#fPlace').value = ''; SELECTED_PLACE = '';
  $('#fKind').value = ''; $('#fFav').checked = false;
  INCLUDE_PEOPLE.clear(); EXCLUDE_PEOPLE.clear(); NEAR_FILTER = null;
  $('#askAiBox').classList.remove('on');
  $('#btnToggleAskAi').classList.remove('on');

  if (around && DAY_NAV.around_since && DAY_NAV.around_until){
    $('#fSince').value = DAY_NAV.around_since;
    $('#fUntil').value = DAY_NAV.around_until;
  } else {
    $('#fSince').value = clean;
    $('#fUntil').value = clean;
  }
  renderPeopleChips();
  renderPlaceChips();
  if (!$('#tab-search').classList.contains('on')){
    document.querySelector('[data-tab="search"]').click();
  }
  renderDayNavBar();
  fetchDayNavMeta(clean);

  await runSearch({ reset: true, preserveDayNav: true });
  if (keepLbOpen){
    if (LAST_ITEMS.length){
      openLightboxFrom(LAST_ITEMS, 0);
      renderDayNavBar();
    } else {
      closeLightbox();
    }
  } else if (DAY_FOCUS_SHA){
    const targetCard = $(`#resGrid .card[data-sha="${CSS.escape(DAY_FOCUS_SHA)}"]`);
    if (targetCard){
      targetCard.classList.add('jump-hi');
      targetCard.scrollIntoView({ behavior: 'smooth', block: 'center' });
      setTimeout(() => targetCard.classList.remove('jump-hi'), 2400);
    } else {
      window.scrollTo({ top: 0, behavior: 'smooth' });
    }
    DAY_FOCUS_SHA = '';
  } else {
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }
}

function restoreDayReturnState(fromPop=false){
  const st = DAY_RETURN_STATE;
  clearDayNavState();
  if (!st){
    $('#fSince').value = ''; $('#fUntil').value = '';
    runSearch({ reset: true });
    return;
  }
  $('#fSmart').value = st.smart || ''; syncInputClear();
  $('#fVisual').value = st.visual || '';
  $('#fOcr').value = st.ocr || '';
  $('#fPlace').value = st.place || '';
  SELECTED_PLACE = st.selectedPlace || '';
  $('#fSince').value = st.since || '';
  $('#fUntil').value = st.until || '';
  $('#fKind').value = st.kind || '';
  $('#fSort').value = st.sort || 'relevance'; syncSortStyle();
  $('#fFav').checked = !!st.fav;
  $('#fCollapseBursts').checked = st.collapseBursts !== false;
  INCLUDE_PEOPLE = new Set(st.inc || []);
  EXCLUDE_PEOPLE = new Set(st.exc || []);
  NEAR_FILTER = st.near ? { ...st.near } : null;
  renderPeopleChips();
  renderPlaceChips();
  if (st.tab && st.tab !== 'search'){
    const tb = document.querySelector(`[data-tab="${st.tab}"]`);
    if (tb) tb.click();
  }
  runSearch({ reset: true }).then(() => {
    requestAnimationFrame(() => window.scrollTo(0, st.scrollY || 0));
  });
}

$('#btnDayPrev').addEventListener('click', () => {
  if (DAY_NAV && DAY_NAV.prev_date) jumpToDay(DAY_NAV.prev_date, { preserveReturn: true });
});
$('#btnDayNext').addEventListener('click', () => {
  if (DAY_NAV && DAY_NAV.next_date) jumpToDay(DAY_NAV.next_date, { preserveReturn: true });
});
$('#lbDayPrev').addEventListener('click', () => {
  if (DAY_NAV && DAY_NAV.prev_date) jumpToDay(DAY_NAV.prev_date, { preserveReturn: true, keepLightboxOpen: true });
});
$('#lbDayNext').addEventListener('click', () => {
  if (DAY_NAV && DAY_NAV.next_date) jumpToDay(DAY_NAV.next_date, { preserveReturn: true, keepLightboxOpen: true });
});
$('#btnDayTitle').addEventListener('click', () => {
  const inp = $('#dayPickerInp');
  if (inp.showPicker) { try { inp.showPicker(); return; } catch(_){} }
  inp.focus(); inp.click();
});
$('#dayPickerInp').addEventListener('change', () => {
  const v = $('#dayPickerInp').value;
  if (v) jumpToDay(v, { preserveReturn: true });
});
$('#btnDayAround').addEventListener('click', () => {
  if (!DAY_NAV) return;
  const wantAround = !DAY_NAV.around;
  if (wantAround && (!DAY_NAV.around_since || !DAY_NAV.around_until)){
    const d0 = new Date(DAY_NAV.date + 'T12:00:00');
    const a1 = new Date(d0.getTime() - 3 * 86400000).toISOString().slice(0, 10);
    const a2 = new Date(d0.getTime() + 3 * 86400000).toISOString().slice(0, 10);
    DAY_NAV.around_since = a1; DAY_NAV.around_until = a2;
  }
  jumpToDay(DAY_NAV.date, { preserveReturn: true, around: wantAround });
});
$('#btnDayBack').addEventListener('click', () => restoreDayReturnState(false));
$('#btnDayExit').addEventListener('click', () => {
  clearDayNavState();
  $('#fSince').value = ''; $('#fUntil').value = '';
  runSearch({ reset: true });
});

// Desktop keyboard shortcuts when browsing Day View: [ = Prev Day, ] = Next Day
document.addEventListener('keydown', e => {
  if (!DAY_NAV || $('#lb').classList.contains('on')) return;
  if (e.target && (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA' || e.target.tagName === 'SELECT')) return;
  if (e.key === '[' && DAY_NAV.prev_date){ e.preventDefault(); jumpToDay(DAY_NAV.prev_date, { preserveReturn: true }); }
  else if (e.key === ']' && DAY_NAV.next_date){ e.preventDefault(); jumpToDay(DAY_NAV.next_date, { preserveReturn: true }); }
});

/* ---------- Cinema Lightbox + Pinch/Double-Tap Zoom + Swipe Gestures ---------- */
let LB_SCALE = 1, LB_TX = 0, LB_TY = 0;
function applyLbTransform(animate=false){
  const img = $('#lbImg');
  img.classList.toggle('dragging', !animate);
  if (LB_SCALE <= 1.01){
    LB_SCALE = 1; LB_TX = 0; LB_TY = 0;
    img.style.transform = '';
    $('#lbZoomHint').classList.remove('on');
    requestAnimationFrame(positionLbFaceBox);
  } else {
    hideLbFaceBox();
    img.style.transform = `translate3d(${LB_TX.toFixed(1)}px, ${LB_TY.toFixed(1)}px, 0) scale(${LB_SCALE.toFixed(3)})`;
    $('#lbZoomHint').textContent = `${LB_SCALE.toFixed(1)}×`;
    $('#lbZoomHint').classList.add('on');
    // When zoomed deep (>=2x), seamlessly upgrade preview from 1440px WebP to the untouched original
    if (LB_SCALE >= 2.0 && img.dataset.fullSrc && img.dataset.upgraded !== '1'){
      img.dataset.upgraded = '1';
      const origUrl = img.dataset.fullSrc;
      const hi = new Image();
      hi.onload = () => { if ($('#lbImg').dataset.fullSrc === origUrl) $('#lbImg').src = origUrl; };
      hi.src = origUrl;
    }
  }
}
function resetLbZoom(){ LB_SCALE = 1; LB_TX = 0; LB_TY = 0; applyLbTransform(true); }

function toggleLbPanel(id){
  ['#lbPeoplePanel', '#lbPinPanel', '#lbOcrPanel'].forEach(sel => {
    if (sel === id) $(sel).classList.toggle('on');
    else $(sel).classList.remove('on');
  });
}

function preloadNeighbor(idx){
  if (idx >= 0 && idx < LB_ITEMS.length && LB_ITEMS[idx] && LB_ITEMS[idx].rel_path){
    const pre = new Image();
    pre.src = mediaUrl(LB_ITEMS[idx].rel_path, 1440);
  }
}

function openLightboxFrom(list, idx){
  LB_ITEMS = list || [];
  openLightboxAt(idx);
}

function openLightboxAt(idx){
  if (idx < 0 || idx >= LB_ITEMS.length) return;
  CURRENT_LB_IDX = idx;
  const it = LB_ITEMS[idx];
  const wasClosed = !$('#lb').classList.contains('on');
  resetLbZoom();
  const lbImg = $('#lbImg');
  lbImg.dataset.fullSrc = mediaUrl(it.rel_path);
  lbImg.dataset.upgraded = '0';
  lbImg.src = mediaUrl(it.rel_path, 1440);
  preloadNeighbor(idx + 1);
  preloadNeighbor(idx - 1);

  $('#lbPrev').style.display = idx > 0 ? 'flex' : 'none';
  $('#lbNext').style.display = idx < LB_ITEMS.length - 1 ? 'flex' : 'none';
  const topMeta = $('#lbTopMeta');
  const ymd = /^\d{4}-\d{2}-\d{2}/.test(String(it.local_date || '')) ? String(it.local_date).slice(0, 10) : '';
  if (ymd){
    const lbl = fmtShortDate(ymd);
    topMeta.innerHTML = `<span class="lb-cnt">${idx + 1}/${LB_ITEMS.length}</span><button type="button" class="lb-date-btn" id="lbDateJump" data-lbdate="${esc(ymd)}" title="Show all photos from ${esc(lbl)}">📅 ${esc(lbl)}</button>`;
    const dbtn = $('#lbDateJump');
    if (dbtn){
      dbtn.addEventListener('click', () => {
        if (DAY_NAV && DAY_NAV.date === ymd && !DAY_NAV.around){
          closeLightbox();
        } else {
          jumpToDay(ymd, { focusSha: it.sha256 });
        }
      });
    }
  } else {
    topMeta.textContent = `${idx + 1} / ${LB_ITEMS.length}`;
  }
  const lbDayRow = $('#lbDayRow');
  if (lbDayRow){
    lbDayRow.classList.toggle('on', !!(DAY_NAV && !DAY_NAV.around && !SUB_VIEW));
  }

  // Clickable Primary Location
  const gpsTag = (it.gps_source && it.gps_source !== 'exif') ? ` (${it.gps_source})` : '';
  const capBox = $('#lbCap');
  if (it.place_name){
    const pq = buildPlaceJumpQuery(it);
    capBox.innerHTML = `<button type="button" class="lb-place-btn" data-jplace="${esc(pq)}" data-jlabel="${esc(it.place_name)}" title="Show all photos taken here">📍 ${esc(it.place_name + gpsTag)}</button>`;
    capBox.style.display = 'flex';
    capBox.querySelectorAll('[data-jplace]').forEach(btn => {
      btn.addEventListener('click', () => jumpToPlace(btn.dataset.jplace, btn.dataset.jlabel));
    });
  } else {
    capBox.innerHTML = '';
    capBox.style.display = 'none';
  }

  // Clickable Street & Nearby Strip-Mall Venue Pills (skip redundant Saved Place aliases like Home/House/My House)
  const nbBox = $('#lbNearby');
  const nbParts = (it.place_source === 'saved_place')
    ? []
    : String(it.nearby_places || '').split('|').map(s => s.trim()).filter(Boolean);
  const city = (it.place_city || '').trim();
  if (nbParts.length || it.street_name){
    const chips = [];
    if (it.street_name){
      const sq = (city && !it.street_name.toLowerCase().includes(city.toLowerCase())) ? `${it.street_name} ${city}` : it.street_name;
      chips.push(`<button type="button" class="pill lb-jump-chip" data-jplace="${esc(sq)}" data-jlabel="${esc(it.street_name)}">🛣 ${esc(it.street_name)}</button>`);
    }
    nbParts.forEach(v => {
      const vq = (city && !v.toLowerCase().includes(city.toLowerCase())) ? `${v} ${city}` : v;
      chips.push(`<button type="button" class="pill acc lb-jump-chip" data-jplace="${esc(vq)}" data-jlabel="${esc(v)}">Nearby: ${esc(v)}</button>`);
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

  const subParts = [(it.people || []).join(', '), it.album_name ? ('Album: ' + it.album_name) : '', it.orig_name].filter(Boolean);
  $('#lbSubline').textContent = subParts.join(' · ');

  if (it.ocr_text){
    $('#lbOcr').textContent = it.ocr_text;
    $('#lbOcrBtn').style.display = 'inline-flex';
  } else {
    $('#lbOcr').textContent = '';
    $('#lbOcrBtn').style.display = 'none';
  }
  $('#lbDownload').href = mediaUrl(it.rel_path);
  $('#lbDownload').setAttribute('download', it.orig_name || 'photo.jpg');

  const hasGps = it.lat != null && it.lon != null;
  if (hasGps){
    $('#lbMaps').href = `https://www.google.com/maps?q=${encodeURIComponent(it.lat + ',' + it.lon)}`;
    $('#lbMaps').style.display = 'inline-flex';
    $('#lbPinPlaceBtn').style.display = 'inline-flex';
    $('#lbPinName').value = '';
    $('#lbPinTown').value = it.place_city ? `${it.place_city}, NJ` : (it.place_name || '');
  } else {
    $('#lbMaps').style.display = 'none';
    $('#lbPinPlaceBtn').style.display = 'none';
  }
  const bsz = Number(it.burst_size || 1);
  if (bsz > 1 && it.burst_group_id){
    $('#lbBurstBtn').textContent = `Burst (${bsz})`;
    $('#lbBurstBtn').style.display = 'inline-flex';
  } else {
    $('#lbBurstBtn').style.display = 'none';
  }
  $('#lbSimilar').style.display = (it.siglip_idx != null && it.siglip_idx >= 0) ? 'inline-flex' : 'none';
  ['#lbPeoplePanel', '#lbPinPanel', '#lbOcrPanel'].forEach(s => $(s).classList.remove('on'));
  LB_FACES = [];
  LB_SEL_FACE_ID = null;
  hideLbFaceBox();
  renderLbPeopleChips(it);
  $('#lb').classList.add('on');
  document.body.style.overflow = 'hidden';
  if (wasClosed){
    try { history.pushState({ lbOpen: true }, ''); } catch(_){}
  }
}

function closeLightbox(){
  $('#lb').classList.remove('on');
  document.body.style.overflow = '';
  hideLbFaceBox();
  resetLbZoom();
}

function stepLightbox(delta){
  const n = CURRENT_LB_IDX + delta;
  if (n >= 0 && n < LB_ITEMS.length) openLightboxAt(n);
}

$('#lbClose').addEventListener('click', closeLightbox);
$('#lbPrev').addEventListener('click', () => stepLightbox(-1));
$('#lbNext').addEventListener('click', () => stepLightbox(1));
$('#lbOcrBtn').addEventListener('click', () => toggleLbPanel('#lbOcrPanel'));

// Lightbox double-tap / double-click / pinch-zoom / pan / swipe-next / swipe-down-dismiss
(() => {
  const stage = $('#lbStage');
  let mode = '';
  let sx = 0, sy = 0, stx = 0, sty = 0, d0 = 0, s0 = 1, lastTap = 0;

  stage.addEventListener('dblclick', e => {
    if (e.target.closest('button')) return;
    if (LB_SCALE > 1.05) resetLbZoom();
    else { LB_SCALE = 2.5; LB_TX = 0; LB_TY = 0; applyLbTransform(true); }
  });

  stage.addEventListener('touchstart', e => {
    if (e.target.closest('button')) return;
    if (e.touches.length === 2){
      mode = 'pinch';
      d0 = Math.hypot(e.touches[0].clientX - e.touches[1].clientX, e.touches[0].clientY - e.touches[1].clientY) || 1;
      s0 = LB_SCALE;
    } else if (e.touches.length === 1){
      const now = Date.now();
      if (now - lastTap < 290){
        lastTap = 0;
        if (LB_SCALE > 1.05) resetLbZoom();
        else { LB_SCALE = 2.5; LB_TX = 0; LB_TY = 0; applyLbTransform(true); }
        mode = '';
        return;
      }
      lastTap = now;
      sx = e.touches[0].clientX; sy = e.touches[0].clientY;
      stx = LB_TX; sty = LB_TY;
      mode = LB_SCALE > 1.05 ? 'pan' : 'swipe';
    }
  }, { passive: true });

  stage.addEventListener('touchmove', e => {
    if (mode === 'pinch' && e.touches.length === 2){
      const d = Math.hypot(e.touches[0].clientX - e.touches[1].clientX, e.touches[0].clientY - e.touches[1].clientY) || 1;
      LB_SCALE = Math.max(1, Math.min(4.2, s0 * (d / d0)));
      applyLbTransform(false);
    } else if (mode === 'pan' && e.touches.length === 1){
      LB_TX = stx + (e.touches[0].clientX - sx);
      LB_TY = sty + (e.touches[0].clientY - sy);
      applyLbTransform(false);
    }
  }, { passive: true });

  stage.addEventListener('touchend', e => {
    if (mode === 'swipe' && e.changedTouches.length === 1){
      const dx = e.changedTouches[0].clientX - sx;
      const dy = e.changedTouches[0].clientY - sy;
      if (Math.abs(dx) > 48 && Math.abs(dx) > Math.abs(dy) * 1.2){
        stepLightbox(dx < 0 ? 1 : -1);
      } else if (dy > 95 && Math.abs(dy) > Math.abs(dx) * 1.4){
        closeLightbox();
      }
    }
    mode = '';
  }, { passive: true });
})();

document.addEventListener('keydown', e => {
  if (!$('#lb').classList.contains('on')) return;
  if (e.target && (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA')) return;
  if (e.key === 'Escape') closeLightbox();
  else if (e.key === 'ArrowLeft') stepLightbox(-1);
  else if (e.key === 'ArrowRight') stepLightbox(1);
});

/* ---------- Lightbox Per-Face Tagger (Highlight Box + 1-Tap Chips + Zero Auto-Keyboard) ---------- */
let LB_FACES = [];
let LB_SEL_FACE_ID = null;

function hideLbFaceBox(){
  const fb = $('#lbFaceBox');
  if (fb) fb.classList.remove('on');
}

function positionLbFaceBox(){
  const fb = $('#lbFaceBox');
  const img = $('#lbImg');
  const stage = $('#lbStage');
  if (!fb || !img || !stage || !$('#lbPeoplePanel').classList.contains('on') || LB_SCALE > 1.05){
    hideLbFaceBox();
    return;
  }
  const f = LB_FACES.find(x => x.face_id === LB_SEL_FACE_ID);
  if (!f){ hideLbFaceBox(); return; }
  const ir = img.getBoundingClientRect();
  const sr = stage.getBoundingClientRect();
  if (!ir.width || !ir.height){ hideLbFaceBox(); return; }
  const left = (ir.left - sr.left) + f.x1 * ir.width;
  const top = (ir.top - sr.top) + f.y1 * ir.height;
  const w = Math.max(18, (f.x2 - f.x1) * ir.width);
  const h = Math.max(18, (f.y2 - f.y1) * ir.height);
  fb.style.left = left.toFixed(1) + 'px';
  fb.style.top = top.toFixed(1) + 'px';
  fb.style.width = w.toFixed(1) + 'px';
  fb.style.height = h.toFixed(1) + 'px';
  $('#lbFaceTag').textContent = f.person_name || `Face #${LB_FACES.indexOf(f) + 1}`;
  fb.classList.add('on');
}
$('#lbImg').addEventListener('load', () => requestAnimationFrame(positionLbFaceBox));
window.addEventListener('resize', () => { if ($('#lbPeoplePanel').classList.contains('on')) positionLbFaceBox(); });

function renderLbPeopleChips(it){
  const box = $('#lbPeopleChips');
  const ppl = it.people || [];
  if (LB_FACES.length > 0){
    // Show only whole-photo tags that aren't already shown on a face tile (keeps panel compact)
    const faceNames = new Set(LB_FACES.map(f => (f.person_name || '').toLowerCase()).filter(Boolean));
    const extras = ppl.filter(n => !faceNames.has(n.toLowerCase()));
    box.innerHTML = extras.map(n =>
      `<span class="pill ok">${esc(n)} <button type="button" class="pill-x" data-rmp="${esc(n)}" title="Remove tag">×</button></span>`
    ).join('');
    box.style.display = extras.length ? 'flex' : 'none';
  } else {
    box.style.display = 'flex';
    box.innerHTML = ppl.map(n =>
      `<span class="pill ok">${esc(n)} <button type="button" class="pill-x" data-rmp="${esc(n)}" title="Remove tag">×</button></span>`
    ).join('') || '<span class="meta">No faces detected — tap a name chip or type below to tag this photo.</span>';
  }
  box.querySelectorAll('[data-rmp]').forEach(btn => {
    btn.addEventListener('click', async () => {
      const r = await (await fetch(`/api/photo-vault/photos/${encodeURIComponent(it.sha256)}/people`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: btn.dataset.rmp, remove: true })
      })).json();
      if (r.ok){
        it.people = r.people || [];
        updateLbSubline(it);
        renderLbPeopleChips(it);
        toast(`Removed ${btn.dataset.rmp}`);
        loadSummary();
      }
    });
  });
}

function updateLbSubline(it){
  const subParts = [(it.people || []).join(', '), it.album_name ? ('Album: ' + it.album_name) : '', it.orig_name].filter(Boolean);
  $('#lbSubline').textContent = subParts.join(' · ');
}

function renderLbQuickPeople(it, filterQ=''){
  const qbox = $('#lbQuickPeople');
  const selFace = LB_FACES.find(f => f.face_id === LB_SEL_FACE_ID);
  const fq = String(filterQ || '').trim().toLowerCase();
  const list = fq
    ? NAMED_PEOPLE.filter(p => p.name.toLowerCase().includes(fq)).slice(0, 16)
    : NAMED_PEOPLE.slice(0, 14);
  qbox.innerHTML = list.map(p => {
    const isCur = selFace && selFace.person_name && selFace.person_name.toLowerCase() === p.name.toLowerCase();
    const av = p.avatar_crop ? `<img class="chip-av" loading="lazy" src="${mediaUrl(p.avatar_crop)}" alt="">` : '';
    return `<button type="button" class="chip ${p.avatar_crop ? 'has-av' : ''} ${isCur ? 'on' : ''}" data-qname="${esc(p.name)}">${av}${esc(p.name)}</button>`;
  }).join('');
  qbox.querySelectorAll('[data-qname]').forEach(btn => {
    btn.addEventListener('click', () => assignSelectedOrPhotoPerson(it, btn.dataset.qname));
  });
}

function renderLbFacesUI(it){
  const strip = $('#lbFaceStrip');
  const promptEl = $('#lbFacePrompt');
  const clrBtn = $('#lbClearFaceBtn');
  if (!LB_FACES.length){
    strip.style.display = 'none';
    strip.innerHTML = '';
    promptEl.textContent = '1-tap a person below (or type a new name) to tag this photo:';
    clrBtn.style.display = 'none';
    hideLbFaceBox();
    renderLbQuickPeople(it);
    renderLbPeopleChips(it);
    return;
  }
  if (!LB_FACES.some(f => f.face_id === LB_SEL_FACE_ID)){
    const firstUnk = LB_FACES.find(f => !f.person_name);
    LB_SEL_FACE_ID = (firstUnk || LB_FACES[0]).face_id;
  }
  const selIdx = LB_FACES.findIndex(f => f.face_id === LB_SEL_FACE_ID);
  const selFace = LB_FACES[selIdx];
  const unkCnt = LB_FACES.filter(f => !f.person_name).length;
  promptEl.textContent = `Face ${selIdx + 1} of ${LB_FACES.length}${unkCnt ? ` (${unkCnt} unnamed)` : ' (all named)'} — 1-tap a name chip below:`;
  strip.style.display = 'flex';
  strip.innerHTML = LB_FACES.map((f, i) => {
    const isSel = f.face_id === LB_SEL_FACE_ID;
    const lbl = f.person_name || `Face ${i + 1}`;
    const imgSrc = f.crop_rel ? mediaUrl(f.crop_rel) : mediaUrl(it.rel_path, 360);
    return `<button type="button" class="lb-face-tile ${isSel ? 'sel' : ''}" data-fid="${f.face_id}">
      <img src="${imgSrc}" alt="${esc(lbl)}">
      <div class="lb-face-nm ${f.person_name ? '' : 'unk'}">${esc(f.person_name || 'Unnamed')}</div>
    </button>`;
  }).join('');
  strip.querySelectorAll('[data-fid]').forEach(btn => {
    btn.addEventListener('click', () => {
      LB_SEL_FACE_ID = Number(btn.dataset.fid);
      renderLbFacesUI(it);
    });
  });
  clrBtn.style.display = (selFace && selFace.person_name) ? 'inline-flex' : 'none';
  renderLbQuickPeople(it);
  renderLbPeopleChips(it);
  requestAnimationFrame(positionLbFaceBox);
}

async function loadLbFaces(it){
  if (!it) return;
  $('#lbFacePrompt').textContent = 'Loading detected faces…';
  try {
    const d = await (await fetch(`/api/photo-vault/photos/${encodeURIComponent(it.sha256)}/faces`)).json();
    if (LB_ITEMS[CURRENT_LB_IDX]?.sha256 !== it.sha256) return;
    LB_FACES = d.faces || [];
    if (d.people) { it.people = d.people; updateLbSubline(it); }
    LB_SEL_FACE_ID = null;
    renderLbFacesUI(it);
  } catch(_){
    LB_FACES = [];
    renderLbFacesUI(it);
  }
}

async function assignSelectedOrPhotoPerson(it, name, clearFace=false){
  if (!it) return;
  const saveBtn = $('#lbAddPersonBtn');
  if (saveBtn) saveBtn.disabled = true;
  try {
    if (LB_FACES.length > 0 && LB_SEL_FACE_ID != null){
      const fid = LB_SEL_FACE_ID;
      const resp = await fetch(`/api/photo-vault/faces/${fid}/assign`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: name || '', clear: !!clearFace })
      });
      const r = await resp.json().catch(() => ({ ok: false, error: `HTTP ${resp.status}` }));
      if (r.ok){
        $('#lbAddPersonInp').value = '';
        LB_FACES = r.faces || [];
        it.people = r.people || [];
        updateLbSubline(it);
        if (!clearFace){
          const nextUnk = LB_FACES.find(f => !f.person_name);
          if (nextUnk) LB_SEL_FACE_ID = nextUnk.face_id;
        }
        renderLbFacesUI(it);
        toast(clearFace ? 'Cleared face tag' : `Named ${r.name}`);
        loadSummary();
      } else {
        toast('Save failed: ' + (r.error || `HTTP ${resp.status}`));
      }
      return;
    }
    const nm = String(name || '').trim();
    if (!nm){ toast('Enter or tap a person name first'); return; }
    const resp = await fetch(`/api/photo-vault/photos/${encodeURIComponent(it.sha256)}/people`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: nm, remove: false })
    });
    const r = await resp.json().catch(() => ({ ok: false, error: `HTTP ${resp.status}` }));
    if (r.ok){
      $('#lbAddPersonInp').value = '';
      it.people = r.people || [];
      updateLbSubline(it);
      renderLbFacesUI(it);
      toast(`Tagged ${r.name}`);
      loadSummary();
    } else {
      toast('Tag failed: ' + (r.error || `HTTP ${resp.status}`));
    }
  } catch(err){
    toast('Save failed: ' + err);
  } finally {
    if (saveBtn) saveBtn.disabled = false;
  }
}

$('#lbTagPeopleBtn').addEventListener('click', () => {
  toggleLbPanel('#lbPeoplePanel');
  if ($('#lbPeoplePanel').classList.contains('on')){
    // NEVER auto-focus text input so the mobile keyboard stays closed and the photo/faces stay in view!
    const it = LB_ITEMS[CURRENT_LB_IDX];
    if (it) loadLbFaces(it);
  } else {
    hideLbFaceBox();
  }
});

$('#lbAddPersonBtn').addEventListener('click', () => {
  const it = LB_ITEMS[CURRENT_LB_IDX];
  const nm = $('#lbAddPersonInp').value.trim();
  if (!nm){ toast('Tap a name chip or type a new name first'); return; }
  assignSelectedOrPhotoPerson(it, nm, false);
});
$('#lbAddPersonInp').addEventListener('input', () => {
  const it = LB_ITEMS[CURRENT_LB_IDX];
  if (it) renderLbQuickPeople(it, $('#lbAddPersonInp').value);
});
$('#lbAddPersonInp').addEventListener('keydown', e => {
  if (e.key === 'Enter'){
    const it = LB_ITEMS[CURRENT_LB_IDX];
    const nm = $('#lbAddPersonInp').value.trim();
    if (nm) assignSelectedOrPhotoPerson(it, nm, false);
  }
});
$('#lbClearFaceBtn').addEventListener('click', () => {
  const it = LB_ITEMS[CURRENT_LB_IDX];
  if (it && LB_SEL_FACE_ID != null) assignSelectedOrPhotoPerson(it, '', true);
});

$('#lbPinPlaceBtn').addEventListener('click', () => {
  toggleLbPanel('#lbPinPanel');
  hideLbFaceBox();
});

$('#lbPinSaveBtn').addEventListener('click', async () => {
  const it = LB_ITEMS[CURRENT_LB_IDX];
  const nm = $('#lbPinName').value.trim();
  if (!it || !nm){ toast('Enter a friendly place name first'); return; }
  const r = await (await fetch('/api/photo-vault/saved-places', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      name: nm, lat: it.lat, lon: it.lon,
      radius_m: Number($('#lbPinRad').value || 80),
      town: $('#lbPinTown').value.trim(),
    })
  })).json();
  if (r.ok){
    toast(`Pinned "${nm}" & re-tagged ${r.retagged || 0} photo(s)`);
    $('#lbPinPanel').classList.remove('on');
    MAP_LOADED = false;
    loadSummary();
    runSearch({ reset: true });
  } else {
    toast(r.error || 'Could not save pin');
  }
});

$('#lbSimilar').addEventListener('click', () => {
  const it = LB_ITEMS[CURRENT_LB_IDX];
  closeLightbox();
  document.querySelector('[data-tab="search"]').click();
  if (it) runSimilar(it.sha256, it);
});

$('#lbBurstBtn').addEventListener('click', () => {
  const it = LB_ITEMS[CURRENT_LB_IDX];
  closeLightbox();
  document.querySelector('[data-tab="search"]').click();
  if (it && it.burst_group_id) openBurstStack(it.burst_group_id, it);
});

/* ---------- Similar & Burst Sub-Views ---------- */
async function runSimilar(sha, srcItem){
  pushCurrentView({
    type: 'similar',
    label: `Visually Similar · ${srcItem ? (fmtShortDate(srcItem.local_date) + (srcItem.place_name ? ' · ' + srcItem.place_name : '')) : sha.slice(0,8)}`,
    thumbUrl: srcItem ? mediaUrl(srcItem.rel_path, 360) : '',
  });
  $('#resMeta').textContent = 'Finding visually similar photos…';
  $('#btnOcrHint').style.display = 'none';
  $('#loadMoreWrap').style.display = 'none';
  showSkeletons();
  window.scrollTo({ top: 0, behavior: 'smooth' });
  const d = await (await fetch(`/api/photo-vault/similar/${encodeURIComponent(sha)}?limit=60`)).json();
  if (d.error){
    $('#resMeta').textContent = 'Visual similarity unavailable: ' + d.error;
    renderCards([], false);
    return;
  }
  $('#resMeta').textContent = `${d.total_matching || d.count} visually similar (showing ${d.count})`;
  renderCards(d.items || [], false);
}

async function openBurstStack(gid, srcItem){
  pushCurrentView({
    type: 'burst',
    label: `Burst Stack · ${srcItem ? fmtShortDate(srcItem.local_date) : ''} (${srcItem ? srcItem.burst_size : ''} shots)`,
    thumbUrl: srcItem ? mediaUrl(srcItem.rel_path, 360) : '',
  });
  $('#resMeta').textContent = 'Loading burst stack…';
  $('#loadMoreWrap').style.display = 'none';
  window.scrollTo({ top: 0, behavior: 'smooth' });
  const d = await (await fetch(`/api/photo-vault/burst/${encodeURIComponent(gid)}`)).json();
  $('#resMeta').textContent = `${d.count || 0} shot(s) in this burst`;
  renderCards(d.items || [], false);
}

/* ---------- Strict Search Execution ---------- */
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
    min_visual: Number($('#fMinVis').value || VIS_PRESETS.balanced),
    visual_mode: VIS_MODE === 'custom' ? '' : VIS_MODE,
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
  if (SEARCH_ABORT){ try { SEARCH_ABORT.abort(); } catch(_){} }
  SEARCH_ABORT = new AbortController();
  LOADING_MORE = !reset;

  const offset = reset ? 0 : LAST_NEXT_OFFSET;
  const payload = buildSearchPayload(offset, 60);
  if (reset){
    $('#resMeta').textContent = 'Searching…';
    $('#btnOcrHint').style.display = 'none';
    $('#btnTryBroad').style.display = 'none';
    $('#loadMoreWrap').style.display = 'none';
    if (!LAST_ITEMS.length) showSkeletons();
  } else {
    $('#btnLoadMore').disabled = true;
    $('#btnLoadMore').textContent = 'Loading…';
  }
  $('#btnClearNear').style.display = NEAR_FILTER ? 'inline-flex' : 'none';

  let d;
  try {
    const resp = await fetch('/api/photo-vault/search', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload), signal: SEARCH_ABORT.signal,
    });
    const rawTxt = await resp.text();
    try { d = rawTxt ? JSON.parse(rawTxt) : {}; } catch(_) { d = {}; }
    if (!resp.ok){
      throw new Error(`HTTP ${resp.status}${d && d.error ? ' (' + d.error + ')' : ''}`);
    }
  } catch(err){
    LOADING_MORE = false;
    if (err && err.name === 'AbortError') return;
    $('#resMeta').textContent = 'Search failed: ' + err;
    $('#btnLoadMore').disabled = false;
    return;
  }
  if (seq !== SEARCH_SEQ) return;
  LOADING_MORE = false;
  $('#btnLoadMore').disabled = false;

  const eff = d.effective_filters || null;
  renderActivePills(eff);
  // Sync Day Navigator bar: preserve when stepping days, auto-activate if user entered a single day in Filters, else hide
  if (!opts.preserveDayNav){
    const isSingleDayFilter = !!(eff && eff.since && eff.until && eff.since === eff.until && !eff.visual && !eff.ocr && !eff.place && !(eff.people && eff.people.length));
    if (isSingleDayFilter){
      if (!DAY_NAV || DAY_NAV.date !== eff.since || DAY_NAV.around){
        DAY_NAV = { date: eff.since, around: false };
        fetchDayNavMeta(eff.since);
      }
    } else if (DAY_NAV){
      DAY_NAV = null;
      DAY_RETURN_STATE = null;
    }
  }
  renderDayNavBar();
  const hasVisualQ = !!(eff && eff.visual);
  $('#visModeSeg').classList.toggle('on', hasVisualQ && !SUB_VIEW);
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
  const ms = d.elapsed_ms != null ? ` · ${Math.round(d.elapsed_ms)} ms` : '';
  $('#resMeta').textContent = `${LAST_TOTAL.toLocaleString()} photo${LAST_TOTAL === 1 ? '' : 's'}${ms}`;
  $('#btnTryBroad').style.display = (hasVisualQ && LAST_TOTAL === 0 && VIS_MODE !== 'broad') ? 'inline-flex' : 'none';

  const hcnt = Number(d.ocr_hint_count || 0);
  if (hcnt > 0 && d.ocr_hint_query){
    LAST_OCR_HINT_Q = d.ocr_hint_query;
    $('#btnOcrHint').textContent = `${hcnt.toLocaleString()} exact text hits → Switch`;
    $('#btnOcrHint').style.display = 'inline-flex';
  } else {
    $('#btnOcrHint').style.display = 'none';
  }
  updateLoadMore();
  MAP_LOADED = false;
}

function clearAllFilters(){
  clearDayNavState();
  $('#fSmart').value = ''; syncInputClear();
  $('#fVisual').value = ''; $('#fOcr').value = ''; $('#fPlace').value = '';
  $('#fSince').value = ''; $('#fUntil').value = ''; $('#fKind').value = '';
  $('#fSort').value = 'relevance'; syncSortStyle();
  applyVisualMode('balanced', false);
  $('#fFav').checked = false; $('#fCollapseBursts').checked = true;
  INCLUDE_PEOPLE.clear(); EXCLUDE_PEOPLE.clear(); SELECTED_PLACE = ''; NEAR_FILTER = null;
  $('#askAiBox').classList.remove('on');
  $('#btnToggleAskAi').classList.remove('on');
  renderPeopleChips(); renderPlaceChips(); renderActivePills(null);
  runSearch({ reset: true });
}

$('#btnOcrHint').addEventListener('click', () => {
  if (!LAST_OCR_HINT_Q) return;
  $('#fSmart').value = ''; syncInputClear();
  $('#fVisual').value = ''; $('#fOcr').value = LAST_OCR_HINT_Q;
  runSearch({ reset: true });
});
$('#btnClearNear').addEventListener('click', () => {
  NEAR_FILTER = null;
  $('#btnClearNear').style.display = 'none';
  runSearch({ reset: true });
});
$('#btnLoadMore').addEventListener('click', () => runSearch({ reset: false, preserveDayNav: !!DAY_NAV }));
$('#btnSearch').addEventListener('click', () => runSearch({ reset: true }));
$('#btnApplyAdv').addEventListener('click', () => { $('#advDrawer').open = false; runSearch({ reset: true }); });
$('#btnClear').addEventListener('click', clearAllFilters);
['#fSmart','#fVisual','#fOcr','#fPlace'].forEach(sel => $(sel).addEventListener('keydown', e => {
  if (e.key === 'Enter'){
    if (sel !== '#fSmart') $('#advDrawer').open = false;
    runSearch({ reset: true });
  }
}));

/* ---------- Ask AI Panel ---------- */
$('#btnToggleAskAi').addEventListener('click', () => {
  const on = $('#askAiBox').classList.toggle('on');
  $('#btnToggleAskAi').classList.toggle('on', on);
  if (on) $('#fAskQuestion').focus();
});
$('#fAskQuestion').addEventListener('keydown', e => { if (e.key === 'Enter') runAskAi(); });
$('#btnRunAskAi').addEventListener('click', runAskAi);

async function runAskAi(){
  const q = $('#fAskQuestion').value.trim();
  if (!q){ toast('Type a question for Gemini first'); return; }
  if (!LAST_ITEMS.length){ toast('No photos in current shortlist'); return; }
  const topShas = LAST_ITEMS.slice(0, 16).map(it => it.sha256);
  const modelTier = $('#fAskModel').value || 'pro';
  $('#btnRunAskAi').disabled = true;
  $('#btnRunAskAi').textContent = 'Thinking…';
  $('#askAiAns').style.display = 'block';
  $('#askAiAns').textContent = `Inspecting top ${topShas.length} shortlisted photo(s) with Gemini ${modelTier === 'pro' ? 'Pro' : 'Flash'}…`;
  $('#askAiRefs').innerHTML = '';
  try {
    const r = await (await fetch('/api/photo-vault/ask-ai', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question: q, shas: topShas, model: modelTier }),
    })).json();
    if (!r.ok){
      $('#askAiAns').textContent = 'Ask AI error: ' + (r.error || 'unknown error');
      return;
    }
    $('#askAiAns').textContent = `[${r.model} · ${r.images_sent} photos · ${Math.round(r.elapsed_ms)} ms]\n\n${r.answer}`;
    const refs = new Set();
    const reRef = /#(\d{1,2})\b/g;
    let m;
    while ((m = reRef.exec(r.answer || '')) !== null){
      const n = Number(m[1]);
      if (n >= 1 && n <= topShas.length) refs.add(n);
    }
    $('#askAiRefs').innerHTML = Array.from(refs).sort((a,b) => a - b).map(n => {
      const it = LAST_ITEMS[n - 1];
      return `<button type="button" class="chip acc" data-jumpidx="${n - 1}">Open #${n} (${esc(fmtShortDate(it.local_date))})</button>`;
    }).join('');
    $('#askAiRefs').querySelectorAll('[data-jumpidx]').forEach(btn => {
      btn.addEventListener('click', () => openLightboxFrom(LAST_ITEMS, Number(btn.dataset.jumpidx)));
    });
  } catch(err){
    $('#askAiAns').textContent = 'Ask AI request failed: ' + err;
  } finally {
    $('#btnRunAskAi').disabled = false;
    $('#btnRunAskAi').textContent = 'Ask';
  }
}

/* ---------- Google-Photos-Style Interactive Photo Map ---------- */
function renderMapPhotoGrid(items, titleText, isClusterSelection=false){
  MAP_VIEW_ITEMS = items || [];
  $('#mapViewTitle').textContent = titleText;
  $('#btnMapClearCluster').style.display = isClusterSelection ? 'inline-flex' : 'none';
  const grid = $('#mapGrid');
  const slice = MAP_VIEW_ITEMS.slice(0, MAP_SHOW_LIMIT);
  if (!slice.length){
    grid.innerHTML = '<div class="meta" style="grid-column:1/-1;padding:18px 4px;text-align:center">No geotagged photos inside this map area. Pan or zoom out, or tap Local NJ.</div>';
    $('#mapMoreWrap').style.display = 'none';
    return;
  }
  grid.innerHTML = slice.map((it, idx) => cardHtml(it, idx, 'map')).join('');
  wireGridEvents(grid, () => MAP_VIEW_ITEMS, 'map');
  if (MAP_VIEW_ITEMS.length > slice.length){
    const rem = MAP_VIEW_ITEMS.length - slice.length;
    $('#btnMapMore').textContent = `Show More (${rem.toLocaleString()} more in view)`;
    $('#mapMoreWrap').style.display = 'block';
  } else {
    $('#mapMoreWrap').style.display = 'none';
  }
}

function syncMapViewportGrid(){
  if (!MAP_INST) return;
  if (MAP_CLUSTER_FILTER){
    renderMapPhotoGrid(MAP_CLUSTER_FILTER, `${MAP_CLUSTER_FILTER.length.toLocaleString()} photos in selected spot`, true);
    return;
  }
  const b = MAP_INST.getBounds();
  const visible = MAP_PTS.filter(pt => b.contains([pt.lat, pt.lon]));
  MAP_SHOW_LIMIT = 60;
  renderMapPhotoGrid(visible, `${visible.length.toLocaleString()} photo${visible.length === 1 ? '' : 's'} in map view`, false);
}

let _mapMoveTimer = null;
function scheduleMapSync(){
  clearTimeout(_mapMoveTimer);
  _mapMoveTimer = setTimeout(() => {
    if (!MAP_SUPPRESS_MOVE) MAP_CLUSTER_FILTER = null;
    MAP_SUPPRESS_MOVE = false;
    syncMapViewportGrid();
  }, 130);
}

$('#btnMapMore').addEventListener('click', () => {
  MAP_SHOW_LIMIT += 60;
  syncMapViewportGrid();
});
$('#btnMapClearCluster').addEventListener('click', () => {
  MAP_CLUSTER_FILTER = null;
  MAP_SHOW_LIMIT = 60;
  syncMapViewportGrid();
});
$('#btnReloadMap').addEventListener('click', () => { MAP_LOADED = false; MAP_CLUSTER_FILTER = null; loadMapPins(); });
$('#btnMapLocal').addEventListener('click', () => {
  if (!MAP_INST) return;
  MAP_CLUSTER_FILTER = null;
  MAP_INST.setView(LOCAL_CENTER, 11, { animate: true });
});
$('#btnMapFitAll').addEventListener('click', () => {
  if (!MAP_INST || !MAP_PTS.length) return;
  MAP_CLUSTER_FILTER = null;
  MAP_INST.fitBounds(MAP_PTS.map(p => [p.lat, p.lon]), { padding: [30, 30], maxZoom: 14 });
});
$('#btnMapStyle').addEventListener('click', () => {
  if (!MAP_INST || !MAP_TILE_STREET || !MAP_TILE_SAT) return;
  MAP_IS_SAT = !MAP_IS_SAT;
  if (MAP_IS_SAT){
    MAP_INST.removeLayer(MAP_TILE_STREET);
    MAP_TILE_SAT.addTo(MAP_INST);
    $('#btnMapStyle').textContent = 'Street';
    $('#btnMapStyle').classList.add('on');
  } else {
    MAP_INST.removeLayer(MAP_TILE_SAT);
    MAP_TILE_STREET.addTo(MAP_INST);
    $('#btnMapStyle').textContent = 'Satellite';
    $('#btnMapStyle').classList.remove('on');
  }
});
$('#btnMapSearchArea').addEventListener('click', () => {
  if (!MAP_INST) return;
  const c = MAP_INST.getCenter();
  const b = MAP_INST.getBounds();
  const radM = Math.max(150, Math.min(25000, Math.round(c.distanceTo(b.getNorthEast()) * 0.72)));
  NEAR_FILTER = { lat: Number(c.lat.toFixed(5)), lon: Number(c.lng.toFixed(5)), radius_m: radM, label: `Map Area` };
  document.querySelector('[data-tab="search"]').click();
  runSearch({ reset: true });
});

async function loadMapPins(){
  if (typeof L === 'undefined'){
    $('#mapMeta').textContent = 'Map tiles unavailable offline — use Place search or Lightbox Maps links.';
    return;
  }
  if (!MAP_INST){
    MAP_INST = L.map('vaultMap', { zoomControl: true }).setView(LOCAL_CENTER, 10);
    MAP_TILE_STREET = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}', {
      maxZoom: 19, attribution: '© Esri'
    }).addTo(MAP_INST);
    MAP_TILE_SAT = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', {
      maxZoom: 19, attribution: '© Esri'
    });
    MAP_CLUSTER = L.markerClusterGroup({
      chunkedLoading: true,
      maxClusterRadius: 56,
      showCoverageOnHover: false,
      zoomToBoundsOnClick: false,
      spiderfyOnMaxZoom: true,
      iconCreateFunction: cluster => {
        const kids = cluster.getAllChildMarkers();
        const cnt = kids.length;
        const rep = kids[0] && kids[0]._pvPt;
        const imgHtml = rep ? `<img src="${mediaUrl(rep.rel_path, 360)}" alt="">` : '';
        return L.divIcon({
          html: `<div class="mp-pin mp-cluster">${imgHtml}<span class="mp-cnt">${fmtCompactCount(cnt)}</span></div>`,
          className: 'pv-pin-icon',
          iconSize: [54, 60],
          iconAnchor: [27, 58],
        });
      },
    });
    MAP_CLUSTER.on('clusterclick', e => {
      const kids = e.layer.getAllChildMarkers();
      const cpts = kids.map(m => m._pvPt).filter(Boolean);
      cpts.sort((a, b) => String(b.local_date || '').localeCompare(String(a.local_date || '')));
      MAP_CLUSTER_FILTER = cpts;
      MAP_SHOW_LIMIT = 60;
      renderMapPhotoGrid(cpts, `${cpts.length.toLocaleString()} photo${cpts.length === 1 ? '' : 's'} at ${cpts[0]?.place_name || 'this spot'}`, true);
      if (MAP_INST.getZoom() < 15){
        MAP_SUPPRESS_MOVE = true;
        e.layer.zoomToBounds({ padding: [44, 44], maxZoom: 16 });
      }
    });
    MAP_INST.addLayer(MAP_CLUSTER);
    MAP_INST.on('moveend', scheduleMapSync);
  }
  if (MAP_LOADED){
    syncMapViewportGrid();
    return;
  }
  $('#mapMeta').textContent = 'Loading photo pins…';
  const payload = buildSearchPayload(0, 8000);
  const d = await (await fetch('/api/photo-vault/map-points', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload)
  })).json();
  MAP_CLUSTER.clearLayers();
  MAP_PTS = d.points || [];
  MAP_CLUSTER_FILTER = null;

  const markers = [];
  MAP_PTS.forEach((pt, idx) => {
    const icon = L.divIcon({
      html: `<div class="mp-pin"><img src="${mediaUrl(pt.rel_path, 360)}" alt=""></div>`,
      className: 'pv-pin-icon',
      iconSize: [44, 50],
      iconAnchor: [22, 48],
    });
    const mk = L.marker([pt.lat, pt.lon], { icon });
    mk._pvPt = pt;
    mk._pvIdx = idx;
    mk.bindPopup(() => {
      const div = document.createElement('div');
      div.className = 'mp-pop';
      div.innerHTML = `
        <img src="${mediaUrl(pt.rel_path, 360)}" alt="${esc(pt.orig_name)}">
        <div class="mp-pop-title">${esc(fmtShortDate(pt.local_date))}${pt.place_name ? ' · ' + esc(pt.place_name) : ''}</div>
        <div style="display:flex;gap:6px;flex-wrap:wrap">
          <button type="button" class="btn acc xs" data-mopen="1">Open Photo</button>
          <button type="button" class="btn xs" data-mnear="1">Near Here</button>
        </div>`;
      div.querySelector('img').onclick = div.querySelector('[data-mopen]').onclick = () => {
        openLightboxFrom(MAP_PTS, idx);
      };
      div.querySelector('[data-mnear]').onclick = () => {
        NEAR_FILTER = { lat: pt.lat, lon: pt.lon, radius_m: 250, label: pt.place_name || `${pt.lat.toFixed(4)},${pt.lon.toFixed(4)}` };
        document.querySelector('[data-tab="search"]').click();
        runSearch({ reset: true });
      };
      return div;
    }, { maxWidth: 230 });
    markers.push(mk);
  });
  MAP_CLUSTER.addLayers(markers);

  if (MAP_PTS.length){
    if (hasActiveSearchFilters()){
      MAP_INST.fitBounds(MAP_PTS.map(p => [p.lat, p.lon]), { padding: [36, 36], maxZoom: 15 });
    } else {
      MAP_INST.setView(LOCAL_CENTER, 10, { animate: false });
    }
  }
  $('#mapMeta').textContent = `${MAP_PTS.length.toLocaleString()} geotagged photos loaded (${Math.round(d.elapsed_ms || 0)} ms)`;
  MAP_LOADED = true;
  syncMapViewportGrid();
}

/* ---------- Frequent Unpinned Spots ("Name This Place" Queue) ---------- */
let SPOTS_LOADED = false;
let SPOTS_DATA = [];

async function loadFrequentSpots(force=false){
  if (SPOTS_LOADED && !force) return;
  const listEl = $('#unpinnedSpotsList');
  listEl.innerHTML = '<div class="meta">Scanning frequent unnamed GPS spots…</div>';
  try {
    const d = await (await fetch('/api/photo-vault/frequent-spots?min_photos=10&limit=30')).json();
    SPOTS_DATA = d.spots || [];
    SPOTS_LOADED = true;
    renderFrequentSpots();
  } catch(err){
    listEl.innerHTML = `<div class="meta">Could not load frequent spots: ${esc(err)}</div>`;
  }
}

function renderFrequentSpots(){
  const listEl = $('#unpinnedSpotsList');
  $('#unpinnedSpotsSum').textContent = `Name Frequent Spots (${SPOTS_DATA.length})`;
  if (!SPOTS_DATA.length){
    listEl.innerHTML = '<div class="meta">All frequent GPS spots are either named or dismissed!</div>';
    return;
  }
  listEl.innerHTML = SPOTS_DATA.map((sp, sidx) => {
    const y1 = String(sp.date_min || '').slice(0, 4);
    const y2 = String(sp.date_max || '').slice(0, 4);
    const yrSpan = (y1 && y2) ? (y1 === y2 ? y1 : `${y1}–${y2}`) : '';
    const mapsUrl = `https://www.google.com/maps?q=${encodeURIComponent(sp.lat + ',' + sp.lon)}`;
    const thumbs = (sp.samples || []).map((ph, pidx) =>
      `<img loading="lazy" src="${mediaUrl(ph.rel_path, 360)}" data-sidx="${sidx}" data-pidx="${pidx}" alt="${esc(ph.orig_name)}" title="${esc(fmtShortDate(ph.local_date))}">`
    ).join('');
    return `<div class="spot-card" data-sidx="${sidx}">
      <div class="spot-hdr">
        <div class="spot-title">
          <span>${esc(sp.current_label)}</span>
          <span class="pill acc">${Number(sp.photo_count || 0).toLocaleString()} photos</span>
          ${yrSpan ? `<span class="meta">${esc(yrSpan)}</span>` : ''}
        </div>
        <div style="display:flex;gap:5px;flex-wrap:wrap">
          <button type="button" class="btn xs" data-sact="locate">Show on Map</button>
          <a class="btn xs" href="${mapsUrl}" target="_blank" rel="noopener">Maps</a>
        </div>
      </div>
      <div class="spot-strip">${thumbs}</div>
      <div class="spot-form">
        <input type="text" data-sf="name" placeholder="Friendly name (e.g. Mom's House, Lake House)">
        <input type="text" data-sf="town" value="${esc(sp.town || '')}" placeholder="Town, NJ">
        <input type="number" data-sf="rad" value="${Number(sp.suggested_radius_m || 90)}" min="20" max="2000" step="10" title="Radius in meters">
        <button type="button" class="btn ok xs" data-sact="save">Save Name</button>
        <button type="button" class="btn ghost xs" data-sact="dismiss">Dismiss</button>
      </div>
    </div>`;
  }).join('');

  listEl.querySelectorAll('.spot-strip img').forEach(img => {
    img.addEventListener('click', () => {
      const sp = SPOTS_DATA[Number(img.dataset.sidx)];
      if (sp && sp.samples) openLightboxFrom(sp.samples, Number(img.dataset.pidx));
    });
  });

  listEl.querySelectorAll('.spot-card').forEach(card => {
    const sidx = Number(card.dataset.sidx);
    const sp = SPOTS_DATA[sidx];
    const nameInp = $('[data-sf="name"]', card);
    const townInp = $('[data-sf="town"]', card);
    const radInp = $('[data-sf="rad"]', card);

    const doSave = async () => {
      const nm = nameInp.value.trim();
      if (!nm){ toast('Type a friendly name first'); nameInp.focus(); return; }
      const saveBtn = $('[data-sact="save"]', card);
      saveBtn.disabled = true;
      saveBtn.textContent = 'Saving…';
      try {
        const r = await (await fetch('/api/photo-vault/saved-places', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            name: nm, lat: sp.lat, lon: sp.lon,
            radius_m: Number(radInp.value || sp.suggested_radius_m || 90),
            town: townInp.value.trim(),
          })
        })).json();
        if (r.ok){
          toast(`Named "${nm}" & re-tagged ${Number(r.retagged || 0).toLocaleString()} photo(s)`);
          MAP_LOADED = false;
          SPOTS_LOADED = false;
          loadSummary();
          loadFrequentSpots(true);
          loadMapPins();
        } else {
          toast(r.error || 'Could not save place');
          saveBtn.disabled = false;
          saveBtn.textContent = 'Save Name';
        }
      } catch(err){
        toast('Save failed: ' + err);
        saveBtn.disabled = false;
        saveBtn.textContent = 'Save Name';
      }
    };

    $('[data-sact="save"]', card).addEventListener('click', doSave);
    nameInp.addEventListener('keydown', e => { if (e.key === 'Enter') doSave(); });

    $('[data-sact="locate"]', card).addEventListener('click', () => {
      if (MAP_INST){
        MAP_CLUSTER_FILTER = null;
        MAP_INST.setView([sp.lat, sp.lon], 16, { animate: true });
        window.scrollTo({ top: 0, behavior: 'smooth' });
        toast(`Centered map on ${sp.current_label}`);
      }
    });

    $('[data-sact="dismiss"]', card).addEventListener('click', async () => {
      const r = await (await fetch('/api/photo-vault/frequent-spots/dismiss', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ lat: sp.lat, lon: sp.lon, radius_m: 140, label: sp.current_label })
      })).json();
      if (r.ok){
        SPOTS_DATA.splice(sidx, 1);
        renderFrequentSpots();
        toast(`Dismissed ${sp.current_label}`);
      }
    });
  });
}

$('#unpinnedSpotsDrawer').addEventListener('toggle', () => {
  if ($('#unpinnedSpotsDrawer').open) loadFrequentSpots(false);
});
$('#btnReloadSpots').addEventListener('click', () => loadFrequentSpots(true));

/* ---------- People & Clusters Tab (Top Toggle: Named | Name Faces) ---------- */
let PPL_MODE = 'named';
function setPeopleMode(mode){
  PPL_MODE = mode === 'assign' ? 'assign' : 'named';
  $('#btnPplNamed').classList.toggle('on', PPL_MODE === 'named');
  $('#btnPplAssign').classList.toggle('on', PPL_MODE === 'assign');
  $('#pplNamedView').style.display = PPL_MODE === 'named' ? 'block' : 'none';
  $('#pplAssignView').style.display = PPL_MODE === 'assign' ? 'block' : 'none';
}
$('#btnPplNamed').addEventListener('click', () => setPeopleMode('named'));
$('#btnPplAssign').addEventListener('click', () => setPeopleMode('assign'));
$('#btnReloadPeople').addEventListener('click', () => loadClusters());
$('#btnManagePeople').addEventListener('click', () => {
  const box = $('#pplManageBox');
  const show = box.style.display === 'none';
  box.style.display = show ? 'block' : 'none';
  $('#btnManagePeople').classList.toggle('acc', show);
  if (show) populateManagePeopleSelects();
});

function populateManagePeopleSelects(){
  const opts = NAMED_PEOPLE.map(p =>
    `<option value="${p.person_id}">${esc(p.name)} (${Number(p.photos || 0).toLocaleString()} photos)</option>`
  ).join('');
  $('#selMergeFrom').innerHTML = opts;
  $('#selMergeInto').innerHTML = opts;
  $('#selRenamePerson').innerHTML = opts;
  if (NAMED_PEOPLE.length >= 2) $('#selMergeFrom').selectedIndex = NAMED_PEOPLE.length - 1;
}

$('#btnDoMerge').addEventListener('click', async () => {
  const srcId = Number($('#selMergeFrom').value || 0);
  const tgtId = Number($('#selMergeInto').value || 0);
  if (!srcId || !tgtId || srcId === tgtId){ toast('Pick two different people to merge'); return; }
  const btn = $('#btnDoMerge');
  btn.disabled = true; btn.textContent = 'Merging…';
  try {
    const resp = await fetch('/api/photo-vault/people/merge', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source_id: srcId, target_id: tgtId })
    });
    const r = await resp.json().catch(() => ({ ok: false, error: `HTTP ${resp.status}` }));
    if (r.ok){
      toast(`Merged "${r.source_name}" → "${r.target_name}" (${r.faces_moved} faces)`);
      await loadClusters();
      loadSummary();
    } else {
      toast('Merge failed: ' + (r.error || `HTTP ${resp.status}`));
    }
  } catch(err){
    toast('Merge failed: ' + err);
  } finally {
    btn.disabled = false; btn.textContent = 'Merge People';
  }
});

$('#btnDoRename').addEventListener('click', async () => {
  const pid = Number($('#selRenamePerson').value || 0);
  const nm = $('#inpRenameNew').value.trim();
  if (!pid || !nm){ toast('Pick a person and type their new name'); return; }
  const btn = $('#btnDoRename');
  btn.disabled = true; btn.textContent = 'Saving…';
  try {
    const resp = await fetch(`/api/photo-vault/people/${pid}/rename`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: nm })
    });
    const r = await resp.json().catch(() => ({ ok: false, error: `HTTP ${resp.status}` }));
    if (r.ok){
      $('#inpRenameNew').value = '';
      toast(r.action === 'merged' ? `Merged "${r.source_name}" → "${r.target_name}"` : `Renamed "${r.old_name}" → "${r.name}"`);
      await loadClusters();
      loadSummary();
    } else {
      toast('Rename failed: ' + (r.error || `HTTP ${resp.status}`));
    }
  } catch(err){
    toast('Rename failed: ' + err);
  } finally {
    btn.disabled = false; btn.textContent = 'Rename';
  }
});

function renderClusterQuickChips(chipBox, inp, filterQ=''){
  const fq = String(filterQ || '').trim().toLowerCase();
  const avByName = new Map(NAMED_PEOPLE.map(p => [p.name, p.avatar_crop || '']));
  const allNames = NAMED_PEOPLE.map(p => p.name);
  const shown = fq
    ? allNames.filter(n => n.toLowerCase().includes(fq)).slice(0, 14)
    : allNames.slice(0, 12);
  chipBox.innerHTML = shown.map(n => {
    const av = avByName.get(n) ? `<img class="chip-av" loading="lazy" src="${mediaUrl(avByName.get(n))}" alt="">` : '';
    const on = inp.value.trim().toLowerCase() === n.toLowerCase();
    return `<button type="button" class="chip ${av ? 'has-av' : ''} ${on ? 'acc' : ''}" data-quick="${esc(n)}">${av}${esc(n)}</button>`;
  }).join('') || (fq ? `<span class="meta">New person: "${esc(inp.value.trim())}" — tap Save</span>` : '');
  chipBox.querySelectorAll('[data-quick]').forEach(q => q.addEventListener('click', () => {
    inp.value = q.dataset.quick;
    renderClusterQuickChips(chipBox, inp, '');
  }));
}

async function loadClusters(){
  const d = await (await fetch('/api/photo-vault/clusters')).json();
  NAMED_PEOPLE = d.named_people || [];
  const cl = d.clusters || [];
  $('#btnPplNamed').textContent = `Named (${NAMED_PEOPLE.length})`;
  $('#btnPplAssign').textContent = `Name Faces (${cl.length})`;
  populateManagePeopleSelects();
  renderPeopleChips();
  $('#namedSummary').innerHTML = NAMED_PEOPLE.map(p => {
    const av = p.avatar_crop
      ? `<img class="person-av" loading="lazy" src="${mediaUrl(p.avatar_crop)}" alt="${esc(p.name)}">`
      : `<div class="person-init">${esc(initialsOf(p.name))}</div>`;
    return `<button type="button" class="person-card" data-jump="${esc(p.name)}">
      ${av}
      <div class="person-nm">${esc(p.name)}</div>
      <div class="person-cnt">${Number(p.photos || 0).toLocaleString()} photos</div>
    </button>`;
  }).join('') || '<span class="meta">No named people yet.</span>';

  $('#namedSummary').querySelectorAll('[data-jump]').forEach(btn => {
    btn.addEventListener('click', () => {
      INCLUDE_PEOPLE = new Set([btn.dataset.jump]);
      EXCLUDE_PEOPLE.clear();
      document.querySelector('[data-tab="search"]').click();
      renderPeopleChips();
      runSearch({ reset: true });
    });
  });

  if (!cl.length){
    $('#clusterList').innerHTML = '<div class="box meta">All recurring face clusters are named!</div>';
    return;
  }
  $('#clusterList').innerHTML = cl.map((c, cidx) => {
    const samps = c.samples && c.samples.length ? c.samples : (c.crops || []).map(cr => ({ crop_rel: cr }));
    const cropHtml = samps.map((s, sidx) =>
      `<img loading="lazy" src="${mediaUrl(s.crop_rel)}" data-cidx="${cidx}" data-sidx="${sidx}" title="${s.local_date ? esc(fmtShortDate(s.local_date)) + ' · Tap to view full photo' : 'Face crop'}">`
    ).join('');
    return `<div class="cluster-card" data-cid="${c.cluster_id}" data-cidx="${cidx}">
      <div class="bar" style="margin-bottom:8px">
        <div style="font-size:13px;font-weight:700;color:var(--tx)">Cluster #${c.cluster_id} <span class="pill acc" style="margin-left:4px">${Number(c.face_count || 0).toLocaleString()} faces</span></div>
        <div class="meta">Tap any crop for full photo</div>
      </div>
      <div class="crop-strip">${cropHtml}</div>
      <div class="chips" data-qchips="1"></div>
      <div class="assign-row">
        <input type="text" list="knownPeopleDatalist" placeholder="Type to search all ${NAMED_PEOPLE.length} people or add new…">
        <button type="button" class="btn ok xs" data-act="save">Save</button>
        <button type="button" class="btn bad xs" data-act="ignore">Ignore</button>
      </div>
    </div>`;
  }).join('');

  $('#clusterList').querySelectorAll('.cluster-card').forEach(card => {
    const cid = Number(card.dataset.cid);
    const cidx = Number(card.dataset.cidx);
    const inp = $('input', card);
    const chipBox = $('[data-qchips]', card);
    const clObj = cl[cidx];
    renderClusterQuickChips(chipBox, inp, '');
    inp.addEventListener('input', () => renderClusterQuickChips(chipBox, inp, inp.value));
    card.querySelectorAll('.crop-strip img').forEach(img => {
      img.addEventListener('click', () => {
        const samps = (clObj && clObj.samples || []).filter(s => s.rel_path);
        if (samps.length){
          const idx = Math.min(samps.length - 1, Number(img.dataset.sidx || 0));
          openLightboxFrom(samps, idx);
        }
      });
    });
    const saveBtn = $('[data-act="save"]', card);
    const ignBtn = $('[data-act="ignore"]', card);
    const doSave = async () => {
      const nm = inp.value.trim(); if (!nm){ toast('Tap a name chip or type a name first'); inp.focus(); return; }
      saveBtn.disabled = true;
      ignBtn.disabled = true;
      saveBtn.textContent = 'Saving…';
      try {
        const resp = await fetch(`/api/photo-vault/clusters/${cid}/assign`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: nm })
        });
        const r = await resp.json().catch(() => ({ ok: false, error: `HTTP ${resp.status}` }));
        if (r.ok){
          toast(`Saved ${r.name} (${Number(r.faces_updated || 0).toLocaleString()} faces)`);
          card.remove();
          const rem = $$('#clusterList .cluster-card').length;
          $('#btnPplAssign').textContent = `Name Faces (${rem})`;
          if (!rem) $('#clusterList').innerHTML = '<div class="box meta">All loaded face clusters are named! Tap Refresh for more.</div>';
          loadSummary();
        } else {
          toast('Save failed: ' + (r.error || `HTTP ${resp.status}`));
          saveBtn.disabled = false; ignBtn.disabled = false; saveBtn.textContent = 'Save';
        }
      } catch(err){
        toast('Save failed: ' + err);
        saveBtn.disabled = false; ignBtn.disabled = false; saveBtn.textContent = 'Save';
      }
    };
    saveBtn.addEventListener('click', doSave);
    inp.addEventListener('keydown', e => { if (e.key === 'Enter') doSave(); });
    ignBtn.addEventListener('click', async () => {
      saveBtn.disabled = true; ignBtn.disabled = true; ignBtn.textContent = 'Ignoring…';
      try {
        const resp = await fetch(`/api/photo-vault/clusters/${cid}/ignore`, { method: 'POST' });
        const r = await resp.json().catch(() => ({ ok: false, error: `HTTP ${resp.status}` }));
        if (r.ok){
          toast(`Ignored cluster #${cid}`);
          card.remove();
          const rem = $$('#clusterList .cluster-card').length;
          $('#btnPplAssign').textContent = `Name Faces (${rem})`;
        } else {
          toast('Ignore failed: ' + (r.error || `HTTP ${resp.status}`));
          saveBtn.disabled = false; ignBtn.disabled = false; ignBtn.textContent = 'Ignore';
        }
      } catch(err){
        toast('Ignore failed: ' + err);
        saveBtn.disabled = false; ignBtn.disabled = false; ignBtn.textContent = 'Ignore';
      }
    });
  });
}

/* ---------- Sync Copy Helpers ---------- */
async function copyText(txt, label){
  try { await navigator.clipboard.writeText(txt); toast(`Copied ${label}`); }
  catch(_){ toast('Copy failed — select manually'); }
}
$('#btnCopyDevId').addEventListener('click', () => copyText($('#stDevId').textContent.trim(), 'Device ID'));
$('#btnCopyAddrs').addEventListener('click', () => copyText($('#stAddrs').textContent.trim(), 'Device Addresses'));

// Fire initial photo grid & summary in parallel so photos render immediately without waiting on summary scans
runSearch({ reset: true });
loadSummary().catch(() => {});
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

    vis_mode = str(body.get("visual_mode") or "").strip().lower()
    if vis_mode == "loose":
        vis_mode = "broad"
    if vis_mode not in ("strict", "balanced", "broad"):
        vis_mode = ""
    mode_defaults = getattr(pai, "VISUAL_MODE_THRESHOLDS", {"strict": 0.065, "balanced": 0.045, "broad": 0.032})
    default_min_vis = mode_defaults.get(vis_mode, getattr(pai, "DEFAULT_MIN_VISUAL", 0.045))
    min_vis = _safe_float(body.get("min_visual"), default_min_vis, 0.0, 1.0)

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
        "min_visual": min_vis,
        "visual_mode": vis_mode,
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
    summary_lock = threading.Lock()
    summary_cache: dict[str, Any] = {"ts": 0.0, "data": None}
    summary_ttl_s = 20.0

    def _invalidate_summary() -> None:
        with summary_lock:
            summary_cache["ts"] = 0.0
            summary_cache["data"] = None

    def _get_summary_cached() -> dict[str, Any]:
        now_m = time.monotonic()
        with summary_lock:
            cached = summary_cache["data"]
            age = now_m - float(summary_cache["ts"])
            if cached is not None and age < summary_ttl_s:
                out = dict(cached)
                # Refresh tiny live_status JSON (~0.1 ms) so indexing pill stays current
                st_p = archive_root / "ai_index_status.json"
                if st_p.exists():
                    try:
                        out["live_status"] = json.loads(st_p.read_text(encoding="utf-8"))
                    except Exception:
                        pass
                return out
        spa, pai, _, _ = _load_photo_modules()
        summ = pai.get_ai_summary(archive_root)
        st = spa.get_archive_status(archive_root)
        summ["unpack_status"] = st.get("unpack_status") or {}
        summ["syncthing_device_id"] = _read_syncthing_device_id(syncthing_cfg)
        with summary_lock:
            summary_cache["ts"] = time.monotonic()
            summary_cache["data"] = dict(summ)
        return summ

    siglip_warm_started = False
    siglip_warm_lock = threading.Lock()

    def _ensure_siglip_warm_async() -> None:
        nonlocal siglip_warm_started
        with siglip_warm_lock:
            if siglip_warm_started:
                return
            siglip_warm_started = True
        try:
            _, pai, _, _ = _load_photo_modules()
            pai.warm_siglip_text_async(archive_root)
        except Exception:
            pass

    if prewarm:
        if os.environ.get("ARMORY_PHOTO_PREWARM_SIGLIP", "0") == "1":
            _ensure_siglip_warm_async()
        try:
            import phone_sync_backfill as psb  # type: ignore

            psb.start_syncthing_watcher_thread(archive_root=archive_root, syncthing_cfg=syncthing_cfg)
        except Exception:
            pass
        threading.Thread(target=lambda: _get_summary_cached(), name="photo-summary-prewarm", daemon=True).start()

    @app.get("/photo-search")
    def photo_search_page() -> Response:
        if prewarm:
            _ensure_siglip_warm_async()
        return Response(PHOTO_SEARCH_HTML, mimetype="text/html; charset=utf-8")

    @app.get("/api/photo-vault/summary")
    def api_photo_vault_summary() -> Response:
        return jsonify(_get_summary_cached())

    @app.post("/api/photo-vault/search")
    def api_photo_vault_search() -> Response:
        _, pai, _, _ = _load_photo_modules()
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
            visual_mode=f["visual_mode"],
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
            "visual_mode": f["visual_mode"],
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
        _, pai, _, _ = _load_photo_modules()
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
        _, pai, _, _ = _load_photo_modules()
        return jsonify(pai.get_burst_members(archive_root, burst_group_id))

    @app.get("/api/photo-vault/day-nav")
    def api_photo_vault_day_nav() -> Response:
        _, pai, _, _ = _load_photo_modules()
        date_q = str(request.args.get("date") or "").strip()
        cb = str(request.args.get("collapse_bursts", "1")).strip().lower() not in ("0", "false", "no")
        res = pai.get_day_navigation(archive_root, date_q, collapse_bursts=cb)
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.get("/api/photo-vault/similar/<sha256>")
    def api_photo_vault_similar(sha256: str) -> Response:
        _, pai, _, _ = _load_photo_modules()
        limit = min(120, max(1, request.args.get("limit", default=40, type=int)))
        min_sim = max(0.20, min(0.99, request.args.get("min_sim", default=0.55, type=float)))
        return jsonify(pai.find_similar_photos(archive_root, sha256, limit=limit, min_sim=min_sim))

    @app.post("/api/photo-vault/photos/<sha256>/people")
    def api_photo_vault_tag_person(sha256: str) -> Response:
        _, pai, _, _ = _load_photo_modules()
        body = request.get_json(silent=True) or {}
        res = pai.tag_photo_person(archive_root, sha256, str(body.get("name") or ""), remove=bool(body.get("remove", False)))
        if res.get("ok"):
            _invalidate_summary()
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.get("/api/photo-vault/photos/<sha256>/faces")
    def api_photo_vault_photo_faces(sha256: str) -> Response:
        _, pai, _, _ = _load_photo_modules()
        return jsonify(pai.get_photo_faces(archive_root, sha256))

    @app.post("/api/photo-vault/faces/<int:face_id>/assign")
    def api_photo_vault_assign_face(face_id: int) -> Response:
        _, pai, _, _ = _load_photo_modules()
        body = request.get_json(silent=True) or {}
        try:
            res = pai.assign_face_to_person(
                archive_root,
                face_id,
                str(body.get("name") or ""),
                clear=bool(body.get("clear", False)),
                async_recluster=bool(prewarm),
            )
            if res.get("ok"):
                _invalidate_summary()
            return jsonify(res), (200 if res.get("ok") else 400)
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)[:180]}), 500

    @app.get("/api/photo-vault/saved-places")
    def api_photo_vault_saved_places_get() -> Response:
        _, _, ppl, _ = _load_photo_modules()
        return jsonify({"places": ppl.load_saved_places(archive_root, seed_default=False)})

    @app.get("/api/photo-vault/frequent-spots")
    def api_photo_vault_frequent_spots() -> Response:
        _, pai, ppl, _ = _load_photo_modules()
        min_p = _safe_int(request.args.get("min_photos"), 10, 2, 500)
        lim = _safe_int(request.args.get("limit"), 30, 1, 60)
        conn = pai.open_ai_db(archive_root)
        spots = ppl.get_frequent_unpinned_spots(conn, archive_root, min_photos=min_p, limit=lim)
        conn.close()
        return jsonify({"spots": spots, "count": len(spots)})

    @app.post("/api/photo-vault/frequent-spots/dismiss")
    def api_photo_vault_frequent_spots_dismiss() -> Response:
        _, _, ppl, _ = _load_photo_modules()
        body = request.get_json(silent=True) or {}
        try:
            lat = float(body["lat"])
            lon = float(body["lon"])
        except Exception:
            return jsonify({"ok": False, "error": "invalid_lat_lon"}), 400
        rad = _safe_float(body.get("radius_m"), 140.0, 50.0, 500.0)
        res = ppl.dismiss_unpinned_spot(archive_root, lat=lat, lon=lon, radius_m=rad, label=str(body.get("label") or ""))
        return jsonify(res)

    @app.post("/api/photo-vault/saved-places")
    def api_photo_vault_saved_places_post() -> Response:
        _, pai, ppl, _ = _load_photo_modules()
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
        pai.index_places_and_kinds(archive_root, recover_gps=False, allow_network=False, force_retag=True, progress_cb=None)
        c_cnt = pai.open_ai_db(archive_root)
        hit_n = int(
            c_cnt.execute(
                "SELECT COUNT(*) FROM photo_meta_ext WHERE place_source='saved_place' AND venue_name=?",
                (res["place"]["name"],),
            ).fetchone()[0]
        )
        c_cnt.close()
        res["retagged"] = hit_n
        _invalidate_summary()
        return jsonify(res)

    @app.delete("/api/photo-vault/saved-places/<place_id>")
    def api_photo_vault_saved_places_del(place_id: str) -> Response:
        _, pai, ppl, _ = _load_photo_modules()
        res = ppl.delete_saved_place(archive_root, place_id)
        pai.index_places_and_kinds(archive_root, recover_gps=False, allow_network=False, force_retag=True, progress_cb=None)
        _invalidate_summary()
        return jsonify(res)

    @app.post("/api/photo-vault/ask-ai")
    def api_photo_vault_ask_ai() -> Response:
        import time as _time
        from PIL import Image, ImageOps

        t0 = _time.perf_counter()
        _, pai, _, _ = _load_photo_modules()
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
        _, pai, _, _ = _load_photo_modules()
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
            samp_rows = conn.execute(
                """
                SELECT f.crop_rel, f.sha256, p.rel_path, p.orig_name, p.local_date,
                       COALESCE(p.lat, m.inferred_lat) AS lat,
                       COALESCE(p.lon, m.inferred_lon) AS lon,
                       m.place_name, m.venue_name, m.place_city, m.street_name, m.nearby_places, m.place_source,
                       s.siglip_idx
                FROM faces f
                JOIN cat.photos p ON p.sha256 = f.sha256
                LEFT JOIN photo_meta_ext m ON m.sha256 = f.sha256
                LEFT JOIN photo_ai_state s ON s.sha256 = f.sha256
                WHERE f.cluster_id=? AND f.crop_rel IS NOT NULL
                ORDER BY f.det_score DESC
                LIMIT 6
                """,
                (cid,),
            ).fetchall()
            crops = [str(cr["crop_rel"]) for cr in samp_rows]
            samples = [
                {
                    "crop_rel": str(cr["crop_rel"]),
                    "sha256": str(cr["sha256"]),
                    "rel_path": str(cr["rel_path"] or ""),
                    "orig_name": str(cr["orig_name"] or ""),
                    "local_date": str(cr["local_date"] or ""),
                    "lat": cr["lat"],
                    "lon": cr["lon"],
                    "place_name": str(cr["place_name"] or ""),
                    "venue_name": str(cr["venue_name"] or ""),
                    "place_city": str(cr["place_city"] or ""),
                    "street_name": str(cr["street_name"] or ""),
                    "nearby_places": str(cr["nearby_places"] or ""),
                    "place_source": str(cr["place_source"] or ""),
                    "siglip_idx": cr["siglip_idx"],
                    "people": [],
                }
                for cr in samp_rows
            ]
            clusters.append({"cluster_id": cid, "face_count": int(r["face_count"]), "crops": crops, "samples": samples})
        named = [
            dict(r)
            for r in conn.execute(
                """
                SELECT p.person_id, p.name, COUNT(DISTINCT u.sha256) AS photos,
                       (SELECT f.crop_rel FROM faces f WHERE f.person_id = p.person_id AND f.crop_rel IS NOT NULL ORDER BY f.det_score DESC LIMIT 1) AS avatar_crop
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
        _, pai, _, _ = _load_photo_modules()
        body = request.get_json(silent=True) or {}
        try:
            res = pai.assign_cluster_to_person(
                archive_root,
                cluster_id,
                str(body.get("name") or ""),
                async_recluster=bool(prewarm),
            )
            if res.get("ok"):
                _invalidate_summary()
            return jsonify(res), (200 if res.get("ok") else 400)
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)[:180]}), 500

    @app.post("/api/photo-vault/clusters/<int:cluster_id>/ignore")
    def api_photo_vault_ignore(cluster_id: int) -> Response:
        _, pai, _, _ = _load_photo_modules()
        try:
            res = pai.ignore_cluster(archive_root, cluster_id)
            if res.get("ok"):
                _invalidate_summary()
            return jsonify(res)
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)[:180]}), 500

    @app.post("/api/photo-vault/people/<int:person_id>/rename")
    def api_photo_vault_person_rename(person_id: int) -> Response:
        _, pai, _, _ = _load_photo_modules()
        body = request.get_json(silent=True) or {}
        try:
            res = pai.rename_or_merge_person(
                archive_root,
                person_id,
                new_name=str(body.get("name") or ""),
                async_recluster=bool(prewarm),
            )
            if res.get("ok"):
                _invalidate_summary()
            return jsonify(res), (200 if res.get("ok") else 400)
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)[:180]}), 500

    @app.post("/api/photo-vault/people/merge")
    def api_photo_vault_person_merge() -> Response:
        _, pai, _, _ = _load_photo_modules()
        body = request.get_json(silent=True) or {}
        try:
            src_id = int(body.get("source_id") or 0)
            tgt_id = int(body.get("target_id") or 0)
        except Exception:
            return jsonify({"ok": False, "error": "invalid_person_ids"}), 400
        try:
            res = pai.rename_or_merge_person(
                archive_root,
                src_id,
                target_person_id=tgt_id,
                async_recluster=bool(prewarm),
            )
            if res.get("ok"):
                _invalidate_summary()
            return jsonify(res), (200 if res.get("ok") else 400)
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)[:180]}), 500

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
        if (w_req and 64 <= w_req <= 1600) or is_heic:
            _, _, _, pth = _load_photo_modules()
            w_bucket = w_req if (w_req and 64 <= w_req <= 1600) else 1600
            thumb_p, mime = pth.get_or_build_thumb(base, target, rel_norm, width=w_bucket)
            if thumb_p is not None and thumb_p.exists():
                resp = send_file(thumb_p, mimetype=mime, max_age=31536000, conditional=True)
                resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
                return resp
        resp = send_file(target, max_age=86400, conditional=True)
        return resp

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
