"""EVAL-01/EVAL-02: qualification, frozen plan, durable runs and one real execution."""
from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import uuid

from contextlib import closing
from pathlib import Path

import pytest
from PIL import Image

from platform_core.model_evaluation import (
    ASSUMED_UNSEEN,
    VERIFIED_INDEPENDENT,
    canonical_digest,
    confirmation_digest,
    freeze_plan,
    normalize_params,
    qualify_selection,
    report_content_digest,
)
from platform_core.model_evaluation_service import (
    ModelEvaluationDependencies,
    ModelEvaluationService,
    read_plan,
    write_plan,
)
from platform_core.model_evaluation_store import ModelEvaluationStore
from platform_core.model_evaluation_tasks import ModelEvaluationHandler, open_store
from platform_core.task_runtime import ArtifactStore, TaskKind, TaskRepository, TaskStatus
from platform_core.task_runtime.models import utc_now
from platform_core.training_selection_reference import freeze_selection
from platform_core.training_evaluation import build_evaluation_truth


# ------------------------------------------------------------------ fixtures
def _image_bytes(color=(200, 30, 30)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (32, 24), color).save(buffer, format="JPEG")
    return buffer.getvalue()


class FakeMaterials:
    """Real MaterialRepository owner over an isolated database.

    The evaluation admission path now consults the real negative-pool owner
    (`open_negative_pool(...).restricted_identity`), so a dict-only double would
    hide that check. The fixture therefore keeps the same small API the tests
    use, backed by the real repository and its real (empty) pool.
    """

    def __init__(self, rows):
        import tempfile
        from platform_core.material_repository import MaterialRepository

        self.rows = {str(row["id"]): row for row in rows}
        self.repository = MaterialRepository(Path(tempfile.mkdtemp(prefix="meval-materials-")))
        self.repository.upsert_many([
            {
                "storage_source_id": "default_local",
                "storage_type": "local",
                "object_key": f"uploads/{row['id']}.jpg",
                "processing_status": "processed",
                "created_at": "2026-01-01T00:00:00+00:00",
                **row,
            }
            for row in self.rows.values()
        ])

    def get_many(self, image_ids):
        return self.repository.get_many(list(image_ids))

    def _connect(self):
        return self.repository._connect()


class FakeAnnotations:
    def __init__(self, records):
        self.records = {str(key): value for key, value in records.items()}

    def get_many(self, image_ids):
        return {value: self.records[value] for value in image_ids if value in self.records}


class FakeUsage:
    def __init__(self, by_image_id, *, coverage="complete"):
        self.by_image_id = by_image_id
        self.coverage = coverage
        self.selected = []
        self.executed = []
        self.conflict = None

    def ensure_schema_ready(self):
        return None

    def record_selected(self, project_id, algorithm_id, task_id, snapshot, **kwargs):
        if self.conflict:
            raise ValueError(self.conflict)
        self.selected.append({"task_id": task_id, "snapshot": snapshot, **kwargs})

    def record_selected_in(self, connection, project_id, algorithm_id, task_id, snapshot, **kwargs):
        # The fake joins the caller's transaction the same way the real owner does.
        assert connection is not None
        return self.record_selected(project_id, algorithm_id, task_id, snapshot, **kwargs)

    def record_execution(self, task_id, **kwargs):
        self.executed.append({"task_id": task_id, **kwargs})

    def query_filter(self, project_id, algorithm_id, rows, *, role="test", **kwargs):
        base = {"excluded": False, "state": "unused", "history_scope_complete": True,
                "benchmark_protected": False}
        by_id = {str(row["id"]): {**base, **self.by_image_id.get(str(row["id"]), {})}
                 for row in rows}
        return {"revision": 7, "coverage": self.coverage,
                "index_health": getattr(self, "index_health", "healthy"),
                "by_image_id": by_id,
                "excluded_image_ids": [key for key, value in by_id.items() if value["excluded"]],
                "unknown_image_ids": [key for key, value in by_id.items() if value["state"] == "unknown"]}


def _material(image_id: str, data: bytes, *, width=32, height=24):
    return {
        "id": image_id, "filename": f"{image_id}.jpg", "content_sha256": hashlib.sha256(data).hexdigest(),
        "size_bytes": len(data), "width": width, "height": height,
    }


def _annotated(boxes):
    return {"annotation_state": "annotated", "boxes": boxes}


BOX = {"label": "smoke", "x": 4.0, "y": 3.0, "w": 10.0, "h": 8.0}


def _model_labels(*codes):
    """Model class identity in a deliberately non-alphabetical order."""
    return [{"class_id": index, "code": code} for index, code in enumerate(codes)]


# smoke=0, fire=1 (alphabetical would be fire=0), plus an unused extra class.
MODEL_LABELS = _model_labels("smoke", "fire", "person")


def _labels_for(versions):
    return {str(version["id"]): list(MODEL_LABELS) for version in versions}


def _seed_models(tmp_path, versions, *, project_id="p", algorithm_id="a"):
    """Write real weight files and register them in the authoritative store.

    FIX-03 verifies the frozen digest before loading, so the fixtures must be real
    bytes with a real sha256, and the version must exist in the algorithm store.
    """
    from platform_core.algorithm_sql_store import AlgorithmSqlStore

    model_dir = tmp_path / "models"
    model_dir.mkdir(parents=True, exist_ok=True)
    seeded = []
    for version in versions:
        version_id = str(version["id"])
        path = model_dir / f"{version_id}.pt"
        path.write_bytes(b"weights-" + version_id.encode() * 8)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        seeded.append({
            "id": version_id, "version_name": version.get("version_name") or version_id,
            "framework": version.get("framework") or "ultralytics",
            "model_sha256": digest, "stored_path": str(path),
            "training_status": "SUCCEEDED", "version_no": f"{len(seeded) + 1}.0.0",
            **({"label_schema": version["label_schema"]} if version.get("label_schema") else {}),
        })
    store = AlgorithmSqlStore(tmp_path / "projects" / project_id / "algorithms.json")
    store.ensure_ready()
    store.replace_all([{
        "id": algorithm_id, "name": "A", "source_type": "LOCAL",
        "current_version_id": seeded[-1]["id"], "versions": seeded,
    }])
    return seeded


def _qualification(materials, annotations, usage, ids, *, algorithm_id="a"):
    return qualify_selection(
        materials=materials, annotations=annotations, usage=usage,
        project_id="p", algorithm_id=algorithm_id, image_ids=ids,
    )


# -------------------------------------------------------------- qualification
def test_formal_states_decide_eligibility_and_never_guess():
    data = _image_bytes()
    materials = FakeMaterials([_material("m1", data), _material("m2", data), _material("m3", data)])
    annotations = FakeAnnotations({
        "m1": _annotated([BOX]),
        "m2": {"annotation_state": "confirmed_empty", "boxes": []},
        "m3": {"annotation_state": "unannotated", "boxes": []},
    })
    usage = FakeUsage({})
    result = _qualification(materials, annotations, usage, ["m1", "m2", "m3", "m1"])
    assert result["counts"] == {
        "selected": 4, "unique": 3, "legal_positive": 1, "legal_negative": 1,
        "excluded_historical_exposure": 0, "excluded_unqualified": 1,
        "assumed_unseen": 0, "final_evaluation_set": 2,
    }
    assert result["eligible_image_ids"] == ["m1", "m2"]
    assert result["historical_independence"] == VERIFIED_INDEPENDENT


def test_history_exposure_and_unknown_history_keep_their_own_meaning():
    data = _image_bytes()
    materials = FakeMaterials([_material("m1", data), _material("m2", data)])
    annotations = FakeAnnotations({"m1": _annotated([BOX]), "m2": _annotated([BOX])})
    usage = FakeUsage({"m1": {"excluded": True, "state": "used", "history_scope_complete": True},
                       "m2": {"excluded": False, "state": "unknown", "history_scope_complete": False}})
    result = _qualification(materials, annotations, usage, ["m1", "m2"])
    assert result["historically_exposed_image_ids"] == ["m1"]
    assert result["historical_independence"] == ASSUMED_UNSEEN
    assert result["eligible_image_ids"] == ["m2"]


