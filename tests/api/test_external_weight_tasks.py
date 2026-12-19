def test_create_external_weight_download_task(client):
    project = client.post("/api/projects", json={"name": "external weights"}).json()
    response = client.post(
        f"/api/v63/external-algorithm-platform/projects/{project['id']}"
        "/external-weights/download-task?limit=5",
    )
    assert response.status_code == 200, response.text
    task = response.json()["task"]
    assert task["kind"] == "EXTERNAL_WEIGHT_DOWNLOAD"
    assert task["project_id"] == project["id"]
    assert task["status"] == "QUEUED"
