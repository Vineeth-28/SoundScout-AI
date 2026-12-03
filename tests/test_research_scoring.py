"""Tests for the composite ranking score."""

import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.research import scoring as S  # noqa: E402


class ResourceRelevanceTests(unittest.TestCase):
    def test_two_hits_is_full_match(self):
        self.assertEqual(S.resource_relevance("uk garage sample pack", ["uk garage", "sample pack"]), 1.0)

    def test_no_hits_is_zero(self):
        self.assertEqual(S.resource_relevance("nothing here", ["dubstep", "wobble"]), 0.0)

    def test_partial_match(self):
        self.assertEqual(S.resource_relevance("a dubstep pack", ["dubstep", "growl"]), 0.5)

    def test_no_keywords_is_zero(self):
        self.assertEqual(S.resource_relevance("anything", []), 0.0)


class FreshnessTests(unittest.TestCase):
    def test_unknown_date_is_none(self):
        self.assertIsNone(S.freshness_factor(None))
        self.assertIsNone(S.freshness_factor(""))
        self.assertIsNone(S.freshness_factor("not a date"))

    def test_recent_date_is_fresh(self):
        now = dt.datetime(2026, 6, 1)
        self.assertEqual(S.freshness_factor("2026-05-20", now=now), 1.0)

    def test_old_date_is_stale(self):
        now = dt.datetime(2026, 6, 1)
        self.assertEqual(S.freshness_factor("2020-01-01", now=now), 0.0)

    def test_parse_iso_with_z(self):
        self.assertIsNotNone(S.parse_date("2026-01-02T03:04:05Z"))


class RankScoreTests(unittest.TestCase):
    def test_perfect_finding_caps_at_10(self):
        self.assertLessEqual(
            S.rank_score(10, resource_match=1.0, verified=True, freshness=1.0), 10.0)

    def test_verified_beats_unverified(self):
        verified = S.rank_score(6, resource_match=0.5, verified=True)
        unverified = S.rank_score(6, resource_match=0.5, verified=False)
        self.assertGreater(verified, unverified)

    def test_resource_match_raises_score(self):
        low = S.rank_score(5, resource_match=0.0, verified=True)
        high = S.rank_score(5, resource_match=1.0, verified=True)
        self.assertGreater(high, low)

    def test_no_fabricated_freshness_is_neutral(self):
        # Unknown freshness contributes a neutral value, not a bonus or a penalty.
        neutral = S.rank_score(5, resource_match=0.0, verified=True, freshness=None)
        fresh = S.rank_score(5, resource_match=0.0, verified=True, freshness=1.0)
        self.assertLess(neutral, fresh)

    def test_score_is_bounded(self):
        self.assertEqual(S.rank_score(999, resource_match=9, verified=True, freshness=9), 10.0)
        self.assertEqual(S.rank_score(-5, resource_match=-1, verified=False, freshness=-1), 0.0)

    def test_bad_input_does_not_raise(self):
        self.assertIsInstance(S.rank_score("oops"), float)


if __name__ == "__main__":
    unittest.main()
