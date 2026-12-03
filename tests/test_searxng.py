"""Tests for the SearXNG backend (no network - fake session)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.websearch.searxng import (  # noqa: E402
    DEFAULT_SEARXNG_URL,
    SEARXNG_URL_ENV,
    SearXNGSearch,
)
from app.websearch.search import SearchError  # noqa: E402

PAYLOAD = {
    "query": "uk garage",
    "number_of_results": 3,
    "results": [
        {"title": "A", "url": "https://a.example/pack", "content": "snippet a"},
        {"title": "B", "url": "https://b.example/pack", "content": "snippet b"},
        {"title": "C", "url": "https://a.example/pack", "content": "dupe url"},
    ],
}


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text=""):
        self.status_code = status_code
        self._json = json_data
        self.text = text

    def json(self):
        if self._json is None:
            raise ValueError("no json")
        return self._json


class FakeSession:
    def __init__(self, response):
        self.headers = {}
        self._response = response
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": params})
        return self._response


def client(response, **kw):
    return SearXNGSearch(session=FakeSession(response), **kw)


class SearXNGTests(unittest.TestCase):
    def test_parses_results_and_dedupes(self):
        c = client(FakeResponse(200, PAYLOAD))
        out = c.search("uk garage", max_results=5)
        self.assertEqual([r.title for r in out], ["A", "B"])  # C is a dupe URL
        self.assertEqual(out[0].url, "https://a.example/pack")
        self.assertEqual(out[1].snippet, "snippet b")

    def test_respects_max_results(self):
        c = client(FakeResponse(200, PAYLOAD))
        self.assertEqual(len(c.search("q", max_results=1)), 1)

    def test_requests_json_format(self):
        sess = FakeSession(FakeResponse(200, PAYLOAD))
        SearXNGSearch(session=sess).search("q")
        params = sess.calls[0]["params"]
        self.assertEqual(params["format"], "json")
        self.assertEqual(params["q"], "q")

    def test_unreachable_raises_search_error(self):
        import requests

        class Boom:
            headers = {}

            def get(self, *a, **k):
                raise requests.RequestException("connection refused")

        with self.assertRaises(SearchError):
            SearXNGSearch(session=Boom()).search("q")

    def test_non_json_raises_search_error(self):
        c = client(FakeResponse(200, json_data=None, text="<html>not json</html>"))
        with self.assertRaises(SearchError):
            c.search("q")

    def test_http_error_raises(self):
        c = client(FakeResponse(502))
        with self.assertRaises(SearchError):
            c.search("q")

    def test_default_url_and_env_override(self):
        self.assertEqual(
            SearXNGSearch(session=FakeSession(FakeResponse(200, PAYLOAD))).base_url,
            DEFAULT_SEARXNG_URL,
        )
        old = os.environ.get(SEARXNG_URL_ENV)
        os.environ[SEARXNG_URL_ENV] = "http://127.0.0.1:9999/"
        try:
            c = SearXNGSearch(session=FakeSession(FakeResponse(200, PAYLOAD)))
            self.assertEqual(c.base_url, "http://127.0.0.1:9999")
        finally:
            if old is None:
                os.environ.pop(SEARXNG_URL_ENV, None)
            else:
                os.environ[SEARXNG_URL_ENV] = old


if __name__ == "__main__":
    unittest.main()
