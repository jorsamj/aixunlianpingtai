"""R9-01/R9-02: the real SQLite usage contract for independent evaluation.

These cases use the real ``TrainingMaterialUsage`` owner against a real Task
database. Fake usage objects can prove that a method was called; they cannot prove
that Test exposure evidence was written, that it survives terminal states, or that
the material is afterwards protected from training use.
"""
from __future__ import annotations

import hashlib
import io
import uuid

from pathlib import Path

import pytest
from PIL import Image

from platform_core.model_evaluation import freeze_plan, normalize_params, qualify_selection
from platform_core.model_evaluation_service import (
    ModelEvaluationDependencies,
    ModelEvaluationService,
    read_plan,
    write_plan,
)
from platform_core.model_evaluation_tasks import ModelEvaluationHandler, open_store
from platform_core.task_runtime import ArtifactStore, TaskKind, TaskRecord, TaskRepository, TaskStatus
from platform_core.task_runtime.models import utc_now
from platform_core.training_material_usage import TrainingMaterialUsage
from platform_core.training_selection_reference import freeze_selection

BOX = {"label": "smoke", "x": 4.0, "y": 3.0, "w": 10.0, "h": 8.0}
LABELS = [{"class_id": 0, "code": "smoke"}]


def _image_bytes(color=(180, 40, 40)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (32, 24), color).save(buffer, format="JPEG")
    return buffer.getvalue()


class _Materials:
    def __init__(self, rows):
        self.rows = {str(row["id"]): row for row in rows}

    def get_many(self, image_ids):
        return [self.rows[value] for value in image_ids if value in self.rows]


class _Annotations:
    def __init__(self, records):
        self.records = {str(key): value for key, value in records.items()}

    def get_many(self, image_ids):
        return {value: self.records[value] for value in image_ids if value in self.records}


def _material(image_id: str, data: bytes) -> dict:
    return {"id": image_id, "filename": f"{image_id}.jpg",
            "content_sha256": hashlib.sha256(data).hexdigest(),
            "size_bytes": len(data), "width": 32, "height": 24}


def _seed_models(tmp_path, versions, *, project_id="p", algorithm_id="a"):
    from platform_core.algorithm_sql_store import AlgorithmSqlStore

    model_dir = tmp_path / "models"
    model_dir.mkdir(parents=True, exist_ok=True)
    seeded = []
    for version in versions:
        version_id = str(version["id"])
        path = model_dir / f"{version_id}.pt"
        path.write_bytes(b"weights-" + version_id.encode() * 8)
        seeded.append({
            "id": version_id, "version_name": version_id, "framework": "ultralytics",
            "model_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "stored_path": str(path), "training_status": "SUCCEEDED",
            "version_no": f"{len(seeded) + 1}.0.0",
        })
    store = AlgorithmSqlStore(tmp_path / "projects" / project_id / "algorithms.json")
    store.ensure_ready()
    store.replace_all([{"id": algorithm_id, "name": "A", "source_type": "LOCAL",
                        "current_version_id": seeded[-1]["id"], "versions": seeded}])
    return seeded


def _deps(tmp_path, *, materials, annotations, algorithm, usage, tasks, artifacts):
    return ModelEvaluationDependencies(
        data_dir=lambda: tmp_path,
        project_dir=lambda pid: tmp_path / "projects" / pid,
        read_algorithm=lambda _pid, _aid: algorithm,
        task_repository=lambda: tasks,
        task_artifacts=lambda: artifacts,
        store=lambda: open_store(tmp_path),
        material_repository=lambda _pid: materials,
        annotation_repository=lambda _pid: annotations,
        usage_index=lambda: usage,
        authorize_project=lambda _pid: None,
        now=utc_now,
        inspect_labels=lambda _path: {"labels": list(LABELS)},
        resolve_ancestry=lambda _pid, _aid, _ids: {"ancestry": [],
                                                   "unknown_parent_version_ids": [],
                                                   "cycle_evidence": [], "complete": True},
    )


def _workspace(tmp_path):
    tasks_db = tmp_path / "task_runtime" / "tasks.sqlite3"
    tasks_db.parent.mkdir(parents=True, exist_ok=True)
    return (TaskRepository(tasks_db), ArtifactStore(tmp_path / "artifacts"),
            TrainingMaterialUsage(tasks_db))


def _plan(tmp_path, materials, annotations, versions):
    qualification = qualify_selection(
        materials=materials, annotations=annotations, usage=_EmptyUsage(),
        project_id="p", algorithm_id="a", image_ids=["m1", "m2"],
    )
    plan = freeze_plan(
        project_id="p", algorithm={"id": "a", "name": "A"}, versions=versions,
        version_class_labels={str(row["id"]): list(LABELS) for row in versions},
        selection_ref="trainselection_" + "0" * 32, evaluation_name="现场复核", description="",
        params=normalize_params("blind_detection_v1", 0.25, [0.5]),
        qualification=qualification, annotations=annotations, materials=materials,
        created_at=utc_now(),
    )
    write_plan(tmp_path, plan)
    return plan


class _EmptyUsage:
    def query_filter(self, _pid, _aid, rows, **_kwargs):
        return {"revision": 0, "coverage": "complete", "index_health": "ok",
                "by_image_id": {str(row["id"]): {"excluded": False, "state": "unused",
                                                 "history_scope_complete": True,
                                                 "benchmark_protected": False} for row in rows}}


class _Context:
    def __init__(self, task, artifacts, payload):
        self.task = task
        self.artifacts = artifacts
        self._payload = payload
        self.cancelled = False

    def heartbeat(self, **_kwargs):
        return None

    def cancel_requested(self):
        return self.cancelled

    def assert_current_execution(self):
        return None


