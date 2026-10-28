"""Benchmark the Speculum voice pipeline without a microphone.

Synthesizes spoken requests with Kokoro, then times each stage on the CPU:
speech to text, the local model, and speech out, speaking sentence by sentence.

Usage:
    python -m openjarvis.speculum.bench [model ...]
"""

from __future__ import annotations

import json
import statistics
import sys
import time

import httpx

from openjarvis.core.paths import get_config_dir
from openjarvis.speculum.engine import (
    OLLAMA_URL,
    THREADS,
    Ears,
    Mouth,
    ask_sentences,
    find_wake_word,
)

REQUESTS = [
    "Speculum, what is the capital of Brazil?",
    "Speculum, give me one tip for a job interview outfit.",
    "Speculum, how many minutes are in a day?",
    "Speculum, what should I wear on a rainy day?",
]
# Only models whose licenses allow shipping (Apache-2.0); see the project notes.
DEFAULT_MODELS = ["qwen3.5:2b", "qwen3.5:4B", "gemma4:e4b"]


def median(values: list[float]) -> float:
    return round(statistics.median(values), 2)


def main() -> None:
    models = sys.argv[1:] or DEFAULT_MODELS
    out_dir = get_config_dir() / "speculum-bench"
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"CPU only, {THREADS} threads")

    mouth = Mouth()
    ears = Ears()
    audio: list[bytes] = []
    for i, text in enumerate(REQUESTS):
        path = out_dir / f"request-{i}.wav"
        if not path.exists():
            path.write_bytes(mouth.synthesize(text))
        audio.append(path.read_bytes())

    stt_times, heard = [], []
    for wav in audio:
        start = time.perf_counter()
        heard.append(ears.transcribe(wav))
        stt_times.append(time.perf_counter() - start)
    wake_hits = sum(1 for text in heard if find_wake_word(text) is not None)
    print(f"Speech to text: median {median(stt_times)} s, wake word {wake_hits}/{len(heard)}")
    for text in heard:
        print(f"  heard: {text}")

    results = []
    for model in models:
        load_start = time.perf_counter()
        try:
            list(ask_sentences([{"role": "user", "content": "Say ok."}], model=model))
        except Exception as exc:  # a missing model should not stop the run
            print(f"{model}: failed to load ({exc})")
            continue
        load = time.perf_counter() - load_start

        # "First words" is when the first sentence has been written and
        # synthesized, the moment Speculum starts talking.
        first_words, total, replies = [], [], []
        for text, stt in zip(heard, stt_times):
            request = find_wake_word(text) or text
            start = time.perf_counter()
            sentences = ask_sentences([{"role": "user", "content": request}], model=model)
            spoken = [next(sentences, "")]
            mouth.synthesize(spoken[0])
            first_words.append(stt + time.perf_counter() - start)
            for sentence in sentences:
                mouth.synthesize(sentence)
                spoken.append(sentence)
            total.append(stt + time.perf_counter() - start)
            replies.append(" ".join(spoken))

        # Unload before the next model so they don't fill RAM together.
        httpx.post(OLLAMA_URL, json={"model": model, "messages": [], "keep_alive": 0})

        row = {
            "model": model,
            "load_s": round(load, 1),
            "first_words_s": median(first_words),
            "all_spoken_s": median(total),
            "replies": replies,
        }
        results.append(row)
        print(
            f"{model}: load {row['load_s']} s, starts speaking after "
            f"{row['first_words_s']} s, whole reply synthesized after "
            f"{row['all_spoken_s']} s"
        )
        for reply in replies:
            print(f"  reply: {reply}")

    report = {
        "threads": THREADS,
        "stt_median_s": median(stt_times),
        "wake_word_hits": f"{wake_hits}/{len(heard)}",
        "models": results,
    }
    (out_dir / "results.json").write_text(json.dumps(report, indent=2))
    print(f"Saved {out_dir / 'results.json'}")


if __name__ == "__main__":
    main()
