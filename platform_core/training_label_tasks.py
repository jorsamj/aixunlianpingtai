from __future__ import annotations

import hashlib
import json
import math
import re
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from . import training_tasks as base
from .algorithms import (
    choose_algorithm_iteration_base,
    is_trainable_version,
    list_algorithms,
    update_algorithm_version,
)
from .annotation_repository import AnnotationRepository, open_annotation_repository
from .material_repository import open_material_repository
from .errors import PlatformError
from .task_runtime import ArtifactStore, TaskKind, TaskStatus
from .pt_model_inspection import verify_checkpoint_bytes


_LABEL_CONTRACT: ContextVar[dict[str, Any] | None] = ContextVar(
    "training_label_contract",
    default=None,
)
_ORIGINAL_LABEL_SCHEMA = base._label_schema
_ORIGINAL_SELECTED_PROJECT_IMAGES = base._selected_project_images


def training_background_selection_fingerprint(project: Path, image_ids: Sequence[str]) -> str:
    """Bind user consent to selected source/GT truth, not project-wide revisions.

    Both callers hold the existing material/annotation lifecycle fence. A
    change to an unrelated row must not invalidate an otherwise safe task.
    """
    from .annotation_repository import open_annotation_repository
    from .material_repository import open_material_repository

    selected = sorted({str(value).strip() for value in image_ids if str(value).strip()})
    materials = open_material_repository(project)
    annotations = open_annotation_repository(project)
    fingerprint = hashlib.sha256(b"training-background-selection-v2\n")

    def consume(chunk: list[str], by_id: dict[str, Any]) -> None:
        # One bounded material chunk on a single connection, then the GT owner's
        # own 500-row batch contract for exactly these ids. The digest still walks
        # ``selected`` in order with the same identity tuple, so the bytes are
        # unchanged; only the read pattern is bounded.
        gt_by_id = annotations.get_many(chunk)
        for image_id in chunk:
            row = by_id.get(image_id) or {}
            gt = gt_by_id.get(image_id) or {}
            # This canonical digest includes boxes, state and review scope;
            # legacy annotation JSON does not always store a digest itself.
            identity = (
                image_id,
                bool(row),
                row,
                gt.get("version"),
                annotations.record_digest(gt),
            )
            fingerprint.update(json.dumps(identity, ensure_ascii=False, sort_keys=True,
                separators=(",", ":"), default=str).encode("utf-8"))
            fingerprint.update(b"\n")

    materials.consume_many(selected, consume)
    return fingerprint.hexdigest()


def _unique_codes(values: Sequence[Any] | None) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values or ():
        code = str(value or "").strip()
        if not code or code in seen:
            continue
        seen.add(code)
        result.append(code)
    return result


def _project_label_governance(
    project: Path,
) -> tuple[list[str], dict[str, dict[str, Any]]]:
    """Return the durable project label identities, including merged/inactive rows."""

    meta = base._json(project / "meta.json", {})
    labels = list(meta.get("labels") or [])
    metadata = list(meta.get("label_meta") or [])
    ordered: list[str] = []
    governance: dict[str, dict[str, Any]] = {}
    total = max(len(labels), len(metadata))
    for index in range(total):
        raw_label = labels[index] if index < len(labels) else ""
        raw_meta = metadata[index] if index < len(metadata) else {}
        item = dict(raw_meta) if isinstance(raw_meta, Mapping) else {}
        if isinstance(raw_label, Mapping):
            item = {**dict(raw_label), **item}
            fallback_code = str(raw_label.get("code") or raw_label.get("name") or "")
        else:
            fallback_code = str(raw_label or "")
        code = str(item.get("code") or fallback_code).strip()
        if not code or code in governance:
            continue
        status = str(
            item.get("status")
            or ("inactive" if item.get("active") is False else "active")
        ).strip().lower()
        if item.get("active") is False and status == "active":
            status = "inactive"
        item["code"] = code
        item["status"] = status
        item["merged_into"] = str(item.get("merged_into") or "").strip()
        item["project_class_id"] = int(item.get("class_id", index))
        ordered.append(code)
        governance[code] = item
    return ordered, governance


def _project_label_catalog(project: Path) -> tuple[list[str], dict[str, dict[str, Any]]]:
    ordered, governance = _project_label_governance(project)
    active_order: list[str] = []
    catalog: dict[str, dict[str, Any]] = {}
    for code in ordered:
        item = governance[code]
        if item.get("active") is False or str(item.get("status") or "active") != "active":
            continue
        active_order.append(code)
        catalog[code] = dict(item)
    return active_order, catalog


def _resolve_inherited_label_governance(
    project: Path,
    inherited: Sequence[Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, str], list[str]]:
    """Project immutable historical outputs into the current canonical label graph.

    Historical algorithm versions are never mutated. A user-confirmed project
    merge is authoritative for NEW training tasks, so inherited merged labels
    follow merged_into (including merge chains) and deduplicate at the active
    target. Plain inactive/missing labels fail closed because there is no
    user-approved target to infer.
    """

    _ordered, governance = _project_label_governance(project)
    _active_order, active_catalog = _project_label_catalog(project)
    retained: list[dict[str, Any]] = []
    retained_by_code: dict[str, dict[str, Any]] = {}
    merged: dict[str, str] = {}
    dropped: list[str] = []

    for historical in inherited:
        source_code = str(historical.get("code") or "").strip()
        current_code = source_code
        visited: list[str] = []
        while True:
            if current_code in visited:
                raise ValueError(
                    "项目标签合并关系存在循环，无法安全创建迭代训练: "
                    + " -> ".join([*visited, current_code])
                )
            visited.append(current_code)
            row = governance.get(current_code)
            if row is None:
                raise ValueError(
                    f"上一算法版本标签 {source_code} 已不在当前项目标签治理中；"
                    "请先恢复该标签或在标签管理中明确统一到现有标签"
                )
            status = str(row.get("status") or "active").strip().lower()
            if status == "active" and row.get("active") is not False:
                target_code = current_code
                break
            if status == "merged":
                target = str(row.get("merged_into") or "").strip()
                if not target:
                    raise ValueError(
                        f"上一算法版本标签 {source_code} 已标记 merged 但缺少 merged_into；"
                        "请先修复标签治理关系"
                    )
                current_code = target
                continue
            raise ValueError(
                f"上一算法版本标签 {source_code} 已停用且没有明确 merged_into；"
                "系统不会自动猜测替代标签，请先在标签管理中完成统一"
            )

        active = active_catalog.get(target_code)
        if active is None:
            raise ValueError(
                f"上一算法版本标签 {source_code} 的合并目标 {target_code} 当前不可用；"
                "请先修复标签治理关系"
            )
        if source_code != target_code:
            merged[source_code] = target_code
            dropped.append(source_code)

        if target_code in retained_by_code:
            sources = retained_by_code[target_code].setdefault("inherited_from_codes", [])
            if source_code not in sources:
                sources.append(source_code)
            continue

        normalized = dict(active)
        canonical_project_class_id = int(
            normalized.pop(
                "project_class_id",
                normalized.get("class_id", len(retained)),
            )
        )
        inherited_output_name = str(
            historical.get("output_name") or historical.get("model_output_name") or ""
        ).strip()
        normalized["code"] = target_code
        if inherited_output_name:
            normalized["output_name"] = inherited_output_name
            normalized["model_output_name"] = inherited_output_name
        normalized["canonical_project_class_id"] = canonical_project_class_id
        normalized["class_id"] = len(retained)
        normalized["source"] = (
            "previous_version_merged"
            if source_code != target_code
            else "previous_version"
        )
        normalized["inherited_from_codes"] = [source_code]
        retained.append(normalized)
        retained_by_code[target_code] = normalized

    return retained, merged, dropped


def _temporary_or_unmapped_label(code: str) -> bool:
    value = str(code or "").strip().lower()
    if not value:
        return True
    if value in {"unknown", "unmapped", "temporary", "temp", "class"}:
        return True
    return bool(
        re.fullmatch(r"(?:class|cls)[_-]?\d+", value)
        or value.startswith("unknown_")
        or value.startswith("unmapped_")
        or value.startswith("temp_")
    )


def _selected_material_ids(payload: Mapping[str, Any]) -> list[str]:
    """Exact task-selected material identities used as positive-evidence scope."""
    return _unique_codes(
        [
            *(payload.get("train_image_ids") or []),
            *(payload.get("val_image_ids") or []),
            *(payload.get("selected_image_ids") or []),
        ]
    )


