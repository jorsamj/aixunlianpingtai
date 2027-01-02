"""Shared v19 ZIP job state and confirmation-before-finalize execution runtime.

The Web route and the existing durable MATERIAL_IMPORT Worker both call this
one implementation.  Worker execution installs an ownership hook (TaskRuntime
lease/attempt fence) through ``worker_finalize_scope``; it never imports the
web application module and never gets a second task/state queue.  The explicit
project-root scope replaces the former process-global app DATA_DIR lookup.
"""
from __future__ import annotations
import errno, hashlib, json, os, re, shutil, threading, time, zipfile, yaml
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple
from fastapi import HTTPException
from filelock import FileLock
from platform_core.annotations import atomic_write_json
from platform_core.performance_diagnostics import mark as performance_mark
from platform_core.storage import zip_folders
from platform_core.storage.import_confirmation import external_label_facts
from platform_core.storage.zip_import import ServerZipImportError, UnsupportedZipCompression, inspect_zip_archive
from platform_core.zip_label_samples import build_zip_class_samples
from platform_core.zip_multipart import ZipMultipartRepository
from platform_core.task_runtime.worker import ExecutionFencedError
from platform_core.task_runtime.models import TaskKind, TaskRecord, TaskStatus

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
V19_ZIP_PHASE_WINDOWS: Dict[str, Tuple[float, float]] = {
    "UPLOAD": (0.0, 35.0), "MERGE": (35.0, 40.0), "VERIFY": (40.0, 42.0),
    "SCAN": (42.0, 48.0), "WAITING_CONFIRMATION": (48.0, 48.0), "READY": (48.0, 48.0),
    "QUEUE": (48.0, 48.0), "EXTRACT": (48.0, 68.0), "ANNOTATION_PARSE": (68.0, 96.0),
    "DB_COMMIT": (96.0, 99.0), "DONE": (100.0, 100.0),
}
V19_ZIP_PHASE_LABELS = {
    "UPLOAD": "上传 ZIP", "MERGE": "合并 ZIP 分片", "VERIFY": "校验 ZIP 结构", "SCAN": "扫描 ZIP 内容",
    "WAITING_CONFIRMATION": "等待确认标签", "READY": "等待启动后台导入", "QUEUE": "等待项目导入资源",
    "EXTRACT": "解压导入范围", "ANNOTATION_PARSE": "解析图片与标注", "DB_COMMIT": "提交素材与标注",
    "DONE": "导入完成", "FAILED": "导入失败",
}
_PROJECT_ROOT: ContextVar[Optional[Path]] = ContextVar("v19_import_project_root", default=None)
_V19_CHECK_STOP_HOOK: ContextVar[Optional[Callable[[], None]]] = ContextVar("v19_import_check_stop_hook", default=None)
_V19_UPLOAD_FINALIZE_GUARD = threading.Lock()
_V19_UPLOAD_FINALIZE_ACTIVE: set[Tuple[str, str]] = set()

@contextmanager
def project_scope(root: Path | str):
    token = _PROJECT_ROOT.set(Path(root).resolve())
    try:
        yield
    finally:
        _PROJECT_ROOT.reset(token)

@contextmanager
def worker_finalize_scope(root: Path | str, guard: Callable[[], None]):
    """Run the same finalize implementation under a durable Worker lease/fence."""
    with project_scope(root):
        token = _V19_CHECK_STOP_HOOK.set(guard)
        try:
            yield
        finally:
            _V19_CHECK_STOP_HOOK.reset(token)

def project_dir(project_id: str) -> Path:
    root = _PROJECT_ROOT.get()
    if root is None:
        raise RuntimeError("v19 import runtime requires an explicit project root scope")
    return root

def read_json(path: Path, default: Any):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default

def write_json(path: Path, data: Any):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def v19_phase_metrics(phase: str, completed: int | float | None, total: int | float | None, *, started_at: float | None = None) -> Dict[str, Any]:
    done = max(0.0, float(completed or 0)); target = max(0.0, float(total or 0))
    phase_progress = round(min(100.0, done / target * 100.0), 2) if target > 0 else None
    elapsed = None; eta = None
    if started_at is not None:
        elapsed = round(max(0.0, time.time() - float(started_at)), 2)
        if done > 0 and target > done:
            eta = round(max(0.0, elapsed / done * (target - done)), 2)
        elif target > 0 and done >= target:
            eta = 0.0
    return {"phase": str(phase or "").upper(), "phase_completed": completed, "phase_total": total,
            "phase_progress": phase_progress, "phase_elapsed_seconds": elapsed, "eta_seconds": eta}


def v19_zip_display_progress(job: Mapping[str, Any]) -> Dict[str, Any]:
    status = str(job.get("status") or "").strip().lower(); phase = str(job.get("phase") or "").strip().upper()
    if not phase:
        phase = {"uploading": "UPLOAD", "merging": "MERGE", "validating": "SCAN",
                 "selecting": "WAITING_CONFIRMATION" if job.get("label_confirmation_required") else "READY",
                 "queued": "QUEUE", "waiting": "QUEUE", "running": "ANNOTATION_PARSE",
                 "done": "DONE", "failed": "FAILED"}.get(status, "")
    try: done = max(0.0, float(job.get("phase_completed") or 0))
    except (TypeError, ValueError): done = 0.0
    try: total = max(0.0, float(job.get("phase_total") or 0))
    except (TypeError, ValueError): total = 0.0
    if total > 0: phase_progress: Optional[float] = min(100.0, done / total * 100.0)
    else:
        raw_phase_progress = job.get("phase_progress")
        if raw_phase_progress in (None, ""): phase_progress = None
        else:
            try: phase_progress = max(0.0, min(100.0, float(raw_phase_progress)))
            except (TypeError, ValueError): phase_progress = None
    if status == "done" or phase == "DONE": overall = 100.0; phase_progress = 100.0
    elif status == "failed" or phase == "FAILED":
        try: overall = max(0.0, min(99.0, float(job.get("progress") or 0)))
        except (TypeError, ValueError): overall = 0.0
    else:
        start, end = V19_ZIP_PHASE_WINDOWS.get(phase, (0.0, 99.0))
        overall = start if phase_progress is None else start + (end - start) * phase_progress / 100.0
        overall = max(0.0, min(99.0, overall))
    return {"phase": phase or None, "phase_label": V19_ZIP_PHASE_LABELS.get(phase, str(job.get("stage") or phase or "ZIP 导入")),
            "phase_progress": round(phase_progress, 2) if phase_progress is not None else None,
            "overall_progress": round(overall, 2), "completed": job.get("phase_completed"), "total": job.get("phase_total"),
            "unit": str(job.get("phase_unit") or ""), "elapsed_seconds": job.get("phase_elapsed_seconds"),
            "eta_seconds": job.get("eta_seconds") if phase_progress is not None else None,
            "message": str(job.get("message") or ""), "updated_at": job.get("updated_at")}


def _v19_job_diagnostic(project_id: str, job_id: str, error: Exception, *, operation: str, job=None, report=None, committed=False):
    evidence = {"project_id": project_id, "job_id": job_id, "operation": operation,
                "code": "ZIP_JOB_RECORD_UNAVAILABLE", "outcome": "unknown",
                "error": str(getattr(error, "detail", error)), "recorded_at": now_iso(),
                "file_name": (job or {}).get("file_name"), "formal_commit_completed": bool(committed),
                "observed_record": _v19_job_record_token(project_id, job_id),
                "report": {k: v for k, v in (report or {}).items() if k in {
                    "imported_images", "annotated_images", "boxes", "missing_images", "skipped_images",
                    "invalid_boxes", "unmatched_labels", "batch_id"}}}
    try:
        path = v19_import_jobs_dir(project_id) / ".diagnostics" / (str(job_id) + ".json")
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(path, evidence)
    except Exception:
        pass

