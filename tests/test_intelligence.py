"""Priority-5 unit tests for the music-intelligence normalisers."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.research import intelligence as intel  # noqa: E402


class NormalizerTests(unittest.TestCase):
    def test_tags_filtered_to_vocabulary(self):
        self.assertEqual(
            intel.normalize_tags(["gritty", "HEAVY", "not-a-tag", "Gritty"]),
            ["Gritty", "Heavy"])
        self.assertEqual(intel.normalize_tags("dark, metallic, bogus"),
                         ["Dark", "Metallic"])
        self.assertEqual(intel.normalize_tags(None), [])
        self.assertEqual(intel.normalize_tags([]), [])

    def test_sound_category_and_genre(self):
        self.assertEqual(intel.normalize_sound_category("growl bass"), "Growl Bass")
        self.assertEqual(intel.normalize_sound_category("bogus"), "")
        self.assertEqual(intel.normalize_sound_category(None), "")
        self.assertEqual(intel.normalize_genre("uk garage"), "UK Garage")
        self.assertEqual(intel.normalize_genre("house"), "")

    def test_tristate_never_assumes(self):
        self.assertEqual(intel.normalize_tristate("yes"), "yes")
        self.assertEqual(intel.normalize_tristate(True), "yes")
        self.assertEqual(intel.normalize_tristate("no"), "no")
        self.assertEqual(intel.normalize_tristate("maybe"), "unknown")
        self.assertEqual(intel.normalize_tristate(None), "unknown")

    def test_license_never_invented(self):
        self.assertEqual(intel.normalize_license("Royalty-free"), "Royalty-free")
        self.assertEqual(intel.normalize_license(""), "")
        self.assertEqual(intel.normalize_license("N/A"), "")
        self.assertEqual(intel.normalize_license(None), "")

    def test_count_parsing(self):
        self.assertEqual(intel.normalize_count("450 samples"), 450)
        self.assertEqual(intel.normalize_count("1,200"), 1200)
        self.assertEqual(intel.normalize_count(0), None)
        self.assertEqual(intel.normalize_count("none"), None)
        self.assertEqual(intel.normalize_count(None), None)

    def test_quality_score_rewards_evidence_not_invention(self):
        sparse = {"relevance_score": 8.0}
        rich = {"relevance_score": 8.0, "verified": 1, "license": "Royalty-free",
                "formats": "WAV", "sample_count": 100, "royalty_free": "yes",
                "producer": "Noise Labs"}
        self.assertLess(intel.quality_score(sparse), intel.quality_score(rich))
        self.assertLessEqual(intel.quality_score(rich), 10.0)
        self.assertGreaterEqual(intel.quality_score(sparse), 0.0)

    def test_enrich_normalises_and_computes(self):
        f = intel.enrich({"title": "T", "relevance_score": 7, "verified": 1,
                          "tags": ["Gritty", "bogus"], "sound_category": "growl bass",
                          "genre": "Dubstep", "license": "N/A", "sample_count": "300"})
        self.assertEqual(f["tags"], ["Gritty"])
        self.assertEqual(f["sound_category"], "Growl Bass")
        self.assertEqual(f["genre"], "Dubstep")
        self.assertEqual(f["license"], "")
        self.assertEqual(f["sample_count"], 300)
        self.assertIn("quality_score", f)

    def test_insert_kwargs_shape_and_defaults(self):
        kw = intel.insert_kwargs({"genre": "Trap", "tags": ["Dark"], "sample_count": 5})
        self.assertEqual(kw["genre"], "Trap")
        self.assertEqual(kw["tags"], ["Dark"])
        self.assertEqual(kw["sample_count"], 5)
        self.assertEqual(kw["commercial_use"], "unknown")
        self.assertEqual(kw["royalty_free"], "unknown")
        self.assertEqual(kw["license"], "")


if __name__ == "__main__":
    unittest.main()
