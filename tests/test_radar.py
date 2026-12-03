"""Tests for the Plugin + Max for Live radar (Phase 7/8).

Fully offline: search/extract are fakes, so nothing touches the network and no
API budget is spent.
"""

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app.database import SoundScoutDB  # noqa: E402
from app.radar import parse as parse_mod  # noqa: E402
from app.radar import sources as sources_mod  # noqa: E402
from app.radar.discover import RadarDiscovery  # noqa: E402


class SourcesPolicyTests(unittest.TestCase):
    def test_warez_domains_denied(self):
        for url in ("https://audioz.download/x", "http://www.plugintorrent.com/y",
                    "https://magesy.pro/z", "https://audiotracker.example/a",
                    "https://www.kitsforbeats.com/b", "https://sampledrive.io/c",
                    "https://tigus.space/d", "https://ammedial.tools/e"):
            self.assertTrue(sources_mod.is_denied(url), url)

    def test_legit_domains_allowed(self):
        for url in ("https://bedroomproducersblog.com/2026/01/free-vst/",
                    "https://www.kvraudio.com/product/x",
                    "https://maxforlive.com/library/device/1",
                    "https://xferrecords.com/products/serum"):
            self.assertTrue(sources_mod.is_fetchable(url), url)
            self.assertFalse(sources_mod.is_denied(url), url)

    def test_priority_domains(self):
        self.assertTrue(sources_mod.is_priority("https://maxforlive.com/x"))
        self.assertFalse(sources_mod.is_priority("https://some-dev.example.com/x"))

    def test_gate_rejects_non_http(self):
        self.assertFalse(sources_mod.is_fetchable("ftp://audioz.download/x"))
        self.assertFalse(sources_mod.is_fetchable(""))

    def test_queries_loaded(self):
        self.assertIn("plugin", sources_mod.load_sources()["queries"])
        self.assertTrue(sources_mod.queries_for("m4l"))


class ParseTests(unittest.TestCase):
    def test_full_parse(self):
        item = parse_mod.parse_item(
            "plugin", "VITALSYNTH v1.4 – Free VST3 for bass (Windows/macOS)",
            "https://dev.example/vitalsynth",
            snippet="A free bass synth plugin, VST3 and AU, Windows and macOS.",
            page_text="Available for $0. Perfect for UK garage and dubstep bass.",
            published_date="2026-01-15")
        self.assertEqual(item["name"], "VITALSYNTH v1.4")
        self.assertEqual(item["version"], "1.4")
        self.assertIn("VST3", item["formats"])
        self.assertIn("Windows", item["os"])
        self.assertIn("macOS", item["os"])
        self.assertEqual(item["release_date"], "2026-01-15")
        self.assertIn("Dubstep", item["genres"])

    def test_unknowns_stay_empty(self):
        item = parse_mod.parse_item("m4l", "Some Device", "https://x.dev/d")
        self.assertEqual(item["version"], "")
        self.assertEqual(item["price"], "")
        self.assertEqual(item["os"], "")
        self.assertEqual(item["release_date"], "")
        self.assertEqual(item["discount"], "")
        self.assertEqual(item["free_status"], "unknown")

    def test_price_and_discount(self):
        item = parse_mod.parse_item(
            "plugin", "BigComp",
            "https://dev.example/big", snippet="Compressor plugin, 40% off, now $59")
        self.assertEqual(item["price"], "$59")
        self.assertEqual(item["discount"], "40% off")
        self.assertEqual(item["free_status"], "paid")
        self.assertEqual(item["status"], "discount")

    def test_free_detection_not_trial(self):
        free = parse_mod.parse_item("plugin", "FreeVerb", "https://d/f",
                                    snippet="A free reverb plugin")
        self.assertEqual(free["free_status"], "free")
        trial = parse_mod.parse_item("plugin", "ProVerb", "https://d/t",
                                     snippet="free trial available")
        self.assertEqual(trial["free_status"], "unknown")

    def test_category_and_status(self):
        up = parse_mod.parse_item("plugin", "New Synth", "https://d/s",
                                  snippet="upcoming synthesizer announced, coming soon")
        self.assertEqual(up["status"], "upcoming")
        self.assertEqual(up["category"], "Synthesizer")
        seq = parse_mod.parse_item("m4l", "Step Tool", "https://d/seq",
                                   snippet="a Max for Live step sequencer device")
        self.assertEqual(seq["category"], "Sequencer")

    def test_relevance_scoring_is_deterministic(self):
        a = parse_mod.relevance_score("growl bass wobble reese", ["Riddim"])
        b = parse_mod.relevance_score("growl bass wobble reese", ["Riddim"])
        self.assertEqual(a, b)
        self.assertLessEqual(a, 10.0)

    def test_clean_name_strips_noise(self):
        self.assertEqual(parse_mod.clean_name("Mar 9, 2026 · Serum 2 Bass Presets"),
                         "Serum 2 Bass Presets")
        self.assertEqual(
            parse_mod.clean_name("Kick Bass version 5 by AkihikoMatsumoto on maxforlive.com"),
            "Kick Bass version 5")
        self.assertEqual(parse_mod.clean_name("Some Plugin | KVR Audio"), "Some Plugin")

    def test_detect_article(self):
        self.assertEqual(parse_mod.detect_article("top 10 free plugins 2026"), 1)
        self.assertEqual(parse_mod.detect_article("best plugins of 2025"), 1)
        self.assertEqual(parse_mod.detect_article("serum 2 advanced hybrid synthesizer"), 0)
        self.assertEqual(parse_mod.detect_article("vital wavetable synth v1.5"), 0)

    def test_articles_rank_below_products(self):
        # same words, one flagged editorial -> half score
        product = parse_mod.relevance_score("growl bass wobble", ["Riddim"])
        article = parse_mod.relevance_score("growl bass wobble best plugins 2026", ["Riddim"])
        self.assertLess(article, product)


