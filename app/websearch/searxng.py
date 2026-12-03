"""SearXNG search backend for SoundScout AI.

Queries a local SearXNG instance's JSON API (internal-only, bound to loopback).
SearXNG is the PRIMARY backend; :class:`~app.websearch.search.DuckDuckGoSearch`
remains the fallback.

Configuration (in priority order):
  1. ``base_url`` constructor argument
  2. ``SEARXNG_URL`` environment variable
  3. ``http://127.0.0.1:8888``

Requires ``search.formats`` to include ``json`` in the instance's settings.yml.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

import requests

from .search import SearchError, SearchResult

DEFAULT_SEARXNG_URL = "http://127.0.0.1:8888"
SEARXNG_URL_ENV = "SEARXNG_URL"


class SearXNGSearch:
    """Search via a local SearXNG instance's JSON API."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        timeout: float = 20,
        session: Optional[requests.Session] = None,
        language: str = "en",
        categories: Optional[str] = None,
    ) -> None:
        self.base_url = (
            base_url or os.environ.get(SEARXNG_URL_ENV) or DEFAULT_SEARXNG_URL
        ).rstrip("/")
        self.timeout = timeout
        self.language = language
        self.categories = categories
        self.session = session or requests.Session()
        self.session.headers.setdefault("Accept", "application/json")

    def search(
        self,
        query: str,
        max_results: int = 5,
        categories: Optional[str] = None,
        engines: Optional[str] = None,
        **kwargs: Any,
    ) -> List[SearchResult]:
        if not query or not query.strip():
            raise ValueError("query must be a non-empty string")

        params: Dict[str, str] = {
            "q": query,
            "format": "json",
            "language": self.language,
        }
        cats = categories or self.categories
        if cats:
            params["categories"] = cats
        if engines:
            params["engines"] = engines

        url = f"{self.base_url}/search"
        try:
            resp = self.session.get(url, params=params, timeout=self.timeout)
        except requests.RequestException as exc:
            raise SearchError(
                f"SearXNG unreachable at {self.base_url}: {exc}"
            ) from exc

        if resp.status_code != 200:
            raise SearchError(f"SearXNG HTTP {resp.status_code} from {url}")

        try:
            data = resp.json()
        except ValueError as exc:
            raise SearchError(
                "SearXNG did not return JSON (is 'json' in search.formats?)"
            ) from exc

        results: List[SearchResult] = []
        seen = set()
        for item in data.get("results", []):
            item_url = (item.get("url") or "").strip()
            if not item_url or item_url in seen:
                continue
            seen.add(item_url)
            results.append(
                SearchResult(
                    title=item.get("title", "") or "",
                    url=item_url,
                    snippet=item.get("content", "") or "",
                    # Only set when the instance actually reports it.
                    published_date=item.get("publishedDate") or "",
                )
            )
            if len(results) >= max_results:
                break
        return results
