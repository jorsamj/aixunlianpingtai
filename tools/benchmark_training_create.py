"""Reproducible training-creation benchmark (manually run, never in normal CI).

Measures the real durable creation path:

    POST /api/v12/projects/{project_id}/train/start

through the FastAPI application with the real owners (TaskRepository, frozen
selection reference, material/annotation/negative-pool owners, creation
admission). It seeds its own isolated project, so it never reads production
data.

Isolated boundaries (printed in the report):

* the data root is a fresh directory under the operating system temp root; a
  path outside it (or the shared temp root itself) is refused;
* the local Torch/Ultralytics import probe is stubbed **only** when
  ``--skip-runtime-probe`` is passed, and the report records which mode ran;
* no GPU training, no dataset materialisation, no OSS/external call, no
  production service is contacted;
* only the opt-in ``performance_diagnostics`` trace is read: scalar stage
  timings, SQL counts and the selected-material count, never request bodies,
  cookies or material ids.

Examples::

    python tools/benchmark_training_create.py --scenario S --materials 400 --selected 300
    python tools/benchmark_training_create.py --scenario M --materials 20000 --selected 20000 --pool 2000
    python tools/benchmark_training_create.py --scenario L --materials 30000 --selected 30000 --pool 3000
    python tools/benchmark_training_create.py --scenario D --materials 200000 --selected 5000 --pool 2000
    python tools/benchmark_training_create.py --negative-pool-only --materials 20000 --pool 2000

The negative-pool benchmark runs both the current set-based statement and the
pre-optimisation correlated statement with a hard time budget, so a slow
baseline is reported as "aborted after N ms" instead of stalling the run.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sqlite3
import sys
import tempfile
import time
import uuid
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

_SEED_TIMESTAMP = "2026-12-09T00:00:00+00:00"


def _prepare_isolated_root(requested: str | None) -> Path:
    """Refuse anything that is not a fresh directory below the temp root."""
    temp_root = Path(tempfile.gettempdir()).resolve()
    target = Path(requested).resolve() if requested else (temp_root / f"train-create-bench-{uuid.uuid4().hex[:8]}")
    if str(target) == str(temp_root) or not target.is_relative_to(temp_root):
        raise SystemExit("refusing to run outside the isolated temp root: " + str(target))
    target.mkdir(parents=True, exist_ok=True)
    return target


def _seed_materials(project_path: Path, count: int, *, tag: str, negative_from: int | None) -> list[str]:
    """Real schema, direct rows: the owners under test must not be bypassed.

    Seeding itself is not what is being measured, so the rows are written with
    the real DDL through one transaction instead of one ``upsert`` per image.
    """
    from platform_core.annotation_repository import open_annotation_repository
    from platform_core.material_repository import open_material_repository

    repository = open_material_repository(project_path)
    ids: list[str] = []
    database = sqlite3.connect(repository.path, timeout=60, isolation_level=None)
    try:
        database.execute("PRAGMA synchronous=OFF")
        database.execute("BEGIN IMMEDIATE")
        for index in range(count):
            image_id = f"m{index:08d}"
            ids.append(image_id)
            digest = hashlib.sha256(f"{tag}-{index}".encode()).hexdigest()
            negative = negative_from is not None and index >= negative_from
            payload = {
                "id": image_id, "filename": f"{image_id}.jpg", "stored_name": f"{image_id}.jpg",
                "storage_source_id": "default_local", "storage_type": "local",
                "object_key": f"uploads/{tag}/{image_id}.jpg", "content_sha256": digest,
                "size_bytes": 1024, "etag": digest[:16], "processing_status": "processed",
                "box_count": 0 if negative else 1, "annotated": 1, "dataset_id": "default",
                "created_at": _SEED_TIMESTAMP, "updated_at": _SEED_TIMESTAMP,
                "width": 128, "height": 128, "label_counts": {} if negative else {"fire": 1},
                "annotation_state": "confirmed_empty" if negative else "annotated",
                "annotation_scope": ["fire"],
            }
            database.execute(
                "INSERT INTO materials (id,filename,storage_source_id,storage_type,object_key,"
                "content_sha256,size_bytes,etag,processing_status,box_count,annotated,"
                "created_at,updated_at,payload_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (image_id, payload["filename"], "default_local", "local", payload["object_key"],
                 digest, 1024, payload["etag"], "processed", payload["box_count"], 1,
                 _SEED_TIMESTAMP, _SEED_TIMESTAMP,
                 json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))),
            )
            if not negative:
                database.execute(
                    "INSERT OR IGNORE INTO material_labels(material_id,label_code,box_count) VALUES (?,?,?)",
                    (image_id, "fire", 1),
                )
        database.execute("UPDATE material_meta SET value=CAST(value AS INTEGER)+1 WHERE key='revision'")
        database.execute("COMMIT")
    finally:
        database.close()
    annotations = open_annotation_repository(project_path)
    boxes = [{"class_id": 0, "label": "fire", "x1": 10, "y1": 10, "x2": 80, "y2": 80}]
    for offset in range(0, len(ids), 500):
        chunk = ids[offset:offset + 500]
        annotations.upsert_many([
            {
                "image_id": image_id,
                "annotation_state": "confirmed_empty" if (
                    negative_from is not None and offset + position >= negative_from
                ) else "annotated",
                "boxes": [] if (negative_from is not None and offset + position >= negative_from) else boxes,
                "annotation_scope": ["fire"],
                "class_ids": [] if (negative_from is not None and offset + position >= negative_from) else [0],
                "labels": [] if (negative_from is not None and offset + position >= negative_from) else ["fire"],
            }
            for position, image_id in enumerate(chunk)
        ])
    return ids


def _seed_pool(project_path: Path, member_ids: list[str]) -> None:
    from platform_core.material_repository import open_material_repository
    from platform_core.negative_pool import _DDL, open_negative_pool

    pool = open_negative_pool(open_material_repository(project_path))
    database = sqlite3.connect(open_material_repository(project_path).path, timeout=60, isolation_level=None)
    try:
        database.executescript(";\n".join(_DDL))
        database.execute("BEGIN IMMEDIATE")
        database.executemany(
            "INSERT OR IGNORE INTO negative_pool_members(material_id,joined_at) VALUES (?,?)",
            [(image_id, _SEED_TIMESTAMP) for image_id in member_ids],
        )
        database.execute("UPDATE negative_pool_meta SET revision=revision+1")
        database.execute("COMMIT")
    finally:
        database.close()
    pool.revision()


def _timed(database, sql: str, params, budget_ms: int) -> tuple[float, int, bool]:
    """Run one statement with a hard wall-clock budget."""
    deadline = time.perf_counter() + budget_ms / 1000.0
    aborted = {"hit": False}

    def guard():
        if time.perf_counter() > deadline:
            aborted["hit"] = True
            raise TimeoutError("statement budget exceeded")
        return 0

    database.set_progress_handler(guard, 20000)
    began = time.perf_counter()
    try:
        rows = database.execute(sql, params).fetchall()
        return (time.perf_counter() - began) * 1000, len(rows), False
    except (TimeoutError, sqlite3.OperationalError):
        if not aborted["hit"]:
            raise
        return float(budget_ms), 0, True
    finally:
        database.set_progress_handler(None, 0)


def _negative_pool_benchmark(project_path: Path, selected: list[str], pool_size: int, budget_ms: int) -> dict:
    """Current vs pre-optimisation alias statement, both with a time budget."""
    from platform_core.material_repository import open_material_repository
    from platform_core.negative_pool import (
        _LIVE, _RESTRICTED_ALIAS_SQL, _RESTRICTED_MEMBER_SQL, open_negative_pool,
    )

    repository = open_material_repository(project_path)
    pool = open_negative_pool(repository)
    live_pm = _LIVE.replace("m.", "pm.")
    legacy_alias = (
        "SELECT m.id FROM materials m WHERE " + _LIVE
        + " AND m.id IN (SELECT value FROM json_each(?))"
        + " AND m.content_sha256<>''"
        + " AND EXISTS (SELECT 1 FROM negative_pool_members n JOIN materials pm ON pm.id=n.material_id"
        + " WHERE pm.content_sha256=m.content_sha256 AND " + live_pm + ")"
    )
    legacy_member = (
        "SELECT m.id FROM materials m WHERE " + _LIVE
        + " AND m.id IN (SELECT value FROM json_each(?))"
        + " AND EXISTS (SELECT 1 FROM negative_pool_members n WHERE n.material_id=m.id)"
    )
    payload = json.dumps(selected)
    report: dict = {"candidates": len(selected), "pool_members": pool_size}
    database = sqlite3.connect(repository.path, timeout=60)
    try:
        for name, legacy, current in (
            ("member", legacy_member, _RESTRICTED_MEMBER_SQL),
            ("alias", legacy_alias, _RESTRICTED_ALIAS_SQL),
        ):
            report[name] = {}
            for label, sql in (("legacy", legacy), ("current", current)):
                ms, rows, aborted = _timed(database, sql, [payload], budget_ms)
                report[name][label] = {
                    "ms": round(ms, 1), "rows": rows, "aborted": aborted,
                    "plan": [str(tuple(row)) for row in database.execute(
                        "EXPLAIN QUERY PLAN " + sql, [payload])][:8],
                }
    finally:
        database.close()
    began = time.perf_counter()
    answer = pool.restricted_identity(selected)
    report["restricted_identity"] = {
        "ms": round((time.perf_counter() - began) * 1000, 1),
        "members": len(answer["member_ids"]), "aliases": len(answer["alias_ids"]),
    }
    return report


def _run_scenario(args, root: Path) -> dict:
    os.environ["MC_TRAIN_DATA_DIR"] = str(root)
    os.environ["MC_PLATFORM_VERSION"] = "test"
    os.environ["MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS"] = "1"
    os.environ["MC_PERFORMANCE_DIAGNOSTICS"] = "1"

    captured: list[str] = []

    class Capture(logging.Handler):
        def emit(self, record):
            captured.append(record.getMessage())

    logger = logging.getLogger("platform.performance")
    logger.setLevel(logging.INFO)
    logger.addHandler(Capture())

    import app as platform
    from fastapi.testclient import TestClient
    from platform_core import mother_model_assets

    if args.skip_runtime_probe:
        platform.check_ultralytics_train_runtime = lambda *a, **k: "benchmark-stub"

    report: dict = {
        "scenario": args.scenario, "materials": args.materials,
        "selected": args.selected, "pool": args.pool, "runs": [],
        "isolated_boundaries": {
            "data_root": str(root),
            "runtime_probe": "stubbed" if args.skip_runtime_probe else "real",
            "gpu_training": "not started",
            "dataset_materialisation": "not performed",
            "oss_or_external_calls": "none",
        },
    }
    seed_began = time.perf_counter()
    with TestClient(platform.app) as client:
        target = platform.DATA_DIR / "models" / "yolo11n.pt"
        target.parent.mkdir(parents=True, exist_ok=True)
        body = b"benchmark-mother-model" * 256
        target.write_bytes(body)
        digest = hashlib.sha256(body).hexdigest()
        asset = mother_model_assets.initial_asset(platform.DATA_DIR, target, digest, source="upload")
        mother_model_assets.put_asset(platform.DATA_DIR, {
            "asset_id": asset["asset_id"], "validation_status": "VERIFIED", "trainable": True,
            "public_mother_eligible": True, "public_mother_code": "",
            "public_mother_detail": "", "size_bytes": len(body), "sha256": digest,
        })
        project = client.post("/api/projects", json={
            "name": f"bench-{uuid.uuid4().hex[:8]}", "description": "training create benchmark",
            "labels": [{"code": "fire", "display_name": "fire"}],
        }).json()
        project_id = project["id"]
        algorithm = client.post(
            f"/api/v12/projects/{project_id}/algorithms",
            json={"name": f"bench-{uuid.uuid4().hex[:6]}", "algorithm_type": "yolo_ultralytics"},
        ).json()["algorithm"]
        project_path = platform.project_dir(project_id)
        library_ids = _seed_materials(
            project_path, args.materials, tag=args.scenario,
            negative_from=(args.materials - args.pool) if args.pool else None,
        )
        if args.pool:
            _seed_pool(project_path, library_ids[-args.pool:])
        report["seed_seconds"] = round(time.perf_counter() - seed_began, 2)

        from platform_core.training_selection_reference import freeze_selection, selection_context
        selected_ids = library_ids[:args.selected]
        body_ref = {
            "algorithm_asset_id": algorithm["id"], "framework": "ultralytics",
            "train_labels": ["fire"], "history_policy": "new_for_algorithm",
        }
        context = selection_context(platform.DATA_DIR, project_id, body_ref, "train")
        reference = freeze_selection(platform.DATA_DIR, context, selected_ids)
        report["selection_ref_count"] = reference["count"]

        for run in range(args.runs):
            captured.clear()
            payload = {
                "framework": "ultralytics", "target": "local",
                "algorithm_asset_id": algorithm["id"], "model": "yolo11n.pt",
                "admission_mode": args.admission_mode,
                "history_policy": "new_for_algorithm",
                "split_mode": "random_test_from_training_pool",
                "train_selection_ref": reference["selection_ref"],
                "train_image_ids": [], "test_image_ids": [], "train_labels": ["fire"],
                "review_all_training_backgrounds": True, "include_empty": False,
                "validation_percent": 10, "experiment_percent": 10,
                "imgsz": 640, "epochs": 1, "batch": 32, "workers": 0,
                "device": "cpu", "training_mode": "custom", "resource_strategy": "manual",
            }
            began = time.perf_counter()
            response = client.post(f"/api/v12/projects/{project_id}/train/start", json=payload)
            entry: dict = {
                "run": run, "status": response.status_code,
                "http_ms": round((time.perf_counter() - began) * 1000, 1),
            }
            if response.status_code != 202:
                entry["body"] = response.text[:2000]
            for message in captured:
                try:
                    entry["trace"] = json.loads(message)
                except ValueError:
                    continue
            trace = entry.get("trace") or {}
            stages = {name: round(value, 1) for name, value in (trace.get("stages_ms") or {}).items()}
            counts = trace.get("counts") or {}
            entry["summary"] = {
                "total_ms": trace.get("total_ms"), "stages_ms": stages,
                "sql_cumulative_ms": round(trace.get("sql_cumulative_ms") or 0.0, 1),
                "sql_execute_calls": counts.get("sql.execute.calls"),
                "sql_fetch_calls": counts.get("sql.fetch.calls"),
                "selected_materials": counts.get("training.create.selected_materials"),
                "task_persisted_ms": _cumulative_before(stages, "training.create.task_persistence"),
            }
            report["runs"].append(entry)
            if response.status_code != 202:
                break
        if args.negative_pool_only or args.pool:
            report["negative_pool"] = _negative_pool_benchmark(
                project_path, selected_ids, args.pool, args.negative_budget_ms,
            )
    return report


def _cumulative_before(stages: dict, name: str) -> float | None:
    """Time until the requested span finished, from top-level spans only.

    ``stages_ms`` holds *inclusive* spans: ``split_resolution`` already contains
    selection_read / negative_pool_* and must not be added to them. The list
    below keeps only non-nested spans in execution order, so the value is a
    lower-bound cumulative instead of double-counted time.
    """
    order = [
        "training.create.lock_wait", "training.create.request_identity",
        "training.create.algorithm_identity", "training.create.label_contract",
        "training.create.split_resolution", "training.create.mother_model_freeze",
        "training.create.runtime_check", "training.create.background_fingerprint",
        "training.create.source_admission", "training.create.version_reservation",
        "training.create.selection_claim", "training.create.payload_publication",
        "training.create.task_persistence", "training.create.job_projection",
        "training.create.prepare_child", "training.create.admission_commit",
    ]
    if name not in order:
        return None
    total = 0.0
    for stage in order:
        total += float(stages.get(stage) or 0.0)
        if stage == name:
            return round(total, 1)
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", default="S")
    parser.add_argument("--materials", type=int, default=400)
    parser.add_argument("--selected", type=int, default=300)
    parser.add_argument("--pool", type=int, default=0)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--admission-mode", default="background", choices=("background", "synchronous"))
    parser.add_argument("--data-dir", default="")
    parser.add_argument("--report", default="")
    parser.add_argument("--negative-pool-only", action="store_true")
    parser.add_argument("--negative-budget-ms", type=int, default=15000)
    parser.add_argument(
        "--skip-runtime-probe", action="store_true",
        help="stub the local Torch/Ultralytics import (recorded in the report); "
             "background admission no longer imports it at all",
    )
    args = parser.parse_args()
    root = _prepare_isolated_root(args.data_dir or None)
    report = _run_scenario(args, root)
    destination = Path(args.report) if args.report else root / f"report-{args.scenario}.json"
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "runs"}, ensure_ascii=False))
    for entry in report["runs"]:
        print(json.dumps({
            "run": entry["run"], "status": entry["status"], "http_ms": entry["http_ms"],
            **(entry.get("summary") or {}), "body": entry.get("body"),
        }, ensure_ascii=False))
    print("report:", destination)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
