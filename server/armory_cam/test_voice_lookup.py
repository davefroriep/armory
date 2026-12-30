"""Unit & integration tests for Jarvis live web lookup (`voice_lookup.py`, `room_voice.py`, `armory_cam_server.py`)."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest

import numpy as np

THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

import armory_cam_server as acs  # noqa: E402
import room_voice as rv  # noqa: E402
import voice_lookup as vl  # noqa: E402


class TestVoiceLookupParsing(unittest.TestCase):
    def test_explicit_prefixes_parse_queries(self) -> None:
        cases = [
            ("Hey Jarvis, lookup what's tomorrow's weather in Toms River?", "lookup", "what's tomorrow's weather in Toms River?"),
            ("Hey Jarvis, look up why birds fly south", "look up", "why birds fly south"),
            ("Hey Jarvis, google when is the next Rangers game", "google", "when is the next Rangers game"),
            ("Hey Jarvis, search what is the boiling point of ethanol", "search", "what is the boiling point of ethanol"),
            ("Hey Jarvis, search for best steak temperature medium rare", "search for", "best steak temperature medium rare"),
            ("Hey Jarvis, please can you google how many ounces in a liter thanks", "google", "how many ounces in a liter"),
            ("Hey Jarvis, web search Toms River recycling schedule", "web search", "Toms River recycling schedule"),
            ("Hey Jarvis, ask gemini who won the Super Bowl", "ask gemini", "who won the Super Bowl"),
            ("Hey Jarvis, ask google about creatine loading", "ask google about", "creatine loading"),
            ("Hey Jarvis, hey Jarvis, google Toms River tide chart", "google", "Toms River tide chart"),
        ]
        for raw, exp_pref, exp_q in cases:
            with self.subTest(raw=raw):
                res = vl.parse_lookup_voice_command(raw, wake_word="hey jarvis")
                self.assertIsNotNone(res)
                assert res is not None
                self.assertEqual(res["action"], "query")
                self.assertEqual(res["prefix"], exp_pref)
                self.assertEqual(res["query"], exp_q)

    def test_bare_prefixes_enter_await_query(self) -> None:
        for raw in (
            "Hey Jarvis, look up",
            "Hey Jarvis, lookup.",
            "Hey Jarvis, look something up",
            "Hey Jarvis, look something up for me",
            "Hey Jarvis, look something up please",
            "Hey Jarvis, can you look something up for me please",
            "Hey Jarvis, look up something real quick",
            "Hey Jarvis, google",
            "Hey Jarvis, google something",
            "Hey Jarvis, google something for me",
            "Hey Jarvis, search",
            "Hey Jarvis, search something",
            "Hey Jarvis, search for something please",
            "Hey Jarvis, please search for",
        ):
            with self.subTest(raw=raw):
                res = vl.parse_lookup_voice_command(raw, wake_word="hey jarvis")
                self.assertIsNotNone(res)
                assert res is not None
                self.assertEqual(res["action"], "await_query")
                self.assertEqual(res["query"], "")

    def test_resolve_best_live_model_prefers_newest_ga(self) -> None:
        fake = [
            ("models/gemini-2.5-flash-native-audio-latest", ["bidiGenerateContent"]),
            ("models/gemini-3.8-live", ["bidiGenerateContent"]),
            ("models/gemini-4-live", ["bidiGenerateContent"]),
            ("models/gemini-4-live-translate", ["bidiGenerateContent"]),
            ("models/gemini-4.5-live-preview", ["bidiGenerateContent"]),
            ("models/gemini-3.8-live-extended-thinking", ["bidiGenerateContent"]),
        ]
        self.assertEqual(vl.resolve_best_live_model(list_models_fn=lambda: fake), "gemini-4.5-live-preview")
        fake_ga = [
            ("models/gemini-3.8-live", ["bidiGenerateContent"]),
            ("models/gemini-4-live", ["bidiGenerateContent"]),
            ("models/gemini-4-live-preview", ["bidiGenerateContent"]),
        ]
        self.assertEqual(vl.resolve_best_live_model(list_models_fn=lambda: fake_ga), "gemini-4-live")

    def test_gym_and_room_commands_do_not_trigger_lookup(self) -> None:
        for raw in (
            "Hey Jarvis, 225 for 8",
            "Hey Jarvis, done",
            "Hey Jarvis, open the gym",
            "Hey Jarvis, close the gym",
            "Hey Jarvis, music mode",
            "Hey Jarvis, next song",
            "Hey Jarvis, what song is this",
            "Hey Jarvis, play Metallica",
            "Hey Jarvis, run diagnostics",
            "Hey Jarvis, record this",
            "Hey Jarvis, set volume to 50",
            "Hey Jarvis, cancel",
        ):
            with self.subTest(raw=raw):
                self.assertIsNone(vl.parse_lookup_voice_command(raw, wake_word="hey jarvis"))


class TestVoiceLookupSanitizerAndApi(unittest.TestCase):
    def test_sanitize_lookup_speech(self) -> None:
        raw = (
            "### Forecast\n"
            "- Tomorrow in **Toms River**: high of 45°F with a 20% chance of rain [1, 2].\n"
            "- Winds & gusts around 10 mph. See [NOAA](https://weather.gov/phi) or https://example.com/foo"
        )
        clean = vl.sanitize_lookup_speech(raw)
        self.assertNotIn("**", clean)
        self.assertNotIn("###", clean)
        self.assertNotIn("[1", clean)
        self.assertNotIn("https://", clean)
        self.assertIn("45 degrees", clean)
        self.assertIn("20 percent", clean)
        self.assertIn("Winds and gusts", clean)
        self.assertTrue(clean.endswith("."))

    def test_sanitize_truncates_cleanly_at_sentence_boundary(self) -> None:
        long_txt = (
            "Birds migrate south mainly because food sources like insects and nectar disappear in winter. "
            "Shorter daylight hours trigger hormonal changes that signal when to leave. "
            "They navigate using Earth's magnetic field, the sun, stars, and familiar landmarks. "
            "Some species even travel thousands of miles nonstop over open ocean without landing once."
        )
        clean = vl.sanitize_lookup_speech(long_txt, max_chars=210)
        self.assertLessEqual(len(clean), 210)
        self.assertTrue(clean.endswith("."))
        self.assertIn("signal when to leave.", clean)

    def test_run_voice_web_lookup_grounded_with_alt_queries(self) -> None:
        captured: dict[str, object] = {}

        def fake_post(url: str, payload: dict, timeout_sec: float) -> tuple[int, str]:
            captured["url"] = url
            captured["payload"] = payload
            captured["timeout"] = timeout_sec
            body = {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": "Tomorrow in **Toms River** looks partly cloudy with a high near 44°F and a low of 29°F [1]."
                                }
                            ]
                        },
                        "groundingMetadata": {
                            "webSearchQueries": ["Toms River NJ weather tomorrow"]
                        },
                    }
                ]
            }
            return 200, json.dumps(body)

        with tempfile.TemporaryDirectory() as td:
            sec = Path(td) / "tts_secrets.json"
            sec.write_text(json.dumps({"geminiKey": "test-fake-key"}), encoding="utf-8")
            res = vl.run_voice_web_lookup(
                "what's tomorrow's weather in Toms River",
                alt_queries=("what's tomorrow's weather in Tom's River",),
                secrets_path=sec,
                http_post_fn=fake_post,
                now_local=datetime(2026, 12, 29, 22, 30),
            )

        self.assertTrue(res["ok"])
        self.assertTrue(res["grounded"])
        self.assertEqual(res["voice"], vl.LOOKUP_TTS_VOICE)
        self.assertTrue(res["rawNumbers"])
        self.assertTrue(res["noCache"])
        self.assertIn("44 degrees", res["speech"])
        self.assertNotIn("**", res["speech"])
        self.assertIn("gemini-flash-latest:generateContent", str(captured["url"]))
        payload = captured["payload"]
        assert isinstance(payload, dict)
        self.assertEqual(payload["tools"], [{"google_search": {}}])
        self.assertEqual(payload["generationConfig"]["thinkingConfig"], {"thinkingBudget": 0})
        sys_txt = payload["systemInstruction"]["parts"][0]["text"]
        self.assertIn("December 29, 2026", sys_txt)
        self.assertIn("Toms River, New Jersey", sys_txt)
        usr_txt = payload["contents"][0]["parts"][0]["text"]
        self.assertIn("Tom's River", usr_txt)
        self.assertIn("Toms River", usr_txt)

    def test_run_voice_web_lookup_retries_without_thinking_config_on_400(self) -> None:
        calls: list[dict] = []

        def fake_post(url: str, payload: dict, timeout_sec: float) -> tuple[int, str]:
            calls.append(payload)
            if len(calls) == 1:
                return 400, json.dumps({"error": {"message": "thinkingConfig not supported"}})
            return 200, json.dumps({
                "candidates": [{"content": {"parts": [{"text": "Birds migrate south to find food and warmer breeding grounds."}]}}]
            })

        with tempfile.TemporaryDirectory() as td:
            sec = Path(td) / "tts_secrets.json"
            sec.write_text(json.dumps({"geminiKey": "test-fake-key"}), encoding="utf-8")
            res = vl.run_voice_web_lookup("why birds fly south", secrets_path=sec, http_post_fn=fake_post)

        self.assertTrue(res["ok"])
        self.assertEqual(len(calls), 2)
        self.assertIn("thinkingConfig", calls[0]["generationConfig"])
        self.assertNotIn("thinkingConfig", calls[1]["generationConfig"])

    def test_streaming_lookup_skips_abbreviations_and_falls_back_to_live(self) -> None:
        # Must NOT split on "Vol." or "Dr." or "3.5"
        s = "Big Bootie Mix Vol. 28 isn't dated yet. Expect it around May 2027."
        brk = vl.find_safe_sentence_break(s)
        self.assertGreater(brk, 0)
        self.assertEqual(s[:brk].strip(), "Big Bootie Mix Vol. 28 isn't dated yet.")
        self.assertEqual(vl.find_safe_sentence_break("Big Bootie Mix Vol. 28 is coming soon"), -1)

        sent_log: list[str] = []

        def fake_stream(model_id: str, sys_p: str, usr_p: str, use_thinking: bool, to: float):
            self.assertEqual(model_id, vl.LOOKUP_MODEL)
            self.assertFalse(use_thinking)
            yield "Big Bootie Mix Vol. "
            yield "28 isn't dated yet. "
            yield "They usually premiere at Big Bootie Land in May."

        with tempfile.TemporaryDirectory() as td:
            sec = Path(td) / "tts_secrets.json"
            sec.write_text(json.dumps({"geminiKey": "test-fake-key"}), encoding="utf-8")
            res = vl.run_voice_streaming_lookup(
                "when is the next big bootie mix expected to drop?",
                secrets_path=sec,
                on_sentence=lambda txt: (sent_log.append(txt) or True),
                stream_chunks_fn=fake_stream,
            )
            self.assertTrue(res["ok"])
            self.assertTrue(res["handledAudio"])
            self.assertEqual(len(sent_log), 2)
            self.assertEqual(sent_log[0], "Big Bootie Mix Vol. 28 isn't dated yet.")
            self.assertIn("Big Bootie Land", sent_log[1])

            # If ElevenLabs TTS returns False on sentence 1 (e.g. quota exhausted), fall back to Gemini Live
            fb_called: list[str] = []
            res_fb = vl.run_voice_streaming_lookup(
                "why birds fly south",
                secrets_path=sec,
                on_sentence=lambda _txt: False,
                stream_chunks_fn=fake_stream,
                live_fallback_fn=lambda q, **kw: (fb_called.append(q) or {"ok": True, "handledAudio": True, "speech": ""}),
            )
            self.assertTrue(res_fb["ok"])
            self.assertTrue(res_fb["handledAudio"])
            self.assertEqual(fb_called, ["why birds fly south"])

    def test_run_voice_live_lookup_streams_and_falls_back_cleanly(self) -> None:
        emitted: list[tuple[int, int]] = []

        def fake_live(**kw):
            cb = kw.get("on_pcm_segment")
            if callable(cb):
                cb(np.zeros(24000 * 2, dtype=np.float32), 24000)
                cb(np.zeros(24000 * 2, dtype=np.float32), 24000)
            return {
                "ok": True,
                "model": "gemini-4-live",
                "voice": "Umbriel",
                "connectMs": 950,
                "ttfaMs": 890,
                "latencyMs": 4200,
                "audioSec": 4.0,
                "segmentsEmitted": 2,
                "pcm": np.zeros(0, dtype=np.float32),
                "sr": 24000,
                "transcript": "Tomorrow in Toms River looks sunny and 44 degrees.",
                "grounded": True,
                "searchQueries": ["Toms River weather tomorrow"],
            }

        with tempfile.TemporaryDirectory() as td:
            sec = Path(td) / "tts_secrets.json"
            sec.write_text(json.dumps({"geminiKey": "test-fake-key"}), encoding="utf-8")
            res = vl.run_voice_live_lookup(
                "what's tomorrow's weather in Toms River",
                secrets_path=sec,
                on_pcm_segment=lambda arr, sr: emitted.append((arr.size, sr)),
                live_runner_fn=fake_live,
            )
            self.assertTrue(res["ok"])
            self.assertTrue(res["handledAudio"])
            self.assertEqual(res["speech"], "")
            self.assertEqual(len(emitted), 2)
            self.assertIn("Toms River", res["ackText"])

            # Fallback when Live errors before emitting audio
            def broken_live(**kw):
                raise RuntimeError("ws closed")

            fb = vl.run_voice_live_lookup(
                "why birds fly south",
                secrets_path=sec,
                on_pcm_segment=lambda arr, sr: emitted.append((arr.size, sr)),
                live_runner_fn=broken_live,
                fallback_lookup_fn=lambda q, **kw: {"ok": True, "speech": "Fallback answer.", "voice": vl.LOOKUP_TTS_VOICE},
            )
            self.assertTrue(fb["ok"])
            self.assertEqual(fb["speech"], "Fallback answer.")

    def test_run_voice_web_lookup_error_returns_honest_speech(self) -> None:
        def fake_timeout(url: str, payload: dict, timeout_sec: float) -> tuple[int, str]:
            raise TimeoutError("timed out")

        with tempfile.TemporaryDirectory() as td:
            sec = Path(td) / "tts_secrets.json"
            sec.write_text(json.dumps({"geminiKey": "test-fake-key"}), encoding="utf-8")
            res = vl.run_voice_web_lookup("test query", secrets_path=sec, http_post_fn=fake_timeout)
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "timeout")
        self.assertIn("timed out", res["speech"].lower())

    def test_deep_search_parsing_rotation_history_and_pro_fallback(self) -> None:
        # 1) Deep Search parsing: follow-up, bare chime, and inline deep queries
        for raw in (
            "Hey Jarvis, think harder",
            "Hey Jarvis, think harder about that",
            "Hey Jarvis, dig deeper",
            "Hey Jarvis, dig deeper on that",
            "Hey Jarvis, double check that",
            "Hey Jarvis, do a deep search on that please",
            "Hey Jarvis, verify that",
        ):
            with self.subTest(followup=raw):
                res = vl.parse_lookup_voice_command(raw, wake_word="hey jarvis")
                self.assertIsNotNone(res)
                assert res is not None
                self.assertEqual(res["action"], "deep_followup")
                self.assertTrue(res["deep"])

        for raw in (
            "Hey Jarvis, deep search",
            "Hey Jarvis, do a deep search",
            "Hey Jarvis, deep search something for me please",
            "Hey Jarvis, research something",
            "Hey Jarvis, deep lookup",
        ):
            with self.subTest(await_deep=raw):
                res = vl.parse_lookup_voice_command(raw, wake_word="hey jarvis")
                self.assertIsNotNone(res)
                assert res is not None
                self.assertEqual(res["action"], "await_deep_query")
                self.assertTrue(res["deep"])

        for raw, exp_q in (
            ("Hey Jarvis, deep search when is Big Bootie Mix 28 dropping", "when is Big Bootie Mix 28 dropping"),
            ("Hey Jarvis, do a deep search on creatine monohydrate vs HCL", "creatine monohydrate vs HCL"),
            ("Hey Jarvis, research Norwegian 4 by 4 heart rate targets", "Norwegian 4 by 4 heart rate targets"),
            ("Hey Jarvis, think hard about RTX 5060 Ti 16 GB vs 4070", "RTX 5060 Ti 16 GB vs 4070"),
        ):
            with self.subTest(deep_q=raw):
                res = vl.parse_lookup_voice_command(raw, wake_word="hey jarvis")
                self.assertIsNotNone(res)
                assert res is not None
                self.assertEqual(res["action"], "deep_query")
                self.assertTrue(res["deep"])
                self.assertEqual(res["query"], exp_q)

        # 2) Rotating Beat-1 acks never repeat back-to-back and cover full pools
        fast_seq = [vl.pick_lookup_ack_phrase(deep=False) for _ in range(len(vl.LOOKUP_ACK_PHRASES) + 2)]
        self.assertEqual(set(fast_seq[: len(vl.LOOKUP_ACK_PHRASES)]), set(vl.LOOKUP_ACK_PHRASES))
        for a, b in zip(fast_seq, fast_seq[1:]):
            self.assertNotEqual(a, b)

        deep_seq = [vl.pick_lookup_ack_phrase(deep=True) for _ in range(len(vl.DEEP_LOOKUP_ACK_PHRASES) + 2)]
        self.assertEqual(set(deep_seq[: len(vl.DEEP_LOOKUP_ACK_PHRASES)]), set(vl.DEEP_LOOKUP_ACK_PHRASES))
        for a, b in zip(deep_seq, deep_seq[1:]):
            self.assertNotEqual(a, b)

        # 3) LookupHistory 5-minute TTL + recent_context
        hist = vl.LookupHistory(ttl_sec=300.0, max_items=3)
        self.assertIsNone(hist.latest(now_mono=100.0))
        hist.record("weather tomorrow", "Sunny and 45 degrees.", model="gemini-flash-latest", deep=False, now_mono=100.0)
        self.assertEqual(hist.latest(now_mono=250.0)["query"], "weather tomorrow")  # type: ignore[index]
        self.assertIsNone(hist.latest(now_mono=405.0))  # expired after >300s

        # 4) Thought-chunk stripper ignores part.thought == True
        class _P:
            def __init__(self, text: str, thought: bool = False) -> None:
                self.text = text
                self.thought = thought

        class _C:
            def __init__(self, parts: list[_P]) -> None:
                self.content = type("Cnt", (), {"parts": parts})()

        fake_chunk = type("Ch", (), {"candidates": [_C([_P("internal chain of thought", True), _P("Visible answer.", False)])]})()
        self.assertEqual(vl._extract_non_thought_chunk_text(fake_chunk), "Visible answer.")

        # 5) Deep Search uses gemini-pro-latest + thinking, fires on_before_first_sentence, and falls back to Flash if Pro errors
        events: list[str] = []
        seen_models: list[tuple[str, bool, str]] = []

        def fake_deep_stream(model_id: str, sys_p: str, usr_p: str, use_thinking: bool, to: float):
            seen_models.append((model_id, use_thinking, usr_p))
            if model_id == vl.DEEP_LOOKUP_MODEL:
                raise RuntimeError("pro transient 503")
            yield "Big Bootie Mix Volume 28 premieres May 15, 2027. "
            yield "It debuts live in Chicago."

        with tempfile.TemporaryDirectory() as td:
            sec = Path(td) / "tts_secrets.json"
            sec.write_text(json.dumps({"geminiKey": "test-fake-key"}), encoding="utf-8")
            hist2 = vl.LookupHistory()
            res_deep = vl.run_voice_streaming_lookup(
                "big bootie mix 28",
                secrets_path=sec,
                deep=True,
                escalate_from={"query": "when does big bootie mix 28 drop", "answer": "Probably May."},
                history=hist2,
                on_before_first_sentence=lambda: events.append("reduck"),
                on_sentence=lambda s: (events.append(f"tts:{s}") or True),
                stream_chunks_fn=fake_deep_stream,
            )
            self.assertTrue(res_deep["ok"])
            self.assertTrue(res_deep["deep"])
            self.assertTrue(res_deep["handledAudio"])
            self.assertEqual(seen_models[0][0], vl.DEEP_LOOKUP_MODEL)
            self.assertTrue(seen_models[0][1])
            self.assertIn("Quick answer already given: Probably May.", seen_models[0][2])
            self.assertEqual(seen_models[1][0], vl.LOOKUP_MODEL)
            self.assertTrue(seen_models[1][1])
            self.assertEqual(events[0], "reduck")
            self.assertTrue(events[1].startswith("tts:Big Bootie Mix Volume 28"))
            self.assertEqual(hist2.latest()["query"], "when does big bootie mix 28 drop")  # type: ignore[index]


class TestVoiceLookupRoomIntegration(unittest.TestCase):
    def test_one_breath_and_bare_await_lookup_flow(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            svc = acs.ArmoryCamService(root_dir=Path(td), voice_autostart=False, role="voice")
            svc.voice.cfg.wake_engine = "openwakeword"
            svc.voice.cfg.wake_word = "hey jarvis"
            svc.voice.cfg.speaker_readback = True
            svc.voice.cfg.room_command_readback = False  # Lookup MUST still speak via alwaysReadback=True

            spoken: list[tuple[str, str | None, bool, bool]] = []
            chimes: list[str] = []

            def fake_speak(
                text: str,
                *,
                speed: float = 1.0,
                no_coalesce: bool = False,
                allow_repeat: bool = False,
                voice: str | None = None,
                raw_numbers: bool = False,
                cache: bool = True,
            ) -> bool:
                spoken.append((text, voice, raw_numbers, cache))
                return True

            svc.voice.speak_confirmation = fake_speak  # type: ignore[method-assign]
            svc.voice.play_ready_chime = lambda: (chimes.append("ready") or True)  # type: ignore[method-assign]

            seen_calls: list[tuple[str, tuple[str, ...]]] = []

            def fake_lookup(query: str, *, alt_queries=(), secrets_path=None, on_sentence=None, on_pcm_segment=None, voice="", **kw):
                seen_calls.append((query, tuple(alt_queries)))
                return {
                    "ok": True,
                    "query": query,
                    "speech": "Tomorrow in Toms River will be 45 degrees and sunny.",
                    "ackText": "🌐 Tomorrow in Toms River will be 45 degrees and sunny.",
                    "voice": voice or vl.LOOKUP_TTS_VOICE,
                    "rawNumbers": True,
                    "noCache": True,
                }

            orig_lookup = acs.run_voice_streaming_lookup
            acs.run_voice_streaming_lookup = fake_lookup
            try:
                # 1) Stage-1 matcher recognizes all triggers including "look something up for me please"
                self.assertEqual(svc._match_local_voice_command_key("Hey Jarvis, look up why birds fly south"), "lookup:query")
                self.assertEqual(svc._match_local_voice_command_key("Hey Jarvis, google Toms River weather"), "lookup:query")
                self.assertEqual(svc._match_local_voice_command_key("Hey Jarvis, search 365 days in hours"), "lookup:query")
                self.assertEqual(svc._match_local_voice_command_key("Hey Jarvis, google"), "lookup:await_query")
                self.assertEqual(svc._match_local_voice_command_key("Hey Jarvis, look something up for me please"), "lookup:await_query")
                self.assertEqual(svc._match_local_voice_command_key("Hey Jarvis, google something"), "lookup:await_query")
                self.assertEqual(svc._match_local_voice_command_key("Hey Jarvis, search something"), "lookup:await_query")

                # 2) One-breath lookup with Dual-Brain alt_transcript
                ent = svc.voice._emit_transcript(
                    "Hey Jarvis, lookup what's tomorrow's weather in Toms River",
                    latency_ms=320,
                    from_oww=True,
                    oww_score=0.92,
                    alt_transcript="Hey Jarvis, lookup what's tomorrow's weather in Tom's River",
                )
                self.assertTrue(ent["localHandled"])
                self.assertEqual(len(seen_calls), 1)
                self.assertEqual(seen_calls[0][0], "what's tomorrow's weather in Toms River")
                self.assertEqual(seen_calls[0][1], ("what's tomorrow's weather in Tom's River",))
                self.assertEqual(len(spoken), 2)
                self.assertIn(spoken[0][0], vl.LOOKUP_ACK_PHRASES)
                self.assertEqual(spoken[1][0], "Tomorrow in Toms River will be 45 degrees and sunny.")
                self.assertTrue(spoken[1][2])   # raw_numbers=True
                self.assertFalse(spoken[1][3])  # cache=False

                # 3) "Hey Jarvis, look something up for me please" opens extended 12s / 900ms follow-up window
                spoken.clear()
                seen_calls.clear()
                ent_wait = svc.voice._emit_transcript(
                    "Hey Jarvis, look something up for me please",
                    latency_ms=200,
                    from_oww=True,
                    oww_score=0.95,
                )
                self.assertTrue(ent_wait["localHandled"])
                self.assertIn("ready", chimes)
                self.assertGreater(svc.voice._awaiting_lookup_query_until_ms, int(time.time() * 1000))
                self.assertGreater(svc.voice._detector._next_max_frames, 340)  # ~12s
                self.assertGreater(svc.voice._detector._next_end_silence_frames, 24)  # ~900ms

                # Follow-up long run-on sentence without repeating wake word or "look up"
                long_q = "why do birds fly south in the winter and how do they know when it is time to come back north"
                ent_fu = svc.voice._emit_transcript(long_q, latency_ms=420, from_oww=True, oww_followup=True)
                self.assertTrue(ent_fu["localHandled"])
                self.assertEqual(len(seen_calls), 1)
                self.assertEqual(seen_calls[0][0], long_q)
                self.assertEqual(svc.voice._awaiting_lookup_query_until_ms, 0)

                # 4) tier2_rescue allows long lookup sentences (>9 words) while still blocking long chatter
                seen_calls.clear()
                ent_r = svc.voice._emit_transcript(
                    "Hey Jarvis, search why do birds fly south in the winter and how do they find their way home",
                    latency_ms=300,
                    from_rescue=True,
                    rescue_score=0.98,
                )
                self.assertTrue(ent_r["localHandled"])
                self.assertEqual(len(seen_calls), 1)

                ent_chatter = svc.voice._emit_transcript(
                    "Hey Jarvis, this is a really long random television sentence with way too many words inside it",
                    latency_ms=300,
                    from_rescue=True,
                    rescue_score=0.98,
                )
                self.assertFalse(ent_chatter["emitted"])

                # 5) "Hey Jarvis, think harder" with empty history speaks clean fallback
                spoken.clear()
                svc._lookup_history.clear()
                ent_no_hist = svc.voice._emit_transcript(
                    "Hey Jarvis, think harder",
                    latency_ms=210,
                    from_oww=True,
                    oww_score=0.95,
                )
                self.assertTrue(ent_no_hist["localHandled"])
                self.assertEqual(len(spoken), 1)
                self.assertEqual(spoken[0][0], vl.NO_RECENT_LOOKUP_SPEECH)

                # 6) After a lookup is recorded, "Hey Jarvis, think harder" escalates to Pro Deep Search
                #    with rotating Deep Beat-1, releaseDuckWhileWaiting, and reacquire_wake_duck callback
                duck_log: list[str] = []
                svc.voice._wake_duck_cbs = {
                    "begin": lambda **kw: (duck_log.append("begin") or {"ducked": True}),
                    "extend": lambda *a, **kw: duck_log.append("extend"),
                    "end": lambda: (duck_log.append("end") or {"restored": True}),
                }
                svc.voice._wake_duck_held = True

                deep_captured: list[dict] = []

                def fake_deep_lookup(query: str, **kw):
                    deep_captured.append({"query": query, **kw})
                    # Simulate Beat-1 having finished and released the duck while Pro thought
                    svc.voice._wake_duck_held = False
                    if callable(kw.get("on_before_first_sentence")):
                        kw["on_before_first_sentence"]()
                    return {
                        "ok": True,
                        "deep": bool(kw.get("deep")),
                        "query": query,
                        "speech": "Verified deep answer with exact dates.",
                        "ackText": "🧠 Verified deep answer with exact dates.",
                        "rawNumbers": True,
                        "noCache": True,
                    }

                acs.run_voice_streaming_lookup = fake_deep_lookup
                svc._lookup_history.record(
                    "when is Big Bootie Mix 28 dropping",
                    "Not announced yet.",
                    model=vl.LOOKUP_MODEL,
                    deep=False,
                )
                spoken.clear()
                ent_esc = svc.voice._emit_transcript(
                    "Hey Jarvis, dig deeper on that",
                    latency_ms=220,
                    from_oww=True,
                    oww_score=0.95,
                )
                self.assertTrue(ent_esc["localHandled"])
                self.assertEqual(len(deep_captured), 1)
                self.assertTrue(deep_captured[0]["deep"])
                self.assertEqual(deep_captured[0]["query"], "when is Big Bootie Mix 28 dropping")
                self.assertEqual(deep_captured[0]["escalate_from"]["answer"], "Not announced yet.")
                self.assertIn(spoken[0][0], vl.DEEP_LOOKUP_ACK_PHRASES)
                self.assertEqual(spoken[1][0], "Verified deep answer with exact dates.")
                self.assertIn("begin", duck_log)  # reacquire_wake_duck re-ducked before speaking!

                # 7) Bare "Hey Jarvis, deep search" chimes and prefixes follow-up as deep_query
                deep_captured.clear()
                chimes.clear()
                ent_dw = svc.voice._emit_transcript(
                    "Hey Jarvis, deep search",
                    latency_ms=190,
                    from_oww=True,
                    oww_score=0.95,
                )
                self.assertTrue(ent_dw["localHandled"])
                self.assertIn("ready", chimes)
                self.assertEqual(svc.voice._awaiting_lookup_prefix, "deep search")
                ent_dfu = svc.voice._emit_transcript(
                    "best creatine form and daily dosage",
                    latency_ms=340,
                    from_oww=True,
                    oww_followup=True,
                )
                self.assertTrue(ent_dfu["localHandled"])
                self.assertEqual(len(deep_captured), 1)
                self.assertTrue(deep_captured[0]["deep"])
                self.assertEqual(deep_captured[0]["query"], "best creatine form and daily dosage")
            finally:
                acs.run_voice_streaming_lookup = orig_lookup

    def test_detector_configure_next_window_applies_once(self) -> None:
        class _FakeVad:
            def __init__(self) -> None:
                self.prob = 0.0

            def reset(self) -> None:
                pass

            def score_frame(self, frame: np.ndarray, rms_gate: float = 0.0) -> float:
                return self.prob

        det = rv.UtteranceDetector(end_silence_ms=380, max_utterance_sec=4.8, min_speech_ms=64, rms_gate=0.001)
        fake_vad = _FakeVad()
        det.vad = fake_vad  # type: ignore[assignment]
        det.configure_next_window(max_sec=11.0, end_silence_ms=900)
        self.assertGreater(det._next_max_frames, 300)

        speech_frame = np.full(rv.VAD_FRAME_SAMPLES, 0.1, dtype=np.float32)
        sil_frame = np.zeros(rv.VAD_FRAME_SAMPLES, dtype=np.float32)

        # Trigger speech onset (2 frames)
        fake_vad.prob = 0.95
        det.push_samples(np.concatenate([speech_frame, speech_frame, speech_frame]))
        self.assertTrue(det._in_speech)
        self.assertEqual(det._active_max_frames, det._next_max_frames)
        self.assertEqual(det._active_end_silence_frames, det._next_end_silence_frames)

        # 500 ms silence (~16 frames) must NOT end utterance because next_end_silence is 900 ms (~28 frames)
        fake_vad.prob = 0.0
        out_mid = det.push_samples(np.tile(sil_frame, 16))
        self.assertEqual(out_mid, [])
        self.assertTrue(det._in_speech)

        # Remaining silence finishes utterance and clears the one-shot next window
        out_done = det.push_samples(np.tile(sil_frame, 15))
        self.assertEqual(len(out_done), 1)
        self.assertEqual(det._next_max_frames, 0)
        self.assertEqual(det._next_end_silence_frames, 0)


if __name__ == "__main__":
    unittest.main()
