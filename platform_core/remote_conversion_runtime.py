"""Remote Sophon transport used only by the existing MODEL_CONVERSION owner."""
from __future__ import annotations

from contextlib import ExitStack
import json
import os
import re
import stat
import time
import uuid
import zipfile
from pathlib import Path, PurePosixPath

import requests

from platform_core.conversion import (
    ConversionError,
    SOURCE_MANIFEST_SCHEMA_VERSION,
    sha256_file,
    validate_target,
    verify_source_manifest_digest,
)
from platform_core.task_runtime import ExecutionFencedError


def _check_response(response):
    if response.status_code in {401, 403}:
        raise ConversionError("REMOTE_AUTH_REQUIRED", "远程认证失败", solution="检查远程部署资源 API Key")
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail")
        except Exception:
            detail = None
        if isinstance(detail, dict) and detail.get("code") in {"TPU_MLIR_NOT_FOUND", "TPU_MLIR_UNAVAILABLE"}:
            raise ConversionError(detail["code"], str(detail.get("error") or "TPU-MLIR unavailable"), solution=str(detail.get("solution") or "检查远程 TPU-MLIR 环境"))
    response.raise_for_status()


def safe_extract_zip(zf, destination, *, max_bytes=4 * 1024**3, max_entries=10000):
    destination = Path(destination).resolve()
    members = zf.infolist()
    if len(members) > max_entries or sum(m.file_size for m in members) > max_bytes:
        raise ValueError("远程产物 ZIP 超出大小限制")
    names = set()
    for member in members:
        name = member.orig_filename
        if name != member.filename or "\x00" in name:
            raise ValueError("远程产物 ZIP 路径被平台隐式转换")
        path = PurePosixPath(name)
        mode = member.external_attr >> 16
        if (not name or "\\" in name or ":" in name or path.is_absolute()
                or ".." in path.parts or stat.S_ISLNK(mode)
                or name.casefold() in names or member.flag_bits & 1):
            raise ValueError("远程产物 ZIP 含非法条目")
        names.add(name.casefold())
        (destination / name).resolve().relative_to(destination)
    zf.extractall(destination)


def validate_remote_manifest_integrity(manifest, *, digest_required: bool) -> dict:
    """Recompute the frozen source-manifest digest; missing digests cannot pass.

    New conversion requests freeze `source_manifest_schema`; a manifest from such
    a request MUST carry a matching digest. Only pre-upgrade in-flight jobs may
    take the explicit legacy path, and that path never reports digest-verified.
    """
    outcome = verify_source_manifest_digest(manifest)
    if outcome["present"]:
        if not outcome["valid"]:
            raise ValueError(str(outcome["reason"]))
        document = manifest.get("source_manifest")
        if not isinstance(document, dict) or document.get("schema_version") != SOURCE_MANIFEST_SCHEMA_VERSION:
            raise ValueError("远程 manifest 缺少不可变 source_manifest 结构")
        source = manifest.get("source") or {}
        if not isinstance(document.get("source"), dict) or document["source"].get("sha256") != source.get("sha256"):
            raise ValueError("远程 source_manifest 源模型 SHA256 与 manifest.source 不一致")
        onnx = manifest.get("onnx") or {}
        onnx_document = document.get("onnx") if isinstance(document.get("onnx"), dict) else {}
        if onnx.get("sha256") and onnx_document.get("sha256") != onnx.get("sha256"):
            raise ValueError("远程 source_manifest ONNX SHA256 与 manifest.onnx 不一致")
        documented = sorted(
            (str(row.get("name") or ""), str(row.get("sha256") or ""), row.get("size_bytes"))
            for row in document.get("outputs") or [] if isinstance(row, dict)
        )
        actual = sorted(
            (str(row.get("name") or ""), str(row.get("sha256") or ""), row.get("size_bytes"))
            for row in manifest.get("outputs") or [] if isinstance(row, dict)
        )
        if documented != actual:
            raise ValueError("远程 source_manifest 产物证据与 manifest.outputs 不一致")
        return {
            "status": "digest_verified", "manifest_digest": outcome["recorded"],
            "digest_verified": True, "legacy_manifest": False,
        }
    if digest_required:
        raise ValueError("远程 manifest 缺少必填 manifest_digest，拒绝按新转换合同采信")
    return {
        "status": "legacy_unverified_digest", "manifest_digest": "",
        "digest_verified": False, "legacy_manifest": True,
        "reason": str(outcome.get("reason") or "旧历史 manifest 缺少 manifest_digest"),
    }


