"""Source URL validation and reachability checks.

Requirement: a finding must never be presented as available when its URL is
dead or malformed, and an unfetched page must never be marked verified.

* :func:`is_valid_url`   - syntactic validity (scheme/host/whitespace).
* :func:`normalize_url`  - canonical form for de-duplication.
* :func:`domain_of`      - registrable-ish host for domain-level de-duplication.
* :func:`check_reachable` - best-effort reachability (follows redirects).

The pipeline already treats a successful page *fetch* as the verification
signal (``verified``); these helpers add explicit validation on top and let the
pipeline skip malformed URLs before any network call.
"""

from __future__ import annotations

from typing import Any, Dict, Optional
from urllib.parse import parse_qsl, urlencode, urlparse, urlunsplit

import requests

VERIFY_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) SoundScoutAI/1.0 Safari/537.36"
)

# Query parameters that never change the identity of a resource.
_TRACKING_PREFIXES = ("utm_", "fbclid", "gclid", "mc_", "ref", "ref_src")
_TRACKING_EXACT = {"source", "igshid"}


def is_valid_url(url: Any) -> bool:
    """Return True when ``url`` is a syntactically valid http(s) URL."""
    if not url or not isinstance(url, str):
        return False
    candidate = url.strip()
    if not candidate or any(ch.isspace() for ch in candidate):
        return False
    try:
        parsed = urlparse(candidate)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    host = parsed.hostname or ""
    if not host:
        return False
    if "." not in host and host not in ("localhost",):
        return False
    return True


def normalize_url(url: Any) -> str:
    """Canonicalise a URL for de-duplication (lowercase host, no www, no
    fragment, no tracking params, no trailing slash)."""
    if not url or not isinstance(url, str):
        return ""
    candidate = url.strip()
    try:
        parsed = urlparse(candidate)
    except ValueError:
        return candidate.lower()
    scheme = parsed.scheme.lower() or "https"
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    netloc = host
    if parsed.port and parsed.port not in (80, 443):
        netloc = f"{host}:{parsed.port}"
    path = parsed.path.rstrip("/")
    kept = [
        (k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if not _is_tracking_param(k)
    ]
    query = urlencode(kept)
    return urlunsplit((scheme, netloc, path, query, ""))


def _is_tracking_param(key: str) -> bool:
    low = key.lower()
    if low in _TRACKING_EXACT:
        return True
    return any(low.startswith(prefix) for prefix in _TRACKING_PREFIXES)


def domain_of(url: Any) -> str:
    """Return the lowercase host (sans ``www.``) of a URL, or ``""``."""
    if not url or not isinstance(url, str):
        return ""
    try:
        host = (urlparse(url.strip()).hostname or "").lower()
    except ValueError:
        return ""
    if host.startswith("www."):
        host = host[4:]
    return host


def check_reachable(
    url: str,
    session: Optional[requests.Session] = None,
    timeout: float = 10,
    allow_redirects: bool = True,
) -> Dict[str, Any]:
    """Best-effort reachability check. Never raises for network errors.

    Returns ``{"valid", "reachable", "status", "final_url", "error"}``. A HEAD
    request is tried first and a GET is used as a fallback because some servers
    reject HEAD. Redirects are followed so a moved resource still counts.
    """
    result: Dict[str, Any] = {
        "valid": False, "reachable": False, "status": None,
        "final_url": url, "error": None,
    }
    if not is_valid_url(url):
        result["error"] = "malformed_url"
        return result
    result["valid"] = True

    http = session or requests.Session()
    headers = {"User-Agent": VERIFY_USER_AGENT, "Accept": "text/html,*/*;q=0.8"}

    for method in ("HEAD", "GET"):
        try:
            resp = http.request(
                method, url, timeout=timeout, allow_redirects=allow_redirects,
                headers=headers,
            )
        except requests.RequestException as exc:
            result["error"] = type(exc).__name__
            continue
        result["status"] = resp.status_code
        result["final_url"] = getattr(resp, "url", url) or url
        # 2xx/3xx => reachable; 401/403 => the host exists but restricts us.
        if resp.status_code < 400:
            result["reachable"] = True
            return result
        if resp.status_code in (401, 403, 405):
            # 405 on HEAD just means "try GET"; 401/403 still prove the host is up.
            if method == "GET" or resp.status_code != 405:
                result["reachable"] = True
                if method == "GET" or resp.status_code in (401, 403):
                    return result
            continue
        # Any other explicit HTTP response (e.g. 404) -> dead resource.
        return result

    return result
