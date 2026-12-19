from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

from platform_core.node_agent_conversion_runtime import (
    AgentConversionRunner,
    AgentConversionRuntimeError,
)
from platform_core.node_agent_executor_runtime import (
    AgentExecutionWorkdir,
    RemoteExecutionFenced,
    RemoteExecutionLease,
)
from platform_core.task_runtime.process_control import ProcessIdentity


class FakeResponse:
    def __init__(self, status_code=200, body=b"", headers=None):
        self.status_code = int(status_code)
        self.body = bytes(body)
        self.headers = dict(headers or {})

    def iter_content(self, chunk_size=1024 * 1024):
        for offset in range(0, len(self.body), max(1, int(chunk_size))):
            yield self.body[offset: offset + chunk_size]

    def close(self):
        pass


class FakeSession:
    def __init__(self, source_bytes):
        self.source_bytes = bytes(source_bytes)
        self.puts = []

    def get(self, _url, *, headers=None, stream=True, timeout=None, allow_redirects=False):
        return FakeResponse(
            200,
            self.source_bytes,
            {"Content-Length": str(len(self.source_bytes))},
        )

    def put(self, url, *, headers=None, data=None, timeout=None, allow_redirects=False):
        payload = b"".join(data) if data is not None else b""
        self.puts.append({
            "url": str(url),
            "headers": dict(headers or {}),
            "body": payload,
        })
        return FakeResponse(200)


class FakeClient:
    """Models the real central execution contract, not just a finish ACK.

    The settlement contract never trusts a finish body: the runner re-reads the
    ``execution_status`` projection (task/node/attempt/status/Assignment/Hold)
    before it may release local recovery evidence.
    """

    node_id = "node-1"

    def __init__(self):
        self.events = []
        self.finish_calls = []
        self.status = "RUNNING"
        self.finish_raises = False
        self.commit_before_raise = False

    def execution_status(self, task_id):
        return {
            "task_id": str(task_id),
            "node_id": self.node_id,
            "status": self.status,
            "execution_attempt": 3,
            "execution_slots": 1,
            "assignment_state": None,
            "assignment_generation": None,
            "hold_state": None,
            "hold_execution_attempt": None,
            "hold_assignment_generation": None,
            "hold_gpu_uuid": None,
            "proof_type": None,
            "proof_sha256": None,
            "process_identity_sha256": None,
        }

    def heartbeat(self, lease, **kwargs):
        self.events.append(("heartbeat", dict(kwargs)))
        return {"cancel_requested": False, "task": {"status": "RUNNING"}}

    def append_log(self, lease, text):
        self.events.append(("log", str(text)))
        return {"ok": True}

    def prepare_result_upload(self, lease, *, sha256, size_bytes):
        self.events.append(("prepare", sha256, int(size_bytes)))
        return {
            "already_uploaded": False,
            "sha256": sha256,
            "size_bytes": int(size_bytes),
            "upload": {
                "method": "PUT",
                "url": "https://objects.example.test/result",
                "headers": {
                    "Content-Type": "application/octet-stream",
                    "Content-Length": str(int(size_bytes)),
                    "x-amz-meta-sha256": sha256,
                    "If-None-Match": "*",
                },
            },
        }

    def confirm_result_upload(self, lease, *, runtime_result=None):
        self.events.append(("confirm", dict(runtime_result or {})))
        return {
            "confirmed": True,
            "result_ref": f"remote-results/{lease.generation}/result.json",
        }

    def begin_finalization(self, lease):
        self.events.append(("finalize", lease.task_id))
        return {"task": {"status": "FINALIZING"}}

    def finish(self, lease, status, *, result_ref=None, error=None, accepted=None):
        self.events.append(("finish", status, result_ref, error))
        self.finish_calls.append({
            "status": status,
            "result_ref": result_ref,
            "error": error,
        })
        if self.finish_raises:
            if self.commit_before_raise:
                # The control plane committed the terminal state; only the
                # response was lost.
                self.status = status
            raise OSError("control plane response was lost")
        self.status = status
        return {
            "task": {
                "task_id": lease.task_id,
                "status": status,
                "attempt": lease.generation,
            },
        }


def _lease(source_bytes: bytes, *, source_name="source.pt", digest=None):
    sha = digest or hashlib.sha256(source_bytes).hexdigest()
    return RemoteExecutionLease(
        task_id="convert-agent-task",
        kind="MODEL_CONVERSION",
        project_id="project-1",
        generation=3,
        lease_token="execution-secret",
        lease_expires_at="2026-09-18T12:00:00+00:00",
        worker_id="agent:node-1",
        payload={
            "schema_version": 1,
            "task_kind": "MODEL_CONVERSION",
            "transport": "object-storage-v1",
            "target": "onnx",
            "params": {
                "input_size": 640,
                "batch": 1,
                "opset": 12,
                "dynamic": False,
                "simplify": False,
            },
            "source": {
                "type": "object",
                "artifact_id": "artifact-source",
                "download": {
                    "method": "GET",
                    "url": "https://objects.example.test/source",
                    "headers": {},
                    "file_name": source_name,
                    "size_bytes": len(source_bytes),
                    "sha256": sha,
                },
            },
            "source_trace": {
                "source_id": "version::algorithm-a::version-1",
                "algorithm_id": "algorithm-a",
                "version_id": "version-1",
                "sha256": sha,
            },
            "output": {
                "type": "object",
                "storage_ref": {
                    "storage_source_id": "remote-models",
                    "object_key": "remote-execution/result/model.onnx",
                    "file_name": "model.onnx",
                    "content_type": "application/octet-stream",
                },
                "upload_protocol": "prepare-after-local-hash-v1",
            },
        },
        assignment={},
        transport={},
    )


