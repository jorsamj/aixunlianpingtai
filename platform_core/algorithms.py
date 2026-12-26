import re
import uuid
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from filelock import FileLock

from .algorithm_sql_store import AlgorithmSqlStore
from .errors import PlatformError


def _algorithm_repository(path: Path):
    """The authoritative algorithm provider for one project catalog path.

    Every formal business access in this module goes through here, so a project
    has exactly one authoritative fact source: the existing SQLite store by
    default, the PostgreSQL provider once a cutover admission exists. It never
    falls back silently and an unresolved cutover refuses both sides.
    """
    from .algorithm_repository import open_algorithm_repository

    return open_algorithm_repository(Path(path))

def _update_lock(path: Path) -> FileLock:
    return FileLock(str(path.resolve()) + ".lock", timeout=30)


def _version_cleanup_snapshot(version: Mapping[str, Any]) -> dict[str, str]:
    """Persist only bounded identity/path evidence needed to retry post-delete cleanup."""
    snapshot = {"id": str(version.get("id") or "").strip()}
    for field in ("stored_path", "best_path", "last_path", "path"):
        value = str(version.get(field) or "").strip()
        if value:
            snapshot[field] = value
    return snapshot


def is_trainable_version(version: Mapping[str, Any], framework: str) -> bool:
    status = str(version.get("training_status") or "").strip().upper()
    successful = status in {
        "SUCCEEDED",
        "PARTIAL_SUCCESS",
        # Compatibility with versions archived before the durable task runtime.
        "DONE",
        "FINISHED",
        "COMPLETED",
    }
    if not successful or version.get("artifact_verified") is not True:
        return False
    if version.get("trainable") is False:
        return False
    recorded_framework = str(version.get("framework") or framework).strip().lower()
    return recorded_framework == str(framework).strip().lower()


def _version_sort_key(version: Mapping[str, Any]) -> tuple:
    """Order by the real version number, never by raw string comparison."""
    # A catalog projection may add a display-only list position; it is not a
    # business version number and must not order legacy versions.
    indexed = str(version.get("version_no_source") or "") == "index"
    raw = str(
        ("" if indexed else version.get("version_no"))
        or version.get("external_version_no")
        or version.get("version_name")
        or version.get("finished_at")
        or version.get("created_at")
        or ""
    ).strip()
    numeric: list[int] = []
    for part in re.split(r"[._\-\s]+", raw):
        if part.isdigit():
            numeric.append(int(part))
        else:
            break
    if numeric and len("".join(str(item) for item in numeric)) >= 1:
        return (1, tuple(numeric), raw, str(version.get("finished_at") or version.get("created_at") or ""))
    return (0, (), raw, str(version.get("finished_at") or version.get("created_at") or ""))


def persisted_current_version_id(algorithm: Mapping[str, Any]) -> str:
    """The stored pointer only. Never inferred from history.

    Concurrent-control identity must be the value the database actually holds:
    an inferred "latest trainable" version is a read projection, not a commit
    fence, so using it as the CAS expectation would let a NULL-pointer archive
    pass for a version that was never the current one.
    """
    return str(algorithm.get("current_version_id") or "").strip()


def resolve_current_version_id(
    algorithm: Mapping[str, Any],
    *,
    framework: str | None = None,
) -> str | None:
    """Return the durable current pointer or lazily infer it for legacy data.

    Missing pointers are deliberately not written here. Historical stores remain
    untouched until an algorithm mutation, version archive, or rollback occurs.
    """
    versions = list(algorithm.get("versions") or [])
    explicit = str(algorithm.get("current_version_id") or "").strip()
    if explicit:
        current = next((row for row in versions if str(row.get("id") or "") == explicit), None)
        if current is None:
            raise PlatformError(
                "ALGORITHM_CURRENT_VERSION_INVALID",
                "算法当前版本指针无效",
                f"current_version_id={explicit} 对应的版本不存在。",
                "请恢复对应版本记录，或明确回退到仍然存在的有效版本。",
                409,
            )
        if framework and not is_trainable_version(current, framework):
            raise PlatformError(
                "ALGORITHM_CURRENT_VERSION_UNAVAILABLE",
                "算法当前版本不可用于训练",
                f"当前版本 {current.get('version_name') or explicit} 不是已校验的 {framework} 可训练版本。",
                "请回退到一个训练成功、产物已校验且框架匹配的版本。",
                409,
            )
        return explicit

    if framework:
        eligible = [row for row in versions if is_trainable_version(row, framework)]
    else:
        eligible = [
            row for row in versions
            if any(is_trainable_version(row, candidate) for candidate in {str(row.get("framework") or "ultralytics"), "ultralytics", "paddle"})
        ]
    eligible.sort(key=_version_sort_key, reverse=True)
    return str(eligible[0].get("id") or "").strip() or None if eligible else None


