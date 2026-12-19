from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from datetime import date
from typing import Any, Mapping, Sequence


# Absolute safety ceiling. Individual consumers apply narrower operation-specific
# limits; durable CLEAN / MARK_CLEAN_SKIPPED batches need to freeze large explicit
# upload selections without relying on giant SQL IN clauses.
MAX_EXPLICIT_MATERIAL_IDS = 100_000
MAX_EXPLICIT_SELECTION_IDS = MAX_EXPLICIT_MATERIAL_IDS
MAX_FILTERED_EXCLUSION_IDS = 500


def _normalized_values(values: Sequence[object] | None) -> tuple[str, ...]:
    if isinstance(values, (str, bytes)):
        raise TypeError("multi-value material fields must be arrays")
    return tuple(dict.fromkeys(text for value in values or () if (text := str(value or "").strip())))


class SelectionScope(str, Enum):
    CURRENT_PAGE = "CURRENT_PAGE"
    SELECTED = "SELECTED"
    FILTERED = "FILTERED"


@dataclass(frozen=True)
class MaterialFilters:
    """Validated material-list filters shared by estimates, pages and workers."""

    query: str = ""
    name: str = ""
    storage_source_ids: tuple[str, ...] = ()
    processing_status: str | None = None
    split: str | None = None
    labels: tuple[str, ...] = ()
    annotated: bool | None = None
    annotation_state: str | None = None
    sample_kind: str | None = None
    partial_labels: tuple[str, ...] = ()
    dataset_id: str | None = None
    source_batch_id: str | None = None
    source_batch_image_ids: tuple[str, ...] = ()
    quality_status: str | None = None
    created_from: str | None = None
    created_to: str | None = None

    def __post_init__(self) -> None:
        query = str(self.query or "").strip()
        name = str(self.name or "").strip()
        if query and name and query != name:
            raise ValueError("query and name filters must match when both are provided")
        if self.annotated is not None and not isinstance(self.annotated, bool):
            raise TypeError("annotated must be a boolean or null")
        object.__setattr__(self, "query", query or name)
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "storage_source_ids", _normalized_values(self.storage_source_ids))
        object.__setattr__(self, "labels", _normalized_values(self.labels))
        object.__setattr__(self, "partial_labels", _normalized_values(self.partial_labels))
        object.__setattr__(self, "source_batch_image_ids", _normalized_values(self.source_batch_image_ids))
        for field_name in ("processing_status", "split", "annotation_state", "sample_kind"):
            value = getattr(self, field_name)
            object.__setattr__(self, field_name, str(value).strip().lower() if value is not None and str(value).strip() else None)
        if self.annotation_state == "all":
            object.__setattr__(self, "annotation_state", None)
        if self.sample_kind == "all":
            object.__setattr__(self, "sample_kind", None)
        if self.sample_kind not in (None, "positive", "negative"):
            raise ValueError("invalid sample_kind")
        object.__setattr__(self, 'dataset_id', str(self.dataset_id or '').strip() or None)
        object.__setattr__(self, 'source_batch_id', str(self.source_batch_id).strip() if self.source_batch_id else None)
        if self.quality_status not in (None, '', 'pending_decision', 'processed', 'issue'):
            raise ValueError('invalid quality_status')
        for field_name in ('created_from', 'created_to'):
            value = getattr(self, field_name)
            object.__setattr__(self, field_name, date.fromisoformat(str(value)).isoformat() if value else None)
        if self.created_from and self.created_to and self.created_from > self.created_to:
            raise ValueError('created_from must not be after created_to')

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any] | None) -> "MaterialFilters":
        if value is None:
            return cls()
        if isinstance(value, cls):
            return value
        if not isinstance(value, Mapping):
            raise TypeError("material filters must be an object")
        allowed = set(cls.__dataclass_fields__)
        unknown = sorted(set(value) - allowed)
        if unknown:
            raise ValueError(f"unknown material filter fields: {', '.join(unknown)}")
        return cls(**dict(value))

    def as_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "storage_source_ids": list(self.storage_source_ids),
            "processing_status": self.processing_status,
            "split": self.split,
            "labels": list(self.labels),
            "annotated": self.annotated,
            "annotation_state": self.annotation_state,
            **({"sample_kind": self.sample_kind} if self.sample_kind else {}),
            **({"partial_labels": list(self.partial_labels)} if self.partial_labels else {}),
            **{key:getattr(self,key) for key in ('dataset_id','source_batch_id','quality_status','created_from','created_to') if getattr(self,key)},
        }


