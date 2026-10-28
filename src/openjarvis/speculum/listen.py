"""Microphone recording that adapts to the room's background noise.

A fixed silence level fails in a room with a TV or a loud microphone: the
background never drops below it, so every recording runs to the time limit.
Here "quiet" is relative to the background level measured just before the
person speaks, and that level keeps updating while nobody is talking.
"""

from __future__ import annotations

import io
import time
import wave
from collections import deque

import numpy as np

SAMPLE_RATE = 16000
CHUNK = 1024  # about 64 ms
# Speech starts when a chunk is this many times louder than the background,
# and ends after END_SECONDS of chunks back near the background level.
START_RATIO = 2.5
END_RATIO = 1.6
MIN_LEVEL = 300  # never treat near-silence as speech
END_SECONDS = 1.0
PRE_ROLL_SECONDS = 0.5  # keep the start of the first word
BACKGROUND_SECONDS = 3.0
# A click, bang or door is shorter than this; skip it instead of transcribing.
MIN_SPEECH_SECONDS = 0.35
# Log the background level now and then, to see how the room changes over a day.
LOG_EVERY_SECONDS = 30 * 60
_last_log = 0.0


def _rms(chunk: bytes) -> float:
    samples = np.frombuffer(chunk, dtype=np.int16).astype(np.float32)
    return float(np.sqrt(np.mean(samples * samples))) if samples.size else 0.0


def record_request(max_seconds: float = 10.0) -> bytes:
    """Wait for speech, record it until it ends, and return WAV bytes."""
    import sounddevice as sd

    global _last_log

    per_second = SAMPLE_RATE / CHUNK
    background: deque[float] = deque(maxlen=int(BACKGROUND_SECONDS * per_second))
    pre_roll: deque[bytes] = deque(maxlen=int(PRE_ROLL_SECONDS * per_second))
    frames: list[bytes] = []
    quiet_chunks = loud_chunks = 0

    with sd.RawInputStream(
        samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=CHUNK
    ) as stream:
        while True:
            raw, _ = stream.read(CHUNK)
            chunk = bytes(raw)
            level = _rms(chunk)
            # The quieter part of the last few seconds is the background.
            floor = float(np.percentile(background, 30)) if background else level

            if not frames:
                if time.time() - _last_log > LOG_EVERY_SECONDS and len(background) == background.maxlen:
                    _last_log = time.time()
                    print(f"(background level {floor:.0f} at {time.strftime('%H:%M')})", flush=True)
                if len(background) > per_second and level > max(MIN_LEVEL, floor * START_RATIO):
                    frames = [*pre_roll, chunk]
                    loud_chunks = 1
                else:
                    background.append(level)
                    pre_roll.append(chunk)
                continue

            frames.append(chunk)
            if level < floor * END_RATIO:
                quiet_chunks += 1
            else:
                quiet_chunks = 0
                loud_chunks += 1
            if len(frames) >= max_seconds * per_second:
                break
            if quiet_chunks >= END_SECONDS * per_second:
                if loud_chunks >= MIN_SPEECH_SECONDS * per_second:
                    break
                # Too short to be speech: drop it and keep listening.
                frames, quiet_chunks, loud_chunks = [], 0, 0

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(b"".join(frames))
    return buf.getvalue()
