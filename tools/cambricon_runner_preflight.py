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
        # The public data root stays Worker-owned and is not required to carry
        # the set-group caller group: per-task traverse is granted through a
        # named-group POSIX ACL.  When the legacy set-group group-writable mode
        # is used its group must still be the caller/receiver group.
        if actual_mode & 0o002:
            result["reasons"].append(f"WORK_ROOT_MODE_INVALID:{actual_mode:04o}")
        if actual_mode & 0o020:
            if not actual_mode & 0o2000:
                result["reasons"].append(f"WORK_ROOT_MODE_INVALID:{actual_mode:04o}")
            elif info.st_gid != profile["container_gid"]:
                result["reasons"].append(f"WORK_ROOT_GROUP_GID_MISMATCH:{info.st_gid}")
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


_ACL_CAPABLE_FILESYSTEMS = {
    "ext2", "ext3", "ext4", "xfs", "btrfs", "tmpfs", "overlay", "f2fs", "zfs", "jfs", "reiserfs",
}


def _acl_capability_check(profile: dict) -> dict:
    """Read-only check that the configured work root has POSIX ACL support."""
    path = Path(profile["work_root"])
    result = {"kind": "acl_capability", "path": str(path), "ok": False, "reasons": []}
    if os.name != "posix" or not _posix_preflight_enabled():
        result.update(ok=True, status="NOT_APPLICABLE_NON_POSIX")
        return result
    import shutil

    missing = [tool for tool in ("setfacl", "getfacl") if not shutil.which(tool)]
    if missing:
        for tool in missing:
            result["reasons"].append(f"ACL_TOOL_MISSING:{tool}")
        return result
    result["tools"] = {tool: shutil.which(tool) for tool in ("setfacl", "getfacl")}
    resolved = str(path.resolve())
    mount_point, fstype, options = "", "", ""
    try:
        with open("/proc/self/mountinfo", encoding="utf-8") as stream:
            for line in stream:
                left, _, right = line.partition(" - ")
                fields = left.split()
                if len(fields) < 5 or not right:
                    continue
                point = fields[4]
                if resolved == point or resolved.startswith(point.rstrip("/") + "/"):
                    if len(point) >= len(mount_point):
                        mount_point = point
                        parts = right.split()
                        fstype = parts[0] if parts else ""
                        options = fields[5] if len(fields) > 5 else ""
    except OSError as error:
        result["reasons"].append(f"ACL_MOUNTINFO_UNREADABLE:{error}")
        return result
    result.update(mount_point=mount_point, fstype=fstype)
    if not mount_point:
        result["reasons"].append(f"ACL_FILESYSTEM_UNKNOWN:{resolved}")
    elif fstype not in _ACL_CAPABLE_FILESYSTEMS:
        result["reasons"].append(f"ACL_FILESYSTEM_UNSUPPORTED:{fstype}:{mount_point}")
    elif "ro" in options.split(","):
        result["reasons"].append(f"ACL_FILESYSTEM_READ_ONLY:{mount_point}")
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
    # ProtectSystem=strict makes the filesystem read-only for the runner; the
    # configured work root (which owns the .magicmind-runner handoff tree)
    # must be explicitly covered by ReadWritePaths.
    work_root = str(profile["work_root"]).rstrip("/")
    writable = [token.lstrip("-+") for token in (values.get("ReadWritePaths") or "").split()]
    covered = any(entry.rstrip("/") == work_root
                  or work_root.startswith(entry.rstrip("/") + "/") for entry in writable if entry)
    if not covered:
        result["reasons"].append(f"UNIT_READWRITE_PATHS_MISSING_WORK_ROOT:{work_root}")
    result["read_write_paths"] = writable
    result["ok"] = not result["reasons"]
    return result


