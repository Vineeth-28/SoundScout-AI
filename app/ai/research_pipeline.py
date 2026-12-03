"""AI research pipeline for SoundScout AI.

Flow: ``search -> fetch/extract -> summarize+classify (LLM) -> persist``.

The pipeline is deliberately dependency-injected (``client``, ``db``,
``searcher``, ``extractor``) so it can be exercised in tests without any
network access or API credit spend. Findings are structured dicts with the
fields the SoundScout database and report generator already understand:

    title, category, description, price, free_status, source_url,
    date_discovered, relevance_score
"""

from __future__ import annotations

import datetime as _dt
from typing import Any, Dict, List, Optional

from app.research.budget import BudgetExceededError
from app.research.errors import SessionStopped
from app.research.intelligence import (
    GENRES,
    SOUND_CATEGORIES,
    SOUND_TAGS,
    enrich as enrich_intelligence,
    insert_kwargs,
    normalize_sound_category,
    quality_score as compute_quality,
)
from app.research.scoring import freshness_factor, rank_score, resource_relevance
from app.research.verification import is_valid_url

CATEGORIES = [
    # Genres
    "UK Bass",
    "UK Garage",
    "Dubstep",
    "Riddim",
    "Trap",
    "Baile Funk",
    # Resource types
    "Sample Packs",
    "Raw Audio Samples",
    "Analog Bass Samples",
    "Gritty Bass Samples",
    "Growl Bass",
    "Wobble Bass",
    "Wet / Unprocessed Sounds",
    "Serum Presets",
    "Synth Presets",
    "Plugins",
    "Sound Design Tutorials",
    "Producer Resources",
    # Legacy / generic
    "Tutorials",
    "general",
]

FREE_STATUSES = {"free", "paid", "freemium", "unknown"}

SYSTEM_PROMPT = (
    "You are SoundScout AI, a music-production research assistant. You extract "
    "structured findings about sample packs, synth presets, plugins and tutorials. "
    "Respond ONLY with a single compact JSON object and no prose."
)

ITEM_INSTRUCTIONS = (
    "From the web page below, produce a JSON object with EXACTLY these keys:\n"
    '  "title": string (the resource name)\n'
    '  "category": one of %CATS%\n'
    '  "description": 1-2 sentence summary\n'
    '  "price": string, e.g. "19.99", "Free", or "N/A"\n'
    '  "free_status": one of free | paid | freemium | unknown\n'
    '  "relevance_score": number 0-10 for relevance to the research topic\n'
    '  "genre": one of %GENRES% (or "" if not stated)\n'
    '  "sound_category": one of %SOUNDCATS% (or "" if not stated)\n'
    '  "tags": array of sound-character tags chosen ONLY from %TAGS%, and ONLY '
    'when the page text supports them (use an empty array if unsure)\n'
    '  "producer": string, the creator / studio / label, or "" if not stated\n'
    '  "formats": string, e.g. "WAV, MIDI" (or "" if not stated)\n'
    '  "sample_count": integer count of samples/loops if stated, else null\n'
    '  "license": string, the licence exactly as stated (e.g. "Royalty-free"), '
    'or "" if not stated\n'
    '  "commercial_use": "yes" | "no" | "unknown" (only if explicitly stated)\n'
    '  "royalty_free": "yes" | "no" | "unknown" (only if explicitly stated)\n'
    '  "is_relevant": boolean (false if the page is not about a music resource)\n'
    "Rules: NEVER guess licensing, pricing, sample counts or availability — use "
    '"" / null / unknown when the page does not state them. Only add a tag when '
    "the page describes that character.\n"
    "If the page is irrelevant, set is_relevant=false and relevance_score=0."
).replace("%CATS%", ", ".join(CATEGORIES)) \
 .replace("%GENRES%", ", ".join(GENRES)) \
 .replace("%SOUNDCATS%", ", ".join(SOUND_CATEGORIES)) \
 .replace("%TAGS%", ", ".join(SOUND_TAGS))


class ResearchError(RuntimeError):
    """Raised when the pipeline cannot produce a usable finding."""


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _default_searcher():
    """SearXNG (primary) -> DuckDuckGo (fallback)."""
    from app.websearch import default_searcher

    return default_searcher()