@dataclass(frozen=True)
class MaterialSelectionSpec:
    scope: SelectionScope
    filters: MaterialFilters = MaterialFilters()
    image_ids: tuple[str, ...] = ()
    repository_revision: int | None = None
    excluded_image_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        try:
            scope = self.scope if isinstance(self.scope, SelectionScope) else SelectionScope(str(self.scope).strip().upper())
        except ValueError as error:
            raise ValueError("invalid material selection scope") from error
        filters = MaterialFilters.from_mapping(self.filters)
        image_ids = _normalized_values(self.image_ids)
        if not isinstance(self.excluded_image_ids, (list, tuple)) or any(
            not isinstance(value, str) or not value.strip() for value in self.excluded_image_ids
        ):
            raise ValueError("excluded_image_ids must contain nonempty image IDs")
        excluded = _normalized_values(self.excluded_image_ids)
        if len(excluded) > MAX_FILTERED_EXCLUSION_IDS:
            raise ValueError(f"filtered exclusions are limited to {MAX_FILTERED_EXCLUSION_IDS} IDs")
        if excluded and scope is not SelectionScope.FILTERED:
            raise ValueError("only FILTERED selection can exclude image IDs")
        if len(image_ids) > MAX_EXPLICIT_MATERIAL_IDS:
            raise ValueError(f"explicit material selection is limited to {MAX_EXPLICIT_MATERIAL_IDS} ids")
        if scope is SelectionScope.FILTERED and image_ids:
            raise ValueError("FILTERED selection must not include explicit image ids")
        if scope is not SelectionScope.FILTERED and not image_ids:
            raise ValueError(f"{scope.value} selection requires image ids")
        revision = self.repository_revision
        if revision is not None:
            if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
                raise ValueError("repository_revision must be a non-negative integer or null")
        object.__setattr__(self, "scope", scope)
        object.__setattr__(self, "filters", filters)
        object.__setattr__(self, "image_ids", image_ids)
        object.__setattr__(self, "excluded_image_ids", excluded)

    def filtered_predicate(self, materials):
        clauses, params = materials._filters(self.filters)
        if self.excluded_image_ids:
            placeholders = ",".join("?" for _ in self.excluded_image_ids)
            clauses.append(f"m.id NOT IN ({placeholders})")
            params.extend(self.excluded_image_ids)
        return clauses, params

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any], *, allow_filtered_exclusions: bool = False) -> "MaterialSelectionSpec":
        if isinstance(value, cls):
            if value.excluded_image_ids and not allow_filtered_exclusions:
                raise ValueError("filtered exclusions are supported only for CLEAN material batches")
            return value
        if not isinstance(value, Mapping):
            raise TypeError("material selection must be an object")
        allowed = set(cls.__dataclass_fields__)
        if not allow_filtered_exclusions:
            allowed.remove("excluded_image_ids")
        unknown = sorted(set(value) - allowed)
        if unknown:
            raise ValueError(f"unknown material selection fields: {', '.join(unknown)}")
        return cls(**dict(value))

    def as_dict(self) -> dict[str, Any]:
        return {
            "scope": self.scope.value,
            "filters": self.filters.as_dict(),
            "image_ids": list(self.image_ids),
            "repository_revision": self.repository_revision,
            **({"excluded_image_ids": list(self.excluded_image_ids)} if self.excluded_image_ids else {}),
        }
