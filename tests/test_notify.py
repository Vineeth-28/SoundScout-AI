"""Priority-4 notification tests: config detection, both channels, safe failure."""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import notify  # noqa: E402


class NotifierTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="ss_notify_")
        self.log = os.path.join(self.dir, "notify.log")
        self._prev = os.environ.get("SOUNDSCOUT_NOTIFY_LOG")
        os.environ["SOUNDSCOUT_NOTIFY_LOG"] = self.log

    def tearDown(self):
        if self._prev is None:
            os.environ.pop("SOUNDSCOUT_NOTIFY_LOG", None)
        else:
            os.environ["SOUNDSCOUT_NOTIFY_LOG"] = self._prev
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_no_channel_is_safe_noop(self):
        n = notify.Notifier(env={})
        self.assertEqual(n.channels(), [])
        res = n.send("subject", "message")
        self.assertFalse(res["delivered"])
        self.assertTrue(res["logged"])

    def test_telegram_detected_and_sent(self):
        n = notify.Notifier(env={"TELEGRAM_BOT_TOKEN": "SECRETTOKEN123",
                                 "TELEGRAM_CHAT_ID": "42"})
        self.assertEqual(n.channels(), ["telegram"])
        captured = {}

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b'{"ok":true}'

        def fake_urlopen(req, timeout=None):
            captured["url"] = req.full_url
            captured["data"] = req.data
            return Resp()

        n._urlopen = fake_urlopen
        res = n.send("Subject line", "hello world")
        self.assertTrue(res["delivered"])
        self.assertIn("sendMessage", captured["url"])
        self.assertIn(b"chat_id=42", captured["data"])
        # The token must never be written to the log.
        with open(self.log, encoding="utf-8") as fh:
            self.assertNotIn("SECRETTOKEN123", fh.read())

    def test_email_detected_and_sent(self):
        n = notify.Notifier(env={
            "SOUNDSCOUT_SMTP_HOST": "smtp.example", "SOUNDSCOUT_SMTP_PORT": "587",
            "SOUNDSCOUT_SMTP_USER": "bot@example", "SOUNDSCOUT_SMTP_PASSWORD": "pw",
            "SOUNDSCOUT_EMAIL_FROM": "bot@example", "SOUNDSCOUT_EMAIL_TO": "me@example"})
        self.assertEqual(n.channels(), ["email"])
        sent = {}

        class FakeSMTP:
            def __init__(self, *a, **k):
                pass

            def starttls(self, context=None):
                sent["tls"] = True

            def login(self, user, pw):
                sent["login"] = (user, pw)

            def send_message(self, msg):
                sent["subject"] = msg["Subject"]

            def quit(self):
                sent["quit"] = True

        n._smtp_factory = FakeSMTP
        res = n.send("Daily report ready", "body text")
        self.assertTrue(res["delivered"])
        self.assertEqual(sent["subject"], "Daily report ready")
        self.assertTrue(sent.get("tls"))

    def test_send_never_raises_on_transport_failure(self):
        n = notify.Notifier(env={"TELEGRAM_BOT_TOKEN": "t", "TELEGRAM_CHAT_ID": "1"})

        def boom(*a, **k):
            raise RuntimeError("network down")

        n._urlopen = boom
        res = n.send("s", "m")  # must not raise
        self.assertFalse(res["delivered"])
        self.assertFalse(res["results"]["telegram"])

    def test_redact_secrets_helper(self):
        token = "1234567890:" + "A" * 35
        self.assertEqual(notify.redact_secrets("x bot%s y" % token), "x bot<redacted> y")
        self.assertEqual(notify.redact_secrets("plain text"), "plain text")

    def test_exception_carrying_token_is_redacted_in_log(self):
        """A transport error whose message embeds the request URL must not leak it."""
        token = "1234567890:" + "B" * 35
        n = notify.Notifier(env={"TELEGRAM_BOT_TOKEN": token, "TELEGRAM_CHAT_ID": "7"})

        def boom(req, timeout=None):
            raise RuntimeError("urlopen error: %s" % getattr(req, "full_url", req))

        n._urlopen = boom
        res = n.send("s", "m")
        self.assertFalse(res["delivered"])
        with open(self.log, encoding="utf-8") as fh:
            text = fh.read()
        self.assertNotIn(token, text)
        self.assertIn("bot<redacted>", text)


if __name__ == "__main__":
    unittest.main()
