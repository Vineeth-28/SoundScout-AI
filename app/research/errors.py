"""Shared exceptions for the research engine (no heavy imports)."""

from __future__ import annotations


class SessionStopped(Exception):
    """Raised to unwind a running round when a session stop is requested.

    Raised from inside the fetch loop so a stop takes effect promptly rather
    than only between rounds. Caught by the session runner, which marks the
    session ``Stopped`` and exits cleanly.
    """


class TopicConfigError(Exception):
    """Raised when the topic strategy configuration is unusable."""