def project_current_version(
    algorithm: Mapping[str, Any],
    *,
    framework: str | None = None,
) -> dict:
    """Create a read-only API projection without migrating legacy metadata."""
    projected = dict(algorithm)
    explicit = str(algorithm.get("current_version_id") or "").strip()
    try:
        current = resolve_current_version_id(algorithm, framework=framework)
        projected["current_version_error"] = None
    except PlatformError as error:
        current = explicit or None
        projected["current_version_error"] = error.detail
    projected["current_version_id"] = current
    projected["current_version_inferred"] = bool(current and not explicit)
    return projected


def choose_iteration_base(
    versions: Sequence[Mapping[str, Any]],
    mother_model: str,
    framework: str = "ultralytics",
    *,
    strict_latest: bool = False,
    artifact_validator: Callable[[Path], bool] | None = None,
) -> dict:
    """Choose the checkpoint used for an iterative training run.

    The historical/default mode keeps the backwards-compatible "newest usable"
    fallback. Product training uses ``strict_latest=True`` to select the newest
    successful, verified, trainable version. Failed/cancelled attempts are task
    history, not algorithm versions and never poison a later iteration.
    """
    allowed_suffixes = {".pt"} if framework == "ultralytics" else {".pdparams", ".pdmodel", ".pdiparams"}
    ordered = sorted(
        versions or [],
        key=lambda row: str(row.get("finished_at") or row.get("created_at") or row.get("version_name") or ""),
        reverse=True,
    )
    if strict_latest and ordered:
        eligible = [row for row in ordered if is_trainable_version(row, framework)]
        if not eligible:
            newest_attempt = ordered[0]
            attempt_name = newest_attempt.get("version_name") or newest_attempt.get("id") or "未知版本"
            raise PlatformError(
                code="ITERATION_BASE_UNAVAILABLE",
                message="没有可用于迭代训练的成功版本",
                detail=f"算法已有训练记录（最新记录 {attempt_name}），但没有成功、完整性已校验且可继续训练的模型产物。",
                solution="请先完成一次成功训练，或恢复最近成功版本的有效训练权重。平台不会回退到母算法。",
                status_code=409,
            )
        latest = eligible[0]
        candidate = next(
            (
                str(latest.get(field) or "").strip()
                for field in ("best_path", "last_path", "stored_path", "path")
                if str(latest.get(field) or "").strip()
            ),
            "",
        )
        path = Path(candidate).expanduser() if candidate else None
        reason = ""
        if not candidate:
            reason = "没有记录模型产物路径"
        elif path is None or not path.is_file():
            reason = "模型产物文件不存在"
        elif path.suffix.lower() not in allowed_suffixes:
            reason = f"模型产物格式 {path.suffix or '<无扩展名>'} 与 {framework} 框架不匹配"
        elif latest.get("artifact_verified") is False:
            reason = "模型产物未通过完整性校验"
        elif artifact_validator is not None:
            try:
                valid = bool(artifact_validator(path.resolve()))
            except Exception as error:  # validators are intentionally fail-closed
                valid = False
                reason = f"模型产物校验异常：{error}"
            if not valid and not reason:
                reason = "模型产物无法被当前训练环境加载"
        if reason:
            raise PlatformError(
                code="ITERATION_BASE_UNAVAILABLE",
                message="上一版本模型不可用，无法开始迭代训练",
                detail=f"上一版本 {latest.get('version_name') or latest.get('id') or '未知版本'}：{reason}。",
                solution="请修复或重新归档上一版本的有效训练权重后再开始迭代。平台不会自动回退到更早版本或母算法。",
                status_code=409,
            )
        return {
            "base_version_id": latest.get("id"),
            "base_version_name": latest.get("version_name") or "",
            "base_model_path": str(path.resolve()),
            "base_model_kind": "train_checkpoint",
            "base_selection_reason": "latest_verified_version",
        }
    for version in ordered:
        candidate = next(
            (
                str(version.get(field) or "").strip()
                for field in ("best_path", "last_path", "stored_path", "path")
                if str(version.get(field) or "").strip()
            ),
            "",
        )
        if not candidate:
            continue
        path = Path(candidate).expanduser()
        if path.is_file() and path.suffix.lower() in allowed_suffixes:
            return {
                "base_version_id": version.get("id"),
                "base_version_name": version.get("version_name") or "",
                "base_model_path": str(path.resolve()),
                "base_model_kind": "train_checkpoint",
                "base_selection_reason": "latest_usable_version",
            }
    return {
        "base_version_id": None,
        "base_version_name": "",
        "base_model_path": str(mother_model or "").strip(),
        "base_model_kind": "mother_model",
        "base_selection_reason": "mother_model",
    }


