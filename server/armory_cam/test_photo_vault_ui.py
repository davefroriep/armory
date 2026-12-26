"""Unit tests for `/photo-search` UI and strict local Photo Vault API routes."""

from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np
from flask import Flask
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import photo_vault_ui as pvu  # noqa: E402


class TestPhotoVaultUI(unittest.TestCase):
    def test_routes_strict_search_face_assign_map_pin_thumbs_and_security(self) -> None:
        _, pai, _, _ = pvu._load_photo_modules()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "2024" / "2024-07").mkdir(parents=True)
            img_p = root / "2024" / "2024-07" / "receipt.jpg"
            Image.new("RGB", (200, 200), (240, 240, 240)).save(img_p, format="JPEG")
            (root / ".face_crops").mkdir()
            Image.new("RGB", (64, 64), (180, 120, 100)).save(root / ".face_crops" / "1.jpg", format="JPEG")

            cfg_p = root / "syncthing.xml"
            cfg_p.write_text('<configuration><device id="TESTDEV-1234567-1234567-1234567-1234567-1234567-1234567-1234567"/></configuration>', encoding="utf-8")

            conn = pai.open_ai_db(root)
            now = int(time.time())
            conn.execute(
                "INSERT INTO cat.photos VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("s1", "2024/2024-07/receipt.jpg", "receipt.jpg", ".jpg", 500, now * 1000, "2024-07-01", "2024-07", "exif", 39.97635, -74.16680, None, None, None, "takeout", ""),
            )
            conn.execute("INSERT INTO photo_ai_state (sha256, siglip_idx, face_done, ocr_done, updated_at) VALUES ('s1', 0, 1, 1, ?)", (now,))
            conn.execute("INSERT INTO photo_ocr (sha256, ocr_text, line_count) VALUES ('s1', 'WOODHAVEN LUMBER CABINETS', 1)")
            conn.execute("INSERT INTO photo_ocr_fts VALUES ('s1', 'WOODHAVEN LUMBER CABINETS')")
            v = np.zeros(512, dtype=np.float32)
            v[0] = 1.0
            for _ in range(2):
                conn.execute(
                    "INSERT INTO faces (sha256,x1,y1,x2,y2,det_score,emb,cluster_id,crop_rel) VALUES ('s1',0.1,0.1,0.4,0.4,0.9,?,7,'.face_crops/1.jpg')",
                    (v.tobytes(),),
                )
            conn.commit()
            conn.close()

            app = Flask(__name__)
            pvu.register_photo_vault_routes(app, archive_root=root, syncthing_cfg=cfg_p, prewarm=False)
            cli = app.test_client()

            self.assertEqual(cli.get("/photo-search").status_code, 200)
            self.assertEqual(cli.get("/api/photo-vault/syncthing-qr.png").status_code, 200)

            # Path traversal & internal DB/JSON/hidden-file exposure MUST be rejected
            (root / ".models").mkdir()
            Image.new("RGB", (16, 16), (0, 0, 0)).save(root / ".models" / "secret.jpg", format="JPEG")
            for forbidden in (
                "/api/photo-vault/media/../../etc/passwd",
                "/api/photo-vault/media/photo_ai.sqlite",
                "/api/photo-vault/media/photo_index.sqlite",
                "/api/photo-vault/media/.models/secret.jpg",
                "/api/photo-vault/media/.thumbs/120/xx/abc.jpg",
            ):
                r_bad = cli.get(forbidden)
                self.assertEqual(r_bad.status_code, 404, f"Expected 404 for {forbidden}")
                r_bad.close()

            # Valid photo thumbnail MUST succeed as immutable WebP AND write disk cache under .thumbs/webp/360/
            r_t = cli.get("/api/photo-vault/media/2024/2024-07/receipt.jpg?w=360")
            self.assertEqual(r_t.status_code, 200)
            self.assertEqual(r_t.mimetype, "image/webp")
            self.assertIn("immutable", r_t.headers.get("Cache-Control", ""))
            r_t.close()
            r_fc = cli.get("/api/photo-vault/media/.face_crops/1.jpg")
            self.assertEqual(r_fc.status_code, 200)
            r_fc.close()
            self.assertTrue(any((root / ".thumbs" / "webp" / "360").rglob("*.webp")))

            # Malformed numeric inputs must safely clamp to calibrated 0.045 default (never HTTP 500)
            r_mal = cli.post("/api/photo-vault/search", json={"min_visual": "not-a-num", "limit": "bad", "offset": -10})
            self.assertEqual(r_mal.status_code, 200)
            j_mal = r_mal.get_json()
            self.assertIn("elapsed_ms", j_mal)
            self.assertAlmostEqual(j_mal["effective_filters"]["min_visual"], 0.045, places=4)

            # Visual recall presets (strict / balanced / broad / loose alias) resolve calibrated thresholds
            for mode_in, exp_mode, exp_thr in (
                ("strict", "strict", 0.065),
                ("balanced", "balanced", 0.045),
                ("broad", "broad", 0.032),
                ("loose", "broad", 0.032),
            ):
                r_vm = cli.post("/api/photo-vault/search", json={"visual_mode": mode_in})
                self.assertEqual(r_vm.status_code, 200)
                ef = r_vm.get_json()["effective_filters"]
                self.assertEqual(ef["visual_mode"], exp_mode)
                self.assertAlmostEqual(ef["min_visual"], exp_thr, places=4)

            # OCR strict match vs zero-match
            r_hit = cli.post("/api/photo-vault/search", json={"ocr": "woodhaven"}).get_json()
            self.assertEqual(r_hit["count"], 1)
            r_miss = cli.post("/api/photo-vault/search", json={"ocr": "notpresent"}).get_json()
            self.assertEqual(r_miss["count"], 0)

            # Face cluster list + assign name -> strict People query passes
            cl = cli.get("/api/photo-vault/clusters").get_json()
            self.assertEqual(len(cl["clusters"]), 1)
            self.assertEqual(cl["clusters"][0]["cluster_id"], 7)

            asn = cli.post("/api/photo-vault/clusters/7/assign", json={"name": "Jenna Froriep"}).get_json()
            self.assertTrue(asn["ok"])
            r_ppl = cli.post("/api/photo-vault/search", json={"people": ["Jenna"], "ocr": "cabinet"}).get_json()
            self.assertEqual(r_ppl["count"], 1)
            self.assertEqual(r_ppl["items"][0]["people"], ["Jenna Froriep"])

            # In-Lightbox direct photo person tag + remove
            r_tag = cli.post("/api/photo-vault/photos/s1/people", json={"name": "David Froriep"}).get_json()
            self.assertTrue(r_tag["ok"])
            self.assertIn("David Froriep", r_tag["people"])
            r_untag = cli.post("/api/photo-vault/photos/s1/people", json={"name": "David Froriep", "remove": True}).get_json()
            self.assertTrue(r_untag["ok"])
            self.assertNotIn("David Froriep", r_untag["people"])

            # Per-face listing & direct face_id assignment + clear
            r_fl = cli.get("/api/photo-vault/photos/s1/faces").get_json()
            self.assertTrue(r_fl["ok"])
            self.assertEqual(len(r_fl["faces"]), 2)
            fid0 = r_fl["faces"][0]["face_id"]
            r_fa = cli.post(f"/api/photo-vault/faces/{fid0}/assign", json={"name": "Hunter Froriep"}).get_json()
            self.assertTrue(r_fa["ok"])
            self.assertIn("Hunter Froriep", r_fa["people"])
            r_fc2 = cli.post(f"/api/photo-vault/faces/{fid0}/assign", json={"clear": True}).get_json()
            self.assertTrue(r_fc2["ok"])
            self.assertNotIn("Hunter Froriep", r_fc2["people"])

            # Rename & Merge people cleanly
            r_fa2 = cli.post(f"/api/photo-vault/faces/{fid0}/assign", json={"name": "Mike"}).get_json()
            self.assertTrue(r_fa2["ok"])
            ppl_map = {p["name"]: p["person_id"] for p in cli.get("/api/photo-vault/summary").get_json()["named_people"]}
            r_ren = cli.post(f"/api/photo-vault/people/{ppl_map['Mike']}/rename", json={"name": "Mike Curry"}).get_json()
            self.assertTrue(r_ren["ok"])
            self.assertEqual(r_ren["action"], "renamed")
            # Merge Mike Curry into Jenna Froriep
            r_mrg = cli.post("/api/photo-vault/people/merge", json={"source_id": ppl_map["Mike"], "target_id": ppl_map["Jenna Froriep"]}).get_json()
            self.assertTrue(r_mrg["ok"])
            self.assertEqual(r_mrg["action"], "merged")
            names_after = {p["name"] for p in cli.get("/api/photo-vault/summary").get_json()["named_people"]}
            self.assertNotIn("Mike Curry", names_after)
            self.assertIn("Jenna Froriep", names_after)

            # Pin Saved Place -> re-tags s1 cleanly + searchable by friendly name & map-points
            r_pin = cli.post("/api/photo-vault/saved-places", json={"name": "Home", "lat": 39.97635, "lon": -74.16680, "radius_m": 80, "town": "Toms River, NJ"}).get_json()
            self.assertTrue(r_pin["ok"])
            self.assertEqual(r_pin["retagged"], 1)
            r_home = cli.post("/api/photo-vault/search", json={"place": "Home"}).get_json()
            self.assertEqual(r_home["count"], 1)
            self.assertIn("Home", r_home["items"][0]["place_name"])

            r_map = cli.post("/api/photo-vault/map-points", json={"place": "Home"}).get_json()
            self.assertEqual(r_map["count"], 1)
            self.assertAlmostEqual(r_map["points"][0]["lat"], 39.97635, places=4)

            # Smart NL search ("receipt for cabinets from Woodhaven") -> transparent parsed OCR match
            r_smart = cli.post("/api/photo-vault/search", json={"smart": "receipt for cabinets from Woodhaven"}).get_json()
            self.assertEqual(r_smart["count"], 1)
            self.assertIn("woodhaven", r_smart["effective_filters"]["ocr"].lower())

            # Exclude people ("NOT Jenna") -> 0 matches
            r_excl = cli.post("/api/photo-vault/search", json={"exclude_people": ["Jenna"]}).get_json()
            self.assertEqual(r_excl["count"], 0)

            # Visual similarity & Ask AI validation
            embs = np.array([[1.0, 0.0, 0.0]], dtype=np.float16)
            pai._save_siglip_store(root, ["s1"], embs, "mock", "mock")
            r_sim = cli.get("/api/photo-vault/similar/s1").get_json()
            self.assertEqual(r_sim["count"], 0)
            self.assertEqual(r_sim["source_sha256"], "s1")
            r_ask_bad = cli.post("/api/photo-vault/ask-ai", json={"question": "", "shas": []})
            self.assertEqual(r_ask_bad.status_code, 400)

            # Summary includes new fields cleanly
            summ = cli.get("/api/photo-vault/summary").get_json()
            self.assertEqual(summ["total_photos"], 1)
            self.assertEqual(len(summ["saved_places"]), 1)
            self.assertTrue(summ["syncthing_device_id"].startswith("TESTDEV-"))

            # Frequent unpinned spots endpoint + dismiss validation
            r_fs = cli.get("/api/photo-vault/frequent-spots?min_photos=2")
            self.assertEqual(r_fs.status_code, 200)
            self.assertIn("spots", r_fs.get_json())
            r_dis = cli.post("/api/photo-vault/frequent-spots/dismiss", json={"lat": 40.3292, "lon": -74.0626, "label": "Test Spot"})
            self.assertEqual(r_dis.status_code, 200)
            self.assertTrue(r_dis.get_json()["ok"])

            # Day navigation endpoint (valid date + malformed date rejection)
            r_dn = cli.get("/api/photo-vault/day-nav?date=2024-07-01")
            self.assertEqual(r_dn.status_code, 200)
            j_dn = r_dn.get_json()
            self.assertTrue(j_dn["ok"])
            self.assertEqual(j_dn["day_count"], 1)
            self.assertEqual(j_dn["around_since"], "2024-06-28")
            self.assertEqual(j_dn["around_until"], "2024-07-04")
            r_dn_bad = cli.get("/api/photo-vault/day-nav?date=not-a-date")
            self.assertEqual(r_dn_bad.status_code, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
