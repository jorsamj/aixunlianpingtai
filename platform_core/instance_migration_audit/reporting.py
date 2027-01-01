"""Small reporting helpers; detailed reports are streamed by command modules."""
from __future__ import annotations

from typing import Any, Mapping

from .contracts import AuditResult


def format_result(result: AuditResult) -> str:
    lines = [
        f"status={result.status} exit_code={result.exit_code}",
        f"output_dir={result.output_dir}",
    ]
    if result.manifest_path:
        lines.append(f"manifest={result.manifest_path}")
    if result.counts:
        lines.append("counts=" + ",".join(f"{k}:{v}" for k, v in sorted(result.counts.items())))
    if result.message:
        lines.append("message=" + result.message)
    return "\n".join(lines)


def summary_lines_for_scope(scope: Mapping[str, Any]) -> list[str]:
    return [f"- {key}: {scope.get(key)}" for key in sorted(scope)]
