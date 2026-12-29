from __future__ import annotations

import hashlib
import io
import json
import mimetypes
import os
import time
import zipfile
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from typing import Any, Iterable, Iterator

from PIL import Image, UnidentifiedImageError

from platform_core.material_repository import MaterialRepository, open_material_repository
from platform_core.annotation_repository import AnnotationRepository, open_annotation_repository
from platform_core.annotations import annotation_summary
from platform_core.labels import active_project_label_ids, label_governance_fence
from platform_core.performance_diagnostics import window as performance_window
from platform_core.secrets import KeyringSecretStore, SecretCredentialStore
from platform_core.task_runtime import ArtifactStore, TaskKind, TaskStatus

from .errors import redact_storage_error
from .factory import StorageProviderFactory
from .import_candidates import ImportCandidateStore
from .import_confirmation import external_label_facts
from .models import StorageType
from .source_repository import StorageSourceRepository, open_storage_source_repository
from .yolo_import import YoloImportError, YoloImportScanner, YoloScanCancelled
from .zip_import import (
    ExtractionCancelled,
    ServerZipImportError,
    UnsafeArchive,
    extract_server_zip,
    finalize_server_zip_publication,
    resolve_server_zip,
)


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
MANIFEST_REF = "scan/candidates.sqlite3"


def _confirmed_import_label_ids(
    project_path: Path, annotation_scope: Iterable[str],
) -> dict[str, int]:
    label_ids = active_project_label_ids(project_path) or {}
    inactive = [
        str(code).strip()
        for code in annotation_scope
        if str(code).strip() and str(code).strip() not in label_ids
    ]
    if inactive:
        raise ValueError(
            "confirmed platform label is no longer active; "
            "resolve the label before retrying: "
            + ", ".join(sorted(set(inactive))[:10])
        )
    return label_ids


SCAN_RESULT_REF = "scan/result.json"
FINAL_RESULT_REF = "scan/final.json"
ERROR_RESULT_REF = "scan/error.json"
BATCH_SIZE = 500


INDEX_BATCH_SIZE = 50
def _sha256_stream(stream, *, cancelled=None) -> str:
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        if cancelled is not None and cancelled():
            raise InterruptedError("storage scan cancelled")
        digest.update(chunk)
    return digest.hexdigest()


def _provider(data_dir: Path, project_id: str, source):
    credentials = {}
    if source.secret_ref:
        try:
            credentials = SecretCredentialStore(KeyringSecretStore()).get(source.secret_ref) or {}
        except Exception as error:
            raise EnvironmentError(
                f"storage credential is unavailable: {redact_storage_error(error)}"
            ) from error
    return StorageProviderFactory(
        data_dir=data_dir,
        project_dir=data_dir / "projects" / project_id,
        credentials={source.id: credentials},
    ).create(source)


def iter_provider_objects(provider, prefix: str, recursive: bool) -> Iterator[Any]:
    """Use provider streaming capability when available, otherwise bounded pages."""
    streaming = getattr(provider, "iter_objects", None)
    if callable(streaming):
        yield from streaming(prefix, recursive=recursive)
        return
    cursor = None
    while True:
        page = provider.list_objects(
            prefix, recursive=recursive, cursor=cursor, limit=BATCH_SIZE,
        )
        yield from page.items
        if not page.next_cursor:
            return
        cursor = page.next_cursor


def _stored_name(image_id: str, object_key: str) -> str:
    suffix = Path(object_key).suffix.lower()
    return f"{image_id}{suffix}" if suffix in IMAGE_EXTENSIONS else f"{image_id}.img"


def server_import_dir(data_dir: Path) -> Path:
    configured = os.environ.get("MC_SERVER_IMPORT_DIR", "").strip()
    return (
        Path(configured).expanduser() if configured else data_dir / "imports"
    ).resolve()