def selected_material_label_codes(
    project: Path,
    payload: Mapping[str, Any],
    *,
    allowed_nonactive_codes: Sequence[str] = (),
    positive_only: bool = False,
) -> list[str]:
    """Return only labels evidenced by the exact materials selected for this task.

    Positive annotations contribute their box labels. Explicit confirmed-empty
    samples contribute their scoped labels for preflight validation, but callers
    may request positive-only evidence when deciding which NEW classes can enter
    a task schema. Historical '*' negatives do not
    manufacture project-wide choices because the original concrete scope is no
    longer knowable.
    """

    selected_ids = _selected_material_ids(payload)
    if not selected_ids:
        return []
    annotations = open_annotation_repository(project)
    encountered: list[str] = []
    positive_encountered: list[str] = []
    seen: set[str] = set()
    positive_seen: set[str] = set()
    for offset in range(0, len(selected_ids), 500):
        chunk = selected_ids[offset:offset + 500]
        batch = annotations.get_many(chunk)
        for image_id in chunk:
            annotation = batch[image_id]
            for box in annotation.get("boxes") or []:
                code = str(box.get("label") or box.get("code") or "").strip()
                if not code:
                    raise ValueError(
                        f"训练素材 {image_id} 存在没有 canonical label 的标注框；请先完成标签统一"
                    )
                if code not in seen:
                    seen.add(code)
                    encountered.append(code)
                if code not in positive_seen and training_material_role(annotation, {"effective_label_codes": [code]})["role"] == "positive":
                    positive_seen.add(code)
                    positive_encountered.append(code)
            for value in annotation.get("annotation_scope") or []:
                code = str(value or "").strip()
                if code and code != "*" and code not in seen:
                    seen.add(code)
                    encountered.append(code)

    project_order, catalog = _project_label_catalog(project)
    inherited_allowlist = {
        str(code).strip() for code in allowed_nonactive_codes if str(code).strip()
    }
    invalid = [
        code for code in encountered
        if code not in catalog and code not in inherited_allowlist
    ]
    if invalid:
        raise ValueError(
            "训练素材包含未映射、已删除或已停用的标签: "
            + ", ".join(invalid[:10])
            + "；请先前往 标签管理 → 标签完整性 完成审计与人工映射后再训练"
        )
    temporary = [code for code in encountered if _temporary_or_unmapped_label(code)]
    if temporary:
        raise ValueError(
            "训练素材包含临时/未知标签: "
            + ", ".join(temporary[:10])
            + "；class_x / unknown / temp_* 不能进入正式训练"
        )
    rank = {code: index for index, code in enumerate(project_order)}
    evidence = positive_encountered if positive_only else encountered
    return sorted(evidence, key=lambda code: (rank.get(code, 10**9), evidence.index(code), code))


def _normalized_version_schema(values: Sequence[Mapping[str, Any]] | None) -> list[dict[str, Any]]:
    schema = [dict(item) for item in values or () if str(item.get("code") or "").strip()]
    schema.sort(key=lambda item: (int(item.get("class_id", 10**9)), str(item.get("code"))))
    codes = [str(item.get("code") or "").strip() for item in schema]
    if len(codes) != len(set(codes)):
        raise ValueError("上一算法版本的 label_schema 存在重复标签，无法安全迭代")
    class_ids = [int(item.get("class_id", index)) for index, item in enumerate(schema)]
    if class_ids != list(range(len(schema))):
        raise ValueError("上一算法版本的 class_id 不是连续 0..N-1，无法安全保持类别映射")
    for index, item in enumerate(schema):
        item["code"] = codes[index]
        item["class_id"] = index
        item["source"] = "previous_version"
    return schema


def _legacy_snapshot_schema(data_dir: Path, version: Mapping[str, Any]) -> list[dict[str, Any]]:
    task_id = str(version.get("task_id") or version.get("job_id") or "").strip()
    if not task_id:
        return []
    artifacts = ArtifactStore(data_dir / "task_runtime" / "artifacts")
    snapshot = artifacts.read_json(task_id, "snapshot.json", default={})
    if not isinstance(snapshot, dict):
        return []
    return _normalized_version_schema(snapshot.get("label_schema") or [])


def inherited_training_label_preview(
    data_dir: Path,
    project: Path,
    algorithm: Mapping[str, Any],
    base_version_id: str = "",
) -> dict[str, Any]:
    """Return only canonical labels inherited by a new training task.

    This is a read-only UI projection. It intentionally omits historical source
    labels and merge audit details. Final task creation still recomputes and
    freezes resolve_training_label_contract(), which remains the sole training
    truth owner.
    """

    versions = list(algorithm.get("versions") or [])
    requested_version_id = str(
        base_version_id or algorithm.get("current_version_id") or ""
    ).strip()
    if not versions or not requested_version_id:
        return {
            "has_previous_version": False,
            "base_version_id": "",
            "base_version_name": "",
            "labels": [],
        }

    previous = next(
        (
            row for row in versions
            if str(row.get("id") or row.get("version_id") or "").strip()
            == requested_version_id
        ),
        None,
    )
    if previous is None:
        raise ValueError("上一算法版本已变化，请刷新算法列表后重试")

    inherited = _normalized_version_schema(previous.get("label_schema") or [])
    if not inherited:
        inherited = _legacy_snapshot_schema(data_dir, previous)
    if not inherited:
        raise ValueError(
            "上一算法版本缺少可验证的标签快照，无法展示继承标签"
        )

    retained, _merged, _dropped = _resolve_inherited_label_governance(
        project,
        inherited,
    )
    labels = []
    for item in retained:
        code = str(item.get("code") or "").strip()
        if not code:
            continue
        display_name = str(
            item.get("display_name")
            or item.get("display_name_zh")
            or item.get("name")
            or code
        )
        labels.append({
            "code": code, "display_name": display_name,
            "class_id": int(item.get("class_id", len(labels))),
            "output_name": str(item.get("output_name") or code),
        })

    return {
        "has_previous_version": True,
        "base_version_id": requested_version_id,
        "base_version_name": str(previous.get("version_name") or requested_version_id),
        "labels": labels,
    }


def _iteration_base(
    algorithm: Mapping[str, Any],
    mother_model: str,
    framework: str,
    requested_version_id: str = "",
) -> tuple[Mapping[str, Any] | None, dict[str, Any]]:
    from .external_weight_identity import visible_pt_weight_ids

    framework_value = str(framework or "ultralytics").strip().lower()
    versions = list(algorithm.get("versions") or [])
    requested = str(requested_version_id or "").strip()
    if requested:
        previous = next(
            (row for row in versions if str(row.get("id") or "") == requested),
            None,
        )
        if previous is None:
            raise ValueError("指定训练基座版本不存在，请刷新算法列表后重试")
        pretrained = str(previous.get("pretrained_eligible")) in {"True", "true", "1"}
        if pretrained:
            if (previous.get("pretrained_ready") is not True or previous.get("pretrained_source_conflict")
                    or len(visible_pt_weight_ids(previous.get("external_weights") or [])) > 1):
                # Structural eligibility alone is not a security decision: an
                # imported PT without trusted-source or OS-sandbox verification
                # must never become a training base.
                raise ValueError(
                    "该历史 PT 尚未通过平台安全验证（可信来源字节校验或操作系统沙箱），"
                    "不能作为训练基座；请改用已验证的本地训练版本或母模型。"
                )
            path = str(previous.get("pretrained_model_path") or "").strip()
            candidate = Path(path).expanduser() if path else None
            if candidate is None or not candidate.is_file() or candidate.suffix.lower() != ".pt":
                raise ValueError("历史 PT 文件不存在或格式不是 .pt")
            check = verify_checkpoint_bytes(
                candidate,
                expected_sha256=previous.get("pretrained_sha256"),
                expected_size_bytes=previous.get("pretrained_size_bytes"),
            )
            if not check["ok"]:
                raise ValueError(check["error"])
            return previous, {
                "base_version_id": requested,
                "base_version_name": str(previous.get("version_name") or requested),
                "base_model_path": str(candidate.resolve()),
                "base_model_kind": "pretrained_checkpoint",
                "base_selection_reason": "explicit_pretrained_version",
            }
        if not is_trainable_version(previous, framework_value):
            raise ValueError("指定版本既不是已验证训练版本，也没有已验证的历史 PT")
        path = next(
            (
                str(previous.get(field) or "").strip()
                for field in ("best_path", "last_path", "stored_path", "path")
                if str(previous.get(field) or "").strip()
            ),
            "",
        )
        candidate = Path(path).expanduser() if path else None
        if candidate is None or not candidate.is_file():
            raise PlatformError(
                "ITERATION_BASE_UNAVAILABLE",
                "指定训练版本模型不可用",
                str(previous.get("version_name") or requested),
                "请恢复该版本的有效模型产物，或改选其他已验证版本。",
                409,
            )
        return previous, {
            "base_version_id": requested,
            "base_version_name": str(previous.get("version_name") or requested),
            "base_model_path": str(candidate.resolve()),
            "base_model_kind": "train_checkpoint",
            "base_selection_reason": "explicit_verified_version",
        }
    # P0-B: a newer external PT that is not ready must block the plain iteration
    # instead of silently training from an older local version.
    from .model_provenance import is_external_version
    external_rows = [row for row in versions if is_external_version(row)]
    if external_rows and not requested:
        from .algorithms import _version_sort_key

        newest_external = max(external_rows, key=_version_sort_key)
        local_rows = [row for row in versions if row not in external_rows]
        newest_local = max(local_rows, key=_version_sort_key) if local_rows else None
        newer_than_local = newest_local is None or (
            _version_sort_key(newest_external) > _version_sort_key(newest_local)
        )
        if newer_than_local and (
            _version_sort_key(newest_external)[0] == 0
            or newest_external.get("pretrained_ready") is not True
            or newest_external.get("pretrained_source_conflict")
            or len(visible_pt_weight_ids(newest_external.get("external_weights") or [])) > 1
        ):
            raise ValueError(
                "最新外部版本 "
                f"{newest_external.get('version_name') or newest_external.get('id')} 的 PT 尚未就绪或未通过安全验证，"
                + (str(newest_external.get("pretrained_inspection_error") or "") + "。" if newest_external.get("pretrained_inspection_error") else "")
                + "请等待下载和验证完成，或修复新畅联对应版本后重试。"
            )
        if newer_than_local and newest_external.get("pretrained_ready") is True:
            path = str(newest_external.get("pretrained_model_path") or "").strip()
            candidate = Path(path).expanduser() if path else None
            if candidate is None or not candidate.is_file() or candidate.suffix.lower() != ".pt":
                raise ValueError("最新外部版本的 PT 文件不可用，不能作为训练基座")
            check = verify_checkpoint_bytes(
                candidate,
                expected_sha256=newest_external.get("pretrained_sha256"),
                expected_size_bytes=newest_external.get("pretrained_size_bytes"),
            )
            if not check["ok"]:
                raise ValueError(check["error"])
            return newest_external, {
                "base_version_id": str(newest_external.get("id") or ""),
                "base_version_name": str(newest_external.get("version_name") or ""),
                "base_model_path": str(candidate.resolve()),
                "base_model_kind": "pretrained_checkpoint",
                "base_selection_reason": "latest_external_pretrained_version",
            }
    selection = choose_algorithm_iteration_base(
        algorithm,
        mother_model,
        framework_value,
        strict_latest=bool(versions),
        artifact_validator=lambda path: path.is_file() and path.stat().st_size > 0,
    )
    version_id = str(selection.get("base_version_id") or "")
    previous = (
        next((row for row in versions if str(row.get("id") or "") == version_id), None)
        if version_id else None
    )
    return previous, dict(selection)