def choose_algorithm_iteration_base(
    algorithm: Mapping[str, Any],
    mother_model: str,
    framework: str = "ultralytics",
    *,
    strict_latest: bool = False,
    artifact_validator: Callable[[Path], bool] | None = None,
) -> dict:
    """Choose an iteration base using the algorithm's single current pointer."""
    versions = list(algorithm.get("versions") or [])
    if not versions:
        return choose_iteration_base(
            [], mother_model, framework,
            strict_latest=strict_latest,
            artifact_validator=artifact_validator,
        )
    current_id = resolve_current_version_id(algorithm, framework=framework)
    if not current_id:
        return choose_iteration_base(
            versions, mother_model, framework,
            strict_latest=strict_latest,
            artifact_validator=artifact_validator,
        )
    current = next(row for row in versions if str(row.get("id") or "") == current_id)
    selected = choose_iteration_base(
        [current], mother_model, framework,
        strict_latest=strict_latest,
        artifact_validator=artifact_validator,
    )
    if selected.get("base_version_id"):
        selected["base_selection_reason"] = "current_verified_version"
    return selected


def list_algorithms(path: Path, *, summary_only: bool = False) -> list[dict]:
    """Return algorithms in the legacy API shape, backed by SQL storage.

    The first read migrates an existing algorithms.json into algorithms.sqlite3
    without changing algorithm/version IDs. The JSON file is retained as a
    read-only migration source and backed up before SQL becomes authoritative.
    """
    return _algorithm_repository(path).read_all(summary_only=summary_only)


def save_algorithms(path: Path, algorithms: Sequence[Mapping[str, Any]]) -> None:
    """Persist the full algorithm graph transactionally in SQL."""
    _algorithm_repository(path).replace_all(algorithms)


def algorithm_store_status(path: Path) -> dict[str, Any]:
    """Expose migration/storage diagnostics without changing frontend payloads."""
    return _algorithm_repository(path).migration_status()


def algorithm_store_revision(path: Path) -> int:
    """Return the canonical algorithm graph revision for read-cache invalidation."""
    return _algorithm_repository(path).revision()


def create_algorithm(
    path: Path,
    payload: Mapping[str, Any],
    now: str,
    algorithm_id: str | None = None,
) -> dict:
    name = str(payload.get("name") or "").strip()
    if not name:
        raise PlatformError(code="ALGORITHM_NAME_REQUIRED", message="算法名称不能为空", detail="创建算法时必须填写名称。", solution="请输入一个能够区分业务用途的算法名称。")
    item = {
        "id": algorithm_id or uuid.uuid4().hex[:12],
        "name": name,
        "source_type": "LOCAL",
        "master_data_readonly": False,
        "remark": str(payload.get("remark") or ""),
        "industry": str(payload.get("industry") or "").strip(),
        "algorithm_type": str(payload.get("algorithm_type") or "").strip(),
        "current_version_id": None,
        "version_operations": [],
        "versions": [],
        "created_at": now,
        "updated_at": now,
    }
    return _algorithm_repository(path).create_algorithm(item)

