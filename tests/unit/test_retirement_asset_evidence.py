"""RET-01..RET-04: asset evidence, provider adapter, recovery and guarded admission."""
from __future__ import annotations

import hashlib
import json

from pathlib import Path

import pytest

from platform_core.algorithm_sql_store import AlgorithmSqlStore
from platform_core.errors import PlatformError
from platform_core.external_retirement_adapter import (
    ChangLianRetirementAdapter,
    RetirementRemoteIdentity,
)
from platform_core.version_retirement_admission import (
    AdmissionDisabled,
    AdmissionRequest,
    RetirementAdmissionService,
)
from platform_core.version_retirement_asset_evidence import (
    EXCLUSIVE,
    SHARED,
    UNKNOWN,
    ReferenceIndexEvidence,
    classify_object,
)
from platform_core.version_retirement_deployment_evidence import (
    external_deployment_scope,
    internal_deployment_references,
)
from platform_core.version_retirement_preflight import (
    PreflightDependencies,
    preflight_digest,
    retirement_preflight,
)
from platform_core.version_retirement_service import (
    execute_prepared_retirement,
    prepare_from_confirmed_preflight,
)
from platform_core.version_retirement_store import RetirementStore, utc_now


def _model(tmp_path: Path, name: str) -> str:
    path = tmp_path / name
    path.write_bytes(b"weights-" + name.encode())
    return str(path)


def _version(tmp_path: Path, version_id: str, number: str, **overrides) -> dict:
    row = {
        "id": version_id, "version_name": f"M{number}", "version_no": number,
        "training_status": "SUCCEEDED", "artifact_verified": True, "trainable": True,
        "framework": "ultralytics", "stored_path": _model(tmp_path, f"{version_id}.pt"),
    }
    row.update(overrides)
    return row


def _store(tmp_path: Path) -> AlgorithmSqlStore:
    store = AlgorithmSqlStore(tmp_path / "algorithms.json")
    store.ensure_ready()
    store.replace_all([{
        "id": "a", "name": "算法A", "source_type": "LOCAL", "current_version_id": "v5",
        "versions": [_version(tmp_path, f"v{n}", f"{n}.0.0") for n in range(1, 6)],
    }])
    return store


def _loading_preflight(tmp_path: Path):
    """A rollback preflight whose probes are complete unless a test overrides one."""

    def build(store: AlgorithmSqlStore, **overrides) -> dict:
        deps = PreflightDependencies(
            read_algorithm=lambda project_id, algorithm_id: (
                store.read_one(algorithm_id) if project_id == store.project_id else None
            ),
            list_artifacts=lambda *_: list(overrides.pop("artifacts", [])),
            active_references=lambda *_: [],
            read_publication=lambda *_: None,
            read_algorithm_revision=lambda _, algorithm_id: store.algorithm_revision(algorithm_id),
            read_reservation_watermark=lambda pid, aid: RetirementStore(store.db_path).reservation_watermark(
                project_id=pid, algorithm_id=aid,
            ),
            now=utc_now,
            list_object_references=overrides.pop("list_object_references", lambda *_: []),
            list_frozen_task_references=lambda *_: [],
            list_incomplete_retirements=lambda *_: [],
            list_cache_references=lambda *_: [],
            list_deployment_references=overrides.pop("list_deployment_references", lambda *_: []),
        )
        return retirement_preflight(
            dependencies=deps, project_id=store.project_id, algorithm_id="a",
            action="rollback", expected_current_version_id="v5", target_version_id="v4",
            **overrides,
        )

    return build


# ------------------------------------------------------- RET-01: evidence
def _artifact(**overrides) -> dict:
    row = {
        "artifact_id": "a1", "storage_source_id": "s1", "bucket": "b1",
        "object_key": "models/model.onnx", "sha256": "a" * 64, "size_bytes": 12,
    }
    row.update(overrides)
    return row


