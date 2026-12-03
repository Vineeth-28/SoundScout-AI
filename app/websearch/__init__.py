"""Free web search + page content extraction for SoundScout AI.

Search backend order: SearXNG (primary, local instance) -> DuckDuckGo (fallback).
Use :func:`default_searcher` to build the standard chain.
"""

from .search import (
    DuckDuckGoSearch,
    FallbackSearch,
    SearchBlocked,
    SearchError,
    SearchResult,
    SeededSearch,
    search,
)
from .searxng import SearXNGSearch, SEARXNG_URL_ENV, DEFAULT_SEARXNG_URL
from .extract import PageExtractor, extract_text

__all__ = [
    "SearXNGSearch",
    "DuckDuckGoSearch",
    "SeededSearch",
    "FallbackSearch",
    "SearchResult",
    "SearchError",
    "SearchBlocked",
    "SEARXNG_URL_ENV",
    "DEFAULT_SEARXNG_URL",
    "default_searcher",
    "search",
    "PageExtractor",
    "extract_text",
]


def default_searcher():
    """Standard backend chain: SearXNG first, DuckDuckGo as fallback."""
    return FallbackSearch([SearXNGSearch(), DuckDuckGoSearch()])
