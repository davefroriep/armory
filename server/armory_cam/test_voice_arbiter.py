"""Unit tests for the best-of-every-mic dual-brain voice arbiter (pure logic, no audio/models)."""

from __future__ import annotations

import unittest

from server.armory_cam.voice_arbiter import (
    Cand,
    command_sig,
    decide,
    has_oov_numeric_prefix,
    is_repetition,
    looks_like_command,
    normalize_for_app,
    normalize_spoken_numbers,
    number_key,
)


def _h(t: str) -> bool:
    return False


class NormalizationTests(unittest.TestCase):
    def test_spoken_numbers_and_plural_tens(self) -> None:
        self.assertEqual(normalize_spoken_numbers("three hundred for twenty."), "300 for 20")
        self.assertEqual(normalize_spoken_numbers("Thirties for thirteen."), "30 for 13")
        self.assertEqual(normalize_spoken_numbers("two twenty five for ten"), "225 for 10")
        self.assertEqual(normalize_spoken_numbers("225 four 8"), "225 for 8")
        self.assertEqual(normalize_spoken_numbers("two oh five for eight."), "205 for 8")
        self.assertEqual(normalize_spoken_numbers("one fifteen for ten."), "115 for 10")
        self.assertEqual(normalize_spoken_numbers("thirty fives for twelve."), "35 for 12")
        self.assertEqual(normalize_spoken_numbers("fifteens for fifteen."), "15 for 15")
        self.assertEqual(normalize_spoken_numbers("225 for ate"), "225 for 8")
        self.assertEqual(normalize_spoken_numbers("225 four thirties"), "225 for 30")
        self.assertEqual(normalize_spoken_numbers("three hundred four sixteen"), "300 for 16")

    def test_normalize_for_app_connectors(self) -> None:
        self.assertEqual(normalize_for_app("300 to 20."), "300 for 20")
        self.assertEqual(normalize_for_app("225 or 12."), "225 for 12")
        self.assertEqual(normalize_for_app("20 to 12."), "20 for 12")
        self.assertEqual(normalize_for_app("25 or 13."), "25 for 13")
        self.assertEqual(normalize_for_app("Hey Jarvis, three hundred to twenty."), "Hey Jarvis, 300 for 20")
        self.assertEqual(normalize_for_app("Hey Jarvis, two twenty five four twelve."), "Hey Jarvis, 225 for 12")
        self.assertEqual(normalize_for_app("thirty fives for twelve."), "35 for 12")
        # Protected commands must NOT be rewritten
        self.assertEqual(normalize_for_app("go to set 2"), "go to set 2")
        self.assertEqual(normalize_for_app("change set 2 to 185"), "change set 2 to 185")
        self.assertEqual(normalize_for_app("change set 2 to 15"), "change set 2 to 15")
        self.assertEqual(normalize_for_app("go to exercise 1 to 10"), "go to exercise 1 to 10")

    def test_command_sig_separates_non_numeric(self) -> None:
        self.assertEqual(command_sig("300 for twenty."), ("nums", ("300", "20")))
        self.assertEqual(command_sig("Check."), ("words", ("check",)))
        self.assertNotEqual(command_sig("Check."), command_sig("Undo."))


class LooksLikeCommandTests(unittest.TestCase):
    def test_good_commands(self) -> None:
        for t in [
            "225 for 10.", "300 for 20", "three hundred for twenty", "Thirties for thirteen.",
            "Hey Jarvis, check", "change last set to 12", "weight 225", "35 pounds. 20 reps.", "Recheck. 45 for 13.",
        ]:
            self.assertTrue(looks_like_command(t), t)

    def test_bare_or_stuttered_numbers_rejected(self) -> None:
        for t in ["320.", "12", "320. 320.", "", "Morning to go.", "Get ready.", "End of exercise."]:
            self.assertFalse(looks_like_command(t), t)

    def test_repetition_filter(self) -> None:
        self.assertTrue(is_repetition("Yeah. Yeah. Yeah. Yeah."))
        self.assertTrue(is_repetition("Red. Red. Red. Red."))
        self.assertFalse(is_repetition("300 for 20."))

    def test_number_key(self) -> None:
        self.assertEqual(number_key("Re-check. 45 for 13."), ("45", "13"))