def _sha256_file(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


_RUNNER_MODULE_FILES = ("cambricon_runner.py", "cambricon_container.py",
                        "cambricon_runtime.py", "cambricon_permissions.py",
                        "cambricon_artifact.py")
EXPECTED_RUNNER_PROTOCOL = "magicmind-runner-v2"


def _installed_runner_protocol(runner_script: str) -> str:
    """Read RUNNER_PROTOCOL from the actual installed module (isolated interpreter)."""
    import subprocess

    root = str(Path(runner_script).resolve().parent.parent)
    code = ("import sys; sys.path.insert(0, sys.argv[1]); "
            "from platform_core.cambricon_container import RUNNER_PROTOCOL; print(RUNNER_PROTOCOL)")
    completed = subprocess.run([sys.executable, "-I", "-c", code, root],
                               capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=10)
    if completed.returncode != 0:
        raise RuntimeError((completed.stderr or completed.stdout or "protocol read failed").strip()[:300])
    lines = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
    if not lines:
        raise RuntimeError("installed runner protocol missing")
    return lines[-1]


def _manifest_digest(files: dict) -> str:
    import hashlib

    return hashlib.sha256(
        json.dumps(files, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def expected_candidate_files_digest(candidate_root: str, entry_script: str = "",
                                    *, trusted_entry_sha256: str = "") -> dict:
    """Generate the expected files digest from a verified candidate copy/manifest.

    The entry script digest must come from a verified candidate copy (not the
    currently installed entry file) or from an independent trusted manifest hash.
    """
    root = Path(candidate_root).resolve()
    result = {"candidate_root": str(root), "files": {}, "reasons": []}
    package = root / "platform_core"
    for name in _RUNNER_MODULE_FILES:
        path = package / name
        if not path.is_file() or path.is_symlink():
            result["reasons"].append(f"CANDIDATE_MODULE_MISSING:{name}")
            continue
        result["files"][f"platform_core/{name}"] = _sha256_file(path)
    trusted = str(trusted_entry_sha256 or "").strip()
    if trusted:
        if len(trusted) != 64 or any(ch not in "0123456789abcdef" for ch in trusted):
            result["reasons"].append("TRUSTED_ENTRY_SHA256_INVALID")
        else:
            result["files"]["entry_script"] = trusted
            result["entry_source"] = "trusted_manifest_sha256"
    else:
        entry = Path(entry_script)
        if not entry.is_absolute():
            entry = (root / entry).resolve() if str(entry_script) else entry
        if not str(entry_script) or not entry.is_file() or entry.is_symlink():
            result["reasons"].append(f"CANDIDATE_ENTRY_SCRIPT_MISSING:{entry}")
        else:
            result["files"]["entry_script"] = _sha256_file(entry)
            result["entry_source"] = "verified_candidate_copy"
    result["files_digest"] = _manifest_digest(result["files"])
    result["ok"] = not result["reasons"]
    return result


def _installation_identity(profile: dict, *, runner_script: str,
                           expected_deployment_sha: str | None,
                           expected_files_digest: str | None) -> dict:
    """Bind installed runner modules, entry script, protocol and candidate SHA."""
    result = {"kind": "installation_identity", "ok": False, "reasons": []}
    script = Path(runner_script).resolve()
    installed_root = script.parent.parent
    files = {}
    for name in _RUNNER_MODULE_FILES:
        candidate = script.parent / name
        if not candidate.is_file() or candidate.is_symlink():
            result["reasons"].append(f"INSTALLED_MODULE_MISSING:{name}")
            continue
        files[f"platform_core/{name}"] = _sha256_file(candidate)
    for label, raw in (("entry_script", profile.get("entry_script")),):
        path = Path(str(raw or ""))
        if not path.is_file() or path.is_symlink():
            result["reasons"].append(f"INSTALLED_{label.upper()}_MISSING:{path}")
        else:
            files[label] = _sha256_file(path)
    try:
        installed_protocol = _installed_runner_protocol(runner_script)
    except Exception as error:  # noqa: BLE001
        result["reasons"].append(f"INSTALLED_PROTOCOL_UNREADABLE:{type(error).__name__}")
    else:
        result["runner_protocol"] = installed_protocol
        result["expected_runner_protocol"] = EXPECTED_RUNNER_PROTOCOL
        if installed_protocol != EXPECTED_RUNNER_PROTOCOL:
            result["reasons"].append(
                f"INSTALLED_RUNNER_PROTOCOL_INCOMPATIBLE:{installed_protocol}:"
                f"expected={EXPECTED_RUNNER_PROTOCOL}")
    manifest = _manifest_digest(files)
    result.update(files=files, files_digest=manifest,
                  expected_files_digest=expected_files_digest or "",
                  installed_root=str(installed_root))
    if expected_files_digest and manifest != expected_files_digest:
        result["reasons"].append(f"INSTALLED_FILES_DIGEST_MISMATCH:{manifest}")
    if expected_deployment_sha:
        if not expected_files_digest:
            # A SHA marker alone never proves which files are installed.
            result["reasons"].append("INSTALLED_FILES_DIGEST_MISSING_FOR_DEPLOYMENT_SHA")
        marker = installed_root / "DEPLOYMENT_CANDIDATE_SHA"
        try:
            installed_sha = marker.read_text(encoding="utf-8").strip()
        except OSError as error:
            result["reasons"].append(f"INSTALLED_DEPLOYMENT_SHA_MISSING:{marker}:{type(error).__name__}")
        else:
            result["installed_deployment_sha"] = installed_sha
            if installed_sha != expected_deployment_sha.strip():
                result["reasons"].append(
                    f"INSTALLED_DEPLOYMENT_SHA_MISMATCH:{installed_sha}:expected={expected_deployment_sha.strip()}")
        result["expected_deployment_sha"] = expected_deployment_sha.strip()
    else:
        result["deployment_binding"] = "UNPROVIDED"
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
              skip_image_inspect: bool = False,
              expected_deployment_sha: str | None = None,
              expected_files_digest: str | None = None) -> dict:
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
            checks.append(_acl_capability_check(profile))
        else:
            checks.append({"kind": "posix_authorization_chains", "ok": True,
                           "status": "NOT_APPLICABLE_WINDOWS", "reasons": []})
            checks.append(_socket_check(profile["docker_socket"], kind="docker_socket",
                                        expected_uid=0, expected_gid=profile["docker_socket_gid"],
                                        expected_mode=0o660))
        checks.append(_fixed_image_check(profile, skip=skip_image_inspect))
        checks.append(_installation_identity(
            profile, runner_script=runner_script,
            expected_deployment_sha=expected_deployment_sha,
            expected_files_digest=expected_files_digest))
        for module in ("platform_core.cambricon_runner", "platform_core.cambricon_container",
                       "platform_core.cambricon_runtime", "platform_core.cambricon_permissions"):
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
    parser.add_argument("--profile", default="")
    parser.add_argument("--print-expected-digest", action="store_true",
                        help="Print the expected files digest generated from a verified release candidate.")
    parser.add_argument("--candidate-root", default="")
    parser.add_argument("--candidate-entry", default="",
                        help="Entry script inside the verified release candidate copy (not the installed path).")
    parser.add_argument("--trusted-entry-sha256", default="",
                        help="Entry script sha256 from an independent trusted manifest.")
    parser.add_argument("--entry-script", default="", help="Alias for --candidate-entry.")
    parser.add_argument("--runner-script",
                        default=str(Path(__file__).resolve().parent.parent / "platform_core" / "cambricon_runner.py"))
    parser.add_argument("--runner-python", default=sys.executable)
    parser.add_argument("--expected-owner-uid", type=int, default=0)
    parser.add_argument("--runner-user", default="magicmind-runner")
    parser.add_argument("--worker-user", default="vipuser")
    parser.add_argument("--unit-file", default=None)
    parser.add_argument("--skip-image-inspect", action="store_true")
    parser.add_argument("--expected-deployment-sha", default=None)
    parser.add_argument("--expected-files-digest", default=None)
    args = parser.parse_args(argv)
    if args.print_expected_digest:
        candidate_entry = args.candidate_entry or args.entry_script
        if not args.candidate_root or not (candidate_entry or args.trusted_entry_sha256):
            parser.error("--print-expected-digest requires --candidate-root and "
                         "--candidate-entry (verified candidate copy) or --trusted-entry-sha256")
        digest = expected_candidate_files_digest(
            args.candidate_root, candidate_entry,
            trusted_entry_sha256=args.trusted_entry_sha256)
        print(json.dumps(digest, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if digest["ok"] else 1
    if not args.profile:
        parser.error("--profile is required")
    report = preflight(args.profile, runner_script=args.runner_script,
                       runner_python=args.runner_python, expected_uid=args.expected_owner_uid,
                       runner_user=args.runner_user, worker_user=args.worker_user,
                       unit_file=args.unit_file, skip_image_inspect=args.skip_image_inspect,
                       expected_deployment_sha=args.expected_deployment_sha,
                       expected_files_digest=args.expected_files_digest)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
