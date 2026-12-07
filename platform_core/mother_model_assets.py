"""Durable, content-addressed mother-model metadata; never unpickle in Web.

An uploaded checkpoint is *not* training evidence. Verification is performed by
the dedicated probe only when an actual operating-system sandbox is present.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from collections.abc import Mapping
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import re
import selectors
import signal
import shutil
import stat
import subprocess
import sys
import threading
import time
from typing import Any
import zipfile

from filelock import FileLock, Timeout


_VERIFY_HIDDEN_ROOTS = ("/root", "/home", "/data", "/workspace", "/tmp", "/var", "/mnt", "/run")
# Only /tmp is required: it is the guest scratch directory and receives the
# model through a read-only bind. The other roots are optional on a server.
_VERIFY_REQUIRED_ROOT = "/tmp"
_VERIFY_OUTPUT_LIMIT = 128 * 1024
_VERIFY_TIMEOUT_SECONDS = 60
_VERIFY_STALE_SECONDS = 180

# A checkpoint is only a *public* mother model when its origin and identity are
# proven. The only public origins are an explicit user upload and a controller
# discovery that was copied into the managed model registry by this platform.
_PUBLIC_ASSET_SOURCES = frozenset({"upload", "controller_discovery", "preinstalled"})
_ELIGIBILITY_PROJECT_LIMIT = 200
_ELIGIBILITY_VERSION_LIMIT = 5000
_ELIGIBILITY_HASH_LIMIT = 64
# One in-process lock per checkpoint identity in addition to the cross-process
# file lock, so two threads cannot both pass the check-then-register window.
_IDENTITY_THREAD_LOCKS: dict[str, threading.Lock] = {}
_IDENTITY_LOCKS_GUARD = threading.Lock()


def _lstat_path(path: Path):
    return os.lstat(path)


def _path_identity(info) -> tuple[int, int, int]:
    """Filesystem identity used to detect replacement or retargeting."""
    return (int(info.st_dev), int(info.st_ino), int(stat.S_IFMT(info.st_mode)))


def _sandbox_mount_plan(root: Path, *, platform_name: str = sys.platform) -> dict:
    """Plan the empty tmpfs masks for the sensitive roots inside the guest.

    Every inspection and every coverage decision is made in the same coordinate
    system as ``root``: production uses ``/``, tests may use a simulated root.
    bubblewrap cannot create a mount point on the read-only ``/`` bind, so a
    sensitive root that is *confirmed absent* is left unmasked: ``--ro-bind / /``
    cannot expose a path that does not exist in the guest. Existing roots are
    always masked. A symlink is never blindly skipped: its resolved target is
    also masked when no other planned mask already hides it. If another planned
    mask covers the target (a masked parent root, another masked symlink root or
    its resolved target), the alias is not mounted again, because the covering
    mask already hides that content and remounting could fail once the covering
    mount is applied. A non-directory, dangling target or unreadable entry fails
    closed instead of being treated as absent.

    The signature records the kind, dev/inode identity and resolved target of
    every root plus the effective mount set. Re-inspecting before launch narrows
    the check/exec window but does not remove the race: only root can create or
    retarget these top-level paths, and the final ``exec`` remains the boundary.
    """
    if not str(platform_name).startswith("linux"):
        # These POSIX roots are only meaningful on Linux. The verifier refuses
        # to run elsewhere before it ever builds a command.
        return {"ok": True, "masks": list(_VERIFY_HIDDEN_ROOTS), "absent": [],
                "symlinks": [], "signature": ("legacy", tuple(_VERIFY_HIDDEN_ROOTS)), "code": ""}

    def failed(code: str) -> dict:
        return {"ok": False, "code": code, "masks": [], "absent": [],
                "symlinks": [], "signature": ()}

    records: list[dict] = []
    for name in _VERIFY_HIDDEN_ROOTS:
        path = Path(root, name.lstrip("/"))
        try:
            info = _lstat_path(path)
        except FileNotFoundError:
            records.append({"name": name, "path": path, "kind": "absent"})
            continue
        except OSError:
            return failed("PT_SANDBOX_MOUNT_INSPECT_FAILED")
        mode = info.st_mode
        if stat.S_ISLNK(mode):
            try:
                target = path.resolve(strict=True)
            except FileNotFoundError:
                return failed("PT_SANDBOX_MOUNT_TARGET_MISSING")
            except (OSError, RuntimeError):
                return failed("PT_SANDBOX_MOUNT_INSPECT_FAILED")
            try:
                target_info = _lstat_path(target)
            except OSError:
                return failed("PT_SANDBOX_MOUNT_INSPECT_FAILED")
            if not stat.S_ISDIR(target_info.st_mode):
                return failed("PT_SANDBOX_MOUNT_TARGET_UNSAFE")
            records.append({
                "name": name, "path": path, "kind": "symlink",
                "identity": _path_identity(info), "target": target,
                "target_identity": _path_identity(target_info),
            })
        elif stat.S_ISDIR(mode):
            records.append({
                "name": name, "path": path, "kind": "directory",
                "identity": _path_identity(info),
            })
        else:
            return failed("PT_SANDBOX_MOUNT_TARGET_UNSAFE")

    required = next(record for record in records if record["name"] == _VERIFY_REQUIRED_ROOT)
    if required["kind"] != "directory":
        return failed("PT_SANDBOX_MOUNT_TARGET_MISSING" if required["kind"] == "absent"
                      else "PT_SANDBOX_MOUNT_TARGET_UNSAFE")

    covering: list[Path] = []
    for record in records:
        if record["kind"] == "directory":
            covering.append(record["path"])
        elif record["kind"] == "symlink":
            covering.extend([record["path"], record["target"]])

    link_masks: list[str] = []
    directory_masks: list[str] = []
    absent: list[str] = []
    symlinks: list[str] = []
    for record in records:
        kind = record["kind"]
        if kind == "absent":
            absent.append(str(record["path"]))
        elif kind == "directory":
            directory_masks.append(str(record["path"]))
        else:
            symlinks.append(str(record["path"]))
            target = record["target"]
            own = (record["path"], target)
            covered = any(
                candidate not in own
                and (target == candidate or candidate in target.parents)
                for candidate in covering
            )
            if not covered:
                link_masks.extend([str(record["path"]), str(target)])

    masks: list[str] = []
    for value in [*link_masks, *directory_masks]:
        if value not in masks:
            masks.append(value)

    signature: list[tuple] = []
    for record in records:
        if record["kind"] == "absent":
            signature.append((str(record["path"]), "absent"))
        elif record["kind"] == "directory":
            signature.append((str(record["path"]), "directory", record["identity"]))
        else:
            signature.append((
                str(record["path"]), "symlink", record["identity"],
                str(record["target"]), record["target_identity"],
            ))
    signature.append(("masks", tuple(masks)))
    return {"ok": True, "masks": masks, "absent": absent, "symlinks": symlinks,
            "signature": tuple(signature), "code": ""}


def _sandbox_command(*, wrapper: str, python: Path, model_path: Path, probe: str, plan: dict) -> list[str]:
    command = [wrapper, "--die-with-parent", "--unshare-all", "--new-session",
               "--ro-bind", "/", "/"]
    for target in plan.get("masks") or ():
        command += ["--tmpfs", str(target)]
    command += ["--ro-bind", str(model_path), "/tmp/model.pt",
                "--proc", "/proc", "--dev", "/dev", "--chdir", "/tmp",
                "--uid", "65534", "--gid", "65534",
                "--clearenv", "--setenv", "HOME", "/tmp", "--setenv", "PATH", "/usr/bin:/bin",
                "--setenv", "PYTHONNOUSERSITE", "1", "--setenv", "HF_HUB_OFFLINE", "1",
                "--setenv", "WANDB_MODE", "disabled", "--setenv", "OMP_NUM_THREADS", "1",
                str(python), "-I", "-c", probe, "/tmp/model.pt"]
    return command


def _sandbox_failure(returncode: int, stdout: str, stderr: str) -> tuple[str, str]:
    """Map a failed bwrap/probe run to a status and a precise public code."""
    if returncode == 44 and "MODEL_PROBE_ENV:PT_VERIFY_DEPENDENCY_MISSING" in stdout:
        return "SANDBOX_UNAVAILABLE", "PT_VERIFY_DEPENDENCY_MISSING"
    lines = [line.strip().lower() for line in stderr.splitlines() if "bwrap:" in line.lower()]
    if not lines:
        # No bubblewrap diagnostic means the guest started and the probe itself
        # failed to load the checkpoint.
        return "INVALID", "PT_MODEL_LOAD_FAILED"
    message = " ".join(lines)
    # Classify the concrete failed operation first; a mount failure may also
    # contain "operation not permitted" and must not be reported as a namespace
    # permission problem.
    if any(marker in message for marker in ("execvp", "can't exec")):
        return "SANDBOX_UNAVAILABLE", "PT_SANDBOX_PYTHON_NOT_EXECUTABLE"
    if any(marker in message for marker in (
        "can't mkdir", "read-only file system", "can't create file",
    )):
        return "SANDBOX_UNAVAILABLE", "PT_SANDBOX_MOUNT_TARGET_UNAVAILABLE"
    if any(marker in message for marker in ("can't bind mount", "can't mount")):
        if "no such file or directory" in message:
            return "SANDBOX_UNAVAILABLE", "PT_SANDBOX_MOUNT_TARGET_MISSING"
        return "SANDBOX_UNAVAILABLE", "PT_SANDBOX_MOUNT_FAILED"
    if "no such file or directory" in message:
        return "SANDBOX_UNAVAILABLE", "PT_SANDBOX_MOUNT_TARGET_MISSING"
    if any(marker in message for marker in (
        "namespace", "operation not permitted", "creating new namespace failed",
        "setting up uid map", "no permissions to create",
    )):
        return "SANDBOX_UNAVAILABLE", "PT_SANDBOX_NOT_EXECUTABLE"
    return "SANDBOX_UNAVAILABLE", "PT_SANDBOX_NOT_EXECUTABLE"

# Exact SHA256 and byte counts published for the official Ultralytics assets
# release v8.4.0. A filename alone must never authorize pickle deserialization.
# https://github.com/ultralytics/assets/releases/tag/v8.4.0
_OFFICIAL_YOLO11_DETECT = {
    "yolo11n.pt": (5613764, "0ebbc80d4a7680d14987a577cd21342b65ecfd94632bd9a8da63ae6417644ee1"),
    "yolo11s.pt": (19313732, "85a76fe86dd8afe384648546b56a7a78580c7cb7b404fc595f97969322d502d5"),
    "yolo11m.pt": (40684120, "d5ffc1a674953a08e11a8d21e022781b1b23a19b730afc309290bd9fb5305b95"),
}
_COCO80_NAMES = (
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck",
    "boat", "traffic light", "fire hydrant", "stop sign", "parking meter", "bench",
    "bird", "cat", "dog", "horse", "sheep", "cow", "elephant", "bear", "zebra",
    "giraffe", "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee",
    "skis", "snowboard", "sports ball", "kite", "baseball bat", "baseball glove",
    "skateboard", "surfboard", "tennis racket", "bottle", "wine glass", "cup",
    "fork", "knife", "spoon", "bowl", "banana", "apple", "sandwich", "orange",
    "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch",
    "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse",
    "remote", "keyboard", "cell phone", "microwave", "oven", "toaster", "sink",
    "refrigerator", "book", "clock", "vase", "scissors", "teddy bear", "hair drier",
    "toothbrush",
)


def verifier_environment_status(*, python_executable: str | None = None) -> dict:
    """Cheap configuration check only; never imports Torch or reads a PT.

    CONFIGURED does not imply that Linux namespaces work. The actual sandbox
    launch is verified by the explicit per-asset validation operation.
    """
    if sys.platform != "linux" or not shutil.which("bwrap"):
        return {"status": "UNAVAILABLE", "code": "PT_SANDBOX_NOT_CONFIGURED"}
    requested = python_executable or os.environ.get("MC_MOTHER_MODEL_VERIFY_PYTHON") or sys.executable
    if not Path(requested).is_absolute():
        return {"status": "UNAVAILABLE", "code": "PT_VERIFY_PYTHON_NOT_CONFIGURED"}
    try:
        executable = Path(os.path.abspath(requested))
        resolved = executable.resolve(strict=True)
    except (OSError, RuntimeError):
        return {"status": "UNAVAILABLE", "code": "PT_VERIFY_PYTHON_NOT_CONFIGURED"}
    if not executable.is_file() or not os.access(executable, os.X_OK):
        return {"status": "UNAVAILABLE", "code": "PT_VERIFY_PYTHON_NOT_CONFIGURED"}
    if any(any(path == Path(root) or Path(root) in path.parents for root in _VERIFY_HIDDEN_ROOTS)
           for path in (executable, resolved)):
        return {"status": "UNAVAILABLE", "code": "PT_PYTHON_RUNTIME_NOT_ISOLATABLE"}
    plan = _sandbox_mount_plan(Path("/"))
    if not plan["ok"]:
        return {"status": "UNAVAILABLE", "code": plan["code"]}
    return {
        "status": "CONFIGURED", "code": "",
        "runtime": "configured_python" if os.environ.get("MC_MOTHER_MODEL_VERIFY_PYTHON") else "web_python",
        # Counts only: the light GET check still does not import Torch or load a PT.
        "mount_targets": {"masked": len(plan["masks"]), "absent": len(plan["absent"])},
    }


def public_asset_status(row: dict, *, now: float | None = None) -> dict:
    """Project an interrupted old CHECKING attempt without a write on GET."""
    result = dict(row)
    try:
        started = float(result.get("validation_started_at") or 0)
    except (TypeError, ValueError):
        started = 0
    if result.get("validation_status") == "CHECKING" and started and (time.time() if now is None else now) - started > _VERIFY_STALE_SECONDS:
        result.update(validation_status="INTERRUPTED", validation_error="PT_VERIFY_INTERRUPTED", trainable=False)
    return result


def local_asset_status(row: dict, runtime_status: str) -> dict:
    """Display the cached qualification and current file facts without hashing on GET."""
    row = public_asset_status(row)
    path = Path(str(row.get("path") or ""))
    try:
        if path.is_symlink() or not path.is_file():
            return {"status": "FILE_MISSING", "message": "本机模型文件不存在或路径已变化"}
        info = path.stat()
        if not os.access(path, os.R_OK):
            return {"status": "FILE_UNREADABLE", "message": "本机模型文件不可读取"}
    except OSError:
        return {"status": "FILE_UNREADABLE", "message": "无法读取本机模型文件状态"}
    stamp = row.get("verified_mtime_ns")
    if info.st_size != row.get("size_bytes") or (stamp is not None and stamp != info.st_mtime_ns):
        return {"status": "FILE_CHANGED", "message": "本机模型文件已变化，请重新安全校验"}
    if row.get("validation_status") != "VERIFIED" or row.get("trainable") is not True:
        return {"status": "QUALIFICATION_REQUIRED", "message": "模型尚未通过安全校验"}
    if runtime_status != "AVAILABLE":
        message = "本机训练环境不可用" if runtime_status == "UNAVAILABLE" else "本机训练环境尚未核验"
        return {"status": f"RUNTIME_{runtime_status}", "message": message}
    return {"status": "AVAILABLE", "message": "本机可用，可直接选择训练"}


def local_training_runtime_status(environment: dict, data_dir: Path) -> str:
    from .training_devices import training_python

    try:
        python = Path(training_python(data_dir))
        if not python.is_file():
            return "UNAVAILABLE"
        observed_python = str(environment.get("python_path") or "")
        if not observed_python or Path(observed_python).resolve() != python.resolve():
            return "UNVERIFIED"
    except (OSError, ValueError):
        return "UNAVAILABLE"
    status = str(environment.get("status") or "").upper()
    if status == "AVAILABLE" or (not status and environment.get("ok") is True):
        return "AVAILABLE"
    return "UNAVAILABLE" if status and status not in {"UNKNOWN", "UNVERIFIED"} else "UNVERIFIED"


def _run_bounded_probe(command: list[str], *, timeout: int = _VERIFY_TIMEOUT_SECONDS) -> tuple[int, str, str]:
    """Drain child output without unbounded memory and terminate its process group."""
    streams: dict[object, bytearray] = {}
    proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            stdin=subprocess.DEVNULL, env={}, start_new_session=True)
    try:
        with selectors.DefaultSelector() as watcher:
            for stream in (proc.stdout, proc.stderr):
                assert stream is not None
                watcher.register(stream, selectors.EVENT_READ)
                streams[stream] = bytearray()
            deadline = time.monotonic() + timeout
            while watcher.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(command, timeout)
                for key, _ in watcher.select(remaining):
                    chunk = os.read(key.fileobj.fileno(), 4096)
                    if not chunk:
                        watcher.unregister(key.fileobj)
                        continue
                    if sum(len(part) for part in streams.values()) + len(chunk) > _VERIFY_OUTPUT_LIMIT:
                        raise OverflowError("mother-model verifier exceeded bounded output")
                    streams[key.fileobj].extend(chunk)
            proc.wait(timeout=max(0.1, deadline - time.monotonic()))
        return (proc.returncode,
                bytes(streams[proc.stdout]).decode("utf-8", errors="replace"),
                bytes(streams[proc.stderr]).decode("utf-8", errors="replace"))
    finally:
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        proc.wait()
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                stream.close()


def registry_path(data_dir: Path) -> Path:
    return Path(data_dir) / "models" / ".mother-model-assets.json"


def list_assets(data_dir: Path) -> list[dict]:
    path = registry_path(data_dir)
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError, OSError):
        return []
    return list(body.get("items", [])) if isinstance(body, dict) else []


def put_asset(data_dir: Path, row: dict, *, create_only: bool = False) -> dict:
    path = registry_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + ".lock", timeout=30):
        rows = list_assets(data_dir)
        index = next((i for i, item in enumerate(rows) if item.get("asset_id") == row["asset_id"]), -1)
        if create_only and index >= 0:
            return rows[index]
        merged = {**(rows[index] if index >= 0 else {}), **row}
        if index < 0:
            rows.append(merged)
        else:
            rows[index] = merged
        temp = path.with_name("." + path.name + "." + os.urandom(6).hex() + ".tmp")
        try:
            with temp.open("x", encoding="utf-8") as stream:
                json.dump({"schema_version": 1, "items": rows}, stream, ensure_ascii=False, separators=(",", ":"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
        return merged


def get_asset(data_dir: Path, asset_id: str) -> dict | None:
    return next((row for row in list_assets(data_dir) if row.get("asset_id") == asset_id), None)


def _normalized_sha(value: object) -> str:
    text = str(value or "").strip().lower()
    return text if len(text) == 64 and all(char in "0123456789abcdef" for char in text) else ""


def _version_size_may_match(version: Mapping[str, Any], size_bytes: int) -> bool:
    try:
        size_mb = float(version.get("size_mb") or 0)
    except (TypeError, ValueError):
        size_mb = 0.0
    if size_mb <= 0:
        return True
    return abs(size_mb * 1024 * 1024 - int(size_bytes)) <= 1024 * 1024


@contextmanager
def mother_model_identity_lock(data_dir: Path, sha256: str):
    """Serialize one checkpoint identity across threads and processes."""
    digest = _normalized_sha(sha256) or "unverified"
    key = digest[:24]
    with _IDENTITY_LOCKS_GUARD:
        thread_lock = _IDENTITY_THREAD_LOCKS.setdefault(key, threading.Lock())
    root = Path(data_dir) / "models"
    root.mkdir(parents=True, exist_ok=True)
    with thread_lock, FileLock(str(root / f".identity-{key}.lock"), timeout=30):
        yield


def find_asset_by_sha256(data_dir: Path, sha256: str) -> dict | None:
    digest = _normalized_sha(sha256)
    if not digest:
        return None
    return next((row for row in list_assets(data_dir)
                 if _normalized_sha(row.get("sha256")) == digest), None)


class MotherModelAssetConflict(ValueError):
    """An existing asset owns this identity and cannot be re-bound."""

    def __init__(self, message: str, code: str = "MOTHER_MODEL_IDENTITY_CONFLICT"):
        super().__init__(message)
        self.code = code


def _same_algorithm_scope(left: object, right: object) -> bool:
    if not isinstance(left, Mapping) or not isinstance(right, Mapping):
        return False
    return (str(left.get("project_id") or "") == str(right.get("project_id") or "")
            and str(left.get("algorithm_id") or "") == str(right.get("algorithm_id") or ""))


def claim_mother_model_asset(
    data_dir: Path,
    *,
    path: Path,
    sha256: str,
    source: str,
    algorithm_scope: Mapping[str, Any] | None = None,
    public_eligible: bool,
    public_code: str = "",
    public_detail: str = "",
    allow_pending: bool = False,
) -> tuple[dict, bool]:
    """Atomically register one identity as public or as an algorithm-scoped PT.

    Returns ``(asset, idempotent)``. The same identity may never be re-bound:
    a public asset cannot become scoped, a scoped asset cannot become public,
    and another algorithm's scope is refused. A repeated upload with the exact
    same algorithm scope is idempotent and returns the original asset.
    """
    digest = _normalized_sha(sha256)
    if not digest:
        raise MotherModelAssetConflict("模型摘要无效", code="PUBLIC_ELIGIBILITY_UNPROVEN")
    requested_scope = dict(algorithm_scope) if algorithm_scope else None
    with mother_model_identity_lock(data_dir, digest):
        if requested_scope is None:
            conflict = public_mother_model_identity_conflict(data_dir, digest)
            if conflict:
                existing = find_asset_by_sha256(data_dir, digest)
                if existing is not None and existing.get("public_mother_eligible") is True:
                    put_asset(data_dir, {
                        "asset_id": existing["asset_id"],
                        "public_mother_eligible": False,
                        "public_mother_code": conflict["code"],
                        "public_mother_detail": conflict["detail"][:200],
                    })
                raise MotherModelAssetConflict(
                    "该权重公共资格已失效：" + conflict["detail"], code=conflict["code"],
                )
        existing = find_asset_by_sha256(data_dir, digest)
        if existing is not None:
            existing_scope = existing.get("algorithm_scope")
            if requested_scope:
                if _same_algorithm_scope(existing_scope, requested_scope):
                    updated = put_asset(data_dir, {
                        "asset_id": existing["asset_id"],
                        "algorithm_scope": requested_scope,
                        "public_mother_eligible": False,
                        "public_mother_code": "PUBLIC_ELIGIBILITY_SCOPED",
                    })
                    return updated, True
                if isinstance(existing_scope, Mapping):
                    raise MotherModelAssetConflict(
                        "该权重已绑定其他算法，不能覆盖原正式作用域")
                raise MotherModelAssetConflict(
                    "该权重已作为公共母模型登记，不能改为算法专属 PT")
            if isinstance(existing_scope, Mapping):
                raise MotherModelAssetConflict(
                    "该权重已登记为算法专属 PT，不能重新登记为公共母模型")
            if not public_eligible:
                updated = put_asset(data_dir, {
                    "asset_id": existing["asset_id"],
                    "public_mother_eligible": False,
                    "public_mother_code": public_code or "PUBLIC_ELIGIBILITY_UNPROVEN",
                    "public_mother_detail": str(public_detail or "")[:200],
                })
                if allow_pending:
                    return updated, True
                raise MotherModelAssetConflict(
                    "该权重当前来源存在冲突，不能恢复公共母模型资格")
            updated = put_asset(data_dir, {
                "asset_id": existing["asset_id"],
                "public_mother_eligible": True,
                "public_mother_code": "",
                "public_mother_detail": "",
                "public_evaluated_at": time.time(),
            })
            return updated, True
        if requested_scope:
            asset = initial_asset(data_dir, path, digest, source=source,
                                  algorithm_scope=requested_scope)
            asset = put_asset(data_dir, {
                "asset_id": asset["asset_id"], "name": path.name,
                "path": str(path.resolve()), "size_bytes": path.stat().st_size,
                "sha256": digest, "source": source,
                "algorithm_scope": requested_scope,
                "public_mother_eligible": False,
                "public_mother_code": "PUBLIC_ELIGIBILITY_SCOPED",
                "public_mother_detail": "算法专属 PT 不属于公共母模型",
                "public_evaluated_at": time.time(),
            })
            return asset, False
        if not public_eligible:
            if allow_pending:
                asset = initial_asset(data_dir, path, digest, source=source)
                asset = put_asset(data_dir, {
                    "asset_id": asset["asset_id"], "name": path.name,
                    "path": str(path.resolve()), "size_bytes": path.stat().st_size,
                    "sha256": digest, "source": source, "algorithm_scope": None,
                    "public_mother_eligible": False,
                    "public_mother_code": public_code or "PUBLIC_ELIGIBILITY_UNPROVEN",
                    "public_mother_detail": str(public_detail or "")[:200],
                    "public_evaluated_at": time.time(),
                })
                return asset, False
            raise MotherModelAssetConflict(
                "无法确认该权重的公共使用资格：" + str(public_detail or "来源不明"))
        asset = initial_asset(data_dir, path, digest, source=source)
        asset = put_asset(data_dir, {
            "asset_id": asset["asset_id"], "name": path.name,
            "path": str(path.resolve()), "size_bytes": path.stat().st_size,
            "sha256": digest, "source": source,
            "algorithm_scope": None,
            "public_mother_eligible": True,
            "public_mother_code": "",
            "public_mother_detail": "",
            "public_evaluated_at": time.time(),
        })
        return asset, False


def claim_discovered_mother_model_asset(
    data_dir: Path, *, path: Path, sha256: str, source: str,
) -> tuple[dict, bool]:
    """Publish a discovered file through the same identity lock as uploads.

    Eligibility is re-evaluated while holding the identity lock, so a scoped
    upload or external business PT that wins the race cannot be overwritten by
    an older discovery snapshot.
    """
    digest = _normalized_sha(sha256)
    if not digest:
        raise MotherModelAssetConflict("模型摘要无效", code="PUBLIC_ELIGIBILITY_UNPROVEN")
    with mother_model_identity_lock(data_dir, digest):
        eligibility = public_mother_model_eligibility(
            data_dir, sha256=digest, size_bytes=path.stat().st_size, source=source,
        )
        existing = find_asset_by_sha256(data_dir, digest)
        if existing is not None:
            if isinstance(existing.get("algorithm_scope"), Mapping):
                raise MotherModelAssetConflict(
                    "该权重已登记为算法专属 PT，不能由扫描登记为公共母模型",
                    code="PUBLIC_ELIGIBILITY_ALGORITHM_SCOPED",
                )
            if not eligibility["eligible"]:
                put_asset(data_dir, {
                    "asset_id": existing["asset_id"],
                    "public_mother_eligible": False,
                    "public_mother_code": str(eligibility.get("code") or "PUBLIC_ELIGIBILITY_UNPROVEN"),
                    "public_mother_detail": str(eligibility.get("detail") or "")[:200],
                })
                raise MotherModelAssetConflict(
                    "该权重当前来源存在冲突，不能恢复公共母模型资格",
                    code=str(eligibility.get("code") or "PUBLIC_ELIGIBILITY_UNPROVEN"),
                )
            return put_asset(data_dir, {
                "asset_id": existing["asset_id"],
                "public_mother_eligible": True,
                "public_mother_code": "",
                "public_mother_detail": str(eligibility.get("detail") or ""),
                "public_evaluated_at": time.time(),
            }), True
        if not eligibility["eligible"]:
            raise MotherModelAssetConflict(
                "该权重不能登记为公共母模型：" + str(eligibility.get("detail") or "来源或身份未通过核对"),
                code=str(eligibility.get("code") or "PUBLIC_ELIGIBILITY_UNPROVEN"),
            )
        asset = initial_asset(data_dir, path, digest, source=source)
        asset = put_asset(data_dir, {
            "asset_id": asset["asset_id"], "name": path.name,
            "path": str(path.resolve()), "size_bytes": path.stat().st_size,
            "sha256": digest, "source": source, "algorithm_scope": None,
            "public_mother_eligible": True, "public_mother_code": "",
            "public_mother_detail": str(eligibility.get("detail") or ""),
            "public_evaluated_at": time.time(),
        })
        return asset, False


def _official_sha256() -> set[str]:
    return {str(value[1]).strip().lower() for value in _OFFICIAL_YOLO11_DETECT.values()}


def _public_invalidation_path(data_dir: Path, sha256: str) -> Path:
    return Path(data_dir) / "models" / "public_identity_invalidations" / f"{sha256}.json"


def public_mother_model_identity_conflict(data_dir: Path, sha256: str) -> dict | None:
    """Return persistent evidence that a public licence was revoked.

    The marker is written before an external business PT is committed, so a
    subsequent training admission cannot rely on a stale boolean even if the
    asset-row update itself failed. Official pinned content is explicitly exempt.
    """
    digest = _normalized_sha(sha256)
    if not digest or digest in _official_sha256():
        return None
    path = _public_invalidation_path(data_dir, digest)
    if not path.exists():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, Mapping):
            raise ValueError("invalid marker")
        return {
            "code": str(value.get("code") or "PUBLIC_ELIGIBILITY_EXTERNAL_PT"),
            "detail": str(value.get("detail") or "该身份已被新畅联业务 PT 占用，公共资格失效"),
        }
    except (OSError, ValueError, TypeError):
        return {
            "code": "PUBLIC_ELIGIBILITY_UNPROVEN",
            "detail": "公共资格失效证据无法读取，已阻断该来源",
        }


def _write_public_invalidation_marker(data_dir: Path, sha256: str, detail: str) -> None:
    path = _public_invalidation_path(data_dir, sha256)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.urandom(8).hex()}.tmp")
    try:
        temporary.write_text(json.dumps({
            "code": "PUBLIC_ELIGIBILITY_EXTERNAL_PT",
            "detail": str(detail or "该身份已被新畅联业务 PT 占用，公共资格失效")[:200],
            "created_at": time.time(),
        }, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def invalidate_public_mother_model_identity(data_dir: Path, sha256: str) -> int:
    """A formal external PT identity revokes an older public qualification.

    Official pinned content identities are explicitly exempt. The persistent
    marker is committed before the external version row, and the asset update
    runs under the same identity lock as upload/scan, so a concurrent claim or
    re-verification cannot restore a conflicting public licence.
    """
    digest = _normalized_sha(sha256)
    if not digest or digest in _official_sha256():
        return 0
    with mother_model_identity_lock(data_dir, digest):
        _write_public_invalidation_marker(
            data_dir, digest,
            "该身份已被新畅联业务 PT 占用，公共资格失效",
        )
        invalidated = 0
        for row in list_assets(data_dir):
            if _normalized_sha(row.get("sha256")) != digest:
                continue
            if row.get("algorithm_scope") or row.get("public_mother_eligible") is not True:
                continue
            put_asset(data_dir, {
                "asset_id": row["asset_id"],
                "public_mother_eligible": False,
                "public_mother_code": "PUBLIC_ELIGIBILITY_EXTERNAL_PT",
                "public_mother_detail": "该身份已被新畅联业务 PT 占用，公共资格失效",
                "public_evaluated_at": time.time(),
            })
            invalidated += 1
        return invalidated


def _resolve_external_local_path(data_dir: Path, value: Any) -> Path | None:
    """Use the same absolute/relative rule as the external download owner."""
    raw = str(value or "").strip()
    if not raw:
        return None
    candidate = Path(raw).expanduser()
    if candidate.is_absolute():
        return candidate
    relative_path = Path(data_dir) / candidate
    if relative_path.is_symlink():
        return None
    resolved = relative_path.resolve()
    try:
        resolved.relative_to(Path(data_dir).resolve())
    except (OSError, ValueError):
        return None
    return resolved


def _external_local_ref(data_dir: Path, path: Path) -> str:
    try:
        return str(path.resolve().relative_to(Path(data_dir).resolve()))
    except (OSError, ValueError):
        return str(path.resolve())


def _external_weight_units(version: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Independent identity evidence for every formal external weight.

    Only persisted SHA fields and locally verified exact byte counts are trusted.
    Remote declarations such as size_mb or arbitrary size strings are not used
    to prove that a weight has different bytes.
    """
    units: list[dict[str, Any]] = []
    for weight in version.get("external_weights") or []:
        if not isinstance(weight, Mapping):
            continue
        shas: set[str] = set()
        for field in ("file_sha256", "local_sha256", "sha256", "artifact_sha256"):
            value = _normalized_sha(weight.get(field))
            if value:
                shas.add(value)
        sizes: set[int] = set()
        for field in ("local_verified_size", "downloaded_size"):
            try:
                size = int(weight.get(field) or 0)
            except (TypeError, ValueError):
                size = 0
            if size > 0:
                sizes.add(size)
        units.append({
            "weight_id": str(weight.get("weight_id") or ""),
            "shas": shas, "sizes": sizes,
            "local_path": str(weight.get("local_path") or "").strip(),
            "ambiguous_sha": len(shas) > 1,
        })
    return units


