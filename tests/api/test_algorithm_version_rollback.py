import hashlib
import json
import uuid
from pathlib import Path

import pytest

import app as app_module
from platform_core.algorithms import save_algorithms


def _create_algorithm(client, project_id: str) -> dict:
    response = client.post(
        f"/api/v12/projects/{project_id}/algorithms",
        json={"name": f"rollback-{uuid.uuid4().hex[:8]}", "algorithm_type": "yolo_ultralytics"},
    )
    response.raise_for_status()
    return response.json()["algorithm"]


def _version(project_id: str, algorithm_id: str, version_id: str, finished_at: str) -> dict:
    folder = app_module.project_dir(project_id) / "algorithm_versions" / algorithm_id / version_id
    folder.mkdir(parents=True, exist_ok=True)
    model = folder / f"{version_id}.pt"
    model.write_bytes(version_id.encode("utf-8"))
    digest = hashlib.sha256(model.read_bytes()).hexdigest()
    task_id = f"train-{algorithm_id}-{version_id}"
    snapshot_id = f"snapshot-{algorithm_id}-{version_id}"
    return {
        "id": version_id,
        "version_name": version_id.upper(),
        # The adjacent-only rollback rule orders versions by business number.
        "version_no": f"{version_id.lstrip('v')}.0.0",
        "finished_at": finished_at,
        "stored_path": str(model),
        "model_name": model.name,
        "artifact_verified": True,
        "training_status": "SUCCEEDED",
        "trainable": True,
        "framework": "ultralytics",
        # A trained version always came from a formal archive; keep the durable
        # archive binding so the conversion source stays qualified.
        "task_id": task_id,
        "job_id": task_id,
        "training_job_id": task_id,
        "snapshot_id": snapshot_id,
        "training_lineage": {"task_id": task_id, "snapshot_id": snapshot_id},
        "verified_models": [{
            "ref": f"outputs/00_{model.name}",
            "sha256": digest,
            "size_bytes": model.stat().st_size,
        }],
    }


def _seed_versions(project_id: str, algorithm_id: str, *, explicit_current: bool = True) -> tuple[dict, dict]:
    rows = app_module.list_algorithm_assets(app_module.algorithms_file(project_id))
    algorithm = next(row for row in rows if row["id"] == algorithm_id)
    v5 = _version(project_id, algorithm_id, "v5", "2026-09-15T00:00:00+00:00")
    v3 = _version(project_id, algorithm_id, "v3", "2026-09-13T00:00:00+00:00")
    algorithm["versions"] = [v5, v3]
    algorithm.pop("current_version_id", None)
    if explicit_current:
        algorithm["current_version_id"] = "v5"
    save_algorithms(app_module.algorithms_file(project_id), rows)
    return v5, v3


def test_version_reference_fence_rechecks_live_version_and_current_truth(
    client, seeded_project,
):
    project_id, _ = seeded_project
    algorithm = _create_algorithm(client, project_id)
    _seed_versions(project_id, algorithm["id"])

    with app_module._algorithm_version_reference_fence(
        project_id, algorithm["id"], "v5", require_current=True,
    ):
        pass

    with pytest.raises(app_module.PlatformError) as stale:
        with app_module._algorithm_version_reference_fence(
            project_id, algorithm["id"], "v3", require_current=True,
        ):
            pass
    assert stale.value.code == "ALGORITHM_VERSION_REFERENCE_STALE"

    app_module.delete_algorithm_version(
        app_module.algorithms_file(project_id),
        algorithm["id"],
        "v3",
        now=app_module.now_iso(),
        dependency_check=lambda _algorithm, _version: [],
        cleanup=lambda _algorithm, _version: {
            "status": "cleanup_completed",
            "targets": [],
            "errors": [],
        },
    )
    with pytest.raises(app_module.PlatformError) as retired:
        with app_module._algorithm_version_reference_fence(
            project_id, algorithm["id"], "v3",
        ):
            pass
    assert retired.value.code == "ALGORITHM_VERSION_REFERENCE_RETIRED"


