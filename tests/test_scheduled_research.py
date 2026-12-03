"""Priority-4 scheduler tests: retry limit, lock/config short-circuit, deadline."""

import os
import shutil
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
os.environ.setdefault("OPENROUTER_API_KEY", "test-key")

import scheduled_research as sr  # noqa: E402


class ScheduledResearchTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="ss_sched_")
        os.environ["OPENROUTER_API_KEY"] = "test-key"
        os.environ["SOUNDSCOUT_BUDGET_FILE"] = os.path.join(self.dir, "budget.json")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _args(self, **kw):
        base = dict(rounds=1, duration_minutes=1, categories="", max_results=1,
                    max_pages=1, max_findings=1, retries=2, backoff=0, max_minutes=480,
                    ignore_deadline=True, report=False, notify=False, dry_run=True,
                    db=os.path.join(self.dir, "t.db"))
        base.update(kw)
        return SimpleNamespace(**base)

    def _run(self, side_effect, **kw):
        calls = []
        with mock.patch.object(sr, "_run_session",
                               side_effect=lambda *a, **k: (calls.append(a[1]) or side_effect(a[1]))), \
             mock.patch.object(sr.time, "sleep"):
            rc = sr.run(self._args(**kw))
        return rc, calls

    def test_success_first_attempt(self):
        rc, calls = self._run(lambda n: 0)
        self.assertEqual(rc, 0)
        self.assertEqual(calls, [1])

    def test_retries_then_succeeds(self):
        seq = [1, 1, 0]
        rc, calls = self._run(lambda n: seq.pop(0))
        self.assertEqual(rc, 0)
        self.assertEqual(calls, [1, 2, 3])

    def test_gives_up_after_retry_limit(self):
        rc, calls = self._run(lambda n: 1)
        self.assertEqual(rc, 1)
        self.assertEqual(len(calls), 3)  # first + 2 retries, never more

    def test_locked_does_not_retry(self):
        rc, calls = self._run(lambda n: 3)
        self.assertEqual(rc, 3)
        self.assertEqual(len(calls), 1)

    def test_config_error_does_not_retry(self):
        rc, calls = self._run(lambda n: 2)
        self.assertEqual(rc, 2)
        self.assertEqual(len(calls), 1)

    def test_zero_retries_runs_once(self):
        rc, calls = self._run(lambda n: 1, retries=0)
        self.assertEqual(rc, 1)
        self.assertEqual(len(calls), 1)


