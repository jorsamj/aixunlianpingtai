def test_missing_label_uses_actionable_error_contract(client):
    response = client.get("/api/v54/projects/not-found/label-schema")
    assert response.status_code == 404
    body = response.json()
    assert body["ok"] is False
    assert body["code"]
    assert body["message"]
    assert body["detail"]
    assert "solution" in body


def test_validation_error_uses_same_contract(client):
    response = client.post("/api/projects", json={})
    assert response.status_code == 422
    body = response.json()
    assert body["ok"] is False
    assert body["code"] == "VALIDATION_ERROR"
    assert body["message"] == "提交的数据不完整或格式不正确"
    assert body["detail"]
    assert body["solution"]


def test_validation_error_never_echoes_rejected_credentials_or_input_context(client, caplog):
    import json
    import logging
    sentinel = "synthetic-credential-never-real-9f3c7a"
    invalid_local = {"name":"隔离资源","kind":"rockchip","mode":"local",
                     "python_path":"/isolated/python","api_key":sentinel}
    with caplog.at_level(logging.DEBUG):
        responses = [
            client.post("/api/v39/deploy/resources", json=invalid_local),
            client.put("/api/v39/deploy/resources/isolated-missing-resource", json=invalid_local),
            client.post("/api/v66/projects/p/conversion-environment/discover",
                        json={"mode":"local","source":"agent","api_key":sentinel}),
        ]
    assert [response.status_code for response in responses] == [422, 422, 422]
    for response in responses:
        body = response.json()
        assert body["ok"] is False and body["code"] == "VALIDATION_ERROR"
        assert body["message"] == "提交的数据不完整或格式不正确"
        assert body["solution"]
        assert sentinel not in response.text
        detail = json.loads(body["detail"])
        assert detail and all(set(item) <= {"type","loc","msg"} for item in detail)
        assert all(item.get("loc") and item.get("msg") for item in detail)
    assert sentinel not in caplog.text


def test_validation_error_keeps_non_sensitive_required_field_location_and_reason(client):
    import json
    response = client.post("/api/projects", json={})
    detail = json.loads(response.json()["detail"])
    assert detail and any("required" in str(item.get("type","")) or "缺少" in str(item.get("msg","")) or item.get("loc") for item in detail)


def test_health_reports_one_consistent_runtime_and_ui_version(client):
    body = client.get("/api/health").json()

    assert body["ui"] == f"v{body['version']}"
