from __future__ import annotations
from typing import Annotated, Any, Dict, List, Literal, Optional, Union
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator
from platform_core.annotation_candidates import CandidateDecision

class AnnotationTaskCreateReq(BaseModel):
    image_ids: List[str]
    # Opt-in ZIP origin; the server freezes the actual unannotated image list
    # without making the browser round-trip thousands of IDs.
    selection_ref: Optional[str] = None
    excluded_image_ids: List[str] = Field(default_factory=list, max_length=10000)
    source_batch_id: Optional[str] = None
    labels_text: str = ""
    reference_image_ids: Optional[List[str]] = None
    threshold: float = 0.45
    overwrite: bool = False
    task_name: str = "AI自动标注任务"
    provider_id: Optional[str] = None
    model_config_id: Optional[str] = None
    prompt_template_id: Optional[str] = None
    business_instruction: str = ""
    prompt_override: str = Field(default="", max_length=12000)
    preview_count: int = 0
    # Browser retries keep this stable until the confirmed configuration changes.
    # Older API callers may omit it and retain their original creation behavior.
    request_id: str = ""
    # Opt-in supplemental GT review. The server derives missing labels per
    # image from formal GT; the browser must not supply its own GT scopes.
    review_scope_policy: Literal["task_uniform_legacy", "per_image_required"] = "task_uniform_legacy"
    expected_material_revision: Optional[int] = None
    expected_annotation_revision: Optional[int] = None


class AnnotationDecisionReq(BaseModel):
    decisions: List[CandidateDecision]
    reject_unmentioned: bool = True
    accept_unmentioned: bool = False
    commit: bool = True
    # Human-confirmed partial formal GT commit; all other task candidates remain pending.
    commit_selected: bool = False
    label_mapping: Dict[str, str] = Field(default_factory=dict)
    # Opt-in isolated decision; older clients keep their batch/mapping behavior.
    single_candidate: bool = False
    # Optional durable review submission identity; legacy callers remain valid.
    request_id: str = ""
    review_revision: Optional[int] = Field(default=None, ge=0)
    expected_remaining: Optional[int] = Field(default=None, ge=0)


class AnnotationSelectionMembershipReq(BaseModel):
    selection_ref: str
    image_ids: List[str] = Field(default_factory=list, max_length=100)


def _canonical_uuid4(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("request_id must be a UUID4 string")
    try:
        parsed = UUID(value)
    except (ValueError, AttributeError, TypeError) as error:
        raise ValueError("request_id must be a UUID4 string") from error
    if parsed.version != 4 or str(parsed) != value.strip().lower():
        raise ValueError("request_id must be a canonical lowercase UUID4")
    return str(parsed)


class AnnotationSelectionV61Filters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(default="", max_length=1000)
    labels: List[str] = Field(default_factory=list, max_length=100)
    annotation_state: Optional[Literal["all", "unannotated", "annotated", "confirmed_empty", "partial", "needs_review"]] = None
    sample_kind: Optional[Literal["all", "positive", "negative"]] = None
    storage_source_id: List[str] = Field(default_factory=list, max_length=100)
    processing_status: Optional[str] = Field(default=None, max_length=64)
    annotated: Optional[StrictBool] = None
    source_batch_id: Optional[str] = Field(default=None, max_length=128)
    quality_status: Optional[Literal["pending_decision", "processed", "issue"]] = None
    created_from: Optional[str] = Field(default=None, max_length=32)
    created_to: Optional[str] = Field(default=None, max_length=32)
    dataset_id: Optional[str] = Field(default=None, max_length=512)

    @field_validator("storage_source_id", mode="before")
    @classmethod
    def _storage_source_list(cls, value: Any) -> Any:
        # Existing clients hold either a scalar selector or an array. Both
        # normalize to the same v61 repeated-query semantics after validation.
        return [value] if isinstance(value, str) else value


class AnnotationSelectionFilteredReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["filtered"]
    request_id: str = Field(min_length=36, max_length=36)
    expected_repository_revision: StrictInt = Field(ge=0)
    filters: AnnotationSelectionV61Filters
    excluded_image_ids: List[str] = Field(default_factory=list, max_length=10000)

    @field_validator("request_id")
    @classmethod
    def _request_id_uuid4(cls, value: str) -> str:
        return _canonical_uuid4(value)


class AnnotationSelectionEditedReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["edited"]
    request_id: str = Field(min_length=36, max_length=36)
    expected_repository_revision: StrictInt = Field(ge=0)
    previous_ref: str = Field(min_length=1, max_length=128)
    added_image_ids: List[str] = Field(default_factory=list, max_length=50000)
    excluded_image_ids: List[str] = Field(default_factory=list, max_length=10000)

    @field_validator("request_id")
    @classmethod
    def _request_id_uuid4(cls, value: str) -> str:
        return _canonical_uuid4(value)


AnnotationSelectionV61Req = Annotated[
    Union[AnnotationSelectionFilteredReq, AnnotationSelectionEditedReq],
    Field(discriminator="mode"),
]


class AnnotationComparisonReq(BaseModel):
    baseline: List[dict] = Field(default_factory=list, max_length=500)
    predictions: List[dict] = Field(default_factory=list, max_length=500)
    complete: bool = False
    image_width: Optional[int] = Field(default=None, gt=0)
    threshold: float = Field(default=0.5, gt=0, le=1)


class AnnotationDraftReq(BaseModel):
    boxes: List[Dict[str, Any]] = Field(default_factory=list, max_length=300)
    revision: int = Field(ge=0)
    request_id: str
    source_content_sha256: Optional[str] = None
    auto_resolution: bool = False


class AnnotationDraftBatchEntry(AnnotationDraftReq):
    image_id: str


class AnnotationDraftBatchReq(BaseModel):
    items: List[AnnotationDraftBatchEntry] = Field(min_length=1, max_length=25)


class ConfirmedDraftSelection(BaseModel):
    image_id: str = Field(min_length=1, max_length=256)
    draft_revision: StrictInt = Field(ge=1)
    source_content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class BulkFormalIntentReq(BaseModel):
    request_id: str = Field(min_length=12, max_length=80)
    selection_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    review_revision: StrictInt = Field(ge=0)
    excluded_image_ids: list[str] = Field(default_factory=list, max_length=50000)


class AnnotationTransferReq(BaseModel):
    request_id: str
    image_ids: List[str] = Field(default_factory=list, max_length=200)
    selection_id: Optional[str] = None
    excluded_image_ids: List[str] = Field(default_factory=list, max_length=50000)
    category_ids: List[str] = Field(min_length=1, max_length=100)
    algorithm_id: str = ''
    confirm_absent: bool = False
    review_revision: Optional[int] = None
