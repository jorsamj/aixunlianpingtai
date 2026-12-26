"""F1/F5: the real archive entry honours the gate and the permanent tombstone."""
from __future__ import annotations

import sqlite3

from pathlib import Path

import pytest

from platform_core.algorithm_sql_store import AlgorithmSqlStore
from platform_core.errors import PlatformError
from platform_core.version_retirement_preflight import (
    PreflightDependencies,
    retirement_preflight,
)
from platform_core.version_retirement_service import prepare_from_confirmed_preflight
from platform_core.version_retirement_store import RetirementStore, utc_now


def _model(tmp_path: Path, name: str) -> str:
    path = tmp_path / name
    path.write_bytes(b"weights-" + name.encode())
    return str(path)


def _version(tmp_path: Path, version_id: str, number: str) -> dict:
    return {
        "id": version_id, "version_name": f"M{number}", "version_no": number,
        "training_status": "SUCCEEDED", "artifact_verified": True, "trainable": True,
        "framework": "ultralytics", "stored_path": _model(tmp_path, f"{version_id}.pt"),
    }


def _store(tmp_path: Path) -> AlgorithmSqlStore:
    store = AlgorithmSqlStore(tmp_path / "algorithms.json")
    store.ensure_ready()
    store.replace_all([{
        "id": "a", "name": "算法A", "source_type": "LOCAL", "current_version_id": "v5",
        "versions": [_version(tmp_path, f"v{n}", f"{n}.0.0") for n in range(1, 6)],
    }])
    return store


def _preflight(store: AlgorithmSqlStore, *, active_references=lambda *_: [], cleanup_inventory=None, **selection) -> dict:
    deps = PreflightDependencies(
        read_algorithm=lambda project_id, algorithm_id: (
            store.read_one(algorithm_id) if project_id == store.project_id else None
        ),
        list_artifacts=lambda *_: [],
        active_references=active_references,
        read_publication=lambda *_: None,
        read_algorithm_revision=lambda _, algorithm_id: store.algorithm_revision(algorithm_id),
        read_reservation_watermark=lambda pid, aid: RetirementStore(store.db_path).reservation_watermark(
            project_id=pid, algorithm_id=aid,
        ),
        now=utc_now,
        list_object_references=lambda *_: [],
        list_frozen_task_references=lambda *_: [],
        list_incomplete_retirements=lambda *_: [],
        list_cache_references=lambda *_: [],
        list_deployment_references=lambda *_: [],
        isolated_cleanup_inventory=cleanup_inventory,
    )
    request = {"action": "rollback", "expected_current_version_id": "v5", "target_version_id": "v4", **selection}
    return retirement_preflight(dependencies=deps, project_id=store.project_id, algorithm_id="a", **request)


class IsolatedAssetFixture:
    def __init__(self, directory):
        import hashlib

        self.root = directory
        self.root.mkdir()
        self.calls = []
        self.inventory = {"oss": [], "download_cache": [], "conversion": []}
        self.live_states = {}
        for kind, name, decision, state in (
            ("oss", "isolated-oss-object", "DELETE_EXCLUSIVE", "EXCLUSIVE"),
            ("download_cache", "shared-cache-file", "KEEP_SHARED", "SHARED"),
            ("conversion", "conversion-output", "DELETE_EXCLUSIVE", "EXCLUSIVE"),
            ("conversion", "historical-evidence", "KEEP_HISTORY", "HISTORY"),
        ):
            payload = name.encode()
            (self.root / name).write_bytes(payload)
            self.inventory[kind].append({"identity":name, "generation":"fixture-v1", "sha256":hashlib.sha256(payload).hexdigest(),
                                        "size_bytes":len(payload), "decision":decision})
            if kind == "oss":
                self.inventory[kind][-1].update(storage_source_id="fixture", bucket="isolated", object_key=name)
            self.live_states[name] = state

    def observe(self, request_id, asset):
        import hashlib
        import json

        path = self.root / asset["identity"]
        receipt = path.with_suffix(".receipt")
        if receipt.is_file():
            recorded = json.loads(receipt.read_text(encoding="utf-8"))
            if recorded["request_id"] == request_id and not path.exists():
                return recorded
            return {"state":"UNKNOWN"}
        if not path.is_file():
            return {"state":"UNKNOWN"}
        payload = path.read_bytes()
        return {**asset, "sha256":hashlib.sha256(payload).hexdigest(), "size_bytes":len(payload),
                "state":self.live_states[asset["identity"]], "request_state":"NOT_APPLIED"}

    def conditional_delete(self, request_id, asset, assert_current):
        import json

        assert_current()
        observed = self.observe(request_id, asset)
        assert observed["state"] == "EXCLUSIVE" and observed["sha256"] == asset["sha256"]
        path = self.root / asset["identity"]
        self.calls.append(path.name)
        path.unlink()
        path.with_suffix(".receipt").write_text(
            json.dumps({**asset, "request_id":request_id, "state":"DELETED"}), encoding="utf-8",
        )
        raise TimeoutError("isolated cleanup provider lost response")


