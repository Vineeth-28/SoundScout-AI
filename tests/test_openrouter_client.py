"""Tests for the OpenRouter client (no network, no credits consumed).

All requests are intercepted with a fake session so these run offline.
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.ai.openrouter_client import (  # noqa: E402
    API_KEY_ENV,
    DEFAULT_MODEL,
    MissingAPIKeyError,
    OpenRouterClient,
    OpenRouterError,
)

FAKE_KEY = "sk-or-v1-THIS-IS-A-FAKE-TEST-KEY-0000"


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", headers=None):
        self.status_code = status_code
        self._json = json_data
        self.text = text
        self.headers = headers or {}

    def json(self):
        if self._json is None:
            raise ValueError("no json")
        return self._json


class FakeSession:
    """Records calls and returns queued responses."""

    def __init__(self, responses):
        self.headers = {}
        self._responses = list(responses)
        self.calls = []

    def request(self, method, url, json=None, timeout=None):
        self.calls.append({"method": method, "url": url, "json": json})
        if not self._responses:
            raise AssertionError("no queued response")
        resp = self._responses.pop(0)
        if isinstance(resp, Exception):
            raise resp
        return resp


def make_client(responses, **kwargs):
    return OpenRouterClient(
        api_key=FAKE_KEY, max_retries=kwargs.pop("max_retries", 0),
        session=FakeSession(responses), **kwargs,
    )


class ClientConstructionTests(unittest.TestCase):
    def test_missing_key_raises(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(MissingAPIKeyError):
                OpenRouterClient()

    def test_reads_key_from_environment(self):
        with mock.patch.dict(os.environ, {API_KEY_ENV: FAKE_KEY}):
            client = OpenRouterClient(session=FakeSession([]))
            self.assertEqual(client._api_key, FAKE_KEY)

    def test_default_model_id(self):
        c = make_client([])
        self.assertEqual(c.model, DEFAULT_MODEL)
        self.assertEqual(c.model, "deepseek/deepseek-v4.1-flash")

    def test_repr_does_not_leak_key(self):
        c = make_client([])
        self.assertNotIn(FAKE_KEY, repr(c))
        self.assertNotIn(FAKE_KEY, str(c))
        self.assertIn("redacted", repr(c))

    def test_scrub_removes_key(self):
        c = make_client([])
        self.assertEqual(c._scrub(f"oops {FAKE_KEY} leaked"), "oops ***redacted*** leaked")


class ChatTests(unittest.TestCase):
    def test_chat_returns_content(self):
        resp = FakeResponse(200, {"choices": [{"message": {"content": "hello"}}]})
        c = make_client([resp])
        out = c.chat([{"role": "user", "content": "hi"}])
        self.assertEqual(out, "hello")
        call = c._session.calls[0]
        self.assertEqual(call["method"], "POST")
        self.assertTrue(call["url"].endswith("/chat/completions"))
        self.assertEqual(call["json"]["model"], "deepseek/deepseek-v4.1-flash")

    def test_chat_json_parses_plain(self):
        resp = FakeResponse(200, {"choices": [{"message": {"content": '{"a": 1}'}}]})
        c = make_client([resp])
        self.assertEqual(c.chat_json([{"role": "user", "content": "x"}]), {"a": 1})

    def test_chat_json_strips_code_fence(self):
        body = '```json\n{"title": "Pack", "relevance_score": 7}\n```'
        resp = FakeResponse(200, {"choices": [{"message": {"content": body}}]})
        c = make_client([resp])
        self.assertEqual(
            c.chat_json([{"role": "user", "content": "x"}]),
            {"title": "Pack", "relevance_score": 7},
        )

    def test_invalid_json_raises(self):
        # Two bad replies: chat_json retries once before giving up.
        bad = lambda: FakeResponse(200, {"choices": [{"message": {"content": "not json at all"}}]})
        c = make_client([bad(), bad()])
        with self.assertRaises(OpenRouterError):
            c.chat_json([{"role": "user", "content": "x"}])

    def test_empty_content_retries_then_raises(self):
        # Model returns content: null on every attempt -> clean error, no crash.
        empty = lambda: FakeResponse(200, {"choices": [{"message": {"content": None}}]})
        c = make_client([empty(), empty(), empty()])
        with mock.patch("app.ai.openrouter_client.time.sleep"):
            with self.assertRaises(OpenRouterError):
                c.chat([{"role": "user", "content": "x"}])

    def test_empty_content_then_success(self):
        responses = [
            FakeResponse(200, {"choices": [{"message": {"content": None}}]}),
            FakeResponse(200, {"choices": [{"message": {"content": "hello"}}]}),
        ]
        c = make_client(responses)
        with mock.patch("app.ai.openrouter_client.time.sleep"):
            self.assertEqual(c.chat([{"role": "user", "content": "x"}]), "hello")

    def test_content_parts_list_is_joined(self):
        resp = FakeResponse(200, {"choices": [{"message": {"content": [
            {"type": "text", "text": '{"a": '}, {"type": "text", "text": "1}"},
        ]}}]})
        c = make_client([resp])
        self.assertEqual(c.chat_json([{"role": "user", "content": "x"}]), {"a": 1})

    def test_chat_json_retries_bad_then_good(self):
        responses = [
            FakeResponse(200, {"choices": [{"message": {"content": "nope"}}]}),
            FakeResponse(200, {"choices": [{"message": {"content": '{"ok": true}'}}]}),
        ]
        c = make_client(responses)
        self.assertEqual(c.chat_json([{"role": "user", "content": "x"}]), {"ok": True})

    def test_http_error_is_scrubbed_and_raised(self):
        resp = FakeResponse(401, text=f"unauthorized key={FAKE_KEY}")
        c = make_client([resp])
        with self.assertRaises(OpenRouterError) as ctx:
            c.chat([{"role": "user", "content": "x"}])
        self.assertNotIn(FAKE_KEY, str(ctx.exception))
        self.assertIn("401", str(ctx.exception))

    def test_retries_then_succeeds_on_429(self):
        responses = [
            FakeResponse(429, text="rate limited", headers={"Retry-After": "0"}),
            FakeResponse(200, {"choices": [{"message": {"content": "ok"}}]}),
        ]
        c = make_client(responses, max_retries=2)
        with mock.patch("app.ai.openrouter_client.time.sleep"):
            self.assertEqual(c.chat([{"role": "user", "content": "x"}]), "ok")


class KeyInfoTests(unittest.TestCase):
    def test_get_key_info_unwraps_data(self):
        resp = FakeResponse(200, {"data": {"label": "mykey", "limit_remaining": 2.0}})
        c = make_client([resp])
        info = c.get_key_info()
        self.assertEqual(info["label"], "mykey")
        self.assertEqual(info["limit_remaining"], 2.0)
        self.assertTrue(c._session.calls[0]["url"].endswith("/key"))


if __name__ == "__main__":
    unittest.main()
