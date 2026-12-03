"""Tests for external sound-search sources (Freesound / Looperman)."""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app import sound_sources as ss  # noqa: E402


class BuildUrlTests(unittest.TestCase):
    def test_freesound_url(self):
        self.assertEqual(
            ss.build_url("freesound", "uk garage bass"),
            "https://freesound.org/search/?q=uk+garage+bass",
        )

    def test_looperman_url(self):
        self.assertEqual(
            ss.build_url("looperman", "riddim"),
            "https://www.looperman.com/loops/search?query=riddim",
        )

    def test_query_is_preserved_and_encoded(self):
        url = ss.build_url("freesound", "reese bass & sub")
        self.assertIn("reese+bass+%26+sub", url)
        self.assertNotIn(" ", url)

    def test_special_characters_do_not_break_the_url(self):
        url = ss.build_url("looperman", "808/909 \"one shot\"")
        self.assertTrue(url.startswith("https://www.looperman.com/loops/search?query="))
        self.assertNotIn('"', url)

    def test_empty_query_returns_search_page(self):
        self.assertEqual(ss.build_url("freesound", ""),
                         "https://freesound.org/search/?q=")
        self.assertEqual(ss.build_url("looperman", "   "),
                         "https://www.looperman.com/loops/search?query=")

    def test_unknown_site_raises(self):
        with self.assertRaises(ValueError):
            ss.build_url("warezsite", "kick")

    def test_only_two_external_sources(self):
        self.assertEqual(set(ss.SITES), {"freesound", "looperman"})

    def test_no_api_key_or_secret_in_sources(self):
        blob = " ".join(ss.SITES.values()).lower()
        for bad in ("token", "api_key", "apikey", "secret"):
            self.assertNotIn(bad, blob)


class CategoriesTests(unittest.TestCase):
    def test_expected_categories_present(self):
        labels = [c["label"] for c in ss.categories()]
        for expected in ("Bass", "Growls", "Reese", "Wobble", "UKG", "Dubstep",
                         "Riddim", "One Shots", "FX", "Drum Loops", "Analog Synths"):
            self.assertIn(expected, labels)

    def test_every_category_builds_a_url(self):
        for cat in ss.categories():
            self.assertTrue(ss.build_url("freesound", cat["query"]).startswith("https://"))


if __name__ == "__main__":
    unittest.main()
