"""Video models SceneCraft can call on this box, and which one a request uses.

A model id has the form ``provider/model``:

- ``omni/gemini-omni-1.2-flash``  Gemini Omni on AI Studio (the default)
- ``veo/<vertex model id>``       Veo on Vertex AI, listed only when the
                                  Vertex backend is configured
- ``runway/<model>``              Runway, listed only when RUNWAY_API_KEY is set

Veo is not offered through AI Studio: Google shut it down there on
2026-10-22, so a request for it would fail.
"""

from __future__ import annotations

import os

from scenecraft.render.omni_video import DEFAULT_OMNI_MODEL, PRICE_PER_SECOND_USD

DEFAULT_VIDEO_MODEL = f"omni/{DEFAULT_OMNI_MODEL}"


class UnknownVideoModel(ValueError):
    """The requested model is not callable on this box."""


def _omni_entry() -> dict:
    return {
        "id": DEFAULT_VIDEO_MODEL,
        "provider": "omni",
        "label": "Gemini Omni 1.2 Flash",
        "pricePerSecondUsd": dict(PRICE_PER_SECOND_USD),
        "priceNote": "$0.023-0.07/s",
        "audio": True,
    }


def available_video_models(env=None) -> list[dict]:
    """Models the engine can call now, with the default first."""
    env = os.environ if env is None else env
    models: list[dict] = []
    if env.get("GOOGLE_API_KEY"):
        models.append(_omni_entry())
    backend = (env.get("SCENECRAFT_GOOGLE_BACKEND") or "").strip().lower()
    if backend == "vertex" and env.get("GOOGLE_CLOUD_PROJECT"):
        models.append({
            "id": "veo/veo-3.1-generate-001", "provider": "veo",
            "label": "Veo 3.1 (Vertex)", "pricePerSecondUsd": None,
            "priceNote": None, "audio": True,
        })
    if env.get("RUNWAY_API_KEY"):
        models.append({
            "id": "runway/veo3.1_fast", "provider": "runway",
            "label": "Veo 3.1 Fast (Runway)", "pricePerSecondUsd": None,
            "priceNote": None, "audio": False,
        })
    return models


def default_video_model(env=None) -> str | None:
    models = available_video_models(env)
    for m in models:
        if m["id"] == DEFAULT_VIDEO_MODEL:
            return m["id"]
    return models[0]["id"] if models else None


def pick_video_model(requested: str | None, project_setting: str | None = None, env=None) -> str:
    """Resolve the model for one generation.

    Order: the request, then a project setting that names a listed model,
    then the default. A requested model that is not listed raises
    ``UnknownVideoModel`` so the user sees an error, not a silent swap.
    """
    listed = {m["id"] for m in available_video_models(env)}
    if requested:
        if requested not in listed:
            raise UnknownVideoModel(
                f"Video model {requested!r} is not available on this server. "
                f"Available: {', '.join(sorted(listed)) or 'none'}."
            )
        return requested
    if project_setting and project_setting in listed:
        return project_setting
    default = default_video_model(env)
    if not default:
        raise UnknownVideoModel("No video model is configured on this server (set GOOGLE_API_KEY).")
    return default


def make_video_client(model_id: str):
    """Build the client for a resolved model id."""
    provider, _, model = model_id.partition("/")
    if provider == "omni":
        from scenecraft.render.omni_video import OmniVideoClient
        return OmniVideoClient(model=model)
    if provider == "runway":
        from scenecraft.render.google_video import RunwayVideoClient
        return RunwayVideoClient(model=model or "veo3.1_fast")
    if provider == "veo":
        from scenecraft.render.google_video import GoogleVideoClient
        return GoogleVideoClient(vertex=True)
    raise UnknownVideoModel(f"Unknown video provider in {model_id!r}")
