"""Notifications for SoundScout AI (Priority 4).

Two optional channels, selected purely by configuration — whichever is set up
gets used, and both may be used at once:

* **Telegram** — ``TELEGRAM_BOT_TOKEN`` + ``TELEGRAM_CHAT_ID``.
* **Email**    — ``SOUNDSCOUT_SMTP_HOST``, ``SOUNDSCOUT_SMTP_PORT`` (default 587),
  ``SOUNDSCOUT_SMTP_USER``, ``SOUNDSCOUT_SMTP_PASSWORD``, ``SOUNDSCOUT_EMAIL_FROM``,
  ``SOUNDSCOUT_EMAIL_TO``. Port 465 uses implicit TLS; otherwise STARTTLS.

If no channel is configured the notifier is a safe no-op: it records the message
to ``logs/notifications.log`` and reports ``delivered=False``.

Safe notification handling is a hard rule here: :meth:`Notifier.send` NEVER
raises — every failure is caught, logged, and reported in the return value, so a
broken notification can never abort a research run.

A second hard rule: no credential may reach a log. Every line written to the
notify log passes through :func:`redact_secrets`, which strips anything shaped
like a Telegram bot token — including tokens embedded in an exception message
that carries the request URL.
"""

from __future__ import annotations

import json
import logging
import os
import re
import smtplib
import ssl
import urllib.parse
import urllib.request
from email.message import EmailMessage
from logging.handlers import RotatingFileHandler

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_NOTIFY_LOG = os.path.join(PROJECT_ROOT, "logs", "notifications.log")
TELEGRAM_MAX_CHARS = 3900  # Telegram's limit is 4096; leave headroom.

# Bot tokens look like ``1234567890:AA...`` (id, colon, ~35 url-safe chars).
# Anything matching is scrubbed before it can be written to a log.
_TOKEN_IN_TEXT_RE = re.compile(r"bot\d{6,12}:[A-Za-z0-9_-]{25,}")
_TOKEN_BARE_RE = re.compile(r"\b\d{6,12}:[A-Za-z0-9_-]{25,}\b")

_LOGGERS = {}
_LOGGER_LOCK = __import__("threading").Lock()


def get_notify_logger(path=None):
    """Return a cached rotating logger for the notification log."""
    path = path or os.environ.get("SOUNDSCOUT_NOTIFY_LOG") or DEFAULT_NOTIFY_LOG
    with _LOGGER_LOCK:
        logger = _LOGGERS.get(path)
        if logger is not None:
            return logger
        logger = logging.getLogger("soundscout.notify.%d" % (abs(hash(path)) % 10**8))
        logger.setLevel(logging.INFO)
        logger.propagate = False
        if not logger.handlers:
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3,
                                              encoding="utf-8")
                handler.setFormatter(logging.Formatter(
                    "%(asctime)s %(levelname)s %(message)s",
                    datefmt="%Y-%m-%d %H:%M:%S"))
                logger.addHandler(handler)
            except OSError:
                logger.addHandler(logging.NullHandler())
        _LOGGERS[path] = logger
        return logger


def redact_secrets(text):
    """Return ``text`` with anything shaped like a bot token removed."""
    out = _TOKEN_IN_TEXT_RE.sub("bot<redacted>", str(text))
    return _TOKEN_BARE_RE.sub("<redacted>", out)


def _log(message):
    logger = get_notify_logger()
    logger.info(redact_secrets(message).replace("\n", " "))
    for handler in logger.handlers:
        try:
            handler.flush()
        except Exception:  # noqa: BLE001
            pass


