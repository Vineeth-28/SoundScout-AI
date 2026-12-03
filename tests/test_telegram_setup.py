"""Telegram setup helper tests: secure token entry, chat-id detection, no leaks.

Everything runs against a temp ``.env`` and a stubbed transport — no network.
"""

import argparse
import contextlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

_spec = importlib.util.spec_from_file_location(
    "telegram_setup", os.path.join(ROOT, "scripts", "telegram_setup.py"))
ts = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ts)

TOKEN = "1234567890:" + "C" * 35


class FakeResponse:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self._body


def _responder(payload, captured=None):
    def _urlopen(req, timeout=None):
        if captured is not None:
            captured.append(getattr(req, "full_url", ""))
        return FakeResponse(payload)
    return _urlopen


class TelegramSetupTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="ss_tgsetup_")
        self.env_path = os.path.join(self.dir, ".env")
        with open(self.env_path, "w", encoding="utf-8") as fh:
            fh.write("OPENROUTER_API_KEY=placeholder\n"
                     "# a comment\n"
                     "DASHBOARD_USER=soundscout\n")
        os.chmod(self.env_path, 0o600)

        self._saved = {k: os.environ.pop(k, None)
                       for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID",
                                 "SOUNDSCOUT_NOTIFY_LOG")}
        self._prev_env_path = ts.ENV_PATH
        ts.ENV_PATH = self.env_path

    def tearDown(self):
        ts.ENV_PATH = self._prev_env_path
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(self.dir, ignore_errors=True)

    # -- helpers ---------------------------------------------------------- #
    def _env_text(self):
        with open(self.env_path, encoding="utf-8") as fh:
            return fh.read()

    def _run(self, fn, *a, **kw):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = fn(*a, **kw)
        return rc, buf.getvalue()

    # -- tests ------------------------------------------------------------ #
    def test_redact_strips_token_shapes(self):
        self.assertEqual(ts.redact("see bot%s now" % TOKEN), "see bot<redacted> now")
        self.assertEqual(ts.redact("see %s now" % TOKEN), "see <redacted> now")
        self.assertEqual(ts.redact("nothing secret"), "nothing secret")

    def test_store_token_verifies_and_writes_env_0600_without_echo(self):
        captured = []
        ts._urlopen = _responder({"ok": True, "result": {"username": "VeeBot",
                                                         "first_name": "Vee"}},
                                 captured)
        rc, out = self._run(ts.store_token, TOKEN)
        self.assertEqual(rc, 0)
        text = self._env_text()
        self.assertIn("TELEGRAM_BOT_TOKEN=%s" % TOKEN, text)
        self.assertIn("OPENROUTER_API_KEY=placeholder", text)  # other keys preserved
        self.assertIn("# a comment", text)
        self.assertNotIn(TOKEN, out)              # never echoed
        self.assertIn("@VeeBot", out)             # proof of verification instead
        self.assertEqual(os.stat(self.env_path).st_mode & 0o777, 0o600)
        self.assertIn("/getMe", captured[0])

    def test_store_token_rejects_malformed_value(self):
        def boom(*a, **k):  # pragma: no cover - must never be reached
            raise AssertionError("no network call for a malformed token")
        ts._urlopen = boom
        rc, out = self._run(ts.store_token, "not-a-token")
        self.assertEqual(rc, 2)
        self.assertNotIn("TELEGRAM_BOT_TOKEN", self._env_text())
        self.assertIn("does not look like a bot token", out)

    def test_store_token_rejected_by_telegram_writes_nothing(self):
        def raise_401(req, timeout=None):
            raise urllib.error.HTTPError(
                req.full_url, 401, "Unauthorized", {},
                io.BytesIO(b'{"ok":false,"error_code":401,"description":"Unauthorized"}'))
        ts._urlopen = raise_401
        rc, out = self._run(ts.store_token, TOKEN)
        self.assertEqual(rc, 2)
        self.assertNotIn("TELEGRAM_BOT_TOKEN", self._env_text())
        self.assertNotIn(TOKEN, out)
        self.assertIn("rejected", out)

    def test_api_error_message_carrying_url_is_redacted(self):
        def explode(req, timeout=None):
            raise RuntimeError("urlopen error: %s" % req.full_url)
        ts._urlopen = explode
        res = ts.api(TOKEN, "getMe")
        self.assertFalse(res["ok"])
        self.assertNotIn(TOKEN, res["description"])
        self.assertIn("redacted", res["description"])

    def test_detect_chat_id_lists_and_writes(self):
        ts.write_env({"TELEGRAM_BOT_TOKEN": TOKEN})
        updates = {"ok": True, "result": [
            {"update_id": 1, "message": {"date": 1000, "text": "/start",
                                         "chat": {"id": 555, "type": "private",
                                                  "username": "vee", "first_name": "Vee"}}},
            {"update_id": 2, "message": {"date": 1100, "text": "hello",
                                         "chat": {"id": 555, "type": "private",
                                                  "username": "vee", "first_name": "Vee"}}},
        ]}
        ts._urlopen = _responder(updates)
        rc, out = self._run(ts.cmd_detect_chat_id,
                            argparse.Namespace(write=True, chat_id=None))
        self.assertEqual(rc, 0)
        self.assertIn("id=555", out)
        self.assertIn("'hello'", out)
        self.assertIn("TELEGRAM_CHAT_ID=555", self._env_text())
        self.assertNotIn(TOKEN, out)

    def test_detect_chat_id_without_updates_explains_what_to_do(self):
        ts.write_env({"TELEGRAM_BOT_TOKEN": TOKEN})
        ts._urlopen = _responder({"ok": True, "result": []})
        rc, out = self._run(ts.cmd_detect_chat_id,
                            argparse.Namespace(write=True, chat_id=None))
        self.assertEqual(rc, 2)
        self.assertIn("/start", out)
        self.assertNotIn("TELEGRAM_CHAT_ID", self._env_text())

    def test_detect_chat_id_webhook_conflict_is_explained(self):
        ts.write_env({"TELEGRAM_BOT_TOKEN": TOKEN})

        def conflict(req, timeout=None):
            raise urllib.error.HTTPError(
                req.full_url, 409, "Conflict", {},
                io.BytesIO(b'{"ok":false,"error_code":409,"description":"Conflict: '
                           b'can\'t use getUpdates method while webhook is active"}'))
        ts._urlopen = conflict
        rc, out = self._run(ts.cmd_detect_chat_id,
                            argparse.Namespace(write=True, chat_id=None))
        self.assertEqual(rc, 2)
        self.assertIn("webhook", out)

    def test_detect_chat_id_without_token_tells_user_to_set_it(self):
        rc, out = self._run(ts.cmd_detect_chat_id,
                            argparse.Namespace(write=True, chat_id=None))
        self.assertEqual(rc, 2)
        self.assertIn("set-token", out)

    def test_status_never_prints_the_token(self):
        ts.write_env({"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": "555"})
        rc, out = self._run(ts.cmd_status, argparse.Namespace())
        self.assertEqual(rc, 0)
        self.assertNotIn(TOKEN, out)
        self.assertIn("TELEGRAM_BOT_TOKEN: set", out)
        self.assertIn("TELEGRAM_CHAT_ID:   555", out)
        self.assertIn("['telegram']", out)

    def test_test_command_reports_delivered_without_leaking(self):
        ts.write_env({"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": "555"})
        log_path = os.path.join(self.dir, "notifications.log")
        with open(log_path, "w", encoding="utf-8") as fh:
            fh.write("delivered via ['telegram']: SoundScout AI: Telegram notifier test\n")
        os.environ["SOUNDSCOUT_NOTIFY_LOG"] = log_path

        from app import notify
        sent = {}

        class StubNotifier:
            def __init__(self, env=None, timeout=15):
                sent["env"] = dict(env or {})

            def send(self, subject, body):
                sent["subject"] = subject
                return {"delivered": True, "channels": ["telegram"],
                        "results": {"telegram": True}}

        original = notify.Notifier
        notify.Notifier = StubNotifier
        try:
            rc, out = self._run(ts.cmd_test, argparse.Namespace())
        finally:
            notify.Notifier = original

        self.assertEqual(rc, 0)
        self.assertIn("delivered: True", out)
        self.assertIn("secret check: token absent from %s: True" % log_path, out)
        self.assertNotIn(TOKEN, out)
        self.assertEqual(sent["env"]["TELEGRAM_CHAT_ID"], "555")
        self.assertIn("Telegram notifier test", sent["subject"])


if __name__ == "__main__":
    unittest.main()