def _worker_script(root: Path, *, runtime_verified=True, exit_code=0):
    script = root / "deployment_worker.py"
    script.write_text(
        f"""
import argparse, json
from pathlib import Path

p=argparse.ArgumentParser()
p.add_argument('--job-dir', required=True)
args=p.parse_args()
job_dir=Path(args.job_dir)
job=json.loads((job_dir/'job.json').read_text(encoding='utf-8'))
artifacts=job_dir/'artifacts'
artifacts.mkdir(parents=True, exist_ok=True)
(artifacts/'model.onnx').write_bytes(b'verified-onnx-result')
manifest={{
    'status': {'"runtime_verified"' if runtime_verified else '"converted_unverified"'},
    'runtime_verified': {str(bool(runtime_verified))},
    'target': {{'kind': 'onnx'}},
    'outputs': [{{'name':'model.onnx'}}],
}}
(artifacts/'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
job.update(
    status='done',
    progress=100,
    stage='done',
    runtime_verified={str(bool(runtime_verified))},
    validation_status={'"runtime_verified"' if runtime_verified else '"converted_unverified"'},
)
(job_dir/'job.json').write_text(json.dumps(job), encoding='utf-8')
(job_dir/'convert.log').write_text('conversion worker complete\\n', encoding='utf-8')
raise SystemExit({int(exit_code)})
""",
        encoding="utf-8",
    )
    return script


def test_agent_conversion_runner_executes_real_subprocess_and_publishes_verified_onnx(tmp_path):
    source = b"portable-source-model"
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    _worker_script(runtime_root)
    client = FakeClient()
    session = FakeSession(source)
    workdirs = AgentExecutionWorkdir(tmp_path / "state")
    runner = AgentConversionRunner(
        client,
        workdirs,
        runtime_root=runtime_root,
        ultralytics_python=sys.executable,
        transfer_session=session,
        heartbeat_interval=60,
        process_poll_interval=0.05,
    )

    outcome = runner.run(_lease(source))

    assert outcome.status == "SUCCEEDED"
    assert outcome.result_ref == "remote-results/3/result.json"
    assert len(session.puts) == 1
    uploaded = session.puts[0]["body"]
    assert uploaded == b"verified-onnx-result"
    digest = hashlib.sha256(uploaded).hexdigest()
    prepare = next(event for event in client.events if event[0] == "prepare")
    assert prepare[1:] == (digest, len(uploaded))
    names = [event[0] for event in client.events]
    assert names.index("prepare") < names.index("confirm") < names.index("finalize") < names.index("finish")
    confirm = next(event for event in client.events if event[0] == "confirm")
    assert confirm[1] == {
        "ok": True,
        "engine": "onnxruntime",
        "model": "model.onnx",
        "note": "runtime_verified",
        "target": "onnx",
    }
    assert client.finish_calls[-1]["status"] == "SUCCEEDED"
    assert not (
        tmp_path / "state" / "executions" / "convert-agent-task" / "3"
    ).exists()


def test_agent_conversion_runner_rejects_source_hash_mismatch_before_worker_launch(tmp_path):
    source = b"portable-source-model"
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    marker = runtime_root / "worker-ran"
    script = runtime_root / "deployment_worker.py"
    script.write_text(
        "from pathlib import Path; Path(r'%s').write_text('ran')" % str(marker),
        encoding="utf-8",
    )
    client = FakeClient()
    runner = AgentConversionRunner(
        client,
        AgentExecutionWorkdir(tmp_path / "state"),
        runtime_root=runtime_root,
        ultralytics_python=sys.executable,
        transfer_session=FakeSession(source),
        heartbeat_interval=60,
    )

    outcome = runner.run(_lease(source, digest="0" * 64))

    assert outcome.status == "FAILED"
    assert not marker.exists()
    assert not any(event[0] == "prepare" for event in client.events)
    assert client.finish_calls[-1]["status"] == "FAILED"


def test_agent_conversion_runner_requires_runtime_verified_manifest(tmp_path):
    source = b"portable-source-model"
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    _worker_script(runtime_root, runtime_verified=False)
    client = FakeClient()
    runner = AgentConversionRunner(
        client,
        AgentExecutionWorkdir(tmp_path / "state"),
        runtime_root=runtime_root,
        ultralytics_python=sys.executable,
        transfer_session=FakeSession(source),
        heartbeat_interval=60,
        process_poll_interval=0.05,
    )

    outcome = runner.run(_lease(source))

    assert outcome.status == "FAILED"
    assert not any(event[0] == "prepare" for event in client.events)
    assert client.finish_calls[-1]["status"] == "FAILED"


def test_agent_conversion_runner_rejects_unsupported_source_suffix(tmp_path):
    source = b"engine"
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    _worker_script(runtime_root)
    client = FakeClient()
    runner = AgentConversionRunner(
        client,
        AgentExecutionWorkdir(tmp_path / "state"),
        runtime_root=runtime_root,
        ultralytics_python=sys.executable,
        transfer_session=FakeSession(source),
        heartbeat_interval=60,
    )

    outcome = runner.run(_lease(source, source_name="source.engine"))

    assert outcome.status == "FAILED"
    assert not any(event[0] == "prepare" for event in client.events)