class Notifier:
    """Config-driven multi-channel notifier (never raises on send)."""

    def __init__(self, env=None, timeout=15):
        self.env = env if env is not None else os.environ
        self.timeout = timeout
        # Overridable seams so tests can avoid real network I/O.
        self._urlopen = urllib.request.urlopen
        self._smtp_factory = None  # default resolved per-send

    # -- channel detection ------------------------------------------------ #
    def telegram_config(self):
        token = (self.env.get("TELEGRAM_BOT_TOKEN") or "").strip()
        chat = (self.env.get("TELEGRAM_CHAT_ID") or "").strip()
        return (token, chat) if token and chat else None

    def email_config(self):
        host = (self.env.get("SOUNDSCOUT_SMTP_HOST") or "").strip()
        to = (self.env.get("SOUNDSCOUT_EMAIL_TO") or "").strip()
        if not host or not to:
            return None
        return {
            "host": host,
            "port": int(self.env.get("SOUNDSCOUT_SMTP_PORT") or 587),
            "user": (self.env.get("SOUNDSCOUT_SMTP_USER") or "").strip(),
            "password": self.env.get("SOUNDSCOUT_SMTP_PASSWORD") or "",
            "sender": (self.env.get("SOUNDSCOUT_EMAIL_FROM")
                       or self.env.get("SOUNDSCOUT_SMTP_USER") or "").strip(),
            "to": to,
        }

    def channels(self):
        names = []
        if self.telegram_config():
            names.append("telegram")
        if self.email_config():
            names.append("email")
        return names

    # -- transports ------------------------------------------------------- #
    def _send_telegram(self, subject, message):
        token, chat = self.telegram_config()
        text = f"{subject}\n\n{message}"[:TELEGRAM_MAX_CHARS]
        data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        req = urllib.request.Request(url, data=data)
        with self._urlopen(req, timeout=self.timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
        ok = '"ok":true' in body.replace(" ", "")
        if not ok:
            _log(f"telegram send not ok: {body[:200]}")
        return ok

    def _send_email(self, subject, message):
        cfg = self.email_config()
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = cfg["sender"]
        msg["To"] = cfg["to"]
        msg.set_content(message)
        factory = self._smtp_factory
        if cfg["port"] == 465:
            smtp = (factory or smtplib.SMTP_SSL)(cfg["host"], cfg["port"],
                                                 timeout=self.timeout,
                                                 context=ssl.create_default_context())
        else:
            smtp = (factory or smtplib.SMTP)(cfg["host"], cfg["port"],
                                             timeout=self.timeout)
        try:
            if cfg["port"] != 465:
                smtp.starttls(context=ssl.create_default_context())
            if cfg["user"]:
                smtp.login(cfg["user"], cfg["password"])
            smtp.send_message(msg)
        finally:
            try:
                smtp.quit()
            except Exception:  # noqa: BLE001
                pass
        return True

    # -- public API ------------------------------------------------------- #
    def send(self, subject, message):
        """Send to every configured channel. Never raises.

        Returns ``{"delivered": bool, "channels": [...], "results": {...}}``.
        With no channel configured the message is written to the notify log and
        ``delivered`` is False.
        """
        names = self.channels()
        results = {}
        if not names:
            _log(f"[no channel configured] {subject}: {message}")
            return {"delivered": False, "channels": [], "results": {}, "logged": True}
        delivered = False
        for name in names:
            try:
                if name == "telegram":
                    ok = self._send_telegram(subject, message)
                else:
                    ok = self._send_email(subject, message)
            except Exception as exc:  # noqa: BLE001 - safe notification handling
                ok = False
                _log(f"{name} notification failed: {type(exc).__name__}: {exc}")
            results[name] = ok
            delivered = delivered or ok
        if delivered:
            _log(f"delivered via {[n for n, ok in results.items() if ok]}: {subject}")
        else:
            _log(f"delivery FAILED ({results}): {subject}")
        return {"delivered": delivered, "channels": names, "results": results}


def notify_event(subject, message, notifier=None):
    """Convenience wrapper: send with a default Notifier (never raises)."""
    try:
        return (notifier or Notifier()).send(subject, message)
    except Exception as exc:  # noqa: BLE001
        _log(f"notify_event error: {exc}")
        return {"delivered": False, "channels": [], "results": {}}
