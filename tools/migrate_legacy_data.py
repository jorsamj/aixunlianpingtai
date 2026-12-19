#!/usr/bin/env python3
"""Historical U3 migration center CLI (scan or run with a persistent checkpoint)."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from platform_core.legacy_migration_center import migrate, scan


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--scan", action="store_true")
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--task-id", default="")
    parser.add_argument("--project", action="append", default=[])
    parser.add_argument("--dsn-env", default="MC_MIGRATION_POSTGRES_DSN")
    args = parser.parse_args(argv)
    if args.scan == args.run:
        parser.error("choose exactly one of --scan or --run")
    if args.scan:
        print(json.dumps(scan(args.data_dir), ensure_ascii=False, indent=2))
        return 0
    dsn = os.environ.get(args.dsn_env, "")
    if not dsn:
        print(f"migration DSN environment is empty: {args.dsn_env}", file=sys.stderr)
        return 2
    if not args.task_id:
        parser.error("--task-id is required for --run")
    result = migrate(
        args.data_dir, dsn=dsn, task_id=args.task_id,
        project_ids=args.project or None,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
