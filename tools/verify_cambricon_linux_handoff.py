#!/usr/bin/env python3
"""Real-Linux verification for the controlled MagicMind permission handoff.

Run as root inside an isolated disposable Linux VM/WSL instance only.  It
creates a small temporary task tree, impersonates the Worker, runner service,
container numeric identity and an unrelated named-ACL account with real
uid/gid/groups, and verifies the production-like permission layout:
``0750`` Worker-owned data/project/job/work directories, ``0640`` job.json and
ONNX, ``0600`` attempt anchor, a pre-existing wrong-group ``2770`` handoff root,
two interleaved jobs in the same project, expired-attempt rejection and
exclusive-only cleanup.

It never installs a runner service, starts Docker or a container, uses a real
MagicMind SDK, touches production data or connects to A800.  The optional
preflight uses a stub Docker CLI only to exercise the read-only fixed-image
readback path; the real daemon/Image ID and real SDK/board remain unverified.
"""

from __future__ import annotations

import argparse
import json
import os
import pwd
import grp
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
_MODULES = ("cambricon_container.py", "cambricon_runner.py", "cambricon_runtime.py",
            "cambricon_permissions.py")


def _copy_runtime_package(root: Path) -> Path:
    package = root / "platform_core"
    package.mkdir(parents=True, exist_ok=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    for name in _MODULES:
        shutil.copy2(REPO / "platform_core" / name, package / name)
    for path in [root, package, *package.iterdir()]:
        os.chmod(path, 0o755 if path.is_dir() else 0o644)
    return root


def _mode(path: Path) -> str:
    return f"{stat.S_IMODE(path.stat().st_mode):04o}"


def _snapshot(path: Path) -> dict:
    info = path.stat()
    return {"path": str(path), "uid": info.st_uid, "gid": info.st_gid, "mode": _mode(path)}


def _acl_entries(path: Path) -> dict:
    completed = subprocess.run(
        ["getfacl", "--numeric", "--absolute-names", "--omit-header", str(path)],
        capture_output=True, text=True, check=True,
    )
    entries = {}
    for line in completed.stdout.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        kind, qualifier, perm = line.split(":")
        key = f"{kind}:{qualifier}" if qualifier else f"{kind}::"
        entries[key] = perm
    return entries


def _run_as(uid: int, gid: int, groups: list[int], code: str, *, env: dict | None = None):
    def demote():
        os.setgroups(groups)
        os.setgid(gid)
        os.setuid(uid)

    child_env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                 "PYTHONDONTWRITEBYTECODE": "1"}
    if env:
        child_env.update(env)
    return subprocess.run([sys.executable, "-c", code], preexec_fn=demote,
                          capture_output=True, text=True, env=child_env)


def _worker_prepare(runtime_parent: Path, profile_path: Path, project_id: str, job_id: str,
                    attempt: int, *, prepare_handoff: bool = True, prepare_acl: bool = True,
                    write_job: bool = True) -> dict:
    code = f"""
import json, os, sys
from pathlib import Path
sys.path.insert(0, {str(runtime_parent)!r})
from platform_core import cambricon_permissions as cp
from platform_core import cambricon_container as cc
from platform_core import cambricon_runtime as runtime
profile = cc.load_profile({str(profile_path)!r})
root = Path(profile['work_root'])
job_id = {job_id!r}
project_id = {project_id!r}
attempt = {int(attempt)}
work = root / 'projects' / project_id / 'deployment' / 'jobs' / job_id / 'work'
job_dir = work.parent
for path in (work, job_dir):
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o750)
job_file = job_dir / 'job.json'
if {bool(write_job)}:
    job_file.write_text(json.dumps({{
        'id': job_id, 'project_id': project_id, 'task_id': job_id,
        'target': 'cambricon', 'status': 'running'}}), encoding='utf-8')
    os.chmod(job_file, 0o640)
(work / 'magicmind-input.onnx').write_bytes(b'isolated-fake-onnx')
os.chmod(work / 'magicmind-input.onnx', 0o640)
anchor_dir = root / 'task_runtime' / 'artifacts' / job_id / 'execution-inputs' / 'v1'
anchor_dir.mkdir(parents=True, exist_ok=True)
for path in (root / 'task_runtime', root / 'task_runtime' / 'artifacts',
             root / 'task_runtime' / 'artifacts' / job_id,
             root / 'task_runtime' / 'artifacts' / job_id / 'execution-inputs', anchor_dir):
    os.chmod(path, 0o750)
anchor = anchor_dir / f'attempt-{{attempt}}.json'
anchor.write_text(json.dumps({{
    'schema': cc.EXECUTION_AUTHORIZATION_SCHEMA,
    'task_id': job_id, 'project_id': project_id, 'job_id': job_id,
    'attempt': attempt, 'target': 'cambricon', 'task_kind': 'MODEL_CONVERSION',
    'job_dir': str(job_dir.resolve()), 'work_dir': str(work.resolve()),
}}), encoding='utf-8')
os.chmod(anchor, 0o600)
if {bool(prepare_handoff)}:
    root_dir = work / '.magicmind-runner'
    if not root_dir.exists():
        root_dir.mkdir(mode=0o2770)
        os.chmod(root_dir, 0o2770)  # production-like wrong group before repair
    runtime._prepare_worker_handoff_root(work, profile)
if {bool(prepare_acl)}:
    try:
        receipt = cp.prepare_attempt_access(
            profile, work_root=root, project_id=project_id, job_id=job_id,
            task_id=job_id, attempt=attempt, anchor_path=anchor)
        cp.prepare_input_access(profile, work_dir=work, input_path=work / 'magicmind-input.onnx')
    except cc.CambriconContainerError as error:
        print(json.dumps({{'ok': False, 'reason_code': error.reason_code, 'error': str(error)}}))
        raise SystemExit(0)
else:
    receipt = {{'status': 'SKIPPED', 'exclusive': []}}
print(json.dumps({{'ok': True, 'pid': os.getpid(), 'work': str(work),
                   'uid': os.geteuid(), 'gid': os.getegid(), 'groups': os.getgroups(),
                   'receipt': receipt}}))
"""
    result = _run_as(2000, 2000, [2000, 2002], code)
    if result.returncode != 0:
        raise RuntimeError(f"Worker prepare failed: {result.stderr.strip()}")
    return json.loads(result.stdout.strip().splitlines()[-1])


