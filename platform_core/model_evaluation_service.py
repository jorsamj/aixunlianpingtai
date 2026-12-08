"""Business service for independent model evaluation (EVAL-01 / EVAL-02).

Router -> this service -> existing owners. The service owns three decisions and
nothing else:

1. **What may be evaluated** - a version qualifies only when its framework is the
   supported PT detection path and its recorded weight digest exists; material
   qualifies only through qualification over the frozen SEL set.
2. **What is frozen** - one immutable plan per (algorithm, cohort, protocol), plus
   one durable run row per version.
3. **What is admitted as work** - one existing ``MODEL_EVALUATION`` Task per
   version through the existing TaskRepository, with an immutable payload that
   names the plan digest. No scheduler, queue or evaluation engine is created.

The service never writes a training report, a version record or the current pointer.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from .errors import PlatformError
from .model_evaluation import (
    CONTRACT,
    MAX_EVALUATION_IMAGES,
    canonical_digest,
    confirmation_digest,
    freeze_plan,
    normalize_params,
    plan_evaluation_identity,
    qualify_selection,
    report_content_digest,
)
from .model_evaluation_store import ModelEvaluationStore
from .task_runtime import TaskKind, TaskRecord
from .task_runtime.payload_publications import PayloadPublicationIdentity
from .training_selection_reference import (
    read_selection, replay_selection_request, selection_request_scope,
)

PLAN_DIRECTORY = "model_evaluation_plans"
RESOURCE_KEY = "model.evaluation"
_SELECTION_PREFIX = "trainselection_"
_SUPPORTED_FRAMEWORKS = {"ultralytics"}


def _conflict(code: str, message: str, detail: str = "", solution: str = "") -> PlatformError:
    return PlatformError(code, message, detail, solution or "请调整后重试。", 409)


@dataclass(frozen=True)
class ModelEvaluationDependencies:
    data_dir: Callable[[], Path]
    project_dir: Callable[[str], Path]
    read_algorithm: Callable[[str, str], Mapping[str, Any] | None]
    task_repository: Callable[[], Any]
    task_artifacts: Callable[[], Any]
    store: Callable[[], ModelEvaluationStore]
    material_repository: Callable[[str], Any]
    annotation_repository: Callable[[str], Any]
    usage_index: Callable[[], Any]
    authorize_project: Callable[[str], None]
    now: Callable[[], str]
    #: Reads the model's own class identity ({class_id, code}) from its artifact.
    inspect_labels: Callable[[str], Mapping[str, Any]]
    #: Read-only recursive provenance of the evaluated versions (existing lineage owner).
    resolve_ancestry: Callable[[str, str, Sequence[str]], Mapping[str, Any]]


def plan_path(data_dir: Path, plan_digest: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{64}", str(plan_digest or "")):
        raise ValueError("invalid evaluation plan digest")
    return Path(data_dir).resolve() / PLAN_DIRECTORY / f"{plan_digest}.json"


def write_plan(data_dir: Path, plan: Mapping[str, Any]) -> Path:
    """Write the frozen plan once; the digest is its address and its proof."""
    digest = str(plan.get("plan_digest") or "")
    target = plan_path(data_dir, digest)
    if target.is_file():
        existing = json.loads(target.read_text(encoding="utf-8"))
        if str(existing.get("plan_digest")) != digest:
            raise _conflict("EVALUATION_PLAN_CONFLICT", "评测计划摘要冲突", digest)
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.with_suffix(".staging")
    staging.write_text(json.dumps(plan, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    staging.replace(target)
    return target


def read_plan(data_dir: Path, plan_digest: str) -> dict[str, Any]:
    path = plan_path(data_dir, plan_digest)
    if not path.is_file():
        raise PlatformError("EVALUATION_PLAN_MISSING", "评测计划不存在", plan_digest, "请重新发起评测。", 409)
    plan = json.loads(path.read_text(encoding="utf-8"))
    if str(plan.get("plan_digest")) != plan_digest or str(plan.get("contract")) != CONTRACT:
        raise PlatformError("EVALUATION_PLAN_CORRUPT", "评测计划摘要不一致", plan_digest, "请重新发起评测。", 409)
    return plan


_DIGEST = re.compile(r"[0-9a-f]{64}")


def _frozen_identity_defect(scope: Mapping[str, Any]) -> str:
    """Why a ``model_evaluation`` cohort does not carry a complete model identity.

    A cohort frozen for the evaluation purpose is only a benchmark when it names
    *which* models, with *which* weights and *which* ordered class mapping, were
    meant to be scored against it. Evidence frozen before that contract existed, or
    written partially, is not silently upgraded: the answer is a new freeze.
    """
    identities = scope.get("evaluation_model_identities")
    if not isinstance(identities, list) or not identities:
        return "NO_MODEL_IDENTITIES"
    bound = scope.get("evaluation_model_version_ids")
    if bound is None:
        single = str(scope.get("evaluation_model_version_id") or "")
        bound = [single] if single else []
    if not isinstance(bound, list):
        return "VERSION_SET_INVALID"
    bound_ids = sorted({str(value) for value in bound if str(value or "").strip()})
    if not bound_ids:
        return "NO_VERSION_SET"
    seen: set[str] = set()
    for row in identities:
        if not isinstance(row, Mapping):
            return "IDENTITY_ROW_INVALID"
        version_id = str(row.get("version_id") or "").strip()
        if not version_id:
            return "IDENTITY_VERSION_MISSING"
        if version_id in seen:
            return "IDENTITY_VERSION_DUPLICATED"
        seen.add(version_id)
        weight = str(row.get("model_sha256") or "").strip().lower()
        if not _DIGEST.fullmatch(weight):
            return "IDENTITY_WEIGHT_DIGEST_INVALID"
        if not _DIGEST.fullmatch(str(row.get("class_digest") or "").strip().lower()):
            return "IDENTITY_CLASS_DIGEST_INVALID"
        codes = row.get("class_codes")
        count = row.get("class_count")
        if not isinstance(codes, list) or not codes or not all(isinstance(code, str) and code for code in codes):
            return "IDENTITY_CLASS_CODES_INVALID"
        if not isinstance(count, int) or count != len(codes):
            return "IDENTITY_CLASS_COUNT_INVALID"
    if sorted(seen) != bound_ids:
        return "IDENTITY_VERSION_SET_MISMATCH"
    return ""


def _request_id(reference: str) -> str:
    if not re.fullmatch(_SELECTION_PREFIX + r"[0-9a-f]{32}", str(reference or "")):
        raise _conflict("EVALUATION_SELECTION_INVALID", "评测素材冻结引用无效", str(reference or ""))
    return str(uuid.UUID(hex=str(reference)[len(_SELECTION_PREFIX):]))


class ModelEvaluationService:
    def __init__(self, dependencies: ModelEvaluationDependencies):
        self.dependencies = dependencies

    # -- reads ------------------------------------------------------------
    def _algorithm(self, project_id: str, algorithm_id: str) -> Mapping[str, Any]:
        self.dependencies.authorize_project(project_id)
        algorithm = self.dependencies.read_algorithm(project_id, algorithm_id)
        if not isinstance(algorithm, Mapping):
            raise PlatformError("ALGORITHM_NOT_FOUND", "算法不存在", algorithm_id, "", 404)
        if str(algorithm.get("id") or "") != str(algorithm_id):
            raise PlatformError("ALGORITHM_ID_MISMATCH", "算法身份不一致", algorithm_id, "", 409)
        return algorithm

    def _frozen_selection(self, project_id: str, algorithm_id: str, reference: str,
                          version_ids: Sequence[str] = ()) -> list[str]:
        data_dir = self.dependencies.data_dir()
        request_id = _request_id(reference)
        receipt = replay_selection_request(data_dir, request_id)
        if not receipt:
            raise _conflict("EVALUATION_SELECTION_MISSING", "评测素材冻结引用不存在", reference)
        context = dict(receipt.get("context") or {})
        if str(context.get("project_id") or "") != str(project_id):
            raise _conflict("EVALUATION_SELECTION_SCOPE_MISMATCH", "评测素材不属于当前项目", "")
        if str(context.get("algorithm_id") or "") != str(algorithm_id):
            raise _conflict("EVALUATION_SELECTION_SCOPE_MISMATCH", "评测素材不属于当前算法", "")
        if str(context.get("role") or "") not in {"test", "validation"}:
            raise _conflict(
                "EVALUATION_SELECTION_ROLE_INVALID",
                "评测素材必须通过正式选中集以独立评测角色冻结",
                str(context.get("role") or ""),
            )
        # A cohort frozen for the model-evaluation purpose is bound to a target
        # version; consuming it for another version would silently change the
        # benchmark. Ordinary test-role selections keep their existing contract.
        scope = selection_request_scope(data_dir, reference)
        if str((scope or {}).get("selection_purpose") or "") == "model_evaluation":
            # The frozen collection bound real model identities (version, weight
            # digest, ordered class mapping). A cohort frozen for another weight or
            # class mapping is not the same benchmark, even if the version ids match.
            defect = _frozen_identity_defect(scope or {})
            if defect:
                raise _conflict(
                    "EVALUATION_SELECTION_IDENTITY_INCOMPLETE",
                    "评测素材未完整绑定目标模型身份",
                    defect,
                    "请为当前模型重新冻结评测素材。",
                )
            frozen_identities = sorted(
                ((scope or {}).get("evaluation_model_identities") or []),
                key=lambda row: str(row.get("version_id") or ""),
            )
            current = self._current_model_identities(project_id, algorithm_id, version_ids)
            comparable = lambda rows: [
                {"version_id": str(row.get("version_id") or ""),
                 "model_sha256": str(row.get("model_sha256") or ""),
                 "class_digest": str(row.get("class_digest") or "")}
                for row in rows
            ]
            if comparable(current) != comparable(frozen_identities):
                raise _conflict(
                    "EVALUATION_SELECTION_IDENTITY_MISMATCH",
                    "评测素材绑定的模型身份与当前所选版本不一致",
                    ",".join(str(row.get("version_id") or "") for row in current),
                    "请为当前模型重新冻结评测素材。",
                )
            raw_bound = (scope or {}).get("evaluation_model_version_ids")
            if raw_bound is None:
                single = str((scope or {}).get("evaluation_model_version_id") or "")
                raw_bound = [single] if single else []
            bound = sorted(str(value) for value in (raw_bound or []) if str(value or "").strip())
            selected = sorted(str(value) for value in version_ids if str(value or "").strip())
            if bound and selected and bound != selected:
                raise _conflict(
                    "EVALUATION_SELECTION_SCOPE_MISMATCH",
                    "评测素材绑定的是其他模型版本", bound,
                    "请为所选版本重新冻结评测素材。",
                )
        return self._pool_free_members(project_id, list(read_selection(
            data_dir, reference, context, allow_purpose="model_evaluation",
        )))

    def _pool_free_members(self, project_id: str, image_ids: Sequence[str]) -> list[str]:
        """Refuse any pool member (or a content alias of one) in an evaluation cohort.

        The picker already refuses to freeze such a cohort; this check keeps old
        frozen references and any other entrance from being evaluated.
        """
        ids = [str(value) for value in image_ids if str(value or "").strip()]
        if not ids:
            return []
        try:
            from .negative_pool import open_negative_pool
            answer = open_negative_pool(
                self.dependencies.material_repository(project_id)).restricted_identity(ids)
        except (OSError, ValueError) as error:
            raise _conflict(
                "EVALUATION_SELECTION_POOL_CHECK_FAILED",
                "评测素材的负样本池限制无法核验", str(error),
                "请稍后重试；该检查失败时不会开始评测。",
            ) from error
        blocked = sorted({str(value) for key in ('member_ids', 'alias_ids')
                          for value in (answer or {}).get(key) or ()})
        if blocked:
            raise _conflict(
                "EVALUATION_SELECTION_POOL_NOT_ALLOWED",
                "评测素材包含负样本池素材（含同内容别名），负样本池仅可用于训练",
                ",".join(blocked[:5]),
                "请重新冻结不含负样本池素材的独立评测集。",
            )
        return ids

    def _eligible_versions(self, algorithm: Mapping[str, Any], version_ids: Sequence[str]) -> list[dict[str, Any]]:
        rows = {str(row.get("id") or ""): row for row in algorithm.get("versions") or []}
        selected, missing, unsupported = [], [], []
        for version_id in dict.fromkeys(str(value) for value in version_ids):
            row = rows.get(version_id)
            if row is None:
                missing.append(version_id)
                continue
            framework = str(row.get("framework") or "").strip().lower()
            if framework not in _SUPPORTED_FRAMEWORKS:
                unsupported.append(f"{version_id}:{framework or 'unknown'}")
                continue
            sha = str(row.get("model_sha256") or row.get("pretrained_sha256") or "").strip().lower()
            if len(sha) != 64:
                unsupported.append(f"{version_id}:NO_WEIGHT_DIGEST")
                continue
            path = str(row.get("stored_path") or row.get("pretrained_model_path") or "").strip()
            if not path:
                unsupported.append(f"{version_id}:NO_MODEL_FILE")
                continue
            selected.append(row)
        if missing:
            raise PlatformError("EVALUATION_VERSION_NOT_FOUND", "所选模型版本不存在", ",".join(missing[:5]), "", 404)
        if unsupported:
            raise _conflict(
                "EVALUATION_VERSION_NOT_ELIGIBLE",
                "所选版本不满足本期独立评测资格",
                ",".join(unsupported[:5]),
                "本期仅支持已登记权重摘要的 PT 检测模型。",
            )
        if not selected:
            raise _conflict("EVALUATION_VERSION_REQUIRED", "至少选择一个模型版本")
        return selected

    def _version_class_labels(self, versions: Sequence[Mapping[str, Any]]) -> dict[str, list[dict[str, Any]]]:
        """Resolve each version's real class identity from existing owners.

        Preference order, and no guessing:
        1. the **frozen** training label binding recorded on the version
           (``model_metadata.frozen_weight_labels``), because that order is what
           the weights were trained with;
        2. otherwise the model artifact inspection (isolated PT inspection).
        If both exist and disagree the run is refused: a mismatched class identity
        would score predictions against the wrong class, which is worse than no
        evaluation at all.
        """
        from .model_metadata import frozen_label_identity

        labels_by_version: dict[str, list[dict[str, Any]]] = {}
        for version in versions:
            version_id = str(version.get("id") or "")
            try:
                identity = frozen_label_identity(dict(version))
            except (OSError, ValueError, RuntimeError):
                identity = None
            frozen = list(identity.get("canonical_codes") or []) if identity else None
            frozen_outputs = list(identity.get("output_names") or []) if identity else []
            inspected: list[dict[str, Any]] | None = None
            path = str(version.get("stored_path") or version.get("pretrained_model_path") or "").strip()
            if path:
                try:
                    payload = self.dependencies.inspect_labels(path)
                    inspected = [
                        {"class_id": int(row["class_id"]), "code": str(row["code"])}
                        for row in (payload or {}).get("labels") or []
                        if isinstance(row, Mapping) and str(row.get("code") or "").strip()
                    ] or None
                except (OSError, ValueError, RuntimeError) as error:
                    if not frozen:
                        raise _conflict(
                            "EVALUATION_MODEL_INSPECTION_FAILED", "无法读取模型类别身份",
                            f"{version_id}:{error}", "请确认模型文件完整且可被现有 PT 检视流程读取。",
                        ) from error
            if frozen:
                frozen_labels = [{"class_id": index, "code": str(code)}
                                 for index, code in enumerate(frozen)]
                if inspected and [row["code"] for row in inspected] != frozen_outputs:
                    raise _conflict(
                        "EVALUATION_CLASS_IDENTITY_CONFLICT", "冻结类别顺序与模型实际输出不一致",
                        version_id, "请核对该版本的冻结标签与模型文件后重试。",
                    )
                labels_by_version[version_id] = frozen_labels
                continue
            if inspected:
                labels_by_version[version_id] = inspected
                continue
            raise _conflict("EVALUATION_MODEL_CLASSES_MISSING", "模型没有可用的类别身份", version_id)
        return labels_by_version

    def _admission_hook(self, plan: Mapping[str, Any], project_id: str,
                        algorithm_id: str, task_id: str):
        """Reserve the Test role inside the Task's own SQLite transaction.

        The same connection is used, so a role conflict rolls the task row back with
        the reservation: no claimable task can exist without its reserved material.
        """
        usage = self.dependencies.usage_index()
        # The usage schema must exist before the Task transaction opens: creating it
        # inside would risk DDL that ends the caller's transaction.
        usage.ensure_schema_ready()
        snapshot = self._role_snapshot(plan)
        from .errors import PlatformError as _PlatformError

        def admit(connection):
            try:
                usage.record_selected_in(
                    connection, project_id, algorithm_id, task_id, snapshot,
                    enforce_isolation=True, ensure_schema=False,
                )
            except ValueError as error:
                raise _PlatformError(
                    "EVALUATION_ROLE_CONFLICT", "评测素材与活动的训练角色冲突",
                    str(error)[:300], "请等待相关训练结束，或改用未被训练占用的评测素材。", 409,
                ) from error

        return admit

    def _role_snapshot(self, plan: Mapping[str, Any]) -> dict[str, Any]:
        images = [{
            "image_id": str(row["image_id"]), "role": "test",
            "content_sha256": str(row["content_sha256"]),
            "annotation_hash": str(row["annotation_hash"]),
        } for row in plan.get("images") or []]
        return {"snapshot_id": "evaluation_" + str(plan.get("plan_digest") or "")[:24],
                "images": images}

    def _reserve_evaluation_role(self, plan: Mapping[str, Any], project_id: str,
                                 algorithm_id: str, task_id: str) -> None:
        """Claim the frozen cohort as a `test` role through the existing usage owner.

        This is the same role-reservation contract training uses, so an active
        training claim on the same material and an independent evaluation cannot
        silently coexist. Evidence is registered later, when inference really starts.
        """
        images = [{
            "image_id": str(row["image_id"]), "role": "test",
            "content_sha256": str(row["content_sha256"]),
            "annotation_hash": str(row["annotation_hash"]),
        } for row in plan.get("images") or []]
        snapshot = {"snapshot_id": "evaluation_" + str(plan.get("plan_digest") or "")[:24],
                    "images": images}
        try:
            self.dependencies.usage_index().record_selected(
                project_id, algorithm_id, task_id, snapshot, enforce_isolation=True,
            )
        except ValueError as error:
            raise _conflict(
                "EVALUATION_ROLE_CONFLICT", "评测素材与活动的训练角色冲突",
                str(error)[:300], "请等待相关训练结束，或改用未被训练占用的评测素材。",
            ) from error

    def _current_model_identities(self, project_id: str, algorithm_id: str,
                                  version_ids: Sequence[str]) -> list[dict[str, Any]]:
        """The authoritative identity of the selected versions, from the model owner."""
        from .model_identity import model_identity
        from .model_metadata import frozen_label_identity

        algorithm = self.dependencies.read_algorithm(project_id, algorithm_id) or {}
        versions = {str(row.get("id") or ""): row for row in algorithm.get("versions") or []}
        identities = []
        for version_id in sorted(str(value) for value in version_ids):
            row = versions.get(version_id)
            if row is None:
                raise _conflict("EVALUATION_VERSION_NOT_FOUND", "所选模型版本不存在", version_id)
            identity = frozen_label_identity(row) or {}
            codes = [str(code) for code in (identity.get("canonical_codes") or [])]
            if not codes:
                raise _conflict("EVALUATION_MODEL_CLASSES_MISSING", "模型没有可用的类别身份", version_id)
            try:
                identities.append(model_identity(row, codes))
            except ValueError as error:
                raise _conflict("EVALUATION_VERSION_NOT_ELIGIBLE", "模型身份证据不完整",
                                f"{version_id}:{error}", "请重新登记该版本模型。") from error
        return identities

    def _ancestry(self, project_id: str, algorithm_id: str,
                  version_ids: Sequence[str]) -> dict[str, Any]:
        """Recursive provenance from the existing lineage owner; never reassembled here."""
        try:
            value = self.dependencies.resolve_ancestry(
                project_id, algorithm_id, [str(row) for row in version_ids])
        except (OSError, ValueError) as error:
            return {"ancestry": [], "unknown_parent_version_ids": [str(error)[:200]],
                    "cycle_evidence": [], "complete": False}
        return dict(value or {})

    def _qualification(self, project_id: str, algorithm_id: str, reference: str,
                       version_ids: Sequence[str] = (),
                       ancestry: Mapping[str, Any] | None = None) -> dict[str, Any]:
        image_ids = self._frozen_selection(project_id, algorithm_id, reference, version_ids)
        if not image_ids:
            raise _conflict("EVALUATION_SET_EMPTY", "冻结评测集为空")
        if len(image_ids) > MAX_EVALUATION_IMAGES:
            raise _conflict("EVALUATION_SET_TOO_LARGE", f"单次评测最多 {MAX_EVALUATION_IMAGES} 张素材")
        ancestor_algorithms = sorted({
            str(row.get("algorithm_id") or "")
            for row in (ancestry or {}).get("ancestry") or []
            if isinstance(row, Mapping) and str(row.get("algorithm_id") or "")
        })
        qualification = qualify_selection(
            materials=self.dependencies.material_repository(project_id),
            annotations=self.dependencies.annotation_repository(project_id),
            usage=self.dependencies.usage_index(),
            project_id=project_id,
            algorithm_id=algorithm_id,
            image_ids=image_ids,
            ancestor_algorithm_ids=ancestor_algorithms,
        )
        if ancestry is not None:
            # Unknown or cyclic ancestor evidence can never be verified independence.
            complete = bool(ancestry.get("complete"))
            qualification["ancestry_complete"] = complete
            qualification["ancestry_unknown"] = list(
                ancestry.get("unknown_parent_version_ids") or [])
            qualification["ancestry_cycles"] = list(ancestry.get("cycle_evidence") or [])
            if not complete and qualification.get("historical_independence") == "verified_independent":
                qualification["historical_independence"] = "assumed_unseen"
                qualification["ancestry_downgraded"] = True
        return qualification

    def preview_eligibility(self, project_id: str, algorithm_id: str,
                            version_ids: Sequence[str], reference: str, *,
                            protocol: str = "blind_detection_v1",
                            operating_conf: Any = 0.25,
                            iou_thresholds: Any = (0.5, 0.75),
                            name: str = "", description: str = "") -> dict[str, Any]:
        algorithm = self._algorithm(project_id, algorithm_id)
        versions = self._eligible_versions(algorithm, version_ids)
        params = normalize_params(protocol, operating_conf, iou_thresholds)
        ancestry = self._ancestry(project_id, algorithm_id, [str(row.get("id")) for row in versions])
        qualification = self._qualification(
            project_id, algorithm_id, reference, [str(row.get("id")) for row in versions],
            ancestry=ancestry,
        )
        ground_truth_codes: list[str] = []
        preview_digest = ""
        plan: dict[str, Any] | None = None
        if qualification["final_count"]:
            # One qualification, one plan: the preview digest is the digest of the
            # very plan that a formal create would freeze, so the numbers the user
            # saw and the evidence they confirmed cannot diverge.
            try:
                plan = freeze_plan(
                    project_id=project_id,
                    algorithm=algorithm,
                    versions=versions,
                    version_class_labels=self._version_class_labels(versions),
                    selection_ref=reference,
                    evaluation_name=name,
                    description=description,
                    params=params,
                    qualification=qualification,
                    annotations=self.dependencies.annotation_repository(project_id),
                    materials=self.dependencies.material_repository(project_id),
                    created_at=self.dependencies.now(),
                    ancestry=ancestry,
                )
            except ValueError as error:
                raise _conflict(
                    "EVALUATION_PREVIEW_BLOCKED", "评测范围尚未满足执行条件",
                    str(error)[:500], "请调整评测素材或模型版本后重新预检。",
                ) from error
            preview_digest = confirmation_digest(plan)
            ground_truth_codes = list(plan.get("ground_truth_codes") or [])
        # The displayed model identity comes from the frozen plan, which is the same
        # evidence create will freeze. Nothing eligible means no plan: fall back to
        # the model owner's recorded identity and never invent a missing one.
        frozen_versions = {str(row.get("version_id")): row
                           for row in (plan or {}).get("versions") or []}
        cheap: dict[str, dict[str, Any]] = {}
        if not frozen_versions:
            try:
                cheap = {row["version_id"]: row
                         for row in self._current_model_identities(
                             project_id, algorithm_id,
                             [str(row.get("id")) for row in versions])}
            except PlatformError:
                cheap = {}
        version_rows = []
        for row in versions:
            version_id = str(row.get("id"))
            frozen = frozen_versions.get(version_id) or {}
            class_identity = dict(frozen.get("class_identity") or {})
            recorded = cheap.get(version_id) or {}
            used = [{"class_id": item.get("class_id"), "code": item.get("code")}
                    for item in class_identity.get("used") or []]
            ordered = [str(item.get("code")) for item in class_identity.get("labels") or []
                       if str(item.get("code") or "").strip()]
            version_rows.append({
                "version_id": version_id,
                "version_name": str(row.get("version_name") or ""),
                "model_sha256": str(frozen.get("model_sha256") or recorded.get("model_sha256") or ""),
                "class_digest": str(class_identity.get("digest") or recorded.get("class_digest") or ""),
                # The model's own ordered mapping, plus the codes this cohort uses.
                "class_codes": ordered or list(recorded.get("class_codes") or []),
                "class_count": (len(ordered) or int(recorded.get("class_count") or 0)),
                "cohort_class_codes": [str(item.get("code")) for item in used],
            })
        return {
            "ok": True,
            "algorithm_id": algorithm_id,
            "versions": version_rows,
            "counts": qualification["counts"],
            "historical_independence": qualification["historical_independence"],
            "history_coverage": qualification["history_coverage"],
            "final_image_count": qualification["final_count"],
            "blocked": qualification["final_count"] == 0,
            "protocol": params,
            "ground_truth_codes": ground_truth_codes,
            "preview_digest": preview_digest,
            "model_ancestry": ancestry,
            "ancestry_complete": bool(ancestry.get("complete")),
            "unknown_ancestor_count": len(ancestry.get("unknown_parent_version_ids") or []),
        }

    # -- writes -----------------------------------------------------------
    def _replay_batch(self, project_id: str, algorithm_id: str, batch_id: str,
                      existing_batch: Mapping[str, Any], now: str) -> dict[str, Any]:
        """Return the accepted batch exactly as it is, repairing only genuinely missing members.

        The accepted receipt belongs to the original request, so the frozen range and
        the current GT are never re-read here. A member whose Task was deleted is
        reported as such and is **not** recreated: a replay can recover a receipt, but
        it can never revive removed work. Only a member that never got its Task at all
        (a crash during the first acceptance) is completed, and only through the same
        pre_admit transaction the first acceptance uses.
        """
        store = self.dependencies.store()
        plan = read_plan(self.dependencies.data_dir(), existing_batch["plan_digest"])
        repository = self.dependencies.task_repository()
        artifacts = self.dependencies.task_artifacts()
        repaired: list[str] = []
        missing = []
        for version in plan.get("versions") or []:
            identity = plan_evaluation_identity(plan, version)
            evaluation_id = "meval_" + hashlib.sha256(
                json.dumps([identity["evaluation_key"], batch_id], sort_keys=True).encode()
            ).hexdigest()[:32]
            task_id = "modeleval-" + evaluation_id
            intent = {"evaluation_id": evaluation_id, "plan_digest": plan["plan_digest"],
                      "version_id": str(version["version_id"]), "algorithm_id": algorithm_id}
            run = store.get(project_id, evaluation_id)
            task = repository.get(task_id)
            if run is not None:
                # The member already exists: the stored run is the receipt. Never
                # recreate or re-reserve anything for it, but do not accept a Task
                # whose persisted payload proves another business identity.
                if task is None:
                    if repository.is_deleted(task_id, project_id=project_id):
                        # A deliberately removed Task is not a half-commit.
                        missing.append({
                            "evaluation_id": evaluation_id,
                            "version_id": str(version["version_id"]), "reason": "task_deleted",
                        })
                    else:
                        # A recorded business row whose Task never landed is a genuine
                        # half-commit: finish it through the same admission transaction
                        # instead of leaving it unrecoverable. No Task is revived here,
                        # because a tombstoned id takes the branch above.
                        task, _created = self._ensure_task(
                            repository, artifacts, task_id=task_id, project_id=project_id,
                            intent=intent,
                            pre_admit=self._admission_hook(plan, project_id, algorithm_id,
                                                           task_id),
                        )
                        store.bind_task(evaluation_id, task.task_id)
                        repaired.append(evaluation_id)
                else:
                    self._assert_task_identity(task, project_id=project_id, intent=intent,
                                               artifacts=artifacts)
                    if run.get("task_id") != task.task_id:
                        store.bind_task(evaluation_id, task.task_id)
                continue
            if task is not None:
                # The Task survived but its run row did not: verify the identity, then
                # re-establish the reservation only for a still-live Task.
                self._assert_task_identity(task, project_id=project_id, intent=intent,
                                           artifacts=artifacts)
                if str(task.status.value) in {"QUEUED", "RUNNING", "CANCEL_REQUESTED"}:
                    self._reserve_evaluation_role(plan, project_id, algorithm_id, task_id)
                store.create({
                    "evaluation_id": evaluation_id, "batch_id": batch_id,
                    "project_id": project_id, "algorithm_id": algorithm_id,
                    "version_id": str(version["version_id"]),
                    "evaluation_name": str(plan.get("evaluation_name") or ""),
                    "status": "QUEUED", "plan_digest": plan["plan_digest"],
                    "evaluation_key": identity["evaluation_key"],
                    "model_sha256": str(version["model_sha256"]),
                    "benchmark_scope_id": identity["benchmark_scope_id"],
                    "historical_independence": str(plan.get("historical_independence") or ""),
                    "protocol": plan.get("protocol") or {},
                    "benchmark_scope": plan.get("benchmark_scope") or {},
                    "created_at": now,
                })
                store.bind_task(evaluation_id, task_id)
                repaired.append(evaluation_id)
                continue
            if repository.is_deleted(task_id, project_id=project_id):
                # A deliberately removed Task is not a half-commit: report, never revive.
                missing.append({
                    "evaluation_id": evaluation_id, "version_id": str(version["version_id"]),
                    "reason": "task_deleted",
                })
                continue
            store.create({
                "evaluation_id": evaluation_id, "batch_id": batch_id,
                "project_id": project_id, "algorithm_id": algorithm_id,
                "version_id": str(version["version_id"]),
                "evaluation_name": str(plan.get("evaluation_name") or ""),
                "status": "QUEUED", "plan_digest": plan["plan_digest"],
                "evaluation_key": identity["evaluation_key"],
                "model_sha256": str(version["model_sha256"]),
                "benchmark_scope_id": identity["benchmark_scope_id"],
                "historical_independence": str(plan.get("historical_independence") or ""),
                "protocol": plan.get("protocol") or {},
                "benchmark_scope": plan.get("benchmark_scope") or {},
                "created_at": now,
            })
            repaired.append(evaluation_id)
            task, _created = self._ensure_task(
                repository, artifacts, task_id=task_id, project_id=project_id,
                intent=intent,
                pre_admit=self._admission_hook(plan, project_id, algorithm_id, task_id),
            )
            store.bind_task(evaluation_id, task.task_id)
        runs = store.list_batch(project_id, batch_id)
        return {
            "ok": True,
            "batch_id": batch_id,
            "plan_digest": existing_batch["plan_digest"],
            "benchmark_scope_id": runs[0]["benchmark_scope_id"] if runs else "",
            "historical_independence": runs[0]["historical_independence"] if runs else "",
            "image_count": len(plan.get("images") or []),
            "evaluations": [
                {"evaluation_id": run["evaluation_id"], "version_id": run["version_id"],
                 "task_id": run["task_id"], "status": run["status"]}
                for run in runs
            ],
            "repaired_evaluation_ids": repaired,
            "missing_evaluations": missing,
            "idempotent": True,
        }

    def create(self, project_id: str, algorithm_id: str, payload: Any, *, operator: str) -> dict[str, Any]:
        request_id = str(getattr(payload, "request_id", "") or "").strip()
        if request_id:
            try:
                if uuid.UUID(request_id).version != 4:
                    raise ValueError("not uuid4")
            except (ValueError, AttributeError) as error:
                raise _conflict("EVALUATION_REQUEST_ID_INVALID", "评测请求身份必须为 UUID4", request_id) from error
        reference = str(payload.selection_ref or "")
        params = normalize_params(payload.protocol, payload.operating_conf, payload.iou_thresholds)
        preview_digest = str(getattr(payload, "preview_digest", "") or "").strip().lower()
        # A model set is a set: replay identity never depends on the order the browser
        # happened to send. The confirmation digest is part of the intent as well.
        version_ids = sorted({str(value) for value in (payload.version_ids or [])
                              if str(value or "").strip()})
        store = self.dependencies.store()
        now = self.dependencies.now()
        batch_id = ("mevalbatch_" + request_id.replace("-", "") if request_id
                    else "mevalbatch_" + hashlib.sha256(
                        json.dumps([algorithm_id, reference, params], sort_keys=True).encode()
                    ).hexdigest()[:32])
        request_digest = canonical_digest({
            "project_id": project_id, "algorithm_id": algorithm_id,
            "versions": version_ids, "selection_ref": reference, "params": params,
            "name": str(getattr(payload, "name", "") or ""),
            "description": str(getattr(payload, "description", "") or ""),
            "preview_digest": preview_digest,
        })
        if request_id:
            existing_batch = store.batch(project_id, batch_id)
            if existing_batch is not None:
                # Replay first and read-only: an accepted receipt must survive a
                # deleted model version, an expired frozen range or changed GT. Only
                # the caller's project permission and the batch's own identity are
                # re-checked; no plan, selection or Task is re-evaluated.
                self.dependencies.authorize_project(project_id)
                if (str(existing_batch.get("project_id") or "") != str(project_id)
                        or str(existing_batch.get("algorithm_id") or "") != str(algorithm_id)):
                    raise _conflict("EVALUATION_REQUEST_SCOPE_MISMATCH",
                                    "该评测请求不属于当前项目或算法", batch_id)
                if existing_batch["request_digest"] != request_digest:
                    raise _conflict(
                        "EVALUATION_REQUEST_CONFLICT",
                        "同一评测请求身份对应了不同的评测内容", batch_id,
                        "请使用新的请求身份重新提交。",
                    )
                return self._replay_batch(project_id, algorithm_id, batch_id, existing_batch, now)
        algorithm = self._algorithm(project_id, algorithm_id)
        versions = self._eligible_versions(algorithm, list(payload.version_ids))
        ancestry = self._ancestry(project_id, algorithm_id, [str(row.get("id")) for row in versions])
        qualification = self._qualification(
            project_id, algorithm_id, reference,
            [str(row.get("id")) for row in versions],
            ancestry=ancestry,
        )
        if not qualification["final_count"]:
            raise _conflict(
                "EVALUATION_SET_NOT_QUALIFIED",
                "没有符合独立评测资格的素材",
                json.dumps(qualification["counts"], ensure_ascii=False),
            )
        version_labels = self._version_class_labels(versions)
        project_path = self.dependencies.project_dir(project_id)
        plan = freeze_plan(
            project_id=project_id,
            algorithm=algorithm,
            versions=versions,
            version_class_labels=version_labels,
            selection_ref=reference,
            evaluation_name=str(getattr(payload, "name", "") or ""),
            description=str(getattr(payload, "description", "") or ""),
            params=params,
            qualification=qualification,
            annotations=self.dependencies.annotation_repository(project_id),
            materials=self.dependencies.material_repository(project_id),
            created_at=now,
            ancestry=ancestry,
        )
        # The user confirms one exact scope. Recompute it from the facts that are
        # true right now and refuse a stale confirmation: same count but different
        # members, changed GT, changed weights, changed class mapping, changed
        # independence evidence or changed parameters must all be re-previewed.
        expected_preview = str(getattr(payload, "preview_digest", "") or "").strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", expected_preview):
            raise _conflict(
                "EVALUATION_PREVIEW_REQUIRED",
                "正式创建前必须先完成资格预检", "",
                "请先检查素材资格并确认评测范围。",
            )
        if confirmation_digest(plan) != expected_preview:
            raise _conflict(
                "EVALUATION_PREVIEW_STALE",
                "评测范围或证据已变化，原确认已失效", "",
                "请重新检查素材资格并确认后再提交。",
            )
        plan_file = write_plan(self.dependencies.data_dir(), plan)
        store.bind_batch(
            batch_id=batch_id, project_id=project_id, algorithm_id=algorithm_id,
            request_digest=request_digest, plan_digest=plan["plan_digest"], created_at=now,
        )
        # bind_batch is INSERT OR IGNORE: a concurrent submit with the same UUID4 may
        # have won. Read the winning row and refuse unless it is this exact request;
        # two writers must never continue with their own plan digests.
        winning = store.batch(project_id, batch_id)
        if (winning is None or winning["request_digest"] != request_digest
                or winning["plan_digest"] != plan["plan_digest"]):
            raise _conflict(
                "EVALUATION_REQUEST_CONFLICT",
                "同一评测请求身份已被其他并发请求受理", batch_id,
                "请使用新的请求身份重新提交。",
            )
        repository = self.dependencies.task_repository()
        artifacts = self.dependencies.task_artifacts()

        created = []
        for version in plan["versions"]:
            identity = plan_evaluation_identity(plan, version)
            evaluation_id = "meval_" + hashlib.sha256(
                json.dumps([identity["evaluation_key"], batch_id], sort_keys=True).encode()
            ).hexdigest()[:32]
            task_id = "modeleval-" + evaluation_id
            # The run is recorded *with* its deterministic Task identity from the
            # first write, so no concurrent request's compensation can mistake it for
            # an unbound row while the real Task is being admitted.
            record = store.create({
                "evaluation_id": evaluation_id,
                "batch_id": batch_id,
                "project_id": project_id,
                "algorithm_id": algorithm_id,
                "version_id": version["version_id"],
                "evaluation_name": plan["evaluation_name"],
                "status": "QUEUED",
                "plan_digest": plan["plan_digest"],
                "evaluation_key": identity["evaluation_key"],
                "model_sha256": version["model_sha256"],
                "benchmark_scope_id": identity["benchmark_scope_id"],
                "historical_independence": plan["historical_independence"],
                "protocol": params,
                "benchmark_scope": plan["benchmark_scope"],
                "task_id": task_id,
                "created_at": now,
            })
            try:
                task, task_created = self._ensure_task(
                    repository, artifacts, task_id=task_id, project_id=project_id,
                    intent={"evaluation_id": evaluation_id, "plan_digest": plan["plan_digest"],
                            "version_id": version["version_id"], "algorithm_id": algorithm_id},
                    pre_admit=self._admission_hook(plan, project_id, algorithm_id, task_id),
                )
            except BaseException:
                # The admission rolled back with its reservation. The recorded row is
                # kept as evidence (it carries its Task identity): deleting it here was
                # the only window in which a concurrently admitted Task could lose its
                # business record. A replay of the same request finishes the admission
                # through the same transaction; a tombstoned Task is never revived.
                raise
            if not task_created and str(task.status.value) in {
                    "QUEUED", "RUNNING", "CANCEL_REQUESTED"}:
                # A live Task survived without a bound run: re-establish its
                # reservation in its own transaction. A terminal Task is never
                # re-reserved.
                self._reserve_evaluation_role(plan, project_id, algorithm_id, task.task_id)
            if record.get("task_id") != task.task_id:
                store.bind_task(evaluation_id, task.task_id)
            created.append({"evaluation_id": evaluation_id, "version_id": version["version_id"],
                            "task_id": task.task_id, "status": record.get("status", "QUEUED")})
        return {
            "ok": True,
            "batch_id": batch_id,
            "plan_digest": plan["plan_digest"],
            "benchmark_scope_id": plan["benchmark_scope"]["scope_id"],
            "historical_independence": plan["historical_independence"],
            "image_count": len(plan["images"]),
            "class_count": len(plan["ground_truth_codes"]),
            "plan_file": str(plan_file.name),
            "evaluations": created,
        }

    def _task_intent(self, artifacts, task: TaskRecord) -> dict[str, Any]:
        """The persisted payload intent of an existing Task, read through its owner."""
        try:
            payload = artifacts.read_payload_version(task.task_id, task.payload_ref).data
        except (OSError, ValueError, KeyError) as error:
            raise _conflict(
                "EVALUATION_TASK_UNVERIFIED", "评测任务载荷不可读取，无法确认身份", task.task_id,
                "请人工核对该任务后再决定是否重新发起。",
            ) from error
        return dict(payload) if isinstance(payload, Mapping) else {}

    def _assert_task_identity(self, task: TaskRecord, *, project_id: str,
                              intent: Mapping[str, Any], artifacts) -> None:
        """An existing Task is only "the same work" when its persisted intent says so."""
        if task.kind is not TaskKind.MODEL_EVALUATION:
            raise _conflict("EVALUATION_TASK_CONFLICT", "评测任务类型冲突", task.task_id)
        if str(task.project_id) != str(project_id):
            raise _conflict("EVALUATION_TASK_CONFLICT", "评测任务项目冲突", task.task_id)
        stored = self._task_intent(artifacts, task)
        for key in ("evaluation_id", "plan_digest", "version_id", "algorithm_id"):
            if str(stored.get(key) or "") != str(intent.get(key) or ""):
                raise _conflict(
                    "EVALUATION_TASK_IDENTITY_MISMATCH",
                    "已存在的评测任务与本请求的业务身份不一致", f"{task.task_id}:{key}",
                    "不得复用该任务，请人工核对。",
                )

    def _ensure_task(self, repository, artifacts, *, task_id: str, project_id: str,
                     intent: Mapping[str, Any], pre_admit=None):
        """Return ``(task, created)``; never recreates a Task that was deliberately deleted.

        An existing Task is accepted only after its persisted payload proves the same
        evaluation, plan, version and algorithm. A tombstoned Task is a removed record,
        not a missing one: the original request can never revive it.
        """
        existing = repository.get(task_id)
        if existing is not None:
            self._assert_task_identity(existing, project_id=project_id, intent=intent,
                                       artifacts=artifacts)
            return existing, False
        if repository.is_deleted(task_id, project_id=project_id):
            raise _conflict(
                "EVALUATION_TASK_DELETED", "评测任务已被删除，不能用原请求复活", task_id,
                "历史回执仍可查询，但不会重新创建该任务。",
            )
        identity = PayloadPublicationIdentity(
            task_id=task_id, project_id=project_id, kind=TaskKind.MODEL_EVALUATION.value,
            phase="create", expected_ref="", expected_parent_attempt=0, intent=dict(intent),
        )
        payload = artifacts.prepare_payload_publication(identity, dict(intent))
        return repository.create(
            TaskRecord.new(task_id, project_id, TaskKind.MODEL_EVALUATION,
                           payload.version.payload_ref, RESOURCE_KEY,
                           # Only a worker that registered the evaluation runtime may
                           # claim this Task; a GPU-only training worker must not.
                           required_capabilities=("evaluation.runtime",)),
            artifacts=artifacts,
            pre_admit=pre_admit,
        ), True

    # -- result reads -----------------------------------------------------
    def _task_authority(self, record: Mapping[str, Any], project_id: str,
                        algorithm_id: str) -> dict[str, Any]:
        """The formal-success verdict of one run: the Task is the only authority.

        A business record that says SUCCEEDED proves only that a worker wrote a
        result. Formal success additionally needs the *own* Task to be the same
        evaluation, at the same execution generation, in its authoritative SUCCEEDED
        terminal state, with a stored report whose identity and digest still verify
        against the run, the plan and the frozen benchmark. Anything else is clearly
        reported as not formal instead of being presented as a finished evaluation.
        """
        task_id = str(record.get("task_id") or "")
        evaluation_id = str(record.get("evaluation_id") or "")
        business = str(record.get("status") or "")
        repository = self.dependencies.task_repository()
        task = repository.get(task_id) if task_id else None
        task_status = task.status.value if task is not None else ""
        reasons: list[str] = []
        state = ""

        def settle(value: str, reason: str = "") -> None:
            nonlocal state
            state = state or value
            if reason:
                reasons.append(reason)

        if task is None:
            settle("task_missing", "task_missing")
        else:
            if task.kind is not TaskKind.MODEL_EVALUATION:
                settle("identity_mismatch", "task_kind_mismatch")
            if str(task.project_id) != str(record.get("project_id")):
                settle("identity_mismatch", "task_project_mismatch")
            if str(task.task_id) != task_id:
                settle("identity_mismatch", "task_id_mismatch")

        # The generation that *produced* the published result and the generation the
        # Task is running now are different facts. A legal re-claim may adopt the
        # already published result at a newer attempt; a Task that is behind the
        # record, or that cannot tie its current attempt to that same published
        # evidence, is not authoritative.
        production_generation = int(record.get("attempt") or 0)
        task_generation = int(task.attempt or 0) if task is not None else 0
        recovered = False
        if business == "SUCCEEDED":
            if task is not None and task_generation < production_generation:
                settle("generation_mismatch", "task_generation_behind_record")
            document = self.dependencies.store().read_evaluation(project_id, evaluation_id) or {}
            plan: Mapping[str, Any] = {}
            try:
                plan = read_plan(self.dependencies.data_dir(), str(record.get("plan_digest") or ""))
            except PlatformError:
                plan = {}
            plan_versions = {str(row.get("version_id") or "") for row in plan.get("versions") or []}
            # The Task's own persisted payload and its published artifact must prove
            # the same business identity; a self-consistent database digest alone is
            # not a formal result.
            payload_intent: dict[str, Any] = {}
            if task is not None:
                try:
                    payload_intent = self._task_intent(self.dependencies.task_artifacts(), task)
                except PlatformError:
                    payload_intent = {}
            expected_intent = {
                "evaluation_id": evaluation_id,
                "plan_digest": str(record.get("plan_digest") or ""),
                "version_id": str(record.get("version_id") or ""),
                "algorithm_id": str(algorithm_id),
            }
            task_result_ref = str(getattr(task, "result_ref", "") or "")
            stored_result_ref = str(record.get("result_ref") or "")
            artifact: Mapping[str, Any] = {}
            if task_result_ref and task_result_ref == stored_result_ref:
                try:
                    artifact = self.dependencies.task_artifacts().read_json(
                        task_id, stored_result_ref, default={}) or {}
                except (OSError, ValueError):
                    artifact = {}
            artifact_authority = dict(artifact.get("task_authority") or {})
            if task is not None and task_generation > production_generation:
                # Only the published result itself may be adopted by a newer attempt:
                # the artifact must be the one produced at the record's generation, by
                # this Task, and the Task must point at exactly that reference.
                recovered = (
                    task_status == "SUCCEEDED"
                    and int(artifact.get("execution_generation") or 0) == production_generation
                    and str(artifact_authority.get("task_id") or "") == task_id
                    and int(artifact_authority.get("attempt") or 0) == production_generation
                )
                if not recovered:
                    settle("generation_mismatch", "recovery_evidence_missing")
            checks = {
                "evaluation_id": str(document.get("evaluation_id") or "") == evaluation_id,
                "task_id": str(document.get("task_id") or "") == task_id,
                "plan_digest": str(document.get("plan_digest") or "") == str(record.get("plan_digest") or ""),
                "model_sha256": str(document.get("model_sha256") or "") == str(record.get("model_sha256") or ""),
                "version_id": str(document.get("version_id") or "") == str(record.get("version_id") or ""),
                "project_id": str(document.get("project_id") or "") == str(project_id),
                "algorithm_id": str(document.get("algorithm_id") or "") == str(algorithm_id),
                "benchmark_scope": str((document.get("benchmark_scope") or {}).get("scope_id") or "")
                == str(record.get("benchmark_scope_id") or ""),
                "execution_generation": int(document.get("execution_generation") or 0)
                == int(record.get("attempt") or 0),
                "report_digest": bool(str(document.get("report_digest") or ""))
                and str(document.get("report_digest")) == report_content_digest(document),
                "plan_identity": bool(plan)
                and str(plan.get("project_id") or "") == str(project_id)
                and str(plan.get("algorithm_id") or "") == str(algorithm_id)
                and str(record.get("version_id") or "") in plan_versions,
                "task_payload": bool(payload_intent)
                and all(str(payload_intent.get(key) or "") == value
                        for key, value in expected_intent.items()),
                "task_result_ref": bool(task_result_ref) and task_result_ref == stored_result_ref,
                "report_artifact": bool(artifact)
                and str(artifact.get("evaluation_id") or "") == evaluation_id
                and str(artifact.get("task_id") or "") == task_id
                and str(artifact.get("report_digest") or "")
                == str(document.get("report_digest") or "")
                and str(artifact.get("report_digest") or "") == report_content_digest(artifact),
                # The artifact proves which generation produced it, independently of
                # the generation the Task is running now.
                "report_generation": int(artifact.get("execution_generation") or 0)
                == production_generation,
            }
            failed = sorted(key for key, ok in checks.items() if not ok)
            if failed:
                settle("evidence_mismatch", ",".join(failed))
            if task_status == "SUCCEEDED":
                settle("authoritative_success")
            elif task_status == "FAILED":
                settle("task_failed", "task_failed")
            elif task_status == "CANCELLED":
                settle("task_cancelled", "task_cancelled")
            elif task_status in {"QUEUED", "RUNNING", "CANCEL_REQUESTED"}:
                settle("staged_result", "task_not_terminal")
        elif task_status == "FAILED":
            settle("task_failed", "task_failed")
        elif task_status == "CANCELLED":
            settle("task_cancelled", "task_cancelled")
        else:
            settle(f"business_{business.lower() or 'unknown'}")

        formal_success = state == "authoritative_success"
        if formal_success:
            effective = "SUCCEEDED"
        elif state == "task_failed":
            effective = "FAILED"
        elif state == "task_cancelled":
            effective = "CANCELLED"
        elif state == "staged_result":
            effective = task_status or "RUNNING"
        elif state.startswith("business_"):
            effective = business
        else:
            # Missing Task, mismatched identity/generation or unverifiable evidence.
            effective = "UNVERIFIED"
        return {
            "state": state,
            "formal_success": formal_success,
            "effective_status": effective,
            "task_id": task_id,
            "task_status": task_status,
            "execution_generation": int(record.get("attempt") or 0),
            "production_generation": int(record.get("attempt") or 0),
            "task_attempt": int(getattr(task, "attempt", 0) or 0),
            "task_generation": int(getattr(task, "attempt", 0) or 0),
            "recovered": bool(formal_success and recovered),
            "reasons": sorted(set(reasons)),
        }

    def _with_task_state(self, records: Sequence[dict[str, Any]], *,
                         project_id: str = "", algorithm_id: str = "") -> list[dict[str, Any]]:
        """Project the Task authority beside the run status, read-only.

        A run cannot be more advanced than its own Task, and a business SUCCEEDED row
        is not a formal success unless the Task authority and the stored evidence
        agree. The Task remains the only lifecycle authority; this projection never
        writes either side and never deletes historical evidence.
        """
        projected = []
        for row in records:
            authority = self._task_authority(
                row,
                str(project_id or row.get("project_id") or ""),
                str(algorithm_id or row.get("algorithm_id") or ""),
            )
            projected.append({
                **row,
                "task_status": authority["task_status"],
                "effective_status": authority["effective_status"],
                "task_authority": authority,
                "formal_success": authority["formal_success"],
            })
        return projected

    def list(self, project_id: str, algorithm_id: str, *, version_id: str = "",
             status: str = "", query: str = "", offset: int = 0, limit: int = 20) -> dict[str, Any]:
        self.dependencies.authorize_project(project_id)
        store = self.dependencies.store()
        # A status filter must describe what the user actually sees, i.e. the
        # Task-authoritative effective status, not only the business row. The store
        # is queried without the status filter and the bounded candidate window is
        # projected before pagination; a truncated scan says so instead of inventing
        # a total it did not verify.
        rows: list[dict[str, Any]] = []
        truncated = False
        if status:
            scan_limit = max(200, min(1000, offset + limit + 100))
            candidates = store.list(project_id, algorithm_id=algorithm_id, version_id=version_id,
                                    query=query, offset=0, limit=scan_limit)
            projected_all = self._with_task_state(
                candidates["items"], project_id=project_id, algorithm_id=algorithm_id)
            rows = [row for row in projected_all if row["effective_status"] == status]
            truncated = bool(candidates.get("has_next")) or len(candidates["items"]) >= scan_limit
            total = len(rows)
            window = rows[max(0, offset):max(0, offset) + limit]
            return {
                "ok": True, "project_id": project_id, "algorithm_id": algorithm_id,
                "items": window, "total": total, "offset": offset, "limit": limit,
                "has_next": offset + limit < total,
                "authority_filter": True, "scan_truncated": truncated,
            }
        page = store.list(project_id, algorithm_id=algorithm_id, version_id=version_id,
                          query=query, offset=offset, limit=limit)
        return {"ok": True, "project_id": project_id, "algorithm_id": algorithm_id,
                **{**page, "items": self._with_task_state(
                    page["items"], project_id=project_id, algorithm_id=algorithm_id)},
                "authority_filter": False, "scan_truncated": False}

    def get(self, project_id: str, algorithm_id: str, evaluation_id: str) -> dict[str, Any]:
        self.dependencies.authorize_project(project_id)
        record = self.dependencies.store().get(project_id, evaluation_id)
        if record is None or record["algorithm_id"] != algorithm_id:
            raise PlatformError("EVALUATION_NOT_FOUND", "评测记录不存在", evaluation_id, "", 404)
        return {"ok": True, **self._with_task_state(
            [record], project_id=project_id, algorithm_id=algorithm_id)[0]}

    def report(self, project_id: str, algorithm_id: str, evaluation_id: str) -> dict[str, Any]:
        """The full frozen result document for one evaluation id.

        This is the read path an independent run needs for sample diagnosis: it is
        addressed by ``evaluation_id`` (a version may hold many runs) and never
        falls back to "the latest evaluation of this version".
        """
        self.dependencies.authorize_project(project_id)
        store = self.dependencies.store()
        record = store.get(project_id, evaluation_id)
        if record is None or record["algorithm_id"] != algorithm_id:
            raise PlatformError("EVALUATION_NOT_FOUND", "评测记录不存在", evaluation_id, "", 404)
        document = store.read_evaluation(project_id, evaluation_id) or {}
        projected = self._with_task_state(
            [record], project_id=project_id, algorithm_id=algorithm_id)[0]
        authority = dict(projected.get("task_authority") or {})
        algorithm = self.dependencies.read_algorithm(project_id, algorithm_id) or {}
        version = next((row for row in algorithm.get("versions") or []
                        if str(row.get("id") or "") == str(record["version_id"])), {})
        # A report is only a formal success when its own Task reached its
        # authoritative terminal success *and* the stored document still matches the
        # plan, the run and the digest that was published. A staged result stays
        # readable as historical evidence but is never presented as formal success.
        report_digest = str(document.get("report_digest") or "")
        digest_verified = bool(report_digest) and report_digest == report_content_digest(document)
        authoritative = bool(authority.get("formal_success"))
        class_identity: dict[str, Any] = {}
        try:
            plan = read_plan(self.dependencies.data_dir(), str(record.get("plan_digest") or ""))
            frozen = next((row for row in plan.get("versions") or []
                           if str(row.get("version_id") or "") == str(record["version_id"])), {})
            class_identity = dict(frozen.get("class_identity") or {})
        except PlatformError:
            # A report still renders its stored metrics without the plan; the class
            # identity then stays explicitly missing instead of being guessed.
            class_identity = {}
        return {
            "ok": True,
            "evaluation_id": evaluation_id,
            "version_id": record["version_id"],
            "status": record["status"],
            "historical_independence": record["historical_independence"],
            "benchmark_scope_id": record["benchmark_scope_id"],
            "model_sha256": record["model_sha256"],
            "evaluation_name": str(record.get("evaluation_name") or ""),
            "algorithm_name": str(algorithm.get("name") or ""),
            "version_name": str(version.get("version_name") or ""),
            "created_at": str(record.get("created_at") or ""),
            "finished_at": str(document.get("finished_at") or ""),
            "task_id": str(record.get("task_id") or ""),
            "task_status": str(projected.get("task_status") or ""),
            "effective_status": str(projected.get("effective_status") or record.get("status") or ""),
            "plan_digest": str(record.get("plan_digest") or ""),
            "class_identity": class_identity,
            "report_authority": {
                "state": str(authority.get("state") or ""),
                "task_status": str(projected.get("task_status") or ""),
                "effective_status": str(projected.get("effective_status") or ""),
                "execution_generation": int(authority.get("execution_generation") or 0),
                "production_generation": int(authority.get("production_generation") or 0),
                "task_attempt": int(authority.get("task_attempt") or 0),
                "task_generation": int(authority.get("task_generation") or 0),
                "recovered": bool(authority.get("recovered")),
                "reasons": list(authority.get("reasons") or []),
                "report_digest": report_digest,
                "report_digest_verified": digest_verified,
                "authoritative_success": authoritative,
                "formal_success": authoritative,
            },
            "evaluation": document,
        }

    def report_image(self, project_id: str, algorithm_id: str, evaluation_id: str,
                     image_id: str) -> dict[str, Any]:
        """The frozen image identity of one retained evaluation sample.

        Pixels are only served when today's stored material still carries the exact
        content SHA256 the plan froze: a deleted, replaced or re-uploaded material
        must never be displayed as this evaluation's image.
        """
        self.dependencies.authorize_project(project_id)
        store = self.dependencies.store()
        record = store.get(project_id, evaluation_id)
        if record is None or record["algorithm_id"] != algorithm_id:
            raise PlatformError("EVALUATION_NOT_FOUND", "评测记录不存在", evaluation_id, "", 404)
        plan = read_plan(self.dependencies.data_dir(), str(record.get("plan_digest") or ""))
        wanted = str(image_id or "").strip()
        row = next((item for item in plan.get("images") or []
                    if str(item.get("image_id") or "") == wanted), None)
        if row is None:
            raise PlatformError("EVALUATION_IMAGE_NOT_IN_PLAN", "该素材不属于本次评测",
                                wanted, "请从本次评测的样本证据中打开原图。", 404)
        frozen_sha = str(row.get("content_sha256") or "").strip().lower()
        material = self.dependencies.material_repository(project_id).get(wanted)
        if material is None:
            raise PlatformError("EVALUATION_IMAGE_MISSING", "评测原图已不存在", wanted,
                                "历史评测结果不可变，但该素材原图已不可用。", 410)
        current_sha = str(material.get("content_sha256") or "").strip().lower()
        if current_sha != frozen_sha:
            raise PlatformError("EVALUATION_IMAGE_CHANGED", "评测原图内容已变化", wanted,
                                "不能用其他图片替代本次评测原图。", 409)
        return {
            "image_id": wanted,
            "image_content_sha256": frozen_sha,
            "image_width": int(row.get("width") or 0),
            "image_height": int(row.get("height") or 0),
            "filename": str(material.get("filename") or row.get("filename") or wanted),
            "plan_digest": str(record.get("plan_digest") or ""),
        }

    def compare(self, project_id: str, algorithm_id: str,
                evaluation_ids: Sequence[str]) -> dict[str, Any]:
        """Compare two or more runs by Evaluation ID using the existing contracts.

        Strict ranking is never inferred from version names: it comes from
        ``compare_evaluations`` plus the existing strict-ranking evidence, so a
        different cohort, protocol, class identity or unverified independence is
        reported as an explicit non-comparable reason instead of a fake ranking.
        """
        from .training_evaluation import compare_evaluations, evaluation_strict_rank_evidence

        self.dependencies.authorize_project(project_id)
        wanted = [str(value) for value in dict.fromkeys(evaluation_ids) if str(value or "").strip()]
        if len(wanted) < 2:
            raise PlatformError("EVALUATION_COMPARE_REQUIRES_TWO", "至少选择两条评测记录", "", "", 422)
        if len(wanted) > 5:
            raise PlatformError("EVALUATION_COMPARE_TOO_MANY", "一次最多比较五条评测记录", "", "", 422)
        store = self.dependencies.store()
        entries = []
        for evaluation_id in wanted:
            record = store.get(project_id, evaluation_id)
            if record is None or record["algorithm_id"] != algorithm_id:
                raise PlatformError("EVALUATION_NOT_FOUND", "评测记录不存在", evaluation_id, "", 404)
            document = store.read_evaluation(project_id, evaluation_id) or {}
            document = {**document, "evaluation_id": evaluation_id}
            projected = self._with_task_state(
                [record], project_id=project_id, algorithm_id=algorithm_id)[0]
            authority = dict(projected.get("task_authority") or {})
            effective = str(projected.get("effective_status") or record["status"])
            digest = str(document.get("report_digest") or "")
            digest_verified = bool(digest) and digest == report_content_digest(document)
            strict = evaluation_strict_rank_evidence(document)
            # A run that is not Task-authoritative formal success (and whose stored
            # evidence does not verify) can never be strictly ranked.
            if not authority.get("formal_success") or not digest_verified:
                strict = {"strict_rank_eligible": False,
                          "reasons": sorted(set(list(strict.get("reasons") or []) + ["evaluation_missing"])),
                          "key": None}
            entries.append({
                "evaluation_id": evaluation_id,
                "version_id": record["version_id"],
                "status": record["status"],
                "effective_status": effective,
                "benchmark_scope_id": record["benchmark_scope_id"],
                "historical_independence": record["historical_independence"],
                "model_sha256": record["model_sha256"],
                "metrics": record.get("metrics") or {},
                "report_digest_verified": digest_verified,
                "task_authority": authority,
                "strict_rank": strict,
            })
        base = entries[0]
        comparisons = []
        for entry in entries[1:]:
            # The comparator identifies each side by its evaluation identity, so the
            # stored documents are projected with the id they are stored under.
            source_document = {**(store.read_evaluation(project_id, base["evaluation_id"]) or {}),
                               "evaluation_id": base["evaluation_id"]}
            target_document = {**(store.read_evaluation(project_id, entry["evaluation_id"]) or {}),
                               "evaluation_id": entry["evaluation_id"]}
            pair = compare_evaluations(source_document, target_document)
            comparisons.append({
                "source_evaluation_id": base["evaluation_id"],
                "target_evaluation_id": entry["evaluation_id"],
                "comparable": bool(pair.get("comparable")),
                # The comparator reports ``reason_codes``; these are the authoritative
                # non-comparability reasons surfaced to the UI.
                "reasons": sorted(set(pair.get("reason_codes") or [])),
                "metrics": pair.get("metrics") or {},
                "classes": pair.get("classes") or [],
            })
        return {
            "ok": True,
            "evaluations": entries,
            "comparisons": comparisons,
            # A strict ranking needs each run to be strictly eligible *and* every
            # actual pair to be comparable under the same ranking key; eligibility of
            # the individual runs alone is not enough.
            "strict_rank_eligible": bool(
                all(entry["strict_rank"]["strict_rank_eligible"] for entry in entries)
                and all(comparison["comparable"] for comparison in comparisons)
                and len({str(entry["strict_rank"].get("key") or "") for entry in entries}) == 1
                and all(entry["strict_rank"].get("key") for entry in entries)
            ),
            "non_comparable_reasons": sorted({
                reason for comparison in comparisons for reason in comparison["reasons"]
            } | {
                reason for entry in entries for reason in entry["strict_rank"]["reasons"]
            }),
        }
