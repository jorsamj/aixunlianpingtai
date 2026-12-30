import hashlib
import json
import os
import shutil
from pathlib import Path

import pytest

from platform_core import cambricon_runtime as mm
from platform_core import cambricon_container as cc
from platform_core import cambricon_runner as cr


def _profile(tmp_path, **overrides):
    work_root = tmp_path
    entry = tmp_path / "entry.py"
    entry.write_text("# fixed magicmind entry\n", encoding="utf-8")
    raw = {
        "schema": cc.PROFILE_SCHEMA, "id": "mlu370-fixed", "image": "registry.local/magicmind:1.14.2",
        "image_digest": "sha256:" + "a" * 64,
        "container_python": "/opt/magicmind/bin/python", "python_version": "3.10.0",
        "sdk_version": "1.14.2", "board": "mlu370-s4", "arch": "mtp_372", "precision": "fp16",
        "runner_socket": str(tmp_path / "runner.sock"), "entry_script": str(entry),
        "work_root": str(work_root), "container_user": "65532:65532",
        "limits": {"timeout_seconds": 30, "cpu": 1, "memory_mb": 1024, "pids": 64, "disk_mb": 1024},
        "device_policy": {"mode": "none"},
    }
    raw.update(overrides)
    return cc.validate_profile(raw)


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
    with pytest.raises(cc.CambriconContainerError):
        _profile(tmp_path, device_policy={"mode": "privileged"})
    with pytest.raises(cc.CambriconContainerError):
        _profile(tmp_path, container_user="0:0")
    with pytest.raises(cc.CambriconContainerError):
        _profile(tmp_path, image_digest="sha256:" + "a" * 64, extra_field="reject")


def test_runner_validates_caller_actions_paths_symlinks_and_builds_locked_command(tmp_path):
    profile = _profile(tmp_path)
    work = tmp_path / "projects" / "p1" / "deployment" / "jobs" / "job12345" / "work"
    work.mkdir(parents=True)
    (work.parent / "job.json").write_text(json.dumps({
        "id": "job12345", "project_id": "p1", "task_id": "job12345", "attempt": 2,
    }), encoding="utf-8")
    input_file = work / "magicmind-input.onnx"
    input_file.write_bytes(b"onnx-input")
    request_id = "mm_" + "a" * 32
    output_rel = (work / ".magicmind-runner" / request_id / "mlu370-s4-fp16.mm_model"
                  ).relative_to(tmp_path).as_posix()
    request = cc.build_request(
        action="build", profile=profile, request_id=request_id,
        project_id="p1", job_id="job12345", task_id="job12345", attempt=2,
        input_rel=input_file.relative_to(tmp_path).as_posix(), output_rel=output_rel,
    )
    validated = cr.validate_request(request, profile, caller_uid=1000, allowed_uids={1000})
    assert validated["action"] == "build"
    assert validated["attempt"] == 2
    command = cr.build_docker_command(profile, request, validated)
    assert command[0] == "docker" and "run" in command
    joined = " ".join(command)
    assert "--network none" in joined and "--read-only" in joined
    assert "--cap-drop=ALL" in joined and "no-new-privileges:true" in joined
    assert "--privileged" not in joined and "docker.sock" not in joined
    assert "--user 65532:65532" in joined
    assert f"@{profile['image_digest']}" in joined
    assert "dst=/work/input/magicmind-input.onnx,readonly" in joined
    assert "dst=/work/output" in joined
    assert "--mount" in joined and "secrets" not in joined.lower()

    with pytest.raises(cr.RunnerRejected) as caller:
        cr.validate_request(request, profile, caller_uid=1001, allowed_uids={1000})
    assert caller.value.reason_code == "MAGICMIND_CALLER_REJECTED"
    with pytest.raises(cr.RunnerRejected) as action:
        cr.validate_request({**request, "action": "shell"}, profile)
    assert action.value.reason_code == "MAGICMIND_ACTION_REJECTED"
    with pytest.raises(cr.RunnerRejected) as traversal:
        cr.validate_request({**request, "input_rel": "projects/p1/../../escape/onnx"}, profile)
    assert traversal.value.reason_code == "MAGICMIND_PATH_REJECTED"
    with pytest.raises(cr.RunnerRejected) as outside:
        cr.validate_request({**request, "output_rel": "projects/p1/deployment/jobs/job12345/work/../evil"}, profile)
    assert outside.value.reason_code == "MAGICMIND_PATH_REJECTED"
    with pytest.raises(cr.RunnerRejected) as wrong_job:
        cr.validate_request({**request, "project_id": "p2"}, profile)
    assert wrong_job.value.reason_code == "MAGICMIND_PATH_REJECTED"
    with pytest.raises(cr.RunnerRejected) as probe_paths:
        cr.validate_request({**request, "action": "probe", "attempt": 0}, profile)
    assert probe_paths.value.reason_code == "MAGICMIND_PATH_REJECTED"

    link = work / "linked.onnx"
    try:
        os.symlink(input_file, link)
    except (OSError, NotImplementedError):
        link = None
    if link is not None:
        with pytest.raises(cr.RunnerRejected) as symlink:
            cr.validate_request({**request, "input_rel": link.relative_to(tmp_path).as_posix()}, profile)
        assert symlink.value.reason_code in {"MAGICMIND_PATH_REJECTED", "MAGICMIND_SYMLINK_REJECTED"}


