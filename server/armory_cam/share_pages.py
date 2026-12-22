"""Standalone HTML renderers for Tailscale Funnel workout highlight shares and Rep Peek reels.

Extracted from ``armory_cam_server.py`` so share page markup can evolve independently
of the 24/7 DVR core. Re-exported at module level by ``armory_cam_server.py``.
"""

from __future__ import annotations

from datetime import datetime
import html
import json
import re
from typing import Any


def render_share_page_html(
    *,
    title: str,
    date_label: str = "",
    summary_meta: str = "",
    include_audio: bool = False,
    share_mode: str = "highlights",
    items: list[dict[str, Any]],
    public_url: str = "",
    expires_at_ms: int = 0,
    total_mb: float | None = None,
) -> str:
    """Render the self-contained mobile/desktop workout highlights HTML page."""
    groups: list[tuple[str, list[dict[str, Any]]]] = []
    by_ex: dict[str, list[dict[str, Any]]] = {}
    for row in items:
        key = str(row.get("exName") or "Lift")
        if key not in by_ex:
            by_ex[key] = []
            groups.append((key, by_ex[key]))
        by_ex[key].append(row)

    if total_mb is None:
        total_bytes = sum(int(r.get("bytes") or 0) for r in items)
        total_mb = round(total_bytes / (1024 * 1024), 2)

    nav_pills = "".join(
        f'<a class="pill" href="#ex-{gi}">{gi + 1:02d} · {html.escape(gname)}</a>'
        for gi, (gname, _) in enumerate(groups)
    )
    vid_attrs = 'controls playsinline preload="metadata"' + ("" if include_audio else " muted")
    sections_html: list[str] = []
    for gi, (gname, gitems) in enumerate(groups):
        cards: list[str] = []
        for it in gitems:
            poster_rel = str(it.get("posterRel") or "")
            poster_attr = f' poster="{html.escape(poster_rel)}"' if poster_rel else ""
            pr_lbl = str(it.get("prLabel") or "")
            rpe_lbl = str(it.get("rpe") or "")
            peek_lbl = str(it.get("peekLabel") or "")
            load_lbl = str(it.get("loadLabel") or "")
            meta_badges = "".join([
                f'<span class="tag pr">{html.escape(pr_lbl)}</span>' if pr_lbl else "",
                f'<span class="tag rpe">RPE {html.escape(rpe_lbl)}</span>' if rpe_lbl else "",
                f'<span class="tag peek">{html.escape(peek_lbl)}</span>' if peek_lbl else "",
                f'<span class="pill load">{html.escape(load_lbl)}</span>' if load_lbl else "",
            ])
            dur_sec = int(it.get("durSec") or 0)
            mb_val = float(it.get("mb") or 0.0)
            src_rel = str(it.get("srcRel") or "")
            sub_lbl = str(it.get("subLabel") or "")
            cards.append(
                f'<article class="clip-card">'
                f'<div class="clip-top">'
                f'<div><div class="set-lbl">{html.escape(sub_lbl)}</div></div>'
                f'<div class="badges">{meta_badges}</div>'
                f'</div>'
                f'<div class="vid-wrap"><video {vid_attrs}{poster_attr} src="{html.escape(src_rel)}"></video></div>'
                f'<div class="clip-foot">'
                f'<span class="clip-meta">{dur_sec}s · {mb_val:.1f} MB</span>'
                f'<div class="clip-spds" role="group" aria-label="Playback speed">'
                f'<button class="spd sm" type="button" data-rate="0.5">0.5×</button>'
                f'<button class="spd sm on" type="button" data-rate="1">1×</button>'
                f'<button class="spd sm" type="button" data-rate="2">2×</button>'
                f'</div>'
                f'<a class="dl-link" href="{html.escape(src_rel)}" download>↓ Clip</a>'
                f'</div>'
                f'</article>'
            )
        set_word = "set" if len(gitems) == 1 else "sets"
        sections_html.append(
            f'<section class="ex-group" id="ex-{gi}">'
            f'<header class="ex-h"><span class="num">{gi + 1:02d}</span>'
            f'<h2>{html.escape(gname)}</h2>'
            f'<span class="ex-cnt">{len(gitems)} {set_word}</span></header>'
            f'<div class="grid">{"".join(cards)}</div>'
            f'</section>'
        )

    if expires_at_ms > 0:
        exp_dt = datetime.fromtimestamp(expires_at_ms / 1000.0)
        exp_label = f"{exp_dt.strftime('%b')} {exp_dt.day}"
    else:
        exp_label = "7d"

    first_poster = next((r for r in items if r.get("posterRel")), None)
    og_img_tag = ""
    if first_poster and public_url:
        og_img_tag = (
            f'<meta property="og:image" content="{html.escape(public_url + str(first_poster["posterRel"]))}">\n'
            f'<meta name="twitter:card" content="summary_large_image">\n'
        )
        if first_poster.get("posterW") and first_poster.get("posterH"):
            og_img_tag += (
                f'<meta property="og:image:width" content="{int(first_poster["posterW"])}">\n'
                f'<meta property="og:image:height" content="{int(first_poster["posterH"])}">\n'
            )

    audio_badge = "Audio On" if include_audio else "Audio Off"
    og_desc = " · ".join(
        p for p in (date_label, summary_meta, f"{len(items)} Clips", audio_badge) if p
    )
    subtitle_parts = [
        p for p in (date_label, summary_meta, f"{len(items)} Clips", f"{total_mb:.1f} MB", audio_badge) if p
    ]
    is_peek = str(share_mode or "").strip().lower() == "peek"
    page_title = f"{title} — 3-Rep Peek" if is_peek else f"{title} — Highlights"
    eyebrow_txt = "Armory Fit · 3-Rep Peek" if is_peek else "Armory Fit · Workout Highlights"
    foot_brand = "Armory Fit 3-Rep Peek" if is_peek else "Armory Fit Highlights"
    og_url_tag = f'<meta property="og:url" content="{html.escape(public_url)}">\n' if public_url else ""

    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">\n'
        '<meta name="robots" content="noindex, nofollow">\n'
        '<meta property="og:type" content="website">\n'
        f'<meta property="og:title" content="{html.escape(page_title)}">\n'
        f'<meta property="og:description" content="{html.escape(og_desc)}">\n'
        f'{og_url_tag}'
        f"{og_img_tag}"
        f"<title>{html.escape(page_title)}</title>\n"
        "<style>\n"
        ":root{--bg:#070b11;--card:#0e1520;--card2:#131d2b;--line:#1e293b;--fg:#f1f5f9;--mut:#94a3b8;--acc:#38bdf8;}\n"
        "*{box-sizing:border-box}html{scroll-behavior:smooth}\n"
        "body{margin:0;background:var(--bg);color:var(--fg);font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;line-height:1.4;-webkit-font-smoothing:antialiased}\n"
        ".wrap{max-width:1040px;margin:0 auto;padding:18px 14px 48px}\n"
        ".hero{background:linear-gradient(135deg,#0f172a,#090e17);border:1px solid var(--line);border-radius:16px;padding:18px;margin-bottom:14px}\n"
        ".eyebrow{font-size:11px;font-weight:700;letter-spacing:.12em;text-transform:uppercase;color:var(--acc)}\n"
        "h1{margin:4px 0 6px;font-size:clamp(22px,4vw,30px);line-height:1.15}\n"
        ".sub{color:var(--mut);font-size:13px}\n"
        ".clip-spds{display:inline-flex;align-items:center;gap:2px;background:var(--card2);border:1px solid var(--line);border-radius:999px;padding:2px}\n"
        ".spd.sm{appearance:none;border:0;background:transparent;border-radius:999px;padding:3px 8px;font-size:11px;font-weight:700;color:var(--mut);cursor:pointer;-webkit-tap-highlight-color:transparent}\n"
        ".spd.sm.on{background:rgba(56,189,248,.16);color:var(--acc)}\n"
        ".nav-pills{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 18px}\n"
        ".pill{display:inline-flex;align-items:center;padding:5px 11px;border-radius:999px;border:1px solid var(--line);background:var(--card);color:var(--fg);text-decoration:none;font-size:12px;font-weight:600;white-space:nowrap}\n"
        ".pill:hover{border-color:var(--acc);color:var(--acc)}\n"
        ".pill.load{color:var(--acc);border-color:rgba(56,189,248,.35);background:rgba(56,189,248,.08)}\n"
        ".ex-group{margin-bottom:22px;scroll-margin-top:14px}\n"
        ".ex-h{display:flex;align-items:center;gap:10px;margin:0 0 10px}\n"
        ".num{display:inline-grid;place-items:center;width:28px;height:28px;border-radius:8px;background:rgba(56,189,248,.14);color:var(--acc);font-weight:800;font-size:12px;flex:0 0 auto}\n"
        ".ex-h h2{margin:0;font-size:18px;font-weight:800;flex:1;min-width:0}\n"
        ".ex-cnt{font-size:12px;color:var(--mut);font-weight:600}\n"
        ".grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:12px}\n"
        ".clip-card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px;display:flex;flex-direction:column;gap:10px}\n"
        ".clip-top{display:flex;align-items:center;justify-content:space-between;gap:8px}\n"
        ".set-lbl{font-size:14px;font-weight:700}\n"
        ".badges{display:flex;flex-wrap:wrap;align-items:center;gap:6px}\n"
        ".tag{font-size:11px;font-weight:700;padding:3px 8px;border-radius:999px;border:1px solid var(--line);color:var(--mut)}\n"
        ".tag.pr{color:#fbbf24;border-color:rgba(251,191,36,.35);background:rgba(251,191,36,.1)}\n"
        ".tag.peek{color:#7dd3fc;border-color:rgba(56,189,248,.32);background:rgba(56,189,248,.1)}\n"
        ".vid-wrap{background:#070b11;border-radius:10px;overflow:hidden;border:1px solid rgba(255,255,255,.06);aspect-ratio:4/5;display:flex;align-items:center;justify-content:center;max-height:76dvh;width:100%}\n"
        "video{display:block;width:100%;height:100%;object-fit:contain;background:#070b11}\n"
        "@media (min-width:720px){.vid-wrap{max-height:540px}}\n"
        ".clip-foot{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;font-size:12px;color:var(--mut)}\n"
        ".clip-meta{white-space:nowrap}\n"
        ".dl-link{color:var(--acc);text-decoration:none;font-weight:600;white-space:nowrap}\n"
        ".foot{margin-top:24px;text-align:center;color:var(--mut);font-size:12px}\n"
        "</style>\n</head>\n<body>\n<main class=\"wrap\">\n"
        '<header class="hero">'
        f'<div class="eyebrow">{eyebrow_txt}</div>'
        f'<h1>{html.escape(title)}</h1>'
        f'<div class="sub">{html.escape(" · ".join(subtitle_parts))}</div>'
        '</header>\n'
        f'<nav class="nav-pills" aria-label="Jump to exercise">{nav_pills}</nav>\n'
        f'{"".join(sections_html)}\n'
        f'<footer class="foot">Auto-expires {html.escape(exp_label)} · {foot_brand}</footer>\n'
        "</main>\n<script>\n"
        "(() => {\n"
        "  let rate = 1;\n"
        "  const vids = () => [...document.querySelectorAll('video')];\n"
        "  const rateBtns = () => [...document.querySelectorAll('.spd[data-rate]')];\n"
        "  const applyRate = (v) => {\n"
        "    v.defaultPlaybackRate = rate;\n"
        "    if (v.playbackRate !== rate) v.playbackRate = rate;\n"
        "  };\n"
        "  const setRate = (nextRate) => {\n"
        "    rate = Number(nextRate) || 1;\n"
        "    rateBtns().forEach((b) => b.classList.toggle('on', Number(b.dataset.rate) === rate));\n"
        "    vids().forEach(applyRate);\n"
        "  };\n"
        "  document.addEventListener('click', (e) => {\n"
        "    const btn = e.target.closest('.spd[data-rate]');\n"
        "    if (!btn) return;\n"
        "    setRate(btn.dataset.rate);\n"
        "  });\n"
        "  vids().forEach((v) => {\n"
        "    v.addEventListener('loadedmetadata', () => applyRate(v));\n"
        "    v.addEventListener('play', () => {\n"
        "      applyRate(v);\n"
        "      vids().forEach((o) => { if (o !== v && !o.paused) o.pause(); });\n"
        "    });\n"
        "    v.addEventListener('playing', () => applyRate(v));\n"
        "  });\n"
        "})();\n"
        "</script>\n</body>\n</html>\n"
    )