def _iteration_version(
    algorithm: Mapping[str, Any],
    mother_model: str,
    framework: str,
) -> Mapping[str, Any] | None:
    previous, _selection = _iteration_base(algorithm, mother_model, framework)
    return previous


def _frozen_base_contract(
    previous: Mapping[str, Any] | None,
    selection: Mapping[str, Any],
    mother_model: str,
    framework: str,
    *,
    include_weight_digest: bool = True,
) -> dict[str, Any]:
    framework_value = str(framework or "ultralytics").strip().lower()
    reference = str(selection.get("base_model_path") or mother_model or "").strip()
    result = {
        "base_model_contract_schema_version": 1,
        "framework": framework_value,
        "base_version_id": (
            str(selection.get("base_version_id") or "") if previous is not None else ""
        ),
        "base_version_name": (
            str(selection.get("base_version_name") or "") if previous is not None else ""
        ),
        "base_model_kind": str(
            selection.get("base_model_kind")
            or ("train_checkpoint" if previous is not None else "mother_model")
        ),
        "base_model_reference": reference,
        "base_model_sha256": "",
        "base_model_size_bytes": 0,
        "base_selection_reason": str(
            selection.get("base_selection_reason")
            or ("current_verified_version" if previous is not None else "mother_model")
        ),
    }
    if not reference:
        return result

    candidate = Path(reference).expanduser()
    if not candidate.is_file():
        # Official/model-registry references are frozen by exact name. They are
        # resolved by the execution environment later, but a newly-created
        # algorithm version may not change this first-training choice.
        return result

    resolved = candidate.resolve()
    result.update(
        base_model_reference=str(resolved),
        base_model_sha256=base._sha256(resolved) if include_weight_digest else "",
        base_model_size_bytes=int(resolved.stat().st_size),
    )
    return result


def _label_match_key(value: object) -> str:
    return " ".join(str(value or "").split()).casefold()


def _source_class_names(value: object) -> list[str]:
    if isinstance(value, Mapping):
        try:
            ordered = sorted(value.items(), key=lambda item: int(item[0]))
        except (TypeError, ValueError):
            ordered = sorted(value.items(), key=lambda item: str(item[0]))
        return [str(name or "").strip() for _, name in ordered]
    return [str(name or "").strip() for name in (value or [])]