def validate_remote_artifacts(directory, job):
    directory = Path(directory).resolve()
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    expected = validate_target("sophon", job["params"])
    target = manifest.get("target") or {}
    parameters = manifest.get("parameters") or {}
    for field in ("kind", "chip", "precision", "batch", "num_core", "dynamic", "input_height", "input_width"):
        for actual in (target, parameters):
            if type(actual.get(field)) is not type(expected[field]) or actual[field] != expected[field]:
                raise ValueError(f"远程 manifest 转换参数不匹配：{field}")
    # Pre-42.24.524 jobs did not serialize interpolation/letterbox-mode fields.
    # Accept only their unambiguous canonical defaults; a NEW explicitly frozen
    # preprocessing field must always be evidenced by the remote manifest.
    frozen_preprocess = (job.get("params") or {}).get("preprocessing") or {}
    for actual in (target, parameters):
        submitted = actual.get("preprocessing")
        if not isinstance(submitted, dict):
            raise ValueError("远程 manifest 缺少预处理合同")
        if any(key in frozen_preprocess and key not in submitted
               for key in ("resize_interpolation", "letterbox_mode")):
            raise ValueError("远程 manifest 缺少已冻结的插值或 LetterBox 模式证据")
        try:
            normalized = validate_target("sophon", {**job["params"], "preprocessing": submitted})["preprocessing"]
        except (TypeError, ValueError) as error:
            raise ValueError("远程 manifest 预处理合同非法") from error
        if normalized != expected["preprocessing"]:
            raise ValueError("远程 manifest 预处理合同不匹配")
    # Remote artifacts must prove the requested channel contract, not only chip/shape.
    if "input_color_order" in expected:
        for field in ("source_color_order", "input_color_order"):
            if target.get(field) != expected[field] or parameters.get(field) != expected[field]:
                raise ValueError(f"远程颜色适配合同不一致：{field}")
        color_evidence = (manifest.get("execution_evidence") or {}).get("color_adapter") or {}
        if expected["source_color_order"] != expected["input_color_order"] and not (
            color_evidence.get("applied") is True and color_evidence.get("verified") is True
            and color_evidence.get("input_color_order") == expected["input_color_order"]
        ):
            raise ValueError("远程产物缺少已通过数值验证的颜色适配证据")
    if "csc" in expected:
        for actual in (target, parameters):
            if actual.get('csc') != expected['csc'] or actual.get('csc_contract') != expected['csc_contract']:
                raise ValueError('远程CSC合同与冻结请求不一致')
        if (manifest.get('execution_evidence') or {}).get('csc') != expected['csc_contract']:
            raise ValueError('远程CSC部署约定证据缺失或不一致')
        outputs = {r.get('name') for r in manifest.get('outputs') or []}
        if expected['csc_contract'].get('capability')=='contract_only' and not {'csc_deployment_contract.json','csc_deployment_reference.zip'} <= outputs:
            raise ValueError('远程CSC部署辅助产物不完整')
        if expected['csc_contract'].get('capability')=='contract_only':
            from tempfile import TemporaryDirectory
            from .conversion_csc import write_csc_deployment_bundle
            with TemporaryDirectory(prefix='conversion-csc-verify-') as temporary:
                write_csc_deployment_bundle(temporary, expected['csc_contract'], include_reference_sources=False)
                for name in ('csc_deployment_contract.json','csc_deployment_reference.zip'):
                    if not (directory/name).is_file() or sha256_file(directory/name)!=sha256_file(Path(temporary)/name):
                        raise ValueError('远程CSC部署辅助文件与平台可信参考不一致：'+name)
    trace = job.get("source_trace") or {}
    source_path = Path(str(job.get("source_path") or ""))
    recorded_sha = str(trace.get("sha256") or "").lower()
    source_sha = sha256_file(source_path) if source_path.is_file() else recorded_sha
    if not re.fullmatch(r"[0-9a-f]{64}", source_sha) or (recorded_sha and source_sha != recorded_sha):
        raise ValueError("本地源模型与冻结 SHA256 不匹配")
    source = manifest.get("source") or {}
    if source.get("sha256") != source_sha:
        raise ValueError("远程 manifest 源模型 SHA256 不匹配")
    for field in ("version_id", "algorithm_id"):
        if trace.get(field) and source.get(field) != trace[field]:
            raise ValueError(f"远程 manifest 源版本身份不匹配：{field}")
    onnx = manifest.get("onnx") or {}
    shape = [[1, 3, expected["input_height"], expected["input_width"]]]
    if (onnx.get("input_shapes") != shape or any(type(value) is not int for row in onnx.get("input_shapes", []) for value in row)
            or onnx.get("checker") != "passed" or onnx.get("runtime") != "onnxruntime"):
        raise ValueError("远程 ONNX 实际输入形状或验证证据不匹配")
    structure = manifest.get("sophon_validation") or {}
    from .sophon_runtime import sophon_missing_tpu_reference_blocks_delivery
    if sophon_missing_tpu_reference_blocks_delivery(manifest):
        raise ValueError("远程 manifest 缺少本次 attempt 官方 TPU IR 参考对照执行证据，禁止导入为成功产物")
    observed_chips = set(re.findall(r"\b(?:bm|cv)\d+[a-z]*\b", str(structure.get("inspection") or "").lower()))
    structure_preprocess = structure.get("preprocessing")
    try:
        normalized_structure = validate_target(
            "sophon", {**job["params"], "preprocessing": structure_preprocess}
        )["preprocessing"] if isinstance(structure_preprocess, dict) else None
    except (TypeError, ValueError):
        normalized_structure = None
    if any(key in frozen_preprocess and key not in (structure_preprocess or {})
           for key in ("resize_interpolation", "letterbox_mode")):
        normalized_structure = None
    if (structure.get("structure") != "passed" or structure.get("chip") != expected["chip"]
            or observed_chips != {expected["chip"]} or normalized_structure != expected["preprocessing"]):
        raise ValueError("远程 BMODEL 缺少匹配本次转换的结构检查证据")
    records = manifest.get("outputs") or []
    if not records:
        raise ValueError("远程 manifest 缺少产物")
    names = set()
    for record in records:
        name = str(record.get("name") or "")
        path = (directory / name).resolve()
        if not name or "\\" in name or ":" in name or ".." in PurePosixPath(name).parts:
            raise ValueError("远程 manifest 产物路径非法")
        path.relative_to(directory)
        if not path.is_file() or path.stat().st_size <= 0 or path.stat().st_size != record.get("size_bytes"):
            raise ValueError("远程产物大小不匹配")
        digest = sha256_file(path)
        if digest != record.get("sha256"):
            raise ValueError("远程产物 SHA256 不匹配")
        if name.casefold() in names:
            raise ValueError("远程 manifest 重复产物")
        names.add(name.casefold())
    actual = {p.relative_to(directory).as_posix().casefold() for p in directory.rglob("*") if p.is_file() and p.name != "manifest.json"}
    if actual != names or not any(name.endswith(".bmodel") for name in names):
        raise ValueError("远程 manifest 与实际 BMODEL 产物不匹配")
    def evidence_record(evidence):
        return {field: evidence.get(field) for field in ("name", "size_bytes", "sha256")}
    bmodels = [evidence_record(row) for row in records if str(row.get("name") or "").lower().endswith(".bmodel")]
    onnx_models = [evidence_record(row) for row in records if str(row.get("name") or "").lower().endswith(".onnx")]
    if bmodels != [evidence_record(structure.get("artifact") or {})] or onnx_models != [evidence_record(onnx)]:
        raise ValueError("远程验证证据未绑定到实际下载的 ONNX/BMODEL 文件")
    digest_required = (job.get("params") or {}).get("source_manifest_schema") == SOURCE_MANIFEST_SCHEMA_VERSION
    integrity = validate_remote_manifest_integrity(manifest, digest_required=digest_required)
    manifest["manifest_integrity"] = integrity
    if integrity.get("legacy_manifest"):
        manifest["legacy_manifest"] = True
    return manifest


