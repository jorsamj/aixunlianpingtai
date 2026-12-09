"""HTTP boundary for the isolated mother-model evaluation workbench.

Everything here is project scoped and uses the existing TaskRepository,
TaskArtifactStore and payload publication contract. No algorithm or version is
created, and nothing is written into an algorithm evaluation report.
"""
from __future__ import annotations

import io
from typing import Any, Callable, Mapping

from fastapi import APIRouter, HTTPException, Query, Request, UploadFile, File

from .errors import PlatformError
from .mother_model_evaluation import (
    ALLOWED_IMG_SIZES,
    DEFAULT_CONFIDENCE,
    DEFAULT_IMG_SIZE,
    DEFAULT_NMS_IOU,
    MAX_RUNS_PER_BATCH,
    MODE_METRICS,
    MODE_REVIEW,
    MotherModelEvaluationError,
    freeze_run_plan,
    normalize_runs,
    normalize_samples,
    plan_digest,
)
from .mother_model_evaluation_store import (
    MotherModelEvaluationStore,
    dataset_root,
    new_identifier,
    store_path,
)
from .mother_model_evaluation_tasks import (
    CAPABILITY,
    DETECTIONS_REF,
    PAGE_SIZE,
    PLAN_REF,
    RESOURCE_KEY,
)
from .task_runtime import TaskKind, TaskRecord, TaskStatus
from .task_runtime.payload_publications import PayloadPublicationIdentity

MAX_UPLOAD_BYTES = 20 * 1024 * 1024


def _operator(request: Request) -> str:
    """The verified operator, when the session owner exposes one."""
    holder = getattr(getattr(request, "state", None), "username", None)
    if holder:
        return str(holder)
    try:
        session = request.session
    except (AssertionError, RuntimeError):
        session = None
    if isinstance(session, Mapping):
        value = session.get("username") or session.get("user")
        if value:
            return str(value)
    return str(request.headers.get("x-user") or "")


def _error(error: MotherModelEvaluationError) -> PlatformError:
    """The product error envelope keeps the stable business code visible."""
    return PlatformError(code=error.code, message=str(error),
                         detail=str(error), solution="请核对本次评测配置后重试。",
                         status_code=error.status_code)


def _refuse(code: str, message: str, status_code: int = 422) -> PlatformError:
    return PlatformError(code=code, message=message, detail=message,
                         solution="请核对本次评测配置后重试。",
                         status_code=status_code)


