"""Unit tests for the best-of-every-mic voice arbiter (pure decision logic, no audio/models)."""

from __future__ import annotations

import unittest

from server.armory_cam.voice_arbiter import Cand, decide, is_repetition, looks_like_command, number_key


def _h(t: str) -> bool:
    return False


class LooksLikeCommandTests(unittest.TestCase):
    def test_good_commands(self) -> None:
        for t in ["225 for 10.", "300 for 20", "Hey Jarvis, check", "change last set to 12", "weight 225", "35 pounds. 20 reps.", "Recheck. 45 for 13."]:
            self.assertTrue(looks_like_command(t), t)

    def test_bare_or_stuttered_numbers_rejected(self) -> None:
        for t in ["320.", "12", "320. 320.", "", "Morning to go.", "Record this"[:0]]:
            self.assertFalse(looks_like_command(t), t)

    def test_repetition_filter(self) -> None:
        self.assertTrue(is_repetition("Yeah. Yeah. Yeah. Yeah."))
        self.assertTrue(is_repetition("Red. Red. Red. Red."))
        self.assertFalse(is_repetition("300 for 20."))

    def test_number_key(self) -> None:
        self.assertEqual(number_key("Re-check. 45 for 13."), ("45", "13"))


class DecideTests(unittest.TestCase):
    def test_mk1_confident_stops_immediately(self) -> None:
        d = decide([Cand("mk1", "225 for 10.", -0.42)], is_halluc=_h)
        self.assertTrue(d.confident)
        self.assertEqual(d.text, "225 for 10.")

    def test_mk1_bare_number_escalates(self) -> None:
        d = decide([Cand("mk1", "320.", -0.14)], is_halluc=_h)
        self.assertFalse(d.confident)

    def test_mk1_shaky_valid_escalates(self) -> None:
        d = decide([Cand("mk1", "300 for 20.", -0.80)], is_halluc=_h)
        self.assertFalse(d.confident)

    def test_nlms_alone_never_enough(self) -> None:
        d = decide([Cand("mk1", "320.", -0.3), Cand("nlms", "300 for 12.", -0.41)], is_halluc=_h)
        self.assertFalse(d.confident)

    def test_independent_agreement_wins(self) -> None:
        d = decide([Cand("mk1", "320.", -0.7), Cand("nlms", "300 for 20.", -0.62), Cand("kim", "300 for 20.", -0.44)], is_halluc=_h)
        self.assertTrue(d.confident)
        self.assertEqual(d.reason, "independent_agree")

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
