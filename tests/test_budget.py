"""Weekly API budget guard tests (mocked, no network, no credit spend)."""

import datetime as dt
import os
import shutil
import sys
import tempfile
import unittest
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app.research import budget as B  # noqa: E402
from app.ai.openrouter_client import BudgetExceededError, OpenRouterClient  # noqa: E402

IST = B.IST


class CostEstimateTests(unittest.TestCase):
    def test_configured_model_pricing(self):
        # 1M input + 1M output tokens for the configured model.
        cost = B.cost_usd("deepseek/deepseek-v4.1-flash", 1_000_000, 1_000_000)
        self.assertAlmostEqual(cost, 0.0505 + 0.48, places=6)

    def test_unknown_model_uses_conservative_fallback(self):
        cost = B.cost_usd("does-not/exist", 1_000_000, 1_000_000)
        self.assertGreaterEqual(cost, 1.0)  # deliberately expensive fallback

    def test_estimate_tokens_rounds_up(self):
        self.assertEqual(B.estimate_tokens("a" * 4), 1)
        self.assertEqual(B.estimate_tokens("a" * 5), 2)
        self.assertEqual(B.estimate_tokens(""), 0)

    def test_a_single_realistic_call_is_a_small_fraction_of_a_rupee(self):
        # ~1600 prompt + ~400 completion tokens.
        cost = B.cost_usd("deepseek/deepseek-v4.1-flash", 1600, 400)
        self.assertLess(cost * B.usd_inr_rate(), 0.05)  # < 5 paise


class WeekKeyTests(unittest.TestCase):
    def test_week_key_format(self):
        key = B.week_key(dt.datetime(2026, 12, 3, tzinfo=IST))
        self.assertRegex(key, r"^\d{4}-W\d{2}$")

    def test_same_week_same_key(self):
        a = B.week_key(dt.datetime(2026, 12, 1, tzinfo=IST))
        b = B.week_key(dt.datetime(2026, 12, 6, tzinfo=IST))
        self.assertEqual(a, b)

    def test_next_week_differs(self):
        a = B.week_key(dt.datetime(2026, 12, 6, tzinfo=IST))
        b = B.week_key(dt.datetime(2026, 12, 14, tzinfo=IST))
        self.assertNotEqual(a, b)


class WeeklyBudgetTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="ss_budget_")
        self.path = os.path.join(self.dir, "budget.json")
        self.now = dt.datetime(2026, 12, 3, 12, 0, tzinfo=IST)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _budget(self, usd=1.0):
        return B.WeeklyBudget(path=self.path, budget_usd=usd, now=self.now)

    def test_starts_empty_and_not_exhausted(self):
        b = self._budget()
        self.assertEqual(b.spent_usd, 0.0)
        self.assertFalse(b.exhausted())
        self.assertAlmostEqual(b.remaining_usd, 1.0)

    def test_record_accumulates_and_persists(self):
        b = self._budget()
        b.record(1000, 500, model="deepseek/deepseek-v4.1-flash")
        self.assertGreater(b.spent_usd, 0)
        self.assertEqual(b.calls, 1)
        # reload from disk
        b2 = self._budget()
        self.assertEqual(round(b2.spent_usd, 8), round(b.spent_usd, 8))
        self.assertEqual(b2.calls, 1)

    def test_exhausted_when_spend_reaches_cap(self):
        b = B.WeeklyBudget(path=self.path, budget_usd=0.00001, now=self.now)
        self.assertFalse(b.exhausted())
        b.record(1000, 500, model="deepseek/deepseek-v4.1-flash")
        self.assertTrue(b.exhausted())
        self.assertEqual(b.remaining_usd, 0.0)
        self.assertFalse(b.can_afford(0.0001))

    def test_new_week_resets_the_bucket(self):
        b = self._budget()
        b.record(1000, 500)
        self.assertGreater(b.spent_usd, 0)
        next_week = dt.datetime(2026, 12, 14, 12, 0, tzinfo=IST)
        b2 = B.WeeklyBudget(path=self.path, budget_usd=1.0, now=next_week)
        self.assertEqual(b2.spent_usd, 0.0)
        self.assertEqual(b2.calls, 0)

    def test_summary_line_mentions_weekly_budget(self):
        b = self._budget()
        b.record(1000, 500)
        line = b.summary_line()
        self.assertIn("Weekly API budget", line)
        self.assertIn("remaining", line)


