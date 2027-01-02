"""Minimal POSIX permission preparation for the controlled MagicMind runner.

Only the trusted Worker side of a cambricon conversion task under a registered
container profile uses this module.  It never widens owner/group/mode of
business files and never grants world access.  Named-group POSIX ACL entries
are used for:

* administrator-managed public root traverse (checked here, changed only by
  ``tools/cambricon_prepare_public_root.py``);
* shared project ancestors and task-runtime ancestors (traverse only);
* the current job/attempt files (``job.json``, attempt anchor read only, the
  request input ONNX read only, and the Worker-owned ``.magicmind-runner``
  handoff root).

Every mutation is fail-closed, idempotent and read back through ``getfacl``.
Missing ACL tools or unsupported filesystems raise a concrete Chinese error
instead of falling back to wider permissions.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

from .cambricon_container import (
    EXECUTION_AUTHORIZATION_SCHEMA,
    TASK_ARTIFACTS_RELATIVE,
    CambriconContainerError,
    load_profile,
)

_TERMINAL_JOB_STATUSES = frozenset({
    "done", "failed", "stopped", "cancelled", "blocked_by_hardware", "blocked_by_environment",
    "candidate_ready",
})


def _is_posix() -> bool:
    return os.name == "posix"


def _permission_error(message, *, reason_code="MAGICMIND_PERMISSION_PREPARATION_FAILED", solution=""):
    return CambriconContainerError(message, reason_code=reason_code, solution=solution)


def container_profile_configured() -> dict | None:
    """Return the validated registered profile, or None when no profile is registered."""
    from .cambricon_runtime import CONTAINER_PROFILE_ENV

    if not str(os.environ.get(CONTAINER_PROFILE_ENV) or "").strip():
        return None
    return load_profile()


def _acl_tools() -> tuple[str, str]:
    setfacl = shutil.which("setfacl")
    getfacl = shutil.which("getfacl")
    if not setfacl or not getfacl:
        missing = "setfacl" if not setfacl else "getfacl"
        raise _permission_error(
            f"受控 MagicMind 权限准备缺少 POSIX ACL 工具：{missing} 不可用；已拒绝继续，未回退到宽权限",
            reason_code="MAGICMIND_ACL_TOOL_UNAVAILABLE",
            solution="请管理员在转换主机安装 acl 工具包后重新运行只读预检；运行时不会自动安装或提权。",
        )
    return setfacl, getfacl


def _bits(perm: str) -> int:
    value = 0
    if "r" in perm:
        value |= 4
    if "w" in perm:
        value |= 2
    if "x" in perm:
        value |= 1
    return value


def _perm(bits: int) -> str:
    return ("r" if bits & 4 else "-") + ("w" if bits & 2 else "-") + ("x" if bits & 1 else "-")


def _read_acl(path: Path, *, getfacl: str) -> dict[str, int]:
    completed = subprocess.run(
        [getfacl, "--numeric", "--absolute-names", "--omit-header", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if completed.returncode != 0:
        raise _permission_error(
            f"无法读取路径 ACL：{path}：{completed.stderr.strip()[:300]}",
            reason_code="MAGICMIND_PERMISSION_READBACK_FAILED",
            solution="请核对 Worker 身份对该路径的所有权及文件系统 ACL 支持。",
        )
    entries: dict[str, int] = {}
    for line in completed.stdout.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(":")
        if len(parts) != 3:
            continue
        kind, qualifier, perm = parts
        if kind == "default":
            continue
        key = f"{kind}:{qualifier}" if qualifier else f"{kind}::"
        entries[key] = _bits(perm)
    if "user::" not in entries or "group::" not in entries or "other::" not in entries:
        raise _permission_error(
            f"路径 ACL 回读内容不完整：{path}",
            reason_code="MAGICMIND_PERMISSION_READBACK_FAILED",
        )
    return entries


def _named_entries(entries: dict[str, int]) -> dict[str, int]:
    return {key: value for key, value in entries.items()
            if key not in {"user::", "group::", "other::", "mask::"}}


def effective_bits(entries: dict[str, int], *, uid: int, gid: int,
                   owner_uid: int, owner_gid: int) -> int:
    """Effective permission bits for ``uid``/``gid`` as a single group (POSIX ACL)."""
    if uid == owner_uid:
        return entries["user::"]
    named_user = entries.get(f"user:{uid}")
    if named_user is not None:
        return named_user & entries.get("mask::", 7)
    if gid == owner_gid:
        group_bits = entries["group::"]
    else:
        group_bits = entries.get(f"group:{gid}")
    if group_bits is not None:
        if "mask::" in entries:
            group_bits &= entries["mask::"]
        return group_bits
    return entries.get("other::", 0)


def grant_named_group(path: Path, gid: int, bits: int, *, role: str) -> dict:
    """Add (or extend) one named-group ACL entry without touching other entries.

    ``bits`` is the minimum requested permission.  Extending the mask is refused
    when it would unmask a bit that some other named entry already carries.
    """
    path = Path(path)
    result = {"path": str(path), "gid": gid, "bits": _perm(bits), "role": role,
              "changed": False}
    if not _is_posix():
        return {**result, "status": "NOT_APPLICABLE_NON_POSIX"}
    setfacl, getfacl = _acl_tools()
    before = _read_acl(path, getfacl=getfacl)
    key = f"group:{gid}"
    old_bits = before.get(key)
    merged_bits = (old_bits or 0) | bits
    old_mask = before.get("mask::")
    if old_mask is None and old_bits is None and not _named_entries(before):
        # First named entry: preserve the owning-group effective bits exactly.
        new_mask = before["group::"] | merged_bits
    elif old_mask is None:
        new_mask = bits
    else:
        # Adding a bit to the mask must not unmask that bit for an existing
        # named entry that was deliberately masked off.
        for other, other_bits in _named_entries(before).items():
            if other == key:
                continue
            if other_bits & bits & ~old_mask:
                raise _permission_error(
                    f"ACL 掩码扩展会改变既有命名条目权限：{path} entry={other}",
                    reason_code="MAGICMIND_PERMISSION_READBACK_FAILED",
                    solution="请管理员先核对该路径既有 ACL；运行时不会改动其他命名条目的实际权限。",
                )
        new_mask = old_mask | bits
    needs_group = old_bits is None or merged_bits != old_bits
    needs_mask = old_mask != new_mask
    if not needs_group and not needs_mask:
        return {**result, "status": "ALREADY_PRESENT"}
    command = [setfacl]
    if needs_group:
        command.extend(["-m", f"group:{gid}:{_perm(merged_bits)}"])
    if needs_mask:
        command.extend(["-m", f"mask::{_perm(new_mask)}"])
    command.append(str(path))
    completed = subprocess.run(command, capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
    if completed.returncode != 0:
        stderr = completed.stderr.strip()[:300]
        reason = ("MAGICMIND_ACL_UNSUPPORTED"
                  if "Operation not supported" in stderr or "not supported" in stderr.lower()
                  else "MAGICMIND_PERMISSION_PREPARATION_FAILED")
        raise _permission_error(
            f"无法为路径准备最小 ACL 权限：{path}：{stderr}",
            reason_code=reason,
            solution="请核对目标文件系统的 POSIX ACL 支持、Worker 所有权及挂载参数。",
        )
    after = _read_acl(path, getfacl=getfacl)
    expected = dict(before)
    expected[key] = merged_bits
    expected["mask::"] = new_mask
    if after != expected:
        _rollback_grant(path, gid, before, setfacl=setfacl)
        raise _permission_error(
            f"ACL 写入回读校验失败：{path}，已撤销本次授权",
            reason_code="MAGICMIND_PERMISSION_READBACK_FAILED",
        )
    return {**result, "changed": True, "status": "GRANTED",
            "previous_group_bits": _perm(old_bits) if old_bits is not None else None,
            "mask_before": _perm(old_mask) if old_mask is not None else None,
            "mask_after": _perm(new_mask)}


def _restore_acl_state(path: Path, gid: int, before: dict[str, int], *, setfacl: str) -> None:
    """Restore the exact group/entry state captured before a failed grant."""
    try:
        if _named_entries(before) or "mask::" in before:
            command = [setfacl]
            if f"group:{gid}" in before:
                command.extend(["-m", f"group:{gid}:{_perm(before[f'group:{gid}'])}"])
            else:
                command.extend(["-x", f"group:{gid}"])
            command.extend(["-m", f"mask::{_perm(before['mask::'])}"])
            command.append(str(path))
            subprocess.run(command, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        else:
            # No extended ACL existed before: removing all extended entries
            # restores the original base mode bits (including group::).
            subprocess.run([setfacl, "-b", str(path)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
    except OSError:
        pass


def _rollback_grant(path: Path, gid: int, before: dict[str, int], *, setfacl: str) -> None:
    _restore_acl_state(path, gid, before, setfacl=setfacl)


def revoke_named_group(path: Path, gid: int, *, granted_bits: int, role: str,
                       restore_bits: int | None = None) -> dict:
    """Revoke or restore only an entry provably equal to the bits granted by this attempt.

    When the named group entry existed (with fewer bits) before this attempt,
    ``restore_bits`` restores exactly those previous bits instead of deleting a
    pre-existing ACL entry.  Entries extended by someone else are retained.
    """
    path = Path(path)
    result = {"path": str(path), "gid": gid, "role": role, "revoked": False}
    if not _is_posix():
        return {**result, "status": "NOT_APPLICABLE_NON_POSIX"}
    if not path.exists() or path.is_symlink():
        return {**result, "status": "ABSENT"}
    setfacl, getfacl = _acl_tools()
    before = _read_acl(path, getfacl=getfacl)
    key = f"group:{gid}"
    current = before.get(key)
    if current is None:
        return {**result, "status": "ABSENT"}
    if current & ~granted_bits:
        # Someone else granted additional rights to the same group; leave it.
        return {**result, "status": "RETAINED_EXTRA_BITS", "observed": _perm(current)}
    if restore_bits is not None:
        if current != granted_bits:
            return {**result, "status": "RETAINED_MODIFIED", "observed": _perm(current)}
        completed = subprocess.run(
            [setfacl, "-m", f"group:{gid}:{_perm(restore_bits)}", str(path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        if completed.returncode != 0:
            raise _permission_error(
                f"无法恢复既有 ACL 授权：{path}：{completed.stderr.strip()[:300]}",
                reason_code="MAGICMIND_PERMISSION_PREPARATION_FAILED",
            )
        after = _read_acl(path, getfacl=getfacl)
        expected = dict(before)
        expected[key] = restore_bits
        if after != expected:
            raise _permission_error(
                f"ACL 恢复回读校验失败：{path}",
                reason_code="MAGICMIND_PERMISSION_READBACK_FAILED",
            )
        return {**result, "status": "RESTORED", "restored_bits": _perm(restore_bits)}
    completed = subprocess.run([setfacl, "-x", key, str(path)], capture_output=True,
                               text=True, encoding="utf-8", errors="replace")
    if completed.returncode != 0:
        raise _permission_error(
            f"无法撤销本次 ACL 授权：{path}：{completed.stderr.strip()[:300]}",
            reason_code="MAGICMIND_PERMISSION_PREPARATION_FAILED",
        )
    after = _read_acl(path, getfacl=getfacl)
    expected = {k: v for k, v in before.items() if k != key}
    if after != expected:
        raise _permission_error(
            f"ACL 撤销回读校验失败：{path}",
            reason_code="MAGICMIND_PERMISSION_READBACK_FAILED",
        )
    return {**result, "revoked": True, "status": "REVOKED"}


def verify_public_root_traverse(profile: dict, *, work_root: Path) -> dict:
    """Check that the administrator-managed public root lets the runner traverse.

    This function never changes the public root.  Missing traverse is reported as
    a concrete admin action instead of being patched by the Worker runtime.
    """
    work_root = Path(work_root)
    gid = int(profile["runner_socket_gid"])
    uid = int(str(profile["container_user"]).split(":", 1)[0])
    result = {"path": str(work_root), "role": "public_root", "runner_uid": uid,
              "runner_socket_gid": gid}
    if not _is_posix():
        return {**result, "status": "NOT_APPLICABLE_NON_POSIX"}
    if work_root.is_symlink() or not work_root.is_dir():
        raise _permission_error(
            f"受控数据根目录不可用：{work_root}",
            reason_code="MAGICMIND_PATH_REJECTED",
        )
    _setfacl, getfacl = _acl_tools()
    entries = _read_acl(work_root, getfacl=getfacl)
    info = work_root.stat()
    bits = effective_bits(entries, uid=uid, gid=gid,
                          owner_uid=info.st_uid, owner_gid=info.st_gid)
    if not bits & 1:
        raise _permission_error(
            f"公共数据根 {work_root} 尚未向 MagicMind Runner 授予最小穿越权限；"
            "请管理员运行独立登记工具 tools/cambricon_prepare_public_root.py 审计后显式应用",
            reason_code="MAGICMIND_PUBLIC_ROOT_NOT_PREPARED",
            solution="由管理员执行只读审计，确认后显式 --apply 仅为公共根增加组穿越 ACL；运行时不会修改公共根。",
        )
    return {**result, "status": "TRAVERSABLE", "effective_bits": _perm(bits)}


def _require_member_of_group(gid: int) -> None:
    if not _is_posix():
        return
    groups = {os.getegid(), *(os.getgroups() if hasattr(os, "getgroups") else [])}
    if int(gid) not in groups:
        raise _permission_error(
            f"Worker 服务身份不属于共享组 GID {gid}，无法准备受控交接目录",
            reason_code="MAGICMIND_SHARED_GROUP_UNAVAILABLE",
            solution="请管理员核对 Worker 账号已加入 runner_socket_gid 对应共享组；不得加入 Docker 组。",
        )


def prepare_handoff_root(work: Path, profile: dict) -> Path:
    """Create/verify the Worker-owned ``.magicmind-runner`` root with the shared group."""
    work = Path(work)
    if work.is_symlink() or not work.is_dir():
        raise _permission_error("MagicMind 任务工作目录不可用", reason_code="MAGICMIND_PATH_REJECTED")
    root = work / ".magicmind-runner"
    if root.is_symlink() or (root.exists() and not root.is_dir()):
        raise ValueError("MagicMind 输出交接根目录不可用")
    gid = int(profile["runner_socket_gid"])
    if _is_posix():
        _require_member_of_group(gid)
        if not root.exists():
            root.mkdir(mode=0o2770)
        try:
            info = root.stat()
            if info.st_uid != os.geteuid():
                raise _permission_error(
                    f"MagicMind 输出交接根目录不属于 Worker：uid={info.st_uid}",
                    reason_code="MAGICMIND_OUTPUT_PERMISSION_REJECTED",
                )
            if info.st_gid != gid:
                os.chown(root, -1, gid)
            os.chmod(root, 0o2770)
            info = root.stat()
        except OSError as error:
            raise _permission_error(
                f"MagicMind 输出交接根目录权限无法准备：{error}",
                reason_code="MAGICMIND_OUTPUT_PERMISSION_REJECTED",
                solution="请核对 Worker 对任务工作目录的所有权及共享组配置。",
            ) from error
        if (info.st_uid != os.geteuid() or info.st_gid != gid
                or stat.S_IMODE(info.st_mode) != 0o2770):
            raise _permission_error(
                f"MagicMind 输出交接根目录核验失败：实际 {info.st_uid}:{info.st_gid} "
                f"{stat.S_IMODE(info.st_mode):04o}，期望 {os.geteuid()}:{gid} 2770",
                reason_code="MAGICMIND_OUTPUT_PERMISSION_REJECTED",
            )
        return root
    if not root.exists():
        root.mkdir(mode=0o2770)
    return root


def _inside_without_symlinks(root: Path, path: Path) -> Path:
    root = Path(root).resolve()
    path = Path(path)
    if not path.is_absolute():
        raise _permission_error(f"路径必须为绝对路径：{path}", reason_code="MAGICMIND_PATH_REJECTED")
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current = current / part
        if current.is_symlink():
            raise _permission_error(
                f"受控权限路径拒绝符号链接：{current}", reason_code="MAGICMIND_SYMLINK_REJECTED")
    try:
        resolved = path.resolve(strict=True)
        resolved.relative_to(root)
    except (OSError, ValueError) as error:
        raise _permission_error(
            f"受控权限路径越界或不存在：{path}", reason_code="MAGICMIND_PATH_REJECTED") from error
    return resolved


def attempt_access_lock(work_dir: Path):
    """Existing conversion-side job synchronization (filelock) for ACL state.

    Same job attempts serialize ACL preparation, revocation and request-dir
    cleanup on one job-scoped lock file so an old attempt cannot revoke grants
    while a new attempt is preparing or actively using them.
    """
    from filelock import FileLock

    return FileLock(str(Path(work_dir) / ".magicmind-acl.lock"), timeout=60, thread_local=False)


def _acl_ledger_path(work_dir: Path) -> Path:
    return Path(work_dir) / ".magicmind-acl-ledger.json"


def _load_acl_ledger(work_dir: Path) -> dict:
    import json

    path = _acl_ledger_path(work_dir)
    if not path.exists():
        return {}
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 65_536:
        raise _permission_error(
            f"ACL 归属记录不可用：{path}", reason_code="MAGICMIND_PERMISSION_PREPARATION_FAILED")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise _permission_error(
            f"ACL 归属记录无法解析：{path}", reason_code="MAGICMIND_PERMISSION_PREPARATION_FAILED") from error
    if not isinstance(value, dict) or not isinstance(value.get("paths"), dict):
        raise _permission_error(
            f"ACL 归属记录格式无效：{path}", reason_code="MAGICMIND_PERMISSION_PREPARATION_FAILED")
    return value


def _save_acl_ledger(work_dir: Path, value: dict) -> None:
    import json

    path = _acl_ledger_path(work_dir)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    except OSError as error:
        temporary.unlink(missing_ok=True)
        raise _permission_error(
            f"无法写入 ACL 归属记录：{path}：{error}",
            reason_code="MAGICMIND_PERMISSION_PREPARATION_FAILED") from error


def _read_json(path: Path) -> dict:
    import json

    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise _permission_error(
            f"无法读取受控任务记录：{path}", reason_code="MAGICMIND_PERMISSION_PREPARATION_FAILED") from error
    if not isinstance(value, dict):
        raise _permission_error(
            f"受控任务记录格式无效：{path}", reason_code="MAGICMIND_PERMISSION_PREPARATION_FAILED")
    return value


def prepare_attempt_access(profile: dict, *, work_root: Path, project_id: str, job_id: str,
                           task_id: str, attempt: int, anchor_path: Path,
                           _locked: bool = False) -> dict:
    """Grant minimal traverse/read access for one current cambricon attempt.

    Shared ancestors (public projects/task_runtime chain) keep their grant so
    sibling tasks in the same project can proceed.  Job/attempt exclusive paths
    are returned in ``exclusive`` for later revocation by this same attempt.
    Same-job attempts serialize through the conversion-side file lock.
    """
    lock_dir = (Path(work_root) / "projects" / project_id / "deployment" / "jobs" / job_id / "work")
    if _is_posix() and not _locked and lock_dir.is_dir() and not lock_dir.is_symlink():
        with attempt_access_lock(lock_dir):
            return prepare_attempt_access(
                profile, work_root=work_root, project_id=project_id, job_id=job_id,
                task_id=task_id, attempt=attempt, anchor_path=anchor_path, _locked=True)
    work_root = Path(work_root).resolve()
    gid = int(profile["runner_socket_gid"])
    if not _is_posix():
        return {"status": "NOT_APPLICABLE_NON_POSIX", "grants": [], "exclusive": []}
    public = verify_public_root_traverse(profile, work_root=work_root)
    anchor_path = Path(anchor_path)
    job_dir = work_root / "projects" / project_id / "deployment" / "jobs" / job_id
    work_dir = job_dir / "work"
    job_file = job_dir / "job.json"
    if not job_file.is_file() or job_file.is_symlink():
        raise _permission_error(
            f"寒武纪转换任务缺少 job.json：{job_file}",
            reason_code="MAGICMIND_PATH_REJECTED",
        )
    job = _read_json(job_file)
    if (str(job.get("id") or "") != job_id
            or str(job.get("project_id") or "") != project_id
            or str(job.get("target") or "").strip().lower() != "cambricon"):
        raise _permission_error(
            "寒武纪转换 job.json 的项目、任务或目标与当前授权不一致",
            reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED",
        )
    if str(job.get("task_id") or "") not in {"", task_id}:
        raise _permission_error(
            "寒武纪转换 job.json 的任务 ID 与当前任务不一致",
            reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED",
        )
    for key in ("attempt", "execution_attempt"):
        if job.get(key) is not None and (type(job.get(key)) is not int or job[key] != attempt):
            raise _permission_error(
                "寒武纪转换 job.json 的尝试序号与当前尝试不一致",
                reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED",
            )
    if str(job.get("status") or "").strip().lower() in _TERMINAL_JOB_STATUSES:
        raise _permission_error(
            "寒武纪转换 job.json 已终态，拒绝重新发放执行授权",
            reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED",
        )
    if not work_dir.is_dir() or work_dir.is_symlink():
        raise _permission_error(
            f"寒武纪转换任务工作目录不可用：{work_dir}", reason_code="MAGICMIND_PATH_REJECTED")
    anchor = _inside_without_symlinks(work_root, anchor_path)
    anchor_record = _read_json(anchor)
    required = {
        "schema": EXECUTION_AUTHORIZATION_SCHEMA, "task_id": task_id,
        "project_id": project_id, "job_id": job_id, "attempt": attempt,
        "target": "cambricon", "task_kind": "MODEL_CONVERSION",
    }
    for key, expected in required.items():
        if anchor_record.get(key) != expected:
            raise _permission_error(
                "寒武纪执行锚点与当前任务、项目、job 或尝试不一致",
                reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED",
            )
    grants = []
    exclusive = []
    shared_ancestors = [
        work_root / "projects",
        work_root / "projects" / project_id,
        work_root / "projects" / project_id / "deployment",
        work_root / "projects" / project_id / "deployment" / "jobs",
        work_root / TASK_ARTIFACTS_RELATIVE[0],
        work_root / TASK_ARTIFACTS_RELATIVE[0] / TASK_ARTIFACTS_RELATIVE[1],
    ]
    artifacts_root = work_root / TASK_ARTIFACTS_RELATIVE[0] / TASK_ARTIFACTS_RELATIVE[1]
    version_dir = artifacts_root / task_id / "execution-inputs" / "v1"
    # Traverse-only ancestors.  The Runner must additionally list attempt file
    # names inside this task's own execution-inputs/v1 (its latest-attempt
    # check uses iterdir), while individual anchor files stay read-only for the
    # current attempt only.
    exclusive_ancestors = [
        job_dir,
        work_dir,
        artifacts_root / task_id,
        artifacts_root / task_id / "execution-inputs",
    ]
    for path in shared_ancestors:
        resolved = _inside_without_symlinks(work_root, path)
        if not resolved.is_dir():
            raise _permission_error(
                f"受控共享祖先目录不可用：{path}", reason_code="MAGICMIND_PATH_REJECTED")
        grants.append(grant_named_group(resolved, gid, 1, role="shared_ancestor_traverse"))
    setfacl, getfacl = _acl_tools()
    ledger_path = _acl_ledger_path(work_dir)
    ledger_existed = ledger_path.is_file()
    ledger_before = ledger_path.read_bytes() if ledger_existed else None
    ledger = _load_acl_ledger(work_dir)
    ledger_paths = ledger.setdefault("paths", {})
    rollback_entries: list[tuple[Path, dict[str, int]]] = []

    def apply_exclusive(path: Path, bits: int, role: str) -> None:
        key_path = str(path)
        before = _read_acl(path, getfacl=getfacl)
        prior = ledger_paths.get(key_path)
        if isinstance(prior, dict) and "base_bits" in prior:
            base_bits = prior.get("base_bits")
        else:
            base_bits = before.get(f"group:{gid}")
            ledger_paths[key_path] = {"base_bits": base_bits}
        grant = grant_named_group(path, gid, bits, role=role)
        grants.append(grant)
        if grant.get("status") == "GRANTED":
            # Only entries this call actually created/extended are rolled back
            # on a later failure; other pre-existing ACL entries stay intact.
            rollback_entries.append((path, before))
        exclusive.append({
            "path": key_path, "bits": bits, "role": role,
            "granted": grant.get("status") in {"GRANTED", "ALREADY_PRESENT"},
            "changed": grant.get("status") == "GRANTED",
            "owned_by_job": True,
            "created": base_bits is None,
            "base_bits": base_bits,
            "previous_bits": base_bits,
        })

    try:
        for path in exclusive_ancestors:
            resolved = _inside_without_symlinks(work_root, path)
            if not resolved.is_dir():
                raise _permission_error(
                    f"受控任务目录不可用：{path}", reason_code="MAGICMIND_PATH_REJECTED")
            apply_exclusive(resolved, 1, "attempt_ancestor_traverse")
        resolved_version_dir = _inside_without_symlinks(work_root, version_dir)
        if not resolved_version_dir.is_dir():
            raise _permission_error(
                f"受控任务授权目录不可用：{version_dir}", reason_code="MAGICMIND_PATH_REJECTED")
        # r-x (4|1): Runner may enumerate attempt file names here but cannot
        # write, and the per-attempt anchor remains the only readable file.
        apply_exclusive(resolved_version_dir, 5, "attempt_anchor_dir_list")
        for path, role in ((job_file, "job_record_read"), (anchor, "attempt_anchor_read")):
            if path.is_symlink() or not path.is_file():
                raise _permission_error(
                    f"受控授权文件不可用：{path}", reason_code="MAGICMIND_PATH_REJECTED")
            apply_exclusive(path, 4, role)
        _save_acl_ledger(work_dir, ledger)
    except Exception:
        # Partial authorization failure: restore every exclusive entry this
        # call changed to its prior state and restore the job ledger.  Shared
        # ancestor traverse (project scoped, minimal --x) stays for siblings.
        for path, before in reversed(rollback_entries):
            _restore_acl_state(path, gid, before, setfacl=setfacl)
        try:
            if ledger_existed and ledger_before is not None:
                ledger_path.write_bytes(ledger_before)
            else:
                ledger_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return {"status": "PREPARED", "attempt": attempt, "anchor_dir": str(anchor.parent),
            "public_root": public, "grants": grants, "exclusive": exclusive}


def prepare_input_access(profile: dict, *, work_dir: Path, input_path: Path,
                         _locked: bool = False) -> dict:
    """Expose only this attempt's derivative ONNX read-only to the mapped identity."""
    gid = int(profile["runner_socket_gid"])
    work_dir = Path(work_dir)
    input_path = Path(input_path)
    if not _is_posix():
        return {"status": "NOT_APPLICABLE_NON_POSIX"}
    if not _locked and work_dir.is_dir() and not work_dir.is_symlink():
        with attempt_access_lock(work_dir):
            return prepare_input_access(profile, work_dir=work_dir, input_path=input_path,
                                        _locked=True)
    resolved_work = work_dir.resolve()
    resolved_input = _inside_without_symlinks(resolved_work, input_path)
    if resolved_input.parent != resolved_work or not resolved_input.is_file():
        raise _permission_error(
            f"MagicMind 编译器输入不在本次任务工作目录内或不是普通文件：{input_path}",
            reason_code="MAGICMIND_PATH_REJECTED",
        )
    traverse = grant_named_group(resolved_work, gid, 1, role="work_dir_traverse")
    read = grant_named_group(resolved_input, gid, 4, role="compiler_input_read")
    return {"status": "PREPARED", "grants": [traverse, read]}


