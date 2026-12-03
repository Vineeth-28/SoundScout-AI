"""External sound-search sources (source of truth for URL building).

SoundScout is a discovery hub: it opens the original site in a new tab with your
query preserved, and you preview/download there under that site's own terms.
Nothing is scraped, proxied or downloaded, and no API key is involved.

Keeping the URL templates here (rather than only in JavaScript) makes query
preservation and URL generation unit-testable.
"""

from __future__ import annotations

from typing import Dict, List, Tuple
from urllib.parse import quote_plus

# Only the two sources the workflow uses. {q} is replaced with the query.
SITES: Dict[str, str] = {
    "freesound": "https://freesound.org/search/?q={q}",
    "looperman": "https://www.looperman.com/loops/search?query={q}",
}

SITE_LABELS: Dict[str, str] = {
    "freesound": "Freesound",
    "looperman": "Looperman",
}

# Quick-search categories shown as chips. The label is what you click; the query
# is what gets searched on the external site.
CATEGORIES: List[Tuple[str, str]] = [
    ("Bass", "bass"),
    ("Growls", "growl bass"),
    ("Reese", "reese bass"),
    ("Wobble", "wobble bass"),
    ("UKG", "uk garage"),
    ("Dubstep", "dubstep"),
    ("Riddim", "riddim"),
    ("One Shots", "one shot"),
    ("FX", "fx riser"),
    ("Drum Loops", "drum loop"),
    ("Analog Synths", "analog synth"),
]


def build_url(site: str, query: str = "") -> str:
    """Return the search URL for ``site`` with ``query`` safely encoded.

    Unknown sites raise ``ValueError`` so a typo can never silently open the
    wrong destination. An empty query returns the site's plain search page.
    """
    template = SITES.get((site or "").strip().lower())
    if not template:
        raise ValueError("unknown sound site: %r" % (site,))
    return template.replace("{q}", quote_plus((query or "").strip()))


def categories() -> List[Dict[str, str]]:
    return [{"label": label, "query": query} for label, query in CATEGORIES]
