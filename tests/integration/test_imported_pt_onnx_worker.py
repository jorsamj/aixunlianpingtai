import json
import subprocess
import sys
from pathlib import Path

import app as app_module
from platform_core.algorithms import save_algorithms


def test_imported_pt_onnx_worker_produces_a_real_artifact(client, tmp_path, monkeypatch):
    publish_requests = []
    monkeypatch.setattr(
        "platform_core.external_publish_request.request_external_auto_publish_for_conversion_if_enabled",
        lambda **kwargs: publish_requests.append(kwargs) or True,
    )
    project = client.post("/api/projects", json={"name": "imported conversion run"}).json()
    project_id = project["id"]
    project_dir = Path(app_module.project_dir(project_id))
    checkpoint = project_dir / "history.pt"
    subprocess.run(
        [sys.executable, "-c",
         "from ultralytics import YOLO; import sys; YOLO('yolo11n.yaml').save(sys.argv[1])",
         str(checkpoint)],
        check=True, capture_output=True, timeout=120,
    )
    labels = [{"code": str(index), "class_id": index} for index in range(80)]
    save_algorithms(app_module.algorithms_file(project_id), [{
        "id": "a1", "name": "Imported", "algorithm_type": "yolo_ultralytics",
        "current_version_id": "", "versions": [{
            "id": "v1", "version_name": "v1", "pretrained_eligible": True, "pretrained_ready": True,
            "pretrained_security_status": "VERIFIED",
            "pretrained_model_path": str(checkpoint), "pretrained_framework": "ultralytics", "pretrained_sha256": __import__("hashlib").sha256(checkpoint.read_bytes()).hexdigest(), "pretrained_size_bytes": checkpoint.stat().st_size,
            "artifact_verified": True, "label_schema": labels, "class_count": 80,
            "model_input_contract": {},
        }],
    }])
    resolved = client.post(
        f"/api/v39/projects/{project_id}/deploy/resolve",
        json={"source_id": "version::a1::v1", "target": "onnx",
              "resource_id": "builtin_ultralytics", "params": {},
              "request_id": "conversion-run-request"},
    )
    assert resolved.status_code == 200, resolved.text
    body = resolved.json()
    assert body.get("ready") is True, body
    created = client.post(
        f"/api/v39/projects/{project_id}/deploy/jobs",
        json={"source_id": "version::a1::v1", "target": "onnx",
              "resource_id": "builtin_ultralytics", "params": body.get("params") or {},
              "request_id": "conversion-run-request"},
    )
    assert created.status_code == 200, created.text
    job = created.json()["job"]
    job_dir = project_dir / "deployment" / "jobs" / job["id"]
    from platform_core.deployment.conversion_tasks import run_conversion
    from platform_core.task_runtime import (
        ArtifactStore, FencedTaskRepository, TaskKind, TaskRecord, WorkerContext,
    )
    repository = FencedTaskRepository(tmp_path / "tasks.sqlite3")
    artifacts_store = ArtifactStore(tmp_path / "task-artifacts")
    task_id = "convert-handler"
    artifacts_store.atomic_write_json(task_id, "request.json", {
        "job_dir": str(job_dir),
        "worker_path": str(Path(app_module.BASE_DIR) / "deployment_worker.py"),
        "python_path": sys.executable,
    })
    repository.create(TaskRecord.new(task_id, project_id, TaskKind.MODEL_CONVERSION, "request.json", "cpu:conversion"))
    lease = repository.claim_next("worker-a", [TaskKind.MODEL_CONVERSION], set())
    assert lease is not None
    status, _result_ref = run_conversion(
        WorkerContext(lease.task, lease, repository, artifacts_store),
        data_dir=Path(app_module.DATA_DIR),
    )
    assert status.value == "SUCCEEDED", status
    record = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    outputs = [row for row in record.get("outputs") or [] if Path(str(row.get("path"))).is_file()]
    assert outputs, record
    assert any(Path(str(row["path"])).suffix.lower() == ".onnx" for row in outputs)
    from platform_core.model_artifacts import ModelArtifactRepository
    artifacts = ModelArtifactRepository(app_module.DATA_DIR).list(project_id=project_id, limit=50)
    assert any(str(row.get("file_name") or "").lower().endswith(".onnx") for row in artifacts), artifacts
    import onnx
    import onnxruntime
    onnx_path = Path(str(next(row["path"] for row in outputs if str(row["path"]).lower().endswith(".onnx"))))
    onnx.checker.check_model(onnx.load(str(onnx_path)))
    session = onnxruntime.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    assert session.get_inputs() and session.get_inputs()[0].shape[1] == 3
    import numpy as np
    import torch
    from ultralytics import YOLO
    input_meta = session.get_inputs()[0]
    tensor = np.random.default_rng(0).standard_normal(input_meta.shape).astype(np.float32)
    onnx_output = session.run(None, {input_meta.name: tensor})[0]
    pt_model = YOLO(str(checkpoint)).model.eval()
    with torch.no_grad():
        pt_output = pt_model(torch.from_numpy(tensor))
    if isinstance(pt_output, (list, tuple)):
        pt_output = pt_output[0]
    pt_array = pt_output.detach().cpu().numpy()
    assert onnx_output.shape == pt_array.shape, (onnx_output.shape, pt_array.shape)
    assert np.isfinite(onnx_output).all()
    assert float(np.max(np.abs(onnx_output - pt_array))) <= 0.05
    from ultralytics.utils.nms import non_max_suppression
    pt_det = non_max_suppression(torch.from_numpy(pt_array), conf_thres=0.05, iou_thres=0.7)[0]
    onnx_det = non_max_suppression(torch.from_numpy(onnx_output), conf_thres=0.05, iou_thres=0.7)[0]
    assert onnx_det.shape == pt_det.shape, (onnx_det.shape, pt_det.shape)
    if pt_det.numel():
        assert np.allclose(onnx_det.cpu().numpy(), pt_det.cpu().numpy(), atol=1e-2)
    assert publish_requests, "conversion completion must request the existing publish owner"
    request = publish_requests[0]
    assert request["project_id"] == project_id
    assert request["conversion_job"]["id"] == job["id"]
    detail = client.get(f"/api/v39/projects/{project_id}/deploy/jobs/{job['id']}")
    assert detail.status_code == 200, detail.text
    body = detail.json()
    payload = body.get("job", body)
    assert payload["source_meta"]["source_origin"] == "changlian_pretrained"
