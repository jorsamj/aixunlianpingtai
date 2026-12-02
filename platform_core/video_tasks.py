from __future__ import annotations

import hashlib
import json
import math
import os
from datetime import datetime, timezone
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable

import cv2

from .annotations import annotation_summary, atomic_write_json
from .annotation_repository import AnnotationRepository
from .material_repository import MaterialRepository, material_annotation_lifecycle_fence
from .materials import initial_processing_status
from .negative_pool import open_negative_pool
from .labels import active_label_options, label_governance_fence
from .storage import StorageManager
from .task_runtime import TaskKind, TaskStatus
from .video_frame_stage import MANIFEST_REF, publish_manifest, read_page, record_ingestion

MAX_PREVIEW_FRAMES = 5000


class SamplingMode(str, Enum):
    INTERVAL_SECONDS = "interval_seconds"
    FPS = "fps"
    FIXED_COUNT = "fixed_count"


@dataclass(frozen=True)
class VideoSampleRequest:
    mode: SamplingMode
    interval_seconds: float | None = None
    extract_fps: float | None = None
    fixed_count: int | None = None
    max_frames: int | None = None

    def __post_init__(self) -> None:
        supplied = sum(
            value is not None
            for value in (self.interval_seconds, self.extract_fps, self.fixed_count)
        )
        if supplied != 1:
            raise ValueError("exactly one sampling value is required")
        selected = {
            SamplingMode.INTERVAL_SECONDS: self.interval_seconds,
            SamplingMode.FPS: self.extract_fps,
            SamplingMode.FIXED_COUNT: self.fixed_count,
        }[self.mode]
        if selected is None or not math.isfinite(float(selected)) or float(selected) <= 0:
            raise ValueError("sampling value must be positive")
        if self.max_frames is not None and int(self.max_frames) <= 0:
            raise ValueError("max_frames must be positive")


@dataclass(frozen=True)
class VideoProbe:
    total_frames: int
    fps: float
    duration_seconds: float
    width: int
    height: int
    backend: str


@dataclass(frozen=True)
class ExtractedFrame:
    path: str
    source_frame_index: int
    timestamp_seconds: float
    sha256: str
    size_bytes: int


@dataclass(frozen=True)
class VideoExtractionResult:
    source: str
    output_dir: str
    backend: str
    duration_seconds: float
    expected_frames: int
    extracted_frames: int
    frames: tuple[ExtractedFrame, ...]


def _safe_component(value: str, field: str) -> str:
    text = str(value)
    if not text or text in {".", ".."} or "/" in text or "\\" in text or ":" in text:
        raise ValueError(f"{field} must be one safe path component")
    return text


def plan_frame_indices(
    total_frames: int,
    source_fps: float,
    request: VideoSampleRequest,
) -> list[int]:
    total = max(0, int(total_frames))
    if total == 0:
        return []
    fps = float(source_fps)
    if not math.isfinite(fps) or fps <= 0:
        raise ValueError("source video fps must be positive")

    if request.mode is SamplingMode.FIXED_COUNT:
        count = min(total, int(request.fixed_count or 0))
        emitted_count = min(count, request.max_frames or count)
        if count == 1:
            indices = [0]
        elif count == total:
            indices = list(range(emitted_count))
        else:
            indices = [round(index * (total - 1) / (count - 1)) for index in range(emitted_count)]
    else:
        if request.mode is SamplingMode.INTERVAL_SECONDS:
            step = fps * float(request.interval_seconds or 0)
        else:
            step = fps / min(fps, float(request.extract_fps or 0))
        step = max(1.0, step)
        indices = []
        position = 0.0
        while round(position) < total:
            frame_index = min(total - 1, round(position))
            if not indices or indices[-1] != frame_index:
                indices.append(frame_index)
                if request.max_frames and len(indices) == request.max_frames:
                    break
            position += step

    if request.max_frames is not None:
        indices = indices[: int(request.max_frames)]
    return indices


