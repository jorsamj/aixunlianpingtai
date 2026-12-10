"""Read-only model-initialization preview (MT-05 server contract).

One job: given the training form's current source model and target label codes,
return the same immutable transfer plan the creation request would freeze. It
never creates a task, never touches materials/GT, never loads a checkpoint into
Torch and never runs inference - the plan owner is pure business data.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from fastapi import APIRouter, HTTPException


@dataclass(frozen=True)
class TrainingTransferDependencies:
    """Collaborators resolved at use time so tests can replace the data root."""

    data_dir: Callable[[], Path]
    project_dir: Callable[[str], Path]
    algorithm: Callable[[str, str], Mapping[str, Any] | None]
    label_contract: Callable[..., Mapping[str, Any]]
    #: Resolve a client source reference (``asset:<id>``) to the registered asset
    #: row. The contract owner needs the real checkpoint path to bind its digest.
    source_asset: Callable[[Path, str], Mapping[str, Any] | None]


def _codes(value: str) -> list[str]:
    return [item.strip() for item in str(value or "").split(",") if item.strip()]


def _plan_preview(
    dependencies: "TrainingTransferDependencies",
    project_id: str,
    algorithm_id: str,
    *,
    model: str,
    train_labels: str,
    base_version_id: str,
    transfer_strategy: str,
    framework: str,
    mappings: Any = None,
    advanced_label_config: Any = None,
    pretrained: bool = True,
) -> dict[str, Any]:
    """One implementation for the form preview and the mapping editor."""
    algorithm = dependencies.algorithm(project_id, algorithm_id)
    if algorithm is None:
        raise HTTPException(status_code=404, detail="训练算法不存在或已被删除")
    strategy = str(transfer_strategy or "auto").strip().lower() or "auto"
    if strategy not in {"auto", "reset_class_outputs", "scratch"}:
        raise HTTPException(status_code=422, detail="不支持的模型初始化策略")
    if not str(model or "").strip():
        return {"ok": True, "preview": None, "reason": "SOURCE_MODEL_REQUIRED"}
    payload: dict[str, Any] = {
        "framework": str(framework or "ultralytics"),
        "model": str(model).strip(),
        "train_labels": _codes(train_labels),
        "base_version_id": str(base_version_id or "").strip(),
        "transfer_strategy": strategy,
        "pretrained": pretrained,
    }
    if advanced_label_config is not None:
        payload["advanced_label_config"] = advanced_label_config
    if mappings is not None:
        if not isinstance(mappings, (list, tuple)):
            raise HTTPException(status_code=422, detail="类别映射格式无效")
        payload["base_label_mapping"] = [
            dict(row) for row in mappings if isinstance(row, Mapping)
        ]
    reference = str(payload["model"])
    if reference.startswith("asset:"):
        asset = dependencies.source_asset(dependencies.data_dir(), reference[6:])
        path = str((asset or {}).get("path") or "").strip()
        if not path:
            return {"ok": True, "preview": None, "reason": "SOURCE_MODEL_UNRESOLVED"}
        payload["model"] = path
    try:
        contract = dependencies.label_contract(
            dependencies.data_dir(),
            dependencies.project_dir(project_id),
            payload,
            algorithm,
            require_positive_evidence=False,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    plan = (contract or {}).get("transfer_plan")
    if not plan:
        return {"ok": True, "preview": None, "reason": "PLAN_UNAVAILABLE"}
    return {
        "ok": True,
        "preview": contract.get("transfer_plan_preview"),
        "plan_digest": contract.get("transfer_plan_digest"),
        "policy_version": plan.get("policy_version"),
    }


def build_training_transfer_router(dependencies: TrainingTransferDependencies) -> APIRouter:
    router = APIRouter()

    @router.get("/api/v62/projects/{project_id}/algorithms/{algorithm_id}/transfer-plan")
    def training_transfer_plan(
        project_id: str,
        algorithm_id: str,
        model: str = "",
        train_labels: str = "",
        base_version_id: str = "",
        transfer_strategy: str = "auto",
        framework: str = "ultralytics",
    ):
        """Preview which classes would inherit which source rows.

        A missing plan is a normal answer (nothing verified to plan from yet), not
        an error; the client shows the legacy summary in that case.
        """
        return _plan_preview(
            dependencies, project_id, algorithm_id,
            model=model, train_labels=train_labels, base_version_id=base_version_id,
            transfer_strategy=transfer_strategy, framework=framework,
        )

    @router.post("/api/v62/projects/{project_id}/algorithms/{algorithm_id}/transfer-plan")
    def training_transfer_plan_with_mapping(project_id: str, algorithm_id: str, payload: dict):
        """Same preview, with the user's explicit class mappings applied.

        Mapping rows are validated by the formal label/plan owner, not here; a
        contract violation stays a coded 422 instead of a silent adjustment.
        """
        body = payload if isinstance(payload, dict) else {}
        labels = body.get("train_labels")
        if isinstance(labels, (list, tuple)):
            labels_value = ",".join(str(item or "").strip() for item in labels)
        else:
            labels_value = str(labels or "")
        return _plan_preview(
            dependencies, project_id, algorithm_id,
            model=str(body.get("model") or ""),
            train_labels=labels_value,
            base_version_id=str(body.get("base_version_id") or ""),
            transfer_strategy=str(body.get("transfer_strategy") or "auto"),
            framework=str(body.get("framework") or "ultralytics"),
            mappings=body.get("base_label_mapping") or [],
            advanced_label_config=body.get("advanced_label_config"),
            pretrained=body.get("pretrained") is not False,
        )

    return router


__all__ = ["TrainingTransferDependencies", "build_training_transfer_router"]