def test_isolated_cleanup_reconciles_durable_receipts_and_keeps_shared_assets(tmp_path, monkeypatch):
    from platform_core.version_retirement_cleanup import EVENT, execute_isolated_retirement_cleanup
    from platform_core.version_retirement_service import execute_prepared_retirement, recover_isolated_retirements
    from platform_core.version_retirement_store import retirement_step_evidence

    catalog = _store(tmp_path)
    assets = IsolatedAssetFixture(tmp_path / "cleanup-fixture")
    preflight = _preflight(catalog, cleanup_inventory=lambda *_: assets.inventory)
    assert preflight["preflight_passed"], preflight["blockers"]
    prepared = prepare_from_confirmed_preflight(catalog, preflight=preflight, operator="ops", lease_owner="worker-1")
    operation = prepared["operation"]
    clock = utc_now()
    store = RetirementStore(catalog.db_path, clock=lambda: clock)
    scope = {"project_id":catalog.project_id}
    args = dict(operation_id=operation["operation_id"], owner="worker-1", token=operation["fence_token"])
    retirement = execute_prepared_retirement(store, scope, **args, send=None, read=None)
    assert retirement["stage"] == "ASSET_CLEANUP_PENDING"
    inventory = retirement["plan_json"]["isolated_cleanup_inventory"]
    key, asset = next((key, asset) for key, asset in inventory.items() if asset["kind"] == "oss")
    request_id = f"{operation['operation_id']}:{key}"
    authorization = {"event":EVENT, "phase":"authorized", "asset_key":key, "request_id":request_id}
    observed = {name:value for name, value in assets.observe(request_id, asset).items()
                if name not in {"artifact_id", "decision", "kind"}}
    for proof in (authorization, {**authorization, "observation":{**observed, "generation":"other-version"}}):
        with pytest.raises(PlatformError) as invalid:
            store.advance(**scope, operation_id=args["operation_id"], owner=args["owner"], fence_token=args["token"],
                          expected_stage="ASSET_CLEANUP_PENDING", next_stage="ASSET_CLEANUP_PENDING",
                          evidence=retirement_step_evidence(retirement, "ASSET_CLEANUP_PENDING", proof))
        assert invalid.value.code == "RETIREMENT_CLEANUP_RECEIPT_INVALID"
    assets.live_states["isolated-oss-object"] = assets.live_states["conversion-output"] = "SHARED"
    with pytest.raises(PlatformError) as new_reference:
        execute_isolated_retirement_cleanup(store, scope, **args, asset_owner=assets)
    assert new_reference.value.code == "RETIREMENT_CLEANUP_EXCLUSIVITY_UNPROVEN" and not assets.calls
    assets.live_states["isolated-oss-object"] = assets.live_states["conversion-output"] = "EXCLUSIVE"
    with pytest.raises(PlatformError) as forged:
        store.record_receipt(**scope, operation_id=operation["operation_id"], receipt={"event":EVENT})
    assert forged.value.code == "RETIREMENT_EXECUTION_EVIDENCE_REQUIRED"
    with pytest.raises(PlatformError) as premature:
        store.advance(**scope, operation_id=operation["operation_id"], expected_stage="ASSET_CLEANUP_PENDING",
                      next_stage="CLEANED", owner="worker-1", fence_token=operation["fence_token"], evidence={})
    assert premature.value.code == "RETIREMENT_EXECUTION_EVIDENCE_REQUIRED"
    advance = store.advance

    def drop_receipt(**kwargs):
        proof = kwargs.get("evidence")
        if proof and '"phase": "deleted"' in proof.receipt_json:
            raise OSError("isolated local receipt commit unavailable")
        return advance(**kwargs)

    with monkeypatch.context() as isolated:
        isolated.setattr(store, "advance", drop_receipt)
        with pytest.raises(OSError, match="local receipt commit"):
            execute_isolated_retirement_cleanup(store, scope, **args, asset_owner=assets)
    assert len(assets.calls) == 1
    pending = store.get_operation(**scope, operation_id=operation["operation_id"])
    assert pending["stage"] == "ASSET_CLEANUP_PENDING"
    assert any(row.get("phase") == "authorized" for row in pending["remote_receipts_json"])
    assert recover_isolated_retirements(store, scope, owner="successor", send=None, read=None, asset_owner=assets) == {}
    clock = "2099-01-01T00:00:00+00:00"
    assert recover_isolated_retirements(store, scope, owner="successor", send=None, read=None, asset_owner=assets) == {
        operation["operation_id"]:{"stage":"COMPLETED"},
    }
    assert recover_isolated_retirements(store, scope, owner="successor", send=None, read=None, asset_owner=assets) == {}
    assert execute_isolated_retirement_cleanup(store, scope, **args, asset_owner=assets)["stage"] == "COMPLETED"
    finished = store.get_operation(**scope, operation_id=operation["operation_id"])
    cleanup = {row["phase"]:row for row in finished["remote_receipts_json"]
               if row.get("event") == EVENT and row["asset_key"] == key}
    assert cleanup["authorized"]["observation"]["request_state"] == "NOT_APPLIED"
    assert cleanup["deleted"]["observation"]["request_id"] == request_id
    assert cleanup["deleted"]["observation"]["generation"] == asset["generation"]
    assert sorted(assets.calls) == ["conversion-output", "isolated-oss-object"]
    assert (assets.root / "shared-cache-file").is_file()
    assert (assets.root / "historical-evidence").is_file()
    assert catalog.read_one("a")["current_version_id"] == "v4"
    with pytest.raises(PlatformError) as retired:
        catalog.attach_version("a", {"id":"v5", "version_name":"M5"})
    assert retired.value.code == "ALGORITHM_VERSION_RETIRED"


@pytest.mark.parametrize("pause_point", ["before_adapter", "inside_adapter"])
def test_paused_worker_is_fenced_after_send_authorization(tmp_path, monkeypatch, pause_point):
    from platform_core.version_retirement_service import execute_prepared_retirement, recover_isolated_retirements

    catalog = _store(tmp_path)
    catalog.patch_version("a", "v5", {"external_version_id":"fake-v5",
        "external_weights":[{"weight_id":"fake-w5", "external_version_id":"fake-v5"}]}, now=utc_now())
    prepared = _prepare(catalog)["operation"]
    clock = utc_now()
    store = RetirementStore(catalog.db_path, clock=lambda:clock)
    advance = store.advance
    scope = {"project_id":catalog.project_id}
    sent = []

    def take_over():
        nonlocal clock
        clock = "2099-01-01T00:00:00+00:00"
        resumed = recover_isolated_retirements(store, scope, owner="successor", send=lambda *args:sent.append(args),
                                              read=lambda *_:None)
        assert resumed == {prepared["operation_id"]:{"stage":"REMOTE_RETIRE_UNKNOWN"}}

    def pause(**kwargs):
        result = advance(**kwargs)
        if pause_point == "before_adapter" and kwargs["next_stage"] == "REMOTE_SEND_AUTHORIZED":
            take_over()
        return result

    def send(operation_id, remote_id, assert_authorized):
        assert pause_point == "inside_adapter"
        take_over()
        assert_authorized()
        sent.append((operation_id, remote_id))

    monkeypatch.setattr(store, "advance", pause)
    with pytest.raises(PlatformError) as fenced:
        execute_prepared_retirement(store, scope, operation_id=prepared["operation_id"], owner="worker-1",
                                    token=prepared["fence_token"], send=send, read=lambda *_:None)
    assert fenced.value.code == "RETIREMENT_FENCED"
    assert sent == [] and catalog.read_one("a")["current_version_id"] == "v5"


