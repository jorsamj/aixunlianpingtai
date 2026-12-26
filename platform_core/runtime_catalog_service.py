"""Domain orchestration over the existing persistence, worker and receipt owners."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional
from fastapi import HTTPException
from .errors import PlatformError
from .storage import StorageType
from .runtime_catalog_contracts import LocalModelScanReq, MotherModelRegisterReq, MotherModelScanReq, MotherModelVerifyReq, PaddleDetectReq, PaddleEnvReq, TrainServerReq, TrainingRobustnessPolicyReq, UltralyticsEnvDetectReq

import json
import hashlib
import re
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
import requests
from fastapi import File, UploadFile
from filelock import FileLock, Timeout
from platform_core.annotations import atomic_write_json
from platform_core.conversion import sha256_file
from platform_core.mother_model_assets import asset_selection as _verified_mother_model_asset, list_assets as _list_mother_model_assets, put_asset as _update_mother_model_asset, verify_trusted_official_checkpoint as _verify_official_mother_model_checkpoint, verifier_environment_status as _mother_model_verifier_environment, public_asset_status as _public_mother_model_asset_status, public_mother_model_eligibility as _public_mother_model_eligibility, claim_mother_model_asset as _claim_mother_model_asset, find_asset_by_sha256 as _find_mother_asset_by_sha256, _same_algorithm_scope as _same_mother_scope, MotherModelAssetConflict as _MotherModelAssetConflict, mother_model_identity_lock as _mother_model_identity_lock
from platform_core.mother_model_inventory import project_node_inventory as _project_node_mother_models, resolve_controller_scan_roots
from platform_core.mother_model_assets import (MotherModelDiscoveryError, import_discovered_asset,
                                                local_asset_status, local_training_runtime_status, verify_registered_asset,
                                                backfill_version_artifact_digest)
from platform_core.resource_discovery.request_scope import resolve_discovery_request_roots
from platform_core.service_nodes import ServiceNodeRepository
from platform_core.task_runtime import TaskKind, TaskRecord, TaskStatus, WorkerInstanceService
from platform_core.training_devices import discover_training_devices, training_python
from platform_core.performance_diagnostics import measure as performance_measure, stage as performance_stage
from platform_core.gpu_resources import GPUResourceManager, read_gpu_runtime_truth

@dataclass(frozen=True)
class RuntimeCatalogDependencies:
    APP_DISPLAY_NAME: Callable[..., Any]
    APP_VERSION: Callable[..., Any]
    BASE_DIR: Callable[..., Any]
    BUILD_ID: Callable[..., Any]
    DATA_DIR: Callable[..., Any]
    LOCAL_MODELS_FILE: Callable[..., Any]
    PADDLE_ENV_FILE: Callable[..., Any]
    SERVERS_FILE: Callable[..., Any]
    TRAINING_CATALOG: Callable[..., Any]
    _create_discovery_task: Callable[..., Any]
    _detect_paddle_candidate: Callable[..., Any]
    _discovery_cache: Callable[..., Any]
    _prepared_mother_model_rows: Callable[..., Any]
    _public_discovery_task: Callable[..., Any]
    _record_legacy_health: Callable[..., Any]
    _remote_capabilities: Callable[..., Any]
    _system_recommendation_payload: Callable[..., Any]
    _worker_gpu_recommendation: Callable[..., Any]
    default_paddle_roots: Callable[..., Any]
    get_active_paddle_env: Callable[..., Any]
    get_active_ultralytics_env: Callable[..., Any]
    inference_env_items: Callable[..., Any]
    list_models_internal: Callable[..., Any]
    logger: Callable[..., Any]
    now_iso: Callable[..., Any]
    read_json: Callable[..., Any]
    resolve_ultralytics_model: Callable[..., Any]
    scan_paddle_weights: Callable[..., Any]
    scan_paddledet_algorithms: Callable[..., Any]
    shared_task_artifacts: Callable[..., Any]
    shared_task_repository: Callable[..., Any]
    algorithms_file: Callable[..., Any]
    list_algorithm_assets: Callable[..., Any]
    _algorithm_is_external: Callable[..., Any]
    resolve_current_version_id: Callable[..., Any]
    is_trainable_version: Callable[..., Any]
    _public_mother_model_identity_conflict: Callable[..., Any]
    _authorize_business_file_project: Callable[..., Any]
    _scoped_algorithm_pt_rows: Callable[..., Any]
    _service_node_repository: Callable[..., Any]
    _model_artifact_service: Callable[..., Any]
    project_dir: Callable[..., Any]
    storage_source_repository: Callable[..., Any]
    storage_credentials: Callable[..., Any]
    _cached_legacy_health: Callable[..., Any]
    training_preset_effective: Callable[..., Any]


class RuntimeCatalogService:
    def __init__(self, dependencies: RuntimeCatalogDependencies):
        self.dependencies = dependencies

    def system_version(self, ):
        return {
            "version": self.dependencies.APP_VERSION(),
            "build_id": self.dependencies.BUILD_ID(),
            "name": "算法训练",
            "data_dir": str(self.dependencies.DATA_DIR()),
            "base_dir": str(self.dependencies.BASE_DIR()),
            "persistent": True,
        }

    def list_worker_runtime(self, ):
        return {"items": WorkerInstanceService(self.dependencies.shared_task_repository()).list_runtime()}

    def gpu_runtime_truth(self, ):
        return read_gpu_runtime_truth(self.dependencies.shared_task_repository())

    def training_robustness_policy(self, ):
        from platform_core.training_robustness import read_global_policy
        return read_global_policy(self.dependencies.DATA_DIR())

    def save_training_robustness_policy(self, payload: TrainingRobustnessPolicyReq):
        from platform_core.training_robustness import save_global_policy
        try:
            return save_global_policy(self.dependencies.DATA_DIR(), payload.policy, payload.expected_revision)
        except ValueError as error:
            raise HTTPException(status_code=409 if 'revision' in str(error) else 422, detail=str(error)) from error

    def system_recommendation(self, probe_local_cuda: bool = False):
        # Routine reads are fast and neutral: a Web host's GPU is not evidence
        # about the Worker selected for training. Local CUDA probing is diagnostic
        # opt-in, not part of opening the training creation form.
        if not probe_local_cuda:
            try:
                confirmed = self.dependencies._worker_gpu_recommendation(self.gpu_runtime_truth())
                if confirmed is not None:
                    return confirmed
            except Exception:
                # The recommendation is advisory. A telemetry outage must not
                # block creation or change the actual training admission owner.
                pass
            return self.dependencies._system_recommendation_payload()
        cuda = False
        gpu_name = "未检测到可用 CUDA"
        try:
            probe = subprocess.run(
                [sys.executable, "-c", "import json,torch; c=bool(torch.cuda.is_available()); print(json.dumps({'cuda':c,'gpu':torch.cuda.get_device_name(0) if c else ''},ensure_ascii=False))"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=8,
            )
            if probe.returncode == 0 and probe.stdout.strip():
                info = json.loads(probe.stdout.strip().splitlines()[-1])
                cuda = bool(info.get("cuda"))
                gpu_name = str(info.get("gpu") or gpu_name)
        except subprocess.TimeoutExpired:
            gpu_name = "CUDA 探测超时（平台仍可使用）"
        except Exception:
            pass
        return self.dependencies._system_recommendation_payload(cuda, gpu_name)

    def list_local_models(self, limit: int = 200, cursor: Optional[str] = None):
        cache = self.dependencies._discovery_cache()
        metadata = cache.metadata()["models"]
        if metadata["completed_generation"] > 0:
            try:
                page = cache.list_models(limit=max(1, min(5000, int(limit))), cursor=cursor)
            except ValueError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error
            return {
                "ok": True,
                "items": list(page.items),
                "total": metadata["row_count"],
                "next_cursor": page.next_cursor,
                "roots": [],
                "updated_at": metadata["completed_at"] or "",
                "scan_id": metadata["scan_id"],
                "generation": metadata["completed_generation"],
            }
        # Preserve an existing pre-migration cache until the first durable scan.
        data = self.dependencies.read_json(self.dependencies.LOCAL_MODELS_FILE(), {})
        if isinstance(data, list):
            return {"ok": True, "items": data, "total": len(data), "roots": [], "updated_at": ""}
        return data or {"ok": True, "items": [], "total": 0, "roots": [], "updated_at": ""}

    def scan_local_models(self, payload: LocalModelScanReq):
        submitted_roots = [value for value in (payload.roots or []) if str(value).strip()]
        scope = payload.scope or ("directory" if submitted_roots else "full")
        if scope == "directory" and not submitted_roots:
            raise HTTPException(status_code=422, detail="指定目录扫描至少需要一个目录")
        try:
            roots = resolve_discovery_request_roots(scope, submitted_roots)
        except ValueError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        return self.dependencies._public_discovery_task(self.dependencies._create_discovery_task("local_models", scope, roots))

    def get_ultralytics_env(self, ):
        cache = self.dependencies._discovery_cache()
        metadata = cache.metadata()["environment"]
        candidates = cache.list_environments()
        return {
            "ok": True,
            "active": self.dependencies.get_active_ultralytics_env(),
            "candidates": candidates,
            "items": candidates,
            "updated_at": metadata["completed_at"] or "",
            "scan_id": metadata["scan_id"],
            "generation": metadata["completed_generation"],
        }

    def detect_ultralytics_env(self, payload: UltralyticsEnvDetectReq):
        try:
            roots = resolve_discovery_request_roots(payload.scope, payload.roots)
        except ValueError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        return self.dependencies._public_discovery_task(
            self.dependencies._create_discovery_task("ultralytics_environment", payload.scope, roots)
        )

    def get_resource_discovery_task(self, task_id: str):
        task = self.dependencies.shared_task_repository().get(task_id)
        if (
            task is None
            or task.project_id != "__system__"
            or task.kind is not TaskKind.RESOURCE_DISCOVERY
        ):
            raise HTTPException(status_code=404, detail="资源检测任务不存在")
        return self.dependencies._public_discovery_task(task)

    def cancel_resource_discovery_task(self, task_id: str):
        task = self.dependencies.shared_task_repository().get(task_id)
        if (
            task is None
            or task.project_id != "__system__"
            or task.kind is not TaskKind.RESOURCE_DISCOVERY
        ):
            raise HTTPException(status_code=404, detail="资源检测任务不存在")
        return self.dependencies._public_discovery_task(self.dependencies.shared_task_repository().request_cancel(task_id))

    def training_catalog(self, ):
        return {"ok": True, **self.dependencies.TRAINING_CATALOG()}

    async def upload_preinstalled_base_model(
        self, file: UploadFile = File(...), *, project_id: str = "", algorithm_id: str = "",
    ):
        """Register an explicit upload as a public mother model or an algorithm PT.

        A local first training may only use a public mother model. A 新畅联
        algorithm without any version may upload its own PT, which is bound to
        exactly that project+algorithm and is never offered to other algorithms.
        """
        filename = str(file.filename or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}\.pt", filename, re.IGNORECASE):
            raise HTTPException(status_code=422, detail="母模型文件名仅支持字母数字点横线下划线，必须为 .pt")
        project_id = str(project_id or "").strip()
        algorithm_id = str(algorithm_id or "").strip()
        if bool(project_id) != bool(algorithm_id):
            raise HTTPException(status_code=422, detail="算法专属 PT 上传需要同时提供项目与算法编号")
        scope = None
        source = "upload"
        data_dir = self.dependencies.DATA_DIR()
        if project_id:
            self._require_scoped_upload_algorithm(project_id, algorithm_id)
            scope = {"project_id": project_id, "algorithm_id": algorithm_id}
            source = "algorithm_upload"
            root = data_dir / "projects" / project_id / "algorithms" / algorithm_id / "uploaded_pt"
        else:
            root = data_dir / "models"
        root.mkdir(parents=True, exist_ok=True)
        path = root / filename
        temp = root / f".{uuid.uuid4().hex}.model-upload"
        digest = hashlib.sha256()
        size = 0
        reused = False
        try:
            with temp.open("xb") as stream:
                while chunk := await file.read(4 * 1024 * 1024):
                    size += len(chunk)
                    if size > 1024 * 1024 * 1024:
                        raise HTTPException(status_code=413, detail="母模型最大允许 1 GiB")
                    digest.update(chunk)
                    stream.write(chunk)
                stream.flush()
                os.fsync(stream.fileno())
            if size < 1024:
                raise HTTPException(status_code=422, detail="母模型文件过小")
            with FileLock(str(root / f".{filename}.lock"), timeout=30):
                if path.is_file():
                    if path.stat().st_size != size or sha256_file(path) != digest.hexdigest():
                        raise HTTPException(status_code=409, detail="同名权重内容不同；请换名称上传，不能静默覆盖母模型")
                    reused = True
                else:
                    os.replace(temp, path)
                    reused = False
            # Identity is authoritative: a checkpoint that is a 新畅联 business
            # PT or any algorithm's training artifact is never public, even when
            # its bytes are uploaded again under a friendly name.
            digest_hex = digest.hexdigest()
            existing = _find_mother_asset_by_sha256(data_dir, digest_hex)
            same_scope = bool(scope and existing
                              and _same_mother_scope(existing.get("algorithm_scope"), scope))
            pending_public = False
            if same_scope:
                # Repeated upload for the exact same algorithm scope is idempotent.
                eligibility = {"eligible": False, "code": "", "detail": ""}
            else:
                eligibility = _public_mother_model_eligibility(
                    data_dir, sha256=digest_hex, size_bytes=size, source="upload")
                conflict_codes = {
                    "PUBLIC_ELIGIBILITY_EXTERNAL_PT", "PUBLIC_ELIGIBILITY_TRAINING_ARTIFACT",
                    "PUBLIC_ELIGIBILITY_ALGORITHM_SCOPED",
                }
                if eligibility["code"] in conflict_codes:
                    if not reused:
                        path.unlink(missing_ok=True)
                    raise HTTPException(
                        status_code=409,
                        detail="该权重属于新畅联算法或训练产物，不能登记为母模型：" + str(eligibility.get("detail") or ""),
                    )
                if scope is None and not eligibility["eligible"]:
                    if eligibility["code"] != "PUBLIC_ELIGIBILITY_UNPROVEN":
                        if not reused:
                            path.unlink(missing_ok=True)
                        raise HTTPException(
                            status_code=409,
                            detail="无法确认该权重的公共使用资格：" + str(eligibility.get("detail") or "来源不明"),
                        )
                    # The file itself is safely stored and registered, but it is
                    # not public/trainable until the historical identity is
                    # reconciled. Never silently promote or discard the upload.
                    pending_public = True
            try:
                asset, idempotent = _claim_mother_model_asset(
                    data_dir, path=path, sha256=digest_hex, source=source,
                    algorithm_scope=scope,
                    public_eligible=bool(scope is None and eligibility["eligible"]),
                    public_code=(
                        "PUBLIC_ELIGIBILITY_SCOPED" if scope
                        else str(eligibility.get("code") or "") if pending_public else ""
                    ),
                    public_detail=(
                        "算法专属 PT 不属于公共母模型" if scope
                        else str(eligibility.get("detail") or "") if pending_public else ""
                    ),
                    allow_pending=pending_public,
                )
            except _MotherModelAssetConflict as error:
                if not reused:
                    path.unlink(missing_ok=True)
                raise HTTPException(status_code=409, detail=str(error)) from error
            if pending_public:
                asset = _update_mother_model_asset(data_dir, {
                    "asset_id": asset["asset_id"], "name": str(asset.get("name") or filename),
                    "path": str(path.resolve()), "size_bytes": size, "sha256": digest_hex,
                    "public_mother_eligible": False,
                    "public_mother_code": "PUBLIC_ELIGIBILITY_UNPROVEN",
                    "public_mother_detail": str(eligibility.get("detail") or "")[:200],
                    "public_unproven_versions": eligibility.get("unproven_versions") or [],
                    "public_evaluated_at": time.time(),
                })
            asset_path = Path(str(asset.get("path") or path))
            if idempotent and not reused and asset_path.resolve() != path.resolve():
                path.unlink(missing_ok=True)
            # Official, byte-for-byte pinned weights need no pickle load or sandbox.
            # All unknown or repacked PT files retain the explicit sandbox gate.
            if asset_path.is_file():
                official = _verify_official_mother_model_checkpoint(asset_path)
                if official:
                    asset = _update_mother_model_asset(data_dir, {
                        "asset_id": asset["asset_id"], "name": str(asset.get("name") or filename),
                        "path": str(asset_path.resolve()), "size_bytes": asset_path.stat().st_size,
                        "node_locations": [{"node_id": "controller", "state": "PRESENT",
                                            "sha256": digest_hex}],
                        **official, "verified_at": time.time(),
                        "verified_mtime_ns": asset_path.stat().st_mtime_ns,
                    })
            return {"ok": True, "reused": bool(reused or idempotent), "name": str(asset.get("name") or filename),
                    "path": str(asset_path.resolve()),
                    "asset_id": asset["asset_id"], "validation_status": asset["validation_status"],
                    "size_bytes": int(asset.get("size_bytes") or size), "sha256": digest_hex,
                    "model_status": "FOUND",
                    "algorithm_scope": asset.get("algorithm_scope"),
                    "public_mother_eligible": bool(asset.get("public_mother_eligible")),
                    "pending_public": pending_public,
                    "public_mother_code": str(asset.get("public_mother_code") or ""),
                    "public_mother_detail": str(asset.get("public_mother_detail") or ""),
                    "public_unproven_versions": asset.get("public_unproven_versions") or [],
                    "idempotent": bool(idempotent)}
        except Timeout as error:
            raise HTTPException(status_code=409, detail="相同母模型正在上传，请稍后重试") from error
        finally:
            temp.unlink(missing_ok=True)
            await file.close()

    def _require_scoped_upload_algorithm(self, project_id: str, algorithm_id: str) -> dict:
        """Only a 新畅联 algorithm without versions may own an uploaded PT."""
        from platform_core.algorithms import list_algorithms

        for value in (project_id, algorithm_id):
            if not value or len(value) > 120 or Path(value).name != value or ".." in value:
                raise HTTPException(status_code=422, detail="项目或算法编号无效")
        try:
            algorithms = list_algorithms(
                self.dependencies.DATA_DIR() / "projects" / project_id / "algorithms.json")
        except Exception as error:
            raise HTTPException(status_code=404, detail="项目算法不存在") from error
        algorithm = next(
            (row for row in algorithms or [] if str(row.get("id") or "") == algorithm_id), None)
        if not isinstance(algorithm, dict):
            raise HTTPException(status_code=404, detail="算法不存在")
        source_type = str(algorithm.get("source_type") or "").strip().upper()
        provider_type = str(algorithm.get("provider_type") or "").strip().upper()
        external = source_type in {"EXTERNAL", "EXTERNAL_IMPORT"} or provider_type in {
            "EXTERNAL", "CHANGLIAN", "XINCHANGLIAN",
        }
        if not external:
            raise HTTPException(status_code=409, detail="算法专属 PT 上传仅适用于新畅联同步算法")
        if list(algorithm.get("versions") or []):
            raise HTTPException(
                status_code=409,
                detail="该算法已有历史版本，必须自动继承最新正式有效 PT，不能上传其他权重替代",
            )
        return algorithm

    def list_mother_model_assets(self, ):
        """Cached evidence only. GET must never import torch or scan Agent disks."""
        runtime = local_training_runtime_status(self.dependencies.get_active_ultralytics_env(), self.dependencies.DATA_DIR())
        return {"items": [{**_public_mother_model_asset_status(item), "local_usage": local_asset_status(item, runtime)}
                          for item in _list_mother_model_assets(self.dependencies.DATA_DIR())],
                "local_training_runtime_status": runtime,
                "verification_environment": _mother_model_verifier_environment()}

    def list_mother_model_node_inventory(self, ):
        """Show bounded Agent-discovered paths; never infer verified/installed PT."""
        nodes = ServiceNodeRepository(self.dependencies.shared_task_repository()).list_public()
        return {"items": _project_node_mother_models(nodes)}

    def scan_controller_mother_models(self, payload: MotherModelScanReq):
        try:
            roots = resolve_controller_scan_roots(self.dependencies.DATA_DIR(), payload.roots)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        task = self.dependencies._create_discovery_task("mother_models", "directory", roots)
        return self.dependencies._public_discovery_task(task)

    def _controller_mother_scan_report(self, task_id: str):
        task = self.dependencies.shared_task_repository().get(task_id)
        if task is None or task.project_id != "__system__" or task.kind is not TaskKind.RESOURCE_DISCOVERY:
            raise HTTPException(status_code=404, detail="母模型扫描任务不存在")
        artifacts = self.dependencies.shared_task_artifacts()
        request = artifacts.read_json(task_id, task.payload_ref, default={})
        if not isinstance(request, dict) or request.get("discovery_type") != "mother_models":
            raise HTTPException(status_code=404, detail="母模型扫描任务不存在")
        return artifacts.read_json(task_id, task.result_ref, default={}) if task.result_ref else {}

    def list_controller_mother_scan_items(self, task_id: str, page: int, limit: int, query: str = ""):
        report = self._controller_mother_scan_report(task_id)
        rows = [row for row in report.get("items", []) if query.casefold() in row["name"].casefold()]
        rows.sort(key=lambda row: (row["name"].casefold(), row["path"]))
        registered = {origin for asset in _list_mother_model_assets(self.dependencies.DATA_DIR())
                      for origin in asset.get("discovery_origins", [])}
        rows = [row for row in rows if row.get("candidate_id") not in registered]
        start = (page - 1) * limit
        return {
            "items": [{"name": row["name"], "size_bytes": row["size_bytes"], "status": row["status"],
                       "candidate_id": row.get("candidate_id"), "source": "central_worker",
                       "ownership": "UNKNOWN", "digest_status": "NOT_COMPUTED", "trainable": False
                       } for row in rows[start:start + limit]],
            "total": len(rows), "has_next": start + limit < len(rows),
        }

    def create_controller_mother_registration(self, scan_id: str, payload: MotherModelRegisterReq):
        report = self._controller_mother_scan_report(scan_id)
        if report.get("status") not in {"COMPLETED", "PARTIAL"}:
            raise HTTPException(409, "扫描没有可登记的结果")
        def assemble():
            rows = {row["candidate_id"]: row for row in report.get("items", []) if row.get("candidate_id")}
            selected = self._mother_operation_items(rows, payload, payload.candidate_ids)
            if payload.selection == "filtered":
                registered = {origin for asset in _list_mother_model_assets(self.dependencies.DATA_DIR())
                              for origin in asset.get("discovery_origins", [])}
                selected = [row for row in selected if row["candidate_id"] not in registered]
            return {"scan_id": scan_id, "items": selected, "roots": report["roots"]}

        return self._create_mother_operation("mother_model_registration", scan_id, payload, assemble)

    @staticmethod
    def _mother_operation_items(rows, payload, selected_ids):
        included, excluded = set(selected_ids), set(payload.excluded_ids)
        if payload.selection == "explicit":
            if excluded or not included or included - rows.keys():
                raise HTTPException(422, "选择包含无效候选，请重新选择")
            return [row for key, row in rows.items() if key in included]
        if included or excluded - rows.keys():
            raise HTTPException(422, "筛选排除项无效，请重新选择")
        return [row for key, row in rows.items() if key not in excluded and payload.query.casefold() in row["name"].casefold()]

    def _pending_mother_asset_rows(self, status: str = ""):
        projected = [_public_mother_model_asset_status(row) for row in _list_mother_model_assets(self.dependencies.DATA_DIR())]
        for row in projected:
            if row["validation_status"] == "VERIFIED":
                availability = local_asset_status(row, "UNVERIFIED")
                if availability["status"].startswith("FILE_"):
                    row.update(validation_status="INVALID", validation_error=availability["status"], trainable=False)
            row["name"] = row.get("discovery_name") or row["name"]
        return [row for row in projected if row["validation_status"] != "VERIFIED"
                and (not status or row["validation_status"] == status)]

    def list_pending_mother_assets(self, page: int, limit: int, query: str, status: str):
        rows = [row for row in self._pending_mother_asset_rows(status) if query.casefold() in row["name"].casefold()]
        rows.sort(key=lambda row: (row["name"].casefold(), row["asset_id"]))
        start = (page - 1) * limit
        fields = ("asset_id", "name", "source", "size_bytes", "sha256", "validation_status", "validation_error")
        return {"items": [{key: row.get(key) for key in fields} for row in rows[start:start + limit]],
                "total": len(rows), "has_next": start + limit < len(rows)}

    def create_mother_verification(self, payload: MotherModelVerifyReq):
        def assemble():
            rows = {row["asset_id"]: {"asset_id": row["asset_id"], "name": row["name"], "sha256": row["sha256"]}
                    for row in self._pending_mother_asset_rows(payload.status)}
            return {"items": self._mother_operation_items(rows, payload, payload.asset_ids)}

        return self._create_mother_operation("mother_model_verification", "assets", payload, assemble)

    def _create_mother_operation(self, discovery_type: str, scope: str, payload, assemble):
        repository = self.dependencies.shared_task_repository()
        artifacts = self.dependencies.shared_task_artifacts()
        if discovery_type == "mother_model_registration":
            task_id = "mother-register-" + hashlib.sha256(f"{scope}:{payload.idempotency_key}".encode()).hexdigest()[:36]
        else:
            task_id = "mother-verify-" + hashlib.sha256(payload.idempotency_key.encode()).hexdigest()[:36]
        selection = payload.model_dump(exclude={"idempotency_key"})
        if selection.get("action") == "register":
            del selection["action"]  # Older receipts did not include the default action.
        lock_path = artifacts.artifact_path(task_id, ".admission.lock")
        with FileLock(str(lock_path), timeout=10):
            existing = repository.get(task_id)
            if existing:
                frozen = artifacts.read_json(task_id, existing.payload_ref, default={})
                if frozen.get("selection") != selection:
                    raise HTTPException(409, "同一操作编号已用于不同的操作范围")
                return self.dependencies._public_discovery_task(existing)
            frozen = assemble()
            if not 1 <= len(frozen["items"]) <= 64:
                raise HTTPException(422, "每次操作需要选择 1 至 64 个候选模型")
            artifacts.atomic_write_json(task_id, "request.json", {
                "discovery_type": discovery_type, "selection": selection, **frozen,
            })
            task = repository.create(TaskRecord.new(
                task_id, "__system__", TaskKind.RESOURCE_DISCOVERY, "request.json",
                "local-resource-discovery:" + discovery_type.replace("_", "-"), required_capabilities=("resource.discovery",),
            ))
            return self.dependencies._public_discovery_task(task)

    @staticmethod
    def _install_operation_task_id(operation_id, actor):
        if (not actor or not isinstance(operation_id, str)
                or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', operation_id)):
            raise HTTPException(422, detail="母模型安装原操作 ID 无效")
        return 'minstall_' + hashlib.sha256(json.dumps([actor, operation_id]).encode()).hexdigest()[:32]

    def _install_operation_record(self, task_id):
        repository = self.dependencies.shared_task_repository()
        artifacts = self.dependencies.shared_task_artifacts()
        record = artifacts.read_json(task_id, 'install-receipt.json', default=None)
        chosen = record.get('task_id') if isinstance(record, dict) else task_id
        if not isinstance(chosen, str) or not chosen.startswith('minstall_'):
            return None
        task = repository.get(chosen)
        if not task or task.kind is not TaskKind.MODEL_INSTALL or task.project_id != '__system__':
            return None
        packet = artifacts.read_json(task.task_id, task.payload_ref, default={})
        if not isinstance(packet, dict):
            return None
        identity = (packet if record is None else record).get('install_operation')
        if not isinstance(identity, dict) or any(packet.get(key) != identity.get(key) for key in ('asset_id', 'node_id', 'sha256')):
            return None
        return {**identity, 'ok': True, 'task_id': task.task_id, 'status': task.status.value,
                'deduplicated': record is not None}

    def mother_model_install_operation(self, operation_id, *, actor):
        task_id = self._install_operation_task_id(operation_id, actor)
        receipt = self._install_operation_record(task_id)
        if (not receipt or receipt['operation_id'] != operation_id
                or receipt['actor_digest'] != hashlib.sha256(actor.encode()).hexdigest()):
            raise HTTPException(404, detail="原安装操作回执不存在")
        return {key: value for key, value in receipt.items() if key != 'actor_digest'}

    def install_mother_model_to_node(self, asset_id: str, payload: Dict[str, Any], *, actor=''):
        """Queue an Agent-owned installation; never write to a remote path in Web."""
        if not re.fullmatch(r"pt_[0-9a-f]{24}", asset_id):
            raise HTTPException(422, detail="母模型资产编号无效")
        node_id = str(payload.get("node_id") or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", node_id):
            raise HTTPException(422, detail="请从现有服务节点中选择目标服务器")
        operation_id = payload.get('operation_id')
        if 'operation_id' in payload:
            task_id = self._install_operation_task_id(operation_id, actor)
            expected = payload.get('expected_sha256')
            if not isinstance(expected, str) or not re.fullmatch(r'[a-f0-9]{64}', expected):
                raise HTTPException(422, detail="原安装操作需要准确的母模型文件摘要")
            operation = {'operation_id': operation_id, 'actor_digest': hashlib.sha256(actor.encode()).hexdigest(),
                         'asset_id': asset_id, 'node_id': node_id, 'sha256': expected}
        else:
            task_id, operation = "minstall_" + uuid.uuid4().hex, None
        lock_dir = self.dependencies.DATA_DIR() / 'task_runtime'
        lock_dir.mkdir(parents=True, exist_ok=True)
        with FileLock(str(lock_dir / '.mother-model-install-admission.lock'), timeout=30):
            if operation:
                prior = self._install_operation_record(task_id)
                if prior:
                    if any(prior.get(key) != value for key, value in operation.items()):
                        raise HTTPException(409, detail="原安装操作身份和请求内容不一致")
                    return {key: value for key, value in prior.items() if key != 'actor_digest'}
                orphan = self.dependencies.shared_task_artifacts().read_json(task_id, 'request.json', default=None)
                if orphan is not None and (not isinstance(orphan, dict) or orphan.get('install_operation') != operation):
                    raise HTTPException(409, detail="原安装操作身份和请求内容不一致")
            return self._admit_mother_model_install(asset_id, node_id, payload.get('expected_sha256'), task_id, operation)

    def _admit_mother_model_install(self, asset_id, node_id, expected_sha, task_id, operation):
        asset = _verified_mother_model_asset(self.dependencies.DATA_DIR(), asset_id)
        if asset is None:
            raise HTTPException(409, detail="母模型尚未通过安全校验，或文件已变化；请先重新校验")
        if expected_sha is not None:
            if not isinstance(expected_sha, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_sha):
                raise HTTPException(422, detail="母模型文件摘要无效")
            if asset["sha256"] != expected_sha:
                raise HTTPException(409, detail="母模型文件摘要已变化，请重新打开资产详情")
        try:
            node = ServiceNodeRepository(self.dependencies.shared_task_repository()).get_public(node_id)
        except Exception as error:
            if getattr(error, "status_code", 0) == 404:
                raise HTTPException(404, detail="目标服务节点不存在") from error
            raise
        if node.get("connection_mode") != "agent":
            raise HTTPException(409, detail="目标节点不支持远程分发；本机可用模型可直接用于训练")
        if not node.get("online"):
            raise HTTPException(409, detail="目标远程 Agent 当前不在线")
        if "model-upload" not in (node.get("effective_capabilities") or []):
            raise HTTPException(409, detail="目标 Agent 未启用模型安装能力 model-upload")
        repository = self.dependencies.shared_task_repository()
        artifacts = self.dependencies.shared_task_artifacts()
        cursor = None
        while True:
            page = repository.list(project_id="__system__", kinds=(TaskKind.MODEL_INSTALL,), limit=100, cursor=cursor,
                                   statuses=(TaskStatus.QUEUED, TaskStatus.RUNNING, TaskStatus.CANCEL_REQUESTED))
            for candidate in page.items:
                previous = artifacts.read_json(candidate.task_id, candidate.payload_ref, default={})
                if (isinstance(previous, dict) and previous.get("asset_id") == asset_id
                        and previous.get("node_id") == node_id):
                    if operation and previous.get('sha256') != operation['sha256']:
                        raise HTTPException(409, detail="该节点正在处理另一份文件摘要的安装")
                    if operation:
                        artifacts.atomic_write_json(task_id, 'install-receipt.json',
                                                    {'task_id': candidate.task_id, 'install_operation': operation})
                    return {"ok": True, "deduplicated": True, "task_id": candidate.task_id,
                            "status": candidate.status.value,
                            **({key: value for key, value in operation.items() if key != 'actor_digest'} if operation else {})}
            cursor = page.next_cursor
            if not cursor:
                break
        request = {"asset_id": asset_id, "node_id": node_id, "sha256": asset["sha256"],
                   "size_bytes": int(asset["size_bytes"]), "execution_mode": "agent",
                   "scheduling": {"mode": "node", "node_id": node_id},
                   "remote_execution": {"version": 1, "task_kind": "MODEL_INSTALL",
                                        "transport": "agent-artifact-v1"}}
        if operation:
            request['install_operation'] = operation
            existing = artifacts.read_json(task_id, 'request.json', default=None)
            if existing is not None and existing != request:
                raise HTTPException(409, detail="原安装请求已冻结，无法替换其内容")
        artifacts.atomic_write_json(task_id, "request.json", request)
        task = repository.create(TaskRecord.new(
            task_id, "__system__", TaskKind.MODEL_INSTALL, "request.json",
            f"model-install:{node_id}", required_capabilities=("agent.model.install",),
        ))
        return {"ok": True, "deduplicated": False, "task_id": task.task_id, "status": task.status.value,
                **({key: value for key, value in operation.items() if key != 'actor_digest'} if operation else {})}

    def list_mother_model_installations(self, cursor: Optional[str] = None):
        """Project only authoritative task status and same-generation Agent receipt."""
        page = self.dependencies.shared_task_repository().list(project_id="__system__", kinds=(TaskKind.MODEL_INSTALL,),
                                             limit=100, cursor=cursor)
        artifacts = self.dependencies.shared_task_artifacts()
        rows = []
        for task in page.items:
            payload = artifacts.read_json(task.task_id, task.payload_ref, default={})
            if not isinstance(payload, dict):
                continue
            receipt = artifacts.read_json(task.task_id, task.result_ref, default={}) if task.result_ref else {}
            valid_receipt = (task.status is TaskStatus.SUCCEEDED and isinstance(receipt, dict)
                             and receipt.get("sha256") == payload.get("sha256")
                             and receipt.get("asset_id") == payload.get("asset_id")
                             and receipt.get("node_id") == payload.get("node_id")
                             and receipt.get("execution_generation") == task.attempt)
            rows.append({"task_id": task.task_id, "asset_id": payload.get("asset_id"),
                         "node_id": payload.get("node_id"), "status": task.status.value,
                         "progress": task.progress, "stage": task.stage, "error": task.error,
                         "created_at": task.created_at, "finished_at": task.finished_at,
                         "installed": bool(valid_receipt),
                         "verified_sha256": receipt.get("sha256") if valid_receipt else None})
        return {"items": rows, "next_cursor": page.next_cursor}

    def cancel_mother_model_installation(self, task_id: str):
        task = self.dependencies.shared_task_repository().get(task_id)
        if task is None or task.kind is not TaskKind.MODEL_INSTALL or task.project_id != "__system__":
            raise HTTPException(404, detail="母模型安装任务不存在")
        if task.status not in {TaskStatus.QUEUED, TaskStatus.RUNNING, TaskStatus.CANCEL_REQUESTED}:
            return {"ok": True, "task_id": task_id, "status": task.status.value}
        try:
            result = self.dependencies.shared_task_repository().request_cancel(task_id)
        except ValueError as error:
            raise HTTPException(409, detail=str(error)) from error
        return {"ok": True, "task_id": task_id, "status": result.status.value}

    def register_discovered_mother_model(self, payload: Dict[str, Any]):
        """Import an *exact cached controller discovery result* into managed assets.

    This is an explicit user action. It cannot copy an arbitrary local path or
    treat an unverified remote heartbeat path as a training-ready checkpoint.
    """
        reference = str(payload.get("path") or "").strip()
        if not reference or len(reference) > 1000:
            raise HTTPException(status_code=422, detail="请指定已发现的模型路径")
        cache = self.dependencies._discovery_cache()
        if cache.metadata()["models"]["completed_generation"] < 1:
            raise HTTPException(status_code=409, detail="尚未完成本机模型扫描，请先检测目录")
        discovered = cache.find_model_by_path(reference)
        if not discovered or str(discovered.get("format") or "").lower() != "pt":
            raise HTTPException(status_code=404, detail="此文件不在上次成功的本机 .pt 扫描结果中")
        try:
            return import_discovered_asset(self.dependencies.DATA_DIR(), discovered, verify_official=True)
        except MotherModelDiscoveryError as error:
            raise HTTPException(status_code=error.status, detail=str(error)) from error

    def verify_mother_model_asset(self, asset_id: str):
        """Trigger a fenced, local sandbox probe; never deserialize in Web."""
        try:
            return verify_registered_asset(self.dependencies.DATA_DIR(), asset_id, background=True)
        except MotherModelDiscoveryError as error:
            raise HTTPException(status_code=error.status, detail=str(error)) from error

    def recheck_mother_model_public_eligibility(self, asset_id: str, *, backfill: bool = False):
        """Re-evaluate public provenance and optionally backfill real digests.

        This never promotes a model whose bytes/identity remain unproven, and it
        never sets a whole class of assets public. Each version is backfilled
        only from its registered original artifact or a real file.
        """
        data_dir = self.dependencies.DATA_DIR()
        asset = next((row for row in _list_mother_model_assets(data_dir)
                      if str(row.get("asset_id") or "") == str(asset_id)), None)
        if not asset:
            raise HTTPException(status_code=404, detail="母模型资产不存在")
        snapshot = {
            "sha256": str(asset.get("sha256") or ""),
            "size_bytes": int(asset.get("size_bytes") or 0),
            "source": str(asset.get("source") or "upload"),
            "algorithm_scope": asset.get("algorithm_scope"),
        }
        backfilled, failures = [], []
        result = _public_mother_model_eligibility(
            data_dir, sha256=snapshot["sha256"], size_bytes=snapshot["size_bytes"],
            source=snapshot["source"], algorithm_scope=snapshot["algorithm_scope"],
        )
        if backfill and not result.get("eligible"):
            for item in (result.get("unproven_versions") or [])[:20]:
                try:
                    backfilled.append(backfill_version_artifact_digest(
                        data_dir,
                        project_id=str(item.get("project_id") or ""),
                        algorithm_id=str(item.get("algorithm_id") or ""),
                        version_id=str(item.get("version_id") or ""),
                    ))
                except Exception as error:
                    failures.append({
                        "project_id": str(item.get("project_id") or ""),
                        "algorithm_id": str(item.get("algorithm_id") or ""),
                        "version_id": str(item.get("version_id") or ""),
                        "error": str(error),
                    })
        # Re-read, re-evaluate and publish under the same SHA identity lock used
        # by upload/scan/external sync. A concurrent asset or revocation change
        # must not be overwritten by a stale backfill result.
        with _mother_model_identity_lock(data_dir, snapshot["sha256"]):
            current = next((row for row in _list_mother_model_assets(data_dir)
                            if str(row.get("asset_id") or "") == str(asset_id)), None)
            if not current:
                raise HTTPException(status_code=409, detail="母模型资产已发生变化，请刷新后重试")
            if (str(current.get("sha256") or "") != snapshot["sha256"]
                    or int(current.get("size_bytes") or 0) != snapshot["size_bytes"]
                    or current.get("algorithm_scope") != snapshot["algorithm_scope"]):
                raise HTTPException(status_code=409, detail="母模型资产已发生变化，请刷新后重试")
            result = _public_mother_model_eligibility(
                data_dir, sha256=snapshot["sha256"], size_bytes=snapshot["size_bytes"],
                source=snapshot["source"], algorithm_scope=snapshot["algorithm_scope"],
            )
            asset = _update_mother_model_asset(data_dir, {
                "asset_id": asset_id,
                "public_mother_eligible": bool(result.get("eligible")),
                "public_mother_code": str(result.get("code") or ""),
                "public_mother_detail": str(result.get("detail") or "")[:200],
                "public_unproven_versions": result.get("unproven_versions") or [],
                "public_evaluated_at": time.time(),
            })
        return {
            "ok": True, "asset_id": asset_id,
            "public_mother_eligible": bool(asset.get("public_mother_eligible")),
            "code": str(asset.get("public_mother_code") or ""),
            "detail": str(asset.get("public_mother_detail") or ""),
            "unproven_versions": asset.get("public_unproven_versions") or [],
            "backfilled": backfilled, "backfill_failures": failures,
        }

    def list_base_models(self, project_id: Optional[str] = None):
        """训练页基础模型下拉框。区分 Ultralytics 可训练权重和飞桨模型源。"""
        items: List[Dict[str, Any]] = self.dependencies._prepared_mother_model_rows()
        for name in ["yolo11n.pt", "yolo11s.pt", "yolo11m.pt"]:
            resolution = self.dependencies.resolve_ultralytics_model(name, project_id)
            items.append({
                "label": f"官方 Ultralytics：{name}",
                "value": name,
                "source": "official",
                "framework_key": "ultralytics",
                "train_framework": "ultralytics",
                "trainable": True,
                "note": "已发现本地权重。" if resolution.found else "尚未预置，须先在训练资源上传，训练时不自动下载。",
                **resolution.as_dict(),
            })
        active_env = self.dependencies.get_active_ultralytics_env()
        for m in active_env.get("models", []) if isinstance(active_env.get("models", []), list) else []:
            candidate = Path(str(m.get("path") or ""))
            if candidate.suffix.lower() == ".pt" and candidate.is_file() and candidate.stat().st_size >= 1024:
                items.append({
                    "label": f"已检测 Ultralytics 环境模型：{m.get('name')}",
                    "value": m.get("path"),
                    "source": "ultralytics_env",
                    "framework_key": "ultralytics",
                    "train_framework": "ultralytics",
                    "trainable": True,
                    "note": f"来自已保存 Ultralytics 环境：{active_env.get('root', '')}",
                    "model_status": "FOUND",
                    "downloadable": False,
                    "environment_status": str(active_env.get("status") or "AVAILABLE").upper(),
                })
        if project_id:
            try:
                for m in self.dependencies.list_models_internal(project_id):
                    if m.get("type") == "pt":
                        items.append({
                            "label": f"当前项目模型：{m['name']}",
                            "value": m["path"],
                            "source": "project",
                            "framework_key": "ultralytics",
                            "train_framework": "ultralytics",
                            "trainable": True,
                            "note": "可基于上一次 best.pt 继续训练。",
                            "model_status": "FOUND",
                            "downloadable": False,
                            "environment_status": str(active_env.get("status") or "AVAILABLE").upper(),
                        })
            except Exception:
                pass
        local = self.dependencies.read_json(self.dependencies.LOCAL_MODELS_FILE(), {})
        for m in (local.get("items", []) if isinstance(local, dict) else []):
            local_candidate = Path(str(m.get("path") or ""))
            if m.get("trainable_current_platform") and local_candidate.suffix.lower() == ".pt" and local_candidate.is_file() and local_candidate.stat().st_size >= 1024:
                items.append({
                    "label": f"本机 .pt：{m.get('name')}",
                    "value": m.get("path"),
                    "source": "local_scan",
                    "framework_key": "ultralytics",
                    "train_framework": "ultralytics",
                    "trainable": True,
                    "note": m.get("note") or "本机路径只适合本机训练。",
                    "model_status": "FOUND",
                    "downloadable": False,
                    "environment_status": str(active_env.get("status") or "AVAILABLE").upper(),
                })
            elif m.get("trainable_paddle"):
                items.append({
                    "label": f"本机飞桨权重：{m.get('name')}",
                    "value": m.get("path"),
                    "source": "local_scan",
                    "framework_key": "paddle",
                    "train_framework": "paddle",
                    "trainable": False,
                    "note": "这是飞桨训练权重，需要 PaddleX/PaddleDetection 训练执行器；不能直接用于 Ultralytics 训练。"
                })
            elif m.get("framework_key") == "paddle_service":
                model_name = m.get("detected_model_name") or "PP-YOLOE-S_human"
                items.append({
                    "label": f"飞桨服务脚本：{model_name}",
                    "value": model_name,
                    "source": "local_scan",
                    "framework_key": "paddle_service",
                    "train_framework": "paddle",
                    "trainable": False,
                    "note": "这是通过 create_model 加载的服务脚本，可用于推理/预标注；不是独立训练权重。"
                })
        return {"ok": True, "items": items}

    def get_paddle_env(self, ):
        return {"ok": True, "active": self.dependencies.get_active_paddle_env(), "updated_at": self.dependencies.now_iso()}

    def select_paddle_env(self, payload: PaddleEnvReq):
        env = {
            "name": payload.name or "本机飞桨",
            "python_path": (payload.python_path or sys.executable).strip().strip('"'),
            "paddledet_dir": (payload.paddledet_dir or os.environ.get("MC_PADDLEDET_DIR", "")).strip().strip('"'),
            "paddlex_dir": (payload.paddlex_dir or os.environ.get("MC_PADDLEX_DIR", "")).strip().strip('"'),
            "updated_at": self.dependencies.now_iso(),
        }
        if env["python_path"] and not Path(env["python_path"]).exists():
            raise HTTPException(status_code=400, detail="飞桨 Python 路径不存在")
        if env["paddledet_dir"] and not Path(env["paddledet_dir"]).exists():
            # 允许先保存但标记不可训练，避免用户只是先配置地址
            env["warning"] = "PaddleDetection 目录不存在，飞桨训练会失败；请先安装或修正目录。"
        elif env["paddledet_dir"]:
            scan = self.dependencies.scan_paddledet_algorithms(env["paddledet_dir"])
            env["algorithm_scan"] = scan
            env["weight_scan"] = self.dependencies.scan_paddle_weights(env["paddledet_dir"])
        atomic_write_json(self.dependencies.PADDLE_ENV_FILE(), env)
        return {"ok": True, "active": env}

    def test_paddle_env(self, payload: PaddleEnvReq):
        py = (payload.python_path or sys.executable).strip().strip('"')
        if not Path(py).exists():
            raise HTTPException(status_code=400, detail="Python 路径不存在")
        code = "import json\nmods={}\nfor m in ['paddle','paddlex']:\n    try:\n        mod=__import__(m); mods[m]=getattr(mod,'__version__','installed')\n    except Exception as e:\n        mods[m]='missing:'+str(e)\nprint(json.dumps(mods, ensure_ascii=False))"
        try:
            cp = subprocess.run([py, "-c", code], capture_output=True, text=True, timeout=20)
            out = (cp.stdout or cp.stderr or "").strip()
            data = json.loads(out.splitlines()[-1]) if out else {}
            alg_scan = self.dependencies.scan_paddledet_algorithms(payload.paddledet_dir or "") if payload.paddledet_dir else {"ok": False, "items": [], "total": 0, "families": {}, "error": "未填写 PaddleDetection 目录"}
            return {"ok": True, "python_path": py, "modules": data, "paddledet_exists": Path(payload.paddledet_dir or "").exists(), "paddlex_exists": Path(payload.paddlex_dir or "").exists(), "algorithm_scan": {"ok": alg_scan.get("ok"), "total": alg_scan.get("total",0), "families": alg_scan.get("families",{}), "error": alg_scan.get("error","")}}
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"检测失败：{e}")

    def list_paddle_env_algorithms(self, ):
        env = self.dependencies.get_active_paddle_env()
        scan = self.dependencies.scan_paddledet_algorithms(env.get("paddledet_dir", "")) if env.get("paddledet_dir") else {"ok": False, "items": [], "total": 0, "families": {}, "error": "未配置 PaddleDetection 目录"}
        return {"ok": True, **scan}

    def scan_paddle_env_algorithms(self, payload: PaddleEnvReq):
        scan = self.dependencies.scan_paddledet_algorithms(payload.paddledet_dir or "")
        return {"ok": True, **scan}

    def detect_paddle_env(self, payload: PaddleDetectReq):
        roots = payload.roots or self.dependencies.default_paddle_roots()
        candidates=[]
        seen=set()
        for r in roots:
            if not r:
                continue
            root = Path(str(r).strip().strip('"')).expanduser()
            key=str(root).lower()
            if key in seen:
                continue
            seen.add(key)
            try:
                c=self.dependencies._detect_paddle_candidate(root)
                if c:
                    candidates.append(c)
            except Exception:
                pass
            if len(candidates)>=10:
                break
        active = candidates[0] if candidates else {}
        return {"ok": True, "candidates": candidates, "active": active}

    def list_train_servers(self, ):
        return self.dependencies.read_json(self.dependencies.SERVERS_FILE(), [])

    def save_train_server(self, payload: TrainServerReq):
        name = payload.name.strip()
        base_url = payload.base_url.strip().rstrip("/")
        if not name or not base_url:
            raise HTTPException(status_code=400, detail="服务器名称和地址不能为空")
        server_id = uuid.uuid4().hex[:10]
        item = {"id": server_id, "name": name, "base_url": base_url, "api_key": payload.api_key or "", "created_at": self.dependencies.now_iso()}
        with FileLock(str(self.dependencies.SERVERS_FILE()) + ".lock", timeout=30):
            servers = self.dependencies.read_json(self.dependencies.SERVERS_FILE(), [])
            servers.insert(0, item)
            atomic_write_json(self.dependencies.SERVERS_FILE(), servers[:20])
        return item

    def delete_train_server(self, server_id: str):
        with FileLock(str(self.dependencies.SERVERS_FILE()) + ".lock", timeout=30):
            servers = [s for s in self.dependencies.read_json(self.dependencies.SERVERS_FILE(), []) if s.get("id") != server_id]
            atomic_write_json(self.dependencies.SERVERS_FILE(), servers)
        return {"ok": True}

    def test_train_server(self, payload: TrainServerReq):
        base_url = payload.base_url.strip().rstrip("/")
        try:
            headers = {"X-API-Key": payload.api_key or ""}
            r = requests.get(f"{base_url}/api/remote/health", headers=headers, timeout=8)
            r.raise_for_status()
            data = r.json()
            # A draft connection test must never overwrite a different saved
            # identity. Saved entries may reuse the measured capabilities on GET.
            for saved in self.dependencies.read_json(self.dependencies.SERVERS_FILE(), []):
                if (str(saved.get("base_url") or "").rstrip("/") == base_url
                        and str(saved.get("api_key") or "") == str(payload.api_key or "")
                        and str(saved.get("name") or "") == str(payload.name or "").strip()):
                    caps = {"ok": True, **data} if isinstance(data, dict) else {"ok": False}
                    self.dependencies._record_legacy_health(str(saved.get("id") or ""), saved, caps)
            return {"ok": True, "response": data}
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"连接失败：{e}")

    def test_saved_train_server(self, server_id: str):
        """Explicitly probe a configured legacy target; no probe on list/read."""
        server = next((row for row in self.dependencies.read_json(self.dependencies.SERVERS_FILE(), []) if row.get("id") == server_id), None)
        if server is None:
            raise HTTPException(status_code=404, detail="训练服务器不存在")
        capabilities = self.dependencies._remote_capabilities(server)
        self.dependencies._record_legacy_health(server_id, server, capabilities)
        if not capabilities.get("ok"):
            raise HTTPException(status_code=503, detail="训练服务器检测失败，请检查网络或服务配置")
        return {"ok": True, "last_checked_at": self.dependencies.now_iso()}

    def training_devices(self, ):
        with performance_measure("training.devices.environment_locate"):
            python_executable = training_python(self.dependencies.DATA_DIR())
        with performance_measure("training.devices.probe_total"):
            return discover_training_devices(python_executable)

    def gpu_resources(self, ):
        return GPUResourceManager(self.dependencies.shared_task_repository(), self.dependencies.shared_task_artifacts()).summary()

    def v12_app_info(self, ):
        return {"ok": True, "name": self.dependencies.APP_DISPLAY_NAME(), "version": self.dependencies.APP_VERSION()}

    def v16_inference_envs(self, ):
        return {"ok": True, "items": self.dependencies.inference_env_items()}

    @performance_stage("training_options")
    def training_options(self, project_id: Optional[str] = None, algorithm_id: Optional[str] = None):
        """Offer only qualified public mother models, or the algorithm's own PT."""
        deps = self.dependencies
        DATA_DIR = deps.DATA_DIR()
        TRAINING_CATALOG = deps.TRAINING_CATALOG()
        SERVERS_FILE = deps.SERVERS_FILE()
        list_algorithm_assets = deps.list_algorithm_assets
        algorithms_file = deps.algorithms_file
        _algorithm_is_external = deps._algorithm_is_external
        resolve_current_version_id = deps.resolve_current_version_id
        is_trainable_version = deps.is_trainable_version
        _prepared_mother_model_rows = deps._prepared_mother_model_rows
        _public_mother_model_identity_conflict = deps._public_mother_model_identity_conflict
        _authorize_business_file_project = deps._authorize_business_file_project
        _scoped_algorithm_pt_rows = deps._scoped_algorithm_pt_rows
        get_active_ultralytics_env = deps.get_active_ultralytics_env
        get_active_paddle_env = deps.get_active_paddle_env
        ServiceNodeRepository = deps._service_node_repository
        shared_task_repository = deps.shared_task_repository
        ModelArtifactService = deps._model_artifact_service
        project_dir = deps.project_dir
        storage_source_repository = deps.storage_source_repository
        storage_credentials = deps.storage_credentials
        read_json = deps.read_json
        _cached_legacy_health = deps._cached_legacy_health
        training_preset_effective = deps.training_preset_effective
        options: List[Dict[str, Any]] = []
        has_iteration_base = False
        algorithm_row: Optional[Dict[str, Any]] = None
        if project_id and algorithm_id:
            try:
                algorithm_row = next(
                    (row for row in list_algorithm_assets(algorithms_file(project_id))
                     if str(row.get("id") or "") == str(algorithm_id)),
                    None,
                )
            except Exception:
                algorithm_row = None
        external_algorithm = _algorithm_is_external(algorithm_row)
        has_versions = bool((algorithm_row or {}).get("versions"))
        if project_id:
            try:
                # Only the current effective version qualifies. This is a local
                # algorithm index read; no per-version reports or job.json scans.
                for algorithm in list_algorithm_assets(algorithms_file(project_id)):
                    try:
                        current_id = resolve_current_version_id(algorithm, framework="ultralytics")
                    except PlatformError:
                        continue
                    current = next((v for v in (algorithm.get("versions") or []) if str(v.get("id") or "") == current_id), None)
                    if current and is_trainable_version(current, "ultralytics"):
                        has_iteration_base = True
                        break
            except Exception:
                has_iteration_base = False
        # 本机 Ultralytics
        ultra = get_active_ultralytics_env()
        # Only explicitly eligible public assets are mother models. A 新畅联
        # algorithm without versions may instead use a PT bound to itself; an
        # algorithm with versions never offers any mother candidate. The persisted
        # licence is invalidated by the formal external-sync/training owners and
        # re-checked at verification, so normal GET never scans every historical PT.
        def _qualified_public_rows():
            rows = []
            for row in _prepared_mother_model_rows():
                if row.get("public_mother_eligible") is not True:
                    continue
                if _public_mother_model_identity_conflict(
                    DATA_DIR, str(row.get("sha256") or ""),
                ):
                    continue
                rows.append(row)
            return rows

        prepared_models = _qualified_public_rows()
        scoped_models = []
        if algorithm_id:
            if algorithm_row is None:
                # A failed/unknown algorithm read must not fall back to the generic
                # public list for an external algorithm.
                prepared_models = []
            elif has_versions:
                prepared_models = []
            elif external_algorithm and project_id:
                try:
                    _authorize_business_file_project(project_id)
                except HTTPException:
                    pass  # This options route also serves the public resource list.
                else:
                    scoped_models = [
                        row for row in _scoped_algorithm_pt_rows(project_id, algorithm_id)
                        if row["trainable"] is True
                    ]
        if ultra or prepared_models or scoped_models:
            # The legacy environment scan is intentionally not a mother-model
            # source: an unregistered .pt has unknown provenance and therefore no
            # public cross-algorithm licence.
            models = prepared_models
            runtime_status = local_training_runtime_status(ultra, DATA_DIR)
            # Iteration weights belong to the verified version resolver, not the
            # first-training mother-model catalog. Do not scan all historical job
            # JSONs (list_models_internal/ModelResolver) on this read-only GET.
            # 训练算法从当前训练资源读取。Ultralytics 本质是同一个 detect 训练器，yolo11n/s/m 是基础权重/模型规模。
            available = " ".join([str(x.get("label", "")) + " " + str(x.get("value", "")) for x in models]).lower()
            algs = []
            for a in [x for x in TRAINING_CATALOG["algorithms"] if x.get("framework") == "ultralytics"]:
                bm = str(a.get("base_model", "")).lower()
                if bm and (bm in available or not models):
                    algs.append(a)
            if not algs:
                algs = [a for a in TRAINING_CATALOG["algorithms"] if a.get("key") == "yolo11n_det"]
            options.append({
                "id":"local_ultralytics",
                "name": ultra.get("name") or "本机 Ultralytics",
                "type":"local",
                "framework":"ultralytics",
                "status":"ready" if runtime_status == "AVAILABLE" and (any(model.get("trainable") is not False for model in models) or scoped_models or has_iteration_base) else "warning",
                "python_path": ultra.get("python_path"),
                "root": ultra.get("root"),
                "version": ultra.get("version"),
                "environment_status": runtime_status,
                "algorithms": algs,
                "base_models": models,
            })
            if scoped_models:
                options[-1]["algorithm_base_models"] = scoped_models
        # Explicit Paddle activation owns config/weight discovery; ordinary GET
        # uses that saved evidence, never recursively walks configs or weights.
        paddle = get_active_paddle_env()
        if paddle and (paddle.get("python_path") or paddle.get("paddledet_dir") or paddle.get("paddlex_dir")):
            py_ok = bool(paddle.get("python_path") and Path(paddle.get("python_path", "")).exists())
            pd_dir = paddle.get("paddledet_dir", "")
            scan = paddle.get("algorithm_scan") if isinstance(paddle.get("algorithm_scan"), dict) else {}
            if not isinstance(scan.get("items"), list):
                scan = {"ok": False, "items": [], "error": "尚无训练配置扫描快照，请重新检测并启用飞桨环境"}
            algs = scan.get("items", [])
            weights = [{"label": "使用配置默认预训练权重 / 自动下载", "value": "", "framework":"paddle", "source":"default"}]
            weights.extend(paddle.get("weight_scan") if isinstance(paddle.get("weight_scan"), list) else [])
            config_ok = bool(pd_dir and (Path(pd_dir) / "configs").is_dir())
            status = "ready" if py_ok and config_ok and scan.get("ok") and algs else ("warning" if py_ok else "offline")
            options.append({
                "id":"local_paddle",
                "name": paddle.get("name") or "本机飞桨",
                "type":"local",
                "framework":"paddle",
                "status": status,
                "python_path": paddle.get("python_path"),
                "paddledet_dir": pd_dir,
                "paddlex_dir": paddle.get("paddlex_dir"),
                "algorithms": algs,
                "base_models": weights,
                "scan": {"ok": scan.get("ok"), "total": scan.get("total", 0), "families": scan.get("families", {}), "error": scan.get("error", "")},
            })
        # 推荐远程训练入口：不绑定具体服务器。只在“在线 training Agent +
        # 可移植对象存储”同时满足时暴露为 ready，避免用户先选机器再让调度器
        # 二次改派。中央 allocator 最终拥有节点/GPU 选择权。
        try:
            training_agents = [
                node for node in ServiceNodeRepository(shared_task_repository()).list_public()
                if str(node.get("connection_mode") or "").strip().lower() == "agent"
                and bool(node.get("online"))
                and "training" in set(node.get("effective_capabilities") or [])
            ]
        except Exception:
            training_agents = []
        portable_training_storage = False
        try:
            artifact_service = ModelArtifactService(
                data_dir=DATA_DIR,
                project_dir=project_dir,
                algorithms_file=algorithms_file,
                storage_sources_factory=storage_source_repository,
                storage_credentials_factory=storage_credentials,
            )
            artifact_config = artifact_service.repository.config()
            artifact_source_id = str(artifact_config.get("storage_source_id") or "").strip()
            artifact_source = storage_source_repository().get(artifact_source_id) if artifact_source_id else None
            portable_training_storage = bool(
                artifact_source
                and artifact_source.enabled
                and StorageType.parse(artifact_source.type) in {StorageType.OSS, StorageType.S3}
            )
        except Exception:
            portable_training_storage = False

        if training_agents and portable_training_storage:
            scheduler_algs = [
                dict(item)
                for item in TRAINING_CATALOG["algorithms"]
                if str(item.get("framework") or "").lower() == "ultralytics"
            ]
            # Each Agent receives an existing verified object staged by the
            # current portable training transport; never a downloadable filename.
            scheduler_models = _prepared_mother_model_rows()
            options.insert(0, {
                "id": "cluster_scheduler",
                "server_id": "",
                "name": f"GPU 集群自动调度（推荐） · {len(training_agents)} 节点在线",
                "type": "server",
                "framework": "ultralytics",
                "status": "ready" if any(model.get("trainable") is not False for model in scheduler_models) or has_iteration_base else "warning",
                "scheduler_owned": True,
                "online_training_nodes": len(training_agents),
                "algorithms": scheduler_algs,
                "base_models": scheduler_models,
                "recommendation": {
                    "device": "auto",
                    "resource_strategy": "auto",
                    "resource_profile": "performance",
                },
            })

        # Legacy servers remain visible, but only an explicit, unexpired health
        # check may make them selectable. This GET must perform zero remote I/O.
        for s in read_json(SERVERS_FILE, []):
            caps = _cached_legacy_health(s)
            options.append({
                "id": f"server:{s.get('id')}",
                "server_id": s.get("id"),
                "name": s.get("name") or s.get("base_url"),
                "type":"server",
                "framework": caps.get("framework", "ultralytics") if caps.get("ok") else "unknown",
                "status": caps.get("status", "unknown"),
                "base_url": s.get("base_url"),
                "error": caps.get("error"),
                "last_checked_at": caps.get("checked_at", ""),
                "algorithms": caps.get("algorithms", []),
                "base_models": caps.get("base_models", []),
            })
        return {"ok": True, "targets": options,
                "training_presets": training_preset_effective(DATA_DIR)}
