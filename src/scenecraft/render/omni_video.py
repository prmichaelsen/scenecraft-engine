"""Gemini Omni video client (AI Studio Interactions API).

Omni models refuse ``generateContent``; they are called through
``POST /v1beta/interactions`` with a ``response_format`` of type ``video``.
The mp4 comes back base64 encoded in the ``model_output`` step.

One call, one attempt for a failure the server reports: an HTTP error, an
empty output or a refusal raises ``OmniError`` right away. Only a 429 or a
5xx is retried, a few times with a short wait, then raised.
"""

from __future__ import annotations

import base64
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_OMNI_MODEL = "gemini-omni-1.2-flash"
INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"

# Video output tokens per second are not needed here; the price page gives USD
# per second of output video (read 2026-12-19).
PRICE_PER_SECOND_USD = {"360p": 0.023, "720p": 0.07}

_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
_RETRY_STATUS = (429, 500, 502, 503, 504)
_MAX_ATTEMPTS = 3


class OmniError(RuntimeError):
    """A generation that ended in an error the user should see."""


def resolution_for(height_hint: int | None = None) -> str:
    """Pick the Omni resolution label; SCENECRAFT_OMNI_RESOLUTION overrides."""
    forced = os.environ.get("SCENECRAFT_OMNI_RESOLUTION")
    if forced:
        return forced
    return "720p"


def snap_duration(seconds: float) -> str:
    """Omni takes whole-second durations such as ``"4s"``; clamp to 3..15."""
    return f"{max(3, min(15, int(round(seconds or 4))))}s"


class OmniVideoClient:
    """Text-to-video and image-to-video through Gemini Omni."""

    def __init__(self, api_key: str | None = None, model: str = DEFAULT_OMNI_MODEL,
                 resolution: str | None = None, opener=None, sleep=time.sleep):
        self.api_key = api_key or os.environ.get("GOOGLE_API_KEY")
        if not self.api_key:
            raise OmniError("GOOGLE_API_KEY is not set; Omni video needs the AI Studio key.")
        self.model = model or DEFAULT_OMNI_MODEL
        self.resolution = resolution or resolution_for()
        self._open = opener or urllib.request.urlopen
        self._sleep = sleep

    # -- request building -------------------------------------------------

    @staticmethod
    def _image_part(path: str) -> dict:
        data = Path(path).read_bytes()
        mime = _MIME.get(Path(path).suffix.lower(), "image/png")
        return {"type": "image", "mime_type": mime, "data": base64.b64encode(data).decode()}

    def build_payload(self, prompt: str, duration_seconds: float,
                      images: list[str] | None = None) -> dict:
        response_format = {
            "type": "video",
            "resolution": self.resolution,
            "duration": snap_duration(duration_seconds),
        }
        if images:
            parts: list[dict] = [self._image_part(p) for p in images]
            parts.append({"type": "text", "text": prompt})
            payload_input: object = parts
        else:
            payload_input = prompt
        return {"model": self.model, "input": payload_input, "response_format": response_format}

    # -- http -------------------------------------------------------------

    def _post(self, payload: dict) -> dict:
        body = json.dumps(payload).encode()
        last = ""
        for attempt in range(_MAX_ATTEMPTS):
            req = urllib.request.Request(
                INTERACTIONS_URL, data=body, method="POST",
                headers={"Content-Type": "application/json", "x-goog-api-key": self.api_key},
            )
            try:
                with self._open(req, timeout=600) as resp:
                    return json.loads(resp.read())
            except urllib.error.HTTPError as e:
                text = e.read().decode(errors="replace") if e.fp else ""
                last = f"HTTP {e.code}: {text[:300]}"
                if e.code in _RETRY_STATUS and attempt < _MAX_ATTEMPTS - 1:
                    self._sleep(2 ** (attempt + 2))
                    continue
                raise OmniError(f"Omni request failed ({last})") from None
            except urllib.error.URLError as e:
                raise OmniError(f"Omni request failed ({e.reason})") from None
        raise OmniError(f"Omni request failed ({last})")

    @staticmethod
    def extract_video(result: dict) -> bytes:
        """Return the mp4 bytes from an interaction result, or raise OmniError."""
        for step in result.get("steps") or []:
            if step.get("type") != "model_output":
                continue
            for part in step.get("content") or []:
                data = part.get("data")
                if data and (part.get("type") == "video" or "video" in (part.get("mime_type") or "")):
                    return base64.b64decode(data)
        status = result.get("status")
        err = result.get("error") or result.get("status_message") or ""
        raise OmniError(f"Omni returned no video (status={status}) {json.dumps(err)[:200]}".strip())

    # -- public api (same shape as GoogleVideoClient) -----------------------

    def _run(self, prompt, output_path, duration_seconds, images, on_status):
        if on_status:
            on_status(f"Submitting to {self.model} ({self.resolution})...")
        result = self._post(self.build_payload(prompt, duration_seconds, images))
        video = self.extract_video(result)
        Path(output_path).write_bytes(video)
        if on_status:
            on_status(f"{self.model} complete")
        return output_path

    def generate_video_from_text(self, prompt: str, output_path: str,
                                 duration_seconds: float = 4, on_status=None, **_kw) -> str:
        return self._run(prompt, output_path, duration_seconds, None, on_status)

    def generate_video_from_image(self, image_path: str, prompt: str, output_path: str,
                                  duration_seconds: float = 4, on_status=None, **_kw) -> str:
        return self._run(prompt, output_path, duration_seconds, [image_path], on_status)

    def generate_video_transition(self, start_frame_path: str, end_frame_path: str,
                                  prompt: str, output_path: str,
                                  duration_seconds: float = 4, on_status=None, **_kw) -> str:
        text = (f"The first image is the first frame and the second image is the last frame. "
                f"{prompt}")
        return self._run(text, output_path, duration_seconds,
                         [start_frame_path, end_frame_path], on_status)
