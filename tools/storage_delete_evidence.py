#!/usr/bin/env python3
"""Read-only storage-source delete evidence inventory.

Reports material, model-artifact and external-publication references for one
configured source. Never deletes, never contacts the backend and never treats an
unreachable backend as zero references. Physical retirement is NOT_CHECKED.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from platform_core.storage.source_repository import StorageSourceRepository
from platform_core.storage_source_delete_evidence import collect_reference_evidence


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--source-id", required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    repository = StorageSourceRepository.open_readonly(
        args.data_dir / "storage" / "storage_sources.sqlite3"
    )
    source = repository.get(args.source_id)
    if source is None:
        print("STORAGE_SOURCE_NOT_FOUND", file=sys.stderr)
        return 2
    try:
        evidence = collect_reference_evidence(
            source, projects_root=args.data_dir / "projects",
        )
    except Exception as error:  # noqa: BLE001 - evidence boundary
        print(f"STORAGE_SOURCE_DELETE_EVIDENCE_INCOMPLETE: {error}", file=sys.stderr)
        return 2
    report = {
        "source_id": source.id,
        "source_name": source.name,
        "source_type": source.type,
        **evidence,
        "physical_retirement": "NOT_CHECKED",
        "delete_allowed": not any(evidence.values()),
    }
    text = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0 if report["delete_allowed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
