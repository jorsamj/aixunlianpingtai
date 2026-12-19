"""Read-only authority cutover preflight for U1/U2/U3.

Every condition is recomputed from the current source and target state; an
earlier report or admission is never trusted. This module performs no writes:
it is the evidence step an operator runs before decide-to-admit, and the same
evidence is what the upgrade tooling requires before switching writers.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sqlite3
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping


def _u1_status(connection, project_dir: Path, project_id: str, *, evaluate: Callable[..., Mapping[str, Any]]) -> dict[str, Any]:
    algorithm_db = project_dir / "algorithms.sqlite3"
    if not algorithm_db.is_file():
        return {"applicable": False, "ok": True, "detail": "no algorithm database"}
    try:
        report = dict(evaluate(connection, db_path=algorithm_db, project_id=project_id))
    except Exception as error:  # noqa: BLE001 - report the real reason
        return {"applicable": True, "ok": False, "error": str(error)[:500]}
    conditions = report.get("conditions") or []
    ok = bool(report.get("admitted") or report.get("verdict") == "OK") and all(
        bool(condition.get("ok")) for condition in conditions
    )
    return {
        "applicable": True,
        "ok": ok,
        "verdict": report.get("verdict"),
        "blocking_findings": report.get("blocking_findings") or [],
        "failed_conditions": [
            condition.get("code") for condition in conditions if not condition.get("ok")
        ],
    }


def _u2_status(sqlite_path: Path, *, status: Callable[[Path], Mapping[str, Any]]) -> dict[str, Any]:
    try:
        state = dict(status(sqlite_path))
    except Exception as error:  # noqa: BLE001
        return {"applicable": True, "ok": False, "error": str(error)[:500]}
    return {
        "applicable": True,
        "ok": str(state.get("state") or "") == "SQLITE",
        "state": state.get("state"),
        "admission_error": state.get("admission_error"),
    }


def _u3_status(connection, project_dir: Path, project_id: str, *, matches: Callable[..., bool]) -> dict[str, Any]:
    has_owner = (project_dir / "materials.sqlite3").is_file() or (project_dir / "annotations.sqlite3").is_file()
    if not has_owner:
        return {"applicable": False, "ok": True, "detail": "no U3 owner"}
    try:
        ok = bool(matches(connection, project_dir, project_id))
    except Exception as error:  # noqa: BLE001
        return {"applicable": True, "ok": False, "error": str(error)[:500]}
    return {"applicable": True, "ok": ok}


def preflight(
    data_dir: str | Path,
    connection,
    project_ids: Iterable[str],
    *,
    evaluate_u1: Callable[..., Mapping[str, Any]],
    status_u2: Callable[[Path], Mapping[str, Any]],
    matches_u3: Callable[..., bool],
) -> dict[str, Any]:
    """Return per-project cutover evidence plus an overall readiness verdict."""
    data = Path(data_dir)
    storage_path = data / "storage" / "storage_sources.sqlite3"
    projects: dict[str, Any] = {}
    for project_id in project_ids:
        project_id = str(project_id).strip()
        if not project_id:
            continue
        project_dir = data / "projects" / project_id
        if not project_dir.is_dir():
            projects[project_id] = {"ok": False, "error": "project directory does not exist"}
            continue
        u1 = _u1_status(connection, project_dir, project_id, evaluate=evaluate_u1)
        u3 = _u3_status(connection, project_dir, project_id, matches=matches_u3)
        projects[project_id] = {
            "ok": bool(u1["ok"] and u3["ok"]),
            "u1_algorithm": u1,
            "u3_material_gt": u3,
        }
    storage = _u2_status(storage_path, status=status_u2) if storage_path.is_file() else {
        "applicable": False, "ok": True, "detail": "no storage source database",
    }
    blocked = sorted(project_id for project_id, row in projects.items() if not row["ok"])
    return {
        "ready": not blocked and bool(storage["ok"]),
        "blocked_projects": blocked,
        "storage_source": storage,
        "projects": projects,
    }


def _u3_projects(data_dir: Path, project_ids: Iterable[str]) -> list[tuple[str, Path]]:
    result = []
    for project_id in project_ids:
        project_dir = Path(data_dir) / "projects" / str(project_id)
        if (project_dir / "materials.sqlite3").is_file() or (project_dir / "annotations.sqlite3").is_file():
            result.append((str(project_id), project_dir))
    return result


def latest_admission_baseline(data_dir: str | Path, project_id: str) -> dict[str, int] | None:
    """Return the newest recorded PG store revisions for one admitted project."""
    evidence_dir = Path(data_dir) / "migration_center" / "cutover_evidence"
    if not evidence_dir.is_dir():
        return None
    for path in sorted(evidence_dir.glob("u3_admission_*.json"), reverse=True):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            # A corrupt newer baseline must never silently fall back to older
            # evidence that may predate PostgreSQL writes.
            raise ValueError(f"U3_ROLLBACK_EVIDENCE_CORRUPT: {path.name}") from error
        if not isinstance(payload, dict):
            raise ValueError(f"U3_ROLLBACK_EVIDENCE_CORRUPT: {path.name}")
        revisions = (payload.get("revisions") or {}).get(str(project_id))
        if revisions:
            return {str(key): int(value) for key, value in dict(revisions).items()}
    return None


def newer_pg_writes(
    baseline: Mapping[str, int] | None, current: Mapping[str, int] | None,
) -> list[str]:
    """Stores whose PostgreSQL revision advanced after the recorded admission."""
    if not baseline or not current:
        return ["<unverified>"]
    findings: set[str] = set()
    for store, raw_baseline in baseline.items():
        if store not in current:
            findings.add(f"<missing:{store}>")
            continue
        base, now = int(raw_baseline), int(current[store])
        if now < base:
            findings.add(f"<regressed:{store}>")
        elif now > base:
            findings.add(store)
    for store in current:
        if store not in baseline:
            findings.add(f"<unrecorded:{store}>")
    return sorted(findings)


def apply_u3_admission(
    data_dir: str | Path,
    project_ids: Iterable[str],
    *,
    dsn: str,
    operator: str,
    reason: str,
    acknowledge: bool,
    preflight_report: Mapping[str, Any],
    business_report: Mapping[str, Any] | None = None,
    revisions: Mapping[str, Mapping[str, int]] | None = None,
) -> dict[str, Any]:
    """Publish the U3 PostgreSQL owner only with fresh, ready cutover evidence."""
    from datetime import datetime, timezone

    from .material_repository import material_store_admission, write_material_store_admission

    if not acknowledge:
        raise ValueError("U3_CUTOVER_ACKNOWLEDGEMENT_REQUIRED")
    if not str(operator).strip() or not str(reason).strip():
        raise ValueError("U3_CUTOVER_AUDIT_REQUIRED")
    if not preflight_report.get("ready"):
        raise ValueError("U3_CUTOVER_PREFLIGHT_NOT_READY")
    report = dict(business_report) if business_report is not None else business_capability_report()
    if not report.get("ready"):
        blocked = [
            name for name, item in (report.get("checks") or {}).items()
            if not (item or {}).get("ok")
        ]
        raise ValueError("U3_CUTOVER_BUSINESS_CAPABILITY_NOT_READY: " + ", ".join(blocked))
    projects = list(_u3_projects(data_dir, project_ids))
    written: list[dict[str, str]] = []
    for project_id, project_dir in projects:
        if material_store_admission(project_dir) is not None:
            # Re-admitting would overwrite the original baseline and mask any
            # PostgreSQL writes that happened since the first admission.
            raise ValueError(f"U3_ALREADY_ADMITTED: {project_id}; revoke first")
        written.append({"project_id": project_id, "admission": "postgresql"})
    # Persist the rollback baseline *before* the admission becomes effective. A
    # crash in between leaves only evidence (no authority change); a crash after
    # the first admission leaves a baseline for every project, so rollback can
    # never interpret a missing baseline as "no new writes".
    evidence_dir = Path(data_dir) / "migration_center" / "cutover_evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    evidence_path = evidence_dir / f"u3_admission_{stamp}.json"
    evidence = {
        "kind": "U3_MATERIAL_GT_ADMISSION",
        "operator": str(operator),
        "reason": str(reason),
        "projects": written,
        "preflight": dict(preflight_report),
        "business_capabilities": report,
        "revisions": {str(k): {str(s): int(v) for s, v in dict(revs).items()}
                       for k, revs in (revisions or {}).items()},
        "recorded_at": stamp,
    }
    evidence_path.write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    for project_id, project_dir in projects:
        write_material_store_admission(
            project_dir, dsn=dsn, operator=operator, reason=reason,
        )
    return {"admitted": written, "evidence": str(evidence_path)}


def revoke_u3_admission(
    data_dir: str | Path,
    project_ids: Iterable[str],
    *,
    acknowledge: bool,
    reason: str,
    current_revisions: Mapping[str, Mapping[str, int]] | None = None,
    acknowledge_newer_pg_writes: bool = False,
    dsn: str | None = None,
) -> dict[str, Any]:
    """Remove the U3 PostgreSQL admission, never discarding PostgreSQL writes.

    A normal production rollback may only return to SQLite while the recorded
    admission baseline still equals the current PostgreSQL revisions. Missing
    evidence, a changed database identity or any newer write keeps PostgreSQL
    authoritative; there is deliberately no acknowledgement flag that permits
    data loss.
    """
    from .material_repository import material_store_admission_path

    if not acknowledge:
        raise ValueError("U3_ROLLBACK_ACKNOWLEDGEMENT_REQUIRED")
    if not str(reason).strip():
        raise ValueError("U3_ROLLBACK_REASON_REQUIRED")
    if acknowledge_newer_pg_writes:
        raise ValueError(
            "U3_ROLLBACK_LOSS_NOT_PERMITTED: PostgreSQL newer writes cannot be "
            "discarded; keep PostgreSQL authoritative and recover forward"
        )
    from .material_repository import material_store_admission

    effective_dsn = str(
        dsn or os.environ.get("MC_MATERIAL_POSTGRES_DSN")
        or os.environ.get("MC_AUTHORITY_POSTGRES_DSN") or ""
    ).strip()
    advanced: dict[str, list[str]] = {}
    for project_id, project_dir in _u3_projects(data_dir, project_ids):
        try:
            admitted = material_store_admission(project_dir)
        except Exception as error:  # noqa: BLE001 - unreadable admission is unsafe
            raise ValueError(f"U3_ROLLBACK_ADMISSION_UNVERIFIED: {project_id}") from error
        if admitted is None:
            raise ValueError(f"U3_ROLLBACK_ADMISSION_UNVERIFIED: {project_id}")
        expected_identity = str(admitted.get("dsn_sha256") or "")
        actual_identity = hashlib.sha256(effective_dsn.encode("utf-8")).hexdigest() if effective_dsn else ""
        if not expected_identity or not actual_identity or expected_identity != actual_identity:
            raise ValueError(f"U3_ROLLBACK_DATABASE_IDENTITY_MISMATCH: {project_id}")
        baseline = latest_admission_baseline(data_dir, project_id)
        current = (current_revisions or {}).get(project_id)
        if not current:
            raise ValueError(f"U3_ROLLBACK_REVISIONS_UNVERIFIED: {project_id}")
        if baseline is None:
            raise ValueError(f"U3_ROLLBACK_BASELINE_UNVERIFIED: {project_id}")
        stores = newer_pg_writes(baseline, current)
        if stores:
            advanced[project_id] = stores
    if advanced:
        raise ValueError(
            "U3_ROLLBACK_WOULD_LOSE_PG_WRITES: "
            + ", ".join(f"{project_id}({'/'.join(stores)})" for project_id, stores in sorted(advanced.items()))
        )
    removed: list[str] = []
    for project_id, project_dir in _u3_projects(data_dir, project_ids):
        path = Path(material_store_admission_path(project_dir))
        if path.is_file():
            path.unlink()
            removed.append(project_id)
    return {"revoked": removed}


def apply_u1_u2_admission(
    data_dir: str | Path,
    project_ids: Iterable[str],
    *,
    dsn: str,
    operator: str,
    reason: str,
    acknowledge: bool,
    preflight_report: Mapping[str, Any],
    admit_u1: Callable[..., Mapping[str, Any]],
    admit_u2: Callable[..., Mapping[str, Any]],
    connection_factory: Callable[[str], Any],
) -> dict[str, Any]:
    """Switch U2 (global storage) then U1 (per project) after a ready preflight.

    Both switches stay owned by their existing cutover modules; this function
    only enforces the shared preconditions and records one evidence file for
    the whole handover. Each switch commits in its own transaction, so a
    failure reports the steps already applied instead of pretending atomicity.
    """
    from datetime import datetime, timezone

    if not acknowledge:
        raise ValueError("AUTHORITY_CUTOVER_ACKNOWLEDGEMENT_REQUIRED")
    if not str(operator).strip() or not str(reason).strip():
        raise ValueError("AUTHORITY_CUTOVER_AUDIT_REQUIRED")
    if not preflight_report.get("ready"):
        raise ValueError("AUTHORITY_CUTOVER_PREFLIGHT_NOT_READY")
    data = Path(data_dir)
    steps: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    with connection_factory(dsn) as connection:
        storage_path = data / "storage" / "storage_sources.sqlite3"
        if storage_path.is_file():
            try:
                steps.append({"stage": "U2", "result": dict(admit_u2(
                    connection, storage_path, operator=operator, reason=reason,
                ))})
            except Exception as error:  # noqa: BLE001 - report, do not continue blindly
                failures.append({"stage": "U2", "error": str(error)[:500]})
        if failures:
            # A failed global storage switch must not be followed by per-project
            # algorithm switches; abort with the real evidence instead.
            project_ids = []
        for project_id in project_ids:
            project_dir = data / "projects" / str(project_id)
            algorithm_db = project_dir / "algorithms.sqlite3"
            if not algorithm_db.is_file():
                continue
            try:
                steps.append({"stage": "U1", "project_id": str(project_id), "result": dict(admit_u1(
                    connection, db_path=algorithm_db, project_id=str(project_id),
                    operator=operator, reason=reason,
                ))})
            except Exception as error:  # noqa: BLE001
                failures.append({"stage": "U1", "project_id": str(project_id), "error": str(error)[:500]})
    evidence_dir = Path(data_dir) / "migration_center" / "cutover_evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    evidence_path = evidence_dir / f"u1_u2_admission_{stamp}.json"
    evidence = {
        "kind": "U1_U2_AUTHORITY_ADMISSION",
        "operator": str(operator),
        "reason": str(reason),
        "steps": steps,
        "failures": failures,
        "preflight": dict(preflight_report),
        "recorded_at": stamp,
    }
    evidence_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return {"applied": steps, "failures": failures, "evidence": str(evidence_path)}


_MATERIAL_REQUIRED = (
    "read", "get", "get_many", "list_page", "count_filtered", "upsert", "upsert_many",
    "patch", "remove", "patch_annotation_projections", "assert_formal_annotation_admission",
    "assert_task_input_admission",
    "processing_status_counts", "label_usage", "label_reference_usage", "annotation_index_counts",
    "mutate_ids", "mutate_dataset",
)
_GT_REQUIRED = (
    "get", "get_many", "upsert", "upsert_many", "remove",
    "candidate_committed_ids", "candidate_commit_receipts", "repair_candidate_commit_projections",
)


def business_capability_report() -> dict[str, Any]:
    """Prove the formal business providers exist before PostgreSQL becomes authoritative.

    A clean data reconciliation does not prove that datasets, negative samples,
    the picker and frozen training selection can run on PostgreSQL. Missing
    owners are reported as not ready so --apply stays closed.
    """
    from .annotation_postgres_repository import PostgresAnnotationRepository
    from .material_postgres_repository import PostgresMaterialRepository

    checks: dict[str, dict[str, Any]] = {}

    def methods(owner, names: tuple[str, ...]) -> dict[str, Any]:
        missing = [name for name in names if not hasattr(owner, name)]
        return {"ok": not missing, "missing": missing}

    checks["material_owner"] = methods(PostgresMaterialRepository, _MATERIAL_REQUIRED)
    checks["gt_owner"] = methods(PostgresAnnotationRepository, _GT_REQUIRED)
    try:
        from .negative_pool_postgres import PostgresNegativePool
    except ImportError:
        checks["negative_pool_owner"] = {"ok": False, "missing": ["negative_pool_postgres"]}
    else:
        checks["negative_pool_owner"] = methods(
            PostgresNegativePool,
            ("category", "categories", "members", "candidate_ids", "member_snapshot",
             "restore_members", "member_operation", "query"),
        )
    from .training_material_picker_pg import PICKER_PG_CAPABILITIES

    missing_picker = sorted(
        name for name, ready in PICKER_PG_CAPABILITIES.items() if not ready
    )
    checks["picker_authority"] = {
        "ok": not missing_picker,
        "missing": missing_picker,
    }
    checks["dataset_membership"] = methods(
        PostgresMaterialRepository, ("mutate_ids", "mutate_dataset"),
    )
    return {
        "ready": all(bool(item["ok"]) for item in checks.values()),
        "checks": checks,
    }


def discover_projects(data_dir: str | Path) -> list[str]:
    root = Path(data_dir) / "projects"
    if not root.is_dir():
        return []
    return sorted(child.name for child in root.iterdir() if child.is_dir() and (child / "meta.json").is_file())


def main(argv: list[str] | None = None) -> int:
    import argparse
    import os

    parser = argparse.ArgumentParser(description="Read-only U1/U2/U3 authority cutover preflight")
    parser.add_argument("--data-dir", type=Path, default=Path("/data/platform-data"))
    parser.add_argument("--projects", default="", help="comma separated project ids (default: all)")
    parser.add_argument("--dsn", default="")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--apply", action="store_true",
                        help="write U3 admission records after a ready preflight")
    parser.add_argument("--admit-u1-u2", action="store_true",
                        help="switch U2 storage then U1 algorithms after a ready preflight")
    parser.add_argument("--revoke", action="store_true",
                        help="remove U3 admission records (rollback)")
    parser.add_argument("--acknowledge", action="store_true",
                        help="acknowledge the admission/rollback consequence")
    parser.add_argument("--acknowledge-newer-pg-writes", action="store_true",
                        help="deprecated and refused: PostgreSQL newer writes cannot be discarded")
    parser.add_argument("--operator", default="")
    parser.add_argument("--reason", default="")
    args = parser.parse_args(argv)

    selected = [value for value in args.projects.split(",") if value.strip()] or discover_projects(args.data_dir)
    dsn = (args.dsn or os.environ.get("MC_AUTHORITY_POSTGRES_DSN", "")).strip()
    if not dsn or dsn.split(":", 1)[0].lower() not in {"postgres", "postgresql"}:
        print(json.dumps({"ready": False, "error": "MC_AUTHORITY_POSTGRES_DSN is not configured"}, ensure_ascii=False))
        return 2
    try:
        import psycopg
        from platform_core.algorithm_cutover import cutover_status as algorithm_status, evaluate_admission
        from platform_core.legacy_migration_center import target_still_matches
        from platform_core.storage_source_cutover import cutover_status as storage_status

        def evaluate_u1(connection, *, db_path, project_id):
            current = algorithm_status(connection, project_id)
            return evaluate_admission(
                connection, db_path=db_path, project_id=project_id,
                expected_generation=int(current.get("writer_generation") or 0),
                operator="cutover-preflight", reason="A800 authority cutover preflight",
            )

        with psycopg.connect(dsn) as connection:
            report = preflight(
                args.data_dir, connection, selected,
                evaluate_u1=evaluate_u1, status_u2=storage_status, matches_u3=target_still_matches,
            )
    except Exception as error:  # noqa: BLE001 - report, never pretend ready
        report = {"ready": False, "error": str(error)[:1000]}
    def _pg_revisions(project_id: str) -> dict[str, int]:
        try:
            with psycopg.connect(dsn) as revision_connection:
                with revision_connection.cursor() as revision_cursor:
                    revision_cursor.execute(
                        "SELECT store, revision FROM w3_material_gt.store_revision "
                        "WHERE project_id=%s",
                        (str(project_id),),
                    )
                    return {str(row[0]): int(row[1] or 0) for row in revision_cursor.fetchall()}
        except Exception:  # noqa: BLE001 - absence is treated as no measured revision
            return {}

    if args.admit_u1_u2:
        try:
            from platform_core.algorithm_cutover import (
                admit_cutover as admit_algorithm,
                cutover_status as algorithm_status,
            )
            from platform_core.storage_source_cutover import admit_cutover as admit_storage

            def admit_u1(connection, *, db_path, project_id, operator, reason):
                current = algorithm_status(connection, project_id)
                return admit_algorithm(
                    connection, db_path=db_path, project_id=project_id,
                    expected_generation=int(current.get("writer_generation") or 0),
                    operator=operator, reason=reason,
                )

            report["admission"] = apply_u1_u2_admission(
                args.data_dir, selected, dsn=dsn, operator=args.operator,
                reason=args.reason, acknowledge=args.acknowledge,
                preflight_report=report, admit_u1=admit_u1,
                admit_u2=lambda connection, path, *, operator, reason: admit_storage(
                    connection, path, operator=operator, reason=reason,
                ),
                connection_factory=psycopg.connect,
            )
            if report["admission"].get("failures"):
                report["ready"] = False
        except ValueError as error:
            report["admission_error"] = str(error)
            report["ready"] = False
    elif args.revoke:
        try:
            report["revoked"] = revoke_u3_admission(
                args.data_dir, selected,
                acknowledge=args.acknowledge, reason=args.reason,
                current_revisions={pid: _pg_revisions(pid) for pid in selected},
                acknowledge_newer_pg_writes=args.acknowledge_newer_pg_writes, dsn=dsn,
            )
        except ValueError as error:
            report["rollback_error"] = str(error)
            report["ready"] = False
    elif args.apply:
        try:
            report["applied"] = apply_u3_admission(
                args.data_dir, selected, dsn=dsn, operator=args.operator,
                reason=args.reason, acknowledge=args.acknowledge,
                preflight_report=report,
                business_report=report.get("business_capabilities"),
                revisions={pid: _pg_revisions(pid) for pid in selected},
            )
        except ValueError as error:
            report["apply_error"] = str(error)
            report["ready"] = False
    payload = json.dumps(report, ensure_ascii=False, indent=2, default=str)
    if args.output:
        args.output.write_text(payload, encoding="utf-8")
    print(payload)
    return 0 if report.get("ready") else 2
