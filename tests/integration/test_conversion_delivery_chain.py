"""End-to-end delivery truth: real worker result → real reader projection.

The point of this suite is that ``delivery_chain`` is not a UI-only mapping. A
real conversion worker produces the manifest, the real finalizer asks the real
artifact owner to register it, and the real conversion-history projection then
returns that chain to the page.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from platform_core.algorithms import save_algorithms
from platform_core.conversion_history import ConversionHistoryProjection
from platform_core.deployment.conversion_tasks import _finalize_conversion_job

ROOT = Path(__file__).resolve().parents[2]
PROJECT = "p1"
ALGORITHM = "ext_conv_delivery"
VERSION = "v-delivery"


class _FakeArtifacts:
    def __init__(self):
        self.values = {}

    def atomic_write_json(self, task_id, relative_path, value):
        self.values[(task_id, relative_path)] = value


class _FakeContext:
    def __init__(self, project_id=PROJECT):
        self.task = SimpleNamespace(task_id="conv-e2e", project_id=project_id)
        self.artifacts = _FakeArtifacts()

    def assert_current_execution(self):
        return self.task

    def heartbeat(self, **kwargs):
        pass


def _project(tmp_path: Path, *, with_version: bool = True) -> Path:
    data_dir = tmp_path / "data"
    project = data_dir / "projects" / PROJECT
    (project / "deployment" / "jobs").mkdir(parents=True)
    meta = {"labels": []}
    (project / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    versions = ([{"id": VERSION, "version_name": "20261207210354",
                  "training_status": "SUCCEEDED", "artifact_verified": True,
                  "framework": "ultralytics"}] if with_version else [])
    save_algorithms(project / "algorithms.json", [{
        "id": ALGORITHM, "name": "交付链路算法", "source_type": "EXTERNAL",
        "provider_type": "CHANGLIAN", "external_product_id": "1",
        "versions": versions, "version_operations": [],
    }])
    return data_dir


def test_sophon_candidate_does_not_enter_artifact_oss_or_external_publish_owners(tmp_path, monkeypatch):
    from platform_core.algorithms import list_algorithms
    from platform_core.model_artifacts import ModelArtifactService, refresh_conversion_artifact_registration
    from platform_core.task_runtime import TaskStatus

    data_dir = _project(tmp_path)
    project_dir = data_dir / "projects" / PROJECT
    job_id = "sophon-pending"
    job_file = project_dir / "deployment" / "jobs" / job_id / "job.json"
    candidate = job_file.parent / "work" / "candidate.bmodel"
    candidate.parent.mkdir(parents=True)
    candidate.write_bytes(b"unverified candidate")
    job = {
        "id": job_id, "project_id": PROJECT, "status": "failed", "target": "sophon",
        "error_code": "SOPHON_BMODEL_SIMULATION_TIMEOUT",
        "source_id": f"version::{ALGORITHM}::{VERSION}",
        "outputs": [{"path": str(candidate), "rel": "work/candidate.bmodel"}],
    }
    job_file.write_text(json.dumps(job), encoding="utf-8")
    algorithms_path = project_dir / "algorithms.json"
    service = ModelArtifactService(data_dir=data_dir, project_dir=lambda _: project_dir,
                                   algorithms_file=lambda _: algorithms_path, storage_sources_factory=lambda: None,
                                   storage_credentials_factory=lambda: None)
    algorithm, = list_algorithms(algorithms_path)

    def rejected_effect(*args, **kwargs):
        pytest.fail("unverified candidate reached a delivery side effect")

    monkeypatch.setattr(service, "ensure_uploaded", rejected_effect)
    monkeypatch.setattr("platform_core.external_publish_request.request_external_auto_publish_if_enabled",
                        rejected_effect)
    status, _ = _finalize_conversion_job(_FakeContext(), job_file, job,
                                         recovered_from_completed_work=False, data_dir=data_dir)
    assert status is TaskStatus.FAILED
    persisted = json.loads(job_file.read_text(encoding="utf-8"))
    assert persisted["delivery_chain"]["artifact_registration"]["status"] == "not_applicable"
    assert persisted["delivery_chain"]["publish_request"]["status"] == "not_requested"
    registered = refresh_conversion_artifact_registration(data_dir, PROJECT, ALGORITHM, VERSION, job_id)
    assert registered["artifacts_registered"] == 0
    summary = service.ingest_version(PROJECT, algorithm, algorithm["versions"][0])
    assert summary["discovered"] == summary["uploaded"] == 0


def _run_real_worker(tmp_path: Path, *, job_id: str = "conv-e2e") -> tuple[Path, dict]:
    """Run the real deployment_worker for an ONNX target (no vendor SDK needed)."""
    data_dir = tmp_path / "data"
    job_dir = data_dir / "projects" / PROJECT / "deployment" / "jobs" / job_id
    source_dir = job_dir / "source"
    source_dir.mkdir(parents=True, exist_ok=True)
    source = source_dir / "best.onnx"
    # A real one-input, one-output ONNX graph so the worker's own checker runs.
    import onnx
    from onnx import TensorProto, helper

    graph = helper.make_graph(
        [helper.make_node("Identity", ["images"], ["output0"])], "delivery",
        [helper.make_tensor_value_info("images", TensorProto.FLOAT, [1, 3, 64, 64])],
        [helper.make_tensor_value_info("output0", TensorProto.FLOAT, [1, 3, 64, 64])])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 12)])
    model.ir_version = 8
    onnx.save(model, source)
    import hashlib

    source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
    job = {
        "id": job_id, "project_id": PROJECT, "target": "onnx", "status": "queued",
        "source_id": f"version::{ALGORITHM}::{VERSION}",
        "source_path": str(source), "source_name": source.name,
        "source_trace": {"sha256": source_sha, "algorithm_id": ALGORITHM,
                         "version_id": VERSION, "label_codes": []},
        "source_meta": {"algorithm_id": ALGORITHM, "version_id": VERSION},
        "resource": {"id": "local", "name": "local", "python_path": sys.executable},
        "params": {"precision": "fp32"},
    }
    (job_dir / "job.json").write_text(json.dumps(job), encoding="utf-8")
    completed = subprocess.run(
        [sys.executable, str(ROOT / "deployment_worker.py"), "--job-dir", str(job_dir)],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="ignore",
        timeout=180, env=os.environ.copy())
    finished = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    assert completed.returncode == 0, completed.stderr[-2000:]
    assert finished["status"] == "done", finished.get("error")
    return job_dir, finished


def _read_history(data_dir: Path) -> dict:
    jobs_dir = data_dir / "projects" / PROJECT / "deployment" / "jobs"
    return ConversionHistoryProjection(refresh_seconds=0).query(
        jobs_dir, read_json=lambda path, default=None: json.loads(Path(path).read_text(encoding="utf-8"))
        if Path(path).is_file() else (default if default is not None else {}),
        page=1, page_size=20, force=True)


def test_a_real_conversion_reaches_the_page_with_a_registered_artifact(tmp_path):
    data_dir = _project(tmp_path)
    job_dir, finished = _run_real_worker(tmp_path)
    context = _FakeContext()
    status, _ = _finalize_conversion_job(
        context, job_dir / "job.json", finished,
        recovered_from_completed_work=False, data_dir=data_dir)
    assert status.value in {"SUCCEEDED", "BLOCKED_BY_HARDWARE"}
    job = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    registration = job["delivery_chain"]["artifact_registration"]
    assert registration["status"] == "registered", registration
    assert registration["artifacts_registered"] >= 1
    assert registration["artifact_ids"]
    # The persisted thread reaches the page through the real reader projection.
    page = _read_history(data_dir)
    record = next(row for row in page["items"] if row.get("id") == "conv-e2e")
    assert record["delivery_chain"]["artifact_registration"]["status"] == "registered"
    assert record["delivery_chain"]["publish_request"]["status"] in {"requested", "not_requested"}
    assert record["manifest_integrity"]["status"] == "digest_recorded"


def test_the_page_never_shows_an_empty_registration_as_success(tmp_path):
    data_dir = _project(tmp_path, with_version=False)
    job_dir, finished = _run_real_worker(tmp_path, job_id="conv-unbound-version")
    context = _FakeContext()
    _finalize_conversion_job(context, job_dir / "job.json", finished,
                             recovered_from_completed_work=False, data_dir=data_dir)
    page = _read_history(data_dir)
    record = next(row for row in page["items"] if row.get("id") == "conv-unbound-version")
    registration = record["delivery_chain"]["artifact_registration"]
    assert registration["status"] == "version_missing"
    assert registration["artifacts_registered"] == 0
    assert "不存在" in registration["reason"]


def test_a_legacy_job_without_delivery_evidence_reports_unknown_not_success(tmp_path):
    data_dir = _project(tmp_path)
    job_dir, finished = _run_real_worker(tmp_path, job_id="conv-legacy")
    # Simulate a historical record written before the delivery chain existed.
    for key in ("delivery_chain",):
        finished.pop(key, None)
    job_dir.joinpath("job.json").write_text(json.dumps(finished), encoding="utf-8")
    page = _read_history(data_dir)
    record = next(row for row in page["items"] if row.get("id") == "conv-legacy")
    assert "delivery_chain" not in record
    # No chain means "unknown", never "registered".
    assert record.get("manifest_integrity", {}).get("status") != "digest_verified"
