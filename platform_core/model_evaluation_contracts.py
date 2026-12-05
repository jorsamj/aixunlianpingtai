"""Request contracts for independent model evaluation (EVAL-01/EVAL-02)."""
from __future__ import annotations

from typing import List, Literal

from pydantic import BaseModel, Field


class ModelEvaluationCreateReq(BaseModel):
    """One frozen evaluation cohort applied to one or more eligible versions."""

    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=2000)
    version_ids: List[str] = Field(min_length=1, max_length=8)
    #: The frozen SEL reference produced by the existing picker (role=test).
    selection_ref: str = Field(min_length=20, max_length=128)
    protocol: Literal["blind_detection_v1"] = "blind_detection_v1"
    operating_conf: float = Field(default=0.25, gt=0, le=1)
    iou_thresholds: List[float] = Field(default_factory=lambda: [0.5, 0.75], min_length=1, max_length=10)
    #: Optional UUID4 idempotency identity supplied by the browser.
    request_id: str = Field(default="", max_length=36)
    #: The exact scope the user confirmed in the eligibility preview.
    preview_digest: str = Field(default="", max_length=64)


class ModelEvaluationEligibilityReq(BaseModel):
    """Preview qualification for the current selection without creating anything."""

    version_ids: List[str] = Field(min_length=1, max_length=8)
    selection_ref: str = Field(min_length=20, max_length=128)
    # The preview binds the evaluation parameters it was computed with, so the
    # confirmed scope and the submitted scope are the same scope.
    protocol: Literal["blind_detection_v1"] = "blind_detection_v1"
    operating_conf: float = Field(default=0.25, gt=0, le=1)
    iou_thresholds: List[float] = Field(default_factory=lambda: [0.5, 0.75], min_length=1, max_length=10)
    name: str = Field(default="", max_length=160)
    description: str = Field(default="", max_length=2000)