def test_unknown_material_is_reported_not_silently_dropped():
    materials = FakeMaterials([_material("m1", _image_bytes())])
    annotations = FakeAnnotations({"m1": _annotated([BOX])})
    result = _qualification(materials, annotations, FakeUsage({}), ["m1", "ghost"])
    assert result["missing_material_ids"] == ["ghost"]
    assert result["eligible_image_ids"] == ["m1"]


# ------------------------------------------------------------------- freezing
def test_the_frozen_plan_binds_benchmark_identity_and_is_stable():
    data = _image_bytes()
    materials = FakeMaterials([_material("m1", data), _material("m2", data)])
    annotations = FakeAnnotations({
        "m1": _annotated([BOX, {"label": "fire", "x": 1.0, "y": 2.0, "w": 4.0, "h": 6.0}]),
        "m2": {"annotation_state": "confirmed_empty", "boxes": []},
    })
    qualification = _qualification(materials, annotations, FakeUsage({}), ["m1", "m2"])
    versions = [{"id": "v1", "version_name": "V1", "framework": "ultralytics",
                 "model_sha256": "a" * 64, "stored_path": "/models/v1.pt"}]
    params = normalize_params("blind_detection_v1", 0.25, [0.5, 0.75])
    plan = freeze_plan(
        project_id="p", algorithm={"id": "a", "name": "烟火判断"}, versions=versions,
        version_class_labels=_labels_for(versions),
        selection_ref="trainselection_" + "0" * 32, evaluation_name="现场复核",
        description="", params=params, qualification=qualification,
        annotations=annotations, materials=materials, created_at="2026-12-05T00:00:00+00:00",
    )
    assert plan["benchmark_scope"]["binding_level"] == "bundle_verified"
    assert plan["benchmark_scope"]["test_image_count"] == 2
    # Codes are frozen as codes; the ids belong to the model, not to a sort order.
    assert plan["ground_truth_codes"] == ["fire", "smoke"]
    assert plan["versions"][0]["class_identity"]["used"] == [
        {"code": "fire", "class_id": 1}, {"code": "smoke", "class_id": 0},
    ]
    assert plan["plan_digest"] == canonical_digest({k: v for k, v in plan.items() if k != "plan_digest"})
    again = freeze_plan(
        project_id="p", algorithm={"id": "a", "name": "烟火判断"}, versions=versions,
        version_class_labels=_labels_for(versions),
        selection_ref="trainselection_" + "0" * 32, evaluation_name="现场复核",
        description="", params=params, qualification=qualification,
        annotations=annotations, materials=materials, created_at="2026-12-05T00:00:00+00:00",
    )
    assert again["plan_digest"] == plan["plan_digest"]
    # The frozen label text is in code space, so it stays model independent.
    assert plan["images"][0]["label_text"].split()[0] == "smoke"


def test_the_confirmation_digest_binds_evidence_but_not_presentation():
    """The preview digest is the plan's identity minus presentation and timing."""
    data = _image_bytes()
    materials = FakeMaterials([_material("m1", data), _material("m2", data)])
    base_truth = {"m1": _annotated([BOX]),
                  "m2": {"annotation_state": "confirmed_empty", "boxes": []}}
    versions = [{"id": "v1", "version_name": "V1", "framework": "ultralytics",
                 "model_sha256": "a" * 64, "stored_path": "/models/v1.pt"}]
    params = normalize_params("blind_detection_v1", 0.25, [0.5, 0.75])

    def build(truth=None, *, ids=("m1", "m2"), params_=None, versions_=None, labels=None,
              name="现场复核", created_at="2026-12-05T00:00:00+00:00"):
        annotations = FakeAnnotations(truth or base_truth)
        qualification = _qualification(materials, annotations, FakeUsage({}), list(ids))
        used_versions = versions_ or versions
        plan = freeze_plan(
            project_id="p", algorithm={"id": "a", "name": "烟火判断"}, versions=used_versions,
            version_class_labels=labels or _labels_for(used_versions),
            selection_ref="trainselection_" + "0" * 32, evaluation_name=name, description="",
            params=params_ or params, qualification=qualification,
            annotations=annotations, materials=materials, created_at=created_at,
        )
        return confirmation_digest(plan)

    original = build()
    assert len(original) == 64
    # Presentation (the evaluation name) and timing are not evaluation identity:
    # renaming a draft must not force another preview.
    assert build(name="改一个评测名称", created_at="2027-01-01T00:00:00+00:00") == original
    # A different member set, even one of the same size, is a different benchmark.
    assert build(ids=("m1",)) != original
    # Formal GT changes, protocol/parameter changes, weight changes and class
    # mapping changes all invalidate the confirmation.
    changed_gt = {"m1": _annotated([{"label": "fire", "x": 2.0, "y": 3.0, "w": 5.0, "h": 5.0}]),
                  "m2": {"annotation_state": "confirmed_empty", "boxes": []}}
    assert build(changed_gt) != original
    assert build(params_=normalize_params("blind_detection_v1", 0.5, [0.5, 0.75])) != original
    assert build(params_=normalize_params("blind_detection_v1", 0.25, [0.75])) != original
    heavier = [{**versions[0], "model_sha256": "b" * 64}]
    assert build(versions_=heavier) != original
    reordered = {"v1": [{"class_id": 0, "code": "person"}, {"class_id": 1, "code": "fire"},
                        {"class_id": 2, "code": "smoke"}]}
    assert build(labels=reordered) != original


def test_unsupported_protocol_and_thresholds_are_refused():
    with pytest.raises(ValueError):
        normalize_params("other", 0.25, [0.5])
    with pytest.raises(ValueError):
        normalize_params("blind_detection_v1", 0, [0.5])
    with pytest.raises(ValueError):
        normalize_params("blind_detection_v1", 0.3, [1.5])


# ---------------------------------------------------------------------- store
def test_the_run_store_is_idempotent_and_scoped(tmp_path):
    store = ModelEvaluationStore(tmp_path / "runs.sqlite3", clock=utc_now)
    record = {
        "evaluation_id": "meval_1", "batch_id": "b1", "project_id": "p", "algorithm_id": "a",
        "version_id": "v1", "evaluation_key": "k1", "plan_digest": "d" * 64,
        "model_sha256": "a" * 64, "benchmark_scope_id": "s1", "status": "QUEUED",
        "created_at": utc_now(),
    }
    first = store.create(record)
    second = store.create({**record, "evaluation_id": "meval_2"})
    assert first["evaluation_id"] == second["evaluation_id"] == "meval_1"
    assert store.list("p")["total"] == 1
    assert store.list("other")["total"] == 0
    store.finish("meval_1", task_id="task-1", attempt=1, status="SUCCEEDED",
                 metrics={"metrics/mAP50(B)": 0.5})
    assert store.get("p", "meval_1")["status"] == "SUCCEEDED"
    assert store.get("p", "meval_1")["metrics"]["metrics/mAP50(B)"] == 0.5
    # A published result is final: a later attempt cannot clear or overwrite it.
    assert store.finish("meval_1", task_id="task-1", attempt=2, status="FAILED", error="late") is False
    assert store.get("p", "meval_1")["status"] == "SUCCEEDED"
    # A different task identity may never publish into this run.
    assert store.finish("meval_1", task_id="task-other", attempt=3, status="FAILED") is False


def test_a_plan_is_content_addressed_and_verified(tmp_path):
    plan = {"contract": "model-evaluation-plan-v1", "plan_digest": "b" * 64, "images": []}
    path = write_plan(tmp_path, plan)
    assert path.name == "b" * 64 + ".json"
    assert read_plan(tmp_path, "b" * 64)["plan_digest"] == "b" * 64
    path.write_text(json.dumps({**plan, "plan_digest": "c" * 64}), encoding="utf-8")
    from platform_core.errors import PlatformError

    with pytest.raises(PlatformError):
        read_plan(tmp_path, "b" * 64)


# ------------------------------------------------------------ full execution
class FakeContext:
    def __init__(self, task, artifacts, payload):
        self.task = task
        self.artifacts = artifacts
        self._payload = payload
        self.steps = []

    def heartbeat(self, **kwargs):
        self.steps.append(kwargs)

    def cancel_requested(self):
        return False

    def assert_current_execution(self):
        return None


