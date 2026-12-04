"""Unit tests for Dual-Mic stereo NLMS DSP, acoustic metrics & Flask API routes."""

from __future__ import annotations

import json
import math
from pathlib import Path
import tempfile
import unittest
import wave

import numpy as np

from server.armory_cam.armory_cam_server import ArmoryCamService, create_app
from server.armory_cam.dual_mic_dsp import analyze_stereo_clip, nlms_cancel, summarize_ab_clips


def _write_stereo_wav(path: Path, sr: int, left: np.ndarray, right: np.ndarray) -> Path:
    n = min(len(left), len(right))
    interleaved = np.empty(2 * n, dtype="<i2")
    interleaved[0::2] = np.round(np.clip(left[:n], -1.0, 0.9999) * 32767.0).astype("<i2")
    interleaved[1::2] = np.round(np.clip(right[:n], -1.0, 0.9999) * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(interleaved.tobytes())
    return path


class DualMicDspTests(unittest.TestCase):
    def test_nlms_cancels_correlated_noise_while_preserving_voice(self) -> None:
        sr = 16000
        t = np.arange(sr * 3, dtype=np.float64) / sr
        rng = np.random.default_rng(42)

        # Far-field gym music/noise (correlated multi-tone + band noise arriving with 3-sample delay on L)
        room_base = (
            0.16 * np.sin(2.0 * math.pi * 180.0 * t)
            + 0.12 * np.sin(2.0 * math.pi * 420.0 * t)
            + 0.06 * rng.normal(0.0, 1.0, len(t))
        )
        noise_ref = 0.92 * room_base
        noise_pri = np.concatenate([np.zeros(3), 0.85 * room_base[:-3]])

        # Near-field voice burst in middle 1s (stronger +8 dB on mouth-facing MK1 vs shadowed MK2)
        voice = np.zeros_like(t)
        speech_mask = (t >= 1.2) & (t <= 2.1)
        voice[speech_mask] = 0.28 * np.sin(2.0 * math.pi * 520.0 * t[speech_mask]) + 0.14 * np.sin(
            2.0 * math.pi * 2400.0 * t[speech_mask]
        )

        left = noise_pri + voice
        right = noise_ref + 0.22 * voice  # 13 dB mouth voice attenuation on MK2

        cleaned, stats = nlms_cancel(left, right, sr=sr)
        self.assertEqual(len(cleaned), len(left))
        self.assertGreaterEqual(stats["nlmsNoiseFloorGainDb"], 6.0)
        self.assertGreater(stats["voicePreservedDb"], -4.5)

    def test_analyze_stereo_clip_and_flask_endpoints(self) -> None:
        sr = 16000
        t = np.arange(sr * 2, dtype=np.float64) / sr
        left = 0.20 * np.sin(2.0 * math.pi * 320.0 * t) + 0.18 * np.sin(2.0 * math.pi * 3200.0 * t)
        right = 0.18 * np.sin(2.0 * math.pi * 320.0 * t) + 0.04 * np.sin(2.0 * math.pi * 3200.0 * t)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ab_dir = root / "dual_mic_ab"
            ab_dir.mkdir(parents=True, exist_ok=True)
            wav_p = ab_dir / "20261204_150000_d2_music_voice.wav"
            _write_stereo_wav(wav_p, sr, left, right)

            stats = analyze_stereo_clip(wav_p, condition="music_voice", lid="d2", write_cleaned_wav=True)
            self.assertTrue(stats["rightActive"])
            self.assertGreater(stats["hfShadow2to6kDb"], 8.0)
            self.assertGreater(stats["lowNoiseCoherence"], 0.70)
            self.assertEqual(stats["cleanedFile"], "20261204_150000_d2_music_voice_nlms.wav")
            self.assertTrue((ab_dir / stats["cleanedFile"]).is_file())
            wav_p.with_suffix(".json").write_text(json.dumps(stats), encoding="utf-8")

            summary = summarize_ab_clips([stats])
            self.assertIn("d2", summary)
            self.assertEqual(summary["d2"]["count"], 1)

            svc = ArmoryCamService(root_dir=root, voice_autostart=False, share_publish_enabled=False)
            app = create_app(svc)
            client = app.test_client()

            r_list = client.get("/api/clicker/dual-mic/clips")
            self.assertEqual(r_list.status_code, 200)
            payload = r_list.get_json()
            self.assertTrue(payload["ok"])
            self.assertEqual(len(payload["clips"]), 1)

            r_aud = client.get(f"/api/clicker/dual-mic/audio/{wav_p.name}")
            self.assertEqual(r_aud.status_code, 200)
            r_aud.close()

            r_bad = client.get("/api/clicker/dual-mic/audio/..%2Fclicker_state.json")
            self.assertEqual(r_bad.status_code, 400)

            r_del = client.delete(f"/api/clicker/dual-mic/clips/{wav_p.name}")
            self.assertEqual(r_del.status_code, 200)
            self.assertFalse(wav_p.exists())
            self.assertFalse((ab_dir / stats["cleanedFile"]).exists())


if __name__ == "__main__":
    unittest.main()