def test_formal_preflight_distinguishes_project_model_unknown_training_and_hardware_parent(client, seeded_project):
    from tests.api.test_online_feedback import _prediction, _stage
    from platform_core.task_runtime import TaskKind, TaskRecord
    from platform_core.task_runtime.payload_publications import PayloadPublicationIdentity
    from platform_core.version_retirement_service import prepare_from_confirmed_preflight

    project_id, _ = seeded_project
    algorithm = _create_algorithm(client, project_id)
    algorithm_id = algorithm["id"]
    _seed_versions(project_id, algorithm_id)
    tasks, artifacts = app_module.shared_task_repository(), app_module.shared_task_artifacts()

    def put(task_id, kind, body):
        artifacts.atomic_write_json(task_id, "request.json", body)
        tasks.create(TaskRecord.new(task_id, project_id, kind, "request.json", "fixture"))

    put("known-unbound-conversion", TaskKind.MODEL_CONVERSION, {"source_id": "model::standalone.pt"})
    put("unknown-active-training", TaskKind.TRAINING, {})
    put("unknown-active-conversion", TaskKind.MODEL_CONVERSION, {})
    put("isolated-board-parent", TaskKind.DEPLOYMENT_TEST, {"hardware_request": {"algorithm_id": algorithm_id, "version_id": "v5"}})
    tasks.request_cancel("isolated-board-parent")
    put("isolated-board-prepare", TaskKind.DEPLOYMENT_PREPARE, {"parent_task_id": "isolated-board-parent"})
    identity = PayloadPublicationIdentity(
        task_id="frozen-reference", project_id=project_id, kind="TRAINING", phase="create", expected_ref="",
        expected_parent_attempt=0, intent={"fixture":"retirement-reference"},
    )
    frozen = artifacts.prepare_payload_publication(identity, {"algorithm_asset_id":algorithm_id, "base_version_id":"v5"})
    tasks.create(TaskRecord.new("frozen-reference", project_id, TaskKind.TRAINING, frozen.version.payload_ref, "fixture"),
                 artifacts=artifacts)

    feedback_db = app_module.project_dir(project_id) / "online_feedback.sqlite3"
    assert not feedback_db.exists()
    service = app_module._algorithm_catalog_service()
    result = service.version_retirement_preflight(project_id, algorithm_id, action="rollback",
                                                 expected_current_version_id="v5", target_version_id="v3")
    references = {row["id"]: row["kind"] for row in result["active_references"]}
    assert references == {"unknown-active-training": "REFERENCE_IDENTITY_UNKNOWN",
                          "unknown-active-conversion": "REFERENCE_IDENTITY_UNKNOWN",
                          "frozen-reference": "TRAINING",
                          "isolated-board-prepare": "DEPLOYMENT_TEST"}
    assert {row["code"] for row in result["blockers"]} >= {"VERSION_IN_USE", "REFERENCE_IDENTITY_UNKNOWN", "CACHE_EVIDENCE_UNAVAILABLE"}
    assert not result["preflight_passed"] and not result["evidence_complete"]
    with pytest.raises(app_module.PlatformError):
        prepare_from_confirmed_preflight(service.dependencies.repository(project_id).store,
                                         preflight=result, operator="fixture", lease_owner="fixture")
    url = f"/api/v12/projects/{project_id}/algorithms/{algorithm_id}/version-retirement"
    selection = {"action":"rollback", "mode":"confirmed", "expected_current_version_id":"v5", "target_version_id":"v3"}
    response = client.get(url + "/preflight", params=selection)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["http_409_protection"] is True and payload["execution_enabled"] is False
    assert payload["checked_at"].endswith("+00:00")
    assert payload["authoritative_previous_version_id"] == "v3"
    assert payload["frozen_task_references"] == [{"id":"frozen-reference", "kind":"FROZEN_TRAINING"}]
    # RET-01: the production wiring now supplies deployment evidence, so the
    # blocker is the honest "external deployment scope cannot be proven" code
    # instead of "no adapter at all".
    assert {row["code"] for row in payload["blockers"]} >= {
        "FROZEN_REFERENCE_UNAVAILABLE", "DEPLOYMENT_REFERENCE_PRODUCTION_BLOCKED",
    }
    assert payload["evidence_scope"]["deployment_references"] == "PRODUCTION_BLOCKED"
    assert payload["production_blocked_references"][0]["scope"] == "EDGE_BOARD_DEPLOYMENTS"
    assert not feedback_db.exists(), "retirement preflight must not initialize the feedback catalog"
    version = next(row for row in service.dependencies.repository(project_id).read_one(algorithm_id)["versions"] if row["id"] == "v5")
    prediction_id, _ = _prediction(project_id, algorithm_id, version, detections=[])
    feedback = _stage(client, project_id, prediction_id, "correct")
    with_feedback = client.get(url + "/preflight", params=selection)
    assert with_feedback.status_code == 200, with_feedback.text
    assert any(row["id"] == feedback["id"] and row["kind"] == "ONLINE_FEEDBACK"
               for row in with_feedback.json()["active_references"])
    assert "DEPLOYMENT_REFERENCE_PRODUCTION_BLOCKED" in {row["code"] for row in with_feedback.json()["blockers"]}
    status = client.get(url + "/status")
    assert status.status_code == 200 and status.json()["operation"] is None
    assert client.get(url + "/status", params={"operation_id":"nonexistent"}).status_code == 404


