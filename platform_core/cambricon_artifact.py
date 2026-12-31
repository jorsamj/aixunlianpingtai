"""MagicMind artifact naming and format-evidence contract.

The suffix is only a candidate/filter hint. Format acceptance always requires
the Cambricon target, MLU370-S4 chip, bound artifact identity and independent
deserialization evidence. New artifacts use ``.magicmind``; historical
``.mm_model`` and ``.mm`` stay valid for local archive/download compatibility
but are never publishable to ChangLian.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

MAGICMIND_OUTPUT_NAME = "mlu370-s4-fp16.magicmind"
MAGICMIND_SUFFIXES = frozenset({".magicmind", ".mm_model", ".mm"})
MAGICMIND_LEGACY_SUFFIXES = frozenset({".mm_model", ".mm"})
MAGICMIND_PUBLISHABLE_SUFFIX = ".magicmind"
BOARD = "mlu370-s4"
SDK_VERSION = "1.14.2"


def _normalized_chip(value: Any) -> str:
    from .cambricon_runtime import normalize_mlu370_chip
    return normalize_mlu370_chip(value)


def verify_magicmind_artifact(
    artifact: Mapping[str, Any], *, job: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate a candidate MagicMind artifact from metadata/evidence only."""
    reasons: list[str] = []
    metadata = artifact.get("metadata") if isinstance(artifact.get("metadata"), Mapping) else {}
    target = str(artifact.get("target") or (job or {}).get("target") or "").strip().lower()
    if target != "cambricon":
        reasons.append("转换目标不是寒武纪")
    raw_name = str(artifact.get("file_name") or "")
    if not raw_name:
        raw_name = Path(str(artifact.get("source_path") or "")).name
    name = raw_name
    if (not name or Path(name).name != name or name.startswith(".") or "\\" in name
            or "/" in name or len(name) > 200):
        reasons.append("MagicMind 产物文件名无效")
    suffix = Path(name).suffix.lower()
    if suffix not in MAGICMIND_SUFFIXES:
        reasons.append("产物后缀不是 MagicMind 合法候选 (.magicmind/.mm_model/.mm)")
    params = metadata.get("conversion_parameters") if isinstance(metadata.get("conversion_parameters"), Mapping) else {}
    job_params = (job or {}).get("params") if isinstance((job or {}).get("params"), Mapping) else {}
    raw_chips = [
        value for value in (artifact.get("chip_code"), metadata.get("chip_code"),
                            params.get("chip"), job_params.get("chip"), (job or {}).get("chip"))
        if value not in (None, "")
    ]
    chips = {_normalized_chip(value) for value in raw_chips}
    if raw_chips and ("" in chips or len(chips) != 1):
        reasons.append("MagicMind 芯片身份不是 MLU370 系列或存在冲突")
    elif not raw_chips and suffix == MAGICMIND_PUBLISHABLE_SUFFIX:
        reasons.append("MagicMind 芯片身份不是 MLU370 系列或未提供")
    evidence_candidates = [
        metadata.get("execution_evidence"),
        metadata.get("magicmind_job_evidence"),
        (job or {}).get("execution_evidence"),
    ]
    evidence = next((item for item in evidence_candidates
                     if isinstance(item, Mapping) and isinstance(item.get("magicmind"), Mapping)), {})
    magicmind = evidence.get("magicmind") if isinstance(evidence, Mapping) else None
    if not isinstance(magicmind, Mapping):
        reasons.append("缺少 MagicMind 独立反序列化证据")
    else:
        if magicmind.get("deserialized") is not True:
            reasons.append("MagicMind 独立反序列化未通过")
        version = str(magicmind.get("version") or metadata.get("sdk_version") or "").strip()
        if suffix == MAGICMIND_PUBLISHABLE_SUFFIX:
            if version != SDK_VERSION:
                reasons.append("MagicMind 反序列化证据 SDK 版本不是 1.14.2")
        elif version and version != SDK_VERSION:
            reasons.append("MagicMind 反序列化证据 SDK 版本不是 1.14.2")
        digest = str(artifact.get("sha256") or "").strip().lower()
        evidence_sha = str(magicmind.get("artifact_sha256") or "").strip().lower()
        if not digest or not evidence_sha or evidence_sha != digest:
            reasons.append("MagicMind 反序列化证据未绑定当前产物 SHA256")
        size = artifact.get("size_bytes")
        evidence_size = magicmind.get("artifact_size_bytes")
        if (type(size) is int and size > 0 and type(evidence_size) is int
                and evidence_size != size):
            reasons.append("MagicMind 反序列化证据产物大小与当前文件不一致")
        evidence_name = str(magicmind.get("artifact_file_name") or "").strip()
        if suffix == MAGICMIND_PUBLISHABLE_SUFFIX:
            if evidence_name != name:
                reasons.append("MagicMind 反序列化证据未绑定当前 .magicmind 实际文件名")
        elif evidence_name and evidence_name != name:
            reasons.append("MagicMind 反序列化证据文件名与历史产物不一致")
    return {
        "valid": not reasons,
        "reasons": reasons,
        "suffix": suffix,
        "file_name": name,
        "legacy": suffix in MAGICMIND_LEGACY_SUFFIXES,
        "format": "magicmind" if suffix in MAGICMIND_SUFFIXES else "",
        "chip": next(iter(chips)) if len(chips) == 1 and "" not in chips else "",
    }


def magicmind_publish_block(artifact: Mapping[str, Any], *, job: Mapping[str, Any] | None = None) -> tuple[str, str] | None:
    """Return a server-side publish refusal code/detail, or None if admitted."""
    verdict = verify_magicmind_artifact(artifact, job=job)
    if not verdict["valid"]:
        return ("CAMBRICON_MAGICMIND_FORMAT_UNVERIFIED", "；".join(verdict["reasons"])[:500])
    if verdict["suffix"] != MAGICMIND_PUBLISHABLE_SUFFIX:
        return ("CAMBRICON_LEGACY_FORMAT_NOT_PUBLISHABLE",
                "历史 .mm_model/.mm 仅保留平台内兼容与下载，禁止外发新畅联")
    return None