def probe_video(source: str | Path, backend: str = "auto") -> VideoProbe:
    selected = "opencv" if backend == "auto" else str(backend).lower()
    if selected != "opencv":
        raise EnvironmentError(f"video backend is unavailable: {selected}")
    path = Path(source)
    if not path.is_file() or path.stat().st_size <= 0:
        raise ValueError("video file does not exist or is empty")
    capture = cv2.VideoCapture(str(path))
    try:
        if not capture.isOpened():
            raise ValueError("video cannot be opened")
        total_frames = int(round(capture.get(cv2.CAP_PROP_FRAME_COUNT)))
        fps = float(capture.get(cv2.CAP_PROP_FPS))
        width = int(round(capture.get(cv2.CAP_PROP_FRAME_WIDTH)))
        height = int(round(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)))
        if total_frames <= 0 or fps <= 0 or width <= 0 or height <= 0:
            raise ValueError("video metadata is invalid")
        return VideoProbe(
            total_frames=total_frames,
            fps=fps,
            duration_seconds=total_frames / fps,
            width=width,
            height=height,
            backend=selected,
        )
    finally:
        capture.release()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _frame_path(destination: Path, ordinal: int, source_frame_index: int) -> Path:
    return destination / f"frame_{int(ordinal):06d}_src_{int(source_frame_index):09d}.jpg"


def _validated_resume_prefix(
    destination: Path,
    indices: list[int],
    fps: float,
) -> list[ExtractedFrame]:
    """Return the contiguous, decodable prefix already published by an older execution.

    Each frame is published with ``os.replace``. A recovered Worker therefore only trusts
    complete deterministic frame files, verifies that they are still decodable, and drops
    any suffix after the first gap/corrupt file. This makes the artifact directory itself a
    durable checkpoint even if the process died after the JPEG replace but before the task
    checkpoint JSON was updated.
    """
    frames: list[ExtractedFrame] = []
    first_missing = len(indices)
    for offset, source_frame_index in enumerate(indices):
        ordinal = offset + 1
        path = _frame_path(destination, ordinal, source_frame_index)
        if not path.is_file() or path.stat().st_size <= 0:
            first_missing = offset
            break
        if cv2.imread(str(path), cv2.IMREAD_UNCHANGED) is None:
            first_missing = offset
            break
        frames.append(
            ExtractedFrame(
                path=str(path),
                source_frame_index=source_frame_index,
                timestamp_seconds=source_frame_index / fps,
                sha256=_sha256(path),
                size_bytes=path.stat().st_size,
            )
        )

    for offset in range(first_missing, len(indices)):
        source_frame_index = indices[offset]
        path = _frame_path(destination, offset + 1, source_frame_index)
        path.unlink(missing_ok=True)
        path.with_name(f".{path.name}.tmp.jpg").unlink(missing_ok=True)
    for temporary_path in destination.glob(".frame_*.tmp.jpg"):
        temporary_path.unlink(missing_ok=True)
    return frames


def _position_capture_for_resume(capture, source_frame_index: int) -> int:
    requested = max(0, int(source_frame_index))
    if requested == 0:
        return 0
    if capture.set(cv2.CAP_PROP_POS_FRAMES, float(requested)):
        reported = int(round(capture.get(cv2.CAP_PROP_POS_FRAMES)))
        if 0 <= reported <= requested:
            return reported
    capture.set(cv2.CAP_PROP_POS_FRAMES, 0.0)
    return 0


