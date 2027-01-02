"""One-click historical data migration for the U3 material/GT domain.

The authoritative SQLite source is only read through ``export_project_snapshot``;
files are never moved or deleted. PostgreSQL import is transactional per project
and the checkpoint is updated only after a project commits.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
from pathlib import Path
from typing import Any, Iterable, Mapping

from .algorithm_migration import (
    export_source_snapshot_v2,
    import_snapshot as import_algorithm_snapshot,
    verify_migration as verify_algorithm_migration,
)
from .algorithm_postgres_schema import ensure_schema as ensure_algorithm_schema
from .storage_source_migration import (
    export_snapshot as export_storage_snapshot,
    export_target_snapshot,
    import_snapshot as import_storage_snapshot,
    reconcile as reconcile_storage,
)
from .storage_source_postgres_schema import ensure_schema as ensure_storage_schema
from .u3_shadow import (
    ensure_schema, export_project_snapshot, import_project_snapshot,
    read_target_snapshot, reconcile,
)

MAX_PROJECTS = 500
STORAGE_SCOPE = "platform"
BACKUP_DATABASES = ("materials.sqlite3", "annotations.sqlite3", "algorithms.sqlite3", "tasks.sqlite3")


def backup_required_bytes(project_dir: Path) -> int:
    total = 0
    for name in BACKUP_DATABASES:
        source = Path(project_dir) / name
        if source.is_file():
            total += source.stat().st_size
    return total


def backup_project(project_dir: Path, destination: Path) -> dict[str, Any]:
    """Consistent SQLite backup of the authoritative databases before import."""
    destination.mkdir(parents=True, exist_ok=True)
    rows = []
    for name in BACKUP_DATABASES:
        source = Path(project_dir) / name
        if not source.is_file():
            continue
        target = destination / name
        with sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True) as src:
            with sqlite3.connect(target) as dst:
                src.backup(dst)
        rows.append({"database": name, "bytes": target.stat().st_size})
    manifest = {"project_id": Path(project_dir).name, "databases": rows}
    (destination / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8",
    )
    return manifest


def target_database_fingerprint(dsn: str) -> str:
    """Identify the target PostgreSQL database without persisting the DSN."""
    return hashlib.sha256(str(dsn or "").strip().encode("utf-8")).hexdigest()


def project_source_revision(project_dir: Path) -> str:
    """Revision of the SQLite source owner, used to re-verify resumed projects."""
    try:
        snapshot = export_project_snapshot(project_dir, Path(project_dir).name)
    except Exception as error:  # noqa: BLE001 - an unreadable source is not resumable
        basis: dict[str, Any] = {"unreadable": type(error).__name__}
    else:
        basis = {
            "owner_revision": snapshot.get("owner_revision"),
            "counts": snapshot.get("counts") or {},
        }
    return hashlib.sha256(
        json.dumps(basis, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


def resume_entry_matches(
    entry: Mapping[str, Any], *, target_fingerprint: str, source_revision: str,
) -> bool:
    """A resumed project is skipped only for the same target DB and source data."""
    if not isinstance(entry, Mapping):
        return False
    if str(entry.get("target_fingerprint") or "") != str(target_fingerprint):
        return False
    recorded = str(entry.get("source_revision") or "")
    return bool(recorded) and recorded == str(source_revision)



def target_still_matches(
    connection, project_dir: Path, project_id: str, *,
    exporter=export_project_snapshot, target_reader=read_target_snapshot,
    reconciler=reconcile,
) -> bool:
    """A resumed project is skipped only if the target still equals the source.

    A checkpoint mark proves what once happened, not that the target rows still
    exist (another operator could have dropped or edited them). Unreadable
    source/target states are treated as a mismatch so the project is imported
    and verified again instead of being trusted blindly.
    """
    try:
        snapshot = exporter(project_dir, project_id)
        target = target_reader(connection, project_id)
        return bool((reconciler(snapshot, target) or {}).get("same"))
    except Exception:  # noqa: BLE001 - never resume on unverifiable state
        return False


def _checkpoint_path(data_dir: Path, task_id: str) -> Path:
    return data_dir / "migration_center" / f"{task_id}.json"


def _write_checkpoint(path: Path, value: Mapping[str, Any]) -> None:
    """Atomic checkpoint: a crash never leaves a half-written resume state."""
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(dict(value), ensure_ascii=False, indent=2), encoding="utf-8",
    )
    os.replace(temporary, path)


def load_checkpoint(data_dir: str | Path, task_id: str) -> dict[str, Any] | None:
    """Read one migration checkpoint; a foreign or unreadable file is not resumable."""
    path = _checkpoint_path(Path(data_dir), str(task_id))
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(value, dict) or str(value.get("task_id") or "") != str(task_id):
        return None
    return value


def seed_resume_checkpoint(
    data_dir: str | Path, task_id: str, previous: Mapping[str, Any],
    *, target_fingerprint: str = "",
) -> int:
    """Start a new task from a previous checkpoint's completed projects only.

    Failed projects from the previous run are retried, so their stale failure
    entries must not survive into the new checkpoint.
    """
    completed = previous.get("completed")
    completed = dict(completed) if isinstance(completed, Mapping) else {}
    state = {"task_id": str(task_id), "completed": completed, "failed": {},
             "target_fingerprint": str(target_fingerprint or "")}
    path = _checkpoint_path(Path(data_dir), str(task_id))
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_checkpoint(path, state)
    return len(completed)


def project_authority_state(project_dir: str | Path) -> str:
    """Classify the project's authority: sqlite / postgresql / corrupt / unknown.

    A broken or unreadable admission record must never be read as "still
    SQLite": importing the stale source could overwrite PostgreSQL rows.
    """
    from .material_repository import material_store_admission, material_store_admission_path

    path = Path(material_store_admission_path(project_dir))
    if not path.is_file():
        return "sqlite"
    try:
        record = material_store_admission(project_dir)
    except OSError:
        return "unknown"
    except Exception:  # noqa: BLE001 - malformed admission is corrupt, never sqlite
        return "corrupt"
    if record is None:
        return "corrupt"
    return "postgresql" if str(record.get("provider") or "") == "postgresql" else "corrupt"


def project_pg_authority(project_dir: str | Path) -> bool:
    """True only for a readable, admitted PostgreSQL authority record."""
    return project_authority_state(project_dir) == "postgresql"


def algorithm_pg_authority(connection, project_id: str) -> bool:
    """True when U1 already switched this project's algorithm owner to PostgreSQL."""
    from .algorithm_cutover import cutover_status

    state = cutover_status(connection, project_id)
    return str(state.get("authoritative_provider") or "").lower() in {"postgresql", "postgres"}


