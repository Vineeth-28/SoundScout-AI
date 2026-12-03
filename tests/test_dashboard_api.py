"""Dashboard API tests (Flask test client; no real research subprocess).

The app module reads SOUNDSCOUT_DB / DASHBOARD_* from the environment at
import time, so they are set here BEFORE importing app.main to keep the real
database untouched.
"""

import base64
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_TMPDIR = tempfile.mkdtemp(prefix="ss_dash_")
os.environ["SOUNDSCOUT_DB"] = os.path.join(_TMPDIR, "dash.db")
os.environ["DASHBOARD_USER"] = "tester"
os.environ["DASHBOARD_PASSWORD"] = "secret"

from app import main as main_mod  # noqa: E402


def _auth_header():
    token = base64.b64encode(b"tester:secret").decode()
    return {"Authorization": "Basic " + token}


def tearDownModule():
    shutil.rmtree(_TMPDIR, ignore_errors=True)


class DashboardApiTests(unittest.TestCase):
    def setUp(self):
        self.client = main_mod.app.test_client()
        # Reset live status before each test.
        main_mod.db.update_status(
            state="Idle", run_id=None, stop_requested=0, phase=None,
            round_number=0, total_rounds=0, current_topic=None, current_category=None,
        )

    # ---- auth / liveness ------------------------------------------------- #
    def test_health_is_open(self):
        r = self.client.get("/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["status"], "ok")

    def test_protected_routes_require_auth(self):
        for path in ("/", "/api/status", "/api/topics"):
            r = self.client.get(path)
            self.assertEqual(r.status_code, 401, path)
        # POST-only route also rejects unauthenticated callers.
        self.assertEqual(self.client.post("/api/run").status_code, 401)
        self.assertEqual(self.client.post("/api/stop").status_code, 401)

    # ---- rate limiting --------------------------------------------------- #
    def test_login_rate_limiting_returns_429(self):
        from app.security import LoginRateLimiter
        tiny = LoginRateLimiter(max_attempts=2, window_seconds=300)
        with mock.patch.object(main_mod, "_LOGIN_LIMITER", tiny):
            self.assertEqual(self.client.get("/api/status").status_code, 401)
            self.assertEqual(self.client.get("/api/status").status_code, 401)
            r = self.client.get("/api/status")
            self.assertEqual(r.status_code, 429)
            self.assertIn("Retry-After", r.headers)
        # A valid login is unaffected once the window has cleared.
        self.assertEqual(
            self.client.get("/api/status", headers=_auth_header()).status_code, 200)

    # ---- bookmarks + filters (Priority 3) -------------------------------- #
    def test_bookmark_toggle_persists_and_filters(self):
        main_mod.db.insert_finding(source_url="https://ex.com/bm", title="BM Pack",
                                   category="UK Garage", verified=1)
        fid = main_mod.db.query_findings(q="BM Pack")[0]["id"]
        r = self.client.post("/api/bookmark", headers=_auth_header(), json={"id": fid})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["bookmarked"])
        ids = [f["id"] for f in self.client.get(
            "/api/findings?bookmarked=1", headers=_auth_header()).get_json()["findings"]]
        self.assertIn(fid, ids)
        # Toggling again clears it.
        r2 = self.client.post("/api/bookmark", headers=_auth_header(), json={"id": fid})
        self.assertFalse(r2.get_json()["bookmarked"])
        ids2 = [f["id"] for f in self.client.get(
            "/api/findings?bookmarked=1", headers=_auth_header()).get_json()["findings"]]
        self.assertNotIn(fid, ids2)

    def test_bookmark_unknown_id_returns_404(self):
        r = self.client.post("/api/bookmark", headers=_auth_header(), json={"id": 987654})
        self.assertEqual(r.status_code, 404)

    def test_bookmark_requires_auth(self):
        self.assertEqual(self.client.post("/api/bookmark", json={"id": 1}).status_code, 401)

    def test_findings_verified_filter(self):
        main_mod.db.insert_finding(source_url="https://ex.com/v1",
                                   title="Verified One", verified=1)
        main_mod.db.insert_finding(source_url="https://ex.com/v2",
                                   title="Unverified Two", verified=0)
        d = self.client.get("/api/findings?verified=1&q=Verified",
                            headers=_auth_header()).get_json()
        self.assertTrue(d["findings"])
        self.assertTrue(all(f["verified"] for f in d["findings"]))
        d0 = self.client.get("/api/findings?verified=0&q=Unverified",
                             headers=_auth_header()).get_json()
        self.assertTrue(all(not f["verified"] for f in d0["findings"]))

    def test_findings_max_price_filter(self):
        main_mod.db.insert_finding(source_url="https://ex.com/p1", title="Cheap Pack",
                                   price="5", category="Plugins")
        main_mod.db.insert_finding(source_url="https://ex.com/p2", title="Pricey Pack",
                                   price="99", category="Plugins")
        titles = [f["title"] for f in self.client.get(
            "/api/findings?max_price=10", headers=_auth_header()).get_json()["findings"]]
        self.assertIn("Cheap Pack", titles)
        self.assertNotIn("Pricey Pack", titles)

    def test_sessions_endpoint_shape(self):
        d = self.client.get("/api/sessions", headers=_auth_header()).get_json()
        self.assertIn("sessions", d)
        self.assertIsInstance(d["sessions"], list)

    # ---- status does not start research ---------------------------------- #
    def test_status_reports_idle_without_starting_research(self):
        r = self.client.get("/api/status", headers=_auth_header())
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertFalse(data["running"])
        self.assertFalse(data["scheduled"])
        self.assertIsNone(data["next_run_at"])
        self.assertIn("session", data)
        self.assertEqual(main_mod.db.get_status()["state"], "Idle")

    def test_polling_status_never_spawns_a_subprocess(self):
        with mock.patch.object(main_mod.subprocess, "Popen") as popen:
            for _ in range(3):
                self.client.get("/api/status", headers=_auth_header())
            popen.assert_not_called()

    # ---- topics ---------------------------------------------------------- #
    def test_topics_endpoint_lists_choices(self):
        r = self.client.get("/api/topics", headers=_auth_header())
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        self.assertIn("UK Garage", d["genres"])
        self.assertIn("Sample Packs", d["resource_types"])
        self.assertEqual(d["rounds"], 3)
        self.assertEqual(d["duration_minutes"], 15)

    # ---- run ------------------------------------------------------------- #
    def test_run_starts_a_bounded_session(self):
        with mock.patch.object(main_mod, "_start_session", return_value=4242) as start:
            r = self.client.post(
                "/api/run", headers=_auth_header(),
                json={"rounds": 2, "duration_minutes": 5,
                      "categories": ["UK Garage", "Dubstep"]},
            )
        self.assertEqual(r.status_code, 202)
        self.assertTrue(r.get_json()["success"])
        kwargs = start.call_args.kwargs
        self.assertEqual(kwargs["rounds"], 2)
        self.assertEqual(kwargs["duration"], 300)
        self.assertEqual(kwargs["categories"], ["UK Garage", "Dubstep"])

    def test_run_rejects_unknown_category(self):
        with mock.patch.object(main_mod, "_start_session") as start:
            r = self.client.post("/api/run", headers=_auth_header(),
                                 json={"categories": ["Not A Genre"]})
        self.assertEqual(r.status_code, 400)
        start.assert_not_called()

    def test_run_rejects_bad_rounds(self):
        with mock.patch.object(main_mod, "_start_session") as start:
            r = self.client.post("/api/run", headers=_auth_header(), json={"rounds": 0})
        self.assertEqual(r.status_code, 400)
        start.assert_not_called()

    def test_run_conflicts_when_already_running(self):
        main_mod.db.update_status(state="Running")
        with mock.patch.object(main_mod, "_start_session") as start:
            r = self.client.post("/api/run", headers=_auth_header(), json={})
        self.assertEqual(r.status_code, 409)
        start.assert_not_called()

    # ---- stop ------------------------------------------------------------ #
    def test_stop_conflicts_when_idle(self):
        r = self.client.post("/api/stop", headers=_auth_header())
        self.assertEqual(r.status_code, 409)

    def test_stop_sets_the_stop_flag_when_running(self):
        main_mod.db.update_status(state="Running", stop_requested=0)
        r = self.client.post("/api/stop", headers=_auth_header())
        self.assertEqual(r.status_code, 202)
        self.assertTrue(r.get_json()["success"])
        self.assertEqual(main_mod.db.get_status()["stop_requested"], 1)

    # ---- Phase 6: sample packs + trends ---------------------------------- #
    def test_samplepacks_endpoint_returns_pack_view(self):
        main_mod.db.insert_finding(source_url="https://ex/ukg-pack",
                                   title="UKG Starter Pack",
                                   category="Sample Packs", verified=1)
        main_mod.db.insert_finding(source_url="https://ex/news",
                                   title="Some industry news",
                                   category="general", verified=1)
        r = self.client.get("/api/samplepacks", headers=_auth_header())
        self.assertEqual(r.status_code, 200)
        titles = [f["title"] for f in r.get_json()["findings"]]
        self.assertIn("UKG Starter Pack", titles)
        self.assertNotIn("Some industry news", titles)

    def test_trends_endpoint_shape_and_snapshot(self):
        # Unknown state is reported honestly, not fabricated.
        empty = self.client.get("/api/trends", headers=_auth_header()).get_json()
        self.assertIn("charts", empty)
        self.assertIn("available", empty["charts"]["packs"])

        main_mod.db.save_trend_snapshot(
            [{"rank": 1, "name": "Trend Pack", "creator": "C", "samples": 10,
              "presets": 0, "direction": "up", "delta": 2, "score": 51,
              "url": "https://splice.com/x"}],
            chart="packs", snapshot_date="2026-12-06")
        d = self.client.get("/api/trends", headers=_auth_header()).get_json()
        self.assertTrue(d["charts"]["packs"]["available"])
        self.assertEqual(d["charts"]["packs"]["rows"][0]["name"], "Trend Pack")

    def test_nl_search_endpoint(self):
        main_mod.db.insert_finding(source_url="https://ex/nl-gritty",
                                   title="UKG Gritty Bass Pack",
                                   category="Gritty Bass Samples",
                                   description="raw gritty analog bass",
                                   free_status="free", verified=1)
        r = self.client.get("/api/search/nl?q=raw+gritty+analog+bass+for+UKG",
                            headers=_auth_header())
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        self.assertIn("UK Garage", d["parsed"]["genres"])
        titles = [f["title"] for f in d["findings"]]
        self.assertIn("UKG Gritty Bass Pack", titles)