class StorageImportHandler:
    def __init__(self, data_dir: str | Path) -> None:
        self.data_dir = Path(data_dir).resolve()

    @staticmethod
    def _request(context) -> dict[str, Any]:
        request = context.artifacts.read_json(
            context.task.task_id, context.task.payload_ref, default={},
        )
        return dict(request) if isinstance(request, dict) else {}

    def _source_and_provider(self, context, request):
        source_id = str(request.get("storage_source_id") or "")
        if not source_id:
            raise ValueError("storage_source_id is required")
        sources = open_storage_source_repository(
            self.data_dir / "storage" / "storage_sources.sqlite3"
        )
        source = sources.get(source_id)
        if source is None:
            raise FileNotFoundError(f"storage source does not exist: {source_id}")
        if not source.enabled:
            raise EnvironmentError("storage source is disabled")
        provider = _provider(self.data_dir, context.task.project_id, source)
        health = provider.health_check()
        if not health.ok:
            raise EnvironmentError(redact_storage_error(health.message))
        return source, provider

    @staticmethod
    def _inspect(provider, source, item, *, cancelled=None) -> dict[str, Any]:
        key = str(item.key)

        def ensure_active() -> None:
            if cancelled is not None and cancelled():
                raise InterruptedError("storage scan cancelled")

        ensure_active()
        base = {
            "filename": Path(key).name,
            "storage_source_id": source.id,
            "storage_type": source.type,
            "object_key": key,
            "content_sha256": "",
            "size_bytes": max(0, int(item.size_bytes or 0)),
            "etag": str(item.etag or ""),
            "width": 0,
            "height": 0,
            "status": "SKIPPED",
            "error": "",
            "duplicate": False,
        }
        if Path(key).suffix.lower() not in IMAGE_EXTENSIONS:
            return base
        try:
            # One read per object: the previous implementation decoded the image
            # and then reopened the same object to hash it, doubling local I/O and
            # remote round-trips for every scanned image. The exact bytes read here
            # are the identity source, so the digest cannot change.
            chunks: list[bytes] = []
            digest = hashlib.sha256()
            with closing(provider.open_reader(key)) as stream:
                while True:
                    chunk = stream.read(1024 * 1024)
                    if not chunk:
                        break
                    # A remote read may take seconds per chunk; Stop must not start
                    # more remote I/O after cancellation became durable.
                    ensure_active()
                    chunks.append(chunk)
                    digest.update(chunk)
            payload = b"".join(chunks)
            ensure_active()
            actual_sha256 = digest.hexdigest()
            declared_sha256 = str(item.sha256 or "").strip().lower()
            if declared_sha256 and declared_sha256 != actual_sha256:
                # A provider-supplied digest is evidence about some object, not
                # proof about the bytes just read. Disagreeing content must never
                # enter the library carrying the wrong identity (dedupe and the
                # Train-only identity rule both depend on this digest).
                base.update({
                    "status": "FAILED",
                    "error": "SHA256_MISMATCH: 读取内容与来源摘要不一致，已拒绝入库",
                })
                return base
            declared_size = int(item.size_bytes or 0)
            if declared_size <= 0:
                raise ValueError("image object is empty")
            if declared_size != len(payload):
                # The object changed size between listing and read; do not record
                # evidence for bytes the listing never described.
                raise ValueError("object size changed during scan")
            content_sha256 = actual_sha256
            ensure_active()
            with Image.open(io.BytesIO(payload)) as image:
                width, height = image.size
                image.verify()
            ensure_active()
            base.update({
                "content_sha256": content_sha256,
                "width": int(width),
                "height": int(height),
                "status": "IMPORTABLE",
            })
        except InterruptedError:
            raise
        except (UnidentifiedImageError, OSError, ValueError) as error:
            base.update({"status": "INVALID", "error": redact_storage_error(error)})
        except Exception as error:
            base.update({"status": "FAILED", "error": redact_storage_error(error)})
        return base

    @staticmethod
    def _flush_scan_batch(store, materials, rows: list[dict[str, Any]], supplement=False) -> None:
        if not rows:
            return
        valid = [row for row in rows if row["status"] == "IMPORTABLE"]
        hashes = [str(row["content_sha256"]) for row in valid]
        material_hashes = materials.find_existing_content_hashes(hashes)
        manifest_hashes = store.find_content_hashes(hashes)
        material_references = materials.find_existing_storage_references(
            (row["storage_source_id"], row["object_key"]) for row in valid
        )
        batch_hashes: set[str] = set()
        for row in valid:
            content_hash = str(row["content_sha256"])
            reference = (str(row["storage_source_id"]), str(row["object_key"]))
            if supplement and reference in material_references:
                # The same object is a metadata/annotation update, not a second material.
                batch_hashes.add(content_hash)
                continue
            if (
                reference in material_references
                or content_hash in material_hashes
                or content_hash in manifest_hashes
                or content_hash in batch_hashes
            ):
                row["status"] = "DUPLICATE"
                row["duplicate"] = True
            batch_hashes.add(content_hash)
        store.upsert_many(rows)
        rows.clear()

    @staticmethod
    def _checkpoint_scan(context, store, current_key: str) -> None:
        counts = store.counts()
        scanned = sum(counts.values())
        checkpoint = {
            **context.load_checkpoint(),
            "stage": "SCANNING",
            "scanned_files": scanned,
            "importable_images": counts.get("IMPORTABLE", 0),
            "duplicates": counts.get("DUPLICATE", 0),
            "invalid_images": counts.get("INVALID", 0),
            "skipped_files": counts.get("SKIPPED", 0),
            "failed": counts.get("FAILED", 0),
            "current_object": current_key,
        }
        context.save_checkpoint(checkpoint)
        context.heartbeat(
            stage="SCANNING",
            current_item=(
                f"已扫描 {scanned} 个对象 · 可导入 {counts.get('IMPORTABLE', 0)} 张 · "
                f"重复 {counts.get('DUPLICATE', 0)} · "
                f"失败 {counts.get('FAILED', 0) + counts.get('INVALID', 0)} · 当前 {current_key}"
            ),
        )

    def _scan(self, context, request):
        try:
            return self._scan_impl(context, request)
        except YoloScanCancelled:
            return TaskStatus.CANCELLED, None
        except YoloImportError as error:
            context.artifacts.atomic_write_json(context.task.task_id, ERROR_RESULT_REF, {
                "stage": "failed", "mode": str(request.get("mode") or "storage_scan"),
                "error": error.to_public_dict(),
            })
            return TaskStatus.FAILED, ERROR_RESULT_REF

    def _scan_impl(self, context, request):
        source, provider = self._source_and_provider(context, request)
        materials = open_material_repository(
            self.data_dir / "projects" / context.task.project_id
        )
        prefix = str(request.get("prefix") or "")
        recursive = bool(request.get("recursive", True))
        store = ImportCandidateStore(
            context.artifacts.artifact_path(context.task.task_id, MANIFEST_REF)
        )
        last_heartbeat = time.monotonic()

        def yolo_progress(key):
            nonlocal last_heartbeat
            if time.monotonic() - last_heartbeat >= 5:
                context.heartbeat(
                    stage="SCANNING", current_item=f"YOLO 数据集分析：{key}",
                )
                last_heartbeat = time.monotonic()

        scanner = YoloImportScanner(
            provider, store, iter_provider_objects, cancelled=context.cancel_requested,
            progress=yolo_progress,
        )
        # Payloads created before format selection was introduced retain image-only behavior.
        import_format = scanner.prepare(
            str(request.get("import_format", "images")), prefix=prefix, recursive=recursive,
            dataset_yaml=request.get("dataset_yaml") or request.get("yaml_key"),
        )
        if import_format == "yolo":
            objects = scanner.iter_images()
        elif request.get("import_format") == "auto":
            objects = scanner.iter_inventory()
        else:
            objects = iter_provider_objects(provider, prefix, recursive)
        batch: list[dict[str, Any]] = []
        current_key = ""
        for item in objects:
            if context.cancel_requested():
                self._flush_scan_batch(store, materials, batch, import_format == 'yolo')
                return TaskStatus.CANCELLED, None
            current_key = str(item.key)
            try:
                inspected = self._inspect(
                    provider, source, item, cancelled=context.cancel_requested,
                )
            except InterruptedError:
                # Preserve only work that completed before the cancelled object.
                # The in-flight object itself must never enter the candidate truth.
                self._flush_scan_batch(
                    store, materials, batch, import_format == "yolo",
                )
                return TaskStatus.CANCELLED, None
            if context.cancel_requested():
                self._flush_scan_batch(
                    store, materials, batch, import_format == "yolo",
                )
                return TaskStatus.CANCELLED, None
            batch.append(inspected)
            if len(batch) >= BATCH_SIZE:
                self._flush_scan_batch(store, materials, batch, import_format == 'yolo')
                self._checkpoint_scan(context, store, current_key)
        self._flush_scan_batch(store, materials, batch, import_format == 'yolo')
        self._checkpoint_scan(context, store, current_key)
        quality = scanner.scan_annotations() if import_format == "yolo" else None

        counts = store.counts()
        scanned = sum(counts.values())
        result = {
            "stage": "awaiting_confirmation",
            "mode": str(request.get("mode") or "storage_scan"),
            "storage_source_id": source.id,
            "prefix": prefix,
            "recursive": recursive,
            "scanned_files": scanned,
            "importable_images": counts.get("IMPORTABLE", 0),
            "duplicates": counts.get("DUPLICATE", 0),
            "invalid_images": counts.get("INVALID", 0),
            "skipped_files": counts.get("SKIPPED", 0),
            "failed": counts.get("FAILED", 0),
            # Compatibility summary fields used by the existing UI.
            "scanned": scanned,
            "importable": counts.get("IMPORTABLE", 0),
            "manifest_ref": MANIFEST_REF,
            "failure_examples": store.failure_page(limit=200),
        }
        if "import_format" in request or import_format == "yolo":
            result["import_format"] = import_format
        if quality is not None:
            result.update({"dataset_yaml": scanner.yaml_key, "quality": quality})
            meta_path = self.data_dir / 'projects' / context.task.project_id / 'meta.json'
            meta = json.loads(meta_path.read_text(encoding='utf-8'))
            labels = [{**(meta.get('label_meta', [])[i] if i < len(meta.get('label_meta', [])) else {}), 'code': code}
                      for i, code in enumerate(meta.get('labels') or [])]
            result['external_classes'] = external_label_facts(store.external_classes())
        context.heartbeat(
            progress=50,
            stage="FINALIZING",
            current_item=(
                f"扫描完成：{scanned} 个对象，可导入 {counts.get('IMPORTABLE', 0)} 张"
            ),
        )
        context.artifacts.atomic_write_json(
            context.task.task_id, SCAN_RESULT_REF, result,
        )
        return TaskStatus.AWAITING_CONFIRMATION, SCAN_RESULT_REF

    @staticmethod
    def _zip_error(
        context, error: ServerZipImportError, live_state: dict[str, Any] | None = None,
    ) -> str:
        checkpoint = context.load_checkpoint()
        zip_state = checkpoint.get("zip_import")
        zip_state = zip_state if isinstance(zip_state, dict) else {}
        if live_state:
            zip_state = {**zip_state, **live_state}
        result = {
            "stage": "cancelled" if isinstance(error, ExtractionCancelled) else "failed",
            "mode": "server_zip",
            "error": {
                "code": error.code,
                "message": error.message,
                "detail": error.detail,
                "solution": error.solution,
                "context": dict(error.context),
            },
            "extracted_files": max(0, int(zip_state.get("extracted_files") or 0)),
            "extracted_bytes": max(0, int(zip_state.get("extracted_bytes") or 0)),
            "declared_files": max(0, int(zip_state.get("declared_files") or 0)),
            "declared_bytes": max(0, int(zip_state.get("declared_bytes") or 0)),
            "current_file": str(zip_state.get("current_file") or ""),
        }
        context.artifacts.atomic_write_json(
            context.task.task_id, ERROR_RESULT_REF, result,
        )
        return ERROR_RESULT_REF

    def _server_zip_source(self, context, request):
        source_id = str(request.get("storage_source_id") or "")
        source = open_storage_source_repository(
            self.data_dir / "storage" / "storage_sources.sqlite3"
        ).get(source_id)
        if source is None:
            raise UnsafeArchive(
                "The storage source does not exist",
                code="ZIP_LOCAL_STORAGE_REQUIRED",
                solution="Choose an existing local storage source.",
            )
        # Reject remote providers before resolving credentials or performing a
        # health check. Server ZIP publication requires an atomic local rename.
        if StorageType.parse(source.type) is not StorageType.LOCAL:
            raise UnsafeArchive(
                "Server ZIP import requires a local storage source",
                code="ZIP_LOCAL_STORAGE_REQUIRED",
                solution="Choose a configured local storage source for server ZIP import.",
            )
        source, provider = self._source_and_provider(context, request)
        root = getattr(provider, "root", None)
        if not isinstance(root, Path):
            raise UnsafeArchive(
                "The local storage provider does not expose a physical root",
                code="ZIP_LOCAL_STORAGE_REQUIRED",
                solution="Repair or replace the configured local storage provider.",
            )
        target_prefix = str(request.get("target_prefix") or "").strip()
        if not target_prefix:
            raise UnsafeArchive(
                "target_prefix is required for server ZIP import",
                code="ZIP_TARGET_REQUIRED",
                solution="Choose a new, non-empty directory under the local storage root.",
            )
        zip_path = str(request.get("zip_path") or "")
        archive = resolve_server_zip(server_import_dir(self.data_dir), zip_path)
        return source, provider, root, target_prefix, zip_path, archive

    def _server_zip(self, context, request):
        live_state: dict[str, Any] = {}
        # Stage timings make a slow ZIP import diagnosable without guessing. This
        # artifact is best-effort diagnostics: it never changes the task result.
        timings: dict[str, float] = {}
        windows: list[dict[str, Any]] = []
        identity = {"task_id": context.task.task_id, "attempt": int(context.task.attempt)}
        started = time.perf_counter()

        def mark(stage: str) -> None:
            timings[stage] = round((time.perf_counter() - started) * 1000, 2)

        def flush() -> None:
            mark("total_ms")
            # The historical keys are cumulative checkpoints (milliseconds since
            # this run started), which read like per-stage durations but are not.
            # Add explicit per-stage durations derived from the checkpoint order,
            # so a slow phase is identifiable without doing the subtraction by hand.
            order = ("resolve_ms", "extract_ms", "publish_ms", "scan_ms")
            marks = sorted((value, name) for name, value in timings.items() if name in order)
            previous = 0.0
            for value, name in marks:
                timings[name.replace("_ms", "_duration_ms")] = round(max(0.0, value - previous), 2)
                previous = max(previous, float(value))
            if marks:
                timings["phase_total_ms"] = round(previous, 2)
            try:
                context.artifacts.atomic_write_json(
                    context.task.task_id, "import-timings.json",
                    {"schema_version": 3 if windows else 2, "kind": "server_zip",
                     "stages": dict(timings), **({"windows": list(windows)} if windows else {})},
                )
            except Exception:
                pass

        try:
            with performance_window("zip.resolve", identity) as observed:
                if observed is not None:
                    windows.append(observed)
                _source, _provider, root, target_prefix, zip_path, archive = (
                    self._server_zip_source(context, request)
                )
            mark("resolve_ms")
            checkpoint = context.load_checkpoint()
            saved = checkpoint.get("zip_import")
            saved = dict(saved) if isinstance(saved, dict) else {}
            if saved.get("published") is True:
                if (
                    saved.get("target_prefix") != target_prefix
                    or saved.get("zip_path") != zip_path
                ):
                    raise UnsafeArchive(
                        "Server ZIP request no longer matches its durable checkpoint",
                        code="ZIP_CHECKPOINT_MISMATCH",
                        solution="Create a new import task instead of changing a running task.",
                    )
                with performance_window("zip.publish", identity) as observed:
                    if observed is not None:
                        windows.append(observed)
                    finalize_server_zip_publication(
                        root, target_prefix, task_id=context.task.task_id,
                    )
                mark("publish_ms")
            else:
                completed = saved.get("completed_members")
                completed = completed if isinstance(completed, dict) else {}
                # A checkpoint serializes every completed member. Writing it once
                # per member is quadratic on a 10k-file archive, so persist in
                # bounded batches: a crash re-extracts at most the last batch and
                # extraction stays idempotent, while the final published checkpoint
                # still records the complete member set.
                persist_every = 200
                persisted_count = 0
                last_persist = time.monotonic()

                def on_extract(progress):
                    nonlocal persisted_count, last_persist
                    if progress.completed_member is not None:
                        completed[progress.completed_member.name] = asdict(
                            progress.completed_member
                        )
                    state = {
                        "zip_path": zip_path,
                        "target_prefix": target_prefix,
                        "published": False,
                        "completed_members": completed,
                        "extracted_files": progress.extracted_files,
                        "extracted_bytes": progress.extracted_bytes,
                        "declared_files": progress.declared_files,
                        "declared_bytes": progress.declared_bytes,
                        "current_file": progress.current_member,
                    }
                    live_state.clear()
                    live_state.update(state)
                    if progress.completed_member is not None:
                        now = time.monotonic()
                        final_member = progress.extracted_files >= progress.declared_files
                        if (final_member
                                or len(completed) - persisted_count >= persist_every
                                or now - last_persist >= 5.0):
                            # The last member is persisted even inside a batch so a
                            # crash after publication can still verify every member
                            # through the published-marker recovery path.
                            context.save_checkpoint({"stage": "extracting", "zip_import": state})
                            persisted_count = len(completed)
                            last_persist = now
                    percent = (
                        min(45.0, 45.0 * progress.extracted_bytes / progress.declared_bytes)
                        if progress.declared_bytes else 0.0
                    )
                    context.heartbeat(
                        progress=percent,
                        stage="extracting",
                        current_item=(
                            f"已解压 {progress.extracted_files} 个文件 · "
                            f"{progress.extracted_bytes} 字节 · 当前 {progress.current_member}"
                        ),
                    )
                    return not context.cancel_requested()

                if context.cancel_requested():
                    return TaskStatus.CANCELLED, None
                with performance_window("zip.extract", identity) as observed:
                    if observed is not None:
                        windows.append(observed)
                    report = extract_server_zip(
                        archive,
                        root,
                        target_prefix,
                        task_id=context.task.task_id,
                        completed=completed,
                        on_progress=on_extract,
                    )
                mark("extract_ms")
                state = {
                    "zip_path": zip_path,
                    "target_prefix": target_prefix,
                    "published": True,
                    "completed_members": {
                        name: asdict(record) for name, record in report.members.items()
                    },
                    "extracted_files": report.extracted_files,
                    "extracted_bytes": report.extracted_bytes,
                    "declared_files": report.extracted_files,
                    "declared_bytes": report.extracted_bytes,
                    "current_file": "",
                }
                # This checkpoint precedes marker removal. A crash before it is
                # recovered through the task-owned marker and verified records.
                context.save_checkpoint({"stage": "published", "zip_import": state})
                with performance_window("zip.publish", identity) as observed:
                    if observed is not None:
                        windows.append(observed)
                    finalize_server_zip_publication(
                        root, target_prefix, task_id=context.task.task_id,
                    )
                mark("publish_ms")

            scan_request = dict(request)
            scan_request["prefix"] = target_prefix
            scan_request["recursive"] = bool(request.get("recursive", True))
            with performance_window("zip.scan", identity) as observed:
                if observed is not None:
                    windows.append(observed)
                status, result_ref = self._scan(context, scan_request)
            mark("scan_ms")
            return status, result_ref
        except ExtractionCancelled as error:
            return TaskStatus.CANCELLED, self._zip_error(context, error, live_state)
        except ServerZipImportError as error:
            return TaskStatus.FAILED, self._zip_error(context, error, live_state)
        finally:
            flush()

    @staticmethod
    def _material_record(row: dict[str, Any], project_id: str) -> dict[str, Any]:
        image_id = str(row["image_id"])
        key = str(row["object_key"])
        return {
            "id": image_id,
            "filename": row.get("filename") or Path(key).name,
            "stored_name": _stored_name(image_id, key),
            "storage_source_id": row["storage_source_id"],
            "storage_type": row["storage_type"],
            "object_key": key,
            "content_sha256": row["content_sha256"],
            "size_bytes": row["size_bytes"],
            "etag": row.get("etag") or "",
            "width": row["width"],
            "height": row["height"],
            "url": f"/api/v61/projects/{project_id}/materials/{image_id}/content",
            "source_type": "storage_import",
            "processing_status": "pending_decision",
            "split": "unassigned",
            "labels": [],
            "box_count": 0,
            "annotated": False,
            "annotation_state": "unannotated",
        }

    @staticmethod
    def _reconcile_selected(store, materials) -> tuple[int, int, int]:
        """Return exact selected, indexed, and material counts in bounded pages."""
        selected = indexed = imported = 0
        page: list[dict[str, Any]] = []

        def reconcile_page() -> None:
            nonlocal imported
            if not page:
                return
            persisted = {
                str(row["id"]): row
                for row in materials.get_many(str(row["image_id"]) for row in page)
            }
            for row in page:
                current = persisted.get(str(row["image_id"]))
                if current is not None and (
                    str(current.get("storage_source_id")) == str(row["storage_source_id"])
                    and str(current.get("object_key")) == str(row["object_key"])
                    and str(current.get("content_sha256")) == str(row["content_sha256"])
                ):
                    imported += 1
            page.clear()

        for row in store.iter_status("IMPORTABLE", batch_size=BATCH_SIZE):
            if not row.get("selected"):
                continue
            selected += 1
            indexed += int(bool(row.get("indexed")))
            page.append(row)
            if len(page) == BATCH_SIZE:
                reconcile_page()
        reconcile_page()
        return selected, indexed, imported

    def _remote_material_publisher(self, context, request):
        if str(request.get("execution_mode") or "local").strip().lower() != "agent":
            return None
        if not context.task.result_ref:
            raise RuntimeError("confirmed Agent material import has no verified review result")
        result = context.artifacts.read_json(
            context.task.task_id,
            context.task.result_ref,
            default={},
        )
        if not isinstance(result, dict):
            raise RuntimeError("confirmed Agent material review result is unavailable")
        archive_ref = str(result.get("material_review_archive_ref") or "")
        staging_ref = str(result.get("material_staging_ref") or "")
        expected_sha = str(result.get("output_sha256") or "").strip().lower()
        expected_size = int(result.get("output_size_bytes") or 0)
        if not archive_ref or not staging_ref or len(expected_sha) != 64 or expected_size <= 0:
            raise RuntimeError("confirmed Agent material review metadata is incomplete")
        archive_path = context.artifacts.artifact_path(
            context.task.task_id,
            archive_ref,
        )
        if not archive_path.is_file() or archive_path.is_symlink():
            raise RuntimeError("verified Agent material review archive is missing")
        if int(archive_path.stat().st_size) != expected_size:
            raise RuntimeError("verified Agent material review archive size changed")
        with archive_path.open("rb") as stream:
            if _sha256_stream(stream) != expected_sha:
                raise RuntimeError("verified Agent material review archive hash changed")

        from platform_core.remote_material_import import RemoteMaterialStagingStore
        _source, provider = self._source_and_provider(context, request)
        remote = request.get("remote_execution")
        material = remote.get("material_import") if isinstance(remote, dict) else {}
        remote_mode = (
            str(material.get("mode") or "zip_scan")
            if isinstance(material, dict)
            else "zip_scan"
        )
        if remote_mode == "storage_scan":
            def publish_existing(rows):
                for row in rows:
                    if context.cancel_requested():
                        raise InterruptedError(
                            "material import cancelled before source verification"
                        )
                    key = str(row["object_key"])
                    if not provider.exists(key):
                        raise RuntimeError(
                            "confirmed storage_scan source object is missing"
                        )
                    metadata = provider.stat(key)
                    expected_size = int(row["size_bytes"] or 0)
                    expected_etag = str(row.get("etag") or "").strip().strip('"')
                    actual_etag = str(metadata.etag or "").strip().strip('"')
                    if int(metadata.size_bytes) != expected_size:
                        raise RuntimeError(
                            "storage_scan source size changed after review"
                        )
                    if (
                        not expected_etag
                        or not actual_etag
                        or expected_etag != actual_etag
                    ):
                        raise RuntimeError(
                            "storage_scan source identity changed after review"
                        )
                    actual_sha = str(metadata.sha256 or "").strip().lower()
                    expected_sha = str(row.get("content_sha256") or "").strip().lower()
                    if actual_sha and actual_sha != expected_sha:
                        raise RuntimeError(
                            "storage_scan source hash changed after review"
                        )
            return publish_existing

        staging = RemoteMaterialStagingStore(
            context.artifacts.artifact_path(
                context.task.task_id,
                staging_ref,
            )
        )

        def publish(rows):
            rows = list(rows)
            if not rows:
                return
            mappings = staging.get_many(row["object_key"] for row in rows)
            with zipfile.ZipFile(archive_path, "r") as review:
                for row in rows:
                    if context.cancel_requested():
                        raise InterruptedError("material import cancelled before object publication")
                    key = str(row["object_key"])
                    mapping = mappings.get(key)
                    if mapping is None:
                        raise RuntimeError("confirmed material has no verified review payload mapping")
                    expected_row_sha = str(row["content_sha256"] or "").strip().lower()
                    expected_row_size = int(row["size_bytes"] or 0)
                    if (
                        str(mapping.get("sha256") or "").lower() != expected_row_sha
                        or int(mapping.get("size_bytes") or 0) != expected_row_size
                    ):
                        raise RuntimeError("verified review payload evidence changed before publication")
                    if provider.exists(key):
                        metadata = provider.stat(key)
                    else:
                        member = str(mapping.get("payload_member") or "")
                        try:
                            info = review.getinfo(member)
                        except KeyError as error:
                            raise RuntimeError("verified review payload member is missing") from error
                        if int(info.file_size) != expected_row_size:
                            raise RuntimeError("verified review ZIP member size changed")
                        with review.open(info, "r") as stream:
                            metadata = provider.upload(
                                key,
                                stream,
                                content_type=(
                                    mimetypes.guess_type(str(row.get("filename") or key))[0]
                                    or "application/octet-stream"
                                ),
                                metadata={
                                    "sha256": expected_row_sha,
                                    "purpose": "confirmed-agent-material-import",
                                },
                            )
                    if (
                        int(metadata.size_bytes) != expected_row_size
                        or str(metadata.sha256 or "").strip().lower() != expected_row_sha
                    ):
                        raise RuntimeError(
                            "published material object does not match verified review evidence"
                        )
        return publish

    def _index_confirmed(self, context, request):
        identity = {"task_id": context.task.task_id, "attempt": int(context.task.attempt)}
        windows: list[dict[str, Any]] = []
        confirmation = context.artifacts.read_json(
            context.task.task_id, "scan/confirmation.json", default=None,
        )
        if not isinstance(confirmation, dict) or confirmation.get("accepted") is not True:
            raise ValueError("material import confirmation is missing")
        if context.cancel_requested():
            return TaskStatus.CANCELLED, None
        store = ImportCandidateStore(
            context.artifacts.artifact_path(context.task.task_id, MANIFEST_REF)
        )
        load_legacy_candidates(context.artifacts, context.task.task_id, store)
        selected_count = max(0, int(confirmation.get("selected_count") or 0))
        # Legacy confirmations did not persist selected flags. They always meant
        # "all candidates" unless an explicit key list was present.
        has_persisted_selection = any(
            bool(row.get("selected"))
            for row in store.iter_status("IMPORTABLE", batch_size=BATCH_SIZE)
        )
        if selected_count and not has_persisted_selection:
            legacy_keys = confirmation.get("object_keys") or confirmation.get("selected_keys")
            if legacy_keys is not None:
                store.confirm(legacy_keys)
            elif isinstance(
                context.artifacts.read_json(
                    context.task.task_id, SCAN_RESULT_REF, default=None,
                ), dict,
            ):
                store.confirm(row["object_key"] for row in store.iter_status("IMPORTABLE"))

        if context.cancel_requested():
            return TaskStatus.CANCELLED, None
        store.assign_image_ids(context.task.task_id, batch_size=BATCH_SIZE)
        if context.cancel_requested():
            return TaskStatus.CANCELLED, None
        project_path = self.data_dir / "projects" / context.task.project_id
        materials = open_material_repository(project_path)
        annotations = open_annotation_repository(project_path)
        confirmed_label_mapping = {
            str(source): str(target).strip()
            for source, target in dict(confirmation.get('label_mapping') or {}).items()
            if str(source).strip() and str(target).strip()
        }
        imported_annotation_scope = sorted(set(confirmed_label_mapping.values()))
        label_ids = _confirmed_import_label_ids(
            project_path, imported_annotation_scope,
        )
        external_label_names = {
            str(item.get('class_id')): str(item.get('name') or '')
            for item in confirmation.get('external_classes') or []
            if isinstance(item, dict)
        }
        scan_result = context.artifacts.read_json(
            context.task.task_id, SCAN_RESULT_REF, default={},
        )
        source_format = str(
            (scan_result or {}).get('import_format')
            or request.get('import_format')
            or 'images'
        ).strip().lower()
        checkpoint = context.load_checkpoint()
        newly_imported = max(0, int(checkpoint.get("newly_imported", 0) or 0))
        index_duplicates = max(0, int(checkpoint.get("index_duplicates", 0) or 0))
        indexed_at_least = max(0, int(checkpoint.get("indexed_at_least", 0) or 0))
        progress_counts = store.indexing_counts()
        remote_publisher = self._remote_material_publisher(context, request)

        while True:
            if context.cancel_requested():
                return TaskStatus.CANCELLED, None
            batch = store.pending_index_batch(INDEX_BATCH_SIZE)
            if not batch:
                break
            batch_start = indexed_at_least + 1
            batch_end = min(selected_count, indexed_at_least + len(batch))
            context.heartbeat(
                progress=(50.0 if selected_count <= 0 else min(98.0, 50.0 + 49.0 * indexed_at_least / selected_count)),
                stage="mapping_labels",
                current_item=f"正在转换标签：{batch_start} - {batch_end} / {selected_count}",
            )
            by_reference = materials.get_by_storage_references(
                (row["storage_source_id"], row["object_key"]) for row in batch
            )
            if context.cancel_requested():
                return TaskStatus.CANCELLED, None
            existing_hashes = materials.find_existing_content_hashes(
                row["content_sha256"] for row in batch
            )
            if context.cancel_requested():
                return TaskStatus.CANCELLED, None
            resolved: list[dict[str, Any]] = []
            duplicate_rows: list[dict[str, Any]] = []
            accepted_hashes: set[str] = set()
            for row in batch:
                current = by_reference.get((row['storage_source_id'], row['object_key']))
                row['existing_material'] = current is not None
                if current is not None:
                    row['image_id'] = current['id']
                    resolved.append(row)
                    continue
                content_hash = str(row['content_sha256'])
                if content_hash in existing_hashes or content_hash in accepted_hashes:
                    duplicate_rows.append(row)
                    continue
                accepted_hashes.add(content_hash)
                resolved.append(row)
            if context.cancel_requested():
                return TaskStatus.CANCELLED, None
            if remote_publisher is not None:
                remote_publisher(resolved)
            if context.cancel_requested():
                return TaskStatus.CANCELLED, None
            store.bind_index_batch(resolved)
            by_id = {r['id']: r for r in materials.get_many(row['image_id'] for row in resolved)}
            imported_annotations = store.annotations_for_keys(row['object_key'] for row in resolved)
            skipped = store.skipped_boxes_for_keys(row['object_key'] for row in resolved)
            if context.cancel_requested():
                return TaskStatus.CANCELLED, None
            label_ids = _confirmed_import_label_ids(
                project_path, imported_annotation_scope,
            )
            records, annotation_rows = [], []
            for row in resolved:
                current = by_id.get(row['image_id'])
                if current and (current['storage_source_id'], current['object_key']) != (row['storage_source_id'], row['object_key']):
                    raise ValueError('stable image_id collision')
                record = dict(current) if current else self._material_record(row, context.task.project_id)
                for field in ('content_sha256', 'size_bytes', 'etag', 'width', 'height'):
                    record[field] = row[field]
                candidate = imported_annotations.get(row['object_key'])
                row['boxes_skipped'] = skipped.get(row['object_key'], 0)
                if candidate:
                    record['imported_split'] = candidate['split']
                    boxes = []
                    for box in candidate['boxes']:
                        code = confirmed_label_mapping.get(str(box['class_id']))
                        if code not in label_ids:
                            raise ValueError('confirmed platform label is no longer active; resolve the label before retrying')
                        width, height = float(row['width']), float(row['height'])
                        source_class_id = str(box['class_id'])
                        boxes.append({
                            'id': f"{row['image_id']}-{box['line_number']}",
                            'label': code,
                            'class_id': label_ids[code],
                            'x1': max(0.0, (box['cx']-box['w']/2)*width),
                            'y1': max(0.0, (box['cy']-box['h']/2)*height),
                            'x2': min(width, (box['cx']+box['w']/2)*width),
                            'y2': min(height, (box['cy']+box['h']/2)*height),
                            # Keep source taxonomy separate from canonical/project
                            # class ids. Training export will build its own
                            # contiguous 0..N-1 mapping from canonical labels.
                            'source': 'imported',
                            'source_task_id': context.task.task_id,
                            'import_batch_id': context.task.task_id,
                            'source_format': source_format,
                            'source_class_id': source_class_id,
                            'source_label_name': external_label_names.get(source_class_id, ''),
                            'canonical_label_id': code,
                            'canonical_project_class_id': label_ids[code],
                            'mapping_method': 'manual',
                            'confirmed_at': confirmation.get('confirmed_at'),
                        })
                    state = 'annotated' if boxes else ('confirmed_empty' if candidate['annotation_status'] == 'confirmed_empty' else 'unannotated')
                    # A structured annotation is exhaustive only for the source
                    # dataset classes that the user explicitly mapped. Never let
                    # AnnotationRepository widen an empty sidecar to every active
                    # project label, because that would create false negatives for
                    # unrelated classes in later multi-class training.
                    if state in {'annotated', 'confirmed_empty'} and not imported_annotation_scope:
                        raise ValueError(
                            'structured annotation has no confirmed platform label scope'
                        )
                    # A missing/invalid sidecar cannot erase an existing annotation.
                    if boxes or state == 'confirmed_empty' or not current:
                        annotation_rows.append({
                            'image_id': row['image_id'],
                            'boxes': boxes,
                            'annotation_state': state,
                            'annotation_scope': (
                                list(imported_annotation_scope)
                                if state in {'annotated', 'confirmed_empty'}
                                else []
                            ),
                        })
                        record.update(annotation_summary(boxes, state))
                        record['annotation_summary_at'] = confirmation['confirmed_at']
                        if state != 'unannotated':
                            record['processing_status'] = 'processed'
                        row.update(annotations_written=int(state != 'unannotated'),
                                   boxes_imported=len(boxes), negative_samples=int(state == 'confirmed_empty'))
                records.append(record)
            # Material identity remains first for replay compatibility, but the
            # durable pair is fenced so cancellation/label mutation cannot split it.
            if context.cancel_requested():
                return TaskStatus.CANCELLED, None
            context.heartbeat(
                progress=(50.0 if selected_count <= 0 else min(98.5, 50.0 + 49.0 * (indexed_at_least + len(batch) * 0.55) / selected_count)),
                stage="writing_annotations",
                current_item=f"正在写入标签与标注：{batch_start} - {batch_end} / {selected_count}",
            )
            if context.cancel_requested():
                return TaskStatus.CANCELLED, None
            with performance_window("zip.import_write", identity) as observed:
                if observed is not None:
                    windows.append(observed)
                with label_governance_fence(project_path):
                    commit_label_ids = _confirmed_import_label_ids(
                        project_path, imported_annotation_scope,
                    )
                    for annotation in annotation_rows:
                        for box in annotation.get("boxes") or []:
                            code = str(box.get("label") or "").strip()
                            class_id = commit_label_ids.get(code)
                            if class_id is None:
                                raise ValueError(
                                    "confirmed platform label is no longer active; "
                                    "resolve the label before retrying"
                                )
                            box["class_id"] = class_id
                            if "canonical_project_class_id" in box:
                                box["canonical_project_class_id"] = class_id
                    materials.upsert_many(records)
                    annotations.upsert_many(annotation_rows)
            if context.cancel_requested():
                return TaskStatus.CANCELLED, None
            store.record_annotation_outcomes(resolved)
            if context.cancel_requested():
                return TaskStatus.CANCELLED, None
            store.mark_indexed(batch)
            index_duplicates += len(duplicate_rows)
            for row in resolved:
                for counter in ('annotations_written', 'boxes_imported', 'boxes_skipped', 'negative_samples'):
                    progress_counts[counter] += row.get(counter, 0)
                progress_counts['existing_materials_updated' if row['existing_material'] else 'new_materials_indexed'] += 1
            newly_imported = progress_counts['new_materials_indexed']
            # Checkpoint a true lower bound. Counting only one pending page would
            # overstate progress when more than 500 candidates remain.
            indexed_at_least = min(selected_count, indexed_at_least + len(batch))
            checkpoint = {
                "stage": "indexing",
                "selected": selected_count,
                "indexed_at_least": indexed_at_least,
                "newly_imported": newly_imported,
                "index_duplicates": index_duplicates,
                "current_object": batch[-1]["object_key"],
                **progress_counts,
            }
            context.save_checkpoint(checkpoint)
            indexing_progress = (
                50.0
                if selected_count <= 0
                else min(99.0, 50.0 + 49.0 * indexed_at_least / selected_count)
            )
            context.heartbeat(
                progress=indexing_progress,
                stage="indexing",
                current_item=f"正在建立素材索引：已处理 {checkpoint['indexed_at_least']} / {selected_count}",
            )

        if store.pending_index_batch(1):
            raise RuntimeError("material import candidate reconciliation failed")
        selected, indexed, imported = self._reconcile_selected(store, materials)
        if selected != selected_count or indexed != selected_count:
            raise RuntimeError(
                "material import candidate counts do not reconcile with confirmation"
            )
        scan_result = context.artifacts.read_json(
            context.task.task_id, SCAN_RESULT_REF, default={},
        )
        counts = store.counts()
        final = {
            "task_id": context.task.task_id,
            "storage_source_id": request.get("storage_source_id"),
            "manifest_ref": MANIFEST_REF,
            "selected": selected,
            "indexed": indexed,
            "imported": imported,
            "index_duplicates": selected - imported,
            "candidates": sum(counts.values()),
            "importable_images": counts.get("IMPORTABLE", 0),
            "duplicates": counts.get("DUPLICATE", 0),
            "invalid_images": counts.get("INVALID", 0),
            "skipped_files": counts.get("SKIPPED", 0),
            "failed": counts.get("FAILED", 0),
            "scan_result_ref": SCAN_RESULT_REF if isinstance(scan_result, dict) else None,
            **store.indexing_counts(),
        }
        if selected_count > counts.get("IMPORTABLE", 0):
            raise RuntimeError("confirmed candidate count exceeds importable candidate count")
        context.artifacts.atomic_write_json(
            context.task.task_id, FINAL_RESULT_REF, final,
        )
        if windows:
            try:
                timing_payload = context.artifacts.read_json(
                    context.task.task_id, "import-timings.json", default={},
                )
                timing_payload = dict(timing_payload) if isinstance(timing_payload, dict) else {}
                timing_payload["schema_version"] = 3
                timing_payload["windows"] = [
                    *list(timing_payload.get("windows") or []), *windows,
                ]
                context.artifacts.atomic_write_json(
                    context.task.task_id, "import-timings.json", timing_payload,
                )
            except Exception:
                pass
        return TaskStatus.SUCCEEDED, FINAL_RESULT_REF

    def run(self, context):
        request = self._request(context)
        if str(request.get("mode") or "") == "v19_multipart_finalize":
            return self._v19_multipart_finalize(context, request)
        confirmation = context.artifacts.read_json(
            context.task.task_id, "scan/confirmation.json", default=None,
        )
        if isinstance(confirmation, dict) and confirmation.get("accepted") is True:
            return self._index_confirmed(context, request)
        if str(request.get("mode") or "") == "server_zip":
            return self._server_zip(context, request)
        return self._scan(context, request)

    def recover(self, context):
        request = self._request(context)
        if str(request.get("mode") or "") == "v19_multipart_finalize":
            return self._v19_multipart_finalize(context, request)
        confirmation = context.artifacts.read_json(
            context.task.task_id, "scan/confirmation.json", default=None,
        )
        if isinstance(confirmation, dict) and confirmation.get("accepted") is True:
            return self._index_confirmed(context, request)
        if str(request.get("mode") or "") == "server_zip":
            return self._server_zip(context, request)
        result = context.artifacts.read_json(
            context.task.task_id, SCAN_RESULT_REF, default=None,
        )
        manifest = context.artifacts.artifact_path(
            context.task.task_id, MANIFEST_REF,
        )
        if isinstance(result, dict) and manifest.is_file():
            return TaskStatus.AWAITING_CONFIRMATION, SCAN_RESULT_REF
        return self._scan(context, request)

    def _v19_multipart_finalize(self, context, request):
        """Execute only the confirmed pre-import phase for a Worker-owned v19 job.

        This is the same shared runtime called by the legacy Web entry. The
        Worker scope installs the durable TaskRuntime lease/attempt fence so a
        stopped/reclaimed process cannot publish scan progress or overwrite a
        newer execution. The original v19 job remains the API projection; this
        task only owns the MERGE/VERIFY/SCAN execution and does not start the
        formal import or write formal GT.
        """
        import re
        from platform_core import v19_import_runtime as runtime
        from platform_core.task_runtime.worker import ExecutionFencedError

        project_id = str(context.task.project_id)
        upload_id = str(request.get("upload_id") or "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,96}", project_id) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", upload_id):
            raise ValueError("v19 multipart finalize identity is invalid")
        if str(request.get("project_id") or "") != project_id or str(request.get("task_identity") or "") != str(context.task.task_id):
            raise ValueError("v19 multipart finalize task payload identity mismatch")
        projects_root = (self.data_dir / "projects").resolve()
        root = (projects_root / project_id).resolve()
        if root.parent != projects_root:
            raise ValueError("v19 multipart finalize project root is invalid")

        def assert_owned():
            context.assert_current_execution()

        try:
            with runtime.worker_finalize_scope(root, assert_owned):
                runtime.assert_worker_finalize_assignment(project_id, upload_id, str(context.task.task_id))
                finalize_timings = []
                runtime._v19_finalize_multipart_upload_impl(
                    project_id, upload_id, diagnostics=finalize_timings,
                )
                # Diagnostic-only evidence from the actual operation. It is
                # written only after the shared operation returned, before the
                # final ownership assertion. It is not authoritative job/task
                # state and never decides failure, cancel or result publication.
                if finalize_timings:
                    context.artifacts.atomic_write_json(
                        context.task.task_id, "finalize/timings.json",
                        {"schema_version": 1, "kind": "v19_multipart_finalize",
                         "task_id": str(context.task.task_id),
                         "attempt": int(context.task.attempt),
                         "windows": finalize_timings},
                    )
                assert_owned()
                job = runtime.v19_read_job(project_id, upload_id)
                status = str(job.get("status") or "").strip().lower()
                context.artifacts.atomic_write_json(
                    context.task.task_id, "finalize/result.json",
                    {
                        "mode": "v19_multipart_finalize",
                        "project_id": project_id,
                        "upload_id": upload_id,
                        "finalize_task_id": str(context.task.task_id),
                        "execution_owner": "worker",
                        "attempt": int(context.task.attempt),
                        "worker_id": context.task.worker_id,
                        "worker_pid": os.getpid(),
                        "job_status": status,
                        "scan_ready": status == "selecting",
                    },
                )
                if status in {"cancelled", "canceled"}:
                    return TaskStatus.CANCELLED, None
                if status in {"selecting", "running"}:
                    # A confirmed formal import runs in the original v19 job
                    # owner, not in this finalize Worker. Keep the task active
                    # (never publish premature SUCCEEDED while the job runs);
                    # the terminal sync publishes the real final outcome.
                    return TaskStatus.AWAITING_CONFIRMATION, "finalize/result.json"
                if status == "done":
                    return TaskStatus.SUCCEEDED, "finalize/result.json"
                if status == "failed":
                    raise RuntimeError(str(job.get("error") or job.get("message") or "ZIP 校验失败"))
                raise RuntimeError("ZIP finalize ended without a terminal or confirmable state")
        except ExecutionFencedError:
            # Never convert lease loss / stale generation into a v19 business
            # failure or let this Worker finish over the active replacement.
            raise