def _v19_unresolved_diagnostic(project_id, job_id):
    diagnostic = read_json(v19_import_jobs_dir(project_id) / ".diagnostics" / (str(job_id) + ".json"), {})
    if diagnostic.get("operation") not in {"state_update", "worker_failure", "worker_exit", "finalize_exit", "rollback"}:
        return None
    token = _v19_job_record_token(project_id, job_id)
    return diagnostic if token and diagnostic.get("observed_record") == token else None



def multipart_finalize_task_id(project_id: str, upload_id: str) -> str:
    """Stable internal task identity for one already accepted browser upload."""
    digest = hashlib.sha256((str(project_id) + "\0" + str(upload_id)).encode("utf-8")).hexdigest()[:32]
    return "v19-finalize-" + digest


def _validate_multipart_finalize_source(project_id: str, upload_id: str, job: Mapping[str, Any], session: Mapping[str, Any]) -> None:
    """Re-check the persisted project/session identity and completed part set."""
    root = project_dir(project_id)
    if not (root / "meta.json").is_file():
        raise ValueError("ZIP finalize project does not exist")
    if str(upload_id) != str(session.get("upload_id") or ""):
        raise ValueError("ZIP finalize multipart identity mismatch")
    if job.get("upload_session_id") is not None and str(job.get("upload_session_id")) != str(upload_id):
        raise ValueError("ZIP finalize job/session identity mismatch")
    if str(session.get("dataset_id") or "default") != str(job.get("dataset_id") or "default"):
        raise ValueError("ZIP finalize dataset identity mismatch")
    if str(session.get("file_name") or "") != str(job.get("file_name") or ""):
        raise ValueError("ZIP finalize file identity mismatch")
    size = int(session.get("file_size") or 0)
    if size <= 0:
        raise ValueError("ZIP finalize file size is invalid")
    total = int(session.get("total_parts") or 0)
    completed = len(list(session.get("completed_parts") or []))
    if str(session.get("status") or "") == "completed":
        if not (v19_job_dir(project_id, upload_id) / "source.zip").is_file():
            raise ValueError("ZIP finalize completed session has no source archive")
        if int(session.get("received_bytes") or 0) != size:
            raise ValueError("ZIP finalize completed session size mismatch")
    elif completed != total or str(session.get("status") or "") != "uploading":
        raise ValueError(f"ZIP finalize parts are incomplete or paused: {completed}/{total}")


def _assert_worker_finalize_task(record: TaskRecord | None, *, task_id: str, project_id: str, upload_id: str, artifacts) -> TaskRecord:
    if record is None:
        raise ValueError("worker-owned ZIP finalize task record is missing")
    if record.project_id != project_id or record.kind is not TaskKind.MATERIAL_IMPORT or record.task_id != task_id:
        raise ValueError("worker-owned ZIP finalize task identity mismatch")
    payload = artifacts.read_json(task_id, record.payload_ref, default={})
    if (
        str(payload.get("mode") or "") != "v19_multipart_finalize"
        or str(payload.get("project_id") or "") != project_id
        or str(payload.get("upload_id") or "") != upload_id
        or str(payload.get("task_identity") or "") != task_id
    ):
        raise ValueError("worker-owned ZIP finalize payload identity mismatch")
    return record


def ensure_worker_multipart_finalize_task(*, project_id: str, upload_id: str, repository, artifacts) -> TaskRecord:
    """Atomically adopt a new browser multipart upload into the existing Worker queue.

    The stable task id is derived only from server-verified project/upload ids.
    The v19 job ownership marker is written from TaskRepository.create's
    pre_admit hook before the task row commits, so a Worker can never claim a
    task whose original v19 job is still Web-owned. Repeated complete/read
    recovery reuses the same task and a failed/rolled-back transaction leaves
    no claimable task.
    """
    from sqlite3 import IntegrityError

    task_id = multipart_finalize_task_id(project_id, upload_id)
    # Hot read path: a completed admission or a running Worker must never make
    # ordinary job polling or a repeated complete wait for the finalize lock.
    try:
        quick_job = v19_read_job(project_id, upload_id)
        quick_task = repository.get(task_id)
        if str(quick_job.get("finalize_execution_owner") or "") == "worker" and quick_task is not None:
            return _assert_worker_finalize_task(
                quick_task, task_id=task_id, project_id=project_id,
                upload_id=upload_id, artifacts=artifacts,
            )
    except HTTPException:
        pass
    job_dir = v19_job_dir(project_id, upload_id)
    finalize_lock = FileLock(str(job_dir / ".finalize.lock"), timeout=120, is_singleton=True)
    with finalize_lock:
        with _v19_stop_fence(project_id, upload_id):
            job = v19_read_job(project_id, upload_id)
            owner = str(job.get("finalize_execution_owner") or "")
            status = str(job.get("status") or "").strip().lower()
            existing = repository.get(task_id)
            if owner == "worker":
                if existing is None:
                    if status not in {"merging", "validating"}:
                        raise ValueError("worker-owned ZIP finalize is missing its task")
                    session = ZipMultipartRepository(project_dir(project_id)).get(upload_id)
                    _validate_multipart_finalize_source(project_id, upload_id, job, session)
                    payload = {
                        "mode": "v19_multipart_finalize",
                        "project_id": project_id,
                        "upload_id": upload_id,
                        "task_identity": task_id,
                        "storage_scope": "default_local_project_multipart",
                    }
                    artifacts.atomic_write_json(task_id, "request.json", payload)
                    record = TaskRecord.new(
                        task_id, project_id, TaskKind.MATERIAL_IMPORT, "request.json",
                        f"v19-finalize:{project_id}", required_capabilities=("storage.import",),
                    )
                    def restore_marker(_database):
                        current = v19_read_job(project_id, upload_id)
                        if current.get("cancel_requested"):
                            v19_update_job(project_id, upload_id, cancel_requested=True)
                        v19_update_job(project_id, upload_id, finalize_execution_owner="worker", finalize_task_id=task_id)
                    try:
                        return repository.create(record, artifacts=artifacts, pre_admit=restore_marker)
                    except IntegrityError:
                        return _assert_worker_finalize_task(
                            repository.get(task_id), task_id=task_id, project_id=project_id,
                            upload_id=upload_id, artifacts=artifacts,
                        )
                _assert_worker_finalize_task(
                    existing, task_id=task_id, project_id=project_id,
                    upload_id=upload_id, artifacts=artifacts,
                )
                return existing
            if owner:
                raise ValueError("ZIP finalize ownership is not a Worker-owned v19 job")
            if status in {"merging", "validating"}:
                raise ValueError("ZIP finalize is already owned by the legacy Web finalizer")
            if status != "uploading" or job.get("cancel_requested"):
                raise ValueError("ZIP finalize is not a fresh accepted upload")
            session = ZipMultipartRepository(project_dir(project_id)).get(upload_id)
            _validate_multipart_finalize_source(project_id, upload_id, job, session)
            payload = {
                "mode": "v19_multipart_finalize",
                "project_id": project_id,
                "upload_id": upload_id,
                "task_identity": task_id,
                "storage_scope": "default_local_project_multipart",
            }
            artifacts.atomic_write_json(task_id, "request.json", payload)
            record = TaskRecord.new(
                task_id, project_id, TaskKind.MATERIAL_IMPORT, "request.json",
                f"v19-finalize:{project_id}", required_capabilities=("storage.import",),
            )
            if existing is not None:
                _assert_worker_finalize_task(
                    existing, task_id=task_id, project_id=project_id,
                    upload_id=upload_id, artifacts=artifacts,
                )
            def pre_admit(_database):
                current = v19_read_job(project_id, upload_id)
                if current.get("cancel_requested") or str(current.get("status") or "").strip().lower() != "uploading":
                    raise _V19ImportStopped("ZIP 上传已取消或状态已变化，未委托 Worker")
                v19_update_job(
                    project_id, upload_id, status="merging", stage="正在合并 ZIP 分片", progress=35,
                    upload_progress=100, phase="MERGE", phase_completed=0,
                    phase_total=int(session.get("file_size") or 0), phase_unit="bytes",
                    phase_progress=0, phase_elapsed_seconds=0, eta_seconds=None,
                    message="所有分片已上传，已进入独立导入 Worker 队列等待合并；页面可以关闭",
                    finalize_execution_owner="worker", finalize_task_id=task_id,
                )
            try:
                return repository.create(record, artifacts=artifacts, pre_admit=pre_admit)
            except IntegrityError:
                existing = repository.get(task_id)
                return _assert_worker_finalize_task(
                    existing, task_id=task_id, project_id=project_id,
                    upload_id=upload_id, artifacts=artifacts,
                )