def update_algorithm(path: Path, algorithm_id: str, payload: Mapping[str, Any], now: str) -> dict:
    store = _algorithm_repository(path)
    existing = store.read_one(str(algorithm_id))
    if existing is None:
        raise PlatformError("ALGORITHM_NOT_FOUND", "算法不存在", f"找不到算法 {algorithm_id}。", "请刷新算法列表后重试。", 404)
    patch = {
        "name": str(payload.get("name") or existing.get("name") or "").strip(),
        "remark": str(payload.get("remark") or ""),
        "industry": str(payload.get("industry") or "").strip(),
        "algorithm_type": str(payload.get("algorithm_type") or "").strip(),
        "updated_at": now,
    }
    if "current_version_id" not in existing:
        patch["current_version_id"] = resolve_current_version_id(existing)
    return store.patch_algorithm(str(algorithm_id), patch)

def delete_algorithm(path: Path, algorithm_id: str) -> None:
    _algorithm_repository(path).delete_algorithm(str(algorithm_id))

def attach_version(path: Path, algorithm_id: str, version: Mapping[str, Any]) -> dict:
    return _algorithm_repository(path).attach_version(str(algorithm_id), version)

def attach_version_if_current(
    path: Path,
    algorithm_id: str,
    version: Mapping[str, Any],
    *,
    expected_current_version_id: str | None,
) -> dict:
    """Atomically attach a training version only if its frozen base is still current."""
    from .model_metadata import model_metadata
    algorithm = next((row for row in list_algorithms(Path(path)) if str(row.get("id")) == str(algorithm_id)), {})
    version = {**version, "model_metadata": model_metadata(Path(path).parent.parent.parent, version, algorithm=algorithm)}
    result = _algorithm_repository(path).attach_version_if_current(
        str(algorithm_id),
        version,
        expected_current_version_id=expected_current_version_id,
    )
    if result.get("artifact_verified") is True:
        from .model_artifacts import record_version_model_metadata
        record_version_model_metadata(path, algorithm_id, result["id"])
    return result


def update_algorithm_version(
    path: Path,
    algorithm_id: str,
    version_id: str,
    patch: Mapping[str, Any],
    *,
    now: str,
) -> dict:
    protected = {"id", "version_id", "base_version_id", "parent_version_id"}
    values = {key: value for key, value in patch.items() if key not in protected}
    return _algorithm_repository(path).patch_version(str(algorithm_id), str(version_id), values, now=now)

