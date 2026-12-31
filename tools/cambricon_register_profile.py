#!/usr/bin/env python3
"""Bounded administrator registration/check tool for the MagicMind profile.

Default mode is read-only and prints a plan. ``--apply`` may create a missing
target profile, but never overwrites a conflicting existing configuration.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from platform_core.cambricon_container import CambriconContainerError, canonical_json, validate_profile


def _sha256(value: dict) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _installation_binding(deployment_sha: str | None) -> dict:
    files = {}
    for name in ("cambricon_runner.py", "cambricon_container.py", "cambricon_runtime.py",
                 "cambricon_permissions.py"):
        path = ROOT / "platform_core" / name
        files[f"platform_core/{name}"] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifests = hashlib.sha256(
        json.dumps(files, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    from platform_core.cambricon_container import RUNNER_PROTOCOL
    return {
        "runner_protocol": RUNNER_PROTOCOL,
        "runner_files": files,
        "runner_files_digest": manifests,
        "deployment_candidate_sha": str(deployment_sha or "").strip(),
        "deployment_binding": "BOUND" if str(deployment_sha or "").strip() else "UNPROVIDED",
    }


def plan_registration(source_profile: Path, target_profile: Path,
                      *, deployment_sha: str | None = None) -> dict:
    raw = json.loads(Path(source_profile).read_text(encoding="utf-8"))
    normalized = validate_profile(raw)
    source_digest = _sha256(normalized)
    target = Path(target_profile)
    result = {
        "schema": "magicmind-profile-registration-plan-v1",
        "source": str(Path(source_profile).resolve()),
        "target": str(target.absolute()),
        "profile_id": normalized["id"],
        "profile_sha256": source_digest,
        "apply_requested": False,
        "writes_performed": False,
        "requires_reprobe_after_change": False,
        **_installation_binding(deployment_sha),
    }
    if not target.is_absolute() or ".." in target.parts:
        raise ValueError("target profile 必须是绝对路径且不能包含 ..")
    if target.exists() or target.is_symlink():
        if target.is_symlink() or not target.is_file() or target.stat().st_size > 65_536:
            result.update(action="conflict", reason="目标 profile 不是普通文件、过大或为符号链接",
                          exit_code=2)
            return result
        try:
            existing = validate_profile(json.loads(target.read_text(encoding="utf-8")))
        except (OSError, ValueError, json.JSONDecodeError, CambriconContainerError) as error:
            result.update(action="conflict", reason=f"现有 profile 无法解析或无效：{error}", exit_code=2)
            return result
        if canonical_json(existing) == canonical_json(normalized):
            result.update(action="unchanged", reason="目标 profile 已登记且内容一致，不重复写入",
                          exit_code=0)
            return result
        result.update(action="conflict", reason="目标 profile 已存在且与登记内容冲突，拒绝覆盖",
                      existing_profile_sha256=_sha256(existing), exit_code=2)
        return result
    result.update(action="create", reason="目标不存在，将在显式 --apply 时创建", exit_code=0)
    return result


def apply_registration(plan: dict) -> dict:
    result = {**plan, "apply_requested": True}
    if plan["action"] == "unchanged":
        return result
    if plan["action"] != "create":
        result["exit_code"] = 2
        return result
    target = Path(plan["target"])
    target.parent.mkdir(parents=True, exist_ok=True)
    source = Path(plan["source"])
    raw = validate_profile(json.loads(source.read_text(encoding="utf-8")))
    temporary = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(canonical_json(raw) + "\n", encoding="utf-8")
        if os.name == "posix":
            os.chmod(temporary, 0o600)
        # Exclusive create prevents overwriting a concurrent/conflicting file.
        os.link(temporary, target) if hasattr(os, "link") else os.rename(temporary, target)
        if hasattr(os, "link"):
            temporary.unlink(missing_ok=True)
    except FileExistsError:
        result.update(action="conflict", reason="目标 profile 在登记期间被创建，拒绝覆盖",
                      exit_code=2, writes_performed=False)
        return result
    finally:
        temporary.unlink(missing_ok=True)
    result.update(action="created", writes_performed=True, exit_code=0,
                  requires_reprobe_after_change=True,
                  reason="已创建管理员 profile；请运行只读预检并重新检测转换资源")
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-profile", required=True)
    parser.add_argument("--target-profile", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--deployment-sha", default=None)
    args = parser.parse_args(argv)
    try:
        plan = plan_registration(Path(args.source_profile), Path(args.target_profile),
                                 deployment_sha=args.deployment_sha)
        result = apply_registration(plan) if args.apply else plan
    except Exception as error:  # noqa: BLE001 - CLI reports bounded refusal
        print(json.dumps({"schema": "magicmind-profile-registration-plan-v1",
                          "action": "rejected", "exit_code": 1,
                          "reason": f"{type(error).__name__}: {error}",
                          "writes_performed": False}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return int(result.get("exit_code", 0))


if __name__ == "__main__":
    raise SystemExit(main())