def _version_job_model_evidence(
    data_dir: Path, project_id: str, version: Mapping[str, Any],
) -> tuple[bool, bool]:
    """Return (job receipt exists, receipt names a produced model).

    The job receipt is the existing persisted training evidence; an unreadable
    receipt is treated as unknown/possibly-produced, not as "no artifact".
    """
    job_id = str(version.get("job_id") or version.get("training_job_id") or "").strip()
    if not job_id:
        return False, False
    path = Path(data_dir) / "projects" / project_id / "jobs" / job_id / "job.json"
    if not path.is_file():
        return False, False
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return True, True
    if not isinstance(payload, Mapping):
        return True, True
    for field in ("verified_models", "best_path", "last_path", "best_model",
                  "last_model", "model_path", "artifact_path"):
        value = payload.get(field)
        if value:
            return True, True
    if payload.get("verified_models") == [] and not any(
        payload.get(field) for field in ("best_path", "last_path", "best_model",
                                         "last_model", "model_path", "artifact_path")
    ):
        # The receipt explicitly recorded that no model was produced.
        return True, False
    artifacts = payload.get("artifacts") or payload.get("outputs")
    if isinstance(artifacts, (list, tuple, Mapping)) and artifacts:
        return True, True
    # A receipt exists but does not prove that no checkpoint was produced.
    return True, True