def assert_worker_finalize_assignment(project_id: str, upload_id: str, task_id: str) -> Mapping[str, Any]:
    """Read-only Worker admission check; no Web fallback or client path trust."""
    job = v19_read_job(project_id, upload_id)
    if str(job.get("finalize_execution_owner") or "") != "worker" or str(job.get("finalize_task_id") or "") != str(task_id):
        raise ValueError("ZIP finalize task is not bound to this Worker execution")
    session = ZipMultipartRepository(project_dir(project_id)).get(upload_id)
    _validate_multipart_finalize_source(project_id, upload_id, job, session)
    return job


class _V19ImportStopped(RuntimeError):
    pass

def now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def normalize_label(name: str) -> str:
    return str(name or "").strip().replace(" ", "_")

def _v19_check_zip_compression(archive, limits=None):
    from platform_core.storage.zip_import import inspect_zip_archive, UnsupportedZipCompression
    try:
        return inspect_zip_archive(archive, limits)
    except UnsupportedZipCompression as error:
        raise HTTPException(status_code=400, detail=error.message + " " + error.solution) from error

def _v18_split_from_path(path: Path) -> str:
    parts = [x.lower() for x in path.parts]
    if any(x in parts for x in ['valid', 'val', 'validation']):
        return 'val'
    if 'test' in parts or 'testing' in parts:
        return 'test'
    return 'train'

def v19_import_jobs_dir(project_id: str) -> Path:
    d = project_dir(project_id) / "import_jobs"
    d.mkdir(parents=True, exist_ok=True)
    return d

