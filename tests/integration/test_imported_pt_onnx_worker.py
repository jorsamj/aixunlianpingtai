import json
import subprocess
import sys
from pathlib import Path

import app as app_module
from platform_core.algorithms import save_algorithms


def test_imported_pt_onnx_worker_produces_a_real_artifact(client):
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
            "id": "v1", "version_name": "v1", "pretrained_eligible": True,
            "pretrained_model_path": str(checkpoint), "pretrained_framework": "ultralytics",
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
    subprocess.run(
        [sys.executable, str(Path(app_module.BASE_DIR) / "deployment_worker.py"),
         "--job-dir", str(job_dir)],
        check=True, capture_output=True, timeout=300,
    )
    record = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    outputs = [row for row in record.get("outputs") or [] if Path(str(row.get("path"))).is_file()]
    assert outputs, record
    assert any(Path(str(row["path"])).suffix.lower() == ".onnx" for row in outputs)
