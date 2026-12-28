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
        for marker in (
            "muEdge", "muTab", "muPanel", "muTargetSeg", "muSkipAd", "muTimer",
            "muSearchIn", "muAiIn", "muPlList", "muQueueList",
            "muQuickGrid", "muRecentList", "muTabQueueBtn", "__armoryCloseOverlays",
        ):
            self.assertIn(marker, html)


class _FakeCubeBackend:
    def __init__(self) -> None:
        self.online = True
        self.queue: list[str] = ["_1oO4wzPCmE", "FkOpwodhROI"]
        self.cur_vid = "_1oO4wzPCmE"
        self.paused = False
        self.meta: dict[str, dict[str, Any]] = {
            "_1oO4wzPCmE": {"videoId": "_1oO4wzPCmE", "title": "Numb / Encore", "artist": "Linkin Park", "duration": "3:27", "durationSec": 207, "thumb": "https://img/1.jpg"},
            "FkOpwodhROI": {"videoId": "FkOpwodhROI", "title": "Lose Control", "artist": "Teddy Swims", "duration": "3:31", "durationSec": 211, "thumb": "https://img/2.jpg"},
        }
        self.calls: list[tuple[str, Any]] = []

    def remember_tracks(self, tracks: list[dict[str, Any]]) -> None:
        for t in tracks:
            vid = str(t.get("videoId") or "")
            if vid:
                self.meta[vid] = dict(t)

    def get_state(self) -> dict[str, Any]:
        song = None
        if self.online and self.cur_vid:
            m = self.meta.get(self.cur_vid, {"title": self.cur_vid, "artist": "Fire TV YouTube", "thumb": ""})
            song = {"videoId": self.cur_vid, "title": m["title"], "artist": m["artist"], "isPaused": self.paused, "songDuration": 207, "elapsedSeconds": 12, "imageSrc": m.get("thumb", ""), "url": f"https://www.youtube.com/watch?v={self.cur_vid}"}
        return {
            "ok": True,
            "target": "cube",
            "online": self.online,
            "connecting": False,
            "cubeState": "running" if self.online else "stopped",
            "screenName": "Fire TV Cube",
            "adPlaying": False,
            "error": "",
            "song": song,
            "volume": 100,
            "likeState": None,
            "shuffle": False,
            "queue": [
                {"index": i, "videoId": v, "title": self.meta.get(v, {}).get("title", v), "artist": self.meta.get(v, {}).get("artist", ""), "duration": "", "durationSec": 0, "thumb": "", "selected": v == self.cur_vid}
                for i, v in enumerate(self.queue)
            ] if self.online else [],
        }

    def search(self, query: str, limit: int = 12) -> list[dict[str, Any]]:
        self.calls.append(("search", query))
        return [
            {"videoId": "SONG_ONLY_11", "title": query, "artist": "Official Artist", "kind": "Song", "duration": "3:30", "durationSec": 210, "plays": "", "thumb": "", "isTopCard": False, "_rawSub": "Song"},
            {"videoId": "VID_MUSIC_22", "title": f"{query}", "artist": "Official Artist", "kind": "Video", "duration": "3:35", "durationSec": 215, "plays": "", "thumb": "", "isTopCard": False, "_rawSub": "Video"},
            {"videoId": "KARA_BAD_333", "title": f"{query} Karaoke", "artist": "Karaoke", "kind": "Video", "duration": "3:30", "durationSec": 210, "plays": "", "thumb": "", "isTopCard": False, "_rawSub": "Video"},
        ]

    def play_video(self, video_id: str, mode: str = "now") -> dict[str, Any]:
        self.calls.append(("play_video", (video_id, mode)))
        self.online = True
        if mode == "now":
            self.cur_vid = video_id
            if video_id not in self.queue:
                self.queue.insert(0, video_id)
        elif mode == "next":
            idx = (self.queue.index(self.cur_vid) + 1) if self.cur_vid in self.queue else len(self.queue)
            self.queue.insert(idx, video_id)
        else:
            self.queue.append(video_id)
        return {"ok": True, "videoId": video_id, "mode": mode, "target": "cube"}

    def play_playlist(self, video_ids: list[str]) -> dict[str, Any]:
        self.calls.append(("play_playlist", list(video_ids)))
        self.online = True
        self.queue = list(video_ids)
        self.cur_vid = video_ids[0]
        return {"ok": True, "started": video_ids[0], "total": len(video_ids), "target": "cube"}

    def control(self, action: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        self.calls.append(("control", (action, payload)))
        if action == "toggle":
            self.paused = not self.paused
        elif action == "clear":
            self.queue = []
        return {"ok": True, "action": action, "target": "cube"}

    def launch_app(self) -> dict[str, Any]:
        self.calls.append(("launch_app", None))
        self.online = True
        return {"ok": True, "target": "cube"}


class TestCubeYouTubeIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="armory_cube_yt_test_"))
        self.pc_state, self.fake_http = _make_fake_ytm_server()
        self.cube = _FakeCubeBackend()
        self.mgr = ytm.YtMusicManager(
            root_dir=self.tmp,
            http_req=self.fake_http,
            cube_client=self.cube,
            ai_generate=lambda prompt, count: {
                "name": f"Cube {prompt}",
                "tracks": [{"title": f"Track {i}", "artist": f"Art {i}"} for i in range(1, min(count, 4) + 1)],
            },
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_dial_xml_parser_handles_running_and_stopped(self) -> None:
        from server.armory_cam import cube_youtube as cy

        stopped_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<service xmlns="urn:dial-multiscreen-org:schemas:dial" dialVer="2.2.1">'
            '<name>YouTube</name><state>stopped</state>'
            '<additionalData><model>AFTGAZL</model><brand>Amazon</brand></additionalData></service>'
        )
        p1 = cy.parse_dial_youtube_xml(stopped_xml)
        self.assertTrue(p1["ok"])
        self.assertFalse(p1["running"])
        self.assertEqual(p1["state"], "stopped")
        self.assertEqual(p1["screenId"], "")

        running_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<service xmlns="urn:dial-multiscreen-org:schemas:dial" dialVer="2.2.1">'
            '<name>YouTube</name><state>running</state>'
            '<additionalData><screenId>abc123screen</screenId></additionalData></service>'
        )
        p2 = cy.parse_dial_youtube_xml(running_xml)
        self.assertTrue(p2["ok"])
        self.assertTrue(p2["running"])
        self.assertEqual(p2["screenId"], "abc123screen")

    def test_cube_default_target_search_prefers_video_and_target_switching_persists(self) -> None:
        self.assertEqual(self.mgr.get_target(), "cube")
        st = self.mgr.get_state()
        self.assertEqual(st["target"], "cube")
        self.assertEqual(st["availableTargets"], ["cube", "pc"])
        self.assertEqual(st["song"]["videoId"], "_1oO4wzPCmE")
        self.assertEqual(len(st["queue"]), 2)

        sr = self.mgr.search("Thunderstruck")
        self.assertTrue(sr["ok"])
        self.assertEqual(sr["results"][0]["videoId"], "VID_MUSIC_22")
        self.assertEqual(sr["results"][-1]["videoId"], "KARA_BAD_333")

        # Queue next, save current, play playlist, AI playlist on Cube
        self.assertTrue(self.mgr.play_video("VID_MUSIC_22", mode="next")["ok"])
        self.assertEqual(self.cube.queue[1], "VID_MUSIC_22")

        pl = self.mgr.create_playlist("Cube Mix")["playlist"]
        add = self.mgr.add_track(pl["id"], current=True)
        self.assertTrue(add["ok"])
        self.assertEqual(add["added"]["videoId"], "_1oO4wzPCmE")
        self.mgr.add_track(pl["id"], {"videoId": "FkOpwodhROI", "title": "Lose Control", "artist": "Teddy Swims"})
        pp = self.mgr.play_playlist(pl["id"])
        self.assertTrue(pp["ok"])
        self.assertEqual(pp["target"], "cube")
        self.assertEqual(self.cube.queue, ["_1oO4wzPCmE", "FkOpwodhROI"])

        # Switch target to PC and verify disk persistence
        sw = self.mgr.set_target("pc")
        self.assertTrue(sw["ok"])
        self.assertEqual(self.mgr.get_state()["target"], "pc")
        reloaded = ytm.YtMusicManager(root_dir=self.tmp, http_req=self.fake_http, cube_client=self.cube)
        self.assertEqual(reloaded.get_target(), "pc")

    def test_flask_music_target_endpoint_and_cube_events(self) -> None:
        from server.armory_cam import cube_youtube as cy

        svc = ac.ArmoryCamService(root_dir=self.tmp, voice_autostart=False)
        svc.yt_music = self.mgr
        app = ac.create_app(svc)
        client = app.test_client()

        r_st = client.get("/api/music/state")
        self.assertEqual(r_st.status_code, 200)
        self.assertEqual(r_st.get_json()["target"], "cube")

        r_tgt = client.post("/api/music/target", json={"target": "pc"})
        self.assertEqual(r_tgt.status_code, 200)
        self.assertEqual(r_tgt.get_json()["target"], "pc")

        r_bad = client.post("/api/music/target", json={"target": "invalid"})
        self.assertEqual(r_bad.status_code, 400)

        # Verify CubeYouTubeClient Lounge event snapshot parses mdxExpandedReceiverVideoIdList cleanly
        c = cy.CubeYouTubeClient(host_fn=lambda: "192.168.1.151", allow_network=False)
        c.remember_tracks([{"videoId": "_1oO4wzPCmE", "title": "Numb / Encore", "artist": "Linkin Park"}])
        c._connected = True
        c._handle_lounge_event("nowPlaying", [{
            "videoId": "_1oO4wzPCmE",
            "listId": "TESTLIST",
            "state": "1",
            "currentTime": "15.2",
            "duration": "206.3",
            "mdxExpandedReceiverVideoIdList": "_1oO4wzPCmE,FkOpwodhROI",
        }])
        self.assertEqual(c._queue_ids, ["_1oO4wzPCmE", "FkOpwodhROI"])
        self.assertEqual(c._meta_for("_1oO4wzPCmE")["title"], "Numb / Encore")

    def test_view_count_tiebreaker_promo_penalty_and_play_gym_mix(self) -> None:
        self.assertEqual(ytm.parse_view_count("80M"), 80_000_000)
        self.assertEqual(ytm.parse_view_count("4.8M views"), 4_800_000)
        self.assertEqual(ytm.parse_view_count("35K"), 35_000)
        self.assertEqual(ytm.parse_view_count("251"), 251)

        # Big Bootie Mix: official Two Friends video beats Concert Premiere & 43s News promo
        bbm_cands = [
            {"videoId": "VLKTzCDHBJ4", "title": "BIG BOOTIE MIX, VOL. 27: Chicago Concert Premiere - Two Friends", "artist": "Jake Banfield", "kind": "Video", "duration": "", "plays": ""},
            {"videoId": "gV2uUx1Gw2g", "title": "Big Bootie Mix 20 News", "artist": "Two Friends", "kind": "Video", "duration": "0:43", "plays": "35K"},
            {"videoId": "1Rf1UABN9kc", "title": "Two Friends - Big Bootie Mix, Vol. 27", "artist": "Two Friends", "kind": "Video", "duration": "", "plays": ""},
        ]
        bbm_ranked = ytm.rank_search_results("Big Bootie Mix", bbm_cands, prefer_video=True)
        self.assertEqual(bbm_ranked[0]["videoId"], "1Rf1UABN9kc")

        # Live bangers: 80M view live beats 2K amateur upload (zero penalty on 'live')
        live_cands = [
            {"videoId": "AMATEUR_2K1", "title": "Phil Collins - In The Air Tonight (Live)", "artist": "Random", "kind": "Video", "duration": "6:00", "plays": "2K"},
            {"videoId": "PEWP9nbqG9Q", "title": "Phil Collins - In The Air Tonight (Live) [1080p]", "artist": "Stoned Tripper", "kind": "Video", "duration": "7:42", "plays": "80M"},
        ]
        live_ranked = ytm.rank_search_results("Phil Collins In The Air Tonight live", live_cands, prefer_video=True)
        self.assertEqual(live_ranked[0]["videoId"], "PEWP9nbqG9Q")

        # play_gym_mix: empty query builds fresh AI mix on Cube without crashing; saved playlist match works
        res_ai = self.mgr.play_gym_mix("", count=4, async_fill=False)
        self.assertTrue(res_ai["ok"])
        self.assertEqual(res_ai["provider"], "youtube_cube")
        self.assertEqual(res_ai["mode"], "ai_mix")

        pl = self.mgr.create_playlist("Big Bootie Favorites", tracks=[
            {"videoId": "1Rf1UABN9kc", "title": "Vol 27", "artist": "Two Friends"},
            {"videoId": "cFUXhJ7vYaw", "title": "Vol 24", "artist": "Two Friends"},
        ])["playlist"]
        res_pl = self.mgr.play_gym_mix("big bootie favorites")
        self.assertTrue(res_pl["ok"])
        self.assertEqual(res_pl["mode"], "saved_playlist")
        self.assertEqual(res_pl["playlistName"], pl["name"])

    def test_cube_lounge_try_transport_active_idle_and_fallback_when_stopped(self) -> None:
        from server.armory_cam import cube_youtube as cy

        dial_state = {"running": True, "screenId": "scr123"}

        def fake_dial(_method: str, _url: str, _to: float) -> tuple[int, str]:
            st = "running" if dial_state["running"] else "stopped"
            sid = f"<screenId>{dial_state['screenId']}</screenId>" if dial_state["running"] else ""
            return 200, (
                '<?xml version="1.0" encoding="UTF-8"?>'
                f'<service xmlns="urn:dial-multiscreen-org:schemas:dial"><name>YouTube</name>'
                f'<state>{st}</state><additionalData>{sid}</additionalData></service>'
            )

        c = cy.CubeYouTubeClient(
            host_fn=lambda: "192.168.1.151",
            allow_network=False,
            dial_req=fake_dial,
        )
        ctrl_calls: list[tuple[str, Any]] = []

        class _FakeApi:
            def connected(self) -> bool:
                return True

        c._api = _FakeApi()
        c._connected = True
        c._video_id = "_1oO4wzPCmE"
        c._play_state = 1
        c.control = lambda act, payload=None: (ctrl_calls.append((act, payload)), {"ok": True, "action": act, "target": "cube"})[1]

        mgr = ytm.YtMusicManager(root_dir=self.tmp, http_req=self.fake_http, cube_client=c)
        # Even if Wallboard sidebar is set to "pc", Jarvis Cube transport still uses Cube Lounge!
        mgr.set_target("pc")
        r_next = mgr.control_cube_transport("next")
        self.assertIsNotNone(r_next)
        self.assertEqual(r_next["via"], "youtube_lounge")
        self.assertEqual(ctrl_calls[-1], ("next", None))

        r_prev = mgr.control_cube_transport("prev")
        self.assertEqual(r_prev["via"], "youtube_lounge")
        self.assertEqual(ctrl_calls[-1], ("previous", None))

        r_pause = mgr.control_cube_transport("pause")
        self.assertEqual(r_pause["via"], "youtube_lounge")
        self.assertEqual(ctrl_calls[-1], ("pause", None))

        r_resume = mgr.control_cube_transport("resume")
        self.assertEqual(r_resume["via"], "youtube_lounge")
        self.assertEqual(ctrl_calls[-1], ("play", None))

        r_restart = mgr.control_cube_transport("restart")
        self.assertEqual(r_restart["via"], "youtube_lounge")
        self.assertEqual(ctrl_calls[-1], ("seek", {"seconds": 0.0}))

        # Idle browse screen (no active video) returns None so ADB can control another app
        c._video_id = ""
        c._play_state = -1
        self.assertIsNone(mgr.control_cube_transport("next"))

        # Stopped YouTube (e.g. Netflix/Prime/Spotify) disconnects stale Lounge IMMEDIATELY
        # without needing any cache expiry (force=True DIAL probe), and clears stale video/play state!
        c._video_id = "_1oO4wzPCmE"
        c._play_state = 1
        c._queue_ids = ["_1oO4wzPCmE"]
        dial_state["running"] = False
        # Do NOT wipe c._dial_cache — verify fresh force=True probe catches the transition within 2s!
        self.assertIsNone(mgr.control_cube_transport("pause"))
        self.assertFalse(c._connected)
        self.assertEqual(c._video_id, "")
        self.assertEqual(c._play_state, -1)
        self.assertEqual(c._queue_ids, [])

        # Cold connect on idle YouTube browse screen (DIAL running + screenId, but no active video)
        # must NOT hijack ADB fallback!
        dial_state["running"] = True
        c._connected = False
        c._api = None
        ctrl_calls.clear()

        def fake_ensure_idle(*, auto_launch: bool = False) -> dict[str, Any]:
            self.assertFalse(auto_launch)
            c._connected = True
            c._api = _FakeApi()
            # Idle browse screen: no videoId, play_state = -1
            return {"ok": True, "screenId": "scr123"}

        c.ensure_connected = fake_ensure_idle  # type: ignore[method-assign]
        self.assertIsNone(mgr.control_cube_transport("pause"))
        self.assertEqual(ctrl_calls, [])

        # Cold connect when YouTube actually HAS an active video succeeds via youtube_lounge
        c._connected = False
        c._api = None

        def fake_ensure_playing(*, auto_launch: bool = False) -> dict[str, Any]:
            self.assertFalse(auto_launch)
            c._connected = True
            c._api = _FakeApi()
            c._video_id = "_1oO4wzPCmE"
            c._play_state = 1
            return {"ok": True, "screenId": "scr123"}

        c.ensure_connected = fake_ensure_playing  # type: ignore[method-assign]
        r_cold = mgr.control_cube_transport("next")
        self.assertIsNotNone(r_cold)
        self.assertEqual(r_cold["via"], "youtube_lounge")
        self.assertEqual(ctrl_calls[-1], ("next", None))

    def test_quick_mix_smart_play_dedup_and_atomic_playlist(self) -> None:
        # 1) Quick Mix presets: rock_metal triggers AI mix (atomic play_playlist, zero play_video(end) spam)
        self.cube.calls.clear()
        r_rock = self.mgr.play_quick_mix("rock_metal")
        self.assertTrue(r_rock["ok"])
        self.assertEqual(r_rock["mode"], "ai_mix")
        pl_calls = [c for c in self.cube.calls if c[0] == "play_playlist"]
        end_calls = [c for c in self.cube.calls if c[0] == "play_video" and c[1][1] == "end"]
        self.assertEqual(len(pl_calls), 1)
        self.assertEqual(end_calls, [])

        # Unknown preset returns ok=False
        self.assertFalse(self.mgr.play_quick_mix("does_not_exist")["ok"])

        # 2) play_gym_mix 20s dedup on automatic empty triggers, bypassed by force=True
        self.mgr._last_mix_ts = 0.0
        self.mgr._last_mix_res = None
        self.cube.calls.clear()
        r1 = self.mgr.play_gym_mix("", count=4)
        self.assertTrue(r1["ok"])
        self.assertFalse(r1.get("deduped", False))
        r2 = self.mgr.play_gym_mix("", count=4)
        self.assertTrue(r2["ok"])
        self.assertTrue(r2.get("deduped", False))
        self.assertEqual(len([c for c in self.cube.calls if c[0] == "play_playlist"]), 1)
        r3 = self.mgr.play_gym_mix("", count=4, force=True)
        self.assertTrue(r3["ok"])
        self.assertFalse(r3.get("deduped", False))
        self.assertEqual(len([c for c in self.cube.calls if c[0] == "play_playlist"]), 2)

        # 3) Smart Play/Toggle on idle Cube (song=None) auto-starts play_gym_mix
        self.cube.cur_vid = ""
        self.cube.calls.clear()
        r_smart = self.mgr.control("toggle")
        self.assertTrue(r_smart["ok"])
        self.assertEqual(r_smart.get("provider"), "youtube_cube")
        self.assertEqual(len([c for c in self.cube.calls if c[0] == "play_playlist"]), 1)

        # 4) Flask /api/music/quick-mix + /api/music/state exposes quickMixes & recent
        svc = ac.ArmoryCamService(root_dir=self.tmp, voice_autostart=False)
        svc.yt_music = self.mgr
        app = ac.create_app(svc)
        client = app.test_client()

        r_st = client.get("/api/music/state")
        self.assertEqual(r_st.status_code, 200)
        st_json = r_st.get_json()
        self.assertEqual(len(st_json["quickMixes"]), 6)
        self.assertIsInstance(st_json["recent"], list)

        r_qm = client.post("/api/music/quick-mix", json={"id": "surprise"})
        self.assertEqual(r_qm.status_code, 200)
        self.assertTrue(r_qm.get_json()["ok"])

        r_qm_bad = client.post("/api/music/quick-mix", json={"id": "bogus"})
        self.assertEqual(r_qm_bad.status_code, 400)

    def test_cube_close_never_sends_terminate_and_recent_history_persists(self) -> None:
        import asyncio
        from server.armory_cam import cube_youtube as cy

        hist_file = self.tmp / "music_recent_history.json"
        c = cy.CubeYouTubeClient(
            host_fn=lambda: "192.168.1.151",
            history_path=hist_file,
            allow_network=False,
        )
        c.remember_tracks([
            {"videoId": "_1oO4wzPCmE", "title": "Numb / Encore", "artist": "Linkin Park"},
            {"videoId": "FkOpwodhROI", "title": "Lose Control", "artist": "Teddy Swims"},
        ])
        c._handle_lounge_event("nowPlaying", [{"videoId": "_1oO4wzPCmE", "state": "1"}])
        c._handle_lounge_event("nowPlaying", [{"videoId": "FkOpwodhROI", "state": "1"}])
        rec = c.get_recent_history()
        self.assertEqual([r["videoId"] for r in rec], ["FkOpwodhROI", "_1oO4wzPCmE"])
        self.assertTrue(hist_file.is_file())

        # Reload from disk and verify persistence
        c2 = cy.CubeYouTubeClient(
            host_fn=lambda: "192.168.1.151",
            history_path=hist_file,
            allow_network=False,
        )
        self.assertEqual([r["videoId"] for r in c2.get_recent_history()], ["FkOpwodhROI", "_1oO4wzPCmE"])

        # _close_api_async MUST call api.close() and NEVER api.disconnect() (TYPE=terminate)
        events: list[str] = []

        class _SpyApi:
            def connected(self) -> bool:
                return True

            async def disconnect(self) -> None:
                events.append("disconnect")

            async def close(self) -> None:
                events.append("close")

        c._api = _SpyApi()
        c._connected = True
        asyncio.run(c._close_api_async())
        self.assertEqual(events, ["close"])
        self.assertNotIn("disconnect", events)
        self.assertIsNone(c._api)

    def test_ipc_mesh_post_does_not_retry_on_timeout_while_get_retries(self) -> None:
        from unittest import mock
        from server.armory_cam import ipc_mesh

        mesh = ipc_mesh.LoopbackMeshClient()
        post_attempts = 0
        get_attempts = 0

        class _FakeConn:
            def __init__(self, _host: str, _port: int, timeout: float = 5.0) -> None:
                self.timeout = timeout

            def request(self, method: str, _path: str, body: bytes | None = None, headers: dict[str, str] | None = None) -> None:
                nonlocal post_attempts, get_attempts
                if method == "POST":
                    post_attempts += 1
                    raise TimeoutError("simulated slow open_gym")
                get_attempts += 1
                raise TimeoutError("simulated get timeout")

            def close(self) -> None:
                pass

        with mock.patch("http.client.HTTPConnection", _FakeConn):
            self.assertIsNone(mesh.post_json("hub", "/internal/hub/voice-local-cmd", {"text": "open gym"}, timeout=1.0))
            self.assertIsNone(mesh.get_json("hub", "/internal/hub/health", timeout=1.0))
        self.assertEqual(post_attempts, 1)
        self.assertEqual(get_attempts, 2)


if __name__ == "__main__":
    unittest.main()
