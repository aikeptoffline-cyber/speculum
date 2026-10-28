"""Speculum voice pipeline: speech to text, local model, text to speech.

Everything runs on the CPU, limited to SPECULUM_THREADS threads, so the
timings approximate the Intel NUC i3 the product ships on.
"""

from __future__ import annotations

import io
import json
import os
import re
from collections.abc import Iterator
from datetime import datetime
from difflib import SequenceMatcher

import httpx

from openjarvis.speculum.weather import current_weather

THREADS = int(os.environ.get("SPECULUM_THREADS", "4"))
OLLAMA_URL = os.environ.get("SPECULUM_OLLAMA_URL", "http://127.0.0.1:11434/api/chat")
# Apache-2.0 and accurate in the phase 1 benchmark; see speculum.bench.
MODEL = os.environ.get("SPECULUM_MODEL", "qwen3.5:4B")
# "small" handles accents much better than "base" for ~1-3 s more; see bench.
STT_MODEL = os.environ.get("SPECULUM_STT_MODEL", "small")
VOICE = os.environ.get("SPECULUM_VOICE", "af_heart")

SYSTEM_PROMPT = (
    "You are Speculum, a voice assistant built into a smart mirror. Answer "
    "briefly and conversationally, in one or two short plain sentences with "
    "no markdown, since your answers are read aloud. You cannot set alarms, "
    "timers or reminders, or control devices, so never offer to. Answer only "
    "what was asked. Never guess or comment on the user's feelings, mood, "
    "relationships or personal life."
)

WAKE_WORD = "speculum"
# Whisper spells the wake word many ways ("Spuculum", "Spuckulum"), so match by
# similarity. 0.8 accepts those and rejects "spectrum" (0.75) or "speculate" (0.71).
WAKE_SIMILARITY = 0.8
WORD = re.compile(r"[\w']+")
MARKDOWN = re.compile(r"[*#`_>]+")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def find_wake_word(text: str) -> str | None:
    """Return the request after the wake word, or None if it wasn't said.

    The wake word may be one or two transcribed words anywhere in the text,
    since a recording can start with background noise or other speech.
    """
    words = list(WORD.finditer(text))
    for i in range(len(words)):
        for n in (1, 2):
            group = words[i : i + n]
            joined = "".join(w.group().lower() for w in group)
            if SequenceMatcher(None, joined, WAKE_WORD).ratio() >= WAKE_SIMILARITY:
                request = text[group[-1].end() :].lstrip(" ,.!?").strip()
                # Keep only the first sentence: anything after it is usually
                # other people or a TV still talking in the room.
                return SENTENCE_END.split(request, maxsplit=1)[0]
    return None


class Ears:
    """Speech to text with faster-whisper on the CPU."""

    def __init__(self, model_size: str = STT_MODEL) -> None:
        from faster_whisper import WhisperModel

        self.model = WhisperModel(
            model_size, device="cpu", compute_type="int8", cpu_threads=THREADS
        )

    def transcribe(self, wav: bytes, language: str = "en") -> str:
        segments, _ = self.model.transcribe(
            io.BytesIO(wav),
            language=language,
            beam_size=1,
            vad_filter=True,
            # Hotwords bias Whisper toward the wake word without the copying an
            # initial_prompt causes: a prompt of "Speculum, what time is it?"
            # replaced "what's the latest news", and no hint at all heard the
            # user's accent as "Spirited" or "Standing".
            hotwords="Speculum",
        )
        return " ".join(s.text.strip() for s in segments).strip()


class Mouth:
    """Text to speech with Kokoro on the CPU."""

    def __init__(self, voice: str = VOICE) -> None:
        import torch

        from openjarvis.speech.kokoro_tts import KokoroTTSBackend

        torch.set_num_threads(THREADS)
        self.backend = KokoroTTSBackend(device="cpu")
        self.voice = voice

    def synthesize(self, text: str) -> bytes:
        return self.backend.synthesize(MARKDOWN.sub("", text), voice_id=self.voice).audio


def ask_sentences(
    history: list[dict[str, str]], model: str = MODEL, web: str | None = None
) -> Iterator[str]:
    """Ask the local model on the CPU and yield its reply sentence by sentence.

    The model keeps writing while the caller speaks each sentence, so the
    first words come out long before the whole reply is done.
    """
    # The model has no clock or weather feed, so tell it with every request.
    now = datetime.now().strftime("%A, %B %d, %Y, %I:%M %p")
    system = f"{SYSTEM_PROMPT} The current local date and time is {now}."
    weather = current_weather()
    if weather:
        system += (
            f" The weather in {weather['place']} right now is "
            f"{weather['temperature']} degrees {weather['unit']}, {weather['summary']}."
        )
    if web:
        system += (
            " Web search results for the user's request follow. Answer only from "
            "them and name the source briefly. If they don't contain the answer, "
            "say you couldn't find it; never guess. For news, say the top two or "
            "three headlines in a few words each:\n" + web
        )
    messages = [{"role": "system", "content": system}, *history]
    payload = {
        "model": model,
        "messages": messages,
        "stream": True,
        "think": False,
        "keep_alive": "30m",
        # A short context keeps memory low; voice turns are small. The token
        # cap stops rambling answers that take long to speak.
        "options": {
            "num_gpu": 0,
            "num_thread": THREADS,
            "num_ctx": 4096,
            "num_predict": 120,
        },
    }
    buffer = ""
    with httpx.stream("POST", OLLAMA_URL, json=payload, timeout=300.0) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line:
                continue
            chunk = json.loads(line)
            if "error" in chunk:
                raise RuntimeError(f"Ollama: {chunk['error']}")
            buffer += chunk.get("message", {}).get("content", "")
            *sentences, buffer = SENTENCE_END.split(buffer)
            for sentence in sentences:
                if sentence.strip():
                    yield sentence.strip()
            if chunk.get("done"):
                break
    if buffer.strip():
        yield buffer.strip()