def _higher_attempt_exists(anchor_dir: Path, attempt: int) -> bool:
    import re

    directory = Path(anchor_dir)
    if not directory.is_dir() or directory.is_symlink():
        return False
    highest = 0
    try:
        for child in directory.iterdir():
            match = re.fullmatch(r"attempt-([1-9][0-9]*)\.json", child.name)
            if match and child.is_file() and not child.is_symlink():
                highest = max(highest, int(match.group(1)))
    except OSError:
        return False
    return highest > int(attempt)


def revoke_attempt_access(profile: dict, *, exclusive: list[dict], attempt: int | None = None,
                          anchor_dir: Path | None = None, work_dir: Path | None = None,
                          job_dir: Path | None = None, _locked: bool = False) -> dict:
    """Revoke only ACL entries this attempt changed, preserving pre-existing ACLs.

    If a newer attempt for the same job exists, job-wide entries (job dir,
    work dir, job.json and the shared anchor directory) are retained for the
    new attempt; only this attempt's own anchor file is revoked.
    """
    gid = int(profile["runner_socket_gid"])
    if not _is_posix():
        return {"status": "NOT_APPLICABLE_NON_POSIX", "revoked": []}
    if (not _locked and work_dir is not None and Path(work_dir).is_dir()
            and not Path(work_dir).is_symlink()):
        with attempt_access_lock(Path(work_dir)):
            return revoke_attempt_access(
                profile, exclusive=exclusive, attempt=attempt, anchor_dir=anchor_dir,
                work_dir=work_dir, job_dir=job_dir, _locked=True)
    if attempt is None:
        for record in exclusive or []:
            if record.get("role") == "attempt_anchor_read":
                try:
                    attempt = int(Path(record["path"]).stem.split("-", 1)[1])
                except (ValueError, IndexError):
                    attempt = None
                break
    if anchor_dir is None and attempt is not None:
        for record in exclusive or []:
            if record.get("role") == "attempt_anchor_read":
                anchor_dir = Path(record["path"]).parent
                break
    higher = (attempt is not None and anchor_dir is not None
              and _higher_attempt_exists(Path(anchor_dir), int(attempt)))
    revoked = []
    for record in reversed(exclusive or []):
        if not record.get("granted"):
            continue
        if not record.get("changed") and not record.get("owned_by_job"):
            continue
        role = str(record.get("role") or "")
        path = Path(record["path"])
        if higher and role != "attempt_anchor_read":
            revoked.append({"path": str(path), "role": role,
                            "status": "RETAINED_ACTIVE_ATTEMPT"})
            continue
        base_bits = record.get("base_bits", record.get("previous_bits"))
        granted_bits = int(record["bits"]) | (int(base_bits) if isinstance(base_bits, int) else 0)
        outcome = revoke_named_group(
            path, gid, granted_bits=granted_bits, role=role,
            restore_bits=(int(base_bits) if isinstance(base_bits, int) else None))
        revoked.append(outcome)
    if not higher and work_dir is not None:
        try:
            _acl_ledger_path(Path(work_dir)).unlink(missing_ok=True)
        except OSError:
            pass
    return {"status": "REVOKED", "revoked": revoked,
            "newer_attempt_present": bool(higher)}


