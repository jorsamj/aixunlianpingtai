"""Model/version selector helpers for read-only trace commands."""
from __future__ import annotations

from typing import Any

from .io import AuditError


def parse_model_version_selector(value: str) -> dict[str, str]:
    parts = str(value or "").strip().split(":")
    if len(parts) != 3 or any(not part for part in parts):
        raise AuditError("TRACE_SELECTOR_INVALID", "--model-version 必须为 project:algorithm:version")
    return {"project": parts[0], "algorithm": parts[1], "version": parts[2]}


def parse_material_selector(value: str) -> dict[str, str]:
    text = str(value or "").strip()
    if ":" in text:
        project, image_id = text.split(":", 1)
    else:
        project, image_id = "", text
    if not image_id:
        raise AuditError("TRACE_SELECTOR_INVALID", "--material 必须为 project:image_id 或 image_id")
    return {"project": project, "material": image_id}
