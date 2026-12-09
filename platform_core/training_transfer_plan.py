"""Immutable model-transfer plan owner (business data only, no Torch).

Answers one question: for this exact source checkpoint and this exact training
label schema, which source class feeds which target class, and what will the
initializer do with the classification outputs?

Design rules enforced here:

* the plan is deterministic data - the same inputs always produce the same
  ``plan_digest``, locally and on a remote agent;
* only exact normalized name equality is an automatic match; no similarity, no
  translation, no class-id or class-count heuristics, no AI guessing;
* a manual mapping is never required to cover the whole source model, but it
  must be unambiguous (one source per target and one target per source);
* every target class ends in exactly one declared state (mapped /
  newly_initialized / reset), so the worker never has to guess;
* requesting ``scratch`` or ``reset_class_outputs`` together with mappings is a
  conflict, not something to silently discard.

The module must stay import-safe for the Web process: no torch, no ultralytics.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable, Mapping, Sequence

SCHEMA_VERSION = 1
POLICY_VERSION = "yolo_detect_transfer_v1"

REQUESTED_STRATEGIES = ("auto", "reset_class_outputs", "scratch")
RESOLVED_STRATEGIES = ("full_inherit", "mapped_transfer", "reset_class_outputs", "scratch")
SOURCE_KINDS = ("mother_model", "previous_version", "architecture_only")
SUPPORTED_FRAMEWORKS = ("ultralytics",)
SUPPORTED_TASKS = ("detect",)

MATCH_AUTOMATIC = "automatic_exact"
MATCH_MANUAL = "manual_confirmed"
STATUS_MAPPED = "mapped"
STATUS_NEW = "newly_initialized"
STATUS_RESET = "reset"


class TransferPlanError(ValueError):
    """A transfer request that cannot be honoured without guessing."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(str(message))
        self.code = str(code)


def label_match_key(value: object) -> str:
    """The same normalization the formal label contract uses for name matching."""
    return " ".join(str(value or "").split()).casefold()


def _strict_int(value: object, *, field: str) -> int:
    """Integer identity: ``bool`` must never pass as a class id."""
    if type(value) is bool or value is None:
        raise TransferPlanError("TRANSFER_PLAN_CLASS_ID_INVALID", f"{field} 必须是严格整数")
    if type(value) is int:
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    raise TransferPlanError("TRANSFER_PLAN_CLASS_ID_INVALID", f"{field} 必须是严格整数")


def _class_rows(value: object, *, field: str, nc: int) -> list[dict[str, Any]]:
    """Normalize a class list/mapping into complete, ordered class rows."""
    if isinstance(value, Mapping):
        try:
            pairs = sorted(((int(key), item) for key, item in value.items()), key=lambda row: row[0])
        except (TypeError, ValueError) as error:
            raise TransferPlanError(
                "TRANSFER_PLAN_CLASSES_INVALID", f"{field} 的类别编号无效") from error
        rows = [{"class_id": class_id, "name": str(name or "").strip()} for class_id, name in pairs]
    else:
        rows = []
        for item in (value or ()):
            if isinstance(item, Mapping):
                rows.append({
                    "class_id": _strict_int(item.get("class_id", item.get("id")), field=f"{field}.class_id"),
                    "name": str(item.get("name") or item.get("label") or "").strip(),
                })
            else:
                rows.append({"class_id": len(rows), "name": str(item or "").strip()})
    if [row["class_id"] for row in rows] != list(range(nc)):
        raise TransferPlanError(
            "TRANSFER_PLAN_CLASSES_INVALID", f"{field} 必须是从 0 开始的连续类别编号")
    return rows


