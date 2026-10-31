"""Speculum voice loop: say "Speculum", then your request.

Runs on the CPU only. Every spoken reply is also shown as text on the mirror
(and in the OpenJarvis web chat) as it is spoken. One failed request never
stops the loop: the error is logged and Speculum goes back to listening.

Usage:
    python -m openjarvis.speculum.voice_loop
"""

from __future__ import annotations

import os
import re
import time
from pathlib import Path

import httpx

from openjarvis.speculum.engine import (
    MODEL,
    SENTENCE_END,
    THREADS,
    Ears,
    Mouth,
    ask_sentences,
    find_wake_word,
)
from openjarvis.speculum.listen import record_request
from openjarvis.speculum.web import needs_web, web_context
from openjarvis.speech.voice_io import play_wav

VOICE_LOG_URL = "http://127.0.0.1:8000/v1/voice/log"
VOICE_STATE_URL = "http://127.0.0.1:8000/v1/voice/state"
# Development only: set to a folder to save recordings where no wake word was
# found, and to log every transcript and timing. Off by default: recordings and
# transcripts can hold other people's conversations. Saved recordings are
# pruned to the last DEBUG_KEEP_FILES and never kept longer than a day.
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
# A minute with no new request ends the conversation, so a later question
# (maybe from someone else) starts fresh.
CONVERSATION_TIMEOUT_SECONDS = 60
# How long to wait between tries while Ollama is still starting at login.
STARTUP_RETRY_SECONDS = 10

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


def _post(url: str, body: dict) -> None:
    """Send to the OpenJarvis server; the loop never waits on or fails for it."""
    try:
        httpx.post(url, json=body, timeout=2.0).raise_for_status()
    except httpx.HTTPError:
        pass


def log_to_web(role: str, content: str) -> None:
    """Show this message in the OpenJarvis web chat."""
    _post(VOICE_LOG_URL, {"role": role, "content": content})


def show_state(state: str, request: str = "", reply: str = "") -> None:
    """Tell the mirror display what Speculum is doing."""
    _post(VOICE_STATE_URL, {"state": state, "request": request, "reply": reply})


def debug(message: str) -> None:
    if DEBUG_AUDIO_DIR:
        print(message, flush=True)


def save_debug_audio(audio: bytes) -> None:
    """Keep a missed recording for wake word tuning, pruning old ones."""
    DEBUG_AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    (DEBUG_AUDIO_DIR / f"miss-{int(time.time())}.wav").write_bytes(audio)
    files = sorted(DEBUG_AUDIO_DIR.glob("miss-*.wav"), key=lambda f: f.stat().st_mtime)
    for i, f in enumerate(files):
        if i < len(files) - DEBUG_KEEP_FILES or time.time() - f.stat().st_mtime > DEBUG_MAX_AGE_SECONDS:
            f.unlink()


def say(mouth: Mouth, text: str, request: str = "") -> None:
    """Show the text, then speak it."""
    print(f"Speculum: {text}", flush=True)
    log_to_web("assistant", text)
    audio = mouth.synthesize(text)
    show_state("speaking", request, text)
    play_wav(audio)
    show_state("idle", request, text)
    time.sleep(ECHO_PAUSE_SECONDS)


class Conversation:
    """The turns so far, and what Speculum said last (to ignore its own echo)."""

    def __init__(self) -> None:
        self.history: list[dict[str, str]] = []
        self.last_reply = ""
        self.last_turn = 0.0

    def add(self, role: str, content: str) -> None:
        if time.monotonic() - self.last_turn > CONVERSATION_TIMEOUT_SECONDS:
            self.history.clear()
        self.history.append({"role": role, "content": content})
        del self.history[:-MAX_TURNS]
        self.last_turn = time.monotonic()


def listen_for_request(ears: Ears, mouth: Mouth, convo: Conversation) -> str | None:
    """Wait for "Speculum ..." and return the request, or None to keep waiting."""
    audio = record_request(max_seconds=MAX_RECORD_SECONDS)
    heard = ears.transcribe(audio)
    if not heard or is_echo(heard, convo.last_reply):
        return None
    debug(f"(heard: {heard})")
    request = find_wake_word(heard)
    if request is None:
        if DEBUG_AUDIO_DIR:
            save_debug_audio(audio)
        return None
    if request:
        return request

    # Wake word on its own: answer and listen for the request.
    say(mouth, "Yes?")
    convo.last_reply = "Yes?"
    show_state("listening")
    heard = ears.transcribe(record_request(max_seconds=MAX_RECORD_SECONDS))
    # People often repeat the wake word: "Speculum, what time is it?"
    request = find_wake_word(heard) or SENTENCE_END.split(heard, maxsplit=1)[0]
    if not request or is_echo(request, convo.last_reply):
        show_state("idle")
        return None
    return request


def answer(request: str, mouth: Mouth, convo: Conversation) -> None:
    print(f"You: {request}", flush=True)
    log_to_web("user", request)

    if STOP_PHRASE.match(request):
        say(mouth, STOP_REPLY, request)
        convo.history.clear()
        convo.last_reply = STOP_REPLY
        return

    start = time.perf_counter()
    web = None
    if needs_web(request):
        show_state("searching", request)
        web = web_context(request)
    show_state("thinking", request)

    convo.add("user", request)
    spoken: list[str] = []
    try:
        # Speak each sentence as soon as the model has written it.
        for sentence in ask_sentences(convo.history, web=web):
            print(f"Speculum: {sentence}", flush=True)
            audio = mouth.synthesize(sentence)
            if not spoken:
                debug(f"(first words after {time.perf_counter() - start:.1f} s)")
            # The text appears on the mirror as the sentence is spoken.
            show_state("speaking", request, " ".join([*spoken, sentence]))
            play_wav(audio)
            spoken.append(sentence)
    finally:
        if spoken:
            reply = " ".join(spoken)
            convo.add("assistant", reply)
            convo.last_reply = reply
            log_to_web("assistant", reply)
            show_state("idle", request, reply)
        else:
            convo.history.pop()
            show_state("idle")
    time.sleep(ECHO_PAUSE_SECONDS)


def warm_up(mouth: Mouth) -> None:
    """Load the model and the voice now, so the first request doesn't wait.

    At login Ollama may still be starting, so keep trying until it answers.
    """
    while True:
        try:
            list(ask_sentences([{"role": "user", "content": "Say ok."}]))
            break
        except (httpx.HTTPError, RuntimeError) as exc:
            print(f"Waiting for Ollama ({exc})", flush=True)
            time.sleep(STARTUP_RETRY_SECONDS)
    mouth.synthesize("Ready.")


def main() -> None:
    ears = Ears()
    mouth = Mouth()
    warm_up(mouth)
    convo = Conversation()
    print(f"Listening for 'Speculum' (CPU only, {THREADS} threads, {MODEL}).", flush=True)

    while True:
        try:
            request = listen_for_request(ears, mouth, convo)
            if request:
                answer(request, mouth, convo)
        except KeyboardInterrupt:
            print("Stopped.", flush=True)
            return
        except Exception as exc:  # one bad turn must never stop the mirror
            print(f"Error, still listening: {exc!r}", flush=True)
            show_state("idle")
            time.sleep(1)


if __name__ == "__main__":
    main()
