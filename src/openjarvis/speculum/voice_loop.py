"""Speculum voice loop: say "Speculum", then your request.

Runs on the CPU only. Every spoken reply is also shown as text, in the
terminal and in the OpenJarvis web chat, before it is spoken. Each request's
stage timings are appended to ~/.openjarvis/speculum-timings.jsonl.

Usage:
    python -m openjarvis.speculum.voice_loop
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import httpx

from openjarvis.core.paths import get_config_dir
from openjarvis.speculum.engine import (
    MODEL,
    THREADS,
    Ears,
    SENTENCE_END,
    Mouth,
    ask_sentences,
    find_wake_word,
)
from openjarvis.speculum.web import needs_web, web_context
from openjarvis.speculum.listen import record_request
from openjarvis.speech.voice_io import play_wav

VOICE_LOG_URL = "http://127.0.0.1:8000/v1/voice/log"
VOICE_STATE_URL = "http://127.0.0.1:8000/v1/voice/state"
# Development only: set to a folder to save recordings where no wake word was
# found, and to log every transcript. Off by default: both can hold other
# people's conversations. Saved recordings are pruned to the last
# DEBUG_KEEP_FILES and never kept longer than a day.
DEBUG_KEEP_FILES = 20
DEBUG_MAX_AGE_SECONDS = 24 * 3600
DEBUG_AUDIO_DIR = (
    Path(os.environ["SPECULUM_DEBUG_AUDIO"]) if os.environ.get("SPECULUM_DEBUG_AUDIO") else None
)
# Pause after speaking so the speaker's tail does not get recorded.
ECHO_PAUSE_SECONDS = 1.5
# Background talk can keep a recording open, so cap its length.
MAX_RECORD_SECONDS = 10
# Keep only the most recent turns in the conversation sent to the model.
MAX_TURNS = 12

WORD = re.compile(r"[a-z']+")
# Said after the wake word to end the conversation, e.g. "Speculum, stop".
STOP_PHRASE = re.compile(
    r"^(?:stop|stop talking|that's all|that is all|goodbye|good bye|never mind|"
    r"nevermind|be quiet)\b[.!]*$",
    re.IGNORECASE,
)
STOP_REPLY = "Okay, I'll stop. Say Speculum when you need me."


def is_echo(heard: str, last_reply: str) -> bool:
    """True if the heard words are mostly words Speculum just said."""
    heard_words = WORD.findall(heard.lower())
    if not heard_words or not last_reply:
        return False
    reply_words = set(WORD.findall(last_reply.lower()))
    overlap = sum(1 for word in heard_words if word in reply_words)
    return overlap / len(heard_words) >= 0.6


def log_to_web(role: str, content: str) -> None:
    """Show this message in the OpenJarvis web chat. Never stops the loop."""
    try:
        httpx.post(
            VOICE_LOG_URL, json={"role": role, "content": content}, timeout=5.0
        ).raise_for_status()
    except httpx.HTTPError:
        pass


def save_debug_audio(audio: bytes) -> None:
    """Keep a missed recording for wake word tuning, pruning old ones."""
    DEBUG_AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    (DEBUG_AUDIO_DIR / f"miss-{int(time.time())}.wav").write_bytes(audio)
    files = sorted(DEBUG_AUDIO_DIR.glob("miss-*.wav"), key=lambda f: f.stat().st_mtime)
    for i, f in enumerate(files):
        if i < len(files) - DEBUG_KEEP_FILES or time.time() - f.stat().st_mtime > DEBUG_MAX_AGE_SECONDS:
            f.unlink()


def show_state(state: str, request: str = "", reply: str = "") -> None:
    """Tell the mirror display what Speculum is doing. Never stops the loop."""
    try:
        httpx.post(
            VOICE_STATE_URL,
            json={"state": state, "request": request, "reply": reply},
            timeout=2.0,
        ).raise_for_status()
    except httpx.HTTPError:
        pass


def say(mouth: Mouth, text: str, request: str = "") -> None:
    """Show the text, then speak it."""
    print(f"Speculum: {text}", flush=True)
    log_to_web("assistant", text)
    audio = mouth.synthesize(text)
    show_state("speaking", request, text)
    play_wav(audio)
    show_state("idle", request, text)
    time.sleep(ECHO_PAUSE_SECONDS)


def main() -> None:
    timings_path = get_config_dir() / "speculum-timings.jsonl"
    ears = Ears()
    mouth = Mouth()
    history: list[dict[str, str]] = []
    last_reply = ""
    # Load the model and the voice now so the first request doesn't wait.
    list(ask_sentences([{"role": "user", "content": "Say ok."}]))
    mouth.synthesize("Ready.")
    print(f"Listening for 'Speculum' (CPU only, {THREADS} threads, {MODEL}).")
    print("Press Ctrl+C to stop.", flush=True)

    while True:
        try:
            audio = record_request(max_seconds=MAX_RECORD_SECONDS)
        except KeyboardInterrupt:
            print("Stopped.")
            return

        start = time.perf_counter()
        heard = ears.transcribe(audio)
        stt = time.perf_counter() - start
        if not heard or is_echo(heard, last_reply):
            continue

        if DEBUG_AUDIO_DIR:
            print(f"(heard: {heard})", flush=True)
        request = find_wake_word(heard)
        if request is None:
            if DEBUG_AUDIO_DIR:
                save_debug_audio(audio)
            continue
        if not request:
            # Wake word on its own: answer and listen for the request.
            say(mouth, "Yes?")
            last_reply = "Yes?"
            show_state("listening")
            start = time.perf_counter()
            heard = ears.transcribe(record_request(max_seconds=MAX_RECORD_SECONDS))
            request = SENTENCE_END.split(heard, maxsplit=1)[0]
            stt = time.perf_counter() - start
            if not request or is_echo(request, last_reply):
                continue

        print(f"You: {request}", flush=True)
        log_to_web("user", request)
        show_state("thinking", request)

        if STOP_PHRASE.match(request):
            say(mouth, STOP_REPLY, request)
            history.clear()
            last_reply = STOP_REPLY
            continue

        history.append({"role": "user", "content": request})
        start = time.perf_counter()
        web = None
        if needs_web(request):
            show_state("searching", request)
            web = web_context(request)
            show_state("thinking", request)
        first_words = 0.0
        spoken: list[str] = []
        try:
            # Speak each sentence as soon as the model has written it.
            for sentence in ask_sentences(history[-MAX_TURNS:], web=web):
                print(f"Speculum: {sentence}", flush=True)
                audio = mouth.synthesize(sentence)
                if not spoken:
                    first_words = stt + time.perf_counter() - start
                # The text appears on the mirror as the sentence is spoken.
                show_state("speaking", request, " ".join([*spoken, sentence]))
                play_wav(audio)
                spoken.append(sentence)
        except httpx.HTTPError as exc:
            print(f"Could not reach the model: {exc}", flush=True)
        if not spoken:
            history.pop()
            show_state("idle")
            continue

        reply = " ".join(spoken)
        show_state("idle", request, reply)
        log_to_web("assistant", reply)
        history.append({"role": "assistant", "content": reply})
        last_reply = reply
        time.sleep(ECHO_PAUSE_SECONDS)
        with timings_path.open("a") as f:
            f.write(
                json.dumps(
                    {
                        "time": time.time(),
                        "model": MODEL,
                        "threads": THREADS,
                        "stt_s": round(stt, 2),
                        "first_words_s": round(first_words, 2),
                        "reply_done_s": round(stt + time.perf_counter() - start, 2),
                    }
                )
                + "\n"
            )


if __name__ == "__main__":
    main()
