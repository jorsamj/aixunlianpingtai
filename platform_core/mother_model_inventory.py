"""Bounded, read-only `.pt` inventory for existing service-node heartbeats.

Discovery is *not* checkpoint validation: neither a filename nor a heartbeat is
evidence that a remote model can be loaded, transferred, or trained.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping


MAX_MODEL_RESULTS = 64
MAX_SCAN_DIRECTORIES = 1500
MAX_SCAN_ENTRIES = 20000
MAX_SCAN_DEPTH = 5
MAX_MODEL_BYTES = 1024 * 1024 * 1024
MAX_REPORTED_PATH_LENGTH = 600


_ROOT_LIMIT = 8
_DIAGNOSTIC_LIMIT = 16
_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
_SCAN_DIAGNOSTICS = {
    "DIRECTORY_MISSING": "目录不存在",
    "DIRECTORY_UNSAFE": "目录超出扫描边界",
    "PERMISSION_DENIED": "扫描进程没有读取权限",
    "IO_ERROR": "目录或文件读取失败",
    "SCAN_LIMIT_REACHED": "达到安全扫描上限",
    "SCAN_TIMEOUT": "扫描超时",
}
_SCAN_STATUS = {
    "NOT_CONFIGURED": "尚未配置模型扫描目录",
    "NOT_REPORTED": "Agent 尚未上报模型清单",
    "SCANNING": "正在扫描授权目录",
    "COMPLETED": "扫描完成",
    "PARTIAL": "扫描部分完成",
    "FAILED": "扫描失败",
    "OFFLINE": "Agent 离线，显示最近上报的清单",
}


def _link_like(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & _REPARSE_POINT)


def _error_code(error: OSError) -> str:
    if isinstance(error, PermissionError):
        return "PERMISSION_DENIED"
    if isinstance(error, (FileNotFoundError, NotADirectoryError)):
        return "DIRECTORY_MISSING"
    return "IO_ERROR"


def resolve_controller_scan_roots(data_dir: Path, selected: Iterable[str]) -> list[str]:
    """Authorize controller imports against configured directories without probing them."""
    platform_root = Path(os.path.abspath(data_dir))
    managed = platform_root / "models"
    configured = [managed, *(Path(value.strip()).expanduser() for value in
                             os.environ.get("MC_MOTHER_MODEL_IMPORT_ROOTS", "").split(os.pathsep) if value.strip())]
    allowed = [Path(os.path.abspath(path)) for path in configured if path.is_absolute()]
    values = list(selected) or [str(managed)]
    if len(values) > _ROOT_LIMIT:
        raise ValueError("母模型扫描目录超出上限")
    roots = []
    for value in values:
        path = Path(value).expanduser()
        if not path.is_absolute() or ".." in path.parts:
            raise ValueError("母模型扫描需要绝对目录路径")
        path = Path(os.path.abspath(path))
        if path == path.parent or not any(path.is_relative_to(parent) for parent in allowed):
            raise ValueError("目录不在管理端配置的母模型导入范围内")
        if ((path.is_relative_to(platform_root) and not path.is_relative_to(managed))
                or platform_root.is_relative_to(path)):
            raise ValueError("导入目录不能包含平台任务、项目数据或缓存")
        if path not in roots:
            roots.append(path)
    return [str(path) for path in roots]


def scan_mother_models(
    roots: Iterable[str | Path],
    *,
    max_models: int = MAX_MODEL_RESULTS,
    max_dirs: int = MAX_SCAN_DIRECTORIES,
    max_depth: int = MAX_SCAN_DEPTH,
    max_seconds: float = 12.0,
    excluded_paths: Iterable[str] = (),
) -> dict[str, Any]:
    """Collect bounded filesystem facts for explicitly configured model roots."""
    result: dict[str, Any] = {
        "status": "NOT_CONFIGURED",
        "scanned_at": datetime.now(timezone.utc).isoformat(),
        "roots": [],
        "items": [],
        "scanned_dirs": 0,
        "scanned_entries": 0,
        "skipped_entries": 0,
        "permission_errors": 0,
        "io_errors": 0,
        "diagnostics": [],
        "truncated": False,
    }

    def diagnose(code: str, path: Path | None = None) -> None:
        if code == "PERMISSION_DENIED":
            result["permission_errors"] += 1
        elif code == "IO_ERROR":
            result["io_errors"] += 1
        if len(result["diagnostics"]) < _DIAGNOSTIC_LIMIT:
            result["diagnostics"].append({"code": code, "path": str(path or "")[:MAX_REPORTED_PATH_LENGTH]})

    def finish() -> dict[str, Any]:
        if result["diagnostics"]:
            result["status"] = "PARTIAL" if result["items"] or scanned_roots else "FAILED"
        elif result["roots"]:
            result["status"] = "COMPLETED"
        return result

    def limited(code: str, path: Path | None = None) -> dict[str, Any]:
        result["truncated"] = True
        diagnose(code, path)
        return finish()

    start = time.monotonic()
    deadline = start + max(0.0, float(max_seconds))
    model_limit = max(1, min(int(max_models), MAX_MODEL_RESULTS))
    dir_limit = max(1, min(int(max_dirs), MAX_SCAN_DIRECTORIES))
    depth_limit = max(0, min(int(max_depth), MAX_SCAN_DEPTH))
    root_paths: set[str] = set()
    visited: set[tuple[int, int] | str] = set()
    found: set[tuple[int, int] | str] = set()
    excluded = {os.path.normcase(path) for path in excluded_paths}
    scanned_roots = 0
    for position, item in enumerate(roots):
        if position >= _ROOT_LIMIT:
            return limited("SCAN_LIMIT_REACHED")
        if not str(item).strip():
            continue
        candidate = Path(str(item)).expanduser()
        try:
            info = candidate.lstat()
            if _link_like(info) or not stat.S_ISDIR(info.st_mode):
                diagnose("DIRECTORY_UNSAFE", candidate)
                continue
            root = candidate.resolve(strict=True)
            if (root == root.parent or len(str(root)) > MAX_REPORTED_PATH_LENGTH
                    or os.path.normcase(os.path.abspath(candidate)) != os.path.normcase(str(root))):
                diagnose("DIRECTORY_UNSAFE", candidate)
                continue
        except (OSError, RuntimeError) as error:
            diagnose(_error_code(error) if isinstance(error, OSError) else "DIRECTORY_UNSAFE", candidate)
            continue
        root_key = os.path.normcase(str(root))
        if root_key in root_paths:
            continue
        root_paths.add(root_key)
        result["roots"].append(str(root))
        pending: list[tuple[Path, int]] = [(root, 0)]
        while pending:
            current, depth = pending.pop()
            if time.monotonic() >= deadline:
                return limited("SCAN_TIMEOUT", current)
            if result["scanned_dirs"] >= dir_limit:
                return limited("SCAN_LIMIT_REACHED", current)
            try:
                current_info = current.lstat()
                if (_link_like(current_info) or current_info.st_dev != info.st_dev
                        or not current.resolve(strict=True).is_relative_to(root)):
                    result["skipped_entries"] += 1
                    continue
                identity = ((current_info.st_dev, current_info.st_ino) if current_info.st_ino
                            else os.path.normcase(str(current)))
                if identity in visited:
                    continue
                visited.add(identity)
                result["scanned_dirs"] += 1
                with os.scandir(current) as entries:
                    if depth == 0:
                        scanned_roots += 1
                    for entry in entries:
                        if time.monotonic() >= deadline:
                            return limited("SCAN_TIMEOUT", current)
                        if result["scanned_entries"] >= MAX_SCAN_ENTRIES:
                            return limited("SCAN_LIMIT_REACHED", current)
                        result["scanned_entries"] += 1
                        try:
                            if entry.is_symlink():
                                result["skipped_entries"] += 1
                                continue
                            if entry.is_dir(follow_symlinks=False):
                                directory = Path(entry.path).lstat()
                                if (depth < depth_limit and directory.st_dev == info.st_dev and not _link_like(directory)):
                                    pending.append((Path(entry.path), depth + 1))
                                else:
                                    result["skipped_entries"] += 1
                                continue
                            if not entry.name.lower().endswith(".pt"):
                                continue
                            if os.path.normcase(entry.path) in excluded:
                                result["skipped_entries"] += 1
                                continue
                            model = Path(entry.path).lstat()
                            if (_link_like(model) or not stat.S_ISREG(model.st_mode) or model.st_dev != info.st_dev
                                    or not 1024 <= model.st_size <= MAX_MODEL_BYTES
                                    or len(entry.path) > MAX_REPORTED_PATH_LENGTH):
                                result["skipped_entries"] += 1
                                continue
                            file_identity = ((model.st_dev, model.st_ino) if model.st_ino
                                             else os.path.normcase(entry.path))
                            if file_identity in found:
                                result["skipped_entries"] += 1
                                continue
                            if len(result["items"]) >= model_limit:
                                return limited("SCAN_LIMIT_REACHED", current)
                            found.add(file_identity)
                            result["items"].append({
                                "name": entry.name[:160],
                                "path": str(Path(entry.path)),
                                "size_bytes": int(model.st_size),
                                "modified_ns": int(model.st_mtime_ns),
                                "changed_ns": int(model.st_ctime_ns),
                                "device": int(model.st_dev),
                                "inode": int(model.st_ino),
                                "status": "DISCOVERED_UNVERIFIED",
                                "trainable": False,
                            })
                        except OSError as error:
                            diagnose(_error_code(error), Path(entry.path))
            except (OSError, RuntimeError) as error:
                diagnose(_error_code(error) if isinstance(error, OSError) else "DIRECTORY_UNSAFE", current)
    return finish()


def scan_diagnostics(report: Mapping[str, Any]) -> list[dict[str, str]]:
    raw = report.get("diagnostics")
    return [
        {"code": str(row["code"]), "path": str(row.get("path") or "")[:MAX_REPORTED_PATH_LENGTH],
         "message": _SCAN_DIAGNOSTICS[str(row["code"])]}
        for row in (raw[:_DIAGNOSTIC_LIMIT] if isinstance(raw, list) else [])
        if isinstance(row, Mapping) and str(row.get("code")) in _SCAN_DIAGNOSTICS
    ]


def candidate_identity(item: Mapping[str, Any]) -> str:
    identity = [item[key] for key in ("path", "size_bytes", "modified_ns", "changed_ns", "device", "inode")]
    return hashlib.sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest()


class AgentMotherModelInventory:
    """Background refresh with truthful old snapshot while scan is in flight."""

    def __init__(self, roots: Iterable[str | Path], *, interval_seconds: float = 300.0):
        self.roots = tuple(str(path) for path in roots if str(path).strip())
        self.interval_seconds = max(30.0, float(interval_seconds))
        self._lock = threading.Lock()
        self._next_refresh = 0.0
        self._working = False
        self._report = scan_mother_models(())

    def scan_now(self) -> dict[str, Any]:
        result = scan_mother_models(self.roots)
        with self._lock:
            self._report = result
            self._next_refresh = time.monotonic() + self.interval_seconds
            self._working = False
        return dict(result)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            if self.roots and not self._working and time.monotonic() >= self._next_refresh:
                self._working = True
                self._next_refresh = time.monotonic() + self.interval_seconds
                threading.Thread(target=self._refresh, name="agent-model-inventory", daemon=True).start()
            report = dict(self._report)
            report["items"] = list(self._report.get("items") or [])
            if self._working:
                report["status"] = "SCANNING"
            return report

    def _refresh(self) -> None:
        try:
            self.scan_now()
        except Exception:
            with self._lock:
                self._working = False
                self._next_refresh = time.monotonic() + self.interval_seconds
                self._report = {
                    **self._report,
                    "status": "FAILED",
                    "diagnostics": [{"code": "IO_ERROR", "path": ""}],
                }


def project_node_inventory(nodes: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Trust node heartbeat for discovery only, never for training eligibility."""
    output = []
    for node in nodes:
        if str(node.get("connection_mode")) != "agent":
            continue
        runtime = node.get("runtime")
        inventory = runtime.get("mother_model_inventory") if isinstance(runtime, Mapping) else None
        report = inventory if isinstance(inventory, Mapping) else {}
        items = report.get("items")
        models: list[dict[str, Any]] = []
        if isinstance(items, list):
            for row in items[:MAX_MODEL_RESULTS]:
                if not isinstance(row, Mapping):
                    continue
                name = str(row.get("name") or "")[:160]
                path = str(row.get("path") or "")[:600]
                size = row.get("size_bytes")
                if not name.lower().endswith(".pt") or not isinstance(size, int) or size < 1024 or size > MAX_MODEL_BYTES:
                    continue
                models.append({"name": name, "path": path, "size_bytes": size,
                               "status": "DISCOVERED_UNVERIFIED", "trainable": False})
        online = bool(node.get("online"))
        status = str(report.get("status") or "NOT_REPORTED") if online else "OFFLINE"
        output.append({
            "node_id": str(node.get("node_id") or ""),
            "display_name": str(node.get("display_name") or node.get("node_id") or "")[:120],
            "online": online,
            "install_available": online and "model-upload" in (node.get("effective_capabilities") or []),
            "status": status,
            "status_message": _SCAN_STATUS.get(status, "扫描状态未知"),
            "scanned_at": str(report.get("scanned_at") or "")[:48],
            "truncated": bool(report.get("truncated")),
            "scan_source": "agent",
            "diagnostics": scan_diagnostics(report),
            "skipped_entries": report.get("skipped_entries") if type(report.get("skipped_entries")) is int else None,
            "roots": [str(path)[:MAX_REPORTED_PATH_LENGTH] for path in report["roots"][:_ROOT_LIMIT]]
            if isinstance(report.get("roots"), list) else [],
            "items": models,
        })
    return output
