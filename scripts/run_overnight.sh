#!/usr/bin/env bash
#
# Cron entry point for the SoundScout AI overnight research workflow.
#
#   * loads environment (including OPENROUTER_API_KEY) from the project .env
#   * runs the bounded multi-round workflow in the project virtualenv
#   * enforces a hard wall-clock backstop (the workflow also self-limits)
#   * appends cron-level output to logs/cron.log
#
# Single-flight is handled INSIDE the workflow (an exclusive flock on
# logs/overnight.lock), so cron runs and dashboard "Run Research Now" presses
# can never overlap. Do NOT add an outer flock here - it would collide with the
# lock the workflow itself holds.
#
# Installed cron entry (server clock is UTC; 00:00 IST == 18:30 UTC).
# NOTE: Debian/Ubuntu cron 3.0pl1 does NOT honour CRON_TZ, so the schedule is
# expressed in the UTC equivalent. The workflow itself runs with TZ=Asia/Kolkata
# so all its timestamps/logs are in IST.
#   CRON_TZ is ignored on this host (verified empirically), hence 30 18:
#   30 18 * * * /opt/soundscout-ai/scripts/run_overnight.sh
#
set -uo pipefail

PROJECT="/opt/soundscout-ai"
VENV_PY="$PROJECT/.venv/bin/python"
TIMEOUT_SECS=28800   # 8h hard backstop, well inside the 00:00-09:00 IST window

mkdir -p "$PROJECT/logs"

# Load the OpenRouter API key (chmod 600) if present.
if [ -f "$PROJECT/.env" ]; then
    set -a
    # shellcheck disable=SC1091
    . "$PROJECT/.env"
    set +a
fi

cd "$PROJECT" || exit 1

# Force the research window timezone regardless of the cron daemon's TZ.
export TZ="Asia/Kolkata"

exec timeout --signal=TERM --kill-after=120 "$TIMEOUT_SECS" \
    "$VENV_PY" "$PROJECT/scripts/overnight_workflow.py" "$@"
