"""Training-creation admission service.

Owns the creation-time business that does not depend on the HTTP request object:
the frozen background-confirmation block, the material-input admission, the
optional synchronous compatibility preflight, and the coded conflict contract
returned to the caller. The application injects its collaborators, so this
module never imports ``app``.

Product contracts preserved here:

* consent is bound to the exact selected source/GT rows (task, algorithm,
  request identity and selection fingerprint), never to a global flag;
* a queued creation still defers the authoritative GT/duplicate/history checks
  to the durable TRAINING_PREPARE worker; the synchronous preflight is only the
  opt-in path it always was;
* conflicts keep their existing codes and Chinese messages.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from fastapi import HTTPException

from .material_batches import BatchRequestError as MaterialBatchRequestError
from .material_batches import assert_material_input_admission
from .performance_diagnostics import measure as performance_measure
from .training_tasks import TrainingAdmissionError
from .external_algorithm_platform import resolve_base_from_versions


@dataclass(frozen=True)
class TrainingCreateAdmission:
    """Collaborators the creation admission needs, supplied by the application.

    Every collaborator is a callable resolved at use time, so an application (or
    a test) that replaces its own data root, repository, artifact store or
    material store is honoured by this service instead of a stale binding.
    """

    data_dir: Callable[[], Path]
    repository: Callable[[], Any]
    artifacts: Callable[[], Any]
    material_store: Callable[[str], Any]
    compatibility_request: Callable[
        [str, Mapping[str, Any], Mapping[str, Any]], Mapping[str, Any]
    ]
    selected_input_fingerprint: Callable[[Path, list[str]], str]
    compatibility_evaluator: Callable[..., Any]
    compatibility_page: Callable[..., Mapping[str, Any]]


@dataclass(frozen=True)
class TrainingIdentityDependencies:
    """Collaborators the training identity resolution needs (resolved at use)."""

    list_algorithms: Callable[[str], list[dict[str, Any]]]
    current_version_id: Callable[[Mapping[str, Any]], str]
    confirmed_iteration_action: Callable[[Mapping[str, Any], Any], Any]
    freeze_mother_model: Callable[[str, str, Mapping[str, Any]], str]


def resolve_base_admission(
    *,
    asset_algorithm: Mapping[str, Any],
    payload: Any,
    reference_version_id: str,
    resolution: Mapping[str, Any] | None = None,
) -> str:
    """Return the only base identity this creation request may freeze (FP-02).

    A plain iteration inherits the algorithm's formal current version. An external
    (新畅联) algorithm with no formal version is a normal first training and may use
    the same qualified public mother model as a local algorithm. Once it has a
    version, only its latest effective business PT is inherited: an older PT, a
    generic mother model or a silent downgrade is refused at creation instead of
    being accepted and failing later in TRAINING_PREPARE.
    """
    versions = [
        row for row in (asset_algorithm.get("versions") or [])
        if isinstance(row, Mapping)
    ]
    source_type = str(asset_algorithm.get("source_type") or "LOCAL").strip().upper()
    provider_type = str(asset_algorithm.get("provider_type") or "").strip().upper()
    external = source_type in {"EXTERNAL", "EXTERNAL_IMPORT"} or provider_type in {
        "EXTERNAL", "CHANGLIAN", "XINCHANGLIAN",
    }
    requested = str(getattr(payload, "base_version_id", "") or "").strip()
    if not versions:
        if requested:
            raise training_base_conflict(
                "TRAINING_BASE_NOT_AVAILABLE",
                "该算法尚无可继承的正式版本，首次训练不能指定历史基座",
                "请清空基础版本后按首次训练提交。",
            )
        # A local or 新畅联 algorithm without any formal version starts from the
        # same qualified public mother-model contract. The freeze owner enforces
        # security and provenance; having no version is not a special case.
        return ""
    if resolution is None:
        from .external_algorithm_platform import resolve_base_from_versions

        resolution = resolve_base_from_versions(versions)
    effective = str(
        (resolution.get("effective_base_version") or {}).get("version_id") or ""
    ).strip()
    blocked = str(resolution.get("blocked_reason") or "")
    detail = str(resolution.get("latest_block_detail") or "")
    if external:
        # The newest business PT is mandatory: never fall back to an older PT or
        # to a generic mother model. A persisted pointer that disagrees with the
        # latest effective PT is a stale platform state, not a base to freeze.
        if blocked or not effective:
            raise training_base_conflict(
                "TRAINING_EXTERNAL_BASE_UNAVAILABLE",
                "新畅联算法最新正式 PT 不可用，不能自动降级到其他版本",
                "请在平台对接中重新同步并核验最新 PT 后再创建训练。",
            )
        if reference_version_id and reference_version_id != effective:
            stale_pointer = True
        else:
            stale_pointer = False
        allowed = {effective}
    else:
        latest_id = str((resolution.get("latest_version") or {}).get("version_id") or "")
        if blocked and reference_version_id and reference_version_id == latest_id:
            # The newest formal version is not a usable base; a silent downgrade to
            # an older PT would train on a different model than the page shows.
            raise training_base_conflict(
                "TRAINING_BASE_NOT_READY",
                "当前最新正式版本尚不可作为训练基座，不能自动降级到历史版本",
                "请先完成该版本的安全校验，或通过正式回退后再创建训练。",
            )
        stale_pointer = False
        allowed = {value for value in (reference_version_id, effective) if value}
        if not allowed:
            raise training_base_conflict(
                "TRAINING_BASE_NOT_READY",
                "该算法没有可作为基座的正式版本",
                "请通过正式回退选择可训练版本，或按首次训练提交。",
            )
    if requested and requested not in allowed:
        raise training_base_conflict(
            "TRAINING_BASE_NOT_CURRENT",
            "迭代训练只能继承正式当前有效版本，不能指定历史 PT 或其他母模型",
            "请刷新训练创建页，按当前有效版本创建迭代训练。",
        )
    if external and stale_pointer:
        raise training_base_conflict(
            "TRAINING_EXTERNAL_BASE_STALE",
            "正式当前版本指针与最新有效 PT 不一致，不能开始训练",
            "请在平台对接中重新同步该算法，使正式当前版本指向最新有效 PT 后再创建训练。",
        )
    if external:
        return effective
    # A legacy row without a persisted pointer still has exactly one formal
    # current version: pin creation to it so the version fence and the prepare-time
    # ancestry gate stay active.
    return reference_version_id or effective


def training_base_conflict(code: str, message: str, solution: str) -> HTTPException:
    return HTTPException(
        status_code=409,
        detail={"code": code, "message": message, "solution": solution},
    )


def resolve_algorithm_asset(
    *,
    project_id: str,
    payload: Any,
    dependencies: TrainingIdentityDependencies,
) -> tuple[dict[str, Any], str]:
    """Resolve the asset the request iterates and the version it is based on.

    The asset must exist in this project (404 otherwise) and the reference
    version is the asset's current version at creation time, which TRAINING_PREPARE
    re-checks under the creation fence.
    """
    asset_algorithm = next(
        (
            row for row in dependencies.list_algorithms(project_id)
            if str(row.get("id") or "") == str(payload.algorithm_asset_id or "")
        ),
        None,
    )
    if asset_algorithm is None:
        raise HTTPException(status_code=404, detail="训练算法不存在")
    reference_version_id = str(
        dependencies.current_version_id(asset_algorithm) or ""
    ).strip()
    reference_version_id = resolve_base_admission(
        asset_algorithm=asset_algorithm,
        payload=payload,
        reference_version_id=reference_version_id,
    )
    return dict(asset_algorithm), reference_version_id


def confirmed_training_iteration_action(
    *,
    payload: Any,
    asset_algorithm: Mapping[str, Any],
    dependencies: TrainingIdentityDependencies,
) -> Any | None:
    """Validate the confirmed iteration action, keeping its existing errors."""
    if not payload.iteration_action:
        return None
    return dependencies.confirmed_iteration_action(asset_algorithm, payload)


def freeze_training_mother_model(
    *,
    project_id: str,
    payload: Any,
    asset_algorithm: Mapping[str, Any],
    dependencies: TrainingIdentityDependencies,
) -> str:
    """Freeze the local mother-model path for a brand-new algorithm.

    An algorithm that already owns versions keeps its existing model reference;
    only the first training freezes the uploaded/selected mother model, exactly
    as before.
    """
    if list(asset_algorithm.get("versions") or []):
        return ""
    return str(dependencies.freeze_mother_model(
        project_id, payload.model, asset_algorithm))


def training_background_confirmation(
    *,
    project_id: str,
    task_id: str,
    payload: Any,
    asset_algorithm: Mapping[str, Any],
    requested_split: Any,
    request_identity: str,
    review_actor_id: str,
    project_path: Path,
    admission: TrainingCreateAdmission,
) -> dict[str, Any]:
    """Bind the explicit batch confirmation to these exact source/GT rows."""
    train_ids = list(requested_split.train_image_ids)
    test_ids = list(requested_split.test_image_ids)
    return {
        "schema_version": 2,
        "task_id": task_id,
        "project_id": project_id,
        "algorithm_asset_id": str(asset_algorithm.get("id") or ""),
        "actor_id": review_actor_id.strip(),
        "request_identity": request_identity,
        "train_image_ids": train_ids,
        "test_image_ids": test_ids,
        "selected_input_fingerprint": admission.selected_input_fingerprint(
            project_path, [*train_ids, *test_ids],
        ),
    }


def assert_training_create_admission(
    *,
    project_id: str,
    project_path: Path,
    payload: Any,
    requested_split: Any,
    asset_algorithm: Mapping[str, Any],
    raw_request: Mapping[str, Any],
    admission: TrainingCreateAdmission,
) -> Any | None:
    """Run the source admission and the opt-in synchronous preflight.

    Returns the compatibility report when the synchronous path ran, ``None`` for
    the durable background path. Raises the same coded HTTP errors as before.
    """
    try:
        with performance_measure("training.create.source_admission"):
            assert_material_input_admission(
                project_id,
                list(requested_split.image_ids),
                admission.material_store(project_id),
                admission.repository(),
                admission.artifacts(),
            )
        # The prepare child independently performs the authoritative GT,
        # duplicate, history, benchmark and label checks before the parent
        # becomes runnable. Repeating that full scan on the HTTP thread defeats
        # durable asynchronous creation for large selections.
        compatibility = None
        if payload.admission_mode == "synchronous":
            compatibility_request = admission.compatibility_request(
                project_id, asset_algorithm, raw_request,
            )
            with performance_measure("training.create.full_preflight"):
                compatibility = admission.compatibility_evaluator(
                    admission.data_dir(),
                    project_path,
                    compatibility_request,
                    asset_algorithm,
                )
    except MaterialBatchRequestError as error:
        raise HTTPException(
            status_code=error.status_code,
            detail={"code": error.code, "message": str(error)},
        ) from error
    except ValueError as error:
        if isinstance(error, TrainingAdmissionError):
            # Keep the legacy 409 plus Chinese message; expose the stable
            # admission code through the existing coded error shape.
            raise HTTPException(
                status_code=409,
                detail={"code": error.code, "message": str(error)},
            ) from error
        raise HTTPException(status_code=409, detail=str(error)) from error
    return compatibility


def raise_training_create_conflict(
    compatibility: Any | None, *, admission: TrainingCreateAdmission
) -> None:
    """Translate a compatibility report into the existing coded 409."""
    if compatibility is None or not compatibility.issues:
        return
    page = admission.compatibility_page(compatibility, limit=100)
    duplicate_types = {item["issue_type"] for item in compatibility.issues}
    error_code = (
        "CONTENT_HASH_LEAKAGE" if "content_hash_leakage" in duplicate_types else
        "DUPLICATE_ANNOTATION_CONFLICT" if "duplicate_annotation_conflict" in duplicate_types else
        "TRAINING_MATERIAL_SCOPE_INCOMPATIBLE"
    )
    raise HTTPException(
        status_code=409,
        detail={
            "code": error_code,
            "message": (
                "训练与独立试验素材存在同内容图片，请重新划分素材角色"
                if error_code == "CONTENT_HASH_LEAKAGE" else
                "重复图片的原始标注不一致，请核对标注或明确排除本次训练输入"
                if error_code == "DUPLICATE_ANNOTATION_CONFLICT" else
                "所选素材的审核范围未覆盖本次训练标签，请先补审或排除素材"
            ),
            **compatibility.summary(),
            **page,
        },
    )


def prepare_training_create_admission(
    *,
    project_id: str,
    task_id: str,
    payload: Any,
    asset_algorithm: Mapping[str, Any],
    requested_split: Any,
    raw_request: Mapping[str, Any],
    request_identity: str,
    review_actor_id: str,
    project_path: Path,
    admission: TrainingCreateAdmission,
) -> tuple[dict[str, Any], Any | None]:
    """The creation admission as one step: confirmation, admission, preflight."""
    confirmation: dict[str, Any] = {}
    if payload.review_all_training_backgrounds:
        with performance_measure("training.create.background_fingerprint"):
            confirmation = training_background_confirmation(
                project_id=project_id,
                task_id=task_id,
                payload=payload,
                asset_algorithm=asset_algorithm,
                requested_split=requested_split,
                request_identity=request_identity,
                review_actor_id=review_actor_id,
                project_path=project_path,
                admission=admission,
            )
    compatibility = assert_training_create_admission(
        project_id=project_id,
        project_path=project_path,
        payload=payload,
        requested_split=requested_split,
        asset_algorithm=asset_algorithm,
        raw_request=raw_request,
        admission=admission,
    )
    raise_training_create_conflict(compatibility, admission=admission)
    return confirmation, compatibility


__all__ = [
    "TrainingCreateAdmission",
    "assert_training_create_admission",
    "prepare_training_create_admission",
    "raise_training_create_conflict",
    "training_background_confirmation",
]


def build_training_create_payload(
    *,
    project_id: str,
    task_id: str,
    payload: Any,
    asset_algorithm: Mapping[str, Any],
    reference_version_id: str,
    confirmed_iteration_action: Any,
    requested_split: Any,
    raw_request: Mapping[str, Any],
    request_identity: str,
    reference_request_identity: str,
    prepare_task_id: str,
    frozen_robustness: Mapping[str, Any],
    framework: str,
    target: str,
    resource_key: str,
) -> dict[str, Any]:
    """Assemble the frozen creation payload once, before any task exists.

    The payload keeps three identities apart: ``reference_version_id`` (the CAS
    expectation captured at creation), ``base_version_id`` (what the request
    actually chose, if anything) and ``effective_base_version_id`` (the version the
    authoritative resolver would grant right now). A recorded base never becomes
    the CAS expectation.

    Every identity field the durable worker will re-check (algorithm, version,
    split/selection projection, resource target, prepare child) is bound here,
    so the request identity, the replay check and TRAINING_PREPARE all see the
    same frozen document.
    """
    resolution = resolve_base_from_versions(asset_algorithm.get("versions") or [])
    effective_base = (resolution.get("effective_base_version") or {})
    chosen_id = str(raw_request.get("base_version_id") or effective_base.get("version_id") or "")
    chosen = next((row for row in asset_algorithm.get("versions") or []
                   if chosen_id and str(row.get("id") or "") == chosen_id), {})
    external_base = {}
    from .model_provenance import is_external_version
    if chosen.get("pretrained_ready") is True and is_external_version(chosen):
        external_base = {
            "external_version_id": str(chosen.get("external_version_id") or ""),
            "external_weight_id": str(chosen.get("pretrained_source_weight_id") or ""),
            "base_model_sha256": str(chosen.get("pretrained_sha256") or "").lower(),
        }
    latest = (resolution.get("latest_version") or {})
    latest_trainable = (resolution.get("latest_trainable_version") or {})
    return {
    **raw_request,
    **frozen_robustness,
    "schema_version": 4,
    "request_identity": request_identity,
    "reference_request_identity": reference_request_identity,
    "admission_request": raw_request,
    "training_input_state": "PREPARING",
    "training_prepare_task_id": prepare_task_id,
    "requested_split": {
        "mode": requested_split.mode.value,
        **({'validation_image_ids': list(requested_split.validation_image_ids)} if requested_split.validation_image_ids else {}),
        "train_image_ids": list(requested_split.train_image_ids),
        "test_image_ids": list(requested_split.test_image_ids),
        "experiment_percent": requested_split.experiment_percent,
        "validation_percent": requested_split.validation_percent,
    },
    "asset_algorithm_id": str(asset_algorithm.get("id") or ""),
    "algorithm_asset_id": str(asset_algorithm.get("id") or ""),
    "asset_algorithm_name": str(asset_algorithm.get("name") or "已删除算法"),
    # Creation-time iteration-base fence. TRAINING_PREPARE refuses to freeze
    # a different base if the algorithm current pointer moves while queued.
    # Historical payloads without this field keep the previous behavior.
    "reference_version_id": reference_version_id,
    # Read-only creation-time evidence; it never overrides base_version_id.
    "effective_base_version_id": str(effective_base.get("version_id") or ""),
    **({"admitted_external_base": external_base} if external_base else {}),
    "base_resolution": {
        "latest_version_id": str(latest.get("version_id") or ""),
        "latest_trainable_version_id": str(latest_trainable.get("version_id") or ""),
        "blocked_reason": str(resolution.get("blocked_reason") or ""),
        "latest_block_detail": str(resolution.get("latest_block_detail") or ""),
    },
    "algorithm_identity": {
        "id": str(asset_algorithm.get("id") or ""),
        "name": str(asset_algorithm.get("name") or "已删除算法"),
        "source_type": str(asset_algorithm.get("source_type") or "LOCAL"),
        "provider_type": str(asset_algorithm.get("provider_type") or ""),
        "external_product_id": str(asset_algorithm.get("external_product_id") or ""),
        "external_category_id": str(asset_algorithm.get("external_category_id") or ""),
    },
    "confirmed_iteration_action": confirmed_iteration_action,
    "requested_device": payload.device,
    "requested_resources": {
        "resource_strategy": str(payload.resource_strategy or "auto").lower(),
        "resource_profile": str(payload.resource_profile or "performance").lower(),
        "gpu_policy": str(payload.gpu_policy or "exclusive").lower(),
        "requested_device": str(payload.device or "auto"),
        "batch": int(payload.batch),
        "workers": int(payload.workers),
        "precision": str(payload.precision or "auto").lower(),
        "cache": raw_request.get("cache", False),
    },
    "target_resource_key": resource_key,
    "target_required_capabilities": [f"training.{framework}"],
    **(
        {
            "remote_input_state": "PREPARING",
            "remote_prepare_task_id": prepare_task_id,
        }
        if target == "remote" else {}
    ),
    }


def resolve_training_split(
    *, payload: Any, project_id: str = "",
    dependencies: "TrainingSplitDependencies",
) -> Any:
    """Resolve the train/val/test role identity for one creation request.

    The selection references, the fixed-ZIP source proof and the per-role image
    identity are resolved here, exactly as before; the request object is mutated
    with the resolved ids because the frozen payload is built from it.
    """
    from .training_splits import SplitMode, SplitRequest
    from .training_selection_reference import read_selection, selection_context, read_fixed_zip_references
    if payload.split_mode == SplitMode.FIXED_ZIP_TRAIN_VAL_TEST.value:
        if (not project_id or payload.train_image_ids or payload.validation_image_ids or payload.test_image_ids
                or payload.selected_image_ids or payload.val_image_ids):
            raise ValueError('固定 ZIP 划分只允许三组经核验的服务端引用')
        if (payload.benchmark_source_version_id or payload.benchmark_scope_id or payload.supplement_candidate_set_id
                or payload.supplement_count or payload.auto_supplement or payload.train_max_samples or payload.val_max_samples
                or payload.duplicate_review):
            raise ValueError('固定 ZIP 划分不可复用 Benchmark、补数据、删减素材或限制样本数')
        packet = payload.model_dump()
        ids = read_fixed_zip_references(dependencies.data_dir(), project_id, packet)
        if dependencies.negative_pool_ids is not None and project_id:
            fixed_ids = tuple((*ids["train_image_ids"], *ids["validation_image_ids"],
                               *ids["test_image_ids"]))
            pool_ids = {str(value) for value in (dependencies.negative_pool_ids(
                project_id, str(getattr(payload, "algorithm_asset_id", "") or ""),
                fixed_ids) or ()) if str(value or "").strip()}
            conflicts = sorted(pool_ids & {*ids["validation_image_ids"], *ids["test_image_ids"]})
            if conflicts:
                raise ValueError(
                    "TRAINING_NEGATIVE_POOL_EVAL_CONFLICT: 负样本池素材不能作为验证或试验素材: "
                    + ", ".join(conflicts[:5]))
            # Legal pool negatives inside the user's fixed Train stay in Train; the
            # user's fixed Val/Test assignment is never silently moved.
            if pool_ids and dependencies.negative_qualified_ids is not None:
                qualified = {str(value) for value in (dependencies.negative_qualified_ids(
                    project_id, str(getattr(payload, "algorithm_asset_id", "") or ""),
                    tuple(sorted(pool_ids)),
                    tuple(str(value) for value in (getattr(payload, "train_labels", None) or ())
                          if str(value or "").strip())) or ())
                    if str(value or "").strip()}
                unqualified = sorted(pool_ids - qualified)
                if unqualified:
                    raise ValueError(
                        "TRAINING_NEGATIVE_POOL_UNQUALIFIED: 负样本池素材未具备正式负样本资格: "
                        + ", ".join(unqualified[:5]))
            payload.train_only_image_ids = sorted(pool_ids & set(ids["train_image_ids"]))
        split = SplitRequest.from_payload({
            **packet, **ids,
            "train_only_image_ids": list(payload.train_only_image_ids or ()),
        })
        from .zip_fixed_training import current_source_proof
        if current_source_proof(dependencies.material_store(project_id), split)['source_digest'] != payload.zip_selection_digest:
            raise ValueError('固定 ZIP 来源证据已变化，请重新核验')
        for field, values in ids.items():
            setattr(payload, field, values)
        return split
    if payload.validation_selection_ref or payload.validation_image_ids or payload.zip_source_job_ids or payload.zip_selection_digest:
        raise ValueError('只有固定 ZIP 模式支持固定 Validation 与 ZIP 来源')
    for role in ('train','test'):
        reference=getattr(payload,role+'_selection_ref',None)
        if reference:
            if not project_id:raise ValueError('selection reference requires project identity')
            if getattr(payload,role+'_image_ids',None):raise ValueError('不能混用冻结选择与显式图片ID')
            context=selection_context(dependencies.data_dir(),project_id,payload.model_dump(),role)
            with performance_measure("training.create.selection_read"):
                ids=read_selection(dependencies.data_dir(),reference,context)
            setattr(payload,role+'_image_ids',ids)
        elif len(getattr(payload,role+'_image_ids',None) or [])>50000:
            raise ValueError('显式素材ID最多50000张，请使用服务器冻结选择')

    if not payload.split_mode:
        raise ValueError("split_mode 不能为空")
    if payload.selected_image_ids or payload.val_image_ids:
        raise ValueError("新版训练任务不能混用旧版候选池或验证集字段")
    algorithm_id = str(getattr(payload, "algorithm_asset_id", "") or "")
    pool_ids: set[str] = set()
    if dependencies.negative_pool_ids is not None and project_id:
        try:
            with performance_measure("training.create.negative_pool_membership"):
                resolved_pool = dependencies.negative_pool_ids(
                    project_id, algorithm_id,
                    tuple(str(value) for value in (
                        *(payload.train_image_ids or ()), *(payload.test_image_ids or ()))))
        except (OSError, ValueError) as error:
            raise ValueError("负样本池资格读取失败，不能继续创建训练") from error
        pool_ids = {str(value) for value in (resolved_pool or ()) if str(value or "").strip()}
    eval_conflicts = sorted(pool_ids & {
        *(str(value) for value in payload.test_image_ids or ()),
        *(str(value) for value in payload.validation_image_ids or ()),
    })
    if eval_conflicts:
        raise ValueError(
            "TRAINING_NEGATIVE_POOL_EVAL_CONFLICT: 负样本池素材不能作为验证或试验素材: "
            + ", ".join(eval_conflicts[:5]))
    if pool_ids and dependencies.negative_qualified_ids is not None:
        with performance_measure("training.create.negative_pool_qualification"):
            qualified = {str(value) for value in (dependencies.negative_qualified_ids(
                project_id, algorithm_id, tuple(sorted(pool_ids)),
                tuple(str(value) for value in (getattr(payload, "train_labels", None) or ())
                      if str(value or "").strip())) or ())
                if str(value or "").strip()}
        unqualified = sorted(pool_ids - qualified)
        if unqualified:
            # Pool membership alone never exempts a material from the formal negative
            # requirement: an unannotated/again-exposed pool image cannot be forced in.
            raise ValueError(
                "TRAINING_NEGATIVE_POOL_UNQUALIFIED: 负样本池素材未具备正式负样本资格: "
                + ", ".join(unqualified[:5]))
    payload.train_only_image_ids = sorted(pool_ids & {str(v) for v in payload.train_image_ids or ()})
    with performance_measure("training.create.negative_pool_alias"):
        restricted = _restricted_pool_identity(dependencies, project_id, (
            *(str(value) for value in payload.train_image_ids or ()),
            *(str(value) for value in payload.test_image_ids or ()),
            *(str(value) for value in payload.validation_image_ids or ()),
        ))
    if restricted:
        eval_conflicts = sorted(restricted & {
            *(str(value) for value in payload.test_image_ids or ()),
            *(str(value) for value in payload.validation_image_ids or ()),
        })
        if eval_conflicts:
            raise ValueError(
                "TRAINING_NEGATIVE_POOL_EVAL_CONFLICT: 负样本池素材不能作为验证或试验素材: "
                + ", ".join(eval_conflicts[:5]))
        illegal = sorted((restricted - pool_ids) & {str(v) for v in payload.train_image_ids or ()})
        if illegal:
            # Another algorithm's dedicated negatives, or an ordinary-entrance
            # alias of any pool member, are not this task's legal Train negatives.
            raise ValueError(
                "TRAINING_NEGATIVE_POOL_SCOPE_CONFLICT: 该负样本不属于当前算法可用的负样本池: "
                + ", ".join(illegal[:5]))
    return SplitRequest(
        mode=SplitMode(payload.split_mode),
        train_image_ids=tuple(payload.train_image_ids or ()),
        test_image_ids=tuple(payload.test_image_ids or ()),
        experiment_percent=payload.experiment_percent,
        validation_percent=payload.validation_percent,
        train_only_image_ids=tuple(payload.train_only_image_ids),
    )

def _restricted_pool_identity(dependencies, project_id, image_ids) -> set[str]:
    """Any-scope pool members plus content aliases of a pool member.

    Missing dependency keeps the historical behaviour for isolated unit
    callers; the application always provides it.
    """
    callback = getattr(dependencies, 'restricted_pool_identity', None)
    ids = tuple(str(value) for value in image_ids if str(value or '').strip())
    if callback is None or not str(project_id or '').strip() or not ids:
        return set()
    try:
        answer = callback(str(project_id), ids) or {}
    except (OSError, ValueError) as error:
        raise ValueError('负样本池限制读取失败，不能继续创建训练') from error
    if not isinstance(answer, dict):
        raise ValueError('负样本池限制读取失败，不能继续创建训练')
    return {str(value) for key in ('member_ids', 'alias_ids')
            for value in (answer.get(key) or ()) if str(value or '').strip()}


@dataclass(frozen=True)
class TrainingSplitDependencies:
    """Collaborators the split/role resolution needs (resolved at use time)."""

    data_dir: Callable[[], Path]
    material_store: Callable[[str], Any]
    # Project/algorithm negative-pool membership for already resolved ids. The pool
    # owner stays the only authority; the split only consumes its answer.
    negative_pool_ids: Callable[[str, str, Sequence[str]], Any] | None = None
    # Membership is not qualification: the formal negative GT check stays mandatory.
    # The task label scope is passed through so the answer is the same one the
    # picker/creation/freeze path computes from the real training label contract.
    negative_qualified_ids: Callable[[str, str, Sequence[str], Sequence[str]], Any] | None = None
    # Any-scope pool restriction: every pool member (including another
    # algorithm's own negatives) plus content aliases of a pool member. The
    # legal-source answer above is a different question; this one is what makes
    # Test/validation and the ordinary Train entrance fail closed.
    restricted_pool_identity: Callable[[str, Sequence[str]], Any] | None = None
