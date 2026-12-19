"""'No end frame' must keep the end keyframe out of the model request.

POST /generate-transition-candidates with ``noEndFrame: true`` has to call the
client's start-image path with one image, and ``generate_video_transition``
(start plus end image) must not run. With ``noEndFrame: false`` it is the
reverse. A fake client records which call the route made and which images it
was given, so no provider is called and nothing is spent.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[str, ...]]] = []

    def _write(self, output_path: str) -> str:
        Path(output_path).write_bytes(b"fake-mp4")
        return output_path

    def generate_video_from_image(self, image_path, prompt, output_path, **_kw):
        self.calls.append(("from_image", (image_path,)))
        return self._write(output_path)

    def generate_video_transition(self, start_frame_path, end_frame_path, prompt, output_path, **_kw):
        self.calls.append(("transition", (start_frame_path, end_frame_path)))
        return self._write(output_path)

    def generate_video_from_text(self, prompt, output_path, **_kw):
        self.calls.append(("from_text", ()))
        return self._write(output_path)


@pytest.fixture()
def sc_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    from scenecraft.vcs.bootstrap import init_root

    init_root(tmp_path, org_name="test-org", admin_username="alice")
    sc = tmp_path / ".scenecraft"
    monkeypatch.setenv("SCENECRAFT_ROOT", str(sc))
    return sc


@pytest.fixture()
def project_dir(tmp_path: Path) -> Path:
    from scenecraft.db import add_keyframe, add_transition, get_db

    p = tmp_path / "work" / "P1"
    p.mkdir(parents=True)
    get_db(p)
    add_keyframe(p, {"id": "kf_a", "timestamp": "0:00", "prompt": ""})
    add_keyframe(p, {"id": "kf_b", "timestamp": "0:08", "prompt": ""})
    add_transition(
        p,
        {"id": "tr_1", "from": "kf_a", "to": "kf_b", "duration_seconds": 8.0,
         "slots": 1, "action": "dolly out"},
    )
    sel = p / "selected_keyframes"
    sel.mkdir()
    (sel / "kf_a.png").write_bytes(b"png")
    (sel / "kf_b.png").write_bytes(b"png")
    return p


@pytest.fixture()
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeClient:
    import scenecraft.render.video_models as vm

    client = FakeClient()
    monkeypatch.setattr(vm, "pick_video_model", lambda *a, **k: "omni/test-model")
    monkeypatch.setattr(vm, "make_video_client", lambda model_id: client)
    return client


@pytest.fixture()
def http(sc_root: Path, project_dir: Path) -> tuple[TestClient, dict[str, str]]:
    from scenecraft.api.app import create_app
    from scenecraft.vcs.auth import generate_token

    app = create_app(work_dir=project_dir.parent)
    headers = {"Authorization": f"Bearer {generate_token(sc_root, username='alice')}"}
    return TestClient(app), headers


def _generate(http, project_dir: Path, **body) -> None:
    client, headers = http
    res = client.post(
        "/api/projects/P1/generate-transition-candidates",
        headers=headers,
        json={"transitionId": "tr_1", "count": 1, "duration": 4, **body},
    )
    assert res.status_code == 200, res.text
    from scenecraft.db import get_tr_candidates

    for _ in range(100):  # the job runs on a background thread
        if get_tr_candidates(project_dir, "tr_1", 0):
            return
        time.sleep(0.1)
    pytest.fail("job never recorded a candidate")


def test_no_end_frame_sends_only_the_start_image(http, project_dir, fake) -> None:
    _generate(http, project_dir, noEndFrame=True)

    assert [c[0] for c in fake.calls] == ["from_image"]
    (_, images), = fake.calls
    assert images == (str(project_dir / "selected_keyframes" / "kf_a.png"),)


def test_end_frame_on_sends_start_and_end_images(http, project_dir, fake) -> None:
    _generate(http, project_dir, noEndFrame=False)

    assert [c[0] for c in fake.calls] == ["transition"]
    (_, images), = fake.calls
    assert images == (
        str(project_dir / "selected_keyframes" / "kf_a.png"),
        str(project_dir / "selected_keyframes" / "kf_b.png"),
    )
