"""Mocked research-pipeline tests: no network, no API credits consumed.

Uses fake searcher / extractor / model client, a temporary SQLite database,
and the real report generator to prove end-to-end integration.
"""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.ai.research_pipeline import ResearchPipeline, CATEGORIES  # noqa: E402
from app.database import SoundScoutDB  # noqa: E402
from app.reports import ReportGenerator  # noqa: E402
from app.websearch.search import SearchResult  # noqa: E402
from app.websearch.extract import extract_text  # noqa: E402

REQUIRED_FIELDS = {
    "title", "category", "description", "price", "free_status",
    "source_url", "date_discovered", "relevance_score",
}


class FakeSearcher:
    def __init__(self, results):
        self._results = results
        self.queries = []

    def search(self, query, max_results=5):
        self.queries.append(query)
        return self._results[:max_results]


class FakeExtractor:
    def __init__(self, pages=None, fail_urls=()):
        self._pages = pages or {}
        self._fail = set(fail_urls)

    def fetch_text(self, url):
        if url in self._fail:
            raise RuntimeError("boom")
        return self._pages.get(url, "default page text about a sample pack")


class FakeClient:
    """Stands in for OpenRouterClient.chat_json."""

    def __init__(self, payloads):
        self._payloads = list(payloads)
        self.calls = 0

    def chat_json(self, messages, **kwargs):
        self.calls += 1
        if not self._payloads:
            raise AssertionError("no queued model payload")
        return self._payloads.pop(0)


def make_results(n=3):
    return [
        SearchResult(title=f"Result {i}", url=f"https://example.com/{i}",
                     snippet=f"snippet {i}")
        for i in range(n)
    ]


def new_db():
    d = tempfile.mkdtemp(prefix="ss_pipeline_")
    return SoundScoutDB(os.path.join(d, "t.db")), d


class PipelineTests(unittest.TestCase):
    def test_returns_structured_findings(self):
        client = FakeClient([
            {"title": "UK Bass Vol 1", "category": "UK Bass", "description": "d",
             "price": "19.99", "free_status": "paid", "relevance_score": 9.1,
             "is_relevant": True},
        ])
        pipe = ResearchPipeline(client, searcher=FakeSearcher(make_results(1)),
                                extractor=FakeExtractor(), max_pages=1)
        findings = pipe.research("uk bass packs")
        self.assertEqual(len(findings), 1)
        self.assertTrue(REQUIRED_FIELDS.issubset(findings[0].keys()))
        f = findings[0]
        self.assertEqual(f["title"], "UK Bass Vol 1")
        self.assertEqual(f["category"], "UK Bass")
        self.assertEqual(f["relevance_score"], 9.1)
        self.assertEqual(f["source_url"], "https://example.com/0")
        self.assertEqual(f["free_status"], "paid")

    def test_irrelevant_results_are_filtered_out(self):
        client = FakeClient([
            {"title": "x", "is_relevant": False, "relevance_score": 0},
            {"title": "Good", "category": "Plugins", "is_relevant": True,
             "relevance_score": 6},
        ])
        pipe = ResearchPipeline(client, searcher=FakeSearcher(make_results(2)),
                                extractor=FakeExtractor(), max_pages=2)
        findings = pipe.research("plugins")
        self.assertEqual([f["title"] for f in findings], ["Good"])

    def test_category_and_score_are_sanitised(self):
        client = FakeClient([
            {"title": "t", "category": "Not A Real Category",
             "free_status": "cheap", "relevance_score": 99, "is_relevant": True},
        ])
        pipe = ResearchPipeline(client, searcher=FakeSearcher(make_results(1)),
                                extractor=FakeExtractor(), max_pages=1)
        f = pipe.research("x", category="general")[0]
        self.assertIn(f["category"], CATEGORIES)
        self.assertEqual(f["category"], "general")   # invalid -> fallback
        self.assertEqual(f["free_status"], "unknown")
        self.assertEqual(f["relevance_score"], 10.0)  # clamped

    def test_dead_page_does_not_abort_run(self):
        client = FakeClient([
            {"title": "a", "is_relevant": True, "relevance_score": 5},
            {"title": "b", "is_relevant": True, "relevance_score": 5},
        ])
        pipe = ResearchPipeline(
            client, searcher=FakeSearcher(make_results(2)),
            extractor=FakeExtractor(fail_urls={"https://example.com/0"}),
            max_pages=2,
        )
        findings = pipe.research("x")
        self.assertEqual(len(findings), 2)  # both survive

    def test_searcher_called_with_topic(self):
        client = FakeClient([{"title": "t", "is_relevant": True, "relevance_score": 5}])
        searcher = FakeSearcher(make_results(1))
        pipe = ResearchPipeline(client, searcher=searcher, extractor=FakeExtractor(),
                                max_pages=1)
        pipe.research("dubstep wobbles")
        self.assertEqual(searcher.queries, ["dubstep wobbles"])