def render_peek_reel_html(
    *,
    title: str,
    date_label: str = "",
    summary_meta: str = "",
    include_audio: bool = False,
    reel_rel: str,
    poster_rel: str = "",
    poster_w: int = 0,
    poster_h: int = 0,
    total_dur_sec: float = 0.0,
    total_mb: float = 0.0,
    segments: list[dict[str, Any]],
    workout_rows: list[dict[str, Any]] | None = None,
    pr_count: int = 0,
    peek_rep_count: int = 3,
    public_url: str = "",
    expires_at_ms: int = 0,
) -> str:
    """Render a zero-scroll, fast-streaming rep-peek reel + live-synced workout breakdown."""
    if expires_at_ms > 0:
        exp_dt = datetime.fromtimestamp(expires_at_ms / 1000.0)
        exp_label = f"{exp_dt.strftime('%b')} {exp_dt.day}"
    else:
        exp_label = "7d"

    rep_cnt = max(1, min(6, int(peek_rep_count or 3)))
    peek_badge = f"{rep_cnt}-Rep Peek"
    n_segs = max(1, len(segments))
    lift_word = "Lift" if n_segs == 1 else "Lifts"
    short_date = re.sub(r",\s*\d{4}$", "", str(date_label or "").strip())
    if summary_meta:
        sub_parts = [p for p in (short_date, summary_meta) if p]
    else:
        sub_parts = [p for p in (short_date, f"{n_segs} {lift_word}", f"{int(round(total_dur_sec))}s") if p]
    audio_badge = "Audio On" if include_audio else "Audio Off"
    og_desc = " · ".join(p for p in (date_label, summary_meta, f"{n_segs} {lift_word.lower()}", peek_badge, audio_badge) if p)
    page_title = f"{title} — {peek_badge}"

    og_img_tag = ""
    if poster_rel and public_url:
        og_img_tag = (
            f'<meta property="og:image" content="{html.escape(public_url + poster_rel)}">\n'
            '<meta name="twitter:card" content="summary_large_image">\n'
        )
        if poster_w > 0 and poster_h > 0:
            og_img_tag += (
                f'<meta property="og:image:width" content="{int(poster_w)}">\n'
                f'<meta property="og:image:height" content="{int(poster_h)}">\n'
            )
    og_url_tag = f'<meta property="og:url" content="{html.escape(public_url)}">\n' if public_url else ""
    poster_attr = f' poster="{html.escape(poster_rel)}"' if poster_rel else ""

    seg_bars = []
    seg_by_name: dict[str, int] = {}
    for k, seg in enumerate(segments):
        span = max(0.5, float(seg.get("endSec") or 0) - float(seg.get("startSec") or 0))
        ex_n = str(seg.get("exName") or f"Lift {k + 1}")
        key_n = ex_n.strip().lower()
        if key_n and key_n not in seg_by_name:
            seg_by_name[key_n] = k
        seg_bars.append(
            f'<button class="sbar" type="button" data-seg="{k}" style="flex:{span:.2f}" aria-label="{html.escape(ex_n)}">'
            '<span class="sfill"></span></button>'
        )

    rows_src = list(workout_rows) if workout_rows else []
    if not rows_src:
        seen_ex: set[str] = set()
        for seg in segments:
            ex_n = str(seg.get("exName") or "Lift").strip()
            k_n = ex_n.lower()
            if k_n in seen_ex:
                continue
            seen_ex.add(k_n)
            rows_src.append({
                "exName": ex_n,
                "summary": str(seg.get("loadLabel") or ""),
                "prLabel": str(seg.get("prLabel") or ""),
            })

    wo_rows_html: list[str] = []
    for ri, rw in enumerate(rows_src):
        r_name = str(rw.get("exName") or "Lift").strip() or "Lift"
        r_sum = str(rw.get("summary") or "").strip()
        r_pr = str(rw.get("prLabel") or "").strip()
        seg_idx = seg_by_name.get(r_name.lower(), -1)
        seg_attr = f' data-seg="{seg_idx}"' if seg_idx >= 0 else ""
        cls = "wo-row linked" if seg_idx >= 0 else "wo-row unfilmed"
        if seg_idx == 0:
            cls += " active"
        pr_html = f'<span class="wo-pr">★ {html.escape(r_pr)}</span>' if r_pr else ""
        wo_rows_html.append(
            f'<div class="{cls}"{seg_attr}>'
            f'<span class="wo-num">{ri + 1:02d}</span>'
            f'<span class="wo-name">{html.escape(r_name)}{pr_html}</span>'
            f'<span class="wo-sum">{html.escape(r_sum)}</span>'
            '</div>'
        )

    eff_pr_cnt = int(pr_count) if pr_count > 0 else sum(1 for r in rows_src if r.get("prLabel"))
    pr_hdr_html = f'<span class="wo-prs">★ {eff_pr_cnt} PR{"s" if eff_pr_cnt != 1 else ""}</span>' if eff_pr_cnt > 0 else ""

    first = segments[0] if segments else {}
    segs_json = json.dumps(segments, ensure_ascii=False).replace("</", "<\\/")
    dur_int = max(1, int(round(total_dur_sec)))
    dur_fmt = f"{dur_int // 60}:{dur_int % 60:02d}"
    right_ctrl = (
        f'<button class="ctl" id="muteBtn" type="button" title="Auto-expires {html.escape(exp_label)}">🔇 Sound</button>'
        if include_audio
        else f'<span class="loop-pill" title="Auto-expires {html.escape(exp_label)}">∞ Loop · {total_mb:.1f} MB</span>'
    )

    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">\n'
        '<meta name="robots" content="noindex, nofollow">\n'
        '<meta property="og:type" content="website">\n'
        f'<meta property="og:title" content="{html.escape(page_title)}">\n'
        f'<meta property="og:description" content="{html.escape(og_desc)}">\n'
        f"{og_url_tag}{og_img_tag}"
        f"<title>{html.escape(page_title)}</title>\n"
        "<style>\n"
        ":root{--bg:#04070c;--card:#0b121c;--card2:#131d2b;--line:rgba(255,255,255,.09);--fg:#f8fafc;--mut:#94a3b8;--acc:#38bdf8;--gold:#fbbf24;}\n"
        "*{box-sizing:border-box}\n"
        "html,body{height:100dvh;overflow:hidden;margin:0;background:var(--bg);color:var(--fg);font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;-webkit-font-smoothing:antialiased;user-select:none}\n"
        "body{background:radial-gradient(ellipse 85% 36% at 50% 0%,rgba(30,155,255,.16),transparent 70%),var(--bg)}\n"
        ".shell{height:100dvh;max-width:520px;margin:0 auto;display:flex;flex-direction:column;padding:max(8px,env(safe-area-inset-top)) 12px max(8px,env(safe-area-inset-bottom));gap:7px}\n"
        ".hd{flex:none;display:flex;align-items:center;justify-content:space-between;gap:10px;padding:0 2px}\n"
        ".hd-l{min-width:0}\n"
        ".eyebrow{font-size:10.5px;font-weight:900;letter-spacing:.14em;text-transform:uppercase;color:#fff}\n"
        ".eyebrow b{color:var(--acc);font-weight:900}\n"
        ".eyebrow span{color:var(--mut);font-weight:700}\n"
        "h1{margin:1px 0 0;font-size:clamp(22px,6.2vw,28px);font-weight:900;letter-spacing:-.03em;line-height:1.06;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}\n"
        ".sub{margin-top:2px;font-size:12px;font-weight:600;color:var(--mut);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}\n"
        ".dl-btn{flex:none;display:inline-flex;align-items:center;gap:4px;padding:6px 12px;border-radius:999px;background:rgba(19,29,43,.92);border:1px solid rgba(56,189,248,.28);color:var(--acc);text-decoration:none;font-size:12px;font-weight:700}\n"
        ".stage{position:relative;flex:1 1 auto;min-height:170px;border-radius:16px;overflow:hidden;background:#000;border:1px solid var(--line);box-shadow:0 12px 32px rgba(0,0,0,.5);display:flex;align-items:center;justify-content:center}\n"
        "#reel{width:100%;height:100%;object-fit:contain;object-position:center center;display:block;background:#000;cursor:pointer}\n"
        ".story-bar{position:absolute;top:0;left:0;right:0;z-index:4;display:flex;gap:5px;padding:9px 11px 16px;background:linear-gradient(180deg,rgba(4,7,12,.78),rgba(4,7,12,0))}\n"
        ".sbar{appearance:none;border:0;padding:4px 0;background:transparent;cursor:pointer;-webkit-tap-highlight-color:transparent;display:flex;align-items:center;position:relative;height:14px}\n"
        ".sbar .sfill{position:relative;display:block;width:100%;height:3.5px;border-radius:999px;background:rgba(255,255,255,.26);overflow:hidden}\n"
        ".sbar .sfill::after{content:'';position:absolute;inset:0;width:var(--p,0%);background:var(--acc);border-radius:999px;box-shadow:0 0 8px rgba(56,189,248,.55);transition:none}\n"
        ".ov{position:absolute;top:24px;left:10px;right:10px;z-index:3;pointer-events:none;display:flex;align-items:center;justify-content:flex-start;opacity:0;transform:translateY(-4px);transition:opacity .38s ease,transform .38s cubic-bezier(.2,.8,.2,1)}\n"
        ".ov.show{opacity:1;transform:translateY(0)}\n"
        ".ov-pill{display:inline-flex;align-items:center;gap:7px;max-width:100%;padding:5px 11px;border-radius:999px;background:rgba(6,10,17,.74);backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px);border:1px solid rgba(56,189,248,.28);box-shadow:0 4px 14px rgba(0,0,0,.4)}\n"
        ".ov-idx{font-size:11px;font-weight:900;letter-spacing:.06em;color:var(--acc);flex:none}\n"
        ".ov-name{font-size:13px;font-weight:800;color:#fff;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}\n"
        ".ov-peek{font-size:11.5px;font-weight:700;color:var(--mut);flex:none;white-space:nowrap}\n"
        ".pause-ind{position:absolute;z-index:4;width:54px;height:54px;border-radius:999px;background:rgba(4,7,12,.72);border:1px solid rgba(255,255,255,.22);display:grid;place-items:center;font-size:20px;color:#fff;pointer-events:none;opacity:0;transform:scale(.88);transition:opacity .18s ease,transform .18s ease}\n"
        ".pause-ind.show{opacity:1;transform:scale(1)}\n"
        ".buf-spin{position:absolute;z-index:4;width:44px;height:44px;border-radius:999px;background:rgba(4,7,12,.68);border:2.5px solid rgba(255,255,255,.16);border-top-color:var(--acc);pointer-events:none;opacity:0;transition:opacity .18s ease;animation:bufspin .75s linear infinite}\n"
        ".buf-spin.show{opacity:1}\n"
        "@keyframes bufspin{to{transform:rotate(360deg)}}\n"
        ".wo-card{flex:none;background:var(--card);border:1px solid var(--line);border-radius:14px;overflow:hidden}\n"
        ".wo-head{display:flex;align-items:center;justify-content:space-between;padding:7px 11px 5px;border-bottom:1px solid rgba(255,255,255,.06);font-size:10.5px;font-weight:800;letter-spacing:.12em;text-transform:uppercase;color:var(--mut)}\n"
        ".wo-prs{color:var(--gold);letter-spacing:.04em}\n"
        ".wo-list{max-height:28dvh;overflow-y:auto}\n"
        ".wo-row{display:flex;align-items:center;gap:8px;padding:7px 11px;border-top:1px solid rgba(255,255,255,.05);border-left:3px solid transparent;transition:background .2s ease,border-color .2s ease}\n"
        ".wo-row:first-child{border-top:0}\n"
        ".wo-row.linked{cursor:pointer;-webkit-tap-highlight-color:transparent}\n"
        ".wo-row.unfilmed{opacity:.55}\n"
        ".wo-row.active{background:rgba(56,189,248,.11);border-left-color:var(--acc)}\n"
        ".wo-num{font-size:11px;font-weight:800;color:var(--mut);width:18px;flex:none;font-variant-numeric:tabular-nums}\n"
        ".wo-row.active .wo-num{color:var(--acc)}\n"
        ".wo-name{flex:1;min-width:0;font-size:13.5px;font-weight:800;color:var(--fg);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}\n"
        ".wo-pr{display:inline-block;margin-left:6px;padding:1px 6px;border-radius:999px;font-size:10px;font-weight:800;color:var(--gold);background:rgba(251,191,36,.14);border:1px solid rgba(251,191,36,.35);vertical-align:1px}\n"
        ".wo-sum{flex:none;font-size:13px;font-weight:800;color:var(--acc);letter-spacing:-.01em;white-space:nowrap;font-variant-numeric:tabular-nums}\n"
        ".bar{flex:none;display:flex;align-items:center;justify-content:space-between;gap:6px;padding:0 2px}\n"
        ".bar-l{display:flex;align-items:center;gap:8px}\n"
        ".ctl{appearance:none;border:1px solid var(--line);background:var(--card2);color:var(--fg);border-radius:999px;padding:6px 11px;font-size:12px;font-weight:700;cursor:pointer;-webkit-tap-highlight-color:transparent}\n"
        ".ctl#playBtn{width:32px;height:32px;padding:0;display:grid;place-items:center;font-size:11px}\n"
        ".ctl.on{border-color:rgba(56,189,248,.48);color:var(--acc);background:rgba(56,189,248,.16)}\n"
        ".time{font-size:12px;font-weight:600;color:var(--mut);font-variant-numeric:tabular-nums;white-space:nowrap}\n"
        ".spds{display:inline-flex;align-items:center;gap:2px;background:var(--card2);border:1px solid var(--line);border-radius:999px;padding:2px}\n"
        ".spd{appearance:none;border:0;background:transparent;border-radius:999px;padding:4px 8px;font-size:11.5px;font-weight:700;color:var(--mut);cursor:pointer;-webkit-tap-highlight-color:transparent}\n"
        ".spd.on{background:rgba(56,189,248,.2);color:var(--acc)}\n"
        ".loop-pill{font-size:11.5px;color:var(--mut);font-weight:700;white-space:nowrap}\n"
        "@media (max-height:680px){.shell{padding:6px 10px;gap:5px}h1{font-size:21px}.wo-row{padding:5.5px 10px}.wo-name{font-size:12.5px}.wo-sum{font-size:12px}.wo-list{max-height:26dvh}}\n"
        "</style>\n</head>\n<body>\n<main class=\"shell\">\n"
        '<header class="hd">'
        '<div class="hd-l">'
        f'<div class="eyebrow">ARMORY <b>FIT</b> <span>· {rep_cnt}-REP PEEK</span></div>'
        f'<h1>{html.escape(title)}</h1>'
        f'<div class="sub">{html.escape(" · ".join(sub_parts))}</div>'
        "</div>"
        f'<a class="dl-btn" href="{html.escape(reel_rel)}" download>↓ MP4</a>'
        "</header>\n"
        '<section class="stage">\n'
        f'<div class="story-bar" id="storyBar">{"".join(seg_bars)}</div>\n'
        f'<video id="reel" muted loop playsinline preload="auto"{poster_attr} src="{html.escape(reel_rel)}"></video>\n'
        '<div class="ov show" id="ovCard">\n'
        '  <div class="ov-pill">\n'
        f'    <span class="ov-idx" id="ovIdx">01 / {n_segs:02d}</span>\n'
        f'    <span class="ov-name" id="ovName">{html.escape(str(first.get("exName") or "Lift"))}</span>\n'
        '    <span class="ov-peek" id="ovPeek"></span>\n'
        '  </div>\n'
        "</div>\n"
        '<div class="pause-ind" id="pauseInd">▶</div>\n'
        '<div class="buf-spin" id="bufSpin" aria-hidden="true"></div>\n'
        "</section>\n"
        '<section class="wo-card" aria-label="Workout breakdown">\n'
        f'  <div class="wo-head"><span>Workout</span>{pr_hdr_html}</div>\n'
        f'  <div class="wo-list" id="woList">{"".join(wo_rows_html)}</div>\n'
        '</section>\n'
        '<footer class="bar">\n'
        f'  <div class="bar-l"><button class="ctl" id="playBtn" type="button" aria-label="Play or pause">❚❚</button><span class="time" id="timeTxt">0:00 / {dur_fmt}</span></div>\n'
        '  <div class="spds" role="group" aria-label="Playback speed">'
        '<button class="spd" type="button" data-rate="0.5">0.5×</button>'
        '<button class="spd on" type="button" data-rate="1">1×</button>'
        '<button class="spd" type="button" data-rate="2">2×</button>'
        "</div>\n"
        f"  {right_ctrl}\n"
        "</footer>\n"
        "</main>\n<script>\n"
        "(() => {\n"
        f"  const SEGS = {segs_json};\n"
        f"  const TOT = {max(0.5, float(total_dur_sec)):.3f};\n"
        "  const v = document.getElementById('reel');\n"
        "  const ov = document.getElementById('ovCard');\n"
        "  const ovIdx = document.getElementById('ovIdx');\n"
        "  const ovName = document.getElementById('ovName');\n"
        "  const ovPeek = document.getElementById('ovPeek');\n"
        "  const bars = [...document.querySelectorAll('.sbar')];\n"
        "  const fills = bars.map((b) => b.querySelector('.sfill'));\n"
        "  const woRows = [...document.querySelectorAll('.wo-row')];\n"
        "  const playBtn = document.getElementById('playBtn');\n"
        "  const pauseInd = document.getElementById('pauseInd');\n"
        "  const bufSpin = document.getElementById('bufSpin');\n"
        "  const timeTxt = document.getElementById('timeTxt');\n"
        "  const muteBtn = document.getElementById('muteBtn');\n"
        "  let rate = 1;\n"
        "  let lastSeg = -1;\n"
        "  let lastSecStr = '';\n"
        "  let indTimer = null;\n"
        "  let userInteracted = false;\n"
        "  let gateDone = false;\n"
        "  let spinDelayT = null;\n"
        "  let maxWaitT = null;\n"
        "  let bufIv = null;\n"
        "  const cancelGate = () => {\n"
        "    if (gateDone) return;\n"
        "    gateDone = true;\n"
        "    if (spinDelayT) { clearTimeout(spinDelayT); spinDelayT = null; }\n"
        "    if (maxWaitT) { clearTimeout(maxWaitT); maxWaitT = null; }\n"
        "    if (bufIv) { clearInterval(bufIv); bufIv = null; }\n"
        "    if (bufSpin) bufSpin.classList.remove('show');\n"
        "  };\n"
        "  const fmtT = (sec) => { const s = Math.max(0, Math.floor(sec || 0)); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); };\n"
        "  const cleanPeek = (pk) => String(pk || '').replace(/\\s+of\\s+\\d+$/i, '').trim();\n"
        "  const paintSeg = (idx) => {\n"
        "    if (idx === lastSeg || !SEGS[idx]) return;\n"
        "    lastSeg = idx;\n"
        "    const s = SEGS[idx];\n"
        "    ovIdx.textContent = String(idx + 1).padStart(2, '0') + ' / ' + String(SEGS.length).padStart(2, '0');\n"
        "    ovName.textContent = s.exName || 'Lift';\n"
        "    const pk = cleanPeek(s.peekLabel);\n"
        "    ovPeek.textContent = pk ? '· ' + pk : '';\n"
        "    woRows.forEach((row) => {\n"
        "      const hit = Number(row.dataset.seg) === idx;\n"
        "      row.classList.toggle('active', hit);\n"
        "      if (hit) row.scrollIntoView({ block: 'nearest' });\n"
        "    });\n"
        "  };\n"
        "  const flashInd = (sym) => {\n"
        "    pauseInd.textContent = sym;\n"
        "    pauseInd.classList.add('show');\n"
        "    clearTimeout(indTimer);\n"
        "    indTimer = setTimeout(() => pauseInd.classList.remove('show'), 480);\n"
        "  };\n"
        "  const syncPlayBtn = () => { playBtn.textContent = v.paused ? '▶' : '❚❚'; };\n"
        "  const tick = () => {\n"
        "    const dur = (Number.isFinite(v.duration) && v.duration > 0.2) ? v.duration : TOT;\n"
        "    const t = v.currentTime || 0;\n"
        "    const nextStr = fmtT(t) + ' / ' + fmtT(dur);\n"
        "    if (nextStr !== lastSecStr) { lastSecStr = nextStr; timeTxt.textContent = nextStr; }\n"
        "    let idx = SEGS.length - 1;\n"
        "    for (let i = 0; i < SEGS.length; i++) {\n"
        "      if (t < SEGS[i].endSec || i === SEGS.length - 1) { idx = i; break; }\n"
        "    }\n"
        "    paintSeg(idx);\n"
        "    const seg = SEGS[idx] || { startSec: 0, endSec: dur };\n"
        "    const lo = seg.startSec + (idx === 0 ? 0.26 : 0.38);\n"
        "    const hi = seg.endSec - (idx === SEGS.length - 1 ? 0.40 : 0.42);\n"
        "    ov.classList.toggle('show', (hi <= lo) ? true : (t >= lo && t <= hi));\n"
        "    for (let i = 0; i < fills.length; i++) {\n"
        "      const s = SEGS[i];\n"
        "      const span = Math.max(0.25, s.endSec - s.startSec);\n"
        "      const pct = i < idx ? 100 : i > idx ? 0 : Math.max(0, Math.min(100, ((t - s.startSec) / span) * 100));\n"
        "      fills[i].style.setProperty('--p', pct.toFixed(1) + '%');\n"
        "    }\n"
        "    requestAnimationFrame(tick);\n"
        "  };\n"
        "  paintSeg(0);\n"
        "  const applyRate = () => { v.defaultPlaybackRate = rate; if (v.playbackRate !== rate) v.playbackRate = rate; };\n"
        "  document.querySelectorAll('.spd[data-rate]').forEach((b) => {\n"
        "    b.addEventListener('click', () => {\n"
        "      rate = Number(b.dataset.rate) || 1;\n"
        "      document.querySelectorAll('.spd[data-rate]').forEach((x) => x.classList.toggle('on', x === b));\n"
        "      applyRate();\n"
        "    });\n"
        "  });\n"
        "  const jumpToSeg = (k) => {\n"
        "    const s = SEGS[k];\n"
        "    if (!s) return;\n"
        "    userInteracted = true;\n"
        "    cancelGate();\n"
        "    v.currentTime = s.startSec + (k === 0 ? 0.30 : 0.42);\n"
        "    if (v.paused) void v.play().catch(() => {});\n"
        "  };\n"
        "  bars.forEach((b, k) => b.addEventListener('click', () => jumpToSeg(k)));\n"
        "  woRows.forEach((r) => {\n"
        "    if (r.dataset.seg != null) r.addEventListener('click', () => jumpToSeg(Number(r.dataset.seg)));\n"
        "  });\n"
        "  const togglePlay = () => {\n"
        "    userInteracted = true;\n"
        "    cancelGate();\n"
        "    if (v.paused) { void v.play().catch(() => {}); flashInd('▶'); }\n"
        "    else { v.pause(); flashInd('❚❚'); }\n"
        "  };\n"
        "  v.addEventListener('click', togglePlay);\n"
        "  playBtn.addEventListener('click', togglePlay);\n"
        "  v.addEventListener('play', () => { applyRate(); syncPlayBtn(); });\n"
        "  v.addEventListener('pause', () => { if (gateDone && bufSpin) bufSpin.classList.remove('show'); syncPlayBtn(); });\n"
        "  v.addEventListener('loadedmetadata', applyRate);\n"
        "  if (muteBtn) {\n"
        "    muteBtn.addEventListener('click', () => {\n"
        "      v.muted = !v.muted;\n"
        "      muteBtn.classList.toggle('on', !v.muted);\n"
        "      muteBtn.textContent = v.muted ? '🔇 Sound' : '🔊 On';\n"
        "    });\n"
        "  }\n"
        "  const TARGET_BUF_SEC = Math.min(4.0, Math.max(1.5, TOT * 0.35));\n"
        "  const bufferedAhead = () => {\n"
        "    try {\n"
        "      const t = v.currentTime || 0;\n"
        "      const b = v.buffered;\n"
        "      for (let i = 0; i < b.length; i++) {\n"
        "        if (t >= b.start(i) - 0.15 && t <= b.end(i) + 0.1) return Math.max(0, b.end(i) - t);\n"
        "      }\n"
        "    } catch {}\n"
        "    return 0;\n"
        "  };\n"
        "  const startPlayback = () => {\n"
        "    if (gateDone) return;\n"
        "    cancelGate();\n"
        "    if (!userInteracted) void v.play().catch(() => syncPlayBtn());\n"
        "  };\n"
        "  const checkBuf = () => {\n"
        "    if (gateDone || userInteracted) return;\n"
        "    if (v.readyState >= 4 || bufferedAhead() >= TARGET_BUF_SEC) startPlayback();\n"
        "  };\n"
        "  spinDelayT = setTimeout(() => {\n"
        "    if (!gateDone && !userInteracted && v.paused && bufSpin) bufSpin.classList.add('show');\n"
        "  }, 280);\n"
        "  maxWaitT = setTimeout(startPlayback, 2500);\n"
        "  bufIv = setInterval(checkBuf, 150);\n"
        "  ['progress', 'canplaythrough', 'loadeddata'].forEach((ev) => v.addEventListener(ev, checkBuf));\n"
        "  v.addEventListener('waiting', () => { if (!v.paused && bufSpin) bufSpin.classList.add('show'); });\n"
        "  v.addEventListener('playing', () => { if (bufSpin) bufSpin.classList.remove('show'); });\n"
        "  v.addEventListener('canplay', () => {\n"
        "    if (!gateDone) checkBuf();\n"
        "    else if (!v.paused && bufSpin) bufSpin.classList.remove('show');\n"
        "  });\n"
        "  syncPlayBtn();\n"
        "  checkBuf();\n"
        "  requestAnimationFrame(tick);\n"
        "})();\n"
        "</script>\n</body>\n</html>\n"
    )