def _version_original_artifact_units(
    repository: object | None, project_id: str, algorithm_id: str, version_id: str,
) -> tuple[list[dict[str, Any]], bool]:
    """Read every original artifact in the exact version scope.

    ``version_display`` is a paginated UI projection (LIMIT 20), so public
    eligibility must not use it. This uses the repository's complete,
    read-only exact-version query and keeps conversions out of the original-PT
    set. The boolean is a real read failure, not "multiple artifacts".
    """
    if repository is None:
        return [], False
    try:
        rows = repository.version_artifacts(project_id, algorithm_id, version_id)
    except Exception:
        return [], True
    units: list[dict[str, Any]] = []
    for artifact in rows:
        kind = str(artifact.get("artifact_kind") or "").strip().lower()
        target = str(artifact.get("target") or "").strip().lower()
        if kind == "conversion":
            continue
        if kind not in {"original", "model"} and target != "original":
            continue
        metadata = artifact.get("metadata") if isinstance(artifact.get("metadata"), Mapping) else {}
        digest = _normalized_sha(artifact.get("sha256"))
        try:
            size = int(artifact.get("size_bytes") or 0)
        except (TypeError, ValueError):
            size = 0
        units.append({
            "artifact_id": str(artifact.get("artifact_id") or ""),
            "role": str(metadata.get("version_field") or "").strip(),
            "sha256": digest,
            "size_bytes": size,
        })
    return units, False


