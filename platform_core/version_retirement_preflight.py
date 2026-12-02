"""Read-only retirement preflight for one algorithm version.

D1 scope: it produces an auditable plan and blockers only. It never writes a row,
never creates a tombstone or lease, never touches OSS or the provider, and always
reports ``execution_enabled = False`` - a passing preflight is not an execution
grant. The HTTP 409 protection for external retirement stays in place.

Product rule (user decision): a rollback may only target the *authoritative
previous surviving version*. Cross-version rollback (V5 -> V3) is refused, and a
previous version that exists but is not usable blocks instead of being skipped.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence

from .algorithms import _version_sort_key, is_trainable_version, resolve_current_version_id

EXECUTION_DISABLED = False
HTTP_409_PROTECTION_ACTIVE = True


@dataclass(frozen=True)
class PreflightDependencies:
    """Collaborators, resolved at use time so tests can inject isolated stores."""

    read_algorithm: Callable[[str, str], Mapping[str, Any] | None]
    list_artifacts: Callable[[str, str, str], Sequence[Mapping[str, Any]]]
    active_references: Callable[[Mapping[str, Any], Mapping[str, Any]], Sequence[Mapping[str, Any]]]
    read_publication: Callable[[str, str, str], Mapping[str, Any] | None]
    now: Callable[[], str]


def _blocker(code: str, message: str, detail: str = "") -> dict[str, str]:
    return {"code": code, "message": message, "detail": detail}


def _warning(code: str, message: str, detail: str = "") -> dict[str, str]:
    return {"code": code, "message": message, "detail": detail}


def _brief(version: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if version is None:
        return None
    return {
        "version_id": str(version.get("id") or ""),
        "version_name": str(version.get("version_name") or ""),
        "version_no": str(version.get("version_no") or version.get("external_version_no") or ""),
        "source_type": str(version.get("source_type") or ""),
        "model_origin": str(version.get("model_origin") or ""),
        "training_status": str(version.get("training_status") or ""),
        "pretrained_ready": version.get("pretrained_ready") is True,
        "external_version_id": str(version.get("external_version_id") or ""),
    }


def _model_available(version: Mapping[str, Any]) -> tuple[bool, str]:
    """Whether this version can serve as the rollback target base."""
    external = (
        str(version.get("model_origin") or "") == "external_import"
        or str(version.get("source_type") or "").upper() in {"EXTERNAL_IMPORT", "EXTERNAL"}
    )
    if external:
        if version.get("pretrained_ready") is not True:
            return False, "EXTERNAL_PT_NOT_READY"
        if len(str(version.get("pretrained_sha256") or "")) != 64:
            return False, "EXTERNAL_PT_EVIDENCE_INCOMPLETE"
        if int(version.get("pretrained_size_bytes") or 0) <= 0:
            return False, "EXTERNAL_PT_EVIDENCE_INCOMPLETE"
        return True, ""
    if not is_trainable_version(version, str(version.get("framework") or "ultralytics")):
        return False, "VERSION_NOT_TRAINABLE"
    return True, ""


def _ordered_surviving(versions: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return sorted(versions, key=_version_sort_key, reverse=True)


def retirement_preflight(
    *,
    project_id: str,
    algorithm_id: str,
    action: str,
    expected_current_version_id: str,
    target_version_id: str = "",
    retirement_version_id: str = "",
    dependencies: PreflightDependencies,
) -> dict[str, Any]:
    """Return the read-only retirement plan, blockers and evidence.

    ``action`` is ``rollback`` (retire the current version, return to the previous
    one) or ``delete_version`` (retire one explicit non-current version).
    """
    action = str(action or "").strip().lower()
    blockers: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    if action not in {"rollback", "delete_version"}:
        raise ValueError("action must be rollback or delete_version")

    algorithm = dependencies.read_algorithm(str(project_id), str(algorithm_id))
    if not isinstance(algorithm, Mapping):
        return {
            "ok": False,
            "execution_enabled": EXECUTION_DISABLED,
            "http_409_protection": HTTP_409_PROTECTION_ACTIVE,
            "blockers": [_blocker("ALGORITHM_NOT_FOUND", "算法不存在", str(algorithm_id))],
            "warnings": warnings,
            "evidence_complete": False,
            "checked_at": dependencies.now(),
        }

    versions = [dict(row) for row in algorithm.get("versions") or [] if isinstance(row, Mapping)]
    by_id = {str(row.get("id") or ""): row for row in versions}
    persisted_current = str(algorithm.get("current_version_id") or "").strip()
    try:
        inferred_current = str(resolve_current_version_id(algorithm) or "").strip()
    except Exception:
        inferred_current = ""

    if not persisted_current:
        blockers.append(_blocker(
            "PERSISTED_CURRENT_MISSING",
            "算法没有持久化的当前版本指针",
            "D1 只读预检不得用推断指针授权退役",
        ))
    elif persisted_current not in by_id:
        blockers.append(_blocker(
            "PERSISTED_CURRENT_INVALID", "当前版本指针指向不存在的版本", persisted_current,
        ))
    if expected_current_version_id and expected_current_version_id != persisted_current:
        blockers.append(_blocker(
            "EXPECTED_CURRENT_MISMATCH",
            "请求的当前版本与数据库持久化指针不一致",
            f"expected={expected_current_version_id or '<empty>'}; persisted={persisted_current or '<empty>'}",
        ))

    ordered = _ordered_surviving(versions)
    keys = [_version_sort_key(row) for row in versions]
    unorderable = [
        str(row.get("id") or "") for row, key in zip(versions, keys) if key[0] == 0
    ]
    duplicates = sorted({
        str(versions[index].get("id") or "")
        for index in range(len(keys))
        for other in range(index + 1, len(keys))
        if keys[index] == keys[other]
    })
    if (unorderable or duplicates) and action == "rollback":
        blockers.append(_blocker(
            "VERSION_ORDER_UNKNOWN",
            "版本业务顺序存在歧义，不能判定上一版本",
            ",".join((unorderable + duplicates)[:10]),
        ))

    current_row = by_id.get(persisted_current)
    previous_row: Mapping[str, Any] | None = None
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
            requested = str(target_version_id or "").strip()
            previous_id = str(previous_row.get("id") or "")
            if requested and requested != previous_id:
                blockers.append(_blocker(
                    "CROSS_VERSION_ROLLBACK_FORBIDDEN",
                    "只允许回退到上一相邻存续版本",
                    f"requested={requested}; allowed={previous_id}",
                ))
            available, reason = _model_available(previous_row)
            if not available:
                blockers.append(_blocker(
                    "PREVIOUS_VERSION_UNAVAILABLE",
                    "上一相邻存续版本不可用，且不得跳过它回退到更早版本",
                    reason,
                ))
    else:
        requested_retirement = str(retirement_version_id or target_version_id or "").strip()
        if not requested_retirement:
            blockers.append(_blocker(
                "RETIREMENT_VERSION_REQUIRED", "直接删除必须明确指定被退役版本", "",
            ))
        elif requested_retirement == persisted_current:
            blockers.append(_blocker(
                "CURRENT_VERSION_DELETE_FORBIDDEN",
                "不能直接删除当前版本",
                "请先回退到上一相邻存续版本",
            ))
        retirement_row = by_id.get(requested_retirement)
        if requested_retirement and retirement_row is None:
            blockers.append(_blocker(
                "RETIREMENT_VERSION_NOT_FOUND", "被退役版本不存在", requested_retirement,
            ))

    artifacts: list[Mapping[str, Any]] = []
    references: list[Mapping[str, Any]] = []
    publication: Mapping[str, Any] | None = None
    evidence_complete = True
    retired_id = str((retirement_row or {}).get("id") or "")
    if retirement_row is not None:
        try:
            artifacts = list(dependencies.list_artifacts(str(project_id), str(algorithm_id), retired_id))
        except Exception as error:
            evidence_complete = False
            blockers.append(_blocker(
                "ASSET_EVIDENCE_UNAVAILABLE", "资产证据查询失败，不能当作无资产", str(error)[:200],
            ))
        try:
            references = list(dependencies.active_references(algorithm, retirement_row))
        except Exception as error:
            evidence_complete = False
            blockers.append(_blocker(
                "REFERENCE_EVIDENCE_UNAVAILABLE", "引用证据查询失败，不能当作无引用", str(error)[:200],
            ))
        if references:
            blockers.append(_blocker(
                "VERSION_IN_USE", "版本仍被活动业务引用", ",".join(
                    str(item.get("reason") or item.get("id") or "") for item in references[:5]
                ),
            ))
        try:
            publication = dependencies.read_publication(str(project_id), str(algorithm_id), retired_id)
        except Exception as error:
            evidence_complete = False
            blockers.append(_blocker(
                "PUBLICATION_EVIDENCE_UNAVAILABLE", "发布映射查询失败", str(error)[:200],
            ))

    external_version_id = str((publication or {}).get("external_algo_version_id") or "").strip()
    provider = " ".join([
        str(algorithm.get("source_type") or ""),
        str((retirement_row or {}).get("source_type") or ""),
        str((retirement_row or {}).get("model_origin") or ""),
    ]).upper()
    external_retirement = bool(
        external_version_id
        or (retirement_row or {}).get("external_version_id")
        or "EXTERNAL" in provider
    )
    if retirement_row is not None and external_retirement and not external_version_id:
        evidence_complete = False
        blockers.append(_blocker(
            "REMOTE_IDENTITY_MISSING",
            "外部版本缺少可证明的新畅联版本映射，不能生成远端删除计划",
            retired_id,
        ))
    weight_ids: list[str] = []
    for weight in (retirement_row or {}).get("external_weights") or []:
        if isinstance(weight, Mapping) and str(weight.get("weight_id") or "").strip():
            weight_ids.append(str(weight.get("weight_id")))
    artifact_ids = [str(row.get("artifact_id") or "") for row in artifacts]
    object_keys = [str(row.get("object_key") or "") for row in artifacts if str(row.get("object_key") or "").strip()]
    shared_objects: list[dict[str, str]] = []
    seen_objects = set(object_keys)
    for row in artifacts:
        storage = str(row.get("storage_source_id") or "").strip()
        key = str(row.get("object_key") or "").strip()
        if not storage or not key:
            evidence_complete = False
            blockers.append(_blocker(
                "ARTIFACT_OWNERSHIP_UNPROVEN",
                "存在无法证明归属的资产记录，物理删除必须保留",
                str(row.get("artifact_id") or ""),
            ))
            continue
        if key in seen_objects:
            shared_objects.append({"object_key": key, "storage_source_id": storage})

    status_409 = {
        "protection": "active",
        "code": "EXTERNAL_VERSION_RETIREMENT_DISABLED",
        "scope": "EXTERNAL + CHANG_LIAN version delete/rollback",
    }
    requested_target = str(target_version_id or "").strip()
    authoritative_previous = _brief(previous_row)
    return {
        "ok": True,
        "execution_enabled": EXECUTION_DISABLED,
        "http_409_protection": HTTP_409_PROTECTION_ACTIVE,
        "http_409": status_409,
        "action": action,
        "checked_at": dependencies.now(),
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
        "requested_target_version_id": requested_target,
        "authoritative_previous_version_id": str((previous_row or {}).get("id") or ""),
        "authoritative_previous_version": authoritative_previous,
        "rollback_target_is_previous": bool(
            previous_row is not None and requested_target
            and requested_target == str(previous_row.get("id") or "")
        ),
        "retirement_version_id": retired_id,
        "retirement_version": _brief(retirement_row),
        "retirement_external_version_id": external_version_id,
        "external_weight_ids": weight_ids,
        "artifact_count": len(artifacts),
        "artifact_ids": artifact_ids,
        "object_keys": object_keys,
        "shared_object_evidence": shared_objects,
        "active_references": [dict(item) for item in references],
        "evidence_complete": bool(evidence_complete),
        "blockers": blockers,
        "warnings": warnings,
        "preflight_passed": bool(
            retirement_row is not None and evidence_complete and not blockers
        ),
        "plan_summary": {
            "will_retire_local_version_id": retired_id,
            "will_retire_external_version_id": external_version_id,
            "will_retire_external_weight_ids": weight_ids,
            "will_clean_artifacts": len(artifact_ids),
            "will_switch_current_to": str((previous_row or {}).get("id") or "") if action == "rollback" else "",
            "delete_remote": action == "rollback" and bool(external_version_id),
            "note": "只读计划；本阶段不执行任何删除，execution_enabled=false",
        },
    }
