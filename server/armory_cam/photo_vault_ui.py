"""Local Photo Vault Strict Search, 2-Minute Face Naming & Syncthing Pairing UI (`/photo-search`).

Registered on `ArmoryCamDVR` (`http://192.168.1.152:8766/photo-search`) with zero Docker/DB servers.
Queries `S:\\PhotoArchive\\photo_index.sqlite` + `siglip_embeddings.npy` via `photo_ai_index.py`.
"""

from __future__ import annotations

import io
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from flask import Flask, Response, abort, jsonify, request, send_file

SKILL_SCRIPTS_DIR = Path(r"C:\Users\davef\.gemini\config\skills\pixel-media-grabber\scripts")
DEFAULT_ARCHIVE_ROOT = Path(r"S:\PhotoArchive")
SYNCTHING_CONFIG_PATH = Path(r"C:\Users\davef\Tools\syncthing\config\config.xml")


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
  --acc:#38bdf8;--ok:#34d399;--warn:#f59e0b;--bad:#f87171;
}
*{box-sizing:border-box}
html,body{margin:0;padding:0;background:var(--bg);color:var(--tx);font:14px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;overflow-x:hidden}
header{position:sticky;top:0;z-index:20;background:rgba(13,17,23,.94);backdrop-filter:blur(8px);border-bottom:1px solid var(--bd);padding:10px 12px}
.hdr-row{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;max-width:1200px;margin:0 auto}
.brand{font-weight:700;font-size:15px;letter-spacing:.2px;display:flex;align-items:center;gap:6px}
.kpis{display:flex;gap:6px;flex-wrap:wrap;font-size:11px;color:var(--mut)}
.kpi{background:var(--card2);border:1px solid var(--bd);border-radius:999px;padding:2px 8px}
.tabs{display:flex;gap:6px;max-width:1200px;margin:8px auto 0;overflow-x:auto}
.tab{border:1px solid var(--bd);background:var(--card);color:var(--tx);border-radius:8px;padding:7px 11px;font-size:13px;font-weight:600;cursor:pointer;white-space:nowrap}
.tab.on{background:var(--acc);color:#06121c;border-color:var(--acc)}
main{max-width:1200px;margin:0 auto;padding:12px}
.panel{display:none}.panel.on{display:block}
.box{background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:12px;margin-bottom:12px}
.grid-form{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:8px}
label{display:flex;flex-direction:column;gap:4px;font-size:11px;color:var(--mut);font-weight:600}
input[type=text],input[type=date],input[type=search]{width:100%;background:var(--bg);color:var(--tx);border:1px solid var(--bd);border-radius:8px;padding:8px 10px;font-size:13px}
input[type=range]{width:100%;accent-color:var(--acc)}
.chips{display:flex;gap:6px;flex-wrap:wrap;margin-top:6px}
.chip{border:1px solid var(--bd);background:var(--card2);color:var(--tx);border-radius:999px;padding:5px 10px;font-size:12px;cursor:pointer;user-select:none}
.chip.on{background:var(--ok);color:#052016;border-color:var(--ok);font-weight:700}
.btn{border:1px solid var(--bd);background:var(--card2);color:var(--tx);border-radius:8px;padding:8px 13px;font-size:13px;font-weight:600;cursor:pointer}
.btn.acc{background:var(--acc);color:#06121c;border-color:var(--acc)}
.btn.ok{background:var(--ok);color:#052016;border-color:var(--ok)}
.btn.bad{background:transparent;color:var(--bad);border-color:var(--bad)}
.btn.xs{padding:5px 9px;font-size:12px}
.bar{display:flex;gap:8px;align-items:center;justify-content:space-between;flex-wrap:wrap;margin-top:10px}
.meta{font-size:12px;color:var(--mut)}
.results{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:10px}
.card{background:var(--card);border:1px solid var(--bd);border-radius:10px;overflow:hidden;display:flex;flex-direction:column}
.card img{width:100%;aspect-ratio:1/1;object-fit:cover;background:#080b10;cursor:pointer;display:block}
.card-b{padding:8px;display:flex;flex-direction:column;gap:4px}
.card-date{font-size:11px;color:var(--acc);font-weight:700}
.card-tags{display:flex;gap:4px;flex-wrap:wrap}
.tag{font-size:10px;background:var(--card2);border:1px solid var(--bd);border-radius:6px;padding:1px 6px;color:var(--tx)}
.tag.p{border-color:var(--ok);color:var(--ok)}
.ocr-snip{font-size:11px;color:var(--mut);overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;word-break:break-word}
.cluster-card{background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:10px;margin-bottom:10px}
.crop-strip{display:flex;gap:6px;overflow-x:auto;padding-bottom:6px}
.crop-strip img{width:76px;height:76px;border-radius:10px;object-fit:cover;border:1px solid var(--bd);flex:0 0 auto}
.assign-row{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-top:8px}
.assign-row input{flex:1 1 130px;min-width:120px}
.qr-wrap{display:flex;gap:14px;flex-wrap:wrap;align-items:flex-start}
.qr-wrap img{width:180px;height:180px;border-radius:10px;background:#fff;padding:8px}
.code{font-family:ui-monospace,Consolas,monospace;font-size:12px;background:var(--bg);border:1px solid var(--bd);border-radius:6px;padding:6px 8px;word-break:break-all}
.tbl{width:100%;border-collapse:collapse;font-size:12px;margin-top:8px}
.tbl th,.tbl td{border-bottom:1px solid var(--bd);padding:6px;text-align:left;word-break:break-word}
.tbl th{color:var(--mut);font-weight:600}
#lb{position:fixed;inset:0;z-index:50;background:rgba(0,0,0,.92);display:none;align-items:center;justify-content:center;flex-direction:column;padding:12px}
#lb.on{display:flex}
#lb img{max-width:96vw;max-height:78vh;border-radius:8px;object-fit:contain}
#lb .lb-cap{margin-top:10px;max-width:92vw;font-size:12px;color:var(--tx);text-align:center}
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
    <button class="tab" data-tab="people">👤 Name People</button>
    <button class="tab" data-tab="sync">📱 Pixel Syncthing</button>
  </div>
</header>

<main>
  <section class="panel on" id="tab-search">
    <div class="box">
      <div class="grid-form">
        <label>Visual Scene (SigLIP)
          <input id="fVisual" type="search" placeholder="house framing, at the beach, receipt…">
        </label>
        <label>Exact Printed Text (OCR)
          <input id="fOcr" type="search" placeholder="woodhaven cabinets">
        </label>
        <label>From Date
          <input id="fSince" type="date">
        </label>
        <label>To Date
          <input id="fUntil" type="date">
        </label>
      </div>
      <div style="margin-top:10px">
        <div class="meta">Must Include ALL Selected People (Strict AND):</div>
        <div class="chips" id="peopleChips"><span class="meta">No named people yet — name clusters in 👤 Name People.</span></div>
      </div>
      <div class="bar">
        <label style="flex:1 1 160px;max-width:240px">
          <span>Visual Strictness Floor: <strong id="minVisVal">0.08</strong></span>
          <input id="fMinVis" type="range" min="0.02" max="0.22" step="0.01" value="0.08">
        </label>
        <div style="display:flex;gap:6px">
          <button class="btn" id="btnClear" type="button">Clear</button>
          <button class="btn acc" id="btnSearch" type="button">Search Strictly</button>
        </div>
      </div>
    </div>
    <div class="meta" id="resMeta" style="margin-bottom:8px"></div>
    <div class="results" id="resGrid"></div>
  </section>

  <section class="panel" id="tab-people">
    <div class="box">
      <div style="font-weight:700;margin-bottom:4px">2-Minute Face Naming & Age-Cluster Merge</div>
      <div class="meta">Tap a cluster's name below. To merge a child's toddler + older clusters, assign the exact same name — the engine keeps separate sub-centroids for every age group automatically.</div>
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
          <div class="meta">Device Addresses (paste into OptiPlex device on Pixel for direct LAN + Tailscale):</div>
          <div class="code">tcp://192.168.1.152:22000, quic://192.168.1.152:22000, tcp://100.77.163.101:22000</div>
        </div>
      </div>
      <table class="tbl">
        <thead><tr><th>Folder ID</th><th>Pixel Folder</th><th>Pixel Mode</th></tr></thead>
        <tbody>
          <tr><td><code>pixel-dcim</code></td><td><code>/DCIM</code></td><td>Send Only</td></tr>
          <tr><td><code>pixel-pictures</code></td><td><code>/Pictures</code></td><td>Send Only</td></tr>
          <tr><td><code>pixel-movies</code></td><td><code>/Movies</code></td><td>Send Only</td></tr>
          <tr><td><code>pixel-download-media</code></td><td><code>/Download</code></td><td>Send Only</td></tr>
          <tr><td><code>pixel-timeline</code></td><td><code>/Download/TimelineSync</code></td><td>Send Only</td></tr>
          <tr><td><code>pixel-armoryfit</code></td><td><code>/Documents/ArmoryFit Backup</code></td><td>Send &amp; Receive</td></tr>
        </tbody>
      </table>
    </div>
  </section>
</main>

<div id="lb"><img id="lbImg" src=""><div class="lb-cap" id="lbCap"></div></div>
<div id="toast"></div>

<script>
const $ = (s, r=document) => r.querySelector(s);
let SELECTED_PEOPLE = new Set();
let NAMED_PEOPLE = [];

function toast(msg){
  const t = $('#toast'); t.textContent = msg; t.style.display = 'block';
  clearTimeout(window._tt); window._tt = setTimeout(() => t.style.display = 'none', 2600);
}
function esc(s){ return String(s ?? '').replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m])); }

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
$('#lb').addEventListener('click', () => $('#lb').classList.remove('on'));

async function loadSummary(){
  const d = await (await fetch('/api/photo-vault/summary')).json();
  $('#kpiBar').innerHTML = `
    <span class="kpi">Photos: ${Number(d.total_photos||0).toLocaleString()}</span>
    <span class="kpi">SigLIP: ${Number(d.siglip_indexed||0).toLocaleString()}</span>
    <span class="kpi">Faces: ${Number(d.faces_detected||0).toLocaleString()}</span>
    <span class="kpi">OCR: ${Number(d.ocr_with_text||0).toLocaleString()}</span>`;
  $('#stDevId').textContent = d.syncthing_device_id || 'Not configured';
  NAMED_PEOPLE = d.named_people || [];
  renderPeopleChips();
}

function renderPeopleChips(){
  const box = $('#peopleChips');
  if (!NAMED_PEOPLE.length){
    box.innerHTML = '<span class="meta">No named people yet — name clusters in 👤 Name People.</span>';
    return;
  }
  box.innerHTML = NAMED_PEOPLE.map(p =>
    `<button type="button" class="chip ${SELECTED_PEOPLE.has(p.name)?'on':''}" data-p="${esc(p.name)}">${esc(p.name)} (${p.photos})</button>`
  ).join('');
  box.querySelectorAll('[data-p]').forEach(el => {
    el.addEventListener('click', () => {
      const n = el.dataset.p;
      if (SELECTED_PEOPLE.has(n)) SELECTED_PEOPLE.delete(n); else SELECTED_PEOPLE.add(n);
      renderPeopleChips();
    });
  });
}

async function runSearch(){
  const payload = {
    people: Array.from(SELECTED_PEOPLE),
    ocr: $('#fOcr').value.trim(),
    visual: $('#fVisual').value.trim(),
    min_visual: Number($('#fMinVis').value || 0.08),
    since: $('#fSince').value,
    until: $('#fUntil').value,
    limit: 60,
  };
  $('#resMeta').textContent = 'Searching strictly…';
  const d = await (await fetch('/api/photo-vault/search', {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)
  })).json();
  if (d.strict_note){
    $('#resMeta').textContent = d.strict_note;
    $('#resGrid').innerHTML = '';
    return;
  }
  $('#resMeta').textContent = `${d.total_matching} exact match(es) (from ${d.hard_pool_count} hard-filtered photos; showing ${d.count})`;
  $('#resGrid').innerHTML = (d.items || []).map(it => {
    const src = `/api/photo-vault/media/${encodeURI(it.rel_path)}?w=420`;
    const full = `/api/photo-vault/media/${encodeURI(it.rel_path)}`;
    const ppl = (it.people || []).map(n => `<span class="tag p">${esc(n)}</span>`).join('');
    const vtag = it.visual_score != null ? `<span class="tag">vis ${Number(it.visual_score).toFixed(2)}</span>` : '';
    const ocr = it.ocr_text ? `<div class="ocr-snip">${esc(it.ocr_text.slice(0,120))}</div>` : '';
    return `<div class="card">
      <img loading="lazy" src="${src}" data-full="${full}" data-cap="${esc(it.local_date + ' · ' + it.orig_name + (it.ocr_text ? ' — ' + it.ocr_text.slice(0,180) : ''))}">
      <div class="card-b">
        <div class="card-date">${esc(it.local_date)}</div>
        <div class="card-tags">${ppl}${vtag}</div>
        ${ocr}
      </div>
    </div>`;
  }).join('') || '<div class="meta">0 matches under these strict constraints (no loose filler padded).</div>';
  $('#resGrid').querySelectorAll('img').forEach(img => {
    img.addEventListener('click', () => {
      $('#lbImg').src = img.dataset.full;
      $('#lbCap').textContent = img.dataset.cap;
      $('#lb').classList.add('on');
    });
  });
}

$('#btnSearch').addEventListener('click', runSearch);
$('#btnClear').addEventListener('click', () => {
  $('#fVisual').value = ''; $('#fOcr').value = ''; $('#fSince').value = ''; $('#fUntil').value = '';
  SELECTED_PEOPLE.clear(); renderPeopleChips(); runSearch();
});
['#fVisual','#fOcr'].forEach(sel => $(sel).addEventListener('keydown', e => { if (e.key === 'Enter') runSearch(); }));

async function loadClusters(){
  const d = await (await fetch('/api/photo-vault/clusters')).json();
  NAMED_PEOPLE = d.named_people || [];
  renderPeopleChips();
  $('#namedSummary').innerHTML = NAMED_PEOPLE.map(p => `<span class="chip on">${esc(p.name)} (${p.photos})</span>`).join('') || '<span class="meta">No named people yet.</span>';
  const cl = d.clusters || [];
  if (!cl.length){
    $('#clusterList').innerHTML = '<div class="box meta">No unnamed recurring face clusters waiting right now (either all named or face indexing is still running).</div>';
    return;
  }
  const presets = ['Dave', 'Jenna', 'Avenleigh', ...NAMED_PEOPLE.map(p => p.name)].filter((v,i,a) => a.indexOf(v) === i);
  $('#clusterList').innerHTML = cl.map(c => `
    <div class="cluster-card" data-cid="${c.cluster_id}">
      <div class="meta" style="margin-bottom:6px"><strong>Cluster #${c.cluster_id}</strong> · ${c.face_count} photo(s)</div>
      <div class="crop-strip">${(c.crops||[]).map(cr => `<img loading="lazy" src="/api/photo-vault/media/${encodeURI(cr)}">`).join('')}</div>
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
) -> None:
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
        res = pai.hard_constraint_search(
            archive_root,
            people=list(body.get("people") or []),
            ocr=str(body.get("ocr") or ""),
            visual=str(body.get("visual") or ""),
            min_visual=float(body.get("min_visual") if body.get("min_visual") is not None else 0.08),
            date=str(body.get("date") or ""),
            since=str(body.get("since") or ""),
            until=str(body.get("until") or ""),
            filename=str(body.get("filename") or ""),
            limit=min(120, max(1, int(body.get("limit") or 60))),
        )
        return jsonify(res)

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
                SELECT p.person_id, p.name, COUNT(DISTINCT f.sha256) AS photos
                FROM people p LEFT JOIN faces f ON f.person_id=p.person_id
                WHERE p.ignored=0
                GROUP BY p.person_id
                ORDER BY photos DESC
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
            target.relative_to(base)
        except ValueError:
            abort(404)
        if not target.exists() or not target.is_file():
            abort(404)
        w_req = request.args.get("w", type=int)
        if w_req and 64 <= w_req <= 1200 and target.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
            try:
                from PIL import Image, ImageOps

                with Image.open(target) as im:
                    im = ImageOps.exif_transpose(im)
                    if im.mode != "RGB":
                        im = im.convert("RGB")
                    im.thumbnail((w_req, w_req), Image.Resampling.BILINEAR)
                    buf = io.BytesIO()
                    im.save(buf, format="JPEG", quality=82)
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