def validate_remote_candidate_artifacts(directory, job, *, expected_job_id="", remote=None):
    """Validate a candidate-only remote package without promoting it."""
    from platform_core.deployment import sophon_candidate, sophon_warning
    directory = Path(directory).resolve()
    receipt_path = directory / sophon_candidate.CANDIDATE_EVIDENCE_NAME
    record = sophon_candidate.read_candidate_receipt(receipt_path)
    artifact = record.get("artifact") or {}
    onnx = record.get("onnx") or {}
    for item in (artifact, onnx):
        name = str(item.get("name") or "")
        if (not name or "/" in name or "\\" in name or ":" in name
                or ".." in PurePosixPath(name).parts):
            raise ValueError("远程候选产物路径非法")
        path = (directory / name).resolve()
        try:
            path.relative_to(directory)
        except ValueError as error:
            raise ValueError("远程候选产物越过解压目录") from error
    trace = job.get("source_trace") or {}
    source_path = Path(str(job.get("source_path") or ""))
    source_sha = str(trace.get("sha256") or "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", source_sha):
        source_sha = sha256_file(source_path) if source_path.is_file() else ""
    identity = {
        "job_id": str(expected_job_id or job.get("remote_job_id") or job.get("id") or ""),
        "algorithm_id": str(trace.get("algorithm_id") or ""),
        "version_id": str(trace.get("version_id") or ""),
        "source_sha256": source_sha,
    }
    identity = {key: value for key, value in identity.items() if value}
    sophon_candidate.validate_candidate_record(
        record, artifact_path=directory / artifact["name"], onnx_path=directory / onnx["name"],
        expected_source_identity=identity,
    )
    for key in ("supplemental", "fp16_source_comparison"):
        evidence = record.get(key)
        if not isinstance(evidence, dict):
            continue
        name = str(evidence.get("name") or "")
        if (not name or "/" in name or "\\" in name or ":" in name
                or ".." in PurePosixPath(name).parts or not (directory / name).is_file()
                or file_record_sha(directory / name) != evidence):
            raise ValueError(f"远程候选证据文件身份不匹配：{key}")
    public = sophon_candidate.public_candidate_projection(record)
    if public is None:
        raise ValueError("远程候选投影无效")
    if isinstance(remote, dict):
        remote_public = remote.get("sophon_candidate")
        if isinstance(remote_public, dict):
            for key in ("status", "terminal_status", "compiler_numeric_status",
                        "official_transform_status", "artifact", "onnx"):
                if remote_public.get(key) != public.get(key):
                    raise ValueError(f"远程任务回执与候选证据不一致：{key}")
        remote_warning = remote.get("sophon_quality_warning")
        if isinstance(remote_warning, dict):
            if (sophon_warning.canonical_json(sophon_warning.public_warning(remote_warning))
                    != sophon_warning.canonical_json(public["quality_warning"])):
                raise ValueError("远程任务告警与候选证据不一致")
    return public, record


