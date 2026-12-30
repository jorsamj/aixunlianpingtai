"""Read-only administrator preflight for the MagicMind runner.

Only reads configuration/path metadata and imports the already-installed
Python modules.  It never starts Docker, a container, a systemd unit or writes
to the profile, repository, socket or data directory.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import stat
import sys
from pathlib import Path


def _unsafe_mode(path: Path) -> bool:
    try:
        mode = path.lstat().st_mode
    except OSError:
        return True
    return bool(mode & 0o022)


def _admin_path_check(path_value: str, *, expected_uid: int, kind: str,
                     executable: bool = False, socket_required: bool = False) -> dict:
    path = Path(path_value)
    result = {"path": str(path), "kind": kind, "ok": False, "reasons": []}
    if not path.is_absolute():
        result["reasons"].append("NON_ABSOLUTE_PATH")
        return result
    try:
        info = path.lstat()
    except OSError as error:
        result["reasons"].append(f"UNREADABLE:{error}")
        return result
    if stat.S_ISLNK(info.st_mode):
        result["reasons"].append("SYMLINK_FORBIDDEN")
        return result
    if stat.S_ISDIR(info.st_mode):
        actual_kind = "directory"
    elif stat.S_ISREG(info.st_mode):
        actual_kind = "file"
    elif stat.S_ISSOCK(info.st_mode):
        actual_kind = "socket"
    else:
        actual_kind = "other"
    if socket_required:
        if os.name == "posix" and actual_kind != "socket":
            result["reasons"].append("NOT_UNIX_SOCKET")
    elif kind in {"file", "data"}:
        if actual_kind != "file":
            result["reasons"].append("NOT_REGULAR_FILE")
    elif kind == "directory" and actual_kind != "directory":
        result["reasons"].append("NOT_DIRECTORY")
    if executable and os.name == "posix" and not os.access(path, os.X_OK):
        result["reasons"].append("NOT_EXECUTABLE")
    if os.name == "posix":
        if info.st_uid != expected_uid:
            result["reasons"].append(f"OWNER_UID_NOT_ADMIN:{info.st_uid}")
        if info.st_mode & 0o022:
            result["reasons"].append("GROUP_OR_WORLD_WRITABLE")
        # A privileged process must not execute a file below a group/world
        # writable or non-admin ancestor (e.g. a vipuser writable checkout).
        current = path.parent
        while current != current.parent:
            try:
                parent = current.lstat()
            except OSError as error:
                result["reasons"].append(f"PARENT_UNREADABLE:{error}")
                break
            if stat.S_ISLNK(parent.st_mode):
                result["reasons"].append("PARENT_SYMLINK_FORBIDDEN")
                break
            if parent.st_mode & 0o022:
                result["reasons"].append(f"PARENT_WRITABLE_BY_GROUP_OR_OTHER:{current}")
                break
            if parent.st_uid != expected_uid:
                result["reasons"].append(f"PARENT_OWNER_UID_NOT_ADMIN:{current}:{parent.st_uid}")
                break
            current = current.parent
    else:
        result["posix_owner_check"] = "NOT_APPLICABLE"
    result["ok"] = not result["reasons"]
    return result


def preflight(profile_path: str, *, runner_script: str, runner_python: str,
              expected_uid: int = 0) -> dict:
    checks = []
    profile_file = Path(profile_path)
    checks.append(_admin_path_check(str(profile_file), expected_uid=expected_uid, kind="file"))
    checks.append(_admin_path_check(runner_script, expected_uid=expected_uid, kind="file"))
    checks.append(_admin_path_check(runner_python, expected_uid=expected_uid, kind="file",
                                    executable=True))
    try:
        sys.path.insert(0, str(Path(runner_script).resolve().parent.parent))
        from platform_core.cambricon_container import load_profile
        profile = load_profile(str(profile_file))
        checks.append({"kind": "profile_validation", "ok": True, "reasons": [],
                       "profile_id": profile["id"], "docker_binary": profile["docker_binary"],
                       "docker_socket": profile["docker_socket"]})
        checks.append(_admin_path_check(profile["entry_script"], expected_uid=expected_uid,
                                        kind="file"))
        checks.append(_admin_path_check(profile["docker_binary"], expected_uid=expected_uid,
                                        kind="file", executable=True))
        checks.append(_admin_path_check(profile["docker_socket"], expected_uid=expected_uid,
                                        kind="socket", socket_required=True))
        checks.append(_admin_path_check(profile["work_root"], expected_uid=expected_uid,
                                        kind="directory"))
        for module in ("platform_core.cambricon_runner", "platform_core.cambricon_container",
                       "platform_core.cambricon_runtime"):
            checks.append({"kind": "module", "module": module,
                           "ok": importlib.util.find_spec(module) is not None,
                           "reasons": [] if importlib.util.find_spec(module) is not None
                           else ["MODULE_MISSING"]})
    except Exception as error:  # noqa: BLE001 - preflight reports findings as JSON
        checks.append({"kind": "profile_validation", "ok": False,
                       "reasons": [f"{type(error).__name__}: {error}"]})
    return {"ok": all(item.get("ok") is True for item in checks),
            "read_only": True, "profile": str(profile_file), "checks": checks}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Read-only MagicMind runner preflight")
    parser.add_argument("--profile", required=True)
    parser.add_argument("--runner-script",
                        default=str(Path(__file__).resolve().parent.parent / "platform_core" / "cambricon_runner.py"))
    parser.add_argument("--runner-python", default=sys.executable)
    parser.add_argument("--expected-owner-uid", type=int, default=0)
    args = parser.parse_args(argv)
    report = preflight(args.profile, runner_script=args.runner_script,
                       runner_python=args.runner_python, expected_uid=args.expected_owner_uid)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
