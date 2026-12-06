"""CLOSE-04 representative server-ZIP import run (explicit, CI/isolated only).

This harness executes the real MATERIAL_IMPORT worker on one generated ZIP and
reports the recorded stage timings, throughput and correctness. It is skipped by
default because AGENTS §10.2 forbids generating 10k images / ~1GB locally:

    RUN_ZIP_IMPORT_SCALE=1 ZIP_IMPORT_IMAGES=10000 ZIP_IMPORT_TARGET_MB=1024 \
        python -m pytest tests/performance/test_zip_import_representative.py -s

The command is meant for a GitHub-hosted runner or an authorised isolated
machine. A small run (e.g. 8 images) is safe locally for harness verification and
is not a performance claim.
"""

from __future__ import annotations

import io
import json
import os
import time
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from platform_core.storage import StorageSourceRepository
from platform_core.storage.import_candidates import ImportCandidateStore
from platform_core.storage.import_tasks import StorageImportHandler
from platform_core.task_runtime import (
    ArtifactStore, Scheduler, TaskKind, TaskRecord, TaskRepository, TaskStatus,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_ZIP_IMPORT_SCALE") != "1",
    reason="explicit representative ZIP run only (CI/authorised environment)",
)

IMAGE_COUNT = int(os.environ.get("ZIP_IMPORT_IMAGES", "10000"))
TARGET_MB = float(os.environ.get("ZIP_IMPORT_TARGET_MB", "1024"))
WIDTH = int(os.environ.get("ZIP_IMPORT_WIDTH", "1280"))
HEIGHT = int(os.environ.get("ZIP_IMPORT_HEIGHT", "720"))


def unique_jpeg(index: int) -> bytes:
    """A JPEG with per-index noise so compression and hashing are real work."""
    image = Image.effect_noise((WIDTH, HEIGHT), 48 + index % 97).convert("RGB")
    image.putpixel((index % WIDTH, (index * 7) % HEIGHT), (index % 256, (index * 3) % 256, 255))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=82)
    return buffer.getvalue()


def build_archive(path: Path) -> dict:
    target_bytes = TARGET_MB * 1024 * 1024
    total = 0
    written = 0
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as archive:
        for index in range(IMAGE_COUNT):
            payload = unique_jpeg(index)
            archive.writestr(f"images/img-{index:05d}.jpg", payload)
            total += len(payload)
            written += 1
            if total >= target_bytes:
                break
    return {"images": written, "bytes": total, "zip_bytes": path.stat().st_size}


class Harness:
    def __init__(self, tmp_path: Path, monkeypatch, archive: Path):
        self.data = tmp_path / "data"
        self.project_id = "p1"
        self.project = self.data / "projects" / self.project_id
        self.project.mkdir(parents=True)
        (self.project / "meta.json").write_text('{"labels": []}', encoding="utf-8")
        self.import_dir = tmp_path / "server-imports"
        self.import_dir.mkdir(parents=True)
        self.archive = self.import_dir / "representative.zip"
        archive.replace(self.archive)
        StorageSourceRepository(self.data / "storage" / "storage_sources.sqlite3").create({
            "id": "source-a", "name": "representative", "type": "local",
            "config": {"root": str(tmp_path / "objects")},
        })
        monkeypatch.setenv("MC_SERVER_IMPORT_DIR", str(self.import_dir))
        task_root = self.data / "task_runtime"
        self.repository = TaskRepository(task_root / "tasks.sqlite3")
        self.artifacts = ArtifactStore(task_root / "artifacts")
        self.task = TaskRecord.new(
            "zip-scale", self.project_id, TaskKind.MATERIAL_IMPORT,
            "request.json", "storage:source-a",
        )
        self.artifacts.atomic_write_json(self.task.task_id, self.task.payload_ref, {
            "mode": "server_zip", "zip_path": "representative.zip",
            "storage_source_id": "source-a", "target_prefix": "representative",
            "recursive": True,
        })
        self.repository.create(self.task)

    def scheduler(self) -> Scheduler:
        return Scheduler(
            self.repository, self.artifacts, "worker",
            {TaskKind.MATERIAL_IMPORT: StorageImportHandler(self.data)},
            {"storage.import"}, lease_seconds=60,
        )

    def run(self) -> dict:
        started = time.monotonic()
        assert self.scheduler().run_once() is True
        waiting = self.repository.get(self.task.task_id)
        assert waiting.status is TaskStatus.AWAITING_CONFIRMATION, waiting.status
        store = ImportCandidateStore(
            self.artifacts.artifact_path(self.task.task_id, "scan/candidates.sqlite3"))
        selection = store.confirm(
            row["object_key"] for row in store.iter_status("IMPORTABLE"))
        self.artifacts.atomic_write_json(self.task.task_id, "scan/confirmation.json", {
            "accepted": True, "selection_digest": selection.digest,
            "selected_count": selection.selected_count,
            "confirmed_at": selection.confirmed_at,
        })
        self.repository.resume_after_confirmation(self.task.task_id)
        assert self.scheduler().run_once() is True
        finished = self.repository.get(self.task.task_id)
        return {
            "elapsed_s": round(time.monotonic() - started, 2),
            "status": finished.status.value,
            "result": self.artifacts.read_json(self.task.task_id, finished.result_ref or "result.json"),
            "timings": self.artifacts.read_json(self.task.task_id, "import-timings.json"),
        }

def test_representative_server_zip_import(tmp_path, monkeypatch):
    archive = tmp_path / "representative.zip"
    facts = build_archive(archive)
    harness = Harness(tmp_path, monkeypatch, archive)
    outcome = harness.run()
    stages = outcome["timings"]["stages"]
    imported = int(outcome["result"].get("imported") or 0)
    report = {
        "images": facts["images"],
        "source_bytes": facts["bytes"],
        "zip_bytes": facts["zip_bytes"],
        "resolution": f"{WIDTH}x{HEIGHT}",
        "status": outcome["status"],
        "imported": imported,
        "elapsed_s": outcome["elapsed_s"],
        "stages_ms": stages,
        "images_per_second": round(imported / max(0.001, outcome["elapsed_s"]), 2),
        "stage_timings_file": outcome["timings"],
    }
    print("ZIP_IMPORT_REPRESENTATIVE " + json.dumps(report, ensure_ascii=False, sort_keys=True))
    assert outcome["status"] == "SUCCEEDED", outcome
    assert imported == facts["images"], (imported, facts["images"])
    for name in ("resolve_ms", "extract_ms", "publish_ms", "scan_ms", "total_ms"):
        assert isinstance(stages[name], (int, float)) and stages[name] >= 0
    for name in ("resolve_duration_ms", "extract_duration_ms", "publish_duration_ms", "scan_duration_ms"):
        assert isinstance(stages[name], (int, float)) and stages[name] >= 0
    assert stages["phase_total_ms"] <= stages["total_ms"] + 1
    assert stages["total_ms"] >= stages["scan_ms"]
