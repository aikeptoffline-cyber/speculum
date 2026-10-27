"""Voice conversation log: the voice assistant writes here and the web chat reads it.

Each message gets a sequence number. The web chat asks for everything after the
last number it has shown, so new voice messages appear as they are spoken.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Literal

import httpx
from fastapi import APIRouter
from pydantic import BaseModel, Field

from openjarvis.core.paths import get_config_dir

router = APIRouter()
_LOCK = threading.Lock()
_MAX_CONTENT = 8000


def _log_path() -> Path:
    return get_config_dir() / "voice-log.jsonl"


def _read_all() -> list[dict]:
    path = _log_path()
    if not path.exists():
        return []
    entries: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return entries


class VoiceMessageIn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=_MAX_CONTENT)


@router.post("/v1/voice/log")
def append_voice_message(body: VoiceMessageIn) -> dict:
    with _LOCK:
        entry = {
            "seq": len(_read_all()) + 1,
            "role": body.role,
            "content": body.content,
            "timestamp": time.time(),
        }
        path = _log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry) + "\n")
    return entry


@router.get("/v1/voice/log")
def read_voice_messages(after: int = 0) -> dict:
    return {"messages": [entry for entry in _read_all() if entry["seq"] > after]}


# What the voice assistant is doing right now, for the mirror display. Kept in
# memory only: it describes the current moment, not history.
class VoiceStateIn(BaseModel):
    state: Literal["idle", "listening", "searching", "thinking", "speaking"]
    request: str = Field(default="", max_length=_MAX_CONTENT)
    reply: str = Field(default="", max_length=_MAX_CONTENT)


_state: dict = {"state": "idle", "request": "", "reply": "", "updated": 0.0}


@router.post("/v1/voice/state")
def set_voice_state(body: VoiceStateIn) -> dict:
    global _state
    _state = {**body.model_dump(), "updated": time.time()}
    return _state


@router.get("/v1/voice/state")
def get_voice_state() -> dict:
    return _state


@router.get("/v1/speculum/weather")
def get_weather() -> dict:
    """Weather for the mirror display; empty when no location is set."""
    from openjarvis.speculum.weather import current_weather

    try:
        return {"weather": current_weather()}
    except (httpx.HTTPError, KeyError, ValueError):
        return {"weather": None}
