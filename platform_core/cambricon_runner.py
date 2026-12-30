"""Minimal privileged control-plane runner for MagicMind fixed-image execution.

This module is a reference implementation.  It is intended to run as a
dedicated administrator-owned service that alone holds container-runtime
access.  Platform Web/Worker processes only speak the restricted Unix socket
protocol and never receive Docker privileges, arbitrary mounts or secrets.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import select
import signal
import socket
import struct
import subprocess
import threading
import time
from pathlib import Path

from platform_core.cambricon_container import (
    ARCH, BOARD, EXECUTION_AUTHORIZATION_SCHEMA, PRECISION, PROFILE,
    RUNNER_PROTOCOL, RUNNER_REQUEST_SCHEMA, RUNNER_RESPONSE_SCHEMA, SDK_VERSION,
    TASK_ARTIFACTS_RELATIVE, CambriconContainerError, canonical_json,
    load_profile, parse_receipt,
)

_SAFE_ID = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
_SAFE_TOKEN = re.compile(r"^[A-Za-z0-9_-]{8,120}$")
_ATTEMPT_FILE = re.compile(r"^attempt-([1-9][0-9]*)\.json$")
_INPUT_NAMES = {"build": "magicmind-input.onnx", "inspect": "mlu370-s4-fp16.mm_model"}
_OUTPUT_NAME = "mlu370-s4-fp16.mm_model"
_TERMINAL_JOB_STATUSES = frozenset({
    "done", "failed", "stopped", "cancelled", "blocked_by_hardware", "blocked_by_environment",
})


class RunnerRejected(ValueError):
    def __init__(self, message, *, reason_code="MAGICMIND_ACTION_REJECTED"):
        super().__init__(message)
        self.reason_code = reason_code


def _safe_relative(value: str) -> tuple[str, ...]:
    if not isinstance(value, str) or not value or value.startswith("/") or "\\" in value or "\x00" in value:
        raise RunnerRejected("受控 runner 拒绝非法的相对任务路径", reason_code="MAGICMIND_PATH_REJECTED")
    parts = tuple(value.split("/"))
    if any(part in {"", ".", ".."} for part in parts):
        raise RunnerRejected("受控 runner 拒绝路径穿越或未规范化路径", reason_code="MAGICMIND_PATH_REJECTED")
    return parts


def _inside_without_symlinks(root: Path, parts: tuple[str, ...], *, must_exist: bool = False) -> Path:
    root = root.resolve()
    current = root
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise RunnerRejected("受控 runner 拒绝符号链接路径", reason_code="MAGICMIND_SYMLINK_REJECTED")
    try:
        resolved = current.resolve(strict=must_exist)
        resolved.relative_to(root)
    except (OSError, ValueError) as error:
        raise RunnerRejected("受控 runner 拒绝越界任务路径", reason_code="MAGICMIND_PATH_REJECTED") from error
    return resolved


def _validated_allowed_uids(allowed_uids) -> set[int]:
    if not isinstance(allowed_uids, (set, frozenset, tuple, list)) or not allowed_uids:
        raise RunnerRejected("受控 runner 未配置非空的调用方 UID 白名单", reason_code="MAGICMIND_CALLER_REJECTED")
    normalized = set()
    for value in allowed_uids:
        if type(value) is not int or value < 0:
            raise RunnerRejected("受控 runner 调用方 UID 白名单格式无效", reason_code="MAGICMIND_CALLER_REJECTED")
        normalized.add(value)
    return normalized


def _authorized_caller(caller_uid, allowed_uids) -> set[int]:
    allowed = _validated_allowed_uids(allowed_uids)
    if type(caller_uid) is not int or caller_uid < 0:
        raise RunnerRejected("受控 runner 无法取得可信的 Unix Socket 调用方 UID", reason_code="MAGICMIND_CALLER_REJECTED")
    if caller_uid not in allowed:
        raise RunnerRejected("调用方 UID 未获受控 runner 授权", reason_code="MAGICMIND_CALLER_REJECTED")
    return allowed


def _read_regular_json(path: Path, *, max_bytes: int = 131_072):
    if path.is_symlink() or not path.is_file():
        raise RunnerRejected("受控 runner 缺少可读的权威执行记录", reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED")
    try:
        if path.stat().st_size <= 0 or path.stat().st_size > max_bytes:
            raise RunnerRejected("受控 runner 权威执行记录大小无效", reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED")
        raw = path.read_text(encoding="utf-8")
        value = json.loads(raw)
    except RunnerRejected:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise RunnerRejected("受控 runner 权威执行记录不可读", reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED") from error
    if not isinstance(value, dict):
        raise RunnerRejected("受控 runner 权威执行记录格式无效", reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED")
    return value


def _authorize_task_execution(profile: dict, *, project_id: str, job_id: str, task_id: str,
                              attempt: int, work_root: Path, work_dir: Path, job_dir: Path) -> dict:
    job_file = job_dir / "job.json"
    job = _read_regular_json(job_file)
    job_target = str(job.get("target") or "").strip().lower()
    if (str(job.get("project_id") or "") != project_id
            or str(job.get("id") or "") != job_id
            or (job_target and job_target != "cambricon")):
        raise RunnerRejected("受控 runner 转换 job 回执的项目、任务或目标不匹配",
                             reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED")
    has_task_id = job.get("task_id") not in (None, "")
    if has_task_id and str(job.get("task_id")) != task_id:
        raise RunnerRejected("受控 runner job 回执的任务 ID 与请求不一致",
                             reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED")
    has_attempt = False
    for key in ("attempt", "execution_attempt"):
        if key in job and job.get(key) is not None:
            if type(job.get(key)) is not int or int(job.get(key)) != attempt:
                raise RunnerRejected("受控 runner job 回执的尝试序号与请求不一致",
                                     reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED")
            has_attempt = True
    status = str(job.get("status") or "").strip().lower()
    if status in _TERMINAL_JOB_STATUSES:
        raise RunnerRejected("受控 runner 拒绝已终态转换 job 的执行授权",
                             reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED")
    try:
        artifacts_root = _inside_without_symlinks(
            work_root, TASK_ARTIFACTS_RELATIVE, must_exist=False,
        )
        version_dir = _inside_without_symlinks(
            artifacts_root, (task_id, "execution-inputs", "v1"), must_exist=False,
        )
        anchor_path = _inside_without_symlinks(
            artifacts_root,
            (task_id, "execution-inputs", "v1", f"attempt-{attempt}.json"),
            must_exist=False,
        )
    except RunnerRejected as error:
        raise RunnerRejected("受控 runner 执行授权路径包含符号链接或越界",
                             reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED") from error
    # The current trusted Worker entry publishes the immutable attempt anchor.
    # A complete legacy job.json remains usable only when no attempt-proof
    # directory exists; otherwise the exact current attempt must be present.
    if (has_task_id and has_attempt) and not version_dir.exists() and not version_dir.is_symlink():
        return {}
    if not anchor_path.exists() or not version_dir.exists():
        raise RunnerRejected("受控 runner 缺少当前任务与尝试的权威执行授权记录",
                             reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED")
    if not version_dir.is_dir() or version_dir.is_symlink():
        raise RunnerRejected("受控 runner 执行授权目录不可用",
                             reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED")
    attempts = []
    try:
        for child in version_dir.iterdir():
            if child.is_symlink():
                raise RunnerRejected("受控 runner 执行授权目录包含符号链接",
                                     reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED")
            match = _ATTEMPT_FILE.fullmatch(child.name)
            if match:
                if not child.is_file():
                    raise RunnerRejected("受控 runner 执行授权记录不是普通文件",
                                         reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED")
                attempts.append(int(match.group(1)))
    except OSError as error:
        raise RunnerRejected("受控 runner 执行授权目录不可读",
                             reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED") from error
    if not attempts or max(attempts) != attempt:
        raise RunnerRejected("受控 runner 拒绝过期或尚未授权的转换尝试",
                             reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED")
    anchor = _read_regular_json(anchor_path, max_bytes=65_536)
    required = {
        "schema": EXECUTION_AUTHORIZATION_SCHEMA,
        "task_id": task_id,
        "project_id": project_id,
        "job_id": job_id,
        "attempt": attempt,
        "target": "cambricon",
        "task_kind": "MODEL_CONVERSION",
    }
    for key, expected in required.items():
        if anchor.get(key) != expected:
            raise RunnerRejected("受控 runner 执行授权记录与请求或任务身份不一致",
                                 reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED")
    if type(anchor.get("attempt")) is not int:
        raise RunnerRejected("受控 runner 执行授权尝试字段无效",
                             reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED")
    try:
        anchor_work_dir = Path(str(anchor.get("work_dir") or "")).resolve()
        anchor_job_dir = Path(str(anchor.get("job_dir") or "")).resolve()
        anchor_work_dir.relative_to(work_root.resolve())
        anchor_job_dir.relative_to(work_root.resolve())
    except (OSError, ValueError) as error:
        raise RunnerRejected("受控 runner 执行授权工作目录无效或越界",
                             reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED") from error
    if anchor_work_dir != work_dir.resolve() or anchor_job_dir != job_dir.resolve():
        raise RunnerRejected("受控 runner 执行授权工作目录与请求路径不一致",
                             reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED")
    return anchor


def validate_request(request: dict, profile: dict, *, caller_uid: int | None = None,
                     allowed_uids: set[int] | None = None) -> dict:
    _authorized_caller(caller_uid, allowed_uids)
    if not isinstance(request, dict) or request.get("schema") != RUNNER_REQUEST_SCHEMA:
        raise RunnerRejected("受控 runner 请求格式无效")
    action = request.get("action")
    if action not in {"probe", "build", "inspect"}:
        raise RunnerRejected("受控 runner 只接受 probe/build/inspect 固定动作")
    if not _SAFE_TOKEN.fullmatch(str(request.get("request_id") or "")):
        raise RunnerRejected("受控 runner 请求 ID 无效")
    if request.get("profile_id") != profile["id"]:
        raise RunnerRejected("受控 runner 请求的 profile 未登记", reason_code="MAGICMIND_PROFILE_INVALID")
    timeout = request.get("timeout_seconds")
    if type(timeout) is not int or timeout < 1 or timeout > int(profile["limits"]["timeout_seconds"]):
        raise RunnerRejected("受控 runner 请求超时不在允许范围内")
    project_id = str(request.get("project_id") or "")
    job_id = str(request.get("job_id") or "")
    task_id = str(request.get("task_id") or "")
    attempt = request.get("attempt")
    if action == "probe":
        if any(key in request for key in ("input_rel", "output_rel", "input_path", "output_path")):
            raise RunnerRejected("probe 动作不允许携带任务路径", reason_code="MAGICMIND_PATH_REJECTED")
        if type(attempt) is not int or attempt < 0:
            raise RunnerRejected("probe 请求 attempt 字段无效")
        if any(value and not _SAFE_ID.fullmatch(value) for value in (project_id, job_id, task_id)):
            raise RunnerRejected("probe 请求任务身份格式无效")
        return {"action": action, "timeout": timeout, "project_id": project_id, "job_id": job_id,
                "task_id": task_id, "attempt": attempt, "caller_uid": caller_uid}
    if (not _SAFE_ID.fullmatch(project_id) or not _SAFE_ID.fullmatch(job_id)
            or not _SAFE_ID.fullmatch(task_id) or type(attempt) is not int or attempt < 1):
        raise RunnerRejected("build/inspect 需要有效项目、任务和 attempt 身份")
    input_rel = request.get("input_rel")
    input_parts = _safe_relative(input_rel)
    required_prefix = ("projects", project_id, "deployment", "jobs", job_id, "work")
    if input_parts[:6] != required_prefix:
        raise RunnerRejected("受控 runner 输入路径不在授权任务工作目录内",
                             reason_code="MAGICMIND_PATH_REJECTED")
    if input_parts[-1] != _INPUT_NAMES[action]:
        raise RunnerRejected("受控 runner 输入文件名不在白名单内", reason_code="MAGICMIND_PATH_REJECTED")
    work_root = Path(profile["work_root"]).resolve()
    try:
        work_dir = _inside_without_symlinks(work_root, required_prefix, must_exist=True)
    except RunnerRejected as error:
        raise RunnerRejected("受控 runner 授权任务工作目录缺失或包含符号链接",
                             reason_code="MAGICMIND_PATH_REJECTED") from error
    if not work_dir.is_dir():
        raise RunnerRejected("受控 runner 授权任务工作目录不可用", reason_code="MAGICMIND_PATH_REJECTED")
    job_dir = work_dir.parent
    _authorize_task_execution(
        profile, project_id=project_id, job_id=job_id, task_id=task_id,
        attempt=attempt, work_root=work_root, work_dir=work_dir, job_dir=job_dir,
    )
    input_path = _inside_without_symlinks(work_root, input_parts, must_exist=True)
    if not input_path.is_file() or input_path.stat().st_size <= 0:
        raise RunnerRejected("受控 runner 输入文件缺失或为空", reason_code="MAGICMIND_PATH_REJECTED")
    result = {
        "action": action, "timeout": timeout, "project_id": project_id, "job_id": job_id,
        "task_id": task_id, "attempt": attempt, "input_rel": input_rel,
        "input_path": input_path, "work_root": work_root, "caller_uid": caller_uid,
    }
    if action == "build":
        output_rel = request.get("output_rel")
        output_parts = _safe_relative(output_rel)
        if (output_parts[:6] != required_prefix
                or output_parts[6:8] != (".magicmind-runner", request["request_id"])
                or output_parts[-1] != _OUTPUT_NAME
                or len(output_parts) != 9):
            raise RunnerRejected("受控 runner 输出目录不在本次请求的独立授权目录内",
                                 reason_code="MAGICMIND_PATH_REJECTED")
        output_path = _inside_without_symlinks(work_root, output_parts, must_exist=False)
        if output_path.exists() or output_path.is_symlink():
            raise RunnerRejected("受控 runner 输出文件已存在，拒绝覆盖", reason_code="MAGICMIND_PATH_REJECTED")
        result.update(output_rel=output_rel, output_path=output_path)
    return result


def _image_repo(image: str) -> str:
    image = image.split("@", 1)[0]
    head, sep, tail = image.rpartition("/")
    if ":" in tail:
        tail = tail.split(":", 1)[0]
    return f"{head}{sep}{tail}"


def image_reference(profile: dict) -> str:
    return f"{_image_repo(profile['image'])}@{profile['image_digest']}"


def verify_image(profile: dict, *, docker_binary: str = "docker", run_command=None) -> str:
    command = [docker_binary, "image", "inspect", "--format",
               "{{.Id}}|{{json .RepoDigests}}", profile["image"]]
    runner = run_command or (lambda cmd: subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=15, check=False))
    try:
        completed = runner(command)
    except Exception as error:  # noqa: BLE001 - fail closed for image inspection
        raise RunnerRejected("受控 runner 无法核对固定镜像身份",
                             reason_code="MAGICMIND_IMAGE_IDENTITY_MISMATCH") from error
    if getattr(completed, "returncode", 1) != 0:
        raise RunnerRejected("受控 runner 无法访问登记镜像；不会自动拉取或替换",
                             reason_code="MAGICMIND_IMAGE_IDENTITY_MISMATCH")
    text = str(getattr(completed, "stdout", "") or "").strip()
    image_id, _, digests_text = text.partition("|")
    try:
        digests = json.loads(digests_text) if digests_text else []
    except json.JSONDecodeError:
        digests = []
    expected = profile["image_digest"]
    if expected != image_id and not any(str(item).endswith("@" + expected) for item in digests or []):
        raise RunnerRejected("固定镜像实际身份与管理员登记摘要不一致",
                             reason_code="MAGICMIND_IMAGE_IDENTITY_MISMATCH")
    return expected


def build_docker_command(profile: dict, request: dict, validated: dict,
                         *, docker_binary: str = "docker") -> list[str]:
    limits = profile["limits"]
    action = validated["action"]
    name = "magicmind-" + request["request_id"]
    command = [
        docker_binary, "run", "--rm", "--name", name,
        "--network", "none", "--read-only",
        "--user", profile["container_user"],
        "--cap-drop=ALL", "--security-opt", "no-new-privileges:true",
        "--pids-limit", str(limits["pids"]),
        "--memory", f"{limits['memory_mb']}m",
        "--cpus", str(limits["cpu"]),
        "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m",
        "--label", f"magicmind.profile={profile['id']}",
        "--label", f"magicmind.request={request['request_id']}",
        "--label", f"magicmind.project={validated['project_id']}",
        "--label", f"magicmind.job={validated['job_id']}",
        "--label", f"magicmind.attempt={validated['attempt']}",
        "--mount", f"type=bind,src={profile['entry_script']},dst=/opt/magicmind/entry.py,readonly",
        "-e", "MC_MAGICMIND_CONTAINER_MODE=1",
        "--workdir", "/work",
    ]
    if action in {"build", "inspect"}:
        input_path = validated["input_path"]
        command.extend([
            "--mount",
            f"type=bind,src={input_path},dst=/work/input/{input_path.name},readonly",
        ])
    if action == "build":
        output_path = validated["output_path"]
        output_dir = output_path.parent
        output_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(output_dir, 0o700)
        command.extend([
            "--mount", f"type=bind,src={output_dir},dst=/work/output",
        ])
    command.extend([
        image_reference(profile),
        profile["container_python"], "-I", "/opt/magicmind/entry.py", action,
    ])
    if action == "build":
        command.extend([f"/work/input/{validated['input_path'].name}",
                        f"/work/output/{validated['output_path'].name}"])
    elif action == "inspect":
        command.append(f"/work/input/{validated['input_path'].name}")
    return command


def _file_record(path: Path, work_root: Path) -> dict:
    resolved = path.resolve()
    if path.is_symlink() or not resolved.is_file() or resolved.stat().st_size <= 0:
        raise RunnerRejected("受控 runner 产物缺失或为空", reason_code="MAGICMIND_OUTPUT_REJECTED")
    digest = hashlib.sha256()
    with resolved.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return {
        "name": resolved.name,
        "rel": resolved.relative_to(work_root.resolve()).as_posix(),
        "sha256": digest.hexdigest(),
        "size_bytes": resolved.stat().st_size,
    }


def _audit(path: str | os.PathLike | None, event: dict) -> None:
    if not path:
        return
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as stream:
        stream.write(canonical_json(event) + "\n")


def _default_executor(command: list[str], timeout: int, cancel_event) -> tuple[int, str, str]:
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True, encoding="utf-8", errors="replace",
                               start_new_session=(os.name != "nt"))
    deadline = time.monotonic() + timeout
    try:
        while process.poll() is None:
            if cancel_event is not None and cancel_event.is_set():
                _terminate(process, command)
                raise TimeoutError("cancelled")
            if time.monotonic() >= deadline:
                _terminate(process, command)
                raise TimeoutError("timeout")
            time.sleep(0.1)
        stdout, stderr = process.communicate(timeout=5)
        return int(process.returncode or 0), stdout, stderr
    finally:
        if process.poll() is None:
            _terminate(process, command)


def _terminate(process, command: list[str]) -> None:
    try:
        if os.name != "nt":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
    except OSError:
        pass
    # Best-effort container cleanup by the fixed container name; never an
    # arbitrary user-provided name because it came from our request ID.
    if "--name" in command:
        name = command[command.index("--name") + 1]
        if name.startswith("magicmind-"):
            try:
                subprocess.run([command[0], "rm", "-f", name], capture_output=True, timeout=15)
            except Exception:  # noqa: BLE001 - cleanup must not hide the timeout/cancel status
                pass


def execute_request(request: dict, profile: dict, *, caller_uid: int | None = None,
                    allowed_uids: set[int] | None = None, docker_binary: str = "docker",
                    run_command=None, executor=None, cancel_event=None,
                    audit_log: str | None = None, skip_image_verify: bool = False) -> dict:
    started = time.time()
    response = {
        "schema": RUNNER_RESPONSE_SCHEMA, "protocol": RUNNER_PROTOCOL,
        "request_id": str(request.get("request_id") or ""),
        "action": str(request.get("action") or ""),
    }
    audit_event = {"time": started, "request_id": response["request_id"],
                   "action": response["action"], "profile_id": profile["id"],
                   "image_digest": profile["image_digest"],
                   "project_id": str(request.get("project_id") or ""),
                   "job_id": str(request.get("job_id") or ""),
                   "task_id": str(request.get("task_id") or ""),
                   "attempt": request.get("attempt")}
    try:
        validated = validate_request(request, profile, caller_uid=caller_uid, allowed_uids=allowed_uids)
        if not skip_image_verify:
            verified_digest = verify_image(profile, docker_binary=docker_binary, run_command=run_command)
        else:
            verified_digest = profile["image_digest"]
        command = build_docker_command(profile, request, validated, docker_binary=docker_binary)
        run_fn = executor or _default_executor
        try:
            returncode, stdout, stderr = run_fn(command, validated["timeout"], cancel_event)
        except TimeoutError as error:
            cancelled = cancel_event is not None and cancel_event.is_set()
            status = "CANCELLED" if cancelled else "TIMED_OUT"
            audit_event.update(status=status, error=status.lower(), duration_ms=int((time.time() - started) * 1000))
            _audit(audit_log, audit_event)
            response.update(status=status, error=status.lower(),
                            reason_code="MAGICMIND_RUNNER_CANCELLED" if cancelled else "MAGICMIND_RUNNER_TIMEOUT",
                            observed={"observed_image_digest": verified_digest})
            return response
        if cancel_event is not None and cancel_event.is_set():
            audit_event.update(status="CANCELLED", duration_ms=int((time.time() - started) * 1000))
            _audit(audit_log, audit_event)
            response.update(status="CANCELLED", error="cancelled",
                            reason_code="MAGICMIND_RUNNER_CANCELLED",
                            observed={"observed_image_digest": verified_digest})
            return response
        if returncode != 0:
            audit_event.update(status="FAILED", returncode=returncode,
                               duration_ms=int((time.time() - started) * 1000))
            _audit(audit_log, audit_event)
            response.update(status="FAILED", returncode=returncode,
                            error=(stderr or stdout or "MagicMind container failed")[-2000:],
                            reason_code="MAGICMIND_CONTAINER_FAILED",
                            observed={"observed_image_digest": verified_digest})
            return response
        receipt = parse_receipt(stdout, profile=profile, require_container=True)
        observed = {
            "observed_image_digest": verified_digest,
            "python_version": receipt.get("python_version"),
            "version": receipt.get("version"),
            "fingerprint": receipt.get("fingerprint"),
        }
        output = None
        if validated["action"] == "build":
            output = _file_record(validated["output_path"], validated["work_root"])
        response.update(status="OK", returncode=0, stdout=stdout, stderr=stderr or "",
                        receipt=receipt, observed=observed, output=output)
        audit_event.update(status="OK", returncode=0, duration_ms=int((time.time() - started) * 1000),
                           output_sha256=(output or {}).get("sha256", ""))
    except (RunnerRejected, CambriconContainerError) as error:
        response.update(status="REJECTED", reason_code=getattr(error, "reason_code", "MAGICMIND_ACTION_REJECTED"),
                        error=str(error))
        audit_event.update(status="REJECTED", error=str(error))
    except Exception as error:  # noqa: BLE001 - explicit failure response, never success
        response.update(status="FAILED", reason_code="MAGICMIND_CONTAINER_UNAVAILABLE",
                        error=str(error)[-500:])
        audit_event.update(status="FAILED", error=str(error)[:500])
    finally:
        _audit(audit_log, audit_event)
    return response


def _peer_uid(conn) -> int | None:
    if not hasattr(socket, "SO_PEERCRED"):
        return None
    try:
        creds = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        pid, uid, gid = struct.unpack("3i", creds)
        if type(uid) is not int or uid < 0 or pid <= 0 or gid < 0:
            return None
        return uid
    except (OSError, ValueError, struct.error):
        return None


def serve_unix_socket(socket_path: str, profile: dict, *, allowed_uids: set[int] | None = None,
                      docker_binary: str = "docker", audit_log: str | None = None,
                      ready_event=None, stop_event=None, executor=None) -> None:
    allowed = _validated_allowed_uids(allowed_uids)
    if not hasattr(socket, "AF_UNIX"):
        raise RuntimeError("当前平台不支持 Unix Domain Socket")
    path = Path(socket_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(path))
    os.chmod(path, 0o660)
    server.listen(8)
    server.settimeout(0.2)
    if ready_event is not None:
        ready_event.set()
    try:
        while not (stop_event is not None and stop_event.is_set()):
            try:
                conn, _ = server.accept()
            except socket.timeout:
                continue
            try:
                conn.settimeout(2)
                raw = b""
                while b"\n" not in raw and len(raw) < 65_536:
                    chunk = conn.recv(65_536)
                    if not chunk:
                        break
                    raw += chunk
                request = json.loads(raw.split(b"\n", 1)[0].decode("utf-8", "replace"))
                cancel = threading.Event()
                result_box = {}
                peer_uid = _peer_uid(conn)
                def run():
                    result_box["response"] = execute_request(
                        request, profile, caller_uid=peer_uid,
                        allowed_uids=allowed, docker_binary=docker_binary,
                        audit_log=audit_log, executor=executor, cancel_event=cancel,
                    )
                worker = threading.Thread(target=run, daemon=True)
                worker.start()
                # A closed client socket cancels the running request.
                while worker.is_alive():
                    try:
                        readable, _, _ = select.select([conn], [], [], 0.2)
                        if readable:
                            data = conn.recv(1, socket.MSG_PEEK)
                            if not data:
                                cancel.set()
                    except OSError:
                        cancel.set()
                worker.join(timeout=1)
                response = result_box.get("response") or {
                    "schema": RUNNER_RESPONSE_SCHEMA, "status": "FAILED",
                    "request_id": str(request.get("request_id") or ""),
                    "action": str(request.get("action") or ""),
                    "reason_code": "MAGICMIND_CONTAINER_UNAVAILABLE",
                    "error": "runner did not produce a response",
                }
                conn.sendall((canonical_json(response) + "\n").encode("utf-8"))
            except Exception as error:  # noqa: BLE001 - malformed connection rejected
                try:
                    conn.sendall((canonical_json({
                        "schema": RUNNER_RESPONSE_SCHEMA, "status": "REJECTED",
                        "request_id": "", "action": "",
                        "reason_code": "MAGICMIND_ACTION_REJECTED",
                        "error": str(error)[:300],
                    }) + "\n").encode("utf-8"))
                except OSError:
                    pass
            finally:
                conn.close()
    finally:
        server.close()
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


def build_parser():
    import argparse
    parser = argparse.ArgumentParser(description="MagicMind controlled container runner")
    parser.add_argument("--profile", default=os.environ.get("MC_MAGICMIND_CONTAINER_PROFILE", ""))
    parser.add_argument("--allowed-uid", type=int, action="append", default=None,
                        help="Required non-empty allowlist of Unix Socket caller UIDs (repeatable).")
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.allowed_uid:
        parser.error("受控 runner 必须通过 --allowed-uid 配置明确的非空调用方 UID 白名单")
    if any(type(uid) is not int or uid < 0 for uid in args.allowed_uid):
        parser.error("受控 runner 的 --allowed-uid 白名单包含无效 UID")
    allowed = set(args.allowed_uid)
    profile_value = load_profile(args.profile)
    serve_unix_socket(profile_value["runner_socket"], profile_value, allowed_uids=allowed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
