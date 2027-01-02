"""Domain orchestration over the existing persistence, worker and receipt owners."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional
from fastapi import HTTPException

import hashlib
from io import BytesIO
import json
import os
import re
import sqlite3
import tempfile
import uuid
from pathlib import Path
from fastapi import File, Form, UploadFile
from fastapi.responses import JSONResponse, Response
from PIL import Image
from filelock import FileLock, Timeout
from starlette.concurrency import run_in_threadpool
from platform_core.task_runtime import TaskKind, TaskRecord, TaskStatus, WorkerInstanceService
from platform_core.task_runtime.repository import TERMINAL_STATUSES
from platform_core.video_tasks import MAX_PREVIEW_FRAMES, SamplingMode, VideoSampleRequest
from platform_core.video_frame_stage import MANIFEST_REF, import_task_id, read_frame, read_page
from platform_core.negative_pool import open_negative_pool
from platform_core.labels import active_label_options
from .video_task_contracts import VideoFrameIngestion

@dataclass(frozen=True)
class VideoTasksDependencies:
    VIDEO_EXTS_V33: Callable[..., Any]
    _public_task: Callable[..., Any]
    _require_shared_task: Callable[..., Any]
    ensure_project_dirs: Callable[..., Any]
    get_project: Callable[..., Any]
    material_store: Callable[..., Any]
    project_label_items: Callable[..., Any]
    safe_filename: Callable[..., Any]
    shared_task_artifacts: Callable[..., Any]
    shared_task_repository: Callable[..., Any]


class VideoTasksService:
    def __init__(self, dependencies: VideoTasksDependencies):
        self.dependencies = dependencies

    def v33_list_video_tasks(self, project_id: str, limit: int = 50, cursor: Optional[str] = None):
        self.dependencies.get_project(project_id)
        repository = self.dependencies.shared_task_repository()
        page = repository.list(
            project_id=project_id,
            kinds={TaskKind.VIDEO_FRAMES},
            limit=max(1, min(100, int(limit))),
            cursor=cursor,
        )
        worker_runtime = WorkerInstanceService(repository).list_runtime()
        queued_candidates = repository.queued_candidates()
        return {
            "items": [
                self._public_video_task(
                    task,
                    worker_runtime=worker_runtime,
                    queued_candidates=queued_candidates,
                )
                for task in page.items
            ],
            "next_cursor": page.next_cursor,
        }

    def v33_get_video_task(self, project_id: str, task_id: str):
        self.dependencies.get_project(project_id)
        task = self.dependencies._require_shared_task(project_id, task_id, TaskKind.VIDEO_FRAMES)
        return self._public_video_task(task)

    def v33_stop_video_task(self, project_id: str, task_id: str):
        self.dependencies.get_project(project_id)
        self.dependencies._require_shared_task(project_id, task_id, TaskKind.VIDEO_FRAMES)
        return self.dependencies._public_task(self.dependencies.shared_task_repository().request_cancel(task_id))

    def _staged_video(self, project_id: str, task_id: str):
        self.dependencies.get_project(project_id)
        task = self.dependencies._require_shared_task(project_id, task_id, TaskKind.VIDEO_FRAMES)
        artifacts = self.dependencies.shared_task_artifacts()
        result = artifacts.read_json(task_id, task.result_ref, default={}) if task.result_ref else {}
        if (task.status is not TaskStatus.SUCCEEDED or result.get('ingestion_mode') != 'preview'
                or result.get('manifest_ref') != MANIFEST_REF):
            raise HTTPException(409, detail='当前切帧任务没有可预览的暂存结果')
        return task, artifacts, result, artifacts.artifact_path(task_id, MANIFEST_REF)

    def v33_list_staged_frames(self, project_id: str, task_id: str, offset: int, limit: int):
        _, artifacts, result, manifest = self._staged_video(project_id, task_id)
        revision = result['manifest_revision']
        try:
            rows, total = read_page(manifest, revision, offset=offset, limit=limit)
        except (OSError, ValueError, sqlite3.DatabaseError) as error:
            raise HTTPException(409, detail='暂存帧清单不可用或已变化') from error
        operation_id = import_task_id(project_id, task_id)
        operation = self.dependencies.shared_task_repository().get(operation_id)
        frozen = artifacts.read_json(operation_id, operation.payload_ref, default={}) if operation else {}
        selected = set(frozen['frame_indices']) if frozen.get('manifest_revision') == revision else None
        return {"revision": revision, "total": total, "ingestion": self._public_video_task(operation) if operation else None, "items": [
            {"frame_index": row["frame_index"], "frame_time_seconds": row["frame_time_seconds"],
             "size_bytes": row["size_bytes"], "state": (row.get('status') or ('EXCLUDED' if selected is not None and row['frame_index'] not in selected else 'PENDING_CONFIRMATION')),
             "material_id": row.get('material_id'), "error": row.get('error')} for row in rows
        ], "next_offset": offset + len(rows) if offset + len(rows) < total else None}

    def v33_confirm_frames(self, project_id: str, task_id: str, request: VideoFrameIngestion, actor: str):
        task, artifacts, result, manifest = self._staged_video(project_id, task_id)
        revision = result['manifest_revision']
        if request.manifest_revision != revision:
            raise HTTPException(409, detail='暂存帧清单已变化，请重新打开结果')
        operation_id = import_task_id(project_id, task_id)
        repository = self.dependencies.shared_task_repository()
        receipt_identity = request.model_dump()
        for field in ('frame_indices','excluded_frame_indices'):
            receipt_identity['selection'][field] = sorted(set(receipt_identity['selection'][field]))
        for field in ('label_codes', 'category_ids'):
            receipt_identity[field] = sorted(set(receipt_identity[field]))
        lock_path = artifacts.artifact_path(task_id, 'ingestion-admission.lock')
        try:
            with FileLock(str(lock_path), timeout=0):
                existing = repository.get(operation_id)
                if existing:
                    frozen = artifacts.read_json(operation_id, existing.payload_ref, default={})
                    if frozen.get('actor') != actor or frozen.get('intent') != receipt_identity:
                        raise HTTPException(409, detail='此视频的入库范围及用途已冻结')
                    return self._public_video_task(existing)
                rows, total = read_page(manifest, revision, offset=0, limit=MAX_PREVIEW_FRAMES)
                if total != len(rows):
                    raise HTTPException(409, detail='无法完整解析暂存选择范围')
                available = {row['frame_index'] for row in rows}
                included = set(request.selection.frame_indices)
                excluded = set(request.selection.excluded_frame_indices)
                if request.selection.mode == 'explicit' and not excluded and included and included <= available:
                    selected = included
                elif request.selection.mode == 'filtered' and not included and excluded <= available:
                    selected = available - excluded
                else:
                    raise HTTPException(422, detail='选择包含无效帧或同时使用了两种选择方式')
                if not selected:
                    raise HTTPException(422, detail='至少选择一张暂存帧')
                self._validate_ingestion_purpose(project_id, request)
                source = artifacts.read_json(task_id, task.payload_ref, default={})
                if request.purpose == 'negative' and source.get('split') == 'test':
                    raise HTTPException(422, detail='试验集暂存帧不能直接进入负样本池')
                artifacts.atomic_write_json(operation_id, 'payload.json', {
                    'operation': 'ingest_staged_frames', 'video_task_id': task_id, 'manifest_revision': revision,
                    'original_name': source.get('original_name'), 'dataset_id': source.get('dataset_id'),
                    'split': source.get('split'), 'actor': actor, 'intent': receipt_identity,
                    'frame_indices': sorted(selected), 'purpose': request.purpose,
                    'label_codes': receipt_identity['label_codes'], 'category_ids': receipt_identity['category_ids'],
                })
                operation = repository.create(TaskRecord.new(operation_id, project_id, TaskKind.VIDEO_FRAMES,
                    'payload.json', 'cpu:video', required_capabilities=('opencv',)), artifacts=artifacts)
                return self._public_video_task(operation)
        except Timeout:
            raise HTTPException(409, detail='入库请求正在受理，请查询原视频任务状态') from None
        except (ValueError, OSError, sqlite3.DatabaseError) as error:
            raise HTTPException(409, detail='暂存帧清单不可用或已变化') from error

    def _validate_ingestion_purpose(self, project_id, request):
        labels, categories = set(request.label_codes), set(request.category_ids)
        if request.purpose == 'positive' and labels and not categories and not request.affirmative_negative:
            current = self.dependencies.project_label_items(self.dependencies.get_project(project_id))
            active = {row['code'] for row in active_label_options(current)}
            if labels <= active:
                return
        elif request.purpose == 'negative' and categories and not labels and request.affirmative_negative:
            active = {row['id'] for row in open_negative_pool(self.dependencies.material_store(project_id)).categories() if row['enabled']}
            if categories <= active:
                return
        elif request.purpose == 'unclassified' and not labels and not categories and not request.affirmative_negative:
            return
        raise HTTPException(422, detail='样本用途、标签或负样本类别尚未有效确认')

    def v33_retry_frame_ingestion(self, project_id: str, task_id: str, actor: str):
        self._staged_video(project_id, task_id)
        operation_id = import_task_id(project_id, task_id)
        repository = self.dependencies.shared_task_repository()
        operation = repository.get(operation_id)
        artifacts = self.dependencies.shared_task_artifacts()
        frozen = artifacts.read_json(operation_id, operation.payload_ref, default={}) if operation else {}
        if not operation or frozen.get('actor') != actor:
            raise HTTPException(404, detail='没有可恢复的原入库任务')
        if operation.status in {TaskStatus.FAILED, TaskStatus.PARTIAL_SUCCESS, TaskStatus.CANCELLED}:
            operation = repository.retry(operation_id)
        return self._public_video_task(operation)

    def v33_staged_frame_content(self, project_id: str, task_id: str, frame_index: int, download: bool, thumbnail: bool):
        _, artifacts, result, manifest = self._staged_video(project_id, task_id)
        try:
            row = read_frame(manifest, result['manifest_revision'], frame_index)
            if row is None:
                raise HTTPException(404, detail='暂存帧不存在')
            if row['size_bytes'] > 32 * 1024 * 1024:
                raise HTTPException(413, detail='暂存帧超出单文件预览及下载限制')
            path = artifacts.artifact_path(task_id, f"frames/{row['name']}")
            if path.is_symlink() or path.stat().st_size != row['size_bytes']:
                raise ValueError('frame identity changed')
            with path.open('rb') as source:
                content = source.read(row['size_bytes'] + 1)
            if hashlib.sha256(content).hexdigest() != row['sha256']:
                raise ValueError('frame content changed')
            if thumbnail and not download:
                resized = BytesIO()
                with Image.open(BytesIO(content)) as image:
                    image.thumbnail((320, 320))
                    image.save(resized, format='JPEG')
                content = resized.getvalue()
        except (OSError, ValueError, sqlite3.DatabaseError) as error:
            raise HTTPException(409, detail='暂存帧文件缺失或摘要已变化') from error
        headers = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
        if download:
            headers["Content-Disposition"] = f'attachment; filename="frame_{frame_index:09d}.jpg"'
        return Response(content, media_type='image/jpeg', headers=headers)

    @staticmethod
    def _creation_task_id(project_id: str, actor_id: str, request_id: str) -> str:
        if not actor_id or not re.fullmatch(r"[A-Za-z0-9_-]{12,80}", request_id):
            raise HTTPException(422, detail="切帧创建请求 ID 不合法")
        scope = json.dumps([project_id, actor_id, request_id], ensure_ascii=False, separators=(",", ":"))
        return "video_" + hashlib.sha256(scope.encode()).hexdigest()

    def v33_find_video_task(self, project_id: str, actor_id: str, request_id: str, recovery: bool = False):
        task_id = self._creation_task_id(project_id, actor_id, request_id)
        if not recovery:
            return {"request_id": request_id, "task": self.v33_get_video_task(project_id, task_id)}
        self.dependencies.get_project(project_id)
        artifacts = self.dependencies.shared_task_artifacts()
        repository = self.dependencies.shared_task_repository()
        result = {"request_id": request_id}
        lock_path = artifacts.artifact_path(task_id, "create.lock")

        def registered():
            task = repository.get(task_id)
            if task is not None:
                if task.project_id != project_id or task.kind is not TaskKind.VIDEO_FRAMES:
                    raise HTTPException(409, detail="原切帧请求身份不一致")
                state = "TERMINAL" if task.status in TERMINAL_STATUSES else "ACCEPTED"
                return {**result, "state": state, "task": self._public_video_task(task)}
            deleted = repository.deleted_task_identity(task_id)
            if deleted is not None:
                if deleted["project_id"] != project_id or deleted["kind"] != TaskKind.VIDEO_FRAMES.value:
                    raise HTTPException(409, detail="原切帧请求身份不一致")
                return {**result, "state": "RETIRED"}

        if not lock_path.parent.exists():
            return registered() or {**result, "state": "UNREGISTERED"}
        try:
            with FileLock(str(lock_path), timeout=0):
                outcome = registered()
                if outcome is not None:
                    return outcome
                payload = artifacts.read_json(task_id, "payload.json")
                if payload is not None:
                    return {**result, "state": "STAGED"}
                if self._legacy_published_video(artifacts, task_id):
                    return {**result, "state": "UNVERIFIED_INPUT"}
                return {**result, "state": "UNREGISTERED"}
        except Timeout:
            return registered() or {**result, "state": "IN_FLIGHT"}
        except FileNotFoundError:
            # Retention may have removed the directory while the read acquired the lock.
            outcome = registered()
            if outcome is not None and outcome["state"] == "RETIRED":
                return outcome
            raise

    @staticmethod
    def _legacy_published_video(artifacts, task_id: str) -> bool:
        return any(path.is_file() and path.suffix != ".upload"
                   for path in artifacts.artifact_path(task_id, "inputs").glob("*"))

    @staticmethod
    def _published_video_matches(video_path: Path, expected_sha: str, expected_size: int) -> bool:
        if video_path.stat().st_size != expected_size:
            return False
        digest = hashlib.sha256()
        with video_path.open("rb") as source:
            while chunk := source.read(1024 * 1024):
                digest.update(chunk)
        return digest.hexdigest() == expected_sha

    async def v33_create_video_task(self,
        project_id: str,
        video: UploadFile = File(...),
        dataset_id: str = Form("default"),
        split: str = Form("unassigned"),
        mode: str = Form("interval_seconds"),
        interval_seconds: Optional[float] = Form(None),
        extract_fps: Optional[float] = Form(None),
        fixed_count: Optional[int] = Form(None),
        max_frames: Optional[int] = Form(None),
        backend: str = Form("auto"),
        priority: int = Form(50),
        *,
        request_id: str = "",
        actor_id: str = "",
        ingestion_mode: str = "",
    ):
        self.dependencies.get_project(project_id)
        self.dependencies.ensure_project_dirs(project_id)
        filename = self.dependencies.safe_filename(video.filename or "video.mp4")
        ext = Path(filename).suffix.lower()
        if ext not in self.dependencies.VIDEO_EXTS_V33():
            raise HTTPException(status_code=400, detail="仅支持 mp4、avi、mov、mkv、flv、wmv、webm 等常见视频格式")
        if ingestion_mode not in {'', 'auto', 'preview'}:
            raise HTTPException(422, detail='切帧入库方式不合法')
        if ingestion_mode == 'preview' and ((fixed_count or 0) > MAX_PREVIEW_FRAMES or (max_frames or 0) > MAX_PREVIEW_FRAMES):
            raise HTTPException(422, detail=f'暂存预览每次最多 {MAX_PREVIEW_FRAMES} 帧')
        if ingestion_mode == 'preview' and sum(value is not None for value in (interval_seconds, extract_fps, fixed_count)) != 1:
            raise HTTPException(422, detail='暂存任务只能提交一种抽帧参数')
        try:
            sampling_mode = SamplingMode(mode)
            request = VideoSampleRequest(
                mode=sampling_mode,
                interval_seconds=interval_seconds if sampling_mode is SamplingMode.INTERVAL_SECONDS else None,
                extract_fps=extract_fps if sampling_mode is SamplingMode.FPS else None,
                fixed_count=fixed_count if sampling_mode is SamplingMode.FIXED_COUNT else None,
                max_frames=max_frames if max_frames and max_frames > 0 else None,
            )
        except (TypeError, ValueError) as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        task_id = self._creation_task_id(project_id, actor_id, request_id) if request_id else uuid.uuid4().hex[:12]
        source_ref = f"inputs/{filename}"
        payload = {
            "source_ref": source_ref,
            "original_name": filename,
            "dataset_id": dataset_id or "default",
            "split": split or "unassigned",
            "mode": request.mode.value,
            "interval_seconds": request.interval_seconds,
            "extract_fps": request.extract_fps,
            "fixed_count": request.fixed_count,
            "max_frames": request.max_frames,
            "backend": str(backend or "auto").lower(),
        }
        if ingestion_mode == 'preview':
            payload['ingestion_mode'] = 'preview'
        artifacts = self.dependencies.shared_task_artifacts()
        repository = self.dependencies.shared_task_repository()
        if request_id and repository.is_deleted(task_id):
            raise HTTPException(410, detail="原切帧任务已退役")
        video_path = artifacts.artifact_path(task_id, source_ref)
        video_path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = artifacts.artifact_path(task_id, "create.lock")
        proposed = TaskRecord.new(
            task_id, project_id, TaskKind.VIDEO_FRAMES, "payload.json", "cpu:video",
            priority=priority, required_capabilities=("opencv",),
        )
        digest = hashlib.sha256()
        size = 0
        temp_path = None
        try:
            # Multipart parsing precedes this handler. The nonblocking lock
            # covers copying that request's bytes and publishing its immutable input.
            with FileLock(str(lock_path), timeout=0):
                if request_id and repository.is_deleted(task_id):
                    raise HTTPException(410, detail="原切帧任务已退役")
                with tempfile.NamedTemporaryFile(dir=video_path.parent, suffix=".upload", delete=False) as fp:
                    temp_path = Path(fp.name)
                    while chunk := await video.read(1024 * 1024):
                        fp.write(chunk)
                        digest.update(chunk)
                        size += len(chunk)
                    if request_id:
                        fp.flush()
                        os.fsync(fp.fileno())
                if not size:
                    raise HTTPException(400, detail="上传的视频为空")

                evidence = {**payload, "input_sha256": digest.hexdigest(), "input_size": size,
                            "initial_priority": proposed.priority}
                record = repository.get(task_id) if request_id else None
                if record is not None:
                    existing = artifacts.read_json(task_id, record.payload_ref, default={})
                    if (record.project_id != project_id or record.kind is not TaskKind.VIDEO_FRAMES
                            or existing != evidence):
                        raise HTTPException(409, detail="同一切帧请求的源视频或参数不一致")
                else:
                    if request_id:
                        frozen = artifacts.read_json(task_id, "payload.json")
                        if frozen is not None:
                            if frozen != evidence:
                                raise HTTPException(409, detail="同一切帧请求的源视频或参数不一致")
                        else:
                            if self._legacy_published_video(artifacts, task_id):
                                raise HTTPException(409, detail="原视频缺少冻结参数证据，请核对后台记录")
                            artifacts.atomic_write_json(task_id, "payload.json", evidence)
                        if video_path.exists():
                            matches = await run_in_threadpool(
                                self._published_video_matches, video_path, evidence["input_sha256"], size,
                            )
                            if not matches:
                                raise HTTPException(409, detail="已暂存视频摘要与原请求不一致")
                        else:
                            temp_path.replace(video_path)
                    else:
                        temp_path.replace(video_path)
                        artifacts.atomic_write_json(task_id, "payload.json", evidence if ingestion_mode == 'preview' else payload)
                    record = repository.create(proposed, artifacts=artifacts)
        except Timeout:
            raise HTTPException(409, detail="原切帧请求正在登记，请核对原请求") from None
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
        return JSONResponse(status_code=202, content={**self._public_video_task(record), **({"request_id": request_id} if request_id else {})})

    def _public_video_task(self, task: TaskRecord, *, worker_runtime=None, queued_candidates=None) -> Dict[str, Any]:
        response = self.dependencies._public_task(
            task,
            worker_runtime=worker_runtime,
            queued_candidates=queued_candidates,
        )
        payload = self.dependencies.shared_task_artifacts().read_json(
            task.task_id,
            task.payload_ref,
            default={},
        )
        if isinstance(payload, dict):
            response.update(
                {
                    "video_name": payload.get("original_name"),
                    "dataset_id": payload.get("dataset_id") or "default",
                    "split": payload.get("split") or "unassigned",
                    "mode": payload.get("mode"),
                    "interval_seconds": payload.get("interval_seconds"),
                    "extract_fps": payload.get("extract_fps"),
                    "fixed_count": payload.get("fixed_count"),
                    "max_frames": payload.get("max_frames"),
                    "backend": payload.get("backend"),
                    **({"ingestion_mode": payload["ingestion_mode"]} if payload.get("ingestion_mode") else {}),
                    **({"operation": payload['operation'], "source_video_task_id": payload['video_task_id']}
                       if payload.get('operation') == 'ingest_staged_frames' else {}),
                }
            )
        if task.result_ref:
            response["result"] = self.dependencies.shared_task_artifacts().read_json(
                task.task_id,
                task.result_ref,
                default={},
            )
        return response