@pytest.mark.parametrize("scenario", [
    "original-operation", "cleanup-readback-unknown", "wrong-fingerprint", "wrong-lease-owner", "missing-admission",
    "deleted-task", "cleanup-shared",
])
def test_isolated_scheduler_retries_retirement_by_its_original_operation(tmp_path, monkeypatch, scenario):
    from platform_core.task_runtime import ArtifactStore, Scheduler, TaskKind, TaskRecord, TaskRepository, TaskStatus
    from platform_core.task_runtime.payload_publications import PayloadPublicationIdentity
    from platform_core.version_retirement_service import recover_isolated_retirements
    from platform_core.version_retirement_tasks import IsolatedVersionRetirementHandler

    catalog = _store(tmp_path)
    catalog.patch_version("a", "v5", {"external_version_id":"fake-v5",
        "external_weights":[{"weight_id":"fake-w5", "external_version_id":"fake-v5"}]}, now=utc_now())
    assets = IsolatedAssetFixture(tmp_path / "worker-cleanup-fixture")
    scope = {"project_id":catalog.project_id}
    clock = utc_now()
    store = RetirementStore(catalog.db_path, clock=lambda:clock)
    operation_id = "isolated-scheduled-retirement"
    task_id = IsolatedVersionRetirementHandler.task_id(catalog.project_id, operation_id)
    preflight = _preflight(catalog, cleanup_inventory=lambda *_:assets.inventory)
    prepared = prepare_from_confirmed_preflight(
        catalog, preflight=preflight, operation_id=operation_id, operator="fixture",
        lease_owner=("other-owner" if scenario == "wrong-lease-owner"
                     else IsolatedVersionRetirementHandler.lease_owner(task_id, 1)),
    )["operation"]
    receipts = []
    invalid_request = scenario in {"wrong-fingerprint", "wrong-lease-owner"}

    def send(op_id, remote_id, authorize):
        authorize()
        receipts.append({"operation_id":op_id, "external_version_id":remote_id, "retired":True})
        raise TimeoutError("isolated send response lost")

    tasks = TaskRepository(tmp_path / "scheduler-tasks.sqlite3")
    artifacts = ArtifactStore(tmp_path / "scheduler-artifacts")
    handler = IsolatedVersionRetirementHandler(store, scope, send=send, read=lambda *_:receipts[0], asset_owner=assets)
    if invalid_request:
        request = artifacts.prepare_payload_publication(
            PayloadPublicationIdentity(task_id=task_id, project_id=catalog.project_id, kind=TaskKind.EXTERNAL_ALGORITHM_CLEANUP.value,
                                       phase="create", expected_ref="", expected_parent_attempt=0, intent={"operation_id":operation_id}),
            {"operation_id":operation_id,
             "request_fingerprint":"wrong" if scenario == "wrong-fingerprint" else prepared["request_fingerprint"]},
        )
        tasks.create(TaskRecord.new(task_id, catalog.project_id, TaskKind.EXTERNAL_ALGORITHM_CLEANUP, request.version.payload_ref,
                                    handler.resource_key), artifacts=artifacts)
    else:
        if scenario == "missing-admission":
            sealed_refs = []

            def lose_admission(task, **_):
                sealed_refs.append(task.payload_ref)
                raise OSError("Task DB write interrupted")

            with monkeypatch.context() as isolated:
                isolated.setattr(tasks, "create", lose_admission)
                with pytest.raises(OSError, match="Task DB write interrupted"):
                    handler.enqueue(tasks, artifacts, project_id=catalog.project_id, operation_id=operation_id)
            assert tasks.get(task_id) is None
            assert handler.recover_pending_admissions(tasks, artifacts, project_id=catalog.project_id) == []
            clock = "2098-01-01T00:00:00+00:00"
            assert recover_isolated_retirements(store, scope, owner="scanner", send=send, read=lambda *_:None) == {}
            assert handler.recover_pending_admissions(tasks, artifacts, project_id=catalog.project_id) == [task_id]
            assert handler.recover_pending_admissions(tasks, artifacts, project_id=catalog.project_id) == []
            assert tasks.get(task_id).payload_ref == sealed_refs[0]
            assert not receipts and not assets.calls
        first = handler.enqueue(tasks, artifacts, project_id=catalog.project_id, operation_id=operation_id)
        assert handler.enqueue(tasks, artifacts, project_id=catalog.project_id, operation_id=operation_id) == first
        assert len(tasks.list(project_id=catalog.project_id).items) == 1 and first.task_id == task_id
        assert artifacts.read_payload_version(task_id, first.payload_ref).data["request_fingerprint"] == prepared["request_fingerprint"]
        if scenario == "deleted-task":
            assert tasks.request_cancel(task_id).status is TaskStatus.CANCELLED
            assert tasks.delete_terminal(task_id, project_id=catalog.project_id, kind=TaskKind.EXTERNAL_ALGORITHM_CLEANUP)
            clock = "2098-01-01T00:00:00+00:00"
            assert handler.recover_pending_admissions(tasks, artifacts, project_id=catalog.project_id) == []
            assert tasks.is_deleted(task_id) and tasks.get(task_id) is None
            assert store.get_operation(**scope, operation_id=operation_id)["stage"] == "PREPARED"
            assert not receipts and not assets.calls
            return
    scheduler = Scheduler(tasks, artifacts, "isolated-worker", {TaskKind.EXTERNAL_ALGORITHM_CLEANUP:handler}, set())
    assert scheduler.run_once()
    first = tasks.get(task_id)
    if invalid_request:
        assert first.status is TaskStatus.FAILED
        assert ("PREPARED plan do not match" if scenario == "wrong-fingerprint" else "not assigned to this Task") in first.error
        assert store.get_operation(**scope, operation_id=operation_id)["stage"] == "PREPARED"
        assert not receipts and not assets.calls
        return
    assert first.status is TaskStatus.PARTIAL_SUCCESS
    assert artifacts.read_json(task_id, first.result_ref)["stage"] == "REMOTE_RETIRE_UNKNOWN"
    assert catalog.read_one("a")["current_version_id"] == "v5" and len(receipts) == 1
    assert handler.requeue_expired(tasks, artifacts, project_id=catalog.project_id) == []

    tasks.retry(task_id)
    assert scheduler.run_once()
    waiting = tasks.get(task_id)
    assert waiting.status is TaskStatus.PARTIAL_SUCCESS and waiting.error == "RETIREMENT_LEASE_HELD"
    assert len(receipts) == 1 and not assets.calls

    clock = "2099-01-01T00:00:00+00:00"
    assert recover_isolated_retirements(store, scope, owner="scanner", send=send, read=lambda *_:receipts[0],
                                        asset_owner=assets) == {}
    assert handler.requeue_expired(tasks, artifacts, project_id=catalog.project_id) == [task_id]
    assert handler.requeue_expired(tasks, artifacts, project_id=catalog.project_id) == []
    final_attempt = 3
    if scenario in {"cleanup-readback-unknown", "cleanup-shared"}:
        def unavailable(_request_id, _asset, authorize):
            authorize()
            raise TimeoutError("isolated cleanup owner result lost")

        with monkeypatch.context() as isolated:
            if scenario == "cleanup-shared":
                isolated.setitem(assets.live_states, "isolated-oss-object", "SHARED")
                isolated.setitem(assets.live_states, "conversion-output", "SHARED")
            else:
                isolated.setattr(assets, "conditional_delete", unavailable)
            assert scheduler.run_once()
            incomplete = tasks.get(task_id)
            assert incomplete.status is TaskStatus.PARTIAL_SUCCESS
            assert incomplete.error == ("RETIREMENT_CLEANUP_EXCLUSIVITY_UNPROVEN" if scenario == "cleanup-shared"
                                        else "RETIREMENT_CLEANUP_RESULT_UNKNOWN")
            assert artifacts.read_json(task_id, incomplete.result_ref)["stage"] == "ASSET_CLEANUP_PENDING"
            assert handler.requeue_expired(tasks, artifacts, project_id=catalog.project_id) == []
            assert not assets.calls and len(receipts) == 1
        clock = "2100-01-01T00:00:00+00:00"
        assert handler.requeue_expired(tasks, artifacts, project_id=catalog.project_id) == [task_id]
        final_attempt = 4
    assert scheduler.run_once()
    final = tasks.get(task_id)
    assert final.status is TaskStatus.SUCCEEDED and final.attempt == final_attempt
    outcome = artifacts.read_json(task_id, final.result_ref)
    assert outcome["operation_id"] == operation_id and outcome["stage"] == "COMPLETED"
    assert handler.enqueue(tasks, artifacts, project_id=catalog.project_id, operation_id=operation_id) == final
    assert len(receipts) == 1 and len(assets.calls) == 2
    assert catalog.read_one("a")["current_version_id"] == "v4"