class SummaryAndWeeklyTests(unittest.TestCase):
    """Priority-4 : best-discoveries summary + weekly report mode."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="ss_sched2_")
        os.environ["OPENROUTER_API_KEY"] = "test-key"
        os.environ["SOUNDSCOUT_BUDGET_FILE"] = os.path.join(self.dir, "budget.json")
        self.findings = [
            {"title": "Deep Dub pack", "free_status": "free", "price": "Free",
             "genre": "Dubstep", "category": "Sample Packs",
             "quality_score": 5.0, "relevance_score": 8.0,
             "source_url": "https://ex/1", "verified": 1},
            {"title": "Serum Growls", "free_status": "paid", "price": "$20",
             "genre": "Riddim", "category": "Serum Presets",
             "quality_score": 7.0, "relevance_score": 6.0,
             "source_url": "https://ex/2", "verified": 1},
        ]

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _fake_db(self):
        db = mock.MagicMock()
        db.get_findings_between = lambda *a, **k: list(self.findings)
        return db

    def test_ranked_findings_orders_by_quality_then_relevance(self):
        all_f, ranked = sr._ranked_findings(self._fake_db(), "a", "b", 5)
        self.assertEqual(len(all_f), 2)
        self.assertEqual(ranked[0]["title"], "Serum Growls")  # quality 7 > 5

    def test_ranked_findings_limits_to_top_n(self):
        _, ranked = sr._ranked_findings(self._fake_db(), "a", "b", 1)
        self.assertEqual(len(ranked), 1)

    def test_best_discoveries_text_lists_titles_and_urls(self):
        _, ranked = sr._ranked_findings(self._fake_db(), "a", "b", 5)
        text = sr._best_discoveries_text(ranked)
        self.assertIn("Serum Growls", text)
        self.assertIn("https://ex/2", text)
        self.assertIn("paid · $20", text)
        self.assertIn("genre: Riddim", text)

    def test_best_discoveries_text_empty(self):
        self.assertIn("No new findings", sr._best_discoveries_text([]))

    def test_night_run_sends_no_notification(self):
        """The 00:00 research run must be silent (no overnight Telegram message)."""
        sent = []
        fake_gen = mock.MagicMock()
        fake_gen.return_value.generate_daily_report.return_value = ("/tmp/d.md", "/tmp/d.html")
        fake_gen.return_value._ist_day_bounds.return_value = ("a", "b")
        fake_notifier = mock.MagicMock()
        fake_notifier.return_value.send.side_effect = lambda s, b: sent.append((s, b))
        args = SimpleNamespace(rounds=1, duration_minutes=1, categories="", max_results=1,
                               max_pages=1, max_findings=1, retries=2, backoff=0,
                               max_minutes=480, ignore_deadline=True, report=True,
                               notify=True, dry_run=True, weekly=False, summary_top_n=5,
                               db=os.path.join(self.dir, "t.db"))
        with mock.patch.object(sr, "_run_session", return_value=0), \
             mock.patch.object(sr, "SoundScoutDB", side_effect=lambda *a, **k: self._fake_db()), \
             mock.patch.object(sr, "ReportGenerator", fake_gen), \
             mock.patch.object(sr, "Notifier", fake_notifier):
            rc = sr.run(args)
        self.assertEqual(rc, 0)
        self.assertEqual(sent, [], "the night run must not notify")

    def test_morning_digest_includes_best_discoveries(self):
        """The 09:00 digest reports the findings from the previous run."""
        sent = []
        fake_notifier = mock.MagicMock()
        fake_notifier.return_value.send.side_effect = lambda s, b: sent.append((s, b))
        args = SimpleNamespace(weekly=False, daily=True, summary_top_n=5,
                               db=os.path.join(self.dir, "t.db"))
        with mock.patch.object(sr, "SoundScoutDB", side_effect=lambda *a, **k: self._fake_db()), \
             mock.patch.object(sr, "_report_notifier", return_value=fake_notifier.return_value), \
             mock.patch.object(sr.ReportGenerator, "_ist_day_bounds", return_value=("a", "b")):
            rc = sr.run_digest(args)
        self.assertEqual(rc, 0)
        self.assertTrue(sent)
        subject, body = sent[0]
        self.assertIn("New discoveries today", body)
        self.assertIn("Serum Growls", body)
        self.assertIn("OpenRouter", body)

    def test_weekly_mode_generates_report_and_notifies(self):
        sent = []
        fake_gen = mock.MagicMock()
        fake_gen.return_value.generate_weekly_report.return_value = ("/tmp/w.md", "/tmp/w.html")
        fake_gen.return_value._ist_day_bounds.return_value = ("a", "b")
        fake_notifier = mock.MagicMock()
        fake_notifier.return_value.send.side_effect = lambda s, b: sent.append((s, b))
        args = SimpleNamespace(notify=True, weekly=True, summary_top_n=5,
                               db=os.path.join(self.dir, "t.db"))
        with mock.patch.object(sr, "SoundScoutDB", side_effect=lambda *a, **k: self._fake_db()), \
             mock.patch.object(sr, "ReportGenerator", fake_gen), \
             mock.patch.object(sr, "Notifier", fake_notifier), \
             mock.patch.object(sr, "_run_session") as ses:
            rc = sr.run(args)
        self.assertEqual(rc, 0)
        ses.assert_not_called()  # weekly mode must NOT run research
        self.assertTrue(sent)
        self.assertIn("weekly", sent[0][0].lower())
        self.assertIn("Best discoveries", sent[0][1])


if __name__ == "__main__":
    unittest.main()
