"""Isolated acceptance server for the independent-evaluation browser chain.

TEST/ISOLATION ONLY. This process is never a production server:

* it builds a temporary data directory (real PNG bytes, formal GT, one registered
  algorithm version with real weight bytes, real negative pools) under the system temp
  directory and removes it on exit;
* it exposes the *real* picker/SEL router, the real ModelEvaluationService, the real
  TaskRepository/WorkerContext and the real ModelEvaluationHandler, with formal
  admission enabled **only** through this isolated configuration;
* it adds a small test-only endpoint to run one claimed evaluation Task synchronously,
  so a browser acceptance can observe a genuinely executed run instead of a mocked one.

It listens on 127.0.0.1 only and serves the built Vue app from ``static/vue-app``.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    # The server is launched by path, so the repository root is not on sys.path.
    sys.path.insert(0, str(ROOT))
PROJECT = "demo"
ALGORITHM = "demo-alg"
VERSION_ID = "v1"
ORDINARY_COUNT = 8
GT_BOX = (40, 30, 200, 150)
WIDTH, HEIGHT = 320, 240


def _png(color) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (WIDTH, HEIGHT), color).save(buffer, format="PNG")
    return buffer.getvalue()


def build_workspace(data_dir: Path) -> dict:
    """Create the isolated project, materials, GT, pools and the algorithm version."""
    from platform_core.algorithm_sql_store import AlgorithmSqlStore
    from platform_core.annotation_repository import AnnotationRepository
    from platform_core.material_repository import MaterialRepository
    from platform_core.negative_pool import open_negative_pool
    from platform_core.training_material_usage import TrainingMaterialUsage

    project_path = data_dir / "projects" / PROJECT
    project_path.mkdir(parents=True)
    materials: dict[str, Path] = {}
    entries: list[dict] = []
    # Eight ordinary positives + two ordinary formal confirmed-empty negatives are
    # the ten members the browser acceptance ticks. Pool negatives stay OUT of the
    # plan on purpose: pool sources are training-only and must not be offered by
    # the independent-evaluation picker.
    plan_ids = [f"ord-{index:02d}" for index in range(ORDINARY_COUNT)]
    plan_ids += ["ord-empty-00", "ord-empty-01"]
    # Pool negatives stay as real pool members so the acceptance can prove the
    # evaluation picker never offers them; they are not part of the cohort.
    pool_ids = ["neg-project", "neg-algorithm"]
    # Two extra positives prove that un-ticked materials never leak into the cohort.
    spare_ids = ["spare-00", "spare-01"]
    for index, material_id in enumerate(plan_ids + pool_ids + spare_ids):
        path = data_dir / "images" / f"{material_id}.png"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(_png((40 + index * 15, 90 + (index % 5) * 20, 200 - index * 8)))
        materials[material_id] = path
        negative = material_id.startswith("neg-") or material_id.startswith("ord-empty-")
        entries.append({
            "id": material_id, "filename": path.name, "storage_source_id": "default_local",
            "storage_type": "local", "object_key": f"uploads/{path.name}",
            "content_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "size_bytes": path.stat().st_size, "processing_status": "processed",
            "box_count": 0 if negative else 1, "annotated": True,
            "labels": [] if negative else ["fire"], "width": WIDTH, "height": HEIGHT,
            "created_at": f"2026-12-01T09:{index:02d}:00+00:00",
        })
    MaterialRepository(project_path).upsert_many(entries)
    (project_path / "meta.json").write_text(json.dumps({
        "labels": ["fire", "person"],
        "label_meta": [{"code": "fire", "status": "active"},
                       {"code": "person", "status": "active"}],
    }), encoding="utf-8")
    AnnotationRepository(project_path).upsert_many([{
        "image_id": row["id"],
        "annotation_state": ("confirmed_empty" if str(row["id"]).startswith(("neg-", "ord-empty-")) else "annotated"),
        "annotation_scope": (["fire", "person"] if str(row["id"]).startswith(("neg-", "ord-empty-")) else ["fire"]),
        "boxes": [] if str(row["id"]).startswith(("neg-", "ord-empty-")) else [
            {"id": f"box-{row['id']}", "label": "fire",
             "x1": GT_BOX[0], "y1": GT_BOX[1], "x2": GT_BOX[2], "y2": GT_BOX[3]}],
    } for row in entries])
    pool = open_negative_pool(MaterialRepository(project_path))
    project_pool = pool.members(["neg-project"])
    algorithm_pool = pool.members(["neg-algorithm"], algorithm_id=ALGORITHM)

    weights = data_dir / "models" / "v1.pt"
    weights.parent.mkdir(parents=True)
    weights.write_bytes(b"deterministic browser-acceptance weights")
    version = {
        "id": VERSION_ID, "version_name": "验收 V1", "framework": "ultralytics",
        "algorithm_id": ALGORITHM,
        "model_sha256": hashlib.sha256(weights.read_bytes()).hexdigest(),
        "stored_path": str(weights), "training_status": "SUCCEEDED",
        "artifact_verified": True, "trainable": True,
        "label_schema": [{"class_id": 0, "code": "fire"}, {"class_id": 1, "code": "person"}],
    }
    algorithm = {"id": ALGORITHM, "name": "隔离验收算法", "source_type": "LOCAL",
                 "current_version_id": VERSION_ID, "versions": [version]}
    catalog = AlgorithmSqlStore(project_path / "algorithms.json")
    catalog.ensure_ready()
    catalog.replace_all([dict(algorithm)])
    task_path = data_dir / "task_runtime" / "tasks.sqlite3"
    task_path.parent.mkdir(parents=True)
    sqlite3.connect(task_path).close()
    TrainingMaterialUsage(task_path).mark_coverage(PROJECT, ALGORITHM, complete=True)
    return {"materials": materials, "entries": entries, "version": version,
            "algorithm": algorithm, "task_path": task_path,
            "pool_project": project_pool, "pool_algorithm": algorithm_pool}


def create_app(data_dir: Path) -> FastAPI:
    from platform_core.annotation_repository import AnnotationRepository
    from platform_core.material_repository import MaterialRepository
    from platform_core.model_evaluation_api import create_model_evaluation_router
    from platform_core.model_evaluation_service import (
        ModelEvaluationDependencies, ModelEvaluationService,
    )
    from platform_core.model_evaluation_tasks import ModelEvaluationHandler, open_store
    from platform_core.task_runtime import ArtifactStore, TaskKind, TaskRepository, TaskStatus
    from platform_core.task_runtime.models import utc_now
    from platform_core.task_runtime.worker import WorkerContext
    from platform_core.training_material_picker_api import training_material_picker_router
    from platform_core.training_material_usage import TrainingMaterialUsage

    workspace = build_workspace(data_dir)
    project_path = data_dir / "projects" / PROJECT
    task_path = Path(workspace["task_path"])
    artifacts = ArtifactStore(data_dir / "task_runtime" / "artifacts")
    tasks = TaskRepository(task_path)
    version = workspace["version"]
    algorithm = workspace["algorithm"]
    materials_by_id = workspace["materials"]

    def read_algorithm(_project_id: str, _algorithm_id: str):
        return dict(algorithm)

    def resolve_ancestry(_project_id: str, _algorithm_id: str, _version_ids):
        # A from-scratch model has no ancestors; that is complete evidence.
        return {"ancestry": [], "unknown_parent_version_ids": [], "cycle_evidence": [],
                "complete": True, "verified_parent_task_ids": []}

    service = ModelEvaluationService(ModelEvaluationDependencies(
        data_dir=lambda: data_dir,
        project_dir=lambda _pid: project_path,
        read_algorithm=read_algorithm,
        task_repository=lambda: tasks,
        task_artifacts=lambda: artifacts,
        store=lambda: open_store(data_dir),
        material_repository=lambda _pid: MaterialRepository(project_path),
        annotation_repository=lambda _pid: AnnotationRepository(project_path),
        usage_index=lambda: TrainingMaterialUsage(task_path),
        authorize_project=lambda _pid: None,
        now=utc_now,
        inspect_labels=lambda _path: {"labels": version["label_schema"]},
        resolve_ancestry=resolve_ancestry,
    ))

    def read_material_content(_project_id: str, image_id: str, expected_sha256: str):
        path = materials_by_id.get(image_id)
        if path is None:
            raise HTTPException(404, detail="素材不存在")
        digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        if digest != expected_sha256:
            raise HTTPException(409, detail="原图代际已变化，请重新载入标注")
        return FileResponse(path)

    app = FastAPI()

    @app.get("/api/health")
    def health():
        return {"ok": True, "isolated": True}

    @app.get("/api/auth/session")
    def session():
        return {"authenticated": True, "user": {"username": "验收用户"}}

    @app.get("/api/projects")
    def projects():
        return [{"id": PROJECT, "name": "隔离验收项目"}]

    @app.get("/api/v53/bootstrap/snapshot")
    def bootstrap():
        return {"ok": True, "project": {"id": PROJECT, "name": "隔离验收项目"},
                "projects": [{"id": PROJECT, "name": "隔离验收项目"}], "pages": [], "labels": []}

    @app.get("/api/v12/projects/{project_id}/algorithms")
    def algorithm_list(project_id: str):
        summary = {**algorithm, "algorithm_type": "yolo_ultralytics", "industry": "消防",
                   "current_version": {"id": VERSION_ID, "version_name": "验收 V1"},
                   "version_count": 1, "map50_percent": 91.2, "successful_training_count": 1,
                   "trainable": True, "updated_at": "2026-12-18T02:00:00Z"}
        summary.pop("versions", None)
        return {"ok": True, "project_id": project_id, "items": [summary],
                "total": 1, "page": 1, "page_size": 10,
                "filter_options": {"algorithm_type": [], "industry": [], "source_type": [],
                                   "training_state": [], "sort": []}, "categories": []}

    @app.get("/api/v12/projects/{project_id}/algorithms/{algorithm_id}")
    def algorithm_detail(project_id: str, algorithm_id: str, version_id: str = ""):
        if version_id:
            return {"ok": True, "project_id": project_id, "algorithm_id": algorithm_id,
                    "algorithm": algorithm, "version": version,
                    "artifacts": {"items": [], "total": 0, "truncated": False}}
        return {"ok": True, "project_id": project_id, "algorithm_id": algorithm_id,
                "algorithm": algorithm, "versions": algorithm["versions"],
                "items": algorithm["versions"], "total": 1, "page": 1, "page_size": 20}

    @app.get("/api/v44/projects/{project_id}/jobs/{job_id}/report")
    def training_report(project_id: str, job_id: str):
        return {"ok": True, "project_id": project_id, "job_id": job_id,
                "algorithm_id": ALGORITHM, "version_id": VERSION_ID,
                "status": "succeeded", "metrics": {}, "history": [], "items": []}

    @app.post("/api/_test/run-evaluation/{task_id}")
    def run_evaluation(task_id: str):
        """Run one claimed evaluation Task with the real handler (isolated acceptance)."""
        def materialize(row):
            material_id = str(row.get("image_id") or row.get("id") or "")
            path = materials_by_id[material_id]
            return SimpleNamespace(path=path,
                                   content_sha256=hashlib.sha256(path.read_bytes()).hexdigest())

        def predictor(_model_path):
            def predict(image_path):
                # One deterministic miss produces a real FP + FN pair; the two
                # confirmed-empty materials produce real FPs. Everything else matches
                # its GT box exactly, so the report reflects genuine scoring.
                if Path(image_path).stem == "ord-00":
                    return [{"class_id": 0, "confidence": 0.7, "box": [5, 5, 60, 60]}]
                return [{"class_id": 0, "confidence": 0.9, "box": list(GT_BOX)}]
            return predict

        lease = tasks.claim_next("browser-acceptance-worker", (TaskKind.MODEL_EVALUATION,),
                                 ("evaluation.runtime",))
        if lease is None or lease.task.task_id != task_id:
            raise HTTPException(409, detail="该评测任务当前不可领取")
        handler = ModelEvaluationHandler(data_dir, materialize=materialize,
                                         predictor=predictor, repository=lambda _p: tasks)
        context = WorkerContext(task=lease.task, lease=lease, repository=tasks, artifacts=artifacts)
        status, ref = handler.run(context)
        tasks.finish(task_id, lease.lease_token, TaskStatus.SUCCEEDED, result_ref=ref)
        return {"ok": True, "status": status.value, "result_ref": ref}

    @app.get("/api/_test/evaluation/{evaluation_id}/members")
    def evaluation_members(evaluation_id: str):
        """The actually frozen member identities of one isolated evaluation."""
        from platform_core.model_evaluation_service import read_plan

        record = open_store(data_dir).get(PROJECT, evaluation_id)
        if record is None:
            raise HTTPException(404, detail="评测不存在")
        plan = read_plan(data_dir, record["plan_digest"])
        return {"ok": True, "evaluation_id": evaluation_id,
                "image_ids": [row["image_id"] for row in plan["images"]],
                "count": len(plan["images"])}

    app.include_router(create_model_evaluation_router(
        lambda: service,
        operator_from_request=lambda _request: "browser-acceptance",
        admission_enabled=lambda: True,  # isolated acceptance only
        material_content_reader=read_material_content,
    ))
    app.include_router(training_material_picker_router(
        lambda pid: {"id": pid} if pid == PROJECT else None,
        lambda: data_dir,
        algorithm_provider=lambda _pid, _aid: dict(algorithm),
    ))
    app.mount("/app", StaticFiles(directory=str(ROOT / "static" / "vue-app"), html=True), name="app")
    app.mount("/static", StaticFiles(directory=str(ROOT / "static")), name="static")

    @app.get("/{full_path:path}")
    def spa_fallback(full_path: str):
        # Unknown API calls return a benign empty payload; every business endpoint the
        # acceptance depends on is registered above and hits the real owner.
        if full_path.startswith("api/"):
            return JSONResponse({"ok": True, "items": [], "total": 0})
        return FileResponse(ROOT / "static" / "vue-app" / "index.html")

    return app


def main() -> None:
    import uvicorn

    data_dir = Path(os.environ.get("MC_EVAL_ACCEPTANCE_DATA")
                    or tempfile.mkdtemp(prefix="model-evaluation-acceptance-"))
    owns = not os.environ.get("MC_EVAL_ACCEPTANCE_DATA")
    port = int(os.environ.get("MC_EVAL_ACCEPTANCE_PORT", "8077"))
    try:
        uvicorn.run(create_app(data_dir), host="127.0.0.1", port=port, log_level="warning")
    finally:
        if owns:
            shutil.rmtree(data_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