@pytest.mark.parametrize("still_present", [True, False], ids=["present-with-unknown-outcome", "absent-without-receipt"])
def test_isolated_cleanup_needs_exact_readback_or_explicit_non_execution(tmp_path, monkeypatch, still_present):
    from platform_core.version_retirement_cleanup import cleanup_progress, execute_isolated_retirement_cleanup
    from platform_core.version_retirement_service import execute_prepared_retirement

    catalog = _store(tmp_path)
    assets = IsolatedAssetFixture(tmp_path / "unknown-cleanup-fixture")
    assets.inventory = {"oss":assets.inventory["oss"], "download_cache":[], "conversion":[]}
    preflight = _preflight(catalog, cleanup_inventory=lambda *_:assets.inventory)
    assert preflight["preflight_passed"], preflight["blockers"]
    operation = prepare_from_confirmed_preflight(catalog, preflight=preflight, operator="ops",
                                                 lease_owner="worker")["operation"]
    store = RetirementStore(catalog.db_path)
    scope = {"project_id":catalog.project_id}
    drive = {"operation_id":operation["operation_id"], "owner":"worker", "token":operation["fence_token"]}
    assert execute_prepared_retirement(store, scope, **drive, send=None, read=None)["stage"] == "ASSET_CLEANUP_PENDING"
    observe = assets.observe
    attempts = []

    def lose_result(request_id, asset, assert_current):
        assert_current()
        attempts.append(request_id)
        if not still_present:
            (assets.root / asset["identity"]).unlink()
        raise TimeoutError("isolated owner result unavailable")

    def no_confirmation(request_id, asset):
        return {**asset, "state":"EXCLUSIVE" if still_present else "ABSENT", "request_state":"UNKNOWN"}

    with monkeypatch.context() as isolated:
        isolated.setattr(assets, "conditional_delete", lose_result)
        isolated.setattr(assets, "observe", lambda request_id, asset:
                         no_confirmation(request_id, asset) if attempts else observe(request_id, asset))
        for _ in range(2):
            with pytest.raises(PlatformError) as unknown:
                execute_isolated_retirement_cleanup(store, scope, **drive, asset_owner=assets)
            assert unknown.value.code == "RETIREMENT_CLEANUP_RESULT_UNKNOWN"
        assert len(attempts) == 1
        pending = store.get_operation(**scope, operation_id=operation["operation_id"])
        assert pending["stage"] == "ASSET_CLEANUP_PENDING"
        assert cleanup_progress(pending) == {"total":1, "deleted":0, "retained":0, "authorized_pending":1, "pending":0}

    if still_present:
        # The fixture owner can now prove NOT_APPLIED for the original request.
        def prove_non_execution(request_id, asset, assert_current):
            assert request_id == attempts[0]
            return original_delete(request_id, asset, assert_current)

        original_delete = assets.conditional_delete
        monkeypatch.setattr(assets, "conditional_delete", prove_non_execution)
        assert execute_isolated_retirement_cleanup(store, scope, **drive, asset_owner=assets)["stage"] == "COMPLETED"
        assert assets.calls == ["isolated-oss-object"]


@pytest.mark.parametrize("change", ["unknown-before-authorization", "shared-after-authorization", "bytes-after-authorization"])
def test_isolated_conversion_cleanup_rechecks_exact_request_before_sending(tmp_path, monkeypatch, change):
    from platform_core.version_retirement_cleanup import cleanup_progress, execute_isolated_retirement_cleanup
    from platform_core.version_retirement_service import execute_prepared_retirement

    catalog = _store(tmp_path)
    assets = IsolatedAssetFixture(tmp_path / "conversion-cleanup")
    assets.inventory = {"oss":[], "download_cache":[], "conversion":assets.inventory["conversion"][:1]}
    output = assets.root / "conversion-output"
    original_bytes = output.read_bytes()
    preflight = _preflight(catalog, cleanup_inventory=lambda *_:assets.inventory)
    prepared = prepare_from_confirmed_preflight(catalog, preflight=preflight, operator="ops", lease_owner="worker")["operation"]
    store = RetirementStore(catalog.db_path)
    scope = {"project_id":catalog.project_id}
    drive = {"operation_id":prepared["operation_id"], "owner":"worker", "token":prepared["fence_token"]}
    assert execute_prepared_retirement(store, scope, **drive, send=None, read=None)["stage"] == "ASSET_CLEANUP_PENDING"
    observe = assets.observe
    advance = store.advance

    def change_after_authorization(**kwargs):
        result = advance(**kwargs)
        if '"phase": "authorized"' in kwargs["evidence"].receipt_json:
            if change == "shared-after-authorization":
                assets.live_states["conversion-output"] = "SHARED"
            else:
                output.write_bytes(b"replacement conversion bytes")
        return result

    with monkeypatch.context() as isolated:
        if change == "unknown-before-authorization":
            isolated.setattr(assets, "observe", lambda request_id, asset: {**observe(request_id, asset), "request_state":"UNKNOWN"})
        else:
            isolated.setattr(store, "advance", change_after_authorization)
        with pytest.raises(PlatformError) as blocked:
            execute_isolated_retirement_cleanup(store, scope, **drive, asset_owner=assets)
    expected = {
        "unknown-before-authorization":"RETIREMENT_CLEANUP_RESULT_UNKNOWN",
        "shared-after-authorization":"RETIREMENT_CLEANUP_EXCLUSIVITY_UNPROVEN",
        "bytes-after-authorization":"RETIREMENT_CLEANUP_IDENTITY_UNKNOWN",
    }
    assert blocked.value.code == expected[change]
    assert not assets.calls
    assert output.read_bytes() == (b"replacement conversion bytes" if change == "bytes-after-authorization" else original_bytes)
    operation = store.get_operation(**scope, operation_id=prepared["operation_id"])
    assert operation["stage"] == "ASSET_CLEANUP_PENDING"
    assert cleanup_progress(operation)["authorized_pending"] == int(change != "unknown-before-authorization")


@pytest.mark.parametrize("stage", ["PREPARED", "ASSET_CLEANUP_PENDING"])
def test_isolated_execution_rejects_older_duplicate_cleanup_inventory(tmp_path, monkeypatch, stage):
    from platform_core import version_retirement_cleanup as cleanup
    from platform_core.version_retirement_service import execute_prepared_retirement

    catalog = _store(tmp_path)
    assets = IsolatedAssetFixture(tmp_path / "older-inventory")
    original = assets.inventory["conversion"][0]
    assets.inventory["download_cache"].append({**original, "decision":"KEEP_HISTORY"})
    store = RetirementStore(catalog.db_path)
    scope = {"project_id":catalog.project_id}
    sent = []
    with monkeypatch.context() as older_release:
        older_release.setattr(cleanup, "require_unique_cleanup_assets", lambda _:None)
        if stage == "PREPARED":
            catalog.patch_version("a", "v5", {"external_version_id":"isolated-v5",
                "external_weights":[{"weight_id":"isolated-w5", "external_version_id":"isolated-v5"}]}, now=utc_now())
        preflight = _preflight(catalog, cleanup_inventory=lambda *_:assets.inventory)
        assert preflight["preflight_passed"], preflight["blockers"]
        prepared = prepare_from_confirmed_preflight(catalog, preflight=preflight, operator="ops", lease_owner="worker")["operation"]
        drive = {"operation_id":prepared["operation_id"], "owner":"worker", "token":prepared["fence_token"]}
        if stage == "ASSET_CLEANUP_PENDING":
            assert execute_prepared_retirement(store, scope, **drive, send=None, read=None)["stage"] == stage
    with pytest.raises(PlatformError) as blocked:
        if stage == "PREPARED":
            execute_prepared_retirement(store, scope, **drive, send=lambda *args:sent.append(args), read=None)
        else:
            cleanup.execute_isolated_retirement_cleanup(store, scope, **drive, asset_owner=assets)
    assert blocked.value.code == "RETIREMENT_ASSET_IDENTITY_DUPLICATE"
    assert store.get_operation(**scope, operation_id=prepared["operation_id"])["stage"] == stage
    assert not sent and not assets.calls and (assets.root / "conversion-output").is_file()


