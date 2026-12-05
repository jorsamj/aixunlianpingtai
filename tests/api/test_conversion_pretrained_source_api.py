from pathlib import Path

import app as app_module
from platform_core.algorithms import save_algorithms


def test_conversion_source_api_lists_verified_pretrained_pt(client):
    project = client.post("/api/projects", json={"name": "conversion imported"}).json()
    project_dir = Path(app_module.project_dir(project["id"]))
    checkpoint = project_dir / "history.pt"
    checkpoint.write_bytes(b"pt")
    save_algorithms(app_module.algorithms_file(project["id"]), [{
        "id": "a1", "name": "Imported", "algorithm_type": "yolo_ultralytics",
        "current_version_id": "", "versions": [{
            "id": "v1", "version_name": "v1", "pretrained_eligible": True, "pretrained_ready": True,
            "pretrained_model_path": str(checkpoint), "pretrained_framework": "ultralytics", "pretrained_sha256": __import__("hashlib").sha256(checkpoint.read_bytes()).hexdigest(), "pretrained_size_bytes": checkpoint.stat().st_size,
        }],
    }])
    response = client.get(f"/api/v39/projects/{project['id']}/deploy/source-models")
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    item = next(row for row in items if row["id"] == "version::a1::v1")
    assert item["path"] == str(checkpoint)
    assert item["framework"] == "ultralytics"