class FakePayloads:
    def __init__(self, payload):
        self.payload = payload

    def read_payload_version(self, task_id, ref):
        class _Read:
            data = self.payload
        return _Read()


class FakeArtifacts(ArtifactStore):
    def __init__(self, root, payload):
        super().__init__(root)
        self._payloads = FakePayloads(payload)

    def read_payload_version(self, task_id, ref):
        return self._payloads.read_payload_version(task_id, ref)


def test_one_evaluation_task_scores_a_real_cohort_and_keeps_the_versions_untouched(tmp_path):
    data = _image_bytes()
    materials = FakeMaterials([_material("m1", data), _material("m2", data)])
    annotations = FakeAnnotations({
        "m1": _annotated([BOX]), "m2": _annotated([BOX]),
    })
    qualification = _qualification(materials, annotations, FakeUsage({}), ["m1", "m2"])
    versions = _seed_models(tmp_path, [{"id": "v1", "version_name": "V1"}])
    plan = freeze_plan(
        project_id="p", algorithm={"id": "a", "name": "烟火判断"}, versions=versions,
        version_class_labels=_labels_for(versions),
        selection_ref="trainselection_" + "0" * 32, evaluation_name="现场复核",
        description="", params=normalize_params("blind_detection_v1", 0.25, [0.5]),
        qualification=qualification, annotations=annotations, materials=materials,
        created_at=utc_now(),
    )
    write_plan(tmp_path, plan)

    class Task:
        task_id = "modeleval-meval_1"
        project_id = "p"
        kind = TaskKind.MODEL_EVALUATION
        resource_key = "model.evaluation"
        payload_ref = "payload.json"
        attempt = 1

    payload = {"evaluation_id": "meval_1", "plan_digest": plan["plan_digest"],
               "version_id": "v1", "algorithm_id": "a"}
    store = open_store(tmp_path)
    store.create({
        "evaluation_id": "meval_1", "batch_id": "b1", "project_id": "p", "algorithm_id": "a",
        "version_id": "v1", "evaluation_key": "k1", "plan_digest": plan["plan_digest"],
        "model_sha256": versions[0]["model_sha256"],
        "benchmark_scope_id": plan["benchmark_scope"]["scope_id"],
        "status": "QUEUED", "created_at": utc_now(),
    })
    artifacts = FakeArtifacts(tmp_path / "artifacts", payload)

    def materialize(row):
        class Resolved:
            path = tmp_path / "source.jpg"
            content_sha256 = hashlib.sha256(data).hexdigest()
        Resolved.path.write_bytes(data)
        return Resolved()

    # The fake detector finds exactly the ground-truth box, so the metrics must be 1.0.
    def predictor(_model_path):
        def predict(image_path):
            return [{"class_id": 0, "confidence": 0.9, "box": [4.0, 3.0, 14.0, 11.0]}]
        return predict

    handler = ModelEvaluationHandler(tmp_path, materialize=materialize, predictor=predictor, usage=FakeUsage({}))
    status, ref = handler.run(FakeContext(Task(), artifacts, payload))
    assert status is TaskStatus.SUCCEEDED and ref == "evaluation-attempt-1.json"
    record = store.get("p", "meval_1")
    assert record["status"] == "SUCCEEDED"
    assert record["metrics"]["metrics/mAP50(B)"] == pytest.approx(1.0)
    truth = artifacts.read_json(Task.task_id, "evaluation-attempt-1.json")
    assert truth["source"] == "independent_model_evaluation"
    assert truth["evaluation_id"] == "meval_1"
    assert truth["benchmark_scope"]["binding_level"] == "bundle_verified"
    # The published report is bound to its own execution identity and content.
    assert truth["report_digest"] == report_content_digest(truth)
    assert truth["execution_generation"] == 1
    assert truth["project_id"] == "p"
    assert truth["task_authority"] == {
        "task_id": Task.task_id, "attempt": 1, "status": "SUCCEEDED", "worker_id": "",
    }
    # Recovery proves the persisted evidence still describes this exact report.
    assert handler.recover(FakeContext(Task(), artifacts, payload))[0] is TaskStatus.SUCCEEDED
    tampered = {**truth, "metrics": {**truth["metrics"], "metrics/mAP50(B)": 0.0}}
    artifacts.atomic_write_json(Task.task_id, "evaluation-attempt-1.json", tampered)
    with pytest.raises(ValueError, match="不一致"):
        handler.recover(FakeContext(Task(), artifacts, payload))

    def republish(patch):
        candidate = {**truth, **patch}
        candidate["report_digest"] = report_content_digest(candidate)
        artifacts.atomic_write_json(Task.task_id, "evaluation-attempt-1.json", candidate)

    # A self-consistent report for another generation/project/algorithm/version is
    # still not this Task's recovery evidence.
    for patch in ({"execution_generation": 2}, {"project_id": "other"},
                  {"algorithm_id": "other"}, {"version_id": "other"}):
        republish(patch)
        with pytest.raises(ValueError, match="不一致"):
            handler.recover(FakeContext(Task(), artifacts, payload))
    republish({})
    assert handler.recover(FakeContext(Task(), artifacts, payload))[0] is TaskStatus.SUCCEEDED
    # The evaluation never writes a version or a training report: only its own record.
    assert not (tmp_path / "algorithms.json").exists()


def test_a_legacy_evaluation_task_without_a_plan_cannot_run(tmp_path):
    """No second admission path: an existing MODEL_EVALUATION task still needs a plan."""
    from platform_core.errors import PlatformError

    class Task:
        task_id = "legacy-meval"
        project_id = "p"
        kind = TaskKind.MODEL_EVALUATION
        resource_key = "model.evaluation"
        payload_ref = "payload.json"
        attempt = 1

    artifacts = FakeArtifacts(tmp_path / "artifacts", {"evaluation_id": "meval_legacy"})
    handler = ModelEvaluationHandler(
        tmp_path, materialize=lambda _row: None, predictor=lambda _path: (lambda _p: []),
        usage=FakeUsage({}),
    )
    with pytest.raises((PlatformError, ValueError)):
        handler.run(FakeContext(Task(), artifacts, {"evaluation_id": "meval_legacy"}))
    assert not open_store(tmp_path).list("p")["items"]


def test_the_evaluation_preview_binds_the_recursive_ancestry_evidence(tmp_path):
    """Ancestor evidence is part of what the user confirms; it cannot drift silently."""
    from platform_core.model_evaluation_service import (
        ModelEvaluationDependencies, ModelEvaluationService,
    )
    from platform_core.task_runtime import ArtifactStore, TaskRepository

    data = _image_bytes()
    materials = FakeMaterials([_material("m1", data)])
    annotations = FakeAnnotations({"m1": _annotated([BOX])})
    context = {"project_id": "p", "algorithm_id": "a", "role": "test",
               "history_policy": "new_for_algorithm", "revisions": ["1"], "contract": "c",
               "legacy_contract": "l", "contract_schema": 2}
    selection = freeze_selection(tmp_path, context, ["m1"], request_id=str(uuid.uuid4()))
    versions = [{"id": "v1", "version_name": "V1", "framework": "ultralytics",
                 "model_sha256": "a" * 64, "stored_path": "/models/v1.pt"}]
    ancestry = {"ancestry": [{"algorithm_id": "a", "version_id": "v0", "task_id": "t0",
                              "snapshot_id": "s0", "evidence": "recorded_lineage",
                              "content_proven": False, "ancestry_proven": True}],
                "unknown_parent_version_ids": [], "cycle_evidence": [], "complete": True}

    def service(resolve_ancestry):
        return ModelEvaluationService(ModelEvaluationDependencies(
            data_dir=lambda: tmp_path,
            project_dir=lambda _pid: tmp_path / "projects" / "p",
            read_algorithm=lambda _pid, _aid: {"id": "a", "name": "A", "versions": versions},
            task_repository=lambda: TaskRepository(tmp_path / "task_runtime" / "tasks.sqlite3"),
            task_artifacts=lambda: ArtifactStore(tmp_path / "artifacts"),
            store=lambda: open_store(tmp_path),
            material_repository=lambda _pid: materials,
            annotation_repository=lambda _pid: annotations,
            usage_index=lambda: FakeUsage({}),
            authorize_project=lambda _pid: None, now=utc_now,
            inspect_labels=lambda _path: {"labels": list(MODEL_LABELS)},
            resolve_ancestry=resolve_ancestry,
        ))

    bound = service(lambda _pid, _aid, _ids: ancestry).preview_eligibility(
        "p", "a", ["v1"], selection["selection_ref"])
    assert bound["ancestry_complete"] is True
    assert bound["model_ancestry"]["ancestry"][0]["version_id"] == "v0"
    unknown = service(lambda _pid, _aid, ids: {"ancestry": [],
                                               "unknown_parent_version_ids": list(ids),
                                               "cycle_evidence": [], "complete": False}
                      ).preview_eligibility("p", "a", ["v1"], selection["selection_ref"])
    # New/unknown ancestor evidence changes the confirmation digest.
    assert unknown["preview_digest"] != bound["preview_digest"]
    assert unknown["ancestry_complete"] is False


