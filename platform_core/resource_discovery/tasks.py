"""Durable, machine-scoped resource discovery task handlers.

HTTP routes allocate generations and queue these tasks. Filesystem traversal
and Python subprocess probes are deliberately confined to the discovery worker.
Deep filesystem traversal is bounded to explicit request roots. Whole-machine
roots are resolved and frozen before durable task creation; the worker never
expands a missing root set into an implicit machine scan.
"""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Any, Iterable, Mapping

from ..mother_model_assets import MotherModelDiscoveryError, asset_selection, get_asset, import_discovered_asset, list_assets, verify_registered_asset
from ..mother_model_inventory import candidate_identity, resolve_controller_scan_roots, scan_diagnostics, scan_mother_models
from ..task_runtime import TaskKind, TaskStatus
from .cache import DiscoveryCache
from .candidates import DiscoveryContext, discover_fast_python_candidates
from .probe import probe_python_environment, rank_environments
from .scanner import scan_model_files, scan_python_candidates


CACHE_FILENAME = "resource_discovery.sqlite3"
PROGRESS_REF = "progress.json"
RESULT_REF = "result.json"
_MODEL_MANIFEST_REF = "discovery/models.sqlite3"
_MODEL_BATCH_SIZE = 256


def _path_key(value: str | os.PathLike[str]) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(os.fspath(value))))


def _read_json_file(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError, json.JSONDecodeError):
        return {}
    return dict(value) if isinstance(value, Mapping) else {}


def _explicit_roots(request: Mapping[str, Any]) -> list[Path]:
    """Return only non-empty roots explicitly supplied by the caller.

    This helper deliberately has no machine-root fallback.  Resource discovery
    may still scan a large directory when a user explicitly selects it, but an
    omitted roots field can never silently become '/', a Windows drive root, '/data', or all
    mounted filesystems.
    """

    raw_roots = request.get("roots")
    if not isinstance(raw_roots, list):
        return []
    roots: list[Path] = []
    for item in raw_roots:
        value = str(item or "").strip()
        if value:
            roots.append(Path(value).expanduser())
    return roots


def _environment_deep_scan_allowed(
    scope: str,
    roots: list[Path],
    available_environments: int,
) -> bool:
    if scope == "full" and not roots:
        raise ValueError("full environment discovery requires at least one explicit root")
    if not roots:
        return False
    return scope == "full" or (scope == "auto" and available_environments == 0)


def _require_model_roots(roots: list[Path]) -> None:
    if not roots:
        raise ValueError("model discovery requires at least one explicit root")


def _model_scan_roots(scope: str, roots: list[Path]) -> list[Path]:
    """Require the durable request to carry concrete roots for every deep scan."""

    if scope not in {"directory", "full"}:
        raise ValueError("model discovery scope must be directory or full")
    _require_model_roots(roots)
    return roots


