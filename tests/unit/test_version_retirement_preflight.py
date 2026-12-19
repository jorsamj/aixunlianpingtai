"""D1 read-only retirement preflight: matrix and no-side-effect proof."""

import hashlib
import json
from pathlib import Path

import pytest

from platform_core.algorithm_repository import open_algorithm_repository
from platform_core.version_retirement_preflight import (
    EXCLUSIVE,
    SHARED,
    UNKNOWN,
    PreflightDependencies,
    retirement_preflight,
)


def _model_file(tmp_path: Path, name: str) -> str:
    path = tmp_path / name
    path.write_bytes(b"weights-" + name.encode())
    return str(path)


def _version(tmp_path, version_id, number, **overrides):
    row = {
        "id": version_id, "version_name": f"M{number}", "version_no": number,
        "training_status": "SUCCEEDED", "artifact_verified": True, "trainable": True,
        "framework": "ultralytics",
        "stored_path": _model_file(tmp_path, f"{version_id}.pt"),
    }
    row.update(overrides)
    return row


def _seed(tmp_path: Path, versions, current):
    path = tmp_path / "algorithms.json"
    path.write_text(json.dumps([{
        "id": "a", "name": "算法A", "source_type": "LOCAL",
        "current_version_id": current, "versions": versions,
    }]), encoding="utf-8")
    return open_algorithm_repository(path), path


def _deps(repo, *, artifacts=(), references=(), publication=None, project="p", **extra):
    return PreflightDependencies(
        read_algorithm=lambda project_id, algorithm_id: (
            repo.read_one(algorithm_id) if project_id == project else None
        ),
        list_artifacts=lambda _p, _a, _v: list(artifacts),
        active_references=lambda _alg, _ver: list(references),
        read_publication=lambda _p, _a, _v: publication,
        now=lambda: "2026-12-02T00:00:00+00:00",
        # "checked and none" must be distinguishable from "not checked": the
        # defaults below model a full evidence sweep, while a test that omits a
        # probe proves the UNKNOWN/BLOCKED path.
        list_object_references=extra.pop("list_object_references", lambda _art: []),
        list_frozen_task_references=extra.pop("list_frozen_task_references", lambda _p, _v: []),
        list_incomplete_retirements=extra.pop("list_incomplete_retirements", lambda _p, _a: []),
        list_cache_references=extra.pop("list_cache_references", lambda _p, _v: []),
        list_deployment_references=extra.pop("list_deployment_references", lambda _p, _v: []),
        **extra,
    )


def _run(repo, **overrides):
    dep_kwargs = overrides.pop("dep_kwargs", {})
    kwargs = {
        "project_id": "p", "algorithm_id": "a", "action": "rollback",
        "expected_current_version_id": "v5", "target_version_id": "v4",
    }
    kwargs.update(overrides)
    return retirement_preflight(dependencies=_deps(repo, **dep_kwargs), **kwargs)


def _codes(result):
    return {item["code"] for item in result["blockers"]}


def test_v5_to_v4_is_the_only_allowed_rollback(tmp_path):
    repo, _ = _seed(tmp_path, [ _version(tmp_path, f"v{n}", f"{n}.0.0") for n in range(1, 6)], "v5")
    result = _run(repo)
    assert result["preflight_passed"] is True, result["blockers"]
    assert result["execution_enabled"] is False
    assert result["persisted_current_version_id"] == "v5"
    assert result["authoritative_previous_version_id"] == "v4"
    assert result["previous_version_available"] is True
    assert result["rollback_target_is_previous"] is True
    assert result["retirement_version_id"] == "v5"
    assert result["plan_summary"]["will_switch_current_to"] == "v4"
    assert result["external_identity_state"] == "NOT_APPLICABLE"


@pytest.mark.parametrize("target", ["v3", "v2", "v1"])
def test_cross_version_rollback_is_refused(tmp_path, target):
    repo, _ = _seed(tmp_path, [_version(tmp_path, f"v{n}", f"{n}.0.0") for n in range(1, 6)], "v5")
    result = _run(repo, target_version_id=target)
    assert "CROSS_VERSION_ROLLBACK_FORBIDDEN" in _codes(result)
    assert result["preflight_passed"] is False


def test_a_single_version_cannot_roll_back(tmp_path):
    repo, _ = _seed(tmp_path, [_version(tmp_path, "v1", "1.0.0")], "v1")
    result = _run(repo, expected_current_version_id="v1", target_version_id="")
    assert "NO_PREVIOUS_VERSION" in _codes(result)