def _prepare(store: AlgorithmSqlStore, *, with_cleanup: bool = False) -> dict:
    inventory = (lambda *_: {"oss":[], "download_cache":[], "conversion":[]}) if with_cleanup else None
    preflight = _preflight(store, cleanup_inventory=inventory)
    assert preflight["preflight_passed"] is True, preflight["blockers"]
    return prepare_from_confirmed_preflight(
        store, preflight=preflight, operator="ops", lease_owner="worker-1",
        ttl_seconds=300,
    )


def _complete(store: AlgorithmSqlStore, prepared: dict) -> dict:
    from platform_core.version_retirement_cleanup import execute_isolated_retirement_cleanup
    from platform_core.version_retirement_service import execute_prepared_retirement

    operation = prepared["operation"]
    retirement = RetirementStore(store.db_path)
    scope = {"project_id": store.project_id}
    remote_receipts = {}

    def send(operation_id, external_id, assert_authorized):
        assert_authorized()
        remote_receipts[operation_id] = {"operation_id": operation_id, "external_version_id": external_id, "retired": True}

    result = execute_prepared_retirement(
        retirement, scope, operation_id=operation["operation_id"], owner="worker-1",
        token=operation["fence_token"], send=send, read=lambda operation_id, _: remote_receipts.get(operation_id),
    )
    assert result["stage"] == "ASSET_CLEANUP_PENDING"
    completed = execute_isolated_retirement_cleanup(
        retirement, scope, operation_id=operation["operation_id"], owner="worker-1",
        token=operation["fence_token"], asset_owner=None,
    )
    assert completed["stage"] == "COMPLETED"
    return completed


def test_an_active_gate_refuses_a_new_archive(tmp_path: Path):
    store = _store(tmp_path)
    prepared = _prepare(store)
    assert prepared["operation"]["stage"] == "PREPARED"

    with pytest.raises(PlatformError) as gate:
        store.attach_version("a", _version(tmp_path, "late-1", "9.0.0"))
    assert gate.value.code == "RETIREMENT_IN_PROGRESS"

    # The retired identity itself is refused by the tombstone, not just the gate.
    with pytest.raises(PlatformError) as retired:
        store.attach_version("a", {"id": "v5", "version_name": "M5"})
    assert retired.value.code == "ALGORITHM_VERSION_RETIRED"


@pytest.mark.parametrize("interruption", ["before_send", "after_authorization", "lost_reply", "local_cas", "local_commit_reply"])
def test_isolated_retirement_reaches_asset_pending_through_fenced_evidence(tmp_path, monkeypatch, interruption):
    from platform_core.version_retirement_service import execute_prepared_retirement

    catalog = _store(tmp_path)
    catalog.patch_version("a", "v5", {
        "external_version_id": "fake-v5", "external_weights": [{"weight_id": "fake-w5", "external_version_id": "fake-v5"}],
    }, now=utc_now())
    prepared = _prepare(catalog)["operation"]
    scope = {"project_id": catalog.project_id}
    stamp = utc_now()
    store = RetirementStore(catalog.db_path, clock=lambda: stamp)
    op_id = prepared["operation_id"]
    token = prepared["fence_token"]
    calls = []
    receipts = {}

    def send(operation_id, external_id, assert_authorized):
        assert_authorized()
        calls.append((operation_id, external_id))
        assert store.get_operation(**scope, operation_id=op_id)["stage"] == "REMOTE_SEND_AUTHORIZED"
        if interruption == "after_authorization":
            raise SystemExit("isolated worker terminated")
        receipts[operation_id] = {"operation_id": operation_id, "external_version_id": external_id, "retired": True}
        if interruption == "lost_reply":
            raise TimeoutError("isolated send acknowledgement lost")

    def drive(owner="worker-1", fence_token=token):
        return execute_prepared_retirement(store, scope, operation_id=op_id, owner=owner, token=fence_token,
                                           send=send, read=lambda operation_id, _: receipts.get(operation_id))

    with pytest.raises(PlatformError) as forged:
        store.advance(**scope, operation_id=op_id, expected_stage="PREPARED", next_stage="REMOTE_SEND_AUTHORIZED",
                      owner="worker-1", fence_token=token, evidence={"verdict": "applied", "natural_key": op_id})
    assert forged.value.code == "RETIREMENT_EXECUTION_EVIDENCE_REQUIRED"
    if interruption == "before_send":
        stamp = "2099-01-01T00:00:00+00:00"
        store.acquire_lease(**scope, operation_id=op_id, owner="successor", fence_token="successor-token")
    elif interruption == "after_authorization":
        with pytest.raises(SystemExit):
            drive()
        stamp = "2099-01-01T00:00:00+00:00"
        store.acquire_lease(**scope, operation_id=op_id, owner="successor", fence_token="successor-token")
        assert drive("successor", "successor-token")["stage"] == "REMOTE_RETIRE_UNKNOWN"
        receipts[op_id] = {"operation_id": op_id, "external_version_id": "fake-v5", "retired": True}
    elif interruption == "lost_reply":
        assert drive()["stage"] == "REMOTE_RETIRE_UNKNOWN"
        assert catalog.read_one("a")["current_version_id"] == "v5"
        stamp = "2099-01-01T00:00:00+00:00"
        store.acquire_lease(**scope, operation_id=op_id, owner="successor", fence_token="successor-token")
    elif interruption == "local_cas":
        advance = store.advance

        def diverge(**args):
            if args["next_stage"] == "LOCAL_SWITCHED":
                with sqlite3.connect(catalog.db_path) as connection:
                    connection.execute("UPDATE algorithms SET algorithm_revision=algorithm_revision+1 WHERE id='a'")
            return advance(**args)

        monkeypatch.setattr(store, "advance", diverge)
        with pytest.raises(PlatformError) as conflict:
            drive()
        assert conflict.value.code == "RETIREMENT_LOCAL_CAS_CONFLICT"
        assert catalog.read_one("a")["current_version_id"] == "v5"
        recorded = store.get_operation(**scope, operation_id=op_id)
        assert recorded["stage"] == "REMOTE_RETIRED_LOCAL_CONFLICT"
        assert recorded["remote_receipts_json"][-1]["code"] == "RETIREMENT_LOCAL_CAS_CONFLICT"
        assert drive()["stage"] == "REMOTE_RETIRED_LOCAL_CONFLICT"
        assert len(calls) == 1
        return
    else:
        advance = store.advance

        def lose_local_reply(**args):
            result = advance(**args)
            if args["next_stage"] == "LOCAL_SWITCHED":
                raise TimeoutError("isolated local commit acknowledgement lost")
            return result

        with monkeypatch.context() as scoped:
            scoped.setattr(store, "advance", lose_local_reply)
            with pytest.raises(TimeoutError):
                drive()
        assert store.get_operation(**scope, operation_id=op_id)["stage"] == "LOCAL_SWITCHED"
    if interruption in {"before_send", "after_authorization", "lost_reply"}:
        with pytest.raises(PlatformError) as stale:
            drive()
        assert stale.value.code == "RETIREMENT_FENCED"
        final = drive("successor", "successor-token")
    else:
        final = drive()
    assert calls == [(op_id, "fake-v5")]
    assert final["stage"] == "ASSET_CLEANUP_PENDING" and final["gate_state"] == "RETIRED"
    assert catalog.read_one("a")["current_version_id"] == "v4"
    assert catalog.algorithm_revision("a") == prepared["expected_algorithm_revision"] + 1
    from platform_core.version_retirement_store import read_tombstone
    with sqlite3.connect(catalog.db_path) as connection:
        connection.row_factory = sqlite3.Row
        assert read_tombstone(connection, **scope, algorithm_id="a", version_id="v5")["state"] == "RETIRED"


