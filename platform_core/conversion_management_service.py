"""Domain orchestration over the existing persistence, worker and receipt owners."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping
from fastapi import Query, HTTPException
from .conversion_management_contracts import DeployJobReq, DeployResourceReq, ModelExportReq, validate_deploy_resource_fields

import json
import asyncio
import hashlib
import math
import re
import os
import shutil
import stat
import sys
import time
import threading
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
import requests
from fastapi import File, Form, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from filelock import FileLock, Timeout
from platform_core.algorithms import project_current_version
from platform_core.conversion import file_record, sha256_file, validate_target
from platform_core.errors import PlatformError
from platform_core.model_artifacts import ModelArtifactService, SUCCESSFUL_CONVERSION_STATUSES, delivery_artifact_quality_preflight
from platform_core.performance_diagnostics import stage as performance_stage
from platform_core.material_repository import material_annotation_lifecycle_fence
from platform_core.secrets import secret_ref
from platform_core.service_nodes import ServiceNodeRepository
from platform_core.task_runtime import TaskKind, TaskRecord, TaskStatus, task_to_public
from platform_core.material_batches import BatchRequestError as MaterialBatchRequestError, assert_material_input_admission
from platform_core.external_algorithm_publish import request_external_auto_publish_for_conversion_if_enabled
from platform_core.remote_execution_transport import RemoteExecutionTransportError, SUPPORTED_PORTABLE_RKNN_CHIPS

@dataclass(frozen=True)
class ConversionManagementDependencies:
    BASE_DIR: Callable[..., Any]
    DATA_DIR: Callable[..., Any]
    DEPLOY_PROCESS_REGISTRY: Callable[..., Any]
    DEPLOY_REMOTE_THREADS: Callable[..., Any]
    DEPLOY_RESOURCES_FILE: Callable[..., Any]
    IMAGE_EXTS: Callable[..., Any]
    V423_DEPLOY_TARGET_NAMES: Callable[..., Any]
    _CONVERSION_HISTORY_PROJECTION: Callable[..., Any]
    _DEPLOY_RESOURCES_WRITE_LOCK: Callable[..., Any]
    _algorithm_version_reference_fence: Callable[..., Any]
    _authorize_business_file_project: Callable[..., Any]
    _authorize_external_publish_actor: Callable[..., Any]
    _builtin_deploy_resource_cache_meta: Callable[..., Any]
    _known_builtin_deploy_resources: Callable[..., Any]
    _builtin_deploy_resources: Callable[..., Any]
    _business_file_url: Callable[..., Any]
    _conversion_contract_for_source: Callable[..., Any]
    _copy_if_exists: Callable[..., Any]
    _create_target_deploy_files: Callable[..., Any]
    _deploy_job_version_identity: Callable[..., Any]
    _deploy_resource_by_id: Callable[..., Any]
    _deploy_resource_public: Callable[..., Any]
    _deploy_resource_runtime: Callable[..., Any]
    _detect_agent_deploy_resource: Callable[..., Any]
    _detect_local_deploy_resource: Callable[..., Any]
    _find_job_for_model: Callable[..., Any]
    _find_model_meta: Callable[..., Any]
    _inspect_conversion_resource: Callable[..., Any]
    _load_saved_deploy_resources: Callable[..., Any]
    _read_deploy_resource_snapshot: Callable[..., Any]
    _remote_conversion_resource_online: Callable[..., Any]
    _remote_execution_transport_service: Callable[..., Any]
    _resolve_business_file: Callable[..., Any]
    _resolve_deploy_source: Callable[..., Any]
    _save_deploy_resources: Callable[..., Any]
    _storage_source_fence: Callable[..., Any]
    _storage_source_runtime_generation: Callable[..., Any]
    _try_export_paddledet_infer: Callable[..., Any]
    _try_export_ultralytics_onnx: Callable[..., Any]
    _v35_secret_store: Callable[..., Any]
    _version_deploy_conversion_defaults: Callable[..., Any]
    _write_export_json: Callable[..., Any]
    _write_export_text: Callable[..., Any]
    _write_job_json: Callable[..., Any]
    _zip_dir: Callable[..., Any]
    algorithm_presentation_store: Callable[..., Any]
    algorithm_repository: Callable[..., Any]
    algorithms_file: Callable[..., Any]
    deploy_root: Callable[..., Any]
    get_active_paddle_env: Callable[..., Any]
    get_active_ultralytics_env: Callable[..., Any]
    get_project: Callable[..., Any]
    job_report: Callable[..., Any]
    list_algorithms_internal: Callable[..., Any]
    list_models_internal: Callable[..., Any]
    load_images: Callable[..., Any]
    material_store: Callable[..., Any]
    now_iso: Callable[..., Any]
    project_dir: Callable[..., Any]
    public_deployment_test: Callable[..., Any]
    read_json: Callable[..., Any]
    resolve_any_model_path: Callable[..., Any]
    resolve_material_path: Callable[..., Any]
    safe_filename: Callable[..., Any]
    shared_task_artifacts: Callable[..., Any]
    shared_task_repository: Callable[..., Any]
    storage_credentials: Callable[..., Any]
    storage_source_repository: Callable[..., Any]
    training_history_context: Callable[..., Any]
    write_json: Callable[..., Any]


class ConversionManagementService:
    def __init__(self, dependencies: ConversionManagementDependencies):
        self.dependencies = dependencies

    def v39_list_deploy_resources(self, detect_missing: bool = True):
        from platform_core.conversion_resource_detection import observe
        builtin = (self.dependencies._builtin_deploy_resources() if detect_missing else
                   self.dependencies._known_builtin_deploy_resources())
        resources = builtin + self.dependencies._read_deploy_resource_snapshot()
        return {
            "ok": True,
            "items": [self.dependencies._deploy_resource_public(observe(row)) for row in resources],
            **self.dependencies._builtin_deploy_resource_cache_meta(),
        }

    def v39_create_deploy_resource(self, payload: DeployResourceReq,
                                   *, expected_candidate_id: str | None = None):
        if not payload.name.strip():
            raise HTTPException(status_code=400, detail="请输入部署资源名称")
        item = payload.model_dump(); resource_id = uuid.uuid4().hex[:12]
        # Independent of the HTTP schema and browser whitelist: a local/Agent
        # record cannot include remote authentication or another vendor's SDK
        # fields. Reject before any secret-store or resource-file side effect.
        validate_deploy_resource_fields(item)
        item["base_url"] = str(item.get("base_url") or "").strip().rstrip("/")
        with self.dependencies._DEPLOY_RESOURCES_WRITE_LOCK():
            if expected_candidate_id:
                from .conversion_environment_discovery import _agent_candidates
                try:
                    node_rows = ServiceNodeRepository(self.dependencies.shared_task_repository()).list_public()
                except Exception as error:
                    raise HTTPException(status_code=409, detail="无法核验Agent节点发现证据，未写入本次修改，请稍后重试。") from error
                checked, _ = _agent_candidates(node_rows, datetime.now(timezone.utc))
                candidate = next((row for row in checked
                                  if row.get("candidate_id") == expected_candidate_id), None)
                if (not candidate or candidate.get("state") != "available" or candidate.get("selectable") is not True
                        or candidate.get("mode") != item["mode"] or candidate.get("kind") != item["kind"]
                        or item["mode"] != "agent" or str(candidate.get("resource_id") or "")
                        or not str(candidate.get("node_id") or "")):
                    raise HTTPException(status_code=409, detail="所选发现候选证据已失效或与新建配置不符，请重新读取环境后再保存，未写入本次修改。")
            api_key = str(item.pop("api_key", "") or "")
            if api_key:
                reference = secret_ref("deploy-resource", resource_id)
                self.dependencies._v35_secret_store().set(reference, api_key)
                item["secret_ref"] = reference
            item.update({"id": resource_id, "created_at": self.dependencies.now_iso(), "updated_at": self.dependencies.now_iso(),
                         "config_revision": uuid.uuid4().hex, "status": "unchecked", "targets": []})
            items = self.dependencies._load_saved_deploy_resources(); items.insert(0, item); self.dependencies._save_deploy_resources(items)
        return self.dependencies._deploy_resource_public(item)

    def v39_update_deploy_resource(self, resource_id: str, payload: DeployResourceReq,
                                   *, expected_revision: str | None = None,
                                   expected_candidate_id: str | None = None):
        with self.dependencies._DEPLOY_RESOURCES_WRITE_LOCK():
            raw = self.dependencies.read_json(self.dependencies.DEPLOY_RESOURCES_FILE(), [])
            items = raw if isinstance(raw, list) else []
            for i, x in enumerate(items):
                if x.get("id") == resource_id:
                    if expected_candidate_id and expected_revision is None:
                        raise HTTPException(status_code=409, detail="候选证据保存必须同时携带资源配置版本，请刷新资源后再核验保存，未写入本次修改。")
                    if expected_revision is not None and str(x.get("config_revision") or "") != expected_revision:
                        raise HTTPException(status_code=409, detail="部署资源配置已变化，请刷新后再保存，未写入本次修改。")
                    data = payload.model_dump(); api_key = str(data.pop("api_key", "") or "")
                    validate_deploy_resource_fields(payload.model_dump())
                    data["base_url"] = str(data.get("base_url") or "").strip().rstrip("/")
                    normalized_base = lambda value: str(value or "").strip().rstrip("/")
                    # Display-only edits are not SDK changes and must not erase a
                    # legitimate scan, including a scan another Web worker runs.
                    sdk_fields = set(DeployResourceReq.model_fields)-{'name','remark','api_key'}
                    changed = any(
                        (normalized_base(data.get(field)) != normalized_base(x.get(field))
                         if field == "base_url"
                         else data.get(field) != x.get(field, DeployResourceReq.model_fields[field].default))
                                  for field in sdk_fields)
                    reference = str(x.get("secret_ref") or secret_ref("deploy-resource", resource_id))
                    if api_key:
                        previous = self.dependencies._v35_secret_store().get(str(x.get('secret_ref') or '')) if x.get('secret_ref') else ''
                        changed = changed or previous != api_key
                    if expected_candidate_id:
                        if changed:
                            raise HTTPException(status_code=409, detail="已选择的发现证据对应原配置，配置变更不能沿用，请取消并重新读取或检测后再保存，未写入本次修改。")
                        from .conversion_environment_discovery import (
                            ConversionEnvironmentDiscoveryReq, discover_conversion_environments,
                        )
                        checked = discover_conversion_environments(
                            "", ConversionEnvironmentDiscoveryReq(mode=str(x.get("mode") or "local"),
                                resource_id=resource_id, limit=200),
                            resources_file=Path(self.dependencies.DEPLOY_RESOURCES_FILE()), node_rows=[],
                        )
                        candidate = next((item for item in checked["items"]
                                          if item.get("candidate_id") == expected_candidate_id), None)
                        if (not candidate or candidate.get("state") != "available"
                                or candidate.get("selectable") is not True
                                or candidate.get("resource_id") != resource_id):
                            raise HTTPException(status_code=409, detail="所选发现候选的证据已失效或身份不符，请重新读取环境后再保存，未写入本次修改。")
                    # Every rejection above must happen before legacy inline-key
                    # migration can write. Only an accepted edit enters the
                    # existing loader/migration and persistence path.
                    items = self.dependencies._load_saved_deploy_resources()
                    i = next(index for index, item in enumerate(items) if item.get("id") == resource_id)
                    x = items[i]
                    if not changed and all(x.get(k)==v for k,v in data.items()):
                        return self.dependencies._deploy_resource_public(x)
                    new = {**x, **data, "updated_at": self.dependencies.now_iso()}
                    if changed:
                        from platform_core.conversion_resource_detection import OBSERVATION_FIELDS
                        # Configuration identity changed (mode/node/interpreter/toolchain/
                        # secret). No old observation, matrix alias, version, message,
                        # timing or detection fence may survive into the new identity.
                        for field in OBSERVATION_FIELDS:
                            new.pop(field, None)
                        new.update(config_revision=uuid.uuid4().hex, status="unchecked", targets=[],
                            supported_chips=[], supported_precisions=[], last_checked_at="",
                            detection_error="")
                    same_remote_identity = (
                        str(x.get("mode") or "local").lower() == "remote"
                        and str(data.get("mode") or "local").lower() == "remote"
                        and str(x.get("kind") or "") == str(data.get("kind") or "")
                        and normalized_base(x.get("base_url")) == normalized_base(data.get("base_url"))
                    )
                    # Reuse an existing credential only for the same remote
                    # service/toolchain and an omitted api_key. A changed URL,
                    # mode, or vendor must not inherit the previous secret.
                    # The old secret-store entry is retained for history; only
                    # the live resource reference is detached.
                    if not same_remote_identity and not api_key:
                        new.pop("secret_ref", None)
                    if api_key:
                        self.dependencies._v35_secret_store().set(reference, api_key); new["secret_ref"] = reference
                    items[i] = new; self.dependencies._save_deploy_resources(items); return self.dependencies._deploy_resource_public(new)
        raise HTTPException(status_code=404, detail="部署资源不存在")

    def v39_delete_deploy_resource(self, resource_id: str):
        with self.dependencies._DEPLOY_RESOURCES_WRITE_LOCK():
            items = self.dependencies._load_saved_deploy_resources()
            removed = next((x for x in items if x.get("id") == resource_id), None)
            if not removed:
                raise HTTPException(status_code=404, detail="部署资源不存在")
            self.dependencies._save_deploy_resources([x for x in items if x.get("id") != resource_id])
        if removed.get("secret_ref"):
            self.dependencies._v35_secret_store().delete(str(removed.get("secret_ref")))
        return {"ok": True}

    def v39_detect_deploy_resource(self, resource_id: str, force: bool = True, *,
                                   expected_run_id: str | None = None):
        from platform_core.conversion_resource_detection import observe, resource_configuration_key
        background = expected_run_id is not None
        # A delayed callback must establish ownership before opening runtime credentials.
        read_resource = self._read_resource_for_observation if background else self.dependencies._deploy_resource_by_id
        resource = read_resource(resource_id)
        if not background and resource_id.startswith("builtin_"):
            return self.dependencies._deploy_resource_public(self.dependencies._inspect_conversion_resource(resource, force=force))
        identity = resource_configuration_key(resource)
        running = resource.get('detection_run') or {}
        run_id = str(running.get('id') or '')
        if background and (run_id != expected_run_id or not run_id
                           or running.get('state') != 'checking' or running.get('config_key') != identity):
            raise HTTPException(409, detail="检测任务已失效，请重新检测")
        # Coalesce the same resource across Web workers. Different resource IDs do
        # not hold each other's SDK inspection locks; no global lock during probe.
        probe_lock = self.dependencies.DEPLOY_RESOURCES_FILE().with_name(
            ".conversion-probe-" + hashlib.sha256(resource_id.encode()).hexdigest()[:24] + ".lock")
        lock = FileLock(str(probe_lock), timeout=90)
        waiting_at = time.perf_counter()
        try:
            lock.acquire()
        except Timeout as error:
            raise HTTPException(status_code=409, detail="此转换资源仍在检测中，请稍后读取结果或重试") from error
        lock_wait_ms = round((time.perf_counter()-waiting_at)*1000, 3)
        try:
            fresh = read_resource(resource_id)
            if resource_configuration_key(fresh) != identity:
                raise HTTPException(409, detail="资源配置已变化，请重新检测")
            fresh_run = fresh.get('detection_run') or {}
            if (str(fresh_run.get('id') or '') != run_id or
                    (background and (fresh_run.get('state') != 'checking' or fresh_run.get('config_key') != identity))):
                raise HTTPException(409, detail="检测任务已被新的资源检测取代")
            if str(fresh.get("last_checked_at") or "") != str(resource.get("last_checked_at") or ""):
                # Another worker finished this configuration while we waited.
                return self.dependencies._deploy_resource_public(observe(fresh))
            runtime = self.dependencies._deploy_resource_runtime(fresh) if background else fresh
            try:
                checked = self.dependencies._inspect_conversion_resource(runtime, force=force)
            except Exception:
                # detect() already records a timestamped failure observation in
                # its resource cache. Preserve that evidence across Web workers
                # instead of returning an error while leaving an old ready row.
                checked = observe(fresh)
                if (checked.get("detection") or {}).get("state") != "failed":
                    raise
            with self.dependencies._DEPLOY_RESOURCES_WRITE_LOCK():
                items = self.dependencies._load_saved_deploy_resources()
                idx = next((i for i,x in enumerate(items) if x.get("id")==resource_id), None)
                if idx is None or resource_configuration_key(items[idx]) != identity:
                    raise HTTPException(409, detail="资源配置已变化，请重新检测")
                if str((items[idx].get('detection_run') or {}).get('id') or '') != run_id:
                    raise HTTPException(409, detail="检测任务已被新的资源检测取代")
                from platform_core.conversion_resource_detection import OBSERVATION_FIELDS
                clean = dict(checked); clean.pop("api_key", None)
                clean['detection_timings_ms'] = {**(clean.get('detection_timings_ms') or {}),
                    'lock_wait_ms':lock_wait_ms}
                # A detection result replaces the prior observation. Metadata-only
                # edits (name/remark) may arrive during the SDK scan and are kept;
                # every field that is not produced by this fresh evidence is
                # removed rather than merged back from the previous environment.
                current = dict(items[idx])
                for field in OBSERVATION_FIELDS:
                    current.pop(field, None)
                current.update({k:v for k,v in clean.items()
                    if k not in {'detection','name','remark','updated_at'}})
                items[idx] = current
                self.dependencies._save_deploy_resources(items)
        finally:
            lock.release()
        return self.dependencies._deploy_resource_public(checked)

    def v39_start_deploy_resource_detection(self, resource_id: str):
        """Bounded start, shared by tabs/Web workers; status uses the existing GET.

    This is not a second SDK cache or task truth. The saved resource row owns
    its in-flight run ID, and the existing detector/file lock does the work.
    A crashed worker's lease expires in observe(); an explicit retry can claim
    the resource again without ever reporting a fabricated success.
    """
        import socket
        import psutil
        from platform_core.conversion_resource_detection import observe, resource_configuration_key
        if resource_id.startswith('builtin_'):
            # Built-ins use the pre-existing, background-refreshed environment cache.
            return self.dependencies._deploy_resource_public(observe(self.dependencies._deploy_resource_by_id(resource_id)))
        with self.dependencies._DEPLOY_RESOURCES_WRITE_LOCK():
            items = self.dependencies._load_saved_deploy_resources()
            current = next((row for row in items if row.get('id') == resource_id), None)
            if current is None:
                raise HTTPException(status_code=404, detail='部署资源不存在')
            observation = observe(current)
            if observation['detection']['state'] == 'checking':
                return self.dependencies._deploy_resource_public(observation)
            run_id = uuid.uuid4().hex
            current['detection_run'] = {
                'id':run_id, 'state':'checking', 'started_at':self.dependencies.now_iso(),
                'config_key':resource_configuration_key(current),
                'owner_host':socket.gethostname(), 'owner_pid':os.getpid(),
                'owner_started_at':psutil.Process(os.getpid()).create_time(),
            }
            self.dependencies._save_deploy_resources(items)
            pending = self.dependencies._deploy_resource_public(observe(current))
        try:
            thread = threading.Thread(target=self._run_background_conversion_detection,
                args=(resource_id, run_id), name='conversion-sdk-'+resource_id, daemon=True)
            thread.start()
        except Exception as error:
            self._finish_background_conversion_detection(resource_id, run_id, error)
            raise HTTPException(503, detail='无法启动SDK检测，请检查服务状态后重试') from error
        return pending

    def _run_background_conversion_detection(self, resource_id: str, run_id: str):
        error = None
        try:
            self.v39_detect_deploy_resource(resource_id, expected_run_id=run_id)
        except Exception as exc:
            error = exc
        finally:
            self._finish_background_conversion_detection(resource_id, run_id, error)

    def _finish_background_conversion_detection(self, resource_id: str, run_id: str, error=None):
        """Finalize the resource's own durable observation with a run-ID CAS."""
        from platform_core.conversion_resource_detection import (
            OBSERVATION_FIELDS, environment_fingerprint, resource_configuration_key,
        )

        with self.dependencies._DEPLOY_RESOURCES_WRITE_LOCK():
            # Stale completions must not start a legacy credential migration.
            items = self.dependencies.read_json(self.dependencies.DEPLOY_RESOURCES_FILE(), [])
            if not isinstance(items, list):
                return
            current = next((row for row in items if isinstance(row, dict) and row.get('id') == resource_id), None)
            if current is None:
                return
            running = current.get('detection_run') or {}
            if running.get('id') != run_id or running.get('config_key') != resource_configuration_key(current):
                return  # Edited resource, deleted/replaced run, or abandoned worker.
            current.pop('detection_run', None)
            if error is not None:
                for field in OBSERVATION_FIELDS:
                    current.pop(field, None)
                current.update(status='error', targets=[], supported_chips=[],
                    supported_precisions=[], detection_error=str(error)[:1200],
                    last_checked_at=self.dependencies.now_iso(),
                    detection_config_key=resource_configuration_key(current),
                    detection_environment_fingerprint=environment_fingerprint(current))
            self.dependencies._save_deploy_resources(items)

    @performance_stage("conversion.resource_read")
    def _read_resource_for_observation(self, resource_id: str):
        for read in (self.dependencies._known_builtin_deploy_resources, self.dependencies._read_deploy_resource_snapshot):
            for row in read():
                if row.get("id") == resource_id:
                    return row
        raise HTTPException(status_code=404, detail="部署资源不存在")

    def v39_conversion_resource_detection_status(self, resource_id: str):
        from platform_core.conversion_resource_detection import observe
        return self.dependencies._deploy_resource_public(observe(self._read_resource_for_observation(resource_id)))

    def v39_detect_local_deploy_resources(self, ):
        """只检测当前机器真正存在的部署编译器；不存在的不会伪造为 ready。"""
        from platform_core.conversion_resource_detection import resource_configuration_key, without_observations
        items = self.dependencies._load_saved_deploy_resources()
        original_items = [dict(row) for row in items]
        found = []
        candidates = [
            {"name":"本机瑞芯微 RKNN-Toolkit2", "kind":"rockchip", "mode":"local", "python_path":sys.executable, "tool_root":""},
            {"name":"本机 NVIDIA TensorRT", "kind":"tensorrt", "mode":"local", "tool_root":""},
            {"name":"本机算能 TPU-MLIR", "kind":"sophon", "mode":"local", "tool_root":os.environ.get("TPUC_ROOT", "")},
            {"name":"本机华为 CANN ATC", "kind":"ascend", "mode":"local", "tool_root":os.environ.get("ASCEND_TOOLKIT_HOME", ""), "env_script":"/usr/local/Ascend/ascend-toolkit/set_env.sh" if os.name != 'nt' else ""},
        ]
        for candidate in candidates:
            existing = next((x for x in items if x.get("kind")==candidate["kind"] and x.get("mode")=="local"), None)
            if existing:
                # Never replace an explicitly configured RKNN Python with sys.executable.
                # Re-detect the user's saved environment, including failure transitions.
                checked = self.dependencies._detect_local_deploy_resource(
                    without_observations(self.dependencies._deploy_resource_runtime(existing)))
                checked.pop("api_key", None)
                if existing.get("secret_ref"):
                    checked["secret_ref"] = existing["secret_ref"]
                checked["updated_at"] = self.dependencies.now_iso()
                index = items.index(existing)
                items[index] = checked
                if checked.get("status") == "ready":
                    found.append(self.dependencies._deploy_resource_public(checked))
                continue
            chk = self.dependencies._detect_local_deploy_resource({**candidate, "id": uuid.uuid4().hex[:12], "created_at":self.dependencies.now_iso(), "updated_at":self.dependencies.now_iso()})
            if chk.get("status") == "ready":
                items.insert(0, chk)
                found.append(self.dependencies._deploy_resource_public(chk))
        with self.dependencies._DEPLOY_RESOURCES_WRITE_LOCK():
            # Explicit auto-detect is a bulk operation. Preserve configurations
            # edited during its slow SDK probes rather than restoring stale rows.
            latest = self.dependencies._load_saved_deploy_resources()
            for detected in items:
                before = next((x for x in original_items if x.get("id")==detected.get("id")), None)
                current = next((x for x in latest if x.get("id")==detected.get("id")), None)
                if before is None:
                    if current is None and detected.get("status")=="ready" and not any(
                        str(row.get("kind") or "")==str(detected.get("kind") or "")
                        and str(row.get("mode") or "local")=="local" for row in latest
                    ):
                        latest.insert(0, detected)
                elif (current is not None and detected != before and
                      resource_configuration_key(current)==resource_configuration_key(before) and
                      str(current.get("last_checked_at") or "")==str(before.get("last_checked_at") or "")):
                    latest[latest.index(current)] = detected
            self.dependencies._save_deploy_resources(latest)
        # A configuration changed while probing must not be reported as one of
        # this request's successful registrations/detections.
        found_ids = {str(row.get("id") or "") for row in found}
        accepted_found = [self.dependencies._deploy_resource_public(row) for row in latest
                          if str(row.get("id") or "") in found_ids
                          and row.get("status") == "ready"
                          and any(str(row.get("last_checked_at") or "") == str(candidate.get("last_checked_at") or "")
                                  for candidate in found if candidate.get("id") == row.get("id"))]
        return {"ok": True, "found": accepted_found, "items": self.dependencies._builtin_deploy_resources() + latest}

    _CONVERSION_SOURCE_SUFFIXES = frozenset({
        ".pt", ".pth", ".onnx", ".pdparams", ".pdmodel", ".pdiparams",
        ".engine", ".bmodel", ".om",
    })

    @staticmethod
    def _is_external_version(version: Mapping[str, Any]) -> bool:
        from .model_provenance import is_external_version
        return is_external_version(version)

    def _project_publication_statuses(self, project_id: str):
        try:
            from .external_algorithm_publish import ExternalPublicationRepository
            repository = ExternalPublicationRepository(Path(self.dependencies.DATA_DIR()), read_only=True)
            return repository.publication_statuses(project_id)
        except Exception:
            return None

    def _selected_publication_status(self, project_id: str, algorithm_id: str, version_id: str):
        try:
            from .external_algorithm_publish import ExternalPublicationRepository
            repository = ExternalPublicationRepository(Path(self.dependencies.DATA_DIR()), read_only=True)
            publication = repository.publication(project_id, algorithm_id, version_id)
        except Exception:
            return None
        return {(algorithm_id, version_id): publication.get("status") or "PENDING"} if publication else {}

    @staticmethod
    def _publication_facts(publications, algorithm_id: str, version: Mapping[str, Any]) -> Dict[str, str]:
        """Publication state comes from the formal publication repository."""
        if publications is None:
            return {"publication_status": "状态待核验", "publication_status_code": "UNKNOWN"}
        status = publications.get((algorithm_id, str(version.get("id") or "")))
        if not status:
            from .model_provenance import is_external_version
            if is_external_version(version):
                # A genuine 新畅联 import owns its remote identity already; it was
                # never a local version waiting for its first publication.
                return {"publication_status": "外部导入", "publication_status_code": "EXTERNAL_IMPORT"}
            # Local training with a readable publication store and no record is
            # simply not published yet (never "状态待核验").
            return {"publication_status": "未发布", "publication_status_code": "NOT_PUBLISHED"}
        status = str(status).upper()
        labels = {
            "PUBLISHED": "已发布", "PENDING": "发布中", "PUBLISHING": "发布中",
            "PARTIAL": "部分发布", "FAILED": "发布失败", "UNKNOWN": "状态待核验",
            "BLOCKED_CONFIG": "发布配置阻断",
        }
        return {
            "publication_status": labels.get(status, "状态待核验"),
            "publication_status_code": status,
        }

    @staticmethod
    def _blocked_source(code: str, message: str, action: str) -> Dict[str, str]:
        return {"blocked_code": code, "blocked_message": message, "blocked_action": action}

    @classmethod
    def _blocked_external_qualification(cls, code: str) -> Dict[str, Any]:
        mapping = {
            "EXTERNAL_PT_SECURITY_UNVERIFIED": (
                "新畅联 PT 缺少可信的安全验证状态（VERIFIED），不能仅凭 ready、文件存在、SHA 与大小视为已通过安全校验",
                "请在算法库重新下载/校验该权重，确认安全状态为 VERIFIED 并取得正式资格后重试。",
            ),
            "EXTERNAL_PT_NOT_ELIGIBLE": (
                "新畅联 PT 未取得正式训练/转换资格",
                "请重新完成该权重的安全校验与资格确认后重试。",
            ),
            "EXTERNAL_PT_SOURCE_CONFLICT": (
                "新畅联 PT 的来源权重记录与外部权重身份不一致",
                "请核对来源权重绑定并重新同步/校验该版本。",
            ),
            "EXTERNAL_PT_FILE_MISSING": (
                "该版本记录的 PT 文件不存在",
                "请重新下载/归档该 PT 后重试。",
            ),
            "EXTERNAL_PT_SIZE_MISMATCH": (
                "新畅联 PT 文件大小与安全校验记录不一致",
                "文件可能已被替换；请重新下载并校验该权重后重试。",
            ),
            "EXTERNAL_PT_DIGEST_MISMATCH": (
                "新畅联 PT 文件 SHA256 与安全校验记录不一致",
                "文件可能已被替换；请重新下载并完成安全校验后重试。",
            ),
            "EXTERNAL_PT_NOT_READY": (
                "新畅联 PT 尚未下载或尚未通过平台安全校验",
                "请在算法库打开该版本，完成权重下载与安全校验后重试。",
            ),
        }
        message, action = mapping.get(
            code,
            ("新畅联 PT 的安全/身份证据不完整", "请重新同步、下载并校验该权重后重试。"),
        )
        blocked_code = (
            "EXTERNAL_PT_SHA256_CHANGED" if code == "EXTERNAL_PT_DIGEST_MISMATCH"
            else code if code in mapping else "EXTERNAL_PT_NOT_VERIFIED"
        )
        return cls._blocked_source(blocked_code, message, action)

    @classmethod
    def _local_archive_identity(cls, version: Mapping[str, Any]) -> tuple[str, int, str, str]:
        """Return the archived SHA/size of the *selected* artifact.

        Never returns a freshly computed file hash. The fourth element is a
        conflict code: ``""`` when the identity is usable, ``"conflict"`` when the
        version records disagree about the selected artifact, ``"missing"`` when
        no trustworthy archive identity exists.
        """
        from .model_provenance import archive_row_for_source, selected_source_path

        selected = selected_source_path(version)
        matched = archive_row_for_source(version, selected)
        matched_sha = str((matched or {}).get("sha256") or "").strip().lower()
        try:
            matched_size = int((matched or {}).get("size_bytes") or 0)
        except (TypeError, ValueError):
            matched_size = 0
        evidence = version.get("model_origin_evidence")
        if isinstance(evidence, Mapping):
            sha = str(evidence.get("artifact_sha256") or "").strip().lower()
            try:
                size = int(evidence.get("artifact_size_bytes") or 0)
            except (TypeError, ValueError):
                size = 0
            if len(sha) == 64 and all(ch in "0123456789abcdef" for ch in sha) and size > 0:
                if matched and matched_sha and sha != matched_sha:
                    return "", 0, "", "conflict"
                return sha, size, "model_origin_evidence", ""
        sha = str(version.get("model_sha256") or "").strip().lower()
        try:
            size = int(version.get("model_size_bytes") or version.get("size_bytes") or 0)
        except (TypeError, ValueError):
            size = 0
        if len(sha) == 64 and all(ch in "0123456789abcdef" for ch in sha) and size > 0:
            if matched and matched_sha and sha != matched_sha:
                return "", 0, "", "conflict"
            return sha, size, "version_model_digest", ""
        if matched and matched_sha and matched_size > 0:
            return matched_sha, matched_size, "verified_models", ""
        return "", 0, "", "missing"

    @classmethod
    def _conversion_source_qualified(cls, version: Mapping[str, Any]) -> bool:
        """Local source qualification, independent from file digest integrity.

        A recorded SHA/size only proves which bytes a file should have; it never
        proves that the file came from a formal training archive. Qualification
        therefore requires trusted archive evidence or a provable legacy archive
        binding, and a digest must never be consumed as a substitute for either.
        External PT qualification is a separate branch.
        """
        from .model_provenance import has_formal_archive_binding, has_local_training_evidence

        return bool(
            has_local_training_evidence(version) or has_formal_archive_binding(version)
        )

    @classmethod
    def _legacy_local_qualification(cls, version: Mapping[str, Any]) -> Dict[str, str]:
        """Qualify a pre-migration local row that has no archive digest.

        Missing ``model_origin`` alone must never buy the compatibility branch: a
        bare file path cannot prove that the file is a formal training archive
        output. The version must still bind a successful archive task, its frozen
        snapshot, the agreed lineage and an archived output row for the selected
        file. External PT qualification is owned by a different branch.
        """
        from .model_provenance import (
            archive_row_for_source, has_formal_archive_binding, selected_source_path,
        )

        if not has_formal_archive_binding(version):
            return cls._blocked_source(
                "MODEL_SOURCE_EVIDENCE_MISSING",
                "该版本只有模型文件，正式训练归档来源无法证明，不能进入兼容转换",
                "请从正式训练归档选择有效本地版本，或先恢复该版本的正式产物身份。",
            )
        if archive_row_for_source(version, selected_source_path(version)) is None:
            return cls._blocked_source(
                "MODEL_SOURCE_EVIDENCE_CONFLICT",
                "该版本记录的训练归档产物与所选模型文件无法对应，不能进入兼容转换",
                "请重新核对该版本的正式训练归档产物，修复来源证据后再重试转换。",
            )
        return cls._blocked_source("", "", "")

    @classmethod
    def _resolve_version_source(
        cls, version: Mapping[str, Any], *, verify_sha: bool = False,
    ) -> Dict[str, Any]:
        """Resolve a version's real conversion file through authoritative facts.

        Only a regular, non-empty, supported file may become a conversion source.
        An imported 新畅联 PT must also be downloaded, trusted and identity-bound;
        callers that are about to copy bytes pass ``verify_sha=True`` so the
        preflight and the formal create share the same SHA256 contract.
        """
        external = cls._is_external_version(version)
        legacy_qualification = False
        if external:
            from .version_retirement_preflight import external_pretrained_qualification

            qualified, code = external_pretrained_qualification(
                version, verify_digest=verify_sha,
            )
            if not qualified:
                return cls._blocked_external_qualification(code)
            expected_sha = str(version.get("pretrained_sha256") or "").strip().lower()
            try:
                expected_size = int(version.get("pretrained_size_bytes") or 0)
            except (TypeError, ValueError):
                expected_size = 0
        else:
            from .model_provenance import source_origin
            expected_sha, expected_size, identity_source, identity_conflict = (
                cls._local_archive_identity(version)
            )
            explicit_origin = str(version.get("model_origin") or "").strip().lower()
            if identity_conflict == "conflict":
                return cls._blocked_source(
                    "MODEL_SOURCE_EVIDENCE_CONFLICT",
                    "该版本记录的产物摘要与正式训练归档选中的原始产物不一致，不能进入可验证转换",
                    "请重新核对该版本的正式训练归档产物，修复来源证据后再重试转换。",
                )
            if (not cls._conversion_source_qualified(version)
                    and expected_sha and expected_size > 0):
                # A correct self-declared digest is not source evidence.
                return cls._blocked_source(
                    "MODEL_SOURCE_UNPROVEN",
                    "该版本声明了模型摘要，但缺少可信训练归档绑定（任务、Snapshot、血缘与归档产物），不能取得本地转换资格",
                    "请从正式训练归档选择有效本地版本，或先完成来源审计与修复后重试。",
                )
            if not expected_sha or expected_size <= 0:
                if explicit_origin or version.get("model_origin_evidence"):
                    return cls._blocked_source(
                        "MODEL_SOURCE_EVIDENCE_MISSING",
                        "本地模型缺少正式训练归档的产物 SHA256/大小，不能进入可验证转换",
                        "请从正式训练归档选择有效本地版本，或先恢复该版本的正式产物身份。",
                    )
                # Pre-existing legacy rows without the newer origin fields may
                # only keep the historical local file path while their formal
                # archive binding is still provable; the qualification runs after
                # the file checks so path problems keep their own error code.
                legacy_qualification = True
                expected_sha, expected_size, identity_source = "", 0, "legacy_formal_archive"
            if source_origin(version) == "external_import":
                return cls._blocked_source(
                    "MODEL_SOURCE_CONFLICT",
                    "模型来源身份存在冲突，不能进入本地转换",
                    "请先完成来源审计并修复，再重试转换。",
                )
        fields = (("pretrained_model_path", "stored_path", "pretrained_path")
                  if external else ("stored_path", "best_path", "last_path", "pretrained_model_path"))
        raw = ""
        for field in fields:
            value = str(version.get(field) or "").strip()
            if value:
                raw = value
                break
        if not raw:
            return cls._blocked_source(
                "MODEL_PATH_EMPTY",
                "该版本没有记录可转换的模型文件",
                "请完成正式训练归档，或确认新畅联版本已下载权重后重试。",
            )
        path = Path(raw)
        if path.is_symlink():
            return cls._blocked_source(
                "MODEL_PATH_SYMLINK",
                "转换源不能是符号链接",
                "请将该版本产物归档为项目内的普通文件后重试。",
            )
        try:
            info = path.stat()
        except FileNotFoundError:
            return cls._blocked_source(
                "MODEL_FILE_MISSING",
                "该版本记录的模型文件不存在",
                "请重新归档/下载该版本产物，或从算法库重新选择有效版本。",
            )
        except OSError:
            return cls._blocked_source(
                "MODEL_FILE_UNREADABLE",
                "该版本记录的模型文件无法读取",
                "请检查项目模型目录权限与存储状态后重试。",
            )
        if not stat.S_ISREG(info.st_mode):
            return cls._blocked_source(
                "MODEL_PATH_NOT_FILE",
                "转换源路径不是普通文件",
                "请修正该版本产物路径，禁止使用目录或设备文件作为转换源。",
            )
        if int(info.st_size) <= 0:
            return cls._blocked_source(
                "MODEL_FILE_EMPTY",
                "转换源文件为空",
                "请重新归档/下载有效权重后重试。",
            )
        if path.suffix.lower() not in cls._CONVERSION_SOURCE_SUFFIXES:
            return cls._blocked_source(
                "MODEL_FORMAT_UNSUPPORTED",
                f"不支持的转换源格式：{path.suffix or '无后缀'}",
                "请选择受支持的 PT/ONNX/Paddle/引擎/BModel/OM 文件。",
            )
        if legacy_qualification:
            legacy = cls._legacy_local_qualification(version)
            if legacy["blocked_code"]:
                return legacy
        if external:
            if int(info.st_size) != expected_size:
                return cls._blocked_source(
                    "EXTERNAL_PT_SIZE_CHANGED",
                    "新畅联 PT 文件大小与安全校验记录不一致",
                    "文件可能已被替换；请重新下载并校验该权重后重试。",
                )
            if verify_sha:
                try:
                    digest = sha256_file(path)
                except OSError:
                    return cls._blocked_source(
                        "MODEL_FILE_UNREADABLE", "转换源文件无法计算 SHA256",
                        "请检查文件权限与存储状态后重试。",
                    )
                if digest != expected_sha:
                    return cls._blocked_source(
                        "EXTERNAL_PT_SHA256_CHANGED",
                        "新畅联 PT 文件 SHA256 与安全校验记录不一致",
                        "文件可能已被替换；请重新下载并完成安全校验后重试。",
                    )
        if not external:
            if expected_size and int(info.st_size) != expected_size:
                return cls._blocked_source(
                    "MODEL_LOCAL_SIZE_CHANGED",
                    "本地训练模型大小与正式训练归档不一致",
                    "请重新核验并归档该版本产物后重试。",
                )
            if verify_sha and expected_sha:
                try:
                    actual_sha = sha256_file(path)
                except OSError:
                    return cls._blocked_source(
                        "MODEL_FILE_UNREADABLE", "转换源文件无法计算 SHA256",
                        "请检查文件权限与存储状态后重试。",
                    )
                if actual_sha != expected_sha:
                    return cls._blocked_source(
                        "MODEL_LOCAL_SHA256_CHANGED",
                        "本地训练模型 SHA256 与正式训练归档不一致",
                        "请重新核验并归档该版本产物后重试。",
                    )
        return {
            "path": path.resolve(), "size_bytes": int(info.st_size),
            "suffix": path.suffix.lower(), "external": external,
            "expected_sha256": expected_sha, **cls._blocked_source("", "", ""),
        }

    @classmethod
    def _resolve_project_model_source(cls, model: Mapping[str, Any]) -> Dict[str, Any]:
        raw = str(model.get("path") or "").strip()
        if not raw:
            return cls._blocked_source(
                "MODEL_PATH_EMPTY", "项目模型没有记录文件路径",
                "请重新导入或归档该模型后重试。",
            )
        path = Path(raw)
        if path.is_symlink():
            return cls._blocked_source(
                "MODEL_PATH_SYMLINK", "转换源不能是符号链接",
                "请将该模型归档为项目内的普通文件后重试。",
            )
        try:
            info = path.stat()
        except FileNotFoundError:
            return cls._blocked_source(
                "MODEL_FILE_MISSING", "项目模型文件不存在",
                "请重新导入或归档该模型后重试。",
            )
        except OSError:
            return cls._blocked_source(
                "MODEL_FILE_UNREADABLE", "项目模型文件无法读取",
                "请检查模型目录权限与存储状态后重试。",
            )
        if not stat.S_ISREG(info.st_mode):
            return cls._blocked_source(
                "MODEL_PATH_NOT_FILE", "转换源路径不是普通文件",
                "请修正模型路径，禁止使用目录作为转换源。",
            )
        if int(info.st_size) <= 0:
            return cls._blocked_source(
                "MODEL_FILE_EMPTY", "项目模型文件为空",
                "请重新归档有效权重后重试。",
            )
        if path.suffix.lower() not in cls._CONVERSION_SOURCE_SUFFIXES:
            return cls._blocked_source(
                "MODEL_FORMAT_UNSUPPORTED", f"不支持的转换源格式：{path.suffix or '无后缀'}",
                "请选择受支持的 PT/ONNX/Paddle/引擎/BModel/OM 文件。",
            )
        return {
            "path": path.resolve(), "size_bytes": int(info.st_size),
            "suffix": path.suffix.lower(), "external": False,
            "expected_sha256": "", **cls._blocked_source("", "", ""),
        }

    @staticmethod
    def _source_size_mb(size_bytes: int) -> float:
        return round(int(size_bytes) / (1024 * 1024), 2)

    def _project_model_source_rows(self, models):
        items: List[Dict[str, Any]] = []
        blocked: List[Dict[str, Any]] = []
        for m in models:
            ext = "." + str(m.get("type") or "").strip().lower().lstrip(".")
            if ext not in self._CONVERSION_SOURCE_SUFFIXES:
                continue
            resolved = self._resolve_project_model_source(m)
            identity = f"model::{m.get('name')}"
            if resolved["blocked_code"]:
                blocked.append({
                    "id": identity, "kind": "project_model", "name": m.get("name"),
                    "label": m.get("name"), **resolved,
                })
                continue
            items.append({
                "id": identity, "kind": "project_model", "name": m.get("name"),
                "path": str(resolved["path"]), "type": resolved["suffix"].lstrip("."),
                "framework": m.get("framework"), "job_id": m.get("job_id"),
                "config_path": m.get("config_path"),
                "size_mb": self._source_size_mb(resolved["size_bytes"]),
                "label": m.get("name"),
            })
        return {"items": items, "blocked": blocked}

    def _version_source_row(self, a, v, publications):
        resolved = self._resolve_version_source(v, verify_sha=False)
        is_current = str(v.get("id") or "") == str(a.get("current_version_id") or "")
        identity = f"version::{a.get('id')}::{v.get('id')}"
        from .model_provenance import source_label, source_origin
        model_source = source_origin(v)
        source_facts = {
            "model_source": model_source,
            "model_source_label": source_label(v),
            "artifact_status": "已验证" if v.get("artifact_verified") is True else "待核验",
            **self._publication_facts(publications, str(a.get("id") or ""), v),
        }
        if resolved["blocked_code"]:
            return {
                "id": identity, "kind": "algorithm_version",
                "name": v.get("model_name") or v.get("version_name"),
                "algorithm_id": a.get("id"), "algorithm_name": a.get("name"),
                "version_id": v.get("id"), "version_name": v.get("version_name"),
                "is_current_version": is_current,
                "source_origin": (
                    "changlian_pretrained" if resolved.get("external") else "local_training"
                ),
                "qualification_status": "blocked",
                **source_facts,
                "label": f"{a.get('name')} / {v.get('version_name')}",
                **resolved,
            }
        p = resolved["path"]
        is_external = bool(resolved["external"])
        historical_pt = is_external and resolved["suffix"] == ".pt"
        current_suffix = "（当前）" if is_current else ""
        return {
            "id": identity, "kind": "algorithm_version",
            "name": v.get("model_name") or p.name,
            "path": str(p), "type": resolved["suffix"].lstrip("."),
            "framework": (v.get("report", {}) or {}).get("framework")
            or v.get("pretrained_framework")
            or ("ultralytics" if resolved["suffix"] == ".pt" else ""),
            "job_id": v.get("job_id", ""), "config_path": "",
            "size_mb": self._source_size_mb(resolved["size_bytes"]),
            "algorithm_id": a.get("id"), "algorithm_name": a.get("name"),
            "version_id": v.get("id"), "version_name": v.get("version_name"),
            "is_current_version": is_current,
            "source_origin": "changlian_pretrained" if is_external else "local_training",
            "qualification_status": "ready",
            **source_facts,
            "label": (
                f"{a.get('name')} / {v.get('version_name')}{current_suffix} / "
                f"{p.name}{' · 新畅联历史PT' if historical_pt else ''}"
            ),
        }

    def _deploy_source_catalog(self, project_id: str) -> Dict[str, Any]:
        result = self._project_model_source_rows(self.dependencies.list_models_internal(project_id))
        publications = self._project_publication_statuses(project_id)
        for algorithm in self.dependencies.list_algorithms_internal(project_id):
            current_id = str(algorithm.get("current_version_id") or "")
            for version in sorted(algorithm.get("versions") or (), key=lambda row: str(row.get("id")) != current_id):
                entry = self._version_source_row(algorithm, version, publications)
                result["blocked" if entry.get("blocked_code") else "items"].append(entry)
        return result

    def _deploy_source_models(self, project_id: str) -> List[Dict[str, Any]]:
        return self._deploy_source_catalog(project_id)["items"]

    def _hydrate_source_version(self, project_id: str, version):
        if not version.get("report") and (version.get("job_id") or version.get("stored_path")):
            try:
                path = Path(str(version["stored_path"])) if version.get("stored_path") else None
                report = self.dependencies.job_report(project_id, version.get("job_id") or "", path)
                if report:
                    return {**version, "report": report}
            except Exception:
                pass
        return version

    def _deploy_selected_algorithm_version(self, project_id: str, algorithm_id: str, version_id: str):
        self.dependencies.get_project(project_id)
        store = self.dependencies.algorithm_repository(project_id)
        # Indexed single-version SQL is the fast path. Only repositories that
        # do not expose that capability use selected-algorithm read_one; SQLite
        # index misses are authoritative 404s and never trigger a second read.
        # Neither branch may browse the project-wide source catalogue or every
        # project algorithm.
        direct = getattr(store, "conversion_source_version", None)
        if callable(direct):
            algorithm, version = direct(algorithm_id, version_id)
        else:
            selected = store.read_one(str(algorithm_id))
            version = next((v for v in (selected or {}).get("versions", [])
                            if str(v.get("id") or "") == str(version_id)), None)
            if version:
                algorithm = {"id": selected.get("id"), "name": selected.get("name"),
                             "current_version_id": selected.get("current_version_id")}
            else:
                algorithm, version = None, None
        if not version:
            return None, None
        if not algorithm.get("current_version_id"):
            # Older projects without an explicit current pointer still use the
            # original eligibility-based projection for this one algorithm.
            algorithm = project_current_version(store.read_one(algorithm_id) or algorithm)
        return algorithm, self._hydrate_source_version(project_id, version)

    def v39_deploy_source_models(self, project_id: str, *, source_id="", search="", offset=0, limit=None):
        self.dependencies._authorize_business_file_project(project_id)
        if not source_id and limit is None:
            return {"ok": True, **self._deploy_source_catalog(project_id)}
        if source_id.startswith("version::"):
            identity = source_id.split("::")
            if len(identity) != 3 or not identity[1] or not identity[2]:
                return {"ok": True, "items": [], "blocked": []}
            _, algorithm_id, version_id = identity
            algorithm, version = self._deploy_selected_algorithm_version(project_id, algorithm_id, version_id)
            if not version:
                return {"ok": True, "items": [], "blocked": []}
            publication = self._selected_publication_status(project_id, algorithm_id, version_id)
            entry = self._version_source_row(algorithm, version, publication)
            return {"ok": True, "items": [], "blocked": [entry]} if entry.get("blocked_code") else {
                "ok": True, "items": [entry], "blocked": [],
            }

        if source_id and not source_id.startswith("model::"):
            return {"ok": True, "items": [], "blocked": []}
        models = [model for model in self.dependencies.list_models_internal(project_id)
                  if "." + str(model.get("type") or "").strip().lower().lstrip(".") in self._CONVERSION_SOURCE_SUFFIXES]
        if source_id:
            matching_models = [model for model in models if f"model::{model.get('name')}" == source_id]
            return {"ok": True, **self._project_model_source_rows(matching_models)}

        term = search.strip().lower()
        models = [model for model in models if term in f"{model.get('name', '')} {model.get('framework', '')}".lower()]
        page_models = models[offset:offset + limit + 1]
        store = self.dependencies.algorithm_repository(project_id)
        versions = store.conversion_source_page(
            term, offset=max(0, offset - len(models)), limit=limit + 1 - len(page_models),
        ) if len(page_models) <= limit else []
        result = self._project_model_source_rows(page_models[:limit])
        if versions:
            publications = self._project_publication_statuses(project_id)
            for algorithm, version in versions[:max(0, limit - len(page_models))]:
                version = self._hydrate_source_version(project_id, version)
                entry = self._version_source_row(algorithm, version, publications)
                result["blocked" if entry.get("blocked_code") else "items"].append(entry)
        next_offset = offset + limit if len(page_models) + len(versions) > limit else None
        return {"ok": True, **result, "next_offset": next_offset}

    def _deploy_job_dir(self, project_id: str, job_id: str) -> Path:
        return self.dependencies.deploy_root(project_id)/"jobs"/job_id

    def _deploy_prepare_calibration(self, project_id: str, dataset_id: str, split: str, limit: int, dst: Path) -> int:
        dst.mkdir(parents=True, exist_ok=True)
        images=self.dependencies.load_images(project_id)
        selected=[]
        for im in images:
            if dataset_id and im.get("dataset_id","default") != dataset_id: continue
            if split and split != "all" and im.get("split","train") != split: continue
            src=self.dependencies.resolve_material_path(project_id,im)
            selected.append((src, im))
        if limit>0: selected=selected[:limit]
        for i,(src,im) in enumerate(selected):
            shutil.copy2(src,dst/f"{i:05d}_{self.dependencies.safe_filename(im.get('original_name') or src.name)}")
        return len(selected)

    def v39_resolve_conversion(self, project_id: str, payload: DeployJobReq):
        from platform_core.conversion_resource_detection import observe
        from platform_core.conversion_csc import csc_capabilities
        began=time.perf_counter()
        source=self.dependencies._resolve_deploy_source(project_id,payload.source_id)
        source_done=time.perf_counter()
        resource=observe(self._read_resource_for_observation(payload.resource_id)) if payload.resource_id else {}
        resource_done=time.perf_counter()
        result=self.dependencies._conversion_contract_for_source(project_id,source,resource,dict(payload.params or {}),payload.target,preview=True)
        if payload.target == "cambricon" and result.get("ready"):
            from .cambricon_runtime import require_source
            try:
                require_source(source)
            except ValueError as error:
                result.update(ready=False, status="not_convertible", errors=[str(error)])
        result['timings_ms']={'source_lookup':round((source_done-began)*1000,3),
            'resource_read':round((resource_done-source_done)*1000,3),
            'contract_resolution':round((time.perf_counter()-resource_done)*1000,3),
            'total':round((time.perf_counter()-began)*1000,3)}
        if result.get('ready') and resource and not resource.get('builtin') and (resource.get('detection') or {}).get('state') in {'not_checked','checking','expired','failed'}:
            result.update(ready=False,status='pending_detection',errors=['所选资源尚未完成有效检测，请检测该资源后重试'])
        result['resource_detection']=resource.get('detection') or {}
        result['csc_capabilities']=csc_capabilities(payload.target)
        return result

    def _write_deploy_job(self, project_id: str, job: Dict[str, Any]):
        jd=self._deploy_job_dir(project_id,job["id"]); jd.mkdir(parents=True,exist_ok=True); self.dependencies._write_job_json(jd/"job.json",job)

    def _read_deploy_job(self, project_id: str, job_id: str) -> Dict[str, Any]:
        jf=self._deploy_job_dir(project_id,job_id)/"job.json"
        if not jf.exists(): raise HTTPException(status_code=404,detail="转换任务不存在")
        return self._overlay_durable_deploy_job(self.dependencies.read_json(jf,{}))

    def _overlay_durable_deploy_job(self, job: Dict[str, Any]) -> Dict[str, Any]:
        result = dict(job or {})
        task_id = str(result.get("task_id") or "")
        repository = self.dependencies.shared_task_repository()
        durable = repository.get(task_id) if task_id else None
        if not durable or durable.kind is not TaskKind.MODEL_CONVERSION:
            return result
        truth = task_to_public(durable, repository)
        result.update(
            durable_status=durable.status.value,
            task_status=truth["status"],
            progress=truth["progress_percent"],
            stage=truth["phase"],
            current_item=truth["current_item"],
            priority=truth["priority"],
            queue_rank=truth["queue_rank"],
            resource_queue_position=truth["resource_queue_position"],
            resource_wait_reason=truth["resource_wait_reason"],
            worker_id=truth["worker_id"],
            lease_expires_at=truth["lease_expires_at"],
        )
        if durable.status is TaskStatus.QUEUED:
            result["status"] = "waiting_resource" if truth["status"] == "WAITING_RESOURCE" else "queued"
        elif durable.status in {TaskStatus.RUNNING, TaskStatus.CANCEL_REQUESTED}:
            result["status"] = "running"
        elif durable.status is TaskStatus.BLOCKED_BY_HARDWARE:
            result["status"] = "blocked_by_hardware"
        elif durable.status is TaskStatus.BLOCKED_BY_ENVIRONMENT:
            result["status"] = "blocked_by_environment"
        elif durable.status is TaskStatus.CANCELLED:
            result["status"] = "stopped"
        elif durable.status is TaskStatus.FAILED:
            result["status"] = "failed"
        elif durable.status is TaskStatus.PARTIAL_SUCCESS and str(job.get("status") or "").lower() == "candidate_ready":
            result["status"] = "candidate_ready"
        return result

    def _safe_extract_zip(self, zf: zipfile.ZipFile, dst: Path) -> None:
        """Extract zip while rejecting path traversal entries."""
        dst = dst.resolve()
        for member in zf.infolist():
            target = (dst / member.filename).resolve()
            try:
                target.relative_to(dst)
            except ValueError:
                raise RuntimeError(f"ZIP 包含非法路径：{member.filename}")
        zf.extractall(dst)

    def _sync_remote_deploy_job(self, project_id: str, job_id: str, admission=None):
        jd=self._deploy_job_dir(project_id,job_id); jf=jd/"job.json"; job=self.dependencies.read_json(jf,{})
        resource=self.dependencies._deploy_resource_by_id(str(job.get("resource_id") or "")); base=str(resource.get("base_url") or "").rstrip("/"); key=str(resource.get("api_key") or "")
        try:
            if str(job.get("status") or "").lower() in {"candidate_ready", "done", "blocked_by_hardware", "failed", "stopped", "cancelled"}:
                return
            if admission is None and all(self.dependencies._deploy_job_version_identity(job)):
                raise HTTPException(409, detail="版本转换缺少原远端发送预约")
            source_raw = str(job.get("source_path") or "").strip()
            source = Path(source_raw) if source_raw else None
            if source is None or not source.is_file():
                raise ValueError("远程转换源模型不存在或不是有效文件，请检查任务源文件")
            params = job.get("params") or {}
            rid=str(job.get("remote_job_id") or "")
            if not rid:
                # Persist the client-side identity before upload so reconnect or
                # crash recovery never submits a second remote conversion.
                rid=job_id
                job.update({"remote_job_id":rid,"remote_upload_attempted":True,"status":"running","stage":"上传到转换服务器","progress":5,"message":"正在上传源模型","updated_at":self.dependencies.now_iso()});self.dependencies._write_job_json(jf,job)
                # Path("") becomes "."; an absent optional config is not a file.
                config_raw = str(params.get("config_path") or "").strip()
                cfg = Path(config_raw).expanduser() if config_raw else None
                if cfg is not None and not cfg.is_file():
                    raise ValueError("远程转换配置文件不存在或不是有效文件，请检查 config_path")
                files={"source_model":(source.name,source.open("rb"),"application/octet-stream")}
                cfg_fp=None
                if cfg is not None: cfg_fp=cfg.open("rb"); files["config_file"]=(cfg.name,cfg_fp,"application/octet-stream")
                cal_dir=Path(job.get("calibration_dir") or "") if job.get("calibration_dir") else None
                cal_zip=None
                if cal_dir and cal_dir.exists():
                    cal_zip=jd/"calibration.zip"
                    with zipfile.ZipFile(cal_zip,"w",zipfile.ZIP_DEFLATED) as zf:
                        for p in cal_dir.rglob("*"):
                            if p.is_file(): zf.write(p,p.relative_to(cal_dir))
                    files["calibration_zip"]=(cal_zip.name,cal_zip.open("rb"),"application/zip")
                try:
                    if admission is not None:
                        self._record_conversion_effect(admission, "remote-send", job_id)
                    r=requests.post(base+"/api/deploy/convert",headers={"X-API-Key":key},files=files,data={"target":job.get("target"),"params_json":json.dumps(params,ensure_ascii=False),"source_trace_json":json.dumps(job.get("source_trace") or {},ensure_ascii=False),"client_job_id":rid},timeout=600)
                finally:
                    for v in files.values():
                        try:v[1].close()
                        except OSError:pass
                if not r.ok: raise RuntimeError(f"远程创建任务失败 HTTP {r.status_code}: {r.text[:1000]}")
                returned=r.json().get("job_id")
                if not returned:
                    raise RuntimeError("远端转换请求未返回任务 ID")
                if str(returned) != rid:
                    rid=str(returned)
                    job["remote_job_id"]=rid
                    job["remote_job_id_rebound"]=True
                job["stage"]="远程转换中"; job["progress"]=8;self.dependencies._write_job_json(jf,job)
            else:
                job.update({"remote_upload_attempted":True,"status":"running","stage":"远程转换中","progress":8,"updated_at":self.dependencies.now_iso()});self.dependencies._write_job_json(jf,job)
            while True:
                cur=self.dependencies.read_json(jf,{})
                if cur.get("cancel_requested"):
                    try:requests.post(base+f"/api/deploy/jobs/{rid}/stop",headers={"X-API-Key":key},timeout=10)
                    except:pass
                    cur.update(status="stopped",stage="已停止",message="用户停止",updated_at=self.dependencies.now_iso());self.dependencies._write_job_json(jf,cur);return
                rr=requests.get(base+f"/api/deploy/jobs/{rid}",headers={"X-API-Key":key},timeout=15)
                if not rr.ok: raise RuntimeError(f"同步远程任务失败：{rr.text[:800]}")
                remote=rr.json()
                lr=requests.get(base+f"/api/deploy/jobs/{rid}/log",headers={"X-API-Key":key},timeout=15)
                if lr.ok:(jd/"convert.log").write_text(lr.text,encoding="utf-8",errors="ignore")
                cur=self.dependencies.read_json(jf,{})
                if remote.get("status") == "candidate_ready":
                    cur.update(stage=remote.get("stage",cur.get("stage")),progress=remote.get("progress",cur.get("progress",0)),message=remote.get("message",cur.get("message")),error="",updated_at=self.dependencies.now_iso(),remote_status=remote)
                else:
                    diagnostic_fields = {key: remote[key] for key in ("error_code", "solution")
                                         if key in remote}
                    remote_public = {key: value for key, value in remote.items()
                                     if key not in {"sophon_failure_diagnostic",
                                                    "sophon_quality_warning"}}
                    cur.update(status=remote.get("status",cur.get("status")),stage=remote.get("stage",cur.get("stage")),progress=remote.get("progress",cur.get("progress",0)),message=remote.get("message",cur.get("message")),error=remote.get("error",""),updated_at=self.dependencies.now_iso(),remote_status=remote_public, **diagnostic_fields)
                    if (str(remote.get("status") or "").lower() == "failed"
                            or "sophon_failure_diagnostic" in remote):
                        from platform_core.deployment.sophon_remote_diagnostic import (
                            validate_remote_failure_diagnostic,
                        )
                        validated = validate_remote_failure_diagnostic(
                            remote, expected_job_id=rid)
                        if validated is not None and str(remote.get("status") or "").lower() == "failed":
                            cur["sophon_failure_diagnostic"] = validated["diagnostic"]
                            if validated["quality_warning"] is not None:
                                cur["sophon_quality_warning"] = validated["quality_warning"]
                            else:
                                cur.pop("sophon_quality_warning", None)
                        else:
                            cur.pop("sophon_failure_diagnostic", None)
                            cur.pop("sophon_quality_warning", None)
                self.dependencies._write_job_json(jf,cur)
                if remote.get("status") in {"done","failed","stopped","candidate_ready"}: break
                time.sleep(2)
            cur=self.dependencies.read_json(jf,{})
            if str(remote.get("status") or "").lower()=="candidate_ready":
                zr=requests.get(base+f"/api/deploy/jobs/{rid}/artifacts.zip",headers={"X-API-Key":key},timeout=600)
                if not zr.ok: raise RuntimeError("远程候选已生成，但候选证据下载失败："+zr.text[:800])
                from platform_core.remote_conversion_runtime import validate_remote_candidate_artifacts
                import tempfile
                with tempfile.TemporaryDirectory(prefix="remote-candidate-",dir=jd) as temporary:
                    staged=Path(temporary)
                    zp=jd/"remote_artifacts.zip";zp.write_bytes(zr.content)
                    try:
                        with zipfile.ZipFile(zp,"r") as zf:self._safe_extract_zip(zf,staged)
                    finally:
                        zp.unlink(missing_ok=True)
                    public,_=validate_remote_candidate_artifacts(staged,cur,expected_job_id=rid,remote=remote)
                    ad=jd/"artifacts";ad.mkdir(exist_ok=True)
                    for p in staged.rglob("*"):
                        if p.is_file():
                            target=ad/p.relative_to(staged);target.parent.mkdir(parents=True,exist_ok=True)
                            os.replace(p,target)
                outputs=[]
                for p in (jd/"artifacts").rglob("*"):
                    if p.is_file():
                        outputs.append({"name":p.name,"path":str(p),"rel":p.relative_to(jd).as_posix(),
                                        "size_mb":round(p.stat().st_size/1024/1024,3),
                                        "size_bytes":p.stat().st_size,"sha256":sha256_file(p)})
                received_at=datetime.now(timezone.utc).isoformat()
                cur.update(status="candidate_ready",progress=100,stage=remote.get("stage") or "候选已生成",
                           message=remote.get("message") or "候选已生成 · 数值对照有差异",
                           error="",error_code="",solution="",
                           conversion_status="candidate_ready",validation_status="candidate_unverified",
                           hardware_verified=False,runtime_verified=False,
                           sophon_quality_warning=public["quality_warning"],sophon_candidate=public,
                           outputs=outputs,finished_at=received_at,conversion_finished_at=received_at,
                           manifest_path="",manifest_digest="",manifest_integrity={},
                           updated_at=self.dependencies.now_iso())
                self.dependencies._write_job_json(jf,cur)
            elif cur.get("status")=="done":
                zr=requests.get(base+f"/api/deploy/jobs/{rid}/artifacts.zip",headers={"X-API-Key":key},timeout=600)
                if not zr.ok: raise RuntimeError("远程转换完成，但部署产物下载失败："+zr.text[:800])
                zp=jd/"remote_artifacts.zip";zp.write_bytes(zr.content);ad=jd/"artifacts";ad.mkdir(exist_ok=True)
                with zipfile.ZipFile(zp,"r") as zf:self._safe_extract_zip(zf,ad)
                outputs=[]
                for p in ad.rglob("*"):
                    if p.is_file():
                        outputs.append({"name":p.name,"path":str(p),"rel":p.relative_to(jd).as_posix(),
                                        "size_mb":round(p.stat().st_size/1024/1024,3),
                                        "size_bytes":p.stat().st_size,"sha256":sha256_file(p)})
                # Local receipt has an explicit timezone and is not a fabricated
                # remote-worker completion event.
                received_at=datetime.now(timezone.utc).isoformat()
                manifest_path=ad/"manifest.json"
                cur.update(outputs=outputs,finished_at=received_at,conversion_finished_at=received_at,
                           conversion_completion_source="local_artifact_receipt_utc",
                           manifest_path=str(manifest_path) if manifest_path.is_file() else "",
                           message="远程转换完成，部署产物已拉回平台",progress=100)
                self.dependencies._write_job_json(jf,cur)
                request_external_auto_publish_for_conversion_if_enabled(
                    data_dir=self.dependencies.DATA_DIR(), project_id=project_id, conversion_job=cur,
                )
            if admission is not None and remote.get("status") in {"done", "failed", "stopped", "candidate_ready"}:
                receipt = self.dependencies.read_json(jf, {})
                if receipt.get("remote_job_id") == rid and receipt.get("status") == remote.get("status"):
                    proof = {"remote_job_id": rid, "remote_status": remote["status"]}
                    self._record_conversion_effect(admission, "remote-send", job_id, observation=proof)
                    self._finish_conversion_admission(admission, job_id, proof)
        except Exception as e:
            cur=self.dependencies.read_json(jf,job);cur.update(status="failed",stage="转换失败",message=str(e),error=str(e),finished_at=self.dependencies.now_iso(),updated_at=self.dependencies.now_iso());self.dependencies._write_job_json(jf,cur)
            with (jd/"convert.log").open("a",encoding="utf-8",errors="ignore") as f:f.write(f"\n[{self.dependencies.now_iso()}] 远程转换失败：{e}\n")
        finally:
            self.dependencies.DEPLOY_REMOTE_THREADS().pop(job_id,None)

    def v39_create_deploy_job(self, project_id: str, payload: DeployJobReq, *, diagnostic_files=None, actor_id: str = ""):
        if payload.sophon_quality_confirmation is not None:
            if diagnostic_files is not None:
                raise HTTPException(status_code=422, detail="人工确认续转不接受诊断图片")
            return self._create_sophon_quality_continuation(project_id, payload)
        return self._create_deploy_job_idempotent(project_id, payload, diagnostic_files=diagnostic_files, actor_id=actor_id)

    def _create_deploy_job_idempotent(self, project_id: str, payload: DeployJobReq, *, diagnostic_files=None, actor_id: str = ""):
        if not payload.request_id:
            return self._v39_create_deploy_job_with_version_fence(project_id, payload)
        job_id = self._deploy_request_job_id(project_id, payload.request_id)
        request_identity = self._deploy_request_identity(payload)
        locks = self.dependencies.DATA_DIR() / "task_runtime" / "conversion_create_locks"
        locks.mkdir(parents=True, exist_ok=True)
        try:
            # Only the same idempotency key is serialized. Other conversions do not
            # contend for this lock; persistent jobs remain the single source of truth.
            with FileLock(str(locks / f"{job_id}.lock"), timeout=30):
                job_path = self._deploy_job_dir(project_id, job_id)
                closure = self._read_conversion_record(project_id, "request-closures", job_id)
                if closure["state"] == "corrupt":
                    raise HTTPException(status_code=409, detail={
                        "code": "CONVERSION_REQUEST_CLOSURE_CORRUPT",
                        "message": "转换申请关闭记录损坏，禁止重新创建",
                    })
                has_job = (job_path / "job.json").exists()
                if closure["state"] == "valid" and has_job:
                    raise HTTPException(status_code=409, detail={
                        "code": "CONVERSION_REQUEST_EVIDENCE_CONFLICT",
                        "message": "转换任务记录与关闭记录同时存在，禁止继续创建",
                    })
                if closure["state"] == "valid":
                    self._validate_closed_conversion_evidence(
                        project_id, job_id, payload.request_id, closure["value"], job_path=job_path)
                    raise HTTPException(status_code=409, detail={
                        "code": "CONVERSION_REQUEST_CLOSED",
                        "message": "原转换申请已正式关闭，不能继续创建",
                    })
                registration = self._read_conversion_record(project_id, "request-registrations", job_id)
                if registration["state"] == "corrupt":
                    raise HTTPException(status_code=409, detail={
                        "code": "CONVERSION_REQUEST_REGISTRATION_CORRUPT",
                        "message": "转换申请登记记录损坏，禁止继续提交",
                    })
                if registration["state"] == "valid":
                    registered = registration["value"]
                    if (registered.get("project_id") != project_id
                            or registered.get("request_id") != payload.request_id
                            or registered.get("request_identity") != request_identity):
                        raise HTTPException(status_code=409, detail={
                            "code": "CONVERSION_REQUEST_IDENTITY_CONFLICT",
                            "message": "转换申请登记与原请求内容不一致",
                        })
                    if actor_id and registered.get("actor_id") != actor_id:
                        raise HTTPException(status_code=409, detail={
                            "code": "CONVERSION_REQUEST_NOT_OWNER",
                            "message": "转换申请不属于当前登录账号",
                        })
                if has_job:
                    previous = self.dependencies.read_json(job_path / "job.json", {})
                    if (previous.get("project_id") != project_id or
                            previous.get("request_id") != payload.request_id or
                            previous.get("request_identity") != request_identity):
                        raise HTTPException(status_code=409, detail="转换请求 ID 已绑定不同内容，不可重复提交")
                    self._reconcile_conversion_admission(project_id, previous)
                    return {"ok": True, "job": self._read_deploy_job(project_id, job_id), "idempotent": True}
                if job_path.exists():
                    # A crash may leave source/calibration files without a durable
                    # receipt. A request with no durable task and only an ACTIVE
                    # pre-task admission can be released as not_applied and rebuilt;
                    # any real job/task evidence stays ambiguous.
                    if not self._recover_orphan_conversion_admission(
                        project_id, payload.source_id, job_id,
                    ):
                        raise HTTPException(
                            status_code=409,
                            detail="转换请求存在未确认的受理记录或任务，请按原请求 ID 查询结果，不能静默重建",
                        )
                    try:
                        shutil.rmtree(job_path)
                    except OSError as error:
                        raise HTTPException(
                            status_code=409,
                            detail="转换请求的未完成准备目录无法安全清理，请检查项目存储后重试",
                        ) from error
                try:
                    if diagnostic_files is not None:
                        return self._v39_create_deploy_job_with_version_fence(
                            project_id, payload, diagnostic_files=diagnostic_files)
                    return self._v39_create_deploy_job_with_version_fence(project_id, payload)
                except Exception:
                    # Compensation stays inside the same request-id lock. A
                    # retry can only start after this cleanup; a late cleanup
                    # can never delete a directory the retry now owns.
                    try:
                        path = self._deploy_job_dir(project_id, job_id)
                        if (not (path / "job.json").exists()
                                and self._recover_orphan_conversion_admission(
                                    project_id, payload.source_id, job_id,
                                )):
                            shutil.rmtree(path, ignore_errors=True)
                    except Exception:
                        pass
                    raise
        except Timeout as error:
            raise PlatformError(
                code="CONVERSION_CREATE_IN_PROGRESS", status_code=409,
                message="相同转换请求正在创建，请按请求 ID 查询结果",
                detail=payload.request_id, solution="请保留原请求 ID，不要换一个 ID 重复提交。",
            ) from error

    @staticmethod
    def _conversion_record_path(root: Path, job_id: str, kind: str) -> Path:
        if kind not in {"request-registrations", "request-closures"}:
            raise ValueError("conversion record kind invalid")
        if not re.fullmatch(r"[0-9a-f]{24}", str(job_id or "")):
            raise ValueError("conversion job identity invalid")
        return root / kind / f"{job_id}.json"

    @staticmethod
    def _validate_conversion_record(value: Any, *, kind: str, project_id: str, job_id: str) -> bool:
        if not isinstance(value, Mapping):
            return False
        timestamp_key = "registered_at" if kind == "request-registrations" else "closed_at"
        required = {"schema", "project_id", "request_id", "job_id", "request_identity",
                    "source_id", "target", "resource_id", "actor_id", timestamp_key}
        if not required <= set(value):
            return False
        if kind == "request-registrations" and value.get("schema") != "conversion-request-registration-v1":
            return False
        if kind == "request-closures" and value.get("schema") != "conversion-request-closure-v1":
            return False
        for field in ("project_id", "request_id", "job_id", "request_identity",
                      "actor_id", timestamp_key):
            if not isinstance(value.get(field), str) or not value.get(field).strip():
                return False
        for field in ("source_id", "target", "resource_id"):
            if not isinstance(value.get(field), str):
                return False
        if value.get("project_id") != project_id or value.get("job_id") != job_id:
            return False
        if not re.fullmatch(r"[A-Za-z0-9_-]{12,80}", value.get("request_id", "")):
            return False
        if not re.fullmatch(r"[0-9a-f]{64}", value.get("request_identity", "")):
            return False
        return True

    def _conversion_record_root(self, project_id: str, job_id: str) -> Path:
        # Derive from the single job-directory owner so isolated overrides and
        # the production deploy_root always resolve to the same evidence tree.
        return self._deploy_job_dir(project_id, job_id).parent.parent

    def _read_conversion_record(self, project_id: str, kind: str, job_id: str) -> Dict[str, Any]:
        path = self._conversion_record_path(self._conversion_record_root(project_id, job_id), job_id, kind)
        if not path.exists():
            return {"state": "absent", "value": None, "path": path}
        if path.is_symlink() or not path.is_file():
            return {"state": "corrupt", "value": None, "path": path}
        try:
            raw = path.read_text(encoding="utf-8")
            value = json.loads(raw)
        except (OSError, ValueError, TypeError):
            return {"state": "corrupt", "value": None, "path": path}
        if not self._validate_conversion_record(value, kind=kind, project_id=project_id, job_id=job_id):
            return {"state": "corrupt", "value": None, "path": path}
        return {"state": "valid", "value": dict(value), "path": path}

    def _write_conversion_record(self, project_id: str, kind: str, job_id: str, record: Mapping[str, Any]) -> None:
        path = self._conversion_record_path(self._conversion_record_root(project_id, job_id), job_id, kind)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() or path.is_symlink():
            raise HTTPException(status_code=409, detail={
                "code": "CONVERSION_REQUEST_EVIDENCE_CONFLICT",
                "message": "转换申请证据已存在，不能覆盖",
            })
        temporary = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            payload = json.dumps(dict(record), ensure_ascii=False, indent=2, sort_keys=True)
            with temporary.open("x", encoding="utf-8") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        except OSError as error:
            raise HTTPException(status_code=500, detail={
                "code": "CONVERSION_REQUEST_RECORD_WRITE_FAILED",
                "message": "转换申请证据写入失败，原申请保持不变",
            }) from error
        finally:
            try:
                if temporary.exists():
                    temporary.unlink()
            except OSError:
                pass

    def _conversion_task_exists(self, job_id: str) -> bool:
        try:
            return self.dependencies.shared_task_repository().get(job_id) is not None
        except Exception as error:
            raise HTTPException(status_code=409, detail={
                "code": "CONVERSION_REQUEST_EVIDENCE_UNREADABLE",
                "message": "无法核实转换任务证据，暂不能继续",
            }) from error

    def _project_conversion_admission_rows(self, project_id: str, job_id: str) -> list[dict[str, Any]]:
        from .algorithm_repository import open_retirement_mutation_store
        path = self.dependencies.DATA_DIR() / "projects" / project_id / "algorithms.json"
        owner = f"conversion-admission:{job_id}"
        try:
            algorithms = self.dependencies.list_algorithms_internal(project_id)
            algorithm_ids = [
                str(row.get("id") or "") for row in algorithms
                if isinstance(row, Mapping) and str(row.get("id") or "")
            ]
            retirement, scope = open_retirement_mutation_store(path)
            rows: list[dict[str, Any]] = []
            for algorithm_id in algorithm_ids:
                rows.extend(
                    candidate for candidate in retirement.reservation_list(
                        **scope, algorithm_id=algorithm_id, unresolved_only=False,
                    )
                    if str(candidate.get("owner") or "") == owner
                )
            return rows
        except Exception as error:
            raise HTTPException(status_code=409, detail={
                "code": "CONVERSION_REQUEST_EVIDENCE_UNREADABLE",
                "message": "无法核实转换受理预约证据，暂不能继续",
            }) from error

    def _ensure_conversion_registration_locked(
        self, project_id: str, job_id: str, request_id: str, request_identity: str, actor_id: str,
        *, job_exists: bool, job_dir_exists: bool,
        source_id: str = "", target: str = "", resource_id: str = "",
    ) -> Dict[str, Any]:
        existing = self._read_conversion_record(project_id, "request-registrations", job_id)
        if existing["state"] == "corrupt":
            raise HTTPException(status_code=409, detail={
                "code": "CONVERSION_REQUEST_REGISTRATION_CORRUPT",
                "message": "转换申请登记记录损坏，禁止继续提交",
            })
        if existing["state"] == "valid":
            value = existing["value"]
            if (value.get("project_id") != project_id or value.get("request_id") != request_id
                    or value.get("request_identity") != request_identity):
                raise HTTPException(status_code=409, detail={
                    "code": "CONVERSION_REQUEST_IDENTITY_CONFLICT",
                    "message": "转换申请登记与原请求内容不一致",
                })
            if value.get("actor_id") != actor_id:
                raise HTTPException(status_code=409, detail={
                    "code": "CONVERSION_REQUEST_NOT_OWNER",
                    "message": "转换申请不属于当前登录账号",
                })
            return value
        if not actor_id:
            return {}
        if job_exists or job_dir_exists or self._conversion_task_exists(job_id):
            # Historical/partial conversion evidence cannot be claimed by a new actor.
            return {}
        if self._project_conversion_admission_rows(project_id, job_id):
            return {}
        record = {
            "schema": "conversion-request-registration-v1",
            "project_id": project_id,
            "request_id": request_id,
            "job_id": job_id,
            "request_identity": request_identity,
            "source_id": str(source_id or ""),
            "target": str(target or ""),
            "resource_id": str(resource_id or ""),
            "actor_id": actor_id,
            "registered_at": self.dependencies.now_iso(),
        }
        self._write_conversion_record(project_id, "request-registrations", job_id, record)
        return record

    def v39_register_conversion_request(self, project_id: str, payload: DeployJobReq, *, actor_id: str):
        if not str(actor_id or "").strip():
            raise HTTPException(status_code=401, detail={
                "code": "AUTH_REQUIRED", "message": "请先登录平台后登记转换申请",
            })
        if payload.sophon_quality_confirmation is not None:
            raise HTTPException(status_code=409, detail={
                "code": "CONVERSION_REQUEST_CLOSE_UNSUPPORTED",
                "message": "该转换链路使用专用受理合同，不开放普通申请登记",
            })
        self.dependencies.get_project(project_id)
        if not payload.request_id:
            raise HTTPException(status_code=422, detail="转换申请登记需要请求 ID")
        job_id = self._deploy_request_job_id(project_id, payload.request_id)
        request_identity = self._deploy_request_identity(payload)
        locks = self.dependencies.DATA_DIR() / "task_runtime" / "conversion_create_locks"
        locks.mkdir(parents=True, exist_ok=True)
        try:
            with FileLock(str(locks / f"{job_id}.lock"), timeout=30):
                job_path = self._deploy_job_dir(project_id, job_id)
                closure = self._read_conversion_record(project_id, "request-closures", job_id)
                if closure["state"] == "corrupt":
                    raise HTTPException(status_code=409, detail={
                        "code": "CONVERSION_REQUEST_CLOSURE_CORRUPT",
                        "message": "转换申请关闭记录损坏，禁止继续登记",
                    })
                has_job = (job_path / "job.json").exists()
                if closure["state"] == "valid" and has_job:
                    raise HTTPException(status_code=409, detail={
                        "code": "CONVERSION_REQUEST_EVIDENCE_CONFLICT",
                        "message": "转换任务记录与关闭记录同时存在",
                    })
                if closure["state"] == "valid":
                    self._validate_closed_conversion_evidence(
                        project_id, job_id, payload.request_id, closure["value"], job_path=job_path)
                    raise HTTPException(status_code=409, detail={
                        "code": "CONVERSION_REQUEST_CLOSED",
                        "message": "原转换申请已正式关闭",
                    })
                existing = self._read_conversion_record(project_id, "request-registrations", job_id)
                if existing["state"] == "corrupt":
                    raise HTTPException(status_code=409, detail={
                        "code": "CONVERSION_REQUEST_REGISTRATION_CORRUPT",
                        "message": "转换申请登记记录损坏，禁止继续登记",
                    })
                if existing["state"] == "valid":
                    record = self._ensure_conversion_registration_locked(
                        project_id, job_id, payload.request_id, request_identity, actor_id,
                        job_exists=has_job, job_dir_exists=job_path.exists(),
                        source_id=payload.source_id, target=payload.target, resource_id=payload.resource_id,
                    )
                    return {"ok": True, "state": "existing", "project_id": project_id,
                            "request_id": payload.request_id,
                            "request_identity": record["request_identity"]}
                if (has_job or job_path.exists() or self._conversion_task_exists(job_id)
                        or self._project_conversion_admission_rows(project_id, job_id)):
                    raise HTTPException(status_code=409, detail={
                        "code": "CONVERSION_REQUEST_HISTORICAL_UNBOUND",
                        "message": "该请求已有历史业务证据但缺少申请人登记，不能事后认领",
                    })
                record = {
                    "schema": "conversion-request-registration-v1",
                    "project_id": project_id,
                    "request_id": payload.request_id,
                    "job_id": job_id,
                    "request_identity": request_identity,
                    "source_id": str(payload.source_id or ""),
                    "target": str(payload.target or ""),
                    "resource_id": str(payload.resource_id or ""),
                    "actor_id": actor_id,
                    "registered_at": self.dependencies.now_iso(),
                }
                self._write_conversion_record(project_id, "request-registrations", job_id, record)
                return {"ok": True, "state": "registered", "project_id": project_id,
                        "request_id": payload.request_id,
                        "request_identity": request_identity}
        except Timeout as error:
            raise PlatformError(
                code="CONVERSION_CREATE_IN_PROGRESS", status_code=409,
                message="相同转换申请正在处理，请稍后按原请求核验",
                detail=payload.request_id, solution="请保留原请求 ID，不要更换编号。",
            ) from error

    def _validate_closed_conversion_evidence(
        self, project_id: str, job_id: str, request_id: str, closure: Mapping[str, Any],
        *, job_path: Path | None = None,
    ) -> Dict[str, Any]:
        path = Path(job_path) if job_path is not None else self._deploy_job_dir(project_id, job_id)
        if (path / "job.json").exists() or path.exists():
            raise HTTPException(status_code=409, detail={
                "code": "CONVERSION_REQUEST_EVIDENCE_CONFLICT",
                "message": "转换关闭记录与任务记录或准备目录同时存在，需核对原请求",
            })
        if self._conversion_task_exists(job_id):
            raise HTTPException(status_code=409, detail={
                "code": "CONVERSION_REQUEST_EVIDENCE_CONFLICT",
                "message": "转换关闭记录与正式任务同时存在，需核对原请求",
            })
        registration = self._read_conversion_record(project_id, "request-registrations", job_id)
        if registration["state"] == "corrupt":
            raise HTTPException(status_code=409, detail={
                "code": "CONVERSION_REQUEST_REGISTRATION_CORRUPT",
                "message": "转换申请登记记录损坏，需核对关闭证据",
            })
        if registration["state"] != "valid":
            raise HTTPException(status_code=409, detail={
                "code": "CONVERSION_REQUEST_EVIDENCE_CONFLICT",
                "message": "转换申请关闭记录缺少配套的申请人登记",
            })
        registered = registration["value"]
        if (registered.get("project_id") != project_id
                or closure.get("project_id") != project_id
                or registered.get("request_id") != request_id
                or closure.get("request_id") != request_id
                or registered.get("job_id") != job_id
                or closure.get("job_id") != job_id):
            raise HTTPException(status_code=409, detail={
                "code": "CONVERSION_REQUEST_EVIDENCE_CONFLICT",
                "message": "转换申请登记与关闭记录身份不一致",
            })
        if (registered.get("request_identity") != closure.get("request_identity")
                or registered.get("actor_id") != closure.get("actor_id")):
            raise HTTPException(status_code=409, detail={
                "code": "CONVERSION_REQUEST_EVIDENCE_CONFLICT",
                "message": "转换申请登记与关闭记录摘要或申请人身份不一致",
            })
        if self._project_conversion_admission_rows(project_id, job_id):
            raise HTTPException(status_code=409, detail={
                "code": "CONVERSION_REQUEST_EVIDENCE_CONFLICT",
                "message": "转换关闭记录与受理预约证据同时存在，需人工核对",
            })
        return registered

    def v39_close_conversion_request(self, project_id: str, request_id: str, payload: DeployJobReq, *, actor_id: str):
        if not str(actor_id or "").strip():
            raise HTTPException(status_code=401, detail={
                "code": "AUTH_REQUIRED", "message": "请先登录平台后关闭转换申请",
            })
        if payload.sophon_quality_confirmation is not None:
            raise HTTPException(status_code=409, detail={
                "code": "CONVERSION_REQUEST_CLOSE_UNSUPPORTED",
                "message": "该转换链路使用专用受理合同，不开放普通申请关闭",
            })
        if str(payload.request_id or "") != str(request_id or ""):
            raise HTTPException(status_code=422, detail="关闭请求 ID 与请求内容不一致")
        self.dependencies.get_project(project_id)
        job_id = self._deploy_request_job_id(project_id, request_id)
        request_identity = self._deploy_request_identity(payload)
        locks = self.dependencies.DATA_DIR() / "task_runtime" / "conversion_create_locks"
        locks.mkdir(parents=True, exist_ok=True)
        try:
            with FileLock(str(locks / f"{job_id}.lock"), timeout=30):
                job_path = self._deploy_job_dir(project_id, job_id)
                closure = self._read_conversion_record(project_id, "request-closures", job_id)
                if closure["state"] == "corrupt":
                    raise HTTPException(status_code=409, detail={
                        "code": "CONVERSION_REQUEST_CLOSURE_CORRUPT",
                        "message": "转换申请关闭记录损坏，禁止继续处理",
                    })
                job_file = job_path / "job.json"
                has_job = job_file.exists()
                if closure["state"] == "valid" and has_job:
                    raise HTTPException(status_code=409, detail={
                        "code": "CONVERSION_REQUEST_EVIDENCE_CONFLICT",
                        "message": "转换任务记录与关闭记录同时存在，需人工核对",
                    })
                if closure["state"] == "valid":
                    value = closure["value"]
                    if (value.get("project_id") != project_id or value.get("request_id") != request_id
                            or value.get("job_id") != job_id):
                        raise HTTPException(status_code=409, detail={
                            "code": "CONVERSION_REQUEST_IDENTITY_CONFLICT",
                            "message": "关闭记录身份与原请求不一致",
                        })
                    if value.get("request_identity") != request_identity:
                        raise HTTPException(status_code=409, detail={
                            "code": "CONVERSION_REQUEST_IDENTITY_CONFLICT",
                            "message": "关闭请求内容与原申请不一致",
                        })
                    if value.get("actor_id") != actor_id:
                        raise HTTPException(status_code=409, detail={
                            "code": "CONVERSION_REQUEST_NOT_OWNER",
                            "message": "原转换申请不属于当前登录账号",
                        })
                    self._validate_closed_conversion_evidence(
                        project_id, job_id, request_id, value, job_path=job_path)
                    return {"ok": True, "state": "closed", "closed": True, "idempotent": True}
                if has_job:
                    try:
                        previous = self.dependencies.read_json(job_file, {})
                    except Exception as error:
                        raise HTTPException(status_code=409, detail={
                            "code": "CONVERSION_REQUEST_EVIDENCE_UNREADABLE",
                            "message": "原转换任务记录不可读取",
                        }) from error
                    if (not isinstance(previous, Mapping) or previous.get("project_id") != project_id
                            or previous.get("request_id") != request_id):
                        raise HTTPException(status_code=409, detail={
                            "code": "CONVERSION_REQUEST_IDENTITY_CONFLICT",
                            "message": "原转换任务记录与请求身份不一致",
                        })
                    stored_identity = str(previous.get("request_identity") or "")
                    if stored_identity and stored_identity != request_identity:
                        raise HTTPException(status_code=409, detail={
                            "code": "CONVERSION_REQUEST_IDENTITY_CONFLICT",
                            "message": "关闭请求内容与原任务申请不一致",
                        })
                    self._reconcile_conversion_admission(project_id, previous)
                    return {"ok": True, "state": "created", "closed": False, "found": True,
                            "job": self._read_deploy_job(project_id, job_id)}
                registration = self._read_conversion_record(project_id, "request-registrations", job_id)
                if registration["state"] == "corrupt":
                    raise HTTPException(status_code=409, detail={
                        "code": "CONVERSION_REQUEST_REGISTRATION_CORRUPT",
                        "message": "转换申请登记记录损坏，不能解除",
                    })
                if registration["state"] == "absent":
                    raise HTTPException(status_code=409, detail={
                        "code": "CONVERSION_REQUEST_UNBOUND",
                        "message": "历史转换申请缺少正式申请人登记，只允许只读核验",
                    })
                registered = registration["value"]
                if (registered.get("project_id") != project_id or registered.get("request_id") != request_id
                        or registered.get("job_id") != job_id):
                    raise HTTPException(status_code=409, detail={
                        "code": "CONVERSION_REQUEST_IDENTITY_CONFLICT",
                        "message": "申请登记身份与请求不一致",
                    })
                if registered.get("request_identity") != request_identity:
                    raise HTTPException(status_code=409, detail={
                        "code": "CONVERSION_REQUEST_IDENTITY_CONFLICT",
                        "message": "关闭请求内容与原申请登记不一致",
                    })
                if registered.get("actor_id") != actor_id:
                    raise HTTPException(status_code=409, detail={
                        "code": "CONVERSION_REQUEST_NOT_OWNER",
                        "message": "原转换申请不属于当前登录账号",
                    })
                if self._conversion_task_exists(job_id) or job_path.exists():
                    raise HTTPException(status_code=409, detail={
                        "code": "CONVERSION_REQUEST_NOT_CLOSABLE",
                        "message": "存在未确认的转换准备证据或任务，不能解除原申请",
                    })
                if self._project_conversion_admission_rows(project_id, job_id):
                    raise HTTPException(status_code=409, detail={
                        "code": "CONVERSION_REQUEST_NOT_CLOSABLE",
                        "message": "存在转换受理预约证据，不能解除原申请",
                    })
                record = {
                    "schema": "conversion-request-closure-v1",
                    "project_id": project_id,
                    "request_id": request_id,
                    "job_id": job_id,
                    "request_identity": request_identity,
                    "source_id": str(payload.source_id or ""),
                    "target": str(payload.target or ""),
                    "resource_id": str(payload.resource_id or ""),
                    "actor_id": actor_id,
                    "closed_at": self.dependencies.now_iso(),
                }
                self._write_conversion_record(project_id, "request-closures", job_id, record)
                return {"ok": True, "state": "closed", "closed": True, "idempotent": False}
        except Timeout as error:
            raise PlatformError(
                code="CONVERSION_CREATE_IN_PROGRESS", status_code=409,
                message="相同转换申请正在处理，请稍后按原请求核验",
                detail=request_id, solution="请保留原请求 ID，不要更换编号。",
            ) from error

    def _deploy_request_job_id(self, project_id: str, request_id: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_-]{12,80}", str(request_id or "")):
            raise HTTPException(status_code=422, detail="转换请求 ID 格式不正确")
        return hashlib.sha256(f"conversion\x00{project_id}\x00{request_id}".encode("utf-8")).hexdigest()[:24]

    def _deploy_request_identity(self, payload: DeployJobReq) -> str:
        excluded = {"request_id"}
        if payload.sophon_quality_confirmation is None:
            excluded.add("sophon_quality_confirmation")
        canonical = payload.model_dump(mode="json", exclude=excluded)
        return hashlib.sha256(json.dumps(canonical, ensure_ascii=False, sort_keys=True,
            separators=(",", ":")).encode("utf-8")).hexdigest()

    @staticmethod
    def _sophon_clean_params(params: Mapping[str, Any] | None) -> dict:
        return {key: value for key, value in dict(params or {}).items()
                if key not in {"sophon_resume_onnx_from", "sophon_resume_bmodel_from",
                               "sophon_diagnostic_sha256"}}

    def _sophon_quality_context(self, project_id: str, original_job_id: str) -> dict:
        from platform_core.deployment import sophon_quality as quality
        from platform_core.deployment.sophon_checkpoint import CHECKPOINT

        if not isinstance(original_job_id, str) or not re.fullmatch(r"(?:[0-9a-f]{12}|[0-9a-f]{24})", original_job_id):
            raise HTTPException(status_code=422, detail="Sophon 人工续转需要原任务 ID")
        task = self.dependencies.shared_task_repository().get(original_job_id)
        if (task is None or task.project_id != project_id or task.kind is not TaskKind.MODEL_CONVERSION
                or task.status is not TaskStatus.FAILED or task.attempt < 1 or not task.result_ref):
            raise HTTPException(status_code=409, detail="没有同项目的已失败转换尝试可供人工确认续转")
        prior_dir = self._deploy_job_dir(project_id, original_job_id)
        prior_job = self._read_deploy_job(project_id, original_job_id)
        if (str(prior_job.get("target") or "").lower() != "sophon"
                or str(prior_job.get("status") or "").lower() != "failed"
                or prior_job.get("error_code") != "SOPHON_TRANSFORM_NUMERIC_FAILED"):
            raise HTTPException(status_code=409, detail="原任务不是可人工确认续转的算能质量对照失败")
        raw_exception = prior_job.get("quality_exception")
        if not isinstance(raw_exception, dict):
            raise HTTPException(status_code=409, detail="原任务缺少结构化质量异常证据，无法人工确认续转")
        try:
            exception = quality.validate_exception(raw_exception)
        except ValueError as error:
            raise HTTPException(status_code=409, detail=f"原任务质量异常证据无效：{error}") from error
        if (exception.get("original_job_id") != original_job_id
                or int(exception.get("attempt") or 0) != int(task.attempt)
                or exception.get("original_error_code") != "SOPHON_TRANSFORM_NUMERIC_FAILED"):
            raise HTTPException(status_code=409, detail="质量异常与原任务或尝试身份不一致")
        receipt = self.dependencies.shared_task_artifacts().read_json(
            original_job_id, task.result_ref, default={},
        )
        record = receipt.get("sophon_onnx_checkpoint") or {}
        checkpoint = prior_dir / "work" / CHECKPOINT
        if (receipt.get("job_id") != original_job_id or record.get("attempt") != task.attempt
                or not checkpoint.is_file() or checkpoint.is_symlink()
                or checkpoint.resolve() != prior_dir.resolve() / "work" / CHECKPOINT
                or checkpoint.stat().st_size > 262_144):
            raise HTTPException(status_code=409, detail="原任务缺少与本次尝试绑定的有效 ONNX 检查点")
        digest = sha256_file(checkpoint)
        if (record.get("sha256") != digest or record.get("size_bytes") != checkpoint.stat().st_size):
            raise HTTPException(status_code=409, detail="ONNX 检查点与原转换尝试的正式回执不匹配")
        try:
            evidence = json.loads(checkpoint.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise HTTPException(status_code=409, detail="ONNX 检查点无法读取") from error
        identity = evidence.get("identity") if isinstance(evidence, dict) else None
        if (not isinstance(identity, dict)
                or evidence.get("job_id") != original_job_id or evidence.get("attempt") != task.attempt
                or identity.get("project_id") != project_id
                or identity.get("source_id") != prior_job.get("source_id")
                or identity.get("resource_id") != prior_job.get("resource_id")
                or identity.get("source_trace") != prior_job.get("source_trace")):
            raise HTTPException(status_code=409, detail="ONNX 检查点身份与原任务、项目或参数不一致")
        try:
            identity_digest = quality.digest(identity)
        except (TypeError, ValueError) as error:
            raise HTTPException(status_code=409, detail="ONNX 检查点身份无法规范化") from error
        if identity_digest != exception.get("checkpoint_identity_sha256"):
            raise HTTPException(status_code=409, detail="质量异常证据与当前检查点身份不一致")
        onnx_record = evidence.get("onnx") or {}
        if not isinstance(onnx_record, dict) or not onnx_record.get("name"):
            raise HTTPException(status_code=409, detail="ONNX 检查点缺少源模型身份")
        source_onnx = checkpoint.parent / str(onnx_record["name"])
        if (source_onnx.is_symlink() or not source_onnx.is_file()
                or file_record(source_onnx) != onnx_record):
            raise HTTPException(status_code=409, detail="ONNX 检查点源文件缺失或身份已变化")
        decision_id = quality.decision_id(
            project_id, original_job_id, task.attempt, exception["failure_digest"], digest,
        )
        return {
            "job": prior_job, "task": task, "directory": prior_dir, "receipt": receipt,
            "checkpoint": checkpoint, "checkpoint_sha256": digest,
            "checkpoint_identity_sha256": identity_digest, "exception": exception,
            "decision_id": decision_id,
        }

    def _sophon_quality_confirmation_request(self, project_id: str, payload: DeployJobReq) -> dict:
        from platform_core.deployment import sophon_quality as quality

        confirmation = payload.sophon_quality_confirmation
        if not isinstance(confirmation, dict):
            raise HTTPException(status_code=422, detail="Sophon 人工确认请求格式无效")
        if (str(payload.target or "").lower() != "sophon" or not payload.request_id
                or not re.fullmatch(r"[A-Za-z0-9_-]{12,80}", str(payload.request_id))):
            raise HTTPException(status_code=422, detail="Sophon 人工续转需要目标、原任务 ID 和请求 ID")
        params = dict(payload.params or {})
        original_job_id = confirmation.get("original_job_id")
        if (not isinstance(original_job_id, str)
                or not re.fullmatch(r"(?:[0-9a-f]{12}|[0-9a-f]{24})", original_job_id)):
            raise HTTPException(status_code=422, detail="Sophon 人工续转需要有效的原任务 ID")
        if (params.get("sophon_resume_bmodel_from") is not None
                or params.get("sophon_diagnostic_sha256") is not None
                or params.get("sophon_resume_onnx_from") != original_job_id):
            raise HTTPException(status_code=422, detail="人工确认续转只允许复用原任务的 ONNX 检查点")
        attempt = confirmation.get("attempt")
        failure_digest = confirmation.get("failure_digest")
        checkpoint_sha256 = confirmation.get("checkpoint_sha256")
        if (type(attempt) is not int or attempt < 1
                or not quality.is_digest(failure_digest)
                or not quality.is_digest(checkpoint_sha256)):
            raise HTTPException(status_code=409, detail="人工确认与当前原任务失败证据或检查点身份不一致")
        try:
            quality.validate_confirmation_payload(
                confirmation, original_job_id=original_job_id, attempt=attempt,
                failure_digest=failure_digest, checkpoint_sha256=checkpoint_sha256,
            )
            decision = quality.decision_id(project_id, original_job_id, attempt,
                                           failure_digest, checkpoint_sha256)
        except (TypeError, ValueError) as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        return {
            "confirmation": confirmation, "params": params,
            "original_job_id": original_job_id, "attempt": attempt,
            "failure_digest": failure_digest,
            "checkpoint_sha256": checkpoint_sha256, "decision_id": decision,
        }

    def _existing_sophon_quality_continuation_locked(
        self, project_id: str, payload: DeployJobReq, request: dict,
        job_dir: Path, decision: str, *, reconcile: bool = True,
    ) -> dict | None:
        from platform_core.deployment import sophon_quality as quality

        existing = quality.read_decision(job_dir, decision)
        if existing is None:
            return None
        if (existing.get("project_id") != project_id
                or existing.get("original_job_id") != request["original_job_id"]
                or int(existing.get("original_attempt") or 0) != request["attempt"]
                or existing.get("failure_digest") != request["failure_digest"]
                or existing.get("checkpoint_sha256") != request["checkpoint_sha256"]):
            raise HTTPException(status_code=409, detail="人工续转决策记录与原任务身份不一致")
        if existing.get("request_identity") != self._deploy_request_identity(payload):
            raise HTTPException(status_code=409, detail="人工续转决策记录与请求身份不一致")
        stored_job_id = str(existing.get("job_id") or "")
        stored_request_id = str(existing.get("request_id") or "")
        status = existing.get("status")
        if status == "creating":
            if not stored_job_id and stored_request_id:
                stored_job_id = self._deploy_request_job_id(project_id, stored_request_id)
            target_dir = self._deploy_job_dir(project_id, stored_job_id) if stored_job_id else None
            if target_dir is not None and (target_dir / "job.json").is_file():
                job = self._read_deploy_job(project_id, stored_job_id)
                if (job.get("project_id") != project_id
                        or (stored_request_id and job.get("request_id") != stored_request_id)
                        or (existing.get("request_identity") and job.get("request_identity")
                            and job.get("request_identity") != existing.get("request_identity"))):
                    raise HTTPException(status_code=409, detail="人工续转任务受理回执与决策身份不一致")
                if reconcile:
                    existing.update(status="created", job_id=stored_job_id,
                                    request_id=job.get("request_id") or stored_request_id,
                                    updated_at=self.dependencies.now_iso())
                    quality.write_decision(job_dir, decision, existing)
                return {
                    "ok": True, "job": job, "idempotent": True,
                    "quality_continuation": {
                        "decision_id": decision, "action": quality.ACTION, "reused": True,
                    },
                }
            raise HTTPException(
                status_code=409,
                detail="人工续转受理结果未知，请按原任务、决策与原请求 ID 只读回查，不能重复提交创建",
            )
        if status != "created" or not stored_job_id:
            raise HTTPException(status_code=409, detail="人工续转决策尚未完成，不能重复创建任务")
        target_dir = self._deploy_job_dir(project_id, stored_job_id)
        if not (target_dir / "job.json").is_file():
            raise HTTPException(status_code=409, detail="人工续转已登记但目标任务回执缺失，请核对原任务记录")
        job = self._read_deploy_job(project_id, stored_job_id)
        if (job.get("project_id") != project_id
                or (stored_request_id and job.get("request_id") != stored_request_id)
                or (existing.get("request_identity") and job.get("request_identity")
                    and job.get("request_identity") != existing.get("request_identity"))):
            raise HTTPException(status_code=409, detail="人工续转任务受理回执与决策身份不一致")
        return {
            "ok": True, "job": job, "idempotent": True,
            "quality_continuation": {
                "decision_id": decision, "action": quality.ACTION, "reused": True,
            },
        }

    def _existing_sophon_quality_decision(self, project_id: str, job: dict, task, receipt: dict | None) -> dict | None:
        from platform_core.deployment import sophon_quality as quality

        job = job if isinstance(job, dict) else {}
        job_id = str(job.get("id") or "")
        raw_exception = job.get("quality_exception")
        if (not job_id or task is None or task.project_id != project_id
                or task.kind is not TaskKind.MODEL_CONVERSION
                or task.status is not TaskStatus.FAILED or task.attempt < 1 or not task.result_ref):
            return None
        try:
            exception = quality.validate_exception(raw_exception)
        except ValueError:
            return None
        if (exception.get("original_job_id") != job_id
                or int(exception.get("attempt") or 0) != int(task.attempt)):
            return None
        receipt = receipt if isinstance(receipt, dict) else {}
        record = receipt.get("sophon_onnx_checkpoint") or {}
        checkpoint_sha = str(record.get("sha256") or "")
        if (receipt.get("job_id") != job_id or record.get("attempt") != task.attempt
                or not quality.is_digest(checkpoint_sha)):
            return None
        try:
            decision_id = quality.decision_id(
                project_id, job_id, task.attempt, exception["failure_digest"], checkpoint_sha,
            )
            decision = quality.read_decision(self._deploy_job_dir(project_id, job_id), decision_id)
        except (HTTPException, OSError, ValueError):
            return None
        if decision is None:
            return None
        if (decision.get("project_id") != project_id
                or decision.get("original_job_id") != job_id
                or int(decision.get("original_attempt") or 0) != int(task.attempt)
                or decision.get("failure_digest") != exception["failure_digest"]
                or decision.get("checkpoint_sha256") != checkpoint_sha):
            return None
        existing_job_id = None
        candidate = str(decision.get("job_id") or "")
        if decision.get("status") in {"created", "creating"} and candidate:
            try:
                target_dir = self._deploy_job_dir(project_id, candidate)
                if (target_dir / "job.json").is_file():
                    target = self.dependencies.read_json(target_dir / "job.json", {})
                    if (target.get("project_id") == project_id
                            and str(target.get("id") or "") == candidate
                            and (not decision.get("request_id")
                                 or target.get("request_id") == decision.get("request_id"))):
                        existing_job_id = candidate
            except Exception:
                existing_job_id = None
        return {
            "decision": decision, "decision_id": decision_id,
            "decision_status": decision.get("status"),
            "existing_job_id": existing_job_id,
            "exception": exception, "checkpoint_record": record,
        }

    def _sophon_quality_visible_exception(self, exception: dict) -> dict:
        return {key: exception.get(key) for key in (
            "schema", "category", "stage", "sample_id", "output_name", "metric", "details",
            "failed_tensor", "official_transform_status", "official_tolerance", "sdk_version",
            "original_error_code", "original_message", "failure_digest", "preserved_failure",
            "hardware_verified", "formal_activation_eligible", "identity",
        )}

    def _sophon_quality_accepted_projection(self, base: dict, existing: dict) -> dict:
        from platform_core.deployment import sophon_quality as quality

        exception = existing["exception"]
        decision = existing["decision"]
        record = existing.get("checkpoint_record") or {}
        return {
            **base, "available": True,
            "reason_code": "quality_continuation_already_accepted",
            "reason": "该确认已受理并存在续转任务；原失败证据当前离线或未验证时仅可查看既有任务，不会重复创建。",
            "decision_id": existing["decision_id"],
            "decision_status": existing.get("decision_status"),
            "existing_job_id": existing.get("existing_job_id"),
            "exception": self._sophon_quality_visible_exception(exception),
            "checkpoint": {
                "kind": "onnx", "sha256": decision.get("checkpoint_sha256"),
                "size_bytes": record.get("size_bytes"),
                "attempt": int(exception.get("attempt") or 0),
                "identity_sha256": exception.get("checkpoint_identity_sha256"),
                "onnx": record.get("name"),
            },
            "scope": "continue_compile_candidate_only",
            "risk_notice": "人工确认仅授权继续编译候选；原失败证据、阈值、指标和终态保留，不代表检测结果未变化或验证通过，不改变正式启用、硬件验收或外发资格。",
        }

    def _prepare_sophon_quality_confirmation(self, project_id: str, payload: DeployJobReq) -> dict:
        from platform_core.deployment import sophon_quality as quality

        request = self._sophon_quality_confirmation_request(project_id, payload)
        confirmation = request["confirmation"]
        params = request["params"]
        original_job_id = request["original_job_id"]
        job = self._read_deploy_job(project_id, original_job_id)
        if (payload.source_id != job.get("source_id") or payload.resource_id != job.get("resource_id")):
            raise HTTPException(status_code=409, detail="人工确认续转的源模型或转换资源与原任务不一致")
        if self._sophon_clean_params(params) != self._sophon_clean_params(job.get("requested_params")):
            raise HTTPException(status_code=409, detail="人工确认续转的转换参数与原失败任务不一致")
        context = self._sophon_quality_context(project_id, original_job_id)
        try:
            quality.validate_confirmation_payload(
                confirmation, original_job_id=context["job"]["id"], attempt=context["task"].attempt,
                failure_digest=context["exception"]["failure_digest"],
                checkpoint_sha256=context["checkpoint_sha256"],
            )
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        stored_problem = quality.content_identity_problem(context["exception"])
        if stored_problem is not None:
            raise HTTPException(status_code=409, detail=stored_problem["reason"])
        recomputed_content = quality.evidence_content_identity(
            context["exception"], context["directory"] / "work",
        )
        recomputed_problem = quality.content_identity_verification_problem(recomputed_content)
        if recomputed_problem is not None:
            raise HTTPException(status_code=409, detail=recomputed_problem["reason"])
        original_content = context["exception"].get("content_identity")
        try:
            stored_matches = (isinstance(original_content, dict)
                              and quality.canonical_json(original_content)
                              == quality.canonical_json(recomputed_content))
        except (TypeError, ValueError):
            stored_matches = False
        if not stored_matches:
            raise HTTPException(
                status_code=409,
                detail="原失败证据内容与结构化记录不一致，请重新核验原失败证据",
            )
        continuation = quality.build_continuation(
            project_id=project_id, original_job_id=context["job"]["id"],
            attempt=context["task"].attempt,
            failure_digest=context["exception"]["failure_digest"],
            checkpoint_sha256=context["checkpoint_sha256"],
            exception=context["exception"],
            original_content_identity=original_content,
        )
        if continuation["decision_id"] != context["decision_id"]:
            raise HTTPException(status_code=409, detail="人工续转决策身份不一致")
        return {**context, "continuation": continuation}

    def _create_sophon_quality_continuation(self, project_id: str, payload: DeployJobReq) -> dict:
        from platform_core.deployment import sophon_quality as quality
        from filelock import FileLock

        request = self._sophon_quality_confirmation_request(project_id, payload)
        job_dir = self._deploy_job_dir(project_id, request["original_job_id"])
        decision = request["decision_id"]
        lock_path = quality.decision_lock_path(job_dir, decision)
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            # Existing accepted/creating decision lookup never depends on the
            # original evidence files still being online.  Only a first
            # confirmation runs the full authoritative evidence recheck.
            with FileLock(str(lock_path), timeout=60):
                existing = self._existing_sophon_quality_continuation_locked(
                    project_id, payload, request, job_dir, decision,
                )
                if existing is not None:
                    return existing
            prepared = self._prepare_sophon_quality_confirmation(project_id, payload)
            if prepared["decision_id"] != decision:
                raise HTTPException(status_code=409, detail="人工续转决策身份不一致")
            with FileLock(str(lock_path), timeout=60):
                existing = self._existing_sophon_quality_continuation_locked(
                    project_id, payload, request, job_dir, decision,
                )
                if existing is not None:
                    return existing
                stored_payload = payload.model_dump(mode="json")
                job_id = self._deploy_request_job_id(project_id, payload.request_id)
                record = {
                    "schema": quality.DECISION_SCHEMA,
                    "decision_id": decision,
                    "action": quality.ACTION,
                    "status": "creating",
                    "project_id": project_id,
                    "original_job_id": prepared["job"]["id"],
                    "original_attempt": prepared["task"].attempt,
                    "failure_digest": prepared["exception"]["failure_digest"],
                    "checkpoint_sha256": prepared["checkpoint_sha256"],
                    "checkpoint_identity_sha256": prepared["checkpoint_identity_sha256"],
                    "request_id": payload.request_id,
                    "job_id": job_id,
                    "request_identity": self._deploy_request_identity(payload),
                    "payload": stored_payload,
                    "created_at": self.dependencies.now_iso(),
                    "updated_at": self.dependencies.now_iso(),
                }
                quality.write_decision(job_dir, decision, record)
                try:
                    created = self._create_deploy_job_idempotent(project_id, payload)
                except Exception:
                    job_path = self._deploy_job_dir(project_id, job_id)
                    try:
                        task_exists = self.dependencies.shared_task_repository().get(job_id) is not None
                    except Exception:
                        task_exists = True
                    if not (job_path / "job.json").exists() and not task_exists:
                        quality.decision_path(job_dir, decision).unlink(missing_ok=True)
                    raise
                record.update(status="created", job_id=created["job"].get("id") or job_id,
                              request_id=created["job"].get("request_id") or payload.request_id,
                              updated_at=self.dependencies.now_iso())
                quality.write_decision(job_dir, decision, record)
                return {"ok": True, "job": created["job"],
                        "idempotent": bool(created.get("idempotent")),
                        "quality_continuation": {"decision_id": decision, "action": "continue_compile",
                                                 "reused": bool(created.get("idempotent"))}}
        except Timeout as error:
            raise PlatformError(
                code="CONVERSION_CREATE_IN_PROGRESS", status_code=409,
                message="相同人工确认续转正在创建，请按原任务与请求 ID 查询结果",
                detail=payload.request_id, solution="请保留原请求 ID，不要重复提交人工确认。",
            ) from error

    def _sophon_quality_projection(self, project_id: str, job: dict, task, receipt: dict | None) -> dict:
        from platform_core.deployment import sophon_quality as quality

        base = {"schema": "sophon-quality-continuation-v1", "available": False,
                "action": quality.ACTION, "original_job_id": job.get("id"),
                "hardware_verified": False, "formal_activation_eligible": False}
        if (str(job.get("target") or "").lower() != "sophon"
                or str(job.get("status") or "").lower() != "failed"
                or job.get("error_code") != "SOPHON_TRANSFORM_NUMERIC_FAILED"):
            return {**base, "reason_code": "not_quality_tolerance_failure",
                    "reason": "只有算能 TOP 纯质量对照数值容差失败支持人工确认续转",
                    "solution": "请按原失败分类处理；结构、身份、证据或编译失败仍直接阻断。"}
        existing = self._existing_sophon_quality_decision(project_id, job, task, receipt)
        if existing and existing.get("existing_job_id"):
            return self._sophon_quality_accepted_projection(base, existing)
        try:
            preview = quality.validate_exception(job.get("quality_exception"))
        except ValueError as error:
            return {**base, "reason_code": "quality_continuation_unavailable",
                    "reason": f"原任务质量异常证据无效：{error}",
                    "solution": "核对原失败回执、证据文件和 ONNX 检查点身份后重试。"}
        evidence_root = self._deploy_job_dir(project_id, str(job.get("id") or "")) / "work"
        metadata_issue = quality.evidence_metadata_problem(preview, evidence_root)
        if metadata_issue is not None:
            return {**base, "reason_code": metadata_issue["code"],
                    "reason": metadata_issue["reason"],
                    "solution": "原失败证据缺失、不可读、大小不符或未验证时不能创建续转任务；请先重新核验原失败证据。"}
        try:
            context = self._sophon_quality_context(project_id, str(job.get("id") or ""))
        except HTTPException as error:
            return {**base, "reason_code": "quality_continuation_unavailable",
                    "reason": str(error.detail), "solution": "核对原失败回执、证据文件和 ONNX 检查点身份后重试。"}
        exception = context["exception"]
        decision = quality.read_decision(context["directory"], context["decision_id"])
        existing_job_id = None
        decision_status = None
        if decision is not None and decision.get("status") == "created":
            candidate_job = str(decision.get("job_id") or "")
            if candidate_job and (self._deploy_job_dir(project_id, candidate_job) / "job.json").is_file():
                existing_job_id = candidate_job
                decision_status = "created"
            else:
                return {
                    **base, "reason_code": "quality_continuation_unavailable",
                    "reason": "人工续转已登记但目标任务回执缺失，请核对原任务记录",
                    "solution": "按既有决策与原请求 ID 只读回查，不会重复创建任务。",
                    "decision_id": context["decision_id"], "decision_status": "created",
                }
        elif decision is not None:
            decision_status = decision.get("status")
            if decision_status == "creating":
                return {
                    **base, "reason_code": "quality_continuation_unavailable",
                    "reason": "人工续转受理结果待核对，请按原任务、决策与原请求 ID 只读回查",
                    "solution": "请保留原请求 ID，只查询原受理回执，不重复提交创建。",
                    "decision_id": context["decision_id"], "decision_status": decision_status,
                }
        visible_exception = self._sophon_quality_visible_exception(exception)
        return {
            **base, "available": True, "decision_id": context["decision_id"],
            "decision_status": decision_status, "existing_job_id": existing_job_id,
            "exception": visible_exception,
            "checkpoint": {
                "kind": "onnx", "sha256": context["checkpoint_sha256"],
                "size_bytes": context["checkpoint"].stat().st_size,
                "attempt": context["task"].attempt,
                "identity_sha256": context["checkpoint_identity_sha256"],
                "onnx": (context["receipt"].get("sophon_onnx_checkpoint") or {}).get("name"),
            },
            "scope": "continue_compile_candidate_only",
            "risk_notice": "人工确认仅授权继续编译候选；原失败证据、阈值、指标和终态保留，不代表检测结果未变化或验证通过，不改变正式启用、硬件验收或外发资格。",
        }

    def _recover_orphan_conversion_admission(self, project_id: str, source_id: str, job_id: str) -> bool:
        """Return whether an incomplete request may be safely rebuilt.

        Job and durable-task checks apply to every source type. Only after both
        are absent may a version source inspect its persisted admission; the
        reservation's own algorithm/version/steps identity is authoritative, not
        the new request body. Authorized or observed storage/transport effects
        are never rewritten as ``not_applied``.
        """
        if (self._deploy_job_dir(project_id, job_id) / "job.json").exists():
            return False
        try:
            if self.dependencies.shared_task_repository().get(job_id) is not None:
                return False
        except Exception:
            return False
        parts = str(source_id or "").split("::")
        if len(parts) != 3 or parts[0] != "version":
            return True
        path = self.dependencies.DATA_DIR() / "projects" / project_id / "algorithms.json"
        try:
            from .algorithm_repository import open_retirement_mutation_store
            from .version_retirement_store import issue_delivery_evidence

            algorithms = self.dependencies.list_algorithms_internal(project_id)
            algorithm_ids = [
                str(row.get("id") or "") for row in algorithms
                if isinstance(row, Mapping) and str(row.get("id") or "")
            ]
            retirement, scope = open_retirement_mutation_store(path)
            owner = f"conversion-admission:{job_id}"
            rows = []
            for algorithm_id in algorithm_ids:
                rows.extend(
                    candidate for candidate in retirement.reservation_list(
                        **scope, algorithm_id=algorithm_id, unresolved_only=True,
                    )
                    if str(candidate.get("owner") or "") == owner
                )
            if not rows:
                return True
            if len(rows) != 1:
                return False
            row = rows[0]
            if str(row.get("state") or "") != "ACTIVE":
                return False
            steps = list(row.get("steps_json") or row.get("steps") or [])
            persisted_versions = [
                str(step).removeprefix("version:")
                for step in steps
                if str(step).startswith("version:") and str(step).removeprefix("version:")
            ]
            if len(persisted_versions) != 1:
                return False
            persisted_version = persisted_versions[0]
            effects = dict((row.get("evidence_json") or {}).get("delivery_effects") or {})
            for effect in effects.values():
                if str(effect.get("state") or "") == "OBSERVED":
                    return False
                if str(effect.get("kind") or "") not in {
                    "task_input_freeze", "task_admission",
                }:
                    return False
            reservation = {
                **row,
                "algorithm_id": str(row["algorithm_id"]),
                "version_id": persisted_version,
            }
            for effect_id, effect in effects.items():
                if str(effect.get("state") or "") != "AUTHORIZED":
                    continue
                retirement.record_delivery_effect(
                    **scope, reservation=reservation, effect_id=str(effect_id),
                    kind=str(effect.get("kind") or ""),
                    natural_key=str(effect.get("natural_key") or job_id),
                    request_digest=str(effect.get("request_digest") or ""),
                    observation={"verdict": "not_applied", "job_id": job_id,
                                 "reason": "create_failed_before_job_receipt"},
                )
            proof = {
                "verdict": "not_applied", "natural_key": job_id,
                "project_id": str(row.get("project_id") or project_id),
                "algorithm_id": str(row["algorithm_id"]),
                "version_id": persisted_version,
                "reason": "create_failed_before_job_receipt",
            }
            retirement.complete_reservation(
                **scope, reservation_id=row["reservation_id"], token=row["token"],
                evidence=issue_delivery_evidence(reservation, {"conversion": proof}),
            )
            return True
        except Exception:
            return False

    def _begin_conversion_admission(self, project_id, source, job_id, digest):
        from .algorithm_repository import open_retirement_mutation_store

        algorithm_id, version_id = (str(source.get(field) or "") for field in ("algorithm_id", "version_id"))
        if not (algorithm_id and version_id):
            return None
        path = self.dependencies.DATA_DIR() / "projects" / project_id / "algorithms.json"
        retirement, scope = open_retirement_mutation_store(path)
        owner = f"conversion-admission:{job_id}"
        if any(row["owner"] == owner for row in retirement.reservation_list(
            **scope, algorithm_id=algorithm_id, unresolved_only=True,
        )):
            raise HTTPException(409, detail="转换受理结果未知，请核对原请求")
        row = retirement.reserve(**scope, algorithm_id=algorithm_id, version_id=version_id, writer="conversion",
                                 kind="conversion_admission", owner=owner, steps=["conversion"], ttl_seconds=3600)
        admission = retirement, scope, {**row, "version_id": version_id}, digest
        self._record_conversion_effect(admission, "freeze-inputs", job_id)
        return admission

    def _reconcile_conversion_admission(self, project_id, job):
        from .algorithm_repository import open_retirement_mutation_store
        from .version_retirement_store import _parse_ts, issue_delivery_evidence

        algorithm_id, version_id = self.dependencies._deploy_job_version_identity(job)
        source_trace = job.get("source_trace") or {}
        if not (algorithm_id and version_id and source_trace.get("sha256")):
            return
        path = self.dependencies.DATA_DIR() / "projects" / project_id / "algorithms.json"
        retirement, scope = open_retirement_mutation_store(path)
        job_id = str(job["id"])
        owner = f"conversion-admission:{job_id}"
        rows = [row for row in retirement.reservation_list(**scope, algorithm_id=algorithm_id, unresolved_only=True)
                if row["kind"] == "conversion_admission" and row["owner"] == owner]
        if not rows:
            return
        row, = rows
        if (job.get("resource") or {}).get("mode") == "remote" and job.get("target") != "sophon":
            return  # The legacy send is only settled by its actual terminal readback.
        tasks = self.dependencies.shared_task_repository()
        task = tasks.get(job_id)
        request = self.dependencies.shared_task_artifacts().read_json(job_id, "request.json", default={})
        if request.get("algorithm_id") != algorithm_id or request.get("version_id") != version_id:
            raise HTTPException(409, detail="转换受理结果未知，请核对原请求")
        if (job.get("remote_portability") or {}).get("status") == "unavailable":
            return  # A portable upload may still be unresolved after local fallback.
        digest = job["request_identity"]
        effects = (row.get("evidence") or row.get("evidence_json") or {}).get("delivery_effects", {})
        digests = {"freeze-inputs": digest, "create-task": self._conversion_task_digest(request)}
        if any(not effects.get(step) or effects[step]["request_digest"] != bound_digest for step, bound_digest in digests.items()):
            raise HTTPException(409, detail="转换受理证据与原请求不一致")
        admission = retirement, scope, {**row, "version_id": version_id}, digest
        def prove_frozen_source():
            source = Path(str(job.get("source_path") or ""))
            if (effects["create-task"]["state"] != "AUTHORIZED" or tasks.is_deleted(job_id, project_id=project_id)
                    or not source.is_file() or sha256_file(source) != source_trace["sha256"]):
                raise HTTPException(409, detail="转换冻结证据不可安全恢复，请核对原请求")

        def verify_task(value):
            if value.project_id != project_id or value.kind is not TaskKind.MODEL_CONVERSION or value.payload_ref != "request.json":
                raise HTTPException(409, detail="转换 Task 回执与原请求不一致")

        if task is not None:
            verify_task(task)
        receipt = {"task_id":job_id, "payload_ref":"request.json"}
        observations = {"freeze-inputs": {"source_sha256": source_trace["sha256"]}, "create-task": receipt}
        try:
            if (row["state"] != "ACTIVE" or
                    _parse_ts(row["expires_at"], field="expires_at") <= _parse_ts(retirement._now(), field="clock")):
                raise PlatformError("RESERVATION_EXPIRED", "预约已转入核对", job_id, status_code=409)
            if task is None:
                prove_frozen_source()
                task = self._queue_conversion_task(project_id, job, request, admission)
                verify_task(task)
            for step, observation in observations.items():
                if effects[step]["state"] != "OBSERVED":
                    self._record_conversion_effect(admission, step, job_id, observation=observation, request_digest=digests[step])
            self._finish_conversion_admission(admission, job_id, receipt)
        except PlatformError as error:
            if error.code != "RESERVATION_EXPIRED":
                raise
            if row["state"] == "ACTIVE":
                retirement.expire_reservation(**scope, reservation_id=row["reservation_id"])
            if task is None:
                prove_frozen_source()
            recovery = retirement.reconcile_reservation(**scope, reservation_id=row["reservation_id"], owner=owner)

            def ensure_original_task():
                existing = tasks.get(job_id)
                if existing is None:
                    prove_frozen_source()
                    existing = self._queue_conversion_task(project_id, job, request, None)
                verify_task(existing)

            for step, observation in observations.items():
                retirement.observe_recovered_delivery_effect(
                    **scope, reservation={**recovery, "version_id": version_id}, effect_id=step, kind=effects[step]["kind"],
                    natural_key=job_id, request_digest=digests[step], observation=observation,
                    apply_local=ensure_original_task if step == "create-task" else lambda: None,
                )
            proof = {**receipt, "verdict": "done", "natural_key": job_id, "project_id": project_id,
                     "algorithm_id": algorithm_id, "version_id": version_id}
            retirement.release_reservation(**scope, reservation_id=row["reservation_id"], owner=owner, token=recovery["token"],
                                           evidence=issue_delivery_evidence(recovery, {"conversion": proof}))

    @staticmethod
    def _conversion_task_digest(request):
        return hashlib.sha256(json.dumps(request, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    def _queue_conversion_task(self, project_id, job, request, admission):
        resource_key = ("conversion:magicmind-local" if job.get("target") == "cambricon" else
                        f"conversion:{(job.get('resource') or {}).get('id') or job['target']}")
        task = TaskRecord.new(
            job["id"], project_id, TaskKind.MODEL_CONVERSION, "request.json",
            resource_key,
            required_capabilities=("agent.remote",) if request["execution_mode"] == "agent" else ("conversion.runtime",),
        )
        repository = self.dependencies.shared_task_repository()
        if not admission:
            return repository.create(task)
        retirement, scope, reservation, _digest = admission
        return retirement.apply_delivery_writeback(**scope, reservation=reservation, write=lambda: repository.create(task))

    @staticmethod
    def _record_conversion_effect(admission, step, job_id, *, observation=None, request_digest=None):
        retirement, scope, reservation, digest = admission
        kind = {"freeze-inputs": "task_input_freeze", "create-task": "task_admission", "remote-send": "remote_conversion_create"}[step]
        retirement.record_delivery_effect(**scope, reservation=reservation, effect_id=step, kind=kind,
                                          natural_key=job_id, request_digest=request_digest or digest, observation=observation)

    @staticmethod
    def _finish_conversion_admission(admission, job_id, receipt):
        from .version_retirement_store import issue_delivery_evidence

        retirement, scope, row, _digest = admission
        proof = {**receipt, "verdict": "done", "natural_key": job_id, "project_id": row["project_id"],
                 "algorithm_id": row["algorithm_id"], "version_id": row["version_id"]}
        retirement.complete_reservation(**scope, reservation_id=row["reservation_id"], token=row["token"],
                                        evidence=issue_delivery_evidence(row, {"conversion": proof}))

    def v39_conversion_job_by_request(self, project_id: str, request_id: str):
        self.dependencies.get_project(project_id)
        job_id = self._deploy_request_job_id(project_id, request_id)
        path = self._deploy_job_dir(project_id, job_id)
        closure = self._read_conversion_record(project_id, "request-closures", job_id)
        if closure["state"] == "corrupt":
            raise HTTPException(status_code=409, detail={
                "code": "CONVERSION_REQUEST_CLOSURE_CORRUPT",
                "message": "转换申请关闭记录损坏，需核对原请求",
            })
        has_job = (path / "job.json").exists()
        if closure["state"] == "valid" and has_job:
            raise HTTPException(status_code=409, detail={
                "code": "CONVERSION_REQUEST_EVIDENCE_CONFLICT",
                "message": "转换任务记录与关闭记录同时存在，需核对原请求",
            })
        if has_job:
            job = self.dependencies.read_json(path / "job.json", {})
            if (isinstance(job, Mapping) and job.get("project_id") == project_id
                    and job.get("request_id") == request_id):
                return {"ok": True, "found": True, "pending": False,
                        "job": self._read_deploy_job(project_id, job_id)}
            raise HTTPException(status_code=409, detail="转换请求 ID 状态冲突")
        if closure["state"] == "valid":
            value = closure["value"]
            if (value.get("project_id") != project_id or value.get("request_id") != request_id
                    or value.get("job_id") != job_id):
                raise HTTPException(status_code=409, detail={
                    "code": "CONVERSION_REQUEST_IDENTITY_CONFLICT",
                    "message": "转换申请关闭记录身份不一致",
                })
            self._validate_closed_conversion_evidence(
                project_id, job_id, request_id, value, job_path=path)
            return {"ok": True, "found": False, "pending": False, "closed": True}
        if self._conversion_task_exists(job_id):
            raise HTTPException(status_code=409, detail={
                "code": "CONVERSION_REQUEST_EVIDENCE_CONFLICT",
                "message": "转换请求存在任务记录但缺少正式任务回执，需核对原请求",
            })
        # A submitted HTTP request may still be preparing input files before its
        # first job receipt. No-result alone is never permission to use a new ID.
        return {"ok": True, "found": False, "pending": path.exists()}

    def _v39_create_deploy_job_with_version_fence(self, project_id: str, payload: DeployJobReq, *, diagnostic_files=None):
        source = self.dependencies._resolve_deploy_source(project_id, payload.source_id)
        algorithm_id = str(source.get("algorithm_id") or "").strip()
        version_id = str(source.get("version_id") or "").strip()
        from platform_core.model_artifacts import conversion_catalog_fence
        with self.dependencies._algorithm_version_reference_fence(
            project_id, algorithm_id, version_id,
        ):
            with conversion_catalog_fence(self.dependencies.DATA_DIR()):
                if diagnostic_files is not None:
                    return self._v39_create_deploy_job_under_version_fence(
                        project_id, payload, diagnostic_files=diagnostic_files)
                return self._v39_create_deploy_job_under_version_fence(project_id, payload)

    def _v39_create_deploy_job_under_version_fence(self,
        project_id: str,
        payload: DeployJobReq,
        *,
        diagnostic_files=None,
    ):
        source=self.dependencies._resolve_deploy_source(project_id,payload.source_id)
        # Safe-launch isolation: legacy Material.split is not the algorithm
        # version's frozen train/validation/test Snapshot. Do not silently
        # calibrate version INT8 from unrelated live material.
        if (
            str(source.get("kind") or "") == "algorithm_version"
            and str((payload.params or {}).get("precision") or "").strip().lower() == "int8"
        ):
            raise HTTPException(
                status_code=409,
                detail="算法版本 INT8 转换暂时停用：校准集尚未与版本冻结 Snapshot 绑定；可选择 FP16 或 ONNX。",
            )
        from platform_core.conversion_resource_detection import observe
        resource=observe(self.dependencies._deploy_resource_by_id(payload.resource_id))
        resource_mode = str(resource.get("mode") or "local").strip().lower()
        chip_target = str(payload.target or "").strip().lower() in {"rockchip", "sophon", "ascend", "cambricon"}
        if chip_target:
            if str(resource.get("kind") or "").strip().lower() != str(payload.target).strip().lower():
                raise HTTPException(status_code=400, detail=f"{payload.target} 转换必须选择对应芯片部署资源")
        if str(payload.target or "").strip().lower() == "cambricon" and resource_mode != "local":
            raise HTTPException(status_code=400, detail="寒武纪首版只支持本机 MagicMind 离线编译")
        # Every configured SDK/remote/Agent resource has the same evidence gate.
        # Built-in ONNX/Paddle exports are freshly checked by their existing
        # environment scanner and have no saved config-revision record.
        if not resource.get('builtin'):
            evidence = resource.get('detection') or {}
            if evidence.get('state') != 'available':
                code = 400 if evidence.get('state') in {'failed', 'unavailable'} else 409
                raise HTTPException(status_code=code, detail='SDK能力证据不可用于正式转换（'+str(evidence.get('state') or 'unknown')+'）；请在转换资源中检测并等待完成')
        if resource_mode == "agent":
            # Agent registry is a lightweight online/authorization observation;
            # keep the frozen SDK capability from the saved detector result.
            live_agent = self.dependencies._detect_agent_deploy_resource(resource)
            if live_agent.get('status') != 'ready':
                raise HTTPException(status_code=409, detail='当前没有在线且已授权的转换 Agent')
        elif resource_mode == "remote":
            self.dependencies._remote_conversion_resource_online(resource)
        else:
            for field in ('python_path', 'tool_root', 'env_script'):
                location = str(resource.get(field) or '').strip()
                if location and not Path(location).exists():
                    raise HTTPException(status_code=409, detail=f'本机SDK环境路径已不可访问：{field}，请重新检测')
        if resource.get("status") != "ready" and not (resource.get("builtin") and str(payload.target or "").lower() == "onnx"):
            raise HTTPException(status_code=400, detail="当前部署资源不可用，请先到“部署资源”执行检测")
        if payload.target not in (resource.get("targets") or []) and not (
            resource.get("builtin") and str(payload.target or "").lower() == "onnx"
        ):
            # Ultralytics/Paddle 内置资源只做直接导出；芯片转换必须选择对应芯片资源。
            raise HTTPException(status_code=400, detail=f"该资源不支持 {payload.target}。当前支持：{', '.join(resource.get('targets') or []) or '无'}")
        params=dict(payload.params or {})
        resume_job_id = params.pop("sophon_resume_onnx_from", None)
        bmodel_resume_id = params.pop("sophon_resume_bmodel_from", None)
        diagnostic_hashes = params.pop("sophon_diagnostic_sha256", None)
        if diagnostic_hashes is not None and (not payload.request_id or diagnostic_files is None or bmodel_resume_id is None
                or not isinstance(diagnostic_hashes, list) or not 3 <= len(diagnostic_hashes) <= 6
                or len(diagnostic_hashes) != len(diagnostic_files)
                or any(not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)
                       for value in diagnostic_hashes) or len(set(diagnostic_hashes)) != len(diagnostic_hashes)):
            raise HTTPException(422, detail="Sophon 晋升需要 3 至 6 张不同的诊断图片和对应 SHA256")
        if bmodel_resume_id is not None:
            if resume_job_id is not None:
                raise HTTPException(422, detail="每次只可选择一个 Sophon 续转阶段")
            resume_job_id = bmodel_resume_id
        if payload.sophon_quality_confirmation is not None:
            if diagnostic_hashes is not None or bmodel_resume_id is not None or resume_job_id is None:
                raise HTTPException(422, detail="人工确认续转只允许复用原任务的 ONNX 检查点")
        sophon_onnx_resume = None
        sophon_quality_job = None
        if resume_job_id is not None:
            from platform_core.deployment.sophon_checkpoint import BMODEL_CHECKPOINT, CHECKPOINT

            if (payload.target != "sophon" or resource_mode != "local" or not payload.request_id
                    or not isinstance(resume_job_id, str)
                    or not re.fullmatch(r"(?:[0-9a-f]{12}|[0-9a-f]{24})", resume_job_id)):
                raise HTTPException(422, detail="ONNX 续转需要本机 Sophon 资源、原任务 ID 和请求 ID")
            prior = self.dependencies.shared_task_repository().get(resume_job_id)
            if (prior is None or prior.project_id != project_id or prior.kind is not TaskKind.MODEL_CONVERSION
                    or prior.status is not TaskStatus.FAILED or prior.attempt < 1 or not prior.result_ref):
                raise HTTPException(409, detail="没有同项目的已失败转换尝试可供续转")
            prior_dir = self._deploy_job_dir(project_id, resume_job_id)
            prior_job = self._read_deploy_job(project_id, resume_job_id)
            checkpoint = prior_dir / "work" / CHECKPOINT
            if (prior_job.get("source_id") != payload.source_id or prior_job.get("target") != "sophon"
                    or prior_job.get("resource_id") != payload.resource_id or not checkpoint.is_file()
                    or checkpoint.is_symlink() or checkpoint.resolve() != prior_dir.resolve() / "work" / CHECKPOINT
                    or checkpoint.stat().st_size > 262_144):
                raise HTTPException(409, detail="原任务没有与本次转换绑定的 ONNX 检查点")
            receipt = self.dependencies.shared_task_artifacts().read_json(prior.task_id, prior.result_ref, default={})
            record = receipt.get("sophon_onnx_checkpoint") or {}
            digest = sha256_file(checkpoint)
            if (receipt.get("job_id") != resume_job_id or record.get("attempt") != prior.attempt
                    or record.get("sha256") != digest or record.get("size_bytes") != checkpoint.stat().st_size):
                raise HTTPException(409, detail="ONNX 检查点与原转换尝试的正式回执不匹配")
            sophon_onnx_resume = {"path": str(checkpoint), "sha256": digest,
                                  "job_id": resume_job_id, "attempt": prior.attempt}
            if bmodel_resume_id is not None:
                candidate_path = prior_dir.resolve() / "work" / BMODEL_CHECKPOINT
                candidate = receipt.get("sophon_bmodel_checkpoint") or {}
                if (candidate.get("attempt") != prior.attempt or not candidate_path.is_file()
                        or candidate_path.is_symlink() or candidate_path.stat().st_size > 262_144
                        or candidate.get("sha256") != sha256_file(candidate_path)):
                    raise HTTPException(409, detail="没有可安全续验的 BMODEL，请选择已核验的 ONNX 检查点")
                sophon_onnx_resume["bmodel"] = candidate["sha256"]
                if diagnostic_hashes and candidate.get("supplemental") is not True:
                    raise HTTPException(409, detail="原转换结果没有需要真实图片验证的补充候选")
        if payload.sophon_quality_confirmation is not None:
            if sophon_onnx_resume is None or resume_job_id is None:
                raise HTTPException(409, detail="人工确认续转缺少已核验的原任务 ONNX 检查点")
            prepared_quality = self._prepare_sophon_quality_confirmation(project_id, payload)
            if prepared_quality["job"].get("id") != resume_job_id:
                raise HTTPException(409, detail="人工确认续转原任务与检查点来源不一致")
            sophon_onnx_resume["quality_continuation"] = prepared_quality["continuation"]
            sophon_quality_job = {
                "decision_id": prepared_quality["decision_id"],
                "action": "continue_compile",
                "original_job_id": resume_job_id,
                "original_attempt": prepared_quality["task"].attempt,
                "failure_digest": prepared_quality["exception"]["failure_digest"],
                "checkpoint_sha256": prepared_quality["checkpoint_sha256"],
                "checkpoint_identity_sha256": prepared_quality["checkpoint_identity_sha256"],
                "original_failure_preserved": True,
            }
        params.pop("onnx_source_reused", None)
        if payload.target in {"sophon","rockchip","ascend","cambricon"}:
            # Discard inherited deployment precision: training dtype is not a compiler default.
            if not (payload.params or {}).get("precision"):
                params.pop("precision", None)
            contract=self.dependencies._conversion_contract_for_source(project_id,source,resource,params,payload.target)
            if not contract["ready"]:
                raise HTTPException(status_code=400,detail="；".join(contract["errors"])+"（请求芯片："+str(params.get("chip") or params.get("local_chip_id") or "未选择")+"）")
            params=contract["params"]
            params["parameter_sources"]=contract["parameter_sources"]
        if payload.target == "cambricon":
            from .cambricon_runtime import require_source
            try:
                require_source(source)
            except ValueError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error
        version = source.get("_resolved_version")
        if str(source.get("kind") or "") == "algorithm_version":
            if version is None:
                algorithm = next((a for a in self.dependencies.list_algorithms_internal(project_id)
                                  if str(a.get("id") or "") == str(source.get("algorithm_id") or "")), None)
                version = next((v for v in (algorithm.get("versions") or [])
                                if str(v.get("id") or "") == str(source.get("version_id") or "")), None) if algorithm else None
            if version:
                defaults = self.dependencies._version_deploy_conversion_defaults(project_id, version)
                if payload.target == "sophon" and not any(params.get(k) for k in ("input_size", "input_height", "input_width")):
                    params["input_height"] = defaults["input_height"]
                    params["input_width"] = defaults["input_width"]
                if not str(params.get("input_size") or "").strip():
                    if str(payload.target or "").lower() == "cambricon":
                        from platform_core.detect_contract import SUPPORTED_EXTENTS
                        raw_default = defaults.get("input_size")
                        inherited = (raw_default if type(raw_default) is int and raw_default in SUPPORTED_EXTENTS
                                     else raw_default[0] if (isinstance(raw_default, (list, tuple))
                                                             and len(raw_default) == 2
                                                             and raw_default[0] == raw_default[1]
                                                             and type(raw_default[0]) is int
                                                             and raw_default[0] in SUPPORTED_EXTENTS) else None)
                        params["input_size"] = inherited if inherited is not None else 640
                    else:
                        params["input_size"] = defaults["input_size"]
                if not str(params.get("precision") or "").strip():
                    inherited = defaults.get("training_precision") or "fp16"
                    if str(payload.target or "").lower() == "rockchip":
                        supported = {
                            str(value or "").lower()
                            for value in (resource.get("supported_precisions") or ["fp16", "int8"])
                        }
                        inherited = inherited if inherited in supported else ("fp16" if "fp16" in supported else "")
                        if not inherited:
                            raise HTTPException(status_code=400, detail="RKNN 资源不支持训练精度且未提供 FP16 兼容精度；请检查转换资源。")
                    params["precision"] = inherited
                params["source_training_precision"] = defaults.get("training_precision") or ""
                params["source_training_imgsz"] = defaults["input_size"]
        # Final precision and compatible resource decisions are now resolved
        # (including inherited/chip-adjusted values). The algorithm-version INT8
        # pause must hold for every final INT8 request before any calibration
        # snapshot or task is created.
        if (
            str(source.get("kind") or "") == "algorithm_version"
            and str(params.get("precision") or "").strip().lower() == "int8"
        ):
            raise HTTPException(
                status_code=409,
                detail="算法版本 INT8 转换暂时停用：校准集尚未与版本冻结 Snapshot 绑定；可选择 FP16 或 ONNX。",
            )
        job_id = (self._deploy_request_job_id(project_id, payload.request_id)
                  if payload.request_id else uuid.uuid4().hex[:12])
        portable_calibration = None
        calibration_source_generations: Dict[str, tuple[Any, ...]] = {}
        if (
            resource_mode == "agent"
            and str(payload.target or "").strip().lower() == "rockchip"
            and str(params.get("precision") or "fp16").strip().lower() == "int8"
        ):
            with self.dependencies._storage_source_fence():
                calibration_source_generations = {
                    candidate.id: self.dependencies._storage_source_runtime_generation(candidate)
                    for candidate in self.dependencies.storage_source_repository().list()
                }
            try:
                portable_calibration = self.dependencies._remote_execution_transport_service().build_rknn_calibration_snapshot(
                    project_id=project_id,
                    dataset_id=payload.dataset_id,
                    split=payload.calibration_split,
                    limit=max(1, int(payload.calibration_count)),
                )
            except RemoteExecutionTransportError as error:
                raise PlatformError(
                    code=error.code,
                    message="RKNN INT8 校准集准备失败",
                    detail=str(error),
                    solution="请确认校准图片位于已启用 OSS/S3/MinIO，且每张图片都有稳定 object_key、size 与 SHA256，然后重试。",
                    status_code=error.status_code,
                ) from error
            params["calibration_count"] = int(portable_calibration["item_count"])
            params["calibration_snapshot"] = str(portable_calibration["snapshot_id"])
        jd=self._deploy_job_dir(project_id,job_id)
        src=Path(str(source.get("path") or ""))
        try:
            if not src.is_file():
                raise HTTPException(
                    status_code=409,
                    detail="MODEL_PATH_NOT_FILE：转换源不是可复制的普通文件；请重新归档/下载该版本权重后重试。",
                )
            srcd=jd/"source";srcd.mkdir(parents=True,exist_ok=True)
            local_src=srcd/src.name;shutil.copy2(src,local_src)
            source_sha256 = sha256_file(local_src)
            resolved_version = source.get("_resolved_version") or {}
            if isinstance(resolved_version, Mapping) and self._is_external_version(resolved_version):
                expected_sha = str(resolved_version.get("pretrained_sha256") or "").strip().lower()
                try:
                    expected_size = int(resolved_version.get("pretrained_size_bytes") or 0)
                except (TypeError, ValueError):
                    expected_size = 0
                if expected_size and int(local_src.stat().st_size) != expected_size:
                    raise HTTPException(status_code=409, detail="EXTERNAL_PT_SIZE_CHANGED")
                if expected_sha and source_sha256 != expected_sha:
                    raise HTTPException(
                        status_code=409,
                        detail="EXTERNAL_PT_SHA256_CHANGED：转换源 SHA256 与安全校验记录不一致；请重新下载并校验该权重后重试。",
                    )
            elif isinstance(resolved_version, Mapping) and resolved_version:
                expected_sha, expected_size, _, identity_conflict = self._local_archive_identity(resolved_version)
                if identity_conflict == "conflict":
                    raise HTTPException(status_code=409, detail="MODEL_SOURCE_EVIDENCE_CONFLICT：该版本记录的产物摘要与正式训练归档选中的原始产物不一致，不能制作可验证转换源。")
                if (not self._conversion_source_qualified(resolved_version)
                        and expected_sha and expected_size > 0):
                    raise HTTPException(status_code=409, detail="MODEL_SOURCE_UNPROVEN：该版本声明了模型摘要，但缺少可信训练归档绑定（任务、Snapshot、血缘与归档产物），不能取得本地转换资格。")
                if expected_sha and expected_size > 0:
                    if int(local_src.stat().st_size) != expected_size:
                        raise HTTPException(status_code=409, detail="MODEL_LOCAL_SIZE_CHANGED：本地训练模型大小与正式训练归档不一致。")
                    if source_sha256 != expected_sha:
                        raise HTTPException(status_code=409, detail="MODEL_LOCAL_SHA256_CHANGED：本地训练模型 SHA256 与正式训练归档不一致；请重新核验并归档该版本产物后重试。")
                elif str(resolved_version.get("model_origin") or "").strip() or resolved_version.get("model_origin_evidence"):
                    raise HTTPException(status_code=409, detail="MODEL_SOURCE_EVIDENCE_MISSING：本地训练模型缺少正式归档产物 SHA/大小，不能制作可验证转换源。")
                else:
                    # Same qualification as the catalog/preflight: a bare file
                    # path never enters the legacy compatibility branch.
                    legacy = self._legacy_local_qualification(resolved_version)
                    if legacy["blocked_code"]:
                        raise HTTPException(
                            status_code=409,
                            detail=(f"{legacy['blocked_code']}：{legacy['blocked_message']}；"
                                    f"{legacy['blocked_action']}"),
                        )
        except HTTPException:
            if not (jd/"job.json").exists():
                shutil.rmtree(jd, ignore_errors=True)
            raise
        except OSError as error:
            if not (jd/"job.json").exists():
                shutil.rmtree(jd, ignore_errors=True)
            raise HTTPException(
                status_code=409,
                detail="MODEL_COPY_FAILED：转换源模型复制失败；请检查源文件与项目存储权限后重试。",
            ) from error
        params.setdefault("config_path",source.get("config_path") or "")
        params.setdefault("model_name",src.stem)

        # 芯片 SDK 的 Python 往往和训练/导出 Python 不是同一个环境。
        # 在任务快照里同时保存 Ultralytics/Paddle 导出环境，确保 .pt/.pdparams 能先真实转 ONNX，再进入厂商编译器。
        resource_for_job=self.dependencies._deploy_resource_public(resource)
        ultra_env=self.dependencies.get_active_ultralytics_env() or {}
        if ultra_env.get("python_path") and not resource_for_job.get("ultralytics_python"):
            resource_for_job["ultralytics_python"]=ultra_env.get("python_path")
        paddle_env=self.dependencies.get_active_paddle_env() or {}
        if paddle_env.get("python_path") and not resource_for_job.get("paddle_python"):
            resource_for_job["paddle_python"]=paddle_env.get("python_path")
        if paddle_env.get("paddledet_dir") and not resource_for_job.get("paddledet_dir"):
            resource_for_job["paddledet_dir"]=paddle_env.get("paddledet_dir")
        if paddle_env.get("paddle2onnx_path") and not resource_for_job.get("paddle2onnx_path"):
            resource_for_job["paddle2onnx_path"]=paddle_env.get("paddle2onnx_path")
        cal_dir=None
        if resource_mode != "agent" and payload.target in {"sophon", "rockchip", "tensorrt"} and str(params.get("precision") or "").lower()=="int8":
            cal_dir=jd/"calibration"
            count=self._deploy_prepare_calibration(project_id,payload.dataset_id,payload.calibration_split,max(1,int(payload.calibration_count)),cal_dir)
            if count<=0: raise HTTPException(status_code=400,detail="INT8 转换需要校准图片，但当前选择的数据集/分组没有可用图片")
            params["calibration_count"]=count
            calibration_hash = hashlib.sha256()
            for image_path in sorted(path for path in cal_dir.rglob('*') if path.is_file()):
                calibration_hash.update(image_path.name.encode('utf-8'))
                calibration_hash.update(sha256_file(image_path).encode('ascii'))
            params["calibration_snapshot"] = calibration_hash.hexdigest()
        if payload.target == "onnx" and src.suffix.lower() == ".onnx":
            for key in ("precision", "opset", "simplify", "dynamic", "input_size", "input_width", "input_height", "batch"):
                params.pop(key, None)
            params["onnx_source_reused"] = True
        try:
            params = validate_target(payload.target, params)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        source_trace = {
            "source_id": payload.source_id,
            "version_id": source.get("version_id") or "",
            "algorithm_id": source.get("algorithm_id") or "",
            "sha256": source_sha256,
        }
        # The label order belongs to the trained model, not to today's project
        # catalog. Freeze it for every conversion target so ONNX/RKNN/TRT/OM
        # evidence can never silently compare a different class order.
        if version:
            for field in ("label_schema", "label_codes", "yolo", "training_lineage", "snapshot_id", "snapshot"):
                if field in version:
                    source_trace[field] = json.loads(json.dumps(version[field], ensure_ascii=False))
            from platform_core.model_metadata import model_metadata
            frozen_labels = model_metadata(self.dependencies.DATA_DIR(), version)
            raw_status = str(frozen_labels.get("label_validation_status") or "UNKNOWN").lower()
            status = raw_status if raw_status in {"verified", "unknown", "conflict"} else "unknown"
            codes = list(frozen_labels.get("tags") or []) if status == "verified" else []
            schema = source_trace.get("label_schema")
            schema_rows = schema if isinstance(schema, list) else []
            try:
                schema_rows = sorted(
                    [dict(row, class_id=int(row.get("class_id"))) for row in schema_rows],
                    key=lambda row: int(row.get("class_id")),
                )
            except (TypeError, ValueError):
                schema_rows = []
            if status == "verified":
                source_trace["label_codes"] = codes
            source_trace["label_binding"] = {
                "status": status,
                "source": frozen_labels.get("label_source") or "unknown",
                "class_count": len(codes) if status == "verified" else None,
                "class_ids": [row.get("class_id") for row in schema_rows] if status == "verified" else [],
                "mapping_sha256": hashlib.sha256(json.dumps(codes,
                    ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()
                    if status == "verified" else "",
                "schema_sha256": hashlib.sha256(json.dumps(schema_rows,
                    ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
                    if schema_rows else "",
                "source_sha256": source_sha256,
                "algorithm_id": str(source.get("algorithm_id") or ""),
                "version_id": str(source.get("version_id") or ""),
                "reason": str(frozen_labels.get("label_error") or "")[:500],
            }
            if status == "verified":
                class_ids = [row.get("class_id") for row in schema_rows] if schema_rows else list(range(len(codes)))
                # ``codes`` are the frozen *model output names*; canonical project
                # codes live in ``label_schema[].code``. Both must describe the
                # same ordered class identity before a conversion may claim it.
                canonical_codes = [
                    str(value).strip()
                    for value in (frozen_labels.get("canonical_label_codes") or [])
                ]
                schema_codes = [str(row.get("code") or "").strip() for row in schema_rows]
                schema_outputs = [
                    str(row.get("output_name") or row.get("code") or "").strip()
                    for row in schema_rows
                ]
                consistent = bool(
                    class_ids == list(range(len(codes)))
                    and len(codes) > 0
                    and (
                        not schema_rows
                        or (
                            schema_outputs == codes
                            and (not canonical_codes or schema_codes == canonical_codes)
                        )
                    )
                )
                if not consistent:
                    source_trace["label_binding"].update(
                        status="conflict", class_count=None, class_ids=[],
                        mapping_sha256="", reason="class_id/order/code 与冻结类别映射不一致",
                    )
                    source_trace.pop("label_codes", None)
                else:
                    source_trace["label_binding"]["class_ids"] = class_ids
            else:
                # A historical label_codes field may be an unverified claim. It must
                # not survive as if it were the formal verified contract.
                source_trace.pop("label_codes", None)
        else:
            source_trace["label_binding"] = {
                "status": "unknown",
                "source": "unknown",
                "class_count": None,
                "class_ids": [],
                "mapping_sha256": "",
                "schema_sha256": "",
                "source_sha256": source_sha256,
                "algorithm_id": str(source.get("algorithm_id") or ""),
                "version_id": str(source.get("version_id") or ""),
                "reason": "源模型版本不可用，无法取得冻结类别合同",
            }
        preprocessing = params.get("preprocessing") if isinstance(params.get("preprocessing"), Mapping) else {}
        source_trace["preprocessing_contract"] = {
            "status": "declared" if preprocessing else "unknown",
            "owner": preprocessing.get("owner", "caller"),
            "pixel_format": preprocessing.get("pixel_format", ""),
            "channel_format": preprocessing.get("channel_format", ""),
            "letterbox": preprocessing.get("letterbox"),
            "letterbox_mode": preprocessing.get("letterbox_mode", ""),
            "pad_value": preprocessing.get("pad_value"),
            "resize_interpolation": preprocessing.get("resize_interpolation", ""),
            "mean": preprocessing.get("mean"),
            "scale": preprocessing.get("scale"),
            "input_width": params.get("input_width"),
            "input_height": params.get("input_height"),
            "batch": params.get("batch"),
            "dynamic": params.get("dynamic"),
        }
        source_trace["output_contract"] = {
            "status": "declared" if params.get("model_output_contract") else "unsupported",
            "layout": params.get("model_output_contract") or "",
        }
        if diagnostic_hashes:
            from platform_core.conversion import file_record

            directory = jd / "sophon-diagnostic"
            directory.mkdir(exist_ok=False)
            names = self._freeze_numeric_images(directory, diagnostic_files, diagnostic_hashes)
            sophon_onnx_resume["diagnostic_images"] = [file_record(directory / name) for name in names]
        # Admission is created only after all local source/calibration evidence is
        # ready. A copy or staging failure therefore cannot leave a blocked
        # reservation that makes the original request ID unrecoverable.
        admission = self._begin_conversion_admission(
            project_id, source, job_id, self._deploy_request_identity(payload),
        )
        job={"id":job_id,"project_id":project_id,"source_id":payload.source_id,"source_name":src.name,"source_path":str(local_src),"source_meta":{k:v for k,v in source.items() if k!="_resolved_version"},"source_trace":source_trace,"target":payload.target,"resource_id":payload.resource_id,"resource":resource_for_job,"params":params,"requested_params":dict(payload.params or {}),"dataset_id":payload.dataset_id,"calibration_split":payload.calibration_split,"calibration_dir":str(cal_dir) if cal_dir else "","status":"queued","stage":"等待启动","progress":0,"message":"等待启动","created_at":self.dependencies.now_iso(),"updated_at":self.dependencies.now_iso(),"outputs":[],"request_id":str(payload.request_id or ""),"request_identity":self._deploy_request_identity(payload) if payload.request_id else ""}
        if sophon_quality_job is not None:
            job["quality_continuation"] = sophon_quality_job
        portable_conversion = None
        conversion_target = str(payload.target or "").strip().lower()
        should_stage_portable = (
            (resource_mode == "agent" and conversion_target in {"onnx", "rockchip"})
            or (resource_mode == "local" and conversion_target == "onnx")
        )
        if should_stage_portable:
            try:
                portable_conversion = self.dependencies._remote_execution_transport_service().stage_model_conversion(
                    project_id=project_id,
                    task_id=job_id,
                    source_id=payload.source_id,
                    source_path=src,
                    algorithm_id=str(source.get("algorithm_id") or ""),
                    version_id=str(source.get("version_id") or ""),
                    target=payload.target,
                    params=params,
                    calibration_snapshot=portable_calibration,
                )
                job["remote_portability"] = {
                    "status": "ready",
                    "transport": "object-storage-v1",
                    "task_kind": "MODEL_CONVERSION",
                }
            except RemoteExecutionTransportError as error:
                if resource_mode == "agent":
                    raise PlatformError(
                        code=error.code,
                        message="Agent 模型转换准备失败",
                        detail=str(error),
                        solution="请检查模型资产对象存储、源模型完整性、目标参数以及 Agent conversion / conversion.rknn 节点状态后重试。",
                        status_code=error.status_code,
                    ) from error
                # Portable staging remains additive for the existing local path.
                job["remote_portability"] = {
                    "status": "unavailable",
                    "code": error.code,
                    "message": str(error),
                }
        if resource_mode=="remote" and conversion_target != "sophon":
            self._write_deploy_job(project_id,job)
            if admission:
                self._record_conversion_effect(admission, "freeze-inputs", job_id, observation={"source_sha256": source_sha256})
            th=threading.Thread(target=self._sync_remote_deploy_job,args=(project_id,job_id,admission),daemon=True);self.dependencies.DEPLOY_REMOTE_THREADS()[job_id]=th;th.start()
        else:
            request_payload = {
                "algorithm_id": str(source.get("algorithm_id") or source_trace.get("algorithm_id") or ""),
                "version_id": str(source.get("version_id") or source_trace.get("version_id") or ""),
                "source_id": str(source.get("id") or job["source_id"]),
                "job_dir": str(jd),
                "worker_path": str(self.dependencies.BASE_DIR() / "deployment_worker.py"),
                "python_path": sys.executable,
                "execution_mode": resource_mode,
                "target": conversion_target,
            }
            if resource_mode == "remote":
                request_payload["remote_connection"] = {"base_url": resource.get("base_url"), "secret_ref": resource.get("secret_ref")}
            if sophon_onnx_resume:
                request_payload["sophon_onnx_resume"] = sophon_onnx_resume
            if portable_conversion is not None:
                request_payload["remote_execution"] = portable_conversion
            calibration_items = list(
                ((portable_calibration or {}).get("items") or [])
            )
            try:
                with self.dependencies._storage_source_fence(), material_annotation_lifecycle_fence(
                    self.dependencies.project_dir(project_id)
                ):
                    if calibration_items:
                        current_sources = self.dependencies.storage_source_repository()
                        changed_sources = set()
                        for item in calibration_items:
                            calibration_source_id = str(
                                item.get("storage_source_id") or ""
                            )
                            if not calibration_source_id:
                                continue
                            current_source = current_sources.get(calibration_source_id)
                            current_generation = (
                                self.dependencies._storage_source_runtime_generation(current_source)
                                if current_source is not None
                                else None
                            )
                            if current_generation != calibration_source_generations.get(
                                calibration_source_id
                            ):
                                changed_sources.add(calibration_source_id)
                        changed_sources = sorted(changed_sources)
                        if changed_sources:
                            raise PlatformError(
                                "STORAGE_SOURCE_GENERATION_CHANGED",
                                "RKNN 校准存储源在任务准备期间已变化",
                                "、".join(changed_sources),
                                "请刷新校准素材并重新创建转换任务。",
                                409,
                            )
                        assert_material_input_admission(
                            project_id,
                            [str(item.get("image_id") or "") for item in calibration_items],
                            self.dependencies.material_store(project_id),
                            self.dependencies.shared_task_repository(),
                            self.dependencies.shared_task_artifacts(),
                            expected_inputs=calibration_items,
                        )
                    self._write_deploy_job(project_id,job)
                    task_digest = self._conversion_task_digest(request_payload)
                    if admission:
                        self._record_conversion_effect(admission, "create-task", job_id, request_digest=task_digest)
                    self.dependencies.shared_task_artifacts().atomic_write_json(job_id, "request.json", request_payload)
                    self._queue_conversion_task(project_id, job, request_payload, admission)
            except MaterialBatchRequestError as error:
                raise PlatformError(
                    code=error.code,
                    message="模型转换素材已不可安全受理",
                    detail=str(error),
                    solution="请等待素材删除结束后刷新校准集，或取消删除任务后重试。",
                    status_code=error.status_code,
                ) from error
            job["task_id"] = job_id
            self._write_deploy_job(project_id, job)
            if admission:
                task = self.dependencies.shared_task_repository().get(job_id)
                stored = self.dependencies.shared_task_artifacts().read_json(job_id, "request.json", default={})
                if (task is not None and task.project_id == project_id and task.kind is TaskKind.MODEL_CONVERSION
                        and task.payload_ref == "request.json" and stored == request_payload
                        and (job.get("remote_portability") or {}).get("status") != "unavailable"):
                    self._record_conversion_effect(admission, "freeze-inputs", job_id, observation={"source_sha256": source_sha256})
                    proof = {"task_id": task.task_id, "payload_ref": task.payload_ref}
                    self._record_conversion_effect(admission, "create-task", job_id, observation=proof, request_digest=task_digest)
                    self._finish_conversion_admission(admission, job_id, proof)
        return {"ok":True,"job":job}

    def _eligible_rknn_board_nodes(self, chip: str) -> list[dict[str, Any]]:
        chip = str(chip or "").strip().lower()
        if chip not in SUPPORTED_PORTABLE_RKNN_CHIPS:
            return []
        rows = ServiceNodeRepository(self.dependencies.shared_task_repository()).list_public()
        eligible = []
        for node in rows:
            if (
                str(node.get("connection_mode") or "") != "agent"
                or not bool(node.get("online"))
                or "deployment-test.rknn" not in set(node.get("effective_capabilities") or [])
            ):
                continue
            runtime = node.get("runtime")
            runtime = dict(runtime) if isinstance(runtime, Mapping) else {}
            board = runtime.get("rknn_board")
            board = dict(board) if isinstance(board, Mapping) else {}
            if not bool(board.get("available")) or str(board.get("chip") or "").strip().lower() != chip:
                continue
            eligible.append({
                "node_id": str(node.get("node_id") or ""),
                "display_name": str(node.get("display_name") or ""),
                "build_id": str(node.get("build_id") or ""),
                "chip": chip,
                "rknn_lite_version": str(board.get("rknn_lite_version") or ""),
            })
        return eligible

    def _rknn_hardware_validation_context(self, project_id: str, job_id: str) -> dict[str, Any]:
        self.dependencies.get_project(project_id)
        job = self._read_deploy_job(project_id, job_id)
        if str(job.get("target") or "").strip().lower() not in {"rockchip", "rknn"}:
            raise HTTPException(status_code=400, detail="只有 RKNN 转换任务支持瑞芯微板端验证")
        job_dir = self._deploy_job_dir(project_id, job_id).resolve()
        manifest_path = (job_dir / "artifacts" / "manifest.json").resolve()
        if not manifest_path.is_file():
            raise HTTPException(status_code=409, detail="RKNN 转换产物尚未形成可验证 manifest")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raise HTTPException(status_code=409, detail="RKNN 转换 manifest 无法读取")
        target = manifest.get("target") if isinstance(manifest, Mapping) else None
        output = manifest.get("output") if isinstance(manifest, Mapping) else None
        if (
            not isinstance(target, Mapping)
            or str(target.get("kind") or "") != "rockchip"
            or not isinstance(output, Mapping)
        ):
            raise HTTPException(status_code=409, detail="当前转换结果不是可验证的 RKNN 产物")
        chip = str(target.get("chip") or "").strip().lower()
        if chip not in SUPPORTED_PORTABLE_RKNN_CHIPS:
            raise HTTPException(status_code=400, detail=f"当前板端验证不支持芯片 {chip or '未指定'}")

        model_name = Path(str(output.get("file_name") or "")).name
        model_path = (job_dir / "artifacts" / model_name).resolve()
        if (
            not model_name
            or model_path.parent != (job_dir / "artifacts").resolve()
            or model_path.suffix.lower() != ".rknn"
            or not model_path.is_file()
            or model_path.stat().st_size <= 0
        ):
            raise HTTPException(status_code=409, detail="RKNN 模型文件不存在或不可验证")
        expected_sha = str(output.get("sha256") or "").strip().lower()
        try:
            expected_size = int(output.get("size_bytes") or 0)
        except (TypeError, ValueError):
            expected_size = 0
        if (
            not re.fullmatch(r"[0-9a-f]{64}", expected_sha)
            or expected_size <= 0
            or model_path.stat().st_size != expected_size
            or sha256_file(model_path) != expected_sha
        ):
            raise HTTPException(status_code=409, detail="RKNN 模型与转换 manifest 的 size/SHA256 不一致")

        return {
            "job": job,
            "job_dir": job_dir,
            "manifest": manifest,
            "chip": chip,
            "model_name": model_name,
            "model_path": model_path,
            "model_sha256": expected_sha,
            "model_size_bytes": expected_size,
            "hardware_verified": manifest.get("hardware_verified") is True,
            "board_nodes": self._eligible_rknn_board_nodes(chip),
        }

    def v39_rknn_hardware_test_preflight(self, project_id: str, job_id: str):
        context = self._rknn_hardware_validation_context(project_id, job_id)
        nodes = list(context["board_nodes"])
        already_verified = bool(context["hardware_verified"])
        ready = bool(nodes) and not already_verified
        reason = ""
        solution = ""
        if already_verified:
            reason = "该 RKNN 产物已完成板端 Runtime 验证"
        elif not nodes:
            reason = f"当前没有匹配 {str(context['chip']).upper()} 的在线瑞芯微板端节点"
            solution = "请先在对应 Rockchip 设备安装 Node Agent / RKNNLite，并确认节点 ONLINE 且 effective capability 包含 deployment-test.rknn。"
        return {
            "ok": True,
            "ready": ready,
            "already_verified": already_verified,
            "chip": context["chip"],
            "model": {
                "file_name": context["model_name"],
                "size_bytes": context["model_size_bytes"],
                "sha256": context["model_sha256"],
            },
            "board_nodes": nodes,
            "reason": reason,
            "solution": solution,
        }

    def _rknn_hardware_acceptance_report(self, project_id: str, job_id: str) -> dict[str, Any]:
        context = self._rknn_hardware_validation_context(project_id, job_id)
        if not context["hardware_verified"]:
            raise HTTPException(status_code=409, detail="该 RKNN 产物尚未完成真实板端 Runtime 验证")
        manifest = context["manifest"]
        job = context["job"]
        verification = manifest.get("hardware_verification") if isinstance(manifest, Mapping) else None
        job_verification = job.get("hardware_verification") if isinstance(job, Mapping) else None
        if not isinstance(verification, Mapping):
            raise HTTPException(status_code=409, detail="当前板端验收记录缺少 durable hardware_verification 证据")
        chip = str(verification.get("chip") or "").strip().lower()
        task_id = str(verification.get("task_id") or "").strip()
        node_id = str(verification.get("node_id") or "").strip()
        engine = str(verification.get("engine") or "").strip().lower()
        verified_at = str(verification.get("verified_at") or "").strip()
        model_sha = str(verification.get("model_sha256") or "").strip().lower()
        try:
            generation = int(verification.get("execution_generation") or 0)
            model_size = int(verification.get("model_size_bytes") or 0)
            inference_ms = float(verification.get("inference_ms"))
            output_count = int(verification.get("output_count"))
        except (TypeError, ValueError) as error:
            raise HTTPException(status_code=409, detail="当前板端验收记录的数值证据无效") from error
        input_evidence = verification.get("input")
        if not isinstance(input_evidence, Mapping):
            raise HTTPException(status_code=409, detail="当前板端验收记录缺少测试图 evidence")
        input_sha = str(input_evidence.get("sha256") or "").strip().lower()
        try:
            input_size = int(input_evidence.get("size_bytes") or 0)
        except (TypeError, ValueError) as error:
            raise HTTPException(status_code=409, detail="当前板端验收记录的测试图 size 无效") from error
        if (
            chip != str(context["chip"])
            or not task_id
            or generation <= 0
            or not node_id
            or engine != "rknn-lite2"
            or not verified_at
            or model_sha != str(context["model_sha256"])
            or model_size != int(context["model_size_bytes"])
            or not re.fullmatch(r"[0-9a-f]{64}", input_sha)
            or input_size <= 0
            or inference_ms < 0
            or output_count <= 0
        ):
            raise HTTPException(status_code=409, detail="当前板端验收记录不满足完整留证要求")
        if isinstance(job_verification, Mapping):
            if (
                str(job_verification.get("task_id") or "") != task_id
                or str(job_verification.get("node_id") or "") != node_id
                or str(job_verification.get("chip") or "").strip().lower() != chip
            ):
                raise HTTPException(status_code=409, detail="job.json 与 manifest 的板端验收 evidence 不一致")
        target = manifest.get("target") if isinstance(manifest, Mapping) else {}
        return {
            "ok": True,
            "report_version": 1,
            "status": "passed",
            "acceptance_scope": "rknn_runtime_hardware",
            "project_id": str(project_id),
            "conversion_job_id": str(job_id),
            "model": {
                "file_name": context["model_name"],
                "size_bytes": context["model_size_bytes"],
                "sha256": context["model_sha256"],
            },
            "target": {
                "chip": chip,
                "precision": str((target or {}).get("precision") or ""),
            },
            "board": {
                "node_id": node_id,
                "rknn_lite_version": str(verification.get("rknn_lite_version") or ""),
            },
            "verification": {
                "task_id": task_id,
                "execution_generation": generation,
                "verified_at": verified_at,
                "engine": engine,
                "input": {
                    "file_name": Path(str(input_evidence.get("file_name") or "input")).name,
                    "size_bytes": input_size,
                    "sha256": input_sha,
                },
                "inference_ms": inference_ms,
                "output_count": output_count,
                "output_shapes": list(verification.get("output_shapes") or []),
            },
            "accuracy_verified": False,
            # Read-only delivery quality projection for the same conversion job. The
            # RKNN runtime report only proves hardware execution; formal activation
            # still requires bound numeric evidence and is never inferred here.
            "hardware_acceptance": "VERIFIED",
            "device_calls_verified": True,
            "delivery_quality": self._conversion_delivery_quality_projection(project_id, job),
            "statement": "本报告仅证明该 RKNN 产物已在匹配 Rockchip 板卡上完成 RKNNLite Runtime 推理验证，不代表算法准确率或业务效果验收。",
        }

    def v39_rknn_hardware_acceptance_report(self,
        project_id: str,
        job_id: str,
        download: bool = Query(False),
    ):
        report = self._rknn_hardware_acceptance_report(project_id, job_id)
        headers = {}
        if download:
            safe_job = re.sub(r"[^A-Za-z0-9._-]+", "-", str(job_id)).strip("-") or "rknn"
            headers["Content-Disposition"] = f'attachment; filename="rknn-hardware-acceptance-{safe_job}.json"'
        return JSONResponse(content=report, headers=headers)

    async def v39_create_rknn_hardware_test(self,
        project_id: str,
        job_id: str,
        file: UploadFile = File(...),
        *,
        request_id: str = "",
        model_sha256: str = "",
        input_sha256: str = "",
    ):
        if request_id or model_sha256 or input_sha256:
            task_id = self._rknn_hardware_request_task_id(project_id, job_id, request_id)
            image = await file.read()
            if not image:
                raise HTTPException(400, detail="板端验证图片为空")
            if (not re.fullmatch(r"[a-f0-9]{64}", model_sha256)
                    or hashlib.sha256(image).hexdigest() != input_sha256):
                raise HTTPException(409, detail="模型或测试图 SHA256 不匹配")
            return await asyncio.to_thread(self._create_rknn_hardware_request,
                project_id, job_id, task_id, request_id, model_sha256, input_sha256, image, file.filename)
        context = self._rknn_hardware_validation_context(project_id, job_id)
        algorithm_id, version_id = self.dependencies._deploy_job_version_identity(context["job"])
        with self.dependencies._algorithm_version_reference_fence(
            project_id, algorithm_id, version_id,
        ):
            return await self._v39_create_rknn_hardware_test_under_version_fence(
                project_id, job_id, file,
            )

    @staticmethod
    def _rknn_hardware_request_task_id(project_id, job_id, request_id):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{16,80}", request_id):
            raise HTTPException(422, detail="板端验证请求编号无效")
        identity = json.dumps(["rknn-hardware", project_id, job_id, request_id])
        return hashlib.sha256(identity.encode()).hexdigest()[:32]

    def _rknn_hardware_receipt(self, record, frozen, *, status_code=200):
        return JSONResponse(status_code=status_code, content={
            **self.dependencies.public_deployment_test(record),
            "board_nodes": frozen["board_nodes"],
            "source_conversion_job_id": frozen["source_conversion_job_id"],
            "chip": frozen["chip"], "request_id": frozen["request_id"],
            "model_sha256": frozen["model_sha256"], "input_sha256": frozen["input_sha256"],
        })

    def _load_rknn_hardware_request(self, project_id, job_id, request_id):
        self.dependencies.get_project(project_id)
        task_id = self._rknn_hardware_request_task_id(project_id, job_id, request_id)
        record = self.dependencies.shared_task_repository().get(task_id)
        if record is None or record.project_id != project_id or record.kind is not TaskKind.DEPLOYMENT_TEST:
            raise HTTPException(404, detail="板端验证请求尚未登记")
        payload = self.dependencies.shared_task_artifacts().read_json(task_id, record.payload_ref, default={})
        frozen = payload.get("hardware_request") or {}
        if frozen.get("request_id") != request_id or frozen.get("source_conversion_job_id") != job_id:
            raise HTTPException(404, detail="板端验证请求身份不匹配")
        return record, frozen

    def v39_rknn_hardware_test_receipt(self, project_id, job_id, request_id):
        record, frozen = self._load_rknn_hardware_request(project_id, job_id, request_id)
        return self._rknn_hardware_receipt(record, frozen)

    def v39_retry_unstarted_rknn_hardware_test(self, project_id, job_id, request_id):
        from platform_core.deployment.scenario_preparation import creation_lock
        record, frozen = self._load_rknn_hardware_request(project_id, job_id, request_id)
        repository, artifacts = self.dependencies.shared_task_repository(), self.dependencies.shared_task_artifacts()
        identity = (frozen["algorithm_id"], frozen["version_id"])
        with self.dependencies._algorithm_version_reference_fence(project_id, *identity):
            with creation_lock(artifacts, record.task_id):
                record, frozen = self._load_rknn_hardware_request(project_id, job_id, request_id)
                if record.status is TaskStatus.QUEUED and record.retry_of == record.task_id and not record.attempt:
                    return self._rknn_hardware_receipt(record, frozen, status_code=202)
                if (record.status not in {TaskStatus.CANCELLED, TaskStatus.FAILED} or record.attempt
                        or record.worker_id or record.lease_expires_at or any(value is not None for value in (
                            record.process_pid, record.process_create_time, record.process_command_hash,
                        ))):
                    raise HTTPException(409, detail="原板端执行已领取或停止证据不足，不能恢复")
                context = self._rknn_hardware_validation_context(project_id, job_id)
                if (self.dependencies._deploy_job_version_identity(context["job"]) != identity
                        or context["model_sha256"] != frozen["model_sha256"] or context["chip"] != frozen["chip"]
                        or context["hardware_verified"] or not context["board_nodes"]
                        or self._rknn_input_size(context["job"]) != frozen["input_size"]
                        or str(context["manifest"]["target"].get("precision") or "") != frozen["precision"]):
                    raise HTTPException(409, detail="原验证模型、目标或板端条件已变化")
                pending = self._rknn_admission(project_id, *identity, record.task_id, freeze=frozen, resume=True)
                retirement, scope, reservation, _digest = pending
                record = retirement.apply_delivery_writeback(
                    **scope, reservation=reservation, write=lambda: repository.retry(record.task_id),
                )
                self._finish_rknn_admission(pending, record, artifacts.read_json(record.task_id, record.payload_ref))
                return self._rknn_hardware_receipt(record, frozen, status_code=202)

    def _create_rknn_hardware_request(self, project_id, job_id, task_id, request_id, model_sha, input_sha, image, filename):
        self.dependencies.get_project(project_id)
        repository = self.dependencies.shared_task_repository()
        artifacts = self.dependencies.shared_task_artifacts()
        lock = artifacts.artifact_path(task_id, "hardware-request.lock")
        lock.parent.mkdir(parents=True, exist_ok=True)
        with FileLock(str(lock), timeout=60):
            record = repository.get(task_id)
            prior = artifacts.read_json(task_id, "request.json", default={})
            intent = artifacts.read_json(task_id, "hardware-intent.json", default={})
            frozen = prior.get("hardware_request") or intent
            extension = self._rknn_input_extension(filename)
            if frozen and any(frozen.get(key) != value for key, value in {
                "request_id": request_id, "source_conversion_job_id": job_id,
                "model_sha256": model_sha, "input_sha256": input_sha, "input_extension": extension,
            }.items()):
                raise HTTPException(409, detail="板端验证原请求内容已变化")
            if record is not None:
                if (not prior.get("hardware_request") or record.project_id != project_id
                        or record.kind is not TaskKind.DEPLOYMENT_TEST):
                    raise HTTPException(409, detail="板端验证任务编号已被占用")
                pending = self._rknn_admission(project_id, frozen["algorithm_id"], frozen["version_id"], task_id)
                if pending:
                    self._finish_rknn_admission(pending, record, prior)
                return self._rknn_hardware_receipt(record, frozen, status_code=202)
            context = self._rknn_hardware_validation_context(project_id, job_id)
            algorithm, version = self.dependencies._deploy_job_version_identity(context["job"])
            if not algorithm or not version or context["model_sha256"] != model_sha:
                raise HTTPException(409, detail="缺少可核验的算法版本或转换产物已变化")
            def validated_context(expected):
                current = self._rknn_hardware_validation_context(project_id, job_id)
                current_identity = dict(request_id=request_id, source_conversion_job_id=job_id,
                    algorithm_id=algorithm, version_id=version, model_sha256=model_sha, input_sha256=input_sha,
                    chip=current["chip"], board_nodes=current["board_nodes"],
                    input_size=self._rknn_input_size(current["job"]),
                    input_extension=extension,
                    precision=str(current["manifest"]["target"].get("precision") or ""))
                if (current["model_sha256"] != model_sha
                        or self.dependencies._deploy_job_version_identity(current["job"]) != (algorithm, version)
                        or expected and {k: v for k, v in expected.items() if k != "board_nodes"} !=
                                      {k: v for k, v in current_identity.items() if k != "board_nodes"}):
                    raise HTTPException(409, detail="板端验证冻结的转换模型或参数已变化")
                if current["hardware_verified"]:
                    raise HTTPException(409, detail="该 RKNN 产物已完成板端 Runtime 验证")
                return current, current_identity

            with self.dependencies._algorithm_version_reference_fence(project_id, algorithm, version):
                context, current_identity = validated_context(frozen)
                frozen = frozen or current_identity
                self._require_rknn_board_nodes(context)
                admission = self._rknn_admission(
                    project_id, algorithm, version, task_id, freeze=frozen, resume=bool(prior),
                )
                if not intent:
                    artifacts.atomic_write_json(task_id, "hardware-intent.json", frozen)
            if not prior:
                self._create_rknn_hardware_test(project_id, job_id, context, image, filename,
                                                task_id=task_id, hardware_request=frozen, publish=False)
            with self.dependencies._algorithm_version_reference_fence(project_id, algorithm, version):
                validated_context(frozen)
                retirement, scope, reservation, _digest = admission
                record = retirement.apply_delivery_writeback(
                    **scope, reservation=reservation,
                    write=lambda: self._publish_rknn_hardware_task(project_id, task_id, frozen["chip"]),
                )
                self._finish_rknn_admission(admission, record, artifacts.read_json(task_id, "request.json"))
                return self._rknn_hardware_receipt(record, frozen, status_code=202)

    def _rknn_admission(self, project_id, algorithm_id, version_id, task_id, *, freeze=None, resume=False):
        from .algorithm_repository import open_retirement_mutation_store

        path = self.dependencies.DATA_DIR() / "projects" / project_id / "algorithms.json"
        retirement, scope = open_retirement_mutation_store(path)
        owner = f"rknn-admission:{task_id}"
        rows = [row for row in retirement.reservation_list(**scope, algorithm_id=algorithm_id, unresolved_only=True)
                if row["kind"] == "rknn_admission" and row["owner"] == owner]
        if rows:
            if len(rows) != 1 or (freeze is not None and not resume):
                raise HTTPException(409, detail="板端验证准备结果未知，请核对原请求")
            row = rows[0]
            effect = (row.get("evidence") or row.get("evidence_json") or {}).get("delivery_effects", {}).get("create-task", {})
            digest = effect.get("request_digest")
            if not digest or (freeze is not None and digest != self._rknn_admission_digest(freeze)):
                raise HTTPException(409, detail="板端验证原请求身份与预约不一致")
            return retirement, scope, {**row, "version_id": version_id}, digest
        if freeze is None:
            return None
        digest = self._rknn_admission_digest(freeze)
        reservation = retirement.reserve(**scope, algorithm_id=algorithm_id, version_id=version_id,
                                         writer="rknn_board", kind="rknn_admission", owner=owner, steps=["task"], ttl_seconds=3600)
        bound = {**reservation, "version_id": version_id}
        retirement.record_delivery_effect(**scope, reservation=bound, effect_id="create-task", kind="task_admission",
                                          natural_key=task_id, request_digest=digest)
        return retirement, scope, bound, digest

    @staticmethod
    def _rknn_admission_digest(freeze):
        return hashlib.sha256(json.dumps(freeze, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    def _finish_rknn_admission(self, admission, record, request):
        from .version_retirement_store import issue_delivery_evidence

        retirement, scope, reservation, digest = admission
        frozen = request.get("hardware_request") or request.get("retirement_admission") or {}
        if (record.kind is not TaskKind.DEPLOYMENT_TEST or record.project_id != reservation["project_id"]
                or record.payload_ref != "request.json" or self._rknn_admission_digest(frozen) != digest):
            raise HTTPException(409, detail="板端验证受理回执与原请求不一致")
        proof = {"verdict": "done", "natural_key": record.task_id, "project_id": record.project_id,
                 "algorithm_id": reservation["algorithm_id"], "version_id": reservation["version_id"],
                 "conversion_job_id": frozen["source_conversion_job_id"]}
        effect = (reservation.get("evidence") or reservation.get("evidence_json") or {}).get("delivery_effects", {}).get("create-task", {})
        effect_identity = {"effect_id": "create-task", "kind": "task_admission", "natural_key": record.task_id,
                           "request_digest": digest, "observation": proof}
        try:
            if reservation["state"] != "ACTIVE":
                raise PlatformError("RESERVATION_EXPIRED", "预约已转入核对", record.task_id, status_code=409)
            if effect.get("state") != "OBSERVED":
                retirement.record_delivery_effect(**scope, reservation=reservation, **effect_identity)
            retirement.complete_reservation(**scope, reservation_id=reservation["reservation_id"], token=reservation["token"],
                                            evidence=issue_delivery_evidence(reservation, {"task": proof}))
        except PlatformError as error:
            if error.code != "RESERVATION_EXPIRED":
                raise
            reservation_id = reservation["reservation_id"]
            if reservation["state"] == "ACTIVE":
                retirement.expire_reservation(**scope, reservation_id=reservation_id)
            recovery = retirement.reconcile_reservation(**scope, reservation_id=reservation_id, owner=reservation["owner"])
            retirement.observe_recovered_delivery_effect(
                **scope, reservation={**recovery, "version_id": reservation["version_id"]},
                **effect_identity, apply_local=lambda: None,
            )
            retirement.release_reservation(**scope, reservation_id=reservation_id, owner=recovery["owner"], token=recovery["token"],
                                           evidence=issue_delivery_evidence(recovery, {"task": proof}))

    async def _v39_create_rknn_hardware_test_under_version_fence(self,
        project_id: str,
        job_id: str,
        file: UploadFile,
    ):
        context = self._rknn_hardware_validation_context(project_id, job_id)
        return self._create_rknn_hardware_test(project_id, job_id, context, await file.read(), file.filename)

    @staticmethod
    def _rknn_input_size(job):
        params = job.get("params")
        try:
            return int((params if isinstance(params, Mapping) else {}).get("input_size") or 640)
        except (TypeError, ValueError):
            return 640

    def _rknn_input_extension(self, filename):
        extension = Path(filename or "test.jpg").suffix.lower()
        return extension if extension in self.dependencies.IMAGE_EXTS() else ".jpg"

    def _create_rknn_hardware_test(self, project_id, job_id, context, image, filename, *,
                                   task_id=None, hardware_request=None, publish=True):
        chip = str(context["chip"])
        model_path = context["model_path"]
        if context["hardware_verified"]:
            raise HTTPException(status_code=409, detail="该 RKNN 产物已完成板端 Runtime 验证")

        nodes = self._require_rknn_board_nodes(context)
        extension = self._rknn_input_extension(filename)
        task_id = task_id or uuid.uuid4().hex[:12]
        admission = None
        if publish and hardware_request is None and image:
            algorithm_id, version_id = self.dependencies._deploy_job_version_identity(context["job"])
            if algorithm_id and version_id:
                freeze = {"source_conversion_job_id": job_id, "algorithm_id": algorithm_id, "version_id": version_id,
                          "model_sha256": context["model_sha256"], "input_sha256": hashlib.sha256(image).hexdigest(),
                          "input_extension": extension, "chip": chip, "input_size": self._rknn_input_size(context["job"])}
                admission = self._rknn_admission(project_id, algorithm_id, version_id, task_id, freeze=freeze)
        prediction_dir = self.dependencies.project_dir(project_id) / "predictions" / task_id
        prediction_dir.mkdir(parents=True, exist_ok=True)
        input_path = prediction_dir / f"input{extension}"
        input_path.write_bytes(image)
        if input_path.stat().st_size <= 0:
            input_path.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail="板端验证图片为空")

        input_size = self._rknn_input_size(context["job"])
        try:
            remote_execution = self.dependencies._remote_execution_transport_service().stage_rknn_board_validation(
                project_id=project_id,
                task_id=task_id,
                conversion_job_id=job_id,
                model_path=model_path,
                input_path=input_path,
                chip=chip,
                input_size=input_size,
            )
        except RemoteExecutionTransportError as error:
            input_path.unlink(missing_ok=True)
            try:
                prediction_dir.rmdir()
            except OSError:
                pass
            raise PlatformError(
                code=error.code,
                message="RKNN 板端验证准备失败",
                detail=str(error),
                solution="请检查对象存储、RKNN 产物完整性和板端节点状态后重试。",
                status_code=error.status_code,
            ) from error

        request = {
            "execution_mode": "agent",
            "framework": "rknn",
            "runtime_format": "rknn",
            "source_conversion_job_id": job_id,
            "chip": chip,
            "input_size": input_size,
            "model_path": str(model_path),
            "input_path": str(input_path),
            "image_url": self.dependencies._business_file_url(project_id, 'predictions', f'{task_id}/result.jpg'),
            "remote_execution": remote_execution,
        }
        if hardware_request:
            request["hardware_request"] = hardware_request
        elif admission:
            request["retirement_admission"] = freeze
        self.dependencies.shared_task_artifacts().atomic_write_json(task_id, "request.json", request)
        if not publish:
            return None
        if admission:
            retirement, scope, reservation, _digest = admission
            record = retirement.apply_delivery_writeback(
                **scope, reservation=reservation, write=lambda: self._publish_rknn_hardware_task(project_id, task_id, chip),
            )
            self._finish_rknn_admission(admission, record, self.dependencies.shared_task_artifacts().read_json(task_id, "request.json"))
        else:
            record = self._publish_rknn_hardware_task(project_id, task_id, chip)
        return JSONResponse(status_code=202, content={
            **self.dependencies.public_deployment_test(record),
            "board_nodes": nodes,
            "source_conversion_job_id": job_id,
            "chip": chip,
        })

    @staticmethod
    def _require_rknn_board_nodes(context):
        nodes = list(context["board_nodes"])
        if not nodes:
            chip = str(context["chip"])
            raise PlatformError(
                code="RKNN_BOARD_NODE_UNAVAILABLE", message="没有可用的瑞芯微板端验证节点",
                detail=f"需要在线、已授权 deployment-test.rknn 且真实识别为 {chip.upper()} 的 RKNNLite Agent",
                solution="请在对应 RK3566/RK3568/RK3576/RK3588 设备部署 Node Agent，并安装可用的 RKNN-Toolkit-Lite2 后重试。",
                status_code=409,
            )
        return nodes

    def _publish_rknn_hardware_task(self, project_id, task_id, chip):
        return self.dependencies.shared_task_repository().create(TaskRecord.new(
            task_id, project_id, TaskKind.DEPLOYMENT_TEST, "request.json",
            f"deployment-rknn-board:{chip}", required_capabilities=("agent.remote",),
        ))

    def _conversion_history_csc(self, job):
        params=job.get('params') or {}
        csc=params.get('csc') or {}
        return str(csc.get('preset') or 'legacy_unknown') if isinstance(csc,dict) else 'legacy_unknown'


    EXTERNAL_IMPORT_MARKER = "changlian_external_weight"

    def external_conversion_imports(
        self,
        project_id: str,
        *,
        algorithm_id: str = "",
        version_id: str = "",
        target: str = "",
        chip: str = "",
        page: int = 1,
        page_size: int = 20,
    ):
        """Bounded read-only projection of imported external conversion artifacts.

        These rows are owned by ModelArtifact, not by a local conversion job, so
        they are projected beside the job history instead of being written into a
        fake job record. ``source`` and ``status`` say what they really are: an
        imported file, never a local conversion success and never a hardware check.
        """
        page = max(1, int(page))
        page_size = max(1, min(int(page_size), 100))
        service = self._delivery_model_artifact_service()
        offset = (page - 1) * page_size
        try:
            page_rows = service.repository.list_external_imports(
                project_id=str(project_id),
                algorithm_id=str(algorithm_id or ""),
                version_id=str(version_id or ""),
                target=str(target or ""),
                chip_code=str(chip or ""),
                marker=self.EXTERNAL_IMPORT_MARKER,
                limit=page_size,
                offset=offset,
            )
        except Exception as error:
            raise RuntimeError(f"external import projection unavailable: {error}") from error
        versions = {}
        owner = getattr(getattr(self, "dependencies", None), "algorithm_repository", None)
        if algorithm_id and version_id and page_rows["items"]:
            if owner is not None:
                algorithm = owner(project_id).read_one(algorithm_id) or {}
                versions = {str(version.get("id") or ""): version for version in algorithm.get("versions") or []}
        active_version = versions.get(str(version_id))
        live_weights = {
            str(weight.get("weight_id") or ""): weight
            for weight in (active_version or {}).get("external_weights") or []
        }
        items = []
        for row in page_rows["items"]:
            metadata = row.get("metadata") or {}
            storage = str(row.get("storage_status") or "").upper()
            available = storage == "UPLOADED"
            current_status = "UNKNOWN"
            if owner is not None:
                available = False
            if active_version is not None and active_version.get("external_weights_status") != "UNKNOWN":
                current = live_weights.get(str(metadata.get("external_weight_id") or ""), {})
                digest = str(row.get("sha256") or "").lower()
                if not current or current.get("remote_visibility") == "UNOBSERVED":
                    current_status = "HISTORICAL"
                elif (current.get("artifact_id") != row.get("artifact_id")
                      or current.get("download_status") != "DOWNLOADED"
                      or str(current.get("local_sha256") or "").lower() != digest
                      or current.get("cache_scope") != metadata.get("cache_scope")):
                    current_status = "HISTORICAL"
                elif not current.get("remote_sha256_verified") or str(current.get("file_sha256") or "").lower() != digest:
                    current_status = "CONTENT_UNVERIFIED"
                else:
                    current_status = "CURRENT"
                available = storage == "UPLOADED" and current_status == "CURRENT"
            items.append({
                "id": str(row.get("artifact_id") or ""),
                "weight_binding_id": str(row.get("external_import_identity") or ""),
                "source": "changlian_import",
                "status": "imported",
                "algorithm_id": str(row.get("algorithm_id") or ""),
                "version_id": str(row.get("version_id") or ""),
                "target": str(row.get("target") or ""),
                "format": Path(str(row.get("file_name") or "")).suffix.lstrip(".").lower(),
                "chip_code": str(row.get("chip_code") or ""),
                "file_name": str(row.get("file_name") or ""),
                "sha256": str(row.get("sha256") or ""),
                "size_bytes": int(row.get("size_bytes") or 0),
                "storage_status": storage,
                "storage_error": str(row.get("storage_error") or ""),
                "available": available,
                "current_status": current_status,
                "external_version_id": str(metadata.get("external_version_id") or ""),
                "external_weight_id": str(metadata.get("external_weight_id") or ""),
                "external_created_at": str(metadata.get("external_created_at") or ""),
                "external_updated_at": str(metadata.get("external_updated_at") or ""),
                "created_at": str(row.get("created_at") or ""),
            })
        total = int(page_rows["total"])
        return {
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
            # Pagination is authoritative in SQL: "complete" only means this page
            # could be read, and the caller learns about more rows from ``total``.
            "complete": True,
            "has_more": offset + len(items) < total,
        }

    def _conversion_history_page(self, project_id, **query):
        try:
            import_page = query.pop("import_page", 1)
            import_page_size = query.pop("import_page_size", 20)
            if query.get('csc')=='unknown': query['csc']='legacy_unknown'
            page = self.dependencies._CONVERSION_HISTORY_PROJECTION().query(self.dependencies.deploy_root(project_id)/'jobs',
                read_json=self.dependencies.read_json,overlay=self._overlay_durable_deploy_job,csc_value=self._conversion_history_csc,**query)
            try:
                status = str(query.get('status') or '').strip().lower()
                if status and status != 'imported':
                    # A local conversion status filter cannot match imported files;
                    # saying so is honest, silently returning nothing is not.
                    page['external_imports'] = {
                        "items": [], "total": 0, "page": 1,
                        "page_size": int(query.get('page_size') or 20),
                        "complete": True, "has_more": False,
                        "filtered_out_by_status": status,
                    }
                else:
                    page['external_imports'] = self.external_conversion_imports(
                        project_id,
                        algorithm_id=str(query.get('algorithm_id') or ''),
                        version_id=str(query.get('version_id') or ''),
                        target=str(query.get('target') or ''),
                        chip=str(query.get('chip') or ''),
                        page=int(import_page),
                        page_size=int(import_page_size),
                    )
            except Exception as error:
                # Additive partition: the local history must still render, but the
                # import area says the query failed instead of looking empty.
                page['external_imports'] = {
                    "items": [], "total": 0,
                    "page": int(query.get('page') or 1),
                    "page_size": int(query.get('page_size') or 20),
                    "complete": False,
                    "has_more": False,
                    "error": str(error)[:300] or "external import projection failed",
                }
            return page
        except ValueError as error:
            raise HTTPException(422,detail=str(error)) from error

    def _sophon_risk_continuation_projection(self, project_id: str, job: dict, *, full: bool = False):
        """Read-only projection; list/detail polls stay lightweight unless full=True."""
        if (str(job.get("target") or "").strip().lower() != "sophon"
                or str(job.get("status") or "").strip().lower() != "failed"
                or str(job.get("error_code") or "") != "SOPHON_OUTPUT_BINDING_FAILED"):
            return None
        from platform_core.deployment import sophon_risk_continuation as risk
        job_id = str(job.get("id") or "")
        job_dir = self._deploy_job_dir(project_id, job_id)
        task = self.dependencies.shared_task_repository().get(job_id) if job_id else None
        attempt = int(getattr(task, "attempt", 0) or 0) if task is not None else 0
        if (task is None or task.project_id != project_id or task.kind is not TaskKind.MODEL_CONVERSION
                or task.status is not TaskStatus.FAILED or attempt < 1):
            return {
                "schema": risk.SCHEMA, "job_id": job_id, "attempt": attempt,
                "available": False, "status": "unavailable",
                "reasons": ["当前任务尝试不可核验或不是失败终态"],
                "risk": {}, "artifact": None, "labels": [], "confirmation": None,
            }
        try:
            return risk.project(job_dir, job, full=full, expected_attempt=attempt,
                                data_dir=Path(self.dependencies.DATA_DIR()) if full else None)
        except Exception as error:  # noqa: BLE001 - read projection degrades safely
            return {
                "schema": risk.SCHEMA, "job_id": job_id, "attempt": attempt,
                "available": False, "status": "unavailable",
                "reasons": [f"资格核验失败：{type(error).__name__}"],
                "risk": {}, "artifact": None, "labels": [], "confirmation": None,
            }

    def v39_preview_sophon_risk_continuation(self, project_id: str, job_id: str):
        """Targeted full read-only verification when a confirmation window is opened."""
        self.dependencies.get_project(project_id)
        job = self._read_deploy_job(project_id, job_id)
        projection = self._sophon_risk_continuation_projection(project_id, job, full=True)
        if projection is None:
            raise HTTPException(404, detail="当前转换记录没有算能输出归属风险确认入口")
        return projection

    def _external_publish_service_for_risk_confirmation(self):
        from platform_core.external_algorithm_publish import ExternalAlgorithmPublishService
        dep = self.dependencies
        return ExternalAlgorithmPublishService(
            data_dir=Path(dep.DATA_DIR()), project_dir=dep.project_dir,
            algorithms_file=dep.algorithms_file,
            external_secret_store_factory=dep._v35_secret_store,
            storage_sources_factory=dep.storage_source_repository,
            storage_credentials_factory=dep.storage_credentials,
        )

    def v39_confirm_sophon_risk_continuation(self, project_id: str, job_id: str,
                                            payload: Mapping[str, Any], *, actor_id: str = ""):
        """Confirm and continue same-attempt archive/registration/single-weight send."""
        from platform_core.deployment import sophon_risk_continuation as risk
        self.dependencies.get_project(project_id)
        if not isinstance(payload, Mapping):
            raise PlatformError("SOPHON_RISK_CONFIRMATION_REQUIRED", "风险确认请求格式无效", "",
                                "请确认已核对风险后再提交。", 422)
        if (str(payload.get("schema") or "") != risk.REQUEST_SCHEMA
                or str(payload.get("action") or "") != risk.REQUEST_ACTION
                or payload.get("acknowledged") is not True):
            raise PlatformError("SOPHON_RISK_CONFIRMATION_REQUIRED",
                                "需要明确确认已知风险并继续", "",
                                "请勾选确认已知风险并继续；不会重跑转换。", 422)
        if not str(actor_id or "").strip():
            raise PlatformError("AUTH_REQUIRED", "请先登录平台后再确认转换风险", "",
                                "登录后重试。", 401)
        publisher = getattr(self.dependencies, "_authorize_external_publish_actor", None)
        if callable(publisher):
            publisher(str(actor_id or ""), project_id)
        job = self._read_deploy_job(project_id, job_id)
        task = self.dependencies.shared_task_repository().get(job_id)
        if (task is None or task.project_id != project_id or task.kind is not TaskKind.MODEL_CONVERSION
                or task.status is not TaskStatus.FAILED
                or int(task.attempt or 0) < 1):
            raise PlatformError("SOPHON_RISK_CONFIRMATION_INELIGIBLE",
                                "当前任务不是可接续的失败转换任务", str(job_id),
                                "仅当前项目与当前失败 attempt 的诊断产物可确认。", 409)
        attempt = int(task.attempt)
        expected = payload.get("expected_attempt")
        if expected is not None:
            try:
                expected_int = int(expected)
            except (TypeError, ValueError):
                raise PlatformError("SOPHON_RISK_CONFIRMATION_REQUIRED", "expected_attempt 格式无效",
                                    str(expected)[:80], "刷新记录后重试。", 422) from None
            if expected_int != attempt:
                raise PlatformError("SOPHON_RISK_CONFIRMATION_IDENTITY_CHANGED",
                                    "确认请求绑定的任务尝试已变化", str(job_id),
                                    "请刷新当前记录后重新确认；不新建转换任务。", 409)
        artifact_sha = str(payload.get("artifact_sha256") or "").strip().lower()
        if artifact_sha and not re.fullmatch(r"[0-9a-f]{64}", artifact_sha):
            raise PlatformError("SOPHON_RISK_CONFIRMATION_REQUIRED", "artifact_sha256 格式无效", "",
                                "刷新记录后重试。", 422)
        return risk.confirm(
            self._deploy_job_dir(project_id, job_id), job,
            project_id=project_id, expected_attempt=attempt, actor_id=str(actor_id or ""),
            data_dir=Path(self.dependencies.DATA_DIR()),
            publish_service_factory=self._external_publish_service_for_risk_confirmation,
            business_file_url=self.dependencies._business_file_url,
            expected_artifact_sha256=artifact_sha,
        )

    def _sophon_quality_projection_for_list(self, project_id: str, job: dict):
        """Attach the same explicit confirmability projection to list rows.

        Only genuine Sophon numeric-tolerance failures are projected; other
        rows return None so list contracts stay bounded and unchanged.
        """
        if (str(job.get("target") or "").lower() != "sophon"
                or str(job.get("status") or "").lower() != "failed"
                or job.get("error_code") != "SOPHON_TRANSFORM_NUMERIC_FAILED"):
            return None
        job_id = str(job.get("id") or "")
        task = self.dependencies.shared_task_repository().get(job_id) if job_id else None
        receipt = {}
        if (task and task.project_id == project_id and task.kind is TaskKind.MODEL_CONVERSION
                and task.status is TaskStatus.FAILED and task.result_ref):
            receipt = self.dependencies.shared_task_artifacts().read_json(job_id, task.result_ref, default={})
            if receipt.get("job_id") != job_id:
                receipt = {}
        return self._sophon_quality_projection(project_id, job, task, receipt)

    def v39_list_deploy_jobs(self, project_id: str):
        # Preserve the generic legacy response; version views use their scoped projection.
        root=self.dependencies.deploy_root(project_id)/'jobs';rows=[]
        for jf in root.glob('*/job.json'):
            job=self._overlay_durable_deploy_job(self.dependencies.read_json(jf,{}))
            if job:rows.append(job)
        rows.sort(key=lambda row:row.get('created_at',''),reverse=True)
        rows=rows[:100]
        for job in rows:
            projection = self._sophon_quality_projection_for_list(project_id, job)
            if projection is not None:
                job["sophon_quality_continuation"] = projection
            warning = self._sophon_quality_warning_projection(job)
            if warning is not None:
                job["sophon_quality_warning"] = warning
            numeric_warning = self._numeric_quality_warning_projection(job)
            if numeric_warning is not None:
                job["numeric_quality_warning"] = numeric_warning
            candidate = self._sophon_candidate_projection(job)
            if candidate is not None:
                job["sophon_candidate"] = candidate
            risk_projection = self._sophon_risk_continuation_projection(project_id, job)
            if risk_projection is not None:
                job["sophon_risk_continuation"] = risk_projection
        return {'ok':True,'items':rows}

    def _delivery_model_artifact_service(self, ) -> ModelArtifactService:
        """Read-only ModelArtifact owner used by delivery quality projections."""
        return ModelArtifactService(
            data_dir=self.dependencies.DATA_DIR(),
            project_dir=self.dependencies.project_dir,
            algorithms_file=self.dependencies.algorithms_file,
            storage_sources_factory=self.dependencies.storage_source_repository,
            storage_credentials_factory=self.dependencies.storage_credentials,
        )

    def _model_artifact_quality_row(self, row: Mapping[str, Any]) -> Dict[str, Any]:
        """One fail-closed read-only quality row (never raises, never writes)."""
        try:
            quality = delivery_artifact_quality_preflight(self.dependencies.DATA_DIR(), row)
        except Exception as error:  # noqa: BLE001 - projection degrades readably
            quality = {
                "schema": "delivery-quality-preflight-v1",
                "target": str(row.get("target") or ""),
                "formal_activation_eligible": False,
                "present_as_formal_activation": False,
                "delivery_presentation": "UNVERIFIED_ATTACHMENT",
                "hardware_acceptance": "NOT_VERIFIED",
                "present_as_hardware_accepted": False,
                "attachment_delivery_allowed": False,
                "numeric_status_alone_is_sufficient": False,
                "code": "ELIGIBILITY_CHECK_FAILED",
                "reasons": [f"{type(error).__name__}: {error}"[:300]],
            }
        return {
            "artifact_id": str(row.get("artifact_id") or ""),
            "target": str(row.get("target") or ""),
            "file_name": str(row.get("file_name") or ""),
            "sha256": str(row.get("sha256") or ""),
            "quality_preflight": quality,
            "formal_activation_eligible": bool(quality.get("formal_activation_eligible")),
            "present_as_formal_activation": bool(quality.get("present_as_formal_activation")),
            "delivery_presentation": str(quality.get("delivery_presentation") or "UNVERIFIED_ATTACHMENT"),
            "hardware_acceptance": str(quality.get("hardware_acceptance") or "NOT_VERIFIED"),
            "present_as_hardware_accepted": bool(quality.get("present_as_hardware_accepted")),
            "attachment_delivery_allowed": bool(quality.get("attachment_delivery_allowed")),
            "numeric_status_alone_is_sufficient": False,
            "code": str(quality.get("code") or ""),
            "reasons": list(quality.get("reasons") or []),
        }

    def _version_delivery_quality(self,
        project_id: str, algorithm_id: str, version_id: str,
    ) -> Dict[str, Any]:
        """Opt-in, read-only delivery quality for one algorithm version.

    Uses the same ModelArtifact discovery as the delivery/publish path, so a
    legal but unverified conversion remains an attachment while only really
    eligible evidence can present as formal activation. No device/external
    platform call and no write.
    """
        service = self._delivery_model_artifact_service()
        reasons: List[str] = []
        rows: List[Mapping[str, Any]] = []
        try:
            algorithm, version = service._current_version(project_id, algorithm_id, version_id)
            if algorithm is None:
                reasons.append("ALGORITHM_NOT_FOUND")
            elif version is None:
                reasons.append("ALGORITHM_VERSION_NOT_FOUND")
            else:
                rows = service.discover_version_artifacts(project_id, algorithm, version)
        except Exception as error:  # noqa: BLE001 - read projection never breaks
            reasons.append(f"ARTIFACT_DISCOVERY_FAILED: {type(error).__name__}"[:300])
        artifacts = [self._model_artifact_quality_row(row) for row in rows]
        formal = [row for row in artifacts if row["formal_activation_eligible"]]
        attachments = [
            row for row in artifacts
            if row["attachment_delivery_allowed"] and not row["formal_activation_eligible"]
        ]
        if not artifacts:
            reasons.append("NO_DELIVERABLE_ARTIFACTS")
        formal_activation_eligible = bool(artifacts) and len(formal) == len(artifacts)
        return {
            "schema": "version-delivery-quality-v1",
            "project_id": str(project_id),
            "algorithm_id": str(algorithm_id),
            "version_id": str(version_id),
            "dry_run": False,
            "device_calls": False,
            "external_platform_calls": False,
            "numeric_status_alone_is_sufficient": False,
            "formal_activation_eligible": formal_activation_eligible,
            "present_as_formal_activation": formal_activation_eligible,
            "delivery_presentation": "FORMAL_ACTIVATION" if formal_activation_eligible else "UNVERIFIED_ATTACHMENT",
            "hardware_acceptance": "NOT_VERIFIED",
            "present_as_hardware_accepted": False,
            "attachment_delivery_allowed": bool(attachments),
            "artifacts": artifacts,
            "reasons": list(dict.fromkeys(reasons)),
        }

    def _conversion_delivery_quality_projection(self,
        project_id: str, job: Mapping[str, Any],
    ) -> Dict[str, Any]:
        """Read-only conversion/delivery quality projection for one conversion job.

    Reuses ``delivery_artifact_quality_preflight`` (and therefore
    ``assert_delivery_quality_eligibility``) on the registered ModelArtifact
    rows. Raw job outputs remain downloadable/archivable but are never
    presented as formal activation or hardware acceptance. Never writes, never
    calls a device or an external platform; failures degrade to readable
    reasons instead of a 500.
    """
        job = job if isinstance(job, Mapping) else {}
        job_id = str(job.get("id") or "")
        artifacts: List[Dict[str, Any]] = []
        reasons: List[str] = []
        try:
            rows = (
                self._delivery_model_artifact_service().repository.list_by_conversion_job(
                    project_id, job_id,
                ) if job_id else []
            )
        except Exception as error:  # noqa: BLE001 - projection must never break reads
            rows = []
            reasons.append(f"MODEL_ARTIFACT_READ_FAILED: {type(error).__name__}"[:300])
        for row in rows:
            artifacts.append(self._model_artifact_quality_row(row))
        raw_outputs: List[Dict[str, Any]] = []
        job_root = self._deploy_job_dir(project_id, job_id) if job_id else None
        for output in job.get("outputs") or []:
            if not isinstance(output, Mapping) or not output.get("rel"):
                continue
            raw_path = Path(str(output.get("path") or ""))
            available = bool(raw_path.is_file())
            if not available and job_root is not None:
                try:
                    available = self.dependencies._resolve_business_file(
                        project_id, "deployment", f"jobs/{job_id}/{output.get('rel')}",
                    ).path.is_file()
                except Exception:  # noqa: BLE001 - archive availability is evidence only
                    available = False
            raw_outputs.append({
                "name": str(output.get("name") or ""),
                "rel": str(output.get("rel") or ""),
                "sha256": str(output.get("sha256") or ""),
                "archive_download_allowed": available,
                "delivery_presentation": "ARCHIVE_DOWNLOAD_ONLY" if available else "UNAVAILABLE",
                "formal_activation_eligible": False,
                "present_as_formal_activation": False,
                "hardware_acceptance": "NOT_VERIFIED",
            })
        formal = [row for row in artifacts if row["formal_activation_eligible"]]
        attachments = [row for row in artifacts if row["attachment_delivery_allowed"] and not row["formal_activation_eligible"]]
        if not artifacts:
            reasons.append("MODEL_ARTIFACT_NOT_REGISTERED")
        formal_activation_eligible = bool(artifacts) and len(formal) == len(artifacts)
        hardware_verified = bool(artifacts) and all(
            row.get("hardware_acceptance") == "VERIFIED"
            and row.get("present_as_hardware_accepted") is True
            for row in artifacts
        )
        return {
            "schema": "conversion-delivery-quality-v1",
            "conversion_job_id": job_id,
            "project_id": str(project_id),
            "dry_run": False,
            "device_calls": False,
            "external_platform_calls": False,
            "numeric_status_alone_is_sufficient": False,
            "hardware_verified": hardware_verified,
            "hardware_acceptance": "VERIFIED" if hardware_verified else "NOT_VERIFIED",
            "present_as_hardware_accepted": hardware_verified,
            "archive_download_allowed": any(row["archive_download_allowed"] for row in raw_outputs),
            "attachment_delivery_allowed": bool(attachments),
            "formal_activation_eligible": formal_activation_eligible,
            "present_as_formal_activation": formal_activation_eligible,
            "delivery_presentation": "FORMAL_ACTIVATION" if formal_activation_eligible else "UNVERIFIED_ATTACHMENT",
            "artifacts": artifacts,
            "unregistered_outputs": raw_outputs,
            "reasons": list(dict.fromkeys(reasons)),
        }

    def _sophon_quality_warning_projection(self, job: dict):
        from platform_core.deployment.sophon_warning import public_warning
        return public_warning(job.get("sophon_quality_warning")) if isinstance(job, dict) else None

    def _numeric_quality_warning_projection(self, job: dict):
        from platform_core.deployment.sophon_warning import public_warning
        return public_warning(job.get("numeric_quality_warning")) if isinstance(job, dict) else None

    def _sophon_candidate_projection(self, job: dict):
        from platform_core.deployment.sophon_candidate import public_candidate_projection
        return public_candidate_projection(job.get("sophon_candidate")) if isinstance(job, dict) else None

    def v39_get_deploy_job(self, project_id: str, job_id: str):
        job = self._read_deploy_job(project_id,job_id)
        result = {**job, "delivery_quality": self._conversion_delivery_quality_projection(project_id, job)}
        warning = self._sophon_quality_warning_projection(job)
        if warning is not None:
            result["sophon_quality_warning"] = warning
        numeric_warning = self._numeric_quality_warning_projection(job)
        if numeric_warning is not None:
            result["numeric_quality_warning"] = numeric_warning
        candidate = self._sophon_candidate_projection(job)
        if candidate is not None:
            result["sophon_candidate"] = candidate
        if job.get("target") == "sophon" and job.get("status") == "failed":
            task = self.dependencies.shared_task_repository().get(job_id)
            receipt = {}
            if (task and task.project_id == project_id and task.kind is TaskKind.MODEL_CONVERSION
                    and task.status is TaskStatus.FAILED and task.result_ref):
                receipt = self.dependencies.shared_task_artifacts().read_json(job_id, task.result_ref, default={})
                if receipt.get("job_id") == job_id:
                    result["sophon_resume"] = [stage for stage in ("bmodel", "onnx")
                        if (receipt.get(f"sophon_{stage}_checkpoint") or {}).get("attempt") == task.attempt]
                    result["sophon_diagnostic_available"] = (
                        "bmodel" in result["sophon_resume"]
                        and (receipt.get("sophon_bmodel_checkpoint") or {}).get("supplemental") is True
                    )
            result["sophon_quality_continuation"] = self._sophon_quality_projection(project_id, job, task, receipt)
        risk_projection = self._sophon_risk_continuation_projection(project_id, job)
        if risk_projection is not None:
            result["sophon_risk_continuation"] = risk_projection
        return result

    def _numeric_conversion_dir(self, project_id: str, verification_id: str) -> Path:
        if not re.fullmatch(r"nv_[a-f0-9]{24}", str(verification_id or "")):
            raise HTTPException(status_code=422, detail="数值验证 ID 不合法")
        return self.dependencies.deploy_root(project_id) / "numeric-validations" / verification_id

    def _numeric_frozen_imgsz(self, params: dict) -> list:
        """Only an explicitly frozen conversion size may drive numeric comparison."""
        params = params if isinstance(params, dict) else {}
        if not any(key in params for key in ("input_size", "input_height", "input_width")):
            return []
        try:
            from platform_core.conversion import conversion_input_shape
            height, width = conversion_input_shape(params)
        except (TypeError, ValueError):
            return []
        return [height, width]

    def _numeric_conversion_artifact(self, job_dir: Path, manifest: dict, suffix: str, *, required: bool) -> tuple[Path | None, str]:
        """Resolve a unique frozen output, never the alphabetically first artifact."""
        root = (job_dir / "artifacts").resolve()
        records = manifest.get("outputs") if isinstance(manifest.get("outputs"), list) else []
        recorded = [row for row in records if isinstance(row, dict)
                    and str(row.get("name") or "").lower().endswith(suffix)]
        if records:
            if len(recorded) != 1:
                if not required and not recorded:
                    return None, "not_applicable"
                raise HTTPException(status_code=409, detail=f"转换 manifest 中 {suffix} 产物身份不唯一或缺失")
            row = recorded[0]
            relative = Path(str(row["name"]))
            if relative.is_absolute() or ".." in relative.parts:
                raise HTTPException(status_code=409, detail="转换 manifest 包含越界产物路径")
            path = (root / relative).resolve()
        else:
            candidates = sorted(root.glob(f"*{suffix}"))
            if not candidates and not required:
                return None, "not_applicable"
            if len(candidates) != 1:
                raise HTTPException(status_code=409, detail=f"无法唯一确认历史 {suffix} 转换产物")
            path = candidates[0].resolve()
            row = {}
        if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size <= 0:
            raise HTTPException(status_code=409, detail=f"{suffix} 产物缺失、为空或越过冻结目录")
        expected_sha = str(row.get("sha256") or "")
        if expected_sha and expected_sha != sha256_file(path):
            raise HTTPException(status_code=409, detail=f"{suffix} 产物 SHA256 与转换 manifest 不一致")
        expected_size = row.get("size_bytes")
        if expected_size is not None and (type(expected_size) is not int or expected_size != path.stat().st_size):
            raise HTTPException(status_code=409, detail=f"{suffix} 产物大小与转换 manifest 不一致")
        return path, "verified" if expected_sha else "unverified"

    def _numeric_conversion_public(self, project_id: str, verification_id: str) -> dict:
        directory = self._numeric_conversion_dir(project_id, verification_id)
        receipt = self.dependencies.read_json(directory / "request.json", {})
        if receipt.get("project_id") != project_id:
            raise HTTPException(status_code=404, detail="数值验证记录不存在")
        task = self.dependencies.shared_task_repository().get(verification_id)
        if task is None or task.kind is not TaskKind.MODEL_CONVERSION or task.project_id != project_id:
            raise HTTPException(status_code=404, detail="数值验证任务不存在")
        result = self.dependencies.read_json(directory / "result.json", {})
        return {"id": verification_id, "conversion_job_id": receipt["conversion_job_id"],
                "created_at": receipt.get("created_at"), "task": task_to_public(task, self.dependencies.shared_task_repository()),
                "result": result if result else None}

    def v39_list_numeric_validations(self, project_id: str, job_id: str):
        self._read_deploy_job(project_id, job_id)
        root = self.dependencies.deploy_root(project_id) / "numeric-validations"
        rows = []
        for directory in sorted(root.glob("nv_*/request.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:300] if root.exists() else []:
            receipt = self.dependencies.read_json(directory, {})
            if receipt.get("project_id") == project_id and receipt.get("conversion_job_id") == job_id:
                try:
                    rows.append(self._numeric_conversion_public(project_id, directory.parent.name))
                except HTTPException:
                    continue
            if len(rows) >= 20:
                break
        return {"ok": True, "items": rows}

    def v39_get_numeric_validation(self, project_id: str, job_id: str, verification_id: str):
        self._read_deploy_job(project_id, job_id)
        result = self._numeric_conversion_public(project_id, verification_id)
        if result["conversion_job_id"] != job_id:
            raise HTTPException(status_code=404, detail="数值验证任务不属于当前转换")
        return {"ok": True, **result}

    @staticmethod
    def _numeric_verification_id(project_id: str, job_id: str, request_id: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_-]{12,80}", request_id):
            raise HTTPException(status_code=422, detail="数值验证请求 ID 不合法")
        return "nv_" + hashlib.sha256(f"{project_id}:{job_id}:{request_id}".encode()).hexdigest()[:24]

    def v39_find_numeric_validation(self, project_id: str, job_id: str, request_id: str):
        verification_id = self._numeric_verification_id(project_id, job_id, request_id)
        result = self.v39_get_numeric_validation(project_id, job_id, verification_id)
        receipt = self.dependencies.read_json(self._numeric_conversion_dir(project_id, verification_id) / "request.json", {})
        if receipt.get("request_id") != request_id:
            raise HTTPException(status_code=404, detail="数值验证请求不存在")
        return result

    def v39_validate_sophon_candidate(self, project_id, job_id, files, request_id):
        self.dependencies._authorize_business_file_project(project_id)
        self._deploy_request_job_id(project_id, request_id)
        job = self._read_deploy_job(project_id, job_id)
        if job.get("target") != "sophon" or job.get("status") != "failed":
            raise HTTPException(409, detail="只有正式失败任务保留的 Sophon 候选可提交诊断验证")
        if not 3 <= len(files) <= 6:
            raise HTTPException(422, detail="请选择 3 至 6 张独立诊断图片")
        hashes = []
        for image in files:
            image.file.seek(0)
            value = image.file.read(10 * 1024 * 1024 + 1)
            if len(value) > 10 * 1024 * 1024:
                raise HTTPException(413, detail="诊断图片单张不能超过 10 MB")
            hashes.append(hashlib.sha256(value).hexdigest())
            image.file.seek(0)
        params = dict(job.get("requested_params") or {})
        params.pop("sophon_resume_onnx_from", None)
        params.update(sophon_resume_bmodel_from=job_id, sophon_diagnostic_sha256=hashes)
        return self.v39_create_deploy_job(
            project_id, DeployJobReq(source_id=job["source_id"], resource_id=job["resource_id"],
                                     target="sophon", request_id=request_id, params=params),
            diagnostic_files=files,
        )

    @staticmethod
    def _freeze_numeric_images(images_dir, files, expected_samples):
        names = []
        total = 0
        for index, file in enumerate(files):
            suffix = Path(file.filename or "").suffix.lower()
            if suffix not in {".jpg", ".jpeg", ".png", ".webp", ".bmp"}:
                raise HTTPException(status_code=422, detail=f"第 {index+1} 张不是允许的图片格式")
            name = f"image_{index+1:02d}{suffix}"
            size = 0
            hasher = hashlib.sha256() if expected_samples else None
            with (images_dir / name).open("wb") as output:
                while True:
                    chunk = file.file.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    total += len(chunk)
                    if size > 10 * 1024 * 1024 or total > 60 * 1024 * 1024:
                        raise HTTPException(status_code=413, detail="单图不能超过 10 MB，整批不能超过 60 MB")
                    output.write(chunk)
                    if hasher is not None:
                        hasher.update(chunk)
            if hasher is not None and hasher.hexdigest() != expected_samples[index]:
                raise HTTPException(409, detail="上传的验证样本与已确认摘要不一致")
            from PIL import Image
            try:
                with Image.open(images_dir / name) as picture:
                    if picture.width * picture.height > 24_000_000:
                        raise ValueError("图片像素超过 2400 万")
                    picture.verify()
            except Exception as error:
                raise HTTPException(status_code=422, detail=f"第 {index+1} 张图片无法解码：{error}") from error
            names.append(name)
        return names

    def v39_create_numeric_validation(self,
        project_id: str, job_id: str, files: List[UploadFile] = File(...),
        request_id: str = Form(""),
        confidence: float = Form(0.25), nms_iou: float = Form(0.7),
        *, sample_sha256: str = "",
    ):
        """Freeze real samples and enqueue PT-vs-ONNX only; never assert BMODEL pass."""
        # Direct in-process callers (including legacy tests) receive the FastAPI
        # Form parameter descriptor rather than an HTTP-decoded default value.
        confidence = float(confidence) if isinstance(confidence, (int, float)) else 0.25
        nms_iou = float(nms_iou) if isinstance(nms_iou, (int, float)) else 0.7
        job = self._read_deploy_job(project_id, job_id)
        if str(job.get("status") or "").lower() not in {"done", "blocked_by_hardware"}:
            raise HTTPException(status_code=409, detail="转换产物尚未完成，无法进行数值比较")
        if not 1 <= len(files) <= 12:
            raise HTTPException(status_code=422, detail="每批请选择 1～12 张真实图片")
        expected_samples = sample_sha256.split(",") if sample_sha256 else []
        if expected_samples and (not request_id or len(expected_samples) != len(files)
                or any(not re.fullmatch(r"[0-9a-f]{64}", digest) for digest in expected_samples)):
            raise HTTPException(422, detail="验证样本摘要与请求身份不一致")
        if (not math.isfinite(confidence) or not 0 < confidence < 1
                or not math.isfinite(nms_iou) or not 0 < nms_iou < 1):
            raise HTTPException(status_code=422, detail="验证置信度和 NMS IoU 必须在 0 与 1 之间")
        job_dir = self._deploy_job_dir(project_id, job_id).resolve()
        source_path = Path(str(job.get("source_path") or "")).resolve()
        manifest = self.dependencies.read_json(job_dir / "artifacts" / "manifest.json", {})
        onnx_path, onnx_identity = self._numeric_conversion_artifact(job_dir, manifest, ".onnx", required=True)
        bmodel_path, bmodel_identity = self._numeric_conversion_artifact(job_dir, manifest, ".bmodel", required=False)
        if not source_path.is_file() or source_path.suffix.lower() not in {".pt", ".pth"}:
            raise HTTPException(status_code=422, detail="源版本不是可用 PT，暂无法进行 PT／ONNX 比较")
        if not source_path.is_relative_to(job_dir):
            raise HTTPException(status_code=409, detail="源模型不在本次转换的冻结目录中")
        source_sha = str((job.get("source_trace") or {}).get("sha256") or "")
        if source_sha and source_sha != sha256_file(source_path):
            raise HTTPException(status_code=409, detail="冻结 PT 源权重 SHA256 不一致")
        verification_id = (self._numeric_verification_id(project_id, job_id, request_id)
                           if request_id else "nv_" + uuid.uuid4().hex[:24])
        directory = self._numeric_conversion_dir(project_id, verification_id)
        created_directory = False
        (self.dependencies.deploy_root(project_id) / "numeric-validations").mkdir(parents=True, exist_ok=True)
        lock_root = self.dependencies.DATA_DIR() / "task_runtime" / "conversion_create_locks"
        lock_root.mkdir(parents=True, exist_ok=True)
        try:
            with FileLock(str(lock_root / f"{verification_id}.lock"), timeout=30):
                if (directory / "request.json").is_file():
                    receipt = self.dependencies.read_json(directory / "request.json", {})
                    if receipt.get("project_id") != project_id or receipt.get("conversion_job_id") != job_id or receipt.get("request_id") != request_id:
                        raise HTTPException(status_code=409, detail="相同验证请求标识已有不同任务")
                    if float(receipt.get("confidence", 0.25)) != confidence or float(receipt.get("nms_iou", 0.7)) != nms_iou:
                        raise HTTPException(status_code=409, detail="相同请求 ID 的验证阈值不同，请发起新验证")
                    if (receipt.get("sample_sha256") or []) != expected_samples:
                        raise HTTPException(409, detail="原验证样本摘要不一致")
                    if expected_samples:
                        total = 0
                        for file, expected in zip(files, expected_samples):
                            hasher = hashlib.sha256()
                            size = 0
                            while chunk := file.file.read(1024 * 1024):
                                size += len(chunk)
                                total += len(chunk)
                                if size > 10 * 1024 * 1024 or total > 60 * 1024 * 1024:
                                    raise HTTPException(413, detail="单图不能超过 10 MB，整批不能超过 60 MB")
                                hasher.update(chunk)
                            if hasher.hexdigest() != expected:
                                raise HTTPException(409, detail="重选的验证样本与原请求不一致")
                    return {"ok": True, "idempotent": True, **self._numeric_conversion_public(project_id, verification_id)}
                if directory.exists():
                    raise HTTPException(status_code=409, detail="验证任务准备状态未知，请核对原请求")
                source_meta = job.get("source_meta") or {}
                source_id = str(job.get("source_id") or "")
                reservation = None
                if source_meta.get("kind") == "algorithm_version" or source_id.startswith("version::"):
                    from .algorithm_repository import open_retirement_mutation_store, refuse_retired_version_mutation

                    source_parts = source_id.split("::") if source_id.startswith("version::") else []
                    algorithm_id = str(source_meta.get("algorithm_id") or (source_parts[1] if len(source_parts) == 3 else ""))
                    version_id = str(source_meta.get("version_id") or (source_parts[2] if len(source_parts) == 3 else ""))
                    if not algorithm_id or not version_id or (source_parts and source_parts != ["version", algorithm_id, version_id]):
                        raise HTTPException(status_code=409, detail="转换任务的算法版本身份不一致")
                    catalog = self.dependencies.DATA_DIR() / "projects" / project_id / "algorithms.json"
                    refuse_retired_version_mutation(catalog, algorithm_id, version_id)
                    retirement, retirement_scope = open_retirement_mutation_store(catalog)
                    reservation = retirement.reserve(
                        **retirement_scope, algorithm_id=algorithm_id, version_id=version_id,
                        writer="numeric_validation", kind="task_admission", owner=verification_id, steps=["task"],
                    )
                    reservation["version_id"] = version_id
                    retirement.record_delivery_effect(
                        **retirement_scope, reservation=reservation, effect_id="freeze-inputs",
                        kind="task_input_freeze", natural_key=verification_id,
                    )
                images_dir = directory / "images"
                images_dir.mkdir(parents=True, exist_ok=False)
                created_directory = True
                names = self._freeze_numeric_images(images_dir, files, expected_samples)
                onnx_evidence = manifest.get("onnx") if isinstance(manifest.get("onnx"), dict) else {}
                source_evidence = manifest.get("source") if isinstance(manifest.get("source"), dict) else {}
                frozen_preprocessing = source_evidence.get("preprocessing_contract") if isinstance(source_evidence.get("preprocessing_contract"), dict) else {}
                request_preprocessing = (job.get("params") or {}).get("preprocessing") if isinstance((job.get("params") or {}).get("preprocessing"), Mapping) else {}
                for field in ("pixel_format", "channel_format", "letterbox", "letterbox_mode",
                              "pad_value", "resize_interpolation", "mean", "scale"):
                    if (field in frozen_preprocessing and field in request_preprocessing
                            and frozen_preprocessing.get(field) != request_preprocessing.get(field)):
                        raise HTTPException(
                            status_code=409,
                            detail=f"验证请求的预处理字段 {field} 与转换 manifest 冻结合同冲突",
                        )
                receipt = {
                    "id": verification_id, "project_id": project_id, "conversion_job_id": job_id,
                    "created_at": self.dependencies.now_iso(), "request_id": request_id,
                    **({"sample_sha256": expected_samples} if expected_samples else {}),
                    "source_path": str(source_path), "onnx_path": str(onnx_path),
                    "source_sha256": source_sha or sha256_file(source_path),
                    "onnx_sha256": str(onnx_evidence.get("sha256") or sha256_file(onnx_path)),
                    "bmodel_path": str(bmodel_path) if bmodel_path else "",
                    "bmodel_sha256": sha256_file(bmodel_path) if bmodel_path else "",
                    "bmodel_expected": str(job.get("target") or "").lower() == "sophon",
                    "artifact_identity": {"onnx": onnx_identity, "bmodel": bmodel_identity},
                    "sophon_python": str((manifest.get("tool") or {}).get("python_path") or (job.get("resource") or {}).get("python_path") or ""),
                    "precision": str((job.get("params") or {}).get("precision") or "fp32"),
                    "confidence": confidence, "nms_iou": nms_iou,
                    "input_color_order": str((job.get("params") or {}).get("input_color_order") or ((job.get("params") or {}).get("preprocessing") or {}).get("pixel_format") or "rgb"),
                    "preprocessing": dict((job.get("params") or {}).get("preprocessing") or {}),
                    # Frozen input contract: the conversion manifest's real ONNX input
                    # shapes plus the explicitly requested size (never a silent 640).
                    "input_shapes": onnx_evidence.get("input_shapes") if isinstance(onnx_evidence.get("input_shapes"), list) else [],
                    "frozen_imgsz": self._numeric_frozen_imgsz(job.get("params") or {}),
                    "frozen_batch": (int((job.get("params") or {}).get("batch"))
                                     if type((job.get("params") or {}).get("batch")) is int else None),
                    "label_codes": source_evidence.get("label_codes") if isinstance(source_evidence.get("label_codes"), list) else [],
                    "label_schema": source_evidence.get("label_schema") if isinstance(source_evidence.get("label_schema"), list) else [],
                    "label_binding": source_evidence.get("label_binding") if isinstance(source_evidence.get("label_binding"), dict) else {},
                    "preprocessing_contract": source_evidence.get("preprocessing_contract") if isinstance(source_evidence.get("preprocessing_contract"), dict) else {},
                    "output_contract": source_evidence.get("output_contract") if isinstance(source_evidence.get("output_contract"), dict) else {},
                    "image_names": names, "source_type": "PT", "compared_type": "ONNX",
                }
                self.dependencies.write_json(directory / "request.json", receipt)
                task_request = {
                    "execution_mode": "numeric_verification", "conversion_job_id": job_id,
                    "verification_dir": str(directory), "worker_path": str(self.dependencies.BASE_DIR() / "conversion_numeric_verification_worker.py"),
                    "python_path": sys.executable,
                }
                if reservation is not None:
                    task_request.update(algorithm_id=algorithm_id, version_id=version_id)
                    request_digest = hashlib.sha256(json.dumps(task_request, sort_keys=True).encode()).hexdigest()
                    retirement.record_delivery_effect(
                        **retirement_scope, reservation=reservation, effect_id="create-task",
                        kind="task_admission", natural_key=verification_id,
                        request_digest=request_digest,
                    )
                artifacts = self.dependencies.shared_task_artifacts()
                tasks = self.dependencies.shared_task_repository()
                artifacts.atomic_write_json(verification_id, "request.json", task_request)
                tasks.create(TaskRecord.new(
                    verification_id, project_id, TaskKind.MODEL_CONVERSION, "request.json",
                    "conversion:numeric-verification", required_capabilities=("conversion.runtime",),
                ))
                if reservation is not None:
                    from .version_retirement_store import issue_delivery_evidence

                    task = tasks.get(verification_id)
                    if (task is not None and task.project_id == project_id and task.kind == TaskKind.MODEL_CONVERSION
                            and task.payload_ref == "request.json"
                            and artifacts.read_json(verification_id, task.payload_ref) == task_request
                            and self.dependencies.read_json(directory / "request.json", {}) == receipt):
                        proof = {
                            "verdict": "done", "natural_key": verification_id, "project_id": project_id,
                            "algorithm_id": algorithm_id, "version_id": version_id, "conversion_job_id": job_id,
                        }
                        retirement.record_delivery_effect(
                            **retirement_scope, reservation=reservation, effect_id="freeze-inputs",
                            kind="task_input_freeze", natural_key=verification_id,
                            observation={"onnx_sha256": receipt["onnx_sha256"], "source_sha256": receipt["source_sha256"],
                                         "image_names": names},
                        )
                        retirement.record_delivery_effect(
                            **retirement_scope, reservation=reservation, effect_id="create-task",
                            kind="task_admission", natural_key=verification_id, observation=proof,
                            request_digest=request_digest,
                        )
                        retirement.complete_reservation(
                            **retirement_scope, reservation_id=reservation["reservation_id"], token=reservation["token"],
                            evidence=issue_delivery_evidence(reservation, {"task": proof}),
                        )
                return {"ok": True, **self._numeric_conversion_public(project_id, verification_id)}
        except Timeout as error:
            raise HTTPException(status_code=409, detail="相同验证请求尚在受理中，请按原请求 ID 查询") from error
        except Exception:
            # A rejected upload has no durable task and must not leave dozens of
            # partially written images or poison same-request retry semantics.
            if created_directory and self.dependencies.shared_task_repository().get(verification_id) is None:
                shutil.rmtree(directory, ignore_errors=True)
            raise

    def v39_deploy_job_log(self, project_id: str, job_id: str):
        jd=self._deploy_job_dir(project_id,job_id)
        for p in [jd/"convert.log",jd/"worker.stdout.log"]:
            if p.exists():return p.read_text(encoding="utf-8",errors="ignore")[-160000:]
        return "暂无转换日志"

    def v39_stop_deploy_job(self, project_id: str, job_id: str):
        job=self._read_deploy_job(project_id,job_id);job["cancel_requested"]=True
        proc=self.dependencies.DEPLOY_PROCESS_REGISTRY().get(job_id)
        durable = self.dependencies.shared_task_repository().get(job_id)
        if durable and durable.status in {TaskStatus.QUEUED, TaskStatus.RUNNING, TaskStatus.CANCEL_REQUESTED}:
            self.dependencies.shared_task_repository().request_cancel(job_id)
        if proc and proc.poll() is None:
            try:proc.terminate();time.sleep(.5)
            except:pass
            if proc.poll() is None:
                try:proc.kill()
                except:pass
            self.dependencies.DEPLOY_PROCESS_REGISTRY().pop(job_id,None)
            job.update(status="stopped",stage="已停止",message="用户停止",updated_at=self.dependencies.now_iso())
        self._write_deploy_job(project_id,job)
        return {"ok":True}

    def v39_delete_deploy_job(self, project_id: str, job_id: str):
        job = self._read_deploy_job(project_id, job_id)
        status = str(job.get("status") or "").strip().lower()
        if status in {
            "running", "queued", "waiting_resource", "cancel_requested",
            "stopping", "waiting", "pending",
        }:
            raise HTTPException(status_code=400, detail="运行中的任务请先停止")

        model_assets = ModelArtifactService(
            data_dir=self.dependencies.DATA_DIR(),
            project_dir=self.dependencies.project_dir,
            algorithms_file=self.dependencies.algorithms_file,
            storage_sources_factory=self.dependencies.storage_source_repository,
            storage_credentials_factory=self.dependencies.storage_credentials,
        )
        artifact_refs = model_assets.conversion_job_artifact_references(project_id, job)
        if status in SUCCESSFUL_CONVERSION_STATUSES:
            raise PlatformError(
                "CONVERSION_JOB_DELIVERY_IMMUTABLE",
                "已产生成果的转换记录不能单独删除",
                (
                    f"job_id={job_id}; status={status}; "
                f"canonical_artifacts={len(artifact_refs)}"
                ),
                "转换成果属于算法版本交付链和审计记录。若需退役成果，请删除或回退对应算法版本，由版本清理 owner 统一处理 ModelArtifact、存储对象和发布映射。",
                409,
            )
        if artifact_refs:
            preview = "、".join(
                str(row.get("artifact_id") or "-") for row in artifact_refs[:10]
            )
            raise PlatformError(
                "CONVERSION_JOB_ARTIFACT_REFERENCED",
                "转换记录仍被模型资产引用",
                f"job_id={job_id}; artifact_id={preview}",
                "请保留该转换记录；若要退役交付成果，请通过算法版本删除或回退流程处理。",
                409,
            )

        job_dir = self._deploy_job_dir(project_id, job_id)
        try:
            shutil.rmtree(job_dir)
        except OSError as error:
            raise PlatformError(
                "CONVERSION_JOB_DELETE_FAILED",
                "转换记录删除失败",
                str(error),
                "请检查任务目录文件占用和权限后重试；平台不会把未确认删除的任务报告为成功。",
                409,
            ) from error
        if job_dir.exists():
            raise PlatformError(
                "CONVERSION_JOB_DELETE_FAILED",
                "转换记录删除结果无法确认",
                str(job_dir),
                "请检查任务目录权限后重试。",
                409,
            )
        return {"ok": True, "job_id": str(job_id)}

    def v39_download_deploy_package(self, project_id: str, job_id: str):
        from .cambricon_runtime import offline_archive_ready
        from platform_core.sophon_runtime import sophon_missing_tpu_reference_blocks_delivery
        self.dependencies._authorize_business_file_project(project_id)
        job=self._read_deploy_job(project_id,job_id);jd=self._deploy_job_dir(project_id,job_id);ad=jd/"artifacts"
        manifest = self.dependencies.read_json(ad / "manifest.json", {})
        if (str(job.get("target") or "").lower() == "sophon"
                and (sophon_missing_tpu_reference_blocks_delivery(job)
                     or sophon_missing_tpu_reference_blocks_delivery(manifest))):
            raise HTTPException(status_code=400, detail="当前任务还没有可下载部署产物")
        if (job.get("status") != "done" and not offline_archive_ready(job)) or not ad.exists():
            raise HTTPException(status_code=400, detail="当前任务还没有可下载部署产物")
        members = []
        for output in job.get('outputs') or []:
            if not isinstance(output, dict) or not output.get('rel'):
                raise HTTPException(404, detail='文件不存在或无权访问')
            from platform_core.business_files import _ALLOWED, _parts
            if Path(str(output['rel'])).suffix.lower() not in _ALLOWED['deployment']:
                continue
            descriptor = self.dependencies._resolve_business_file(project_id, 'deployment', f"jobs/{job_id}/{output['rel']}")
            parts = _parts(str(output['rel']))
            relative = parts[1:] if parts[0] == 'artifacts' else parts
            if not relative:
                raise HTTPException(404, detail='文件不存在或无权访问')
            members.append((descriptor, Path('model').joinpath(*relative)))
        if not members or len({archive_path.as_posix() for _, archive_path in members}) != len(members):
            raise HTTPException(404, detail='文件不存在或无权访问')
        package=jd/f"deploy_{job_id}.zip"
        from platform_core.business_files import _plain
        _plain(jd, self.dependencies.DATA_DIR())
        if package.exists() or package.is_symlink():
            _plain(package, self.dependencies.DATA_DIR())
        with zipfile.ZipFile(package,"w",zipfile.ZIP_DEFLATED) as zf:
            for item, archive_path in members:
                zf.write(item.path, archive_path)
        return FileResponse(package,filename=f"{self.dependencies.safe_filename(job.get('source_name') or 'model')}_{job.get('target')}_deploy.zip",
                            headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})

    def algorithm_training_totals(self, project_id: str, algorithm_id: str):
        from .training_history_projection import algorithm_training_totals
        from .training_material_usage import TrainingMaterialUsage

        self.dependencies._authorize_business_file_project(project_id)
        self.dependencies.algorithm_presentation_store(project_id).asset_algorithm_basic(algorithm_id)
        health = {'complete': True}
        rows, repository, durable = self.dependencies.training_history_context(project_id, health=health)
        totals = algorithm_training_totals(project_id, algorithm_id, rows, durable,
            self.dependencies.shared_task_artifacts(), TrainingMaterialUsage(repository), complete=health['complete'])
        return dict(project_id=project_id, algorithm_id=algorithm_id, **totals)

    def v423_version_deployments(self, project_id: str, algorithm_id: str, version_id: str,
        page: int=1, page_size: int=100, status: str='', target: str='', chip: str='',
        precision: str='', csc: str='', created_from: str='', created_to: str='', force: bool=False, asset_view: bool=False,
        import_page: int=1, import_page_size: int=20):
        from .cambricon_runtime import offline_archive_ready
        self.dependencies.get_project(project_id)
        if asset_view:
            from platform_core.model_asset_views import conversion_record, text
            from platform_core.algorithm_sql_store import AlgorithmSqlStore
            store=self.dependencies.algorithm_presentation_store(project_id)
            version=store.asset_version(algorithm_id,version_id,detail=False)
            history=self._conversion_history_page(project_id,algorithm_id=algorithm_id,version_id=version_id,page=page,page_size=page_size,status=status,target=target,chip=chip,precision=precision,csc=csc,created_from=created_from,created_to=created_to,force=force,include_facets=True, import_page=import_page, import_page_size=import_page_size)
            rows=[conversion_record(job,self.dependencies.deploy_root(project_id)) for job in history['items']]
            for row, job in zip(rows, history['items']):
                row['target_name']=self.dependencies.V423_DEPLOY_TARGET_NAMES().get(row.get('target'),row.get('target'))
                projection = self._sophon_quality_projection_for_list(project_id, job)
                if projection is not None:
                    row['sophon_quality_continuation'] = projection
                warning = self._sophon_quality_warning_projection(job)
                if warning is not None:
                    row['sophon_quality_warning'] = warning
                numeric_warning = self._numeric_quality_warning_projection(job)
                if numeric_warning is not None:
                    row['numeric_quality_warning'] = numeric_warning
                candidate = self._sophon_candidate_projection(job)
                if candidate is not None:
                    row['sophon_candidate'] = candidate
                risk_projection = self._sophon_risk_continuation_projection(project_id, job)
                if risk_projection is not None:
                    row['sophon_risk_continuation'] = risk_projection
            history['filter_options']={key:[value for value in values if isinstance(value,str) and text(value)==value] for key,values in history.get('filter_options',{}).items()}
            return {'ok':True,'project_id':project_id,'algorithm_id':algorithm_id,'version_id':version_id,'version':version,**{key:value for key,value in history.items() if key not in ('items','diagnostics')},'diagnostics':[{'error':text(row.get('error'))} for row in history.get('diagnostics',[])],'items':rows}
        # Conversion history is scoped to one algorithm. Hydrating the full project
        # algorithm graph also deserializes unrelated versions and frozen evidence.
        algo = next(iter(self.dependencies.list_algorithms_internal(
            project_id, algorithm_id=algorithm_id, summary_only=True)), None)
        if not algo:
            raise HTTPException(status_code=404, detail='算法不存在')
        version = next((v for v in (algo.get('versions') or []) if v.get('id') == version_id), None)
        if not version:
            raise HTTPException(status_code=404, detail='算法版本不存在')
        history = self._conversion_history_page(project_id,algorithm_id=algorithm_id,version_id=version_id,
            page=page,page_size=page_size,status=status,target=target,chip=chip,precision=precision,csc=csc,
            created_from=created_from,created_to=created_to,force=force,
            import_page=import_page,import_page_size=import_page_size)
        rows = []
        for job in history['items']:
            outputs = []
            for out in job.get('outputs') or []:
                pp = Path(str(out.get('path') or ''))
                outputs.append({
                    'name': out.get('name') or pp.name, 'size_mb': out.get('size_mb'), 'rel': out.get('rel'),
                    'exists': bool(pp.exists()),
                    'download_url': f"/api/v39/projects/{project_id}/deploy/jobs/{job.get('id')}/artifact?rel={requests.utils.quote(str(out.get('rel') or ''))}" if out.get('rel') and pp.suffix.lower() not in {'.py','.md'} else ''
                })
            target = str(job.get('target') or '')
            from platform_core.sophon_runtime import sophon_missing_tpu_reference_blocks_delivery
            package_blocked = (str(target).lower() == 'sophon'
                               and sophon_missing_tpu_reference_blocks_delivery(job))
            rows.append({
                'id': job.get('id'), 'target': target, 'target_name': self.dependencies.V423_DEPLOY_TARGET_NAMES().get(target, target or '-'),
                'status': job.get('status'), 'stage': job.get('stage'), 'progress': job.get('progress'),
                'source_name': job.get('source_name') or '',
                'resource_name': (job.get('resource') or {}).get('name') or '',
                'params': job.get('params') or {}, 'requested_params':job.get('requested_params') or {},
                'execution_evidence':job.get('execution_evidence') or {},
                'source_identity':{k:(job.get('source_trace') or {}).get(k) for k in ('source_id','sha256','algorithm_id','version_id')},
                'outputs': outputs,
                'task_id': job.get('task_id') or '', 'task_status': job.get('task_status') or '',
                'durable_status': job.get('durable_status') or '', 'current_item': job.get('current_item') or '',
                'priority': job.get('priority'), 'queue_rank': job.get('queue_rank'),
                'resource_queue_position': job.get('resource_queue_position'),
                'resource_wait_reason': job.get('resource_wait_reason') or '',
                'worker_id': job.get('worker_id') or '', 'lease_expires_at': job.get('lease_expires_at') or '',
                'conversion_status': job.get('conversion_status') or '',
                'validation_status': job.get('validation_status') or '',
                'runtime_verified': bool(job.get('runtime_verified')),
                'hardware_verified': bool(job.get('hardware_verified')),
                'hardware_verification': job.get('hardware_verification') or None,
                'package_url': f"/api/v39/projects/{project_id}/deploy/jobs/{job.get('id')}/package" if (job.get('status') == 'done' or offline_archive_ready(job)) and not package_blocked else '',
                'created_at': job.get('created_at'), 'finished_at': job.get('finished_at'),
                'message': job.get('message') or '', 'error': job.get('error') or ''
            })
            projection = self._sophon_quality_projection_for_list(project_id, job)
            if projection is not None:
                rows[-1]['sophon_quality_continuation'] = projection
            warning = self._sophon_quality_warning_projection(job)
            if warning is not None:
                rows[-1]['sophon_quality_warning'] = warning
            numeric_warning = self._numeric_quality_warning_projection(job)
            if numeric_warning is not None:
                rows[-1]['numeric_quality_warning'] = numeric_warning
            candidate = self._sophon_candidate_projection(job)
            if candidate is not None:
                rows[-1]['sophon_candidate'] = candidate
            risk_projection = self._sophon_risk_continuation_projection(project_id, job)
            if risk_projection is not None:
                rows[-1]['sophon_risk_continuation'] = risk_projection
        rows.sort(key=lambda x: x.get('created_at') or '', reverse=True)
        # Only source identity and conversion controls belong in this response.
        # Full evaluation/label contracts can be megabytes and are unrelated to
        # conversion history; the original version record remains unchanged.
        visible_version = {key: version[key] for key in (
            'id', 'version_no', 'version_name', 'model_name', 'stored_path',
            'size_mb', 'status', 'framework', 'created_at', 'model_metadata', 'source_type', 'training_status',
        ) if key in version}
        visible_version["conversion_defaults"] = self.dependencies._version_deploy_conversion_defaults(project_id, version)
        return {'ok': True, **{k:v for k,v in history.items() if k!='items'},
            'algorithm': {'id': algo.get('id'), 'name': algo.get('name')}, 'version': visible_version, 'items': rows}

    def v30_export_model_package(self, project_id: str, payload: ModelExportReq):
        try:
            return self._do_export_model_package(project_id, payload)
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"导出失败：{type(e).__name__}: {e}")

    def v32_export_model_package(self, project_id: str, payload: ModelExportReq):
        return self.v30_export_model_package(project_id, payload)

    def _do_export_model_package(self, project_id: str, payload: ModelExportReq):
        project = self.dependencies.get_project(project_id)
        p = self.dependencies.project_dir(project_id)
        if payload.algorithm_id and payload.version_id:
            model_path = None
            model_name = payload.model_name or "algorithm_version_model"
            model_key = ""
            for a in self.dependencies.list_algorithms_internal(project_id):
                if a.get("id") == payload.algorithm_id:
                    v = next((x for x in a.get("versions", []) if x.get("id") == payload.version_id), None)
                    if v:
                        resolved = self._resolve_version_source(v, verify_sha=True)
                        if resolved["blocked_code"]:
                            raise HTTPException(
                                status_code=409,
                                detail=f"{resolved['blocked_code']}：{resolved['blocked_message']}；{resolved['blocked_action']}",
                            )
                        model_path = resolved["path"]
                        model_name = v.get("model_name") or model_path.name
                        model_key = f"algorithm::{payload.algorithm_id}::{payload.version_id}"
                    break
            if not model_path or not model_path.exists() or not model_path.is_file():
                raise HTTPException(status_code=404, detail="算法版本模型不存在。")
        else:
            model_path, model_name, model_key = self.dependencies.resolve_any_model_path(project_id, payload.model_name, payload.model_source, payload.local_path or "")
        meta = self.dependencies._find_model_meta(project_id, model_path, model_name)
        job = self.dependencies._find_job_for_model(project_id, meta)
        target = (payload.deployment_target or "platform_package").strip()
        if target not in {"platform_package", "paddledet_weight", "paddledet_infer", "ultralytics_onnx", "sophon_prepare"}:
            raise HTTPException(status_code=400, detail=f"不支持的导出目标：{target}")
        suffix = model_path.suffix.lower()
        framework = meta.get("framework") or ("paddle" if suffix in {".pdparams", ".pdmodel", ".pdiparams"} else "ultralytics" if suffix == ".pt" else "unknown")
        if target.startswith("paddledet") and framework != "paddle":
            raise HTTPException(status_code=400, detail="当前导出目标是飞桨部署包，但所选模型不是飞桨模型。请选择 .pdparams/.pdmodel/.pdiparams。")
        if target == "ultralytics_onnx" and suffix != ".pt":
            raise HTTPException(status_code=400, detail="ONNX 导出目前只支持 Ultralytics .pt 模型。")
        labels = self._export_labels(project, meta, job)
        export_conf = self._build_export_config(payload, model_path, framework, labels)
        export_id = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6]
        pkg_name = f"export_{self.dependencies.safe_filename(model_path.stem)}_{target}_{export_id}"
        work = p / "exports" / pkg_name
        if work.exists():
            shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True, exist_ok=True)

        copied_models = self._copy_model_related_files(model_path, work / "model")
        cfg_path = meta.get("config_path") or meta.get("generated_config_path") or meta.get("algorithm_config_path") or job.get("generated_config_path") or job.get("algorithm_config_path") or ""
        cfg_file = ""
        if cfg_path and self.dependencies._copy_if_exists(cfg_path, work / "config" / Path(str(cfg_path)).name):
            cfg_file = f"config/{Path(str(cfg_path)).name}"
        if payload.include_dataset_labels:
            (work / "labels").mkdir(parents=True, exist_ok=True)
            self.dependencies._write_export_text(work / "labels" / "label_list.txt", "\n".join(labels))
            self.dependencies._write_export_json(work / "labels" / "labels.json", labels)
        if payload.include_report:
            report_dir = work / "report"
            report_dir.mkdir(parents=True, exist_ok=True)
            if job:
                jf = p / "jobs" / str(meta.get("job_id")) / "job.json"
                if jf.exists(): shutil.copy2(jf, report_dir / "job.json")
                for log_name in ["train.log", "log.txt"]:
                    lf = p / "jobs" / str(meta.get("job_id")) / log_name
                    if lf.exists(): shutil.copy2(lf, report_dir / log_name)
            try:
                self.dependencies._write_export_json(report_dir / "train_report.json", self.dependencies.job_report(project_id, meta.get("job_id", ""), model_path))
            except Exception as e:
                self.dependencies._write_export_text(report_dir / "train_report_error.txt", str(e))

        convert_result = {"ok": False, "note": "", "outputs": []}
        if target == "paddledet_infer":
            penv = self.dependencies.get_active_paddle_env()
            convert_result = self.dependencies._try_export_paddledet_infer(project_id, penv.get("python_path", ""), model_path, {**meta, "config_path": cfg_path}, work, export_conf)
        elif target == "ultralytics_onnx":
            convert_result = self.dependencies._try_export_ultralytics_onnx(project_id, model_path, work / "converted", export_conf)
        elif target == "sophon_prepare":
            convert_result = {"ok": True, "note": "已生成算能/边缘部署准备包；该包用于后续芯片工具链转换，不直接等于可运行 bmodel。", "outputs": []}
        elif target == "paddledet_weight":
            convert_result = {"ok": True, "note": "已生成 PaddleDetection 权重部署包；可继续用 PaddleDetection 配置 + .pdparams 加载部署。", "outputs": []}
        else:
            convert_result = {"ok": True, "note": "已生成平台验证包；适合本机检测台、归档和后续转换。", "outputs": []}

        metadata = {
            "export_id": export_id,
            "export_time": self.dependencies.now_iso(),
            "project_id": project_id,
            "project_name": project.get("name"),
            "model_name": model_path.name,
            "model_file": f"model/{model_path.name}",
            "model_path_source": str(model_path),
            "model_key": model_key,
            "model_type": suffix.lstrip("."),
            "deployment_target": target,
            "framework": framework,
            "num_classes": int(meta.get("num_classes") or job.get("num_classes") or len(labels) or 0),
            "labels": labels,
            "config_path_source": str(cfg_path or ""),
            "config_file": cfg_file,
            "job_id": meta.get("job_id", ""),
            "job_name": meta.get("job_name", ""),
            "export_config": export_conf,
            "conversion": convert_result,
            "copied_models": copied_models,
        }
        self.dependencies._write_export_json(work / "model_meta.json", metadata)
        self.dependencies._create_target_deploy_files(work, target, metadata, export_conf, convert_result)
        note = convert_result.get("note") or "导出包已生成。"
        readme = f"""# 畅联云算法导出包

模型：{model_path.name}
导出目标：{target}
框架：{framework}
类别数：{metadata['num_classes']}
导出时间：{metadata['export_time']}

## 导出结果
{note}

## 目录
- model/：模型文件，飞桨推理模型会包含关联文件
- config/：部署目标配置、运行参数、转换说明
- labels/：标签列表
- report/：训练报告和训练日志（如勾选）
- converted/：Ultralytics ONNX 转换产物（如选择）
- inference_model/：PaddleDetection export_model 推理模型（如选择且转换成功）

## 使用提醒
1. 平台验证包：直接用于本系统检测台、项目归档和交接。
2. PaddleDetection 权重包：用于飞桨代码环境继续加载 .pdparams。
3. Paddle 推理模型：优先看 inference_model 目录；若转换失败，请查看 export_model_command.txt。
4. ONNX 包：优先看 converted 目录；若转换失败，请查看 export_onnx_command.txt。
5. 算能/边缘盒子准备包：不是最终 bmodel，需继续使用目标芯片工具链转换、量化和实机验证。

## 蒸馏说明
导出不是蒸馏。蒸馏需要教师模型、学生模型、蒸馏数据和单独训练任务。
"""
        self.dependencies._write_export_text(work / "README.md", readme)
        zip_path = p / "exports" / f"{pkg_name}.zip"
        self.dependencies._zip_dir(work, zip_path)
        metadata.update(zip_sha256=sha256_file(zip_path), zip_size_bytes=zip_path.stat().st_size)
        self.dependencies._write_export_json(work / 'model_meta.json', metadata)
        return {
            "ok": True,
            "name": zip_path.name,
            "download_url": self.dependencies._business_file_url(project_id, 'exports', zip_path.name),
            "path": str(zip_path),
            "note": note,
            "metadata": metadata,
            "conversion_ok": bool(convert_result.get("ok")),
        }

    def _build_export_config(self, payload: ModelExportReq, model_path: Path, framework: str, labels: List[str]) -> Dict[str, Any]:
        cfg = dict(payload.export_config or {})
        target = payload.deployment_target or "platform_package"
        def _int(key, default):
            try:
                return int(cfg.get(key, default))
            except Exception:
                return default
        def _float(key, default):
            try:
                return float(cfg.get(key, default))
            except Exception:
                return default
        conf = {
            "deployment_target": target,
            "framework": framework,
            "input_size": _int("input_size", 320 if framework == "paddle" else 640),
            "confidence": _float("confidence", 0.25),
            "device": str(cfg.get("device") or "cpu"),
            "precision": str(cfg.get("precision") or "fp32"),
            "runtime": str(cfg.get("runtime") or target),
            "include_source_model": bool(cfg.get("include_source_model", True)),
            "try_convert": bool(payload.try_convert),
            "label_count": len(labels),
            "labels": labels,
            "model_file": f"model/{model_path.name}",
        }
        if target == "sophon_prepare":
            conf.update({
                "target_chip": str(cfg.get("target_chip") or "bm1684x/bm1688/cv186ah 待确认"),
                "quantization": str(cfg.get("quantization") or "fp32"),
                "note": "本包是算能/边缘盒子转换准备包，不直接等于 bmodel。需在目标设备工具链中继续转换、量化和验证。",
            })
        elif target == "paddledet_infer":
            conf.update({"expected_outputs": ["inference_model/*.pdmodel", "inference_model/*.pdiparams", "inference_model/infer_cfg.yml"]})
        elif target == "ultralytics_onnx":
            conf.update({
                "onnx_dynamic": bool(cfg.get("onnx_dynamic", False)),
                "onnx_simplify": bool(cfg.get("onnx_simplify", False)),
                "onnx_opset": _int("onnx_opset", 12),
                "expected_outputs": ["converted/*.onnx"],
            })
        return conf

    def _copy_model_related_files(self, model_path: Path, model_dir: Path) -> List[str]:
        model_dir.mkdir(parents=True, exist_ok=True)
        copied = []
        if model_path.exists() and model_path.is_file():
            dst = model_dir / model_path.name
            shutil.copy2(model_path, dst)
            copied.append(dst.name)
        if model_path.suffix.lower() in {".pdmodel", ".pdiparams"}:
            stem = Path(str(model_path.with_suffix("")))
            for cand in [model_path.with_suffix(".pdmodel"), model_path.with_suffix(".pdiparams"), Path(str(stem) + ".pdiparams.info"), model_path.with_suffix(".yml"), model_path.with_suffix(".yaml")]:
                if cand.exists() and cand.is_file() and cand.name not in copied:
                    shutil.copy2(cand, model_dir / cand.name)
                    copied.append(cand.name)
        return copied

    def _export_labels(self, project: Dict[str, Any], meta: Dict[str, Any], job: Dict[str, Any]) -> List[str]:
        raw = job.get("labels") or meta.get("labels") or project.get("labels") or []
        if isinstance(raw, dict):
            raw = raw.get("items") or raw.get("labels") or []
        if not isinstance(raw, list):
            raw = []
        names = [self._export_label_name(x, i).strip() for i, x in enumerate(raw)]
        names = [x for x in names if x]
        n = int(meta.get("num_classes") or job.get("num_classes") or len(names) or 0)
        while n and len(names) < n:
            names.append(f"class_{len(names)}")
        return names

    def _export_label_name(self, x: Any, i: int) -> str:
        if isinstance(x, dict):
            return str(x.get("name") or x.get("display_name") or x.get("code") or f"class_{i}")
        if x is None:
            return f"class_{i}"
        return str(x)