def test_unusable_previous_version_blocks_instead_of_being_skipped(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version(tmp_path, "v4", "4.0.0", trainable=False, artifact_verified=False),
        _version(tmp_path, "v5", "5.0.0"),
    ], "v5")
    result = _run(repo)
    assert "PREVIOUS_VERSION_UNAVAILABLE" in _codes(result)
    assert result["authoritative_previous_version_id"] == "v4"


def test_missing_local_model_file_blocks_the_rollback(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version(tmp_path, "v4", "4.0.0", stored_path=str(tmp_path / "absent.pt")),
        _version(tmp_path, "v5", "5.0.0"),
    ], "v5")
    result = _run(repo)
    assert "PREVIOUS_VERSION_UNAVAILABLE" in _codes(result)
    detail = [item for item in result["blockers"] if item["code"] == "PREVIOUS_VERSION_UNAVAILABLE"][0]
    assert detail["detail"] == "LOCAL_MODEL_FILE_MISSING"


def test_external_previous_must_prove_digest_and_size(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version(tmp_path, "v4", "4.0.0", model_origin="external_import",
                 source_type="EXTERNAL_IMPORT", pretrained_ready=True, pretrained_security_status="VERIFIED", pretrained_eligible=True,
                 pretrained_sha256="a" * 64, pretrained_size_bytes=999,
                 stored_path=_model_file(tmp_path, "ext.pt")),
        _version(tmp_path, "v5", "5.0.0"),
    ], "v5")
    result = _run(repo)
    detail = [item for item in result["blockers"] if item["code"] == "PREVIOUS_VERSION_UNAVAILABLE"][0]
    assert detail["detail"] == "EXTERNAL_PT_SIZE_MISMATCH"


def test_non_contiguous_numbers_follow_the_authoritative_order(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version(tmp_path, "v2", "2.0.0"), _version(tmp_path, "v7", "7.0.0"),
        _version(tmp_path, "v9", "9.0.0"),
    ], "v9")
    result = _run(repo, expected_current_version_id="v9", target_version_id="v7")
    assert result["authoritative_previous_version_id"] == "v7"
    assert result["preflight_passed"] is True


def test_duplicate_business_version_numbers_fail_closed(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version(tmp_path, "v4a", "4.0.0"), _version(tmp_path, "v4b", "4.0"),
        _version(tmp_path, "v5", "5.0.0"),
    ], "v5")
    result = _run(repo)
    assert "VERSION_NUMBER_DUPLICATE" in _codes(result)


def test_missing_business_version_number_fails_closed(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version(tmp_path, "v4", ""), _version(tmp_path, "v5", "5.0.0"),
    ], "v5")
    result = _run(repo)
    assert "VERSION_NUMBER_INVALID" in _codes(result)


def test_partial_numeric_prefix_is_not_authoritative(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version(tmp_path, "v4", "4.0.0-beta"), _version(tmp_path, "v5", "5.0.0"),
    ], "v5")
    result = _run(repo)
    assert "VERSION_NUMBER_INVALID" in _codes(result)


def test_same_number_different_timestamp_is_still_a_duplicate(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version(tmp_path, "v4a", "4.0.0", created_at="2026-01-01T00:00:00"),
        _version(tmp_path, "v4b", "4.0.0", created_at="2026-06-01T00:00:00"),
        _version(tmp_path, "v5", "5.0.0"),
    ], "v5")
    result = _run(repo)
    assert "VERSION_NUMBER_DUPLICATE" in _codes(result)


def test_confirmed_mode_requires_request_identity(tmp_path):
    repo, _ = _seed(tmp_path, [_version(tmp_path, "v4", "4.0.0"), _version(tmp_path, "v5", "5.0.0")], "v5")
    result = _run(repo, expected_current_version_id="", target_version_id="")
    assert "REQUEST_IDENTITY_INCOMPLETE" in _codes(result)
    assert result["preflight_passed"] is False


def test_discovery_mode_reports_without_authorizing(tmp_path):
    repo, _ = _seed(tmp_path, [_version(tmp_path, "v4", "4.0.0"), _version(tmp_path, "v5", "5.0.0")], "v5")
    result = _run(repo, mode="discovery", expected_current_version_id="", target_version_id="")
    assert result["execution_enabled"] is False
    assert result["authoritative_previous_version_id"] == "v4"