class _ModelManifest:
    """Task-local bounded-memory spool used before atomic cache publication."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._pending: list[dict[str, Any]] = []
        with closing(self._connect()) as database:
            with database:
                database.execute(
                    "CREATE TABLE IF NOT EXISTS models "
                    "(path_key TEXT PRIMARY KEY, payload_json TEXT NOT NULL)"
                )

    def _connect(self) -> sqlite3.Connection:
        database = sqlite3.connect(self.path, timeout=30)
        database.execute("PRAGMA busy_timeout=30000")
        return database

    def reset(self) -> None:
        with closing(self._connect()) as database:
            with database:
                database.execute("DELETE FROM models")

    def add(self, row: Mapping[str, Any]) -> None:
        self._pending.append(dict(row))
        if len(self._pending) >= _MODEL_BATCH_SIZE:
            self.flush()

    def flush(self) -> None:
        if not self._pending:
            return
        rows = self._pending
        self._pending = []
        with closing(self._connect()) as database:
            with database:
                database.executemany(
                    "INSERT OR REPLACE INTO models(path_key,payload_json) VALUES (?,?)",
                    (
                        (
                            _path_key(str(row.get("path") or "")),
                            json.dumps(row, ensure_ascii=False, sort_keys=True),
                        )
                        for row in rows
                    ),
                )

    def count(self) -> int:
        self.flush()
        with closing(self._connect()) as database:
            return int(database.execute("SELECT COUNT(*) FROM models").fetchone()[0])

    def rows(self) -> Iterable[dict[str, Any]]:
        self.flush()
        with closing(self._connect()) as database:
            with closing(database.execute(
                "SELECT payload_json FROM models ORDER BY path_key"
            )) as cursor:
                for row in cursor:
                    yield dict(json.loads(row[0]))


class ResourceDiscoveryHandler:
    def __init__(self, data_dir: str | Path) -> None:
        self.data_dir = Path(data_dir).expanduser().resolve()
        self.cache = DiscoveryCache(self.data_dir / CACHE_FILENAME)

    @staticmethod
    def _request(context) -> dict[str, Any]:
        request = context.artifacts.read_json(
            context.task.task_id, context.task.payload_ref, default=None
        )
        if not isinstance(request, dict):
            raise ValueError("resource discovery request is missing or invalid")
        return request

    @staticmethod
    def _cancelled(context) -> bool:
        return context.cancel_requested()

    def _publish_progress(
        self,
        context,
        *,
        discovery_type: str,
        stage: str,
        counters: Mapping[str, Any],
        current_item: object = "",
    ) -> None:
        current = str(current_item or "")
        payload = {
            "discovery_type": discovery_type,
            "stage": stage,
            "progress_determinate": False,
            "current_item": current,
            **{
                key: max(0, int(value))
                for key, value in counters.items()
                if isinstance(value, (int, float)) and not isinstance(value, bool)
            },
        }
        context.artifacts.atomic_write_json(context.task.task_id, PROGRESS_REF, payload)
        context.save_checkpoint(payload)
        context.repository.heartbeat(
            context.task.task_id,
            context.lease.lease_token,
            stage=stage,
            current_item=current,
        )
        if self._cancelled(context):
            raise InterruptedError("resource discovery cancelled")

    def _environment(self, context, request: Mapping[str, Any]):
        scope = str(request.get("scope") or "auto").strip().lower()
        if scope not in {"auto", "fast", "full"}:
            raise ValueError("environment discovery scope must be auto, fast, or full")
        generation = int(request.get("generation") or 0)
        if generation < 1:
            raise ValueError("resource discovery generation is invalid")
        roots = _explicit_roots(request)
        saved = _read_json_file(self.data_dir / "ultralytics_env.json")
        discovery_context = DiscoveryContext.from_system(
            project_root=Path.cwd(), saved_environment=saved
        )
        if roots:
            discovery_context = replace(
                discovery_context, ultralytics_roots=tuple(roots)
            )

        counters: dict[str, int] = {
            "scanned_dirs": 0,
            "python_candidates": 0,
            "validated_environments": 0,
            "available_environments": 0,
            "permission_errors": 0,
        }
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()

        def probe(path: Path, sources: Iterable[str]) -> None:
            key = _path_key(path)
            if key in seen:
                return
            seen.add(key)
            counters["python_candidates"] += 1
            self._publish_progress(
                context,
                discovery_type="ultralytics_environment",
                stage="validating_environment",
                counters=counters,
                current_item=path,
            )
            result = probe_python_environment(path)
            result["sources"] = sorted(set(str(item) for item in sources))
            rows.append(result)
            counters["validated_environments"] += 1
            if str(result.get("status") or "").upper() == "AVAILABLE":
                counters["available_environments"] += 1

        self._publish_progress(
            context,
            discovery_type="ultralytics_environment",
            stage="fast_discovery",
            counters=counters,
        )
        for candidate in discover_fast_python_candidates(discovery_context):
            probe(candidate.path, candidate.sources)

        should_scan = _environment_deep_scan_allowed(
            scope,
            roots,
            counters["available_environments"],
        )
        if should_scan:
            self._publish_progress(
                context,
                discovery_type="ultralytics_environment",
                stage="deep_discovery",
                counters=counters,
            )

            def on_progress(progress: dict[str, Any]) -> None:
                counters["scanned_dirs"] = int(progress.get("scanned_dirs") or 0)
                counters["permission_errors"] = int(progress.get("permission_errors") or 0)
                self._publish_progress(
                    context,
                    discovery_type="ultralytics_environment",
                    stage="deep_discovery",
                    counters=counters,
                    current_item=progress.get("current_path") or "",
                )

            report = scan_python_candidates(
                roots,
                on_item=lambda path: probe(path, ("deep_scan",)),
                on_progress=on_progress,
                cancel_requested=lambda: self._cancelled(context),
            )
            if report.cancelled:
                raise InterruptedError("resource discovery cancelled")
            counters["scanned_dirs"] = report.scanned_dirs
            counters["permission_errors"] = report.permission_errors

        ranked = rank_environments(rows)
        total = len(ranked)
        for index, row in enumerate(ranked):
            row["recommendation_rank"] = total - index
        published = self.cache.replace_environments(
            context.task.task_id, ranked, generation
        )
        result = {
            "ok": True,
            "discovery_type": "ultralytics_environment",
            "scope": scope,
            "generation": generation,
            "published": published,
            "deep_scan_performed": should_scan,
            "explicit_root_count": len(roots),
            **counters,
        }
        context.artifacts.atomic_write_json(context.task.task_id, RESULT_REF, result)
        self._publish_progress(
            context,
            discovery_type="ultralytics_environment",
            stage="completed",
            counters=counters,
        )
        return TaskStatus.SUCCEEDED, RESULT_REF

    def _models(self, context, request: Mapping[str, Any]):
        scope = str(request.get("scope") or "directory").strip().lower()
        if scope not in {"directory", "full"}:
            raise ValueError("model discovery scope must be directory or full")
        generation = int(request.get("generation") or 0)
        if generation < 1:
            raise ValueError("resource discovery generation is invalid")
        roots = _explicit_roots(request)
        scan_roots = _model_scan_roots(scope, roots)

        manifest = _ModelManifest(
            context.artifacts.artifact_path(context.task.task_id, _MODEL_MANIFEST_REF)
        )
        # A recovered scan may repeat safely. Rebuilding the task-local spool
        # makes removed files disappear while final cache publication remains atomic.
        manifest.reset()
        counters: dict[str, int] = {
            "scanned_dirs": 0,
            "models_found": 0,
            "permission_errors": 0,
        }
        self._publish_progress(
            context,
            discovery_type="local_models",
            stage="scanning_models",
            counters=counters,
        )

        def on_item(row: dict[str, Any]) -> None:
            manifest.add(row)

        def on_progress(progress: dict[str, Any]) -> None:
            counters["scanned_dirs"] = int(progress.get("scanned_dirs") or 0)
            counters["models_found"] = int(progress.get("models_found") or 0)
            counters["permission_errors"] = int(progress.get("permission_errors") or 0)
            self._publish_progress(
                context,
                discovery_type="local_models",
                stage="scanning_models",
                counters=counters,
                current_item=progress.get("current_path") or "",
            )

        report = scan_model_files(
            scan_roots,
            on_item=on_item,
            on_progress=on_progress,
            cancel_requested=lambda: self._cancelled(context),
        )
        if report.cancelled:
            raise InterruptedError("resource discovery cancelled")
        manifest.flush()
        counters.update(
            scanned_dirs=report.scanned_dirs,
            models_found=manifest.count(),
            permission_errors=report.permission_errors,
        )
        self._publish_progress(
            context,
            discovery_type="local_models",
            stage="publishing_cache",
            counters=counters,
        )
        published = self.cache.replace_models(
            context.task.task_id, manifest.rows(), generation
        )
        result = {
            "ok": True,
            "discovery_type": "local_models",
            "scope": scope,
            "generation": generation,
            "published": published,
            "explicit_root_count": len(roots),
            "scan_root_mode": "explicit",
            **counters,
        }
        context.artifacts.atomic_write_json(context.task.task_id, RESULT_REF, result)
        self._publish_progress(
            context,
            discovery_type="local_models",
            stage="completed",
            counters=counters,
        )
        return TaskStatus.SUCCEEDED, RESULT_REF

    def _mother_models(self, context, request: Mapping[str, Any]):
        roots = _explicit_roots(request)
        if request.get("scope") != "directory" or not roots:
            raise ValueError("mother model discovery requires frozen import directories")
        authorized = resolve_controller_scan_roots(self.data_dir, (str(root) for root in roots))
        self._publish_progress(context, discovery_type="mother_models", stage="scanning_models", counters={})
        report = scan_mother_models(authorized, excluded_paths=(str(row.get("path") or "") for row in list_assets(self.data_dir)))
        for item in report["items"]:
            item["candidate_id"] = candidate_identity(item)
        self._publish_progress(
            context, discovery_type="mother_models", stage="completed",
            counters={**report, "models_found": len(report["items"])},
        )
        context.artifacts.atomic_write_json(context.task.task_id, RESULT_REF, {
            **report, "scan_source": "central_worker", "discovery_type": "mother_models",
            "diagnostics": scan_diagnostics(report),
            "ok": report["status"] in {"COMPLETED", "PARTIAL"},
        })
        if report["status"] == "FAILED":
            return TaskStatus.FAILED, RESULT_REF, "MOTHER_MODEL_SCAN_FAILED"
        if report["status"] == "PARTIAL":
            return TaskStatus.PARTIAL_SUCCESS, RESULT_REF
        return TaskStatus.SUCCEEDED, RESULT_REF

    def _register_mother_model_item(self, row, authorized):
        key = row["candidate_id"]
        if key != candidate_identity(row) or not any(Path(row["path"]).is_relative_to(root) for root in authorized):
            raise MotherModelDiscoveryError(409, "候选文件已超出原扫描范围")
        existing = next((asset for asset in list_assets(self.data_dir) if key in asset.get("discovery_origins", [])), None)
        if existing:
            return {"status": "SKIPPED", "reason": "ALREADY_REGISTERED", "asset_id": existing["asset_id"],
                    "validation_status": existing["validation_status"], "sha256": existing["sha256"]}
        return {"status": "SUCCEEDED", **import_discovered_asset(self.data_dir, row, verify_official=False)}

    def _verify_mother_model_item(self, row):
        asset_id = row["asset_id"]
        asset = get_asset(self.data_dir, asset_id)
        if not asset or asset["sha256"] != row["sha256"]:
            raise MotherModelDiscoveryError(409, "冻结的资产摘要已变化，请重新选择")
        if asset_selection(self.data_dir, asset_id):
            return {"status": "SKIPPED", "reason": "ALREADY_VERIFIED", "asset_id": asset_id, "validation_status": "VERIFIED"}
        checked = verify_registered_asset(self.data_dir, asset_id)
        if checked.get("deduplicated"):
            return {"status": "SKIPPED", "reason": "VERIFICATION_IN_PROGRESS", "asset_id": asset_id,
                    "validation_status": "CHECKING"}
        passed = checked.get("validation_status") == "VERIFIED" and checked.get("trainable") is True
        return {"status": "SUCCEEDED" if passed else "FAILED", "asset_id": asset_id,
                "validation_status": checked["validation_status"], "reason": checked.get("validation_error", "")}

    def _mother_model_operation(self, context, request: Mapping[str, Any]):
        register = request["discovery_type"] == "mother_model_registration"
        authorized = []
        if register:
            if request.get("selection", {}).get("ownership") != "mother_model":
                raise ValueError("mother model ownership confirmation is missing")
            roots = _explicit_roots(request)
            if not roots:
                raise ValueError("registration scope is missing")
            authorized = [Path(root) for root in resolve_controller_scan_roots(self.data_dir, (str(root) for root in roots))]
        verify_new = register and request["selection"].get("action") == "register_and_verify"
        entries = request.get("items", [])
        if not isinstance(entries, list) or not 1 <= len(entries) <= 64:
            raise ValueError("registration range is invalid")
        progress_ref = "registration-progress.json"
        results = context.artifacts.read_json(context.task.task_id, progress_ref, default={})
        for row in entries:
            key = row["candidate_id"] if register else row["asset_id"]
            if key in results:
                continue
            context.assert_current_execution()
            context.heartbeat(stage="registering_model" if register else "verifying_model",
                              progress=100 * len(results) / len(entries), current_item=row["name"])
            if self._cancelled(context):
                raise InterruptedError("mother model registration cancelled")
            result = {"candidate_id": key, "name": row["name"]}
            try:
                result.update(self._register_mother_model_item(row, authorized) if register else self._verify_mother_model_item(row))
                if verify_new:
                    result.update(self._verify_mother_model_item(result))
            except MotherModelDiscoveryError as error:
                result.update(status="FAILED", reason=str(error))
            context.assert_current_execution()
            results[key] = result
            context.artifacts.atomic_write_json(context.task.task_id, progress_ref, results)

        items = list(results.values())
        counts = {status.lower(): sum(row["status"] == status for row in items)
                  for status in ("SUCCEEDED", "FAILED", "SKIPPED")}
        context.artifacts.atomic_write_json(context.task.task_id, RESULT_REF, {**counts, "pending": 0, "items": items})
        if counts["failed"] == len(entries):
            return TaskStatus.FAILED, RESULT_REF, "MOTHER_MODEL_OPERATION_FAILED"
        if counts["failed"]:
            return TaskStatus.PARTIAL_SUCCESS, RESULT_REF
        return TaskStatus.SUCCEEDED, RESULT_REF

    def run(self, context):
        request = self._request(context)
        discovery_type = str(request.get("discovery_type") or "").strip()
        if discovery_type == "ultralytics_environment":
            return self._environment(context, request)
        if discovery_type == "local_models":
            return self._models(context, request)
        if discovery_type == "mother_models":
            return self._mother_models(context, request)
        if discovery_type in {"mother_model_registration", "mother_model_verification"}:
            return self._mother_model_operation(context, request)
        raise ValueError("unsupported resource discovery type")

    def recover(self, context):
        # Discovery is read-only until atomic cache publication. Repeating it
        # is deterministic and never exposes a partial cache snapshot.
        return self.run(context)


def worker_registration(data_dir: Path):
    return {
        "handlers": {TaskKind.RESOURCE_DISCOVERY: ResourceDiscoveryHandler(data_dir)},
        "capabilities": {"resource.discovery"},
    }


__all__ = [
    "CACHE_FILENAME",
    "PROGRESS_REF",
    "RESULT_REF",
    "ResourceDiscoveryHandler",
    "worker_registration",
]
