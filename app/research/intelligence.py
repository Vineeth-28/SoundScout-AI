"""Music-intelligence vocabulary and safe normalisers (Priority 5).

SoundScout AI classifies music-production resources by genre, sound category,
and sound-character tags, and records sample-pack facts (producer, formats,
sample count, licence, commercial use, royalty-free status, quality score).

**Nothing here invents data.** Every normaliser returns a safe default
(empty string / ``unknown`` / ``None``) when the model did not extract a value
from the source, and tags are restricted to a fixed vocabulary so a model cannot
invent a tag. Licensing, pricing, sample counts and availability are only ever
recorded when the source stated them.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

# --- fixed vocabularies (from the roadmap) -------------------------------- #
GENRES: List[str] = [
    "UK Garage", "UK Bass", "Dubstep", "Riddim", "Trap", "Baile Funk",
]

SOUND_CATEGORIES: List[str] = [
    "Gritty Analog Bass", "Growl Bass", "Wobble Bass", "Riddim Bass", "UKG Bass",
    "Wet / Raw / Unprocessed Samples", "Analog Synth Samples", "Bass One-Shots",
    "Bass Loops", "Serum Presets", "Synth Presets", "Plugins",
    "Sound Design Tutorials", "Sample Packs", "Producer Resources",
]

SOUND_TAGS: List[str] = [
    "Dark", "Metallic", "Distorted", "Warm", "Clean", "Aggressive", "Wet",
    "Raw", "Analog", "Digital", "Organic", "Gritty", "Heavy", "Industrial",
]

_UNKNOWN_VALUES = {"", "n/a", "na", "none", "null", "unknown", "?", "-", "—", "not stated"}

_BY_LOWER = {v.lower(): v for v in SOUND_CATEGORIES}
_GENRE_BY_LOWER = {v.lower(): v for v in GENRES}
_TAG_BY_LOWER = {v.lower(): v for v in SOUND_TAGS}


def _clean(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def normalize_sound_category(value: Any) -> str:
    """Return a canonical sound category, or "" if not one of the vocabulary."""
    text = _clean(value).lower()
    if text in _UNKNOWN_VALUES:
        return ""
    return _BY_LOWER.get(text, "")


def normalize_genre(value: Any) -> str:
    """Return a canonical genre, or "" if not one of the known genres."""
    text = _clean(value).lower()
    if text in _UNKNOWN_VALUES:
        return ""
    return _GENRE_BY_LOWER.get(text, "")


def normalize_tags(value: Any) -> List[str]:
    """Filter a raw tag list to the fixed vocabulary (dedup, keep order).

    Accepts a list or a comma/space separated string. Unknown tags are dropped,
    so a model can never introduce a tag that is not in the vocabulary.
    """
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        raw = list(value)
    else:
        raw = re.split(r"[,;|/]", _clean(value))
    out: List[str] = []
    seen = set()
    for item in raw:
        canonical = _TAG_BY_LOWER.get(_clean(item).lower())
        if canonical and canonical not in seen:
            seen.add(canonical)
            out.append(canonical)
    return out


def normalize_tristate(value: Any) -> str:
    """Normalise a yes/no fact to ``"yes"``, ``"no"`` or ``"unknown"``.

    Anything that is not an explicit yes/no stays ``unknown`` — we never assume
    royalty-free or commercial-use permission.
    """
    text = _clean(value).lower()
    if text in {"yes", "true", "1", "y"}:
        return "yes"
    if text in {"no", "false", "0", "n"}:
        return "no"
    return "unknown"


def normalize_license(value: Any) -> str:
    """Return the licence text as stated, or "" when not stated.

    Never synthesises a licence: unknown/absent values become "".
    """
    text = _clean(value)
    if text.lower() in _UNKNOWN_VALUES:
        return ""
    return text[:200]


def normalize_count(value: Any) -> Optional[int]:
    """Parse a sample count (e.g. "450 samples", "1,200") to an int, else None."""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value) if value > 0 else None
    text = _clean(value).replace(",", "")
    match = re.search(r"\d+", text)
    if not match:
        return None
    count = int(match.group())
    return count if count > 0 else None


def normalize_text_field(value: Any, limit: int = 200) -> str:
    text = _clean(value)
    if text.lower() in _UNKNOWN_VALUES:
        return ""
    return text[:limit]


def quality_score(finding: Dict[str, Any]) -> float:
    """Evidence-based quality score (0-10), computed — never invented.

    Rewards a fetched/verified source, a stated licence, known formats and
    sample count, an explicit royalty-free flag, a named producer, and the
    finding's own relevance. A sparse finding simply scores lower; no field is
    fabricated to raise it.
    """
    try:
        rel = float(finding.get("relevance_score") or 0.0)
    except (TypeError, ValueError):
        rel = 0.0
    score = 0.6 * max(0.0, min(10.0, rel))
    score += 1.5 if finding.get("verified") else 0.0
    score += 0.5 if normalize_license(finding.get("license")) else 0.0
    score += 0.5 if normalize_text_field(finding.get("formats")) else 0.0
    score += 0.5 if normalize_count(finding.get("sample_count")) else 0.0
    score += 0.5 if normalize_tristate(finding.get("royalty_free")) == "yes" else 0.0
    score += 0.5 if normalize_text_field(finding.get("producer")) else 0.0
    return round(max(0.0, min(10.0, score)), 2)


def insert_kwargs(finding: Dict[str, Any]) -> Dict[str, Any]:
    """Return the ``insert_finding`` music-intelligence kwargs for a finding."""
    return {
        "genre": finding.get("genre") or "",
        "sound_category": finding.get("sound_category") or "",
        "tags": finding.get("tags") or "",
        "producer": finding.get("producer") or "",
        "formats": finding.get("formats") or "",
        "sample_count": finding.get("sample_count"),
        "license": finding.get("license") or "",
        "commercial_use": finding.get("commercial_use") or "unknown",
        "royalty_free": finding.get("royalty_free") or "unknown",
        "quality_score": finding.get("quality_score") or 0.0,
    }


def enrich(finding: Dict[str, Any]) -> Dict[str, Any]:
    """Normalise every music-intelligence field on a finding, in place.

    Returns the same dict with canonical ``genre``, ``sound_category``,
    ``tags`` (list), ``producer``, ``formats``, ``sample_count``, ``license``,
    ``commercial_use``, ``royalty_free`` and a computed ``quality_score``.
    """
    finding["genre"] = normalize_genre(finding.get("genre"))
    finding["sound_category"] = normalize_sound_category(finding.get("sound_category"))
    finding["tags"] = normalize_tags(finding.get("tags"))
    finding["producer"] = normalize_text_field(finding.get("producer"))
    finding["formats"] = normalize_text_field(finding.get("formats"))
    finding["sample_count"] = normalize_count(finding.get("sample_count"))
    finding["license"] = normalize_license(finding.get("license"))
    finding["commercial_use"] = normalize_tristate(finding.get("commercial_use"))
    finding["royalty_free"] = normalize_tristate(finding.get("royalty_free"))
    finding["quality_score"] = quality_score(finding)
    return finding
