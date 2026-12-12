"""Unit tests for Option A/B Backfill Manager, 10-Hit Trust Ladder, Gap-Heal, and Clip Audit Staging."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import cv2
from flask import Flask, Response
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import armory_cam_server as ac  # noqa: E402
import backfill_manager as bm  # noqa: E402
import nightly_clip_audit as nca  # noqa: E402
import nightly_motion_compactor as nmc  # noqa: E402


def _make_dummy_mp4(path: Path, frames: int = 24) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    vw = cv2.VideoWriter(str(path), fourcc, 24.0, (160, 120))
    for i in range(frames):
        img = np.full((120, 160, 3), 40, dtype=np.uint8)
        cv2.rectangle(img, (20 + i, 20), (60 + i, 90), (0, 220, 180), -1)
        vw.write(img)
    vw.release()


class BackfillManagerTests(unittest.TestCase):
    def test_trust_ladder_10_clean_hits_graduates_and_criticism_demotes(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_bf_trust_"))
        try:
            st0 = bm.load_trust_state(tmp)
            self.assertEqual(st0["mode"], "review")
            self.assertEqual(st0["cleanStreak"], 0)
            self.assertEqual(st0["autoThreshold"], 10)

            # 9 clean hits stay in Option A ("review")
            for i in range(9):
                clean, st = bm.record_backfill_decision(
                    tmp,
                    decision="approve",
                    date_str="2026-12-11",
                    session_id="sess1",
                    ex_id="pull-up",
                    ex_name="Pull-Up",
                    set_id=f"s{i+1}",
                    set_key=f"sess1:pull-up:s{i+1}",
                    set_label=f"Set {i+1}",
                    trim_delta_start_sec=0.4,
                    trim_delta_end_sec=-0.3,
                )
                self.assertTrue(clean)
                self.assertEqual(st["mode"], "review")
                self.assertEqual(st["cleanStreak"], i + 1)

            # 10th clean hit graduates to Option B ("auto")
            clean10, st10 = bm.record_backfill_decision(
                tmp,
                decision="approve",
                date_str="2026-12-11",
                session_id="sess1",
                ex_id="pull-up",
                ex_name="Pull-Up",
                set_id="s10",
                set_key="sess1:pull-up:s10",
                set_label="Set 10",
            )
            self.assertTrue(clean10)
            self.assertEqual(st10["mode"], "auto")
            self.assertEqual(st10["cleanStreak"], 10)
            self.assertIsNotNone(st10["autoGraduatedAt"])

            # Approving with >1.0s trim delta resets streak and demotes back to "review"
            clean_trim, st_trim = bm.record_backfill_decision(
                tmp,
                decision="approve",
                date_str="2026-12-11",
                session_id="sess1",
                ex_id="pull-up",
                ex_name="Pull-Up",
                set_id="s11",
                set_key="sess1:pull-up:s11",
                set_label="Set 11",
                trim_delta_start_sec=2.5,
            )
            self.assertFalse(clean_trim)
            self.assertEqual(st_trim["mode"], "review")
            self.assertEqual(st_trim["cleanStreak"], 0)
            self.assertIn("trim(+2.5s,+0.0s)", st_trim["lastResetReason"])

            # Re-graduate via set_trust_mode, then reject -> demotes & adds to resolved set
            bm.set_trust_mode(tmp, mode="auto")
            clean_rej, st_rej = bm.record_backfill_decision(
                tmp,
                decision="reject",
                date_str="2026-12-11",
                session_id="sess1",
                ex_id="pull-up",
                ex_name="Pull-Up",
                set_id="s12",
                set_key="sess1:pull-up:s12",
                set_label="Set 12",
                reasons=["empty_room"],
                note="I walked away",
            )
            self.assertFalse(clean_rej)
            self.assertEqual(st_rej["mode"], "review")
            self.assertEqual(st_rej["cleanStreak"], 0)
            self.assertEqual(st_rej["totalRejected"], 1)

            resolved = bm.load_resolved_backfill_keys(tmp)
            self.assertIn(("sess1", "s1"), resolved)
            self.assertIn(("sess1", "s12"), resolved)
            lines = bm.feedback_log_path(tmp).read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 12)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_flask_backfill_approve_reject_criticize_and_pending_attach_routes(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_bf_routes_"))
        try:
            audits_dir = tmp / "audits"
            clips_dir = tmp / "clips" / "2026-12-11"
            cand_dir = audits_dir / "backfill_candidates" / "2026-12-11"
            audits_dir.mkdir(parents=True, exist_ok=True)
            clips_dir.mkdir(parents=True, exist_ok=True)
            cand_dir.mkdir(parents=True, exist_ok=True)

            cand1 = cand_dir / "Pull-Up_s1_st1.mp4"
            cand2 = cand_dir / "Pull-Up_s2_st2.mp4"
            _make_dummy_mp4(cand1)
            _make_dummy_mp4(cand2)

            mp4_a = clips_dir / "Pull-Up_190738_wide.mp4"
            mp4_b = clips_dir / "Pull-Up_190738_smith.mp4"
            _make_dummy_mp4(mp4_a)
            _make_dummy_mp4(mp4_b)

            (tmp / "clips" / "index.jsonl").write_text(
                json.dumps({
                    "fileName": mp4_a.name,
                    "driveUrl": "https://drive.google.com/file/d/driveA/view",
                }) + "\n",
                encoding="utf-8",
            )

            report = {
                "date": "2026-12-11",
                "sets": [
                    {
                        "sessionId": "sess_u1",
                        "exId": "pull-up",
                        "exName": "Pull-Up",
                        "setId": "st1",
                        "setKey": "sess_u1:pull-up:st1",
                        "setLabel": "Set 1",
                        "status": "OK",
                        "camera": "Smith Wide",
                        "fileName": cand1.name,
                        "loggedReps": 10,
                        "repsDetected": 10,
                        "clipDurSec": 20.0,
                        "clipStartMs": 1_797_034_058_000,
                        "clipEndMs": 1_797_034_078_000,
                        "backfill": {
                            "state": "staged",
                            "method": "pose_v2",
                            "cameras": ["Smith Wide", "Smith Cam"],
                            "autoStartMs": 1_797_034_058_000,
                            "autoEndMs": 1_797_034_078_000,
                            "candidateRelPath": f"2026-12-11/{cand1.name}",
                            "appliedClips": [],
                        },
                    },
                    {
                        "sessionId": "sess_u1",
                        "exId": "pull-up",
                        "exName": "Pull-Up",
                        "setId": "st2",
                        "setKey": "sess_u1:pull-up:st2",
                        "setLabel": "Set 2",
                        "status": "BOGUS_NON_LIFT",
                        "camera": "Smith Wide",
                        "fileName": cand2.name,
                        "loggedReps": 10,
                        "repsDetected": 0,
                        "clipDurSec": 12.0,
                        "clipStartMs": 1_797_034_200_000,
                        "clipEndMs": 1_797_034_212_000,
                        "backfill": {
                            "state": "staged",
                            "method": "motion",
                            "cameras": ["Smith Wide", "Smith Cam"],
                            "autoStartMs": 1_797_034_200_000,
                            "autoEndMs": 1_797_034_212_000,
                            "candidateRelPath": f"2026-12-11/{cand2.name}",
                            "appliedClips": [],
                        },
                    },
                ],
            }
            (audits_dir / "2026-12-11_clip_audit.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

            deleted_files: list[str] = []

            class FakeService:
                root = tmp
                clips_root = tmp / "clips"

                def cut_clips_multi(self, **kwargs):
                    return [
                        {
                            "camera": "Smith Wide",
                            "fileName": mp4_a.name,
                            "lanUrl": f"/clips/2026-12-11/{mp4_a.name}",
                            "durationSec": 20,
                            "bytes": mp4_a.stat().st_size,
                            "startMs": kwargs["start_ms"],
                            "endMs": kwargs["end_ms"],
                            "hasAudio": True,
                        },
                        {
                            "camera": "Smith Cam",
                            "fileName": mp4_b.name,
                            "lanUrl": f"/clips/2026-12-11/{mp4_b.name}",
                            "durationSec": 20,
                            "bytes": mp4_b.stat().st_size,
                            "startMs": kwargs["start_ms"],
                            "endMs": kwargs["end_ms"],
                            "hasAudio": True,
                        },
                    ]

                def delete_clip(self, lan_url: str = "", file_name: str = "") -> dict:
                    deleted_files.append(file_name or lan_url)
                    return {"ok": True}

            app = Flask(__name__)
            svc = FakeService()
            bm.register_backfill_routes(app, svc, lambda _r, _rel: Response("ok", status=200))
            client = app.test_client()

            # 1. Approve Set 1 cleanly -> queues 2 camera clips, increments streak to 1, removes candidate file
            r_app = client.post(
                "/api/clips/audits/2026-12-11/backfill/approve",
                json={"setKey": "sess_u1:pull-up:st1", "trimStartSec": 0.0, "trimEndSec": 20.0},
            ).get_json()
            self.assertTrue(r_app["ok"])
            self.assertTrue(r_app["cleanHit"])
            self.assertEqual(r_app["trust"]["cleanStreak"], 1)
            self.assertEqual(r_app["pendingCount"], 2)
            self.assertFalse(cand1.exists())

            # 2. Phone fetches pending-attach -> Drive URL enriched for mp4_a + thumbnails included
            r_pend = client.get("/api/clips/pending-attach").get_json()
            self.assertEqual(len(r_pend["attachments"]), 2)
            self.assertEqual(r_pend["attachments"][0]["uri"], "https://drive.google.com/file/d/driveA/view")
            self.assertTrue(r_pend["attachments"][0]["thumb"].startswith("data:image/jpeg;base64,"))

            # 3. Phone ACKs delivery
            ack_ids = [a["id"] for a in r_pend["attachments"]]
            r_ack = client.post("/api/clips/pending-attach/ack", json={"ids": ack_ids}).get_json()
            self.assertEqual(r_ack["ackedAttachments"], 2)
            self.assertEqual(len(client.get("/api/clips/pending-attach").get_json()["attachments"]), 0)

            # 4. Reject Set 2 -> resets streak to 0 and deletes candidate
            r_rej = client.post(
                "/api/clips/audits/2026-12-11/backfill/reject",
                json={"setKey": "sess_u1:pull-up:st2", "reasons": ["empty_room"]},
            ).get_json()
            self.assertTrue(r_rej["ok"])
            self.assertEqual(r_rej["trust"]["cleanStreak"], 0)
            self.assertFalse(cand2.exists())

            # 5. Criticize & Undo Set 1 -> deletes server clips and queues unattach for Pixel
            bm.set_trust_mode(tmp, mode="auto")
            r_crit = client.post(
                "/api/clips/audits/2026-12-11/backfill/criticize",
                json={"setKey": "sess_u1:pull-up:st1", "reasons": ["wrong_set"], "undoAttach": True},
            ).get_json()
            self.assertTrue(r_crit["ok"])
            self.assertEqual(r_crit["trust"]["mode"], "review")
            self.assertEqual(len(deleted_files), 2)
            pend_after = client.get("/api/clips/pending-attach").get_json()
            self.assertEqual(len(pend_after["unattach"]), 2)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_heal_workout_tape_gaps_from_raw_splices_missing_segments(self) -> None:
        ffmpeg_bin = ac.resolve_tool_bin("ffmpeg", "ARMORY_CAM_FFMPEG")
        if not ffmpeg_bin:
            self.skipTest("FFmpeg binary not present")

        tmp = Path(tempfile.mkdtemp(prefix="armory_gap_heal_"))
        try:
            tapes_root = tmp / "tapes"
            raw_root = tmp / "raw"
            sess_dir = tapes_root / "sess_gap" / "rack_cam"
            raw_cam_dir = raw_root / "rack_cam"
            sess_dir.mkdir(parents=True, exist_ok=True)
            raw_cam_dir.mkdir(parents=True, exist_ok=True)

            day_str = "2026-12-11"
            base_dt = datetime.strptime("2026-12-11 19:00:00", "%Y-%m-%d %H:%M:%S")
            base_ms = int(base_dt.timestamp() * 1000)
            (tapes_root / "sess_gap" / "session.json").write_text(
                json.dumps({"sessionId": "sess_gap", "name": "Upper 1", "kind": "workout", "startedMs": base_ms}),
                encoding="utf-8",
            )
            # Create existing segments at t=0s and t=30s (a 30s gap in between!)
            (sess_dir / "seg_20261211_190000.ts").write_bytes(b"existing0")
            (sess_dir / "seg_20261211_190030.ts").write_bytes(b"existing30")

            # Generate a real 24s raw chunk starting at 19:00:02
            raw_ts = raw_cam_dir / "raw_20261211_190002.ts"
            proc = subprocess.run(
                [
                    ffmpeg_bin, "-y", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=24:duration=24",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "24", str(raw_ts),
                ],
                capture_output=True,
                timeout=30,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr.decode("utf-8", "ignore"))

            class CamObj:
                slug = "rack_cam"

            healed = nmc.heal_workout_tape_gaps_from_raw(
                tapes_root,
                raw_root,
                day_str,
                [CamObj()],
                ffmpeg_bin=ffmpeg_bin,
                chunks_by_slug={
                    "rack_cam": [
                        {"path": raw_ts, "startMs": base_ms + 2000, "endMs": base_ms + 26000, "durSec": 24.0}
                    ]
                },
            )
            self.assertGreaterEqual(healed, 8)
            # Existing files were NOT overwritten
            self.assertEqual((sess_dir / "seg_20261211_190000.ts").read_bytes(), b"existing0")
            self.assertEqual((sess_dir / "seg_20261211_190030.ts").read_bytes(), b"existing30")
            segs = sorted(sess_dir.glob("seg_*.ts"))
            self.assertGreaterEqual(len(segs), 10)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_nightly_audit_stage_backfills_option_a_and_auto_option_b(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="armory_audit_bf_"))
        try:
            bdir = tmp / "backup"
            bdir.mkdir(parents=True, exist_ok=True)
            tapes_dir = tmp / "tapes" / "sess_n1" / "rack_cam"
            tapes_dir.mkdir(parents=True, exist_ok=True)
            (tmp / "tapes" / "sess_n1" / "session.json").write_text(
                json.dumps({"sessionId": "sess_n1", "kind": "workout"}),
                encoding="utf-8",
            )

            set_at_ms = int(datetime.strptime("2026-12-11 19:10:00", "%Y-%m-%d %H:%M:%S").timestamp() * 1000)
            sess_start = set_at_ms - 120_000
            backup_doc = {
                "exercises": [{"id": "pull-up", "name": "Pull-Up", "cams": ["Rack Cam"]}],
                "sessions": [
                    {
                        "id": "sess_n1",
                        "name": "Upper 1",
                        "startMs": sess_start,
                        "exs": [
                            {
                                "exId": "pull-up",
                                "sets": [
                                    {"id": "st_1", "done": True, "r": 10, "w": 0, "at": set_at_ms, "vids": []},
                                ],
                            }
                        ],
                    }
                ],
                "videos": [],
            }
            (bdir / "armory-fit-2026-12-11.json").write_text(json.dumps(backup_doc), encoding="utf-8")

            cand_fake = tmp / "cand_src.mp4"
            _make_dummy_mp4(cand_fake)

            class FakeSvc:
                root = tmp
                clips_root = tmp / "clips"

                def _find_camera_exact(self, name):
                    return type("C", (), {"name": "Rack Cam", "slug": "rack_cam"})()

                def _find_camera(self, name):
                    return self._find_camera_exact(name)

                def _encode_smart_scan_clip(self, *args, **kwargs):
                    return True

                def _detect_window_for_method(self, *args, **kwargs):
                    return (set_at_ms - 25_000, set_at_ms - 3_000)

                def find_segments(self, *args, **kwargs):
                    return [type("S", (), {"path": cand_fake, "start_ms": set_at_ms - 30_000, "end_ms": set_at_ms})()]

                def _encode_segments_mp4(self, segs, cam_cfg, bs, be, out_path, **kwargs):
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(cand_fake, out_path)
                    return True

                def cut_clips_multi(self, **kwargs):
                    d = tmp / "clips" / "2026-12-11"
                    d.mkdir(parents=True, exist_ok=True)
                    out_f = d / "Pull-Up_190935_auto.mp4"
                    shutil.copyfile(cand_fake, out_f)
                    return [{
                        "camera": "Rack Cam",
                        "fileName": out_f.name,
                        "lanUrl": f"/clips/2026-12-11/{out_f.name}",
                        "durationSec": 22,
                        "bytes": out_f.stat().st_size,
                        "startMs": kwargs["start_ms"],
                        "endMs": kwargs["end_ms"],
                        "hasAudio": True,
                    }]

            fake_audit = {
                "status": "OK",
                "clipDurSec": 22.0,
                "repsDetected": 10,
                "detector": "pose_v2",
                "reason": "Clean set",
                "boundaryFlags": [],
                "warnings": [],
                "suggestStartSec": 0.5,
                "suggestEndSec": 21.5,
                "leadDeadSec": 0.5,
                "tailDeadSec": 0.5,
            }

            with mock.patch.object(nca, "_create_offline_cam_service", return_value=FakeSvc()):
                with mock.patch.object(nca, "audit_single_clip", return_value=fake_audit):
                    with mock.patch.object(nca, "_render_proof_strip"):
                        with mock.patch.object(nca, "_render_poster_frame"):
                            # Option A (default review mode): stages candidate, 0 pending attachments
                            rep_a = nca.run_clip_audit(
                                "2026-12-11",
                                root=tmp,
                                backup_dir=bdir,
                                stage_backfills=True,
                            )
                            self.assertEqual(rep_a["scorecard"]["backfillStaged"], 1)
                            self.assertEqual(rep_a["scorecard"]["backfillAutoApplied"], 0)
                            self.assertEqual(rep_a["sets"][0]["backfill"]["state"], "staged")
                            self.assertEqual(len(bm.list_pending_phone_attachments(tmp)["attachments"]), 0)

                            # Option B (graduated auto mode with streak>=10 and status=="OK"): auto-applies & queues phone attach
                            st = bm.load_trust_state(tmp)
                            st["mode"] = "auto"
                            st["cleanStreak"] = 10
                            bm.save_trust_state(tmp, st)

                            rep_b = nca.run_clip_audit(
                                "2026-12-11",
                                root=tmp,
                                backup_dir=bdir,
                                stage_backfills=True,
                            )
                            self.assertEqual(rep_b["scorecard"]["backfillAutoApplied"], 1)
                            self.assertEqual(rep_b["sets"][0]["backfill"]["state"], "auto_applied")
                            self.assertEqual(len(bm.list_pending_phone_attachments(tmp)["attachments"]), 1)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