def commit_storage_import(
    data_dir: str | Path, project_id: str, artifacts: ArtifactStore,
    task_id: str, selected_keys: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Persist a bounded confirmation; indexing belongs to the durable worker.

    Kept as a compatibility entry point until all callers use the confirmation
    route directly. This function deliberately performs no material writes.
    """
    del data_dir, project_id
    result = artifacts.read_json(task_id, SCAN_RESULT_REF, default=None)
    if not isinstance(result, dict):
        raise ValueError("storage scan result does not exist")
    if result.get('import_format') == 'yolo':
        raise ValueError('YOLO imports require the label-mapping confirmation API')
    store = ImportCandidateStore(artifacts.artifact_path(task_id, MANIFEST_REF))
    load_legacy_candidates(artifacts, task_id, store)
    keys = selected_keys
    if keys is None:
        keys = (row["object_key"] for row in store.iter_status("IMPORTABLE"))
    selection = store.confirm(keys)
    confirmation = {
        "accepted": True,
        "selection_digest": selection.digest,
        "selected_count": selection.selected_count,
        "confirmed_at": selection.confirmed_at,
    }
    artifacts.atomic_write_json(task_id, "scan/confirmation.json", confirmation)
    return confirmation


def load_legacy_candidates(
    artifacts: ArtifactStore, task_id: str, store: ImportCandidateStore,
) -> int:
    """Migrate the bounded legacy JSON candidate list into the durable manifest."""
    result = artifacts.read_json(task_id, SCAN_RESULT_REF, default=None)
    if not isinstance(result, dict) or not isinstance(result.get("candidates"), list):
        return 0
    return store.upsert_many(
        {
            **candidate,
            "status": candidate.get("status") or "IMPORTABLE",
            "error": candidate.get("error") or "",
            "duplicate": bool(candidate.get("duplicate", False)),
        }
        for candidate in result["candidates"]
        if isinstance(candidate, dict)
    )


def worker_registration(data_dir: Path):
    return {
        "handlers": {TaskKind.MATERIAL_IMPORT: StorageImportHandler(data_dir)},
        "capabilities": {"storage.import"},
    }