def _version_main_original_identity(
    repository: object | None, project_id: str, algorithm_id: str, version_id: str,
) -> tuple[tuple[str, int] | None, str]:
    """Identify only the version's formal main checkpoint (stored_path role).

    best/last are legitimate additional original artifacts but are never the
    version-level ``sha256``. A missing/conflicting main record is reported
    explicitly so backfill can fall back only to the official stored_path file
    or refuse, never silently choose last.pt.
    """
    units, read_error = _version_original_artifact_units(
        repository, project_id, algorithm_id, version_id,
    )
    if read_error:
        return None, "artifact_read_error"
    main = [unit for unit in units if unit["role"] == "stored_path"]
    if not main:
        return None, ""
    identities: set[tuple[str, int]] = set()
    for unit in main:
        if not unit["sha256"] or int(unit["size_bytes"]) <= 0:
            return None, "main_artifact_unproven"
        identities.add((unit["sha256"], int(unit["size_bytes"])))
    if len(identities) > 1:
        return None, "main_artifact_conflict"
    return next(iter(identities)), ""


def _project_algorithm_versions(data_dir: Path):
    """Bounded read-only view of every project's algorithm versions.

    The algorithm store is SQLite-backed, so this uses the existing repository
    reader instead of parsing the legacy JSON file. A bound breach is reported
    as ``None`` so eligibility fails closed.
    """
    from .algorithms import list_algorithms

    root = Path(data_dir) / "projects"
    try:
        projects = sorted(path for path in root.iterdir() if path.is_dir())
    except FileNotFoundError:
        return [], 0, 0
    except OSError:
        # An unreadable project root is not "no projects": eligibility must fail
        # closed instead of silently licensing an unknown identity.
        return None, 0, 0
    if len(projects) > _ELIGIBILITY_PROJECT_LIMIT:
        return None, len(projects), 0
    rows: list[tuple[str, dict, dict]] = []
    total = 0
    for project in projects:
        try:
            algorithms = list_algorithms(project / "algorithms.json")
        except Exception:
            # A project that owns an algorithm store but cannot be read makes the
            # identity question unprovable; never treat it as conflict-free.
            if (project / "algorithms.json").exists() or (project / "algorithms.sqlite3").exists():
                return None, len(projects), 0
            continue
        for algorithm in algorithms or []:
            if not isinstance(algorithm, dict):
                continue
            for version in algorithm.get("versions") or []:
                if not isinstance(version, dict):
                    continue
                total += 1
                if total > _ELIGIBILITY_VERSION_LIMIT:
                    return None, len(projects), total
                rows.append((str(project.name), dict(algorithm), dict(version)))
    return rows, len(projects), total


