"""Render studio-grade 1080p audio-reactive 3-screen walk-in videos for The Armory.

Downloads (if needed) and trims real audio stems at musical bar boundaries,
computes 30 fps 32-band FFT + sub-bass/snare envelopes, and pipes razor-sharp
1920x1080 H.264 Main L4.0 (`-bf 0`) + 48 kHz AAC MP4s directly into
`S:\\ArmoryCam\\shows\\sources\\`.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
import subprocess
import threading
import wave

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont


FFMPEG_BIN = Path(r"C:\Users\davef\Tools\ffmpeg\bin\ffmpeg.exe")
SOURCES_DIR = Path(r"S:\ArmoryCam\shows\sources")
AUDIO_CACHE_DIR = SOURCES_DIR / "_audio_cache"

WIDTH = 1920
HEIGHT = 1080
FPS = 30
HALF_W = 480
HALF_H = 270
SR = 48_000

FONT_SANS_BOLD = Path(r"C:\Windows\Fonts\bahnschrift.ttf")
FONT_SERIF_BOLD = Path(r"C:\Windows\Fonts\georgiab.ttf")
FONT_UI_SEMI = Path(r"C:\Windows\Fonts\seguisb.ttf")


@dataclass(frozen=True)
class ThemeSpec:
    id: str
    out_filename: str
    raw_audio_name: str
    youtube_url: str
    start_sec: float
    end_sec: float | None
    fade_out_sec: float
    eyebrow: str
    headline: str
    footer: str
    bg_deep_bgr: tuple[int, int, int]
    bg_mid_bgr: tuple[int, int, int]
    primary_bgr: tuple[int, int, int]
    secondary_bgr: tuple[int, int, int]
    accent_bgr: tuple[int, int, int]
    headline_rgb: tuple[int, int, int]
    glow_rgb: tuple[int, int, int]
    style: str
    bpm: float
    use_serif: bool = False
    drop_sec: float = 5.0
    drum_teaser_sec: float = 0.0


THEMES: list[ThemeSpec] = [
    ThemeSpec(
        id="jenna",
        out_filename="jenna_walkin_video.mp4",
        raw_audio_name="jenna_raw.wav",
        youtube_url="https://www.youtube.com/watch?v=aOt4xRE05wQ",
        start_sec=0.15,
        end_sec=29.15,
        fade_out_sec=2.2,
        eyebrow="H E A D L I N I N G   T O N I G H T",
        headline="JENNA",
        footer="L I V E   A T   T H E   A R M O R Y",
        bg_deep_bgr=(10, 6, 12),          # obsidian black
        bg_mid_bgr=(44, 16, 52),          # deep ultraviolet plum
        primary_bgr=(92, 198, 246),       # liquid champagne gold (BGR)
        secondary_bgr=(195, 58, 215),     # ultraviolet / hot magenta (BGR)
        accent_bgr=(215, 244, 255),       # warm champagne glint
        headline_rgb=(255, 248, 228),     # champagne pearl
        glow_rgb=(242, 198, 104),         # liquid champagne gold (RGB)
        style="sphere_concert",
        bpm=125.0,
        use_serif=True,
        drop_sec=13.67,
    ),
    ThemeSpec(
        id="avenleigh",
        out_filename="avenleigh_walkin_video.mp4",
        raw_audio_name="avenleigh_raw.wav",
        youtube_url="https://www.youtube.com/shorts/ET3HB1xzx14",
        start_sec=26.00,
        end_sec=44.72,
        fade_out_sec=1.8,
        eyebrow="L I V E   O N   T H E   V I P   S T A G E",
        headline="AVENLEIGH",
        footer="T H E   A R M O R Y",
        bg_deep_bgr=(44, 8, 34),
        bg_mid_bgr=(125, 22, 118),
        primary_bgr=(165, 45, 255),
        secondary_bgr=(235, 175, 255),
        accent_bgr=(255, 245, 255),
        headline_rgb=(255, 246, 252),
        glow_rgb=(255, 75, 185),
        style="pink_pop",
        bpm=130.0,
        drop_sec=7.34,
    ),
    ThemeSpec(
        id="jared_mark_prism",
        out_filename="jared_mark_prism_video.mp4",
        raw_audio_name="whitney_raw.wav",
        youtube_url="https://www.youtube.com/watch?v=id2-K3daNRQ",
        start_sec=62.55,
        end_sec=98.70,
        fade_out_sec=2.2,
        eyebrow="G U E S T S   O F   H O N O R",
        headline="JARED & MARK",
        footer="L I V E   A T   T H E   A R M O R Y",
        bg_deep_bgr=(24, 14, 10),
        bg_mid_bgr=(64, 40, 28),
        primary_bgr=(255, 238, 210),
        secondary_bgr=(255, 170, 125),
        accent_bgr=(255, 255, 255),
        headline_rgb=(248, 252, 255),
        glow_rgb=(170, 225, 255),
        style="prism",
        bpm=119.0,
        drop_sec=8.00,
        drum_teaser_sec=6.74,
    ),
    ThemeSpec(
        id="jared_mark_vip",
        out_filename="jared_mark_vip_video.mp4",
        raw_audio_name="whitney_raw.wav",
        youtube_url="https://www.youtube.com/watch?v=id2-K3daNRQ",
        start_sec=62.55,
        end_sec=98.70,
        fade_out_sec=2.2,
        eyebrow="T H E   V I P s   H A V E   A R R I V E D",
        headline="JARED & MARK",
        footer="L I V E   A T   T H E   A R M O R Y",
        bg_deep_bgr=(36, 16, 8),
        bg_mid_bgr=(72, 42, 18),
        primary_bgr=(60, 195, 255),
        secondary_bgr=(195, 235, 255),
        accent_bgr=(230, 250, 255),
        headline_rgb=(255, 245, 215),
        glow_rgb=(255, 195, 75),
        style="velvet_gold",
        bpm=119.0,
        use_serif=True,
        drop_sec=8.00,
        drum_teaser_sec=6.74,
    ),
    ThemeSpec(
        id="welcome_armory",
        out_filename="welcome_armory_video.mp4",
        raw_audio_name="pr_simply_the_best.wav",
        youtube_url="",
        start_sec=0.0,
        end_sec=None,
        fade_out_sec=2.4,
        eyebrow="W E L C O M E   T O",
        headline="THE ARMORY",
        footer="S I M P L Y   T H E   B E S T",
        bg_deep_bgr=(14, 14, 22),
        bg_mid_bgr=(24, 52, 92),
        primary_bgr=(45, 195, 255),
        secondary_bgr=(35, 115, 255),
        accent_bgr=(230, 248, 255),
        headline_rgb=(255, 248, 228),
        glow_rgb=(255, 190, 55),
        style="armory_storm",
        bpm=104.0,
        use_serif=False,
        drop_sec=8.00,
    ),
]


def _no_window_kwargs() -> dict:
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


def ensure_raw_audio(theme: ThemeSpec) -> Path:
    AUDIO_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    raw_wav = AUDIO_CACHE_DIR / theme.raw_audio_name
    if raw_wav.is_file() and raw_wav.stat().st_size > 10_000:
        return raw_wav
    import yt_dlp  # type: ignore

    stem = raw_wav.stem
    opts = {
        "format": "bestaudio/best",
        "outtmpl": str(AUDIO_CACHE_DIR / f"{stem}.%(ext)s"),
        "overwrites": True,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "ffmpeg_location": str(FFMPEG_BIN.parent),
        "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "wav"}],
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.extract_info(theme.youtube_url, download=True)
    if not raw_wav.is_file():
        raise RuntimeError(f"Missing downloaded WAV: {raw_wav}")
    return raw_wav


def _xfade_stereo(a: np.ndarray, b: np.ndarray, xf_sec: float) -> np.ndarray:
    n = min(int(round(xf_sec * SR)), a.shape[0] // 2, b.shape[0] // 2)
    if n <= 1:
        return np.vstack([a, b]).astype(np.float32)
    t = np.linspace(0.0, math.pi * 0.5, n, dtype=np.float32)[:, None]
    mid = a[-n:] * np.cos(t) + b[:n] * np.sin(t)
    return np.vstack([a[:-n], mid, b[n:]]).astype(np.float32)


def _load_wav_stereo_48k(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as wf:
        in_sr = wf.getframerate()
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        raw_bytes = wf.readframes(wf.getnframes())
    if sw != 2:
        raise RuntimeError(f"Expected 16-bit PCM in {path}, got sample width {sw}")
    pcm = np.frombuffer(raw_bytes, dtype=np.int16).astype(np.float32) / 32768.0
    if ch == 1:
        pcm = np.stack([pcm, pcm], axis=1)
    else:
        pcm = pcm.reshape(-1, ch)[:, :2]
    if in_sr != SR:
        from scipy.signal import resample_poly

        g = math.gcd(in_sr, SR)
        pcm = resample_poly(pcm, SR // g, in_sr // g, axis=0).astype(np.float32)
    return pcm.astype(np.float32)


def _mix_clip(dst: np.ndarray, src: np.ndarray, start_idx: int, gain: float = 1.0) -> None:
    if src.shape[0] <= 0 or start_idx >= dst.shape[0]:
        return
    n = min(src.shape[0], dst.shape[0] - start_idx)
    if n > 0:
        dst[start_idx : start_idx + n] += src[:n] * float(gain)


def _draw_lightning_bolt(
    layer: np.ndarray,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    rng: np.random.Generator,
    intensity: float,
    thickness: int = 5,
    depth: int = 0,
) -> None:
    """Render jagged branching lightning bolt with electric blue halo and white-hot core."""
    pts = [(x0, y0), (x1, y1)]
    disp = 130.0 if depth == 0 else 58.0
    for _ in range(5 if depth == 0 else 4):
        nxt = [pts[0]]
        for i in range(len(pts) - 1):
            ax, ay = pts[i]
            bx, by = pts[i + 1]
            mx = 0.5 * (ax + bx) + float(rng.uniform(-disp, disp))
            my = 0.5 * (ay + by) + float(rng.uniform(-disp * 0.28, disp * 0.28))
            nxt.append((mx, my))
            nxt.append((bx, by))
        pts = nxt
        disp *= 0.52

    poly = np.array([[int(px), int(py)] for px, py in pts], dtype=np.int32)
    k = max(0.0, min(1.0, float(intensity)))
    outer_col = (int(255 * k), int(185 * k), int(85 * k))
    mid_col = (int(255 * k), int(235 * k), int(195 * k))
    core_col = (int(255 * k), int(255 * k), int(255 * k))
    cv2.polylines(layer, [poly], False, outer_col, max(2, thickness * 3), cv2.LINE_AA)
    cv2.polylines(layer, [poly], False, mid_col, max(2, thickness * 2 - 1), cv2.LINE_AA)
    cv2.polylines(layer, [poly], False, core_col, max(1, thickness), cv2.LINE_AA)

    if depth == 0 and len(pts) > 8:
        for b_idx in (len(pts) // 4, len(pts) // 2, (3 * len(pts)) // 4):
            bx, by = pts[b_idx]
            side = -1.0 if (b_idx % 2 == 0) else 1.0
            ex = bx + side * float(rng.uniform(160.0, 360.0))
            ey = min(float(HEIGHT - 40), by + float(rng.uniform(180.0, 340.0)))
            _draw_lightning_bolt(layer, bx, by, ex, ey, rng, intensity * 0.72, max(2, thickness - 2), depth=1)


def prepare_trimmed_wav(theme: ThemeSpec) -> tuple[Path, np.ndarray, float]:
    AUDIO_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    trimmed_wav = AUDIO_CACHE_DIR / f"{theme.id}_trimmed.wav"

    if theme.id == "welcome_armory":
        fx_dir = SOURCES_DIR.parent / "fx"
        raw_tina = AUDIO_CACHE_DIR / "simply_the_best_raw.wav"
        fallback_song = SOURCES_DIR / "pr_simply_the_best.wav"

        def _soft_limit(buf: np.ndarray, knee: float = 0.78, ceiling: float = 0.88) -> np.ndarray:
            head = max(0.02, ceiling - knee)
            mag = np.abs(buf)
            over = np.maximum(0.0, mag - knee)
            return np.where(mag > knee, np.sign(buf) * (knee + head * np.tanh(over / head)), buf).astype(np.float32)

        # Prefer full Tina Turner "The Best" starting at 61.35s (synth swell -> 61.85s iconic snare fill -> 62.40s chorus drop!)
        use_full_tina = raw_tina.is_file() and raw_tina.stat().st_size > 1_000_000
        if use_full_tina:
            full_pcm = _load_wav_stereo_48k(raw_tina)
            song_pcm = full_pcm[int(round(61.35 * SR)) : int(round(81.20 * SR))].copy()
            pickup_sec = 1.05  # 61.35s -> 62.40s ("You're simply the best!" lands exactly at drop_sec=8.00s)
        elif fallback_song.is_file():
            song_pcm = _load_wav_stereo_48k(fallback_song)
            pickup_sec = 0.045
        else:
            raise RuntimeError(f"Missing song stem: {raw_tina} and {fallback_song}")

        # Gentle clean RMS leveling (preserve dynamic range, zero brickwall distortion)
        song_body = song_pcm[int(round(pickup_sec * SR)) :] if song_pcm.shape[0] > int(round(pickup_sec * SR)) + SR else song_pcm
        song_rms = float(np.sqrt(np.mean(song_body ** 2))) if song_body.size else 0.0
        if song_rms > 1e-4:
            song_pcm = _soft_limit(song_pcm * min(0.18 / song_rms, 1.8), knee=0.80, ceiling=0.88)

        song_start_sec = max(0.0, theme.drop_sec - pickup_sec)
        song_start_n = int(round(song_start_sec * SR))
        total_n = song_start_n + song_pcm.shape[0]
        clip = np.zeros((total_n, 2), dtype=np.float32)

        # 1. Clean atmospheric storm rumble bed (-21 dB RMS, zero overboost/clipping)
        intro_end_n = min(total_n, int(round((theme.drop_sec - 0.10) * SR)))
        rumble_p = fx_dir / "thunder_rumble.wav"
        if rumble_p.is_file():
            rmb = _load_wav_stereo_48k(rumble_p)[:intro_end_n].copy()
            r_rms = float(np.sqrt(np.mean(rmb ** 2))) if rmb.size else 0.0
            if r_rms > 1e-4:
                rmb = rmb * min(0.085 / r_rms, 1.2)
            fi = min(rmb.shape[0] // 4, int(round(0.45 * SR)))
            if fi > 4:
                rmb[:fi] *= np.linspace(0.0, 1.0, fi, dtype=np.float32)[:, None]
            fo = min(rmb.shape[0] // 2, int(round(1.30 * SR)))
            if fo > 4:
                rmb[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)[:, None]
            _mix_clip(clip, rmb, 0, gain=1.0)

        # 2. Three clean, crisp, unclipped studio thunderclaps synced 1:1 to lightning bolts (0.75s, 2.10s, 3.80s)
        crack_p = fx_dir / "thunder_crack.wav"
        if crack_p.is_file():
            crk_full = _load_wav_stereo_48k(crack_p)
            for at_s, src_off_s, dur_s, target_pk in (
                (0.75, 0.98, 1.65, 0.72),
                (2.10, 2.48, 1.85, 0.78),
                (3.80, 4.48, 1.75, 0.68),
            ):
                s0 = int(round(src_off_s * SR))
                sn = int(round(dur_s * SR))
                seg = crk_full[s0 : s0 + sn].copy()
                if seg.shape[0] > 64:
                    seg_pk = float(np.max(np.abs(seg)))
                    if seg_pk > 1e-4:
                        seg = seg * min(target_pk / seg_pk, 1.5)
                    fi_c = min(seg.shape[0] // 8, int(round(0.015 * SR)))
                    fo_c = min(seg.shape[0] // 2, int(round(0.65 * SR)))
                    seg[:fi_c] *= np.linspace(0.0, 1.0, fi_c, dtype=np.float32)[:, None]
                    seg[-fo_c:] *= np.linspace(1.0, 0.0, fo_c, dtype=np.float32)[:, None]
                    _mix_clip(clip, seg, int(round(at_s * SR)), gain=1.0)

        # 3. Smooth pickup fade-in of Tina Turner synth swell + iconic snare fill -> full chorus drop at 8.00s
        if song_pcm.shape[0] > 64:
            fi_s = min(song_pcm.shape[0] // 4, int(round((0.45 if use_full_tina else 0.045) * SR)))
            if fi_s > 4:
                song_pcm[:fi_s] *= np.linspace(0.0, 1.0, fi_s, dtype=np.float32)[:, None]
            _mix_clip(clip, song_pcm, song_start_n, gain=1.0)

        dur_sec = float(clip.shape[0]) / float(SR)
        clip = _soft_limit(clip, knee=0.80, ceiling=0.88)

        fo_n = min(clip.shape[0] // 2, int(round(theme.fade_out_sec * SR)))
        if fo_n > 8:
            t_fo = np.linspace(0.0, math.pi * 0.5, fo_n, dtype=np.float32)[:, None]
            clip[-fo_n:] *= np.cos(t_fo) ** 2

        int16_pcm = np.clip(np.round(clip * 32767.0), -32767, 32767).astype("<i2")
        with wave.open(str(trimmed_wav), "wb") as wf_out:
            wf_out.setnchannels(2)
            wf_out.setsampwidth(2)
            wf_out.setframerate(SR)
            wf_out.writeframes(int16_pcm.tobytes())
        return trimmed_wav, clip, dur_sec

    raw_wav = ensure_raw_audio(theme)
    pcm = _load_wav_stereo_48k(raw_wav)

    fi_8ms = min(pcm.shape[0] // 8, max(2, int(round(0.008 * SR))))
    if theme.id == "jenna":
        # Act 1 (0.00..8.00s): Cinematic Vegas Sphere sub-bass opener (real low-passed thunder rumble + warm sub swell)
        # Act 2 (8.00..13.67s): Unobstructed 3-bar "Music make you lose control" buildup
        # Act 3 (13.67..37.00s): Frame-exact "LET'S GO!" Sphere drop -> clean bar-aligned fade-out
        from scipy.signal import butter, sosfiltfilt

        opener_sec = 8.00
        opener_n = int(round(opener_sec * SR))
        opener = np.zeros((opener_n, 2), dtype=np.float32)

        # Layer real CC0 thunder rumble low-passed below 110 Hz (never harsh, pure cinema hall sub)
        rumble_p = SOURCES_DIR.parent / "fx" / "thunder_rumble.wav"
        if rumble_p.is_file():
            rmb = _load_wav_stereo_48k(rumble_p)
            if rmb.shape[0] < opener_n:
                reps = int(math.ceil(opener_n / max(1, rmb.shape[0])))
                rmb = np.tile(rmb, (reps, 1))
            rmb = rmb[:opener_n].copy()
            sos_lp = butter(4, 115.0 / (SR * 0.5), btype="low", output="sos")
            rmb = sosfiltfilt(sos_lp, rmb, axis=0).astype(np.float32)
            r_rms = float(np.sqrt(np.mean(rmb ** 2))) if rmb.size else 0.0
            if r_rms > 1e-5:
                rmb = rmb * min(0.11 / r_rms, 2.0)
            opener += rmb

        # Subtle rising sub-bass theater swell (48 Hz + gentle 5th harmonic warmth, slow cosine envelope)
        t_op = np.arange(opener_n, dtype=np.float32) / float(SR)
        swell_env = (np.sin(np.clip(t_op / opener_sec, 0.0, 1.0) * math.pi * 0.5) ** 1.35)
        swell_env *= np.clip((opener_sec - t_op) / 0.55, 0.0, 1.0)
        sub_l = 0.095 * np.sin(2.0 * math.pi * (46.0 + 3.0 * (t_op / opener_sec)) * t_op)
        sub_r = 0.095 * np.sin(2.0 * math.pi * (46.35 + 3.0 * (t_op / opener_sec)) * t_op + 0.18)
        sub_h = 0.025 * np.sin(2.0 * math.pi * 92.5 * t_op) * (0.4 + 0.6 * (t_op / opener_sec))
        opener[:, 0] += (sub_l + sub_h) * swell_env
        opener[:, 1] += (sub_r + sub_h) * swell_env
        fi_op = min(opener_n // 4, int(round(0.35 * SR)))
        if fi_op > 4:
            opener[:fi_op] *= np.linspace(0.0, 1.0, fi_op, dtype=np.float32)[:, None]

        # Build Missy Elliott segment (5.67s buildup -> exact drop at 5.67s -> 29.00s total song run)
        lp = pcm[int(0.15 * SR):int(2.05 * SR)].copy()
        lp[:fi_8ms] *= np.linspace(0.0, 1.0, fi_8ms, dtype=np.float32)[:, None]
        main = pcm[int(0.15 * SR):int(27.30 * SR)].copy()
        song_seg = _xfade_stereo(lp, main, 0.030)

        # Level Missy smoothly to match cinema opener without clipping
        s_rms = float(np.sqrt(np.mean(song_seg ** 2))) if song_seg.size else 0.0
        if s_rms > 1e-4:
            song_seg = song_seg * min(0.20 / s_rms, 2.2)

        # Tiny 0.25s breath dip right at 5.32..5.57s before "LET'S GO!" drop at 5.67s
        d_idx0 = int(round(5.30 * SR))
        d_idx1 = int(round(5.58 * SR))
        if d_idx1 < song_seg.shape[0]:
            dip_len = d_idx1 - d_idx0
            u_d = np.linspace(0.0, math.pi, dip_len, dtype=np.float32)[:, None]
            dip_env = 1.0 - 0.62 * np.sin(u_d) ** 2
            song_seg[d_idx0:d_idx1] *= dip_env

        clip = _xfade_stereo(opener, song_seg, 0.22)
        target_total_n = int(round(37.00 * SR))
        if clip.shape[0] > target_total_n:
            clip = clip[:target_total_n]
    elif theme.id == "avenleigh":
        # Clean 7.34s synth riser buildup -> "LA LA LA" laser chorus drop repeated cleanly twice
        b1 = pcm[int(26.00 * SR):int(27.85 * SR)].copy()
        b1[:fi_8ms] *= np.linspace(0.0, 1.0, fi_8ms, dtype=np.float32)[:, None]
        main = pcm[int(26.00 * SR):int(44.45 * SR)].copy()
        rep = pcm[int(29.70 * SR):].copy()
        clip = _xfade_stereo(_xfade_stereo(_xfade_stereo(b1, b1.copy(), 0.030), main, 0.030), rep, 0.045)
    elif theme.id in ("jared_mark_prism", "jared_mark_vip"):
        # Bar-1 sparkle -> Bars 1+2 claps -> iconic "duh-duh-duh-DUM" drum fill (6.74..8.00s) -> "OH! I Wanna Dance With Somebody!"
        b1 = pcm[int(0.75 * SR):int(2.77 * SR)].copy()
        b1[:fi_8ms] *= np.linspace(0.0, 1.0, fi_8ms, dtype=np.float32)[:, None]
        b12 = pcm[int(0.75 * SR):int(5.58 * SR)].copy()
        drop_hook = pcm[int(62.55 * SR):int(98.70 * SR)].copy()
        clip = _xfade_stereo(_xfade_stereo(b1, b12, 0.050), drop_hook, 0.060)
    else:
        i0 = max(0, min(pcm.shape[0] - 1, int(round(theme.start_sec * SR))))
        i1 = pcm.shape[0] if theme.end_sec is None else min(pcm.shape[0], int(round(theme.end_sec * SR)))
        clip = pcm[i0:i1].copy()
        fi_n = min(clip.shape[0] // 4, int(round(0.015 * SR)))
        if fi_n > 2:
            clip[:fi_n] *= np.linspace(0.0, 1.0, fi_n, dtype=np.float32)[:, None]

    dur_sec = float(clip.shape[0]) / float(SR)

    rms = float(np.sqrt(np.mean(clip ** 2))) if clip.size else 0.0
    if rms > 1e-4:
        target_rms = 0.20 if theme.id == "jenna" else 0.22
        clip = clip * min(target_rms / rms, 2.5)
    if theme.id == "jenna":
        # Clean soft-knee limiter capped at 0.82 (-1.7 dBFS) so AAC inter-sample true peak stays <= -1.0 dBFS
        knee, ceil = 0.68, 0.82
        head = ceil - knee
        mag = np.abs(clip)
        over = np.maximum(0.0, mag - knee)
        clip = np.where(mag > knee, np.sign(clip) * (knee + head * np.tanh(over / head)), clip).astype(np.float32)
    else:
        pk = float(np.max(np.abs(clip))) if clip.size else 0.0
        if pk > 0.92:
            clip = clip * (0.92 / pk)
        clip = clip.astype(np.float32)

    fo_n = min(clip.shape[0] // 2, int(round(theme.fade_out_sec * SR)))
    if fo_n > 8:
        t_fo = np.linspace(0.0, math.pi * 0.5, fo_n, dtype=np.float32)[:, None]
        clip[-fo_n:] *= np.cos(t_fo) ** 2

    int16_pcm = np.clip(np.round(clip * 32767.0), -32767, 32767).astype("<i2")
    with wave.open(str(trimmed_wav), "wb") as wf_out:
        wf_out.setnchannels(2)
        wf_out.setsampwidth(2)
        wf_out.setframerate(SR)
        wf_out.writeframes(int16_pcm.tobytes())

    return trimmed_wav, clip, dur_sec


def analyze_audio_features(pcm_stereo: np.ndarray, n_frames: int) -> dict[str, np.ndarray]:
    """Compute per-frame 32-band FFT spectrum, sub-bass kick, snare spikes, and chorus swell."""
    mono = pcm_stereo.mean(axis=1)
    n_samples = len(mono)
    fft_n = 2048
    half_fft = fft_n // 2 + 1
    win = np.hanning(fft_n).astype(np.float32)
    freqs = np.fft.rfftfreq(fft_n, d=1.0 / SR)

    edges = np.geomspace(48.0, 11_000.0, 33)
    band_masks = [(freqs >= edges[b]) & (freqs < edges[b + 1]) for b in range(32)]
    for b, m in enumerate(band_masks):
        if not np.any(m):
            idx = int(np.argmin(np.abs(freqs - 0.5 * (edges[b] + edges[b + 1]))))
            m[idx] = True

    kick_mask = (freqs >= 42.0) & (freqs <= 135.0)
    snare_mask = (freqs >= 1900.0) & (freqs <= 6200.0)

    raw_bands = np.zeros((n_frames, 32), dtype=np.float32)
    raw_kick = np.zeros(n_frames, dtype=np.float32)
    raw_snare = np.zeros(n_frames, dtype=np.float32)
    hop = float(SR) / float(FPS)

    for f in range(n_frames):
        center = int(round((f + 0.5) * hop))
        s0 = center - fft_n // 2
        seg = np.zeros(fft_n, dtype=np.float32)
        src0 = max(0, s0)
        src1 = min(n_samples, s0 + fft_n)
        dst0 = src0 - s0
        if src1 > src0:
            seg[dst0 : dst0 + (src1 - src0)] = mono[src0:src1]
        mag = np.abs(np.fft.rfft(seg * win)) / float(fft_n)
        raw_kick[f] = float(np.sqrt(np.mean(mag[kick_mask] ** 2)))
        raw_snare[f] = float(np.sqrt(np.mean(mag[snare_mask] ** 2)))
        for b in range(32):
            raw_bands[f, b] = float(np.sqrt(np.mean(mag[band_masks[b]] ** 2)))

    # Compressing log-power perceptually and normalizing cleanly per band
    bands = np.log1p(raw_bands * 420.0)
    p96 = np.percentile(bands, 97, axis=0, keepdims=True)
    bands = np.clip(bands / np.maximum(p96, 1e-4), 0.0, 1.0)

    smoothed = np.zeros_like(bands)
    cur = np.zeros(32, dtype=np.float32)
    for f in range(n_frames):
        target = bands[f]
        rise = target > cur
        cur = np.where(rise, cur * 0.35 + target * 0.65, cur * 0.78 + target * 0.22)
        smoothed[f] = cur

    kick_diff = np.maximum(0.0, raw_kick - np.concatenate([[raw_kick[0]], raw_kick[:-1]]) * 0.72)
    kick_n = np.clip(kick_diff / max(1e-4, float(np.percentile(kick_diff, 96))), 0.0, 1.0)
    kick_env = np.zeros(n_frames, dtype=np.float32)
    kv = 0.0
    for f in range(n_frames):
        kv = max(float(kick_n[f]), kv * 0.74)
        kick_env[f] = kv

    snare_diff = np.maximum(0.0, raw_snare - np.concatenate([[raw_snare[0]], raw_snare[:-1]]) * 0.75)
    snare_n = np.clip(snare_diff / max(1e-4, float(np.percentile(snare_diff, 97))), 0.0, 1.0)
    snare_env = np.zeros(n_frames, dtype=np.float32)
    sv = 0.0
    for f in range(n_frames):
        sv = max(float(snare_n[f]), sv * 0.70)
        snare_env[f] = sv

    rms_per_frame = smoothed.mean(axis=1)
    k_win = int(FPS * 1.4)
    kernel = np.ones(k_win, dtype=np.float32) / float(k_win)
    chorus_raw = np.convolve(rms_per_frame, kernel, mode="same")
    c_lo, c_hi = float(np.percentile(chorus_raw, 15)), float(np.percentile(chorus_raw, 96))
    chorus_env = np.clip((chorus_raw - c_lo) / max(0.05, c_hi - c_lo), 0.0, 1.0)

    return {
        "bands": smoothed,
        "kick": kick_env,
        "snare": snare_env,
        "chorus": chorus_env,
    }


def _fit_font(path: Path, text: str, max_width: int, start_size: int) -> ImageFont.FreeTypeFont:
    size = start_size
    dummy = ImageDraw.Draw(Image.new("RGBA", (32, 32)))
    while size >= 44:
        font = ImageFont.truetype(str(path), size)
        box = dummy.textbbox((0, 0), text, font=font)
        if (box[2] - box[0]) <= max_width:
            return font
        size -= 6
    return ImageFont.truetype(str(path), 44)


def build_typography_plate(theme: ThemeSpec, *, include_headline: bool = True) -> tuple[np.ndarray, np.ndarray]:
    """Render supersampled 1920x1080 BGRA nameplate with dark vignette & neon/gold halo."""
    # Contrast backing vignette centered around text
    yy, xx = np.mgrid[0:HEIGHT, 0:WIDTH].astype(np.float32)
    dx = (xx - WIDTH * 0.5) / (WIDTH * 0.44)
    dy = (yy - HEIGHT * 0.46) / (HEIGHT * 0.30)
    vig_alpha = np.clip(0.62 * np.exp(-(dx * dx + dy * dy) * 1.15), 0.0, 0.65)
    plate_pil = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    vig_img = Image.new("RGBA", (WIDTH, HEIGHT), (4, 4, 8, 0))
    vig_a = Image.fromarray(np.clip(vig_alpha * 255.0, 0, 255).astype(np.uint8), mode="L")
    vig_img.putalpha(vig_a)
    plate_pil.alpha_composite(vig_img)

    # Outer glow layer
    glow_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    dg = ImageDraw.Draw(glow_layer)
    f_head_path = FONT_SERIF_BOLD if theme.use_serif else FONT_SANS_BOLD
    f_head = _fit_font(f_head_path, theme.headline, 1480, 178)
    f_eye = ImageFont.truetype(str(FONT_UI_SEMI), 30)
    f_foot = ImageFont.truetype(str(FONT_UI_SEMI), 32)

    cx = WIDTH // 2
    cy_head = 468
    cy_eye = 328
    cy_foot = 602

    gr, gg, gb = theme.glow_rgb
    if include_headline:
        dg.text((cx, cy_head), theme.headline, font=f_head, fill=(gr, gg, gb, 215), anchor="mm")
        glow_blur = glow_layer.filter(ImageFilter.GaussianBlur(radius=22))
        plate_pil.alpha_composite(glow_blur)
        plate_pil.alpha_composite(glow_layer.filter(ImageFilter.GaussianBlur(radius=6)))

    # Crisp foreground typography + subtle hairline framing rules
    fg = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    df = ImageDraw.Draw(fg)

    # Thin gold/colored horizontal accent rules flanking eyebrow
    eb_box = df.textbbox((cx, cy_eye), theme.eyebrow, font=f_eye, anchor="mm")
    rule_col = (gr, gg, gb, 210)
    pad_r = 26
    rule_w = 110
    df.line([(eb_box[0] - pad_r - rule_w, cy_eye), (eb_box[0] - pad_r, cy_eye)], fill=rule_col, width=3)
    df.line([(eb_box[2] + pad_r, cy_eye), (eb_box[2] + pad_r + rule_w, cy_eye)], fill=rule_col, width=3)

    # Drop shadow then sharp fill
    df.text((cx, cy_eye + 2), theme.eyebrow, font=f_eye, fill=(0, 0, 0, 190), anchor="mm")
    df.text((cx, cy_eye), theme.eyebrow, font=f_eye, fill=(242, 244, 250, 238), anchor="mm")

    if include_headline:
        hr, hg, hb = theme.headline_rgb
        df.text((cx, cy_head + 6), theme.headline, font=f_head, fill=(0, 0, 0, 215), anchor="mm")
        df.text((cx, cy_head), theme.headline, font=f_head, fill=(hr, hg, hb, 255), anchor="mm")

    df.text((cx, cy_foot + 2), theme.footer, font=f_foot, fill=(0, 0, 0, 190), anchor="mm")
    df.text((cx, cy_foot), theme.footer, font=f_foot, fill=(gr, gg, gb, 240), anchor="mm")

    plate_pil.alpha_composite(fg)

    rgba = np.array(plate_pil, dtype=np.uint8)
    bgr = rgba[:, :, [2, 1, 0]].astype(np.uint16)
    alpha = rgba[:, :, 3:4].astype(np.uint16)
    fg_prem = (bgr * alpha) // 255
    inv_alpha = 255 - alpha
    return fg_prem, inv_alpha


def _hsv_bgr_table() -> np.ndarray:
    lut = np.zeros((256, 3), dtype=np.float32)
    for h in range(256):
        c = cv2.cvtColor(np.array([[[int(h * 180 / 256), 215, 255]]], dtype=np.uint8), cv2.COLOR_HSV2BGR)[0, 0]
        lut[h] = c.astype(np.float32) / 255.0
    return lut


class ParticleField:
    """Vectorized particle & firework effects synced cleanly to music dynamics."""

    def __init__(self, theme: ThemeSpec, seed: int = 42) -> None:
        self.theme = theme
        self.rng = np.random.default_rng(seed)
        self.n = 95
        self.x = self.rng.uniform(0, WIDTH, self.n).astype(np.float32)
        self.y = self.rng.uniform(0, HEIGHT, self.n).astype(np.float32)
        self.size = self.rng.uniform(2.2, 7.5 if theme.style in ("prism", "velvet_gold") else 5.0, self.n).astype(np.float32)
        self.phase = self.rng.uniform(0, 6.28, self.n).astype(np.float32)
        if theme.style == "pink_pop":
            self.vx = self.rng.uniform(-1.2, 1.2, self.n).astype(np.float32)
            self.vy = self.rng.uniform(1.1, 3.0, self.n).astype(np.float32)
        elif theme.style == "prism":
            self.vx = self.rng.uniform(0.35, 1.25, self.n).astype(np.float32)
            self.vy = self.rng.uniform(-0.8, 0.35, self.n).astype(np.float32)
        else:
            self.vx = self.rng.uniform(-0.8, 0.8, self.n).astype(np.float32)
            self.vy = self.rng.uniform(-2.6, -0.9, self.n).astype(np.float32)

        # Firework shells for Avenleigh chorus explosions
        self.fw_shells: list[dict] = []
        self.last_fw_frame = -20

    def step_and_draw(self, layer: np.ndarray, f: int, t: float, kick: float, snare: float, chorus: float) -> None:
        speed_mul = 1.0 + 1.15 * kick
        self.x = (self.x + self.vx * speed_mul) % WIDTH
        self.y = (self.y + self.vy * speed_mul) % HEIGHT

        st = self.theme.style
        if st == "sphere_concert":
            for i in range(self.n):
                ix, iy = int(self.x[i]), int(self.y[i])
                tw = 0.45 + 0.55 * math.sin(t * 3.1 + float(self.phase[i]))
                col = self.theme.primary_bgr if (i % 3 != 0) else self.theme.secondary_bgr
                if i % 7 == 0:
                    col = self.theme.accent_bgr
                c = tuple(int(v * tw * (0.65 + 0.35 * kick)) for v in col)
                r = max(2, int(self.size[i] * (0.9 + 0.45 * chorus)))
                cv2.circle(layer, (ix, iy), r, c, -1, cv2.LINE_AA)
            if snare > 0.50:
                for g_i in range(5):
                    gx = int(self.x[(f * 7 + g_i * 17) % self.n])
                    gy = int(self.y[(f * 13 + g_i * 19) % self.n])
                    arm = int(14 + 24 * snare)
                    gc = (210, 240, 255)
                    cv2.line(layer, (gx - arm, gy), (gx + arm, gy), gc, 2, cv2.LINE_AA)
                    cv2.line(layer, (gx, gy - arm), (gx, gy + arm), gc, 2, cv2.LINE_AA)
            if (chorus > 0.46 or kick > 0.76) and (f - self.last_fw_frame >= 22) and len(self.fw_shells) < 3:
                self.last_fw_frame = f
                fx = float(self.rng.uniform(220, WIDTH - 220))
                fy = float(self.rng.uniform(120, 420))
                ang = np.linspace(0, 2.0 * math.pi, 22, endpoint=False) + self.rng.uniform(0, 0.3)
                spd = self.rng.uniform(4.2, 8.8, 22)
                pal = [(110, 205, 255), (215, 110, 245), (215, 245, 255)]
                self.fw_shells.append({
                    "x": fx, "y": fy, "ang": ang, "spd": spd,
                    "age": 0, "max_age": 26, "col": pal[int(self.rng.integers(0, len(pal)))],
                })
            alive_s: list[dict] = []
            for sh in self.fw_shells:
                age = sh["age"]
                if age < sh["max_age"]:
                    prog = float(age) / float(sh["max_age"])
                    alpha = max(0.0, 1.0 - prog ** 1.35)
                    dist = (1.0 - (1.0 - prog) ** 2.2) * 175.0
                    c_sp = tuple(int(v * alpha) for v in sh["col"])
                    for k_i in range(len(sh["ang"])):
                        a = float(sh["ang"][k_i])
                        r_d = dist * (float(sh["spd"][k_i]) / 7.5)
                        px = int(sh["x"] + math.cos(a) * r_d)
                        py = int(sh["y"] + math.sin(a) * r_d + prog * prog * 40.0)
                        px0 = int(sh["x"] + math.cos(a) * max(0.0, r_d - 20.0))
                        py0 = int(sh["y"] + math.sin(a) * max(0.0, r_d - 20.0) + max(0.0, prog - 0.1) ** 2 * 40.0)
                        cv2.line(layer, (px0, py0), (px, py), c_sp, 2, cv2.LINE_AA)
                        cv2.circle(layer, (px, py), 3, c_sp, -1, cv2.LINE_AA)
                    sh["age"] += 1
                    alive_s.append(sh)
            self.fw_shells = alive_s
        elif st == "rockstar":
            for i in range(self.n):
                ix, iy = int(self.x[i]), int(self.y[i])
                tw = 0.55 + 0.45 * math.sin(t * 4.5 + float(self.phase[i]))
                col = self.theme.secondary_bgr if (i % 3 != 0) else self.theme.primary_bgr
                c = tuple(int(v * tw) for v in col)
                r = max(2, int(self.size[i] * (0.9 + 0.35 * kick)))
                cv2.circle(layer, (ix, iy), r, c, -1, cv2.LINE_AA)
        elif st == "pink_pop":
            for i in range(self.n):
                ix, iy = int(self.x[i]), int(self.y[i])
                tw = 0.5 + 0.5 * math.sin(t * 6.0 + float(self.phase[i]))
                if i % 4 == 0:
                    # 4-point diamond star twinkle
                    arm = int(self.size[i] * (1.2 + 0.8 * tw))
                    c = tuple(int(v * tw) for v in self.theme.accent_bgr)
                    cv2.line(layer, (ix - arm, iy), (ix + arm, iy), c, 2, cv2.LINE_AA)
                    cv2.line(layer, (ix, iy - arm), (ix, iy + arm), c, 2, cv2.LINE_AA)
                else:
                    col = self.theme.primary_bgr if (i % 2 == 0) else self.theme.secondary_bgr
                    c = tuple(int(v * (0.6 + 0.4 * tw)) for v in col)
                    cv2.circle(layer, (ix, iy), max(2, int(self.size[i])), c, -1, cv2.LINE_AA)

            # Pink firework blooms during energetic drops / chorus
            if (chorus > 0.48 or kick > 0.78) and (f - self.last_fw_frame >= 16) and len(self.fw_shells) < 4:
                self.last_fw_frame = f
                fx = float(self.rng.uniform(260, WIDTH - 260))
                fy = float(self.rng.uniform(140, 420))
                ang = np.linspace(0, 2.0 * math.pi, 26, endpoint=False) + self.rng.uniform(0, 0.3)
                spd = self.rng.uniform(4.5, 9.5, 26)
                is_white = bool(self.rng.integers(0, 2))
                self.fw_shells.append({
                    "x": fx,
                    "y": fy,
                    "ang": ang,
                    "spd": spd,
                    "age": 0,
                    "max_age": 28,
                    "col": (245, 225, 255) if is_white else (180, 95, 255),
                })

            alive: list[dict] = []
            for sh in self.fw_shells:
                age = sh["age"]
                if age < sh["max_age"]:
                    prog = float(age) / float(sh["max_age"])
                    alpha = max(0.0, 1.0 - prog ** 1.3)
                    dist = (1.0 - (1.0 - prog) ** 2.2) * 185.0
                    c_sp = tuple(int(v * alpha) for v in sh["col"])
                    for k_i in range(len(sh["ang"])):
                        a = float(sh["ang"][k_i])
                        r_d = dist * (float(sh["spd"][k_i]) / 7.5)
                        px = int(sh["x"] + math.cos(a) * r_d)
                        py = int(sh["y"] + math.sin(a) * r_d + prog * prog * 45.0)
                        px0 = int(sh["x"] + math.cos(a) * max(0.0, r_d - 22.0))
                        py0 = int(sh["y"] + math.sin(a) * max(0.0, r_d - 22.0) + max(0.0, prog - 0.1) ** 2 * 45.0)
                        cv2.line(layer, (px0, py0), (px, py), c_sp, 2, cv2.LINE_AA)
                        cv2.circle(layer, (px, py), 3, c_sp, -1, cv2.LINE_AA)
                    sh["age"] += 1
                    alive.append(sh)
            self.fw_shells = alive

        elif st == "prism":
            prism_cols = [
                (255, 235, 190),
                (245, 180, 255),
                (170, 245, 255),
                (255, 255, 255),
            ]
            for i in range(self.n // 2):
                ix, iy = int(self.x[i]), int(self.y[i])
                tw = 0.45 + 0.45 * math.sin(t * 2.2 + float(self.phase[i]))
                col = prism_cols[i % len(prism_cols)]
                c = tuple(int(v * tw * 0.72) for v in col)
                cv2.circle(layer, (ix, iy), max(4, int(self.size[i] * 1.6)), c, -1, cv2.LINE_AA)

        else:  # velvet_gold / armory_storm
            for i in range(self.n):
                ix, iy = int(self.x[i]), int(self.y[i])
                tw = 0.55 + 0.45 * math.sin(t * 3.8 + float(self.phase[i]))
                col = self.theme.primary_bgr if (i % 3 != 0) else self.theme.secondary_bgr
                c = tuple(int(v * tw * (0.75 + 0.25 * snare)) for v in col)
                cv2.circle(layer, (ix, iy), max(2, int(self.size[i])), c, -1, cv2.LINE_AA)
            # Champagne diamond glints on snare hits
            if snare > 0.55:
                for g_i in range(4):
                    gx = int((self.x[(f * 7 + g_i * 19) % self.n]))
                    gy = int((self.y[(f * 11 + g_i * 23) % self.n]))
                    arm = int(16 + 22 * snare)
                    gc = (210, 242, 255)
                    cv2.line(layer, (gx - arm, gy), (gx + arm, gy), gc, 2, cv2.LINE_AA)
                    cv2.line(layer, (gx, gy - arm), (gx, gy + arm), gc, 2, cv2.LINE_AA)
            # Championship gold firework blooms during Simply the Best chorus peaks
            if st == "armory_storm":
                if (chorus > 0.45 or kick > 0.72) and (f - self.last_fw_frame >= 18) and len(self.fw_shells) < 4:
                    self.last_fw_frame = f
                    fx = float(self.rng.uniform(240, WIDTH - 240))
                    fy = float(self.rng.uniform(130, 410))
                    ang = np.linspace(0, 2.0 * math.pi, 24, endpoint=False) + self.rng.uniform(0, 0.3)
                    spd = self.rng.uniform(4.5, 9.2, 24)
                    pal = [(70, 205, 255), (185, 238, 255), (50, 145, 255)]
                    self.fw_shells.append({
                        "x": fx, "y": fy, "ang": ang, "spd": spd,
                        "age": 0, "max_age": 26, "col": pal[int(self.rng.integers(0, len(pal)))],
                    })
                alive_g: list[dict] = []
                for sh in self.fw_shells:
                    age = sh["age"]
                    if age < sh["max_age"]:
                        prog = float(age) / float(sh["max_age"])
                        alpha = max(0.0, 1.0 - prog ** 1.3)
                        dist = (1.0 - (1.0 - prog) ** 2.2) * 190.0
                        c_sp = tuple(int(v * alpha) for v in sh["col"])
                        for k_i in range(len(sh["ang"])):
                            a = float(sh["ang"][k_i])
                            r_d = dist * (float(sh["spd"][k_i]) / 7.5)
                            px = int(sh["x"] + math.cos(a) * r_d)
                            py = int(sh["y"] + math.sin(a) * r_d + prog * prog * 45.0)
                            px0 = int(sh["x"] + math.cos(a) * max(0.0, r_d - 22.0))
                            py0 = int(sh["y"] + math.sin(a) * max(0.0, r_d - 22.0) + max(0.0, prog - 0.1) ** 2 * 45.0)
                            cv2.line(layer, (px0, py0), (px, py), c_sp, 2, cv2.LINE_AA)
                            cv2.circle(layer, (px, py), 3, c_sp, -1, cv2.LINE_AA)
                        sh["age"] += 1
                        alive_g.append(sh)
                self.fw_shells = alive_g


def render_theme_video(theme: ThemeSpec) -> Path:
    SOURCES_DIR.mkdir(parents=True, exist_ok=True)
    out_mp4 = SOURCES_DIR / theme.out_filename
    tmp_mp4 = out_mp4.with_name(f".{out_mp4.stem}.tmp{out_mp4.suffix}")

    trimmed_wav, pcm_stereo, dur_sec = prepare_trimmed_wav(theme)
    n_frames = max(30, int(math.floor(dur_sec * FPS)))
    feats = analyze_audio_features(pcm_stereo, n_frames)
    bands_arr = feats["bands"]
    kick_arr = feats["kick"]
    snare_arr = feats["snare"]
    chorus_arr = feats["chorus"]

    fg_pre, inv_pre = build_typography_plate(theme, include_headline=False)
    fg_prem, inv_alpha = build_typography_plate(theme, include_headline=True)
    if len(theme.headline) > 10:
        halo_mult1 = 2.58 if theme.use_serif else 2.25
        halo_mult2 = 2.66 if theme.use_serif else 2.33
    else:
        halo_mult1 = 1.75
        halo_mult2 = 1.83
    particles = ParticleField(theme, seed=abs(hash(theme.id)) % 10_000)

    # Half-res grid for silky gradients and sweeping volumetric beams
    hy, hx = np.mgrid[0:HALF_H, 0:HALF_W].astype(np.float32)
    nx = (hx - HALF_W * 0.5) / (HALF_W * 0.5)
    ny = (hy - HALF_H * 0.46) / (HALF_H * 0.54)
    rad2 = nx * nx + ny * ny
    rad_glow_mask = np.exp(-rad2 * 1.45).astype(np.float32)

    bg_deep = np.array(theme.bg_deep_bgr, dtype=np.float32)
    bg_mid = np.array(theme.bg_mid_bgr, dtype=np.float32)
    p_col = np.array(theme.primary_bgr, dtype=np.float32)
    s_col = np.array(theme.secondary_bgr, dtype=np.float32)
    base_bg = bg_deep[None, None, :] * (1.0 - 0.8 * rad_glow_mask[:, :, None]) + bg_mid[None, None, :] * (
        0.85 * rad_glow_mask[:, :, None]
    )

    hsv_lut = _hsv_bgr_table()

    cmd = [
        str(FFMPEG_BIN),
        "-hide_banner",
        "-nostats",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        f"{WIDTH}x{HEIGHT}",
        "-r",
        str(FPS),
        "-i",
        "pipe:0",
        "-i",
        str(trimmed_wav),
        "-map",
        "0:v",
        "-map",
        "1:a",
        "-c:v",
        "libx264",
        "-profile:v",
        "main",
        "-level:v",
        "4.0",
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(FPS),
        "-g",
        str(FPS * 2),
        "-bf",
        "0",
        "-video_track_timescale",
        "90000",
        "-crf",
        "20",
        "-preset",
        "veryfast",
        "-af",
        "alimiter=limit=0.84:level=false:attack=5:release=50",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        str(SR),
        "-ac",
        "2",
        "-movflags",
        "+faststart",
        str(tmp_mp4),
    ]

    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        **_no_window_kwargs(),
    )
    assert proc.stdin is not None

    stderr_chunks: list[bytes] = []

    def _drain_stderr() -> None:
        # Drain stderr concurrently to prevent the Windows 4 KB pipe deadlock while writing stdin.
        pipe = proc.stderr
        if pipe is None:
            return
        try:
            while True:
                chunk = pipe.read(4096)
                if not chunk:
                    break
                stderr_chunks.append(chunk)
        finally:
            try:
                pipe.close()
            except Exception:
                pass

    err_thread = threading.Thread(target=_drain_stderr, daemon=True)
    err_thread.start()

    peak_caps = np.zeros(32, dtype=np.float32)
    # 64 symmetric mirrored EQ bars across the wide lower stage
    n_half = 32
    bar_gap = 4
    bar_w = 18
    cx_stage = WIDTH // 2
    y_eq = 918

    try:
        print(f"START {theme.id}: {n_frames} frames ({dur_sec:.2f}s, drop@{theme.drop_sec:.2f}s)", flush=True)
        for f in range(n_frames):
            t = float(f) / float(FPS)
            is_dropped = t >= theme.drop_sec
            pre_prog = min(1.0, max(0.0, t / max(0.5, theme.drop_sec)))
            drum_pulse = 0.0
            if (not is_dropped) and theme.drum_teaser_sec > 0.0 and t >= theme.drum_teaser_sec:
                dt_fill = t - theme.drum_teaser_sec
                beat_pos = (dt_fill * 3.6) % 1.0
                drum_pulse = max(0.0, 1.0 - beat_pos * 2.2)

            kick = float(kick_arr[f])
            snare = float(snare_arr[f])
            chorus = float(chorus_arr[f])
            bands = bands_arr[f]

            # 1. Half-res volumetric stage backdrop + sweeping beam lobes (or storm clouds + fog + lightning for armory_storm intro)
            if theme.style == "armory_storm" and not is_dropped:
                # Visible moody steel-indigo storm clouds + rolling low-altitude ground mist (never a flat black screen)
                c1 = np.sin(nx * 2.3 + t * 0.45) * np.cos(ny * 2.0 - t * 0.30)
                c2 = np.sin(nx * 5.0 - t * 0.72 + ny * 2.9) * 0.50
                c3 = np.cos(nx * 3.6 + t * 0.35 - ny * 4.2) * 0.30
                cloud = np.clip(0.50 + 0.32 * c1 + 0.22 * c2 + 0.14 * c3, 0.0, 1.0)
                # Rolling ground-level mist billowing across the bottom 38% of the screen
                mist_band = np.clip((ny - 0.18) / 0.82, 0.0, 1.0) ** 1.4
                mist_wave = np.clip(0.55 + 0.45 * np.sin(nx * 3.1 - t * 0.85 + np.cos(ny * 4.5 + t * 0.4)), 0.0, 1.0)
                mist = mist_band * mist_wave

                storm_base = np.zeros((HALF_H, HALF_W, 3), dtype=np.float32)
                storm_base[:, :, 0] = 26.0 + 62.0 * cloud + 44.0 * mist  # steel storm blue
                storm_base[:, :, 1] = 18.0 + 40.0 * cloud + 36.0 * mist
                storm_base[:, :, 2] = 14.0 + 28.0 * cloud + 32.0 * mist

                # Subtle distant cloud-to-cloud ambient sheet flicker so the storm feels alive between bolts
                ambient_sheet = max(0.0, math.sin(t * 7.3) * math.sin(t * 2.9)) ** 6 * 0.26
                if ambient_sheet > 0.01:
                    top_mask = np.clip((0.55 - ny) / 1.4, 0.0, 1.0) * cloud
                    storm_base[:, :, 0] += 130.0 * ambient_sheet * top_mask
                    storm_base[:, :, 1] += 115.0 * ambient_sheet * top_mask
                    storm_base[:, :, 2] += 105.0 * ambient_sheet * top_mask

                # 3 dramatic multi-branched lightning strikes synced 1:1 to thunder cracks & overhead lights (0.75s, 2.10s, 3.80s)
                sky_flash = 0.0
                active_bolts: list[tuple[float, float, float, float, float, int]] = []
                for bt, bdur, bx0, bx1, seed_b in (
                    (0.75, 0.36, 560.0, 430.0, 101),
                    (2.10, 0.40, 1340.0, 1210.0, 202),
                    (3.80, 0.36, 980.0, 860.0, 303),
                ):
                    if bt <= t < (bt + bdur):
                        prog_b = (t - bt) / bdur
                        flick = 1.0 if (int(prog_b * 7) % 2 == 0) else 0.58
                        inten = ((1.0 - prog_b) ** 0.65) * flick
                        sky_flash = max(sky_flash, inten)
                        active_bolts.append((bx0, 0.0, bx1, float(HEIGHT * 0.90), inten, seed_b + int(prog_b * 3)))

                # During Atlas voice (4.6s..8.0s), warm golden arena energy rises out of the mist toward the 8.0s drop!
                reveal_k = np.clip((t - 4.55) / 3.25, 0.0, 1.0)
                if reveal_k > 0.0:
                    snare_hit = 0.0
                    for ft, fdur in ((6.70, 0.22), (7.35, 0.22), (7.65, 0.30)):
                        if ft <= t < (ft + fdur):
                            snare_hit = max(snare_hit, (1.0 - (t - ft) / fdur) * 0.55)
                    gold_env = (reveal_k ** 1.35) * 0.72 + snare_hit * 0.55
                    # BGR warm championship gold/amber radiating from center + horizon
                    storm_base[:, :, 0] += 36.0 * gold_env * rad_glow_mask
                    storm_base[:, :, 1] += 118.0 * gold_env * (rad_glow_mask * 0.8 + mist * 0.4)
                    storm_base[:, :, 2] += 185.0 * gold_env * (rad_glow_mask * 0.85 + mist * 0.45)

                if sky_flash > 0.01:
                    glow_mask = np.clip(cloud * 0.65 + rad_glow_mask * 0.55, 0.0, 1.0)
                    storm_base[:, :, 0] += 215.0 * sky_flash * glow_mask
                    storm_base[:, :, 1] += 205.0 * sky_flash * glow_mask
                    storm_base[:, :, 2] += 185.0 * sky_flash * glow_mask

                frame = cv2.resize(np.clip(storm_base, 0, 255).astype(np.uint8), (WIDTH, HEIGHT), interpolation=cv2.INTER_LINEAR)
                if active_bolts:
                    bolt_layer = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)
                    for bx0, by0, bx1, by1, inten, s_b in active_bolts:
                        _draw_lightning_bolt(bolt_layer, bx0, by0, bx1, by1, np.random.default_rng(s_b), inten, thickness=6)
                    bolt_glow = cv2.GaussianBlur(bolt_layer, (0, 0), sigmaX=12.0, sigmaY=12.0)
                    frame = cv2.add(frame, cv2.addWeighted(bolt_layer, 0.98, bolt_glow, 0.82, 0))

                # Show THE ARMORY subtly through storm mist (0.20 baseline), flashing bright on lightning & rising to 0.92 under Atlas voice!
                emblem_k = max(0.22, min(0.95, sky_flash * 0.92), float(reveal_k) * 0.92)
                bg_u16 = frame.astype(np.uint16)
                sil_fg = (fg_prem.astype(np.float32) * emblem_k).astype(np.uint16)
                sil_inv = (255.0 - (255.0 - inv_alpha.astype(np.float32)) * emblem_k).astype(np.uint16)
                frame = np.clip((bg_u16 * sil_inv) // 255 + sil_fg, 0, 255).astype(np.uint8)

                if t < 0.25:
                    frame = (frame.astype(np.float32) * (t / 0.25)).astype(np.uint8)
                proc.stdin.write(frame.tobytes())
                if (f + 1) % 300 == 0 or (f + 1) == n_frames:
                    print(f"  {theme.id}: {f + 1}/{n_frames}", flush=True)
                continue

            if theme.style == "sphere_concert":
                # Luxury Las Vegas Sphere Concert: Obsidian dome, volumetric gold/ultraviolet sweeps,
                # architectural curved light-rings, crisp 0.35s blackout vacuum, zero Winamp EQ bars!
                c_fog = np.sin(nx * 1.9 + t * 0.38) * np.cos(ny * 2.1 - t * 0.24)
                c_fog2 = np.sin(nx * 4.2 - t * 0.55 + ny * 3.1) * 0.45
                mist = np.clip(0.45 + 0.30 * c_fog + 0.22 * c_fog2, 0.0, 1.0)
                floor_band = np.clip((ny - 0.22) / 0.78, 0.0, 1.0) ** 1.35

                act_energy = (
                    0.18 + 0.22 * (t / 8.0) if t < 8.0
                    else (0.40 + 0.48 * ((t - 8.0) / max(0.5, theme.drop_sec - 8.0)) if not is_dropped else 0.72 + 0.28 * chorus)
                )
                # 0.35s blackout vacuum directly before the 13.67s "LET'S GO!" drop
                vacuum_k = 1.0
                if (theme.drop_sec - 0.35) <= t < theme.drop_sec:
                    vacuum_k = max(0.06, 1.0 - (t - (theme.drop_sec - 0.35)) / 0.24)

                bg_half = base_bg * (0.48 + 0.55 * act_energy)
                # Rolling velvet/gold low haze
                bg_half[:, :, 0] += (18.0 + 34.0 * mist) * floor_band * act_energy
                bg_half[:, :, 1] += (26.0 + 42.0 * mist) * floor_band * act_energy
                bg_half[:, :, 2] += (42.0 + 62.0 * mist) * floor_band * act_energy
                bg_half += p_col[None, None, :] * (rad_glow_mask[:, :, None] * (0.14 + 0.32 * kick + 0.22 * chorus) * act_energy)

                beam_half = np.zeros((HALF_H, HALF_W, 3), dtype=np.float32)
                n_beams = 6 if is_dropped else 4
                for k_r in range(n_beams):
                    anchor_x = int(HALF_W * (0.08 + 0.84 * (k_r / max(1, n_beams - 1))))
                    sweep = math.sin(t * (0.95 if is_dropped else 0.52) + k_r * 1.15)
                    bot_x = int(HALF_W * 0.5 + sweep * HALF_W * (0.58 if is_dropped else 0.38))
                    w_bot = 34 if is_dropped else 24
                    pts = np.array(
                        [[anchor_x - 8, -10], [anchor_x + 8, -10], [bot_x + w_bot, HALF_H + 10], [bot_x - w_bot, HALF_H + 10]],
                        dtype=np.int32,
                    )
                    col_b = p_col if (k_r % 2 == 0) else s_col
                    amp = (0.28 + 0.34 * kick + 0.16 * snare) if is_dropped else (0.18 + 0.22 * act_energy)
                    cv2.fillConvexPoly(beam_half, pts, tuple(float(v) * amp for v in col_b))
                beam_half = cv2.GaussianBlur(beam_half, (0, 0), sigmaX=11.0, sigmaY=11.0)
                comb_half = np.clip((bg_half + beam_half) * vacuum_k, 0, 255).astype(np.uint8)
                frame = cv2.resize(comb_half, (WIDTH, HEIGHT), interpolation=cv2.INTER_LINEAR)

                fx_layer = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)
                # Curved Sphere dome architectural horizon arcs
                cx_s, cy_s = WIDTH // 2, 505
                arc_k = (0.42 + 0.58 * act_energy) * vacuum_k
                if is_dropped:
                    # Drop shockwave ring expanding out from JENNA
                    dt_d = t - theme.drop_sec
                    if 0.0 <= dt_d < 1.15:
                        p_sw = dt_d / 1.15
                        rx_sw = int(320 + p_sw * 920)
                        ry_sw = int(190 + p_sw * 540)
                        a_sw = max(0.0, (1.0 - p_sw) ** 1.5)
                        sw_col = tuple(int(v * a_sw) for v in theme.accent_bgr)
                        cv2.ellipse(fx_layer, (cx_s, cy_s), (rx_sw, ry_sw), 0, 0, 360, sw_col, max(2, int(8 * a_sw)), cv2.LINE_AA)

                    for ring_i, (rx0, ry0, thick) in enumerate(((560, 255, 3), (680, 315, 2), (820, 380, 2))):
                        pulse_r = int(22 * kick + 12 * chorus) * (ring_i + 1) // 2
                        rc_base = theme.primary_bgr if ring_i % 2 == 0 else theme.secondary_bgr
                        rc = tuple(min(255, int(v * (0.45 + 0.45 * kick))) for v in rc_base)
                        cv2.ellipse(fx_layer, (cx_s, cy_s), (rx0 + pulse_r, ry0 + pulse_r // 2), 0, 0, 360, rc, thick, cv2.LINE_AA)

                    # Wide curved Sphere floor reflection arc along bottom stage edge
                    floor_col = tuple(min(255, int(v * (0.40 + 0.45 * chorus))) for v in theme.primary_bgr)
                    cv2.ellipse(fx_layer, (cx_s, 1185), (1080, 240 + int(24 * kick)), 0, 180, 360, floor_col, 4, cv2.LINE_AA)
                    particles.step_and_draw(fx_layer, f, t, kick, snare, chorus)
                else:
                    # Act 1 & 2 breathing Sphere monolith halo converging smoothly toward the drop
                    shrink = 1.0 - 0.16 * pre_prog
                    rx_p = int(600 * shrink + 18 * drum_pulse)
                    ry_p = int(260 * shrink + 10 * drum_pulse)
                    rc1 = tuple(min(255, int(v * arc_k)) for v in theme.primary_bgr)
                    rc2 = tuple(min(255, int(v * arc_k * 0.72)) for v in theme.secondary_bgr)
                    cv2.ellipse(fx_layer, (cx_s, cy_s), (rx_p, ry_p), 0, 0, 360, rc1, 3, cv2.LINE_AA)
                    cv2.ellipse(fx_layer, (cx_s, cy_s), (int(rx_p * 1.18), int(ry_p * 1.18)), 0, 0, 360, rc2, 2, cv2.LINE_AA)
                    particles.step_and_draw(fx_layer, f, t, kick * 0.3, snare * 0.2, 0.15)

                soft_glow = cv2.GaussianBlur(fx_layer, (0, 0), sigmaX=9.0, sigmaY=9.0)
                frame = cv2.add(frame, cv2.addWeighted(fx_layer, 0.92, soft_glow, 0.62, 0))

                bg_u16 = frame.astype(np.uint16)
                if is_dropped:
                    frame = np.clip((bg_u16 * inv_alpha) // 255 + fg_prem, 0, 255).astype(np.uint8)
                    dt_drop = t - theme.drop_sec
                    if 0.0 <= dt_drop < 0.24:
                        fk = ((1.0 - dt_drop / 0.24) ** 2) * 0.56
                        fc_gold = np.array([150.0, 218.0, 255.0], dtype=np.float32)
                        frame = np.clip(frame.astype(np.float32) + fc_gold[None, None, :] * fk, 0, 255).astype(np.uint8)
                else:
                    vis_k = max(0.25, vacuum_k)
                    sil_fg = (fg_pre.astype(np.float32) * vis_k).astype(np.uint16)
                    sil_inv = (255.0 - (255.0 - inv_pre.astype(np.float32)) * vis_k).astype(np.uint16)
                    frame = np.clip((bg_u16 * sil_inv) // 255 + sil_fg, 0, 255).astype(np.uint8)

                if t < 0.35:
                    frame = (frame.astype(np.float32) * (t / 0.35)).astype(np.uint8)
                elif (dur_sec - t) < 1.3:
                    frame = (frame.astype(np.float32) * max(0.0, (dur_sec - t) / 1.3)).astype(np.uint8)

                proc.stdin.write(frame.tobytes())
                if (f + 1) % 300 == 0 or (f + 1) == n_frames:
                    print(f"  {theme.id}: {f + 1}/{n_frames}", flush=True)
                continue

            bg_half = base_bg.copy()
            if is_dropped:
                pulse_boost = 0.20 + 0.55 * kick + 0.25 * chorus
            else:
                bg_half *= (0.45 + 0.45 * pre_prog)
                pulse_boost = 0.06 + 0.18 * pre_prog + 0.45 * drum_pulse
            bg_half += p_col[None, None, :] * (rad_glow_mask[:, :, None] * pulse_boost * 0.45)

            beam_half = np.zeros((HALF_H, HALF_W, 3), dtype=np.float32)
            if theme.style == "pink_pop":
                # 130 BPM disco-ball rotating rays from top center
                beat_rad = t * (theme.bpm / 60.0) * 0.65
                for k_r in range(6):
                    ang = -0.85 + 0.34 * k_r + 0.14 * math.sin(beat_rad + k_r * 0.9)
                    x_bot = int(HALF_W * 0.5 + math.tan(ang) * HALF_H * 1.15)
                    w_bot = 36
                    pts = np.array(
                        [[HALF_W // 2 - 12, -10], [HALF_W // 2 + 12, -10], [x_bot + w_bot, HALF_H + 10], [x_bot - w_bot, HALF_H + 10]],
                        dtype=np.int32,
                    )
                    c_ray = p_col if (k_r % 2 == 0) else s_col
                    cv2.fillConvexPoly(beam_half, pts, tuple(float(v) * (0.24 + 0.22 * kick) for v in c_ray))
            elif theme.style == "prism":
                # Clean architectural diagonal glass-prism refraction bands
                for k_r in range(4):
                    sweep = (t * 0.16 + k_r * 0.25) % 1.0
                    x_top = int(-120 + sweep * (HALF_W + 240))
                    pts = np.array(
                        [[x_top - 28, 0], [x_top + 28, 0], [x_top + 145, HALF_H], [x_top + 85, HALF_H]],
                        dtype=np.int32,
                    )
                    hue_idx = int(((k_r * 46) + int(t * 24)) % 256)
                    c_prism = hsv_lut[hue_idx] * 255.0
                    cv2.fillConvexPoly(beam_half, pts, tuple(float(v) * (0.18 + 0.16 * chorus) for v in c_prism))
            else:
                # Dual sweeping top-corner arena spotlights
                for side, sign, col_b in ((0, 1, p_col), (1, -1, s_col)):
                    sx = 45 if side == 0 else (HALF_W - 45)
                    sw_target = int(HALF_W * 0.5 + sign * 110 * math.sin(t * 0.72 + side * 1.6))
                    pts = np.array(
                        [[sx - 10, -8], [sx + 10, -8], [sw_target + 88, HALF_H + 8], [sw_target - 88, HALF_H + 8]],
                        dtype=np.int32,
                    )
                    cv2.fillConvexPoly(beam_half, pts, tuple(float(v) * (0.30 + 0.28 * kick) for v in col_b))

            if not is_dropped:
                beam_half *= (0.26 + 0.34 * pre_prog + 0.65 * drum_pulse)

            beam_half = cv2.GaussianBlur(beam_half, (0, 0), sigmaX=12.0, sigmaY=12.0)
            comb_half = np.clip(bg_half + beam_half, 0, 255).astype(np.uint8)
            frame = cv2.resize(comb_half, (WIDTH, HEIGHT), interpolation=cv2.INTER_LINEAR)

            # 2. Crisp 1080p additive glow layer (halo ring + post-drop spectrum bars + particles)
            fx_layer = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)

            # Audio-reactive central spotlight halo ring (wider for long headlines like JARED & MARK)
            if is_dropped:
                halo_r = int(282 + 28 * kick + 14 * chorus)
                halo_col1 = tuple(int(v * (0.55 + 0.45 * kick)) for v in theme.primary_bgr)
                halo_col2 = tuple(int(v * (0.40 + 0.45 * snare)) for v in theme.secondary_bgr)
            else:
                halo_r = int(235 + 47 * pre_prog + 18 * drum_pulse)
                k_pre = 0.25 + 0.40 * pre_prog + 0.55 * drum_pulse
                halo_col1 = tuple(min(255, int(v * k_pre)) for v in theme.primary_bgr)
                halo_col2 = tuple(min(255, int(v * (k_pre * 0.85))) for v in theme.secondary_bgr)
            cv2.ellipse(fx_layer, (cx_stage, 468), (int(halo_r * halo_mult1), int(halo_r * 0.78)), 0, 0, 360, halo_col1, 4, cv2.LINE_AA)
            cv2.ellipse(fx_layer, (cx_stage, 468), (int(halo_r * halo_mult2), int(halo_r * 0.83)), 0, 0, 360, halo_col2, 2, cv2.LINE_AA)

            if is_dropped:
                # Mirrored 32-band symmetric equalizer + reflection + peak caps
                peak_caps = np.maximum(bands, peak_caps * 0.945 - 0.004)
                step_x = bar_w + bar_gap
                for b in range(n_half):
                    val = float(bands[b])
                    cap = float(peak_caps[b])
                    h_px = max(6, int(val * 195.0))
                    cap_y = y_eq - max(8, int(cap * 195.0)) - 6
                    frac = float(b) / float(n_half - 1)
                    if theme.style == "prism":
                        col_rgb = hsv_lut[int((b * 6 + int(t * 28)) % 256)] * (195.0 + 60.0 * val)
                        b_col = (int(col_rgb[0]), int(col_rgb[1]), int(col_rgb[2]))
                    else:
                        b_col = (
                            int(theme.primary_bgr[0] * (1.0 - frac) + theme.secondary_bgr[0] * frac),
                            int(theme.primary_bgr[1] * (1.0 - frac) + theme.secondary_bgr[1] * frac),
                            int(theme.primary_bgr[2] * (1.0 - frac) + theme.secondary_bgr[2] * frac),
                        )
                    r_col = tuple(int(c * 0.28) for c in b_col)
                    cap_col = theme.accent_bgr

                    for dir_sign in (-1, 1):
                        x_mid = cx_stage + dir_sign * ((b * step_x) + step_x // 2)
                        x0 = x_mid - bar_w // 2
                        x1 = x_mid + bar_w // 2
                        cv2.rectangle(fx_layer, (x0, y_eq - h_px), (x1, y_eq), b_col, -1)
                        # Peak cap
                        cv2.rectangle(fx_layer, (x0, cap_y), (x1, cap_y + 3), cap_col, -1)
                        # Stage floor reflection
                        ref_h = max(4, int(h_px * 0.34))
                        cv2.rectangle(fx_layer, (x0, y_eq + 6), (x1, y_eq + 6 + ref_h), r_col, -1)

                # Particles / Firework blooms
                particles.step_and_draw(fx_layer, f, t, kick, snare, chorus)

            # Soft glow pass + crisp add
            soft_glow = cv2.GaussianBlur(fx_layer, (0, 0), sigmaX=7.0, sigmaY=7.0)
            frame = cv2.add(frame, cv2.addWeighted(fx_layer, 0.92, soft_glow, 0.55, 0))

            # 3. Composite pre-rendered razor-sharp PIL typography plate (pre-drop eyebrow/footer -> post-drop hero)
            bg_u16 = frame.astype(np.uint16)
            if is_dropped:
                frame = np.clip((bg_u16 * inv_alpha) // 255 + fg_prem, 0, 255).astype(np.uint8)
                dt_drop = t - theme.drop_sec
                if 0.0 <= dt_drop < 0.22:
                    flash_k = ((1.0 - dt_drop / 0.22) ** 2) * 0.48
                    flash_col = np.array(
                        [220.0 + 35.0 * theme.primary_bgr[c] / 255.0 for c in range(3)],
                        dtype=np.float32,
                    )
                    frame = np.clip(frame.astype(np.float32) + flash_col[None, None, :] * flash_k, 0, 255).astype(np.uint8)
            else:
                frame = np.clip((bg_u16 * inv_pre) // 255 + fg_pre, 0, 255).astype(np.uint8)

            # 4. Gentle entrance fade-in (0.35s) and show tail fade-out (1.0s)
            if t < 0.35:
                k_fade = t / 0.35
                frame = (frame.astype(np.float32) * k_fade).astype(np.uint8)
            elif (dur_sec - t) < 1.0:
                k_fade = max(0.0, (dur_sec - t) / 1.0)
                frame = (frame.astype(np.float32) * k_fade).astype(np.uint8)

            proc.stdin.write(frame.tobytes())
            if (f + 1) % 300 == 0 or (f + 1) == n_frames:
                print(f"  {theme.id}: {f + 1}/{n_frames}", flush=True)

        proc.stdin.close()
        rc = proc.wait(timeout=180)
        err_thread.join(timeout=5)
        stderr_bytes = b"".join(stderr_chunks)
        if rc != 0 or not tmp_mp4.is_file() or tmp_mp4.stat().st_size < 10_000:
            err = stderr_bytes.decode("utf-8", errors="ignore")[-400:]
            raise RuntimeError(f"FFmpeg encode failed ({theme.id}): {err}")
        tmp_mp4.replace(out_mp4)
        print(f"OK {theme.id}: {out_mp4} ({out_mp4.stat().st_size / (1024*1024):.2f} MB, {dur_sec:.2f}s)", flush=True)
        return out_mp4
    finally:
        if proc.stdin is not None and not proc.stdin.closed:
            try:
                proc.stdin.close()
            except Exception:
                pass
        if proc.poll() is None:
            try:
                proc.kill()
                proc.wait(timeout=5)
            except Exception:
                pass
        err_thread.join(timeout=2)
        if tmp_mp4.is_file():
            try:
                tmp_mp4.unlink()
            except Exception:
                pass


def main() -> None:
    import sys

    only = ""
    args = sys.argv[1:]
    if "--only" in args:
        idx = args.index("--only")
        if idx + 1 < len(args):
            only = args[idx + 1].strip().lower()
    for theme in THEMES:
        if only and theme.id.lower() != only:
            continue
        render_theme_video(theme)


if __name__ == "__main__":
    main()
