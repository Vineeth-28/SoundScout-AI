"""Priority-3 database tests: bookmarks, extended filters, session grouping."""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import SoundScoutDB  # noqa: E402


class Priority3DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="ss_db3_")
        self.db = SoundScoutDB(os.path.join(self.dir, "t.db"))

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_bookmarked_defaults_off_and_toggles(self):
        self.db.insert_finding(source_url="https://a.example", title="A",
                               category="UK Garage")
        f = self.db.query_findings(q="A")[0]
        self.assertEqual(f["bookmarked"], 0)
        self.assertTrue(self.db.toggle_bookmark(f["id"]))
        self.assertEqual(self.db.count_bookmarked(), 1)
        self.assertFalse(self.db.toggle_bookmark(f["id"]))
        self.assertEqual(self.db.count_bookmarked(), 0)

    def test_toggle_missing_id_returns_none(self):
        self.assertIsNone(self.db.toggle_bookmark(123456))
        self.assertFalse(self.db.set_bookmark(123456, True))

    def test_set_bookmark_is_idempotent_no_duplicates(self):
        self.db.insert_finding(source_url="https://b.example", title="B")
        fid = self.db.query_findings(q="B")[0]["id"]
        self.assertTrue(self.db.set_bookmark(fid, True))
        self.assertTrue(self.db.set_bookmark(fid, True))  # still one row
        self.assertEqual(self.db.count_bookmarked(), 1)

    def test_query_filters_verified_and_max_price(self):
        self.db.insert_finding(source_url="https://v.example", title="V",
                               verified=1, price="9.99")
        self.db.insert_finding(source_url="https://u.example", title="U",
                               verified=0, price="Free")
        v = self.db.query_findings(verified=1)
        self.assertTrue(v)
        self.assertTrue(all(r["verified"] == 1 for r in v))
        cheap = [r["title"] for r in self.db.query_findings(max_price=10)]
        self.assertIn("V", cheap)
        self.assertNotIn("U", cheap)  # text price excluded from numeric filter

    def test_get_sessions_groups_by_run_id(self):
        rid = "run-abc"
        r1 = self.db.start_round(rid, 1, 2, "topic a", "UK Garage", trigger="dashboard")
        self.db.finish_round(r1, "Completed", accepted=3, duplicate=1, fetched=4,
                             discovered=6, errors=0)
        r2 = self.db.start_round(rid, 2, 2, "topic b", "Dubstep", trigger="dashboard")
        self.db.finish_round(r2, "Completed", accepted=2, duplicate=0, fetched=3,
                             discovered=5, errors=0)
        sessions = self.db.get_sessions()
        self.assertEqual(len(sessions), 1)
        s = sessions[0]
        self.assertEqual(s["run_id"], rid)
        self.assertEqual(s["rounds"], 2)
        self.assertEqual(s["accepted"], 5)
        self.assertEqual(s["saved"], 4)  # accepted - duplicate
        self.assertEqual(s["state"], "Completed")
        self.assertIn("topic a", s["topics"])
        self.assertIn("topic b", s["topics"])

    def test_get_sessions_marks_failed_and_stopped(self):
        rid = "run-def"
        r1 = self.db.start_round(rid, 1, 2, "t1", "Trap")
        self.db.finish_round(r1, "Failed", errors=1)

        rid2 = "run-ghi"
        r2 = self.db.start_round(rid2, 1, 2, "t2", "Trap")
        self.db.finish_round(r2, "Stopped")

        by_id = {s["run_id"]: s for s in self.db.get_sessions()}
        self.assertEqual(by_id["run-def"]["state"], "Failed")
        self.assertEqual(by_id["run-ghi"]["state"], "Stopped")


if __name__ == "__main__":
    unittest.main()