class VerificationTests(unittest.TestCase):
    def test_fetched_finding_is_marked_verified(self):
        client = FakeClient([{"title": "x", "is_relevant": True, "relevance_score": 5}])
        pipe = ResearchPipeline(client, searcher=FakeSearcher(make_results(1)),
                                extractor=FakeExtractor(), max_pages=1)
        f = pipe.research("x")[0]
        self.assertTrue(f["verified"])
        self.assertEqual(f["source_type"], "page")

    def test_require_fetched_skips_unreadable_pages(self):
        client = FakeClient([{"title": "ok", "is_relevant": True, "relevance_score": 5}])
        pipe = ResearchPipeline(
            client, searcher=FakeSearcher(make_results(2)),
            extractor=FakeExtractor(fail_urls={"https://example.com/0"}),
            max_pages=2, require_fetched=True,
        )
        out = pipe.research("x")
        self.assertEqual(len(out), 1)  # the unreadable page was dropped, not snippet-derived
        self.assertEqual(out[0]["source_url"], "https://example.com/1")

    def test_snippet_fallback_marks_unverified(self):
        client = FakeClient([{"title": "s", "is_relevant": True, "relevance_score": 5}])
        pipe = ResearchPipeline(
            client, searcher=FakeSearcher(make_results(1)),
            extractor=FakeExtractor(fail_urls={"https://example.com/0"}),
            max_pages=1, require_fetched=False,
        )
        f = pipe.research("x")[0]
        self.assertFalse(f["verified"])
        self.assertEqual(f["source_type"], "snippet")

    def test_max_findings_stops_early(self):
        client = FakeClient([{"title": f"t{i}", "is_relevant": True, "relevance_score": 5}
                             for i in range(5)])
        pipe = ResearchPipeline(client, searcher=FakeSearcher(make_results(5)),
                                extractor=FakeExtractor(), max_pages=5)
        out = pipe.research("x", max_findings=2)
        self.assertEqual(len(out), 2)
        self.assertEqual(client.calls, 2)  # model not called for the rest


class PersistenceAndReportTests(unittest.TestCase):
    def setUp(self):
        self.db, self.tmpdir = new_db()

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_save_persists_to_database(self):
        client = FakeClient([
            {"title": "Saved Pack", "category": "UK Garage", "description": "d",
             "price": "Free", "free_status": "free", "relevance_score": 8.0,
             "is_relevant": True},
        ])
        pipe = ResearchPipeline(client, db=self.db,
                                searcher=FakeSearcher(make_results(1)),
                                extractor=FakeExtractor(), max_pages=1)
        pipe.research("uk garage", save=True)
        self.assertEqual(self.db.count_findings(), 1)
        row = self.db.get_all_findings()[0]
        self.assertEqual(row["title"], "Saved Pack")
        self.assertEqual(row["category"], "UK Garage")

    def test_dry_run_does_not_touch_db(self):
        client = FakeClient([
            {"title": "x", "is_relevant": True, "relevance_score": 5},
        ])
        pipe = ResearchPipeline(client, db=self.db,
                                searcher=FakeSearcher(make_results(1)),
                                extractor=FakeExtractor(), max_pages=1)
        pipe.research("x", save=False)
        self.assertEqual(self.db.count_findings(), 0)

    def test_findings_flow_into_report_generator(self):
        client = FakeClient([
            {"title": "Report Pack", "category": "Dubstep", "description": "desc",
             "price": "9.99", "free_status": "paid", "relevance_score": 7.5,
             "is_relevant": True},
        ])
        pipe = ResearchPipeline(client, db=self.db,
                                searcher=FakeSearcher(make_results(1)),
                                extractor=FakeExtractor(), max_pages=1)
        pipe.research("dubstep", save=True)

        gen = ReportGenerator(db_path=self.db.db_path)
        md = gen.generate_markdown_report(filename="sample_research_pipeline.md")
        html = gen.generate_html_report(filename="sample_research_pipeline.html")
        try:
            self.assertTrue(os.path.isfile(md))
            self.assertTrue(os.path.isfile(html))
            md_text = open(md, encoding="utf-8").read()
            html_text = open(html, encoding="utf-8").read()
            self.assertIn("Report Pack", md_text)
            self.assertIn("Report Pack", html_text)
            self.assertIn("Total Findings: 1", html_text)
        finally:
            for p in (md, html):
                if os.path.isfile(p):
                    os.remove(p)


class ExtractorUnitTests(unittest.TestCase):
    def test_extract_text_drops_scripts_and_styles(self):
        html = ("<html><head><style>.x{}</style><script>bad()</script></head>"
                "<body><h1>Title</h1><p>Hello <b>world</b></p></body></html>")
        text = extract_text(html)
        self.assertIn("Title", text)
        self.assertIn("Hello", text)
        self.assertNotIn("bad()", text)
        self.assertNotIn(".x{}", text)


class SearchParserTests(unittest.TestCase):
    def test_ddg_parser_unwraps_uddg_and_reads_snippets(self):
        from urllib.parse import quote
        from app.websearch.search import DuckDuckGoSearch

        real = "https://example.com/pack"
        href = "//duckduckgo.com/l/?uddg=" + quote(real, safe="")
        html = (
            f'<div class="result"><a class="result__a" href="{href}">'
            f"A <b>Great</b> Pack</a>"
            f'<a class="result__snippet">A snippet about the pack</a></div>'
        )
        results = DuckDuckGoSearch._parse(html, max_results=5)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].url, real)
        self.assertEqual(results[0].title, "A Great Pack")
        self.assertEqual(results[0].snippet, "A snippet about the pack")


if __name__ == "__main__":
    unittest.main()
