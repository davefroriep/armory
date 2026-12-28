export const TV_W = 1600;
export const TV_H = 900;

export interface TvPreviewFit {
  scale: number;
  boxW: number;
  boxH: number;
  rotated: boolean;
}

/** Computes scaled 16:9 stage dimensions (rotating 90deg in portrait so a landscape TV fills tall phones). */
export function computeTvPreviewFit(vw: number, vh: number, rotateInPortrait = false): TvPreviewFit {
  const rotated = rotateInPortrait && vh > vw;
  const scale = rotated
    ? Math.max(0.05, Math.min((vh - 56) / TV_W, (vw - 20) / TV_H))
    : rotateInPortrait
      ? Math.max(0.05, Math.min((vw - 32) / TV_W, (vh - 48) / TV_H))
      : Math.max(0.05, vw / TV_W);
  const boxW = Math.round((rotated ? TV_H : TV_W) * scale);
  const boxH = Math.round((rotated ? TV_W : TV_H) * scale);
  return { scale, boxW, boxH, rotated };
}

/**
 * Self-contained zero-dependency HTML5 Smart TV / gym monitor wallboard served directly from the Pixel APK.
 * Uses SSE (`/events`) with automatic 1s `/state` polling fallback and accepts `armory:wallboard-state` postMessages
 * for offline desktop preview in `#/wallboard`.
 */
