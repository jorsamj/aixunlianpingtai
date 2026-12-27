#!/usr/bin/env python3
"""Read-only A800 replacement readiness inventory.

Checks the application/data layout, SQLite owner integrity, free space and the
migration DSN presence. It never connects to production, starts services or
writes business data.
"""
from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

EXPECTED_VERSION = "42.24.615"
CONTROL_DATABASES = (
    "task_runtime/tasks.sqlite3",
    "tasks.sqlite3",
    "storage/storage_sources.sqlite3",
    "model_artifacts/artifacts.sqlite3",
    "external_algorithm_publish/publications.sqlite3",
)


def check_database(path: Path) -> dict:
    try:
        with sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True) as database:
            result = database.execute("PRAGMA quick_check").fetchone()
    except sqlite3.Error as error:
        return {"path": str(path), "ok": False, "error": str(error)}
    return {"path": str(path), "ok": bool(result and result[0] == "ok"), "result": result[0] if result else ""}


def replacement_sequence(*, data_dir: Path, repo: Path, version_matches: bool,
                         database_errors: list, dsn_valid: bool,
                         space_ok: bool, checkpoint_failed: bool) -> list[dict]:
    """Ordered operator sequence with the real preconditions, never auto-run."""
    upgrade = (
        "python tools/production_upgrade.py "
        f"--repo {repo} --data-dir {data_dir} --target <40-hex-SHA> "
        "--backup-dir <new-backup-dir>"
    )
    steps = [
        {"step": "preflight", "ready": version_matches and not database_errors,
         "blocked_reason": "" if version_matches and not database_errors
         else "VERSION mismatch or unreadable control/project database",
         "command": f"python tools/a800_replacement_check.py --repo {repo} --data-dir {data_dir}"},
        {"step": "drain-and-verify-idle", "ready": not checkpoint_failed,
         "blocked_reason": "" if not checkpoint_failed
         else "the latest migration checkpoint still records failed projects",
         "command": "确认无排队/运行任务后由 production_upgrade.py 的 idle 探测与停服复查执行"},
        {"step": "verified-backup", "ready": space_ok,
         "blocked_reason": "" if space_ok else "free space is below the recorded migration backup footprint",
         "command": f"{upgrade} --backup-only"},
        {"step": "history-migration", "ready": dsn_valid and space_ok,
         "blocked_reason": "" if dsn_valid and space_ok
         else "MC_MIGRATION_POSTGRES_DSN must be a PostgreSQL DSN and backup space must suffice",
         "command": f"{upgrade} --run-history-migration --apply"},
        {"step": "code-switch-and-health", "ready": dsn_valid and space_ok and not checkpoint_failed,
         "blocked_reason": "" if dsn_valid and space_ok and not checkpoint_failed
         else "the migration step is not ready",
         "command": "由 production_upgrade.py 在同一 --apply 中执行 ff-only 切换、启动 Web/Worker 并检查健康"},
        {"step": "rollback", "ready": True, "blocked_reason": "",
         "command": f"{upgrade.replace('--backup-dir', '--rollback --backup-dir')} --apply --acknowledge-data-restore"},
    ]
    return steps


