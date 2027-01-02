import hashlib
import importlib.util
import json
import os
import shutil
import socket
import stat
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from platform_core import cambricon_runtime as mm
from platform_core import cambricon_container as cc
from platform_core import cambricon_runner as cr
from platform_core.deployment import conversion_tasks as ct
from platform_core.task_runtime import (
    ArtifactStore,
    FencedTaskRepository,
    TaskKind,
    TaskRecord,
    WorkerContext,
)


def _profile(tmp_path, **overrides):
    work_root = tmp_path
    entry = tmp_path / "entry.py"
    entry.write_text("# fixed magicmind entry\n", encoding="utf-8")
    docker_binary = tmp_path / "docker"
    docker_binary.write_text("#!/bin/sh\n", encoding="utf-8")
    raw = {
        "schema": cc.PROFILE_SCHEMA, "id": "mlu370-fixed", "image": "registry.local/magicmind:1.14.2",
        "image_digest": "sha256:" + "a" * 64,
        "container_python": "/opt/magicmind/bin/python", "python_version": "3.10.0",
        "sdk_version": "1.14.2", "board": "mlu370-s4", "arch": "mtp_372", "precision": "fp16",
        "runner_socket": str(tmp_path / "runner.sock"), "entry_script": str(entry),
        "work_root": str(work_root), "container_user": "1001:1002",
        "runner_socket_gid": 1002, "docker_socket_gid": 1003,
        "limits": {"timeout_seconds": 30, "cpu": 1, "memory_mb": 1024, "pids": 64, "disk_mb": 1024},
        "device_policy": {"mode": "none"},
        "docker_binary": str(docker_binary), "docker_socket": str(tmp_path / "docker.sock"),
    }
    raw.update(overrides)
    return cc.validate_profile(raw)


def _authorized_work(root, profile, *, project="p1", job="job12345", task="job12345",
                     attempt=2, job_extra=None, anchor_extra=None, write_job=True,
                     write_anchor=True, anchor_attempts=None):
    work = root / "projects" / project / "deployment" / "jobs" / job / "work"
    work.mkdir(parents=True, exist_ok=True)
    job_dir = work.parent
    job_data = {"id": job, "project_id": project, "target": "cambricon",
                "task_id": task, "status": "running"}
    if job_extra:
        for key, value in job_extra.items():
            if value is _MISSING:
                job_data.pop(key, None)
            else:
                job_data[key] = value
    if write_job:
        (job_dir / "job.json").write_text(json.dumps(job_data), encoding="utf-8")
    version_dir = root / "task_runtime" / "artifacts" / task / "execution-inputs" / "v1"
    version_dir.mkdir(parents=True, exist_ok=True)
    if write_anchor:
        attempts = anchor_attempts or [attempt]
        for anchor_attempt in attempts:
            anchor = {
                "schema": cc.EXECUTION_AUTHORIZATION_SCHEMA,
                "task_id": task, "project_id": project, "job_id": job,
                "attempt": anchor_attempt, "target": "cambricon",
                "task_kind": "MODEL_CONVERSION",
                "job_dir": job_dir.resolve().as_posix(),
                "work_dir": work.resolve().as_posix(),
            }
            if anchor_extra:
                for key, value in anchor_extra.items():
                    if value is _MISSING:
                        anchor.pop(key, None)
                    else:
                        anchor[key] = value
            (version_dir / f"attempt-{anchor_attempt}.json").write_text(
                json.dumps(anchor), encoding="utf-8")
    return work, job_dir, version_dir


_MISSING = object()


def _build_request(profile, work, root, *, project="p1", job="job12345", task="job12345",
                   attempt=2, action="build", input_name=None, request_id=None):
    request_id = request_id or ("mm_" + "a" * 32)
    input_name = input_name or ("magicmind-input.onnx" if action == "build" else "mlu370-s4-fp16.magicmind")
    input_file = work / input_name
    input_file.write_bytes(b"onnx-input" if action == "build" else b"mm-model")
    output_rel = (work / ".magicmind-runner" / request_id / "mlu370-s4-fp16.magicmind"
                  ).relative_to(root).as_posix()
    return cc.build_request(
        action=action, profile=profile, request_id=request_id,
        project_id=project, job_id=job, task_id=task, attempt=attempt,
        input_rel=input_file.relative_to(root).as_posix(), output_rel=output_rel,
    )


def _receipt(action="probe", *, profile_id=cc.PROFILE, version=mm.VERSION,
             fingerprint="b" * 64, python_version="3.10.0"):
    return (mm.SDK_RECEIPT + json.dumps({
        "profile": profile_id, "version": version, "fingerprint": fingerprint,
        "action": action, "container_mode": True, "python_version": python_version,
    }, ensure_ascii=False) + "\n")


def _response(request, *, status="OK", receipt=None, output_path=None, **extra):
    body = {
        "schema": cc.RUNNER_RESPONSE_SCHEMA, "protocol": cc.RUNNER_PROTOCOL,
        "request_id": request["request_id"], "action": request["action"],
        "status": status, "stdout": receipt or "",
        "observed": {"observed_image_digest": "sha256:" + "a" * 64,
                     "python_version": "3.10.0", "version": mm.VERSION,
                     "fingerprint": "b" * 64},
    }
    if output_path is not None:
        data = Path(output_path).read_bytes()
        body["output"] = {"name": Path(output_path).name,
                          "rel": request.get("output_rel", ""),
                          "sha256": hashlib.sha256(data).hexdigest(),
                          "size_bytes": len(data)}
    body.update(extra)
    return body


def test_container_profile_requires_immutable_digest_fixed_sdk_and_unprivileged(tmp_path):
    profile = _profile(tmp_path)
    assert profile["image_digest"] == "sha256:" + "a" * 64
    assert profile["device_policy"] == {"mode": "none"}
    with pytest.raises(cc.CambriconContainerError) as tagged:
        _profile(tmp_path, image_digest="sha256:short")
    assert tagged.value.reason_code == "MAGICMIND_IMAGE_IDENTITY_MISMATCH"
    with pytest.raises(cc.CambriconContainerError) as version:
        _profile(tmp_path, sdk_version="1.13.0")
    assert version.value.reason_code == "MAGICMIND_VERSION_MISMATCH"
    for board in ("mlu370", "mlu370-s8", "mlu370-x4", "mlu370-x8"):
        assert _profile(tmp_path, board=board)["board"] == board
        assert _profile(tmp_path, board=board)["arch"] == "mtp_372"
    with pytest.raises(cc.CambriconContainerError) as other_board:
        _profile(tmp_path, board="mlu590")
    assert other_board.value.reason_code == "MAGICMIND_VERSION_MISMATCH"
    with pytest.raises(cc.CambriconContainerError):
        _profile(tmp_path, device_policy={"mode": "privileged"})
    with pytest.raises(cc.CambriconContainerError):
        _profile(tmp_path, container_user="0:0")
    with pytest.raises(cc.CambriconContainerError) as missing_gid:
        _profile(tmp_path, runner_socket_gid=None)
    assert missing_gid.value.reason_code == "MAGICMIND_PROFILE_INVALID"
    with pytest.raises(cc.CambriconContainerError):
        _profile(tmp_path, docker_socket_gid=1002)
    with pytest.raises(cc.CambriconContainerError):
        _profile(tmp_path, container_user="1001:1003")
    with pytest.raises(cc.CambriconContainerError):
        _profile(tmp_path, image_digest="sha256:" + "a" * 64, extra_field="reject")
    with pytest.raises(cc.CambriconContainerError) as docker_missing:
        _profile(tmp_path, docker_binary="relative/docker")
    assert docker_missing.value.reason_code == "MAGICMIND_PROFILE_INVALID"
    with pytest.raises(cc.CambriconContainerError) as socket_missing:
        _profile(tmp_path, docker_socket="unix://relative/docker.sock")
    assert socket_missing.value.reason_code == "MAGICMIND_PROFILE_INVALID"


def test_runner_validates_caller_actions_paths_symlinks_and_builds_locked_command(tmp_path):
    profile = _profile(tmp_path)
    work, job_dir, _ = _authorized_work(tmp_path, profile, attempt=2)
    request = _build_request(profile, work, tmp_path, attempt=2)
    input_file = work / "magicmind-input.onnx"
    validated = cr.validate_request(request, profile, caller_uid=1000, allowed_uids={1000})
    assert validated["action"] == "build"
    assert validated["attempt"] == 2
    assert validated["caller_uid"] == 1000
    command = cr.build_docker_command(profile, request, validated)
    assert command[:4] == [profile["docker_binary"], "--host", f"unix://{profile['docker_socket']}", "run"]
    assert "run" in command and "--pull=never" in command
    joined = " ".join(command)
    assert "--network none" in joined and "--read-only" in joined
    assert "--cap-drop=ALL" in joined and "no-new-privileges:true" in joined
    mounts = [command[index + 1] for index, item in enumerate(command) if item == "--mount"]
    assert "--privileged" not in command
    assert all(profile["docker_socket"] not in mount for mount in mounts)
    assert "dst=/var/run/docker.sock" not in joined and "docker.sock" not in " ".join(mounts)
    assert "--user 1001:1002" in joined
    assert profile["image_digest"] in command
    assert "@" + profile["image_digest"] not in joined
    assert "dst=/work/input/magicmind-input.onnx,readonly" in joined
    assert "dst=/work/output" in joined
    assert "--mount" in joined and "secrets" not in joined.lower()

    auth = {"caller_uid": 1000, "allowed_uids": {1000}}
    with pytest.raises(cr.RunnerRejected) as caller:
        cr.validate_request(request, profile, caller_uid=1001, allowed_uids={1000})
    assert caller.value.reason_code == "MAGICMIND_CALLER_REJECTED"
    with pytest.raises(cr.RunnerRejected) as action:
        cr.validate_request({**request, "action": "shell"}, profile, **auth)
    assert action.value.reason_code == "MAGICMIND_ACTION_REJECTED"
    with pytest.raises(cr.RunnerRejected) as traversal:
        cr.validate_request({**request, "input_rel": "projects/p1/../../escape/onnx"}, profile, **auth)
    assert traversal.value.reason_code == "MAGICMIND_PATH_REJECTED"
    with pytest.raises(cr.RunnerRejected) as outside:
        cr.validate_request({**request, "output_rel": "projects/p1/deployment/jobs/job12345/work/../evil"}, profile, **auth)
    assert outside.value.reason_code == "MAGICMIND_PATH_REJECTED"
    with pytest.raises(cr.RunnerRejected) as wrong_job:
        cr.validate_request({**request, "project_id": "p2"}, profile, **auth)
    assert wrong_job.value.reason_code == "MAGICMIND_PATH_REJECTED"
    with pytest.raises(cr.RunnerRejected) as probe_paths:
        cr.validate_request({**request, "action": "probe", "attempt": 0}, profile, **auth)
    assert probe_paths.value.reason_code == "MAGICMIND_PATH_REJECTED"

    link = work / "linked.onnx"
    try:
        os.symlink(input_file, link)
    except (OSError, NotImplementedError):
        link = None
    if link is not None:
        with pytest.raises(cr.RunnerRejected) as symlink:
            cr.validate_request({**request, "input_rel": link.relative_to(tmp_path).as_posix()}, profile, **auth)
        assert symlink.value.reason_code in {"MAGICMIND_PATH_REJECTED", "MAGICMIND_SYMLINK_REJECTED"}