def rollback_algorithm_version(
    path: Path,
    algorithm_id: str,
    target_version_id: str,
    *,
    now: str,
    delete_current_version: bool = True,
    operator: str = "local_user",
    expected_current_version_id: str | None = None,
    dependency_check: Callable[[Mapping[str, Any], Mapping[str, Any]], Sequence[Mapping[str, Any]]] | None = None,
    remote_delete: Callable[[Mapping[str, Any], Mapping[str, Any]], Mapping[str, Any]] | None = None,
    cleanup: Callable[[Mapping[str, Any], Mapping[str, Any]], Mapping[str, Any]] | None = None,
) -> dict:
    # Product invariant: rollback means deleting the current version.
    # Keep the legacy parameter for call compatibility, but never allow a
    # pointer-only rollback to bypass the deletion contract.
    delete_current_version = True
    operation_id = uuid.uuid4().hex[:12]
    store = _algorithm_repository(path)
    algorithm = store.read_one(str(algorithm_id))
    if algorithm is None:
        raise PlatformError("ALGORITHM_NOT_FOUND", "算法不存在", f"找不到算法 {algorithm_id}。", "请刷新算法列表后重试。", 404)
    versions = list(algorithm.get("versions") or [])
    current_id = persisted_current_version_id(algorithm)
    if not current_id:
        raise PlatformError("ALGORITHM_CURRENT_VERSION_MISSING", "算法没有可回退的当前版本", "当前算法没有成功且产物已校验的版本。", "请先完成一次有效训练。", 409)
    if expected_current_version_id is not None and str(expected_current_version_id) != current_id:
        raise PlatformError("ALGORITHM_VERSION_CONFLICT", "算法当前版本已经发生变化", f"请求基于 {expected_current_version_id}，当前实际版本为 {current_id}。", "请刷新算法版本列表后重新确认。", 409)
    if str(target_version_id) == current_id:
        raise PlatformError("ALGORITHM_VERSION_ALREADY_CURRENT", "目标版本已经是当前版本", f"版本 {target_version_id} 无需再次回退。", "请选择其他历史版本。", 409)
    target = next((row for row in versions if str(row.get("id") or "") == str(target_version_id)), None)
    if target is None:
        raise PlatformError("ALGORITHM_VERSION_NOT_FOUND", "算法版本不存在", f"找不到版本 {target_version_id}。", "请刷新版本列表后重试。", 404)
    target_framework = str(target.get("framework") or "ultralytics")
    choose_iteration_base([target], "", target_framework, strict_latest=True, artifact_validator=lambda candidate: candidate.is_file() and candidate.stat().st_size > 0)
    current = next(row for row in versions if str(row.get("id") or "") == current_id)
    remote_result: Mapping[str, Any] = {}
    dependencies = list((dependency_check or (lambda _algorithm, _version: []))(algorithm, current) or [])
    if dependencies:
        reasons = [str(item.get("reason") or item.get("id") or "存在活动引用") for item in dependencies]
        raise PlatformError("ALGORITHM_VERSION_IN_USE", "当前版本仍被活动业务引用，不能删除", "；".join(reasons), "请先结束相关任务或停止对应业务，再重新执行回退并删除。", 409)
    if remote_delete is not None:
        remote_result = dict(remote_delete(dict(algorithm), dict(current)) or {})
    operation = {
        "id": operation_id,
        "algorithm_id": str(algorithm_id),
        "from_version_id": current_id,
        "to_version_id": str(target_version_id),
        "deleted_version_id": current_id,
        "action": "rollback_and_delete",
        "operator": str(operator or "local_user"),
        "created_at": now,
        "cleanup_status": "cleanup_pending",
        "cleanup_targets": [],
        "cleanup_errors": [],
        "cleanup_version": _version_cleanup_snapshot(current),
    }
    try:
        removed_version = store.rollback_version(
            str(algorithm_id),
            str(target_version_id),
            expected_current_version_id=current_id,
            operation=operation,
            now=now,
            delete_current_version=True,
        )
    except Exception as error:
        if str(remote_result.get("status") or "") == "deleted":
            raise PlatformError(
                "ALGORITHM_ROLLBACK_LOCAL_COMMIT_FAILED_AFTER_REMOTE_DELETE",
                "新畅联版本已删除，但本地回退事务未完成",
                str(error),
                "请保留当前页面并联系运维执行本地版本一致性修复；不要重新创建或再次删除该远端版本。",
                500,
            ) from error
        raise
    cleanup_result: Mapping[str, Any] = {}
    cleanup_status = "cleanup_pending"
    if removed_version is not None:
        try:
            cleanup_result = dict((cleanup or (lambda _algorithm, _version: {"status": "cleanup_pending"}))(dict(algorithm), removed_version) or {})
        except Exception as error:
            cleanup_result = {"status": "cleanup_failed", "targets": [], "errors": [str(error)]}
        cleanup_status = str(cleanup_result.get("status") or "cleanup_failed")
        if cleanup_status not in {"cleanup_completed", "cleanup_pending", "cleanup_failed"}:
            cleanup_status = "cleanup_failed"
        store.update_version_operation(str(algorithm_id), operation_id, {
            "cleanup_status": cleanup_status,
            "cleanup_targets": [str(item) for item in cleanup_result.get("targets") or []],
            "cleanup_errors": [str(item) for item in cleanup_result.get("errors") or []],
        })
    return {
        "algorithm_id": str(algorithm_id),
        "previous_current_version_id": current_id,
        "current_version_id": str(target_version_id),
        "deleted_version_id": current_id,
        "action": "rollback_and_delete",
        "operation_id": operation_id,
        "cleanup_status": cleanup_status,
        "cleanup_targets": [str(item) for item in cleanup_result.get("targets") or []],
        "cleanup_errors": [str(item) for item in cleanup_result.get("errors") or []],
        "remote_delete": dict(remote_result),
    }


