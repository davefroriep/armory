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
  body.wb-has-dock .wrap { padding-bottom:46px; }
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
  .s-slots { display:flex; align-items:center; gap:8px; flex-wrap:nowrap; min-width:0; overflow:hidden; padding:4px 6px; margin:-4px -6px; font-variant-numeric:tabular-nums; }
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
  .cw-gate.info { background:rgba(56,189,248,.16); border-color:var(--blue); color:#7dd3fc; }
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
  .mu-backdrop { position:fixed; inset:0; z-index:60; background:#070b12; }
  .mu-panel { position:fixed; inset:0; width:100vw; height:100dvh; z-index:61; background:#0b1220; display:flex; flex-direction:column; color:var(--txt); contain:layout style paint; }
  .mu-panel[hidden], .mu-backdrop[hidden] { display:none !important; }
  body.mu-fs-open #app, body.mu-fs-open #recHalo, body.mu-fs-open #clipLayer, body.mu-fs-open #wbNpPill, body.mu-fs-open #wbFinPill, body.mu-fs-open #wbRoomBg, body.mu-fs-open #muBackdrop { display:none !important; }
  .mu-hdr { display:flex; align-items:center; gap:10px; padding:10px 16px; border-bottom:1px solid var(--line); background:var(--card); flex-shrink:0; flex-wrap:nowrap; position:relative; z-index:40; contain:layout style; }
  .mu-hdr-l { display:flex; align-items:center; gap:8px; flex-shrink:0; }
  .mu-hdr-l b { font-size:15px; letter-spacing:.09em; white-space:nowrap; }
  .mu-nav { display:flex; align-items:center; gap:5px; flex-shrink:0; overflow-x:auto; scrollbar-width:none; }
  .mu-nav::-webkit-scrollbar { display:none; }
  .mu-nav-btn { background:transparent; border:1px solid transparent; color:var(--mut); border-radius:999px; padding:5px 11px; font-size:12.5px; font-weight:700; cursor:pointer; white-space:nowrap; flex-shrink:0; transition:transform .07s ease, background .1s ease, border-color .1s ease; }
  .mu-nav-btn:hover { color:#fff; background:rgba(56,189,248,.12); border-color:rgba(56,189,248,.34); }
  .mu-nav-btn:active, .mu-nav-btn.mu-clicked { transform:translateY(1.5px) scale(.96); background:rgba(56,189,248,.28); border-color:var(--blue); color:#fff; }
  .mu-nav-btn.act { background:rgba(56,189,248,.2); border-color:rgba(56,189,248,.6); color:#e0f2fe; }
  .mu-hdr-search { position:relative; flex:1; min-width:170px; max-width:410px; display:flex; align-items:center; gap:6px; margin-left:auto; }
  .mu-hdr-in-wrap { position:relative; flex:1; min-width:0; display:flex; align-items:center; }
  .mu-hdr-in { width:100%; background:#080e1a; color:#fff; border:1px solid var(--line); border-radius:9px; padding:6px 28px 6px 11px; font-size:13px; outline:none; min-width:0; }
  .mu-hdr-in:focus { border-color:var(--blue); background:#060c17; }
  .mu-hdr-clr { position:absolute; right:5px; top:50%; transform:translateY(-50%); background:transparent; border:0; color:var(--mut); font-size:13px; font-weight:800; cursor:pointer; padding:2px 5px; border-radius:6px; line-height:1; }
  .mu-hdr-clr:hover { color:#fff; background:rgba(148,163,184,.18); }
  .mu-hdr-clr[hidden] { display:none !important; }
  .mu-hdr-sug { position:absolute; top:calc(100% + 6px); left:0; right:0; z-index:95; border:1.5px solid rgba(56,189,248,.65); margin-top:0 !important; }
  .mu-hdr-r { display:flex; align-items:center; gap:6px; flex-shrink:0; }
  .mu-btn.mix { border-color:rgba(245,158,11,.55); background:rgba(245,158,11,.14); color:#fde68a; }
  .mu-btn.mix:hover { border-color:#fbbf24; background:rgba(245,158,11,.24); color:#fff; }
  .mu-st { font-size:11px; font-weight:800; letter-spacing:.06em; padding:3px 9px; border-radius:999px; text-transform:uppercase; border:1px solid var(--line); color:var(--mut); background:var(--card2); white-space:nowrap; }
  .mu-st.on { color:#86efac; border-color:rgba(34,197,94,.45); background:rgba(34,197,94,.12); }
  .mu-st.idle { color:#fde68a; border-color:rgba(245,158,11,.5); background:rgba(245,158,11,.14); }
  .mu-st.off { color:#fca5a5; border-color:rgba(239,68,68,.5); background:rgba(127,29,29,.28); }
  .mu-sec-hdr { display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap; }
  .mu-sec-lnk { background:transparent; border:0; color:#7dd3fc; font-size:12px; font-weight:700; cursor:pointer; padding:2px 4px; border-radius:6px; transition:transform .07s ease; }
  .mu-sec-lnk:hover { color:#fff; text-decoration:underline; }
  .mu-sec-lnk:active, .mu-sec-lnk.mu-clicked { transform:translateY(1px) scale(.96); color:#fff; }
  .mu-chips { display:flex; flex-wrap:wrap; gap:6px; }
  .mu-chip { background:var(--card2); border:1px solid var(--line); border-left:3px solid var(--chip-c, var(--blue)); border-radius:999px; padding:5px 12px; color:#e2e8f0; font-size:12.5px; font-weight:700; cursor:pointer; white-space:nowrap; display:inline-flex; align-items:center; gap:5px; transition:transform .07s ease, background .1s ease; }
  .mu-chip:hover { border-color:var(--blue); background:#192840; color:#fff; }
  .mu-chip:active, .mu-chip.mu-clicked { transform:translateY(1.5px) scale(.96); background:rgba(56,189,248,.26); color:#fff; }
  .mu-chip.act { background:rgba(56,189,248,.22); border-color:var(--blue); color:#fff; }
  .mu-cgrid { display:grid; grid-template-columns:repeat(auto-fill,minmax(144px,1fr)); gap:9px; }
  .mu-ccard { position:relative; background:var(--card2); border:1px solid var(--line); border-radius:11px; padding:7px; text-align:left; cursor:pointer; display:flex; flex-direction:column; gap:6px; color:var(--txt); min-width:0; contain:layout style paint; content-visibility:auto; contain-intrinsic-size:auto 210px; transition:transform .08s ease, background .1s ease, border-color .1s ease; }
  .mu-ccard:hover { border-color:var(--blue); background:#192840; }
  .mu-ccard:active, .mu-ccard.mu-clicked { transform:translateY(1.5px) scale(.98); background:rgba(56,189,248,.2); border-color:#7dd3fc; }
  .mu-ccard-img { position:relative; width:100%; aspect-ratio:1/1; border-radius:8px; background:#080e1a; overflow:hidden; display:flex; align-items:center; justify-content:center; color:var(--mut); font-size:24px; }
  .mu-ccard-img img { width:100%; height:100%; object-fit:cover; display:block; }
  .mu-ccard-play { position:absolute; right:6px; bottom:6px; width:30px; height:30px; border-radius:999px; border:1.5px solid rgba(56,189,248,.85); background:#0b1220; color:#e0f2fe; font-size:12px; font-weight:900; display:flex; align-items:center; justify-content:center; cursor:pointer; transition:transform .07s ease, background .1s ease; }
  .mu-ccard-play:hover { background:#38bdf8; color:#04101d; border-color:#fff; }
  .mu-ccard-play:active, .mu-ccard-play.mu-clicked { transform:translateY(1.5px) scale(.92); background:#7dd3fc; color:#04101d; }
  .mu-ccard b { font-size:12.5px; font-weight:700; line-height:1.2; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }
  .mu-ccard span { font-size:11px; color:var(--mut); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .mu-btn { background:var(--card2); color:var(--txt); border:1px solid var(--line); border-radius:10px; padding:7px 12px; font-size:13px; font-weight:700; cursor:pointer; white-space:nowrap; display:inline-flex; align-items:center; justify-content:center; gap:5px; transition:transform .07s ease, background .1s ease, border-color .1s ease; }
  .mu-btn:hover:not(:disabled) { border-color:var(--blue); background:#1c2e4a; color:#fff; }
  .mu-btn:active:not(:disabled), .mu-btn.mu-clicked:not(:disabled) { transform:translateY(1.5px) scale(.95); background:rgba(56,189,248,.32); border-color:#7dd3fc; color:#fff; }
  .mu-btn:disabled { opacity:.45; cursor:default; }
  .mu-btn.pri { background:rgba(56,189,248,.18); border-color:rgba(56,189,248,.55); color:#e0f2fe; }
  .mu-btn.pri:hover:not(:disabled) { background:rgba(56,189,248,.3); }
  .mu-btn.grn { background:rgba(34,197,94,.18); border-color:rgba(34,197,94,.55); color:#dcfce7; }
  .mu-btn.dng { background:rgba(239,68,68,.15); border-color:rgba(239,68,68,.45); color:#fecaca; }
  .mu-btn.dng:active:not(:disabled), .mu-btn.dng.mu-clicked:not(:disabled) { background:rgba(239,68,68,.38); border-color:#fca5a5; color:#fff; }
  .mu-btn.pin { border-color:rgba(245,158,11,.6); background:rgba(245,158,11,.16); color:#fde68a; }
  .mu-btn.sm { padding:5px 9px; font-size:12px; border-radius:8px; }
  .mu-err { padding:8px 16px; background:rgba(239,68,68,.16); border-bottom:1px solid rgba(239,68,68,.4); color:#fecaca; font-size:13px; font-weight:600; flex-shrink:0; }
  .mu-now { display:flex; align-items:center; gap:14px; padding:10px 16px; border-bottom:1px solid var(--line); background:#101929; flex-shrink:0; flex-wrap:wrap; contain:layout style paint; }
  .mu-art { width:58px; height:58px; border-radius:11px; background:var(--card2); border:1px solid var(--line); object-fit:cover; flex-shrink:0; display:flex; align-items:center; justify-content:center; color:var(--mut); font-size:24px; overflow:hidden; }
  .mu-art img { width:100%; height:100%; object-fit:cover; display:block; }
  .mu-meta { flex:1; min-width:200px; display:flex; flex-direction:column; gap:4px; }
  .mu-title { font-size:16px; font-weight:800; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .mu-artist { font-size:12.5px; color:var(--mut); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .mu-seek-row { display:flex; align-items:center; gap:8px; font-size:11.5px; color:var(--mut); font-variant-numeric:tabular-nums; }
  .mu-seek { flex:1; height:7px; border-radius:999px; background:#1c2940; cursor:pointer; position:relative; overflow:hidden; }
  .mu-seek-fill { position:absolute; inset:0; width:100%; transform-origin:left center; transform:scaleX(0); background:var(--blue); border-radius:999px; pointer-events:none; }
  .mu-ctrl { display:flex; align-items:center; gap:5px; flex-wrap:wrap; width:100%; }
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
  .wb-np { position:fixed; left:14px; bottom:10px; z-index:44; max-width:min(540px,64vw); display:inline-flex; align-items:center; gap:7px; padding:5px 11px; border-radius:999px; border:1px solid rgba(56,189,248,.35); background:rgba(11,18,32,.88); color:#cbd5e1; font-size:12px; font-weight:700; cursor:pointer; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .wb-np[hidden] { display:none !important; }
  .wb-np:hover { border-color:var(--blue); color:#fff; }
  .wb-np b { color:#7dd3fc; font-weight:800; flex-shrink:0; }
  .wb-np span { overflow:hidden; text-overflow:ellipsis; min-width:0; }
  .wb-np-vol { font-style:normal; flex-shrink:0; padding-left:8px; margin-left:2px; border-left:1px solid rgba(148,163,184,.3); color:#e0f2fe; font-weight:800; font-variant-numeric:tabular-nums; }
  .wb-np-vol.duck { color:#fde68a; }
  .wb-np-vol.mute { color:#fca5a5; }
  .wb-np-vol[hidden] { display:none !important; }
  .wb-fin { position:fixed; right:14px; bottom:10px; z-index:44; display:inline-flex; align-items:center; gap:7px; padding:5px 11px; border-radius:999px; border:1px solid rgba(34,197,94,.45); background:rgba(11,18,32,.88); color:#bbf7d0; font-size:12px; font-weight:700; cursor:pointer; white-space:nowrap; }
  .wb-fin[hidden] { display:none !important; }
  .wb-fin:hover { border-color:#4ade80; color:#fff; background:rgba(20,83,45,.88); }
  .wb-fin b { color:#4ade80; font-weight:800; flex-shrink:0; }
  .wb-fin.ready { border-color:rgba(74,222,128,.85); background:rgba(20,83,45,.92); color:#ecfdf5; box-shadow:0 0 0 1px rgba(34,197,94,.3); }
  .wb-fin.ready b { color:#86efac; }
  .wb-room-pill { display:inline-flex; align-items:center; justify-content:center; padding:5px 12px; border-radius:999px; border:1px solid rgba(148,163,184,.4); background:var(--card2); color:#e2e8f0; font-size:clamp(13px,1.3vw,17px); font-weight:800; letter-spacing:.04em; cursor:pointer; white-space:nowrap; transition:transform .07s ease, border-color .1s ease, background .1s ease; }
  .wb-room-pill:hover { border-color:var(--blue); color:#fff; background:rgba(56,189,248,.16); }
  .wb-room-pill:active, .wb-room-pill.mu-clicked { transform:translateY(1.5px) scale(.95); background:rgba(56,189,248,.3); border-color:#7dd3fc; color:#fff; }
  .wb-rm-bg { position:fixed; inset:0; z-index:73; background:rgba(3,6,12,.84); display:flex; align-items:center; justify-content:center; padding:12px; }
  .wb-rm-bg[hidden] { display:none !important; }
  .wb-rm-box { width:min(780px,96vw); max-height:92dvh; overflow-y:auto; background:#0b1220; border:1.5px solid #2c4366; border-radius:16px; padding:12px 14px; display:flex; flex-direction:column; gap:9px; color:var(--txt); }
  .wb-rm-hdr { display:flex; align-items:center; justify-content:space-between; gap:10px; }
  .wb-rm-hdr-l { min-width:0; flex:1; }
  .wb-rm-hdr-l b { display:block; font-size:15px; font-weight:900; letter-spacing:.08em; color:var(--blue); }
  .wb-rm-hdr-l span { display:block; font-size:12px; font-weight:700; color:var(--mut); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .wb-rm-hdr-r { display:flex; align-items:center; gap:6px; flex-shrink:0; }
  #wbRmMoreBtn { min-width:74px; text-align:center; }
  .wb-rm-stage { display:grid; }
  .wb-rm-stage > .wb-rm-pane { grid-area:1 / 1; align-self:start; min-width:0; }
  .wb-rm-stage > .wb-rm-pane.wb-rm-hidden { visibility:hidden; pointer-events:none; opacity:0; }
  .wb-rm-grid { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1fr); gap:9px; }
  .wb-rm-col { display:flex; flex-direction:column; gap:9px; min-width:0; }
  .wb-rm-sec { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:9px 10px; display:flex; flex-direction:column; gap:7px; }
  .wb-rm-sec-h { display:flex; align-items:center; justify-content:space-between; gap:8px; font-size:10.5px; font-weight:900; letter-spacing:.09em; color:var(--mut); text-transform:uppercase; }
  .wb-rm-sec-h b { color:#cbd5e1; text-transform:none; letter-spacing:.02em; font-size:11.5px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .wb-rm-sec-hl { display:inline-flex; align-items:baseline; gap:7px; min-width:0; overflow:hidden; }
  .wb-rm-sec-lnk { flex-shrink:0; text-decoration:none; text-transform:none; letter-spacing:0; color:#7dd3fc !important; border-color:rgba(56,189,248,.45) !important; background:rgba(56,189,248,.14) !important; }
  .wb-rm-2 { display:grid; grid-template-columns:1fr 1fr; gap:7px; }
  .wb-rm-3 { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:6px; }
  .wb-rm-4 { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:5px; }
  .wb-rm-big { min-height:38px; padding:7px 10px; border-radius:10px; border:1px solid var(--line); background:var(--card2); color:#e2e8f0; font-size:13px; font-weight:800; cursor:pointer; display:flex; align-items:center; justify-content:space-between; gap:6px; transition:transform .07s ease, background .1s ease, border-color .1s ease; }
  .wb-rm-big:hover:not(:disabled) { border-color:var(--blue); color:#fff; }
  .wb-rm-big:active:not(:disabled), .wb-rm-big.mu-clicked:not(:disabled) { transform:translateY(1.5px) scale(.96); }
  .wb-rm-big em { font-style:normal; font-size:11px; font-weight:900; opacity:.9; }
  .wb-rm-big.lit { background:rgba(245,158,11,.2); border-color:rgba(245,158,11,.6); color:#fde68a; }
  .wb-rm-big.open { background:rgba(34,197,94,.18); border-color:rgba(34,197,94,.58); color:#bbf7d0; }
  .wb-rm-big.close { background:rgba(239,68,68,.15); border-color:rgba(239,68,68,.5); color:#fecaca; }
  .wb-rm-big.armed { background:rgba(239,68,68,.88); border-color:#fca5a5; color:#fff; }
  .wb-rm-fan { min-height:32px; padding:5px 9px; border-radius:9px; border:1px solid var(--line); background:var(--card2); color:#e2e8f0; font-size:12px; font-weight:800; cursor:pointer; display:flex; align-items:center; justify-content:space-between; gap:6px; transition:transform .07s ease; }
  .wb-rm-fan em { font-style:normal; font-size:11px; color:var(--mut); font-weight:800; }
  .wb-rm-fan.on { background:rgba(56,189,248,.22); border-color:var(--blue); color:#e0f2fe; }
  .wb-rm-fan.on em { color:#7dd3fc; }
  .wb-rm-fan.unpaired { opacity:.46; border-style:dashed; cursor:default; color:var(--mut); }
  .wb-rm-vrow { display:flex; align-items:center; gap:5px; }
  .wb-rm-vread { flex:1; text-align:center; background:#080e1a; border:1px solid var(--line); border-radius:9px; padding:4px 6px; font-variant-numeric:tabular-nums; }
  .wb-rm-vread b { display:block; font-size:17px; font-weight:900; line-height:1.1; }
  .wb-rm-vread small { display:block; font-size:10.5px; color:var(--mut); font-weight:700; }
  .wb-rm-disp-row { display:flex; flex-wrap:wrap; align-items:center; gap:6px; background:#080e1a; border:1px solid var(--line); border-radius:9px; padding:6px 8px; }
  .wb-rm-disp-row b { font-size:12.5px; font-weight:800; margin-right:auto; }
  .wb-rm-disp-pair { display:inline-flex; gap:4px; }
  .wb-rm-disp-seg { width:100%; display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:5px; }
  .wb-rm-mnow { font-size:12px; font-weight:700; background:#080e1a; border:1px solid var(--line); border-radius:8px; padding:5px 8px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; color:#e2e8f0; }
  .wb-rm-mrow { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)) minmax(0,1.4fr) repeat(2,minmax(0,1fr)); gap:4px; }
  .wb-rm-toast { font-size:12px; font-weight:700; color:#bae6fd; background:rgba(56,189,248,.12); border:1px solid rgba(56,189,248,.35); border-radius:8px; padding:5px 9px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .wb-rm-toast.err { color:#fecaca; background:rgba(239,68,68,.16); border-color:rgba(239,68,68,.45); }
  .wb-rm-toast[hidden] { display:none !important; }
  .wb-rm-btn-on { background:rgba(56,189,248,.24) !important; border-color:var(--blue) !important; color:#fff !important; }
  @media (max-width:640px) { .wb-rm-grid { grid-template-columns:1fr; } }
  .fin-bg { position:fixed; inset:0; z-index:72; background:rgba(3,6,12,.84); display:flex; align-items:center; justify-content:center; padding:14px; }
  .fin-bg[hidden] { display:none !important; }
  .fin-box { width:min(620px,96vw); max-height:90dvh; overflow-y:auto; background:#0b1220; border:1.5px solid #2c4366; border-radius:16px; padding:16px 18px; display:flex; flex-direction:column; gap:12px; color:var(--txt); }
  .fin-hdr { display:flex; align-items:flex-start; justify-content:space-between; gap:10px; }
  .fin-hdr-l { display:flex; flex-direction:column; gap:3px; min-width:0; }
  .fin-hdr-l b { font-size:19px; font-weight:900; letter-spacing:.02em; color:#fff; }
  .fin-hdr-l span { font-size:12.5px; font-weight:700; color:var(--mut); font-variant-numeric:tabular-nums; }
  .fin-sec-hdr { display:flex; align-items:center; justify-content:space-between; gap:8px; }
  .fin-sec-hdr b { font-size:11px; font-weight:800; letter-spacing:.09em; text-transform:uppercase; color:var(--blue); }
  .fin-sec-hdr span { font-size:11px; color:var(--mut); font-weight:600; }
  .fin-unf { background:rgba(245,158,11,.1); border:1px solid rgba(245,158,11,.42); border-radius:12px; padding:10px 12px; display:flex; flex-direction:column; gap:8px; }
  .fin-unf[hidden] { display:none !important; }
  .fin-unf-msg { font-size:13px; font-weight:700; color:#fde68a; line-height:1.35; }
  .fin-unf-opts { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:7px; }
  .fin-unf-btn { background:var(--card2); border:1.5px solid var(--line); border-radius:10px; padding:8px 9px; color:#e2e8f0; font-size:12.5px; font-weight:800; cursor:pointer; text-align:center; }
  .fin-unf-btn:hover { border-color:var(--blue); color:#fff; }
  .fin-unf-btn.act { border-color:#38bdf8; background:rgba(56,189,248,.22); color:#fff; }
  .fin-unf-btn.dng.act { border-color:#f87171; background:rgba(239,68,68,.24); color:#fecaca; }
  .fin-rpe-grid { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:7px; }
  .fin-rpe-btn { background:var(--card2); border:1.5px solid var(--line); border-radius:11px; padding:9px 8px; color:var(--txt); cursor:pointer; display:flex; flex-direction:column; align-items:center; justify-content:center; gap:2px; text-align:center; }
  .fin-rpe-btn b { font-size:19px; font-weight:900; line-height:1.05; font-variant-numeric:tabular-nums; }
  .fin-rpe-btn span { font-size:11.5px; font-weight:700; color:var(--mut); line-height:1.15; }
  .fin-rpe-btn:hover { border-color:var(--blue); background:#192840; }
  .fin-rpe-btn.on { border-color:#38bdf8; background:rgba(56,189,248,.22); color:#fff; }
  .fin-rpe-btn.on span { color:#e0f2fe; }
  .fin-rpe-btn.r-lo.on { border-color:#4ade80; background:rgba(34,197,94,.22); }
  .fin-rpe-btn.r-mid.on { border-color:#facc15; background:rgba(234,179,8,.22); }
  .fin-rpe-btn.r-hi.on { border-color:#fb923c; background:rgba(249,115,22,.24); }
  .fin-rpe-btn.r-max.on { border-color:#f87171; background:rgba(239,68,68,.26); }
  .fin-status { padding:9px 12px; border-radius:10px; font-size:13px; font-weight:700; border:1px solid var(--line); background:var(--card2); color:#e2e8f0; }
  .fin-status[hidden] { display:none !important; }
  .fin-status.busy { border-color:rgba(56,189,248,.5); background:rgba(56,189,248,.14); color:#bae6fd; }
  .fin-status.ok { border-color:rgba(34,197,94,.55); background:rgba(34,197,94,.16); color:#bbf7d0; }
  .fin-status.warn { border-color:rgba(245,158,11,.55); background:rgba(245,158,11,.16); color:#fde68a; }
  .fin-status.err { border-color:rgba(239,68,68,.55); background:rgba(239,68,68,.18); color:#fecaca; }
  .fin-act { display:flex; gap:8px; flex-wrap:wrap; align-items:center; justify-content:flex-end; margin-top:2px; }
  .fin-act[hidden] { display:none !important; }
  .fin-act .mu-btn { padding:10px 15px; font-size:14px; font-weight:800; }
  .fin-act .mu-btn.grow { flex:1; min-width:170px; }
  .mu-tabs { display:flex; gap:6px; padding:10px 16px; border-bottom:1px solid var(--line); flex-shrink:0; background:var(--card); }
  .mu-tab-btn { flex:1; padding:8px 10px; border-radius:10px; border:1px solid var(--line); background:var(--card2); color:var(--mut); font-size:13px; font-weight:800; cursor:pointer; white-space:nowrap; }
  .mu-tab-btn.active { background:rgba(56,189,248,.18); border-color:var(--blue); color:#fff; }
  .mu-body { flex:1; min-height:0; overflow-y:auto; -webkit-overflow-scrolling:touch; overscroll-behavior:contain; will-change:scroll-position; contain:layout paint; padding:14px 16px; display:flex; flex-direction:column; gap:12px; }
  .mu-scrolling .mu-item, .mu-scrolling .mu-play-hit, .mu-scrolling .mu-ccard, .mu-scrolling .mu-bcard, .mu-scrolling .mu-chip, .mu-scrolling .mu-btn { pointer-events:none; }
  .mu-box { background:var(--card); border:1px solid var(--line); border-radius:14px; padding:12px; display:flex; flex-direction:column; gap:10px; }
  .mu-box-lbl { font-size:11px; font-weight:800; letter-spacing:.08em; text-transform:uppercase; color:var(--blue); }
  .mu-row-in { display:flex; gap:8px; }
  .mu-in { flex:1; min-width:0; background:#080e1a; color:#fff; border:1px solid var(--line); border-radius:10px; padding:9px 12px; font-size:14px; outline:none; }
  .mu-in:focus { border-color:var(--blue); }
  .mu-list { display:flex; flex-direction:column; gap:7px; }
  .mu-item { display:flex; align-items:center; gap:10px; padding:8px 10px; border-radius:11px; background:var(--card2); border:1px solid transparent; min-width:0; contain:layout style paint; content-visibility:auto; contain-intrinsic-size:auto 58px; transition:border-color .1s ease, background .1s ease; }
  .mu-item.sel { border-color:rgba(56,189,248,.65); background:rgba(56,189,248,.14); }
  .mu-play-hit { display:flex; align-items:center; gap:10px; flex:1; min-width:0; cursor:pointer; border-radius:8px; padding:3px 5px; margin:-3px -5px; transition:transform .07s ease, background .1s ease; }
  .mu-play-hit:hover { background:rgba(56,189,248,.13); }
  .mu-play-hit:hover .mu-itxt b { color:#7dd3fc; text-decoration:underline; text-decoration-color:rgba(125,211,252,.55); text-underline-offset:2px; }
  .mu-play-hit:hover .mu-ithumb { border:1.5px solid var(--blue); }
  .mu-play-hit.is-track:hover .mu-ithumb::after { content:'▶'; position:absolute; inset:0; background:rgba(7,11,18,.62); color:#fff; font-size:15px; font-weight:900; display:flex; align-items:center; justify-content:center; padding-left:2px; }
  .mu-play-hit.is-browse:hover .mu-ithumb::after { content:'▸'; position:absolute; inset:0; background:rgba(7,11,18,.52); color:#7dd3fc; font-size:18px; font-weight:900; display:flex; align-items:center; justify-content:center; }
  .mu-play-hit:active, .mu-play-hit.mu-clicked { transform:translateY(1.5px) scale(.985); background:rgba(56,189,248,.26); }
  .mu-play-hit:active .mu-itxt b, .mu-play-hit.mu-clicked .mu-itxt b { color:#fff; }
  @supports selector(:has(*)) {
    .mu-play-hit:has(.mu-artist-lnk:hover) { background:transparent; transform:none; }
    .mu-play-hit:has(.mu-artist-lnk:hover) .mu-itxt b { color:inherit; text-decoration:none; }
    .mu-play-hit:has(.mu-artist-lnk:hover) .mu-ithumb { border:none; }
    .mu-play-hit:has(.mu-artist-lnk:hover) .mu-ithumb::after { display:none; content:none; }
  }
  .mu-ithumb { position:relative; width:40px; height:40px; border-radius:7px; background:#0a101d; object-fit:cover; flex-shrink:0; display:flex; align-items:center; justify-content:center; color:var(--mut); font-size:14px; overflow:hidden; }
  .mu-ithumb img { width:100%; height:100%; object-fit:cover; display:block; }
  .mu-itxt { flex:1; min-width:0; cursor:pointer; }
  .mu-itxt b { display:block; font-size:14px; font-weight:700; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; transition:color .1s ease; }
  .mu-itxt span { display:block; font-size:12px; color:var(--mut); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .mu-row-chev { color:var(--mut); font-size:16px; font-weight:800; padding:0 4px; flex-shrink:0; }
  .mu-play-hit:hover ~ .mu-row-chev, .mu-item:hover .mu-row-chev { color:#7dd3fc; }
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
  .mu-sug-box { display:flex; flex-direction:column; background:#080e1a; border:1px solid rgba(56,189,248,.45); border-radius:10px; overflow:hidden; margin-top:-4px; }
  .mu-sug-box[hidden] { display:none !important; }
  .mu-sug-item { background:transparent; border:0; border-bottom:1px solid rgba(30,43,66,.7); color:#e2e8f0; text-align:left; padding:8px 12px; font-size:13px; font-weight:600; cursor:pointer; display:flex; align-items:center; gap:8px; }
  .mu-sug-item:last-child { border-bottom:0; }
  .mu-sug-item:hover, .mu-sug-item.act { background:rgba(56,189,248,.18); color:#fff; }
  .mu-filters { display:flex; gap:5px; overflow-x:auto; padding-bottom:2px; scrollbar-width:none; }
  .mu-filters::-webkit-scrollbar { display:none; }
  .mu-fpill { background:var(--card2); border:1px solid var(--line); color:var(--mut); border-radius:999px; padding:4px 11px; font-size:12px; font-weight:700; cursor:pointer; white-space:nowrap; flex-shrink:0; transition:transform .07s ease, background .1s ease; }
  .mu-fpill:hover { border-color:var(--blue); color:#fff; }
  .mu-fpill:active, .mu-fpill.mu-clicked { transform:translateY(1.5px) scale(.96); background:rgba(56,189,248,.28); color:#fff; }
  .mu-fpill.act { background:rgba(56,189,248,.22); border-color:var(--blue); color:#e0f2fe; }
  .mu-artist-lnk { color:#93c5fd; cursor:pointer; text-decoration:none; padding:1px 3px; border-radius:4px; display:inline-block; transition:transform .07s ease, background .1s ease; }
  .mu-artist-lnk:hover { text-decoration:underline; color:#fff; background:rgba(147,197,253,.14); }
  .mu-artist-lnk:active, .mu-artist-lnk.mu-clicked { transform:translateY(1px) scale(.96); background:rgba(56,189,248,.32); color:#fff; }
  .mu-ithumb.round { border-radius:50%; }
  .mu-drag { color:var(--mut); cursor:grab; font-size:14px; padding:2px 4px; user-select:none; flex-shrink:0; line-height:1; }
  .mu-drag:active { cursor:grabbing; }
  .mu-item.dragging { opacity:.45; }
  .mu-item.drag-over-top { border-top:2px solid var(--blue); }
  .mu-item.drag-over-bot { border-bottom:2px solid var(--blue); }
  .mu-col-left { display:flex; flex-direction:column; gap:10px; min-width:0; }
  .mu-browse-hdr { display:flex; align-items:center; gap:8px; justify-content:space-between; padding-bottom:8px; border-bottom:1px solid var(--line); }
  .mu-bhero { display:flex; align-items:center; gap:14px; flex-wrap:wrap; }
  .mu-bhero-img { width:74px; height:74px; border-radius:12px; background:var(--card2); border:1px solid var(--line); overflow:hidden; flex-shrink:0; display:flex; align-items:center; justify-content:center; font-size:28px; color:var(--mut); }
  .mu-bhero-img.round { border-radius:50%; }
  .mu-bhero-img img { width:100%; height:100%; object-fit:cover; display:block; }
  .mu-bhero-meta { flex:1; min-width:160px; display:flex; flex-direction:column; gap:4px; }
  .mu-bhero-meta b { font-size:18px; font-weight:800; line-height:1.15; }
  .mu-bhero-meta span { font-size:12.5px; color:var(--mut); }
  .mu-bhero-act { display:flex; gap:6px; flex-wrap:wrap; margin-top:4px; }
  .mu-bgrid { display:grid; grid-template-columns:repeat(auto-fill,minmax(122px,1fr)); gap:8px; }
  .mu-bcard { background:var(--card2); border:1px solid var(--line); border-radius:10px; padding:7px; text-align:left; cursor:pointer; display:flex; flex-direction:column; gap:5px; color:var(--txt); min-width:0; contain:layout style paint; content-visibility:auto; contain-intrinsic-size:auto 175px; transition:transform .08s ease, background .1s ease, border-color .1s ease; }
  .mu-bcard:hover { border-color:var(--blue); background:#192840; }
  .mu-bcard:active, .mu-bcard.mu-clicked { transform:translateY(1.5px) scale(.98); background:rgba(56,189,248,.22); border-color:#7dd3fc; }
  .mu-bcard-img { width:100%; aspect-ratio:1/1; border-radius:7px; background:#080e1a; overflow:hidden; display:flex; align-items:center; justify-content:center; color:var(--mut); font-size:20px; }
  .mu-bcard-img img { width:100%; height:100%; object-fit:cover; display:block; }
  .mu-bcard b { font-size:12.5px; font-weight:700; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .mu-bcard span { font-size:11px; color:var(--mut); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .mu-rchips { display:flex; flex-wrap:wrap; gap:6px; }
  .mu-rchip { background:var(--card2); border:1px solid var(--line); border-radius:999px; padding:5px 11px; color:#e2e8f0; font-size:12px; font-weight:700; cursor:pointer; transition:transform .07s ease, background .1s ease; }
  .mu-rchip:hover { border-color:var(--blue); background:#192840; color:#fff; }
  .mu-rchip:active, .mu-rchip.mu-clicked { transform:translateY(1.5px) scale(.96); background:rgba(56,189,248,.28); color:#fff; }

  /* Interactive main Wallboard workout controls */
  .s-row.wb-kb-row { border-color:rgba(34,211,238,.85) !important; box-shadow:inset 4px 0 0 #22d3ee, 0 0 0 1px rgba(34,211,238,.35); }
  .wb-kb-fld { box-shadow:inset 0 0 0 2px #22d3ee; padding:1px 6px; border-radius:8px; background:rgba(34,211,238,.18) !important; color:#fff !important; }
  .wb-edit-badge { font-size:clamp(12px,1.2vw,16px); font-weight:800; color:#67e8f9; background:rgba(34,211,238,.16); border:1px solid rgba(34,211,238,.55); padding:2px 8px; border-radius:8px; white-space:nowrap; }
  .s-cam-ic.ready { cursor:pointer; pointer-events:auto; }
  .s-cam-ic.ready:hover { border-color:#fff; background:rgba(56,189,248,.34); color:#fff; }
  .clip-el.ready { cursor:pointer; pointer-events:auto; }
  .wb-chk { cursor:pointer; }
  .st-menu-btn { background:var(--card); color:var(--mut); border:1px solid var(--line); border-radius:8px; padding:3px 9px; font-size:clamp(14px,1.4vw,19px); font-weight:900; line-height:1; cursor:pointer; flex-shrink:0; }
  .st-menu-btn:hover { border-color:var(--blue); color:#fff; background:rgba(56,189,248,.16); }
  .wb-ex-menu { position:fixed; z-index:55; min-width:205px; background:#0d1626; border:1.5px solid #2c4366; border-radius:12px; padding:6px; display:flex; flex-direction:column; gap:4px; }
  .wb-ex-menu[hidden] { display:none !important; }
  .wb-ex-menu button { background:transparent; border:1px solid transparent; color:var(--txt); border-radius:8px; padding:8px 11px; text-align:left; font-size:14px; font-weight:700; cursor:pointer; display:flex; align-items:center; gap:8px; }
  .wb-ex-menu button:hover { background:rgba(56,189,248,.18); border-color:rgba(56,189,248,.4); color:#fff; }
  .wb-ex-menu button.dng:hover { background:rgba(239,68,68,.18); border-color:rgba(239,68,68,.4); color:#fecaca; }
  .wb-modal-bg { position:fixed; inset:0; z-index:58; background:rgba(3,6,12,.8); display:flex; align-items:center; justify-content:center; padding:16px; }
  .wb-modal-bg[hidden] { display:none !important; }
  .wb-modal { width:min(560px,96vw); max-height:82dvh; background:#0b1220; border:1.5px solid #2b4265; border-radius:16px; padding:14px 16px; display:flex; flex-direction:column; gap:10px; color:var(--txt); }
  .wb-modal-hdr { display:flex; align-items:center; justify-content:space-between; gap:10px; }
  .wb-modal-hdr b { font-size:17px; font-weight:800; }
  .wb-modal-list { flex:1; min-height:0; overflow-y:auto; display:flex; flex-direction:column; gap:5px; max-height:52dvh; }
  .wb-ex-opt { background:var(--card2); border:1px solid var(--line); border-radius:10px; padding:8px 11px; color:var(--txt); text-align:left; cursor:pointer; display:flex; align-items:center; justify-content:space-between; gap:8px; }
  .wb-ex-opt:hover, .wb-ex-opt.act { border-color:var(--blue); background:rgba(56,189,248,.18); color:#fff; }
  .wb-ex-opt b { font-size:14px; font-weight:700; }
  .wb-ex-opt span { font-size:11.5px; color:var(--mut); text-transform:uppercase; }
  .wb-cmd-toast { position:fixed; left:50%; bottom:16px; transform:translateX(-50%); z-index:85; padding:8px 16px; border-radius:999px; background:rgba(11,18,32,.96); border:1.5px solid var(--blue); color:#e0f2fe; font-size:14px; font-weight:800; pointer-events:none; max-width:90vw; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .wb-cmd-toast.err { border-color:var(--red); color:#fecaca; }
  .wb-cmd-toast[hidden] { display:none !important; }

  /* F4 e1RM + Standard Calculator popup */
  .calc-bg { position:fixed; inset:0; z-index:75; background:rgba(3,6,12,.82); display:flex; align-items:center; justify-content:center; padding:14px; }
  .calc-bg[hidden] { display:none !important; }
  .calc-box { width:min(520px,96vw); background:#0b1220; border:1.5px solid #2c4366; border-radius:16px; padding:14px 16px; display:flex; flex-direction:column; gap:11px; color:var(--txt); }
  .calc-hdr { display:flex; align-items:center; justify-content:space-between; gap:8px; }
  .calc-hdr b { font-size:16px; letter-spacing:.06em; }
  .calc-tabs { display:inline-flex; background:var(--card2); border:1px solid var(--line); border-radius:9px; overflow:hidden; }
  .calc-tabs button { background:transparent; border:0; color:var(--mut); padding:5px 12px; font-size:12.5px; font-weight:800; cursor:pointer; }
  .calc-tabs button.act { background:rgba(56,189,248,.22); color:#e0f2fe; }
  .e1rm-inputs { display:grid; grid-template-columns:1fr 1fr; gap:10px; }
  .e1rm-field { display:flex; flex-direction:column; gap:4px; }
  .e1rm-field label { font-size:11px; font-weight:800; letter-spacing:.08em; text-transform:uppercase; color:var(--blue); }
  .e1rm-field input { background:#080e1a; color:#fff; border:1.5px solid var(--line); border-radius:10px; padding:9px 12px; font-size:20px; font-weight:900; font-variant-numeric:tabular-nums; outline:none; width:100%; }
  .e1rm-field input:focus { border-color:var(--blue); }
  .e1rm-avg { display:flex; align-items:baseline; justify-content:space-between; gap:10px; padding:10px 14px; border-radius:12px; background:rgba(56,189,248,.14); border:1.5px solid rgba(56,189,248,.5); }
  .e1rm-avg small { font-size:11.5px; font-weight:800; letter-spacing:.08em; text-transform:uppercase; color:#93c5fd; }
  .e1rm-avg b { font-size:32px; font-weight:900; font-variant-numeric:tabular-nums; color:#fff; line-height:1; }
  .e1rm-algos { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:8px; }
  .e1rm-algo { background:var(--card2); border:1px solid var(--line); border-radius:11px; padding:9px 10px; text-align:center; display:flex; flex-direction:column; gap:2px; }
  .e1rm-algo small { font-size:11px; font-weight:800; letter-spacing:.06em; text-transform:uppercase; color:var(--mut); }
  .e1rm-algo b { font-size:22px; font-weight:900; font-variant-numeric:tabular-nums; color:#fff; }
  .e1rm-algo em { font-style:normal; font-size:10.5px; color:var(--mut); }
  .e1rm-pcts { display:grid; grid-template-columns:repeat(6,minmax(0,1fr)); gap:5px; }
  .e1rm-pct { background:#080e1a; border:1px solid var(--line); border-radius:8px; padding:5px 4px; text-align:center; font-variant-numeric:tabular-nums; }
  .e1rm-pct small { display:block; font-size:10px; font-weight:700; color:var(--mut); }
  .e1rm-pct b { display:block; font-size:13.5px; font-weight:800; color:#bae6fd; }
  .calc-disp { background:#080e1a; border:1.5px solid var(--line); border-radius:11px; padding:10px 14px; text-align:right; font-variant-numeric:tabular-nums; }
  .calc-expr { font-size:12px; color:var(--mut); min-height:16px; }
  .calc-val { font-size:30px; font-weight:900; color:#fff; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .calc-keys { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:7px; }
  .calc-key { background:var(--card2); border:1px solid var(--line); border-radius:10px; padding:11px 8px; color:#fff; font-size:17px; font-weight:800; cursor:pointer; }
  .calc-key:hover { border-color:var(--blue); background:#192840; }
  .calc-key.op { background:rgba(56,189,248,.16); border-color:rgba(56,189,248,.45); color:#bae6fd; }
  .calc-key.eq { background:rgba(34,197,94,.22); border-color:rgba(34,197,94,.55); color:#dcfce7; }
  .calc-key.clr { background:rgba(239,68,68,.15); border-color:rgba(239,68,68,.42); color:#fecaca; }

  body.mu-solo { background:#070b12; }
  body.mu-solo #app, body.mu-solo #recHalo, body.mu-solo #clipLayer, body.mu-solo #wbReplay, body.mu-solo #ptt, body.mu-solo #wbNpPill, body.mu-solo #wbFinPill, body.mu-solo #wbFinBg, body.mu-solo #wbRoomBg, body.mu-solo #muEdge, body.mu-solo #muTab, body.mu-solo #muBackdrop, body.mu-solo #muPinBtn, body.mu-solo #wbExMenu, body.mu-solo #wbExModalBg { display:none !important; }
  body.mu-solo .mu-panel { position:fixed; inset:0; width:100vw; max-width:1360px; margin:0 auto; border-left:1px solid var(--line); border-right:1px solid var(--line); }
  @media (min-width:1080px) {
    .mu-now { flex-wrap:nowrap; }
    .mu-ctrl { width:auto; flex-shrink:0; flex-wrap:nowrap; }
    .mu-dvol { margin-left:4px; }
  }
  @media (min-width:960px) {
    .mu-tabs { display:none !important; }
    #muTabQueueBtn { display:none !important; }
    .mu-body { display:grid; grid-template-columns:minmax(0,1.45fr) minmax(340px,1fr); gap:14px; overflow:hidden; align-items:stretch; will-change:auto; contain:none; }
    .mu-col-left { overflow-y:auto; min-height:0; padding-right:4px; overscroll-behavior:contain; will-change:scroll-position; contain:layout style paint; }
    #muTabQueue { display:flex !important; flex-direction:column; overflow-y:auto; min-height:0; overscroll-behavior:contain; will-change:scroll-position; contain:layout style paint; }
    #muTabQueue[hidden] { display:flex !important; }
    #muTabQueue > .mu-box { flex:1; }
  }
  @media (min-width:900px) and (max-width:1079px) {
    .mu-hdr { flex-wrap:nowrap; gap:7px; padding:6px 12px; }
    .mu-hdr-l { gap:6px; }
    .mu-hdr-l b { font-size:13.5px; }
    .mu-st { font-size:10px; padding:2px 7px; }
    .mu-nav { gap:3px; }
    .mu-nav-btn { padding:4px 9px; font-size:12px; }
    .mu-hdr-search { flex:1; min-width:160px; max-width:none; margin-left:4px; gap:5px; }
    .mu-hdr-in { padding:5px 26px 5px 10px; font-size:12.5px; }
    .mu-hdr-r { gap:4px; }
    .mu-hdr .mu-btn.sm { padding:4px 8px; font-size:11.5px; }
    .mu-now { padding:6px 12px; gap:8px 10px; flex-wrap:nowrap; }
    .mu-art { width:40px; height:40px; border-radius:8px; font-size:18px; }
    .mu-meta { min-width:150px; gap:2px; }
    .mu-title { font-size:13.5px; }
    .mu-artist { font-size:11.5px; }
    .mu-seek-row { font-size:10.5px; gap:6px; }
    .mu-seek { height:5px; }
    .mu-ctrl { width:auto; flex-shrink:0; flex-wrap:nowrap; gap:4px; }
    .mu-ctrl .mu-btn.sm { padding:3px 6px; font-size:11px; }
    .mu-dvol { margin-left:2px; padding:2px 4px; gap:3px; }
    .mu-dvol-val { min-width:24px; font-size:11.5px; }
    .mu-dvol .mu-btn.sm { padding:2px 5px; font-size:10.5px; }
    .mu-body { padding:8px 12px; gap:10px; }
    .mu-box { padding:9px 10px; gap:8px; border-radius:11px; }
  }
  @media (max-width:899px) {
    .mu-hdr { flex-wrap:wrap; row-gap:8px; }
    .mu-hdr-r { margin-left:auto; }
    .mu-nav { order:3; width:100%; }
    .mu-hdr-search { order:4; width:100%; max-width:none; margin-left:0; }
  }
  @media (max-width:640px) {
    .mu-panel { width:100vw; max-width:100vw; border-left:none; }
    .mu-vol { margin-left:0; width:100%; }
    .mu-vol input[type="range"] { flex:1; }
    .mu-dvol { margin-left:0; width:100%; justify-content:space-between; }
    .mu-qedit-row { grid-template-columns:40px 1fr; }
    .mu-qedit-row input:last-child { grid-column:1 / -1; }
    .wb-np { max-width:calc(100vw - 175px); left:10px; bottom:8px; }
    .wb-fin { right:10px; bottom:8px; }
    .fin-rpe-grid { grid-template-columns:repeat(2,minmax(0,1fr)); }
    .fin-unf-opts { grid-template-columns:1fr; }
    .mu-hdr { padding:9px 11px; }
    .mu-now { padding:9px 11px; }
    .mu-body { padding:10px 11px; }
    .mu-cgrid { grid-template-columns:repeat(2,minmax(0,1fr)); }
    .mu-tab { width:24px; height:52px; font-size:16px; }
  }
</style>
</head>
<body>
<div class="wrap" id="app">
  <div class="top"><div class="brand"><b>ARMORY FIT</b><span class="pill">Connecting…</span></div><div class="top-mid"></div><div class="top-r"><button class="wb-room-pill" type="button" data-wb-room-open="1" title="Room Controls">Room</button><div class="clk" id="clk">--:--</div></div></div>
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
<button class="wb-np" id="wbNpPill" hidden type="button" title="Open Music Queue"><b>♫</b><span id="wbNpTxt"></span><em class="wb-np-vol" id="wbNpVol" hidden></em></button>
<button class="wb-fin" id="wbFinPill" hidden type="button" title="Finish workout, rate effort &amp; upload to Intervals.icu"><b>✓</b><span id="wbFinPillTxt">Finish Workout</span></button>
<div class="fin-bg" id="wbFinBg" hidden>
  <div class="fin-box" role="dialog" aria-modal="true" aria-label="Finish Workout">
    <div class="fin-hdr">
      <div class="fin-hdr-l">
        <b id="wbFinTitle">Finish Workout</b>
        <span id="wbFinSub"></span>
      </div>
      <button class="mu-btn sm" id="wbFinClose" type="button" title="Close (Esc)">✕</button>
    </div>
    <div class="fin-unf" id="wbFinUnf" hidden>
      <div class="fin-unf-msg" id="wbFinUnfMsg"></div>
      <div class="fin-unf-opts">
        <button class="fin-unf-btn" type="button" data-fin-unf="later_today">Do later today</button>
        <button class="fin-unf-btn" type="button" data-fin-unf="tomorrow">Do tomorrow</button>
        <button class="fin-unf-btn dng" type="button" data-fin-unf="delete">Delete unfinished</button>
      </div>
    </div>
    <div class="fin-sec-hdr">
      <b>HOW HARD WAS IT? (RPE 3–10)</b>
      <span>Keys 3–9, 0 = 10</span>
    </div>
    <div class="fin-rpe-grid" id="wbFinRpe">
      <button class="fin-rpe-btn r-lo" type="button" data-fin-rpe="3"><b>3</b><span>Very easy</span></button>
      <button class="fin-rpe-btn r-lo" type="button" data-fin-rpe="4"><b>4</b><span>Easy</span></button>
      <button class="fin-rpe-btn r-lo" type="button" data-fin-rpe="5"><b>5</b><span>Sort of easy</span></button>
      <button class="fin-rpe-btn r-mid" type="button" data-fin-rpe="6"><b>6</b><span>Medium effort</span></button>
      <button class="fin-rpe-btn r-mid" type="button" data-fin-rpe="7"><b>7</b><span>Sort of hard</span></button>
      <button class="fin-rpe-btn r-hi" type="button" data-fin-rpe="8"><b>8</b><span>Hard</span></button>
      <button class="fin-rpe-btn r-hi" type="button" data-fin-rpe="9"><b>9</b><span>Very hard</span></button>
      <button class="fin-rpe-btn r-max" type="button" data-fin-rpe="10"><b>10</b><span>Extreme</span></button>
    </div>
    <div class="fin-status" id="wbFinStatus" hidden></div>
    <div class="fin-act" id="wbFinPreAct">
      <button class="mu-btn" id="wbFinCancel" type="button">Keep Lifting</button>
      <button class="mu-btn pri grow" id="wbFinGo" type="button">⬆ Finish &amp; Upload</button>
      <button class="mu-btn grn grow" id="wbFinGoClose" type="button">🌙 Finish, Upload &amp; Close Gym</button>
    </div>
    <div class="fin-act" id="wbFinDoneAct" hidden>
      <button class="mu-btn" id="wbFinDoneClose" type="button">Done</button>
      <button class="mu-btn grn grow" id="wbFinCloseGymBtn" type="button">🌙 Close Gym</button>
    </div>
  </div>
</div>
<div class="wb-ex-menu" id="wbExMenu" hidden></div>
<div class="wb-modal-bg" id="wbExModalBg" hidden>
  <div class="wb-modal" role="dialog" aria-modal="true" aria-label="Pick Exercise">
    <div class="wb-modal-hdr">
      <b id="wbExModalTitle">Swap Exercise</b>
      <div style="display:flex;align-items:center;gap:6px">
        <select class="mu-sel" id="wbExModalSets" hidden>
          <option value="2">2 sets</option>
          <option value="3" selected>3 sets</option>
          <option value="4">4 sets</option>
          <option value="5">5 sets</option>
        </select>
        <button class="mu-btn sm" id="wbExModalClose" type="button">✕</button>
      </div>
    </div>
    <input class="mu-in" id="wbExModalIn" type="text" inputmode="none" autocomplete="off" spellcheck="false" placeholder="Filter exercises (e.g. incline, squat, cable)...">
    <div class="wb-modal-list" id="wbExModalList"></div>
  </div>
</div>
<div class="wb-cmd-toast" id="wbCmdToast" hidden></div>
<div class="calc-bg" id="wbCalcBg" hidden>
  <div class="calc-box" role="dialog" aria-modal="true" aria-label="e1RM & Calculator">
    <div class="calc-hdr">
      <b>🏋️ ARMORY CALC</b>
      <div class="calc-tabs">
        <button type="button" class="act" data-calc-tab="e1rm">e1RM</button>
        <button type="button" data-calc-tab="std">Calculator</button>
      </div>
      <button class="mu-btn sm" id="wbCalcClose" type="button" title="Close (Esc / F4)">✕</button>
    </div>
    <div id="wbCalcE1rm">
      <div class="e1rm-inputs">
        <div class="e1rm-field">
          <label for="e1rmW">Weight (lb)</label>
          <input id="e1rmW" type="text" inputmode="none" autocomplete="off" spellcheck="false" placeholder="225">
        </div>
        <div class="e1rm-field">
          <label for="e1rmR">Reps</label>
          <input id="e1rmR" type="text" inputmode="none" autocomplete="off" spellcheck="false" placeholder="8">
        </div>
      </div>
      <div class="e1rm-avg" style="margin-top:10px">
        <small>3-Formula Avg e1RM</small>
        <b id="e1rmAvgVal">—</b>
      </div>
      <div class="e1rm-algos" style="margin-top:9px">
        <div class="e1rm-algo"><small>Epley</small><b id="e1rmEpley">—</b><em>W × (1 + R/30)</em></div>
        <div class="e1rm-algo"><small>Brzycki</small><b id="e1rmBrzycki">—</b><em>W × 36/(37−R)</em></div>
        <div class="e1rm-algo"><small>Lombardi</small><b id="e1rmLombardi">—</b><em>W × R^0.10</em></div>
      </div>
      <div class="e1rm-pcts" id="e1rmPcts" style="margin-top:9px"></div>
    </div>
    <div id="wbCalcStd" hidden>
      <div class="calc-disp">
        <div class="calc-expr" id="calcExpr"></div>
        <div class="calc-val" id="calcVal">0</div>
      </div>
      <div class="calc-keys" style="margin-top:9px">
        <button class="calc-key clr" type="button" data-ck="C">C</button>
        <button class="calc-key op" type="button" data-ck="BS">⌫</button>
        <button class="calc-key op" type="button" data-ck="%">%</button>
        <button class="calc-key op" type="button" data-ck="/">÷</button>
        <button class="calc-key" type="button" data-ck="7">7</button>
        <button class="calc-key" type="button" data-ck="8">8</button>
        <button class="calc-key" type="button" data-ck="9">9</button>
        <button class="calc-key op" type="button" data-ck="*">×</button>
        <button class="calc-key" type="button" data-ck="4">4</button>
        <button class="calc-key" type="button" data-ck="5">5</button>
        <button class="calc-key" type="button" data-ck="6">6</button>
        <button class="calc-key op" type="button" data-ck="-">−</button>
        <button class="calc-key" type="button" data-ck="1">1</button>
        <button class="calc-key" type="button" data-ck="2">2</button>
        <button class="calc-key" type="button" data-ck="3">3</button>
        <button class="calc-key op" type="button" data-ck="+">+</button>
        <button class="calc-key" type="button" data-ck="0" style="grid-column:span 2">0</button>
        <button class="calc-key" type="button" data-ck=".">.</button>
        <button class="calc-key eq" type="button" data-ck="=">=</button>
      </div>
    </div>
  </div>
</div>
<div class="wb-rm-bg" id="wbRoomBg" hidden>
  <div class="wb-rm-box" role="dialog" aria-modal="true" aria-label="Armory Room Control">
    <div class="wb-rm-hdr">
      <div class="wb-rm-hdr-l">
        <b>THE ARMORY · ROOM</b>
        <span id="wbRmSub">Syncing room…</span>
      </div>
      <div class="wb-rm-hdr-r">
        <button class="mu-btn sm" id="wbRmMoreBtn" type="button">More ▸</button>
        <button class="mu-btn sm" id="wbRmCloseBtn" type="button" title="Close (Esc)">✕</button>
      </div>
    </div>
    <div class="wb-rm-toast" id="wbRmToast" hidden></div>

    <div class="wb-rm-stage">
    <div id="wbRmMain" class="wb-rm-grid wb-rm-pane">
      <div class="wb-rm-col">
        <div class="wb-rm-sec">
          <div class="wb-rm-sec-h"><span>GYM &amp; ENVIRONMENT</span><b id="wbRmEnvLbl">Lights &amp; Fans</b></div>
          <div class="wb-rm-2">
            <button class="wb-rm-big" id="wbRmLightBtn" type="button"><span>💡 Lights</span><em id="wbRmLightSt">--</em></button>
            <button class="wb-rm-big close" id="wbRmGymBtn" type="button"><span id="wbRmGymLbl">Close Gym</span><em id="wbRmGymSub">2-tap</em></button>
          </div>
          <div class="wb-rm-2" id="wbRmFanSlots"></div>
          <div id="wbRmExtraFans"></div>
        </div>

        <div class="wb-rm-sec">
          <div class="wb-rm-sec-h"><span>VOLUME &amp; SOUND</span><button class="mu-btn sm" id="wbRmMuteBtn" type="button">🔇 Mute</button></div>
          <div class="wb-rm-vrow">
            <button class="mu-btn sm" type="button" data-wbrm-vstep="-3">−3</button>
            <button class="mu-btn sm" type="button" data-wbrm-vstep="-1">−1</button>
            <div class="wb-rm-vread"><b id="wbRmVolAbs">--</b><small id="wbRmVolDb">-- dB</small></div>
            <button class="mu-btn sm" type="button" data-wbrm-vstep="1">+1</button>
            <button class="mu-btn sm" type="button" data-wbrm-vstep="3">+3</button>
          </div>
          <div class="wb-rm-4" id="wbRmPresets">
            <button class="mu-btn sm" type="button" data-wbrm-preset="music_5ch">Music 5ch</button>
            <button class="mu-btn sm" type="button" data-wbrm-preset="tv_movie">TV / Movie</button>
            <button class="mu-btn sm" type="button" data-wbrm-preset="treadmill">Treadmill</button>
            <button class="mu-btn sm" type="button" data-wbrm-preset="night">Night</button>
          </div>
        </div>
      </div>

      <div class="wb-rm-col">
        <div class="wb-rm-sec">
          <div class="wb-rm-sec-h"><span>DISPLAYS</span><b id="wbRmDispLbl">--</b></div>
          <div class="wb-rm-disp-row" id="wbRmHisRow">
            <b>Hisense</b>
            <div class="wb-rm-disp-pair">
              <button class="mu-btn sm" type="button" data-wbrm-disp="tv_on">On</button>
              <button class="mu-btn sm" type="button" data-wbrm-disp="tv_off">Off</button>
            </div>
            <div class="wb-rm-disp-seg">
              <button class="mu-btn sm" type="button" data-wbrm-disp="tv_hdmi1">PC</button>
              <button class="mu-btn sm" type="button" data-wbrm-disp="tv_hdmi2">Cube</button>
              <button class="mu-btn sm" type="button" data-wbrm-disp="tv_home">Home</button>
            </div>
          </div>
          <div class="wb-rm-2">
            <div class="wb-rm-disp-row" id="wbRmSpinRow">
              <b>Spin TV</b>
              <div class="wb-rm-disp-pair" style="width:100%;display:grid;grid-template-columns:1fr 1fr">
                <button class="mu-btn sm" type="button" data-wbrm-disp="spin_on">On</button>
                <button class="mu-btn sm" type="button" data-wbrm-disp="spin_off">Off</button>
              </div>
            </div>
            <div class="wb-rm-disp-row" id="wbRmWbRow">
              <b>Wallboard</b>
              <div class="wb-rm-disp-pair" style="width:100%;display:grid;grid-template-columns:1fr 1fr">
                <button class="mu-btn sm" type="button" data-wbrm-disp="wallboard_on">On</button>
                <button class="mu-btn sm" type="button" data-wbrm-disp="wallboard_off">Off</button>
              </div>
            </div>
          </div>
        </div>

        <div class="wb-rm-sec" id="wbRmMusicSec">
          <div class="wb-rm-sec-h">
            <span class="wb-rm-sec-hl"><span>MUSIC</span><b id="wbRmMusicLbl">YouTube</b></span>
            <a class="mu-btn sm wb-rm-sec-lnk" id="wbRmMusicLink" href="/music" target="_blank" rel="noopener">Music ↗</a>
          </div>
          <div class="wb-rm-mnow" id="wbRmMusicNow">Idle — tap ▶ or Mix to start</div>
          <div class="wb-rm-mrow">
            <button class="mu-btn sm" type="button" data-wbrm-mu="previous" title="Previous">⏮</button>
            <button class="mu-btn sm" id="wbRmMuToggle" type="button" data-wbrm-mu="toggle" title="Play / Pause">▶</button>
            <button class="mu-btn sm" type="button" data-wbrm-mu="next" title="Next">⏭</button>
            <button class="mu-btn sm mix" type="button" data-wbrm-mu="quick_mix" title="Surprise Mix">🔥 Mix</button>
            <button class="mu-btn sm" id="wbRmMuLike" type="button" data-wbrm-mu="like" title="Like">👍</button>
            <button class="mu-btn sm" type="button" data-wbrm-mu="dislike" title="Dislike &amp; Skip">👎</button>
          </div>
        </div>
      </div>
    </div>

    <div id="wbRmAdv" class="wb-rm-col wb-rm-pane wb-rm-hidden" aria-hidden="true">
      <div class="wb-rm-sec">
        <div class="wb-rm-sec-h"><span>GYM MACROS</span><b>All Hardware</b></div>
        <div class="wb-rm-2">
          <button class="mu-btn sm grn" type="button" data-wbrm-gym="open">Open Gym</button>
          <button class="mu-btn sm dng" type="button" data-wbrm-gym="close">Close Gym</button>
        </div>
      </div>
      <div class="wb-rm-sec">
        <div class="wb-rm-sec-h"><span>AVR &amp; HDMI ROUTING</span><b id="wbRmHdmiLbl">--</b></div>
        <div class="wb-rm-3">
          <button class="mu-btn sm" type="button" data-wbrm-disp="monitor1">HDMI: Main TV</button>
          <button class="mu-btn sm" type="button" data-wbrm-disp="monitor2">HDMI: Spin TV</button>
          <button class="mu-btn sm" type="button" data-wbrm-disp="monitor_auto">HDMI: Both</button>
        </div>
        <div class="wb-rm-2">
          <button class="mu-btn sm" id="wbRmAvrPwr" type="button">AVR Power</button>
          <button class="mu-btn sm" type="button" data-wbrm-disp="wallboard_reload">↻ Reload Wallboard</button>
        </div>
      </div>
      <div class="wb-rm-sec">
        <div class="wb-rm-sec-h"><span>FULL PAGES</span><b>OptiPlex Web</b></div>
        <div class="wb-rm-3">
          <a class="mu-btn sm" href="/denon" target="_blank" rel="noopener" style="text-decoration:none">Full AVR ↗</a>
          <a class="mu-btn sm" href="/music" target="_blank" rel="noopener" style="text-decoration:none">Music Deck ↗</a>
          <a class="mu-btn sm" href="/remote" target="_blank" rel="noopener" style="text-decoration:none">Remote ↗</a>
        </div>
      </div>
    </div>
    </div>
  </div>
</div>
<div class="mu-edge" id="muEdge" aria-hidden="true"></div>
<button class="mu-tab" id="muTab" type="button" title="Open Music (M, F5, or hover right edge)">♫</button>
<div class="mu-backdrop" id="muBackdrop" hidden></div>
<aside class="mu-panel" id="muPanel" hidden aria-label="Armory Music">
  <div class="mu-hdr">
    <div class="mu-hdr-l">
      <b>♫ ARMORY</b>
      <span class="mu-st off" id="muStatus">Offline</span>
      <button class="mu-btn sm pri" id="muLaunchBtn" type="button" hidden>Launch YouTube</button>
    </div>
    <nav class="mu-nav" id="muNavBar" aria-label="Browse Music">
      <button class="mu-nav-btn act" type="button" data-mu-nav="discover">Home</button>
      <button class="mu-nav-btn" type="button" data-mu-nav="recent">Recent</button>
    </nav>
    <div class="mu-hdr-search">
      <div class="mu-hdr-in-wrap">
        <input class="mu-hdr-in" id="muSearchIn" type="text" inputmode="none" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" enterkeyhint="search" placeholder="Search songs, artists, albums, mixes...">
        <button class="mu-hdr-clr" id="muSearchClear" type="button" hidden title="Clear search">✕</button>
        <div class="mu-sug-box mu-hdr-sug" id="muSuggestBox" hidden></div>
      </div>
      <button class="mu-btn sm pri" id="muSearchBtn" type="button">Search</button>
    </div>
    <div class="mu-hdr-r">
      <button class="mu-btn sm mix" id="muHdrMixBtn" type="button" title="Start Surprise Gym Mix">🔥 Mix</button>
      <button class="mu-btn sm" id="muGearBtn" type="button" title="Music Settings">⚙</button>
      <button class="mu-btn sm" id="muPinBtn" type="button" title="Pin music open (disable 10s auto-hide)" aria-pressed="false">📌</button>
    </div>
  </div>
  <div class="mu-err" id="muErr" hidden></div>
  <div class="mu-now">
    <div class="mu-art" id="muArt">♫</div>
    <div class="mu-meta">
      <div class="mu-title" id="muTitle">Nothing playing</div>
      <div class="mu-artist" id="muArtist">Search a track or pick a mix</div>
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
        <button class="mu-btn sm" id="muDenonDuck" type="button" title="Hard Duck Denon -18 dB (F9)">🔉 Duck</button>
        <button class="mu-btn sm" id="muDenonMute" type="button" title="Hard Mute Denon">🔇</button>
      </span>
      <label class="mu-vol" id="muVolWrap">🔊 <input id="muVol" type="range" min="0" max="100" value="50"><span id="muVolVal">50</span></label>
    </div>
  </div>
  <div class="mu-picker" id="muPicker" hidden></div>
  <div class="mu-tabs">
    <button class="mu-tab-btn active" data-mu-tab="search" type="button">Browse</button>
    <button class="mu-tab-btn" data-mu-tab="queue" id="muTabQueueBtn" type="button">Queue</button>
  </div>
  <div class="mu-body" id="muBody">
    <div class="mu-col-left" id="muColLeft">
    <div id="muBrowseView" hidden></div>
    <div id="muTabSearch">
      <div class="mu-msg" id="muQuickMsg" hidden style="padding:0 2px"></div>
      <div id="muSearchPane" hidden>
        <div class="mu-box">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap">
            <div style="display:flex;align-items:center;gap:8px">
              <button class="mu-btn sm" id="muSearchBackBtn" type="button">← Home</button>
              <div class="mu-box-lbl">Search Results</div>
            </div>
            <span class="mu-kb-hint" id="muKbHint" hidden>↑↓ select · Enter play · Shift+Enter queue next</span>
          </div>
          <div class="mu-filters" id="muFilterRow">
            <button class="mu-fpill act" type="button" data-muf="all">All</button>
            <button class="mu-fpill" type="button" data-muf="videos">Videos</button>
            <button class="mu-fpill" type="button" data-muf="songs">Songs</button>
            <button class="mu-fpill" type="button" data-muf="artists">Artists</button>
            <button class="mu-fpill" type="button" data-muf="albums">Albums</button>
            <button class="mu-fpill" type="button" data-muf="playlists">Playlists</button>
          </div>
          <div class="mu-msg" id="muSearchMsg" hidden></div>
          <div class="mu-list" id="muSearchRes" hidden></div>
        </div>
      </div>
      <div id="muDiscoverPane">
        <div id="muNavDiscover">
          <div class="mu-box">
            <div class="mu-sec-hdr">
              <div class="mu-box-lbl">Moods &amp; Genres (Live YouTube Music)</div>
              <button class="mu-sec-lnk" id="muAllMoodsBtn" type="button">All Categories ▸</button>
            </div>
            <div class="mu-chips" id="muDiscMoodChips"><span class="mu-empty" style="padding:4px 0">Loading live moods &amp; genres...</span></div>
          </div>
          <div class="mu-box" style="margin-top:10px">
            <div class="mu-sec-hdr">
              <div class="mu-box-lbl">Workout &amp; Gym Curated Shelves</div>
              <span style="font-size:11px;color:var(--mut)">Click card to browse · ▶ instant shuffle</span>
            </div>
            <div class="mu-cgrid" id="muDiscWorkoutGrid"><div class="mu-empty" style="grid-column:1/-1">Loading live YouTube Music playlists...</div></div>
          </div>
          <div class="mu-box" style="margin-top:10px">
            <div class="mu-sec-hdr">
              <div class="mu-box-lbl">US Trending Music Videos</div>
              <button class="mu-sec-lnk" id="muAllChartsBtn" type="button">All US Charts ▸</button>
            </div>
            <div class="mu-cgrid" id="muDiscChartsGrid"></div>
          </div>
          <div class="mu-box" style="margin-top:10px">
            <div class="mu-sec-hdr">
              <div class="mu-box-lbl">For You (From Your 👍 Likes &amp; Recent)</div>
              <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
                <button class="mu-sec-lnk" id="muAllForYouBtn" type="button">Liked &amp; AI Mix ▸</button>
                <a class="mu-btn sm pri" href="/music/taste" target="_blank" rel="noopener">⚡ Taste Speed Round ↗</a>
              </div>
            </div>
            <div class="mu-chips" id="muDiscForYouChips"></div>
          </div>
        </div>
        <div id="muNavMoods" hidden>
          <div class="mu-box">
            <div class="mu-sec-hdr">
              <div class="mu-box-lbl">Moods &amp; Moments</div>
              <button class="mu-btn sm" type="button" data-mu-home="1">← Home</button>
            </div>
            <div class="mu-chips" id="muAllMoodChips"></div>
            <div class="mu-box-lbl" style="margin-top:6px">Genres</div>
            <div class="mu-chips" id="muAllGenreChips"></div>
          </div>
          <div class="mu-box" style="margin-top:10px">
            <div class="mu-sec-hdr">
              <div class="mu-box-lbl" id="muCatTitleLbl">Curated Playlists</div>
              <span style="font-size:11px;color:var(--mut)" id="muCatCountLbl">Click card to browse · ▶ shuffle</span>
            </div>
            <div class="mu-cgrid" id="muCatGrid"><div class="mu-empty" style="grid-column:1/-1">Select any Mood or Genre above</div></div>
          </div>
        </div>
        <div id="muNavCharts" hidden>
          <div class="mu-box">
            <div class="mu-sec-hdr">
              <div class="mu-box-lbl">US Music Video Charts</div>
              <button class="mu-btn sm" type="button" data-mu-home="1">← Home</button>
            </div>
            <div class="mu-cgrid" id="muChartsVideoGrid"></div>
          </div>
          <div class="mu-box" style="margin-top:10px">
            <div class="mu-box-lbl">Top 50 Music Videos by Genre (US)</div>
            <div class="mu-cgrid" id="muChartsGenreGrid"></div>
          </div>
          <div class="mu-box" id="muChartsAlbumBox" style="margin-top:10px" hidden>
            <div class="mu-box-lbl">Top US Albums</div>
            <div class="mu-cgrid" id="muChartsAlbumGrid"></div>
          </div>
        </div>
        <div id="muNavForYou" hidden>
          <div class="mu-box">
            <div class="mu-sec-hdr">
              <div class="mu-box-lbl">Your Artists (From Likes &amp; Recent)</div>
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
                <button class="mu-btn sm" type="button" data-mu-home="1">← Home</button>
                <a class="mu-btn sm pri" href="/music/taste" target="_blank" rel="noopener">⚡ 60s Taste Speed Round ↗</a>
              </div>
            </div>
            <div class="mu-chips" id="muForYouArtistChips"></div>
          </div>
          <div class="mu-box" style="margin-top:10px">
            <div class="mu-box-lbl">✨ Instant AI Vibe Mix</div>
            <div class="mu-row-in">
              <input class="mu-in" id="muAiIn" type="text" inputmode="none" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" enterkeyhint="go" placeholder="90s grunge gym mix, EDM mashups, stadium rock...">
              <button class="mu-btn grn" id="muAiBtn" type="button">Build &amp; Play</button>
            </div>
            <div class="mu-msg" id="muAiMsg" hidden></div>
          </div>
          <div class="mu-box" style="margin-top:10px">
            <div class="mu-box-lbl" id="muLikedHdrLbl">👍 Your Liked Tracks (Gym Bangers)</div>
            <div class="mu-list" id="muLikedList"><div class="mu-empty">Thumbs-up any playing track to build your Gym Bangers</div></div>
          </div>
        </div>
        <div id="muNavRecent" hidden>
          <div class="mu-box">
            <div class="mu-box-lbl">Recently Played</div>
            <div class="mu-list" id="muRecentList"><div class="mu-empty">Nothing played yet — search above or pick a curated shelf</div></div>
          </div>
        </div>
      </div>
    </div>
    <div id="muTabPlaylists" hidden>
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
    <div id="muTabSettings" hidden>
      <div class="mu-box">
        <div class="mu-box-lbl">General &amp; Open Gym</div>
        <div class="mu-set-row" id="muSetTargetRow" hidden>
          <label for="muSetTarget">Playback Output</label>
          <select class="mu-sel" id="muSetTarget">
            <option value="cube">Fire TV Cube (Room TVs)</option>
            <option value="pc">This PC (Local YT Music)</option>
          </select>
        </div>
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
    <div id="muTabQueue" hidden>
      <div class="mu-box">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px">
          <div class="mu-box-lbl" id="muQueueHdrLbl">Up Next</div>
          <div style="display:flex;gap:6px">
            <button class="mu-btn sm pri" id="muLoadMoreQ" type="button" title="Append 25 more tracks to queue">+25 More</button>
            <button class="mu-btn sm dng" id="muClearQ" type="button">Clear</button>
          </div>
        </div>
        <div class="mu-list" id="muQueueList"><div class="mu-empty">Queue is empty</div></div>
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
let lastStatePushMs = Date.now();
let lastSseRxMs = Date.now();
let lastSseAttemptMs = 0;
let lastState = null;
let renderedMode = '';
let cardioProfileSig = '';
let cardioEl = null;
let activeReplayKey = '';
let dismissedReplayKey = '';
let replayLoopsLeft = 0;
let replayMaxLoops = 2;
let localReplayActive = false;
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
  const tot = Math.max(1, Number(replayMaxLoops) || 2);
  return [
    replayMeta.label || replayMeta.camera || '',
    replayMeta.viewCount > 1 && replayMeta.viewIndex > 0 ? 'VIEW ' + replayMeta.viewIndex + '/' + replayMeta.viewCount : '',
    replayMeta.rate && replayMeta.rate !== 1 ? replayMeta.rate + '× SLOW-MO' : '',
    tot === 1 ? '1× REPLAY' : ('PLAY ' + playNum + '/' + tot),
  ].filter(Boolean).join(' · ');
}

function closeLocalReplay() {
  localReplayActive = false;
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
  if (typeof window.__wbOnReplayToggle === 'function') window.__wbOnReplayToggle(false);
}

function startLocalSetReplay(info) {
  if (!info || !info.url || !wbReplayEl || !wbRepVid) return;
  localReplayActive = true;
  activeReplayKey = 'local:' + Date.now();
  replayLoading = true;
  replayMaxLoops = 1;
  replayLoopsLeft = 1;
  replayT0 = Math.max(0, Number(info.t0) || 0);
  replayT1 = Number(info.t1) || 0;
  replayEndBound = 0;
  replayRate = 1;
  replayDual = false;
  replayPaused = false;
  replayRefLinePct = null;
  activeCompareRev = -1;
  replayMeta = { camera: info.camera || 'Gym Cam', rate: 1, viewIndex: 0, viewCount: 0, label: info.camera || 'Gym Cam' };
  const tEl = document.getElementById('wbRepT');
  const sEl = document.getElementById('wbRepSub');
  if (tEl) tEl.textContent = info.title || 'Form Replay';
  if (sEl) sEl.textContent = info.sub || '';
  if (wbRepBadge) wbRepBadge.textContent = replayBadgeText(1);
  updateRefLine();
  if (wbRepPaneB) wbRepPaneB.hidden = true;
  if (wbRepLblA) wbRepLblA.hidden = true;
  wbReplayEl.classList.remove('dual');
  wbReplayEl.hidden = false;
  if (typeof window.__wbOnReplayToggle === 'function') window.__wbOnReplayToggle(true);
  try { wbRepVid.pause(); } catch {}
  wbRepVid.playbackRate = 1;
  wbRepVid.defaultPlaybackRate = 1;
  wbRepVid.src = info.url;
  try { wbRepVid.load(); } catch {}
}
if (wbReplayEl) {
  wbReplayEl.addEventListener('click', () => {
    if (localReplayActive) closeLocalReplay();
  });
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
      const played = Math.max(1, replayMaxLoops - replayLoopsLeft + 1);
      if (wbRepBadge) wbRepBadge.textContent = replayBadgeText(played);
    } else {
      const wasLocal = localReplayActive;
      if (!wasLocal) dismissedReplayKey = activeReplayKey;
      closeLocalReplay();
      if (wasLocal) activeReplayKey = '';
    }
  };
  wbRepVid.addEventListener('timeupdate', () => advanceReplayLoop(false));
  wbRepVid.addEventListener('ended', () => advanceReplayLoop(true));
}

let lastRepHudHtml = '';
function syncReplay(st, hr, hrColor) {
  const rep = st.replay;
  const hud = document.getElementById('wbRepHud');
  const repVisible = !!(wbReplayEl && !wbReplayEl.hidden) || !!(rep && rep.url);
  if (hud && repVisible) {
    const pills = [];
    if (st.lift && st.lift.rest && st.lift.rest.active) {
      pills.push('<span class="wb-hud-pill" style="border-color:' + (st.lift.rest.over ? 'var(--green)' : 'var(--blue)') + ';color:' + (st.lift.rest.over ? '#86efac' : '#7dd3fc') + '">' + (st.lift.rest.over ? 'GO +' : 'REST ') + mmss(Math.abs(st.lift.rest.remainingSec)) + '</span>');
    }
    if (st.lift) {
      pills.push('<span class="wb-hud-pill" style="border-color:rgba(56,189,248,.45);color:#7dd3fc">SINCE LAST ' + (st.lift.sinceLastSetSec != null ? mmss(st.lift.sinceLastSetSec) : '--:--') + '</span>');
    }
    pills.push('<span class="wb-hud-pill" style="color:' + hrColor + '">' + (hr.fresh && hr.bpm ? '♥ ' + hr.bpm + ' BPM' : 'NO HR') + '</span>');
    const html = pills.join('');
    if (html !== lastRepHudHtml) {
      lastRepHudHtml = html;
      hud.innerHTML = html;
    }
  }
  if (!rep || !rep.url) {
    if (!localReplayActive) {
      if (activeReplayKey || (wbReplayEl && !wbReplayEl.hidden)) closeLocalReplay();
      activeReplayKey = '';
      dismissedReplayKey = '';
    }
    return;
  }
  const key = String(rep.id || '') + ':' + String(rep.startedAtMs || 0);
  if (key === dismissedReplayKey) return;
  const cmp = rep.compare && rep.compare.url ? rep.compare : null;
  if (key !== activeReplayKey) {
    localReplayActive = false;
    activeReplayKey = key;
    replayLoading = true;
    replayMaxLoops = Math.max(1, Number(rep.loops) || 2);
    replayLoopsLeft = replayMaxLoops;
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

function markSseRx() {
  lastSseRxMs = Date.now();
  const phoneStale = !!(lastState && lastState.mode !== 'standby' && (Date.now() - lastStatePushMs > 12000));
  if (!phoneStale) document.body.classList.remove('stale');
}

function markFresh() {
  const now = Date.now();
  lastStatePushMs = now;
  lastRxMs = now;
  const sseStale = !!(typeof IS_MUSIC_SOLO_PAGE !== 'undefined' ? !IS_MUSIC_SOLO_PAGE : true) && location.protocol.startsWith('http') && (now - lastSseRxMs > 25000);
  if (!sseStale && document.body.classList.contains('stale')) document.body.classList.remove('stale');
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
  return '<span class="s-clip" data-ck="' + esc(key) + '" data-st="' + esc(c.state) + '" data-live="' + esc(live) + '" data-freeze="' + esc(freeze) + '" data-thumb="' + esc(thumb) + '" data-cam="' + esc(c.camera || '') + '" data-clip-url="' + esc(c.url || '') + '" data-clip-t0="' + esc(c.trimStartSec || 0) + '" data-clip-t1="' + esc(c.trimEndSec || 0) + '"></span>';
}
function clipIconHtml(c) {
  const st = c.state === 'rec' ? 'rec' : c.state === 'saving' ? 'saving' : 'ready';
  const lbl = st === 'rec' ? 'Recording' : st === 'saving' ? 'Saving clip' : 'Click to replay clip (1x)';
  return '<span class="s-cam-ic ' + st + '" aria-label="' + lbl + '" title="' + lbl + '" data-clip-url="' + esc(c.url || '') + '" data-clip-cam="' + esc(c.camera || '') + '" data-clip-t0="' + esc(c.trimStartSec || 0) + '" data-clip-t1="' + esc(c.trimEndSec || 0) + '"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z"/><circle cx="12" cy="13" r="3.5"/></svg></span>';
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
    const stCardEl = ph.closest && ph.closest('.st-card');
    const rowEl = ph.closest && ph.closest('.s-row');
    const cTitle = (stCardEl && stCardEl.getAttribute('data-ex-name')) || '';
    const cTag = (rowEl && rowEl.querySelector('.s-tag') && rowEl.querySelector('.s-tag').textContent || '').replace(/^▶\\s*/, '').trim();
    el.setAttribute('data-prev-st', st);
    el.setAttribute('data-clip-url', ph.getAttribute('data-clip-url') || '');
    el.setAttribute('data-clip-cam', cam);
    el.setAttribute('data-clip-t0', ph.getAttribute('data-clip-t0') || '0');
    el.setAttribute('data-clip-t1', ph.getAttribute('data-clip-t1') || '0');
    el.setAttribute('data-clip-title', cTitle);
    el.setAttribute('data-clip-sub', [cTag, cam].filter(Boolean).join(' · '));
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
    + '<div class="top-r"><span id="cwBadges" style="display:contents"></span><button class="wb-room-pill" type="button" data-wb-room-open="1" title="Room Controls">Room</button><div class="clk" id="cwClk">--:--</div></div>'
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
  } else if (k.hrAuto && k.hrAuto.active && k.hrAuto.label) {
    c.gateBadge.hidden = false;
    const toneCls = k.hrAuto.tone === 'ok' ? ' ok' : k.hrAuto.tone === 'info' ? ' info' : '';
    c.gateBadge.className = 'cw-gate' + toneCls;
    c.gateBadge.textContent = k.hrAuto.label;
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
      + '<div class="cw-z2-cell"><small>' + (k.hrAuto && k.hrAuto.active ? ('IN ' + k.hrAuto.minBpm + '–' + k.hrAuto.maxBpm) : 'IN Z2 HR') + '</small><b>' + esc(z2Val) + '</b></div>'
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

let deferredWallboardRender = false;

function render(st) {
  if (!st) return;
  if (st.htmlVersion && window.__WB_HTML_VER && st.htmlVersion !== window.__WB_HTML_VER) {
    try { location.reload(); } catch {}
    return;
  }
  lastState = st;
  markFresh();
  const hr0 = st.hr || {};
  const hrColor0 = ZCOL[hr0.zone || 0] || '#fff';
  syncReplay(st, hr0, hrColor0);
  if (document.body.classList.contains('mu-fs-open') && !(st.replay && st.replay.url)) {
    deferredWallboardRender = true;
    return;
  }
  deferredWallboardRender = false;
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

  const remoteExs = (st.remote && Array.isArray(st.remote.exercises)) ? st.remote.exercises : [];
  const findRemoteEx = (stCard) => {
    if (stCard.exUid) {
      const m = remoteExs.find((re) => re.uid === stCard.exUid);
      if (m) return m;
    }
    return remoteExs.find((re) => re.name === stCard.exName) || null;
  };
  const clipStyle = st.clipStyle === 'preview' ? 'preview' : 'icon';
  const renderSetRow = (slot, exType, showPrev, rowMeta) => {
    const html = renderSetRowBase(slot, exType, showPrev, rowMeta);
    if (!slot.clip) return html;
    const chkIdx = html.lastIndexOf('<span class="wb-chk');
    if (chkIdx < 0) return html;
    const badge = clipStyle === 'preview' ? clipPlaceholder(slot.clip) : clipIconHtml(slot.clip);
    return (html.slice(0, chkIdx) + badge + html.slice(chkIdx)).replace('class="s-row ', 'class="s-row hasclip ');
  };
  const renderSetRowBase = (slot, exType, showPrev, rowMeta) => {
    const tagTxt = slot.kind === 'w' ? 'W' : 'SET ' + slot.label;
    const prevCls = showPrev ? ' hasprev' : '';
    const prevCell = showPrev ? '<span class="s-prev' + (slot.prevText ? '' : ' empty') + '">' + esc(slot.prevText || '') + '</span>' : '';
    const exUid = (rowMeta && rowMeta.exUid) || '';
    const setId = (rowMeta && rowMeta.setId) || slot.setId || '';
    const rawW = (rowMeta && rowMeta.rawW != null) ? String(rowMeta.rawW) : (slot.rawWeight != null ? String(slot.rawWeight) : '');
    const rawR = (rowMeta && rowMeta.rawR != null) ? String(rowMeta.rawR) : (slot.rawReps != null ? String(slot.rawReps) : '');
    const dataAttrs = ' data-ex-uid="' + esc(exUid) + '" data-set-id="' + esc(setId) + '" data-ex-type="' + esc(exType) + '" data-done="' + (slot.state === 'done' ? '1' : '0') + '" data-w="' + esc(rawW) + '" data-r="' + esc(rawR) + '"';
    if (slot.state === 'done') {
      const wSpan = exType === 'time'
        ? (slot.weightVal && slot.weightVal !== 'HOLD' ? '<span class="s-logged" data-wb-fld="weight">' + esc(slot.weightVal) + '</span>' : '')
        : '<span class="s-logged" data-wb-fld="weight">' + esc(slot.weightVal) + '</span><span class="s-x">×</span>';
      const rSpan = '<span class="s-logged" data-wb-fld="reps">' + esc(slot.repsVal) + '</span>';
      const valHtml = exType === 'time' ? (rSpan + (wSpan ? '<span class="s-x">@</span>' + wSpan : '')) : (wSpan + rSpan);
      return '<div class="s-row' + prevCls + ' done' + (slot.targeted ? ' active' : '') + '"' + dataAttrs + '><span class="s-tag">' + (slot.targeted ? '▶ ' : '') + esc(tagTxt) + '</span>'
        + prevCell
        + '<div class="s-slots">' + valHtml
        + (slot.rpeText ? '<span class="s-rpe">' + esc(slot.rpeText) + '</span>' : '')
        + '</div><span class="wb-chk on" data-wb-chk="1">✓</span></div>';
    }
    if (slot.state === 'queued') {
      const qSrcCls = slot.valueSource === 'rx' ? ' rx' : slot.valueSource === 'carry' ? ' carry' : '';
      let qHtml = '';
      if (exType === 'time') {
        qHtml = '<span class="s-queued' + qSrcCls + '" data-wb-fld="reps">' + esc(slot.repsVal || slot.repsPlaceholder) + '</span>';
      } else {
        const wDisp = slot.weightVal || (exType === 'bodyweight' ? 'BW' : '—');
        const rDisp = slot.repsVal || '—';
        qHtml = '<span class="s-queued' + qSrcCls + '" data-wb-fld="weight">' + esc(wDisp) + '</span><span class="s-x">×</span><span class="s-queued' + qSrcCls + '" data-wb-fld="reps">' + esc(rDisp) + '</span>';
      }
      return '<div class="s-row' + prevCls + ' queued"' + dataAttrs + '><span class="s-tag">' + esc(tagTxt) + '</span>'
        + prevCell
        + '<div class="s-slots">' + qHtml
        + (slot.rpeText ? '<span class="s-rpe">' + esc(slot.rpeText) + '</span>' : '')
        + '</div><span class="wb-chk" data-wb-chk="1"></span></div>';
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
    const slotsHtml = (showWeightBox ? '<span class="' + wCls + '" data-wb-fld="weight">' + esc(wTxt) + '</span><span class="s-x">×</span>' : '')
      + '<span class="' + rCls + '" data-wb-fld="reps">' + esc(rTxt) + '</span>'
      + (slot.rpeText ? '<span class="s-rpe">' + esc(slot.rpeText) + '</span>' : '')
      + (slot.rxDriftText ? '<span class="s-rx-drift">' + esc(slot.rxDriftText) + '</span>' : '');
    return '<div class="s-row' + prevCls + ' active"' + dataAttrs + '><span class="s-tag">▶ ' + esc(tagTxt) + '</span>'
      + prevCell
      + '<div class="s-slots">' + slotsHtml + '</div>'
      + '<span class="wb-chk active" data-wb-chk="1"></span></div>';
  };

  const renderVoiceBar = (vh) => '<div class="vbar ' + esc(vh.micState) + '">'
    + '<div class="vbar-l"><i class="dot"></i><span>' + esc(vh.headline || 'SAY') + '</span></div>'
    + '<div class="vchips">' + vh.chips.map((ch) => '<span class="vchip' + (ch.primary ? ' primary' : '') + '"><b>' + esc(ch.say) + '</b></span>').join('') + '</div></div>';

  const renderStation = (stCard, isSingle) => {
    const cls = 'st-card' + (isSingle ? ' card single' : '') + (stCard.isActive ? ' active' : ' partner');
    const showPrev = stCard.sets.some((s) => s.hasPrev);
    const rEx = findRemoteEx(stCard);
    const exUid = stCard.exUid || (rEx && rEx.uid) || '';
    const exId = stCard.exId || (rEx && rEx.exId) || '';
    const hdrHtml = showPrev
      ? '<div class="s-hdr"><span>SET</span><span>PREV</span><span>' + (stCard.exType === 'time' ? 'HOLD' : 'LOAD × REPS') + '</span><span></span></div>'
      : '';
    return '<section class="' + cls + '" data-ex-uid="' + esc(exUid) + '" data-ex-id="' + esc(exId) + '" data-ex-name="' + esc(stCard.exName) + '">'
      + '<div class="st-top"><div class="st-title"><span class="st-lab">' + esc(stCard.label) + '</span><span class="st-name">' + esc(stCard.exName) + '</span></div>'
      + '<div class="rx-pills">'
      + '<span class="rx-pill reps">' + esc(stCard.repTarget) + '</span>'
      + (stCard.rpeTarget ? '<span class="rx-pill rpe">' + esc(stCard.rpeTarget) + '</span>' : '')
      + (exUid ? '<button class="st-menu-btn" type="button" data-st-menu="' + esc(exUid) + '" data-st-name="' + esc(stCard.exName) + '" title="Exercise options (+ Set, - Set, Swap, Add)">⋯</button>' : '')
      + '</div></div>'
      + '<div class="set-rows cur-body">' + hdrHtml + stCard.sets.map((s, si) => {
        const rSet = rEx && Array.isArray(rEx.sets) ? rEx.sets[si] : null;
        return renderSetRow(s, stCard.exType, showPrev, {
          exUid: exUid,
          exName: stCard.exName,
          setId: s.setId || (rSet && rSet.id) || '',
          rawW: s.rawWeight != null ? s.rawWeight : (rSet ? rSet.wDisp : null),
          rawR: s.rawReps != null ? s.rawReps : (rSet ? rSet.r : null),
        });
      }).join('') + '</div>'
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

  app.innerHTML = '<div class="top"><div class="brand"><b>ARMORY FIT</b>' + modePill + sincePill + '</div><div class="top-mid">' + banner + '</div><div class="top-r">' + recBadge + clickerBadge + micBadge + '<button class="wb-room-pill" type="button" data-wb-room-open="1" title="Room Controls">Room</button><div class="clk">' + esc(nowStr) + '</div></div></div><div class="stale-banner" id="staleBanner"></div>' + main;
  syncClips();
  requestAnimationFrame(syncClips);
  if (typeof window.__wbRepaintKb === 'function') window.__wbRepaintKb();
  if (typeof window.__wbOnStateRender === 'function') window.__wbOnStateRender(st);
}

window.addEventListener('message', (ev) => {
  if (ev.data && ev.data.type === 'armory:wallboard-state') render(ev.data.state);
});

const WB_BASE = location.pathname.endsWith('/wallboard') || location.pathname.endsWith('/wallboard/') ? '/wallboard' : '';
const wbUrl = (p) => WB_BASE + p;

let pollInFlight = false;
async function pollOnce() {
  if (location.protocol === 'about:' || location.protocol === 'blob:') return;
  if (pollInFlight) return;
  pollInFlight = true;
  try {
    const r = await fetch(wbUrl('/state') + '?t=' + Date.now(), { cache:'no-store' });
    if (r.ok) {
      const txt = await r.text();
      if (txt !== lastJson) {
        markFresh();
        lastJson = txt;
        render(JSON.parse(txt));
      } else if (!lastState || lastState.mode === 'standby') {
        markFresh();
      }
    }
  } catch {} finally {
    pollInFlight = false;
  }
}

let es = null;
let reconnectTimer = null;
let pollTimer = null;
const forceReconnectSse = () => {
  if (location.protocol === 'about:' || location.protocol === 'blob:' || IS_MUSIC_SOLO_PAGE) return;
  if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null; }
  if (es) {
    try { es.close(); } catch {}
    es = null;
  }
  connectSse();
};
const connectSse = () => {
  if (location.protocol === 'about:' || location.protocol === 'blob:') return;
  if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null; }
  if (es && es.readyState !== EventSource.CLOSED) return;
  lastSseAttemptMs = Date.now();
  try {
    es = new EventSource(wbUrl('/events'));
    es.onopen = () => {
      markSseRx();
      if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
    };
    es.addEventListener('hb', () => {
      markSseRx();
      if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
    });
    es.addEventListener('reload', () => {
      markSseRx();
      try { location.reload(); } catch {}
    });
    es.onmessage = (e) => {
      markSseRx();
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

const IS_MUSIC_SOLO_PAGE = (location.pathname === '/music' || location.pathname === '/music/' || /[?&]music=1\\b/i.test(location.search || ''));

if (location.protocol !== 'about:' && location.protocol !== 'blob:' && !IS_MUSIC_SOLO_PAGE) {
  pollOnce();
  connectSse();
}

let wbWakeSentinel = null;
const keepAwake = () => {
  if (wbWakeSentinel && !wbWakeSentinel.released) return;
  navigator.wakeLock?.request?.('screen').then((s) => {
    wbWakeSentinel = s;
    s.addEventListener('release', () => { if (wbWakeSentinel === s) wbWakeSentinel = null; });
  }).catch(() => {});
};
keepAwake();
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) {
    keepAwake();
    if (!IS_MUSIC_SOLO_PAGE) {
      pollOnce();
      if (!es || es.readyState === EventSource.CLOSED || (Date.now() - lastSseRxMs > 25000)) {
        forceReconnectSse();
      }
    }
  }
});

let lastClkTxt = '';
let lastCkKey = '';
setInterval(() => {
  const nowMs = Date.now();
  const nowD = new Date(nowMs);
  const muFs = document.body.classList.contains('mu-fs-open') || IS_MUSIC_SOLO_PAGE;
  if (!muFs) {
    const t = nowD.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', hour12: true });
    if (t !== lastClkTxt) {
      lastClkTxt = t;
      document.querySelectorAll('.clk, .standby-big').forEach((el) => {
        if (el.textContent !== t) el.textContent = t;
      });
    }
  }
  const isLiveHttp = location.protocol.startsWith('http') && !IS_MUSIC_SOLO_PAGE;
  const sseZombie = isLiveHttp && (nowMs - lastSseRxMs > 25000);
  if (sseZombie && (nowMs - lastSseAttemptMs >= 10000)) {
    forceReconnectSse();
    pollOnce();
  }
  const wasStale = document.body.classList.contains('stale');
  const phoneStale = !!(lastState && lastState.mode !== 'standby' && (nowMs - lastStatePushMs > 12000));
  const stale = sseZombie || phoneStale;
  if (stale !== wasStale) {
    document.body.classList.toggle('stale', stale);
    if (!muFs) requestAnimationFrame(syncClips);
  }
  if (stale && !muFs) {
    const sbEl = document.getElementById('staleBanner');
    if (sbEl) {
      const nextSb = sseZombie
        ? ('OPTIPLEX DISCONNECTED · reconnecting (last heartbeat ' + new Date(lastSseRxMs).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', hour12: true }) + ')')
        : ('PHONE IN BACKGROUND · last sync ' + new Date(lastStatePushMs).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', hour12: true }));
      if (sbEl.textContent !== nextSb) sbEl.textContent = nextSb;
    }
  }
  if (!muFs && lastState && lastState.clicker) {
    const ckEl = document.getElementById('ckPill');
    const ckInf = clickerPillInfo(lastState.clicker);
    if (ckEl && ckInf) {
      const ckKey = (ckInf.connected ? '1' : '0') + '|' + ckInf.label;
      if (ckKey !== lastCkKey) {
        lastCkKey = ckKey;
        ckEl.className = 'ck-pill' + (ckInf.connected ? ' on' : '');
        const sp = ckEl.querySelector('span');
        if (sp && sp.textContent !== ckInf.label) sp.textContent = ckInf.label;
      }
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

/* ---- Interactive Main Wallboard Workout Controls (keyboard nav, inline edit, 1x cam replay, ... menu) ---- */
(() => {
  const isLocalPreview = location.protocol === 'about:' || location.protocol === 'blob:';
  const isMusicSolo = (location.pathname === '/music' || location.pathname === '/music/' || /[?&]music=1\\b/i.test(location.search || ''));
  if (isMusicSolo) return;

  const appEl = document.getElementById('app');
  const exMenuEl = document.getElementById('wbExMenu');
  const exModalBg = document.getElementById('wbExModalBg');
  const exModalTitle = document.getElementById('wbExModalTitle');
  const exModalSets = document.getElementById('wbExModalSets');
  const exModalIn = document.getElementById('wbExModalIn');
  const exModalList = document.getElementById('wbExModalList');
  const exModalClose = document.getElementById('wbExModalClose');
  const cmdToast = document.getElementById('wbCmdToast');

  let kbEngaged = false;
  let kbExUid = '';
  let kbSetId = '';
  let kbField = 'weight';
  let editBuf = null;
  let toastTimer = null;
  let menuExUid = '';
  let modalMode = ''; // 'swap' | 'add'
  let modalExUid = '';
  let modalKbIdx = 0;
  let modalFiltered = [];
  let exerciseCatalog = null;

  const showToast = (msg, isErr) => {
    if (!cmdToast || !msg) return;
    cmdToast.textContent = msg;
    cmdToast.classList.toggle('err', !!isErr);
    cmdToast.hidden = false;
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { cmdToast.hidden = true; }, isErr ? 3500 : 2200);
  };
  window.__wbShowToast = showToast;

  async function sendRemoteCmd(action, payload) {
    if (isLocalPreview) return { ok: false, error: 'Offline preview' };
    try {
      const r = await fetch('/api/remote/cmd', {
        method: 'POST',
        cache: 'no-store',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: action, payload: payload || {} }),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok || d.ok === false) {
        showToast(d.error || ('Command failed (' + r.status + ')'), true);
        return { ok: false, data: d };
      }
      if (d.message) showToast(d.message, false);
      setTimeout(pollOnce, 220);
      return { ok: true, data: d };
    } catch (e) {
      showToast('Could not reach phone remote', true);
      return { ok: false, error: String(e) };
    }
  }

  let kbIdleTimer = 0;
  const KB_IDLE_TIMEOUT_MS = 10000;

  const clearKbIdle = () => {
    if (kbIdleTimer) {
      clearTimeout(kbIdleTimer);
      kbIdleTimer = 0;
    }
  };

  const bumpKbIdle = () => {
    clearKbIdle();
    if (!kbEngaged) return;
    kbIdleTimer = setTimeout(() => {
      kbIdleTimer = 0;
      if (!kbEngaged) return;
      // Discard any uncommitted typed text on idle timeout (Enter is required to commit)
      kbEngaged = false;
      kbExUid = '';
      kbSetId = '';
      editBuf = null;
      repaintKb();
    }, KB_IDLE_TIMEOUT_MS);
  };

  const getRows = () => Array.from(document.querySelectorAll('#app .s-row[data-ex-uid][data-set-id]'));

  const findFocusedRow = () => {
    const rows = getRows();
    if (!rows.length) return null;
    if (kbExUid && kbSetId) {
      const exact = rows.find((r) => r.getAttribute('data-ex-uid') === kbExUid && r.getAttribute('data-set-id') === kbSetId);
      if (exact) return exact;
    }
    const act = rows.find((r) => r.classList.contains('active'));
    return act || rows[0];
  };

  const repaintKb = () => {
    const rows = getRows();
    rows.forEach((r) => {
      r.classList.remove('wb-kb-row');
      r.querySelectorAll('.wb-kb-fld').forEach((f) => f.classList.remove('wb-kb-fld'));
      r.querySelectorAll('.wb-edit-badge').forEach((b) => b.remove());
    });
    if (!kbEngaged || !rows.length || !lastState || lastState.mode !== 'lift') return;
    const row = findFocusedRow();
    if (!row) return;
    kbExUid = row.getAttribute('data-ex-uid') || '';
    kbSetId = row.getAttribute('data-set-id') || '';
    const exType = row.getAttribute('data-ex-type') || 'weight';
    if (exType === 'time' && !row.querySelector('[data-wb-fld="weight"]')) kbField = 'reps';
    row.classList.add('wb-kb-row');
    const fldEl = row.querySelector('[data-wb-fld="' + kbField + '"]') || row.querySelector('[data-wb-fld="reps"]');
    if (fldEl) fldEl.classList.add('wb-kb-fld');
    if (editBuf !== null) {
      const slots = row.querySelector('.s-slots');
      if (slots) {
        const b = document.createElement('span');
        b.className = 'wb-edit-badge';
        b.textContent = (kbField === 'weight' ? 'WT: ' : (exType === 'time' ? 'SEC: ' : 'REPS: ')) + (editBuf === '' ? '—' : editBuf) + ' ↵';
        slots.appendChild(b);
      }
    }
  };
  window.__wbRepaintKb = repaintKb;

  const commitPendingEdit = async (row) => {
    if (editBuf === null || !row) return;
    const exUid = row.getAttribute('data-ex-uid') || '';
    const setId = row.getAttribute('data-set-id') || '';
    const raw = editBuf;
    editBuf = null;
    repaintKb();
    if (!exUid || !setId) return;
    const payload = { exUid: exUid, setId: setId };
    if (kbField === 'weight') payload.weight = raw === '' ? null : Number(raw);
    else payload.reps = raw === '' ? null : Math.round(Number(raw));
    await sendRemoteCmd('edit_set', payload);
  };

  const closeExMenu = () => {
    menuExUid = '';
    if (exMenuEl) { exMenuEl.hidden = true; exMenuEl.innerHTML = ''; }
  };

  const closeExModal = () => {
    modalMode = '';
    modalExUid = '';
    if (exModalBg) exModalBg.hidden = true;
  };

  window.__wbCloseWorkoutOverlays = () => {
    const finBg = document.getElementById('wbFinBg');
    if (finBg && !finBg.hidden && typeof window.__wbCloseFinish === 'function') { window.__wbCloseFinish(); return true; }
    if (exModalBg && !exModalBg.hidden) { closeExModal(); return true; }
    if (exMenuEl && !exMenuEl.hidden) { closeExMenu(); return true; }
    if (localReplayActive && wbReplayEl && !wbReplayEl.hidden) { closeLocalReplay(); return true; }
    if (kbEngaged) { clearKbIdle(); kbEngaged = false; editBuf = null; repaintKb(); return true; }
    return false;
  };

  async function ensureExerciseCatalog() {
    if (Array.isArray(exerciseCatalog) && exerciseCatalog.length) return exerciseCatalog;
    try {
      const r = await fetch('/api/remote/exercises', { cache: 'no-store' });
      const d = await r.json();
      if (r.ok && Array.isArray(d.exercises)) {
        exerciseCatalog = d.exercises;
        return exerciseCatalog;
      }
    } catch {}
    return [];
  }

  const paintModalList = () => {
    if (!exModalList) return;
    const q = (exModalIn && exModalIn.value || '').trim().toLowerCase();
    const list = Array.isArray(exerciseCatalog) ? exerciseCatalog : [];
    const tokens = q ? q.split(/\\s+/).filter(Boolean) : [];
    modalFiltered = list.filter((it) => {
      if (!tokens.length) return true;
      const hay = (it.name + ' ' + it.group + ' ' + it.equip + ' ' + (it.aliases || '')).toLowerCase();
      return tokens.every((t) => hay.indexOf(t) >= 0);
    }).slice(0, 40);
    modalKbIdx = Math.max(0, Math.min(Math.max(0, modalFiltered.length - 1), modalKbIdx));
    if (!modalFiltered.length) {
      exModalList.innerHTML = '<div class="mu-empty">No matching exercises</div>';
      return;
    }
    exModalList.innerHTML = modalFiltered.map((it, idx) =>
      '<button class="wb-ex-opt' + (idx === modalKbIdx ? ' act' : '') + '" type="button" data-pick-ex="' + esc(it.id) + '">'
      + '<b>' + esc(it.name) + '</b><span>' + esc([it.group, it.equip].filter(Boolean).join(' · ')) + '</span>'
      + '</button>'
    ).join('');
    exModalList.querySelectorAll('[data-pick-ex]').forEach((b) => {
      b.addEventListener('click', () => pickExerciseId(b.getAttribute('data-pick-ex')));
    });
  };

  async function pickExerciseId(exId) {
    if (!exId) return;
    const mode = modalMode;
    const exUid = modalExUid;
    const setsN = exModalSets ? Number(exModalSets.value || 3) : 3;
    closeExModal();
    if (mode === 'swap' && exUid) {
      await sendRemoteCmd('swap_exercise', { exUid: exUid, newExId: exId });
    } else if (mode === 'add') {
      await sendRemoteCmd('add_exercise', { exId: exId, sets: setsN, focus: false });
    }
  }

  async function openExModal(mode, exUid, exName) {
    closeExMenu();
    modalMode = mode;
    modalExUid = exUid || '';
    modalKbIdx = 0;
    if (exModalTitle) exModalTitle.textContent = mode === 'swap' ? ('Swap ' + (exName || 'Exercise')) : 'Add Exercise to Workout';
    if (exModalSets) exModalSets.hidden = mode !== 'add';
    if (exModalIn) exModalIn.value = '';
    if (exModalList) exModalList.innerHTML = '<div class="mu-empty">Loading exercises...</div>';
    if (exModalBg) exModalBg.hidden = false;
    await ensureExerciseCatalog();
    paintModalList();
    if (exModalIn) setTimeout(() => { try { exModalIn.focus(); } catch {} }, 30);
  }

  const openExMenu = (btn) => {
    if (!exMenuEl || !btn) return;
    const exUid = btn.getAttribute('data-st-menu') || '';
    const exName = btn.getAttribute('data-st-name') || 'Exercise';
    if (!exUid) return;
    if (!exMenuEl.hidden && menuExUid === exUid) { closeExMenu(); return; }
    menuExUid = exUid;
    exMenuEl.innerHTML = ''
      + '<button type="button" data-wm-act="add_set">＋ Add Set</button>'
      + '<button type="button" class="dng" data-wm-act="delete_set">− Remove Last Set</button>'
      + '<button type="button" data-wm-act="swap">⇄ Swap Exercise…</button>'
      + '<button type="button" data-wm-act="add_ex">＋ Add Exercise…</button>';
    const r = btn.getBoundingClientRect();
    exMenuEl.hidden = false;
    const mw = exMenuEl.offsetWidth || 210;
    exMenuEl.style.left = Math.max(8, Math.min(window.innerWidth - mw - 8, r.right - mw)) + 'px';
    exMenuEl.style.top = Math.min(window.innerHeight - 190, r.bottom + 6) + 'px';
    exMenuEl.querySelectorAll('[data-wm-act]').forEach((b) => {
      b.addEventListener('click', () => {
        const act = b.getAttribute('data-wm-act');
        closeExMenu();
        if (act === 'add_set') sendRemoteCmd('add_set', { exUid: exUid });
        else if (act === 'delete_set') sendRemoteCmd('delete_set', { exUid: exUid });
        else if (act === 'swap') openExModal('swap', exUid, exName);
        else if (act === 'add_ex') openExModal('add', exUid, exName);
      });
    });
  };

  const triggerCamReplayFromEl = (el) => {
    if (!el) return;
    const url = el.getAttribute('data-clip-url') || '';
    if (!url) return;
    const cam = el.getAttribute('data-clip-cam') || 'Gym Cam';
    const stCardEl = el.closest && el.closest('.st-card');
    const rowEl = el.closest && el.closest('.s-row');
    const cTag = (rowEl && rowEl.querySelector('.s-tag') && rowEl.querySelector('.s-tag').textContent || '').replace(/^▶\\s*/, '').trim();
    const title = el.getAttribute('data-clip-title') || (stCardEl && stCardEl.getAttribute('data-ex-name')) || 'Form Replay';
    const sub = el.getAttribute('data-clip-sub') || [cTag, cam].filter(Boolean).join(' · ');
    startLocalSetReplay({
      url: url,
      camera: cam,
      t0: Number(el.getAttribute('data-clip-t0') || 0),
      t1: Number(el.getAttribute('data-clip-t1') || 0),
      title: title,
      sub: sub,
    });
  };

  if (appEl) {
    appEl.addEventListener('click', (ev) => {
      const target = ev.target;
      if (!target || typeof target.closest !== 'function') return;
      const menuBtn = target.closest('.st-menu-btn');
      if (menuBtn) {
        ev.stopPropagation();
        openExMenu(menuBtn);
        return;
      }
      const camIc = target.closest('.s-cam-ic.ready');
      if (camIc) {
        ev.stopPropagation();
        triggerCamReplayFromEl(camIc);
        return;
      }
      const chkEl = target.closest('[data-wb-chk]');
      if (chkEl) {
        const row = chkEl.closest('.s-row[data-ex-uid][data-set-id]');
        if (row) {
          ev.stopPropagation();
          kbEngaged = true;
          kbExUid = row.getAttribute('data-ex-uid') || '';
          kbSetId = row.getAttribute('data-set-id') || '';
          editBuf = null;
          repaintKb();
          bumpKbIdle();
          sendRemoteCmd('toggle_set', { exUid: kbExUid, setId: kbSetId });
        }
        return;
      }
      const fldEl = target.closest('[data-wb-fld]');
      const rowEl = target.closest('.s-row[data-ex-uid][data-set-id]');
      if (rowEl) {
        const prevRow = findFocusedRow();
        if (prevRow && prevRow !== rowEl && editBuf !== null) editBuf = null;
        kbEngaged = true;
        kbExUid = rowEl.getAttribute('data-ex-uid') || '';
        kbSetId = rowEl.getAttribute('data-set-id') || '';
        if (fldEl) kbField = fldEl.getAttribute('data-wb-fld') || 'weight';
        repaintKb();
        bumpKbIdle();
      }
    });
  }
  if (clipLayer) {
    clipLayer.addEventListener('click', (ev) => {
      const target = ev.target;
      if (!target || typeof target.closest !== 'function') return;
      const cel = target.closest('.clip-el.ready');
      if (cel) { ev.stopPropagation(); triggerCamReplayFromEl(cel); }
    });
  }
  document.addEventListener('click', (ev) => {
    if (exMenuEl && !exMenuEl.hidden) {
      const t = ev.target;
      if (!exMenuEl.contains(t) && !(t && t.closest && t.closest('.st-menu-btn'))) closeExMenu();
    }
  });
  if (exModalClose) exModalClose.addEventListener('click', closeExModal);
  if (exModalBg) {
    exModalBg.addEventListener('click', (ev) => { if (ev.target === exModalBg) closeExModal(); });
  }
  if (exModalIn) {
    exModalIn.addEventListener('input', () => { modalKbIdx = 0; paintModalList(); });
    exModalIn.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape') { ev.preventDefault(); closeExModal(); return; }
      if (ev.key === 'ArrowDown' && modalFiltered.length) {
        ev.preventDefault();
        modalKbIdx = Math.min(modalFiltered.length - 1, modalKbIdx + 1);
        paintModalList();
      } else if (ev.key === 'ArrowUp' && modalFiltered.length) {
        ev.preventDefault();
        modalKbIdx = Math.max(0, modalKbIdx - 1);
        paintModalList();
      } else if (ev.key === 'Enter' && modalFiltered[modalKbIdx]) {
        ev.preventDefault();
        pickExerciseId(modalFiltered[modalKbIdx].id);
      }
    });
  }

  document.addEventListener('keydown', (ev) => {
    const finBg = document.getElementById('wbFinBg');
    if (finBg && !finBg.hidden) return;
    const calcBg = document.getElementById('wbCalcBg');
    if (calcBg && !calcBg.hidden) return;
    const muP = document.getElementById('muPanel');
    if (muP && !muP.hidden) return;
    if (exModalBg && !exModalBg.hidden) {
      if (ev.key === 'Escape') { ev.preventDefault(); closeExModal(); }
      return;
    }
    if (wbReplayEl && !wbReplayEl.hidden) {
      if (ev.key === 'Escape' || ev.key === ' ') {
        if (localReplayActive) { ev.preventDefault(); closeLocalReplay(); }
      }
      return;
    }
    const tag = (ev.target && ev.target.tagName || '').toUpperCase();
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
    if (!lastState || lastState.mode !== 'lift') return;
    const rows = getRows();
    if (!rows.length) return;

    if (ev.key === 'Escape') {
      if (exMenuEl && !exMenuEl.hidden) { closeExMenu(); return; }
      if (editBuf !== null) { editBuf = null; repaintKb(); bumpKbIdle(); return; }
      if (kbEngaged) { clearKbIdle(); kbEngaged = false; repaintKb(); }
      return;
    }
    if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
      ev.preventDefault();
      const curRow = findFocusedRow();
      if (editBuf !== null) editBuf = null;
      const curIdx = curRow ? rows.indexOf(curRow) : 0;
      const nextIdx = !kbEngaged
        ? Math.max(0, curIdx)
        : (ev.key === 'ArrowDown' ? Math.min(rows.length - 1, curIdx + 1) : Math.max(0, curIdx - 1));
      kbEngaged = true;
      kbExUid = rows[nextIdx].getAttribute('data-ex-uid') || '';
      kbSetId = rows[nextIdx].getAttribute('data-set-id') || '';
      repaintKb();
      bumpKbIdle();
      return;
    }
    if (ev.key === 'ArrowLeft' || ev.key === 'ArrowRight') {
      ev.preventDefault();
      const curRow = findFocusedRow();
      if (editBuf !== null) editBuf = null;
      kbEngaged = true;
      if (curRow) {
        kbExUid = curRow.getAttribute('data-ex-uid') || '';
        kbSetId = curRow.getAttribute('data-set-id') || '';
      }
      const hasW = !!(curRow && curRow.querySelector('[data-wb-fld="weight"]'));
      if (hasW) kbField = kbField === 'weight' ? 'reps' : 'weight';
      else kbField = 'reps';
      repaintKb();
      bumpKbIdle();
      return;
    }
    if (ev.key === 'Enter') {
      ev.preventDefault();
      const curRow = findFocusedRow();
      if (!curRow) return;
      if (editBuf !== null) {
        commitPendingEdit(curRow);
        bumpKbIdle();
      }
      return;
    }
    if (ev.key === ' ') {
      ev.preventDefault();
      const curRow = findFocusedRow();
      if (!curRow) return;
      kbEngaged = true;
      kbExUid = curRow.getAttribute('data-ex-uid') || '';
      kbSetId = curRow.getAttribute('data-set-id') || '';
      editBuf = null;
      repaintKb();
      bumpKbIdle();
      sendRemoteCmd('toggle_set', { exUid: kbExUid, setId: kbSetId });
      return;
    }
    if (/^[0-9]$/.test(ev.key) || (ev.key === '.' && kbField === 'weight')) {
      if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
      ev.preventDefault();
      const curRow = findFocusedRow();
      if (!curRow) return;
      kbEngaged = true;
      kbExUid = curRow.getAttribute('data-ex-uid') || '';
      kbSetId = curRow.getAttribute('data-set-id') || '';
      if (editBuf === null) editBuf = ev.key === '.' ? '0.' : ev.key;
      else if (!(ev.key === '.' && editBuf.indexOf('.') >= 0) && editBuf.length < 6) editBuf += ev.key;
      repaintKb();
      bumpKbIdle();
      return;
    }
    if (ev.key === 'Backspace' && kbEngaged) {
      ev.preventDefault();
      if (editBuf !== null && editBuf.length > 0) editBuf = editBuf.slice(0, -1);
      else editBuf = '';
      repaintKb();
      bumpKbIdle();
      return;
    }
    if ((ev.key === '+' || ev.key === '=' || ev.key === '-') && kbEngaged && !ev.ctrlKey && !ev.metaKey) {
      ev.preventDefault();
      const curRow = findFocusedRow();
      if (!curRow) return;
      const exUid = curRow.getAttribute('data-ex-uid') || '';
      const setId = curRow.getAttribute('data-set-id') || '';
      const step = kbField === 'weight' ? 5 : 1;
      const sign = ev.key === '-' ? -1 : 1;
      const curVal = Number(editBuf !== null && editBuf !== '' ? editBuf : curRow.getAttribute(kbField === 'weight' ? 'data-w' : 'data-r')) || 0;
      const nextVal = Math.max(kbField === 'weight' ? 0 : 1, curVal + sign * step);
      editBuf = null;
      repaintKb();
      bumpKbIdle();
      const payload = { exUid: exUid, setId: setId };
      if (kbField === 'weight') payload.weight = nextVal;
      else payload.reps = nextVal;
      sendRemoteCmd('edit_set', payload);
    }
  });
})();

/* ---- F4 e1RM + Standard Calculator Popup ---- */
(() => {
  const calcBg = document.getElementById('wbCalcBg');
  const calcClose = document.getElementById('wbCalcClose');
  const e1rmPane = document.getElementById('wbCalcE1rm');
  const stdPane = document.getElementById('wbCalcStd');
  const e1rmW = document.getElementById('e1rmW');
  const e1rmR = document.getElementById('e1rmR');
  const e1rmAvgVal = document.getElementById('e1rmAvgVal');
  const e1rmEpley = document.getElementById('e1rmEpley');
  const e1rmBrzycki = document.getElementById('e1rmBrzycki');
  const e1rmLombardi = document.getElementById('e1rmLombardi');
  const e1rmPcts = document.getElementById('e1rmPcts');
  const calcExpr = document.getElementById('calcExpr');
  const calcVal = document.getElementById('calcVal');
  if (!calcBg) return;

  let calcTab = 'e1rm';
  let curStr = '0';
  let accVal = null;
  let pendingOp = '';
  let resetNext = false;

  const fmtLb = (n) => (n != null && isFinite(n) && n > 0) ? (Math.round(n) + ' lb') : '—';

  const recomputeE1rm = () => {
    const w = parseFloat((e1rmW && e1rmW.value || '').trim());
    const r = parseFloat((e1rmR && e1rmR.value || '').trim());
    if (!(w > 0) || !(r >= 1)) {
      if (e1rmAvgVal) e1rmAvgVal.textContent = '—';
      if (e1rmEpley) e1rmEpley.textContent = '—';
      if (e1rmBrzycki) e1rmBrzycki.textContent = '—';
      if (e1rmLombardi) e1rmLombardi.textContent = '—';
      if (e1rmPcts) e1rmPcts.innerHTML = '';
      return;
    }
    const epley = r === 1 ? w : w * (1 + r / 30);
    const brzycki = r === 1 ? w : (r < 37 ? (w * 36 / (37 - r)) : null);
    const lombardi = r === 1 ? w : (w * Math.pow(r, 0.10));
    const vals = [epley, brzycki, lombardi].filter((v) => v != null && isFinite(v));
    const avg = vals.length ? (vals.reduce((a, b) => a + b, 0) / vals.length) : 0;
    if (e1rmAvgVal) e1rmAvgVal.textContent = fmtLb(avg);
    if (e1rmEpley) e1rmEpley.textContent = fmtLb(epley);
    if (e1rmBrzycki) e1rmBrzycki.textContent = brzycki != null ? fmtLb(brzycki) : 'N/A';
    if (e1rmLombardi) e1rmLombardi.textContent = fmtLb(lombardi);
    if (e1rmPcts && avg > 0) {
      e1rmPcts.innerHTML = [95, 90, 85, 80, 75, 70].map((pct) => {
        const raw = Math.round(avg * (pct / 100));
        return '<div class="e1rm-pct"><small>' + pct + '%</small><b>' + raw + '</b></div>';
      }).join('');
    }
  };

  const paintStd = () => {
    if (calcVal) calcVal.textContent = curStr;
    if (calcExpr) {
      const sym = pendingOp === '*' ? '×' : pendingOp === '/' ? '÷' : pendingOp === '-' ? '−' : pendingOp;
      calcExpr.textContent = (accVal != null && pendingOp) ? (accVal + ' ' + sym) : '';
    }
  };

  const applyOp = (a, b, op) => {
    if (op === '+') return a + b;
    if (op === '-') return a - b;
    if (op === '*') return a * b;
    if (op === '/') return b === 0 ? 0 : (a / b);
    return b;
  };

  const fmtNum = (n) => {
    if (!isFinite(n)) return '0';
    const r = Math.round(n * 100000) / 100000;
    return String(r);
  };

  const pressCalcKey = (k) => {
    if (k === 'C') { curStr = '0'; accVal = null; pendingOp = ''; resetNext = false; paintStd(); return; }
    if (k === 'BS') {
      if (resetNext) { curStr = '0'; resetNext = false; }
      else curStr = curStr.length > 1 ? curStr.slice(0, -1) : '0';
      paintStd();
      return;
    }
    if (k === '%') {
      const v = parseFloat(curStr) || 0;
      curStr = fmtNum(accVal != null && pendingOp ? (accVal * v / 100) : (v / 100));
      paintStd();
      return;
    }
    if (/^[0-9]$/.test(k)) {
      if (resetNext || curStr === '0') { curStr = k; resetNext = false; }
      else if (curStr.length < 12) curStr += k;
      paintStd();
      return;
    }
    if (k === '.') {
      if (resetNext) { curStr = '0.'; resetNext = false; }
      else if (curStr.indexOf('.') < 0) curStr += '.';
      paintStd();
      return;
    }
    if (k === '+' || k === '-' || k === '*' || k === '/') {
      const curNum = parseFloat(curStr) || 0;
      if (accVal != null && pendingOp && !resetNext) {
        accVal = applyOp(accVal, curNum, pendingOp);
        curStr = fmtNum(accVal);
      } else {
        accVal = curNum;
      }
      pendingOp = k;
      resetNext = true;
      paintStd();
      return;
    }
    if (k === '=' || k === 'Enter') {
      if (accVal != null && pendingOp) {
        const curNum = parseFloat(curStr) || 0;
        curStr = fmtNum(applyOp(accVal, curNum, pendingOp));
        accVal = null;
        pendingOp = '';
        resetNext = true;
        paintStd();
      }
    }
  };

  const setCalcTab = (tab) => {
    calcTab = tab === 'std' ? 'std' : 'e1rm';
    calcBg.querySelectorAll('[data-calc-tab]').forEach((b) => {
      b.classList.toggle('act', b.getAttribute('data-calc-tab') === calcTab);
    });
    if (e1rmPane) e1rmPane.hidden = calcTab !== 'e1rm';
    if (stdPane) stdPane.hidden = calcTab !== 'std';
    if (calcTab === 'e1rm' && e1rmW) {
      setTimeout(() => { try { e1rmW.focus(); e1rmW.select(); } catch {} }, 30);
    }
  };

  const prefillFromActiveLift = () => {
    if (!lastState || lastState.mode !== 'lift' || !lastState.lift || !lastState.lift.stage) return;
    const sts = lastState.lift.stage.stations || [];
    const st = sts.find((x) => x.isActive) || sts[0];
    if (!st || !Array.isArray(st.sets)) return;
    const slot = st.sets.find((x) => x.state === 'active') || st.sets.find((x) => x.rawWeight > 0 && x.rawReps > 0);
    if (slot && e1rmW && e1rmR) {
      if (slot.rawWeight > 0) e1rmW.value = String(slot.rawWeight);
      if (slot.rawReps > 0) e1rmR.value = String(slot.rawReps);
    }
  };

  const closeCalc = () => {
    if (calcBg.hidden) return false;
    calcBg.hidden = true;
    return true;
  };

  const toggleCalc = () => {
    if (!calcBg.hidden) { closeCalc(); return; }
    prefillFromActiveLift();
    recomputeE1rm();
    calcBg.hidden = false;
    setCalcTab('e1rm');
  };

  window.__armoryToggleCalc = toggleCalc;
  window.__armoryCloseCalc = closeCalc;

  calcBg.querySelectorAll('[data-calc-tab]').forEach((b) => {
    b.addEventListener('click', () => setCalcTab(b.getAttribute('data-calc-tab')));
  });
  if (calcClose) calcClose.addEventListener('click', closeCalc);
  calcBg.addEventListener('click', (ev) => { if (ev.target === calcBg) closeCalc(); });
  if (e1rmW) {
    e1rmW.addEventListener('input', recomputeE1rm);
    e1rmW.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter' && e1rmR) { ev.preventDefault(); e1rmR.focus(); e1rmR.select(); }
    });
  }
  if (e1rmR) {
    e1rmR.addEventListener('input', recomputeE1rm);
    e1rmR.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter' && e1rmW) { ev.preventDefault(); e1rmW.focus(); e1rmW.select(); }
    });
  }
  calcBg.querySelectorAll('[data-ck]').forEach((b) => {
    b.addEventListener('click', () => pressCalcKey(b.getAttribute('data-ck')));
  });
  document.addEventListener('keydown', (ev) => {
    if (calcBg.hidden) return;
    if (ev.key === 'Escape') { ev.preventDefault(); closeCalc(); return; }
    if (calcTab === 'std') {
      if (/^[0-9.+*/-]$/.test(ev.key) || ev.key === '%' || ev.key === '=' || ev.key === 'Enter') {
        ev.preventDefault();
        pressCalcKey(ev.key);
      } else if (ev.key === 'Backspace') {
        ev.preventDefault();
        pressCalcKey('BS');
      } else if (ev.key === 'c' || ev.key === 'C') {
        ev.preventDefault();
        pressCalcKey('C');
      }
    }
  });
})();

/* ---- Wallboard Finish Workout, RPE Questionnaire, Intervals.icu Upload & Close Gym ---- */
(() => {
  const isLocalPreview = location.protocol === 'about:' || location.protocol === 'blob:';
  const isMusicSolo = (location.pathname === '/music' || location.pathname === '/music/' || /[?&]music=1\\b/i.test(location.search || ''));
  if (isMusicSolo) return;

  const finPill = document.getElementById('wbFinPill');
  const finPillTxt = document.getElementById('wbFinPillTxt');
  const finBg = document.getElementById('wbFinBg');
  const finTitle = document.getElementById('wbFinTitle');
  const finSub = document.getElementById('wbFinSub');
  const finClose = document.getElementById('wbFinClose');
  const finUnf = document.getElementById('wbFinUnf');
  const finUnfMsg = document.getElementById('wbFinUnfMsg');
  const finRpe = document.getElementById('wbFinRpe');
  const finStatus = document.getElementById('wbFinStatus');
  const finPreAct = document.getElementById('wbFinPreAct');
  const finDoneAct = document.getElementById('wbFinDoneAct');
  const finCancel = document.getElementById('wbFinCancel');
  const finGo = document.getElementById('wbFinGo');
  const finGoClose = document.getElementById('wbFinGoClose');
  const finDoneClose = document.getElementById('wbFinDoneClose');
  const finCloseGymBtn = document.getElementById('wbFinCloseGymBtn');
  if (!finPill || !finBg) return;

  let selRpe = null;
  let selUnfMode = '';
  let finBusy = false;
  let finDoneSessionId = '';
  let finDoneTitle = '';
  let prevSid = '';
  let prevSetsDone = null;
  let autoDismissedKey = '';
  let pendingAutoPopKey = '';
  let autoPopTimer = 0;

  const showToast = (msg, isErr) => {
    if (typeof window.__wbShowToast === 'function') window.__wbShowToast(msg, !!isErr);
  };

  const setStatus = (txt, cls) => {
    if (!finStatus) return;
    if (!txt) { finStatus.hidden = true; finStatus.textContent = ''; finStatus.className = 'fin-status'; return; }
    finStatus.textContent = txt;
    finStatus.className = 'fin-status' + (cls ? (' ' + cls) : '');
    finStatus.hidden = false;
  };

  const unfinishedInfo = (st) => {
    const l = st && st.mode === 'lift' ? st.lift : null;
    if (!l) return { count: 0, summary: '' };
    const rem = Math.max(0, Number(l.setsTotal || 0) - Number(l.setsDone || 0));
    if (rem <= 0) return { count: 0, summary: '' };
    const exList = (st.remote && Array.isArray(st.remote.exercises)) ? st.remote.exercises : [];
    const parts = [];
    for (let i = 0; i < exList.length; i++) {
      const ex = exList[i];
      const left = Array.isArray(ex.sets) ? ex.sets.filter((x) => !x.done).length : 0;
      if (left > 0) parts.push((ex.name || 'Exercise') + ' (' + left + ')');
    }
    return { count: rem, summary: parts.slice(0, 4).join(' · ') + (parts.length > 4 ? ' …' : '') };
  };

  const paintRpeButtons = () => {
    if (!finRpe) return;
    finRpe.querySelectorAll('[data-fin-rpe]').forEach((b) => {
      b.classList.toggle('on', selRpe != null && Number(b.getAttribute('data-fin-rpe')) === selRpe);
    });
  };

  const paintUnfButtons = () => {
    finBg.querySelectorAll('[data-fin-unf]').forEach((b) => {
      b.classList.toggle('act', b.getAttribute('data-fin-unf') === selUnfMode);
    });
  };

  const updateActionEnabled = () => {
    const unf = unfinishedInfo(lastState);
    const hasLogged = !!(lastState && lastState.mode === 'lift' && lastState.lift && Number(lastState.lift.setsDone || 0) > 0);
    const needUnfChoice = !finDoneSessionId && hasLogged && unf.count > 0 && !selUnfMode;
    if (finGo) finGo.disabled = finBusy || needUnfChoice;
    if (finGoClose) finGoClose.disabled = finBusy || needUnfChoice;
    if (finCancel) finCancel.disabled = finBusy;
    if (finCloseGymBtn) finCloseGymBtn.disabled = finBusy;
    if (finDoneClose) finDoneClose.disabled = finBusy;
  };

  const syncBottomDock = () => {
    const np = document.getElementById('wbNpPill');
    const fp = document.getElementById('wbFinPill');
    const show = !!((np && !np.hidden) || (fp && !fp.hidden));
    const prev = document.body.classList.contains('wb-has-dock');
    if (show !== prev) {
      document.body.classList.toggle('wb-has-dock', show);
      if (typeof syncClips === 'function') requestAnimationFrame(syncClips);
    }
  };
  window.__wbSyncDock = syncBottomDock;

  const paintFinPill = (st) => {
    const replayOn = !!(wbReplayEl && !wbReplayEl.hidden);
    const lift = st && st.mode === 'lift' ? st.lift : null;
    if (!lift || replayOn) {
      finPill.hidden = true;
      syncBottomDock();
      return;
    }
    const done = Number(lift.setsDone || 0);
    const tot = Number(lift.setsTotal || 0);
    const allDone = tot > 0 && done >= tot;
    finPill.classList.toggle('ready', allDone);
    if (finPillTxt) finPillTxt.textContent = allDone ? 'All Sets Done · Finish' : 'Finish Workout';
    finPill.hidden = false;
    syncBottomDock();
  };

  const openFinishModal = (fromAuto) => {
    if (isLocalPreview) return;
    const st = lastState;
    const l = st && st.mode === 'lift' ? st.lift : null;
    if (!l && !finDoneSessionId) return;
    if (typeof window.__armoryCloseCalc === 'function') window.__armoryCloseCalc();
    finDoneSessionId = '';
    finDoneTitle = (l && l.title) || 'Workout';
    selRpe = null;
    selUnfMode = '';
    finBusy = false;
    setStatus('', '');
    if (finTitle) finTitle.textContent = (fromAuto ? 'Workout Complete · ' : 'Finish ') + finDoneTitle;
    if (finSub && l) {
      const bits = [
        (l.setsDone || 0) + '/' + (l.setsTotal || 0) + ' sets',
        (l.volumeText && l.volumeText !== '0') ? l.volumeText : '',
        l.elapsedSec ? mmss(l.elapsedSec) : '',
      ].filter(Boolean);
      finSub.textContent = bits.join(' · ');
    }
    const unf = unfinishedInfo(st);
    const hasLogged = !!(l && Number(l.setsDone || 0) > 0);
    if (finUnf && finUnfMsg) {
      if (hasLogged && unf.count > 0) {
        finUnfMsg.textContent = unf.count + ' unfinished set' + (unf.count === 1 ? '' : 's') + (unf.summary ? (': ' + unf.summary) : '') + ' — choose what to do:';
        finUnf.hidden = false;
      } else {
        finUnf.hidden = true;
      }
    }
    if (finPreAct) finPreAct.hidden = false;
    if (finDoneAct) finDoneAct.hidden = true;
    paintRpeButtons();
    paintUnfButtons();
    updateActionEnabled();
    finBg.hidden = false;
  };

  const closeFinishModal = () => {
    if (finBusy) return;
    const st = lastState;
    const l = st && st.mode === 'lift' ? st.lift : null;
    const sid = (st && st.remote && st.remote.sessionId) || '';
    if (l && Number(l.setsTotal || 0) > 0 && Number(l.setsDone || 0) >= Number(l.setsTotal || 0)) {
      autoDismissedKey = sid + '|' + l.setsTotal;
    }
    pendingAutoPopKey = '';
    if (autoPopTimer) { clearTimeout(autoPopTimer); autoPopTimer = 0; }
    finBg.hidden = true;
    finDoneSessionId = '';
    setStatus('', '');
  };
  window.__wbCloseFinish = closeFinishModal;

  const tryFlushPendingAutoPop = () => {
    if (!pendingAutoPopKey) return;
    const replayOn = !!(wbReplayEl && !wbReplayEl.hidden);
    const muP = document.getElementById('muPanel');
    const calcBg = document.getElementById('wbCalcBg');
    const exBg = document.getElementById('wbExModalBg');
    if (replayOn || (muP && !muP.hidden) || (calcBg && !calcBg.hidden) || (exBg && !exBg.hidden) || !finBg.hidden) return;
    const st = lastState;
    const l = st && st.mode === 'lift' ? st.lift : null;
    const sid = (st && st.remote && st.remote.sessionId) || '';
    const keyNow = l ? (sid + '|' + l.setsTotal) : '';
    if (!l || Number(l.setsDone || 0) < Number(l.setsTotal || 0) || keyNow !== pendingAutoPopKey || keyNow === autoDismissedKey) {
      pendingAutoPopKey = '';
      return;
    }
    pendingAutoPopKey = '';
    openFinishModal(true);
  };

  window.__wbOnReplayToggle = (open) => {
    paintFinPill(lastState);
    if (!open && pendingAutoPopKey) {
      if (autoPopTimer) clearTimeout(autoPopTimer);
      autoPopTimer = setTimeout(() => { autoPopTimer = 0; tryFlushPendingAutoPop(); }, 450);
    }
  };

  window.__wbOnStateRender = (st) => {
    paintFinPill(st);
    const l = st && st.mode === 'lift' ? st.lift : null;
    if (!l) {
      prevSid = '';
      prevSetsDone = null;
      pendingAutoPopKey = '';
      if (autoPopTimer) { clearTimeout(autoPopTimer); autoPopTimer = 0; }
      return;
    }
    const sid = (st.remote && st.remote.sessionId) || l.title || 'lift';
    const done = Number(l.setsDone || 0);
    const tot = Number(l.setsTotal || 0);
    const key = sid + '|' + tot;
    if (prevSid === sid && prevSetsDone != null && prevSetsDone < tot && tot > 0 && done >= tot && key !== autoDismissedKey && finBg.hidden) {
      pendingAutoPopKey = key;
      if (autoPopTimer) clearTimeout(autoPopTimer);
      autoPopTimer = setTimeout(() => { autoPopTimer = 0; tryFlushPendingAutoPop(); }, 650);
    }
    prevSid = sid;
    prevSetsDone = done;
  };

  async function runCloseGym() {
    setStatus('Closing gym (Lights, Denon, Cube & TVs)…', 'busy');
    try {
      const r = await fetch('/api/displays/action', {
        method: 'POST',
        cache: 'no-store',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ target: 'close_gym', action: 'run' }),
      });
      const d = await r.json().catch(() => ({}));
      if (r.ok && d && d.ok !== false) {
        setStatus('✓ Gym closing — lights & AV powering down', 'ok');
        showToast('Closing gym…', false);
      } else {
        setStatus('Close Gym warning: ' + ((d && (d.error || d.message)) || ('HTTP ' + r.status)), 'warn');
      }
    } catch (e) {
      setStatus('Could not reach OptiPlex display control: ' + String(e), 'err');
    }
  }

  async function runFinish(andCloseGym) {
    if (finBusy) return;
    const unf = unfinishedInfo(lastState);
    const hasLogged = !!(lastState && lastState.mode === 'lift' && lastState.lift && Number(lastState.lift.setsDone || 0) > 0);
    if (hasLogged && unf.count > 0 && !selUnfMode) {
      setStatus('Pick what to do with unfinished sets first.', 'warn');
      return;
    }
    finBusy = true;
    updateActionEnabled();
    setStatus('Finishing workout & uploading to Intervals.icu…', 'busy');
    try {
      const payload = {
        unfinishedMode: (hasLogged && unf.count > 0) ? selUnfMode : 'delete',
        deferWallboardSleepSec: andCloseGym ? 15 : 180,
      };
      if (selRpe != null) payload.rpe = selRpe;
      const r = await fetch('/api/remote/cmd', {
        method: 'POST',
        cache: 'no-store',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'finish_workout', payload: payload }),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok || d.ok === false) {
        setStatus(d.error || d.message || ('Finish failed (HTTP ' + r.status + ')'), 'err');
        finBusy = false;
        updateActionEnabled();
        return;
      }
      finDoneSessionId = String(d.sessionId || '');
      if (d.summary && finSub) {
        const s = d.summary;
        finSub.textContent = [
          s.sets + ' sets',
          s.volumeText || '',
          s.durationSec ? mmss(s.durationSec) : '',
          s.prsCount > 0 ? ('★ ' + s.prsCount + ' PR' + (s.prsCount === 1 ? '' : 's')) : '',
        ].filter(Boolean).join(' · ');
      }
      if (finTitle) finTitle.textContent = '✓ Finished ' + ((d.summary && d.summary.title) || finDoneTitle);
      if (finUnf) finUnf.hidden = true;
      if (finPreAct) finPreAct.hidden = true;
      if (finDoneAct) finDoneAct.hidden = false;
      const rpeTag = selRpe != null ? (' · RPE ' + selRpe) : '';
      if (d.upload === 'done') {
        setStatus('✓ Uploaded to Intervals.icu' + rpeTag, 'ok');
      } else if (d.uploadError) {
        setStatus('Saved on phone' + rpeTag + ' · Intervals.icu queued (' + d.uploadError + ')', 'warn');
      } else {
        setStatus('✓ Saved & uploading to Intervals.icu' + rpeTag, 'ok');
      }
      setTimeout(pollOnce, 250);
      if (andCloseGym) {
        await runCloseGym();
      }
    } catch (e) {
      setStatus('Could not reach phone remote: ' + String(e), 'err');
    } finally {
      finBusy = false;
      updateActionEnabled();
    }
  }

  async function pickRpe(val) {
    if (finBusy) return;
    selRpe = val;
    paintRpeButtons();
    if (!finDoneSessionId) return;
    finBusy = true;
    updateActionEnabled();
    setStatus('Syncing RPE ' + val + ' to Intervals.icu…', 'busy');
    try {
      const r = await fetch('/api/remote/cmd', {
        method: 'POST',
        cache: 'no-store',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'set_session_rpe', payload: { sessionId: finDoneSessionId, rpe: val } }),
      });
      const d = await r.json().catch(() => ({}));
      if (r.ok && d.ok !== false) {
        setStatus(d.upload === 'done' ? ('✓ RPE ' + val + ' synced to Intervals.icu') : ('✓ RPE ' + val + ' saved on phone'), 'ok');
      } else {
        setStatus(d.error || ('Could not save RPE (' + r.status + ')'), 'warn');
      }
    } catch (e) {
      setStatus('Could not sync RPE: ' + String(e), 'err');
    } finally {
      finBusy = false;
      updateActionEnabled();
    }
  }

  finPill.addEventListener('click', () => openFinishModal(false));
  if (finClose) finClose.addEventListener('click', closeFinishModal);
  if (finCancel) finCancel.addEventListener('click', closeFinishModal);
  if (finDoneClose) finDoneClose.addEventListener('click', closeFinishModal);
  finBg.addEventListener('click', (ev) => { if (ev.target === finBg) closeFinishModal(); });
  finBg.querySelectorAll('[data-fin-unf]').forEach((b) => {
    b.addEventListener('click', () => {
      if (finBusy) return;
      selUnfMode = b.getAttribute('data-fin-unf') || '';
      paintUnfButtons();
      updateActionEnabled();
    });
  });
  if (finRpe) {
    finRpe.querySelectorAll('[data-fin-rpe]').forEach((b) => {
      b.addEventListener('click', () => {
        const v = Number(b.getAttribute('data-fin-rpe'));
        if (v >= 3 && v <= 10) void pickRpe(v);
      });
    });
  }
  if (finGo) finGo.addEventListener('click', () => void runFinish(false));
  if (finGoClose) finGoClose.addEventListener('click', () => void runFinish(true));
  if (finCloseGymBtn) {
    finCloseGymBtn.addEventListener('click', async () => {
      if (finBusy) return;
      finBusy = true;
      updateActionEnabled();
      try { await runCloseGym(); } finally { finBusy = false; updateActionEnabled(); }
    });
  }
  document.addEventListener('keydown', (ev) => {
    if (finBg.hidden) return;
    if (ev.key === 'Escape') { ev.preventDefault(); closeFinishModal(); return; }
    if (!ev.ctrlKey && !ev.metaKey && !ev.altKey) {
      if (/^[3-9]$/.test(ev.key)) { ev.preventDefault(); void pickRpe(Number(ev.key)); }
      else if (ev.key === '0') { ev.preventDefault(); void pickRpe(10); }
    }
  });
})();

/* ---- Wallboard 80/20 Room Control modal (parity with Phone Room sheet) ---- */
(() => {
  const isLocalPreview = location.protocol === 'about:' || location.protocol === 'blob:';
  const rmBg = document.getElementById('wbRoomBg');
  if (!rmBg) return;
  const q = (id) => document.getElementById(id);
  const rmSub = q('wbRmSub');
  const rmMoreBtn = q('wbRmMoreBtn');
  const rmCloseBtn = q('wbRmCloseBtn');
  const rmToast = q('wbRmToast');
  const rmMain = q('wbRmMain');
  const rmAdv = q('wbRmAdv');
  const rmLightBtn = q('wbRmLightBtn');
  const rmLightSt = q('wbRmLightSt');
  const rmGymBtn = q('wbRmGymBtn');
  const rmGymLbl = q('wbRmGymLbl');
  const rmGymSub = q('wbRmGymSub');
  const rmFanSlots = q('wbRmFanSlots');
  const rmExtraFans = q('wbRmExtraFans');
  const rmMuteBtn = q('wbRmMuteBtn');
  const rmVolAbs = q('wbRmVolAbs');
  const rmVolDb = q('wbRmVolDb');
  const rmDispLbl = q('wbRmDispLbl');
  const rmHdmiLbl = q('wbRmHdmiLbl');
  const rmAvrPwr = q('wbRmAvrPwr');
  const rmMusicSec = q('wbRmMusicSec');
  const rmMusicLbl = q('wbRmMusicLbl');
  const rmMusicNow = q('wbRmMusicNow');
  const rmMuToggle = q('wbRmMuToggle');
  const rmMuLike = q('wbRmMuLike');

  let rmState = null;
  let rmAdvOpen = false;
  let rmPoll = null;
  let rmToastTimer = null;
  let rmCloseArmed = false;
  let rmCloseTimer = null;
  let rmAvrArmed = false;
  let rmAvrTimer = null;
  let rmGymBusy = false;
  let rmVolAbsNum = null;
  let rmVolMax = 80;
  let rmVolInFlight = false;
  let rmVolTarget = null;
  let rmVolDelta = 0;
  let rmEditUntil = 0;

  const showRmToast = (msg, isErr) => {
    if (!rmToast) return;
    if (!msg) { rmToast.hidden = true; return; }
    rmToast.textContent = msg;
    rmToast.className = 'wb-rm-toast' + (isErr ? ' err' : '');
    rmToast.hidden = false;
    if (rmToastTimer) clearTimeout(rmToastTimer);
    rmToastTimer = setTimeout(() => { rmToast.hidden = true; }, 3400);
  };

  const dispOn = (p) => {
    const s = String(p || '').trim().toLowerCase();
    if (!s) return null;
    if (s === 'on' || s === 'poweron' || s === 'awake' || s === 'active') return true;
    if (s === 'off' || s === 'poweroff' || s === 'asleep' || s === 'standby' || s === 'displayoff') return false;
    return null;
  };

  const gymActive = (st) => {
    if (!st) return false;
    if (st.audio && st.audio.ok && String(st.audio.power || '').toUpperCase() === 'ON') return true;
    if (Array.isArray(st.lights) && st.lights.some((l) => l && l.on === true)) return true;
    if (Array.isArray(st.fans) && st.fans.some((f) => f && f.on === true)) return true;
    const d = st.displays || {};
    if (dispOn(d.mainTv && d.mainTv.power) === true) return true;
    if (dispOn(d.spinTv && d.spinTv.power) === true) return true;
    if (dispOn(d.wallboard && d.wallboard.power) === true) return true;
    return false;
  };

  const resolveFans = (fans) => {
    const list = Array.isArray(fans) ? fans : [];
    const used = {};
    const pick = (rx) => list.find((f) => f && !used[f.id] && (rx.test(String(f.id || '')) || rx.test(String(f.label || ''))));
    const tr = pick(/tread|run/i);
    if (tr) used[tr.id] = true;
    const bk = pick(/spin|bike|air/i);
    if (bk) used[bk.id] = true;
    const mk = (slot, fid, flbl, live) => (live && live.available)
      ? { slot: slot, id: live.id, label: live.label || flbl, paired: true, on: live.on, type: live.type, level: live.level, levels: live.levels }
      : { slot: slot, id: fid, label: flbl, paired: false, on: null, type: 'toggle' };
    return {
      slots: [mk('tread', 'tread_fan', 'Tread Fan', tr), mk('bike', 'bike_fan', 'Spin / Air Fan', bk)],
      extra: list.filter((f) => f && !used[f.id]),
    };
  };

  const clampVol = (v) => {
    const hi = Math.max(40, Math.min(98, Number.isFinite(rmVolMax) ? rmVolMax : 80));
    return Math.round(Math.max(20, Math.min(hi, v)) * 2) / 2;
  };

  const paintVol = (v, standby) => {
    if (v == null || !Number.isFinite(Number(v))) {
      if (rmVolAbs) rmVolAbs.textContent = '--';
      if (rmVolDb) rmVolDb.textContent = standby ? 'Standby' : '-- dB';
      return;
    }
    const n = Math.round(Number(v) * 2) / 2;
    const db = Math.round((n - 80) * 10) / 10;
    if (rmVolAbs) rmVolAbs.textContent = Number.isInteger(n) ? String(n) : n.toFixed(1);
    if (rmVolDb) rmVolDb.textContent = (db > 0 ? '+' : '') + (Number.isInteger(db) ? String(db) : db.toFixed(1)) + ' dB';
  };

  const paintRoom = () => {
    if (rmMain) {
      rmMain.classList.toggle('wb-rm-hidden', rmAdvOpen);
      rmMain.setAttribute('aria-hidden', rmAdvOpen ? 'true' : 'false');
    }
    if (rmAdv) {
      rmAdv.classList.toggle('wb-rm-hidden', !rmAdvOpen);
      rmAdv.setAttribute('aria-hidden', rmAdvOpen ? 'false' : 'true');
    }
    if (rmMoreBtn) {
      rmMoreBtn.textContent = rmAdvOpen ? '◂ Back' : 'More ▸';
      rmMoreBtn.classList.toggle('pri', rmAdvOpen);
    }

    const st = rmState;
    const fansInfo = resolveFans(st && st.fans);
    if (rmFanSlots) {
      rmFanSlots.innerHTML = fansInfo.slots.map((s) => {
        if (!s.paired) {
          return '<button class="wb-rm-fan unpaired" type="button" disabled title="Pair ' + esc(s.label) + ' on Matter Bridge to enable"><span>' + esc(s.label) + '</span><em>Not paired</em></button>';
        }
        const on = s.on === true;
        return '<button class="wb-rm-fan' + (on ? ' on' : '') + '" type="button" data-wbrm-fan="' + esc(s.id) + '" data-wbrm-fnext="' + (on ? 'off' : 'on') + '"><span>🌀 ' + esc(s.label) + '</span><em>' + (on ? 'ON' : 'OFF') + '</em></button>';
      }).join('');
    }
    if (rmExtraFans) {
      rmExtraFans.innerHTML = fansInfo.extra.map((f) => {
        const on = f.on === true;
        return '<button class="wb-rm-fan' + (on ? ' on' : '') + '" style="width:100%;margin-top:5px" type="button" data-wbrm-fan="' + esc(f.id) + '" data-wbrm-fnext="' + (on ? 'off' : 'on') + '"><span>🌀 ' + esc(f.label || f.id) + '</span><em>' + (on ? 'ON' : 'OFF') + '</em></button>';
      }).join('');
    }

    if (!st) {
      if (rmSub) rmSub.textContent = 'Syncing room…';
      return;
    }

    const a = st.audio || {};
    if (a.volumeMaxAbs != null && Number.isFinite(Number(a.volumeMaxAbs))) rmVolMax = Number(a.volumeMaxAbs);
    const l = (st.lights && st.lights[0]) || null;
    const d = st.displays || {};
    const mainOn = dispOn(d.mainTv && d.mainTv.power);
    const spinOn = dispOn(d.spinTv && d.spinTv.power);
    const wbOn = dispOn(d.wallboard && d.wallboard.power);
    const tvCnt = (mainOn === true ? 1 : 0) + (spinOn === true ? 1 : 0) + (wbOn === true ? 1 : 0);

    const parts = [];
    if (l && l.on === true) parts.push('Lights ON');
    if (tvCnt > 0) parts.push(tvCnt + ' TV' + (tvCnt === 1 ? '' : 's') + ' ON');
    if (a.ok && a.power === 'ON') parts.push('Denon' + (a.volumeAbs != null ? (' ' + Math.round(Number(a.volumeAbs))) : ''));
    if (rmSub) rmSub.textContent = !a.ok ? (a.error || 'Denon unreachable') : (parts.length ? parts.join(' · ') : 'All Off · Standby');

    if (rmLightBtn && l) {
      rmLightBtn.disabled = !l.available;
      rmLightBtn.classList.toggle('lit', l.on === true);
      if (rmLightSt) rmLightSt.textContent = l.on === true ? 'ON' : (l.on === false ? 'OFF' : '--');
    }

    const active = gymActive(st);
    if (rmGymBtn) {
      rmGymBtn.disabled = rmGymBusy;
      if (rmGymBusy) {
        rmGymBtn.className = 'wb-rm-big';
        if (rmGymLbl) rmGymLbl.textContent = 'Working…';
        if (rmGymSub) rmGymSub.textContent = '';
      } else if (!active) {
        rmCloseArmed = false;
        rmGymBtn.className = 'wb-rm-big open';
        if (rmGymLbl) rmGymLbl.textContent = 'Open Gym';
        if (rmGymSub) rmGymSub.textContent = '1-tap';
      } else if (rmCloseArmed) {
        rmGymBtn.className = 'wb-rm-big armed';
        if (rmGymLbl) rmGymLbl.textContent = 'Confirm Close?';
        if (rmGymSub) rmGymSub.textContent = 'Tap';
      } else {
        rmGymBtn.className = 'wb-rm-big close';
        if (rmGymLbl) rmGymLbl.textContent = 'Close Gym';
        if (rmGymSub) rmGymSub.textContent = '2-tap';
      }
    }

    if (!rmVolInFlight && rmVolTarget === null && rmVolDelta === 0 && Date.now() >= rmEditUntil) {
      if (a.volumeAbs != null && Number.isFinite(Number(a.volumeAbs))) {
        rmVolAbsNum = clampVol(Number(a.volumeAbs));
        paintVol(rmVolAbsNum, false);
      } else {
        rmVolAbsNum = null;
        paintVol(null, a.power !== 'ON');
      }
    }
    if (rmMuteBtn) {
      rmMuteBtn.classList.toggle('dng', !!a.muted);
      rmMuteBtn.textContent = a.muted ? '🔊 Unmute' : '🔇 Mute';
    }
    const actPr = String(a.activePreset || '').toLowerCase();
    rmBg.querySelectorAll('[data-wbrm-preset]').forEach((b) => {
      b.classList.toggle('wb-rm-btn-on', a.power === 'ON' && b.getAttribute('data-wbrm-preset') === actPr);
    });

    const hdmi = String(d.hdmiOut || '').toUpperCase();
    const tvInp = String((d.mainTv && d.mainTv.input) || '').toLowerCase();
    const tvLbl = tvInp === 'hdmi1' ? 'PC' : (tvInp === 'hdmi2' ? 'Cube' : (tvInp === 'home' ? 'Home' : ''));
    if (rmHdmiLbl) rmHdmiLbl.textContent = hdmi === 'AUTO' ? 'Dual' : (hdmi ? ('Mon ' + hdmi) : '--');
    const ds = [];
    if (mainOn === true) ds.push(tvLbl ? ('Hisense (' + tvLbl + ')') : 'Hisense ON');
    if (spinOn === true) ds.push('Spin ON');
    if (wbOn === true) ds.push('WB ON');
    if (rmDispLbl) rmDispLbl.textContent = ds.length ? ds.join(' · ') : (tvLbl || 'Tap On / Off');

    rmBg.querySelectorAll('[data-wbrm-disp]').forEach((b) => {
      const act = b.getAttribute('data-wbrm-disp');
      const on = (act === 'monitor1' && hdmi === '1')
        || (act === 'monitor2' && hdmi === '2')
        || (act === 'monitor_auto' && hdmi === 'AUTO')
        || (act === 'tv_hdmi1' && mainOn !== false && tvInp === 'hdmi1')
        || (act === 'tv_hdmi2' && mainOn !== false && tvInp === 'hdmi2')
        || (act === 'tv_home' && mainOn !== false && tvInp === 'home')
        || (act === 'tv_on' && mainOn === true)
        || (act === 'tv_off' && mainOn === false)
        || (act === 'spin_on' && spinOn === true)
        || (act === 'spin_off' && spinOn === false)
        || (act === 'wallboard_on' && wbOn === true)
        || (act === 'wallboard_off' && wbOn === false);
      b.classList.toggle('wb-rm-btn-on', on);
    });
    const hisRow = q('wbRmHisRow'); if (hisRow) hisRow.hidden = d.mainTv && d.mainTv.available === false;
    const spRow = q('wbRmSpinRow'); if (spRow) spRow.hidden = d.spinTv && d.spinTv.available === false;
    const wbRow = q('wbRmWbRow'); if (wbRow) wbRow.hidden = d.wallboard && d.wallboard.available === false;

    if (rmAvrPwr) {
      if (!a.ok) { rmAvrPwr.textContent = 'AVR Offline'; rmAvrPwr.disabled = true; rmAvrPwr.className = 'mu-btn sm dng'; }
      else {
        rmAvrPwr.disabled = false;
        if (a.power === 'ON') {
          rmAvrPwr.textContent = rmAvrArmed ? 'Tap: AVR Standby' : ('AVR ON' + (a.input ? (' · ' + a.input) : ''));
          rmAvrPwr.className = 'mu-btn sm ' + (rmAvrArmed ? 'pin' : 'grn');
        } else {
          rmAvrArmed = false;
          rmAvrPwr.textContent = 'AVR Power ON';
          rmAvrPwr.className = 'mu-btn sm';
        }
      }
    }

    const m = st.music || {};
    if (rmMusicSec) rmMusicSec.hidden = m.available === false;
    const tgt = m.target === 'pc' ? 'PC' : (m.target === 'cube' ? 'Cube' : 'YouTube');
    const ttl = String(m.title || '').trim();
    const art = String(m.artist || '').trim();
    if (rmMusicLbl) rmMusicLbl.textContent = ttl ? (m.isPaused ? (tgt + ' · Paused') : tgt) : (tgt + ' · Idle');
    if (rmMusicNow) rmMusicNow.textContent = ttl ? ('♫ ' + ttl + (art ? (' · ' + art) : '')) : 'Idle — tap ▶ or Mix to start';
    const playing = !!(ttl && !m.isPaused);
    if (rmMuToggle) { rmMuToggle.textContent = playing ? '⏸' : '▶'; rmMuToggle.classList.toggle('pri', playing); }
    if (rmMuLike) rmMuLike.classList.toggle('pri', !!m.liked);
  };

  async function refreshRoom(force) {
    if (isLocalPreview) return;
    try {
      const r = await fetch('/api/room/state' + (force ? '?force=1' : ''), { cache: 'no-store' });
      const d = await r.json().catch(() => null);
      if (r.ok && d && d.ok) { rmState = d; paintRoom(); }
    } catch {}
  }

  async function sendRoom(payload, fallbackMsg) {
    try {
      const r = await fetch('/api/room/action', {
        method: 'POST',
        cache: 'no-store',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const d = await r.json().catch(() => ({}));
      if (d && d.room) { rmState = d.room; paintRoom(); }
      if (r.ok && d.ok !== false) {
        if (d.message || fallbackMsg) showRmToast(d.message || fallbackMsg, false);
      } else {
        showRmToast((d && (d.error || d.message)) || ('Action failed (HTTP ' + r.status + ')'), true);
      }
      return d;
    } catch (e) {
      showRmToast('Room error: ' + String(e), true);
      return { ok: false, error: String(e) };
    }
  }

  const pumpRmVol = () => {
    if (rmVolInFlight || (rmVolTarget === null && rmVolDelta === 0)) return;
    rmVolInFlight = true;
    (async () => {
      try {
        while (rmVolTarget !== null || rmVolDelta !== 0) {
          const payload = rmVolTarget !== null
            ? { domain: 'audio', action: 'volume_set', value: rmVolTarget }
            : { domain: 'audio', action: 'volume_step', delta: rmVolDelta };
          rmVolTarget = null;
          rmVolDelta = 0;
          rmEditUntil = Date.now() + 2000;
          const d = await sendRoom(payload, '');
          if (d && d.room && d.room.audio && d.room.audio.volumeAbs != null && rmVolTarget === null && rmVolDelta === 0) {
            rmVolAbsNum = clampVol(Number(d.room.audio.volumeAbs));
            paintVol(rmVolAbsNum, false);
          }
        }
      } finally {
        rmVolInFlight = false;
        rmEditUntil = Date.now() + 800;
      }
    })();
  };

  const runWbGym = async (act) => {
    if (rmGymBusy) return;
    rmGymBusy = true;
    rmCloseArmed = false;
    if (rmCloseTimer) { clearTimeout(rmCloseTimer); rmCloseTimer = null; }
    paintRoom();
    showRmToast(act === 'open' ? 'Opening gym (Lights, Denon, Cube & TVs)…' : 'Closing gym (Denon, Cube & TVs)…', false);
    try {
      await sendRoom({ domain: 'gym', action: act }, act === 'open' ? 'Gym opened' : 'Gym closed');
    } finally {
      rmGymBusy = false;
      paintRoom();
    }
  };

  const openRoomModal = () => {
    if (isLocalPreview) return;
    if (typeof window.__armoryCloseCalc === 'function') window.__armoryCloseCalc();
    rmAdvOpen = false;
    rmCloseArmed = false;
    rmAvrArmed = false;
    rmBg.hidden = false;
    paintRoom();
    void refreshRoom(true);
    if (rmPoll) clearInterval(rmPoll);
    rmPoll = setInterval(() => { if (!rmBg.hidden && !document.hidden) void refreshRoom(false); }, 8000);
  };

  const closeRoomModal = () => {
    if (rmBg.hidden) return false;
    pumpRmVol();
    rmBg.hidden = true;
    rmCloseArmed = false;
    rmAvrArmed = false;
    if (rmPoll) { clearInterval(rmPoll); rmPoll = null; }
    if (rmCloseTimer) { clearTimeout(rmCloseTimer); rmCloseTimer = null; }
    if (rmAvrTimer) { clearTimeout(rmAvrTimer); rmAvrTimer = null; }
    return true;
  };
  window.__armoryOpenRoom = openRoomModal;
  window.__armoryCloseRoom = closeRoomModal;

  document.addEventListener('click', (ev) => {
    const btn = ev.target && ev.target.closest ? ev.target.closest('[data-wb-room-open]') : null;
    if (btn) {
      btn.classList.add('mu-clicked');
      setTimeout(() => { try { btn.classList.remove('mu-clicked'); } catch {} }, 180);
      openRoomModal();
    }
  });

  if (rmCloseBtn) rmCloseBtn.addEventListener('click', closeRoomModal);
  if (rmMoreBtn) rmMoreBtn.addEventListener('click', () => {
    rmAdvOpen = !rmAdvOpen;
    const box = rmBg.querySelector('.wb-rm-box');
    if (box) box.scrollTop = 0;
    paintRoom();
  });
  rmBg.addEventListener('click', (ev) => {
    if (ev.target === rmBg) { closeRoomModal(); return; }
    const clickTarget = ev.target && ev.target.closest ? ev.target.closest('button') : null;
    if (clickTarget && !clickTarget.disabled) {
      clickTarget.classList.add('mu-clicked');
      setTimeout(() => { try { clickTarget.classList.remove('mu-clicked'); } catch {} }, 180);
    }
    if (ev.target.closest('#wbRmLightBtn')) {
      const l = rmState && rmState.lights && rmState.lights[0];
      const nextOn = !(l && l.on === true);
      if (l) { l.on = nextOn; paintRoom(); }
      void sendRoom({ domain: 'lights', action: nextOn ? 'on' : 'off', id: (l && l.id) || 'armory_lights' }, nextOn ? 'Lights ON' : 'Lights OFF');
      return;
    }
    if (ev.target.closest('#wbRmGymBtn')) {
      if (!gymActive(rmState)) { void runWbGym('open'); return; }
      if (!rmCloseArmed) {
        rmCloseArmed = true;
        paintRoom();
        showRmToast('Tap Confirm Close? within 4s to shut down gym AV & TVs', false);
        if (rmCloseTimer) clearTimeout(rmCloseTimer);
        rmCloseTimer = setTimeout(() => { rmCloseArmed = false; paintRoom(); }, 4000);
        return;
      }
      void runWbGym('close');
      return;
    }
    const gBtn = ev.target.closest('[data-wbrm-gym]');
    if (gBtn) {
      const act = gBtn.getAttribute('data-wbrm-gym');
      if (act === 'open' || act === 'close') void runWbGym(act);
      return;
    }
    const vBtn = ev.target.closest('[data-wbrm-vstep]');
    if (vBtn) {
      const d = Number(vBtn.getAttribute('data-wbrm-vstep') || 0);
      if (!d) return;
      rmEditUntil = Date.now() + 2500;
      if (rmVolAbsNum !== null) {
        rmVolAbsNum = clampVol(rmVolAbsNum + d);
        rmVolTarget = rmVolAbsNum;
        rmVolDelta = 0;
        paintVol(rmVolAbsNum, false);
      } else {
        rmVolDelta += d;
      }
      pumpRmVol();
      return;
    }
    if (ev.target.closest('#wbRmMuteBtn')) {
      const muted = !(rmState && rmState.audio && rmState.audio.muted);
      if (rmState && rmState.audio) { rmState.audio.muted = muted; paintRoom(); }
      void sendRoom({ domain: 'audio', action: 'mute', muted: muted }, muted ? 'Muted' : 'Unmuted');
      return;
    }
    const pBtn = ev.target.closest('[data-wbrm-preset]');
    if (pBtn) {
      const pid = pBtn.getAttribute('data-wbrm-preset');
      if (rmState && rmState.audio) { rmState.audio.activePreset = pid; rmState.audio.power = 'ON'; paintRoom(); }
      void sendRoom({ domain: 'audio', action: 'preset', preset: pid, blastGuard: true }, pid);
      return;
    }
    const dBtn = ev.target.closest('[data-wbrm-disp]');
    if (dBtn) {
      const act = dBtn.getAttribute('data-wbrm-disp');
      void sendRoom({ domain: 'displays', action: act }, act);
      return;
    }
    if (ev.target.closest('#wbRmAvrPwr')) {
      const a = rmState && rmState.audio;
      if (!a || !a.ok) return;
      if (a.power !== 'ON') {
        void sendRoom({ domain: 'audio', action: 'power', on: true }, 'Denon Power ON');
        return;
      }
      if (!rmAvrArmed) {
        rmAvrArmed = true;
        paintRoom();
        showRmToast('Tap again within 3s for Denon Standby', false);
        if (rmAvrTimer) clearTimeout(rmAvrTimer);
        rmAvrTimer = setTimeout(() => { rmAvrArmed = false; paintRoom(); }, 3000);
        return;
      }
      rmAvrArmed = false;
      void sendRoom({ domain: 'audio', action: 'power', on: false }, 'Denon Standby');
      return;
    }
    if (ev.target.closest('#wbRmMusicLink')) {
      if (typeof window.__armoryOpenMusic === 'function') {
        ev.preventDefault();
        closeRoomModal();
        window.__armoryOpenMusic();
      }
      return;
    }
    const mBtn = ev.target.closest('[data-wbrm-mu]');
    if (mBtn) {
      const act = mBtn.getAttribute('data-wbrm-mu');
      const payload = act === 'quick_mix' ? { domain: 'music', action: 'quick_mix', mixId: 'surprise' } : { domain: 'music', action: act };
      void sendRoom(payload, act);
      return;
    }
    const fBtn = ev.target.closest('[data-wbrm-fan]');
    if (fBtn && !fBtn.disabled) {
      void sendRoom({ domain: 'fans', action: fBtn.getAttribute('data-wbrm-fnext') || 'on', id: fBtn.getAttribute('data-wbrm-fan') }, 'Fan updated');
    }
  });

  document.addEventListener('keydown', (ev) => {
    if (!rmBg.hidden && ev.key === 'Escape') { ev.preventDefault(); closeRoomModal(); }
  });
})();

/* ---- Armory Music edge-triggered slide-over ---- */
(() => {
  const AUTO_HIDE_SEC = 10;
  const EDGE_DWELL_MS = 220;
  const POLL_MS = 4000;
  const isLocalPreview = location.protocol === 'about:' || location.protocol === 'blob:';
  const isMusicSolo = (location.pathname === '/music' || location.pathname === '/music/' || /[?&]music=1\\b/i.test(location.search || ''));
  const apiUrl = (p) => '/api/music' + p;

  const muEdge = document.getElementById('muEdge');
  const muTab = document.getElementById('muTab');
  const muBackdrop = document.getElementById('muBackdrop');
  const muPanel = document.getElementById('muPanel');
  const muNavBar = document.getElementById('muNavBar');
  const muHdrMixBtn = document.getElementById('muHdrMixBtn');
  const muStatus = document.getElementById('muStatus');
  const muLaunchBtn = document.getElementById('muLaunchBtn');
  const muTimerEl = document.getElementById('muTimer');
  const muPinBtn = document.getElementById('muPinBtn');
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
  const muDenonDuck = document.getElementById('muDenonDuck');
  const muDenonMute = document.getElementById('muDenonMute');
  const muLoadMoreQ = document.getElementById('muLoadMoreQ');
  const muVolWrap = document.getElementById('muVolWrap');
  const muVol = document.getElementById('muVol');
  const muVolVal = document.getElementById('muVolVal');
  const muPicker = document.getElementById('muPicker');
  const muKbHint = document.getElementById('muKbHint');
  const muSearchIn = document.getElementById('muSearchIn');
  const muSearchBtn = document.getElementById('muSearchBtn');
  const muSearchClear = document.getElementById('muSearchClear');
  const muSearchBackBtn = document.getElementById('muSearchBackBtn');
  const muSearchPane = document.getElementById('muSearchPane');
  const muDiscoverPane = document.getElementById('muDiscoverPane');
  const muColLeft = document.getElementById('muColLeft');
  const muSuggestBox = document.getElementById('muSuggestBox');
  const muFilterRow = document.getElementById('muFilterRow');
  const muSearchMsg = document.getElementById('muSearchMsg');
  const muSearchRes = document.getElementById('muSearchRes');
  const muBrowseView = document.getElementById('muBrowseView');
  const muQueueHdrLbl = document.getElementById('muQueueHdrLbl');
  const muQuickMsg = document.getElementById('muQuickMsg');
  const muRecentList = document.getElementById('muRecentList');
  const muTabQueueBtn = document.getElementById('muTabQueueBtn');
  const muAllMoodsBtn = document.getElementById('muAllMoodsBtn');
  const muAllChartsBtn = document.getElementById('muAllChartsBtn');
  const muDiscMoodChips = document.getElementById('muDiscMoodChips');
  const muDiscWorkoutGrid = document.getElementById('muDiscWorkoutGrid');
  const muDiscChartsGrid = document.getElementById('muDiscChartsGrid');
  const muDiscForYouChips = document.getElementById('muDiscForYouChips');
  const muAllMoodChips = document.getElementById('muAllMoodChips');
  const muAllGenreChips = document.getElementById('muAllGenreChips');
  const muCatTitleLbl = document.getElementById('muCatTitleLbl');
  const muCatCountLbl = document.getElementById('muCatCountLbl');
  const muCatGrid = document.getElementById('muCatGrid');
  const muChartsVideoGrid = document.getElementById('muChartsVideoGrid');
  const muChartsGenreGrid = document.getElementById('muChartsGenreGrid');
  const muChartsAlbumBox = document.getElementById('muChartsAlbumBox');
  const muChartsAlbumGrid = document.getElementById('muChartsAlbumGrid');
  const muForYouArtistChips = document.getElementById('muForYouArtistChips');
  const muLikedHdrLbl = document.getElementById('muLikedHdrLbl');
  const muLikedList = document.getElementById('muLikedList');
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
  const muSetTargetRow = document.getElementById('muSetTargetRow');
  const muSetTarget = document.getElementById('muSetTarget');
  const muSetOpenGym = document.getElementById('muSetOpenGym');
  const muSetAutoHide = document.getElementById('muSetAutoHide');
  const muSetShowNp = document.getElementById('muSetShowNp');
  const muSetMsg = document.getElementById('muSetMsg');
  const muTasteSummary = document.getElementById('muTasteSummary');
  const muBannedList = document.getElementById('muBannedList');
  const muQuickEditList = document.getElementById('muQuickEditList');
  const muSaveMixesBtn = document.getElementById('muSaveMixesBtn');
  const muResetMixesBtn = document.getElementById('muResetMixesBtn');
  const wbNpPill = document.getElementById('wbNpPill');
  const wbNpTxt = document.getElementById('wbNpTxt');
  const wbNpVol = document.getElementById('wbNpVol');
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
  let muScrollingUntil = 0;
  let muScrollClsTimer = null;
  let muLastArtSrc = null;
  let muLastQuickSig = null;
  let muLastRecentSig = null;
  let muLastPlSig = null;
  let muLastQueueSig = null;
  let muLastQueueStructSig = null;
  let muQueueMinDropIdx = 0;
  let muQueueFullLen = 0;
  let muQueueDragOverRow = null;
  let muLastSetSig = null;
  let muLastStatusKey = '';
  let muLastLaunchKey = '';
  let muLastTitleTxt = '';
  let muLastArtistKey = '';
  let muLastElapsedTxt = '';
  let muLastDurTxt = '';
  let muLastSeekScale = '';
  let muLastPlayTxt = '';
  let muLastSkipAdHidden = null;
  let muLastLikedFlag = null;
  let muLastSimHidden = null;
  let muLastShufKey = '';
  let muLastVolMode = null;
  let muLastPcVol = null;
  let muLastDenonKey = '';
  let muKbIdx = 0;
  let muLastSearchQ = '';
  let muQueuedCount = 0;
  let muLastCurVid = '';
  let muDenonVolNum = null;
  let muDenonMuted = false;
  let muDenonSoftDucked = false;
  let muDenonBusyUntil = 0;
  let muShowNpSetting = true;
  let muLastNpTxt = '';
  let muSearchFilter = 'all';
  let muSuggestItems = [];
  let muSugIdx = -1;
  let muSugTimer = null;
  let muSugAbort = null;
  let muSugSeq = 0;
  let muBrowseStack = [];
  let muDragFromIdx = null;
  let muNav = 'discover';
  let muSearchActive = false;
  let muBrowseHomeData = null;
  let muBrowseHomeLoadedAt = 0;
  let muBrowseHomeLoading = false;
  let muActiveCatParams = '';
  let muActiveCatTitle = '';
  let muCatCache = {};
  let muCatSeq = 0;
  let muChartsRendered = false;
  let muMoodsRendered = false;
  let muForYouRendered = false;
  let muLikedItems = [];

  const CHIP_COLORS = ['#fb923c','#facc15','#38bdf8','#f43f5e','#a855f7','#22d3ee','#4ade80','#f97316','#e879f9','#60a5fa','#34d399','#94a3b8'];

  const setNavView = (nav, opts) => {
    const o = opts || {};
    muNav = nav || 'discover';
    if (!o.keepSearch) {
      muSearchActive = false;
      if (muSearchPane) muSearchPane.hidden = true;
      if (muDiscoverPane) muDiscoverPane.hidden = false;
    }
    if (muActiveTab === 'settings' || (!isDesktopSplit() && muActiveTab === 'queue')) {
      switchTab('search');
    } else if (muBrowseStack.length) {
      exitBrowse();
    }
    if (muNavBar) {
      muNavBar.querySelectorAll('[data-mu-nav]').forEach((b) => {
        b.classList.toggle('act', !muSearchActive && muActiveTab !== 'settings' && b.getAttribute('data-mu-nav') === muNav);
      });
    }
    const panes = {
      discover: document.getElementById('muNavDiscover'),
      moods: document.getElementById('muNavMoods'),
      charts: document.getElementById('muNavCharts'),
      foryou: document.getElementById('muNavForYou'),
      recent: document.getElementById('muNavRecent'),
    };
    Object.keys(panes).forEach((k) => { if (panes[k]) panes[k].hidden = (k !== muNav); });
    if (muColLeft && !o.keepScroll) muColLeft.scrollTop = 0;
    if ((muNav === 'discover' || muNav === 'moods' || muNav === 'charts' || muNav === 'foryou') && (!muBrowseHomeData || (Date.now() - muBrowseHomeLoadedAt) > 600000)) {
      void fetchBrowseHome();
    }
    if (muNav === 'moods' && muBrowseHomeData) {
      if (!muMoodsRendered) renderMoodsTabChips(muBrowseHomeData);
      if (!muActiveCatParams && muBrowseHomeData.workoutParams) {
        void loadCategoryPlaylists(muBrowseHomeData.workoutParams, 'Workout');
      }
    }
    if (muNav === 'charts' && muBrowseHomeData && !muChartsRendered) {
      renderChartsShelves(muBrowseHomeData);
    }
    if (muNav === 'foryou' && muBrowseHomeData && !muForYouRendered) {
      renderForYouTab(muBrowseHomeData.forYou || {});
    }
    resetAutoHide();
  };

  const ensureShelfDelegation = (el) => {
    if (!el || el.__muShelfBound) return;
    el.__muShelfBound = true;
    const openFromCard = (card) => {
      const list = el.__muShelfItems || [];
      const kind = el.__muShelfKind || '';
      const it = list[Number(card.getAttribute('data-card-i'))];
      if (!it) return;
      if (kind === 'album') openBrowse('album', it.browseId, it.title);
      else if (kind === 'artist') openBrowse('artist', it.browseId || it.name, it.name);
      else if (it.playlistId) openBrowse('playlist', it.playlistId, it.title);
    };
    el.addEventListener('click', async (ev) => {
      const shufBtn = ev.target && ev.target.closest ? ev.target.closest('[data-card-shuf]') : null;
      if (shufBtn && el.contains(shufBtn)) {
        ev.stopPropagation();
        const pid = shufBtn.getAttribute('data-card-shuf') || '';
        const lbl = shufBtn.getAttribute('data-card-lbl') || 'Playlist';
        if (!pid) return;
        resetAutoHide();
        shufBtn.textContent = '…';
        setMsg(muQuickMsg, 'Shuffling "' + lbl + '" on Fire TV Cube...');
        try {
          const r = await apiReq('POST', '/browse-playlist/' + encodeURIComponent(pid) + '/play', { shuffle: true });
          if (r.ok) {
            setErr('');
            setMsg(muQuickMsg, 'Playing "' + (r.data.title || lbl) + '" (' + (r.data.count || 0) + ' tracks)');
            setTimeout(() => fetchState(false), 700);
            setTimeout(() => fetchState(false), 2200);
          } else {
            setMsg(muQuickMsg, '');
            setErr(r.data.error || 'Could not start playlist');
          }
        } catch (e) {
          setMsg(muQuickMsg, '');
          setErr(String(e && e.message || e));
        } finally {
          shufBtn.textContent = '▶';
        }
        return;
      }
      const card = ev.target && ev.target.closest ? ev.target.closest('[data-card-i]') : null;
      if (card && el.contains(card)) openFromCard(card);
    });
    el.addEventListener('keydown', (ev) => {
      if (ev.key !== 'Enter' && ev.key !== ' ') return;
      const card = ev.target && ev.target.closest ? ev.target.closest('[data-card-i]') : null;
      if (card && el.contains(card)) { ev.preventDefault(); openFromCard(card); }
    });
  };

  const renderCardShelf = (el, items, opts) => {
    if (!el) return;
    ensureShelfDelegation(el);
    const o = opts || {};
    const list = Array.isArray(items) ? items : [];
    el.__muShelfItems = list;
    el.__muShelfKind = o.kind || '';
    if (!list.length) {
      el.innerHTML = '<div class="mu-empty" style="grid-column:1/-1">' + esc(o.empty || 'Nothing to show yet') + '</div>';
      return;
    }
    const eagerCount = o.lazyAll ? 0 : 4;
    el.innerHTML = list.map((it, idx) => {
      const isAlbum = o.kind === 'album';
      const isArtist = o.kind === 'artist';
      const icon = isAlbum ? '💿' : isArtist ? '🎤' : '♫';
      const thumbHtml = it.thumb ? ('<img src="' + esc(it.thumb) + '" alt="" width="144" height="144" referrerpolicy="no-referrer"' + (idx < eagerCount ? '' : ' loading="lazy"') + ' decoding="async" onerror="this.remove()">') : icon;
      const pid = it.playlistId || '';
      const playOverlay = (!isAlbum && !isArtist && pid)
        ? '<button class="mu-ccard-play" type="button" data-card-shuf="' + esc(pid) + '" data-card-lbl="' + esc(it.title || '') + '" title="Shuffle play immediately">▶</button>'
        : '';
      const sub = it.subtitle || it.subscribers || '';
      return '<div class="mu-ccard" role="button" tabindex="0" data-card-i="' + idx + '">'
        + '<div class="mu-ccard-img">' + thumbHtml + playOverlay + '</div>'
        + '<b>' + esc(it.title || it.name || '') + '</b>'
        + (sub ? '<span>' + esc(sub) + '</span>' : '')
        + '</div>';
    }).join('');
  };

  const ensureMoodChipDelegation = (el) => {
    if (!el || el.__muChipBound) return;
    el.__muChipBound = true;
    el.addEventListener('click', (ev) => {
      const btn = ev.target && ev.target.closest ? ev.target.closest('[data-cat-p]') : null;
      if (!btn || !el.contains(btn)) return;
      const params = btn.getAttribute('data-cat-p') || '';
      const title = btn.getAttribute('data-cat-t') || '';
      if (!params) return;
      if (muNav !== 'moods') setNavView('moods');
      void loadCategoryPlaylists(params, title);
    });
  };

  const renderMoodChips = (el, items, opts) => {
    if (!el) return;
    ensureMoodChipDelegation(el);
    const o = opts || {};
    const list = Array.isArray(items) ? items : [];
    if (!list.length) {
      el.innerHTML = '<span style="font-size:12px;color:var(--mut)">No categories loaded</span>';
      return;
    }
    el.innerHTML = list.map((m, i) => {
      const c = CHIP_COLORS[i % CHIP_COLORS.length];
      const act = o.highlightActive && muActiveCatParams && m.params === muActiveCatParams;
      const ico = (m.title || '').toLowerCase() === 'workout' ? '🔥 ' : '';
      return '<button class="mu-chip' + (act ? ' act' : '') + '" type="button" style="--chip-c:' + c + '" data-cat-p="' + esc(m.params) + '" data-cat-t="' + esc(m.title) + '">' + ico + esc(m.title) + '</button>';
    }).join('');
  };

  const renderMoodsTabChips = (d) => {
    if (!d) return;
    muMoodsRendered = true;
    renderMoodChips(muAllMoodChips, d.moods || [], { highlightActive: true });
    renderMoodChips(muAllGenreChips, d.genres || [], { highlightActive: true });
  };

  const syncMoodChipActive = () => {
    [muAllMoodChips, muAllGenreChips].forEach((root) => {
      if (!root) return;
      root.querySelectorAll('[data-cat-p]').forEach((btn) => {
        const shouldAct = !!(muActiveCatParams && btn.getAttribute('data-cat-p') === muActiveCatParams);
        if (btn.classList.contains('act') !== shouldAct) btn.classList.toggle('act', shouldAct);
      });
    });
  };

  const ensureForYouDelegation = () => {
    [muDiscForYouChips, muForYouArtistChips].forEach((root) => {
      if (!root || root.__muFyBound) return;
      root.__muFyBound = true;
      root.addEventListener('click', (ev) => {
        const b = ev.target && ev.target.closest ? ev.target.closest('[data-fy-art]') : null;
        if (!b || !root.contains(b)) return;
        const a = b.getAttribute('data-fy-art') || '';
        if (a) openBrowse('artist', a, a);
      });
    });
    if (muLikedList && !muLikedList.__muLkBound) {
      muLikedList.__muLkBound = true;
      muLikedList.addEventListener('click', async (ev) => {
        const artEl = ev.target && ev.target.closest ? ev.target.closest('[data-lk-art]') : null;
        if (artEl && muLikedList.contains(artEl)) {
          ev.stopPropagation();
          const a = artEl.getAttribute('data-lk-art') || '';
          if (a) openBrowse('artist', a, a);
          return;
        }
        const nextBtn = ev.target && ev.target.closest ? ev.target.closest('[data-lk-next]') : null;
        if (nextBtn && muLikedList.contains(nextBtn)) {
          const it = muLikedItems[Number(nextBtn.getAttribute('data-lk-next'))];
          if (!it) return;
          resetAutoHide();
          const r = await apiReq('POST', '/play', { videoId: it.videoId, mode: 'next' }).catch((e) => ({ ok: false, data: { error: String(e) } }));
          if (!r.ok) setErr(r.data.error || 'Queue failed');
          else {
            muQueuedCount++;
            setErr('');
            nextBtn.textContent = '✓ Queued #' + muQueuedCount;
            nextBtn.classList.add('grn');
            setTimeout(() => fetchState(false), 500);
          }
          return;
        }
        const playEl = ev.target && ev.target.closest ? ev.target.closest('[data-lk-play]') : null;
        if (playEl && muLikedList.contains(playEl)) {
          const it = muLikedItems[Number(playEl.getAttribute('data-lk-play'))];
          if (!it) return;
          resetAutoHide();
          const r = await apiReq('POST', '/play', { videoId: it.videoId, mode: 'now' }).catch((e) => ({ ok: false, data: { error: String(e) } }));
          if (!r.ok) setErr(r.data.error || 'Play failed');
          else { setErr(''); setTimeout(() => fetchState(false), 600); }
        }
      });
    }
  };

  const buildForYouArtistHtml = (list) => {
    if (!list.length) return '<span style="font-size:12px;color:var(--mut)">Thumbs-up songs or play tracks to personalize your artist seeds.</span>';
    return list.map((a, i) =>
      '<button class="mu-chip" type="button" style="--chip-c:' + CHIP_COLORS[(i + 2) % CHIP_COLORS.length] + '" data-fy-art="' + esc(a) + '">' + esc(a) + '</button>'
    ).join('');
  };

  const flashPressed = (el) => {
    if (!el || !el.classList) return;
    el.classList.add('mu-clicked');
    setTimeout(() => { try { el.classList.remove('mu-clicked'); } catch {} }, 180);
  };
  muPanel.addEventListener('click', (ev) => {
    const art = ev.target && ev.target.closest ? ev.target.closest('.mu-artist-lnk') : null;
    if (art && muPanel.contains(art)) {
      flashPressed(art);
      return;
    }
    const t = ev.target && ev.target.closest ? ev.target.closest('.mu-btn, .mu-play-hit, .mu-nav-btn, .mu-chip, .mu-fpill, .mu-rchip, .mu-sec-lnk, .mu-ccard-play, .mu-ccard, .mu-bcard') : null;
    if (t && muPanel.contains(t)) {
      flashPressed(t);
    }
  }, true);

  const renderForYouTab = (fy) => {
    ensureForYouDelegation();
    muForYouRendered = true;
    const data = fy || {};
    const artists = Array.isArray(data.artists) ? data.artists : [];
    const liked = Array.isArray(data.likedTracks) ? data.likedTracks : [];
    muLikedItems = liked;
    if (muForYouArtistChips) muForYouArtistChips.innerHTML = buildForYouArtistHtml(artists);
    if (muLikedHdrLbl) {
      muLikedHdrLbl.textContent = liked.length ? ('👍 Your Liked Tracks (' + liked.length + ')') : '👍 Your Liked Tracks (Gym Bangers)';
    }
    if (muLikedList) {
      if (!liked.length) {
        muLikedList.innerHTML = '<div class="mu-empty">Thumbs-up any playing track to build your Gym Bangers</div>';
      } else {
        muLikedList.innerHTML = liked.map((it, idx) => {
          const thumbHtml = it.thumb ? ('<img src="' + esc(it.thumb) + '" alt="" loading="lazy" decoding="async" width="40" height="40">') : '♪';
          const artHtml = it.artist ? '<a class="mu-artist-lnk" data-lk-art="' + esc(it.artist) + '">' + esc(it.artist) + '</a>' : '';
          return '<div class="mu-item">'
            + '<div class="mu-play-hit is-track" data-lk-play="' + idx + '" title="Play now">'
            + '<div class="mu-ithumb">' + thumbHtml + '</div>'
            + '<div class="mu-itxt"><b>' + esc(it.title || it.videoId) + '</b><span>' + artHtml + '</span></div>'
            + '</div>'
            + '<div class="mu-iact">'
            + '<button class="mu-btn sm" type="button" data-lk-next="' + idx + '">+ Next</button>'
            + '</div></div>';
        }).join('');
      }
    }
  };

  const renderForYou = (fy) => {
    ensureForYouDelegation();
    const data = fy || {};
    const artists = Array.isArray(data.artists) ? data.artists : [];
    if (muDiscForYouChips) muDiscForYouChips.innerHTML = buildForYouArtistHtml(artists.slice(0, 10));
    if (muNav === 'foryou') renderForYouTab(data);
    else muForYouRendered = false;
  };

  const renderChartsShelves = (d) => {
    if (!d) return;
    muChartsRendered = true;
    renderCardShelf(muChartsVideoGrid, d.trendingVideos || [], { empty: 'US video charts unavailable' });
    renderCardShelf(muChartsGenreGrid, d.genreCharts || [], { empty: 'Genre video charts unavailable', lazyAll: true });
    const albums = Array.isArray(d.topAlbums) ? d.topAlbums : [];
    if (muChartsAlbumBox) muChartsAlbumBox.hidden = !albums.length;
    if (albums.length) renderCardShelf(muChartsAlbumGrid, albums, { kind: 'album', empty: 'No albums', lazyAll: true });
  };

  const renderBrowseHome = (d) => {
    if (!d) return;
    muChartsRendered = false;
    muMoodsRendered = false;
    renderMoodChips(muDiscMoodChips, (d.featuredMoods || []).slice(0, 12), { highlightActive: false });
    renderCardShelf(muDiscWorkoutGrid, (d.workoutPlaylists || []).slice(0, 8), { empty: 'No workout playlists available' });
    renderCardShelf(muDiscChartsGrid, (d.trendingVideos || []).slice(0, 4), { empty: 'US charts unavailable', lazyAll: true });
    if (muNav === 'moods') renderMoodsTabChips(d);
    if (muNav === 'charts') renderChartsShelves(d);
    renderForYou(d.forYou || {});
    if (muNav === 'moods' && !muActiveCatParams && d.workoutParams) {
      void loadCategoryPlaylists(d.workoutParams, 'Workout');
    }
  };

  async function loadCategoryPlaylists(params, title) {
    if (!params || isLocalPreview) return;
    muActiveCatParams = params;
    muActiveCatTitle = title || 'Category';
    if (muBrowseHomeData && !muMoodsRendered) {
      renderMoodsTabChips(muBrowseHomeData);
    } else {
      syncMoodChipActive();
    }
    if (muCatTitleLbl) muCatTitleLbl.textContent = muActiveCatTitle + ' Playlists';
    if (muCatCache[params]) {
      const cached = muCatCache[params];
      if (muCatCountLbl) muCatCountLbl.textContent = cached.length + ' curated playlists · Click to browse · ▶ shuffle';
      renderCardShelf(muCatGrid, cached, { empty: 'No playlists in this category' });
      return;
    }
    const seq = ++muCatSeq;
    if (muCatCountLbl) muCatCountLbl.textContent = 'Loading...';
    if (muCatGrid) muCatGrid.innerHTML = '<div class="mu-empty" style="grid-column:1/-1">Loading ' + esc(muActiveCatTitle) + ' playlists...</div>';
    try {
      const r = await apiReq('GET', '/browse/category?params=' + encodeURIComponent(params) + '&title=' + encodeURIComponent(muActiveCatTitle));
      if (seq !== muCatSeq) return;
      if (r.ok) {
        const pls = Array.isArray(r.data.playlists) ? r.data.playlists : [];
        muCatCache[params] = pls;
        if (muCatCountLbl) muCatCountLbl.textContent = pls.length + ' curated playlists · Click to browse · ▶ shuffle';
        renderCardShelf(muCatGrid, pls, { empty: 'No playlists in this category' });
      } else {
        if (muCatCountLbl) muCatCountLbl.textContent = 'Could not load';
        if (muCatGrid) muCatGrid.innerHTML = '<div class="mu-empty" style="grid-column:1/-1">' + esc(r.data.error || 'Failed to load category') + '</div>';
      }
    } catch (e) {
      if (seq !== muCatSeq) return;
      if (muCatGrid) muCatGrid.innerHTML = '<div class="mu-empty" style="grid-column:1/-1">' + esc(String(e && e.message || e)) + '</div>';
    }
  }

  async function fetchBrowseHome(force) {
    if (isLocalPreview || muBrowseHomeLoading) return;
    if (!force && muBrowseHomeData && (Date.now() - muBrowseHomeLoadedAt) < 600000) return;
    muBrowseHomeLoading = true;
    try {
      const r = await apiReq('GET', '/browse/home?country=US');
      if (r.ok) {
        muBrowseHomeData = r.data;
        muBrowseHomeLoadedAt = Date.now();
        renderBrowseHome(muBrowseHomeData);
      } else if (r.data && r.data.forYou) {
        renderForYou(r.data.forYou);
        if (muDiscWorkoutGrid && !muBrowseHomeData) {
          muDiscWorkoutGrid.innerHTML = '<div class="mu-empty" style="grid-column:1/-1">' + esc(r.data.error || 'Browse temporarily unavailable') + '</div>';
        }
      }
    } catch {}
    finally {
      muBrowseHomeLoading = false;
    }
  }

  const setErr = (msg) => {
    if (!muErr) return;
    if (msg) {
      if (muErr.textContent !== msg) muErr.textContent = msg;
      if (muErr.hidden) muErr.hidden = false;
    } else {
      if (muErr.textContent) muErr.textContent = '';
      if (!muErr.hidden) muErr.hidden = true;
    }
  };

  const clearMsg = (el) => {
    if (!el) return;
    if (el.__muMsgTimer) { clearTimeout(el.__muMsgTimer); el.__muMsgTimer = null; }
    el.__muMsgAt = 0;
    if (el.textContent) el.textContent = '';
    if (!el.hidden) el.hidden = true;
  };

  const setMsg = (el, msg, ttlMs) => {
    if (!el) return;
    if (el.__muMsgTimer) { clearTimeout(el.__muMsgTimer); el.__muMsgTimer = null; }
    if (msg) {
      // Never show two competing playback status banners at the same time
      if (el === muQuickMsg) clearMsg(muSearchMsg);
      else if (el === muSearchMsg) clearMsg(muQuickMsg);
      el.textContent = msg;
      el.hidden = false;
      el.__muMsgAt = Date.now();
      const s = String(msg).trim();
      const inProgress = s.endsWith('...') || s.endsWith('…');
      const autoMs = typeof ttlMs === 'number' ? ttlMs : (inProgress ? 15000 : 4500);
      if (autoMs > 0) {
        el.__muMsgTimer = setTimeout(() => { clearMsg(el); }, autoMs);
      }
    } else {
      clearMsg(el);
    }
  };

  const fmtTimer = () => {
    if (muPinned) return '📌 Pinned';
    return mmss(muRemain);
  };

  let muLastTimerTxt = '';
  let muLastTimerPin = null;
  let muLastPinBtnState = null;

  const updateTimerUi = () => {
    if (muPinBtn && muPinned !== muLastPinBtnState) {
      muLastPinBtnState = muPinned;
      muPinBtn.classList.toggle('pin', muPinned);
      muPinBtn.setAttribute('aria-pressed', muPinned ? 'true' : 'false');
      muPinBtn.title = muPinned ? 'Unpin sidebar (re-enable 10s auto-hide)' : 'Pin sidebar open (keep open past 10s)';
    }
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
    if (muAutoHideSec <= 0) {
      if (!muPinned) { muPinned = true; updateTimerUi(); }
      return;
    }
    if (muRemain !== muAutoHideSec) {
      muRemain = muAutoHideSec;
      if (muTimerEl) updateTimerUi();
    }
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

  async function apiReq(method, path, body, extraOpts) {
    if (isLocalPreview) throw new Error('Offline preview');
    const opts = { method: method, cache: 'no-store', headers: {} };
    if (extraOpts && extraOpts.signal) opts.signal = extraOpts.signal;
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

  const isDesktopSplit = () => window.innerWidth >= 960;

  const hideSuggest = () => {
    if (muSugAbort) { try { muSugAbort.abort(); } catch {} muSugAbort = null; }
    const alreadyClear = !muSuggestItems.length && muSugIdx === -1 && (!muSuggestBox || (muSuggestBox.hidden && !muSuggestBox.firstChild));
    muSuggestItems = [];
    muSugIdx = -1;
    if (alreadyClear) return;
    if (muSuggestBox) { muSuggestBox.hidden = true; muSuggestBox.innerHTML = ''; }
  };

  if (muSuggestBox) {
    muSuggestBox.addEventListener('mousedown', (ev) => {
      const b = ev.target && ev.target.closest ? ev.target.closest('[data-sug-i]') : null;
      if (!b || !muSuggestBox.contains(b)) return;
      ev.preventDefault();
      const txt = muSuggestItems[Number(b.getAttribute('data-sug-i'))] || '';
      if (muSearchIn) muSearchIn.value = txt;
      hideSuggest();
      doSearch();
    });
  }

  const updateSuggestActive = () => {
    if (!muSuggestBox) return;
    const btns = muSuggestBox.querySelectorAll('[data-sug-i]');
    btns.forEach((b, idx) => {
      const on = idx === muSugIdx;
      if (b.classList.contains('act') !== on) b.classList.toggle('act', on);
    });
  };

  const renderSuggest = () => {
    if (!muSuggestBox) return;
    if (!muSuggestItems.length) {
      if (!muSuggestBox.hidden) muSuggestBox.hidden = true;
      if (muSuggestBox.firstChild) muSuggestBox.innerHTML = '';
      return;
    }
    muSuggestBox.innerHTML = muSuggestItems.map((s, idx) =>
      '<button class="mu-sug-item' + (idx === muSugIdx ? ' act' : '') + '" type="button" data-sug-i="' + idx + '"><span>🔍</span><span>' + esc(s) + '</span></button>'
    ).join('');
    muSuggestBox.hidden = false;
  };

  const scheduleSuggest = () => {
    if (muSugTimer) { clearTimeout(muSugTimer); muSugTimer = null; }
    if (muSugAbort) { try { muSugAbort.abort(); } catch {} muSugAbort = null; }
    const q = (muSearchIn && muSearchIn.value || '').trim();
    if (q.length < 2 || isLocalPreview) { hideSuggest(); return; }
    const seq = ++muSugSeq;
    muSugTimer = setTimeout(async () => {
      muSugTimer = null;
      const ac = (typeof AbortController !== 'undefined') ? new AbortController() : null;
      muSugAbort = ac;
      try {
        const r = await apiReq('GET', '/suggest?q=' + encodeURIComponent(q) + '&limit=7', undefined, ac ? { signal: ac.signal } : null);
        if (muSugAbort === ac) muSugAbort = null;
        if (seq !== muSugSeq) return;
        const curVal = (muSearchIn && muSearchIn.value || '').trim();
        if (!curVal || curVal.length < 2) { hideSuggest(); return; }
        muSuggestItems = (r.ok && Array.isArray(r.data.suggestions)) ? r.data.suggestions : [];
        muSugIdx = -1;
        renderSuggest();
      } catch (err) {
        if (muSugAbort === ac) muSugAbort = null;
        if (err && err.name === 'AbortError') return;
        if (seq === muSugSeq) hideSuggest();
      }
    }, 220);
  };

  const exitBrowse = () => {
    muBrowseStack = [];
    if (muBrowseView) { muBrowseView.hidden = true; muBrowseView.innerHTML = ''; }
    const ts = document.getElementById('muTabSearch');
    const tp = document.getElementById('muTabPlaylists');
    const tset = document.getElementById('muTabSettings');
    if (ts) ts.hidden = muActiveTab !== 'search';
    if (tp) tp.hidden = muActiveTab !== 'playlists';
    if (tset) tset.hidden = muActiveTab !== 'settings';
  };

  const switchTab = (tab) => {
    if (isDesktopSplit() && tab === 'queue') tab = 'search';
    if (tab !== 'settings') muPrevTab = tab;
    muActiveTab = tab;
    muBrowseStack = [];
    if (muBrowseView) { muBrowseView.hidden = true; muBrowseView.innerHTML = ''; }
    document.querySelectorAll('.mu-tab-btn').forEach((b) => {
      b.classList.toggle('active', b.getAttribute('data-mu-tab') === tab);
    });
    if (muGearBtn) muGearBtn.classList.toggle('pri', tab === 'settings');
    if (muNavBar) {
      muNavBar.querySelectorAll('[data-mu-nav]').forEach((b) => {
        b.classList.toggle('act', tab !== 'settings' && !muSearchActive && b.getAttribute('data-mu-nav') === muNav);
      });
    }
    const ts = document.getElementById('muTabSearch');
    const tp = document.getElementById('muTabPlaylists');
    const tq = document.getElementById('muTabQueue');
    const tset = document.getElementById('muTabSettings');
    if (ts) ts.hidden = tab !== 'search';
    if (tp) tp.hidden = tab !== 'playlists';
    if (tq) tq.hidden = isDesktopSplit() ? false : (tab !== 'queue');
    if (tset) tset.hidden = tab !== 'settings';
    if (tab === 'settings' && muState) {
      renderSettings(muState, true);
    }
    resetAutoHide();
  };

  const playVideoList = async (videoIds, tracks, shuffle, label) => {
    if (!Array.isArray(videoIds) || !videoIds.length) return;
    resetAutoHide();
    setMsg(muSearchMsg, (shuffle ? 'Shuffling ' : 'Starting ') + (label || 'tracks') + '...');
    const r = await apiReq('POST', '/play-list', { videoIds: videoIds, tracks: tracks || [], shuffle: !!shuffle }).catch((e) => ({ ok: false, data: { error: String(e) } }));
    if (!r.ok) { setErr(r.data.error || 'Could not start playback'); }
    else { setErr(''); setTimeout(() => fetchState(false), 700); setTimeout(() => fetchState(false), 2200); }
  };

  const renderBrowseTracks = (tracks, prefix) => {
    if (!Array.isArray(tracks) || !tracks.length) return '<div class="mu-empty">No tracks found</div>';
    return '<div class="mu-list">' + tracks.map((t, idx) => {
      const thumbHtml = t.thumb ? ('<img src="' + esc(t.thumb) + '" alt="" loading="lazy" decoding="async" width="40" height="40">') : '♪';
      const artLnk = (t.artist && t.artist !== 'Fire TV YouTube')
        ? '<a class="mu-artist-lnk" data-open-artist="' + esc(t.artistId || t.artist) + '" data-open-title="' + esc(t.artist) + '">' + esc(t.artist) + '</a>'
        : esc(t.artist || '');
      const metaHtml = [artLnk, esc(t.duration || ''), esc(t.plays || ''), esc(t.year || '')].filter(Boolean).join(' · ');
      return '<div class="mu-item">'
        + '<div class="mu-play-hit is-track" data-br-play="' + prefix + ':' + idx + '" title="Play now">'
        + '<div class="mu-ithumb">' + thumbHtml + '</div>'
        + '<div class="mu-itxt"><b>' + esc(t.title || t.videoId) + '</b><span>' + metaHtml + '</span></div>'
        + '</div>'
        + '<div class="mu-iact">'
        + '<button class="mu-btn sm" type="button" data-br-next="' + prefix + ':' + idx + '">+ Next</button>'
        + '<button class="mu-btn sm" type="button" data-br-save="' + prefix + ':' + idx + '">+ Save</button>'
        + '</div></div>';
    }).join('') + '</div>';
  };

  const renderBrowseView = () => {
    if (!muBrowseView) return;
    if (!muBrowseStack.length) { exitBrowse(); return; }
    const ts = document.getElementById('muTabSearch');
    const tp = document.getElementById('muTabPlaylists');
    const tset = document.getElementById('muTabSettings');
    if (ts) ts.hidden = true;
    if (tp) tp.hidden = true;
    if (tset) tset.hidden = true;
    muBrowseView.hidden = false;

    const top = muBrowseStack[muBrowseStack.length - 1];
    const backLbl = muBrowseStack.length > 1 ? ('← ' + (muBrowseStack[muBrowseStack.length - 2].title || 'Back')) : (muSearchActive ? '← Search' : '← Back');
    const hdr = '<div class="mu-browse-hdr">'
      + '<div style="display:flex;align-items:center;gap:8px;min-width:0">'
      + '<button class="mu-btn sm" type="button" id="muBrBack">' + esc(backLbl) + '</button>'
      + '<span class="mu-box-lbl" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' + esc(top.kind.toUpperCase()) + '</span>'
      + '</div>'
      + '<button class="mu-btn sm" type="button" id="muBrClose">✕</button>'
      + '</div>';

    if (top.loading) {
      muBrowseView.innerHTML = '<div class="mu-box">' + hdr + '<div class="mu-empty">Loading ' + esc(top.title || top.kind) + '...</div></div>';
    } else if (top.error) {
      muBrowseView.innerHTML = '<div class="mu-box">' + hdr + '<div class="mu-empty">' + esc(top.error) + '</div></div>';
    } else if (top.kind === 'artist') {
      const d = top.data || {};
      const img = d.thumb ? ('<img src="' + esc(d.thumb) + '" alt="">') : '🎤';
      const sub = [d.subscribers ? d.subscribers + ' subscribers' : '', d.monthlyListeners ? d.monthlyListeners + ' monthly listeners' : ''].filter(Boolean).join(' · ');
      const topTracks = (muState && muState.target === 'cube' && (d.videos || []).length) ? d.videos : ((d.songs || []).length ? d.songs : (d.videos || []));
      const secondaryTracks = (topTracks === d.videos) ? (d.songs || []) : (d.videos || []);
      const secLbl1 = (topTracks === d.videos) ? 'Top Videos' : 'Top Songs';
      const secLbl2 = (topTracks === d.videos) ? 'Top Songs' : 'Music Videos';
      const releases = [].concat(d.albums || [], d.singles || []);
      let html = '<div class="mu-box">' + hdr
        + '<div class="mu-bhero">'
        + '<div class="mu-bhero-img round">' + img + '</div>'
        + '<div class="mu-bhero-meta"><b>' + esc(d.name || top.title) + '</b>' + (sub ? '<span>' + esc(sub) + '</span>' : '')
        + '<div class="mu-bhero-act">'
        + ((d.shuffleVideoIds || []).length ? '<button class="mu-btn sm pri" type="button" id="muBrPlayAll">▶ Play Top</button><button class="mu-btn sm" type="button" id="muBrShuffle">🔀 Shuffle Artist</button>' : '')
        + '</div></div></div></div>';
      if (topTracks.length) {
        html += '<div class="mu-box" style="margin-top:10px"><div class="mu-box-lbl">' + secLbl1 + '</div>' + renderBrowseTracks(topTracks, 't1') + '</div>';
      }
      if (secondaryTracks.length) {
        html += '<div class="mu-box" style="margin-top:10px"><div class="mu-box-lbl">' + secLbl2 + '</div>' + renderBrowseTracks(secondaryTracks.slice(0, 8), 't2') + '</div>';
      }
      if (releases.length) {
        html += '<div class="mu-box" style="margin-top:10px"><div class="mu-box-lbl">Albums &amp; Singles</div><div class="mu-bgrid">'
          + releases.map((al) =>
            '<button class="mu-bcard" type="button" data-open-album="' + esc(al.browseId) + '" data-open-title="' + esc(al.title) + '">'
            + '<div class="mu-bcard-img">' + (al.thumb ? '<img src="' + esc(al.thumb) + '" alt="" loading="lazy" decoding="async">' : '💿') + '</div>'
            + '<b>' + esc(al.title) + '</b><span>' + esc([al.year, al.albumType].filter(Boolean).join(' · ')) + '</span>'
            + '</button>'
          ).join('') + '</div></div>';
      }
      if ((d.related || []).length) {
        html += '<div class="mu-box" style="margin-top:10px"><div class="mu-box-lbl">Related Artists</div><div class="mu-rchips">'
          + d.related.map((ra) => '<button class="mu-rchip" type="button" data-open-artist="' + esc(ra.browseId) + '" data-open-title="' + esc(ra.name) + '">' + esc(ra.name) + '</button>').join('')
          + '</div></div>';
      }
      muBrowseView.innerHTML = html;
      const trackSets = { t1: topTracks, t2: secondaryTracks.slice(0, 8) };
      wireBrowseTracks(trackSets, d.shuffleVideoIds || [], [].concat(topTracks, secondaryTracks), d.name || top.title);
    } else if (top.kind === 'album' || top.kind === 'playlist') {
      const d = top.data || {};
      const img = d.thumb ? ('<img src="' + esc(d.thumb) + '" alt="">') : (top.kind === 'album' ? '💿' : '📋');
      const tracks = Array.isArray(d.tracks) ? d.tracks : [];
      const subParts = top.kind === 'album'
        ? [d.artist ? '<a class="mu-artist-lnk" data-open-artist="' + esc(d.artistId || d.artist) + '" data-open-title="' + esc(d.artist) + '">' + esc(d.artist) + '</a>' : '', esc(d.year || ''), esc(d.duration || (tracks.length + ' tracks'))]
        : [esc(d.author || ''), esc(tracks.length + ' tracks')];
      let html = '<div class="mu-box">' + hdr
        + '<div class="mu-bhero">'
        + '<div class="mu-bhero-img">' + img + '</div>'
        + '<div class="mu-bhero-meta"><b>' + esc(d.title || top.title) + '</b><span>' + subParts.filter(Boolean).join(' · ') + '</span>'
        + '<div class="mu-bhero-act">'
        + (tracks.length ? '<button class="mu-btn sm pri" type="button" id="muBrPlayAll">▶ Play All</button><button class="mu-btn sm" type="button" id="muBrShuffle">🔀 Shuffle</button>' : '')
        + (top.kind === 'playlist' && d.playlistId ? '<button class="mu-btn sm grn" type="button" id="muBrClonePl">+ Save Local Copy</button>' : '')
        + '</div></div></div></div>'
        + '<div class="mu-box" style="margin-top:10px"><div class="mu-box-lbl">Tracks (' + tracks.length + ')</div>' + renderBrowseTracks(tracks, 't1') + '</div>';
      muBrowseView.innerHTML = html;
      const vids = tracks.map((t) => t.videoId).filter(Boolean);
      wireBrowseTracks({ t1: tracks }, vids, tracks, d.title || top.title);
      const cloneBtn = document.getElementById('muBrClonePl');
      if (cloneBtn && d.playlistId) {
        cloneBtn.addEventListener('click', async () => {
          cloneBtn.disabled = true;
          const r = await apiReq('POST', '/playlists/import', { playlistId: d.playlistId, name: d.title || '' }).catch((e) => ({ ok: false, data: { error: String(e) } }));
          if (r.ok) { cloneBtn.textContent = '✓ Saved!'; fetchState(false); }
          else { cloneBtn.disabled = false; setErr(r.data.error || 'Could not save playlist'); }
        });
      }
    }

    const bk = document.getElementById('muBrBack');
    if (bk) bk.addEventListener('click', () => { muBrowseStack.pop(); renderBrowseView(); resetAutoHide(); });
    const cl = document.getElementById('muBrClose');
    if (cl) cl.addEventListener('click', () => { exitBrowse(); resetAutoHide(); });
    muBrowseView.querySelectorAll('[data-open-album]').forEach((el) => {
      el.addEventListener('click', () => openBrowse('album', el.getAttribute('data-open-album'), el.getAttribute('data-open-title')));
    });
    muBrowseView.querySelectorAll('[data-open-artist]').forEach((el) => {
      el.addEventListener('click', (ev) => {
        ev.stopPropagation();
        openBrowse('artist', el.getAttribute('data-open-artist'), el.getAttribute('data-open-title'));
      });
    });
  };

  const wireBrowseTracks = (trackSets, allVids, allTracks, label) => {
    if (!muBrowseView) return;
    const pAll = document.getElementById('muBrPlayAll');
    if (pAll) pAll.addEventListener('click', () => playVideoList(allVids, allTracks, false, label));
    const shuf = document.getElementById('muBrShuffle');
    if (shuf) shuf.addEventListener('click', () => playVideoList(allVids, allTracks, true, label));
    const lookupTrack = (spec) => {
      const parts = String(spec || '').split(':');
      const arr = trackSets[parts[0]] || [];
      return arr[Number(parts[1])];
    };
    muBrowseView.querySelectorAll('[data-br-play]').forEach((el) => {
      el.addEventListener('click', async () => {
        const it = lookupTrack(el.getAttribute('data-br-play'));
        if (!it) return;
        resetAutoHide();
        const r = await apiReq('POST', '/play', { videoId: it.videoId, mode: 'now' }).catch((e) => ({ ok: false, data: { error: String(e) } }));
        if (!r.ok) setErr(r.data.error || 'Play failed');
        else { setErr(''); setTimeout(() => fetchState(false), 600); }
      });
    });
    muBrowseView.querySelectorAll('[data-br-next]').forEach((el) => {
      el.addEventListener('click', async () => {
        const it = lookupTrack(el.getAttribute('data-br-next'));
        if (!it) return;
        resetAutoHide();
        const r = await apiReq('POST', '/play', { videoId: it.videoId, mode: 'next' }).catch((e) => ({ ok: false, data: { error: String(e) } }));
        if (!r.ok) setErr(r.data.error || 'Queue failed');
        else {
          muQueuedCount++;
          setErr('');
          el.textContent = '✓ Queued #' + muQueuedCount;
          el.classList.add('grn');
          setTimeout(() => fetchState(false), 500);
        }
      });
    });
    muBrowseView.querySelectorAll('[data-br-save]').forEach((el) => {
      el.addEventListener('click', () => {
        const it = lookupTrack(el.getAttribute('data-br-save'));
        resetAutoHide();
        if (it) showSavePicker(it);
      });
    });
  };

  async function openBrowse(kind, ref, title) {
    const cleanRef = String(ref || '').trim();
    if (!cleanRef) return;
    resetAutoHide();
    hideSuggest();
    const entry = { kind: kind, ref: cleanRef, title: title || cleanRef, loading: true, data: null, error: '' };
    muBrowseStack.push(entry);
    renderBrowseView();
    const path = kind === 'artist'
      ? ('/artist/' + encodeURIComponent(cleanRef))
      : kind === 'album'
        ? ('/album/' + encodeURIComponent(cleanRef))
        : ('/browse-playlist/' + encodeURIComponent(cleanRef));
    try {
      const r = await apiReq('GET', path);
      entry.loading = false;
      if (r.ok) {
        entry.data = r.data;
        entry.title = r.data.name || r.data.title || entry.title;
      } else {
        entry.error = r.data.error || ('Could not load ' + kind);
      }
    } catch (e) {
      entry.loading = false;
      entry.error = String(e && e.message || e);
    }
    if (muBrowseStack.indexOf(entry) >= 0) renderBrowseView();
  }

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
      const tHtml = open ? ('<div class="mu-pl-tracks">' + (tracks.length ? tracks.map((t) => {
        const th = t.thumb || t.imageSrc || '';
        const thumbHtml = th ? ('<img src="' + esc(th) + '" alt="" loading="lazy" decoding="async" width="40" height="40">') : '♪';
        const artLnk = (t.artist && t.artist !== 'Fire TV YouTube')
          ? '<a class="mu-artist-lnk" data-pl-art="' + esc(t.artist) + '">' + esc(t.artist) + '</a>'
          : esc(t.artist || '');
        const metaHtml = [artLnk, esc(t.duration || '')].filter(Boolean).join(' · ');
        return '<div class="mu-item">'
          + '<div class="mu-play-hit is-track" data-pl-playvid="' + esc(t.videoId) + '" title="Play now">'
          + '<div class="mu-ithumb">' + thumbHtml + '</div>'
          + '<div class="mu-itxt"><b>' + esc(t.title || t.videoId) + '</b><span>' + metaHtml + '</span></div>'
          + '</div>'
          + '<div class="mu-iact"><button class="mu-btn sm dng" type="button" data-pl-rm="' + esc(pl.id) + '" data-pl-rmvid="' + esc(t.videoId) + '">✕</button></div>'
          + '</div>';
      }).join('') : '<div class="mu-empty">Empty playlist</div>') + '</div>') : '';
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
    muPlList.querySelectorAll('[data-pl-art]').forEach((el) => {
      el.addEventListener('click', (ev) => {
        ev.stopPropagation();
        openArtistSearch(el.getAttribute('data-pl-art'));
      });
    });
    muPlList.querySelectorAll('[data-pl-playvid]').forEach((el) => {
      el.addEventListener('click', async (ev) => {
        if (ev.target && ev.target.closest && ev.target.closest('.mu-artist-lnk')) return;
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

  const triggerHeaderMix = async () => {
    if (muQuickBusy) return;
    resetAutoHide();
    muQuickBusy = true;
    if (muHdrMixBtn) { muHdrMixBtn.disabled = true; muHdrMixBtn.textContent = '🔥 …'; }
    setMsg(muQuickMsg, 'Starting Surprise Gym Mix on Fire TV Cube...');
    try {
      const r = await apiReq('POST', '/quick-mix', { id: 'surprise' });
      if (r.ok) {
        setErr('');
        setMsg(muQuickMsg, r.data.message || 'Playing Surprise Gym Mix');
        setTimeout(() => fetchState(false), 800);
        setTimeout(() => fetchState(false), 2400);
      } else {
        setMsg(muQuickMsg, '');
        setErr(r.data.error || 'Could not start mix');
      }
    } catch (e) {
      setMsg(muQuickMsg, '');
      setErr(String(e && e.message || e));
    } finally {
      muQuickBusy = false;
      if (muHdrMixBtn) { muHdrMixBtn.disabled = false; muHdrMixBtn.textContent = '🔥 Mix'; }
    }
  };

  if (muRecentList && !muRecentList.__muRcBound) {
    muRecentList.__muRcBound = true;
    muRecentList.addEventListener('click', async (ev) => {
      const artEl = ev.target && ev.target.closest ? ev.target.closest('[data-rc-art]') : null;
      if (artEl && muRecentList.contains(artEl)) {
        ev.stopPropagation();
        const a = artEl.getAttribute('data-rc-art') || '';
        if (a && a !== 'Fire TV YouTube') openBrowse('artist', a, a);
        return;
      }
      const saveEl = ev.target && ev.target.closest ? ev.target.closest('[data-rc-save]') : null;
      if (saveEl && muRecentList.contains(saveEl)) {
        const it = muRecentItems[Number(saveEl.getAttribute('data-rc-save'))];
        resetAutoHide();
        if (it) showSavePicker(it);
        return;
      }
      const nextEl = ev.target && ev.target.closest ? ev.target.closest('[data-rc-next]') : null;
      if (nextEl && muRecentList.contains(nextEl)) {
        const it = muRecentItems[Number(nextEl.getAttribute('data-rc-next'))];
        if (!it) return;
        resetAutoHide();
        setMsg(muQuickMsg, 'Queueing "' + (it.title || it.videoId) + '" next...');
        const r = await apiReq('POST', '/play', { videoId: it.videoId, mode: 'next' }).catch((e) => ({ ok: false, data: { error: String(e) } }));
        if (!r.ok) { setMsg(muQuickMsg, ''); setErr(r.data.error || 'Queue failed'); }
        else {
          muQueuedCount++;
          setErr('');
          nextEl.textContent = '✓ Queued #' + muQueuedCount;
          nextEl.classList.add('grn');
          setMsg(muQuickMsg, 'Queued #' + muQueuedCount + ' next: "' + (it.title || it.videoId) + '"');
          setTimeout(() => fetchState(false), 600);
        }
        return;
      }
      const playEl = ev.target && ev.target.closest ? ev.target.closest('[data-rc-play]') : null;
      if (playEl && muRecentList.contains(playEl)) {
        const it = muRecentItems[Number(playEl.getAttribute('data-rc-play'))];
        if (!it) return;
        resetAutoHide();
        setMsg(muQuickMsg, 'Starting "' + (it.title || it.videoId) + '"...');
        const r = await apiReq('POST', '/play', { videoId: it.videoId, mode: 'now' }).catch((e) => ({ ok: false, data: { error: String(e) } }));
        if (!r.ok) { setMsg(muQuickMsg, ''); setErr(r.data.error || 'Play failed'); }
        else { setErr(''); setMsg(muQuickMsg, 'Playing "' + (it.title || it.videoId) + '"'); setTimeout(() => fetchState(false), 700); setTimeout(() => fetchState(false), 1500); setTimeout(() => fetchState(false), 2800); }
      }
    });
  }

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
      const artHtml = it.artist
        ? '<a class="mu-artist-lnk" data-rc-art="' + esc(it.artist) + '">' + esc(it.artist) + '</a>'
        : '';
      const metaHtml = [artHtml, it.duration ? esc(it.duration) : ''].filter(Boolean).join(' · ');
      return '<div class="mu-item">'
        + '<div class="mu-play-hit is-track" data-rc-play="' + idx + '" title="Play now">'
        + '<div class="mu-ithumb">' + thumbHtml + '</div>'
        + '<div class="mu-itxt"><b>' + esc(it.title || it.videoId) + '</b><span>' + metaHtml + '</span></div>'
        + '</div>'
        + '<div class="mu-iact">'
        + '<button class="mu-btn sm" type="button" data-rc-next="' + idx + '">+ Next</button>'
        + '<button class="mu-btn sm" type="button" data-rc-save="' + idx + '">+ Save</button>'
        + '</div></div>';
    }).join('');
  };

  let muDragScrollRaf = 0;
  let muDragScrollVel = 0;
  let muDragScrollEl = null;

  const stopQueueAutoScroll = () => {
    muDragScrollVel = 0;
    if (muDragScrollRaf) {
      cancelAnimationFrame(muDragScrollRaf);
      muDragScrollRaf = 0;
    }
    muDragScrollEl = null;
  };

  const getQueueScroller = () => {
    const tq = document.getElementById('muTabQueue');
    if (tq && tq.scrollHeight > tq.clientHeight + 4) return tq;
    const mb = document.getElementById('muBody');
    if (mb && mb.scrollHeight > mb.clientHeight + 4) return mb;
    return tq || mb;
  };

  const tickQueueAutoScroll = () => {
    if (!muDragScrollVel || muDragFromIdx == null || !muDragScrollEl) {
      muDragScrollRaf = 0;
      return;
    }
    muDragScrollEl.scrollTop += muDragScrollVel;
    muDragScrollRaf = requestAnimationFrame(tickQueueAutoScroll);
  };

  const updateQueueAutoScroll = (clientY) => {
    if (muDragFromIdx == null) { stopQueueAutoScroll(); return; }
    const sc = getQueueScroller();
    if (!sc) { stopQueueAutoScroll(); return; }
    const rect = sc.getBoundingClientRect();
    const edge = 76;
    let vel = 0;
    if (clientY < rect.top + edge) {
      const ratio = Math.min(1.5, Math.max(0.15, (rect.top + edge - clientY) / edge));
      vel = -Math.round(4 + ratio * 16);
    } else if (clientY > rect.bottom - edge) {
      const ratio = Math.min(1.5, Math.max(0.15, (clientY - (rect.bottom - edge)) / edge));
      vel = Math.round(4 + ratio * 16);
    }
    if (vel !== 0) {
      muDragScrollEl = sc;
      muDragScrollVel = vel;
      if (!muDragScrollRaf) muDragScrollRaf = requestAnimationFrame(tickQueueAutoScroll);
    } else {
      stopQueueAutoScroll();
    }
  };

  document.addEventListener('dragover', (ev) => {
    if (muDragFromIdx != null) {
      updateQueueAutoScroll(ev.clientY);
    }
  });
  document.addEventListener('drop', () => stopQueueAutoScroll());
  document.addEventListener('dragend', () => stopQueueAutoScroll());

  if (muQueueList && !muQueueList.__muQBound) {
    muQueueList.__muQBound = true;
    muQueueList.addEventListener('click', (ev) => {
      const artEl = ev.target && ev.target.closest ? ev.target.closest('[data-q-art]') : null;
      if (artEl && muQueueList.contains(artEl)) {
        ev.stopPropagation();
        const a = artEl.getAttribute('data-q-art') || '';
        if (a) openBrowse('artist', a, a);
        return;
      }
      const nextEl = ev.target && ev.target.closest ? ev.target.closest('[data-q-next]') : null;
      if (nextEl && muQueueList.contains(nextEl)) {
        ev.stopPropagation();
        const i = Number(nextEl.getAttribute('data-q-next'));
        muLastQueueSig = null;
        muLastQueueStructSig = null;
        sendCtrl('move', { index: i, toIndex: muQueueMinDropIdx });
        return;
      }
      const rmEl = ev.target && ev.target.closest ? ev.target.closest('[data-q-rm]') : null;
      if (rmEl && muQueueList.contains(rmEl)) {
        ev.stopPropagation();
        sendCtrl('remove', { index: Number(rmEl.getAttribute('data-q-rm')) });
        return;
      }
      const jumpEl = ev.target && ev.target.closest ? ev.target.closest('[data-q-jump]') : null;
      if (jumpEl && muQueueList.contains(jumpEl)) {
        ev.stopPropagation();
        sendCtrl('jump', { index: Number(jumpEl.getAttribute('data-q-jump')) });
      }
    });
    // Delegated HTML5 Drag-and-Drop reordering with smooth edge auto-scroll
    muQueueList.addEventListener('dragstart', (ev) => {
      const row = ev.target && ev.target.closest ? ev.target.closest('.mu-item[draggable="true"]') : null;
      if (!row || !muQueueList.contains(row)) return;
      muDragFromIdx = Number(row.getAttribute('data-q-idx'));
      row.classList.add('dragging');
      if (ev.dataTransfer) {
        ev.dataTransfer.effectAllowed = 'move';
        try { ev.dataTransfer.setData('text/plain', String(muDragFromIdx)); } catch {}
      }
    });
    muQueueList.addEventListener('dragover', (ev) => {
      if (muDragFromIdx == null) return;
      updateQueueAutoScroll(ev.clientY);
      const row = ev.target && ev.target.closest ? ev.target.closest('.mu-item[data-q-idx]') : null;
      if (!row || !muQueueList.contains(row)) return;
      const targetIdx = Number(row.getAttribute('data-q-idx'));
      if (targetIdx < muQueueMinDropIdx || targetIdx === muDragFromIdx) return;
      ev.preventDefault();
      if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'move';
      if (muQueueDragOverRow && muQueueDragOverRow !== row) {
        muQueueDragOverRow.classList.remove('drag-over-top', 'drag-over-bot');
      }
      muQueueDragOverRow = row;
      const rect = row.getBoundingClientRect();
      const before = (ev.clientY - rect.top) < (rect.height / 2);
      row.classList.toggle('drag-over-top', before);
      row.classList.toggle('drag-over-bot', !before);
    });
    muQueueList.addEventListener('drop', (ev) => {
      const row = ev.target && ev.target.closest ? ev.target.closest('.mu-item[data-q-idx]') : null;
      if (!row || !muQueueList.contains(row)) return;
      ev.preventDefault();
      stopQueueAutoScroll();
      const overTop = row.classList.contains('drag-over-top');
      row.classList.remove('drag-over-top', 'drag-over-bot');
      muQueueDragOverRow = null;
      const fromIdx = muDragFromIdx;
      muDragFromIdx = null;
      if (fromIdx == null) return;
      let toIdx = Number(row.getAttribute('data-q-idx'));
      if (!overTop && fromIdx > toIdx) toIdx += 1;
      else if (overTop && fromIdx < toIdx) toIdx -= 1;
      toIdx = Math.max(muQueueMinDropIdx, Math.min(muQueueFullLen - 1, toIdx));
      if (toIdx !== fromIdx) {
        muLastQueueSig = null;
        muLastQueueStructSig = null;
        sendCtrl('move', { index: fromIdx, toIndex: toIdx });
      }
    });
    muQueueList.addEventListener('dragend', () => {
      muDragFromIdx = null;
      muQueueDragOverRow = null;
      stopQueueAutoScroll();
      muQueueList.querySelectorAll('.mu-item.dragging, .mu-item.drag-over-top, .mu-item.drag-over-bot').forEach((r) => {
        r.classList.remove('dragging', 'drag-over-top', 'drag-over-bot');
      });
    });
  }

  const buildQueueMetaHtml = (it) => {
    const artHtml = (it.artist && it.artist !== 'Fire TV YouTube')
      ? '<a class="mu-artist-lnk" data-q-art="' + esc(it.artist) + '">' + esc(it.artist) + '</a>'
      : esc(it.artist || '');
    return [artHtml, it.duration ? esc(it.duration) : '', it.plays ? esc(it.plays) : '', it.year ? esc(it.year) : ''].filter(Boolean).join(' · ');
  };

  const renderQueue = (queue) => {
    const qArr = Array.isArray(queue) ? queue : [];
    const selIdx = qArr.findIndex((it) => it && it.selected);
    const activeQ = selIdx > 0 ? qArr.slice(selIdx) : qArr;
    muQueueMinDropIdx = selIdx >= 0 ? (selIdx + 1) : 0;
    muQueueFullLen = qArr.length;
    if (muTabQueueBtn) {
      const qlen = activeQ.length;
      const lbl = qlen > 0 ? ('Queue (' + qlen + ')') : 'Queue';
      if (muTabQueueBtn.textContent !== lbl) muTabQueueBtn.textContent = lbl;
    }
    if (muQueueHdrLbl) {
      const qlen = activeQ.length;
      const hlbl = qlen > 0 ? ('Up Next (' + qlen + ')') : 'Up Next';
      if (muQueueHdrLbl.textContent !== hlbl) muQueueHdrLbl.textContent = hlbl;
    }
    if (!muQueueList) return;
    const sig = activeQ.map((it) => [it.index, it.videoId, it.selected ? 1 : 0, it.title || '', it.artist || '', it.plays || '', it.year || ''].join(':')).join('|');
    if (sig === muLastQueueSig) return;
    const structSig = activeQ.map((it) => [it.index, it.videoId, it.selected ? 1 : 0].join(':')).join('|');
    if (structSig === muLastQueueStructSig && activeQ.length > 0 && muQueueList.children.length === activeQ.length) {
      // In-place patch when background plays/year/title metadata backfills without rebuilding 50-100 rows
      muLastQueueSig = sig;
      for (let i = 0; i < activeQ.length; i++) {
        const it = activeQ[i];
        const row = muQueueList.children[i];
        if (!row) continue;
        const bEl = row.querySelector('.mu-itxt > b');
        const nextTitle = (it.selected ? '▶ ' : '') + (it.title || '');
        if (bEl && bEl.textContent !== nextTitle) bEl.textContent = nextTitle;
        const spEl = row.querySelector('.mu-itxt > span');
        const metaKey = [it.artist || '', it.duration || '', it.plays || '', it.year || ''].join('|');
        if (spEl && spEl.getAttribute('data-mk') !== metaKey) {
          spEl.setAttribute('data-mk', metaKey);
          spEl.innerHTML = buildQueueMetaHtml(it);
        }
      }
      return;
    }
    muLastQueueSig = sig;
    muLastQueueStructSig = structSig;
    if (!activeQ.length) {
      muQueueList.innerHTML = '<div class="mu-empty">Queue is empty</div>';
      return;
    }
    muQueueList.innerHTML = activeQ.map((it, visIdx) => {
      const thumbHtml = it.thumb ? ('<img src="' + esc(it.thumb) + '" alt="" loading="lazy" decoding="async" width="40" height="40">') : '♪';
      const canDrag = !it.selected;
      const metaKey = [it.artist || '', it.duration || '', it.plays || '', it.year || ''].join('|');
      const metaHtml = buildQueueMetaHtml(it);
      return '<div class="mu-item' + (it.selected ? ' sel' : '') + '" data-q-idx="' + it.index + '"' + (canDrag ? ' draggable="true"' : '') + '>'
        + (canDrag ? '<span class="mu-drag" title="Drag to reorder">⋮⋮</span>' : '')
        + '<div class="mu-play-hit is-track" data-q-jump="' + it.index + '" title="' + (it.selected ? 'Currently playing' : 'Play now (jump queue here)') + '">'
        + '<div class="mu-ithumb">' + thumbHtml + '</div>'
        + '<div class="mu-itxt"><b>' + (it.selected ? '▶ ' : '') + esc(it.title) + '</b><span data-mk="' + esc(metaKey) + '">' + metaHtml + '</span></div>'
        + '</div>'
        + '<div class="mu-iact">'
        + (!it.selected && visIdx > 1 ? '<button class="mu-btn sm" type="button" data-q-next="' + it.index + '" title="Move to Play Next">⏭ Next</button>' : '')
        + (!it.selected ? '<button class="mu-btn sm dng" type="button" data-q-rm="' + it.index + '" title="Remove">✕</button>' : '')
        + '</div></div>';
    }).join('');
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
    if (it.resultType === 'artist') { openBrowse('artist', it.browseId || it.name, it.name); return; }
    if (it.resultType === 'album') { openBrowse('album', it.browseId, it.title); return; }
    if (it.resultType === 'playlist') { openBrowse('playlist', it.playlistId || it.browseId, it.title); return; }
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
    else { setErr(''); setMsg(muSearchMsg, 'Playing "' + it.title + '" on ' + tgt); setTimeout(() => fetchState(false), 700); setTimeout(() => fetchState(false), 1500); setTimeout(() => fetchState(false), 2800); }
  };

  if (muSearchRes && !muSearchRes.__muSrBound) {
    muSearchRes.__muSrBound = true;
    muSearchRes.addEventListener('click', (ev) => {
      const artEl = ev.target && ev.target.closest ? ev.target.closest('[data-sr-art]') : null;
      if (artEl && muSearchRes.contains(artEl)) {
        ev.stopPropagation();
        openBrowse('artist', artEl.getAttribute('data-sr-art'), artEl.getAttribute('data-sr-artlbl'));
        return;
      }
      const albEl = ev.target && ev.target.closest ? ev.target.closest('[data-sr-alb]') : null;
      if (albEl && muSearchRes.contains(albEl)) {
        ev.stopPropagation();
        openBrowse('album', albEl.getAttribute('data-sr-alb'), albEl.getAttribute('data-sr-alblbl'));
        return;
      }
      const nextEl = ev.target && ev.target.closest ? ev.target.closest('[data-sr-next]') : null;
      if (nextEl && muSearchRes.contains(nextEl)) {
        playOrQueueSearchItem(Number(nextEl.getAttribute('data-sr-next')), 'next', nextEl);
        return;
      }
      const saveEl = ev.target && ev.target.closest ? ev.target.closest('[data-sr-save]') : null;
      if (saveEl && muSearchRes.contains(saveEl)) {
        const it = muSearchItems[Number(saveEl.getAttribute('data-sr-save'))];
        resetAutoHide();
        if (it) showSavePicker(it);
        return;
      }
      const playEl = ev.target && ev.target.closest ? ev.target.closest('[data-sr-play]') : null;
      if (playEl && muSearchRes.contains(playEl)) {
        playOrQueueSearchItem(Number(playEl.getAttribute('data-sr-play')), 'now');
      }
    });
  }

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
      const rt = it.resultType || 'track';
      if (rt === 'artist') {
        const thumbHtml = it.thumb ? ('<img src="' + esc(it.thumb) + '" alt="" loading="lazy" decoding="async" width="40" height="40">') : '🎤';
        return '<div class="mu-item' + (idx === 0 ? ' kb-sel' : '') + '">'
          + '<div class="mu-play-hit is-browse" data-sr-play="' + idx + '" title="Open artist">'
          + '<div class="mu-ithumb round">' + thumbHtml + '</div>'
          + '<div class="mu-itxt"><b>' + esc(it.name || it.title) + '</b><span>' + esc(['Artist', it.subscribers].filter(Boolean).join(' · ')) + '</span></div>'
          + '</div><span class="mu-row-chev" aria-hidden="true">›</span></div>';
      }
      if (rt === 'album') {
        const thumbHtml = it.thumb ? ('<img src="' + esc(it.thumb) + '" alt="" loading="lazy" decoding="async" width="40" height="40">') : '💿';
        const artLnk = it.artist ? '<a class="mu-artist-lnk" data-sr-art="' + esc(it.artistId || it.artist) + '" data-sr-artlbl="' + esc(it.artist) + '">' + esc(it.artist) + '</a>' : '';
        const metaHtml = [esc(it.albumType || 'Album'), artLnk, esc(it.year || '')].filter(Boolean).join(' · ');
        return '<div class="mu-item' + (idx === 0 ? ' kb-sel' : '') + '">'
          + '<div class="mu-play-hit is-browse" data-sr-play="' + idx + '" title="Open album">'
          + '<div class="mu-ithumb">' + thumbHtml + '</div>'
          + '<div class="mu-itxt"><b>' + esc(it.title) + '</b><span>' + metaHtml + '</span></div>'
          + '</div><span class="mu-row-chev" aria-hidden="true">›</span></div>';
      }
      if (rt === 'playlist') {
        const thumbHtml = it.thumb ? ('<img src="' + esc(it.thumb) + '" alt="" loading="lazy" decoding="async" width="40" height="40">') : '📋';
        const meta = ['Playlist', it.author, it.itemCount ? it.itemCount + ' tracks' : ''].filter(Boolean).join(' · ');
        return '<div class="mu-item' + (idx === 0 ? ' kb-sel' : '') + '">'
          + '<div class="mu-play-hit is-browse" data-sr-play="' + idx + '" title="Open playlist">'
          + '<div class="mu-ithumb">' + thumbHtml + '</div>'
          + '<div class="mu-itxt"><b>' + esc(it.title) + '</b><span>' + esc(meta) + '</span></div>'
          + '</div><span class="mu-row-chev" aria-hidden="true">›</span></div>';
      }
      const thumbHtml = it.thumb ? ('<img src="' + esc(it.thumb) + '" alt="" loading="lazy" decoding="async" width="40" height="40">') : '♪';
      const artLnk = it.artist
        ? '<a class="mu-artist-lnk" data-sr-art="' + esc(it.artistId || it.artist) + '" data-sr-artlbl="' + esc(it.artist) + '">' + esc(it.artist) + '</a>'
        : '';
      const albLnk = (it.album && it.albumId)
        ? '<a class="mu-artist-lnk" data-sr-alb="' + esc(it.albumId) + '" data-sr-alblbl="' + esc(it.album) + '">' + esc(it.album) + '</a>'
        : '';
      const metaHtml = [esc(it.kind || ''), artLnk, albLnk, esc(it.duration || ''), esc(it.plays || ''), esc(it.year || '')].filter(Boolean).join(' · ');
      return '<div class="mu-item' + (idx === 0 ? ' kb-sel' : '') + '">'
        + '<div class="mu-play-hit is-track" data-sr-play="' + idx + '" title="Play now">'
        + '<div class="mu-ithumb">' + thumbHtml + '</div>'
        + '<div class="mu-itxt"><b>' + esc(it.title) + '</b><span>' + metaHtml + '</span></div>'
        + '</div>'
        + '<div class="mu-iact">'
        + '<button class="mu-btn sm" type="button" data-sr-next="' + idx + '">+ Next</button>'
        + '<button class="mu-btn sm" type="button" data-sr-save="' + idx + '">+ Save</button>'
        + '</div></div>';
    }).join('');
  };

  const paintDenonVol = () => {
    const hasVol = (muDenonVolNum != null && Number.isFinite(muDenonVolNum));
    const volInt = hasVol ? String(Math.round(muDenonVolNum)) : '--';
    const dKey = [hasVol ? '1' : '0', volInt, muDenonSoftDucked ? '1' : '0', muDenonMuted ? '1' : '0'].join('|');
    if (dKey === muLastDenonKey) return;
    muLastDenonKey = dKey;
    if (muDenonVolVal && muDenonVolVal.textContent !== volInt) {
      muDenonVolVal.textContent = volInt;
    }
    if (muDenonDuck) {
      muDenonDuck.classList.toggle('pin', !!muDenonSoftDucked);
      const duckTxt = muDenonSoftDucked ? '🔊 Restore' : '🔉 Duck';
      if (muDenonDuck.textContent !== duckTxt) muDenonDuck.textContent = duckTxt;
    }
    if (muDenonMute) {
      muDenonMute.classList.toggle('dng', !!muDenonMuted);
      const muteTxt = muDenonMuted ? '🔊' : '🔇';
      if (muDenonMute.textContent !== muteTxt) muDenonMute.textContent = muteTxt;
    }
    if (wbNpVol) {
      if (muDenonMuted) {
        wbNpVol.textContent = '🔇 MUTE';
        wbNpVol.className = 'wb-np-vol mute';
        wbNpVol.hidden = false;
      } else if (hasVol) {
        wbNpVol.textContent = (muDenonSoftDucked ? '🔉 ' : '🔊 ') + volInt;
        wbNpVol.className = 'wb-np-vol' + (muDenonSoftDucked ? ' duck' : '');
        wbNpVol.hidden = false;
      } else {
        wbNpVol.hidden = true;
      }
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
        muDenonSoftDucked = !!d.softDucked;
        paintDenonVol();
      }
    } catch {}
  }

  async function stepDenonVol(delta, showHudToast) {
    resetAutoHide();
    const prevVol = muDenonVolNum;
    const prevDucked = muDenonSoftDucked;
    muDenonBusyUntil = Date.now() + 1800;
    muDenonSoftDucked = false;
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
      const d = await r.json().catch(() => null);
      if (r.ok && d && d.ok) {
        if (d.volumeAbs != null) muDenonVolNum = Number(d.volumeAbs);
        muDenonMuted = !!d.muted;
        muDenonSoftDucked = !!d.softDucked;
        paintDenonVol();
        setErr('');
        if (showHudToast && typeof window.__wbShowToast === 'function' && muDenonVolNum != null) {
          window.__wbShowToast((delta > 0 ? '🔊 Denon Vol ' : '🔉 Denon Vol ') + Math.round(muDenonVolNum), false);
        }
      } else {
        muDenonVolNum = prevVol;
        muDenonSoftDucked = prevDucked;
        muDenonBusyUntil = 0;
        paintDenonVol();
        const errMsg = (d && d.error) || (!r.ok ? ('HTTP ' + r.status) : 'Denon unreachable');
        setErr('Denon volume failed: ' + errMsg);
        if (showHudToast && typeof window.__wbShowToast === 'function') {
          window.__wbShowToast('⚠ Denon volume failed: ' + errMsg, true);
        }
      }
    } catch (e) {
      muDenonVolNum = prevVol;
      muDenonSoftDucked = prevDucked;
      muDenonBusyUntil = 0;
      paintDenonVol();
      const errMsg = (e && e.message) || 'Network error';
      setErr('Denon volume failed: ' + errMsg);
      if (showHudToast && typeof window.__wbShowToast === 'function') {
        window.__wbShowToast('⚠ Denon volume failed: ' + errMsg, true);
      }
    }
  }

  async function softDuckDenon(showHudToast) {
    resetAutoHide();
    const prevVol = muDenonVolNum;
    const prevDucked = muDenonSoftDucked;
    const prevMuted = muDenonMuted;
    muDenonBusyUntil = Date.now() + 1800;
    try {
      const r = await fetch('/api/audio/vol', {
        method: 'POST',
        cache: 'no-store',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ softDuck: true, dropDb: 18, floorAbs: 28 }),
      });
      const d = await r.json().catch(() => null);
      if (r.ok && d && d.ok) {
        if (d.volumeAbs != null) muDenonVolNum = Number(d.volumeAbs);
        muDenonSoftDucked = !!d.softDucked;
        muDenonMuted = !!d.muted;
        paintDenonVol();
        setErr('');
        if (showHudToast && typeof window.__wbShowToast === 'function') {
          window.__wbShowToast((muDenonSoftDucked ? '🔉 ' : '🔊 ') + (d.message || ('Denon Vol ' + Math.round(muDenonVolNum || 0))), false);
        }
      } else {
        muDenonVolNum = prevVol;
        muDenonSoftDucked = prevDucked;
        muDenonMuted = prevMuted;
        muDenonBusyUntil = 0;
        paintDenonVol();
        const errMsg = (d && d.error) || (!r.ok ? ('HTTP ' + r.status) : 'Denon unreachable');
        setErr('Denon duck failed: ' + errMsg);
        if (showHudToast && typeof window.__wbShowToast === 'function') {
          window.__wbShowToast('⚠ Denon duck failed: ' + errMsg, true);
        }
      }
    } catch (e) {
      muDenonVolNum = prevVol;
      muDenonSoftDucked = prevDucked;
      muDenonMuted = prevMuted;
      muDenonBusyUntil = 0;
      paintDenonVol();
      const errMsg = (e && e.message) || 'Network error';
      setErr('Denon duck failed: ' + errMsg);
      if (showHudToast && typeof window.__wbShowToast === 'function') {
        window.__wbShowToast('⚠ Denon duck failed: ' + errMsg, true);
      }
    }
  }

  async function toggleDenonMute() {
    resetAutoHide();
    const prevMuted = muDenonMuted;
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
      const d = await r.json().catch(() => null);
      if (r.ok && d && d.ok) {
        muDenonMuted = !!d.muted;
        paintDenonVol();
        setErr('');
      } else {
        muDenonMuted = prevMuted;
        muDenonBusyUntil = 0;
        paintDenonVol();
        const errMsg = (d && d.error) || (!r.ok ? ('HTTP ' + r.status) : 'Denon unreachable');
        setErr('Denon mute failed: ' + errMsg);
        if (!muOpen && typeof window.__wbShowToast === 'function') {
          window.__wbShowToast('⚠ Denon mute failed: ' + errMsg, true);
        }
      }
    } catch (e) {
      muDenonMuted = prevMuted;
      muDenonBusyUntil = 0;
      paintDenonVol();
      const errMsg = (e && e.message) || 'Network error';
      setErr('Denon mute failed: ' + errMsg);
      if (!muOpen && typeof window.__wbShowToast === 'function') {
        window.__wbShowToast('⚠ Denon mute failed: ' + errMsg, true);
      }
    }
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
      if (!wbNpPill.hidden) wbNpPill.hidden = true;
      if (typeof window.__wbSyncDock === 'function') window.__wbSyncDock();
      return;
    }
    const a = String(song.artist || '').trim();
    const t = String(song.title || '').trim();
    const showArt = !!(a && a !== 'Fire TV YouTube' && !t.toLowerCase().includes(a.toLowerCase()));
    const txt = (showArt ? (a + ' — ') : '') + t;
    if (txt !== muLastNpTxt) {
      muLastNpTxt = txt;
      wbNpTxt.textContent = txt;
    }
    if (wbNpPill.hidden) wbNpPill.hidden = false;
    if (typeof window.__wbSyncDock === 'function') window.__wbSyncDock();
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
    const avail = Array.isArray(st && st.availableTargets) ? st.availableTargets : ['cube'];
    if (muSetTargetRow) muSetTargetRow.hidden = avail.length <= 1;
    if (muSetTarget) muSetTarget.value = (st && st.target) || 'cube';
    if (muSetAutoHide) {
      const ah = (cfg.autoHideSec != null) ? Number(cfg.autoHideSec) : AUTO_HIDE_SEC;
      muSetAutoHide.value = String([0, 10, 30, 90].includes(ah) ? ah : AUTO_HIDE_SEC);
    }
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

  if (muArtist && !muArtist.__muArtBound) {
    muArtist.__muArtBound = true;
    muArtist.addEventListener('click', (ev) => {
      const lnk = ev.target && ev.target.closest ? ev.target.closest('[data-np-art]') : null;
      if (!lnk || !muArtist.contains(lnk)) return;
      const a = lnk.getAttribute('data-np-art') || '';
      if (a) openBrowse('artist', a, a);
    });
  }

  const renderState = (st) => {
    muState = st;
    const target = (st && st.target) || 'pc';
    const isCube = target === 'cube';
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
    if (muStatus) {
      const stTxt = isCube
        ? (online ? 'Cube Live' : (connecting ? 'Connecting' : (cubeState === 'stopped' ? 'Cube Idle' : 'Cube Off')))
        : (online ? 'PC Live' : 'Offline');
      const stCls = 'mu-st ' + (isCube ? (online ? 'on' : ((connecting || cubeState === 'stopped') ? 'idle' : 'off')) : (online ? 'on' : 'off'));
      const stKey = stTxt + '|' + stCls;
      if (stKey !== muLastStatusKey) {
        muLastStatusKey = stKey;
        muStatus.textContent = stTxt;
        muStatus.className = stCls;
      }
    }
    if (muLaunchBtn) {
      const lTxt = isCube ? 'Launch YouTube' : 'Launch YT Music';
      const lHid = online || connecting;
      const lKey = lTxt + '|' + (lHid ? '1' : '0');
      if (lKey !== muLastLaunchKey) {
        muLastLaunchKey = lKey;
        muLaunchBtn.textContent = lTxt;
        muLaunchBtn.hidden = lHid;
      }
    }
    const song = st && st.song;
    if (song && song.videoId && song.videoId !== muLastCurVid) {
      const hadPrevVid = !!muLastCurVid;
      muLastCurVid = song.videoId;
      muQueuedCount = 0;
      if (hadPrevVid) {
        const nowMs = Date.now();
        if (muQuickMsg && !muQuickMsg.hidden && (!muQuickMsg.__muMsgAt || (nowMs - muQuickMsg.__muMsgAt) > 1500)) clearMsg(muQuickMsg);
        if (muSearchMsg && !muSearchMsg.hidden && (!muSearchMsg.__muMsgAt || (nowMs - muSearchMsg.__muMsgAt) > 1500)) clearMsg(muSearchMsg);
      }
    }
    if (song && song.title) {
      if (muTitle && song.title !== muLastTitleTxt) {
        muLastTitleTxt = song.title;
        muTitle.textContent = song.title;
      }
      if (muArtist) {
        const aTxt = song.artist || (isCube ? 'Fire TV YouTube' : 'YouTube Music');
        const hasLink = !!(song.artist && song.artist !== 'Fire TV YouTube');
        const aKey = [hasLink ? '1' : '0', aTxt, song.plays || '', song.year || ''].join('|');
        if (aKey !== muLastArtistKey) {
          muLastArtistKey = aKey;
          if (hasLink) {
            const extraMeta = [song.plays ? esc(song.plays) : '', song.year ? esc(song.year) : ''].filter(Boolean).join(' · ');
            muArtist.innerHTML = '<a class="mu-artist-lnk" data-np-art="' + esc(song.artist) + '">' + esc(song.artist) + '</a>'
              + (extraMeta ? (' <span style="color:var(--mut);font-weight:500">· ' + extraMeta + '</span>') : '');
          } else {
            muArtist.textContent = [aTxt, song.plays || '', song.year || ''].filter(Boolean).join(' · ');
          }
        }
      }
      if (muArt) {
        const nextArt = song.imageSrc || '';
        if (nextArt !== muLastArtSrc) {
          muLastArtSrc = nextArt;
          muArt.innerHTML = nextArt ? ('<img src="' + esc(nextArt) + '" alt="" decoding="async" width="58" height="58">') : '♫';
        }
      }
      const dur = Math.max(0, Number(song.songDuration || 0));
      const elp = Math.max(0, Number(song.elapsedSeconds || 0));
      const elpTxt = mmss(elp);
      const durTxt = mmss(dur);
      const seekScale = 'scaleX(' + (dur > 0 ? Math.min(1, elp / dur) : 0).toFixed(4) + ')';
      const playTxt = song.isPaused ? '▶' : '⏸';
      if (muElapsed && elpTxt !== muLastElapsedTxt) { muLastElapsedTxt = elpTxt; muElapsed.textContent = elpTxt; }
      if (muDur && durTxt !== muLastDurTxt) { muLastDurTxt = durTxt; muDur.textContent = durTxt; }
      if (muSeekFill && seekScale !== muLastSeekScale) { muLastSeekScale = seekScale; muSeekFill.style.transform = seekScale; }
      if (muPlay && playTxt !== muLastPlayTxt) { muLastPlayTxt = playTxt; muPlay.textContent = playTxt; }
    } else {
      const idleTitle = online
        ? (isCube ? 'Fire TV Cube ready' : 'Nothing playing')
        : (connecting ? 'Connecting to Fire TV Cube...' : (isCube ? 'YouTube is idle on Cube' : 'YouTube Music is closed'));
      if (muTitle && idleTitle !== muLastTitleTxt) { muLastTitleTxt = idleTitle; muTitle.textContent = idleTitle; }
      const idleArt = online
        ? 'Tap ▶ Play, 🔥 Mix, or any curated shelf below to roll'
        : (isCube ? 'Tap ▶ Play, Search, or any shelf to auto-launch' : 'Click Launch YT Music above to start it');
      if (muArtist && ('idle|' + idleArt) !== muLastArtistKey) {
        muLastArtistKey = 'idle|' + idleArt;
        muArtist.textContent = idleArt;
      }
      if (muArt && muLastArtSrc !== '') {
        muLastArtSrc = '';
        muArt.innerHTML = '♫';
      }
      if (muElapsed && muLastElapsedTxt !== '0:00') { muLastElapsedTxt = '0:00'; muElapsed.textContent = '0:00'; }
      if (muDur && muLastDurTxt !== '0:00') { muLastDurTxt = '0:00'; muDur.textContent = '0:00'; }
      if (muSeekFill && muLastSeekScale !== 'scaleX(0)') { muLastSeekScale = 'scaleX(0)'; muSeekFill.style.transform = 'scaleX(0)'; }
      if (muPlay && muLastPlayTxt !== '▶') { muLastPlayTxt = '▶'; muPlay.textContent = '▶'; }
    }
    const skipAdHid = !(isCube && st && st.adPlaying);
    if (muSkipAd && skipAdHid !== muLastSkipAdHidden) { muLastSkipAdHidden = skipAdHid; muSkipAd.hidden = skipAdHid; }
    if (muLike) {
      if (muLike.hidden) muLike.hidden = false;
      const isLiked = isCube ? !!taste.currentLiked : !!(st && st.likeState === 'LIKE');
      if (isLiked !== muLastLikedFlag) { muLastLikedFlag = isLiked; muLike.classList.toggle('grn', isLiked); }
    }
    if (muDislike && muDislike.hidden) muDislike.hidden = false;
    const simHid = !(song && song.title);
    if (muSimilar && simHid !== muLastSimHidden) { muLastSimHidden = simHid; muSimilar.hidden = simHid; }
    if (muShuffle) {
      const shKey = (isCube ? '1' : '0') + '|' + (st && st.shuffle ? '1' : '0');
      if (shKey !== muLastShufKey) {
        muLastShufKey = shKey;
        muShuffle.hidden = isCube;
        muShuffle.classList.toggle('pri', !!(st && st.shuffle));
      }
    }
    if (isCube !== muLastVolMode) {
      muLastVolMode = isCube;
      if (muDenonVol) muDenonVol.hidden = !isCube;
      if (muVolWrap) muVolWrap.hidden = isCube;
    }
    if (!isCube && !muVolDrag && st && typeof st.volume === 'number' && muVol && muVolVal && st.volume !== muLastPcVol) {
      muLastPcVol = st.volume;
      muVol.value = String(st.volume);
      muVolVal.textContent = String(st.volume);
    }
    renderRecent(st ? st.recent : []);
    renderPlaylists(st ? st.playlists : [], st ? st.building : []);
    renderQueue(st ? st.queue : []);
    if (muActiveTab === 'settings') renderSettings(st, false);
    updateWallboardNpPill(st);
  };

  async function fetchState(fromPoll) {
    if (!muOpen || isLocalPreview) return;
    const nowMs = Date.now();
    if (fromPoll && (nowMs < muTypingUntil || nowMs < muScrollingUntil)) return;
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
    hideSuggest();
    exitBrowse();
    muSearchActive = false;
    muSearchItems = [];
    muLastSearchQ = '';
    muKbIdx = 0;
    if (muSearchIn) muSearchIn.value = '';
    if (muSearchRes) { muSearchRes.innerHTML = ''; muSearchRes.hidden = true; }
    if (muSearchPane) muSearchPane.hidden = true;
    if (muDiscoverPane) muDiscoverPane.hidden = false;
    if (muSearchClear) muSearchClear.hidden = true;
    if (muKbHint) muKbHint.hidden = true;
    setMsg(muSearchMsg, '');
    if (muNavBar) {
      muNavBar.querySelectorAll('[data-mu-nav]').forEach((b) => {
        b.classList.toggle('act', muActiveTab !== 'settings' && b.getAttribute('data-mu-nav') === muNav);
      });
    }
    resetAutoHide();
  };

  const doSearch = async () => {
    hideSuggest();
    exitBrowse();
    const q = (muSearchIn && muSearchIn.value || '').trim();
    if (!q) { clearSearch(); return; }
    if (muActiveTab !== 'search') switchTab('search');
    muSearchActive = true;
    if (muDiscoverPane) muDiscoverPane.hidden = true;
    if (muSearchPane) muSearchPane.hidden = false;
    if (muNavBar) muNavBar.querySelectorAll('[data-mu-nav]').forEach((b) => b.classList.remove('act'));
    if (muColLeft) muColLeft.scrollTop = 0;
    resetAutoHide();
    muLastSearchQ = q + '|' + muSearchFilter;
    if (muSearchBtn) muSearchBtn.disabled = true;
    if (muSearchClear) muSearchClear.hidden = false;
    if (muSearchRes) { muSearchRes.hidden = false; muSearchRes.innerHTML = '<div class="mu-empty">Searching...</div>'; }
    try {
      const r = await apiReq('POST', '/search', { query: q, limit: 12, filter: muSearchFilter });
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
    if (!isMusicSolo) document.body.classList.add('mu-fs-open');
    muBackdrop.hidden = isMusicSolo;
    muPanel.hidden = false;
    muTab.hidden = true;
    if (wbNpPill) wbNpPill.hidden = true;
    if (typeof window.__wbSyncDock === 'function') window.__wbSyncDock();
    const tq = document.getElementById('muTabQueue');
    if (tq) tq.hidden = isDesktopSplit() ? false : (muActiveTab !== 'queue');
    updateTimerUi();
    fetchState(false);
    fetchDenonVol(true);
    void fetchBrowseHome(false);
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
      if (muBrowseStack.length) { muBrowseStack.pop(); renderBrowseView(); return; }
      if (muSuggestItems.length) { hideSuggest(); return; }
      if (muActiveTab === 'settings') switchTab('search');
      else if (muSearchItems.length || (muSearchIn && muSearchIn.value)) clearSearch();
      return;
    }
    clearDwell();
    hideSuggest();
    muSuppressHoverUntil = Date.now() + 900;
    if (!muOpen) return;
    muOpen = false;
    document.body.classList.remove('mu-fs-open');
    muBackdrop.hidden = true;
    muPanel.hidden = true;
    muTab.hidden = false;
    clearMsg(muQuickMsg);
    clearMsg(muSearchMsg);
    closePicker();
    if (muPollTimer) { clearInterval(muPollTimer); muPollTimer = null; }
    if (muTickTimer) { clearInterval(muTickTimer); muTickTimer = null; }
    if (deferredWallboardRender && lastState) render(lastState);
    else requestAnimationFrame(syncClips);
    if (muState) updateWallboardNpPill(muState);
  };
  window.__armoryCloseOverlays = () => {
    if (typeof window.__armoryCloseRoom === 'function' && window.__armoryCloseRoom()) return true;
    if (typeof window.__armoryCloseCalc === 'function' && window.__armoryCloseCalc()) return true;
    if (muOpen) {
      if (muBrowseStack.length) { muBrowseStack.pop(); renderBrowseView(); return true; }
      closeMusic();
      return true;
    }
    if (typeof window.__wbCloseWorkoutOverlays === 'function') return window.__wbCloseWorkoutOverlays();
    return false;
  };

  window.__armoryMediaKey = (act) => {
    const a = String(act || '').toLowerCase();
    if (a === 'vol_up') { stepDenonVol(2, true); return true; }
    if (a === 'vol_down') { stepDenonVol(-2, true); return true; }
    if (a === 'duck') { softDuckDenon(true); return true; }
    if (a === 'next') {
      sendCtrl('next');
      if (typeof window.__wbShowToast === 'function') window.__wbShowToast('⏭ Next track', false);
      return true;
    }
    if (a === 'prev') {
      sendCtrl('previous');
      if (typeof window.__wbShowToast === 'function') window.__wbShowToast('⏮ Previous track', false);
      return true;
    }
    if (a === 'toggle') {
      sendCtrl('toggle');
      if (typeof window.__wbShowToast === 'function') window.__wbShowToast('⏯ Play / Pause', false);
      return true;
    }
    if (a === 'music') {
      if (typeof window.__armoryCloseCalc === 'function') window.__armoryCloseCalc();
      if (muOpen) closeMusic();
      else openMusic('search');
      return true;
    }
    if (a === 'search') {
      if (typeof window.__armoryCloseCalc === 'function') window.__armoryCloseCalc();
      if (!muOpen) openMusic('search');
      else switchTab('search');
      setTimeout(() => { try { if (muSearchIn) { muSearchIn.focus(); muSearchIn.select(); } } catch {} }, 40);
      return true;
    }
    if (a === 'calc') {
      if (typeof window.__armoryToggleCalc === 'function') window.__armoryToggleCalc();
      return true;
    }
    return false;
  };

  // Edge hover (220ms dwell) + tab click
  muEdge.addEventListener('mouseenter', startDwell);
  muEdge.addEventListener('mouseleave', clearDwell);
  muTab.addEventListener('mouseenter', startDwell);
  muTab.addEventListener('mouseleave', clearDwell);
  window.__armoryOpenMusic = openMusic;
  muTab.addEventListener('click', openMusic);
  document.addEventListener('mousemove', (ev) => {
    if (muOpen) return;
    if (ev.clientX >= window.innerWidth - 10) startDwell();
    else clearDwell();
  });

  // Close controls & activity reset
  if (muClose) muClose.addEventListener('click', closeMusic);
  muBackdrop.addEventListener('click', closeMusic);
  if (muPinBtn) {
    muPinBtn.addEventListener('click', () => {
      muPinned = !muPinned;
      if (!muPinned) muRemain = muAutoHideSec > 0 ? muAutoHideSec : AUTO_HIDE_SEC;
      updateTimerUi();
    });
  }
  if (muFilterRow) {
    muFilterRow.querySelectorAll('[data-muf]').forEach((b) => {
      b.addEventListener('click', () => {
        muSearchFilter = b.getAttribute('data-muf') || 'all';
        muFilterRow.querySelectorAll('[data-muf]').forEach((x) => x.classList.toggle('act', x === b));
        resetAutoHide();
        if ((muSearchIn && muSearchIn.value || '').trim()) doSearch();
      });
    });
  }
  if (muTimerEl) {
    muTimerEl.addEventListener('click', () => {
      muPinned = !muPinned;
      if (!muPinned) muRemain = muAutoHideSec > 0 ? muAutoHideSec : AUTO_HIDE_SEC;
      updateTimerUi();
    });
  }
  const markScrolling = () => {
    muScrollingUntil = Date.now() + 180;
    const mb = document.getElementById('muBody');
    if (mb && !mb.classList.contains('mu-scrolling')) mb.classList.add('mu-scrolling');
    if (muScrollClsTimer) clearTimeout(muScrollClsTimer);
    muScrollClsTimer = setTimeout(() => {
      muScrollClsTimer = null;
      const mb2 = document.getElementById('muBody');
      if (mb2) mb2.classList.remove('mu-scrolling');
    }, 140);
  };
  [document.getElementById('muBody'), muColLeft, document.getElementById('muTabQueue')].forEach((sc) => {
    if (!sc) return;
    sc.addEventListener('wheel', markScrolling, { passive: true });
    sc.addEventListener('scroll', markScrolling, { passive: true });
  });
  ['mousemove', 'pointerdown', 'wheel', 'keydown', 'input'].forEach((evt) => {
    muPanel.addEventListener(evt, resetAutoHide, { passive: true });
  });

  document.addEventListener('keydown', (ev) => {
    // Global F3-F11 & browser media keys work everywhere (Wallboard, Full-Screen Music, Calculator)
    const mkMap = {
      F3: 'search', BrowserSearch: 'search',
      F4: 'calc', LaunchApplication2: 'calc',
      F5: 'music', LaunchMusicPlayer: 'music',
      F6: 'prev', MediaTrackPrevious: 'prev',
      F7: 'toggle', MediaPlayPause: 'toggle',
      F8: 'next', MediaTrackNext: 'next',
      F9: 'duck', AudioVolumeMute: 'duck',
      F10: 'vol_down', AudioVolumeDown: 'vol_down',
      F11: 'vol_up', AudioVolumeUp: 'vol_up',
    };
    const mk = mkMap[ev.key];
    if (mk && !ev.ctrlKey && !ev.altKey && !ev.metaKey) {
      ev.preventDefault();
      if (window.__armoryMediaKey) window.__armoryMediaKey(mk);
      return;
    }
    const calcBg = document.getElementById('wbCalcBg');
    if (calcBg && !calcBg.hidden) return;
    if (ev.key === 'Escape' && muOpen) {
      if (muSuggestItems.length) { hideSuggest(); return; }
      if (muBrowseStack.length) { muBrowseStack.pop(); renderBrowseView(); return; }
      if (muSearchActive) { clearSearch(); return; }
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
  // Top-bar Browse Nav & Settings target switcher
  if (muNavBar) {
    muNavBar.querySelectorAll('[data-mu-nav]').forEach((b) => {
      b.addEventListener('click', () => setNavView(b.getAttribute('data-mu-nav') || 'discover'));
    });
  }
  if (muAllMoodsBtn) muAllMoodsBtn.addEventListener('click', () => setNavView('moods'));
  if (muAllChartsBtn) muAllChartsBtn.addEventListener('click', () => setNavView('charts'));
  const muAllForYouBtn = document.getElementById('muAllForYouBtn');
  if (muAllForYouBtn) muAllForYouBtn.addEventListener('click', () => setNavView('foryou'));
  muPanel.querySelectorAll('[data-mu-home]').forEach((b) => {
    b.addEventListener('click', () => setNavView('discover'));
  });
  if (muSearchBackBtn) muSearchBackBtn.addEventListener('click', clearSearch);
  if (muHdrMixBtn) muHdrMixBtn.addEventListener('click', triggerHeaderMix);
  if (muSetTarget) {
    muSetTarget.addEventListener('change', async () => {
      const tgt = muSetTarget.value || 'cube';
      resetAutoHide();
      if (muStatus) { muStatus.textContent = 'Switching'; muStatus.className = 'mu-st idle'; }
      const r = await apiReq('POST', '/target', { target: tgt }).catch((e) => ({ ok: false, data: { error: String(e) } }));
      if (!r.ok) {
        setErr(r.data.error || 'Could not switch target');
        fetchState(false);
      } else {
        setErr('');
        setMsg(muSetMsg, 'Output switched to ' + (tgt === 'cube' ? 'Fire TV Cube' : 'This PC') + '.');
        const isCube = tgt === 'cube';
        if (muShuffle) muShuffle.hidden = isCube;
        if (muDenonVol) muDenonVol.hidden = !isCube;
        if (muVolWrap) muVolWrap.hidden = isCube;
        if (muSkipAd) muSkipAd.hidden = true;
        if (muLaunchBtn) muLaunchBtn.textContent = isCube ? 'Launch YouTube' : 'Launch YT Music';
        fetchState(false);
        if (isCube) fetchDenonVol(true);
      }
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
      setTimeout(() => { fetchState(false); void fetchBrowseHome(true); }, 300);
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
  if (muDenonDuck) muDenonDuck.addEventListener('click', () => softDuckDenon(true));
  if (muDenonMute) muDenonMute.addEventListener('click', toggleDenonMute);
  if (muLoadMoreQ) {
    muLoadMoreQ.addEventListener('click', async () => {
      resetAutoHide();
      muLoadMoreQ.disabled = true;
      const oldTxt = muLoadMoreQ.textContent;
      muLoadMoreQ.textContent = 'Loading...';
      try {
        const r = await apiReq('POST', '/queue/more', { count: 25 }).catch((e) => ({ ok: false, data: { error: String(e) } }));
        if (!r.ok) {
          setErr(r.data.error || 'Could not load more tracks');
        } else {
          setErr('');
          if (typeof window.__wbShowToast === 'function') {
            window.__wbShowToast('+ Added ' + (r.data.added || 0) + ' tracks (' + (r.data.total || 0) + ' in queue)', false);
          }
          setTimeout(() => fetchState(false), 500);
        }
      } finally {
        muLoadMoreQ.disabled = false;
        muLoadMoreQ.textContent = oldTxt;
      }
    });
  }
  if (muSetOpenGym) {
    muSetOpenGym.addEventListener('change', () => saveSettingsPatch({ openGymMix: muSetOpenGym.value }, 'Open Gym music updated.'));
  }
  if (muSetAutoHide) {
    muSetAutoHide.addEventListener('change', () => saveSettingsPatch({ autoHideSec: Number(muSetAutoHide.value) }, 'Auto-hide timer saved.'));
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
    if (ev.key === 'Escape' && muSuggestItems.length) {
      ev.preventDefault();
      ev.stopPropagation();
      hideSuggest();
      return;
    }
    if (ev.key === 'ArrowDown' && muSuggestItems.length) {
      ev.preventDefault();
      muSugIdx = Math.min(muSuggestItems.length - 1, muSugIdx + 1);
      updateSuggestActive();
      return;
    }
    if (ev.key === 'ArrowUp' && muSuggestItems.length && muSugIdx >= 0) {
      ev.preventDefault();
      muSugIdx = Math.max(-1, muSugIdx - 1);
      updateSuggestActive();
      return;
    }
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
      if (muSuggestItems.length && muSugIdx >= 0 && muSuggestItems[muSugIdx]) {
        muSearchIn.value = muSuggestItems[muSugIdx];
        hideSuggest();
        doSearch();
        return;
      }
      hideSuggest();
      const curQ = (muSearchIn.value || '').trim();
      const sigQ = curQ + '|' + muSearchFilter;
      if (curQ && sigQ === muLastSearchQ && muSearchItems.length) {
        playOrQueueSearchItem(muKbIdx, ev.shiftKey ? 'next' : 'now');
      } else {
        doSearch();
      }
    }
  });
  muSearchIn.addEventListener('input', () => {
    markTyping();
    if (muSearchClear) {
      const wantHidden = !(muSearchIn.value || '').trim() && !muSearchItems.length;
      if (muSearchClear.hidden !== wantHidden) muSearchClear.hidden = wantHidden;
    }
    scheduleSuggest();
  });
  muSearchIn.addEventListener('blur', () => {
    setTimeout(hideSuggest, 180);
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

  // Standalone desktop/taskbar app mode (?music=1 or /music) & responsive split-screen sync
  window.addEventListener('resize', () => {
    const tq = document.getElementById('muTabQueue');
    if (isDesktopSplit()) {
      if (muActiveTab === 'queue') switchTab('search');
      else if (tq) tq.hidden = false;
    } else if (tq) {
      tq.hidden = muActiveTab !== 'queue';
    }
  });
  if (isMusicSolo) {
    document.body.classList.add('mu-solo');
    document.title = 'Armory Music';
    openMusic('search');
  } else if (!isLocalPreview && wbNpPill) {
    // Lightweight background check for the subtle main-Wallboard Now-Playing pill (when sidebar is closed)
    let bgNpInFlight = false;
    let bgNpTimer = null;
    const scheduleBgNp = (delayMs) => {
      if (bgNpTimer) clearTimeout(bgNpTimer);
      const isStandby = !lastState || lastState.mode === 'standby';
      const ms = delayMs != null ? delayMs : (isStandby ? 30000 : 10000);
      bgNpTimer = setTimeout(bgNpPoll, ms);
    };
    const bgNpPoll = async () => {
      bgNpTimer = null;
      if (bgNpInFlight) { scheduleBgNp(); return; }
      if (muOpen || !muShowNpSetting || document.hidden) { scheduleBgNp(); return; }
      if (wbReplay && !wbReplay.hidden) { wbNpPill.hidden = true; if (typeof window.__wbSyncDock === 'function') window.__wbSyncDock(); scheduleBgNp(); return; }
      bgNpInFlight = true;
      try {
        const r = await apiReq('GET', '/state');
        if (r.ok) {
          muState = r.data;
          updateWallboardNpPill(r.data);
        }
        await fetchDenonVol(false);
      } catch {} finally {
        bgNpInFlight = false;
        scheduleBgNp();
      }
    };
    scheduleBgNp(1500);
  }
})();
</script>
</body>
</html>`;
