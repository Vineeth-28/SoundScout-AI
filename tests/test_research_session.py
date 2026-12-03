"""Session tests: finite rounds, termination, dedupe, verification, progress.

All search / extract / AI calls are fakes: no network, no API credits.
"""

import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import SoundScoutDB  # noqa: E402
from app.research.session import ResearchSession  # noqa: E402
from app.websearch.search import SearchResult  # noqa: E402


class FakeSearcher:
    def __init__(self, results, on_search=None):
        self._results = list(results)
        self.queries = []
        self.on_search = on_search

    def search(self, query, max_results=5):
        self.queries.append(query)
        if self.on_search:
            self.on_search(query)
        return self._results[:max_results]


class FakeExtractor:
    def __init__(self, pages=None, fail_urls=()):
        self._pages = pages or {}
        self._fail = set(fail_urls)
        self.calls = []

    def fetch_text(self, url):
        self.calls.append(url)
        if url in self._fail:
            raise RuntimeError("boom")
        return self._pages.get(url, "a uk garage sample pack with loops and one shots")


class FakeClient:
    """Stands in for OpenRouterClient.chat_json."""

    def __init__(self, payloads=None):
        self._payloads = list(payloads or [])
        self.calls = 0

    def chat_json(self, messages, **kwargs):
        self.calls += 1
        if not self._payloads:
            return {"title": "Default", "is_relevant": True, "relevance_score": 5}
        return self._payloads.pop(0)


GOOD = {"title": "Good Pack", "is_relevant": True, "relevance_score": 8,
        "free_status": "free", "price": "Free"}


def results(n, host="example.com"):
    return [SearchResult(title=f"Pack {i}", url=f"https://{host}/{i}", snippet=f"s{i}")
            for i in range(n)]


class _TempDB:
    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="ss_session_")
        self.db = SoundScoutDB(os.path.join(self.dir, "t.db"))

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def make_session(tdb, searcher, extractor=None, client=None, **kwargs):
    kwargs.setdefault("categories", ["UK Garage"])
    kwargs.setdefault("rounds", 1)
    kwargs.setdefault("duration", 900)
    kwargs.setdefault("max_pages", 5)
    return ResearchSession(
        tdb.db, client or FakeClient([GOOD]), searcher, extractor or FakeExtractor(),
        **kwargs,
    )


class FiniteRoundsTests(unittest.TestCase):
    def setUp(self):
        self.t = _TempDB()

    def tearDown(self):
        self.t.close()

    def test_runs_exactly_the_configured_rounds(self):
        searcher = FakeSearcher(results(1))
        s = make_session(self.t, searcher, client=FakeClient([GOOD, GOOD]),
                         rounds=2, categories=["UK Garage", "Dubstep"])
        summary = s.run()
        self.assertEqual(summary["rounds_run"], 2)
        self.assertEqual(len(searcher.queries), 2)
        self.assertEqual(summary["state"], "Completed")

    def test_queries_are_category_specific(self):
        searcher = FakeSearcher(results(1))
        s = make_session(self.t, searcher, client=FakeClient([GOOD, GOOD]),
                         rounds=2, categories=["UK Garage", "Dubstep"])
        s.run()
        self.assertEqual(
            searcher.queries,
            ["UK garage sample pack", "dubstep sample pack"],
        )

    def test_no_more_rounds_than_targets(self):
        searcher = FakeSearcher(results(1))
        s = make_session(self.t, searcher, client=FakeClient([GOOD] * 5),
                         rounds=99, categories=["UK Garage"])
        s.run()
        self.assertEqual(len(searcher.queries), 1)


