"""Tests for URL verification (syntactic + reachability; no real network)."""

import os
import sys
import unittest

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.research import verification as V  # noqa: E402


class UrlValidityTests(unittest.TestCase):
    def test_valid_urls(self):
        for url in ("https://example.com", "http://a.b/c?x=1",
                    "https://sub.domain.example/path", "http://localhost:8000/x"):
            self.assertTrue(V.is_valid_url(url), url)

    def test_invalid_urls(self):
        for url in ("", None, "not a url", "ftp://x.com", "http://",
                    "example.com", "https://exa mple.com", "javascript:alert(1)"):
            self.assertFalse(V.is_valid_url(url), repr(url))


class NormalizeTests(unittest.TestCase):
    def test_strips_scheme_www_tracking_and_fragment(self):
        self.assertEqual(
            V.normalize_url("https://WWW.Example.com/path/?utm_source=x&a=1#frag"),
            "https://example.com/path?a=1",
        )

    def test_trailing_slash_removed(self):
        self.assertEqual(V.normalize_url("http://example.com/a/"), "http://example.com/a")

    def test_tracking_only_query_dropped(self):
        self.assertEqual(
            V.normalize_url("https://example.com/p?utm_medium=email"),
            "https://example.com/p",
        )

    def test_domain_of(self):
        self.assertEqual(V.domain_of("https://www.example.com/x?y=1"), "example.com")
        self.assertEqual(V.domain_of(""), "")


class FakeResponse:
    def __init__(self, status_code, url):
        self.status_code = status_code
        self.url = url


class FakeHTTP:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def request(self, method, url, timeout=None, allow_redirects=True, headers=None):
        self.calls.append(method)
        if not self._responses:
            return FakeResponse(200, url)
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class ReachabilityTests(unittest.TestCase):
    def test_ok_page_is_reachable(self):
        http = FakeHTTP([FakeResponse(200, "https://example.com/pack")])
        out = V.check_reachable("https://example.com/pack", session=http)
        self.assertTrue(out["valid"])
        self.assertTrue(out["reachable"])
        self.assertEqual(out["status"], 200)

    def test_malformed_url_never_requests(self):
        http = FakeHTTP([FakeResponse(200, "x")])
        out = V.check_reachable("not a url", session=http)
        self.assertFalse(out["valid"])
        self.assertFalse(out["reachable"])
        self.assertEqual(out["error"], "malformed_url")
        self.assertEqual(http.calls, [])  # no network call for a malformed URL

    def test_404_is_not_reachable(self):
        http = FakeHTTP([FakeResponse(404, "https://example.com/x")])
        out = V.check_reachable("https://example.com/x", session=http)
        self.assertFalse(out["reachable"])
        self.assertEqual(out["status"], 404)

    def test_network_error_is_handled(self):
        # HEAD and GET both fail with a transport error.
        http = FakeHTTP([requests.ConnectionError("boom"),
                         requests.ConnectionError("boom")])
        out = V.check_reachable("https://example.com/x", session=http)
        self.assertFalse(out["reachable"])
        self.assertEqual(out["error"], "ConnectionError")

    def test_redirect_final_url_recorded(self):
        http = FakeHTTP([FakeResponse(301, "https://example.com/moved")])
        out = V.check_reachable("https://example.com/old", session=http)
        self.assertTrue(out["reachable"])
        self.assertEqual(out["final_url"], "https://example.com/moved")


if __name__ == "__main__":
    unittest.main()
