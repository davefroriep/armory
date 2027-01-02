"""Comprehensive unit & integration tests for RackClip Step 3A (Buddy Phone-Cam API & R2Store seam).

Covers:
  1. Auth & token enforcement (missing -> 401, wrong/cross-session -> 403, expired -> 410, unknown -> 404).
  2. Traversal blocking & strict Armory isolation (rejects lanUrl/fileName, blocks buddy artifacts on
     unauthenticated rackengine file/delete routes, asserts ZERO disk mutations outside
     `rackclip_sessions/sessions/buddy-*`).
  3. Chunk idempotency, byte caps (413), gap detection (`missingChunks`), rate caps (429), and
     finalize idempotency.
  4. Real FFmpeg finalize transcoding for BOTH H.264 MP4 (iOS-like) and VP8/VP9 WebM (Android-like)
     clips into H.264 + AAC `+faststart` MP4 (`moov` before `mdat`), NVENC->libx264 fallback, and
     Range-206 token-checked streaming.
  5. Single-worker FIFO GPU queue + Active-Cut Yield (Option 4C), optional whole-workout deferral,
     hold fast-path bypass, and mid-queue cancellation on delete.
  6. Mocked `R2Store` 3-method `StorageAdapter` seam + `download_to_temp_file()` cleanup.
  7. Expired Buddy session TTL pruner (`prune_expired_sessions`) + CORS headers.
"""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import numpy as np

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import armory_cam_server as acs
import buddy_api as ba
import rack_engine as re_mod
import storage_adapter as sa


def _generate_test_video(
    out_path: Path,
    *,
    vcodec: str,
    acodec: str,
    duration_sec: float = 1.2,
    size: str = "320x240",
) -> Path:
    ff = ba._resolve_ffmpeg_bin()
    cmd = [
        ff,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f", "lavfi", "-i", f"testsrc=duration={duration_sec}:size={size}:rate=24",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration_sec}",
        "-c:v", vcodec,
        "-pix_fmt", "yuv420p",
        "-c:a", acodec,
        str(out_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if res.returncode != 0 or not out_path.is_file():
        raise RuntimeError(f"Failed generating {out_path.name} ({vcodec}/{acodec}): {res.stderr}")
    return out_path


def _snapshot_tree(root: Path, *, exclude_prefix: Path | None = None) -> dict[str, tuple[int, int]]:
    snap: dict[str, tuple[int, int]] = {}
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        if exclude_prefix is not None and p.resolve().is_relative_to(exclude_prefix.resolve()):
            continue
        st = p.stat()
        snap[p.relative_to(root).as_posix()] = (st.st_size, st.st_mtime_ns)
    return snap


def _make_stub_analyze_result(
    store: sa.LocalDiskStore,
    *,
    session_id: str,
    clip_id: str,
    video_path: Path,
    ex_id: str = "",
    ex_type: str = "",
) -> dict[str, object]:
    is_hold = ex_type == "time"
    vkey = f"sessions/{session_id}/{clip_id}/clip.mp4"
    vurl = store.get_url(vkey)
    base_an = {
        "v": 1,
        "method": "hold_timer" if is_hold else "pose_v2:rfdetr_m+rtmpose-x",
        "mode": "hold" if is_hold else "reps",
        "detectedReps": 0 if is_hold else 2,
        "confidence": 0.91,
        "clipDurSec": 1.2,
        "reps": [] if is_hold else [
            {"n": 1, "startSec": 0.1, "turnSec": 0.35, "endSec": 0.6, "durSec": 0.5, "upSec": 0.25, "downSec": 0.25, "pauseSec": 0.0},
            {"n": 2, "startSec": 0.65, "turnSec": 0.9, "endSec": 1.15, "durSec": 0.5, "upSec": 0.25, "downSec": 0.25, "pauseSec": 0.0},
        ],
        "analyzedAtMs": int(time.time() * 1000),
    }
    bar_path = None if is_hold else [
        {"t": 0.1, "x": 0.5, "y": 0.4, "conf": 0.92, "source": "wrist"},
        {"t": 0.35, "x": 0.51, "y": 0.62, "conf": 0.94, "source": "wrist"},
        {"t": 0.6, "x": 0.5, "y": 0.41, "conf": 0.93, "source": "wrist"},
    ]
    ra_doc = re_mod.build_analytics_sidecar(base_an, clip_id=clip_id, pose_backend="rfdetr_m+rtmpose-x", bar_path=bar_path)
    rr_doc = re_mod.build_load_sidecar(clip_id=clip_id, status="pending", equipment="other")
    rc_doc = re_mod.build_clip_sidecar(
        clip_id=clip_id,
        session_id=session_id,
        file_name=video_path.name,
        storage_key=vkey,
        url=vurl,
        source_kind="phone_stream",
        camera="",
        station=None,
        zero_roi=True,
        pose_backend="rfdetr_m+rtmpose-x",
        bytes_size=video_path.stat().st_size,
        fps=24.0,
        width=320,
        height=240,
        duration_sec=1.2,
        ex_id=ex_id,
        detector=ra_doc["method"],
        confidence=0.91,
        rep_count=float(ra_doc["detectedReps"]),
        low_rep_verified=(not is_hold),
        is_hold=is_hold,
    )
    eng = re_mod.RackEngine(storage=store)
    urls = eng.save_sidecars(session_id, clip_id, clip_doc=rc_doc, analytics_doc=ra_doc, load_doc=rr_doc)
    return {"clip": rc_doc, "analytics": ra_doc, "load": rr_doc, "urls": urls}


class _FakeS3Error(Exception):
    def __init__(self, code: str, status: int) -> None:
        super().__init__(f"{code} ({status})")
        self.response = {"Error": {"Code": code}, "ResponseMetadata": {"HTTPStatusCode": status}}


class _FakeS3Client:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], tuple[bytes, str | None]] = {}
        self.presigned_calls: list[tuple[str, dict[str, str], int]] = []

    def put_object(self, *, Bucket: str, Key: str, Body: object, ContentType: str | None = None) -> dict[str, str]:
        if isinstance(Body, (bytes, bytearray)):
            raw = bytes(Body)
        else:
            raw = Body.read()  # type: ignore[union-attr]
        self.objects[(Bucket, Key)] = (raw, ContentType)
        return {"ETag": "mock-etag"}

    def head_object(self, *, Bucket: str, Key: str) -> dict[str, int]:
        if (Bucket, Key) not in self.objects:
            raise _FakeS3Error("404", 404)
        return {"ContentLength": len(self.objects[(Bucket, Key)][0])}

    def delete_object(self, *, Bucket: str, Key: str) -> dict[str, object]:
        self.objects.pop((Bucket, Key), None)
        return {"DeleteMarker": True}

    def generate_presigned_url(self, ClientMethod: str, *, Params: dict[str, str], ExpiresIn: int) -> str:
        self.presigned_calls.append((ClientMethod, dict(Params), int(ExpiresIn)))
        return f"https://fake.r2.cloudflarestorage.com/{Params['Bucket']}/{Params['Key']}?exp={ExpiresIn}"

    def download_file(self, bucket: str, key: str, filename: str) -> None:
        if (bucket, key) not in self.objects:
            raise _FakeS3Error("NoSuchKey", 404)
        Path(filename).write_bytes(self.objects[(bucket, key)][0])


