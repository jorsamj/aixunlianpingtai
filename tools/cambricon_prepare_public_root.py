#!/usr/bin/env python3
"""Administrator one-time preparation of the MagicMind public data root.

Default mode is a read-only audit.  ``--apply`` adds only the minimal
named-group traverse ACL (``--x``) for the registered ``runner_socket_gid`` on
the public root itself; it never widens owner/group/mode, never grants read or
write on the root and never touches task subdirectories.  Missing ACL support
or a mask that would change another named entry fails closed.
"""
from __future__ import annotations

import argparse
import json
import os
import stat
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _audit(profile: dict, target: Path) -> dict:
    from platform_core.cambricon_permissions import _acl_tools, _read_acl, effective_bits

    gid = int(profile["runner_socket_gid"])
    uid = int(str(profile["container_user"]).split(":", 1)[0])
    result = {"schema": "magicmind-public-root-plan-v1", "target": str(target),
              "runner_uid": uid, "runner_socket_gid": gid, "apply_requested": False,
              "writes_performed": False}
    if not target.is_absolute() or ".." in target.parts:
        result.update(ok=False, action="rejected", reason="公共根必须是绝对路径且不能包含 ..")
        return result
    try:
        info = target.lstat()
    except OSError as error:
        result.update(ok=False, action="rejected", reason=f"公共根不可读：{error}")
        return result
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        result.update(ok=False, action="rejected", reason="公共根必须是普通目录，不能是符号链接")
        return result
    _setfacl, getfacl = _acl_tools()
    entries = _read_acl(target, getfacl=getfacl)
    bits = effective_bits(entries, uid=uid, gid=gid,
                          owner_uid=info.st_uid, owner_gid=info.st_gid)
    result.update(
        ok=True, action="audit", owner_uid=info.st_uid, owner_gid=info.st_gid,
        mode=f"{stat.S_IMODE(info.st_mode):04o}", current_acl_entries=sorted(entries),
        runner_effective_bits=("r" if bits & 4 else "-") + ("w" if bits & 2 else "-")
        + ("x" if bits & 1 else "-"),
        traverse_present=bool(bits & 1),
        planned_change=(None if bits & 1 else f"setfacl -m group:{gid}:--x {target}"),
    )
    return result


def apply(profile: dict, target: Path) -> dict:
    from platform_core.cambricon_permissions import grant_named_group

    result = _audit(profile, target)
    result.update(apply_requested=True)
    if not result.get("ok"):
        return result
    if result.get("traverse_present"):
        result.update(action="unchanged", reason="公共根已允许 Runner 最小穿越，不重复写入")
        return result
    grant = grant_named_group(target, int(profile["runner_socket_gid"]), 1,
                              role="public_root_traverse")
    after = _audit(profile, target)
    if not after.get("traverse_present") or not after.get("ok"):
        result.update(ok=False, action="rejected", reason="应用后回读未证明 Runner 可穿越公共根")
        return result
    result.update(action="applied", writes_performed=bool(grant.get("changed")),
                  grant=grant, after=after)
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--target", default="")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    try:
        from platform_core.cambricon_container import CambriconContainerError, load_profile

        if os.name != "posix":
            raise RuntimeError("该工具只能在真实 Linux 主机执行")
        profile = load_profile(args.profile)
        target = Path(args.target) if args.target else Path(profile["work_root"])
        result = apply(profile, target) if args.apply else _audit(profile, target)
    except (CambriconContainerError, ValueError, RuntimeError) as error:
        print(json.dumps({"schema": "magicmind-public-root-plan-v1", "ok": False,
                          "action": "rejected", "writes_performed": False,
                          "reason": f"{type(error).__name__}: {error}"}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
