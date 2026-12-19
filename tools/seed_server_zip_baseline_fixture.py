"""Seed/confirm the existing durable server-ZIP import fixture for a baseline.

This is not a new import owner: it uses the same TaskRepository, ArtifactStore,
StorageSourceRepository and ImportCandidateStore paths as
tests/integration/test_server_zip_import_worker.py. The real Worker is launched
separately by the browser baseline through the existing task_worker CLI.
"""
from __future__ import annotations

import argparse
import io
import os
import random
import sys
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from platform_core.storage import StorageSourceRepository
from platform_core.storage.import_candidates import ImportCandidateStore
from platform_core.task_runtime import ArtifactStore, TaskKind, TaskRecord, TaskRepository


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--task-id", default="baseline-zip-import")
    parser.add_argument("--images", type=int, default=40)
    parser.add_argument("--action", choices=("seed", "confirm"), required=True)
    args = parser.parse_args()
    data = Path(args.data_dir).resolve()
    project = data / "projects" / args.project_id
    runtime = data / "task_runtime"
    repository = TaskRepository(runtime / "tasks.sqlite3")
    artifacts = ArtifactStore(runtime / "artifacts")
    if args.action == "seed":
        project.mkdir(parents=True, exist_ok=True)
        meta = project / "meta.json"
        if not meta.exists():
            meta.write_text('{"labels": []}', encoding="utf-8")
        import_dir = Path(os.environ.get("MC_SERVER_IMPORT_DIR") or (data / "server-imports"))
        import_dir.mkdir(parents=True, exist_ok=True)
        archive = import_dir / "baseline.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as output:
            for index in range(max(1, args.images)):
                noise = random.Random(index).randbytes(32 * 24 * 3)
                image = Image.frombytes("RGB", (32, 24), noise)
                ImageDraw.Draw(image).rectangle((3, 3, 28, 20), outline=(240, 240, 240))
                stream = io.BytesIO()
                image.save(stream, format="JPEG")
                output.writestr(f"images/baseline-{index:04d}.jpg", stream.getvalue())
        StorageSourceRepository(data / "storage" / "storage_sources.sqlite3").create({
            "id": "baseline-source", "name": "baseline isolated local",
            "type": "local", "config": {"root": str(data / "baseline-storage-root")},
        })
        task = TaskRecord.new(args.task_id, args.project_id, TaskKind.MATERIAL_IMPORT,
                              "request.json", "storage:baseline-source")
        repository.create(task)
        artifacts.atomic_write_json(args.task_id, task.payload_ref, {
            "mode": "server_zip", "zip_path": "baseline.zip",
            "storage_source_id": "baseline-source", "target_prefix": "baseline",
            "recursive": True,
        })
    else:
        store = ImportCandidateStore(artifacts.artifact_path(args.task_id, "scan/candidates.sqlite3"))
        selection = store.confirm(row["object_key"] for row in store.iter_status("IMPORTABLE"))
        artifacts.atomic_write_json(args.task_id, "scan/confirmation.json", {
            "accepted": True,
            "selection_digest": selection.digest,
            "selected_count": selection.selected_count,
            "confirmed_at": selection.confirmed_at,
        })
        repository.resume_after_confirmation(args.task_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