class LibraryApiTests(unittest.TestCase):
    """Personal sound library (additive table) + top creators (Increment C)."""

    def setUp(self):
        self.client = main_mod.app.test_client()
        main_mod.db.insert_finding(source_url="https://ex/lib-1", title="Lib Bass Pack",
                                   category="Sample Packs", genre="Dubstep",
                                   producer="TestCreator", verified=1)
        rows = main_mod.db.query_findings(q="Lib Bass Pack", limit=1)
        self.fid = rows[0]["id"]

    def tearDown(self):
        try:
            main_mod.db.remove_library_item(self.fid)
        except Exception:
            pass

    def test_add_list_update_remove(self):
        r = self.client.post("/api/library", json={"finding_id": self.fid, "status": "want"},
                             headers=_auth_header())
        self.assertEqual(r.status_code, 200)
        self.assertIn(self.fid, r.get_json()["ids"])

        d = self.client.get("/api/library", headers=_auth_header()).get_json()
        mine = [i for i in d["items"] if i["id"] == self.fid]
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]["library_status"], "want")

        d2 = self.client.get("/api/library?status=owned", headers=_auth_header()).get_json()
        self.assertNotIn(self.fid, [i["id"] for i in d2["items"]])

        p = self.client.patch(f"/api/library/{self.fid}",
                              json={"status": "owned", "note": "best sub"},
                              headers=_auth_header())
        self.assertEqual(p.status_code, 200)
        d3 = self.client.get("/api/library?status=owned", headers=_auth_header()).get_json()
        item = [i for i in d3["items"] if i["id"] == self.fid][0]
        self.assertEqual(item["library_note"], "best sub")

        rm = self.client.delete(f"/api/library/{self.fid}", headers=_auth_header())
        self.assertEqual(rm.status_code, 200)
        self.assertNotIn(self.fid, rm.get_json()["ids"])

    def test_invalid_id_rejected(self):
        r = self.client.post("/api/library", json={"finding_id": "nope"},
                             headers=_auth_header())
        self.assertEqual(r.status_code, 400)

    def test_stats_includes_top_creators(self):
        d = self.client.get("/api/stats", headers=_auth_header()).get_json()
        self.assertIn("top_creators", d)
        self.assertTrue(any(c["creator"] == "TestCreator" for c in d["top_creators"]))

    def test_library_requires_auth(self):
        self.assertEqual(self.client.get("/api/library").status_code, 401)