def test_an_incomplete_index_never_proves_absence():
    classified = classify_object(
        _artifact(),
        ReferenceIndexEvidence(rows=[], complete=False, scope="catalog", reason="PAGING_INCOMPLETE"),
    )
    assert classified.state == UNKNOWN
    assert classified.reason == "PAGING_INCOMPLETE"


def test_a_complete_index_without_other_references_proves_exclusivity():
    classified = classify_object(
        _artifact(), ReferenceIndexEvidence(rows=[], complete=True, scope="catalog"),
    )
    assert classified.state == EXCLUSIVE
    assert classified.proof_basis == "catalog"


def test_the_same_object_key_elsewhere_is_shared():
    other = _artifact(artifact_id="a2")
    classified = classify_object(
        _artifact(), ReferenceIndexEvidence(rows=[other], complete=True, scope="catalog"),
    )
    assert classified.state == SHARED


def test_another_bucket_is_not_the_same_object():
    other = _artifact(artifact_id="a2", bucket="b2")
    classified = classify_object(
        _artifact(), ReferenceIndexEvidence(rows=[other], complete=True, scope="catalog"),
    )
    assert classified.state == EXCLUSIVE


def test_a_required_generation_that_is_missing_stays_unknown():
    classified = classify_object(
        _artifact(sha256=""),
        ReferenceIndexEvidence(rows=[], complete=True, scope="catalog", require_generation=True),
    )
    assert classified.state == UNKNOWN
    assert classified.reason == "OBJECT_GENERATION_UNVERIFIED"


def test_evidence_scope_reports_a_production_blocked_reference_class(tmp_path):
    store = _store(tmp_path)
    result = _loading_preflight(tmp_path)(store, list_deployment_references=lambda *_: [external_deployment_scope()])
    codes = {row["code"] for row in result["blockers"]}
    assert "DEPLOYMENT_REFERENCE_PRODUCTION_BLOCKED" in codes
    assert result["evidence_scope"]["deployment_references"] == "PRODUCTION_BLOCKED"
    assert result["production_blocked_references"][0]["scope"] == "EDGE_BOARD_DEPLOYMENTS"
    assert result["preflight_passed"] is False


def test_platform_deployment_records_block_the_version(tmp_path):
    deploy_root = tmp_path / "project" / "deploy"
    job_dir = deploy_root / "jobs" / "job-1"
    job_dir.mkdir(parents=True)
    (job_dir / "job.json").write_text(
        '{"id":"job-1","status":"completed","source_meta":{"algorithm_id":"a","version_id":"v5"}}',
        encoding="utf-8",
    )
    records = internal_deployment_references(
        deploy_root, lambda path, _default: json.loads(path.read_text(encoding="utf-8")),
        algorithm_id="a", version_id="v5",
    )
    assert [row["id"] for row in records] == ["job-1"]
    store = _store(tmp_path)
    result = _loading_preflight(tmp_path)(
        store, list_deployment_references=lambda *_: [*records, external_deployment_scope()],
    )
    assert "VERSION_DEPLOYED" in {row["code"] for row in result["blockers"]}


def test_deployment_enumeration_over_the_bound_is_not_absence(tmp_path):
    deploy_root = tmp_path / "project" / "deploy"
    for index in range(3):
        job_dir = deploy_root / "jobs" / f"job-{index}"
        job_dir.mkdir(parents=True)
        (job_dir / "job.json").write_text('{"id":"x"}', encoding="utf-8")
    with pytest.raises(ValueError, match="无法完整枚举"):
        internal_deployment_references(
            deploy_root, lambda path, _default: json.loads(path.read_text(encoding="utf-8")),
            algorithm_id="a", version_id="v5", limit=2,
        )


