"""Small isolated first-batch baseline for training-page reads during uploads.

Run one fresh scenario per process so the cold sample is a real process-local
cold read and the warm samples share the same fixture:

    python tools/benchmark_training_upload_reads.py --scenario idle --output test-results/performance/idle.json
    python tools/benchmark_training_upload_reads.py --scenario image-upload --output test-results/performance/image-upload.json
    python tools/benchmark_training_upload_reads.py --scenario zip-import --output test-results/performance/zip-import.json

The data root is always a fresh operating-system temp directory (never the
configured production data dir). This is an in-process FastAPI TestClient
connection/timing-semantics fixture. It is not a browser run, not a load test,
not a latency SLO measurement and not production evidence. The upload scenario
uses a test-only barrier after the request body has reached the upload route
but before the real ingestion owner runs; ZIP scenario persists one RUNNING
task leased through the real TaskRepository but starts no unzip/executor.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import platform
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import replace
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


def _sha() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
    except Exception:
        return "UNKNOWN"


def _timings(value: str) -> dict[str, float]:
    result: dict[str, float] = {}
    for part in value.split(","):
        match = re.fullmatch(r"\s*([\w.-]+);dur=([0-9.]+)\s*", part)
        if match:
            result[match.group(1)] = float(match.group(2))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", required=True, choices=("idle", "image-upload", "zip-import"))
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    os.environ["MC_PERFORMANCE_DIAGNOSTICS"] = "1"
    os.environ["MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS"] = "1"
    os.environ["MC_TRAIN_DATA_DIR"] = tempfile.mkdtemp(prefix="training-upload-read-baseline-")
    os.environ["MC_PLATFORM_VERSION"] = "test"
    os.environ["MC_SERVER_IMPORT_DIR"] = tempfile.mkdtemp(prefix="training-upload-read-import-")

    from fastapi.testclient import TestClient
    from PIL import Image
    import app as api
    from platform_core.task_runtime import TaskKind, TaskRecord, TaskStatus

    captured: list[dict] = []

    class Capture(logging.Handler):
        def emit(self, record):
            try:
                captured.append(json.loads(record.getMessage()))
            except Exception:
                pass

    perf_logger = logging.getLogger("platform.performance")
    perf_logger.setLevel(logging.INFO)
    perf_logger.addHandler(Capture())

    import io

    def jpeg() -> bytes:
        stream = io.BytesIO()
        Image.new("RGB", (128, 128), "white").save(stream, format="JPEG")
        return stream.getvalue()

    with TestClient(api.app) as client:
        response = client.post("/api/projects", json={
            "name": "D isolated baseline", "labels": [{"code": "fire", "display_name": "fire"}],
        })
        response.raise_for_status()
        project = response.json()["id"]
        response = client.post(f"/api/v12/projects/{project}/algorithms", json={
            "name": "D isolated baseline algorithm", "algorithm_type": "yolo_ultralytics",
        })
        response.raise_for_status()
        algorithm = (response.json().get("algorithm") or response.json())["id"]
        # One real tiny material, so the fixture is not only metadata.
        seed = client.post(f"/api/projects/{project}/images",
            files=[("files", ("baseline-seed.jpg", jpeg(), "image/jpeg"))], data={"dataset_id": "default"})
        seed.raise_for_status()
        task_repo = api.shared_task_repository()
        task_artifacts = api.shared_task_artifacts()
        # A terminal training row exercises the task list's non-empty response.
        training = TaskRecord.new("baseline-training", project, TaskKind.TRAINING, "payload.json", "training:baseline")
        training = replace(training, status=TaskStatus.FAILED, attempt=1,
            finished_at="2026-12-19T00:00:00+00:00", error="isolated baseline fixture")
        task_repo.create(training)
        task_artifacts.atomic_write_json(training.task_id, training.payload_ref, {"baseline_fixture": True})
        if args.scenario == "zip-import":
            import_task = TaskRecord.new("baseline-zip-import", project, TaskKind.MATERIAL_IMPORT,
                "payload.json", "storage:baseline")
            task_repo.create(import_task)
            task_artifacts.atomic_write_json(import_task.task_id, import_task.payload_ref,
                {"mode": "isolated_baseline_placeholder"})
            lease = task_repo.claim_next("baseline-worker", [TaskKind.MATERIAL_IMPORT], {"archive"})
            if lease is None or lease.task.task_id != import_task.task_id:
                raise RuntimeError("isolated MATERIAL_IMPORT fixture did not enter RUNNING lease")

        base = f"/api/v12/projects/{project}"
        endpoints = [
            ("algorithms", f"{base}/algorithms?summary_only=true&asset_view=true&library_view=true&page=1&page_size=20"),
            ("algorithm_detail", f"{base}/algorithms/{algorithm}"),
            ("pretrained_bases", f"/api/v63/external-algorithm-platform/projects/{project}/algorithms/{algorithm}/pretrained-bases"),
            ("base_resolution", f"/api/v63/external-algorithm-platform/projects/{project}/algorithms/{algorithm}/base-resolution"),
            ("benchmark_reuse", f"{base}/algorithms/{algorithm}/benchmark-reuse"),
            ("training_options", f"/api/training_options?project_id={project}&algorithm_id={algorithm}"),
            ("recommendation", "/api/system/recommendation"),
            ("training_devices", "/api/v62/training-devices"),
            ("tasks", f"/api/v62/projects/{project}/tasks?reader_view=true&limit=20&wall_view=true"),
            ("legacy_jobs_summary", f"/api/projects/{project}/jobs?summary_only=true"),
            ("legacy_snapshot", f"/api/v53/bootstrap/snapshot?preferred_project_id={project}"),
        ]

        upload_state = {"thread": None, "result": None, "gate_ms": None, "after_gate_ms": None}
        if args.scenario == "image-upload":
            from platform_core.material_ingestion_service import MaterialIngestionService
            original_upload = MaterialIngestionService.upload_images
            started, release = threading.Event(), threading.Event()

            async def gated_upload(self, *args, **kwargs):
                gate_started = time.perf_counter()
                started.set()
                await asyncio.get_running_loop().run_in_executor(None, release.wait, 30)
                upload_state["gate_ms"] = round((time.perf_counter() - gate_started) * 1000, 3)
                began = time.perf_counter()
                try:
                    return await original_upload(self, *args, **kwargs)
                finally:
                    upload_state["after_gate_ms"] = round((time.perf_counter() - began) * 1000, 3)

            MaterialIngestionService.upload_images = gated_upload

            def send_upload():
                upload_state["result"] = client.post(f"/api/projects/{project}/images",
                    files=[("files", ("upload-in-progress.jpg", jpeg(), "image/jpeg"))],
                    data={"dataset_id": "default"})

            upload_state["thread"] = threading.Thread(target=send_upload, name="isolated-upload-request")
            upload_state["thread"].start()
            if not started.wait(10):
                raise RuntimeError("upload request did not reach the isolated gate")

        samples = []

        def pass_requests(kind: str):
            for endpoint, path in endpoints:
                before = len(captured)
                began = time.perf_counter()
                response = client.get(path)
                wall_ms = round((time.perf_counter() - began) * 1000, 3)
                request_id = response.headers.get("X-Request-ID", "")
                matching = next((row for row in captured[before:]
                    if row.get("request_id") == request_id), None)
                server = matching or {}
                samples.append({
                    "sample": kind, "endpoint": endpoint, "status": response.status_code,
                    "wall_ms": wall_ms, "response_bytes": len(response.content),
                    "request_bytes": server.get("request_bytes"),
                    "server_total_ms": server.get("total_ms"),
                    "server_headers_ms": server.get("headers_ms"),
                    "sql_cumulative_ms": server.get("sql_cumulative_ms"),
                    "stages_ms": dict(server.get("stages_ms") or {}),
                    "server_timing_header": _timings(response.headers.get("Server-Timing", "")),
                    "request_id_present": bool(request_id),
                })

        pass_requests("cold")
        for index in range(3):
            pass_requests(f"warm-{index + 1}")

        upload_trace = None
        if args.scenario == "image-upload":
            release.set()
            upload_state["thread"].join(30)
            if upload_state["thread"].is_alive():
                raise RuntimeError("isolated upload request did not finish")
            result = upload_state["result"]
            response = result.json()
            upload_trace = next((row for row in reversed(captured)
                if row.get("endpoint") == "upload.images"), None)
            upload_summary = {
                "status": result.status_code,
                "gate_wait_ms": upload_state["gate_ms"],
                "owner_after_gate_ms": upload_state["after_gate_ms"],
                "server_total_ms_includes_gate": upload_trace.get("total_ms") if upload_trace else None,
                "server_headers_ms_includes_gate": upload_trace.get("headers_ms") if upload_trace else None,
                "request_bytes": upload_trace.get("request_bytes") if upload_trace else None,
                "response_bytes": upload_trace.get("response_bytes") if upload_trace else None,
                "sql_cumulative_ms": upload_trace.get("sql_cumulative_ms") if upload_trace else None,
                "response": {key: response.get(key) for key in ("ok", "uploaded_image_ids", "batch_id")},
            }
        else:
            upload_summary = None

        report = {
            "schema": "training-page-upload-read-baseline/v1",
            "scenario": args.scenario,
            "evidence_scope": "isolated in-process TestClient fixture; NOT browser, NOT load, NOT production SLO",
            "baseline_sha": _sha(),
            "version": (REPO / "VERSION.txt").read_text(encoding="utf-8").strip(),
            "environment": {
                "platform": platform.platform(), "machine": platform.machine(),
                "cpu_count": os.cpu_count(), "python": sys.version.split()[0],
                "data_root_is_fresh_temp": True, "test_client": True,
            },
            "fixture": {
                "project": 1, "algorithms": 1, "algorithm_versions": 0,
                "training_tasks": 1, "seed_material": 1,
                "zip_import_task": "RUNNING leased fixture task only; no real ZIP executor was started"
                    if args.scenario == "zip-import" else None,
                "upload_scenario": "one real multipart image uploaded in a separate thread, held at an isolated "
                    "gate after body receipt and before the real ingestion owner; gate wait is synthetic"
                    if args.scenario == "image-upload" else None,
            },
            "requests_per_endpoint": 4,
            "sampling": "one process-local cold sample followed by three warm samples per endpoint; no p95 claim",
            "samples": samples,
            "upload_request": upload_summary,
            "observations": [
                "Server-Timing and structured diagnostics are opt-in; absent SQL uses null (unknown), never 0.",
                "server_headers_ms is time to response start; wall_ms also includes TestClient transport/caller overhead.",
                "request_bytes is measured by the ASGI middleware from received http.request chunks.",
                "Training devices is an external process probe and had no per-stage SQL instrumentation in this fixture.",
                "Legacy bootstrap snapshot returned a real pending/unavailable status in this setup; it is kept as a status sample, not a success.",
                "No external service, hardware training, production data, or large dataset was contacted.",
            ],
        }
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"scenario": args.scenario, "sha": report["baseline_sha"],
            "samples": len(samples), "output": str(output)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
