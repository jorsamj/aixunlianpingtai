#!/usr/bin/env python
"""Offline read-only instance migration audit CLI.

Never provide an apply/delete/sync/restore/migrate subcommand. All checks are
read-only observations of an explicitly supplied data root.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Make the repository importable when invoked directly as a script.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from platform_core.instance_migration_audit import (  # noqa: E402
    EXIT_TOOL_ERROR,
    run_compare,
    run_inventory_or_preflight,
    run_path_check,
    run_trace,
)
from platform_core.instance_migration_audit.io import AuditError, redact_text  # noqa: E402
from platform_core.instance_migration_audit.reporting import format_result  # noqa: E402


def _add_scan_args(parser: argparse.ArgumentParser, *, with_filters: bool = True) -> None:
    parser.add_argument("--data-dir", required=True, help="被检查数据根目录（必须显式提供，禁止自动回落业务目录）")
    parser.add_argument("--output", required=True, help="独立输出目录（不得位于被检查数据根内，禁止覆盖已有文件）")
    parser.add_argument("--page-size", type=int, default=500, help="键集分页批次大小（不改变业务范围）")
    parser.add_argument("--max-items", type=int, default=None, help="受控最大资产条数；达到后报告截断/不完整")
    parser.add_argument("--deep-check", action="store_true", help="显式 SQLite 轻量完整性检查（成本更高，默认关闭）")
    parser.add_argument("--frozen-copy", action="store_true", help="声明输入是隔离静止副本；仅来源声明，不代替一致性证明")
    if with_filters:
        parser.add_argument("--project", action="append", default=[], help="限定项目 ID（可重复）")
        parser.add_argument("--algorithm", action="append", default=[], help="限定算法 ID（可重复）")
        parser.add_argument("--version", action="append", default=[], help="限定模型版本 ID（可重复）")
        parser.add_argument("--task", action="append", default=[], help="限定任务 ID（可重复）")
        parser.add_argument("--material", action="append", default=[], help="限定素材 ID（可重复）")
        parser.add_argument("--kind", action="append", default=[], help="限定资产类型（可重复）")


def _add_content_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--content-check", action="store_true", help="显式计算文件字节 SHA256（默认关闭；必须同时给预算）")
    parser.add_argument("--content-max-files", type=int, default=None, help="--content-check 文件数量上限")
    parser.add_argument("--content-max-bytes", type=int, default=None, help="--content-check 累计字节预算")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="instance_migration_audit.py",
        description="畅联云算法训练平台只读实例迁移安全审计（不执行任何迁移/清理/发布）",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    inventory = sub.add_parser("inventory", help="生成只读完整实例资产清单")
    _add_scan_args(inventory)
    _add_content_args(inventory)
    inventory.add_argument("--mapping", default="", help="可选路径映射文件（仅用于路径依赖标注）")

    preflight = sub.add_parser("preflight", help="SQLite/文件/活动任务/路径依赖预检")
    _add_scan_args(preflight)
    preflight.add_argument("--mapping", default="", help="可选路径映射文件")

    compare = sub.add_parser("compare", help="对账源实例与目标实例清单")
    compare.add_argument("--source", required=True, help="源清单目录")
    compare.add_argument("--target", required=True, help="目标清单目录")
    compare.add_argument("--output", required=True, help="独立对账报告目录")
    compare.add_argument("--mapping", default="", help="可选路径映射文件；只有可靠映射证明一致时才认定合法路径变化")

    trace = sub.add_parser("trace", help="模型/素材/任务正向与反向追溯")
    trace.add_argument("--data-dir", required=True, help="被检查数据根目录（必须显式提供）")
    trace.add_argument("--output", required=True, help="独立输出目录")
    selector = trace.add_mutually_exclusive_group(required=True)
    selector.add_argument("--model-version", help="project:algorithm:version")
    selector.add_argument("--material", help="project:image_id 或 image_id")
    selector.add_argument("--task", help="任务 ID")
    trace.add_argument("--page-size", type=int, default=500)
    trace.add_argument("--deep-check", action="store_true")
    trace.add_argument("--frozen-copy", action="store_true")
    _add_content_args(trace)

    path_check = sub.add_parser("path-check", help="路径依赖与目标映射预览（不写回、不移动文件）")
    path_check.add_argument("--data-dir", required=True)
    path_check.add_argument("--output", required=True)
    path_check.add_argument("--mapping", required=True, help="路径映射 JSON 文件")
    path_check.add_argument("--max-items", type=int, default=None, help="每个来源受控最大条数；达到上限报告截断/不完整")
    return parser


def _validate_positive(value, name: str) -> None:
    if value is not None and int(value) < 1:
        raise AuditError("ARGUMENT_INVALID", f"{name} 必须是正整数")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        page_size = getattr(args, "page_size", None)
        if page_size is not None:
            _validate_positive(page_size, "--page-size")
        if getattr(args, "max_items", None) is not None:
            _validate_positive(args.max_items, "--max-items")
        if getattr(args, "content_check", False):
            if not args.content_max_files or not args.content_max_bytes:
                raise AuditError(
                    "CONTENT_CHECK_BUDGET_REQUIRED",
                    "--content-check 必须同时提供 --content-max-files 和 --content-max-bytes 正整数预算",
                )
            _validate_positive(args.content_max_files, "--content-max-files")
            _validate_positive(args.content_max_bytes, "--content-max-bytes")
        elif args.command in {"inventory", "trace"} and (args.content_max_files or args.content_max_bytes):
            raise AuditError("CONTENT_CHECK_BUDGET_WITHOUT_FLAG", "未启用 --content-check 时不应提供内容检查预算")
        if args.command in {"inventory", "preflight"}:
            result = run_inventory_or_preflight(
                args.data_dir, args.output, command=args.command,
                projects=args.project, algorithms=args.algorithm, versions=args.version,
                tasks=args.task, materials=args.material, kinds=args.kind,
                page_size=args.page_size, max_items=args.max_items,
                content_check=getattr(args, "content_check", False),
                content_max_files=getattr(args, "content_max_files", None),
                content_max_bytes=getattr(args, "content_max_bytes", None),
                deep_check=args.deep_check, frozen_copy=args.frozen_copy,
                mapping_file=args.mapping or None, preflight=args.command == "preflight",
            )
        elif args.command == "compare":
            result = run_compare(args.source, args.target, args.output, mapping_file=args.mapping or None)
        elif args.command == "trace":
            result = run_trace(
                args.data_dir, args.output,
                model_version=args.model_version, material=args.material, task=args.task,
                page_size=args.page_size,
                content_check=args.content_check,
                content_max_files=args.content_max_files,
                content_max_bytes=args.content_max_bytes,
                deep_check=args.deep_check, frozen_copy=args.frozen_copy,
            )
        elif args.command == "path-check":
            result = run_path_check(args.data_dir, args.output, mapping_file=args.mapping, max_items=args.max_items)
        else:
            parser.error("unknown command")
            return EXIT_TOOL_ERROR
        print(format_result(result))
        return int(result.exit_code)
    except AuditError as error:
        print(redact_text(error.message), file=sys.stderr)
        return int(error.exit_code)
    except KeyboardInterrupt:
        print("检查被中断，未完成", file=sys.stderr)
        return 3
    except SystemExit:
        raise
    except Exception as error:  # never print unchecked sensitive details
        print(f"tool_error: {type(error).__name__}: {redact_text(error)}", file=sys.stderr)
        return EXIT_TOOL_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