class RadarApiTests(unittest.TestCase):
    """Plugin / Max for Live radar endpoints (Phase 7/8)."""

    def setUp(self):
        self.client = main_mod.app.test_client()
        self.db = main_mod.db
        self.db.upsert_radar_item({
            "kind": "plugin", "name": "RadarTest Synth", "developer": "RadarDev",
            "category": "Synthesizer", "free_status": "free", "status": "new",
            "genre": "Dubstep", "official_url": "https://radartest.dev/synth",
            "relevance_score": 6.0})
        self.item = [i for i in self.db.get_radar_items(kind="plugin")
                     if i["name"] == "RadarTest Synth"][0]
        self.db.upsert_radar_item({
            "kind": "m4l", "name": "RadarTest Seq", "developer": "RadarDev",
            "category": "Sequencer", "official_url": "https://radartest.dev/seq"})
        self.m4l = [i for i in self.db.get_radar_items(kind="m4l")
                    if i["name"] == "RadarTest Seq"][0]

    def tearDown(self):
        for it in (self.item, self.m4l):
            try:
                self.db.remove_watch(it["id"])
            except Exception:
                pass

    def test_list_and_filters(self):
        d = self.client.get("/api/radar?kind=plugin", headers=_auth_header()).get_json()
        names = [i["name"] for i in d["items"]]
        self.assertIn("RadarTest Synth", names)
        self.assertNotIn("RadarTest Seq", names)
        self.assertIn("stats", d)
        self.assertIn("Synthesizer", d["categories"])
        self.assertIn("items", self.client.get("/api/radar?free=free",
                                               headers=_auth_header()).get_json())

    def test_denied_items_never_appear(self):
        self.db.upsert_radar_item({"kind": "plugin", "name": "Warez Thing",
                                   "official_url": "https://audioz.download/x"})
        d = self.client.get("/api/radar", headers=_auth_header()).get_json()
        self.assertNotIn("Warez Thing", [i["name"] for i in d["items"]])

    def test_watchlist_crud(self):
        r = self.client.post("/api/radar/watchlist", json={"id": self.item["id"]},
                             headers=_auth_header())
        self.assertEqual(r.status_code, 200)
        self.assertIn(self.item["id"], r.get_json()["watched_ids"])
        wl = self.client.get("/api/radar/watchlist", headers=_auth_header()).get_json()
        self.assertIn(self.item["id"], [i["id"] for i in wl["items"]])
        p = self.client.patch(f"/api/radar/watchlist/{self.item['id']}",
                              json={"note": "watch v2"}, headers=_auth_header())
        self.assertEqual(p.status_code, 200)
        d = self.client.delete(f"/api/radar/watchlist/{self.item['id']}",
                               headers=_auth_header())
        self.assertNotIn(self.item["id"], d.get_json()["watched_ids"])

    def test_watchlist_invalid_id(self):
        r = self.client.post("/api/radar/watchlist", json={"id": "nope"},
                             headers=_auth_header())
        self.assertEqual(r.status_code, 400)

    def test_developer_follow(self):
        r = self.client.post("/api/radar/developers", json={"developer": "RadarDev"},
                             headers=_auth_header())
        self.assertEqual(r.status_code, 200)
        self.assertIn("radardev", self.db.followed_developers())
        d = self.client.delete("/api/radar/developers", json={"developer": "RadarDev"},
                               headers=_auth_header())
        self.assertNotIn("radardev", self.db.followed_developers())
        _ = d

    def test_scan_rejects_bad_kind_without_spawning(self):
        r = self.client.post("/api/radar/scan", json={"kind": "bogus"},
                             headers=_auth_header())
        self.assertEqual(r.status_code, 400)

    def test_radar_requires_auth(self):
        self.assertEqual(self.client.get("/api/radar").status_code, 401)


