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

def test_apply_requires_acknowledgement_and_ready_evidence(tmp_path):
    import pytest

    from platform_core.authority_cutover import apply_u3_admission

    data = _data(tmp_path)
    (data / "projects" / "p1" / "materials.sqlite3").write_bytes(b"")
    with pytest.raises(ValueError, match="ACKNOWLEDGEMENT_REQUIRED"):
        apply_u3_admission(
            data, ["p1"], dsn="postgresql://db/app", operator="ops",
            reason="migration", acknowledge=False, preflight_report={"ready": True},
        )
    with pytest.raises(ValueError, match="PREFLIGHT_NOT_READY"):
        apply_u3_admission(
            data, ["p1"], dsn="postgresql://db/app", operator="ops",
            reason="migration", acknowledge=True, business_report={"ready": True, "checks": {}}, preflight_report={"ready": False},
        )


def test_apply_writes_admission_and_evidence_then_revoke(tmp_path):
    import pytest

    from platform_core.authority_cutover import apply_u3_admission, revoke_u3_admission
    from platform_core.material_repository import material_store_admission

    data = _data(tmp_path)
    project = data / "projects" / "p1"
    (project / "materials.sqlite3").write_bytes(b"")
    result = apply_u3_admission(
        data, ["p1"], dsn="postgresql://db/app", operator="ops",
        reason="migration", acknowledge=True, business_report={"ready": True, "checks": {}},
        preflight_report={"ready": True, "blocked_projects": []},
        revisions={"p1": {"materials": 0, "annotations": 0}},
    )
    assert [row["project_id"] for row in result["admitted"]] == ["p1"]
    record = material_store_admission(project)
    assert record["provider"] == "postgresql"
    assert "postgresql://db/app" not in (project / "material_store_admission.json").read_text(encoding="utf-8")
    assert Path(result["evidence"]).is_file()

    with pytest.raises(ValueError, match="ROLLBACK_ACKNOWLEDGEMENT_REQUIRED"):
        revoke_u3_admission(data, ["p1"], acknowledge=False, reason="rollback", current_revisions={"p1": {"materials": 0}})
    revoked = revoke_u3_admission(
        data, ["p1"], acknowledge=True, reason="rollback",
        current_revisions={"p1": {"materials": 0, "annotations": 0}},
        dsn="postgresql://db/app",
    )
    assert revoked["revoked"] == ["p1"]
    assert material_store_admission(project) is None


def _connection_factory(_dsn):
    from contextlib import contextmanager

    @contextmanager
    def _factory():
        yield object()

    return _factory()


def test_u1_u2_admission_requires_acknowledgement_and_ready_preflight(tmp_path):
    import pytest

    from platform_core.authority_cutover import apply_u1_u2_admission

    data = _data(tmp_path)
    with pytest.raises(ValueError, match="ACKNOWLEDGEMENT_REQUIRED"):
        apply_u1_u2_admission(
            data, ["p1"], dsn="postgresql://db/app", operator="ops", reason="r",
            acknowledge=False, preflight_report={"ready": True},
            admit_u1=lambda *a, **k: {}, admit_u2=lambda *a, **k: {},
            connection_factory=_connection_factory,
        )
    with pytest.raises(ValueError, match="PREFLIGHT_NOT_READY"):
        apply_u1_u2_admission(
            data, ["p1"], dsn="postgresql://db/app", operator="ops", reason="r",
            acknowledge=True, preflight_report={"ready": False},
            admit_u1=lambda *a, **k: {}, admit_u2=lambda *a, **k: {},
            connection_factory=_connection_factory,
        )


def test_u1_u2_admission_switches_storage_before_algorithms_and_records_evidence(tmp_path):
    from platform_core.authority_cutover import apply_u1_u2_admission

    data = _data(tmp_path)
    (data / "projects" / "p1" / "algorithms.sqlite3").write_bytes(b"")
    calls: list[str] = []

    def admit_u2(_connection, _path, *, operator, reason):
        calls.append("U2")
        return {"state": "POSTGRES"}

    def admit_u1(_connection, *, db_path, project_id, operator, reason):
        calls.append(f"U1:{project_id}")
        return {"admitted": True}

    result = apply_u1_u2_admission(
        data, ["p1"], dsn="postgresql://db/app", operator="ops", reason="migration",
        acknowledge=True, preflight_report={"ready": True},
        admit_u1=admit_u1, admit_u2=admit_u2, connection_factory=_connection_factory,
    )
    assert calls == ["U2", "U1:p1"]
    assert result["failures"] == []
    assert Path(result["evidence"]).is_file()


