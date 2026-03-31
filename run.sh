#!/bin/bash
# Job Automaton daily runner
# Activates venv, runs the pipeline, logs output

export PATH="/Users/swatipratyusha/.local/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
export HOME="/Users/swatipratyusha"

cd /Users/swatipratyusha/job-automaton

# Use venv python if available, else system python
PYTHON="/Users/swatipratyusha/Documents/official/prayogam/venv/bin/python3"
if [ ! -f "$PYTHON" ]; then
    PYTHON="/Library/Frameworks/Python.framework/Versions/3.10/bin/python3"
fi

LOGFILE="/Users/swatipratyusha/job-automaton/cron.log"

echo "==============================" >> "$LOGFILE"
echo "Run: $(date)" >> "$LOGFILE"

# Check if claude CLI is available for AI screening
if command -v claude &>/dev/null; then
    $PYTHON main.py >> "$LOGFILE" 2>&1
else
    echo "claude CLI not available, running without AI screening" >> "$LOGFILE"
    $PYTHON main.py --no-ai >> "$LOGFILE" 2>&1
fi

echo "Done: $(date)" >> "$LOGFILE"
echo "" >> "$LOGFILE"
