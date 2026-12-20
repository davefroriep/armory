"""Unit tests for YtMusicManager and Flask `/api/music/*` routes."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any

from server.armory_cam import armory_cam_server as ac
from server.armory_cam import yt_music as ytm


def _make_fake_ytm_server() -> tuple[dict[str, Any], Any]:
    state: dict[str, Any] = {
        "online": True,
        "song": {
            "videoId": "sCRRRofQ4tI",
            "title": "Numb / Encore",
            "artist": "Jay-Z & Linkin Park",
            "isPaused": False,
            "songDuration": 205,
            "elapsedSeconds": 42,
            "imageSrc": "https://img/thumb.jpg",
        },
        "volume": 65,
        "likeState": "INDIFFERENT",
        "shuffle": False,
        "queue": [
            {
                "playlistPanelVideoRenderer": {
                    "videoId": "sCRRRofQ4tI",
                    "title": {"runs": [{"text": "Numb / Encore"}]},
                    "shortBylineText": {"runs": [{"text": "Jay-Z & Linkin Park"}]},
                    "lengthText": {"runs": [{"text": "3:25"}]},
                    "selected": True,
                }
            },
            {
                "playlistPanelVideoWrapperRenderer": {
                    "primaryRenderer": {
                        "playlistPanelVideoRenderer": {
                            "videoId": "RkIQvZns48g",
                            "title": {"runs": [{"text": "Jigga What / Faint"}]},
                            "shortBylineText": {"runs": [{"text": "Jay-Z & Linkin Park"}]},
                            "lengthText": {"runs": [{"text": "3:31"}]},
                            "selected": False,
                        }
                    }
                }
            },
        ],
        "calls": [],
    }

    def fake_http(method: str, url: str, body: dict[str, Any] | None, _timeout: float) -> tuple[int, str]:
        path = url.split("26538", 1)[-1]
        state["calls"].append((method, path, body))
        if not state["online"]:
            raise ConnectionRefusedError("YouTube Music offline")

        if method == "GET" and path == "/api/v1/song":
            return 200, json.dumps(state["song"])
        if method == "GET" and path == "/api/v1/volume":
            return 200, json.dumps({"state": state["volume"]})
        if method == "GET" and path == "/api/v1/like-state":
            return 200, json.dumps({"state": state["likeState"]})
        if method == "GET" and path == "/api/v1/shuffle":
            return 200, json.dumps({"state": state["shuffle"]})
        if method == "GET" and path == "/api/v1/queue":
            return 200, json.dumps({"items": state["queue"]})
        if method == "POST" and path == "/api/v1/toggle-play":
            state["song"]["isPaused"] = not state["song"]["isPaused"]
            return 204, ""
        if method == "POST" and path in ("/api/v1/play", "/api/v1/pause", "/api/v1/next", "/api/v1/previous", "/api/v1/like", "/api/v1/dislike", "/api/v1/shuffle", "/api/v1/seek-to"):
            if path == "/api/v1/play":
                state["song"]["isPaused"] = False
            elif path == "/api/v1/pause":
                state["song"]["isPaused"] = True
            elif path == "/api/v1/like":
                state["likeState"] = "LIKE"
            elif path == "/api/v1/shuffle":
                state["shuffle"] = not state["shuffle"]
            return 204, ""
        if method == "POST" and path == "/api/v1/volume":
            state["volume"] = int((body or {}).get("volume", 50))
            return 204, ""
        if method == "POST" and path == "/api/v1/queue":
            vid = str((body or {}).get("videoId") or "")
            pos = str((body or {}).get("insertPosition") or "INSERT_AT_END")
            row = {
                "playlistPanelVideoRenderer": {
                    "videoId": vid,
                    "title": {"runs": [{"text": f"Track {vid}"}]},
                    "shortBylineText": {"runs": [{"text": "Artist"}]},
                    "selected": False,
                }
            }
            if pos == "INSERT_AFTER_CURRENT_VIDEO":
                sel_idx = next(
                    (
                        i for i, q in enumerate(state["queue"])
                        if (q.get("playlistPanelVideoRenderer") or q.get("playlistPanelVideoWrapperRenderer", {}).get("primaryRenderer", {}).get("playlistPanelVideoRenderer", {})).get("selected")
                    ),
                    0,
                )
                state["queue"].insert(sel_idx + 1, row)
            else:
                state["queue"].append(row)
            return 204, ""
        if method == "PATCH" and path == "/api/v1/queue":
            idx = int((body or {}).get("index", 0))
            for i, q in enumerate(state["queue"]):
                r = q.get("playlistPanelVideoRenderer") or q.get("playlistPanelVideoWrapperRenderer", {}).get("primaryRenderer", {}).get("playlistPanelVideoRenderer", {})
                r["selected"] = (i == idx)
                if i == idx:
                    state["song"]["videoId"] = r["videoId"]
            return 204, ""
        if method == "PATCH" and path.startswith("/api/v1/queue/"):
            return 204, ""
        if method == "DELETE" and path == "/api/v1/queue":
            state["queue"] = []
            return 204, ""
        if method == "DELETE" and path.startswith("/api/v1/queue/"):
            idx = int(path.rsplit("/", 1)[-1])
            if 0 <= idx < len(state["queue"]):
                state["queue"].pop(idx)
            return 204, ""
        if method == "POST" and path == "/api/v1/search":
            q = str((body or {}).get("query") or "")
            items = [
                {
                    "musicResponsiveListItemRenderer": {
                        "flexColumns": [
                            {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": f"{q} (Instrumental)", "navigationEndpoint": {"watchEndpoint": {"videoId": "INST1234567"}}}]}}},
                            {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": "Song • Test Artist • 3:00"}]}}},
                        ]
                    }
                },
                {
                    "musicResponsiveListItemRenderer": {
                        "flexColumns": [
                            {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": f"{q}", "navigationEndpoint": {"watchEndpoint": {"videoId": f"VID_{abs(hash(q)) % 10000000:07d}"}}}]}}},
                            {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": "Song • Official Artist • 3:45"}]}}},
                        ]
                    }
                },
                {
                    "musicResponsiveListItemRenderer": {
                        "flexColumns": [
                            {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": f"{q} Live Mix", "navigationEndpoint": {"watchEndpoint": {"videoId": "MIX_1234567"}}}]}}},
                            {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": "Video • DJ Channel • 58:00"}]}}},
                        ]
                    }
                },
            ]
            return 200, json.dumps({"contents": items})
        return 404, ""

    return state, fake_http


class TestYtMusicManager(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="armory_ytm_test_"))
        self.state, self.fake_http = _make_fake_ytm_server()
        self.mgr = ytm.YtMusicManager(
            root_dir=self.tmp,
            http_req=self.fake_http,
            ai_generate=lambda prompt, count: {
                "name": f"AI {prompt}",
                "tracks": [
                    {"title": f"Song {i}", "artist": f"Artist {i}"}
                    for i in range(1, min(count, 5) + 1)
                ],
            },
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_state_online_and_offline_and_queue_wrapper_parsing(self) -> None:
        st = self.mgr.get_state()
        self.assertTrue(st["ok"])
        self.assertTrue(st["online"])
        self.assertEqual(st["song"]["videoId"], "sCRRRofQ4tI")
        self.assertEqual(st["volume"], 65)
        self.assertEqual(len(st["queue"]), 2)
        self.assertEqual(st["queue"][0]["videoId"], "sCRRRofQ4tI")
        self.assertTrue(st["queue"][0]["selected"])
        self.assertEqual(st["queue"][1]["videoId"], "RkIQvZns48g")

        self.state["online"] = False
        self.state["calls"].clear()
        off = self.mgr.get_state()
        self.assertTrue(off["ok"])
        self.assertFalse(off["online"])
        # Fails fast after /api/v1/song without waiting on the other 4 calls
        self.assertEqual(len(self.state["calls"]), 1)

    def test_search_ranking_prefers_song_and_mix_and_penalizes_instrumental(self) -> None:
        sr_song = self.mgr.search("Thunderstruck")
        self.assertTrue(sr_song["ok"])
        self.assertEqual(sr_song["results"][0]["title"], "Thunderstruck")
        self.assertEqual(sr_song["results"][-1]["videoId"], "INST1234567")

        sr_mix = self.mgr.search("Big Bootie Mix")
        self.assertTrue(sr_mix["ok"])
        self.assertEqual(sr_mix["results"][0]["kind"], "Video")

    def test_play_video_now_jumps_to_inserted_track(self) -> None:
        res = self.mgr.play_video("X8_pH2nMa3U", mode="now")
        self.assertTrue(res["ok"])
        self.assertEqual(res["index"], 1)
        self.assertEqual(self.state["song"]["videoId"], "X8_pH2nMa3U")

        res_next = self.mgr.play_video("PwzSb92YWK0", mode="next")
        self.assertTrue(res_next["ok"])
        self.assertEqual(res_next["mode"], "next")

    def test_playlist_crud_dedup_persistence_and_ordered_play(self) -> None:
        c = self.mgr.create_playlist("Leg Day")
        self.assertTrue(c["ok"])
        pid = c["playlist"]["id"]

        a1 = self.mgr.add_track(pid, current=True)
        self.assertTrue(a1["ok"])
        self.assertEqual(a1["added"]["videoId"], "sCRRRofQ4tI")
        dup = self.mgr.add_track(pid, current=True)
        self.assertTrue(dup["duplicate"])

        self.mgr.add_track(pid, {"videoId": "TRACK_TWO_1", "title": "Two", "artist": "A2"})
        self.mgr.add_track(pid, {"videoId": "TRACK_THR_2", "title": "Three", "artist": "A3"})

        r_ren = self.mgr.rename_playlist(pid, "Heavy Legs")
        self.assertEqual(r_ren["playlist"]["name"], "Heavy Legs")

        # Disk persistence check
        reloaded = ytm.YtMusicManager(root_dir=self.tmp, http_req=self.fake_http)
        self.assertEqual(reloaded.list_playlists()[0]["name"], "Heavy Legs")
        self.assertEqual(len(reloaded.list_playlists()[0]["tracks"]), 3)

        # Play ordered (sync for test) -> tracks[1], tracks[2] follow tracks[0]
        p_res = self.mgr.play_playlist(pid, shuffle=False, async_queue=False)
        self.assertTrue(p_res["ok"])
        self.assertEqual(self.state["song"]["videoId"], "sCRRRofQ4tI")
        parsed_q = ytm.parse_queue_items({"items": self.state["queue"]})
        sel = next(it["index"] for it in parsed_q if it["selected"])
        self.assertEqual(parsed_q[sel + 1]["videoId"], "TRACK_TWO_1")
        self.assertEqual(parsed_q[sel + 2]["videoId"], "TRACK_THR_2")

        rm = self.mgr.remove_track(pid, "TRACK_TWO_1")
        self.assertTrue(rm["ok"])
        self.assertEqual(len(rm["playlist"]["tracks"]), 2)

        dl = self.mgr.delete_playlist(pid)
        self.assertTrue(dl["ok"])
        self.assertEqual(self.mgr.list_playlists(), [])

    def test_generate_ai_playlist_starts_first_and_fills_all(self) -> None:
        res = self.mgr.generate_ai_playlist("80s rock", count=5, auto_play=True, async_fill=False)
        self.assertTrue(res["ok"])
        self.assertTrue(res["started"])
        self.assertEqual(res["playlist"]["name"], "AI 80s rock")
        self.assertEqual(len(res["playlist"]["tracks"]), 5)
        self.assertEqual(self.state["song"]["videoId"], res["started"])

    def test_flask_music_endpoints_end_to_end(self) -> None:
        svc = ac.ArmoryCamService(root_dir=self.tmp, voice_autostart=False)
        svc.yt_music = self.mgr
        app = ac.create_app(svc)
        client = app.test_client()

        r_st = client.get("/api/music/state")
        self.assertEqual(r_st.status_code, 200)
        self.assertTrue(r_st.get_json()["online"])

        r_sr = client.post("/api/music/search", json={"query": "In The End"})
        self.assertEqual(r_sr.status_code, 200)
        self.assertTrue(len(r_sr.get_json()["results"]) >= 1)

        r_ct = client.post("/api/music/control", json={"action": "volume", "volume": 42})
        self.assertEqual(r_ct.status_code, 200)
        self.assertEqual(self.state["volume"], 42)

        r_pl = client.post("/api/music/playlists", json={"name": "Upper Power"})
        self.assertEqual(r_pl.status_code, 200)
        pid = r_pl.get_json()["playlist"]["id"]

        r_add = client.post(f"/api/music/playlists/{pid}/tracks", json={"current": True})
        self.assertEqual(r_add.status_code, 200)
        vid = r_add.get_json()["added"]["videoId"]

        r_rn = client.patch(f"/api/music/playlists/{pid}", json={"name": "Upper Strength"})
        self.assertEqual(r_rn.status_code, 200)
        self.assertEqual(r_rn.get_json()["playlist"]["name"], "Upper Strength")

        r_rm = client.delete(f"/api/music/playlists/{pid}/tracks/{vid}")
        self.assertEqual(r_rm.status_code, 200)

        r_dl = client.delete(f"/api/music/playlists/{pid}")
        self.assertEqual(r_dl.status_code, 200)

        r_bad = client.delete("/api/music/playlists/does_not_exist")
        self.assertEqual(r_bad.status_code, 404)

    def test_wallboard_page_ts_extracts_music_ui_cleanly(self) -> None:
        html = ac.extract_wallboard_html_from_ts(Path("src/wallboard/page.ts"))
        self.assertIsNotNone(html)
        for marker in ("muEdge", "muTab", "muPanel", "muTimer", "muSearchIn", "muAiIn", "muPlList", "muQueueList"):
            self.assertIn(marker, html)


if __name__ == "__main__":
    unittest.main()