def test_u1_u2_admission_stops_after_a_failed_storage_switch(tmp_path):
    from platform_core.authority_cutover import apply_u1_u2_admission

    data = _data(tmp_path)
    (data / "projects" / "p1" / "algorithms.sqlite3").write_bytes(b"")
    calls: list[str] = []

    def admit_u2(*_args, **_kwargs):
        calls.append("U2")
        raise RuntimeError("storage source is not clean")

    result = apply_u1_u2_admission(
        data, ["p1"], dsn="postgresql://db/app", operator="ops", reason="migration",
        acknowledge=True, preflight_report={"ready": True},
        admit_u1=lambda *a, **k: calls.append("U1"), admit_u2=admit_u2,
        connection_factory=_connection_factory,
    )
    assert calls == ["U2"]
    assert result["failures"][0]["stage"] == "U2"
    assert "storage source is not clean" in result["failures"][0]["error"]

def test_rollback_refuses_to_drop_newer_postgres_writes(tmp_path):
    import pytest

    from platform_core.authority_cutover import (
        apply_u3_admission, latest_admission_baseline, revoke_u3_admission,
    )

    data = _data(tmp_path)
    project = data / "projects" / "p1"
    (project / "materials.sqlite3").write_bytes(b"")
    apply_u3_admission(
        data, ["p1"], dsn="postgresql://db/app", operator="ops", reason="migration",
        acknowledge=True, business_report={'ready': True, 'checks': {}}, preflight_report={"ready": True},
        revisions={"p1": {"materials": 4, "annotations": 2}},
    )
    assert latest_admission_baseline(data, "p1") == {"materials": 4, "annotations": 2}

    with pytest.raises(ValueError, match="WOULD_LOSE_PG_WRITES"):
        revoke_u3_admission(
            data, ["p1"], acknowledge=True, reason="rollback",
            current_revisions={"p1": {"materials": 5, "annotations": 2}},
            dsn="postgresql://db/app",
        )
    assert (project / "material_store_admission.json").is_file()

    with pytest.raises(ValueError, match="LOSS_NOT_PERMITTED"):
        revoke_u3_admission(
            data, ["p1"], acknowledge=True, reason="rollback",
            current_revisions={"p1": {"materials": 5, "annotations": 2}},
            acknowledge_newer_pg_writes=True, dsn="postgresql://db/app",
        )
    assert (project / "material_store_admission.json").is_file()

    # A second admission must not refresh the baseline and hide the new writes.
    with pytest.raises(ValueError, match="ALREADY_ADMITTED"):
        apply_u3_admission(
            data, ["p1"], dsn="postgresql://db/app", operator="ops", reason="retry",
            acknowledge=True, business_report={"ready": True, "checks": {}},
            preflight_report={"ready": True},
            revisions={"p1": {"materials": 5, "annotations": 2}},
        )


def test_rollback_allows_unchanged_revisions(tmp_path):
    from platform_core.authority_cutover import apply_u3_admission, revoke_u3_admission

    data = _data(tmp_path)
    project = data / "projects" / "p1"
    (project / "materials.sqlite3").write_bytes(b"")
    apply_u3_admission(
        data, ["p1"], dsn="postgresql://db/app", operator="ops", reason="migration",
        acknowledge=True, business_report={'ready': True, 'checks': {}}, preflight_report={"ready": True},
        revisions={"p1": {"materials": 4}},
    )
    revoked = revoke_u3_admission(
        data, ["p1"], acknowledge=True, reason="rollback",
        current_revisions={"p1": {"materials": 4}}, dsn="postgresql://db/app",
    )
    assert revoked["revoked"] == ["p1"]

def test_apply_is_blocked_until_every_business_provider_exists(tmp_path):
    import pytest

    from platform_core.authority_cutover import apply_u3_admission

    data = _data(tmp_path)
    (data / "projects" / "p1" / "materials.sqlite3").write_bytes(b"")
    with pytest.raises(ValueError, match="BUSINESS_CAPABILITY_NOT_READY"):
        apply_u3_admission(
            data, ["p1"], dsn="postgresql://db/app", operator="ops", reason="migration",
            acknowledge=True, preflight_report={"ready": True},
            business_report={"ready": False, "checks": {"picker_authority": {"ok": False}}},
        )