def test_a_changed_source_aborts_the_run_instead_of_scoring_it(tmp_path):
    data = _image_bytes()
    materials = FakeMaterials([_material("m1", data)])
    annotations = FakeAnnotations({"m1": _annotated([BOX])})
    plan = freeze_plan(
        project_id="p", algorithm={"id": "a", "name": "A"},
        versions=[{"id": "v1", "framework": "ultralytics", "model_sha256": "a" * 64,
                   "stored_path": "/models/v1.pt"}],
        version_class_labels={"v1": MODEL_LABELS},
        selection_ref="trainselection_" + "0" * 32, evaluation_name="x", description="",
        params=normalize_params("blind_detection_v1", 0.25, [0.5]),
        qualification=_qualification(materials, annotations, FakeUsage({}), ["m1"]),
        annotations=annotations, materials=materials, created_at=utc_now(),
    )
    write_plan(tmp_path, plan)

    class Task:
        task_id = "modeleval-meval_1"
        project_id = "p"
        kind = TaskKind.MODEL_EVALUATION
        resource_key = "model.evaluation"
        payload_ref = "payload.json"
        attempt = 1

    payload = {"evaluation_id": "meval_1", "plan_digest": plan["plan_digest"], "version_id": "v1"}
    store = open_store(tmp_path)
    store.create({
        "evaluation_id": "meval_1", "batch_id": "b1", "project_id": "p", "algorithm_id": "a",
        "version_id": "v1", "evaluation_key": "k1", "plan_digest": plan["plan_digest"],
        "model_sha256": "a" * 64, "benchmark_scope_id": plan["benchmark_scope"]["scope_id"],
        "status": "QUEUED", "created_at": utc_now(),
    })
    artifacts = FakeArtifacts(tmp_path / "artifacts", payload)

    def materialize(_row):
        other = _image_bytes((1, 2, 3))
        class Resolved:
            path = tmp_path / "changed.jpg"
            content_sha256 = hashlib.sha256(other).hexdigest()
        Resolved.path.write_bytes(other)
        return Resolved()

    handler = ModelEvaluationHandler(tmp_path, materialize=materialize,
                                     predictor=lambda _p: (lambda _i: []), usage=FakeUsage({}))
    with pytest.raises(ValueError, match="冻结后发生变化"):
        handler.run(FakeContext(Task(), artifacts, payload))
    assert store.get("p", "meval_1")["status"] == "FAILED"


# ------------------------------------------------------------- service wiring
def _evaluation_service(tmp_path, *, materials, annotations, algorithm, selection_ref,
                        inspect_labels=None, usage=None):
    tasks = TaskRepository(tmp_path / "tasks.sqlite3")
    artifacts = ArtifactStore(tmp_path / "artifacts")
    store = open_store(tmp_path)
    shared_usage = usage or FakeUsage({})
    return ModelEvaluationService(ModelEvaluationDependencies(
        data_dir=lambda: tmp_path,
        project_dir=lambda pid: tmp_path / "projects" / pid,
        read_algorithm=lambda _pid, _aid: algorithm,
        task_repository=lambda: tasks,
        task_artifacts=lambda: artifacts,
        store=lambda: store,
        material_repository=lambda _pid: materials,
        annotation_repository=lambda _pid: annotations,
        usage_index=lambda: shared_usage,
        authorize_project=lambda _pid: None,
        now=utc_now,
        inspect_labels=inspect_labels or (lambda _path: {"labels": list(MODEL_LABELS)}),
        # The real lineage owner is exercised in the API bridge test; these unit
        # cases isolate the evaluation contracts with an explicit "no ancestors yet".
        resolve_ancestry=lambda _pid, _aid, _ids: {"ancestry": [],
                                                   "unknown_parent_version_ids": [],
                                                   "cycle_evidence": [], "complete": True},
    )), tasks, store


def _confirm(service, payload, *, project="p", algorithm="a"):
    """Preview the exact scope and carry its digest, exactly as the browser does."""
    preview = service.preview_eligibility(
        project, algorithm, list(payload.version_ids), payload.selection_ref,
        protocol=payload.protocol, operating_conf=payload.operating_conf,
        iou_thresholds=payload.iou_thresholds,
        name=payload.name, description=payload.description,
    )
    payload.preview_digest = preview["preview_digest"]
    return payload


def test_creating_an_evaluation_admits_one_task_per_version_and_never_trains(tmp_path):
    from types import SimpleNamespace

    data = _image_bytes()
    materials = FakeMaterials([_material("m1", data), _material("m2", data)])
    annotations = FakeAnnotations({"m1": _annotated([BOX]), "m2": _annotated([BOX])})
    context = {"project_id": "p", "algorithm_id": "a", "role": "test",
               "history_policy": "new_for_algorithm", "revisions": ["1"], "contract": "c",
               "legacy_contract": "l", "contract_schema": 2}
    request_id = str(uuid.uuid4())
    selection = freeze_selection(tmp_path, context, ["m1", "m2"], request_id=request_id)
    algorithm = {
        "id": "a", "name": "烟火判断", "current_version_id": "v2",
        "versions": [
            {"id": "v1", "version_name": "V1", "framework": "ultralytics",
             "model_sha256": "a" * 64, "stored_path": "/models/v1.pt"},
            {"id": "v2", "version_name": "V2", "framework": "ultralytics",
             "model_sha256": "b" * 64, "stored_path": "/models/v2.pt"},
        ],
    }
    service, tasks, store = _evaluation_service(
        tmp_path, materials=materials, annotations=annotations,
        algorithm=algorithm, selection_ref=selection["selection_ref"],
    )
    payload = SimpleNamespace(
        name="现场复核", description="", version_ids=["v1", "v2"],
        selection_ref=selection["selection_ref"], protocol="blind_detection_v1",
        operating_conf=0.25, iou_thresholds=[0.5], request_id=str(uuid.uuid4()),
    )
    created = service.create("p", "a", _confirm(service, payload), operator="tester")
    assert created["image_count"] == 2 and len(created["evaluations"]) == 2
    assert {row["version_id"] for row in created["evaluations"]} == {"v1", "v2"}
    listed = tasks.list(project_id="p")
    assert all(task.kind is TaskKind.MODEL_EVALUATION for task in listed.items)
    assert len(listed.items) == 2
    # The same request identity converges on the same runs and tasks.
    again = service.create("p", "a", _confirm(service, payload), operator="tester")
    assert [row["evaluation_id"] for row in again["evaluations"]] == [
        row["evaluation_id"] for row in created["evaluations"]
    ]
    assert store.list("p")["total"] == 2
    # No training Task and no algorithm version were created by the evaluation.
    assert not [task for task in tasks.list(project_id="p").items if task.kind is TaskKind.TRAINING]
    assert algorithm["current_version_id"] == "v2" and len(algorithm["versions"]) == 2


