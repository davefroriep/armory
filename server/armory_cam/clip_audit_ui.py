"""Share-Card-inspired Interactive Daily Auto-Clip Ground-Truth Review UI."""

from __future__ import annotations

CLIP_AUDIT_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="robots" content="noindex, nofollow">
<title>Armory Fit · Daily Auto-Clip Review</title>
<style>
:root{
  --bg:#070b11;--card:#0e1520;--card2:#131d2b;--line:#1e293b;
  --fg:#f1f5f9;--mut:#94a3b8;--acc:#38bdf8;--ok:#22c55e;--warn:#f59e0b;--bad:#ef4444;
}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{
  margin:0;background:var(--bg);color:var(--fg);
  font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;
  line-height:1.4;-webkit-font-smoothing:antialiased;overflow-x:hidden;
}
.wrap{max-width:1180px;margin:0 auto;padding:14px 12px 64px}
.hero{
  background:linear-gradient(135deg,#0f172a,#090e17);
  border:1px solid var(--line);border-radius:16px;padding:16px;margin-bottom:12px;
}
.hero-top{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;flex-wrap:wrap}
.eyebrow{font-size:11px;font-weight:800;letter-spacing:.11em;text-transform:uppercase;color:var(--acc)}
h1{margin:4px 0 4px;font-size:clamp(22px,4vw,28px);line-height:1.15}
.sub{color:var(--mut);font-size:13px}
.nav{display:flex;align-items:center;gap:7px;flex-wrap:wrap}
select,button,input,textarea{font:inherit;color:inherit}
select{
  background:var(--card2);color:var(--fg);border:1px solid var(--line);
  border-radius:10px;padding:8px 10px;font-size:13px;font-weight:600;max-width:100%;
}
.btn{
  appearance:none;display:inline-flex;align-items:center;justify-content:center;gap:5px;
  background:var(--card2);color:var(--fg);border:1px solid var(--line);
  border-radius:10px;padding:7px 11px;font-size:12.5px;font-weight:700;cursor:pointer;
  text-decoration:none;white-space:nowrap;-webkit-tap-highlight-color:transparent;
}
.btn:hover{border-color:var(--acc);color:var(--acc)}
.btn:disabled{opacity:.42;cursor:not-allowed}
.btn.sm{padding:5px 9px;font-size:12px;border-radius:8px}
.btn.acc{background:rgba(56,189,248,.16);border-color:rgba(56,189,248,.5);color:#7dd3fc}
.btn.ok{background:rgba(34,197,94,.16);border-color:rgba(34,197,94,.5);color:#86efac}
.btn.warn{background:rgba(245,158,11,.16);border-color:rgba(245,158,11,.5);color:#fcd34d}
.prog-wrap{margin-top:12px}
.prog-head{display:flex;align-items:center;justify-content:space-between;font-size:12px;color:var(--mut);margin-bottom:5px;font-weight:700}
.prog-bar{height:8px;background:#0a1019;border:1px solid var(--line);border-radius:999px;overflow:hidden}
.prog-fill{height:100%;background:linear-gradient(90deg,var(--acc),var(--ok));width:0%;transition:width .25s ease}

.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:10px;margin-bottom:12px}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:11px 12px}
.kpi .lbl{font-size:10.5px;text-transform:uppercase;letter-spacing:.05em;color:var(--mut);font-weight:700}
.kpi .val{font-size:21px;font-weight:800;margin-top:2px}
.kpi .hint{font-size:11.5px;color:var(--mut);margin-top:2px}

.sticky-bar{
  position:sticky;top:6px;z-index:20;
  background:rgba(14,21,32,.94);backdrop-filter:blur(10px);
  border:1px solid var(--line);border-radius:14px;padding:9px 11px;margin-bottom:14px;
  display:flex;flex-direction:column;gap:8px;
}
.bar-row{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.seg{
  display:inline-flex;align-items:center;gap:2px;
  background:var(--bg);border:1px solid var(--line);border-radius:999px;padding:2px;
}
.spd{
  appearance:none;border:0;background:transparent;border-radius:999px;
  padding:4px 9px;font-size:11.5px;font-weight:800;color:var(--mut);cursor:pointer;
  -webkit-tap-highlight-color:transparent;
}
.spd.on{background:rgba(56,189,248,.18);color:var(--acc)}
.nav-pills{display:flex;flex-wrap:wrap;gap:6px}
.pill-link{
  display:inline-flex;align-items:center;gap:5px;padding:4px 10px;border-radius:999px;
  border:1px solid var(--line);background:var(--card2);color:var(--fg);
  text-decoration:none;font-size:11.5px;font-weight:700;white-space:nowrap;
}
.pill-link:hover{border-color:var(--acc);color:var(--acc)}
.pill-link.done{border-color:rgba(34,197,94,.55);background:rgba(34,197,94,.12);color:#86efac}

.pill{
  display:inline-flex;align-items:center;gap:4px;padding:2px 8px;border-radius:999px;
  font-size:11px;font-weight:800;border:1px solid var(--line);background:#172338;color:#cbd5e1;white-space:nowrap;
}
.pill.ok{background:rgba(34,197,94,.16);border-color:rgba(34,197,94,.5);color:#86efac}
.pill.warn{background:rgba(245,158,11,.16);border-color:rgba(245,158,11,.5);color:#fcd34d}
.pill.bad{background:rgba(239,68,68,.16);border-color:rgba(239,68,68,.5);color:#fca5a5}
.pill.acc{background:rgba(56,189,248,.15);border-color:rgba(56,189,248,.45);color:#7dd3fc}

.ex-group{margin-bottom:22px;scroll-margin-top:110px}
.ex-h{display:flex;align-items:center;gap:10px;margin:0 0 10px}
.num{
  display:inline-grid;place-items:center;width:28px;height:28px;border-radius:8px;
  background:rgba(56,189,248,.15);color:var(--acc);font-weight:800;font-size:12px;flex:0 0 auto;
}
.ex-h h2{margin:0;font-size:17.5px;font-weight:800;flex:1;min-width:0}
.ex-cnt{font-size:12px;color:var(--mut);font-weight:700}

.grid{display:grid;grid-template-columns:1fr;gap:14px}
@media (min-width:1060px){.grid{grid-template-columns:repeat(2,minmax(0,1fr))}}

.clip-card{
  background:var(--card);border:1px solid var(--line);border-radius:14px;
  padding:12px;display:flex;flex-direction:column;gap:9px;min-width:0;
}
.clip-card.reviewed{border-color:rgba(34,197,94,.45)}
.clip-card.hidden{display:none}
.clip-top{display:flex;align-items:flex-start;justify-content:space-between;gap:8px;flex-wrap:wrap}
.set-lbl{font-size:14.5px;font-weight:800}
.set-sub{font-size:11.5px;color:var(--mut);margin-top:1px}
.badges{display:flex;flex-wrap:wrap;align-items:center;gap:5px}

.cmp-strip{
  display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center;
  background:var(--card2);border:1px solid var(--line);border-radius:10px;padding:7px 9px;font-size:12px;
}
.cmp-item strong{color:#fff}
.cmp-item.diff strong{color:var(--warn)}
.cmp-note{font-size:11px;color:var(--mut)}
.warn-line{font-size:12px;color:#fcd34d;background:rgba(245,158,11,.1);border:1px solid rgba(245,158,11,.32);border-radius:8px;padding:5px 8px}

.vid-wrap{background:#000;border-radius:10px;overflow:hidden;border:1px solid rgba(255,255,255,.08)}
video{display:block;width:100%;max-height:390px;background:#000}
.vid-missing{padding:24px 12px;text-align:center;color:var(--mut);font-size:12.5px}

.play-bar{display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap}
.btn-row{display:flex;align-items:center;gap:5px;flex-wrap:wrap}

.trim-box{
  background:var(--card2);border:1px solid var(--line);border-radius:11px;padding:9px;
  display:flex;flex-direction:column;gap:7px;
}
.trim-head{display:flex;align-items:center;justify-content:space-between;gap:6px;font-size:11.5px;color:var(--mut);flex-wrap:wrap}
.trim-bar{
  position:relative;height:28px;background:#070c14;border:1px solid var(--line);
  border-radius:8px;overflow:hidden;cursor:pointer;touch-action:none;
}
.trim-keep{position:absolute;top:0;bottom:0;background:rgba(56,189,248,.28);border-left:2px solid var(--acc);border-right:2px solid var(--acc);pointer-events:none}
.trim-orig{position:absolute;bottom:0;height:3px;background:rgba(255,255,255,.22);pointer-events:none}
.trim-needle{position:absolute;top:0;bottom:0;width:2px;background:#fff;box-shadow:0 0 6px rgba(255,255,255,.8);pointer-events:none}
.trim-row{display:flex;align-items:center;gap:5px;flex-wrap:wrap}
.trim-lbl{font-size:11px;font-weight:800;text-transform:uppercase;color:var(--acc);width:32px;flex:0 0 auto}
.num-in{
  width:72px;background:var(--bg);border:1px solid var(--line);border-radius:8px;
  padding:5px 7px;font-size:13px;font-weight:700;text-align:center;
  font-family:ui-monospace,SFMono-Regular,Consolas,monospace;
}

.rep-box{
  display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;
  background:var(--card2);border:1px solid var(--line);border-radius:11px;padding:8px 9px;
}
.rep-title{font-size:12px;font-weight:800}
.rep-hint{font-size:11px;color:var(--mut)}
.rep-ctrl{display:flex;align-items:center;gap:5px;flex-wrap:wrap}
.rep-in{
  width:64px;background:var(--bg);border:1px solid var(--line);border-radius:8px;
  padding:5px 6px;font-size:14px;font-weight:800;text-align:center;
}

.chips{display:flex;flex-wrap:wrap;gap:5px}
.chip{
  appearance:none;border:1px solid var(--line);background:var(--card2);color:var(--mut);
  border-radius:999px;padding:5px 10px;font-size:11.5px;font-weight:700;cursor:pointer;
  -webkit-tap-highlight-color:transparent;
}
.chip.on-ok{background:rgba(34,197,94,.2);border-color:rgba(34,197,94,.6);color:#86efac}
.chip.on-bad{background:rgba(245,158,11,.2);border-color:rgba(245,158,11,.6);color:#fcd34d}
.chip.on-bogus{background:rgba(239,68,68,.22);border-color:rgba(239,68,68,.65);color:#fca5a5}

.notes-in{
  width:100%;background:var(--bg);border:1px solid var(--line);border-radius:10px;
  padding:8px 10px;font-size:12.5px;resize:vertical;min-height:48px;color:var(--fg);
}
.card-foot{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.save-status{font-size:11.5px;color:var(--mut)}
.save-status.saved{color:#86efac;font-weight:700}

details.proof-det{border-top:1px solid rgba(30,41,59,.8);padding-top:6px;font-size:12px;color:var(--mut)}
details.proof-det summary{cursor:pointer;font-weight:700;user-select:none}
.proof-img{width:100%;height:auto;border-radius:8px;border:1px solid var(--line);display:block;margin-top:8px}
.empty{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:28px;text-align:center;color:var(--mut)}
@media (max-width:520px){
  .wrap{padding:10px 9px 56px}
  .btn.sm{padding:5px 7px;font-size:11.5px}
  .num-in{width:64px}
}
</style>
</head>
<body>
<main class="wrap">
  <header class="hero">
    <div class="hero-top">
      <div>
        <div class="eyebrow">Armory Fit · Daily Auto-Clip Ground Truth</div>
        <h1 id="heroTitle">Auto-Clip Review</h1>
        <div class="sub" id="metaLine">Loading overnight auto-clip audit…</div>
      </div>
      <div class="nav">
        <select id="reportSelect" aria-label="Select workout audit"></select>
        <button class="btn sm acc" type="button" id="copySummaryBtn">📋 Copy Review</button>
        <a class="btn sm" href="/voice-audit">🎙️ Voice Audit</a>
        <a class="btn sm" href="/">🏠 Hub</a>
      </div>
    </div>
    <div class="prog-wrap">
      <div class="prog-head">
        <span id="progText">Reviewed 0 / 0 sets</span>
        <span id="progHint">Your review overrides session log checkmarks as ground truth</span>
      </div>
      <div class="prog-bar"><div class="prog-fill" id="progFill"></div></div>
    </div>
  </header>

  <section class="kpis" id="kpiRow"></section>

  <div class="sticky-bar" id="stickyBar" style="display:none">
    <div class="bar-row">
      <div class="seg" role="group" aria-label="Global playback speed" id="globalSpeedSeg">
        <button class="spd" type="button" data-gspeed="0.5">0.5×</button>
        <button class="spd on" type="button" data-gspeed="1">1×</button>
        <button class="spd" type="button" data-gspeed="1.5">1.5×</button>
        <button class="spd" type="button" data-gspeed="2">2×</button>
      </div>
      <div class="seg" role="group" aria-label="Filter sets" id="filterSeg">
        <button class="spd on" type="button" data-filter="all">All</button>
        <button class="spd" type="button" data-filter="unreviewed">Unreviewed</button>
        <button class="spd" type="button" data-filter="flagged">Flagged</button>
      </div>
    </div>
    <nav class="nav-pills" id="exJumpPills" aria-label="Jump to exercise"></nav>
  </div>

  <div id="content"><div class="empty">Loading audit data…</div></div>
</main>

<script>
(() => {
  const reportSel = document.getElementById('reportSelect');
  const heroTitleEl = document.getElementById('heroTitle');
  const metaEl = document.getElementById('metaLine');
  const progTextEl = document.getElementById('progText');
  const progFillEl = document.getElementById('progFill');
  const kpiRowEl = document.getElementById('kpiRow');
  const stickyBarEl = document.getElementById('stickyBar');
  const exJumpEl = document.getElementById('exJumpPills');
  const contentEl = document.getElementById('content');
  const copySummaryBtn = document.getElementById('copySummaryBtn');

  const VERDICT_CHIPS = [
    { id: 'clean', label: '✅ Clean', kind: 'ok' },
    { id: 'start_early', label: '⏪ Start Early', kind: 'bad' },
    { id: 'start_cut_off', label: '✂️ Start Cut Off', kind: 'bad' },
    { id: 'end_late', label: '⏩ End Late', kind: 'bad' },
    { id: 'end_cut_off', label: '✂️ End Cut Off', kind: 'bad' },
    { id: 'rep_count_off', label: '🔢 Rep Count Off', kind: 'bad' },
    { id: 'not_a_lift', label: '🚫 Not a Lift / Wrong Set', kind: 'bogus' },
  ];

  const state = {
    slug: '',
    report: null,
    sets: [],
    reviewSets: {},
    cardState: {},
    globalRate: 1,
    filter: 'all',
  };

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, (m) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[m]));
  }
  function round1(x) {
    return Math.round(Number(x || 0) * 10) / 10;
  }
  function fmtTimeMs(ms) {
    if (!ms) return '';
    try {
      return new Date(Number(ms)).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    } catch {
      return '';
    }
  }
  function statusPill(st) {
    const u = String(st || '').toUpperCase();
    if (u === 'OK') return '<span class="pill ok">AUTO OK</span>';
    if (u === 'TRIM_LOOSE') return '<span class="pill warn">LOOSE TRIM</span>';
    if (u === 'CUT_SHORT') return '<span class="pill warn">CUT SHORT</span>';
    if (u === 'OVERLAP') return '<span class="pill bad">OVERLAP</span>';
    if (u === 'BOGUS_NON_LIFT') return '<span class="pill bad">NON-LIFT</span>';
    if (u === 'MISSING_CLIP') return '<span class="pill bad">MISSING</span>';
    return `<span class="pill bad">${esc(st)}</span>`;
  }
  function initialSlug() {
    const parts = location.pathname.replace(/\/+$/, '').split('/');
    if (parts.length >= 3 && parts[1] === 'clip-audit' && parts[2]) return decodeURIComponent(parts[2]);
    return '';
  }

  function applyRateToVideo(v) {
    if (!v) return;
    v.defaultPlaybackRate = state.globalRate;
    if (v.playbackRate !== state.globalRate) v.playbackRate = state.globalRate;
  }

  function setGlobalRate(nextRate) {
    state.globalRate = Number(nextRate) || 1;
    document.querySelectorAll('[data-gspeed], [data-cspeed]').forEach((b) => {
      const r = Number(b.dataset.gspeed || b.dataset.cspeed);
      b.classList.toggle('on', r === state.globalRate);
    });
    document.querySelectorAll('video').forEach(applyRateToVideo);
  }

  function defaultCardState(s, saved) {
    const dur = Number(s.clipDurSec || 0);
    const sugIn = s.suggestStartSec != null ? round1(s.suggestStartSec) : 0;
    const sugOut = s.suggestEndSec != null ? round1(s.suggestEndSec) : round1(dur);
    const defaultIn = saved && typeof saved.trimStartSec === 'number' ? round1(saved.trimStartSec) : sugIn;
    const defaultOut = saved && typeof saved.trimEndSec === 'number' ? round1(saved.trimEndSec) : (sugOut > 0 ? sugOut : round1(dur));
    let defReps = '';
    if (saved && saved.groundTruthReps != null && saved.groundTruthReps !== '') {
      defReps = saved.groundTruthReps;
    } else if (s.isUnilateral && s.repsPerLeg != null && Number(s.repsPerLeg) > 0) {
      defReps = Number(s.repsPerLeg);
    } else if (s.repsDetected != null && Number(s.repsDetected) > 0) {
      defReps = Number(s.repsDetected);
    } else if (s.loggedReps != null) {
      defReps = Number(s.loggedReps);
    }
    const savedVerdicts = Array.isArray(saved && saved.verdicts) ? [...saved.verdicts] : [];
    const savedNotes = saved && typeof saved.notes === 'string' ? saved.notes : '';
    return {
      origDur: dur,
      playerDur: dur,
      tapeOffsetSec: 0,
      expanded: false,
      trimStartSec: defaultIn,
      trimEndSec: defaultOut,
      loop: false,
      groundTruthReps: defReps,
      verdicts: savedVerdicts,
      notes: savedNotes,
      reviewedAt: (saved && saved.reviewedAt) || '',
      dirty: false,
    };
  }

  function cardElFor(setKey) {
    return document.querySelector(`.clip-card[data-set-key="${CSS.escape(setKey)}"]`);
  }

  function updateHeaderStats() {
    const sets = state.sets;
    const total = sets.length;
    let revCount = 0;
    let cleanHuman = 0;
    let issueHuman = 0;
    const exStats = {};

    for (const s of sets) {
      const exIdx = s.exOrder || 1;
      if (!exStats[exIdx]) exStats[exIdx] = { done: 0, total: 0 };
      exStats[exIdx].total += 1;
      const saved = state.reviewSets[s.setKey];
      if (saved && saved.reviewed) {
        revCount += 1;
        exStats[exIdx].done += 1;
        const vs = Array.isArray(saved.verdicts) ? saved.verdicts : [];
        if (vs.includes('clean') || vs.length === 0) cleanHuman += 1;
        else issueHuman += 1;
      }
    }

    progTextEl.textContent = `Reviewed ${revCount} / ${total} sets`;
    progFillEl.style.width = `${total ? Math.round((100 * revCount) / total) : 0}%`;

    const sc = (state.report && state.report.scorecard) || {};
    const looseCutOv = (sc.trimLoose || 0) + (sc.cutShort || 0) + (sc.overlap || 0);
    const badMiss = (sc.bogus || 0) + (sc.missing || 0);
    kpiRowEl.innerHTML = `
      <div class="kpi"><div class="lbl">Auto Clean</div><div class="val" style="color:var(--ok)">${Number(sc.cleanRatePct || 0).toFixed(1)}%</div><div class="hint">${sc.ok || 0}/${sc.totalSets || 0} sets OK</div></div>
      <div class="kpi"><div class="lbl">Loose / Cut / Overlap</div><div class="val" style="color:var(--warn)">${looseCutOv}</div><div class="hint">${Number(sc.reclaimableDeadSec || 0).toFixed(1)}s dead time</div></div>
      <div class="kpi"><div class="lbl">Non-Lift / Missing</div><div class="val" style="color:${badMiss ? 'var(--bad)' : 'var(--fg)'}">${badMiss}</div><div class="hint">Missed auto events: ${sc.missedAutoEvents || 0}</div></div>
      <div class="kpi"><div class="lbl">Human Ground Truth</div><div class="val" style="color:var(--acc)">${revCount}/${total}</div><div class="hint">${cleanHuman} clean · ${issueHuman} issues</div></div>
    `;

    exJumpEl.querySelectorAll('.pill-link').forEach((el) => {
      const idx = el.dataset.exOrder;
      const st = exStats[idx] || { done: 0, total: 0 };
      el.classList.toggle('done', st.total > 0 && st.done === st.total);
      const cntEl = el.querySelector('.pill-cnt');
      if (cntEl) cntEl.textContent = `${st.done}/${st.total}`;
    });

    document.querySelectorAll('.ex-group').forEach((g) => {
      const idx = g.dataset.exOrder;
      const st = exStats[idx] || { done: 0, total: 0 };
      const ec = g.querySelector('.ex-cnt');
      if (ec) ec.textContent = `${st.done}/${st.total} reviewed`;
    });

    // Update dropdown option label live
    const opt = reportSel.querySelector(`option[value="${CSS.escape(state.slug)}"]`);
    if (opt) {
      opt.textContent = `${state.report.date} (${sc.ok || 0}/${sc.totalSets || 0} OK · ${revCount}/${total} rev)`;
    }
  }

  function applyFilter() {
    document.querySelectorAll('.clip-card').forEach((card) => {
      const sk = card.dataset.setKey;
      const saved = state.reviewSets[sk];
      const autoSt = card.dataset.autoStatus || '';
      let show = true;
      if (state.filter === 'unreviewed') {
        show = !(saved && saved.reviewed);
      } else if (state.filter === 'flagged') {
        const humanIssue = saved && Array.isArray(saved.verdicts) && saved.verdicts.some((v) => v !== 'clean');
        show = autoSt !== 'OK' || Boolean(humanIssue);
      }
      card.classList.toggle('hidden', !show);
    });
  }

  function updateCardTrimVisuals(setKey) {
    const card = cardElFor(setKey);
    const cs = state.cardState[setKey];
    if (!card || !cs) return;
    const minCoord = -cs.tapeOffsetSec;
    const maxCoord = cs.playerDur - cs.tapeOffsetSec;
    const span = Math.max(0.5, cs.playerDur);

    const pIn = Math.max(0, Math.min(100, ((cs.trimStartSec + cs.tapeOffsetSec) / span) * 100));
    const pOut = Math.max(pIn, Math.min(100, ((cs.trimEndSec + cs.tapeOffsetSec) / span) * 100));

    const keepEl = card.querySelector('.trim-keep');
    if (keepEl) {
      keepEl.style.left = `${pIn}%`;
      keepEl.style.width = `${Math.max(1, pOut - pIn)}%`;
    }
    const origEl = card.querySelector('.trim-orig');
    if (origEl) {
      if (cs.expanded && cs.origDur > 0) {
        const oLeft = (cs.tapeOffsetSec / span) * 100;
        const oW = (cs.origDur / span) * 100;
        origEl.style.display = 'block';
        origEl.style.left = `${oLeft}%`;
        origEl.style.width = `${Math.min(100 - oLeft, oW)}%`;
      } else {
        origEl.style.display = 'none';
      }
    }

    const inInput = card.querySelector('[data-in-input]');
    const outInput = card.querySelector('[data-out-input]');
    if (inInput) {
      inInput.min = round1(minCoord);
      inInput.max = round1(maxCoord);
      if (document.activeElement !== inInput) inInput.value = round1(cs.trimStartSec);
    }
    if (outInput) {
      outInput.min = round1(minCoord);
      outInput.max = round1(maxCoord);
      if (document.activeElement !== outInput) outInput.value = round1(cs.trimEndSec);
    }

    const deltaEl = card.querySelector('[data-trim-delta]');
    if (deltaEl) {
      const kept = Math.max(0, round1(cs.trimEndSec - cs.trimStartSec));
      const dStart = round1(cs.trimStartSec);
      const dEnd = round1(cs.trimEndSec - cs.origDur);
      const sTag = dStart >= 0 ? `+${dStart}s` : `${dStart}s`;
      const eTag = dEnd >= 0 ? `+${dEnd}s` : `${dEnd}s`;
      deltaEl.textContent = `Start ${sTag} · End ${eTag} · ${kept}s kept${cs.expanded ? ' (Tape ±15s)' : ''}`;
    }
  }

  function updatePlayhead(setKey) {
    const card = cardElFor(setKey);
    const cs = state.cardState[setKey];
    if (!card || !cs) return;
    const vid = card.querySelector('video');
    const needle = card.querySelector('.trim-needle');
    if (!vid || !needle) return;
    const dur = Math.max(0.5, vid.duration || cs.playerDur || 1);
    const pct = Math.max(0, Math.min(100, (vid.currentTime / dur) * 100));
    needle.style.left = `${pct}%`;
    if (cs.loop && !vid.paused) {
      const loopStart = Math.max(0, cs.trimStartSec + cs.tapeOffsetSec);
      const loopEnd = Math.min(dur, cs.trimEndSec + cs.tapeOffsetSec);
      if (loopEnd > loopStart + 0.3 && (vid.currentTime >= loopEnd || vid.currentTime < loopStart - 0.15)) {
        vid.currentTime = loopStart;
      }
    }
  }

  function syncVerdictChipsUI(card, cs) {
    card.querySelectorAll('.chip[data-verdict]').forEach((btn) => {
      const vId = btn.dataset.verdict;
      const meta = VERDICT_CHIPS.find((x) => x.id === vId);
      const on = cs.verdicts.includes(vId);
      btn.classList.remove('on-ok', 'on-bad', 'on-bogus');
      if (on && meta) {
        btn.classList.add(meta.kind === 'ok' ? 'on-ok' : (meta.kind === 'bogus' ? 'on-bogus' : 'on-bad'));
      }
    });
  }

  async function saveSetReview(setKey, opts = {}) {
    const card = cardElFor(setKey);
    const cs = state.cardState[setKey];
    const s = state.sets.find((x) => x.setKey === setKey);
    if (!card || !cs || !s) return;

    const statusEl = card.querySelector('.save-status');
    const inVal = card.querySelector('[data-in-input]');
    const outVal = card.querySelector('[data-out-input]');
    const repVal = card.querySelector('[data-rep-input]');
    const noteVal = card.querySelector('[data-notes-input]');
    if (inVal) cs.trimStartSec = round1(parseFloat(inVal.value) || 0);
    if (outVal) cs.trimEndSec = round1(parseFloat(outVal.value) || 0);
    if (repVal) cs.groundTruthReps = repVal.value === '' ? null : Number(repVal.value);
    if (noteVal) cs.notes = noteVal.value;

    let verdicts = [...cs.verdicts];
    const hasExplicitIssue = verdicts.some((v) => v && v !== 'clean');
    if (!hasExplicitIssue) {
      const derived = [];
      const sugIn = s.suggestStartSec != null ? Number(s.suggestStartSec) : 0;
      const sugOut = s.suggestEndSec != null ? Number(s.suggestEndSec) : cs.origDur;
      if (cs.trimStartSec < -0.5 || cs.trimStartSec < sugIn - 1.0) derived.push('start_cut_off');
      else if (cs.trimStartSec > sugIn + 1.0) derived.push('start_early');
      if (cs.trimEndSec > cs.origDur + 0.5 || cs.trimEndSec > sugOut + 1.5) derived.push('end_cut_off');
      else if (cs.trimEndSec < sugOut - 1.5) derived.push('end_late');
      const autoDispReps = s.repsPerLeg != null ? Number(s.repsPerLeg) : (s.repsDetected != null ? Number(s.repsDetected) : null);
      if (cs.groundTruthReps != null && autoDispReps != null && Math.abs(cs.groundTruthReps - autoDispReps) >= 0.4) {
        derived.push('rep_count_off');
      }
      verdicts = derived.length ? derived : ['clean'];
    }
    cs.verdicts = verdicts;
    syncVerdictChipsUI(card, cs);

    const entry = {
      reviewed: true,
      reviewedAt: new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }),
      exId: s.exId,
      exName: s.exName,
      setLabel: s.setLabel,
      fileName: s.fileName,
      autoStatus: s.status,
      autoReps: s.repsDetected != null ? s.repsDetected : null,
      loggedReps: s.loggedReps != null ? s.loggedReps : null,
      trimStartSec: cs.trimStartSec,
      trimEndSec: cs.trimEndSec,
      origDurSec: cs.origDur,
      expandedTape: cs.expanded,
      tapeOffsetSec: cs.tapeOffsetSec,
      groundTruthReps: cs.groundTruthReps,
      verdicts,
      notes: cs.notes,
    };

    if (statusEl) {
      statusEl.className = 'save-status';
      statusEl.textContent = 'Saving…';
    }
    try {
      const resp = await fetch(`/api/clips/audits/${encodeURIComponent(state.slug)}/review`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ setKey, entry }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) throw new Error((data && data.error) || `HTTP ${resp.status}`);
      state.reviewSets[setKey] = entry;
      cs.reviewedAt = entry.reviewedAt;
      cs.dirty = false;
      card.classList.add('reviewed');
      const revBadge = card.querySelector('[data-rev-badge]');
      if (revBadge) revBadge.style.display = 'inline-flex';
      if (statusEl) {
        statusEl.className = 'save-status saved';
        statusEl.textContent = `Saved ✓ ${entry.reviewedAt}`;
      }
      updateHeaderStats();
      if (opts.scrollNext) scrollToNextUnreviewed(setKey);
    } catch (err) {
      if (statusEl) {
        statusEl.className = 'save-status';
        statusEl.style.color = 'var(--bad)';
        statusEl.textContent = `Save failed: ${err && err.message ? err.message : err}`;
      }
    }
  }

  function scrollToNextUnreviewed(fromSetKey) {
    const cards = [...document.querySelectorAll('.clip-card:not(.hidden)')];
    const curIdx = cards.findIndex((c) => c.dataset.setKey === fromSetKey);
    const ordered = curIdx >= 0 ? cards.slice(curIdx + 1).concat(cards.slice(0, curIdx)) : cards;
    const next = ordered.find((c) => {
      const sv = state.reviewSets[c.dataset.setKey];
      return !(sv && sv.reviewed);
    }) || ordered[0];
    if (next) next.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }

  async function expandTapeContext(setKey, btn) {
    const s = state.sets.find((x) => x.setKey === setKey);
    const card = cardElFor(setKey);
    const cs = state.cardState[setKey];
    if (!s || !card || !cs) return;
    if (!s.hasTape || !s.clipStartMs || !s.clipEndMs) return;

    const vid = card.querySelector('video');
    if (!vid) return;
    const prevText = btn.textContent;
    btn.disabled = true;
    btn.textContent = '⏳ Loading ±15s…';
    try {
      const resp = await fetch('/api/clips/audits/context', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          sessionId: s.sessionId,
          camera: s.camera || 'Rack Cam',
          clipStartMs: s.clipStartMs,
          clipEndMs: s.clipEndMs,
          padSec: 15,
        }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok || !data.url) throw new Error((data && data.error) || 'Tape context unavailable');
      const relCur = vid.currentTime - cs.tapeOffsetSec;
      const offset = Number(data.offsetSec != null ? data.offsetSec : 15);
      cs.expanded = true;
      cs.tapeOffsetSec = offset;
      cs.playerDur = Number(data.durationSec || (cs.origDur + offset * 2));
      vid.src = data.url;
      vid.addEventListener('loadedmetadata', function onMeta() {
        vid.removeEventListener('loadedmetadata', onMeta);
        cs.playerDur = Number(vid.duration || cs.playerDur);
        applyRateToVideo(vid);
        vid.currentTime = Math.max(0, Math.min(cs.playerDur, relCur + cs.tapeOffsetSec));
        updateCardTrimVisuals(setKey);
        updatePlayhead(setKey);
      });
      vid.load();
      btn.textContent = '✓ ±15s Loaded';
    } catch (err) {
      btn.textContent = prevText;
      btn.disabled = false;
      const stEl = card.querySelector('.save-status');
      if (stEl) stEl.textContent = `Tape load error: ${err && err.message ? err.message : err}`;
    }
  }

  function renderReport(data) {
    const r = data.report || {};
    state.report = r;
    state.sets = Array.isArray(r.sets) ? r.sets : [];
    state.reviewSets = (data.review && data.review.sets) || {};
    state.cardState = {};

    const sessions = Array.isArray(r.sessions) ? r.sessions.map((x) => x.name).filter(Boolean).join(', ') : 'Strength';
    heroTitleEl.textContent = `${sessions} — Auto-Clip Review`;
    metaEl.textContent = `${r.date || data.slug} · Generated ${r.generatedAt || '—'} (${r.elapsedSec || 0}s) · ${state.sets.length} sets`;

    if (!state.sets.length) {
      stickyBarEl.style.display = 'none';
      contentEl.innerHTML = '<div class="empty">No completed sets found for this date.</div>';
      updateHeaderStats();
      return;
    }

    stickyBarEl.style.display = 'flex';
    // Group by exercise order
    const groups = [];
    const byKey = {};
    for (const s of state.sets) {
      const gk = `${s.exOrder || 1}:${s.exId || s.exName}`;
      if (!byKey[gk]) {
        byKey[gk] = { exOrder: s.exOrder || 1, exName: s.exName, exId: s.exId, sets: [] };
        groups.push(byKey[gk]);
      }
      byKey[gk].sets.push(s);
    }

    exJumpEl.innerHTML = groups.map((g, gi) => {
      const num = String(gi + 1).padStart(2, '0');
      return `<a class="pill-link" href="#ex-${gi}" data-ex-order="${esc(g.exOrder)}">${num} · ${esc(g.exName)} <span class="pill-cnt">0/${g.sets.length}</span></a>`;
    }).join('');

    let html = '';
    groups.forEach((g, gi) => {
      const num = String(gi + 1).padStart(2, '0');
      html += `<section class="ex-group" id="ex-${gi}" data-ex-order="${esc(g.exOrder)}">`;
      html += `<div class="ex-h"><span class="num">${num}</span><h2>${esc(g.exName)}</h2><span class="ex-cnt">0/${g.sets.length} reviewed</span></div>`;
      html += '<div class="grid">';

      for (const s of g.sets) {
        const saved = state.reviewSets[s.setKey] || null;
        const cs = defaultCardState(s, saved);
        state.cardState[s.setKey] = cs;
        const isReviewed = Boolean(saved && saved.reviewed);
        const posterAttr = s.posterImage ? `poster="/api/clips/audits/proof/${encodeURIComponent(s.posterImage)}"` : '';
        const timeTxt = fmtTimeMs(s.setAtMs);
        const wtTxt = s.loggedWeightLb != null ? `${s.loggedWeightLb} lb` : '';
        const sessRepTxt = s.loggedReps != null
          ? `${wtTxt ? wtTxt + ' × ' : ''}${s.loggedReps}${s.isUnilateral ? '/leg' : ''}`
          : (wtTxt || 'not logged');
        let autoRepTxt = '—';
        if (s.isUnilateral && s.unilateralMode === 'both_legs' && s.repsPerLeg != null && Number(s.repsDetected) > 0) {
          if (Array.isArray(s.legReps) && s.legReps.length === 2) {
            autoRepTxt = `${s.legReps[0]}/${s.legReps[1]} (${Number(s.repsDetected)} total)`;
          } else {
            autoRepTxt = `${Number(s.repsPerLeg)}/leg (${Number(s.repsDetected)} total)`;
          }
        } else if (s.isUnilateral && s.unilateralMode === 'single_leg' && Number(s.repsDetected) > 0) {
          autoRepTxt = `${Number(s.repsDetected)} reps (1 leg)`;
        } else if (s.repsDetected != null && Number(s.repsDetected) > 0) {
          autoRepTxt = `${Number(s.repsDetected)} reps`;
        }
        const cmpAuto = (s.isUnilateral && s.repsPerLeg != null)
          ? Number(s.repsPerLeg)
          : (s.repsDetected != null ? Number(s.repsDetected) : null);
        const repMismatch = s.loggedReps != null && cmpAuto != null && cmpAuto > 0 && Math.abs(cmpAuto - Number(s.loggedReps)) >= 1.5;
        const switchNote = (s.footSwitchSec != null) ? ` · switch @ ${round1(s.footSwitchSec)}s` : '';
        const sugTxt = s.suggestStartSec != null ? `${round1(s.suggestStartSec)}s → ${round1(s.suggestEndSec)}s${switchNote}` : '—';
        const tapeReady = Boolean(s.hasTape && s.clipStartMs && s.clipEndMs);
        const warnLines = Array.isArray(s.warnings) ? s.warnings : [];

        html += `<article class="clip-card ${isReviewed ? 'reviewed' : ''}" data-set-key="${esc(s.setKey)}" data-auto-status="${esc(s.status)}">`;
        html += `<div class="clip-top">
          <div>
            <div class="set-lbl">${esc(s.setLabel)}${timeTxt ? ` · <span style="color:var(--mut);font-weight:600;font-size:12px">${esc(timeTxt)}</span>` : ''}</div>
            <div class="set-sub">${esc(s.fileName || 'No saved MP4')} · ${Number(s.clipDurSec || 0).toFixed(1)}s</div>
          </div>
          <div class="badges">
            ${statusPill(s.status)}
            ${s.camera ? `<span class="pill acc">${esc(s.camera)}</span>` : ''}
            ${s.detector ? `<span class="pill">${esc(s.detector)}</span>` : ''}
            <span class="pill ok" data-rev-badge style="display:${isReviewed ? 'inline-flex' : 'none'}">✓ Reviewed</span>
          </div>
        </div>`;

        html += `<div class="cmp-strip">
          <span class="cmp-item">Session Logged: <strong>${esc(sessRepTxt)}</strong> <span class="cmp-note">(session check)</span></span>
          <span class="cmp-item ${repMismatch ? 'diff' : ''}">Auto Counted: <strong>${esc(autoRepTxt)}</strong></span>
          <span class="cmp-item">Auto Suggest: <strong>${esc(sugTxt)}</strong></span>
        </div>`;

        if (warnLines.length || (s.status && s.status !== 'OK' && s.reason)) {
          const msg = warnLines.length ? warnLines.join(' · ') : s.reason;
          html += `<div class="warn-line">${esc(msg)}</div>`;
        }

        html += `<div class="vid-wrap">`;
        if (s.lanUrl) {
          html += `<video controls playsinline preload="metadata" muted ${posterAttr} src="${esc(s.lanUrl)}"></video>`;
        } else {
          html += `<div class="vid-missing">No MP4 clip available for this set. Run with <code>--generate-missing</code> to cut from DVR tape.</div>`;
        }
        html += `</div>`;

        if (s.lanUrl) {
          html += `<div class="play-bar">
            <div class="seg" role="group" aria-label="Clip playback speed">
              <button class="spd" type="button" data-cspeed="0.5">0.5×</button>
              <button class="spd on" type="button" data-cspeed="1">1×</button>
              <button class="spd" type="button" data-cspeed="1.5">1.5×</button>
              <button class="spd" type="button" data-cspeed="2">2×</button>
            </div>
            <div class="btn-row">
              <button class="btn sm" type="button" data-mute-btn>🔇 Muted</button>
              <button class="btn sm" type="button" data-step="-1">−1s</button>
              <button class="btn sm" type="button" data-step="1">+1s</button>
              <button class="btn sm" type="button" data-loop-btn>🔁 Loop IN→OUT</button>
              <button class="btn sm acc" type="button" data-expand-btn ${tapeReady ? '' : 'disabled'}>⏪ ±15s Tape</button>
            </div>
          </div>`;

          html += `<div class="trim-box">
            <div class="trim-head">
              <strong>Ground-Truth Trim Window</strong>
              <span data-trim-delta></span>
            </div>
            <div class="trim-bar" data-trim-bar title="Tap or drag to seek">
              <div class="trim-orig" style="display:none"></div>
              <div class="trim-keep"></div>
              <div class="trim-needle"></div>
            </div>
            <div class="trim-row">
              <span class="trim-lbl">IN</span>
              <button class="btn sm" type="button" data-set-in>⏮ Set IN</button>
              <button class="btn sm" type="button" data-nudge-in="-0.5">−0.5s</button>
              <input class="num-in" type="number" step="0.1" data-in-input aria-label="Trim start seconds">
              <button class="btn sm" type="button" data-nudge-in="0.5">+0.5s</button>
              <button class="btn sm" type="button" data-play-in>▶ IN</button>
            </div>
            <div class="trim-row">
              <span class="trim-lbl">OUT</span>
              <button class="btn sm" type="button" data-set-out>⏭ Set OUT</button>
              <button class="btn sm" type="button" data-nudge-out="-0.5">−0.5s</button>
              <input class="num-in" type="number" step="0.1" data-out-input aria-label="Trim end seconds">
              <button class="btn sm" type="button" data-nudge-out="0.5">+0.5s</button>
              <button class="btn sm" type="button" data-play-out>▶ OUT</button>
            </div>
            <div class="btn-row">
              ${s.suggestStartSec != null ? `<button class="btn sm warn" type="button" data-use-auto-trim>✨ Use Auto Trim</button>` : ''}
              <button class="btn sm" type="button" data-full-clip>↺ Full Clip</button>
            </div>
          </div>`;
        }

        html += `<div class="rep-box">
          <div>
            <div class="rep-title">Ground-Truth Reps</div>
            <div class="rep-hint">Review = ground truth (overrides session log)</div>
          </div>
          <div class="rep-ctrl">
            ${(s.isUnilateral && s.repsPerLeg != null && Number(s.repsPerLeg) > 0)
              ? `<button class="btn sm" type="button" data-fill-reps="${esc(Number(s.repsPerLeg))}">✓ Auto: ${esc(Number(s.repsPerLeg))}/leg</button>`
              : (s.repsDetected != null && Number(s.repsDetected) > 0 ? `<button class="btn sm" type="button" data-fill-reps="${esc(Number(s.repsDetected))}">✓ Auto: ${esc(Number(s.repsDetected))}</button>` : '')}
            ${s.loggedReps != null ? `<button class="btn sm" type="button" data-fill-reps="${esc(Number(s.loggedReps))}">Session: ${esc(Number(s.loggedReps))}</button>` : ''}
            <button class="btn sm" type="button" data-rep-step="-1">−</button>
            <input class="rep-in" type="number" step="0.5" min="0" data-rep-input aria-label="Ground truth reps" value="${esc(cs.groundTruthReps)}">
            <button class="btn sm" type="button" data-rep-step="1">+</button>
          </div>
        </div>`;

        html += `<div class="chips">`;
        for (const ch of VERDICT_CHIPS) {
          html += `<button class="chip" type="button" data-verdict="${esc(ch.id)}">${esc(ch.label)}</button>`;
        }
        html += `</div>`;

        html += `<textarea class="notes-in" rows="2" data-notes-input placeholder="Notes (e.g. not me, walking around, wrong exercise, cut off last rep)...">${esc(cs.notes)}</textarea>`;

        html += `<div class="card-foot">
          <div class="btn-row">
            <button class="btn ok" type="button" data-save-btn>💾 Save Review</button>
            <button class="btn sm" type="button" data-next-btn>Next Unreviewed ↓</button>
          </div>
          <span class="save-status ${isReviewed ? 'saved' : ''}">${isReviewed ? `Saved ✓ ${esc(cs.reviewedAt)}` : 'Not reviewed yet'}</span>
        </div>`;

        if (s.proofImage) {
          html += `<details class="proof-det"><summary>🖼 5-Frame Audit Strip</summary><img class="proof-img" loading="lazy" src="/api/clips/audits/proof/${encodeURIComponent(s.proofImage)}" alt="5-frame audit proof strip"></details>`;
        }

        html += `</article>`;
      }
      html += '</div></section>';
    });

    contentEl.innerHTML = html;

    // Bind video events and initial trim/chip states
    document.querySelectorAll('.clip-card').forEach((card) => {
      const sk = card.dataset.setKey;
      const cs = state.cardState[sk];
      syncVerdictChipsUI(card, cs);
      updateCardTrimVisuals(sk);

      const vid = card.querySelector('video');
      if (vid) {
        vid.addEventListener('loadedmetadata', () => {
          if (!cs.expanded && vid.duration && Number.isFinite(vid.duration)) {
            cs.origDur = round1(vid.duration);
            cs.playerDur = round1(vid.duration);
            if (!cs.trimEndSec || cs.trimEndSec > cs.origDur) cs.trimEndSec = cs.origDur;
            updateCardTrimVisuals(sk);
          }
          applyRateToVideo(vid);
        });
        vid.addEventListener('play', () => {
          applyRateToVideo(vid);
          document.querySelectorAll('video').forEach((other) => {
            if (other !== vid && !other.paused) other.pause();
          });
        });
        vid.addEventListener('playing', () => applyRateToVideo(vid));
        vid.addEventListener('timeupdate', () => updatePlayhead(sk));
      }
    });

    setGlobalRate(state.globalRate);
    updateHeaderStats();
    applyFilter();
  }

  // Event delegation across all cards
  document.addEventListener('click', (e) => {
    const gSpd = e.target.closest('[data-gspeed]');
    if (gSpd) return setGlobalRate(gSpd.dataset.gspeed);

    const cSpd = e.target.closest('[data-cspeed]');
    if (cSpd) return setGlobalRate(cSpd.dataset.cspeed);

    const flt = e.target.closest('[data-filter]');
    if (flt) {
      state.filter = flt.dataset.filter || 'all';
      document.querySelectorAll('[data-filter]').forEach((b) => b.classList.toggle('on', b.dataset.filter === state.filter));
      return applyFilter();
    }

    const card = e.target.closest('.clip-card');
    if (!card) return;
    const sk = card.dataset.setKey;
    const cs = state.cardState[sk];
    const s = state.sets.find((x) => x.setKey === sk);
    const vid = card.querySelector('video');
    if (!cs || !s) return;

    if (e.target.closest('[data-mute-btn]') && vid) {
      const btn = e.target.closest('[data-mute-btn]');
      vid.muted = !vid.muted;
      btn.textContent = vid.muted ? '🔇 Muted' : '🔊 Audio';
      return;
    }

    const stepBtn = e.target.closest('[data-step]');
    if (stepBtn && vid) {
      const d = Number(stepBtn.dataset.step) || 0;
      const dur = vid.duration || cs.playerDur || 0;
      vid.currentTime = Math.max(0, Math.min(dur, vid.currentTime + d));
      updatePlayhead(sk);
      return;
    }

    if (e.target.closest('[data-loop-btn]') && vid) {
      const btn = e.target.closest('[data-loop-btn]');
      cs.loop = !cs.loop;
      btn.classList.toggle('acc', cs.loop);
      if (cs.loop) {
        vid.currentTime = Math.max(0, cs.trimStartSec + cs.tapeOffsetSec);
        vid.play().catch(() => {});
      }
      return;
    }

    const expBtn = e.target.closest('[data-expand-btn]');
    if (expBtn) return expandTapeContext(sk, expBtn);

    if (e.target.closest('[data-set-in]') && vid) {
      cs.trimStartSec = round1(vid.currentTime - cs.tapeOffsetSec);
      if (cs.trimEndSec < cs.trimStartSec) cs.trimEndSec = cs.trimStartSec;
      return updateCardTrimVisuals(sk);
    }

    if (e.target.closest('[data-set-out]') && vid) {
      cs.trimEndSec = round1(vid.currentTime - cs.tapeOffsetSec);
      if (cs.trimStartSec > cs.trimEndSec) cs.trimStartSec = cs.trimEndSec;
      return updateCardTrimVisuals(sk);
    }

    const nIn = e.target.closest('[data-nudge-in]');
    if (nIn) {
      cs.trimStartSec = round1(cs.trimStartSec + Number(nIn.dataset.nudgeIn));
      if (vid) {
        vid.currentTime = Math.max(0, cs.trimStartSec + cs.tapeOffsetSec);
        updatePlayhead(sk);
      }
      return updateCardTrimVisuals(sk);
    }

    const nOut = e.target.closest('[data-nudge-out]');
    if (nOut) {
      cs.trimEndSec = round1(cs.trimEndSec + Number(nOut.dataset.nudgeOut));
      if (vid) {
        vid.currentTime = Math.max(0, cs.trimEndSec + cs.tapeOffsetSec);
        updatePlayhead(sk);
      }
      return updateCardTrimVisuals(sk);
    }

    if (e.target.closest('[data-play-in]') && vid) {
      vid.currentTime = Math.max(0, cs.trimStartSec + cs.tapeOffsetSec);
      vid.play().catch(() => {});
      return;
    }

    if (e.target.closest('[data-play-out]') && vid) {
      const target = Math.max(0, (cs.trimEndSec + cs.tapeOffsetSec) - 2.0);
      vid.currentTime = target;
      vid.play().catch(() => {});
      return;
    }

    if (e.target.closest('[data-use-auto-trim]') && s.suggestStartSec != null) {
      cs.trimStartSec = round1(s.suggestStartSec);
      cs.trimEndSec = round1(s.suggestEndSec);
      if (vid) {
        vid.currentTime = Math.max(0, cs.trimStartSec + cs.tapeOffsetSec);
        updatePlayhead(sk);
      }
      return updateCardTrimVisuals(sk);
    }

    if (e.target.closest('[data-full-clip]')) {
      cs.trimStartSec = 0;
      cs.trimEndSec = round1(cs.origDur);
      return updateCardTrimVisuals(sk);
    }

    const fillBtn = e.target.closest('[data-fill-reps]');
    if (fillBtn) {
      cs.groundTruthReps = Number(fillBtn.dataset.fillReps);
      const rIn = card.querySelector('[data-rep-input]');
      if (rIn) rIn.value = cs.groundTruthReps;
      return;
    }

    const repStepBtn = e.target.closest('[data-rep-step]');
    if (repStepBtn) {
      const rIn = card.querySelector('[data-rep-input]');
      const cur = parseFloat(rIn && rIn.value !== '' ? rIn.value : '0') || 0;
      const next = Math.max(0, cur + Number(repStepBtn.dataset.repStep));
      cs.groundTruthReps = next;
      if (rIn) rIn.value = next;
      return;
    }

    const chipBtn = e.target.closest('.chip[data-verdict]');
    if (chipBtn) {
      const vId = chipBtn.dataset.verdict;
      if (vId === 'clean') {
        cs.verdicts = cs.verdicts.includes('clean') ? [] : ['clean'];
      } else {
        cs.verdicts = cs.verdicts.filter((x) => x !== 'clean');
        if (cs.verdicts.includes(vId)) {
          cs.verdicts = cs.verdicts.filter((x) => x !== vId);
        } else {
          cs.verdicts.push(vId);
        }
      }
      return syncVerdictChipsUI(card, cs);
    }

    if (e.target.closest('[data-save-btn]')) {
      return saveSetReview(sk);
    }

    if (e.target.closest('[data-next-btn]')) {
      return scrollToNextUnreviewed(sk);
    }
  });

  // Seek by clicking/dragging the trim bar
  function seekFromBarEvent(bar, clientX) {
    const card = bar.closest('.clip-card');
    if (!card) return;
    const sk = card.dataset.setKey;
    const cs = state.cardState[sk];
    const vid = card.querySelector('video');
    if (!cs || !vid) return;
    const rect = bar.getBoundingClientRect();
    const frac = Math.max(0, Math.min(1, (clientX - rect.left) / Math.max(1, rect.width)));
    const dur = vid.duration || cs.playerDur || cs.origDur || 1;
    vid.currentTime = frac * dur;
    updatePlayhead(sk);
  }
  let draggingBar = null;
  document.addEventListener('pointerdown', (e) => {
    const bar = e.target.closest('[data-trim-bar]');
    if (!bar) return;
    draggingBar = bar;
    try { bar.setPointerCapture(e.pointerId); } catch {}
    seekFromBarEvent(bar, e.clientX);
  });
  document.addEventListener('pointermove', (e) => {
    if (draggingBar) seekFromBarEvent(draggingBar, e.clientX);
  });
  document.addEventListener('pointerup', () => { draggingBar = null; });
  document.addEventListener('pointercancel', () => { draggingBar = null; });

  document.addEventListener('input', (e) => {
    const card = e.target.closest('.clip-card');
    if (!card) return;
    const sk = card.dataset.setKey;
    const cs = state.cardState[sk];
    if (!cs) return;
    if (e.target.matches('[data-in-input]')) {
      const v = parseFloat(e.target.value);
      if (Number.isFinite(v)) {
        cs.trimStartSec = round1(v);
        updateCardTrimVisuals(sk);
      }
    } else if (e.target.matches('[data-out-input]')) {
      const v = parseFloat(e.target.value);
      if (Number.isFinite(v)) {
        cs.trimEndSec = round1(v);
        updateCardTrimVisuals(sk);
      }
    }
  });

  copySummaryBtn.addEventListener('click', async () => {
    if (!state.report) return;
    const lines = [`# Ground-Truth Auto-Clip Review (${state.report.date})`];
    for (const s of state.sets) {
      const sv = state.reviewSets[s.setKey];
      const vTxt = sv ? (sv.verdicts || []).join(',') : 'UNREVIEWED';
      const rTxt = sv && sv.groundTruthReps != null ? `${sv.groundTruthReps}r` : '—';
      const tTxt = sv ? `${sv.trimStartSec}..${sv.trimEndSec}s` : '—';
      const note = sv && sv.notes ? ` | "${sv.notes}"` : '';
      lines.push(`- ${s.exName} ${s.setLabel} [${s.status}] -> [${vTxt}] trim=${tTxt} gtReps=${rTxt} (auto=${s.repsDetected ?? '—'}, logged=${s.loggedReps ?? '—'})${note}`);
    }
    const text = lines.join('\n');
    try {
      await navigator.clipboard.writeText(text);
      const old = copySummaryBtn.textContent;
      copySummaryBtn.textContent = '✓ Copied!';
      setTimeout(() => { copySummaryBtn.textContent = old; }, 1600);
    } catch {
      prompt('Copy Ground-Truth Review Summary:', text);
    }
  });

  async function loadSlug(slug) {
    state.slug = slug;
    if (!slug) {
      contentEl.innerHTML = '<div class="empty">No clip audits generated yet.</div>';
      metaEl.textContent = 'No reports available';
      return;
    }
    const r = await fetch(`/api/clips/audits/${encodeURIComponent(slug)}`).then((x) => x.json());
    if (!r.ok) {
      contentEl.innerHTML = `<div class="empty">${esc(r.error || 'Audit not found.')}</div>`;
      return;
    }
    renderReport(r);
    if (location.pathname !== `/clip-audit/${slug}`) history.replaceState(null, '', `/clip-audit/${slug}`);
  }

  reportSel.onchange = () => loadSlug(reportSel.value);

  (async () => {
    try {
      const listResp = await fetch('/api/clips/audits').then((x) => x.json());
      const audits = Array.isArray(listResp.audits) ? listResp.audits : [];
      if (!audits.length) {
        reportSel.innerHTML = '<option value="">No audits</option>';
        return loadSlug('');
      }
      reportSel.innerHTML = audits.map((a) => {
        const revPart = a.reviewedCount != null ? ` · ${a.reviewedCount}/${a.totalSets} rev` : '';
        return `<option value="${esc(a.slug)}">${esc(a.date)} (${a.ok}/${a.totalSets} OK${revPart})</option>`;
      }).join('');
      const wanted = initialSlug();
      const pick = (wanted && audits.some((a) => a.slug === wanted)) ? wanted : audits[0].slug;
      reportSel.value = pick;
      await loadSlug(pick);
    } catch (err) {
      contentEl.innerHTML = `<div class="empty">Failed to load clip audits: ${esc(err && err.message || err)}</div>`;
    }
  })();
})();
</script>
</body>
</html>
"""
