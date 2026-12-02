"""D1 read-only retirement preflight: matrix and no-side-effect proof."""

import hashlib
import json
from pathlib import Path

import pytest

from platform_core.algorithm_repository import open_algorithm_repository
from platform_core.version_retirement_preflight import PreflightDependencies, retirement_preflight


def _version(version_id, number, **overrides):
    row = {
        "id": version_id, "version_name": f"M{number}", "version_no": f"{number}.0.0",
        "training_status": "SUCCEEDED", "artifact_verified": True, "trainable": True,
        "framework": "ultralytics", "stored_path": "/tmp/model.pt",
    }
    row.update(overrides)
    return row


def _seed(tmp_path: Path, versions, current):
    path = tmp_path / "algorithms.json"
    path.write_text(json.dumps([{
        "id": "a", "name": "算法A", "source_type": "LOCAL",
        "current_version_id": current, "versions": versions,
    }]), encoding="utf-8")
    repo = open_algorithm_repository(path)
    return repo, path


def _deps(repo, *, artifacts=(), references=(), publication=None, project="p"):
    return PreflightDependencies(
        read_algorithm=lambda project_id, algorithm_id: (
            repo.read_one(algorithm_id) if project_id == project else None
        ),
        list_artifacts=lambda _p, _a, _v: list(artifacts),
        active_references=lambda _alg, _ver: list(references),
        read_publication=lambda _p, _a, _v: publication,
        now=lambda: "2026-12-02T00:00:00+00:00",
    )


def _run(repo, **overrides):
    dep_kwargs = overrides.pop('dep_kwargs', {})
    kwargs = {
        "project_id": "p", "algorithm_id": "a", "action": "rollback",
        "expected_current_version_id": "v5", "target_version_id": "v4",
    }
    kwargs.update(overrides)
    return retirement_preflight(dependencies=_deps(repo, **dep_kwargs), **kwargs)


def _codes(result):
    return {item["code"] for item in result["blockers"]}


def test_v5_to_v4_is_the_only_allowed_rollback(tmp_path):
    repo, _ = _seed(tmp_path, [_version(f"v{n}", n) for n in range(1, 6)], "v5")
    result = _run(repo)
    assert result["preflight_passed"] is True
    assert result["execution_enabled"] is False
    assert result["persisted_current_version_id"] == "v5"
    assert result["authoritative_previous_version_id"] == "v4"
    assert result["rollback_target_is_previous"] is True
    assert result["retirement_version_id"] == "v5"
    assert result["plan_summary"]["will_switch_current_to"] == "v4"
    assert {row["id"] for row in repo.read_one("a")["versions"]} == {"v1", "v2", "v3", "v4", "v5"}


@pytest.mark.parametrize("target", ["v3", "v2", "v1"])
def test_cross_version_rollback_is_refused(tmp_path, target):
    repo, _ = _seed(tmp_path, [_version(f"v{n}", n) for n in range(1, 6)], "v5")
    result = _run(repo, target_version_id=target)
    assert "CROSS_VERSION_ROLLBACK_FORBIDDEN" in _codes(result)
    assert result["preflight_passed"] is False


def test_a_single_version_cannot_roll_back(tmp_path):
    repo, _ = _seed(tmp_path, [_version("v1", 1)], "v1")
    result = _run(repo, expected_current_version_id="v1", target_version_id="")
    assert "NO_PREVIOUS_VERSION" in _codes(result)


def test_unusable_previous_version_blocks_instead_of_being_skipped(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version("v4", 4, trainable=False, artifact_verified=False),
        _version("v5", 5),
    ], "v5")
    result = _run(repo)
    assert "PREVIOUS_VERSION_UNAVAILABLE" in _codes(result)
    assert result["authoritative_previous_version_id"] == "v4"


def test_external_previous_must_prove_its_security_evidence(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version("v4", 4, model_origin="external_import", source_type="EXTERNAL_IMPORT",
                 pretrained_ready=False),
        _version("v5", 5),
    ], "v5")
    result = _run(repo)
    assert "PREVIOUS_VERSION_UNAVAILABLE" in _codes(result)


def test_non_contiguous_numbers_follow_the_authoritative_order(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version("v2", 2), _version("v7", 7), _version("v9", 9),
    ], "v9")
    result = _run(repo, expected_current_version_id="v9", target_version_id="v7")
    assert result["authoritative_previous_version_id"] == "v7"
    assert result["preflight_passed"] is True


def test_ambiguous_order_fails_closed(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version("v4", 4), _version("v4b", 4), _version("v5", 5),
    ], "v5")
    result = _run(repo)
    assert "VERSION_ORDER_UNKNOWN" in _codes(result)


def test_null_persisted_pointer_is_not_replaced_by_the_inferred_one(tmp_path):
    repo, _ = _seed(tmp_path, [_version("v4", 4), _version("v5", 5)], None)
    result = _run(repo, expected_current_version_id="")
    assert "PERSISTED_CURRENT_MISSING" in _codes(result)
    assert result["inferred_current_version_id"] == "v5"
    assert result["inferred_current_is_not_cas_evidence"] is True
    assert result["preflight_passed"] is False


def test_stale_expected_current_is_refused(tmp_path):
    repo, _ = _seed(tmp_path, [_version("v4", 4), _version("v5", 5)], "v5")
    result = _run(repo, expected_current_version_id="v4")
    assert "EXPECTED_CURRENT_MISMATCH" in _codes(result)