class TestR2StoreSeam(unittest.TestCase):
    def test_r2_store_conforms_to_storage_adapter_and_cleans_temp_files(self) -> None:
        fake_s3 = _FakeS3Client()
        r2 = sa.R2Store("rackclip-beta", "acct123", s3_client=fake_s3)
        self.assertIsInstance(r2, sa.StorageAdapter)
        self.assertEqual(r2.endpoint_url, "https://acct123.r2.cloudflarestorage.com")

        # save_file with bytes, Path, and BinaryIO
        k1 = r2.save_file("sessions/buddy-abc123456789/clip-12345678/clip.json", b'{"ok":true}', content_type="application/json")
        self.assertEqual(k1, "sessions/buddy-abc123456789/clip-12345678/clip.json")
        url = r2.get_url(k1, expires_sec=900)
        self.assertIn("exp=900", url)
        self.assertIn("rackclip-beta", url)

        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "sample.mp4"
            src.write_bytes(b"FAKE-MP4-BYTES")
            k2 = r2.save_file("sessions/buddy-abc123456789/clip-12345678/clip.mp4", src, content_type="video/mp4")
            k3 = r2.save_file("sessions/buddy-abc123456789/clip-12345678/load.json", io.BytesIO(b"{}"), content_type="application/json")
            self.assertEqual(fake_s3.objects[("rackclip-beta", k3)][0], b"{}")

            # download_to_temp_file cleans up on normal exit AND on exception
            seen_path: Path | None = None
            with r2.download_to_temp_file(k2) as tmp:
                seen_path = tmp
                self.assertTrue(tmp.is_file())
                self.assertEqual(tmp.read_bytes(), b"FAKE-MP4-BYTES")
            assert seen_path is not None
            self.assertFalse(seen_path.exists())

            seen_err_path: Path | None = None
            with self.assertRaises(RuntimeError):
                with r2.download_to_temp_file(k2) as tmp2:
                    seen_err_path = tmp2
                    self.assertTrue(tmp2.is_file())
                    raise RuntimeError("boom")
            assert seen_err_path is not None
            self.assertFalse(seen_err_path.exists())

        # Traversal rejected
        with self.assertRaises(ValueError):
            r2.save_file("../escape.txt", b"x")
        with self.assertRaises(ValueError):
            r2.get_url("sessions/../../secret")

        # delete_file returns True once, False when absent
        self.assertTrue(r2.delete_file(k1))
        self.assertFalse(r2.delete_file(k1))


