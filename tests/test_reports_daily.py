"""Priority-4 report tests: structured daily + weekly reports."""

import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import SoundScoutDB  # noqa: E402
from app.reports import ReportGenerator  # noqa: E402

IST = ZoneInfo("Asia/Kolkata")


class DailyReportTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="ss_rep_")
        self.db_path = os.path.join(self.dir, "t.db")
        self.reports = os.path.join(self.dir, "reports")
        self.db = SoundScoutDB(self.db_path)
        self.db.insert_finding(source_url="https://a.example/x", title="Riddim Pack",
                               category="Sample Packs", price="Free", free_status="free",
                               relevance_score=9.4, verified=1)
        self.db.insert_finding(source_url="https://b.example/y", title="Serum Growls",
                               category="Serum Presets", price="19.99",
                               free_status="paid", relevance_score=8.1, verified=1)
        self.db.insert_finding(source_url="https://c.example/z", title="Dubstep Tutorial",
                               category="Sound Design Tutorials", price="N/A",
                               free_status="unknown", relevance_score=6.0, verified=0)
        self.gen = ReportGenerator(db_path=self.db_path, reports_dir=self.reports)
        self.today_ist = datetime.now(timezone.utc).astimezone(IST).strftime("%Y-%m-%d")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _read(self, path):
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def test_daily_report_has_sections_files_and_sources(self):
        md, html = self.gen.generate_daily_report(day=self.today_ist)
        self.assertTrue(md.endswith(".md") and os.path.exists(md))
        self.assertTrue(html.endswith(".html") and os.path.exists(html))
        text = self._read(md)
        for heading in ("Daily Report", "Best discoveries", "Free resources",
                        "Paid / freemium resources", "Sample packs",
                        "Synth / Serum presets", "Tutorials", "Full ranked list"):
            self.assertIn(heading, text, heading)
        self.assertIn("https://a.example/x", text)   # source URL present
        self.assertIn("License", text)               # licensing column present

    def test_daily_report_ranks_by_relevance(self):
        md, _ = self.gen.generate_daily_report(day=self.today_ist)
        text = self._read(md)
        self.assertLess(text.index("Riddim Pack"), text.index("Serum Growls"))

    def test_reports_written_to_configured_dir(self):
        md, html = self.gen.generate_daily_report(day=self.today_ist)
        self.assertEqual(os.path.dirname(md), self.reports)
        self.assertEqual(os.path.dirname(html), self.reports)

    def test_weekly_report_spans_window(self):
        md, html = self.gen.generate_weekly_report(end_day=self.today_ist, days=7)
        text = self._read(md)
        self.assertIn("Weekly Report", text)
        self.assertIn("Riddim Pack", text)

    def test_empty_day_still_writes_a_report(self):
        md, _ = self.gen.generate_daily_report(day="2000-01-01")
        self.assertIn("0 findings", self._read(md))

    def test_html_escapes_untrusted_text(self):
        self.db.insert_finding(source_url="https://evil.example/p",
                               title="<script>alert(1)</script>",
                               category="Plugins", relevance_score=5.0)
        _, html = self.gen.generate_daily_report(day=self.today_ist)
        content = self._read(html)
        self.assertNotIn("<script>alert(1)</script>", content)
        self.assertIn("&lt;script&gt;", content)

    def test_daily_report_includes_intelligence_fields(self):
        self.db.insert_finding(source_url="https://d.example/w", title="Grit Pack",
                               category="Sample Packs", genre="Dubstep",
                               sound_category="Growl Bass", tags=["Gritty", "Heavy"],
                               license="Royalty-free", formats="WAV", sample_count=450,
                               royalty_free="yes", relevance_score=9.0, verified=1)
        md, _ = self.gen.generate_daily_report(day=self.today_ist)
        text = self._read(md)
        for needle in ("Genre", "Tags", "Gritty", "Royalty-free", "Dubstep", "Qual"):
            self.assertIn(needle, text, needle)


if __name__ == "__main__":
    unittest.main()
