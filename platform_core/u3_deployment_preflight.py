"""Read-only U3 PostgreSQL deployment preflight and SQLite rollback readiness.

This module never creates schemas, never writes business data and never switches
the production Picker.  Missing evidence is reported as blocked, not as empty.
"""
from __future__ import annotations

import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from .u3_shadow import SCHEMA_NAME, SCHEMA_VERSION, V4_TABLES, U3MigrationError, schema_checksum_for
from .material_repository import MATERIAL_READ_SCHEMA_VERSIONS
from .annotation_repository import _SCHEMA_VERSION as ANNOTATION_SCHEMA_VERSION


def _pg_state(dsn: str) -> dict[str, Any]:
    if not str(dsn or "").strip():
        return {"status": "UNAVAILABLE", "reason": "DSN_MISSING"}
    try:
        import psycopg
    except ImportError:
        return {"status": "UNAVAILABLE", "reason": "DRIVER_MISSING"}
    try:
        with psycopg.connect(dsn, connect_timeout=5) as connection:
            with connection.transaction():
                connection.execute("SET TRANSACTION READ ONLY")
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT to_regclass(%s)", (f"{SCHEMA_NAME}.schema_migration",)
                    )
                    present = cursor.fetchone()[0] is not None
                    if not present:
                        return {"status": "SCHEMA_MISSING", "schema_version": None}
                    cursor.execute(
                        f"SELECT max(version),COUNT(*) FROM {SCHEMA_NAME}.schema_migration"
                    )
                    version, migration_rows = cursor.fetchone()
                    version = int(version or 0)
                    checksum_matches = None
                    if version == SCHEMA_VERSION:
                        cursor.execute(
                            f"SELECT version,checksum FROM {SCHEMA_NAME}.schema_migration ORDER BY version"
                        )
                        applied = cursor.fetchall()
                        try:
                            checksum_matches = bool(applied) and all(
                                str(checksum) == schema_checksum_for(int(recorded))
                                for recorded, checksum in applied
                            )
                        except (U3MigrationError, ValueError, TypeError):
                            checksum_matches = False
                    required = (
                        "material", "material_label", "material_annotation_scope",
                        "annotation", "annotation_label_reference", "evidence_row",
                        "table_state", "store_revision", "u3_projection_baseline",
                        "negative_pool_member", "negative_pool_category", "negative_pool_link",
                        "negative_pool_algorithm_member", *V4_TABLES,
                    )
                    missing = []
                    for table in required:
                        cursor.execute(
                            "SELECT to_regclass(%s)", (f"{SCHEMA_NAME}.{table}",)
                        )
                        if cursor.fetchone()[0] is None:
                            missing.append(table)
                    return {
                        "status": "AVAILABLE",
                        "schema_version": version,
                        "migration_rows": int(migration_rows or 0),
                        "supports_u3": version == SCHEMA_VERSION,
                        "migration_checksums_match": checksum_matches,
                        "missing_tables": missing,
                        "projection_tables": not missing,
                    }
    except Exception as error:  # noqa: BLE001 - deployment preflight boundary
        return {"status": "UNAVAILABLE", "reason": str(error)[:300]}


