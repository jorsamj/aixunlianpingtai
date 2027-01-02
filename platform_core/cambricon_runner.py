"""Minimal privileged control-plane runner for MagicMind fixed-image execution.

This module is a reference implementation.  It is intended to run as a
dedicated administrator-owned service that alone holds container-runtime
access.  Platform Web/Worker processes only speak the restricted Unix socket
protocol and never receive Docker privileges, arbitrary mounts or secrets.
"""

from __future__ import annotations

import collections
import hashlib
import json
import os
import re
import select
import signal
import socket
import stat
import struct
import subprocess
import threading
import time
from pathlib import Path

from platform_core.cambricon_container import (
    ARCH, BOARD, EXECUTION_AUTHORIZATION_SCHEMA, PRECISION, PROBE_TIMEOUT_SECONDS, PROFILE,
    RUNNER_PROTOCOL, RUNNER_REQUEST_SCHEMA, RUNNER_RESPONSE_SCHEMA, SDK_VERSION,
    TASK_ARTIFACTS_RELATIVE, MAGICMIND_OUTPUT_NAME, MAGICMIND_LEGACY_INSPECT_NAMES,
    CambriconContainerError, canonical_json, load_profile, parse_receipt,
)

_SAFE_ID = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
_SAFE_TOKEN = re.compile(r"^[A-Za-z0-9_-]{8,120}$")
_ATTEMPT_FILE = re.compile(r"^attempt-([1-9][0-9]*)\.json$")
_INPUT_NAMES = {"build": "magicmind-input.onnx", "inspect": MAGICMIND_OUTPUT_NAME}
_INSPECT_NAMES = frozenset({MAGICMIND_OUTPUT_NAME}) | MAGICMIND_LEGACY_INSPECT_NAMES
_OUTPUT_NAME = MAGICMIND_OUTPUT_NAME
_TERMINAL_JOB_STATUSES = frozenset({
    "done", "failed", "stopped", "cancelled", "blocked_by_hardware", "blocked_by_environment",
})
_TAG_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_MAX_CAPTURE_CHARS = 1_048_576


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


def _inside_without_symlinks(root: Path, parts: tuple[str, ...], *, must_exist: bool = False,
                             stage: str = "任务路径") -> Path:
    root = root.resolve()
    current = root
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise RunnerRejected("受控 runner 拒绝符号链接路径", reason_code="MAGICMIND_SYMLINK_REJECTED")
    try:
        resolved = current.resolve(strict=must_exist)
        resolved.relative_to(root)
    except PermissionError as error:
        raise RunnerRejected(
            f"受控 runner 无法穿越或读取{stage}（权限不足）：{error}",
            reason_code="MAGICMIND_PATH_REJECTED") from error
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


