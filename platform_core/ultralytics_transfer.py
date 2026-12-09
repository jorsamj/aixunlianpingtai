"""Verified YOLO detection weight initialization (Torch/Ultralytics owner).

This module is the single owner of "how do the source checkpoint's tensors end up
in the model that will actually be trained". It is imported only by the training
runtime (``train_worker.py`` and its tests); the Web process must never import
it, so it performs its Torch/Ultralytics imports lazily.

Contracts enforced here:

* the plan is frozen data; this module never re-derives class relationships;
* the target model is built from the source architecture with the target class
  count, then initialized by this module - the native ``model.load()`` path is
  deliberately *not* used, so no default same-shape class-output copy can run
  before or after us;
* classification output tensors are identified from the real ``Detect`` head
  structure (``cv3`` / ``one2one_cv3`` terminal convolution per scale), never by
  shape, name substring, layer index or tensor order;
* mapped classes copy their own source row only; unmapped classes keep the
  freshly constructed initialization;
* every decision is verified against the actual tensors before training starts.
"""
from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .training_transfer_plan import (
    STATUS_MAPPED,
    TransferPlanError,
    plan_digest,
    verify_plan,
)

POLICY_VERSION = "yolo_detect_transfer_v1"
RECEIPT_SCHEMA_VERSION = 1

#: Branch attributes that carry classification logits per detection scale.
CLASS_BRANCH_ATTRIBUTES = ("cv3", "one2one_cv3")

ROW_FULL = "FULL_ROW"
ROW_BIAS_ONLY = "BIAS_ONLY"
ROW_NOT_COMPATIBLE = "NOT_COMPATIBLE"
ROW_NEW_INITIALIZED = "NEW_INITIALIZED"

_ACTIVE_TRANSFER: ContextVar[dict[str, Any] | None] = ContextVar(
    "yolo_transfer_context", default=None)


