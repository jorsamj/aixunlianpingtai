def test_publish_rejects_malformed_request_id(client):
    project = client.post("/api/projects", json={"name": "publish identity"}).json()
    response = client.post(
        f"/api/v64/external-publish/projects/{project['id']}/algorithms/a/versions/v/publish",
        json={"request_id": "bad id with spaces"},
    )
    assert response.status_code == 422
