#!/usr/bin/env bash
# Start the OpenJarvis servers at login and show the Speculum mirror page
# full screen. The OpenJarvis chat page is not opened: it loads its own
# models and takes memory the mirror needs.

set -u

URL="http://127.0.0.1:5173/mirror"
LOG="$HOME/.openjarvis/gui-launch.log"

if ! curl -sf -o /dev/null "$URL"; then
    set -a
    . "$HOME/.openjarvis/cloud-keys.env"
    set +a
    # Keep the server's speech on the CPU; the mirror runs CPU only.
    export CUDA_VISIBLE_DEVICES=""
    nohup "$HOME/.local/bin/jarvis" gui --no-browser >>"$LOG" 2>&1 &
    for _ in $(seq 1 60); do
        curl -sf -o /dev/null "$URL" && break
        sleep 2
    done
fi

# A separate browser profile so kiosk mode works even when Chrome is
# already open. Alt+F4 closes it.
nohup google-chrome --kiosk --user-data-dir="$HOME/.openjarvis/mirror-browser" \
    --no-first-run --noerrdialogs --disable-session-crashed-bubble \
    "$URL" >/dev/null 2>&1 &