def gpu_inventory() -> dict:
    """Real NVIDIA GPU/driver inventory; never starts a device workload."""
    executable = shutil.which("nvidia-smi")
    if not executable:
        return {"available": False, "device_count": 0, "devices": [], "error": "nvidia-smi not found"}
    try:
        completed = subprocess.run(
            [executable, "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.SubprocessError) as error:
        return {"available": False, "device_count": 0, "devices": [], "error": str(error)[:300]}
    if completed.returncode != 0:
        return {"available": False, "device_count": 0, "devices": [],
                "error": (completed.stderr or "nvidia-smi failed")[:300]}
    devices = []
    for line in (completed.stdout or "").splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) >= 3:
            devices.append({"name": parts[0], "driver": parts[1], "memory": parts[2]})
    return {"available": bool(devices), "device_count": len(devices), "devices": devices,
            "error": "" if devices else "no GPU reported"}


def runtime_inventory() -> dict:
    """Python/CUDA/training/conversion runtime versions without heavy probes."""
    packages = {}
    for name in ("torch", "ultralytics", "onnx", "onnxruntime", "psycopg"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = ""
    cuda = {"available": None, "device_count": 0, "version": "", "error": ""}
    if packages["torch"]:
        try:
            import torch  # noqa: PLC0415 - optional heavy runtime
            cuda = {
                "available": bool(torch.cuda.is_available()),
                "device_count": int(torch.cuda.device_count()),
                "version": str(torch.version.cuda or ""),
                "error": "",
            }
        except Exception as error:  # noqa: BLE001 - report the real reason
            cuda = {"available": False, "device_count": 0, "version": "", "error": str(error)[:300]}
    return {"python": platform.python_version(), "packages": packages, "cuda": cuda}


def postgres_inventory(dsn: str) -> dict:
    scheme = str(dsn or "").split(":", 1)[0].lower()
    if not dsn or scheme not in {"postgres", "postgresql"}:
        return {"configured": False, "reachable": False, "schemas": {}, "server_version": "", "error": ""}
    try:
        import psycopg  # noqa: PLC0415 - optional dependency
    except ImportError:
        return {"configured": True, "reachable": False, "schemas": {}, "server_version": "",
                "error": "psycopg is unavailable"}
    try:
        with psycopg.connect(dsn, connect_timeout=5) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT version()")
                server = str(cursor.fetchone()[0])
                cursor.execute(
                    "SELECT to_regclass('w5_algorithm.algorithm'), "
                    "to_regclass('w4_storage_source.storage_source'), "
                    "to_regclass('w3_material_gt.material')"
                )
                algorithm, storage, u3 = cursor.fetchone()
    except Exception as error:  # noqa: BLE001 - report only a bounded reason
        return {"configured": True, "reachable": False, "schemas": {}, "server_version": "",
                "error": str(error)[:300]}
    return {"configured": True, "reachable": True, "server_version": server[:80],
            "schemas": {"algorithm": bool(algorithm), "storage": bool(storage), "u3": bool(u3)},
            "error": ""}


def service_inventory() -> dict:
    if os.name != "posix" or not shutil.which("systemctl"):
        return {"supported": False, "units": {}}
    units = {}
    for name, unit in (("web", "changlian-web.service"), ("worker", "changlian-worker.service")):
        try:
            completed = subprocess.run(["systemctl", "is-active", unit], capture_output=True,
                                       text=True, timeout=5)
            units[name] = completed.stdout.strip() or "unknown"
        except (OSError, subprocess.SubprocessError) as error:
            units[name] = f"error: {error}"[:120]
    return {"supported": True, "units": units}


def toolchain_inventory() -> dict:
    result = {}
    for name in ("node", "npm"):
        executable = shutil.which(name)
        result[name] = {"available": bool(executable), "version": ""}
        if executable:
            try:
                completed = subprocess.run([executable, "--version"], capture_output=True,
                                           text=True, timeout=10)
                result[name]["version"] = (completed.stdout or "").strip()[:40]
            except (OSError, subprocess.SubprocessError) as error:
                result[name]["version"] = f"error: {error}"[:80]
    return result


def environment_inventory(data_dir: Path, repo: Path) -> dict:
    dsn = os.environ.get("MC_MIGRATION_POSTGRES_DSN", "").strip()
    gpu = gpu_inventory()
    runtime = runtime_inventory()
    postgres = postgres_inventory(dsn)
    services = service_inventory()
    toolchain = toolchain_inventory()
    ready = bool(
        gpu["available"]
        and runtime["cuda"].get("available") is True
        and runtime["packages"].get("torch")
        and runtime["packages"].get("ultralytics")
        and runtime["packages"].get("onnx")
        and runtime["packages"].get("onnxruntime")
        and postgres["reachable"]
        and all(postgres["schemas"].values())
        and (not services["supported"] or all(state == "active" for state in services["units"].values()))
        and toolchain["node"]["available"]
        and toolchain["npm"]["available"]
    )
    return {"gpu": gpu, "runtime": runtime, "postgres": postgres,
            "services": services, "toolchain": toolchain, "ready": ready}


def inventory(data_dir: Path, repo: Path, *, require_runtime: bool = False) -> dict:
    version_file = next(
        (candidate for candidate in (repo / "VERSION.txt", repo / "VERSION") if candidate.is_file()),
        None,
    )
    version = version_file.read_text(encoding="utf-8").strip() if version_file else ""
    projects = data_dir / "projects"
    project_count = sum(1 for row in projects.iterdir() if row.is_dir()) if projects.is_dir() else 0
    databases = [check_database(data_dir / name) for name in CONTROL_DATABASES if (data_dir / name).is_file()]
    project_databases = []
    if projects.is_dir():
        for project_dir in sorted(projects.iterdir())[:50]:
            for name in ("materials.sqlite3", "annotations.sqlite3", "algorithms.sqlite3"):
                path = project_dir / name
                if path.is_file():
                    project_databases.append(check_database(path))
    checkpoint_root = data_dir / "migration_center"
    checkpoints = sorted(
        (path for path in checkpoint_root.glob("*.json") if path.is_file()),
        key=lambda path: path.stat().st_mtime, reverse=True,
    ) if checkpoint_root.is_dir() else []
    latest_checkpoint = None
    if checkpoints:
        try:
            payload = json.loads(checkpoints[0].read_text(encoding="utf-8"))
            latest_checkpoint = {
                "task_id": payload.get("task_id") or checkpoints[0].stem,
                "completed": len(payload.get("completed") or {}),
                "failed": len(payload.get("failed") or {}),
            }
        except (OSError, ValueError):
            latest_checkpoint = {"task_id": checkpoints[0].stem, "error": "checkpoint unreadable"}
    backup_root = data_dir / "migration_center" / "backups"
    backup_bytes = sum(path.stat().st_size for path in backup_root.rglob("*") if path.is_file()) if backup_root.is_dir() else 0
    migration_dsn = os.environ.get("MC_MIGRATION_POSTGRES_DSN", "").strip()
    migration_scheme = migration_dsn.split(":", 1)[0].lower() if migration_dsn else ""
    usage = shutil.disk_usage(data_dir if data_dir.exists() else repo)
    errors = [row for row in databases + project_databases if not row["ok"]]
    checkpoint_failed = bool(
        latest_checkpoint and (latest_checkpoint.get("failed") or latest_checkpoint.get("error"))
    )
    dsn_valid = bool(migration_dsn) and migration_scheme in {"postgres", "postgresql"}
    space_ok = usage.free >= backup_bytes
    environment = environment_inventory(data_dir, repo)
    sequence = replacement_sequence(
        data_dir=data_dir, repo=repo, version_matches=version == EXPECTED_VERSION,
        database_errors=errors, dsn_valid=dsn_valid, space_ok=space_ok,
        checkpoint_failed=checkpoint_failed,
    )
    return {
        "version": version,
        "expected_version": EXPECTED_VERSION,
        "version_matches": version == EXPECTED_VERSION,
        "repo": str(repo),
        "data_dir": str(data_dir),
        "data_dir_exists": data_dir.is_dir(),
        "project_count": project_count,
        "control_databases": databases,
        "project_databases_checked": len(project_databases),
        "project_database_errors": errors,
        "free_bytes": usage.free,
        "migration_backup_bytes": backup_bytes,
        "space_sufficient_for_migration_backups": space_ok,
        "migration_checkpoint_count": len(checkpoints),
        "migration_latest_checkpoint": latest_checkpoint,
        "migration_dsn_configured": bool(migration_dsn),
        "migration_dsn_scheme": migration_scheme,
        "migration_dsn_scheme_valid": dsn_valid,
        "replacement_sequence": sequence,
        "replacement_sequence_ready": all(step["ready"] for step in sequence),
        "writes_performed": False,
        "hardware_status": "HARDWARE_PENDING",
        "production_status": "PRODUCTION_NOT_VERIFIED",
        "environment": environment,
        "environment_ready": environment["ready"],
        "runtime_required": require_runtime,
        "ready_for_replacement_preflight": bool(
            version == EXPECTED_VERSION
            and data_dir.is_dir()
            and project_count > 0
            and not errors
            and not checkpoint_failed
            and space_ok
            and (not migration_dsn or dsn_valid)
            and (environment["ready"] if require_runtime else True)
        ),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--require-runtime", action="store_true",
                        help="also require GPU/CUDA/torch/Ultralytics/ONNX/PostgreSQL/services/node for readiness")
    args = parser.parse_args(argv)
    report = inventory(args.data_dir, args.repo, require_runtime=args.require_runtime)
    text = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0 if report["ready_for_replacement_preflight"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