def test_external_version_retirement_read_only_http_keeps_rollback_and_delete_blocked(client, seeded_project, monkeypatch):
    from contextlib import closing
    from platform_core.algorithm_repository import open_algorithm_repository, open_retirement_mutation_store
    from platform_core.external_algorithm_publish import ExternalPublicationRepository
    from platform_core.external_weight_download import cache_root, content_identity
    from platform_core.model_artifacts import ModelArtifactRepository
    from platform_core.task_runtime import TaskKind, TaskRecord

    project_id, _ = seeded_project
    algorithm_id = _create_algorithm(client, project_id)["id"]
    _seed_versions(project_id, algorithm_id)
    path = app_module.algorithms_file(project_id)
    rows = app_module.list_algorithm_assets(path)
    algorithm = next(row for row in rows if row["id"] == algorithm_id)
    algorithm.update(source_type="EXTERNAL", provider_type="CHANG_LIAN")
    cache_bytes = b"cache-fixture"
    digest = hashlib.sha256(cache_bytes).hexdigest()
    content_key = content_identity(remote_sha256=digest, expected_size=len(cache_bytes))
    directory = cache_root(data_dir=app_module.DATA_DIR, cache_scope="fixture-connection",
                           weight_id="cache-weight", content_key=content_key)
    directory.mkdir(parents=True)
    cache_file = directory / "weight.onnx"
    cache_file.write_bytes(cache_bytes)
    lock = directory / "download.lock"
    lock.write_text("fixture-held-lock", encoding="utf-8")
    for version in algorithm["versions"]:
        if version["id"] == "v3":
            version["external_weights"] = [{"weight_id":"cache-weight", "local_path":str(cache_file),
                                            "cache_scope":"fixture-connection", "content_key":content_key}]
        if version["id"] == "v5":
            version["external_weights"] = [{"weight_id":"same-project-weight", "local_path":str(cache_file)}]
    save_algorithms(path, rows)
    artifacts = ModelArtifactRepository(app_module.DATA_DIR)
    sources = app_module.storage_source_repository()
    for sid, bucket, prefix in (
        ("source-fixture", "fixture-bucket", "models"),
        ("same-bucket-alias", "fixture-bucket", ""),
        ("different-bucket", "different-bucket", ""),
    ):
        sources.create({"id":sid, "name":sid, "type":"oss",
                        "config":{"endpoint":"https://fixture.invalid", "bucket":bucket, "prefix":prefix}})
    for version_id in ("v5", "v3"):
        artifacts.upsert({
            "artifact_id":f"artifact-{version_id}", "project_id":project_id, "algorithm_id":algorithm_id,
            "version_id":version_id, "artifact_kind":"original", "target":"original", "file_name":"cache.bin",
            "source_path":str(cache_file), "sha256":hashlib.sha256(cache_file.read_bytes()).hexdigest(),
            "size_bytes":cache_file.stat().st_size,
        })
        artifacts.patch(f"artifact-{version_id}", storage_source_id="source-fixture", object_key="shared-key")
    other_project = "independent-" + uuid.uuid4().hex[:8]
    other_catalog = open_algorithm_repository(app_module.algorithms_file(other_project))
    other_catalog.create_algorithm({"id":"other-algorithm", "name":"Other project"})
    other_catalog.attach_version("other-algorithm", {"id":"other-version", "version_no":"1", "external_weights":[
        {"weight_id":"foreign-matching-weight", "local_path":cache_file.relative_to(app_module.DATA_DIR).as_posix()},
        {"weight_id":"foreign-unrelated-weight", "local_path":str(cache_file.with_name("another.onnx"))},
    ]})
    app_module.save_project({"id":other_project, "name":"Independent cache reference"})
    artifacts.upsert({
        "artifact_id":"other-cache-artifact", "project_id":other_project, "algorithm_id":"other-algorithm",
        "version_id":"other-version", "artifact_kind":"original", "target":"original", "file_name":"weight.onnx",
        "source_path":cache_file.relative_to(app_module.DATA_DIR).as_posix(), "sha256":digest, "size_bytes":len(cache_bytes),
    })
    artifacts.patch("other-cache-artifact", storage_source_id="same-bucket-alias", object_key="models/shared-key")
    artifacts.upsert({
        "artifact_id":"other-bucket-artifact", "project_id":other_project, "algorithm_id":"other-algorithm",
        "version_id":"other-version", "artifact_kind":"original", "target":"last", "file_name":"other.onnx",
        "source_path":"independent-storage-byte", "sha256":digest, "size_bytes":len(cache_bytes),
    })
    artifacts.patch("other-bucket-artifact", storage_source_id="different-bucket", object_key="models/shared-key")
    publications = ExternalPublicationRepository(app_module.DATA_DIR)
    legacy = publications.ensure_publication(project_id=project_id, algorithm=algorithm,
                                            version=next(row for row in algorithm["versions"] if row["id"] == "v5"))
    with closing(publications._connect()) as database:
        database.execute(
            """INSERT INTO external_model_artifacts(
                   artifact_id, publication_key, project_id, algorithm_id, version_id, target, file_name,
                   source_path, source_sha256, size_bytes, storage_source_id, object_key, created_at, updated_at
               ) VALUES ('historical-delivery-record', ?, ?, ?, 'v5', 'original', 'weight.onnx',
                   ?, ?, ?, 'source-fixture', 'shared-key', ?, ?)""",
            (legacy["publication_key"], project_id, algorithm_id, str(cache_file), digest, len(cache_bytes),
             app_module.now_iso(), app_module.now_iso()),
        )
        database.execute(
            """INSERT INTO external_model_artifacts(
                   artifact_id, publication_key, project_id, algorithm_id, version_id, target, file_name,
                   source_path, source_sha256, size_bytes, storage_source_id, object_key, created_at, updated_at
               ) SELECT 'historical-aliased-delivery', publication_key, project_id, algorithm_id, version_id, 'last',
                    'alias.onnx', source_path, source_sha256, size_bytes, 'same-bucket-alias',
                    'models/shared-key', created_at, updated_at
                   FROM external_model_artifacts WHERE artifact_id='historical-delivery-record'"""
        )
        database.commit()
    task_artifacts = app_module.shared_task_artifacts()
    task_artifacts.atomic_write_json("unfrozen-cache-reference", "request.json", {
        "algorithm_asset_id":algorithm_id, "base_model_reference":str(cache_file),
        "base_model_sha256":digest, "base_model_size_bytes":len(cache_bytes),
    })
    app_module.shared_task_repository().create(
        TaskRecord.new("unfrozen-cache-reference", project_id, TaskKind.TRAINING, "request.json", "fixture"),
        artifacts=task_artifacts,
    )

    base = f"/api/v12/projects/{project_id}/algorithms/{algorithm_id}"
    selection = {"action":"delete_version", "mode":"confirmed", "retirement_version_id":"v3",
                 "expected_current_version_id":"v5"}
    preflight = client.get(base + "/version-retirement/preflight", params=selection)
    assert preflight.status_code == 200, preflight.text
    report = preflight.json()
    assert report["retirement_version_id"] == "v3" and report["execution_enabled"] is False
    assert report["artifact_ids"] == ["artifact-v3"]
    assert report["unknown_object_evidence"][0]["catalog_candidates"] == 1
    assert report["unknown_object_evidence"][0]["legacy_publication_candidates"] == 1
    assert report["unknown_object_evidence"][0]["aliased_catalog_candidates"] == 1
    assert report["unknown_object_evidence"][0]["aliased_publication_candidates"] == 1
    assert "same-bucket-alias" not in preflight.text and "fixture.invalid" not in preflight.text
    assert "historical-delivery-record" not in preflight.text
    assert report["cache_reference_state"] == "UNKNOWN"
    references = report["cache_references"]
    assert {row["version_id"] for row in references if "version_id" in row} == {"v3","v5"}
    assert {"kind":"CROSS_PROJECT_ARTIFACT", "count":1} in references
    assert {"kind":"VERSION_WEIGHT_CACHE", "count":1} in references
    assert {"kind":"CROSS_PROJECT_WEIGHT_CACHE", "count":1} in references
    assert {"kind":"DOWNLOAD_LOCK_PRESENT", "count":1} in references
    assert not any(row.get("kind") in {"WEIGHT_DOWNLOAD_AUTHORIZED", "WEIGHT_DOWNLOAD_UNRESOLVED"} for row in references)
    assert not any(row.get("kind") == "FROZEN_TRAINING_CACHE" for row in references)
    assert all(identity not in preflight.text for identity in (
        other_project, "other-cache-artifact", "other-version", "foreign-matching-weight",
    ))
    open_catalog = app_module.algorithm_repository

    def unavailable_catalog(pid):
        if pid == other_project:
            raise OSError(f"Cannot read catalog {other_project}")
        return open_catalog(pid)

    with monkeypatch.context() as isolated:
        isolated.setattr(app_module, "algorithm_repository", unavailable_catalog)
        partial = client.get(base + "/version-retirement/preflight", params=selection)
    assert partial.status_code == 200 and other_project not in partial.text
    partial_report = partial.json()
    assert partial_report["cache_reference_state"] == "UNKNOWN"
    assert {"kind":"VERSION_WEIGHT_CACHE", "count":1} in partial_report["cache_references"]
    assert not any(row.get("kind") == "CROSS_PROJECT_WEIGHT_CACHE" for row in partial_report["cache_references"])
    assert any(item["code"] == "CACHE_EVIDENCE_UNAVAILABLE" and "目录无法核对" in item["detail"]
               for item in partial_report["blockers"])
    assert cache_file.read_bytes() == cache_bytes and lock.read_text(encoding="utf-8") == "fixture-held-lock"
    assert client.delete(base + "/versions/v3").status_code == 409
    assert client.post(base + "/versions/v3/rollback", json={"delete_current_version":True,
                                                             "expected_current_version_id":"v5"}).status_code == 409
    store, scope = open_retirement_mutation_store(path)
    pending = store.request_operation(
        **scope, algorithm_id=algorithm_id, action="delete_version", retirement_version_id="v3",
        expected_current_version_id="v5", request_fingerprint="isolated-operation", operation_id="retirement-fixture",
    )
    status = client.get(base + "/version-retirement/status").json()
    assert status["operation"]["operation_id"] == pending["operation_id"]
    assert status["operation"]["stage"] == "REQUESTED"
    assert "fence_token" not in status["operation"] and "lease_owner" not in status["operation"]
    another = _create_algorithm(client, project_id)["id"]
    foreign = client.get(f"/api/v12/projects/{project_id}/algorithms/{another}/version-retirement/status",
                         params={"operation_id":pending["operation_id"]})
    assert foreign.status_code == 404
    unchanged = app_module._algorithm_catalog_service().dependencies.repository(project_id).read_one(algorithm_id)
    assert unchanged["current_version_id"] == "v5"
    assert {row["id"] for row in unchanged["versions"]} == {"v5", "v3"}


