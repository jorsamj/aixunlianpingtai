"""HTTP surface for independent model evaluation (EVAL-02).

Routes only parse, authorize and delegate; every rule lives in
``ModelEvaluationService``. Existing evaluation report routes are untouched: this
module adds the "start a new independent evaluation on an existing version" path
and its own history/read endpoints.
"""
from __future__ import annotations

from typing import Callable

from fastapi import APIRouter, Query, Request

from .model_evaluation_contracts import ModelEvaluationCreateReq, ModelEvaluationEligibilityReq
from .model_evaluation_service import ModelEvaluationService


def create_model_evaluation_router(
    service: Callable[[], ModelEvaluationService],
    *,
    operator_from_request: Callable[[Any], str] | None = None,
    admission_enabled: Callable[[], bool] | None = None,
    material_content_reader: Callable[[str, str, str], Any] | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/v65/projects/{project_id}/algorithms/{algorithm_id}")

    def _operator(request: Any) -> str:
        # The caller's verified login identity, resolved by the existing auth owner.
        value = operator_from_request(request) if operator_from_request is not None else ""
        identity = str(value or "").strip()
        if not identity:
            from .errors import PlatformError

            raise PlatformError("EVALUATION_OPERATOR_REQUIRED", "无法确认评测操作者身份", "",
                                "请重新登录后重试。", 401)
        return identity

    @router.post("/model-evaluations/eligibility-preview")
    def preview_model_evaluation_eligibility(project_id: str, algorithm_id: str,
                                             payload: ModelEvaluationEligibilityReq):
        """Read-only qualification preview; creates no plan, run or Task."""
        return service().preview_eligibility(
            project_id, algorithm_id, payload.version_ids, payload.selection_ref,
            protocol=payload.protocol, operating_conf=payload.operating_conf,
            iou_thresholds=payload.iou_thresholds,
            name=payload.name, description=payload.description,
        )

    def _assert_admission_enabled() -> None:
        """The formal executor stays closed until its P0 contracts are closed.

        This is a server-side refusal, not a UI convention: no request field can
        enable it, and it is deliberately independent of the external retirement 409.
        """
        if admission_enabled is None or not admission_enabled():
            from .errors import PlatformError

            raise PlatformError(
                "MODEL_EVALUATION_ADMISSION_DISABLED",
                "正式独立评测受理尚未开放",
                "执行闸门、祖先血缘与执行身份合同尚未闭环",
                "仅可在隔离验证环境中使用明确的测试配置。",
                409,
            )

    @router.post("/model-evaluations", status_code=202)
    def create_model_evaluation(project_id: str, algorithm_id: str, payload: ModelEvaluationCreateReq,
                                request: Request):
        _assert_admission_enabled()
        return service().create(project_id, algorithm_id, payload, operator=_operator(request))

    @router.get("/model-evaluations")
    def list_model_evaluations(project_id: str, algorithm_id: str,
                               version_id: str = Query('', max_length=128),
                               status: str = Query('', max_length=32),
                               query: str = Query('', max_length=160),
                               offset: int = Query(0, ge=0),
                               limit: int = Query(20, ge=1, le=100)):
        return service().list(project_id, algorithm_id, version_id=version_id,
                              status=status, query=query, offset=offset, limit=limit)

    @router.get("/model-evaluations/{evaluation_id}")
    def get_model_evaluation(project_id: str, algorithm_id: str, evaluation_id: str):
        return service().get(project_id, algorithm_id, evaluation_id)

    @router.get("/model-evaluations/{evaluation_id}/report")
    def get_model_evaluation_report(project_id: str, algorithm_id: str, evaluation_id: str):
        """Full result by Evaluation ID; never "the latest evaluation of a version"."""
        return service().report(project_id, algorithm_id, evaluation_id)

    @router.get("/model-evaluations/{evaluation_id}/images/{image_id}")
    def get_model_evaluation_image(project_id: str, algorithm_id: str, evaluation_id: str,
                                   image_id: str):
        """The frozen original of one retained sample, bound to this Evaluation ID.

        The registered material digest is checked first; when the catalog reader
        exposes the concrete file, the *actual bytes* are hashed as well before they
        are served. A material whose registered digest never changed but whose stored
        bytes did must not be presented as this evaluation's historical image.
        """
        import hashlib
        from pathlib import Path

        evidence = service().report_image(project_id, algorithm_id, evaluation_id, image_id)
        claimed = str(evidence["image_content_sha256"])
        if material_content_reader is None:
            from .errors import PlatformError

            raise PlatformError("EVALUATION_IMAGE_READER_UNAVAILABLE", "评测原图读取不可用",
                                image_id, "", 503)
        # The catalog owner verifies the requested generation itself, and keeps the
        # source byte lease for the whole response.
        response = material_content_reader(project_id, image_id, claimed)
        path = getattr(response, "path", None)
        if path is not None:
            resolved = Path(str(path))
            if not resolved.is_file():
                from .errors import PlatformError

                raise PlatformError("EVALUATION_IMAGE_MISSING", "评测原图已不存在", image_id,
                                    "历史评测结果不可变，但该素材原图已不可用。", 410)
            digest = hashlib.sha256()
            with resolved.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
            if digest.hexdigest() != claimed:
                from .errors import PlatformError

                raise PlatformError(
                    "EVALUATION_IMAGE_BYTES_CHANGED", "评测原图字节内容已变化", image_id,
                    "不能用与冻结摘要不一致的图片替代本次评测原图。", 409,
                )
        headers = getattr(response, "headers", None)
        if headers is not None:
            # The client can pin the served bytes to the frozen identity it showed.
            headers["X-Content-SHA256"] = claimed
            headers["Cache-Control"] = "private, max-age=300"
        return response

    @router.get("/model-evaluations-compare")
    def compare_model_evaluations(project_id: str, algorithm_id: str,
                                  evaluation_ids: str = Query(..., max_length=200)):
        """Strict same-benchmark comparison by Evaluation ID, never by version name."""
        wanted = [value.strip() for value in evaluation_ids.split(",") if value.strip()]
        return service().compare(project_id, algorithm_id, wanted)

    return router