def public_mother_model_eligibility(
    data_dir: Path,
    *,
    sha256: str,
    size_bytes: int,
    source: str,
    algorithm_scope: Mapping[str, Any] | None = None,
    check_artifacts: bool = True,
) -> dict:
    """Decide whether a checkpoint may be a *public* mother model.

    Security verification alone is not a cross-algorithm licence. A checkpoint
    that is the identity of an external (新畅联) business PT or of a training
    artifact produced by any algorithm is never public, even when its bytes were
    copied, re-registered or renamed. Unknown provenance fails closed.
    """
    digest = _normalized_sha(sha256)
    if not digest or int(size_bytes or 0) <= 0:
        return {"eligible": False, "code": "PUBLIC_ELIGIBILITY_UNPROVEN", "detail": "模型身份不完整"}
    if algorithm_scope:
        return {"eligible": False, "code": "PUBLIC_ELIGIBILITY_SCOPED",
                "detail": "算法专属 PT 不属于公共母模型"}
    if str(source or "") not in _PUBLIC_ASSET_SOURCES:
        return {"eligible": False, "code": "PUBLIC_ELIGIBILITY_SOURCE",
                "detail": "来源不是用户上传或本机登记"}
    official = {value[1] for value in _OFFICIAL_YOLO11_DETECT.values()}
    if digest in official:
        return {"eligible": True, "code": "", "detail": "官方发布权重"}
    conflict = public_mother_model_identity_conflict(data_dir, digest)
    if conflict:
        return {"eligible": False, "code": conflict["code"], "detail": conflict["detail"]}

    rows, projects, versions = _project_algorithm_versions(data_dir)
    if rows is None:
        return {"eligible": False, "code": "PUBLIC_ELIGIBILITY_UNPROVEN",
                "detail": "项目或版本数量超出有界核对范围"}
    artifact_repository = None
    try:
        if (Path(data_dir) / "model_artifacts" / "artifacts.sqlite3").is_file():
            from .model_artifacts import ModelArtifactRepository
            artifact_repository = ModelArtifactRepository(data_dir, read_only=True)
    except Exception:
        artifact_repository = None
    hashed = 0
    unproven: list[dict[str, Any]] = []
    for project_id, algorithm, version in rows:
        algorithm_id = str(algorithm.get("id") or "")
        version_id = str(version.get("id") or "")
        pretrained = _normalized_sha(version.get("pretrained_sha256"))
        weight_units = _external_weight_units(version)
        weight_conflict = any(digest in unit["shas"] for unit in weight_units)
        if pretrained == digest or weight_conflict:
            return {"eligible": False, "code": "PUBLIC_ELIGIBILITY_EXTERNAL_PT",
                    "detail": f"与新畅联算法 {algorithm_id} 的业务 PT/权重身份相同"}
        for unit in weight_units:
            if unit["shas"] or unit["ambiguous_sha"] or not unit["local_path"]:
                continue
            candidate = _resolve_external_local_path(data_dir, unit["local_path"])
            if candidate is None:
                continue
            if candidate.is_symlink() or not candidate.is_file():
                unit["local_unreadable"] = True
                continue
            try:
                size = candidate.stat().st_size
            except OSError:
                unit["local_unreadable"] = True
                continue
            if int(size) != int(size_bytes):
                unit["excluded"] = True
                continue
            if hashed >= _ELIGIBILITY_HASH_LIMIT:
                unit["local_unreadable"] = True
                continue
            hashed += 1
            try:
                if _checkpoint_sha256(candidate) == digest:
                    return {"eligible": False, "code": "PUBLIC_ELIGIBILITY_EXTERNAL_PT",
                            "detail": f"与新畅联算法 {algorithm_id} 的外部权重身份相同"}
                unit["excluded"] = True
            except OSError:
                unit["local_unreadable"] = True
        persisted = _normalized_sha(version.get("sha256") or version.get("model_sha256"))
        persisted_different = False
        if persisted:
            if persisted == digest:
                return {"eligible": False, "code": "PUBLIC_ELIGIBILITY_TRAINING_ARTIFACT",
                        "detail": f"与项目 {project_id} 的训练产物身份相同"}
            persisted_different = True

        stored = str(version.get("stored_path") or "").strip()
        candidate = Path(stored) if stored else None
        stored_unknown = False
        stored_different = False
        stored_nonfile = False
        if candidate is not None:
            if candidate.is_symlink():
                stored_unknown = True
            else:
                try:
                    info = candidate.stat()
                except OSError:
                    stored_unknown = True
                else:
                    if not stat.S_ISREG(info.st_mode):
                        stored_nonfile = True
                    elif int(info.st_size) != int(size_bytes):
                        # This file is different, but the same version may still
                        # have other authoritative weights/artifacts to inspect.
                        stored_different = True
                    else:
                        if hashed >= _ELIGIBILITY_HASH_LIMIT:
                            unproven.append({
                                "project_id": project_id, "algorithm_id": algorithm_id,
                                "algorithm_name": str(algorithm.get("name") or ""),
                                "version_id": version_id,
                                "version_name": str(version.get("version_name") or ""),
                                "model_name": str(version.get("model_name") or candidate.name),
                                "reason": "需要核对的历史训练产物超出有界范围",
                            })
                            continue
                        hashed += 1
                        try:
                            if _checkpoint_sha256(candidate) == digest:
                                return {"eligible": False, "code": "PUBLIC_ELIGIBILITY_TRAINING_ARTIFACT",
                                        "detail": f"与项目 {project_id} 的训练产物身份相同"}
                            stored_different = True
                        except OSError:
                            stored_unknown = True

        artifact_units, artifact_read_error = _version_original_artifact_units(
            artifact_repository, project_id, algorithm_id, version_id,
        )
        artifact_different = False
        if artifact_read_error:
            unproven.append({
                "project_id": project_id, "algorithm_id": algorithm_id,
                "algorithm_name": str(algorithm.get("name") or ""),
                "version_id": version_id,
                "version_name": str(version.get("version_name") or ""),
                "model_name": str(version.get("model_name") or ""),
                "reason": "ModelArtifact 身份读取失败，不能视为没有产物",
            })
            continue
        if artifact_units:
            role_identities: dict[str, set[tuple[str, int]]] = {}
            artifact_unknown = False
            for unit in artifact_units:
                if not unit["sha256"] or int(unit["size_bytes"]) <= 0:
                    artifact_unknown = True
                    continue
                if unit["sha256"] == digest:
                    return {"eligible": False, "code": "PUBLIC_ELIGIBILITY_TRAINING_ARTIFACT",
                            "detail": f"与项目 {project_id} 的原始训练产物身份相同"}
                role = unit["role"] or f"artifact:{unit['artifact_id']}"
                role_identities.setdefault(role, set()).add(
                    (unit["sha256"], int(unit["size_bytes"]))
                )
            if artifact_unknown:
                unproven.append({
                    "project_id": project_id, "algorithm_id": algorithm_id,
                    "algorithm_name": str(algorithm.get("name") or ""),
                    "version_id": version_id,
                    "version_name": str(version.get("version_name") or ""),
                    "model_name": str(version.get("model_name") or ""),
                    "reason": "存在缺少可信摘要或精确大小的原始训练产物",
                })
                continue
            if any(len(identities) > 1 for identities in role_identities.values()):
                unproven.append({
                    "project_id": project_id, "algorithm_id": algorithm_id,
                    "algorithm_name": str(algorithm.get("name") or ""),
                    "version_id": version_id,
                    "version_name": str(version.get("version_name") or ""),
                    "model_name": str(version.get("model_name") or ""),
                    "reason": "同一产物身份字段存在互相冲突的摘要",
                })
                continue
            artifact_different = True

        external = bool(
            version.get("pretrained_eligible")
            or str(version.get("model_origin") or "") == "external_import"
            or str(version.get("source_type") or "").upper() in {"EXTERNAL_IMPORT", "EXTERNAL"}
        )
        if external:
            external_unknown = False
            unknown_weight_id = ""
            for unit in weight_units:
                if unit.get("excluded"):
                    continue
                if unit["ambiguous_sha"]:
                    external_unknown = True
                    unknown_weight_id = unit["weight_id"] or unknown_weight_id
                    break
                if unit["shas"]:
                    # A known SHA different from the upload excludes this unit.
                    continue
                if unit["sizes"] and all(size != int(size_bytes) for size in unit["sizes"]):
                    # A locally verified exact byte count proves these bytes are
                    # not this weight. Unverified size_mb/file declarations never do.
                    continue
                if unit.get("local_unreadable"):
                    external_unknown = True
                    unknown_weight_id = unit["weight_id"] or unknown_weight_id
                    break
                external_unknown = True
                unknown_weight_id = unit["weight_id"] or unknown_weight_id
                break
            if external_unknown:
                unproven.append({
                    "project_id": project_id, "algorithm_id": algorithm_id,
                    "algorithm_name": str(algorithm.get("name") or ""),
                    "version_id": version_id,
                    "version_name": str(version.get("version_name") or ""),
                    "model_name": str(version.get("model_name") or ""),
                    "weight_id": unknown_weight_id,
                    "reason": "新畅联存在缺少可信摘要/精确大小的外部权重记录",
                })
                continue
            # All formal weights are excluded by trusted SHA or locally verified
            # exact size. A local training digest/artifact differing also remains
            # a known different identity; neither can be this upload.
            continue

        if persisted_different or artifact_different or stored_different:
            # A trusted persisted digest, original ModelArtifact or real file
            # already proves this version's produced identity is different.
            continue
        if stored_unknown:
            unproven.append({
                "project_id": project_id, "algorithm_id": algorithm_id,
                "algorithm_name": str(algorithm.get("name") or ""),
                "version_id": version_id,
                "version_name": str(version.get("version_name") or ""),
                "model_name": str(version.get("model_name") or ""),
                "reason": "历史训练产物文件无法读取",
            })
            continue
        if stored_nonfile:
            # A directory/device path cannot be the uploaded model; it is not a
            # produced checkpoint either.
            continue
        job_exists, job_model = _version_job_model_evidence(
            data_dir, project_id, version,
        )
        if job_model:
            unproven.append({
                "project_id": project_id, "algorithm_id": algorithm_id,
                "algorithm_name": str(algorithm.get("name") or ""),
                "version_id": version_id,
                "version_name": str(version.get("version_name") or ""),
                "model_name": str(version.get("model_name") or ""),
                "reason": "训练任务回执记录过模型产物，但版本缺少可核对的持久化摘要",
            })
            continue
        if job_exists:
            # The persisted job receipt exists and names no model output.
            continue
        if str(version.get("job_id") or version.get("training_job_id") or "").strip():
            unproven.append({
                "project_id": project_id, "algorithm_id": algorithm_id,
                "algorithm_name": str(algorithm.get("name") or ""),
                "version_id": version_id,
                "version_name": str(version.get("version_name") or ""),
                "model_name": str(version.get("model_name") or ""),
                "reason": "训练任务回执缺失，无法证明没有未核验产物",
            })
            continue
        if stored:
            # A stored path was claimed but is unreadable/missing and there is no
            # job receipt proving no checkpoint exists.
            unproven.append({
                "project_id": project_id, "algorithm_id": algorithm_id,
                "algorithm_name": str(algorithm.get("name") or ""),
                "version_id": version_id,
                "version_name": str(version.get("version_name") or ""),
                "model_name": str(version.get("model_name") or ""),
                "reason": "历史训练产物路径不可读且缺少任务回执",
            })
    if unproven:
        first = unproven[0]
        return {
            "eligible": False, "code": "PUBLIC_ELIGIBILITY_UNPROVEN",
            "detail": (
                f"项目 {first['project_id']} / 算法 {first['algorithm_name'] or first['algorithm_id']} / "
                f"版本 {first['version_name'] or first['version_id']}：{first['reason']}"
            ),
            "unproven_versions": unproven[:20],
        }
    # Another registry row binding these bytes to a specific algorithm is a
    # scope conflict even when its source looks public.
    for row in list_assets(data_dir):
        if row.get("algorithm_scope") and _normalized_sha(row.get("sha256")) == digest:
            return {"eligible": False, "code": "PUBLIC_ELIGIBILITY_ALGORITHM_SCOPED",
                    "detail": "同一权重已登记为其他算法的专属 PT"}
    return {"eligible": True, "code": "", "detail": "",
            "checked_projects": projects, "checked_versions": versions, "hashed_artifacts": hashed}


