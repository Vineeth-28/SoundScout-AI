"""Security helpers for the SoundScout AI dashboard.

Two concerns, both consumed by the HTTP Basic auth guard in ``app.main``:

* **Login rate limiting** - a small, in-process, per-client-IP sliding window of
  failed authentication attempts. After ``DASHBOARD_MAX_LOGIN_ATTEMPTS``
  failures within ``DASHBOARD_LOGIN_WINDOW_SECONDS`` the client is locked out
  for the rest of the window, which blunts brute-force password guessing. It is
  intentionally process-local: the dashboard is a single systemd service, so no
  shared store is needed and no extra dependency is introduced.

* **Security logging** - failed logins and (debounced) successful logins are
  appended to ``logs/security.log`` through a rotating handler, so the file
  cannot grow without bound. Passwords and API keys are NEVER written; only the
  client IP and the attempted username are recorded, and every value is
  sanitised so attacker-supplied text cannot forge log lines.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections import deque
from logging.handlers import RotatingFileHandler

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_SECURITY_LOG = os.path.join(PROJECT_ROOT, "logs", "security.log")


def _env_int(name, default):
    """Read a positive int from the environment, falling back to ``default``."""
    raw = os.environ.get(name)
    if raw in (None, ""):
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def _sanitize(value):
    """Collapse newlines/control chars so a value cannot forge a log line."""
    if value is None:
        return "-"
    text = str(value).replace("\r", " ").replace("\n", " ")
    text = "".join(ch for ch in text if ch == " " or ch.isprintable())
    return text[:200] or "-"


class LoginRateLimiter:
    """Sliding-window failed-login limiter, safe for a threaded server."""

    def __init__(self, max_attempts=10, window_seconds=300, lockout_seconds=900,
                 clock=time.monotonic):
        self.max_attempts = max(1, int(max_attempts))
        self.window_seconds = max(1, int(window_seconds))
        self.lockout_seconds = max(1, int(lockout_seconds))
        self._clock = clock
        self._failures = {}          # key -> deque[monotonic ts]
        self._last_success_log = {}  # key -> monotonic ts of last success log
        self._lock = threading.Lock()

    def _prune(self, key, now):
        """Drop failures older than the window; return the live deque or None."""
        dq = self._failures.get(key)
        if not dq:
            return None
        cutoff = now - self.window_seconds
        while dq and dq[0] < cutoff:
            dq.popleft()
        if not dq:
            self._failures.pop(key, None)
            return None
        return dq

    def check(self, key):
        """Return ``(allowed, retry_after_seconds)`` for ``key``."""
        now = self._clock()
        with self._lock:
            dq = self._prune(key, now)
            if dq and len(dq) >= self.max_attempts:
                retry = int(max(1, self.window_seconds - (now - dq[0])))
                return False, retry
        return True, 0

    def record_failure(self, key):
        """Record one failed authentication for ``key``."""
        now = self._clock()
        with self._lock:
            dq = self._prune(key, now)
            if dq is None:
                dq = deque()
                self._failures[key] = dq
            dq.append(now)

    def record_success(self, key, log_interval_seconds=300):
        """Clear failures for ``key``; report whether a success should be logged.

        A success is worth logging when the client had recent failures (a
        recovery) or when it has not been logged within ``log_interval_seconds``
        (so a normal session is not logged on every single request).
        """
        now = self._clock()
        with self._lock:
            had_failures = bool(self._failures.pop(key, None))
            last = self._last_success_log.get(key)
            should_log = (had_failures or last is None
                          or (now - last) >= log_interval_seconds)
            if should_log:
                self._last_success_log[key] = now
            if len(self._last_success_log) > 1000:
                cutoff = now - max(log_interval_seconds, self.window_seconds)
                for stale in [k for k, t in self._last_success_log.items()
                              if t < cutoff]:
                    self._last_success_log.pop(stale, None)
        return should_log


_LOGGERS = {}
_LOGGER_LOCK = threading.Lock()


def get_security_logger(path=None):
    """Return a cached rotating logger for ``path`` (env-configurable)."""
    path = path or os.environ.get("DASHBOARD_SECURITY_LOG") or DEFAULT_SECURITY_LOG
    with _LOGGER_LOCK:
        logger = _LOGGERS.get(path)
        if logger is not None:
            return logger
        logger = logging.getLogger("soundscout.security.%d" % (abs(hash(path)) % 10**8))
        logger.setLevel(logging.INFO)
        logger.propagate = False
        if not logger.handlers:
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                handler = RotatingFileHandler(
                    path, maxBytes=1_000_000, backupCount=5, encoding="utf-8")
                handler.setFormatter(logging.Formatter(
                    "%(asctime)s %(levelname)s %(message)s",
                    datefmt="%Y-%m-%d %H:%M:%S"))
                logger.addHandler(handler)
            except OSError:
                logger.addHandler(logging.NullHandler())
        _LOGGERS[path] = logger
        return logger


def log_event(event, ip, username=None, detail=None):
    """Append a sanitised security event. NEVER pass secrets to this function."""
    parts = ["event=%s" % _sanitize(event), "ip=%s" % _sanitize(ip)]
    if username is not None:
        parts.append("user=%s" % _sanitize(username))
    if detail:
        parts.append("detail=%s" % _sanitize(detail))
    logger = get_security_logger()
    logger.info(" ".join(parts))
    for handler in logger.handlers:
        try:
            handler.flush()
        except Exception:  # noqa: BLE001 - flushing must never raise
            pass


def build_limiter_from_env():
    """Construct a :class:`LoginRateLimiter` from ``DASHBOARD_*`` env vars."""
    return LoginRateLimiter(
        max_attempts=_env_int("DASHBOARD_MAX_LOGIN_ATTEMPTS", 10),
        window_seconds=_env_int("DASHBOARD_LOGIN_WINDOW_SECONDS", 300),
        lockout_seconds=_env_int("DASHBOARD_LOCKOUT_SECONDS", 900),
    )
