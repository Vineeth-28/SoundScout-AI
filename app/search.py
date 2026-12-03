"""Deterministic natural-language interpretation for discovery search (Increment B).

Turns a free-text description such as "raw gritty analog bass for UKG" into
structured signals (genre, category, price, keywords) and ranks findings against
them.

This is a transparent **keyword interpretation** — it makes NO LLM call, costs no
API budget, and never invents a match. The UI labels it as an interpretation.
"""

from __future__ import annotations

import re

GENRE_SYNONYMS = {
    "uk garage": "UK Garage", "ukg": "UK Garage", "garage": "UK Garage",
    "2-step": "UK Garage", "2step": "UK Garage", "speed garage": "UK Garage",
    "uk bass": "UK Bass", "bassline": "UK Bass", "bass house": "UK Bass",
    "dubstep": "Dubstep", "brostep": "Dubstep", "140": "Dubstep",
    "riddim": "Riddim",
    "trap": "Trap", "808": "Trap",
    "baile funk": "Baile Funk", "funk carioca": "Baile Funk", "favela": "Baile Funk",
}

CATEGORY_SYNONYMS = {
    "growl": "Growl Bass", "wobble": "Wobble Bass", "reese": "Sub & Reese Bass",
    "sub bass": "Sub & Reese Bass", "analog bass": "Analog Bass Samples",
    "analogue bass": "Analog Bass Samples", "gritty": "Gritty Bass Samples",
    "distorted": "Gritty Bass Samples", "drum loop": "Drum Loops & Percussion",
    "drum kit": "Drum Loops & Percussion", "percussion": "Drum Loops & Percussion",
    "one shot": "One-Shots", "one-shot": "One-Shots", "oneshot": "One-Shots",
    "serum": "Serum Presets", "preset": "Synth Presets", "fx": "FX", "riser": "FX",
    "sample pack": "Sample Packs", "unprocessed": "Wet / Unprocessed Sounds",
    "wet": "Wet / Unprocessed Sounds", "vst": "Plugins", "plugin": "Plugins",
}

STOPWORDS = {
    "for", "the", "a", "an", "with", "and", "or", "of", "sounds", "sound", "to",
    "in", "no", "without", "raw", "dark", "aggressive", "clean", "warm",
    "metallic", "legit", "free", "some", "any", "please", "want", "need",
}


def interpret(q):
    """Return ``{raw, genres, categories, free, keywords}`` for a query string."""
    text = (q or "").lower()
    genres, cats = [], []
    for syn, g in GENRE_SYNONYMS.items():
        if syn in text and g not in genres:
            genres.append(g)
    for syn, c in CATEGORY_SYNONYMS.items():
        if syn in text and c not in cats:
            cats.append(c)
    free = "free" in text
    keywords = [w for w in re.findall(r"[a-z0-9]+", text)
                if w not in STOPWORDS and len(w) > 2]
    return {"raw": q, "genres": genres, "categories": cats,
            "free": free, "keywords": keywords}


def _hay(f):
    return " ".join(str(f.get(k) or "") for k in
                    ("title", "description", "category", "genre",
                     "sound_category", "tags", "producer")).lower()


def rank(findings, parsed):
    """Score + sort findings against the interpretation. Drops zero-signal rows.

    A row must match at least one signal (genre, category, keyword or the free
    flag) to be returned — the quality score only *orders* matches, it never
    turns a non-match into a result.
    """
    out = []
    for f in findings:
        signal = 0.0
        hay = _hay(f)
        if f.get("genre") in parsed["genres"]:
            signal += 3
        if any(g.lower() in hay for g in parsed["genres"]):
            signal += 1
        if f.get("category") in parsed["categories"]:
            signal += 3
        if f.get("sound_category") in parsed["categories"]:
            signal += 2
        for c in parsed["categories"]:
            if c.lower() in hay:
                signal += 1
        for kw in parsed["keywords"]:
            if kw in hay:
                signal += 1
        if parsed["free"] and (f.get("free_status") or "").lower() == "free":
            signal += 2
        if signal <= 0:
            continue
        try:
            signal += float(f.get("quality_score") or 0) * 0.2
        except (TypeError, ValueError):
            pass
        g = dict(f)
        g["_nl_score"] = round(signal, 2)
        out.append(g)
    out.sort(key=lambda x: (x["_nl_score"], x.get("relevance_score") or 0), reverse=True)
    return out