def extract_video(
    source: str | Path,
    output_dir: str | Path,
    request: VideoSampleRequest,
    *,
    backend: str = "auto",
    progress: Callable[[int, int, int], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
    resume_existing: bool = False,
) -> VideoExtractionResult:
    source_path = Path(source).resolve()
    probe = probe_video(source_path, backend=backend)
    indices = plan_frame_indices(probe.total_frames, probe.fps, request)
    if not indices:
        raise ValueError("video sampling produced no frames")
    destination = Path(output_dir).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    frames = (
        _validated_resume_prefix(destination, indices, probe.fps)
        if resume_existing
        else []
    )
    if frames and progress is not None:
        progress(len(frames), len(indices), frames[-1].source_frame_index)
    if len(frames) == len(indices):
        return VideoExtractionResult(
            source=str(source_path),
            output_dir=str(destination),
            backend=probe.backend,
            duration_seconds=probe.duration_seconds,
            expected_frames=len(indices),
            extracted_frames=len(frames),
            frames=tuple(frames),
        )

    remaining_indices = indices[len(frames):]
    targets = set(remaining_indices)
    ordinals = {
        source_frame_index: ordinal
        for ordinal, source_frame_index in enumerate(indices, start=1)
    }
    capture = cv2.VideoCapture(str(source_path))
    try:
        if not capture.isOpened():
            raise ValueError("video cannot be opened")
        frame_index = _position_capture_for_resume(capture, remaining_indices[0])
        while frame_index < probe.total_frames and len(frames) < len(indices):
            if cancelled is not None and cancelled():
                raise InterruptedError("video extraction cancelled")
            ok, frame = capture.read()
            if not ok:
                break
            if frame_index in targets:
                final_path = _frame_path(
                    destination,
                    ordinals[frame_index],
                    frame_index,
                )
                temporary_path = final_path.with_name(f".{final_path.name}.tmp.jpg")
                if not cv2.imwrite(str(temporary_path), frame):
                    raise OSError(f"failed to write extracted frame {frame_index}")
                os.replace(temporary_path, final_path)
                frames.append(
                    ExtractedFrame(
                        path=str(final_path),
                        source_frame_index=frame_index,
                        timestamp_seconds=frame_index / probe.fps,
                        sha256=_sha256(final_path),
                        size_bytes=final_path.stat().st_size,
                    )
                )
                targets.remove(frame_index)
                if progress is not None:
                    progress(len(frames), len(indices), frame_index)
            frame_index += 1
    finally:
        capture.release()

    if len(frames) != len(indices):
        raise ValueError(
            f"video ended before planned frames were extracted: {len(frames)}/{len(indices)}"
        )
    return VideoExtractionResult(
        source=str(source_path),
        output_dir=str(destination),
        backend=probe.backend,
        duration_seconds=probe.duration_seconds,
        expected_frames=len(indices),
        extracted_frames=len(frames),
        frames=tuple(frames),
    )


class VideoFrameHandler:
    def __init__(self, data_dir: str | Path):
        self.data_dir = Path(data_dir).resolve()

    def _project_dir(self, project_id: str) -> Path:
        return self.data_dir / "projects" / _safe_component(project_id, "project id")

    @staticmethod
    def _request(payload: dict) -> VideoSampleRequest:
        max_frames = payload.get("max_frames")
        if payload.get("ingestion_mode") == "preview":
            max_frames = min(max_frames or MAX_PREVIEW_FRAMES, MAX_PREVIEW_FRAMES)
        return VideoSampleRequest(
            mode=SamplingMode(str(payload["mode"])),
            interval_seconds=payload.get("interval_seconds"),
            extract_fps=payload.get("extract_fps"),
            fixed_count=payload.get("fixed_count"),
            max_frames=max_frames,
        )

    @staticmethod
    def _material_id(task_id: str, source_frame_index: int) -> str:
        return hashlib.sha256(
            f"{task_id}:{int(source_frame_index)}".encode("utf-8")
        ).hexdigest()[:16]

    @staticmethod
    def _material_record(project_id, source_task_id, payload, frame, image_id, metadata, created_at):
        original_stem = Path(str(payload.get("original_name") or "video")).stem
        stored_name = f"{image_id}.jpg"
        return {
            "id": image_id, "filename": f"{original_stem}_frame_{frame.source_frame_index:09d}.jpg",
            "stored_name": stored_name, "url": f"/api/v61/projects/{project_id}/materials/{image_id}/content",
            "storage_source_id": "default_local", "storage_type": "local", "object_key": f"uploads/{stored_name}",
            "width": 0, "height": 0, "source_type": "video_frame", "source_ref": source_task_id,
            "video_task_id": source_task_id, "frame_index": frame.source_frame_index,
            "frame_time_seconds": round(frame.timestamp_seconds, 6), "content_sha256": frame.sha256,
            "dataset_id": str(payload.get("dataset_id") or "default"), "split": str(payload.get("split") or "unassigned"),
            "processing_status": initial_processing_status(False), "size_bytes": metadata.size_bytes, "etag": metadata.etag,
            "created_at": created_at, **annotation_summary([]),
        }

    def _confirmed_frame(self, context, source_task, source_payload, payload, frame, repository, annotations, manager):
        image_id = self._material_id(source_task.task_id, frame.source_frame_index)
        object_key = f'uploads/{image_id}.jpg'
        project_dir = self._project_dir(context.task.project_id)
        purpose = payload['purpose']
        with label_governance_fence(project_dir), material_annotation_lifecycle_fence(project_dir):
            context.assert_current_execution()
            if context.cancel_requested():
                raise InterruptedError('video frame ingestion cancelled')
            dataset = str(source_payload.get('dataset_id') or 'default')
            if repository.list_dataset_delete_claims(dataset) or repository.has_retired_storage_identity(image_id, 'default_local', object_key):
                raise ValueError('DATASET_OR_FRAME_RETIRED')
            datasets_file = project_dir / 'datasets.json'
            if datasets_file.is_file():
                datasets = json.loads(datasets_file.read_text(encoding='utf-8'))
                if not any(row.get('id') == dataset for row in datasets):
                    raise ValueError('DATASET_UNAVAILABLE')
            elif dataset != 'default':
                raise ValueError('DATASET_UNAVAILABLE')
            if purpose == 'positive':
                project = json.loads((project_dir / 'meta.json').read_text(encoding='utf-8'))
                label_meta = project.get('label_meta') or []
                labels = [{**(label_meta[index] if index < len(label_meta) and isinstance(label_meta[index], dict) else {}), 'code': code}
                          for index, code in enumerate(project.get('labels') or [])]
                if not set(payload['label_codes']) <= {row['code'] for row in active_label_options(labels)}:
                    raise ValueError('POSITIVE_LABEL_UNAVAILABLE')
            elif purpose == 'negative':
                if source_payload.get('split') == 'test':
                    raise ValueError('TEST_FRAME_CANNOT_JOIN_NEGATIVE_POOL')
                categories = {row['id'] for row in open_negative_pool(repository).categories() if row['enabled']}
                if not set(payload['category_ids']) <= categories:
                    raise ValueError('NEGATIVE_CATEGORY_UNAVAILABLE')
            existing = repository.get(image_id)
            if existing:
                if (existing.get('video_ingestion_id') != context.task.task_id or existing.get('content_sha256') != frame.sha256):
                    raise ValueError('MATERIAL_IDENTITY_CONFLICT')
                target = manager.materialize(existing).path
                if _sha256(target) != frame.sha256:
                    raise ValueError('MATERIAL_FILE_CHANGED')
            else:
                path = Path(frame.path)
                if path.is_symlink() or path.stat().st_size != frame.size_bytes or _sha256(path) != frame.sha256:
                    raise ValueError('STAGED_CONTENT_CHANGED')
                decoded = cv2.imread(str(path))
                if decoded is None:
                    raise ValueError('STAGED_IMAGE_INVALID')
                height, width = decoded.shape[:2]
                metadata = manager.upload_object('default_local', object_key, path, content_type='image/jpeg')
                context.assert_current_execution()
                if metadata.sha256 != frame.sha256:
                    raise ValueError('MATERIAL_FILE_CHANGED')
                record = self._material_record(context.task.project_id, source_task.task_id, source_payload,
                                               frame, image_id, metadata, source_task.created_at)
                record.update(width=width, height=height, import_batch_id=source_task.task_id,
                              source_task_id=source_task.task_id, video_ingestion_id=context.task.task_id,
                              source_video_sha256=source_payload.get('input_sha256'), upload_sample_type=purpose)
                if annotations.get(image_id)['version'] == 0:
                    annotations.upsert(image_id, [], 'unannotated')
                repository.upsert_many([record])
            if purpose == 'positive':
                open_negative_pool(repository).set_positive_upload_intent([image_id], payload['label_codes'])
            elif purpose == 'negative':
                open_negative_pool(repository).members([image_id], category_ids=payload['category_ids'], require_empty_gt=True)
        return image_id

    def _run_ingestion(self, context, payload):
        source_task = context.repository.get(payload['video_task_id'])
        if (source_task is None or source_task.project_id != context.task.project_id
                or source_task.kind is not TaskKind.VIDEO_FRAMES or source_task.status is not TaskStatus.SUCCEEDED):
            raise ValueError('video source task is unavailable')
        source_payload = context.artifacts.read_json(source_task.task_id, source_task.payload_ref, default={})
        source_result = context.artifacts.read_json(source_task.task_id, source_task.result_ref, default={})
        revision = payload['manifest_revision']
        if source_result.get('ingestion_mode') != 'preview' or source_result.get('manifest_revision') != revision:
            raise ValueError('frozen frame manifest is unavailable')
        manifest = context.artifacts.artifact_path(source_task.task_id, MANIFEST_REF)
        rows, _ = read_page(manifest, revision, offset=0, limit=MAX_PREVIEW_FRAMES)
        selected = set(payload['frame_indices'])
        staged = [row for row in rows if row['frame_index'] in selected]
        if len(staged) != len(selected) or not selected:
            raise ValueError('frozen frame selection does not match the manifest')
        repository = MaterialRepository(self._project_dir(source_task.project_id))
        annotations = AnnotationRepository(self._project_dir(source_task.project_id))
        manager = StorageManager(data_dir=self.data_dir, project_id=source_task.project_id, materials=repository)
        imported = failed = 0
        for number, row in enumerate(staged, 1):
            if context.cancel_requested():
                raise InterruptedError('video frame ingestion cancelled')
            index = row['frame_index']
            if row.get('status') == 'IMPORTED':
                imported += 1
                continue
            frame = ExtractedFrame(str(context.artifacts.artifact_path(source_task.task_id, f"frames/{row['name']}")),
                                   index, row['frame_time_seconds'], row['sha256'], row['size_bytes'])
            try:
                image_id = self._confirmed_frame(context, source_task, source_payload, payload, frame, repository, annotations, manager)
            except (OSError, ValueError) as error:
                if isinstance(error, InterruptedError):
                    raise
                context.assert_current_execution()
                record_ingestion(manifest, revision, index, 'FAILED', '', str(error)[:160] if isinstance(error, ValueError) else 'STAGED_CONTENT_UNAVAILABLE')
                failed += 1
            else:
                context.assert_current_execution()
                record_ingestion(manifest, revision, index, 'IMPORTED', image_id)
                imported += 1
            context.heartbeat(progress=round(100 * number / len(staged), 2), stage='ingesting_video_frames', current_item=str(index))
        context.artifacts.atomic_write_json(context.task.task_id, 'result.json', {
            'source_video_task_id': source_task.task_id, 'ingested_frames': imported, 'failed_frames': failed,
            'excluded_frames': len(rows) - len(selected),
        })
        if not imported:
            return TaskStatus.FAILED, 'result.json', 'VIDEO_FRAME_INGESTION_FAILED'
        return (TaskStatus.PARTIAL_SUCCESS if failed else TaskStatus.SUCCEEDED), 'result.json'

    def _already_committed(self, context) -> str | None:
        result = context.artifacts.read_json(
            context.task.task_id,
            "result.json",
            default=None,
        )
        if not isinstance(result, dict):
            return None
        if result.get("ingestion_mode") == "preview":
            manifest = context.artifacts.artifact_path(context.task.task_id, MANIFEST_REF)
            try:
                _, total = read_page(manifest, result["manifest_revision"], offset=0, limit=1)
            except (ValueError, OSError, KeyError):
                return None
            return "result.json" if total == result.get("extracted_frames") else None
        project_dir = self._project_dir(context.task.project_id)
        materials_repository = MaterialRepository(project_dir)
        manager = StorageManager(
            data_dir=self.data_dir,
            project_id=context.task.project_id,
            materials=materials_repository,
        )
        materials = result.get("materials") or []
        if not materials:
            return None
        # Idempotency only needs the identities named by the durable result, not
        # the whole project catalog.  get_many() is bounded by that list (in the
        # same 500-id batches the other material readers use) and keeps the same
        # row payload contract for the lookups below.
        result_ids = [str(item.get("image_id") or "") for item in materials]
        existing = [image_id for image_id in result_ids if image_id]
        by_id = {}
        for offset in range(0, len(existing), 500):
            for row in materials_repository.get_many(existing[offset:offset + 500]):
                by_id[str(row.get("id"))] = row
        for item in materials:
            image_id = str(item.get("image_id") or "")
            if image_id not in by_id:
                return None
            path = manager.materialize(by_id[image_id]).path
            if not path.is_file() or _sha256(path) != item.get("sha256"):
                return None
        return "result.json"

    def run(self, context):
        payload = context.artifacts.read_json(
            context.task.task_id,
            context.task.payload_ref,
            default={},
        )
        if payload.get('operation') == 'ingest_staged_frames':
            return self._run_ingestion(context, payload)
        source_ref = str(payload.get("source_ref") or "")
        source = context.artifacts.artifact_path(context.task.task_id, source_ref)
        frames_dir = context.artifacts.artifact_path(context.task.task_id, "frames")

        def ensure_active() -> None:
            if context.cancel_requested():
                raise InterruptedError("video frame task cancelled")

        def report_progress(done: int, total: int, current: int) -> None:
            context.heartbeat(
                progress=round(done / max(1, total) * 90, 2),
                stage="extracting",
                current_item=str(current),
            )
            context.save_checkpoint(
                {
                    "schema_version": 1,
                    "stage": "extracting",
                    "extracted_frames": int(done),
                    "expected_frames": int(total),
                    "current_source_frame": int(current),
                    "output_ref": "frames",
                }
            )

        extraction = extract_video(
            source,
            frames_dir,
            self._request(payload),
            backend=str(payload.get("backend") or "auto"),
            progress=report_progress,
            cancelled=context.cancel_requested,
            resume_existing=True,
        )
        ensure_active()
        context.save_checkpoint(
            {
                "schema_version": 1,
                "stage": "extracted",
                "extracted_frames": extraction.extracted_frames,
                "expected_frames": extraction.expected_frames,
                "output_ref": "frames",
            }
        )
        if payload.get("ingestion_mode") == "preview":
            path = context.artifacts.artifact_path(context.task.task_id, MANIFEST_REF)
            revision = publish_manifest(path, extraction.frames, check_execution=context.assert_current_execution)
            ensure_active()
            context.artifacts.atomic_write_json(context.task.task_id, "result.json", {
                "schema_version": 2, "ingestion_mode": "preview", "ingestion_state": "PENDING_CONFIRMATION",
                "backend": extraction.backend, "duration_seconds": extraction.duration_seconds,
                "expected_frames": extraction.expected_frames, "extracted_frames": extraction.extracted_frames,
                "manifest_ref": MANIFEST_REF, "manifest_revision": revision,
            })
            return TaskStatus.SUCCEEDED, "result.json"
        project_dir = self._project_dir(context.task.project_id)
        annotations = project_dir / "annotations"
        annotations.mkdir(parents=True, exist_ok=True)
        annotation_repository = AnnotationRepository(project_dir)
        materials_repository = MaterialRepository(project_dir)
        manager = StorageManager(
            data_dir=self.data_dir,
            project_id=context.task.project_id,
            materials=materials_repository,
        )
        records = []
        result_materials = []
        created_at = context.task.created_at or datetime.now(timezone.utc).isoformat()
        total_frames = max(1, extraction.extracted_frames)
        for extracted in extraction.frames:
            ensure_active()
            image_id = self._material_id(
                context.task.task_id,
                extracted.source_frame_index,
            )
            stored_name = f"{image_id}.jpg"
            object_key = f"uploads/{stored_name}"
            metadata = manager.upload_object(
                "default_local",
                object_key,
                Path(extracted.path),
                content_type="image/jpeg",
            )
            # Uploads can be slow remote side effects. Re-check ownership and
            # cancellation immediately after each one before publishing any
            # annotation/material truth for that object.
            ensure_active()
            if metadata.sha256 != extracted.sha256:
                raise OSError("stored frame checksum mismatch")
            annotation_path = annotations / f"{image_id}.json"
            if not annotation_path.exists() and annotation_repository.get(image_id)["version"] == 0:
                ensure_active()
                annotation_repository.upsert(image_id, [], "unannotated")
                ensure_active()
            records.append(self._material_record(context.task.project_id, context.task.task_id,
                                                payload, extracted, image_id, metadata, created_at))
            result_materials.append(
                {
                    "image_id": image_id,
                    "stored_name": stored_name,
                    "sha256": extracted.sha256,
                    "source_frame_index": extracted.source_frame_index,
                }
            )
            ensure_active()
            context.heartbeat(
                progress=round(90 + len(records) / total_frames * 7, 2),
                stage="publishing_frames",
                current_item=str(extracted.source_frame_index),
            )
        ensure_active()
        if records:
            first_image = cv2.imread(str(Path(extraction.frames[0].path)))
            if first_image is None:
                raise OSError("extracted frame cannot be decoded after copy")
            height, width = first_image.shape[:2]
            for record in records:
                record["width"] = int(width)
                record["height"] = int(height)
        ensure_active()
        materials_repository.upsert_many(records)
        ensure_active()
        context.heartbeat(
            progress=98,
            stage="committing",
            current_item=str(len(records)),
        )
        result = {
            "schema_version": 1,
            "backend": extraction.backend,
            "duration_seconds": extraction.duration_seconds,
            "expected_frames": extraction.expected_frames,
            "extracted_frames": extraction.extracted_frames,
            "output_ref": "frames",
            "materials": result_materials,
        }
        ensure_active()
        context.artifacts.atomic_write_json(context.task.task_id, "result.json", result)
        context.save_checkpoint(
            {
                "schema_version": 1,
                "stage": "committed",
                "extracted_frames": extraction.extracted_frames,
                "expected_frames": extraction.expected_frames,
                "result_ref": "result.json",
            }
        )
        return TaskStatus.SUCCEEDED, "result.json"

    def recover(self, context):
        committed = self._already_committed(context)
        if committed is not None:
            return TaskStatus.SUCCEEDED, committed
        return self.run(context)


def worker_registration(data_dir: Path):
    return {
        "handlers": {TaskKind.VIDEO_FRAMES: VideoFrameHandler(data_dir)},
        "capabilities": {"opencv"},
    }