class DecideTests(unittest.TestCase):
    def test_base_and_parakeet_agree_stops_stage1(self) -> None:
        d = decide([Cand("base", "225 for 10.", -0.45), Cand("parakeet", "225 for ten.")], is_halluc=_h)
        self.assertTrue(d.confident)
        self.assertEqual(d.reason, "independent_agree")
        self.assertEqual(number_key(d.text), ("225", "10"))

    def test_parakeet_rescues_loud_bare_number(self) -> None:
        d = decide([Cand("base", "320.", -0.35), Cand("parakeet", "300 for 20.")], is_halluc=_h)
        self.assertTrue(d.confident)
        self.assertEqual(d.reason, "parakeet_single")
        self.assertEqual(d.text, "300 for 20.")

    def test_silence_hallucination_blocked_when_parakeet_empty(self) -> None:
        d = decide([Cand("base", "Check.", -1.05), Cand("parakeet", "")], is_halluc=_h)
        self.assertFalse(d.confident)
        self.assertEqual(d.text, "")

        d2 = decide([Cand("small", "Check.", -0.99), Cand("parakeet", "")], final=True, is_halluc=_h)
        self.assertFalse(d2.confident)

        d3 = decide(
            [Cand("small", "Check.", -1.40), Cand("nlms", "Check.", -1.39), Cand("kim", "Check.", -1.44), Cand("parakeet", "")],
            final=True,
            is_halluc=_h,
        )
        self.assertFalse(d3.confident)

    def test_mk1_shaky_valid_escalates(self) -> None:
        d = decide([Cand("mk1", "300 for 20.", -0.80)], is_halluc=_h)
        self.assertFalse(d.confident)

    def test_nlms_alone_never_enough(self) -> None:
        d = decide([Cand("mk1", "320.", -0.3), Cand("nlms", "300 for 12.", -0.41)], is_halluc=_h)
        self.assertFalse(d.confident)

    def test_kim_beats_nlms_wrong_digits(self) -> None:
        d = decide(
            [Cand("mk1", "320.", -0.3), Cand("nlms", "300 for 12.", -0.78), Cand("kim", "300 for 20.", -0.46)],
            is_halluc=_h,
        )
        self.assertTrue(d.confident)
        self.assertEqual(d.text, "300 for 20.")

    def test_final_kimboth_beats_confident_nlms_wrong(self) -> None:
        d = decide(
            [Cand("mk1", "320.", -0.49), Cand("nlms", "300 for 12.", -0.41), Cand("kim", "320. 320.", -0.37), Cand("kimboth", "300 for 20.", -0.59)],
            final=True,
            is_halluc=_h,
        )
        self.assertTrue(d.confident)
        self.assertEqual(d.text, "300 for 20.")

    def test_active_weight_breaks_tie(self) -> None:
        d = decide(
            [Cand("base", "Last set was 1 for 10.", -0.45), Cand("small", "Last set was 160 for 10.", -0.45)],
            active_weight=160.0,
            active_reps=10,
            is_halluc=_h,
        )
        self.assertEqual(number_key(d.text), ("160", "10"))

    def test_parakeet_and_small_majority_beats_confident_base(self) -> None:
        d = decide(
            [Cand("base", "25 for 13.", -0.28), Cand("parakeet", "35 to 13."), Cand("small", "35 for 13.", -0.63)],
            is_halluc=_h,
        )
        self.assertTrue(d.confident)
        self.assertEqual(d.reason, "majority")
        self.assertEqual(number_key(d.text), ("35", "13"))

    def test_all_garbage_is_retry(self) -> None:
        d = decide(
            [Cand("mk1", "We have to.", -1.02), Cand("nlms", "Bring out the.", -0.94), Cand("kim", "1.", -2.08)],
            final=True,
            is_halluc=_h,
        )
        self.assertFalse(d.confident)
        self.assertEqual(d.text, "")

    def test_tonight_183322_be_15_for_6_escalates_to_powerconf_315_for_6(self) -> None:
        # Stage 1: Parakeet "Be fifteen for six." is OOV-rejected; base "15 for 6." (-0.64) is uncertain + implausible -> escalate
        s1 = [Cand("base", "15 for 6.", -0.64), Cand("parakeet", "Be fifteen for six.")]
        self.assertFalse(s1[1].valid)
        d1 = decide(s1, is_halluc=_h, active_weight=315.0, active_reps=6)
        self.assertFalse(d1.confident)

        # Stage 2: small + nlms ("115 for 6." @ -0.56 / -0.77) still < 50% of active_weight 315 and not ultra-confident -> escalate to PowerConf
        s2 = [*s1, Cand("small", "115 for 6.", -0.56), Cand("nlms", "115 for 6.", -0.77)]
        d2 = decide(s2, is_halluc=_h, active_weight=315.0, active_reps=6)
        self.assertFalse(d2.confident)
        self.assertEqual(d2.reason, "implausible_weight_escalate")

        # PowerConf S330 ("315 for 6." + pc_parakeet "315 for six.") wins cleanly
        s3 = [*s2, Cand("pc", "315 for 6.", -0.50), Cand("pc_parakeet", "315 for six.")]
        d3 = decide(s3, is_halluc=_h, active_weight=315.0, active_reps=6)
        self.assertTrue(d3.confident)
        self.assertEqual(number_key(d3.text), ("315", "6"))

    def test_oov_prefix_rejections_and_genuine_warmup_weight_preservation(self) -> None:
        for bad in (
            "Be fifteen for six.",
            "We 25 for 10",
            "See 15 for 6",
            "Free 15 for 6",
            "He 45 for 8",
            "She 35 for 12",
            "Be for 15.",
        ):
            self.assertTrue(has_oov_numeric_prefix(bad), bad)
            self.assertFalse(looks_like_command(bad), bad)

        # Genuine warm-up weight (45 for 10 when active_weight=315) escalates when shaky, passes when ultra-confident, and ALWAYS passes on PowerConf / final=True
        shaky_wu = decide([Cand("base", "45 for 10.", -0.45), Cand("parakeet", "45 for ten.")], is_halluc=_h, active_weight=315.0, active_reps=10)
        self.assertFalse(shaky_wu.confident)
        self.assertEqual(shaky_wu.reason, "implausible_weight_escalate")

        ultra_wu = decide([Cand("base", "45 for 10.", -0.12), Cand("parakeet", "45 for ten.")], is_halluc=_h, active_weight=315.0, active_reps=10)
        self.assertTrue(ultra_wu.confident)
        self.assertEqual(number_key(ultra_wu.text), ("45", "10"))

        pc_wu = decide(
            [Cand("base", "45 for 10.", -0.45), Cand("parakeet", "45 for ten."), Cand("pc", "45 for 10.", -0.42), Cand("pc_parakeet", "45 for ten.")],
            final=True,
            is_halluc=_h,
            active_weight=315.0,
            active_reps=10,
        )
        self.assertTrue(pc_wu.confident)
        self.assertEqual(number_key(pc_wu.text), ("45", "10"))

    def test_room_av_commands_pass_and_lyrics_stay_rejected(self) -> None:
        for cmd in (
            "Hey Jarvis, turn off the TV.",
            "turn on the TV",
            "shut down",
            "movie mode",
            "switch to HDMI 1",
        ):
            self.assertTrue(looks_like_command(cmd), f"Expected room/AV cmd valid: {cmd!r}")

        # Stage-1 confident base.en + non-command Parakeet must decide immediately without escalating
        d_tv = decide(
            [Cand("base", "Hey Jarvis, turn off the TV.", -0.067), Cand("parakeet", "Major habits.")],
            is_halluc=_h,
        )
        self.assertTrue(d_tv.confident)
        self.assertEqual(d_tv.reason, "base_confident")
        self.assertEqual(d_tv.text, "Hey Jarvis, turn off the TV.")

        # Last night's actual 20:00:16 conflict (Parakeet misheard wake as "Major habits turn off the T V.") resolves cleanly by Stage 2 majority
        d_tv2 = decide(
            [
                Cand("base", "Hey Jarvis, turn off the TV.", -0.067),
                Cand("parakeet", "Major habits turn off the T V."),
                Cand("small", "Hey Jarvis, turn off the TV.", -0.306),
            ],
            is_halluc=_h,
        )
        self.assertTrue(d_tv2.confident)
        self.assertEqual(d_tv2.reason, "majority")
        self.assertEqual(d_tv2.text, "Hey Jarvis, turn off the TV.")

        for lyric in ("Come on.", "Let me down.", "Turn around.", "Take it off."):
            self.assertFalse(looks_like_command(lyric), f"Lyric snippet falsely matched: {lyric!r}")

    def test_silence_guarded_allows_dual_wake_when_parakeet_heard_speech(self) -> None:
        # Both small + kim heard wake-prefixed "Hey Jarvis, close your." while Parakeet heard speech (not silence)
        d = decide(
            [
                Cand("base", "Hey Jarvis, pull you.", -0.325),
                Cand("parakeet", "Hey Johnny, how are you?"),
                Cand("small", "Hey Jarvis, close your.", -0.621),
                Cand("kim", "Hey Jarvis, close your.", -0.595),
            ],
            final=True,
            is_halluc=_h,
        )
        self.assertTrue(d.confident)
        self.assertNotEqual(d.reason, "silence_guarded")
        self.assertEqual(d.text, "Hey Jarvis, close your.")

        # Single-source Whisper guess when Parakeet heard non-command speech must stay guarded
        d_single = decide(
            [
                Cand("base", "Hey Jarvis, pull you.", -0.325),
                Cand("parakeet", "Hey Johnny, how are you?"),
                Cand("small", "Hey Jarvis, close your.", -0.621),
            ],
            final=True,
            is_halluc=_h,
        )
        self.assertFalse(d_single.confident)
        self.assertEqual(d_single.reason, "silence_guarded")

    def test_exhaustive_real_command_zero_miss_matrix(self) -> None:
        real_commands = [
            # Log current (weight + reps, reps at weight, bodyweight, holds, reps-only, RPE)
            "225 for 10", "315 for 6", "185 by 8", "135 x 12", "45 lbs for 15 reps",
            "35s for 12", "25 to 10", "300 or 20", "two twenty five for ten",
            "three hundred fifteen for six", "thirties for twelve", "thirty fives for ten",
            "log 225 for 8", "225 for 8 rpe 8.5", "225 for 8 at rpe 9",
            "8 reps at 225", "10 at 185 lbs", "bodyweight for 12", "bw 10", "log bw 15",
            "45 seconds", "hold 60 sec done", "log 45 seconds", "start hold", "start hold 30 seconds",
            "for 10", "log for 12", "by 8", "did 5", "got 10", "hit 8", "12 reps", "10 reps rpe 8",
            "check", "checked", "recheck", "recheck 45 for 13", "done", "same", "repeat",
            # Amend last set & targeted amend_set
            "make last set 12", "change last set to 225", "last set was 160 for 10",
            "previous set was 185 for 8", "fix that set to 12 reps", "amend last set 225 for 8",
            "set 1 was 12 reps", "set 1 was 280 for 6", "change set 2 to 185",
            "2B set 1 12 reps", "Smith Machine Row set 1 was 160 for 12",
            "set weight to 225", "weight 225", "set reps to 12", "reps 12",
            # Cursor / set / rest / workout flow
            "next exercise", "previous exercise", "prev exercise", "go to 2B", "go to 2B set 1",
            "jump to exercise 3", "switch to set 2", "2B",
            "add set", "add a set", "one more set", "add set to previous exercise",
            "delete empty sets", "clear set", "uncheck", "undo", "go back", "cancel",
            "skip rest", "clear rest", "add 30 seconds", "more rest", "subtract 15 seconds",
            "pause workout", "resume workout", "finish workout",
            # Camera, buddy mode & wallboard
            "record this", "record smith", "film rack", "clip that", "stop recording",
            "guest clip", "buddy mode on", "buddy mode off",
            "replay", "replay last set", "replay 2B set 1", "replay slow",
            "switch view", "next camera", "close video", "close replay", "cancel playback",
            # Room / Denon / Lights / TV / Shows
            "open the gym", "close the gym", "turn on lights", "lights off",
            "volume up", "volume down", "set volume 45", "mute", "unmute",
            "play music", "play 90s hip hop music", "treadmill mode", "night mode",
            "launch remote", "sleep", "Matt just hit a PR", "Avenleigh is here",
        ]
        self.assertGreaterEqual(len(real_commands), 80)
        for cmd in real_commands:
            self.assertTrue(looks_like_command(cmd), f"False reject on real cmd: {cmd!r}")
            dec = decide([Cand("base", cmd, -0.35), Cand("parakeet", cmd)], is_halluc=_h)
            self.assertTrue(dec.confident, f"Did not decide on real cmd {cmd!r}: {dec}")

    def test_reps_only_skips_implausible_weight_escalation(self) -> None:
        # "For 12." / "For twelve." on active_weight=140.0 lb must stop confidently at Stage 1
        d = decide(
            [Cand("base", "For 12.", -0.22), Cand("parakeet", "For twelve.")],
            is_halluc=_h,
            active_weight=140.0,
            active_reps=12,
        )
        self.assertTrue(d.confident)
        self.assertEqual(d.reason, "independent_agree")
        self.assertEqual(number_key(d.text), ("12",))

    def test_bare_short_seconds_rejected_while_hold_and_rest_stay_valid(self) -> None:
        for bad in ("1 second", "One second.", "2 seconds", "4 seconds"):
            self.assertFalse(looks_like_command(bad), bad)
        for good in ("45 seconds", "5 seconds", "add 30 seconds", "hold 60 sec done"):
            self.assertTrue(looks_like_command(good), good)

        # Replay 2026-12-16 20:04:10 clip: clipped clicker ("1 second") must NOT beat PowerConf ("130 for 15")
        d = decide(
            [
                Cand("base", "1, 2.", -0.71),
                Cand("parakeet", "One second."),
                Cand("small", "1 second.", -0.70),
                Cand("kim", "One second.", -0.87),
                Cand("pc_parakeet", "One thirty for fifteen."),
                Cand("pc", "For 30 for 15.", -0.68),
            ],
            is_halluc=_h,
            active_weight=130.0,
            active_reps=15,
        )
        self.assertTrue(d.confident)
        self.assertEqual(number_key(d.text), ("130", "15"))

    def test_jarvis_test_and_diagnostic_phrases_pass_stage1(self) -> None:
        for phrase in (
            "Test.",
            "This is a test.",
            "Testing testing.",
            "Testing, testing, testing.",
            "Testing 1, 2, 3.",
            "Mic check.",
            "Sound check.",
            "Can you hear me?",
            "Run diagnostics.",
            "Run quick diagnostics.",
            "System status.",
            "Status report.",
        ):
            self.assertFalse(is_repetition(phrase), f"Unexpected repetition reject: {phrase!r}")
            self.assertTrue(looks_like_command(phrase), f"False reject on test phrase: {phrase!r}")
            dec = decide([Cand("base", phrase, -0.18), Cand("parakeet", phrase)], is_halluc=_h)
            self.assertTrue(dec.confident, f"Did not stop at Stage 1 for {phrase!r}: {dec}")
            self.assertEqual(dec.reason, "independent_agree")

        # Stuttered music echo repeats must stay rejected
        self.assertTrue(is_repetition("Yeah. Yeah. Yeah."))
        self.assertTrue(is_repetition("Check. Check. Check."))

    def test_stage1_room_shows_acronyms_and_articles_stop_at_stage1(self) -> None:
        # 1. Plural walk-in trigger ("Jared and Mark are here") must be recognized & stop at Stage 1
        self.assertTrue(looks_like_command("Hey Jarvis, Jared and Mark are here."))
        d_jm = decide(
            [
                Cand("base", "Hey Jarvis, Jared and Mark are here.", -0.28),
                Cand("parakeet", "hey jarvis jared and mark are here"),
            ],
            is_halluc=_h,
        )
        self.assertTrue(d_jm.confident)
        self.assertEqual(d_jm.reason, "independent_agree")

        # 2. Spaced acronyms from Parakeet ("p r", "t v") must agree with Whisper ("PR", "TV") at Stage 1
        self.assertEqual(
            command_sig("Hey Jarvis, I just did a PR"),
            command_sig("hey jarvis i just did a p r"),
        )
        self.assertEqual(
            command_sig("Hey Jarvis, TV mode"),
            command_sig("hey jarvis t v mode"),
        )
        d_pr = decide(
            [
                Cand("base", "Hey Jarvis, I just did a PR.", -0.31),
                Cand("parakeet", "hey jarvis i just did a p r"),
            ],
            is_halluc=_h,
        )
        self.assertTrue(d_pr.confident)
        self.assertEqual(d_pr.reason, "independent_agree")

        # 3. Harmless article differences ("open the gym" vs "open gym", "close the gym" vs "close gym") agree at Stage 1
        self.assertEqual(command_sig("Hey Jarvis, open the gym"), command_sig("hey jarvis open gym"))
        self.assertEqual(command_sig("Hey Jarvis, close the gym"), command_sig("hey jarvis close gym"))
        d_close = decide(
            [
                Cand("base", "Hey Jarvis, close the gym.", -0.25),
                Cand("parakeet", "hey jarvis close gym"),
            ],
            is_halluc=_h,
        )
        self.assertTrue(d_close.confident)
        self.assertEqual(d_close.reason, "independent_agree")

    def test_mangled_hold_garbage_rejected_and_parakeet_cannot_override_confident_base(self) -> None:
        # 2026-12-24 16:55 & 17:02 real mishears: bare "hold" must never validate garbage sentences
        for bad in (
            "Hey Jarvis, I got hold.",
            "Hey Jarvis, Hajar is starting to hold.",
            "Hey Jarvis, Dart the hold.",
            "Hey Jargis, I got a hold.",
        ):
            self.assertFalse(looks_like_command(bad), f"Garbage falsely validated: {bad!r}")

        # Real hold commands stay valid
        for good in (
            "Hey Jarvis, start the hold.",
            "Hey Jarvis, start hold.",
            "Start the hold.",
            "Begin timer.",
            "start hold 30 seconds",
            "hold 60 sec done",
            "45 seconds",
        ):
            self.assertTrue(looks_like_command(good), f"Real hold cmd rejected: {good!r}")

        # Stage-1 conflict: Parakeet (lp=None) must NOT override confident base.en without Stage 2 small.en!
        d_s1 = decide(
            [Cand("base", "225 for 8.", -0.35), Cand("parakeet", "225 for ten.")],
            is_halluc=_h,
        )
        self.assertFalse(d_s1.confident)
        self.assertEqual(d_s1.reason, "conflict")

        # Stage 2 small.en breaks the tie 2-vs-1 cleanly
        d_s2 = decide(
            [
                Cand("base", "225 for 8.", -0.35),
                Cand("parakeet", "225 for ten."),
                Cand("small", "225 for 8.", -0.38),
            ],
            is_halluc=_h,
        )
        self.assertTrue(d_s2.confident)
        self.assertEqual(d_s2.reason, "majority")
        self.assertEqual(number_key(d_s2.text), ("225", "8"))

        # Ultra-confident non-numeric base.en ("Hey Jarvis, start the hold.", -0.067) beats garbled Parakeet at Stage 1
        d_hold = decide(
            [
                Cand("base", "Hey Jarvis, start the hold.", -0.067),
                Cand("parakeet", "Page arm is start to hold."),
            ],
            is_halluc=_h,
        )
        self.assertTrue(d_hold.confident)
        self.assertEqual(d_hold.reason, "base_wins_conflict")
        self.assertEqual(d_hold.text, "Hey Jarvis, start the hold.")


