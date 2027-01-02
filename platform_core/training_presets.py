"""Server-owned training strategy presets (FP-05).

The browser used to own the quick/full/complex policy constants, so the platform
had no single authoritative definition of a preset. This module is that single
source: the API exposes it, the creation page consumes it, and a task freezes the
resolved values at creation time, so a later preset change can never alter an
already created task.

Values are the previously agreed policy and are intentionally explicit:
* full  - 250 epochs, 800 px, 12 workers (the established default batch).
* complex - 250 epochs on a first training, 150 when iterating, 800 px.
* quick - 30 epochs on a first training, 20 when iterating, 640 px.

Resource allocation is still decided by the assigned Worker at execution time;
these presets never pin batch/cache or bypass the scheduler.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

TRAINING_PRESETS_SCHEMA_VERSION = 1
# Bump when a value below changes; clients may cache by this revision.
TRAINING_PRESETS_REVISION = "2026-12-06.1"

TRAINING_PRESETS: dict[str, dict[str, dict[str, Any]]] = {
    "quick": {
        "first": {"epochs": 30, "imgsz": 640},
        "iteration": {"epochs": 20, "imgsz": 640},
    },
    "complex": {
        "first": {"epochs": 250, "imgsz": 800},
        "iteration": {"epochs": 150, "imgsz": 800},
    },
    "full": {
        "first": {"epochs": 250, "imgsz": 800, "workers": 12},
        "iteration": {"epochs": 250, "imgsz": 800, "workers": 12},
    },
}


def training_presets_payload() -> dict[str, Any]:
    """Return an isolated copy so callers can never mutate the canonical policy."""
    return {
        "schema_version": TRAINING_PRESETS_SCHEMA_VERSION,
        "revision": TRAINING_PRESETS_REVISION,
        "modes": deepcopy(TRAINING_PRESETS),
    }
