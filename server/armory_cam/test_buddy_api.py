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


if __name__ == "__main__":
    unittest.main()