class DualCpuAsrRoutingTests(unittest.TestCase):
    def test_onnx_asr_short_audio_guard_and_cohere_language_kwarg(self) -> None:
        import numpy as np
        from parakeet_asr import CohereNanoAsr, MIN_AUDIO_SAMPLES, ParakeetAsr

        calls: list[tuple[int, dict]] = []

        class _FakeMdl:
            def recognize(self, audio: np.ndarray, *, sample_rate: int = 16_000, **kw: object) -> str:
                calls.append((int(audio.size), dict(kw)))
                if audio.size < 1600:
                    raise ValueError("Audio duration is below the minimum (0.1 s).")
                return "Hey Jarvis, turn the Denon down five."

        para = ParakeetAsr()
        para._mdl = _FakeMdl()
        nano = CohereNanoAsr()
        nano._mdl = _FakeMdl()

        # Sub-100 ms glitches return "" cleanly without hitting onnx-asr 0.14 AudioTooShortError
        for n in (0, 640, 1280, MIN_AUDIO_SAMPLES - 1):
            arr = np.zeros(n, dtype=np.float32)
            self.assertEqual(para.recognize(arr), "")
            self.assertEqual(nano.recognize(arr), "")
        self.assertEqual(calls, [])

        # Normal audio forwards cleanly; Cohere Nano explicitly locks language="en", Parakeet sends no language kwarg
        audio = (0.1 * np.random.default_rng(1).standard_normal(16_000)).astype(np.float32)
        self.assertEqual(para.recognize(audio), "Hey Jarvis, turn the Denon down five.")
        self.assertEqual(nano.recognize(audio), "Hey Jarvis, turn the Denon down five.")
        self.assertEqual(calls[0][1], {})
        self.assertEqual(calls[1][1], {"language": "en"})

    def test_clicker_uses_parakeet_stage1_and_cohere_nano_for_pc_rescue(self) -> None:
        import types
        import numpy as np
        from room_voice import RoomVoiceConfig, RoomVoiceService

        svc = RoomVoiceService(
            RoomVoiceConfig(enabled=False, speaker_readback=False),
            allow_hardware_audio=False,
        )
        seen: list[str] = []
        svc._parakeet = types.SimpleNamespace(
            ready=True,
            recognize=lambda _a: (seen.append("parakeet") or "320."),
        )  # type: ignore[assignment]
        svc._cohere_nano = types.SimpleNamespace(
            ready=True,
            recognize=lambda _a: (seen.append("cohere_nano") or "300 for 20."),
        )  # type: ignore[assignment]
        svc._vocal = types.SimpleNamespace(ready=False)  # type: ignore[assignment]
        svc._fast_model = object()
        svc._asr_transcribe_fn = None

        w_calls = 0

        def _fake_whisper(_audio: np.ndarray, **kw: object) -> tuple[str, float]:
            nonlocal w_calls
            w_calls += 1
            # Calls 1 (Stage-1 base.en) & 2 (Stage-2 small.en) miss on mk1; Call 3 (PowerConf pc) hears "300 for 20."
            if w_calls <= 2:
                return ("", -1.2)
            return ("300 for 20.", -0.35)

        svc._transcribe_conf = _fake_whisper  # type: ignore[method-assign]
        mk1 = (0.1 * np.ones(24_000, dtype=np.float32))
        pc = (0.1 * np.ones(24_000, dtype=np.float32))
        res = svc._arbitrate_remote(mk1, None, {"floor_db": -40.0}, pc_audio=pc)
        self.assertEqual(seen, ["parakeet", "cohere_nano"])
        self.assertTrue(res["confident"])
        self.assertEqual(number_key(res["text"]), ("300", "20"))
        self.assertTrue(svc.status_dict()["parakeetReady"])
        self.assertTrue(svc.status_dict()["cohereNanoReady"])

    def test_hey_jarvis_prefers_cohere_nano_and_gives_lookup_full_window(self) -> None:
        import time
        import types
        import numpy as np
        from room_voice import RoomVoiceConfig, RoomVoiceService

        emitted: list[tuple[str, str]] = []
        svc = RoomVoiceService(
            RoomVoiceConfig(enabled=False, speaker_readback=False, wake_word="hey jarvis"),
            allow_hardware_audio=False,
            local_command_matcher=lambda t: "lookup:creatine" if "look up" in t.lower() else None,
        )
        seen: list[str] = []

        def _slow_nano(_a: np.ndarray) -> str:
            # 0.60 s (> old 0.45 s Parakeet cutoff, < new 1.20 s Cohere Nano lookup window)
            time.sleep(0.60)
            seen.append("cohere_nano")
            return "Hey Jarvis, look up creatine monohydrate loading dose."

        svc._parakeet = types.SimpleNamespace(
            ready=True,
            recognize=lambda _a: (seen.append("parakeet") or "Hey Jarvis, look up creation monohydrate."),
        )  # type: ignore[assignment]
        svc._cohere_nano = types.SimpleNamespace(ready=True, recognize=_slow_nano)  # type: ignore[assignment]
        svc._vocal = types.SimpleNamespace(ready=False)  # type: ignore[assignment]
        svc._fast_model = object()
        svc._model = object()
        svc._transcribe_conf = lambda _a, **_kw: ("Hey Jarvis, look up creating conohydrate.", -0.25)  # type: ignore[method-assign]
        svc._emit_transcript = lambda txt, *_a, **kw: emitted.append((txt, str(kw.get("asr_stage") or "")))  # type: ignore[method-assign]

        svc.start()
        try:
            pcm = np.full(16_000, 0.05, dtype=np.float32)
            svc._enqueue_utterance((pcm, True, False, 0.0, {"owwScore": 0.99, "aecActive": False, "lineInDb": -65.0}))
            deadline = time.monotonic() + 3.0
            while not emitted and time.monotonic() < deadline:
                time.sleep(0.03)
        finally:
            svc.stop()

        self.assertEqual(seen, ["cohere_nano"])
        self.assertEqual(len(emitted), 1)
        self.assertIn("creatine monohydrate loading dose", emitted[0][0].lower())
        self.assertEqual(emitted[0][1], "s1_local_agree")


if __name__ == "__main__":
    unittest.main()
