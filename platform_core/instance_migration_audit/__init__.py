"""Read-only full-instance migration audit capability (CLI/backend module).

This package observes existing Owner storage and emits reports only. It never
starts schedulers/workers, writes business databases, clears caches, migrates
data, or accesses external services.
"""
from .contracts import (
    EXIT_BLOCKED,
    EXIT_INCOMPLETE,
    EXIT_PASS,
    EXIT_TOOL_ERROR,
    FORMAT_VERSION,
    TOOL_VERSION,
    AuditResult,
)
from .compare import run_compare
from .inventory import run_inventory_or_preflight
from .path_audit import run_path_check
from .training_trace import run_trace

__all__ = [
    "AuditResult",
    "EXIT_BLOCKED",
    "EXIT_INCOMPLETE",
    "EXIT_PASS",
    "EXIT_TOOL_ERROR",
    "FORMAT_VERSION",
    "TOOL_VERSION",
    "run_compare",
    "run_inventory_or_preflight",
    "run_path_check",
    "run_trace",
]
