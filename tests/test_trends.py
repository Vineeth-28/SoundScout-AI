"""Phase-6 tests: Splice chart parsing, trend score, spotlight, snapshots.

Pure/mocked — no network. The DB parts use a temp database.
"""

import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app.trends import splice  # noqa: E402
from app.database import SoundScoutDB  # noqa: E402

FIXTURE = """
<ul class="chart-list">
  <li class="row">
    <div class="chart-row-rank"><p>1</p>
      <span class="change"><svg><title>Moved up in chart</title></svg>
      <span class="change-numbers svelte-1dco2yf">2</span></span></div>
    <a data-qa="0-pack-chartrow-link" href="/sounds/packs/dharma-studio/kshmr-vol-5"></a>
    <div class="chart-row-info"><p id="0-pack-chartrow">Sounds of KSHMR Vol 5</p>
      <p>by Dharma Studio</p></div>
    <p class="chart-row-info-centered">1019
      samples</p><p class="chart-row-info-centered visually-hidden">3
      presets</p>
  </li>
  <li class="row">
    <div class="chart-row-rank"><p>2</p>
      <span class="change"><svg><title>Moved down in chart</title></svg>
      <span class="change-numbers svelte-1dco2yf">1</span></span></div>
    <a data-qa="1-pack-chartrow-link" href="/sounds/packs/91vocals/speed-garage-rush"></a>
    <div class="chart-row-info"><p id="1-pack-chartrow">Speed Garage Rush</p>
      <p>by 91Vocals</p></div>
    <p class="chart-row-info-centered">546
      samples</p><p class="chart-row-info-centered visually-hidden">0
      presets</p>
  </li>
  <li class="row">
    <div class="chart-row-rank"><p>3</p></div>
    <a data-qa="2-pack-chartrow-link" href="/sounds/packs/x/no-move"></a>
    <div class="chart-row-info"><p id="2-pack-chartrow">No Move Pack</p>
      <p>by Someone</p></div>
  </li>
</ul>
"""


class ParseChartTests(unittest.TestCase):
    def test_parses_rows_with_creator_samples_presets_direction(self):
        rows = splice.parse_chart(FIXTURE, "packs")
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["rank"], 1)
        self.assertEqual(rows[0]["name"], "Sounds of KSHMR Vol 5")
        self.assertEqual(rows[0]["creator"], "Dharma Studio")
        self.assertEqual(rows[0]["samples"], 1019)
        self.assertEqual(rows[0]["presets"], 3)
        self.assertEqual(rows[0]["direction"], "up")
        self.assertEqual(rows[0]["delta"], 2)
        self.assertTrue(rows[0]["url"].startswith("https://splice.com/sounds/packs/"))

    def test_direction_scoped_per_row(self):
        rows = splice.parse_chart(FIXTURE, "packs")
        self.assertEqual(rows[1]["direction"], "down")
        self.assertEqual(rows[1]["delta"], 1)
        self.assertEqual(rows[2]["direction"], "same")

    def test_empty_html_yields_nothing(self):
        self.assertEqual(splice.parse_chart("", "packs"), [])
        self.assertEqual(splice.parse_chart("<html>nope</html>", "packs"), [])


class TrendScoreTests(unittest.TestCase):
    def test_top_rank_up_beats_lower_rank(self):
        self.assertGreater(splice.trend_score(1, "up", 2, 50),
                           splice.trend_score(10, "up", 0, 50))

    def test_direction_moves_score(self):
        up = splice.trend_score(5, "up", 3, 50)
        same = splice.trend_score(5, "same", 0, 50)
        down = splice.trend_score(5, "down", 3, 50)
        self.assertGreater(up, same)
        self.assertGreater(same, down)


class SpotlightTests(unittest.TestCase):
    def test_keyword_match_labels_rows(self):
        rows = splice.parse_chart(FIXTURE, "packs")
        spot = splice.spotlight(rows)
        self.assertIn("UK Garage", spot)  # "speed garage" keyword
        self.assertTrue(spot["UK Garage"][0]["matched"])

    def test_no_match_returns_empty(self):
        self.assertEqual(splice.spotlight([{"name": "Ambient Pad", "creator": ""}]), {})


class GenreLabelTests(unittest.TestCase):
    def test_genre_for_matches(self):
        self.assertEqual(splice.genre_for("Speed Garage Rush", "91Vocals"), "UK Garage")
        self.assertEqual(splice.genre_for("Riddim Growler", "X"), "Riddim")
        self.assertEqual(splice.genre_for("ATLANTA TYPE BEATS - DARK TRAP", ""), "Trap")

    def test_genre_for_unknown_is_empty(self):
        self.assertEqual(splice.genre_for("Ambient Pad", "Y"), "")

    def test_annotate_genres(self):
        out = splice.annotate_genres([{"name": "Speed Garage Rush", "creator": ""},
                                      {"name": "Ambient Pad", "creator": ""}])
        self.assertEqual(out[0]["genre"], "UK Garage")
        self.assertEqual(out[1]["genre"], "")


