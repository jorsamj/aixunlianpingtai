"""One authoritative model identity for the independent-evaluation contracts.

The SEL freeze, its idempotent replay, the eligibility preview and the formal
submission must all describe a target model the same way. Two hand-rolled digests
(freezing with a joined code list, consuming with a canonical object) disagreed and
made a legitimately frozen evaluation cohort fail qualification, so the identity is
computed here and nowhere else.

The identity binds:
* the version id;
* the recorded weight SHA256 (what was actually evaluated);
* the **ordered** class mapping (class id -> code), which is the model's output
  identity;
* the class **set**, kept separately because shared negative-material qualification
  only needs the code set, while comparability needs the mapping.

Only the existing model owner provides the class binding; this module never invents
one.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping, Sequence

CONTRACT = "model-evaluation-identity-v1"


def canonical_digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    ).hexdigest()


def class_binding(codes: Sequence[str]) -> dict[str, Any]:
    """Ordered mapping plus its set projection, both derived from one input."""
    ordered = [[index, str(code)] for index, code in enumerate(codes)]
    return {"ordered": ordered, "codes": sorted({str(code) for code in codes})}


def model_identity(version: Mapping[str, Any], codes: Sequence[str]) -> dict[str, Any]:
    """The frozen identity of one evaluated model version."""
    version_id = str(version.get("id") or "").strip()
    if not version_id:
        raise ValueError("model identity requires a version id")
    digest = str(version.get("model_sha256") or version.get("pretrained_sha256") or "").strip().lower()
    if len(digest) != 64:
        raise ValueError("model identity requires the recorded weight digest")
    binding = class_binding(codes)
    if not binding["ordered"]:
        raise ValueError("model identity requires the frozen class binding")
    payload = {
        "contract": CONTRACT,
        "version_id": version_id,
        "model_sha256": digest,
        "class_binding": binding,
    }
    return {
        "version_id": version_id,
        "model_sha256": digest,
        "class_digest": canonical_digest(payload),
        "class_codes": binding["codes"],
        "class_count": len(binding["ordered"]),
    }


def identities_digest(identities: Sequence[Mapping[str, Any]]) -> str:
    """Stable digest of the whole target model set."""
    return canonical_digest([
        {"version_id": str(row.get("version_id") or ""),
         "model_sha256": str(row.get("model_sha256") or ""),
         "class_digest": str(row.get("class_digest") or "")}
        for row in sorted(identities, key=lambda row: str(row.get("version_id") or ""))
    ])
