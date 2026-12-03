"""Priority-5 pipeline tests: music-intelligence extraction + persistence.

Uses fakes for search/extract/model so no network or API credits are used.
"""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.ai.research_pipeline import ResearchPipeline  # noqa: E402
from app.database import SoundScoutDB  # noqa: E402
from app.websearch.search import SearchResult  # noqa: E402


class FakeSearcher:
    def __init__(self, results):
        self._results = results

    def search(self, query, max_results=5):
        return self._results[:max_results]


class FakeExtractor:
    def fetch_text(self, url):
        return "page text describing a sample pack"


class FakeClient:
    def __init__(self, payloads):
        self._payloads = list(payloads)

    def chat_json(self, messages, **kwargs):
        return self._payloads.pop(0)


class PipelineIntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="ss_p5_")
        self.db = SoundScoutDB(os.path.join(self.dir, "t.db"))

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _pipeline(self, payloads, n_results=1):
        results = [SearchResult(title=f"R{i}", url=f"https://ex.com/{i}", snippet="s")
                   for i in range(n_results)]
        return ResearchPipeline(FakeClient(payloads), db=self.db,
                                searcher=FakeSearcher(results), extractor=FakeExtractor(),
                                max_pages=n_results)

    def test_extracts_and_persists_intelligence(self):
        payload = {"title": "Grit Pack", "category": "Sample Packs", "description": "d",
                   "price": "Free", "free_status": "free", "relevance_score": 9.0,
                   "is_relevant": True, "genre": "Dubstep", "sound_category": "Growl Bass",
                   "tags": ["Gritty", "Heavy", "bogus"], "producer": "Noise Labs",
                   "formats": "WAV, MIDI", "sample_count": "450 samples",
                   "license": "Royalty-free", "commercial_use": "yes", "royalty_free": "yes"}
        findings = self._pipeline([payload]).research(
            "dubstep pack", category="Sample Packs", save=True)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["tags"], ["Gritty", "Heavy"])  # bogus dropped
        self.assertEqual(findings[0]["sound_category"], "Growl Bass")
        self.assertEqual(findings[0]["sample_count"], 450)

        row = self.db.query_findings(q="Grit Pack")[0]
        self.assertEqual(row["genre"], "Dubstep")
        self.assertEqual(row["tags"], "Gritty, Heavy")
        self.assertEqual(row["sample_count"], 450)
        self.assertEqual(row["license"], "Royalty-free")
        self.assertEqual(row["commercial_use"], "yes")
        self.assertEqual(row["royalty_free"], "yes")
        self.assertGreater(row["quality_score"], 0.0)

    def test_missing_fields_stay_unknown_not_invented(self):
        payload = {"title": "Bare", "category": "Plugins", "description": "d",
                   "price": "N/A", "free_status": "unknown", "relevance_score": 5.0,
                   "is_relevant": True}
        self._pipeline([payload]).research("plugins", category="Plugins", save=True)
        row = self.db.query_findings(q="Bare")[0]
        self.assertEqual(row["license"], "")
        self.assertEqual(row["commercial_use"], "unknown")
        self.assertEqual(row["royalty_free"], "unknown")
        self.assertIsNone(row["sample_count"])
        self.assertEqual(row["tags"], "")
        self.assertEqual(row["genre"], "")

    def test_tag_and_genre_filters(self):
        payloads = [
            {"title": "Grit A", "category": "Sample Packs", "relevance_score": 8.0,
             "is_relevant": True, "tags": ["Gritty"], "genre": "Dubstep"},
            {"title": "Clean B", "category": "Sample Packs", "relevance_score": 8.0,
             "is_relevant": True, "tags": ["Clean"], "genre": "Trap"},
        ]
        self._pipeline(payloads, n_results=2).research(
            "pack", category="Sample Packs", save=True)

        gritty = self.db.query_findings(tag="Gritty")
        self.assertTrue(gritty)
        self.assertTrue(all("Gritty" in (r["tags"] or "") for r in gritty))

        dub = self.db.query_findings(genre="Dubstep")
        self.assertTrue(dub)
        self.assertTrue(all(r["genre"] == "Dubstep" for r in dub))

    def test_quality_sort_orders_best_first(self):
        payloads = [
            {"title": "Sparse", "category": "Plugins", "relevance_score": 5.0,
             "is_relevant": True},
            {"title": "Rich", "category": "Plugins", "relevance_score": 9.0,
             "is_relevant": True, "verified": True, "license": "Royalty-free",
             "formats": "WAV", "sample_count": 100, "royalty_free": "yes"},
        ]
        self._pipeline(payloads, n_results=2).research(
            "plugins", category="Plugins", save=True)
        ordered = self.db.query_findings(category="Plugins", sort="quality")
        self.assertEqual(ordered[0]["title"], "Rich")


if __name__ == "__main__":
    unittest.main()
