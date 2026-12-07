"""RC-FINAL-B: representative server-ZIP import acceptance (CI/isolated only).

Executes the real MATERIAL_IMPORT worker on one generated YOLO ZIP, with a fixed
image count (default 10,000), unique content, representative resolution, formal
labels/GT and a target size around 1GB. It records stage timings, throughput,
process peak RSS, imported/annotated counts and the actual size deviation.

Skipped by default because AGENTS §10.2 forbids generating this volume on a
developer machine. The dedicated GitHub-hosted acceptance workflow runs:

    RUN_ZIP_IMPORT_SCALE=1 ZIP_IMPORT_IMAGES=10000 ZIP_IMPORT_TARGET_MB=1024 \
    ZIP_IMPORT_MIN_MB=700 ZIP_IMPORT_REPORT=/tmp/zip-representative.json \
        python -m pytest tests/performance/test_zip_import_representative.py -s

A small run (e.g. ZIP_IMPORT_IMAGES=8) verifies the harness only; it is never a
performance claim and never reported as the formal 10k result.
"""

from __future__ import annotations

import io
import json
import os
import sqlite3
import sys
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
MIN_MB = float(os.environ.get("ZIP_IMPORT_MIN_MB", "0"))
MAX_MB = float(os.environ.get("ZIP_IMPORT_MAX_MB", "1600"))
WIDTH = int(os.environ.get("ZIP_IMPORT_WIDTH", "960"))
HEIGHT = int(os.environ.get("ZIP_IMPORT_HEIGHT", "540"))
REPORT_PATH = os.environ.get("ZIP_IMPORT_REPORT", "")


def _jpeg(index: int, quality: int, width: int, height: int) -> bytes:
    """A JPEG whose pixels and noise seed are unique per index."""
    image = Image.effect_noise((width, height), 40 + index % 80).convert("RGB")
    image.putpixel((index % width, (index * 7) % height), (index % 256, (index * 3) % 256, 255))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=quality, optimize=False)
    return buffer.getvalue()


# Multi-complexity probes: resolution and quality both change the byte size, and
# a single 960x540 probe at the lowest quality was still ~2x the target.
_RESOLUTIONS = tuple(dict.fromkeys([
    (WIDTH, HEIGHT), (960, 540), (800, 600), (720, 480), (640, 480), (512, 384),
]))
_QUALITIES = (45, 50, 55, 60, 65, 70, 75, 80, 85, 90)


def _calibrate(target_bytes: float) -> tuple[int, int, int, int]:
    """Pick resolution+quality closest to the per-image byte target.

    Ties prefer the larger image area so a representatively sized picture is used
    whenever it can still land near the target.
    """
    target = max(1.0, target_bytes)
    best: tuple[float, int, int, int, int] | None = None
    for width, height in _RESOLUTIONS:
        for quality in _QUALITIES:
            size = len(_jpeg(0, quality, width, height))
            relative = abs(size - target) / target
            candidate = (round(relative, 6), -(width * height), quality, width, height)
            if best is None or candidate[:2] < best[:2]:
                best = candidate
    assert best is not None
    return best[2], best[3], best[4], len(_jpeg(0, best[2], best[3], best[4]))


def build_archive(path: Path) -> dict:
    """Exactly IMAGE_COUNT unique images + YOLO labels + data.yaml in one ZIP."""
    started = time.perf_counter()
    per_image = (TARGET_MB * 1024 * 1024) / max(1, IMAGE_COUNT)
    quality, width, height, probe_bytes = _calibrate(per_image)
    total_image_bytes = 0
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as archive:
        archive.writestr("data.yaml", "path: .\ntrain: images\nnames:\n  0: fire\n")
        for index in range(IMAGE_COUNT):
            payload = _jpeg(index, quality, width, height)
            name = f"img-{index:05d}"
            archive.writestr(f"images/{name}.jpg", payload)
            archive.writestr(f"labels/{name}.txt", b"0 0.5 0.5 0.2 0.2\n")
            total_image_bytes += len(payload)
    return {
        "images": IMAGE_COUNT,
        "quality": quality,
        "probe_image_bytes": probe_bytes,
        "image_bytes": total_image_bytes,
        "average_image_bytes": round(total_image_bytes / max(1, IMAGE_COUNT), 1),
        "zip_bytes": path.stat().st_size,
        "generation_s": round(time.perf_counter() - started, 2),
        "resolution": f"{width}x{height}",
        "width": width,
        "height": height,
    }


