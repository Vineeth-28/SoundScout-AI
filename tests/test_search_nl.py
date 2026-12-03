"""Tests for the deterministic NL discovery search (Increment B)."""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app import search  # noqa: E402


class InterpretTests(unittest.TestCase):
    def test_genre_and_category_extraction(self):
        p = search.interpret("raw gritty analog bass for UKG")
        self.assertIn("UK Garage", p["genres"])
        self.assertIn("Gritty Bass Samples", p["categories"])
        self.assertIn("Analog Bass Samples", p["categories"])
        self.assertIn("gritty", p["keywords"])

    def test_free_flag(self):
        self.assertTrue(search.interpret("free serum presets")["free"])
        self.assertFalse(search.interpret("dark trap presets")["free"])

    def test_riddim_one_shots(self):
        p = search.interpret("Riddim bass one-shots")
        self.assertIn("Riddim", p["genres"])
        self.assertIn("One-Shots", p["categories"])

    def test_empty_query(self):
        p = search.interpret("")
        self.assertEqual(p["genres"], [])
        self.assertEqual(p["categories"], [])
        self.assertEqual(p["keywords"], [])


class RankTests(unittest.TestCase):
    def _findings(self):
        return [
            {"title": "UKG Gritty Bass Pack", "category": "Gritty Bass Samples",
             "genre": "UK Garage", "description": "raw gritty analog bass",
             "quality_score": 5.0, "relevance_score": 8.0, "free_status": "free"},
            {"title": "Ambient Pad Library", "category": "Sample Packs",
             "genre": "", "description": "lush pads", "quality_score": 9.0,
             "relevance_score": 9.0, "free_status": "paid"},
        ]

    def test_relevant_ranks_first_and_irrelevant_dropped(self):
        parsed = search.interpret("raw gritty analog bass for UKG")
        ranked = search.rank(self._findings(), parsed)
        self.assertEqual(len(ranked), 1)
        self.assertEqual(ranked[0]["title"], "UKG Gritty Bass Pack")
        self.assertGreater(ranked[0]["_nl_score"], 0)

    def test_genre_only_match_scores(self):
        parsed = search.interpret("dubstep")
        rows = [{"title": "X", "category": "Sample Packs", "genre": "Dubstep",
                 "description": "", "quality_score": 0, "relevance_score": 0}]
        ranked = search.rank(rows, parsed)
        self.assertEqual(len(ranked), 1)

    def test_no_signals_no_results(self):
        ranked = search.rank(self._findings(), search.interpret(""))
        self.assertEqual(ranked, [])


class NewResourceTypesTests(unittest.TestCase):
    def test_one_shots_and_fx_present(self):
        from app.research.topics import list_resource_types
        rts = list_resource_types()
        self.assertIn("One-Shots", rts)
        self.assertIn("FX", rts)


if __name__ == "__main__":
    unittest.main()
