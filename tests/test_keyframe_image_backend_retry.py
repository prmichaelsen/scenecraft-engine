"""Prompt-only keyframes: Replicate default backend and bounded retries.

- the image backend defaults to replicate/nano-banana-2; an explicit
  image_backend (for example "google" for Imagen) is kept
- a failing generation ends the job with a visible error after a small
  number of attempts instead of retrying every 60 seconds forever
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scenecraft.api.utils import DEFAULT_IMAGE_BACKEND, _get_image_backend, run_bounded


def test_run_bounded_stops_and_names_the_error():
    calls = []
    sleeps = []

    def boom():
        calls.append(1)
        raise ValueError("403 PERMISSION_DENIED")

    with pytest.raises(RuntimeError) as ei:
        run_bounded(boom, attempts=3, delay_s=5, sleep=sleeps.append)
    assert len(calls) == 3
    assert sleeps == [5, 10]
    assert "after 3 attempts" in str(ei.value)
    assert "403 PERMISSION_DENIED" in str(ei.value)


def test_run_bounded_returns_on_a_later_success():
    state = {"n": 0}

    def flaky():
        state["n"] += 1
        if state["n"] < 2:
            raise ValueError("transient")
        return "ok"

    retries = []
    assert run_bounded(flaky, attempts=3, delay_s=0, sleep=lambda s: None,
                       on_retry=lambda n, e: retries.append(n)) == "ok"
    assert retries == [1]


def test_image_backend_defaults_to_replicate_and_keeps_explicit(tmp_path: Path):
    from scenecraft.db import close_db, get_db, set_meta

    pdir = tmp_path / "P"
    pdir.mkdir()
    get_db(pdir)
    assert _get_image_backend(pdir) == DEFAULT_IMAGE_BACKEND == "replicate/nano-banana-2"
    set_meta(pdir, "image_backend", "google")
    assert _get_image_backend(pdir) == "google"
    close_db(pdir)


def test_freeform_failure_fails_the_job_after_bounded_attempts(tmp_path: Path, monkeypatch):
    from scenecraft.api.app import create_app
    from scenecraft.db import add_keyframe, close_db, get_db
    from scenecraft.ws_server import job_manager
    import scenecraft.render.google_video as gv
    import scenecraft.api.utils as utils

    root = tmp_path / "work"
    pdir = root / "P1"
    pdir.mkdir(parents=True)
    get_db(pdir)
    add_keyframe(pdir, {"id": "kf_001", "timestamp": "0:00", "section": "", "source": "",
                        "prompt": "a paper boat", "selected": None, "candidates": [], "context": None})

    attempts = []

    class FailingClient:
        def generate_image(self, *a, **kw):
            attempts.append(kw.get("image_backend"))
            raise RuntimeError("provider says no")

    monkeypatch.setattr(gv, "make_google_client", lambda *a, **k: FailingClient())
    monkeypatch.setattr(utils, "KEYFRAME_RETRY_DELAY_S", 0)
    monkeypatch.setattr("time.sleep", lambda s: None)

    app = create_app(work_dir=root, testing=False)
    client = TestClient(app, raise_server_exceptions=False)
    r = client.post("/api/projects/P1/generate-keyframe-candidates",
                    json={"keyframeId": "kf_001", "count": 1, "freeform": True})
    assert r.status_code == 200, r.text
    job_id = r.json()["jobId"]

    job = None
    for _ in range(100):
        job = job_manager.get_job(job_id)
        if job and job.status != "running":
            break
        time.sleep(0.05)
    assert job.status == "failed"
    assert "after 3 attempts" in job.error and "provider says no" in job.error
    assert len(attempts) == 3
    assert attempts[0] == "replicate/nano-banana-2"
    close_db(pdir)
