"""Same-attempt risk confirmation for blocked Sophon BM1688 diagnostic BModels.

Reuses the original job/attempt files, normal archive/finalize manifest rules,
the canonical ModelArtifact registration owner and the existing external
publish owner. Never creates a conversion task/attempt and never runs compiler,
exporter, simulator or numeric comparison again.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

from filelock import FileLock
from platform_core.conversion import (
    build_manifest, file_record, finalize_conversion_manifest,
    sha256_file, source_manifest_summary, validate_target,
    verify_source_manifest_digest,
)
from platform_core.deployment import sophon_warning
from platform_core.errors import PlatformError
from platform_core.model_artifacts import (
    ModelArtifactService,
    model_delivery_reservation,
    model_delivery_version_fence,
    register_risk_confirmed_conversion_artifact,
    model_delivery_is_reserved,
)
from platform_core.algorithms import list_algorithms
from platform_core.algorithm_repository import open_retirement_mutation_store

SCHEMA = "sophon-risk-continuation-v1"
REQUEST_SCHEMA = "sophon-risk-continuation-v1"
REQUEST_ACTION = "confirm_and_continue"
CONFIRM_SCHEMA = "sophon-risk-confirmation-v1"
CONFIRM_FILE = "sophon_risk_confirmation.json"
_REQUIRED_NOT_EXECUTED = {"compare_sophon_outputs", "compare_sophon_simulation_vs_tpu_npz"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _safe_write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(json.dumps(dict(value), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default
    except Exception:
        return default


def _job_dir(job_dir: Path) -> Path:
    return Path(job_dir)


def _binding(job: Mapping[str, Any]) -> tuple[str, str]:
    for source in (job.get("source_trace"), job.get("source_meta")):
        if not isinstance(source, Mapping):
            continue
        algorithm_id = str(source.get("algorithm_id") or "").strip()
        version_id = str(source.get("version_id") or "").strip()
        if algorithm_id and version_id:
            return algorithm_id, version_id
    match = re.fullmatch(r"version::([^:]+)::([^:]+)", str(job.get("source_id") or "").strip())
    return (match.group(1), match.group(2)) if match else ("", "")


def _record(value, field: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{field} 证据记录缺失")
    name = str(value.get("name") or "")
    if (not name or "/" in name or "\\" in name or name in {".", ".."}
            or len(name) > 200):
        raise ValueError(f"{field} 文件名无效")
    digest = str(value.get("sha256") or "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError(f"{field} 摘要无效")
    size = value.get("size_bytes")
    if type(size) is not int or size <= 0:
        raise ValueError(f"{field} 文件大小无效")
    return {"name": name, "sha256": digest, "size_bytes": size}


def _work_file(work: Path, record: Mapping[str, Any], field: str) -> Path:
    record = _record(record, field)
    path = work / record["name"]
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"{field} 保留文件缺失或为符号链接：{record['name']}")
    actual = file_record(path)
    if actual != record:
        raise ValueError(f"{field} 保留文件摘要/大小与证据不一致：{record['name']}")
    return path


def _structural(job: Mapping[str, Any], expected_attempt: int | None = None) -> tuple[list[str], dict[str, Any]]:
    reasons: list[str] = []
    facts: dict[str, Any] = {}
    algorithm_id, version_id = _binding(job)
    facts["algorithm_id"], facts["version_id"] = algorithm_id, version_id
    if str(job.get("target") or "").strip().lower() != "sophon":
        reasons.append("非算能转换任务")
    if str(job.get("status") or "").strip().lower() != "failed":
        reasons.append("原转换任务不是失败终态")
    if str(job.get("error_code") or "") != "SOPHON_OUTPUT_BINDING_FAILED":
        reasons.append("拦截错误码不是 SOPHON_OUTPUT_BINDING_FAILED")
    if (job.get("remote_job_id") or job.get("remote_upload_attempted")
            or str((job.get("resource") or {}).get("mode") or "").strip().lower() == "remote"):
        reasons.append("远端诊断产物缺少受控取回能力；当前仅支持本机同一 attempt 保留证据")
    diagnostic = job.get("sophon_failure_diagnostic")
    if not isinstance(diagnostic, Mapping) or diagnostic.get("schema") != "sophon-failure-diagnostic-v1":
        reasons.append("缺少结构化失败诊断")
        return reasons, facts
    if expected_attempt is not None and (
            str(diagnostic.get("job_id") or "") != str(job.get("id") or "")
            or diagnostic.get("attempt") != expected_attempt):
        reasons.append("诊断身份未绑定当前 job/attempt")
    facts["diagnostic"] = dict(diagnostic)
    mapping = diagnostic.get("compiler_output_mapping")
    if not isinstance(mapping, Mapping) or mapping.get("status") != "MISSING":
        reasons.append("缺少可信编译器映射缺失证据")
    tpu = diagnostic.get("tpu_ir_mapping")
    if not isinstance(tpu, Mapping) or tpu.get("status") != "UNCONFIRMED":
        reasons.append("TPU IR 输出归属并非未确认状态")
    else:
        if tpu.get("cause") != "competing_sdk_alias_candidates":
            reasons.append("未确认原因不是 TPU IR SDK 别名候选竞争")
        if tpu.get("selection") is not None:
            reasons.append("未确认状态不得已选择候选")
        facts["tpu_ir_mapping"] = dict(tpu)
    independent = diagnostic.get("independent_source_comparison")
    if (not isinstance(independent, Mapping) or independent.get("status") != "EXECUTED"
            or independent.get("differences_recorded") is not True):
        reasons.append("独立源 ONNX 对照未执行或未记录数值差异")
    else:
        facts["independent"] = dict(independent)
    skipped = {str(item.get("check") or "") for item in (diagnostic.get("not_executed") or [])
               if isinstance(item, Mapping) and item.get("executed") is False}
    if not _REQUIRED_NOT_EXECUTED <= skipped:
        reasons.append("缺少因归属未确认而跳过的检查清单")
    facts["not_executed"] = list(diagnostic.get("not_executed") or [])[:16]
    warning = sophon_warning.public_warning(job.get("sophon_quality_warning"))
    if warning is None:
        reasons.append("缺少结构化纯数值差异质量告警")
    else:
        differences = warning.get("differences") or []
        fp16 = [item for item in differences
                if str(item.get("stage") or "") == "FP16_SOURCE_ONNX_COMPARISON"]
        if not differences or not fp16:
            reasons.append("独立源 ONNX 对照未保留可审计的纯数值差异")
        for item in differences:
            if str(item.get("status") or "") != "failed":
                reasons.append("存在非数值失败差异")
                break
            if str(item.get("category") or "numeric_tolerance") != "numeric_tolerance":
                reasons.append("差异类别不是纯数值容差")
                break
            for key in ("actual", "reference_threshold"):
                value = item.get(key)
                if value is not None and not isinstance(value, (int, float, str)):
                    reasons.append("差异指标格式无效")
                    break
        attempt_value = warning.get("attempt")
        if expected_attempt is not None and attempt_value != expected_attempt:
            reasons.append("质量告警未绑定当前任务尝试")
        identity = warning.get("source_identity") if isinstance(warning.get("source_identity"), Mapping) else {}
        if identity.get("job_id") and str(identity.get("job_id")) != str(job.get("id") or ""):
            reasons.append("质量告警 job 身份与当前任务不一致")
        if identity.get("algorithm_id") and algorithm_id and str(identity.get("algorithm_id")) != algorithm_id:
            reasons.append("质量告警算法身份与当前任务不一致")
        if identity.get("version_id") and version_id and str(identity.get("version_id")) != version_id:
            reasons.append("质量告警版本身份与当前任务不一致")
        facts["quality_warning"] = warning
    sdk = diagnostic.get("sdk") if isinstance(diagnostic.get("sdk"), Mapping) else {}
    params = job.get("params") if isinstance(job.get("params"), Mapping) else {}
    chip = str(sdk.get("chip") or "").lower()
    precision = str(sdk.get("precision") or "").lower()
    if (not chip or chip != str(params.get("chip") or "").lower()
            or precision != str(params.get("precision") or "").lower()):
        reasons.append("诊断 SDK 芯片/精度与原任务参数不一致")
    if chip != "bm1688":
        reasons.append("目标芯片不是算能 BM1688")
    if precision != "fp16":
        reasons.append("诊断产物精度不是 FP16")
    facts["sdk"] = {"version": str(sdk.get("version") or ""), "chip": chip, "precision": precision}
    if not algorithm_id or not version_id:
        reasons.append("转换任务未绑定算法版本")
    return reasons, facts


def _verify_full(job_dir: Path, job: Mapping[str, Any], *, expected_attempt: int,
                 data_dir: Path, verify_tpu_archive_integrity: bool = True) -> tuple[list[str], dict[str, Any]]:
    reasons, facts = _structural(job, expected_attempt)
    if not isinstance(expected_attempt, int) or expected_attempt < 1:
        return reasons + ["缺少当前任务 attempt 身份"], facts
    diagnostic = facts.get("diagnostic") or {}
    if str(diagnostic.get("job_id") or "") != str(job.get("id") or "") or \
            diagnostic.get("attempt") != expected_attempt:
        return reasons + ["诊断身份未绑定当前 job/attempt"], facts
    job_dir = _job_dir(job_dir)
    work = job_dir / "work"
    try:
        candidate = _read_json(work / "sophon_candidate.json")
        if not isinstance(candidate, Mapping):
            raise ValueError("缺少诊断候选事实文件")
        if (candidate.get("compiler_numeric_status") != "DIAGNOSTIC_NUMERIC_DIFFERENCES_UNCONFIRMED"
                or candidate.get("terminal_status") or candidate.get("formal_activation_eligible") is not False):
            raise ValueError("诊断候选事实不是仅保留的诊断状态")
        candidate_source = candidate.get("source_identity") if isinstance(candidate.get("source_identity"), Mapping) else {}
        if str(candidate_source.get("job_id") or "") != str(job.get("id") or ""):
            raise ValueError("诊断候选事实未绑定当前 job")
        if candidate_source.get("project_id") and str(candidate_source.get("project_id")) != str(job.get("project_id") or ""):
            raise ValueError("诊断候选事实项目身份不一致")
        if candidate_source.get("algorithm_id") and str(candidate_source.get("algorithm_id")) != str(facts.get("algorithm_id") or ""):
            raise ValueError("诊断候选事实算法身份不一致")
        if candidate_source.get("version_id") and str(candidate_source.get("version_id")) != str(facts.get("version_id") or ""):
            raise ValueError("诊断候选事实版本身份不一致")
        artifact_record = _record(candidate.get("artifact"), "BModel 产物身份")
        bmodel_path = _work_file(work, artifact_record, "BModel 产物")
        candidate_path = work / "sophon_candidate.json"
        candidate_record = file_record(candidate_path)
        candidate_mapping = candidate.get("tpu_ir_mapping")
        diagnostic_mapping = facts.get("tpu_ir_mapping") or {}
        if not isinstance(candidate_mapping, Mapping) or _canonical(candidate_mapping) != _canonical(diagnostic_mapping):
            raise ValueError("诊断候选事实的 TPU IR 归属证据与失败诊断不一致")
        fp16 = _read_json(work / "sophon_fp16_source_comparison.json")
        if not isinstance(fp16, Mapping):
            raise ValueError("缺少独立源 ONNX 对照证据文件")
        evidence_file = work / "sophon_fp16_source_comparison.json"
        fp16_record = file_record(evidence_file)
        if _record(candidate.get("fp16_source_comparison"), "候选独立对照证据") != fp16_record:
            raise ValueError("诊断候选事实未绑定独立源对照证据")
        independent = facts.get("independent") or {}
        if _record(independent.get("evidence"), "独立源对照证据") != fp16_record:
            raise ValueError("独立源对照证据文件身份与失败诊断不一致")
        from platform_core.deployment import sophon_numeric as numeric
        if fp16.get("policy") != numeric.FP16_POLICY or fp16.get("scope") != "SYNTHETIC_ONLY":
            raise ValueError("独立源对照证据策略或范围不符")
        if _record(fp16.get("artifact"), "独立对照 BModel 身份") != artifact_record:
            raise ValueError("独立源对照 BModel 身份与确认产物不一致")
        artifact_identity = diagnostic_mapping.get("evidence_identity") or {}
        tpu_archive_path = None
        if isinstance(artifact_identity, Mapping):
            for key, label in (("onnx", "源 ONNX"), ("input", "冻结输入"),
                               ("top_reference", "TOP 参考"), ("tpu_ir_output", "TPU IR 归档")):
                record = artifact_identity.get(key)
                if record is not None:
                    checked_path = _work_file(work, _record(record, label), label)
                    if key == "tpu_ir_output":
                        tpu_archive_path = checked_path
        if verify_tpu_archive_integrity:
            if tpu_archive_path is None:
                raise ValueError("缺少 TPU IR 归档身份，无法核验归档完整性")
            candidate_names = diagnostic_mapping.get("candidate_names")
            if not isinstance(candidate_names, list) or not candidate_names:
                candidate_names = [
                    row.get("name") for row in (diagnostic_mapping.get("candidates") or [])
                    if isinstance(row, Mapping) and isinstance(row.get("name"), str)
                ]
            expected_shape = diagnostic_mapping.get("expected_shape")
            expected_dtype = diagnostic_mapping.get("expected_dtype")
            numeric.validate_archive_member_integrity(
                tpu_archive_path, candidate_names,
                expected_shape=expected_shape if isinstance(expected_shape, list) else None,
                expected_dtype=str(expected_dtype) if isinstance(expected_dtype, str) and expected_dtype else None,
                stage="风险确认 TPU IR 归档完整性")
        onnx_record = _record(fp16.get("source_onnx"), "源 ONNX 身份")
        onnx_path = _work_file(work, onnx_record, "源 ONNX")
        if _record(candidate.get("onnx"), "诊断候选源 ONNX") != onnx_record:
            raise ValueError("诊断候选事实源 ONNX 身份与独立源对照不一致")
        if isinstance(artifact_identity, Mapping) and artifact_identity.get("onnx") is not None:
            if _record(artifact_identity.get("onnx"), "源 ONNX 身份") != onnx_record:
                raise ValueError("独立源对照 ONNX 身份与失败诊断不一致")
        checkpoint_path = work / "sophon_onnx_checkpoint.json"
        checkpoint = _read_json(checkpoint_path)
        if not isinstance(checkpoint, Mapping):
            raise ValueError("缺少当前 attempt 的 ONNX 检查点")
        if (str(checkpoint.get("job_id") or "") != str(job.get("id") or "")
                or checkpoint.get("attempt") != expected_attempt):
            raise ValueError("当前 attempt 的 ONNX 检查点身份不一致")
        if _record(checkpoint.get("onnx"), "检查点源 ONNX") != onnx_record:
            raise ValueError("当前 attempt 的 ONNX 检查点与独立源对照不一致")
        checkpoint_identity = checkpoint.get("identity") if isinstance(checkpoint.get("identity"), Mapping) else {}
        source_path = Path(str(job.get("source_path") or ""))
        recorded_source_sha = str((job.get("source_trace") or {}).get("sha256") or "").lower()
        if not recorded_source_sha or not re.fullmatch(r"[0-9a-f]{64}", recorded_source_sha):
            raise ValueError("原任务缺少可核验源模型摘要")
        if checkpoint_identity.get("source_sha256") and str(checkpoint_identity.get("source_sha256")) != recorded_source_sha:
            raise ValueError("当前 attempt 检查点源摘要与原任务不一致")
        if checkpoint_identity.get("project_id") and str(checkpoint_identity.get("project_id")) != str(job.get("project_id") or ""):
            raise ValueError("当前 attempt 检查点项目身份不一致")
        if checkpoint_identity.get("source_id") and str(checkpoint_identity.get("source_id")) != str(job.get("source_id") or ""):
            raise ValueError("当前 attempt 检查点源模型绑定不一致")
        if candidate_source.get("source_sha256") and str(candidate_source.get("source_sha256")) != recorded_source_sha:
            raise ValueError("诊断候选事实源摘要与原任务不一致")
        supplemental = None
        supplemental_record = None
        candidate_supplemental = candidate.get("supplemental")
        if candidate_supplemental is not None or candidate.get("official_transform_status") == "FAILED":
            # Historical TOP-failure supplemental reports keep the original
            # same-attempt identity and contract checks.
            supplemental_record = _record(candidate_supplemental, "TOP 补充证据")
            supplemental_path = _work_file(work, supplemental_record, "TOP 补充证据")
            supplemental = _read_json(supplemental_path)
            if not isinstance(supplemental, Mapping):
                raise ValueError("TOP 补充证据格式无效")
        elif candidate.get("official_transform_status") not in (None, "PASSED"):
            raise ValueError("诊断候选 TOP 官方验证状态无效")
        warning_file = work / "sophon_quality_warning.json"
        warning_json = _read_json(warning_file)
        if not isinstance(warning_json, Mapping):
            raise ValueError("缺少已落盘的数值质量告警证据")
        warning_public = sophon_warning.public_warning(warning_json)
        if warning_public is None or _canonical(warning_public) != _canonical(facts.get("quality_warning") or {}):
            raise ValueError("落盘数值质量告警与任务告警不一致")
        contract = fp16.get("contract")
        if not isinstance(contract, Mapping):
            raise ValueError("独立源对照缺少部署合同")
        if supplemental is not None and isinstance(supplemental.get("contract"), Mapping) \
                and _canonical(supplemental.get("contract")) != _canonical(contract):
            raise ValueError("独立源对照部署合同与 TOP 补充证据不一致")
        output_name = str(contract.get("output_name") or "")
        labels = contract.get("labels")
        if (not output_name or not isinstance(labels, list) or not labels
                or any(not isinstance(item, str) or not item.strip() for item in labels)):
            raise ValueError("独立源对照缺少输出名称或标签顺序")
        if (not contract.get("input_shape") or not contract.get("input_name")
                or not contract.get("layout") or contract.get("objectness") is not False
                or contract.get("embedded_nms") is not False):
            raise ValueError("独立源对照缺少输入输出合同")
        source_trace = job.get("source_trace") if isinstance(job.get("source_trace"), Mapping) else {}
        source_codes = source_trace.get("label_codes")
        if isinstance(source_codes, list) and source_codes and list(source_codes) != list(labels):
            raise ValueError("独立源对照标签顺序与原任务标签合同不一致")
        if supplemental is not None:
            try:
                ordered_samples = numeric.require_synthetic_sample_set(fp16)
            except ValueError as error:
                raise ValueError(f"独立源对照样本集合无效：{error}") from error
        else:
            if fp16.get("protocol") not in (None, numeric.FROZEN_SOURCE_PROTOCOL):
                raise ValueError("独立源对照冻结输入协议身份无效")
            try:
                ordered_samples = numeric.require_frozen_source_sample_set(fp16)
            except ValueError as error:
                raise ValueError(f"独立源对照冻结输入样本无效：{error}") from error
            frozen_input = _record(fp16.get("input"), "独立对照冻结输入")
            _work_file(work, frozen_input, "独立对照冻结输入")
            candidate_input = candidate.get("input")
            if not isinstance(candidate_input, Mapping) \
                    or _record(candidate_input, "候选冻结输入") != frozen_input:
                raise ValueError("独立源对照冻结输入与候选输入身份不一致")
            if isinstance(artifact_identity, Mapping) and artifact_identity.get("input") is not None:
                if _record(artifact_identity.get("input"), "冻结输入身份") != frozen_input:
                    raise ValueError("独立源对照冻结输入与失败诊断不一致")
        numeric_differences = 0
        for index, sample in enumerate(ordered_samples):
            if not isinstance(sample, Mapping):
                raise ValueError("独立源对照样本格式无效")
            _work_file(work, _record(sample.get("input"), "独立对照样本输入"), "独立对照样本输入")
            binding = sample.get("output_binding")
            if not isinstance(binding, Mapping) or set(binding) != {output_name}:
                raise ValueError("最终 BModel 输出绑定未唯一绑定源合同")
            chosen = binding.get(output_name)
            if not isinstance(chosen, str) or not chosen or chosen not in {
                    output_name, output_name + "_f32", output_name + "_Concat",
                    output_name + "_Concat_f32"}:
                raise ValueError("最终 BModel 输出绑定名称未确认")
            output_record = sample.get("output")
            if output_record is None:
                raise ValueError("独立源对照样本缺少输出证据")
            _work_file(work, _record(output_record, "独立对照输出"), "独立对照输出")
            metrics = sample.get("metrics") if isinstance(sample.get("metrics"), Mapping) else None
            if not isinstance(metrics, Mapping):
                raise ValueError("独立源对照缺少可审计指标")
            differences = metrics.get("differences") if isinstance(metrics.get("differences"), list) else []
            for difference in differences:
                if not isinstance(difference, Mapping):
                    continue
                if str(difference.get("status") or "") != "failed":
                    raise ValueError("独立源对照存在非失败数值差异记录")
                if str(difference.get("category") or "numeric_tolerance") != "numeric_tolerance":
                    raise ValueError("独立源对照差异类别不是纯数值容差")
                numeric_differences += 1
        if numeric_differences <= 0:
            raise ValueError("独立源对照没有记录纯数值差异指标")
        if source_path.is_symlink() or not source_path.is_file():
            raise ValueError("原任务源模型文件缺失")
        if sha256_file(source_path) != recorded_source_sha:
            raise ValueError("原任务源模型摘要已变化")
        # Algorithm/version must exist and not be retired for a new registration.
        algorithms_path = Path(data_dir) / "projects" / str(job.get("project_id") or "") / "algorithms.json"
        algorithms = list_algorithms(algorithms_path)
        algorithm = next((row for row in algorithms
                          if str(row.get("id") or "") == facts["algorithm_id"]), None)
        version = next((row for row in (algorithm or {}).get("versions") or []
                        if str(row.get("id") or "") == facts["version_id"]), None)
        if algorithm is None or version is None:
            raise ValueError("目标算法版本不存在")
        if (algorithm.get("external_delete_pending") is True or version.get("retired") is True
                or str(version.get("retirement_status") or "").lower() in {"retired", "retiring"}):
            raise ValueError("目标算法版本已退役或删除中")
        from platform_core.model_metadata import frozen_weight_labels
        declared_version_labels = bool(version.get("label_codes") or version.get("label_schema"))
        version_labels = frozen_weight_labels(version)
        if declared_version_labels and version_labels is None:
            raise ValueError("目标版本冻结标签合同无效")
        if version_labels is not None and list(version_labels) != list(labels):
            raise ValueError("独立源对照标签顺序与目标版本标签合同不一致")
    except (OSError, ValueError) as error:
        reasons.append(str(error))
        return reasons, facts
    facts.update({
        "work": str(work), "artifact": artifact_record, "artifact_path": str(bmodel_path),
        "onnx": onnx_record, "onnx_path": str(onnx_path),
        "fp16_evidence": fp16_record, "contract": dict(contract),
        "labels": list(labels), "output_name": output_name,
        "quality_warning_file": file_record(warning_file),
        "source_sha256": recorded_source_sha, "source_path": str(source_path),
        "candidate_file": candidate_record,
        "supplemental": supplemental_record,
    })
    return reasons, facts


def _confirmation_path(job_dir: Path) -> Path:
    return _job_dir(job_dir) / CONFIRM_FILE


def _load_confirmation(job_dir: Path) -> dict | None:
    value = _read_json(_confirmation_path(job_dir))
    return value if isinstance(value, dict) else None


def _evidence_digest(facts: Mapping[str, Any]) -> str:
    projection = {
        "artifact": facts.get("artifact"), "onnx": facts.get("onnx"),
        "fp16_evidence": facts.get("fp16_evidence"),
        "source_sha256": facts.get("source_sha256"),
        "labels": facts.get("labels"), "contract": facts.get("contract"),
        "tpu_ir_mapping": facts.get("tpu_ir_mapping"),
        "candidate": facts.get("candidate_file"),
        "quality_warning": facts.get("quality_warning_file"),
        "supplemental": facts.get("supplemental"),
    }
    return hashlib.sha256(json.dumps(projection, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def _public_archive(value: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value.get(key) for key in ("status", "manifest", "artifact", "onnx", "evidence", "error") if key in value}


def _public_registration(value: Mapping[str, Any]) -> dict[str, Any]:
    artifact = value.get("artifact") if isinstance(value.get("artifact"), Mapping) else {}
    return {
        "status": value.get("status"),
        **({"artifact_id": value.get("artifact_id")} if value.get("artifact_id") else {}),
        **({"artifact": {key: artifact.get(key) for key in (
            "artifact_id", "file_name", "sha256", "size_bytes", "target", "chip_code", "storage_status"
        ) if key in artifact}} if artifact else {}),
        **({"download_url": value.get("download_url")} if value.get("download_url") else {}),
        **({"error": value.get("error")} if value.get("error") else {}),
        **({"reason": value.get("reason")} if value.get("reason") else {}),
    }


def _public_send(value: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value.get(key) for key in (
        "status", "target", "external_weight_id", "external_algo_version_id",
        "request_identity", "error_code", "error",
    ) if key in value}


def project(
    job_dir: Path, job: Mapping[str, Any], *, full: bool = False,
    expected_attempt: int | None = None, data_dir: Path | None = None,
) -> dict[str, Any]:
    reasons, facts = (_verify_full(job_dir, job, expected_attempt=int(expected_attempt or 0), data_dir=Path(data_dir))
                      if full else _structural(job, expected_attempt))
    confirmation = _load_confirmation(job_dir)
    result: dict[str, Any] = {
        "schema": SCHEMA,
        "job_id": str(job.get("id") or ""),
        "attempt": int(expected_attempt or (confirmation or {}).get("attempt") or 0),
        "algorithm_id": facts.get("algorithm_id") or "",
        "version_id": facts.get("version_id") or "",
        "chip": (facts.get("sdk") or {}).get("chip") or "",
        "precision": (facts.get("sdk") or {}).get("precision") or "",
        "sdk_version": (facts.get("sdk") or {}).get("version") or "",
        "available": not reasons and confirmation is None,
        "reasons": reasons[:12],
        "risk": {
            "compiler_output_mapping": "MISSING",
            "tpu_ir_mapping": "UNCONFIRMED",
            "candidate_names": list((facts.get("tpu_ir_mapping") or {}).get("candidate_names") or []),
            "not_executed": [
                {"stage": item.get("stage"), "check": item.get("check"), "reason": item.get("reason")}
                for item in (facts.get("not_executed") or []) if isinstance(item, Mapping)
            ][:12],
            "differences": list((facts.get("quality_warning") or {}).get("differences") or [])[:8],
            "unfinished_verifications": list(
                (facts.get("quality_warning") or {}).get("unfinished_verifications") or [])[:8],
        },
        "artifact": facts.get("artifact") or None,
        "labels": facts.get("labels") or [],
        "confirmation": None,
    }
    if confirmation is not None:
        evidence = confirmation.get("evidence") if isinstance(confirmation.get("evidence"), Mapping) else {}
        if result.get("artifact") is None and isinstance(evidence.get("artifact"), Mapping):
            result["artifact"] = dict(evidence["artifact"])
        if not result.get("labels") and isinstance(evidence.get("labels"), list):
            result["labels"] = list(evidence["labels"])
        if not result.get("chip") and isinstance(evidence.get("contract"), Mapping):
            result["chip"] = str(evidence["contract"].get("chip") or result.get("chip") or "")
        result["confirmation"] = {
            "confirmation_id": confirmation.get("confirmation_id"),
            "confirmed_by": confirmation.get("confirmed_by"),
            "confirmed_at": confirmation.get("confirmed_at"),
        }
        result["archive"] = _public_archive(confirmation.get("archive") or {})
        result["registration"] = _public_registration(confirmation.get("registration") or {})
        result["download"] = {key: value for key, value in (confirmation.get("download") or {}).items()
                              if key in {"status", "url"}}
        result["send"] = _public_send(confirmation.get("send") or {})
        reg = confirmation.get("registration") or {}
        send = confirmation.get("send") or {}
        if reg.get("status") == "registered":
            result["status"] = "send_" + str(send.get("status") or "not_started")
        elif reg.get("status") == "failed":
            result["status"] = "registration_failed"
        elif (confirmation.get("archive") or {}).get("status") == "failed":
            result["status"] = "archive_failed"
        else:
            result["status"] = "confirmed"
    else:
        result["status"] = "eligible" if not reasons else "unavailable"
    return result


def _copy_archive_file(source: Path, destination_dir: Path, expected: Mapping[str, Any]) -> Path:
    source = Path(source)
    if source.is_symlink() or not source.is_file():
        raise ValueError(f"归档源文件缺失或为符号链接：{source.name}")
    if file_record(source) != _record(expected, "归档源身份"):
        raise ValueError(f"归档源文件身份变化：{source.name}")
    destination_dir.mkdir(parents=True, exist_ok=True)
    target = destination_dir / source.name
    if target.is_symlink():
        raise ValueError(f"归档目标不能是符号链接：{target.name}")
    if target.is_file():
        if file_record(target) == _record(expected, "归档已有产物"):
            return target
        raise ValueError(f"归档目录已有不同内容文件：{target.name}")
    temporary = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    try:
        shutil.copy2(source, temporary)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    if file_record(target) != _record(expected, "归档产物身份"):
        raise ValueError(f"归档产物身份不一致：{target.name}")
    return target


def _archive(job_dir: Path, job: Mapping[str, Any], facts: Mapping[str, Any],
             confirmation: Mapping[str, Any]) -> dict[str, Any]:
    job_dir = _job_dir(job_dir)
    artifacts_dir = job_dir / "artifacts"
    work = Path(str(facts["work"]))
    bmodel_source = Path(str(facts["artifact_path"]))
    onnx_source = Path(str(facts["onnx_path"]))
    artifact_record = dict(facts["artifact"])
    onnx_record = dict(facts["onnx"])
    bmodel_copy = _copy_archive_file(bmodel_source, artifacts_dir, artifact_record)
    onnx_copy = _copy_archive_file(onnx_source, artifacts_dir, onnx_record)
    archived = [file_record(bmodel_copy, relative_to=artifacts_dir),
                file_record(onnx_copy, relative_to=artifacts_dir)]
    evidence_files = []
    evidence_specs = [
        ("sophon_fp16_source_comparison.json", facts.get("fp16_evidence")),
        ("sophon_quality_warning.json", facts.get("quality_warning_file")),
        ("sophon_candidate.json", facts.get("candidate_file")),
    ]
    if facts.get("supplemental") is not None:
        evidence_specs.insert(0, ("sophon_top_supplemental.json", facts.get("supplemental")))
    for name, expected in evidence_specs:
        if not isinstance(expected, Mapping):
            raise ValueError(f"缺少同 attempt 证据：{name}")
        source = work / name
        copied = _copy_archive_file(source, artifacts_dir, expected)
        archived.append(file_record(copied, relative_to=artifacts_dir))
        evidence_files.append(file_record(copied, relative_to=artifacts_dir))
    params = validate_target("sophon", dict(job.get("params") or {}))
    contract = facts["contract"]
    sdk = facts["sdk"]
    source_trace = dict(job.get("source_trace") or {})
    toolchain_version = str(sdk.get("version") or "")
    validation = {
        "structure": "passed", "chip": str(params.get("chip") or ""),
        "hardware_verified": False,
        "toolchain": {"available": True, "version": toolchain_version},
        "inspection": str((facts.get("diagnostic") or {}).get("bmodel_structure") or {}),
        "artifact": artifact_record,
        "precision": str(params.get("precision") or ""),
        "attempt": int(confirmation.get("attempt") or 0),
        "risk_confirmation": {
            "confirmation_id": confirmation["confirmation_id"],
            "numeric_status": "failed_with_recorded_differences",
            "tpu_ir_mapping": "UNCONFIRMED",
            "not_executed": list(confirmation.get("risk", {}).get("not_executed") or []),
        },
        "model_validation_status": "incomplete",
        "compiler_numeric_status": "risk_confirmed_numeric_difference",
    }
    validation_path = artifacts_dir / "sophon_validation.json"
    _safe_write_json(validation_path, validation)
    archived.append(file_record(validation_path, relative_to=artifacts_dir))
    source_path = Path(str(job.get("source_path") or ""))
    source_sha = str(facts["source_sha256"])
    if source_path.is_symlink() or not source_path.is_file() or sha256_file(source_path) != source_sha:
        raise ValueError("原任务源模型在归档前身份变化")
    source_sha_recheck = {
        "status": "matched", "recorded_sha256": source_sha,
        "computed_sha256": source_sha, "reason": "",
    }
    onnx_validation = {
        "opset_imports": [],
        "input_shapes": [list(contract.get("input_shape") or [])],
        "input_types": [],
        "input_names": [str(contract.get("input_name") or "")],
        "output_shapes": [],
        "output_types": [],
        "output_names": [str(contract.get("output_name") or "")],
        "output_inferred_shapes": [],
        "output_dtypes": [],
        "floating_tensor_types": [],
    }
    from deployment_worker import build_conversion_source_manifest
    source_manifest = build_conversion_source_manifest(
        source=source_path, source_trace=source_trace,
        source_meta=dict(job.get("source_meta") or {}), params=params,
        target="sophon", tool_name="tpu-mlir", tool_version=toolchain_version,
        tool_python=str((job.get("resource") or {}).get("python_path") or "")
        if source_path.suffix.lower() in {".pt", ".pth"} else "",
        toolchain_file=work / "pt_export_toolchain.json",
        onnx_record=onnx_record, onnx_validation=onnx_validation,
        output_records=archived, source_sha_recheck=source_sha_recheck,
    )
    manifest = build_manifest(
        source={
            **source_trace,
            "sha256": source_sha,
            "version_id": facts["version_id"],
            "algorithm_id": facts["algorithm_id"],
            "file_name": source_path.name,
            "size_bytes": source_path.stat().st_size,
            "label_codes": list(facts.get("labels") or []),
        },
        onnx={
            **onnx_record,
            "input_shapes": [list(contract.get("input_shape") or [])],
            "input_names": [str(contract.get("input_name") or "")],
            "output_names": [str(contract.get("output_name") or "")],
            "output_count": 1,
        },
        target=params,
        tool={"name": "tpu-mlir", "version": toolchain_version, "resource_id": ""},
        outputs=archived,
        hardware_verified=False,
        parameters=params,
    )
    manifest["created_at"] = str(confirmation.get("confirmed_at") or _now())
    manifest["job_id"] = str(job.get("id") or "")
    manifest["source_attempt"] = int(confirmation.get("attempt") or 0)
    manifest["execution_evidence"] = {
        "compiler_completed": True,
        "compiler_numeric_status": "DIAGNOSTIC_NUMERIC_DIFFERENCES_UNCONFIRMED",
        "numeric_status": "failed",
        "hardware_status": "not_verified",
        "formal_activation_eligible": False,
        "risk_confirmation_id": str(confirmation["confirmation_id"]),
        "tpu_ir_mapping": "UNCONFIRMED",
        "not_executed": list(confirmation.get("risk", {}).get("not_executed") or []),
        "source_sha256_recheck": source_sha_recheck,
    }
    manifest["risk_confirmation"] = {
        "confirmation_id": confirmation["confirmation_id"],
        "confirmed_by": confirmation["confirmed_by"],
        "confirmed_at": confirmation["confirmed_at"],
        "attempt": int(confirmation.get("attempt") or 0),
        "evidence_digest": confirmation.get("evidence_digest"),
        "risk": dict(confirmation.get("risk") or {}),
    }
    manifest["source_manifest"] = source_manifest
    manifest["completed_at"] = str(confirmation.get("confirmed_at") or _now())
    finalize_conversion_manifest(manifest)
    if not verify_source_manifest_digest(manifest)["valid"]:
        raise ValueError("归档清单摘要自校验失败")
    manifest_path = artifacts_dir / "manifest.json"
    if manifest_path.is_symlink():
        raise ValueError("归档清单不能是符号链接")
    if manifest_path.is_file():
        existing = _read_json(manifest_path, {})
        if (not isinstance(existing, Mapping)
                or str(existing.get("job_id") or "") != str(job.get("id") or "")
                or (existing.get("risk_confirmation") or {}).get("confirmation_id")
                != confirmation["confirmation_id"]):
            raise ValueError("归档目录已有其他任务或确认的清单")
    _safe_write_json(manifest_path, manifest)
    return {
        "status": "archived", "manifest_name": manifest_path.name,
        "manifest": file_record(manifest_path),
        "artifact": file_record(bmodel_copy, relative_to=artifacts_dir),
        "onnx": file_record(onnx_copy, relative_to=artifacts_dir),
        "evidence": evidence_files,
    }


def confirm(
    job_dir: Path, job: Mapping[str, Any], *,
    project_id: str, expected_attempt: int, actor_id: str,
    data_dir: Path, publish_service_factory: Callable[[], Any],
    business_file_url: Callable[[str, str, str], str] | None = None,
    expected_artifact_sha256: str = "",
) -> dict[str, Any]:
    job_dir = _job_dir(job_dir)
    actor_id = str(actor_id or "").strip()
    project_id = str(project_id or "").strip()
    if not actor_id:
        raise PlatformError("AUTH_REQUIRED", "请先登录平台后再确认转换风险", "", "登录后重试。", 401)
    lock_path = job_dir / ".sophon-risk-confirmation.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(lock_path), timeout=60):
        existing = _load_confirmation(job_dir)
        completed_existing = (
            existing is not None
            and (existing.get("archive") or {}).get("status") == "archived"
            and (existing.get("registration") or {}).get("status") == "registered"
            and str((existing.get("send") or {}).get("status") or "") in {
                "sent", "sending", "unknown", "failed",
            }
        )
        reasons, facts = _verify_full(
            job_dir, job, expected_attempt=int(expected_attempt),
            data_dir=Path(data_dir),
            verify_tpu_archive_integrity=not completed_existing)
        if str(job.get("project_id") or "") != project_id:
            reasons.append("转换任务不属于当前项目")
        expected_artifact = str(expected_artifact_sha256 or "").strip().lower()
        if expected_artifact and facts.get("artifact", {}).get("sha256") != expected_artifact:
            reasons.append("确认请求绑定的 BModel 产物身份与当前任务不一致")
        evidence_digest = _evidence_digest(facts) if facts.get("artifact") else ""
        if existing is not None:
            if (str(existing.get("project_id")) != project_id
                    or str(existing.get("job_id")) != str(job.get("id") or "")
                    or int(existing.get("attempt") or 0) != int(expected_attempt)
                    or str(existing.get("evidence_digest")) != evidence_digest
                    or (existing.get("evidence") or {}).get("artifact", {}).get("sha256")
                    != (facts.get("artifact") or {}).get("sha256")):
                raise PlatformError(
                    "SOPHON_RISK_CONFIRMATION_IDENTITY_CHANGED",
                    "确认回执绑定的同一 attempt 证据或产物身份已变化",
                    str(job.get("id") or ""),
                    "原确认记录保留且不会再次发送；请核对产物身份，不新建转换任务。", 409,
                )
        if reasons:
            raise PlatformError("SOPHON_RISK_CONFIRMATION_INELIGIBLE",
                                "当前转换记录不满足风险确认继续资格",
                                "；".join(reasons[:6]),
                                "请核对原任务、同一 attempt 证据与权限；不会创建转换任务或重跑。", 409)
        algorithm_id = facts["algorithm_id"]
        version_id = facts["version_id"]
        if existing is not None:
            confirmation = existing
        else:
            confirmation_id = hashlib.sha256(
                json.dumps({
                    "project_id": project_id, "algorithm_id": algorithm_id,
                    "version_id": version_id, "job_id": job.get("id"),
                    "attempt": int(expected_attempt), "evidence_digest": evidence_digest,
                    "artifact_sha256": facts["artifact"]["sha256"],
                }, ensure_ascii=False, sort_keys=True).encode("utf-8")
            ).hexdigest()
            confirmation = {
                "schema": CONFIRM_SCHEMA,
                "confirmation_id": confirmation_id,
                "project_id": project_id, "algorithm_id": algorithm_id,
                "version_id": version_id, "job_id": str(job.get("id") or ""),
                "attempt": int(expected_attempt),
                "confirmed_by": actor_id, "confirmed_at": _now(),
                "authorize_single_weight_send": True,
                "evidence_digest": evidence_digest,
                "evidence": {
                    "artifact": facts["artifact"], "onnx": facts["onnx"],
                    "fp16_evidence": facts["fp16_evidence"],
                    "source_sha256": facts["source_sha256"],
                    "labels": facts["labels"], "contract": facts["contract"],
                    "tpu_ir_mapping": facts["tpu_ir_mapping"],
                },
                "risk": {
                    "tpu_ir_mapping": "UNCONFIRMED",
                    "candidate_names": list(facts["tpu_ir_mapping"].get("candidate_names") or []),
                    "not_executed": list(facts.get("not_executed") or []),
                    "differences": list((facts.get("quality_warning") or {}).get("differences") or []),
                    "unfinished_verifications": list(
                        (facts.get("quality_warning") or {}).get("unfinished_verifications") or []),
                },
                "archive": {"status": "pending"},
                "registration": {"status": "pending"},
                "download": {"status": "pending"},
                "send": {"status": "not_started", "target": "新畅联",
                         "request_identity": f"{confirmation_id}:artifact:{facts['artifact']['sha256']}"},
            }
            _safe_write_json(_confirmation_path(job_dir), confirmation)
        # 1) Archive from the same attempt files only.
        if (confirmation.get("archive") or {}).get("status") != "archived":
            try:
                archived = _archive(job_dir, job, facts, confirmation)
                confirmation["archive"] = archived
            except Exception as error:  # noqa: BLE001 - recorded failure, never fake archived
                confirmation["archive"] = {"status": "failed", "error": str(error)[:500]}
            _safe_write_json(_confirmation_path(job_dir), confirmation)
        # 2) Register exactly the archived BModel.
        registration = confirmation.get("registration") or {}
        if (confirmation.get("archive") or {}).get("status") == "archived" \
                and registration.get("status") != "registered":
            try:
                manifest_path = job_dir / "artifacts" / "manifest.json"
                archived_artifact = confirmation["archive"]["artifact"]
                archived_path = str((job_dir / "artifacts" / archived_artifact["name"]).resolve())
                result = register_risk_confirmed_conversion_artifact(
                    Path(data_dir), project_id=project_id, algorithm_id=algorithm_id,
                    version_id=version_id, conversion_job_id=str(job.get("id") or ""),
                    manifest_path=manifest_path,
                    artifact_record={**archived_artifact, "path": archived_path},
                    confirmation_record=confirmation,
                    source_sha256=facts["source_sha256"],
                    params=dict(job.get("params") or {}),
                    finished_at=str(confirmation.get("confirmed_at") or ""),
                )
                if result.get("status") != "registered":
                    raise ValueError(str(result.get("reason") or "风险确认产物登记失败"))
                public_artifact = dict(result.get("artifact") or {})
                public_artifact.pop("source_path", None)
                registration = {"status": "registered", **result, "artifact": public_artifact}
                if business_file_url is not None:
                    url = business_file_url(project_id, "models",
                                            f"artifacts/{result['artifact_id']}/{result['artifact']['file_name']}")
                else:
                    from platform_core.business_files import BusinessFileService
                    url = BusinessFileService.url(project_id, "models",
                                                  f"artifacts/{result['artifact_id']}/{result['artifact']['file_name']}")
                registration["download_url"] = url
                confirmation["registration"] = registration
                confirmation["download"] = {"status": "available", "url": url}
            except Exception as error:  # noqa: BLE001 - registration failures are recorded, never faked
                confirmation["registration"] = {"status": "failed", "error": str(error)[:500]}
                confirmation["download"] = {"status": "unavailable"}
                _safe_write_json(_confirmation_path(job_dir), confirmation)
            is_registered = (confirmation.get("registration") or {}).get("status") == "registered"
        else:
            is_registered = registration.get("status") == "registered"
        _safe_write_json(_confirmation_path(job_dir), confirmation)
        # 3) Single-weight automatic send only after registration succeeded.
        if is_registered:
            send = confirmation.get("send") or {}
            if send.get("status") in {"sending", "unknown"}:
                # Targeted read-only reconciliation of the original request
                # identity. Never starts a new send/add/edit or a new request id.
                try:
                    service = publish_service_factory()
                    reconcile = getattr(service, "reconcile_risk_confirmed_artifact", None)
                    result = reconcile(
                        project_id=project_id, algorithm_id=algorithm_id, version_id=version_id,
                        artifact_id=str((confirmation.get("registration") or {}).get("artifact_id") or ""),
                        confirmation_id=str(confirmation.get("confirmation_id") or ""),
                    ) if callable(reconcile) else None
                    if isinstance(result, Mapping) and str(result.get("status") or "").upper() == "SYNCED":
                        confirmation["send"] = {
                            **send, "status": "sent",
                            "external_weight_id": str(result.get("external_weight_id") or send.get("external_weight_id") or ""),
                            "external_algo_version_id": str(result.get("external_algo_version_id") or send.get("external_algo_version_id") or ""),
                            "target": "新畅联", "error": "", "error_code": "",
                        }
                    else:
                        code = str((result or {}).get("error_code") or "EXTERNAL_WEIGHT_RECONCILIATION_PENDING")
                        error = str((result or {}).get("error") or "原权重尚未在远端唯一确认；保持待核验，不重复发送")[:500]
                        confirmation["send"] = {
                            **send, "status": "unknown", "error_code": code, "error": error,
                            "target": "新畅联",
                            "external_weight_id": str((result or {}).get("external_weight_id") or send.get("external_weight_id") or ""),
                        }
                except Exception as error:  # noqa: BLE001 - unknown stays unknown, no resend
                    code = str(getattr(error, "code", "") or type(error).__name__)
                    confirmation["send"] = {
                        **send, "status": "unknown", "error_code": code,
                        "error": str(getattr(error, "message", "") or error)[:500], "target": "新畅联",
                    }
                _safe_write_json(_confirmation_path(job_dir), confirmation)
            # Only an unattempted send (or a pre-write config block) starts the
            # single send. failed/unknown/sending stay recorded and are never
            # blindly resent; the existing publish owner owns readback recovery.
            elif send.get("status") not in {"sent", "failed"}:
                confirmation["send"] = {**send, "status": "sending"}
                _safe_write_json(_confirmation_path(job_dir), confirmation)
                try:
                    service = publish_service_factory()
                    result = service.send_risk_confirmed_artifact(
                        project_id=project_id, algorithm_id=algorithm_id, version_id=version_id,
                        artifact_id=str((confirmation.get("registration") or {}).get("artifact_id") or ""),
                        confirmation_id=str(confirmation.get("confirmation_id") or ""),
                    )
                    status = "sent" if str(result.get("status") or "").upper() == "SYNCED" else "unknown"
                    confirmation["send"] = {
                        **send, "status": status,
                        "external_weight_id": str(result.get("external_weight_id") or ""),
                        "external_algo_version_id": str(result.get("external_algo_version_id") or ""),
                        "target": "新畅联", "error": "", "error_code": "",
                    }
                except PlatformError as error:
                    code = str(error.code or "")
                    blocked_codes = {
                        "EXTERNAL_SINGLE_WEIGHT_VERSION_UNAVAILABLE", "EXTERNAL_PLATFORM_NOT_ACTIVE",
                        "MODEL_ARTIFACT_STORAGE_NOT_CONFIGURED", "ARTIFACT_STORAGE_SOURCE_NOT_FOUND",
                        "EXTERNAL_PUBLISH_CONFIG_INCOMPLETE", "EXTERNAL_WEIGHT_MAPPING_REQUIRED",
                        "EXTERNAL_WEIGHT_SLOT_OCCUPIED_BY_OTHER_ARTIFACT", "EXTERNAL_WEIGHT_OWNER_CONFLICT",
                        "EXTERNAL_WEIGHT_PLATFORM_REMAP_REVIEW_REQUIRED", "EXTERNAL_WEIGHT_ARTIFACT_IDENTITY_MISMATCH",
                        "EXTERNAL_WEIGHT_CONFIRMATION_MISMATCH", "EXTERNAL_WEIGHT_ARTIFACT_MISSING",
                        "EXTERNAL_WEIGHT_ARTIFACT_CHANGED", "EXTERNAL_WEIGHT_CONTRACT_INCOMPLETE",
                        "MODEL_ARTIFACT_CHIP_REQUIRED",
                    }
                    status = ("unknown" if "UNKNOWN" in code or code == "EXTERNAL_WEIGHT_ABSENCE_UNCONFIRMED"
                              else "blocked" if code in blocked_codes
                              else "failed")
                    confirmation["send"] = {
                        **send, "status": status, "error_code": code,
                        "error": str(error.message or error)[:500],
                        "external_weight_id": str(send.get("external_weight_id") or ""),
                        "target": "新畅联",
                    }
                except Exception as error:  # noqa: BLE001 - real send failure recorded, no rollback of registration
                    confirmation["send"] = {
                        **send, "status": "unknown", "error_code": type(error).__name__,
                        "error": str(error)[:500], "target": "新畅联",
                    }
                _safe_write_json(_confirmation_path(job_dir), confirmation)
        # Bounded status comes only from the confirmation receipt; the original
        # failed job terminal/error/history are never rewritten.
        return project(job_dir, job, full=False, expected_attempt=int(expected_attempt))