def _worker_revoke(runtime_parent: Path, profile_path: Path, receipt: dict, work: Path) -> dict:
    code = f"""
import json, sys
from pathlib import Path
sys.path.insert(0, {str(runtime_parent)!r})
from platform_core import cambricon_permissions as cp
from platform_core import cambricon_container as cc
profile = cc.load_profile({str(profile_path)!r})
receipt = {json.dumps(receipt, ensure_ascii=False)}
attempt = receipt.get('attempt')
result = cp.revoke_attempt_access(profile, exclusive=receipt.get('exclusive') or [],
                                  attempt=attempt, anchor_dir=receipt.get('anchor_dir'),
                                  work_dir=Path({str(work)!r}))
cleanup = cp.cleanup_attempt_request_dirs(
    Path({str(work)!r}), profile, int(attempt or 1))
print(json.dumps({{'revoke': result, 'cleanup': cleanup}}))
"""
    result = _run_as(2000, 2000, [2000, 2002], code)
    if result.returncode != 0:
        raise RuntimeError(f"Worker revoke failed: {result.stderr.strip()}")
    return json.loads(result.stdout.strip().splitlines()[-1])


def _worker_record_request(runtime_parent: Path, work: Path, attempt: int, request_id: str) -> None:
    code = f"""
import sys
from pathlib import Path
sys.path.insert(0, {str(runtime_parent)!r})
from platform_core import cambricon_permissions as cp
cp.record_attempt_request(Path({str(work)!r}), {int(attempt)}, {request_id!r})
"""
    result = _run_as(2000, 2000, [2000, 2002], code)
    if result.returncode != 0:
        raise RuntimeError(f"Worker record request failed: {result.stderr.strip()}")


def _runner_validate(runtime_parent: Path, profile_path: Path, project_id: str, job_id: str,
                     attempt: int, request_id: str, *, denied: bool = False) -> dict:
    code = f"""
import json, sys
from pathlib import Path
sys.path.insert(0, {str(runtime_parent)!r})
from platform_core import cambricon_container as cc
from platform_core import cambricon_runner as cr
profile = cc.load_profile({str(profile_path)!r})
root = Path(profile['work_root'])
job_id = {job_id!r}
project_id = {project_id!r}
attempt = {int(attempt)}
work = root / 'projects' / project_id / 'deployment' / 'jobs' / job_id / 'work'
request_id = {request_id!r}
input_rel = (work / 'magicmind-input.onnx').relative_to(root).as_posix()
output_rel = (work / '.magicmind-runner' / request_id / 'mlu370-s4-fp16.magicmind').relative_to(root).as_posix()
request = cc.build_request(action='build', profile=profile, request_id=request_id,
    project_id=project_id, job_id=job_id, task_id=job_id, attempt=attempt,
    input_rel=input_rel, output_rel=output_rel,
    timeout_seconds=min(30, profile['limits']['timeout_seconds']))
if {bool(denied)}:
    called = []
    def executor(*args, **kwargs):
        called.append(True)
        return 0, '', ''
    response = cr.execute_request(request, profile, caller_uid=2000, allowed_uids={{2000}},
        skip_image_verify=True, executor=executor)
    print(json.dumps({{'response': response, 'executor_called': bool(called)}}))
else:
    validated = cr.validate_request(request, profile, caller_uid=2000, allowed_uids={{2000}})
    command = cr.build_docker_command(profile, request, validated,
                                      resolved_image_id=profile['image_digest'])
    output_dir = work / '.magicmind-runner' / request_id
    print(json.dumps({{'uid': __import__('os').geteuid(), 'gid': __import__('os').getegid(),
                       'groups': __import__('os').getgroups(),
                       'output_dir': str(output_dir),
                       'has_pull_never': '--pull=never' in command,
                       'has_user_mapping': profile['container_user'] in command}}))
"""
    result = _run_as(2001, 2002, [2002, 2003], code)
    if denied:
        if result.returncode != 0:
            raise RuntimeError(f"Runner denied scenario crashed: {result.stderr.strip()}")
        return json.loads(result.stdout.strip().splitlines()[-1])
    if result.returncode != 0:
        raise RuntimeError(f"Runner process failed: {result.stderr.strip()}")
    return json.loads(result.stdout.strip().splitlines()[-1])


