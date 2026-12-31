"""Read-only previews for training setup and reusable benchmark verification."""
from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException

from .algorithms import resolve_current_version_id
from .annotation_repository import AnnotationRepository
from .errors import PlatformError
from .material_repository import open_material_repository
from .training_evaluation import build_evaluation_benchmark_scope
from .training_label_tasks import inherited_training_label_preview


def resolve_training_reusable_benchmark(
    project_directory: Callable[[], Path],
    read_json: Callable[[Path, Any], Any],
    asset_algorithm: Optional[Dict[str, Any]],
    source_version_id: str = "",
    observed_scope_id: str = "",
) -> Optional[Dict[str, Any]]:
    requested_version = str(source_version_id or "").strip()
    requested_scope = str(observed_scope_id or "").strip().lower()
    if not requested_version and not requested_scope:
        return None
    if not requested_version or not requested_scope:
        raise HTTPException(
            status_code=409,
            detail="复用评测基准需要同时提交来源版本和已观察到的 Benchmark Scope，请刷新训练配置后重试",
        )
    if not re.fullmatch(r"[0-9a-f]{64}", requested_scope):
        raise HTTPException(status_code=409, detail="Benchmark Scope 身份无效，请刷新训练配置后重试")
    if not isinstance(asset_algorithm, dict):
        raise HTTPException(status_code=409, detail="评测基准所属算法不存在")

    try:
        current_version_id = str(resolve_current_version_id(asset_algorithm) or "")
    except PlatformError as error:
        raise HTTPException(status_code=409, detail=error.detail or error.message) from error
    if not current_version_id or requested_version != current_version_id:
        raise HTTPException(
            status_code=409,
            detail="算法当前版本已变化，不能继续复用旧版本评测基准，请刷新训练配置后重试",
        )
    version = next(
        (
            row for row in list(asset_algorithm.get("versions") or [])
            if str(row.get("id") or row.get("version_id") or "").strip() == current_version_id
        ),
        None,
    )
    evaluation = version.get("evaluation") if isinstance(version, dict) else None
    evaluation = evaluation if isinstance(evaluation, dict) else {}
    if evaluation.get('historical_independence') in {'assumed_unseen', 'known_exposed', 'unavailable'}:
        raise HTTPException(
            status_code=409,
            detail='来源版本 Test 历史独立性尚未严格核验，不能复用为固定 Benchmark',
        )
    if str(evaluation.get("status") or "").strip().lower() != "succeeded":
        raise HTTPException(status_code=409, detail="当前算法版本没有成功的独立评测，无法复用评测基准")
    scope = evaluation.get("benchmark_scope")
    scope = scope if isinstance(scope, dict) else {}
    scope_id = str(scope.get("scope_id") or "").strip().lower()
    if scope.get("binding_level") != "bundle_verified" or not re.fullmatch(r"[0-9a-f]{64}", scope_id):
        raise HTTPException(
            status_code=409,
            detail="当前算法版本缺少已校验 Test Bundle 的 Benchmark Scope，只能做描述性对比",
        )
    if scope_id != requested_scope:
        raise HTTPException(status_code=409, detail="Benchmark Scope 已变化，请刷新训练配置后重新确认")

    snapshot_id = str(evaluation.get("snapshot_id") or version.get("snapshot_id") or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", snapshot_id):
        raise HTTPException(status_code=409, detail="评测基准缺少有效训练 Snapshot")
    project = project_directory()
    snapshot_path = project / "snapshots" / f"{snapshot_id}.json"
    if not snapshot_path.is_file():
        raise HTTPException(status_code=409, detail="评测基准对应的训练 Snapshot 已不存在")
    snapshot = read_json(snapshot_path, {})
    if not isinstance(snapshot, dict) or str(snapshot.get("snapshot_id") or "").lower() != snapshot_id:
        raise HTTPException(status_code=409, detail="评测基准 Snapshot 身份不一致")

    try:
        snapshot_scope = build_evaluation_benchmark_scope(snapshot)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    for key in ("test_image_count", "content_digest", "ground_truth_digest", "label_schema_digest"):
        if str(scope.get(key) or "") != str(snapshot_scope.get(key) or ""):
            raise HTTPException(
                status_code=409,
                detail="已归档 Benchmark Scope 与 Snapshot truth 不一致，不能复用",
            )

    raw_ids = snapshot.get("test_image_ids")
    if raw_ids is None and isinstance(snapshot.get("ids"), dict):
        raw_ids = snapshot["ids"].get("test")
    test_ids = tuple(
        dict.fromkeys(
            str(value or "").strip()
            for value in list(raw_ids or [])
            if str(value or "").strip()
        )
    )
    if not test_ids or len(test_ids) != int(scope.get("test_image_count") or 0):
        raise HTTPException(status_code=409, detail="评测基准试验素材清单不完整")

    records = {
        str(row.get("image_id") or ""): row
        for row in list(snapshot.get("images") or [])
        if isinstance(row, dict) and str(row.get("image_id") or "")
    }
    materials = open_material_repository(project)
    material_rows = materials.get_many(test_ids)
    material_by_id = {
        str(row.get("id") or ""): row
        for row in material_rows
        if str(row.get("id") or "")
    }
    annotations = AnnotationRepository(project).get_many(test_ids)
    for image_id in test_ids:
        frozen = records.get(image_id)
        material = material_by_id.get(image_id)
        annotation = annotations.get(image_id) or {}
        if frozen is None or material is None:
            raise HTTPException(
                status_code=409,
                detail=f"评测基准素材 {image_id} 已不存在，请重新建立基准",
            )
        if str(material.get("content_sha256") or "").lower() != str(
            frozen.get("content_sha256") or ""
        ).lower():
            raise HTTPException(
                status_code=409,
                detail=f"评测基准素材 {image_id} 内容已变化，请重新评测后再建立基准",
            )
        annotation_hash = str(
            annotation.get("content_digest")
            or material.get("annotation_hash")
            or ""
        ).lower()
        annotation_state = str(
            annotation.get("annotation_state")
            or material.get("annotation_state")
            or "unannotated"
        )
        if (
            annotation_hash != str(frozen.get("annotation_hash") or "").lower()
            or annotation_state != str(frozen.get("annotation_state") or "")
        ):
            raise HTTPException(
                status_code=409,
                detail=f"评测基准素材 {image_id} 标注已变化，请重新评测后再建立基准",
            )
    return {
        "source_version_id": current_version_id,
        "source_version_name": str(version.get("version_name") or current_version_id),
        "scope_id": scope_id,
        "snapshot_id": snapshot_id,
        "test_image_ids": test_ids,
        "test_image_count": len(test_ids),
        "binding_level": "bundle_verified",
    }


def create_training_benchmark_reuse_router(
    get_project: Callable[[str], Any],
    load_algorithm: Callable[[str, str], dict[str, Any] | None],
    resolve_benchmark: Callable[[str, dict[str, Any], str, str], dict[str, Any] | None],
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/v12/projects/{project_id}/algorithms/{algorithm_id}/benchmark-reuse")
    def training_benchmark_reuse(project_id: str, algorithm_id: str):
        get_project(project_id)
        algorithm = load_algorithm(project_id, algorithm_id)
        if algorithm is None:
            raise HTTPException(status_code=404, detail="算法不存在")
        try:
            current_version_id = str(resolve_current_version_id(algorithm) or "")
        except PlatformError as error:
            return {"available": False, "reason": error.detail or error.message}
        if not current_version_id:
            return {"available": False, "reason": "当前算法还没有可复用评测基准的正式版本"}
        version = next(
            (row for row in list(algorithm.get("versions") or []) if str(row.get("id") or "") == current_version_id),
            {},
        )
        evaluation = version.get("evaluation") if isinstance(version, dict) else {}
        scope = evaluation.get("benchmark_scope") if isinstance(evaluation, dict) else {}
        scope_id = str((scope or {}).get("scope_id") or "").strip().lower()
        if not scope_id:
            return {"available": False, "reason": "当前版本尚未冻结 Benchmark Scope"}
        try:
            resolved = resolve_benchmark(
                project_id, algorithm, current_version_id, scope_id,
            )
        except HTTPException as error:
            return {"available": False, "reason": str(error.detail or "当前评测基准不可复用")}
        return {
            "available": True,
            "algorithm_id": str(algorithm_id),
            "source_version_id": resolved["source_version_id"],
            "source_version_name": resolved["source_version_name"],
            "scope_id": resolved["scope_id"],
            "snapshot_id": resolved["snapshot_id"],
            "test_image_count": resolved["test_image_count"],
            "binding_level": resolved["binding_level"],
        }

    return router


def create_inherited_training_labels_router(
    get_project: Callable[[str], Any],
    load_algorithm: Callable[[str, str], dict[str, Any] | None],
    data_dir: Callable[[], Path],
    project_dir: Callable[[str], Path],
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/v62/projects/{project_id}/training-labels/inherited")
    def training_inherited_labels_preview(
        project_id: str,
        algorithm_id: str,
        base_version_id: str = "",
    ):
        get_project(project_id)
        algorithm = load_algorithm(project_id, algorithm_id)
        if algorithm is None:
            raise HTTPException(status_code=404, detail="训练算法不存在")
        try:
            return inherited_training_label_preview(
                data_dir(),
                project_dir(project_id),
                algorithm,
                base_version_id,
            )
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    return router