class TerminationTests(unittest.TestCase):
    def setUp(self):
        self.t = _TempDB()

    def tearDown(self):
        self.t.close()

    def test_stop_request_ends_session_and_is_recorded(self):
        db = self.t.db

        def request_stop(_query):
            db.request_stop()

        searcher = FakeSearcher(results(1), on_search=request_stop)
        s = make_session(self.t, searcher, client=FakeClient([GOOD]),
                         rounds=3, categories=["UK Garage", "Dubstep", "Trap"])
        summary = s.run()
        self.assertEqual(summary["state"], "Stopped")
        self.assertTrue(summary["stopped"])
        self.assertEqual(db.get_status()["state"], "Stopped")
        # Only the first round was entered; no further rounds ran.
        self.assertEqual(summary["rounds_run"], 1)

    def test_time_limit_terminates_early(self):
        class Clock:
            def __init__(self):
                self.t = 0

            def __call__(self):
                v = self.t
                self.t += 6
                return v

        searcher = FakeSearcher(results(1))
        s = make_session(self.t, searcher, client=FakeClient([GOOD] * 5),
                         rounds=10, duration=10, categories=["UK Garage", "Dubstep", "Trap"],
                         clock=Clock())
        summary = s.run()
        self.assertTrue(summary["time_limit_reached"])
        self.assertLess(summary["rounds_run"], 3)

    def test_completed_session_does_not_restart_or_spawn_threads(self):
        searcher = FakeSearcher(results(1))
        before = threading.active_count()
        s = make_session(self.t, searcher, client=FakeClient([GOOD, GOOD]),
                         rounds=2, categories=["UK Garage", "Dubstep"])
        summary = s.run()
        self.assertEqual(summary["rounds_run"], 2)
        self.assertEqual(len(searcher.queries), 2)          # no extra rounds
        self.assertEqual(threading.active_count(), before)  # nothing spawned
        time.sleep(0.05)
        self.assertEqual(self.t.db.get_status()["state"], "Completed")


class NoAutoStartTests(unittest.TestCase):
    def setUp(self):
        self.t = _TempDB()

    def tearDown(self):
        self.t.close()

    def test_constructing_a_session_does_not_start_research(self):
        searcher = FakeSearcher(results(1))
        make_session(self.t, searcher, client=FakeClient([GOOD]))
        # Nothing ran: no searches, no findings, not running.
        self.assertEqual(searcher.queries, [])
        self.assertEqual(self.t.db.count_findings(), 0)
        self.assertNotEqual(self.t.db.get_status().get("state"), "Running")

    def test_run_clears_a_stale_stop_flag(self):
        self.t.db.request_stop()
        searcher = FakeSearcher(results(1))
        s = make_session(self.t, searcher, client=FakeClient([GOOD]))
        summary = s.run()
        self.assertEqual(summary["state"], "Completed")
        self.assertEqual(self.t.db.get_status()["stop_requested"], 0)


class DedupeTests(unittest.TestCase):
    def setUp(self):
        self.t = _TempDB()

    def tearDown(self):
        self.t.close()

    def test_existing_url_is_not_reinserted(self):
        self.t.db.insert_finding(source_url="https://example.com/0", title="Existing Pack")
        searcher = FakeSearcher(results(1))  # url https://example.com/0
        s = make_session(self.t, searcher, client=FakeClient([
            {"title": "Existing Pack", "is_relevant": True, "relevance_score": 9},
        ]))
        summary = s.run()
        self.assertEqual(summary["new_findings"], 0)
        self.assertEqual(summary["duplicate"], 1)
        self.assertEqual(self.t.db.count_findings(), 1)

    def test_url_variant_is_deduped_after_normalization(self):
        self.t.db.insert_finding(source_url="https://example.com/0", title="Existing Pack")
        res = [SearchResult(title="Pack 0", url="https://www.example.com/0/", snippet="")]
        searcher = FakeSearcher(res)
        s = make_session(self.t, searcher, client=FakeClient([
            {"title": "Different Title", "is_relevant": True, "relevance_score": 9},
        ]))
        summary = s.run()
        self.assertEqual(summary["duplicate"], 1)
        self.assertEqual(self.t.db.count_findings(), 1)

    def test_new_finding_is_saved(self):
        searcher = FakeSearcher(results(1))
        s = make_session(self.t, searcher, client=FakeClient([GOOD]))
        summary = s.run()
        self.assertEqual(summary["new_findings"], 1)
        self.assertEqual(self.t.db.count_findings(), 1)