def _stable_checkpoint_identity(path: Path) -> tuple[str, int]:
    """Hash one immutable snapshot; a concurrent write invalidates the result."""
    before = path.stat()
    digest = _checkpoint_sha256(path)
    after = path.stat()
    if (int(before.st_size) != int(after.st_size)
            or int(getattr(before, "st_mtime_ns", 0)) != int(getattr(after, "st_mtime_ns", 0))):
        raise MotherModelDiscoveryError(409, "文件在计算摘要期间发生变化，请重试")
    return digest, int(after.st_size)


def _version_still_matches(
    repository: object, algorithm_id: str, version_id: str,
    version: Mapping[str, Any], fields: tuple[str, ...],
) -> bool:
    fresh_algorithm = repository.read_one(algorithm_id)  # type: ignore[attr-defined]
    fresh = next((
        row for row in (fresh_algorithm or {}).get("versions") or []
        if str(row.get("id") or "") == str(version_id)
    ), None)
    if not isinstance(fresh, Mapping):
        return False
    return all(str(fresh.get(field)) == str(version.get(field)) for field in fields)


def backfill_version_artifact_digest(
    data_dir: Path, *, project_id: str, algorithm_id: str, version_id: str,
) -> dict:
    """Persist an existing version's real artifact digest/size idempotently.

    Evidence priority:
    * a registered original ModelArtifact bound to this exact version;
    * for a local version, only its official stored_path file;
    * for an external version, only its recorded pretrained_model_path, and the
      external pretrained_sha256/pretrained_size_bytes fields are updated, not
      the local training-artifact fields.

    best_path/last_path are never guessed as the version artifact. Existing
    trusted digests are never overwritten. The read/hash/patch window is guarded
    by the same version-scoped file lock and the algorithm repository.
    """
    for value in (project_id, algorithm_id, version_id):
        if not value or Path(value).name != value or ".." in value:
            raise MotherModelDiscoveryError(422, "项目、算法或版本编号无效")
    from .algorithm_repository import open_algorithm_repository

    project_root = Path(data_dir) / "projects" / project_id
    algorithms_path = project_root / "algorithms.json"
    lock_path = project_root / "algorithms" / f".version-digest-{version_id}.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(lock_path), timeout=30):
        repository = open_algorithm_repository(algorithms_path)
        algorithm = repository.read_one(algorithm_id)
        if not algorithm:
            raise MotherModelDiscoveryError(404, "算法不存在")
        version = next((row for row in algorithm.get("versions") or []
                        if str(row.get("id") or "") == version_id), None)
        if not isinstance(version, Mapping):
            raise MotherModelDiscoveryError(404, "算法版本不存在")
        source_type = str(version.get("source_type") or "").upper()
        external = bool(
            version.get("pretrained_eligible")
            or str(version.get("model_origin") or "") == "external_import"
            or source_type in {"EXTERNAL_IMPORT", "EXTERNAL"}
        )
        if external:
            weights = [dict(weight) for weight in (version.get("external_weights") or [])
                       if isinstance(weight, Mapping)]
            existing_sha = _normalized_sha(version.get("pretrained_sha256"))
            try:
                existing_size = int(version.get("pretrained_size_bytes") or 0)
            except (TypeError, ValueError):
                existing_size = 0
            raw = str(version.get("pretrained_model_path") or "").strip()
            candidate = Path(raw) if raw else None
            if candidate is None or candidate.is_symlink() or not candidate.is_file():
                if existing_sha and existing_size > 0 and not any(
                    unit["ambiguous_sha"] or (not unit["shas"] and not unit["sizes"])
                    for unit in _external_weight_units(version)
                ):
                    return {"ok": True, "changed": False,
                            "identity_kind": "external_pretrained",
                            "project_id": project_id, "algorithm_id": algorithm_id,
                            "version_id": version_id, "sha256": existing_sha,
                            "size_bytes": existing_size}
                raise MotherModelDiscoveryError(
                    409, "该新畅联版本没有可核对的正式 pretrained_model_path 文件，无法补齐",
                )
            if not weights:
                raise MotherModelDiscoveryError(
                    409, "该新畅联版本没有正式 external_weights 权重记录，不能把文件摘要写入版本级身份",
                )
            source_weight_id = str(version.get("pretrained_source_weight_id") or "").strip()
            candidate_resolved = candidate.resolve()
            bound = [
                weight for weight in weights
                if str(weight.get("weight_id") or "") == source_weight_id
            ] if source_weight_id else []
            if not bound:
                bound = [
                    weight for weight in weights
                    if _resolve_external_local_path(data_dir, weight.get("local_path")) is not None
                    and _resolve_external_local_path(data_dir, weight.get("local_path")).resolve()
                        == candidate_resolved
                ]
            if len(bound) != 1:
                raise MotherModelDiscoveryError(
                    409, "无法把该文件唯一绑定到本版本的某个正式外部权重，拒绝补齐",
                )
            weight = bound[0]
            sha256, size_bytes = _stable_checkpoint_identity(candidate)
            known_weight_shas = {
                _normalized_sha(weight.get(field))
                for field in ("file_sha256", "local_sha256", "sha256", "artifact_sha256")
            } - {""}
            if len(known_weight_shas) > 1:
                raise MotherModelDiscoveryError(
                    409, "外部权重存在多个互相冲突的可信摘要，禁止用单一文件覆盖，请重新核验",
                )
            if known_weight_shas and sha256 not in known_weight_shas:
                raise MotherModelDiscoveryError(
                    409, "外部权重已有可信摘要与当前文件不一致，拒绝覆盖，请重新下载核验",
                )
            try:
                verified_size = int(weight.get("local_verified_size") or 0)
            except (TypeError, ValueError):
                verified_size = 0
            if verified_size > 0 and verified_size != int(size_bytes):
                raise MotherModelDiscoveryError(
                    409, "外部权重已核验大小与当前文件不一致，拒绝覆盖",
                )
            if existing_sha and existing_sha != sha256:
                raise MotherModelDiscoveryError(
                    409, "已有外部 PT 摘要与当前文件不一致，拒绝覆盖，请重新核验该权重",
                )
            weight.update({
                "local_path": _external_local_ref(data_dir, candidate_resolved),
                "local_sha256": sha256,
                "local_verified_size": int(size_bytes),
                "local_verified_mtime_ns": candidate.stat().st_mtime_ns,
            })
            if not _version_still_matches(
                repository, algorithm_id, version_id, version,
                ("pretrained_sha256", "pretrained_size_bytes", "pretrained_model_path",
                 "external_weights", "pretrained_source_weight_id"),
            ):
                raise MotherModelDiscoveryError(409, "版本在补齐期间发生变化，请重试",)
            patched = repository.patch_version(algorithm_id, version_id, {
                "pretrained_sha256": sha256,
                "pretrained_size_bytes": int(size_bytes),
                "pretrained_model_path": str(candidate_resolved),
                "external_weights": weights,
            }, now=datetime.now(timezone.utc).isoformat(), expected={
                field: version.get(field) for field in (
                    "pretrained_sha256", "pretrained_size_bytes", "pretrained_model_path",
                    "external_weights", "pretrained_source_weight_id",
                )
            })
            return {"ok": True, "changed": True, "identity_kind": "external_weight",
                    "project_id": project_id, "algorithm_id": algorithm_id,
                    "version_id": version_id, "weight_id": str(weight.get("weight_id") or ""),
                    "sha256": sha256, "size_bytes": int(size_bytes), "version": patched}

        existing_sha = _normalized_sha(version.get("sha256") or version.get("model_sha256"))
        try:
            existing_size = int(version.get("size_bytes") or 0)
        except (TypeError, ValueError):
            existing_size = 0
        if existing_sha and existing_size > 0:
            return {"ok": True, "changed": False, "identity_kind": "local_artifact",
                    "project_id": project_id, "algorithm_id": algorithm_id,
                    "version_id": version_id, "sha256": existing_sha,
                    "size_bytes": existing_size}

        artifact_repository = None
        try:
            if (Path(data_dir) / "model_artifacts" / "artifacts.sqlite3").is_file():
                from .model_artifacts import ModelArtifactRepository
                artifact_repository = ModelArtifactRepository(data_dir, read_only=True)
        except Exception:
            artifact_repository = None
        identity, identity_reason = _version_main_original_identity(
            artifact_repository, project_id, algorithm_id, version_id,
        )
        if identity_reason:
            message = {
                "artifact_read_error": "ModelArtifact 身份读取失败，不能按没有产物处理",
                "main_artifact_unproven": "正式主权重记录缺少可信摘要或精确大小，无法补齐",
                "main_artifact_conflict": "正式主权重记录存在多个互相冲突的身份，无法补齐",
            }.get(identity_reason, "无法唯一确定正式主权重身份")
            raise MotherModelDiscoveryError(409, message)
        if identity is not None:
            sha256, size_bytes = identity
            identity_kind = "original_model_artifact"
        else:
            raw = str(version.get("stored_path") or "").strip()
            candidate = Path(raw) if raw else None
            if candidate is None or candidate.is_symlink() or not candidate.is_file():
                raise MotherModelDiscoveryError(
                    409, "该版本没有官方 stored_path 文件或 original ModelArtifact，无法补齐",
                )
            try:
                resolved_candidate = candidate.resolve()
                resolved_candidate.relative_to(project_root.resolve())
            except (OSError, ValueError) as error:
                raise MotherModelDiscoveryError(
                    409, "stored_path 不属于目标项目，拒绝补齐",
                ) from error
            allowed_roots = [(project_root / "algorithms" / algorithm_id).resolve()]
            job_id = str(version.get("job_id") or version.get("training_job_id") or "").strip()
            if job_id:
                allowed_roots.append((project_root / "jobs" / job_id).resolve())
            if not any(resolved_candidate == root or root in resolved_candidate.parents
                       for root in allowed_roots):
                raise MotherModelDiscoveryError(
                    409, "stored_path 未绑定到该算法或该训练任务，拒绝补齐",
                )
            sha256, size_bytes = _stable_checkpoint_identity(candidate)
            identity_kind = "stored_path_file"
        if existing_sha and existing_sha != sha256:
            raise MotherModelDiscoveryError(
                409, "已有版本摘要与当前正式产物不一致，拒绝覆盖，请重新核验",
            )
        if existing_size > 0 and existing_size != int(size_bytes):
            raise MotherModelDiscoveryError(
                409, "已有版本大小与当前正式产物不一致，拒绝覆盖，请重新核验",
            )
        if not _version_still_matches(
            repository, algorithm_id, version_id, version,
            ("sha256", "model_sha256", "size_bytes", "stored_path",
             "pretrained_sha256", "pretrained_size_bytes", "pretrained_model_path"),
        ):
            raise MotherModelDiscoveryError(409, "版本在补齐期间发生变化，请重试")
        patched = repository.patch_version(algorithm_id, version_id, {
            "sha256": sha256,
            "model_sha256": sha256,
            "size_bytes": int(size_bytes),
            "size_mb": round(int(size_bytes) / (1024 * 1024), 6),
        }, now=datetime.now(timezone.utc).isoformat(), expected={
            field: version.get(field) for field in (
                "sha256", "model_sha256", "size_bytes", "stored_path",
                "pretrained_sha256", "pretrained_size_bytes", "pretrained_model_path",
            )
        })
        return {"ok": True, "changed": True, "identity_kind": identity_kind,
                "project_id": project_id, "algorithm_id": algorithm_id,
                "version_id": version_id, "sha256": sha256,
                "size_bytes": int(size_bytes), "version": patched}


