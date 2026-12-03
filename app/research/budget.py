"""Weekly API budget guard for SoundScout AI research.

OpenRouter bills in USD, but the operator's budget is expressed in INR. This
module tracks cumulative API spend for the current **IST ISO week** in a small
JSON file and lets the research engine hard-stop the moment the weekly budget
is exhausted. Nothing resumes until the week rolls over.

Design rules
------------
* **Exact when possible, conservative otherwise.** Spend is computed from the
  token ``usage`` OpenRouter returns on every completion. If a response omits
  ``usage`` (rare), we fall back to a *conservative* length-based token
  estimate (``chars/4`` rounded up) so we never under-count.
* **Hard stop.** :meth:`WeeklyBudget.exhausted` flips True at or above the cap;
  the research client refuses to make another call and the session ends.
* **No credentials.** This module never reads or logs the API key; pricing is
  static configuration.
* **Week boundary.** The bucket key is ``YYYY-Www`` from the IST calendar, so a
  new week automatically resets spend.

Configuration (all optional, sensible defaults):
    SOUNDSCOUT_WEEKLY_BUDGET_INR   default 100.0
    SOUNDSCOUT_WEEKLY_BUDGET_USD   overrides the INR-derived USD cap if set
    SOUNDSCOUT_USD_INR             default 93.08 (used to convert the cap)
    SOUNDSCOUT_BUDGET_FILE         default <project>/data/budget.json
"""

from __future__ import annotations

import datetime as dt
import json
import math
import os
import tempfile
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_BUDGET_FILE = os.path.join(PROJECT_ROOT, "data", "budget.json")

# USD price per single token, from OpenRouter's public /models pricing.
# (prompt = input, completion = output.)
PRICING: Dict[str, Dict[str, float]] = {
    "deepseek/deepseek-v4.1-flash": {"prompt": 5.05e-8, "completion": 4.8e-7},
}
# Conservative fallback for any model we have no price for: assume a fairly
# expensive model so an unknown price can never make us overspend silently.
DEFAULT_PRICING = {"prompt": 1.5e-7, "completion": 1.5e-6}


class BudgetExceededError(RuntimeError):
    """Raised when a call is attempted with no weekly budget remaining."""


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
def usd_inr_rate() -> float:
    try:
        return float(os.environ.get("SOUNDSCOUT_USD_INR") or 93.08)
    except (TypeError, ValueError):
        return 93.08


def weekly_budget_inr() -> float:
    try:
        return float(os.environ.get("SOUNDSCOUT_WEEKLY_BUDGET_INR") or 100.0)
    except (TypeError, ValueError):
        return 100.0


def weekly_budget_usd() -> float:
    """The weekly cap in USD. An explicit USD override wins over INR/rate."""
    override = os.environ.get("SOUNDSCOUT_WEEKLY_BUDGET_USD")
    if override:
        try:
            return float(override)
        except (TypeError, ValueError):
            pass
    return weekly_budget_inr() / max(1e-9, usd_inr_rate())


def week_key(now: Optional[dt.datetime] = None) -> str:
    """IST-calendar ISO week key, e.g. ``2026-W49``."""
    now = now or dt.datetime.now(IST)
    if now.tzinfo is None:
        now = now.replace(tzinfo=IST)
    else:
        now = now.astimezone(IST)
    iso = now.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


# --------------------------------------------------------------------------- #
# Token / cost estimation
# --------------------------------------------------------------------------- #
def estimate_tokens(text: Any) -> int:
    """Conservative token estimate for a string (~4 chars/token, rounded up)."""
    if text is None:
        return 0
    if not isinstance(text, str):
        text = str(text)
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 4))


def messages_chars(messages: Any) -> int:
    total = 0
    if isinstance(messages, (list, tuple)):
        for m in messages:
            if isinstance(m, dict):
                total += len(str(m.get("content", "")))
            else:
                total += len(str(m))
    else:
        total += len(str(messages or ""))
    return total


def estimate_prompt_tokens(messages: Any) -> int:
    return max(1, math.ceil(messages_chars(messages) / 4))


def pricing_for(model: Optional[str]) -> Dict[str, float]:
    return PRICING.get(model or "", DEFAULT_PRICING)


def cost_usd(model: Optional[str], prompt_tokens: int, completion_tokens: int) -> float:
    p = pricing_for(model)
    return prompt_tokens * p["prompt"] + completion_tokens * p["completion"]


