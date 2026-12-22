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
  line-height:1.35;-webkit-font-smoothing:antialiased;overflow-x:hidden;
}
body.blind-mode .auto-only{display:none!important}
.wrap{max-width:1380px;margin:0 auto;padding:8px 14px 48px}

.hero{
  background:linear-gradient(135deg,#0f172a,#090e17);
  border:1px solid var(--line);border-radius:14px;padding:10px 14px;margin-bottom:8px;
}
.hero-top{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.eyebrow{font-size:10.5px;font-weight:800;letter-spacing:.1em;text-transform:uppercase;color:var(--acc)}
h1{margin:2px 0;font-size:clamp(18px,2.2vw,22px);line-height:1.15}
.sub{color:var(--mut);font-size:12px}
.nav{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
select,button,input,textarea{font:inherit;color:inherit}
select{
  background:var(--card2);color:var(--fg);border:1px solid var(--line);
  border-radius:9px;padding:6px 9px;font-size:12.5px;font-weight:600;max-width:100%;
}
.btn{
  appearance:none;display:inline-flex;align-items:center;justify-content:center;gap:4px;
  background:var(--card2);color:var(--fg);border:1px solid var(--line);
  border-radius:9px;padding:6px 10px;font-size:12px;font-weight:700;cursor:pointer;
  text-decoration:none;white-space:nowrap;-webkit-tap-highlight-color:transparent;
}
.btn:hover{border-color:var(--acc);color:var(--acc)}
.btn:disabled{opacity:.42;cursor:not-allowed}
.btn.sm{padding:4px 8px;font-size:11.5px;border-radius:7px}
.btn.acc{background:rgba(56,189,248,.16);border-color:rgba(56,189,248,.5);color:#7dd3fc}
.btn.ok{background:rgba(34,197,94,.16);border-color:rgba(34,197,94,.5);color:#86efac}
.btn.warn{background:rgba(245,158,11,.16);border-color:rgba(245,158,11,.5);color:#fcd34d}
.btn.bad{background:rgba(239,68,68,.16);border-color:rgba(239,68,68,.55);color:#fca5a5}
.prog-wrap{margin-top:6px}
.prog-head{display:flex;align-items:center;justify-content:space-between;font-size:11.5px;color:var(--mut);margin-bottom:4px;font-weight:700;gap:8px;flex-wrap:wrap}
.prog-bar{height:6px;background:#0a1019;border:1px solid var(--line);border-radius:999px;overflow:hidden}
.prog-fill{height:100%;background:linear-gradient(90deg,var(--acc),var(--ok));width:0%;transition:width .25s ease}

.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:8px;margin-bottom:8px}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:11px;padding:8px 10px}
.kpi .lbl{font-size:10px;text-transform:uppercase;letter-spacing:.05em;color:var(--mut);font-weight:700}
.kpi .val{font-size:19px;font-weight:800;margin-top:1px}
.kpi .hint{font-size:11px;color:var(--mut);margin-top:1px}

.sticky-bar{
  position:sticky;top:4px;z-index:20;
  background:rgba(14,21,32,.95);backdrop-filter:blur(10px);
  border:1px solid var(--line);border-radius:12px;padding:6px 10px;margin-bottom:10px;
  display:flex;flex-direction:row;align-items:center;gap:8px;flex-wrap:nowrap;max-width:100%;
}
.bar-controls{display:flex;align-items:center;gap:6px;flex:0 0 auto;flex-wrap:nowrap;max-width:100%;min-width:0}
.seg{
  display:inline-flex;align-items:center;gap:2px;
  background:var(--bg);border:1px solid var(--line);border-radius:999px;padding:2px;flex:0 0 auto;
}
.spd{
  appearance:none;border:0;background:transparent;border-radius:999px;
  padding:4px 8px;font-size:11px;font-weight:800;color:var(--mut);cursor:pointer;
  white-space:nowrap;-webkit-tap-highlight-color:transparent;
}
.spd.on{background:rgba(56,189,248,.18);color:var(--acc)}
.nav-pills{
  display:flex;flex:1;min-width:0;flex-wrap:nowrap;overflow-x:auto;gap:5px;
  scrollbar-width:none;-ms-overflow-style:none;align-items:center;
}
.nav-pills::-webkit-scrollbar{display:none}
.pill-link{
  display:inline-flex;align-items:center;gap:4px;padding:3px 9px;border-radius:999px;
  border:1px solid var(--line);background:var(--card2);color:var(--fg);
  text-decoration:none;font-size:11px;font-weight:700;white-space:nowrap;flex:0 0 auto;
}
.pill-link:hover{border-color:var(--acc);color:var(--acc)}
.pill-link.done{border-color:rgba(34,197,94,.55);background:rgba(34,197,94,.12);color:#86efac}

.pill{
  display:inline-flex;align-items:center;gap:4px;padding:2px 7px;border-radius:999px;
  font-size:10.5px;font-weight:800;border:1px solid var(--line);background:#172338;color:#cbd5e1;white-space:nowrap;
}
.pill.ok{background:rgba(34,197,94,.16);border-color:rgba(34,197,94,.5);color:#86efac}
.pill.warn{background:rgba(245,158,11,.16);border-color:rgba(245,158,11,.5);color:#fcd34d}
.pill.bad{background:rgba(239,68,68,.16);border-color:rgba(239,68,68,.5);color:#fca5a5}
.pill.acc{background:rgba(56,189,248,.15);border-color:rgba(56,189,248,.45);color:#7dd3fc}

.ex-group{margin-bottom:16px;scroll-margin-top:56px}
.ex-h{display:flex;align-items:center;gap:8px;margin:0 0 8px}
.num{
  display:inline-grid;place-items:center;width:24px;height:24px;border-radius:7px;
  background:rgba(56,189,248,.15);color:var(--acc);font-weight:800;font-size:11.5px;flex:0 0 auto;
}
.ex-h h2{margin:0;font-size:16px;font-weight:800;flex:1;min-width:0}
.ex-cnt{font-size:11.5px;color:var(--mut);font-weight:700}

.grid{display:grid;grid-template-columns:1fr;gap:12px}

.clip-card{
  background:var(--card);border:1px solid var(--line);border-radius:13px;
  padding:10px 12px;display:flex;flex-direction:column;gap:7px;min-width:0;
  scroll-margin-top:56px;
}
.clip-card.reviewed{border-color:rgba(34,197,94,.45)}
.clip-card.active-card{box-shadow:0 0 0 1px rgba(56,189,248,.35)}
.clip-card.hidden{display:none}
.clip-top{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.clip-top-main{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap;min-width:0}
.set-lbl{font-size:14px;font-weight:800;white-space:nowrap}
.set-sub{font-size:11.5px;color:var(--mut);overflow:hidden;text-overflow:ellipsis}
.badges{display:flex;flex-wrap:wrap;align-items:center;gap:5px}

.cmp-strip{
  display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center;
  background:var(--card2);border:1px solid var(--line);border-radius:9px;padding:5px 9px;font-size:11.5px;
}
.cmp-item strong{color:#fff}
.cmp-item.diff strong{color:var(--warn)}
.cmp-note{font-size:11px;color:var(--mut)}
.warn-line{font-size:11.5px;color:#fcd34d;background:rgba(245,158,11,.1);border:1px solid rgba(245,158,11,.32);border-radius:8px;padding:4px 8px}

.card-body{display:flex;flex-direction:column;gap:8px;min-width:0}
@media (min-width:820px){
  .card-body{
    display:grid;
    grid-template-columns:minmax(0,1.35fr) minmax(350px,430px);
    gap:12px;
    align-items:start;
  }
}
.card-media{display:flex;flex-direction:column;gap:6px;min-width:0}
.card-controls{display:flex;flex-direction:column;gap:7px;min-width:0}

.vid-wrap{background:#000;border-radius:10px;overflow:hidden;border:1px solid rgba(255,255,255,.08)}
video{
  display:block;width:100%;
  max-height:min(calc(100vh - 210px), 480px);
  min-height:200px;object-fit:contain;background:#000;
}
.vid-missing{padding:24px 12px;text-align:center;color:var(--mut);font-size:12px}

.trim-bar{
  position:relative;height:24px;background:#070c14;border:1px solid var(--line);
  border-radius:8px;overflow:hidden;cursor:pointer;touch-action:none;
}
.trim-keep{position:absolute;top:0;bottom:0;background:rgba(56,189,248,.28);border-left:2px solid var(--acc);border-right:2px solid var(--acc);pointer-events:none}
.trim-orig{position:absolute;bottom:0;height:3px;background:rgba(255,255,255,.22);pointer-events:none}
.trim-needle{position:absolute;top:0;bottom:0;width:2px;background:#fff;box-shadow:0 0 6px rgba(255,255,255,.8);pointer-events:none}

.play-bar{display:flex;align-items:center;justify-content:space-between;gap:5px;flex-wrap:wrap}
.btn-row{display:flex;align-items:center;gap:4px;flex-wrap:wrap}

.trim-box{
  background:var(--card2);border:1px solid var(--line);border-radius:10px;padding:8px;
  display:flex;flex-direction:column;gap:6px;
}
.trim-head{display:flex;align-items:center;justify-content:space-between;gap:6px;font-size:11px;color:var(--mut);flex-wrap:wrap}
.trim-head strong{color:var(--fg);font-size:11.5px}
.trim-row{display:flex;align-items:center;gap:4px;flex-wrap:nowrap}
.trim-lbl{font-size:11px;font-weight:800;text-transform:uppercase;color:var(--acc);width:28px;flex:0 0 auto}
.num-in{
  width:62px;background:var(--bg);border:1px solid var(--line);border-radius:7px;
  padding:4px 5px;font-size:12.5px;font-weight:700;text-align:center;
  font-family:ui-monospace,SFMono-Regular,Consolas,monospace;
}
.kbd-hint{font-size:10.5px;color:var(--mut);margin-left:auto;white-space:nowrap}

.rep-box{
  display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;
  background:var(--card2);border:1px solid var(--line);border-radius:10px;padding:6px 9px;
}
.rep-title{font-size:12px;font-weight:800}
.rep-hint{font-size:10.5px;color:var(--mut)}
.rep-ctrl{display:flex;align-items:center;gap:4px;flex-wrap:wrap}
.rep-in{
  width:58px;background:var(--bg);border:1px solid var(--line);border-radius:7px;
  padding:4px 5px;font-size:13.5px;font-weight:800;text-align:center;
}

.chips-wrap{display:flex;flex-direction:column;gap:4px}
.chips-lbl{font-size:10.5px;color:var(--mut);font-weight:600}
.chips{display:flex;flex-wrap:wrap;gap:4px}
.chip{
  appearance:none;border:1px solid var(--line);background:var(--card2);color:var(--mut);
  border-radius:999px;padding:4px 9px;font-size:11px;font-weight:700;cursor:pointer;
  -webkit-tap-highlight-color:transparent;
}
.chip.on-ok{background:rgba(34,197,94,.2);border-color:rgba(34,197,94,.6);color:#86efac}
.chip.on-bad{background:rgba(245,158,11,.2);border-color:rgba(245,158,11,.6);color:#fcd34d}
.chip.on-bogus{background:rgba(239,68,68,.22);border-color:rgba(239,68,68,.65);color:#fca5a5}

.notes-in{
  width:100%;background:var(--bg);border:1px solid var(--line);border-radius:9px;
  padding:6px 9px;font-size:12px;resize:vertical;min-height:34px;height:36px;color:var(--fg);
}
.card-foot{display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap}
.save-status{font-size:11px;color:var(--mut)}
.save-status.saved{color:#86efac;font-weight:700}

details.proof-det{border-top:1px solid rgba(30,41,59,.8);padding-top:6px;font-size:11.5px;color:var(--mut)}
details.proof-det summary{cursor:pointer;font-weight:700;user-select:none}
.proof-img{width:100%;height:auto;border-radius:8px;border:1px solid var(--line);display:block;margin-top:6px}
.empty{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:24px;text-align:center;color:var(--mut)}

.trust-bar{
  background:var(--card);border:1px solid var(--line);border-radius:12px;
  padding:8px 12px;margin-bottom:8px;display:flex;align-items:center;justify-content:space-between;
  gap:10px;flex-wrap:wrap;
}
.trust-left{display:flex;align-items:center;gap:8px;flex-wrap:wrap;min-width:0}
.trust-mid{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.streak-dots{display:inline-flex;align-items:center;gap:3px}
.streak-dot{width:14px;height:7px;border-radius:3px;background:#1a2536;border:1px solid var(--line)}
.streak-dot.on{background:var(--ok);border-color:rgba(34,197,94,.7)}
.trust-stats{font-size:11.5px;color:var(--mut)}
.trust-reset{font-size:11px;color:#fcd34d}
.bf-panel{
  background:rgba(19,29,43,.92);border:1px solid rgba(56,189,248,.35);border-radius:10px;
  padding:8px;display:flex;flex-direction:column;gap:6px;
}
.bf-head{display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;font-size:11.5px}
.bf-meta{font-size:11px;color:var(--mut)}
.bf-actions{display:flex;align-items:center;gap:6px;flex-wrap:wrap}

.triage-bar{
  position:sticky;top:4px;z-index:20;
  background:rgba(14,21,32,.96);backdrop-filter:blur(10px);
  border:1px solid rgba(239,68,68,.42);border-radius:12px;padding:8px 12px;margin-bottom:10px;
  display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;
}
.triage-bar-left{display:flex;align-items:center;gap:8px;flex-wrap:wrap;min-width:0}
.triage-bar-right{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.triage-card{
  background:var(--card);border:1px solid var(--line);border-radius:13px;
  padding:10px 12px;display:flex;flex-direction:column;gap:8px;min-width:0;
  scroll-margin-top:64px;
}
.triage-card.decided-neg{border-color:rgba(239,68,68,.55)}
.triage-card.decided-pos{border-color:rgba(34,197,94,.5)}
.triage-reason{
  font-size:12px;color:#fcd34d;background:rgba(245,158,11,.1);
  border:1px solid rgba(245,158,11,.3);border-radius:8px;padding:6px 9px;
}
.triage-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.triage-actions .btn{min-height:36px;padding:7px 13px;font-size:12.5px}

@media (max-width:819px){
  .sticky-bar{flex-wrap:wrap}
  .bar-controls{flex:1 1 100%;flex-wrap:wrap}
  .nav-pills{flex:1 1 100%}
  .trim-row{flex-wrap:wrap}
  .kbd-hint{display:none}
  video{max-height:320px;min-height:160px}
}
@media (max-width:520px){
  .wrap{padding:8px 8px 48px}
  .btn.sm{padding:4px 7px;font-size:11px}
  .num-in{width:58px}
}
</style>
</head>
<body class="blind-mode">
<main class="wrap">
  <header class="hero">
    <div class="hero-top">
      <div>
        <div class="eyebrow">Armory Fit · Daily Auto-Clip Ground Truth</div>
        <h1 id="heroTitle">Blind Ground-Truth Review</h1>
        <div class="sub" id="metaLine">Loading full workout clips…</div>
      </div>
      <div class="nav">
        <select id="reportSelect" aria-label="Select workout audit"></select>
        <button class="btn sm bad" type="button" id="triageNonLiftsBtn" style="display:none">🚫 Non-Lifts (<span id="triageNonLiftsCnt">0</span>)</button>
        <button class="btn sm acc" type="button" id="copySummaryBtn">📋 Copy Review</button>
        <a class="btn sm" href="/voice-audit">🎙️ Voice Audit</a>
        <a class="btn sm" href="/">🏠 Hub</a>
      </div>
    </div>
    <div class="prog-wrap">
      <div class="prog-head">
        <span id="progText">Reviewed 0 / 0 sets</span>
        <span id="progHint">Full clips only — set IN, OUT, and GT Reps blind (auto guesses hidden)</span>
      </div>
      <div class="prog-bar"><div class="prog-fill" id="progFill"></div></div>
    </div>
  </header>

  <section class="trust-bar" id="trustBar" aria-label="Backfill trust ladder" style="display:none"></section>

  <section class="triage-bar" id="triageBar" aria-label="Non-lift triage queue" style="display:none"></section>

  <section class="kpis auto-only" id="kpiRow"></section>

  <div class="sticky-bar" id="stickyBar" style="display:none">
    <div class="bar-controls">
      <div class="seg" role="group" aria-label="Review mode" id="modeSeg">
        <button class="spd on" type="button" data-mode="blind">Blind GT</button>
        <button class="spd" type="button" data-mode="auto">Show Auto</button>
      </div>
      <div class="seg" role="group" aria-label="Global playback speed" id="globalSpeedSeg">
        <button class="spd" type="button" data-gspeed="0.5">0.5×</button>
        <button class="spd on" type="button" data-gspeed="1">1×</button>
        <button class="spd" type="button" data-gspeed="1.5">1.5×</button>
        <button class="spd" type="button" data-gspeed="2">2×</button>
      </div>
      <div class="seg" role="group" aria-label="Filter sets" id="filterSeg">
        <button class="spd on" type="button" data-filter="all">All</button>
        <button class="spd" type="button" data-filter="unreviewed">Unreviewed</button>
        <button class="spd" type="button" data-filter="backfills" id="backfillsFilterBtn" style="display:none">🩹 Backfills (<span id="backfillsFilterCnt">0</span>)</button>
        <button class="spd auto-only" type="button" data-filter="flagged">Flagged</button>
      </div>
    </div>
    <nav class="nav-pills" id="exJumpPills" aria-label="Jump to exercise"></nav>
  </div>

  <div id="content"><div class="empty">Loading clips…</div></div>
</main>

<script>
(() => {
  const reportSel = document.getElementById('reportSelect');
  const heroTitleEl = document.getElementById('heroTitle');
  const metaEl = document.getElementById('metaLine');
  const progTextEl = document.getElementById('progText');
  const progHintEl = document.getElementById('progHint');
  const progFillEl = document.getElementById('progFill');
  const kpiRowEl = document.getElementById('kpiRow');
  const trustBarEl = document.getElementById('trustBar');
  const triageBarEl = document.getElementById('triageBar');
  const triageNonLiftsBtn = document.getElementById('triageNonLiftsBtn');
  const triageNonLiftsCnt = document.getElementById('triageNonLiftsCnt');
  const backfillsFilterBtn = document.getElementById('backfillsFilterBtn');
  const backfillsFilterCnt = document.getElementById('backfillsFilterCnt');
  const stickyBarEl = document.getElementById('stickyBar');
  const exJumpEl = document.getElementById('exJumpPills');
  const contentEl = document.getElementById('content');
  const copySummaryBtn = document.getElementById('copySummaryBtn');

  const VERDICT_CHIPS = [
    { id: 'clean', label: '✅ Clean', kind: 'ok', autoOnly: true },
    { id: 'start_early', label: '⏪ Start Early', kind: 'bad', autoOnly: true },
    { id: 'start_cut_off', label: '✂️ Start Cut Off', kind: 'bad', autoOnly: false },
    { id: 'end_late', label: '⏩ End Late', kind: 'bad', autoOnly: true },
    { id: 'end_cut_off', label: '✂️ End Cut Off', kind: 'bad', autoOnly: false },
    { id: 'rep_count_off', label: '🔢 Rep Count Off', kind: 'bad', autoOnly: true },
    { id: 'not_a_lift', label: '🚫 Not a Lift / Bad Video', kind: 'bogus', autoOnly: false },
  ];

  const BF_REASONS = [
    { id: 'wrong_set', label: '🎯 Wrong Set' },
    { id: 'cut_off', label: '✂️ Cut Off' },
    { id: 'empty_room', label: '🚪 Empty Room' },
    { id: 'bad_timing', label: '⏱ Bad Timing' },
    { id: 'intentionally_skipped', label: '🙈 Int. Skipped' },
  ];

  const state = {
    slug: '',
    report: null,
    sets: [],
    reviewSets: {},
    cardState: {},
    auditsMeta: [],
    trust: null,
    pendingAttachCount: 0,
    globalRate: 1,
    filter: 'all',
    blindMode: new URLSearchParams(location.search).get('mode') !== 'auto',
    activeSetKey: '',
    triageMode: new URLSearchParams(location.search).get('view') === 'nonlifts',
    triageFilter: 'pending',
    triageData: null,
  };

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, (m) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[m]));
  }
  const FRAME_FPS = 24;
  function round1(x) {
    return Math.round(Number(x || 0) * 10) / 10;
  }
  function round2(x) {
    return Math.round(Number(x || 0) * 100) / 100;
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
    if (u === 'OK') return '<span class="pill ok auto-only">AUTO OK</span>';
    if (u === 'TRIM_LOOSE') return '<span class="pill warn auto-only">LOOSE TRIM</span>';
    if (u === 'CUT_SHORT') return '<span class="pill warn auto-only">CUT SHORT</span>';
    if (u === 'OVERLAP') return '<span class="pill bad auto-only">OVERLAP</span>';
    if (u === 'BOGUS_NON_LIFT') return '<span class="pill bad auto-only">NON-LIFT</span>';
    if (u === 'MISSING_CLIP') return '<span class="pill bad auto-only">MISSING</span>';
    return `<span class="pill bad auto-only">${esc(st)}</span>`;
  }
  function backfillBadgeHtml(bf) {
    if (!bf || !bf.state) return '';
    const st = String(bf.state);
    if (st === 'staged') return '<span class="pill warn" data-bf-badge>🩹 STAGED BACKFILL</span>';
    if (st === 'approved') return '<span class="pill ok" data-bf-badge>✅ BACKFILL QUEUED</span>';
    if (st === 'auto_applied') return `<span class="pill acc" data-bf-badge>⚡ AUTO-ATTACHED${bf.confirmedClean ? ' ✓' : ''}</span>`;
    if (st === 'rejected') return '<span class="pill bad" data-bf-badge>❌ REJECTED</span>';
    if (st === 'undone') return '<span class="pill bad" data-bf-badge>↩️ UNDONE</span>';
    return `<span class="pill" data-bf-badge>${esc(st)}</span>`;
  }
  function renderTrustBar() {
    if (!trustBarEl) return;
    const t = state.trust;
    if (!t) {
      trustBarEl.style.display = 'none';
      return;
    }
    trustBarEl.style.display = 'flex';
    const thr = Math.max(1, Number(t.autoThreshold || 10));
    const streak = Math.max(0, Number(t.cleanStreak || 0));
    const isAuto = t.mode === 'auto';
    let dots = '';
    for (let i = 0; i < thr; i++) {
      dots += `<span class="streak-dot${i < Math.min(thr, streak) ? ' on' : ''}"></span>`;
    }
    const modePill = isAuto
      ? '<span class="pill acc">⚡ Option B · Auto-Backfill Active</span>'
      : '<span class="pill warn">🛡️ Option A · Manual Review</span>';
    const pendNote = state.pendingAttachCount > 0 ? ` · ${state.pendingAttachCount} waiting for Pixel` : '';
    const resetNote = t.lastResetReason ? `<span class="trust-reset">Last reset: ${esc(t.lastResetReason)}</span>` : '';
    const ctrlBtn = isAuto
      ? '<button class="btn sm warn" type="button" data-bf-mode="review">Pause Auto (Option A)</button>'
      : (streak > 0 ? '<button class="btn sm" type="button" data-bf-reset>Reset Streak</button>' : '');
    trustBarEl.innerHTML = `
      <div class="trust-left">
        ${modePill}
        <span class="streak-dots" title="Consecutive 100% clean backfill hits">${dots}</span>
        <strong>${streak}/${thr} clean hits</strong>
        <span class="trust-stats">${t.totalCleanApproved || 0} clean · ${t.totalApproved || 0} approved · ${t.totalRejected || 0} rejected · ${t.totalCriticized || 0} criticized${esc(pendNote)}</span>
      </div>
      <div class="trust-mid">
        ${resetNote}
        ${ctrlBtn}
      </div>
    `;
  }
  async function loadTrust() {
    try {
      const r = await fetch('/api/clips/backfill/trust').then((x) => x.json());
      if (r && r.ok && r.trust) {
        state.trust = r.trust;
        state.pendingAttachCount = Number(r.pendingAttachCount || 0);
        if (!state.triageMode) renderTrustBar();
      }
    } catch {}
  }

  function updateTriageButton() {
    if (!triageNonLiftsBtn || !triageNonLiftsCnt) return;
    const td = state.triageData;
    if (!td || !td.totalCount) {
      triageNonLiftsBtn.style.display = 'none';
      return;
    }
    const pend = Number(td.pendingCount || 0);
    triageNonLiftsBtn.style.display = 'inline-flex';
    triageNonLiftsCnt.textContent = String(pend);
    triageNonLiftsBtn.classList.toggle('bad', pend > 0);
    triageNonLiftsBtn.classList.toggle('ok', pend === 0);
    triageNonLiftsBtn.title = `${pend} pending · ${td.confirmedNonLiftCount || 0} confirmed non-lifts · ${td.dismissedCount || 0} real lifts`;
  }

  async function loadTriageNonLifts() {
    try {
      const r = await fetch('/api/clips/audits/triage-nonlifts').then((x) => x.json());
      if (r && r.ok) {
        state.triageData = r;
        updateTriageButton();
        if (state.triageMode) renderTriageQueue();
      }
    } catch {}
  }

  function renderTriageQueue() {
    if (!state.triageMode) return;
    if (trustBarEl) trustBarEl.style.display = 'none';
    if (kpiRowEl) kpiRowEl.style.display = 'none';
    if (stickyBarEl) stickyBarEl.style.display = 'none';
    if (triageBarEl) triageBarEl.style.display = 'flex';

    const td = state.triageData || { items: [], pendingCount: 0, confirmedNonLiftCount: 0, dismissedCount: 0, totalCount: 0 };
    const items = Array.isArray(td.items) ? td.items : [];
    const pend = Number(td.pendingCount || 0);
    const conf = Number(td.confirmedNonLiftCount || 0);
    const dism = Number(td.dismissedCount || 0);
    const total = Number(td.totalCount || items.length);
    const doneCount = conf + dism;

    heroTitleEl.textContent = 'Non-Lift Triage Queue';
    metaEl.textContent = `${pend} pending · ${conf} confirmed non-lifts · ${dism} dismissed as real lifts`;
    progTextEl.textContent = `Triaged ${doneCount} / ${total} flagged clips`;
    progHintEl.textContent = '1 tap confirms a non-lift into ground_truth_index.json for LiftTemporalNet v2 training';
    progFillEl.style.width = `${total ? Math.round((100 * doneCount) / total) : 100}%`;

    if (triageBarEl) {
      triageBarEl.innerHTML = `
        <div class="triage-bar-left">
          <button class="btn sm acc" type="button" data-triage-exit>← Daily Audit</button>
          <span class="pill ${pend ? 'bad' : 'ok'}">${pend} left</span>
          <span class="pill ok">${conf} confirmed non-lifts</span>
        </div>
        <div class="triage-bar-right">
          <div class="seg" role="group" aria-label="Triage filter">
            <button class="spd ${state.triageFilter === 'pending' ? 'on' : ''}" type="button" data-triage-filter="pending">Pending (${pend})</button>
            <button class="spd ${state.triageFilter === 'all' ? 'on' : ''}" type="button" data-triage-filter="all">All (${total})</button>
          </div>
          <div class="seg" role="group" aria-label="Playback speed">
            <button class="spd ${state.globalRate === 0.5 ? 'on' : ''}" type="button" data-gspeed="0.5">0.5×</button>
            <button class="spd ${state.globalRate === 1 ? 'on' : ''}" type="button" data-gspeed="1">1×</button>
            <button class="spd ${state.globalRate === 2 ? 'on' : ''}" type="button" data-gspeed="2">2×</button>
          </div>
        </div>
      `;
    }

    const visible = state.triageFilter === 'pending'
      ? items.filter((x) => x.decision === 'pending')
      : items;

    if (!visible.length) {
      contentEl.innerHTML = `
        <div class="empty">
          <div style="font-size:16px;font-weight:800;color:var(--ok);margin-bottom:6px">✅ All flagged non-lifts reviewed!</div>
          <div style="margin-bottom:10px">${conf} confirmed non-lift clip(s) are saved in <code>ground_truth_index.json</code> and ready for LiftTemporalNet v2 retraining.</div>
          <div style="display:flex;gap:8px;justify-content:center;flex-wrap:wrap">
            ${total > 0 && state.triageFilter === 'pending' ? '<button class="btn sm" type="button" data-triage-filter="all">Show All (' + total + ')</button>' : ''}
            <button class="btn sm acc" type="button" data-triage-exit>← Back to Daily Audit</button>
          </div>
        </div>`;
      return;
    }

    let html = '<div class="grid">';
    for (const it of visible) {
      const dec = it.decision || 'pending';
      const cardCls = dec === 'not_a_lift' ? 'decided-neg' : (dec === 'is_lift' ? 'decided-pos' : '');
      const statusBadge = dec === 'not_a_lift'
        ? '<span class="pill bad">🚫 CONFIRMED NON-LIFT</span>'
        : (dec === 'is_lift'
          ? '<span class="pill ok">✅ ACTUALLY A LIFT</span>'
          : '<span class="pill warn">PENDING</span>');
      const srcBadge = it.source === 'clip_audit_bogus'
        ? '<span class="pill">Nightly Audit</span>'
        : '<span class="pill acc">Gemini Triage</span>';
      html += `
        <article class="triage-card ${cardCls}" data-triage-date="${esc(it.date)}" data-triage-file="${esc(it.fileName)}" data-triage-ex="${esc(it.exName)}">
          <div class="clip-top">
            <div class="clip-top-main">
              <span class="set-lbl">${esc(it.date)} · ${esc(it.exName)}</span>
              <span class="set-sub">${esc(it.fileName)}</span>
            </div>
            <div class="badges">${statusBadge}${srcBadge}</div>
          </div>
          <div class="triage-reason">${esc(it.reason || 'Flagged non-lift')}</div>
          <div class="card-body">
            <div class="card-media">
              <div class="vid-wrap">
                <video controls playsinline preload="metadata" muted src="${esc(it.videoUrl)}"></video>
              </div>
            </div>
            <div class="card-controls">
              <div class="triage-actions">
                <button class="btn bad" type="button" data-triage-act="not_a_lift" ${dec === 'not_a_lift' ? 'disabled' : ''}>🚫 Confirm Not a Lift</button>
                <button class="btn ok" type="button" data-triage-act="is_lift" ${dec === 'is_lift' ? 'disabled' : ''}>✅ Actually a Lift</button>
                ${it.canUndo ? '<button class="btn sm" type="button" data-triage-act="undo">↩ Undo</button>' : ''}
              </div>
              <div class="save-status" data-triage-status>${dec === 'pending' ? 'Watch clip above, then tap once to classify.' : (dec === 'not_a_lift' ? 'Saved as confirmed non-lift ✓' : 'Marked as real lift (excluded from negatives) ✓')}</div>
            </div>
          </div>
        </article>`;
    }
    html += '</div>';
    contentEl.innerHTML = html;

    contentEl.querySelectorAll('.triage-card video').forEach((vid) => {
      applyRateToVideo(vid);
      vid.addEventListener('play', () => {
        applyRateToVideo(vid);
        document.querySelectorAll('video').forEach((other) => {
          if (other !== vid && !other.paused) other.pause();
        });
      });
    });
  }

  function enterTriageMode() {
    state.triageMode = true;
    const u = new URL(location.href);
    u.searchParams.set('view', 'nonlifts');
    history.replaceState(null, '', u.pathname + u.search);
    if (!state.triageData) {
      contentEl.innerHTML = '<div class="empty">Loading non-lift triage queue…</div>';
      void loadTriageNonLifts();
    } else {
      renderTriageQueue();
    }
  }

  function exitTriageMode() {
    state.triageMode = false;
    const u = new URL(location.href);
    u.searchParams.delete('view');
    history.replaceState(null, '', u.pathname + u.search);
    if (triageBarEl) triageBarEl.style.display = 'none';
    if (kpiRowEl) kpiRowEl.style.display = '';
    renderTrustBar();
    if (state.slug) {
      void loadSlug(state.slug);
    }
  }

  async function decideTriageCard(card, action, btn) {
    const dt = card.dataset.triageDate || '';
    const fn = card.dataset.triageFile || '';
    const ex = card.dataset.triageEx || '';
    const stEl = card.querySelector('[data-triage-status]');
    const allBtns = [...card.querySelectorAll('[data-triage-act]')];
    allBtns.forEach((b) => { b.disabled = true; });
    if (stEl) { stEl.className = 'save-status'; stEl.style.color = ''; stEl.textContent = 'Saving…'; }
    try {
      const resp = await fetch('/api/clips/audits/triage-nonlifts/decide', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ date: dt, fileName: fn, exName: ex, action }),
      });
      const res = await resp.json();
      if (!resp.ok || !res.ok) throw new Error((res && res.error) || 'Save failed');
      await loadTriageNonLifts();
    } catch (err) {
      allBtns.forEach((b) => { b.disabled = false; });
      if (stEl) {
        stEl.style.color = 'var(--bad)';
        stEl.textContent = `Save error: ${err && err.message ? err.message : err}`;
      }
    }
  }
  function renderBackfillPanelHtml(s, bfReasonsSelected) {
    const bf = s.backfill;
    if (!bf) return '';
    const st = String(bf.state || 'staged');
    const camsTxt = Array.isArray(bf.cameras) && bf.cameras.length ? bf.cameras.join(', ') : (s.camera || 'Rack Cam');
    let html = `<div class="bf-panel" data-bf-panel>`;
    html += `<div class="bf-head"><strong>Backfill Recovery (${esc(bf.method || 'auto')})</strong><span class="bf-meta">Angles: ${esc(camsTxt)}</span></div>`;
    if (st === 'staged') {
      html += `<div class="chips">${BF_REASONS.map((r) => `<button class="chip${(bfReasonsSelected || []).includes(r.id) ? ' on-bad' : ''}" type="button" data-bf-reason="${esc(r.id)}">${esc(r.label)}</button>`).join('')}</div>`;
      html += `<div class="bf-actions">
        <button class="btn ok sm" type="button" data-bf-approve>✅ Approve &amp; Attach to Phone</button>
        <button class="btn bad sm" type="button" data-bf-reject>❌ Don't Apply</button>
      </div>`;
    } else if (st === 'approved') {
      html += `<div class="bf-meta">Promoted &amp; queued for Pixel (${(bf.appliedClips || []).length} angle(s)) · ${bf.cleanHit ? 'Clean hit (+1 streak)' : 'Trim/feedback logged (streak reset)'}</div>`;
    } else if (st === 'auto_applied') {
      html += `<div class="chips">${BF_REASONS.map((r) => `<button class="chip${(bfReasonsSelected || []).includes(r.id) ? ' on-bad' : ''}" type="button" data-bf-reason="${esc(r.id)}">${esc(r.label)}</button>`).join('')}</div>`;
      html += `<div class="bf-actions">
        ${bf.confirmedClean ? '<span class="pill ok">👍 Confirmed Clean</span>' : '<button class="btn ok sm" type="button" data-bf-confirm>👍 Looks Good (Confirm)</button>'}
        <button class="btn bad sm" type="button" data-bf-criticize>⚠️ Criticize &amp; Undo</button>
      </div>`;
    } else if (st === 'rejected') {
      html += `<div class="bf-meta">Rejected — won't re-stage. ${bf.rejectedNote ? esc(bf.rejectedNote) : ''}</div>`;
    } else if (st === 'undone') {
      html += `<div class="bf-meta">Undone &amp; queued for removal on Pixel; returned to Option A Manual Review.</div>`;
    }
    html += `</div>`;
    return html;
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

  function setActiveCard(setKey) {
    if (!setKey || state.activeSetKey === setKey) return;
    state.activeSetKey = setKey;
    document.querySelectorAll('.clip-card').forEach((c) => {
      c.classList.toggle('active-card', c.dataset.setKey === setKey);
    });
  }

  function formatAuditOptionLabel(a, revOverride) {
    const rev = revOverride != null ? revOverride : (a.reviewedCount != null ? a.reviewedCount : 0);
    const total = a.totalSets != null ? a.totalSets : 0;
    if (state.blindMode) return `${a.date} (${rev}/${total} rev)`;
    return `${a.date} (${a.ok || 0}/${total} OK · ${rev}/${total} rev)`;
  }

  function syncModeChrome() {
    document.body.classList.toggle('blind-mode', state.blindMode);
    document.querySelectorAll('[data-mode]').forEach((b) => {
      const isB = b.dataset.mode === 'blind';
      b.classList.toggle('on', isB === state.blindMode);
    });
    if (progHintEl) {
      progHintEl.textContent = state.blindMode
        ? 'Full clips only — set IN, OUT, and GT Reps blind (auto guesses hidden)'
        : 'Auto overlay visible · Save auto-derives trim/rep verdicts when no issue chip is toggled';
    }
    if (state.report) {
      const sessions = Array.isArray(state.report.sessions)
        ? state.report.sessions.map((x) => x.name).filter(Boolean).join(', ')
        : 'Strength';
      heroTitleEl.textContent = state.blindMode
        ? `${sessions} — Blind Ground Truth`
        : `${sessions} — Auto-Clip Review`;
    }
    for (const a of state.auditsMeta) {
      const opt = reportSel.querySelector(`option[value="${CSS.escape(a.slug)}"]`);
      if (opt) opt.textContent = formatAuditOptionLabel(a);
    }
  }

  function setReviewMode(nextBlind) {
    state.blindMode = Boolean(nextBlind);
    if (state.blindMode && state.filter === 'flagged') {
      state.filter = 'all';
      document.querySelectorAll('[data-filter]').forEach((b) => {
        b.classList.toggle('on', b.dataset.filter === 'all');
      });
    }
    syncModeChrome();
    for (const s of state.sets) {
      const sk = s.setKey;
      const saved = state.reviewSets[sk];
      const cs = state.cardState[sk];
      if (!cs) continue;
      if (!(saved && saved.reviewed) && !cs.dirty) {
        const nextDefaults = defaultCardState(s, null);
        cs.trimStartSec = nextDefaults.trimStartSec;
        cs.trimEndSec = nextDefaults.trimEndSec;
        cs.groundTruthReps = nextDefaults.groundTruthReps;
        const card = cardElFor(sk);
        const repIn = card ? card.querySelector('[data-rep-input]') : null;
        if (repIn) repIn.value = cs.groundTruthReps === '' ? '' : String(cs.groundTruthReps);
        updateCardTrimVisuals(sk);
      }
    }
    updateHeaderStats();
    applyFilter();
  }

  function defaultCardState(s, saved) {
    const dur = Number(s.clipDurSec || 0);
    const sugIn = s.suggestStartSec != null ? round2(s.suggestStartSec) : 0;
    const sugOut = s.suggestEndSec != null ? round2(s.suggestEndSec) : round2(dur);
    const isReviewed = Boolean(saved && saved.reviewed);

    let defaultIn = 0;
    let defaultOut = round2(dur);
    let defReps = '';

    if (isReviewed) {
      defaultIn = typeof saved.trimStartSec === 'number' ? round2(saved.trimStartSec) : 0;
      defaultOut = typeof saved.trimEndSec === 'number' ? round2(saved.trimEndSec) : round2(dur);
      if (saved.groundTruthReps != null && saved.groundTruthReps !== '') {
        defReps = saved.groundTruthReps;
      }
    } else if (!state.blindMode) {
      defaultIn = sugIn;
      defaultOut = sugOut > 0 ? sugOut : round2(dur);
      if (s.isUnilateral && s.repsPerLeg != null && Number(s.repsPerLeg) > 0) {
        defReps = Number(s.repsPerLeg);
      } else if (s.repsDetected != null && Number(s.repsDetected) > 0) {
        defReps = Number(s.repsDetected);
      } else if (s.loggedReps != null) {
        defReps = Number(s.loggedReps);
      }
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

    const opt = reportSel.querySelector(`option[value="${CSS.escape(state.slug)}"]`);
    if (opt && state.report) {
      const meta = state.auditsMeta.find((x) => x.slug === state.slug);
      if (meta) meta.reviewedCount = revCount;
      opt.textContent = formatAuditOptionLabel(
        { date: state.report.date, ok: sc.ok || 0, totalSets: total },
        revCount
      );
    }
  }

  function applyFilter() {
    document.querySelectorAll('.clip-card').forEach((card) => {
      const sk = card.dataset.setKey;
      const saved = state.reviewSets[sk];
      const autoSt = card.dataset.autoStatus || '';
      const hasBf = card.dataset.hasBackfill === '1';
      let show = true;
      if (state.filter === 'unreviewed') {
        show = !(saved && saved.reviewed);
      } else if (state.filter === 'backfills') {
        show = hasBf;
      } else if (state.filter === 'flagged' && !state.blindMode) {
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
    const minCoord = Math.min(-cs.tapeOffsetSec, Number.isFinite(cs.trimStartSec) ? cs.trimStartSec : 0);
    const maxCoord = Math.max(cs.playerDur - cs.tapeOffsetSec, Number.isFinite(cs.trimEndSec) ? cs.trimEndSec : cs.origDur);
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
      inInput.min = round2(minCoord);
      inInput.max = round2(maxCoord);
      if (document.activeElement !== inInput) inInput.value = round2(cs.trimStartSec);
    }
    if (outInput) {
      outInput.min = round2(minCoord);
      outInput.max = round2(maxCoord);
      if (document.activeElement !== outInput) outInput.value = round2(cs.trimEndSec);
    }

    const deltaEl = card.querySelector('[data-trim-delta]');
    if (deltaEl) {
      const kept = Math.max(0, round2(cs.trimEndSec - cs.trimStartSec));
      const dStart = round2(cs.trimStartSec);
      const dEnd = round2(cs.trimEndSec - cs.origDur);
      const sTag = dStart >= 0 ? `+${dStart}s` : `${dStart}s`;
      const eTag = dEnd >= 0 ? `+${dEnd}s` : `${dEnd}s`;
      deltaEl.textContent = `Start ${sTag} · End ${eTag} · ${kept}s kept${cs.expanded ? ' (±15s)' : ''}`;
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
    if (inVal) {
      const parsedIn = parseFloat(inVal.value);
      cs.trimStartSec = Number.isFinite(parsedIn) ? round2(parsedIn) : 0;
    }
    if (outVal) {
      const parsedOut = parseFloat(outVal.value);
      cs.trimEndSec = Number.isFinite(parsedOut) ? round2(parsedOut) : round2(cs.origDur);
    }
    if (repVal) cs.groundTruthReps = repVal.value === '' ? null : Number(repVal.value);
    if (noteVal) cs.notes = noteVal.value;

    let verdicts = [...cs.verdicts];
    const hasExplicitIssue = verdicts.some((v) => v && v !== 'clean');
    const extendedStart = cs.trimStartSec < -0.5;
    const extendedEnd = cs.trimEndSec > cs.origDur + 0.5;
    const isBogusTag = verdicts.some((v) => ['not_a_lift', 'bogus', 'non_lift', 'wrong_exercise', 'wrong_camera', 'bad_video'].includes(v));
    if (state.blindMode) {
      if (hasExplicitIssue) {
        verdicts = verdicts.filter((v) => v && v !== 'clean');
        if (!isBogusTag) {
          if (extendedStart && !verdicts.includes('start_cut_off')) verdicts.push('start_cut_off');
          if (extendedEnd && !verdicts.includes('end_cut_off')) verdicts.push('end_cut_off');
        }
      } else {
        const extVerdicts = [];
        if (extendedStart) extVerdicts.push('start_cut_off');
        if (extendedEnd) extVerdicts.push('end_cut_off');
        verdicts = extVerdicts.length ? extVerdicts : ['clean'];
      }
    } else if (!hasExplicitIssue) {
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
      blindMode: Boolean(state.blindMode),
      fullClipCutoff: {
        start: verdicts.includes('start_cut_off'),
        end: verdicts.includes('end_cut_off'),
      },
      exId: s.exId,
      exName: s.exName,
      camera: s.camera || '',
      lanUrl: s.lanUrl || '',
      sessionId: s.sessionId || '',
      clipStartMs: s.clipStartMs || null,
      clipEndMs: s.clipEndMs || null,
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
      statusEl.style.color = '';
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
        statusEl.textContent = data.recutJobId
          ? `Saved ✓ · Updating MP4…`
          : `Saved ✓ ${entry.reviewedAt}`;
      }
      updateHeaderStats();
      if (data.recutJobId) {
        void pollAuditRecutJob(setKey, data.recutJobId);
      }
      if (opts.scrollNext) scrollToNextUnreviewed(setKey);
    } catch (err) {
      if (statusEl) {
        statusEl.className = 'save-status';
        statusEl.style.color = 'var(--bad)';
        statusEl.textContent = `Save failed: ${err && err.message ? err.message : err}`;
      }
    }
  }

  async function pollAuditRecutJob(setKey, jobId) {
    const card = cardElFor(setKey);
    const cs = state.cardState[setKey];
    const s = state.sets.find((x) => x.setKey === setKey);
    const statusEl = card ? card.querySelector('.save-status') : null;
    for (let i = 0; i < 50; i++) {
      await new Promise((r) => setTimeout(r, 1200));
      try {
        const resp = await fetch(`/api/clips/audits/recut/${encodeURIComponent(jobId)}`, { cache: 'no-store' });
        if (!resp.ok) continue;
        const res = await resp.json();
        if (res.status === 'running') continue;
        if (res.status === 'done') {
          const newDur = round2(res.newDurSec);
          if (s) {
            s.clipStartMs = res.newStartMs;
            s.clipEndMs = res.newEndMs;
            s.clipDurSec = newDur;
          }
          if (cs) {
            cs.expanded = false;
            cs.tapeOffsetSec = 0;
            cs.origDur = newDur;
            cs.playerDur = newDur;
            cs.trimStartSec = 0;
            cs.trimEndSec = newDur;
            cs.dirty = false;
          }
          if (state.reviewSets[setKey]) {
            state.reviewSets[setKey].trimStartSec = 0;
            state.reviewSets[setKey].trimEndSec = newDur;
            state.reviewSets[setKey].origDurSec = newDur;
            state.reviewSets[setKey].recutFromTape = res.recutFromTape || { appliedAt: res.finishedAt || String(Date.now()) };
          }
          if (card) {
            const subEl = card.querySelector('.set-sub');
            if (subEl) subEl.textContent = subEl.textContent.replace(/· \d+(\.\d+)?s/, `· ${Number(newDur).toFixed(1)}s`);
            const expBtn = card.querySelector('[data-expand-btn]');
            if (expBtn) {
              expBtn.disabled = false;
              expBtn.textContent = '⏪ ±15s';
            }
            const vid = card.querySelector('video');
            if (vid && s && s.lanUrl) {
              vid.src = `${s.lanUrl}?v=${Date.now()}`;
              vid.load();
            }
            updateCardTrimVisuals(setKey);
          }
          if (statusEl) {
            statusEl.className = 'save-status saved';
            statusEl.style.color = '';
            statusEl.textContent = 'Saved ✓ · MP4 updated ✓';
          }
          return;
        }
        if (res.status === 'skipped') {
          if (statusEl) {
            statusEl.className = 'save-status saved';
            statusEl.style.color = '';
            statusEl.textContent = 'Saved ✓ (tape expired — calibration only)';
          }
          return;
        }
        if (statusEl) {
          statusEl.className = 'save-status';
          statusEl.style.color = 'var(--warn)';
          statusEl.textContent = `Saved ✓ (MP4 update failed: ${res.error || 'error'})`;
        }
        return;
      } catch {
        // transient network hiccup; keep polling briefly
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
    if (next) {
      setActiveCard(next.dataset.setKey);
      next.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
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
    btn.textContent = '⏳ ±15s…';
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
      btn.textContent = '✓ ±15s';
    } catch (err) {
      btn.textContent = prevText;
      btn.disabled = false;
      const stEl = card.querySelector('.save-status');
      if (stEl) stEl.textContent = `Tape error: ${err && err.message ? err.message : err}`;
    }
  }

  function renderReport(data) {
    const r = data.report || {};
    state.report = r;
    state.sets = Array.isArray(r.sets) ? r.sets : [];
    state.reviewSets = (data.review && data.review.sets) || {};
    state.cardState = {};
    state.activeSetKey = state.sets[0] ? state.sets[0].setKey : '';

    syncModeChrome();
    metaEl.textContent = `${r.date || data.slug} · ${state.sets.length} sets`;

    if (!state.sets.length) {
      stickyBarEl.style.display = 'none';
      contentEl.innerHTML = '<div class="empty">No completed sets found for this date.</div>';
      updateHeaderStats();
      return;
    }

    stickyBarEl.style.display = 'flex';
    const bfTotal = state.sets.filter((x) => !!x.backfill).length;
    if (backfillsFilterBtn) backfillsFilterBtn.style.display = bfTotal > 0 ? 'inline-flex' : 'none';
    if (backfillsFilterCnt) backfillsFilterCnt.textContent = String(bfTotal);
    if (state.filter === 'backfills' && bfTotal === 0) state.filter = 'all';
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
        const timeTxt = fmtTimeMs(s.setAtMs);
        const wtTxt = s.loggedWeightLb != null ? `${s.loggedWeightLb} lb` : '';
        const sessRepTxt = s.loggedReps != null
          ? `${wtTxt ? wtTxt + ' × ' : ''}${s.loggedReps}${s.isUnilateral ? '/leg' : ''}`
          : (wtTxt || '');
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
        const isActive = s.setKey === state.activeSetKey;

        html += `<article class="clip-card ${isReviewed ? 'reviewed' : ''} ${isActive ? 'active-card' : ''}" data-set-key="${esc(s.setKey)}" data-auto-status="${esc(s.status)}" data-has-backfill="${s.backfill ? '1' : '0'}">`;
        html += `<div class="clip-top">
          <div class="clip-top-main">
            <span class="set-lbl">${esc(s.setLabel)}${timeTxt ? ` · <span style="color:var(--mut);font-weight:600;font-size:11.5px">${esc(timeTxt)}</span>` : ''}</span>
            <span class="set-sub">${esc(s.fileName || 'No saved MP4')} · ${Number(s.clipDurSec || 0).toFixed(1)}s${sessRepTxt ? ` · Logged: ${esc(sessRepTxt)}` : ''}</span>
          </div>
          <div class="badges">
            ${backfillBadgeHtml(s.backfill)}
            ${statusPill(s.status)}
            ${s.camera ? `<span class="pill acc">${esc(s.camera)}</span>` : ''}
            ${s.detector ? `<span class="pill auto-only">${esc(s.detector)}</span>` : ''}
            <span class="pill ok" data-rev-badge style="display:${isReviewed ? 'inline-flex' : 'none'}">✓ Reviewed</span>
          </div>
        </div>`;

        html += `<div class="cmp-strip auto-only">
          <span class="cmp-item">Session: <strong>${esc(sessRepTxt || 'not logged')}</strong></span>
          <span class="cmp-item ${repMismatch ? 'diff' : ''}">Auto Counted: <strong>${esc(autoRepTxt)}</strong></span>
          <span class="cmp-item">Auto Suggest: <strong>${esc(sugTxt)}</strong></span>
        </div>`;

        if (warnLines.length || (s.status && s.status !== 'OK' && s.reason)) {
          const msg = warnLines.length ? warnLines.join(' · ') : s.reason;
          html += `<div class="warn-line auto-only">${esc(msg)}</div>`;
        }

        html += `<div class="card-body">`;

        // Left pane: Full video + full-width scrub bar + compact playback controls
        html += `<div class="card-media">`;
        html += `<div class="vid-wrap">`;
        if (s.lanUrl) {
          const vBust = (saved && saved.recutFromTape && saved.recutFromTape.appliedAt)
            ? `?v=${encodeURIComponent(saved.recutFromTape.appliedAt)}`
            : '';
          html += `<video controls playsinline preload="metadata" muted src="${esc(s.lanUrl + vBust)}"></video>`;
        } else if (s.backfill && (s.backfill.state === 'rejected' || s.backfill.state === 'undone')) {
          html += `<div class="vid-missing">${s.backfill.state === 'rejected' ? 'Backfill candidate rejected &amp; removed.' : 'Auto-backfill undone &amp; removed.'}</div>`;
        } else {
          html += `<div class="vid-missing">No MP4 clip available for this set. Run audit with <code>--generate-missing</code> to cut from DVR tape.</div>`;
        }
        html += `</div>`;

        if (s.lanUrl) {
          html += `<div class="trim-bar" data-trim-bar title="Click or drag anywhere on full clip timeline to seek">
            <div class="trim-orig" style="display:none"></div>
            <div class="trim-keep"></div>
            <div class="trim-needle"></div>
          </div>`;

          html += `<div class="play-bar">
            <div class="seg" role="group" aria-label="Clip playback speed">
              <button class="spd" type="button" data-cspeed="0.5">0.5×</button>
              <button class="spd on" type="button" data-cspeed="1">1×</button>
              <button class="spd" type="button" data-cspeed="1.5">1.5×</button>
              <button class="spd" type="button" data-cspeed="2">2×</button>
            </div>
            <div class="btn-row">
              <button class="btn sm" type="button" data-mute-btn>🔇 Muted</button>
              <button class="btn sm" type="button" data-fstep="-5">−5f</button>
              <button class="btn sm" type="button" data-fstep="-1">−1f</button>
              <button class="btn sm" type="button" data-fstep="1">+1f</button>
              <button class="btn sm" type="button" data-fstep="5">+5f</button>
              <button class="btn sm" type="button" data-loop-btn>🔁 Loop</button>
              <button class="btn sm acc" type="button" data-expand-btn ${tapeReady ? '' : 'disabled'}>⏪ ±15s</button>
            </div>
          </div>`;
        }
        html += `</div>`;

        // Right pane: Trim IN/OUT, GT Reps, Cutoff chips, Notes, Save buttons
        html += `<div class="card-controls">`;
        if (s.lanUrl) {
          html += `<div class="trim-box">
            <div class="trim-head">
              <strong>Trim Window</strong>
              <span data-trim-delta></span>
            </div>
            <div class="trim-row">
              <span class="trim-lbl">IN</span>
              <button class="btn sm acc" type="button" data-set-in>⏮ Set IN</button>
              <button class="btn sm" type="button" data-nudge-in="-0.5">−.5</button>
              <input class="num-in" type="number" step="0.01" data-in-input aria-label="Trim start seconds">
              <button class="btn sm" type="button" data-nudge-in="0.5">+.5</button>
              <button class="btn sm" type="button" data-play-in title="Play from IN">▶</button>
            </div>
            <div class="trim-row">
              <span class="trim-lbl">OUT</span>
              <button class="btn sm acc" type="button" data-set-out>⏭ Set OUT</button>
              <button class="btn sm" type="button" data-nudge-out="-0.5">−.5</button>
              <input class="num-in" type="number" step="0.01" data-out-input aria-label="Trim end seconds">
              <button class="btn sm" type="button" data-nudge-out="0.5">+.5</button>
              <button class="btn sm" type="button" data-play-out title="Preview last 2s before OUT">▶</button>
            </div>
            <div class="btn-row">
              <button class="btn sm" type="button" data-full-clip>↺ Full Clip</button>
              ${s.suggestStartSec != null ? `<button class="btn sm warn auto-only" type="button" data-use-auto-trim>✨ Auto Trim</button>` : ''}
              <span class="kbd-hint">Keys: I=IN · O=OUT · ,/.=±1f · &lt;/&gt;=±0.5s</span>
            </div>
          </div>`;
        }

        html += `<div class="rep-box">
          <div>
            <div class="rep-title">GT Reps${s.isUnilateral ? ' <span class="rep-hint">(per leg)</span>' : ''}</div>
          </div>
          <div class="rep-ctrl">
            ${(s.isUnilateral && s.repsPerLeg != null && Number(s.repsPerLeg) > 0)
              ? `<button class="btn sm auto-only" type="button" data-fill-reps="${esc(Number(s.repsPerLeg))}">✓ Auto: ${esc(Number(s.repsPerLeg))}/leg</button>`
              : (s.repsDetected != null && Number(s.repsDetected) > 0 ? `<button class="btn sm auto-only" type="button" data-fill-reps="${esc(Number(s.repsDetected))}">✓ Auto: ${esc(Number(s.repsDetected))}</button>` : '')}
            <button class="btn sm" type="button" data-rep-step="-1">−</button>
            <input class="rep-in" type="number" step="0.5" min="0" data-rep-input aria-label="Ground truth reps" placeholder="—" value="${esc(cs.groundTruthReps)}">
            <button class="btn sm" type="button" data-rep-step="1">+</button>
          </div>
        </div>`;

        html += `<div class="chips-wrap">
          <div class="chips-lbl">Full-clip cutoff / issue (only if raw clip cut off lift):</div>
          <div class="chips">`;
        for (const ch of VERDICT_CHIPS) {
          html += `<button class="chip${ch.autoOnly ? ' auto-only' : ''}" type="button" data-verdict="${esc(ch.id)}">${esc(ch.label)}</button>`;
        }
        html += `</div></div>`;

        html += `<textarea class="notes-in" rows="1" data-notes-input placeholder="Notes (e.g. cut off first rep, camera angle off, distraction)...">${esc(cs.notes)}</textarea>`;

        if (s.backfill) {
          cs.bfReasons = cs.bfReasons || [];
          html += renderBackfillPanelHtml(s, cs.bfReasons);
        }

        html += `<div class="card-foot">
          <div class="btn-row">
            <button class="btn ok" type="button" data-save-btn>💾 Save</button>
            <button class="btn sm acc" type="button" data-save-next-btn>Save &amp; Next ↓</button>
            <button class="btn sm" type="button" data-next-btn>Skip ↓</button>
          </div>
          <span class="save-status ${isReviewed ? 'saved' : ''}">${isReviewed ? `Saved ✓ ${esc(cs.reviewedAt)}` : 'Not reviewed'}</span>
        </div>`;

        html += `</div></div>`; // .card-controls, .card-body

        if (s.proofImage) {
          html += `<details class="proof-det auto-only"><summary>🖼 5-Frame Audit Strip</summary><img class="proof-img" loading="lazy" src="/api/clips/audits/proof/${encodeURIComponent(s.proofImage)}" alt="5-frame audit proof strip"></details>`;
        }

        html += `</article>`;
      }
      html += '</div></section>';
    });

    contentEl.innerHTML = html;

    document.querySelectorAll('.clip-card').forEach((card) => {
      const sk = card.dataset.setKey;
      const cs = state.cardState[sk];
      syncVerdictChipsUI(card, cs);
      updateCardTrimVisuals(sk);

      const vid = card.querySelector('video');
      if (vid) {
        vid.addEventListener('loadedmetadata', () => {
          if (!cs.expanded && vid.duration && Number.isFinite(vid.duration)) {
            cs.origDur = round2(vid.duration);
            cs.playerDur = round2(vid.duration);
            if (!cs.reviewedAt && !cs.dirty && state.blindMode) {
              cs.trimStartSec = 0;
              cs.trimEndSec = cs.origDur;
            } else if (!cs.reviewedAt && !cs.dirty && (!cs.trimEndSec || cs.trimEndSec > cs.origDur)) {
              cs.trimEndSec = cs.origDur;
            }
            updateCardTrimVisuals(sk);
          }
          applyRateToVideo(vid);
        });
        vid.addEventListener('play', () => {
          setActiveCard(sk);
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

  document.addEventListener('click', (e) => {
    if (e.target.closest('#triageNonLiftsBtn')) {
      return state.triageMode ? exitTriageMode() : enterTriageMode();
    }
    if (e.target.closest('[data-triage-exit]')) {
      return exitTriageMode();
    }
    const tFlt = e.target.closest('[data-triage-filter]');
    if (tFlt) {
      state.triageFilter = tFlt.dataset.triageFilter || 'pending';
      return renderTriageQueue();
    }
    const tAct = e.target.closest('[data-triage-act]');
    if (tAct) {
      const tCard = tAct.closest('.triage-card');
      if (tCard) return decideTriageCard(tCard, tAct.dataset.triageAct, tAct);
      return;
    }

    const modeBtn = e.target.closest('[data-mode]');
    if (modeBtn) return setReviewMode(modeBtn.dataset.mode !== 'auto');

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
    setActiveCard(sk);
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

    const fstepBtn = e.target.closest('[data-fstep]');
    if (fstepBtn && vid) {
      try { vid.pause(); } catch {}
      const d = (Number(fstepBtn.dataset.fstep) || 0) / FRAME_FPS;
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
      cs.dirty = true;
      cs.trimStartSec = round2(vid.currentTime - cs.tapeOffsetSec);
      if (cs.trimEndSec < cs.trimStartSec) cs.trimEndSec = cs.trimStartSec;
      return updateCardTrimVisuals(sk);
    }

    if (e.target.closest('[data-set-out]') && vid) {
      cs.dirty = true;
      cs.trimEndSec = round2(vid.currentTime - cs.tapeOffsetSec);
      if (cs.trimStartSec > cs.trimEndSec) cs.trimStartSec = cs.trimEndSec;
      return updateCardTrimVisuals(sk);
    }

    const nIn = e.target.closest('[data-nudge-in]');
    if (nIn) {
      cs.dirty = true;
      cs.trimStartSec = round2(cs.trimStartSec + Number(nIn.dataset.nudgeIn));
      if (vid) {
        vid.currentTime = Math.max(0, cs.trimStartSec + cs.tapeOffsetSec);
        updatePlayhead(sk);
      }
      return updateCardTrimVisuals(sk);
    }

    const nOut = e.target.closest('[data-nudge-out]');
    if (nOut) {
      cs.dirty = true;
      cs.trimEndSec = round2(cs.trimEndSec + Number(nOut.dataset.nudgeOut));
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
      cs.dirty = true;
      cs.trimStartSec = round2(s.suggestStartSec);
      cs.trimEndSec = round2(s.suggestEndSec);
      if (vid) {
        vid.currentTime = Math.max(0, cs.trimStartSec + cs.tapeOffsetSec);
        updatePlayhead(sk);
      }
      return updateCardTrimVisuals(sk);
    }

    if (e.target.closest('[data-full-clip]')) {
      cs.dirty = true;
      cs.trimStartSec = 0;
      cs.trimEndSec = round2(cs.origDur);
      return updateCardTrimVisuals(sk);
    }

    const fillBtn = e.target.closest('[data-fill-reps]');
    if (fillBtn) {
      cs.dirty = true;
      cs.groundTruthReps = Number(fillBtn.dataset.fillReps);
      const rIn = card.querySelector('[data-rep-input]');
      if (rIn) rIn.value = cs.groundTruthReps;
      return;
    }

    const repStepBtn = e.target.closest('[data-rep-step]');
    if (repStepBtn) {
      cs.dirty = true;
      const rIn = card.querySelector('[data-rep-input]');
      const cur = parseFloat(rIn && rIn.value !== '' ? rIn.value : '0') || 0;
      const next = Math.max(0, cur + Number(repStepBtn.dataset.repStep));
      cs.groundTruthReps = next;
      if (rIn) rIn.value = next;
      return;
    }

    const chipBtn = e.target.closest('.chip[data-verdict]');
    if (chipBtn) {
      cs.dirty = true;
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

    if (e.target.closest('[data-save-next-btn]')) {
      return saveSetReview(sk, { scrollNext: true });
    }

    if (e.target.closest('[data-save-btn]')) {
      return saveSetReview(sk);
    }

    if (e.target.closest('[data-next-btn]')) {
      return scrollToNextUnreviewed(sk);
    }

    const bfReasonBtn = e.target.closest('[data-bf-reason]');
    if (bfReasonBtn) {
      const rid = bfReasonBtn.dataset.bfReason;
      cs.bfReasons = cs.bfReasons || [];
      if (cs.bfReasons.includes(rid)) cs.bfReasons = cs.bfReasons.filter((x) => x !== rid);
      else cs.bfReasons.push(rid);
      const panel = card.querySelector('[data-bf-panel]');
      if (panel) panel.outerHTML = renderBackfillPanelHtml(s, cs.bfReasons);
      return;
    }

    if (e.target.closest('[data-bf-approve]')) {
      const btn = e.target.closest('[data-bf-approve]');
      const stEl = card.querySelector('.save-status');
      btn.disabled = true;
      btn.textContent = '⏳ Cutting angles…';
      fetch(`/api/clips/audits/${encodeURIComponent(state.slug)}/backfill/approve`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          setKey: sk,
          trimStartSec: cs.trimStartSec,
          trimEndSec: cs.trimEndSec,
          verdicts: [...(cs.verdicts || []), ...(cs.bfReasons || [])],
          notes: cs.notes || '',
          groundTruthReps: cs.groundTruthReps,
        }),
      }).then((r) => r.json()).then((res) => {
        if (!res || !res.ok) throw new Error((res && res.error) || 'Approve failed');
        s.backfill = res.backfill || { ...(s.backfill || {}), state: 'approved', cleanHit: res.cleanHit };
        if (res.trust) state.trust = res.trust;
        if (res.pendingCount != null) state.pendingAttachCount = Number(res.pendingCount);
        renderTrustBar();
        const badge = card.querySelector('[data-bf-badge]');
        if (badge) badge.outerHTML = backfillBadgeHtml(s.backfill);
        const panel = card.querySelector('[data-bf-panel]');
        if (panel) panel.outerHTML = renderBackfillPanelHtml(s, cs.bfReasons);
        if (vid && res.clips && res.clips[0] && res.clips[0].lanUrl) {
          const u = res.clips[0].lanUrl.replace(/^https?:\/\/[^/]+/, '');
          vid.src = u;
          vid.load();
        }
        if (stEl) {
          stEl.className = 'save-status saved';
          stEl.textContent = res.cleanHit ? 'Approved ✓ (+1 clean streak)' : 'Approved (streak reset)';
        }
      }).catch((err) => {
        btn.disabled = false;
        btn.textContent = '✅ Approve & Attach to Phone';
        if (stEl) { stEl.style.color = 'var(--bad)'; stEl.textContent = `Approve error: ${err && err.message ? err.message : err}`; }
      });
      return;
    }

    if (e.target.closest('[data-bf-reject]')) {
      const btn = e.target.closest('[data-bf-reject]');
      const stEl = card.querySelector('.save-status');
      btn.disabled = true;
      fetch(`/api/clips/audits/${encodeURIComponent(state.slug)}/backfill/reject`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          setKey: sk,
          reasons: cs.bfReasons || [],
          notes: cs.notes || '',
        }),
      }).then((r) => r.json()).then((res) => {
        if (!res || !res.ok) throw new Error((res && res.error) || 'Reject failed');
        s.backfill = res.backfill || { ...(s.backfill || {}), state: 'rejected' };
        if (res.trust) state.trust = res.trust;
        renderTrustBar();
        const badge = card.querySelector('[data-bf-badge]');
        if (badge) badge.outerHTML = backfillBadgeHtml(s.backfill);
        const panel = card.querySelector('[data-bf-panel]');
        if (panel) panel.outerHTML = renderBackfillPanelHtml(s, cs.bfReasons);
        if (stEl) { stEl.style.color = 'var(--warn)'; stEl.textContent = 'Rejected (streak reset · learned)'; }
      }).catch((err) => {
        btn.disabled = false;
        if (stEl) { stEl.style.color = 'var(--bad)'; stEl.textContent = `Reject error: ${err && err.message ? err.message : err}`; }
      });
      return;
    }

    if (e.target.closest('[data-bf-confirm]') || e.target.closest('[data-bf-criticize]')) {
      const isConfirm = Boolean(e.target.closest('[data-bf-confirm]'));
      const stEl = card.querySelector('.save-status');
      fetch(`/api/clips/audits/${encodeURIComponent(state.slug)}/backfill/criticize`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          setKey: sk,
          confirmClean: isConfirm,
          undoAttach: !isConfirm,
          reasons: isConfirm ? [] : (cs.bfReasons || []),
          notes: isConfirm ? '' : (cs.notes || ''),
        }),
      }).then((r) => r.json()).then((res) => {
        if (!res || !res.ok) throw new Error((res && res.error) || 'Update failed');
        s.backfill = res.backfill || s.backfill;
        if (res.trust) state.trust = res.trust;
        renderTrustBar();
        const badge = card.querySelector('[data-bf-badge]');
        if (badge) badge.outerHTML = backfillBadgeHtml(s.backfill);
        const panel = card.querySelector('[data-bf-panel]');
        if (panel) panel.outerHTML = renderBackfillPanelHtml(s, cs.bfReasons);
        if (stEl) { stEl.className = 'save-status saved'; stEl.textContent = isConfirm ? 'Confirmed clean ✓' : 'Undone & demoted to Manual'; }
      }).catch((err) => {
        if (stEl) { stEl.style.color = 'var(--bad)'; stEl.textContent = `Error: ${err && err.message ? err.message : err}`; }
      });
      return;
    }
  });

  document.addEventListener('click', (e) => {
    const bfMode = e.target.closest('[data-bf-mode]');
    if (bfMode) {
      fetch('/api/clips/backfill/mode', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode: bfMode.dataset.bfMode }),
      }).then((r) => r.json()).then((res) => {
        if (res && res.ok && res.trust) { state.trust = res.trust; renderTrustBar(); }
      }).catch(() => {});
      return;
    }
    const bfReset = e.target.closest('[data-bf-reset]');
    if (bfReset) {
      fetch('/api/clips/backfill/mode', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ resetStreak: true }),
      }).then((r) => r.json()).then((res) => {
        if (res && res.ok && res.trust) { state.trust = res.trust; renderTrustBar(); }
      }).catch(() => {});
    }
  });

  document.addEventListener('keydown', (e) => {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    const tag = (e.target && e.target.tagName) || '';
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (e.target && e.target.isContentEditable)) return;
    const key = String(e.key || '').toLowerCase();
    if (!['i', 'o', ',', '.', '<', '>'].includes(key)) return;
    const sk = state.activeSetKey || (state.sets[0] && state.sets[0].setKey);
    const card = sk ? cardElFor(sk) : null;
    const cs = sk ? state.cardState[sk] : null;
    const vid = card ? card.querySelector('video') : null;
    if (!cs || !vid) return;
    if (key === 'i') {
      e.preventDefault();
      cs.dirty = true;
      cs.trimStartSec = round2(vid.currentTime - cs.tapeOffsetSec);
      if (cs.trimEndSec < cs.trimStartSec) cs.trimEndSec = cs.trimStartSec;
      updateCardTrimVisuals(sk);
    } else if (key === 'o') {
      e.preventDefault();
      cs.dirty = true;
      cs.trimEndSec = round2(vid.currentTime - cs.tapeOffsetSec);
      if (cs.trimStartSec > cs.trimEndSec) cs.trimStartSec = cs.trimEndSec;
      updateCardTrimVisuals(sk);
    } else if (key === ',' || key === '.') {
      e.preventDefault();
      try { vid.pause(); } catch {}
      const d = (key === ',' ? -1 : 1) / FRAME_FPS;
      const dur = vid.duration || cs.playerDur || 0;
      vid.currentTime = Math.max(0, Math.min(dur, vid.currentTime + d));
      updatePlayhead(sk);
    } else if (key === '<' || key === '>') {
      e.preventDefault();
      const d = key === '<' ? -0.5 : 0.5;
      const dur = vid.duration || cs.playerDur || 0;
      vid.currentTime = Math.max(0, Math.min(dur, vid.currentTime + d));
      updatePlayhead(sk);
    }
  });

  function seekFromBarEvent(bar, clientX) {
    const card = bar.closest('.clip-card');
    if (!card) return;
    const sk = card.dataset.setKey;
    setActiveCard(sk);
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
    cs.dirty = true;
    setActiveCard(sk);
    if (e.target.matches('[data-in-input]')) {
      const v = parseFloat(e.target.value);
      if (Number.isFinite(v)) {
        cs.trimStartSec = round2(v);
        updateCardTrimVisuals(sk);
      }
    } else if (e.target.matches('[data-out-input]')) {
      const v = parseFloat(e.target.value);
      if (Number.isFinite(v)) {
        cs.trimEndSec = round2(v);
        updateCardTrimVisuals(sk);
      }
    } else if (e.target.matches('[data-rep-input]')) {
      cs.groundTruthReps = e.target.value === '' ? null : Number(e.target.value);
    } else if (e.target.matches('[data-notes-input]')) {
      cs.notes = e.target.value;
    }
  });

  copySummaryBtn.addEventListener('click', async () => {
    if (!state.report) return;
    const lines = [`# Ground-Truth Review (${state.report.date})`];
    for (const s of state.sets) {
      const sv = state.reviewSets[s.setKey];
      const vTxt = sv ? (sv.verdicts || []).join(',') : 'UNREVIEWED';
      const rTxt = sv && sv.groundTruthReps != null ? `${sv.groundTruthReps}r` : '—';
      const tTxt = sv ? `${sv.trimStartSec}..${sv.trimEndSec}s` : '—';
      const note = sv && sv.notes ? ` | "${sv.notes}"` : '';
      lines.push(`- ${s.exName} ${s.setLabel} -> [${vTxt}] trim=${tTxt} gtReps=${rTxt}${note}`);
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

  reportSel.onchange = () => {
    if (state.triageMode) {
      state.triageMode = false;
      const u = new URL(location.href);
      u.searchParams.delete('view');
      history.replaceState(null, '', u.pathname + u.search);
      if (triageBarEl) triageBarEl.style.display = 'none';
      if (kpiRowEl) kpiRowEl.style.display = '';
      renderTrustBar();
    }
    loadSlug(reportSel.value);
  };

  (async () => {
    syncModeChrome();
    void loadTrust();
    void loadTriageNonLifts();
    try {
      const listResp = await fetch('/api/clips/audits').then((x) => x.json());
      const audits = Array.isArray(listResp.audits) ? listResp.audits : [];
      state.auditsMeta = audits;
      if (!audits.length) {
        reportSel.innerHTML = '<option value="">No audits</option>';
        if (state.triageMode) return enterTriageMode();
        return loadSlug('');
      }
      reportSel.innerHTML = audits.map((a) => {
        return `<option value="${esc(a.slug)}">${esc(formatAuditOptionLabel(a))}</option>`;
      }).join('');
      const wanted = initialSlug();
      const pick = (wanted && audits.some((a) => a.slug === wanted)) ? wanted : audits[0].slug;
      reportSel.value = pick;
      state.slug = pick;
      if (state.triageMode) {
        enterTriageMode();
      } else {
        await loadSlug(pick);
      }
    } catch (err) {
      contentEl.innerHTML = `<div class="empty">Failed to load clip audits: ${esc(err && err.message || err)}</div>`;
    }
  })();
})();
</script>
</body>
</html>
"""