def test_runner_image_identity_and_execute_timeout_cancel_audit(tmp_path):
    profile = _profile(tmp_path)
    work, _, _ = _authorized_work(tmp_path, profile, attempt=1)
    request = _build_request(profile, work, tmp_path, attempt=1, request_id="mm_" + "b" * 32)
    audit = tmp_path / "audit.jsonl"
    auth = {"caller_uid": 1000, "allowed_uids": {1000}}

    class ImageOk:
        returncode = 0
        stdout = "sha256:" + "a" * 64 + "|[]\n"

    calls = []

    def executor(command, timeout, cancel_event):
        calls.append(command)
        output_dir = None
        for index, item in enumerate(command):
            if item == "--mount" and "dst=/work/output" in command[index + 1]:
                output_dir = Path(command[index + 1].split("src=", 1)[1].split(",", 1)[0])
        assert output_dir is not None
        (output_dir / "mlu370-s4-fp16.magicmind").write_bytes(b"built-model")
        return 0, _receipt("build"), ""

    ok = cr.execute_request(request, profile, **auth,
                            run_command=lambda cmd: ImageOk(), executor=executor,
                            audit_log=str(audit), skip_image_verify=False)
    assert ok["status"] == "OK"
    assert ok["output"]["sha256"] == hashlib.sha256(b"built-model").hexdigest()
    assert ok["observed"]["observed_image_digest"] == "sha256:" + "a" * 64
    assert len(calls) == 1
    assert json.loads(audit.read_text(encoding="utf-8").splitlines()[-1])["status"] == "OK"
    shutil.rmtree(work / ".magicmind-runner")

    class ImageBad:
        returncode = 0
        stdout = "sha256:" + "c" * 64 + "|[]\n"

    rejected = cr.execute_request(request, profile, **auth, run_command=lambda cmd: ImageBad(),
                                  executor=executor, skip_image_verify=False)
    assert rejected["status"] == "REJECTED"
    assert rejected["reason_code"] == "MAGICMIND_IMAGE_IDENTITY_MISMATCH"
    shutil.rmtree(work / ".magicmind-runner", ignore_errors=True)

    timed_out = cr.execute_request(
        request, profile, **auth, run_command=lambda cmd: ImageOk(),
        executor=lambda command, timeout, cancel: (_ for _ in ()).throw(TimeoutError("timeout")),
        audit_log=str(audit),
    )
    assert timed_out["status"] == "TIMED_OUT"
    assert timed_out["reason_code"] == "MAGICMIND_RUNNER_TIMEOUT"
    shutil.rmtree(work / ".magicmind-runner", ignore_errors=True)

    import threading
    cancel = threading.Event()
    cancel.set()
    cancelled = cr.execute_request(
        request, profile, **auth, run_command=lambda cmd: ImageOk(),
        executor=lambda command, timeout, event: (_ for _ in ()).throw(TimeoutError("cancel")),
        cancel_event=cancel, audit_log=str(audit),
    )
    assert cancelled["status"] == "CANCELLED"
    assert cancelled["reason_code"] == "MAGICMIND_RUNNER_CANCELLED"


def test_runner_client_validates_receipt_identity_and_atomically_adopts_output(tmp_path):
    profile = _profile(tmp_path)
    work = tmp_path / "projects" / "p1" / "deployment" / "jobs" / "job12345" / "work"
    work.mkdir(parents=True)
    (work.parent / "job.json").write_text(json.dumps({
        "id": "job12345", "project_id": "p1", "task_id": "job12345", "attempt": 1,
    }), encoding="utf-8")
    input_file = work / "magicmind-input.onnx"
    input_file.write_bytes(b"onnx-input")
    output_file = work / "mlu370-s4-fp16.magicmind"
    captured = []

    def transport(request):
        captured.append(request)
        assert request["action"] == "build"
        staged = tmp_path / request["output_rel"]
        staged.parent.mkdir(parents=True, exist_ok=True)
        staged.write_bytes(b"container-model")
        response = _response(request, receipt=_receipt("build"), output_path=staged)
        return response

    client = cc.ContainerRunnerClient(profile, transport=transport)
    facts = client.call(
        action="build", input_path=input_file, output_path=output_file,
        job_identity={"project_id": "p1", "job_id": "job12345", "task_id": "job12345", "attempt": 1},
    )
    assert output_file.read_bytes() == b"container-model"
    assert facts["mode"] == "container"
    assert facts["profile_id"] == profile["id"]
    assert facts["image_digest"] == profile["image_digest"]
    assert len(facts["fingerprint"]) == 64
    assert facts["artifact_sha256"] == hashlib.sha256(b"container-model").hexdigest()
    assert captured[0]["output_rel"].startswith("projects/p1/deployment/jobs/job12345/work/.magicmind-runner/mm_")

    def wrong_image(request):
        staged = tmp_path / request["output_rel"]
        staged.parent.mkdir(parents=True, exist_ok=True)
        staged.write_bytes(b"container-model")
        return _response(request, receipt=_receipt("build"), output_path=staged,
                         observed={"observed_image_digest": "sha256:" + "d" * 64,
                                   "python_version": "3.10.0", "version": mm.VERSION,
                                   "fingerprint": "b" * 64})

    output_file.unlink()
    with pytest.raises(cc.CambriconContainerError) as mismatch:
        cc.ContainerRunnerClient(profile, transport=wrong_image).call(
            action="build", input_path=input_file, output_path=output_file,
            job_identity={"project_id": "p1", "job_id": "job12345", "task_id": "job12345", "attempt": 1},
        )
    assert mismatch.value.reason_code == "MAGICMIND_IMAGE_IDENTITY_MISMATCH"
    assert not output_file.exists()


def test_runner_requires_explicit_nonempty_uid_allowlist_and_trusted_peer_uid(tmp_path):
    profile = _profile(tmp_path)
    probe = cc.build_request(
        action="probe", profile=profile, request_id="mm_caller_probe_0001",
        project_id="resource-probe", job_id="resource-probe", task_id="resource-probe", attempt=0,
    )
    for kwargs in (
        {"caller_uid": None, "allowed_uids": {1000}},
        {"caller_uid": 1000, "allowed_uids": None},
        {"caller_uid": 1000, "allowed_uids": set()},
        {"caller_uid": 1000, "allowed_uids": {"1000"}},
        {"caller_uid": True, "allowed_uids": {1000}},
        {"caller_uid": 1001, "allowed_uids": {1000}},
    ):
        with pytest.raises(cr.RunnerRejected) as rejected:
            cr.validate_request(probe, profile, **kwargs)
        assert rejected.value.reason_code == "MAGICMIND_CALLER_REJECTED"
    assert cr.validate_request(probe, profile, caller_uid=1000, allowed_uids={1000})["action"] == "probe"

    class ImageOk:
        returncode = 0
        stdout = "sha256:" + "a" * 64 + "|[]\n"

    calls = []
    ok = cr.execute_request(
        probe, profile, caller_uid=1000, allowed_uids={1000},
        run_command=lambda cmd: ImageOk(),
        executor=lambda command, timeout, cancel: calls.append(command) or (0, _receipt("probe"), ""),
        skip_image_verify=False,
    )
    assert ok["status"] == "OK" and ok["action"] == "probe"
    assert len(calls) == 1
    denied_calls = []
    denied = cr.execute_request(
        probe, profile, caller_uid=1001, allowed_uids={1000},
        run_command=lambda cmd: ImageOk(),
        executor=lambda command, timeout, cancel: denied_calls.append(command) or (0, _receipt("probe"), ""),
    )
    assert denied["status"] == "REJECTED"
    assert denied["reason_code"] == "MAGICMIND_CALLER_REJECTED"
    assert denied_calls == []


@pytest.mark.parametrize("action", ["probe", "build", "inspect"])
@pytest.mark.parametrize("caller_uid", [None, "1000", True, -1, 1001])
def test_runner_all_actions_reject_missing_or_unauthorized_caller_before_executor(
        tmp_path, action, caller_uid):
    profile = _profile(tmp_path)
    if action == "probe":
        request = cc.build_request(
            action="probe", profile=profile, request_id="mm_caller_action_0001",
            project_id="", job_id="", task_id="", attempt=0,
        )
    else:
        work, _, _ = _authorized_work(tmp_path, profile, attempt=2)
        request = _build_request(profile, work, tmp_path, action=action, attempt=2)
    calls = []
    response = cr.execute_request(
        request, profile, caller_uid=caller_uid, allowed_uids={1000},
        run_command=lambda cmd: (_ for _ in ()).throw(AssertionError("image verification must not run")),
        executor=lambda command, timeout, cancel: calls.append(command) or (
            0, _receipt(action), ""),
    )
    assert response["status"] == "REJECTED", response
    assert response["reason_code"] == "MAGICMIND_CALLER_REJECTED", response
    assert calls == []
    if action == "probe":
        assert not (tmp_path / "projects").exists()