def test_null_persisted_pointer_is_not_replaced_by_the_inferred_one(tmp_path):
    repo, _ = _seed(tmp_path, [_version(tmp_path, "v4", "4.0.0"), _version(tmp_path, "v5", "5.0.0")], None)
    result = _run(repo, expected_current_version_id="")
    assert "PERSISTED_CURRENT_MISSING" in _codes(result)
    assert result["inferred_current_version_id"] == "v5"
    assert result["inferred_current_is_not_cas_evidence"] is True
    assert result["preflight_passed"] is False


def test_stale_expected_current_is_refused(tmp_path):
    repo, _ = _seed(tmp_path, [_version(tmp_path, "v4", "4.0.0"), _version(tmp_path, "v5", "5.0.0")], "v5")
    result = _run(repo, expected_current_version_id="v4")
    assert "EXPECTED_CURRENT_MISMATCH" in _codes(result)


def test_delete_historical_version(tmp_path):
    repo, _ = _seed(tmp_path, [_version(tmp_path, f"v{n}", f"{n}.0.0") for n in range(1, 6)], "v5")
    result = _run(repo, action="delete_version", retirement_version_id="v3",
                  target_version_id="", expected_current_version_id="v5")
    assert result["retirement_version_id"] == "v3"
    assert result["execution_enabled"] is False


def test_current_version_cannot_be_deleted_directly(tmp_path):
    repo, _ = _seed(tmp_path, [_version(tmp_path, "v4", "4.0.0"), _version(tmp_path, "v5", "5.0.0")], "v5")
    result = _run(repo, action="delete_version", retirement_version_id="v5",
                  target_version_id="", expected_current_version_id="v5")
    assert "CURRENT_VERSION_DELETE_FORBIDDEN" in _codes(result)


def test_delete_requires_an_explicit_retirement_identity(tmp_path):
    repo, _ = _seed(tmp_path, [_version(tmp_path, "v4", "4.0.0"), _version(tmp_path, "v5", "5.0.0")], "v5")
    result = _run(repo, action="delete_version", retirement_version_id="",
                  target_version_id="", expected_current_version_id="v5")
    assert "REQUEST_IDENTITY_INCOMPLETE" in _codes(result)


def test_active_training_reference_blocks(tmp_path):
    repo, _ = _seed(tmp_path, [_version(tmp_path, "v4", "4.0.0"), _version(tmp_path, "v5", "5.0.0")], "v5")
    result = _run(repo, dep_kwargs={"references": [{"reason": "TRAINING", "id": "task-1"}]})
    assert "VERSION_IN_USE" in _codes(result)


def test_frozen_task_reference_blocks(tmp_path):
    repo, _ = _seed(tmp_path, [_version(tmp_path, "v4", "4.0.0"), _version(tmp_path, "v5", "5.0.0")], "v5")
    result = _run(repo, dep_kwargs={
        "list_frozen_task_references": lambda _p, _v: [{"id": "task-frozen"}],
    })
    assert "VERSION_FROZEN_BY_TASK" in _codes(result)


def test_incomplete_retirement_blocks_a_second_rollback(tmp_path):
    repo, _ = _seed(tmp_path, [_version(tmp_path, "v4", "4.0.0"), _version(tmp_path, "v5", "5.0.0")], "v5")
    result = _run(repo, dep_kwargs={
        "list_incomplete_retirements": lambda _p, _a: [{"operation_id": "op-1", "stage": "PREPARED"}],
    })
    assert "RETIREMENT_ALREADY_IN_PROGRESS" in _codes(result)


def test_object_reference_states_are_classified(tmp_path):
    artifact = {"artifact_id": "a1", "storage_source_id": "s1", "bucket": "b1",
                "object_key": "models/onnx", "sha256": "a" * 64}
    repo, _ = _seed(tmp_path, [_version(tmp_path, "v4", "4.0.0"), _version(tmp_path, "v5", "5.0.0")], "v5")
    shared = _run(repo, dep_kwargs={
        "artifacts": [artifact],
        "list_object_references": lambda _art: [
            artifact, {"artifact_id": "a2", "storage_source_id": "s1", "bucket": "b1",
                       "object_key": "models/onnx", "version_id": "other"},
        ],
    })
    assert shared["shared_object_evidence"][0]["state"] == SHARED
    assert shared["plan_summary"]["will_clean_exclusive_objects"] == 0
    exclusive = _run(repo, dep_kwargs={
        "artifacts": [artifact],
        "list_object_references": lambda _art: [artifact],
    })
    assert exclusive["exclusive_object_evidence"][0]["state"] == EXCLUSIVE
    assert exclusive["plan_summary"]["will_clean_exclusive_objects"] == 1


