"""Read-only training storage diagnostics.

One bounded, side-effect free view over training workspaces, task artifacts,
checkpoints and the project bundle cache. It never deletes or reclaims
anything; reclamation keeps its existing Owner (TrainingWorkspaceLifecycle /
Task moderation endpoints) and the bundle cache keeps its own maintainer.

Media objects, formal model files outside task artifacts and the control-plane
SQLite databases are reported as *outside* this view: they are not covered by
the project bundle cache or workspace reclamation.
"""
from __future__ import annotations

import os
import sqlite3
import stat
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from filelock import Timeout

from . import training_workspace_lifecycle
from .training_bundle_cache import TrainingBundleCache, active_training_cache_protection


DIAGNOSTICS_SCHEMA_VERSION = 1
MAX_TASK_ENTRIES = 20000
MAX_CHECKPOINT_FILES = 50
MAX_MODEL_EVIDENCE_BYTES = 128 * 1024 ** 2
_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
_TERMINAL_STATUSES = frozenset({
    "SUCCEEDED", "PARTIAL_SUCCESS", "FAILED", "CANCELLED",
    "BLOCKED_BY_ENVIRONMENT", "BLOCKED_BY_HARDWARE",
})


class _ModelEvidenceReadLimit(Exception):
    pass


def _empty_scan() -> dict[str, Any]:
    return {
        "bytes": 0, "files": 0, "truncated": False, "unsafe_entries": 0, "error": "",
    }


def _scan_task_artifacts(root: Path) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """Use one bounded metadata pass for artifacts, workspace and checkpoints."""
    artifacts, workspace = _empty_scan(), _empty_scan()
    checkpoints: list[dict[str, Any]] = []
    work_dir = root / "work"
    checkpoint_dir = root / "checkpoints"
    pending = [(root, False)]
    remaining = MAX_TASK_ENTRIES - 1  # The task root also consumes one entry.
    while pending:
        current, in_workspace = pending.pop()
        scans = (artifacts, workspace) if in_workspace else (artifacts,)
        try:
            info = current.lstat()
        except FileNotFoundError:
            if current != root:
                for scan in scans:
                    scan["unsafe_entries"] += 1
                    scan["truncated"] = True
            continue
        except OSError as error:
            for scan in scans:
                scan["unsafe_entries"] += 1
                scan["truncated"] = True
                scan["error"] = f"{type(error).__name__}: {error}"
            continue
        if stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & _REPARSE_POINT):
            for scan in scans:
                scan["unsafe_entries"] += 1
            continue
        if stat.S_ISDIR(info.st_mode):
            try:
                with os.scandir(current) as children:
                    for child in children:
                        if remaining <= 0:
                            artifacts["truncated"] = True
                            break
                        child_in_workspace = in_workspace or (
                            current == work_dir and child.name in {"bundle", ".bundle-reclaim"}
                        )
                        pending.append((Path(child.path), child_in_workspace))
                        remaining -= 1
            except OSError as error:
                for scan in scans:
                    scan["error"] = f"{type(error).__name__}: {error}"
                    scan["truncated"] = True
            continue
        if stat.S_ISREG(info.st_mode):
            for scan in scans:
                if scan is workspace and info.st_nlink != 1:
                    scan["unsafe_entries"] += 1
                    continue
                scan["files"] += 1
                scan["bytes"] += int(info.st_size)
            if current.parent == checkpoint_dir:
                checkpoints.append({
                    "name": current.name, "size_bytes": int(info.st_size),
                    "modified_at": datetime.fromtimestamp(info.st_mtime, tz=timezone.utc).isoformat(),
                })
            continue
        for scan in scans:
            scan["unsafe_entries"] += 1
    workspace["truncated"] = artifacts["truncated"]
    checkpoints.sort(key=lambda item: item["name"])
    return artifacts, workspace, checkpoints[:MAX_CHECKPOINT_FILES]


