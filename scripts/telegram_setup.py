#!/usr/bin/env python3
"""Telegram notification setup for SoundScout AI (Priority 4).

Subcommands
-----------
    status          show which Telegram settings are configured (never prints values)
    set-token       prompt for the bot token (hidden input), verify with getMe, write .env
    set-chat-id     write a known chat id into .env
    detect-chat-id  call getUpdates and list the chats that have messaged the bot
    test            send a test message through app.notify.Notifier

Security rules baked in (do not relax them):

* the token is entered with :func:`getpass.getpass` - no echo, never in argv, never
  in shell history, never written to a log;
* the token is NEVER printed, not even truncated; only the bot ``@username``
  returned by ``getMe`` is shown as proof the token works;
* every error/exception message is run through :func:`redact` before it is shown,
  so an exception that happens to carry the request URL cannot leak the token;
* ``.env`` is rewritten atomically and forced to mode ``0600``.

Nothing here touches the dashboard, the research engine or the DB.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

ENV_PATH = os.path.join(PROJECT_ROOT, ".env")
IST = timezone(timedelta(hours=5, minutes=30))

# 1234567890:AA... (id digits, ':', ~35 url-safe chars)
TOKEN_RE = re.compile(r"^\d{6,12}:[A-Za-z0-9_-]{25,}$")
_TOKEN_IN_TEXT_RE = re.compile(r"bot\d{6,12}:[A-Za-z0-9_-]{25,}")
_TOKEN_BARE_RE = re.compile(r"\b\d{6,12}:[A-Za-z0-9_-]{25,}\b")

# Overridable seam so unit tests can run without real network I/O.
_urlopen = urllib.request.urlopen


def redact(text) -> str:
    """Strip anything shaped like a bot token from text that may be displayed."""
    out = _TOKEN_IN_TEXT_RE.sub("bot<redacted>", str(text))
    return _TOKEN_BARE_RE.sub("<redacted>", out)


# --------------------------------------------------------------------------- #
# .env handling
# --------------------------------------------------------------------------- #
def read_env(path=None) -> dict:
    """Parse KEY=VALUE pairs from ``.env`` (comments/blanks skipped)."""
    path = path or ENV_PATH
    values = {}
    if not os.path.exists(path):
        return values
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, _, value = stripped.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def write_env(updates, path=None) -> str:
    """Atomically update keys in ``.env``, preserving every other line.

    The file is left at mode 0600 (it holds secrets). No value is printed.
    """
    path = path or ENV_PATH
    lines = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()

    remaining = dict(updates)
    out = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in remaining:
                out.append("%s=%s" % (key, remaining.pop(key)))
                continue
        out.append(line)
    for key, value in remaining.items():
        out.append("%s=%s" % (key, value))

    text = "\n".join(out).rstrip("\n") + "\n"
    directory = os.path.dirname(os.path.abspath(path)) or "."
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".env.tmp.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    os.chmod(path, 0o600)
    return path


def configured_token(env=None) -> str:
    """Token from .env first, then the process environment. Never printed."""
    values = read_env() if env is None else env
    return (values.get("TELEGRAM_BOT_TOKEN")
            or os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()


def configured_chat_id(env=None) -> str:
    values = read_env() if env is None else env
    return (values.get("TELEGRAM_CHAT_ID")
            or os.environ.get("TELEGRAM_CHAT_ID") or "").strip()


# --------------------------------------------------------------------------- #
# Telegram API
# --------------------------------------------------------------------------- #
def api(token, method, params=None, timeout=20) -> dict:
    """Call the Bot API. Returns Telegram's JSON, or a redacted error dict."""
    url = "https://api.telegram.org/bot%s/%s" % (token, method)
    data = urllib.parse.urlencode(params).encode() if params else None
    req = urllib.request.Request(url, data=data)
    try:
        with _urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8", "replace"))
        except Exception:  # noqa: BLE001
            payload = {}
        return {"ok": False,
                "error_code": exc.code,
                "description": redact(payload.get("description")
                                      or "HTTP %s" % exc.code)}
    except Exception as exc:  # noqa: BLE001 - never let a raw error leak the URL
        return {"ok": False, "description": redact("%s: %s" % (type(exc).__name__, exc))}