def test_same_object_key_in_another_bucket_is_not_shared(tmp_path):
    artifact = {"artifact_id": "a1", "storage_source_id": "s1", "bucket": "b1",
                "object_key": "models/onnx"}
    other = {"artifact_id": "a2", "storage_source_id": "s1", "bucket": "b2",
             "object_key": "models/onnx"}
    repo, _ = _seed(tmp_path, [_version(tmp_path, "v4", "4.0.0"), _version(tmp_path, "v5", "5.0.0")], "v5")
    result = _run(repo, dep_kwargs={
        "artifacts": [artifact],
        "list_object_references": lambda _art: [artifact, other],
    })
    assert result["exclusive_object_evidence"][0]["state"] == EXCLUSIVE


@pytest.mark.parametrize("change", ["none", "digest", "size", "bucket", "shared", "keep_shared", "unbound_alias"])
def test_isolated_cleanup_inventory_agrees_with_catalog_object_evidence(tmp_path, change):
    artifact = {"artifact_id":"art", "storage_source_id":"s1", "bucket":"fixtures", "object_key":"model.onnx",
                "sha256":"a" * 64, "size_bytes":12}
    item = {**artifact, "identity":"isolated-object", "generation":"g1", "decision":"DELETE_EXCLUSIVE"}
    references = [artifact]
    inventory = {"oss":[item], "download_cache":[], "conversion":[]}
    if change == "digest":
        item["sha256"] = "b" * 64
    elif change == "size":
        item["size_bytes"] += 1
    elif change == "bucket":
        item["bucket"] = "different-bucket"
    elif change in {"shared", "keep_shared", "unbound_alias"}:
        references.append({**artifact, "artifact_id":"surviving-artifact"})
        if change != "shared":
            item["decision"] = "KEEP_SHARED"
        if change == "unbound_alias":
            inventory["oss"].append({**item, "artifact_id":"", "identity":"other-name", "generation":"g2",
                                     "decision":"DELETE_EXCLUSIVE"})
    repo, _ = _seed(tmp_path, [_version(tmp_path, "v4", "4.0.0"), _version(tmp_path, "v5", "5.0.0")], "v5")
    result = _run(repo, dep_kwargs={
        "artifacts":[artifact], "list_object_references":lambda _:references,
        "isolated_cleanup_inventory":lambda *_:inventory,
    })
    if change in {"none", "keep_shared"}:
        assert result["preflight_passed"], result["blockers"]
        assert len(result["isolated_cleanup_inventory"]) == 1
    else:
        assert "CLEANUP_INVENTORY_UNAVAILABLE" in _codes(result)
        assert not result["preflight_passed"] and "isolated_cleanup_inventory" not in result


@pytest.mark.parametrize("scenario", [
    "local-across-domains", "local-across-generations", "oss-source-alias", "distinct-oss-generations",
])
def test_isolated_preflight_binds_one_decision_per_physical_asset(tmp_path, scenario):
    item = {"identity":"shared-physical-asset", "generation":"g1", "sha256":"a" * 64,
            "size_bytes":12, "decision":"KEEP_HISTORY"}
    other = {**item, "decision":"DELETE_EXCLUSIVE"}
    inventory = {"oss":[], "download_cache":[], "conversion":[]}
    if scenario == "local-across-domains":
        inventory["download_cache"].append(item)
        inventory["conversion"].append(other)
    elif scenario == "local-across-generations":
        inventory["conversion"].extend((item, {**other, "generation":"g2"}))
    else:
        address = {"storage_source_id":"s1", "bucket":"bucket", "object_key":"output.rknn"}
        inventory["oss"].append({**item, **address})
        if scenario == "oss-source-alias":
            inventory["oss"].append({**other, **address, "storage_source_id":"s2"})
        else:
            inventory["oss"].append({**other, **address, "generation":"g2"})

    repo, _ = _seed(tmp_path, [_version(tmp_path, "v4", "4.0.0"), _version(tmp_path, "v5", "5.0.0")], "v5")
    result = _run(repo, dep_kwargs={"isolated_cleanup_inventory":lambda *_:inventory})
    if scenario == "distinct-oss-generations":
        assert result["preflight_passed"], result["blockers"]
        assert len(result["isolated_cleanup_inventory"]) == 2
    else:
        assert not result["preflight_passed"] and "isolated_cleanup_inventory" not in result
        assert any(row["code"] == "CLEANUP_INVENTORY_UNAVAILABLE"
                   and "RETIREMENT_ASSET_IDENTITY_DUPLICATE" in row["detail"] for row in result["blockers"])


