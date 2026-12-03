"""Fetch a web page and extract readable text (stdlib only, no extra deps)."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import List, Optional

import requests

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) SoundScoutAI/1.0 Safari/537.36"
)

_SKIP_TAGS = {"script", "style", "noscript", "template", "head", "svg", "iframe"}
_BLOCK_TAGS = {
    "p", "br", "div", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6",
    "tr", "td", "section", "article", "header", "footer", "nav", "blockquote",
}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: List[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs) -> None:  # noqa: ANN001
        if tag in _SKIP_TAGS:
            self._skip_depth += 1
        elif tag in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS and self._skip_depth:
            self._skip_depth -= 1
        elif tag in _BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth and data.strip():
            self._parts.append(data.strip() + " ")

    def text(self) -> str:
        raw = "".join(self._parts)
        raw = re.sub(r"[ \t]+", " ", raw)
        raw = re.sub(r" *\n *", "\n", raw)
        raw = re.sub(r"\n{2,}", "\n", raw)
        return raw.strip()


def extract_text(html_text: str) -> str:
    """Return the visible text of an HTML document, whitespace-normalised."""
    parser = _TextExtractor()
    parser.feed(html_text or "")
    return parser.text()


class PageExtractor:
    """Fetch pages and return their readable text."""

    def __init__(
        self,
        timeout: float = 20,
        session: Optional[requests.Session] = None,
        max_chars: int = 20000,
    ) -> None:
        self.timeout = timeout
        self.max_chars = max_chars
        self.session = session or requests.Session()
        self.session.headers.setdefault("User-Agent", DEFAULT_USER_AGENT)

    def fetch_html(self, url: str) -> str:
        resp = self.session.get(url, timeout=self.timeout)
        resp.raise_for_status()
        content_type = resp.headers.get("Content-Type", "")
        if content_type and "html" not in content_type and "text" not in content_type:
            return ""
        return resp.text

    def fetch_text(self, url: str) -> str:
        html_text = self.fetch_html(url)
        if not html_text:
            return ""
        return extract_text(html_text)[: self.max_chars]