def _fmt_ts(epoch) -> str:
    if not epoch:
        return "-"
    try:
        moment = datetime.fromtimestamp(int(epoch), tz=timezone.utc)
    except (ValueError, OSError, OverflowError):
        return "-"
    return "%s UTC (%s IST)" % (moment.strftime("%Y-%m-%d %H:%M"),
                                moment.astimezone(IST).strftime("%Y-%m-%d %H:%M"))


def _chat_label(chat) -> str:
    for key in ("title", "username", "first_name", "last_name"):
        if chat.get(key):
            return str(chat[key])
    return "(unnamed)"


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #
def cmd_status(args) -> int:
    values = read_env()
    token = configured_token(values)
    chat = configured_chat_id(values)
    source = lambda key: ("(from .env)" if key in values and values[key]
                          else ("(from environment)" if os.environ.get(key) else ""))
    print("env file: %s (%s)" % (ENV_PATH,
                                 "mode 0%s" % oct(os.stat(ENV_PATH).st_mode & 0o777)[2:]
                                 if os.path.exists(ENV_PATH) else "missing"))
    print("TELEGRAM_BOT_TOKEN: %s%s" % (
        "set (%d chars)" % len(token) if token else "NOT SET", " " + source("TELEGRAM_BOT_TOKEN")))
    print("TELEGRAM_CHAT_ID:   %s%s" % (
        chat if chat else "NOT SET", " " + source("TELEGRAM_CHAT_ID")))

    from app.notify import Notifier
    merged = dict(os.environ)
    merged.update({k: v for k, v in values.items() if v})
    channels = Notifier(env=merged).channels()
    print("notifier channels:  %s" % (channels or "[] (notifier is a logging no-op)"))
    return 0


def store_token(token: str) -> int:
    """Validate + verify + persist a token. Returns an exit code. Prints no secret."""
    token = (token or "").strip()
    if not token:
        print("no token entered; nothing written.")
        return 2
    if not TOKEN_RE.match(token):
        print("that does not look like a bot token (expected <digits>:<35 chars>); "
              "nothing written. Copy it from BotFather exactly.")
        return 2

    me = api(token, "getMe")
    if not me.get("ok"):
        print("Telegram rejected the token (%s). Rotate it in BotFather and try again; "
              "nothing written." % me.get("description", "unknown error"))
        return 2

    result = me.get("result") or {}
    write_env({"TELEGRAM_BOT_TOKEN": token})
    print("OK: token verified by getMe and stored in %s (mode 0600)." % ENV_PATH)
    print("bot: @%s (%s)" % (result.get("username", "?"), result.get("first_name", "")))
    return 0


def cmd_set_token(args) -> int:
    print("Paste the NEW token from BotFather. Input is hidden and is never echoed, "
          "logged or passed on the command line.")
    try:
        token = getpass.getpass("bot token: ")
    except (EOFError, KeyboardInterrupt):
        print("\naborted; nothing written.")
        return 2
    except Exception as exc:  # noqa: BLE001 - no tty (piped stdin)
        print("cannot read hidden input (%s); run this from a terminal."
              % redact(type(exc).__name__))
        return 2
    return store_token(token)


def cmd_set_chat_id(args) -> int:
    chat_id = (args.chat_id or "").strip()
    if not re.match(r"^-?\d{5,20}$", chat_id):
        print("chat id must be a number (a supergroup/channel id is negative); nothing written.")
        return 2
    write_env({"TELEGRAM_CHAT_ID": chat_id})
    print("OK: TELEGRAM_CHAT_ID=%s stored in %s." % (chat_id, ENV_PATH))
    return 0


