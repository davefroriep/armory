"""Unit tests for the best-of-every-mic dual-brain voice arbiter (pure logic, no audio/models)."""

from __future__ import annotations

import unittest

from server.armory_cam.voice_arbiter import (
    Cand,
    command_sig,
    decide,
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


if __name__ == "__main__":
    unittest.main()