def test_rollback_refuses_unverified_or_missing_revision_evidence(tmp_path):
    import pytest

    from platform_core.authority_cutover import apply_u3_admission, revoke_u3_admission

    data = _data(tmp_path)
    project = data / "projects" / "p1"
    (project / "materials.sqlite3").write_bytes(b"")
    apply_u3_admission(
        data, ["p1"], dsn="postgresql://db/app", operator="ops", reason="migration",
        acknowledge=True, preflight_report={"ready": True},
        business_report={"ready": True, "checks": {}},
        revisions={"p1": {"materials": 2}},
    )
    with pytest.raises(ValueError, match="REVISIONS_UNVERIFIED"):
        revoke_u3_admission(data, ["p1"], acknowledge=True, reason="rollback",
                            dsn="postgresql://db/app")
    with pytest.raises(ValueError, match="REVISIONS_UNVERIFIED"):
        revoke_u3_admission(
            data, ["p1"], acknowledge=True, reason="rollback",
            current_revisions={"p1": {}}, dsn="postgresql://db/app",
        )


def test_rollback_refuses_a_missing_baseline(tmp_path):
    import pytest

    from platform_core.authority_cutover import apply_u3_admission, revoke_u3_admission

    data = _data(tmp_path)
    (data / "projects" / "p1" / "materials.sqlite3").write_bytes(b"")
    apply_u3_admission(
        data, ["p1"], dsn="postgresql://db/app", operator="ops", reason="migration",
        acknowledge=True, preflight_report={"ready": True},
        business_report={"ready": True, "checks": {}},
    )
    with pytest.raises(ValueError, match="BASELINE_UNVERIFIED"):
        revoke_u3_admission(
            data, ["p1"], acknowledge=True, reason="rollback",
            current_revisions={"p1": {"materials": 0}}, dsn="postgresql://db/app",
        )


def test_business_capability_report_is_ready_after_picker_takeover():
    from platform_core.authority_cutover import business_capability_report

    report = business_capability_report()
    assert report["ready"] is True, report
    assert report["checks"]["picker_authority"]["ok"] is True
    assert report["checks"]["picker_authority"]["missing"] == []

    assert report["checks"]["material_owner"]["ok"] is True
    assert report["checks"]["dataset_membership"]["ok"] is True
    assert report["checks"]["gt_owner"]["ok"] is True
    assert report["checks"]["negative_pool_owner"]["ok"] is True

def test_newer_pg_writes_flags_missing_regressed_and_unrecorded_stores():
    from platform_core.authority_cutover import newer_pg_writes

    baseline = {"materials": 4, "annotations": 2}
    assert newer_pg_writes(baseline, {"materials": 4, "annotations": 2}) == []
    assert newer_pg_writes(baseline, {"materials": 4}) == ["<missing:annotations>"]
    assert newer_pg_writes(baseline, {"materials": 3, "annotations": 2}) == ["<regressed:materials>"]
    assert newer_pg_writes(baseline, {"materials": 4, "annotations": 2, "pool": 1}) == ["<unrecorded:pool>"]
    assert newer_pg_writes(baseline, {"materials": 5, "annotations": 2}) == ["materials"]


def test_rollback_refuses_corrupt_newer_evidence(tmp_path):
    import pytest

    from platform_core.authority_cutover import apply_u3_admission, revoke_u3_admission

    data = _data(tmp_path)
    (data / "projects" / "p1" / "materials.sqlite3").write_bytes(b"")
    apply_u3_admission(
        data, ["p1"], dsn="postgresql://db/app", operator="ops", reason="migration",
        acknowledge=True, preflight_report={"ready": True},
        business_report={"ready": True, "checks": {}},
        revisions={"p1": {"materials": 4}},
    )
    evidence_dir = data / "migration_center" / "cutover_evidence"
    (evidence_dir / "u3_admission_99991231T235959999999Z.json").write_text("{broken", encoding="utf-8")
    with pytest.raises(ValueError, match="EVIDENCE_CORRUPT"):
        revoke_u3_admission(
            data, ["p1"], acknowledge=True, reason="rollback",
            current_revisions={"p1": {"materials": 4}}, dsn="postgresql://db/app",
        )


def test_rollback_refuses_a_different_target_database(tmp_path):
    import pytest

    from platform_core.authority_cutover import apply_u3_admission, revoke_u3_admission

    data = _data(tmp_path)
    (data / "projects" / "p1" / "materials.sqlite3").write_bytes(b"")
    apply_u3_admission(
        data, ["p1"], dsn="postgresql://db/app", operator="ops", reason="migration",
        acknowledge=True, preflight_report={"ready": True},
        business_report={"ready": True, "checks": {}},
        revisions={"p1": {"materials": 4}},
    )
    with pytest.raises(ValueError, match="DATABASE_IDENTITY_MISMATCH"):
        revoke_u3_admission(
            data, ["p1"], acknowledge=True, reason="rollback",
            current_revisions={"p1": {"materials": 4}}, dsn="postgresql://db/other",
        )
