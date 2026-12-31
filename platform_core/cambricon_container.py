"""Administrator-owned fixed-image execution profile and Unix-socket runner client.

The business API never accepts these fields from users and never exposes host
paths or container secrets.  Only a root-owned/admin-readable absolute JSON file
referenced by ``MC_MAGICMIND_CONTAINER_PROFILE`` can enable container execution.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import time
import uuid
from pathlib import Path

from .cambricon_artifact import MAGICMIND_OUTPUT_NAME
from .cambricon_runtime import COMPILE_CONTRACT, PROFILE, normalize_mlu370_chip

PROFILE_ENV = "MC_MAGICMIND_CONTAINER_PROFILE"
PROFILE_SCHEMA = "magicmind-container-profile-v1"
RUNNER_REQUEST_SCHEMA = "magicmind-runner-request-v1"
RUNNER_RESPONSE_SCHEMA = "magicmind-runner-response-v1"
RUNNER_PROTOCOL = "magicmind-runner-v2"
LEGACY_RUNNER_PROTOCOLS = frozenset({"magicmind-runner-v1"})
# Bounded capability probe only. Conversion build/inspect stages have no
# wall-clock deadline; old profile timeout_seconds never applies to them.
PROBE_TIMEOUT_SECONDS = 60
EXECUTION_AUTHORIZATION_SCHEMA = "magicmind-execution-authorization-v1"
TASK_ARTIFACTS_RELATIVE = ("task_runtime", "artifacts")
SDK_VERSION = "1.14.2"
BOARD = "mlu370-s4"
ARCH = "mtp_372"
PRECISION = "fp16"
MAGICMIND_LEGACY_INSPECT_NAMES = frozenset({"mlu370-s4-fp16.mm_model", "mlu370-s4-fp16.mm"})

_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_SAFE_ID = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
_SAFE_TOKEN = re.compile(r"^[A-Za-z0-9_-]{8,120}$")
_LIMIT_KEYS = {"timeout_seconds", "cpu", "memory_mb", "pids", "disk_mb"}
_PROFILE_KEYS = {
    "schema", "id", "image", "image_digest", "container_python", "python_version",
    "sdk_version", "board", "arch", "precision", "runner_socket", "entry_script",
    "work_root", "container_user", "limits", "device_policy",
    "docker_binary", "docker_socket", "runner_socket_gid", "docker_socket_gid",
}


class CambriconContainerError(ValueError):
    def __init__(self, message, *, reason_code="MAGICMIND_CONTAINER_UNAVAILABLE", solution=""):
        super().__init__(message)
        self.reason_code = reason_code
        self.solution = solution


def _require_string(value, name, *, max_length=500):
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        raise CambriconContainerError(f"受控容器配置字段无效：{name}")
    return value.strip()


def _require_abs_posix(value, name):
    value = _require_string(value, name, max_length=1000)
    if not value.startswith("/") or "\x00" in value or ".." in Path(value).parts:
        raise CambriconContainerError(f"受控容器配置要求绝对 POSIX 路径：{name}")
    return value


def _require_abs_host_path(value, name):
    value = _require_string(value, name, max_length=1000)
    path = Path(value)
    if not path.is_absolute() or "\x00" in value or ".." in path.parts:
        raise CambriconContainerError(f"受控容器配置要求绝对路径：{name}",
                                      reason_code="MAGICMIND_PROFILE_INVALID")
    return value


def _require_docker_socket(value):
    value = _require_string(value, "docker_socket", max_length=1000)
    if value.startswith("unix://"):
        value = value[len("unix://"):]
    path = Path(value)
    if not path.is_absolute() or "\x00" in value or ".." in path.parts:
        raise CambriconContainerError("受控容器配置要求独立的绝对 Docker Unix Socket 路径：docker_socket",
                                      reason_code="MAGICMIND_PROFILE_INVALID")
    return path.as_posix()


def validate_profile(raw) -> dict:
    if not isinstance(raw, dict) or raw.get("schema") != PROFILE_SCHEMA:
        raise CambriconContainerError("受控容器 profile schema 无效", reason_code="MAGICMIND_PROFILE_INVALID")
    unknown = set(raw) - _PROFILE_KEYS
    if unknown:
        raise CambriconContainerError(
            "受控容器 profile 包含未支持字段：" + "、".join(sorted(unknown)),
            reason_code="MAGICMIND_PROFILE_INVALID",
        )
    profile_id = _require_string(raw.get("id"), "id", max_length=128)
    if not _SAFE_ID.fullmatch(profile_id):
        raise CambriconContainerError("受控容器 profile id 无效", reason_code="MAGICMIND_PROFILE_INVALID")
    image = _require_string(raw.get("image"), "image")
    image_digest = _require_string(raw.get("image_digest"), "image_digest", max_length=100)
    if not _DIGEST.fullmatch(image_digest):
        raise CambriconContainerError("受控容器必须使用不可变 sha256 镜像摘要，不能只依赖镜像标签",
                                      reason_code="MAGICMIND_IMAGE_IDENTITY_MISMATCH")
    container_python = _require_abs_posix(raw.get("container_python"), "container_python")
    python_version = _require_string(raw.get("python_version"), "python_version", max_length=64)
    sdk_version = raw.get("sdk_version")
    if sdk_version != SDK_VERSION:
        raise CambriconContainerError(f"受控容器仅支持 MagicMind {SDK_VERSION}",
                                      reason_code="MAGICMIND_VERSION_MISMATCH")
    board, arch, precision = raw.get("board"), raw.get("arch"), raw.get("precision")
    if not normalize_mlu370_chip(board) or arch != ARCH or precision != PRECISION:
        raise CambriconContainerError("受控容器仅支持 MLU370 系列（含历史 mlu370-s4 profile）/ mtp_372 / FP16 固定合同",
                                      reason_code="MAGICMIND_VERSION_MISMATCH")
    runner_socket = _require_abs_host_path(raw.get("runner_socket"), "runner_socket")
    entry_script = _require_abs_host_path(raw.get("entry_script"), "entry_script")
    work_root = _require_abs_host_path(raw.get("work_root"), "work_root")
    docker_binary = _require_abs_host_path(raw.get("docker_binary"), "docker_binary")
    docker_socket = _require_docker_socket(raw.get("docker_socket"))
    container_user = _require_string(raw.get("container_user") or "65532:65532", "container_user", max_length=32)
    if not re.fullmatch(r"[1-9][0-9]*:[0-9]+", container_user):
        raise CambriconContainerError("受控容器必须以非 root 用户运行", reason_code="MAGICMIND_PROFILE_INVALID")
    container_uid, container_gid = (int(part) for part in container_user.split(":", 1))
    if container_uid <= 0 or container_gid <= 0:
        raise CambriconContainerError("受控容器 UID/GID 映射必须为非 root 数值身份",
                                      reason_code="MAGICMIND_PROFILE_INVALID")
    def _gid(name):
        value = raw.get(name)
        if type(value) is not int or value <= 0 or value > 2_147_483_647:
            raise CambriconContainerError(
                f"受控容器 profile 缺少有效数值 {name}（账号/组授权链路必须显式登记）",
                reason_code="MAGICMIND_PROFILE_INVALID",
            )
        return value
    runner_socket_gid = _gid("runner_socket_gid")
    docker_socket_gid = _gid("docker_socket_gid")
    if container_gid != runner_socket_gid:
        raise CambriconContainerError(
            "受控容器 container_user 的 GID 必须等于 runner_socket_gid（调用/收件共享组映射）",
            reason_code="MAGICMIND_PROFILE_INVALID",
        )
    if docker_socket_gid == runner_socket_gid:
        raise CambriconContainerError(
            "runner Socket 调用组与独立 Docker Socket 组必须分离，不能共用同一 GID",
            reason_code="MAGICMIND_PROFILE_INVALID",
        )
    limits = raw.get("limits") or {}
    if not isinstance(limits, dict) or set(limits) - _LIMIT_KEYS:
        raise CambriconContainerError("受控容器资源限制字段无效", reason_code="MAGICMIND_PROFILE_INVALID")
    normalized_limits = {"cpu": 2, "memory_mb": 4096, "pids": 256, "disk_mb": 4096}
    for key, value in limits.items():
        if type(value) is not int or value <= 0 or value > 86_400:
            raise CambriconContainerError(f"受控容器资源限制无效：{key}",
                                          reason_code="MAGICMIND_PROFILE_INVALID")
        # ``timeout_seconds`` is a historical profile field: it is validated
        # and retained only for profile identity/backward compatibility. It is
        # never used as an execution deadline for conversion stages.
        normalized_limits[key] = value
    device_policy = raw.get("device_policy") or {"mode": "none"}
    if not isinstance(device_policy, dict) or device_policy.get("mode") != "none" or set(device_policy) != {"mode"}:
        raise CambriconContainerError("MLU370-S4 首版受控容器不授予设备、特权或任意挂载",
                                      reason_code="MAGICMIND_PROFILE_INVALID")
    return {
        "schema": PROFILE_SCHEMA, "id": profile_id, "image": image,
        "image_digest": image_digest, "container_python": container_python,
        "python_version": python_version, "sdk_version": sdk_version,
        "board": board, "arch": arch, "precision": precision,
        "runner_socket": runner_socket, "entry_script": entry_script,
        "work_root": work_root, "container_user": container_user,
        "limits": normalized_limits, "device_policy": dict(device_policy),
        "docker_binary": docker_binary, "docker_socket": docker_socket,
        "runner_socket_gid": runner_socket_gid, "docker_socket_gid": docker_socket_gid,
    }


def profile_path() -> str:
    return str(os.environ.get(PROFILE_ENV) or "").strip()


def load_profile(path: str | os.PathLike | None = None) -> dict:
    configured = str(path if path is not None else profile_path()).strip()
    if not configured:
        raise CambriconContainerError("请由管理员登记受控容器 MagicMind profile",
                                      reason_code="MAGICMIND_NOT_REGISTERED",
                                      solution="管理员可登记宿主解释器 MC_MAGICMIND_PYTHON 或固定镜像受控容器 profile。")
    manifest = Path(configured)
    try:
        if not manifest.is_absolute():
            raise CambriconContainerError("受控容器 profile 配置不是绝对路径",
                                          reason_code="MAGICMIND_PROFILE_INVALID")
        if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size > 65_536:
            raise CambriconContainerError("受控容器 profile 文件不可用或过大",
                                          reason_code="MAGICMIND_PROFILE_INVALID")
        raw = json.loads(manifest.read_text(encoding="utf-8"))
    except CambriconContainerError:
        raise
    except (OSError, json.JSONDecodeError) as error:
        raise CambriconContainerError("受控容器 profile 无法读取",
                                      reason_code="MAGICMIND_PROFILE_INVALID") from error
    return validate_profile(raw)


def canonical_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def execution_identity_digest(profile: dict, observed: dict) -> str:
    identity = {
        "runner_protocol": RUNNER_PROTOCOL,
        "profile_id": profile["id"],
        "image_digest": observed.get("observed_image_digest") or profile["image_digest"],
        "container_python": profile["container_python"],
        "python_version": observed.get("python_version") or profile["python_version"],
        "sdk_version": observed.get("version") or profile["sdk_version"],
        "board": profile["board"],
        "arch": profile["arch"],
        "precision": profile["precision"],
        "profile": PROFILE,
        "compile_contract": COMPILE_CONTRACT,
        "device_policy": profile["device_policy"],
        "sdk_fingerprint": observed.get("fingerprint") or "",
    }
    return digest(identity)


def relative_work_path(profile: dict, path: Path) -> str:
    root = Path(profile["work_root"]).resolve()
    target = Path(path).resolve()
    try:
        relative = target.relative_to(root)
    except ValueError as error:
        raise CambriconContainerError(
            "受控容器任务路径不在管理员配置的工作根内",
            reason_code="MAGICMIND_PATH_REJECTED",
        ) from error
    if not relative.parts or any(part in {"", ".", ".."} for part in relative.parts):
        raise CambriconContainerError("受控容器任务相对路径无效",
                                      reason_code="MAGICMIND_PATH_REJECTED")
    return relative.as_posix()


def parse_receipt(stdout: str, *, profile: dict | None = None, require_container: bool = False) -> dict:
    marker = "__MC_MAGICMIND__="
    lines = [line[len(marker):] for line in str(stdout or "").splitlines() if line.startswith(marker)]
    if len(lines) != 1:
        raise CambriconContainerError("MagicMind 未返回唯一的核验回执",
                                      reason_code="MAGICMIND_CONTAINER_UNAVAILABLE")
    try:
        facts = json.loads(lines[0])
    except json.JSONDecodeError as error:
        raise CambriconContainerError("MagicMind 核验回执无法解析",
                                      reason_code="MAGICMIND_CONTAINER_UNAVAILABLE") from error
    if not isinstance(facts, dict):
        raise CambriconContainerError("MagicMind 核验回执格式无效",
                                      reason_code="MAGICMIND_CONTAINER_UNAVAILABLE")
    if facts.get("profile") != PROFILE or facts.get("version") != SDK_VERSION:
        raise CambriconContainerError("MagicMind 工具链或编译配置与登记不符",
                                      reason_code="MAGICMIND_VERSION_MISMATCH",
                                      solution="请管理员核对固定镜像内 MagicMind 1.14.2 与 MLU370-S4 FP16 profile。")
    if not _HEX64.fullmatch(str(facts.get("fingerprint") or "")):
        raise CambriconContainerError("MagicMind 核验回执缺少有效指纹",
                                      reason_code="MAGICMIND_CONTAINER_UNAVAILABLE")
    if profile is not None:
        if require_container and facts.get("container_mode") is not True:
            raise CambriconContainerError("容器回执未证明运行于受控容器模式",
                                          reason_code="MAGICMIND_CONTAINER_UNAVAILABLE")
        if facts.get("action") not in {"probe", "build", "inspect"}:
            raise CambriconContainerError("MagicMind 核验回执动作无效",
                                          reason_code="MAGICMIND_CONTAINER_UNAVAILABLE")
        if str(facts.get("python_version") or "") != str(profile["python_version"]):
            raise CambriconContainerError("受控容器 Python 版本与登记不符",
                                          reason_code="MAGICMIND_VERSION_MISMATCH",
                                          solution="请管理员核对 profile 中容器 Python 与期望版本。")
    return facts


def build_request(*, action: str, profile: dict, request_id: str, project_id: str,
                  job_id: str, task_id: str, attempt: int, input_rel: str = "",
                  output_rel: str = "", timeout_seconds: int | None = None) -> dict:
    if action not in {"probe", "build", "inspect"}:
        raise CambriconContainerError("受控容器动作不在白名单内",
                                      reason_code="MAGICMIND_ACTION_REJECTED")
    if not _SAFE_TOKEN.fullmatch(str(request_id or "")):
        raise CambriconContainerError("受控容器请求 ID 无效", reason_code="MAGICMIND_ACTION_REJECTED")
    # Build/inspect conversion stages have no execution deadline and never send
    # timeout_seconds. ``probe`` keeps a bounded capability-probe budget only.
    request = {
        "schema": RUNNER_REQUEST_SCHEMA, "protocol": RUNNER_PROTOCOL,
        "request_id": request_id, "action": action,
        "profile_id": profile["id"], "project_id": str(project_id or ""),
        "job_id": str(job_id or ""), "task_id": str(task_id or ""),
        "attempt": int(attempt or 0),
    }
    if action == "probe":
        try:
            budget = PROBE_TIMEOUT_SECONDS if timeout_seconds is None else int(timeout_seconds)
        except (TypeError, ValueError):
            budget = PROBE_TIMEOUT_SECONDS
        if budget < 1:
            budget = PROBE_TIMEOUT_SECONDS
        request["timeout_seconds"] = min(budget, PROBE_TIMEOUT_SECONDS)
    else:
        del timeout_seconds
    if action in {"build", "inspect"}:
        request["input_rel"] = input_rel
    if action == "build":
        request["output_rel"] = output_rel
    return request


class UnixSocketRunnerTransport:
    """Minimal one-request-per-connection transport; no Docker access locally.

    The connect/send handshake stays bounded so a dead socket cannot hang
    Worker startup.  Once a conversion request is delivered the response wait
    has no wall-clock deadline: build/inspect may run until it finishes, fails
    naturally, or is cancelled (client disconnect / explicit stop).  Legacy
    ``response_grace`` / request ``timeout_seconds`` are deliberately ignored.
    """

    def __init__(self, socket_path: str, timeout: float = 5.0, *, response_grace: float = 30.0):
        self.socket_path = socket_path
        self.timeout = timeout
        self.response_grace = response_grace

    def __call__(self, request: dict) -> dict:
        payload = (canonical_json(request) + "\n").encode("utf-8")
        if len(payload) > 65_536:
            raise CambriconContainerError("受控容器请求过大", reason_code="MAGICMIND_ACTION_REJECTED")
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        probe = isinstance(request, dict) and request.get("action") == "probe"
        probe_waiting = False
        try:
            client.settimeout(float(self.timeout))
            client.connect(self.socket_path)
            client.sendall(payload)
            if probe:
                raw_budget = request.get("timeout_seconds")
                budget = (min(int(raw_budget), PROBE_TIMEOUT_SECONDS)
                          if type(raw_budget) is int and raw_budget > 0
                          else PROBE_TIMEOUT_SECONDS)
                deadline = time.monotonic() + float(budget) + float(self.response_grace)
                probe_waiting = True
            else:
                # Build/inspect have no total response deadline: only peer
                # completion/close ends this wait.
                client.settimeout(None)
            chunks = []
            total = 0
            while True:
                if probe:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise socket.timeout("probe response budget exhausted")
                    client.settimeout(remaining)
                chunk = client.recv(65_536)
                if not chunk:
                    break
                total += len(chunk)
                if total > 1_048_576:
                    raise CambriconContainerError("受控容器响应过大",
                                                  reason_code="MAGICMIND_CONTAINER_UNAVAILABLE")
                chunks.append(chunk)
            raw = b"".join(chunks).decode("utf-8", "replace").strip()
            if not raw:
                raise CambriconContainerError("受控容器 runner 未返回响应",
                                              reason_code="MAGICMIND_CONTAINER_UNAVAILABLE")
            return json.loads(raw.splitlines()[-1])
        except CambriconContainerError:
            raise
        except (OSError, socket.timeout, json.JSONDecodeError) as error:
            timed_out = probe_waiting and isinstance(error, (socket.timeout, TimeoutError))
            raise CambriconContainerError(
                "受控容器 probe 等待超过探测预算" if timed_out else "受控容器执行入口不可用或握手超时",
                reason_code="MAGICMIND_RUNNER_TIMEOUT" if timed_out else "MAGICMIND_RUNNER_UNAVAILABLE",
                solution="请管理员核对受控 runner 服务、Unix Socket 权限、探测预算与网络隔离状态。",
            ) from error
        finally:
            client.close()


class ContainerRunnerClient:
    def __init__(self, profile: dict, transport=None):
        self.profile = profile
        self.transport = transport or UnixSocketRunnerTransport(profile["runner_socket"])

    def call(self, *, action: str, input_path: Path | None = None, output_path: Path | None = None,
             job_identity: dict | None = None, timeout_seconds: int | None = None,
             request_log: list | None = None) -> dict:
        job_identity = job_identity if isinstance(job_identity, dict) else {}
        request_id = "mm_" + uuid.uuid4().hex
        if isinstance(request_log, list):
            request_log.append(request_id)
        input_rel = relative_work_path(self.profile, input_path) if input_path is not None else ""
        runner_output = None
        if action == "build" and output_path is not None:
            final_output = Path(output_path)
            if final_output.is_symlink() or final_output.exists():
                raise CambriconContainerError("MagicMind 输出文件已存在，拒绝覆盖",
                                              reason_code="MAGICMIND_OUTPUT_REJECTED")
            runner_output = final_output.parent / ".magicmind-runner" / request_id / final_output.name
            output_rel = relative_work_path(self.profile, runner_output)
        else:
            final_output = None
            output_rel = ""
        request = build_request(
            action=action, profile=self.profile,
            request_id=request_id,
            project_id=str(job_identity.get("project_id") or ""),
            job_id=str(job_identity.get("job_id") or ""),
            task_id=str(job_identity.get("task_id") or job_identity.get("job_id") or ""),
            attempt=int(job_identity.get("attempt") or 0),
            input_rel=input_rel, output_rel=output_rel, timeout_seconds=timeout_seconds,
        )
        response = self.transport(request)
        if not isinstance(response, dict) or response.get("schema") != RUNNER_RESPONSE_SCHEMA:
            raise CambriconContainerError("受控容器 runner 响应格式无效",
                                          reason_code="MAGICMIND_CONTAINER_UNAVAILABLE")
        if response.get("protocol") != RUNNER_PROTOCOL:
            raise CambriconContainerError(
                "受控 MagicMind Runner 协议版本不兼容（可能仍会按旧执行时限终止编译）；"
                f"实际协议={response.get('protocol') or '未提供'}，期望={RUNNER_PROTOCOL}",
                reason_code="MAGICMIND_RUNNER_UPGRADE_REQUIRED",
                solution="请管理员按部署说明同步 Runner 的 platform_core/cambricon_*.py、"
                         "magicmind-entry.py 与预检工具后重新运行只读预检；不得降级为旧时限运行。",
            )
        if (response.get("request_id") != request["request_id"]
                or response.get("action") != action):
            raise CambriconContainerError("受控容器 runner 响应身份不一致",
                                          reason_code="MAGICMIND_CONTAINER_UNAVAILABLE")
        status = response.get("status")
        if status != "OK":
            code = str(response.get("reason_code") or "MAGICMIND_CONTAINER_UNAVAILABLE")
            message = str(response.get("error") or "MagicMind 受控容器执行失败")
            if status == "TIMED_OUT":
                code = "MAGICMIND_RUNNER_TIMEOUT"
                message = "MagicMind 受控容器执行超时，已停止并清理"
            elif status == "CANCELLED":
                code = "MAGICMIND_RUNNER_CANCELLED"
                message = "MagicMind 受控容器执行已取消，已停止并清理"
            raise CambriconContainerError(message, reason_code=code,
                                          solution="请核对受控容器入口、任务路径、镜像身份和资源限制。")
        observed = response.get("observed") if isinstance(response.get("observed"), dict) else {}
        expected_digest = self.profile["image_digest"]
        if observed.get("observed_image_digest") != expected_digest:
            raise CambriconContainerError("受控容器镜像身份已变化，与管理员登记不一致",
                                          reason_code="MAGICMIND_IMAGE_IDENTITY_MISMATCH",
                                          solution="请管理员核对固定镜像摘要并重新检测部署资源。")
        if str(observed.get("python_version") or "") != str(self.profile["python_version"]):
            raise CambriconContainerError("受控容器 Python 版本与登记不符",
                                          reason_code="MAGICMIND_VERSION_MISMATCH")
        receipt = parse_receipt(response.get("stdout") or "", profile=self.profile, require_container=True)
        if receipt.get("action") != action or receipt.get("version") != self.profile["sdk_version"]:
            raise CambriconContainerError("MagicMind 回执动作或版本与请求不符",
                                          reason_code="MAGICMIND_VERSION_MISMATCH")
        observed["fingerprint"] = receipt["fingerprint"]
        observed["version"] = receipt["version"]
        identity_digest = execution_identity_digest(self.profile, observed)
        if response.get("execution_identity_digest") and response["execution_identity_digest"] != identity_digest:
            raise CambriconContainerError("受控容器运行身份与回执不一致",
                                          reason_code="MAGICMIND_IDENTITY_CHANGED")
        output = response.get("output")
        if action == "build":
            if not isinstance(output, dict) or not output.get("sha256"):
                raise CambriconContainerError("MagicMind 受控容器未返回有效产物回执",
                                              reason_code="MAGICMIND_CONTAINER_UNAVAILABLE")
            if output.get("rel") != output_rel:
                raise CambriconContainerError("MagicMind 受控容器产物路径越界",
                                              reason_code="MAGICMIND_PATH_REJECTED")
            assert runner_output is not None and final_output is not None
            if runner_output.is_symlink() or not runner_output.is_file():
                raise CambriconContainerError("MagicMind 受控容器未生成有效产物",
                                              reason_code="MAGICMIND_CONTAINER_UNAVAILABLE")
            stat = runner_output.stat()
            sha256 = hashlib.sha256(runner_output.read_bytes()).hexdigest()
            if (output.get("sha256") != sha256 or output.get("size_bytes") != stat.st_size
                    or stat.st_size <= 0):
                raise CambriconContainerError("MagicMind 受控容器产物摘要与回执不一致",
                                              reason_code="MAGICMIND_IDENTITY_CHANGED")
            if final_output.is_symlink() or final_output.exists():
                raise CambriconContainerError("MagicMind 输出文件已存在，拒绝覆盖",
                                              reason_code="MAGICMIND_OUTPUT_REJECTED")
            os.replace(runner_output, final_output)
            try:
                runner_output.parent.rmdir()
                runner_output.parent.parent.rmdir()
            except OSError:
                pass
            output = {**output, "rel": output_rel, "final_name": final_output.name}
        return {
            **receipt,
            "fingerprint": identity_digest,
            "sdk_fingerprint": receipt["fingerprint"],
            "execution_identity_digest": identity_digest,
            "mode": "container", "profile_id": self.profile["id"],
            "image_digest": expected_digest,
            "python_version": self.profile["python_version"],
            "container_python": self.profile["container_python"],
            "runner_protocol": RUNNER_PROTOCOL,
            "artifact_sha256": (output or {}).get("sha256") if isinstance(output, dict) else None,
            "output": output,
        }