def test_agent_conversion_runner_fails_closed_when_process_identity_cannot_be_persisted(
    tmp_path, monkeypatch
):
    source = b"portable-source-model"
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    _worker_script(runtime_root)
    workdirs = AgentExecutionWorkdir(tmp_path / "state")
    monkeypatch.setattr(
        workdirs,
        "persist_process_identity",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("disk failure")),
    )
    client = FakeClient()
    runner = AgentConversionRunner(
        client,
        workdirs,
        runtime_root=runtime_root,
        ultralytics_python=sys.executable,
        transfer_session=FakeSession(source),
        heartbeat_interval=60,
        process_poll_interval=0.05,
    )

    with pytest.raises(RemoteExecutionFenced):
        runner.run(_lease(source))

    assert client.finish_calls == []
    assert not any(event[0] == "prepare" for event in client.events)


def test_conversion_runner_source_has_no_control_plane_database_dependency():
    source = (
        Path(__file__).resolve().parents[2]
        / "platform_core"
        / "node_agent_conversion_runtime.py"
    ).read_text(encoding="utf-8")
    assert "sqlite3" not in source
    assert "TaskRepository" not in source
    assert "tasks.sqlite3" not in source


def _rknn_lease(source_bytes: bytes, *, chip="rk3568", digest=None):
    base = _lease(source_bytes, source_name="source.pt", digest=digest)
    payload = dict(base.payload)
    payload["target"] = "rockchip"
    payload["params"] = {
        "input_size": 640,
        "batch": 1,
        "opset": 12,
        "dynamic": False,
        "simplify": False,
        "chip": chip,
        "precision": "fp16",
        "mean": "0,0,0",
        "rknn_std": "255,255,255",
    }
    payload["output"] = {
        "type": "object",
        "storage_ref": {
            "storage_source_id": "remote-models",
            "object_key": f"remote-execution/result/model_{chip}.rknn",
            "file_name": f"model_{chip}.rknn",
            "content_type": "application/octet-stream",
        },
        "upload_protocol": "prepare-after-local-hash-v1",
    }
    return RemoteExecutionLease(
        task_id=base.task_id,
        kind=base.kind,
        project_id=base.project_id,
        generation=base.generation,
        lease_token=base.lease_token,
        lease_expires_at=base.lease_expires_at,
        worker_id=base.worker_id,
        payload=payload,
        assignment={"capability": "conversion.rknn"},
        transport=base.transport,
    )


def _rknn_worker_script(root: Path, *, manifest_chip="rk3568", hardware_verified=False, execution_evidence=None):
    script = root / "deployment_worker.py"
    script.write_text(
        f"""
import argparse, json
from pathlib import Path

p=argparse.ArgumentParser()
p.add_argument('--job-dir', required=True)
args=p.parse_args()
job_dir=Path(args.job_dir)
job=json.loads((job_dir/'job.json').read_text(encoding='utf-8'))
artifacts=job_dir/'artifacts'
artifacts.mkdir(parents=True, exist_ok=True)
chip=str((job.get('params') or {{}}).get('chip') or 'rk3568')
out=artifacts/f'model_{{chip}}.rknn'
out.write_bytes(b'verified-rknn-result')
manifest={{
    'status': 'converted_unverified',
    'runtime_verified': False,
    'hardware_verified': {str(bool(hardware_verified))},
    'target': {{'kind': 'rockchip', 'chip': {manifest_chip!r}, 'precision': 'fp16'}},
    'outputs': [{{'name': out.name}}],
}}
(artifacts/'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
job.update(
    status='done',
    progress=100,
    stage='done',
    runtime_verified=False,
    hardware_verified={str(bool(hardware_verified))},
    validation_status='converted_unverified',
    execution_evidence={execution_evidence!r},
)
(job_dir/'job.json').write_text(json.dumps(job), encoding='utf-8')
(job_dir/'convert.log').write_text('rknn conversion worker complete\\n', encoding='utf-8')
""",
        encoding="utf-8",
    )
    return script


def test_agent_conversion_runner_publishes_rknn_as_hardware_unverified(tmp_path):
    source = b"portable-rknn-source-model"
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    _rknn_worker_script(runtime_root)
    client = FakeClient()
    session = FakeSession(source)
    runner = AgentConversionRunner(
        client,
        AgentExecutionWorkdir(tmp_path / "state"),
        runtime_root=runtime_root,
        ultralytics_python=sys.executable,
        rknn_python=sys.executable,
        transfer_session=session,
        heartbeat_interval=60,
        process_poll_interval=0.05,
    )

    outcome = runner.run(_rknn_lease(source, chip="rk3568"))

    assert outcome.status == "BLOCKED_BY_HARDWARE"
    assert outcome.result_ref == "remote-results/3/result.json"
    assert len(session.puts) == 1
    assert session.puts[0]["body"] == b"verified-rknn-result"
    confirm = next(event for event in client.events if event[0] == "confirm")
    assert confirm[1] == {
        "ok": True,
        "engine": "rknn-toolkit2",
        "model": "model_rk3568.rknn",
        "note": "converted_unverified",
        "target": "rockchip",
        "chip": "rk3568",
    }
    assert client.finish_calls[-1]["status"] == "BLOCKED_BY_HARDWARE"


