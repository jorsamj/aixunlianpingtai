"""Frozen local Sophon ONNX checkpoints, consumed by a new conversion task."""

import hashlib
import json
import re
import shutil
from pathlib import Path

from platform_core.conversion import file_record, sha256_file


CHECKPOINT = "sophon_onnx_checkpoint.json"
BMODEL_CHECKPOINT = "sophon_candidate.json"
BMODEL_RESUMABLE = frozenset({"SIMULATION_TIMEOUT", "PASSED_SYNTHETIC_SOURCE_COMPARISON",
                              "AWAITING_REAL_IMAGE_VALIDATION"})
METADATA_FILES = ("pt_export_class_names.json", "pt_export_toolchain.json", "pt_detect_export.json")


def checkpoint_identity(job, params, sdk, source_sha):
    return {
        "project_id": job.get("project_id"), "source_id": job.get("source_id"),
        "resource_id": job.get("resource_id"), "source_trace": job.get("source_trace"),
        "source_sha256": source_sha,
        "parameters": {key: value for key, value in params.items()
                       if key not in {"onnx_topology_evidence", "color_adapter_evidence", "sdk_version"}},
        "sdk_version": sdk.get("version"),
        "tools": {role: file_record(Path(path)) for role, path in sdk["tools"].items() if path},
        "python": file_record(Path(sdk["python_path"])),
    }


def freeze_onnx_checkpoint(work, onnx, *, identity, job_id, attempt, params):
    return {"schema": 1, "identity": identity, "job_id": job_id, "attempt": attempt,
            "onnx": file_record(onnx),
            "export_evidence": {key: params[key] for key in ("onnx_topology_evidence", "color_adapter_evidence")
                                if key in params},
            "metadata": [file_record(work / name) for name in METADATA_FILES if (work / name).is_file()]}


def restore_onnx_checkpoint(path, work, *, digest, job_id, attempt, identity):
    if path.name != CHECKPOINT or path.is_symlink() or path.stat().st_size > 262_144:
        raise ValueError("ONNX 续转检查点路径或大小无效")
    raw = path.read_bytes()
    evidence = json.loads(raw)
    if (hashlib.sha256(raw).hexdigest() != digest or evidence.get("schema") != 1
            or evidence.get("job_id") != job_id or evidence.get("attempt") != attempt
            or evidence.get("identity") != identity):
        raise ValueError("ONNX 续转检查点与任务、尝试或转换合同不一致")
    records = [evidence["onnx"], *evidence["metadata"]]
    names = [record["name"] for record in records]
    if (not re.fullmatch(r"[A-Za-z0-9_.-]+\.onnx", names[0], re.I)
            or len(set(names)) != len(names) or any(name not in METADATA_FILES for name in names[1:])):
        raise ValueError("ONNX 续转检查点文件集合无效")
    for record in records:
        old = path.parent / record["name"]
        new = work / record["name"]
        if old.is_symlink() or new.is_symlink() or file_record(old) != record:
            raise ValueError("ONNX 续转来源文件身份已变化")
        shutil.copyfile(old, new)
        if file_record(new) != record:
            raise ValueError("ONNX 续转复制后摘要不一致")
    if sha256_file(path) != digest:
        raise ValueError("ONNX 续转检查点在读取期间发生变化")
    export_evidence = evidence.get("export_evidence") or {}
    if set(export_evidence) - {"onnx_topology_evidence", "color_adapter_evidence"}:
        raise ValueError("ONNX 续转导出证据字段无效")
    return work / names[0], export_evidence


def restore_bmodel_checkpoint(path, work, *, digest, onnx, job_id, attempt, identity):
    from platform_core.deployment.sophon_numeric import POLICY, require_synthetic_sample_set

    raw = path.read_bytes()
    candidate = json.loads(raw)
    if (path.is_symlink() or hashlib.sha256(raw).hexdigest() != digest
            or candidate.get("source_identity", {}).get("job_id") != job_id
            or candidate.get("attempt") != attempt or candidate.get("checkpoint_identity") != identity
            or candidate.get("compiler_numeric_status") not in BMODEL_RESUMABLE
            or candidate.get("tpu_ir_official_status") != "PASSED"
            or candidate.get("onnx") != file_record(onnx)):
        raise ValueError("BMODEL 候选与原转换尝试、验证状态或源模型不一致")

    def copy(record):
        name = record["name"]
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or name in {".", ".."}:
            raise ValueError("候选文件名无效")
        src, dst = path.parent / name, work / name
        if src.is_symlink() or dst.is_symlink() or file_record(src) != record:
            raise ValueError("候选文件已变化")
        if dst.exists():
            if file_record(dst) != record:
                raise ValueError("候选工作目录已有不同文件")
        else:
            shutil.copyfile(src, dst)
        if file_record(dst) != record:
            raise ValueError("候选文件复制后摘要不符")
        return dst

    for key in ("artifact", "mlir", "mlir_weights", "input", "tpu_reference", "top_reference"):
        copy(candidate[key])
    supplemental = None
    if candidate.get("supplemental"):
        supplemental = json.loads(copy(candidate["supplemental"]).read_text(encoding="utf-8"))
        if (supplemental.get("policy") != POLICY or supplemental.get("official_transform_status") != "FAILED"
                or supplemental["identity"]["onnx"] != candidate["onnx"]
                or supplemental["identity"]["mlir"] != candidate["mlir"]
                or supplemental["identity"]["weights"] != candidate["mlir_weights"]):
            raise ValueError("候选 TOP 补充证据身份无效")
        for key in ("report", "sdk_input", "sdk_onnx_reference", "top_output"):
            copy(supplemental["identity"][key])
        for sample in require_synthetic_sample_set(supplemental):
            copy(sample["input"])
            copy(sample["top_output"])
    elif candidate.get("official_transform_status") != "PASSED":
        raise ValueError("缺少 TOP 官方验证证据")
    return candidate, supplemental