# ------------------------------------------------- RET-02: provider adapter
class FakeChangLianClient:
    """Isolated provider double. It documents test behaviour, not a real contract."""

    def __init__(self, versions, *, weights=None, total=None):
        self.base_url = "https://changlian.invalid"
        self.access_key = "ak-test"
        self.versions = list(versions)
        self.weights = dict(weights or {})
        self.total = total
        self.calls: list[tuple] = []

    def version_list_by_product(self, product_id):
        self.calls.append(("by_product", product_id))
        return {"data": [{"algoVersionId": value} for value in self.versions]}

    def version_list_by_analysis(self, analysis_id):
        self.calls.append(("by_analysis", analysis_id))
        return {"data": [{"algoVersionId": value} for value in self.versions]}

    def version_page(self, *, page_num, page_size, productId):
        self.calls.append(("page", page_num))
        rows = [{"algoVersionId": value} for value in self.versions]
        page = rows[(page_num - 1) * page_size: page_num * page_size]
        body: dict = {"data": page}
        if self.total is not None:
            body["total"] = self.total
        return body

    def weight_list_by_version(self, version_id):
        self.calls.append(("weights", version_id))
        return {"data": [{"weightId": value} for value in self.weights.get(version_id, [])]}

    def version_remove(self, ids):
        self.calls.append(("remove", tuple(ids)))
        self.versions = [value for value in self.versions if value not in set(ids)]


def _identity(client, **overrides) -> RetirementRemoteIdentity:
    values = {
        "connection_fingerprint": hashlib.sha256(
            f"{client.base_url}\n{client.access_key}".encode("utf-8")
        ).hexdigest(),
        "external_product_id": "1001", "external_version_id": "9001",
        "external_analysis_id": "2002", "external_weight_ids": ("w-1",),
        "local_algorithm_id": "a", "local_version_id": "v5",
    }
    values.update(overrides)
    return RetirementRemoteIdentity(**values)


def test_the_adapter_reports_a_complete_absence_as_retired():
    client = FakeChangLianClient([])
    adapter = ChangLianRetirementAdapter(client, _identity(client), weight_removal_contract_verified=True)
    observed = adapter.read("op-1", "9001")
    assert observed["retired"] is True and observed["present"] is False


def test_a_still_present_version_is_never_reported_as_retired():
    client = FakeChangLianClient(["9001"])
    adapter = ChangLianRetirementAdapter(client, _identity(client))
    observed = adapter.read("op-1", "9001")
    assert observed["retired"] is False and observed["present"] is True


def test_an_incomplete_page_walk_is_unknown_not_absent():
    client = FakeChangLianClient([], total=7)
    adapter = ChangLianRetirementAdapter(client, _identity(client))
    observed = adapter.read("op-1", "9001")
    assert observed["retired"] is False and observed["present"] is None
    assert observed["incomplete_reason"]


def test_an_unproven_cascade_leaves_weight_residue_instead_of_success():
    client = FakeChangLianClient([], weights={"9001": ["w-1", "w-2"]})
    adapter = ChangLianRetirementAdapter(client, _identity(client))
    observed = adapter.read("op-1", "9001")
    assert observed["retired"] is False
    assert observed["weight_residue"] == ["w-1", "w-2"]


def test_a_connection_identity_change_is_refused_before_any_side_effect():
    client = FakeChangLianClient(["9001"])
    adapter = ChangLianRetirementAdapter(client, _identity(client))
    client.access_key = "another-tenant"
    with pytest.raises(PlatformError) as conflict:
        adapter.send("op-1", "9001", lambda: None)
    assert conflict.value.code == "REMOTE_CONNECTION_CONFLICT"
    assert not [call for call in client.calls if call[0] == "remove"]


def test_the_delete_is_one_call_for_the_frozen_identity_only():
    client = FakeChangLianClient(["9001"])
    adapter = ChangLianRetirementAdapter(client, _identity(client))
    checks = []
    adapter.send("op-1", "9001", lambda: checks.append("authorized"))
    assert checks == ["authorized"]
    assert [call for call in client.calls if call[0] == "remove"] == [("remove", ("9001",))]
    with pytest.raises(PlatformError):
        adapter.send("op-1", "9002", lambda: None)


