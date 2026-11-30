"""Read-only authority cutover preflight for U1/U2/U3.

Every condition is recomputed from the current source and target state; an
earlier report or admission is never trusted. This module performs no writes:
it is the evidence step an operator runs before decide-to-admit, and the same
evidence is what the upgrade tooling requires before switching writers.
"""
from __future__ import annotations

import json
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
    payload = json.dumps(report, ensure_ascii=False, indent=2, default=str)
    if args.output:
        args.output.write_text(payload, encoding="utf-8")
    print(payload)
    return 0 if report.get("ready") else 2