def test_isolated_history_delete_preserves_current_and_rejects_generic_switch(tmp_path):
    from platform_core.version_retirement_service import execute_prepared_retirement

    catalog = _store(tmp_path)
    preflight = _preflight(catalog, action="delete_version", retirement_version_id="v2", target_version_id="")
    operation = prepare_from_confirmed_preflight(catalog, preflight=preflight, operator="fixture", lease_owner="worker")["operation"]
    store = RetirementStore(catalog.db_path)
    scope = {"project_id": catalog.project_id}
    calls = []
    result = execute_prepared_retirement(
        store, scope, operation_id=operation["operation_id"], owner="worker", token=operation["fence_token"],
        send=lambda *args: calls.append(args), read=lambda *args: calls.append(args),
    )
    assert result["stage"] == "ASSET_CLEANUP_PENDING" and not calls
    algorithm = catalog.read_one("a")
    assert algorithm["current_version_id"] == "v5"
    assert {version["id"] for version in algorithm["versions"]} == {"v1", "v3", "v4", "v5"}
    with pytest.raises(PlatformError) as cleanup:
        store.advance(**scope, operation_id=operation["operation_id"], expected_stage="ASSET_CLEANUP_PENDING",
                      next_stage="CLEANED", owner="worker", fence_token=operation["fence_token"])
    assert cleanup.value.code == "RETIREMENT_CLEANUP_DISABLED"


def test_the_tombstone_still_refuses_the_version_after_the_operation_completes(tmp_path: Path):
    store = _store(tmp_path)
    finished = _complete(store, _prepare(store, with_cleanup=True))
    assert finished["stage"] == "COMPLETED" and finished["gate_state"] == ""

    # The gate is gone, the tombstone is not: the retired version stays retired.
    with pytest.raises(PlatformError) as retired:
        store.attach_version("a", {"id": "v5", "version_name": "M5"})
    assert retired.value.code == "ALGORITHM_VERSION_RETIRED"
    # A genuinely new version is accepted again.
    stored = store.attach_version("a", _version(tmp_path, "v6", "6.0.0"))
    assert stored["id"] == "v6"


def test_training_archive_rejects_retired_training_base_even_when_current_cas_matches(tmp_path):
    store = _store(tmp_path)
    _complete(store, _prepare(store, with_cleanup=True))
    with pytest.raises(PlatformError) as retired:
        store.attach_version_if_current(
            "a", {**_version(tmp_path, "late", "6.0.0"), "base_version_id": "v5", "job_id": "late-training"},
            expected_current_version_id="v4",
        )
    assert retired.value.code == "ALGORITHM_VERSION_RETIRED"
    assert store.read_one("a")["current_version_id"] == "v4"


def test_bulk_replace_preserves_surviving_versions_and_retirement_guard(tmp_path: Path):
    store = _store(tmp_path)
    stale = store.read_all()
    prepared = _prepare(store, with_cleanup=True)

    for mutation in (
        lambda: store.replace_all(stale),
        lambda: store.patch_algorithm("a", {"name": "Changed"}),
        lambda: store.delete_algorithm("a"),
    ):
        with pytest.raises(PlatformError) as gate:
            mutation()
        assert gate.value.code == "RETIREMENT_IN_PROGRESS"
    assert store.read_all() == stale

    _complete(store, prepared)
    surviving = store.read_all()
    revision = store.algorithm_revision("a")
    store.replace_all(surviving)
    assert store.algorithm_revision("a") == revision
    with pytest.raises(PlatformError) as retired:
        store.replace_all(stale)
    assert retired.value.code == "ALGORITHM_VERSION_RETIRED"
    assert store.read_all() == surviving


def test_external_master_sync_preserves_active_retirement_and_updates_other_algorithms(tmp_path: Path):
    store = _store(tmp_path)
    store.patch_algorithm("a", {
        "source_type": "EXTERNAL", "provider_type": "CHANG_LIAN", "external_product_id": "p-a",
    })
    store.patch_version("a", "v5", {
        "external_version_id": "remote-v5",
        "external_weights": [{"weight_id": "w5", "external_version_id": "remote-v5"}],
    }, now="2026-12-02T00:00:00+00:00")
    store.create_algorithm({
        "id": "b", "name": "Other", "source_type": "EXTERNAL",
        "provider_type": "CHANG_LIAN", "external_product_id": "p-b",
    })
    _prepare(store)
    original = store.read_one("a")
    store.sync_external_algorithms({
        "p-a": {"name": "Changed during retirement"},
        "p-b": {"name": "Updated other"},
    }, provider="CHANG_LIAN", synced_at="2026-12-02T00:01:00+00:00")
    assert store.read_one("a") == original
    assert store.read_one("b")["name"] == "Updated other"


def test_external_version_tombstone_blocks_rebinding_under_a_new_local_id(tmp_path: Path):
    import sqlite3

    from platform_core.version_retirement_store import upsert_tombstone

    store = _store(tmp_path)
    with sqlite3.connect(store.db_path) as connection:
        upsert_tombstone(
            connection, project_id=store.project_id, algorithm_id="a", version_id="retired-v",
            external_algo_version_id="external-retired", state="RETIRED",
            operation_id="retired", now="2026-12-02T00:00:00+00:00",
        )
    changed = {**_version(tmp_path, "late", "6.0.0"), "external_version_id": "external-retired"}
    for mutate in (
        lambda: store.attach_version("a", changed),
        lambda: store.patch_version("a", "v4", {"external_version_id": "external-retired"}, now="2026-12-02T00:00:00+00:00"),
    ):
        with pytest.raises(PlatformError) as retired:
            mutate()
        assert retired.value.code == "ALGORITHM_VERSION_RETIRED"
    assert "late" not in {row["id"] for row in store.read_one("a")["versions"]}


