"""Independent model evaluation: qualification, frozen plan and benchmark identity.

This module owns the *read-only* half of an independent evaluation. It never
trains, never writes a model and never touches the training report:

* qualification separates formal ground truth, formally confirmed negatives,
  unannotated material, and material whose history cannot be proven clean;
* the plan freezes exact content, exact labels and the exact class map, so two
  versions can be compared only when they saw byte-identical inputs;
* the benchmark identity is the existing ``build_evaluation_benchmark_scope``
  scope, so an independent evaluation is directly comparable with a training Test
  that used the same frozen cohort - and never comparable by name only.

Material may only enter through the existing frozen selection reference (SEL); a
list of browser-submitted IDs is never accepted as the authority.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from .training_evaluation import (
    build_evaluation_benchmark_scope,
    evaluation_benchmark_identity,
)

CONTRACT = "model-evaluation-plan-v1"
PROTOCOL = "blind_detection_v1"
#: One frozen evaluation cohort. Bounded on purpose: this is not a scale专项.
MAX_EVALUATION_IMAGES = 20000
MAX_PLAN_BYTES = 32 * 1024 * 1024
DEFAULT_IOU_THRESHOLDS = (0.5, 0.75)
TRAINING_INPUT_POLICY = "evaluation_frozen_v1"

VERIFIED_INDEPENDENT = "verified_independent"
ASSUMED_UNSEEN = "assumed_unseen"

ANNOTATED = "annotated"
CONFIRMED_EMPTY = "confirmed_empty"
UNANNOTATED = "unannotated"


def canonical_digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    ).hexdigest()


def normalize_params(protocol: str, operating_conf: Any, iou_thresholds: Any) -> dict[str, Any]:
    if str(protocol) != PROTOCOL:
        raise ValueError("不支持的评测协议")
    try:
        conf = float(operating_conf)
    except (TypeError, ValueError) as error:
        raise ValueError("评测置信度阈值无效") from error
    if not 0.0 < conf <= 1.0:
        raise ValueError("评测置信度阈值必须在 (0,1] 之间")
    thresholds = iou_thresholds if iou_thresholds is not None else DEFAULT_IOU_THRESHOLDS
    if not isinstance(thresholds, (list, tuple)) or not 1 <= len(thresholds) <= 10:
        raise ValueError("IoU 阈值必须为 1-10 个数值")
    values = []
    for item in thresholds:
        try:
            value = float(item)
        except (TypeError, ValueError) as error:
            raise ValueError("IoU 阈值必须是数值") from error
        if not 0.0 < value <= 1.0:
            raise ValueError("IoU 阈值必须在 (0,1] 之间")
        values.append(round(value, 4))
    return {"protocol": PROTOCOL, "operating_conf": round(conf, 4),
            "iou_thresholds": sorted(set(values))}


def _code_lines(boxes: Sequence[Mapping[str, Any]], width: float, height: float) -> list[str]:
    """GT lines in *code* space: ``code cx cy w h``.

    Code space is model independent, so the frozen ground truth can be rendered
    with each version's own class ids at execution time without changing what was
    frozen. Annotation boxes are stored in pixels; YOLO wants normalized centre
    form.
    """
    lines = []
    for box in boxes:
        code = str(box.get("label") or box.get("code") or "").strip()
        if not code:
            raise ValueError("标注缺少类别代码")
        try:
            if any(key in box for key in ("x1", "y1", "x2", "y2")):
                # Formal project GT stores pixel corners; the same dual format the
                # existing label-contract role classifier accepts.
                x1 = float(box.get("x1")); y1 = float(box.get("y1"))
                x2 = float(box.get("x2")); y2 = float(box.get("y2"))
                x, y, w, h = x1, y1, x2 - x1, y2 - y1
            else:
                x = float(box.get("x")); y = float(box.get("y"))
                w = float(box.get("w") if "w" in box else box.get("width"))
                h = float(box.get("h") if "h" in box else box.get("height"))
        except (TypeError, ValueError) as error:
            raise ValueError("标注框坐标无效") from error
        if w <= 0 or h <= 0:
            raise ValueError("标注框尺寸无效")
        if width <= 0 or height <= 0:
            raise ValueError("素材尺寸无效，无法生成评测标注")
        cx = min(1.0, max(0.0, (x + w / 2) / width))
        cy = min(1.0, max(0.0, (y + h / 2) / height))
        nw = min(1.0, max(0.0, w / width))
        nh = min(1.0, max(0.0, h / height))
        lines.append(f"{code} {cx:.6f} {cy:.6f} {nw:.6f} {nh:.6f}")
    return lines


def model_class_identity(
    labels: Sequence[Mapping[str, Any]], used_codes: Sequence[str],
) -> dict[str, Any]:
    """Bind the model's real output ids to the GT codes for one version.

    The mapping comes from the model artifact inspection, never from the labels
    that happen to appear in this cohort: re-numbering classes by sorted GT codes
    would silently score predictions against the wrong class as soon as the model
    order differs from that sort.
    """
    by_code: dict[str, list[int]] = {}
    code_by_id: dict[int, str] = {}
    for row in labels:
        try:
            class_id = int(row.get("class_id"))
        except (TypeError, ValueError) as error:
            raise ValueError("模型类别 ID 无效") from error
        code = str(row.get("code") or "").strip()
        if not code:
            raise ValueError("模型类别缺少代码")
        by_code.setdefault(code, []).append(class_id)
        if class_id in code_by_id:
            raise ValueError("模型类别 ID 重复")
        code_by_id[class_id] = code
    ambiguous = sorted(code for code, ids in by_code.items() if len(ids) > 1)
    if ambiguous:
        raise ValueError(f"模型类别代码重复，身份歧义：{','.join(ambiguous[:5])}")
    missing = [code for code in used_codes if code not in by_code]
    if missing:
        raise ValueError(f"模型缺少评测标注类别：{','.join(sorted(missing)[:5])}")
    used = [{"code": code, "class_id": by_code[code][0]} for code in sorted(used_codes)]
    identity = {
        "labels": [{"class_id": int(row["class_id"]), "code": str(row["code"])}
                   for row in sorted(labels, key=lambda item: int(item["class_id"]))],
        "used": used,
    }
    identity["digest"] = canonical_digest(used)
    return identity




def qualify_selection(
    *,
    materials,
    annotations,
    usage,
    project_id: str,
    algorithm_id: str,
    image_ids: Sequence[str],
    ancestor_algorithm_ids: Sequence[str] = (),
) -> dict[str, Any]:
    """Server-side qualification of a frozen selection.

    Counts are computed from disjoint facts; the caller must never derive the final
    count by arithmetic on the response, because categories can overlap by nature
    (an exposed image can also lack formal ground truth). ``eligible_image_ids`` is
    the only authoritative answer.

    ``ancestor_algorithm_ids`` applies the same permanent exclusion through proven
    ancestor algorithms: material those ancestors trained or validated on can never
    be an independent benchmark for the derived model either.
    """
    ordered = [str(value).strip() for value in image_ids]
    unique = list(dict.fromkeys(value for value in ordered if value))
    if len(unique) > MAX_EVALUATION_IMAGES:
        raise ValueError(f"单次独立评测最多 {MAX_EVALUATION_IMAGES} 张素材")
    rows = materials.get_many(unique)
    by_id = {str(row.get("id")): row for row in rows}
    missing = [value for value in unique if value not in by_id]
    present = [value for value in unique if value in by_id]

    history = usage.query_filter(
        project_id, algorithm_id,
        [by_id[value] for value in present],
        role="test",
    )
    history_by_id = history.get("by_image_id") or {}

    # Ancestor algorithms are queried with the same owner and the same frozen pixel
    # identities; known exposure there is permanent exclusion for this cohort too.
    ancestor_exposed: set[str] = set()
    ancestor_history_incomplete: list[str] = []
    for ancestor_id in dict.fromkeys(
            str(value) for value in ancestor_algorithm_ids if str(value or "").strip()):
        if ancestor_id == str(algorithm_id):
            continue
        observed = usage.query_filter(
            project_id, ancestor_id, [by_id[value] for value in present], role="test",
        )
        ancestor_exposed.update(str(value) for value in observed.get("excluded_image_ids") or [])
        if str(observed.get("coverage") or "") != "complete":
            ancestor_history_incomplete.append(ancestor_id)

    annotation_records: dict[str, Mapping[str, Any]] = {}
    for start in range(0, len(present), 500):
        annotation_records.update(annotations.get_many(present[start:start + 500]) or {})

    positives: list[str] = []
    negatives: list[str] = []
    unqualified: list[str] = []
    exposed: list[str] = []
    unknown_history: list[str] = []
    for image_id in present:
        state = str((annotation_records.get(image_id) or {}).get("annotation_state") or "").strip()
        item = history_by_id.get(image_id) or {}
        if item.get("excluded") or item.get("benchmark_protected") or image_id in ancestor_exposed:
            exposed.append(image_id)
            continue
        if not item.get("history_scope_complete", False) or item.get("state") == "unknown":
            unknown_history.append(image_id)
        if state == ANNOTATED:
            positives.append(image_id)
        elif state == CONFIRMED_EMPTY:
            negatives.append(image_id)
        else:
            unqualified.append(image_id)

    eligible = positives + negatives
    level = (VERIFIED_INDEPENDENT
             if not unknown_history and not ancestor_history_incomplete
             else ASSUMED_UNSEEN)
    return {
        "selected_count": len(ordered),
        "unique_count": len(unique),
        "missing_material_ids": missing[:200],
        "eligible_image_ids": eligible,
        "positive_image_ids": positives,
        "negative_image_ids": negatives,
        "historically_exposed_image_ids": exposed[:500],
        "unqualified_image_ids": unqualified[:500],
        "unknown_history_image_ids": unknown_history[:500],
        "ancestor_exposed_image_ids": sorted(ancestor_exposed)[:500],
        "ancestor_history_incomplete_algorithm_ids": ancestor_history_incomplete,
        "final_count": len(eligible),
        "historical_independence": level,
        "history_coverage": str(history.get("coverage") or "unknown"),
        "counts": {
            "selected": len(ordered),
            "unique": len(unique),
            "legal_positive": len(positives),
            "legal_negative": len(negatives),
            "excluded_historical_exposure": len(exposed),
            "excluded_unqualified": len(unqualified),
            "assumed_unseen": len(unknown_history),
            "final_evaluation_set": len(eligible),
        },
    }


def _snapshot_document(*, selection_ref: str, records: Sequence[Mapping[str, Any]],
                       label_schema: Sequence[Mapping[str, Any]], created_at: str) -> dict[str, Any]:
    """Snapshot v3-compatible truth so the existing benchmark scope builder applies."""
    return {
        "schema_version": 3,
        "snapshot_id": "evaluation_" + hashlib.sha256(selection_ref.encode()).hexdigest()[:24],
        "created_at": created_at,
        "label_schema": [dict(row) for row in label_schema],
        "test_image_ids": [str(row["image_id"]) for row in records],
        "images": [dict(row) for row in records],
    }


def _manifest_document(*, snapshot_id: str, members: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    return {
        "schema_version": 3,
        "snapshot_id": snapshot_id,
        "training_input_policy": TRAINING_INPUT_POLICY,
        "splits": {"train": [], "validation": [], "test": [dict(row) for row in members]},
    }


def freeze_plan(
    *,
    project_id: str,
    algorithm: Mapping[str, Any],
    versions: Sequence[Mapping[str, Any]],
    version_class_labels: Mapping[str, Sequence[Mapping[str, Any]]],
    selection_ref: str,
    evaluation_name: str,
    description: str,
    params: Mapping[str, Any],
    qualification: Mapping[str, Any],
    annotations,
    materials,
    created_at: str,
    ancestry: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Freeze one cohort and every version identity that will be evaluated.

    ``version_class_labels`` is the *model's own* ``{class_id, code}`` list per
    version, obtained from the artifact inspection. The frozen ground truth keeps
    class **codes**; each version renders its ids from its own list at execution
    time, which is what makes two versions with different index orders comparable
    without inventing a shared numbering.
    """
    image_ids = list(qualification.get("eligible_image_ids") or [])
    if not image_ids:
        raise ValueError("没有符合独立评测资格的素材")
    rows = {str(row.get("id")): row for row in materials.get_many(image_ids)}
    records: dict[str, Mapping[str, Any]] = {}
    for start in range(0, len(image_ids), 500):
        records.update(annotations.get_many(image_ids[start:start + 500]) or {})

    codes: set[str] = set()
    for image_id in image_ids:
        for box in (records.get(image_id) or {}).get("boxes") or []:
            code = str(box.get("label") or box.get("code") or "").strip()
            if code:
                codes.add(code)
    if not codes:
        raise ValueError("评测素材没有任何正式标注类别，无法评测")
    used_codes = sorted(codes)
    # Scope identity only: a stable enumeration of the frozen GT codes. It is
    # never used as an inference class id.
    label_schema = [{"code": code, "class_id": index} for index, code in enumerate(used_codes)]

    truth: list[dict[str, Any]] = []
    manifest_members: list[dict[str, Any]] = []
    for image_id in image_ids:
        row = rows.get(image_id)
        record = records.get(image_id) or {}
        if row is None:
            raise ValueError(f"冻结素材已不可用：{image_id}")
        content_sha = str(row.get("content_sha256") or "").strip().lower()
        if len(content_sha) != 64:
            raise ValueError(f"素材缺少内容摘要：{image_id}")
        width = float(row.get("width") or 0)
        height = float(row.get("height") or 0)
        lines = _code_lines(record.get("boxes") or [], width, height)
        label_text = "\n".join(lines)
        label_sha = hashlib.sha256(label_text.encode("utf-8")).hexdigest()
        truth.append({
            "image_id": image_id,
            "role": "test",
            "content_sha256": content_sha,
            "annotation_hash": label_sha,
            "annotation_state": str(record.get("annotation_state") or ""),
            "width": int(width),
            "height": int(height),
            "suffix": (Path(str(row.get("filename") or row.get("stored_name") or "")).suffix or ".jpg").lower(),
            "label_text": label_text,
        })
        manifest_members.append({
            "image_id": image_id,
            "source_content_sha256": content_sha,
            "content_sha256": content_sha,
            "label_sha256": label_sha,
            "training_input_policy": TRAINING_INPUT_POLICY,
        })

    snapshot = _snapshot_document(
        selection_ref=selection_ref, records=truth, label_schema=label_schema, created_at=created_at,
    )
    manifest = _manifest_document(snapshot_id=snapshot["snapshot_id"], members=manifest_members)
    scope = build_evaluation_benchmark_scope(snapshot, manifest)
    if not scope or scope.get("binding_level") != "bundle_verified":
        raise ValueError("评测基准身份未能建立完整绑定")

    frozen_versions = []
    for version in versions:
        version_id = str(version.get("id") or "")
        artifact_sha = str(version.get("model_sha256") or version.get("pretrained_sha256") or "").strip().lower()
        if len(artifact_sha) != 64:
            raise ValueError("模型版本缺少可核验的权重摘要")
        labels = version_class_labels.get(version_id)
        if not labels:
            raise ValueError(f"模型类别身份缺失：{version_id}")
        identity = model_class_identity(labels, used_codes)
        frozen_versions.append({
            "version_id": version_id,
            "version_name": str(version.get("version_name") or ""),
            "framework": str(version.get("framework") or ""),
            "artifact_id": str(version.get("artifact_id") or ""),
            "model_path": str(version.get("stored_path") or version.get("pretrained_model_path") or ""),
            "model_sha256": artifact_sha,
            "class_identity": identity,
        })
    if not frozen_versions:
        raise ValueError("至少选择一个模型版本")

    plan = {
        "contract": CONTRACT,
        "project_id": str(project_id),
        "algorithm_id": str(algorithm.get("id") or ""),
        "algorithm_name": str(algorithm.get("name") or ""),
        "evaluation_name": str(evaluation_name or "").strip()[:160],
        "description": str(description or "").strip()[:2000],
        "created_at": created_at,
        "selection_ref": selection_ref,
        "selection_digest": canonical_digest(truth),
        # Frozen GT codes, in the order used for the version-independent label
        # schema. Per-version ids live in versions[].class_identity.
        "ground_truth_codes": used_codes,
        "label_schema": label_schema,
        "protocol": dict(params),
        "versions": frozen_versions,
        "images": truth,
        "benchmark_scope": scope,
        "historical_independence": str(qualification.get("historical_independence") or ASSUMED_UNSEEN),
        # Real recursive provenance of the evaluated models. It is part of the
        # confirmation identity: new ancestor evidence must force a new confirmation.
        "model_ancestry": dict(ancestry or {"ancestry": [], "unknown_parent_version_ids": [],
                                            "cycle_evidence": [], "complete": False}),
        "qualification": {
            key: qualification.get(key) for key in (
                "counts", "historical_independence", "history_coverage",
                "historically_exposed_image_ids", "unqualified_image_ids", "unknown_history_image_ids",
                # Ancestor-history evidence is part of the frozen benchmark identity.
                "ancestor_exposed_image_ids", "ancestor_history_incomplete_algorithm_ids",
                "ancestry_complete", "ancestry_unknown", "ancestry_cycles", "ancestry_downgraded",
            )
        },
    }
    plan["plan_digest"] = canonical_digest(plan)
    encoded = json.dumps(plan, ensure_ascii=False, sort_keys=True).encode("utf-8")
    if len(encoded) > MAX_PLAN_BYTES:
        raise ValueError("评测计划体积超过上限，请缩小评测素材范围")
    return plan


