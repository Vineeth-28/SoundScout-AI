"""Freesound API client (free/CC-licensed sound search).

Docs: https://freesound.org/docs/api/

Design notes:
* The key is read from ``FREESOUND_API_KEY``. With no key the client reports
  ``configured == False`` and callers surface that state instead of erroring, so
  the dashboard degrades cleanly.
* Only the **search** endpoint is used. Sound *previews* (Freesound's own MP3
  URLs) and the sound *page* are linked; this client never downloads, proxies or
  stores audio.
* Results carry the real licence reported by Freesound — nothing is assumed.
  ``license_label()`` only shortens a CC URL for display.
* A small in-process TTL cache keeps repeat searches off the network.
"""

from __future__ import annotations

import os
import time
from typing import Any, Dict, List, Optional

import requests

BASE_URL = "https://freesound.org/apiv2"
ENV_KEY = "FREESOUND_API_KEY"
FIELDS = "id,name,previews,license,username,duration,filesize,tags,description"
_CACHE_TTL = 300
_CACHE_MAX = 64


class FreesoundError(RuntimeError):
    """Raised for a failed or refused Freesound request."""


def api_key() -> str:
    return (os.environ.get(ENV_KEY) or "").strip()


def license_label(url: Any) -> str:
    """Short human label for a Creative Commons licence URL (display only)."""
    text = str(url or "").lower()
    if not text:
        return "unknown"
    if "publicdomain/zero" in text or "/zero/" in text:
        return "CC0"
    parts = []
    if "creativecommons.org/licenses/" in text:
        seg = text.split("creativecommons.org/licenses/")[1].split("/")[0]
        parts.append("CC-" + seg.upper())
    if "/by/" in text:
        return "CC-BY"
    if "by-nc-sa" in text:
        return "CC-BY-NC-SA"
    if "by-nc" in text:
        return "CC-BY-NC"
    if "by-sa" in text:
        return "CC-BY-SA"
    return parts[0] if parts else "see source"


class FreesoundClient:
    """Minimal Freesound search client."""

    def __init__(self, key: Optional[str] = None, timeout: float = 15,
                 session: Optional[requests.Session] = None, cache_ttl: int = _CACHE_TTL):
        self._key = (key if key is not None else api_key()).strip()
        self.timeout = timeout
        self.session = session or requests.Session()
        self.cache_ttl = cache_ttl
        self._cache: Dict[str, Any] = {}

    @property
    def configured(self) -> bool:
        return bool(self._key)

    def _cached(self, cache_key: str):
        hit = self._cache.get(cache_key)
        if not hit:
            return None
        ts, value = hit
        if time.time() - ts > self.cache_ttl:
            self._cache.pop(cache_key, None)
            return None
        return value

    def _store(self, cache_key: str, value) -> None:
        if len(self._cache) >= _CACHE_MAX:
            oldest = min(self._cache, key=lambda k: self._cache[k][0])
            self._cache.pop(oldest, None)
        self._cache[cache_key] = (time.time(), value)

    def _shape(self, item: Dict[str, Any]) -> Dict[str, Any]:
        previews = item.get("previews") or {}
        preview = previews.get("preview-hq-mp3") or previews.get("preview-lq-mp3") or ""
        try:
            duration = round(float(item.get("duration") or 0), 1)
        except (TypeError, ValueError):
            duration = 0.0
        return {
            "id": item.get("id"),
            "name": item.get("name") or "",
            "username": item.get("username") or "",
            "duration": duration,
            "license": license_label(item.get("license")),
            "license_url": item.get("license") or "",
            "preview": preview,
            "page": "https://freesound.org/s/%s/" % item.get("id") if item.get("id") else "",
            "tags": [str(t) for t in (item.get("tags") or [])][:6],
        }

    def search(self, query: str, limit: int = 12) -> List[Dict[str, Any]]:
        """Search sounds. Raises FreesoundError when unconfigured or on failure."""
        query = (query or "").strip()
        if not self.configured:
            raise FreesoundError("Freesound is not configured (no API key).")
        if not query:
            return []
        try:
            limit = max(1, min(50, int(limit)))
        except (TypeError, ValueError):
            limit = 12

        cache_key = "%s|%d" % (query.lower(), limit)
        cached = self._cached(cache_key)
        if cached is not None:
            return cached

        params = {"query": query, "fields": FIELDS, "page_size": limit,
                  "token": self._key}
        try:
            resp = self.session.get(BASE_URL + "/search/text/", params=params,
                                    timeout=self.timeout)
        except requests.RequestException as exc:
            raise FreesoundError("network error: %s" % exc) from exc

        if resp.status_code == 401:
            raise FreesoundError("Freesound rejected the API key (401).")
        if resp.status_code == 429:
            raise FreesoundError("Freesound rate limit reached (429).")
        if resp.status_code >= 400:
            raise FreesoundError("Freesound error %s" % resp.status_code)
        try:
            payload = resp.json()
        except ValueError as exc:
            raise FreesoundError("invalid JSON from Freesound") from exc

        results = [self._shape(x) for x in (payload.get("results") or [])]
        self._store(cache_key, results)
        return results


def search(query: str, limit: int = 12) -> List[Dict[str, Any]]:
    """Convenience wrapper using the environment key."""
    return FreesoundClient().search(query, limit=limit)
