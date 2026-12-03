"""Free web search via DuckDuckGo's HTML endpoint.

No API key or account is required. This scrapes ``https://html.duckduckgo.com``
which returns a lightweight, static results page - a suitable free search
method for a personal research agent. Be considerate: keep result counts small.
"""

from __future__ import annotations

import html as _html
import re
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, unquote, urlparse

import requests

DDG_HTML_ENDPOINT = "https://html.duckduckgo.com/html/"
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) SoundScoutAI/1.0 Safari/537.36"
)
# DuckDuckGo serves an anti-bot "anomaly" challenge (HTTP 202, zero results)
# unless the request looks like a browser. A browser-like Accept header is
# required; Accept-Language improves result locality.
DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Origin": "https://html.duckduckgo.com",
    "Referer": "https://html.duckduckgo.com/",
}


class SearchError(RuntimeError):
    """Raised when a search cannot be completed."""


class SearchBlocked(SearchError):
    """Raised when the search provider returns an anti-bot challenge."""


class SearchResult(dict):
    """A single search hit: ``{title, url, snippet}``.

    ``published_date`` is populated only when the provider actually reports a
    publication date (SearXNG sometimes does); it is never invented.
    """

    @property
    def title(self) -> str:
        return self.get("title", "")

    @property
    def url(self) -> str:
        return self.get("url", "")

    @property
    def snippet(self) -> str:
        return self.get("snippet", "")

    @property
    def published_date(self) -> str:
        return self.get("published_date", "") or ""


class _TagStripper(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._parts: List[str] = []

    def handle_data(self, data: str) -> None:
        self._parts.append(data)

    def text(self) -> str:
        return _html.unescape("".join(self._parts)).strip()


def _strip_tags(fragment: str) -> str:
    parser = _TagStripper()
    parser.feed(fragment)
    return re.sub(r"\s+", " ", parser.text())


def _unwrap_ddg_url(href: str) -> str:
    """DuckDuckGo wraps results as /l/?uddg=<encoded>. Unwrap to the real URL."""
    if not href:
        return href
    if href.startswith("//"):
        href = "https:" + href
    try:
        query = parse_qs(urlparse(href).query)
        if "uddg" in query and query["uddg"]:
            return unquote(query["uddg"][0])
    except Exception:  # noqa: BLE001 - best effort, fall through
        pass
    return href


class DuckDuckGoSearch:
    """Minimal DuckDuckGo HTML search client."""

    def __init__(self, timeout: float = 15, session: Optional[requests.Session] = None) -> None:
        self.timeout = timeout
        self.session = session or requests.Session()
        for header, value in DEFAULT_HEADERS.items():
            self.session.headers.setdefault(header, value)

    def search(self, query: str, max_results: int = 5) -> List[SearchResult]:
        if not query or not query.strip():
            raise ValueError("query must be a non-empty string")
        resp = self.session.post(
            DDG_HTML_ENDPOINT, data={"q": query}, timeout=self.timeout
        )
        resp.raise_for_status()
        results = self._parse(resp.text, max_results)
        if not results and ("anomaly" in resp.text.lower()
                            or "unusual traffic" in resp.text.lower()):
            raise SearchBlocked(
                "DuckDuckGo returned an anti-bot challenge instead of results; "
                "try again later or reduce request frequency."
            )
        return results

    @staticmethod
    def _parse(html_text: str, max_results: int) -> List[SearchResult]:
        link_re = re.compile(
            r'<a[^>]*class="[^"]*result__a[^"]*"[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
            re.DOTALL,
        )
        snippet_re = re.compile(
            r'class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</a>', re.DOTALL
        )
        snippets = [_strip_tags(s) for s in snippet_re.findall(html_text)]

        results: List[SearchResult] = []
        seen = set()
        for idx, (href, inner) in enumerate(link_re.findall(html_text)):
            url = _unwrap_ddg_url(_html.unescape(href))
            if not url or url in seen:
                continue
            seen.add(url)
            results.append(
                SearchResult(
                    title=_strip_tags(inner),
                    url=url,
                    snippet=snippets[idx] if idx < len(snippets) else "",
                )
            )
            if len(results) >= max_results:
                break
        return results


class SeededSearch:
    """A search backend backed by a fixed list of results.

    Use this when the live search provider is unreachable (e.g. the host IP is
    being rate-limited) but you already hold a curated list of source URLs, so
    the rest of the pipeline (fetch -> extract -> classify -> persist) can still
    run end to end. Each item may be a URL string or a dict with
    ``title`` / ``url`` / ``snippet`` keys.
    """

    def __init__(self, results: List[Any]) -> None:
        self._results = [self._coerce(item) for item in results]

    @staticmethod
    def _coerce(item: Any) -> SearchResult:
        if isinstance(item, str):
            return SearchResult(title=item, url=item, snippet="")
        return SearchResult(
            title=item.get("title", ""),
            url=item.get("url", ""),
            snippet=item.get("snippet", ""),
        )

    def search(self, query: str, max_results: int = 5) -> List[SearchResult]:
        return self._results[:max_results]


class FallbackSearch:
    """Try each searcher in order; return the first non-empty result set.

    A :class:`SearchBlocked` (or any :class:`SearchError`) from one backend
    falls through to the next. Raises the last error only if every backend
    fails or returns nothing.
    """

    def __init__(self, searchers: List[Any]) -> None:
        self._searchers = list(searchers)

    def search(self, query: str, max_results: int = 5) -> List[SearchResult]:
        last_error: Optional[Exception] = None
        for searcher in self._searchers:
            try:
                results = searcher.search(query, max_results=max_results)
            except Exception as exc:  # noqa: BLE001 - try the next backend
                last_error = exc
                continue
            if results:
                return results
        if last_error is not None:
            raise last_error
        return []


def search(query: str, max_results: int = 5, **kwargs: Any) -> List[SearchResult]:
    """Convenience wrapper around :class:`DuckDuckGoSearch`."""
    return DuckDuckGoSearch(**kwargs).search(query, max_results=max_results)
