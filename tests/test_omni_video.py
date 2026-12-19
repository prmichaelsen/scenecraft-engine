"""Omni video client and video model selection."""

import base64
import io
import json
import urllib.error

import pytest

from scenecraft.render import omni_video, video_models
from scenecraft.render.omni_video import OmniError, OmniVideoClient


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _ok(video: bytes = b"MP4DATA") -> _Resp:
    body = {"status": "completed", "steps": [
        {"type": "user_input"},
        {"type": "model_output", "content": [
            {"type": "video", "mime_type": "video/mp4", "data": base64.b64encode(video).decode()}]},
    ]}
    return _Resp(json.dumps(body).encode())


def _http_error(code: int, text: str = "x") -> urllib.error.HTTPError:
    return urllib.error.HTTPError("u", code, "m", {}, io.BytesIO(text.encode()))


def _client(opener, **kw):
    return OmniVideoClient(api_key="k", opener=opener, sleep=lambda s: None, **kw)


def test_text_to_video_payload_and_file(tmp_path):
    seen = {}

    def opener(req, timeout=None):
        seen["payload"] = json.loads(req.data)
        seen["key"] = req.headers.get("X-goog-api-key")
        return _ok()

    out = tmp_path / "a.mp4"
    _client(opener, resolution="360p").generate_video_from_text("a boat", str(out), duration_seconds=4)
    assert out.read_bytes() == b"MP4DATA"
    assert seen["payload"] == {
        "model": "gemini-omni-1.2-flash", "input": "a boat",
        "response_format": {"type": "video", "resolution": "360p", "duration": "4s"},
    }
    assert seen["key"] == "k"


def test_image_to_video_sends_image_then_text(tmp_path):
    img = tmp_path / "f.png"
    img.write_bytes(b"PNG")
    seen = {}

    def opener(req, timeout=None):
        seen["payload"] = json.loads(req.data)
        return _ok()

    _client(opener).generate_video_from_image(str(img), "push in", str(tmp_path / "o.mp4"), duration_seconds=3)
    parts = seen["payload"]["input"]
    assert parts[0]["type"] == "image" and parts[0]["mime_type"] == "image/png"
    assert base64.b64decode(parts[0]["data"]) == b"PNG"
    assert parts[1] == {"type": "text", "text": "push in"}


def test_transition_sends_both_frames(tmp_path):
    a, b = tmp_path / "a.png", tmp_path / "b.jpg"
    a.write_bytes(b"A")
    b.write_bytes(b"B")
    seen = {}

    def opener(req, timeout=None):
        seen["payload"] = json.loads(req.data)
        return _ok()

    _client(opener).generate_video_transition(str(a), str(b), "morph", str(tmp_path / "o.mp4"), duration_seconds=6)
    parts = seen["payload"]["input"]
    assert [p["type"] for p in parts] == ["image", "image", "text"]
    assert parts[1]["mime_type"] == "image/jpeg"
    assert "last frame" in parts[2]["text"] and "morph" in parts[2]["text"]
    assert seen["payload"]["response_format"]["duration"] == "6s"


def test_duration_is_clamped_to_supported_range():
    assert omni_video.snap_duration(1) == "3s"
    assert omni_video.snap_duration(8) == "8s"
    assert omni_video.snap_duration(60) == "15s"


def test_client_error_is_raised_once_without_retry(tmp_path):
    calls = []

    def opener(req, timeout=None):
        calls.append(1)
        raise _http_error(400, '{"error":{"message":"bad duration"}}')

    with pytest.raises(OmniError, match="HTTP 400"):
        _client(opener).generate_video_from_text("x", str(tmp_path / "o.mp4"))
    assert len(calls) == 1


def test_rate_limit_retries_a_few_times_then_raises(tmp_path):
    calls = []

    def opener(req, timeout=None):
        calls.append(1)
        raise _http_error(429)

    with pytest.raises(OmniError, match="HTTP 429"):
        _client(opener).generate_video_from_text("x", str(tmp_path / "o.mp4"))
    assert len(calls) == 3  # bounded, not forever


def test_transient_error_then_success(tmp_path):
    seq = [_http_error(503), _ok()]

    def opener(req, timeout=None):
        r = seq.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    out = tmp_path / "o.mp4"
    _client(opener).generate_video_from_text("x", str(out))
    assert out.exists()


def test_response_without_video_is_an_error(tmp_path):
    def opener(req, timeout=None):
        return _Resp(json.dumps({"status": "failed", "error": {"message": "blocked"}}).encode())

    with pytest.raises(OmniError, match="no video"):
        _client(opener).generate_video_from_text("x", str(tmp_path / "o.mp4"))
    assert not (tmp_path / "o.mp4").exists()


def test_missing_key_is_an_error(monkeypatch):
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    with pytest.raises(OmniError, match="GOOGLE_API_KEY"):
        OmniVideoClient()


# -- model selection ---------------------------------------------------------

KEY = {"GOOGLE_API_KEY": "k"}


def test_omni_flash_is_the_default_when_key_present():
    assert video_models.default_video_model(KEY) == "omni/gemini-omni-1.2-flash"
    assert video_models.pick_video_model(None, None, KEY) == "omni/gemini-omni-1.2-flash"


def test_project_setting_google_veo_does_not_override_default():
    # "google" is the old project fallback that meant Veo on AI Studio
    assert video_models.pick_video_model(None, "google", KEY) == "omni/gemini-omni-1.2-flash"


def test_request_overrides_default_when_listed():
    env = {**KEY, "RUNWAY_API_KEY": "r"}
    assert video_models.pick_video_model("runway/veo3.1_fast", None, env) == "runway/veo3.1_fast"


def test_unlisted_model_is_refused_not_swapped():
    with pytest.raises(video_models.UnknownVideoModel, match="not available"):
        video_models.pick_video_model("runway/veo3.1_fast", None, KEY)


def test_veo_listed_only_when_vertex_configured():
    ids = lambda env: [m["id"] for m in video_models.available_video_models(env)]
    assert not any(i.startswith("veo/") for i in ids(KEY))
    vertex = {**KEY, "SCENECRAFT_GOOGLE_BACKEND": "vertex", "GOOGLE_CLOUD_PROJECT": "p"}
    assert "veo/veo-3.1-generate-001" in ids(vertex)


def test_no_key_lists_nothing_and_default_errors():
    assert video_models.available_video_models({}) == []
    with pytest.raises(video_models.UnknownVideoModel):
        video_models.pick_video_model(None, None, {})


def test_listed_models_carry_price_per_second():
    (m,) = video_models.available_video_models(KEY)
    assert m["pricePerSecondUsd"] == {"360p": 0.023, "720p": 0.07}
    assert m["priceNote"] == "$0.023-0.07/s"