class TransferInitializationError(RuntimeError):
    """The plan cannot be applied to this model without guessing."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(str(message))
        self.code = str(code)


def _require_torch():
    import torch  # noqa: F401  (only imported in the training runtime)
    import torch.nn as nn  # noqa: F401
    return torch, nn


def _detect_module_type():
    from ultralytics.nn.modules.head import Detect
    return Detect


def _detect_heads(model) -> list[tuple[str, Any]]:
    detect = _detect_module_type()
    return [(name, module) for name, module in model.named_modules()
            if isinstance(module, detect)]


def model_nc(model) -> int:
    """Class count of a detection model, read from its real Detect head."""
    heads = _detect_heads(model)
    if not heads:
        return -1
    return int(getattr(heads[0][1], "nc", -1))


def _output_conv(branch, *, nc: int, where: str):
    """The terminal Conv2d of one classification branch, structurally proven."""
    torch, nn = _require_torch()
    convs = [module for module in branch.modules() if isinstance(module, nn.Conv2d)]
    if not convs:
        raise TransferInitializationError(
            "TRANSFER_HEAD_UNSUPPORTED", f"{where} 没有可识别的分类输出卷积")
    conv = convs[-1]
    if int(conv.out_channels) != int(nc):
        raise TransferInitializationError(
            "TRANSFER_HEAD_UNSUPPORTED",
            f"{where} 的分类输出通道 {conv.out_channels} 与类别数 {nc} 不一致")
    return conv


def class_branches(model, *, nc: int) -> dict[str, dict[str, Any]]:
    """Map every classification output tensor to its real module path.

    Returns ``{branch_key: {"weight": key, "bias": key, "conv": module}}`` where
    ``branch_key`` is ``<detect_module>:<attribute>:<scale>``. A head that does
    not expose exactly one ``nc``-channel terminal convolution per scale is
    rejected instead of being reinterpreted.
    """
    names = {id(module): name for name, module in model.named_modules()}
    heads = _detect_heads(model)
    if not heads:
        raise TransferInitializationError(
            "TRANSFER_HEAD_UNSUPPORTED", "模型没有可识别的 Detect 检测头，不能执行类别迁移")
    branches: dict[str, dict[str, Any]] = {}
    for head_name, head in heads:
        found = False
        for attribute in CLASS_BRANCH_ATTRIBUTES:
            scales = getattr(head, attribute, None)
            if scales is None:
                continue
            for index, branch in enumerate(scales):
                where = f"{head_name}.{attribute}[{index}]"
                conv = _output_conv(branch, nc=nc, where=where)
                path = names.get(id(conv))
                if not path:
                    raise TransferInitializationError(
                        "TRANSFER_HEAD_UNSUPPORTED", f"{where} 的输出卷积不在模型参数树内")
                branches[f"{head_name}:{attribute}:{index}"] = {
                    "weight": f"{path}.weight",
                    "bias": f"{path}.bias",
                    "conv": conv,
                }
                found = True
        if not found:
            raise TransferInitializationError(
                "TRANSFER_HEAD_UNSUPPORTED",
                f"{head_name} 没有可识别的分类输出分支，不能执行类别迁移")
    return branches


def _structure_signature(model, branches: Mapping[str, dict[str, Any]]) -> list[str]:
    """Deterministic identity of the recognized classification structure."""
    return sorted(
        f"{key}:{tuple(branches[key]['conv'].weight.shape)}" for key in branches
    )


def _copy_generic(
    target, *, source_state: Mapping[str, Any], class_keys: set[str],
) -> dict[str, Any]:
    """Copy compatible non-class tensors; classify everything else as skipped."""
    torch, _ = _require_torch()
    copied = 0
    elements = 0
    buffer_elements = 0
    incompatible: list[str] = []
    target_state = target.state_dict()
    for key, tensor in target_state.items():
        if key in class_keys:
            # Classification outputs are handled exclusively by the class policy.
            continue
        source_tensor = source_state.get(key)
        if source_tensor is None or tuple(source_tensor.shape) != tuple(tensor.shape):
            incompatible.append(key)
            continue
        with torch.no_grad():
            tensor.copy_(source_tensor.to(dtype=tensor.dtype))
        copied += 1
        if tensor.is_floating_point():
            elements += int(tensor.numel())
        else:
            buffer_elements += int(tensor.numel())
    return {
        "copied_tensor_count": copied,
        "copied_parameter_elements": elements,
        "copied_buffer_elements": buffer_elements,
        "incompatible_tensor_count": len(incompatible),
        "incompatible_keys": incompatible[:50],
    }


def _apply_class_rows(
    target, *, source_state: Mapping[str, Any], plan: Mapping[str, Any],
    target_branches: Mapping[str, dict[str, Any]],
    source_branches: Mapping[str, dict[str, Any]],
    init_state: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Reset every class output to its initialization, then apply mapped rows."""
    torch, _ = _require_torch()
    target_state = target.state_dict()
    branch_keys = sorted(target_branches)
    source_keys = sorted(source_branches)
    if [key.split(":", 1)[1] for key in branch_keys] != [
            key.split(":", 1)[1] for key in source_keys]:
        raise TransferInitializationError(
            "TRANSFER_HEAD_MISMATCH",
            "来源与目标检测头的分类分支结构不一致，不能按类别迁移",
        )
    source_by_structure = {
        target_branches[target_key]["weight"].split(".cv3", 1)[-1]: source_key
        for target_key, source_key in zip(branch_keys, source_keys)
    }
    results: list[dict[str, Any]] = []
    for row in plan.get("classes") or ():
        target_class_id = int(row["target_class_id"])
        entry: dict[str, Any] = {
            "target_class_id": target_class_id,
            "target_code": row.get("target_code"),
            "target_output_name": row.get("target_output_name"),
            "source_class_id": row.get("source_class_id"),
            "source_name": row.get("source_name"),
            "match_kind": row.get("match_kind"),
            "status": row.get("status"),
            "result": ROW_NEW_INITIALIZED,
            "branches": [],
        }
        for target_key in branch_keys:
            target_branch = target_branches[target_key]
            suffix = target_branch["weight"].split(".cv3", 1)[-1]
            source_key = source_by_structure.get(suffix)
            source_branch = source_branches.get(source_key or "", {})
            target_weight = target_state[target_branch["weight"]]
            target_bias = target_state[target_branch["bias"]] if target_branch["bias"] in target_state else None
            init_weight = init_state[target_branch["weight"]]
            init_bias = init_state.get(target_branch["bias"])
            # Every class row starts from the freshly constructed initialization.
            with torch.no_grad():
                target_weight[target_class_id].copy_(init_weight[target_class_id])
                if target_bias is not None and init_bias is not None:
                    target_bias[target_class_id].copy_(init_bias[target_class_id])
            branch_result = {
                "branch": target_key,
                "weight_copied": False,
                "bias_copied": False,
                "reason": "",
            }
            if entry["status"] != STATUS_MAPPED or row.get("source_class_id") is None:
                branch_result["reason"] = "no_source_mapping"
                entry["branches"].append(branch_result)
                continue
            source_class_id = int(row["source_class_id"])
            source_weight = (
                source_state.get(source_branch.get("weight", ""))
                if source_branch else None
            )
            source_bias = (
                source_state.get(source_branch.get("bias", ""))
                if source_branch else None
            )
            if source_weight is None:
                branch_result["reason"] = "source_branch_missing"
            else:
                want_rows = int(source_weight.shape[0])
                if source_class_id < 0 or source_class_id >= want_rows:
                    branch_result["reason"] = "source_class_out_of_range"
                elif (tuple(source_weight.shape[1:]) == tuple(target_weight.shape[1:])
                      and target_class_id < int(target_weight.shape[0])):
                    with torch.no_grad():
                        target_weight[target_class_id].copy_(
                            source_weight[source_class_id].to(dtype=target_weight.dtype))
                    branch_result["weight_copied"] = True
                else:
                    branch_result["reason"] = "weight_header_incompatible"
            if (source_bias is not None and target_bias is not None
                    and source_class_id < int(source_bias.shape[0])
                    and target_class_id < int(target_bias.shape[0])):
                with torch.no_grad():
                    target_bias[target_class_id].copy_(
                        source_bias[source_class_id].to(dtype=target_bias.dtype))
                branch_result["bias_copied"] = True
            if branch_result["weight_copied"]:
                branch_result["reason"] = ""
                entry["result"] = ROW_FULL if branch_result["bias_copied"] else ROW_FULL
            elif branch_result["bias_copied"]:
                entry["result"] = ROW_BIAS_ONLY
            else:
                entry["result"] = ROW_NOT_COMPATIBLE
                if not branch_result["reason"]:
                    branch_result["reason"] = "no_compatible_tensor"
            entry["branches"].append(branch_result)
        results.append(entry)
    summary = {
        "mapped_class_ids": sorted(int(row["target_class_id"]) for row in results
                                   if row["status"] == STATUS_MAPPED),
        "reset_class_ids": sorted(int(row["target_class_id"]) for row in results
                                  if row["status"] != STATUS_MAPPED),
    }
    return results, summary


