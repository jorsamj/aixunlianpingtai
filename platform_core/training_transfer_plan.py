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
# The receipt schema is the immutable evidence shape written after verified
# initialization; it is versioned independently from the plan.
RECEIPT_SCHEMA_VERSION = 1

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
            # The formal model-output owner is output_name or code - the same rule
            # the dataset names, the version schema and the conversion contract use.
            "output_name": str(item.get("output_name") or code).strip() or code,
        })
    if [row["class_id"] for row in rows] != list(range(len(rows))):
        raise TransferPlanError(
            "TRANSFER_PLAN_TARGET_INVALID", "目标类别编号必须是从 0 开始的连续整数")
    codes = [row["code"] for row in rows]
    if len(set(codes)) != len(codes):
        raise TransferPlanError("TRANSFER_PLAN_TARGET_INVALID", "目标类别编码重复")
    return {"nc": len(rows), "classes": rows}


MODE_AUTO = "auto"
MODE_MAPPED = "mapped"
MODE_NEW = "new"
OVERRIDE_MODES = (MODE_AUTO, MODE_MAPPED, MODE_NEW)


def _normalize_overrides(
    raw: Iterable[Mapping[str, Any]], *, source: Mapping[str, Any], target: Mapping[str, Any],
) -> dict[str, Any]:
    """Split user override rows into the three-state decision contract.

    ``mode`` is optional for compatibility: a row with a real ``source_class_id``
    and no mode is the historical "mapped" claim, and a row with ``mode: auto``
    simply removes that target's override. ``new`` rows must never carry a source
    identity - encoding "new" as a fake class id would silently inherit weights.
    """
    codes = {row["code"] for row in target["classes"]}
    mapped_rows: list[dict[str, Any]] = []
    new_targets: set[str] = set()
    seen_targets: set[str] = set()
    raw_mapped: list[dict[str, Any]] = []
    for entry in raw or ():
        if not isinstance(entry, Mapping):
            raise TransferPlanError("TRANSFER_PLAN_MAPPING_INVALID", "类别映射包含无效行")
        mode = str(entry.get("mode") or "").strip().lower()
        if mode and mode not in OVERRIDE_MODES:
            raise TransferPlanError(
                "TRANSFER_PLAN_MAPPING_INVALID", f"未知的类别决策模式：{mode}")
        code = str(entry.get("target_code", entry.get("target")) or "").strip()
        if not code:
            raise TransferPlanError(
                "TRANSFER_PLAN_MAPPING_TARGET_UNKNOWN", "类别决策缺少目标标签")
        if code not in codes:
            raise TransferPlanError(
                "TRANSFER_PLAN_MAPPING_TARGET_UNKNOWN", f"决策目标 {code} 不是本次训练标签")
        if code in seen_targets:
            raise TransferPlanError(
                "TRANSFER_PLAN_MAPPING_DUPLICATE_TARGET", f"目标标签 {code} 存在重复决策")
        seen_targets.add(code)
        if mode == MODE_AUTO:
            continue
        has_source = entry.get("source_class_id") not in (None, "")
        if mode == MODE_NEW or (not mode and not has_source):
            if has_source or entry.get("source_name"):
                raise TransferPlanError(
                    "TRANSFER_PLAN_MAPPING_INVALID",
                    f"类别 {code} 标记为学习新类别时不能携带来源类别身份",
                )
            new_targets.add(code)
            continue
        # "mapped", or a legacy row that carries a source class id.
        raw_mapped.append({**dict(entry), "target_code": code})
    if raw_mapped:
        mapped_rows = _normalize_mappings(raw_mapped, source=source, target=target)
    overlap = new_targets & {str(item["target_code"]) for item in mapped_rows}
    if overlap:
        raise TransferPlanError(
            "TRANSFER_PLAN_MAPPING_CONFLICT",
            "同一目标类别不能同时标记为人工映射与学习新类别：" + ", ".join(sorted(overlap)),
        )
    return {"mapped": mapped_rows, "new": new_targets}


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
        # A manual row may name the source identity it was chosen against. When it
        # does, it must be this plan's source: a class id from another checkpoint
        # must never be replayed onto the current one.
        declared_asset = str(
            entry.get("source_asset_id") or entry.get("source_base_version_id") or "").strip()
        plan_identity = str(source.get("asset_id") or source.get("base_version_id") or "").strip()
        if declared_asset and plan_identity and declared_asset != plan_identity:
            raise TransferPlanError(
                "TRANSFER_PLAN_MAPPING_SOURCE_MISMATCH",
                "类别映射的来源模型已变化，请重新确认类别映射")
        declared_sha = str(entry.get("source_sha256") or "").strip().lower()
        plan_sha = str(source.get("sha256") or "").strip().lower()
        if declared_sha and plan_sha and declared_sha != plan_sha:
            raise TransferPlanError(
                "TRANSFER_PLAN_MAPPING_SOURCE_MISMATCH",
                "类别映射绑定的来源权重摘要与当前来源模型不一致")
        seen_sources.add(source_id)
        seen_targets.add(code)
        normalized.append({
            "source_class_id": source_id,
            "source_name": source_name,
            "target_code": code,
            "match_kind": MATCH_MANUAL,
            "source_identity": {
                "asset_id": source.get("asset_id"),
                "base_version_id": source.get("base_version_id"),
                "sha256": source.get("sha256"),
            },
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
    overrides = _normalize_overrides(raw_mappings, source=source_row, target=target_row)

    if requested in {"scratch", "reset_class_outputs"} and (
            overrides["mapped"] or overrides["new"]):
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

    # Three-state decision per target class:
    #   auto   -> no override row; the automatic exact-name match applies
    #   mapped -> the user's confirmed source row for this target
    #   new    -> explicitly learn from scratch, even if a name match exists
    explicit = overrides["mapped"]
    explicit_new = overrides["new"]
    mapped_targets = {str(item["target_code"]) for item in explicit}
    mapped_sources = {int(item["source_class_id"]) for item in explicit}
    automatic = [
        item for item in _automatic_mapping(source_row, target_row)
        if str(item["target_code"]) not in mapped_targets | explicit_new
        and int(item["source_class_id"]) not in mapped_sources
    ]
    order = {row["code"]: row["class_id"] for row in target_row["classes"]}
    chosen = sorted([*automatic, *explicit], key=lambda item: order[str(item["target_code"])])
    resolved = _resolve_strategy(
        requested=requested, mappings=chosen, source=source_row, target=target_row)

    mapping_by_target = {str(item["target_code"]): item for item in chosen}
    used_sources = {int(item["source_class_id"]) for item in chosen} if resolved in {
        "full_inherit", "mapped_transfer"} else set()
    class_rows: list[dict[str, Any]] = []
    for target_class in target_row["classes"]:
        item = mapping_by_target.get(target_class["code"])
        if resolved in {"reset_class_outputs", "scratch"} or item is None:
            explicit_decision = target_class["code"] in explicit_new
            class_rows.append({
                "target_class_id": target_class["class_id"],
                "target_code": target_class["code"],
                "target_output_name": target_class["output_name"],
                "source_class_id": None,
                "source_name": None,
                "match_kind": None,
                "status": STATUS_RESET if resolved == "reset_class_outputs" else STATUS_NEW,
                "decision": (
                    "reset" if resolved == "reset_class_outputs"
                    else "new" if explicit_decision else "unmatched"
                ),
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
            "decision": "manual" if item["match_kind"] == MATCH_MANUAL else "automatic",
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
        "explicit_new_target_codes": sorted(explicit_new),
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


class TransferInitializationError(RuntimeError):
    """Model initialization or its stored receipt cannot be trusted."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(str(message))
        self.code = str(code)


def receipt_digest(receipt: Mapping[str, Any]) -> str:
    """Deterministic digest of a stored initialization receipt."""
    payload = {key: value for key, value in dict(receipt).items() if key != "receipt_digest"}
    return hashlib.sha256(json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str,
    ).encode("utf-8")).hexdigest()


RECEIPT_STATUS_VERIFIED = "verified"
RECEIPT_STATUS_FAILED = "failed"


TRANSFER_CONTRACT_DECISION_HISTORICAL = "historical"
TRANSFER_CONTRACT_DECISION_MANAGED = "managed"
TRANSFER_CONTRACT_DECISION_MISSING = "managed_missing"
TRANSFER_CONTRACT_DECISION_CORRUPT = "managed_corrupt"
TRANSFER_CONTRACT_DECISION_PAYLOAD_UNAVAILABLE = "payload_unavailable"


def transfer_contract_decision(
    payload: Mapping[str, Any] | None,
    plan_artifact: Mapping[str, Any] | None = None,
    *,
    payload_readable: bool = True,
) -> dict[str, Any]:
    """Decide one task's initialization contract from its *frozen payload*.

    A task's plan requirement is a business fact written when the task was frozen
    (``label_contract.transfer_plan`` / ``transfer_plan_digest``), not the mere
    presence of a JSON file. That distinction is what keeps a genuinely historic
    task compatible while a managed task with a missing, unreadable or inconsistent
    plan is refused instead of silently treated as history.

    ``payload_readable=False`` marks a payload that could not be read at all: a
    training task always has one, so failing to read it is an evidence error, never
    proof of a historic contract.
    """
    if not isinstance(payload, Mapping) and not payload_readable:
        return {"status": TRANSFER_CONTRACT_DECISION_PAYLOAD_UNAVAILABLE,
                "code": "TRAINING_PAYLOAD_UNAVAILABLE",
                "message": "训练任务的冻结输入无法读取，不能据此认定历史任务"}
    contract = (payload or {}).get("label_contract") if isinstance(payload, Mapping) else None
    contract = contract if isinstance(contract, Mapping) else {}
    claimed_plan = contract.get("transfer_plan")
    claimed_digest = str(contract.get("transfer_plan_digest") or "").strip()
    if isinstance(claimed_plan, Mapping) and claimed_plan:
        try:
            verified = verify_plan(claimed_plan)
        except TransferPlanError as error:
            return {"status": TRANSFER_CONTRACT_DECISION_CORRUPT,
                    "code": "TRANSFER_PLAN_INCONSISTENT",
                    "detail": error.code, "message": str(error)}
        # A frozen payload may not carry a complete plan and a different declared
        # digest: one of the two is wrong and neither may be silently preferred.
        if claimed_digest and str(verified.get("plan_digest") or "") != claimed_digest:
            return {"status": TRANSFER_CONTRACT_DECISION_CORRUPT,
                    "code": "TRANSFER_PLAN_IDENTITY_MISMATCH",
                    "detail": claimed_digest,
                    "message": "冻结计划摘要与声明身份不一致"}
        # The authoritative plan lives in the payload; a missing projection file is
        # irrelevant, and a proxy file may never outrank it.
        return {"status": TRANSFER_CONTRACT_DECISION_MANAGED,
                "plan": verified, "source": "frozen_payload"}
    if claimed_digest:
        # The payload declares a managed contract but its plan body is absent: the
        # artifact may still carry it, and if it does not the task is C, not A.
        artifact = plan_artifact if isinstance(plan_artifact, Mapping) else None
        if not artifact:
            return {"status": TRANSFER_CONTRACT_DECISION_MISSING,
                    "code": "TRANSFER_PLAN_MISSING",
                    "detail": claimed_digest,
                    "message": "受管训练任务的冻结计划缺失"}
        try:
            verified = verify_plan(artifact)
        except TransferPlanError as error:
            return {"status": TRANSFER_CONTRACT_DECISION_CORRUPT,
                    "code": "TRANSFER_PLAN_CORRUPT",
                    "detail": error.code, "message": str(error)}
        if str(verified.get("plan_digest") or "") != claimed_digest:
            return {"status": TRANSFER_CONTRACT_DECISION_CORRUPT,
                    "code": "TRANSFER_PLAN_IDENTITY_MISMATCH",
                    "detail": claimed_digest,
                    "message": "计划投影与冻结身份不一致"}
        return {"status": TRANSFER_CONTRACT_DECISION_MANAGED,
                "plan": verified, "source": "artifact"}
    if isinstance(plan_artifact, Mapping) and plan_artifact:
        # No frozen claim but a plan artifact exists: still managed evidence, and a
        # corrupt artifact may not be downgraded to a historic task.
        try:
            return {"status": TRANSFER_CONTRACT_DECISION_MANAGED,
                    "plan": verify_plan(plan_artifact), "source": "artifact"}
        except TransferPlanError as error:
            return {"status": TRANSFER_CONTRACT_DECISION_CORRUPT,
                    "code": "TRANSFER_PLAN_CORRUPT",
                    "detail": error.code, "message": str(error)}
    return {"status": TRANSFER_CONTRACT_DECISION_HISTORICAL}


def verify_initialization_receipt(
    receipt: Mapping[str, Any],
    *,
    task_id: str = "",
    plan: Mapping[str, Any] | None = None,
    source_sha256: str = "",
    execution_attempt: int | None = None,
    execution_generation: int | None = None,
    require_attempt: bool = False,
) -> dict[str, Any]:
    """Re-verify a stored initialization receipt against its own evidence.

    This is pure JSON (no Torch) so the Web query owner can use it. A receipt is
    never trusted because it says ``status == "verified"``: its digest must match
    its content, its task/attempt/generation binding must match the caller, and -
    when the frozen plan is available - the plan digest, source digest, class
    coverage, strategy and per-class decisions must agree with that plan.

    ``require_attempt`` is the managed-task contract: a receipt that does not name
    the execution attempt it belongs to cannot prove which run produced it, so it
    is not acceptable evidence for a newly managed task (historical receipts stay
    readable through the historical path).
    """
    if not isinstance(receipt, Mapping) or not receipt:
        raise TransferInitializationError(
            "TRANSFER_RECEIPT_MISSING", "缺少模型初始化回执")
    if int(receipt.get("schema_version") or 0) != RECEIPT_SCHEMA_VERSION:
        raise TransferInitializationError(
            "TRANSFER_RECEIPT_SCHEMA_UNSUPPORTED", "模型初始化回执版本不受支持")
    declared = str(receipt.get("receipt_digest") or "").strip().lower()
    if declared != receipt_digest(receipt):
        raise TransferInitializationError(
            "TRANSFER_RECEIPT_DIGEST_MISMATCH", "模型初始化回执摘要不一致")
    status = str(receipt.get("status") or "")
    if status != RECEIPT_STATUS_VERIFIED:
        raise TransferInitializationError(
            "TRANSFER_RECEIPT_NOT_VERIFIED", "模型初始化回执不是核验通过状态")
    verification = receipt.get("verification")
    if not isinstance(verification, Mapping) or verification.get("verified") is not True:
        raise TransferInitializationError(
            "TRANSFER_RECEIPT_NOT_VERIFIED", "模型初始化回执缺少真实验证结论")
    receipt_task = str(receipt.get("task_id") or "").strip()
    expected_task = str(task_id or "").strip()
    if expected_task and receipt_task != expected_task:
        raise TransferInitializationError(
            "TRANSFER_RECEIPT_TASK_MISMATCH", "模型初始化回执不属于当前训练任务")
    stored_attempt = receipt.get("execution_attempt")
    if execution_attempt is not None:
        if stored_attempt is None:
            if require_attempt:
                raise TransferInitializationError(
                    "TRANSFER_RECEIPT_ATTEMPT_MISSING",
                    "模型初始化回执没有绑定执行尝试，不能作为本次初始化证据")
        elif int(stored_attempt) != int(execution_attempt):
            raise TransferInitializationError(
                "TRANSFER_RECEIPT_ATTEMPT_MISMATCH", "模型初始化回执不属于当前执行尝试")
    elif require_attempt and stored_attempt is None:
        raise TransferInitializationError(
            "TRANSFER_RECEIPT_ATTEMPT_MISSING",
            "模型初始化回执没有绑定执行尝试，不能作为本次初始化证据")
    if execution_generation is not None:
        stored_generation = receipt.get("execution_generation")
        if stored_generation is None:
            raise TransferInitializationError(
                "TRANSFER_RECEIPT_GENERATION_MISSING",
                "模型初始化回执没有绑定远程执行代次，不能作为本次远程证据")
        if int(stored_generation) != int(execution_generation):
            raise TransferInitializationError(
                "TRANSFER_RECEIPT_GENERATION_MISMATCH",
                "模型初始化回执属于其他远程执行代次")
    classes = [row for row in (receipt.get("class_results") or ()) if isinstance(row, Mapping)]
    target_nc = int(receipt.get("target_nc") or -1)
    if target_nc < 0 or [int(row.get("target_class_id", -1)) for row in classes] != list(
            range(target_nc)):
        raise TransferInitializationError(
            "TRANSFER_RECEIPT_TARGET_INVALID", "模型初始化回执的目标类别覆盖不完整")
    if source_sha256 and str(receipt.get("source_sha256") or "").strip().lower() != str(
            source_sha256).strip().lower():
        raise TransferInitializationError(
            "TRANSFER_RECEIPT_SOURCE_MISMATCH", "模型初始化回执的来源权重与任务不一致")
    if plan is not None:
        verified_plan = verify_plan(plan)
        if str(receipt.get("plan_digest") or "") != str(verified_plan.get("plan_digest") or ""):
            raise TransferInitializationError(
                "TRANSFER_RECEIPT_PLAN_MISMATCH", "模型初始化回执与冻结迁移计划不一致")
        if int(receipt.get("source_nc") or -1) != int(
                (verified_plan.get("source") or {}).get("nc") or -1):
            raise TransferInitializationError(
                "TRANSFER_RECEIPT_PLAN_MISMATCH", "回执的来源类别数与冻结计划不一致")
        if target_nc != int((verified_plan.get("target") or {}).get("nc") or -1):
            raise TransferInitializationError(
                "TRANSFER_RECEIPT_PLAN_MISMATCH", "回执的目标类别数与冻结计划不一致")
        plan_rows = {int(row["target_class_id"]): row
                     for row in verified_plan.get("classes") or ()}
        for row in classes:
            plan_row = plan_rows.get(int(row["target_class_id"]))
            if plan_row is None:
                raise TransferInitializationError(
                    "TRANSFER_RECEIPT_PLAN_MISMATCH", "回执类别不在冻结迁移计划内")
            if str(row.get("target_code") or "") != str(plan_row.get("target_code") or ""):
                raise TransferInitializationError(
                    "TRANSFER_RECEIPT_PLAN_MISMATCH", "回执目标标签与冻结计划不一致")
            planned_source = plan_row.get("source_class_id")
            if planned_source is None:
                if row.get("source_class_id") is not None:
                    raise TransferInitializationError(
                        "TRANSFER_RECEIPT_PLAN_MISMATCH", "冻结计划未映射的类别携带了来源身份")
            elif row.get("source_class_id") is None or int(
                    row.get("source_class_id")) != int(planned_source):
                raise TransferInitializationError(
                    "TRANSFER_RECEIPT_PLAN_MISMATCH", "回执的来源类别与冻结计划不一致")
        # Strategy and per-branch results must agree with the plan. A receipt may
        # not claim a full inheritance while its rows say "newly initialized", and
        # an explicitly new class may not carry an inherited result.
        resolved_strategy = str(verified_plan.get("resolved_strategy") or "")
        if str(receipt.get("resolved_strategy") or "") != resolved_strategy:
            raise TransferInitializationError(
                "TRANSFER_RECEIPT_STRATEGY_MISMATCH", "回执的初始化策略与冻结计划不一致")
        actual_strategy = str(receipt.get("actual_strategy") or resolved_strategy)
        if actual_strategy not in {"full_inherit", "mapped_transfer",
                                   "reset_class_outputs", "scratch"}:
            raise TransferInitializationError(
                "TRANSFER_RECEIPT_STRATEGY_MISMATCH", "回执的实际初始化策略无效")
        inherited_result = str(receipt.get("generic_transfer", {}).get("result") or "")
        del inherited_result  # generic transfer is reported separately, not per class
        for row in classes:
            plan_row = plan_rows[int(row["target_class_id"])]
            result = str(row.get("result") or "")
            if result not in {"FULL_ROW", "BIAS_ONLY", "NOT_COMPATIBLE",
                              "NEW_INITIALIZED"}:
                raise TransferInitializationError(
                    "TRANSFER_RECEIPT_CLASS_RESULT_INVALID",
                    "回执包含未定义的分类分支结果")
            planned_mapped = plan_row.get("source_class_id") is not None
            if not planned_mapped:
                if result != "NEW_INITIALIZED":
                    raise TransferInitializationError(
                        "TRANSFER_RECEIPT_CLASS_RESULT_INVALID",
                        "冻结计划未映射的类别必须保持新初始化")
                continue
            if result == "NEW_INITIALIZED":
                raise TransferInitializationError(
                    "TRANSFER_RECEIPT_CLASS_RESULT_INVALID",
                    "已映射类别没有实际迁移结果，不能据此宣称继承成功")
            if actual_strategy == "full_inherit" and result != "FULL_ROW":
                raise TransferInitializationError(
                    "TRANSFER_RECEIPT_STRATEGY_MISMATCH",
                    "完整继承策略下存在未完整迁移的类别")
        if actual_strategy in {"reset_class_outputs", "scratch"} and any(
                str(row.get("result") or "") != "NEW_INITIALIZED" for row in classes):
            raise TransferInitializationError(
                "TRANSFER_RECEIPT_STRATEGY_MISMATCH",
                "重置或从零策略下不得存在继承的类别结果")
    return dict(receipt)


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
    # Declared coverage must agree with the rows: a plan cannot claim one set of
    # decisions in its summary and another in its class table.
    mappings = [row for row in (plan.get("mappings") or ()) if isinstance(row, Mapping)]
    mapped_rows = [row for row in classes if str(row.get("status")) == STATUS_MAPPED]
    mapping_targets = {str(row.get("target_code")) for row in mappings}
    row_targets = {str(row.get("target_code")) for row in mapped_rows}
    if mapping_targets != row_targets or len(mappings) != len(mapped_rows):
        raise TransferPlanError(
            "TRANSFER_PLAN_MAPPING_INVALID", "模型迁移计划的映射表与类别结果不一致")
    if len({str(row.get("target_code")) for row in mappings}) != len(mappings):
        raise TransferPlanError(
            "TRANSFER_PLAN_MAPPING_INVALID", "模型迁移计划存在重复目标映射")
    if len({int(row.get("source_class_id", -1)) for row in mappings}) != len(mappings):
        raise TransferPlanError(
            "TRANSFER_PLAN_MAPPING_INVALID", "模型迁移计划存在重复来源映射")
    declared_new = {int(value) for value in plan.get("new_target_class_ids") or ()}
    actual_new = {int(row["target_class_id"]) for row in classes
                  if str(row.get("status")) != STATUS_MAPPED}
    if declared_new != actual_new:
        raise TransferPlanError(
            "TRANSFER_PLAN_TARGET_INVALID", "模型迁移计划的新初始化类别清单与类别结果不一致")
    ignored = {int(value) for value in plan.get("ignored_source_class_ids") or ()}
    used = {int(row.get("source_class_id", -1)) for row in mappings}
    if not ignored <= source_ids or ignored & used:
        raise TransferPlanError(
            "TRANSFER_PLAN_MAPPING_INVALID", "模型迁移计划的未使用来源类别清单不成立")
    if resolved == "full_inherit":
        if (len(mapped_rows) != len(classes) or len(mappings) != int(target.get("nc") or 0)
                or len(source_ids) != len(classes)):
            raise TransferPlanError(
                "TRANSFER_PLAN_STRATEGY_UNSUPPORTED", "完整继承计划并未覆盖全部来源与目标类别")
    elif resolved in {"reset_class_outputs", "scratch"}:
        if mapped_rows or mappings:
            raise TransferPlanError(
                "TRANSFER_PLAN_STRATEGY_UNSUPPORTED", "重置或从零计划不得携带继承类别")
    elif resolved == "mapped_transfer" and not mappings:
        raise TransferPlanError(
            "TRANSFER_PLAN_STRATEGY_UNSUPPORTED", "智能迁移计划没有任何可继承类别")
    explicit_new = {str(value) for value in plan.get("explicit_new_target_codes") or ()}
    if not explicit_new <= {str(row.get("target_code")) for row in classes}:
        raise TransferPlanError(
            "TRANSFER_PLAN_TARGET_INVALID", "模型迁移计划的明确新初始化类别不在目标类别内")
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