def public_mother_model_selection(data_dir: Path, asset_id: str) -> dict | None:
    """Verified, trainable and explicitly public; never inferred from FOUND."""
    row = get_asset(data_dir, asset_id)
    if not row or row.get("public_mother_eligible") is not True:
        return None
    return asset_selection(data_dir, asset_id)


def algorithm_scoped_model_selection(
    data_dir: Path, asset_id: str, *, project_id: str, algorithm_id: str,
) -> dict | None:
    """Verified, trainable and scoped to exactly this project+algorithm."""
    row = get_asset(data_dir, asset_id)
    scope = row.get("algorithm_scope") if isinstance(row, dict) else None
    if not isinstance(scope, Mapping):
        return None
    if str(scope.get("project_id") or "") != str(project_id) or str(scope.get("algorithm_id") or "") != str(algorithm_id):
        return None
    return asset_selection(data_dir, asset_id)


def initial_asset(
    data_dir: Path,
    path: Path,
    sha256: str,
    *,
    source: str = "upload",
    algorithm_scope: Mapping[str, Any] | None = None,
) -> dict:
    asset_id = "pt_" + sha256[:24]
    existing = get_asset(data_dir, asset_id)
    if existing:
        return existing
    return put_asset(data_dir, {
        "asset_id": asset_id,
        "name": path.name,
        "sha256": sha256,
        "size_bytes": path.stat().st_size,
        "path": str(path.resolve()),
        "source": source,
        "algorithm_scope": dict(algorithm_scope) if algorithm_scope else None,
        "public_mother_eligible": False,
        "node_locations": [{"node_id": "controller", "state": "PRESENT", "sha256": sha256}],
        "validation_status": "UNVERIFIED",
        "trainable": False,
        "inference_compatible": False,
        "names": [],
        "task": "unknown",
        "framework": "unknown",
        "created_at": time.time(),
    }, create_only=True)


class MotherModelDiscoveryError(ValueError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _file_snapshot(info: os.stat_result) -> dict[str, int]:
    return {
        "size_bytes": info.st_size, "modified_ns": info.st_mtime_ns, "changed_ns": info.st_ctime_ns,
        "device": info.st_dev, "inode": info.st_ino,
    }


def import_discovered_asset(data_dir: Path, candidate: dict, *, verify_official: bool) -> dict:
    """Copy one server-owned discovery result into the existing asset registry."""
    source = Path(candidate["path"])
    try:
        info = source.lstat()
        if (not stat.S_ISREG(info.st_mode) or source.resolve(strict=True) != source
                or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)):
            raise MotherModelDiscoveryError(409, "发现的母模型已移动或不是普通文件，请重新扫描")
    except (OSError, RuntimeError) as error:
        raise MotherModelDiscoveryError(409, "发现的母模型无法读取，请重新扫描") from error
    snapshot = _file_snapshot(info)
    if not 1024 <= info.st_size <= 1024**3 or candidate.get("size_bytes") != info.st_size:
        raise MotherModelDiscoveryError(409, "模型大小已变化或超出 1GiB 限制，请重新扫描")
    if any(key in candidate and candidate[key] != value for key, value in snapshot.items()):
        raise MotherModelDiscoveryError(409, "扫描后模型内容已变化，请重新扫描")

    root = Path(data_dir) / "models"
    root.mkdir(parents=True, exist_ok=True)
    temporary = root / f".{os.urandom(16).hex()}.discovered-model"
    digest = hashlib.sha256()
    copied = 0
    try:
        with source.open("rb") as reader, temporary.open("xb") as writer:
            opened = _file_snapshot(os.fstat(reader.fileno()))
            # Windows reports creation time for lstat and may report change time for fstat.
            compared = {key: value for key, value in opened.items() if os.name != "nt" or key != "changed_ns"}
            if any(snapshot[key] != value for key, value in compared.items()):
                raise MotherModelDiscoveryError(409, "扫描后模型内容已变化，请重新扫描")
            while chunk := reader.read(4 * 1024 * 1024):
                copied += len(chunk)
                if copied > 1024**3:
                    raise MotherModelDiscoveryError(413, "发现的母模型超过 1GiB")
                digest.update(chunk)
                writer.write(chunk)
            writer.flush()
            os.fsync(writer.fileno())
            if (copied != info.st_size or _file_snapshot(os.fstat(reader.fileno())) != opened
                    or _file_snapshot(source.lstat()) != snapshot or source.resolve(strict=True) != source):
                raise MotherModelDiscoveryError(409, "扫描后模型内容已变化，请重新扫描")

        sha256 = digest.hexdigest()
        suffix = sha256[:16]
        destination = root / f"discovered-{suffix}.pt"
        with FileLock(str(root / f".discovered-{suffix}.lock"), timeout=30):
            reused = destination.exists()
            if reused:
                if destination.is_symlink() or destination.stat().st_size != copied:
                    raise MotherModelDiscoveryError(409, "已存在同名但内容不同的母模型")
                with destination.open("rb") as stream:
                    existing_digest = hashlib.sha256()
                    while chunk := stream.read(4 * 1024 * 1024):
                        existing_digest.update(chunk)
                    if existing_digest.hexdigest() != sha256:
                        raise MotherModelDiscoveryError(409, "已存在同名但内容不同的母模型")
            else:
                os.replace(temporary, destination)
            try:
                asset, idempotent = claim_discovered_mother_model_asset(
                    data_dir, path=destination, sha256=sha256, source="controller_discovery",
                )
            except MotherModelAssetConflict as error:
                destination_referenced = any(
                    row.get("path") and Path(str(row["path"])).resolve() == destination.resolve()
                    for row in list_assets(data_dir)
                )
                if not destination_referenced:
                    destination.unlink(missing_ok=True)
                raise MotherModelDiscoveryError(409, str(error)) from error
            if (idempotent and Path(str(asset.get("path") or "")).resolve() != destination.resolve()):
                destination.unlink(missing_ok=True)
            origin = candidate.get("candidate_id")
            if origin and origin not in asset.get("discovery_origins", []):
                asset = put_asset(data_dir, {"asset_id": asset["asset_id"],
                                             "discovery_name": asset.get("discovery_name") or source.name,
                                             "discovery_origins": [*asset.get("discovery_origins", []), origin]})
            if verify_official and Path(asset["path"]) == destination.resolve():
                official = verify_trusted_official_checkpoint(destination, release_name=source.name)
                if official:
                    asset = put_asset(data_dir, {"asset_id": asset["asset_id"], "name": source.name, **official,
                                                 "verified_at": time.time(), "verified_mtime_ns": destination.stat().st_mtime_ns})
        return {"ok": True, "reused": reused or idempotent, "asset_id": asset["asset_id"],
                "validation_status": asset["validation_status"], "sha256": sha256}
    except Timeout as error:
        raise MotherModelDiscoveryError(409, "模型正在登记，请稍后重试") from error
    except OSError as error:
        raise MotherModelDiscoveryError(409, "母模型读取或保存失败，请检查文件后重试") from error
    finally:
        temporary.unlink(missing_ok=True)


def _check_torch_container(path: Path) -> tuple[bool, str]:
    """Only structural validation; never execute a pickle payload."""
    if not path.is_file() or path.suffix.lower() != ".pt" or path.stat().st_size < 1024:
        return False, "PT_FILE_INVALID"
    if not zipfile.is_zipfile(path):
        return False, "PT_ARCHIVE_UNSUPPORTED"
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            if len(infos) > 200_000 or not any(i.filename.endswith("/data.pkl") for i in infos):
                return False, "PT_CHECKPOINT_STRUCTURE_INVALID"
            if any(i.file_size > 100 * 1024 * 1024 for i in infos if i.filename.endswith("/data.pkl")):
                return False, "PT_PICKLE_TOO_LARGE"
    except (OSError, ValueError, zipfile.BadZipFile):
        return False, "PT_ARCHIVE_CORRUPT"
    return True, ""