def create_mother_model_evaluation_router(
    *,
    get_project: Callable[[str], Any],
    project_dir: Callable[[str], Any],
    data_dir: Callable[[], Any],
    shared_task_repository: Callable[[], Any],
    shared_task_artifacts: Callable[[], Any],
    eligible_models: Callable[[str], list[dict[str, Any]]],
) -> APIRouter:
    router = APIRouter()
    prefix = "/api/v62/projects/{project_id}/mother-model-evaluations"

    def store(project_id: str) -> MotherModelEvaluationStore:
        get_project(project_id)
        return MotherModelEvaluationStore(store_path(project_dir(project_id)))

    def batch_or_404(project_id: str, batch_id: str) -> dict[str, Any]:
        batch = store(project_id).get_batch(batch_id)
        if batch is None:
            raise _refuse("MOTHER_EVAL_BATCH_NOT_FOUND", "评测批次不存在", 404)
        return batch

    def run_summary(batch: Mapping[str, Any], run: Mapping[str, Any],
                    reviews: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
        """Honest per-run numbers: task result + manual review, never accuracy."""
        artifacts = shared_task_artifacts()
        result = {}
        try:
            result = artifacts.read_json(str(run["task_id"]), "result.json", default={}) or {}
        except Exception:  # noqa: BLE001 - a missing result is simply unknown
            result = {}
        sample_reviews = [row for row in reviews.values()
                          if str(row.get("run_id")) == str(run.get("run_id"))]
        counts = {"reviewed": 0, "unreviewed": 0, "correct": 0,
                  "false_positive": 0, "false_negative": 0, "both": 0}
        for row in sample_reviews:
            state = str(row.get("state") or "unreviewed")
            if state == "unreviewed":
                continue
            counts["reviewed"] += 1
            if state in counts:
                counts[state] += 1
        total = int(batch.get("sample_count") or result.get("sample_count") or 0)
        counts["unreviewed"] = max(0, total - counts["reviewed"])
        return {
            "sample_count": total,
            "processed_count": int(result.get("processed_count") or 0),
            "failed_count": int(result.get("failed_count") or 0),
            "detection_count": int(result.get("detection_count") or 0),
            "total_ms": (result.get("timing") or {}).get("total_ms"),
            "phases_measured": (result.get("timing") or {}).get("phases_measured"),
            "review": counts,
            # No accuracy/precision/mAP is claimed without verified GT.
            "metrics": None,
        }

    def reconcile(batch: Mapping[str, Any]) -> dict[str, Any]:
        """Displayed run state always comes from the durable Task, not the file."""
        repository = shared_task_repository()
        reviews = dict(batch.get("reviews") or {})
        runs = []
        for row in batch.get("runs") or ():
            task = repository.get(str(row.get("task_id") or ""))
            status = str(row.get("status") or "pending")
            if task is not None:
                value = getattr(task.status, "value", task.status)
                status = {"QUEUED": "pending", "RUNNING": "running",
                          "SUCCEEDED": "succeeded", "FAILED": "failed",
                          "CANCELLED": "cancelled",
                          "CANCEL_REQUESTED": "cancelled"}.get(str(value), status)
            runs.append({**row, "status": status,
                         "summary": run_summary(batch, row, reviews)})
        from .mother_model_evaluation import batch_status

        return {**dict(batch), "runs": runs, "status": batch_status(runs)}

    # -- models ----------------------------------------------------------
    @router.get(f"{prefix}/models")
    def list_eligible_models(project_id: str):
        get_project(project_id)
        return {"ok": True, "items": eligible_models(project_id),
                "limits": {"img_sizes": list(ALLOWED_IMG_SIZES),
                           "max_runs": MAX_RUNS_PER_BATCH,
                           "defaults": {"imgsz": DEFAULT_IMG_SIZE,
                                        "confidence": DEFAULT_CONFIDENCE,
                                        "iou": DEFAULT_NMS_IOU}}}

    # -- isolated samples -------------------------------------------------
    @router.post(f"{prefix}/datasets/{{dataset_id}}/samples")
    async def upload_samples(project_id: str, dataset_id: str,
                             files: list[UploadFile] = File(default=[])):
        get_project(project_id)
        owner = store(project_id)
        from PIL import Image

        accepted: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []
        for upload in files:
            payload = await upload.read(MAX_UPLOAD_BYTES + 1)
            name = str(getattr(upload, "filename", "") or "")
            if len(payload) > MAX_UPLOAD_BYTES:
                rejected.append({"filename": name, "error": "文件超过允许的大小"})
                continue
            try:
                with Image.open(io.BytesIO(payload)) as image:
                    image.verify()
                with Image.open(io.BytesIO(payload)) as image:
                    width, height = image.size
                    fmt = str(image.format or "").upper()
            except Exception:
                rejected.append({"filename": name, "error": "无法解码为真实图片"})
                continue
            try:
                accepted.append(owner.register_sample(
                    project_dir(project_id), dataset_id=dataset_id,
                    filename=name, payload=payload,
                    content_type=f"image/{(fmt or '').lower()}",
                    width=width, height=height))
            except MotherModelEvaluationError as error:
                rejected.append({"filename": name, "error": str(error)})
        if not accepted and rejected:
            raise _refuse("MOTHER_EVAL_SAMPLE_REJECTED", "所有上传文件都被拒绝")
        return {"ok": True, "dataset_id": dataset_id, "accepted": accepted,
                "rejected": rejected}

    @router.get(f"{prefix}/datasets/{{dataset_id}}/samples/{{sample_id}}/image")
    def sample_image(project_id: str, dataset_id: str, sample_id: str):
        get_project(project_id)
        root = dataset_root(project_dir(project_id), dataset_id)
        for candidate in root.glob(f"{sample_id}.*"):
            if candidate.is_file():
                from fastapi.responses import FileResponse

                return FileResponse(candidate)
        raise _refuse("MOTHER_EVAL_SAMPLE_MISSING", "评测素材不存在", 404)

    # -- batch creation ---------------------------------------------------
    @router.post(prefix)
    def create_batch(project_id: str, payload: Mapping[str, Any], request: Request):
        get_project(project_id)
        data = dict(payload or {})
        owner = store(project_id)
        try:
            return _create_batch(project_id, data, owner, request)
        except MotherModelEvaluationError as error:
            raise _error(error) from error

    def _create_batch(project_id: str, data: dict[str, Any],
                      owner: MotherModelEvaluationStore, request: Request):
        # Reusing a history batch copies its frozen sample identity; the caller
        # still gets a brand new batch and new task identities.
        reuse_id = str(data.get("reuse_of_batch_id") or "").strip()
        source_samples = []
        if reuse_id and not data.get("samples"):
            previous = owner.get_batch(reuse_id)
            if previous is None:
                raise MotherModelEvaluationError(
                    "MOTHER_EVAL_BATCH_NOT_FOUND", "要复用的历史评测批次不存在", 404)
            source_samples = [dict(row) for row in previous.get("samples") or ()]
            data = {**data, "samples": source_samples}
        samples = normalize_samples(data.get("samples") or ())
        catalogue = {str(row["asset_id"]): row for row in eligible_models(project_id)}
        categories = [str(code) for code in (data.get("categories") or ())]
        runs = normalize_runs(data.get("runs") or (), eligible_models=catalogue,
                              categories=categories)
        mode = str(data.get("mode") or MODE_REVIEW)
        if mode not in (MODE_REVIEW, MODE_METRICS):
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_MODE_INVALID", "评测方式无效")
        batch_id = new_identifier("mmeval")
        batch_name = str(data.get("name") or "").strip() or "母模型评测"
        operator = _operator(request)
        dataset_id = str(data.get("dataset_id") or "")
        repository = shared_task_repository()
        artifacts = shared_task_artifacts()
        run_rows: list[dict[str, Any]] = []
        created: list[dict[str, Any]] = []
        for run in runs:
            task_id = new_identifier("mmret")
            plan = freeze_run_plan(batch_id=batch_id, project_id=project_id,
                                   run=run, samples=samples, categories=categories,
                                   mode=mode, dataset_id=dataset_id, operator=operator)
            existing = repository.get(task_id)
            if existing is None:
                identity = PayloadPublicationIdentity(
                    task_id=task_id, project_id=project_id,
                    kind=TaskKind.MOTHER_MODEL_EVALUATION.value, phase="create",
                    expected_ref="", expected_parent_attempt=0,
                    intent={"batch_id": batch_id, "plan_digest": plan["plan_digest"],
                            "asset_id": run["asset_id"],
                            "imgsz": int(run["params"]["imgsz"])},
                )
                published = artifacts.prepare_payload_publication(identity, plan)
                repository.create(
                    TaskRecord.new(task_id, project_id,
                                   TaskKind.MOTHER_MODEL_EVALUATION,
                                   published.version.payload_ref, RESOURCE_KEY,
                                   required_capabilities=(CAPABILITY,)),
                    artifacts=artifacts)
            artifacts.atomic_write_json(task_id, PLAN_REF, plan)
            run_rows.append({
                "run_id": task_id,
                "task_id": task_id,
                "asset_id": run["asset_id"],
                "label": run["label"],
                "model_sha256": run["sha256"],
                "params": dict(run["params"]),
                "status": "pending",
                "plan_digest": plan["plan_digest"],
                "result_digest": "",
                "category_mapping": dict(run["category_mapping"]),
            })
            created.append({"task_id": task_id, "plan_digest": plan["plan_digest"]})
        record = {
            "batch_id": batch_id,
            "project_id": project_id,
            "name": batch_name,
            "mode": mode,
            "dataset_id": dataset_id,
            "categories": categories,
            "sample_count": len(samples),
            "samples": [dict(row) for row in samples],
            "runs": run_rows,
            "operator": operator,
            "status": "pending",
            "reviews": {},
            "reviewed_sample_count": 0,
        }
        stored = owner.create_batch(record)
        return {"ok": True, "batch": reconcile(stored), "tasks": created}

    # -- reads ------------------------------------------------------------
    @router.get(prefix)
    def list_batches(project_id: str, limit: int = Query(default=20, ge=1, le=100),
                     cursor: str = "", status: str = "", query: str = ""):
        get_project(project_id)
        page = store(project_id).list_batches(limit=limit, cursor=cursor,
                                             status=status, query=query)
        return {"ok": True, **page,
                "items": [reconcile(row) for row in page["items"]]}

    @router.get(f"{prefix}/{{batch_id}}")
    def get_batch(project_id: str, batch_id: str):
        return {"ok": True, "batch": reconcile(batch_or_404(project_id, batch_id))}

    @router.get(f"{prefix}/{{batch_id}}/runs/{{run_id}}/samples")
    def run_samples(project_id: str, batch_id: str, run_id: str,
                    page: int = Query(default=1, ge=1),
                    page_size: int = Query(default=PAGE_SIZE, ge=1, le=200)):
        batch = batch_or_404(project_id, batch_id)
        run = next((row for row in batch.get("runs") or ()
                    if str(row.get("run_id")) == str(run_id)), None)
        if run is None:
            raise _refuse("MOTHER_EVAL_RUN_NOT_FOUND", "评测运行不存在", 404)
        artifacts = shared_task_artifacts()
        shard = (page - 1) * page_size
        reference = DETECTIONS_REF if shard < PAGE_SIZE else (
            f"detections-{shard // PAGE_SIZE + 1}.json")
        payload = artifacts.read_json(str(run["task_id"]), reference, default={}) or {}
        items = list(payload.get("items") or ())
        offset = page_size - 1
        window = items[:page_size] if page == 1 else items[max(0, offset):offset + page_size]
        reviews = store(project_id).reviews_for(batch_id, run_id=str(run_id))
        decorated = []
        for row in window:
            key = f"{run_id}:{row.get('sample_id')}"
            decorated.append({**row, "review": reviews.get(key)})
        total = int(batch.get("sample_count") or len(items))
        return {"ok": True, "run_id": run_id, "page": page, "page_size": page_size,
                "total": total, "items": decorated,
                "has_next": bool(payload.get("items")) and len(items) >= page_size
                and shard + page_size < total}

    # -- manual review ----------------------------------------------------
    @router.post(f"{prefix}/{{batch_id}}/reviews")
    def save_review(project_id: str, batch_id: str, payload: Mapping[str, Any],
                    request: Request):
        batch = batch_or_404(project_id, batch_id)
        data = dict(payload or {})
        try:
            updated = store(project_id).put_review(
                batch_id,
                run_id=str(data.get("run_id") or ""),
                sample_id=str(data.get("sample_id") or ""),
                state=str(data.get("state") or "unreviewed"),
                note=str(data.get("note") or ""),
                box_keys=data.get("box_keys") or (),
                operator=_operator(request),
                expected_revision=int(batch.get("revision") or 0),
            )
        except MotherModelEvaluationError as error:
            raise _error(error) from error
        return {"ok": True, "review": updated["review"],
                "reviewed_sample_count": updated["batch"].get("reviewed_sample_count", 0)}

    # -- export -----------------------------------------------------------
    @router.get(f"{prefix}/{{batch_id}}/runs/{{run_id}}/export")
    def export_run(project_id: str, batch_id: str, run_id: str, format: str = "json"):
        batch = batch_or_404(project_id, batch_id)
        run = next((row for row in batch.get("runs") or ()
                    if str(row.get("run_id")) == str(run_id)), None)
        if run is None:
            raise _refuse("MOTHER_EVAL_RUN_NOT_FOUND", "评测运行不存在", 404)
        artifacts = shared_task_artifacts()
        rows: list[dict[str, Any]] = []
        page = 0
        while page < 20:
            reference = DETECTIONS_REF if page == 0 else f"detections-{page + 1}.json"
            payload = artifacts.read_json(str(run["task_id"]), reference, default=None)
            if not isinstance(payload, dict):
                break
            rows.extend(payload.get("items") or ())
            if len(payload.get("items") or ()) < PAGE_SIZE:
                break
            page += 1
        if format == "csv":
            import csv
            import io as _io
            from fastapi.responses import PlainTextResponse

            buffer = _io.StringIO()
            writer = csv.writer(buffer)
            writer.writerow(["run_id", "sample_id", "filename", "status", "class_id",
                             "class_name", "confidence", "x1", "y1", "x2", "y2",
                             "image_sha256", "model_sha256", "imgsz"])
            filenames = {str(row.get("sample_id")): str(row.get("filename") or "")
                         for row in batch.get("samples") or ()}
            for row in rows:
                base = [run_id, row.get("sample_id"), filenames.get(str(row.get("sample_id")), ""),
                        row.get("status"), "", "", "", "", "", "", "",
                        row.get("image_sha256"), row.get("model_sha256"),
                        (row.get("params") or {}).get("imgsz")]
                boxes = row.get("detections") or ((),)
                for box in (boxes or [None]):
                    if box is None:
                        writer.writerow(base)
                        continue
                    xyxy = list(box.get("xyxy") or ()) + ["", "", "", ""]
                    writer.writerow([base[0], base[1], base[2], base[3],
                                     box.get("class_id"), box.get("class_name"),
                                     box.get("confidence"), *xyxy[:4],
                                     base[11], base[12], base[13]])
            return PlainTextResponse(
                buffer.getvalue(), media_type="text/csv",
                headers={"Content-Disposition":
                         f'attachment; filename="{run_id}-detections.csv"'})
        return {"ok": True, "run_id": run_id,
                "model": {"asset_id": run.get("asset_id"),
                          "sha256": run.get("model_sha256")},
                "params": dict(run.get("params") or {}),
                "items": rows}

    # -- isolated ground truth and verified metrics ------------------------
    @router.post(f"{prefix}/{{batch_id}}/ground-truth")
    def save_ground_truth(project_id: str, batch_id: str, payload: Mapping[str, Any],
                          request: Request):
        batch = batch_or_404(project_id, batch_id)
        data = dict(payload or {})
        try:
            updated = store(project_id).put_ground_truth(
                batch_id,
                sample_id=str(data.get("sample_id") or ""),
                state=str(data.get("state") or "unannotated"),
                boxes=data.get("boxes") or (),
                expected_revision=int(batch.get("revision") or 0),
                operator=_operator(request),
            )
        except MotherModelEvaluationError as error:
            raise _error(error) from error
        return {"ok": True, "ground_truth": updated["ground_truth"],
                "gt_annotated_count": updated["batch"].get("gt_annotated_count", 0)}

    @router.get(f"{prefix}/{{batch_id}}/runs/{{run_id}}/metrics")
    def run_metrics(project_id: str, batch_id: str, run_id: str,
                    confidence: float = Query(default=0.25, gt=0.0, lt=1.0)):
        from .mother_model_evaluation_metrics import evaluate_categories

        batch = batch_or_404(project_id, batch_id)
        run = next((row for row in batch.get("runs") or ()
                    if str(row.get("run_id")) == str(run_id)), None)
        if run is None:
            raise _refuse("MOTHER_EVAL_RUN_NOT_FOUND", "评测运行不存在", 404)
        truth = store(project_id).ground_truth_for(batch_id)
        annotated = {key: row for key, row in truth.items()
                     if str(row.get("state")) != "unannotated"}
        if not annotated:
            raise _refuse(
                "MOTHER_EVAL_GT_REQUIRED",
                "还没有可用的独立 GT（已标注或已确认空目标），无法计算正式指标", 409)
        mapping = {int(item["source_class_id"]): str(item["category"])
                   for item in (run.get("category_mapping") or {}).get("mapping") or ()
                   if item.get("source_class_id") is not None}
        artifacts = shared_task_artifacts()
        rows: list[dict[str, Any]] = []
        page = 0
        while page < 20:
            reference = DETECTIONS_REF if page == 0 else f"detections-{page + 1}.json"
            payload = artifacts.read_json(str(run["task_id"]), reference, default=None)
            if not isinstance(payload, dict):
                break
            rows.extend(payload.get("items") or ())
            if len(payload.get("items") or ()) < PAGE_SIZE:
                break
            page += 1
        samples: list[dict[str, Any]] = []
        failed = 0
        for row in rows:
            sample_id = str(row.get("sample_id") or "")
            if str(row.get("status")) != "succeeded":
                failed += 1
                continue
            if sample_id not in annotated:
                continue
            gt = annotated[sample_id]
            categories = complete_range = bool(
                (batch.get("mode") == "metrics") or True)
            samples.append({
                "sample_id": sample_id,
                "ground_truth": [
                    {"category": str(item["category"]), "xyxy": item["xyxy"]}
                    for item in gt.get("boxes") or ()],
                "predictions": [
                    {"category": mapping.get(int(box.get("class_id", -1)), ""),
                     "confidence": float(box.get("confidence") or 0.0),
                     "xyxy": box.get("xyxy") or ()}
                    for box in (row.get("detections") or ())
                    if int(box.get("class_id", -1)) in mapping],
            })
        if not samples:
            raise _refuse(
                "MOTHER_EVAL_GT_REQUIRED",
                "本次运行没有同时具备 GT 与成功推理的样本，无法计算指标", 409)
        report = evaluate_categories(
            samples, categories=[str(code) for code in (batch.get("categories") or ())],
            confidence=confidence)
        report["coverage"] = {
            "evaluated_samples": len(samples),
            "failed_samples": failed,
            "excluded_unannotated": len(batch.get("samples") or ()) - len(annotated),
            "category_scope": "full_evaluation_categories",
            "unmapped_model_classes": "excluded_from_detection_scope",
            "complete_range": complete_range,
        }
        return {"ok": True, "run_id": run_id, "metrics": report}

    # -- cancellation -----------------------------------------------------
    @router.post(f"{prefix}/{{batch_id}}/cancel")
    def cancel_batch(project_id: str, batch_id: str):
        batch = batch_or_404(project_id, batch_id)
        repository = shared_task_repository()
        cancelled = 0
        for row in batch.get("runs") or ():
            task = repository.get(str(row.get("task_id") or ""))
            if task is None or task.status not in {TaskStatus.QUEUED, TaskStatus.RUNNING}:
                continue
            try:
                repository.request_cancel(task.task_id, reason="母模型评测由用户取消")
                cancelled += 1
            except Exception:  # a terminal task cannot be cancelled; skip it
                continue
        return {"ok": True, "cancelled": cancelled}

    return router


__all__ = ["create_mother_model_evaluation_router", "plan_digest"]