def delete_algorithm_version(
    path: Path,
    algorithm_id: str,
    version_id: str,
    *,
    now: str,
    operator: str = "local_user",
    dependency_check: Callable[[Mapping[str, Any], Mapping[str, Any]], Sequence[Mapping[str, Any]]] | None = None,
    remote_delete: Callable[[Mapping[str, Any], Mapping[str, Any]], Mapping[str, Any]] | None = None,
    cleanup: Callable[[Mapping[str, Any], Mapping[str, Any]], Mapping[str, Any]] | None = None,
) -> dict:
    operation_id = uuid.uuid4().hex[:12]
    store = _algorithm_repository(path)
    algorithm = store.read_one(str(algorithm_id))
    if algorithm is None:
        raise PlatformError("ALGORITHM_NOT_FOUND", "算法不存在", f"找不到算法 {algorithm_id}。", "请刷新算法列表后重试。", 404)
    versions = list(algorithm.get("versions") or [])
    target = next((row for row in versions if str(row.get("id") or "") == str(version_id)), None)
    if target is None:
        raise PlatformError("ALGORITHM_VERSION_NOT_FOUND", "算法版本不存在", f"找不到版本 {version_id}。", "请刷新版本列表后重试。", 404)
    current_id = persisted_current_version_id(algorithm)
    if str(version_id) == str(current_id or ""):
        raise PlatformError("ALGORITHM_CURRENT_VERSION_DELETE_FORBIDDEN", "不能直接删除当前版本", f"版本 {version_id} 当前正在作为算法默认版本。", "请先回退到另一个有效版本，再删除该版本。", 409)
    dependencies = list((dependency_check or (lambda _algorithm, _version: []))(algorithm, target) or [])
    if dependencies:
        reasons = [str(item.get("reason") or item.get("id") or "存在活动引用") for item in dependencies]
        raise PlatformError("ALGORITHM_VERSION_IN_USE", "算法版本仍被活动业务引用，不能删除", "；".join(reasons), "请先结束相关任务或停止对应业务，再重新删除。", 409)
    remote_result: Mapping[str, Any] = {}
    if remote_delete is not None:
        remote_result = dict(remote_delete(dict(algorithm), dict(target)) or {})
    operation = {
        "id": operation_id,
        "algorithm_id": str(algorithm_id),
        "from_version_id": current_id,
        "to_version_id": current_id,
        "deleted_version_id": str(version_id),
        "action": "delete_version",
        "operator": str(operator or "local_user"),
        "created_at": now,
        "cleanup_status": "cleanup_pending",
        "cleanup_targets": [],
        "cleanup_errors": [],
        "cleanup_version": _version_cleanup_snapshot(target),
    }
    try:
        removed = store.delete_version_with_operation(
            str(algorithm_id),
            str(version_id),
            expected_current_version_id=current_id,
            operation=operation,
            now=now,
        )
    except Exception as error:
        if str(remote_result.get("status") or "") == "deleted":
            raise PlatformError(
                "ALGORITHM_DELETE_LOCAL_COMMIT_FAILED_AFTER_REMOTE_DELETE",
                "新畅联版本已删除，但本地删除事务未完成",
                str(error),
                "请联系运维执行本地版本一致性修复；不要重新创建或再次删除该远端版本。",
                500,
            ) from error
        raise
    try:
        cleanup_result = dict((cleanup or (lambda _algorithm, _version: {"status": "cleanup_pending"}))(dict(algorithm), dict(removed)) or {})
    except Exception as error:
        cleanup_result = {"status": "cleanup_failed", "targets": [], "errors": [str(error)]}
    status = str(cleanup_result.get("status") or "cleanup_failed")
    if status not in {"cleanup_completed", "cleanup_pending", "cleanup_failed"}:
        status = "cleanup_failed"
    store.update_version_operation(str(algorithm_id), operation_id, {
        "cleanup_status": status,
        "cleanup_targets": [str(item) for item in cleanup_result.get("targets") or []],
        "cleanup_errors": [str(item) for item in cleanup_result.get("errors") or []],
    })
    return {
        "algorithm_id": str(algorithm_id),
        "previous_current_version_id": current_id,
        "current_version_id": current_id,
        "deleted_version_id": str(version_id),
        "action": "delete_version",
        "operation_id": operation_id,
        "cleanup_status": status,
        "cleanup_targets": [str(item) for item in cleanup_result.get("targets") or []],
        "cleanup_errors": [str(item) for item in cleanup_result.get("errors") or []],
        "remote_delete": dict(remote_result),
    }




