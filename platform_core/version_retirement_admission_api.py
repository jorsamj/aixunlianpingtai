"""HTTP surface for guarded retirement admission (RET-04).

The route exists so the business chain has one real entry, and it stays closed in
production: the injected factory returns ``None`` unless a deployment explicitly
enables the formal executor, and every call then raises the same HTTP 409 the
existing delete/rollback routes raise. There is no bypass flag on the request.

The route owns request parsing and dependency lookup only; admission rules live in
``version_retirement_admission``.
"""
from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter

from .version_retirement_admission import (
    AdmissionRequest,
    RetirementAdmissionService,
)
from .version_retirement_admission_contracts import RetirementAdmissionReq, RetirementRecoveryReq

CONTRACT = "algorithm-retirement-admission-v1"


def _refuse_disabled() -> None:
    from .version_retirement_admission import AdmissionDisabled

    raise AdmissionDisabled("retirement admission is not enabled in this deployment")


def create_version_retirement_admission_router(
    service: Callable[[str], RetirementAdmissionService | None],
    *,
    authorize_project: Callable[[str], None],
) -> APIRouter:
    router = APIRouter()

    def _service(project_id: str) -> RetirementAdmissionService:
        authorize_project(project_id)
        resolved: Any = service(project_id)
        if not isinstance(resolved, RetirementAdmissionService):
            _refuse_disabled()
        return resolved

    @router.post("/api/v12/projects/{project_id}/algorithms/{algorithm_id}/version-retirement/admit")
    def admit_version_retirement(project_id: str, algorithm_id: str, payload: RetirementAdmissionReq):
        resolved = _service(project_id)
        if str(resolved.project_id) != str(project_id):
            _refuse_disabled()
        result = resolved.admit(AdmissionRequest(
            expected_current_version_id=payload.expected_current_version_id,
            preflight_revision=payload.preflight_revision,
            preflight_digest=payload.preflight_digest,
            operation_id=payload.operation_id,
            target_version_id=payload.target_version_id,
            retirement_version_id=payload.retirement_version_id,
            confirmed=payload.confirmed,
        ))
        # The algorithm identity must be the one the issued preflight names.
        return {**result, "contract": CONTRACT, "algorithm_id": algorithm_id}

    @router.post("/api/v12/projects/{project_id}/algorithms/{algorithm_id}/version-retirement/recover")
    def recover_version_retirement(project_id: str, algorithm_id: str, payload: RetirementRecoveryReq):
        resolved = _service(project_id)
        if str(resolved.project_id) != str(project_id):
            _refuse_disabled()
        return {**resolved.recover(project_id=project_id, limit=payload.limit),
                "contract": CONTRACT, "algorithm_id": algorithm_id}

    return router