def test_runner_cli_and_server_refuse_missing_or_invalid_uid_allowlist(tmp_path, monkeypatch, capsys):
    profile = _profile(tmp_path)
    with pytest.raises(SystemExit):
        cr.main(["--profile", str(tmp_path / "missing-profile.json")])
    assert "allowed-uid" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        cr.main(["--profile", str(tmp_path / "missing-profile.json"), "--allowed-uid", "-1"])
    capsys.readouterr()
    called = {}
    with monkeypatch.context() as cli_patch:
        cli_patch.setattr(cr, "load_profile", lambda path: profile)
        cli_patch.setattr(cr, "serve_unix_socket",
                          lambda path, prof, *, allowed_uids=None, **kwargs: called.update(
                              {"path": path, "allowed_uids": allowed_uids}))
        assert cr.main(["--profile", "ignored", "--allowed-uid", "1000", "--allowed-uid", "1001"]) == 0
    assert called["path"] == profile["runner_socket"]
    assert called["allowed_uids"] == {1000, 1001}

    socket_path = tmp_path / "refused.sock"
    for invalid in (None, set(), {"1000"}, {-1}):
        with pytest.raises(cr.RunnerRejected) as rejected:
            cr.serve_unix_socket(str(socket_path), profile, allowed_uids=invalid)
        assert rejected.value.reason_code == "MAGICMIND_CALLER_REJECTED"
        assert not socket_path.exists()


@pytest.mark.skipif(not sys.platform.startswith("linux") or not hasattr(socket, "SO_PEERCRED")
                    or not hasattr(socket, "AF_UNIX"), reason="Linux Unix Socket peer credentials required")
def test_linux_unix_socket_handshake_authorizes_trusted_peer_uid(tmp_path, monkeypatch):
    profile = _profile(tmp_path)
    socket_path = tmp_path / "real-runner.sock"
    monkeypatch.setattr(cr, "verify_image", lambda *args, **kwargs: profile["image_digest"])
    ready, stop, errors = threading.Event(), threading.Event(), []
    def serve():
        try:
            cr.serve_unix_socket(
                str(socket_path), profile, allowed_uids={os.getuid()},
                executor=lambda command, timeout, cancel: (0, _receipt("probe"), ""),
                ready_event=ready, stop_event=stop,
            )
        except Exception as error:  # noqa: BLE001 - surfaced by the assertion below
            errors.append(error)
    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        assert ready.wait(5)
        request = cc.build_request(
            action="probe", profile=profile, request_id="mm_socket_probe_0001",
            project_id="resource-probe", job_id="resource-probe",
            task_id="resource-probe", attempt=0,
        )
        response = cc.UnixSocketRunnerTransport(str(socket_path), timeout=5)(request)
        assert response["status"] == "OK" and response["action"] == "probe"
    finally:
        stop.set()
        thread.join(timeout=5)
    assert not errors


def _assert_rejected_before_executor(profile, request, expected_reason="MAGICMIND_TASK_AUTHORIZATION_REJECTED"):
    class ImageOk:
        returncode = 0
        stdout = "sha256:" + "a" * 64 + "|[]\n"

    calls = []
    response = cr.execute_request(
        request, profile, caller_uid=1000, allowed_uids={1000},
        run_command=lambda cmd: ImageOk(),
        executor=lambda command, timeout, cancel: calls.append(command) or (
            0, _receipt(request["action"]), ""),
    )
    assert response["status"] == "REJECTED", response
    assert response["reason_code"] == expected_reason, response
    assert calls == []
    return response


@pytest.mark.parametrize("action", ["build", "inspect"])
@pytest.mark.parametrize("case", [
    "missing_job", "unreadable_job", "missing_project", "missing_job_id",
    "wrong_project", "wrong_job", "wrong_target", "wrong_job_task", "wrong_job_attempt",
    "terminal_job", "missing_anchor", "unreadable_anchor", "missing_anchor_field",
    "wrong_anchor_schema", "wrong_anchor_project", "wrong_anchor_job", "wrong_anchor_task",
    "wrong_anchor_attempt", "wrong_anchor_work_dir", "missing_anchor_work_dir",
    "missing_anchor_job_dir", "stale_attempt",
])
def test_runner_build_inspect_require_current_authoritative_task_record(tmp_path, action, case):
    profile = _profile(tmp_path)
    kwargs = {}
    anchor_extra = None
    job_extra = None
    request_attempt = 2
    if case == "missing_job":
        kwargs["write_job"] = False
    elif case == "missing_project":
        job_extra = {"project_id": _MISSING}
    elif case == "missing_job_id":
        job_extra = {"id": _MISSING}
    elif case == "wrong_project":
        job_extra = {"project_id": "p2"}
    elif case == "wrong_job":
        job_extra = {"id": "job-other"}
    elif case == "wrong_target":
        job_extra = {"target": "sophon"}
    elif case == "wrong_job_task":
        job_extra = {"task_id": "task-other"}
    elif case == "wrong_job_attempt":
        job_extra = {"attempt": 1}
    elif case == "terminal_job":
        job_extra = {"status": "failed"}
    elif case == "missing_anchor":
        kwargs["write_anchor"] = False
    elif case == "missing_anchor_field":
        anchor_extra = {"project_id": _MISSING}
    elif case == "wrong_anchor_schema":
        anchor_extra = {"schema": "wrong"}
    elif case == "wrong_anchor_project":
        anchor_extra = {"project_id": "p2"}
    elif case == "wrong_anchor_job":
        anchor_extra = {"job_id": "job-other"}
    elif case == "wrong_anchor_task":
        anchor_extra = {"task_id": "task-other"}
    elif case == "wrong_anchor_attempt":
        anchor_extra = {"attempt": 1}
    elif case == "wrong_anchor_work_dir":
        anchor_extra = {"work_dir": (tmp_path / "projects" / "p1" / "deployment" / "jobs" / "job12345" / "other").as_posix()}
    elif case == "missing_anchor_work_dir":
        anchor_extra = {"work_dir": _MISSING}
    elif case == "missing_anchor_job_dir":
        anchor_extra = {"job_dir": _MISSING}
    elif case == "stale_attempt":
        kwargs["anchor_attempts"] = [1, 2]
        request_attempt = 1
    work, job_dir, version_dir = _authorized_work(
        tmp_path, profile, attempt=2, job_extra=job_extra,
        anchor_extra=anchor_extra, **kwargs,
    )
    if case == "unreadable_job":
        (job_dir / "job.json").write_text("{not-json", encoding="utf-8")
    if case == "unreadable_anchor":
        (version_dir / "attempt-2.json").write_text("{not-json", encoding="utf-8")
    request = _build_request(profile, work, tmp_path, attempt=request_attempt, action=action)
    _assert_rejected_before_executor(profile, request)


@pytest.mark.parametrize("action", ["build", "inspect"])
def test_runner_build_and_inspect_accept_current_task_and_jar_missing_task_attempt_filled_by_anchor(tmp_path, action):
    profile = _profile(tmp_path)
    work, _, _ = _authorized_work(
        tmp_path, profile, attempt=2,
        job_extra={"task_id": _MISSING, "attempt": _MISSING},
    )
    request = _build_request(profile, work, tmp_path, attempt=2, action=action)
    validated = cr.validate_request(request, profile, caller_uid=1000, allowed_uids={1000})
    assert validated["action"] == action
    assert validated["attempt"] == 2
    assert validated["task_id"] == "job12345"

    class ImageOk:
        returncode = 0
        stdout = "sha256:" + "a" * 64 + "|[]\n"

    def executor(command, timeout, cancel):
        if action == "build":
            output_dir = None
            for index, item in enumerate(command):
                if item == "--mount" and "dst=/work/output" in command[index + 1]:
                    output_dir = Path(command[index + 1].split("src=", 1)[1].split(",", 1)[0])
            assert output_dir is not None
            (output_dir / "mlu370-s4-fp16.magicmind").write_bytes(b"built-model")
        return 0, _receipt(action), ""

    result = cr.execute_request(
        request, profile, caller_uid=1000, allowed_uids={1000},
        run_command=lambda cmd: ImageOk(), executor=executor,
    )
    assert result["status"] == "OK", result


@pytest.mark.parametrize("action", ["build", "inspect"])
def test_runner_build_and_inspect_reject_complete_job_without_attempt_proof_dir(tmp_path, action):
    profile = _profile(tmp_path)
    work, _, version_dir = _authorized_work(
        tmp_path, profile, attempt=2, write_anchor=False,
        job_extra={"attempt": 2},
    )
    shutil.rmtree(version_dir)
    request = _build_request(profile, work, tmp_path, attempt=2, action=action)
    _assert_rejected_before_executor(profile, request)


def test_trusted_worker_entry_publishes_attempt_authorization_accepted_by_runner(tmp_path, monkeypatch):
    profile = _profile(tmp_path)
    task_id = job_id = "job12345"
    job_dir = tmp_path / "projects" / "p1" / "deployment" / "jobs" / job_id
    work = job_dir / "work"
    work.mkdir(parents=True)
    (job_dir / "job.json").write_text(json.dumps({
        "id": job_id, "project_id": "p1", "target": "cambricon", "status": "running",
    }), encoding="utf-8")
    artifacts = ArtifactStore(tmp_path / "task_runtime" / "artifacts")
    repository = FencedTaskRepository(tmp_path / "task_runtime" / "tasks.sqlite3")
    repository.create(TaskRecord.new(
        task_id, "p1", TaskKind.MODEL_CONVERSION, "request.json", "conversion:magicmind-local",
    ))
    lease = repository.claim_next("worker-a", [TaskKind.MODEL_CONVERSION], set())
    assert lease is not None and lease.task.attempt >= 1
    attempt = lease.task.attempt
    context = WorkerContext(lease.task, lease, repository, artifacts)
    worker = job_dir / "worker.py"
    worker.write_text("print('fixture')", encoding="utf-8")
    artifacts.atomic_write_json(task_id, "request.json", {
        "job_dir": str(job_dir), "worker_path": str(worker), "python_path": sys.executable,
        "target": "cambricon",
    })
    commands = []
    def stop_launch(command, **kwargs):
        commands.append(command)
        raise RuntimeError("fixture stop before process spawn")
    monkeypatch.setattr(ct, "launch_process", stop_launch)
    with pytest.raises(RuntimeError, match="fixture stop"):
        ct.run_conversion(context)
    assert "--conversion-attempt" in commands[0]
    assert commands[0][commands[0].index("--conversion-attempt") + 1] == str(attempt)
    anchor_path = tmp_path / "task_runtime" / "artifacts" / task_id / "execution-inputs" / "v1" / f"attempt-{attempt}.json"
    assert anchor_path.is_file()
    anchor = json.loads(anchor_path.read_text(encoding="utf-8"))
    assert anchor["task_id"] == task_id and anchor["project_id"] == "p1"
    assert anchor["job_id"] == job_id and anchor["attempt"] == attempt
    request = _build_request(profile, work, tmp_path, attempt=attempt)
    validated = cr.validate_request(request, profile, caller_uid=1000, allowed_uids={1000})
    assert validated["task_id"] == task_id and validated["attempt"] == attempt


