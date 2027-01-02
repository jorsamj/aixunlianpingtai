from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from platform_core.task_runtime import (
    ExecutionFencedError,
    ProcessController,
    TaskKind,
    TaskStatus,
    launch_process,
)


VENDOR_TARGETS = {"tensorrt", "ascend", "rockchip", "sophon", "cambricon"}
ENVIRONMENT_ERROR_CODES = {
    "TENSORRT_NOT_FOUND", "ATC_NOT_FOUND", "RKNN_TOOLKIT_NOT_FOUND",
    "ONNX_VALIDATION_FAILED",
    "TPU_MLIR_NOT_FOUND", "TPU_MLIR_UNAVAILABLE", "REMOTE_AUTH_REQUIRED",
    "MAGICMIND_ENVIRONMENT_UNAVAILABLE",
}
TERMINAL_CONVERSION_STATUSES = {
    "done",
    "failed",
    "stopped",
    "cancelled",
    "blocked_by_hardware",
    "blocked_by_environment",
    "candidate_ready",
}


def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write(path: Path, value: dict) -> None:
    """Write the conversion record under the shared job.json lock, atomically.

    Same lock identity as ``deployment_worker.update`` and the numeric-evidence
    projection (``<job.json>.lock``); a reader never sees a partial record and a
    concurrent numeric summary is not silently overwritten by a torn write.
    """
    from filelock import FileLock

    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + ".lock", timeout=60):
        temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        try:
            temporary.write_text(
                json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
            if path.name == "job.json" and isinstance(value, dict):
                from platform_core.cambricon_permissions import apply_job_record_permissions

                apply_job_record_permissions(temporary, value, target=path)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def _sophon_missing_tpu_reference_blocks(job: dict) -> bool:
    if str(job.get("target") or "").lower() != "sophon":
        return False
    from platform_core.sophon_runtime import sophon_missing_tpu_reference_blocks_delivery
    if sophon_missing_tpu_reference_blocks_delivery(job):
        return True
    manifest_path = str(job.get("manifest_path") or "").strip()
    if manifest_path:
        try:
            manifest = _read(Path(manifest_path))
        except Exception:
            manifest = {}
        if manifest and sophon_missing_tpu_reference_blocks_delivery(manifest):
            return True
    return False


def conversion_outcome(job: dict) -> TaskStatus:
    job_status = str(job.get("status") or "").strip().lower()
    if job_status in {"done", "blocked_by_hardware", "candidate_ready"} \
            and _sophon_missing_tpu_reference_blocks(job):
        return TaskStatus.FAILED
    if job_status == "blocked_by_hardware":
        return TaskStatus.BLOCKED_BY_HARDWARE
    if job_status == "blocked_by_environment":
        return TaskStatus.BLOCKED_BY_ENVIRONMENT
    if job_status == "candidate_ready":
        return TaskStatus.PARTIAL_SUCCESS
    if job_status == "done":
        if str(job.get("target")) in VENDOR_TARGETS and not bool(job.get("hardware_verified")):
            return TaskStatus.BLOCKED_BY_HARDWARE
        return TaskStatus.SUCCEEDED
    if job_status in {"stopped", "cancelled"}:
        return TaskStatus.CANCELLED
    if str(job.get("error_code")) in ENVIRONMENT_ERROR_CODES:
        return TaskStatus.BLOCKED_BY_ENVIRONMENT
    return TaskStatus.FAILED


def _finalize_conversion_job(
    context,
    job_file: Path,
    job: dict,
    *,
    recovered_from_completed_work: bool,
    data_dir: Path | None = None,
) -> tuple[TaskStatus, str]:
    status = conversion_outcome(job)
    if (status is TaskStatus.FAILED
            and str(job.get("status") or "").lower() in {"done", "blocked_by_hardware", "candidate_ready"}
            and _sophon_missing_tpu_reference_blocks(job)):
        job.update({
            "status": "failed",
            "error_code": "SOPHON_TPU_REFERENCE_MISSING",
            "error": "TPU 参考缺失时缺少本次 attempt 官方 TPU IR 参考对照执行证据，禁止普通成功、正式登记或外发",
            "message": "转换产物缺少官方 TPU IR 参考对照执行证据",
            "solution": "保留诊断与未执行证据，使用已审计的 TPU-MLIR 1.30.2 重新转换。",
        })
    if status is TaskStatus.BLOCKED_BY_HARDWARE and str(job.get("status") or "").lower() != "blocked_by_hardware":
        job.update({
            "status": "blocked_by_hardware",
            "conversion_status": "converted",
            "stage": "等待目标硬件验证",
            "message": ("MagicMind 离线产物已生成，等待 MLU370-S4 板端推理验证。"
                        if job.get("target") == "cambricon"
                        else "转换产物已生成，但当前环境无法用目标 Runtime/芯片真实加载，不能标记为通过。"),
            "hardware_verified": False,
        })
    if status is TaskStatus.BLOCKED_BY_ENVIRONMENT and str(job.get("status") or "").lower() == "failed":
        job["conversion_status"] = job.get("conversion_status") or "blocked_by_environment"

    context.assert_current_execution()
    _write(job_file, job)
    result = {
        "job_id": job.get("id"),
        "status": job.get("status"),
        "target": job.get("target"),
        "exit_code": job.get("exit_code"),
        "duration_seconds": job.get("duration_seconds"),
        "manifest_path": job.get("manifest_path"),
        "outputs": job.get("outputs") or [],
        "error": job.get("error") or "",
        "error_code": job.get("error_code") or "",
        "hardware_verified": bool(job.get("hardware_verified")),
        "recovered_from_completed_work": bool(recovered_from_completed_work),
    }
    for key in ("quality_exception", "quality_exception_accepted", "sophon_quality_warning",
                "numeric_quality_warning", "sophon_candidate", "sophon_failure_diagnostic"):
        if isinstance(job.get(key), dict):
            result[key] = job[key]
    if status is TaskStatus.FAILED and job.get("target") == "sophon":
        from platform_core.conversion import file_record
        from platform_core.deployment.sophon_checkpoint import BMODEL_CHECKPOINT, BMODEL_RESUMABLE, CHECKPOINT

        checkpoint = job_file.parent / "work" / CHECKPOINT
        attempt = getattr(context.task, "attempt", 0)
        if (attempt and checkpoint.is_file() and not checkpoint.is_symlink()
                and checkpoint.stat().st_size <= 262_144):
            try:
                record = file_record(checkpoint)
                evidence = _read(checkpoint)
                if (evidence.get("job_id") == context.task.task_id and evidence.get("attempt") == attempt
                        and (evidence.get("identity") or {}).get("project_id") == context.task.project_id
                        and record == file_record(checkpoint)):
                    result["sophon_onnx_checkpoint"] = {**record, "attempt": attempt}
                    candidate = checkpoint.with_name(BMODEL_CHECKPOINT)
                    if (job.get("error_code") in {"SOPHON_BMODEL_SIMULATION_TIMEOUT", "SOPHON_FP16_SOURCE_COMPARISON_FAILED",
                                                   "SOPHON_SUPPLEMENTAL_CANDIDATE", "SOPHON_REAL_IMAGE_VALIDATION_FAILED"}
                            and candidate.is_file() and not candidate.is_symlink()
                            and candidate.stat().st_size <= 262_144):
                        candidate_record = file_record(candidate)
                        facts = _read(candidate)
                        if (facts.get("attempt") == attempt and facts.get("checkpoint_identity") == evidence["identity"]
                                and facts.get("onnx") == evidence["onnx"]
                                and facts.get("compiler_numeric_status") in BMODEL_RESUMABLE
                                and facts.get("tpu_ir_official_status") == "PASSED"
                                and candidate_record == file_record(candidate)):
                            result["sophon_bmodel_checkpoint"] = {**candidate_record, "attempt": attempt,
                                                                  "supplemental": bool(facts.get("supplemental"))}
            except (OSError, ValueError, TypeError):
                pass
    result_ref = "conversion/result.json"
    progress = float(job.get("progress") or 0)
    if status in {TaskStatus.SUCCEEDED, TaskStatus.PARTIAL_SUCCESS, TaskStatus.BLOCKED_BY_HARDWARE}:
        progress = 100.0
    context.heartbeat(
        progress=progress,
        stage=str(job.get("stage") or ("RECOVERED" if recovered_from_completed_work else "FINISHED")),
        current_item=str(job.get("source_name") or ""),
    )
    # Delivery is a chain of independent facts. Each stage reports its own real
    # outcome; a failure here never downgrades a conversion that already
    # committed its artifacts, and it is never hidden behind a bare success.
    delivery_chain = {
        "artifact_registration": {"status": "skipped", "artifacts_registered": 0,
                                  "artifact_ids": [], "error_code": "", "reason": ""},
        "publish_request": {"status": "skipped", "reason": ""},
    }
    if data_dir is not None:
        source_id = str(job.get("source_id") or "")
        parts = source_id.split("::")
        if not (source_id.startswith("version::") and len(parts) == 3 and parts[1] and parts[2]):
            delivery_chain["artifact_registration"] = {
                "status": "not_bound", "artifacts_registered": 0, "artifact_ids": [],
                "error_code": "",
                "reason": "转换任务未绑定正式算法版本，无法登记到版本",
            }
        else:
            _, algorithm_id, version_id = parts
            project_id = str(context.task.project_id)
            from platform_core.model_artifacts import SUCCESSFUL_CONVERSION_STATUSES
            job_status = str(job.get("status") or "").lower()
            if job_status in SUCCESSFUL_CONVERSION_STATUSES:
                try:
                    from platform_core.model_artifacts import (
                        refresh_conversion_artifact_registration,
                    )
                    # The owner returns an empty list for a missing/retired
                    # version or a job without matching outputs; none of those
                    # may be reported as a successful registration.
                    registration = refresh_conversion_artifact_registration(
                        data_dir=Path(data_dir), project_id=project_id,
                        algorithm_id=algorithm_id, version_id=version_id,
                        conversion_job_id=str(job.get("id") or ""),
                    )
                    delivery_chain["artifact_registration"] = {
                        "status": registration["status"],
                        "artifacts_registered": int(registration["artifacts_registered"]),
                        "artifact_ids": list(registration["artifact_ids"]),
                        "error_code": str(registration.get("error_code") or ""),
                        "reason": str(registration.get("reason") or ""),
                    }
                except Exception as error:  # recorded, never converted into a silent pass
                    delivery_chain["artifact_registration"] = {
                        "status": "failed", "artifacts_registered": 0, "artifact_ids": [],
                        "error_code": type(error).__name__, "reason": str(error)[:300]}
            else:
                delivery_chain["artifact_registration"] = {
                    "status": "not_applicable", "artifacts_registered": 0, "artifact_ids": [],
                    "error_code": "",
                    "reason": f"转换状态 {job_status or 'unknown'} 不产生可登记产物"}
        # Publication is additive. Failure to request publishing must never
        # downgrade a conversion artifact that is already committed durably.
        try:
            from platform_core.external_publish_request import (
                request_external_auto_publish_for_conversion_if_enabled,
            )
            requested = request_external_auto_publish_for_conversion_if_enabled(
                data_dir=Path(data_dir),
                project_id=str(context.task.project_id),
                conversion_job=job,
            )
            delivery_chain["publish_request"] = {
                "status": "requested" if requested else "not_requested",
                "reason": ("" if requested else
                           "候选终态不进入自动外发" if job_status == "candidate_ready"
                           else "自动发布未启用、算法不是外部来源或版本不可发布"),
            }
        except Exception as error:
            delivery_chain["publish_request"] = {
                "status": "failed", "error_code": type(error).__name__,
                "reason": str(error)[:300]}
    result["delivery_chain"] = delivery_chain
    # The conversion history page reads job.json through the existing projection,
    # so the same chain must live on the job record the page actually owns.
    if data_dir is not None:
        job["delivery_chain"] = delivery_chain
        _write(job_file, job)
    context.artifacts.atomic_write_json(context.task.task_id, result_ref, result)
    return status, result_ref


def write_magicmind_execution_authorization(context, job_dir: Path, job_file: Path,
                                            *, access_receipt: dict | None = None) -> str:
    """Publish the immutable Worker-owned authorization for this exact attempt.

    Called only by the trusted TaskRuntime conversion handler before spawning
    the conversion worker.  The runner reads this record and job.json; request
    fields in the socket payload never establish authority by themselves.
    Under a registered container profile this also prepares the minimal POSIX
    ACL access for the current attempt and records the exclusive grants so the
    same attempt can revoke them afterwards.  The anchor keeps its existing
    owner; no parallel authorization file is created.
    """
    from platform_core.cambricon_container import EXECUTION_AUTHORIZATION_SCHEMA

    context.assert_current_execution()
    job = _read(job_file)
    task = context.task
    project_id = str(getattr(task, "project_id", "") or "")
    task_id = str(getattr(task, "task_id", "") or "")
    attempt = getattr(task, "attempt", 0)
    kind = getattr(task, "kind", None)
    job_id = str(job.get("id") or "")
    target = str(job.get("target") or "").strip().lower()
    if (kind != TaskKind.MODEL_CONVERSION or type(attempt) is not int or attempt < 1
            or not project_id or not task_id or not job_id or target != "cambricon"
            or str(job.get("project_id") or "") != project_id):
        raise PermissionError("MagicMind execution authorization requires the current conversion task, job and attempt")
    if job.get("task_id") and str(job.get("task_id")) != task_id:
        raise PermissionError("MagicMind job task identity does not match the current task")
    if job.get("attempt") is not None and (type(job.get("attempt")) is not int or int(job.get("attempt")) != attempt):
        raise PermissionError("MagicMind job attempt does not match the current attempt")
    work_dir = (Path(job_dir) / "work").resolve()
    job_dir = Path(job_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    anchor = {
        "schema": EXECUTION_AUTHORIZATION_SCHEMA,
        "task_id": task_id,
        "project_id": project_id,
        "job_id": job_id,
        "attempt": attempt,
        "target": "cambricon",
        "task_kind": "MODEL_CONVERSION",
        "job_dir": job_dir.as_posix(),
        "work_dir": work_dir.as_posix(),
    }
    ref = context.artifacts.write_execution_anchor(task_id, attempt, anchor)
    context.assert_current_execution()
    from platform_core.cambricon_permissions import (
        container_profile_configured,
        prepare_attempt_access,
    )

    profile = container_profile_configured()
    if profile is not None:
        anchor_path = (Path(context.artifacts.root) / task_id / "execution-inputs" / "v1"
                       / f"attempt-{attempt}.json")
        receipt = prepare_attempt_access(
            profile, work_root=Path(profile["work_root"]), project_id=project_id,
            job_id=job_id, task_id=task_id, attempt=attempt, anchor_path=anchor_path,
        )
        context.assert_current_execution()
        if access_receipt is not None:
            access_receipt.update(receipt)
    return ref


def _release_magicmind_access(target: str, access_receipt: dict | None, job_dir: Path) -> None:
    """Revoke only this attempt's exclusive ACL grants and request temp dirs."""
    if target != "cambricon" or not access_receipt:
        return
    from platform_core.cambricon_permissions import (
        attempt_access_lock,
        cleanup_attempt_request_dirs,
        container_profile_configured,
        revoke_attempt_access,
    )

    profile = container_profile_configured()
    if profile is None:
        return
    work_dir = Path(job_dir) / "work"
    attempt = access_receipt.get("attempt")
    with attempt_access_lock(work_dir):
        revoke_attempt_access(
            profile, exclusive=access_receipt.get("exclusive") or [],
            attempt=attempt, anchor_dir=access_receipt.get("anchor_dir"),
            work_dir=work_dir, job_dir=Path(job_dir), _locked=True,
        )
        if isinstance(attempt, int) and attempt >= 1:
            cleanup_attempt_request_dirs(work_dir, profile, attempt)


def run_conversion(context, *, data_dir: Path | None = None) -> tuple[TaskStatus, str]:
    request = context.artifacts.read_json(context.task.task_id, context.task.payload_ref, default={})
    if request.get("execution_mode") == "numeric_verification":
        return run_numeric_verification(context, request)
    if request.get("execution_mode") == "remote" and request.get("target") == "sophon":
        return run_remote_conversion(context, data_dir=data_dir, recovering=False)
    job_dir = Path(str(request.get("job_dir") or "")).resolve()
    job_file = job_dir / "job.json"
    worker = Path(str(request.get("worker_path") or "")).resolve()
    if not job_file.is_file() or not worker.is_file():
        raise FileNotFoundError("转换任务或转换执行器不存在")
    target = str(request.get("target") or "").strip().lower()
    access_receipt: dict = {}
    if target == "cambricon":
        write_magicmind_execution_authorization(
            context, job_dir, job_file, access_receipt=access_receipt)
    stdout_path = job_dir / "worker.stdout.log"
    command = [str(request.get("python_path") or sys.executable), str(worker), "--job-dir", str(job_dir)]
    if target in {"sophon", "cambricon"}:
        attempt = getattr(context.task, "attempt", 0)
        if attempt:
            command.extend(["--conversion-attempt", str(attempt)])
    if target == "sophon" and request.get("sophon_onnx_resume"):
        command.extend(["--sophon-onnx-resume", json.dumps(request["sophon_onnx_resume"], separators=(",", ":"))])
    started = time.perf_counter()
    controller = ProcessController()
    try:
        with stdout_path.open("ab") as stdout:
            launched = launch_process(
                command,
                cwd=worker.parent,
                stdout=stdout,
                stderr=subprocess.STDOUT,
            )
            try:
                context.bind_process(launched.identity)
                while launched.process.poll() is None:
                    job = _read(job_file)
                    context.heartbeat(
                        progress=float(job.get("progress") or 0),
                        stage=str(job.get("stage") or "CONVERTING"),
                        current_item=str(job.get("source_name") or ""),
                    )
                    if context.cancel_requested():
                        controller.terminate_tree(launched.identity)
                        job.update({
                            "status": "stopped",
                            "stage": "已停止",
                            "message": "用户取消",
                            "cancel_requested": True,
                        })
                        context.assert_current_execution()
                        _write(job_file, job)
                        raise InterruptedError("conversion cancelled")
                    time.sleep(0.25)
            except ExecutionFencedError:
                controller.terminate_tree(launched.identity)
                raise
            except Exception:
                if context.lease_lost:
                    controller.terminate_tree(launched.identity)
                raise

        context.assert_current_execution()
        job = _read(job_file)
        job.update({
            "exit_code": launched.process.returncode,
            "duration_seconds": round(time.perf_counter() - started, 3),
            "worker_command": command,
            "stdout_path": str(stdout_path),
        })
        return _finalize_conversion_job(
            context,
            job_file,
            job,
            recovered_from_completed_work=False,
            data_dir=data_dir,
        )
    finally:
        if target == "cambricon" and access_receipt:
            try:
                _release_magicmind_access(target, access_receipt, job_dir)
            except Exception as cleanup_error:  # noqa: BLE001 - visible, never hides original error
                if sys.exc_info()[0] is not None:
                    print(f"MagicMind 独占权限回收失败：{cleanup_error}", file=sys.stderr)
                else:
                    raise


class ConversionHandler:
    def __init__(self, data_dir: Path | None = None):
        self.data_dir = Path(data_dir) if data_dir is not None else None

    def run(self, context):
        return run_conversion(context, data_dir=self.data_dir)

    def recover(self, context):
        request = context.artifacts.read_json(context.task.task_id, context.task.payload_ref, default={})
        if request.get("execution_mode") == "numeric_verification":
            return run_numeric_verification(context, request)
        if request.get("execution_mode") == "remote" and request.get("target") == "sophon":
            return run_remote_conversion(context, data_dir=self.data_dir, recovering=True)
        job_dir = Path(str(request.get("job_dir") or "")).resolve()
        job_file = job_dir / "job.json"
        job = _read(job_file) if job_file.is_file() else {}
        if str(job.get("status") or "").strip().lower() in TERMINAL_CONVERSION_STATUSES:
            return _finalize_conversion_job(
                context,
                job_file,
                job,
                recovered_from_completed_work=True,
                data_dir=self.data_dir,
            )
        return run_conversion(context, data_dir=self.data_dir)


def _reconcile_numeric_verification(directory: Path, result: dict) -> dict:
    """Re-attempt the idempotent evidence publication after a worker crash."""
    from platform_core.deployment.numeric_consistency import reconcile_numeric_verification
    return reconcile_numeric_verification(directory, result)


def run_numeric_verification(context, request: dict) -> tuple[TaskStatus, str]:
    """Reuse MODEL_CONVERSION leases/cancellation for a verification-only run.

    The conversion record remains immutable. Verification evidence lives in a
    distinct, project-scoped directory and the same durable artifact repository.
    A completed evidence document is never recomputed: a restart only re-attempts
    the identity-checked, idempotent publication of the bound summary.
    """
    directory = Path(str(request.get("verification_dir") or "")).resolve()
    worker = Path(str(request.get("worker_path") or "")).resolve()
    receipt = directory / "request.json"
    result_path = directory / "result.json"
    if not receipt.is_file() or not worker.is_file():
        raise FileNotFoundError("数值验证请求或执行器不存在")
    previous = _read(result_path)
    if previous.get("status") == "completed":
        context.assert_current_execution()
        # The worker may have died after persisting complete evidence but before
        # publishing the quality status; converge instead of silently reporting
        # an unpublished verification as complete.
        previous = _reconcile_numeric_verification(directory, previous)
        context.assert_current_execution()
        ref = "conversion/numeric-verification-result.json"
        context.artifacts.atomic_write_json(context.task.task_id, ref, previous)
        context.heartbeat(progress=100, stage="数值比较已完成", current_item=str(request.get("conversion_job_id") or ""))
        return TaskStatus.SUCCEEDED, ref
    command = [str(request.get("python_path") or sys.executable), str(worker), "--verification-dir", str(directory)]
    controller = ProcessController()
    with (directory / "worker.stdout.log").open("ab") as stdout:
        launched = launch_process(command, cwd=worker.parent, stdout=stdout, stderr=subprocess.STDOUT)
        try:
            context.bind_process(launched.identity)
            while launched.process.poll() is None:
                result = _read(result_path)
                context.heartbeat(
                    progress=float(result.get("progress") or 0),
                    stage=str(result.get("stage") or "数值比较准备中"),
                    current_item=str(request.get("conversion_job_id") or ""),
                )
                if context.cancel_requested():
                    controller.terminate_tree(launched.identity)
                    raise InterruptedError("numeric verification cancelled")
                time.sleep(0.25)
        except ExecutionFencedError:
            controller.terminate_tree(launched.identity)
            raise
        except Exception:
            if context.lease_lost:
                controller.terminate_tree(launched.identity)
            raise
    context.assert_current_execution()
    result = _read(result_path)
    if str(result.get("status") or "") in {"completed", "failed"}:
        # Idempotent: the worker already persisted the evidence and usually the
        # summary. This converges a crash window and a lost publication.
        result = _reconcile_numeric_verification(directory, result)
    result_ref = "conversion/numeric-verification-result.json"
    context.artifacts.atomic_write_json(context.task.task_id, result_ref, result)
    context.heartbeat(progress=100, stage=str(result.get("stage") or "数值比较结束"), current_item=str(request.get("conversion_job_id") or ""))
    return (TaskStatus.SUCCEEDED if result.get("status") == "completed" else TaskStatus.FAILED), result_ref


def run_remote_conversion(context, *, data_dir=None, recovering=False):
    from platform_core.remote_conversion_runtime import synchronize_remote_conversion
    request = context.artifacts.read_json(context.task.task_id, context.task.payload_ref, default={})
    job_file = Path(request["job_dir"]) / "job.json"
    job = synchronize_remote_conversion(context, request, recovering=recovering)
    return _finalize_conversion_job(
        context, job_file, job, recovered_from_completed_work=recovering, data_dir=data_dir,
    )


def worker_registration(_data_dir: Path):
    return {"handlers": {TaskKind.MODEL_CONVERSION: ConversionHandler(_data_dir)}, "capabilities": {"conversion.runtime"}}