CONFIRMATION_CONTRACT = "model-evaluation-confirmation-v1"
_CONFIRMATION_FIELDS = (
    "project_id", "algorithm_id", "selection_ref", "selection_digest",
    "ground_truth_codes", "label_schema", "protocol", "versions", "images",
    "benchmark_scope", "historical_independence", "qualification", "model_ancestry",
)


def confirmation_digest(plan: Mapping[str, Any]) -> str:
    """What exactly the user confirms before anything is created.

    It binds the project and algorithm, the frozen members with their content
    SHA256, the formal GT digest, every target model's weight digest and ordered
    class identity, the protocol parameters and the historical-independence
    evidence. Presentation (name, description) and timing are excluded on purpose:
    renaming a draft must not force another preview, while any real change must.
    """
    return canonical_digest({"contract": CONFIRMATION_CONTRACT,
                             **{key: plan.get(key) for key in _CONFIRMATION_FIELDS}})


REPORT_CONTRACT = "model-evaluation-report-v2"


def report_content_digest(truth: Mapping[str, Any]) -> str:
    """Stable identity of one published evaluation report.

    Binds the report's real content, its frozen identity and its execution identity:
    evaluation, Task, project, algorithm, model version, plan, weight digest,
    benchmark, protocol, metrics/classes/curves/confusion matrix, the bounded sample
    evidence and the execution generation. Timing is deliberately excluded.
    ``REPORT_CONTRACT`` versions the formula, so evidence written under another
    contract is never silently promoted to a comparable formal report.
    """
    return canonical_digest({"contract": REPORT_CONTRACT, **{
        key: truth.get(key) for key in (
            "evaluation_id", "task_id", "project_id", "algorithm_id", "version_id",
            "plan_digest", "model_sha256", "benchmark_scope", "protocol", "metrics",
            "per_class", "class_coverage", "weak_labels", "error_samples",
            "error_sample_count", "confidence_curves", "confidence_curve_protocol",
            "confusion_matrix", "execution_generation", "historical_independence",
            "image_count", "ground_truth_box_count", "prediction_box_count",
        )
    }})


def plan_evaluation_identity(plan: Mapping[str, Any], version: Mapping[str, Any]) -> dict[str, Any]:
    """The comparable identity of one version's run inside one frozen plan."""
    scope = dict(plan.get("benchmark_scope") or {})
    identity = {
        "plan_digest": str(plan.get("plan_digest") or ""),
        "version_id": str(version.get("version_id") or ""),
        "model_sha256": str(version.get("model_sha256") or ""),
        "class_identity_digest": str((version.get("class_identity") or {}).get("digest") or ""),
        "protocol": dict(plan.get("protocol") or {}),
        "benchmark_scope_id": str(scope.get("scope_id") or ""),
        "historical_independence": str(plan.get("historical_independence") or ""),
    }
    identity["evaluation_key"] = canonical_digest(identity)
    return identity


def strict_rank_evidence(record: Mapping[str, Any]) -> dict[str, Any]:
    """Reuse the existing strict-ranking evidence rule, never a bespoke one."""
    return evaluation_benchmark_identity(record)