def test_runner_peer_uid_reader_rejects_missing_or_invalid_credentials(monkeypatch):
    import struct

    fake_socket = SimpleNamespace(SO_PEERCRED=17, SOL_SOCKET=1)
    monkeypatch.setattr(cr, "socket", fake_socket)

    class Conn:
        def __init__(self, value=None, error=None):
            self.value = value
            self.error = error
        def getsockopt(self, level, option, size):
            if self.error is not None:
                raise self.error
            return self.value

    valid = struct.pack("3i", 4321, 1000, 1000)
    assert cr._peer_uid(Conn(valid)) == 1000
    for conn in (
        Conn(struct.pack("3i", 4321, -1, 1000)),
        Conn(struct.pack("3i", 0, 1000, 1000)),
        Conn(struct.pack("3i", 4321, 1000, -1)),
        Conn(b"short"),
        Conn(error=OSError("unsupported")),
    ):
        assert cr._peer_uid(conn) is None


def test_cambricon_runtime_keeps_native_and_binds_container_probe_build_inspect_identity(tmp_path, monkeypatch):
    profile = _profile(tmp_path)
    profile_file = tmp_path / "profile.json"
    raw_profile = _profile(tmp_path).copy()
    raw_profile.update(work_root=str(tmp_path), runner_socket=str(tmp_path / "runner.sock"),
                       entry_script=str(tmp_path / "entry.py"))
    profile_file.write_text(json.dumps(raw_profile), encoding="utf-8")
    monkeypatch.delenv(mm.CONFIG_ENV, raising=False)
    monkeypatch.delenv("MC_MAGICMIND_PYTHON", raising=False)
    # Missing registration is explicit rather than an opaque load failure.
    monkeypatch.delenv(mm.CONTAINER_PROFILE_ENV, raising=False)
    missing = mm.probe_toolchain()
    assert missing["available"] is False and missing["reason_code"] == "MAGICMIND_NOT_REGISTERED"
    assert "请由管理员登记" in missing["error"]

    monkeypatch.setenv(mm.CONTAINER_PROFILE_ENV, str(profile_file))
    monkeypatch.setenv("MC_MAGICMIND_PYTHON", "/usr/bin/python")
    conflict = mm.probe_toolchain()
    assert conflict["available"] is False and conflict["reason_code"] == "MAGICMIND_CONFIG_CONFLICT"
    monkeypatch.delenv("MC_MAGICMIND_PYTHON")

    calls = []
    state = {"fingerprint": "e" * 64}

    def transport(request):
        calls.append(request)
        action = request["action"]
        if state.get("unavailable"):
            raise cc.CambriconContainerError("runner unavailable", reason_code="MAGICMIND_RUNNER_UNAVAILABLE")
        receipt = _receipt(action, fingerprint=state["fingerprint"])
        response = {
            "schema": cc.RUNNER_RESPONSE_SCHEMA, "protocol": cc.RUNNER_PROTOCOL,
            "request_id": request["request_id"], "action": action, "status": "OK",
            "stdout": receipt,
            "observed": {"observed_image_digest": profile["image_digest"], "python_version": "3.10.0",
                         "version": mm.VERSION, "fingerprint": state["fingerprint"]},
        }
        if action == "inspect":
            response["receipt"] = {"deserialized": True}
        return response

    monkeypatch.setattr(cc, "UnixSocketRunnerTransport", lambda socket_path: transport)
    probe = mm.probe_toolchain()
    assert probe["available"] is True and probe["mode"] == "container"
    assert probe["profile_id"] == profile["id"]
    assert probe["fingerprint"] == probe["execution_identity_digest"]
    resource = mm.probe_local_resource({"id": "mm", "kind": "cambricon", "mode": "local"},
                                       lambda: "2026-12-30T00:00:00Z")
    assert resource["status"] == "ready"
    assert resource["execution_identity"]["hardware_verification"] == "HARDWARE_PENDING"
    assert mm.has_compatible_evidence(resource)
    verified = mm.verify_probe(resource)
    assert verified["fingerprint"] == probe["fingerprint"]
    assert calls[0]["project_id"] == "resource-probe"

    state["fingerprint"] = "f" * 64
    with pytest.raises(cc.CambriconContainerError) as changed:
        mm.verify_probe(resource)
    assert changed.value.reason_code == "MAGICMIND_IDENTITY_CHANGED"

    state.update(fingerprint="e" * 64, unavailable=True)
    unavailable = mm.probe_toolchain()
    assert unavailable["available"] is False and unavailable["reason_code"] == "MAGICMIND_RUNNER_UNAVAILABLE"
    assert unavailable["solution"]

    state["unavailable"] = False
    # container compile_model binds build and inspect to the saved identity and job identity
    monkeypatch.setattr(mm, "prepare_compiler_input", lambda *args, **kwargs: {"policy": "fixture"})
    compiled_calls = []

    class FakeClient:
        def __init__(self, profile_value):
            self.profile = profile_value

        def call(self, *, action, input_path=None, output_path=None, job_identity=None,
                 timeout_seconds=None, request_log=None):
            compiled_calls.append((action, dict(job_identity or {}), timeout_seconds))
            assert self.profile["id"] == profile["id"]
            if action == "build":
                output_path.write_bytes(b"model-bytes")
                return {"action": "build", "fingerprint": probe["fingerprint"],
                        "artifact_sha256": hashlib.sha256(b"model-bytes").hexdigest()}
            return {"action": "inspect", "fingerprint": probe["fingerprint"],
                    "deserialized": True, "input_shape": mm.INPUT_SHAPE,
                    "output_shape": mm.OUTPUT_SHAPE, "runner_protocol": cc.RUNNER_PROTOCOL,
                    "interface_contract": mm.HALF_INTERFACE_CONTRACT,
                    "input_dtypes": ["float16"], "output_dtypes": ["float16"]}

    monkeypatch.setattr(cc, "ContainerRunnerClient", FakeClient)
    from platform_core import cambricon_permissions as cp
    monkeypatch.setattr(cp, "prepare_input_access", lambda *a, **k: {"status": "fixture"})
    monkeypatch.setattr(cp, "prepare_handoff_root",
                        lambda work, profile=None: work / ".magicmind-runner")
    work = tmp_path / "work"
    work.mkdir()
    source = tmp_path / "source.onnx"
    source.write_bytes(b"source")
    model, derivative, facts = mm.compile_model(
        source, work, resource, {}, lambda *a, **k: "",
        job_identity={"project_id": "p1", "job_id": "job12345", "task_id": "job12345", "attempt": 2},
    )
    assert model.read_bytes() == b"model-bytes"
    assert derivative == work / "magicmind-input.onnx"
    assert facts["execution_mode"] == "container"
    assert facts["execution_identity_digest"] == probe["fingerprint"]
    assert facts["hardware_verified"] is False
    assert [row[0] for row in compiled_calls] == ["build", "inspect"]
    assert all(row[1]["attempt"] == 2 for row in compiled_calls)
    # Neither build nor inspect passes an execution timeout to the container runner.
    assert all(row[2] is None for row in compiled_calls)


def test_cambricon_native_compile_model_has_no_execution_timeout(tmp_path, monkeypatch):
    profile = _profile(tmp_path)
    raw_profile = profile.copy()
    raw_profile.update(work_root=str(tmp_path), runner_socket=str(tmp_path / "runner.sock"),
                       entry_script=str(tmp_path / "entry.py"))
    profile_file = tmp_path / "profile.json"
    profile_file.write_text(json.dumps(raw_profile), encoding="utf-8")
    monkeypatch.delenv(mm.CONTAINER_PROFILE_ENV, raising=False)
    monkeypatch.delenv("MC_MAGICMIND_PYTHON", raising=False)
    monkeypatch.setattr(mm, "_execution_mode", lambda: "native_python")
    monkeypatch.setattr(mm, "configured_python", lambda: sys.executable)
    work = tmp_path / "work"
    work.mkdir()
    source = tmp_path / "source.onnx"
    source.write_bytes(b"source")

    def prepare(source_path, destination, **kwargs):
        destination.write_bytes(b"derivative-onnx")
        return {"policy": "fixture"}

    monkeypatch.setattr(mm, "prepare_compiler_input", prepare)
    seen = []

    def fake_run(command, stage, timeout):
        seen.append((stage, timeout))
        if "build" in command:
            (work / "mlu370-s4-fp16.magicmind").write_bytes(b"native-model")
            return mm.SDK_RECEIPT + json.dumps({
                "profile": mm.PROFILE, "version": mm.VERSION, "action": "build",
                "fingerprint": "f" * 64})
        return mm.SDK_RECEIPT + json.dumps({
            "profile": mm.PROFILE, "version": mm.VERSION, "action": "inspect",
            "fingerprint": "f" * 64, "deserialized": True,
            "interface_contract": mm.HALF_INTERFACE_CONTRACT,
            "input_dtypes": ["float16"], "output_dtypes": ["float16"],
            "input_shape": mm.INPUT_SHAPE, "output_shape": mm.OUTPUT_SHAPE,
            "input_names": ["images"], "output_names": ["output0"]})

    # Contract fallback shape requires the fallback output names/shapes to match.
    model, derivative, facts = mm.compile_model(
        source, work, {"cambricon_probe": {"fingerprint": "f" * 64}},
        {}, fake_run, job_identity={"project_id": "p1", "job_id": "job1",
                                  "task_id": "job1", "attempt": 1})
    assert model.read_bytes() == b"native-model"
    assert facts["execution_mode"] == "native_python"
    assert [stage for stage, _ in seen] == ["MagicMind 编译", "MagicMind 产物检查"]
    assert all(timeout is None for _, timeout in seen)


def _completed(stdout="", stderr="", returncode=0):
    return SimpleNamespace(stdout=stdout, stderr=stderr, returncode=returncode)