_REQUEST_ID = r"mm_[0-9a-f]{32}"


def _attempt_request_state(work_dir: Path, attempt: int) -> Path:
    if type(attempt) is not int or attempt < 1:
        raise _permission_error("请求目录记录缺少有效尝试序号", reason_code="MAGICMIND_ACTION_REJECTED")
    return Path(work_dir) / f".magicmind-attempt-{attempt}-requests.json"


def record_attempt_request(work_dir: Path, attempt: int, request_id: str) -> None:
    """Record a real runner request id for this attempt's request-dir cleanup.

    The state file lives in the Worker-owned task work directory and contains
    only request ids actually generated for this attempt; cleanup never globs
    request directories created by another attempt.
    """
    import json
    import re

    if not _is_posix():
        return
    if not isinstance(request_id, str) or not re.fullmatch(_REQUEST_ID, request_id):
        raise _permission_error("受控 Runner 请求 ID 无效，无法记录清理身份",
                                reason_code="MAGICMIND_ACTION_REJECTED")
    state = _attempt_request_state(Path(work_dir), attempt)
    if state.is_symlink():
        raise _permission_error("请求清理记录不能是符号链接", reason_code="MAGICMIND_SYMLINK_REJECTED")
    ids: list[str] = []
    if state.is_file():
        try:
            value = json.loads(state.read_text(encoding="utf-8"))
            ids = [item for item in (value.get("request_ids") if isinstance(value, dict) else [])
                   if isinstance(item, str) and re.fullmatch(_REQUEST_ID, item)]
        except (OSError, ValueError) as error:
            raise _permission_error(
                f"请求清理记录无法读取：{state}", reason_code="MAGICMIND_PERMISSION_PREPARATION_FAILED") from error
    if request_id not in ids:
        ids.append(request_id)
    temporary = state.with_name(f".{state.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(json.dumps({"attempt": attempt, "request_ids": ids}, ensure_ascii=False),
                             encoding="utf-8")
        os.chmod(temporary, 0o600)
        os.replace(temporary, state)
    except OSError as error:
        temporary.unlink(missing_ok=True)
        raise _permission_error(
            f"无法记录本次 Runner 请求身份：{state}：{error}",
            reason_code="MAGICMIND_PERMISSION_PREPARATION_FAILED") from error