class _FakeSearcher:
    def __init__(self, results):
        self.results = results

    def search(self, query, max_results=5, **kw):
        return self.results


class _FakeExtractor:
    def __init__(self, pages=None):
        self.pages = pages or {}

    def fetch_text(self, url):
        return self.pages.get(url, "")


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ss_radar_")
        self.db = SoundScoutDB(os.path.join(self.tmp, "radar.db"))

    def test_denied_results_are_blocked_not_stored(self):
        results = [
            {"title": "Cracked Serum", "url": "https://audioz.download/serum", "snippet": "free"},
            {"title": "Legit FreeVerb", "url": "https://bedroomproducersblog.com/freeverb",
             "snippet": "A free reverb plugin for Windows and macOS, VST3", "published_date": "2026-02-01"},
        ]
        disc = RadarDiscovery(self.db, searcher=_FakeSearcher(results),
                              extractor=_FakeExtractor(), data=sources_mod.load_sources())
        counts = disc.run(kind="plugin", max_results=10, fetch_pages=False)
        self.assertGreaterEqual(counts["blocked"], 1)
        names = [i["name"] for i in self.db.get_radar_items(kind="plugin")]
        self.assertNotIn("Cracked Serum", names)
        self.assertIn("Legit FreeVerb", names)

    def test_dedupe_and_update_detection(self):
        base = {"kind": "plugin", "name": "Serum", "developer": "Xfer Records",
                "version": "1.0", "official_url": "https://xferrecords.com/serum",
                "free_status": "paid", "price": "$189"}
        self.assertEqual(self.db.upsert_radar_item(dict(base)), "new")
        self.assertEqual(self.db.upsert_radar_item(dict(base)), "dupe")
        bumped = dict(base, version="1.1")
        self.assertEqual(self.db.upsert_radar_item(bumped), "update")
        items = self.db.get_radar_items(kind="plugin")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["version"], "1.1")
        self.assertEqual(items[0]["status"], "update")

    def test_upsert_refuses_denied_even_directly(self):
        out = self.db.upsert_radar_item({"kind": "plugin", "name": "X",
                                         "official_url": "https://audioz.download/x"})
        self.assertEqual(out, "blocked")

    def test_filters(self):
        self.db.upsert_radar_item({"kind": "plugin", "name": "FreeBass", "developer": "D1",
                                   "free_status": "free", "category": "Synthesizer",
                                   "genre": "Dubstep", "official_url": "https://a.dev/1"})
        self.db.upsert_radar_item({"kind": "m4l", "name": "SeqDev", "developer": "D2",
                                   "free_status": "paid", "category": "Sequencer",
                                   "official_url": "https://b.dev/2"})
        self.assertEqual(len(self.db.get_radar_items(kind="plugin")), 1)
        self.assertEqual(len(self.db.get_radar_items(kind="m4l")), 1)
        self.assertEqual(len(self.db.get_radar_items(free_status="free")), 1)
        self.assertEqual(len(self.db.get_radar_items(genre="Dubstep")), 1)
        self.assertEqual(len(self.db.get_radar_items(category="Sequencer")), 1)
        self.assertEqual(len(self.db.get_radar_items(q="FreeBass")), 1)

    def test_watchlist_and_developers(self):
        self.db.upsert_radar_item({"kind": "plugin", "name": "WatchMe",
                                   "official_url": "https://a.dev/w", "developer": "DevX"})
        item = self.db.get_radar_items(kind="plugin")[0]
        self.db.add_watch(item["id"], note="check update")
        self.assertIn(item["id"], self.db.watch_ids())
        watched = self.db.get_radar_items(watchlist_only=True)
        self.assertEqual(len(watched), 1)
        self.assertEqual(watched[0]["watched"], 1)
        self.db.set_watch_note(item["id"], "v2 soon")
        self.assertEqual(self.db.get_radar_items(watchlist_only=True)[0]["note"], "v2 soon")
        self.db.follow_developer("DevX")
        self.assertIn("devx", self.db.followed_developers())
        self.db.remove_watch(item["id"])
        self.assertEqual(self.db.watch_ids(), set())

    def test_stats(self):
        self.db.upsert_radar_item({"kind": "plugin", "name": "A", "free_status": "free",
                                   "status": "new", "official_url": "https://a.dev/1"})
        self.db.upsert_radar_item({"kind": "m4l", "name": "B", "free_status": "paid",
                                   "status": "update", "official_url": "https://b.dev/2"})
        s = self.db.radar_stats()
        self.assertEqual(s["total"], 2)
        self.assertEqual(s["by_kind"].get("plugin"), 1)
        self.assertEqual(s["free"], 1)

    def test_since_filter(self):
        self.db.upsert_radar_item({"kind": "plugin", "name": "Old", "release_date": "2020-01-01",
                                   "official_url": "https://a.dev/old"})
        self.db.upsert_radar_item({"kind": "plugin", "name": "Fresh", "release_date": "2026-01-15",
                                   "official_url": "https://a.dev/fresh"})
        names = [i["name"] for i in self.db.get_radar_items(since="2025-01-01")]
        self.assertIn("Fresh", names)
        self.assertNotIn("Old", names)

    def test_paid_filter(self):
        self.db.upsert_radar_item({"kind": "plugin", "name": "PaidPlug", "free_status": "paid",
                                   "official_url": "https://a.dev/p"})
        names = [i["name"] for i in self.db.get_radar_items(free_status="paid")]
        self.assertIn("PaidPlug", names)

    def test_article_filter(self):
        self.db.upsert_radar_item({"kind": "plugin", "name": "RealProduct",
                                   "article": 0, "official_url": "https://a.dev/p"})
        self.db.upsert_radar_item({"kind": "plugin", "name": "Top 10 Plugins 2026",
                                   "article": 1, "official_url": "https://a.dev/a"})
        all_names = [i["name"] for i in self.db.get_radar_items()]
        products = [i["name"] for i in self.db.get_radar_items(include_articles=False)]
        self.assertIn("Top 10 Plugins 2026", all_names)
        self.assertNotIn("Top 10 Plugins 2026", products)
        self.assertIn("RealProduct", products)

    def test_watchlist_update_alert(self):
        self.db.upsert_radar_item({"kind": "plugin", "name": "Watched", "version": "1.0",
                                   "official_url": "https://a.dev/w"})
        item = self.db.get_radar_items(kind="plugin", q="Watched")[0]
        self.db.add_watch(item["id"])
        self.assertEqual(self.db.radar_watchlist_updates(), [])
        self.db.upsert_radar_item({"kind": "plugin", "name": "Watched", "version": "2.0",
                                   "official_url": "https://a.dev/w"})
        updates = self.db.radar_watchlist_updates()
        self.assertEqual(len(updates), 1)
        self.assertEqual(updates[0]["version"], "2.0")