def _sha_file(path: Path) -> str:
    return sha256_file(path)


def file_record_sha(path: Path) -> dict:
    return {
        "name": path.name, "sha256": sha256_file(path), "size_bytes": path.stat().st_size,
    }


def synchronize_remote_conversion(context, request, *, recovering=False, http=requests):
    jd = Path(request["job_dir"])
    jf = jd / "job.json"
    job = json.loads(jf.read_text(encoding="utf-8"))
    terminal = {"done", "failed", "stopped", "cancelled", "blocked_by_hardware",
                "blocked_by_environment", "candidate_ready"}
    if job.get("status") in terminal:
        return job
    connection = request.get("remote_connection") or {}
    base = str(connection.get("base_url") or "").rstrip("/")
    from platform_core.secrets import KeyringSecretStore
    key = KeyringSecretStore().get(str(connection.get("secret_ref") or "")) or ""
    rid = str(job.get("remote_job_id") or job["id"])
    upload_not_attempted = not job.get("remote_upload_attempted") and not job.get("remote_job_id")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", rid):
        raise ValueError("远程任务 ID 非法")
    headers = {"X-API-Key": key}
    # Conversion execution has no wall-clock deadline. Historical
    # ``remote_deadline`` / ``timeout_seconds`` values are ignored on purpose;
    # only explicit cancellation, real remote terminal states and fencing end
    # this sync loop.

    def persist():
        context.assert_current_execution()
        temporary = jf.with_name(f".job-{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
            context.assert_current_execution()
            os.replace(temporary, jf)
        finally:
            temporary.unlink(missing_ok=True)

    def stop():
        context.assert_current_execution()
        response = http.post(base + f"/api/deploy/jobs/{rid}/stop", headers=headers, timeout=10)
        _check_response(response)

    try:
        context.assert_current_execution()
        if context.cancel_requested() and upload_not_attempted:
            job.update(status="stopped", stage="已停止", message="用户取消", cancel_requested=True)
            persist()
            return job
        if not key:
            raise ConversionError("REMOTE_AUTH_REQUIRED", "远程转换需要 API Key", solution="配置远程部署资源密钥")
        if upload_not_attempted:
            # Persist request identity BEFORE upload: an ambiguous POST response
            # may only be resolved by reading this ID, never by creating a new job.
            # Recovery before this receipt exists still owns the first upload.
            job.update(remote_job_id=rid, remote_upload_attempted=True,
                       status="running", stage="上传到转换服务器", progress=5)
            persist()
            context.heartbeat(progress=5, stage=job["stage"])
            with ExitStack() as stack:
                source = Path(job["source_path"])
                stream = stack.enter_context(source.open("rb"))
                files = {"source_model": (source.name, stream, "application/octet-stream")}
                params = dict(job["params"])
                config = Path(str(params.pop("config_path", "") or ""))
                if config.is_file():
                    files["config_file"] = (config.name, stack.enter_context(config.open("rb")), "application/octet-stream")
                try:
                    context.assert_current_execution()
                    response = http.post(base + "/api/deploy/convert", headers=headers,
                        files=files,
                        data={"target": "sophon", "params_json": json.dumps(params), "client_job_id": rid,
                              "source_trace_json": json.dumps(job.get("source_trace") or {})}, timeout=30)
                    _check_response(response)
                    if response.json().get("job_id") != rid:
                        raise ValueError("远程服务器未保留客户端任务身份")
                except requests.RequestException:
                    # GET below resolves uncertain upload completion.
                    pass
        while True:
            context.assert_current_execution()
            if context.cancel_requested():
                stop()
                job.update(status="stopped", stage="已停止", message="用户取消", cancel_requested=True)
                persist()
                return job
            response = http.get(base + f"/api/deploy/jobs/{rid}", headers=headers, timeout=15)
            _check_response(response)
            remote = response.json()
            context.assert_current_execution()
            # Never import remote output paths or hardware success claims.
            for field in ("status", "stage", "progress", "message", "error", "error_code", "solution"):
                if field in remote:
                    job[field] = remote[field]
            if str(remote.get("status") or "").lower() == "failed":
                from platform_core.deployment.sophon_remote_diagnostic import (
                    validate_remote_failure_diagnostic,
                )
                validated = validate_remote_failure_diagnostic(
                    remote, expected_job_id=rid)
                if validated is not None:
                    job["sophon_failure_diagnostic"] = validated["diagnostic"]
                    if validated["quality_warning"] is not None:
                        job["sophon_quality_warning"] = validated["quality_warning"]
                    else:
                        job.pop("sophon_quality_warning", None)
                else:
                    job.pop("sophon_failure_diagnostic", None)
                    job.pop("sophon_quality_warning", None)
            if str(remote.get("status") or "").lower() in {"done", "blocked_by_hardware", "candidate_ready"}:
                candidate_ready = str(remote.get("status") or "").lower() == "candidate_ready"
                response = http.get(base + f"/api/deploy/jobs/{rid}/artifacts.zip", headers=headers, timeout=30, stream=True)
                _check_response(response)
                import tempfile
                with tempfile.TemporaryDirectory(prefix="remote-artifacts-", dir=jd) as temporary:
                    staged = Path(temporary)
                    archive = jd / "remote_artifacts.download"
                    try:
                        chunks = response.iter_content(1024**2) if hasattr(response, "iter_content") else [response.content]
                        received = 0
                        with archive.open("wb") as stream:
                            for chunk in chunks:
                                context.assert_current_execution()
                                received += len(chunk)
                                if received > 4 * 1024**3:
                                    raise ValueError("远程下载超出大小限制")
                                stream.write(chunk)
                        with zipfile.ZipFile(archive) as zf:
                            safe_extract_zip(zf, staged)
                    finally:
                        archive.unlink(missing_ok=True)
                        if hasattr(response, "close"):
                            response.close()
                    if candidate_ready:
                        public, candidate_record = validate_remote_candidate_artifacts(
                            staged, job, expected_job_id=rid, remote=remote,
                        )
                        artifacts = jd / "artifacts"
                        artifacts.mkdir(exist_ok=True)
                        for path in staged.rglob("*"):
                            if path.is_file():
                                context.assert_current_execution()
                                target = artifacts / path.relative_to(staged)
                                target.parent.mkdir(parents=True, exist_ok=True)
                                os.replace(path, target)
                        outputs = [{
                            "name": p.name, "path": str(p), "rel": str(p.relative_to(jd)),
                            "size_bytes": p.stat().st_size, "sha256": sha256_file(p),
                        } for p in sorted(artifacts.rglob("*")) if p.is_file()]
                        job.update(
                            status="candidate_ready", progress=100,
                            stage=str(remote.get("stage") or "候选已生成"),
                            message=str(remote.get("message") or "候选已生成 · 数值对照有差异"),
                            error="", error_code="", solution="",
                            conversion_status="candidate_ready",
                            validation_status="candidate_unverified",
                            hardware_verified=False, runtime_verified=False,
                            sophon_quality_warning=public["quality_warning"],
                            sophon_candidate=public, outputs=outputs,
                            manifest_path="", manifest_digest="", manifest_integrity={},
                            finished_at=str(remote.get("finished_at") or job.get("finished_at") or ""),
                            conversion_finished_at=str(remote.get("conversion_finished_at")
                                                       or job.get("conversion_finished_at") or ""),
                        )
                        persist()
                        return job
                    manifest = validate_remote_artifacts(staged, job)
                    manifest_integrity = dict(manifest.get("manifest_integrity") or {})
                    manifest.update(hardware_verified=False, status="converted_unverified")
                    (staged / "manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
                    artifacts = jd / "artifacts"
                    artifacts.mkdir(exist_ok=True)
                    for path in staged.rglob("*"):
                        if path.is_file():
                            context.assert_current_execution()
                            target = artifacts / path.relative_to(staged)
                            target.parent.mkdir(parents=True, exist_ok=True)
                            os.replace(path, target)
                if (manifest.get("tool") or {}).get("version"):
                    job["params"]={**job.get("params",{}),"sdk_version":manifest["tool"]["version"]}
                execution = manifest.get("execution_evidence") or {}
                job["execution_evidence"]=dict(execution) if isinstance(execution,dict) else {}
                job.update(status="blocked_by_hardware", hardware_verified=False, conversion_status="converted",
                    stage="等待目标硬件验证", progress=100, manifest_path=str(artifacts / "manifest.json"),
                    manifest_digest=str(manifest_integrity.get("manifest_digest") or ""),
                    manifest_integrity=manifest_integrity,
                    legacy_manifest=bool(manifest_integrity.get("legacy_manifest")),
                    outputs=[{"name":p.name,"path":str(p),"rel":str(p.relative_to(jd)),"size_bytes":p.stat().st_size}
                             for p in artifacts.rglob("*") if p.is_file() and p.suffix.lower() not in {".py",".md"}])
                persist()
                return job
            persist()
            context.heartbeat(progress=float(job.get("progress") or 0), stage=str(job.get("stage") or "远程转换中"))
            if job.get("status") in terminal:
                return job
            time.sleep(0.25)
    except ExecutionFencedError:
        raise
    except Exception as error:
        job.update(status="failed", stage="远程转换失败", error=str(error), message=str(error),
                   error_code=getattr(error, "code", "REMOTE_CONVERSION_FAILED"),
                   solution=getattr(error, "solution", "检查远程任务状态与产物后重试"))
        persist()
        return job