def test_runner_image_identity_and_execute_timeout_cancel_audit(tmp_path):
    profile = _profile(tmp_path)
    work = tmp_path / "projects" / "p1" / "deployment" / "jobs" / "job12345" / "work"
    work.mkdir(parents=True)
    input_file = work / "magicmind-input.onnx"
    input_file.write_bytes(b"onnx-input")
    request_id = "mm_" + "b" * 32
    output_rel = (work / ".magicmind-runner" / request_id / "mlu370-s4-fp16.mm_model"
                  ).relative_to(tmp_path).as_posix()
    request = cc.build_request(
        action="build", profile=profile, request_id=request_id, project_id="p1",
        job_id="job12345", task_id="job12345", attempt=1,
        input_rel=input_file.relative_to(tmp_path).as_posix(), output_rel=output_rel,
    )
    audit = tmp_path / "audit.jsonl"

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
        (output_dir / "mlu370-s4-fp16.mm_model").write_bytes(b"built-model")
        return 0, _receipt("build"), ""

    ok = cr.execute_request(request, profile, caller_uid=1000, allowed_uids={1000},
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

    rejected = cr.execute_request(request, profile, run_command=lambda cmd: ImageBad(),
                                  executor=executor, skip_image_verify=False)
    assert rejected["status"] == "REJECTED"
    assert rejected["reason_code"] == "MAGICMIND_IMAGE_IDENTITY_MISMATCH"
    shutil.rmtree(work / ".magicmind-runner", ignore_errors=True)

    timed_out = cr.execute_request(
        request, profile, run_command=lambda cmd: ImageOk(),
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
        request, profile, run_command=lambda cmd: ImageOk(),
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
    output_file = work / "mlu370-s4-fp16.mm_model"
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

        def call(self, *, action, input_path=None, output_path=None, job_identity=None, timeout_seconds=None):
            compiled_calls.append((action, dict(job_identity or {})))
            assert self.profile["id"] == profile["id"]
            if action == "build":
                output_path.write_bytes(b"model-bytes")
                return {"action": "build", "fingerprint": probe["fingerprint"],
                        "artifact_sha256": hashlib.sha256(b"model-bytes").hexdigest()}
            return {"action": "inspect", "fingerprint": probe["fingerprint"],
                    "deserialized": True, "input_shape": mm.INPUT_SHAPE,
                    "output_shape": mm.OUTPUT_SHAPE, "runner_protocol": cc.RUNNER_PROTOCOL}

    monkeypatch.setattr(cc, "ContainerRunnerClient", FakeClient)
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
