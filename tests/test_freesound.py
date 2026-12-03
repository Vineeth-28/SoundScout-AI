"""Tests for the Freesound client (offline — a fake session, no network)."""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app import freesound  # noqa: E402


class _FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.text = text

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class _FakeSession:
    def __init__(self, responses):
        self.responses = responses if isinstance(responses, list) else [responses]
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": params or {}})
        idx = min(len(self.calls) - 1, len(self.responses) - 1)
        return self.responses[idx]


_SAMPLE = {
    "results": [
        {"id": 12345, "name": "deep_growl_bass.wav", "username": "basshead",
         "duration": 1.234, "license": "http://creativecommons.org/publicdomain/zero/1.0/",
         "previews": {"preview-hq-mp3": "https://cdn.freesound.org/preview/12345.mp3"},
         "tags": ["growl", "bass", "riddim", "heavy", "sub", "dark", "extra"]},
        {"id": 999, "name": "kick.wav", "username": "drummer",
         "duration": 0.5, "license": "http://creativecommons.org/licenses/by-nc/4.0/",
         "previews": {}, "tags": []},
    ]
}


class LicenseLabelTests(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(freesound.license_label("http://creativecommons.org/publicdomain/zero/1.0/"), "CC0")
        self.assertEqual(freesound.license_label("http://creativecommons.org/licenses/by/4.0/"), "CC-BY")
        self.assertEqual(freesound.license_label("http://creativecommons.org/licenses/by-nc/4.0/"), "CC-BY-NC")
        self.assertEqual(freesound.license_label("http://creativecommons.org/licenses/by-nc-sa/4.0/"), "CC-BY-NC-SA")

    def test_unknown(self):
        self.assertEqual(freesound.license_label(""), "unknown")
        self.assertEqual(freesound.license_label("https://example.com/terms"), "see source")


class ClientTests(unittest.TestCase):
    def test_unconfigured_raises(self):
        client = freesound.FreesoundClient(key="")
        self.assertFalse(client.configured)
        with self.assertRaises(freesound.FreesoundError):
            client.search("kick")

    def test_search_shapes_results(self):
        session = _FakeSession(_FakeResponse(payload=_SAMPLE))
        client = freesound.FreesoundClient(key="k" * 32, session=session)
        self.assertTrue(client.configured)
        out = client.search("growl bass", limit=2)
        self.assertEqual(len(out), 2)
        first = out[0]
        self.assertEqual(first["name"], "deep_growl_bass.wav")
        self.assertEqual(first["license"], "CC0")
        self.assertEqual(first["duration"], 1.2)
        self.assertTrue(first["preview"].endswith(".mp3"))
        self.assertEqual(first["page"], "https://freesound.org/s/12345/")
        self.assertEqual(len(first["tags"]), 6)  # capped
        # the token is passed to Freesound, never to the caller
        self.assertEqual(session.calls[0]["params"]["token"], "k" * 32)
        self.assertNotIn("token", first)

    def test_cache_avoids_second_request(self):
        session = _FakeSession(_FakeResponse(payload=_SAMPLE))
        client = freesound.FreesoundClient(key="k" * 32, session=session)
        client.search("kick", limit=2)
        client.search("kick", limit=2)
        self.assertEqual(len(session.calls), 1)

    def test_errors(self):
        for code, fragment in ((401, "rejected"), (429, "rate limit"), (500, "error 500")):
            client = freesound.FreesoundClient(key="k" * 32,
                                               session=_FakeSession(_FakeResponse(status_code=code)))
            with self.assertRaises(freesound.FreesoundError) as ctx:
                client.search("kick")
            self.assertIn(fragment, str(ctx.exception))

    def test_invalid_json(self):
        client = freesound.FreesoundClient(key="k" * 32,
                                           session=_FakeSession(_FakeResponse(payload=ValueError("nope"))))
        with self.assertRaises(freesound.FreesoundError):
            client.search("kick")

    def test_empty_query_returns_nothing(self):
        session = _FakeSession(_FakeResponse(payload=_SAMPLE))
        client = freesound.FreesoundClient(key="k" * 32, session=session)
        self.assertEqual(client.search("   "), [])
        self.assertEqual(session.calls, [])


if __name__ == "__main__":
    unittest.main()
