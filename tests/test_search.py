"""Tests for the search backends (no network)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.websearch.search import (  # noqa: E402
    DuckDuckGoSearch,
    FallbackSearch,
    SearchBlocked,
    SearchResult,
    SeededSearch,
)


class FakeResponse:
    def __init__(self, status_code=200, text="", headers=None):
        self.status_code = status_code
        self.text = text
        self.headers = headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise AssertionError("http error")

    def json(self):
        return {}


class FakeSession:
    def __init__(self, response):
        self.headers = {}
        self._response = response

    def post(self, *a, **k):
        return self._response


class SeededSearchTests(unittest.TestCase):
    def test_accepts_strings_and_dicts(self):
        s = SeededSearch([
            "https://a.example",
            {"title": "B", "url": "https://b.example", "snippet": "Sb"},
        ])
        out = s.search("anything", max_results=5)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0].url, "https://a.example")
        self.assertEqual(out[1].title, "B")
        self.assertEqual(out[1].snippet, "Sb")

    def test_respects_max_results(self):
        s = SeededSearch([f"https://{i}.example" for i in range(10)])
        self.assertEqual(len(s.search("q", max_results=3)), 3)


class _Raiser:
    def __init__(self, exc):
        self._exc = exc

    def search(self, query, max_results=5):
        raise self._exc


class _Empty:
    def search(self, query, max_results=5):
        return []


class FallbackSearchTests(unittest.TestCase):
    def test_uses_next_backend_when_first_blocked(self):
        seed = SeededSearch(["https://only.example"])
        fb = FallbackSearch([_Raiser(SearchBlocked("blocked")), seed])
        out = fb.search("q")
        self.assertEqual(out[0].url, "https://only.example")

    def test_skips_empty_backend(self):
        fb = FallbackSearch([_Empty(), SeededSearch(["https://x.example"])])
        self.assertEqual(fb.search("q")[0].url, "https://x.example")

    def test_raises_last_error_if_all_fail(self):
        fb = FallbackSearch([_Raiser(SearchBlocked("a")), _Raiser(SearchBlocked("b"))])
        with self.assertRaises(SearchBlocked):
            fb.search("q")


class BlockedDetectionTests(unittest.TestCase):
    def test_anomaly_page_raises_search_blocked(self):
        resp = FakeResponse(202, text="<html>anomaly detected - unusual traffic</html>")
        s = DuckDuckGoSearch(session=FakeSession(resp))
        with self.assertRaises(SearchBlocked):
            s.search("uk garage", max_results=5)

    def test_browser_like_headers_are_sent(self):
        import importlib

        # NB: `app.websearch.search` is shadowed by the search() function
        # exported in the package __init__, so import the module explicitly.
        mod = importlib.import_module("app.websearch.search")

        self.assertIn("Accept", mod.DEFAULT_HEADERS)
        self.assertIn("text/html", mod.DEFAULT_HEADERS["Accept"])


if __name__ == "__main__":
    unittest.main()
