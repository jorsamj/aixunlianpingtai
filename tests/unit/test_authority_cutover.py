from __future__ import annotations

import json
from pathlib import Path

from platform_core.authority_cutover import discover_projects, preflight


def _data(tmp_path: Path) -> Path:
    data = tmp_path / "data"
    for project in ("p1", "p2"):
        root = data / "projects" / project
        root.mkdir(parents=True)
        (root / "meta.json").write_text("{}", encoding="utf-8")
    storage = data / "storage"
    storage.mkdir(parents=True)
    (storage / "storage_sources.sqlite3").write_bytes(b"")
    return data


def _fakes(u1_ok=True, u3_ok=True, storage_state="SQLITE"):
    def evaluate_u1(_connection, *, db_path, project_id):
        return {
            "verdict": "OK",
            "conditions": [{"code": "TARGET_CONTENT_MATCHES_SOURCE", "ok": u1_ok}],
        }

    def status_u2(_path):
        return {"state": storage_state}

    def matches_u3(_connection, _project_dir, _project_id):
        return u3_ok

    return evaluate_u1, status_u2, matches_u3


def test_preflight_is_ready_only_when_every_authority_matches(tmp_path):
    data = _data(tmp_path)
    for project in ("p1", "p2"):
        (data / "projects" / project / "algorithms.sqlite3").write_bytes(b"")
        (data / "projects" / project / "materials.sqlite3").write_bytes(b"")
    report = preflight(data, object(), ["p1", "p2"], **_fakes_dict())
    assert report["ready"] is True
    assert report["blocked_projects"] == []
    assert report["storage_source"]["ok"] is True
    assert report["projects"]["p1"]["u1_algorithm"]["ok"] is True


def test_preflight_blocks_on_u1_mismatch(tmp_path):
    data = _data(tmp_path)
    (data / "projects" / "p1" / "algorithms.sqlite3").write_bytes(b"")
    report = preflight(data, object(), ["p1"], **_fakes_dict(u1_ok=False))
    assert report["ready"] is False
    assert report["blocked_projects"] == ["p1"]
    assert report["projects"]["p1"]["u1_algorithm"]["failed_conditions"] == [
        "TARGET_CONTENT_MATCHES_SOURCE"
    ]


def test_preflight_blocks_on_u3_mismatch_and_switched_storage(tmp_path):
    data = _data(tmp_path)
    (data / "projects" / "p1" / "materials.sqlite3").write_bytes(b"")
    report = preflight(data, object(), ["p1"], **_fakes_dict(u3_ok=False))
    assert report["ready"] is False
    assert report["projects"]["p1"]["u3_material_gt"]["ok"] is False

    report = preflight(data, object(), ["p1"], **_fakes_dict(storage_state="POSTGRES"))
    assert report["ready"] is False
    assert report["storage_source"]["state"] == "POSTGRES"


def test_missing_project_directory_is_blocked(tmp_path):
    data = _data(tmp_path)
    report = preflight(data, object(), ["absent"], **_fakes_dict())
    assert report["ready"] is False
    assert report["projects"]["absent"]["error"]


def test_cli_refuses_without_a_postgres_dsn(tmp_path, monkeypatch, capsys):
    from platform_core.authority_cutover import main

    monkeypatch.delenv("MC_AUTHORITY_POSTGRES_DSN", raising=False)
    code = main(["--data-dir", str(_data(tmp_path))])
    assert code == 2
    assert json.loads(capsys.readouterr().out)["ready"] is False


def test_discover_projects_lists_only_project_directories(tmp_path):
    data = _data(tmp_path)
    assert discover_projects(data) == ["p1", "p2"]


def _fakes_dict(u1_ok=True, u3_ok=True, storage_state="SQLITE"):
    evaluate, status, matches = _fakes(u1_ok=u1_ok, u3_ok=u3_ok, storage_state=storage_state)
    return {"evaluate_u1": evaluate, "status_u2": status, "matches_u3": matches}