def _peak_rss_mb() -> float | None:
    try:
        import resource
        value = float(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    except (ImportError, ValueError, OSError):
        return None
    # Linux reports KiB, macOS reports bytes.
    return round(value / 1024.0 / 1024.0, 1) if sys.platform != "darwin" else round(value / 1024.0, 1)


class Harness:
    def __init__(self, tmp_path: Path, monkeypatch, archive: Path):
        self.data = tmp_path / "data"
        self.project_id = "p1"
        self.project = self.data / "projects" / self.project_id
        self.project.mkdir(parents=True)
        (self.project / "meta.json").write_text(
            json.dumps({"labels": ["fire"], "label_meta": [{"code": "fire", "status": "active"}]}),
            encoding="utf-8")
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
            "recursive": True, "import_format": "yolo",
        })
        self.repository.create(self.task)

    def scheduler(self) -> Scheduler:
        return Scheduler(
            self.repository, self.artifacts, "worker",
            {TaskKind.MATERIAL_IMPORT: StorageImportHandler(self.data)},
            {"storage.import"}, lease_seconds=120,
        )

    def run(self) -> dict:
        started = time.perf_counter()
        assert self.scheduler().run_once() is True
        waiting = self.repository.get(self.task.task_id)
        if waiting.status is not TaskStatus.AWAITING_CONFIRMATION:
            detail = {"error": waiting.error, "result": None, "checkpoint": None}
            try:
                if waiting.result_ref:
                    detail["result"] = self.artifacts.read_json(self.task.task_id, waiting.result_ref)
            except Exception:
                pass
            try:
                detail["checkpoint"] = self.artifacts.read_json(self.task.task_id, "checkpoints/worker.json")
            except Exception:
                pass
            raise AssertionError((waiting.status, detail))
        store = ImportCandidateStore(
            self.artifacts.artifact_path(self.task.task_id, "scan/candidates.sqlite3"))
        selection = store.confirm(
            row["object_key"] for row in store.iter_status("IMPORTABLE"))
        self.artifacts.atomic_write_json(self.task.task_id, "scan/confirmation.json", {
            "accepted": True, "selection_digest": selection.digest,
            "selected_count": selection.selected_count,
            "confirmed_at": selection.confirmed_at,
            "label_mapping": {"0": "fire"}, "create_labels": [],
            "accept_quality_report": True,
        })
        self.repository.resume_after_confirmation(self.task.task_id)
        assert self.scheduler().run_once() is True
        finished = self.repository.get(self.task.task_id)
        import_s = round(time.perf_counter() - started, 2)
        result = self.artifacts.read_json(self.task.task_id, finished.result_ref or "result.json")
        timings = self.artifacts.read_json(self.task.task_id, "import-timings.json")
        materials_db = self.project / "materials.sqlite3"
        annotations_db = self.project / "annotations.sqlite3"
        with sqlite3.connect(materials_db) as database:
            material_total = int(database.execute("SELECT COUNT(*) FROM materials").fetchone()[0])
        with sqlite3.connect(annotations_db) as database:
            annotation_total = int(database.execute(
                "SELECT COUNT(*) FROM annotations WHERE annotation_state='annotated'").fetchone()[0])
        return {
            "status": finished.status.value,
            "import_s": import_s,
            "result": result,
            "timings": timings,
            "material_total": material_total,
            "annotation_total": annotation_total,
            "peak_rss_mb": _peak_rss_mb(),
        }


def test_representative_server_zip_import(tmp_path, monkeypatch):
    archive = tmp_path / "representative.zip"
    facts = build_archive(archive)
    harness = Harness(tmp_path, monkeypatch, archive)
    outcome = harness.run()
    imported = int(outcome["result"].get("imported") or 0)
    zip_mb = round(facts["zip_bytes"] / 1024 / 1024, 2)
    deviation_pct = round((facts["zip_bytes"] - TARGET_MB * 1024 * 1024)
                          / (TARGET_MB * 1024 * 1024) * 100, 2)
    report = {
        "mode": "server_zip",
        "formal_scale": IMAGE_COUNT >= 10000,
        "images_requested": IMAGE_COUNT,
        "images_generated": facts["images"],
        "resolution": facts["resolution"],
        "jpeg_quality": facts["quality"],
        "average_image_bytes": facts["average_image_bytes"],
        "zip_bytes": facts["zip_bytes"],
        "zip_mb": zip_mb,
        "target_mb": TARGET_MB,
        "size_deviation_pct": deviation_pct,
        "generation_s": facts["generation_s"],
        "import_s": outcome["import_s"],
        "imported": imported,
        "material_total": outcome["material_total"],
        "annotation_total": outcome["annotation_total"],
        "status": outcome["status"],
        "images_per_second": round(imported / max(0.001, outcome["import_s"]), 2),
        "peak_rss_mb": outcome["peak_rss_mb"],
        "stage_timings": outcome["timings"].get("stages", {}),
        "runner": {
            "platform": sys.platform,
            "python": sys.version.split()[0],
            "cpu_count": os.cpu_count(),
        },
    }
    print("ZIP_IMPORT_REPRESENTATIVE " + json.dumps(report, ensure_ascii=False, sort_keys=True))
    if REPORT_PATH:
        Path(REPORT_PATH).write_text(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=1),
                                     encoding="utf-8")
    assert outcome["status"] == "SUCCEEDED", outcome
    assert facts["images"] == IMAGE_COUNT, (facts["images"], IMAGE_COUNT)
    assert imported == IMAGE_COUNT, (imported, IMAGE_COUNT)
    assert outcome["material_total"] == IMAGE_COUNT, (outcome["material_total"], IMAGE_COUNT)
    assert outcome["annotation_total"] == IMAGE_COUNT, (outcome["annotation_total"], IMAGE_COUNT)
    if MIN_MB:
        assert zip_mb >= MIN_MB, (zip_mb, MIN_MB)
    assert zip_mb <= MAX_MB, (zip_mb, MAX_MB)
    stages = outcome["timings"]["stages"]
    for name in ("resolve_ms", "extract_ms", "publish_ms", "scan_ms", "total_ms",
                 "resolve_duration_ms", "extract_duration_ms", "publish_duration_ms",
                 "scan_duration_ms", "phase_total_ms"):
        assert isinstance(stages[name], (int, float)) and stages[name] >= 0