def test_agent_conversion_runner_accepts_rk3588_and_normalizes_rk3588s(tmp_path):
    source = b"portable-rknn-source-model"
    for requested, expected in (("rk3588", "rk3588"), ("rk3588s", "rk3588"), ("rk3566", "rk3568")):
        runtime_root = tmp_path / f"runtime-{requested}"
        runtime_root.mkdir()
        _rknn_worker_script(runtime_root, manifest_chip=expected)
        client = FakeClient()
        runner = AgentConversionRunner(
            client,
            AgentExecutionWorkdir(tmp_path / f"state-{requested}"),
            runtime_root=runtime_root,
            ultralytics_python=sys.executable,
            rknn_python=sys.executable,
            transfer_session=FakeSession(source),
            heartbeat_interval=60,
            process_poll_interval=0.05,
        )
        outcome = runner.run(_rknn_lease(source, chip=requested))
        assert outcome.status == "BLOCKED_BY_HARDWARE"
        confirm = next(event for event in client.events if event[0] == "confirm")
        assert confirm[1]["chip"] == expected


def test_agent_conversion_runner_rejects_unknown_rknn_chip_before_launch(tmp_path):
    source = b"portable-rknn-source-model"
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    _rknn_worker_script(runtime_root)
    client = FakeClient()
    runner = AgentConversionRunner(
        client,
        AgentExecutionWorkdir(tmp_path / "state"),
        runtime_root=runtime_root,
        ultralytics_python=sys.executable,
        rknn_python=sys.executable,
        transfer_session=FakeSession(source),
        heartbeat_interval=60,
        process_poll_interval=0.05,
    )

    outcome = runner.run(_rknn_lease(source, chip="rk9999"))

    assert outcome.status == "FAILED"
    assert not any(event[0] == "prepare" for event in client.events)


def test_agent_conversion_runner_rejects_rknn_manifest_chip_mismatch_before_upload(tmp_path):
    source = b"portable-rknn-source-model"
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    _rknn_worker_script(runtime_root, manifest_chip="rk3576")
    client = FakeClient()
    runner = AgentConversionRunner(
        client,
        AgentExecutionWorkdir(tmp_path / "state"),
        runtime_root=runtime_root,
        ultralytics_python=sys.executable,
        rknn_python=sys.executable,
        transfer_session=FakeSession(source),
        heartbeat_interval=60,
        process_poll_interval=0.05,
    )

    outcome = runner.run(_rknn_lease(source, chip="rk3568"))

    assert outcome.status == "FAILED"
    assert not any(event[0] == "prepare" for event in client.events)
    assert client.finish_calls[-1]["status"] == "FAILED"


def test_agent_conversion_runner_rejects_rknn_claimed_as_hardware_verified(tmp_path):
    source = b"portable-rknn-source-model"
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    _rknn_worker_script(runtime_root, hardware_verified=True)
    client = FakeClient()
    runner = AgentConversionRunner(
        client,
        AgentExecutionWorkdir(tmp_path / "state"),
        runtime_root=runtime_root,
        ultralytics_python=sys.executable,
        rknn_python=sys.executable,
        transfer_session=FakeSession(source),
        heartbeat_interval=60,
        process_poll_interval=0.05,
    )

    outcome = runner.run(_rknn_lease(source))

    assert outcome.status == "FAILED"
    assert not any(event[0] == "prepare" for event in client.events)


class MappedDownloadSession(FakeSession):
    def __init__(self, bodies):
        self.bodies = {str(key): bytes(value) for key, value in bodies.items()}
        self.puts = []

    def get(self, url, *, headers=None, stream=True, timeout=None, allow_redirects=False):
        if str(url) not in self.bodies:
            return FakeResponse(404, b"")
        body = self.bodies[str(url)]
        return FakeResponse(
            200,
            body,
            {"Content-Length": str(len(body))},
        )