def _verify(
    target, *, plan: Mapping[str, Any], source_state: Mapping[str, Any],
    target_branches: Mapping[str, dict[str, Any]],
    source_branches: Mapping[str, dict[str, Any]],
    init_state: Mapping[str, Any], class_results: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Tensor-level proof, not log text: rows match exactly or they do not."""
    torch, _ = _require_torch()
    target_state = target.state_dict()
    branch_keys = sorted(target_branches)
    source_by_suffix = {
        target_branches[key]["weight"].split(".cv3", 1)[-1]: source_branches[source_key]
        for key, source_key in zip(branch_keys, sorted(source_branches))
    }
    rows_by_id = {int(row["target_class_id"]): row for row in class_results}
    mapped_ok = True
    untouched_ok = True
    for target_class_id, entry in rows_by_id.items():
        for branch in entry["branches"]:
            target_branch = target_branches[branch["branch"]]
            target_weight = target_state[target_branch["weight"]]
            if entry["status"] == STATUS_MAPPED and branch["weight_copied"]:
                source_branch = source_by_suffix[
                    target_branch["weight"].split(".cv3", 1)[-1]]
                source_weight = source_state[source_branch["weight"]]
                source_row = source_weight[int(entry["source_class_id"])].to(
                    dtype=target_weight.dtype)
                if not torch.equal(target_weight[target_class_id], source_row):
                    mapped_ok = False
            if entry["status"] != STATUS_MAPPED or not branch["weight_copied"]:
                init_row = init_state[target_branch["weight"]][target_class_id]
                if not torch.equal(target_weight[target_class_id], init_row):
                    untouched_ok = False
    target_nc = int((plan.get("target") or {}).get("nc") or 0)
    names = getattr(target, "names", {}) or {}
    name_rows = [str(names.get(index) or "") for index in range(target_nc)]
    expected_names = [
        str(row.get("output_name") or row.get("code") or "")
        for row in sorted((plan.get("target") or {}).get("classes") or (),
                          key=lambda item: int(item["class_id"]))
    ]
    schema_ok = bool(name_rows) and [name for name in name_rows if name] == expected_names
    nc_ok = model_nc(target) == target_nc and all(
        int(branch["conv"].out_channels) == target_nc for branch in target_branches.values())
    return {
        "mapped_rows_verified": bool(mapped_ok),
        "new_rows_untouched": bool(untouched_ok),
        "target_schema_verified": bool(schema_ok),
        "target_nc_verified": bool(nc_ok),
        "verified": bool(mapped_ok and untouched_ok and schema_ok and nc_ok),
        "expected_names": expected_names,
        "actual_names": name_rows,
    }


def initialize_target_model(
    target,
    *,
    source,
    plan: Mapping[str, Any],
    context: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Apply the frozen plan to a freshly constructed target model.

    ``source`` may be a module (what Ultralytics passes to ``get_model``) or a
    state dict. The source object is never modified.
    """
    torch, _ = _require_torch()
    verified = verify_plan(plan)
    # The initialized model must carry the frozen target output order; the
    # trainer's dataset attributes are checked against this same order.
    target.names = {
        int(row["class_id"]): str(row.get("output_name") or row.get("code") or "")
        for row in (verified.get("target") or {}).get("classes") or ()
    }
    source_state = (
        {key: value.detach() for key, value in source.state_dict().items()}
        if hasattr(source, "state_dict") else dict(source)
    )
    target_nc = int((verified.get("target") or {}).get("nc") or 0)
    source_meta = verified.get("source") or {}
    source_nc = int(source_meta.get("nc") or 0)
    target_branches = class_branches(target, nc=target_nc)
    source_branches = class_branches_for_state(source, nc=source_nc, state=source_state)
    class_keys = {key for branch in target_branches.values()
                  for key in (branch["weight"], branch["bias"]) if key}
    init_state = {
        key: target.state_dict()[key].detach().clone() for key in class_keys
        if key in target.state_dict()
    }
    resolved = str(verified.get("resolved_strategy") or "")
    generic = {"copied_tensor_count": 0, "copied_parameter_elements": 0,
               "copied_buffer_elements": 0, "incompatible_tensor_count": 0,
               "incompatible_keys": []}
    class_results: list[dict[str, Any]] = []
    if resolved != "scratch":
        generic = _copy_generic(target, source_state=source_state, class_keys=class_keys)
        class_results, _summary = _apply_class_rows(
            target, source_state=source_state, plan=verified,
            target_branches=target_branches, source_branches=source_branches,
            init_state=init_state,
        )
    else:
        class_results = [{
            "target_class_id": int(row["target_class_id"]),
            "target_code": row.get("target_code"),
            "target_output_name": row.get("target_output_name"),
            "source_class_id": None, "source_name": None, "match_kind": None,
            "status": row.get("status"), "result": ROW_NEW_INITIALIZED,
            "branches": [{"branch": key, "weight_copied": False, "bias_copied": False,
                          "reason": "scratch_strategy"} for key in sorted(target_branches)],
        } for row in verified.get("classes") or ()]
    verification = _verify(
        target, plan=verified, source_state=source_state,
        target_branches=target_branches, source_branches=source_branches,
        init_state=init_state, class_results=class_results,
    )
    actual = resolved
    if resolved == "full_inherit" and (
            not verification["verified"]
            or any(row["result"] != ROW_FULL for row in class_results)):
        actual = "mapped_transfer"
    receipt = {
        "schema_version": RECEIPT_SCHEMA_VERSION,
        "policy_version": POLICY_VERSION,
        "task_id": str((context or {}).get("task_id") or ""),
        "plan_digest": verified["plan_digest"],
        "source_sha256": str(source_meta.get("sha256") or ""),
        "framework": "ultralytics",
        "framework_version": _framework_version(),
        "requested_strategy": verified.get("requested_strategy"),
        "resolved_strategy": resolved,
        "actual_strategy": actual,
        "source_kind": source_meta.get("kind"),
        "source_nc": source_nc,
        "target_nc": target_nc,
        "status": "verified" if verification["verified"] else "failed",
        "generic_transfer": generic,
        "class_results": class_results,
        "verification": verification,
        "classification_branches": sorted(target_branches),
        "structure_signature": _structure_signature(target, target_branches),
    }
    receipt["receipt_digest"] = _receipt_digest(receipt)
    if not verification["verified"]:
        raise TransferInitializationError(
            "TRANSFER_INITIALIZATION_UNVERIFIED",
            "模型初始化结果核验失败，已阻止训练开始："
            + json.dumps({key: value for key, value in verification.items()
                          if isinstance(value, bool) and not value}, ensure_ascii=False),
        )
    return receipt


def class_branches_for_state(source, *, nc: int, state: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Branch layout of the source model; shape-checked against its state dict."""
    if not hasattr(source, "named_modules"):
        raise TransferInitializationError(
            "TRANSFER_SOURCE_UNSUPPORTED", "来源权重不是可识别的检测模型")
    branches = class_branches(source, nc=nc)
    for branch in branches.values():
        if branch["weight"] not in state:
            raise TransferInitializationError(
                "TRANSFER_SOURCE_UNSUPPORTED", "来源权重缺少分类输出参数")
    return branches


def _framework_version() -> str:
    try:
        import ultralytics
        return str(getattr(ultralytics, "__version__", "") or "")
    except Exception:  # pragma: no cover - version is evidence, not a gate
        return "unknown"


def verify_initialization_receipt(
    receipt: Mapping[str, Any],
    *,
    task_id: str = "",
    plan: Mapping[str, Any] | None = None,
    source_sha256: str = "",
) -> dict[str, Any]:
    """Re-verify a stored initialization receipt against its own evidence.

    ``status == "verified"`` alone never proves anything: the receipt digest must
    match its own content, the ids/counts must agree with the receipt body, and -
    when the frozen plan is available - the plan digest, source digest, class
    coverage and per-class decisions must agree with that plan.
    """
    if not isinstance(receipt, Mapping) or not receipt:
        raise TransferInitializationError(
            "TRANSFER_RECEIPT_MISSING", "缺少模型初始化回执")
    if int(receipt.get("schema_version") or 0) != RECEIPT_SCHEMA_VERSION:
        raise TransferInitializationError(
            "TRANSFER_RECEIPT_SCHEMA_UNSUPPORTED", "模型初始化回执版本不受支持")
    declared = str(receipt.get("receipt_digest") or "").strip().lower()
    if declared != _receipt_digest(receipt):
        raise TransferInitializationError(
            "TRANSFER_RECEIPT_DIGEST_MISMATCH", "模型初始化回执摘要不一致")
    status = str(receipt.get("status") or "")
    if status != "verified":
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
            elif int(row.get("source_class_id", -1)) != int(planned_source):
                raise TransferInitializationError(
                    "TRANSFER_RECEIPT_PLAN_MISMATCH", "回执的来源类别与冻结计划不一致")
    return dict(receipt)


def _receipt_digest(receipt: Mapping[str, Any]) -> str:
    payload = {key: value for key, value in dict(receipt).items() if key != "receipt_digest"}
    return hashlib.sha256(json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str,
    ).encode("utf-8")).hexdigest()


def load_plan_file(path: str | Path) -> dict[str, Any]:
    """Read and integrity-check a frozen plan file from the task artifact root."""
    text = Path(path).read_text(encoding="utf-8")
    try:
        plan = json.loads(text)
    except ValueError as error:
        raise TransferInitializationError(
            "TRANSFER_PLAN_UNREADABLE", "模型迁移计划文件不是合法 JSON") from error
    return verify_plan(plan)


@contextmanager
def transfer_context(*, plan: Mapping[str, Any], task_id: str = "", on_receipt=None):
    """Bind one frozen plan to the training run that is about to start."""
    token = _ACTIVE_TRANSFER.set({
        "plan": dict(plan), "task_id": str(task_id or ""), "on_receipt": on_receipt,
        "receipt": None,
    })
    try:
        yield
    finally:
        _ACTIVE_TRANSFER.reset(token)


def current_transfer() -> dict[str, Any] | None:
    return _ACTIVE_TRANSFER.get()


def _trainer_class():
    """Build (once) the DetectionTrainer subclass used for managed transfer."""
    cached = globals().get("_TRANSFER_TRAINER_CLASS")
    if cached is not None:
        return cached
    from ultralytics.models.yolo.detect.train import DetectionTrainer
    from ultralytics.nn.tasks import DetectionModel
    from ultralytics.utils import RANK

    class TransferDetectionTrainer(DetectionTrainer):
        """DetectionTrainer whose model initialization is owned by this module.

        ``get_model`` is the exact hook Ultralytics calls before the optimizer,
        EMA or the first batch exist, so the verified initialization always
        happens before training can start.
        """

        def get_model(self, cfg=None, weights=None, verbose: bool = True):
            context = current_transfer()
            if context is None:
                # Every non-managed flow keeps the native behaviour untouched.
                return super().get_model(cfg=cfg, weights=weights, verbose=verbose)
            plan = context["plan"]
            target_nc = int((plan.get("target") or {}).get("nc") or 0)
            data_nc = int(self.data["nc"])
            if data_nc != target_nc:
                raise TransferInitializationError(
                    "TRANSFER_PLAN_DATA_MISMATCH",
                    f"数据集类别数 {data_nc} 与冻结迁移计划 {target_nc} 不一致",
                )
            expected_names = [
                str(row.get("output_name") or row.get("code") or "")
                for row in sorted((plan.get("target") or {}).get("classes") or (),
                                  key=lambda item: int(item["class_id"]))
            ]
            dataset_names = self.data.get("names") or {}
            actual_names = [str(dataset_names.get(index) or "") for index in range(target_nc)]
            if [name for name in actual_names if name] != expected_names:
                raise TransferInitializationError(
                    "TRANSFER_PLAN_DATA_MISMATCH",
                    "数据集的类别名称顺序与冻结迁移计划不一致，拒绝初始化",
                )
            model = self.set_model_names_for_load(
                DetectionModel(cfg, nc=data_nc, ch=self.data["channels"],
                               verbose=verbose and RANK == -1))
            if str(plan.get("resolved_strategy") or "") == "scratch":
                receipt = initialize_target_model(model, source={}, plan=plan,
                                                  context={"task_id": context["task_id"]})
            else:
                if weights is None:
                    raise TransferInitializationError(
                        "TRANSFER_SOURCE_WEIGHTS_MISSING",
                        "冻结迁移计划要求继承来源权重，但训练器没有可用的来源模型",
                    )
                receipt = initialize_target_model(model, source=weights, plan=plan,
                                                  context={"task_id": context["task_id"]})
            context["receipt"] = receipt
            writer = context.get("on_receipt")
            if callable(writer):
                writer(receipt)
            return model

    globals()["_TRANSFER_TRAINER_CLASS"] = TransferDetectionTrainer
    return TransferDetectionTrainer


def trainer_class():
    """Public accessor used by the training worker."""
    return _trainer_class()


__all__ = [
    "CLASS_BRANCH_ATTRIBUTES",
    "POLICY_VERSION",
    "RECEIPT_SCHEMA_VERSION",
    "ROW_BIAS_ONLY",
    "ROW_FULL",
    "ROW_NEW_INITIALIZED",
    "ROW_NOT_COMPATIBLE",
    "TransferInitializationError",
    "class_branches",
    "current_transfer",
    "initialize_target_model",
    "load_plan_file",
    "plan_digest",
    "trainer_class",
    "transfer_context",
    "verify_initialization_receipt",
]
