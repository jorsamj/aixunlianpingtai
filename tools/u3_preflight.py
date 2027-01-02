#!/usr/bin/env python3
"""Read-only U3 PostgreSQL deployment preflight and rollback readiness.

Operator-invoked only. Never initializes the PG schema, never switches the
production Picker, never writes business data. Exit 0 only when READY.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from platform_core.u3_deployment_preflight import preflight, rollback_readiness


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--dsn-env", default="MC_TEST_POSTGRES_DSN",
                        help="environment variable holding the read-only DSN")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--rollback", action="store_true")
    args = parser.parse_args(argv)
    dsn = os.environ.get(args.dsn_env, "")
    report = rollback_readiness(args.data_dir, dsn) if args.rollback else preflight(args.data_dir, dsn)
    text = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0 if report.get("status") == "READY" or report.get("ready") is True else 1


if __name__ == "__main__":
    raise SystemExit(main())
