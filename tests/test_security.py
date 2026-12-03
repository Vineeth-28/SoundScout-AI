"""Security unit tests: login rate limiting and security logging.

These exercise the process-local limiter with a fake clock (deterministic) and
confirm that security events are written to a rotating log with secrets never
present and attacker input sanitised (no log-line injection).
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.security import (  # noqa: E402
    LoginRateLimiter,
    build_limiter_from_env,
    log_event,
)


class FakeClock:
    def __init__(self, start=1000.0):
        self.t = start

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


class RateLimiterTests(unittest.TestCase):
    def test_allows_below_threshold_and_blocks_at_threshold(self):
        lim = LoginRateLimiter(max_attempts=3, window_seconds=300, clock=FakeClock())
        for _ in range(2):
            lim.record_failure("1.1.1.1")
        self.assertTrue(lim.check("1.1.1.1")[0])
        lim.record_failure("1.1.1.1")
        allowed, retry = lim.check("1.1.1.1")
        self.assertFalse(allowed)
        self.assertGreater(retry, 0)

    def test_limits_are_per_client(self):
        lim = LoginRateLimiter(max_attempts=2, window_seconds=300, clock=FakeClock())
        lim.record_failure("1.1.1.1")
        lim.record_failure("1.1.1.1")
        self.assertFalse(lim.check("1.1.1.1")[0])
        self.assertTrue(lim.check("2.2.2.2")[0])

    def test_window_expiry_frees_the_client(self):
        clock = FakeClock()
        lim = LoginRateLimiter(max_attempts=2, window_seconds=60, clock=clock)
        lim.record_failure("k")
        lim.record_failure("k")
        self.assertFalse(lim.check("k")[0])
        clock.advance(61)
        self.assertTrue(lim.check("k")[0])

    def test_success_clears_failures(self):
        lim = LoginRateLimiter(max_attempts=2, window_seconds=60, clock=FakeClock())
        lim.record_failure("k")
        lim.record_failure("k")
        self.assertFalse(lim.check("k")[0])
        lim.record_success("k")
        self.assertTrue(lim.check("k")[0])

    def test_success_logging_is_debounced_but_logs_recovery(self):
        clock = FakeClock()
        lim = LoginRateLimiter(max_attempts=5, window_seconds=300, clock=clock)
        self.assertTrue(lim.record_success("k"))    # first success -> log
        self.assertFalse(lim.record_success("k"))   # debounced within interval
        lim.record_failure("k")
        self.assertTrue(lim.record_success("k"))    # recovery after failure -> log

    def test_build_limiter_from_env(self):
        os.environ["DASHBOARD_MAX_LOGIN_ATTEMPTS"] = "3"
        os.environ["DASHBOARD_LOGIN_WINDOW_SECONDS"] = "60"
        try:
            lim = build_limiter_from_env()
        finally:
            os.environ.pop("DASHBOARD_MAX_LOGIN_ATTEMPTS", None)
            os.environ.pop("DASHBOARD_LOGIN_WINDOW_SECONDS", None)
        self.assertEqual(lim.max_attempts, 3)
        self.assertEqual(lim.window_seconds, 60)


class SecurityLogTests(unittest.TestCase):
    def test_log_event_sanitises_and_writes_one_line(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "sec.log")
            os.environ["DASHBOARD_SECURITY_LOG"] = path
            try:
                log_event("login_failed", "1.2.3.4", username="bob\nEVIL",
                          detail="x\ry")
                with open(path, encoding="utf-8") as fh:
                    data = fh.read()
            finally:
                os.environ.pop("DASHBOARD_SECURITY_LOG", None)
        self.assertIn("event=login_failed", data)
        self.assertIn("ip=1.2.3.4", data)
        self.assertIn("user=bob EVIL", data)
        self.assertNotIn("EVIL\n", data)
        self.assertEqual(data.count("\n"), 1)  # exactly one log line

    def test_log_event_never_contains_a_secret_argument(self):
        # log_event only ever records ip/user/detail; assert the signature stays
        # secret-free so no caller can smuggle a password into the log.
        import inspect
        params = list(inspect.signature(log_event).parameters)
        self.assertEqual(params, ["event", "ip", "username", "detail"])


if __name__ == "__main__":
    unittest.main()
