#!/usr/bin/env python3
"""Real-Linux verification for the controlled MagicMind directory handoff.

Run as root inside an isolated disposable Linux VM/WSL instance only.  It
creates a small temporary task tree, impersonates the Worker, runner service
and container numeric identities with real uid/gid/groups, exercises the
existing Worker handoff-root preparation and runner output/ownership helpers,
verifies the 0770/0640 contract and fail-closed denial before any executor,
and optionally runs the existing read-only preflight against an isolated
root-owned installation tree.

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


def _copy_runtime_package(root: Path) -> Path:
    package = root / "platform_core"
    package.mkdir(parents=True, exist_ok=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    for name in ("cambricon_container.py", "cambricon_runner.py", "cambricon_runtime.py"):
        shutil.copy2(REPO / "platform_core" / name, package / name)
    for path in [root, package, *package.iterdir()]:
        os.chmod(path, 0o755 if path.is_dir() else 0o644)
    return root


def _mode(path: Path) -> str:
    return f"{stat.S_IMODE(path.stat().st_mode):04o}"


def _snapshot(path: Path) -> dict:
    info = path.stat()
    return {
        "path": str(path),
        "uid": info.st_uid,
        "gid": info.st_gid,
        "mode": _mode(path),
    }


def _run_as(uid: int, gid: int, groups: list[int], code: str, *, env: dict | None = None):
    def demote():
        os.setgroups(groups)
        os.setgid(gid)
        os.setuid(uid)

    child_env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                 "PYTHONDONTWRITEBYTECODE": "1"}
    if env:
        child_env.update(env)
    return subprocess.run(
        [sys.executable, "-c", code],
        preexec_fn=demote, capture_output=True, text=True, env=child_env,
    )


def _worker_create_task(runtime_parent: Path, work_root: Path, job_id: str, *,
                        prepare_handoff: bool) -> dict:
    work_root = work_root.resolve()
    code = f"""
import json, sys
from pathlib import Path
sys.path.insert(0, {str(runtime_parent)!r})
from platform_core import cambricon_runtime as runtime
from platform_core import cambricon_container as cc
root = Path({str(work_root)!r})
job_id = {job_id!r}
project_id = 'p1'
task_id = job_id
work = root / 'projects' / project_id / 'deployment' / 'jobs' / job_id / 'work'
work.mkdir(parents=True, exist_ok=True)
job_dir = work.parent
(job_dir / 'job.json').write_text(json.dumps({{
    'id': job_id, 'project_id': project_id, 'task_id': task_id,
    'target': 'cambricon', 'status': 'running',
}}), encoding='utf-8')
(work / 'magicmind-input.onnx').write_bytes(b'isolated-fake-onnx')
anchor_dir = root / 'task_runtime' / 'artifacts' / task_id / 'execution-inputs' / 'v1'
anchor_dir.mkdir(parents=True, exist_ok=True)
(anchor_dir / 'attempt-1.json').write_text(json.dumps({{
    'schema': cc.EXECUTION_AUTHORIZATION_SCHEMA,
    'task_id': task_id, 'project_id': project_id, 'job_id': job_id,
    'attempt': 1, 'target': 'cambricon', 'task_kind': 'MODEL_CONVERSION',
    'job_dir': str(job_dir.resolve()), 'work_dir': str(work.resolve()),
}}), encoding='utf-8')
if {bool(prepare_handoff)}:
    runtime._prepare_worker_handoff_root(work)
print(json.dumps({{'pid': __import__('os').getpid(), 'work': str(work),
                   'uid': __import__('os').geteuid(), 'gid': __import__('os').getegid(),
                   'groups': __import__('os').getgroups()}}))
"""
    result = _run_as(2000, 2002, [2002], code)
    if result.returncode != 0:
        raise RuntimeError(f"Worker process failed: {result.stderr.strip()}")
    return json.loads(result.stdout.strip().splitlines()[-1])


def _runner_validate_and_prepare(runtime_parent: Path, profile_path: Path, job_id: str,
                                 request_id: str, *, denied: bool = False) -> dict:
    code = f"""
import json, sys
from pathlib import Path
sys.path.insert(0, {str(runtime_parent)!r})
from platform_core import cambricon_container as cc
from platform_core import cambricon_runner as cr
profile = cc.load_profile({str(profile_path)!r})
root = Path(profile['work_root'])
job_id = {job_id!r}
project_id = 'p1'
work = root / 'projects' / project_id / 'deployment' / 'jobs' / job_id / 'work'
request_id = {request_id!r}
input_rel = (work / 'magicmind-input.onnx').relative_to(root).as_posix()
output_rel = (work / '.magicmind-runner' / request_id / 'mlu370-s4-fp16.mm_model').relative_to(root).as_posix()
request = cc.build_request(action='build', profile=profile, request_id=request_id,
    project_id=project_id, job_id=job_id, task_id=job_id, attempt=1,
    input_rel=input_rel, output_rel=output_rel,
    timeout_seconds=min(30, profile['limits']['timeout_seconds']))