def test_delete_historical_version(tmp_path):
    repo, _ = _seed(tmp_path, [_version(f"v{n}", n) for n in range(1, 6)], "v5")
    result = _run(repo, action="delete_version", retirement_version_id="v3",
                  target_version_id="")
    assert result["retirement_version_id"] == "v3"
    assert result["execution_enabled"] is False


def test_current_version_cannot_be_deleted_directly(tmp_path):
    repo, _ = _seed(tmp_path, [_version("v4", 4), _version("v5", 5)], "v5")
    result = _run(repo, action="delete_version", retirement_version_id="v5",
                  target_version_id="")
    assert "CURRENT_VERSION_DELETE_FORBIDDEN" in _codes(result)


def test_active_training_reference_blocks(tmp_path):
    repo, _ = _seed(tmp_path, [_version("v4", 4), _version("v5", 5)], "v5")
    result = _run(repo, dep_kwargs={"references": [{"reason": "TRAINING", "id": "task-1"}]})
    assert "VERSION_IN_USE" in _codes(result)


def test_active_conversion_reference_blocks(tmp_path):
    repo, _ = _seed(tmp_path, [_version("v4", 4), _version("v5", 5)], "v5")
    result = _run(repo, dep_kwargs={"references": [{"reason": "MODEL_CONVERSION", "id": "job-1"}]})
    assert "VERSION_IN_USE" in _codes(result)


def test_shared_objects_are_reported_and_never_scheduled_for_deletion(tmp_path):
    repo, _ = _seed(tmp_path, [_version("v4", 4), _version("v5", 5)], "v5")
    artifacts = [{"artifact_id": "a1", "object_key": "shared/onnx", "storage_source_id": "s1"}]
    result = _run(repo, dep_kwargs={"artifacts": artifacts})
    assert result["artifact_ids"] == ["a1"]
    assert result["object_keys"] == ["shared/onnx"]
    assert result["shared_object_evidence"]
    assert "will_delete_objects" not in result["plan_summary"]


def test_unknown_artifact_ownership_fails_closed(tmp_path):
    repo, _ = _seed(tmp_path, [_version("v4", 4), _version("v5", 5)], "v5")
    artifacts = [{"artifact_id": "a1", "object_key": "", "storage_source_id": ""}]
    result = _run(repo, dep_kwargs={"artifacts": artifacts})
    assert "ARTIFACT_OWNERSHIP_UNPROVEN" in _codes(result)


def test_reference_probe_failure_is_not_treated_as_no_reference(tmp_path):
    repo, _ = _seed(tmp_path, [_version("v4", 4), _version("v5", 5)], "v5")

    def boom(_alg, _ver):
        raise RuntimeError("task store unavailable")

    deps = PreflightDependencies(
        read_algorithm=lambda _p, _a: repo.read_one("a"),
        list_artifacts=lambda _p, _a, _v: [],
        active_references=boom,
        read_publication=lambda _p, _a, _v: None,
        now=lambda: "2026-12-02T00:00:00+00:00",
    )
    result = retirement_preflight(
        project_id="p", algorithm_id="a", action="rollback",
        expected_current_version_id="v5", target_version_id="v4", dependencies=deps,
    )
    assert "REFERENCE_EVIDENCE_UNAVAILABLE" in _codes(result)
    assert result["evidence_complete"] is False
    assert result["preflight_passed"] is False


def test_remote_identity_missing_blocks_an_external_retirement(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version("v4", 4),
        _version("v5", 5, source_type="EXTERNAL", external_version_id="9001"),
    ], "v5")
    result = _run(repo, dep_kwargs={"publication": {}})
    assert "REMOTE_IDENTITY_MISSING" in _codes(result)


def test_project_isolation_hides_the_algorithm(tmp_path):
    repo, _ = _seed(tmp_path, [_version("v4", 4), _version("v5", 5)], "v5")
    result = retirement_preflight(
        project_id="other", algorithm_id="a", action="rollback",
        expected_current_version_id="v5", target_version_id="v4", dependencies=_deps(repo),
    )
    assert _codes(result) == {"ALGORITHM_NOT_FOUND"}


def test_preflight_never_writes_any_file(tmp_path):
    repo, path = _seed(tmp_path, [_version("v4", 4), _version("v5", 5)], "v5")
    before_bytes = path.read_bytes()
    before_hash = hashlib.sha256(before_bytes).hexdigest()
    before_rows = json.dumps(repo.read_one("a"), sort_keys=True, default=str)
    result = _run(repo)
    assert result["preflight_passed"] is True
    # Business data is untouched and no retirement artifact is created. (The SQL
    # store may maintain its own WAL sidecars; those are not preflight writes.)
    assert json.dumps(repo.read_one("a"), sort_keys=True, default=str) == before_rows
    assert path.read_bytes() == before_bytes
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before_hash
    assert not [item for item in tmp_path.iterdir() if "retire" in item.name.lower()]


def test_preflight_never_grants_execution(tmp_path):
    repo, _ = _seed(tmp_path, [_version("v4", 4), _version("v5", 5)], "v5")
    result = _run(repo)
    assert result["execution_enabled"] is False
    assert result["http_409_protection"] is True
    assert result["http_409"]["protection"] == "active"
    assert "retirement_operation_id" not in result
