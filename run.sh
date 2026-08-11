#!/bin/bash
# Job Automaton daily runner (macOS / Linux)
# Run this from cron. Paths resolve relative to this script, so no editing needed.
#
#   ./run.sh            # real run: scrape, screen, send to Telegram
#   ./run.sh --dry-run  # safe test: log results without consuming jobs

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOGFILE="$REPO_DIR/cron.log"

cd "$REPO_DIR" || exit 1

# cron runs with a minimal PATH — add the usual places tools get installed
export PATH="$HOME/.local/bin:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:$PATH"

# Prefer a virtualenv in the repo, else whatever python3 is on PATH
PYTHON="$REPO_DIR/.venv/bin/python"
if [ ! -x "$PYTHON" ]; then
    PYTHON="$(command -v python3)"
fi

if [ -z "$PYTHON" ]; then
    echo "$(date): FATAL: no python3 found on PATH" >> "$LOGFILE"
    exit 1
fi

echo "==============================" >> "$LOGFILE"
echo "Run: $(date)" >> "$LOGFILE"

ARGS=("main.py" "$@")

# Skip AI screening if the claude CLI isn't installed
if ! command -v claude &>/dev/null; then
    echo "claude CLI not available, running without AI screening" >> "$LOGFILE"
    ARGS+=("--no-ai")
fi

PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8 "$PYTHON" "${ARGS[@]}" >> "$LOGFILE" 2>&1

echo "Done: $(date)" >> "$LOGFILE"
echo "" >> "$LOGFILE"