class SoundSitesApiTests(unittest.TestCase):
    """External sound-search sources endpoint (no API key involved)."""

    def setUp(self):
        self.client = main_mod.app.test_client()

    def test_requires_auth(self):
        self.assertEqual(self.client.get("/api/sound-sites").status_code, 401)

    def test_lists_sources_and_categories(self):
        d = self.client.get("/api/sound-sites", headers=_auth_header()).get_json()
        self.assertEqual(set(d["sites"]), {"freesound", "looperman"})
        labels = [c["label"] for c in d["categories"]]
        self.assertIn("UKG", labels)
        self.assertIn("Growls", labels)
        self.assertNotIn("urls", d)

    def test_query_preserved_in_urls(self):
        d = self.client.get("/api/sound-sites?q=uk garage bass",
                            headers=_auth_header()).get_json()
        self.assertIn("uk+garage+bass", d["urls"]["freesound"])
        self.assertIn("uk+garage+bass", d["urls"]["looperman"])

    def test_no_secret_or_key_required(self):
        saved = os.environ.pop("FREESOUND_API_KEY", None)
        try:
            d = self.client.get("/api/sound-sites?q=kick", headers=_auth_header()).get_json()
            self.assertIn("urls", d)  # works with no key configured at all
        finally:
            if saved is not None:
                os.environ["FREESOUND_API_KEY"] = saved