class _PayloadRead:
    def __init__(self, data):
        self.data = data


class _Artifacts(ArtifactStore):
    def __init__(self, root, payload):
        super().__init__(root)
        self._payload = payload

    def read_payload_version(self, _task_id, _ref):
        return _PayloadRead(self._payload)


def _task_row(tmp_path, tasks_db, task_id):
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(str(tasks_db))) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute("SELECT status FROM tasks WHERE task_id=?", (task_id,)).fetchone()
    return str(row["status"]) if row else ""


def _evidence(tmp_path, usage, task_id):
    index = usage.query_index("p", "a")
    return {row["image_id"]: int(row["evidence"]) for row in index["records"]
            if row["task_id"] == task_id and row["role"] == "test"}


def test_real_usage_registers_test_exposure_and_protects_the_material(tmp_path):
    data = _image_bytes()
    materials = _Materials([_material("m1", data), _material("m2", data)])
    annotations = _Annotations({"m1": {"annotation_state": "annotated", "boxes": [BOX]},
                                "m2": {"annotation_state": "annotated", "boxes": [BOX]}})
    versions = _seed_models(tmp_path, [{"id": "v1"}])
    tasks, artifacts, usage = _workspace(tmp_path)
    plan = _plan(tmp_path, materials, annotations, versions)
    algorithm = {"id": "a", "name": "A", "current_version_id": "v1", "versions": versions}

    # Admission reserves the test role through the real usage owner.
    service = ModelEvaluationService(_deps(
        tmp_path, materials=materials, annotations=annotations, algorithm=algorithm,
        usage=usage, tasks=tasks, artifacts=artifacts,
    ))
    from types import SimpleNamespace

    context = {"project_id": "p", "algorithm_id": "a", "role": "test",
               "history_policy": "new_for_algorithm", "revisions": ["1"], "contract": "c",
               "legacy_contract": "l", "contract_schema": 2}
    selection = freeze_selection(tmp_path, context, ["m1", "m2"], request_id=str(uuid.uuid4()))
    created_payload = SimpleNamespace(
        name="现场复核", description="", version_ids=["v1"], selection_ref=selection["selection_ref"],
        protocol="blind_detection_v1", operating_conf=0.25, iou_thresholds=[0.5],
        request_id=str(uuid.uuid4()),
    )
    # The user confirms the exact previewed scope before the submit.
    created_payload.preview_digest = service.preview_eligibility(
        "p", "a", ["v1"], selection["selection_ref"], protocol="blind_detection_v1",
        operating_conf=0.25, iou_thresholds=[0.5], name="现场复核",
    )["preview_digest"]
    created = service.create("p", "a", created_payload, operator="tester")
    task_id = created["evaluations"][0]["task_id"]
    evaluation_id = created["evaluations"][0]["evaluation_id"]

    # The reservation is a selected-only (evidence 0) test claim at this point.
    assert _evidence(tmp_path, usage, task_id) == {"m1": 0, "m2": 0}

    handler = ModelEvaluationHandler(
        tmp_path,
        materialize=lambda _row: _resolved(tmp_path, data),
        predictor=lambda _p: (lambda _i: [{"class_id": 0, "confidence": 0.9,
                                           "box": [4.0, 3.0, 14.0, 11.0]}]),
        usage=usage,
    )
    payload = {"evaluation_id": evaluation_id, "plan_digest": plan["plan_digest"], "version_id": "v1"}
    task = tasks.get(task_id)
    handler_context = _Context(task, _Artifacts(tmp_path / "artifacts", payload), payload)

    # Cancelled before any inference: no observed test exposure may be recorded.
    handler_context.cancelled = True
    assert handler.run(handler_context)[0] is TaskStatus.CANCELLED
    assert _evidence(tmp_path, usage, task_id) == {"m1": 0, "m2": 0}

    # A fresh run (different evaluation identity) performs the real observation.
    second = service.create("p", "a", SimpleNamespace(
        **{**created_payload.__dict__, "request_id": str(uuid.uuid4())},
    ), operator="tester")
    evaluation_id = second["evaluations"][0]["evaluation_id"]
    task_id = second["evaluations"][0]["task_id"]
    payload = {"evaluation_id": evaluation_id, "plan_digest": plan["plan_digest"], "version_id": "v1"}
    handler_context = _Context(tasks.get(task_id), _Artifacts(tmp_path / "artifacts", payload), payload)
    assert handler.run(handler_context)[0] is TaskStatus.SUCCEEDED
    assert _evidence(tmp_path, usage, task_id) == {"m1": 2, "m2": 2}

    # The material is now protected from training use for this algorithm.
    protected = usage.query_filter(
        "p", "a", [{"id": "m1", "content_sha256": materials.rows["m1"]["content_sha256"]}],
        role="train",
    )
    assert protected["by_image_id"]["m1"]["excluded"] is True

    # Terminal states never erase the observation.
    store = open_store(tmp_path)
    store.finish(evaluation_id, task_id=task_id, attempt=task.attempt, status="FAILED", error="late")
    assert _evidence(tmp_path, usage, task_id) == {"m1": 2, "m2": 2}
    tasks.request_cancel(task_id)
    tasks.delete_terminal(task_id, project_id="p", kind=TaskKind.MODEL_EVALUATION)
    assert _evidence(tmp_path, usage, task_id) == {"m1": 2, "m2": 2}


def _resolved(tmp_path, data):
    class Resolved:
        path = tmp_path / "source.jpg"
        content_sha256 = hashlib.sha256(data).hexdigest()

    Resolved.path.write_bytes(data)
    return Resolved()