def storage_pg_authority(storage_path: str | Path) -> bool:
    """True when the storage source owner is already PostgreSQL."""
    from .storage_source_cutover import cutover_status

    return str(cutover_status(storage_path).get("state") or "") == "POSTGRES"


def migration_states(data_dir: str | Path) -> dict[str, dict[str, str]]:
    """Per-project migration/takeover state from the newest readable checkpoint."""
    root = Path(data_dir) / "migration_center" / "checkpoints"
    states: dict[str, dict[str, str]] = {}
    if not root.is_dir():
        return states
    for path in sorted(root.glob("*.json"), key=lambda item: item.stat().st_mtime, reverse=True):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        task_id = str(payload.get("task_id") or path.stem)
        protected = payload.get("authority_protected") or []
        for project_id in protected:
            states.setdefault(str(project_id), {"state": "protected", "task_id": task_id})
        for project_id in (payload.get("failed") or {}):
            states.setdefault(str(project_id), {"state": "failed", "task_id": task_id})
        for project_id in (payload.get("completed") or {}):
            states.setdefault(str(project_id), {"state": "completed", "task_id": task_id})
    return states


def scan(data_dir: str | Path) -> dict[str, Any]:
    data = Path(data_dir)
    projects_root = data / "projects"
    projects: list[dict[str, Any]] = []
    totals: dict[str, int] = {}
    states = migration_states(data)
    if projects_root.is_dir():
        for project_dir in sorted(projects_root.iterdir())[:MAX_PROJECTS]:
            if not project_dir.is_dir():
                continue
            project_id = project_dir.name
            has_owner = (
                (project_dir / "materials.sqlite3").is_file()
                or (project_dir / "annotations.sqlite3").is_file()
            )
            counts: dict[str, int] = {}
            owner_revision = None
            status = "NO_OWNER"
            error_text = ""
            if has_owner:
                try:
                    snapshot = export_project_snapshot(project_dir, project_id)
                except Exception as error:  # noqa: BLE001 - unreadable owner is an anomaly
                    status = "UNREADABLE"
                    error_text = str(error)[:500]
                else:
                    status = "READY"
                    counts = {
                        str(key): int(value)
                        for key, value in (snapshot.get("counts") or {}).items()
                    }
                    owner_revision = snapshot.get("owner_revision")
            algorithms_db = project_dir / "algorithms.sqlite3"
            if algorithms_db.is_file():
                try:
                    with sqlite3.connect(f"{algorithms_db.resolve().as_uri()}?mode=ro", uri=True) as database:
                        counts["algorithms.algorithms"] = int(database.execute("SELECT COUNT(*) FROM algorithms").fetchone()[0])
                        counts["algorithms.versions"] = int(database.execute("SELECT COUNT(*) FROM algorithm_versions").fetchone()[0])
                except sqlite3.Error:
                    counts["algorithms.unreadable"] = 1
            for key, value in counts.items():
                totals[key] = totals.get(key, 0) + value
            projects.append({
                "project_id": project_id,
                "pg_authority": project_pg_authority(project_dir),
                "status": status,
                "owner": has_owner,
                "owner_revision": owner_revision,
                "error": error_text,
                "counts": counts,
                "has_data": bool(counts),
                "migration": states.get(project_id, {"state": "pending", "task_id": ""}),
            })
    storage = {"status": "ABSENT", "source_count": 0}
    storage_path = data / "storage" / "storage_sources.sqlite3"
    if storage_path.is_file():
        try:
            snapshot = export_storage_snapshot(storage_path, STORAGE_SCOPE)
        except Exception as error:  # noqa: BLE001 - unreadable owner is an anomaly
            storage = {"status": "ERROR", "error": str(error)[:500], "source_count": 0}
        else:
            storage = {"status": "READY", "source_count": len(snapshot.get("rows") or [])}
            totals["storage.sources"] = storage["source_count"]
    return {
        "ok": True,
        "source": "sqlite",
        "target": "postgresql",
        "projects": projects,
        "project_count": len(projects),
        "totals": totals,
        "storage": storage,
        "truncated": len(projects) >= MAX_PROJECTS,
    }