def test_runner_resolves_local_image_id_and_repo_digest_without_repository_at_image_id(tmp_path):
    profile = _profile(tmp_path)
    local_id = profile["image_digest"]
    calls = []

    def local_inspect(command):
        calls.append(command)
        return _completed(stdout=f"{local_id}|[]|[\"registry.local/magicmind:1.14.2\"]\n")

    resolved = cr.resolve_image(profile, run_command=local_inspect)
    assert str(resolved) == local_id
    assert resolved.image_id == local_id
    assert resolved.execution_reference == local_id
    assert resolved.repo_digests == ()
    assert calls[0] == [
        profile["docker_binary"], "--host", f"unix://{profile['docker_socket']}",
        "image", "inspect", "--format",
        "{{.Id}}|{{json .RepoDigests}}|{{json .RepoTags}}", profile["image"],
    ]
    work, _, _ = _authorized_work(tmp_path, profile, attempt=2)
    request = _build_request(profile, work, tmp_path, attempt=2)
    validated = cr.validate_request(request, profile, caller_uid=1000, allowed_uids={1000})
    command = cr.build_docker_command(profile, request, validated, resolved_image_id=resolved.execution_reference)
    assert command[command.index("run"):command.index("run") + 5] == ["run", "--pull=never", "--rm", "--name", command[command.index("--name") + 1]]
    assert local_id in command
    assert f"@{local_id}" not in " ".join(command)

    # A registered RepoDigest must be verified on this same daemon and resolves
    # to the actual local Image ID used for execution.
    repo_local_id = "sha256:" + "b" * 64
    repo_stdout = f"{repo_local_id}|[\"registry.local/magicmind@{local_id}\"]|[\"registry.local/magicmind:1.14.2\"]\n"
    repo = cr.resolve_image(profile, run_command=lambda cmd: _completed(stdout=repo_stdout))
    assert str(repo) == local_id
    assert repo.image_id == repo_local_id and repo.execution_reference == repo_local_id
    request2 = _build_request(profile, work, tmp_path, attempt=2, request_id="mm_" + "c" * 32)
    validated2 = cr.validate_request(request2, profile, caller_uid=1000, allowed_uids={1000})
    command = cr.build_docker_command(profile, request2, validated2, resolved_image_id=repo.execution_reference)
    assert repo_local_id in command
    assert f"registry.local/magicmind@{local_id}" not in command

    def mismatch(command):
        return _completed(stdout=f"{repo_local_id}|[]|[]\n")

    with pytest.raises(cr.RunnerRejected) as rejected:
        cr.resolve_image(profile, run_command=mismatch)
    assert rejected.value.reason_code == "MAGICMIND_IMAGE_IDENTITY_MISMATCH"
    with pytest.raises(cr.RunnerRejected) as malformed:
        cr.resolve_image(profile, run_command=lambda cmd: _completed(stdout="not-an-image-id|[]|[]\n"))
    assert malformed.value.reason_code == "MAGICMIND_IMAGE_IDENTITY_MISMATCH"


def test_runner_ignores_legacy_docker_override_and_uses_profile_endpoint(tmp_path):
    profile = _profile(tmp_path)
    probe = cc.build_request(
        action="probe", profile=profile, request_id="mm_endpoint_probe_0001",
        project_id="resource-probe", job_id="resource-probe", task_id="resource-probe", attempt=0,
    )
    commands = []
    result = cr.execute_request(
        probe, profile, caller_uid=1000, allowed_uids={1000}, docker_binary="untrusted-docker",
        run_command=lambda cmd: _completed(stdout=f"{profile['image_digest']}|[]|[]\n"),
        executor=lambda command, timeout, cancel: commands.append(command) or (0, _receipt("probe"), ""),
    )
    assert result["status"] == "OK"
    assert len(commands) == 1
    assert commands[0][:3] == [profile["docker_binary"], "--host", f"unix://{profile['docker_socket']}"]


def test_runner_image_identity_failure_rejects_before_executor(tmp_path):
    profile = _profile(tmp_path)
    probe = cc.build_request(
        action="probe", profile=profile, request_id="mm_identity_probe_0001",
        project_id="resource-probe", job_id="resource-probe", task_id="resource-probe", attempt=0,
    )
    calls = []
    response = cr.execute_request(
        probe, profile, caller_uid=1000, allowed_uids={1000},
        run_command=lambda cmd: _completed(stdout="sha256:" + "c" * 64 + "|[]|[]\n"),
        executor=lambda command, timeout, cancel: calls.append(command) or (0, _receipt("probe"), ""),
    )
    assert response["status"] == "REJECTED"
    assert response["reason_code"] == "MAGICMIND_IMAGE_IDENTITY_MISMATCH"
    assert calls == []


def test_runner_cleanup_uses_admin_endpoint_binds_request_and_verifies_absence(tmp_path):
    profile = _profile(tmp_path)
    profile_prefix = [profile["docker_binary"], "--host", f"unix://{profile['docker_socket']}"]
    request_id = "req12345678"
    commands = []
    replies = [
        _completed(stdout='{"magicmind.request":"req12345678","magicmind.profile":"mlu370-fixed"}|running|true\n'),
        _completed(stdout=request_id + "\n"),
        _completed(stderr="Error response from daemon: No such container: magicmind-" + request_id + "\n", returncode=1),
    ]

    def runner(command):
        commands.append(command)
        return replies.pop(0)

    result = cr.cleanup_container(profile, request_id, run_command=runner)
    assert result["status"] == "VERIFIED_STOPPED" and result["verified"] is True
    assert all(command[:3] == profile_prefix for command in commands)
    assert ["rm", "-f", "magicmind-" + request_id] == commands[1][3:]
    assert commands[0][3:5] == ["container", "inspect"]
    assert commands[0][-1] == "magicmind-" + request_id
    assert commands[2][3:5] == ["container", "inspect"]

    # Foreign container with same name but different labels is never removed.
    calls = []
    wrong = cr.cleanup_container(
        profile, request_id,
        run_command=lambda command: calls.append(command) or _completed(
            stdout='{"magicmind.request":"other-request","magicmind.profile":"mlu370-fixed"}|running|true\n'),
    )
    assert wrong["status"] == "IDENTITY_MISMATCH" and wrong["verified"] is False
    assert len(calls) == 1 and "container" in calls[0] and "inspect" in calls[0]

    absent = cr.cleanup_container(
        profile, request_id,
        run_command=lambda command: _completed(stderr="No such container\n", returncode=1),
    )
    assert absent["status"] == "ABSENT" and absent["verified"] is True
    unknown = cr.cleanup_container(
        profile, request_id,
        run_command=lambda command: _completed(stderr="Cannot connect to daemon\n", returncode=1),
    )
    assert unknown["status"] == "UNKNOWN" and unknown["verified"] is False


def test_runner_ignores_legacy_timeout_accepts_legacy_request_and_executes_past_it(tmp_path, monkeypatch):
    profile = _profile(tmp_path)
    work, _, _ = _authorized_work(tmp_path, profile, attempt=1)
    request = _build_request(profile, work, tmp_path, attempt=1, request_id="mm_" + "a" * 32)
    assert "timeout_seconds" not in request
    assert request["protocol"] == cc.RUNNER_PROTOCOL
    legacy = {**request, "timeout_seconds": 99}
    validated = cr.validate_request(legacy, profile, caller_uid=1000, allowed_uids={1000})
    assert validated["timeout"] is None  # legacy value never becomes a budget

    # Build/inspect pass timeout=None; a process outliving the old tiny
    # threshold still completes normally (no hidden deadline).
    returncode, stdout, stderr = cr._default_executor(
        [sys.executable, "-c", "import time; time.sleep(0.3); print('finished', flush=True)"],
        None, None,
    )
    assert returncode == 0 and "finished" in stdout and stderr == ""

    # Probe keeps its bounded budget: a stuck probe process is terminated and
    # the runner executor is freed for the next request.
    default_probe = cc.build_request(
        action="probe", profile=profile, request_id="mm_probe_default_0001",
        project_id="resource-probe", job_id="resource-probe",
        task_id="resource-probe", attempt=0,
    )
    # Legacy profile limits.timeout_seconds (30) does not set the probe budget.
    assert default_probe["timeout_seconds"] == cc.PROBE_TIMEOUT_SECONDS
    probe = cc.build_request(
        action="probe", profile=profile, request_id="mm_probe_timeout_0001",
        project_id="resource-probe", job_id="resource-probe",
        task_id="resource-probe", attempt=0, timeout_seconds=1,
    )
    validated_probe = cr.validate_request(probe, profile, caller_uid=1000, allowed_uids={1000})
    assert validated_probe["timeout"] == 1
    assert cc.PROBE_TIMEOUT_SECONDS >= validated_probe["timeout"]
    pid_file = tmp_path / "probe-child.pid"
    cleanup_calls = []
    monkeypatch.setattr(cr, "cleanup_container",
                        lambda prof, rid, *, run_command=None: cleanup_calls.append(rid) or {
                            "status": "VERIFIED_STOPPED", "verified": True})
    stuck_code = (
        "import os, time\n"
        f"open({str(pid_file)!r}, 'w').write(str(os.getpid()))\n"
        "time.sleep(10)\n"
    )
    with pytest.raises(cr._ExecutionTimeout) as stopped:
        cr._default_executor(
            [sys.executable, "-c", stuck_code], validated_probe["timeout"], None,
            profile=profile, request_id=probe["request_id"],
        )
    assert stopped.value.args[0] == "timeout"
    assert stopped.value.cleanup["status"] == "VERIFIED_STOPPED"
    assert cleanup_calls == [probe["request_id"]]
    import psutil
    dead_pid = int(pid_file.read_text(encoding="utf-8"))
    for _ in range(40):
        if not psutil.pid_exists(dead_pid):
            break
        time.sleep(0.05)
    assert not psutil.pid_exists(dead_pid)
    # Runner is released for the next bounded probe/command.
    code, output, _ = cr._default_executor(
        [sys.executable, "-c", "print('runner-free', flush=True)"],
        validated_probe["timeout"], None,
    )
    assert code == 0 and "runner-free" in output


