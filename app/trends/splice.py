"""Splice weekly-trend collector (Phase 6).

Fetches Splice's **official, publicly available** charts and extracts a dated
snapshot. Nothing here is invented:

* every entry comes straight from Splice's own "Trending …" chart page, and
* the trend direction is Splice's own "Moved up / down in chart" marker.

Only the two charts Splice server-renders publicly are supported
(``/sounds/charts/packs`` and ``/sounds/charts/labels``). Other chart paths
return 404 and are simply not requested. When a fetch fails or yields no rows,
no snapshot is written and callers surface an explicit "no verified trend data"
state — a ranking is never fabricated.

Each row: rank, name, creator, samples, presets, direction (up|down|same),
delta (magnitude of the chart move), url, chart.
"""

from __future__ import annotations

import html as _html
import os
import re
import urllib.request
from typing import Callable, Dict, List, Optional

# label -> (url, row type). Only publicly server-rendered charts.
CHARTS: Dict[str, tuple] = {
    "packs": ("https://splice.com/sounds/charts/packs", "pack"),
    "labels": ("https://splice.com/sounds/charts/labels", "label"),
}

USER_AGENT = "Mozilla/5.0 (compatible; SoundScoutAI/1.0; +https://soundscoutai.tech)"
FETCH_TIMEOUT = 25

_LI_RE = re.compile(r"<li\b.*?</li>", re.DOTALL)


def fetch_url(url: str, timeout: int = FETCH_TIMEOUT) -> str:
    """Fetch a URL as text using the stdlib (no extra dependency)."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    return raw.decode("utf-8", "replace")


def parse_chart(html: str, chart: str) -> List[Dict]:
    """Parse one Splice chart page into ranked rows (li-scoped, robust)."""
    kind = CHARTS.get(chart, (None, "pack"))[1]
    rows: List[Dict] = []
    for li in _LI_RE.findall(html or ""):
        link = re.search(
            r'<a data-qa="\d+-(?:pack|label)-chartrow-link" href="([^"]+)"', li)
        if not link:
            continue
        flat = li.replace("\n", " ")
        name = re.search(
            r'id="\d+-(?:pack|label)-chartrow"[^>]*>([^<]+)<', flat)
        creator = re.search(r"\bby ([^<]+)<", flat)
        samples = re.search(r">(\d+)\s+samples<", flat)
        presets = re.search(r'visually-hidden">(\d+)\s+presets<', flat)
        moved_up = "Moved up in chart" in flat
        moved_down = "Moved down in chart" in flat
        delta = re.search(r'change-numbers[^>]*>(\d+)<', flat)
        direction = "up" if moved_up else ("down" if moved_down else "same")
        rows.append({
            "rank": len(rows) + 1,
            "name": _html.unescape(name.group(1).strip()) if name else "",
            "creator": _html.unescape(creator.group(1).strip()) if creator else "",
            "samples": int(samples.group(1)) if samples else None,
            "presets": int(presets.group(1)) if presets else None,
            "direction": direction,
            "delta": int(delta.group(1)) if delta else 0,
            "url": "https://splice.com" + link.group(1),
            "chart": chart,
            "kind": kind,
        })
    return rows


def trend_score(rank: int, direction: str, delta: int, total: int) -> int:
    """Transparent, evidence-based 'trend score' from the OFFICIAL chart.

    Points for chart position (top = high) plus a bonus for upward movement.
    This is a documented transform of Splice's own rank + direction, not an
    invented popularity number, and is labelled as such in the UI.
    """
    position_points = max(0, (total - rank + 1))
    movement = delta if direction == "up" else (-delta if direction == "down" else 0)
    return position_points + movement


def collect(
    charts: Optional[List[str]] = None,
    fetcher: Callable[[str], str] = fetch_url,
    total_for_score: int = 50,
) -> Dict[str, List[Dict]]:
    """Fetch and parse the requested charts. Best-effort: a failed chart is skipped."""
    out: Dict[str, List[Dict]] = {}
    for chart in (charts or list(CHARTS)):
        url = CHARTS.get(chart, (None, None))[0]
        if not url:
            continue
        try:
            html = fetcher(url)
        except Exception:  # noqa: BLE001 - a fetch failure must not crash a run
            continue
        rows = parse_chart(html, chart)
        if not rows:
            continue
        for r in rows:
            r["score"] = trend_score(r["rank"], r["direction"], r["delta"], total_for_score)
        out[chart] = rows
    return out


# Keyword lists used to *spotlight* the official pack chart by genre. This is an
# honest keyword match over pack names/creators — NOT an official per-genre
# chart. Callers must label it as "matched", never as "most used".
GENRE_KEYWORDS: Dict[str, List[str]] = {
    "UK Garage": ["garage", "2-step", "2step", "speed garage", "ukg"],
    "UK Bass": ["uk bass", "bassline", "bass house"],
    "Dubstep": ["dubstep", "half-time", "halftime", "140"],
    "Riddim": ["riddim", "wobble", "growl"],
    "Trap": ["trap", "808", "rage type"],
    "Baile Funk": ["baile funk", "funk carioca", "brazil", "favela"],
}


def spotlight(pack_rows: List[Dict], per_genre: int = 5) -> Dict[str, List[Dict]]:
    """Keyword-matched genre spotlights from the official pack chart.

    Returns ``{genre: [rows]}`` where each row also carries ``matched: True`` so
    the UI/report can label these as keyword matches rather than official charts.
    """
    out: Dict[str, List[Dict]] = {}
    for genre, kws in GENRE_KEYWORDS.items():
        hits = []
        for r in pack_rows or []:
            hay = f"{r.get('name', '')} {r.get('creator', '')}".lower()
            if any(kw in hay for kw in kws):
                hits.append({**r, "matched": True})
        if hits:
            out[genre] = hits[:per_genre]
    return out


def genre_for(name: str, creator: str = "") -> str:
    """Best-effort genre label for a chart row (keyword match; "" if none).

    The official Splice chart does not expose a genre field, so this is a
    keyword match over the pack name/creator — labelled as such, never presented
    as official genre metadata.
    """
    hay = f"{name or ''} {creator or ''}".lower()
    for genre, kws in GENRE_KEYWORDS.items():
        if any(kw in hay for kw in kws):
            return genre
    return ""


def annotate_genres(rows: List[Dict]) -> List[Dict]:
    """Return rows with a best-effort ``genre`` field (keyword match)."""
    return [{**r, "genre": genre_for(r.get("name", ""), r.get("creator", ""))}
            for r in (rows or [])]