def verify_trusted_official_checkpoint(path: Path, *, release_name: str = "") -> dict | None:
    """Verify a pinned official release by bytes, without importing Torch.

    Unknown or modified weights return None and must retain the existing
    sandbox-only route. Never infer trust from a YOLO-looking filename.
    """
    expected = _OFFICIAL_YOLO11_DETECT.get((release_name or path.name).lower())
    if not expected or path.is_symlink() or not path.is_file():
        return None
    expected_size, expected_sha = expected
    if path.stat().st_size != expected_size:
        return None
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != expected_sha:
            return None
        structurally_valid, _ = _check_torch_container(path)
        if not structurally_valid:
            return None
    except (OSError, ValueError):
        return None
    return {
        "validation_status": "VERIFIED", "validation_error": "", "trainable": True,
        "inference_compatible": True, "framework": "ultralytics", "task": "detect",
        "names": list(_COCO80_NAMES), "nc": len(_COCO80_NAMES),
        "architecture": "DetectionModel", "verification_method": "official_release_sha256",
        "official_release": "ultralytics/assets:v8.4.0",
    }


def verify_checkpoint_in_sandbox(path: Path, *, python_executable: str | None = None) -> dict:
    """Load YOLO solely in a no-network, read-only, unprivileged bubblewrap guest.

    Absence of working namespaces is an explicit stop, never a fallback to
    ``torch.load(weights_only=False)`` in the control service.
    """
    valid, reason = _check_torch_container(path)
    if not valid:
        return {"validation_status": "INVALID", "validation_error": reason, "trainable": False}
    environment = verifier_environment_status(python_executable=python_executable)
    if environment["status"] != "CONFIGURED":
        return {"validation_status": "SANDBOX_UNAVAILABLE", "validation_error": environment["code"], "trainable": False}
    wrapper = shutil.which("bwrap")
    # Keep the venv/bin/python symlink path: resolving it to /usr/bin/python
    # would silently discard the virtualenv's site-packages and pyvenv.cfg.
    python = Path(os.path.abspath(python_executable or os.environ.get("MC_MOTHER_MODEL_VERIFY_PYTHON") or sys.executable))
    probe = '''import json,sys,resource
resource.setrlimit(resource.RLIMIT_CPU,(55,60))
resource.setrlimit(resource.RLIMIT_AS,(16*1024**3,16*1024**3))
try:
 from ultralytics import YOLO
except Exception:
 print("MODEL_PROBE_ENV:PT_VERIFY_DEPENDENCY_MISSING")
 sys.exit(44)
model=YOLO(sys.argv[1])
names=model.names or {}
if isinstance(names,dict): names=[str(names[k]) for k in sorted(names,key=lambda k:int(k))]
else: names=list(map(str,names))
task=str(getattr(model,"task", "unknown"))
architecture=type(model.model).__name__
print("MODEL_PROBE_JSON:"+json.dumps({"task":task,"names":names,"nc":len(names),"architecture":architecture,"framework":"ultralytics"}))
'''
    plan = _sandbox_mount_plan(Path("/"))
    if not plan["ok"]:
        return {"validation_status": "SANDBOX_UNAVAILABLE", "validation_error": plan["code"], "trainable": False}
    command = _sandbox_command(
        wrapper=wrapper, python=python, model_path=path.resolve(), probe=probe, plan=plan,
    )
    # The mask decision and the launch must agree. Re-inspect immediately before
    # exec so a path that appeared (or changed kind) in between fails closed
    # instead of being exposed through the read-only root bind.
    confirmed = _sandbox_mount_plan(Path("/"))
    if not confirmed["ok"]:
        return {"validation_status": "SANDBOX_UNAVAILABLE", "validation_error": confirmed["code"], "trainable": False}
    if confirmed["signature"] != plan["signature"]:
        return {"validation_status": "SANDBOX_UNAVAILABLE",
                "validation_error": "PT_SANDBOX_MOUNT_STATE_CHANGED", "trainable": False}
    try:
        returncode, stdout, stderr = _run_bounded_probe(command)
    except subprocess.TimeoutExpired:
        return {"validation_status": "FAILED", "validation_error": "PT_VERIFY_TIMEOUT", "trainable": False}
    except OverflowError:
        return {"validation_status": "FAILED", "validation_error": "PT_VERIFY_OUTPUT_LIMIT", "trainable": False}
    except OSError:
        return {"validation_status": "SANDBOX_UNAVAILABLE", "validation_error": "PT_SANDBOX_NOT_EXECUTABLE", "trainable": False}
    if returncode:
        status, error = _sandbox_failure(returncode, stdout, stderr)
        return {"validation_status": status, "validation_error": error, "trainable": False}
    lines = [line.removeprefix("MODEL_PROBE_JSON:") for line in stdout.splitlines() if line.startswith("MODEL_PROBE_JSON:")]
    try:
        meta = json.loads(lines[-1])
        names = meta["names"]
        if not isinstance(names, list) or len(names) != meta["nc"] or not all(isinstance(s, str) for s in names):
            raise ValueError("invalid class list")
        if meta.get("task") != "detect" or not names or len(names) > 10_000:
            return {**meta, "validation_status": "INCOMPATIBLE", "validation_error": "PT_TASK_NOT_DETECT", "trainable": False}
        return {**meta, "validation_status": "VERIFIED", "validation_error": "", "trainable": True}
    except (ValueError, TypeError, KeyError, IndexError):
        return {"validation_status": "INVALID", "validation_error": "PT_PROBE_OUTPUT_INVALID", "trainable": False}


def _checkpoint_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(4 * 1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def verify_registered_asset(data_dir: Path, asset_id: str, *, background: bool = False) -> dict:
    """Run the same fenced probe for the existing HTTP action and batch worker."""
    if not re.fullmatch(r"pt_[0-9a-f]{24}", asset_id):
        raise MotherModelDiscoveryError(422, "母模型资产编号格式不正确")
    asset = get_asset(data_dir, asset_id)
    if not asset:
        raise MotherModelDiscoveryError(404, "母模型资产不存在")
    path = Path(str(asset.get("path") or ""))
    if path.is_symlink() or not path.is_file() or path.stat().st_size != asset.get("size_bytes"):
        raise MotherModelDiscoveryError(409, "母模型文件已丢失或大小变化，请重新上传")
    lock = FileLock(str(Path(data_dir) / "models" / f".{asset_id}.verify.lock"), timeout=0, thread_local=False)
    try:
        lock.acquire(timeout=0)
    except Timeout:
        return {"accepted": True, "asset_id": asset_id, "validation_status": "CHECKING", "deduplicated": True}

    changed = {"validation_status": "INVALID", "validation_error": "PT_SHA256_CHANGED", "trainable": False}

    def run_probe():
        try:
            before = _file_snapshot(path.lstat())
            if path.is_symlink() or _checkpoint_sha256(path) != asset["sha256"]:
                result = changed
            else:
                release_name = str(asset.get("discovery_name") or asset.get("name") or "")
                result = verify_trusted_official_checkpoint(path, release_name=release_name) or verify_checkpoint_in_sandbox(path)
                if (path.is_symlink() or _checkpoint_sha256(path) != asset["sha256"]
                        or _file_snapshot(path.lstat()) != before):
                    result = changed
                else:
                    result = {**result, "verified_at": time.time(), "verified_mtime_ns": before["modified_ns"]}
                    if result.get("validation_status") == "VERIFIED":
                        scope = asset.get("algorithm_scope")
                        if isinstance(scope, Mapping):
                            result.update(
                                public_mother_eligible=False,
                                public_mother_code="PUBLIC_ELIGIBILITY_SCOPED",
                                public_mother_detail="算法专属 PT 不属于公共母模型",
                                public_evaluated_at=time.time(),
                            )
                        else:
                            try:
                                eligibility = public_mother_model_eligibility(
                                    data_dir,
                                    sha256=str(asset.get("sha256") or ""),
                                    size_bytes=int(asset.get("size_bytes") or 0),
                                    source=str(asset.get("source") or ""),
                                )
                            except Exception:
                                eligibility = {"eligible": False,
                                               "code": "PUBLIC_ELIGIBILITY_UNPROVEN",
                                               "detail": "来源核对失败"}
                            result.update(
                                public_mother_eligible=bool(eligibility.get("eligible")),
                                public_mother_code=str(eligibility.get("code") or ""),
                                public_mother_detail=str(eligibility.get("detail") or "")[:200],
                                public_evaluated_at=time.time(),
                            )
            with mother_model_identity_lock(data_dir, asset["sha256"]):
                if result.get("public_mother_eligible") is True:
                    conflict = public_mother_model_identity_conflict(
                        data_dir, str(asset.get("sha256") or ""),
                    )
                    if conflict:
                        result = {
                            **result,
                            "public_mother_eligible": False,
                            "public_mother_code": conflict["code"],
                            "public_mother_detail": conflict["detail"][:200],
                        }
                return put_asset(data_dir, {"asset_id": asset_id, **result})
        except Exception:
            logging.getLogger(__name__).exception("Mother model sandbox probe failed for asset %s", asset_id)
            return put_asset(data_dir, {"asset_id": asset_id, "validation_status": "FAILED", "trainable": False,
                                        "validation_error": "PT_PROBE_FAILED"})
        finally:
            lock.release()

    try:
        put_asset(data_dir, {"asset_id": asset_id, "validation_status": "CHECKING", "trainable": False,
                             "validation_started_at": time.time()})
        if not background:
            return run_probe()
        threading.Thread(target=run_probe, name=f"mother-model-verify-{asset_id}", daemon=True).start()
    except BaseException:
        if lock.is_locked:
            lock.release()
        raise
    return {"accepted": True, "asset_id": asset_id, "validation_status": "CHECKING"}


def asset_selection(data_dir: Path, asset_id: str) -> dict | None:
    row = get_asset(data_dir, asset_id)
    if not row or row.get("validation_status") != "VERIFIED" or row.get("trainable") is not True:
        return None
    path = Path(str(row.get("path") or ""))
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size != row.get("size_bytes"):
            return None
        return row if _checkpoint_sha256(path) == row.get("sha256") else None
    except OSError:
        return None
