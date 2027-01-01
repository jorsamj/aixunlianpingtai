"""Read-only forward/reverse training/material trace commands."""
from __future__ import annotations

from pathlib import Path
from typing import Iterable

from .contracts import AuditResult
from .inventory import run_inventory_or_preflight
from .io import AuditError
from .model_trace import parse_material_selector, parse_model_version_selector


def run_trace(
    data_dir: str | Path,
    output_dir: str | Path,
    *,
    model_version: str | None = None,
    material: str | None = None,
    task: str | None = None,
    page_size: int = 500,
    content_check: bool = False,
    content_max_files: int | None = None,
    content_max_bytes: int | None = None,
    deep_check: bool = False,
    frozen_copy: bool = False,
) -> AuditResult:
    selectors = [item for item in (model_version, material, task) if item]
    if len(selectors) != 1:
        raise AuditError("TRACE_SELECTOR_REQUIRED", "trace 必须且只能指定 --model-version、--material 或 --task 之一")
    projects: list[str] = []
    algorithms: list[str] = []
    versions: list[str] = []
    materials: list[str] = []
    tasks: list[str] = []
    if model_version:
        parsed = parse_model_version_selector(model_version)
        projects = [parsed["project"]]
        algorithms = [parsed["algorithm"]]
        versions = [parsed["version"]]
    elif material:
        parsed = parse_material_selector(material)
        if parsed["project"]:
            projects = [parsed["project"]]
        materials = [parsed["material"]]
    else:
        tasks = [str(task)]
    # The trace intentionally reuses the single read-only collector so the
    # returned graph is produced by the same Owner/Schema adapters as inventory.
    return run_inventory_or_preflight(
        data_dir,
        output_dir,
        command="trace",
        projects=projects,
        algorithms=algorithms,
        versions=versions,
        materials=materials,
        tasks=tasks,
        page_size=page_size,
        content_check=content_check,
        content_max_files=content_max_files,
        content_max_bytes=content_max_bytes,
        deep_check=deep_check,
        frozen_copy=frozen_copy,
        preflight=False,
    )
