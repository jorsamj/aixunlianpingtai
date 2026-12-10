"""HTTP boundary for the isolated mother-model evaluation workbench.

Everything here is project scoped and uses the existing TaskRepository,
TaskArtifactStore and payload publication contract. No algorithm or version is
created, and nothing is written into an algorithm evaluation report.
"""
from __future__ import annotations

import dataclasses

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
    utc_now,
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

    def _run_task(run: Mapping[str, Any]):
        repository = shared_task_repository()
        task = repository.get(str(run.get("task_id") or ""))
        if task is None:
            raise _refuse("MOTHER_EVAL_TASK_MISSING", "评测运行任务不存在", 404)
        return task

    def _legacy_snapshot(run: Mapping[str, Any]) -> dict[str, Any]:
        """Read-only compatibility view of a pre-contract run.

        Historic runs stored shards under fixed root names without a committed
        manifest. They stay viewable, but they are marked legacy_unverified and can
        never be presented as new formal evidence or feed a formal metric report.
        """
        artifacts = shared_task_artifacts()
        items: list[dict[str, Any]] = []
        page = 0
        while page < 20:
            reference = DETECTIONS_REF if page == 0 else f"detections-{page + 1}.json"
            body = artifacts.read_json(str(run["task_id"]), reference, default=None)
            if not isinstance(body, dict):
                break
            items.extend(body.get("items") or ())
            if len(body.get("items") or ()) < PAGE_SIZE:
                break
            page += 1
        return {"published": bool(items), "legacy": True, "items": items,
                "result": {}, "shards": [], "reference": ""}

    def run_snapshot(batch: Mapping[str, Any], run: Mapping[str, Any]) -> dict[str, Any]:
        """The one formal result view of a run (committed manifest first)."""
        from .mother_model_evaluation_results import read_run_result

        artifacts = shared_task_artifacts()
        task = _run_task(run)
        task_id = str(run.get("task_id") or "")
        # The Task's own frozen payload is authoritative; the batch projection is
        # only a fallback for callers whose task payload cannot be read.
        plan = None
        payload_ref = str(getattr(task, "payload_ref", "") or "")
        if payload_ref:
            candidate = artifacts.read_json(task_id, payload_ref, default=None)
            if not isinstance(candidate, dict) or not candidate:
                # A task that owns a published payload may never be read against a
                # batch projection: the frozen task input is the authority.
                raise _refuse("MOTHER_EVAL_PLAN_MISSING",
                              "评测任务的正式冻结输入缺失或不可读", 409)
            plan = candidate
        else:
            fallback = (batch.get("plans") or {}).get(task_id)
            if isinstance(fallback, dict) and fallback:
                plan = fallback
        snapshot = read_run_result(
            artifacts, task, plan=plan if isinstance(plan, dict) else None,
            project_id=str(batch.get("project_id") or ""))
        if not snapshot.get("published"):
            # A managed task (one that owns a payload publication) may never be read
            # through pre-contract root files: it either has a committed result or it
            # is still waiting. Only a task whose contract predates payload
            # publications, and which already reached a legal terminal state, may be
            # shown as legacy_unverified read-only evidence.
            status = str(getattr(getattr(task, "status", None), "value",
                                 getattr(task, "status", "")) or "").upper()
            historical = (not str(getattr(task, "payload_ref", "") or "")
                          and status in {"SUCCEEDED", "PARTIAL_SUCCESS", "FAILED",
                                         "CANCELLED"})
            if historical:
                legacy = _legacy_snapshot(run)
                if legacy["published"]:
                    return legacy
        return snapshot

    def run_summary(batch: Mapping[str, Any], run: Mapping[str, Any],
                    reviews: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
        """Honest per-run numbers: verified result + manual review, never accuracy."""
        try:
            snapshot = run_snapshot(batch, run)
        except MotherModelEvaluationError as error:
            return {"sample_count": int(batch.get("sample_count") or 0),
                    "processed_count": 0, "failed_count": 0, "detection_count": 0,
                    "total_ms": None, "phases_measured": None,
                    "review": {"reviewed": 0, "unreviewed": 0, "correct": 0,
                               "false_positive": 0, "false_negative": 0, "both": 0},
                    "metrics": None, "evidence": {"valid": False, "code": error.code,
                                                  "legacy": False, "published": False}}
        result = snapshot.get("result") or {}
        items = snapshot.get("items") or []
        if not result:
            result = {"sample_count": len(items),
                      "processed_count": sum(1 for row in items
                                             if str(row.get("status")) == "succeeded"),
                      "failed_count": sum(1 for row in items
                                          if str(row.get("status")) == "failed"),
                      "detection_count": sum(int(row.get("detection_count") or 0)
                                             for row in items),
                      "timing": {"total_ms": None, "phases_measured": False}}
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
            "evidence": {"valid": True, "code": "",
                         "legacy": bool(snapshot.get("legacy")),
                         "published": bool(snapshot.get("published")),
                         "result_digest": str((snapshot.get("result") or {}).get(
                             "result_digest") or "")},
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
                value = str(getattr(task.status, "value", task.status))
                # A cancel *request* is not a finished cancel: only the durable
                # CANCELLED state may be shown as cancelled.
                status = {"QUEUED": "pending", "RUNNING": "running",
                          "SUCCEEDED": "succeeded", "FAILED": "failed",
                          "PARTIAL_SUCCESS": "partial_success",
                          "CANCELLED": "cancelled",
                          "CANCEL_REQUESTED": "cancelling",
                          "CANCELLING": "cancelling"}.get(value, status)
                run_status = {"attempt": int(getattr(task, "attempt", 0) or 0),
                              "retry_of": str(getattr(task, "retry_of", "") or ""),
                              "cancel_requested": value in {"CANCEL_REQUESTED",
                                                            "CANCELLING"}}
            else:
                run_status = {"attempt": 0, "retry_of": "",
                              "cancel_requested": False}
            runs.append({**row, "status": status, **run_status,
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


    def _load_plan(artifacts, task_id: str, row: Mapping[str, Any]):
        try:
            plan = artifacts.read_json(task_id, PLAN_REF, default=None)
        except Exception:  # noqa: BLE001 - an unreadable plan is simply absent
            return None
        if isinstance(plan, dict) and str(plan.get("plan_digest") or "") == str(
                row.get("plan_digest") or ""):
            return plan
        return None

    def _run_for(row: Mapping[str, Any], runs, catalogue):
        asset_id = str(row.get("asset_id") or "")
        imgsz = int((row.get("params") or {}).get("imgsz") or 0)
        return next(item for item in runs
                    if item["asset_id"] == asset_id
                    and int(item["params"]["imgsz"]) == imgsz)

    def _request_digest(project_id: str, operator: str, data: dict[str, Any],
                        *, samples, runs, mode: str, categories) -> str:
        """Stable identity of one fully normalized creation request.

        Everything that can change an evaluation result belongs here; the explicit
        idempotency key is managed separately so the same key can be compared
        against a different payload.
        """
        import hashlib as _hashlib
        import json as _json

        payload = {
            "project_id": str(project_id),
            "operator": str(operator),
            "name": str(data.get("name") or ""),
            "mode": str(mode),
            "categories": [str(code) for code in categories],
            "dataset_id": str(data.get("dataset_id") or ""),
            "samples": [[row["sample_id"], row["sha256"], int(row["size_bytes"]),
                         int(row["width"]), int(row["height"])] for row in samples],
            "runs": [[row["asset_id"], row["sha256"], int(row["size_bytes"]),
                      dict(sorted((row.get("params") or {}).items())),
                      [dict(item) for item in (row.get("category_mapping") or {})
                       .get("mapping") or ()],
                      [dict(item) for item in row.get("source_classes") or ()]]
                     for row in runs],
        }
        return _hashlib.sha256(_json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
            default=str,
        ).encode("utf-8")).hexdigest()

    def _deterministic_id(prefix: str, seed: str) -> str:
        import hashlib as _hashlib

        return prefix + _hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]

    def _assert_task_identity(repository, artifacts, *, task_id: str,
                              project_id: str, plan: Mapping[str, Any]) -> None:
        """A reused task id must still be this evaluation's run, not a namesake."""
        task = repository.get(task_id)
        if task is None:
            return
        kind = str(getattr(getattr(task, "kind", None), "value", task.kind))
        if str(getattr(task, "project_id", "")) != str(project_id) or kind != (
                TaskKind.MOTHER_MODEL_EVALUATION.value):
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_TASK_IDENTITY_CONFLICT",
                "评测任务身份与预留记录不一致，拒绝复用该任务编号", 409)
        try:
            payload = artifacts.read_json(task_id, str(task.payload_ref), default=None)
        except Exception:  # noqa: BLE001 - an unreadable payload is absent evidence
            payload = None
        expected = str(plan.get("plan_digest") or "")
        # The published payload body is the frozen plan itself; the receipt keeps
        # the intent. Accept either shape, but never an unexplained payload.
        actual = ""
        if isinstance(payload, dict):
            actual = str(payload.get("plan_digest") or "")
            intent = payload.get("intent")
            if not actual and isinstance(intent, Mapping):
                actual = str(intent.get("plan_digest") or "")
        if actual != expected:
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_TASK_IDENTITY_CONFLICT",
                "评测任务的冻结输入与预留计划不一致", 409)

    def _ensure_run_task(repository, artifacts, *, project_id: str, task_id: str,
                         plan: Mapping[str, Any], batch_id: str) -> bool:
        """Create the task if it is absent; verify its identity if it exists."""
        if repository.get(task_id) is not None:
            _assert_task_identity(repository, artifacts, task_id=task_id,
                                  project_id=project_id, plan=plan)
            artifacts.atomic_write_json(task_id, PLAN_REF, plan)
            return False
        identity = PayloadPublicationIdentity(
            task_id=task_id, project_id=project_id,
            kind=TaskKind.MOTHER_MODEL_EVALUATION.value, phase="create",
            expected_ref="", expected_parent_attempt=0,
            intent={"batch_id": batch_id, "plan_digest": plan["plan_digest"],
                    "asset_id": plan["model"]["asset_id"],
                    "imgsz": int(plan["params"]["imgsz"])},
        )
        published = artifacts.prepare_payload_publication(identity, plan)
        repository.create(
            TaskRecord.new(task_id, project_id,
                           TaskKind.MOTHER_MODEL_EVALUATION,
                           published.version.payload_ref, RESOURCE_KEY,
                           required_capabilities=(CAPABILITY,)),
            artifacts=artifacts)
        artifacts.atomic_write_json(task_id, PLAN_REF, plan)
        return True

    def _finish_creation(owner, artifacts, repository, *, batch_id: str,
                         project_id: str) -> list[dict[str, Any]]:
        """Publish every planned run task and only then accept the batch."""
        batch = owner.get_batch(batch_id) or {}
        plans = batch.get("plans") or {}
        created: list[dict[str, Any]] = []
        for row in batch.get("runs") or ():
            task_id = str(row["task_id"])
            plan = plans.get(task_id)
            if not isinstance(plan, dict) or not plan:
                raise MotherModelEvaluationError(
                    "MOTHER_EVAL_CREATION_INCOMPLETE",
                    "创建预留缺少冻结计划，无法恢复", 409)
            if _ensure_run_task(repository, artifacts, project_id=project_id,
                                task_id=task_id, plan=plan, batch_id=batch_id):
                created.append({"task_id": task_id,
                                "plan_digest": plan["plan_digest"]})
        for row in batch.get("runs") or ():
            if repository.get(str(row["task_id"])) is None:
                raise MotherModelEvaluationError(
                    "MOTHER_EVAL_CREATION_INCOMPLETE",
                    "仍有评测运行任务未正式持久化", 409)
        owner.update_batch(batch_id, lambda stored: stored.update(
            {"state": "accepted", "status": "pending"}))
        return created

    def _create_batch(project_id: str, data: dict[str, Any],
                      owner: MotherModelEvaluationStore, request: Request):
        # Reusing a history batch copies its frozen sample identity; the caller
        # still gets a brand new batch and new task identities.
        reuse_id = str(data.get("reuse_of_batch_id") or "").strip()
        if reuse_id and not data.get("samples"):
            previous = owner.get_batch(reuse_id)
            if previous is None:
                raise MotherModelEvaluationError(
                    "MOTHER_EVAL_BATCH_NOT_FOUND", "要复用的历史评测批次不存在", 404)
            data = {**data, "samples": [dict(row) for row in previous.get("samples") or ()]}
        samples = normalize_samples(data.get("samples") or ())
        # Every sample is re-resolved from the project's own isolated dataset: the
        # client only selects, it never defines the bytes or the dimensions.
        resolved: list[dict[str, Any]] = []
        for row in samples:
            truth = owner.resolve_sample(
                project_dir(project_id),
                dataset_id=str(row.get("dataset_id") or data.get("dataset_id") or ""),
                sample_id=str(row["sample_id"]))
            if (truth["sha256"] != row["sha256"]
                    or int(truth["size_bytes"]) != int(row["size_bytes"])
                    or int(truth["width"]) != int(row["width"])
                    or int(truth["height"]) != int(row["height"])):
                raise MotherModelEvaluationError(
                    "MOTHER_EVAL_SAMPLE_IDENTITY_MISMATCH",
                    "评测素材实际内容或尺寸与提交信息不一致，请重新选择", 409)
            resolved.append({**truth, "dataset_id": str(row.get("dataset_id")
                                                       or truth["dataset_id"])})
        samples = normalize_samples(resolved)
        catalogue = {str(row["asset_id"]): row for row in eligible_models(project_id)}
        categories = [str(code) for code in (data.get("categories") or ())]
        runs = normalize_runs(data.get("runs") or (), eligible_models=catalogue,
                              categories=categories)
        mode = str(data.get("mode") or MODE_REVIEW)
        if mode not in (MODE_REVIEW, MODE_METRICS):
            raise MotherModelEvaluationError(
                "MOTHER_EVAL_MODE_INVALID", "评测方式无效")
        operator = _operator(request)
        request_digest = _request_digest(project_id, operator, data, samples=samples,
                                         runs=runs, mode=mode, categories=categories)
        idempotency_key = str(data.get("idempotency_key") or "").strip()
        # One operation key is one creation: a *new* key may legitimately re-run an
        # identical evaluation, while replaying the same key returns the same batch.
        batch_id = _deterministic_id(
            "mmeval_", request_digest + project_id
            + (("|" + idempotency_key) if idempotency_key else ""))
        repository = shared_task_repository()
        artifacts = shared_task_artifacts()

        # Prepare the complete immutable intent (plans included) before reserving.
        dataset_id = str(data.get("dataset_id") or "")
        plans: dict[str, Any] = {}
        run_rows: list[dict[str, Any]] = []
        for run in runs:
            task_id = _deterministic_id(
                "mmret_", f"{batch_id}|{run['asset_id']}|{int(run['params']['imgsz'])}")
            plan = freeze_run_plan(batch_id=batch_id, project_id=project_id, run=run,
                                   samples=samples, categories=categories, mode=mode,
                                   dataset_id=dataset_id, operator=operator)
            plans[task_id] = plan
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
        record = {
            "batch_id": batch_id,
            "project_id": project_id,
            "name": str(data.get("name") or "").strip() or "母模型评测",
            "mode": mode,
            "dataset_id": dataset_id,
            "categories": categories,
            "sample_count": len(samples),
            "samples": [dict(row) for row in samples],
            "runs": run_rows,
            "plans": plans,
            "operator": operator,
            "status": "creating",
            "state": "creating",
            "request_digest": request_digest,
            "idempotency_key": idempotency_key,
            "reviews": {},
            "reviewed_sample_count": 0,
            "ground_truth": {},
            "metric_reports": {},
        }
        # One critical section decides replay vs. new reservation, so two concurrent
        # identical requests can never both create a set of run tasks.
        stored, created_now = owner.reserve_batch(
            batch_id=batch_id, request_digest=request_digest,
            idempotency_key=idempotency_key, record=record)
        tasks = _finish_creation(owner, artifacts, repository, batch_id=batch_id,
                                 project_id=project_id)
        return {"ok": True,
                "batch": reconcile(owner.get_batch(batch_id) or stored),
                "tasks": tasks, "replayed": not created_now}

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
        from .mother_model_evaluation_results import page_items

        batch = batch_or_404(project_id, batch_id)
        run = next((row for row in batch.get("runs") or ()
                    if str(row.get("run_id")) == str(run_id)), None)
        if run is None:
            raise _refuse("MOTHER_EVAL_RUN_NOT_FOUND", "评测运行不存在", 404)
        try:
            snapshot = run_snapshot(batch, run)
        except MotherModelEvaluationError as error:
            raise _error(error) from error
        window = page_items(snapshot, page=page, page_size=page_size)
        reviews = store(project_id).reviews_for(batch_id, run_id=str(run_id))
        decorated = []
        for row in window["items"]:
            key = f"{run_id}:{row.get('sample_id')}"
            decorated.append({**row, "review": reviews.get(key)})
        return {"ok": True, "run_id": run_id, "page": window["page"],
                "page_size": window["page_size"], "total": window["total"],
                "offset": window["offset"], "items": decorated,
                "has_next": window["has_next"],
                "has_previous": window["has_previous"],
                "evidence": {"published": bool(snapshot.get("published")),
                             "legacy": bool(snapshot.get("legacy"))}}

    # -- manual review ----------------------------------------------------
    @router.post(f"{prefix}/{{batch_id}}/reviews")
    def save_review(project_id: str, batch_id: str, payload: Mapping[str, Any],
                    request: Request):
        # DEFERRED_FOR_FIRST_DEPLOYMENT: this write contract still needs the client
        # revision CAS and a formal prediction identity, so the first deployment keeps
        # the endpoint closed instead of accepting unprotected writes. The historical
        # read-only views remain available.
        raise _refuse(
            "MOTHER_EVAL_REVIEW_UNAVAILABLE",
            "该版本暂不开放人工复核写入；历史记录仍可查看", 409)
        batch = batch_or_404(project_id, batch_id)  # noqa: unreachable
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
                expected_revision=_expected_revision(data, batch),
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
        snapshot = run_snapshot(batch, run)
        snapshot_published = bool(snapshot.get("published")) and not snapshot.get("legacy")
        rows = list(snapshot.get("items") or ())
        if format == "csv":
            import csv
            import io as _io
            from fastapi.responses import PlainTextResponse

            def safe(value: Any) -> Any:
                """Neutralise spreadsheet formula injection in text fields only."""
                if not isinstance(value, str):
                    return value
                if value[:1] in {"=", "+", "-", "@", "\t", "\r"}:
                    return "'" + value
                return value

            buffer = _io.StringIO()
            writer = csv.writer(buffer)
            writer.writerow(["run_id", "sample_id", "filename", "status", "evidence",
                             "image_sha256", "model_sha256", "imgsz",
                             "execution_attempt", "result_digest",
                             "class_id", "class_name", "confidence",
                             "x1", "y1", "x2", "y2"])
            filenames = {str(row.get("sample_id")): str(row.get("filename") or "")
                         for row in batch.get("samples") or ()}
            for row in rows:
                # A successful sample with zero detections is a real result: it must be
                # exported as a row, not dropped because its box list is empty.
                boxes = [box for box in (row.get("detections") or ())
                         if isinstance(box, Mapping)]
                evidence = "formal" if snapshot_published else "legacy_unverified"
                base = [safe(str(run_id)), safe(str(row.get("sample_id"))),
                        safe(filenames.get(str(row.get("sample_id")), "")),
                        safe(str(row.get("status"))), evidence,
                        row.get("image_sha256"), row.get("model_sha256"),
                        (row.get("params") or {}).get("imgsz"),
                        row.get("execution_attempt"), row.get("result_digest")]
                if not boxes:
                    writer.writerow(base + ["", "", "", "", "", ""])
                    continue
                for box in boxes:
                    xyxy = list(box.get("xyxy") or ()) + ["", "", "", ""]
                    writer.writerow(base + [
                        box.get("class_id"), safe(str(box.get("class_name") or "")),
                        box.get("confidence"), *xyxy[:4]])
            return PlainTextResponse(
                buffer.getvalue(), media_type="text/csv",
                headers={"Content-Disposition":
                         f'attachment; filename="{run_id}-detections.csv"'})
        formal = snapshot.get("result") or {}
        return {"ok": True, "run_id": run_id,
                "model": {"asset_id": run.get("asset_id"),
                          "sha256": run.get("model_sha256")},
                "params": dict(run.get("params") or {}),
                "evidence": {"status": "formal" if snapshot_published else
                             ("legacy_unverified" if snapshot.get("legacy")
                              else "unpublished"),
                             "result_ref": str(snapshot.get("reference") or ""),
                             "execution_attempt": formal.get("execution_attempt"),
                             "result_digest": str(formal.get("result_digest") or ""),
                             "plan_digest": str(formal.get("plan_digest") or "")},
                "items": rows}

    # -- isolated ground truth and verified metrics ------------------------
    @router.post(f"{prefix}/{{batch_id}}/ground-truth")
    def save_ground_truth(project_id: str, batch_id: str, payload: Mapping[str, Any],
                          request: Request):
        # DEFERRED_FOR_FIRST_DEPLOYMENT: this write contract still needs the client
        # revision CAS and a formal prediction identity, so the first deployment keeps
        # the endpoint closed instead of accepting unprotected writes. The historical
        # read-only views remain available.
        raise _refuse(
            "MOTHER_EVAL_GT_WRITE_UNAVAILABLE",
            "该版本暂不开放GT 写入；历史记录仍可查看", 409)
        batch = batch_or_404(project_id, batch_id)  # noqa: unreachable
        data = dict(payload or {})
        try:
            updated = store(project_id).put_ground_truth(
                batch_id,
                sample_id=str(data.get("sample_id") or ""),
                state=str(data.get("state") or "unannotated"),
                boxes=data.get("boxes") or (),
                expected_revision=_expected_revision(data, batch),
                operator=_operator(request),
            )
        except MotherModelEvaluationError as error:
            raise _error(error) from error
        return {"ok": True, "ground_truth": updated["ground_truth"],
                "gt_annotated_count": updated["batch"].get("gt_annotated_count", 0)}

    def _evaluate_run(batch: Mapping[str, Any], run: Mapping[str, Any],
                      annotated: Mapping[str, Mapping[str, Any]],
                      *, confidence: float, categories: Sequence[str],
                      sample_ids: set[str] | None = None,
                      snapshot: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Evaluate one run on one already-verified prediction snapshot."""
        from .mother_model_evaluation_metrics import evaluate_categories

        mapping = {int(item["source_class_id"]): str(item["category"])
                   for item in (run.get("category_mapping") or {}).get("mapping") or ()
                   if item.get("source_class_id") is not None}
        evidence = dict(snapshot or {})
        if not evidence:
            evidence = run_snapshot(batch, run)
        rows = list(evidence.get("items") or ())
        samples: list[dict[str, Any]] = []
        failed = 0
        succeeded_ids: list[str] = []
        for row in rows:
            sample_id = str(row.get("sample_id") or "")
            if str(row.get("status")) != "succeeded":
                failed += 1
                continue
            succeeded_ids.append(sample_id)
            if sample_id not in annotated:
                continue
            if sample_ids is not None and sample_id not in sample_ids:
                continue
            gt = annotated[sample_id]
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
        report = evaluate_categories(samples, categories=categories,
                                     confidence=confidence)
        report["coverage"] = {
            "evaluated_samples": len(samples),
            "successful_samples": len(succeeded_ids),
            "failed_samples": failed,
            "frozen_samples": int(batch.get("sample_count") or 0),
            "excluded_unannotated": int(batch.get("sample_count") or 0) - len(annotated),
            "supported_categories": sorted(
                str(item["category"])
                for item in (run.get("category_mapping") or {}).get("mapping") or ()),
        }
        report["run"] = {"run_id": str(run.get("run_id")),
                         "label": str(run.get("label") or ""),
                         "imgsz": int((run.get("params") or {}).get("imgsz") or 0)}
        formal = evidence.get("result") or {}
        report["evidence"] = {
            "published": bool(evidence.get("published")),
            "legacy": bool(evidence.get("legacy")),
            "result_ref": str(evidence.get("reference") or ""),
            "execution_attempt": formal.get("execution_attempt"),
            "result_digest": str(formal.get("result_digest") or ""),
            "plan_digest": str(formal.get("plan_digest") or ""),
            "shards": [{"ref": item.get("ref"),
                        "shard_digest": item.get("shard_digest")}
                       for item in evidence.get("shards") or ()],
        }
        report["evaluated_sample_ids"] = sorted(sample_id for sample_id in
                                                {row["sample_id"] for row in samples})
        return report

    def _evaluation_scope(batch: Mapping[str, Any], range_value: str,
                          runs: Sequence[Mapping[str, Any]] | None = None
                          ) -> dict[str, Any]:
        """The formal comparison scope: full target set or the models' common set.

        ``runs`` is the selection this report is about; the batch's other runs must
        never narrow the scope of a comparison the user did not ask for.
        """
        runs = list(runs if runs is not None else batch.get("runs") or ())
        target = [str(code) for code in (batch.get("categories") or ())]
        supported = [
            {str(item["category"])
             for item in (run.get("category_mapping") or {}).get("mapping") or ()}
            for run in runs
        ]
        if str(range_value) == "common":
            if not supported:
                raise _refuse("MOTHER_EVAL_RUN_REQUIRED", "评测批次还没有运行组合", 409)
            categories = sorted(set.intersection(*supported))
            if not categories:
                raise _refuse(
                    "MOTHER_EVAL_COMMON_CATEGORY_EMPTY",
                    "所选模型没有共同支持的评测类别，无法进行共同范围比较", 409)
            return {"range": "common", "categories": categories,
                    "excluded_categories": sorted(set(target) - set(categories)),
                    "reason": "只有各模型共同支持的类别参与比较"}
        return {"range": "full", "categories": target,
                "excluded_categories": [],
                "reason": "完整目标类别范围；不支持某类别的模型在该类别上计为漏检"}

    def _expected_revision(data: Mapping[str, Any], batch: Mapping[str, Any]) -> int:
        """The revision the *user* read, for a real CAS, defaulting to now."""
        supplied = data.get("expected_revision")
        if supplied is None:
            return int(batch.get("revision") or 0)
        try:
            return int(supplied)
        except (TypeError, ValueError) as error:
            raise _refuse("MOTHER_EVAL_REVISION_INVALID",
                          "expected_revision 必须是整数") from error

    def _snapshot_digest(value: Any) -> str:
        import hashlib as _hashlib
        import json as _json

        return _hashlib.sha256(_json.dumps(
            value, ensure_ascii=False, sort_keys=True, default=str,
        ).encode("utf-8")).hexdigest()

    def _annotated_truth(project_id: str, batch_id: str) -> dict[str, dict[str, Any]]:
        truth = store(project_id).ground_truth_for(batch_id)
        return {key: row for key, row in truth.items()
                if str(row.get("state")) != "unannotated"}

    @router.get(f"{prefix}/{{batch_id}}/runs/{{run_id}}/metrics")
    def run_metrics(project_id: str, batch_id: str, run_id: str,
                    confidence: float = Query(default=0.25, gt=0.0, lt=1.0),
                    range: str = Query(default="full", alias="range")):
        """Live preview only; a formal report must be created explicitly."""
        batch = batch_or_404(project_id, batch_id)
        run = next((row for row in batch.get("runs") or ()
                    if str(row.get("run_id")) == str(run_id)), None)
        if run is None:
            raise _refuse("MOTHER_EVAL_RUN_NOT_FOUND", "评测运行不存在", 404)
        annotated = _annotated_truth(project_id, batch_id)
        if not annotated:
            raise _refuse(
                "MOTHER_EVAL_GT_REQUIRED",
                "还没有可用的独立 GT（已标注或已确认空目标），无法计算正式指标", 409)
        scope = _evaluation_scope(batch, range)
        report = _evaluate_run(batch, run, annotated, confidence=confidence,
                               categories=scope["categories"])
        report["comparison"] = scope
        report["frozen"] = False
        return {"ok": True, "run_id": run_id, "metrics": report,
                "note": "实时预览；正式报告请创建指标报告并冻结 GT Revision"}

    @router.post(f"{prefix}/{{batch_id}}/metric-reports")
    def create_metric_report(project_id: str, batch_id: str,
                             payload: Mapping[str, Any], request: Request):
        """Freeze the GT snapshot, the prediction identities and the protocol."""
        # DEFERRED_FOR_FIRST_DEPLOYMENT: this write contract still needs the client
        # revision CAS and a formal prediction identity, so the first deployment keeps
        # the endpoint closed instead of accepting unprotected writes. The historical
        # read-only views remain available.
        raise _refuse(
            "MOTHER_EVAL_REPORT_CREATE_UNAVAILABLE",
            "该版本暂不开放正式指标报告创建；历史记录仍可查看", 409)
        batch = batch_or_404(project_id, batch_id)  # noqa: unreachable
        data = dict(payload or {})
        annotated = _annotated_truth(project_id, batch_id)
        if not annotated:
            raise _refuse("MOTHER_EVAL_GT_REQUIRED",
                          "还没有可用的独立 GT，无法生成正式指标报告", 409)
        run_ids = [str(value) for value in (data.get("run_ids") or ())]
        if len(set(run_ids)) != len(run_ids):
            raise _refuse("MOTHER_EVAL_RUN_DUPLICATE", "运行组合不能重复选择", 422)
        if run_ids:
            known = {str(row.get("run_id")) for row in batch.get("runs") or ()}
            unknown = [value for value in run_ids if value not in known]
            if unknown:
                raise _refuse("MOTHER_EVAL_RUN_NOT_FOUND",
                              "所选运行组合不属于该评测批次", 404)
        runs = [row for row in batch.get("runs") or ()
                if not run_ids or str(row.get("run_id")) in run_ids]
        if not runs:
            raise _refuse("MOTHER_EVAL_RUN_REQUIRED", "请选择要生成报告的运行组合", 409)
        try:
            confidence = float(data.get("confidence") or 0.25)
        except (TypeError, ValueError) as error:
            raise _refuse("MOTHER_EVAL_PARAMS_INVALID", "置信度必须是数值") from error
        if not 0.0 < confidence < 1.0:
            raise _refuse("MOTHER_EVAL_PARAMS_INVALID", "置信度必须位于 0 与 1 之间")
        scope = _evaluation_scope(batch, str(data.get("range") or "full"), runs)
        # One verified prediction snapshot per selected run, read once and reused by
        # every metric below: a report may never mix two reads of mutable files.
        try:
            snapshots = {str(run.get("run_id")): run_snapshot(batch, run) for run in runs}
        except MotherModelEvaluationError as error:
            raise _error(error) from error
        legacy_runs = []
        for run in runs:
            snapshot = snapshots.get(str(run.get("run_id"))) or {}
            if not snapshot.get("published"):
                raise _refuse(
                    "MOTHER_EVAL_RESULT_NOT_PUBLISHED",
                    "该评测运行尚未正式发布结果，不能生成正式指标报告", 409)
            if snapshot.get("legacy"):
                # A pre-contract run has no committed manifest to verify. Its numbers
                # may still be reported, but the report is marked legacy_unverified
                # everywhere so it is never mistaken for new formal evidence.
                legacy_runs.append(str(run.get("run_id")))
        # Individual metrics: each run on its own legal sample set.
        individual = [_evaluate_run(batch, run, annotated, confidence=confidence,
                                    categories=scope["categories"],
                                    snapshot=snapshots[str(run.get("run_id"))])
                      for run in runs]
        # Comparable metrics: recomputed on the intersection of the runs' legal
        # sample sets, so a run that failed many images cannot win on easy leftovers.
        common_ids = set.intersection(*[
            set(report["evaluated_sample_ids"]) for report in individual
        ]) if len(individual) > 1 else set(individual[0]["evaluated_sample_ids"])
        comparable = [
            _evaluate_run(batch, run, annotated, confidence=confidence,
                          categories=scope["categories"], sample_ids=common_ids,
                          snapshot=snapshots[str(run.get("run_id"))])
            for run in runs
        ] if common_ids and len(runs) > 1 else []
        for report in individual:
            report["common_sample_count"] = len(common_ids)
            report["compared_on_common_set"] = bool(comparable) and len(runs) > 1
        gt_snapshot = {
            sample_id: {"state": row.get("state"), "boxes": row.get("boxes"),
                        "revision": row.get("revision")}
            for sample_id, row in sorted(annotated.items())
        }
        predictions = [{
            "run_id": str(run.get("run_id")),
            "task_id": str(run.get("task_id")),
            "plan_digest": str(run.get("plan_digest") or ""),
            "model_sha256": str(run.get("model_sha256") or ""),
            "result_ref": str((snapshots[str(run.get("run_id"))].get("result") or {}
                               ).get("result_ref") or snapshots[str(run.get(
                                   "run_id"))].get("reference") or ""),
            "execution_attempt": (snapshots[str(run.get("run_id"))].get("result")
                                  or {}).get("execution_attempt"),
            "result_digest": str((snapshots[str(run.get("run_id"))].get("result") or {}
                                  ).get("result_digest") or ""),
            "shards": (snapshots[str(run.get("run_id"))].get("shards") or []),
            "participating_samples": individual[index].get("evaluated_sample_ids"),
            "individual": individual[index],
        } for index, run in enumerate(runs)]
        report_id = new_identifier("mmer")
        record = {
            "report_id": report_id,
            "created_at": utc_now(),
            "created_by": _operator(request),
            "scope": scope,
            "gt_snapshot": gt_snapshot,
            "gt_digest": _snapshot_digest(gt_snapshot),
            "protocol": {
                "working_confidence": confidence,
                "ap_confidence": float(individual[0].get("protocol", {}).get(
                    "ap_confidence") or 0.001),
                "match_iou": float(individual[0].get("protocol", {}).get(
                    "match_iou") or 0.5),
                "policy_version": individual[0].get("policy_version"),
            },
            "individual_metrics": individual,
            "comparable_metrics": comparable,
            "evidence_status": "legacy_unverified" if legacy_runs else "formal",
            "legacy_unverified_runs": legacy_runs,
            "comparison_sample_count": len(common_ids) if len(runs) > 1 else 0,
            "compared_on_common_set": bool(comparable) and len(runs) > 1,
            "total_frozen_samples": int(batch.get("sample_count") or 0),
            "gt_sample_count": len(gt_snapshot),
            "failed_samples": sum(int((report.get("coverage") or {}).get(
                "failed_samples") or 0) for report in individual),
            "predictions": predictions,
            "runs": individual,
        }
        record["report_digest"] = _snapshot_digest(record)

        def mutate(stored: dict[str, Any]) -> None:
            existing = dict(stored.get("metric_reports") or {})
            existing[report_id] = record
            stored["metric_reports"] = existing

        owner = store(project_id)
        owner.update_batch(batch_id, mutate)
        return {"ok": True, "report": record}

    @router.get(f"{prefix}/{{batch_id}}/metric-reports")
    def list_metric_reports(project_id: str, batch_id: str):
        batch = batch_or_404(project_id, batch_id)
        reports = batch.get("metric_reports") or {}
        items = sorted(
            ({"report_id": row.get("report_id"), "created_at": row.get("created_at"),
              "created_by": row.get("created_by"), "range": row.get("scope", {}).get("range"),
              "categories": row.get("scope", {}).get("categories"),
              "gt_sample_count": row.get("gt_sample_count"),
              "report_digest": row.get("report_digest"),
              "map50": [report.get("map50") for report in row.get("runs") or ()]}
             for row in reports.values()),
            key=lambda item: str(item.get("created_at") or ""), reverse=True)
        return {"ok": True, "items": items, "total": len(items)}

    @router.get(f"{prefix}/{{batch_id}}/metric-reports/{{report_id}}")
    def get_metric_report(project_id: str, batch_id: str, report_id: str):
        batch = batch_or_404(project_id, batch_id)
        record = (batch.get("metric_reports") or {}).get(str(report_id))
        if not record:
            raise _refuse("MOTHER_EVAL_REPORT_NOT_FOUND", "指标报告不存在", 404)
        stored = dict(record)
        declared = str(stored.pop("report_digest", "") or "")
        if stored.get("evidence_status") == "legacy_unverified":
            # Historic reports predate the digest contract; they stay readable but
            # are never presented as new formal evidence.
            return {"ok": True, "report": {**stored, "report_digest": declared,
                                           "evidence_status": "legacy_unverified"}}
        if not declared or _snapshot_digest(stored) != declared:
            raise _refuse("MOTHER_EVAL_REPORT_DIGEST_MISMATCH",
                          "指标报告摘要不一致，报告可能被修改", 409)
        return {"ok": True, "report": {**stored, "report_digest": declared}}

    # -- cancellation -----------------------------------------------------
    @router.post(f"{prefix}/{{batch_id}}/cancel")
    def cancel_batch(project_id: str, batch_id: str,
                     payload: Mapping[str, Any] | None = None):
        data = dict(payload or {})
        if str(data.get("run_id") or "").strip():
            # Old pages posted a run id here; silently cancelling the whole batch
            # would stop models the user never asked to stop.
            raise _refuse(
                "MOTHER_EVAL_CANCEL_SCOPE_AMBIGUOUS",
                "该接口只用于整批取消；取消单个运行请使用 /runs/{run_id}/cancel", 422)
        batch = batch_or_404(project_id, batch_id)
        repository = shared_task_repository()
        cancelled = 0
        for row in batch.get("runs") or ():
            task = repository.get(str(row.get("task_id") or ""))
            if task is None or task.status not in {TaskStatus.QUEUED, TaskStatus.RUNNING}:
                continue
            try:
                repository.request_cancel(task.task_id)
                cancelled += 1
            except Exception:  # a terminal task cannot be cancelled; skip it
                continue
        return {"ok": True, "cancelled": cancelled}

    @router.post(f"{prefix}/{{batch_id}}/runs/{{run_id}}/cancel")
    def cancel_run(project_id: str, batch_id: str, run_id: str,
                   payload: Mapping[str, Any] | None = None):
        """Cancel exactly one run.

        The batch-level endpoint is an explicit "cancel this batch" action; cancelling
        one model must never stop the other runs of the same batch.
        """
        batch = batch_or_404(project_id, batch_id)
        data = dict(payload or {})
        requested = str(data.get("run_id") or "").strip()
        if requested and requested != str(run_id):
            raise _refuse("MOTHER_EVAL_RUN_IDENTITY_MISMATCH",
                          "取消请求的运行与该路径不一致", 422)
        run = next((row for row in batch.get("runs") or ()
                    if str(row.get("run_id")) == str(run_id)), None)
        if run is None:
            raise _refuse("MOTHER_EVAL_RUN_NOT_FOUND", "评测运行不存在", 404)
        repository = shared_task_repository()
        task = repository.get(str(run.get("task_id") or ""))
        if task is None:
            raise _refuse("MOTHER_EVAL_TASK_MISSING", "评测运行任务不存在", 404)
        status = str(getattr(task.status, "value", task.status))
        if status in {"SUCCEEDED", "PARTIAL_SUCCESS", "FAILED", "CANCELLED"}:
            raise _refuse("MOTHER_EVAL_CANCEL_NOT_ALLOWED", "该运行已经结束，无法取消", 409)
        if status in {"CANCEL_REQUESTED", "CANCELLING"}:
            return {"ok": True, "run_id": str(run_id), "status": "cancelling",
                    "already_requested": True}
        try:
            repository.request_cancel(task.task_id)
        except Exception as error:  # noqa: BLE001 - terminal or lost lease
            raise _refuse("MOTHER_EVAL_CANCEL_NOT_ALLOWED",
                          f"取消请求未被接受：{error}", 409) from error
        return {"ok": True, "run_id": str(run_id), "status": "cancelling",
                "already_requested": False}

    @router.post(f"{prefix}/{{batch_id}}/runs/{{run_id}}/retry")
    def retry_run(project_id: str, batch_id: str, run_id: str,
                  payload: Mapping[str, Any], request: Request):
        """Retry one failed or cancelled run as a new formal run identity.

        The original frozen plan (same model, same frozen samples, same inference
        parameters) is republished under a brand new task identity, so the old
        result, its reviews and any report that referenced it are untouched.
        """
        # DEFERRED_FOR_FIRST_DEPLOYMENT: the retry owner still publishes a Task before
        # its business association is durable, so an interruption can leave an orphan
        # task. Until that ordering is fixed, the operation is refused for real.
        raise _refuse(
            "MOTHER_EVAL_RETRY_UNAVAILABLE",
            "该版本暂不开放评测重试；请新建一次评测或查看已有结果", 409)

        batch = batch_or_404(project_id, batch_id)  # noqa: unreachable
        data = dict(payload or {})
        run = next((row for row in batch.get("runs") or ()
                    if str(row.get("run_id")) == str(run_id)), None)
        if run is None:
            raise _refuse("MOTHER_EVAL_RUN_NOT_FOUND", "评测运行不存在", 404)
        repository = shared_task_repository()
        task = repository.get(str(run.get("task_id") or ""))
        if task is None:
            raise _refuse("MOTHER_EVAL_TASK_MISSING", "评测运行任务不存在", 404)
        status = str(getattr(task.status, "value", task.status))
        if status not in {"FAILED", "CANCELLED"}:
            raise _refuse(
                "MOTHER_EVAL_RETRY_NOT_ALLOWED",
                "只有失败或已取消的运行可以重试；已成功的运行请使用新建或历史复用",
                409)
        # The original Task's own immutable payload is the authority. A managed task
        # that owns a publication may never be retried from the batch projection.
        artifacts = shared_task_artifacts()
        payload_ref = str(getattr(task, "payload_ref", "") or "")
        plan = None
        if payload_ref:
            candidate = artifacts.read_json(str(task.task_id), payload_ref, default=None)
            if isinstance(candidate, dict) and candidate:
                plan = candidate
            else:
                raise _refuse("MOTHER_EVAL_PLAN_MISSING",
                              "原运行的正式冻结输入缺失或不可读，无法重试", 409)
        else:
            plan = (batch.get("plans") or {}).get(str(run.get("task_id")))
        if not isinstance(plan, dict) or not plan:
            raise _refuse("MOTHER_EVAL_PLAN_MISSING", "原运行的冻结计划缺失，无法重试", 409)
        projected = (batch.get("plans") or {}).get(str(run.get("task_id")))
        if isinstance(projected, dict) and projected.get("plan_digest") \
                and str(projected.get("plan_digest")) != str(plan.get("plan_digest")):
            raise _refuse("MOTHER_EVAL_PLAN_IDENTITY_MISMATCH",
                          "原运行的计划投影与任务冻结输入不一致", 409)
        # The model and every frozen sample must still be legal right now.
        legal = {str(row["asset_id"]): row for row in eligible_models(project_id)}
        if str(plan["model"]["asset_id"]) not in legal:
            raise _refuse("MOTHER_EVAL_MODEL_UNAVAILABLE",
                          "原母模型已不可用于评测，无法重试", 409)
        current = legal[str(plan["model"]["asset_id"])]
        if str(current.get("sha256") or "") != str(plan["model"].get("sha256") or "") \
                or int(current.get("size_bytes") or 0) != int(
                    plan["model"].get("size_bytes") or 0):
            raise _refuse("MOTHER_EVAL_MODEL_IDENTITY_CHANGED",
                          "母模型资产内容已变化，无法按原冻结身份重试", 409)
        owner = store(project_id)
        for sample in plan.get("samples") or ():
            truth = owner.resolve_sample(project_dir(project_id),
                                         dataset_id=str(sample.get("dataset_id") or ""),
                                         sample_id=str(sample["sample_id"]))
            if truth["sha256"] != sample["sha256"]:
                raise _refuse("MOTHER_EVAL_SAMPLE_IDENTITY_CHANGED",
                              "原评测素材内容已变化，无法重试", 409)
        key = str(data.get("idempotency_key") or "").strip()
        if not key:
            raise _refuse("MOTHER_EVAL_IDEMPOTENCY_KEY_REQUIRED",
                          "重试必须携带稳定幂等键", 422)
        new_task_id = _deterministic_id(
            "mmret_", f"retry|{batch_id}|{run_id}|{key}|{int(task.attempt) + 1}")
        existing = repository.get(new_task_id)
        if existing is None:
            identity = PayloadPublicationIdentity(
                task_id=new_task_id, project_id=str(project_id),
                kind=TaskKind.MOTHER_MODEL_EVALUATION.value, phase="create",
                expected_ref="", expected_parent_attempt=0,
                intent={"batch_id": str(batch_id), "retry_of": str(run_id),
                        "plan_digest": str(plan.get("plan_digest") or "")},
            )
            published = artifacts.prepare_payload_publication(identity, plan)
            base = TaskRecord.new(
                new_task_id, str(project_id), TaskKind.MOTHER_MODEL_EVALUATION,
                published.version.payload_ref, RESOURCE_KEY,
                required_capabilities=(CAPABILITY,))
            # TaskRecord is frozen: rebuild it with the real retry lineage field.
            record = dataclasses.replace(
                base, retry_of=str(run.get("task_id") or ""))
            repository.create(record, artifacts=artifacts)
            artifacts.atomic_write_json(new_task_id, PLAN_REF, plan)
            new_row = {**dict(run), "run_id": new_task_id, "task_id": new_task_id,
                       "status": "pending", "result_digest": "", "retry_of": str(run_id)}

            def mutate(stored: dict[str, Any]) -> None:
                stored["runs"] = list(stored.get("runs") or ()) + [new_row]
                stored["retries"] = {**(stored.get("retries") or {}),
                                     new_task_id: {"retry_of": str(run_id),
                                                   "key": key}}

            owner.update_batch(batch_id, mutate)
        return {"ok": True, "run_id": new_task_id, "retry_of": str(run_id),
                "batch": reconcile(owner.get_batch(batch_id) or batch)}

    return router


__all__ = ["create_mother_model_evaluation_router", "plan_digest"]