if {bool(denied)}:
    called = []
    def executor(*args, **kwargs):
        called.append(True)
        return 0, '', ''
    response = cr.execute_request(
        request, profile, caller_uid=2000, allowed_uids={{2000}},
        skip_image_verify=True, executor=executor,
    )
    print(json.dumps({{'response': response, 'executor_called': bool(called),
                       'output_dir_exists': (work / '.magicmind-runner' / request_id).exists()}}))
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
    if result.returncode != 0:
        raise RuntimeError(f"Runner process failed: {result.stderr.strip()}")
    return json.loads(result.stdout.strip().splitlines()[-1])


def _container_write_artifact(output_dir: Path) -> dict:
    code = f"""
import hashlib, json, os
from pathlib import Path
path = Path({str(output_dir)!r}) / 'mlu370-s4-fp16.mm_model'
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
runner_output = root / {request_id!r} / 'mlu370-s4-fp16.mm_model'
final_output = Path({str(work)!r}) / 'mlu370-s4-fp16.mm_model'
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
    result = _run_as(2000, 2002, [2002], code)
    if result.returncode != 0:
        raise RuntimeError(f"Worker receive failed: {result.stderr.strip()}")
    return json.loads(result.stdout.strip().splitlines()[-1])


def _provision_accounts(worker_uid: int, runner_uid: int, caller_gid: int,
                        docker_gid: int) -> list[str]:
    for name in ("magicmind-runner", "vipuser"):
        try:
            pwd.getpwnam(name)
        except KeyError:
            continue
        raise RuntimeError(f"test account already exists: {name}")
    for gid, expected in ((caller_gid, "magicmind-callers"), (docker_gid, "magicmind-docker")):
        try:
            existing = grp.getgrgid(gid)
        except KeyError:
            continue
        raise RuntimeError(f"test GID already belongs to {existing.gr_name}: {gid}")
    created = []
    try:
        subprocess.run(["groupadd", "--gid", str(caller_gid), "magicmind-callers"], check=True)
        created.append(("group", "magicmind-callers"))
        subprocess.run(["groupadd", "--gid", str(docker_gid), "magicmind-docker"], check=True)
        created.append(("group", "magicmind-docker"))
        subprocess.run(["useradd", "--uid", str(worker_uid), "--gid", "magicmind-callers",
                        "--no-create-home", "--shell", "/usr/sbin/nologin", "vipuser"], check=True)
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


def _run_preflight(worker_uid: int, runner_uid: int, caller_gid: int, docker_gid: int) -> dict:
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
        os.chown(work_root, worker_uid, caller_gid)
        os.chmod(work_root, 0o2770)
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
            template.replace("--allowed-uid 1001", f"--allowed-uid {worker_uid}"),
            encoding="utf-8",
        )
        os.chmod(unit, 0o644)
        command = [
            sys.executable, "-s", str(REPO / "tools" / "cambricon_runner_preflight.py"),
            "--profile", str(profile_file),
            "--runner-script", str(package / "cambricon_runner.py"),
            "--runner-python", "/usr/bin/python3.10",
            "--unit-file", str(unit),
            "--runner-user", "magicmind-runner", "--worker-user", "vipuser",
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
    worker_uid, worker_gid = 2000, 2002
    runner_uid, runner_gid = 2001, 2002
    docker_gid = 2003
    created_accounts = []
    base = Path(tempfile.mkdtemp(prefix="mm-linux-handoff-", dir="/tmp"))
    report = {
        "schema": "cambricon-linux-handoff-verification-v1",
        "platform": sys.platform,
        "kernel": os.uname().release,
        "python": sys.version.split()[0],
        "identities": {
            "worker": {"uid": worker_uid, "gid": worker_gid, "supplementary_gids": [2002]},
            "runner_service": {"uid": runner_uid, "gid": runner_gid,
                               "supplementary_gids": [2002, docker_gid]},
            "container_mapped": {"uid": runner_uid, "gid": runner_gid, "supplementary_gids": []},
        },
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
        from platform_core import cambricon_container as cc
        from platform_core import cambricon_runner as cr
        work_root = base / "data"
        work_root.mkdir()
        os.chown(work_root, worker_uid, runner_gid)
        os.chmod(work_root, 0o2770)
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
            "container_user": f"{runner_uid}:{runner_gid}",
            "limits": {"timeout_seconds": 30, "cpu": 1, "memory_mb": 1024, "pids": 64,
                       "disk_mb": 1024},
            "device_policy": {"mode": "none"},
            "docker_binary": "/usr/bin/true", "docker_socket": str(base / "run" / "docker.sock"),
            "runner_socket_gid": runner_gid, "docker_socket_gid": docker_gid,
        }
        profile_file.write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8")
        os.chmod(profile_file, 0o644)
        loaded = cc.load_profile(str(profile_file))
        report["profile_validated"] = {
            "container_user": loaded["container_user"],
            "runner_socket_gid": loaded["runner_socket_gid"],
            "docker_socket_gid": loaded["docker_socket_gid"],
        }

        job_id = "job12345"
        worker = _worker_create_task(runtime_parent, work_root, job_id, prepare_handoff=True)
        work = Path(worker["work"])
        runner_root = work / ".magicmind-runner"
        report["worker_directory_creation"] = {
            "process": worker,
            "parents": [_snapshot(work_root),
                        _snapshot(work_root / "projects"),
                        _snapshot(work_root / "projects" / "p1"),
                        _snapshot(work_root / "projects" / "p1" / "deployment"),
                        _snapshot(work_root / "projects" / "p1" / "deployment" / "jobs"),
                        _snapshot(work.parent), _snapshot(work), _snapshot(runner_root)],
        }
        if not (runner_root.is_dir() and _mode(runner_root) == "2770"):
            raise AssertionError("Worker handoff root is not 2770")

        request_id = "mm_" + "c" * 32
        runner = _runner_validate_and_prepare(runtime_parent, profile_file, job_id, request_id)
        output_dir = Path(runner["output_dir"])
        artifact = output_dir / "mlu370-s4-fp16.mm_model"
        report["runner_directory_creation"] = {
            "process": runner,
            "request_dir": _snapshot(output_dir),
            "parent_handoff_root": _snapshot(runner_root),
            "work_dir_unchanged": _snapshot(work),
        }
        if not (runner["has_pull_never"] and runner["has_user_mapping"]):
            raise AssertionError("runner command lost pull-never or user mapping")
        if _mode(output_dir) != "0770":
            raise AssertionError("request output dir is not 0770")
        if _mode(work) == "2777" or _mode(work) == "0777":
            raise AssertionError("task work directory was widened to 0777")

        writer = _container_write_artifact(output_dir)
        report["container_mapped_write"] = {"process": writer, "artifact_before": _snapshot(artifact)}
        secured = _runner_secure_and_hash(runtime_parent, profile_file, artifact, work_root)
        report["runner_ownership_hash"] = {**secured, "artifact_after": _snapshot(artifact)}
        if secured["record"]["sha256"] != writer["sha256"]:
            raise AssertionError("runner artifact digest differs from mapped writer")
        if _mode(artifact) != "0640":
            raise AssertionError("artifact mode is not 0640")
        if _snapshot(artifact)["uid"] != runner_uid or _snapshot(artifact)["gid"] != runner_gid:
            raise AssertionError("artifact ownership does not match mapped UID/GID")

        received = _worker_receive(work, request_id, writer["sha256"])
        final_output = Path(received["final_output"])
        report["worker_receive"] = {
            "process": received,
            "final_output": _snapshot(final_output),
            "request_dir_removed": not output_dir.exists(),
        }
        if final_output.read_bytes() != b"isolated-fake-mm-model":
            raise AssertionError("Worker received artifact bytes differ")

        denied_job = "job12346"
        denied_worker = _worker_create_task(runtime_parent, work_root, denied_job,
                                            prepare_handoff=False)
        denied_work = Path(denied_worker["work"])
        denied = _runner_validate_and_prepare(
            runtime_parent, profile_file, denied_job, "mm_" + "d" * 32, denied=True,
        )
        report["permission_denied_before_executor"] = {
            "work_dir": _snapshot(denied_work),
            "response": denied["response"],
            "executor_called": denied["executor_called"],
            "output_dir_exists": denied["output_dir_exists"],
        }
        if denied["executor_called"] or denied["output_dir_exists"]:
            raise AssertionError("denied permission reached executor or created output")
        if denied["response"].get("reason_code") != "MAGICMIND_OUTPUT_PERMISSION_REJECTED":
            raise AssertionError("permission denial reason code mismatch")

        all_paths = [p for p in base.rglob("*") if p.exists()]
        world_writable = [str(p) for p in all_paths if stat.S_IMODE(p.lstat().st_mode) & 0o002]
        report["world_writable_paths"] = world_writable
        if world_writable:
            report["no_0777_contract"] = False
            raise AssertionError(f"world-writable paths present: {world_writable}")

        if args.with_preflight:
            if args.provision_test_accounts:
                created_accounts = _provision_accounts(worker_uid, runner_uid, runner_gid, docker_gid)
            preflight = _run_preflight(worker_uid, runner_uid, runner_gid, docker_gid)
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
