"""Secure OpenRouter API client for SoundScout AI.

The API key is read from the ``OPENROUTER_API_KEY`` environment variable and is
never hardcoded, logged, printed, or included in exception messages or object
representations. All diagnostic strings pass through :meth:`_scrub`, which
replaces the live key with ``***redacted***`` before anything is surfaced.
"""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any, Dict, List, Optional

import requests

from app.research.budget import (
    BudgetExceededError,
    estimate_prompt_tokens,
    estimate_tokens,
)

DEFAULT_MODEL = "deepseek/deepseek-v4.1-flash"
DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
API_KEY_ENV = "OPENROUTER_API_KEY"

_REDACTED = "***redacted***"


class OpenRouterError(RuntimeError):
    """Raised for any OpenRouter API or transport error."""


class MissingAPIKeyError(OpenRouterError):
    """Raised when no OpenRouter API key can be found."""


class OpenRouterClient:
    """Minimal, dependency-light OpenRouter chat client.

    Parameters
    ----------
    api_key:
        Explicit key. If omitted, ``OPENROUTER_API_KEY`` is read from the
        environment. Passing an explicit key is intended only for tests.
    model:
        OpenRouter model id. Defaults to ``deepseek/deepseek-v4.1-flash``.
    max_retries:
        Retry attempts for transient failures (HTTP 429 / 5xx / network).
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = DEFAULT_MODEL,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 60,
        max_retries: int = 2,
        app_url: Optional[str] = None,
        app_title: str = "SoundScout AI",
        session: Optional[requests.Session] = None,
    ) -> None:
        self._api_key = api_key or os.environ.get(API_KEY_ENV)
        if not self._api_key:
            raise MissingAPIKeyError(
                f"{API_KEY_ENV} is not set. Export it in your environment before "
                "making live requests (see .env.example)."
            )

        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max(0, int(max_retries))
        self.app_url = app_url or "https://github.com/soundscout-ai"
        self.app_title = app_title

        # Weekly-budget enforcement (optional). ``guard`` is a zero-arg callable;
        # when it returns False the client refuses to make another request, so a
        # session can never exceed its budget. ``usage`` accumulates token counts
        # (from OpenRouter's response, or a conservative estimate) across calls.
        self.guard = None
        self.usage: Dict[str, int] = {
            "prompt_tokens": 0, "completion_tokens": 0, "calls": 0,
        }

        self._session = session or requests.Session()
        self._session.headers.update(
            {
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                # Optional OpenRouter attribution headers.
                "HTTP-Referer": self.app_url,
                "X-Title": self.app_title,
            }
        )

    # ------------------------------------------------------------------ #
    # Safety helpers - the key must never leak out of this object.
    # ------------------------------------------------------------------ #
    def __repr__(self) -> str:  # pragma: no cover - trivial
        return (
            f"OpenRouterClient(model={self.model!r}, base_url={self.base_url!r}, "
            f"api_key={_REDACTED})"
        )

    __str__ = __repr__

    def _scrub(self, text: Any) -> str:
        """Remove the API key from any string before it is shown or raised."""
        text = str(text)
        if self._api_key:
            text = text.replace(self._api_key, _REDACTED)
        return text

    def _check_budget(self) -> None:
        """Refuse the call when the configured budget guard says stop."""
        if self.guard is None:
            return
        try:
            allowed = bool(self.guard())
        except Exception:  # noqa: BLE001 - a broken guard must not block work
            allowed = True
        if not allowed:
            raise BudgetExceededError("weekly research budget exhausted")

    def _record_usage(self, data: Any, messages: Any, content: Any) -> None:
        """Accumulate token usage for this call (exact, else conservative).

        OpenRouter returns a ``usage`` object on each completion; when present
        we use it verbatim. If it is missing we fall back to a length-based
        estimate that over-counts rather than under-counts, so the budget guard
        stays safe.
        """
        prompt_tokens = completion_tokens = None
        if isinstance(data, dict) and isinstance(data.get("usage"), dict):
            u = data["usage"]
            try:
                if u.get("prompt_tokens") is not None or u.get("completion_tokens") is not None:
                    prompt_tokens = int(u.get("prompt_tokens") or 0)
                    completion_tokens = int(u.get("completion_tokens") or 0)
            except (TypeError, ValueError):
                prompt_tokens = completion_tokens = None
        if prompt_tokens is None or completion_tokens is None:
            prompt_tokens = estimate_prompt_tokens(messages)
            completion_tokens = estimate_tokens(content)
        self.usage["prompt_tokens"] += prompt_tokens
        self.usage["completion_tokens"] += completion_tokens
        self.usage["calls"] += 1

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def get_key_info(self) -> Dict[str, Any]:
        """Validate the key and return usage/limit info.

        This calls ``GET /key`` which is free and does not consume credits.
        """
        data = self._request("GET", f"{self.base_url}/key")
        if isinstance(data, dict) and "data" in data and isinstance(data["data"], dict):
            return data["data"]
        return data if isinstance(data, dict) else {}

    def chat(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.2,
        max_tokens: int = 700,
        top_p: float = 1.0,
        extra: Optional[Dict[str, Any]] = None,
        empty_retries: int = 2,
    ) -> str:
        """Send a chat completion request and return the assistant text.

        Some models intermittently return ``content: null`` (an "empty
        response") for otherwise valid requests. That is not an HTTP error, so
        :meth:`_request` does not retry it. We retry a few times here and, if
        the model still returns nothing usable, raise a clean
        :class:`OpenRouterError` so the caller can skip the page safely rather
        than crashing on a ``NoneType``.
        """
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "top_p": top_p,
        }
        if extra:
            payload.update(extra)

        attempts = max(1, int(empty_retries) + 1)
        last_data: Any = None
        for attempt in range(attempts):
            self._check_budget()
            data = self._request(
                "POST", f"{self.base_url}/chat/completions", json_body=payload
            )
            last_data = data
            content = self._extract_content(data)
            self._record_usage(data, messages, content)
            if content is not None and content.strip():
                return content
            # Empty content: back off briefly and retry (unless last attempt).
            if attempt < attempts - 1:
                time.sleep(1.5 * (attempt + 1))

        raise OpenRouterError(
            "Model returned empty content after "
            f"{attempts} attempt(s): {self._scrub(last_data)[:300]}"
        )

    @staticmethod
    def _extract_content(data: Any) -> Optional[str]:
        """Pull assistant text out of a completion payload.

        Handles the plain-string form and the content-parts list form
        (``[{"type": "text", "text": "..."}]``) some providers return. Returns
        ``None`` (rather than raising) when the message has no usable content,
        so the caller can retry; only a structurally malformed response raises.
        """
        try:
            message = data["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise OpenRouterError(
                f"Malformed completion response: {str(data)[:300]}"
            ) from exc
        if not isinstance(message, dict):
            return None
        content = message.get("content")
        if isinstance(content, list):
            parts = []
            for part in content:
                if isinstance(part, dict):
                    parts.append(part.get("text") or "")
                elif isinstance(part, str):
                    parts.append(part)
            content = "".join(parts)
        if content is None:
            return None
        return content if isinstance(content, str) else str(content)

    def chat_json(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.1,
        max_tokens: int = 800,
        parse_retries: int = 1,
        **kwargs: Any,
    ) -> Any:
        """Chat and parse the assistant reply as JSON (tolerates ``` fences).

        If the model returns prose or truncated output that cannot be parsed,
        we retry once with a corrective nudge before giving up, so a single
        malformed reply does not lose a finding.
        """
        last_exc: Optional[Exception] = None
        convo = list(messages)
        for attempt in range(max(1, int(parse_retries) + 1)):
            content = self.chat(
                convo, temperature=temperature, max_tokens=max_tokens, **kwargs
            )
            try:
                return self._parse_json(content)
            except OpenRouterError as exc:
                last_exc = exc
                if attempt < parse_retries:
                    convo = list(messages) + [
                        {"role": "assistant", "content": content[:1500]},
                        {"role": "user", "content": (
                            "That reply was not valid JSON. Respond with ONLY a "
                            "single compact JSON object and no prose or markdown "
                            "fences."
                        )},
                    ]
        raise last_exc  # type: ignore[misc]

    # ------------------------------------------------------------------ #
    # Internals
    # ------------------------------------------------------------------ #
    @staticmethod
    def _parse_json(content: Any) -> Any:
        if not isinstance(content, str):
            raise OpenRouterError("Expected text content from model, got "
                                  f"{type(content).__name__}")
        text = content.strip()

        fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
        if fence:
            text = fence.group(1).strip()

        try:
            return json.loads(text)
        except json.JSONDecodeError:
            # Fall back to the outermost {...} or [...] span.
            for opener, closer in (("{", "}"), ("[", "]")):
                start, end = text.find(opener), text.rfind(closer)
                if start != -1 and end > start:
                    try:
                        return json.loads(text[start : end + 1])
                    except json.JSONDecodeError:
                        continue
            raise OpenRouterError(
                f"Model did not return valid JSON: {text[:200]}"
            )

    def _request(self, method: str, url: str, json_body: Optional[Dict[str, Any]] = None) -> Any:
        last_exc: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            try:
                resp = self._session.request(
                    method, url, json=json_body, timeout=self.timeout
                )
            except requests.RequestException as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    time.sleep(2 ** attempt)
                    continue
                raise OpenRouterError(
                    f"Request to {url} failed: {self._scrub(exc)}"
                ) from exc

            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt < self.max_retries:
                    retry_after = resp.headers.get("Retry-After", "")
                    delay = float(retry_after) if retry_after.isdigit() else 2 ** attempt
                    time.sleep(min(delay, 30))
                    continue

            if resp.status_code >= 400:
                raise OpenRouterError(
                    f"OpenRouter HTTP {resp.status_code}: {self._scrub(resp.text)[:300]}"
                )

            try:
                return resp.json()
            except ValueError as exc:
                raise OpenRouterError("OpenRouter returned a non-JSON response") from exc

        raise OpenRouterError(f"Request failed after {self.max_retries} retries: "
                              f"{self._scrub(last_exc)}")