def cleanup_attempt_request_dirs(work_dir: Path, profile: dict, attempt: int) -> dict:
    """Remove only request directories recorded for this exact attempt identity."""
    import json
    import re

    work_dir = Path(work_dir)
    result = {"status": "SKIPPED", "removed": [], "retained": [], "state_removed": False}
    if not _is_posix():
        return result
    state = _attempt_request_state(work_dir, attempt)
    if not state.exists():
        result["status"] = "NO_STATE"
        return result
    if not state.is_file() or state.is_symlink() or state.stat().st_size > 65_536:
        raise _permission_error(
            f"请求清理记录不可用：{state}", reason_code="MAGICMIND_PATH_REJECTED")
    try:
        value = json.loads(state.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise _permission_error(
            f"请求清理记录无法解析：{state}", reason_code="MAGICMIND_PERMISSION_PREPARATION_FAILED") from error
    if not isinstance(value, dict) or value.get("attempt") != attempt or not isinstance(value.get("request_ids"), list):
        raise _permission_error(
            f"请求清理记录身份与当前尝试不一致：{state}",
            reason_code="MAGICMIND_TASK_AUTHORIZATION_REJECTED")
    root = work_dir / ".magicmind-runner"
    uid = int(str(profile["container_user"]).split(":", 1)[0])
    for request_id in value["request_ids"]:
        if not isinstance(request_id, str) or not re.fullmatch(_REQUEST_ID, request_id):
            result["retained"].append({"request_id": str(request_id), "reason": "invalid_id"})
            continue
        child = root / request_id
        if child.is_symlink():
            result["retained"].append({"request_id": request_id, "reason": "symlink"})
            continue
        if not child.is_dir():
            continue
        try:
            info = child.stat()
            leftovers = sorted(child.iterdir())
        except OSError:
            result["retained"].append({"request_id": request_id, "reason": "unreadable"})
            continue
        if info.st_uid != uid:
            result["retained"].append({"request_id": request_id, "reason": "owner_mismatch"})
            continue
        from .cambricon_artifact import MAGICMIND_OUTPUT_NAME
        if any(item.is_symlink() or not item.is_file()
               or item.name != MAGICMIND_OUTPUT_NAME for item in leftovers):
            result["retained"].append({"request_id": request_id, "reason": "unexpected_content"})
            continue
        try:
            for item in leftovers:
                item.unlink()
            child.rmdir()
            result["removed"].append(request_id)
        except OSError:
            result["retained"].append({"request_id": request_id, "reason": "remove_failed"})
    try:
        state.unlink()
        result["state_removed"] = True
    except OSError:
        result["retained"].append({"request_id": "", "reason": "state_remove_failed"})
    result["status"] = "CLEANED" if result["removed"] else "NONE"
    return result


def apply_job_record_permissions(path: Path, payload: dict, *, target: Path | None = None) -> dict | None:
    """Keep group read on an atomically replaced cambricon ``job.json``.

    Called by the trusted Worker-side writers for the temporary file right
    before ``os.replace`` (``target`` is the final job.json used for path
    identity).  Never applies to terminal jobs, other targets, paths outside
    the registered work root or non-POSIX hosts.
    """
    if not _is_posix() or not isinstance(payload, dict):
        return None
    path = Path(path)
    job_file = Path(target) if target is not None else path
    if job_file.name != "job.json":
        return None
    try:
        profile = container_profile_configured()
    except CambriconContainerError:
        return None
    if profile is None:
        return None
    if str(payload.get("target") or "").strip().lower() != "cambricon":
        return None
    if str(payload.get("status") or "").strip().lower() in _TERMINAL_JOB_STATUSES:
        return None
    project_id = str(payload.get("project_id") or "")
    job_id = str(payload.get("id") or "")
    if not project_id or not job_id:
        return None
    work_root = Path(profile["work_root"]).resolve()
    expected = work_root / "projects" / project_id / "deployment" / "jobs" / job_id / "job.json"
    try:
        resolved = job_file.resolve()
    except OSError:
        return None
    if resolved != expected or job_file.is_symlink() or path.is_symlink():
        return None
    return grant_named_group(path, int(profile["runner_socket_gid"]), 4, role="job_record_read")
