#!/usr/bin/env bash
# Start the Speculum voice loop on the CPU only, logging to speculum.log.
# Needs the OpenJarvis GUI server (port 8000) for the mirror display.
SRC="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
LOG="$HOME/.openjarvis/speculum.log"

# Two copies would fight over the microphone.
if pgrep -f "^python -u -m openjarvis[.]speculum[.]voice_loop" >/dev/null; then
    echo "Speculum is already running."
    exit 0
fi

# Keep one previous log, so the log never grows without limit.
if [ -f "$LOG" ] && [ "$(stat -c %s "$LOG")" -gt 1000000 ]; then
    mv "$LOG" "$LOG.1"
fi

export VIRTUAL_ENV="$SRC/.venv"
export PATH="$VIRTUAL_ENV/bin:$PATH"
export CUDA_VISIBLE_DEVICES=""
# Library deprecation warnings only fill the log.
export PYTHONWARNINGS="ignore"
# Use the downloaded speech models; never contact Hugging Face at startup.
export HF_HUB_OFFLINE=1
nohup python -u -m openjarvis.speculum.voice_loop >>"$LOG" 2>&1 &
echo "Speculum started (PID $!). Log: $LOG"