# --------------------------------------------------------------------------- #
# Weekly budget store
# --------------------------------------------------------------------------- #
class WeeklyBudget:
    """Track and enforce the weekly API budget, bucketed by IST ISO week."""

    def __init__(
        self,
        path: Optional[str] = None,
        budget_usd: Optional[float] = None,
        now: Optional[dt.datetime] = None,
    ) -> None:
        self.path = path or os.environ.get("SOUNDSCOUT_BUDGET_FILE") or DEFAULT_BUDGET_FILE
        self._now = now
        self._override_usd = budget_usd
        self._data = self._load()
        self.reset_if_new_week()

    # -- config ---------------------------------------------------------- #
    def _now_dt(self) -> dt.datetime:
        return self._now or dt.datetime.now(IST)

    @property
    def limit_usd(self) -> float:
        return self._override_usd if self._override_usd is not None else weekly_budget_usd()

    @property
    def rate(self) -> float:
        return usd_inr_rate()

    # -- persistence ----------------------------------------------------- #
    def _load(self) -> Dict[str, Any]:
        try:
            with open(self.path, encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict) and "week_key" in data:
                return data
        except (OSError, ValueError):
            pass
        return {}

    def _save(self) -> None:
        data = dict(self._data)
        data["updated_at"] = self._now_dt().strftime("%Y-%m-%d %H:%M:%S IST")
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.path), prefix=".budget_")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2, sort_keys=True)
            os.replace(tmp, self.path)
        except OSError:
            pass  # a write failure must never abort a research run

    # -- week rollover --------------------------------------------------- #
    def reset_if_new_week(self) -> bool:
        """Start a fresh bucket when the IST week changes. Returns True if reset."""
        key = week_key(self._now_dt())
        if self._data.get("week_key") != key:
            self._data = {
                "week_key": key,
                "spent_usd": 0.0,
                "calls": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
            }
            self._save()
            return True
        return False

    # -- reads ----------------------------------------------------------- #
    @property
    def spent_usd(self) -> float:
        return float(self._data.get("spent_usd") or 0.0)

    @property
    def spent_inr(self) -> float:
        return self.spent_usd * self.rate

    @property
    def limit_inr(self) -> float:
        return self.limit_usd * self.rate

    @property
    def remaining_usd(self) -> float:
        return max(0.0, self.limit_usd - self.spent_usd)

    @property
    def remaining_inr(self) -> float:
        return max(0.0, self.limit_inr - self.spent_inr)

    @property
    def calls(self) -> int:
        return int(self._data.get("calls") or 0)

    def exhausted(self) -> bool:
        """True once the weekly cap has been reached or exceeded."""
        return self.spent_usd >= self.limit_usd

    def can_afford(self, usd: float) -> bool:
        return (self.spent_usd + max(0.0, usd)) <= self.limit_usd

    # -- writes ---------------------------------------------------------- #
    def record(
        self,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        model: Optional[str] = None,
        calls: int = 1,
    ) -> float:
        """Add one call's token usage; returns the USD cost of this call."""
        cost = cost_usd(model, int(prompt_tokens or 0), int(completion_tokens or 0))
        self._data["spent_usd"] = round(self.spent_usd + cost, 8)
        self._data["calls"] = self.calls + int(calls)
        self._data["prompt_tokens"] = int(self._data.get("prompt_tokens") or 0) + int(prompt_tokens or 0)
        self._data["completion_tokens"] = int(self._data.get("completion_tokens") or 0) + int(completion_tokens or 0)
        self._save()
        return cost

    # -- reporting ------------------------------------------------------- #
    def summary(self) -> Dict[str, Any]:
        return {
            "week_key": self._data.get("week_key"),
            "spent_usd": round(self.spent_usd, 4),
            "spent_inr": round(self.spent_inr, 2),
            "limit_usd": round(self.limit_usd, 4),
            "limit_inr": round(self.limit_inr, 2),
            "remaining_usd": round(self.remaining_usd, 4),
            "remaining_inr": round(self.remaining_inr, 2),
            "calls": self.calls,
            "exhausted": self.exhausted(),
        }

    def summary_line(self) -> str:
        s = self.summary()
        return (
            f"Weekly API budget ({s['week_key']}): "
            f"₹{s['spent_inr']:.2f} of ₹{s['limit_inr']:.0f} used "
            f"({s['calls']} calls) — ₹{s['remaining_inr']:.2f} remaining."
        )
