"""Webcam tool — capture one frame from the local camera and describe it with a vision model."""

from __future__ import annotations

import base64
import os
import subprocess
import tempfile
from typing import Any

import httpx

from openjarvis.core.registry import ToolRegistry
from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import BaseTool, ToolSpec

# Frames to skip so the camera's auto-exposure settles before the capture.
_WARMUP_FRAMES = 15
_DEFAULT_DEVICE = "/dev/video0"
_DEFAULT_MODEL = "gemma4:e4b"
_OLLAMA_URL = "http://127.0.0.1:11434"


@ToolRegistry.register("webcam_look")
class WebcamLookTool(BaseTool):
    """Take one webcam photo and describe what is visible."""

    tool_id = "webcam_look"
    is_local = True

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="webcam_look",
            description=(
                "Take one photo with the computer's webcam and describe what is "
                "visible. Use only when the user asks you to look or see."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "question": {
                        "type": "string",
                        "description": "What to look for or answer about the photo.",
                    },
                },
                "required": [],
            },
            category="perception",
            requires_confirmation=True,
            timeout_seconds=120.0,
            required_capabilities=["camera:capture"],
        )

    def execute(self, **params: Any) -> ToolResult:
        question = params.get("question") or "Describe what you see in this image."
        device = os.environ.get("OPENJARVIS_WEBCAM_DEVICE", _DEFAULT_DEVICE)
        model = os.environ.get("OPENJARVIS_VISION_MODEL", _DEFAULT_MODEL)

        fd, path = tempfile.mkstemp(suffix=".jpg")
        os.close(fd)
        try:
            capture = subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error",
                    "-f", "v4l2", "-video_size", "640x480", "-i", device,
                    "-vf", f"select=gte(n\\,{_WARMUP_FRAMES})",
                    "-frames:v", "1", "-y", path,
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )
            if capture.returncode != 0 or os.path.getsize(path) == 0:
                return ToolResult(
                    tool_name="webcam_look",
                    content=f"Could not capture from {device}: {capture.stderr.strip()}",
                    success=False,
                )
            with open(path, "rb") as handle:
                image_b64 = base64.b64encode(handle.read()).decode("ascii")
        finally:
            # Never keep camera frames on disk.
            os.remove(path)

        try:
            response = httpx.post(
                f"{_OLLAMA_URL}/api/chat",
                json={
                    "model": model,
                    "stream": False,
                    "messages": [
                        {"role": "user", "content": question, "images": [image_b64]},
                    ],
                },
                timeout=120.0,
            )
            response.raise_for_status()
            answer = response.json()["message"]["content"].strip()
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            return ToolResult(
                tool_name="webcam_look",
                content=f"Captured a photo but the vision model failed: {exc}",
                success=False,
            )

        return ToolResult(tool_name="webcam_look", content=answer, success=True)
