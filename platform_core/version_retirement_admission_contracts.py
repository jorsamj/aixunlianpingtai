"""Request contracts for guarded version-retirement admission (RET-04)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class RetirementAdmissionReq(BaseModel):
    """What the operator confirmed.

    The digest is the identity of the preflight the panel displayed; the server
    re-derives the preflight and refuses a digest it did not just issue.
    """

    action: Literal["rollback", "delete_version"]
    expected_current_version_id: str = Field(min_length=1, max_length=128)
    preflight_revision: int = Field(ge=0, le=2**53)
    preflight_digest: str = Field(min_length=64, max_length=64)
    operation_id: str = Field(default="", max_length=36)
    target_version_id: str = Field(default="", max_length=128)
    retirement_version_id: str = Field(default="", max_length=128)
    confirmed: bool = False


class RetirementRecoveryReq(BaseModel):
    limit: int = Field(default=20, ge=1, le=50)