def test_object_reference_probe_failure_is_unknown(tmp_path):
    artifact = {"artifact_id": "a1", "storage_source_id": "s1", "bucket": "b1",
                "object_key": "models/onnx"}
    repo, _ = _seed(tmp_path, [_version(tmp_path, "v4", "4.0.0"), _version(tmp_path, "v5", "5.0.0")], "v5")

    def boom(_artifact):
        raise RuntimeError("artifact index down")

    result = _run(repo, dep_kwargs={"artifacts": [artifact], "list_object_references": boom})
    assert result["unknown_object_evidence"][0]["state"] == UNKNOWN
    assert "OBJECT_REFERENCE_UNKNOWN" in _codes(result)
    assert result["preflight_passed"] is False


def test_artifact_without_object_identity_is_unknown(tmp_path):
    repo, _ = _seed(tmp_path, [_version(tmp_path, "v4", "4.0.0"), _version(tmp_path, "v5", "5.0.0")], "v5")
    result = _run(repo, dep_kwargs={
        "artifacts": [{"artifact_id": "a1", "object_key": "", "storage_source_id": ""}],
        "list_object_references": lambda _art: [],
    })
    assert "ARTIFACT_OWNERSHIP_UNPROVEN" in _codes(result)


def test_shared_artifact_evidence_never_schedules_objects_for_deletion(tmp_path):
    repo, _ = _seed(tmp_path, [_version(tmp_path, "v4", "4.0.0"), _version(tmp_path, "v5", "5.0.0")], "v5")
    result = _run(repo, dep_kwargs={
        "artifacts": [{"artifact_id": "a1", "storage_source_id": "s1", "bucket": "b1",
                       "object_key": "shared/x"}],
        "list_object_references": lambda _art: [
            {"artifact_id": "other", "storage_source_id": "s1", "bucket": "b1", "object_key": "shared/x"},
        ],
    })
    assert "will_delete_objects" not in result["plan_summary"]


def test_remote_identity_missing_blocks_an_external_retirement(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version(tmp_path, "v4", "4.0.0"),
        _version(tmp_path, "v5", "5.0.0", source_type="EXTERNAL"),
    ], "v5")
    result = _run(repo, dep_kwargs={"publication": {}})
    assert "REMOTE_IDENTITY_MISSING" in _codes(result)
    assert result["external_identity_state"] == "MISSING"


def test_remote_identity_conflict_blocks(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version(tmp_path, "v4", "4.0.0"),
        _version(tmp_path, "v5", "5.0.0", source_type="EXTERNAL", external_version_id="9001"),
    ], "v5")
    result = _run(repo, dep_kwargs={"publication": {"external_algo_version_id": "9002"}})
    assert "REMOTE_IDENTITY_CONFLICT" in _codes(result)
    assert result["external_identity_state"] == "CONFLICT"


def test_remote_identity_confirmed(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version(tmp_path, "v4", "4.0.0"),
        _version(tmp_path, "v5", "5.0.0", source_type="EXTERNAL", external_version_id="9001",
                 external_weights=[{"weight_id": "w1", "external_version_id": "9001"}]),
    ], "v5")
    result = _run(repo, dep_kwargs={"publication": {"external_algo_version_id": "9001"}})
    assert result["external_identity_state"] == "CONFIRMED"
    assert result["external_weight_ids"] == ["w1"]


def test_weight_ownership_conflict_blocks(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version(tmp_path, "v4", "4.0.0"),
        _version(tmp_path, "v5", "5.0.0", source_type="EXTERNAL", external_version_id="9001",
                 external_weights=[{"weight_id": "w9", "external_version_id": "9002"}]),
    ], "v5")
    result = _run(repo, dep_kwargs={"publication": {"external_algo_version_id": "9001"}})
    assert "REMOTE_WEIGHT_OWNERSHIP_CONFLICT" in _codes(result)