class RadarDigestTests(unittest.TestCase):
    """The Telegram digest section + the offline kill-switch."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ss_radar_digest_")
        self.db = SoundScoutDB(os.path.join(self.tmp, "d.db"))
        sys.path.insert(0, os.path.join(ROOT, "scripts"))

    def test_digest_empty_then_populated(self):
        import scheduled_research as sr
        empty = sr._radar_digest_text(self.db, top_n=3)
        self.assertIn("nothing new yet", empty)
        self.db.upsert_radar_item({"kind": "plugin", "name": "DigestPlug",
                                   "category": "Synthesizer", "free_status": "free",
                                   "genre": "Dubstep", "official_url": "https://a.dev/1"})
        txt = sr._radar_digest_text(self.db, top_n=3)
        self.assertIn("DigestPlug", txt)
        self.assertIn("https://a.dev/1", txt)
        self.assertIn("Free plugins", txt)

    def test_refresh_disabled_is_offline_noop(self):
        import scheduled_research as sr
        # conftest pins SOUNDSCOUT_RADAR_DISABLE=1 so tests never hit the network
        self.assertEqual(os.environ.get("SOUNDSCOUT_RADAR_DISABLE"), "1")
        self.assertIsNone(sr._refresh_radar(self.db, lambda *_: None))

    def test_digest_covers_upcoming_discounts_and_watchlist(self):
        import scheduled_research as sr
        self.db.upsert_radar_item({"kind": "plugin", "name": "SoonPlug",
                                   "status": "upcoming", "official_url": "https://a.dev/soon"})
        self.db.upsert_radar_item({"kind": "plugin", "name": "SalePlug",
                                   "status": "discount", "discount": "40% off",
                                   "official_url": "https://a.dev/sale"})
        watched = self.db.upsert_radar_item(
            {"kind": "plugin", "name": "WatchPlug", "version": "1.0",
             "official_url": "https://a.dev/watch"})
        item = self.db.get_radar_items(q="WatchPlug")[0]
        self.db.add_watch(item["id"])
        self.db.upsert_radar_item({"kind": "plugin", "name": "WatchPlug", "version": "2.0",
                                   "official_url": "https://a.dev/watch"})
        txt = sr._radar_digest_text(self.db, top_n=5)
        self.assertIn("Upcoming plugins", txt)
        self.assertIn("Official plugin discounts", txt)
        self.assertIn("Watchlist updates", txt)
        self.assertIn("WatchPlug", txt)
        self.assertEqual(watched, "new")


if __name__ == "__main__":
    unittest.main()
