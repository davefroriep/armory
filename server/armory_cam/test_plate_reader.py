"""Unit tests for server/armory_cam/plate_reader.py."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

import numpy as np

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import plate_reader as pr


def _synth_cable_frames(base_y: int, stack_h: int, *, n_frames: int = 8) -> list[np.ndarray]:
    """Build synthetic 392x112 BGR cable stack frames (resting stack dark, gap bright mural, block moves)."""
    frames: list[np.ndarray] = []
    rest_top = base_y - stack_h
    for i in range(n_frames):
        img = np.full((392, 112, 3), 24, dtype=np.uint8)
        # Bright textured background above full stack
        img[: max(0, base_y - 148), :] = 150
        # Dark textured iron plates below rest_top with faint horizontal seams
        for y in range(max(0, rest_top), min(392, base_y)):
            img[y, 20:72] = 28 if ((y - rest_top) % 7 != 0) else 46
        # Bright silver floor base bar at base_y
        img[max(0, base_y - 1) : min(392, base_y + 2), 20:72] = 175
        # Lifted block shifts upward every other frame to open a bright mural gap
        lift = 0 if i < 2 else (22 if i % 2 == 0 else 36)
        block_bot = max(0, rest_top - lift)
        block_top = max(0, block_bot - 45)
        if lift > 0:
            img[block_bot:rest_top, 20:72] = 155
        img[block_top:block_bot, 20:72] = 26
        frames.append(img)
    return frames


class TestPlateReader(unittest.TestCase):
    def test_cable_stack_calibration_curve(self) -> None:
        self.assertEqual(pr.cable_stack_h_to_lb(120.0), 40.0)
        self.assertEqual(pr.cable_stack_h_to_lb(111.0), 50.0)
        self.assertEqual(pr.cable_stack_h_to_lb(85.0), 80.0)
        self.assertEqual(pr.cable_stack_h_to_lb(67.0), 120.0)
        self.assertEqual(pr.cable_stack_h_to_lb(61.0), 130.0)
        self.assertEqual(pr.cable_stack_h_to_lb(55.0), 140.0)

    def test_cable_reader_immune_to_camera_bump(self) -> None:
        f1 = _synth_cable_frames(base_y=359, stack_h=110)
        f2 = _synth_cable_frames(base_y=367, stack_h=110)  # +8 px camera bump down
        r1 = pr.read_cable_stack_from_frames(f1)
        r2 = pr.read_cable_stack_from_frames(f2)
        self.assertEqual(r1["status"], "ok")
        self.assertEqual(r2["status"], "ok")
        self.assertEqual(r1["detectedLb"], 50)
        self.assertEqual(r2["detectedLb"], 50)

    def test_cable_reader_rejects_skin_and_bench_occlusion(self) -> None:
        # Solid grey bench cover
        bench = [np.full((392, 112, 3), 90, dtype=np.uint8) for _ in range(8)]
        self.assertEqual(pr.read_cable_stack_from_frames(bench)["status"], "occluded")
        # Bare leg / warm skin covering left corner
        leg = _synth_cable_frames(base_y=359, stack_h=110)
        for im in leg:
            im[200:350, 18:50] = (120, 150, 195)  # BGR warm skin tone
        self.assertEqual(pr.read_cable_stack_from_frames(leg)["status"], "occluded")

    def test_station_classification(self) -> None:
        self.assertEqual(pr.classify_station_for_weight("lat-pulldown", "Lat Pulldown", "Rack Cam"), "cable_stack")
        self.assertEqual(pr.classify_station_for_weight("deadlift", "Deadlift", "Rack Cam"), "rack_barbell")
        self.assertEqual(pr.classify_station_for_weight("smith-machine-row", "Smith Machine Row", "Smith Cam"), "smith_bar")
        self.assertIsNone(pr.classify_station_for_weight("chest-fly-machine", "Chest Fly Machine", "Fly Machine Cam"))

    def test_mismatch_notify_gate(self) -> None:
        ok_res = {"status": "ok", "station": "cable_stack", "detectedLb": 110, "confidence": 0.96}
        self.assertEqual(pr.should_notify_weight_mismatch(ok_res, 140.0), (True, -30.0))
        self.assertEqual(pr.should_notify_weight_mismatch(ok_res, 113.0), (True, -3.0))
        self.assertEqual(pr.should_notify_weight_mismatch(ok_res, 115.0), (True, -5.0))
        self.assertEqual(pr.should_notify_weight_mismatch(ok_res, 110.0), (False, 0.0))
        self.assertEqual(pr.should_notify_weight_mismatch(ok_res, 110.4), (False, -0.4))
        # Low confidence stays silent
        low_c = {**ok_res, "confidence": 0.72}
        self.assertEqual(pr.should_notify_weight_mismatch(low_c, 140.0), (False, None))
        # Barbell shadow stays silent unless explicitly enabled
        bb = {**ok_res, "station": "rack_barbell"}
        self.assertEqual(pr.should_notify_weight_mismatch(bb, 275.0), (False, None))
        self.assertEqual(pr.should_notify_weight_mismatch(bb, 275.0, enable_barbell_alerts=True), (True, -165.0))


if __name__ == "__main__":
    unittest.main()
