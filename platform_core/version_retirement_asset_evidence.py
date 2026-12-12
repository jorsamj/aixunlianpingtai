"""Authoritative asset reference evidence for version retirement (RET-01).

The retirement preflight may only schedule a physical object for deletion when it
can prove *exclusivity*. This module is the single place that decides what such a
proof needs, so no caller can turn "I did not find another reference" into "there
is no other reference":

* every classification carries the ``proof_basis`` it actually rests on;
* an index that was not fully enumerated returns ``complete=False`` and the object
  stays ``UNKNOWN`` even when the index answered;
* object identity is ``(storage_source_id, bucket, object_key)`` plus the recorded
  content generation, so a re-created object at the same path is a different
  object;
* a reference class whose authority lives outside this platform (edge
  deployments) is reported as ``PRODUCTION_BLOCKED`` instead of being assumed
  absent.

No writes, no second asset owner, no storage or provider calls live here.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

EXCLUSIVE = "EXCLUSIVE"
SHARED = "SHARED"
UNKNOWN = "UNKNOWN"

#: Object identity fields that must be recorded before a location is meaningful.
LOCATION_FIELDS = ("storage_source_id", "bucket", "object_key")

#: A content generation is only trusted as a digest or a declared opaque token.
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class ReferenceIndexEvidence:
    """What one reference index actually answered, and how complete that answer is.

    ``complete`` is a statement about the enumeration, not about good intentions:
    an adapter that stops at a page limit, skips a project, or loses a query must
    report ``False`` and say why in ``reason``.
    """

    rows: Sequence[Mapping[str, Any]]
    complete: bool
    scope: str
    reason: str = ""
    #: When True the adapter can bind a content generation for every object and
    #: expects the preflight to require one. Isolated and production adapters set
    #: it; a plain list (legacy/lightweight callers) keeps the historical rule.
    require_generation: bool = False
    #: Non-binding observations for the diagnostics panel (counts, aliases). They
    #: never authorise or block a deletion by themselves.
    diagnostics: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class ProductionBlockedReference:
    """A reference class this platform cannot enumerate with a reliable contract.

    Example: board/edge deployments registered outside the platform. The preflight
    keeps blocking; it never reads this as "no reference".
    """

    scope: str
    reason: str
    code: str = "DEPLOYMENT_REFERENCE_PRODUCTION_BLOCKED"


@dataclass(frozen=True)
class ObjectEvidence:
    """One artifact location plus the decision the evidence supports."""

    location: dict[str, str]
    generation: dict[str, Any]
    state: str
    reason: str = ""
    proof_basis: str = ""
    references: tuple[dict[str, Any], ...] = ()


def object_location(artifact: Mapping[str, Any]) -> dict[str, str]:
    return {field: str(artifact.get(field) or "") for field in LOCATION_FIELDS}


def object_generation(artifact: Mapping[str, Any]) -> dict[str, Any]:
    """Recorded content generation; empty values are reported, never invented."""
    sha256 = str(artifact.get("sha256") or "").strip().lower()
    try:
        size = int(artifact.get("size_bytes") or 0)
    except (TypeError, ValueError):
        size = 0
    return {
        "sha256": sha256 if _SHA256.match(sha256) else "",
        "size_bytes": size if size > 0 else 0,
        "object_version_id": str(artifact.get("object_version_id") or artifact.get("etag") or ""),
        "artifact_id": str(artifact.get("artifact_id") or ""),
    }


def generation_verified(generation: Mapping[str, Any]) -> bool:
    return bool(generation.get("sha256")) and int(generation.get("size_bytes") or 0) > 0


def _same_location(left: Mapping[str, Any], right: Mapping[str, Any]) -> bool:
    return all(str(left.get(field) or "") == str(right.get(field) or "") for field in LOCATION_FIELDS)


def classify_object(
    artifact: Mapping[str, Any],
    evidence: ReferenceIndexEvidence | None,
    *,
    failed_reason: str = "",
) -> ObjectEvidence:
    """Classify one artifact location as EXCLUSIVE, SHARED or UNKNOWN.

    ``evidence`` is ``None`` when the probe raised or was not provided at all;
    ``failed_reason`` then names the missing evidence. A classification of
    EXCLUSIVE requires all of: a complete index, a bound content generation when
    the adapter requires one, and no other reference to the same location.
    """
    location = object_location(artifact)
    generation = object_generation(artifact)
    if not all(location.values()):
        return ObjectEvidence(location, generation, UNKNOWN, "OBJECT_IDENTITY_INCOMPLETE")
    if evidence is None:
        return ObjectEvidence(
            location, generation, UNKNOWN,
            failed_reason or "REFERENCE_EVIDENCE_UNAVAILABLE",
        )
    if evidence.require_generation and not generation_verified(generation):
        return ObjectEvidence(location, generation, UNKNOWN, "OBJECT_GENERATION_UNVERIFIED")
    artifact_id = generation["artifact_id"]
    others = tuple(
        dict(row) for row in evidence.rows
        if str(row.get("artifact_id") or "") != artifact_id and _same_location(row, location)
    )
    if others:
        return ObjectEvidence(
            location, generation, SHARED, "", "SAME_LOCATION_OTHER_ARTIFACT", others,
        )
    if not evidence.complete:
        # The index answered but did not finish: absence is unproven.
        return ObjectEvidence(
            location, generation, UNKNOWN,
            evidence.reason or "REFERENCE_INDEX_INCOMPLETE",
        )
    return ObjectEvidence(location, generation, EXCLUSIVE, "", evidence.scope)


def merge_index_evidence(
    parts: Sequence[ReferenceIndexEvidence | ProductionBlockedReference | None],
) -> tuple[ReferenceIndexEvidence | None, list[ProductionBlockedReference]]:
    """Combine several index answers into one classification input.

    Rows are unioned; completeness requires every part to be complete. A single
    adapter that answered partially makes the merged answer partial, which is what
    keeps a bounded probe from authorising a deletion.
    """
    blocked: list[ProductionBlockedReference] = []
    rows: list[dict[str, Any]] = []
    incomplete: list[str] = []
    scopes: list[str] = []
    require_generation = False
    for part in parts:
        if part is None:
            continue
        if isinstance(part, ProductionBlockedReference):
            blocked.append(part)
            continue
        rows.extend(dict(row) for row in part.rows)
        scopes.append(part.scope)
        require_generation = require_generation or part.require_generation
        if not part.complete:
            incomplete.append(part.reason or part.scope)
    if not scopes and not blocked:
        return None, blocked
    return ReferenceIndexEvidence(
        rows=rows,
        complete=not incomplete and not blocked,
        scope="+".join(scopes),
        reason="；".join(incomplete),
        require_generation=require_generation,
    ), blocked