def _runner_denied_error(runtime_parent: Path, profile_path: Path, project_id: str, job_id: str,
                         attempt: int, request_id: str) -> dict:
    code = f"""
import json, sys
from pathlib import Path
sys.path.insert(0, {str(runtime_parent)!r})
from platform_core import cambricon_container as cc
from platform_core import cambricon_runner as cr
profile = cc.load_profile({str(profile_path)!r})
root = Path(profile['work_root'])
job_id = {job_id!r}
project_id = {project_id!r}
attempt = {int(attempt)}
work = root / 'projects' / project_id / 'deployment' / 'jobs' / job_id / 'work'
request_id = {request_id!r}
request = cc.build_request(action='build', profile=profile, request_id=request_id,
    project_id=project_id, job_id=job_id, task_id=job_id, attempt=attempt,
    input_rel=(work / 'magicmind-input.onnx').relative_to(root).as_posix(),
    output_rel=(work / '.magicmind-runner' / request_id / 'mlu370-s4-fp16.magicmind').relative_to(root).as_posix(),
    timeout_seconds=min(30, profile['limits']['timeout_seconds']))
try:
    cr.validate_request(request, profile, caller_uid=2000, allowed_uids={{2000}})
    print(json.dumps({{'rejected': False}}))
except Exception as error:
    print(json.dumps({{'rejected': True, 'type': type(error).__name__,
                       'reason_code': getattr(error, 'reason_code', ''),
                       'error': str(error)}}))
"""
    result = _run_as(2001, 2002, [2002, 2003], code)
    if result.returncode != 0:
        raise RuntimeError(f"Runner rejection probe failed: {result.stderr.strip()}")
    return json.loads(result.stdout.strip().splitlines()[-1])


def _container_write_artifact(output_dir: Path) -> dict:
    code = f"""
import hashlib, json, os
from pathlib import Path
path = Path({str(output_dir)!r}) / 'mlu370-s4-fp16.magicmind'
path.write_bytes(b'isolated-fake-mm-model')
print(json.dumps({{'pid': os.getpid(), 'uid': os.geteuid(), 'gid': os.getegid(),
                   'groups': os.getgroups(), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                   'size_bytes': path.stat().st_size}}))
"""
    result = _run_as(2001, 2002, [], code)
    if result.returncode != 0:
        raise RuntimeError(f"Container-mapped writer failed: {result.stderr.strip()}")
    return json.loads(result.stdout.strip().splitlines()[-1])


def _runner_secure_and_hash(runtime_parent: Path, profile_path: Path, artifact: Path,
                            work_root: Path) -> dict:
    code = f"""
import json, sys
from pathlib import Path
sys.path.insert(0, {str(runtime_parent)!r})
from platform_core import cambricon_container as cc
from platform_core import cambricon_runner as cr
profile = cc.load_profile({str(profile_path)!r})
artifact = Path({str(artifact)!r})
cr._secure_output_file(artifact, profile)
record = cr._file_record(artifact, Path({str(work_root)!r}))
print(json.dumps({{'uid': __import__('os').geteuid(), 'gid': __import__('os').getegid(),
                   'record': record}}))
"""
    result = _run_as(2001, 2002, [2002, 2003], code)
    if result.returncode != 0:
        raise RuntimeError(f"Runner ownership/hash failed: {result.stderr.strip()}")
    return json.loads(result.stdout.strip().splitlines()[-1])


def _worker_receive(work: Path, request_id: str, expected_sha: str) -> dict:
    code = f"""
import hashlib, json, os, sys
from pathlib import Path
root = Path({str(work)!r}) / '.magicmind-runner'
runner_output = root / {request_id!r} / 'mlu370-s4-fp16.magicmind'
final_output = Path({str(work)!r}) / 'mlu370-s4-fp16.magicmind'
if runner_output.is_symlink() or not runner_output.is_file():
    raise SystemExit('runner output missing')
sha = hashlib.sha256(runner_output.read_bytes()).hexdigest()
if sha != {expected_sha!r}:
    raise SystemExit('runner artifact digest mismatch')
if final_output.is_symlink() or final_output.exists():
    raise SystemExit('final output exists')
os.replace(runner_output, final_output)
try:
    runner_output.parent.rmdir()
except OSError:
    pass
print(json.dumps({{'pid': os.getpid(), 'uid': os.geteuid(), 'gid': os.getegid(),
                   'groups': os.getgroups(), 'sha256': sha,
                   'runner_output_removed': not runner_output.exists(),
                   'final_output': str(final_output)}}))
"""
    result = _run_as(2000, 2000, [2000, 2002], code)
    if result.returncode != 0:
        raise RuntimeError(f"Worker receive failed: {result.stderr.strip()}")
    return json.loads(result.stdout.strip().splitlines()[-1])