# --------------------------------------------- RET-03: reconciliation states
def _prepared(tmp_path: Path):
    catalog = _store(tmp_path)
    catalog.patch_version("a", "v5", {
        "external_version_id": "9001",
        "external_weights": [{"weight_id": "w-1", "external_version_id": "9001"}],
    }, now=utc_now())
    preflight = _loading_preflight(tmp_path)(catalog)
    assert preflight["preflight_passed"], preflight["blockers"]
    operation = prepare_from_confirmed_preflight(
        catalog, preflight=preflight, operator="ops", lease_owner="worker-1",
    )["operation"]
    store = RetirementStore(catalog.db_path, clock=utc_now)
    return catalog, operation, store


@pytest.mark.parametrize("observed, code", [
    ({"retired": False, "present": True}, "REMOTE_RETIRE_NOT_EFFECTED"),
    ({"retired": False, "present": False, "weight_residue": ["w-1"]}, "REMOTE_WEIGHT_RESIDUE"),
])
def test_an_unexpected_remote_outcome_stops_for_manual_handling(tmp_path, observed, code):
    catalog, operation, store = _prepared(tmp_path)
    scope = {"project_id": catalog.project_id}
    sends = []

    def send(operation_id, remote_id, assert_authorized):
        assert_authorized()
        sends.append(operation_id)

    def read(operation_id, remote_id):
        return {**observed, "operation_id": operation_id, "external_version_id": remote_id}

    result = execute_prepared_retirement(
        store, scope, operation_id=operation["operation_id"], owner="worker-1",
        token=operation["fence_token"], send=send, read=read,
    )
    assert result["stage"] == "MANUAL_INTERVENTION_REQUIRED"
    assert result["remote_receipts_json"][-1]["code"] == code
    assert catalog.read_one("a")["current_version_id"] == "v5" and len(sends) == 1


def test_a_lost_send_authorization_is_reconciled_by_reading_only(tmp_path):
    catalog, operation, store = _prepared(tmp_path)
    scope = {"project_id": catalog.project_id}
    sends = []

    def send(operation_id, remote_id, assert_authorized):
        assert_authorized()
        sends.append(operation_id)
        raise TimeoutError("response lost")

    first = execute_prepared_retirement(
        store, scope, operation_id=operation["operation_id"], owner="worker-1",
        token=operation["fence_token"], send=send, read=lambda *_: None,
    )
    assert first["stage"] == "REMOTE_RETIRE_UNKNOWN"
    assert first["remote_receipts_json"][-1]["send_state"] == "FAILED"

    observed = {"operation_id": operation["operation_id"], "external_version_id": "9001", "retired": True}
    resumed = execute_prepared_retirement(
        store, scope, operation_id=operation["operation_id"], owner="worker-1",
        token=operation["fence_token"], send=send, read=lambda *_: observed,
    )
    assert resumed["stage"] == "ASSET_CLEANUP_PENDING"
    assert len(sends) == 1, "a recovery scan must never resend an authorized delete"


# ------------------------------------------------ RET-04: guarded admission
def _admission(tmp_path: Path, *, enabled: bool = True):
    from platform_core.task_runtime import ArtifactStore, TaskRepository
    from platform_core.version_retirement_tasks import IsolatedVersionRetirementHandler

    catalog = _store(tmp_path)
    catalog.patch_version("a", "v5", {
        "external_version_id": "9001",
        "external_weights": [{"weight_id": "w-1", "external_version_id": "9001"}],
    }, now=utc_now())
    store = RetirementStore(catalog.db_path, clock=utc_now)
    scope = {"project_id": catalog.project_id}
    handler = IsolatedVersionRetirementHandler(
        store, scope, send=lambda *_: None, read=lambda *_: None, asset_owner=None,
    )
    tasks = TaskRepository(tmp_path / "tasks.sqlite3")
    artifacts = ArtifactStore(tmp_path / "artifacts")
    service = RetirementAdmissionService(
        store=catalog, handler=handler, repository=lambda: tasks, artifacts=lambda: artifacts,
        operator="ops", project_id=catalog.project_id,
        preflight_loader=lambda: _loading_preflight(tmp_path)(catalog),
        execution_enabled=enabled,
    )
    return service, catalog, store, tasks, scope