def _read_regular_json(path: Path, *, max_bytes: int = 131_072, label: str = "权威执行记录"):
    try:
        if path.is_symlink() or not path.is_file():
            raise RunnerRejected(f"受控 runner 缺少可读的{label}", reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED")
        size = path.stat().st_size
        if size <= 0 or size > max_bytes:
            raise RunnerRejected(f"受控 runner {label}大小无效", reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED")
        raw = path.read_text(encoding="utf-8")
        value = json.loads(raw)
    except RunnerRejected:
        raise
    except PermissionError as error:
        raise RunnerRejected(
            f"受控 runner 无法读取{label}（权限不足）：{error}",
            reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED") from error
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise RunnerRejected(f"受控 runner {label}不可读", reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED") from error
    if not isinstance(value, dict):
        raise RunnerRejected(f"受控 runner {label}格式无效", reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED")
    return value


def _authorize_task_execution(profile: dict, *, project_id: str, job_id: str, task_id: str,
                              attempt: int, work_root: Path, work_dir: Path, job_dir: Path) -> dict:
    job_file = job_dir / "job.json"
    job = _read_regular_json(job_file, label="转换 job 回执 job.json")
    job_target = str(job.get("target") or "").strip().lower()
    if (str(job.get("project_id") or "") != project_id
            or str(job.get("id") or "") != job_id
            or (job_target and job_target != "cambricon")):
        raise RunnerRejected("受控 runner 转换 job 回执的项目、任务或目标不匹配",
                             reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED")
    if job.get("task_id") not in (None, "") and str(job.get("task_id")) != task_id:
        raise RunnerRejected("受控 runner job 回执的任务 ID 与请求不一致",
                             reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED")
    for key in ("attempt", "execution_attempt"):
        if key in job and job.get(key) is not None:
            if type(job.get(key)) is not int or int(job.get(key)) != attempt:
                raise RunnerRejected("受控 runner job 回执的尝试序号与请求不一致",
                                     reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED")
    status = str(job.get("status") or "").strip().lower()
    if status in _TERMINAL_JOB_STATUSES:
        raise RunnerRejected("受控 runner 拒绝已终态转换 job 的执行授权",
                             reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED")
    try:
        artifacts_root = _inside_without_symlinks(
            work_root, TASK_ARTIFACTS_RELATIVE, must_exist=False,
            stage="执行授权根目录 task_runtime/artifacts",
        )
        version_dir = _inside_without_symlinks(
            artifacts_root, (task_id, "execution-inputs", "v1"), must_exist=False,
            stage="当前任务执行授权目录",
        )
        anchor_path = _inside_without_symlinks(
            artifacts_root,
            (task_id, "execution-inputs", "v1", f"attempt-{attempt}.json"),
            must_exist=False,
            stage="当前尝试的权威执行锚点",
        )
    except RunnerRejected as error:
        if error.reason_code == "MAGICMIND_PATH_REJECTED" and "权限不足" in str(error):
            raise RunnerRejected(
                f"受控 runner 无法读取 job 回执或 attempt 证明：{error}",
                reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED") from error
        raise RunnerRejected("受控 runner 执行授权路径包含符号链接或越界",
                             reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED") from error
    try:
        anchor_exists = anchor_path.exists()
        version_exists = version_dir.exists()
    except PermissionError as error:
        raise RunnerRejected(
            f"受控 runner 无法读取 job 回执或 attempt 证明（权限不足）：{error}",
            reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED") from error
    if not anchor_exists or not version_exists:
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
    anchor = _read_regular_json(anchor_path, max_bytes=65_536, label="当前尝试的权威执行锚点 attempt 文件")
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
    protocol = request.get("protocol")
    if protocol is not None and protocol != RUNNER_PROTOCOL:
        raise RunnerRejected(
            "受控 runner 请求协议版本不兼容",
            reason_code="MAGICMIND_RUNNER_UPGRADE_REQUIRED",
        )
    # Only the bounded capability ``probe`` uses timeout_seconds. Conversion
    # build/inspect ignore legacy timeout_seconds as an execution deadline.
    legacy_timeout = request.get("timeout_seconds")
    if legacy_timeout is not None and (type(legacy_timeout) is not int or legacy_timeout < 1):
        raise RunnerRejected("受控 runner 旧超时字段格式无效")
    probe_timeout = None
    if action == "probe":
        probe_timeout = (min(legacy_timeout, PROBE_TIMEOUT_SECONDS)
                         if legacy_timeout is not None else PROBE_TIMEOUT_SECONDS)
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
        return {"action": action, "timeout": probe_timeout, "project_id": project_id, "job_id": job_id,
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
    allowed_input_names = _INSPECT_NAMES if action == "inspect" else {_INPUT_NAMES[action]}
    if input_parts[-1] not in allowed_input_names:
        raise RunnerRejected("受控 runner 输入文件名不在白名单内", reason_code="MAGICMIND_PATH_REJECTED")
    work_root = Path(profile["work_root"]).resolve()
    try:
        work_dir = _inside_without_symlinks(work_root, required_prefix, must_exist=True,
                                            stage="任务工作目录路径")
    except RunnerRejected as error:
        if "权限不足" in str(error):
            raise RunnerRejected(f"受控 runner 无法穿越任务工作目录路径：{error}",
                                 reason_code="MAGICMIND_PATH_REJECTED") from error
        raise RunnerRejected("受控 runner 授权任务工作目录缺失或包含符号链接",
                             reason_code="MAGICMIND_PATH_REJECTED") from error
    if not work_dir.is_dir():
        raise RunnerRejected("受控 runner 授权任务工作目录不可用", reason_code="MAGICMIND_PATH_REJECTED")
    job_dir = work_dir.parent
    _authorize_task_execution(
        profile, project_id=project_id, job_id=job_id, task_id=task_id,
        attempt=attempt, work_root=work_root, work_dir=work_dir, job_dir=job_dir,
    )
    try:
        input_path = _inside_without_symlinks(work_root, input_parts, must_exist=True,
                                              stage="任务输入 ONNX 文件路径")
        input_stat = input_path.stat()
    except PermissionError as error:
        raise RunnerRejected(
            f"受控 runner 无法读取任务输入 ONNX 文件（权限不足）：{error}",
            reason_code="MAGICMIND_PATH_REJECTED") from error
    except OSError as error:
        raise RunnerRejected("受控 runner 输入文件缺失或为空", reason_code="MAGICMIND_PATH_REJECTED") from error
    if not input_path.is_file() or input_stat.st_size <= 0:
        raise RunnerRejected("受控 runner 输入文件缺失或为空", reason_code="MAGICMIND_PATH_REJECTED")
    result = {
        "action": action, "timeout": None, "project_id": project_id, "job_id": job_id,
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


class ResolvedImageReference(str):
    """Registered digest string carrying the daemon-resolved execution identity."""

    def __new__(cls, registered_digest, *, image_id, execution_reference, repo_digests, repo_tags):
        value = str.__new__(cls, str(registered_digest))
        value.image_id = image_id
        value.execution_reference = execution_reference
        value.repo_digests = tuple(repo_digests)
        value.repo_tags = tuple(repo_tags)
        return value


def _docker_prefix(profile: dict) -> list[str]:
    return [profile["docker_binary"], "--host", f"unix://{profile['docker_socket']}"]


def _docker_env() -> dict:
    # Never inherit DOCKER_HOST, DOCKER_CONTEXT, TLS or configuration settings.
    return {key: value for key, value in os.environ.items()
            if not key.upper().startswith("DOCKER_")}


def _docker_command_runner(run_command=None):
    if run_command is not None:
        return run_command
    return lambda command: subprocess.run(
        command, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=15, check=False, env=_docker_env(),
    )


def image_reference(profile: dict, resolved_image_id: str | None = None) -> str:
    # Never compose repository@ImageID.  The resolved full local Image ID is the
    # execution identity; profile["image"] is only a lookup clue.
    return resolved_image_id or profile["image_digest"]


def resolve_image(profile: dict, *, run_command=None) -> ResolvedImageReference:
    command = [*_docker_prefix(profile), "image", "inspect", "--format",
               "{{.Id}}|{{json .RepoDigests}}|{{json .RepoTags}}", profile["image"]]
    runner = _docker_command_runner(run_command)
    try:
        completed = runner(command)
    except Exception as error:  # noqa: BLE001 - fail closed for image inspection
        raise RunnerRejected("受控 runner 无法核对固定镜像身份",
                             reason_code="MAGICMIND_IMAGE_IDENTITY_MISMATCH") from error
    if getattr(completed, "returncode", 1) != 0:
        raise RunnerRejected("受控 runner 无法访问登记镜像；不会自动拉取或替换",
                             reason_code="MAGICMIND_IMAGE_IDENTITY_MISMATCH")
    text = str(getattr(completed, "stdout", "") or "").strip()
    parts = text.split("|", 2)
    image_id = parts[0].strip() if parts else ""
    try:
        digests = json.loads(parts[1]) if len(parts) >= 2 and parts[1] else []
        tags = json.loads(parts[2]) if len(parts) >= 3 and parts[2] else []
    except json.JSONDecodeError as error:
        raise RunnerRejected("固定镜像身份回执格式无效",
                             reason_code="MAGICMIND_IMAGE_IDENTITY_MISMATCH") from error
    if (not _TAG_RE.fullmatch(image_id)
            or not isinstance(digests, list) or any(not isinstance(item, str) for item in digests)
            or not isinstance(tags, list) or any(not isinstance(item, str) for item in tags)):
        raise RunnerRejected("固定镜像回执缺少有效本地 Image ID 或 RepoDigest 列表",
                             reason_code="MAGICMIND_IMAGE_IDENTITY_MISMATCH")
    expected = profile["image_digest"]
    repo_digest_matches = [item for item in digests
                           if "@" in item and not item.startswith("@") and item.endswith("@" + expected)]
    # A local tag/ID lookup resolves to one local Image ID.  A registered
    # RepoDigest is accepted only after this same daemon proves the inspected
    # image owns that digest; execution then uses the resolved full Image ID.
    if expected != image_id and not repo_digest_matches:
        raise RunnerRejected("固定镜像实际身份与管理员登记摘要不一致",
                             reason_code="MAGICMIND_IMAGE_IDENTITY_MISMATCH")
    return ResolvedImageReference(
        expected, image_id=image_id, execution_reference=image_id,
        repo_digests=digests, repo_tags=tags,
    )


def verify_image(profile: dict, *, docker_binary: str | None = None, run_command=None) -> ResolvedImageReference:
    # docker_binary is retained for call compatibility but administration
    # profile's docker_binary/docker_socket always own the endpoint.
    del docker_binary
    return resolve_image(profile, run_command=run_command)


def _container_uid_gid(profile: dict) -> tuple[int, int]:
    try:
        uid_text, gid_text = str(profile["container_user"]).split(":", 1)
        uid, gid = int(uid_text), int(gid_text)
    except (KeyError, ValueError) as error:
        raise RunnerRejected("受控 runner 容器用户配置无效", reason_code="MAGICMIND_PROFILE_INVALID") from error
    if uid <= 0 or gid <= 0 or gid != int(profile.get("runner_socket_gid", gid)):
        raise RunnerRejected("受控 runner 容器用户 UID/GID 映射无效",
                             reason_code="MAGICMIND_PROFILE_INVALID")
    return uid, gid


def _posix_output_permissions_enforced() -> bool:
    return os.name == "posix"


def _stat_identity(path: Path):
    return path.stat()


def _apply_output_directory_policy(directory: Path, profile: dict) -> None:
    """Apply an explicit, auditable UID/GID mapping to a request-owned directory.

    The output directory is writable by the mapped container UID (which is the
    runner service account UID) and the shared receiver/caller GID only; there
    is no group/world-writable 0777 fallback.  The Worker needs group write on
    the per-request directory only to rename/remove the received artifact.
    """
    uid, gid = _container_uid_gid(profile)
    if _posix_output_permissions_enforced():
        effective_uid = os.geteuid()
        if effective_uid not in {0, uid}:
            raise RunnerRejected(
                f"受控 runner 服务 UID {effective_uid} 与 profile 输出映射 UID {uid} 不一致",
                reason_code="MAGICMIND_OUTPUT_PERMISSION_REJECTED",
            )
        try:
            os.chown(directory, uid, gid)
            os.chmod(directory, 0o770)
        except OSError as error:
            raise RunnerRejected(
                f"受控 runner 无法建立输出目录 UID/GID 映射 {uid}:{gid}：{error}",
                reason_code="MAGICMIND_OUTPUT_PERMISSION_REJECTED",
            ) from error
        info = _stat_identity(directory)
        mode = stat.S_IMODE(info.st_mode)
        if info.st_uid != uid or info.st_gid != gid or mode != 0o770:
            raise RunnerRejected(
                f"受控 runner 输出目录权限核验失败：实际 {info.st_uid}:{info.st_gid} {mode:04o}",
                reason_code="MAGICMIND_OUTPUT_PERMISSION_REJECTED",
            )
    else:
        try:
            os.chmod(directory, 0o770)
        except OSError as error:
            raise RunnerRejected(
                f"受控 runner 无法设置输出目录权限：{error}",
                reason_code="MAGICMIND_OUTPUT_PERMISSION_REJECTED",
            ) from error


def _apply_output_root_policy(directory: Path, profile: dict) -> None:
    """Accept either a runner-owned root or the Worker-owned shared handoff root.

    The trusted Worker path creates ``.magicmind-runner`` with the shared
    caller/receiver group and mode 2770 so the runner can create per-request
    directories without making the task work directory group-writable.  The
    runner must never silently chown a Worker-owned root; it only verifies the
    shared group/mode and keeps ownership of each new request directory.
    """
    uid, gid = _container_uid_gid(profile)
    if not _posix_output_permissions_enforced():
        _apply_output_directory_policy(directory, profile)
        return
    effective_uid = os.geteuid()
    if effective_uid not in {0, uid}:
        raise RunnerRejected(
            f"受控 runner 服务 UID {effective_uid} 与 profile 输出映射 UID {uid} 不一致",
            reason_code="MAGICMIND_OUTPUT_PERMISSION_REJECTED",
        )
    info = _stat_identity(directory)
    if info.st_uid == uid:
        _apply_output_directory_policy(directory, profile)
        return
    mode = stat.S_IMODE(info.st_mode)
    groups = {os.getegid(), *os.getgroups()} if hasattr(os, "getgroups") else {os.getegid()}
    if (info.st_gid != gid or (effective_uid != 0 and gid not in groups)
            or mode not in {0o770, 0o2770}):
        raise RunnerRejected(
            f"受控 runner 输出根目录共享授权无效：实际 {info.st_uid}:{info.st_gid} {mode:04o}，"
            f"需要同组 {gid} 的 0770/2770",
            reason_code="MAGICMIND_OUTPUT_PERMISSION_REJECTED",
        )


def _prepare_output_dir(output_dir: Path, profile: dict, validated: dict) -> None:
    work_root = Path(str(validated.get("work_root") or "")).resolve()
    try:
        output_dir.resolve().relative_to(work_root)
    except ValueError as error:
        raise RunnerRejected("受控 runner 输出目录越界", reason_code="MAGICMIND_PATH_REJECTED") from error
    if output_dir.is_symlink():
        raise RunnerRejected("受控 runner 输出目录不能是符号链接", reason_code="MAGICMIND_SYMLINK_REJECTED")
    runner_root = output_dir.parent
    if runner_root.name != ".magicmind-runner":
        raise RunnerRejected("受控 runner 输出目录不在独立请求根下",
                             reason_code="MAGICMIND_PATH_REJECTED")
    if runner_root.is_symlink() or (runner_root.exists() and not runner_root.is_dir()):
        raise RunnerRejected("受控 runner 输出根目录不可用", reason_code="MAGICMIND_PATH_REJECTED")
    if not runner_root.exists():
        try:
            runner_root.mkdir(mode=0o770)
        except OSError as error:
            raise RunnerRejected(
                f"受控 runner 无法在工作目录下建立独立输出根：{error}",
                reason_code="MAGICMIND_OUTPUT_PERMISSION_REJECTED",
            ) from error
        _apply_output_directory_policy(runner_root, profile)
    else:
        _apply_output_root_policy(runner_root, profile)
    try:
        output_dir.mkdir(mode=0o770, exist_ok=False)
    except FileExistsError as error:
        raise RunnerRejected("受控 runner 本轮输出目录已存在，拒绝复用",
                             reason_code="MAGICMIND_PATH_REJECTED") from error
    except OSError as error:
        raise RunnerRejected(
            f"受控 runner 无法建立本轮独立输出目录：{error}",
            reason_code="MAGICMIND_OUTPUT_PERMISSION_REJECTED",
        ) from error
    try:
        _apply_output_directory_policy(output_dir, profile)
    except Exception:
        try:
            output_dir.rmdir()
        except OSError:
            pass
        raise
    if output_dir.is_symlink() or not output_dir.is_dir():
        raise RunnerRejected("受控 runner 输出目录不可用", reason_code="MAGICMIND_PATH_REJECTED")


def _secure_output_file(path: Path, profile: dict) -> None:
    """Verify artifact ownership and grant only group read for handoff."""
    uid, gid = _container_uid_gid(profile)
    if path.is_symlink() or not path.is_file():
        raise RunnerRejected("受控 runner 产物缺失或为符号链接",
                             reason_code="MAGICMIND_OUTPUT_REJECTED")
    if _posix_output_permissions_enforced():
        info = _stat_identity(path)
        if info.st_uid != uid:
            raise RunnerRejected(
                f"受控 runner 产物 UID {info.st_uid} 与容器映射 UID {uid} 不一致",
                reason_code="MAGICMIND_OUTPUT_PERMISSION_REJECTED",
            )
        try:
            if info.st_gid != gid:
                os.chown(path, -1, gid)
            os.chmod(path, 0o640)
        except OSError as error:
            raise RunnerRejected(
                f"受控 runner 无法设置产物收件权限 {uid}:{gid}：{error}",
                reason_code="MAGICMIND_OUTPUT_PERMISSION_REJECTED",
            ) from error
        info = _stat_identity(path)
        if (info.st_uid != uid or info.st_gid != gid
                or stat.S_IMODE(info.st_mode) != 0o640):
            raise RunnerRejected(
                f"受控 runner 产物权限核验失败：实际 {info.st_uid}:{info.st_gid} "
                f"{stat.S_IMODE(info.st_mode):04o}",
                reason_code="MAGICMIND_OUTPUT_PERMISSION_REJECTED",
            )
    else:
        try:
            os.chmod(path, 0o640)
        except OSError as error:
            raise RunnerRejected(
                f"受控 runner 无法设置产物权限：{error}",
                reason_code="MAGICMIND_OUTPUT_PERMISSION_REJECTED",
            ) from error


def build_docker_command(profile: dict, request: dict, validated: dict,
                         *, docker_binary: str | None = None,
                         resolved_image_id: str | None = None) -> list[str]:
    # docker_binary is accepted only for legacy callers; the admin profile is
    # the sole source of the executable and daemon endpoint.
    del docker_binary
    limits = profile["limits"]
    action = validated["action"]
    name = "magicmind-" + request["request_id"]
    command = [
        *_docker_prefix(profile), "run", "--pull=never", "--rm", "--name", name,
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
        _prepare_output_dir(output_dir, profile, validated)
        command.extend([
            "--mount", f"type=bind,src={output_dir},dst=/work/output",
        ])
    command.extend([
        image_reference(profile, resolved_image_id),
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


class _ExecutionTimeout(TimeoutError):
    def __init__(self, message, *, cleanup=None):
        super().__init__(message)
        self.cleanup = cleanup


def _terminate_process(process) -> None:
    try:
        if os.name != "nt":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
    except OSError:
        pass
    try:
        process.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        pass


def _container_not_found(completed) -> bool:
    if getattr(completed, "returncode", 0) == 0:
        return False
    text = f"{getattr(completed, 'stdout', '')}\n{getattr(completed, 'stderr', '')}".lower()
    return ("no such container" in text or "no such object" in text
            or ("container" in text and "not found" in text))


def cleanup_container(profile: dict, request_id: str, *, run_command=None) -> dict:
    """Inspect/remove only the container bound to this request on this daemon.

    Absence of the client process never proves the container stopped.  The
    result is verified by the same admin Docker endpoint; any unreadable or
    ambiguous daemon result is reported as UNKNOWN.
    """
    if not isinstance(request_id, str) or not _SAFE_TOKEN.fullmatch(request_id):
        return {"status": "UNKNOWN", "verified": False, "reason_code": "CLEANUP_REQUEST_INVALID"}
    name = "magicmind-" + request_id
    runner = _docker_command_runner(run_command)
    inspect = [*_docker_prefix(profile), "container", "inspect", "--format",
               "{{json .Config.Labels}}|{{.State.Status}}|{{.State.Running}}", name]

    def run(command):
        try:
            return runner(command)
        except Exception:  # noqa: BLE001 - cleanup failure is reported as unknown
            return None

    first = run(inspect)
    if first is None:
        return {"status": "UNKNOWN", "verified": False, "container": name, "profile_id": profile["id"],
                "reason_code": "CLEANUP_INSPECT_FAILED"}
    if getattr(first, "returncode", 1) != 0:
        if _container_not_found(first):
            return {"status": "ABSENT", "verified": True, "container": name, "profile_id": profile["id"],
                    "reason_code": ""}
        return {"status": "UNKNOWN", "verified": False, "container": name, "profile_id": profile["id"],
                "reason_code": "CLEANUP_INSPECT_FAILED"}
    raw = str(getattr(first, "stdout", "") or "").strip()
    labels_text, _, state_text = raw.partition("|")
    try:
        labels = json.loads(labels_text)
    except json.JSONDecodeError:
        labels = None
    if (not isinstance(labels, dict)
            or labels.get("magicmind.request") != request_id
            or labels.get("magicmind.profile") != profile["id"]):
        return {"status": "IDENTITY_MISMATCH", "verified": False, "container": name,
                "profile_id": profile["id"], "reason_code": "CLEANUP_IDENTITY_MISMATCH"}
    removed = run([*_docker_prefix(profile), "rm", "-f", name])
    if removed is None:
        return {"status": "UNKNOWN", "verified": False, "container": name, "profile_id": profile["id"],
                "reason_code": "CLEANUP_REMOVE_FAILED"}
    if getattr(removed, "returncode", 1) != 0 and not _container_not_found(removed):
        return {"status": "UNKNOWN", "verified": False, "container": name, "profile_id": profile["id"],
                "reason_code": "CLEANUP_REMOVE_FAILED"}
    second = run(inspect)
    if second is None:
        return {"status": "UNKNOWN", "verified": False, "container": name, "profile_id": profile["id"],
                "reason_code": "CLEANUP_VERIFY_FAILED"}
    if getattr(second, "returncode", 1) != 0 and _container_not_found(second):
        return {"status": "VERIFIED_STOPPED", "verified": True, "container": name,
                "profile_id": profile["id"], "observed_state": state_text.strip(), "reason_code": ""}
    return {"status": "UNKNOWN", "verified": False, "container": name, "profile_id": profile["id"],
            "reason_code": "CLEANUP_STILL_PRESENT"}


def _default_executor(command: list[str], timeout, cancel_event, *, profile: dict | None = None,
                      request_id: str | None = None, run_command=None) -> tuple[int, str, str]:
    # Only the bounded capability probe supplies a timeout. Conversion
    # build/inspect pass timeout=None and end only on real completion/failure,
    # cancellation/client disconnect or service stop.
    process = subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace",
        start_new_session=(os.name != "nt"), env=_docker_env(),
    )
    boxes = {"stdout": "", "stderr": ""}

    def drain(name, stream):
        chunks = collections.deque()
        size = 0
        try:
            while True:
                chunk = stream.read(4096)
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
                while size > _MAX_CAPTURE_CHARS and len(chunks) > 1:
                    size -= len(chunks.popleft())
            boxes[name] = "".join(chunks)[-_MAX_CAPTURE_CHARS:]
        except (OSError, ValueError):
            boxes[name] = ""

    readers = [threading.Thread(target=drain, args=(name, stream), daemon=True)
               for name, stream in (("stdout", process.stdout), ("stderr", process.stderr))]
    for reader in readers:
        reader.start()
    cancelled = False
    timed_out = False
    deadline = time.monotonic() + max(0.05, float(timeout)) if timeout is not None else None
    try:
        while process.poll() is None:
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                break
            if deadline is not None and time.monotonic() >= deadline:
                timed_out = True
                break
            time.sleep(0.05)
    finally:
        if cancelled or timed_out or process.poll() is None:
            _terminate_process(process)
        for reader in readers:
            reader.join(timeout=5)
    if cancelled or timed_out:
        cleanup = (cleanup_container(profile, request_id, run_command=run_command)
                   if profile is not None and request_id else
                   {"status": "UNKNOWN", "verified": False, "reason_code": "CLEANUP_CONTEXT_MISSING"})
        raise _ExecutionTimeout("cancelled" if cancelled else "timeout", cleanup=cleanup)
    return int(process.returncode or 0), boxes["stdout"], boxes["stderr"]


def execute_request(request: dict, profile: dict, *, caller_uid: int | None = None,
                    allowed_uids: set[int] | None = None, docker_binary: str | None = None,
                    run_command=None, executor=None, cancel_event=None,
                    audit_log: str | None = None, skip_image_verify: bool = False) -> dict:
    del docker_binary  # retained for call compatibility; profile owns the daemon endpoint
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
            verified = verify_image(profile, run_command=run_command)
            verified_digest = str(verified)
            runtime_image = getattr(verified, "execution_reference", verified_digest)
        else:
            verified_digest = profile["image_digest"]
            runtime_image = verified_digest
        command = build_docker_command(profile, request, validated, resolved_image_id=runtime_image)
        run_fn = executor or (
            lambda cmd, budget, cancel: _default_executor(
                cmd, budget, cancel, profile=profile, request_id=request["request_id"],
                run_command=run_command,
            )
        )
        try:
            returncode, stdout, stderr = run_fn(command, validated["timeout"], cancel_event)
        except TimeoutError as error:
            cancelled = cancel_event is not None and cancel_event.is_set()
            status = "CANCELLED" if cancelled else "TIMED_OUT"
            cleanup = getattr(error, "cleanup", None) or {
                "status": "UNKNOWN", "verified": False,
                "reason_code": "CLEANUP_NOT_VERIFIED",
            }
            audit_event.update(status=status, error=status.lower(), cleanup=cleanup,
                               duration_ms=int((time.time() - started) * 1000))
            _audit(audit_log, audit_event)
            response.update(status=status, error=status.lower(),
                            reason_code="MAGICMIND_RUNNER_CANCELLED" if cancelled else "MAGICMIND_RUNNER_TIMEOUT",
                            observed={"observed_image_digest": verified_digest},
                            cleanup=cleanup, cleanup_verified=bool(cleanup.get("verified")))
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
            _secure_output_file(validated["output_path"], profile)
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
    try:
        uid, gid = _container_uid_gid(profile)
        if _posix_output_permissions_enforced():
            os.chown(path, uid, gid)
        os.chmod(path, 0o660)
        if _posix_output_permissions_enforced():
            info = _stat_identity(path)
            if (info.st_uid != uid or info.st_gid != gid
                    or stat.S_IMODE(info.st_mode) != 0o660):
                raise OSError(
                    f"socket identity {info.st_uid}:{info.st_gid} "
                    f"{stat.S_IMODE(info.st_mode):04o} != {uid}:{gid} 0660"
                )
    except OSError as error:
        server.close()
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        raise RuntimeError(f"受控 runner Socket 无法绑定调用组授权：{error}") from error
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