def test_runner_client_rejects_old_protocol_runner_with_upgrade_required(tmp_path):
    profile = _profile(tmp_path)
    work = tmp_path / "projects" / "p1" / "deployment" / "jobs" / "job12345" / "work"
    work.mkdir(parents=True)
    (work.parent / "job.json").write_text(json.dumps({
        "id": "job12345", "project_id": "p1", "task_id": "job12345", "attempt": 1,
    }), encoding="utf-8")
    input_file = work / "magicmind-input.onnx"
    input_file.write_bytes(b"onnx-input")
    output_file = work / "mlu370-s4-fp16.magicmind"

    def old_runner_transport(request):
        assert "timeout_seconds" not in request
        return {
            "schema": cc.RUNNER_RESPONSE_SCHEMA, "protocol": "magicmind-runner-v1",
            "request_id": request["request_id"], "action": "build",
            "status": "REJECTED", "reason_code": "MAGICMIND_ACTION_REJECTED",
            "error": "受控 runner 请求超时不在允许范围内",
        }

    with pytest.raises(cc.CambriconContainerError) as error:
        cc.ContainerRunnerClient(profile, transport=old_runner_transport).call(
            action="build", input_path=input_file, output_path=output_file,
            job_identity={"project_id": "p1", "job_id": "job12345", "task_id": "job12345",
                          "attempt": 1})
    assert error.value.reason_code == "MAGICMIND_RUNNER_UPGRADE_REQUIRED"
    assert "同步" in error.value.solution and "magicmind-runner-v1" in str(error.value)


def test_runner_executor_streams_bounded_output_and_cancels_with_cleanup(tmp_path, monkeypatch):
    profile = _profile(tmp_path)
    monkeypatch.setenv("DOCKER_HOST", "tcp://inherited.invalid:2375")
    monkeypatch.setenv("DOCKER_CONTEXT", "inherited")
    assert "DOCKER_HOST" not in cr._docker_env() and "DOCKER_CONTEXT" not in cr._docker_env()
    # Large stdout/stderr must not block the child on pipe buffers and retention is bounded.
    code = ("import sys;"
            "sys.stdout.write('o'*1200000);sys.stdout.flush();"
            "sys.stderr.write('e'*1200000);sys.stderr.flush();"
            "sys.stdout.write('\\n__DONE__\\n');sys.stdout.flush()")
    returncode, stdout, stderr = cr._default_executor(
        [sys.executable, "-c", code], 10, None,
    )
    assert returncode == 0
    assert "__DONE__" in stdout and len(stdout) <= cr._MAX_CAPTURE_CHARS
    assert len(stderr) <= cr._MAX_CAPTURE_CHARS and set(stderr) == {"e"}

    cleanup_calls = []
    monkeypatch.setattr(cr, "cleanup_container",
                        lambda prof, rid, *, run_command=None: cleanup_calls.append((prof["id"], rid)) or {
                            "status": "VERIFIED_STOPPED", "verified": True})
    cancel = threading.Event()
    threading.Timer(0.2, cancel.set).start()
    with pytest.raises(cr._ExecutionTimeout) as stopped:
        cr._default_executor([sys.executable, "-c", "import time; time.sleep(30)"], 5, cancel,
                             profile=profile, request_id="req12345678")
    assert stopped.value.cleanup["status"] == "VERIFIED_STOPPED" and stopped.value.cleanup["verified"] is True
    assert cleanup_calls == [("mlu370-fixed", "req12345678")]


def _fake_stat(uid=1001, gid=1002, mode=0o40770, file_mode=None):
    if file_mode is not None:
        mode = stat.S_IFREG | file_mode
    return SimpleNamespace(st_uid=uid, st_gid=gid, st_mode=mode)


def test_runner_prepares_mapped_output_directories_without_world_write(tmp_path, monkeypatch):
    profile = _profile(tmp_path)
    work, _, _ = _authorized_work(tmp_path, profile, attempt=2)
    request = _build_request(profile, work, tmp_path, attempt=2)
    validated = cr.validate_request(request, profile, caller_uid=1000, allowed_uids={1000})
    calls = []
    monkeypatch.setattr(cr, "_posix_output_permissions_enforced", lambda: True)
    monkeypatch.setattr(cr.os, "geteuid", lambda: 1001, raising=False)
    monkeypatch.setattr(cr.os, "chown", lambda *args, **kwargs: calls.append(("chown", args)), raising=False)
    monkeypatch.setattr(cr.os, "chmod", lambda path, mode: calls.append(("chmod", path.name, mode)))
    monkeypatch.setattr(cr, "_stat_identity", lambda path: _fake_stat())
    command = cr.build_docker_command(profile, request, validated, resolved_image_id=profile["image_digest"])
    output_index = next(index for index, item in enumerate(command)
                        if item == "--mount" and "dst=/work/output" in command[index + 1])
    mount_value = command[output_index + 1]
    output_dir = Path(mount_value.split("src=", 1)[1].split(",", 1)[0])
    runner_root = output_dir.parent
    assert output_dir.is_dir() and output_dir != work
    assert output_dir.is_relative_to(work.resolve())
    assert output_dir != (work / ".magicmind-runner").resolve()
    assert runner_root.name == ".magicmind-runner"
    assert ("chown", (runner_root, 1001, 1002)) in calls
    assert ("chown", (output_dir, 1001, 1002)) in calls
    assert ("chmod", runner_root.name, 0o770) in calls
    assert ("chmod", output_dir.name, 0o770) in calls
    assert all(mode != 0o777 for kind, *rest in calls if kind == "chmod" for mode in rest)


def test_runner_accepts_worker_owned_shared_handoff_root_without_chown(tmp_path, monkeypatch):
    profile = _profile(tmp_path)
    work, _, _ = _authorized_work(tmp_path, profile, attempt=2)
    request = _build_request(profile, work, tmp_path, attempt=2)
    validated = cr.validate_request(request, profile, caller_uid=1000, allowed_uids={1000})
    runner_root = work / ".magicmind-runner"
    runner_root.mkdir(mode=0o2770)
    calls = []
    monkeypatch.setattr(cr, "_posix_output_permissions_enforced", lambda: True)
    monkeypatch.setattr(cr.os, "geteuid", lambda: 1001, raising=False)
    monkeypatch.setattr(cr.os, "getegid", lambda: 1002, raising=False)
    monkeypatch.setattr(cr.os, "getgroups", lambda: [1002, 1003], raising=False)

    def fake_stat(path):
        if Path(path).resolve() == runner_root.resolve():
            return _fake_stat(uid=1000, gid=1002, mode=stat.S_IFDIR | 0o2770)
        return _fake_stat(uid=1001, gid=1002, mode=stat.S_IFDIR | 0o770)

    monkeypatch.setattr(cr, "_stat_identity", fake_stat)
    monkeypatch.setattr(cr.os, "chown", lambda *args: calls.append(("chown", args)), raising=False)
    monkeypatch.setattr(cr.os, "chmod", lambda *args: calls.append(("chmod", args)), raising=False)
    command = cr.build_docker_command(profile, request, validated, resolved_image_id=profile["image_digest"])
    output_index = next(index for index, item in enumerate(command)
                        if item == "--mount" and "dst=/work/output" in command[index + 1])
    output_dir = Path(command[output_index + 1].split("src=", 1)[1].split(",", 1)[0])
    assert output_dir.is_dir()
    assert not any(kind == "chown" and Path(args[0]).resolve() == runner_root.resolve()
                   for kind, args in calls)
    assert ("chmod", (output_dir, 0o770)) in calls


def test_runner_rejects_invalid_worker_handoff_root_before_executor(tmp_path, monkeypatch):
    profile = _profile(tmp_path)
    work, _, _ = _authorized_work(tmp_path, profile, attempt=2)
    request = _build_request(profile, work, tmp_path, attempt=2)
    validated = cr.validate_request(request, profile, caller_uid=1000, allowed_uids={1000})
    runner_root = work / ".magicmind-runner"
    runner_root.mkdir()
    monkeypatch.setattr(cr, "_posix_output_permissions_enforced", lambda: True)
    monkeypatch.setattr(cr.os, "geteuid", lambda: 1001, raising=False)
    monkeypatch.setattr(cr.os, "getegid", lambda: 1002, raising=False)
    monkeypatch.setattr(cr.os, "getgroups", lambda: [1002], raising=False)
    monkeypatch.setattr(cr, "_stat_identity", lambda path: _fake_stat(
        uid=1000, gid=1002, mode=stat.S_IFDIR | 0o2755))
    with pytest.raises(cr.RunnerRejected) as rejected:
        cr.build_docker_command(profile, request, validated,
                                resolved_image_id=profile["image_digest"])
    assert rejected.value.reason_code == "MAGICMIND_OUTPUT_PERMISSION_REJECTED"
    assert not (runner_root / request["request_id"]).exists()