def v19_job_dir(project_id: str, job_id: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", str(job_id)):
        raise HTTPException(status_code=422, detail="非法 ZIP 任务标识")
    return v19_import_jobs_dir(project_id) / job_id

def v19_job_file(project_id: str, job_id: str) -> Path:
    active = v19_job_dir(project_id, job_id) / "job.json"
    archived = v19_import_jobs_dir(project_id) / ".history" / str(job_id) / "job.json"
    return archived if not active.exists() and archived.is_file() else active

def v19_scan_images_file(project_id: str, job_id: str) -> Path:
    return v19_job_dir(project_id, job_id) / "scan-images.json"

def v19_report_file(project_id: str, job_id: str) -> Path:
    active = v19_job_dir(project_id, job_id) / "report.json"
    archived = v19_import_jobs_dir(project_id) / ".history" / str(job_id) / "report.json"
    return archived if not active.exists() and archived.is_file() else active

def v19_write_import_report(project_id: str, job_id: str, report: Dict[str, Any]):
    path = v19_report_file(project_id, job_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, dict(report or {}))

def v19_read_import_report(project_id: str, job_id: str, job: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    with _v19_stop_fence(project_id, job_id):
        return _v19_read_import_report_locked(project_id, job_id, job)

def _v19_read_import_report_locked(project_id: str, job_id: str, job: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    current = dict(job or v19_read_job(project_id, job_id) or {})
    if current.get("report_ref"):
        value = read_json(v19_report_file(project_id, job_id), {})
        if isinstance(value, dict):
            return value
    value = current.get("report")
    return dict(value) if isinstance(value, dict) else {}

def v19_write_scan_images(project_id: str, job_id: str, images: List[Dict[str, Any]]):
    path = v19_scan_images_file(project_id, job_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, list(images or []))

def v19_class_samples_file(project_id: str, job_id: str) -> Path:
    return v19_job_dir(project_id, job_id) / "scan-class-samples.json"

def v19_write_class_samples(project_id: str, job_id: str, samples: Dict[str, List[Dict[str, Any]]]):
    atomic_write_json(v19_class_samples_file(project_id, job_id), dict(samples or {}))

def v19_read_class_samples(project_id: str, job_id: str) -> Dict[str, List[Dict[str, Any]]]:
    value = read_json(v19_class_samples_file(project_id, job_id), {})
    return value if isinstance(value, dict) else {}

def v19_read_scan_images(project_id: str, job_id: str) -> List[Dict[str, Any]]:
    path = v19_scan_images_file(project_id, job_id)
    if path.is_file():
        value = read_json(path, [])
        return value if isinstance(value, list) else []
    # Backward compatibility for historical jobs created before the manifest split.
    legacy = read_json(v19_job_file(project_id, job_id), {})
    value = legacy.get("images") if isinstance(legacy, dict) else []
    return value if isinstance(value, list) else []

def v19_normalize_zip_path(name: str) -> str:
    return str(name or "").replace("\\", "/").lstrip("/")

def v19_read_job(project_id: str, job_id: str) -> Dict[str, Any]:
    f = v19_job_file(project_id, job_id)
    # A read failure is not an empty successful task. In particular, Windows
    # may briefly deny a reader during atomic replacement of job.json.
    for attempt in range(4):
        f = v19_job_file(project_id, job_id)
        try:
            job = json.loads(f.read_text(encoding="utf-8"))
            if not isinstance(job, dict) or str(job.get("id") or "") != str(job_id):
                raise ValueError("invalid ZIP job identity")
            return job
        except FileNotFoundError as error:
            if attempt < 3 and v19_job_file(project_id, job_id) != f:
                continue  # terminal evidence was atomically archived during read
            raise HTTPException(status_code=404, detail="导入任务不存在") from error
        except PermissionError as error:
            # CRT file opens can report EACCES without a winerror attribute
            # for the same short sharing conflict. Persistent denial returns503.
            retryable = getattr(error, "winerror", None) in {5, 32, 33} or error.errno == errno.EACCES
            if retryable and attempt < 3:
                time.sleep(0.005 * (attempt + 1))
                continue
            raise HTTPException(status_code=503, detail="ZIP_JOB_READ_UNAVAILABLE: 导入任务状态暂时不可读取，请稍后重新查询。") from error
        except (OSError, ValueError) as error:
            raise HTTPException(status_code=503, detail="ZIP_JOB_STATE_UNAVAILABLE: 导入任务状态不可读取或无效，请稍后重新查询。") from error

def v19_write_job(project_id: str, job: Dict[str, Any], *, allow_restart=False):
    job_id = str(job["id"])
    v19_job_dir(project_id, job_id).mkdir(parents=True, exist_ok=True)
    with _v19_stop_fence(project_id, job_id):
        try:
            previous = v19_read_job(project_id, job_id)
        except HTTPException as error:
            if error.status_code != 404:
                raise
            previous = {}
        terminal = {"done", "failed", "cancelled", "canceled"}
        if str(previous.get("status") or "").lower() in terminal and str(job.get("status") or "").lower() not in terminal:
            if not (allow_restart and previous.get("status") == "failed" and not previous.get("history_hidden")):
                raise HTTPException(status_code=409, detail="ZIP 任务已结束，拒绝迟到状态覆盖")
        processing = {"merging", "validating", "selecting", "queued", "waiting", "running"}
        if (
            str(previous.get("status") or "").lower() in processing
            and str(job.get("status") or "").lower() == "uploading"
        ):
            raise HTTPException(status_code=409, detail="ZIP 任务已进入处理阶段，拒绝回退为上传状态")
        if previous.get("cancel_requested"):
            job["cancel_requested"] = True
        if previous.get("history_hidden"):
            job["history_hidden"] = True
            job["history_hidden_at"] = previous.get("history_hidden_at")
        _v19_write_job_locked(project_id, job)

def _v19_write_job_locked(project_id: str, job: Dict[str, Any]):
    job["updated_at"] = now_iso()
    f = v19_job_file(project_id, job["id"])
    f.parent.mkdir(parents=True, exist_ok=True)
    persisted = dict(job)
    images = persisted.pop("images", None)
    if isinstance(images, list):
        v19_write_scan_images(project_id, str(job["id"]), images)
        persisted["scan_images_ref"] = "scan-images.json"
    report = persisted.get("report")
    if isinstance(report, dict) and "imported_image_ids" in report:
        v19_write_import_report(project_id, str(job["id"]), report)
        compact_report = dict(report)
        compact_report.pop("imported_image_ids", None)
        persisted["report"] = compact_report
        persisted["report_ref"] = "report.json"
    # v19 job.json is the browser-visible progress truth. Never expose a
    # truncated JSON document while the worker is updating progress.
    atomic_write_json(f, persisted)

def v19_update_job(project_id: str, job_id: str, **kwargs):
    try:
        with _v19_stop_fence(project_id, job_id):
            job = v19_read_job(project_id, job_id)
            if str(job.get("status") or "").lower() in {"done", "failed", "cancelled", "canceled"}:
                raise RuntimeError("ZIP_JOB_ALREADY_TERMINAL: 已结束任务不能接受迟到进度")
            job.update(kwargs)
            v19_write_job(project_id, job)
            return job
    except Exception as error:
        _v19_job_diagnostic(project_id, job_id, error, operation="state_update")
        raise

def _v19_job_record_token(project_id, job_id):
    try:
        stat = v19_job_file(project_id, job_id).stat()
        return {"mtime_ns": stat.st_mtime_ns, "size": stat.st_size, "inode": stat.st_ino}
    except OSError:
        return None

def v19_scan_zip(zip_path: Path, progress_cb=None, folder_confirmation=False) -> Dict[str, Any]:
    import xml.etree.ElementTree as ET

    images: List[Dict[str, Any]] = []
    hints = set()
    file_count = 0
    total_size = 0
    external_classes: List[Dict[str, Any]] = []
    detected_format = "images"
    annotation_box_count = 0
    annotated_image_stems: set[str] = set()
    annotated_paths = set()
    source_classes = {}
    nonempty_yolo_paths = set()
    named_yolo_ids = None
    annotation_sources = set()
    mapping_conflict = False
    last_scan_checkpoint = 0.0
    def scan_checkpoint(name):
        nonlocal last_scan_checkpoint
        tick = time.monotonic()
        if progress_cb and tick - last_scan_checkpoint >= 0.5:
            last_scan_checkpoint = tick
            try:
                progress_cb("SCAN", None, None, name)
            except (ServerZipImportError, _V19ImportStopped, ExecutionFencedError):
                raise
            except Exception:
                pass
    with zipfile.ZipFile(zip_path, "r") as zf:
        planned, _ = _v19_check_zip_compression(zf)
        canonical = {info.filename: path.as_posix() for info, path, is_dir in planned if not is_dir} if folder_confirmation else {}
        members = []
        infos = [
            (canonical.get(info.filename, v19_normalize_zip_path(info.filename)), info)
            for info in zf.infolist()
            if info.filename
            and not v19_normalize_zip_path(info.filename).endswith("/")
        ]
        scan_total = len(infos)
        for scan_index, (name, info) in enumerate(infos, 1):
            if not name:
                continue
            members.append((name, info))
            file_count += 1
            total_size += max(0, int(getattr(info, "file_size", 0) or 0))
            low = name.lower()
            suffix = Path(low).suffix
            if suffix in IMAGE_EXTS:
                images.append({
                    "path": name,
                    "name": Path(name).name,
                    "split": _v18_split_from_path(Path(name)),
                    "size_kb": round((info.file_size or 0) / 1024, 1),
                })
            if low.endswith("data.yaml") or low.endswith("data.yml") or "/labels/" in low:
                hints.add("YOLO")
            if low.endswith(".json") and ("coco" in low or "annotation" in low or "_annotations" in low):
                hints.add("COCO")
            if low.endswith(".xml"):
                hints.add("VOC")
            if scan_index == 1 or scan_index % 250 == 0 or scan_index == scan_total:
                performance_mark(
                    "v19.scan.members_checkpoint",
                    {"project_id": "", "upload_id": "", "scan_index": scan_index, "scan_total": scan_total},
                )
            if progress_cb and (
                scan_index == 1
                or scan_index == scan_total
                or scan_index % 250 == 0
            ):
                try:
                    progress_cb("VERIFY", scan_index, scan_total, name)
                except (ServerZipImportError, _V19ImportStopped):
                    raise
                except Exception:
                    pass

        if progress_cb:
            try:
                progress_cb(
                    "SCAN",
                    None,
                    None,
                    "ZIP 目录校验完成，正在识别图片与外部标注",
                )
            except (ServerZipImportError, _V19ImportStopped):
                raise
            except Exception:
                pass

        image_paths = {row['path'] for row in images}
        image_stems = zip_folders.sources_by_stem(image_paths) if folder_confirmation else {}
        # Match the worker's import priority: COCO -> VOC -> YOLO.
        for name, info in members:
            scan_checkpoint(name)
            if Path(name).suffix.lower() != ".json":
                continue
            try:
                data = json.loads(zf.read(info).decode("utf-8", errors="ignore"))
            except (ServerZipImportError, _V19ImportStopped):
                raise
            except Exception:
                continue
            if not (
                isinstance(data, dict)
                and isinstance(data.get("images"), list)
                and isinstance(data.get("annotations"), list)
                and isinstance(data.get("categories"), list)
            ):
                continue
            counts: Dict[str, int] = {}
            image_sets: Dict[str, set] = {}
            for ann in data.get("annotations") or []:
                key = str(ann.get("category_id"))
                counts[key] = counts.get(key, 0) + 1
                image_sets.setdefault(key, set()).add(str(ann.get("image_id")))
            coco_files = {str(row.get("id")): Path(str(row.get("file_name") or "")).stem
                          for row in data.get("images") or [] if isinstance(row, dict)}
            annotated_image_stems.update(coco_files.get(str(row.get("image_id")), "")
                                         for row in data.get("annotations") or [] if isinstance(row, dict))
            rows = []
            for category in sorted(data.get("categories") or [], key=lambda row: int(row.get("id", 0))):
                key = str(int(category.get("id", 0)))
                label = normalize_label(category.get("name") or f"class_{key}")
                if label:
                    rows.append({
                        "class_id": key,
                        "name": label,
                        "box_count": counts.get(key, 0),
                        "image_count": len(image_sets.get(key, set())),
                    })
            if rows:
                if not folder_confirmation:
                    external_classes = rows
                    annotation_box_count = sum(int(row['box_count']) for row in rows)
                    detected_format = 'COCO'
                    break
                detected_format = 'COCO'
                if data['annotations']:
                    annotation_sources.add('COCO')
                for row in rows:
                    prior = source_classes.setdefault(row['class_id'], dict(row, box_count=0, image_count=0))
                    mapping_conflict |= prior['name'] != row['name']
                    prior['box_count'] += row['box_count']
                    prior['image_count'] += row['image_count']
                for image in data['images']:
                    path = zip_folders.structured_image(image.get('file_name'), name, image_paths, image_stems)
                    if path:
                        mapping_conflict |= path in annotated_paths
                        annotated_paths.add(path)
        if source_classes:
            external_classes = list(source_classes.values())
            annotation_box_count = sum(row['box_count'] for row in external_classes)

        if not external_classes:
            stats: Dict[str, Dict[str, Any]] = {}
            for name, info in members:
                scan_checkpoint(name)
                if Path(name).suffix.lower() != ".xml":
                    continue
                try:
                    root = ET.fromstring(zf.read(info))
                except (ServerZipImportError, _V19ImportStopped):
                    raise
                except Exception:
                    continue
                seen = set()
                for obj in root.findall("object"):
                    label = normalize_label(obj.findtext("name") or "")
                    if not label:
                        continue
                    row = stats.setdefault(label, {"class_id": label, "name": label, "box_count": 0, "image_count": 0})
                    row["box_count"] += 1
                    annotated_image_stems.add(Path(name).stem)
                    if label not in seen:
                        row["image_count"] += 1
                        seen.add(label)
                if folder_confirmation:
                    path = zip_folders.structured_image(root.findtext('filename') or Path(name).stem, name, image_paths, image_stems)
                    if path:
                        mapping_conflict |= path in annotated_paths
                        annotated_paths.add(path)
            if stats:
                external_classes = sorted(stats.values(), key=lambda row: str(row["name"]))
                annotation_box_count = sum(int(row["box_count"]) for row in external_classes)
                detected_format = "Pascal VOC"

        if not external_classes:
            names: List[str] = []
            dictionaries = []
            for annotation_index, (name, info) in enumerate(members, 1):
                scan_checkpoint(name)
                if annotation_index == 1 or annotation_index % 250 == 0 or annotation_index == len(members):
                    performance_mark(
                        "v19.scan.yolo_checkpoint",
                        {"project_id": "", "upload_id": "", "scan_index": annotation_index, "scan_total": len(members)},
                    )
                low = name.lower()
                base = Path(low).name
                if base in {"data.yaml", "data.yml"} or low.endswith(".yaml") or low.endswith(".yml"):
                    try:
                        parsed = yaml.safe_load(zf.read(info).decode("utf-8", errors="ignore")) or {}
                        raw_names = parsed.get("names", [])
                        if isinstance(raw_names, dict):
                            names = [
                                normalize_label(raw_names[key])
                                for key in sorted(raw_names, key=lambda value: int(value) if str(value).isdigit() else str(value))
                            ]
                        elif isinstance(raw_names, list):
                            names = [normalize_label(value) for value in raw_names]
                    except (ServerZipImportError, _V19ImportStopped):
                        raise
                    except Exception:
                        names = []
                    if names:
                        if not folder_confirmation:
                            break
                        dictionaries.append(names)
            if not names or folder_confirmation:
                for name, info in members:
                    if Path(name).name.lower() not in {"classes.txt", "obj.names", "_darknet.labels"}:
                        continue
                    try:
                        names = [
                            normalize_label(value)
                            for value in zf.read(info).decode("utf-8", errors="ignore").splitlines()
                            if normalize_label(value)
                        ]
                    except (ServerZipImportError, _V19ImportStopped):
                        raise
                    except Exception:
                        names = []
                    if names:
                        if not folder_confirmation:
                            break
                        dictionaries.append(names)
            if dictionaries:
                names = dictionaries[0]
                seen_names = {}
                for dictionary in dictionaries:
                    for class_id, name in enumerate(dictionary):
                        if name:
                            mapping_conflict |= seen_names.setdefault(class_id, name) != name
            if folder_confirmation and names:
                named_yolo_ids = {index for index, name in enumerate(names) if name}

            counts: Dict[int, int] = {}
            image_sets: Dict[int, set] = {}
            for name, info in members:
                scan_checkpoint(name)
                low = name.lower()
                if Path(low).suffix != ".txt":
                    continue
                if Path(low).name in {"classes.txt", "obj.names", "_darknet.labels", "train.txt", "val.txt", "test.txt"}:
                    continue
                if folder_confirmation and info.file_size > 32 * 1024 * 1024:
                    continue
                try:
                    lines = zf.read(info).decode("utf-8", errors="ignore").splitlines()
                except (ServerZipImportError, _V19ImportStopped):
                    raise
                except Exception:
                    continue
                if folder_confirmation and Path(name).stem not in image_stems and 'labels' not in Path(name).parts:
                    continue
                if folder_confirmation and any(line.strip() for line in lines):
                    nonempty_yolo_paths.add(name)
                for line in lines:
                    parts = line.strip().split()
                    if len(parts) < 5:
                        continue
                    try:
                        class_id = int(float(parts[0]))
                    except Exception:
                        continue
                    if class_id < 0 or (folder_confirmation and class_id > 9999):
                        continue
                    counts[class_id] = counts.get(class_id, 0) + 1
                    image_sets.setdefault(class_id, set()).add(Path(name).stem)
                    annotated_image_stems.add(Path(name).stem)
            if names or counts:
                max_class = max([len(names) - 1, *counts.keys()], default=-1)
                external_classes = [{
                    "class_id": str(index),
                    "name": names[index] if index < len(names) and names[index] else f"class_{index}",
                    "box_count": counts.get(index, 0),
                    "image_count": len(image_sets.get(index, set())),
                } for index in range(max_class + 1)]
                annotation_box_count = sum(int(row["box_count"]) for row in external_classes)
                detected_format = "YOLO"

        # A class dictionary is not annotation evidence. In particular, ZIPs
        # exported for future labeling often include data.yaml and one empty
        # .txt per image. Do not mistake these for verified background GT.
        nonempty_annotations = 0
        unreadable_annotations = 0
        annotation_sidecars = 0
        for annotation_index, (name, info) in enumerate(members, 1):
            scan_checkpoint(name)
            if annotation_index == 1 or annotation_index % 250 == 0 or annotation_index == len(members):
                performance_mark(
                    "v19.scan.annotation_checkpoint",
                    {"project_id": "", "upload_id": "", "scan_index": annotation_index, "scan_total": len(members)},
                )
            suffix = Path(name).suffix.lower()
            base = Path(name).name.lower()
            if suffix == ".txt":
                if base in {"classes.txt", "obj.names", "_darknet.labels", "train.txt", "val.txt", "test.txt"}:
                    continue
                if folder_confirmation and Path(name).stem not in image_stems and 'labels' not in Path(name).parts:
                    continue
                annotation_sidecars += 1
                try:
                    if info.file_size > 32 * 1024 * 1024:
                        unreadable_annotations += 1
                        continue
                    if zf.read(info).strip():
                        nonempty_annotations += 1
                        annotation_sources.add('YOLO')
                except (ServerZipImportError, _V19ImportStopped):
                    raise
                except Exception:
                    unreadable_annotations += 1
            elif suffix == ".xml":
                annotation_sidecars += 1
                try:
                    if info.file_size > 32 * 1024 * 1024:
                        unreadable_annotations += 1
                        continue
                    if ET.fromstring(zf.read(info)).find("object") is not None:
                        nonempty_annotations += 1
                        annotation_sources.add('Pascal VOC')
                except (ServerZipImportError, _V19ImportStopped):
                    raise
                except Exception:
                    unreadable_annotations += 1
            elif suffix == ".json" and ("coco" in name.lower() or "annotation" in name.lower()):
                try:
                    if info.file_size > 64 * 1024 * 1024:
                        unreadable_annotations += 1
                        continue
                    raw = json.loads(zf.read(info).decode("utf-8"))
                    if isinstance(raw, dict) and isinstance(raw.get("annotations"), list):
                        annotation_sidecars += 1
                        if raw["annotations"]:
                            nonempty_annotations += 1
                            annotation_sources.add('COCO')
                except (ServerZipImportError, _V19ImportStopped):
                    raise
                except Exception:
                    unreadable_annotations += 1

        associated_stems = {Path(row["path"]).stem for row in images}
        annotated_count = len(associated_stems.intersection(annotated_image_stems))
        valid_source_images = len(images)
        if folder_confirmation:
            mapping_conflict |= bool(annotation_sources - ({detected_format} if detected_format != 'images' else {'YOLO'}))
            matched = {}
            if detected_format in {'YOLO', 'images'}:
                label_paths = {name for name, _ in members if name.lower().endswith('.txt')
                               and Path(name).name.lower() not in {'classes.txt', 'obj.names', '_darknet.labels', 'train.txt', 'val.txt', 'test.txt'}}
                label_stems = zip_folders.sources_by_stem(label_paths)
                matched = {path: zip_folders.yolo_sidecar(path, label_paths, label_stems, image_stems) for path in image_paths}
                mapping_conflict |= bool(nonempty_yolo_paths - set(matched.values()))
            if annotation_sources:
                nonempty_annotations = max(1, nonempty_annotations)
            else:
                annotated_paths.clear()
            member_info = dict(members)
            class_ids = named_yolo_ids if named_yolo_ids is not None else {int(row['class_id']) for row in external_classes if detected_format == 'YOLO'}
            yolo_boxes = {}
            yolo_images = {}
            valid_source_images = annotated_count = 0
            for row in images:
                path = row['path']
                scan_checkpoint(path)
                dimensions = zip_folders.inspect_image(zf, member_info[path])
                if dimensions is None:
                    row['annotation_state'] = 'INVALID_IMAGE'
                    continue
                width, height, row['content_sha256'] = dimensions
                valid_source_images += 1
                if detected_format in {'YOLO', 'images'}:
                    sidecar = matched.get(path)
                    state, counts, annotation_sha = zip_folders.inspect_yolo_sidecar(zf, member_info.get(sidecar), class_ids, (width, height))
                    row.update(annotation_state=state, class_ids=sorted(counts), annotation_sha256=annotation_sha)
                    if sidecar:
                        row['annotation_member'] = sidecar
                    for class_id, box_count in counts.items():
                        yolo_boxes[class_id] = yolo_boxes.get(class_id, 0) + box_count
                        yolo_images[class_id] = yolo_images.get(class_id, 0) + 1
                else:
                    row['annotation_state'] = 'VALID_GT' if path in annotated_paths else 'MISSING_SIDECAR'
                if row['annotation_state'] in {'VALID_GT', 'PARTIAL_ANNOTATION'}:
                    row['annotation_format'] = detected_format
                    annotated_count += 1
            if detected_format == 'YOLO':
                for row in external_classes:
                    class_id = int(row['class_id'])
                    row.update(box_count=yolo_boxes.get(class_id, 0), image_count=yolo_images.get(class_id, 0))
                annotation_box_count = sum(yolo_boxes.values())
        scan_kind = (
            "ANNOTATION_INVALID" if unreadable_annotations and not nonempty_annotations
            else "RAW_UNANNOTATED" if not nonempty_annotations
            else "MIXED" if annotation_box_count and annotated_count < (len(images) if folder_confirmation else len(associated_stems))
            else "ANNOTATED_VALID" if annotation_box_count else "ANNOTATION_INVALID"
        )

        # Only bounded per-class source refs are stored, never preview image
        # bytes or guessed target labels. The API serves images from source.zip
        # before any AnnotationRepository/MaterialRepository mutation.
        class_samples = build_zip_class_samples(zf, images, external_classes, detected_format, limit=8, normalize_name=normalize_label)
        if progress_cb:
            try:
                progress_cb(
                    "SCAN",
                    None,
                    None,
                    f"扫描完成：{len(images)} 张图片，格式 {detected_format}",
                )
            except (ServerZipImportError, _V19ImportStopped):
                raise
            except Exception:
                pass

    return {
        "class_samples": class_samples,
        **({'folder_mapping_conflict': mapping_conflict, 'valid_source_images': valid_source_images,
            'purpose_confirmation_supported': detected_format in {'YOLO', 'images'} and valid_source_images > 0}
           if folder_confirmation else {}),
        "file_count": file_count,
        "image_count": len(images),
        "images": images,
        "format_hints": sorted(hints) or ["未知"],
        "detected_format": detected_format,
        "external_classes": external_classes,
        "annotation_box_count": annotation_box_count,
        "annotated_source_images": annotated_count,
        "unannotated_source_images": max(0, valid_source_images - annotated_count),
        "scan_kind": scan_kind,
        "annotation_sidecars": annotation_sidecars,
        "nonempty_annotation_files": nonempty_annotations,
        "unreadable_annotation_files": unreadable_annotations,
        "uncompressed_size_mb": round(total_size / 1024 / 1024, 2),
    }

def _v19_prepare_scan(project_id: str, scan: Dict[str, Any]) -> Dict[str, Any]:
    prepared = dict(scan or {})
    classes = list(prepared.get("external_classes") or [])
    if prepared.get("scan_kind") == "RAW_UNANNOTATED":
        # A data.yaml/classes.txt describes possible *classes*, not proof that
        # any image was annotated. Keep it as a hint for the following AI task.
        prepared["external_class_hints"] = external_label_facts(classes) if classes else []
        prepared["external_classes"] = []
        prepared["label_confirmation_required"] = False
    elif classes:
        prepared["external_classes"] = external_label_facts(classes)
        prepared["label_confirmation_required"] = True
    else:
        prepared["external_classes"] = []
        prepared["label_confirmation_required"] = False
    return prepared

def _v19_folder_archive_digest(path: Path, check_stop=None) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda: source.read(8 * 1024 * 1024), b''):
            if check_stop:
                check_stop()
            digest.update(chunk)
    return digest.hexdigest()

def _v19_store_folder_scan(project_id, job_id, zip_path, scan, check_stop=None):
    source_sha = _v19_folder_archive_digest(zip_path, check_stop)
    images = scan['images']
    if len({row['path'] for row in images}) != len(images):
        raise ValueError('ZIP 中存在重复规范化图片路径')
    scan_digest = zip_folders.scan_identity(project_id, job_id, source_sha, images, scan)
    scan.update(source_zip_sha256=source_sha, source_scan_digest=scan_digest,
                folder_confirmation_required=True)
    atomic_write_json(v19_job_dir(project_id, job_id) / 'scan-folders.json', {
        'source_scan_digest': scan_digest, 'items': zip_folders.folder_rows(images),
    })

def _v19_stop_fence(project_id: str, job_id: str) -> FileLock:
    # The same original lock must be reentrant for state updates inside commit,
    # start and cancel; never unlink its inode during history cleanup.
    return FileLock(str(v19_job_dir(project_id, job_id) / ".stop.lock"), timeout=120, is_singleton=True)

def _v19_check_stop(project_id: str, job_id: str) -> None:
    hook = _V19_CHECK_STOP_HOOK.get()
    if hook is not None:
        hook()
    if v19_read_job(project_id, job_id).get("cancel_requested"):
        raise _V19ImportStopped("用户中断了尚未提交的 ZIP 素材导入")

def _v19_cleanup_uncommitted_job(project_id: str, job_id: str, *, preserve_report=False) -> Dict[str, Any]:
    """Delete only files owned by one pre-commit ZIP job; keep job.json audit."""
    jobs_root = v19_import_jobs_dir(project_id).resolve()
    job_root = (jobs_root / str(job_id)).resolve()
    if job_root.parent != jobs_root:
        raise RuntimeError("非法 ZIP 导入任务标识，已拒绝清理")

    released = 0
    removed: List[str] = []
    for name in (
        "source.zip", "source.zip.assembling", "scan-images.json", "scan-folders.json",
        "scan-class-samples.json", "report.json",
    ):
        if preserve_report and name == "report.json":
            continue
        path = job_root / name
        if not path.exists():
            continue
        try:
            if path.is_file():
                released += path.stat().st_size
            path.unlink(missing_ok=True)
            removed.append(name)
        except OSError as error:
            raise RuntimeError(f"无法清理任务文件 {name}: {error}") from error

    for name in ("extracted", "staging", "previews", "thumbnails"):
        path = job_root / name
        if not path.exists():
            continue
        try:
            for owned in path.rglob("*"):
                if owned.is_file():
                    try:
                        released += owned.stat().st_size
                    except OSError:
                        pass
            shutil.rmtree(path)
            removed.append(name + "/")
        except OSError as error:
            raise RuntimeError(f"无法清理任务目录 {name}: {error}") from error

    upload_root = project_dir(project_id) / "import_uploads" / str(job_id)
    if upload_root.exists():
        try:
            released += _v19_multipart_repository(project_id).discard(job_id)
            removed.append("multipart-session/")
        except (OSError, ValueError) as error:
            raise RuntimeError(f"无法清理任务分片会话: {error}") from error
    return {"released_bytes": int(released), "removed": removed}

def _v19_finish_cancel(project_id: str, job_id: str, *, message: str) -> Dict[str, Any]:
    """Finish a pre-commit cancellation or persist a visible retryable failure."""
    try:
        cleanup = _v19_cleanup_uncommitted_job(project_id, job_id)
    except Exception as error:
        job = v19_read_job(project_id, job_id)
        job.update(
            status="failed", stage="取消清理失败，可重试", phase="FAILED",
            cleanup_status="failed", cleanup_error=str(error),
            error=str(error), message="未删除任何正式素材；请重试取消清理",
            finished_at=now_iso(),
        )
        v19_write_job(project_id, job)
        return job
    job = v19_read_job(project_id, job_id)
    job.update(
        status="cancelled", stage="已取消并清理未提交缓存",
        phase="CANCELLED", progress=0, cancel_requested=True,
        cleanup_status="complete", cleanup_error="",
        cleanup_released_bytes=int(cleanup["released_bytes"]),
        cleanup_removed=list(cleanup["removed"]),
        error="", message=message, finished_at=now_iso(),
    )
    v19_write_job(project_id, job)
    return job

def _v19_multipart_repository(project_id: str) -> ZipMultipartRepository:
    return ZipMultipartRepository(project_dir(project_id))

def _v19_finalize_multipart_upload_impl(
    project_id: str, upload_id: str,
    diagnostics: Optional[List[Dict[str, Any]]] = None,
):
    key = (str(project_id), str(upload_id))
    jd = v19_job_dir(project_id, upload_id)
    jd.mkdir(parents=True, exist_ok=True)
    finalize_lock = FileLock(str(jd / ".finalize.lock"), timeout=-1)
    finalize_lock_acquired = False
    try:
        # The in-memory guard only coordinates threads in this process.  The
        # file lock is the durable ownership fence when more than one API
        # process observes the same completed multipart upload.
        finalize_lock.acquire()
        finalize_lock_acquired = True
        initial = v19_read_job(project_id, upload_id)
        if str(initial.get("status") or "").strip().lower() in {
            "cancelled", "canceled", "done", "failed", "selecting", "running",
        }:
            return
        _v19_check_stop(project_id, upload_id)
        timing_identity = {
            "surface": "v19.multipart.finalize",
            "project_id": str(project_id),
            "upload_id": str(upload_id),
            "task_id": str(initial.get("finalize_task_id") or ""),
            "execution_owner": str(initial.get("finalize_execution_owner") or ""),
        }
        timing_windows = diagnostics if diagnostics is not None else []
        finalize_started_wall_ms = time.time_ns() / 1_000_000

        def record_window(name: str, started_ms: float, completed: bool = True) -> None:
            ended_ms = time.time_ns() / 1_000_000
            timing_windows.append({
                "kind": "window", "name": name,
                "completed": completed,
                "wall_start_ms": started_ms, "wall_end_ms": ended_ms,
                "duration_ms": round(ended_ms - started_ms, 3),
                "identity": timing_identity,
            })
        repository = _v19_multipart_repository(project_id)
        session = repository.get(upload_id)
        job = v19_read_job(project_id, upload_id)
        zip_path = jd / "source.zip"

        merge_started = time.time()
        _v19_check_stop(project_id, upload_id)
        v19_update_job(
            project_id, upload_id,
            status="merging", stage="正在合并 ZIP 分片", progress=35,
            upload_progress=100,
            phase="MERGE", phase_completed=0,
            phase_total=int(session.get("file_size") or 0), phase_unit="bytes",
            phase_progress=0, phase_elapsed_seconds=0, eta_seconds=None,
            message="文件已上传，服务器正在后台合并 ZIP；页面可以关闭",
        )
        if not (
            str(session.get("status") or "") == "completed"
            and zip_path.is_file()
        ):
            last_merge_emit = 0.0
            def merge_progress(written, total_bytes, part_number, total_parts):
                nonlocal last_merge_emit
                tick = time.monotonic()
                if written != total_bytes and tick - last_merge_emit < 0.5:
                    return
                last_merge_emit = tick
                metrics = v19_phase_metrics("MERGE", written, total_bytes, started_at=merge_started)
                v19_update_job(
                    project_id,
                    upload_id,
                    status="merging",
                    stage="正在合并 ZIP 分片",
                    progress=round(35 + metrics["phase_progress"] * 0.05, 2),
                    phase_unit="bytes",
                    message=f"正在合并分片 {part_number}/{total_parts}",
                    **metrics,
                )
            merge_wall_started_ms = time.time_ns() / 1_000_000
            merge_completed = False
            performance_mark("v19.finalize.merge_begin", timing_identity)
            try:
                repository.assemble(
                    upload_id, zip_path, on_progress=merge_progress,
                    cancel_check=lambda: _v19_check_stop(project_id, upload_id),
                )
                merge_completed = True
            finally:
                record_window("v19.finalize.merge", merge_wall_started_ms, merge_completed)
            session = repository.get(upload_id)

        verify_started = time.time()
        scan_started: Optional[float] = None
        _v19_check_stop(project_id, upload_id)
        v19_update_job(
            project_id, upload_id,
            status="validating", stage="正在校验 ZIP 结构", progress=40,
            upload_progress=100, uploaded_bytes=zip_path.stat().st_size,
            phase="VERIFY", phase_completed=None, phase_total=None, phase_unit="files",
            phase_progress=None, phase_elapsed_seconds=0, eta_seconds=None,
            message="ZIP 合并完成，正在校验压缩包目录结构",
        )
        last_verify_emit = 0.0
        verify_wall_started_ms = time.time_ns() / 1_000_000
        scan_wall_started_ms: Optional[float] = None
        def scan_progress(phase, done, total_files, current_name):
            nonlocal last_verify_emit, scan_started, scan_wall_started_ms
            _v19_check_stop(project_id, upload_id)
            if phase == "VERIFY":
                tick = time.monotonic()
                if done != total_files and tick - last_verify_emit < 0.5:
                    return
                last_verify_emit = tick
                metrics = v19_phase_metrics("VERIFY", done, total_files, started_at=verify_started)
                phase_progress = metrics["phase_progress"]
                v19_update_job(
                    project_id,
                    upload_id,
                    status="validating",
                    stage="正在校验 ZIP 结构",
                    progress=round(40 + float(phase_progress or 0) * 0.02, 2),
                    phase_unit="files",
                    message=f"正在校验目录 {done}/{total_files} · {current_name}",
                    **metrics,
                )
                return

            if scan_started is None:
                scan_started = time.time()
            if scan_wall_started_ms is None:
                scan_wall_started_ms = time.time_ns() / 1_000_000
                timing_windows.append({
                    "kind": "window", "name": "v19.finalize.verify",
                    "completed": True,
                    "wall_start_ms": verify_wall_started_ms,
                    "wall_end_ms": scan_wall_started_ms,
                    "duration_ms": round(scan_wall_started_ms - verify_wall_started_ms, 3),
                    "identity": timing_identity,
                })
            metrics = v19_phase_metrics("SCAN", None, None, started_at=scan_started)
            v19_update_job(
                project_id,
                upload_id,
                status="validating",
                stage="正在扫描图片与外部标注",
                progress=42,
                phase_unit="",
                message=str(current_name or "正在识别图片与外部标注"),
                **metrics,
            )

        scan_total_started = time.time()
        folder_confirmation = bool(v19_read_job(project_id, upload_id).get('folder_confirmation_requested'))
        scan = _v19_prepare_scan(project_id, v19_scan_zip(zip_path, scan_progress, folder_confirmation=True)
                                 if folder_confirmation else v19_scan_zip(zip_path, scan_progress))
        if scan_wall_started_ms is None:
            # A valid raw ZIP still emits the scan progress callback; retain the
            # honest total as scan if an alternate scanner completed without it.
            scan_wall_started_ms = verify_wall_started_ms
        record_window("v19.finalize.scan", scan_wall_started_ms)
        if folder_confirmation:
            _v19_store_folder_scan(project_id, upload_id, zip_path, scan, check_stop=lambda: _v19_check_stop(project_id, upload_id))
        _v19_check_stop(project_id, upload_id)
        scan_seconds = round(max(0.0, time.time() - scan_total_started), 2)
        if scan.get("image_count", 0) == 0:
            raise ValueError("ZIP 内容不匹配：压缩包内没有识别到支持的图片文件。")
        scan_images = list(scan.pop("images", []) or [])
        scan_class_samples = dict(scan.pop("class_samples", {}) or {})
        v19_write_scan_images(project_id, upload_id, scan_images)
        v19_write_class_samples(project_id, upload_id, scan_class_samples)
        latest = v19_read_job(project_id, upload_id)
        finished = {
            **latest, **scan,
            "id": upload_id, "project_id": project_id,
            "dataset_id": latest.get("dataset_id") or session.get("dataset_id") or "default",
            "batch_id": upload_id,
            "file_name": latest.get("file_name") or session.get("file_name") or "dataset.zip",
            "file_size_mb": round(zip_path.stat().st_size / 1024 / 1024, 2),
            "uploaded_bytes": zip_path.stat().st_size,
            "upload_progress": 100,
            "scan_seconds": scan_seconds,
            "status": "selecting",
            "impact_required": bool(latest.get("signed_impact_requested") and scan.get("purpose_confirmation_supported")),
            "sample_classification_required": scan.get("scan_kind") != "RAW_UNANNOTATED" or bool(latest.get("upload_algorithm_id")) or bool(latest.get("upload_classification_requested")),
            "stage": "上传与校验完成",
            "progress": 48,
            "phase": "WAITING_CONFIRMATION",
            "phase_completed": 1,
            "phase_total": 1,
            "phase_unit": "step",
            "phase_progress": 100,
            "phase_elapsed_seconds": scan_seconds,
            "eta_seconds": None,
            "message": (
                "后台扫描完成，等待确认标签并开始正式导入"
                if scan.get("label_confirmation_required")
                else "后台扫描完成，未检测到标注，可按原图直接入库" if scan.get("scan_kind") == "RAW_UNANNOTATED"
                else "后台扫描完成，请选择正样本标签或负样本分类后导入"
            ),
            "scan_images_ref": "scan-images.json",
            "class_samples_ref": "scan-class-samples.json",
            "uploaded_at": latest.get("uploaded_at") or now_iso(),
            "updated_at": now_iso(),
        }
        with _v19_stop_fence(project_id, upload_id):
            _v19_check_stop(project_id, upload_id)
            v19_write_job(project_id, finished)
        record_window("v19.finalize.to_selecting", finalize_started_wall_ms)
    except _V19ImportStopped as stopped:
        _v19_finish_cancel(project_id, upload_id, message=str(stopped))
    except zipfile.BadZipFile:
        with _v19_stop_fence(project_id, upload_id):
            current = v19_read_job(project_id, upload_id)
            terminal = str(current.get("status") or "").strip().lower()
            if terminal not in {"cancelled", "canceled", "done"}:
                if current.get("cancel_requested"):
                    _v19_finish_cancel(project_id, upload_id, message="已取消 ZIP 校验并清理未提交缓存")
                else:
                    failed_progress = v19_zip_display_progress(current)["overall_progress"]
                    current.update(
                        status="failed", stage="ZIP 校验失败", progress=failed_progress,
                        phase="FAILED", upload_progress=100,
                        error="压缩包已损坏、格式不正确或不是有效 ZIP。",
                        message="ZIP 校验失败", finished_at=now_iso(),
                    )
                    v19_write_job(project_id, current)
    except ExecutionFencedError:
        raise
    except Exception as error:
        with _v19_stop_fence(project_id, upload_id):
            current = v19_read_job(project_id, upload_id)
            terminal = str(current.get("status") or "").strip().lower()
            if terminal not in {"cancelled", "canceled", "done"}:
                if current.get("cancel_requested"):
                    _v19_finish_cancel(project_id, upload_id, message="已取消 ZIP 处理并清理未提交缓存")
                else:
                    failed_progress = v19_zip_display_progress(current)["overall_progress"]
                    current.update(
                        status="failed", stage="ZIP 处理失败", progress=failed_progress,
                        phase="FAILED", upload_progress=100, error=str(error), message=str(error),
                        finished_at=now_iso(),
                    )
                    v19_write_job(project_id, current)
    finally:
        if finalize_lock_acquired:
            finalize_lock.release()
        with _V19_UPLOAD_FINALIZE_GUARD:
            _V19_UPLOAD_FINALIZE_ACTIVE.discard(key)
