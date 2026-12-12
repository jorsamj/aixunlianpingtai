from pathlib import Path

import app as app_module
from platform_core.algorithms import save_algorithms


def test_imported_pt_can_be_resolved_for_onnx_conversion(client):
    project = client.post("/api/projects", json={"name": "conversion imported run"}).json()
    project_id = project["id"]
    project_dir = Path(app_module.project_dir(project_id))
    checkpoint = project_dir / "history.pt"
    checkpoint.write_bytes(b"pt")
    save_algorithms(app_module.algorithms_file(project_id), [{
        "id": "a1", "name": "Imported", "algorithm_type": "yolo_ultralytics",
        "current_version_id": "", "versions": [{
            "id": "v1", "version_name": "v1", "pretrained_eligible": True, "pretrained_ready": True,
            "pretrained_security_status": "VERIFIED",
            "pretrained_model_path": str(checkpoint), "pretrained_framework": "ultralytics", "pretrained_sha256": __import__("hashlib").sha256(checkpoint.read_bytes()).hexdigest(), "pretrained_size_bytes": checkpoint.stat().st_size,
            "artifact_verified": True, "label_schema": [{"code": "fire", "class_id": 0}],
            "model_input_contract": {},
        }],
    }])
    response = client.post(
        f"/api/v39/projects/{project_id}/deploy/resolve",
        json={"source_id": "version::a1::v1", "target": "onnx",
              "resource_id": "builtin_ultralytics", "params": {},
              "request_id": "conversion-request-1"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert "ready" in body and "status" in body
    assert body.get("status") != "source_missing"
