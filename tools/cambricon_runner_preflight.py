"""Read-only administrator preflight for the MagicMind runner.

Only reads configuration/path metadata and runs read-only Docker image inspect
against the administrator-configured Unix Socket.  It never starts a
container, a systemd unit, or writes to the profile, repository, socket or data
directory.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import stat
import sys
from pathlib import Path
from types import SimpleNamespace


def _posix_preflight_enabled() -> bool:
    return os.name == "posix"


def _lookup_user(name: str):
    import pwd

    return pwd.getpwnam(name)


def _lookup_group_by_gid(gid: int):
    import grp

    return grp.getgrgid(gid)


def _lookup_group_by_name(name: str):
    import grp

    return grp.getgrnam(name)


def _user_group_gids(name: str) -> set[int]:
    import grp

    entry = _lookup_user(name)
    gids = {int(entry.pw_gid)}
    for group in grp.getgrall():
        if name in group.gr_mem:
            gids.add(int(group.gr_gid))
    return gids


def _stat_identity(path: Path):
    return path.lstat()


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
        if _posix_preflight_enabled() and actual_kind != "socket":
            result["reasons"].append("NOT_UNIX_SOCKET")
    elif kind in {"file", "data"}:
        if actual_kind != "file":
            result["reasons"].append("NOT_REGULAR_FILE")
    elif kind == "directory" and actual_kind != "directory":
        result["reasons"].append("NOT_DIRECTORY")
    if executable and _posix_preflight_enabled() and not os.access(path, os.X_OK):
        result["reasons"].append("NOT_EXECUTABLE")
    if _posix_preflight_enabled():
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


def _socket_check(path_value: str, *, kind: str, expected_uid: int, expected_gid: int,
                  expected_mode: int, allow_absent: bool = False) -> dict:
    path = Path(path_value)
    result = {"kind": kind, "path": str(path), "ok": False, "reasons": [],
              "expected": {"uid": expected_uid, "gid": expected_gid, "mode": f"{expected_mode:04o}"}}
    if not path.is_absolute():
        result["reasons"].append(f"{kind.upper()}_NOT_ABSOLUTE")
        return result
    try:
        info = _stat_identity(path)
    except OSError as error:
        reason = "RUNNER_SOCKET_ABSENT_BEFORE_START" if allow_absent else f"{kind.upper()}_MISSING"
        result["reasons"].append(f"{reason}:{error}")
        result["present"] = False
        if allow_absent:
            # The service creates its socket on start; parent validation below is
            # the contract that must already hold.
            result["status"] = "ABSENT_BEFORE_START"
            result["reasons"] = []
            result["ok"] = True
        return result
    result["present"] = True
    if stat.S_ISLNK(info.st_mode):
        result["reasons"].append(f"{kind.upper()}_SYMLINK_FORBIDDEN")
        return result
    if _posix_preflight_enabled() and not stat.S_ISSOCK(info.st_mode):
        result["reasons"].append(f"{kind.upper()}_NOT_UNIX_SOCKET")
    if _posix_preflight_enabled():
        if info.st_uid != expected_uid:
            result["reasons"].append(f"{kind.upper()}_OWNER_UID_MISMATCH:{info.st_uid}")
        if info.st_gid != expected_gid:
            result["reasons"].append(f"{kind.upper()}_GROUP_GID_MISMATCH:{info.st_gid}")
        actual_mode = stat.S_IMODE(info.st_mode)
        result["actual"] = {"uid": info.st_uid, "gid": info.st_gid, "mode": f"{actual_mode:04o}"}
        if actual_mode != expected_mode:
            result["reasons"].append(f"{kind.upper()}_MODE_INVALID:{actual_mode:04o}")
    else:
        result["posix_owner_check"] = "NOT_APPLICABLE"
    result["ok"] = not result["reasons"]
    return result


def _runner_socket_parent_check(profile: dict) -> dict:
    parent = Path(profile["runner_socket"]).parent
    result = {"kind": "runner_socket_parent", "path": str(parent), "ok": False, "reasons": []}
    try:
        info = _stat_identity(parent)
    except OSError as error:
        result["reasons"].append(f"RUNNER_SOCKET_PARENT_MISSING:{error}")
        return result
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        result["reasons"].append("RUNNER_SOCKET_PARENT_NOT_DIRECTORY")
        return result
    expected_uid = profile["container_uid"]
    expected_gid = profile["runner_socket_gid"]
    if _posix_preflight_enabled():
        actual_mode = stat.S_IMODE(info.st_mode)
        result["actual"] = {"uid": info.st_uid, "gid": info.st_gid, "mode": f"{actual_mode:04o}"}
        if info.st_uid != expected_uid:
            result["reasons"].append(f"RUNNER_SOCKET_PARENT_OWNER_UID_MISMATCH:{info.st_uid}")
        if info.st_gid != expected_gid:
            result["reasons"].append(f"RUNNER_SOCKET_PARENT_GROUP_GID_MISMATCH:{info.st_gid}")
        # Only the runner owner may write; the caller/receiver group needs
        # traverse access to connect.  This matches RuntimeDirectoryMode=0750.
        if actual_mode != 0o750:
            result["reasons"].append(f"RUNNER_SOCKET_PARENT_MODE_INVALID:{actual_mode:04o}")
    else:
        result["posix_owner_check"] = "NOT_APPLICABLE"
    result["ok"] = not result["reasons"]
    return result


def _work_root_check(profile: dict, *, worker_uid: int | None) -> dict:
    path = Path(profile["work_root"])
    result = {"kind": "work_root", "path": str(path), "ok": False, "reasons": []}
    try:
        info = _stat_identity(path)
    except OSError as error:
        result["reasons"].append(f"WORK_ROOT_MISSING:{error}")
        return result
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        result["reasons"].append("WORK_ROOT_NOT_DIRECTORY")
        return result
    if _posix_preflight_enabled():
        actual_mode = stat.S_IMODE(info.st_mode)
        result["actual"] = {"uid": info.st_uid, "gid": info.st_gid, "mode": f"{actual_mode:04o}"}
        if worker_uid is not None and info.st_uid != worker_uid:
            result["reasons"].append(f"WORK_ROOT_OWNER_UID_MISMATCH:{info.st_uid}")
        if info.st_gid != profile["container_gid"]:
            result["reasons"].append(f"WORK_ROOT_GROUP_GID_MISMATCH:{info.st_gid}")
        # Set-group and group-writable so Worker-created handoff roots inherit
        # the shared caller/receiver group; never world-writable.
        if actual_mode != 0o2770:
            result["reasons"].append(f"WORK_ROOT_MODE_INVALID:{actual_mode:04o}")
        try:
            import shutil
            required = int(profile["limits"]["disk_mb"]) * 1024 * 1024
            free = int(shutil.disk_usage(path).free)
            result["disk_required_bytes"] = required
            result["disk_free_bytes"] = free
            if free < required:
                result["reasons"].append(
                    f"WORK_ROOT_DISK_INSUFFICIENT:free={free},required={required}")
        except OSError as error:
            result["reasons"].append(f"WORK_ROOT_DISK_UNREADABLE:{error}")
    else:
        result["posix_owner_check"] = "NOT_APPLICABLE"
    result["ok"] = not result["reasons"]
    return result


def _parse_unit(path: Path) -> tuple[dict, list[str]]:
    values, reasons = {}, []
    try:
        info = path.lstat()
    except OSError as error:
        return {}, [f"UNIT_FILE_MISSING:{error}"]
    if stat.S_ISLNK(info.st_mode):
        return {}, ["UNIT_PATH_SYMLINK_FORBIDDEN"]
    if not stat.S_ISREG(info.st_mode):
        return {}, ["UNIT_NOT_REGULAR_FILE"]
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        return {}, [f"UNIT_UNREADABLE:{error}"]
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(("#", ";", "[")) or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values.setdefault(key.strip(), value.strip())
    return values, reasons


def _unit_check(path_value: str | None, profile: dict, *, runner_user: str,
                worker_uid: int | None) -> dict:
    result = {"kind": "systemd_unit", "path": str(path_value or ""), "ok": False, "reasons": []}
    if not path_value:
        result["reasons"].append("SYSTEMD_UNIT_NOT_PROVIDED")
        return result
    values, reasons = _parse_unit(Path(path_value))
    result["reasons"].extend(reasons)
    if reasons:
        return result
    if values.get("User") != runner_user:
        result["reasons"].append(f"UNIT_USER_MISMATCH:{values.get('User') or ''}")
    group_name = values.get("Group") or ""
    docker_name = values.get("SupplementaryGroups") or ""
    if _posix_preflight_enabled():
        try:
            group = _lookup_group_by_name(group_name)
            if int(group.gr_gid) != profile["runner_socket_gid"]:
                result["reasons"].append(f"UNIT_GROUP_GID_MISMATCH:{group.gr_gid}")
        except Exception as error:  # noqa: BLE001 - concrete missing group error
            result["reasons"].append(f"UNIT_GROUP_MISSING:{group_name}:{type(error).__name__}")
        docker_gids = set()
        for token in docker_name.replace(",", " ").split():
            try:
                docker_gids.add(int(_lookup_group_by_name(token).gr_gid))
            except Exception as error:  # noqa: BLE001
                result["reasons"].append(f"UNIT_SUPPLEMENTARY_GROUP_MISSING:{token}:{type(error).__name__}")
        if profile["docker_socket_gid"] not in docker_gids:
            result["reasons"].append("UNIT_SUPPLEMENTARY_MISSING_DOCKER_GROUP")
        if profile["runner_socket_gid"] in docker_gids:
            result["reasons"].append("UNIT_SUPPLEMENTARY_MIXES_CALLER_GROUP_INTO_DOCKER")
    if values.get("RuntimeDirectory") != "magicmind-runner":
        result["reasons"].append("UNIT_RUNTIME_DIRECTORY_MISMATCH")
    if values.get("RuntimeDirectoryMode") != "0750":
        result["reasons"].append("UNIT_RUNTIME_DIR_MODE_INVALID")
    exec_start = values.get("ExecStart") or ""
    allowed = []
    tokens = exec_start.split()
    for index, token in enumerate(tokens):
        if token == "--allowed-uid" and index + 1 < len(tokens):
            try:
                allowed.append(int(tokens[index + 1]))
            except ValueError:
                pass
        elif token.startswith("--allowed-uid="):
            try:
                allowed.append(int(token.split("=", 1)[1]))
            except ValueError:
                pass
    if not allowed:
        result["reasons"].append("UNIT_ALLOWED_UID_MISSING")
    elif worker_uid is not None and worker_uid not in allowed:
        result["reasons"].append(f"WORKER_UID_NOT_ALLOWED_BY_UNIT:{worker_uid}")
    result["ok"] = not result["reasons"]
    return result


def _posix_authorization_checks(profile: dict, *, runner_user: str, worker_user: str,
                                unit_file: str | None) -> list[dict]:
    checks = []
    runner = worker = None
    try:
        runner = _lookup_user(runner_user)
    except Exception as error:  # noqa: BLE001
        checks.append({"kind": "runner_account", "ok": False,
                       "reasons": [f"RUNNER_ACCOUNT_MISSING:{runner_user}:{type(error).__name__}"]})
    else:
        reasons = []
        if int(runner.pw_uid) != profile["container_uid"]:
            reasons.append(f"RUNNER_UID_MISMATCH:{runner.pw_uid}")
        checks.append({"kind": "runner_account", "user": runner_user, "uid": int(runner.pw_uid),
                       "ok": not reasons, "reasons": reasons})
    try:
        worker = _lookup_user(worker_user)
    except Exception as error:  # noqa: BLE001
        checks.append({"kind": "worker_account", "ok": False,
                       "reasons": [f"WORKER_ACCOUNT_MISSING:{worker_user}:{type(error).__name__}"]})
    else:
        checks.append({"kind": "worker_account", "user": worker_user, "uid": int(worker.pw_uid),
                       "ok": True, "reasons": []})
    for name, gid in (("runner_socket_group", profile["runner_socket_gid"]),
                      ("docker_socket_group", profile["docker_socket_gid"])):
        try:
            entry = _lookup_group_by_gid(gid)
            checks.append({"kind": name, "gid": gid, "name": entry.gr_name,
                           "ok": True, "reasons": []})
        except Exception as error:  # noqa: BLE001
            checks.append({"kind": name, "gid": gid, "ok": False,
                           "reasons": [f"{name.upper()}_MISSING:{gid}:{type(error).__name__}"]})
    if worker is not None:
        worker_gids = _user_group_gids(worker_user)
        reasons = []
        if profile["runner_socket_gid"] not in worker_gids:
            reasons.append(f"WORKER_NOT_IN_RUNNER_SOCKET_GROUP:{profile['runner_socket_gid']}")
        if profile["docker_socket_gid"] in worker_gids:
            reasons.append(f"WORKER_IN_DOCKER_GROUP_FORBIDDEN:{profile['docker_socket_gid']}")
        checks.append({"kind": "worker_authorization_groups", "user": worker_user,
                       "gids": sorted(worker_gids), "ok": not reasons, "reasons": reasons})
    if runner is not None:
        runner_gids = _user_group_gids(runner_user)
        reasons = []
        if profile["docker_socket_gid"] not in runner_gids:
            reasons.append(f"RUNNER_NOT_IN_DOCKER_GROUP:{profile['docker_socket_gid']}")
        checks.append({"kind": "runner_authorization_groups", "user": runner_user,
                       "gids": sorted(runner_gids), "ok": not reasons, "reasons": reasons})
    checks.append(_unit_check(unit_file, profile, runner_user=runner_user,
                              worker_uid=int(worker.pw_uid) if worker is not None else None))
    checks.append(_runner_socket_parent_check(profile))
    checks.append(_socket_check(profile["runner_socket"], kind="runner_socket",
                                expected_uid=profile["container_uid"],
                                expected_gid=profile["runner_socket_gid"],
                                expected_mode=0o660, allow_absent=True))
    checks.append(_socket_check(profile["docker_socket"], kind="docker_socket",
                                expected_uid=0, expected_gid=profile["docker_socket_gid"],
                                expected_mode=0o660))
    checks.append(_work_root_check(profile, worker_uid=int(worker.pw_uid) if worker is not None else None))
    return checks


def _fixed_image_check(profile: dict, *, skip: bool) -> dict:
    result = {"kind": "fixed_image_identity", "image_digest": profile["image_digest"],
              "image": profile["image"], "ok": False, "reasons": []}
    if skip:
        result["reasons"].append("IMAGE_IDENTITY_NOT_VERIFIED:--skip-image-inspect")
        return result
    try:
        from platform_core.cambricon_runner import resolve_image

        resolved = resolve_image(profile)
        result.update(ok=True, reasons=[], image_id=resolved.image_id,
                      execution_reference=resolved.execution_reference,
                      repo_digests=list(resolved.repo_digests),
                      repo_tags=list(resolved.repo_tags))
    except Exception as error:  # noqa: BLE001 - report exact identity failure
        result["reasons"].append(
            f"{getattr(error, 'reason_code', 'MAGICMIND_IMAGE_IDENTITY_MISMATCH')}:{type(error).__name__}:{error}"
        )
    return result


def preflight(profile_path: str, *, runner_script: str, runner_python: str,
              expected_uid: int = 0, runner_user: str = "magicmind-runner",
              worker_user: str = "vipuser", unit_file: str | None = None,
              skip_image_inspect: bool = False) -> dict:
    checks = []
    profile_file = Path(profile_path)
    checks.append(_admin_path_check(str(profile_file), expected_uid=expected_uid, kind="file"))
    checks.append(_admin_path_check(runner_script, expected_uid=expected_uid, kind="file"))
    checks.append(_admin_path_check(runner_python, expected_uid=expected_uid, kind="file",
                                    executable=True))
    try:
        sys.path.insert(0, str(Path(runner_script).resolve().parent.parent))
        from platform_core.cambricon_container import load_profile
        profile = dict(load_profile(str(profile_file)))
        container_uid, container_gid = (int(part) for part in profile["container_user"].split(":", 1))
        profile["container_uid"], profile["container_gid"] = container_uid, container_gid
        checks.append({"kind": "profile_validation", "ok": True, "reasons": [],
                       "profile_id": profile["id"], "docker_binary": profile["docker_binary"],
                       "docker_socket": profile["docker_socket"],
                       "container_uid": container_uid, "container_gid": container_gid,
                       "runner_socket_gid": profile["runner_socket_gid"],
                       "docker_socket_gid": profile["docker_socket_gid"]})
        checks.append(_admin_path_check(profile["entry_script"], expected_uid=expected_uid,
                                        kind="file"))
        checks.append(_admin_path_check(profile["docker_binary"], expected_uid=expected_uid,
                                        kind="file", executable=True))
        if _posix_preflight_enabled():
            checks.extend(_posix_authorization_checks(profile, runner_user=runner_user,
                                                      worker_user=worker_user,
                                                      unit_file=unit_file))
        else:
            checks.append({"kind": "posix_authorization_chains", "ok": True,
                           "status": "NOT_APPLICABLE_WINDOWS", "reasons": []})
            checks.append(_socket_check(profile["docker_socket"], kind="docker_socket",
                                        expected_uid=0, expected_gid=profile["docker_socket_gid"],
                                        expected_mode=0o660))
        checks.append(_fixed_image_check(profile, skip=skip_image_inspect))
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
    parser.add_argument("--runner-user", default="magicmind-runner")
    parser.add_argument("--worker-user", default="vipuser")
    parser.add_argument("--unit-file", default=None)
    parser.add_argument("--skip-image-inspect", action="store_true")
    args = parser.parse_args(argv)
    report = preflight(args.profile, runner_script=args.runner_script,
                       runner_python=args.runner_python, expected_uid=args.expected_owner_uid,
                       runner_user=args.runner_user, worker_user=args.worker_user,
                       unit_file=args.unit_file, skip_image_inspect=args.skip_image_inspect)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