class VerificationAndFilterTests(unittest.TestCase):
    def setUp(self):
        self.t = _TempDB()

    def tearDown(self):
        self.t.close()

    def test_malformed_url_is_skipped_without_fetching(self):
        res = [
            SearchResult(title="Bad", url="not-a-url", snippet=""),
            SearchResult(title="Good", url="https://good.example/pack", snippet=""),
        ]
        searcher = FakeSearcher(res)
        extractor = FakeExtractor()
        s = make_session(self.t, searcher, extractor, client=FakeClient([GOOD]))
        summary = s.run()
        self.assertNotIn("not-a-url", extractor.calls)
        self.assertEqual(summary["new_findings"], 1)
        self.assertEqual(self.t.db.count_findings(), 1)

    def test_irrelevant_finding_is_rejected(self):
        searcher = FakeSearcher(results(2))
        client = FakeClient([
            {"title": "Nope", "is_relevant": False, "relevance_score": 0},
            {"title": "Keeper", "is_relevant": True, "relevance_score": 8},
        ])
        s = make_session(self.t, searcher, client=client)
        summary = s.run()
        self.assertGreaterEqual(summary["rejected"], 1)
        self.assertEqual(self.t.db.count_findings(), 1)

    def test_unfetchable_page_is_not_saved(self):
        searcher = FakeSearcher(results(1))
        extractor = FakeExtractor(fail_urls={"https://example.com/0"})
        s = make_session(self.t, searcher, extractor, client=FakeClient([GOOD]))
        summary = s.run()
        self.assertEqual(summary["new_findings"], 0)
        self.assertEqual(self.t.db.count_findings(), 0)


class ProgressReportingTests(unittest.TestCase):
    def setUp(self):
        self.t = _TempDB()

    def tearDown(self):
        self.t.close()

    def test_status_and_totals_reflect_the_session(self):
        searcher = FakeSearcher(results(1))
        s = make_session(self.t, searcher, client=FakeClient([GOOD, GOOD]),
                         rounds=2, categories=["UK Garage", "Dubstep"])
        s.run()
        st = self.t.db.get_status()
        self.assertEqual(st["state"], "Completed")
        self.assertEqual(st["round_number"], 2)
        self.assertEqual(st["total_rounds"], 2)
        self.assertEqual(st["phase"], "finished")
        self.assertEqual(st["rounds_limit"], 2)
        self.assertEqual(st["duration_limit"], 900)

        totals = self.t.db.get_run_totals(st["run_id"])
        self.assertEqual(totals["rounds_finished"], 2)
        self.assertEqual(totals["fetched"], 2)
        self.assertGreaterEqual(totals["accepted"], 2)

    def test_rounds_are_recorded_in_history(self):
        searcher = FakeSearcher(results(1))
        s = make_session(self.t, searcher, client=FakeClient([GOOD, GOOD]),
                         rounds=2, categories=["UK Garage", "Dubstep"])
        summary = s.run()
        runs = self.t.db.get_runs_for_run_id(summary["run_id"])
        self.assertEqual(len(runs), 2)
        self.assertTrue(all(r["status"] == "Completed" for r in runs))


class CliHelperTests(unittest.TestCase):
    def test_resolve_duration(self):
        from scripts import research_session as rs

        class Args:
            duration = None
            duration_minutes = 5

        self.assertEqual(rs._resolve_duration(Args(), {"duration_minutes": 15}), 300)

        class Args2:
            duration = 111
            duration_minutes = None

        self.assertEqual(rs._resolve_duration(Args2(), {"duration_minutes": 15}), 111)


if __name__ == "__main__":
    unittest.main()
