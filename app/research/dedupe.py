"""De-duplication across research sessions.

Primary key is the *normalized source URL*; the normalized title and the
(domain, title) pair are secondary guards. Nothing is ever deleted - duplicates
are simply not re-inserted, and the caller records a duplicate count.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .verification import domain_of, normalize_url


def normalize_title(title: Any) -> str:
    """Lowercase, strip punctuation - the title identity used for de-dup."""
    return re.sub(r"[^a-z0-9]+", " ", str(title or "").lower()).strip()


def _existing_keys(findings: Sequence[Dict[str, Any]]) -> Tuple[set, set, set]:
    urls, titles, domain_titles = set(), set(), set()
    for f in findings:
        url = normalize_url(f.get("source_url", ""))
        title = normalize_title(f.get("title", ""))
        domain = domain_of(f.get("source_url", ""))
        if url:
            urls.add(url)
        if title:
            titles.add(title)
        if domain and title:
            domain_titles.add((domain, title))
    return urls, titles, domain_titles


def dedupe_against_db(
    db,
    findings: List[Dict[str, Any]],
    seen_urls: Optional[set] = None,
    seen_titles: Optional[set] = None,
    seen_domain_titles: Optional[set] = None,
) -> Tuple[List[Dict[str, Any]], int]:
    """Return ``(kept, duplicate_count)``.

    Optional ``seen_*`` sets let a caller also de-duplicate against findings
    already accepted earlier in the same session.
    """
    urls, titles, domain_titles = _existing_keys(db.get_all_findings())
    if seen_urls:
        urls |= set(seen_urls)
    if seen_titles:
        titles |= set(seen_titles)
    if seen_domain_titles:
        domain_titles |= set(seen_domain_titles)

    kept: List[Dict[str, Any]] = []
    duplicates = 0
    for f in findings:
        url = normalize_url(f.get("source_url", ""))
        title = normalize_title(f.get("title", ""))
        domain = domain_of(f.get("source_url", ""))

        if not url:
            duplicates += 1            # unusable source, treat as a skip
            continue
        if url in urls or (title and title in titles) or (domain and title and (domain, title) in domain_titles):
            duplicates += 1
            continue

        urls.add(url)
        if title:
            titles.add(title)
        if domain and title:
            domain_titles.add((domain, title))
        kept.append(f)

    return kept, duplicates