def test_a_task_cancelled_while_queued_is_not_reported_as_a_live_evaluation(tmp_path):
    """The Task stays the lifecycle authority; the run does not look alive forever."""
    from types import SimpleNamespace

    data = _image_bytes()
    materials = FakeMaterials([_material("m1", data)])
    annotations = FakeAnnotations({"m1": _annotated([BOX])})
    context = {"project_id": "p", "algorithm_id": "a", "role": "test",
               "history_policy": "new_for_algorithm", "revisions": ["1"], "contract": "c",
               "legacy_contract": "l", "contract_schema": 2}
    selection = freeze_selection(tmp_path, context, ["m1"], request_id=str(uuid.uuid4()))
    service, tasks, store = _evaluation_service(
        tmp_path, materials=materials, annotations=annotations,
        algorithm={"id": "a", "name": "A", "current_version_id": "v1", "versions": [
            {"id": "v1", "framework": "ultralytics", "model_sha256": "b" * 64,
             "stored_path": "/models/v1.pt"}]},
        selection_ref=selection["selection_ref"],
    )
    cancel_payload = SimpleNamespace(
        name="x", description="", version_ids=["v1"], selection_ref=selection["selection_ref"],
        protocol="blind_detection_v1", operating_conf=0.25, iou_thresholds=[0.5],
        request_id=str(uuid.uuid4()),
    )
    created = service.create("p", "a", _confirm(service, cancel_payload), operator="tester")
    task_id = created["evaluations"][0]["task_id"]
    evaluation_id = created["evaluations"][0]["evaluation_id"]
    assert service.get("p", "a", evaluation_id)["effective_status"] == "QUEUED"
    tasks.request_cancel(task_id)
    projected = service.get("p", "a", evaluation_id)
    assert projected["status"] == "QUEUED" and projected["task_status"] == "CANCELLED"
    assert projected["effective_status"] == "CANCELLED"
    assert store.get("p", evaluation_id)["status"] == "QUEUED", "projection must not write"


def test_replay_cannot_bypass_a_role_conflict_for_a_missing_member(tmp_path):
    """Recovery goes through the same reservation as a first admission."""
    from types import SimpleNamespace
    from platform_core.errors import PlatformError

    data = _image_bytes()
    materials = FakeMaterials([_material("m1", data)])
    annotations = FakeAnnotations({"m1": _annotated([BOX])})
    context = {"project_id": "p", "algorithm_id": "a", "role": "test",
               "history_policy": "new_for_algorithm", "revisions": ["1"], "contract": "c",
               "legacy_contract": "l", "contract_schema": 2}
    selection = freeze_selection(tmp_path, context, ["m1"], request_id=str(uuid.uuid4()))
    usage = FakeUsage({})
    algorithm = {"id": "a", "name": "A", "current_version_id": "v2", "versions": [
        {"id": "v1", "version_name": "V1", "framework": "ultralytics", "model_sha256": "a" * 64,
         "stored_path": "/models/v1.pt"},
        {"id": "v2", "version_name": "V2", "framework": "ultralytics", "model_sha256": "b" * 64,
         "stored_path": "/models/v2.pt"}]}
    service, tasks, store = _evaluation_service(
        tmp_path, materials=materials, annotations=annotations, algorithm=algorithm,
        selection_ref=selection["selection_ref"], usage=usage,
    )
    payload = SimpleNamespace(
        name="现场复核", description="", version_ids=["v1", "v2"],
        selection_ref=selection["selection_ref"], protocol="blind_detection_v1",
        operating_conf=0.25, iou_thresholds=[0.5], request_id=str(uuid.uuid4()),
    )
    created = service.create("p", "a", _confirm(service, payload), operator="tester")
    with closing(sqlite3.connect(str(store.path))) as connection:
        connection.execute("DELETE FROM model_evaluation_runs WHERE evaluation_id=?",
                           (created["evaluations"][1]["evaluation_id"],))
        connection.commit()
    usage.conflict = "material role already claimed by an active training run"
    with pytest.raises(PlatformError) as conflict:
        service.create("p", "a", _confirm(service, payload), operator="tester")
    assert conflict.value.code == "EVALUATION_ROLE_CONFLICT"
    # The already-successful member is untouched and the missing one is not created.
    assert {row["evaluation_id"] for row in store.list_batch("p", created["batch_id"])} == {
        created["evaluations"][0]["evaluation_id"]
    }
    assert len(tasks.list(project_id="p").items) == 2


def test_an_unsupported_framework_is_refused_before_any_plan(tmp_path):
    from types import SimpleNamespace

    service, tasks, _ = _evaluation_service(
        tmp_path, materials=FakeMaterials([]), annotations=FakeAnnotations({}),
        algorithm={"id": "a", "name": "A", "versions": [
            {"id": "v1", "framework": "onnx", "model_sha256": "a" * 64, "stored_path": "/m.onnx"}]},
        selection_ref="trainselection_" + "0" * 32,
    )
    payload = SimpleNamespace(
        name="x", description="", version_ids=["v1"], selection_ref="trainselection_" + "0" * 32,
        protocol="blind_detection_v1", operating_conf=0.25, iou_thresholds=[0.5], request_id="",
    )
    from platform_core.errors import PlatformError

    with pytest.raises(PlatformError) as refused:
        service.create("p", "a", _confirm(service, payload), operator="tester")
    assert refused.value.code == "EVALUATION_VERSION_NOT_ELIGIBLE"
    assert not tasks.list(project_id="p").items


def test_replaying_a_batch_completes_the_members_a_crash_left_out(tmp_path):
    """A half-committed batch must be repaired, not reported as partial success."""
    from types import SimpleNamespace

    data = _image_bytes()
    materials = FakeMaterials([_material("m1", data)])
    annotations = FakeAnnotations({"m1": _annotated([BOX])})
    context = {"project_id": "p", "algorithm_id": "a", "role": "test",
               "history_policy": "new_for_algorithm", "revisions": ["1"], "contract": "c",
               "legacy_contract": "l", "contract_schema": 2}
    selection = freeze_selection(tmp_path, context, ["m1"], request_id=str(uuid.uuid4()))
    algorithm = {
        "id": "a", "name": "A", "current_version_id": "v2",
        "versions": [
            {"id": "v1", "version_name": "V1", "framework": "ultralytics",
             "model_sha256": "a" * 64, "stored_path": "/models/v1.pt"},
            {"id": "v2", "version_name": "V2", "framework": "ultralytics",
             "model_sha256": "b" * 64, "stored_path": "/models/v2.pt"},
        ],
    }
    service, tasks, store = _evaluation_service(
        tmp_path, materials=materials, annotations=annotations,
        algorithm=algorithm, selection_ref=selection["selection_ref"],
    )
    payload = SimpleNamespace(
        name="现场复核", description="", version_ids=["v1", "v2"],
        selection_ref=selection["selection_ref"], protocol="blind_detection_v1",
        operating_conf=0.25, iou_thresholds=[0.5], request_id=str(uuid.uuid4()),
    )
    created = service.create("p", "a", _confirm(service, payload), operator="tester")
    assert len(created["evaluations"]) == 2
    # Simulate a crash after the first member committed but before the second.
    with closing(sqlite3.connect(str(store.path))) as connection:
        connection.execute(
            "DELETE FROM model_evaluation_runs WHERE evaluation_id=?",
            (created["evaluations"][1]["evaluation_id"],),
        )
        connection.commit()
    replayed = service.create("p", "a", _confirm(service, payload), operator="tester")
    assert replayed["idempotent"] is True
    assert len(replayed["evaluations"]) == 2, "the replay must restore the missing member"
    assert replayed["repaired_evaluation_ids"] == [created["evaluations"][1]["evaluation_id"]]
    assert {row["version_id"] for row in replayed["evaluations"]} == {"v1", "v2"}
    # A different request identity creates a different run identity, never merged.
    other = SimpleNamespace(**{**payload.__dict__, "request_id": str(uuid.uuid4())})
    separate = service.create("p", "a", other, operator="tester")
    assert {row["evaluation_id"] for row in separate["evaluations"]}.isdisjoint(
        {row["evaluation_id"] for row in created["evaluations"]}
    )