def _sqlite_owner_state(project: Path) -> dict[str, Any]:
    materials = project / "materials.sqlite3"
    annotations = project / "annotations.sqlite3"
    if not materials.is_file() or not annotations.is_file():
        return {"status": "INCOMPLETE", "reason": "SQLITE_OWNER_MISSING"}
    try:
        with closing(sqlite3.connect(
            materials.resolve().as_uri() + "?mode=ro", uri=True, timeout=5
        )) as database:
            database.execute("PRAGMA query_only=ON")
            material_schema = int(database.execute("PRAGMA user_version").fetchone()[0])
            if material_schema not in MATERIAL_READ_SCHEMA_VERSIONS:
                return {"status": "INCOMPLETE", "reason": "MATERIAL_SCHEMA_UNSUPPORTED", "schema": material_schema}
            material_tables = {
                str(row[0]) for row in database.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            required_material = {
                "materials", "material_meta", "material_labels",
                "material_annotation_scopes", "material_retirements",
                "owner_change_log", "owner_change_meta",
            }
            if not required_material <= material_tables:
                return {"status": "INCOMPLETE", "reason": "MATERIAL_TABLES_MISSING"}
            log_table = "owner_change_meta" in material_tables
            hwm = {
                str(row[0]): int(row[1])
                for row in database.execute(
                    "SELECT stream,last_sequence FROM owner_change_meta"
                )
            } if log_table else {}
        with closing(sqlite3.connect(
            annotations.resolve().as_uri() + "?mode=ro", uri=True, timeout=5
        )) as database:
            database.execute("PRAGMA query_only=ON")
            annotation_schema = int(
                database.execute("PRAGMA user_version").fetchone()[0]
            )
            if annotation_schema != ANNOTATION_SCHEMA_VERSION:
                return {"status": "INCOMPLETE", "reason": "ANNOTATION_SCHEMA_UNSUPPORTED", "schema": annotation_schema}
            annotation_tables = {
                str(row[0]) for row in database.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            if not {"annotations", "annotation_meta", "owner_change_log"} <= annotation_tables:
                return {"status": "INCOMPLETE", "reason": "ANNOTATION_TABLES_MISSING"}
        meta = {}
        if (project / "meta.json").is_file():
            import json
            try:
                meta = json.loads((project / "meta.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return {"status": "INCOMPLETE", "reason": "PROJECT_META_UNREADABLE"}
        return {
            "status": "AVAILABLE",
            "project_id": str(meta.get("id") or "") if isinstance(meta, dict) else "",
            "materials_schema": material_schema,
            "annotations_schema": annotation_schema,
            "change_log": bool(log_table),
            "high_water_marks": hwm,
        }
    except sqlite3.Error as error:
        return {"status": "INCOMPLETE", "reason": str(error)[:300]}


def preflight(
    data_dir: str | Path, dsn: str, *, max_projects: int = 500,
) -> dict[str, Any]:
    """Read-only prerequisite assessment; never initializes or writes."""
    root = Path(data_dir)
    projects_root = root / "projects"
    candidates = sorted(
        path for path in projects_root.iterdir()
        if path.is_dir() and any(
            (path / name).is_file() for name in ("meta.json", "materials.sqlite3", "annotations.sqlite3")
        )
    ) if projects_root.is_dir() else []
    blockers: list[str] = []
    if len(candidates) > int(max_projects):
        blockers.append(f"PROJECT_SCAN_UNBOUNDED:{len(candidates)}")
    projects = candidates[: int(max_projects)]
    pg = _pg_state(dsn)
    owners = {
        project.name: _sqlite_owner_state(project) for project in projects
    }
    if pg.get("status") != "AVAILABLE":
        blockers.append(f"PG_{pg.get('status')}")
    elif not pg.get("supports_u3"):
        blockers.append("PG_SCHEMA_VERSION_TOO_NEW" if pg["schema_version"] > SCHEMA_VERSION else "PG_SCHEMA_VERSION_TOO_OLD")
    else:
        if not pg.get("projection_tables"):
            blockers.append("PG_U3_TABLES_MISSING")
        if pg.get("migration_checksums_match") is not True:
            blockers.append("PG_SCHEMA_CHECKSUM_MISMATCH")
    if not projects:
        blockers.append("NO_PROJECTS")
    for name, state in owners.items():
        if state.get("status") != "AVAILABLE":
            blockers.append(f"OWNER_UNREADABLE:{name}")
    try:
        disk = shutil.disk_usage(root if root.exists() else root.parent)
        disk_state = {
            "total": disk.total, "used": disk.used, "free": disk.free,
        }
    except OSError:
        disk_state = {"status": "UNAVAILABLE"}
        blockers.append("DISK_UNAVAILABLE")
    return {
        "status": "READY" if not blockers else "BLOCKED",
        "blockers": blockers,
        "data_dir": str(root),
        "projects": owners,
        "postgres": pg,
        "disk": disk_state,
        "sync_default_enabled": False,
        "read_switch_enabled": False,
        "writes_performed": False,
    }


def rollback_readiness(data_dir: str | Path, dsn: str) -> dict[str, Any]:
    """Confirm the SQLite owner remains usable while PG stays a projection."""
    state = preflight(data_dir, dsn)
    scan_incomplete = any(blocker.startswith("PROJECT_SCAN_UNBOUNDED:") for blocker in state["blockers"])
    owners_ok = not scan_incomplete and bool(state["projects"]) and all(
        row.get("status") == "AVAILABLE" for row in state["projects"].values()
    )
    return {
        "sqlite_owner_available": owners_ok,
        "postgres_projection_status": state["postgres"].get("status"),
        "stop_sync_required": True,
        "keep_pg_projection": True,
        "keep_owner_data": True,
        "read_switch_enabled": False,
        "ready": owners_ok and state["postgres"].get("status") == "AVAILABLE",
        "blockers": [] if owners_ok else ["SQLITE_OWNER_UNAVAILABLE"],
    }