class TestBuddyApiEndToEndAndIsolation(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        # Seed personal Armory fixtures that Buddy must NEVER read or mutate
        (self.root / "clips" / "2027-01-01").mkdir(parents=True)
        (self.root / "clips" / "index.jsonl").write_text('{"fileName":"personal.mp4"}\n', encoding="utf-8")
        (self.root / "clips" / "2027-01-01" / "personal.mp4").write_bytes(b"PERSONAL_VIDEO")
        (self.root / "audits").mkdir()
        (self.root / "audits" / "audit.json").write_text('{"personal":true}\n', encoding="utf-8")
        (self.root / "calibration").mkdir()
        (self.root / "calibration" / "pose_profiles.json").write_text("{}\n", encoding="utf-8")
        (self.root / "stations.json").write_text('{"defaultCamera":"Rack Cam"}\n', encoding="utf-8")

        self.svc = acs.ArmoryCamService(
            root_dir=self.root,
            voice_autostart=False,
            role="clips",
        )
        self.app = acs.create_app(self.svc)
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        try:
            self.svc.stop_background()
        except Exception:
            pass
        self._td.cleanup()

    def test_buddy_web_app_static_route_is_contained_and_cache_safe(self) -> None:
        web = self.root / "dist-buddy"
        (web / "assets").mkdir(parents=True)
        (web / "index.html").write_text("<!doctype html><title>Buddy</title>", encoding="utf-8")
        (web / "assets" / "index-abc123.js").write_text("console.log(1)", encoding="utf-8")
        (self.root / "secret.txt").write_text("nope", encoding="utf-8")
        with mock.patch.dict(os.environ, {"RACKCLIP_BUDDY_WEB_DIR": str(web)}):
            client = acs.create_app(self.svc).test_client()
        r_redir = client.get("/api/rackclip/buddy/app")
        self.assertEqual(r_redir.status_code, 308)
        self.assertEqual(r_redir.headers["Location"].rsplit("/", 2)[-2:], ["app", ""])
        r_idx = client.get("/api/rackclip/buddy/app/")
        self.assertEqual(r_idx.status_code, 200)
        self.assertIn("text/html", r_idx.headers["Content-Type"])
        self.assertEqual(r_idx.headers["Cache-Control"], "no-cache")
        self.assertIn("camera=(self)", r_idx.headers["Permissions-Policy"])
        r_js = client.get("/api/rackclip/buddy/app/assets/index-abc123.js")
        self.assertEqual(r_js.status_code, 200)
        self.assertIn("javascript", r_js.headers["Content-Type"])
        self.assertIn("immutable", r_js.headers["Cache-Control"])
        for bad in ("/api/rackclip/buddy/app/../secret.txt", "/api/rackclip/buddy/app/%2e%2e/secret.txt", "/api/rackclip/buddy/app/missing.js"):
            self.assertIn(client.get(bad).status_code, (404, 308), bad)
        with mock.patch.dict(os.environ, {"RACKCLIP_BUDDY_WEB_DIR": str(self.root / "not-built")}):
            unbuilt = acs.create_app(self.svc).test_client()
        self.assertEqual(unbuilt.get("/api/rackclip/buddy/app/").status_code, 503)

    def test_auth_cross_session_traversal_and_armory_field_rejection(self) -> None:
        r_a = self.client.post("/api/rackclip/buddy/sessions", json={"label": "Alex"})
        self.assertEqual(r_a.status_code, 201)
        sa_doc = r_a.get_json()
        self.assertTrue(sa_doc["ok"])
        self.assertRegex(sa_doc["sessionId"], r"^buddy-")
        sid_a, tok_a = sa_doc["sessionId"], sa_doc["token"]

        r_b = self.client.post("/api/rackclip/buddy/sessions", json={"label": "Sam"})
        self.assertEqual(r_b.status_code, 201)
        sb_doc = r_b.get_json()
        sid_b, tok_b = sb_doc["sessionId"], sb_doc["token"]

        # Missing token -> 401
        self.assertEqual(self.client.get(f"/api/rackclip/buddy/sessions/{sid_a}").status_code, 401)
        self.assertEqual(self.client.post(f"/api/rackclip/buddy/sessions/{sid_a}/clips", json={}).status_code, 401)

        # Wrong token & cross-session token -> 403
        self.assertEqual(
            self.client.get(f"/api/rackclip/buddy/sessions/{sid_a}", headers={"Authorization": "Bearer wrong-tok"}).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(f"/api/rackclip/buddy/sessions/{sid_b}", headers={"Authorization": f"Bearer {tok_a}"}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(f"/api/rackclip/buddy/sessions/{sid_b}/clips", headers={"X-RackClip-Token": tok_a}, json={}).status_code,
            403,
        )

        # Unknown session with valid-looking ID -> 404
        self.assertEqual(
            self.client.get("/api/rackclip/buddy/sessions/buddy-doesnotexist1234", headers={"Authorization": f"Bearer {tok_a}"}).status_code,
            404,
        )

        # Traversal & non-buddy session IDs rejected
        self.assertEqual(
            self.client.get("/api/rackclip/buddy/sessions/standalone", headers={"Authorization": f"Bearer {tok_a}"}).status_code,
            400,
        )
        self.assertEqual(
            self.client.get(f"/api/rackclip/buddy/files/sessions/{sid_a}/session.json?token={tok_a}").status_code,
            403,
        )
        self.assertEqual(
            self.client.get(f"/api/rackclip/buddy/files/sessions/{sid_a}/../../clips/index.jsonl?token={tok_a}").status_code,
            403,
        )
        # Unauthenticated rackengine file/delete routes must block buddy sessions
        self.assertEqual(
            self.client.get(f"/api/clips/rackengine/files/sessions/{sid_a}/session.json").status_code,
            403,
        )
        self.assertEqual(
            self.client.delete(f"/api/rackclip/sessions/{sid_a}/clip-12345678").status_code,
            403,
        )

        # Forbidden Armory fields (`lanUrl`, `fileName`) rejected with 400
        self.assertEqual(
            self.client.post(
                f"/api/rackclip/buddy/sessions/{sid_a}/clips",
                headers={"Authorization": f"Bearer {tok_a}"},
                json={"lanUrl": "/clips/2027-01-01/personal.mp4"},
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                f"/api/rackclip/buddy/sessions/{sid_a}/clips",
                headers={"Authorization": f"Bearer {tok_a}"},
                json={"fileName": "personal.mp4"},
            ).status_code,
            400,
        )

        # Expired session -> 410
        sess_path = self.root / "rackclip_sessions" / "sessions" / sid_b / "session.json"
        raw_sb = json.loads(sess_path.read_text(encoding="utf-8"))
        raw_sb["expiresAtMs"] = 1000
        sess_path.write_text(json.dumps(raw_sb), encoding="utf-8")
        self.assertEqual(
            self.client.get(f"/api/rackclip/buddy/sessions/{sid_b}", headers={"Authorization": f"Bearer {tok_b}"}).status_code,
            410,
        )

        # CORS headers allow PUT + Authorization + X-RackClip-Token; GitHub Pages allowed ONLY on buddy routes
        pre = self.client.options(
            f"/api/rackclip/buddy/sessions/{sid_a}/clips",
            headers={"Origin": "https://davefroriep.github.io"},
        )
        self.assertIn(pre.status_code, (200, 204))
        self.assertEqual(pre.headers.get("Access-Control-Allow-Origin"), "https://davefroriep.github.io")
        self.assertIn("PUT", pre.headers.get("Access-Control-Allow-Methods", ""))
        self.assertIn("Authorization", pre.headers.get("Access-Control-Allow-Headers", ""))
        self.assertIn("X-RackClip-Token", pre.headers.get("Access-Control-Allow-Headers", ""))
        # Armory mutating endpoint still blocks GitHub Pages origin
        blocked = self.client.post(
            "/api/clips/rackengine/analyze",
            headers={"Origin": "https://davefroriep.github.io"},
            json={},
        )
        self.assertEqual(blocked.status_code, 403)

    def test_chunk_idempotency_caps_rate_limits_and_gap_detection(self) -> None:
        buddy = self.svc.get_buddy_service()
        buddy.limits = ba.BuddyLimits(
            max_chunk_bytes=1024,
            max_clip_bytes=2048,
            max_chunks_per_clip=10,
            max_clips_per_session=2,
            sessions_per_ip_per_hour=2,
            clips_per_session_per_hour=10,
            chunks_per_session_per_min=50,
            finalizes_per_session_per_hour=10,
        )
        # Session IP rate limit (limit=2)
        s1 = self.client.post("/api/rackclip/buddy/sessions", json={}).get_json()
        s2 = self.client.post("/api/rackclip/buddy/sessions", json={}).get_json()
        s3 = self.client.post("/api/rackclip/buddy/sessions", json={})
        self.assertTrue(s1["ok"] and s2["ok"])
        self.assertEqual(s3.status_code, 429)
        self.assertIn("Retry-After", s3.headers)

        sid, tok = s1["sessionId"], s1["token"]
        hdr = {"Authorization": f"Bearer {tok}"}

        c1 = self.client.post(f"/api/rackclip/buddy/sessions/{sid}/clips", headers=hdr, json={}).get_json()
        cid = c1["clipId"]

        # Oversize single chunk -> 413
        r_big = self.client.put(f"/api/rackclip/buddy/sessions/{sid}/clips/{cid}/chunks/0", headers=hdr, data=b"x" * 1025)
        self.assertEqual(r_big.status_code, 413)

        # Upload chunk 0, then duplicate chunk 0 (idempotent)
        chunk0 = b"A" * 900
        r0 = self.client.put(f"/api/rackclip/buddy/sessions/{sid}/clips/{cid}/chunks/0", headers=hdr, data=chunk0)
        self.assertEqual(r0.status_code, 200)
        self.assertFalse(r0.get_json()["duplicate"])
        self.assertEqual(r0.get_json()["totalBytes"], 900)

        r0_dup = self.client.put(f"/api/rackclip/buddy/sessions/{sid}/clips/{cid}/chunks/0", headers=hdr, data=chunk0)
        self.assertEqual(r0_dup.status_code, 200)
        self.assertTrue(r0_dup.get_json()["duplicate"])
        self.assertEqual(r0_dup.get_json()["totalBytes"], 900)

        # Upload chunk 2 (skipping 1) -> finalize detects missingChunks=[1]
        r2 = self.client.put(f"/api/rackclip/buddy/sessions/{sid}/clips/{cid}/chunks/2", headers=hdr, data=b"C" * 900)
        self.assertEqual(r2.status_code, 200)
        r_gap = self.client.post(f"/api/rackclip/buddy/sessions/{sid}/clips/{cid}/finalize", headers=hdr, json={"totalChunks": 3})
        self.assertEqual(r_gap.status_code, 400)
        self.assertEqual(r_gap.get_json()["missingChunks"], [1])

        # Prefix finalize without `truncate` still refuses stranded chunks past the prefix
        r_pref = self.client.post(f"/api/rackclip/buddy/sessions/{sid}/clips/{cid}/finalize", headers=hdr, json={"totalChunks": 1})
        self.assertEqual(r_pref.status_code, 400)
        self.assertEqual(r_pref.get_json()["unexpectedChunks"], [2])
        # `truncate` must be a boolean and requires an explicit totalChunks
        r_bad = self.client.post(f"/api/rackclip/buddy/sessions/{sid}/clips/{cid}/finalize", headers=hdr, json={"totalChunks": 1, "truncate": "yes"})
        self.assertEqual(r_bad.status_code, 400)
        r_nototal = self.client.post(f"/api/rackclip/buddy/sessions/{sid}/clips/{cid}/finalize", headers=hdr, json={"truncate": True})
        self.assertEqual(r_nototal.status_code, 400)

        # Cumulative clip byte cap (900 + 900 + 500 > 2048) -> 413
        r1_over = self.client.put(f"/api/rackclip/buddy/sessions/{sid}/clips/{cid}/chunks/1", headers=hdr, data=b"B" * 500)
        self.assertEqual(r1_over.status_code, 413)

        # Max clips per session cap (limit=2)
        c2 = self.client.post(f"/api/rackclip/buddy/sessions/{sid}/clips", headers=hdr, json={})
        self.assertEqual(c2.status_code, 201)
        c3 = self.client.post(f"/api/rackclip/buddy/sessions/{sid}/clips", headers=hdr, json={})
        self.assertEqual(c3.status_code, 429)

    def test_ffmpeg_finalize_mp4_and_webm_streaming_and_zero_disk_leak(self) -> None:
        buddy_root = self.root / "rackclip_sessions" / "sessions"
        snap_before = _snapshot_tree(self.root, exclude_prefix=buddy_root)

        buddy = self.svc.get_buddy_service()
        # Stub heavy ONNX inference for fast deterministic unit test while running REAL FFmpeg finalize
        def _fake_analyze(video_path, *, clip_id=None, session_id="standalone", ex_id="", ex_type="", **kw):
            self.assertTrue(kw.get("zero_roi"))
            self.assertEqual(kw.get("source_kind"), "phone_stream")
            self.assertEqual(kw.get("camera"), "")
            self.assertEqual(kw.get("pose_backend"), ba.DEFAULT_BUDDY_POSE_BACKEND)
            self.assertTrue(kw.get("include_bar_path"))
            self.assertTrue(kw.get("include_load_seam"))
            self.assertTrue(kw.get("persist"))
            self.assertFalse(kw.get("copy_video_to_store"))
            return _make_stub_analyze_result(
                buddy.store,
                session_id=session_id,
                clip_id=str(clip_id),
                video_path=Path(video_path),
                ex_id=ex_id,
                ex_type=ex_type,
            )

        with mock.patch.object(buddy.engine, "analyze_clip", side_effect=_fake_analyze):
            s_doc = self.client.post("/api/rackclip/buddy/sessions", json={"label": "CodecTest"}).get_json()
            sid, tok = s_doc["sessionId"], s_doc["token"]
            hdr = {"Authorization": f"Bearer {tok}"}

            with tempfile.TemporaryDirectory() as media_td:
                mp4_src = _generate_test_video(Path(media_td) / "ios.mp4", vcodec="libx264", acodec="aac")
                webm_src = _generate_test_video(Path(media_td) / "android.webm", vcodec="libvpx", acodec="libopus")

                for label, src_path, mime in (
                    ("ios_mp4", mp4_src, "video/mp4"),
                    ("android_webm", webm_src, "video/webm"),
                ):
                    raw = src_path.read_bytes()
                    # Slice into 3 binary chunks (simulating MediaRecorder timeslice)
                    n1 = len(raw) // 3
                    n2 = (2 * len(raw)) // 3
                    parts = [raw[:n1], raw[n1:n2], raw[n2:]]

                    c_resp = self.client.post(
                        f"/api/rackclip/buddy/sessions/{sid}/clips",
                        headers=hdr,
                        json={"mime": mime, "exName": f"Squat {label}"},
                    )
                    self.assertEqual(c_resp.status_code, 201)
                    cid = c_resp.get_json()["clipId"]

                    for idx, part in enumerate(parts):
                        p_resp = self.client.put(
                            f"/api/rackclip/buddy/sessions/{sid}/clips/{cid}/chunks/{idx}",
                            headers={**hdr, "Content-Type": mime},
                            data=part,
                        )
                        self.assertEqual(p_resp.status_code, 200)

                    fin = self.client.post(
                        f"/api/rackclip/buddy/sessions/{sid}/clips/{cid}/finalize",
                        headers=hdr,
                        json={"totalChunks": len(parts)},
                    )
                    self.assertEqual(fin.status_code, 202, fin.get_data(as_text=True))
                    fin_doc = fin.get_json()
                    self.assertIn(fin_doc["transcodeCodec"], ("h264_nvenc", "libx264"))

                    # Finalize idempotency check
                    fin2 = self.client.post(
                        f"/api/rackclip/buddy/sessions/{sid}/clips/{cid}/finalize",
                        headers=hdr,
                        json={"totalChunks": len(parts)},
                    )
                    self.assertEqual(fin2.status_code, 200)
                    self.assertTrue(fin2.get_json()["alreadyFinalized"])

                    # Poll until done
                    deadline = time.monotonic() + 10.0
                    job_doc = None
                    while time.monotonic() < deadline:
                        j_resp = self.client.get(f"/api/rackclip/buddy/sessions/{sid}/clips/{cid}/job", headers=hdr)
                        self.assertEqual(j_resp.status_code, 200)
                        job_doc = j_resp.get_json()
                        if job_doc["state"] in ("done", "error"):
                            break
                        time.sleep(0.05)
                    assert job_doc is not None
                    self.assertEqual(job_doc["state"], "done", job_doc)
                    self.assertEqual(job_doc["result"]["clip"]["module"], "RC")
                    self.assertEqual(job_doc["result"]["analytics"]["module"], "RA")
                    self.assertEqual(job_doc["result"]["load"]["module"], "RR")
                    self.assertGreaterEqual(len(job_doc["result"]["analytics"]["barPath"]), 3)

                    # Verify temporary chunks removed and +faststart MP4 (`moov` precedes `mdat`)
                    chunks_dir = self.root / "rackclip_sessions" / "sessions" / sid / cid / "_chunks"
                    self.assertFalse(chunks_dir.exists())
                    final_mp4 = self.root / "rackclip_sessions" / "sessions" / sid / cid / "clip.mp4"
                    mp4_head = final_mp4.read_bytes()
                    self.assertIn(b"moov", mp4_head)
                    self.assertIn(b"mdat", mp4_head)
                    self.assertLess(mp4_head.index(b"moov"), mp4_head.index(b"mdat"), "+faststart must place moov before mdat")

                    # Token-checked Range-206 streaming + JSON sidecar fetch
                    v_url = job_doc["result"]["urls"]["video"]
                    self.assertEqual(self.client.get(v_url).status_code, 401)
                    self.assertEqual(self.client.get(f"{v_url}?token=wrong").status_code, 403)
                    r206 = self.client.get(f"{v_url}?token={tok}", headers={"Range": "bytes=0-1023"})
                    self.assertEqual(r206.status_code, 206)
                    self.assertEqual(len(r206.data), 1024)
                    self.assertEqual(r206.headers.get("Accept-Ranges"), "bytes")
                    r206.close()

                    ra_url = job_doc["result"]["urls"]["analytics"]
                    r_ra = self.client.get(ra_url, headers=hdr)
                    self.assertEqual(r_ra.status_code, 200)
                    self.assertEqual(r_ra.get_json()["module"], "RA")

            # Listing returns ONLY this session's clips
            lst = self.client.get(f"/api/rackclip/buddy/sessions/{sid}", headers=hdr).get_json()
            self.assertEqual(len(lst["clips"]), 2)

            # Delete both clips and verify cleanup
            for item in lst["clips"]:
                d_resp = self.client.delete(f"/api/rackclip/buddy/sessions/{sid}/clips/{item['clipId']}", headers=hdr)
                self.assertEqual(d_resp.status_code, 200)
                self.assertTrue(d_resp.get_json()["deleted"]["clip.mp4"])
                self.assertFalse((self.root / "rackclip_sessions" / "sessions" / sid / item["clipId"]).exists())

        # Strict zero-leak assertion outside rackclip_sessions/sessions/buddy-*
        snap_after = _snapshot_tree(self.root, exclude_prefix=buddy_root)
        self.assertEqual(snap_before, snap_after)

    def test_truncate_finalize_saves_prefix_and_drops_stranded_chunks(self) -> None:
        buddy = self.svc.get_buddy_service()

        def _fake_analyze(video_path, *, clip_id=None, session_id="standalone", ex_id="", ex_type="", **kw):
            return _make_stub_analyze_result(
                buddy.store, session_id=session_id, clip_id=str(clip_id), video_path=Path(video_path), ex_id=ex_id, ex_type=ex_type,
            )

        with mock.patch.object(buddy.engine, "analyze_clip", side_effect=_fake_analyze):
            s_doc = self.client.post("/api/rackclip/buddy/sessions", json={}).get_json()
            sid, tok = s_doc["sessionId"], s_doc["token"]
            hdr = {"Authorization": f"Bearer {tok}"}
            with tempfile.TemporaryDirectory() as media_td:
                raw = _generate_test_video(Path(media_td) / "a.webm", vcodec="libvpx", acodec="libopus").read_bytes()
            cid = self.client.post(f"/api/rackclip/buddy/sessions/{sid}/clips", headers=hdr, json={"mime": "video/webm"}).get_json()["clipId"]
            half = len(raw) // 2
            for idx, part in ((0, raw[:half]), (1, raw[half:]), (3, b"stranded-after-gap")):
                r = self.client.put(f"/api/rackclip/buddy/sessions/{sid}/clips/{cid}/chunks/{idx}", headers=hdr, data=part)
                self.assertEqual(r.status_code, 200)
            fin = self.client.post(
                f"/api/rackclip/buddy/sessions/{sid}/clips/{cid}/finalize", headers=hdr, json={"totalChunks": 2, "truncate": True},
            )
            self.assertEqual(fin.status_code, 202, fin.get_data(as_text=True))
            chunks_dir = self.root / "rackclip_sessions" / "sessions" / sid / cid / "_chunks"
            self.assertFalse(chunks_dir.exists() and any(chunks_dir.iterdir()), "stranded chunk must be cleaned up")
            self.client.delete(f"/api/rackclip/buddy/sessions/{sid}/clips/{cid}", headers=hdr)

    def test_stale_finalizing_after_restart_is_recoverable(self) -> None:
        buddy = self.svc.get_buddy_service()
        s_doc = self.client.post("/api/rackclip/buddy/sessions", json={}).get_json()
        sid, tok = s_doc["sessionId"], s_doc["token"]
        hdr = {"Authorization": f"Bearer {tok}"}
        cid = self.client.post(f"/api/rackclip/buddy/sessions/{sid}/clips", headers=hdr, json={}).get_json()["clipId"]
        self.assertEqual(self.client.put(f"/api/rackclip/buddy/sessions/{sid}/clips/{cid}/chunks/0", headers=hdr, data=b"x" * 10).status_code, 200)
        # Simulate a crash mid-transcode: status persisted as finalizing, no live transcode in this process
        with buddy._meta_lock:
            doc = buddy._load_session_raw(sid)
            doc["clips"][cid]["status"] = "finalizing"
            buddy._save_session_raw(sid, doc)
        lst = self.client.get(f"/api/rackclip/buddy/sessions/{sid}", headers=hdr).get_json()
        self.assertEqual(lst["clips"][0]["status"], "uploading")
        # A live in-flight finalize still 409s
        buddy._finalizing_inflight.add((sid, cid))
        self.assertEqual(self.client.post(f"/api/rackclip/buddy/sessions/{sid}/clips/{cid}/finalize", headers=hdr, json={"totalChunks": 1}).status_code, 409)
        buddy._finalizing_inflight.discard((sid, cid))
        # Stale: finalize proceeds (junk bytes -> ffmpeg 422, proving it got past the 409 gate) instead of 409 forever
        r = self.client.post(f"/api/rackclip/buddy/sessions/{sid}/clips/{cid}/finalize", headers=hdr, json={"totalChunks": 1})
        self.assertNotEqual(r.status_code, 409, r.get_data(as_text=True))
        self.assertNotIn((sid, cid), buddy._finalizing_inflight)

    def test_nvenc_fallback_to_libx264(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            src = _generate_test_video(Path(td) / "in.webm", vcodec="libvpx", acodec="libopus", duration_sec=0.6)
            dst = Path(td) / "out.mp4"
            real_run = subprocess.run
            calls: list[list[str]] = []

            def _flaky_nvenc(cmd, *args, **kwargs):
                calls.append(list(cmd))
                if "h264_nvenc" in cmd:
                    return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="NVENC busy simulated")
                return real_run(cmd, *args, **kwargs)

            with mock.patch.object(ba, "_probe_nvenc_available", return_value=True):
                with mock.patch.object(ba.subprocess, "run", side_effect=_flaky_nvenc):
                    info = ba.transcode_to_h264_faststart(src, dst)
            self.assertEqual(info["codec"], "libx264")
            self.assertTrue(dst.is_file() and dst.stat().st_size > 0)
            self.assertTrue(any("h264_nvenc" in c for c in calls))
            self.assertTrue(any("libx264" in c for c in calls))


class TestBuddyFifoQueueAndDeferral(unittest.TestCase):
    def test_fifo_single_worker_active_cut_yield_whole_workout_and_hold_bypass(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = sa.LocalDiskStore(Path(td) / "rackclip_sessions", url_prefix=ba.BUDDY_URL_PREFIX)
            live_cut_flag = {"active": True}
            workout_flag = {"active": True}

            buddy = ba.BuddyService(
                store=store,
                is_live_cut_active_fn=lambda: live_cut_flag["active"],
                is_workout_active_fn=lambda: workout_flag["active"],
                defer_whole_workout=False,  # Option 4C default: yield to active cuts only
                defer_poll_sec=0.03,
            )
            order: list[str] = []
            concurrent = {"cur": 0, "max": 0}
            lock = threading.Lock()
            gate = threading.Event()

            def _stub_analyze(video_path, *, clip_id=None, session_id="standalone", ex_type="", **kw):
                with lock:
                    concurrent["cur"] += 1
                    concurrent["max"] = max(concurrent["max"], concurrent["cur"])
                    order.append(str(clip_id))
                try:
                    if ex_type != "time":
                        gate.wait(timeout=0.08)
                    return _make_stub_analyze_result(
                        store, session_id=session_id, clip_id=str(clip_id), video_path=Path(video_path), ex_type=ex_type,
                    )
                finally:
                    with lock:
                        concurrent["cur"] -= 1

            try:
                with mock.patch.object(buddy.engine, "analyze_clip", side_effect=_stub_analyze):
                    s = buddy.create_session()
                    sid, tok = s["sessionId"], s["token"]
                    c1 = buddy.create_clip(sid, tok, body={"exName": "Squat"})["clipId"]
                    c2 = buddy.create_clip(sid, tok, body={"exName": "Bench"})["clipId"]

                    for cid in (c1, c2):
                        store.save_file(f"sessions/{sid}/{cid}/clip.mp4", b"FAKE_MP4", content_type="video/mp4")
                        buddy._enqueue_job(sid, cid, {"exName": "Squat", "exType": "weight"})

                    time.sleep(0.12)
                    j1 = buddy.get_job(sid, tok, c1)
                    self.assertEqual(j1["state"], "queued")
                    self.assertTrue(j1["deferredForWorkout"])

                    # Clear active live cut while workout_flag is STILL True -> Option 4C runs immediately!
                    live_cut_flag["active"] = False
                    deadline = time.monotonic() + 5.0
                    while time.monotonic() < deadline:
                        if buddy.get_job(sid, tok, c1)["state"] == "done" and buddy.get_job(sid, tok, c2)["state"] == "done":
                            break
                        time.sleep(0.03)

                    self.assertEqual(buddy.get_job(sid, tok, c1)["state"], "done")
                    self.assertEqual(buddy.get_job(sid, tok, c2)["state"], "done")
                    self.assertEqual(order, [c1, c2])
                    self.assertEqual(concurrent["max"], 1)

                    # Optional strict whole-workout deferral defers non-hold, but timed hold still bypasses!
                    buddy.defer_whole_workout = True
                    c_hold = buddy.create_clip(sid, tok, body={"exName": "Plank", "exType": "time"})["clipId"]
                    store.save_file(f"sessions/{sid}/{c_hold}/clip.mp4", b"FAKE_MP4", content_type="video/mp4")
                    buddy._enqueue_job(sid, c_hold, {"exName": "Plank", "exType": "time"})
                    deadline = time.monotonic() + 3.0
                    while time.monotonic() < deadline:
                        if buddy.get_job(sid, tok, c_hold)["state"] == "done":
                            break
                        time.sleep(0.02)
                    self.assertEqual(buddy.get_job(sid, tok, c_hold)["state"], "done")
            finally:
                buddy.stop()

    def test_prune_expired_sessions_only_removes_expired_buddy_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "rackclip_sessions"
            store = sa.LocalDiskStore(root, url_prefix=ba.BUDDY_URL_PREFIX)
            buddy = ba.BuddyService(store=store)
            s_exp = buddy.create_session()["sessionId"]
            s_live = buddy.create_session()["sessionId"]
            # Non-buddy session must never be touched
            store.save_file("sessions/standalone/clip1/clip.json", b"{}")

            p_exp = store.resolve_local_path(f"sessions/{s_exp}/session.json")
            doc_exp = json.loads(p_exp.read_text(encoding="utf-8"))
            doc_exp["expiresAtMs"] = 1000
            p_exp.write_text(json.dumps(doc_exp), encoding="utf-8")

            dry = ba.prune_expired_sessions(root, dry_run=True)
            self.assertEqual(dry["removed"], [s_exp])
            self.assertTrue((root / "sessions" / s_exp).is_dir())

            res = ba.prune_expired_sessions(root, dry_run=False)
            self.assertTrue(res["ok"])
            self.assertEqual(res["removed"], [s_exp])
            self.assertEqual(res["kept"], [s_live])
            self.assertFalse((root / "sessions" / s_exp).exists())
            self.assertTrue((root / "sessions" / s_live).is_dir())
            self.assertTrue((root / "sessions" / "standalone" / "clip1" / "clip.json").is_file())


class TestStep3CPortraitBarPathGeminiAndAutoTrim(unittest.TestCase):
    def _make_portrait_squat_frames(
        self,
        *,
        med_bh: float = 0.832,
        med_cx: float = 0.507,
        cx_drift: float = 0.0,
        frame_w: int = 720,
        frame_h: int = 1280,
    ) -> list[object]:
        import lift_detector as ld

        frames: list[ld.PoseFrame] = []
        n = 40
        # 3 clean squat cycles across 0..7.8 s (matching Jenna's real air-squat kinematics)
        for i in range(n):
            t = i * 0.2
            phase = 0.0
            if 0.8 <= t <= 7.4:
                # 3 cycles over 6.6s -> 2.2s/rep
                phase = 0.5 - 0.5 * float(np.cos(2.0 * np.pi * (t - 0.8) / 2.2))
            cx = med_cx + (cx_drift * (i / max(1, n - 1))) + 0.01 * float(np.sin(i * 0.7))
            hip_y = 0.56 + 0.12 * phase
            sh_y = 0.24 + 0.34 * phase
            # Hands held near chest/shoulders so wrists ride vertically with shoulders (small elbow change)
            wrist_y = sh_y + 0.09 + 0.03 * phase
            bh = med_bh - 0.30 * phase
            knee_ang = 176.0 - 68.0 * phase
            elbow_ang = 34.0 + 14.0 * phase
            frames.append(
                ld.PoseFrame(
                    t=t,
                    present=True,
                    cx=cx,
                    cy=0.52 + 0.10 * phase,
                    bw=0.36,
                    bh=bh,
                    torso_ang=6.0 + 16.0 * phase,
                    sh_y=sh_y,
                    hip_y=hip_y,
                    wrist_y=wrist_y,
                    wrist_to_sh_y=(wrist_y - sh_y) / 0.28,
                    elbow_ang=elbow_ang,
                    knee_ang=knee_ang,
                    torso_len=0.28,
                    wrist_conf=0.88,
                    torso_cx=cx,
                    wrist_x=cx + 0.02,
                    hip_x=cx,
                    frame_w=frame_w,
                    frame_h=frame_h,
                )
            )
        return frames

    def test_portrait_med_bh_above_078_counts_3_reps_while_preserving_basement_and_walkby_guards(self) -> None:
        import lift_detector as ld

        # 1) Portrait 720x1280 with med_bh=0.832 -> counts 3 reps automatically AND with zero_roi=True
        pf_port = self._make_portrait_squat_frames(med_bh=0.832, frame_w=720, frame_h=1280)
        cyc_auto = ld._detect_rep_cycles(pf_port, 0, len(pf_port) - 1)
        self.assertIsNotNone(cyc_auto)
        self.assertEqual(cyc_auto["repCount"], 3.0)

        cyc_zroi = ld._detect_rep_cycles(pf_port, 0, len(pf_port) - 1, zero_roi=True)
        self.assertIsNotNone(cyc_zroi)
        self.assertEqual(cyc_zroi["repCount"], 3.0)

        # Off-center portrait lifter (med_cx=0.26) also accepted in zero_roi / portrait
        pf_left = self._make_portrait_squat_frames(med_bh=0.832, med_cx=0.26, frame_w=720, frame_h=1280)
        cyc_left = ld._detect_rep_cycles(pf_left, 0, len(pf_left) - 1, zero_roi=True)
        self.assertIsNotNone(cyc_left)
        self.assertEqual(cyc_left["repCount"], 3.0)

        # 2) Basement 16:9 landscape DVR (`zero_roi=False`, 1920x1080) with `med_bh > 0.78` STILL rejects
        pf_land_big = self._make_portrait_squat_frames(med_bh=0.98, frame_w=1920, frame_h=1080)
        self.assertIsNone(ld._detect_rep_cycles(pf_land_big, 0, len(pf_land_big) - 1, zero_roi=False))

        # 3) Horizontal walk-by (`cx_std > 0.065` / `cx_span > 0.15`) is STILL rejected even in portrait/zero_roi
        pf_walk = self._make_portrait_squat_frames(med_bh=0.832, cx_drift=0.45, frame_w=720, frame_h=1280)
        self.assertIsNone(ld._detect_rep_cycles(pf_walk, 0, len(pf_walk) - 1, zero_roi=True))

    def test_smart_hip_vs_wrist_bar_path_selection(self) -> None:
        import lift_detector as ld

        squat_pf = self._make_portrait_squat_frames(med_bh=0.832)
        # Named lower-body / squat / hinge / lunge -> hip
        for name in ("Air Squat", "Barbell Back Squat", "Romanian Deadlift", "Bulgarian Split Squat", "Leg Press", "Lunge"):
            self.assertEqual(re_mod.select_pose_bar_path_channel(squat_pf, ex_name=name), "hip", name)
        # Named press / pull / row / curl -> wrist
        for name in ("Barbell Bench Press", "Overhead Press", "Barbell Row", "Dumbbell Curl", "Pull-Up", "Cable Pushdown"):
            self.assertEqual(re_mod.select_pose_bar_path_channel(squat_pf, ex_name=name), "wrist", name)
        # Untagged air squat (even with wrist_y riding sh_y) -> hip
        self.assertEqual(re_mod.select_pose_bar_path_channel(squat_pf, ex_name=""), "hip")

        # Untagged standing curl / press: steady hips, big elbow & wrist-relative-to-shoulder stroke -> wrist
        curl_pf = [
            ld.PoseFrame(
                t=i * 0.2,
                present=True,
                cx=0.5,
                cy=0.5,
                bw=0.35,
                bh=0.75,
                torso_ang=4.0,
                sh_y=0.30,
                hip_y=0.55 + 0.005 * float(np.sin(i)),
                wrist_y=0.52 - 0.18 * (0.5 - 0.5 * float(np.cos(i * 0.8))),
                wrist_to_sh_y=0.5,
                elbow_ang=165.0 - 110.0 * (0.5 - 0.5 * float(np.cos(i * 0.8))),
                knee_ang=175.0,
                wrist_conf=0.9,
                torso_cx=0.5,
                wrist_x=0.5,
                hip_x=0.5,
            )
            for i in range(25)
        ]
        self.assertEqual(re_mod.select_pose_bar_path_channel(curl_pf, ex_name=""), "wrist")

    def test_auto_trim_window_and_lockstep_sidecar_shift_with_real_ffmpeg(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            src = _generate_test_video(Path(td) / "long.mp4", vcodec="libx264", acodec="aac", duration_sec=6.0)
            rc = re_mod.build_clip_sidecar(
                clip_id="clip-trimtest01",
                session_id="buddy-trimtest123456",
                file_name="clip.mp4",
                source_kind="phone_stream",
                duration_sec=6.0,
                unrack_sec=2.0,
                rerack_sec=4.0,
                detector="pose_v2:sh_y",
                confidence=0.82,
                rep_count=2.0,
            )
            ra = re_mod.build_analytics_sidecar(
                {
                    "v": 1,
                    "method": "pose_v2:sh_y",
                    "mode": "reps",
                    "detectedReps": 2,
                    "confidence": 0.82,
                    "clipDurSec": 6.0,
                    "firstRepStartSec": 2.0,
                    "lastRepEndSec": 4.0,
                    "reps": [
                        {"n": 1, "startSec": 2.0, "turnSec": 2.5, "endSec": 3.0, "durSec": 1.0, "upSec": 0.5, "downSec": 0.5, "pauseSec": 0.0},
                        {"n": 2, "startSec": 3.0, "turnSec": 3.5, "endSec": 4.0, "durSec": 1.0, "upSec": 0.5, "downSec": 0.5, "pauseSec": 0.0},
                    ],
                    "analyzedAtMs": 123456,
                },
                clip_id="clip-trimtest01",
                bar_path=[
                    {"t": round(k * 0.25, 3), "x": 0.5, "y": 0.6, "conf": 0.9, "source": "hip"}
                    for k in range(25)
                ],
            )
            win = ba.compute_auto_trim_window(rc, ra)
            self.assertEqual(win, (1.5, 4.5))

            # Dead space < 1.5s -> no trim
            ra_tight = dict(ra, firstRepStartSec=0.4, lastRepEndSec=5.6)
            self.assertIsNone(ba.compute_auto_trim_window(rc, ra_tight))
            # single_fallback -> no trim
            ra_fb = dict(ra, method="pose_v2:single_fallback")
            self.assertIsNone(ba.compute_auto_trim_window(rc, ra_fb))

            dst = Path(td) / "trimmed.mp4"
            info = ba.trim_mp4_clean(src, dst, start_sec=win[0], duration_sec=win[1] - win[0])
            self.assertAlmostEqual(info["durationSec"], 3.0, delta=0.25)

            rc_new, ra_new = ba.shift_sidecars_for_trim(rc, ra, trim_start_sec=win[0], new_geom=info, mp4_path=dst)
            self.assertTrue(re_mod.validate_clip_sidecar(rc_new)[0])
            self.assertTrue(re_mod.validate_analytics_sidecar(ra_new)[0])
            self.assertEqual(ra_new["clipDurSec"], rc_new["media"]["durationSec"])
            self.assertAlmostEqual(ra_new["firstRepStartSec"], 0.5, delta=0.05)
            self.assertAlmostEqual(ra_new["lastRepEndSec"], 2.5, delta=0.05)
            self.assertAlmostEqual(ra_new["reps"][0]["startSec"], 0.5, delta=0.05)
            self.assertAlmostEqual(ra_new["reps"][1]["endSec"], 2.5, delta=0.05)
            self.assertEqual(rc_new["window"]["unrackSec"], ra_new["firstRepStartSec"])
            self.assertEqual(rc_new["window"]["rerackSec"], ra_new["lastRepEndSec"])
            bp = ra_new["barPath"]
            self.assertGreaterEqual(len(bp), 10)
            self.assertGreaterEqual(bp[0]["t"], 0.0)
            self.assertLessEqual(bp[-1]["t"], ra_new["clipDurSec"])

    def test_gemini_identifier_timeout_daily_cap_and_non_fatal_buddy_fallback(self) -> None:
        import lift_identifier as li
        import lift_linker as ll

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vid = _generate_test_video(root / "clip.mp4", vcodec="libx264", acodec="aac", duration_sec=2.0)
            strip = li.build_clip_5frame_strip_jpeg(vid, start_sec=0.2, end_sec=1.8)
            self.assertIsNotNone(strip)
            assert strip is not None
            self.assertGreater(len(strip), 1000)

            # 1) Happy path with fake Gemini client -> parses JSON + logs usage row
            class _FakeResp:
                text = json.dumps({
                    "is_lift": True,
                    "ex_name": "Air Squat",
                    "equipment": "bw",
                    "is_hold": False,
                    "confidence": 0.96,
                    "reason": "Bodyweight squats",
                })
                usage_metadata = {"prompt_token_count": 1200, "candidates_token_count": 40, "thoughts_token_count": 80, "total_token_count": 1320}

            fake_client = mock.MagicMock()
            fake_client.models.generate_content.return_value = _FakeResp()
            res_ok = li.identify_clip_from_strip(
                strip,
                usage_root=root,
                duration_sec=2.0,
                timeout_sec=3.0,
                caller="buddy_strip_unit",
                client_override=fake_client,
            )
            self.assertTrue(res_ok["ok"])
            self.assertEqual(res_ok["exName"], "Air Squat")
            self.assertEqual(res_ok["equipment"], "bw")
            self.assertFalse(res_ok["isHold"])
            ulog = ll.usage_log_path(root)
            self.assertTrue(ulog.is_file())
            self.assertIn("buddy_strip_unit", ulog.read_text(encoding="utf-8"))

            # 2) Finite timeout fallback -> returns non-fatal timedOut=True promptly
            def _slow_call(**_kw):
                time.sleep(2.5)
                return _FakeResp()

            slow_client = mock.MagicMock()
            slow_client.models.generate_content.side_effect = _slow_call
            t0 = time.monotonic()
            res_to = li.identify_clip_from_strip(strip, usage_root=root, timeout_sec=0.35, client_override=slow_client)
            elapsed = time.monotonic() - t0
            self.assertFalse(res_to["ok"])
            self.assertTrue(res_to.get("timedOut"))
            self.assertLess(elapsed, 1.5)

            # 3) Daily spend cap -> skips call completely without invoking client
            with mock.patch.object(ll, "summarize_gemini_usage", return_value={"todayUsd": 2.50, "dailyCapUsd": 2.00}):
                cap_client = mock.MagicMock()
                res_cap = li.identify_clip_from_strip(strip, usage_root=root, client_override=cap_client)
                self.assertFalse(res_cap["ok"])
                self.assertEqual(res_cap.get("skipped"), "daily_cap")
                cap_client.models.generate_content.assert_not_called()

            # 4) Buddy job survives identify timeout/failure AND populates name when identify succeeds
            store = sa.LocalDiskStore(root / "rackclip_sessions", url_prefix=ba.BUDDY_URL_PREFIX)

            def _fake_id_ok(_strip, **_kw):
                return {"ok": True, "isLift": True, "exName": "Air Squat", "exId": "air-squat", "equipment": "bw", "isHold": False, "confidence": 0.97}

            buddy = ba.BuddyService(store=store, identify_fn=_fake_id_ok, enable_auto_identify=True)
            try:
                def _stub_analyze(video_path, *, clip_id=None, session_id="standalone", ex_id="", ex_type="", **kw):
                    return _make_stub_analyze_result(
                        store, session_id=session_id, clip_id=str(clip_id), video_path=Path(video_path), ex_id=ex_id, ex_type=ex_type,
                    )

                with mock.patch.object(buddy.engine, "analyze_clip", side_effect=_stub_analyze):
                    s = buddy.create_session()
                    sid, tok = s["sessionId"], s["token"]
                    cid = buddy.create_clip(sid, tok, body={"autoTrim": False})["clipId"]
                    store.save_file(f"sessions/{sid}/{cid}/clip.mp4", vid, content_type="video/mp4")
                    buddy._enqueue_job(sid, cid, {"exName": "", "exType": "", "autoTrim": False})
                    deadline = time.monotonic() + 5.0
                    while time.monotonic() < deadline:
                        j = buddy.get_job(sid, tok, cid)
                        if j["state"] in ("done", "error"):
                            break
                        time.sleep(0.03)
                    self.assertEqual(j["state"], "done")
                    self.assertEqual(j["result"]["clip"]["lift"]["exName"], "Air Squat")
                    self.assertEqual(j["result"]["clip"]["lift"]["equipment"], "bw")

                    # Non-fatal failure case: identify raises -> clip STILL finishes `done`
                    buddy._identify_fn = mock.MagicMock(side_effect=RuntimeError("network down"))
                    cid2 = buddy.create_clip(sid, tok, body={"autoTrim": False})["clipId"]
                    store.save_file(f"sessions/{sid}/{cid2}/clip.mp4", vid, content_type="video/mp4")
                    buddy._enqueue_job(sid, cid2, {"exName": "", "exType": "", "autoTrim": False})
                    deadline = time.monotonic() + 5.0
                    while time.monotonic() < deadline:
                        j2 = buddy.get_job(sid, tok, cid2)
                        if j2["state"] in ("done", "error"):
                            break
                        time.sleep(0.03)
                    self.assertEqual(j2["state"], "done")
            finally:
                buddy.stop()

    def test_phoneclip_pose_v3_1_post_gemini_recount_without_second_gpu_pass(self) -> None:
        """When Gemini identifies an untagged PhoneClip lift, BuddyService recounts via Pose-v3.1 on cached tracks (<50 ms)."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vid = _generate_test_video(root / "row.mp4", vcodec="libx264", acodec="aac", duration_sec=22.0)
            store = sa.LocalDiskStore(root / "rackclip_sessions", url_prefix=ba.BUDDY_URL_PREFIX)

            fps_p = 6.0
            n_p = int(22.0 * fps_p)
            t_p = np.arange(n_p, dtype=np.float64) / fps_p
            frames: dict[int, dict[str, Any]] = {}
            for fi, tv in enumerate(t_p):
                kp = np.zeros((17, 2), dtype=np.float32)
                cf = np.zeros(17, dtype=np.float32)
                sh_x = 0.55
                if 2.0 <= tv < 18.0:
                    u = ((tv - 2.0) % 2.0) / 2.0
                    pull = 0.5 - 0.5 * np.cos(2.0 * np.pi * u)
                    wr_x = sh_x - (0.18 - 0.14 * pull)
                else:
                    wr_x = sh_x - 0.18
                kp[5] = [sh_x, 0.55]; cf[5] = 0.95
                kp[7] = [wr_x + 0.05, 0.62]; cf[7] = 0.95
                kp[9] = [wr_x, 0.65]; cf[9] = 0.95
                kp[11] = [0.60, 0.72]; cf[11] = 0.95
                frames[fi] = {"cx": 0.55, "cy": 0.65, "bw": 0.22, "bh": 0.40, "kp": kp, "cf": cf}
            fake_tracks = ([{"frames": frames, "last_fi": n_p - 1, "last_cx": 0.55, "last_cy": 0.65, "last_bh": 0.40}], t_p, 1280, 720)

            def _fake_id_row(_strip, **_kw):
                return {"ok": True, "isLift": True, "exName": "Seated Cable Row", "exId": "seated-cable-row", "equipment": "cable", "isHold": False, "confidence": 0.95}

            buddy = ba.BuddyService(store=store, identify_fn=_fake_id_row, enable_auto_identify=True)
            try:
                def _stub_analyze(video_path, *, clip_id=None, session_id="standalone", ex_id="", ex_type="", out_artifacts=None, **kw):
                    if out_artifacts is not None:
                        out_artifacts["pose_v3_tracks"] = fake_tracks
                    return _make_stub_analyze_result(
                        store, session_id=session_id, clip_id=str(clip_id), video_path=Path(video_path), ex_id=ex_id, ex_type=ex_type,
                    )

                with mock.patch.object(buddy.engine, "analyze_clip", side_effect=_stub_analyze):
                    s = buddy.create_session()
                    sid, tok = s["sessionId"], s["token"]
                    cid = buddy.create_clip(sid, tok, body={"autoTrim": False})["clipId"]
                    store.save_file(f"sessions/{sid}/{cid}/clip.mp4", vid, content_type="video/mp4")
                    buddy._enqueue_job(sid, cid, {"exName": "", "exType": "", "autoTrim": False})
                    deadline = time.monotonic() + 5.0
                    while time.monotonic() < deadline:
                        j = buddy.get_job(sid, tok, cid)
                        if j["state"] in ("done", "error"):
                            break
                        time.sleep(0.03)
                    self.assertEqual(j["state"], "done")
                    an = j["result"]["analytics"]
                    cl = j["result"]["clip"]
                    self.assertEqual(cl["lift"]["exName"], "Seated Cable Row")
                    self.assertEqual(an["detectedReps"], 8)
                    self.assertEqual(an["method"], "pose_v3:l_pull_wrist_x")
                    self.assertEqual(cl["detection"]["repCount"], 8.0)
                    self.assertTrue(an.get("barPath"))
                    self.assertEqual(an["barPath"][0]["source"], "wrist")
            finally:
                buddy.stop()


if __name__ == "__main__":
    unittest.main()