# ------------------------------------------------- red lines on ranking/identity
def _truth(*, independence: str, protocol_conf: float = 0.25) -> dict:
    scope = {
        "schema_version": 1, "scope_id": "1" * 64, "test_image_count": 2,
        "content_digest": "2" * 64, "ground_truth_digest": "3" * 64,
        "label_schema_digest": "4" * 64, "binding_level": "bundle_verified",
        "evaluation_input_digest": "5" * 64, "training_input_policy": "evaluation_frozen_v1",
    }
    return build_evaluation_truth(
        {"status": "succeeded", "metrics": {"metrics/mAP50(B)": 0.8}, "image_count": 2,
         "per_class": [{"class_id": 0, "label": "smoke", "evaluation_status": "evaluated",
                        "precision": 0.9, "recall": 0.9, "map50": 0.8, "map50_95": 0.7,
                        "true_positive": 2, "false_positive": 0, "false_negative": 0,
                        "ground_truth_count": 2, "prediction_count": 2}],
         "class_coverage": {"schema_version": 1, "source": "declared_model_names", "total_classes": 1,
                            "scored_class_ids": [0], "class_ids_without_test_ground_truth": [],
                            "macro_average_class_count": 1},
         "protocol": {"mode": "blind_image_only_inference_then_hidden_ground_truth_scoring",
                      "operating_conf": protocol_conf, "iou_thresholds": [0.5]}},
        task_id="task-1", model_sha256="a" * 64, benchmark_scope=scope,
        historical_independence=independence,
    )


def test_an_unverified_independence_run_cannot_join_strict_ranking():
    from platform_core.training_evaluation import evaluation_strict_rank_evidence

    assumed = {"evaluation_id": "meval_assumed", **_truth(independence="assumed_unseen")}
    verified = {"evaluation_id": "meval_verified", **_truth(independence="verified_independent")}
    assumed_rank = evaluation_strict_rank_evidence(assumed)
    verified_rank = evaluation_strict_rank_evidence(verified)
    assert assumed_rank["strict_rank_eligible"] is False
    assert "benchmark_historical_independence_unverified" in assumed_rank["reasons"]
    assert verified_rank["strict_rank_eligible"] is True
    # The protocol is part of the ranking key: different operating parameters never
    # share one ranking identity.
    other_protocol = {"evaluation_id": "meval_other", **_truth(independence="verified_independent",
                                                             protocol_conf=0.5)}
    assert evaluation_strict_rank_evidence(other_protocol)["key"] != verified_rank["key"]


def test_a_changed_weight_digest_is_a_new_run_identity():
    from platform_core.model_evaluation import plan_evaluation_identity

    plan = {"plan_digest": "p" * 64, "protocol": {"operating_conf": 0.25}, "historical_independence": "verified_independent",
            "benchmark_scope": {"scope_id": "s" * 64}}
    first = plan_evaluation_identity(plan, {"version_id": "v1", "model_sha256": "a" * 64})
    same = plan_evaluation_identity(plan, {"version_id": "v1", "model_sha256": "a" * 64})
    changed = plan_evaluation_identity(plan, {"version_id": "v1", "model_sha256": "b" * 64})
    assert first["evaluation_key"] == same["evaluation_key"]
    assert changed["evaluation_key"] != first["evaluation_key"]


def test_a_cancelled_run_is_recorded_as_cancelled_not_as_success(tmp_path):
    data = _image_bytes()
    materials = FakeMaterials([_material("m1", data)])
    annotations = FakeAnnotations({"m1": _annotated([BOX])})
    plan = freeze_plan(
        project_id="p", algorithm={"id": "a", "name": "A"},
        versions=[{"id": "v1", "framework": "ultralytics", "model_sha256": "a" * 64,
                   "stored_path": "/models/v1.pt"}],
        version_class_labels={"v1": MODEL_LABELS},
        selection_ref="trainselection_" + "0" * 32, evaluation_name="x", description="",
        params=normalize_params("blind_detection_v1", 0.25, [0.5]),
        qualification=_qualification(materials, annotations, FakeUsage({}), ["m1"]),
        annotations=annotations, materials=materials, created_at=utc_now(),
    )
    write_plan(tmp_path, plan)

    class Task:
        task_id = "modeleval-meval_cancel"
        project_id = "p"
        kind = TaskKind.MODEL_EVALUATION
        resource_key = "model.evaluation"
        payload_ref = "payload.json"
        attempt = 1

    payload = {"evaluation_id": "meval_cancel", "plan_digest": plan["plan_digest"], "version_id": "v1"}
    store = open_store(tmp_path)
    store.create({
        "evaluation_id": "meval_cancel", "batch_id": "b1", "project_id": "p", "algorithm_id": "a",
        "version_id": "v1", "evaluation_key": "k1", "plan_digest": plan["plan_digest"],
        "model_sha256": "a" * 64, "benchmark_scope_id": plan["benchmark_scope"]["scope_id"],
        "status": "QUEUED", "created_at": utc_now(),
    })
    artifacts = FakeArtifacts(tmp_path / "artifacts", payload)
    context = FakeContext(Task(), artifacts, payload)
    context.cancel_requested = lambda: True
    handler = ModelEvaluationHandler(tmp_path, materialize=lambda _row: None,
                                     predictor=lambda _p: (lambda _i: []), usage=FakeUsage({}))
    status, ref = handler.run(context)
    assert status is TaskStatus.CANCELLED and ref is None
    assert store.get("p", "meval_cancel")["status"] == "CANCELLED"
    assert store.get("p", "meval_cancel")["metrics"] == {}


# ------------------------------------------------- class identity (FIX-02)
def _freeze(tmp_path, *, annotations_by_id, models, model_labels_by_version):
    materials = FakeMaterials([_material(key, _image_bytes()) for key in annotations_by_id])
    annotations = FakeAnnotations(annotations_by_id)
    versions = _seed_models(tmp_path, [{"id": version_id} for version_id in models])
    qualification = _qualification(materials, annotations, FakeUsage({}), list(annotations_by_id))
    return freeze_plan(
        project_id="p", algorithm={"id": "a", "name": "A"}, versions=versions,
        version_class_labels=model_labels_by_version,
        selection_ref="trainselection_" + "0" * 32, evaluation_name="x", description="",
        params=normalize_params("blind_detection_v1", 0.25, [0.5]),
        qualification=qualification, annotations=annotations, materials=materials,
        created_at=utc_now(),
    )


def test_the_model_class_order_wins_over_an_alphabetical_derivation(tmp_path):
    """smoke=1/fire=0 must render the frozen smoke box as id 1, not sorted order."""
    plan = _freeze(
        tmp_path,
        annotations_by_id={"m1": _annotated([BOX])},
        models=["v1"],
        model_labels_by_version={"v1": _model_labels("fire", "smoke")},
    )
    version = plan["versions"][0]
    assert version["class_identity"]["used"] == [{"code": "smoke", "class_id": 1}]
    row = plan["images"][0]
    code_to_id = {item["code"]: item["class_id"] for item in version["class_identity"]["used"]}
    rendered = ModelEvaluationHandler._render_labels(row, code_to_id)
    assert rendered.split()[0] == "1", "the frozen smoke box must use the model's smoke id"


def test_only_the_cohort_classes_are_bound_but_other_model_classes_stay_legal(tmp_path):
    plan = _freeze(
        tmp_path,
        annotations_by_id={"m1": _annotated([BOX])},
        models=["v1"],
        model_labels_by_version={"v1": MODEL_LABELS},  # smoke=0, fire=1, person=2
    )
    identity = plan["versions"][0]["class_identity"]
    assert identity["used"] == [{"code": "smoke", "class_id": 0}]
    # Unused classes remain part of the model identity, so a class without test GT
    # is reported as unscored rather than silently dropped.
    assert [row["code"] for row in identity["labels"]] == ["smoke", "fire", "person"]


def test_two_models_with_different_index_orders_are_mapped_independently(tmp_path):
    a_first = _freeze(
        tmp_path,
        annotations_by_id={"m1": _annotated([BOX]), "m2": _annotated([BOX])},
        models=["v1", "v2"],
        model_labels_by_version={
            "v1": _model_labels("smoke", "fire"),
            "v2": _model_labels("fire", "smoke"),
        },
    )
    row = a_first["images"][0]
    v1 = {item["code"]: item["class_id"] for item in a_first["versions"][0]["class_identity"]["used"]}
    v2 = {item["code"]: item["class_id"] for item in a_first["versions"][1]["class_identity"]["used"]}
    assert (v1["smoke"], v2["smoke"]) == (0, 1)
    # Same frozen code-space truth, translated per model: both stay comparable.
    assert ModelEvaluationHandler._render_labels(row, v1) != ModelEvaluationHandler._render_labels(row, v2)
    assert a_first["versions"][0]["class_identity"]["digest"] != a_first["versions"][1]["class_identity"]["digest"]


