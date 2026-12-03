"""Configurable topic strategy for SoundScout AI.

Topics are no longer hardcoded in the pipeline/runner. A JSON strategy file
(default: ``data/research_topics.json``) defines:

* ``genres``         - music genres with a query fragment + scoring keywords
* ``resource_types`` - resource kinds (sample packs, presets, plugins, ...)
* ``defaults``       - rounds, duration, limits, default selections

A *target* combines one genre with one resource type into a specific search
query (e.g. ``"UK garage sample pack"``). This avoids relying on a single
generic query for every category.

Change the strategy by editing the JSON file; the pipeline code stays put.
The path can be overridden with the ``SOUNDSCOUT_TOPICS_FILE`` env var.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from .errors import TopicConfigError

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_TOPICS_FILE = os.path.join(PROJECT_ROOT, "data", "research_topics.json")
TOPICS_FILE_ENV = "SOUNDSCOUT_TOPICS_FILE"

# Built-in fallback so the engine still works if the JSON file is missing.
# Kept in sync with data/research_topics.json.
DEFAULT_CONFIG: Dict[str, dict] = {
    "version": 1,
    "defaults": {
        "rounds": 3,
        "duration_minutes": 15,
        "max_results": 12,
        "max_pages": 8,
        "max_findings": 5,
        "default_genres": ["UK Garage", "UK Bass", "Dubstep"],
        "default_resource_type": "Sample Packs",
    },
    "genres": {
        "UK Garage": {"query": "UK garage",
                      "keywords": ["uk garage", "2-step", "speed garage", "garage", "swing"]},
        "UK Bass": {"query": "UK bass",
                    "keywords": ["uk bass", "bassline", "bass music", "bass house"]},
        "Dubstep": {"query": "dubstep",
                    "keywords": ["dubstep", "brostep", "140 bpm", "half-time"]},
        "Riddim": {"query": "riddim",
                   "keywords": ["riddim", "riddim dubstep", "wobble", "growl"]},
        "Trap": {"query": "trap",
                 "keywords": ["trap", "808", "hi-hat", "trap beat"]},
        "Baile Funk": {"query": "baile funk",
                       "keywords": ["baile funk", "funk carioca", "brazilian funk", "favela"]},
    },
    "resource_types": {
        "Sample Packs": {"query": "sample pack",
                         "keywords": ["sample pack", "loops", "wav", "one shot"]},
        "Raw Audio Samples": {"query": "raw audio samples",
                              "keywords": ["raw samples", "wav samples", "one shot samples", "audio samples"]},
        "One-Shots": {"query": "one shot samples",
                      "keywords": ["one shot", "one-shot", "oneshot", "single hit", "hits"]},
        "FX": {"query": "fx risers transitions samples",
               "keywords": ["fx", "riser", "transition", "sweep", "impact", "foley"]},
        "Analog Bass Samples": {"query": "analog bass samples",
                                "keywords": ["analog bass", "analogue bass", "sub bass", "reese"]},
        "Gritty Bass Samples": {"query": "gritty bass samples",
                                "keywords": ["gritty bass", "distorted bass", "dirty bass", "gritty"]},
        "Growl Bass": {"query": "growl bass",
                       "keywords": ["growl bass", "growl", "growl sound design"]},
        "Wobble Bass": {"query": "wobble bass",
                        "keywords": ["wobble bass", "wobble", "lfo bass", "modulated bass"]},
        "Sub & Reese Bass": {"query": "sub bass reese samples",
                             "keywords": ["sub bass", "reese", "reese bass", "808 bass", "sub"]},
        "Drum Loops & Percussion": {"query": "drum loops percussion samples",
                                    "keywords": ["drum loop", "drum loops", "percussion", "drum kit", "breaks", "top loop"]},
        "Wet / Unprocessed Sounds": {"query": "wet unprocessed sounds",
                                     "keywords": ["wet samples", "unprocessed", "dry samples", "raw sounds"]},
        "Serum Presets": {"query": "Serum presets",
                          "keywords": ["serum preset", "serum", "xfer serum", "fxp"]},
        "Synth Presets": {"query": "synth presets",
                          "keywords": ["synth preset", "presets", "massive", "sylenth1", "vital"]},
        "Plugins": {"query": "VST plugin",
                    "keywords": ["vst", "plugin", "au plugin", "effect plugin", "free plugin"]},
        "Sound Design Tutorials": {"query": "sound design tutorial",
                                   "keywords": ["tutorial", "sound design", "how to", "course"]},
        "Producer Resources": {"query": "producer resources",
                               "keywords": ["producer", "resources", "samples", "presets", "tools"]},
    },
}


@dataclass(frozen=True)
class ResearchTarget:
    """One focused research round: a specific genre x resource-type query."""

    genre: Optional[str]
    resource_type: Optional[str]
    category: str
    query: str
    keywords: Tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> Dict[str, object]:
        return {
            "genre": self.genre,
            "resource_type": self.resource_type,
            "category": self.category,
            "query": self.query,
            "keywords": list(self.keywords),
        }


def topics_file_path(path: Optional[str] = None) -> str:
    return path or os.environ.get(TOPICS_FILE_ENV) or DEFAULT_TOPICS_FILE


def _merge(base: dict, override: dict) -> dict:
    """Shallow-merge the JSON strategy over the built-in defaults."""
    merged = dict(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            inner = dict(merged[key])
            inner.update(value)
            merged[key] = inner
        else:
            merged[key] = value
    return merged


def load_topic_config(path: Optional[str] = None) -> dict:
    """Load the topic strategy (JSON on disk, merged over built-in defaults)."""
    cfg = dict(DEFAULT_CONFIG)
    cfg["genres"] = dict(DEFAULT_CONFIG["genres"])
    cfg["resource_types"] = dict(DEFAULT_CONFIG["resource_types"])
    cfg["defaults"] = dict(DEFAULT_CONFIG["defaults"])

    fpath = topics_file_path(path)
    try:
        with open(fpath, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return cfg
    except (OSError, ValueError) as exc:
        raise TopicConfigError(f"cannot read topic strategy {fpath}: {exc}") from exc

    if not isinstance(data, dict):
        raise TopicConfigError(f"topic strategy {fpath} is not a JSON object")
    return _merge(cfg, data)


def list_genres(config: Optional[dict] = None) -> List[str]:
    return list((config or load_topic_config()).get("genres", {}).keys())


def list_resource_types(config: Optional[dict] = None) -> List[str]:
    return list((config or load_topic_config()).get("resource_types", {}).keys())


def _make_target(genre: Optional[str], resource_type: Optional[str], config: dict) -> ResearchTarget:
    genres = config.get("genres", {})
    resources = config.get("resource_types", {})

    query_parts: List[str] = []
    keywords: List[str] = []

    g = genres.get(genre) if genre else None
    if g:
        query_parts.append(str(g.get("query") or genre).strip())
        keywords += [str(k) for k in g.get("keywords", [])]

    r = resources.get(resource_type) if resource_type else None
    if r:
        query_parts.append(str(r.get("query") or resource_type).strip())
        keywords += [str(k) for k in r.get("keywords", [])]

    if not query_parts:  # defensive: never produce an empty query
        query_parts.append(str(genre or resource_type or "electronic music resource").strip())

    query = " ".join(p for p in query_parts if p)
    category = genre or resource_type or "general"
    return ResearchTarget(
        genre=genre, resource_type=resource_type, category=category,
        query=query, keywords=tuple(dict.fromkeys(keywords)),
    )


def build_targets(
    categories: Optional[Sequence[str]] = None,
    rounds: Optional[int] = None,
    config: Optional[dict] = None,
) -> List[ResearchTarget]:
    """Return an ordered, finite list of research targets.

    ``categories`` may mix genre names and resource-type names. The generation
    order is genre-major (genre x resource) so a small ``rounds`` value still
    spreads across the requested genres.
    """
    cfg = config or load_topic_config()
    genres = cfg.get("genres", {})
    resources = cfg.get("resource_types", {})
    defaults = cfg.get("defaults", {})

    if not isinstance(rounds, int) or rounds <= 0:
        rounds = int(defaults.get("rounds", 3) or 3)

    selected = [c for c in (categories or []) if c]
    sel_genres = [c for c in selected if c in genres]
    sel_resources = [c for c in selected if c in resources]

    if not sel_genres and not sel_resources:
        if selected:
            # Unknown category names supplied: fall back to the defaults rather
            # than silently doing nothing.
            pass
        default_genres = [g for g in defaults.get("default_genres", []) if g in genres]
        sel_genres = default_genres or list(genres.keys())[:3]

    default_resource = defaults.get("default_resource_type")

    targets: List[ResearchTarget] = []
    if sel_genres and sel_resources:
        for genre in sel_genres:
            for resource in sel_resources:
                targets.append(_make_target(genre, resource, cfg))
    elif sel_genres:
        resource = default_resource if default_resource in resources else None
        if resource is None and resources:
            resource = next(iter(resources))
        for genre in sel_genres:
            targets.append(_make_target(genre, resource, cfg))
    else:
        for resource in sel_resources:
            targets.append(_make_target(None, resource, cfg))

    # De-duplicate identical queries while preserving order.
    seen = set()
    unique: List[ResearchTarget] = []
    for t in targets:
        if t.query in seen:
            continue
        seen.add(t.query)
        unique.append(t)

    return unique[:rounds]


def session_defaults(config: Optional[dict] = None) -> Dict[str, object]:
    """Expose defaults + available categories for the dashboard/app."""
    cfg = config or load_topic_config()
    defaults = cfg.get("defaults", {})
    return {
        "rounds": int(defaults.get("rounds", 3) or 3),
        "duration_minutes": int(defaults.get("duration_minutes", 15) or 15),
        "max_results": int(defaults.get("max_results", 12) or 12),
        "max_pages": int(defaults.get("max_pages", 8) or 8),
        "max_findings": int(defaults.get("max_findings", 5) or 5),
        "genres": list(cfg.get("genres", {}).keys()),
        "resource_types": list(cfg.get("resource_types", {}).keys()),
    }