def _normalize_source(source: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(source, Mapping):
        raise TransferPlanError("TRANSFER_PLAN_SOURCE_INVALID", "缺少正式训练来源身份")
    kind = str(source.get("kind") or "").strip()
    if kind not in SOURCE_KINDS:
        raise TransferPlanError("TRANSFER_PLAN_SOURCE_INVALID", f"不支持的训练来源类型：{kind or '空'}")
    framework = str(source.get("framework") or "ultralytics").strip().lower()
    if framework not in SUPPORTED_FRAMEWORKS:
        raise TransferPlanError(
            "TRANSFER_PLAN_FRAMEWORK_UNSUPPORTED", f"暂不支持 {framework} 的类别迁移计划")
    task = str(source.get("task") or "detect").strip().lower()
    if task not in SUPPORTED_TASKS:
        raise TransferPlanError(
            "TRANSFER_PLAN_TASK_UNSUPPORTED", f"暂只支持 detect 任务迁移，收到 {task}")
    try:
        nc = int(source.get("nc"))
    except (TypeError, ValueError) as error:
        raise TransferPlanError(
            "TRANSFER_PLAN_SOURCE_INVALID", "来源模型类别数量无效") from error
    if nc < 0:
        raise TransferPlanError("TRANSFER_PLAN_SOURCE_INVALID", "来源模型类别数量无效")
    names = _class_rows(source.get("names"), field="来源类别", nc=nc) if nc else []
    if kind != "architecture_only" and nc and not all(row["name"] for row in names):
        raise TransferPlanError(
            "TRANSFER_PLAN_SOURCE_NAMES_REQUIRED",
            "来源模型类别名称缺失，不能建立可验证的类别映射",
        )
    sha256 = str(source.get("sha256") or "").strip().lower()
    if kind != "architecture_only" and (len(sha256) != 64 or any(
            character not in "0123456789abcdef" for character in sha256)):
        raise TransferPlanError(
            "TRANSFER_PLAN_SOURCE_IDENTITY_REQUIRED",
            "缺少来源模型正式摘要，不能冻结不可变迁移计划",
        )
    return {
        "kind": kind,
        "asset_id": str(source.get("asset_id") or "").strip(),
        "base_version_id": str(source.get("base_version_id") or "").strip() or None,
        "sha256": sha256,
        "size_bytes": int(source.get("size_bytes") or 0),
        "framework": framework,
        "task": task,
        "architecture": str(source.get("architecture") or "DetectionModel").strip(),
        "nc": nc,
        "names": names,
    }


def _normalize_target(target: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(target, Mapping):
        raise TransferPlanError("TRANSFER_PLAN_TARGET_INVALID", "缺少本次训练目标标签")
    classes = list(target.get("classes") or ())
    if not classes:
        raise TransferPlanError("TRANSFER_PLAN_TARGET_INVALID", "本次训练没有目标类别")
    rows: list[dict[str, Any]] = []
    for item in classes:
        if not isinstance(item, Mapping):
            raise TransferPlanError("TRANSFER_PLAN_TARGET_INVALID", "目标类别行无效")
        code = str(item.get("code") or "").strip()
        if not code:
            raise TransferPlanError("TRANSFER_PLAN_TARGET_INVALID", "目标类别缺少正式编码")
        rows.append({
            "class_id": _strict_int(item.get("class_id"), field="target.class_id"),
            "code": code,
            "output_name": str(item.get("output_name") or item.get("name") or code).strip() or code,
        })
    if [row["class_id"] for row in rows] != list(range(len(rows))):
        raise TransferPlanError(
            "TRANSFER_PLAN_TARGET_INVALID", "目标类别编号必须是从 0 开始的连续整数")
    codes = [row["code"] for row in rows]
    if len(set(codes)) != len(codes):
        raise TransferPlanError("TRANSFER_PLAN_TARGET_INVALID", "目标类别编码重复")
    return {"nc": len(rows), "classes": rows}


def _normalize_mappings(
    raw: Iterable[Mapping[str, Any]], *, source: Mapping[str, Any], target: Mapping[str, Any],
) -> list[dict[str, Any]]:
    names = {row["class_id"]: row["name"] for row in source["names"]}
    codes = {row["code"] for row in target["classes"]}
    seen_sources: set[int] = set()
    seen_targets: set[str] = set()
    normalized: list[dict[str, Any]] = []
    for entry in raw or ():
        if not isinstance(entry, Mapping):
            raise TransferPlanError("TRANSFER_PLAN_MAPPING_INVALID", "类别映射包含无效行")
        source_id = _strict_int(
            entry.get("source_class_id", entry.get("class_id")), field="mapping.source_class_id")
        if source_id < 0 or source_id >= source["nc"]:
            raise TransferPlanError(
                "TRANSFER_PLAN_MAPPING_INVALID", f"类别映射的来源编号 {source_id} 越界")
        source_name = names[source_id]
        declared = entry.get("source_name", entry.get("source"))
        if declared is not None and str(declared).strip():
            if label_match_key(declared) != label_match_key(source_name):
                raise TransferPlanError(
                    "TRANSFER_PLAN_MAPPING_SOURCE_MISMATCH",
                    f"类别映射的原始名称与来源编号 {source_id} 不一致")
        code = str(entry.get("target_code", entry.get("target")) or "").strip()
        if code not in codes:
            raise TransferPlanError(
                "TRANSFER_PLAN_MAPPING_TARGET_UNKNOWN", f"映射目标 {code or '空'} 不是本次训练标签")
        if source_id in seen_sources:
            raise TransferPlanError(
                "TRANSFER_PLAN_MAPPING_DUPLICATE_SOURCE",
                f"来源类别 {source_id} 被重复映射")
        if code in seen_targets:
            raise TransferPlanError(
                "TRANSFER_PLAN_MAPPING_DUPLICATE_TARGET", f"多个来源类别被映射到同一个目标标签 {code}")
        seen_sources.add(source_id)
        seen_targets.add(code)
        normalized.append({
            "source_class_id": source_id,
            "source_name": source_name,
            "target_code": code,
            "match_kind": MATCH_MANUAL,
        })
    return normalized


def _automatic_mapping(source: Mapping[str, Any], target: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Exact normalized name equality only, one-to-one, never guessed."""
    used: set[str] = set()
    result: list[dict[str, Any]] = []
    for target_row in target["classes"]:
        key = label_match_key(target_row["code"])
        matches = [row for row in source["names"]
                   if label_match_key(row["name"]) == key and key]
        if len(matches) != 1:
            continue
        match = matches[0]
        if match["class_id"] in {item["source_class_id"] for item in result}:
            continue
        if target_row["code"] in used:
            continue
        used.add(target_row["code"])
        result.append({
            "source_class_id": match["class_id"],
            "source_name": match["name"],
            "target_code": target_row["code"],
            "match_kind": MATCH_AUTOMATIC,
        })
    return result


def _resolve_strategy(
    *, requested: str, mappings: Sequence[Mapping[str, Any]],
    source: Mapping[str, Any], target: Mapping[str, Any],
) -> str:
    if requested == "scratch":
        return "scratch"
    if requested == "reset_class_outputs":
        return "reset_class_outputs"
    if not mappings:
        return "reset_class_outputs"
    if source["kind"] == "architecture_only":
        # Nothing is inherited from an architecture-only source, whatever matched.
        return "reset_class_outputs"
    mapped_targets = {str(item["target_code"]) for item in mappings}
    mapped_sources = {int(item["source_class_id"]) for item in mappings}
    everything = (
        mapped_targets == {row["code"] for row in target["classes"]}
        and mapped_sources == {row["class_id"] for row in source["names"]}
        and len(mappings) == source["nc"] == target["nc"]
    )
    if everything and all(item["match_kind"] == MATCH_AUTOMATIC for item in mappings):
        target_order = [row["code"] for row in target["classes"]]
        expected = [item["source_class_id"] for item in sorted(
            mappings, key=lambda item: target_order.index(str(item["target_code"])))]
        if expected == list(range(len(expected))):
            return "full_inherit"
    return "mapped_transfer"


def resolve_transfer_plan(
    *,
    source: Mapping[str, Any],
    target: Mapping[str, Any],
    requested_strategy: str = "auto",
    mappings: Iterable[Mapping[str, Any]] = (),
    identity: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the immutable transfer plan for one training task."""
    requested = str(requested_strategy or "auto").strip().lower() or "auto"
    if requested not in REQUESTED_STRATEGIES:
        raise TransferPlanError("TRANSFER_PLAN_STRATEGY_UNSUPPORTED", f"不支持的初始化策略：{requested}")
    source_row = _normalize_source(source)
    target_row = _normalize_target(target)
    raw_mappings = list(mappings or ())

    if requested in {"scratch", "reset_class_outputs"} and raw_mappings:
        raise TransferPlanError(
            "TRANSFER_PLAN_STRATEGY_MAPPING_CONFLICT",
            "重置类别输出或从零训练时不能同时提交类别映射；请先清除映射再切换策略",
        )
    if requested == "scratch" and source_row["kind"] == "previous_version":
        # Version inheritance is a formal contract; scratch may not bypass it.
        raise TransferPlanError(
            "TRANSFER_PLAN_SCRATCH_FORBIDDEN",
            "已有正式训练版本时必须沿用版本继承，不能从零训练",
        )

    if raw_mappings:
        # Explicit choices override the automatic answer for their target (and
        # take their source row), while every other automatic match survives.
        # The form edits one row at a time, so dropping the untouched matches
        # would silently change classes the user never touched.
        explicit = _normalize_mappings(raw_mappings, source=source_row, target=target_row)
        explicit_targets = {str(item["target_code"]) for item in explicit}
        explicit_sources = {int(item["source_class_id"]) for item in explicit}
        automatic = [
            item for item in _automatic_mapping(source_row, target_row)
            if str(item["target_code"]) not in explicit_targets
            and int(item["source_class_id"]) not in explicit_sources
        ]
        order = {row["code"]: row["class_id"] for row in target_row["classes"]}
        chosen = sorted([*automatic, *explicit], key=lambda item: order[str(item["target_code"])])
    else:
        chosen = _automatic_mapping(source_row, target_row)
    resolved = _resolve_strategy(
        requested=requested, mappings=chosen, source=source_row, target=target_row)

    mapping_by_target = {str(item["target_code"]): item for item in chosen}
    used_sources = {int(item["source_class_id"]) for item in chosen} if resolved in {
        "full_inherit", "mapped_transfer"} else set()
    class_rows: list[dict[str, Any]] = []
    for target_class in target_row["classes"]:
        item = mapping_by_target.get(target_class["code"])
        if resolved in {"reset_class_outputs", "scratch"} or item is None:
            class_rows.append({
                "target_class_id": target_class["class_id"],
                "target_code": target_class["code"],
                "target_output_name": target_class["output_name"],
                "source_class_id": None,
                "source_name": None,
                "match_kind": None,
                "status": STATUS_RESET if resolved == "reset_class_outputs" else STATUS_NEW,
            })
            continue
        class_rows.append({
            "target_class_id": target_class["class_id"],
            "target_code": target_class["code"],
            "target_output_name": target_class["output_name"],
            "source_class_id": int(item["source_class_id"]),
            "source_name": item["source_name"],
            "match_kind": item["match_kind"],
            "status": STATUS_MAPPED,
        })

    identity_row = {
        "project_id": str((identity or {}).get("project_id") or "").strip(),
        "algorithm_asset_id": str((identity or {}).get("algorithm_asset_id") or "").strip(),
        "base_version_id": str((identity or {}).get("base_version_id") or "").strip() or None,
        "label_schema_digest": str((identity or {}).get("label_schema_digest") or "").strip(),
    }
    plan: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "policy_version": POLICY_VERSION,
        "identity": identity_row,
        "source": source_row,
        "target": target_row,
        "requested_strategy": requested,
        "resolved_strategy": resolved,
        "mappings": [
            row for row in chosen if row["target_code"] in mapping_by_target
        ] if resolved in {"full_inherit", "mapped_transfer"} else [],
        "classes": class_rows,
        "new_target_class_ids": [row["target_class_id"] for row in class_rows
                                 if row["status"] != STATUS_MAPPED],
        "ignored_source_class_ids": sorted(
            row["class_id"] for row in source_row["names"] if row["class_id"] not in used_sources),
    }
    plan["plan_digest"] = plan_digest(plan)
    return plan


def _canonical_bytes(plan: Mapping[str, Any]) -> bytes:
    payload = {key: value for key, value in dict(plan).items() if key != "plan_digest"}
    return json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")


def plan_digest(plan: Mapping[str, Any]) -> str:
    """Deterministic digest over everything except the digest field itself."""
    return hashlib.sha256(_canonical_bytes(plan)).hexdigest()


def verify_plan(plan: Mapping[str, Any]) -> dict[str, Any]:
    """Re-check a frozen plan's own integrity and declared coverage."""
    if not isinstance(plan, Mapping):
        raise TransferPlanError("TRANSFER_PLAN_MISSING", "缺少正式模型迁移计划")
    if int(plan.get("schema_version") or 0) != SCHEMA_VERSION:
        raise TransferPlanError(
            "TRANSFER_PLAN_SCHEMA_UNSUPPORTED", "模型迁移计划版本不受支持")
    if str(plan.get("policy_version") or "") != POLICY_VERSION:
        raise TransferPlanError(
            "TRANSFER_PLAN_POLICY_UNSUPPORTED", "模型迁移策略版本不受支持")
    declared = str(plan.get("plan_digest") or "").strip().lower()
    actual = plan_digest(plan)
    if declared != actual:
        raise TransferPlanError(
            "TRANSFER_PLAN_DIGEST_MISMATCH", "模型迁移计划摘要不一致，计划可能被修改")
    resolved = str(plan.get("resolved_strategy") or "")
    if resolved not in RESOLVED_STRATEGIES:
        raise TransferPlanError(
            "TRANSFER_PLAN_STRATEGY_UNSUPPORTED", "模型迁移计划的初始化策略无效")
    target = plan.get("target") or {}
    classes = list(plan.get("classes") or ())
    if [int(row.get("target_class_id", -1)) for row in classes] != list(range(int(target.get("nc") or 0))):
        raise TransferPlanError(
            "TRANSFER_PLAN_TARGET_INVALID", "模型迁移计划的目标类别覆盖不完整")
    source_ids = {int(row["class_id"]) for row in (plan.get("source") or {}).get("names") or ()}
    for row in classes:
        status = str(row.get("status") or "")
        if status not in {STATUS_MAPPED, STATUS_NEW, STATUS_RESET}:
            raise TransferPlanError(
                "TRANSFER_PLAN_TARGET_INVALID", "模型迁移计划包含未定义状态的目标类别")
        if status == STATUS_MAPPED and int(row.get("source_class_id", -1)) not in source_ids:
            raise TransferPlanError(
                "TRANSFER_PLAN_MAPPING_INVALID", "模型迁移计划的来源类别不在来源模型内")
        if status != STATUS_MAPPED and row.get("source_class_id") is not None:
            raise TransferPlanError(
                "TRANSFER_PLAN_MAPPING_INVALID", "未映射类别携带了来源身份")
    return dict(plan)


def public_preview(plan: Mapping[str, Any], *, source_label: str = "") -> dict[str, Any]:
    """Read-only view for the training form; never exposes local paths."""
    verified = verify_plan(plan)
    source = verified.get("source") or {}
    target = verified.get("target") or {}
    classes = list(verified.get("classes") or ())
    mapped = [row for row in classes if row.get("status") == STATUS_MAPPED]
    return {
        "schema_version": verified.get("schema_version"),
        "policy_version": verified.get("policy_version"),
        "plan_digest": verified.get("plan_digest"),
        "source": {
            "kind": source.get("kind"),
            "label": str(source_label or source.get("asset_id") or ""),
            "asset_id": source.get("asset_id"),
            "base_version_id": source.get("base_version_id"),
            "nc": source.get("nc"),
            "task": source.get("task"),
            "architecture": source.get("architecture"),
        },
        "target": {"nc": target.get("nc"), "classes": target.get("classes")},
        "source_classes": list(source.get("names") or ()),
        "requested_strategy": verified.get("requested_strategy"),
        "resolved_strategy": verified.get("resolved_strategy"),
        "mapped_class_count": len(mapped),
        "new_class_count": len(classes) - len(mapped),
        "classes": classes,
        "ignored_source_class_count": len(verified.get("ignored_source_class_ids") or ()),
        "explanation": strategy_explanation(verified),
    }


def strategy_explanation(plan: Mapping[str, Any]) -> str:
    """Plain product wording; a class-count difference is normal, not an error."""
    resolved = str(plan.get("resolved_strategy") or "")
    source = plan.get("source") or {}
    target = plan.get("target") or {}
    classes = list(plan.get("classes") or ())
    mapped = sum(1 for row in classes if row.get("status") == STATUS_MAPPED)
    if resolved == "full_inherit":
        return f"来源模型 {source.get('nc')} 类与本次目标类别完全对应，将完整继承检测权重。"
    if resolved == "mapped_transfer":
        return (
            f"来源模型 {source.get('nc')} 类，本次目标 {target.get('nc')} 类；"
            f"其中 {mapped} 个类别可继承，其余类别学习新的检测输出。"
        )
    if resolved == "reset_class_outputs":
        return (
            "来源模型与本次目标类别没有可确认的对应关系，将继承通用视觉特征并重新学习全部类别输出。"
        )
    return "不加载来源模型权重，仅使用合法架构初始化后开始训练。"


__all__ = [
    "MATCH_AUTOMATIC",
    "MATCH_MANUAL",
    "POLICY_VERSION",
    "REQUESTED_STRATEGIES",
    "RESOLVED_STRATEGIES",
    "SCHEMA_VERSION",
    "STATUS_MAPPED",
    "STATUS_NEW",
    "STATUS_RESET",
    "TransferPlanError",
    "label_match_key",
    "plan_digest",
    "public_preview",
    "resolve_transfer_plan",
    "strategy_explanation",
    "verify_plan",
]