def _rknn_int8_lease(source_bytes: bytes, calibration_bodies: list[bytes]):
    lease = _rknn_lease(source_bytes, chip="rk3568")
    payload = dict(lease.payload)
    params = dict(payload["params"])
    item_evidence = []
    for index, body in enumerate(calibration_bodies, start=1):
        item_evidence.append({
            "image_id": f"cal-{index}",
            "download": {
                "method": "GET",
                "url": f"https://objects.example.test/calibration/{index}.jpg",
                "headers": {},
                "file_name": f"cal-{index}.jpg",
                "size_bytes": len(body),
                "sha256": hashlib.sha256(body).hexdigest(),
            },
        })
    snapshot_payload = {
        "dataset_id": "default",
        "split": "train",
        "material_revision": 7,
        "items": [
            {
                "image_id": item["image_id"],
                "sha256": item["download"]["sha256"],
                "size_bytes": item["download"]["size_bytes"],
            }
            for item in item_evidence
        ],
    }
    snapshot_id = hashlib.sha256(
        json.dumps(snapshot_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    params.update({
        "precision": "int8",
        "calibration_count": len(calibration_bodies),
        "calibration_snapshot": snapshot_id,
    })
    payload["params"] = params
    payload["calibration"] = {
        "schema_version": 1,
        "snapshot_id": snapshot_id,
        "dataset_id": "default",
        "split": "train",
        "material_revision": 7,
        "item_count": len(calibration_bodies),
        "items": item_evidence,
    }
    return RemoteExecutionLease(
        task_id=lease.task_id,
        kind=lease.kind,
        project_id=lease.project_id,
        generation=lease.generation,
        lease_token=lease.lease_token,
        lease_expires_at=lease.lease_expires_at,
        worker_id=lease.worker_id,
        payload=payload,
        assignment=lease.assignment,
        transport=lease.transport,
    )


def _rknn_int8_worker_script(root: Path, *, expected_count=2):
    script = root / "deployment_worker.py"
    script.write_text(
        f"""
import argparse, json
from pathlib import Path

p=argparse.ArgumentParser()
p.add_argument('--job-dir', required=True)
args=p.parse_args()
job_dir=Path(args.job_dir)
job=json.loads((job_dir/'job.json').read_text(encoding='utf-8'))
params=job.get('params') or {{}}
assert params.get('precision') == 'int8'
assert int(params.get('calibration_count') or 0) == {int(expected_count)}
snapshot=str(params.get('calibration_snapshot') or '')
assert len(snapshot) == 64
calibration_dir=Path(str(job.get('calibration_dir') or ''))
files=sorted(path for path in calibration_dir.iterdir() if path.is_file())
assert len(files) == {int(expected_count)}
assert all(path.stat().st_size > 0 for path in files)
artifacts=job_dir/'artifacts'
artifacts.mkdir(parents=True, exist_ok=True)
chip=str(params.get('chip') or 'rk3568')
out=artifacts/f'model_{{chip}}.rknn'
out.write_bytes(b'verified-rknn-int8-result')
manifest={{
    'status': 'converted_unverified',
    'runtime_verified': False,
    'hardware_verified': False,
    'target': {{'kind': 'rockchip', 'chip': chip, 'precision': 'int8'}},
    'outputs': [{{'name': out.name}}],
}}
(artifacts/'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
job.update(
    status='done',
    progress=100,
    stage='done',
    runtime_verified=False,
    hardware_verified=False,
    validation_status='converted_unverified',
)
(job_dir/'job.json').write_text(json.dumps(job), encoding='utf-8')
(job_dir/'convert.log').write_text('rknn int8 conversion worker complete\\n', encoding='utf-8')
""",
        encoding="utf-8",
    )
    return script


def test_agent_conversion_runner_downloads_frozen_rknn_int8_calibration_before_worker(tmp_path):
    source = b"portable-rknn-int8-source-model"
    calibration = [b"calibration-image-a", b"calibration-image-b"]
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    _rknn_int8_worker_script(runtime_root, expected_count=2)
    client = FakeClient()
    bodies = {"https://objects.example.test/source": source}
    for index, body in enumerate(calibration, start=1):
        bodies[f"https://objects.example.test/calibration/{index}.jpg"] = body
    session = MappedDownloadSession(bodies)
    runner = AgentConversionRunner(
        client,
        AgentExecutionWorkdir(tmp_path / "state"),
        runtime_root=runtime_root,
        ultralytics_python=sys.executable,
        rknn_python=sys.executable,
        transfer_session=session,
        heartbeat_interval=60,
        process_poll_interval=0.05,
    )

    outcome = runner.run(_rknn_int8_lease(source, calibration))

    assert outcome.status == "BLOCKED_BY_HARDWARE"
    assert outcome.result_ref == "remote-results/3/result.json"
    assert session.puts[0]["body"] == b"verified-rknn-int8-result"
    stages = [
        event[1].get("stage")
        for event in client.events
        if event[0] == "heartbeat"
    ]
    assert "REMOTE_CONVERSION_DOWNLOADING_CALIBRATION" in stages
    assert "REMOTE_CONVERSION_CALIBRATION_READY" in stages
    confirm = next(event for event in client.events if event[0] == "confirm")
    assert confirm[1]["engine"] == "rknn-toolkit2"
    assert confirm[1]["chip"] == "rk3568"
    assert client.finish_calls[-1]["status"] == "BLOCKED_BY_HARDWARE"


def test_agent_conversion_runner_rejects_rknn_int8_calibration_hash_mismatch(tmp_path):
    source = b"portable-rknn-int8-source-model"
    calibration = [b"calibration-image-a"]
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    _rknn_int8_worker_script(runtime_root, expected_count=1)
    client = FakeClient()
    lease = _rknn_int8_lease(source, calibration)
    payload = dict(lease.payload)
    calibration_payload = dict(payload["calibration"])
    items = [dict(item) for item in calibration_payload["items"]]
    items[0] = dict(items[0])
    items[0]["download"] = dict(items[0]["download"])
    items[0]["download"]["sha256"] = "0" * 64
    calibration_payload["items"] = items
    payload["calibration"] = calibration_payload
    bad_lease = RemoteExecutionLease(
        task_id=lease.task_id,
        kind=lease.kind,
        project_id=lease.project_id,
        generation=lease.generation,
        lease_token=lease.lease_token,
        lease_expires_at=lease.lease_expires_at,
        worker_id=lease.worker_id,
        payload=payload,
        assignment=lease.assignment,
        transport=lease.transport,
    )
    session = MappedDownloadSession({
        "https://objects.example.test/source": source,
        "https://objects.example.test/calibration/1.jpg": calibration[0],
    })
    runner = AgentConversionRunner(
        client,
        AgentExecutionWorkdir(tmp_path / "state"),
        runtime_root=runtime_root,
        ultralytics_python=sys.executable,
        rknn_python=sys.executable,
        transfer_session=session,
        heartbeat_interval=60,
        process_poll_interval=0.05,
    )

    outcome = runner.run(bad_lease)

    assert outcome.status == "FAILED"
    assert not any(event[0] == "prepare" for event in client.events)
    assert client.finish_calls[-1]["status"] == "FAILED"


def test_agent_conversion_runner_rejects_rk3578_as_non_product_target(tmp_path):
    source = b"portable-rknn-rk3578-source-model"
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    _rknn_worker_script(runtime_root, manifest_chip="rk3578")
    client = FakeClient()
    session = FakeSession(source)
    runner = AgentConversionRunner(
        client,
        AgentExecutionWorkdir(tmp_path / "state"),
        runtime_root=runtime_root,
        ultralytics_python=sys.executable,
        rknn_python=sys.executable,
        transfer_session=session,
        heartbeat_interval=60,
        process_poll_interval=0.05,
    )

    outcome = runner.run(_rknn_lease(source, chip="rk3578"))

    assert outcome.status == "FAILED"
    assert session.puts == []
    assert not any(event[0] == "prepare" for event in client.events)
    assert client.finish_calls[-1]["status"] == "FAILED"



def test_agent_rknn_reports_dependency_error_without_traceback_or_upload(tmp_path):
    source = b"portable-rknn-source-model"
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    script = runtime_root / "deployment_worker.py"
    script.write_text(
        """
import argparse
import json
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--job-dir', required=True)
args = parser.parse_args()
job_file = Path(args.job_dir) / 'job.json'
job = json.loads(job_file.read_text(encoding='utf-8'))
job.update(
    status='failed',
    error='ONNX 1.20.0 缺少 onnx.mapping',
    error_code='RKNN_ONNX_DEPENDENCY_INCOMPATIBLE',
    solution='请在 RKNN Python 环境中安装 onnx==1.18.0',
)
job_file.write_text(json.dumps(job, ensure_ascii=False), encoding='utf-8')
raise RuntimeError('Traceback: simulated internal RKNN stack')
""",
        encoding="utf-8",
    )
    client = FakeClient()
    runner = AgentConversionRunner(
        client,
        AgentExecutionWorkdir(tmp_path / "state"),
        runtime_root=runtime_root,
        ultralytics_python=sys.executable,
        rknn_python=sys.executable,
        transfer_session=FakeSession(source),
        heartbeat_interval=60,
        process_poll_interval=0.05,
    )
    outcome = runner.run(_rknn_lease(source))
    assert outcome.status == "FAILED"
    assert "RKNN_ONNX_DEPENDENCY_INCOMPATIBLE" in outcome.error
    assert "onnx.mapping" in outcome.error
    assert "onnx==1.18.0" in outcome.error
    assert "Traceback" not in outcome.error
    assert not any(event[0] == "prepare" for event in client.events)
    assert client.finish_calls[-1]["status"] == "FAILED"


def test_agent_forwards_completed_worker_execution_evidence_without_inventing_dtype(tmp_path):
    source=b"portable-rknn-source-model";root=tmp_path/"runtime";root.mkdir()
    facts={"resolved_precision":"fp16","compiler_precision":"do_quantization=false","artifact_precision":None,"compiler_completed":True}
    _rknn_worker_script(root,execution_evidence=facts)
    client=FakeClient()
    runner=AgentConversionRunner(client,AgentExecutionWorkdir(tmp_path/"state"),runtime_root=root,
        ultralytics_python=sys.executable,rknn_python=sys.executable,transfer_session=FakeSession(source),
        heartbeat_interval=60,process_poll_interval=0.05)
    outcome=runner.run(_rknn_lease(source))
    assert outcome.status=="BLOCKED_BY_HARDWARE"
    confirm=next(event for event in client.events if event[0]=="confirm")
    assert confirm[1]["execution_evidence"]==facts

def test_conversion_runner_restart_fences_unverified_pre_spawn_intent(tmp_path):
    source = b"portable-source-model"
    current = _lease(source)
    workdirs = AgentExecutionWorkdir(tmp_path / "state")
    workdirs.prepare(current)
    marker = workdirs.begin_process_launch(current)
    runtime_root = tmp_path / "runtime-unknown-launch"
    runtime_root.mkdir()
    _worker_script(runtime_root)
    client = FakeClient()
    runner = AgentConversionRunner(
        client, workdirs,
        runtime_root=runtime_root,
        ultralytics_python=sys.executable,
        transfer_session=FakeSession(source),
        heartbeat_interval=60,
    )
    assert runner.ready is False
    assert "launch outcome is unverified" in runner.recovery_error
    with pytest.raises(RemoteExecutionFenced, match="launch outcome is unverified"):
        runner.run(current)
    assert marker.is_file()
    assert client.finish_calls == []

def test_conversion_normal_exit_must_verify_process_group_before_result_publication(tmp_path):
    """A successful converter leader is insufficient when child-stop proof fails."""
    source = b"portable-source-model"
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    _worker_script(runtime_root)
    client = FakeClient()
    session = FakeSession(source)
    workdirs = AgentExecutionWorkdir(tmp_path / "state")
    runner = AgentConversionRunner(
        client, workdirs,
        runtime_root=runtime_root,
        ultralytics_python=sys.executable,
        transfer_session=session,
        heartbeat_interval=60,
        process_poll_interval=0.05,
    )

    class UnverifiableGroup:
        def terminate_tree(self, identity, timeout=8.0):
            raise PermissionError("converter descendant termination cannot be verified")

    runner.controller = UnverifiableGroup()
    with pytest.raises(RemoteExecutionFenced, match="cleanup could not be verified"):
        runner.run(_lease(source))

    assert not session.puts
    assert not client.finish_calls
    assert not any(event[0] in {"prepare", "confirm", "finalize"} for event in client.events)
    records = workdirs.list_process_identities()
    assert len(records) == 1
    assert records[0]["task_id"] == "convert-agent-task"
    assert records[0]["generation"] == 3
    assert (workdirs.root / "executions" / "convert-agent-task" / "3" /
            "process-launch-intent.json").is_file()

def test_conversion_runner_blocks_unknown_training_launch_in_shared_state(tmp_path):
    source = b"portable-source-model"
    current = _lease(source)
    foreign = RemoteExecutionLease(
        task_id="foreign-training", kind="TRAINING",
        project_id=current.project_id, generation=1,
        lease_token=current.lease_token, lease_expires_at=current.lease_expires_at,
        worker_id=current.worker_id, payload={}, assignment={}, transport={},
    )
    workdirs = AgentExecutionWorkdir(tmp_path / "shared-agent-state")
    workdirs.prepare(foreign)
    marker = workdirs.begin_process_launch(foreign)
    client = FakeClient()
    runner = AgentConversionRunner(
        client, workdirs, runtime_root=tmp_path,
        ultralytics_python=sys.executable, transfer_session=FakeSession(source),
        heartbeat_interval=60,
    )
    assert runner.ready is False
    assert "TRAINING" in runner.recovery_error
    with pytest.raises(RemoteExecutionFenced, match="launch outcome is unverified"):
        runner.run(current)
    assert marker.is_file()
    assert not client.finish_calls

@pytest.mark.skipif(os.name != "nt", reason="Windows persistent Agent stop-proof gate")
def test_windows_conversion_restart_never_erases_persisted_pid_without_job_object(tmp_path):
    source = b"portable-source-model"
    current = _lease(source)
    workdirs = AgentExecutionWorkdir(tmp_path / "agent-state")
    workspace = workdirs.prepare(current)
    identity = ProcessIdentity(pid=2_147_483_647, create_time=12345.5, command_hash="b" * 64)
    record = workdirs.persist_process_identity(current, identity)

    runner = AgentConversionRunner(
        object(), workdirs,
        runtime_root=tmp_path, ultralytics_python=sys.executable,
        transfer_session=FakeSession(source),
    )
    assert runner.ready is False
    assert "Job Object" in runner.recovery_error
    assert current.task_id in runner.recovery_error
    assert record.is_file()
    assert workdirs.list_process_identities()[0]["generation"] == current.generation
    with pytest.raises(ValueError, match="unverified process identity"):
        workdirs.cleanup(current)
    assert workspace.is_dir()


class FakeAssignedClient(FakeClient):
    """Single-slot execution whose original Assignment carried a real GPU."""

    def __init__(self, *, confirm=True, assignment_generation=7,
                 gpu_uuid="GPU-real", execution_slots=1):
        super().__init__()
        self.confirm = bool(confirm)
        self.assignment_generation = int(assignment_generation)
        self.gpu_uuid = str(gpu_uuid)
        self.execution_slots = int(execution_slots)

    def execution_status(self, task_id):
        status = super().execution_status(task_id)
        status.update({
            "execution_slots": self.execution_slots,
            "assignment_state": "RELEASED",
            "assignment_generation": self.assignment_generation,
        })
        if self.execution_slots == 2:
            status.update({
                "hold_state": "RELEASED",
                "hold_execution_attempt": 3,
                "hold_assignment_generation": self.assignment_generation,
                "hold_gpu_uuid": self.gpu_uuid,
                "proof_type": "PROCESS_STOP_VERIFIED",
                "proof_sha256": "f" * 64,
            })
        return status

    def finish(self, lease, status, *, result_ref=None, error=None, accepted=None):
        body = super().finish(lease, status, result_ref=result_ref, error=error)
        if not self.confirm:
            # The ACK claims success but the control plane did not settle it.
            self.status = "RUNNING"
        return body


def _assigned_lease(source_bytes, *, generation=3, assignment_generation=7,
                    gpu_uuid="GPU-real", execution_slots=1):
    from dataclasses import replace

    return replace(
        _lease(source_bytes),
        generation=int(generation),
        execution_slots=int(execution_slots),
        assignment={
            "generation": int(assignment_generation),
            "resolved_execution_config": {"selected_gpu": {"uuid": str(gpu_uuid)}},
        },
    )


def test_conversion_stop_evidence_binds_the_real_assignment_gpu(tmp_path):
    """The witness must name the Assignment GPU, not an invented field."""
    source = b"portable-source-model"
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    _worker_script(runtime_root)
    client = FakeAssignedClient(confirm=False)
    workdirs = AgentExecutionWorkdir(tmp_path / "state")
    runner = AgentConversionRunner(
        client,
        workdirs,
        runtime_root=runtime_root,
        ultralytics_python=sys.executable,
        transfer_session=FakeSession(source),
        heartbeat_interval=60,
        process_poll_interval=0.05,
    )

    with pytest.raises(RemoteExecutionFenced, match="did not confirm the conversion"):
        runner.run(_assigned_lease(source))

    evidence = json.loads(
        (tmp_path / "state" / "executions" / "convert-agent-task" / "3" /
         "process-stop-verified.json").read_text(encoding="utf-8")
    )
    assert evidence["assignment_generation"] == 7
    assert evidence["gpu_uuid"] == "GPU-real"
    assert evidence["execution_slots"] == 1
    assert evidence["proof_type"] == "PROCESS_STOP_VERIFIED"
    # Unsettled: the workdir and its recovery evidence are retained.
    assert (tmp_path / "state" / "executions" / "convert-agent-task" / "3").is_dir()
    assert workdirs.read_process_identity(_assigned_lease(source)) is not None


def test_conversion_settled_assignment_cleans_evidence_and_workdir(tmp_path):
    source = b"portable-source-model"
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    _worker_script(runtime_root)
    client = FakeAssignedClient(confirm=True)
    workdirs = AgentExecutionWorkdir(tmp_path / "state")
    runner = AgentConversionRunner(
        client,
        workdirs,
        runtime_root=runtime_root,
        ultralytics_python=sys.executable,
        transfer_session=FakeSession(source),
        heartbeat_interval=60,
        process_poll_interval=0.05,
    )

    outcome = runner.run(_assigned_lease(source))

    assert outcome.status == "SUCCEEDED"
    assert not (
        tmp_path / "state" / "executions" / "convert-agent-task" / "3"
    ).exists()


def test_conversion_rejects_a_finish_body_for_another_terminal_status(tmp_path):
    """A contradictory ACK is fail-closed even if the request looked applied."""
    source = b"portable-source-model"
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    _worker_script(runtime_root)
    client = FakeClient()

    def contradictory_finish(lease, status, *, result_ref=None, error=None, accepted=None):
        client.finish_calls.append({"status": status, "result_ref": result_ref, "error": error})
        client.status = "FAILED"
        return {"task": {"task_id": lease.task_id, "status": "FAILED", "attempt": lease.generation}}

    client.finish = contradictory_finish
    workdirs = AgentExecutionWorkdir(tmp_path / "state")
    runner = AgentConversionRunner(
        client,
        workdirs,
        runtime_root=runtime_root,
        ultralytics_python=sys.executable,
        transfer_session=FakeSession(source),
        heartbeat_interval=60,
        process_poll_interval=0.05,
    )

    with pytest.raises(RemoteExecutionFenced):
        runner.run(_lease(source))
    assert (tmp_path / "state" / "executions" / "convert-agent-task" / "3").is_dir()


def test_conversion_lost_finish_response_is_verified_and_not_downgraded(tmp_path):
    """The committed success survives a lost response instead of becoming FAILED."""
    source = b"portable-source-model"
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    _worker_script(runtime_root)
    client = FakeClient()
    client.finish_raises = True
    client.commit_before_raise = True
    workdirs = AgentExecutionWorkdir(tmp_path / "state")
    runner = AgentConversionRunner(
        client,
        workdirs,
        runtime_root=runtime_root,
        ultralytics_python=sys.executable,
        transfer_session=FakeSession(source),
        heartbeat_interval=60,
        process_poll_interval=0.05,
    )

    outcome = runner.run(_lease(source))

    assert outcome.status == "SUCCEEDED"
    # Exactly one finish attempt; the committed result was never overwritten.
    assert [call["status"] for call in client.finish_calls] == ["SUCCEEDED"]
    assert not (
        tmp_path / "state" / "executions" / "convert-agent-task" / "3"
    ).exists()


def test_conversion_nested_cancel_is_not_reported_without_confirmation(tmp_path, monkeypatch):
    """The nested cancellation branch must never claim CANCELLED locally."""
    source = b"portable-source-model"
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    _worker_script(runtime_root)
    client = FakeClient()
    client.finish_raises = True
    workdirs = AgentExecutionWorkdir(tmp_path / "state")
    runner = AgentConversionRunner(
        client,
        workdirs,
        runtime_root=runtime_root,
        ultralytics_python=sys.executable,
        transfer_session=FakeSession(source),
        heartbeat_interval=60,
        process_poll_interval=0.05,
    )
    entered = []

    def download_then_cancel(contract, destination, monitor):
        # Enter the generic download failure handler first; only its nested
        # activity check observes cancellation. Shutdown would fence earlier.
        entered.append("download")
        monitor.cancel_requested.set()
        raise AgentConversionRuntimeError("injected source download failure")

    monkeypatch.setattr(runner, "_download", download_then_cancel)
    with pytest.raises(RemoteExecutionFenced, match="did not confirm.*cancellation"):
        runner.run(_lease(source))
    assert entered == ["download"]
    assert [call["status"] for call in client.finish_calls] == ["CANCELLED"]
    assert client.status == "RUNNING"


@pytest.mark.parametrize("hazard", ["boundary", "intent"])
def test_conversion_unknown_launch_cannot_publish_terminal_state(tmp_path, hazard):
    source = b"portable-source-model"
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    _worker_script(runtime_root)
    client = FakeClient()
    workdirs = AgentExecutionWorkdir(tmp_path / "state")
    runner = AgentConversionRunner(client, workdirs, runtime_root=runtime_root,
                                   ultralytics_python=sys.executable,
                                   transfer_session=FakeSession(source))
    lease = _lease(source)
    workdirs.prepare(lease)
    if hazard == "boundary":
        runner._launch_boundary_entered = True
    else:
        workdirs.begin_process_launch(lease)
    assert runner._execution_record(lease) is None
    assert runner._finish_best_effort(lease, "FAILED", error="unknown launch") is None
    assert client.finish_calls == []
    if hazard == "intent":
        assert workdirs.read_process_launch_intent(lease) is not None