def test_a_missing_gt_class_or_duplicate_model_code_fails_closed(tmp_path):
    annotations = {"m1": _annotated([BOX, {"label": "fire", "x": 1.0, "y": 2.0, "w": 4.0, "h": 6.0}])}
    with pytest.raises(ValueError, match="模型缺少评测标注类别"):
        _freeze(tmp_path, annotations_by_id=annotations, models=["v1"],
                model_labels_by_version={"v1": _model_labels("smoke", "person")})
    with pytest.raises(ValueError, match="身份歧义"):
        _freeze(tmp_path / "dup", annotations_by_id=annotations, models=["v1"],
                model_labels_by_version={"v1": [
                    {"class_id": 0, "code": "smoke"}, {"class_id": 1, "code": "fire"},
                    {"class_id": 2, "code": "smoke"},
                ]})
    with pytest.raises(ValueError, match="模型类别身份缺失"):
        _freeze(tmp_path / "none", annotations_by_id=annotations, models=["v1"],
                model_labels_by_version={})


def test_the_frozen_training_label_binding_is_preferred_and_must_agree(tmp_path):
    from types import SimpleNamespace

    data = _image_bytes()
    materials = FakeMaterials([_material("m1", data)])
    annotations = FakeAnnotations({"m1": _annotated([BOX])})
    context = {"project_id": "p", "algorithm_id": "a", "role": "test",
               "history_policy": "new_for_algorithm", "revisions": ["1"], "contract": "c",
               "legacy_contract": "l", "contract_schema": 2}
    selection = freeze_selection(tmp_path, context, ["m1"], request_id=str(uuid.uuid4()))
    base_version = {
        "id": "v1", "version_name": "V1", "framework": "ultralytics",
        "model_sha256": "a" * 64, "stored_path": "/models/v1.pt",
        # Frozen at training: smoke is class 1 for this model.
        "label_schema": [{"class_id": 0, "code": "fire"}, {"class_id": 1, "code": "smoke"}],
    }

    def build(labels, version):
        algorithm = {"id": "a", "name": "A", "current_version_id": "v1", "versions": [version]}
        service, _tasks, _store = _evaluation_service(
            tmp_path, materials=materials, annotations=annotations,
            algorithm=algorithm, selection_ref=selection["selection_ref"],
            inspect_labels=lambda _path: {"labels": labels},
        )
        payload = SimpleNamespace(
            name="x", description="", version_ids=["v1"], selection_ref=selection["selection_ref"],
            protocol="blind_detection_v1", operating_conf=0.25, iou_thresholds=[0.5], request_id="",
        )
        return service.create("p", "a", _confirm(service, payload), operator="tester"), service

    created, service = build(
        [{"class_id": 0, "code": "fire"}, {"class_id": 1, "code": "smoke"}], dict(base_version),
    )
    assert created["evaluations"][0]["version_id"] == "v1"
    plan = read_plan(tmp_path, created["plan_digest"])
    assert plan["versions"][0]["class_identity"]["used"] == [{"code": "smoke", "class_id": 1}]

    from platform_core.errors import PlatformError

    with pytest.raises(PlatformError) as conflict:
        build([{"class_id": 0, "code": "smoke"}, {"class_id": 1, "code": "fire"}], dict(base_version))
    assert conflict.value.code == "EVALUATION_CLASS_IDENTITY_CONFLICT"


# ------------------------------------------------- lifetime exposure (FIX-04)
def test_admission_refuses_a_material_role_conflict(tmp_path):
    from types import SimpleNamespace
    from platform_core.errors import PlatformError

    data = _image_bytes()
    materials = FakeMaterials([_material("m1", data)])
    annotations = FakeAnnotations({"m1": _annotated([BOX])})
    context = {"project_id": "p", "algorithm_id": "a", "role": "test",
               "history_policy": "new_for_algorithm", "revisions": ["1"], "contract": "c",
               "legacy_contract": "l", "contract_schema": 2}
    selection = freeze_selection(tmp_path, context, ["m1"], request_id=str(uuid.uuid4()))
    usage = FakeUsage({})
    usage.conflict = "role already claimed by an active training run"
    service, tasks, store = _evaluation_service(
        tmp_path, materials=materials, annotations=annotations,
        algorithm={"id": "a", "name": "A", "current_version_id": "v1", "versions": [
            {"id": "v1", "framework": "ultralytics", "model_sha256": "b" * 64,
             "stored_path": "/models/v1.pt"}]},
        selection_ref=selection["selection_ref"],
    )
    service.dependencies = type(service.dependencies)(**{
        **service.dependencies.__dict__, "usage_index": lambda: usage,
    })
    payload = SimpleNamespace(
        name="x", description="", version_ids=["v1"], selection_ref=selection["selection_ref"],
        protocol="blind_detection_v1", operating_conf=0.25, iou_thresholds=[0.5], request_id="",
    )
    with pytest.raises(PlatformError) as conflict:
        service.create("p", "a", _confirm(service, payload), operator="tester")
    assert conflict.value.code == "EVALUATION_ROLE_CONFLICT"
    # The refused admission keeps its evidence row (with the deterministic Task id)
    # instead of deleting it: a later retry finishes the admission, and no concurrent
    # request can ever lose a bound record to this failure path.
    rows = store.list("p")["items"]
    assert len(rows) == 1 and rows[0]["task_id"].startswith("modeleval-")
    assert rows[0]["status"] == "QUEUED"


def test_the_run_registers_real_exposure_before_inference(tmp_path):
    plan = _one_class_plan(tmp_path)
    usage = FakeUsage({})
    handler, context, store = _run_fixture(tmp_path, plan)
    handler._usage = usage
    assert handler.run(context)[0] is TaskStatus.SUCCEEDED
    assert usage.executed and usage.executed[0]["task_id"] == context.task.task_id
    assert usage.executed[0]["test_observed"] is True


def test_material_exposed_after_freezing_blocks_a_formal_result(tmp_path):
    plan = _one_class_plan(tmp_path)
    usage = FakeUsage({})
    handler, context, store = _run_fixture(tmp_path, plan)
    handler._usage = usage
    # The same material became training-exposed after the plan was frozen.
    usage.by_image_id = {"m1": {"excluded": True, "state": "used", "history_scope_complete": True}}
    with pytest.raises(ValueError, match="已被该算法训练暴露"):
        handler.run(context)
    assert store.get("p", "meval_w")["status"] == "FAILED"
    assert usage.executed == [], "no exposure may be registered when the run is refused"


# --------------------------------------------- late history gate (R9-02)
def test_a_concurrent_training_exposure_after_inference_blocks_the_result(tmp_path):
    """The publish-time fence must see exposure that appeared during inference."""
    plan = _one_class_plan(tmp_path)
    usage = FakeUsage({})
    handler, context, store = _run_fixture(tmp_path, plan)
    handler._usage = usage
    record_execution = usage.record_execution

    def expose_during_inference(task_id, **kwargs):
        record_execution(task_id, **kwargs)
        # A training run admitted while this evaluation was scoring.
        usage.by_image_id = {"m1": {"excluded": True, "state": "used",
                                    "history_scope_complete": True}}

    usage.record_execution = expose_during_inference
    with pytest.raises(ValueError, match="TRAINING_TEST_HISTORY_EXPOSURE"):
        handler.run(context)
    assert store.get("p", "meval_w")["status"] == "FAILED"
    assert store.get("p", "meval_w")["metrics"] == {}


def test_an_unhealthy_history_index_blocks_publication(tmp_path):
    plan = _one_class_plan(tmp_path)
    usage = FakeUsage({}, coverage="unknown")
    usage.index_health = "incompatible"
    handler, context, store = _run_fixture(tmp_path, plan)
    handler._usage = usage
    original = usage.query_filter

    def unhealthy(project_id, algorithm_id, rows, *, role="test", **kwargs):
        result = original(project_id, algorithm_id, rows, role=role, **kwargs)
        return {**result, "index_health": "incompatible"}

    usage.query_filter = unhealthy
    with pytest.raises(ValueError, match="TRAINING_HISTORY_INDEX_UNAVAILABLE"):
        handler.run(context)
    assert store.get("p", "meval_w")["status"] == "FAILED"


