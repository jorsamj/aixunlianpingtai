"""Deployment reference evidence for version retirement (RET-01 / D5).

A delivered version is referenced by deployment records even after the job has
finished, so a retirement that only looks at *active* jobs would schedule a
deleted model that a deployment still needs.

Two reference classes are kept apart on purpose:

``PLATFORM``
    Deployment records this platform owns (``<project>/deploy/jobs/*/job.json``).
    They can be enumerated completely, with a hard bound; exceeding the bound is
    reported as incomplete instead of being silently truncated.

``EDGE``
    Board / customer-side deployments registered outside this platform. There is
    no reliable inventory contract for them today, so they are reported as
    ``PRODUCTION_BLOCKED`` rather than assumed absent.

Nothing here writes, deletes or contacts a device.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Mapping

from .version_retirement_asset_evidence import ProductionBlockedReference

#: Hard bound for the platform's own deployment records in one preflight.
MAX_DEPLOYMENT_RECORDS = 5000

#: Reference classes whose authority is outside this platform.
EXTERNAL_SCOPE = "EDGE_BOARD_DEPLOYMENTS"
EXTERNAL_REASON = (
    "板端/客户侧部署清单不由本平台持有，无法证明该版本未被外部部署引用；"
    "需现场部署清单或板端管理接口的正式联调证据后才能解除"
)


def _references_version(job: Mapping[str, Any], algorithm_id: str, version_id: str) -> bool:
    """Same identity rule the active-reference check already uses."""
    source = job.get("source_meta") or {}
    trace = job.get("source_trace") or {}
    return bool(
        (str(source.get("algorithm_id") or "") == algorithm_id
         and str(source.get("version_id") or "") == version_id)
        or (str(trace.get("algorithm_id") or "") == algorithm_id
            and str(trace.get("version_id") or "") == version_id)
        or str(job.get("source_id") or "") == f"version::{algorithm_id}::{version_id}"
    )


def internal_deployment_references(
    deploy_root: str | Path,
    read_json: Callable[[Path, Any], Any],
    *,
    algorithm_id: str,
    version_id: str,
    limit: int = MAX_DEPLOYMENT_RECORDS,
) -> list[dict[str, str]]:
    """Every platform-owned deployment record that still names this version.

    Raises ``ValueError`` when the record count exceeds ``limit``: an incomplete
    enumeration must not be read as "no deployment".
    """
    import json

    root = Path(deploy_root)
    jobs_root = root / "jobs"
    if not jobs_root.exists():
        return []
    found: list[dict[str, str]] = []
    inspected = 0
    for job_file in sorted(jobs_root.glob("*/job.json")):
        inspected += 1
        if inspected > limit:
            raise ValueError(f"部署记录超过 {limit} 条，无法完整枚举")
        try:
            job = read_json(job_file, {})
        except (OSError, ValueError, json.JSONDecodeError):
            raise ValueError("部署记录无法读取")
        if not isinstance(job, Mapping):
            raise ValueError("部署记录结构异常")
        if not _references_version(job, algorithm_id, version_id):
            continue
        found.append({
            "id": str(job.get("id") or job_file.parent.name),
            "kind": "PLATFORM_DEPLOYMENT",
            "status": str(job.get("status") or ""),
            "reason": "该版本仍被平台部署记录引用",
        })
    return found


def external_deployment_scope() -> ProductionBlockedReference:
    """The reference class this platform cannot prove either way."""
    return ProductionBlockedReference(
        scope=EXTERNAL_SCOPE,
        reason=EXTERNAL_REASON,
        code="DEPLOYMENT_REFERENCE_PRODUCTION_BLOCKED",
    )
