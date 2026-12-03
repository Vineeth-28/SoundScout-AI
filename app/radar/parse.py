"""Deterministic field extraction for radar items (NO LLM, NO guessing).

Every helper only reports what the text actually supports; anything uncertain is
left empty/``unknown`` so the radar can never fabricate a version, price,
compatibility, release date or trend score. Pure functions -- no network.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from .sources import load_sources

_FORMAT_TOKENS = {
    "VST3": r"\bvst3\b",
    "VST2": r"\bvst2\b",
    "VST": r"\bvst\b",
    "AU": r"\baudio unit\b|\bau\b",
    "AAX": r"\baax\b",
    "CLAP": r"\bclap\b",
}
_OS_TOKENS = {
    "Windows": r"\bwindows\b|\bwin\b|\bwin32\b|\bwin64\b",
    "macOS": r"\bmacos\b|\bmac os\b|\bmac\b|\bosx\b",
    "Linux": r"\blinux\b",
}
_SOUND_DESIGN = ["bass", "growl", "wobble", "reese", "sub", "analog", "analogue",
                 "distortion", "saturat", "wavetable", "sound design", "808"]
_UPCOMING = ["coming soon", "upcoming", "announced", "pre-order", "preorder", "teaser"]
_UPDATE = ["updated", "update", "new version", "changelog", "release notes", "bugfix"]


def _text(*parts: Any) -> str:
    return " ".join(str(p or "") for p in parts).lower()


def detect_formats(text: str) -> str:
    found = [name for name, rx in _FORMAT_TOKENS.items() if re.search(rx, text)]
    return ", ".join(found)


def detect_os(text: str) -> str:
    found = [name for name, rx in _OS_TOKENS.items() if re.search(rx, text)]
    return ", ".join(found)


def detect_price(text: str) -> str:
    m = re.search(r"([$£€])\s?(\d{1,4}(?:\.\d{1,2})?)", text)
    if not m:
        return ""
    return "%s%s" % (m.group(1), m.group(2))


def detect_discount(text: str) -> str:
    m = re.search(r"(\d{1,3})\s?%\s*(?:off|discount|sale)", text)
    if m:
        return "%s%% off" % m.group(1)
    m = re.search(r"save\s+(\d{1,3})\s?%", text)
    if m:
        return "%s%% off" % m.group(1)
    return ""


def detect_version(text: str) -> str:
    m = re.search(r"\bv(?:ersion\s+)?(\d+(?:\.\d+){1,3})\b", text)
    if m:
        return m.group(1)
    m = re.search(r"\bversion\s+(\d+(?:\.\d+){1,3})\b", text)
    return m.group(1) if m else ""


def detect_free_status(text: str, price: str = "") -> str:
    if detect_discount(text):
        return "paid"
    if price:
        return "paid"
    if re.search(r"\bfree\b", text) and not re.search(r"\bfree\s+trial\b|\btrial\b", text):
        return "free"
    if re.search(r"\bfreeware\b", text):
        return "free"
    return "unknown"


def detect_status(text: str) -> str:
    if any(k in text for k in _UPCOMING):
        return "upcoming"
    if detect_discount(text):
        return "discount"
    if any(k in text for k in _UPDATE) or detect_version(text):
        return "update"
    return "new"


def detect_category(text: str, kind: str = "plugin",
                    data: Optional[Dict[str, Any]] = None) -> str:
    data = data or load_sources()
    keywords = data.get("category_keywords") or {}
    # Prefer the categories valid for this kind when both match.
    valid = set(data.get("m4l_categories" if kind == "m4l" else "plugin_categories") or [])
    best = ""
    for cat, kws in keywords.items():
        if any(k in text for k in kws):
            if cat in valid:
                return cat
            if not best:
                best = cat
    return best


def detect_genres(text: str, data: Optional[Dict[str, Any]] = None) -> List[str]:
    data = data or load_sources()
    out = []
    for genre, kws in (data.get("genre_keywords") or {}).items():
        if any(k in text for k in kws) and genre not in out:
            out.append(genre)
    return out


def clean_name(title: str) -> str:
    """Best-effort product name from a page title.

    Strips search-result noise that is not part of the name: a leading date
    ("Mar 9, 2026 …"), trailing site/brand segments ("… | KVR Audio",
    "… - Bedroom Producers Blog"), an "… by <author> on <site>" tail, and a
    trailing ellipsis. Everything else is preserved verbatim.
    """
    name = str(title or "").strip()
    name = re.sub(r"\s*\.{2,}\s*$", "", name)
    name = re.sub(r"^(?:[A-Z][a-z]{2} \d{1,2}, \d{4}|\d{4}-\d{2}-\d{2}|"
                  r"\d{1,2} [A-Z][a-z]{2} \d{4})\s*[·:\-\u2013]?\s*", "", name)
    name = re.split(r"\s+[|\u2013\u2014-]\s+", name)[0].strip()
    name = re.sub(r"\s+on\s+[A-Za-z0-9.-]+\.[A-Za-z]{2,}\s*$", "", name)
    name = re.sub(r"\s+by\s+[A-Z0-9].*$", "", name).strip()
    name = re.sub(r"\s{2,}", " ", name)
    return name[:160]


# Editorial / roundup / news pages: real pages, but not product listings. They
# are kept (they can announce upcoming releases) yet flagged so the UI can filter
# them and so they rank below an actual product page.
_ARTICLE_PATTERNS = (
    r"\btop\s+\d+\b", r"\bbest\s+\d+\b", r"\b\d+\s+(?:free|best)\b",
    r"\bbest\b[^.]{0,25}\b(?:of\s+)?(?:20\d\d|plugins?|vsts?|free|synths?|presets?)\b",
    r"\bround[- ]?up\b", r"\bnews\b", r"\btutorial\b", r"\bhow to\b",
    r"\bdeals?\b", r"\bguide\b", r"\breview\b", r"\blist of\b",
    r"\bplugins? for\b", r"\((?:19|20)\d\d\)",
)


def detect_article(text: str) -> int:
    """1 when the text looks like an editorial/roundup page rather than a product."""
    return 1 if any(re.search(p, text) for p in _ARTICLE_PATTERNS) else 0


def relevance_score(text: str, genres: List[str],
                    data: Optional[Dict[str, Any]] = None) -> float:
    """Transparent 0-10 score = genre fit + sound-design usefulness (capped).

    Editorial/roundup pages score half, so a real product page outranks an
    article that merely mentions the same words.
    """
    score = 3.0 * len(genres)
    score += sum(1.0 for k in _SOUND_DESIGN if k in text)
    if detect_article(text):
        score *= 0.5
    return round(min(10.0, score), 2)


def detect_developer(snippet: str, title: str, url: str) -> str:
    """Very conservative developer guess; empty unless the text is explicit."""
    m = re.search(r"\b(?:by|from)\s+([A-Z][A-Za-z0-9&\-]{1,28}(?:\s+[A-Z][A-Za-z0-9&\-]{1,20})?)",
                  "%s %s" % (title or "", snippet or ""))
    return m.group(1).strip() if m else ""


def parse_item(kind: str, title: str, url: str, snippet: str = "",
               page_text: str = "", published_date: str = "",
               data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Build a radar-item dict from whatever is actually present. Nothing invented."""
    data = data or load_sources()
    text = _text(title, snippet, page_text)
    price = detect_price(text)
    genres = detect_genres(text, data)
    return {
        "kind": kind,
        "name": clean_name(title),
        "developer": detect_developer(snippet, title, url),
        "category": detect_category(text, kind, data),
        "version": detect_version(text),
        "release_date": (published_date or "")[:10],
        "status": detect_status(text),
        "os": detect_os(text),
        "formats": detect_formats(text),
        "free_status": detect_free_status(text, price),
        "price": price,
        "discount": detect_discount(text),
        "description": (str(snippet or "").strip() or "")[:400],
        "genre": genres[0] if genres else "",
        "genres": genres,
        "relevance_score": relevance_score(text, genres, data),
        "article": detect_article(text),
        "official_url": url,
        "source_domain": "",
    }