def test_project_isolation_hides_the_algorithm(tmp_path):
    repo, _ = _seed(tmp_path, [_version(tmp_path, "v4", "4.0.0"), _version(tmp_path, "v5", "5.0.0")], "v5")
    result = retirement_preflight(
        project_id="other", algorithm_id="a", action="rollback",
        expected_current_version_id="v5", target_version_id="v4", dependencies=_deps(repo),
    )
    assert _codes(result) == {"ALGORITHM_NOT_FOUND"}


def test_a_missing_probe_is_blocked_not_absent(tmp_path):
    repo, _ = _seed(tmp_path, [_version(tmp_path, "v4", "4.0.0"), _version(tmp_path, "v5", "5.0.0")], "v5")
    result = _run(repo, dep_kwargs={"list_frozen_task_references": None})
    assert "FROZEN_REFERENCE_UNAVAILABLE" in _codes(result)
    assert result["preflight_passed"] is False


def test_missing_optional_evidence_is_unknown_not_absent(tmp_path):
    repo, _ = _seed(tmp_path, [_version(tmp_path, "v4", "4.0.0"), _version(tmp_path, "v5", "5.0.0")], "v5")
    result = _run(repo, dep_kwargs={
        "artifacts": [{"artifact_id": "a1", "storage_source_id": "s1", "bucket": "b1",
                       "object_key": "k"}],
        "list_object_references": None,
    })
    assert result["unknown_object_evidence"]
    assert result["preflight_passed"] is False


def test_preflight_never_writes_any_file(tmp_path):
    repo, path = _seed(tmp_path, [_version(tmp_path, "v4", "4.0.0"), _version(tmp_path, "v5", "5.0.0")], "v5")
    before_bytes = path.read_bytes()
    before_hash = hashlib.sha256(before_bytes).hexdigest()
    before_rows = json.dumps(repo.read_one("a"), sort_keys=True, default=str)
    result = _run(repo)
    assert result["preflight_passed"] is True, result["blockers"]
    assert json.dumps(repo.read_one("a"), sort_keys=True, default=str) == before_rows
    assert path.read_bytes() == before_bytes
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before_hash
    assert not [item for item in tmp_path.iterdir() if "retire" in item.name.lower()]


def test_preflight_never_grants_execution(tmp_path):
    repo, _ = _seed(tmp_path, [_version(tmp_path, "v4", "4.0.0"), _version(tmp_path, "v5", "5.0.0")], "v5")
    result = _run(repo)
    assert result["execution_enabled"] is False
    assert result["http_409_protection"] is True
    assert result["http_409"]["protection"] == "active"
    assert "retirement_operation_id" not in result

def test_external_import_record_is_a_trusted_source_without_a_publication(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version(tmp_path, "v4", "4.0.0"),
        _version(tmp_path, "v5", "5.0.0", source_type="EXTERNAL", external_version_id="9001",
                 external_weights=[{"weight_id": "w1", "external_version_id": "9001"}]),
    ], "v5")
    result = _run(repo, dep_kwargs={"publication": {}})
    assert result["external_identity_state"] == "CONFIRMED"
    assert result["plan_summary"]["external_identity_source"] == "import_record"


def test_incomplete_weight_snapshot_blocks(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version(tmp_path, "v4", "4.0.0"),
        _version(tmp_path, "v5", "5.0.0", source_type="EXTERNAL", external_version_id="9001",
                 external_weights_status="UNKNOWN",
                 external_weights=[{"weight_id": "w1", "external_version_id": "9001"}]),
    ], "v5")
    result = _run(repo, dep_kwargs={"publication": {}})
    assert "REMOTE_WEIGHTS_INCOMPLETE" in _codes(result)


def test_weight_without_owner_blocks(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version(tmp_path, "v4", "4.0.0"),
        _version(tmp_path, "v5", "5.0.0", source_type="EXTERNAL", external_version_id="9001",
                 external_weights=[{"weight_id": "w1", "external_version_id": ""}]),
    ], "v5")
    result = _run(repo, dep_kwargs={"publication": {}})
    assert "REMOTE_WEIGHT_OWNERSHIP_UNPROVEN" in _codes(result)