def test_worker_handoff_root_preparation_rejects_symlink(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    root = work / ".magicmind-runner"
    root.mkdir()
    probe = work / ".magicmind-runner-probe"
    if not hasattr(os, "symlink"):
        pytest.skip("symlink not available")
    try:
        os.symlink(probe, root / "link")
    except OSError:
        pytest.skip("symlink permission unavailable")
    assert root.is_dir()
    # The Worker helper must reject a symlinked handoff root instead of following it.
    outside = tmp_path / "outside"
    outside.mkdir()
    bad_work = tmp_path / "bad-work"
    bad_work.mkdir()
    try:
        os.symlink(outside, bad_work / ".magicmind-runner", target_is_directory=True)
    except OSError:
        pytest.skip("symlink permission unavailable")
    from platform_core import cambricon_runtime as runtime
    with pytest.raises(ValueError):
        runtime._prepare_worker_handoff_root(bad_work)


def test_runner_rejects_output_permission_mismatch_before_executor(tmp_path, monkeypatch):
    profile = _profile(tmp_path)
    work, _, _ = _authorized_work(tmp_path, profile, attempt=2)
    request = _build_request(profile, work, tmp_path, attempt=2)
    executor_called = []
    monkeypatch.setattr(cr, "_posix_output_permissions_enforced", lambda: True)
    monkeypatch.setattr(cr.os, "geteuid", lambda: 2000, raising=False)
    result = cr.execute_request(
        request, profile, caller_uid=1000, allowed_uids={1000}, skip_image_verify=True,
        executor=lambda *args: executor_called.append(args) or (0, _receipt("build"), ""),
    )
    assert result["status"] == "REJECTED"
    assert result["reason_code"] == "MAGICMIND_OUTPUT_PERMISSION_REJECTED"
    assert executor_called == []


def test_runner_rejects_os_chown_failure_before_executor(tmp_path, monkeypatch):
    profile = _profile(tmp_path)
    work, _, _ = _authorized_work(tmp_path, profile, attempt=2)
    request = _build_request(profile, work, tmp_path, attempt=2)
    executor_called = []
    monkeypatch.setattr(cr, "_posix_output_permissions_enforced", lambda: True)
    monkeypatch.setattr(cr.os, "geteuid", lambda: 1001, raising=False)
    monkeypatch.setattr(cr.os, "chown", lambda *args, **kwargs: (_ for _ in ()).throw(PermissionError("denied")),
                        raising=False)
    result = cr.execute_request(
        request, profile, caller_uid=1000, allowed_uids={1000}, skip_image_verify=True,
        executor=lambda *args: executor_called.append(args) or (0, _receipt("build"), ""),
    )
    assert result["status"] == "REJECTED"
    assert result["reason_code"] == "MAGICMIND_OUTPUT_PERMISSION_REJECTED"
    assert executor_called == []


def test_runner_secures_artifact_permissions_and_rejects_bad_owner(tmp_path, monkeypatch):
    profile = _profile(tmp_path)
    work, _, _ = _authorized_work(tmp_path, profile, attempt=2)
    artifact = work / ".magicmind-runner" / "mm_request123" / "mlu370-s4-fp16.magicmind"
    artifact.parent.mkdir(parents=True)
    artifact.write_bytes(b"built-model")
    calls = []
    monkeypatch.setattr(cr, "_posix_output_permissions_enforced", lambda: True)
    monkeypatch.setattr(cr.os, "chmod", lambda path, mode: calls.append((path, mode)))
    monkeypatch.setattr(cr, "_stat_identity", lambda path: _fake_stat(file_mode=0o640))
    cr._secure_output_file(artifact, profile)
    assert calls == [(artifact, 0o640)]

    monkeypatch.setattr(cr, "_stat_identity", lambda path: _fake_stat(uid=65532, file_mode=0o640))
    with pytest.raises(cr.RunnerRejected) as wrong_owner:
        cr._secure_output_file(artifact, profile)
    assert wrong_owner.value.reason_code == "MAGICMIND_OUTPUT_PERMISSION_REJECTED"

    monkeypatch.setattr(cr, "_stat_identity", lambda path: _fake_stat(file_mode=0o666))
    with pytest.raises(cr.RunnerRejected) as bad_mode:
        cr._secure_output_file(artifact, profile)
    assert bad_mode.value.reason_code == "MAGICMIND_OUTPUT_PERMISSION_REJECTED"


def test_runner_transport_separates_connect_timeout_from_task_budget(monkeypatch):
    import json as _json

    class FakeTimeout(TimeoutError):
        pass

    class FakeSocket:
        instances = []

        def __init__(self, *args, **kwargs):
            self.timeouts = []
            self.received = False
            FakeSocket.instances.append(self)

        def settimeout(self, value):
            self.timeouts.append(value)

        def connect(self, path):
            self.path = path

        def sendall(self, payload):
            self.payload = payload

        def recv(self, size):
            if not self.received:
                self.received = True
                return (_json.dumps({
                    "schema": cc.RUNNER_RESPONSE_SCHEMA,
                    "protocol": cc.RUNNER_PROTOCOL, "status": "OK",
                }) + "\n").encode()
            return b""

        def close(self):
            self.closed = True

    fake_socket = SimpleNamespace(AF_UNIX=1, SOCK_STREAM=1, socket=FakeSocket, timeout=FakeTimeout)
    monkeypatch.setattr(cc, "socket", fake_socket)
    transport = cc.UnixSocketRunnerTransport("fake.sock", timeout=0.05, response_grace=30.0)
    # Conversion build request has no response deadline even with legacy timeout.
    response = transport({"action": "build", "timeout_seconds": 600})
    assert response["status"] == "OK"
    socket_instance = FakeSocket.instances[-1]
    assert socket_instance.timeouts[0] == 0.05
    assert socket_instance.timeouts[1] is None
    build_instance = socket_instance

    # Bounded capability probe keeps a probe budget + grace response deadline.
    probe_response = transport({"action": "probe", "timeout_seconds": 2})
    assert probe_response["status"] == "OK"
    probe_instance = FakeSocket.instances[-1]
    assert probe_instance is not build_instance
    assert probe_instance.timeouts[0] == 0.05
    assert probe_instance.timeouts[1] is not None and 30.0 < probe_instance.timeouts[1] <= 32.1

    # Even if a long compile response arrives after the legacy 600s budget,
    # build keeps waiting (controlled clock jumps far past old limits).
    original_monotonic = cc.time.monotonic
    clock = {"now": 0.0}
    monkeypatch.setattr(cc.time, "monotonic", lambda: clock["now"])
    original_recv = FakeSocket.recv

    def slow_recv(self, size):
        clock["now"] += 2000.0  # beyond old 600 + 30 grace and profile 30s caps
        return original_recv(self, size)

    FakeSocket.recv = slow_recv
    delayed = cc.UnixSocketRunnerTransport("fake.sock", timeout=0.05)(
        {"action": "build", "timeout_seconds": 1})
    assert delayed["status"] == "OK"
    FakeSocket.recv = original_recv
    monkeypatch.setattr(cc.time, "monotonic", original_monotonic)

    class TimedOutProbeSocket(FakeSocket):
        def recv(self, size):
            raise FakeTimeout("probe budget exhausted")

    fake_socket.socket = TimedOutProbeSocket
    with pytest.raises(cc.CambriconContainerError) as probe_timeout:
        cc.UnixSocketRunnerTransport("fake.sock", timeout=0.05)(
            {"action": "probe", "timeout_seconds": 2})
    assert probe_timeout.value.reason_code == "MAGICMIND_RUNNER_TIMEOUT"

    class BrokenSocket(FakeSocket):
        def recv(self, size):
            raise OSError("connection reset by peer")

    fake_socket.socket = BrokenSocket
    with pytest.raises(cc.CambriconContainerError) as broken_error:
        cc.UnixSocketRunnerTransport("fake.sock", timeout=0.05)({"action": "build"})
    assert broken_error.value.reason_code == "MAGICMIND_RUNNER_UNAVAILABLE"


def test_runner_execute_timeout_reports_cleanup_unknown_when_not_verified(tmp_path):
    profile = _profile(tmp_path)
    probe = cc.build_request(
        action="probe", profile=profile, request_id="mm_timeout_probe_0001",
        project_id="resource-probe", job_id="resource-probe", task_id="resource-probe", attempt=0,
    )
    response = cr.execute_request(
        probe, profile, caller_uid=1000, allowed_uids={1000},
        run_command=lambda cmd: _completed(stdout=f"{profile['image_digest']}|[]|[]\n"),
        executor=lambda command, timeout, cancel: (_ for _ in ()).throw(TimeoutError("timeout")),
        skip_image_verify=True,
    )
    assert response["status"] == "TIMED_OUT"
    assert response["cleanup"]["status"] == "UNKNOWN" and response["cleanup_verified"] is False
    verified = cr.execute_request(
        probe, profile, caller_uid=1000, allowed_uids={1000},
        executor=lambda command, timeout, cancel: (_ for _ in ()).throw(
            cr._ExecutionTimeout("timeout", cleanup={"status": "VERIFIED_STOPPED", "verified": True})),
        skip_image_verify=True,
    )
    assert verified["status"] == "TIMED_OUT"
    assert verified["cleanup"]["status"] == "VERIFIED_STOPPED" and verified["cleanup_verified"] is True


def _preflight_module():
    path = Path(__file__).resolve().parents[2] / "tools" / "cambricon_runner_preflight.py"
    spec = importlib.util.spec_from_file_location("cambricon_runner_preflight_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _preflight_fixture(tmp_path):
    root = tmp_path / "installed"
    root.mkdir()
    profile_file = root / "profile.json"
    entry = root / "entry.py"
    docker = root / "docker"
    script = root / "platform_core" / "cambricon_runner.py"
    script.parent.mkdir(parents=True)
    runner_python = root / "python"
    unit = root / "magicmind-runner.service"
    work_root = tmp_path / "data"
    runner_parent = tmp_path / "run" / "magicmind-runner"
    runner_parent.mkdir(parents=True)
    runner_socket = runner_parent / "runner.sock"
    docker_socket = tmp_path / "run" / "magicmind-docker" / "docker.sock"
    docker_socket.parent.mkdir(parents=True)
    docker_socket.write_text("", encoding="utf-8")
    for path in (entry, docker, runner_python):
        path.write_text("# fixture\n", encoding="utf-8")
    script.write_text("# fixture\n", encoding="utf-8")
    for name in ("cambricon_container.py", "cambricon_runtime.py", "cambricon_permissions.py",
                 "cambricon_artifact.py"):
        content = ("RUNNER_PROTOCOL = 'magicmind-runner-v2'\n"
                   if name == "cambricon_container.py" else "# fixture\n")
        (script.parent / name).write_text(content, encoding="utf-8")
    work_root.mkdir()
    profile = {
        "schema": cc.PROFILE_SCHEMA, "id": "mlu370-fixed",
        "image": "registry.local/magicmind:1.14.2",
        "image_digest": "sha256:" + "a" * 64,
        "container_python": "/opt/magicmind/bin/python", "python_version": "3.10.0",
        "sdk_version": "1.14.2", "board": "mlu370-s4", "arch": "mtp_372", "precision": "fp16",
        "runner_socket": str(runner_socket), "entry_script": str(entry),
        "work_root": str(work_root), "container_user": "1001:1002",
        "runner_socket_gid": 1002, "docker_socket_gid": 1003,
        "limits": {"timeout_seconds": 30, "cpu": 1, "memory_mb": 1024, "pids": 64, "disk_mb": 1024},
        "device_policy": {"mode": "none"},
        "docker_binary": str(docker), "docker_socket": str(docker_socket),
    }
    profile_file.write_text(json.dumps(profile), encoding="utf-8")
    unit.write_text(
        "[Service]\nUser=magicmind-runner\nGroup=magicmind-callers\n"
        "SupplementaryGroups=magicmind-docker\nRuntimeDirectory=magicmind-runner\n"
        "RuntimeDirectoryMode=0750\n"
        f"ReadWritePaths={work_root}\n"
        "ExecStart=/opt/magicmind-runner/venv/bin/python -m platform_core.cambricon_runner "
        "--profile /etc/magicmind-runner/profile.json --allowed-uid 5000\n",
        encoding="utf-8",
    )
    return {
        "profile_file": profile_file, "profile": profile, "script": script,
        "runner_python": runner_python, "unit": unit, "work_root": work_root,
        "runner_parent": runner_parent, "runner_socket": runner_socket,
        "docker_socket": docker_socket,
    }


def test_preflight_validates_two_authorization_chains_and_reports_specific_failures(tmp_path, monkeypatch):
    pf = _preflight_module()
    fixture = _preflight_fixture(tmp_path)
    profile = fixture["profile"]
    monkeypatch.setattr(pf, "_posix_preflight_enabled", lambda: True)
    monkeypatch.setattr(pf, "_admin_path_check", lambda path_value, **kwargs: {
        "path": path_value, "kind": kwargs.get("kind", ""), "ok": True, "reasons": []})
    monkeypatch.setattr(pf, "_lookup_user", lambda name: {
        "magicmind-runner": SimpleNamespace(pw_uid=1001, pw_gid=1002),
        "vipuser": SimpleNamespace(pw_uid=5000, pw_gid=1002),
    }[name])
    groups = {
        1002: SimpleNamespace(gr_name="magicmind-callers", gr_gid=1002),
        1003: SimpleNamespace(gr_name="magicmind-docker", gr_gid=1003),
    }
    monkeypatch.setattr(pf, "_lookup_group_by_gid", lambda gid: groups[gid])
    monkeypatch.setattr(pf, "_lookup_group_by_name", lambda name: {
        "magicmind-callers": groups[1002], "magicmind-docker": groups[1003],
    }[name])
    monkeypatch.setattr(pf, "_user_group_gids", lambda name: {
        "magicmind-runner": {1002, 1003}, "vipuser": {1002},
    }[name])
    stats = {
        str(fixture["docker_socket"]): SimpleNamespace(st_mode=stat.S_IFSOCK | 0o660, st_uid=0, st_gid=1003),
        str(fixture["runner_parent"]): SimpleNamespace(st_mode=stat.S_IFDIR | 0o750, st_uid=1001, st_gid=1002),
        str(fixture["work_root"]): SimpleNamespace(st_mode=stat.S_IFDIR | 0o2770, st_uid=5000, st_gid=1002),
    }

    def fake_stat(path):
        key = str(path)
        if key == str(fixture["runner_socket"]):
            raise FileNotFoundError(key)
        return stats[key]

    monkeypatch.setattr(pf, "_stat_identity", fake_stat)
    image = SimpleNamespace(image_id=profile["image_digest"],
                            execution_reference=profile["image_digest"],
                            repo_digests=(), repo_tags=(profile["image"],))
    monkeypatch.setattr(cr, "resolve_image", lambda prof, **kwargs: image)
    monkeypatch.setattr(pf, "_acl_capability_check", lambda prof: {
        "kind": "acl_capability", "ok": True, "reasons": [], "tools": {}})
    report = pf.preflight(
        str(fixture["profile_file"]), runner_script=str(fixture["script"]),
        runner_python=str(fixture["runner_python"]), unit_file=str(fixture["unit"]),
    )
    assert report["ok"] is True, report
    checks = {item["kind"]: item for item in report["checks"]}
    assert checks["runner_authorization_groups"]["ok"] is True
    assert checks["worker_authorization_groups"]["ok"] is True
    assert checks["systemd_unit"]["ok"] is True
    assert checks["docker_socket"]["ok"] is True
    assert checks["runner_socket"]["status"] == "ABSENT_BEFORE_START"
    assert checks["fixed_image_identity"]["ok"] is True

    # Chain separation: vipuser in magicmind-docker must fail, as must runner
    # missing magicmind-docker membership.
    monkeypatch.setattr(pf, "_user_group_gids", lambda name: {
        "magicmind-runner": {1002}, "vipuser": {1002, 1003},
    }[name])
    failed = pf.preflight(
        str(fixture["profile_file"]), runner_script=str(fixture["script"]),
        runner_python=str(fixture["runner_python"]), unit_file=str(fixture["unit"]),
    )
    reasons = " ".join(r for item in failed["checks"] for r in item.get("reasons", []))
    assert "RUNNER_NOT_IN_DOCKER_GROUP:1003" in reasons
    assert "WORKER_IN_DOCKER_GROUP_FORBIDDEN:1003" in reasons
    assert failed["ok"] is False

    # Socket/dir ownership, unit presence and fixed image identity failures
    # produce concrete reasons rather than a generic failure.
    monkeypatch.setattr(pf, "_user_group_gids", lambda name: {
        "magicmind-runner": {1002, 1003}, "vipuser": {1002},
    }[name])
    stats[str(fixture["docker_socket"])] = SimpleNamespace(
        st_mode=stat.S_IFSOCK | 0o666, st_uid=0, st_gid=1002)
    stats[str(fixture["work_root"])] = SimpleNamespace(
        st_mode=stat.S_IFDIR | 0o2777, st_uid=5000, st_gid=1003)
    monkeypatch.setattr(cr, "resolve_image", lambda prof, **kwargs: (_ for _ in ()).throw(
        cr.RunnerRejected("identity mismatch", reason_code="MAGICMIND_IMAGE_IDENTITY_MISMATCH")))
    broken = pf.preflight(
        str(fixture["profile_file"]), runner_script=str(fixture["script"]),
        runner_python=str(fixture["runner_python"]), unit_file=None,
    )
    reasons = " ".join(r for item in broken["checks"] for r in item.get("reasons", []))
    assert "SYSTEMD_UNIT_NOT_PROVIDED" in reasons
    assert "DOCKER_SOCKET_GROUP_GID_MISMATCH:1002" in reasons
    assert "DOCKER_SOCKET_MODE_INVALID:0666" in reasons
    assert "WORK_ROOT_MODE_INVALID:2777" in reasons
    assert "WORK_ROOT_GROUP_GID_MISMATCH:1003" in reasons
    assert "MAGICMIND_IMAGE_IDENTITY_MISMATCH" in reasons
    assert broken["ok"] is False


def test_preflight_rejects_old_runner_files_with_new_deployment_sha_marker(tmp_path):
    pf = _preflight_module()
    fixture = _preflight_fixture(tmp_path)
    profile = fixture["profile"]
    installed_root = fixture["script"].parent.parent
    entry = Path(profile["entry_script"])
    # Expected digest is generated from the verified release candidate.
    for name in ("cambricon_runner.py", "cambricon_container.py", "cambricon_runtime.py",
                 "cambricon_permissions.py", "cambricon_artifact.py"):
        content = ("RUNNER_PROTOCOL = 'magicmind-runner-v2'\n"
                   if name == "cambricon_container.py"
                   else f"# new candidate {name}\n")
        (fixture["script"].parent / name).write_text(content, encoding="utf-8")
    candidate = pf.expected_candidate_files_digest(str(installed_root), str(entry))
    assert candidate["ok"] is True and len(candidate["files_digest"]) == 64
    assert candidate["entry_source"] == "verified_candidate_copy"
    trusted = pf.expected_candidate_files_digest(
        str(installed_root), trusted_entry_sha256="b" * 64)
    assert trusted["ok"] is True and trusted["entry_source"] == "trusted_manifest_sha256"
    assert trusted["files"]["entry_script"] == "b" * 64
    missing_entry = pf.expected_candidate_files_digest(str(installed_root))
    assert missing_entry["ok"] is False
    assert "CANDIDATE_ENTRY_SCRIPT_MISSING" in " ".join(missing_entry["reasons"])
    # Installed tree still has old runner files, but the SHA marker claims the new one.
    (fixture["script"].parent / "cambricon_runner.py").write_text(
        "# old runner file\n", encoding="utf-8")
    (installed_root / "DEPLOYMENT_CANDIDATE_SHA").write_text("newsha\n", encoding="utf-8")
    rejected = pf._installation_identity(
        profile, runner_script=str(fixture["script"]),
        expected_deployment_sha="newsha", expected_files_digest=candidate["files_digest"])
    reasons = " ".join(rejected["reasons"])
    assert rejected["ok"] is False
    assert "INSTALLED_FILES_DIGEST_MISMATCH" in reasons
    assert "INSTALLED_DEPLOYMENT_SHA_MISMATCH" not in reasons  # marker itself matches new SHA
    # A matching marker without the expected files digest is also rejected.
    restored = pf._installation_identity(
        profile, runner_script=str(fixture["script"]),
        expected_deployment_sha="newsha", expected_files_digest=None)
    assert "INSTALLED_FILES_DIGEST_MISSING_FOR_DEPLOYMENT_SHA" in " ".join(restored["reasons"])
    # Restoring the old files with the old marker/digest verifies as the old state.
    (installed_root / "DEPLOYMENT_CANDIDATE_SHA").write_text("oldsha\n", encoding="utf-8")
    old_digest = pf.expected_candidate_files_digest(str(installed_root), str(entry))["files_digest"]
    accepted = pf._installation_identity(
        profile, runner_script=str(fixture["script"]),
        expected_deployment_sha="oldsha", expected_files_digest=old_digest)
    assert accepted["ok"] is True, accepted


def test_preflight_rejects_installed_legacy_runner_protocol_that_still_enforces_timeout(tmp_path):
    pf = _preflight_module()
    fixture = _preflight_fixture(tmp_path)
    (fixture["script"].parent / "cambricon_container.py").write_text(
        "RUNNER_PROTOCOL = 'magicmind-runner-v1'\n", encoding="utf-8")
    result = pf._installation_identity(
        fixture["profile"], runner_script=str(fixture["script"]),
        expected_deployment_sha=None, expected_files_digest=None)
    reasons = " ".join(result["reasons"])
    assert result["ok"] is False
    assert "INSTALLED_RUNNER_PROTOCOL_INCOMPATIBLE:magicmind-runner-v1" in reasons
    assert result["runner_protocol"] == "magicmind-runner-v1"
    assert result["expected_runner_protocol"] == "magicmind-runner-v2"


def test_preflight_reports_insufficient_work_root_disk_space(tmp_path, monkeypatch):
    import shutil
    pf = _preflight_module()
    fixture = _preflight_fixture(tmp_path)
    monkeypatch.setattr(pf, "_posix_preflight_enabled", lambda: True)
    monkeypatch.setattr(pf, "_stat_identity", lambda path: SimpleNamespace(
        st_mode=stat.S_IFDIR | 0o2770, st_uid=5000, st_gid=1002))
    monkeypatch.setattr(shutil, "disk_usage", lambda path: SimpleNamespace(
        total=2 * 1024 * 1024, used=1024 * 1024, free=1024 * 1024))
    check = pf._work_root_check({**fixture["profile"], "container_gid": 1002}, worker_uid=5000)
    assert check["ok"] is False
    assert "WORK_ROOT_DISK_INSUFFICIENT" in " ".join(check["reasons"])
    assert check["disk_required_bytes"] == 1024 * 1024 * 1024