def test_admission_is_disabled_by_default(tmp_path):
    service, catalog, _, _, _ = _admission(tmp_path, enabled=False)
    with pytest.raises(AdmissionDisabled) as disabled:
        service.admit(AdmissionRequest(
            expected_current_version_id="v5", preflight_revision=0,
            preflight_digest="0" * 64, confirmed=True,
        ))
    assert disabled.value.status_code == 409
    assert disabled.value.code == "EXTERNAL_VERSION_RETIREMENT_DISABLED"


def test_admission_requires_an_explicit_confirmation(tmp_path):
    service, _, _, _, _ = _admission(tmp_path)
    preflight = service._preflight()
    with pytest.raises(PlatformError) as missing:
        service.admit_preflight(preflight, AdmissionRequest(
            expected_current_version_id="v5", preflight_revision=preflight["algorithm_revision"],
            preflight_digest=preflight_digest(preflight), confirmed=False,
        ))
    assert missing.value.code == "RETIREMENT_CONFIRMATION_REQUIRED"


def test_admission_refuses_a_digest_it_did_not_issue(tmp_path):
    service, _, _, _, _ = _admission(tmp_path)
    preflight = service._preflight()
    with pytest.raises(PlatformError) as mismatch:
        service.admit_preflight(preflight, AdmissionRequest(
            expected_current_version_id="v5", preflight_revision=preflight["algorithm_revision"],
            preflight_digest="f" * 64, confirmed=True,
        ))
    assert mismatch.value.code == "RETIREMENT_PREFLIGHT_DIGEST_MISMATCH"


def test_admission_creates_one_operation_and_one_task_idempotently(tmp_path):
    service, catalog, store, tasks, scope = _admission(tmp_path)
    preflight = service._preflight()
    request = AdmissionRequest(
        expected_current_version_id="v5", preflight_revision=preflight["algorithm_revision"],
        preflight_digest=preflight_digest(preflight), target_version_id="v4",
        operation_id="9f6b7c1e-3d2a-4f5b-8c9d-0a1b2c3d4e5f", confirmed=True,
    )
    first = service.admit(request)
    second = service.admit(request)
    assert first["operation_id"] == second["operation_id"] == request.operation_id
    assert first["task_id"] == second["task_id"]
    assert second["idempotent"] is True
    assert store.get_operation(**scope, operation_id=request.operation_id)["stage"] == "PREPARED"
    assert len(tasks.list(project_id=catalog.project_id).items) == 1


def test_a_second_concurrent_rollback_is_refused(tmp_path):
    service, catalog, _, tasks, _ = _admission(tmp_path)
    preflight = service._preflight()
    service.admit(AdmissionRequest(
        expected_current_version_id="v5", preflight_revision=preflight["algorithm_revision"],
        preflight_digest=preflight_digest(preflight), target_version_id="v4",
        operation_id="11111111-1111-4111-8111-111111111111", confirmed=True,
    ))
    with pytest.raises(PlatformError) as busy:
        service.admit_preflight(service._preflight(), AdmissionRequest(
            expected_current_version_id="v5", preflight_revision=preflight["algorithm_revision"],
            preflight_digest=preflight_digest(service._preflight()), target_version_id="v4",
            operation_id="22222222-2222-4222-8222-222222222222", confirmed=True,
        ))
    assert busy.value.code in {
        "RETIREMENT_ALREADY_IN_PROGRESS", "VERSION_FROZEN_BY_TASK", "RETIREMENT_PREFLIGHT_BLOCKED",
        "RETIREMENT_PREFLIGHT_DIGEST_MISMATCH", "RETIREMENT_PREFLIGHT_NOT_CONFIRMED",
    }
    # The contract that matters: the first operation exists and no second Task was
    # created for the refused second submission.
    assert service.handler.store.get_operation(
        **service.handler.scope, operation_id="11111111-1111-4111-8111-111111111111",
    )["stage"] == "PREPARED"
    assert len(tasks.list(project_id=catalog.project_id).items) == 1