export const WALLBOARD_HTML = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Armory Fit · Gym Wallboard</title>
<style>
  :root {
    --bg:#070b12; --card:#0f1724; --card2:#141f31; --line:#1e2b42;
    --txt:#f2f6fc; --mut:#9db1ce; --blue:#38bdf8; --green:#22c55e;
    --amber:#f59e0b; --red:#ef4444; --cyan:#22d3ee;
  }
  * { box-sizing:border-box; margin:0; padding:0; }
  [hidden] { display:none !important; }
  html,body { height:100%; background:var(--bg); color:var(--txt); font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif; overflow:hidden; }
  .wrap { height:100dvh; display:flex; flex-direction:column; gap:clamp(10px,1.4vh,18px); padding:clamp(12px,1.8vh,24px) clamp(14px,2vw,30px); }
  .top { display:grid; grid-template-columns:auto minmax(0,1fr) auto; align-items:center; gap:14px; flex-shrink:0; overflow:hidden; }
  .brand { display:flex; align-items:center; gap:12px; flex-shrink:0; }
  .brand b { font-size:clamp(20px,2.2vw,30px); letter-spacing:.12em; color:#fff; white-space:nowrap; }
  .pill { font-size:clamp(13px,1.3vw,17px); font-weight:700; letter-spacing:.08em; padding:6px 13px; border-radius:999px; background:var(--card2); border:1px solid var(--line); color:var(--mut); text-transform:uppercase; white-space:nowrap; }
  .pill.live { color:#86efac; border-color:rgba(34,197,94,.45); background:rgba(34,197,94,.12); }
  .pill.cardio { color:#7dd3fc; border-color:rgba(56,189,248,.45); background:rgba(56,189,248,.12); }
  .pill.ruck { color:#fde68a; border-color:rgba(245,158,11,.52); background:rgba(245,158,11,.14); }
  .pill.since { color:#7dd3fc; border-color:rgba(56,189,248,.45); background:rgba(56,189,248,.12); font-variant-numeric:tabular-nums; }
  .top-mid { display:flex; justify-content:center; align-items:center; min-width:0; overflow:hidden; }
  .top-r { display:flex; align-items:center; gap:10px; flex-shrink:0; }
  .mic { display:inline-flex; align-items:center; gap:8px; padding:6px 13px; border-radius:999px; border:1px solid var(--line); background:var(--card); font-size:clamp(13px,1.3vw,17px); color:var(--mut); font-weight:600; white-space:nowrap; }
  .mic.on { color:#86efac; border-color:rgba(34,197,94,.5); background:rgba(34,197,94,.12); }
  .mic.armed { color:#67e8f9; border-color:var(--cyan); background:rgba(34,211,238,.2); box-shadow:0 0 20px rgba(34,211,238,.35); }
  .ck-pill { display:inline-flex; align-items:center; gap:8px; padding:6px 13px; border-radius:999px; border:1.5px solid rgba(239,68,68,.7); background:rgba(127,29,29,.35); color:#fecaca; font-size:clamp(13px,1.3vw,17px); font-weight:800; letter-spacing:.05em; font-variant-numeric:tabular-nums; text-transform:uppercase; white-space:nowrap; }
  .ck-pill .dot { background:#ef4444; box-shadow:0 0 8px rgba(239,68,68,.75); }
  .ck-pill.on { border-color:rgba(34,197,94,.68); background:rgba(34,197,94,.16); color:#bbf7d0; }
  .ck-pill.on .dot { background:#22c55e; box-shadow:0 0 8px rgba(34,197,94,.75); }
  .dot { width:9px; height:9px; border-radius:50%; background:currentColor; }
  .clk { font-variant-numeric:tabular-nums; font-size:clamp(21px,2.2vw,30px); font-weight:700; color:var(--mut); white-space:nowrap; }
  .vtoast { display:block; max-width:100%; padding:5px 14px; border-radius:999px; font-size:clamp(13px,1.45vw,18px); font-weight:800; letter-spacing:.02em; line-height:1.15; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; background:rgba(34,197,94,.18); border:1.5px solid var(--green); color:#dcfce7; }
  .vtoast.info { background:rgba(56,189,248,.18); border-color:var(--blue); color:#e0f2fe; }
  .vtoast.warn { background:rgba(245,158,11,.18); border-color:var(--amber); color:#fef3c7; }
  .grid { flex:1; min-height:0; display:grid; grid-template-columns:minmax(0,1.28fr) minmax(0,1fr); gap:clamp(12px,1.6vw,22px); }
  .col { display:flex; flex-direction:column; gap:clamp(10px,1.4vh,16px); min-height:0; min-width:0; }
  .card { background:var(--card); border:1px solid var(--line); border-radius:18px; padding:clamp(14px,1.8vh,22px); overflow:hidden; }
  .hero { flex:1; display:flex; flex-direction:column; justify-content:space-between; min-height:0; position:relative; }
  .cur-body { min-height:0; overflow:hidden; }
  .kicker { font-size:clamp(13px,1.25vw,17px); font-weight:800; letter-spacing:.12em; color:var(--blue); text-transform:uppercase; }
  .rest { border-radius:14px; padding:12px 16px; background:rgba(56,189,248,.14); border:2px solid var(--blue); display:flex; align-items:center; justify-content:space-between; gap:14px; position:relative; overflow:hidden; flex-shrink:0; }
  .rest.over { background:rgba(34,197,94,.2); border-color:var(--green); }
  .rest.wait { background:rgba(245,158,11,.18); border-color:var(--amber); }
  .rest.hold { background:rgba(245,158,11,.18); border-color:var(--amber); }
  .rest-bar { position:absolute; left:0; top:0; bottom:0; background:rgba(255,255,255,.08); transition:width .25s linear; pointer-events:none; }
  .rest b { font-size:clamp(26px,3.6vw,48px); font-variant-numeric:tabular-nums; position:relative; }
  .rest span { font-size:clamp(15px,1.65vw,22px); font-weight:800; letter-spacing:.06em; position:relative; }
  .cur-head { display:flex; align-items:baseline; gap:14px; flex-wrap:wrap; margin-top:6px; }
  .cur-lab { font-size:clamp(22px,2.8vw,38px); font-weight:900; padding:4px 14px; border-radius:12px; background:rgba(56,189,248,.18); color:var(--blue); border:1px solid rgba(56,189,248,.4); }
  .cur-name { font-size:clamp(28px,3.8vw,52px); font-weight:800; line-height:1.1; }
  .cur-meta { font-size:clamp(16px,1.6vw,21px); color:var(--mut); margin-top:4px; }
  .target-num { font-size:clamp(46px,6.4vw,88px); font-weight:900; font-variant-numeric:tabular-nums; letter-spacing:-.02em; margin:12px 0; line-height:1.05; }
  .set-pills { display:flex; flex-wrap:wrap; gap:10px; }
  .sp { padding:8px 14px; border-radius:12px; background:var(--card2); border:1px solid var(--line); font-size:clamp(15px,1.6vw,22px); font-weight:700; color:var(--mut); font-variant-numeric:tabular-nums; }
  .sp.done { background:rgba(34,197,94,.16); border-color:rgba(34,197,94,.5); color:#bbf7d0; }
  .sp.cur { background:rgba(56,189,248,.22); border-color:var(--blue); color:#fff; box-shadow:0 0 0 2px rgba(56,189,248,.35); }

  /* Live Set Cockpit */
  .ss-stage { flex:1; min-height:0; display:flex; flex-direction:column; gap:clamp(8px,1.1vh,12px); border-left:4px solid var(--cyan); }
  .ss-head { display:flex; align-items:center; justify-content:space-between; gap:10px; flex-shrink:0; }
  .ss-pair { flex:1; min-height:0; display:flex; flex-direction:column; gap:clamp(8px,1vh,12px); overflow:hidden; }
  .st-card { background:var(--card2); border:1px solid var(--line); border-radius:14px; padding:clamp(10px,1.3vh,16px) clamp(12px,1.4vw,18px); display:flex; flex-direction:column; gap:clamp(6px,0.8vh,10px); min-height:0; overflow:hidden; }
  .st-card.single { flex:1; background:var(--card); border-radius:18px; border-left:4px solid var(--blue); padding:clamp(14px,1.8vh,22px); justify-content:space-between; }
  .st-card.active { border-color:rgba(56,189,248,.65); box-shadow:inset 0 0 0 1px rgba(56,189,248,.25); flex:1.6 1 0; }
  .st-card.partner { flex:1 1 0; opacity:.92; }
  .st-card.single.active { flex:1 1 0; box-shadow:none; border-color:var(--line); border-left:4px solid var(--blue); }
  .st-top { display:flex; align-items:center; justify-content:space-between; gap:10px; flex-shrink:0; }
  .st-title { display:flex; align-items:center; gap:10px; min-width:0; flex:1; }
  .st-lab { font-size:clamp(16px,1.75vw,24px); font-weight:900; padding:3px 11px; border-radius:9px; background:rgba(56,189,248,.18); color:var(--blue); border:1px solid rgba(56,189,248,.4); flex-shrink:0; }
  .st-card.single .st-lab { font-size:clamp(20px,2.3vw,30px); padding:4px 14px; border-radius:11px; }
  .st-card.partner .st-lab { background:var(--card); color:var(--mut); border-color:var(--line); }
  .st-name { font-size:clamp(21px,2.3vw,32px); font-weight:800; line-height:1.12; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .st-card.single .st-name { font-size:clamp(28px,3.2vw,44px); }
  .rx-pills { display:flex; align-items:center; gap:6px; flex-shrink:0; }
  .rx-pill { font-size:clamp(12px,1.25vw,17px); font-weight:800; padding:4px 10px; border-radius:8px; white-space:nowrap; }
  .rx-pill.last { background:var(--card); border:1px solid var(--line); color:var(--mut); }
  .rx-pill.reps { background:rgba(34,211,238,.14); border:1px solid rgba(34,211,238,.4); color:#67e8f9; }
  .rx-pill.rpe { background:rgba(245,158,11,.14); border:1px solid rgba(245,158,11,.4); color:#fde68a; }

  /* Fill-in-the-blank Set Slots */
  .set-rows { display:flex; flex-direction:column; gap:6px; min-height:0; overflow:hidden; flex:1; justify-content:safe center; }
  .ss-pair .st-card { padding:clamp(8px,1.05vh,13px) clamp(12px,1.4vw,18px); gap:clamp(4px,0.65vh,8px); }
  .ss-pair .set-rows { gap:4px; }
  .ss-pair .s-row { padding:4px 12px; }
  .s-hdr { display:grid; grid-template-columns:clamp(76px,7.2vw,104px) clamp(88px,8.8vw,126px) 1fr auto; align-items:center; gap:12px; padding:0 12px 2px; font-size:clamp(10px,1vw,13px); font-weight:800; letter-spacing:.08em; color:var(--mut); opacity:.75; text-transform:uppercase; }
  .st-card.single .s-hdr { padding:0 16px 2px; gap:16px; }
  .s-row { display:grid; grid-template-columns:auto 1fr auto; align-items:center; gap:12px; padding:6px 12px; border-radius:11px; background:rgba(7,11,18,.52); border:1px solid transparent; min-width:0; }
  .s-row.hasprev { grid-template-columns:clamp(76px,7.2vw,104px) clamp(88px,8.8vw,126px) 1fr auto; }
  .st-card.single .s-row { padding:9px 16px; gap:16px; }
  .s-row.active { padding:4px 12px; background:linear-gradient(90deg, rgba(56,189,248,.18) 0%, rgba(15,27,46,.95) 100%); border:1.5px solid rgba(56,189,248,.72); box-shadow:inset 5px 0 0 #38bdf8, 0 4px 16px rgba(0,0,0,.35); }
  .s-row.done { background:rgba(15,23,36,.75); border-color:rgba(34,197,94,.22); }
  .s-row.done .s-logged { color:#b8c7dc; font-weight:700; }
  .s-row.done.active .s-logged { color:#fff; font-weight:800; }
  .s-row.queued { opacity:.94; }
.s-row.hasclip { grid-template-columns:auto 1fr auto auto; }
.s-row.hasprev.hasclip { grid-template-columns:clamp(76px,7.2vw,104px) clamp(88px,8.8vw,126px) 1fr auto auto; }
.s-clip { display:block; width:clamp(88px,9.2vw,134px); aspect-ratio:16/9; border-radius:8px; flex-shrink:0; }
.s-cam-ic { width:clamp(30px,2.9vw,40px); height:clamp(24px,2.3vw,30px); border-radius:7px; border:2px solid var(--blue); background:rgba(56,189,248,.16); color:#7dd3fc; display:inline-flex; align-items:center; justify-content:center; flex-shrink:0; }
.s-cam-ic svg { width:68%; height:68%; display:block; }
.s-cam-ic.rec { border-color:var(--red); background:rgba(239,68,68,.24); color:#fca5a5; box-shadow:0 0 14px rgba(239,68,68,.75); animation:recHaloPulse 1.4s ease-in-out infinite; }
.s-cam-ic.saving { border-color:var(--amber); background:rgba(245,158,11,.22); color:#fde68a; box-shadow:0 0 12px rgba(245,158,11,.55); }
.s-cam-ic.ready { border-color:var(--blue); background:rgba(56,189,248,.18); color:#7dd3fc; box-shadow:0 0 10px rgba(56,189,248,.4); }
#clipLayer { position:fixed; left:0; top:0; width:0; height:0; z-index:30; pointer-events:none; }
.clip-el { position:fixed; box-sizing:border-box; border-radius:8px; overflow:hidden; border:3px solid var(--blue); background:#05080d; transition:border-color .18s ease, box-shadow .18s ease; }
.clip-el.rec { border-color:var(--red); box-shadow:0 0 0 2px rgba(239,68,68,.45), 0 0 18px rgba(239,68,68,.85); }
.clip-el.saving { border-color:var(--amber); box-shadow:0 0 0 2px rgba(245,158,11,.45), 0 0 18px rgba(245,158,11,.8); }
.clip-el.ready { border-color:var(--blue); box-shadow:0 0 0 2px rgba(56,189,248,.4), 0 0 16px rgba(56,189,248,.75); }
.clip-el img { width:100%; height:100%; object-fit:cover; display:block; }
  .s-tag { font-size:clamp(14px,1.35vw,19px); font-weight:800; letter-spacing:.05em; color:var(--mut); min-width:68px; font-variant-numeric:tabular-nums; white-space:nowrap; }
  .s-row.hasprev .s-tag { min-width:0; }
  .s-row.active .s-tag { color:var(--blue); font-size:clamp(15px,1.5vw,21px); font-weight:900; }
  .s-prev { font-size:clamp(14px,1.45vw,20px); font-weight:700; color:#9db1ce; font-variant-numeric:tabular-nums; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .s-row.active .s-prev { color:#cbd5e1; }
  .st-card.single .s-prev { font-size:clamp(16px,1.7vw,24px); }
  .s-slots { display:flex; align-items:center; gap:8px; flex-wrap:nowrap; min-width:0; overflow:hidden; font-variant-numeric:tabular-nums; }
  .s-x { font-size:clamp(17px,1.8vw,24px); font-weight:800; color:var(--mut); flex-shrink:0; }
  .s-row.active .s-x { font-size:clamp(21px,2.3vw,30px); color:#e2e8f0; }
  .s-logged { font-size:clamp(21px,2.3vw,32px); font-weight:800; color:#fff; white-space:nowrap; }
  .s-row.active .s-logged { font-size:clamp(24px,2.6vw,36px); }
  .st-card.single .s-logged { font-size:clamp(25px,2.8vw,38px); }
  .st-card.single .s-row.active .s-logged { font-size:clamp(28px,3.1vw,42px); }
  .s-queued { font-size:clamp(17px,1.85vw,25px); font-weight:700; color:#a8bdd8; font-style:italic; white-space:nowrap; }
  .s-queued.carry { color:#e2ecf7; font-style:normal; font-weight:800; }
  .s-queued.rx { color:#7dd3fc; font-style:normal; font-weight:800; }
  .st-card.single .s-queued { font-size:clamp(20px,2.2vw,30px); }
  .s-rpe { font-size:clamp(13px,1.35vw,18px); font-weight:800; color:#fde68a; background:rgba(245,158,11,.14); border:1px solid rgba(245,158,11,.35); padding:2px 8px; border-radius:999px; white-space:nowrap; flex-shrink:0; }
  .s-rx-drift { font-size:clamp(12px,1.2vw,16px); font-weight:700; color:rgba(125,211,252,.88); background:rgba(56,189,248,.1); border:1px solid rgba(56,189,248,.34); padding:2px 9px; border-radius:999px; white-space:nowrap; flex-shrink:1; min-width:0; overflow:hidden; text-overflow:ellipsis; }
  .slot-box { padding:4px 12px; border-radius:9px; font-size:clamp(19px,2.15vw,30px); font-weight:800; letter-spacing:.01em; line-height:1.15; white-space:nowrap; }
  .s-row.active .slot-box { padding:2px 13px; font-size:clamp(30px,3.1vw,46px); line-height:1.1; color:#ffffff; font-weight:900; font-style:normal; }
  .st-card.single .slot-box { padding:6px 16px; font-size:clamp(23px,2.6vw,36px); }
  .st-card.single .s-row.active .slot-box { padding:4px 15px; font-size:clamp(34px,3.8vw,56px); line-height:1.1; }
  .slot-box.empty { border:2px dashed rgba(56,189,248,.8); background:rgba(7,11,18,.88); color:#7dd3fc; }
  .slot-box.ghost { border:1.5px dashed rgba(148,163,184,.65); background:rgba(15,23,36,.9); color:#d6e4f4; font-weight:700; font-style:italic; }
  .s-row.active .slot-box.ghost { color:#ffffff; border-color:rgba(186,210,235,.78); }
  .slot-box.carry { border:1.5px solid rgba(226,232,240,.42); background:rgba(255,255,255,.08); color:#f8fafc; font-weight:800; }
  .slot-box.rx { border:1.5px solid rgba(56,189,248,.75); background:rgba(56,189,248,.16); color:#bae6fd; font-weight:800; }
  .slot-box.filled { border:2px solid rgba(56,189,248,.9); background:rgba(56,189,248,.18); color:#ffffff; font-weight:900; }
  .slot-box.bw { border:1px solid var(--line); background:var(--card); color:var(--mut); }
  .wb-chk { width:clamp(24px,2.3vw,30px); height:clamp(24px,2.3vw,30px); border-radius:7px; border:2px solid rgba(148,163,184,.42); background:rgba(7,11,18,.6); display:inline-flex; align-items:center; justify-content:center; font-size:clamp(15px,1.55vw,21px); font-weight:900; color:transparent; flex-shrink:0; }
  .wb-chk.active { border-color:var(--blue); background:rgba(56,189,248,.12); }
  .wb-chk.on { border-color:var(--green); background:rgba(34,197,94,.22); color:#4ade80; }
  .wb-chk.sm { width:clamp(20px,1.9vw,25px); height:clamp(20px,1.9vw,25px); border-radius:6px; font-size:clamp(13px,1.3vw,17px); }

  /* Contextual Voice Strip */
  .vbar { display:flex; align-items:center; justify-content:space-between; gap:10px; padding:7px 12px; border-radius:11px; background:rgba(7,11,18,.82); border:1px solid rgba(56,189,248,.32); flex-shrink:0; }
  .vbar.armed { border-color:var(--cyan); background:rgba(34,211,238,.15); box-shadow:0 0 18px rgba(34,211,238,.2); }
  .vbar.off { border-color:var(--line); opacity:.82; }
  .vbar-l { display:flex; align-items:center; gap:7px; font-size:clamp(12px,1.2vw,16px); font-weight:800; letter-spacing:.08em; color:#86efac; text-transform:uppercase; flex-shrink:0; }
  .vbar.armed .vbar-l { color:#67e8f9; }
  .vbar.standby .vbar-l, .vbar.off .vbar-l { color:var(--mut); }
  .vchips { display:flex; align-items:center; gap:8px; flex-wrap:nowrap; justify-content:flex-start; min-width:0; overflow:hidden; }
  .vchip { display:inline-flex; align-items:center; padding:4px 10px; border-radius:9px; background:var(--card); border:1px solid var(--line); font-size:clamp(13px,1.3vw,17px); white-space:nowrap; min-width:0; flex-shrink:1; overflow:hidden; text-overflow:ellipsis; }
  .vchip.primary { background:rgba(56,189,248,.16); border-color:rgba(56,189,248,.55); }
  .vchip b { color:#fff; font-weight:800; }

  /* On Deck Card (Straight Sets) */
  .ondeck { background:var(--card2); padding:clamp(10px,1.4vh,16px) clamp(14px,1.8vw,22px); flex-shrink:0; }
  .od-head { display:flex; align-items:center; justify-content:space-between; gap:10px; margin-bottom:6px; }
  .od-tag { font-size:clamp(12px,1.2vw,16px); font-weight:800; color:var(--mut); letter-spacing:.06em; }
  .od-items { display:flex; flex-direction:column; gap:5px; }
  .od-row { display:flex; align-items:baseline; gap:10px; font-size:clamp(15px,1.6vw,22px); }
  .od-row em { font-style:normal; font-weight:800; color:var(--blue); min-width:34px; flex-shrink:0; }
  .od-row b { flex:1 1 auto; min-width:140px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .od-row span { color:var(--mut); font-size:.84em; font-weight:600; white-space:nowrap; flex-shrink:1; overflow:hidden; text-overflow:ellipsis; }

  .hr-card { display:flex; align-items:center; justify-content:space-between; gap:16px; }
  .hr-slim { display:flex; align-items:center; justify-content:space-between; padding:10px 16px; flex-shrink:0; }
  .hr-slim-st { font-size:clamp(14px,1.45vw,19px); color:var(--mut); font-weight:700; }
  .hr-bpm { font-size:clamp(52px,6.8vw,94px); font-weight:900; line-height:1; font-variant-numeric:tabular-nums; }
  .hr-ready { padding:10px 16px; border-radius:14px; font-size:clamp(16px,1.8vw,24px); font-weight:800; letter-spacing:.04em; text-align:right; }
  .hr-ready.ready { background:rgba(34,197,94,.2); border:2px solid var(--green); color:#86efac; }
  .hr-ready.recovering { background:rgba(245,158,11,.18); border:2px solid var(--amber); color:#fde68a; }
  .hr-ready.resting { background:rgba(56,189,248,.16); border:2px solid var(--blue); color:#bae6fd; }
  .hr-ready.idle { background:var(--card2); border:1px solid var(--line); color:var(--mut); }
  .ex-list { flex:1; min-height:0; overflow:hidden; display:flex; flex-direction:column; gap:7px; }
  .ex-list.dense { gap:4px; }
  .ex-row { display:flex; align-items:center; gap:10px; padding:9px 14px; border-radius:11px; background:var(--card2); border:1px solid transparent; flex-shrink:0; }
  .ex-list.dense .ex-row { padding:6px 11px; gap:8px; }
  .ex-row.cur { border-color:var(--blue); background:rgba(56,189,248,.14); }
  .ex-row.done { opacity:.66; }
  .ex-row em { font-style:normal; font-weight:800; color:var(--blue); min-width:36px; font-size:clamp(15px,1.55vw,21px); flex-shrink:0; }
  .ex-main { flex:1; min-width:0; display:flex; flex-direction:column; gap:2px; }
  .ex-main b { font-size:clamp(17px,1.75vw,24px); font-weight:800; line-height:1.15; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .ex-list.dense .ex-main b { font-size:clamp(15px,1.5vw,20px); }
  .ex-main small { font-size:clamp(13px,1.32vw,18px); font-weight:600; color:var(--mut); line-height:1.15; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; font-variant-numeric:tabular-nums; }
  .ex-list.dense .ex-main small { font-size:clamp(12px,1.18vw,15px); }
  .ex-main small.rx-hi { color:#bae6fd; font-weight:700; }
  .ex-row.done .ex-main small { color:#86efac; opacity:.9; }
  .ex-r { display:flex; align-items:center; gap:8px; flex-shrink:0; }
  .ex-r span { font-variant-numeric:tabular-nums; font-weight:700; font-size:clamp(14px,1.45vw,20px); color:var(--mut); }
  .ex-row.done .ex-r span { color:#86efac; }
  .ex-ss { --ss:var(--amber); border-radius:12px; padding-left:4px; background:var(--card2); box-shadow:inset 4px 0 0 var(--ss), inset 0 0 0 1px rgba(245,158,11,.28); overflow:hidden; display:flex; flex-direction:column; flex-shrink:0; }
  .ex-ss.c1 { --ss:var(--cyan); box-shadow:inset 4px 0 0 var(--ss), inset 0 0 0 1px rgba(34,211,238,.28); }
  .ex-ss .ex-row { border-radius:0; background:transparent; border:0; }
  .ex-ss .ex-row + .ex-row { border-top:1px dashed rgba(148,163,184,.22); }
  .ex-ss .ex-row.cur { background:rgba(56,189,248,.16); }
  .ex-ss .ex-row em { color:var(--ss); }
  .standby-big { font-size:clamp(58px,8.2vw,116px); font-weight:900; font-variant-numeric:tabular-nums; letter-spacing:-.03em; }
  .kicker.done { color:#86efac; }
  .sb-item { padding:14px 16px; border-radius:14px; background:var(--card2); border:1px solid var(--line); }
  .sb-item.done { background:rgba(34,197,94,.11); border-color:rgba(34,197,94,.45); }
  .sb-row { display:flex; align-items:center; justify-content:space-between; gap:14px; }
  .sb-row > div { min-width:0; }
  .sb-done-pill { display:inline-flex; align-items:center; gap:6px; padding:6px 14px; border-radius:999px; background:rgba(34,197,94,.22); border:1.5px solid var(--green); color:#bbf7d0; font-size:clamp(14px,1.55vw,21px); font-weight:900; letter-spacing:.06em; white-space:nowrap; flex-shrink:0; }
  .sb-next { display:flex; align-items:center; gap:12px; padding:11px 16px; border-radius:12px; background:rgba(7,11,18,.55); border:1px solid var(--line); margin-top:auto; }
  .sb-next em { font-style:normal; font-size:clamp(12px,1.2vw,16px); font-weight:800; letter-spacing:.1em; color:var(--blue); text-transform:uppercase; flex-shrink:0; }
  .sb-next b { font-size:clamp(17px,1.8vw,24px); font-weight:800; color:var(--txt); flex:1; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .sb-next span { font-size:clamp(14px,1.45vw,19px); font-weight:700; color:var(--mut); white-space:nowrap; flex-shrink:0; }
  .sb-item b { font-size:clamp(21px,2.4vw,32px); display:block; margin-bottom:4px; }
  .sb-item span { font-size:clamp(15px,1.65vw,22px); color:var(--mut); }
  .rec-halo { position:fixed; inset:0; z-index:40; pointer-events:none; opacity:0; visibility:hidden; transition:opacity .18s ease; box-shadow:inset 0 0 0 14px rgba(255,34,34,.98), inset 0 0 72px 18px rgba(239,68,68,.78), inset 0 0 185px 38px rgba(185,28,28,.54); }
  body.cam-rec .rec-halo { opacity:1; visibility:visible; animation:recHaloPulse 1.35s ease-in-out infinite; }
  @keyframes recHaloPulse { 0%,100% { opacity:1; } 50% { opacity:.52; } }
  .rec-pill { display:inline-flex; align-items:center; gap:8px; padding:6px 13px; border-radius:999px; border:2px solid #ff4d4d; background:rgba(220,38,38,.72); color:#fff; font-size:clamp(13px,1.3vw,17px); font-weight:800; letter-spacing:.08em; text-transform:uppercase; box-shadow:0 0 26px rgba(239,68,68,.75); white-space:nowrap; }
  .rec-pill .dot { background:#ef4444; box-shadow:0 0 10px #ef4444; animation:recDotBlink 1.4s ease-in-out infinite; }
  .rec-pill.saving { border-color:rgba(245,158,11,.78); background:rgba(120,53,15,.38); color:#fde68a; box-shadow:none; }
  .rec-pill.saving .dot { background:var(--amber); box-shadow:none; animation:none; }
  @keyframes recDotBlink { 0%,100% { opacity:1; } 50% { opacity:.35; } }
  .ptt { position:fixed; right:16px; bottom:16px; border:1px solid var(--line); background:var(--card2); color:var(--txt); padding:10px 16px; border-radius:999px; font-weight:700; cursor:pointer; opacity:.85; }
  .ptt.on { background:rgba(34,211,238,.25); border-color:var(--cyan); color:#fff; }
  .stale-banner { display:none; align-items:center; justify-content:center; gap:8px; flex-shrink:0; align-self:center; max-width:100%; padding:5px 16px; border-radius:999px; background:rgba(245,158,11,.18); border:1.5px solid var(--amber); color:#fef3c7; font-size:clamp(12px,1.2vw,16px); font-weight:800; letter-spacing:.04em; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  body.stale .stale-banner { display:inline-flex; }
  body.stale .hr-bpm, body.stale .target-num, body.stale .s-logged { opacity:.55; }
  .wb-replay { position:fixed; inset:0; z-index:50; background:#030712; display:flex; flex-direction:column; }
  .wb-replay[hidden] { display:none !important; }
  .wb-replay-stage { position:relative; flex:1; min-height:0; width:100%; height:100%; display:grid; grid-template-columns:minmax(0,1fr); gap:0; background:#000; }
  .wb-replay.dual .wb-replay-stage { grid-template-columns:minmax(0,1fr) minmax(0,1fr); gap:6px; padding:6px; }
  .wb-rep-refline { position:absolute; left:6px; right:6px; height:2px; background:#facc15; box-shadow:0 0 8px rgba(250,204,21,.85), 0 1px 3px rgba(0,0,0,.9); z-index:4; pointer-events:none; }
  .wb-rep-refline[hidden] { display:none !important; }
  .wb-rep-pane { position:relative; min-width:0; min-height:0; background:#000; overflow:hidden; border-radius:0; }
  .wb-replay.dual .wb-rep-pane { border-radius:10px; border:1px solid rgba(56,189,248,.28); }
  .wb-rep-pane video { width:100%; height:100%; object-fit:contain; display:block; background:#000; }
  .wb-rep-pane-lbl { position:absolute; left:14px; bottom:14px; z-index:2; padding:5px 12px; border-radius:999px; background:rgba(7,11,18,.84); border:1px solid rgba(56,189,248,.45); color:#e0f2fe; font-size:clamp(12px,1.25vw,16px); font-weight:800; pointer-events:none; }
  .wb-rep-top { position:absolute; left:24px; right:24px; top:20px; display:flex; justify-content:space-between; align-items:flex-start; gap:16px; pointer-events:none; }
  .wb-rep-title { background:rgba(7,11,18,.84); border:1px solid rgba(56,189,248,.45); border-radius:14px; padding:10px 16px; display:flex; flex-direction:column; gap:2px; max-width:60%; }
  .wb-rep-title b { font-size:clamp(18px,2.2vw,28px); font-weight:900; color:#fff; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .wb-rep-title small { font-size:clamp(12px,1.4vw,18px); color:#93c5fd; font-weight:700; }
  .wb-rep-hud { display:flex; gap:10px; align-items:center; flex-wrap:wrap; justify-content:flex-end; }
  .wb-hud-pill { background:rgba(7,11,18,.86); border:1px solid #1e2b42; border-radius:999px; padding:8px 16px; font-weight:800; font-variant-numeric:tabular-nums; font-size:clamp(14px,1.6vw,22px); color:#fff; }
  .wb-rep-foot { position:absolute; left:24px; right:24px; bottom:20px; display:flex; justify-content:space-between; align-items:center; pointer-events:none; font-size:clamp(12px,1.3vw,17px); font-weight:700; color:#cbd5e1; text-shadow:0 1px 6px #000; }
  .wb-rep-foot span { background:rgba(7,11,18,.78); padding:6px 12px; border-radius:999px; border:1px solid rgba(255,255,255,.12); }

  /* Cardio TV HUD (Phone HUD Evolution) */
  .cw-wrap { flex:1; min-height:0; display:flex; flex-direction:column; gap:clamp(8px,1.25vh,14px); }
  .cw-tl-card { padding:clamp(9px,1.2vh,14px) clamp(14px,1.7vw,22px); flex-shrink:0; display:flex; flex-direction:column; gap:7px; }
  .cw-tl-hdr { display:flex; align-items:center; justify-content:space-between; gap:12px; font-size:clamp(12px,1.2vw,16px); font-weight:800; letter-spacing:.06em; color:var(--mut); text-transform:uppercase; font-variant-numeric:tabular-nums; }
  .cw-tl-r { display:flex; align-items:center; gap:10px; }
  .cw-ftp-chip { padding:2px 9px; border-radius:999px; background:rgba(255,255,255,.06); border:1px solid rgba(255,255,255,.14); color:#cbd5e1; font-size:.86em; }
  .cw-tl { position:relative; display:flex; align-items:flex-end; gap:2px; height:clamp(66px,10vh,102px); border-radius:10px; overflow:hidden; background:#090f18; border:1px solid rgba(255,255,255,.06); }
  .cw-tl.plain { height:24px; align-items:stretch; }
  .cw-tl.plain.with-trace { height:clamp(54px,8.2vh,82px); }
  .cw-tl-fill { display:block; height:100%; width:0; background:linear-gradient(90deg, #0284c7, #38bdf8); transition:width .25s linear; }
  .cw-tl-fill.ruck { background:linear-gradient(90deg, rgba(217,119,6,.36), rgba(245,158,11,.46)); border-right:2px solid #fbbf24; }
  .cw-ftp-chip.ruck { color:#fde68a; border-color:rgba(245,158,11,.45); background:rgba(245,158,11,.14); }
  .cw-tl-seg { opacity:.86; min-width:1px; border-radius:3px 3px 0 0; transition:opacity .2s ease; }
  .cw-tl-seg.past { opacity:.26; }
  .cw-tl-seg.cur { opacity:1; box-shadow:inset 0 0 0 2px #fff, 0 0 12px rgba(255,255,255,.28); }
  .cw-tl-ftp { position:absolute; left:0; right:0; height:0; border-top:1.5px dashed rgba(255,255,255,.32); pointer-events:none; z-index:2; }
  .cw-tl-hr-svg { position:absolute; inset:0; width:100%; height:100%; pointer-events:none; z-index:3; overflow:visible; }
  .cw-tl-head { position:absolute; top:0; bottom:0; width:3px; background:#fff; box-shadow:0 0 10px #fff, 0 0 4px #fff; transform:translateX(-1.5px); transition:left .24s linear; z-index:4; pointer-events:none; }
  .cw-grid { flex:1; min-height:0; display:grid; grid-template-columns:minmax(0,1.52fr) minmax(0,1fr); gap:clamp(10px,1.4vw,18px); }
  .cw-cockpit { display:flex; flex-direction:column; justify-content:space-between; gap:clamp(8px,1.2vh,14px); min-height:0; }
  .cw-banner { --ph:var(--blue); padding:clamp(9px,1.2vh,14px) clamp(14px,1.6vw,20px); border-radius:14px; background:rgba(15,23,36,.95); background:color-mix(in srgb, var(--ph) 17%, #0b111a); border-left:6px solid var(--ph); display:flex; align-items:baseline; gap:12px; flex-wrap:nowrap; min-width:0; flex-shrink:0; }
  .cw-ph { font-size:clamp(22px,2.5vw,34px); font-weight:900; letter-spacing:.08em; color:var(--ph); white-space:nowrap; }
  .cw-tag { font-size:clamp(14px,1.45vw,20px); font-weight:800; letter-spacing:.07em; color:var(--mut); white-space:nowrap; }
  .cw-tgt { margin-left:auto; font-size:clamp(18px,1.95vw,27px); font-weight:800; color:#fff; font-variant-numeric:tabular-nums; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .cw-cd-wrap { flex:1; text-align:center; display:flex; flex-direction:column; align-items:center; justify-content:center; gap:2px; min-height:0; }
  .cw-cd-lbl { font-size:clamp(12px,1.25vw,16px); font-weight:800; letter-spacing:.16em; color:var(--mut); text-transform:uppercase; }
  .cw-cd { font-size:clamp(60px,11.2vh,120px); font-weight:900; line-height:.96; letter-spacing:-.03em; font-variant-numeric:tabular-nums; color:#fff; }
  .cw-cd.hot { color:var(--red); animation:cwPulse .5s ease-in-out infinite alternate; }
  .cw-next { font-size:clamp(15px,1.6vw,22px); font-weight:700; color:var(--mut); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; max-width:100%; margin-top:2px; height:1.35em; min-height:1.35em; line-height:1.35; }
  .cw-next b { color:#fff; }
  @keyframes cwPulse { to { opacity:.55; } }
  .cw-pacer { display:flex; flex-direction:column; gap:10px; flex-shrink:0; }
  .cw-cue { text-align:center; font-weight:900; letter-spacing:.1em; font-size:clamp(16px,1.95vw,26px); height:1.3em; min-height:1.3em; line-height:1.3; color:var(--mut); text-transform:uppercase; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .cw-cue.ok { color:#4ade80; }
  .cw-cue.warn { color:var(--amber); }
  .cw-cue.bad { color:var(--red); animation:cwPulse .35s ease-in-out infinite alternate; }
  .cw-gauge { position:relative; height:clamp(50px,6.8vh,72px); margin:0 6px 20px; background:#141f31; border-radius:14px; border:1px solid rgba(255,255,255,.08); box-shadow:inset 0 2px 8px rgba(0,0,0,.55); }
  .cw-gauge.off { opacity:.2; }
  .cw-gauge.off .cw-g-zone, .cw-gauge.off .cw-g-hizone, .cw-gauge.off .cw-g-needle { opacity:0; }
  .cw-g-zone { position:absolute; top:0; bottom:0; background:rgba(34,197,94,.42); box-shadow:0 0 18px rgba(34,197,94,.6), inset 0 0 0 1px rgba(74,222,128,.75); border-radius:11px; transition:left .18s linear, width .18s linear; }
  .cw-gauge.ramp .cw-g-zone { background:linear-gradient(90deg, rgba(34,211,238,.25), rgba(34,197,94,.38)); box-shadow:none; }
  .cw-g-hizone { display:none; position:absolute; top:0; bottom:0; background:rgba(34,197,94,.58); box-shadow:0 0 16px rgba(34,197,94,.72); border-radius:11px; }
  .cw-gauge.ramp .cw-g-hizone { display:block; }
  .cw-g-mid { position:absolute; left:50%; top:-4px; bottom:-4px; width:2px; background:rgba(255,255,255,.28); transform:translateX(-1px); }
  .cw-gauge.ramp .cw-g-mid { display:none; }
  .cw-g-mark { display:none; position:absolute; top:-4px; bottom:-4px; width:2px; transform:translateX(-1px); pointer-events:none; z-index:2; }
  .cw-gauge.ramp .cw-g-mark { display:block; }
  .cw-g-mark.lo { background:rgba(148,163,184,.9); }
  .cw-g-mark.hi { background:#4ade80; box-shadow:0 0 8px rgba(74,222,128,.8); }
  .cw-g-mark em { position:absolute; top:calc(100% + 5px); left:50%; transform:translateX(-50%); font-style:normal; font-size:clamp(11px,1.15vw,15px); font-weight:800; line-height:1; font-variant-numeric:tabular-nums; white-space:nowrap; }
  .cw-g-mark.lo em { color:var(--mut); }
  .cw-g-mark.hi em { color:#4ade80; }
  .cw-g-needle { position:absolute; top:-8px; bottom:-8px; width:10px; border-radius:5px; background:#fff; transform:translateX(-5px); transition:left .22s linear, background-color .15s ease; box-shadow:0 0 14px rgba(255,255,255,.9), 0 0 4px #fff; z-index:3; }
  .cw-gauge[data-level='bad'] .cw-g-needle { background:var(--red); box-shadow:0 0 14px var(--red); }
  .cw-gauge[data-level='warn'] .cw-g-needle { background:var(--amber); box-shadow:0 0 12px var(--amber); }
  .cw-metrics2 { display:grid; grid-template-columns:1fr 1fr; gap:clamp(10px,1.2vw,16px); flex-shrink:0; }
  .cw-tile { background:var(--card2); border:1px solid var(--line); border-radius:14px; padding:clamp(10px,1.4vh,16px) 14px; text-align:center; display:flex; flex-direction:column; gap:2px; min-width:0; }
  .cw-tile small { font-size:clamp(11px,1.1vw,14px); font-weight:800; letter-spacing:.14em; color:var(--mut); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .cw-tile b { font-size:clamp(40px,6.4vh,72px); font-weight:900; line-height:1.02; font-variant-numeric:tabular-nums; color:#fff; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .cw-tile em { font-style:normal; font-size:clamp(13px,1.35vw,18px); font-weight:700; color:var(--mut); font-variant-numeric:tabular-nums; min-height:1.25em; line-height:1.25; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .cw-tile.w b { color:var(--blue); }
  .cw-tile.w[data-level='bad'] b { color:var(--red); }
  .cw-tile.cad[data-level='ok'] b { color:#4ade80; }
  .cw-tile.cad[data-level='warn'] b { color:var(--amber); }
  .cw-tile.cad[data-level='bad'] b { color:var(--red); }
  .cw-side { display:flex; flex-direction:column; gap:clamp(8px,1.2vh,14px); min-height:0; }
  .cw-hr { display:flex; align-items:center; justify-content:space-between; gap:14px; flex-shrink:0; }
  .cw-hr-row { display:flex; align-items:baseline; gap:12px; margin-top:2px; }
  .cw-hr-bpm { font-size:clamp(50px,7.2vh,88px); font-weight:900; line-height:.98; font-variant-numeric:tabular-nums; }
  .cw-hr-zone { font-size:clamp(15px,1.6vw,22px); font-weight:800; padding:4px 11px; border-radius:10px; background:var(--card2); border:1px solid var(--line); color:var(--txt); white-space:nowrap; }
  .cw-hr-sub { font-size:clamp(13px,1.3vw,18px); font-weight:700; color:var(--mut); margin-top:4px; min-height:1.25em; line-height:1.25; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; font-variant-numeric:tabular-nums; }
  .cw-gate { padding:8px 14px; border-radius:12px; font-size:clamp(13px,1.35vw,18px); font-weight:800; text-align:right; letter-spacing:.04em; background:rgba(245,158,11,.18); border:2px solid var(--amber); color:#fde68a; white-space:nowrap; }
  .cw-gate.ok { background:rgba(34,197,94,.2); border-color:var(--green); color:#86efac; }
  .cw-ctx { flex:1; min-height:0; display:flex; flex-direction:column; gap:8px; }
  .cw-splits { display:flex; flex-direction:column; gap:6px; flex:1; justify-content:center; min-height:0; }
  .cw-split { display:grid; grid-template-columns:auto 1fr auto; align-items:center; gap:10px; padding:clamp(6px,0.9vh,10px) 12px; border-radius:11px; background:var(--card2); border:1px solid transparent; font-variant-numeric:tabular-nums; }
  .cw-split.cur { background:rgba(56,189,248,.16); border-color:rgba(56,189,248,.65); box-shadow:inset 4px 0 0 var(--blue); }
  .cw-split.done { border-color:rgba(34,197,94,.25); }
  .cw-split.next { opacity:.58; }
  .cw-split-lbl { font-size:clamp(13px,1.35vw,18px); font-weight:900; letter-spacing:.05em; color:var(--mut); min-width:44px; }
  .cw-split.cur .cw-split-lbl { color:var(--blue); }
  .cw-split-w { font-size:clamp(18px,1.95vw,26px); font-weight:900; color:#fff; white-space:nowrap; }
  .cw-split.next .cw-split-w { font-size:clamp(14px,1.4vw,18px); color:var(--mut); font-weight:700; }
  .cw-split-r { font-size:clamp(13px,1.35vw,18px); font-weight:700; color:var(--mut); white-space:nowrap; text-align:right; }
  .cw-z2-grid { display:grid; grid-template-columns:1fr 1fr; gap:8px; flex:1; align-content:center; }
  .cw-z2-cell { background:var(--card2); border:1px solid var(--line); border-radius:12px; padding:clamp(8px,1.1vh,14px) 12px; }
  .cw-z2-cell small { display:block; font-size:clamp(11px,1.05vw,14px); font-weight:800; letter-spacing:.08em; color:var(--mut); text-transform:uppercase; }
  .cw-z2-cell b { display:block; font-size:clamp(24px,2.8vw,38px); font-weight:900; line-height:1.1; margin-top:2px; font-variant-numeric:tabular-nums; color:#fff; }
  .cw-ruck-splits { display:flex; flex-wrap:wrap; gap:6px; margin-top:8px; }
  .cw-ruck-sp { padding:5px 10px; border-radius:9px; background:rgba(245,158,11,.12); border:1px solid rgba(245,158,11,.35); font-size:clamp(12px,1.15vw,15px); font-weight:800; color:#fde68a; font-variant-numeric:tabular-nums; white-space:nowrap; }
  .cw-zones { flex-shrink:0; display:flex; flex-direction:column; gap:8px; }
  .cw-zbar { display:flex; height:14px; border-radius:999px; overflow:hidden; background:#141f31; gap:2px; }
  .cw-zbar span { display:block; height:100%; min-width:3px; transition:flex-grow .3s ease; }
  .cw-zlegs { display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:nowrap; font-size:clamp(12px,1.18vw,16px); font-weight:700; font-variant-numeric:tabular-nums; color:var(--mut); }
  .cw-zleg { display:inline-flex; align-items:center; gap:5px; white-space:nowrap; }
  .cw-zleg i { width:9px; height:9px; border-radius:50%; display:inline-block; }
  .cw-strip { flex-shrink:0; display:grid; grid-template-columns:repeat(5, 1fr); gap:10px; padding:clamp(9px,1.2vh,14px) clamp(14px,1.6vw,22px); text-align:center; }
  .cw-strip small { display:block; font-size:clamp(10.5px,1.05vw,14px); font-weight:800; letter-spacing:.12em; color:var(--mut); text-transform:uppercase; }
  .cw-strip b { display:block; font-size:clamp(21px,2.3vw,32px); font-weight:900; font-variant-numeric:tabular-nums; color:#fff; margin-top:2px; }
  @media (max-width:860px) { .grid, .cw-grid { grid-template-columns:1fr; } }
  @media (max-width:1420px) {
    .top { gap:8px; }
    .brand { gap:7px; }
    .brand b { font-size:clamp(16px,1.55vw,21px); letter-spacing:.08em; }
    .top-r { gap:6px; }
    .pill, .mic, .ck-pill, .rec-pill { font-size:clamp(11px,0.95vw,13.5px); padding:4px 9px; gap:6px; letter-spacing:.04em; }
    .clk { font-size:clamp(17px,1.6vw,22px); }
    .vtoast { font-size:clamp(11px,1vw,14px); padding:4px 10px; }
    .st-lab { font-size:clamp(14px,1.25vw,18px); padding:2px 8px; }
    .st-name { font-size:clamp(17px,1.55vw,22px); }
    .st-card.single .st-name { font-size:clamp(22px,2.2vw,32px); }
    .rx-pill { font-size:clamp(10.5px,0.92vw,13px); padding:3px 7px; }
    .vbar { gap:7px; padding:5px 9px; }
    .vbar-l { font-size:clamp(11px,0.95vw,13px); gap:5px; }
    .vchips { gap:5px; }
    .vchip { font-size:clamp(10.5px,0.92vw,13px); padding:3px 7px; }
    .cw-tl { height:clamp(54px,8.5vh,76px); }
    .cw-ph { font-size:clamp(18px,1.9vw,25px); }
    .cw-tgt { font-size:clamp(15px,1.5vw,21px); }
    .cw-cd { font-size:clamp(50px,9.5vh,92px); }
    .cw-tile b { font-size:clamp(34px,5.4vh,56px); }
    .cw-hr-bpm { font-size:clamp(42px,6.2vh,68px); }
    .cw-split-w { font-size:clamp(15px,1.55vw,21px); }
    .cw-z2-cell b { font-size:clamp(20px,2.2vw,28px); }
    .cw-strip b { font-size:clamp(18px,1.9vw,25px); }
  }
  @media (max-height:760px) {
    .wrap { gap:7px; padding:8px 16px; }
    .brand b { font-size:clamp(16px,2.7vh,22px); }
    .pill, .mic, .ck-pill, .rec-pill { font-size:clamp(11px,1.65vh,13.5px); padding:4px 9px; }
    .clk { font-size:clamp(17px,2.7vh,22px); }
    .card { padding:9px 13px; border-radius:14px; }
    .kicker { font-size:clamp(11px,1.65vh,13.5px); }
    .rest { padding:7px 12px; }
    .rest b { font-size:clamp(20px,4vh,32px); }
    .rest span { font-size:clamp(12px,2vh,15px); }
    .cur-lab { font-size:clamp(15px,2.8vh,22px); padding:2px 10px; }
    .cur-name { font-size:clamp(19px,3.8vh,30px); }
    .target-num { font-size:clamp(28px,6vh,48px); margin:4px 0; }
    .ss-stage { gap:4px; }
    .ss-pair { gap:4px; }
    .st-card { padding:7px 11px; gap:5px; border-radius:12px; }
    .ss-pair .st-card { padding:5px 10px; gap:4px; }
    .st-card.single { padding:10px 14px; }
    .st-lab { font-size:clamp(13px,2.1vh,17px); padding:2px 8px; }
    .st-name { font-size:clamp(17px,2.8vh,23px); }
    .st-card.single .st-name { font-size:clamp(21px,3.6vh,30px); }
    .rx-pill { font-size:clamp(10.5px,1.7vh,13px); padding:2px 7px; }
    .set-rows { gap:4px; }
    .ss-pair .set-rows { gap:3px; }
    .s-hdr, .s-row.hasprev { grid-template-columns:clamp(62px,6.8vw,86px) clamp(70px,8vw,104px) 1fr auto; }
    .s-row.hasprev.hasclip { grid-template-columns:clamp(62px,6.8vw,86px) clamp(70px,8vw,104px) 1fr auto auto; }
    .s-slots { gap:6px; }
    .s-row { padding:4px 10px; gap:8px; }
    .ss-pair .s-row { padding:2px 10px; }
    .s-row.active { padding:3px 10px; }
    .st-card.single .s-hdr { padding:0 12px 2px; gap:8px; }
    .st-card.single .s-row { padding:5px 12px; gap:8px; }
    .s-clip { width:clamp(72px,11vh,104px); }
    .s-cam-ic { width:26px; height:22px; border-radius:6px; border-width:1.5px; }
    .s-tag { font-size:clamp(12px,1.9vh,15px); min-width:56px; }
    .s-row.active .s-tag { font-size:clamp(13px,2.1vh,16px); }
    .s-row.active .s-x { font-size:clamp(18px,2.7vh,24px); }
    .slot-box { padding:3px 10px; font-size:clamp(15px,2.6vh,21px); border-width:1.5px; }
    .s-row.active .slot-box { padding:2px 11px; font-size:clamp(24px,4.0vh,34px); line-height:1.1; }
    .st-card.single .slot-box { padding:4px 12px; font-size:clamp(17px,3vh,25px); }
    .st-card.single .s-row.active .slot-box { padding:3px 12px; font-size:clamp(28px,4.8vh,40px); line-height:1.1; }
    .s-logged { font-size:clamp(16px,2.75vh,23px); }
    .st-card.single .s-logged { font-size:clamp(18px,3.1vh,26px); }
    .s-queued { font-size:clamp(14px,2.2vh,18px); }
    .s-rx-drift { font-size:clamp(10px,1.65vh,13px); padding:2px 7px; }
    .vbar { padding:4px 9px; gap:6px; }
    .vbar-l { font-size:clamp(10.5px,1.7vh,13px); }
    .vchip { padding:3px 7px; font-size:clamp(10.5px,1.75vh,13.5px); }
    .hr-card { padding:8px 13px; }
    .hr-slim { padding:7px 12px; }
    .hr-bpm { font-size:clamp(36px,6.8vh,56px); }
    .hr-ready { padding:7px 12px; font-size:clamp(12px,2.1vh,17px); }
    .wb-chk { width:22px; height:22px; font-size:14px; border-width:1.5px; }
    .wb-chk.sm { width:18px; height:18px; font-size:12px; }
    .ex-list { gap:4px; }
    .ex-list.dense { gap:3px; }
    .ex-row { padding:5px 10px; gap:8px; }
    .ex-list.dense .ex-row { padding:4px 9px; gap:7px; }
    .ex-row em { font-size:clamp(12.5px,2vh,15px); min-width:28px; }
    .ex-main b { font-size:clamp(13.5px,2.2vh,17px); }
    .ex-list.dense .ex-main b { font-size:clamp(13px,2.05vh,16px); }
    .ex-main small { font-size:clamp(11px,1.75vh,13.5px); }
    .ex-r span { font-size:clamp(11.5px,1.9vh,14.5px); }
    .ptt { right:12px; bottom:10px; padding:6px 11px; font-size:12px; }
    .stale-banner { padding:3px 12px; font-size:clamp(11px,1.65vh,14px); }
    .cw-wrap { gap:6px; }
    .cw-tl-card { padding:6px 12px; gap:4px; }
    .cw-tl { height:clamp(46px,7.5vh,62px); }
    .cw-tl-hdr { font-size:clamp(10.5px,1.55vh,13px); }
    .cw-grid { gap:8px; }
    .cw-cockpit { gap:6px; }
    .cw-banner { padding:6px 12px; }
    .cw-ph { font-size:clamp(16px,2.6vh,23px); }
    .cw-tag { font-size:clamp(11.5px,1.7vh,15px); }
    .cw-tgt { font-size:clamp(14px,2.1vh,19px); }
    .cw-cd-lbl { font-size:clamp(10.5px,1.5vh,13px); }
    .cw-cd { font-size:clamp(42px,9vh,74px); }
    .cw-next { font-size:clamp(12px,1.8vh,16px); }
    .cw-pacer { gap:5px; }
    .cw-cue { font-size:clamp(13px,2.1vh,18px); }
    .cw-gauge { height:44px; margin-bottom:16px; }
    .cw-tile { padding:6px 10px; }
    .cw-tile b { font-size:clamp(28px,5.2vh,44px); }
    .cw-tile em { font-size:clamp(11px,1.65vh,14px); }
    .cw-side { gap:6px; }
    .cw-hr-bpm { font-size:clamp(34px,6vh,52px); }
    .cw-hr-zone { font-size:clamp(12px,1.8vh,16px); padding:3px 8px; }
    .cw-hr-sub { font-size:clamp(11px,1.65vh,14px); }
    .cw-split { padding:4px 9px; }
    .cw-split-lbl, .cw-split-r { font-size:clamp(11px,1.65vh,14px); }
    .cw-split-w { font-size:clamp(14px,2.1vh,18px); }
    .cw-z2-cell { padding:6px 9px; }
    .cw-z2-cell b { font-size:clamp(18px,2.8vh,24px); }
    .cw-zones { gap:5px; }
    .cw-zbar { height:10px; }
    .cw-zlegs { font-size:clamp(10.5px,1.55vh,13px); }
    .cw-strip { padding:6px 12px; }
    .cw-strip small { font-size:clamp(9.5px,1.35vh,11.5px); }
    .cw-strip b { font-size:clamp(15px,2.4vh,21px); }
  }

  /* ---- Armory Music right-edge slide-over ---- */
  .mu-edge { position:fixed; top:0; right:0; width:12px; height:100dvh; z-index:45; background:transparent; }
  .mu-tab { position:fixed; top:50%; right:0; transform:translateY(-50%); z-index:46; width:30px; height:64px; border-radius:12px 0 0 12px; border:1px solid rgba(56,189,248,.4); border-right:none; background:rgba(15,23,36,.78); color:#7dd3fc; font-size:20px; cursor:pointer; display:flex; align-items:center; justify-content:center; opacity:.45; transition:opacity .18s, width .18s, background .18s; padding:0; }
  .mu-tab:hover, .mu-edge:hover + .mu-tab { opacity:.98; width:38px; background:rgba(20,31,49,.95); color:#fff; }
  .mu-backdrop { position:fixed; inset:0; z-index:60; background:rgba(3,6,12,.78); }
  .mu-panel { position:fixed; top:0; right:0; height:100dvh; width:min(860px,94vw); z-index:61; background:#0b1220; border-left:2px solid #243550; display:flex; flex-direction:column; color:var(--txt); contain:layout style paint; }
  .mu-panel[hidden], .mu-backdrop[hidden] { display:none !important; }
  .mu-hdr { display:flex; align-items:center; justify-content:space-between; gap:10px; padding:12px 16px; border-bottom:1px solid var(--line); background:var(--card); flex-shrink:0; flex-wrap:wrap; contain:layout paint; }
  .mu-hdr-l { display:flex; align-items:center; gap:8px; min-width:0; flex-wrap:wrap; }
  .mu-hdr-l b { font-size:16px; letter-spacing:.1em; white-space:nowrap; }
  .mu-hdr-r { display:flex; align-items:center; gap:8px; flex-shrink:0; }
  .mu-st { font-size:12px; font-weight:800; letter-spacing:.06em; padding:4px 10px; border-radius:999px; text-transform:uppercase; border:1px solid var(--line); color:var(--mut); background:var(--card2); white-space:nowrap; }
  .mu-st.on { color:#86efac; border-color:rgba(34,197,94,.45); background:rgba(34,197,94,.12); }
  .mu-st.idle { color:#fde68a; border-color:rgba(245,158,11,.5); background:rgba(245,158,11,.14); }
  .mu-st.off { color:#fca5a5; border-color:rgba(239,68,68,.5); background:rgba(127,29,29,.28); }
  .mu-seg { display:inline-flex; border:1px solid var(--line); border-radius:8px; overflow:hidden; background:var(--card2); }
  .mu-seg button { background:transparent; border:0; color:var(--mut); padding:4px 9px; font-size:12px; font-weight:700; cursor:pointer; white-space:nowrap; }
  .mu-seg button.act { background:rgba(56,189,248,.22); color:#e0f2fe; }
  .mu-qgrid { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:7px; }
  .mu-qcard { background:var(--card2); border:1px solid var(--line); border-radius:10px; padding:8px 9px; text-align:left; cursor:pointer; display:flex; align-items:center; gap:8px; color:var(--txt); min-width:0; }
  .mu-qcard:hover { border-color:var(--blue); background:#192840; }
  .mu-qcard:disabled { opacity:.55; cursor:default; }
  .mu-qico { font-size:20px; line-height:1; flex-shrink:0; }
  .mu-qtxt { min-width:0; display:flex; flex-direction:column; gap:2px; }
  .mu-qtxt b { font-size:13px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .mu-qtxt span { font-size:11px; color:var(--mut); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .mu-btn { background:var(--card2); color:var(--txt); border:1px solid var(--line); border-radius:10px; padding:7px 12px; font-size:13px; font-weight:700; cursor:pointer; white-space:nowrap; display:inline-flex; align-items:center; justify-content:center; gap:5px; }
  .mu-btn:hover { border-color:var(--blue); background:#192840; }
  .mu-btn:disabled { opacity:.45; cursor:default; }
  .mu-btn.pri { background:rgba(56,189,248,.18); border-color:rgba(56,189,248,.55); color:#e0f2fe; }
  .mu-btn.pri:hover { background:rgba(56,189,248,.28); }
  .mu-btn.grn { background:rgba(34,197,94,.18); border-color:rgba(34,197,94,.55); color:#dcfce7; }
  .mu-btn.dng { background:rgba(239,68,68,.15); border-color:rgba(239,68,68,.45); color:#fecaca; }
  .mu-btn.pin { border-color:rgba(245,158,11,.6); background:rgba(245,158,11,.16); color:#fde68a; }
  .mu-btn.sm { padding:5px 9px; font-size:12px; border-radius:8px; }
  .mu-err { padding:8px 16px; background:rgba(239,68,68,.16); border-bottom:1px solid rgba(239,68,68,.4); color:#fecaca; font-size:13px; font-weight:600; flex-shrink:0; }
  .mu-now { display:flex; align-items:center; gap:14px; padding:14px 16px; border-bottom:1px solid var(--line); background:linear-gradient(180deg, rgba(20,31,49,.85), rgba(11,18,32,.95)); flex-shrink:0; flex-wrap:wrap; }
  .mu-art { width:68px; height:68px; border-radius:12px; background:var(--card2); border:1px solid var(--line); object-fit:cover; flex-shrink:0; display:flex; align-items:center; justify-content:center; color:var(--mut); font-size:26px; overflow:hidden; }
  .mu-art img { width:100%; height:100%; object-fit:cover; display:block; }
  .mu-meta { flex:1; min-width:160px; display:flex; flex-direction:column; gap:5px; }
  .mu-title { font-size:17px; font-weight:800; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .mu-artist { font-size:13px; color:var(--mut); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .mu-seek-row { display:flex; align-items:center; gap:8px; font-size:12px; color:var(--mut); font-variant-numeric:tabular-nums; }
  .mu-seek { flex:1; height:8px; border-radius:999px; background:#1c2940; cursor:pointer; position:relative; overflow:hidden; }
  .mu-seek-fill { position:absolute; left:0; top:0; bottom:0; width:0%; background:var(--blue); border-radius:999px; pointer-events:none; }
  .mu-ctrl { display:flex; align-items:center; gap:6px; flex-wrap:wrap; width:100%; }
  .mu-vol { display:flex; align-items:center; gap:6px; margin-left:auto; font-size:12px; color:var(--mut); font-variant-numeric:tabular-nums; }
  .mu-vol input[type="range"] { width:100px; accent-color:var(--blue); cursor:pointer; }
  .mu-dvol { display:inline-flex; align-items:center; gap:4px; margin-left:auto; background:var(--card2); border:1px solid var(--line); border-radius:9px; padding:3px 5px; font-variant-numeric:tabular-nums; }
  .mu-dvol[hidden] { display:none !important; }
  .mu-dvol-val { min-width:30px; text-align:center; font-size:13px; font-weight:800; color:#e0f2fe; }
  .mu-dvol .mu-btn.sm { padding:3px 7px; font-size:11px; border-radius:6px; }
  .mu-kb-hint { font-size:10.5px; color:var(--mut); font-weight:600; letter-spacing:0; text-transform:none; }
  .mu-item.kb-sel { border-color:var(--blue); background:rgba(56,189,248,.16); }
  .mu-set-row { display:flex; align-items:center; justify-content:space-between; gap:10px; flex-wrap:wrap; }
  .mu-set-row label { font-size:13px; font-weight:700; color:var(--txt); display:flex; align-items:center; gap:8px; cursor:pointer; }
  .mu-sel { background:#080e1a; color:#fff; border:1px solid var(--line); border-radius:8px; padding:6px 10px; font-size:13px; font-weight:700; outline:none; }
  .mu-qedit-row { display:grid; grid-template-columns:46px 140px 1fr; gap:6px; align-items:center; }
  .mu-qedit-row input { background:#080e1a; color:#fff; border:1px solid var(--line); border-radius:7px; padding:5px 8px; font-size:12px; min-width:0; }
  .mu-ban-chip { display:inline-flex; align-items:center; gap:6px; padding:4px 9px; border-radius:999px; background:rgba(239,68,68,.14); border:1px solid rgba(239,68,68,.38); color:#fecaca; font-size:12px; font-weight:600; }
  .mu-ban-chip button { background:none; border:0; color:#fff; cursor:pointer; font-weight:800; padding:0 2px; }
  .wb-np { position:fixed; left:14px; bottom:10px; z-index:44; max-width:min(460px,55vw); display:inline-flex; align-items:center; gap:7px; padding:5px 11px; border-radius:999px; border:1px solid rgba(56,189,248,.35); background:rgba(11,18,32,.86); color:#cbd5e1; font-size:12px; font-weight:700; cursor:pointer; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .wb-np[hidden] { display:none !important; }
  .wb-np:hover { border-color:var(--blue); color:#fff; }
  .wb-np b { color:#7dd3fc; font-weight:800; }
  .wb-np span { overflow:hidden; text-overflow:ellipsis; }
  .mu-tabs { display:flex; gap:6px; padding:10px 16px; border-bottom:1px solid var(--line); flex-shrink:0; background:var(--card); }
  .mu-tab-btn { flex:1; padding:8px 10px; border-radius:10px; border:1px solid var(--line); background:var(--card2); color:var(--mut); font-size:13px; font-weight:800; cursor:pointer; white-space:nowrap; }
  .mu-tab-btn.active { background:rgba(56,189,248,.18); border-color:var(--blue); color:#fff; }
  .mu-body { flex:1; min-height:0; overflow-y:auto; -webkit-overflow-scrolling:touch; overscroll-behavior:contain; will-change:scroll-position; contain:layout paint; padding:14px 16px; display:flex; flex-direction:column; gap:12px; }
  .mu-box { background:var(--card); border:1px solid var(--line); border-radius:14px; padding:12px; display:flex; flex-direction:column; gap:10px; }
  .mu-box-lbl { font-size:11px; font-weight:800; letter-spacing:.08em; text-transform:uppercase; color:var(--blue); }
  .mu-row-in { display:flex; gap:8px; }
  .mu-in { flex:1; min-width:0; background:#080e1a; color:#fff; border:1px solid var(--line); border-radius:10px; padding:9px 12px; font-size:14px; outline:none; }
  .mu-in:focus { border-color:var(--blue); }
  .mu-list { display:flex; flex-direction:column; gap:7px; }
  .mu-item { display:flex; align-items:center; gap:10px; padding:8px 10px; border-radius:11px; background:var(--card2); border:1px solid transparent; min-width:0; contain:content; }
  .mu-item.sel { border-color:rgba(56,189,248,.65); background:rgba(56,189,248,.14); }
  .mu-ithumb { width:40px; height:40px; border-radius:7px; background:#0a101d; object-fit:cover; flex-shrink:0; display:flex; align-items:center; justify-content:center; color:var(--mut); font-size:14px; overflow:hidden; }
  .mu-ithumb img { width:100%; height:100%; object-fit:cover; display:block; }
  .mu-itxt { flex:1; min-width:0; cursor:pointer; }
  .mu-itxt b { display:block; font-size:14px; font-weight:700; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .mu-itxt span { display:block; font-size:12px; color:var(--mut); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .mu-iact { display:flex; align-items:center; gap:5px; flex-shrink:0; }
  .mu-pl-card { background:var(--card); border:1px solid var(--line); border-radius:12px; overflow:hidden; }
  .mu-pl-hdr { display:flex; align-items:center; gap:8px; padding:10px 12px; flex-wrap:wrap; }
  .mu-pl-name { flex:1; min-width:120px; cursor:pointer; }
  .mu-pl-name b { display:block; font-size:15px; font-weight:800; }
  .mu-pl-name span { display:block; font-size:12px; color:var(--mut); }
  .mu-pl-tracks { border-top:1px solid var(--line); padding:8px; display:flex; flex-direction:column; gap:5px; background:#080e1a; }
  .mu-msg { font-size:12px; font-weight:600; color:#86efac; }
  .mu-empty { font-size:13px; color:var(--mut); padding:10px 4px; text-align:center; }
  .mu-picker { display:flex; flex-wrap:wrap; gap:6px; padding:8px 10px; background:#080e1a; border:1px solid var(--line); border-radius:10px; align-items:center; }
  body.mu-solo { background:#070b12; }
  body.mu-solo #app, body.mu-solo #recHalo, body.mu-solo #clipLayer, body.mu-solo #wbReplay, body.mu-solo #ptt, body.mu-solo #wbNpPill, body.mu-solo #muEdge, body.mu-solo #muTab, body.mu-solo #muBackdrop { display:none !important; }
  body.mu-solo .mu-panel { position:fixed; inset:0; width:100vw; max-width:980px; margin:0 auto; border-left:1px solid var(--line); border-right:1px solid var(--line); }
  @media (max-width:640px) {
    .mu-panel { width:100vw; max-width:100vw; border-left:none; }
    .mu-vol { margin-left:0; width:100%; }
    .mu-vol input[type="range"] { flex:1; }
    .mu-dvol { margin-left:0; width:100%; justify-content:space-between; }
    .mu-qedit-row { grid-template-columns:40px 1fr; }
    .mu-qedit-row input:last-child { grid-column:1 / -1; }
    .wb-np { max-width:calc(100vw - 28px); left:10px; bottom:8px; }
    .mu-hdr { padding:10px 12px; }
    .mu-now { padding:10px 12px; }
    .mu-body { padding:10px 12px; }
    .mu-qgrid { grid-template-columns:repeat(2,minmax(0,1fr)); }
    .mu-tab { width:24px; height:52px; font-size:16px; }
  }
</style>
</head>
<body>
<div class="wrap" id="app">
  <div class="top"><div class="brand"><b>ARMORY FIT</b><span class="pill">Connecting…</span></div><div class="top-mid"></div><div class="top-r"><div class="clk" id="clk">--:--</div></div></div>
  <div class="stale-banner" id="staleBanner"></div>
</div>
<div class="rec-halo" id="recHalo" aria-hidden="true"></div>
<div id="clipLayer" aria-hidden="true"></div>
<div class="wb-replay" id="wbReplay" hidden>
  <div class="wb-replay-stage">
    <div class="wb-rep-pane">
      <video id="wbRepVid" playsinline muted></video>
      <div class="wb-rep-pane-lbl" id="wbRepLblA" hidden>CURRENT</div>
    </div>
    <div class="wb-rep-pane" id="wbRepPaneB" hidden>
      <video id="wbRepVidB" playsinline muted></video>
      <div class="wb-rep-pane-lbl" id="wbRepLblB">PR</div>
    </div>
    <div class="wb-rep-refline" id="wbRepRefLine" hidden></div>
  </div>
  <div class="wb-rep-top">
    <div class="wb-rep-title"><b id="wbRepT">—</b><small id="wbRepSub">—</small></div>
    <div class="wb-rep-hud" id="wbRepHud"></div>
  </div>
  <div class="wb-rep-foot"><span id="wbRepBadge">FORM REPLAY</span></div>
</div>
<button class="ptt" id="ptt" hidden type="button">🎤 Voice Relay</button>
<button class="wb-np" id="wbNpPill" hidden type="button" title="Open Music Queue"><b>♫</b><span id="wbNpTxt"></span></button>
<div class="mu-edge" id="muEdge" aria-hidden="true"></div>
<button class="mu-tab" id="muTab" type="button" title="Open Music (M or hover right edge)">♫</button>
<div class="mu-backdrop" id="muBackdrop" hidden></div>
<aside class="mu-panel" id="muPanel" hidden aria-label="Armory Music">
  <div class="mu-hdr">
    <div class="mu-hdr-l">
      <b>♫ ARMORY MUSIC</b>
      <span class="mu-seg" id="muTargetSeg" hidden><button type="button" data-mu-tgt="cube" class="act">Cube</button><button type="button" data-mu-tgt="pc">PC</button></span>
      <span class="mu-st off" id="muStatus">Offline</span>
      <button class="mu-btn sm pri" id="muLaunchBtn" type="button" hidden>Launch YouTube</button>
    </div>
    <div class="mu-hdr-r">
      <button class="mu-btn sm" id="muGearBtn" type="button" title="Music Settings">⚙</button>
    </div>
  </div>
  <div class="mu-err" id="muErr" hidden></div>
  <div class="mu-now">
    <div class="mu-art" id="muArt">♫</div>
    <div class="mu-meta">
      <div class="mu-title" id="muTitle">Nothing playing</div>
      <div class="mu-artist" id="muArtist">Search a track or pick a playlist</div>
      <div class="mu-seek-row">
        <span id="muElapsed">0:00</span>
        <div class="mu-seek" id="muSeek"><div class="mu-seek-fill" id="muSeekFill"></div></div>
        <span id="muDur">0:00</span>
      </div>
    </div>
    <div class="mu-ctrl">
      <button class="mu-btn sm" id="muPrev" type="button" title="Previous">⏮</button>
      <button class="mu-btn sm pri" id="muPlay" type="button" title="Play / Pause">▶</button>
      <button class="mu-btn sm" id="muNext" type="button" title="Next">⏭</button>
      <button class="mu-btn sm pin" id="muSkipAd" type="button" title="Skip Ad" hidden>Skip Ad</button>
      <button class="mu-btn sm" id="muLike" type="button" title="Thumbs Up (Save to Gym Bangers)">👍</button>
      <button class="mu-btn sm" id="muDislike" type="button" title="Thumbs Down (Skip &amp; Ban)">👎</button>
      <button class="mu-btn sm" id="muSimilar" type="button" title="Play 10 similar tracks">✨ Similar</button>
      <button class="mu-btn sm" id="muShuffle" type="button" title="Shuffle">🔀</button>
      <button class="mu-btn sm" id="muSaveCur" type="button" title="Save current song to playlist">+ Save</button>
      <span class="mu-dvol" id="muDenonVol" hidden>
        <button class="mu-btn sm" type="button" data-dvol="-3">−3</button>
        <button class="mu-btn sm" type="button" data-dvol="-1">−1</button>
        <span class="mu-dvol-val" id="muDenonVolVal">--</span>
        <button class="mu-btn sm" type="button" data-dvol="1">+1</button>
        <button class="mu-btn sm" type="button" data-dvol="3">+3</button>
        <button class="mu-btn sm" id="muDenonMute" type="button" title="Mute Denon">🔇</button>
      </span>
      <label class="mu-vol" id="muVolWrap">🔊 <input id="muVol" type="range" min="0" max="100" value="50"><span id="muVolVal">50</span></label>
    </div>
  </div>
  <div class="mu-picker" id="muPicker" hidden></div>
  <div class="mu-tabs">
    <button class="mu-tab-btn active" data-mu-tab="search" type="button">Search</button>
    <button class="mu-tab-btn" data-mu-tab="playlists" type="button">Playlists</button>
    <button class="mu-tab-btn" data-mu-tab="queue" id="muTabQueueBtn" type="button">Queue</button>
  </div>
  <div class="mu-body" id="muBody">
    <div id="muTabSearch">
      <div class="mu-box">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap">
          <div class="mu-box-lbl">Search YouTube</div>
          <span class="mu-kb-hint" id="muKbHint" hidden>↑↓ select · Enter play · Shift+Enter queue next</span>
        </div>
        <div class="mu-row-in">
          <input class="mu-in" id="muSearchIn" type="text" inputmode="none" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" enterkeyhint="search" placeholder="Song, artist, or Big Bootie Mix...">
          <button class="mu-btn pri" id="muSearchBtn" type="button">Search</button>
          <button class="mu-btn" id="muSearchClear" type="button" hidden>Clear</button>
        </div>
        <div class="mu-msg" id="muSearchMsg" hidden></div>
        <div class="mu-list" id="muSearchRes" hidden></div>
      </div>
      <div class="mu-box" style="margin-top:10px">
        <div class="mu-box-lbl">1-Tap Gym Mixes</div>
        <div class="mu-msg" id="muQuickMsg" hidden></div>
        <div class="mu-qgrid" id="muQuickGrid"></div>
      </div>
      <div class="mu-box" style="margin-top:10px">
        <div class="mu-box-lbl">Recently Played</div>
        <div class="mu-list" id="muRecentList"><div class="mu-empty">Nothing played yet — search above or tap a Quick Mix</div></div>
      </div>
    </div>
    <div id="muTabPlaylists" hidden>
      <div class="mu-box">
        <div class="mu-box-lbl">✨ AI Playlist Builder</div>
        <div class="mu-row-in">
          <input class="mu-in" id="muAiIn" type="text" inputmode="none" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" enterkeyhint="go" placeholder="80s rock workout, 90s hip hop...">
          <button class="mu-btn grn" id="muAiBtn" type="button">Build &amp; Play</button>
        </div>
        <div class="mu-msg" id="muAiMsg" hidden></div>
      </div>
      <div class="mu-box" style="margin-top:10px">
        <div class="mu-box-lbl">Import YouTube Playlist URL</div>
        <div class="mu-row-in">
          <input class="mu-in" id="muImportUrlIn" type="text" inputmode="none" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" enterkeyhint="go" placeholder="Paste public/unlisted YouTube playlist link...">
          <button class="mu-btn pri" id="muImportBtn" type="button">Import</button>
        </div>
        <div class="mu-msg" id="muImportMsg" hidden></div>
      </div>
      <div class="mu-box" style="margin-top:10px">
        <div class="mu-box-lbl">Create Playlist</div>
        <div class="mu-row-in">
          <input class="mu-in" id="muNewPlIn" type="text" inputmode="none" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" enterkeyhint="done" placeholder="New playlist name...">
          <button class="mu-btn pri" id="muNewPlBtn" type="button">+ Create</button>
        </div>
        <div class="mu-msg" id="muPlMsg" hidden></div>
      </div>
      <div class="mu-list" id="muPlList" style="margin-top:10px"><div class="mu-empty">No playlists yet</div></div>
    </div>
    <div id="muTabQueue" hidden>
      <div class="mu-box">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px">
          <div class="mu-box-lbl">Up Next</div>
          <button class="mu-btn sm dng" id="muClearQ" type="button">Clear</button>
        </div>
        <div class="mu-list" id="muQueueList"><div class="mu-empty">Queue is empty</div></div>
      </div>
    </div>
    <div id="muTabSettings" hidden>
      <div class="mu-box">
        <div class="mu-box-lbl">General &amp; Open Gym</div>
        <div class="mu-set-row">
          <label for="muSetOpenGym">Open Gym Auto-Music</label>
          <select class="mu-sel" id="muSetOpenGym"></select>
        </div>
        <div class="mu-set-row">
          <label for="muSetAutoHide">Sidebar Auto-Hide</label>
          <select class="mu-sel" id="muSetAutoHide">
            <option value="10">10 seconds</option>
            <option value="30">30 seconds</option>
            <option value="90">90 seconds</option>
            <option value="0">Stay Open</option>
          </select>
        </div>
        <div class="mu-set-row">
          <label><input type="checkbox" id="muSetShowTarget"> Show Cube | PC toggle in header</label>
        </div>
        <div class="mu-set-row">
          <label><input type="checkbox" id="muSetShowNp"> Show Now-Playing pill on main Wallboard</label>
        </div>
        <div class="mu-msg" id="muSetMsg" hidden></div>
      </div>
      <div class="mu-box" style="margin-top:10px">
        <div class="mu-set-row">
          <div class="mu-box-lbl">Taste Profile &amp; Speed Round</div>
          <a class="mu-btn sm pri" href="/music/taste" target="_blank" rel="noopener">⚡ Open 60s Speed Round ↗</a>
        </div>
        <div style="font-size:12px;color:var(--mut)" id="muTasteSummary">Train your AI mixes by swiping artists &amp; vibes on your phone or PC at http://192.168.1.152:8766/music/taste</div>
        <div style="display:flex;flex-wrap:wrap;gap:6px" id="muBannedList"></div>
      </div>
      <div class="mu-box" style="margin-top:10px">
        <div class="mu-set-row">
          <div class="mu-box-lbl">Customize 6 Quick Mixes</div>
          <div style="display:flex;gap:6px">
            <button class="mu-btn sm pri" id="muSaveMixesBtn" type="button">Save Mixes</button>
            <button class="mu-btn sm" id="muResetMixesBtn" type="button">Reset Defaults</button>
          </div>
        </div>
        <div class="mu-list" id="muQuickEditList"></div>
      </div>
    </div>
  </div>
</aside>
<script>
const ZCOL = ['#64748b','#8a94a3','#38bdf8','#22c55e','#f59e0b','#ff4d2e'];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const mmss = (sec) => {
  const s = Math.max(0, Math.floor(sec || 0));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
  return h ? h + ':' + String(m).padStart(2,'0') + ':' + String(r).padStart(2,'0') : m + ':' + String(r).padStart(2,'0');
};
const fmtPrec = (sec) => {
  const s = Math.max(0, Number(sec) || 0);
  const m = Math.floor(s / 60);
  return m + ':' + (s - m * 60).toFixed(2).padStart(5, '0');
};
let lastJson = '';
let lastRxMs = Date.now();
let lastState = null;
let renderedMode = '';
let cardioProfileSig = '';
let cardioEl = null;
let activeReplayKey = '';
let dismissedReplayKey = '';
let replayLoopsLeft = 0;
let replayLoading = false;
let replayT0 = 0;
let replayT1 = 0;
let replayEndBound = 0;
let replayRate = 1;
let replayDual = false;
let replayT0B = 0;
let replayT1B = 0;
let replayOffsetSec = 0;
let replayPaused = false;
let replayAnchorA = 0;
let replayAnchorB = 0;
let replayRefLinePct = null;
let activeCompareRev = -1;
let replayMeta = { camera: '', rate: 1, viewIndex: 0, viewCount: 0, label: '' };

const wbReplayEl = document.getElementById('wbReplay');
const wbRepVid = document.getElementById('wbRepVid');
const wbRepVidB = document.getElementById('wbRepVidB');
const wbRepPaneB = document.getElementById('wbRepPaneB');
const wbRepLblA = document.getElementById('wbRepLblA');
const wbRepLblB = document.getElementById('wbRepLblB');
const wbRepBadge = document.getElementById('wbRepBadge');
const wbRepRefLine = document.getElementById('wbRepRefLine');

function updateRefLine() {
  if (!wbRepRefLine) return;
  if (replayDual && replayRefLinePct != null && isFinite(replayRefLinePct)) {
    wbRepRefLine.style.top = replayRefLinePct + '%';
    wbRepRefLine.hidden = false;
  } else {
    wbRepRefLine.hidden = true;
  }
}

function clampVidTime(vid, target) {
  if (!vid) return 0;
  const dur = isFinite(vid.duration) ? vid.duration : 0;
  return dur > 0.08 ? Math.max(0, Math.min(dur - 0.04, target)) : Math.max(0, target);
}

function replayBadgeText(playNum) {
  if (replayDual && replayPaused) {
    return 'FROZEN · L ' + fmtPrec(replayAnchorA) + ' ↔ R ' + fmtPrec(replayAnchorB);
  }
  return [
    replayMeta.label || replayMeta.camera || '',
    replayMeta.viewCount > 1 && replayMeta.viewIndex > 0 ? 'VIEW ' + replayMeta.viewIndex + '/' + replayMeta.viewCount : '',
    replayMeta.rate && replayMeta.rate !== 1 ? replayMeta.rate + '× SLOW-MO' : '',
    'PLAY ' + playNum + '/2',
  ].filter(Boolean).join(' · ');
}

function closeLocalReplay() {
  replayLoading = false;
  replayDual = false;
  replayPaused = false;
  replayAnchorA = 0;
  replayAnchorB = 0;
  replayRefLinePct = null;
  activeCompareRev = -1;
  updateRefLine();
  try { wbRepVid.pause(); } catch {}
  wbRepVid.removeAttribute('src');
  try { wbRepVid.load(); } catch {}
  if (wbRepVidB) {
    try { wbRepVidB.pause(); } catch {}
    wbRepVidB.removeAttribute('src');
    try { wbRepVidB.load(); } catch {}
  }
  if (wbRepPaneB) wbRepPaneB.hidden = true;
  if (wbRepLblA) wbRepLblA.hidden = true;
  if (wbReplayEl) {
    wbReplayEl.classList.remove('dual');
    wbReplayEl.hidden = true;
  }
}

function seekReplayPaneB() {
  if (!replayDual || !wbRepVidB) return;
  const durB = isFinite(wbRepVidB.duration) ? wbRepVidB.duration : 0;
  const maxB = replayT1B > replayT0B + 0.15 ? (durB ? Math.min(replayT1B, durB) : replayT1B) : durB;
  const targetB = Math.max(replayT0B, Math.min(Math.max(0, maxB - 0.08), replayT0B + replayOffsetSec));
  if (durB > 0.1) wbRepVidB.currentTime = targetB;
  wbRepVidB.playbackRate = replayRate;
  wbRepVidB.play().catch(() => {});
}

function applyDualCompareFrame() {
  updateRefLine();
  if (!replayDual) return;
  const durA = isFinite(wbRepVid.duration) ? wbRepVid.duration : 0;
  replayEndBound = replayT1 > replayT0 + 0.15 ? (durA ? Math.min(replayT1, durA) : replayT1) : durA;
  if (replayPaused) {
    try { wbRepVid.pause(); } catch {}
    if (durA > 0.05) wbRepVid.currentTime = clampVidTime(wbRepVid, replayAnchorA);
    if (wbRepVidB) {
      try { wbRepVidB.pause(); } catch {}
      const durB = isFinite(wbRepVidB.duration) ? wbRepVidB.duration : 0;
      if (durB > 0.05) wbRepVidB.currentTime = clampVidTime(wbRepVidB, replayAnchorB);
    }
    if (wbRepBadge) wbRepBadge.textContent = replayBadgeText(1);
  } else {
    replayLoopsLeft = 2;
    if (wbRepBadge) wbRepBadge.textContent = replayBadgeText(1);
    if (durA > 0.05) wbRepVid.currentTime = clampVidTime(wbRepVid, replayT0);
    wbRepVid.playbackRate = replayRate;
    wbRepVid.play().catch(() => {});
    seekReplayPaneB();
  }
}

if (wbRepVid) {
  wbRepVid.addEventListener('loadedmetadata', () => {
    replayLoading = false;
    const dur = isFinite(wbRepVid.duration) ? wbRepVid.duration : 0;
    replayEndBound = replayT1 > replayT0 + 0.15 ? (dur ? Math.min(replayT1, dur) : replayT1) : dur;
    if (replayDual && replayPaused) {
      try { wbRepVid.pause(); } catch {}
      if (dur > 0.05) wbRepVid.currentTime = clampVidTime(wbRepVid, replayAnchorA);
      updateRefLine();
      if (wbRepBadge) wbRepBadge.textContent = replayBadgeText(1);
      if (wbRepVidB) {
        const durB = isFinite(wbRepVidB.duration) ? wbRepVidB.duration : 0;
        try { wbRepVidB.pause(); } catch {}
        if (durB > 0.05) wbRepVidB.currentTime = clampVidTime(wbRepVidB, replayAnchorB);
      }
      return;
    }
    if (replayT0 > 0 && dur > 0.2) wbRepVid.currentTime = Math.min(replayT0, dur - 0.1);
    wbRepVid.playbackRate = replayRate;
    wbRepVid.play().catch(() => {});
    seekReplayPaneB();
  });
  if (wbRepVidB) {
    wbRepVidB.addEventListener('loadedmetadata', () => {
      if (!replayDual) return;
      if (replayPaused) {
        try { wbRepVidB.pause(); } catch {}
        const durB = isFinite(wbRepVidB.duration) ? wbRepVidB.duration : 0;
        if (durB > 0.05) wbRepVidB.currentTime = clampVidTime(wbRepVidB, replayAnchorB);
      } else {
        seekReplayPaneB();
      }
    });
  }
  const advanceReplayLoop = (fromEnded) => {
    if (!activeReplayKey || wbReplayEl.hidden || replayLoading || replayPaused) return;
    if (!fromEnded && !(replayEndBound > 0 && wbRepVid.currentTime >= replayEndBound - 0.05)) return;
    replayLoopsLeft--;
    if (replayLoopsLeft > 0) {
      wbRepVid.currentTime = replayT0;
      wbRepVid.playbackRate = replayRate;
      wbRepVid.play().catch(() => {});
      seekReplayPaneB();
      if (wbRepBadge) wbRepBadge.textContent = replayBadgeText(2);
    } else {
      dismissedReplayKey = activeReplayKey;
      closeLocalReplay();
    }
  };
  wbRepVid.addEventListener('timeupdate', () => advanceReplayLoop(false));
  wbRepVid.addEventListener('ended', () => advanceReplayLoop(true));
}

function syncReplay(st, hr, hrColor) {
  const rep = st.replay;
  const hud = document.getElementById('wbRepHud');
  if (hud) {
    const pills = [];
    if (st.lift && st.lift.rest && st.lift.rest.active) {
      pills.push('<span class="wb-hud-pill" style="border-color:' + (st.lift.rest.over ? 'var(--green)' : 'var(--blue)') + ';color:' + (st.lift.rest.over ? '#86efac' : '#7dd3fc') + '">' + (st.lift.rest.over ? 'GO +' : 'REST ') + mmss(Math.abs(st.lift.rest.remainingSec)) + '</span>');
    }
    if (st.lift) {
      pills.push('<span class="wb-hud-pill" style="border-color:rgba(56,189,248,.45);color:#7dd3fc">SINCE LAST ' + (st.lift.sinceLastSetSec != null ? mmss(st.lift.sinceLastSetSec) : '--:--') + '</span>');
    }
    pills.push('<span class="wb-hud-pill" style="color:' + hrColor + '">' + (hr.fresh && hr.bpm ? '♥ ' + hr.bpm + ' BPM' : 'NO HR') + '</span>');
    hud.innerHTML = pills.join('');
  }
  if (!rep || !rep.url) {
    if (activeReplayKey || (wbReplayEl && !wbReplayEl.hidden)) closeLocalReplay();
    activeReplayKey = '';
    dismissedReplayKey = '';
    return;
  }
  const key = String(rep.id || '') + ':' + String(rep.startedAtMs || 0);
  if (key === dismissedReplayKey) return;
  const cmp = rep.compare && rep.compare.url ? rep.compare : null;
  if (key !== activeReplayKey) {
    activeReplayKey = key;
    replayLoading = true;
    replayLoopsLeft = 2;
    replayT0 = Math.max(0, Number(rep.trimStartSec) || 0);
    replayT1 = Number(rep.trimEndSec) || 0;
    replayEndBound = 0;
    replayRate = Number(rep.rate) || 1;
    replayDual = !!cmp;
    replayT0B = cmp ? Math.max(0, Number(cmp.trimStartSec) || 0) : 0;
    replayT1B = cmp ? (Number(cmp.trimEndSec) || 0) : 0;
    replayOffsetSec = cmp ? (Number(cmp.offsetSec) || 0) : 0;
    replayPaused = !!(cmp && cmp.paused);
    replayAnchorA = cmp && cmp.anchorA != null ? Number(cmp.anchorA) : replayT0;
    replayAnchorB = cmp && cmp.anchorB != null ? Number(cmp.anchorB) : replayT0B;
    replayRefLinePct = cmp && cmp.refLinePct != null ? Number(cmp.refLinePct) : null;
    activeCompareRev = cmp ? Number(cmp.rev || 0) : -1;
    replayMeta = {
      camera: rep.camera || '',
      rate: replayRate,
      viewIndex: Number(rep.viewIndex) || 0,
      viewCount: Number(rep.viewCount) || 0,
      label: cmp ? 'SIDE-BY-SIDE COMPARE' : '',
    };
    const tEl = document.getElementById('wbRepT');
    const sEl = document.getElementById('wbRepSub');
    if (tEl) tEl.textContent = rep.title || 'Form Replay';
    if (sEl) sEl.textContent = rep.subtitle || '';
    if (wbRepBadge) wbRepBadge.textContent = replayBadgeText(1);
    updateRefLine();
    if (wbReplayEl) {
      wbReplayEl.classList.toggle('dual', replayDual);
      wbReplayEl.hidden = false;
    }
    if (wbRepLblA) {
      wbRepLblA.textContent = cmp ? (rep.subtitle || rep.camera || 'CURRENT') : 'CURRENT';
      wbRepLblA.hidden = !cmp;
    }
    if (wbRepPaneB && wbRepLblB && wbRepVidB) {
      if (cmp) {
        wbRepPaneB.hidden = false;
        wbRepLblB.textContent = [cmp.title, cmp.subtitle].filter(Boolean).join(' · ') || 'PR';
        try { wbRepVidB.pause(); } catch {}
        wbRepVidB.playbackRate = replayRate;
        wbRepVidB.defaultPlaybackRate = replayRate;
        wbRepVidB.src = cmp.url;
        try { wbRepVidB.load(); } catch {}
      } else {
        wbRepPaneB.hidden = true;
        try { wbRepVidB.pause(); } catch {}
        wbRepVidB.removeAttribute('src');
        try { wbRepVidB.load(); } catch {}
      }
    }
    try { wbRepVid.pause(); } catch {}
    wbRepVid.playbackRate = replayRate;
    wbRepVid.defaultPlaybackRate = replayRate;
    wbRepVid.src = rep.url;
    try { wbRepVid.load(); } catch {}
  } else if (cmp && Number(cmp.rev || 0) !== activeCompareRev) {
    replayDual = true;
    replayT0 = Math.max(0, Number(rep.trimStartSec) || 0);
    replayT1 = Number(rep.trimEndSec) || 0;
    replayRate = Number(rep.rate) || 1;
    replayT0B = Math.max(0, Number(cmp.trimStartSec) || 0);
    replayT1B = Number(cmp.trimEndSec) || 0;
    replayOffsetSec = Number(cmp.offsetSec) || 0;
    replayPaused = !!cmp.paused;
    replayAnchorA = cmp.anchorA != null ? Number(cmp.anchorA) : replayT0;
    replayAnchorB = cmp.anchorB != null ? Number(cmp.anchorB) : replayT0B;
    replayRefLinePct = cmp.refLinePct != null ? Number(cmp.refLinePct) : null;
    activeCompareRev = Number(cmp.rev || 0);
    replayMeta.rate = replayRate;
    const sEl = document.getElementById('wbRepSub');
    if (sEl) sEl.textContent = rep.subtitle || '';
    if (wbRepLblA) wbRepLblA.textContent = rep.subtitle || rep.camera || 'CURRENT';
    if (wbRepLblB) wbRepLblB.textContent = [cmp.title, cmp.subtitle].filter(Boolean).join(' · ') || 'PR';
    applyDualCompareFrame();
  }
}

function markFresh() {
  lastRxMs = Date.now();
  document.body.classList.remove('stale');
}

const clipLayer = document.getElementById('clipLayer');
const clipEls = new Map();
function clickerPillInfo(ck) {
  if (!ck) return null;
  const timeoutSec = Math.max(60, Number(ck.timeoutSec) || 600);
  const lastSeen = Number(ck.lastSeenMs) || 0;
  const connected = ck.connected === false ? false : (lastSeen > 0 ? (Date.now() - lastSeen) < timeoutSec * 1000 : !!ck.connected);
  const batt = ck.battPct != null && isFinite(Number(ck.battPct)) ? Math.round(Number(ck.battPct)) : null;
  const label = connected && batt != null ? ('CLICKER · ' + batt + '%') : 'CLICKER';
  return { connected, label };
}
function fixStreamCamUrl(raw, cam) {
  if (!raw) return '';
  if (raw.indexOf('camera=&') >= 0 || /camera=$/.test(raw)) {
    return raw.replace('camera=', 'camera=' + encodeURIComponent(cam || ''));
  }
  return raw;
}
function deriveClipThumbUrl(rawUrl) {
  if (!rawUrl) return '';
  const idx = rawUrl.indexOf('/clips/');
  if (idx < 0) return '';
  const prefix = rawUrl.slice(0, idx);
  const lanUrl = rawUrl.slice(idx).split('?')[0];
  return prefix + '/api/clip/thumb?lanUrl=' + encodeURIComponent(lanUrl) + '&w=360';
}
function deriveSnapUrl(rawLiveUrl, cam, stamp) {
  if (!rawLiveUrl) return '';
  const idx = rawLiveUrl.indexOf('/api/');
  const prefix = idx >= 0 ? rawLiveUrl.slice(0, idx) : '';
  return prefix + '/api/snapshot?camera=' + encodeURIComponent(cam || '') + '&t=' + (stamp || Date.now());
}
function freezeImgToDataUrl(img) {
  try {
    if (!img || !img.naturalWidth || !img.naturalHeight) return '';
    const c = document.createElement('canvas');
    c.width = img.naturalWidth;
    c.height = img.naturalHeight;
    const ctx = c.getContext('2d');
    if (!ctx) return '';
    ctx.drawImage(img, 0, 0);
    return c.toDataURL('image/jpeg', 0.85);
  } catch {
    return '';
  }
}
function clipPlaceholder(c) {
  const key = c.setId ? ('set|' + c.setId) : ('cam|' + (c.camera || '') + '|' + (c.url || c.thumbUrl || c.liveUrl || ''));
  const live = fixStreamCamUrl(c.liveUrl || '', c.camera || '');
  const freeze = c.freezeUrl || (c.state === 'saving' ? deriveSnapUrl(live, c.camera || '', 0) : '');
  const thumb = c.thumbUrl || deriveClipThumbUrl(c.url || '');
  return '<span class="s-clip" data-ck="' + esc(key) + '" data-st="' + esc(c.state) + '" data-live="' + esc(live) + '" data-freeze="' + esc(freeze) + '" data-thumb="' + esc(thumb) + '" data-cam="' + esc(c.camera || '') + '"></span>';
}
function clipIconHtml(c) {
  const st = c.state === 'rec' ? 'rec' : c.state === 'saving' ? 'saving' : 'ready';
  const lbl = st === 'rec' ? 'Recording' : st === 'saving' ? 'Saving clip' : 'Clip saved';
  return '<span class="s-cam-ic ' + st + '" aria-label="' + lbl + '"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z"/><circle cx="12" cy="13" r="3.5"/></svg></span>';
}
function syncClips() {
  if (!clipLayer) return;
  const seen = new Set();
  const dup = {};
  document.querySelectorAll('#app .s-clip[data-ck]').forEach((ph) => {
    const baseKey = ph.getAttribute('data-ck');
    dup[baseKey] = (dup[baseKey] || 0) + 1;
    const key = baseKey + '#' + dup[baseKey];
    const st = ph.getAttribute('data-st') || 'ready';
    const cam = ph.getAttribute('data-cam') || '';
    const liveSrc = ph.getAttribute('data-live') || '';
    const freezeSrc = ph.getAttribute('data-freeze') || '';
    const thumbSrc = ph.getAttribute('data-thumb') || '';
    const r = ph.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) return;
    seen.add(key);
    let el = clipEls.get(key);
    let img = el ? el.querySelector('img') : null;
    if (!el) {
      el = document.createElement('div');
      img = document.createElement('img');
      img.alt = '';
      img.decoding = 'async';
      if ((location.protocol === 'http:' || location.protocol === 'https:') && location.origin !== 'null') {
        img.crossOrigin = 'anonymous';
      }
      el.appendChild(img);
      clipLayer.appendChild(el);
      clipEls.set(key, el);
    }
    const prevSt = el.getAttribute('data-prev-st') || '';
    if (st === 'rec') {
      if (liveSrc && el.getAttribute('data-src-applied') !== ('rec:' + liveSrc)) {
        img.src = liveSrc;
        el.setAttribute('data-src-applied', 'rec:' + liveSrc);
      }
    } else if (st === 'saving') {
      if (prevSt !== 'saving') {
        const frozen = prevSt === 'rec' ? freezeImgToDataUrl(img) : '';
        if (frozen) {
          img.src = frozen;
          el.setAttribute('data-src-applied', 'saving:frozen');
        } else {
          const snap = freezeSrc || deriveSnapUrl(liveSrc, cam, Date.now());
          if (snap) {
            img.src = snap;
            el.setAttribute('data-src-applied', 'saving:' + snap);
          }
        }
      }
    } else {
      if (thumbSrc && el.getAttribute('data-src-applied') !== ('ready:' + thumbSrc)) {
        const hadImage = !!(img.getAttribute('src') && img.naturalWidth > 0);
        if (hadImage) {
          const targetEl = el;
          const targetImg = img;
          const expectedTag = 'ready:' + thumbSrc;
          targetEl.setAttribute('data-src-applied', expectedTag);
          const pre = new Image();
          if ((location.protocol === 'http:' || location.protocol === 'https:') && location.origin !== 'null') {
            pre.crossOrigin = 'anonymous';
          }
          pre.onload = () => {
            if (targetEl.getAttribute('data-src-applied') === expectedTag) targetImg.src = thumbSrc;
          };
          pre.src = thumbSrc;
        } else {
          img.src = thumbSrc;
          el.setAttribute('data-src-applied', 'ready:' + thumbSrc);
        }
      }
    }
    el.setAttribute('data-prev-st', st);
    el.className = 'clip-el ' + st;
    el.style.left = r.left + 'px'; el.style.top = r.top + 'px';
    el.style.width = r.width + 'px'; el.style.height = r.height + 'px';
  });
  clipEls.forEach((el, key) => {
    if (!seen.has(key)) {
      const img = el.querySelector('img');
      if (img) { img.removeAttribute('src'); img.src = ''; }
      el.remove();
      clipEls.delete(key);
    }
  });
}
window.addEventListener('resize', () => { syncClips(); });
function mountCardioShell(app) {
  app.innerHTML = '<div class="top">'
    + '<div class="brand"><b>ARMORY FIT</b><span class="pill cardio" id="cwModePill">LIVE · CARDIO</span></div>'
    + '<div class="top-mid"></div>'
    + '<div class="top-r"><span id="cwBadges" style="display:contents"></span><div class="clk" id="cwClk">--:--</div></div>'
    + '</div>'
    + '<div class="stale-banner" id="staleBanner"></div>'
    + '<div class="cw-wrap">'
    + '<section class="card cw-tl-card" id="cwTlCard" hidden>'
    + '<div class="cw-tl-hdr"><span id="cwOvL"></span><div class="cw-tl-r"><span id="cwOvR"></span><span class="cw-ftp-chip" id="cwFtpChip" hidden></span></div></div>'
    + '<div class="cw-tl" id="cwTl">'
    + '<div id="cwTlBars" style="display:contents"></div>'
    + '<span class="cw-tl-ftp" id="cwTlFtp" hidden></span>'
    + '<svg class="cw-tl-hr-svg" id="cwTlHrSvg" viewBox="0 0 1000 100" preserveAspectRatio="none" hidden>'
    + '<polyline id="cwTlHrGlow" fill="none" stroke="rgba(255,59,107,.32)" stroke-width="7" vector-effect="non-scaling-stroke" stroke-linecap="round" stroke-linejoin="round" points=""/>'
    + '<polyline id="cwTlHrLine" fill="none" stroke="#ff3b6b" stroke-width="3" vector-effect="non-scaling-stroke" stroke-linecap="round" stroke-linejoin="round" points=""/>'
    + '</svg>'
    + '<span class="cw-tl-head" id="cwTlHead" hidden></span>'
    + '<span class="cw-tl-fill" id="cwTlFill" hidden></span>'
    + '</div></section>'
    + '<div class="cw-grid">'
    + '<section class="card cw-cockpit">'
    + '<div class="cw-banner" id="cwBanner"><span class="cw-ph" id="cwPh">WORK</span><span class="cw-tag" id="cwTag"></span><span class="cw-tgt" id="cwTgt"></span></div>'
    + '<div class="cw-cd-wrap"><small class="cw-cd-lbl" id="cwCdLbl">TIME</small><div class="cw-cd" id="cwCd">0:00</div><div class="cw-next" id="cwNext"></div></div>'
    + '<div class="cw-pacer" id="cwPacer">'
    + '<div class="cw-cue" id="cwCue"></div>'
    + '<div class="cw-gauge" id="cwGauge">'
    + '<span class="cw-g-zone" id="cwGZone"></span>'
    + '<span class="cw-g-hizone" id="cwGHiZone"></span>'
    + '<span class="cw-g-mid"></span>'
    + '<span class="cw-g-mark lo" id="cwGLo"><em id="cwGLoLbl"></em></span>'
    + '<span class="cw-g-mark hi" id="cwGHi"><em id="cwGHiLbl"></em></span>'
    + '<span class="cw-g-needle" id="cwGNeedle"></span>'
    + '</div></div>'
    + '<div class="cw-metrics2" id="cwMetrics2">'
    + '<div class="cw-tile w" id="cwTileW"><small id="cwWLbl">POWER</small><b id="cwW">0</b><em id="cwWSub">watts</em></div>'
    + '<div class="cw-tile cad" id="cwTileCad"><small id="cwCadLbl">CADENCE</small><b id="cwCad">0</b><em id="cwCadSub">rpm</em></div>'
    + '</div></section>'
    + '<div class="cw-side">'
    + '<section class="card cw-hr"><div><div class="kicker">HEART RATE</div>'
    + '<div class="cw-hr-row"><span class="cw-hr-bpm" id="cwHr">--</span><span class="cw-hr-zone" id="cwHrZone">NO STRAP</span></div>'
    + '<div class="cw-hr-sub" id="cwHrSub"></div></div>'
    + '<div class="cw-gate" id="cwGateBadge" hidden></div></section>'
    + '<section class="card cw-ctx" id="cwCtx" hidden><div class="kicker" id="cwCtxKicker">INTERVAL SPLITS</div><div id="cwCtxBody" style="flex:1;min-height:0;display:flex;flex-direction:column"></div></section>'
    + '<section class="card cw-zones" id="cwZones" hidden><div class="kicker">HEART RATE ZONES</div>'
    + '<div class="cw-zbar" id="cwZBar"><span id="cwZb1" style="background:' + ZCOL[1] + '"></span><span id="cwZb2" style="background:' + ZCOL[2] + '"></span><span id="cwZb3" style="background:' + ZCOL[3] + '"></span><span id="cwZb4" style="background:' + ZCOL[4] + '"></span><span id="cwZb5" style="background:' + ZCOL[5] + '"></span></div>'
    + '<div class="cw-zlegs" id="cwZLegs"></div></section>'
    + '</div></div>'
    + '<section class="card cw-strip">'
    + '<div><small id="cwSL1">ELAPSED</small><b id="cwSV1">0:00</b></div>'
    + '<div><small id="cwSL2">LEFT</small><b id="cwSV2">0:00</b></div>'
    + '<div><small id="cwSL3">AVG W</small><b id="cwSV3">0</b></div>'
    + '<div><small id="cwSL4">KCAL</small><b id="cwSV4">0</b></div>'
    + '<div><small id="cwSL5">Z5 BANK</small><b id="cwSV5">0:00</b></div>'
    + '</section></div>';
  const q = (id) => document.getElementById(id);
  cardioEl = {
    modePill: q('cwModePill'), badges: q('cwBadges'), clk: q('cwClk'),
    tlCard: q('cwTlCard'), ovL: q('cwOvL'), ovR: q('cwOvR'), ftpChip: q('cwFtpChip'),
    tl: q('cwTl'), tlBars: q('cwTlBars'), tlFtp: q('cwTlFtp'), tlHrSvg: q('cwTlHrSvg'),
    tlHrGlow: q('cwTlHrGlow'), tlHrLine: q('cwTlHrLine'), tlHead: q('cwTlHead'), tlFill: q('cwTlFill'),
    banner: q('cwBanner'), ph: q('cwPh'), tag: q('cwTag'), tgt: q('cwTgt'),
    cdLbl: q('cwCdLbl'), cd: q('cwCd'), next: q('cwNext'),
    pacer: q('cwPacer'), cue: q('cwCue'), gauge: q('cwGauge'),
    gZone: q('cwGZone'), gHiZone: q('cwGHiZone'), gLo: q('cwGLo'), gLoLbl: q('cwGLoLbl'),
    gHi: q('cwGHi'), gHiLbl: q('cwGHiLbl'), gNeedle: q('cwGNeedle'),
    metrics2: q('cwMetrics2'), tileW: q('cwTileW'), wLbl: q('cwWLbl'), w: q('cwW'), wSub: q('cwWSub'),
    tileCad: q('cwTileCad'), cadLbl: q('cwCadLbl'), cad: q('cwCad'), cadSub: q('cwCadSub'),
    hr: q('cwHr'), hrZone: q('cwHrZone'), hrSub: q('cwHrSub'), gateBadge: q('cwGateBadge'),
    ctx: q('cwCtx'), ctxKicker: q('cwCtxKicker'), ctxBody: q('cwCtxBody'),
    zones: q('cwZones'), zBar: [q('cwZb1'), q('cwZb2'), q('cwZb3'), q('cwZb4'), q('cwZb5')], zLegs: q('cwZLegs'),
    sL: [q('cwSL1'), q('cwSL2'), q('cwSL3'), q('cwSL4'), q('cwSL5')],
    sV: [q('cwSV1'), q('cwSV2'), q('cwSV3'), q('cwSV4'), q('cwSV5')],
  };
}

function patchCardioDom(st, nowStr, badgesHtml, hr, hrColor) {
  const k = st.cardio;
  const c = cardioEl;
  if (!k || !c) return;
  const phaseToneColors = { work:'#ff4d2e', float:'#22d3ee', rest:'#64748b', cool:'#14b8a6', warm:'#f59e0b', done:'#64748b' };
  const phCol = k.phaseColor || phaseToneColors[k.phaseTone] || '#38bdf8';

  const rk = k.ruck || null;
  if (rk) {
    c.modePill.className = k.paused ? 'pill' : 'pill ruck';
    c.modePill.textContent = (k.paused ? 'PAUSED' : 'LIVE')
      + (rk.mode === 'indoor' ? ' · INDOOR RUCK' : ' · OUTDOOR RUCK')
      + (rk.packLb > 0 ? ' · ' + rk.packLb + ' LB' : '');
  } else {
    c.modePill.className = k.paused ? 'pill' : 'pill cardio';
    c.modePill.textContent = (k.paused ? 'PAUSED' : 'LIVE') + (k.zone ? ' · ' + k.zone : '') + ' · ' + (k.title || 'CARDIO');
  }
  c.badges.innerHTML = badgesHtml;
  c.clk.textContent = nowStr;

  const prof = k.profile;
  const segs = prof && Array.isArray(prof.segs) ? prof.segs : [];
  const hasTrace = !!(prof && Array.isArray(prof.hrTrace) && prof.hrTrace.length >= 2);
  const showTl = !!(rk || (prof && (segs.length > 0 || prof.plainFillPct != null || hasTrace)));
  c.tlCard.hidden = !showTl;
  if (showTl) {
    c.ovL.textContent = k.overviewLeft || '';
    c.ovR.textContent = k.overviewRight || mmss(k.elapsedSec);
    if (rk) {
      c.ftpChip.hidden = false;
      c.ftpChip.className = 'cw-ftp-chip ruck';
      c.ftpChip.textContent = rk.packLb > 0
        ? (rk.packLb + ' LB' + (rk.bwPct ? ' · ' + rk.bwPct + '% BW' : ''))
        : 'BODYWEIGHT';
    } else if (prof && prof.ftpW && segs.length > 0) {
      c.ftpChip.hidden = false;
      c.ftpChip.className = 'cw-ftp-chip';
      c.ftpChip.textContent = 'FTP ' + prof.ftpW + 'W';
    } else {
      c.ftpChip.hidden = true;
      c.ftpChip.className = 'cw-ftp-chip';
    }
    if (segs.length > 0 && prof) {
      c.tl.className = 'cw-tl';
      c.tlFill.hidden = true;
      c.tlFill.className = 'cw-tl-fill';
      c.tlHead.hidden = false;
      c.tlFtp.hidden = false;
      c.tlFtp.style.bottom = (prof.ftpLinePct ?? 66.67) + '%';
      const sig = segs.map((g) => g.sec + ':' + g.h + ':' + g.color).join('|');
      if (sig !== cardioProfileSig) {
        cardioProfileSig = sig;
        c.tlBars.innerHTML = segs.map((g) =>
          '<span class="cw-tl-seg" style="flex:' + g.sec + ' 1 0;height:' + (g.h * 100).toFixed(1) + '%;background:' + esc(g.color) + '"></span>'
        ).join('');
      }
      const curIdx = Number(prof.curIndex);
      const barNodes = c.tlBars.children;
      for (let i = 0; i < barNodes.length; i++) {
        const el = barNodes[i];
        el.classList.toggle('past', i < curIdx);
        el.classList.toggle('cur', i === curIdx);
      }
      c.tlHead.style.left = Math.min(100, Math.max(0, Number(prof.headPct) || 0)) + '%';
    } else if ((prof && prof.plainFillPct != null) || rk) {
      cardioProfileSig = '';
      c.tlBars.innerHTML = '';
      c.tl.className = 'cw-tl plain' + (hasTrace ? ' with-trace' : '');
      c.tlFtp.hidden = true;
      c.tlHead.hidden = true;
      c.tlFill.hidden = false;
      c.tlFill.className = 'cw-tl-fill' + (rk ? ' ruck' : '');
      const pctFill = prof && prof.plainFillPct != null ? Number(prof.plainFillPct) : (rk && rk.goalPct != null ? Number(rk.goalPct) : 0);
      c.tlFill.style.width = Math.min(100, Math.max(0, pctFill || 0)) + '%';
    } else {
      cardioProfileSig = '';
      c.tlBars.innerHTML = '';
      c.tl.className = 'cw-tl';
      c.tlFtp.hidden = true;
      c.tlHead.hidden = true;
      c.tlFill.hidden = true;
      c.tlFill.className = 'cw-tl-fill';
    }
    if (hasTrace && prof && prof.hrTrace) {
      const hrMin = Number(prof.hrMin ?? 80);
      const hrSpan = Math.max(20, Number(prof.hrMax ?? 185) - hrMin);
      const ptsStr = prof.hrTrace.map((pt) => {
        const x = Math.min(1000, Math.max(0, Number(pt[0]) * 10)).toFixed(1);
        const y = Math.min(96, Math.max(4, 96 - ((Number(pt[1]) - hrMin) / hrSpan) * 90)).toFixed(1);
        return x + ',' + y;
      }).join(' ');
      c.tlHrSvg.removeAttribute('hidden');
      c.tlHrGlow.setAttribute('points', ptsStr);
      c.tlHrLine.setAttribute('points', ptsStr);
    } else {
      c.tlHrSvg.setAttribute('hidden', '');
    }
  }

  c.banner.style.setProperty('--ph', phCol);
  c.ph.textContent = k.phase || 'CARDIO';
  c.tag.textContent = k.repText || '';
  c.tag.hidden = !k.repText;
  c.tgt.textContent = k.targetText || '';

  c.cdLbl.textContent = k.countdownLabel || (k.equipment === 'hr' ? 'ELAPSED' : 'TIME');
  c.cd.textContent = k.countdownText || '0:00';
  c.cd.classList.toggle('hot', !!k.countdownHot);
  const isHrOnly = k.equipment === 'hr' && !rk;
  const isTread = k.equipment === 'treadmill';
  c.next.hidden = false;
  if (k.nextText) {
    c.next.innerHTML = k.nextText.indexOf('NEXT: ') === 0
      ? 'NEXT: <b>' + esc(k.nextText.slice(6)) + '</b>'
      : esc(k.nextText);
  } else {
    c.next.textContent = '\u00a0';
  }

  const g = k.gauge;
  const cueTxt = (k.cueText || '').trim();
  const showGauge = !!(g && !g.off);
  c.pacer.hidden = isHrOnly;
  c.cue.hidden = false;
  c.cue.textContent = cueTxt || '\u00a0';
  c.cue.className = 'cw-cue ' + (k.cueLevel || 'idle');
  if (showGauge && g) {
    c.gauge.classList.remove('off');
    c.gauge.classList.toggle('ramp', !!g.ramp);
    c.gauge.setAttribute('data-level', k.cueLevel || 'idle');
    c.gZone.style.left = g.zoneLeftPct + '%';
    c.gZone.style.width = g.zoneWidthPct + '%';
    c.gNeedle.style.left = g.needlePct + '%';
    if (g.ramp && g.loMarkPct != null && g.hiMarkPct != null) {
      c.gHiZone.style.left = g.hiZoneLeftPct + '%';
      c.gHiZone.style.width = g.hiZoneWidthPct + '%';
      c.gLo.style.left = g.loMarkPct + '%';
      c.gLoLbl.textContent = g.loLabel || '';
      c.gHi.style.left = g.hiMarkPct + '%';
      c.gHiLbl.textContent = g.hiLabel || '';
    }
  } else {
    c.gauge.classList.add('off');
    c.gauge.classList.remove('ramp');
    c.gauge.setAttribute('data-level', 'idle');
    c.gZone.style.width = '0%';
    c.gHiZone.style.width = '0%';
    c.gNeedle.style.left = '50%';
  }

  c.metrics2.hidden = isHrOnly;
  if (!isHrOnly) {
    if (rk && rk.mode === 'outdoor') {
      c.wLbl.textContent = 'PACE /MI';
      c.w.textContent = rk.avgPaceText || '--:--';
      c.wSub.textContent = k.powerSub || '/mi avg';
      c.tileW.setAttribute('data-level', k.cueLevel || 'idle');
      c.cadLbl.textContent = 'DISTANCE';
      c.cad.textContent = (k.distMi ?? 0).toFixed(2);
      c.cadSub.textContent = k.cadSub || 'miles';
      c.tileCad.setAttribute('data-level', 'idle');
    } else if (isTread) {
      c.wLbl.textContent = rk ? 'BELT SPEED' : 'SPEED';
      c.w.textContent = Number(k.speedMph || 0).toFixed(1);
      c.wSub.textContent = k.powerSub || 'mph';
      c.tileW.setAttribute('data-level', k.cueLevel || 'idle');
      c.cadLbl.textContent = 'INCLINE';
      c.cad.textContent = Number(k.inclinePct || 0).toFixed(1) + '%';
      c.cadSub.textContent = k.cadSub || 'grade';
      c.tileCad.setAttribute('data-level', rk && rk.targetInclinePct != null && Math.abs(Number(k.inclinePct || 0) - rk.targetInclinePct) >= 0.5 ? 'warn' : 'idle');
    } else {
      c.wLbl.textContent = 'POWER';
      c.w.textContent = String(Math.round(k.watts || 0));
      c.wSub.textContent = k.powerSub || (k.targetWatts ? 'target ' + k.targetWatts + ' W' : 'watts');
      c.tileW.setAttribute('data-level', k.cueLevel === 'bad' ? 'bad' : 'idle');
      c.cadLbl.textContent = 'CADENCE';
      c.cad.textContent = String(Math.round(k.rpm || 0));
      c.cadSub.textContent = k.cadSub || (k.targetRpm ? 'target ' + Math.round(k.targetRpm) + ' rpm' : 'rpm');
      c.tileCad.setAttribute('data-level', k.cueLevel || 'idle');
    }
  }

  const hasLiveHr = !!(hr.fresh && hr.bpm);
  c.hr.textContent = hasLiveHr ? String(hr.bpm) : '--';
  c.hr.style.color = hrColor;
  if (hasLiveHr) {
    c.hrZone.textContent = 'Z' + hr.zone + ' · ' + hr.pctMax + '%';
    c.hrZone.style.color = hrColor;
    c.hrZone.style.borderColor = hrColor;
  } else {
    c.hrZone.textContent = 'NO STRAP';
    c.hrZone.style.color = 'var(--mut)';
    c.hrZone.style.borderColor = 'var(--line)';
  }
  const hrMetaBits = [k.avgHr ? 'Avg ' + k.avgHr : '', k.maxHr ? 'Max ' + k.maxHr + ' bpm' : ''].filter(Boolean);
  c.hrSub.textContent = hrMetaBits.length ? hrMetaBits.join(' · ') : (hasLiveHr ? 'Polar H10 Live' : '');
  if (k.hrGateLimit != null) {
    c.gateBadge.hidden = false;
    const recovered = hasLiveHr && hr.bpm <= k.hrGateLimit;
    c.gateBadge.className = 'cw-gate' + (recovered ? ' ok' : '');
    c.gateBadge.textContent = recovered ? 'RECOVERED ≤ ' + k.hrGateLimit : 'TARGET ≤ ' + k.hrGateLimit + ' BPM';
  } else {
    c.gateBadge.hidden = true;
  }

  if (rk) {
    c.ctx.hidden = false;
    c.ctxKicker.textContent = 'RUCK COACH';
    const packVal = rk.packLb > 0 ? (rk.packLb + ' lb' + (rk.bwPct ? ' · ' + rk.bwPct + '% BW' : '')) : 'No pack';
    const z2Val = rk.z2Pct != null ? (rk.z2Pct + '%') : '--';
    const fourthLbl = rk.hrDriftPct != null ? 'AEROBIC DRIFT' : rk.vertRateFtHr > 0 ? 'CLIMB RATE' : 'AVG PACE';
    const fourthVal = rk.hrDriftPct != null
      ? ((rk.hrDriftPct > 0 ? '+' : '') + rk.hrDriftPct.toFixed(1) + '%')
      : rk.vertRateFtHr > 0
        ? (rk.vertRateFtHr + ' ft/h')
        : (rk.avgPaceText || '--:--');
    const splitsRow = Array.isArray(rk.splits) && rk.splits.length > 0
      ? '<div class="cw-ruck-splits">' + rk.splits.slice(-4).map((sp) =>
          '<span class="cw-ruck-sp">M' + esc(sp.mile) + ' · ' + esc(sp.paceText)
          + (sp.avgInc != null ? ' · ' + sp.avgInc.toFixed(1) + '%' : '')
          + (sp.avgHr ? ' · ' + sp.avgHr + 'bpm' : '')
          + '</span>'
        ).join('') + '</div>'
      : '';
    c.ctxBody.innerHTML = '<div class="cw-z2-grid">'
      + '<div class="cw-z2-cell"><small>PACK LOAD</small><b>' + esc(packVal) + '</b></div>'
      + '<div class="cw-z2-cell"><small>VERT GAIN</small><b>+' + Math.round(rk.vertGainFt || 0) + ' ft</b></div>'
      + '<div class="cw-z2-cell"><small>IN Z2 HR</small><b>' + esc(z2Val) + '</b></div>'
      + '<div class="cw-z2-cell"><small>' + fourthLbl + '</small><b>' + esc(fourthVal) + '</b></div>'
      + '</div>' + splitsRow;
  } else if (Array.isArray(k.repSplits) && k.repSplits.length > 0) {
    c.ctx.hidden = false;
    c.ctxKicker.textContent = 'INTERVAL SPLITS';
    c.ctxBody.innerHTML = '<div class="cw-splits">' + k.repSplits.map((sp) => {
      const right = [sp.peakHr ? sp.peakHr + ' bpm' : '', sp.sub || ''].filter(Boolean).join(' · ');
      return '<div class="cw-split ' + esc(sp.state) + '"><span class="cw-split-lbl">' + esc(sp.label) + '</span>'
        + '<span class="cw-split-w">' + (sp.avgW != null ? esc(sp.avgW) + ' W' : '--') + '</span>'
        + '<span class="cw-split-r">' + esc(right) + '</span></div>';
    }).join('') + '</div>';
  } else if (k.z2Stats) {
    c.ctx.hidden = false;
    c.ctxKicker.textContent = 'AEROBIC BASE';
    const z2 = k.z2Stats;
    const driftTxt = z2.driftPct != null ? ((z2.driftPct > 0 ? '+' : '') + z2.driftPct.toFixed(1) + '%') : '< 10m';
    c.ctxBody.innerHTML = '<div class="cw-z2-grid">'
      + '<div class="cw-z2-cell"><small>IN Z2 POWER</small><b>' + (z2.inZonePct != null ? z2.inZonePct + '%' : '--') + '</b></div>'
      + '<div class="cw-z2-cell"><small>% FTP</small><b>' + (z2.ftpPct != null ? z2.ftpPct + '%' : '--') + '</b></div>'
      + '<div class="cw-z2-cell"><small>EFFICIENCY</small><b>' + (z2.ef != null ? z2.ef.toFixed(2) : '--') + '</b></div>'
      + '<div class="cw-z2-cell"><small>AEROBIC DRIFT</small><b>' + esc(driftTxt) + '</b></div>'
      + '</div>';
  } else {
    c.ctx.hidden = true;
    c.ctxBody.innerHTML = '';
  }

  const zs = Array.isArray(k.hrZones) ? k.hrZones : null;
  const zTot = zs ? zs.reduce((a, b) => a + b, 0) : 0;
  if (zs && zTot > 0) {
    c.zones.hidden = false;
    const legs = [];
    for (let i = 0; i < 5; i++) {
      const sec = Math.max(0, Number(zs[i]) || 0);
      const segEl = c.zBar[i];
      if (sec > 0) {
        segEl.style.display = 'block';
        segEl.style.flexGrow = String(sec);
      } else {
        segEl.style.display = 'none';
      }
      legs.push('<span class="cw-zleg"><i style="background:' + ZCOL[i + 1] + '"></i>Z' + (i + 1) + ' ' + mmss(sec) + '</span>');
    }
    c.zLegs.innerHTML = legs.join('');
  } else {
    c.zones.hidden = true;
  }

  if (rk) {
    c.sL[0].textContent = 'DIST MI'; c.sV[0].textContent = (k.distMi ?? 0).toFixed(2);
    c.sL[1].textContent = 'VERT FT'; c.sV[1].textContent = '+' + Math.round(rk.vertGainFt || 0);
    c.sL[2].textContent = 'AVG PACE'; c.sV[2].textContent = rk.avgPaceText || '--:--';
    c.sL[3].textContent = 'KCAL'; c.sV[3].textContent = String(Math.round(k.kcal || 0));
    c.sL[4].textContent = k.remainingSec != null ? 'LEFT' : 'ELAPSED';
    c.sV[4].textContent = k.remainingSec != null ? mmss(k.remainingSec) : mmss(k.elapsedSec);
  } else if (isHrOnly) {
    const z45 = zs ? ((zs[3] || 0) + (zs[4] || 0)) : 0;
    c.sL[0].textContent = 'ELAPSED'; c.sV[0].textContent = mmss(k.elapsedSec);
    c.sL[1].textContent = 'AVG HR'; c.sV[1].textContent = k.avgHr ? String(k.avgHr) : '--';
    c.sL[2].textContent = 'MAX HR'; c.sV[2].textContent = k.maxHr ? String(k.maxHr) : '--';
    c.sL[3].textContent = 'DIST MI'; c.sV[3].textContent = (k.distMi ?? 0).toFixed(2);
    c.sL[4].textContent = 'Z4+Z5 HR'; c.sV[4].textContent = mmss(z45);
  } else if (isTread) {
    c.sL[0].textContent = 'ELAPSED'; c.sV[0].textContent = mmss(k.elapsedSec);
    c.sL[1].textContent = k.remainingSec != null ? 'LEFT' : 'PACE /MI';
    c.sV[1].textContent = k.remainingSec != null ? mmss(k.remainingSec) : (k.paceText || '--:--');
    c.sL[2].textContent = 'AVG MPH'; c.sV[2].textContent = Number(k.avgMph || 0).toFixed(1);
    c.sL[3].textContent = 'KCAL'; c.sV[3].textContent = String(Math.round(k.kcal || 0));
    c.sL[4].textContent = k.zone === 'Z5' ? 'Z5 BANK' : 'DIST MI';
    c.sV[4].textContent = k.zone === 'Z5' ? mmss(k.z5Sec || 0) : (k.distMi ?? 0).toFixed(2);
  } else {
    c.sL[0].textContent = 'ELAPSED'; c.sV[0].textContent = mmss(k.elapsedSec);
    c.sL[1].textContent = k.remainingSec != null ? 'LEFT' : 'MAX W';
    c.sV[1].textContent = k.remainingSec != null ? mmss(k.remainingSec) : String(k.maxW ?? 0);
    c.sL[2].textContent = 'AVG W'; c.sV[2].textContent = String(k.avgW ?? Math.round(k.watts || 0));
    c.sL[3].textContent = 'KCAL'; c.sV[3].textContent = String(Math.round(k.kcal || 0));
    c.sL[4].textContent = k.zone === 'Z5' ? 'Z5 BANK' : 'DIST MI';
    c.sV[4].textContent = k.zone === 'Z5' ? mmss(k.z5Sec || 0) : (k.distMi ?? 0).toFixed(2);
  }
}

function formatVoiceBannerText(raw, wakeWord) {
  const txt = String(raw || '');
  const m = /^(Didn[’']t catch\\s+[“"])(.+?)([”"])$/i.exec(txt);
  if (!m) return txt;
  const inner = m[2].trim();
  const wakes = [];
  [wakeWord, 'hey jarvis', 'hey pixel', 'armory'].forEach((w) => {
    const clean = String(w || '').trim().toLowerCase();
    if (clean && wakes.indexOf(clean) === -1) wakes.push(clean);
  });
  let cur = inner;
  for (let pass = 0; pass < 2; pass++) {
    let stripped = false;
    for (let i = 0; i < wakes.length; i++) {
      const escW = wakes[i].replace(/[.*+?^\${}()|[\\]\\\\]/g, '\\\\$&').replace(/\\s+/g, '\\\\s+');
      const re = new RegExp('^(?:(?:hey|ok|okay)\\\\s+)?' + escW + '\\\\b[,.:;\\\\s\\\\u2014\\\\u2013-]*', 'i');
      if (re.test(cur)) {
        cur = cur.replace(re, '').trim();
        stripped = true;
        break;
      }
    }
    if (!stripped) break;
  }
  return m[1] + (cur || inner) + m[3];
}

function render(st) {
  if (!st) return;
  if (st.htmlVersion && window.__WB_HTML_VER && st.htmlVersion !== window.__WB_HTML_VER) {
    try { location.reload(); } catch {}
    return;
  }
  lastState = st;
  markFresh();
  const app = document.getElementById('app');
  const nowStr = new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', hour12: true });
  const modePill = st.mode === 'lift' && st.lift
    ? '<span class="pill live">' + (st.lift.paused ? 'PAUSED · ' + mmss(st.lift.elapsedSec) : st.lift.started ? 'LIVE · LIFT · ' + mmss(st.lift.elapsedSec) : 'READY · LIFT') + '</span>'
    : st.mode === 'cardio'
      ? '<span class="pill cardio">LIVE · CARDIO</span>'
      : '<span class="pill">STANDBY' + (st.standby?.weekLabel ? ' · ' + esc(st.standby.weekLabel) : '') + '</span>';
  const sincePill = st.mode === 'lift' && st.lift
    ? '<span class="pill since">SINCE LAST SET ' + (st.lift.sinceLastSetSec != null ? mmss(st.lift.sinceLastSetSec) : '--:--') + '</span>'
    : '';

  const v = st.voice || {};
  const micCls = v.armed ? 'mic armed' : v.listening ? 'mic on' : 'mic';
  const micLbl = v.armed ? 'LISTENING…' : v.listening ? '“' + esc((v.wakeWord || 'armory').toUpperCase()) + ' …”' : 'MIC OFF';
  const micBadge = st.mode === 'lift' ? '<div class="' + micCls + '"><i class="dot"></i><span>' + micLbl + '</span></div>' : '';
  const cam = st.camera || {};
  const isCamRec = !!cam.recording;
  const isCamSaving = !!cam.saving;
  document.body.classList.toggle('cam-rec', isCamRec);
  const camList = Array.isArray(cam.cameras) ? cam.cameras.filter(Boolean) : [];
  let recBadge = '';
  if (isCamRec) {
    const camTxt = cam.guest
      ? (camList.length ? 'GUEST REC · ' + camList.join(' + ') : 'GUEST REC')
      : (camList.length > 1 ? 'REC · ' + camList.length + ' CAMS' : camList.length === 1 ? 'REC · ' + camList[0] : 'REC');
    recBadge = '<div class="rec-pill"><i class="dot"></i><span>' + esc(camTxt) + '</span></div>';
  } else if (isCamSaving) {
    recBadge = '<div class="rec-pill saving"><i class="dot"></i><span>' + (cam.guest ? 'SAVING GUEST…' : 'SAVING CLIP…') + '</span></div>';
  }
  const ckInfo = clickerPillInfo(st.clicker);
  const clickerBadge = ckInfo
    ? '<div class="ck-pill' + (ckInfo.connected ? ' on' : '') + '" id="ckPill"><i class="dot"></i><span>' + esc(ckInfo.label) + '</span></div>'
    : '';
  const banner = st.mode === 'lift' && v.banner ? '<div class="vtoast ' + esc(v.banner.kind) + '">' + esc(formatVoiceBannerText(v.banner.text, v.wakeWord)) + '</div>' : '';

  const hr = st.hr || {};
  const hrColor = ZCOL[hr.zone || 0] || '#fff';
  const readyMap = {
    ready: ['ready', 'READY FOR SET', '≤ ' + (hr.readyLimitBpm || 130) + ' BPM' + (hr.drop60 ? ' · ↓' + hr.drop60 + ' / 60s' : '')],
    recovering: ['recovering', 'RECOVERING', 'TARGET ≤ ' + (hr.readyLimitBpm || 130) + ' BPM'],
    resting: ['resting', 'RESTING', 'Z' + (hr.zone || 1) + ' · ' + (hr.pctMax || 0) + '% MAX'],
    idle: ['idle', 'NO STRAP', '']
  };
  const rm = readyMap[hr.readiness || 'idle'];
  const hrHtml = '<section class="card hr-card"><div><div class="kicker">POLAR H10 HEARTRATE</div><div class="hr-bpm" style="color:' + hrColor + '">' + (hr.fresh && hr.bpm ? hr.bpm : '--') + '</div>' + (hr.fresh && hr.bpm ? '<div class="cur-meta">Zone ' + hr.zone + ' · ' + hr.pctMax + '% HRmax</div>' : '') + '</div><div class="hr-ready ' + rm[0] + '"><div>' + rm[1] + '</div>' + (rm[2] ? '<div style="font-size:.7em;opacity:.85;margin-top:4px">' + rm[2] + '</div>' : '') + '</div></section>';
  syncReplay(st, hr, hrColor);

  if (st.mode === 'cardio' && st.cardio) {
    if (renderedMode !== 'cardio') {
      renderedMode = 'cardio';
      cardioProfileSig = '';
      mountCardioShell(app);
      syncClips();
    }
    patchCardioDom(st, nowStr, recBadge + clickerBadge, hr, hrColor);
    return;
  }
  renderedMode = st.mode || '';
  cardioProfileSig = '';
  cardioEl = null;

  const clipStyle = st.clipStyle === 'preview' ? 'preview' : 'icon';
  const renderSetRow = (slot, exType, showPrev) => {
    const html = renderSetRowBase(slot, exType, showPrev);
    if (!slot.clip) return html;
    const chkIdx = html.lastIndexOf('<span class="wb-chk');
    if (chkIdx < 0) return html;
    const badge = clipStyle === 'preview' ? clipPlaceholder(slot.clip) : clipIconHtml(slot.clip);
    return (html.slice(0, chkIdx) + badge + html.slice(chkIdx)).replace('class="s-row ', 'class="s-row hasclip ');
  };
  const renderSetRowBase = (slot, exType, showPrev) => {
    const tagTxt = slot.kind === 'w' ? 'W' : 'SET ' + slot.label;
    const prevCls = showPrev ? ' hasprev' : '';
    const prevCell = showPrev ? '<span class="s-prev' + (slot.prevText ? '' : ' empty') + '">' + esc(slot.prevText || '') + '</span>' : '';
    if (slot.state === 'done') {
      const valTxt = exType === 'time'
        ? (slot.weightVal && slot.weightVal !== 'HOLD' ? slot.repsVal + ' @ ' + slot.weightVal : slot.repsVal)
        : slot.weightVal + ' × ' + slot.repsVal;
      return '<div class="s-row' + prevCls + ' done' + (slot.targeted ? ' active' : '') + '"><span class="s-tag">' + (slot.targeted ? '▶ ' : '') + esc(tagTxt) + '</span>'
        + prevCell
        + '<div class="s-slots"><span class="s-logged">' + esc(valTxt) + '</span>'
        + (slot.rpeText ? '<span class="s-rpe">' + esc(slot.rpeText) + '</span>' : '')
        + '</div><span class="wb-chk on">✓</span></div>';
    }
    if (slot.state === 'queued') {
      const qTxt = exType === 'time'
        ? (slot.repsVal || slot.repsPlaceholder)
        : exType === 'bodyweight'
          ? (slot.repsVal ? slot.weightVal + ' × ' + slot.repsVal : slot.weightVal)
          : ((slot.weightVal && slot.repsVal) ? slot.weightVal + ' × ' + slot.repsVal : '—');
      const qSrcCls = slot.valueSource === 'rx' ? ' rx' : slot.valueSource === 'carry' ? ' carry' : '';
      return '<div class="s-row' + prevCls + ' queued"><span class="s-tag">' + esc(tagTxt) + '</span>'
        + prevCell
        + '<div class="s-slots"><span class="s-queued' + qSrcCls + '">' + esc(qTxt) + '</span>'
        + (slot.rpeText ? '<span class="s-rpe">' + esc(slot.rpeText) + '</span>' : '')
        + '</div><span class="wb-chk"></span></div>';
    }
    const clsForSrc = (src, hasVal) => !hasVal ? 'empty' : src === 'rx' ? 'rx' : src === 'carry' ? 'carry' : src === 'prev' ? 'ghost' : 'filled';
    const wSrc = slot.wSource || slot.valueSource;
    const rSrc = slot.rSource || slot.valueSource;
    const stripSlotUnit = (s) => String(s || '').replace(/[ ]*(?:lbs?|kg|reps?)$/i, '').trim();
    const showWeightBox = exType !== 'time' || !!slot.weightVal;
    let wCls = 'slot-box ';
    if (exType === 'bodyweight' && !slot.isGhost && slot.weightVal === 'BW') wCls += 'bw';
    else wCls += clsForSrc(wSrc, !!slot.weightVal);
    const wTxt = stripSlotUnit(slot.weightVal || slot.weightPlaceholder);
    const rCls = 'slot-box ' + clsForSrc(rSrc, !!slot.repsVal);
    const rTxt = stripSlotUnit(slot.repsVal || slot.repsPlaceholder);
    const slotsHtml = (showWeightBox ? '<span class="' + wCls + '">' + esc(wTxt) + '</span><span class="s-x">×</span>' : '')
      + '<span class="' + rCls + '">' + esc(rTxt) + '</span>'
      + (slot.rpeText ? '<span class="s-rpe">' + esc(slot.rpeText) + '</span>' : '')
      + (slot.rxDriftText ? '<span class="s-rx-drift">' + esc(slot.rxDriftText) + '</span>' : '');
    return '<div class="s-row' + prevCls + ' active"><span class="s-tag">▶ ' + esc(tagTxt) + '</span>'
      + prevCell
      + '<div class="s-slots">' + slotsHtml + '</div>'
      + '<span class="wb-chk active"></span></div>';
  };

  const renderVoiceBar = (vh) => '<div class="vbar ' + esc(vh.micState) + '">'
    + '<div class="vbar-l"><i class="dot"></i><span>' + esc(vh.headline || 'SAY') + '</span></div>'
    + '<div class="vchips">' + vh.chips.map((ch) => '<span class="vchip' + (ch.primary ? ' primary' : '') + '"><b>' + esc(ch.say) + '</b></span>').join('') + '</div></div>';

  const renderStation = (stCard, isSingle) => {
    const cls = 'st-card' + (isSingle ? ' card single' : '') + (stCard.isActive ? ' active' : ' partner');
    const showPrev = stCard.sets.some((s) => s.hasPrev);
    const hdrHtml = showPrev
      ? '<div class="s-hdr"><span>SET</span><span>PREV</span><span>' + (stCard.exType === 'time' ? 'HOLD' : 'LOAD × REPS') + '</span><span></span></div>'
      : '';
    return '<section class="' + cls + '">'
      + '<div class="st-top"><div class="st-title"><span class="st-lab">' + esc(stCard.label) + '</span><span class="st-name">' + esc(stCard.exName) + '</span></div>'
      + '<div class="rx-pills">'
      + '<span class="rx-pill reps">' + esc(stCard.repTarget) + '</span>'
      + (stCard.rpeTarget ? '<span class="rx-pill rpe">' + esc(stCard.rpeTarget) + '</span>' : '') + '</div></div>'
      + '<div class="set-rows cur-body">' + hdrHtml + stCard.sets.map((s) => renderSetRow(s, stCard.exType, showPrev)).join('') + '</div>'
      + (stCard.isActive && stCard.voiceHint ? renderVoiceBar(stCard.voiceHint) : '')
      + '</section>';
  };

  const renderOnDeck = (od) => '<section class="card ondeck"><div class="od-head"><div class="kicker">ON DECK NEXT</div>'
    + '<span class="od-tag">' + (od.isSuperset ? 'SUPERSET PAIR · ' : '') + esc(od.label) + '</span></div>'
    + '<div class="od-items">' + od.items.map((it) => '<div class="od-row"><em>' + esc(it.label) + '</em><b>' + esc(it.exName) + '</b><span>'
      + [it.sets + '× ' + esc(it.repTarget), it.rpeTarget ? esc(it.rpeTarget) : '', it.lastText ? 'Last ' + esc(it.lastText) : ''].filter(Boolean).join(' · ')
      + '</span></div>').join('')
    + '</div></section>';

  const renderExRow = (e) => '<div class="ex-row' + (e.isCurrent ? ' cur' : '') + (e.isDone ? ' done' : '') + '">'
    + '<em>' + esc(e.label) + '</em>'
    + '<div class="ex-main"><b>' + esc(e.name) + '</b>' + (e.subText ? '<small class="' + (e.isPrescribedLoad && !e.isDone ? 'rx-hi' : '') + '">' + esc(e.subText) + '</small>' : '') + '</div>'
    + '<div class="ex-r"><span>' + e.doneSets + '/' + e.totalSets + '</span><span class="wb-chk sm' + (e.isDone ? ' on' : (e.isCurrent ? ' active' : '')) + '">' + (e.isDone ? '✓' : '') + '</span></div>'
    + '</div>';

  let main = '';
  if (st.mode === 'lift' && st.lift) {
    const l = st.lift;
    let timerBanner = '';
    if (l.hold && l.hold.active) {
      const pct = Math.min(100, Math.max(0, 100 - (l.hold.remainingSec / Math.max(1, l.hold.totalSec)) * 100));
      timerBanner = '<div class="rest hold"><div class="rest-bar" style="width:' + pct + '%"></div><span>HOLD · ' + esc(l.hold.label) + '</span><b>' + l.hold.remainingSec + 's</b></div>';
    } else if (l.rest && l.rest.active) {
      const pct = Math.min(100, Math.max(0, 100 - (l.rest.remainingSec / Math.max(1, l.rest.totalSec)) * 100));
      const tStr = l.rest.over ? 'GO +' + mmss(-l.rest.remainingSec) : mmss(l.rest.remainingSec);
      const restingHrHigh = l.rest.over && hr.fresh && hr.bpm > (hr.readyLimitBpm || 130);
      const restCls = l.rest.over ? (restingHrHigh ? 'rest wait' : 'rest over') : 'rest';
      const restTitle = l.rest.over
        ? (restingHrHigh ? 'TIMER UP · CATCH BREATH (HR ' + hr.bpm + ' → ≤' + (hr.readyLimitBpm || 130) + ')' : 'GO WHEN READY · REST COMPLETE')
        : 'REST TIMER';
      timerBanner = '<div class="' + restCls + '"><div class="rest-bar" style="width:' + pct + '%"></div><span>' + restTitle + (l.rest.label ? ' · ' + esc(l.rest.label) : '') + '</span><b>' + tStr + '</b></div>';
    }

    let leftStage = '';
    const sg = l.stage;
    if (!sg) {
      leftStage = '<section class="card hero"><div class="cur-body" style="margin:auto 0"><div class="kicker">' + esc(l.title) + '</div><div class="cur-name" style="margin-top:8px">All ' + l.setsTotal + ' Sets Complete</div></div></section>';
    } else if (sg.kind === 'superset') {
      leftStage = '<section class="card ss-stage"><div class="ss-head"><div class="kicker">' + esc(sg.kicker) + '</div></div>'
        + '<div class="ss-pair">' + sg.stations.map((sc) => renderStation(sc, false)).join('') + '</div></section>';
    } else {
      leftStage = renderStation(sg.stations[0], true) + (sg.onDeck ? renderOnDeck(sg.onDeck) : '');
    }

    let exRows = '';
    const exArr = l.exercises || [];
    for (let i = 0; i < exArr.length; ) {
      const g = exArr[i].ssGroup;
      if (g == null) {
        exRows += renderExRow(exArr[i]);
        i++;
      } else {
        let j = i;
        while (j + 1 < exArr.length && exArr[j + 1].ssGroup === g) j++;
        let inner = '';
        for (let k = i; k <= j; k++) inner += renderExRow(exArr[k]);
        exRows += '<div class="ex-ss' + (g % 2 ? ' c1' : '') + '">' + inner + '</div>';
        i = j + 1;
      }
    }

    const liftHrHtml = (hr.fresh && hr.bpm)
      ? hrHtml
      : '<section class="card hr-slim"><div class="kicker">POLAR H10</div><span class="hr-slim-st">Not connected</span></section>';

    main = '<div class="grid"><div class="col">' + timerBanner + leftStage + '</div>'
      + '<div class="col">' + liftHrHtml + '<section class="card" style="flex:1;min-height:0;display:flex;flex-direction:column;gap:10px"><div class="kicker">' + esc(l.title) + ' · ' + l.setsDone + '/' + l.setsTotal + ' SETS' + (l.setsDone > 0 ? ' · ' + esc(l.volumeText) : '') + '</div><div class="ex-list' + (exArr.length >= 8 ? ' dense' : '') + '">' + exRows + '</div></section></div></div>';
  } else if (st.standby) {
    const sb = st.standby;
    const comp = Array.isArray(sb.completedItems) ? sb.completedItems : [];
    const pend = Array.isArray(sb.todayItems) ? sb.todayItems : [];
    const doneRows = comp.map((c) => '<div class="sb-item done"><div class="sb-row"><div><b>' + esc(c.title) + '</b><span>' + esc([c.equipmentLabel, c.summary].filter(Boolean).join(' · ')) + '</span></div><span class="sb-done-pill">✓ DONE</span></div></div>').join('');
    const pendRows = pend.map((it) => '<div class="sb-item"><b>' + esc(it.title) + (it.carried ? ' · Carry-over' : '') + '</b><span>' + esc(it.equipmentLabel) + (it.preview ? ' · ' + esc(it.preview) : '') + '</span></div>').join('');
    const nextRow = (pend.length === 0 && sb.nextUp && sb.nextUp.title)
      ? '<div class="sb-next"><em>UP NEXT</em><b>' + esc(sb.nextUp.title) + '</b><span>' + esc(sb.nextUp.dateLabel || '') + '</span></div>'
      : '';
    const allDoneToday = pend.length === 0 && comp.length > 0;
    const schedKicker = allDoneToday ? 'TODAY COMPLETE' : 'TODAY ON THE SCHEDULE';
    const items = (doneRows || pendRows)
      ? (doneRows + pendRows + nextRow)
      : (sb.scheduleSynced === false
        ? '<div class="sb-item"><b>—</b></div>'
        : sb.isRestDay === false
          ? ('<div class="sb-item"><b>All Caught Up</b></div>' + nextRow)
          : ('<div class="sb-item"><b>Rest Day</b></div>' + nextRow));
    main = '<div class="grid"><div class="col"><section class="card hero"><div class="kicker">THE ARMORY · ' + esc(sb.dateLabel) + '</div><div class="standby-big">' + esc(sb.timeLabel || nowStr) + '</div>' + (sb.weekLabel ? '<div class="cur-meta">' + esc(sb.weekLabel) + '</div>' : '') + '</section></div>'
      + '<div class="col">' + hrHtml + '<section class="card" style="flex:1;display:flex;flex-direction:column;gap:10px"><div class="kicker' + (allDoneToday ? ' done' : '') + '">' + schedKicker + '</div>' + items + '</section></div></div>';
  }

  app.innerHTML = '<div class="top"><div class="brand"><b>ARMORY FIT</b>' + modePill + sincePill + '</div><div class="top-mid">' + banner + '</div><div class="top-r">' + recBadge + clickerBadge + micBadge + '<div class="clk">' + esc(nowStr) + '</div></div></div><div class="stale-banner" id="staleBanner"></div>' + main;
  syncClips();
  requestAnimationFrame(syncClips);
}

window.addEventListener('message', (ev) => {
  if (ev.data && ev.data.type === 'armory:wallboard-state') render(ev.data.state);
});

const WB_BASE = location.pathname.endsWith('/wallboard') || location.pathname.endsWith('/wallboard/') ? '/wallboard' : '';
const wbUrl = (p) => WB_BASE + p;

async function pollOnce() {
  if (location.protocol === 'about:' || location.protocol === 'blob:') return;
  try {
    const r = await fetch(wbUrl('/state') + '?t=' + Date.now(), { cache:'no-store' });
    if (r.ok) {
      markFresh();
      const txt = await r.text();
      if (txt !== lastJson) { lastJson = txt; render(JSON.parse(txt)); }
    }
  } catch {}
}

let es = null;
let reconnectTimer = null;
let pollTimer = null;
const connectSse = () => {
  if (location.protocol === 'about:' || location.protocol === 'blob:') return;
  if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null; }
  if (es && es.readyState !== EventSource.CLOSED) return;
  try {
    es = new EventSource(wbUrl('/events'));
    es.onmessage = (e) => {
      markFresh();
      if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
      if (e.data && e.data !== lastJson) {
        lastJson = e.data;
        try { render(JSON.parse(e.data)); } catch {}
      }
    };
    es.onerror = () => {
      if (!pollTimer) pollTimer = setInterval(pollOnce, 1000);
      if (es && es.readyState === EventSource.CLOSED) {
        try { es.close(); } catch {}
        es = null;
        if (!reconnectTimer) reconnectTimer = setTimeout(connectSse, 4000);
      }
    };
  } catch {
    es = null;
    if (!pollTimer) pollTimer = setInterval(pollOnce, 1000);
    if (!reconnectTimer) reconnectTimer = setTimeout(connectSse, 4000);
  }
};

if (location.protocol !== 'about:' && location.protocol !== 'blob:') {
  pollOnce();
  connectSse();
}

const keepAwake = () => { navigator.wakeLock?.request?.('screen').catch(() => {}); };
keepAwake();
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) {
    keepAwake();
    pollOnce();
    if (!es || es.readyState === EventSource.CLOSED) connectSse();
  }
});
document.addEventListener('click', keepAwake);

setInterval(() => {
  const nowD = new Date();
  const t = nowD.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', hour12: true });
  document.querySelectorAll('.clk, .standby-big').forEach((el) => { el.textContent = t; });
  const wasStale = document.body.classList.contains('stale');
  const stale = !!(lastState && lastState.mode !== 'standby' && Date.now() - lastRxMs > 12000);
  document.body.classList.toggle('stale', stale);
  if (stale) {
    const sbEl = document.getElementById('staleBanner');
    const agoT = new Date(lastRxMs).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', hour12: true });
    if (sbEl) sbEl.textContent = 'PHONE IN BACKGROUND · last sync ' + agoT;
  }
  if (stale !== wasStale) requestAnimationFrame(syncClips);
  if (lastState && lastState.clicker) {
    const ckEl = document.getElementById('ckPill');
    const ckInf = clickerPillInfo(lastState.clicker);
    if (ckEl && ckInf) {
      ckEl.className = 'ck-pill' + (ckInf.connected ? ' on' : '');
      const sp = ckEl.querySelector('span');
      if (sp) sp.textContent = ckInf.label;
    }
  }
  if (lastState && lastState.mode === 'standby' && lastState.standby && lastState.standby.ymd) {
    const localToday = nowD.getFullYear() + '-' + String(nowD.getMonth() + 1).padStart(2, '0') + '-' + String(nowD.getDate()).padStart(2, '0');
    if (localToday !== lastState.standby.ymd) pollOnce();
  }
}, 5000);

// Optional LAN browser speech relay (available in Chrome on OptiPlex/tablets; hidden on Silk/devices without Web Speech)
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
if (SR && location.protocol.startsWith('http') && !/; wv[)]|AFT/i.test(navigator.userAgent)) {
  const btn = document.getElementById('ptt');
  btn.hidden = false;
  let rec = null;
  btn.addEventListener('click', () => {
    if (rec) { rec.stop(); rec = null; btn.classList.remove('on'); return; }
    rec = new SR();
    rec.continuous = true;
    rec.interimResults = false;
    rec.lang = 'en-US';
    rec.onresult = (e) => {
      for (let i = e.resultIndex; i < e.results.length; i++) {
        if (e.results[i].isFinal) {
          const transcript = e.results[i][0].transcript;
          fetch(WB_BASE ? '/wallboard/voice' : '/api/voice', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({ transcript }) }).catch(() => {});
        }
      }
    };
    rec.onend = () => { btn.classList.remove('on'); rec = null; };
    rec.start();
    btn.classList.add('on');
  });
}

/* ---- Armory Music edge-triggered slide-over ---- */
(() => {
  const AUTO_HIDE_SEC = 10;
  const EDGE_DWELL_MS = 220;
  const POLL_MS = 4000;
  const isLocalPreview = location.protocol === 'about:' || location.protocol === 'blob:';
  const isMusicSolo = (location.pathname === '/music' || location.pathname === '/music/' || /[?&]music=1\b/i.test(location.search || ''));
  const apiUrl = (p) => '/api/music' + p;

  const muEdge = document.getElementById('muEdge');
  const muTab = document.getElementById('muTab');
  const muBackdrop = document.getElementById('muBackdrop');
  const muPanel = document.getElementById('muPanel');
  const muTargetSeg = document.getElementById('muTargetSeg');
  const muStatus = document.getElementById('muStatus');
  const muLaunchBtn = document.getElementById('muLaunchBtn');
  const muTimerEl = document.getElementById('muTimer');
  const muGearBtn = document.getElementById('muGearBtn');
  const muClose = document.getElementById('muClose');
  const muErr = document.getElementById('muErr');
  const muArt = document.getElementById('muArt');
  const muTitle = document.getElementById('muTitle');
  const muArtist = document.getElementById('muArtist');
  const muElapsed = document.getElementById('muElapsed');
  const muDur = document.getElementById('muDur');
  const muSeek = document.getElementById('muSeek');
  const muSeekFill = document.getElementById('muSeekFill');
  const muPlay = document.getElementById('muPlay');
  const muPrev = document.getElementById('muPrev');
  const muNext = document.getElementById('muNext');
  const muSkipAd = document.getElementById('muSkipAd');
  const muLike = document.getElementById('muLike');
  const muDislike = document.getElementById('muDislike');
  const muSimilar = document.getElementById('muSimilar');
  const muShuffle = document.getElementById('muShuffle');
  const muSaveCur = document.getElementById('muSaveCur');
  const muDenonVol = document.getElementById('muDenonVol');
  const muDenonVolVal = document.getElementById('muDenonVolVal');
  const muDenonMute = document.getElementById('muDenonMute');
  const muVolWrap = document.getElementById('muVolWrap');
  const muVol = document.getElementById('muVol');
  const muVolVal = document.getElementById('muVolVal');
  const muPicker = document.getElementById('muPicker');
  const muKbHint = document.getElementById('muKbHint');
  const muSearchIn = document.getElementById('muSearchIn');
  const muSearchBtn = document.getElementById('muSearchBtn');
  const muSearchClear = document.getElementById('muSearchClear');
  const muSearchMsg = document.getElementById('muSearchMsg');
  const muSearchRes = document.getElementById('muSearchRes');
  const muQuickGrid = document.getElementById('muQuickGrid');
  const muQuickMsg = document.getElementById('muQuickMsg');
  const muRecentList = document.getElementById('muRecentList');
  const muTabQueueBtn = document.getElementById('muTabQueueBtn');
  const muAiIn = document.getElementById('muAiIn');
  const muAiBtn = document.getElementById('muAiBtn');
  const muAiMsg = document.getElementById('muAiMsg');
  const muImportUrlIn = document.getElementById('muImportUrlIn');
  const muImportBtn = document.getElementById('muImportBtn');
  const muImportMsg = document.getElementById('muImportMsg');
  const muNewPlIn = document.getElementById('muNewPlIn');
  const muNewPlBtn = document.getElementById('muNewPlBtn');
  const muPlMsg = document.getElementById('muPlMsg');
  const muPlList = document.getElementById('muPlList');
  const muQueueList = document.getElementById('muQueueList');
  const muClearQ = document.getElementById('muClearQ');
  const muSetOpenGym = document.getElementById('muSetOpenGym');
  const muSetAutoHide = document.getElementById('muSetAutoHide');
  const muSetShowTarget = document.getElementById('muSetShowTarget');
  const muSetShowNp = document.getElementById('muSetShowNp');
  const muSetMsg = document.getElementById('muSetMsg');
  const muTasteSummary = document.getElementById('muTasteSummary');
  const muBannedList = document.getElementById('muBannedList');
  const muQuickEditList = document.getElementById('muQuickEditList');
  const muSaveMixesBtn = document.getElementById('muSaveMixesBtn');
  const muResetMixesBtn = document.getElementById('muResetMixesBtn');
  const wbNpPill = document.getElementById('wbNpPill');
  const wbNpTxt = document.getElementById('wbNpTxt');
  const wbReplay = document.getElementById('wbReplay');

  if (!muPanel || !muEdge || !muTab || !muBackdrop) return;

  let muOpen = false;
  let muPinned = false;
  let muAutoHideSec = AUTO_HIDE_SEC;
  let muRemain = AUTO_HIDE_SEC;
  let muPollTimer = null;
  let muTickTimer = null;
  let muDwellTimer = null;
  let muState = null;
  let muSearchItems = [];
  let muRecentItems = [];
  let muQuickBusy = false;
  let muExpandedPl = {};
  let muPickerTrack = null;
  let muActiveTab = 'search';
  let muPrevTab = 'search';
  let muVolDrag = false;
  let muVolDebounce = null;
  let muTypingUntil = 0;
  let muLastArtSrc = null;
  let muLastQuickSig = null;
  let muLastRecentSig = null;
  let muLastPlSig = null;
  let muLastQueueSig = null;
  let muLastSetSig = null;
  let muKbIdx = 0;
  let muLastSearchQ = '';
  let muQueuedCount = 0;
  let muLastCurVid = '';
  let muDenonVolNum = null;
  let muDenonMuted = false;
  let muDenonBusyUntil = 0;
  let muShowNpSetting = true;
  let muLastNpTxt = '';

  const setErr = (msg) => {
    if (!muErr) return;
    if (msg) { muErr.textContent = msg; muErr.hidden = false; }
    else { muErr.textContent = ''; muErr.hidden = true; }
  };

  const setMsg = (el, msg) => {
    if (!el) return;
    if (msg) { el.textContent = msg; el.hidden = false; }
    else { el.textContent = ''; el.hidden = true; }
  };

  const fmtTimer = () => {
    if (muPinned) return '📌 Pinned';
    return mmss(muRemain);
  };

  let muLastTimerTxt = '';
  let muLastTimerPin = null;

  const updateTimerUi = () => {
    if (!muTimerEl) return;
    const txt = fmtTimer();
    if (txt !== muLastTimerTxt) {
      muLastTimerTxt = txt;
      muTimerEl.textContent = txt;
    }
    if (muPinned !== muLastTimerPin) {
      muLastTimerPin = muPinned;
      muTimerEl.classList.toggle('pin', muPinned);
    }
  };

  const resetAutoHide = () => {
    if (!muOpen) return;
    if (muAutoHideSec <= 0) { muPinned = true; updateTimerUi(); return; }
    muRemain = muAutoHideSec;
    updateTimerUi();
  };

  const clearDwell = () => {
    if (muDwellTimer) { clearTimeout(muDwellTimer); muDwellTimer = null; }
  };

  let muSuppressHoverUntil = 0;

  const startDwell = () => {
    if (muOpen || muDwellTimer) return;
    if (Date.now() < muSuppressHoverUntil) return;
    if (wbReplay && !wbReplay.hidden) return;
    muDwellTimer = setTimeout(() => {
      muDwellTimer = null;
      if (!muOpen && Date.now() >= muSuppressHoverUntil && !(wbReplay && !wbReplay.hidden)) openMusic();
    }, EDGE_DWELL_MS);
  };

  async function apiReq(method, path, body) {
    if (isLocalPreview) throw new Error('Offline preview');
    const opts = { method: method, cache: 'no-store', headers: {} };
    if (body !== undefined) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
    const r = await fetch(apiUrl(path), opts);
    let data = {};
    try { data = await r.json(); } catch {}
    if (!r.ok && !data.error) data.error = 'HTTP ' + r.status;
    return { ok: r.ok && data.ok !== false, status: r.status, data: data };
  }

  const switchTab = (tab) => {
    if (tab !== 'settings') muPrevTab = tab;
    muActiveTab = tab;
    document.querySelectorAll('.mu-tab-btn').forEach((b) => {
      b.classList.toggle('active', b.getAttribute('data-mu-tab') === tab);
    });
    if (muGearBtn) muGearBtn.classList.toggle('pri', tab === 'settings');
    const ts = document.getElementById('muTabSearch');
    const tp = document.getElementById('muTabPlaylists');
    const tq = document.getElementById('muTabQueue');
    const tset = document.getElementById('muTabSettings');
    if (ts) ts.hidden = tab !== 'search';
    if (tp) tp.hidden = tab !== 'playlists';
    if (tq) tq.hidden = tab !== 'queue';
    if (tset) tset.hidden = tab !== 'settings';
    if (tab === 'search' && muSearchIn) {
      setTimeout(() => { try { muSearchIn.focus(); } catch {} }, 40);
    }
    if (tab === 'settings' && muState) {
      renderSettings(muState, true);
    }
    resetAutoHide();
  };

  const closePicker = () => {
    muPickerTrack = null;
    if (muPicker) { muPicker.hidden = true; muPicker.innerHTML = ''; }
  };

  const showSavePicker = (track) => {
    if (!track || !track.videoId || !muPicker) return;
    muPickerTrack = track;
    const pls = (muState && Array.isArray(muState.playlists)) ? muState.playlists : [];
    if (!pls.length) {
      muPicker.innerHTML = '<span style="font-size:12px;color:var(--mut)">No playlists yet — create one in the Playlists tab.</span> <button class="mu-btn sm" type="button" id="muPkClose">Close</button>';
    } else {
      muPicker.innerHTML = '<span style="font-size:12px;font-weight:700;color:var(--blue)">Save "' + esc(track.title || track.videoId) + '" to:</span> '
        + pls.map((pl) => '<button class="mu-btn sm pri" type="button" data-pk-pl="' + esc(pl.id) + '">' + esc(pl.name) + '</button>').join(' ')
        + ' <button class="mu-btn sm" type="button" id="muPkClose">Cancel</button>';
    }
    muPicker.hidden = false;
    const cBtn = document.getElementById('muPkClose');
    if (cBtn) cBtn.addEventListener('click', closePicker);
    muPicker.querySelectorAll('[data-pk-pl]').forEach((b) => {
      b.addEventListener('click', async () => {
        const pid = b.getAttribute('data-pk-pl');
        resetAutoHide();
        try {
          const res = await apiReq('POST', '/playlists/' + encodeURIComponent(pid) + '/tracks', { track: muPickerTrack });
          if (res.ok) {
            setErr('');
            setMsg(muPlMsg, res.data.duplicate ? 'Already in playlist.' : 'Saved to playlist.');
            closePicker();
            fetchState();
          } else {
            setErr(res.data.error || 'Could not save track');
          }
        } catch (e) { setErr(String(e && e.message || e)); }
      });
    });
  };

  const renderPlaylists = (pls, building, force) => {
    if (!muPlList) return;
    const list = Array.isArray(pls) ? pls : [];
    const bList = Array.isArray(building) ? building : [];
    const sig = JSON.stringify({
      p: list.map((pl) => [pl.id, pl.name, pl.updatedAtMs || 0, (pl.tracks || []).length, !!muExpandedPl[pl.id]]),
      b: bList.map((b) => [b.id, b.done, b.total]),
    });
    if (!force && sig === muLastPlSig) return;
    muLastPlSig = sig;
    const bMap = {};
    bList.forEach((b) => { if (b && b.id) bMap[b.id] = b; });
    if (!list.length) {
      muPlList.innerHTML = '<div class="mu-empty">No playlists yet — create one above or use AI Playlist Builder.</div>';
      return;
    }
    muPlList.innerHTML = list.map((pl) => {
      const tracks = Array.isArray(pl.tracks) ? pl.tracks : [];
      const open = !!muExpandedPl[pl.id];
      const b = bMap[pl.id];
      const sub = tracks.length + (tracks.length === 1 ? ' track' : ' tracks') + (b ? (' · Building ' + b.done + '/' + b.total + '...') : '');
      const tHtml = open ? ('<div class="mu-pl-tracks">' + (tracks.length ? tracks.map((t) =>
        '<div class="mu-item">'
        + '<div class="mu-itxt" data-pl-playvid="' + esc(t.videoId) + '"><b>' + esc(t.title || t.videoId) + '</b><span>' + esc([t.artist, t.duration].filter(Boolean).join(' · ')) + '</span></div>'
        + '<div class="mu-iact"><button class="mu-btn sm dng" type="button" data-pl-rm="' + esc(pl.id) + '" data-pl-rmvid="' + esc(t.videoId) + '">✕</button></div>'
        + '</div>'
      ).join('') : '<div class="mu-empty">Empty playlist</div>') + '</div>') : '';
      return '<div class="mu-pl-card">'
        + '<div class="mu-pl-hdr">'
        + '<div class="mu-pl-name" data-pl-toggle="' + esc(pl.id) + '"><b>' + (open ? '▾ ' : '▸ ') + esc(pl.name) + '</b><span>' + esc(sub) + '</span></div>'
        + '<button class="mu-btn sm pri" type="button" data-pl-play="' + esc(pl.id) + '">▶ Play</button>'
        + '<button class="mu-btn sm" type="button" data-pl-shuf="' + esc(pl.id) + '" title="Shuffle play">🔀</button>'
        + '<button class="mu-btn sm" type="button" data-pl-addcur="' + esc(pl.id) + '" title="Add currently playing song">+ Cur</button>'
        + '<button class="mu-btn sm dng" type="button" data-pl-del="' + esc(pl.id) + '" title="Delete playlist">🗑</button>'
        + '</div>' + tHtml + '</div>';
    }).join('');

    muPlList.querySelectorAll('[data-pl-toggle]').forEach((el) => {
      el.addEventListener('click', () => {
        const id = el.getAttribute('data-pl-toggle');
        muExpandedPl[id] = !muExpandedPl[id];
        resetAutoHide();
        if (muState) renderPlaylists(muState.playlists, muState.building, true);
      });
    });
    muPlList.querySelectorAll('[data-pl-play]').forEach((el) => {
      el.addEventListener('click', async () => {
        resetAutoHide();
        const r = await apiReq('POST', '/playlists/' + encodeURIComponent(el.getAttribute('data-pl-play')) + '/play', { shuffle: false }).catch((e) => ({ ok: false, data: { error: String(e) } }));
        if (!r.ok) setErr(r.data.error || 'Play failed'); else { setErr(''); setTimeout(fetchState, 600); }
      });
    });
    muPlList.querySelectorAll('[data-pl-shuf]').forEach((el) => {
      el.addEventListener('click', async () => {
        resetAutoHide();
        const r = await apiReq('POST', '/playlists/' + encodeURIComponent(el.getAttribute('data-pl-shuf')) + '/play', { shuffle: true }).catch((e) => ({ ok: false, data: { error: String(e) } }));
        if (!r.ok) setErr(r.data.error || 'Shuffle play failed'); else { setErr(''); setTimeout(fetchState, 600); }
      });
    });
    muPlList.querySelectorAll('[data-pl-addcur]').forEach((el) => {
      el.addEventListener('click', async () => {
        resetAutoHide();
        const r = await apiReq('POST', '/playlists/' + encodeURIComponent(el.getAttribute('data-pl-addcur')) + '/tracks', { current: true }).catch((e) => ({ ok: false, data: { error: String(e) } }));
        if (!r.ok) setErr(r.data.error || 'Could not add current song'); else { setErr(''); setMsg(muPlMsg, r.data.duplicate ? 'Already in playlist.' : 'Added current song.'); fetchState(); }
      });
    });
    muPlList.querySelectorAll('[data-pl-del]').forEach((el) => {
      el.addEventListener('click', async () => {
        resetAutoHide();
        const r = await apiReq('DELETE', '/playlists/' + encodeURIComponent(el.getAttribute('data-pl-del'))).catch((e) => ({ ok: false, data: { error: String(e) } }));
        if (!r.ok) setErr(r.data.error || 'Delete failed'); else { setErr(''); fetchState(); }
      });
    });
    muPlList.querySelectorAll('[data-pl-playvid]').forEach((el) => {
      el.addEventListener('click', async () => {
        resetAutoHide();
        const r = await apiReq('POST', '/play', { videoId: el.getAttribute('data-pl-playvid'), mode: 'now' }).catch((e) => ({ ok: false, data: { error: String(e) } }));
        if (!r.ok) setErr(r.data.error || 'Play failed'); else { setErr(''); setTimeout(fetchState, 600); }
      });
    });
    muPlList.querySelectorAll('[data-pl-rm]').forEach((el) => {
      el.addEventListener('click', async () => {
        resetAutoHide();
        const pid = el.getAttribute('data-pl-rm');
        const vid = el.getAttribute('data-pl-rmvid');
        const r = await apiReq('DELETE', '/playlists/' + encodeURIComponent(pid) + '/tracks/' + encodeURIComponent(vid)).catch((e) => ({ ok: false, data: { error: String(e) } }));
        if (!r.ok) setErr(r.data.error || 'Remove failed'); else { setErr(''); fetchState(); }
      });
    });
  };

  const renderQuickMixes = (mixes, force) => {
    if (!muQuickGrid) return;
    const list = Array.isArray(mixes) && mixes.length ? mixes : [
      { id: 'surprise', icon: '🔥', label: 'Surprise Gym Mix', desc: 'Fresh 12-video AI mix' },
      { id: 'big_bootie', icon: '🎉', label: 'Big Bootie Mix', desc: 'Official Two Friends drop' },
      { id: 'rock_metal', icon: '🎸', label: 'Rock & Metal', desc: '12 lifting rock videos' },
      { id: 'hiphop_90s', icon: '🎤', label: '90s / 00s Hip-Hop', desc: '12 classic rap videos' },
      { id: 'edm_mashups', icon: '⚡', label: 'EDM & Mashups', desc: '12 high-tempo videos' },
      { id: 'classic_rock', icon: '🏟️', label: 'Stadium Rock', desc: '12 classic & live cuts' },
    ];
    const sig = (muQuickBusy ? '1|' : '0|') + list.map((m) => m.id + ':' + m.label).join(',');
    if (!force && sig === muLastQuickSig) return;
    muLastQuickSig = sig;
    muQuickGrid.innerHTML = list.map((m) =>
      '<button class="mu-qcard" type="button" data-qmix="' + esc(m.id) + '"' + (muQuickBusy ? ' disabled' : '') + '>'
      + '<span class="mu-qico">' + esc(m.icon || '♫') + '</span>'
      + '<span class="mu-qtxt"><b>' + esc(m.label) + '</b><span>' + esc(m.desc || '') + '</span></span>'
      + '</button>'
    ).join('');
    muQuickGrid.querySelectorAll('[data-qmix]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        if (muQuickBusy) return;
        const id = btn.getAttribute('data-qmix');
        const lbl = (btn.querySelector('b') && btn.querySelector('b').textContent) || 'Mix';
        resetAutoHide();
        muQuickBusy = true;
        renderQuickMixes(list, true);
        setMsg(muQuickMsg, 'Loading ' + lbl + ' on Fire TV Cube...');
        try {
          const r = await apiReq('POST', '/quick-mix', { id: id });
          if (r.ok) {
            setErr('');
            setMsg(muQuickMsg, r.data.message || ('Playing ' + lbl));
            setTimeout(fetchState, 800);
            setTimeout(fetchState, 2400);
          } else {
            setMsg(muQuickMsg, '');
            setErr(r.data.error || 'Could not start mix');
          }
        } catch (e) {
          setMsg(muQuickMsg, '');
          setErr(String(e && e.message || e));
        } finally {
          muQuickBusy = false;
          renderQuickMixes(list, true);
        }
      });
    });
  };

  const renderRecent = (items) => {
    if (!muRecentList) return;
    muRecentItems = Array.isArray(items) ? items : [];
    const sig = muRecentItems.map((it) => [it.videoId, it.title || '', it.thumb || ''].join(':')).join('|');
    if (sig === muLastRecentSig) return;
    muLastRecentSig = sig;
    if (!muRecentItems.length) {
      muRecentList.innerHTML = '<div class="mu-empty">Nothing played yet — search above or tap a Quick Mix</div>';
      return;
    }
    muRecentList.innerHTML = muRecentItems.map((it, idx) => {
      const thumbHtml = it.thumb ? ('<img src="' + esc(it.thumb) + '" alt="" loading="lazy" decoding="async" width="40" height="40">') : '♪';
      const meta = [it.artist, it.duration].filter(Boolean).join(' · ');
      return '<div class="mu-item">'
        + '<div class="mu-ithumb">' + thumbHtml + '</div>'
        + '<div class="mu-itxt" data-rc-play="' + idx + '"><b>' + esc(it.title || it.videoId) + '</b><span>' + esc(meta) + '</span></div>'
        + '<div class="mu-iact">'
        + '<button class="mu-btn sm pri" type="button" data-rc-play="' + idx + '">▶ Play</button>'
        + '<button class="mu-btn sm" type="button" data-rc-next="' + idx + '">+ Next</button>'
        + '<button class="mu-btn sm" type="button" data-rc-save="' + idx + '">+ Save</button>'
        + '</div></div>';
    }).join('');
    muRecentList.querySelectorAll('[data-rc-play]').forEach((el) => {
      el.addEventListener('click', async () => {
        const it = muRecentItems[Number(el.getAttribute('data-rc-play'))];
        if (!it) return;
        resetAutoHide();
        setMsg(muQuickMsg, 'Starting "' + (it.title || it.videoId) + '"...');
        const r = await apiReq('POST', '/play', { videoId: it.videoId, mode: 'now' }).catch((e) => ({ ok: false, data: { error: String(e) } }));
        if (!r.ok) { setMsg(muQuickMsg, ''); setErr(r.data.error || 'Play failed'); }
        else { setErr(''); setMsg(muQuickMsg, 'Playing "' + (it.title || it.videoId) + '"'); setTimeout(fetchState, 700); setTimeout(fetchState, 2200); }
      });
    });
    muRecentList.querySelectorAll('[data-rc-next]').forEach((el) => {
      el.addEventListener('click', async () => {
        const it = muRecentItems[Number(el.getAttribute('data-rc-next'))];
        if (!it) return;
        resetAutoHide();
        setMsg(muQuickMsg, 'Queueing "' + (it.title || it.videoId) + '" next...');
        const r = await apiReq('POST', '/play', { videoId: it.videoId, mode: 'next' }).catch((e) => ({ ok: false, data: { error: String(e) } }));
        if (!r.ok) { setMsg(muQuickMsg, ''); setErr(r.data.error || 'Queue failed'); }
        else {
          muQueuedCount++;
          setErr('');
          el.textContent = '✓ Queued #' + muQueuedCount;
          el.classList.add('grn');
          setMsg(muQuickMsg, 'Queued #' + muQueuedCount + ' next: "' + (it.title || it.videoId) + '"');
          setTimeout(() => fetchState(false), 600);
        }
      });
    });
    muRecentList.querySelectorAll('[data-rc-save]').forEach((el) => {
      el.addEventListener('click', () => {
        const it = muRecentItems[Number(el.getAttribute('data-rc-save'))];
        resetAutoHide();
        if (it) showSavePicker(it);
      });
    });
  };

  const renderQueue = (queue) => {
    const qArr = Array.isArray(queue) ? queue : [];
    const selIdx = qArr.findIndex((it) => it && it.selected);
    const activeQ = selIdx > 0 ? qArr.slice(selIdx) : qArr;
    if (muTabQueueBtn) {
      const qlen = activeQ.length;
      const lbl = qlen > 0 ? ('Queue (' + qlen + ')') : 'Queue';
      if (muTabQueueBtn.textContent !== lbl) muTabQueueBtn.textContent = lbl;
    }
    if (!muQueueList) return;
    const sig = activeQ.map((it) => [it.index, it.videoId, it.selected ? 1 : 0, it.title || ''].join(':')).join('|');
    if (sig === muLastQueueSig) return;
    muLastQueueSig = sig;
    if (!activeQ.length) {
      muQueueList.innerHTML = '<div class="mu-empty">Queue is empty</div>';
      return;
    }
    muQueueList.innerHTML = activeQ.map((it, visIdx) => {
      const thumbHtml = it.thumb ? ('<img src="' + esc(it.thumb) + '" alt="" loading="lazy" decoding="async" width="40" height="40">') : '♪';
      return '<div class="mu-item' + (it.selected ? ' sel' : '') + '">'
        + '<div class="mu-ithumb">' + thumbHtml + '</div>'
        + '<div class="mu-itxt" data-q-jump="' + it.index + '"><b>' + (it.selected ? '▶ ' : '') + esc(it.title) + '</b><span>' + esc([it.artist, it.duration].filter(Boolean).join(' · ')) + '</span></div>'
        + '<div class="mu-iact">'
        + (visIdx > 1 ? '<button class="mu-btn sm" type="button" data-q-up="' + it.index + '" title="Move up">▲</button>' : '')
        + (!it.selected && it.index < qArr.length - 1 ? '<button class="mu-btn sm" type="button" data-q-dn="' + it.index + '" title="Move down">▼</button>' : '')
        + (!it.selected ? '<button class="mu-btn sm dng" type="button" data-q-rm="' + it.index + '" title="Remove">✕</button>' : '')
        + '</div></div>';
    }).join('');
    muQueueList.querySelectorAll('[data-q-jump]').forEach((el) => {
      el.addEventListener('click', () => sendCtrl('jump', { index: Number(el.getAttribute('data-q-jump')) }));
    });
    muQueueList.querySelectorAll('[data-q-up]').forEach((el) => {
      el.addEventListener('click', () => {
        const i = Number(el.getAttribute('data-q-up'));
        sendCtrl('move', { index: i, toIndex: Math.max(0, i - 1) });
      });
    });
    muQueueList.querySelectorAll('[data-q-dn]').forEach((el) => {
      el.addEventListener('click', () => {
        const i = Number(el.getAttribute('data-q-dn'));
        sendCtrl('move', { index: i, toIndex: i + 1 });
      });
    });
    muQueueList.querySelectorAll('[data-q-rm]').forEach((el) => {
      el.addEventListener('click', () => sendCtrl('remove', { index: Number(el.getAttribute('data-q-rm')) }));
    });
  };

  const paintKbSel = () => {
    if (!muSearchRes) return;
    const rows = muSearchRes.querySelectorAll('.mu-item');
    if (!rows.length) return;
    muKbIdx = Math.max(0, Math.min(rows.length - 1, muKbIdx));
    rows.forEach((row, i) => {
      const sel = i === muKbIdx;
      row.classList.toggle('kb-sel', sel);
      if (sel) { try { row.scrollIntoView({ block: 'nearest' }); } catch {} }
    });
  };

  const playOrQueueSearchItem = async (idx, mode, btnEl) => {
    const it = muSearchItems[idx];
    if (!it) return;
    resetAutoHide();
    const tgt = (muState && muState.target === 'cube') ? 'Fire TV Cube' : 'YT Music';
    if (mode === 'next') {
      setMsg(muSearchMsg, 'Queueing "' + it.title + '" next...');
      const r = await apiReq('POST', '/play', { videoId: it.videoId, mode: 'next' }).catch((e) => ({ ok: false, data: { error: String(e) } }));
      if (!r.ok) { setMsg(muSearchMsg, ''); setErr(r.data.error || 'Queue failed'); }
      else {
        muQueuedCount++;
        setErr('');
        setMsg(muSearchMsg, 'Queued #' + muQueuedCount + ' next: "' + it.title + '"');
        const b = btnEl || (muSearchRes && muSearchRes.querySelector('[data-sr-next="' + idx + '"]'));
        if (b) { b.textContent = '✓ Queued #' + muQueuedCount; b.classList.add('grn'); }
        setTimeout(() => fetchState(false), 500);
        setTimeout(() => fetchState(false), 1800);
      }
      return;
    }
    setMsg(muSearchMsg, 'Starting "' + it.title + '" on ' + tgt + '...');
    const r = await apiReq('POST', '/play', { videoId: it.videoId, mode: 'now' }).catch((e) => ({ ok: false, data: { error: String(e) } }));
    if (!r.ok) { setMsg(muSearchMsg, ''); setErr(r.data.error || 'Play failed'); }
    else { setErr(''); setMsg(muSearchMsg, 'Playing "' + it.title + '" on ' + tgt); setTimeout(() => fetchState(false), 700); setTimeout(() => fetchState(false), 2200); }
  };

  const renderSearchResults = (items) => {
    if (!muSearchRes) return;
    muSearchItems = Array.isArray(items) ? items : [];
    muKbIdx = 0;
    muSearchRes.hidden = false;
    if (muSearchClear) muSearchClear.hidden = false;
    if (muKbHint) muKbHint.hidden = !muSearchItems.length;
    if (!muSearchItems.length) {
      muSearchRes.innerHTML = '<div class="mu-empty">No matches found</div>';
      return;
    }
    muSearchRes.innerHTML = muSearchItems.map((it, idx) => {
      const thumbHtml = it.thumb ? ('<img src="' + esc(it.thumb) + '" alt="" loading="lazy" decoding="async" width="40" height="40">') : '♪';
      const meta = [it.kind, it.artist, it.duration || it.plays].filter(Boolean).join(' · ');
      return '<div class="mu-item' + (idx === 0 ? ' kb-sel' : '') + '">'
        + '<div class="mu-ithumb">' + thumbHtml + '</div>'
        + '<div class="mu-itxt" data-sr-play="' + idx + '"><b>' + esc(it.title) + '</b><span>' + esc(meta) + '</span></div>'
        + '<div class="mu-iact">'
        + '<button class="mu-btn sm pri" type="button" data-sr-play="' + idx + '">▶ Now</button>'
        + '<button class="mu-btn sm" type="button" data-sr-next="' + idx + '">+ Next</button>'
        + '<button class="mu-btn sm" type="button" data-sr-save="' + idx + '">+ Save</button>'
        + '</div></div>';
    }).join('');
    muSearchRes.querySelectorAll('[data-sr-play]').forEach((el) => {
      el.addEventListener('click', () => playOrQueueSearchItem(Number(el.getAttribute('data-sr-play')), 'now'));
    });
    muSearchRes.querySelectorAll('[data-sr-next]').forEach((el) => {
      el.addEventListener('click', () => playOrQueueSearchItem(Number(el.getAttribute('data-sr-next')), 'next', el));
    });
    muSearchRes.querySelectorAll('[data-sr-save]').forEach((el) => {
      el.addEventListener('click', () => {
        const it = muSearchItems[Number(el.getAttribute('data-sr-save'))];
        resetAutoHide();
        if (it) showSavePicker(it);
      });
    });
  };

  const paintDenonVol = () => {
    if (muDenonVolVal) {
      muDenonVolVal.textContent = (muDenonVolNum != null && Number.isFinite(muDenonVolNum)) ? String(Math.round(muDenonVolNum)) : '--';
    }
    if (muDenonMute) {
      muDenonMute.classList.toggle('dng', !!muDenonMuted);
      muDenonMute.textContent = muDenonMuted ? '🔊' : '🔇';
    }
  };

  async function fetchDenonVol(force) {
    if (isLocalPreview) return;
    if (!force && Date.now() < muDenonBusyUntil) return;
    try {
      const r = await fetch('/api/audio/vol', { cache: 'no-store' });
      if (!r.ok) return;
      const d = await r.json();
      if (d && d.ok) {
        if (d.volumeAbs != null && Number.isFinite(Number(d.volumeAbs))) muDenonVolNum = Number(d.volumeAbs);
        muDenonMuted = !!d.muted;
        paintDenonVol();
      }
    } catch {}
  }

  async function stepDenonVol(delta) {
    resetAutoHide();
    muDenonBusyUntil = Date.now() + 1800;
    if (muDenonVolNum != null) {
      muDenonVolNum = Math.max(0, Math.min(80, muDenonVolNum + delta));
      paintDenonVol();
    }
    try {
      const r = await fetch('/api/audio/vol', {
        method: 'POST',
        cache: 'no-store',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ delta: delta }),
      });
      const d = await r.json().catch(() => ({}));
      if (d && d.ok) {
        if (d.volumeAbs != null) muDenonVolNum = Number(d.volumeAbs);
        muDenonMuted = !!d.muted;
        paintDenonVol();
      }
    } catch {}
  }

  async function toggleDenonMute() {
    resetAutoHide();
    muDenonBusyUntil = Date.now() + 1800;
    const nextMuted = !muDenonMuted;
    muDenonMuted = nextMuted;
    paintDenonVol();
    try {
      const r = await fetch('/api/audio/vol', {
        method: 'POST',
        cache: 'no-store',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ muted: nextMuted }),
      });
      const d = await r.json().catch(() => ({}));
      if (d && d.ok) {
        muDenonMuted = !!d.muted;
        paintDenonVol();
      }
    } catch {}
  }

  const updateWallboardNpPill = (st) => {
    if (!wbNpPill || !wbNpTxt) return;
    const setObj = st && st.settings;
    if (setObj && typeof setObj.showWallboardNowPlaying === 'boolean') {
      muShowNpSetting = setObj.showWallboardNowPlaying;
    }
    const song = st && st.song;
    const replayOn = !!(wbReplay && !wbReplay.hidden);
    const active = !!(muShowNpSetting && !muOpen && !replayOn && st && st.online && song && song.title && !song.isPaused);
    if (!active) {
      wbNpPill.hidden = true;
      return;
    }
    const txt = (song.artist ? (song.artist + ' — ') : '') + song.title;
    if (txt !== muLastNpTxt) {
      muLastNpTxt = txt;
      wbNpTxt.textContent = txt;
    }
    wbNpPill.hidden = false;
  };

  async function saveSettingsPatch(patch, okMsg) {
    resetAutoHide();
    try {
      const r = await apiReq('POST', '/settings', patch);
      if (r.ok) {
        setErr('');
        if (okMsg) setMsg(muSetMsg, okMsg);
        muLastSetSig = null;
        fetchState(false);
      } else {
        setErr(r.data.error || 'Could not save settings');
      }
    } catch (e) {
      setErr(String(e && e.message || e));
    }
  }

  const renderSettings = (st, force) => {
    const cfg = (st && st.settings) || {};
    const taste = (st && st.taste) || {};
    const pls = Array.isArray(st && st.playlists) ? st.playlists : [];
    const qmixes = Array.isArray(cfg.quickMixes) && cfg.quickMixes.length ? cfg.quickMixes : (Array.isArray(st && st.quickMixes) ? st.quickMixes : []);
    const sig = JSON.stringify({
      og: cfg.openGymMix, ah: cfg.autoHideSec, stg: cfg.showTargetToggle, np: cfg.showWallboardNowPlaying,
      qm: qmixes.map((m) => [m.id, m.icon, m.label, m.query]),
      pls: pls.map((p) => [p.id, p.name]),
      lc: taste.likedCount, bc: taste.bannedCount,
      bv: (taste.bannedVideos || []).map((v) => v.videoId),
      ba: taste.bannedArtists || [],
    });
    if (!force && sig === muLastSetSig) return;
    muLastSetSig = sig;

    if (muSetOpenGym) {
      const opts = [
        { val: 'surprise', lbl: '🔥 Surprise Gym Mix (rotating)' },
        { val: 'off', lbl: '🔇 Off (do not auto-play)' },
      ];
      qmixes.forEach((m) => { if (m.id !== 'surprise') opts.push({ val: m.id, lbl: (m.icon || '♫') + ' ' + m.label }); });
      pls.forEach((p) => opts.push({ val: 'playlist:' + p.id, lbl: '📋 Playlist: ' + p.name }));
      muSetOpenGym.innerHTML = opts.map((o) => '<option value="' + esc(o.val) + '">' + esc(o.lbl) + '</option>').join('');
      muSetOpenGym.value = cfg.openGymMix || 'surprise';
    }
    if (muSetAutoHide) {
      const ah = (cfg.autoHideSec != null) ? Number(cfg.autoHideSec) : AUTO_HIDE_SEC;
      muSetAutoHide.value = String([0, 10, 30, 90].includes(ah) ? ah : AUTO_HIDE_SEC);
    }
    if (muSetShowTarget) muSetShowTarget.checked = cfg.showTargetToggle !== false;
    if (muSetShowNp) muSetShowNp.checked = cfg.showWallboardNowPlaying !== false;
    if (muTasteSummary) {
      const lc = Number(taste.likedCount || 0);
      const bc = Number(taste.bannedCount || 0);
      const la = Array.isArray(taste.likedArtists) ? taste.likedArtists.length : 0;
      muTasteSummary.textContent = lc + ' liked tracks · ' + la + ' liked artists · ' + bc + ' banned · Speed Round: http://192.168.1.152:8766/music/taste';
    }
    if (muBannedList) {
      const chips = [];
      (taste.bannedVideos || []).forEach((v) => {
        chips.push('<span class="mu-ban-chip">🚫 ' + esc(v.title || v.videoId) + '<button type="button" data-unban-vid="' + esc(v.videoId) + '" title="Unban">✕</button></span>');
      });
      (taste.bannedArtists || []).forEach((a) => {
        chips.push('<span class="mu-ban-chip">🚫 Artist: ' + esc(a) + '<button type="button" data-unban-art="' + esc(a) + '" title="Unban">✕</button></span>');
      });
      muBannedList.innerHTML = chips.length ? chips.join('') : '<span style="font-size:12px;color:var(--mut)">No banned songs or artists yet.</span>';
      muBannedList.querySelectorAll('[data-unban-vid]').forEach((b) => {
        b.addEventListener('click', async () => {
          await apiReq('POST', '/taste', { action: 'unban_video', videoId: b.getAttribute('data-unban-vid') }).catch(() => {});
          muLastSetSig = null;
          fetchState(false);
        });
      });
      muBannedList.querySelectorAll('[data-unban-art]').forEach((b) => {
        b.addEventListener('click', async () => {
          await apiReq('POST', '/taste', { action: 'unban_artist', artist: b.getAttribute('data-unban-art') }).catch(() => {});
          muLastSetSig = null;
          fetchState(false);
        });
      });
    }
    if (muQuickEditList) {
      muQuickEditList.innerHTML = qmixes.map((m, idx) =>
        '<div class="mu-qedit-row" data-qe-idx="' + idx + '" data-qe-id="' + esc(m.id) + '" data-qe-kind="' + esc(m.kind || 'ai_mix') + '">'
        + '<input type="text" class="qe-ico" inputmode="none" spellcheck="false" value="' + esc(m.icon || '♫') + '" title="Emoji">'
        + '<input type="text" class="qe-lbl" inputmode="none" spellcheck="false" value="' + esc(m.label || '') + '" placeholder="Label">'
        + '<input type="text" class="qe-qry" inputmode="none" spellcheck="false" value="' + esc(m.query || '') + '" placeholder="AI vibe prompt or search query">'
        + '</div>'
      ).join('');
    }
  };

  const renderState = (st) => {
    muState = st;
    const target = (st && st.target) || 'pc';
    const isCube = target === 'cube';
    const avail = Array.isArray(st && st.availableTargets) ? st.availableTargets : ['pc'];
    const online = !!(st && st.online);
    const connecting = !!(st && st.connecting);
    const cubeState = String((st && st.cubeState) || '');
    const cfg = (st && st.settings) || {};
    const taste = (st && st.taste) || {};

    if (cfg.autoHideSec != null) {
      const nextAh = Math.max(0, Number(cfg.autoHideSec));
      if (nextAh !== muAutoHideSec) {
        muAutoHideSec = nextAh;
        if (muAutoHideSec === 0) { muPinned = true; }
        else if (muRemain > muAutoHideSec) { muRemain = muAutoHideSec; }
        updateTimerUi();
      }
    }
    if (muTargetSeg) {
      const hideToggle = cfg.showTargetToggle === false;
      muTargetSeg.hidden = avail.length <= 1 || hideToggle;
      muTargetSeg.querySelectorAll('[data-mu-tgt]').forEach((b) => {
        b.classList.toggle('act', b.getAttribute('data-mu-tgt') === target);
      });
    }
    if (muStatus) {
      if (isCube) {
        if (online) { muStatus.textContent = 'Cube Live'; muStatus.className = 'mu-st on'; }
        else if (connecting) { muStatus.textContent = 'Connecting'; muStatus.className = 'mu-st idle'; }
        else if (cubeState === 'stopped') { muStatus.textContent = 'Cube Idle'; muStatus.className = 'mu-st idle'; }
        else { muStatus.textContent = 'Cube Off'; muStatus.className = 'mu-st off'; }
      } else {
        muStatus.textContent = online ? 'PC Live' : 'Offline';
        muStatus.className = 'mu-st ' + (online ? 'on' : 'off');
      }
    }
    if (muLaunchBtn) {
      muLaunchBtn.textContent = isCube ? 'Launch YouTube' : 'Launch YT Music';
      muLaunchBtn.hidden = online || connecting;
    }
    const song = st && st.song;
    if (song && song.videoId && song.videoId !== muLastCurVid) {
      muLastCurVid = song.videoId;
      muQueuedCount = 0;
    }
    if (song && song.title) {
      if (muTitle) muTitle.textContent = song.title;
      if (muArtist) muArtist.textContent = song.artist || (isCube ? 'Fire TV YouTube' : 'YouTube Music');
      if (muArt) {
        const nextArt = song.imageSrc || '';
        if (nextArt !== muLastArtSrc) {
          muLastArtSrc = nextArt;
          muArt.innerHTML = nextArt ? ('<img src="' + esc(nextArt) + '" alt="" decoding="async" width="68" height="68">') : '♫';
        }
      }
      const dur = Math.max(0, Number(song.songDuration || 0));
      const elp = Math.max(0, Number(song.elapsedSeconds || 0));
      if (muElapsed) muElapsed.textContent = mmss(elp);
      if (muDur) muDur.textContent = mmss(dur);
      if (muSeekFill) muSeekFill.style.width = (dur > 0 ? Math.min(100, (elp / dur) * 100) : 0).toFixed(1) + '%';
      if (muPlay) muPlay.textContent = song.isPaused ? '▶' : '⏸';
    } else {
      if (muTitle) {
        muTitle.textContent = online
          ? (isCube ? 'Fire TV Cube ready' : 'Nothing playing')
          : (connecting ? 'Connecting to Fire TV Cube...' : (isCube ? 'YouTube is idle on Cube' : 'YouTube Music is closed'));
      }
      if (muArtist) {
        muArtist.textContent = online
          ? 'Tap ▶ Play or any Quick Mix below to roll'
          : (isCube ? 'Tap ▶ Play, a Quick Mix, or Search to auto-launch' : 'Click Launch YT Music above to start it');
      }
      if (muArt && muLastArtSrc !== '') {
        muLastArtSrc = '';
        muArt.innerHTML = '♫';
      }
      if (muElapsed) muElapsed.textContent = '0:00';
      if (muDur) muDur.textContent = '0:00';
      if (muSeekFill) muSeekFill.style.width = '0%';
      if (muPlay) muPlay.textContent = '▶';
    }
    if (muSkipAd) muSkipAd.hidden = !(isCube && st && st.adPlaying);
    if (muLike) {
      muLike.hidden = false;
      const isLiked = isCube ? !!taste.currentLiked : !!(st && st.likeState === 'LIKE');
      muLike.classList.toggle('grn', isLiked);
    }
    if (muDislike) muDislike.hidden = false;
    if (muSimilar) muSimilar.hidden = !(song && song.title);
    if (muShuffle) {
      muShuffle.hidden = isCube;
      muShuffle.classList.toggle('pri', !!(st && st.shuffle));
    }
    if (muDenonVol) muDenonVol.hidden = !isCube;
    if (muVolWrap) muVolWrap.hidden = isCube;
    if (!isCube && !muVolDrag && st && typeof st.volume === 'number' && muVol && muVolVal) {
      muVol.value = String(st.volume);
      muVolVal.textContent = String(st.volume);
    }
    renderQuickMixes(st ? st.quickMixes : null);
    renderRecent(st ? st.recent : []);
    renderPlaylists(st ? st.playlists : [], st ? st.building : []);
    renderQueue(st ? st.queue : []);
    if (muActiveTab === 'settings') renderSettings(st, false);
    updateWallboardNpPill(st);
  };

  async function fetchState(fromPoll) {
    if (!muOpen || isLocalPreview) return;
    if (fromPoll && Date.now() < muTypingUntil) return;
    try {
      const r = await apiReq('GET', '/state');
      if (r.ok) {
        setErr('');
        renderState(r.data);
      } else {
        setErr(r.data.error || 'Music API unavailable');
      }
    } catch (e) {
      setErr('Unable to reach /api/music/state');
    }
  }

  async function sendCtrl(action, extra) {
    resetAutoHide();
    try {
      const payload = Object.assign({ action: action }, extra || {});
      const r = await apiReq('POST', '/control', payload);
      if (!r.ok) setErr(r.data.error || 'Control failed');
      else { setErr(''); setTimeout(fetchState, 250); }
    } catch (e) {
      setErr(String(e && e.message || e));
    }
  }

  const clearSearch = () => {
    muSearchItems = [];
    muLastSearchQ = '';
    muKbIdx = 0;
    if (muSearchIn) muSearchIn.value = '';
    if (muSearchRes) { muSearchRes.innerHTML = ''; muSearchRes.hidden = true; }
    if (muSearchClear) muSearchClear.hidden = true;
    if (muKbHint) muKbHint.hidden = true;
    setMsg(muSearchMsg, '');
    if (muSearchIn) { try { muSearchIn.focus(); } catch {} }
    resetAutoHide();
  };

  const doSearch = async () => {
    const q = (muSearchIn && muSearchIn.value || '').trim();
    if (!q) { clearSearch(); return; }
    resetAutoHide();
    muLastSearchQ = q;
    if (muSearchBtn) muSearchBtn.disabled = true;
    if (muSearchClear) muSearchClear.hidden = false;
    if (muSearchRes) { muSearchRes.hidden = false; muSearchRes.innerHTML = '<div class="mu-empty">Searching...</div>'; }
    try {
      const r = await apiReq('POST', '/search', { query: q, limit: 12 });
      if (r.ok) { setErr(''); renderSearchResults(r.data.results); }
      else { setErr(r.data.error || 'Search failed'); renderSearchResults([]); }
    } catch (e) {
      setErr(String(e && e.message || e));
    } finally {
      if (muSearchBtn) muSearchBtn.disabled = false;
    }
  };

  const doImportPlaylist = async () => {
    const url = (muImportUrlIn && muImportUrlIn.value || '').trim();
    if (!url) return;
    resetAutoHide();
    if (muImportBtn) muImportBtn.disabled = true;
    setMsg(muImportMsg, 'Importing YouTube playlist...');
    try {
      const r = await apiReq('POST', '/playlists/import', { url: url });
      if (r.ok) {
        setErr('');
        if (muImportUrlIn) muImportUrlIn.value = '';
        const plName = (r.data.playlist && r.data.playlist.name) || 'Playlist';
        setMsg(muImportMsg, 'Imported "' + plName + '" (' + (r.data.importedCount || 0) + ' tracks)!');
        fetchState(false);
      } else {
        setMsg(muImportMsg, '');
        setErr(r.data.error || 'Import failed');
      }
    } catch (e) {
      setMsg(muImportMsg, '');
      setErr(String(e && e.message || e));
    } finally {
      if (muImportBtn) muImportBtn.disabled = false;
    }
  };

  const doAiBuild = async () => {
    const prompt = (muAiIn && muAiIn.value || '').trim();
    if (!prompt) return;
    resetAutoHide();
    if (muAiBtn) muAiBtn.disabled = true;
    setMsg(muAiMsg, 'Building playlist with Gemini...');
    try {
      const r = await apiReq('POST', '/ai-playlist', { prompt: prompt, count: 15, autoPlay: true });
      if (r.ok) {
        setErr('');
        const plName = (r.data.playlist && r.data.playlist.name) || 'Playlist';
        setMsg(muAiMsg, 'Created "' + plName + '"' + (r.data.started ? ' — playing now!' : ' — saved!'));
        if (muAiIn) muAiIn.value = '';
        fetchState();
      } else {
        setMsg(muAiMsg, '');
        setErr(r.data.error || 'AI playlist failed');
      }
    } catch (e) {
      setMsg(muAiMsg, '');
      setErr(String(e && e.message || e));
    } finally {
      if (muAiBtn) muAiBtn.disabled = false;
    }
  };

  const doCreatePl = async () => {
    const name = (muNewPlIn && muNewPlIn.value || '').trim();
    if (!name) return;
    resetAutoHide();
    const r = await apiReq('POST', '/playlists', { name: name }).catch((e) => ({ ok: false, data: { error: String(e) } }));
    if (r.ok) {
      setErr('');
      if (muNewPlIn) muNewPlIn.value = '';
      setMsg(muPlMsg, 'Created "' + name + '".');
      fetchState();
    } else {
      setErr(r.data.error || 'Could not create playlist');
    }
  };

  const openMusic = (initialTab) => {
    if (initialTab && typeof initialTab === 'string') switchTab(initialTab);
    if (muOpen) { resetAutoHide(); return; }
    clearDwell();
    muOpen = true;
    muQueuedCount = 0;
    muPinned = isMusicSolo || muAutoHideSec <= 0;
    muRemain = muAutoHideSec > 0 ? muAutoHideSec : AUTO_HIDE_SEC;
    muBackdrop.hidden = isMusicSolo;
    muPanel.hidden = false;
    muTab.hidden = true;
    if (wbNpPill) wbNpPill.hidden = true;
    updateTimerUi();
    fetchState(false);
    fetchDenonVol(true);
    if (muActiveTab === 'search' && muSearchIn) {
      setTimeout(() => { try { muSearchIn.focus(); } catch {} }, 40);
    }
    muPollTimer = setInterval(() => {
      if (!isMusicSolo && wbReplay && !wbReplay.hidden) { closeMusic(); return; }
      fetchState(true);
      if (muState && muState.target === 'cube') fetchDenonVol(false);
    }, POLL_MS);
    muTickTimer = setInterval(() => {
      if (!muOpen || isMusicSolo) return;
      if (wbReplay && !wbReplay.hidden) { closeMusic(); return; }
      if (!muPinned) {
        muRemain = Math.max(0, muRemain - 1);
        updateTimerUi();
        if (muRemain <= 0) closeMusic();
      }
    }, 1000);
  };

  const closeMusic = () => {
    if (isMusicSolo) {
      if (muActiveTab === 'settings') switchTab('search');
      else if (muSearchItems.length || (muSearchIn && muSearchIn.value)) clearSearch();
      return;
    }
    clearDwell();
    muSuppressHoverUntil = Date.now() + 900;
    if (!muOpen) return;
    muOpen = false;
    muBackdrop.hidden = true;
    muPanel.hidden = true;
    muTab.hidden = false;
    closePicker();
    if (muPollTimer) { clearInterval(muPollTimer); muPollTimer = null; }
    if (muTickTimer) { clearInterval(muTickTimer); muTickTimer = null; }
    if (muState) updateWallboardNpPill(muState);
  };
  window.__armoryCloseOverlays = () => {
    if (muOpen) { closeMusic(); return true; }
    return false;
  };

  // Edge hover (220ms dwell) + tab click
  muEdge.addEventListener('mouseenter', startDwell);
  muEdge.addEventListener('mouseleave', clearDwell);
  muTab.addEventListener('mouseenter', startDwell);
  muTab.addEventListener('mouseleave', clearDwell);
  muTab.addEventListener('click', openMusic);
  document.addEventListener('mousemove', (ev) => {
    if (muOpen) return;
    if (ev.clientX >= window.innerWidth - 10) startDwell();
    else clearDwell();
  });

  // Close controls & activity reset
  if (muClose) muClose.addEventListener('click', closeMusic);
  muBackdrop.addEventListener('click', closeMusic);
  if (muTimerEl) {
    muTimerEl.addEventListener('click', () => {
      muPinned = !muPinned;
      if (!muPinned) muRemain = muAutoHideSec > 0 ? muAutoHideSec : AUTO_HIDE_SEC;
      updateTimerUi();
    });
  }
  ['mousemove', 'pointerdown', 'wheel', 'keydown', 'input'].forEach((evt) => {
    muPanel.addEventListener(evt, resetAutoHide, { passive: true });
  });

  document.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape' && muOpen) {
      closeMusic();
      return;
    }
    const tag = (ev.target && ev.target.tagName || '').toUpperCase();
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
    if ((ev.key === 'm' || ev.key === 'M') && !ev.ctrlKey && !ev.metaKey && !ev.altKey) {
      if (muOpen) closeMusic();
      else openMusic();
      return;
    }
    if (!muOpen) return;
    if (ev.key === ' ' && !ev.ctrlKey && !ev.metaKey && !ev.altKey) {
      ev.preventDefault();
      sendCtrl('toggle');
    } else if (ev.key === ']') {
      sendCtrl('next');
    } else if (ev.key === '[') {
      sendCtrl('previous');
    } else if (ev.key === 'ArrowDown' && muActiveTab === 'search' && muSearchItems.length) {
      ev.preventDefault();
      muKbIdx = Math.min(muSearchItems.length - 1, muKbIdx + 1);
      paintKbSel();
    } else if (ev.key === 'ArrowUp' && muActiveTab === 'search' && muSearchItems.length) {
      ev.preventDefault();
      muKbIdx = Math.max(0, muKbIdx - 1);
      paintKbSel();
    } else if (ev.key === 'Enter' && muActiveTab === 'search' && muSearchItems.length) {
      ev.preventDefault();
      playOrQueueSearchItem(muKbIdx, ev.shiftKey ? 'next' : 'now');
    } else if (ev.key >= '1' && ev.key <= '6' && !ev.ctrlKey && !ev.metaKey && !ev.altKey) {
      const qBtns = muQuickGrid ? muQuickGrid.querySelectorAll('[data-qmix]') : [];
      const qb = qBtns[Number(ev.key) - 1];
      if (qb) qb.click();
    }
  });

  // Auto-hide immediately when form replay overlay activates
  if (wbReplay && typeof MutationObserver !== 'undefined') {
    new MutationObserver(() => {
      if (!wbReplay.hidden && muOpen) closeMusic();
    }).observe(wbReplay, { attributes: true, attributeFilter: ['hidden'] });
  }

  // Tabs & transport
  document.querySelectorAll('.mu-tab-btn').forEach((b) => {
    b.addEventListener('click', () => switchTab(b.getAttribute('data-mu-tab')));
  });
  if (muTargetSeg) {
    muTargetSeg.querySelectorAll('[data-mu-tgt]').forEach((b) => {
      b.addEventListener('click', async () => {
        const tgt = b.getAttribute('data-mu-tgt');
        resetAutoHide();
        muTargetSeg.querySelectorAll('[data-mu-tgt]').forEach((btn) => {
          btn.classList.toggle('act', btn.getAttribute('data-mu-tgt') === tgt);
        });
        if (muStatus) { muStatus.textContent = 'Switching'; muStatus.className = 'mu-st idle'; }
        const r = await apiReq('POST', '/target', { target: tgt }).catch((e) => ({ ok: false, data: { error: String(e) } }));
        if (!r.ok) {
          setErr(r.data.error || 'Could not switch target');
          fetchState();
        } else {
          setErr('');
          setMsg(muSearchMsg, '');
          const isCube = tgt === 'cube';
          if (muLike) muLike.hidden = false;
          if (muDislike) muDislike.hidden = false;
          if (muShuffle) muShuffle.hidden = isCube;
          if (muDenonVol) muDenonVol.hidden = !isCube;
          if (muVolWrap) muVolWrap.hidden = isCube;
          if (muSkipAd) muSkipAd.hidden = true;
          if (muLaunchBtn) muLaunchBtn.textContent = isCube ? 'Launch YouTube' : 'Launch YT Music';
          fetchState(false);
          if (isCube) fetchDenonVol(true);
        }
      });
    });
  }
  if (muGearBtn) {
    muGearBtn.addEventListener('click', () => {
      switchTab(muActiveTab === 'settings' ? (muPrevTab || 'search') : 'settings');
    });
  }
  if (wbNpPill) {
    wbNpPill.addEventListener('click', () => openMusic('queue'));
  }
  muPrev.addEventListener('click', () => sendCtrl('previous'));
  muPlay.addEventListener('click', () => {
    const isCube = !!(muState && muState.target === 'cube');
    const hasSong = !!(muState && muState.song && muState.song.videoId);
    if (isCube && !hasSong) {
      setMsg(muQuickMsg, 'Starting fresh Gym Mix on Fire TV Cube...');
    }
    sendCtrl('toggle');
  });
  muNext.addEventListener('click', () => sendCtrl('next'));
  if (muSkipAd) muSkipAd.addEventListener('click', () => sendCtrl('skip_ad'));
  muLike.addEventListener('click', async () => {
    resetAutoHide();
    const r = await apiReq('POST', '/like', {}).catch((e) => ({ ok: false, data: { error: String(e) } }));
    if (!r.ok) setErr(r.data.error || 'Like failed');
    else {
      setErr('');
      muLike.classList.toggle('grn', !!r.data.liked);
      setMsg(muQuickMsg, r.data.liked ? '👍 Saved to Gym Bangers' : 'Removed from liked tracks');
      setTimeout(() => fetchState(false), 300);
    }
  });
  if (muDislike) {
    muDislike.addEventListener('click', async () => {
      resetAutoHide();
      setMsg(muQuickMsg, 'Skipping & banning track...');
      const r = await apiReq('POST', '/dislike', { skip: true }).catch((e) => ({ ok: false, data: { error: String(e) } }));
      if (!r.ok) { setMsg(muQuickMsg, ''); setErr(r.data.error || 'Ban failed'); }
      else {
        setErr('');
        setMsg(muQuickMsg, '👎 Skipped & banned from future mixes');
        setTimeout(() => fetchState(false), 700);
      }
    });
  }
  if (muSimilar) {
    muSimilar.addEventListener('click', async () => {
      resetAutoHide();
      muSimilar.disabled = true;
      setMsg(muQuickMsg, '✨ Building 10 similar tracks...');
      try {
        const r = await apiReq('POST', '/similar', { count: 10 }).catch((e) => ({ ok: false, data: { error: String(e) } }));
        if (!r.ok) { setMsg(muQuickMsg, ''); setErr(r.data.error || 'Similar mix failed'); }
        else { setErr(''); setMsg(muQuickMsg, r.data.message || 'Playing similar mix!'); setTimeout(() => fetchState(false), 900); }
      } finally {
        muSimilar.disabled = false;
      }
    });
  }
  if (muDenonVol) {
    muDenonVol.querySelectorAll('[data-dvol]').forEach((b) => {
      b.addEventListener('click', () => stepDenonVol(Number(b.getAttribute('data-dvol'))));
    });
  }
  if (muDenonMute) muDenonMute.addEventListener('click', toggleDenonMute);
  if (muSetOpenGym) {
    muSetOpenGym.addEventListener('change', () => saveSettingsPatch({ openGymMix: muSetOpenGym.value }, 'Open Gym music updated.'));
  }
  if (muSetAutoHide) {
    muSetAutoHide.addEventListener('change', () => saveSettingsPatch({ autoHideSec: Number(muSetAutoHide.value) }, 'Auto-hide timer saved.'));
  }
  if (muSetShowTarget) {
    muSetShowTarget.addEventListener('change', () => saveSettingsPatch({ showTargetToggle: !!muSetShowTarget.checked }, 'Header toggle updated.'));
  }
  if (muSetShowNp) {
    muSetShowNp.addEventListener('change', () => saveSettingsPatch({ showWallboardNowPlaying: !!muSetShowNp.checked }, 'Now-Playing pill updated.'));
  }
  if (muSaveMixesBtn) {
    muSaveMixesBtn.addEventListener('click', () => {
      const rows = muQuickEditList ? muQuickEditList.querySelectorAll('.mu-qedit-row') : [];
      const mixes = [];
      rows.forEach((row) => {
        const id = row.getAttribute('data-qe-id') || ('mix_' + mixes.length);
        const kind = row.getAttribute('data-qe-kind') || 'ai_mix';
        const icon = (row.querySelector('.qe-ico') && row.querySelector('.qe-ico').value || '♫').trim() || '♫';
        const label = (row.querySelector('.qe-lbl') && row.querySelector('.qe-lbl').value || '').trim();
        const query = (row.querySelector('.qe-qry') && row.querySelector('.qe-qry').value || '').trim();
        if (label) mixes.push({ id: id, icon: icon, label: label, query: query, kind: kind, desc: query ? query.slice(0, 34) : 'Fresh 12-video AI mix' });
      });
      if (mixes.length) saveSettingsPatch({ quickMixes: mixes }, 'Quick Mix buttons saved.');
    });
  }
  if (muResetMixesBtn) {
    muResetMixesBtn.addEventListener('click', () => saveSettingsPatch({ resetQuickMixes: true }, 'Quick Mixes reset to defaults.'));
  }
  muShuffle.addEventListener('click', () => sendCtrl('shuffle'));
  muSaveCur.addEventListener('click', () => {
    resetAutoHide();
    const s = muState && muState.song;
    if (s && s.videoId) showSavePicker({ videoId: s.videoId, title: s.title, artist: s.artist, thumb: s.imageSrc, songDuration: s.songDuration });
    else setErr('No song currently playing to save');
  });
  muSeek.addEventListener('click', (ev) => {
    const dur = Number(muState && muState.song && muState.song.songDuration || 0);
    if (dur <= 0) return;
    const rect = muSeek.getBoundingClientRect();
    const pct = Math.max(0, Math.min(1, (ev.clientX - rect.left) / Math.max(1, rect.width)));
    sendCtrl('seek', { seconds: Math.round(pct * dur) });
  });
  muVol.addEventListener('pointerdown', () => { muVolDrag = true; });
  muVol.addEventListener('pointerup', () => { muVolDrag = false; });
  muVol.addEventListener('input', () => {
    resetAutoHide();
    const v = Number(muVol.value);
    muVolVal.textContent = String(v);
    if (muVolDebounce) clearTimeout(muVolDebounce);
    muVolDebounce = setTimeout(() => { sendCtrl('volume', { volume: v }); muVolDrag = false; }, 160);
  });

  muLaunchBtn.addEventListener('click', async () => {
    resetAutoHide();
    const isCube = !!(muState && muState.target === 'cube');
    muLaunchBtn.disabled = true;
    setMsg(muSearchMsg, isCube ? 'Launching YouTube on Fire TV Cube...' : 'Launching YouTube Music...');
    try {
      const r = await apiReq('POST', '/launch').catch((e) => ({ ok: false, data: { error: String(e) } }));
      if (r.ok) { setErr(''); setMsg(muSearchMsg, ''); setTimeout(fetchState, 1200); setTimeout(fetchState, 3000); }
      else { setMsg(muSearchMsg, ''); setErr(r.data.error || 'Launch failed'); }
    } finally {
      muLaunchBtn.disabled = false;
    }
  });
  const isSubmitKey = (ev) => {
    const k = ev && ev.key;
    const kc = ev && (ev.keyCode || ev.which || 0);
    return k === 'Enter' || k === 'NumpadEnter' || k === 'Go' || k === 'Search' || k === 'Next' || kc === 13;
  };
  const markTyping = () => { muTypingUntil = Date.now() + 1500; };
  muSearchBtn.addEventListener('click', doSearch);
  if (muSearchClear) muSearchClear.addEventListener('click', clearSearch);
  muSearchIn.addEventListener('keydown', (ev) => {
    markTyping();
    if (ev.key === 'ArrowDown' && muSearchItems.length) {
      ev.preventDefault();
      muKbIdx = Math.min(muSearchItems.length - 1, muKbIdx + 1);
      paintKbSel();
      return;
    }
    if (ev.key === 'ArrowUp' && muSearchItems.length) {
      ev.preventDefault();
      muKbIdx = Math.max(0, muKbIdx - 1);
      paintKbSel();
      return;
    }
    if (isSubmitKey(ev)) {
      ev.preventDefault();
      muTypingUntil = 0;
      const curQ = (muSearchIn.value || '').trim();
      if (curQ && curQ === muLastSearchQ && muSearchItems.length) {
        playOrQueueSearchItem(muKbIdx, ev.shiftKey ? 'next' : 'now');
      } else {
        doSearch();
      }
    }
  });
  muSearchIn.addEventListener('input', () => {
    markTyping();
    if (muSearchClear) muSearchClear.hidden = !(muSearchIn.value || '').trim() && !muSearchItems.length;
  });
  muAiBtn.addEventListener('click', doAiBuild);
  muAiIn.addEventListener('keydown', (ev) => {
    markTyping();
    if (isSubmitKey(ev)) { ev.preventDefault(); muTypingUntil = 0; doAiBuild(); }
  });
  if (muImportBtn) muImportBtn.addEventListener('click', doImportPlaylist);
  if (muImportUrlIn) {
    muImportUrlIn.addEventListener('keydown', (ev) => {
      markTyping();
      if (isSubmitKey(ev)) { ev.preventDefault(); muTypingUntil = 0; doImportPlaylist(); }
    });
  }
  muNewPlBtn.addEventListener('click', doCreatePl);
  muNewPlIn.addEventListener('keydown', (ev) => {
    markTyping();
    if (isSubmitKey(ev)) { ev.preventDefault(); muTypingUntil = 0; doCreatePl(); }
  });
  muClearQ.addEventListener('click', () => sendCtrl('clear'));

  // Standalone desktop/taskbar app mode (?music=1 or /music)
  if (isMusicSolo) {
    document.body.classList.add('mu-solo');
    document.title = 'Armory Music';
    openMusic('search');
  } else if (!isLocalPreview && wbNpPill) {
    // Lightweight background check for the subtle main-Wallboard Now-Playing pill (when sidebar is closed)
    const bgNpPoll = async () => {
      if (muOpen || !muShowNpSetting || document.hidden) return;
      if (wbReplay && !wbReplay.hidden) { wbNpPill.hidden = true; return; }
      try {
        const r = await apiReq('GET', '/state');
        if (r.ok) {
          muState = r.data;
          updateWallboardNpPill(r.data);
        }
      } catch {}
    };
    setTimeout(bgNpPoll, 2500);
    setInterval(bgNpPoll, 10000);
  }
})();
</script>
</body>
</html>`;