def _provision_accounts(worker_uid: int, worker_gid: int, runner_uid: int,
                        caller_gid: int, docker_gid: int) -> list[str]:
    for name in ("magicmind-runner", "vipuser"):
        try:
            pwd.getpwnam(name)
        except KeyError:
            continue
        raise RuntimeError(f"test account already exists: {name}")
    for gid, expected in ((worker_gid, "vipuser"), (caller_gid, "magicmind-callers"),
                          (docker_gid, "magicmind-docker")):
        try:
            existing = grp.getgrgid(gid)
        except KeyError:
            continue
        raise RuntimeError(f"test GID already belongs to {existing.gr_name}: {gid}")
    created = []
    try:
        subprocess.run(["groupadd", "--gid", str(worker_gid), "vipuser"], check=True)
        created.append(("group", "vipuser"))
        subprocess.run(["groupadd", "--gid", str(caller_gid), "magicmind-callers"], check=True)
        created.append(("group", "magicmind-callers"))
        subprocess.run(["groupadd", "--gid", str(docker_gid), "magicmind-docker"], check=True)
        created.append(("group", "magicmind-docker"))
        subprocess.run(["useradd", "--uid", str(worker_uid), "--gid", "vipuser",
                        "--groups", "magicmind-callers", "--no-create-home",
                        "--shell", "/usr/sbin/nologin", "vipuser"], check=True)
        created.append(("user", "vipuser"))
        subprocess.run(["useradd", "--uid", str(runner_uid), "--gid", "magicmind-callers",
                        "--groups", "magicmind-docker", "--no-create-home",
                        "--shell", "/usr/sbin/nologin", "magicmind-runner"], check=True)
        created.append(("user", "magicmind-runner"))
        return [f"{kind}:{name}" for kind, name in created]
    except Exception:
        _cleanup_accounts([f"{kind}:{name}" for kind, name in created])
        raise


def _cleanup_accounts(created: list[str]) -> None:
    for entry in reversed(created):
        kind, name = entry.split(":", 1)
        if kind == "user":
            subprocess.run(["userdel", name], check=False, capture_output=True)
        else:
            subprocess.run(["groupdel", name], check=False, capture_output=True)


