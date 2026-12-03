"""Controlled multi-round research engine for SoundScout AI.

This package adds the *smarter* research layer on top of the existing
pipeline (``app.ai.research_pipeline``) and runner (``app.research_runner``):

* :mod:`app.research.topics`       - configurable genre x resource topic strategy
* :mod:`app.research.verification` - source URL validation + reachability
* :mod:`app.research.scoring`      - composite ranking score
* :mod:`app.research.dedupe`       - URL / title / domain de-duplication
* :mod:`app.research.session`      - a finite, stop-aware research session
* :mod:`app.research.errors`       - shared exceptions

Nothing here searches on its own: a session runs only when explicitly started.
"""

from .errors import SessionStopped  # noqa: F401

__all__ = ["SessionStopped"]