def list_project_ids(data_dir: str | Path) -> list[str]:
    """Every real project directory, never truncated by the scan page cap."""
    root = Path(data_dir) / "projects"
    if not root.is_dir():
        return []
    return sorted(row.name for row in root.iterdir() if row.is_dir())


def migrate(
    data_dir: str | Path,
    *,
    dsn: str,
    task_id: str,
    project_ids: Iterable[str] | None = None,
    on_progress: Any = None,
    should_cancel: Any = None,
) -> dict[str, Any]:
    import psycopg

    data = Path(data_dir)
    if not str(dsn or "").strip():
        raise ValueError("PostgreSQL DSN is required")
    checkpoint = _checkpoint_path(data, task_id)
    checkpoint.parent.mkdir(parents=True, exist_ok=True)
    state = {"task_id": task_id, "completed": {}, "failed": {}}
    if checkpoint.is_file():
        try:
            loaded = json.loads(checkpoint.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError(
                "migration checkpoint is unreadable; start a new migration task"
            ) from error
        if not isinstance(loaded, dict) or str(loaded.get("task_id") or "") != task_id:
            raise ValueError("migration checkpoint does not belong to this task")
        state.update(loaded)
    target_fingerprint = target_database_fingerprint(dsn)
    selected = list(project_ids or [])
    if not selected:
        # The scan view is capped for the page; a full migration must still
        # cover every project directory.
        selected = list_project_ids(data)
    unknown = [project_id for project_id in selected if not (data / "projects" / project_id).is_dir()]
    if unknown:
        raise ValueError("unknown migration project(s): " + ", ".join(unknown[:10]))
    imported = 0
    free = shutil.disk_usage(data).free
    storage_path = data / "storage" / "storage_sources.sqlite3"
    required = sum(backup_required_bytes(data / "projects" / pid) for pid in selected)
    if storage_path.is_file():
        required += storage_path.stat().st_size
    if required and free < int(required * 1.2):
        raise ValueError(
            f"insufficient backup space: required={int(required * 1.2)} free={free}"
        )
    with psycopg.connect(dsn) as connection:
        ensure_schema(connection)
        ensure_algorithm_schema(connection, allow_upgrade=True)
        # Schema DDL opens a transaction; the snapshot import requires an idle
        # connection (no implicit transaction) before it starts.
        connection.commit()
        storage_result = None
        if storage_path.is_file():
            try:
                storage_switched = storage_pg_authority(storage_path)
            except Exception as error:  # noqa: BLE001 - unknown authority blocks import
                raise ValueError(
                    "storage-source authority is unreadable; refusing to import "
                    "over PostgreSQL"
                ) from error
            if storage_switched:
                storage_result = {"skipped": "postgresql_authority"}
            else:
                storage_backup = data / "migration_center" / "backups" / task_id / "storage_sources.sqlite3"
                storage_backup.parent.mkdir(parents=True, exist_ok=True)
                with sqlite3.connect(f"{storage_path.resolve().as_uri()}?mode=ro", uri=True) as src:
                    with sqlite3.connect(storage_backup) as dst:
                        src.backup(dst)
                ensure_storage_schema(connection, allow_upgrade=True)
                storage_snapshot = export_storage_snapshot(storage_path, STORAGE_SCOPE)
                storage_result = import_storage_snapshot(connection, storage_snapshot)
                storage_target = export_target_snapshot(connection, STORAGE_SCOPE)
                storage_verification = reconcile_storage(storage_snapshot, storage_target)
                if storage_verification.get("same") is not True:
                    raise ValueError("storage-source migration verification mismatch")
                storage_result = {**storage_result, "verified": True}
        for project_id in selected:
            if should_cancel is not None and should_cancel():
                raise InterruptedError("legacy migration cancelled")
            if project_id in state["completed"]:
                revision = project_source_revision(data / "projects" / project_id)
                if resume_entry_matches(
                    state["completed"][project_id],
                    target_fingerprint=target_fingerprint,
                    source_revision=revision,
                ) and target_still_matches(connection, data / "projects" / project_id, project_id):
                    continue
                # A different target database or changed source data must be
                # imported and verified again, never skipped on a stale mark.
                state["completed"].pop(project_id, None)
            project_dir = data / "projects" / project_id
            authority = project_authority_state(project_dir)
            if authority in {"corrupt", "unknown"}:
                raise ValueError(
                    f"project {project_id} authority is {authority}; refusing to import "
                    "the stale SQLite source over PostgreSQL"
                )
            if authority == "postgresql" or algorithm_pg_authority(connection, project_id):
                # PostgreSQL is already the authoritative writer for this project.
                # Re-importing the stale SQLite source would overwrite newer PG rows.
                state.setdefault("authority_protected", []).append(project_id)
                _write_checkpoint(checkpoint, state)
                continue
            try:
                backup_dir = data / "migration_center" / "backups" / task_id / project_id
                backup = backup_project(project_dir, backup_dir)
                algorithm_db = project_dir / "algorithms.sqlite3"
                algorithm_result = None
                if algorithm_db.is_file():
                    algorithm_snapshot = export_source_snapshot_v2(algorithm_db, project_id)
                    algorithm_result = import_algorithm_snapshot(
                        connection, algorithm_snapshot, actor="migration-center",
                        run_id=task_id,
                    )
                    algorithm_report = verify_algorithm_migration(connection, algorithm_snapshot)
                    if str(algorithm_report.get("verdict") or "") != "OK":
                        raise RuntimeError("algorithm migration verification mismatch")
                    connection.commit()
                u3_owner = (project_dir / "materials.sqlite3").is_file() or (project_dir / "annotations.sqlite3").is_file()
                if u3_owner:
                    snapshot = export_project_snapshot(project_dir, project_id)
                    result = import_project_snapshot(connection, snapshot, mode="full")
                    # The target snapshot/read guards require no open transaction;
                    # the import commits its own writes, but a driver-level
                    # transaction may still be pending here.
                    connection.commit()
                    target = read_target_snapshot(connection, project_id)
                    comparison = reconcile(snapshot, target)
                    if comparison.get("same") is not True:
                        raise RuntimeError("migration verification mismatch")
                else:
                    result = {"skipped": "no_u3_owner"}
            except Exception as error:  # noqa: BLE001 - isolate one project
                state["failed"][project_id] = str(error)[:1000]
                # A failed statement aborts the PostgreSQL transaction; without
                # an explicit rollback every later project would fail too.
                try:
                    connection.rollback()
                except Exception:  # noqa: BLE001 - keep the original failure
                    pass
            else:
                state["completed"][project_id] = {
                    **result,
                    "target_fingerprint": target_fingerprint,
                    "source_revision": project_source_revision(project_dir),
                    "backup": str((backup_dir / "manifest.json").relative_to(data)),
                    "verified": True,
                    "verification_checks": {
                        key: bool((value or {}).get("ok"))
                        for key, value in (comparison.get("checks") or {}).items()
                    } if u3_owner else {},
                    "backup_databases": len(backup.get("databases") or []),
                    "algorithm": algorithm_result,
                }
                state["failed"].pop(project_id, None)
                imported += 1
            _write_checkpoint(checkpoint, state)
            if on_progress is not None:
                on_progress({"project_id": project_id, "completed": len(state["completed"]), "failed": len(state["failed"]), "total": len(selected)})
    return {
        "ok": not state["failed"],
        "task_id": task_id,
        "imported": imported,
        "completed": len(state["completed"]),
        "failed": state["failed"],
        "checkpoint": str(checkpoint.relative_to(data)),
        "storage": storage_result,
        "acceptance": {
            "projects_completed": len(state["completed"]),
            "projects_failed": len(state["failed"]),
            "storage_verified": bool((storage_result or {}).get("verified")),
            "u1_verified": sum(
                1 for row in state["completed"].values() if row.get("algorithm")
            ),
            "u3_verified": sum(
                1 for row in state["completed"].values() if row.get("verification_checks")
            ),
        },
    }