def test_a_single_class_cohort_still_scores_correctly(tmp_path):
    plan = _freeze(
        tmp_path,
        annotations_by_id={"m1": _annotated([BOX])},
        models=["v1"],
        model_labels_by_version={"v1": _model_labels("smoke")},
    )
    write_plan(tmp_path, plan)
    class Task:
        task_id = "modeleval-meval_single"
        project_id = "p"
        kind = TaskKind.MODEL_EVALUATION
        resource_key = "model.evaluation"
        payload_ref = "payload.json"
        attempt = 1

    payload = {"evaluation_id": "meval_single", "plan_digest": plan["plan_digest"], "version_id": "v1"}
    store = open_store(tmp_path)
    store.create({
        "evaluation_id": "meval_single", "batch_id": "b1", "project_id": "p", "algorithm_id": "a",
        "version_id": "v1", "evaluation_key": "k1", "plan_digest": plan["plan_digest"],
        "model_sha256": "a" * 64, "benchmark_scope_id": plan["benchmark_scope"]["scope_id"],
        "status": "QUEUED", "created_at": utc_now(),
    })
    artifacts = FakeArtifacts(tmp_path / "artifacts", payload)

    def materialize(_row):
        data = _image_bytes()
        class Resolved:
            path = tmp_path / "single.jpg"
            content_sha256 = hashlib.sha256(data).hexdigest()
        Resolved.path.write_bytes(data)
        return Resolved()

    handler = ModelEvaluationHandler(
        tmp_path, materialize=materialize,
        predictor=lambda _p: (lambda _i: [{"class_id": 0, "confidence": 0.9,
                                           "box": [4.0, 3.0, 14.0, 11.0]}]),
        usage=FakeUsage({}),
    )
    status, _ref = handler.run(FakeContext(Task(), artifacts, payload))
    assert status is TaskStatus.SUCCEEDED
    assert store.get("p", "meval_single")["metrics"]["metrics/mAP50(B)"] == pytest.approx(1.0)


# ---------------------------------------------- model weight identity (FIX-03)
def _run_fixture(tmp_path, plan, *, evaluation_id="meval_w"):
    class Task:
        task_id = f"modeleval-{evaluation_id}"
        project_id = "p"
        kind = TaskKind.MODEL_EVALUATION
        resource_key = "model.evaluation"
        payload_ref = "payload.json"
        attempt = 1

    payload = {"evaluation_id": evaluation_id, "plan_digest": plan["plan_digest"], "version_id": "v1"}
    store = open_store(tmp_path)
    store.create({
        "evaluation_id": evaluation_id, "batch_id": "b1", "project_id": "p", "algorithm_id": "a",
        "version_id": "v1", "evaluation_key": f"k-{evaluation_id}", "plan_digest": plan["plan_digest"],
        "model_sha256": plan["versions"][0]["model_sha256"],
        "benchmark_scope_id": plan["benchmark_scope"]["scope_id"],
        "status": "QUEUED", "created_at": utc_now(),
    })

    def materialize(_row):
        data = _image_bytes()
        class Resolved:
            path = tmp_path / f"{evaluation_id}.jpg"
            content_sha256 = hashlib.sha256(data).hexdigest()
        Resolved.path.write_bytes(data)
        return Resolved()

    handler = ModelEvaluationHandler(
        tmp_path, materialize=materialize,
        predictor=lambda _p: (lambda _i: [{"class_id": 0, "confidence": 0.9,
                                           "box": [4.0, 3.0, 14.0, 11.0]}]),
        usage=FakeUsage({}),
    )
    return handler, FakeContext(Task(), FakeArtifacts(tmp_path / "artifacts", payload), payload), store


def _one_class_plan(tmp_path, **overrides):
    plan = _freeze(
        tmp_path,
        annotations_by_id={"m1": _annotated([BOX])},
        models=["v1"],
        model_labels_by_version={"v1": _model_labels("smoke")},
    )
    write_plan(tmp_path, plan)
    return plan


def test_a_normal_model_identity_is_verified_and_loaded_from_a_private_copy(tmp_path):
    plan = _one_class_plan(tmp_path)
    handler, context, store = _run_fixture(tmp_path, plan)
    status, _ref = handler.run(context)
    assert status is TaskStatus.SUCCEEDED
    copy = context.artifacts.artifact_path(context.task.task_id, "work") / "model" / \
        f"{plan['versions'][0]['model_sha256']}.pt"
    assert copy.is_file(), "the run must load a private, digest-verified copy"


def test_replacing_the_model_after_admission_aborts_the_run(tmp_path):
    plan = _one_class_plan(tmp_path)
    handler, context, store = _run_fixture(tmp_path, plan)
    tampered = Path(plan["versions"][0]["model_path"])
    tampered.write_bytes(b"replaced-after-admission")
    with pytest.raises(ValueError, match="摘要与冻结身份不一致"):
        handler.run(context)
    assert store.get("p", "meval_w")["status"] == "FAILED"


def test_a_missing_model_file_aborts_the_run(tmp_path):
    plan = _one_class_plan(tmp_path)
    handler, context, store = _run_fixture(tmp_path, plan)
    Path(plan["versions"][0]["model_path"]).unlink()
    with pytest.raises(ValueError, match="模型文件不存在"):
        handler.run(context)
    assert store.get("p", "meval_w")["status"] == "FAILED"


def test_recovery_never_reruns_a_published_or_cancelled_result(tmp_path):
    plan = _one_class_plan(tmp_path)
    handler, context, store = _run_fixture(tmp_path, plan)
    assert handler.run(context)[0] is TaskStatus.SUCCEEDED
    calls = []
    handler._predictor = lambda _path: (calls.append(_path) or (lambda _i: []))
    # A published run is returned from persisted evidence, not re-executed.
    status, ref = handler.recover(context)
    assert status is TaskStatus.SUCCEEDED and ref == "evaluation-attempt-1.json"
    assert calls == [], "recovery must not load the model for a finished run"

    # A cancelled run is not silently revived either (separate run identity).
    cancelled_dir = tmp_path / "cancelled"
    cancelled_dir.mkdir()
    cancelled_plan = _one_class_plan(cancelled_dir)
    cancelled_handler, cancelled_context, cancelled_store = _run_fixture(
        cancelled_dir, cancelled_plan, evaluation_id="meval_c",
    )
    cancelled_store.finish("meval_c", task_id="modeleval-meval_c", attempt=1,
                           status="CANCELLED", error="cancel request")
    assert cancelled_handler.recover(cancelled_context)[0] is TaskStatus.CANCELLED
    assert calls == []


def test_a_retired_version_cannot_be_evaluated(tmp_path):
    from contextlib import closing
    import sqlite3

    plan = _one_class_plan(tmp_path)
    handler, context, store = _run_fixture(tmp_path, plan)
    from platform_core.algorithm_sql_store import AlgorithmSqlStore
    from platform_core.version_retirement_schema import ensure_schema
    from platform_core.version_retirement_store import set_tombstone_state

    store_db = AlgorithmSqlStore(tmp_path / "projects" / "p" / "algorithms.json").db_path
    with closing(sqlite3.connect(str(store_db))) as connection:
        connection.row_factory = sqlite3.Row
        ensure_schema(connection, now=utc_now())
        connection.execute(
            "INSERT INTO version_retirements(operation_id,project_id,algorithm_id,action,"
            "retirement_version_id,request_fingerprint,stage,gate_state,fence_token,"
            "lease_owner,plan_json,remote_receipts_json,created_at,updated_at)"
            " VALUES('op','p','a','rollback','v1','fp','PREPARED','RETIRING','tok','w','{}','[]',?,?)",
            (utc_now(), utc_now()),
        )
        set_tombstone_state(connection, project_id="p", operation_id="op", state="RETIRING", now=utc_now())
        connection.execute(
            "INSERT INTO version_retirement_tombstones(project_id,algorithm_id,version_id,state,"
            "external_algo_version_id,operation_id,created_at,updated_at)"
            " VALUES('p','a','v1','RETIRING','','op',?,?)", (utc_now(), utc_now()),
        )
        connection.commit()
    with pytest.raises(ValueError, match="退役"):
        handler.run(context)
    assert store.get("p", "meval_w")["status"] == "FAILED"