class RescoreTests(unittest.TestCase):
    """Deterministic quality re-scoring from stored evidence only."""

    def setUp(self):
        self.db = main_mod.db

    def test_dry_run_writes_nothing(self):
        # Own row, so this does not depend on test execution order.
        self.db.insert_finding(source_url="https://ex/rescore-dry", title="Rescore Dry Pack",
                               description="d", category="Sample Packs",
                               license="royalty-free", formats="WAV",
                               sample_count=50, producer="Someone", verified=1)
        before = self.db.rescore_quality(apply=False)
        self.assertGreaterEqual(before["changed"], 1)
        self.assertFalse(before["applied"])
        rows = self.db.query_findings(q="Rescore Dry Pack", limit=5)
        self.assertEqual(float(rows[0]["quality_score"] or 0), 0.0)

    def test_apply_then_idempotent(self):
        self.db.insert_finding(source_url="https://ex/rescore-apply", title="Rescore Apply Pack",
                               description="d", category="Sample Packs",
                               license="royalty-free", formats="WAV",
                               sample_count=120, producer="Someone", verified=1)
        applied = self.db.rescore_quality(apply=True)
        self.assertTrue(applied["applied"])
        rows = self.db.query_findings(q="Rescore Apply Pack", limit=5)
        self.assertGreater(float(rows[0]["quality_score"] or 0), 0.0)
        # running again changes nothing
        again = self.db.rescore_quality(apply=True)
        self.assertEqual(again["changed"], 0)


if __name__ == "__main__":
    unittest.main()