def training_storage_diagnostics(
    data_dir: str | Path,
    project_id: str,
    repository,
    artifacts,
    *,
    limit: int = 20,
    include_cache_preview: bool = True,
) -> dict[str, Any]:
    """Bounded read-only view; every classification is advisory."""
    data_dir = Path(data_dir).resolve()
    project_id = str(project_id)
    limit = max(1, min(100, int(limit)))
    lifecycle = training_workspace_lifecycle.TrainingWorkspaceLifecycle(data_dir, repository, artifacts)
    remaining_model_bytes = MAX_MODEL_EVIDENCE_BYTES

    def digest_model(path: Path, size_bytes: int) -> str:
        nonlocal remaining_model_bytes
        if size_bytes > remaining_model_bytes:
            raise _ModelEvidenceReadLimit
        remaining_model_bytes -= size_bytes
        return training_workspace_lifecycle._sha(path, max_read_bytes=size_bytes)

    with closing(repository._connect()) as database:
        rows = database.execute(
            "SELECT task_id,status,attempt,finished_at FROM tasks "
            "WHERE project_id=? AND kind='TRAINING' "
            "ORDER BY COALESCE(finished_at,'') DESC, task_id DESC LIMIT ?",
            (project_id, limit),
        ).fetchall()
    totals = {
        "workspace_bytes": 0,
        "workspace_reclaimable_bytes": 0,
        "workspace_protected_bytes": 0,
        "workspace_unknown_bytes": 0,
        "artifact_bytes": 0,
        "checkpoint_bytes": 0,
        "task_count": 0,
        "reclaimable_task_count": 0,
        "protected_task_count": 0,
    }
    tasks: list[dict[str, Any]] = []
    for row in rows:
        task_id = str(row[0])
        status = str(row[1] or "")
        terminal = status in _TERMINAL_STATUSES
        workspace: dict[str, Any] = {}
        workspace_bytes = 0
        classification = "unknown"
        blockers: list[str] = []
        try:
            task_root = Path(artifacts.root) / artifacts._validate_task_id(task_id)
        except ValueError as error:
            artifact_scan = {**_empty_scan(), "error": str(error), "truncated": True}
            bundle_scan, checkpoints = {**artifact_scan}, []
        else:
            artifact_scan, bundle_scan, checkpoints = _scan_task_artifacts(task_root)
        workspace_error = artifact_scan["error"]
        if artifact_scan["truncated"] and not workspace_error:
            workspace_error = "WORKSPACE_SCAN_INCOMPLETE"
        if not workspace_error:
            try:
                workspace = dict(lifecycle.inspect(project_id, task_id, digest_model=digest_model))
                workspace_bytes = int(workspace.get("temporary_logical_bytes") or 0)
                blockers = [str(item) for item in (workspace.get("blockers") or [])]
                classification = "reclaimable" if workspace.get("eligible") else "protected"
                if "UNSAFE_PATH" in blockers:
                    # A protected workspace may still contain observed task-owned files.
                    workspace["bundle_scan"] = bundle_scan
                    workspace_bytes = int(bundle_scan["bytes"])
            except _ModelEvidenceReadLimit:
                workspace_error = "MODEL_EVIDENCE_READ_LIMIT"
            except (OSError, ValueError, KeyError, RuntimeError, TypeError, AttributeError) as error:
                workspace_error = f"{type(error).__name__}: {error}"
        if workspace_error:
            workspace = {"error": workspace_error, "bundle_scan": bundle_scan}
            workspace_bytes = int(bundle_scan["bytes"])
        if not terminal:
            classification = "protected"
            blockers = sorted(set([*blockers, "TASK_NOT_TERMINAL"]))
        checkpoint_bytes = sum(int(item["size_bytes"]) for item in checkpoints)
        if classification == "reclaimable":
            totals["workspace_reclaimable_bytes"] += workspace_bytes
            if workspace.get("workspace_presence", {}).get("status") == "present":
                totals["reclaimable_task_count"] += 1
        elif classification == "protected":
            totals["workspace_protected_bytes"] += workspace_bytes
            totals["protected_task_count"] += 1
        else:
            totals["workspace_unknown_bytes"] += workspace_bytes
        totals["workspace_bytes"] += workspace_bytes
        totals["artifact_bytes"] += int(artifact_scan["bytes"])
        totals["checkpoint_bytes"] += checkpoint_bytes
        totals["task_count"] += 1
        tasks.append({
            "task_id": task_id,
            "status": status,
            "terminal": terminal,
            "classification": classification,
            "blockers": blockers,
            "workspace_bytes": workspace_bytes,
            "workspace": workspace,
            "artifact_bytes": int(artifact_scan["bytes"]),
            "artifact_files": int(artifact_scan["files"]),
            "artifact_scan_truncated": bool(artifact_scan["truncated"]),
            "artifact_unsafe_entries": int(artifact_scan["unsafe_entries"]),
            "checkpoints": checkpoints,
        })
    cache_preview: dict[str, Any] | None = None
    if include_cache_preview:
        try:
            protection = active_training_cache_protection(repository, artifacts)
            cache_preview = TrainingBundleCache(data_dir, project_id).maintain(
                dry_run=True, protect_snapshot_ids=protection["snapshot_ids"], project_lock_timeout=0,
            )
        except Timeout:
            cache_preview = {"error": "训练共享缓存正在维护，请稍后刷新"}
        except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
            cache_preview = {"error": f"{type(error).__name__}: {error}"}
    return {
        "schema_version": DIAGNOSTICS_SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "project_id": project_id,
        "limit": limit,
        "tasks": tasks,
        "totals": totals,
        "cache_preview": cache_preview,
        "guarantees": {
            "read_only": True,
            "deletion_performed": False,
            "automatic_gc_enabled": False,
            "classifications_are_advisory": True,
        },
        "scope_notes": [
            "workspace_bytes are task-owned portable bundle copies; formal "
            "models and media objects outside task artifacts are not included. "
            "Truncated scans report observed bytes and defer exact workspace verification. "
            "Unsafe workspaces report observed single-link regular file bytes only",
            "Model checksum reads are limited per diagnostic request; unevaluated workspaces "
            "remain unverified and retain their observed byte counts",
            "cache_preview protects snapshots referenced by active tasks and "
            "resource holds; the scheduled Worker also requires an idle window",
            "original materials, control-plane SQLite databases and external "
            "publication state are outside this diagnostic view",
        ],
    }
