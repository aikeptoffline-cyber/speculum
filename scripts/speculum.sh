#!/usr/bin/env bash
# Start the Speculum voice loop on the CPU only, logging to speculum.log.
# Needs the OpenJarvis GUI server (port 8000) for the web chat transcript.
SRC="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
export VIRTUAL_ENV="$SRC/.venv"
export PATH="$VIRTUAL_ENV/bin:$PATH"
export CUDA_VISIBLE_DEVICES=""
nohup python -u -m openjarvis.speculum.voice_loop >>"$HOME/.openjarvis/speculum.log" 2>&1 &
echo "Speculum started (PID $!). Log: $HOME/.openjarvis/speculum.log"
