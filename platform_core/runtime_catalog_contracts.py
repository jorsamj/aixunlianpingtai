from __future__ import annotations
from typing import Annotated, Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

class TrainingRobustnessPolicyReq(BaseModel):
    policy: Dict[str, Any]
    expected_revision: str


class LocalModelScanReq(BaseModel):
    roots: Optional[List[str]] = None
    max_results: int = 3000
    scope: Optional[Literal["directory", "full"]] = None


class MotherModelScanReq(BaseModel):
    roots: list[str] = Field(default_factory=list, max_length=8)


class MotherModelRegisterReq(BaseModel):
    idempotency_key: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")
    ownership: Literal["mother_model"]
    action: Literal["register", "register_and_verify"] = "register"
    selection: Literal["explicit", "filtered"]
    candidate_ids: list[Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]] = Field(default_factory=list, max_length=64)
    excluded_ids: list[Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]] = Field(default_factory=list, max_length=64)
    query: str = Field(default="", max_length=160)


class MotherModelVerifyReq(BaseModel):
    idempotency_key: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")
    selection: Literal["explicit", "filtered"]
    asset_ids: list[Annotated[str, Field(pattern=r"^pt_[0-9a-f]{24}$")]] = Field(default_factory=list, max_length=64)
    excluded_ids: list[Annotated[str, Field(pattern=r"^pt_[0-9a-f]{24}$")]] = Field(default_factory=list, max_length=64)
    query: str = Field(default="", max_length=160)
    status: Literal["", "UNVERIFIED", "CHECKING", "INVALID", "INCOMPATIBLE", "SANDBOX_UNAVAILABLE", "FAILED", "INTERRUPTED"] = ""


class UltralyticsEnvDetectReq(BaseModel):
    roots: Optional[List[str]] = None
    scope: Literal["auto", "fast", "full"] = "auto"


class TrainServerReq(BaseModel):
    name: str
    base_url: str
    api_key: Optional[str] = ""


class PaddleEnvReq(BaseModel):
    name: str = "本机飞桨"
    python_path: Optional[str] = ""
    paddledet_dir: Optional[str] = ""
    paddlex_dir: Optional[str] = ""


class PaddleDetectReq(BaseModel):
    roots: Optional[List[str]] = None