def test_a_retired_algorithm_identity_cannot_be_recreated(tmp_path: Path):
    import sqlite3

    store = _store(tmp_path)
    _complete(store, _prepare(store, with_cleanup=True))
    # The delete retirement removes the catalog row; the tombstone stays.
    with sqlite3.connect(store.db_path) as connection:
        connection.execute("DELETE FROM algorithm_versions WHERE algorithm_id='a'")
        connection.execute("DELETE FROM algorithm_external_analyses WHERE algorithm_id='a'")
        connection.execute("DELETE FROM algorithms WHERE id='a'")
        connection.commit()

    with pytest.raises(PlatformError) as created:
        store.create_algorithm({"id": "a", "name": "A again", "algorithm_type": "yolo"})
    assert created.value.code == "ALGORITHM_IDENTITY_RETIRED"

    with pytest.raises(PlatformError) as synced:
        store.sync_external_algorithms(
            {"p-1": {
                "id": "a", "name": "A external", "source_type": "EXTERNAL",
                "provider_type": "CHANG_LIAN", "external_product_id": "p-1",
                "versions": [], "external_analyses": [],
            }},
            provider="CHANG_LIAN", synced_at="2026-12-02T01:00:00Z",
        )
    assert synced.value.code == "ALGORITHM_IDENTITY_RETIRED"

    created_fresh = store.create_algorithm({
        "id": "a2", "name": "A2", "algorithm_type": "yolo",
    })
    assert created_fresh["id"] == "a2"

def test_patch_version_is_refused_while_the_gate_is_active(tmp_path: Path):
    store = _store(tmp_path)
    _prepare(store)
    # The retired identity itself is already tombstoned while RETIRING.
    with pytest.raises(PlatformError) as retired:
        store.patch_version("a", "v5", {"map50": 0.5}, now="2026-12-02T00:10:00+00:00")
    assert retired.value.code == "ALGORITHM_VERSION_RETIRED"
    # Any other version of the algorithm is blocked by the active gate.
    with pytest.raises(PlatformError) as gate:
        store.patch_version("a", "v4", {"map50": 0.5}, now="2026-12-02T00:10:00+00:00")
    assert gate.value.code == "RETIREMENT_IN_PROGRESS"


def test_patch_version_is_refused_after_retirement(tmp_path: Path):
    store = _store(tmp_path)
    _complete(store, _prepare(store, with_cleanup=True))
    with pytest.raises(PlatformError) as retired:
        store.patch_version("a", "v5", {"map50": 0.5}, now="2026-12-02T00:10:00+00:00")
    assert retired.value.code == "ALGORITHM_VERSION_RETIRED"

