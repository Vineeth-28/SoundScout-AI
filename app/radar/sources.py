"""Source policy for the Plugin + Max for Live radars.

Central, editable policy (``data/radar_sources.json``):

* ``deny_brands`` are HARD-BLOCKED. :func:`is_denied` inspects the hostname's
  domain labels; a label that equals or starts with a denied brand means the URL
  is refused BEFORE fetch, before storage, and is never rendered or linked. This
  also catches those domains when a search engine merely *surfaces* them.
* ``priority_domains`` mark preferred / authorised sources (used for ranking and
  an "official/authorised" hint). They are NOT an allowlist -- the long tail of
  official developer sites cannot be enumerated, so everything not denied is
  discoverable.

Nothing here fetches the network; it is pure policy.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List
from urllib.parse import urlparse

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_SOURCES_FILE = os.path.join(PROJECT_ROOT, "data", "radar_sources.json")

_CACHE: Dict[str, Any] = {}


def sources_path(path: str | None = None) -> str:
    return path or os.environ.get("SOUNDSCOUT_RADAR_SOURCES") or DEFAULT_SOURCES_FILE


def load_sources(path: str | None = None, use_cache: bool = True) -> Dict[str, Any]:
    """Load + validate the policy file. Safe fallback if it is missing/corrupt."""
    p = sources_path(path)
    if use_cache and p in _CACHE:
        return _CACHE[p]
    try:
        with open(p, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        data = {}
    data.setdefault("deny_brands", [])
    data.setdefault("nonproduct_brands", [])
    data.setdefault("priority_domains", [])
    data.setdefault("plugin_categories", [])
    data.setdefault("m4l_categories", [])
    data.setdefault("category_keywords", {})
    data.setdefault("genre_keywords", {})
    data.setdefault("queries", {"plugin": [], "m4l": []})
    # normalise
    data["deny_brands"] = [str(b).lower().strip() for b in data["deny_brands"] if str(b).strip()]
    data["nonproduct_brands"] = [str(b).lower().strip()
                                 for b in data["nonproduct_brands"] if str(b).strip()]
    data["priority_domains"] = [str(d).lower().strip() for d in data["priority_domains"] if str(d).strip()]
    if use_cache:
        _CACHE[p] = data
    return data


def hostname_of(url: Any) -> str:
    try:
        return (urlparse(str(url or "")).hostname or "").lower()
    except ValueError:
        return ""


def is_denied(url: Any, data: Dict[str, Any] | None = None) -> bool:
    """True when the URL's host matches the hard denylist (warez/piracy brands).

    Matching is per domain LABEL (equal or prefix) so it is TLD-independent and
    subdomain-aware, while avoiding accidental substring hits inside a longer
    unrelated word (e.g. a label must *start with* the brand).
    """
    data = data or load_sources()
    host = hostname_of(url)
    if not host:
        return False
    labels = host.split(".")
    for brand in list(data["deny_brands"]) + list(data.get("nonproduct_brands") or []):
        if not brand:
            continue
        for label in labels:
            if label == brand or label.startswith(brand):
                return True
    return False


def is_priority(url: Any, data: Dict[str, Any] | None = None) -> bool:
    """True when the URL is on a preferred/authorised domain (ranking hint only)."""
    data = data or load_sources()
    host = hostname_of(url)
    if not host:
        return False
    return any(host == d or host.endswith("." + d) for d in data["priority_domains"])


def is_fetchable(url: Any, data: Dict[str, Any] | None = None) -> bool:
    """The single gate used before any fetch/store/link: not denied, http(s).

    A hostname is required — search engines sometimes return redirect wrappers
    like ``http:///go/v1/...`` that have a scheme but no host.
    """
    if not url:
        return False
    try:
        parsed = urlparse(str(url))
    except ValueError:
        return False
    if (parsed.scheme or "").lower() not in ("http", "https"):
        return False
    if not (parsed.hostname or "").strip():
        return False
    return not is_denied(url, data)


def queries_for(kind: str, data: Dict[str, Any] | None = None) -> List[str]:
    data = data or load_sources()
    return list((data.get("queries") or {}).get(kind) or [])


def categories_for(kind: str, data: Dict[str, Any] | None = None) -> List[str]:
    data = data or load_sources()
    key = "m4l_categories" if kind == "m4l" else "plugin_categories"
    return list(data.get(key) or [])