def test_algorithm_list_projects_legacy_current_version_without_persisting_it(client, seeded_project):
    project_id, _ = seeded_project
    algorithm = _create_algorithm(client, project_id)
    _seed_versions(project_id, algorithm["id"], explicit_current=False)

    listed = client.get(f"/api/v12/projects/{project_id}/algorithms")

    assert listed.status_code == 200
    item = next(row for row in listed.json()["items"] if row["id"] == algorithm["id"])
    assert item["current_version_id"] == "v5"
    assert item["current_version_inferred"] is True
    raw = next(
        row for row in app_module.list_algorithm_assets(app_module.algorithms_file(project_id))
        if row["id"] == algorithm["id"]
    )
    assert raw.get("current_version_id") is None


def test_rollback_api_deletes_current_and_iteration_base_uses_target(client, seeded_project, monkeypatch):
    project_id, _ = seeded_project
    algorithm = _create_algorithm(client, project_id)
    _seed_versions(project_id, algorithm["id"])
    monkeypatch.setattr(app_module, "_v54_validate_iteration_artifact", lambda _path, _framework: True)

    response = client.post(
        f"/api/v12/projects/{project_id}/algorithms/{algorithm['id']}/versions/v3/rollback",
        json={"delete_current_version": True, "expected_current_version_id": "v5"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["current_version_id"] == "v3"
    assert response.json()["deleted_version_id"] == "v5"
    base = client.get(
        f"/api/v54/projects/{project_id}/algorithms/{algorithm['id']}/iteration-base?framework=ultralytics"
    )
    assert base.status_code == 200, base.text
    assert base.json()["base"]["version_id"] == "v3"
    stored = next(
        row for row in app_module.list_algorithm_assets(app_module.algorithms_file(project_id))
        if row["id"] == algorithm["id"]
    )
    assert stored["current_version_id"] == "v3"
    assert {row["id"] for row in stored["versions"]} == {"v3"}

    test_models = client.get(
        f"/api/v12/projects/{project_id}/test_models?probe_optional=false"
    )
    assert test_models.status_code == 200, test_models.text
    algorithm_test_models = [
        row for row in test_models.json()["items"]
        if row.get("algorithm_id") == algorithm["id"]
    ]
    assert [row["version_id"] for row in algorithm_test_models] == ["v3"]
    assert algorithm_test_models[0]["is_current_version"] is True

    deploy_sources = client.get(
        f"/api/v39/projects/{project_id}/deploy/source-models"
    )
    assert deploy_sources.status_code == 200, deploy_sources.text
    algorithm_deploy_sources = [
        row for row in deploy_sources.json()["items"]
        if row.get("algorithm_id") == algorithm["id"]
    ]
    assert [row["version_id"] for row in algorithm_deploy_sources] == ["v3"]
    assert algorithm_deploy_sources[0]["is_current_version"] is True


def test_rollback_and_delete_preflight_blocks_active_conversion_before_pointer_change(client, seeded_project):
    project_id, _ = seeded_project
    algorithm = _create_algorithm(client, project_id)
    _seed_versions(project_id, algorithm["id"])
    job_dir = app_module.deploy_root(project_id) / "jobs" / "active-conversion"
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "job.json").write_text(
        json.dumps({
            "id": "active-conversion",
            "status": "running",
            "source_id": f"version::{algorithm['id']}::v5",
            "source_meta": {"algorithm_id": algorithm["id"], "version_id": "v5"},
        }),
        encoding="utf-8",
    )

    response = client.post(
        f"/api/v12/projects/{project_id}/algorithms/{algorithm['id']}/versions/v3/rollback",
        json={"delete_current_version": True, "expected_current_version_id": "v5"},
    )

    assert response.status_code == 409
    assert response.json()["code"] == "ALGORITHM_VERSION_IN_USE"
    stored = next(
        row for row in app_module.list_algorithm_assets(app_module.algorithms_file(project_id))
        if row["id"] == algorithm["id"]
    )
    assert stored["current_version_id"] == "v5"
    assert {row["id"] for row in stored["versions"]} == {"v3", "v5"}


def test_rollback_and_delete_blocks_active_rknn_board_validation_by_conversion_lineage(
    client, seeded_project,
):
    project_id, _ = seeded_project
    algorithm = _create_algorithm(client, project_id)
    _seed_versions(project_id, algorithm["id"])

    conversion_id = f"convert-{uuid.uuid4().hex[:8]}"
    conversion_dir = app_module.deploy_root(project_id) / "jobs" / conversion_id
    artifacts_dir = conversion_dir / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    model = artifacts_dir / "model_rk3568.rknn"
    model.write_bytes(b"rknn-model")
    (conversion_dir / "job.json").write_text(
        json.dumps({
            "id": conversion_id,
            "status": "done",
            "source_id": f"version::{algorithm['id']}::v5",
            "source_trace": {
                "algorithm_id": algorithm["id"],
                "version_id": "v5",
            },
            "target": "rockchip",
            "params": {"chip": "rk3568", "precision": "fp16"},
        }),
        encoding="utf-8",
    )

    task_id = f"board-{uuid.uuid4().hex[:8]}"
    app_module.shared_task_artifacts().atomic_write_json(
        task_id,
        "request.json",
        {
            "execution_mode": "agent",
            "framework": "rknn",
            "runtime_format": "rknn",
            "source_conversion_job_id": conversion_id,
            "model_path": str(model),
            "remote_execution": {
                "version": 1,
                "task_kind": "DEPLOYMENT_TEST",
                "transport": "object-storage-v1",
                "deployment": {
                    "runtime_format": "rknn",
                    "board": {
                        "conversion_job_id": conversion_id,
                        "chip": "rk3568",
                    },
                },
            },
        },
    )
    app_module.shared_task_repository().create(
        app_module.TaskRecord.new(
            task_id,
            project_id,
            app_module.TaskKind.DEPLOYMENT_TEST,
            "request.json",
            "deployment-rknn-board:rk3568",
            required_capabilities=("agent.remote",),
        ),
        artifacts=app_module.shared_task_artifacts(),
    )

    response = client.post(
        f"/api/v12/projects/{project_id}/algorithms/{algorithm['id']}/versions/v3/rollback",
        json={"delete_current_version": True, "expected_current_version_id": "v5"},
    )

    assert response.status_code == 409, response.text
    assert response.json()["code"] == "ALGORITHM_VERSION_IN_USE"
    assert "板端验证" in response.json()["detail"]
    stored = next(
        row for row in app_module.list_algorithm_assets(app_module.algorithms_file(project_id))
        if row["id"] == algorithm["id"]
    )
    assert stored["current_version_id"] == "v5"
    assert {row["id"] for row in stored["versions"]} == {"v3", "v5"}


def test_rollback_and_delete_removes_only_owned_version_folder_and_keeps_training_history(client, seeded_project):
    project_id, _ = seeded_project
    algorithm = _create_algorithm(client, project_id)
    v5, _ = _seed_versions(project_id, algorithm["id"])
    history_dir = app_module.project_dir(project_id) / "jobs" / "historical-training"
    history_dir.mkdir(parents=True, exist_ok=True)
    history_file = history_dir / "job.json"
    history_file.write_text(
        json.dumps({"id": "historical-training", "status": "done", "asset_algorithm_id": algorithm["id"], "base_version_id": "v5"}),
        encoding="utf-8",
    )

    response = client.post(
        f"/api/v12/projects/{project_id}/algorithms/{algorithm['id']}/versions/v3/rollback",
        json={"delete_current_version": True, "expected_current_version_id": "v5"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["action"] == "rollback_and_delete"
    assert body["cleanup_status"] == "cleanup_completed"
    assert not Path(v5["stored_path"]).parent.exists()
    assert history_file.exists()
    stored = next(
        row for row in app_module.list_algorithm_assets(app_module.algorithms_file(project_id))
        if row["id"] == algorithm["id"]
    )
    assert stored["current_version_id"] == "v3"
    assert [row["id"] for row in stored["versions"]] == ["v3"]
    assert stored["version_operations"][-1]["cleanup_status"] == "cleanup_completed"


def test_rollback_retires_rknn_board_result_output_with_legacy_upload_evidence(
    client, seeded_project, monkeypatch,
):
    project_id, _ = seeded_project
    algorithm = _create_algorithm(client, project_id)
    _seed_versions(project_id, algorithm["id"])

    task_id = f"board-retire-{uuid.uuid4().hex[:8]}"
    generation = 2
    source_id = "remote-models"
    result_bytes = b"board-result-image"
    result_sha = hashlib.sha256(result_bytes).hexdigest()
    result_key = (
        f"remote-execution/{project_id}/{task_id}/"
        f"rknn-board-output/generation-{generation}/result.jpg"
    )

    class FakeMetadata:
        size_bytes = len(result_bytes)
        sha256 = result_sha

    class FakeProvider:
        def __init__(self):
            self.objects = {result_key}
            self.deleted = []

        def exists(self, key):
            return str(key) in self.objects

        def stat(self, key):
            assert str(key) == result_key
            return FakeMetadata()

        def delete(self, key):
            self.deleted.append(str(key))
            self.objects.discard(str(key))

    provider = FakeProvider()
    monkeypatch.setattr(
        app_module,
        "_version_cleanup_storage_provider",
        lambda pid, ref: provider,
    )

    conversion_id = f"convert-retire-{uuid.uuid4().hex[:8]}"
    job_dir = app_module.deploy_root(project_id) / "jobs" / conversion_id
    artifacts_dir = job_dir / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    verification = {
        "task_id": task_id,
        "execution_generation": generation,
        "node_id": "rk3568-board-01",
        "chip": "rk3568",
        "engine": "rknn-lite2",
        "model_sha256": "b" * 64,
        "model_size_bytes": 123,
        "input": {
            "file_name": "verify.jpg",
            "sha256": "c" * 64,
            "size_bytes": 456,
        },
        # Legacy pre-42.24.101 evidence intentionally lacks size/SHA256 here.
        "result_output_storage": {
            "storage_source_id": source_id,
            "object_key": result_key,
            "file_name": "result.jpg",
            "content_type": "image/jpeg",
        },
    }
    job = {
        "id": conversion_id,
        "status": "done",
        "source_id": f"version::{algorithm['id']}::v5",
        "source_trace": {
            "algorithm_id": algorithm["id"],
            "version_id": "v5",
        },
        "target": "rockchip",
        "params": {"chip": "rk3568", "precision": "fp16"},
        "hardware_verified": True,
        "validation_status": "hardware_verified",
        "hardware_verification": verification,
        "outputs": [],
    }
    (job_dir / "job.json").write_text(json.dumps(job), encoding="utf-8")
    (artifacts_dir / "manifest.json").write_text(
        json.dumps({
            "status": "hardware_verified",
            "hardware_verified": True,
            "hardware_verification": verification,
        }),
        encoding="utf-8",
    )
    app_module.shared_task_artifacts().atomic_write_json(
        task_id,
        f"remote-results/{generation}/upload.json",
        {
            "execution_generation": generation,
            "storage_ref": {
                "storage_source_id": source_id,
                "object_key": result_key,
                "file_name": "result.jpg",
            },
            "sha256": result_sha,
            "size_bytes": len(result_bytes),
        },
    )

    response = client.post(
        f"/api/v12/projects/{project_id}/algorithms/{algorithm['id']}/versions/v3/rollback",
        json={"delete_current_version": True, "expected_current_version_id": "v5"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["cleanup_status"] == "cleanup_completed"
    assert provider.deleted == [result_key]
    assert not provider.exists(result_key)
    assert any(result_key in target for target in body["cleanup_targets"])

    retired_job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    retired_ref = retired_job["hardware_verification"]["result_output_storage"]
    assert retired_ref["available"] is False
    assert retired_ref["sha256"] == result_sha
    assert retired_ref["size_bytes"] == len(result_bytes)
    assert retired_ref["deleted_with_version_at"]
    assert retired_job["source_version_status"] == "deleted"

    retired_manifest = json.loads(
        (artifacts_dir / "manifest.json").read_text(encoding="utf-8")
    )
    manifest_ref = retired_manifest["hardware_verification"]["result_output_storage"]
    assert manifest_ref["available"] is False
    assert manifest_ref["sha256"] == result_sha
    assert manifest_ref["size_bytes"] == len(result_bytes)
    assert retired_manifest["hardware_verification"]["task_id"] == task_id


def test_direct_delete_api_rejects_current_version(client, seeded_project):
    project_id, _ = seeded_project
    algorithm = _create_algorithm(client, project_id)
    _seed_versions(project_id, algorithm["id"])

    response = client.delete(
        f"/api/v12/projects/{project_id}/algorithms/{algorithm['id']}/versions/v5"
    )

    assert response.status_code == 409
    assert response.json()["code"] == "ALGORITHM_CURRENT_VERSION_DELETE_FORBIDDEN"


def test_rollback_delete_preserves_directory_used_by_target_version(client, seeded_project):
    project_id, _ = seeded_project
    algorithm = _create_algorithm(client, project_id)
    v5, v3 = _seed_versions(project_id, algorithm["id"])
    shared_root = Path(v5["stored_path"]).parent
    target_model = shared_root / "target-v3.pt"
    target_model.write_bytes(b"target-v3")
    rows = app_module.list_algorithm_assets(app_module.algorithms_file(project_id))
    stored_algorithm = next(row for row in rows if row["id"] == algorithm["id"])
    next(row for row in stored_algorithm["versions"] if row["id"] == "v3")["stored_path"] = str(target_model)
    save_algorithms(app_module.algorithms_file(project_id), rows)

    response = client.post(
        f"/api/v12/projects/{project_id}/algorithms/{algorithm['id']}/versions/v3/rollback",
        json={"delete_current_version": True, "expected_current_version_id": "v5"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["cleanup_status"] == "cleanup_failed"
    assert shared_root.exists()
    assert target_model.exists()



def test_rollback_cleanup_failure_can_retry_without_recreating_deleted_version(
    client, seeded_project, monkeypatch,
):
    project_id, _ = seeded_project
    algorithm = _create_algorithm(client, project_id)
    _seed_versions(project_id, algorithm["id"])
    calls = {"artifacts": 0, "publications": 0}

    def purge_version(_self, pid, aid, vid):
        assert (pid, aid, vid) == (project_id, algorithm["id"], "v5")
        calls["artifacts"] += 1
        if calls["artifacts"] == 1:
            raise PermissionError("temporary object delete failure")
        return {"artifacts_deleted": 1, "remote_objects_deleted": 1}

    def delete_publication_version(_self, pid, aid, vid, **_kwargs):
        assert (pid, aid, vid) == (project_id, algorithm["id"], "v5")
        calls["publications"] += 1
        return {
            "publications_deleted": 1,
            "legacy_artifacts_deleted": 0,
            "artifact_mappings_deleted": 1,
        }

    monkeypatch.setattr(app_module.ModelArtifactService, "purge_version", purge_version)
    monkeypatch.setattr(
        app_module.ExternalPublicationRepository,
        "delete_version",
        delete_publication_version,
    )

    first = client.post(
        f"/api/v12/projects/{project_id}/algorithms/{algorithm['id']}/versions/v3/rollback",
        json={"delete_current_version": True, "expected_current_version_id": "v5"},
    )
    assert first.status_code == 200, first.text
    first_body = first.json()
    assert first_body["cleanup_status"] == "cleanup_failed"
    assert calls == {"artifacts": 1, "publications": 0}

    stored = next(
        row for row in app_module.list_algorithm_assets(app_module.algorithms_file(project_id))
        if row["id"] == algorithm["id"]
    )
    assert [row["id"] for row in stored["versions"]] == ["v3"]
    operation = stored["version_operations"][-1]
    assert operation["cleanup_version"]["id"] == "v5"
    operation_id = operation["id"]

    history_path = f"/api/v12/projects/{project_id}/algorithms/{algorithm['id']}/version-operations"
    history = client.get(history_path, params={"limit": 1})
    assert history.status_code == 200, history.text
    history_row, = history.json()["items"]
    assert history_row["id"] == operation_id
    assert history_row["deleted_version_id"] == "v5"
    assert history_row["cleanup_status"] == "cleanup_failed"
    assert "cleanup_version" not in history_row

    retried = client.post(
        f"/api/v12/projects/{project_id}/algorithms/{algorithm['id']}/version-operations/{operation_id}/retry-cleanup"
    )
    assert retried.status_code == 200, retried.text
    assert retried.json()["cleanup_status"] == "cleanup_completed"
    assert retried.json()["already_completed"] is False
    assert client.get(history_path).json()["items"][0]["cleanup_status"] == "cleanup_completed"
    assert calls == {"artifacts": 2, "publications": 1}

    repeated = client.post(
        f"/api/v12/projects/{project_id}/algorithms/{algorithm['id']}/version-operations/{operation_id}/retry-cleanup"
    )
    assert repeated.status_code == 200, repeated.text
    assert repeated.json()["cleanup_status"] == "cleanup_completed"
    assert repeated.json()["already_completed"] is True
    assert calls == {"artifacts": 2, "publications": 1}


def test_rollback_cleanup_purges_deleted_version_delivery_state_only(
    client, seeded_project, monkeypatch,
):
    project_id, _ = seeded_project
    algorithm = _create_algorithm(client, project_id)
    _seed_versions(project_id, algorithm["id"])
    monkeypatch.setattr(
        app_module, "_v54_validate_iteration_artifact",
        lambda _path, _framework: True,
    )

    calls = {"artifacts": [], "publications": []}

    def purge_version(_self, pid, aid, vid):
        calls["artifacts"].append((pid, aid, vid))
        return {"artifacts_deleted": 2, "remote_objects_deleted": 2}

    def delete_publication_version(_self, pid, aid, vid, **_kwargs):
        calls["publications"].append((pid, aid, vid))
        return {
            "publications_deleted": 1,
            "legacy_artifacts_deleted": 0,
            "artifact_mappings_deleted": 2,
        }

    monkeypatch.setattr(
        app_module.ModelArtifactService,
        "purge_version",
        purge_version,
    )
    monkeypatch.setattr(
        app_module.ExternalPublicationRepository,
        "delete_version",
        delete_publication_version,
    )

    response = client.post(
        f"/api/v12/projects/{project_id}/algorithms/{algorithm['id']}/versions/v3/rollback",
        json={
            "delete_current_version": True,
            "expected_current_version_id": "v5",
        },
    )

    assert response.status_code == 200, response.text
    assert response.json()["cleanup_status"] == "cleanup_completed"
    assert calls["artifacts"] == [(project_id, algorithm["id"], "v5")]
    assert calls["publications"] == [(project_id, algorithm["id"], "v5")]
    stored = next(
        row
        for row in app_module.list_algorithm_assets(
            app_module.algorithms_file(project_id)
        )
        if row["id"] == algorithm["id"]
    )
    assert stored["current_version_id"] == "v3"
    assert [row["id"] for row in stored["versions"]] == ["v3"]