def test_restore_refuses_a_snapshot_that_would_resurrect_a_retired_version(tmp_path: Path):
    from platform_core.algorithm_migration import (
        AlgorithmMigrationError,
        content_digest,
        export_source_snapshot_v2,
        restore_source_snapshot,
    )
    from platform_core.version_retirement_store import upsert_tombstone

    store = _store(tmp_path)
    snapshot = export_source_snapshot_v2(store.db_path, store.project_id)
    with sqlite3.connect(store.db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        upsert_tombstone(
            connection, project_id=store.project_id, algorithm_id="a",
            version_id="v5", state="RETIRED", operation_id="op-1",
            now="2026-12-02T00:00:00+00:00",
        )
        connection.commit()

    with pytest.raises(AlgorithmMigrationError) as conflict:
        restore_source_snapshot(
            store.db_path, store.project_id, snapshot,
            assessment={
                "allowed": True, "blocking": [],
                "restore_content_digest": content_digest(snapshot),
            },
            confirmed=True,
        )
    assert conflict.value.code == "ALGORITHM_ROLLBACK_RETIRED_VERSION_CONFLICT"

def test_attach_if_current_is_refused_under_a_gate(tmp_path: Path):
    store = _store(tmp_path)
    _prepare(store)
    with pytest.raises(PlatformError) as gate:
        store.attach_version_if_current(
            "a", {"id": "late-v", "version_name": "late", "version_no": "9.0.0"},
            expected_current_version_id="v5",
        )
    assert gate.value.code == "RETIREMENT_IN_PROGRESS"
    with pytest.raises(PlatformError) as retired:
        store.attach_version_if_current(
            "a", {"id": "v5", "version_name": "M5", "version_no": "5.0.0"},
            expected_current_version_id="v5",
        )
    assert retired.value.code == "ALGORITHM_VERSION_RETIRED"


def test_attach_if_current_works_again_after_the_operation_completes(tmp_path: Path):
    store = _store(tmp_path)
    _complete(store, _prepare(store, with_cleanup=True))
    stored = store.attach_version_if_current(
        "a", {"id": "v6", "version_name": "M6", "version_no": "6.0.0"},
        expected_current_version_id="v4",
    )
    assert stored["id"] == "v6"

def test_cutover_state_counts_reports_retirement_rows(tmp_path: Path):
    from platform_core.algorithm_cutover import retirement_state_counts

    store = _store(tmp_path)
    assert retirement_state_counts(store.db_path, store.project_id) == {}
    _prepare(store)
    counts = retirement_state_counts(store.db_path, store.project_id)
    assert counts["version_retirements"] == 1
    assert counts["version_retirement_tombstones"] == 1

def _isolated_pending(tmp_path):
    from platform_core.version_retirement_service import execute_prepared_retirement
    from platform_core.version_retirement_store import RetirementStore, utc_now

    catalog = _store(tmp_path)
    assets = IsolatedAssetFixture(tmp_path / "cleanup-fixture")
    preflight = _preflight(catalog, cleanup_inventory=lambda *_: assets.inventory)
    assert preflight["preflight_passed"], preflight["blockers"]
    prepared = prepare_from_confirmed_preflight(catalog, preflight=preflight, operator="ops", lease_owner="worker-1")
    operation = prepared["operation"]
    store = RetirementStore(catalog.db_path, clock=lambda: utc_now())
    scope = {"project_id": catalog.project_id}
    args = dict(operation_id=operation["operation_id"], owner="worker-1", token=operation["fence_token"])
    retirement = execute_prepared_retirement(store, scope, **args, send=None, read=None)
    assert retirement["stage"] == "ASSET_CLEANUP_PENDING"
    return store, scope, args, retirement, assets


def _authorized_receipt(operation_id, key, asset):
    from platform_core.version_retirement_cleanup import EVENT

    request_id = f"{operation_id}:{key}"
    fields = ["identity", "generation", "sha256", "size_bytes"]
    if asset["kind"] == "oss":
        fields += ["storage_source_id", "bucket", "object_key"]
    observation = {field: asset[field] for field in fields}
    observation["state"] = "EXCLUSIVE"
    observation["request_state"] = "NOT_APPLIED"
    return {"event":EVENT, "asset_key":key, "phase":"authorized", "request_id":request_id, "observation":observation}


def _terminal_receipt(operation_id, key, asset, phase="deleted"):
    from platform_core.version_retirement_cleanup import EVENT

    request_id = f"{operation_id}:{key}"
    fields = ["identity", "generation", "sha256", "size_bytes"]
    if asset["kind"] == "oss":
        fields += ["storage_source_id", "bucket", "object_key"]
    observation = {field: asset[field] for field in fields}
    observation["state"] = {"deleted":"DELETED", "kept_shared":"SHARED", "kept_history":"HISTORY"}[phase]
    if phase == "deleted":
        observation["request_id"] = request_id
    return {"event":EVENT, "asset_key":key, "phase":phase, "request_id":request_id, "observation":observation}


def test_stale_deleted_receipt_is_reverified_and_never_re_deleted(tmp_path):
    from platform_core.version_retirement_cleanup import execute_isolated_retirement_cleanup
    from platform_core.version_retirement_store import retirement_step_evidence

    store, scope, args, retirement, assets = _isolated_pending(tmp_path)
    inventory = retirement["plan_json"]["isolated_cleanup_inventory"]
    key = next(key for key, asset in inventory.items() if asset["kind"] == "oss")
    asset = inventory[key]
    retirement = store.advance(**scope, operation_id=args["operation_id"], owner=args["owner"], fence_token=args["token"],
                               expected_stage="ASSET_CLEANUP_PENDING", next_stage="ASSET_CLEANUP_PENDING",
                               evidence=retirement_step_evidence(retirement, "ASSET_CLEANUP_PENDING",
                                                                 _authorized_receipt(args["operation_id"], key, asset)))
    receipt = _terminal_receipt(args["operation_id"], key, asset)
    store.advance(**scope, operation_id=args["operation_id"], owner=args["owner"], fence_token=args["token"],
                  expected_stage="ASSET_CLEANUP_PENDING", next_stage="ASSET_CLEANUP_PENDING",
                  evidence=retirement_step_evidence(retirement, "ASSET_CLEANUP_PENDING", receipt))
    # The receipt says deleted but the asset is still present: the label alone
    # must never reach COMPLETED, and the executor must not delete it again.
    with pytest.raises(PlatformError) as stale:
        execute_isolated_retirement_cleanup(store, scope, **args, asset_owner=assets)
    assert stale.value.code == "RETIREMENT_CLEANUP_RESULT_UNKNOWN"
    assert "isolated-oss-object" not in assets.calls
    assert store.get_operation(**scope, operation_id=args["operation_id"])["stage"] == "ASSET_CLEANUP_PENDING"


def test_legacy_label_only_receipt_is_reverified_against_live_state(tmp_path):
    import json

    from platform_core.version_retirement_cleanup import execute_isolated_retirement_cleanup
    from platform_core.version_retirement_store import retirement_step_evidence

    store, scope, args, retirement, assets = _isolated_pending(tmp_path)
    inventory = retirement["plan_json"]["isolated_cleanup_inventory"]
    key = next(key for key, asset in inventory.items() if asset["kind"] == "oss")
    asset = inventory[key]
    request_id = f"{args['operation_id']}:{key}"
    retirement = store.advance(**scope, operation_id=args["operation_id"], owner=args["owner"], fence_token=args["token"],
                               expected_stage="ASSET_CLEANUP_PENDING", next_stage="ASSET_CLEANUP_PENDING",
                               evidence=retirement_step_evidence(retirement, "ASSET_CLEANUP_PENDING",
                                                                 _authorized_receipt(args["operation_id"], key, asset)))
    receipt = _terminal_receipt(args["operation_id"], key, asset)
    store.advance(**scope, operation_id=args["operation_id"], owner=args["owner"], fence_token=args["token"],
                  expected_stage="ASSET_CLEANUP_PENDING", next_stage="ASSET_CLEANUP_PENDING",
                  evidence=retirement_step_evidence(retirement, "ASSET_CLEANUP_PENDING", receipt))
    # Simulate a receipt written before the observation contract existed.
    with sqlite3.connect(store.db_path) as connection:
        raw = connection.execute("SELECT remote_receipts_json FROM version_retirements WHERE operation_id=?",
                                 (args["operation_id"],)).fetchone()[0]
        rows = json.loads(raw)
        for row in rows:
            if row.get("phase") == "deleted" and row.get("asset_key") == key:
                row.pop("observation", None)
        connection.execute("UPDATE version_retirements SET remote_receipts_json=? WHERE operation_id=?",
                           (json.dumps(rows), args["operation_id"]))
        connection.commit()
    with pytest.raises(PlatformError) as stale:
        execute_isolated_retirement_cleanup(store, scope, **args, asset_owner=assets)
    assert stale.value.code == "RETIREMENT_CLEANUP_RESULT_UNKNOWN"
    assert "isolated-oss-object" not in assets.calls
    # The same legacy receipt is accepted once the owner really reports the
    # deletion, and the already-deleted asset is never deleted again.
    path = assets.root / "isolated-oss-object"
    path.unlink()
    path.with_suffix(".receipt").write_text(
        json.dumps({**asset, "request_id":request_id, "state":"DELETED"}), encoding="utf-8",
    )
    finished = execute_isolated_retirement_cleanup(store, scope, **args, asset_owner=assets)
    assert finished["stage"] == "COMPLETED"
    assert "isolated-oss-object" not in assets.calls

def test_unknown_live_state_blocks_without_repeating_the_delete(tmp_path):
    from platform_core.version_retirement_cleanup import execute_isolated_retirement_cleanup
    from platform_core.version_retirement_store import retirement_step_evidence

    store, scope, args, retirement, assets = _isolated_pending(tmp_path)
    inventory = retirement["plan_json"]["isolated_cleanup_inventory"]
    key = next(key for key, asset in inventory.items() if asset["kind"] == "oss")
    asset = inventory[key]
    store.advance(**scope, operation_id=args["operation_id"], owner=args["owner"], fence_token=args["token"],
                  expected_stage="ASSET_CLEANUP_PENDING", next_stage="ASSET_CLEANUP_PENDING",
                  evidence=retirement_step_evidence(retirement, "ASSET_CLEANUP_PENDING",
                                                    _authorized_receipt(args["operation_id"], key, asset)))
    assets.live_states["isolated-oss-object"] = "UNKNOWN"
    with pytest.raises(PlatformError) as unknown:
        execute_isolated_retirement_cleanup(store, scope, **args, asset_owner=assets)
    assert unknown.value.code == "RETIREMENT_CLEANUP_RESULT_UNKNOWN"
    assert "isolated-oss-object" not in assets.calls
    assert store.get_operation(**scope, operation_id=args["operation_id"])["stage"] == "ASSET_CLEANUP_PENDING"

def test_cleanup_receipt_cannot_borrow_another_assets_identity(tmp_path):
    from platform_core.version_retirement_store import retirement_step_evidence

    store, scope, args, retirement, assets = _isolated_pending(tmp_path)
    inventory = retirement["plan_json"]["isolated_cleanup_inventory"]
    key_a = next(key for key, asset in inventory.items() if asset["kind"] == "oss")
    key_b = next(key for key, asset in inventory.items()
                 if asset["kind"] == "conversion" and asset["decision"] == "DELETE_EXCLUSIVE")
    forged = _authorized_receipt(args["operation_id"], key_a, inventory[key_b])
    with pytest.raises(PlatformError) as invalid:
        store.advance(**scope, operation_id=args["operation_id"], owner=args["owner"], fence_token=args["token"],
                      expected_stage="ASSET_CLEANUP_PENDING", next_stage="ASSET_CLEANUP_PENDING",
                      evidence=retirement_step_evidence(retirement, "ASSET_CLEANUP_PENDING", forged))
    assert invalid.value.code == "RETIREMENT_CLEANUP_RECEIPT_INVALID"
    waiting = store.get_operation(**scope, operation_id=args["operation_id"])
    assert waiting["stage"] == "ASSET_CLEANUP_PENDING"
    events = [row for row in (waiting.get("remote_receipts") or waiting.get("remote_receipts_json") or [])
              if row.get("event") == "isolated_asset_cleanup"]
    assert not events
