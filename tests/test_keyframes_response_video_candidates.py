"""GET /api/projects/{name}/keyframes must hand the editor its video candidates.

The editor's Videos tab (TransitionPanel CandidatesTab) reads
``transition.candidateDetails["slot_0"]`` and ``transition.candidates``. When
the route was ported to FastAPI those keys were renamed and every finished
video clip vanished from the tab ("generating", then "no candidates") even
though the files and tr_candidates rows were there.

This test fails if the response stops carrying finished candidates under the
names the editor reads.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def sc_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    from scenecraft.vcs.bootstrap import init_root

    init_root(tmp_path, org_name="test-org", admin_username="alice")
    sc = tmp_path / ".scenecraft"
    monkeypatch.setenv("SCENECRAFT_ROOT", str(sc))
    return sc


@pytest.fixture()
def work_dir(tmp_path: Path) -> Path:
    wd = tmp_path / "work"
    wd.mkdir(parents=True, exist_ok=True)
    return wd


@pytest.fixture()
def project_dir(work_dir: Path) -> Path:
    from scenecraft.db import get_db

    p = work_dir / "P1"
    p.mkdir(parents=True, exist_ok=True)
    get_db(p)
    return p


@pytest.fixture()
def client(sc_root: Path, work_dir: Path) -> TestClient:
    from scenecraft.api.app import create_app

    return TestClient(create_app(work_dir=work_dir))


@pytest.fixture()
def auth_headers(sc_root: Path) -> dict[str, str]:
    from scenecraft.vcs.auth import generate_token

    return {"Authorization": f"Bearer {generate_token(sc_root, username='alice')}"}


def _seed_transition_with_clips(project_dir: Path, n: int) -> list[str]:
    from scenecraft.db import add_keyframe, add_pool_segment, add_tr_candidate, add_transition

    add_keyframe(project_dir, {"id": "kf_a", "timestamp": "0:00", "prompt": ""})
    add_keyframe(project_dir, {"id": "kf_b", "timestamp": "0:08", "prompt": ""})
    add_transition(
        project_dir,
        {"id": "tr_1", "from": "kf_a", "to": "kf_b", "duration_seconds": 8.0, "slots": 1},
    )
    seg_ids = []
    for i in range(n):
        seg_id = add_pool_segment(
            project_dir,
            kind="generated",
            created_by="test",
            pool_path=f"pool/segments/clip_{i}.mp4",
            duration_seconds=8.0,
        )
        add_tr_candidate(
            project_dir,
            transition_id="tr_1",
            slot=0,
            pool_segment_id=seg_id,
            source="generated",
            added_at=f"2026-12-19T09:17:0{i}+00:00",
        )
        seg_ids.append(seg_id)
    return seg_ids


def test_finished_clips_come_back_under_the_names_the_editor_reads(
    client: TestClient, auth_headers: dict[str, str], project_dir: Path
) -> None:
    seg_ids = _seed_transition_with_clips(project_dir, 4)

    res = client.get("/api/projects/P1/keyframes", headers=auth_headers)
    assert res.status_code == 200
    tr = next(t for t in res.json()["transitions"] if t["id"] == "tr_1")

    details = tr["candidateDetails"]["slot_0"]
    assert [d["id"] for d in details] == seg_ids  # oldest first, none dropped
    assert [d["poolPath"] for d in details] == [
        f"pool/segments/clip_{i}.mp4" for i in range(4)
    ]
    assert tr["candidates"]["slot_0"] == [d["poolPath"] for d in details]


def test_transition_without_clips_has_no_slot_entries(
    client: TestClient, auth_headers: dict[str, str], project_dir: Path
) -> None:
    _seed_transition_with_clips(project_dir, 0)

    res = client.get("/api/projects/P1/keyframes", headers=auth_headers)
    tr = next(t for t in res.json()["transitions"] if t["id"] == "tr_1")
    assert tr["candidateDetails"] == {}
    assert tr["candidates"] == {}