def retry_algorithm_version_cleanup(
    path: Path,
    algorithm_id: str,
    operation_id: str,
    *,
    cleanup: Callable[[Mapping[str, Any], Mapping[str, Any]], Mapping[str, Any]],
) -> dict:
    """Retry only the post-delete cleanup recorded by an existing version operation.

    Remote provider deletion and algorithm-version metadata mutation are deliberately
    not repeated here. The existing operation remains the single recovery journal.
    """
    path = Path(path)
    algorithm_id = str(algorithm_id)
    operation_id = str(operation_id)
    with _update_lock(path):
        store = _algorithm_repository(path)
        algorithm = store.read_one(algorithm_id)
        if algorithm is None:
            raise PlatformError(
                "ALGORITHM_NOT_FOUND", "算法不存在", f"找不到算法 {algorithm_id}。",
                "请刷新算法列表后重试。", 404,
            )
        operation = next(
            (
                item for item in (algorithm.get("version_operations") or [])
                if str(item.get("id") or "") == operation_id
            ),
            None,
        )
        if not isinstance(operation, Mapping):
            raise PlatformError(
                "ALGORITHM_CLEANUP_OPERATION_NOT_FOUND", "版本清理审计不存在",
                f"找不到操作记录 {operation_id}。",
                "请刷新算法版本操作记录后重试。", 404,
            )
        if str(operation.get("action") or "") not in {"rollback_and_delete", "delete_version"}:
            raise PlatformError(
                "ALGORITHM_CLEANUP_OPERATION_INVALID", "该操作不支持版本产物续清理",
                f"operation={operation_id}; action={operation.get('action') or '-'}",
                "只能重试由版本回退或历史版本删除产生的 cleanup 操作。", 409,
            )

        deleted_version_id = str(operation.get("deleted_version_id") or "").strip()
        if not deleted_version_id:
            raise PlatformError(
                "ALGORITHM_CLEANUP_IDENTITY_MISSING", "版本清理身份不完整",
                f"operation={operation_id} 缺少 deleted_version_id。",
                "请检查版本操作审计后再执行清理。", 409,
            )

        cleanup_status = str(operation.get("cleanup_status") or "cleanup_pending")
        if cleanup_status == "cleanup_completed":
            return {
                "algorithm_id": algorithm_id,
                "operation_id": operation_id,
                "deleted_version_id": deleted_version_id,
                "cleanup_status": cleanup_status,
                "cleanup_targets": [str(item) for item in operation.get("cleanup_targets") or []],
                "cleanup_errors": [str(item) for item in operation.get("cleanup_errors") or []],
                "already_completed": True,
            }
        if cleanup_status not in {"cleanup_pending", "cleanup_failed"}:
            raise PlatformError(
                "ALGORITHM_CLEANUP_STATE_INVALID", "版本清理状态不可重试",
                f"operation={operation_id}; cleanup_status={cleanup_status}",
                "请先核对版本操作审计，平台不会猜测未知清理状态。", 409,
            )

        raw_snapshot = operation.get("cleanup_version")
        version_snapshot = dict(raw_snapshot) if isinstance(raw_snapshot, Mapping) else {}
        snapshot_id = str(version_snapshot.get("id") or "").strip()
        if snapshot_id and snapshot_id != deleted_version_id:
            raise PlatformError(
                "ALGORITHM_CLEANUP_IDENTITY_CONFLICT", "版本清理快照身份冲突",
                f"operation={operation_id}; deleted={deleted_version_id}; snapshot={snapshot_id}",
                "请停止自动清理并核对版本操作审计。", 409,
            )
        version_snapshot["id"] = deleted_version_id

        try:
            cleanup_result = dict(cleanup(dict(algorithm), version_snapshot) or {})
        except Exception as error:
            cleanup_result = {
                "status": "cleanup_failed",
                "targets": [],
                "errors": [str(error)],
            }
        status = str(cleanup_result.get("status") or "cleanup_failed")
        if status not in {"cleanup_completed", "cleanup_pending", "cleanup_failed"}:
            status = "cleanup_failed"
        targets = [str(item) for item in cleanup_result.get("targets") or []]
        errors = [str(item) for item in cleanup_result.get("errors") or []]
        store.update_version_operation(
            algorithm_id,
            operation_id,
            {
                "cleanup_status": status,
                "cleanup_targets": targets,
                "cleanup_errors": errors,
            },
        )
        return {
            "algorithm_id": algorithm_id,
            "operation_id": operation_id,
            "deleted_version_id": deleted_version_id,
            "cleanup_status": status,
            "cleanup_targets": targets,
            "cleanup_errors": errors,
            "already_completed": False,
        }