def test_external_pt_missing_path_is_unavailable(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version(tmp_path, "v4", "4.0.0", model_origin="external_import",
                 source_type="EXTERNAL_IMPORT", pretrained_ready=True, pretrained_security_status="VERIFIED", pretrained_eligible=True,
                 pretrained_sha256="a" * 64, pretrained_size_bytes=4, stored_path=""),
        _version(tmp_path, "v5", "5.0.0"),
    ], "v5")
    result = _run(repo)
    detail = [item for item in result["blockers"] if item["code"] == "PREVIOUS_VERSION_UNAVAILABLE"][0]
    assert detail["detail"] == "EXTERNAL_PT_FILE_MISSING"


def test_external_pt_invalid_digest_is_unavailable(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version(tmp_path, "v4", "4.0.0", model_origin="external_import",
                 source_type="EXTERNAL_IMPORT", pretrained_ready=True, pretrained_security_status="VERIFIED", pretrained_eligible=True,
                 pretrained_sha256="not-a-digest", pretrained_size_bytes=4,
                 stored_path=_model_file(tmp_path, "ext.pt")),
        _version(tmp_path, "v5", "5.0.0"),
    ], "v5")
    result = _run(repo)
    detail = [item for item in result["blockers"] if item["code"] == "PREVIOUS_VERSION_UNAVAILABLE"][0]
    assert detail["detail"] in {
        "EXTERNAL_PT_EVIDENCE_INCOMPLETE", "EXTERNAL_PT_SECURITY_UNVERIFIED",
    }


def test_external_pt_digest_mismatch_blocks(tmp_path):
    path = tmp_path / "ext.pt"
    path.write_bytes(b"different-bytes")
    repo, _ = _seed(tmp_path, [
        _version(tmp_path, "v4", "4.0.0", model_origin="external_import",
                 source_type="EXTERNAL_IMPORT", pretrained_ready=True, pretrained_security_status="VERIFIED", pretrained_eligible=True,
                 pretrained_sha256="a" * 64, pretrained_size_bytes=len(b"different-bytes"),
                 stored_path=str(path)),
        _version(tmp_path, "v5", "5.0.0"),
    ], "v5")
    result = _run(repo)
    detail = [item for item in result["blockers"] if item["code"] == "PREVIOUS_VERSION_UNAVAILABLE"][0]
    assert detail["detail"] == "EXTERNAL_PT_DIGEST_MISMATCH"


def test_external_pt_ready_flag_alone_is_not_enough(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version(tmp_path, "v4", "4.0.0", model_origin="external_import",
                 source_type="EXTERNAL_IMPORT", pretrained_ready=True, pretrained_security_status="VERIFIED", pretrained_eligible=True,
                 pretrained_sha256="", pretrained_size_bytes=0, stored_path=""),
        _version(tmp_path, "v5", "5.0.0"),
    ], "v5")
    result = _run(repo)
    detail = [item for item in result["blockers"] if item["code"] == "PREVIOUS_VERSION_UNAVAILABLE"][0]
    assert detail["detail"] in {
        "EXTERNAL_PT_EVIDENCE_INCOMPLETE", "EXTERNAL_PT_SECURITY_UNVERIFIED",
    }


def test_index_display_number_never_fills_a_business_number(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version(tmp_path, "v4", "", version_no_source="index"),
        _version(tmp_path, "v5", "5.0.0"),
    ], "v5")
    result = _run(repo)
    assert "VERSION_NUMBER_INVALID" in _codes(result)


def test_local_and_external_numbers_that_disagree_are_ambiguous(tmp_path):
    repo, _ = _seed(tmp_path, [
        _version(tmp_path, "v4", "4.0.0", external_version_no="4.1.0"),
        _version(tmp_path, "v5", "5.0.0"),
    ], "v5")
    result = _run(repo)
    assert "VERSION_NUMBER_AMBIGUOUS" in _codes(result)


def test_discovery_mode_never_passes(tmp_path):
    repo, _ = _seed(tmp_path, [_version(tmp_path, "v4", "4.0.0"), _version(tmp_path, "v5", "5.0.0")], "v5")
    result = _run(repo, mode="discovery", expected_current_version_id="", target_version_id="")
    assert result["preflight_passed"] is False
    assert result["discovery_only"] is True


def test_non_string_request_identity_is_invalid(tmp_path):
    repo, _ = _seed(tmp_path, [_version(tmp_path, "v4", "4.0.0"), _version(tmp_path, "v5", "5.0.0")], "v5")
    result = _run(repo, target_version_id=4)
    assert "REQUEST_IDENTITY_INVALID" in _codes(result)
