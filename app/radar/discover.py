"""Plugin + Max for Live discovery: search -> deny-gate -> parse -> persist.

Reuses the existing web stack (SearXNG + PageExtractor) and is budget-safe by
construction: parsing is deterministic, so a radar pass costs **no API spend**.
The searcher/extractor are injectable so tests run fully offline.
"""

from __future__ import annotations

import os
import time
from typing import Any, Dict, List, Optional

from . import parse as parse_mod
from .sources import (categories_for, is_denied, is_fetchable, is_priority,
                      load_sources, queries_for)

DEFAULT_KINDS = ("plugin", "m4l")

# A store needs at least one sign the page is actually about a tool. Without this,
# general search engines surface unrelated pages (Q&A sites, forums, adult sites).
_TOOL_TOKENS = ("vst", "vst3", "au ", "audio unit", "aax", "clap", "plugin",
                "max for live", "m4l", "device", "synthesizer", "synth", "effect")


def looks_like_tool(item, text: str) -> bool:
    """True when a parsed result plausibly describes a plugin/device."""
    if item.get("category"):
        return True
    if (item.get("relevance_score") or 0) > 0:
        return True
    return any(tok in text for tok in _TOOL_TOKENS)


def _default_searcher():
    from app.websearch.searxng import SearXNGSearch
    return SearXNGSearch()


def _default_extractor():
    from app.websearch.extract import PageExtractor
    return PageExtractor()


class RadarDiscovery:
    """Runs bounded discovery for the plugin / m4l radars."""

    def __init__(self, db, searcher=None, extractor=None, data: Optional[Dict[str, Any]] = None,
                 log=None, fetch_delay: float = 0.25, sources_path: Optional[str] = None):
        self.db = db
        self.data = data if data is not None else load_sources(sources_path)
        self._searcher = searcher
        self._extractor = extractor
        self.log = log or (lambda *_: None)
        self.fetch_delay = fetch_delay
        # Pin reliable SearXNG engines: duckduckgo/google cse routinely return
        # "timeout"/"Suspended: too many requests", which would make a scan
        # silently discover nothing. Overridable via env or the policy file.
        self.engines = (self.data.get("engines")
                        or os.environ.get("SOUNDSCOUT_RADAR_ENGINES")
                        or "bing,brave")

    @property
    def searcher(self):
        if self._searcher is None:
            self._searcher = _default_searcher()
        return self._searcher

    @property
    def extractor(self):
        if self._extractor is None:
            self._extractor = _default_extractor()
        return self._extractor

    def _kinds(self, kind: str) -> List[str]:
        if kind in ("all", None, ""):
            return list(DEFAULT_KINDS)
        return [kind]

    def run(self, kind: str = "all", max_results: int = 8, max_pages: int = 40,
            fetch_pages: bool = True) -> Dict[str, int]:
        counts = {"queries": 0, "found": 0, "new": 0, "updated": 0, "dupes": 0,
                  "blocked": 0, "rejected": 0, "errors": 0, "pages_fetched": 0}
        for k in self._kinds(kind):
            for q in queries_for(k, self.data):
                counts["queries"] += 1
                try:
                    if self.engines:
                        try:
                            results = self.searcher.search(
                                q, max_results=max_results, engines=self.engines) or []
                        except TypeError:
                            # Searcher without an `engines` kwarg (e.g. a test fake).
                            results = self.searcher.search(q, max_results=max_results) or []
                    else:
                        results = self.searcher.search(q, max_results=max_results) or []
                except Exception as exc:  # noqa: BLE001
                    counts["errors"] += 1
                    self.log("search error for %r: %s" % (q, exc))
                    continue
                for res in results:
                    url = res.get("url") if isinstance(res, dict) else getattr(res, "url", "")
                    if not url:
                        continue
                    if is_denied(url, self.data):
                        counts["blocked"] += 1
                        continue
                    if not is_fetchable(url, self.data):
                        continue
                    counts["found"] += 1
                    title = res.get("title") if isinstance(res, dict) else getattr(res, "title", "")
                    snippet = res.get("snippet") if isinstance(res, dict) else getattr(res, "snippet", "")
                    published = res.get("published_date") if isinstance(res, dict) else getattr(res, "published_date", "")
                    page_text = ""
                    if fetch_pages and counts["pages_fetched"] < max_pages:
                        try:
                            page_text = self.extractor.fetch_text(url) or ""
                            counts["pages_fetched"] += 1
                            if self.fetch_delay:
                                time.sleep(self.fetch_delay)
                        except Exception as exc:  # noqa: BLE001
                            counts["errors"] += 1
                            self.log("fetch error %s: %s" % (url, exc))
                    item = parse_mod.parse_item(k, title, url, snippet, page_text,
                                                published, self.data)
                    if not looks_like_tool(item, _text(title, snippet, page_text)):
                        counts["rejected"] += 1
                        continue
                    item["source_domain"] = _domain(url)
                    item["verified"] = 1 if is_priority(url, self.data) else item.get("verified", 0)
                    try:
                        outcome = self.db.upsert_radar_item(item)
                    except Exception as exc:  # noqa: BLE001
                        counts["errors"] += 1
                        self.log("store error %s: %s" % (url, exc))
                        continue
                    if outcome == "new":
                        counts["new"] += 1
                    elif outcome == "update":
                        counts["updated"] += 1
                    elif outcome == "blocked":
                        counts["blocked"] += 1
                    else:
                        counts["dupes"] += 1
        return counts


def _domain(url: str) -> str:
    from urllib.parse import urlparse
    try:
        return (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""


def _text(*parts) -> str:
    return " ".join(str(p or "") for p in parts).lower()


def scan(db, kind: str = "all", max_results: int = 8, max_pages: int = 40,
         fetch_pages: bool = True, log=None) -> Dict[str, int]:
    """Convenience wrapper used by the CLI script."""
    return RadarDiscovery(db, log=log).run(kind=kind, max_results=max_results,
                                           max_pages=max_pages, fetch_pages=fetch_pages)