def _run_preflight(worker_uid: int, worker_gid: int, runner_uid: int, caller_gid: int,
                   docker_gid: int) -> dict:
    root = Path(tempfile.mkdtemp(prefix="mm-preflight-", dir="/run"))
    try:
        os.chmod(root, 0o755)
        app = _copy_runtime_package(root / "app")
        package = app / "platform_core"
        profile_file = root / "profile.json"
        entry = root / "entry.py"
        entry.write_text("# fixed test entry\n", encoding="utf-8")
        os.chmod(entry, 0o644)
        docker_binary = root / "docker"
        image_digest = "sha256:" + "b" * 64
        image = "registry.local/magicmind:1.14.2"
        docker_binary.write_text(
            "#!/bin/sh\n"
            f"printf '%s|[]|[\"{image}\"]\\n' '{image_digest}'\n",
            encoding="utf-8",
        )
        os.chmod(docker_binary, 0o755)
        work_root = root / "data"
        work_root.mkdir()
        os.chown(work_root, worker_uid, worker_gid)
        os.chmod(work_root, 0o750)
        runtime_dir = root / "run" / "magicmind-runner"
        runtime_dir.mkdir(parents=True)
        os.chown(runtime_dir, runner_uid, caller_gid)
        os.chmod(runtime_dir, 0o750)
        docker_socket = root / "run" / "magicmind-docker" / "docker.sock"
        docker_socket.parent.mkdir(parents=True)
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(str(docker_socket))
        os.chown(docker_socket, 0, docker_gid)
        os.chmod(docker_socket, 0o660)
        profile = {
            "schema": "magicmind-container-profile-v1", "id": "mlu370-fixed",
            "image": image, "image_digest": image_digest,
            "container_python": "/opt/magicmind/bin/python", "python_version": "3.10.0",
            "sdk_version": "1.14.2", "board": "mlu370-s4", "arch": "mtp_372", "precision": "fp16",
            "runner_socket": str(runtime_dir / "runner.sock"),
            "entry_script": str(entry), "work_root": str(work_root),
            "container_user": f"{runner_uid}:{caller_gid}",
            "limits": {"timeout_seconds": 600, "cpu": 2, "memory_mb": 4096,
                       "pids": 256, "disk_mb": 4096},
            "device_policy": {"mode": "none"},
            "docker_binary": str(docker_binary), "docker_socket": str(docker_socket),
            "runner_socket_gid": caller_gid, "docker_socket_gid": docker_gid,
        }
        profile_file.write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8")
        os.chmod(profile_file, 0o644)
        template = (REPO / "deploy" / "cambricon" / "magicmind-runner.service").read_text(encoding="utf-8")
        unit = root / "magicmind-runner.service"
        unit.write_text(
            template.replace("--allowed-uid 1001", f"--allowed-uid {worker_uid}").replace(
                "ReadWritePaths=/var/lib/magicmind-platform/data", f"ReadWritePaths={work_root}"),
            encoding="utf-8",
        )
        os.chmod(unit, 0o644)
        deployment_sha = "c" * 40
        (app / "DEPLOYMENT_CANDIDATE_SHA").write_text(deployment_sha + "\n", encoding="utf-8")
        digest_completed = subprocess.run([
            sys.executable, "-s", str(REPO / "tools" / "cambricon_runner_preflight.py"),
            "--print-expected-digest", "--candidate-root", str(app),
            "--candidate-entry", str(entry),
        ], capture_output=True, text=True)
        try:
            files_digest = json.loads(digest_completed.stdout)["files_digest"]
        except (json.JSONDecodeError, KeyError):
            files_digest = "0" * 64
        command = [
            sys.executable, "-s", str(REPO / "tools" / "cambricon_runner_preflight.py"),
            "--profile", str(profile_file),
            "--runner-script", str(package / "cambricon_runner.py"),
            "--runner-python", "/usr/bin/python3.10",
            "--unit-file", str(unit),
            "--runner-user", "magicmind-runner", "--worker-user", "vipuser",
            "--expected-deployment-sha", deployment_sha,
            "--expected-files-digest", files_digest,
        ]
        completed = subprocess.run(command, capture_output=True, text=True)
        try:
            report = json.loads(completed.stdout)
        except json.JSONDecodeError:
            report = {"ok": False, "stdout": completed.stdout[-2000:],
                      "stderr": completed.stderr[-2000:], "returncode": completed.returncode}
        listener.close()
        return {"returncode": completed.returncode, "report": report}
    finally:
        listener = locals().get("listener")
        if listener is not None:
            try:
                listener.close()
            except OSError:
                pass
        shutil.rmtree(root, ignore_errors=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", default="")
    parser.add_argument("--provision-test-accounts", action="store_true")
    parser.add_argument("--with-preflight", action="store_true")
    args = parser.parse_args(argv)
    if os.name != "posix" or not sys.platform.startswith("linux") or os.geteuid() != 0:
        print(json.dumps({"ok": False, "reason": "requires root on real Linux"}, ensure_ascii=False))
        return 2
    worker_uid, worker_gid = 2000, 2000
    runner_uid, caller_gid, docker_gid = 2001, 2002, 2003
    created_accounts = []
    base = Path(tempfile.mkdtemp(prefix="mm-linux-handoff-", dir="/tmp"))
    report = {
        "schema": "cambricon-linux-handoff-verification-v2",
        "platform": sys.platform,
        "kernel": os.uname().release,
        "python": sys.version.split()[0],
        "identities": {
            "worker": {"uid": worker_uid, "gid": worker_gid, "supplementary_gids": [2000, caller_gid]},
            "runner_service": {"uid": runner_uid, "gid": caller_gid,
                               "supplementary_gids": [caller_gid, docker_gid]},
            "container_mapped": {"uid": runner_uid, "gid": caller_gid, "supplementary_gids": []},
        },
        "fixture_modes": {"work_root": "0750", "project_dirs": "0750", "job_json": "0640",
                          "anchor": "0600", "wrong_group_handoff_root": "2770"},
        "no_0777_contract": True,
        "limitations": [
            "No real Docker daemon, container or MagicMind SDK was executed.",
            "The optional preflight fixed-image identity readback uses an isolated "
            "stub Docker CLI; real daemon/image identity remains NOT_VERIFIED.",
            "Real MagicMind 1.14.2 and MLU370-S4 board remain separately unverified.",
        ],
    }
    try:
        os.chmod(base, 0o755)
        runtime_parent = _copy_runtime_package(base / "app")
        sys.path.insert(0, str(runtime_parent))
        from platform_core import cambricon_permissions as cp
        work_root = base / "data"
        work_root.mkdir()
        os.chown(work_root, worker_uid, worker_gid)
        os.chmod(work_root, 0o750)
        entry = base / "entry.py"
        entry.write_text("# isolated fake entry\n", encoding="utf-8")
        os.chmod(entry, 0o644)
        profile_file = base / "profile.json"
        image_digest = "sha256:" + "a" * 64
        profile = {
            "schema": "magicmind-container-profile-v1", "id": "mlu370-fixed",
            "image": "registry.local/magicmind:1.14.2", "image_digest": image_digest,
            "container_python": "/opt/magicmind/bin/python", "python_version": "3.10.0",
            "sdk_version": "1.14.2", "board": "mlu370-s4", "arch": "mtp_372", "precision": "fp16",
            "runner_socket": str(base / "run" / "runner.sock"),
            "entry_script": str(entry), "work_root": str(work_root),
            "container_user": f"{runner_uid}:{caller_gid}",
            "limits": {"timeout_seconds": 30, "cpu": 1, "memory_mb": 1024, "pids": 64,
                       "disk_mb": 1024},
            "device_policy": {"mode": "none"},
            "docker_binary": "/usr/bin/true", "docker_socket": str(base / "run" / "docker.sock"),
            "runner_socket_gid": caller_gid, "docker_socket_gid": docker_gid,
        }
        profile_file.write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8")
        os.chmod(profile_file, 0o644)

        # 1) Public root without admin ACL must fail closed before any runner request.
        unprepared = _worker_prepare(runtime_parent, profile_file, "p1", "job-denied", 1)
        report["public_root_unprepared"] = unprepared
        if unprepared.get("ok") is not False or unprepared.get("reason_code") != "MAGICMIND_PUBLIC_ROOT_NOT_PREPARED":
            raise AssertionError(f"public root without admin ACL was not refused: {unprepared}")
        shutil.rmtree(work_root / "projects", ignore_errors=True)
        shutil.rmtree(work_root / "task_runtime", ignore_errors=True)

        # 2) Admin one-time traversal ACL: runner can traverse but not enumerate.
        root_before = _snapshot(work_root)
        admin_grant = cp.grant_named_group(work_root, caller_gid, 1, role="public_root_traverse")
        listing = _run_as(runner_uid, caller_gid, [caller_gid, docker_gid],
                          f"import os\ntry:\n os.listdir({str(work_root)!r})\n print('LISTED')\nexcept PermissionError:\n print('DENIED')\n")
        report["admin_public_root"] = {"grant": admin_grant, "snapshot_after": _snapshot(work_root),
                                       "runner_listdir": listing.stdout.strip()}
        if listing.stdout.strip() != "DENIED":
            raise AssertionError("runner unexpectedly enumerated the public data root")
        if _snapshot(work_root)["uid"] != root_before["uid"] or _snapshot(work_root)["gid"] != root_before["gid"]:
            raise AssertionError("public root owner/group changed")

        # 3) Prepare interleaved jobs A and B in the same project (0750/0640/0600).
        #    First create job A's tree without ACL preparation, add a pre-existing
        #    unrelated named-user ACL, then run the real permission preparation.
        _worker_prepare(runtime_parent, profile_file, "p1", "joba1111", 1,
                        prepare_handoff=False, prepare_acl=False)
        existing = _run_as(worker_uid, worker_gid, [worker_gid, caller_gid],
                           f"import subprocess\nsubprocess.run(['setfacl','-m','u:3000:r--',"
                           f"{str(work_root / 'projects' / 'p1' / 'deployment' / 'jobs' / 'joba1111')!r}],"
                           "check=True)\n")
        if existing.returncode != 0:
            raise AssertionError(f"could not add pre-existing fixture ACL: {existing.stderr.strip()}")
        job_a = _worker_prepare(runtime_parent, profile_file, "p1", "joba1111", 1)
        if not job_a.get("ok"):
            raise AssertionError(f"job A prepare failed: {job_a}")
        work_a = Path(job_a["work"])
        job_b = _worker_prepare(runtime_parent, profile_file, "p1", "jobb2222", 1)
        if not job_b.get("ok"):
            raise AssertionError(f"job B prepare failed: {job_b}")
        work_b = Path(job_b["work"])

        report["job_a_prepared"] = {
            "process": {k: job_a[k] for k in ("pid", "uid", "gid", "groups")},
            "work_root": _snapshot(work_root), "work_root_acl": _acl_entries(work_root),
            "work": _snapshot(work_a), "job_json": _snapshot(work_a.parent / "job.json"),
            "anchor": _snapshot(work_root / "task_runtime" / "artifacts" / "joba1111"
                                / "execution-inputs" / "v1" / "attempt-1.json"),
            "handoff_root": _snapshot(work_a / ".magicmind-runner"),
            "preexisting_acl_preserved": _acl_entries(work_a.parent).get("user:3000") == "r--",
        }
        if _mode(work_a / ".magicmind-runner") != "2770":
            raise AssertionError("handoff root is not 2770")
        if _snapshot(work_a / ".magicmind-runner")["gid"] != caller_gid:
            raise AssertionError("handoff root was not moved to the shared caller group")
        if not report["job_a_prepared"]["preexisting_acl_preserved"]:
            raise AssertionError("preexisting named ACL entry was altered")
        if _acl_entries(work_a).get(f"group:{caller_gid}") != "--x":
            raise AssertionError("work dir must grant traverse only")
        if _acl_entries(work_a.parent / "job.json").get(f"group:{caller_gid}") != "r--":
            raise AssertionError("job.json must grant group read only")
        anchor_v1 = work_root / "task_runtime" / "artifacts" / "joba1111" / "execution-inputs" / "v1"
        probe = _run_as(
            runner_uid, caller_gid, [caller_gid, docker_gid],
            "import os\n"
            f"d={str(anchor_v1)!r}\n"
            "names=sorted(os.listdir(d))\n"
            "assert names==['attempt-1.json'], names\n"
            "try:\n"
            f" open(os.path.join({str(work_a)!r},'must-not-list'),'w').close()\n"
            " print('WROTE')\n"
            "except PermissionError:\n print('DENIED')\n"
            "try:\n"
            f" open(os.path.join({str(anchor_v1)!r},'forged.json'),'w').close()\n"
            " print('WROTE_V1')\n"
            "except PermissionError:\n print('DENIED_V1')\n",
        )
        report["runner_v1_enumeration"] = {
            "v1_acl": _acl_entries(anchor_v1),
            "execution_inputs_acl": _acl_entries(anchor_v1.parent),
            "stdout": probe.stdout.strip(),
            "returncode": probe.returncode,
        }
        if probe.returncode != 0 or "WROTE" in probe.stdout or probe.stdout.count("DENIED") != 2:
            raise AssertionError(f"runner v1 enumeration/write isolation failed: {probe.stdout} {probe.stderr}")
        if _acl_entries(anchor_v1).get(f"group:{caller_gid}") != "r-x":
            raise AssertionError("v1 dir must grant r-x list permission")
        if _acl_entries(anchor_v1.parent).get(f"group:{caller_gid}") != "--x":
            raise AssertionError("execution-inputs must remain traverse only")

        # 4) Runner validates job A and creates request dir; mapped container writes.
        request_id_a = "mm_" + "c" * 32
        runner = _runner_validate(runtime_parent, profile_file, "p1", "joba1111", 1, request_id_a)
        _worker_record_request(runtime_parent, work_a, 1, request_id_a)
        output_dir = Path(runner["output_dir"])
        artifact = output_dir / "mlu370-s4-fp16.magicmind"
        report["runner_job_a"] = {"process": runner, "request_dir": _snapshot(output_dir),
                                  "handoff_root": _snapshot(work_a / ".magicmind-runner")}
        if not (runner["has_pull_never"] and runner["has_user_mapping"]):
            raise AssertionError("runner command lost pull-never or user mapping")
        if _mode(output_dir) != "0770":
            raise AssertionError("request output dir is not 0770")
        writer = _container_write_artifact(output_dir)
        secured = _runner_secure_and_hash(runtime_parent, profile_file, artifact, work_root)
        if secured["record"]["sha256"] != writer["sha256"]:
            raise AssertionError("runner artifact digest differs from mapped writer")
        if _mode(artifact) != "0640":
            raise AssertionError("artifact mode is not 0640")
        if _snapshot(artifact)["uid"] != runner_uid or _snapshot(artifact)["gid"] != caller_gid:
            raise AssertionError("artifact ownership does not match mapped UID/GID")
        received = _worker_receive(work_a, request_id_a, writer["sha256"])
        report["job_a_completed"] = {"container_mapped_write": writer,
                                     "runner_secured": secured, "worker_received": received,
                                     "final_output": _snapshot(Path(received["final_output"]))}

        # 5) Revoke job A exclusively; shared project traverse and job B survive.
        revoked_a = _worker_revoke(runtime_parent, profile_file, job_a["receipt"], work_a)
        report["job_a_revoked"] = {
            "result": revoked_a,
            "job_json_acl": _acl_entries(work_a.parent / "job.json"),
            "shared_ancestor_acl": _acl_entries(work_root / "projects" / "p1" / "deployment" / "jobs"),
            "job_b_work_acl": _acl_entries(work_b),
        }
        if f"group:{caller_gid}" in _acl_entries(work_a.parent / "job.json"):
            raise AssertionError("job A job.json ACL was not revoked")
        if _acl_entries(work_root / "projects" / "p1" / "deployment" / "jobs").get(f"group:{caller_gid}") != "--x":
            raise AssertionError("shared ancestor traverse was removed while sibling job needs it")
        if _acl_entries(work_b).get(f"group:{caller_gid}") != "--x":
            raise AssertionError("job B traverse grant was removed by job A cleanup")

        # 6) Interleaved job B still completes after job A exited.
        request_id_b = "mm_" + "d" * 32
        runner_b = _runner_validate(runtime_parent, profile_file, "p1", "jobb2222", 1, request_id_b)
        _worker_record_request(runtime_parent, work_b, 1, request_id_b)
        output_dir_b = Path(runner_b["output_dir"])
        writer_b = _container_write_artifact(output_dir_b)
        secured_b = _runner_secure_and_hash(runtime_parent, profile_file,
                                            output_dir_b / "mlu370-s4-fp16.magicmind", work_root)
        received_b = _worker_receive(work_b, request_id_b, writer_b["sha256"])
        revoked_b = _worker_revoke(runtime_parent, profile_file, job_b["receipt"], work_b)
        report["job_b_completed_after_a"] = {"runner": runner_b, "received": received_b,
                                             "revoked": revoked_b,
                                             "shared_ancestor_acl_after": _acl_entries(
                                                 work_root / "projects" / "p1" / "deployment")}

        # 7) Same job: old attempt cleanup while new attempt is active must keep
        #    the job-wide ACLs and only remove the old attempt's own anchor file.
        job_c_1 = _worker_prepare(runtime_parent, profile_file, "p1", "jobc3333", 1)
        job_c_2 = _worker_prepare(runtime_parent, profile_file, "p1", "jobc3333", 2)
        work_c = Path(job_c_2["work"])
        revoked_c1 = _worker_revoke(runtime_parent, profile_file, job_c_1["receipt"], work_c)
        c_job_file = work_c.parent / "job.json"
        c_anchor1 = work_root / "task_runtime" / "artifacts" / "jobc3333" / "execution-inputs" / "v1" / "attempt-1.json"
        c_anchor2 = c_anchor1.with_name("attempt-2.json")
        report["same_job_attempt_interleave"] = {
            "revoked_attempt1": revoked_c1,
            "job_json_acl_after": _acl_entries(c_job_file),
            "attempt1_anchor_acl_after": _acl_entries(c_anchor1),
            "attempt2_anchor_acl_after": _acl_entries(c_anchor2),
        }
        if f"group:{caller_gid}" not in _acl_entries(c_job_file):
            raise AssertionError("old attempt cleanup removed job-wide ACL needed by new attempt")
        if f"group:{caller_gid}" in _acl_entries(c_anchor1):
            raise AssertionError("old attempt anchor file ACL was not revoked")
        if _acl_entries(c_anchor2).get(f"group:{caller_gid}") != "r--":
            raise AssertionError("new attempt anchor lost group read after old attempt cleanup")
        expired = _runner_denied_error(runtime_parent, profile_file, "p1", "jobc3333", 1,
                                       "mm_" + "e" * 32)
        report["expired_attempt"] = expired
        if not expired.get("rejected") or expired.get("reason_code") != "MAGICMIND_TASK_AUTHORIZATION_REJECTED":
            raise AssertionError(f"expired attempt was not rejected: {expired}")
        job_c_file = work_root / "projects" / "p1" / "deployment" / "jobs" / "jobc3333" / "job.json"
        job_c = json.loads(job_c_file.read_text(encoding="utf-8"))
        job_c["status"] = "done"
        job_c_file.write_text(json.dumps(job_c), encoding="utf-8")
        os.chown(job_c_file, worker_uid, worker_gid)
        os.chmod(job_c_file, 0o640)
        terminal = _worker_prepare(runtime_parent, profile_file, "p1", "jobc3333", 2,
                                   write_job=False)
        report["terminal_rejected"] = terminal
        if terminal.get("ok") is not False or terminal.get("reason_code") != "MAGICMIND_TASK_AUTHORIZATION_REJECTED":
            raise AssertionError(f"terminal job was not refused: {terminal}")

        # 8) Unprepared sibling job path is unreadable to the runner.
        denied_probe = _worker_prepare(runtime_parent, profile_file, "p1", "jobd4444", 1,
                                       prepare_handoff=False, prepare_acl=False)
        # Note: jobd's preparation above still prepared nothing because prepare_acl=False;
        # however its own directories were created 0750 by Worker, so the runner must
        # be denied traversal.
        denied_error = _runner_denied_error(runtime_parent, profile_file, "p1", "jobd4444", 1,
                                            "mm_" + "f" * 32)
        report["unprepared_isolation"] = {"work": _snapshot(Path(denied_probe["work"])),
                                          "runner_probe": denied_error}
        if not denied_error.get("rejected") or denied_error.get("reason_code") != "MAGICMIND_PATH_REJECTED":
            raise AssertionError(f"unprepared task path was not denied: {denied_error}")

        all_paths = [p for p in base.rglob("*") if p.exists()]
        world_writable = [str(p) for p in all_paths if stat.S_IMODE(p.lstat().st_mode) & 0o002]
        report["world_writable_paths"] = world_writable
        if world_writable:
            report["no_0777_contract"] = False
            raise AssertionError(f"world-writable paths present: {world_writable}")

        if args.with_preflight:
            if args.provision_test_accounts:
                created_accounts = _provision_accounts(worker_uid, worker_gid, runner_uid,
                                                       caller_gid, docker_gid)
            preflight = _run_preflight(worker_uid, worker_gid, runner_uid, caller_gid, docker_gid)
            report["preflight"] = preflight
            if not preflight.get("report", {}).get("ok") or preflight.get("returncode") != 0:
                raise AssertionError("real Linux preflight did not pass")
        report["ok"] = True
    except Exception as error:  # noqa: BLE001 - report concrete verification failure
        report["ok"] = False
        report["error"] = f"{type(error).__name__}: {error}"
    finally:
        _cleanup_accounts(created_accounts)
        shutil.rmtree(base, ignore_errors=True)
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.report:
        report_path = Path(args.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(text, encoding="utf-8")
    print(text)
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