def _normalize_base_label_mapping(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    raw = payload.get("base_label_mapping") or payload.get("mother_label_mapping") or []
    if isinstance(raw, Mapping):
        raw = [{"source_class_id": key, "target_code": value} for key, value in raw.items()]
    if not isinstance(raw, (list, tuple)):
        raise ValueError("母模型类别映射格式无效；请提供完整的一一映射")
    return [dict(item) for item in raw if isinstance(item, Mapping)]


def _resolve_base_model_label_mapping(
    source_names: Sequence[str], effective: Sequence[Mapping[str, Any]],
    raw_mapping: Sequence[Mapping[str, Any]],
) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    """Resolve mother-model classes to this task's canonical target codes.

    Returns (relation, reordered_effective_schema, mapping). The training class
    order follows the mother model's original class_id order so an existing
    detection head is not silently permuted. Only explicit one-to-one evidence
    is accepted; Chinese/English semantic guesses are never automatic.
    """
    sources = [str(name or "").strip() for name in source_names]
    target_by_code = {str(item.get("code") or ""): dict(item) for item in effective}
    target_codes = [str(item.get("code") or "") for item in effective]
    if len(sources) != len(target_codes):
        # Preserve the long-standing contract: differing class counts are a
        # head-rebuild case, not an ordering/mapping conflict. There is no
        # one-to-one head reuse to validate in this branch.
        return "different_class_count", [dict(item) for item in effective], []
    if not sources:
        raise ValueError("所选母模型没有可核对的原始类别名称，不能建立类别映射")

    mapping_by_source: dict[int, str] | None = None
    relation = ""
    if raw_mapping:
        seen_targets: set[str] = set()
        mapping_by_source = {}
        for entry in raw_mapping:
            source_id_raw = entry.get("source_class_id", entry.get("class_id", entry.get("source_id")))
            source_name_raw = entry.get("source_name", entry.get("source"))
            target_code = str(entry.get("target_code", entry.get("target")) or "").strip()
            source_id: int | None = None
            if source_id_raw is not None and str(source_id_raw).strip() != "":
                try:
                    source_id = int(source_id_raw)
                except (TypeError, ValueError):
                    raise ValueError("母模型类别映射包含无效的原始 class_id")
                if source_id < 0 or source_id >= len(sources):
                    raise ValueError("母模型类别映射包含越界的原始 class_id")
                if source_name_raw is not None and str(source_name_raw).strip():
                    if _label_match_key(source_name_raw) != _label_match_key(sources[source_id]):
                        raise ValueError(
                            f"母模型类别映射的原始名称与 class_id {source_id} 不一致"
                        )
            elif source_name_raw is not None:
                matches = [index for index, name in enumerate(sources)
                           if _label_match_key(name) == _label_match_key(source_name_raw)]
                if len(matches) != 1:
                    raise ValueError("母模型类别映射的原始名称无法唯一匹配")
                source_id = matches[0]
            else:
                raise ValueError("母模型类别映射缺少 source_class_id 或 source_name")
            if source_id in mapping_by_source:
                raise ValueError(f"母模型原始类别 {source_id} 被重复映射")
            if target_code not in target_by_code:
                raise ValueError(f"母模型类别映射目标 {target_code} 不是本次训练标签")
            if target_code in seen_targets:
                raise ValueError(f"多个母模型类别不能映射到同一个训练标签 {target_code}")
            mapping_by_source[source_id] = target_code
            seen_targets.add(target_code)
        if set(mapping_by_source) != set(range(len(sources))) or seen_targets != set(target_codes):
            raise ValueError("母模型类别映射必须完整覆盖全部原始类别和本次训练标签")
        relation = "explicit_mapping"
    else:
        automatic: dict[int, str] = {}
        used: set[str] = set()
        for index, source_name in enumerate(sources):
            matches = [code for code in target_codes
                       if _label_match_key(code) == _label_match_key(source_name)]
            if len(matches) != 1 or matches[0] in used:
                automatic = {}
                break
            automatic[index] = matches[0]
            used.add(matches[0])
        if len(automatic) == len(sources) and used == set(target_codes):
            mapping_by_source = automatic
            relation = (
                "same_order" if sources == target_codes
                else "normalized_mapping"
            )
    if mapping_by_source is None:
        raise ValueError(
            "所选母模型类别与本次训练标签不能自动一一对应。"
            f"母模型原始类别: {', '.join(f'{index}={name}' for index, name in enumerate(sources))}；"
            f"本次训练标签: {', '.join(target_codes)}。"
            "请明确确认每个原始类别对应的训练标签，禁止重复、缺失或猜测中英文语义。"
        )

    reordered: list[dict[str, Any]] = []
    mapping: list[dict[str, Any]] = []
    for source_id, source_name in enumerate(sources):
        target_code = mapping_by_source[source_id]
        item = dict(target_by_code[target_code])
        item["class_id"] = source_id
        item["source_class_id"] = source_id
        item["source_name"] = source_name
        item["output_name"] = source_name
        item["model_output_name"] = source_name
        reordered.append(item)
        mapping.append({
            "source_class_id": source_id,
            "source_name": source_name,
            "target_code": target_code,
            "target_name": str(item.get("display_name") or item.get("name") or target_code),
            "match_status": "automatic" if relation != "explicit_mapping" else "confirmed",
        })
    return relation, reordered, mapping


def validate_advanced_label_config_shape(raw_config: Any) -> None:
    """Cheap create-time shape gate; context compatibility is checked by the contract owner."""
    if raw_config in (None, [], ()):
        return
    if not isinstance(raw_config, (list, tuple)):
        raise ValueError("高级标签配置格式无效；必须是标签配置数组")
    seen_codes: set[str] = set()
    seen_ids: set[int] = set()
    seen_names: set[str] = set()
    for raw in raw_config:
        if not isinstance(raw, Mapping):
            raise ValueError("高级标签配置包含无效行")
        code = str(raw.get("code") or "").strip()
        if not code or code in seen_codes:
            raise ValueError("高级标签配置必须包含唯一且非空的标签编码")
        raw_class_id = raw.get("class_id")
        if type(raw_class_id) is bool or not (
            type(raw_class_id) is int
            or (isinstance(raw_class_id, str) and raw_class_id.strip().isdigit())
        ):
            raise ValueError(f"标签 {code} 的 class_id 必须是严格整数")
        class_id = int(raw_class_id)
        if class_id < 0 or class_id in seen_ids:
            raise ValueError("class_id 必须是非负且唯一的整数")
        output_name = str(raw.get("output_name") or "").strip()
        if not output_name:
            raise ValueError(f"标签 {code} 的模型输出名称不能为空")
        if len(output_name) > 120 or any(ord(char) < 32 for char in output_name):
            raise ValueError(f"标签 {code} 的模型输出名称包含非法控制字符或过长")
        if output_name.casefold() in seen_names:
            raise ValueError(f"模型输出名称重复或歧义: {output_name}")
        seen_codes.add(code)
        seen_ids.add(class_id)
        seen_names.add(output_name.casefold())


def _apply_advanced_label_config(
    effective: list[dict[str, Any]], raw_config: Any, *,
    previous_schema: Sequence[Mapping[str, Any]] = (),
    mother_original_names: Sequence[str] = (),
    mother_head_locked: bool | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Apply task-local model class IDs/order/output names without changing GT identity."""
    if raw_config in (None, [], ()):
        return effective, {}
    if not isinstance(raw_config, (list, tuple)):
        raise ValueError("高级标签配置格式无效；必须是标签配置数组")
    by_code = {str(item.get("code") or ""): dict(item) for item in effective}
    entries: list[dict[str, Any]] = []
    seen_codes: set[str] = set()
    seen_ids: set[int] = set()
    seen_names: set[str] = set()
    for raw in raw_config:
        if not isinstance(raw, Mapping):
            raise ValueError("高级标签配置包含无效行")
        code = str(raw.get("code") or "").strip()
        if code not in by_code:
            raise ValueError(f"高级标签配置包含本次训练之外的标签: {code or '空编码'}")
        if code in seen_codes:
            raise ValueError(f"高级标签配置重复包含标签: {code}")
        raw_class_id = raw.get("class_id")
        if type(raw_class_id) is bool or not (
            type(raw_class_id) is int
            or (isinstance(raw_class_id, str) and raw_class_id.strip().isdigit())
        ):
            raise ValueError(f"标签 {code} 的 class_id 必须是严格整数")
        class_id = int(raw_class_id)
        if class_id < 0 or class_id >= len(effective):
            raise ValueError(f"标签 {code} 的 class_id 必须在 0..{len(effective)-1}")
        if class_id in seen_ids:
            raise ValueError(f"class_id {class_id} 重复；类别编号必须连续且唯一")
        output_name = str(raw.get("output_name") or "").strip()
        if not output_name:
            raise ValueError(f"标签 {code} 的模型输出名称不能为空")
        if len(output_name) > 120 or any(ord(char) < 32 for char in output_name):
            raise ValueError(f"标签 {code} 的模型输出名称包含非法控制字符或过长")
        folded = output_name.casefold()
        if folded in seen_names:
            raise ValueError(f"模型输出名称重复或歧义: {output_name}")
        seen_names.add(folded)
        seen_codes.add(code)
        seen_ids.add(class_id)
        entries.append({"code": code, "class_id": class_id, "output_name": output_name})
    if seen_codes != set(by_code) or seen_ids != set(range(len(effective))):
        raise ValueError("高级标签配置必须完整覆盖本次训练标签，class_id 必须从 0 连续且唯一")
    entries.sort(key=lambda item: item["class_id"])
    advanced_codes = [item["code"] for item in entries]
    if previous_schema:
        previous_rows = sorted(
            (dict(item) for item in previous_schema if isinstance(item, Mapping) and item.get("code")),
            key=lambda item: (int(item.get("class_id", 10**9)), str(item["code"])),
        )
        previous_pairs = [(str(item["code"]), int(item.get("class_id", -1))) for item in previous_rows]
        advanced_pairs = [(item["code"], item["class_id"]) for item in entries]
        if (len(advanced_pairs) < len(previous_pairs)
                or advanced_pairs[:len(previous_pairs)] != previous_pairs):
            raise ValueError(
                "已有算法版本继续训练时，继承类别的 ID 与语义顺序默认锁定；高级配置只能追加新类别并调整模型输出名称。"
            )
    if mother_head_locked is None:
        mother_head_locked = bool(mother_original_names)
    if mother_head_locked:
        mother_order = [str(item["code"]) for item in effective]
        if advanced_codes != mother_order:
            raise ValueError(
                "当前母模型使用同类别检测头继承，不能仅通过 YAML/names 重排类别；"
                "请跟随母模型原始 class_id 顺序，或使用已验证的检测头重建方案。"
            )
    reordered: list[dict[str, Any]] = []
    output_names: list[str] = []
    for entry in entries:
        row = dict(by_code[entry["code"]])
        row["class_id"] = entry["class_id"]
        row["output_name"] = entry["output_name"]
        row["model_output_name"] = entry["output_name"]
        reordered.append(row)
        output_names.append(entry["output_name"])
    return reordered, {
        "advanced_label_config": entries,
        "model_output_names": output_names,
        "model_class_ids": [item["class_id"] for item in entries],
        "model_class_order": advanced_codes,
        "project_label_identity_unchanged": True,
    }


def _model_output_name(item: Mapping[str, Any]) -> str:
    """The single model-output name rule: ``output_name`` else the canonical code.

    Dataset names, the version schema, model metadata, the conversion contract
    and the transfer plan all use this rule; ``display_name`` is UI text and must
    never leak into a trained checkpoint's class names.
    """
    return str(item.get("output_name") or item.get("code") or "")


def _label_schema_digest(effective: Sequence[Mapping[str, Any]]) -> str:
    """Deterministic identity of the final target class schema."""
    rows = [
        {
            "class_id": int(item.get("class_id", index)),
            "code": str(item.get("code") or ""),
            "output_name": _model_output_name(item),
        }
        for index, item in enumerate(effective)
    ]
    return hashlib.sha256(
        json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _attach_transfer_plan(
    contract: dict[str, Any],
    *,
    payload: Mapping[str, Any],
    previous: Mapping[str, Any] | None,
    base_contract: Mapping[str, Any],
    transfer_source_asset: Mapping[str, Any] | None,
    inherited: Sequence[Mapping[str, Any]],
    project_id: str = "",
) -> None:
    """Freeze the model-initialization plan into the label contract.

    The plan is pure data: no Torch, no weight access, no material scan. It is
    derived from the already-resolved source identity and the final target class
    schema, so creation/prepare/preview all read the same immutable contract.
    Legacy behaviour is preserved when the plan cannot be built from verified
    identity (nothing is attached, nothing is silently relaxed).
    """
    from .training_transfer_plan import (
        TransferPlanError, public_preview, resolve_transfer_plan,
    )

    effective = [dict(item) for item in contract.get("effective_label_schema") or []]
    if not effective:
        return
    framework = str(contract.get("framework") or "ultralytics").strip().lower()
    if framework != "ultralytics":
        return
    target = {
        "nc": len(effective),
        "classes": [
            {
                "class_id": int(item.get("class_id", index)),
                "code": str(item.get("code") or ""),
                "output_name": _model_output_name(item),
            }
            for index, item in enumerate(effective)
        ],
    }
    identity = {
        "project_id": str(contract.get("project_id") or project_id or ""),
        "algorithm_asset_id": str(contract.get("algorithm_id") or ""),
        "base_version_id": str(base_contract.get("base_version_id") or "") or None,
        "label_schema_digest": _label_schema_digest(effective),
    }
    requested = str(payload.get("transfer_strategy") or "auto").strip().lower() or "auto"
    # One formal initialization truth: ``pretrained=False`` is the historical
    # spelling of the scratch strategy. It is mapped here instead of letting two
    # independent switches disagree, and version inheritance still wins.
    if requested == "auto" and payload.get("pretrained") is False:
        requested = "scratch"
    raw_mappings = _normalize_base_label_mapping(payload)
    source: dict[str, Any] = {}
    if previous is not None:
        names = [str(item.get("code") or "") for item in inherited]
        source = {
            "kind": "previous_version",
            "asset_id": "",
            "base_version_id": str(previous.get("version_id") or base_contract.get("base_version_id") or ""),
            "sha256": str(base_contract.get("base_model_sha256") or ""),
            "size_bytes": int(base_contract.get("base_model_size_bytes") or 0),
            "framework": framework,
            "task": "detect",
            "architecture": "DetectionModel",
            "nc": len(names),
            "names": [{"class_id": index, "name": name} for index, name in enumerate(names)],
        }
    elif transfer_source_asset is not None:
        names = _source_class_names(transfer_source_asset.get("names"))
        source = {
            "kind": "mother_model" if names else "architecture_only",
            "asset_id": str(transfer_source_asset.get("asset_id") or ""),
            "base_version_id": None,
            "sha256": str(base_contract.get("base_model_sha256") or ""),
            "size_bytes": int(base_contract.get("base_model_size_bytes") or 0),
            "framework": framework,
            "task": str(transfer_source_asset.get("task") or "detect").strip().lower(),
            "architecture": "DetectionModel",
            "nc": len(names),
            "names": [{"class_id": index, "name": name} for index, name in enumerate(names)],
        }
    else:
        return
    try:
        plan = resolve_transfer_plan(
            source=source, target=target, requested_strategy=requested,
            mappings=raw_mappings, identity=identity,
        )
    except TransferPlanError as error:
        if requested == "auto" and not raw_mappings:
            # No verified identity to plan from: keep the legacy contract intact
            # instead of inventing a mapping or blocking an existing flow.
            return
        raise ValueError(f"{error.code}: {error}") from error
    contract["transfer_plan"] = plan
    contract["transfer_plan_digest"] = plan["plan_digest"]
    contract["transfer_plan_preview"] = public_preview(
        plan, source_label=str(contract.get("base_model_reference") or ""),
    )
    contract["model_initialization"] = {
        "schema_version": plan["schema_version"],
        "policy_version": plan["policy_version"],
        "plan_digest": plan["plan_digest"],
        "requested_strategy": plan["requested_strategy"],
        "resolved_strategy": plan["resolved_strategy"],
    }


def resolve_training_label_contract(
    data_dir: str | Path,
    project: str | Path,
    payload: Mapping[str, Any],
    algorithm: Mapping[str, Any],
    *,
    require_positive_evidence: bool = True,
    include_base_weight_digest: bool = True,
) -> dict[str, Any]:
    """Resolve the only label schema that may reach YOLO for this task.

    First training: user-selected labels from selected materials only.
    Iteration: the historical previous-version schema remains immutable, while
    NEW task labels are resolved through current canonical governance. Explicit
    merged_into decisions collapse inherited labels; plain inactive/missing
    labels fail closed. Mother-model classes never enter the contract.

    ``include_base_weight_digest=False`` is reserved for non-persisted role or
    selection-intent projections. All final training/freeze contracts retain
    the default True and rehash the exact selected checkpoint before use.
    """

    data_root = Path(data_dir).resolve()
    project_path = Path(project).resolve()
    project_order, catalog = _project_label_catalog(project_path)
    project_rank = {code: index for index, code in enumerate(project_order)}
    requested = _unique_codes(payload.get("train_labels") or [])
    invalid_catalog_requested = [code for code in requested if code not in catalog]
    if invalid_catalog_requested:
        raise ValueError(
            "本次选择包含非当前有效 canonical 标签: "
            + ", ".join(invalid_catalog_requested[:10])
        )
    temporary_requested = [code for code in requested if _temporary_or_unmapped_label(code)]
    if temporary_requested:
        raise ValueError(
            "本次选择包含临时/未知标签: " + ", ".join(temporary_requested[:10])
        )
    mother = str(payload.get("model") or "").strip()
    framework_value = str(payload.get("framework") or "ultralytics").strip().lower()
    previous, base_selection = _iteration_base(
        algorithm,
        mother,
        framework_value,
        str(payload.get("base_version_id") or ""),
    )
    base_contract = _frozen_base_contract(
        previous,
        base_selection,
        mother,
        framework_value,
        include_weight_digest=include_base_weight_digest,
    )

    inherited: list[dict[str, Any]] = []
    if previous is not None:
        inherited = _normalized_version_schema(previous.get("label_schema") or [])
        if not inherited:
            inherited = _legacy_snapshot_schema(data_root, previous)
        if not inherited:
            raise ValueError(
                "上一算法版本没有可恢复的标签合同；为避免类别错位，不能从项目全部标签或母模型自动猜测。"
                "请恢复上一版本 snapshot.json，或重新建立首个正确标签版本。"
            )

    inherited_codes = [str(item["code"]) for item in inherited]
    retained_inherited, merged_inherited, dropped_inherited = (
        _resolve_inherited_label_governance(project_path, inherited)
        if inherited
        else ([], {}, [])
    )
    retained_inherited_codes = [str(item["code"]) for item in retained_inherited]
    retained_inherited_set = set(retained_inherited_codes)
    available = (selected_material_label_codes(
        project_path,
        payload,
        positive_only=True,
    ) if require_positive_evidence else [])
    available_set = set(available)

    invalid_requested = [
        code for code in requested
        if code not in available_set and code not in retained_inherited_set
    ]
    if previous is None and not requested:
        # This is the earliest gate every real first-training request reaches,
        # including the intent/preflight callers that pass
        # ``require_positive_evidence=False``. Only on this failure branch, and
        # only with a real selected-material identity, classify the request:
        # zero positive evidence means the submission is a pure-negative first
        # training (typed admission refusal), while positive evidence that was
        # simply not selected stays an ordinary user error. The ordinary
        # validation itself is never removed or weakened.
        selected_ids = _selected_material_ids(payload)
        positive_evidence = (
            available
            if require_positive_evidence
            else (
                selected_material_label_codes(project_path, payload, positive_only=True)
                if selected_ids
                else []
            )
        )
        if selected_ids and not positive_evidence:
            raise base.TrainingAdmissionError(
                "TRAINING_FIRST_TRAINING_REQUIRES_POSITIVE",
                "首次训练的所有已选素材都没有正样本标注框；confirmed_empty 只能作为负样本，"
                "不能单独训练检测模型，请先补充带目标框的正样本。",
            )
        raise ValueError(
            "首次训练必须从已选素材实际携带的标签中至少选择一个；母算法自带类别不会自动继承。"
        )

    requested_new = [code for code in requested if code not in retained_inherited_set]
    schema_change_reasons = []
    if merged_inherited:
        schema_change_reasons.append("merged_labels")
    if requested_new:
        schema_change_reasons.append("added_labels")
    label_schema_changed = bool(schema_change_reasons)

    # Training always starts from model weights, never optimizer/trainer state.
    # Inherited class identity is retained; newly selected classes append to the
    # task schema. Training class_id is reindexed contiguously while canonical
    # project class identity remains separately auditable.
    effective = [dict(item) for item in retained_inherited]
    for code in requested_new:
        source = dict(catalog[code])
        canonical_project_class_id = int(
            source.pop("project_class_id", source.get("class_id", len(effective)))
        )
        source["code"] = code
        source["canonical_project_class_id"] = canonical_project_class_id
        source["class_id"] = len(effective)
        source["source"] = "selected_material"
        effective.append(source)

    if not effective:
        raise ValueError("本次训练没有任何有效标签")
    if [int(item.get("class_id", -1)) for item in effective] != list(range(len(effective))):
        raise ValueError("训练标签 class_id 必须连续为 0..N-1")

    mother_evidence: dict[str, Any] = {}
    transfer_source_asset: Mapping[str, Any] | None = None
    if previous is None and include_base_weight_digest and base_contract.get("base_model_sha256"):
        # Preserve the source checkpoint's real, ordered class IDs separately
        # from the dataset GT. Never interpret class 0 from an uploaded weight
        # as class 0 in the new algorithm merely because nc happens to match.
        from .mother_model_assets import list_assets

        source = next((item for item in list_assets(data_root)
                       if item.get("sha256") == base_contract["base_model_sha256"]
                       and item.get("validation_status") == "VERIFIED"
                       and item.get("trainable") is True), None)
        transfer_source_asset = source
        if source:
            original = _source_class_names(source.get("names"))
            relation = ""
            try:
                if original:
                    relation, reordered, label_mapping = _resolve_base_model_label_mapping(
                        original, effective, _normalize_base_label_mapping(payload),
                    )
                else:
                    # Older/official registrations may not carry class names.
                    # Preserve the prior compatibility contract: no guessed
                    # mapping and no silent reorder. Verified custom uploads
                    # always carry names and take the strict path above.
                    relation, reordered, label_mapping = "names_unavailable", effective, []
            except ValueError as error:
                # A partial or non-1:1 relationship is exactly what the frozen
                # transfer plan exists for: keep the user's target order and let
                # the plan decide per class. If no verified plan can be built the
                # historical strict error still applies unchanged.
                probe: dict[str, Any] = {
                    "effective_label_schema": [dict(item) for item in effective],
                    "framework": framework_value,
                    "algorithm_id": str(algorithm.get("id") or ""),
                }
                _attach_transfer_plan(
                    probe, payload=payload, previous=previous,
                    base_contract=base_contract, transfer_source_asset=source,
                    inherited=inherited, project_id=project_path.name,
                )
                if "transfer_plan" not in probe:
                    raise ValueError(str(error)) from error
                relation, reordered, label_mapping = "transfer_plan", effective, []
            if relation in {"same_order", "normalized_mapping", "explicit_mapping"}:
                # Keep the mother model's class-id order so the existing
                # detection head is not silently permuted.
                effective = reordered
            if relation in {"normalized_mapping", "explicit_mapping"}:
                if "base_model_class_mapping" not in schema_change_reasons:
                    schema_change_reasons.append("base_model_class_mapping")
                    label_schema_changed = True
            mother_evidence = {
                "base_model_asset_id": source["asset_id"],
                "base_model_original_names": original,
                "base_model_original_class_ids": list(range(len(original))),
                "base_model_original_task": source.get("task"),
                "base_model_class_relation": relation,
                "base_model_label_mapping": label_mapping,
                "base_model_label_mapping_confirmed": relation == "explicit_mapping",
                "base_model_label_evidence": (
                    "official_release_sha256" if source.get("verification_method") == "official_release_sha256"
                    else "sandbox_verified"
                ),
            }

    advanced_meta: dict[str, Any] = {}
    if payload.get("advanced_label_config"):
        previous_schema = inherited if previous is not None else ()
        mother_names = mother_evidence.get("base_model_original_names") or ()
        mother_relation = str(mother_evidence.get("base_model_class_relation") or "")
        mother_locked = bool(mother_names) and mother_relation not in {
            "different_class_count", "transfer_plan"}
        effective, advanced_meta = _apply_advanced_label_config(
            effective, payload.get("advanced_label_config"),
            previous_schema=previous_schema, mother_original_names=mother_names,
            mother_head_locked=mother_locked,
        )
        if advanced_meta:
            schema_change_reasons.append("advanced_label_config")
            label_schema_changed = True

    contract = {
        "schema_version": 1,
        "strict_target_negative_scope": True,
        "training_projection_policy": base.TRAINING_PROJECTION_POLICY_V3,
        "algorithm_id": str(algorithm.get("id") or ""),
        "available_material_label_codes": available,
        "requested_label_codes": requested,
        "requested_new_label_codes": requested_new,
        "inherited_label_codes": inherited_codes,
        "retained_inherited_label_codes": retained_inherited_codes,
        "merged_inherited_label_codes": merged_inherited,
        "dropped_inherited_label_codes": dropped_inherited,
        "effective_label_codes": [str(item["code"]) for item in effective],
        "effective_label_schema": effective,
        "label_schema_changed": label_schema_changed,
        "label_schema_change_reasons": schema_change_reasons,
        **base_contract,
        **mother_evidence,
        "base_training_mode": "previous_weights_init" if previous is not None else "mother_model_init",
        "strict_resume": False,
        "optimizer_state_resumed": False,
        "mother_model_labels_inherited": False,
        "project_label_count": len(project_rank),
        **advanced_meta,
    }
    _attach_transfer_plan(
        contract,
        payload=payload,
        previous=previous,
        base_contract=base_contract,
        transfer_source_asset=transfer_source_asset,
        inherited=inherited,
        project_id=project_path.name,
    )

    receipt_ids = _unique_codes([*(payload.get("train_image_ids") or []), *(payload.get("val_image_ids") or []),
        *(payload.get("selected_image_ids") or []), *(payload.get("image_ids") or []), *(payload.get("test_image_ids") or [])])
    receipts = open_annotation_repository(project_path).task_negative_receipts(task_negative_context(contract), receipt_ids)
    if receipts:
        contract["task_negative_confirmations"] = receipts
        contract["training_projection_policy"] = base.TRAINING_PROJECTION_POLICY_V4
    if invalid_requested and require_positive_evidence:
        # Missing class evidence requires an explicit task-level confirmation.
        # For a first model at least one requested class must still have real
        # positive evidence; the user cannot create a negative-only detector.
        acknowledged = bool(receipts) and (
            previous is not None or bool(set(available) & set(requested))
        )
        if not acknowledged:
            raise ValueError(
                "本次训练缺少 " + ", ".join(invalid_requested[:10])
                + " 正样本（标签不在已选素材的有效正样本中）；请先选择正样本，或在最终创建时确认本次目标范围。"
            )
    return contract


def _contract_for_project(project: Path) -> dict[str, Any] | None:
    contract = _LABEL_CONTRACT.get()
    if not contract:
        return None
    if Path(str(contract.get("project_path") or "")).resolve() != Path(project).resolve():
        return None
    return contract


def _scoped_label_schema(project: Path) -> list[dict[str, Any]]:
    contract = _contract_for_project(project)
    if contract is None:
        return _ORIGINAL_LABEL_SCHEMA(project)
    return [dict(item) for item in contract["effective_label_schema"]]


def _projection_digest(
    *,
    state: str,
    allowed: Sequence[str],
    selected_boxes: Sequence[Mapping[str, Any]],
    excluded_boxes: Sequence[Mapping[str, Any]],
    policy: str = base.TRAINING_PROJECTION_POLICY,
) -> str:
    payload = {
        "policy": policy,
        "source_annotation_state": str(state),
        "effective_label_codes": list(allowed),
        "selected_boxes": [dict(box) for box in selected_boxes],
        "excluded_boxes": [dict(box) for box in excluded_boxes],
    }
    return hashlib.sha256(
        json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()


def task_negative_context(contract):
    value = [str(contract.get("algorithm_id") or ""), sorted(contract.get("effective_label_codes") or [])]
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def task_negative_identity(row, contract):
    value = {"image_id": str(row.get("id") or row.get("image_id") or ""),
             "source_content_sha256": str(row.get("content_sha256") or ""),
             "annotation_version": int(row.get("annotation_version") or row.get("version") or 0),
             "annotation_hash": str(row.get("annotation_hash") or row.get("content_digest") or ""),
             "context_key": task_negative_context(contract)}
    value["receipt_id"] = hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
    return value


def _task_negative_processed(row):
    return (str(row.get("processing_status") or "").strip().lower() == "processed"
            or bool(row.get("cleaned_at")) or bool(row.get("clean_skipped")))


def task_negative_confirmable(row, contract):
    # Validate geometry/source flags using the existing role classifier, with
    # only task-local scope supplied. This never writes the formal annotation.
    state = str(row.get("annotation_state") or "unannotated")
    if state not in {"annotated", "confirmed_empty", "unannotated"}:
        return False
    if state == "unannotated" and (row.get("boxes") or not _task_negative_processed(row)):
        return False
    if row.get("_dataset_delete_claim") or row.get("_material_batch_delete_claim"):
        return False
    if len(str(row.get("content_sha256") or "")) != 64:
        return False
    candidate = dict(row, annotation_scope=list(contract.get("effective_label_codes") or []))
    if state == "unannotated":
        candidate["annotation_state"] = "confirmed_empty"
    return training_material_role(candidate, {"effective_label_codes": contract.get("effective_label_codes")})["role"] == "confirmed_negative"


def task_partial_scope_confirmable(row, contract):
    """A task-scoped human attestation can cover a missing *target* scope.

    Existing target boxes remain positive; original GT and its scope never
    change. Invalid/stale annotations and missing source identity stay blocked.
    """
    if str(row.get("annotation_state") or "") != "annotated":
        return False
    if row.get("_dataset_delete_claim") or row.get("_material_batch_delete_claim"):
        return False
    if len(str(row.get("content_sha256") or "")) != 64:
        return False
    issue = training_material_role(row, contract).get("scope_issue") or {}
    if issue.get("issue_type") != "partial_review_scope":
        return False
    required = set(contract.get("effective_label_codes") or [])
    if not any(str(box.get("label") or box.get("code") or "") in required for box in row.get("boxes") or []):
        return False
    candidate = dict(row, annotation_scope=list(contract.get("effective_label_codes") or []))
    return training_material_role(candidate, {"effective_label_codes": contract.get("effective_label_codes")})["role"] == "positive"


def apply_background_training_scope_confirmation(
    project: Path,
    *,
    task_id: str,
    project_id: str,
    payload: Mapping[str, Any],
    selected_image_ids: Sequence[str],
    contract: Mapping[str, Any],
) -> int:
    """Issue the *user-authorized* task-scope receipts after queued GT checks.

    The HTTP request only saves authenticated intent + revisions; it never
    declares images safe. This function runs within the material/GT fence,
    validates original truth, and fails all-or-nothing on unsafe images.
    Formal Ground Truth is never updated.
    """
    from .material_repository import MaterialRepository

    attestation = payload.get("training_background_confirmation")
    if not isinstance(attestation, Mapping):
        return 0
    original_train_ids = [str(item) for item in payload.get("train_image_ids") or ()]
    original_test_ids = [str(item) for item in payload.get("test_image_ids") or ()]
    selected_ids = [str(item) for item in selected_image_ids]
    if (
        attestation.get("schema_version") not in {1, 2}
        or not payload.get("review_all_training_backgrounds")
        or payload.get("admission_mode") != "background"
        or not str(attestation.get("actor_id") or "").strip()
        or str(attestation.get("task_id") or "") != task_id
        or str(attestation.get("project_id") or "") != project_id
        or str(attestation.get("algorithm_asset_id") or "") != str(payload.get("algorithm_asset_id") or "")
        or str(attestation.get("request_identity") or "") != str(payload.get("request_identity") or "")
        or sorted(attestation.get("train_image_ids") or ()) != sorted(original_train_ids)
        or sorted(attestation.get("test_image_ids") or ()) != sorted(original_test_ids)
        or len(selected_ids) != len(set(selected_ids))
        or not set(selected_ids).issubset(original_train_ids)
        or set(selected_ids).intersection(original_test_ids)
    ):
        raise ValueError("TRAINING_BACKGROUND_CONFIRMATION_INVALID: 本次训练人工确认凭据不匹配")

    materials = open_material_repository(project)
    annotations = open_annotation_repository(project)
    if attestation.get("schema_version") == 2:
        original_ids = [*original_train_ids, *original_test_ids]
        expected = str(attestation.get("selected_input_fingerprint") or "")
        if not re.fullmatch(r"[0-9a-f]{64}", expected) or (
            training_background_selection_fingerprint(project, original_ids) != expected
        ):
            raise ValueError("TRAINING_BACKGROUND_CONFIRMATION_STALE: 本次所选素材或正式标注已变化，请重新核对并提交")
    elif (
        materials.current_revision() != attestation.get("material_revision")
        or annotations.current_revision() != attestation.get("annotation_revision")
    ):
        # v1 in-flight requests do not contain a selected-row snapshot. Keep
        # their original strict contract instead of retroactively weakening it.
        raise ValueError("TRAINING_BACKGROUND_CONFIRMATION_STALE: 训练素材或正式标注已变化，请重新核对并提交")

    rows = _ORIGINAL_SELECTED_PROJECT_IMAGES(materials, project, selected_ids)
    if len(rows) != len(selected_ids) or {str(row.get("id") or "") for row in rows} != set(selected_ids):
        raise ValueError("TRAINING_BACKGROUND_CONFIRMATION_STALE: 训练素材已变化，请重新选择")

    confirmed = {str(receipt.get("receipt_id") or "") for receipt in contract.get("task_negative_confirmations") or ()}
    required = set(contract.get("effective_label_codes") or ())
    pending = []
    seen = set()
    for row in rows:
        role = training_material_role(row, contract)["role"]
        if role == "pending_review":
            if not (task_negative_confirmable(row, contract) or task_partial_scope_confirmable(row, contract)):
                raise ValueError("TRAINING_BACKGROUND_CONFIRMATION_UNSAFE: 存在不可批量确认的正式标注问题")
        elif role == "positive":
            present = {
                str(box.get("label") or box.get("code") or "").strip()
                for box in row.get("boxes") or ()
                if str(box.get("label") or box.get("code") or "").strip() in required
            }
            if not present or len(present) == len(required):
                continue
        else:
            continue
        evidence = task_negative_identity(row, contract)
        receipt_id = evidence["receipt_id"]
        if receipt_id not in confirmed and receipt_id not in seen:
            pending.append(evidence)
            seen.add(receipt_id)
    if pending:
        annotations.confirm_task_negatives(
            task_negative_context(contract), pending,
            {"actor_id": str(attestation["actor_id"]), "action": "explicit_background_training_scope_confirmation", "task_id": task_id},
        )
    return len(pending)


def training_material_scope_issue(
    row: Mapping[str, Any],
    contract: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Return the task-specific review gap without changing formal GT.

    This is the shared admission/projection rule.  A legacy positive row with
    no explicit scope proves only the labels that have boxes; every other task
    label still needs explicit human review.  New code must never manufacture
    ``*`` or widen the persisted scope here.
    """
    required = _unique_codes(contract.get("effective_label_codes") or [])
    state = str(row.get("annotation_state") or "unannotated")
    scope = _unique_codes(row.get("annotation_scope") or [])
    boxes = [dict(box) for box in (row.get("boxes") or [])]
    present = _unique_codes(
        box.get("label") or box.get("code") for box in boxes
    )
    reviewed = set(scope)
    if state == "annotated" and not reviewed:
        reviewed = set(present)

    if state not in {"annotated", "confirmed_empty"}:
        issue_type = "missing_annotation"
        missing = sorted(set(required))
    else:
        wildcard_reviewed = "*" in reviewed
        if contract.get("strict_target_negative_scope") and not (set(present) & set(required)):
            wildcard_reviewed = False
        missing = [] if wildcard_reviewed else sorted(set(required) - reviewed)
        if not missing:
            return None
        issue_type = "partial_review_scope"

    return {
        "image_id": str(row.get("id") or row.get("image_id") or ""),
        "issue_type": issue_type,
        "annotation_state": state,
        "annotation_scope": scope,
        "required_label_codes": required,
        "missing_label_codes": missing,
    }


def training_material_role(row: Mapping[str, Any], contract: Mapping[str, Any]) -> dict[str, Any]:
    """Classify authoritative formal GT against the complete task review scope."""
    issue = training_material_scope_issue(row, contract)
    required = set(_unique_codes(contract.get("effective_label_codes") or []))
    boxes = list(row.get("boxes") or [])
    annotation_source = str(row.get("annotation_source_content_sha256") or "").strip().lower()
    current_source = str(row.get("content_sha256") or "").strip().lower()
    stale_source = bool(annotation_source and current_source and annotation_source != current_source)
    if (row.get("source_available") is False or stale_source or
            any(row.get(key) for key in ("annotation_needs_review", "external_annotation_needs_review", "needs_review"))):
        return {"role": "pending_review", "scope_issue": {
            "image_id": str(row.get("id") or row.get("image_id") or ""),
            "issue_type": "annotation_needs_review", "missing_label_codes": sorted(required)}}
    try:
        for box in boxes:
            if all(key in box for key in ("x1", "y1", "x2", "y2")):
                values = [float(box[key]) for key in ("x1", "y1", "x2", "y2")]
                valid = values[2] > values[0] >= 0 and values[3] > values[1] >= 0
            else:
                values = [float(box[key]) for key in ("cx", "cy", "w", "h")]
                valid = values[2] > 0 and values[3] > 0
            if row.get("width") and row.get("height"):
                base._yolo_line(box, float(row["width"]), float(row["height"]), 0)
            if not valid or not all(math.isfinite(v) for v in values):
                raise ValueError("invalid box")
        if str(row.get("annotation_state")) == "annotated" and not boxes:
            raise ValueError("empty positive GT")
        if str(row.get("annotation_state")) == "confirmed_empty" and boxes:
            raise ValueError("contradictory empty GT")
    except (KeyError, TypeError, ValueError):
        issue = {"image_id": str(row.get("id") or row.get("image_id") or ""),
                 "issue_type": "invalid_annotation", "missing_label_codes": sorted(required)}
    if issue and issue.get("issue_type") in {"missing_annotation", "partial_review_scope"}:
        identity = task_negative_identity(row, contract)
        if any(e.get("receipt_id") == identity["receipt_id"] for e in contract.get("task_negative_confirmations") or []):
            issue = None
    if not required or issue is not None:
        return {"role": "pending_review", "scope_issue": issue}
    positive = any(str(box.get("label") or box.get("code") or "").strip() in required for box in boxes)
    return {"role": "positive" if positive else "confirmed_negative", "scope_issue": None}


def confirmed_negative_ids(
    repository: Any,
    annotations: Any,
    image_ids: Sequence[str],
    contract: Mapping[str, Any],
    *,
    require_zero_boxes: bool = False,
) -> set[str]:
    """Return the ids whose formal GT is a confirmed negative for this task.

    This is the single negative-qualification truth for the picker, creation,
    freeze and prepare paths. Membership in either negative pool is never enough
    on its own: an unannotated, pending-review, unconfirmed or target-bearing
    material cannot stand in as a formal negative sample. A legal zero-target
    confirmation is honoured through ``training_material_role`` exactly as the
    picker does, including task-level confirmation receipts for this contract.

    ``require_zero_boxes`` adds the public-pool contract: a pool member may not
    keep *any* current formal target box, even for a label outside this task's
    scope. Legacy pool rows that were never transferred stay excluded until the
    explicit transfer clears their current GT.
    """
    ids = [str(value) for value in dict.fromkeys(image_ids) if str(value or "").strip()]
    if ids:
        # Freeze/union payloads do not always carry the material ids in the keys
        # the label contract inspects, so load the task-local confirmations for
        # exactly this batch before classifying the roles.
        receipts = annotations.task_negative_receipts(task_negative_context(contract), ids)
        known = {str(item.get("receipt_id")) for item in contract.get("task_negative_confirmations") or []}
        extra = [item for item in receipts or [] if str(item.get("receipt_id")) not in known]
        if extra:
            contract = {**contract, "task_negative_confirmations": [
                *(contract.get("task_negative_confirmations") or []), *extra]}
    confirmed = set()
    for offset in range(0, len(ids), 500):
        rows = repository.get_many(ids[offset:offset + 500])
        truth = annotations.get_many([row["id"] for row in rows])
        for row in rows:
            annotation = truth.get(row["id"], {})
            candidate = {**row, "annotation_state": annotation.get("annotation_state", "unannotated"),
                         "boxes": annotation.get("boxes") or [],
                         "annotation_scope": annotation.get("annotation_scope") or [],
                         "annotation_version": int(annotation.get("version") or 0),
                         "annotation_hash": str(annotation.get("content_digest") or ""),
                         "annotation_source_content_sha256": str(annotation.get("source_content_sha256") or "")}
            if training_material_role(candidate, contract)["role"] == "confirmed_negative":
                if require_zero_boxes and candidate["boxes"]:
                    continue
                confirmed.add(str(row["id"]))
    return confirmed


def project_training_rows(
    rows: Sequence[Mapping[str, Any]],
    contract: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Project formal GT to one task schema while preserving excluded-object truth."""
    allowed_order = _unique_codes(contract.get("effective_label_codes") or [])
    allowed = set(allowed_order)
    projected: list[dict[str, Any]] = []
    for original in rows:
        row = dict(original)
        if contract.get("strict_target_negative_scope"):
            row["strict_target_negative_scope"] = True
        state = str(row.get("annotation_state") or "unannotated")
        raw_scope = [str(value) for value in row.get("annotation_scope") or []]
        boxes = [dict(box) for box in (row.get("boxes") or [])]
        selected_boxes = [
            box for box in boxes
            if str(box.get("label") or box.get("code") or "").strip() in allowed
        ]
        excluded_boxes = [
            box for box in boxes
            if str(box.get("label") or box.get("code") or "").strip() not in allowed
        ]
        present = sorted({
            str(box.get("label") or box.get("code") or "").strip()
            for box in boxes
            if str(box.get("label") or box.get("code") or "").strip()
        })
        source_annotation_state = str(
            row.get("source_annotation_state") or state
        )
        row["source_annotation_state"] = source_annotation_state
        source_annotation_hash = str(
            row.get("source_annotation_hash")
            or row.get("annotation_hash")
            or row.get("content_digest")
            or ""
        ).strip().lower()
        if source_annotation_hash:
            row["source_annotation_hash"] = source_annotation_hash
        if "source_labels" in row:
            row["source_labels"] = sorted({
                str(value).strip()
                for value in (row.get("source_labels") or [])
                if str(value).strip()
            })
        else:
            row["source_labels"] = present

        scope_issue = (
            training_material_role(row, contract)["scope_issue"]
            if contract.get("training_projection_policy") in {base.TRAINING_PROJECTION_POLICY_V3, base.TRAINING_PROJECTION_POLICY_V4}
            else training_material_scope_issue(row, contract)
        )
        if scope_issue is not None:
            missing = list(scope_issue["missing_label_codes"])
            if scope_issue["issue_type"] == "missing_annotation":
                raise ValueError(
                    f"训练素材 {scope_issue['image_id']} 尚未形成正式标注"
                )
            raise ValueError(
                f"训练素材 {scope_issue['image_id']} "
                "标注审核范围未覆盖本次算法的全部标签: "
                + ", ".join(missing[:5])
            )

        policy = str(contract.get("training_projection_policy") or base.TRAINING_PROJECTION_POLICY)
        # Never accept task-local projection claims from incoming material metadata.
        for key in ("training_excluded_boxes", "training_projection_policy", "training_projection_digest",
                    "task_negative_confirmation"):
            row.pop(key, None)
        if excluded_boxes or policy in {base.TRAINING_PROJECTION_POLICY_V3, base.TRAINING_PROJECTION_POLICY_V4}:
            row["training_excluded_boxes"] = excluded_boxes
            row["training_projection_policy"] = policy
            row["training_projection_digest"] = _projection_digest(
                state=state,
                allowed=allowed_order,
                selected_boxes=selected_boxes,
                excluded_boxes=excluded_boxes,
                policy=policy,
            )

        scope_receipt = None
        if policy == base.TRAINING_PROJECTION_POLICY_V4:
            # A user-authorized receipt may cover missing target labels while
            # retaining existing positive boxes. It is bound to the original
            # annotation identity; no change is made to canonical project GT.
            evidence = task_negative_identity(original, contract)
            scope_receipt = next((item for item in contract.get("task_negative_confirmations") or []
                                  if item.get("receipt_id") == evidence["receipt_id"]), None)
            if scope_receipt:
                row["task_negative_confirmation"] = dict(scope_receipt)
                row["training_projection_digest"] = hashlib.sha256(
                    (row["training_projection_digest"] + evidence["receipt_id"]).encode()
                ).hexdigest()

        if policy == base.TRAINING_PROJECTION_POLICY_V4 and not selected_boxes:
            row.update(annotation_state="confirmed_empty", annotated=True, boxes=[], annotation_scope=sorted(allowed), negative_origin="reviewed_task_negative")
            state = "confirmed_empty"
            raw_scope = sorted(allowed)

        if state == "annotated":
            reviewed = {str(value).strip() for value in raw_scope if str(value).strip()}
            reviewed = reviewed or set(present)
            if selected_boxes:
                row["annotation_state"] = "annotated"
                row["annotated"] = True
                row["boxes"] = selected_boxes
                explicit = {value for value in raw_scope if value and value != "*"}
                row["annotation_scope"] = (
                    sorted(allowed) if "*" in reviewed or scope_receipt
                    else sorted((explicit & allowed) | {
                        str(box.get("label") or box.get("code") or "").strip()
                        for box in selected_boxes
                    })
                )
            elif excluded_boxes:
                # The materializer must redact every excluded region before this
                # task-local negative is allowed to reach train/validation loss.
                row["annotation_state"] = "confirmed_empty"
                row["annotated"] = True
                row["boxes"] = []
                row["annotation_scope"] = sorted(allowed)
                row["negative_origin"] = ("reviewed_task_negative" if policy == base.TRAINING_PROJECTION_POLICY_V3 else "redacted_unselected_labels")
            else:
                row["boxes"] = []
        else:
            row["annotation_state"] = state
            row["annotated"] = state in {"annotated", "confirmed_empty"}
            row["boxes"] = []
            row["annotation_scope"] = raw_scope
            if state == "confirmed_empty":
                row["negative_origin"] = str(
                    row.get("negative_origin") or "explicit_confirmed_empty"
                )

        # Persisted annotation_hash describes full project GT. The task snapshot
        # hashes projected truth plus training_projection_digest instead.
        row.pop("annotation_hash", None)
        projected.append(row)
    return projected


def _scoped_selected_project_images(materials, project: Path, image_ids: Sequence[str]):
    rows = _ORIGINAL_SELECTED_PROJECT_IMAGES(materials, project, image_ids)
    contract = _contract_for_project(project)
    if contract is None:
        return rows
    return project_training_rows(rows, contract)


def _install_scoped_training_hooks() -> None:
    if getattr(base, "_training_label_contract_installed", False):
        return
    base._label_schema = _scoped_label_schema
    base._selected_project_images = _scoped_selected_project_images
    base._training_label_contract_installed = True


def _algorithm_for_payload(project: Path, payload: Mapping[str, Any]) -> dict[str, Any]:
    algorithm_id = str(payload.get("algorithm_asset_id") or "").strip()
    algorithms = list_algorithms(project / "algorithms.json")
    algorithm = next((row for row in algorithms if str(row.get("id") or "") == algorithm_id), None)
    if algorithm is None:
        raise ValueError("training algorithm no longer exists")
    return algorithm


def _persist_version_contract(project: Path, task_id: str, contract: Mapping[str, Any]) -> None:
    """Patch only the completed version; never replace the whole algorithm graph."""
    path = project / "algorithms.json"
    algorithm_id = str(contract.get("algorithm_id") or "").strip()
    if not algorithm_id:
        return
    algorithm = next(
        (
            row
            for row in list_algorithms(path)
            if str(row.get("id") or "") == algorithm_id
        ),
        None,
    )
    if algorithm is None:
        return
    version = next(
        (
            row
            for row in (algorithm.get("versions") or [])
            if str(row.get("task_id") or row.get("job_id") or "") == str(task_id)
        ),
        None,
    )
    if version is None:
        return
    version_id = str(version.get("id") or "").strip()
    if not version_id:
        return

    persisted_contract = {
        key: value
        for key, value in contract.items()
        if key != "project_path"
    }
    previous_contract = (
        dict(version.get("label_contract") or {})
        if isinstance(version.get("label_contract"), Mapping)
        else {}
    )
    update_algorithm_version(
        path,
        algorithm_id,
        version_id,
        {
            "label_schema": [
                dict(item)
                for item in contract.get("effective_label_schema") or []
            ],
            "label_codes": list(contract.get("effective_label_codes") or []),
            "label_contract": {
                **previous_contract,
                **persisted_contract,
                "strict_resume": False,
                "optimizer_state_resumed": False,
                "mother_model_labels_inherited": False,
            },
        },
        now=datetime.now(timezone.utc).isoformat(),
    )


class LabelContractTrainingHandler(base.TrainingHandler):
    def _contract(self, context, payload: Mapping[str, Any]) -> tuple[Path, dict[str, Any]]:
        project = self.data_dir / "projects" / context.task.project_id
        freeze_ref = str(payload.get("input_freeze_ref") or "").strip()
        if freeze_ref:
            frozen = context.artifacts.read_json(context.task.task_id, freeze_ref, default={})
            frozen_contract = (
                dict(frozen.get("label_contract") or {})
                if isinstance(frozen, Mapping)
                else {}
            )
            if frozen_contract:
                frozen_contract["project_path"] = str(project.resolve())
                return project, frozen_contract
        # Compatibility only for tasks created before submit-time label freezing.
        algorithm = _algorithm_for_payload(project, payload)
        contract = resolve_training_label_contract(self.data_dir, project, payload, algorithm)
        contract["project_path"] = str(project.resolve())
        return project, contract

    def _persist_result_contract(self, context, project: Path, contract: Mapping[str, Any]) -> None:
        result = context.artifacts.read_json(context.task.task_id, "result.json", default={})
        if isinstance(result, dict) and result:
            result["label_schema"] = [dict(item) for item in contract.get("effective_label_schema") or []]
            result["label_codes"] = list(contract.get("effective_label_codes") or [])
            result["label_contract"] = {
                key: value for key, value in contract.items() if key != "project_path"
            }
            context.artifacts.atomic_write_json(context.task.task_id, "result.json", result)
        _persist_version_contract(project, context.task.task_id, contract)
        job_path = project / "jobs" / context.task.task_id / "job.json"
        job = base._json(job_path, {})
        if isinstance(job, dict) and job:
            job["label_schema"] = [dict(item) for item in contract.get("effective_label_schema") or []]
            job["label_codes"] = list(contract.get("effective_label_codes") or [])
            job["label_contract"] = {
                key: value for key, value in contract.items() if key != "project_path"
            }
            base.atomic_write_json(job_path, job)

    def run(self, context):
        payload = context.artifacts.read_json(context.task.task_id, context.task.payload_ref, default={})
        if not isinstance(payload, dict):
            raise ValueError("training payload is invalid")
        project, contract = self._contract(context, payload)
        context.artifacts.atomic_write_json(
            context.task.task_id,
            "label-contract.json",
            {key: value for key, value in contract.items() if key != "project_path"},
        )
        token = _LABEL_CONTRACT.set(contract)
        try:
            outcome = super().run(context)
        finally:
            _LABEL_CONTRACT.reset(token)
        self._persist_result_contract(context, project, contract)
        return outcome

    def recover(self, context):
        committed = self._committed(context)
        if committed:
            result = context.artifacts.read_json(context.task.task_id, committed, default={})
            snapshot = context.artifacts.read_json(context.task.task_id, "snapshot.json", default={})
            schema = list((result or {}).get("label_schema") or (snapshot or {}).get("label_schema") or [])
            if schema:
                project = self.data_dir / "projects" / context.task.project_id
                contract = dict((result or {}).get("label_contract") or {})
                contract.update(
                    algorithm_id=str((result or {}).get("label_contract", {}).get("algorithm_id") or context.task.project_id),
                    effective_label_schema=schema,
                    effective_label_codes=[str(item.get("code")) for item in schema if item.get("code")],
                )
                # Prefer the actual algorithm id from the persisted task payload.
                payload = context.artifacts.read_json(context.task.task_id, context.task.payload_ref, default={})
                if isinstance(payload, dict):
                    contract["algorithm_id"] = str(payload.get("algorithm_asset_id") or contract.get("algorithm_id") or "")
                self._persist_result_contract(context, project, contract)
            partial = ((result.get("training_report") or {}).get("test_result") or {}).get("status") == "failed"
            return (TaskStatus.PARTIAL_SUCCESS if partial else TaskStatus.SUCCEEDED), committed
        return self.run(context)


def worker_registration(data_dir: Path):
    _install_scoped_training_hooks()
    return {
        "handlers": {TaskKind.TRAINING: LabelContractTrainingHandler(data_dir)},
        "capabilities": {"training.ultralytics"},
    }
