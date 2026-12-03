"""Composite ranking score for research findings.

The existing database column ``relevance_score`` (0-10) is preserved. For
category-aware sessions we compute a *ranking* score that blends:

* model relevance to the topic             (dominant term)
* resource-type relevance (keyword match)  (configurable, keyword-driven)
* source availability (page actually fetched)
* freshness, **only when a reliable publication date is available**

We never fabricate a freshness date or invent quality evidence: when no date
is known, freshness contributes a neutral value instead of a made-up one.
"""

from __future__ import annotations

import datetime as _dt
from typing import Any, Optional

# Weights chosen so a perfect finding with a fresh, verified, on-target source
# lands at 10.0:  0.7*rel(<=10) + 2.0*match + 0.5*avail + 0.5*fresh = 10.0
REL_WEIGHT = 0.7
MATCH_WEIGHT = 2.0
AVAILABILITY_WEIGHT = 0.5
FRESHNESS_WEIGHT = 0.5

NEUTRAL_FRESHNESS = 0.5   # used when the publication date is unknown
FRESH_DAYS_DEFAULT = 30
STALE_DAYS_DEFAULT = 365


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def parse_date(value: Any) -> Optional[_dt.datetime]:
    """Parse an ISO-ish date/datetime string. Returns None when not reliable."""
    if not value:
        return None
    if isinstance(value, _dt.datetime):
        return value
    if isinstance(value, _dt.date):
        return _dt.datetime(value.year, value.month, value.day)
    text = str(value).strip()
    if not text:
        return None
    try:
        return _dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d %b %Y", "%b %d, %Y", "%Y-%m-%dT%H:%M:%S"):
        try:
            return _dt.datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _as_naive(dt: _dt.datetime) -> _dt.datetime:
    if dt.tzinfo is not None:
        return dt.astimezone(_dt.timezone.utc).replace(tzinfo=None)
    return dt


def freshness_factor(
    published: Any,
    now: Optional[_dt.datetime] = None,
    fresh_days: int = FRESH_DAYS_DEFAULT,
    stale_days: int = STALE_DAYS_DEFAULT,
) -> Optional[float]:
    """Return 1.0 for a fresh date, decaying to 0.0 as it ages.

    Returns ``None`` when no reliable date is available - the caller then uses
    :data:`NEUTRAL_FRESHNESS` so nothing is fabricated.
    """
    parsed = parse_date(published)
    if parsed is None:
        return None
    now_dt = _as_naive(now or _dt.datetime.utcnow())
    age_days = (now_dt - _as_naive(parsed)).days
    if age_days < 0:
        age_days = 0
    if age_days <= fresh_days:
        return 1.0
    if age_days >= stale_days:
        return 0.0
    span = max(1, stale_days - fresh_days)
    return round(1.0 - (age_days - fresh_days) / span, 4)


def resource_relevance(text: str, keywords: Any) -> float:
    """Fraction (0-1) of the target keywords present in ``text``.

    Two or more keyword hits count as a full match; this keeps a single generic
    word from dominating the score.
    """
    if not keywords:
        return 0.0
    haystack = (text or "").lower()
    hits = sum(1 for kw in keywords if kw and str(kw).lower() in haystack)
    return round(min(1.0, hits / 2.0), 4)


def rank_score(
    model_relevance: Any,
    resource_match: float = 0.0,
    verified: bool = False,
    freshness: Optional[float] = None,
) -> float:
    """Blend the signals above into a 0-10 ranking score."""
    try:
        rel = float(model_relevance)
    except (TypeError, ValueError):
        rel = 0.0
    rel = _clamp(rel, 0.0, 10.0)
    match = _clamp(float(resource_match or 0.0), 0.0, 1.0)
    fresh = NEUTRAL_FRESHNESS if freshness is None else _clamp(float(freshness), 0.0, 1.0)
    availability = 1.0 if verified else 0.0

    score = (
        REL_WEIGHT * rel
        + MATCH_WEIGHT * match
        + AVAILABILITY_WEIGHT * availability
        + FRESHNESS_WEIGHT * fresh
    )
    return round(_clamp(score, 0.0, 10.0), 2)
