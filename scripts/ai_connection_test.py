#!/usr/bin/env python3
"""Basic OpenRouter connection test for SoundScout AI.

Two levels:

* default: a FREE, zero-token call to ``GET /key`` that validates the API key
  and reports the remaining credit. This consumes no credits.
* ``--chat``: additionally sends a single, tiny completion (``max_tokens=1``)
  to confirm the configured model actually routes end to end.

The API key is read from ``OPENROUTER_API_KEY`` and is never printed.

Exit codes: 0 = success, 2 = no API key configured, 3 = connection error.
"""

from __future__ import annotations

import argparse
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from app.ai.openrouter_client import (  # noqa: E402
    API_KEY_ENV,
    DEFAULT_MODEL,
    MissingAPIKeyError,
    OpenRouterClient,
    OpenRouterError,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="SoundScout AI OpenRouter connection test")
    parser.add_argument("--model", default=os.environ.get("OPENROUTER_MODEL", DEFAULT_MODEL))
    parser.add_argument(
        "--chat",
        action="store_true",
        help="also send a minimal 1-token completion (consumes a negligible amount of credit)",
    )
    args = parser.parse_args()

    if not os.environ.get(API_KEY_ENV):
        print(f"[FAIL] {API_KEY_ENV} is not set in this environment.")
        print("       Export it first, e.g.  export OPENROUTER_API_KEY=...  "
              "(see .env.example). No API key value is ever printed.")
        return 2

    try:
        client = OpenRouterClient(model=args.model)
    except MissingAPIKeyError as exc:
        print(f"[FAIL] {exc}")
        return 2

    print(f"Model: {args.model}")
    print("Step 1/2: validating key via GET /key (free, no credits consumed)...")
    try:
        info = client.get_key_info()
    except OpenRouterError as exc:
        print(f"[FAIL] {exc}")
        return 3

    label = info.get("label", "(unset)")
    usage = info.get("usage")
    limit = info.get("limit")
    remaining = info.get("limit_remaining")
    print(f"    key label : {label}")
    print(f"    usage     : {usage}")
    print(f"    limit     : {limit}")
    print(f"    remaining : {remaining}")
    print("    -> key is VALID and accepted by OpenRouter")

    if args.chat:
        print("Step 2/2: minimal chat completion (max_tokens=1)...")
        try:
            reply = client.chat(
                [{"role": "user", "content": "Reply with the single word OK."}],
                max_tokens=1,
            )
        except OpenRouterError as exc:
            print(f"[FAIL] model call failed: {exc}")
            return 3
        print(f"    reply: {reply!r}")

    print("[OK] OpenRouter connection test passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