class TopicCoverageTests(unittest.TestCase):
    def test_phase6_resource_types_present(self):
        from app.research.topics import list_resource_types
        rts = list_resource_types()
        self.assertIn("Drum Loops & Percussion", rts)
        self.assertIn("Sub & Reese Bass", rts)


class CollectTests(unittest.TestCase):
    def test_collect_skips_failed_fetch(self):
        def boom(url):
            raise RuntimeError("offline")
        self.assertEqual(splice.collect(["packs"], fetcher=boom), {})

    def test_collect_scores_rows(self):
        data = splice.collect(["packs"], fetcher=lambda url: FIXTURE)
        self.assertIn("packs", data)
        self.assertIn("score", data["packs"][0])


class SnapshotDbTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="ss_trends_")
        self.db = SoundScoutDB(os.path.join(self.dir, "t.db"))

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _rows(self):
        return splice.collect(["packs"], fetcher=lambda url: FIXTURE)["packs"]

    def test_save_and_read_latest(self):
        n = self.db.save_trend_snapshot(self._rows(), chart="packs",
                                        snapshot_date="2026-12-06")
        self.assertEqual(n, 3)
        latest = self.db.get_latest_trends("splice", "packs")
        self.assertTrue(latest["available"])
        self.assertEqual(latest["snapshot_date"], "2026-12-06")
        self.assertEqual(latest["rows"][0]["name"], "Sounds of KSHMR Vol 5")

    def test_idempotent_per_date(self):
        self.db.save_trend_snapshot(self._rows(), chart="packs", snapshot_date="2026-12-06")
        self.db.save_trend_snapshot(self._rows(), chart="packs", snapshot_date="2026-12-06")
        self.assertEqual(len(self.db.get_trend_rows("2026-12-06", chart="packs")), 3)

    def test_no_snapshot_is_unavailable(self):
        self.assertFalse(self.db.get_latest_trends("splice", "packs")["available"])

    def test_first_snapshot_has_no_new_markers(self):
        self.db.save_trend_snapshot(self._rows(), chart="packs", snapshot_date="2026-12-06")
        latest = self.db.get_latest_trends("splice", "packs")
        self.assertFalse(latest["has_previous"])
        self.assertTrue(all(r["is_new"] is False for r in latest["rows"]))

    def test_new_entrant_marker(self):
        def row(rank, name):
            return {"rank": rank, "name": name, "creator": "", "samples": 1,
                    "presets": 0, "direction": "same", "delta": 0, "score": 0,
                    "url": "https://splice.com/x"}
        self.db.save_trend_snapshot([row(1, "A"), row(2, "B")],
                                    chart="packs", snapshot_date="2026-11-29")
        self.db.save_trend_snapshot([row(1, "C"), row(2, "A")],
                                    chart="packs", snapshot_date="2026-12-06")
        latest = self.db.get_latest_trends("splice", "packs")
        self.assertTrue(latest["has_previous"])
        by_name = {r["name"]: r for r in latest["rows"]}
        self.assertTrue(by_name["C"]["is_new"])
        self.assertFalse(by_name["A"]["is_new"])

    def test_week_over_week_movement(self):
        def row(rank, name):
            return {"rank": rank, "name": name, "creator": "", "samples": 1,
                    "presets": 0, "direction": "same", "delta": 0, "score": 0,
                    "url": "https://splice.com/x"}
        # Last week: A #1, B #2.  This week they swap: B #1, A #2.
        self.db.save_trend_snapshot([row(1, "A"), row(2, "B")],
                                    chart="packs", snapshot_date="2026-11-29")
        self.db.save_trend_snapshot([row(1, "B"), row(2, "A")],
                                    chart="packs", snapshot_date="2026-12-06")
        latest = self.db.get_latest_trends("splice", "packs")
        top = latest["rows"][0]
        self.assertEqual(top["name"], "B")
        self.assertEqual(top["prev_rank"], 2)
        self.assertEqual(top["wow"], 1)  # moved up one place


class PackQueryTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="ss_packq_")
        self.db = SoundScoutDB(os.path.join(self.dir, "p.db"))

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_pack_only_excludes_non_library_categories(self):
        self.db.insert_finding(source_url="https://a", title="A pack",
                               category="Sample Packs", verified=1)
        self.db.insert_finding(source_url="https://b", title="Some news",
                               category="general", verified=1)
        packs = self.db.query_findings(pack_only=True)
        titles = [f["title"] for f in packs]
        self.assertIn("A pack", titles)
        self.assertNotIn("Some news", titles)

    def test_creator_filter(self):
        self.db.insert_finding(source_url="https://c", title="Serum growls",
                               category="Serum Presets", producer="Ghost Syndicate",
                               verified=1)
        self.db.insert_finding(source_url="https://d", title="Other",
                               category="Sample Packs", producer="Someone", verified=1)
        packs = self.db.query_findings(pack_only=True, creator="Ghost")
        self.assertEqual([f["title"] for f in packs], ["Serum growls"])


if __name__ == "__main__":
    unittest.main()
