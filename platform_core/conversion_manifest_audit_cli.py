"""Bounded ops CLI for historical conversion manifest audit and repair.

Read-only by default. Nothing is written unless ``repair --apply`` is passed
together with an explicit ``--operation-id``, ``--reason`` and (recommended)
``--expected-digest``.

Usage:
  python -m platform_core.conversion_manifest_audit_cli audit \
      --data-dir /data/platform-data --project f1fb1e6fa373 \
      [--job 6de50adffc19aa95629acd07] [--algorithm ID] [--version ID] \
      [--target sophon] [--limit 50]

  python -m platform_core.conversion_manifest_audit_cli repair \
      --data-dir /data/platform-data --project f1fb1e6fa373 \
      --job 6de50adffc19aa95629acd07 --operation-id repair-20261209-01 \
      --reason "known producer order bug" --expected-digest OLD_SHA256 \
      [--actor NAME] [--apply]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .conversion_manifest_audit import (
    ConversionManifestAuditError,
    audit_conversion_manifests,
    repair_conversion_manifest,
)


def _emit(value) -> None:
    sys.stdout.write(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="conversion_manifest_audit",
                                     description="Scoped conversion manifest audit (read-only first)")
    sub = parser.add_subparsers(dest="command", required=True)

    audit = sub.add_parser("audit", help="classify historical manifests without writing")
    audit.add_argument("--data-dir", required=True)
    audit.add_argument("--project", required=True)
    audit.add_argument("--job", default="")
    audit.add_argument("--algorithm", default="")
    audit.add_argument("--version", default="")
    audit.add_argument("--target", default="")
    audit.add_argument("--limit", type=int, default=50)

    repair = sub.add_parser("repair", help="recover one KNOWN_PRODUCER_ORDER_BUG manifest")
    repair.add_argument("--data-dir", required=True)
    repair.add_argument("--project", required=True)
    repair.add_argument("--job", required=True)
    repair.add_argument("--operation-id", required=True)
    repair.add_argument("--reason", required=True)
    repair.add_argument("--actor", default="")
    repair.add_argument("--expected-digest", default="")
    repair.add_argument("--apply", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "audit":
            _emit(audit_conversion_manifests(
                Path(args.data_dir), project_id=args.project, job_id=args.job,
                algorithm_id=args.algorithm, version_id=args.version,
                target=args.target, limit=args.limit))
            return 0
        _emit(repair_conversion_manifest(
            Path(args.data_dir), project_id=args.project, job_id=args.job,
            operation_id=args.operation_id, reason=args.reason, actor=args.actor,
            expected_digest=args.expected_digest, apply=bool(args.apply)))
        return 0
    except ConversionManifestAuditError as error:
        _emit({"error": error.code, "message": str(error), "detail": error.detail})
        return 2
    except ValueError as error:
        _emit({"error": "INVALID_REQUEST", "message": str(error)})
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