def _default_extractor():
    from app.websearch.extract import PageExtractor

    return PageExtractor()


class ResearchPipeline:
    """Search the web and turn pages into structured, classified findings."""

    def __init__(
        self,
        client,
        db=None,
        searcher=None,
        extractor=None,
        max_results: int = 5,
        max_pages: int = 3,
        max_chars: int = 4000,
        require_fetched: bool = False,
        target=None,
    ) -> None:
        self.client = client
        self.db = db
        self.searcher = searcher or _default_searcher()
        self.extractor = extractor or _default_extractor()
        self.max_results = max_results
        self.max_pages = max_pages
        self.max_chars = max_chars
        # When True, a page that cannot be fetched is skipped entirely rather
        # than being classified from its search snippet (no snippet fallback).
        self.require_fetched = require_fetched
        # Optional ResearchTarget (genre x resource type). When present the
        # pipeline validates source URLs, tags each finding with its target and
        # computes a composite ranking score (stored in relevance_score).
        self.target = target
        # Per-page failures (fetch or model) are collected here, not raised, so
        # one bad page never aborts a long unattended run.
        self.errors: List[tuple] = []
        # Counters reset on each research() call; used for dashboard telemetry.
        self.rejected: int = 0          # fetched + analysed but not relevant
        self.skipped_unfetched: int = 0  # dropped because the page could not be read
        self.skipped_invalid: int = 0    # dropped because the URL was malformed

    # ------------------------------------------------------------------ #
    def research(
        self,
        topic: str,
        category: str = "general",
        max_results: Optional[int] = None,
        max_pages: Optional[int] = None,
        save: bool = False,
        max_findings: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Run the pipeline for ``topic`` and return structured findings.

        ``save=True`` inserts the findings into ``self.db`` (if provided).
        Set ``save=False`` (default) for a dry run that touches no database.
        ``max_findings`` stops early once that many relevant findings are found.
        """
        max_results = max_results or self.max_results
        max_pages = max_pages or self.max_pages

        results = self.searcher.search(topic, max_results=max_results)
        findings: List[Dict[str, Any]] = []
        self.rejected = 0
        self.skipped_unfetched = 0
        self.skipped_invalid = 0

        for result in list(results)[:max_pages]:
            url = _get(result, "url") or ""
            title = _get(result, "title") or url
            snippet = _get(result, "snippet") or ""
            published = _get(result, "published_date") or _get(result, "publishedDate")

            # URL verification: never spend a fetch (or save a finding) on a
            # malformed source URL.
            if not is_valid_url(url):
                self.skipped_invalid += 1
                continue

            text = ""
            try:
                text = self.extractor.fetch_text(url) or ""
            except SessionStopped:
                raise  # a user-requested stop must unwind the whole round
            except Exception:  # noqa: BLE001 - a dead page must not kill the run
                text = ""

            fetched = bool(text.strip())
            if not fetched and self.require_fetched:
                # No snippet fallback: skip pages we could not actually read.
                self.skipped_unfetched += 1
                continue

            document = (text or snippet)[: self.max_chars]
            try:
                finding = self._analyze(topic, title, url, document, category)
            except (SessionStopped, BudgetExceededError):
                raise  # a user stop or a budget stop unwinds the whole round
            except Exception as exc:  # noqa: BLE001 - skip this page, keep going
                self.errors.append((url, f"{type(exc).__name__}: {exc}"))
                continue
            finding["verified"] = fetched
            finding["source_type"] = "page" if fetched else "snippet"

            if self.target is not None:
                self._apply_target(finding, published)

            if finding.get("is_relevant", True):
                findings.append(finding)
                if max_findings and len(findings) >= max_findings:
                    break
            else:
                self.rejected += 1

        if save and self.db is not None:
            self._persist(findings)

        return findings

    # ------------------------------------------------------------------ #
    def _analyze(
        self, topic: str, title: str, url: str, document: str, default_category: str
    ) -> Dict[str, Any]:
        prompt = (
            f"Research topic: {topic}\n\n"
            f"Page title: {title}\n"
            f"Page url: {url}\n\n"
            f"Page text:\n{document}\n\n"
            f"{ITEM_INSTRUCTIONS}"
        )
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ]
        data = self.client.chat_json(messages, max_tokens=900, empty_retries=3)
        if not isinstance(data, dict):
            raise ResearchError(
                f"Expected a JSON object from the model, got {type(data).__name__}"
            )
        return self._normalize(data, url, title, default_category)

    @staticmethod
    def _normalize(
        data: Dict[str, Any], url: str, fallback_title: str, default_category: str
    ) -> Dict[str, Any]:
        def as_str(key: str, default: str = "") -> str:
            value = data.get(key, default)
            if value is None:
                return default
            return value.strip() if isinstance(value, str) else str(value)

        category = data.get("category") or default_category
        if category not in CATEGORIES:
            category = default_category

        try:
            relevance = float(data.get("relevance_score", 0) or 0)
        except (TypeError, ValueError):
            relevance = 0.0
        relevance = max(0.0, min(10.0, relevance))

        free_status = (as_str("free_status", "unknown") or "unknown").lower()
        if free_status not in FREE_STATUSES:
            free_status = "unknown"

        finding = {
            "title": as_str("title") or fallback_title,
            "category": category,
            "description": as_str("description"),
            "price": as_str("price") or "N/A",
            "free_status": free_status,
            "source_url": as_str("source_url") or url,
            "date_discovered": _dt.datetime.now(_dt.timezone.utc).strftime(
                "%Y-%m-%d %H:%M:%S"
            ),
            "relevance_score": relevance,
            "is_relevant": bool(data.get("is_relevant", True)),
            # Music-intelligence fields (Priority 5) — normalised by enrich().
            "genre": data.get("genre"),
            "sound_category": data.get("sound_category"),
            "tags": data.get("tags"),
            "producer": data.get("producer"),
            "formats": data.get("formats"),
            "sample_count": data.get("sample_count"),
            "license": data.get("license"),
            "commercial_use": data.get("commercial_use"),
            "royalty_free": data.get("royalty_free"),
        }
        return enrich_intelligence(finding)

    def _apply_target(self, finding: Dict[str, Any], published: Any = None) -> None:
        """Attach target metadata and the composite ranking score.

        Called only for category-aware sessions (``target`` set). The model's
        raw relevance is preserved as ``model_relevance``; ``relevance_score``
        becomes the blended ranking score so the DB column stays compatible.
        """
        target = self.target
        if target is None:
            return
        haystack = f"{finding.get('title', '')} {finding.get('description', '')}"
        match = resource_relevance(haystack, target.keywords)
        fresh = freshness_factor(published)
        model_rel = finding.get("relevance_score", 0.0)
        finding["model_relevance"] = model_rel
        finding["resource_match"] = match
        finding["freshness"] = fresh
        finding["target"] = {
            "genre": target.genre,
            "resource_type": target.resource_type,
            "category": target.category,
        }
        finding["relevance_score"] = rank_score(
            model_rel, resource_match=match,
            verified=bool(finding.get("verified")), freshness=fresh,
        )
        # The round's target category is authoritative for this finding.
        finding["category"] = target.category
        # Priority 5: the target's genre / resource type are authoritative when
        # known, and the evidence-based quality score is recomputed now that the
        # final relevance is set.
        if target.genre:
            finding["genre"] = target.genre
        mapped_sound = normalize_sound_category(target.resource_type)
        if mapped_sound:
            finding["sound_category"] = mapped_sound
        finding["quality_score"] = compute_quality(finding)

    def _persist(self, findings: List[Dict[str, Any]]) -> int:
        inserted = 0
        for f in findings:
            ok = self.db.insert_finding(
                source_url=f["source_url"],
                title=f["title"],
                description=f.get("description", ""),
                price=f.get("price", ""),
                free_status=f.get("free_status", "unknown"),
                relevance_score=f.get("relevance_score", 0.0),
                category=f.get("category", "general"),
                verified=1 if f.get("verified") else 0,
                **insert_kwargs(f),
            )
            if ok:
                inserted += 1
        return inserted