class ClientGuardTests(unittest.TestCase):
    def _client(self):
        return OpenRouterClient(api_key="test-key")

    def test_guard_false_blocks_the_call_without_network(self):
        c = self._client()
        c.guard = lambda: False
        with self.assertRaises(BudgetExceededError):
            c.chat([{"role": "user", "content": "hi"}])

    def test_record_usage_uses_openrouter_usage_field(self):
        c = self._client()
        c._record_usage({"usage": {"prompt_tokens": 100, "completion_tokens": 40}},
                        [{"role": "user", "content": "x" * 400}], "hello")
        self.assertEqual(c.usage["prompt_tokens"], 100)
        self.assertEqual(c.usage["completion_tokens"], 40)
        self.assertEqual(c.usage["calls"], 1)

    def test_record_usage_estimates_when_usage_missing(self):
        c = self._client()
        c._record_usage({}, [{"role": "user", "content": "x" * 400}], "y" * 40)
        self.assertEqual(c.usage["prompt_tokens"], 100)   # 400/4
        self.assertEqual(c.usage["completion_tokens"], 10)  # 40/4


class SchedulePlanTests(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import scheduled_research as sr  # noqa: E402
        self.sr = sr

    def _args(self, **kw):
        base = dict(rounds=None, duration_minutes=None)
        base.update(kw)
        return SimpleNamespace(**base)

    def test_weekday_plan_is_15_minutes(self):
        # 2026-12-03 is a Thursday.
        rounds, minutes, sat = self.sr._scheduled_plan(
            self._args(), now=dt.datetime(2026, 12, 3, tzinfo=IST))
        self.assertFalse(sat)
        self.assertEqual(minutes, 15)
        self.assertEqual(rounds, 3)

    def test_saturday_plan_is_60_minutes(self):
        # 2026-12-05 is a Saturday.
        rounds, minutes, sat = self.sr._scheduled_plan(
            self._args(), now=dt.datetime(2026, 12, 5, tzinfo=IST))
        self.assertTrue(sat)
        self.assertEqual(minutes, 60)
        self.assertEqual(rounds, 6)

    def test_explicit_override_wins(self):
        rounds, minutes, _ = self.sr._scheduled_plan(
            self._args(rounds=1, duration_minutes=2),
            now=dt.datetime(2026, 12, 5, tzinfo=IST))
        self.assertEqual(rounds, 1)
        self.assertEqual(minutes, 2)


class SessionBudgetTests(unittest.TestCase):
    """A session must refuse to run any round once the weekly budget is spent."""

    def setUp(self):
        from unittest import mock
        self.mock = mock
        self.dir = tempfile.mkdtemp(prefix="ss_sessbudget_")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _session(self, budget):
        from app.research.session import ResearchSession
        db = self.mock.MagicMock()
        db.get_status.return_value = {"stop_requested": 0}
        client = self.mock.MagicMock()
        client.usage = {"prompt_tokens": 0, "completion_tokens": 0, "calls": 0}
        client.model = "deepseek/deepseek-v4.1-flash"
        return ResearchSession(
            db=db, client=client, searcher=self.mock.MagicMock(),
            extractor=self.mock.MagicMock(), rounds=3, budget=budget,
        )

    def test_exhausted_budget_stops_before_any_round(self):
        b = B.WeeklyBudget(path=os.path.join(self.dir, "b.json"),
                           budget_usd=0.0, now=dt.datetime(2026, 12, 3, tzinfo=IST))
        session = self._session(b)
        summary = session.run()
        self.assertEqual(summary["state"], "Stopped")
        self.assertTrue(summary["budget_exhausted"])
        self.assertEqual(summary["rounds_run"], 0)
        self.assertIn("budget", summary)


if __name__ == "__main__":
    unittest.main()
