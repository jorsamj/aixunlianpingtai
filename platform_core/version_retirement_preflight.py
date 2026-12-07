"""Read-only retirement preflight for one algorithm version (D1).

Contract in force:
* A rollback may only target the **authoritative previous surviving version**
  (V5 -> V4). Cross-version rollback is refused; an unusable previous version
  blocks instead of being skipped.
* The authoritative order comes from declared business version numbers only.
  Display order, names, timestamps and inferred pointers never decide it.
* The persisted ``current_version_id`` is the only CAS identity; an inferred
  pointer is reported for diagnosis and explicitly marked as non-evidence.
* No writes of any kind: no rows, files, tombstones, leases, provider or OSS
  calls. ``execution_enabled`` is always False and the HTTP 409 protection stays.

Evidence that cannot be obtained is reported as UNKNOWN/BLOCKED. An empty list is
never used to claim "there is no reference".
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from .algorithms import is_trainable_version, resolve_current_version_id
from .pt_model_inspection import verify_checkpoint_bytes
from .version_retirement_asset_evidence import (
    EXCLUSIVE,
    SHARED,
    UNKNOWN,
    ObjectEvidence,
    ProductionBlockedReference,
    ReferenceIndexEvidence,
    classify_object,
)
from .version_retirement_store import _delivery_effect_log, _parse_ts

EXECUTION_DISABLED = False
HTTP_409_PROTECTION_ACTIVE = True

_VERSION_NUMBER = re.compile(r"^\d+(?:\.\d+)*$")
_LOCAL_MODEL_SUFFIXES = {".pt", ".pth"}


class _IssuedRetirementPreflight(dict):
    """In-process evidence issued after the server adapters finish collecting facts."""

    def __init__(self, result):
        super().__init__(result)
        self._server_snapshot = self._encode(result)

    @staticmethod
    def _encode(value):
        return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def issued_preflight_snapshot(value: Mapping[str, Any]) -> dict[str, Any] | None:
    """Reject both unissued JSON and mutations of issued data, including nested facts."""
    if not isinstance(value, _IssuedRetirementPreflight):
        return None
    if value._server_snapshot != _IssuedRetirementPreflight._encode(value):
        return None
    return json.loads(value._server_snapshot)


def preflight_digest(value: Mapping[str, Any]) -> str:
    """Stable digest of one preflight, so a confirmation can name what it confirms.

    The digest is computed over the canonical encoding, which is also the encoding
    an issued preflight compares itself against.
    """
    import hashlib

    return hashlib.sha256(
        _IssuedRetirementPreflight._encode(dict(value)).encode("utf-8")
    ).hexdigest()


@dataclass(frozen=True)
class PartialReferences:
    """Positive observations from a source that cannot prove completeness."""

    references: Sequence[Mapping[str, Any]]
    reason: str


def weight_download_references(reservations, *, version_id: str, weight_ids: Sequence[str], now: str):
    """Project only durable download authorizations without disclosing request identity."""
    keys = {f"{version_id}:{weight_id}" for weight_id in weight_ids if weight_id}
    if not keys:
        return []
    instant = _parse_ts(now, field="clock")
    counts = {"WEIGHT_DOWNLOAD_AUTHORIZED": 0, "WEIGHT_DOWNLOAD_UNRESOLVED": 0}
    for reservation in reservations:
        steps = reservation.get("steps") or reservation.get("steps_json") or ()
        if (reservation["state"] == "RELEASED" or reservation["writer"] != "external_weight"
                or reservation["kind"] != "external_weight_download" or f"version:{version_id}" not in steps):
            continue
        for effect in _delivery_effect_log(reservation).values():
            if (effect["kind"] != "weight_cache_download" or effect["state"] != "AUTHORIZED"
                    or effect["natural_key"] not in keys):
                continue
            live = (reservation["state"] == "ACTIVE"
                    and _parse_ts(reservation["expires_at"], field="expires_at") > instant)
            counts["WEIGHT_DOWNLOAD_AUTHORIZED" if live else "WEIGHT_DOWNLOAD_UNRESOLVED"] += 1
    return [{"kind": kind, "count": count} for kind, count in counts.items() if count]


@dataclass(frozen=True)
class PreflightDependencies:
    """Collaborators, resolved at use time so tests inject isolated stores.

    Optional callables that are not provided yield UNKNOWN evidence instead of a
    silent "nothing found": missing evidence must never authorize deletion.
    """

    read_algorithm: Callable[[str, str], Mapping[str, Any] | None]
    list_artifacts: Callable[[str, str, str], Sequence[Mapping[str, Any]]]
    active_references: Callable[[Mapping[str, Any], Mapping[str, Any]], Sequence[Mapping[str, Any]]]
    read_publication: Callable[[str, str, str], Mapping[str, Any] | None]
    now: Callable[[], str]
    list_object_references: Callable[[Mapping[str, Any]], Sequence[Mapping[str, Any]] | PartialReferences] | None = None
    list_frozen_task_references: Callable[[str, Mapping[str, Any]], Sequence[Mapping[str, Any]] | PartialReferences] | None = None
    list_incomplete_retirements: Callable[[str, str], Sequence[Mapping[str, Any]]] | None = None
    list_cache_references: Callable[[str, Mapping[str, Any]], Sequence[Mapping[str, Any]] | PartialReferences] | None = None
    list_deployment_references: Callable[[str, Mapping[str, Any]], Sequence[Mapping[str, Any]]] | None = None
    file_exists: Callable[[str], bool] | None = None
    read_algorithm_revision: Callable[[str, str], int | None] | None = None
    read_reservation_watermark: Callable[[str, str], Mapping[str, int]] | None = None
    isolated_cleanup_inventory: Callable[[str, str, str], Mapping[str, Any]] | None = None


def _blocker(code: str, message: str, detail: str = "") -> dict[str, str]:
    return {"code": code, "message": message, "detail": detail}


def _brief(version: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if version is None:
        return None
    return {
        "version_id": str(version.get("id") or ""),
        "version_no": str(version.get("version_no") or version.get("external_version_no") or ""),
        "source_type": str(version.get("source_type") or ""),
        "model_origin": str(version.get("model_origin") or ""),
        "training_status": str(version.get("training_status") or ""),
        "pretrained_ready": version.get("pretrained_ready") is True,
        "external_version_id": str(version.get("external_version_id") or ""),
    }


def _business_version_no(version: Mapping[str, Any]) -> str:
    """The declared business number only.

    A catalog projection may add ``version_no_source="index"``: that is a display
    position, not a business version, and must never fill a missing number.
    """
    if str(version.get("version_no_source") or "") == "index":
        return ""
    return str(version.get("version_no") or version.get("external_version_no") or "").strip()


def _business_number_ambiguity(version: Mapping[str, Any]) -> str:
    """Local and external numbers that cannot be related are ambiguous."""
    if str(version.get("version_no_source") or "") == "index":
        return ""
    local = str(version.get("version_no") or "").strip()
    external = str(version.get("external_version_no") or "").strip()
    if local and external and local != external:
        return f"{local}!={external}"
    return ""


def _normalize_key(parts: tuple[int, ...]) -> tuple[int, ...]:
    """Trailing zero segments carry no new business meaning (4.0 == 4.0.0)."""
    values = list(parts)
    while len(values) > 1 and values[-1] == 0:
        values.pop()
    return tuple(values)


def _business_key(version: Mapping[str, Any]) -> tuple[str, tuple[int, ...] | None, str]:
    raw = _business_version_no(version)
    if not raw:
        return "missing", None, "VERSION_NUMBER_MISSING"
    if not _VERSION_NUMBER.match(raw):
        return "unparseable", None, "VERSION_NUMBER_UNPARSEABLE"
    return "ok", _normalize_key(tuple(int(part) for part in raw.split("."))), ""


def _authoritative_order(
    versions: Sequence[Mapping[str, Any]],
) -> tuple[list[Mapping[str, Any]], list[dict[str, str]]]:
    """Descending order by declared business number; ambiguity fails closed."""
    blockers: list[dict[str, str]] = []
    parsed: list[tuple[tuple[int, ...], Mapping[str, Any], str]] = []
    seen: dict[tuple[int, ...], list[str]] = {}
    unparseable: list[str] = []
    ambiguous: list[str] = []
    for version in versions:
        clash = _business_number_ambiguity(version)
        if clash:
            ambiguous.append(f"{version.get('id') or ''}:{clash}")
        status, key, code = _business_key(version)
        if status != "ok" or key is None:
            unparseable.append(f"{version.get('id') or ''}:{code}")
            continue
        seen.setdefault(key, []).append(str(version.get("id") or ""))
        parsed.append((key, version, _business_version_no(version)))
    duplicates: list[str] = []
    for key, ids in seen.items():
        if len(ids) > 1:
            duplicates.append(f"{'.'.join(map(str, key))}:{','.join(ids)}")
    if unparseable:
        blockers.append(_blocker(
            "VERSION_NUMBER_INVALID", "存在缺失或无法解析的业务版本号", ",".join(unparseable[:10]),
        ))
    if ambiguous:
        blockers.append(_blocker(
            "VERSION_NUMBER_AMBIGUOUS", "本地与外部业务版本号无法关联", ",".join(ambiguous[:10]),
        ))
    if duplicates:
        blockers.append(_blocker(
            "VERSION_NUMBER_DUPLICATE", "业务版本号重复，权威顺序不唯一", ",".join(duplicates[:10]),
        ))
    ordered = [item[1] for item in sorted(parsed, key=lambda item: item[0], reverse=True)]
    return ordered, blockers


def external_pretrained_qualification(
    version: Mapping[str, Any], *, file_exists: Callable[[str], bool] = os.path.isfile,
    verify_digest: bool = False,
) -> tuple[bool, str]:
    """Shared authoritative qualification for an imported 新畅联 PT.

    A ready flag, a file and a recorded size are not security evidence. The
    persisted security status and eligibility must explicitly prove that the
    checkpoint passed the platform's PT inspection; conversion and rollback use
    this same owner so neither can accept a partially populated legacy row.
    """
    if str(version.get("pretrained_security_status") or "").upper() != "VERIFIED":
        return False, "EXTERNAL_PT_SECURITY_UNVERIFIED"
    if version.get("pretrained_eligible") is not True:
        return False, "EXTERNAL_PT_NOT_ELIGIBLE"
    source_weight = str(version.get("pretrained_source_weight_id") or "").strip()
    external_weight = str(version.get("external_weight_id") or "").strip()
    if source_weight and external_weight and source_weight != external_weight:
        return False, "EXTERNAL_PT_SOURCE_CONFLICT"
    if version.get("pretrained_ready") is not True:
        return False, "EXTERNAL_PT_NOT_READY"
    sha = str(version.get("pretrained_sha256") or "").strip().lower()
    if len(sha) != 64 or any(ch not in "0123456789abcdef" for ch in sha):
        return False, "EXTERNAL_PT_EVIDENCE_INCOMPLETE"
    try:
        size = int(version.get("pretrained_size_bytes") or 0)
    except (TypeError, ValueError):
        return False, "EXTERNAL_PT_EVIDENCE_INCOMPLETE"
    if size <= 0:
        return False, "EXTERNAL_PT_EVIDENCE_INCOMPLETE"
    path = str(
        version.get("pretrained_model_path")
        or version.get("stored_path")
        or version.get("pretrained_path")
        or ""
    ).strip()
    if not path or not file_exists(path):
        return False, "EXTERNAL_PT_FILE_MISSING"
    try:
        actual_size = Path(path).stat().st_size
    except OSError:
        return False, "EXTERNAL_PT_FILE_MISSING"
    if actual_size != size:
        return False, "EXTERNAL_PT_SIZE_MISMATCH"
    if verify_digest:
        verdict = verify_checkpoint_bytes(
            path, expected_sha256=sha, expected_size_bytes=size,
        )
        if not verdict.get("ok"):
            return False, "EXTERNAL_PT_DIGEST_MISMATCH"
    return True, ""


def _model_available(
    version: Mapping[str, Any], *, file_exists: Callable[[str], bool] = os.path.isfile,
) -> tuple[bool, str]:
    """Rollback target must really be usable, not merely marked trainable."""
    external = (
        str(version.get("model_origin") or "") == "external_import"
        or str(version.get("source_type") or "").upper() in {"EXTERNAL_IMPORT", "EXTERNAL"}
    )
    if external:
        # Same authoritative evidence contract as conversion and PT training.
        return external_pretrained_qualification(
            version, file_exists=file_exists, verify_digest=True,
        )
    if not is_trainable_version(version, str(version.get("framework") or "ultralytics")):
        return False, "VERSION_NOT_TRAINABLE"
    path = str(version.get("stored_path") or "")
    if not path or not file_exists(path):
        return False, "LOCAL_MODEL_FILE_MISSING"
    local = Path(path)
    if local.suffix.lower() not in _LOCAL_MODEL_SUFFIXES:
        return False, "LOCAL_MODEL_FORMAT_UNSUPPORTED"
    if local.stat().st_size <= 0:
        return False, "LOCAL_MODEL_EMPTY"
    return True, ""


def _object_evidence(
    artifact: Mapping[str, Any],
    evidence: ReferenceIndexEvidence | None,
    *,
    failed_reason: str = "",
) -> dict[str, Any]:
    classified: ObjectEvidence = classify_object(artifact, evidence, failed_reason=failed_reason)
    return {
        **classified.location,
        "state": classified.state,
        "reason": classified.reason,
        "proof_basis": classified.proof_basis,
        "generation": classified.generation,
        "tooltip": classified.reason or classified.proof_basis,
        **({"references": [dict(row) for row in classified.references]} if classified.references else {}),
    }


def retirement_preflight(
    *,
    project_id: str,
    algorithm_id: str,
    action: str,
    expected_current_version_id: str = "",
    target_version_id: str = "",
    retirement_version_id: str = "",
    mode: str = "confirmed",
    dependencies: PreflightDependencies,
) -> dict[str, Any]:
    """Return the read-only retirement plan, blockers and evidence."""
    action = str(action or "").strip().lower()
    mode = str(mode or "confirmed").strip().lower()
    if action not in {"rollback", "delete_version"}:
        raise ValueError("action must be rollback or delete_version")
    if mode not in {"confirmed", "discovery"}:
        raise ValueError("mode must be confirmed or discovery")

    blockers: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    read_revision = dependencies.read_algorithm_revision if mode == "confirmed" else None
    read_watermark = dependencies.read_reservation_watermark if mode == "confirmed" else None
    scope = (str(project_id), str(algorithm_id))
    revision = read_revision(*scope) if read_revision is not None else None
    watermark = dict(read_watermark(*scope)) if read_watermark is not None else None
    algorithm = dependencies.read_algorithm(str(project_id), str(algorithm_id))
    if not isinstance(algorithm, Mapping):
        return {
            "ok": False, "mode": mode, "execution_enabled": EXECUTION_DISABLED,
            "http_409_protection": HTTP_409_PROTECTION_ACTIVE,
            "blockers": [_blocker("ALGORITHM_NOT_FOUND", "算法不存在", str(algorithm_id))],
            "warnings": [], "evidence_complete": False, "checked_at": dependencies.now(),
        }
    if str(algorithm.get("id") or "") != str(algorithm_id):
        blockers.append(_blocker(
            "ALGORITHM_ID_MISMATCH", "返回的算法身份与请求不一致", str(algorithm.get("id") or ""),
        ))

    versions = [dict(row) for row in algorithm.get("versions") or [] if isinstance(row, Mapping)]
    ids = [str(row.get("id") or "").strip() for row in versions]
    if any(not value for value in ids):
        blockers.append(_blocker("VERSION_RECORD_INVALID", "存在缺少 ID 的版本记录", ""))
    if len(set(ids)) != len(ids):
        blockers.append(_blocker("VERSION_RECORD_DUPLICATE", "版本 ID 重复", ""))
    by_id = {str(row.get("id") or ""): row for row in versions}

    for label, value in (
        ("project_id", project_id), ("algorithm_id", algorithm_id),
        ("expected_current_version_id", expected_current_version_id),
        ("target_version_id", target_version_id),
        ("retirement_version_id", retirement_version_id),
    ):
        if not isinstance(value, str):
            blockers.append(_blocker(
                "REQUEST_IDENTITY_INVALID", "请求身份必须是字符串", f"{label}:{type(value).__name__}",
            ))
    persisted_current = str(algorithm.get("current_version_id") or "").strip()
    try:
        inferred_current = str(resolve_current_version_id(algorithm) or "").strip()
    except Exception:
        inferred_current = ""
    if persisted_current != inferred_current:
        warnings.append({
            "code": "PERSISTED_CURRENT_DIFFERS_FROM_INFERRED",
            "message": "持久化指针与只读推断不一致；推断值不参与 CAS",
            "detail": f"persisted={persisted_current or '<none>'}; inferred={inferred_current or '<none>'}",
        })

    ordered, order_blockers = _authoritative_order(versions)
    blockers.extend(order_blockers)

    confirmed = mode == "confirmed"
    requested_target = str(target_version_id or "").strip()
    requested_retirement = str(retirement_version_id or "").strip()
    if confirmed:
        if not str(expected_current_version_id or "").strip():
            blockers.append(_blocker(
                "REQUEST_IDENTITY_INCOMPLETE", "已确认预检必须提供 expected_current_version_id", "",
            ))
        if action == "rollback" and not requested_target:
            blockers.append(_blocker(
                "REQUEST_IDENTITY_INCOMPLETE", "已确认回退必须提供 target_version_id", "",
            ))
        if action == "delete_version" and not requested_retirement:
            blockers.append(_blocker(
                "REQUEST_IDENTITY_INCOMPLETE", "直接删除必须明确 retirement_version_id", "",
            ))
    if expected_current_version_id and expected_current_version_id != persisted_current:
        blockers.append(_blocker(
            "EXPECTED_CURRENT_MISMATCH", "请求的当前版本与数据库持久化指针不一致",
            f"expected={expected_current_version_id or '<empty>'}; persisted={persisted_current or '<empty>'}",
        ))
    if not persisted_current:
        blockers.append(_blocker(
            "PERSISTED_CURRENT_MISSING", "算法没有持久化的当前版本指针",
            "只读预检不得用推断指针授权退役",
        ))
    elif persisted_current not in by_id:
        blockers.append(_blocker(
            "PERSISTED_CURRENT_INVALID", "当前版本指针指向不存在的版本", persisted_current,
        ))

    current_row = by_id.get(persisted_current)
    previous_row: Mapping[str, Any] | None = None
    previous_available = False
    if action == "rollback" and persisted_current in by_id:
        position = next(
            (index for index, row in enumerate(ordered) if str(row.get("id") or "") == persisted_current),
            None,
        )
        if position is not None and position + 1 < len(ordered):
            previous_row = ordered[position + 1]

    retirement_row: Mapping[str, Any] | None = None
    if action == "rollback":
        retirement_row = current_row
        if previous_row is None:
            blockers.append(_blocker(
                "NO_PREVIOUS_VERSION", "没有可回退的上一相邻存续版本", persisted_current,
            ))
        else:
            previous_id = str(previous_row.get("id") or "")
            if requested_target and requested_target != previous_id:
                blockers.append(_blocker(
                    "CROSS_VERSION_ROLLBACK_FORBIDDEN", "只允许回退到上一相邻存续版本",
                    f"requested={requested_target}; allowed={previous_id}",
                ))
            available, reason = _model_available(
                previous_row,
                file_exists=dependencies.file_exists or os.path.isfile,
            )
            previous_available = available
            if not available:
                blockers.append(_blocker(
                    "PREVIOUS_VERSION_UNAVAILABLE", "上一相邻存续版本不可用，不得跳过它回退",
                    reason,
                ))
    elif confirmed and requested_retirement:
        if requested_retirement == persisted_current:
            blockers.append(_blocker(
                "CURRENT_VERSION_DELETE_FORBIDDEN", "不能直接删除当前版本",
                "请先回退到上一相邻存续版本",
            ))
        retirement_row = by_id.get(requested_retirement)
        if retirement_row is None:
            blockers.append(_blocker(
                "RETIREMENT_VERSION_NOT_FOUND", "被退役版本不存在", requested_retirement,
            ))
    elif requested_retirement:
        retirement_row = by_id.get(requested_retirement)

    artifacts: list[Mapping[str, Any]] = []
    references: list[Mapping[str, Any]] = []
    publication: Mapping[str, Any] | None = None
    evidence_complete = True
    production_blocked: list[ProductionBlockedReference] = []
    retired_id = str((retirement_row or {}).get("id") or "")

    def probe(fn, code: str, what: str):
        nonlocal evidence_complete
        if fn is None:
            # No adapter is not "no references": the evidence was never obtained.
            evidence_complete = False
            blockers.append(_blocker(code, f"{what}（未提供证据适配器）", ""))
            return None
        try:
            result = fn()
            if isinstance(result, PartialReferences):
                evidence_complete = False
                blockers.append(_blocker(code, what, result.reason))
                return list(result.references)
            if isinstance(result, ProductionBlockedReference):
                # An external reference class with no reliable contract: the
                # platform must not claim the object is unreferenced.
                evidence_complete = False
                production_blocked.append(result)
                blockers.append(_blocker(result.code, f"{what}（外部权威不可核实）", result.reason))
                return None
            rows = list(result)
            live = [row for row in rows if not isinstance(row, ProductionBlockedReference)]
            for blocked in (row for row in rows if isinstance(row, ProductionBlockedReference)):
                evidence_complete = False
                production_blocked.append(blocked)
                blockers.append(_blocker(blocked.code, f"{what}（外部权威不可核实）", blocked.reason))
            return live
        except Exception as error:  # noqa: BLE001 - any failure is missing evidence
            evidence_complete = False
            blockers.append(_blocker(code, what, str(error)[:200]))
            return None

    frozen = None
    if retirement_row is not None:
        try:
            artifacts = list(dependencies.list_artifacts(str(project_id), str(algorithm_id), retired_id))
        except Exception as error:
            evidence_complete = False
            blockers.append(_blocker("ASSET_EVIDENCE_UNAVAILABLE", "资产证据查询失败", str(error)[:200]))
        try:
            references = list(dependencies.active_references(algorithm, retirement_row))
        except Exception as error:
            evidence_complete = False
            blockers.append(_blocker("REFERENCE_EVIDENCE_UNAVAILABLE", "引用证据查询失败", str(error)[:200]))
        unknown_references = [item for item in references if item.get("kind") == "REFERENCE_IDENTITY_UNKNOWN"]
        if unknown_references:
            evidence_complete = False
            blockers.append(_blocker("REFERENCE_IDENTITY_UNKNOWN", "部分活动引用身份无法核对",
                                     ",".join(str(item.get("id") or "") for item in unknown_references[:5])))
        confirmed_references = [item for item in references if item.get("kind") != "REFERENCE_IDENTITY_UNKNOWN"]
        if confirmed_references:
            blockers.append(_blocker(
                "VERSION_IN_USE", "版本仍被活动业务引用",
                ",".join(str(item.get("reason") or item.get("id") or "") for item in confirmed_references[:5]),
            ))
        try:
            publication = dependencies.read_publication(str(project_id), str(algorithm_id), retired_id)
        except Exception as error:
            evidence_complete = False
            blockers.append(_blocker("PUBLICATION_EVIDENCE_UNAVAILABLE", "发布映射查询失败", str(error)[:200]))
        frozen = probe(
            (lambda: dependencies.list_frozen_task_references(str(project_id), retirement_row))
            if dependencies.list_frozen_task_references else None,
            "FROZEN_REFERENCE_UNAVAILABLE", "冻结任务引用查询失败",
        )
        if frozen:
            blockers.append(_blocker("VERSION_FROZEN_BY_TASK", "版本被冻结任务引用",
                                     ",".join(str(item.get("id") or "") for item in frozen[:5])))
        incomplete = probe(
            (lambda: dependencies.list_incomplete_retirements(str(project_id), str(algorithm_id)))
            if dependencies.list_incomplete_retirements else None,
            "RETIREMENT_OPERATION_PROBE_UNAVAILABLE", "未完成退役操作查询失败",
        )
        if incomplete:
            blockers.append(_blocker("RETIREMENT_ALREADY_IN_PROGRESS", "存在未完成的退役操作",
                                     ",".join(str(item.get("operation_id") or "") for item in incomplete[:5])))
        deployment = probe(
            (lambda: dependencies.list_deployment_references(str(project_id), retirement_row))
            if dependencies.list_deployment_references else None,
            "DEPLOYMENT_REFERENCE_UNAVAILABLE", "部署引用查询失败",
        )
        if deployment:
            blockers.append(_blocker("VERSION_DEPLOYED", "版本仍被线上部署引用",
                                     ",".join(str(item.get("id") or "") for item in deployment[:5])))

    provider_text = " ".join([
        str(algorithm.get("source_type") or ""),
        str((retirement_row or {}).get("source_type") or ""),
        str((retirement_row or {}).get("model_origin") or ""),
    ]).upper()
    publication_external = str((publication or {}).get("external_algo_version_id") or "").strip()
    version_external = str((retirement_row or {}).get("external_version_id") or "").strip()
    external_retirement = bool(publication_external or version_external or "EXTERNAL" in provider_text)
    external_state = "NOT_APPLICABLE"
    external_source = ""
    if external_retirement:
        if publication_external and version_external and publication_external != version_external:
            external_state = "CONFLICT"
            evidence_complete = False
            blockers.append(_blocker(
                "REMOTE_IDENTITY_CONFLICT", "发布映射与版本记录的新畅联版本 ID 不一致",
                f"publication={publication_external}; version={version_external}",
            ))
        elif publication_external:
            external_state = "CONFIRMED"
            external_source = "publication"
        elif version_external:
            # An imported historical version may never have a local publication
            # row; its own identity record is the trusted source in that case.
            external_state = "CONFIRMED"
            external_source = "import_record"
        else:
            external_state = "MISSING"
            evidence_complete = False
            blockers.append(_blocker(
                "REMOTE_IDENTITY_MISSING", "外部版本缺少可证明的新畅联版本映射",
                "publication 与导入版本记录都没有外部版本 ID",
            ))
        published_provider = str((publication or {}).get("provider") or "").strip().upper()
        algorithm_provider = str(algorithm.get("provider_type") or "").strip().upper()
        if published_provider and algorithm_provider and published_provider != algorithm_provider:
            external_state = "CONFLICT"
            blockers.append(_blocker(
                "REMOTE_PROVIDER_CONFLICT", "发布映射的 provider 与算法不一致",
                f"{published_provider}!={algorithm_provider}",
            ))
        published_fingerprint = str((publication or {}).get("connection_fingerprint") or "").strip()
        algorithm_fingerprint = str(algorithm.get("connection_fingerprint") or "").strip()
        if published_fingerprint and algorithm_fingerprint and published_fingerprint != algorithm_fingerprint:
            external_state = "CONFLICT"
            blockers.append(_blocker(
                "REMOTE_CONNECTION_CONFLICT", "发布映射的连接身份与算法不一致", published_fingerprint,
            ))
        published_analysis = str((publication or {}).get("external_analysis_id") or "").strip()
        version_analysis = str((retirement_row or {}).get("external_analysis_id") or "").strip()
        if published_analysis and version_analysis and published_analysis != version_analysis:
            external_state = "CONFLICT"
            blockers.append(_blocker(
                "REMOTE_ANALYSIS_CONFLICT", "发布映射的 analysis 与版本记录不一致",
                f"{published_analysis}!={version_analysis}",
            ))
        published_product = str((publication or {}).get("external_product_id") or "").strip()
        algorithm_product = str(algorithm.get("external_product_id") or "").strip()
        if publication and published_product and algorithm_product and published_product != algorithm_product:
            external_state = "CONFLICT"
            blockers.append(_blocker(
                "REMOTE_PRODUCT_CONFLICT", "发布映射的 product 与算法不一致", published_product,
            ))
        weight_ids: list[str] = []
        weights_status = str((retirement_row or {}).get("external_weights_status") or "").strip().upper()
        weights_list = list((retirement_row or {}).get("external_weights") or [])
        if weights_status in {"UNKNOWN", "INCOMPLETE"} or (retirement_row or {}).get("external_weights_complete") is False:
            evidence_complete = False
            blockers.append(_blocker(
                "REMOTE_WEIGHTS_INCOMPLETE", "无法证明该外部版本的完整 Weight 清单",
                weights_status or "external_weights_complete=False",
            ))
        elif not weights_list:
            evidence_complete = False
            blockers.append(_blocker(
                "REMOTE_WEIGHTS_MISSING", "外部版本没有任何已证明的 Weight 记录", "",
            ))
        for weight in weights_list:
            if not isinstance(weight, Mapping):
                evidence_complete = False
                blockers.append(_blocker("REMOTE_WEIGHTS_INCOMPLETE", "Weight 记录结构异常", ""))
                continue
            weight_id = str(weight.get("weight_id") or "").strip()
            owner = str(weight.get("external_version_id") or weight.get("algo_version_id") or "").strip()
            if not weight_id:
                evidence_complete = False
                blockers.append(_blocker("REMOTE_WEIGHTS_INCOMPLETE", "Weight 记录缺少 ID", ""))
                continue
            if not owner:
                evidence_complete = False
                blockers.append(_blocker(
                    "REMOTE_WEIGHT_OWNERSHIP_UNPROVEN", "Weight 归属为空，不能视为已证明", weight_id,
                ))
                continue
            if version_external and owner != version_external:
                blockers.append(_blocker(
                    "REMOTE_WEIGHT_OWNERSHIP_CONFLICT", "Weight 不属于该外部版本",
                    f"{weight_id} -> {owner}",
                ))
                external_state = "CONFLICT"
                continue
            weight_ids.append(weight_id)
    else:
        weight_ids = []

    object_evidence: list[dict[str, Any]] = []
    shared_objects: list[dict[str, Any]] = []
    exclusive_objects: list[dict[str, Any]] = []
    unknown_objects: list[dict[str, Any]] = []
    for artifact in artifacts:
        facts: Any = None
        failed_reason = ""
        observed_candidates = None
        if dependencies.list_object_references is not None:
            try:
                facts = dependencies.list_object_references(artifact)
            except Exception:
                facts = None
                failed_reason = "REFERENCE_EVIDENCE_UNAVAILABLE"
        if isinstance(facts, PartialReferences):
            # Positive observations without completeness: keep them as a hint,
            # never as an authorisation.
            observed_candidates = dict(facts.references[0]) if facts.references else {}
            failed_reason = facts.reason or "REFERENCE_INDEX_INCOMPLETE"
            facts = None
        if isinstance(facts, ProductionBlockedReference):
            failed_reason = facts.reason
            facts = None
        if facts is not None and not isinstance(facts, ReferenceIndexEvidence):
            # A plain sequence means "this adapter enumerated its whole scope".
            facts = ReferenceIndexEvidence(rows=list(facts), complete=True, scope="injected_adapter")
        classification = _object_evidence(artifact, facts, failed_reason=failed_reason)
        if isinstance(facts, ReferenceIndexEvidence) and facts.diagnostics:
            for field, value in facts.diagnostics.items():
                classification.setdefault(field, value)
        if observed_candidates is not None:
            classification["catalog_candidates"] = observed_candidates.get("candidate_count", 0)
            for field in ("legacy_publication_candidates", "aliased_catalog_candidates", "aliased_publication_candidates"):
                if field in observed_candidates:
                    classification[field] = observed_candidates[field]
        object_evidence.append({**classification, "artifact_id": str(artifact.get("artifact_id") or "")})
        if classification["state"] == SHARED:
            shared_objects.append(classification)
        elif classification["state"] == EXCLUSIVE:
            exclusive_objects.append(classification)
        else:
            unknown_objects.append(classification)
    if unknown_objects:
        evidence_complete = False
        blockers.append(_blocker(
            "OBJECT_REFERENCE_UNKNOWN", "存在无法证明引用关系的对象，禁止计入可清理资产",
            ",".join(item.get("object_key") or item.get("reason") or "" for item in unknown_objects[:5]),
        ))
    if any(not (row.get("storage_source_id") and row.get("object_key")) for row in artifacts):
        evidence_complete = False
        blockers.append(_blocker(
            "ARTIFACT_OWNERSHIP_UNPROVEN", "存在无法证明归属的资产记录", "",
        ))

    blockers_before_cache = len(blockers)
    cache_references = probe(
        (lambda: dependencies.list_cache_references(str(project_id), retirement_row))
        if dependencies.list_cache_references else None,
        "CACHE_EVIDENCE_UNAVAILABLE", "下载缓存引用查询失败",
    ) if retirement_row is not None else None
    cache_complete = len(blockers) == blockers_before_cache and cache_references is not None

    cleanup = None
    if retired_id and dependencies.isolated_cleanup_inventory is not None:
        from .version_retirement_cleanup import cleanup_inventory, verify_catalog_assets

        try:
            cleanup = cleanup_inventory(dependencies.isolated_cleanup_inventory(str(project_id), str(algorithm_id), retired_id))
            verify_catalog_assets(cleanup, artifacts, object_evidence)
        except Exception as error:
            evidence_complete = False
            cleanup = None
            blockers.append(_blocker("CLEANUP_INVENTORY_UNAVAILABLE", "隔离清理清单无法核验", str(error)[:200]))

    status_409 = {
        "protection": "active",
        "code": "EXTERNAL_VERSION_RETIREMENT_DISABLED",
        "scope": "EXTERNAL + CHANG_LIAN version delete/rollback",
    }
    artifact_ids = [str(row.get("artifact_id") or "") for row in artifacts]
    if read_revision is not None and (
        type(revision) is not int or revision < 0 or read_revision(*scope) != revision
    ):
        blockers.append(_blocker(
            "ALGORITHM_REVISION_CONFLICT", "收集预检证据期间算法版本发生变化", str(algorithm_id),
        ))
    if read_watermark is not None:
        if not watermark or watermark.get("unresolved") != 0:
            blockers.append(_blocker("MUTATION_RESERVATION_ACTIVE", "存在未收敛的版本业务写入", str(algorithm_id)))
        elif watermark != read_watermark(*scope):
            blockers.append(_blocker("RETIREMENT_RESERVATION_WATERMARK_CHANGED", "采集预检期间版本业务写入已变化", str(algorithm_id)))
    passed = bool(
        confirmed and retirement_row is not None and evidence_complete and not blockers
    )
    result = {
        "ok": True,
        "mode": mode,
        "execution_enabled": EXECUTION_DISABLED,
        "http_409_protection": HTTP_409_PROTECTION_ACTIVE,
        "http_409": status_409,
        "action": action,
        "checked_at": dependencies.now(),
        "algorithm_revision": revision,
        "reservation_watermark": watermark,
        "identity": {
            "project_id": str(project_id),
            "algorithm_id": str(algorithm_id),
            "algorithm_external_product_id": str(algorithm.get("external_product_id") or ""),
            "algorithm_provider": str(algorithm.get("provider_type") or ""),
            "algorithm_source_type": str(algorithm.get("source_type") or ""),
        },
        "persisted_current_version_id": persisted_current,
        "inferred_current_version_id": inferred_current,
        "inferred_current_is_not_cas_evidence": True,
        "requested_expected_current_version_id": str(expected_current_version_id or ""),
        "requested_target_version_id": requested_target,
        "requested_retirement_version_id": requested_retirement,
        "authoritative_previous_version_id": str((previous_row or {}).get("id") or ""),
        "authoritative_previous_version": _brief(previous_row),
        "previous_version_available": previous_available,
        "rollback_target_is_previous": bool(
            previous_row is not None and requested_target
            and requested_target == str(previous_row.get("id") or "")
        ),
        "retirement_version_id": retired_id,
        "retirement_version": _brief(retirement_row),
        "external_identity_state": external_state,
        "external_identity_candidates": {
            "publication_external_version_id": publication_external,
            "version_external_version_id": version_external,
            "publication_product_id": str((publication or {}).get("external_product_id") or ""),
            "algorithm_product_id": str(algorithm.get("external_product_id") or ""),
        },
        "retirement_external_version_id": publication_external or version_external,
        "external_weight_ids": weight_ids if external_retirement else [],
        "artifact_count": len(artifacts),
        "artifact_ids": artifact_ids,
        **({"isolated_cleanup_inventory": cleanup} if cleanup is not None else {}),
        "object_evidence": object_evidence,
        "shared_object_evidence": shared_objects,
        "exclusive_object_evidence": exclusive_objects,
        "unknown_object_evidence": unknown_objects,
        # Declared evidence scope: what was actually enumerated, and what could
        # not be. Consumers must read this before claiming an asset is unused.
        "evidence_scope": {
            "object_references": (
                "MISSING_ADAPTER" if dependencies.list_object_references is None
                else ("UNKNOWN" if unknown_objects else "PROVIDED")
            ),
            "deployment_references": (
                "PRODUCTION_BLOCKED" if any(
                    row.code == "DEPLOYMENT_REFERENCE_PRODUCTION_BLOCKED" for row in production_blocked
                ) else ("MISSING_ADAPTER" if dependencies.list_deployment_references is None else "PROVIDED")
            ),
        },
        "production_blocked_references": [
            {"scope": row.scope, "reason": row.reason, "code": row.code} for row in production_blocked
        ],
        "unproven_object_evidence": unknown_objects,
        "cache_references": cache_references if cache_references is not None else [],
        "cache_reference_state": UNKNOWN if not cache_complete else ("NONE" if not cache_references else "REFERENCED"),
        "active_references": [dict(item) for item in references],
        "frozen_task_references": frozen or [],
        "evidence_complete": bool(evidence_complete),
        "evidence_sources": {
            "algorithm": "PROVIDED",
            "artifacts": "PROVIDED" if retirement_row is not None else "NOT_APPLICABLE",
            "active_references": "PROVIDED" if retirement_row is not None else "NOT_APPLICABLE",
            "publication": "PROVIDED" if retirement_row is not None else "NOT_APPLICABLE",
            "frozen_tasks": "PROVIDED" if dependencies.list_frozen_task_references else "MISSING_ADAPTER",
            "incomplete_retirements": (
                "PROVIDED" if dependencies.list_incomplete_retirements else "MISSING_ADAPTER"
            ),
            "deployment_references": (
                "PROVIDED" if dependencies.list_deployment_references else "MISSING_ADAPTER"
            ),
            "object_references": (
                ("PARTIAL" if unknown_objects else "PROVIDED") if dependencies.list_object_references else "MISSING_ADAPTER"
            ),
            "cache_references": (
                ("PROVIDED" if cache_complete else "PARTIAL") if dependencies.list_cache_references else "MISSING_ADAPTER"
            ),
        },
        "discovery_only": not confirmed,
        "blockers": blockers,
        "warnings": warnings,
        "preflight_passed": passed,
        "plan_summary": {
            "will_retire_local_version_id": retired_id,
            "will_retire_external_version_id": publication_external if external_retirement else "",
            "will_retire_external_weight_ids": weight_ids if external_retirement else [],
            "will_clean_exclusive_objects": len(exclusive_objects),
            "will_switch_current_to": str((previous_row or {}).get("id") or "") if action == "rollback" else "",
            "delete_remote": bool(
                evidence_complete and not blockers and external_state == "CONFIRMED"
            ),
            "external_identity_source": external_source,
            "note": "只读计划；execution_enabled=false，不执行任何删除",
        },
    }
    return _IssuedRetirementPreflight(result) if passed and read_revision is not None and read_watermark is not None else result
