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
            "muEdge", "muTab", "muPanel", "muNavBar", "muHdrMixBtn", "muSkipAd", "muGearBtn",
            "muDenonVol", "wbNpPill", "muSearchIn", "muAiIn", "muPlList", "muQueueList",
            "muDiscoverPane", "muDiscMoodChips", "muDiscWorkoutGrid", "muChartsVideoGrid",
            "muForYouArtistChips", "muSetTarget", "muRecentList", "muTabQueueBtn", "__armoryCloseOverlays",
        ):
            self.assertIn(marker, html)
        for removed in ("muTargetSeg", "muWktPill", "muQuickGrid"):
            self.assertNotIn(removed, html)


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


class TestTrackAMusicEngineAndVoice(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="armory_track_a_test_"))
        self.pc_state, self.fake_http = _make_fake_ytm_server()
        self.cube = _FakeCubeBackend()
        self.ai_prompts: list[tuple[str, int]] = []

        def fake_ai(prompt: str, count: int) -> dict[str, Any]:
            self.ai_prompts.append((prompt, count))
            return {
                "name": "Fresh Gym Mix",
                "tracks": [
                    {"title": "Good Track One", "artist": "Linkin Park"},
                    {"title": "Banned Band Cut", "artist": "Nickelback"},
                    {"title": "Good Track Two", "artist": "Eminem"},
                    {"title": "Good Track Three", "artist": "Two Friends"},
                ],
            }

        self.fake_pl_calls: list[tuple[str, int]] = []

        def fake_pl_loader(pid: str, limit: int) -> dict[str, Any]:
            self.fake_pl_calls.append((pid, limit))
            return {
                "id": pid,
                "title": "Imported Pump Mix",
                "tracks": [
                    {"videoId": "IMP_VID_0001", "title": "Track One", "artists": [{"name": "AC/DC"}], "duration": "3:40", "thumbnails": [{"url": "https://img/a.jpg"}]},
                    {"videoId": None, "title": "Unavailable Song", "artists": [{"name": "Ghost"}]},
                    {"videoId": "IMP_VID_0002", "title": "Track Two", "artists": [{"name": "Eminem"}, {"name": "Nate Dogg"}], "duration_seconds": 297},
                    {"videoId": "IMP_VID_0001", "title": "Duplicate Track One", "artists": [{"name": "AC/DC"}]},
                ],
            }

        self.mgr = ytm.YtMusicManager(
            root_dir=self.tmp,
            http_req=self.fake_http,
            cube_client=self.cube,
            ai_generate=fake_ai,
            playlist_loader=fake_pl_loader,
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_taste_like_dislike_ban_skip_gym_bangers_and_persistence(self) -> None:
        # 1) Curated 36-item speed round deck
        t0 = self.mgr.get_taste()
        self.assertTrue(t0["ok"])
        self.assertEqual(len(t0["deck"]), 36)
        self.assertTrue(any("Two Friends" in d["name"] for d in t0["deck"]))
        for item in t0["deck"]:
            for key in ("id", "name", "genre", "icon", "sample"):
                self.assertTrue(item.get(key), msg=f"Missing {key} in {item}")

        # 2) Cube like_track toggles like + auto-creates & dedupes 'Gym Bangers'
        lk1 = self.mgr.like_track()
        self.assertTrue(lk1["ok"])
        self.assertTrue(lk1["liked"])
        self.assertEqual(lk1["track"]["videoId"], "_1oO4wzPCmE")
        gb_list = [p for p in self.mgr.list_playlists() if p["name"] == "Gym Bangers"]
        self.assertEqual(len(gb_list), 1)
        self.assertEqual([t["videoId"] for t in gb_list[0]["tracks"]], ["_1oO4wzPCmE"])
        self.assertTrue(self.mgr.get_state()["taste"]["currentLiked"])
        self.assertEqual(self.mgr.get_state()["taste"]["likedCount"], 1)

        # Toggle off then back on -> still 1 'Gym Bangers' playlist & deduped track
        lk_off = self.mgr.like_track()
        self.assertTrue(lk_off["ok"])
        self.assertFalse(lk_off["liked"])
        lk_on = self.mgr.like_track()
        self.assertTrue(lk_on["liked"])
        gb_list2 = [p for p in self.mgr.list_playlists() if p["name"] == "Gym Bangers"]
        self.assertEqual(len(gb_list2), 1)
        self.assertEqual(len(gb_list2[0]["tracks"]), 1)

        # 3) Dislike removes from liked, adds to bannedVideos, and immediately sends 'next'
        self.cube.calls.clear()
        dl = self.mgr.dislike_track(skip=True)
        self.assertTrue(dl["ok"])
        self.assertTrue(dl["banned"])
        self.assertTrue(dl["skipped"])
        self.assertIn(("control", ("next", None)), self.cube.calls)
        st_after = self.mgr.get_state()
        self.assertFalse(st_after["taste"]["currentLiked"])
        self.assertEqual(st_after["taste"]["likedCount"], 0)
        self.assertEqual(st_after["taste"]["bannedCount"], 1)
        self.assertEqual(st_after["taste"]["bannedVideos"][0]["videoId"], "_1oO4wzPCmE")

        # 4) save_taste actions: save_round, unban_video, unban_artist, set_lists, reset + disk persistence
        sr = self.mgr.save_taste({
            "action": "save_round",
            "likedArtists": ["Linkin Park", "Two Friends / Big Bootie Mix"],
            "bannedArtists": ["Nickelback", "Taylor Swift"],
            "customInclude": "Big Bootie Mixes and live stadium rock",
            "customExclude": "slow acoustic ballads",
        })
        self.assertTrue(sr["ok"])
        self.assertIn("Linkin Park", sr["likedArtists"])
        self.assertIn("Nickelback", sr["bannedArtists"])

        reloaded = ytm.YtMusicManager(root_dir=self.tmp, http_req=self.fake_http, cube_client=self.cube)
        rt = reloaded.get_taste()
        self.assertEqual(rt["customInclude"], "Big Bootie Mixes and live stadium rock")
        self.assertEqual(rt["customExclude"], "slow acoustic ballads")
        self.assertIn("Nickelback", rt["bannedArtists"])
        self.assertEqual(len(rt["bannedVideos"]), 1)

        ubv = reloaded.save_taste({"action": "unban_video", "videoId": "_1oO4wzPCmE"})
        self.assertTrue(ubv["ok"])
        self.assertEqual(ubv["bannedVideos"], [])

        uba = reloaded.save_taste({"action": "unban_artist", "artist": "nickelback"})
        self.assertTrue(uba["ok"])
        self.assertNotIn("Nickelback", uba["bannedArtists"])

        sl = reloaded.save_taste({
            "action": "set_lists",
            "likedArtists": ["Eminem", "Drake"],
            "bannedArtists": ["Drake"],
            "customInclude": "90s rap",
            "customExclude": "country",
        })
        self.assertTrue(sl["ok"])
        self.assertEqual(sl["likedArtists"], ["Eminem"])
        self.assertEqual(sl["bannedArtists"], ["Drake"])

        rst = reloaded.save_taste({"action": "reset"})
        self.assertTrue(rst["ok"])
        self.assertEqual(rst["likedArtists"], [])
        self.assertEqual(rst["bannedArtists"], [])
        self.assertEqual(rst["customInclude"], "")

        # 5) PC mode like_track forwards /api/v1/like and mirrors in music_taste.json
        self.mgr.set_target("pc")
        self.pc_state["calls"].clear()
        pc_lk = self.mgr.like_track()
        self.assertTrue(pc_lk["ok"])
        self.assertTrue(pc_lk["liked"])
        self.assertTrue(any(p == "/api/v1/like" for _m, p, _b in self.pc_state["calls"]))
        self.assertTrue(self.mgr.get_state()["taste"]["currentLiked"])

    def test_gemini_taste_prompt_injection_and_ban_filtering(self) -> None:
        from unittest import mock

        # Configure taste preferences + bans
        self.mgr.save_taste({
            "action": "save_round",
            "likedArtists": ["Linkin Park", "AC/DC"],
            "bannedArtists": ["Nickelback"],
            "customInclude": "live stadium anthems",
            "customExclude": "slow jazz",
        })
        self.mgr.like_track({"videoId": "FAV_VID_1234", "title": "Thunderstruck", "artist": "AC/DC"})
        self.mgr.dislike_track({"videoId": "BAN_VID_9999", "title": "Bad Song", "artist": "Random"}, skip=False)

        # 1) _default_ai_generate injects taste cleanly into systemInstruction using gemini-flash-latest
        captured: dict[str, Any] = {}

        def spy_req(method: str, url: str, body: dict[str, Any] | None, timeout: float) -> tuple[int, str]:
            captured["url"] = url
            captured["body"] = body
            return 200, json.dumps({
                "candidates": [{"content": {"parts": [{"text": json.dumps({"name": "Mix", "tracks": [{"title": "A", "artist": "B"}]})}]}}]
            })

        with mock.patch.object(ytm, "_load_gemini_key", return_value="FAKE_KEY"), mock.patch.object(ytm, "_default_http_req", side_effect=spy_req):
            ytm._default_ai_generate("heavy lifting rock", 10, taste=self.mgr.get_taste())
        self.assertIn("gemini-flash-latest", captured["url"])
        sys_txt = captured["body"]["systemInstruction"]["parts"][0]["text"]
        self.assertIn("Linkin Park", sys_txt)
        self.assertIn("Nickelback", sys_txt)
        self.assertIn("live stadium anthems", sys_txt)
        self.assertIn("slow jazz", sys_txt)
        self.assertIn("Bad Song", sys_txt)

        # 2) _resolve_specs_parallel filters banned videoIds AND bannedArtists
        def custom_search(q: str, limit: int = 12) -> list[dict[str, Any]]:
            if "Good Track One" in q:
                return [
                    {"videoId": "BAN_VID_9999", "title": "Good Track One", "artist": "Linkin Park", "kind": "Video"},
                    {"videoId": "OK_TRACK_001", "title": "Good Track One Official", "artist": "Linkin Park", "kind": "Video"},
                ]
            if "Nickelback" in q:
                return [{"videoId": "NB_BAD_00001", "title": "Banned Band Cut", "artist": "Nickelback", "kind": "Video"}]
            return [{"videoId": f"OK_{abs(hash(q)) % 10000000:07d}", "title": q, "artist": "Good Artist", "kind": "Video"}]

        self.cube.search = custom_search  # type: ignore[method-assign]
        self.ai_prompts.clear()
        res = self.mgr.play_gym_mix("", count=6, force=True)
        self.assertTrue(res["ok"])
        self.assertTrue(self.ai_prompts)
        self.assertIn("Nickelback", self.ai_prompts[0][0])
        self.assertIn("Linkin Park", self.ai_prompts[0][0])
        self.assertNotIn("BAN_VID_9999", self.cube.queue)
        self.assertNotIn("NB_BAD_00001", self.cube.queue)
        self.assertIn("OK_TRACK_001", self.cube.queue)

        # 3) play_gym_mix specific search also filters banned videos
        self.cube.search = lambda q, limit=12: [  # type: ignore[method-assign]
            {"videoId": "BAN_VID_9999", "title": "Bad Song", "artist": "Random", "kind": "Video", "plays": "50M"},
            {"videoId": "SAFE_VID_777", "title": "Safe Song", "artist": "Good Band", "kind": "Video", "plays": "1M"},
        ]
        sr_res = self.mgr.play_gym_mix("Bad Song", force=True)
        self.assertTrue(sr_res["ok"])
        self.assertEqual(sr_res["videoId"], "SAFE_VID_777")

    def test_music_settings_crud_quick_mix_playlist_and_open_gym_modes(self) -> None:
        from server.armory_cam import display_control as dc

        # Defaults
        s0 = self.mgr.get_settings()
        self.assertEqual(s0["openGymMix"], "surprise")
        self.assertEqual(s0["autoHideSec"], 10)
        self.assertFalse(s0["showTargetToggle"])
        self.assertTrue(s0["showWallboardNowPlaying"])
        self.assertEqual(len(s0["quickMixes"]), 6)

        # Create a saved playlist to attach to a quick mix and Open Gym
        pl = self.mgr.create_playlist("PR Day", tracks=[
            {"videoId": "PR_VID_00001", "title": "Till I Collapse", "artist": "Eminem"},
            {"videoId": "PR_VID_00002", "title": "Thunderstruck", "artist": "AC/DC"},
        ])["playlist"]
        pid = pl["id"]

        # Update settings: clamp autoHideSec to 600, custom quick mix linked to playlistId
        upd = self.mgr.update_settings({
            "openGymMix": f"playlist:{pid}",
            "autoHideSec": 999,
            "showTargetToggle": False,
            "showWallboardNowPlaying": False,
            "quickMixes": [
                {"id": "pr_day", "label": "PR Day", "icon": "🏋️", "query": "", "kind": "playlist", "desc": "Saved PR list", "playlistId": pid},
                {"id": "rock_custom", "label": "Heavy Rock", "icon": "🎸", "query": "heavy gym rock", "kind": "ai_mix", "desc": "Custom AI", "playlistId": ""},
            ],
        })
        self.assertTrue(upd["ok"])
        self.assertEqual(upd["settings"]["autoHideSec"], 600)
        self.assertFalse(upd["settings"]["showTargetToggle"])
        self.assertEqual(len(upd["settings"]["quickMixes"]), 2)
        self.assertEqual(len(self.mgr.get_state()["quickMixes"]), 2)
        self.assertEqual(self.mgr.get_state()["settings"]["openGymMix"], f"playlist:{pid}")

        # play_quick_mix with playlistId plays that saved playlist shuffled
        self.cube.calls.clear()
        qm_pl = self.mgr.play_quick_mix("pr_day")
        self.assertTrue(qm_pl["ok"])
        self.assertTrue(qm_pl["shuffle"])
        self.assertEqual(qm_pl["playlistId"], pid)
        self.assertEqual(set(self.cube.queue), {"PR_VID_00001", "PR_VID_00002"})

        # Disk persistence check + autoHideSec lower bound clamp
        reloaded = ytm.YtMusicManager(root_dir=self.tmp, http_req=self.fake_http, cube_client=self.cube)
        self.assertEqual(reloaded.get_settings()["openGymMix"], f"playlist:{pid}")
        self.assertEqual(reloaded.update_settings({"autoHideSec": -20})["settings"]["autoHideSec"], 0)

        # Open Gym modes in display_control.py
        def fake_adb_runner(cmd: list[str], _to: float) -> tuple[int, str, str]:
            if "devices" in cmd:
                return 0, "List of devices attached\n192.168.1.151:5555\tdevice\n", ""
            if "dumpsys" in " ".join(cmd):
                return 0, "mWakefulness=Awake\nDisplay Power: state=ON\n", ""
            return 0, "connected", ""

        ctrl = dc.GymDisplayController(
            config=dc.GymDisplaysConfig(
                primary=dc.PrimaryDisplayConfig(enabled=False, host=""),
                spin=dc.SpinDisplayConfig(enabled=False, host=""),
                open_gym_play_music=True,
                open_gym_music_provider="youtube",
            ),
            adb_controller=ac.FireTvAdbController(adb_bin="adb", runner=fake_adb_runner, settle_sec=0.0),
            lights_on_fn=lambda: {"ok": True, "target": "lights", "action": "on"},
            sleep_fn=lambda _s: None,
            allow_network=False,
            yt_music=self.mgr,
        )

        # Mode A: openGymMix = "off" -> skips music
        self.mgr.update_settings({"openGymMix": "off"})
        self.cube.calls.clear()
        og_off = ctrl.execute("open_gym", "run")
        self.assertTrue(og_off["ok"])
        self.assertTrue(og_off["results"]["music"]["skipped"])
        self.assertEqual([c for c in self.cube.calls if c[0] == "play_playlist"], [])

        # Mode B: openGymMix = "playlist:<pid>" -> plays saved playlist shuffled
        self.mgr.update_settings({"openGymMix": f"playlist:{pid}"})
        self.cube.calls.clear()
        og_pl = ctrl.execute("open_gym", "run")
        self.assertTrue(og_pl["ok"])
        self.assertEqual(og_pl["results"]["music"]["playlistId"], pid)
        self.assertTrue(og_pl["results"]["music"]["shuffle"])

        # Mode C: openGymMix = quick mix id ("rock_custom") -> runs play_quick_mix("rock_custom")
        self.mgr.update_settings({"openGymMix": "rock_custom"})
        self.cube.calls.clear()
        og_qm = ctrl.execute("open_gym", "run")
        self.assertTrue(og_qm["ok"])
        self.assertEqual(og_qm["results"]["music"]["mode"], "ai_mix")

        # Mode D: resetQuickMixes restores all 6 default presets + surprise works
        rst_qm = self.mgr.update_settings({"openGymMix": "surprise", "resetQuickMixes": True})
        self.assertEqual(len(rst_qm["settings"]["quickMixes"]), 6)
        self.mgr._last_mix_ts = 0.0
        og_surp = ctrl.execute("open_gym", "run")
        self.assertTrue(og_surp["ok"])
        self.assertEqual(og_surp["results"]["music"]["mode"], "ai_mix")

    def test_play_similar_to_current_import_playlist_and_queue_search_next(self) -> None:
        # 1) play_similar_to_current excludes current videoId and loads in one atomic play_playlist
        self.cube.search = lambda q, limit=12: [  # type: ignore[method-assign]
            {"videoId": "_1oO4wzPCmE", "title": "Numb / Encore", "artist": "Linkin Park", "kind": "Video"},
            {"videoId": f"SIM_{abs(hash(q)) % 10000000:07d}", "title": q, "artist": "Similar Band", "kind": "Video"},
        ]
        self.cube.calls.clear()
        sim = self.mgr.play_similar_to_current(count=10)
        self.assertTrue(sim["ok"])
        self.assertEqual(sim["seedTitle"], "Numb / Encore")
        self.assertGreaterEqual(sim["total"], 1)
        self.assertNotIn("_1oO4wzPCmE", self.cube.queue)
        self.assertEqual(len([c for c in self.cube.calls if c[0] == "play_playlist"]), 1)

        # Nothing playing -> clean error
        self.cube.cur_vid = ""
        self.assertFalse(self.mgr.play_similar_to_current(10)["ok"])
        self.cube.cur_vid = "_1oO4wzPCmE"

        # 2) import_youtube_playlist URL & raw ID extraction + mocked loader
        self.assertEqual(
            ytm.extract_youtube_playlist_id("https://music.youtube.com/playlist?list=PLgymWorkout12345&si=abc"),
            "PLgymWorkout12345",
        )
        self.assertEqual(
            ytm.extract_youtube_playlist_id("RDCLAK5uy_k999test12345"),
            "RDCLAK5uy_k999test12345",
        )
        self.assertEqual(ytm.extract_youtube_playlist_id("not a valid playlist!"), "")

        imp = self.mgr.import_youtube_playlist("https://www.youtube.com/playlist?list=PLgymWorkout12345")
        self.assertTrue(imp["ok"])
        self.assertEqual(imp["importedCount"], 2)
        self.assertEqual(imp["playlist"]["name"], "Imported Pump Mix")
        self.assertEqual([t["videoId"] for t in imp["playlist"]["tracks"]], ["IMP_VID_0001", "IMP_VID_0002"])
        self.assertEqual(imp["playlist"]["tracks"][1]["artist"], "Eminem, Nate Dogg")

        imp_bad = self.mgr.import_youtube_playlist("not a playlist")
        self.assertFalse(imp_bad["ok"])

        # 3) queue_search_next queues unbanned video next without interrupting cur_vid
        self.mgr.dislike_track({"videoId": "VID_BANNED_1", "title": "Thunderstruck", "artist": "AC/DC"}, skip=False)
        self.cube.search = lambda q, limit=12: [  # type: ignore[method-assign]
            {"videoId": "VID_BANNED_1", "title": "Thunderstruck", "artist": "AC/DC", "kind": "Video"},
            {"videoId": "VID_ACDC_002", "title": "Thunderstruck (Official Video)", "artist": "AC/DC", "kind": "Video"},
        ]
        self.cube.cur_vid = "_1oO4wzPCmE"
        self.cube.queue = ["_1oO4wzPCmE", "FkOpwodhROI"]
        qn = self.mgr.queue_search_next("Thunderstruck")
        self.assertTrue(qn["ok"])
        self.assertEqual(qn["videoId"], "VID_ACDC_002")
        self.assertEqual(qn["message"], "Queued Thunderstruck (Official Video) next")
        self.assertEqual(self.cube.cur_vid, "_1oO4wzPCmE")
        self.assertEqual(self.cube.queue[1], "VID_ACDC_002")

    def test_five_jarvis_voice_music_commands_parse_and_execute(self) -> None:
        from server.armory_cam import display_control as dc

        # Parser checks across all required phrasing variants
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, queue Thunderstruck next", wake_word="hey jarvis")["action"], "queue_next:thunderstruck")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, play Enter Sandman next", wake_word="hey jarvis")["action"], "queue_next:enter sandman")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, add Linkin Park Faint to queue", wake_word="hey jarvis")["action"], "queue_next:linkin park faint")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, what song is this", wake_word="hey jarvis")["action"], "now_playing")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, what's playing", wake_word="hey jarvis")["action"], "now_playing")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, what track is this", wake_word="hey jarvis")["action"], "now_playing")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, who sings this", wake_word="hey jarvis")["action"], "now_playing")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, thumbs down", wake_word="hey jarvis")["action"], "dislike")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, never play this", wake_word="hey jarvis")["action"], "dislike")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, ban this song", wake_word="hey jarvis")["action"], "dislike")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, hate this song", wake_word="hey jarvis")["action"], "dislike")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, thumbs up", wake_word="hey jarvis")["action"], "like")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, save this song", wake_word="hey jarvis")["action"], "like")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, love this song", wake_word="hey jarvis")["action"], "like")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, like this song", wake_word="hey jarvis")["action"], "like")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, play more like this", wake_word="hey jarvis")["action"], "similar")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, play something like this", wake_word="hey jarvis")["action"], "similar")
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, more like this", wake_word="hey jarvis")["action"], "similar")

        # Existing lifting/play phrases stay intact
        self.assertIsNone(dc.parse_display_voice_command("Hey Jarvis, save clip", wake_word="hey jarvis"))
        self.assertEqual(dc.parse_display_voice_command("Hey Jarvis, play Big Bootie Mix", wake_word="hey jarvis")["action"], "play:big bootie mix")

        # End-to-end execution via ArmoryCamService._handle_local_voice_command & fast-path matcher
        svc = ac.ArmoryCamService(root_dir=self.tmp, voice_autostart=False)
        svc.voice.cfg.wake_word = "hey jarvis"
        svc.yt_music = self.mgr
        svc.displays.yt_music = self.mgr

        self.assertEqual(svc._match_local_voice_command_key("Hey Jarvis, thumbs up"), "display:music:like")
        self.assertEqual(svc._match_local_voice_command_key("Hey Jarvis, what's playing"), "display:music:now_playing")

        # 1) What's playing (active + idle)
        r_np = svc._handle_local_voice_command("Hey Jarvis, what song is this")
        self.assertTrue(r_np and r_np["ok"])
        self.assertEqual(r_np["speech"], "Numb / Encore by Linkin Park")
        self.assertTrue(r_np.get("alwaysReadback"))

        self.cube.cur_vid = ""
        r_np_none = svc._handle_local_voice_command("Hey Jarvis, what's playing")
        self.assertTrue(r_np_none and r_np_none["ok"])
        self.assertEqual(r_np_none["speech"], "Nothing is playing right now")
        self.cube.cur_vid = "_1oO4wzPCmE"

        # 2) Thumbs up -> Saved <title> to Gym Bangers
        r_up = svc._handle_local_voice_command("Hey Jarvis, thumbs up")
        self.assertTrue(r_up and r_up["ok"])
        self.assertEqual(r_up["speech"], "Saved Numb / Encore to Gym Bangers")

        # 3) Queue search next -> Queued <title> next
        self.cube.search = lambda q, limit=12: [  # type: ignore[method-assign]
            {"videoId": "VID_THUNDER1", "title": "Thunderstruck", "artist": "AC/DC", "kind": "Video"},
        ]
        r_q = svc._handle_local_voice_command("Hey Jarvis, queue Thunderstruck next")
        self.assertTrue(r_q and r_q["ok"])
        self.assertEqual(r_q["speech"], "Queued Thunderstruck next")

        # 4) Play more like this -> Playing more like <seedTitle>
        self.cube.search = lambda q, limit=12: [  # type: ignore[method-assign]
            {"videoId": f"SIM_{abs(hash(q)) % 10000000:07d}", "title": q, "artist": "Art", "kind": "Video"},
        ]
        r_sim = svc._handle_local_voice_command("Hey Jarvis, play more like this")
        self.assertTrue(r_sim and r_sim["ok"])
        self.assertEqual(r_sim["speech"], "Playing more like Numb / Encore")

        # 5) Thumbs down -> Skipped and banned <title>
        self.cube.cur_vid = "_1oO4wzPCmE"
        r_dn = svc._handle_local_voice_command("Hey Jarvis, thumbs down")
        self.assertTrue(r_dn and r_dn["ok"])
        self.assertEqual(r_dn["speech"], "Skipped and banned Numb / Encore")

    def test_flask_track_a_music_taste_settings_and_room_routes(self) -> None:
        adb_cmds: list[list[str]] = []

        def fake_adb_runner(cmd: list[str], _to: float) -> tuple[int, str, str]:
            adb_cmds.append(list(cmd))
            if "devices" in cmd:
                return 0, "List of devices attached\n192.168.1.204:5555\tdevice\n", ""
            return 0, "connected", ""

        svc = ac.ArmoryCamService(root_dir=self.tmp, voice_autostart=False)
        svc.yt_music = self.mgr
        svc.displays.yt_music = self.mgr
        svc.adb = ac.FireTvAdbController(adb_bin="adb", runner=fake_adb_runner, settle_sec=0.0)
        svc.wallboard_cfg.enabled = True
        svc.wallboard_cfg.fire_tv_host = "192.168.1.204"
        app = ac.create_app(svc)
        client = app.test_client()

        # GET /music serves standalone Armory Music console
        r_con = client.get("/music")
        self.assertEqual(r_con.status_code, 200)
        self.assertEqual(r_con.headers.get("Cache-Control"), "no-store")
        self.assertIn("mu-solo", r_con.get_data(as_text=True))

        # GET /music/taste serves standalone mobile-first HTML with Cache-Control: no-store
        r_page = client.get("/music/taste")
        self.assertEqual(r_page.status_code, 200)
        self.assertEqual(r_page.headers.get("Cache-Control"), "no-store")
        html = r_page.get_data(as_text=True)
        for marker in ("Music Taste Speed Round", "btnNever", "btnSkip", "btnLove", "customIncludeIn", "customExcludeIn", "bannedDetails"):
            self.assertIn(marker, html)

        # GET/POST /api/music/taste
        r_tg = client.get("/api/music/taste")
        self.assertEqual(r_tg.status_code, 200)
        self.assertEqual(len(r_tg.get_json()["deck"]), 36)

        r_tp = client.post("/api/music/taste", json={"action": "save_round", "likedArtists": ["Metallica"], "bannedArtists": ["Nickelback"]})
        self.assertEqual(r_tp.status_code, 200)
        self.assertIn("Metallica", r_tp.get_json()["likedArtists"])

        # POST /api/music/like & /api/music/dislike
        r_lk = client.post("/api/music/like", json={})
        self.assertEqual(r_lk.status_code, 200)
        self.assertTrue(r_lk.get_json()["liked"])

        r_dl = client.post("/api/music/dislike", json={"skip": True})
        self.assertEqual(r_dl.status_code, 200)
        self.assertTrue(r_dl.get_json()["banned"])
        self.assertTrue(r_dl.get_json()["skipped"])

        # Unban so similar works smoothly, then POST /api/music/similar
        client.post("/api/music/taste", json={"action": "unban_video", "videoId": "_1oO4wzPCmE"})
        self.cube.search = lambda q, limit=12: [  # type: ignore[method-assign]
            {"videoId": f"SIM_{abs(hash(q)) % 10000000:07d}", "title": q, "artist": "Art", "kind": "Video"},
        ]
        r_sim = client.post("/api/music/similar", json={"count": 6})
        self.assertEqual(r_sim.status_code, 200)
        self.assertEqual(r_sim.get_json()["seedTitle"], "Numb / Encore")

        # POST /api/music/playlists/import
        r_imp = client.post("/api/music/playlists/import", json={"url": "https://music.youtube.com/playlist?list=PLtest98765", "name": "My Imported"})
        self.assertEqual(r_imp.status_code, 200)
        self.assertEqual(r_imp.get_json()["importedCount"], 2)
        self.assertEqual(r_imp.get_json()["playlist"]["name"], "My Imported")

        # GET/POST /api/music/settings
        r_sg = client.get("/api/music/settings")
        self.assertEqual(r_sg.status_code, 200)
        self.assertEqual(r_sg.get_json()["settings"]["autoHideSec"], 10)

        r_sp = client.post("/api/music/settings", json={"autoHideSec": 45, "openGymMix": "rock_metal"})
        self.assertEqual(r_sp.status_code, 200)
        self.assertEqual(r_sp.get_json()["settings"]["autoHideSec"], 45)
        self.assertEqual(r_sp.get_json()["settings"]["openGymMix"], "rock_metal")

        # GET /api/room/state includes compact non-blocking music object
        self.cube.cur_vid = "_1oO4wzPCmE"
        r_room = client.get("/api/room/state")
        self.assertEqual(r_room.status_code, 200)
        rm_music = r_room.get_json()["music"]
        self.assertEqual(rm_music["available"], True)
        self.assertEqual(rm_music["target"], "cube")
        self.assertEqual(rm_music["online"], True)
        self.assertEqual(rm_music["videoId"], "_1oO4wzPCmE")
        self.assertEqual(rm_music["title"], "Numb / Encore")
        self.assertEqual(rm_music["artist"], "Linkin Park")
        self.assertIn("isPaused", rm_music)
        self.assertIn("liked", rm_music)

        # POST /api/room/action domain="music"
        for act in ("toggle", "next", "previous", "quick_mix", "like", "dislike"):
            payload: dict[str, Any] = {"domain": "music", "action": act}
            if act == "quick_mix":
                payload["id"] = "surprise"
            r_ma = client.post("/api/room/action", json=payload)
            self.assertEqual(r_ma.status_code, 200, msg=f"music:{act} -> {r_ma.get_json()}")
            body_ma = r_ma.get_json()
            self.assertTrue(body_ma["ok"])
            self.assertIn("music", body_ma["room"])

        # POST /api/room/action domain="displays", action="wallboard_reload" sends KEYCODE_MENU cleanly without sleep
        adb_cmds.clear()
        r_wr = client.post("/api/room/action", json={"domain": "displays", "action": "wallboard_reload"})
        self.assertEqual(r_wr.status_code, 200)
        wr_json = r_wr.get_json()
        self.assertTrue(wr_json["ok"])
        self.assertEqual(wr_json["keyevent"], "KEYCODE_MENU")
        self.assertTrue(any("KEYCODE_MENU" in c for c in adb_cmds))
        self.assertFalse(any("KEYCODE_SLEEP" in c for c in adb_cmds))

    def test_music_suggest_filters_artist_album_playlist_browse_and_remote_exercises(self) -> None:
        class FakeYtm:
            def get_search_suggestions(self, q: str) -> list[str]:
                return [f"{q} numb", f"{q} in the end", f"{q} NUMB"]

            def search(self, q: str, filter: str = "", limit: int = 12) -> list[dict[str, Any]]:
                if filter == "artists":
                    return [
                        {"resultType": "artist", "artist": "Linkin Park", "browseId": "UCxgN32UVVztKAQd2HkXzBtw", "subscribers": "22M"},
                    ]
                if filter == "albums":
                    return [
                        {"resultType": "album", "title": "Meteora", "browseId": "MPREb_DOhy8PyMH41", "year": "2003", "artists": [{"name": "Linkin Park", "id": "UCxgN32UVVztKAQd2HkXzBtw"}]},
                    ]
                if filter == "community_playlists":
                    return [
                        {"resultType": "playlist", "title": "Gym Rock", "browseId": "VLPLtest98765", "author": "DJ Gym", "itemCount": "20"},
                    ]
                return []

            def get_artist(self, bid: str) -> dict[str, Any]:
                return {
                    "name": "Linkin Park",
                    "subscribers": "22M",
                    "monthlyListeners": "55M",
                    "thumbnails": [{"url": "https://img/lp.jpg"}],
                    "songs": {"results": [{"videoId": "kXYiU_JCYtU", "title": "Numb", "artists": [{"name": "Linkin Park", "id": bid}], "views": "2B"}]},
                    "videos": {"results": [{"videoId": "eVTXPUF4Oz4", "title": "In The End", "artists": [{"name": "Linkin Park", "id": bid}], "views": "1.9B"}]},
                    "albums": {"results": [{"title": "Meteora", "browseId": "MPREb_DOhy8PyMH41", "year": "2003"}]},
                    "singles": {"results": [{"title": "Lost", "browseId": "MPREb_LOST12345", "year": "2023"}]},
                    "related": {"results": [{"title": "Foo Fighters", "browseId": "UCfoo1234567890", "subscribers": "5M"}]},
                }

            def get_album(self, bid: str) -> dict[str, Any]:
                return {
                    "title": "Meteora",
                    "year": "2003",
                    "type": "Album",
                    "duration": "36 minutes",
                    "artists": [{"name": "Linkin Park", "id": "UCxgN32UVVztKAQd2HkXzBtw"}],
                    "thumbnails": [{"url": "https://img/meteora.jpg"}],
                    "tracks": [
                        {"videoId": "kXYiU_JCYtU", "title": "Numb", "duration": "3:07"},
                        {"videoId": "LYU-8IFcDPw", "title": "Faint", "duration": "2:42"},
                    ],
                }

        self.mgr._ytm_factory = lambda: FakeYtm()  # type: ignore[assignment]
        svc = ac.ArmoryCamService(root_dir=self.tmp, voice_autostart=False)
        svc.yt_music = self.mgr
        app = ac.create_app(svc)
        client = app.test_client()

        # 1) Autocomplete suggestions
        rs = client.get("/api/music/suggest?q=linkin")
        self.assertEqual(rs.status_code, 200)
        self.assertEqual(rs.get_json()["suggestions"], ["linkin numb", "linkin in the end"])

        # 2) Filter search: artists / albums / playlists
        ra = client.post("/api/music/search", json={"query": "Linkin Park", "filter": "artists"})
        self.assertEqual(ra.status_code, 200)
        self.assertEqual(ra.get_json()["results"][0]["resultType"], "artist")
        self.assertEqual(ra.get_json()["results"][0]["browseId"], "UCxgN32UVVztKAQd2HkXzBtw")

        ral = client.post("/api/music/search", json={"query": "Meteora", "filter": "albums"})
        self.assertEqual(ral.status_code, 200)
        self.assertEqual(ral.get_json()["results"][0]["resultType"], "album")
        self.assertEqual(ral.get_json()["results"][0]["browseId"], "MPREb_DOhy8PyMH41")

        rpl = client.post("/api/music/search", json={"query": "Gym Rock", "filter": "playlists"})
        self.assertEqual(rpl.status_code, 200)
        self.assertEqual(rpl.get_json()["results"][0]["resultType"], "playlist")
        self.assertEqual(rpl.get_json()["results"][0]["playlistId"], "PLtest98765")

        # 3) Artist page by name & by browseId
        r_art = client.get("/api/music/artist/Linkin%20Park")
        self.assertEqual(r_art.status_code, 200)
        art_data = r_art.get_json()
        self.assertEqual(art_data["name"], "Linkin Park")
        self.assertEqual(len(art_data["songs"]), 1)
        self.assertEqual(len(art_data["videos"]), 1)
        self.assertEqual(len(art_data["albums"]), 1)
        self.assertEqual(art_data["related"][0]["name"], "Foo Fighters")
        self.assertIn("kXYiU_JCYtU", art_data["shuffleVideoIds"])

        # 4) Album page
        r_alb = client.get("/api/music/album/MPREb_DOhy8PyMH41")
        self.assertEqual(r_alb.status_code, 200)
        alb_data = r_alb.get_json()
        self.assertEqual(alb_data["title"], "Meteora")
        self.assertEqual(len(alb_data["tracks"]), 2)
        self.assertEqual(alb_data["tracks"][1]["videoId"], "LYU-8IFcDPw")

        # 5) Public playlist browse (strips VL prefix cleanly)
        r_bp = client.get("/api/music/browse-playlist/VLPLtest98765")
        self.assertEqual(r_bp.status_code, 200)
        self.assertEqual(len(r_bp.get_json()["tracks"]), 2)

        # 6) Atomic play-list endpoint
        r_play = client.post("/api/music/play-list", json={"videoIds": ["kXYiU_JCYtU", "LYU-8IFcDPw"], "shuffle": False})
        self.assertEqual(r_play.status_code, 200)
        self.assertEqual(r_play.get_json()["total"], 2)
        self.assertEqual(self.cube.cur_vid, "kXYiU_JCYtU")

        # 7) Remote exercise catalog endpoint for Wallboard Swap/Add Exercise picker
        r_ex = client.get("/api/remote/exercises")
        self.assertEqual(r_ex.status_code, 200)
        ex_items = r_ex.get_json()["exercises"]
        self.assertGreater(len(ex_items), 100)
        self.assertTrue(any(e["id"] == "barbell-bench-press" for e in ex_items))

    def test_deep_radio_queue_expansion_and_denon_soft_duck_toggle(self) -> None:
        class FakeRadioYtm:
            def get_watch_playlist(self, videoId: str = "", limit: int = 60, radio: bool = True) -> dict[str, Any]:
                return {
                    "playlistId": f"RDAMVM{videoId}",
                    "tracks": [
                        {
                            "videoId": f"RAD{i:08d}",
                            "title": f"Radio Track {i}",
                            "artists": [{"name": f"Band {i}", "id": f"UCband{i:06d}"}],
                            "length": "3:20",
                            "thumbnail": [{"url": f"https://img/r{i}.jpg"}],
                        }
                        for i in range(1, 55)
                    ],
                }

        self.mgr._ytm_factory = lambda: FakeRadioYtm()  # type: ignore[assignment]
        self.mgr._has_custom_ytm = True
        svc = ac.ArmoryCamService(root_dir=self.tmp, voice_autostart=False)
        svc.yt_music = self.mgr
        # Stub Denon live state + fast_set_volume_abs + fast_step_volume_abs for deterministic soft-duck testing
        denon_vol = {"abs": 68.0, "muted": False}

        def fake_live(force: bool = False) -> dict[str, Any]:
            return {"ok": True, "power": "ON", "volumeAbs": denon_vol["abs"], "volumeDb": denon_vol["abs"] - 80.0, "muted": denon_vol["muted"]}

        def fake_set(val: float) -> dict[str, Any]:
            denon_vol["abs"] = float(val)
            return {"ok": True, "volumeAbs": denon_vol["abs"], "state": fake_live()}

        def fake_step(delta: float, base_abs: float | None = None) -> dict[str, Any]:
            denon_vol["abs"] = float((base_abs if base_abs is not None else denon_vol["abs"]) + delta)
            return {"ok": True, "volumeAbs": denon_vol["abs"], "state": fake_live()}

        svc.house_audio.denon.get_live_remote_state = fake_live  # type: ignore[method-assign]
        svc.house_audio.denon.fast_set_volume_abs = fake_set  # type: ignore[method-assign]
        svc.house_audio.denon.fast_step_volume_abs = fake_step  # type: ignore[method-assign]

        app = ac.create_app(svc)
        client = app.test_client()

        # 1) POST /api/music/queue/more expands queue by 25 tracks atomically
        self.cube.cur_vid = "_1oO4wzPCmE"
        self.cube.queue = ["_1oO4wzPCmE"]
        r_more = client.post("/api/music/queue/more", json={"count": 25})
        self.assertEqual(r_more.status_code, 200)
        mj = r_more.get_json()
        self.assertTrue(mj["ok"])
        self.assertEqual(mj["added"], 25)
        self.assertGreaterEqual(mj["total"], 26)

        # 2) POST /api/audio/vol {softDuck: true} ducks 68 -> 50 (-18 dB), second press restores 68
        r_d1 = client.post("/api/audio/vol", json={"softDuck": True, "dropDb": 18, "floorAbs": 28})
        self.assertEqual(r_d1.status_code, 200)
        d1 = r_d1.get_json()
        self.assertTrue(d1["softDucked"])
        self.assertEqual(d1["volumeAbs"], 50.0)

        r_d2 = client.post("/api/audio/vol", json={"softDuck": True})
        self.assertEqual(r_d2.status_code, 200)
        d2 = r_d2.get_json()
        self.assertFalse(d2["softDucked"])
        self.assertEqual(d2["volumeAbs"], 68.0)

        # 3) Manual volume step while ducked clears saved restore cleanly
        client.post("/api/audio/vol", json={"softDuck": True})
        self.assertEqual(denon_vol["abs"], 50.0)
        r_step = client.post("/api/audio/vol", json={"delta": 2})
        self.assertEqual(r_step.status_code, 200)
        self.assertFalse(r_step.get_json()["softDucked"])
        self.assertEqual(denon_vol["abs"], 52.0)

    def test_search_hygiene_view_ranking_and_radio_filter(self) -> None:
        cands = [
            {"videoId": "huAxCNf3ugc", "title": '[한화 구마유시 삽입곡] Kanye West - Stronger "난 맞을수록 강해지는 법이야"', "artist": "낚시꾼 노이지", "kind": "Video", "plays": "50K"},
            {"videoId": "AO1iITF09OE", "title": "Kanye West - Stronger (Legendado)", "artist": "Dandhi", "kind": "Video", "plays": "192K"},
            {"videoId": "t5Sd5c4o9UM", "title": "E.T. ft. Kanye West (Official Music Video)", "artist": "Katy Perry", "kind": "Video", "plays": "764M"},
            {"videoId": "2ulp_AMut14", "title": "Stronger", "artist": "Kanye West", "kind": "Song", "plays": "776M"},
            {"videoId": "PsO6ZnUZI0g", "title": "Stronger", "artist": "Kanye West", "kind": "Video", "plays": "567M", "year": "2009", "isTopCard": True},
        ]
        ranked = ytm.rank_search_results("Kanye West Stronger", cands, limit=5, prefer_video=True)
        # Official Top Result music video #1, official 776M song #2, Korean fan edit dead last
        self.assertEqual(ranked[0]["videoId"], "PsO6ZnUZI0g")
        self.assertEqual(ranked[0]["plays"], "567M")
        self.assertEqual(ranked[0]["year"], "2009")
        self.assertEqual(ranked[1]["videoId"], "2ulp_AMut14")
        self.assertEqual(ranked[-1]["videoId"], "huAxCNf3ugc")

        # Watch Radio filter skips foreign-script & fan-junk uploads and keeps plays/year
        class _MixedRadioYtm:
            def get_watch_playlist(self, videoId: str, limit: int = 60, radio: bool = True) -> dict[str, Any]:
                return {
                    "tracks": [
                        {"videoId": "huAxCNf3ugc", "title": "[한화 구마유시] Kanye West - Stronger", "artists": [{"name": "낚시꾼"}], "length": "5:12", "views": "50K"},
                        {"videoId": "FPoKiGQzbSQ", "title": "フリークになる - Get Ur Freak On", "artists": [{"name": "Missy Elliott"}], "length": "3:56", "views": "12K"},
                        {"videoId": "k07UzlJh8kM", "title": "50 Cent x Скриптонит - Привычка (CAR MUSIC)", "artists": [{"name": "Remix"}], "length": "3:10", "views": "200K"},
                        {"videoId": "xFYQQPAOz7Y", "title": "Lose Yourself", "artists": [{"name": "Eminem"}], "length": "5:26", "views": "1.2B", "year": "2002"},
                    ]
                }

        mgr = ytm.YtMusicManager(
            root_dir=self.tmp,
            cube_client=self.cube,
            default_target="cube",
            allow_network=False,
            ytm_factory=lambda: _MixedRadioYtm(),
        )
        tracks = mgr._fetch_radio_tracks("PsO6ZnUZI0g", limit=10)
        self.assertEqual([t["videoId"] for t in tracks], ["xFYQQPAOz7Y"])
        self.assertEqual(tracks[0]["plays"], "1.2B")
        self.assertEqual(tracks[0]["year"], "2002")

        # Mainstream Korean / K-pop hits (>= 1M views, Top Result, or official Song) stay top-ranked
        kpop_cands = [
            {"videoId": "R2ZEMAH2qog", "title": "blackpink (블랙핑크) 'Ddu-du Ddu-du' Color Coded Lyrics", "artist": "MITZBLOUR", "kind": "Video", "plays": "1.5M"},
            {"videoId": "IPzouyj7FLA", "title": "뚜두뚜두(DDU-DU DDU-DU)", "artist": "BLACKPINK", "kind": "Song", "album": "SQUARE UP", "plays": "", "isTopCard": True},
            {"videoId": "a5gUds01aXY", "title": "뚜두뚜두(DDU-DU DDU-DU)", "artist": "BLACKPINK", "kind": "Video", "plays": "57M"},
        ]
        kp_ranked = ytm.rank_search_results("BLACKPINK DDU-DU", kpop_cands, limit=3, prefer_video=True)
        self.assertEqual(kp_ranked[0]["videoId"], "IPzouyj7FLA")
        self.assertEqual(kp_ranked[1]["videoId"], "a5gUds01aXY")
        self.assertEqual(kp_ranked[-1]["videoId"], "R2ZEMAH2qog")

        # Mainstream Korean tracks also pass Watch Radio filter (>= 1M views or official ATV)
        class _KpopRadioYtm:
            def get_watch_playlist(self, videoId: str, limit: int = 60, radio: bool = True) -> dict[str, Any]:
                return {
                    "tracks": [
                        {"videoId": "a5gUds01aXY", "title": "뚜두뚜두(DDU-DU DDU-DU)", "artists": [{"name": "BLACKPINK"}], "length": "3:36", "views": "57M"},
                        {"videoId": "ekr2nIex040", "title": "APT.", "artists": [{"name": "ROSÉ"}, {"name": "Bruno Mars"}], "length": "2:53", "views": "2.8B"},
                        {"videoId": "huAxCNf3ugc", "title": "[한화 구마유시 삽입곡] Kanye West - Stronger", "artists": [{"name": "낚시꾼"}], "length": "5:12", "views": "50K"},
                    ]
                }

        mgr_kp = ytm.YtMusicManager(
            root_dir=self.tmp,
            cube_client=self.cube,
            default_target="cube",
            allow_network=False,
            ytm_factory=lambda: _KpopRadioYtm(),
        )
        # Even when an unrelated 20-track gangster-rap queue is already loaded,
        # play_video(..., mode="now") replaces it with a fresh radio auto-playlist matching the new song!
        self.cube.cur_vid = "RAP_TRACK_01"
        self.cube.queue = [f"RAP_TRACK_{i:02d}" for i in range(20)]
        p_res = mgr_kp.play_video("TAYLOR_VID_1", mode="now")
        self.assertTrue(p_res["ok"])
        self.assertEqual(self.cube.queue[0], "TAYLOR_VID_1")
        self.assertIn("a5gUds01aXY", self.cube.queue)
        self.assertIn("ekr2nIex040", self.cube.queue)
        self.assertNotIn("huAxCNf3ugc", self.cube.queue)
        self.assertNotIn("RAP_TRACK_01", self.cube.queue)

        # Whereas mode="next" keeps the existing queue intact and inserts next
        prev_q = list(self.cube.queue)
        p_next = mgr_kp.play_video("NEXT_TRACK_1", mode="next")
        self.assertTrue(p_next["ok"])
        self.assertEqual(self.cube.queue[0], prev_q[0])
        self.assertEqual(self.cube.queue[1], "NEXT_TRACK_1")

    def test_music_browse_home_category_charts_and_quick_play(self) -> None:
        calls: list[tuple[str, Any]] = []

        class _BrowseYtm:
            def get_mood_categories(self) -> dict[str, Any]:
                calls.append(("cats", None))
                return {
                    "Moods & moments": [
                        {"title": "Chill", "params": "p_chill"},
                        {"title": "Workout", "params": "p_workout"},
                        {"title": "Energize", "params": "p_energize"},
                    ],
                    "Genres": [
                        {"title": "Rock", "params": "p_rock"},
                        {"title": "Hip-hop", "params": "p_hiphop"},
                    ],
                }

            def get_mood_playlists(self, params: str) -> list[dict[str, Any]]:
                calls.append(("mood_pl", params))
                if params == "p_workout":
                    return [
                        {"title": "Beast Mode Hip-Hop", "playlistId": "RDCLAK5uy_workout12345", "description": "Playlist • YouTube Music", "thumbnails": [{"url": "https://img/w1.jpg"}]},
                        {"title": "Heavy Metal Workout", "playlistId": "RDCLAK5uy_workout67890", "description": "Playlist • YouTube Music", "thumbnails": [{"url": "https://img/w2.jpg"}]},
                    ]
                if params == "p_rock":
                    return [
                        {"title": "Arena Rock Anthems", "playlistId": "RDCLAK5uy_rock1234567", "description": "YouTube Music", "thumbnails": [{"url": "https://img/r1.jpg"}]},
                    ]
                return []

            def get_charts(self, country: str = "US") -> dict[str, Any]:
                calls.append(("charts", country))
                return {
                    "videos": [
                        {"title": "Top 100 Music Videos US", "playlistId": "PL4fGSI1pDJn69On1f-8NAvX_CYlx7QyZc", "thumbnails": [{"url": "https://img/c1.jpg"}]},
                    ],
                    "genres": [
                        {"title": "Top 50 Rock Music Videos US", "playlistId": "PL4fGSI1pDJn5LOptOQixqnzXNGjNXAgYY", "thumbnails": [{"url": "https://img/g1.jpg"}]},
                    ],
                    "artists": [
                        {"title": "Meteora", "browseId": "MPREb_DOhy8PyMH41", "subscribers": "Linkin Park", "thumbnails": [{"url": "https://img/a1.jpg"}]},
                        {"title": "Eminem", "browseId": "UCfM3zsQsOnfWNUppiycmBuw", "subscribers": "60M", "thumbnails": [{"url": "https://img/ar1.jpg"}]},
                    ],
                }

        def _fake_pl_loader(pid: str, limit: int = 50) -> dict[str, Any]:
            return {
                "title": "Beast Mode Hip-Hop",
                "author": {"name": "YouTube Music"},
                "tracks": [
                    {"videoId": "BM_TRACK_001", "title": "Till I Collapse", "artists": [{"name": "Eminem"}], "duration": "4:58"},
                    {"videoId": "BM_TRACK_002", "title": "Stronger", "artists": [{"name": "Kanye West"}], "duration": "5:12"},
                ],
            }

        mgr = ytm.YtMusicManager(
            root_dir=self.tmp,
            cube_client=self.cube,
            default_target="cube",
            allow_network=False,
            ytm_factory=lambda: _BrowseYtm(),
            playlist_loader=_fake_pl_loader,
        )
        mgr.like_track({"videoId": "LIKED_VID_01", "title": "In The Air Tonight (Live)", "artist": "Phil Collins"})

        # Exercise manager directly and via Flask HTTP routes
        home = mgr.get_browse_home(country="US")
        self.assertTrue(home["ok"])
        self.assertEqual(home["featuredMoods"][0]["title"], "Workout")
        self.assertEqual(len(home["moods"]), 3)
        self.assertEqual(len(home["genres"]), 2)
        self.assertEqual(len(home["workoutPlaylists"]), 2)
        self.assertEqual(home["workoutPlaylists"][0]["subtitle"], "YouTube Music")
        self.assertEqual(len(home["trendingVideos"]), 1)
        self.assertEqual(len(home["genreCharts"]), 1)
        # Correctly routes MPREb_ to topAlbums and UC... to topArtists
        self.assertEqual([a["browseId"] for a in home["topAlbums"]], ["MPREb_DOhy8PyMH41"])
        self.assertEqual([a["browseId"] for a in home["topArtists"]], ["UCfM3zsQsOnfWNUppiycmBuw"])
        self.assertIn("Phil Collins", home["forYou"]["artists"])
        self.assertEqual(home["forYou"]["likedTracks"][0]["videoId"], "LIKED_VID_01")

        # Second call uses cache (no extra ytm calls), while still reflecting fresh likes & cleaning dirty recent channels
        calls_before = len(calls)
        mgr.like_track({"videoId": "LIKED_VID_02", "title": "I Will Wait (Live)", "artist": "Mumford & Sons"})
        self.cube.get_recent_history = lambda limit=15: [
            {"videoId": "R1", "title": "In Da Club", "artist": "50 Cent - Topic"},
            {"videoId": "R2", "title": "Here I Go Again", "artist": "Whitesnake TV"},
            {"videoId": "R3", "title": "Pumped Up Kicks", "artist": "fosterthepeopleVEVO"},
            {"videoId": "R4", "title": "Spam", "artist": "hema9qt"},
            {"videoId": "R5", "title": "Rip", "artist": "낚시꾼 노이지🎣"},
        ]
        home2 = mgr.get_browse_home(country="US")
        self.assertEqual(len(calls), calls_before)
        self.assertIn("Mumford & Sons", home2["forYou"]["artists"])
        self.assertIn("50 Cent", home2["forYou"]["artists"])
        self.assertIn("Whitesnake", home2["forYou"]["artists"])
        for bad in ("fosterthepeopleVEVO", "hema9qt", "낚시꾼 노이지🎣", "50 Cent - Topic"):
            self.assertNotIn(bad, home2["forYou"]["artists"])

        # Category drill-down & validation
        cat = mgr.get_browse_category("p_rock", title="Rock")
        self.assertTrue(cat["ok"])
        self.assertEqual(cat["title"], "Rock")
        self.assertEqual(cat["playlists"][0]["playlistId"], "RDCLAK5uy_rock1234567")
        cat_bad = mgr.get_browse_category("")
        self.assertFalse(cat_bad["ok"])

        # Charts endpoint
        ch = mgr.get_browse_charts(country="US")
        self.assertTrue(ch["ok"])
        self.assertEqual(ch["trendingVideos"][0]["title"], "Top 100 Music Videos US")

        # 1-hop shuffle play public playlist
        pl_res = mgr.play_public_playlist("RDCLAK5uy_workout12345", shuffle=True)
        self.assertTrue(pl_res["ok"])
        self.assertEqual(pl_res["title"], "Beast Mode Hip-Hop")
        self.assertEqual(set(self.cube.queue), {"BM_TRACK_001", "BM_TRACK_002"})

        # Flask HTTP route wiring check
        svc = ac.ArmoryCamService(root_dir=self.tmp, voice_autostart=False)
        svc.yt_music = mgr
        app = ac.create_app(svc)
        client = app.test_client()
        r_h = client.get("/api/music/browse/home?country=US")
        self.assertEqual(r_h.status_code, 200)
        self.assertEqual(r_h.get_json()["workoutPlaylists"][0]["title"], "Beast Mode Hip-Hop")
        r_c = client.get("/api/music/browse/category?params=p_rock&title=Rock")
        self.assertEqual(r_c.status_code, 200)
        self.assertEqual(r_c.get_json()["playlists"][0]["title"], "Arena Rock Anthems")
        r_ch = client.get("/api/music/browse/charts?country=US")
        self.assertEqual(r_ch.status_code, 200)
        self.assertEqual(r_ch.get_json()["topAlbums"][0]["browseId"], "MPREb_DOhy8PyMH41")
        r_p = client.post("/api/music/browse-playlist/RDCLAK5uy_workout12345/play", json={"shuffle": True})
        self.assertEqual(r_p.status_code, 200)
        self.assertTrue(r_p.get_json()["ok"])

    def test_music_perf_pool_thumb_resize_and_gzip(self) -> None:
        import gzip
        import threading
        from server.armory_cam import cube_youtube as cy

        # 1) Thumbnail resizing shrinks oversized Google/YouTube URLs & leaves non-Google URLs untouched
        self.assertEqual(
            cy.resize_music_thumb("https://yt3.googleusercontent.com/abc=w544-h544-l90-rj", size=226),
            "https://yt3.googleusercontent.com/abc=w226-h226-l90-rj",
        )
        self.assertEqual(
            cy.resize_music_thumb("https://lh3.googleusercontent.com/xyz=s576-c-k-no", size=96),
            "https://lh3.googleusercontent.com/xyz=s96-c-k-no",
        )
        self.assertEqual(
            cy.resize_music_thumb("https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg", size=120),
            "https://i.ytimg.com/vi/dQw4w9WgXcQ/mqdefault.jpg",
        )
        self.assertEqual(
            cy.resize_music_thumb("https://img/custom.jpg", size=96),
            "https://img/custom.jpg",
        )

        # 2) Process-wide YTMusic pool reuses clients across brand-new threads (unlike threading.local)
        pool = cy._SharedYTMusicPool(maxsize=4)
        created = []

        class _FakeClient:
            def __init__(self, idx: int) -> None:
                self.idx = idx
                self.closed = False

            def ping(self, tag: str) -> tuple[int, str]:
                return (self.idx, tag)

        def _fake_make() -> Any:
            c = _FakeClient(len(created) + 1)
            created.append(c)
            return c

        pool._make_client = _fake_make  # type: ignore[method-assign]
        proxy = cy._PooledYTMusicProxy(pool)
        results: list[tuple[int, str]] = []
        for i in range(4):
            def _worker(tag: str = f"t{i}") -> None:
                results.append(proxy.ping(tag))
            th = threading.Thread(target=_worker)
            th.start()
            th.join()
        self.assertEqual(len(created), 1)
        self.assertEqual(len(results), 4)
        self.assertTrue(all(cid == 1 for cid, _ in results))

        # 3) Gzip compression on /wallboard and /api/music/state
        svc = ac.ArmoryCamService(root_dir=self.tmp, voice_autostart=False)
        svc.yt_music = ytm.YtMusicManager(
            root_dir=self.tmp,
            cube_client=self.cube,
            allow_network=False,
        )
        app = ac.create_app(svc)
        client = app.test_client()
        r_wb = client.get("/wallboard", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(r_wb.status_code, 200)
        self.assertEqual(r_wb.headers.get("Content-Encoding"), "gzip")
        html = gzip.decompress(r_wb.data).decode("utf-8")
        self.assertIn("mu-scrolling", html)
        self.assertIn("updateSuggestActive", html)
        self.assertIn("body.mu-fs-open #app, body.mu-fs-open #recHalo", html)
        self.assertIn("wbRoomBg", html)
        self.assertIn("data-wb-room-open", html)

    def test_room_gym_macros_display_power_and_treadmill_spin_auto_off(self) -> None:
        svc = ac.ArmoryCamService(root_dir=self.tmp, voice_autostart=False)
        disp_calls: list[tuple[str, str]] = []

        def fake_disp_exec(target: str, action: str) -> dict[str, Any]:
            disp_calls.append((target, action))
            if target == "spin":
                svc.displays.last_spin_info = {"ok": True, "powerMode": "PowerOn" if action == "on" else "PowerOff"}
                svc.displays._spin_last_power_on = (action == "on")
                return {"ok": True, "target": "spin", "action": action, "message": f"Spin {action}"}
            if target == "tv":
                if action in ("on", "off"):
                    svc.displays.last_primary_power = action
                else:
                    svc.displays.last_primary_power = "on"
                    svc.displays.last_primary_input = action
                return {"ok": True, "target": "tv", "action": action, "message": f"TV {action}"}
            if target == "open_gym":
                svc.displays.last_primary_power = "on"
                svc.displays.last_spin_info = {"ok": True, "powerMode": "PowerOn"}
                return {"ok": True, "target": "open_gym", "action": "run", "message": "Gym opened"}
            if target == "close_gym":
                svc.displays.last_primary_power = "off"
                svc.displays.last_spin_info = {"ok": True, "powerMode": "PowerOff"}
                return {"ok": True, "target": "close_gym", "action": "run", "message": "Gym closed"}
            return {"ok": True, "target": target, "action": action}

        svc.displays.execute = fake_disp_exec  # type: ignore[method-assign]
        svc.displays.cfg.spin.enabled = True
        svc.displays.cfg.spin.host = "192.168.1.220"
        svc.displays.cfg.primary.enabled = True
        svc.displays.cfg.primary.host = "192.168.1.230"
        svc.house_audio.denon.get_live_remote_state = lambda force=False: {"ok": True, "power": "ON", "volumeAbs": 40.0, "activePreset": "music_5ch"}  # type: ignore[method-assign]
        svc.house_audio.denon.apply_audio_preset = lambda preset, blast_guard=True: {"ok": True, "preset": preset}  # type: ignore[method-assign]
        app = ac.create_app(svc)
        client = app.test_client()

        # 1) Room gym open / close macros + live display power reflection
        r_open = client.post("/api/room/action", json={"domain": "gym", "action": "open"})
        self.assertEqual(r_open.status_code, 200)
        d_open = r_open.get_json()
        self.assertTrue(d_open["ok"])
        self.assertEqual(d_open["room"]["displays"]["mainTv"]["power"], "on")
        self.assertEqual(d_open["room"]["displays"]["spinTv"]["power"], "PowerOn")

        r_spin_off = client.post("/api/room/action", json={"domain": "displays", "action": "spin_off"})
        self.assertEqual(r_spin_off.status_code, 200)
        self.assertEqual(r_spin_off.get_json()["room"]["displays"]["spinTv"]["power"], "PowerOff")

        r_tv_off = client.post("/api/room/action", json={"domain": "displays", "action": "tv_off"})
        self.assertEqual(r_tv_off.status_code, 200)
        self.assertEqual(r_tv_off.get_json()["room"]["displays"]["mainTv"]["power"], "off")

        r_close = client.post("/api/room/action", json={"domain": "gym", "action": "close"})
        self.assertEqual(r_close.status_code, 200)
        self.assertTrue(r_close.get_json()["ok"])
        self.assertIn(("close_gym", "run"), disp_calls)

        # 2) Starting a Treadmill workout auto-powers OFF Spin TV (deduped once per session)
        disp_calls.clear()
        svc._ensure_denon_workout_preset_sync("cardio:treadmill:galloway", "treadmill")
        self.assertIn(("spin", "off"), disp_calls)
        spin_off_count = sum(1 for c in disp_calls if c == ("spin", "off"))
        self.assertEqual(spin_off_count, 1)
        svc._ensure_denon_workout_preset_sync("cardio:treadmill:galloway", "treadmill")
        self.assertEqual(sum(1 for c in disp_calls if c == ("spin", "off")), 1)

    def test_cube_search_play_replaces_stale_queue_and_guards_empty_nowplaying(self) -> None:
        from server.armory_cam import cube_youtube as cy
        import threading
        import time

        sent_cmds: list[tuple[str, dict[str, Any] | None]] = []

        cube = cy.CubeYouTubeClient(host_fn=lambda: "192.168.1.151", allow_network=False)
        cube._connected = True
        cube._video_id = "PspOB-3ldDU"
        old_queue = ["PspOB-3ldDU", "RHY6emeCyV4", "7UeAKajMmKs", "forgBk8giYA"]
        cube._queue_ids = list(old_queue)
        cube._play_state = 1
        cube.ensure_connected = lambda auto_launch=True: {"ok": True, "screenId": "scr1"}  # type: ignore[method-assign]

        def fake_run_coro(coro: Any, timeout: float = 12.0) -> bool:
            try:
                coro.close()
            except Exception:
                pass
            return True

        async def fake_send_cmd(command: str, params: dict[str, Any] | None = None) -> bool:
            sent_cmds.append((command, dict(params) if isinstance(params, dict) else params))
            return True

        cube._send_cmd_async = fake_send_cmd  # type: ignore[method-assign]
        # Execute fake_send_cmd synchronously inside fake_run_coro so sent_cmds records exact Lounge payloads
        def sync_run_coro(coro: Any, timeout: float = 12.0) -> bool:
            import asyncio
            return bool(asyncio.run(coro))

        cube._run_coro = sync_run_coro  # type: ignore[method-assign]

        radio_ready = threading.Event()

        class _FakeYtm:
            def get_watch_playlist(self, videoId: str, limit: int = 50, radio: bool = True) -> dict[str, Any]:
                radio_ready.wait(timeout=2.0)
                return {
                    "tracks": [
                        {"videoId": "NjNn4bbbgSw", "title": "Cumbersome", "artists": [{"name": "Seven Mary Three"}]},
                        {"videoId": "nspxAG12Cpc", "title": "Sober", "artists": [{"name": "TOOL"}]},
                        {"videoId": "MLeIyy2ipps", "title": "45", "artists": [{"name": "Shinedown"}]},
                    ]
                }

        mgr = ytm.YtMusicManager(
            root_dir=self.tmp,
            cube_client=cube,
            allow_network=False,
            ytm_factory=lambda: _FakeYtm(),
        )

        # 1) Play new searched song while old Big Bootie Mix queue is active
        res = mgr.play_video("an0VNmQrO0k", mode="now")
        self.assertTrue(res["ok"])
        self.assertEqual(cube._video_id, "an0VNmQrO0k")
        self.assertEqual(cube._queue_ids, ["an0VNmQrO0k"])

        # 2) Delayed stale nowPlaying from previous song + blank playlistModified must NOT corrupt new queue
        cube._handle_lounge_event(
            "nowPlaying",
            [{"videoId": "PspOB-3ldDU", "mdxExpandedReceiverVideoIdList": ",".join(old_queue), "state": "1"}],
        )
        self.assertEqual(cube._video_id, "an0VNmQrO0k")
        self.assertEqual(cube._queue_ids, ["an0VNmQrO0k"])

        cube._handle_lounge_event("playlistModified", [{}])
        self.assertEqual(cube._queue_ids, ["an0VNmQrO0k"])

        # 3) 1-track nowPlaying omitting mdxExpandedReceiverVideoIdList must keep [new_vid] (never stale old_queue)
        cube._handle_lounge_event("nowPlaying", [{"videoId": "an0VNmQrO0k", "state": "1", "currentTime": "2"}])
        self.assertEqual(cube._queue_ids, ["an0VNmQrO0k"])

        # 4) Release background radio fetch -> must replace Up Next strictly off Water's Edge with 0 old tracks
        radio_ready.set()
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and len(cube._queue_ids) < 4:
            time.sleep(0.02)
        self.assertEqual(cube._queue_ids, ["an0VNmQrO0k", "NjNn4bbbgSw", "nspxAG12Cpc", "MLeIyy2ipps"])
        for old_v in old_queue:
            self.assertNotIn(old_v, cube._queue_ids)

        # 5) Stale generation guard: late radio append from an old track must abort cleanly
        stale_gen = cube._playlist_gen - 1
        stale_res = cube.append_videos(["E2Oe5YKhzCE"], replace_queue=True, expected_vid="an0VNmQrO0k", expected_gen=stale_gen)
        self.assertFalse(stale_res["ok"])
        self.assertTrue(stale_res.get("stale"))

        # 6) Also verify empty mdxExpandedReceiverVideoIdList resets unrelated _queue_ids on track change
        cube._queue_ids = list(old_queue)
        cube._pending_play_vid = ""
        cube._handle_lounge_event("nowPlaying", [{"videoId": "an0VNmQrO0k", "state": "1"}])
        self.assertEqual(cube._queue_ids, ["an0VNmQrO0k"])

        # 7) Verify Wallboard music UI cross-clears and auto-dismisses playback status banners
        page_ts = (Path(__file__).resolve().parents[2] / "src" / "wallboard" / "page.ts").read_text(encoding="utf-8")
        self.assertIn("if (el === muQuickMsg) clearMsg(muSearchMsg);", page_ts)
        self.assertIn("else if (el === muSearchMsg) clearMsg(muQuickMsg);", page_ts)
        self.assertIn("el.__muMsgTimer = setTimeout", page_ts)


if __name__ == "__main__":
    unittest.main()