def cmd_detect_chat_id(args) -> int:
    token = configured_token()
    if not token:
        print("TELEGRAM_BOT_TOKEN is not configured yet; run 'set-token' first "
              "(this script never handles a token from chat).")
        return 2

    res = api(token, "getUpdates", {"limit": 100, "timeout": 0})
    if not res.get("ok"):
        code = res.get("error_code")
        print("getUpdates failed: %s" % res.get("description", "unknown error"))
        if code == 409:
            print("Telegram reports a webhook is set for this bot, which blocks getUpdates. "
                  "Either remove it (BotFather/deleteWebhook) or set the id manually: "
                  "telegram_setup.py set-chat-id <id>")
        elif code == 401:
            print("The stored token is no longer valid. Rotate it in BotFather, then run "
                  "'set-token' again.")
        return 2

    chats = {}
    for update in res.get("result") or []:
        message = (update.get("message") or update.get("edited_message")
                   or update.get("channel_post") or update.get("my_chat_member") or {})
        chat = message.get("chat") or {}
        chat_id = chat.get("id")
        if chat_id is None:
            continue
        entry = chats.setdefault(chat_id, {
            "id": chat_id, "type": chat.get("type", "?"),
            "label": _chat_label(chat), "count": 0, "last_text": "", "last_date": 0,
        })
        entry["count"] += 1
        if message.get("date", 0) >= entry["last_date"]:
            entry["last_date"] = message.get("date", 0)
            entry["last_text"] = (message.get("text")
                                  or message.get("caption") or "")[:60]

    if not chats:
        print("No updates found. Telegram only serves ~the last 24h and only messages "
              "sent AFTER the bot existed: open the bot in Telegram, press /start and "
              "send a message (e.g. 'hello'), then rerun this command.")
        return 2

    print("Chats that have messaged this bot (%d):" % len(chats))
    for entry in sorted(chats.values(), key=lambda e: e["last_date"], reverse=True):
        print("  id=%s  type=%s  name=%s  messages=%d" % (
            entry["id"], entry["type"], entry["label"], entry["count"]))
        print("      last: %r at %s" % (entry["last_text"], _fmt_ts(entry["last_date"])))

    chosen = args.chat_id or (sorted(chats.values(), key=lambda e: e["last_date"],
                                     reverse=True)[0]["id"])
    if args.chat_id:
        if int(args.chat_id) not in chats:
            print("warning: id %s was not among the chats above; writing it anyway."
                  % args.chat_id)
        chosen = args.chat_id
    elif len(chats) > 1:
        print("multiple chats found; defaulting to the most recently active one "
              "(override with --chat-id).")

    if args.write:
        write_env({"TELEGRAM_CHAT_ID": str(chosen)})
        print("OK: TELEGRAM_CHAT_ID=%s stored in %s." % (chosen, ENV_PATH))
    else:
        print("detected chat id: %s  (rerun with --write to store it)" % chosen)
    return 0


def cmd_test(args) -> int:
    from app.notify import Notifier

    values = read_env()
    token = configured_token(values)
    chat = configured_chat_id(values)
    if not token or not chat:
        print("not configured: TELEGRAM_BOT_TOKEN=%s TELEGRAM_CHAT_ID=%s. Run 'set-token' "
              "and 'detect-chat-id --write' first."
              % ("set" if token else "missing", "set" if chat else "missing"))
        return 2

    merged = dict(os.environ)
    merged.update({k: v for k, v in values.items() if v})
    now = datetime.now(IST)
    subject = "SoundScout AI: Telegram notifier test"
    body = ("Test message sent %s IST.\nTelegram notifications are configured and "
            "working." % now.strftime("%Y-%m-%d %H:%M:%S"))

    result = Notifier(env=merged).send(subject, body)
    print("channels:  %s" % result.get("channels"))
    print("per-channel results: %s" % result.get("results"))
    print("delivered: %s" % bool(result.get("delivered")))

    log_path = os.environ.get("SOUNDSCOUT_NOTIFY_LOG") or os.path.join(
        PROJECT_ROOT, "logs", "notifications.log")
    leaked = False
    if os.path.exists(log_path):
        with open(log_path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        leaked = bool(TOKEN_RE.search(text) or _TOKEN_IN_TEXT_RE.search(text)
                      or (token and token in text))
    print("secret check: token absent from %s: %s" % (log_path, not leaked))
    if leaked:
        print("WARNING: a token-shaped string reached the notify log; rotate the token "
              "in BotFather.")
    return 0 if result.get("delivered") else 1


# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="show configured/unconfigured (no values printed)")
    sub.add_parser("set-token", help="securely enter and store the bot token")
    p_chat = sub.add_parser("set-chat-id", help="store a known chat id")
    p_chat.add_argument("chat_id")
    p_detect = sub.add_parser("detect-chat-id", help="list chats via getUpdates")
    p_detect.add_argument("--write", action="store_true",
                          help="store the detected chat id in .env")
    p_detect.add_argument("--chat-id", default=None, help="choose a specific chat id")
    sub.add_parser("test", help="send a test message through the notifier")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    handlers = {
        "status": cmd_status,
        "set-token": cmd_set_token,
        "set-chat-id": cmd_set_chat_id,
        "detect-chat-id": cmd_detect_chat_id,
        "test": cmd_test,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
