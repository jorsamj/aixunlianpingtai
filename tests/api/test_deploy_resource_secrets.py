import json

from platform_core.secrets import MemorySecretStore


def test_remote_deploy_api_key_is_secret_and_used_for_health_check(client, monkeypatch, tmp_path):
    import app as app_module

    secret = "deploy-secret-123456"
    resource_file = tmp_path / "deploy_resources.json"
    resource_file.write_text("[]", encoding="utf-8")
    monkeypatch.setattr(app_module, "DEPLOY_RESOURCES_FILE", resource_file)
    monkeypatch.setattr(app_module, "MODEL_SECRET_STORE", MemorySecretStore())

    created = client.post("/api/v39/deploy/resources", json={
        "name": "远程 RKNN 转换节点",
        "kind": "rockchip",
        "mode": "remote",
        "base_url": "http://converter.local",
        "api_key": secret,
    })
    assert created.status_code == 200, created.text
    resource_id = created.json()["id"]
    assert secret not in created.text
    assert "secret_ref" not in created.text
    assert created.json()["has_api_key"] is True
    assert secret not in resource_file.read_text(encoding="utf-8")
    assert json.loads(resource_file.read_text(encoding="utf-8"))[0]["secret_ref"].startswith("xjalgo:deploy-resource:")

    class Response:
        ok = True
        text = "{}"

        @staticmethod
        def json():
            return {"targets": ["rockchip"], "version": "server-2.3", "supported_chips": ["rk3588"],
                    "supported_precisions": ["fp16", "int8"],
                    "tools": {"rknn_version": "2.3", "supported_chips": ["rk3588"],
                              "supported_precisions": ["fp16", "int8"]}}

    def fake_get(url, *, headers, timeout):
        assert url == "http://converter.local/api/deploy/health"
        assert headers["X-API-Key"] == secret
        return Response()

    monkeypatch.setattr(app_module.requests, "get", fake_get)
    detected = client.post(f"/api/v39/deploy/resources/{resource_id}/detect")
    assert detected.status_code == 200, detected.text
    assert detected.json()["status"] == "ready"
    assert secret not in detected.text
    assert "secret_ref" not in detected.text

    listed = client.get("/api/v39/deploy/resources")
    assert secret not in listed.text
    assert "secret_ref" not in listed.text


def test_deployment_reads_mask_legacy_credentials_without_migrating_them(client, monkeypatch, tmp_path):
    import app as app_module
    from types import SimpleNamespace

    secret = "legacy-fixture-credential-8721"
    path = tmp_path / "deploy_resources.json"
    rows = [{
        "id": "legacy-read", "name": "旧版远程算能", "kind": "sophon", "mode": "remote",
        "base_url": "http://isolated.invalid:8030", "api_key": secret, "status": "ready",
        "last_checked_at": app_module.now_iso(), "targets": ["sophon"],
    }]
    original = json.dumps(rows).encode()
    path.write_bytes(original)
    stamp = path.stat().st_mtime_ns
    calls = []
    secrets = MemorySecretStore()

    def record_secret(reference, value):
        calls.append(("set", reference))
        MemorySecretStore.set(secrets, reference, value)

    def probe(_url, *, headers, timeout):
        assert headers["X-API-Key"] == secret
        calls.append(("probe", timeout))
        return SimpleNamespace(ok=True, json=lambda: {
            "targets": ["sophon"], "tools": {"sophon": {
                "available": True, "version": "1.30.2", "supported_chips": ["bm1684x"],
                "supported_precisions": ["fp16"],
            }},
        })

    monkeypatch.setattr(secrets, "set", record_secret)
    monkeypatch.setattr(app_module, "MODEL_SECRET_STORE", secrets)
    monkeypatch.setattr(app_module, "DEPLOY_RESOURCES_FILE", path)
    monkeypatch.setattr(app_module, "_builtin_deploy_resources", lambda: [])
    monkeypatch.setattr(app_module, "_known_builtin_deploy_resources", lambda: [])
    monkeypatch.setattr(app_module.requests, "get", probe)
    root = "/api/v39/deploy/resources"
    for route in (root + "?detect_missing=false", root, "/api/v41/deploy/plugins", root + "/legacy-read/detect/status"):
        response = client.get(route)
        assert response.status_code == 200, response.text
        assert secret not in response.text and "secret_ref" not in response.text
        payload = response.json()
        if route == "/api/v41/deploy/plugins":
            resource = next(row for row in payload["items"] if row["id"] == "sophon")["resources"][0]
        elif route.endswith("/status"):
            resource = payload
        else:
            resource = next(row for row in payload["items"] if row["id"] == "legacy-read")
        assert resource["id"] == "legacy-read"
        assert resource["has_api_key"] is True and resource["api_key_masked"] == "leg****8721"
        assert path.read_bytes() == original and path.stat().st_mtime_ns == stamp
        assert not calls

    monkeypatch.setattr(app_module, "_resolve_deploy_source", lambda *_: {"kind": "imported", "path": "isolated.pt"})
    response = client.post("/api/v39/projects/isolated/deploy/resolve", json={
        "source_id": "model-1", "target": "sophon", "resource_id": "legacy-read",
        "params": {"local_vendor_id": "missing", "local_chip_id": "missing"},
    })
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview["ready"] is False
    assert preview["resource_detection"]["state"] == "available"
    assert path.read_bytes() == original and path.stat().st_mtime_ns == stamp
    assert not calls

    detected = client.post(root + "/legacy-read/detect")
    assert detected.status_code == 200 and detected.json()["status"] == "ready"
    assert [action for action, _ in calls] == ["set", "probe"]
    saved = json.loads(path.read_bytes())[0]
    assert "api_key" not in saved and secrets.get(saved["secret_ref"]) == secret


def test_deploy_resource_rejects_hidden_location_or_vendor_fields_before_side_effects(client, monkeypatch, tmp_path):
    import app as app_module

    resource_file = tmp_path / "deploy_resources.json"
    resource_file.write_text("[]", encoding="utf-8")
    monkeypatch.setattr(app_module, "DEPLOY_RESOURCES_FILE", resource_file)
    monkeypatch.setattr(app_module, "MODEL_SECRET_STORE", MemorySecretStore())
    invalid = [
        {"mode": "local", "base_url": "http://leftover.invalid", "api_key": "private-local-leftover"},
        {"mode": "agent", "python_path": "/private/agent-python"},
        {"mode": "agent", "base_url": "http://leftover.invalid"},
        {"mode": "remote", "tool_root": "/private/remote-local-path"},
        {"mode": "local", "kind": "tensorrt", "atc_path": "/private/other-vendor"},
    ]
    for extra in invalid:
        response = client.post("/api/v39/deploy/resources", json={"name": "不应登记", "kind": "rknn", **extra})
        assert response.status_code == 422, (extra, response.text)
        assert resource_file.read_text(encoding="utf-8") == "[]"
    local_tensorrt = client.post("/api/v39/deploy/resources", json={
        "name": "隔离 TensorRT", "kind": "tensorrt", "mode": "local",
        "python_path": "/isolated/python", "tool_root": "/isolated/tools", "trtexec_path": "/isolated/trtexec",
    })
    assert local_tensorrt.status_code == 200, local_tensorrt.text
    resource_id = local_tensorrt.json()["id"]
    rejected_update = client.put(f"/api/v39/deploy/resources/{resource_id}", json={
        "name": "错误切换", "kind": "tensorrt", "mode": "local", "atc_path": "/private/absorb-path",
    })
    assert rejected_update.status_code == 422
    persisted = json.loads(resource_file.read_text(encoding="utf-8"))[0]
    assert persisted["trtexec_path"] == "/isolated/trtexec"
    assert persisted["atc_path"] == ""


def test_remote_secret_is_reused_only_for_same_remote_identity_and_detached_for_local_agent(client, monkeypatch, tmp_path):
    import app as app_module

    resource_file = tmp_path / "deploy_resources.json"
    resource_file.write_text("[]", encoding="utf-8")
    secrets = MemorySecretStore()
    monkeypatch.setattr(app_module, "DEPLOY_RESOURCES_FILE", resource_file)
    monkeypatch.setattr(app_module, "MODEL_SECRET_STORE", secrets)
    created = client.post("/api/v39/deploy/resources", json={
        "name": "远程资源", "kind": "rockchip", "mode": "remote",
        "base_url": "http://one.invalid:8030", "api_key": "fixture-secret-one",
    })
    assert created.status_code == 200, created.text
    resource_id = created.json()["id"]
    persisted = json.loads(resource_file.read_text(encoding="utf-8"))[0]
    reference = persisted["secret_ref"]
    assert secrets.get(reference) == "fixture-secret-one"

    kept = client.put(f"/api/v39/deploy/resources/{resource_id}", json={
        "name": "只改显示名", "kind": "rockchip", "mode": "remote",
        "base_url": "http://one.invalid:8030", "api_key": "",
    })
    assert kept.status_code == 200 and kept.json()["has_api_key"] is True
    assert json.loads(resource_file.read_text(encoding="utf-8"))[0]["secret_ref"] == reference

    changed_url = client.put(f"/api/v39/deploy/resources/{resource_id}", json={
        "name": "改地址", "kind": "rockchip", "mode": "remote",
        "base_url": "http://two.invalid:8030", "api_key": "",
    })
    assert changed_url.status_code == 200 and changed_url.json()["has_api_key"] is False
    assert "secret_ref" not in json.loads(resource_file.read_text(encoding="utf-8"))[0]
    assert secrets.get(reference) == "fixture-secret-one", "detaching a live reference must not delete historical secret bytes"

    rebound = client.put(f"/api/v39/deploy/resources/{resource_id}", json={
        "name": "重新绑定", "kind": "rockchip", "mode": "remote",
        "base_url": "http://two.invalid:8030", "api_key": "fixture-secret-two",
    })
    assert rebound.status_code == 200 and rebound.json()["has_api_key"] is True
    new_persisted = json.loads(resource_file.read_text(encoding="utf-8"))[0]
    assert secrets.get(new_persisted["secret_ref"]) == "fixture-secret-two"

    to_agent = client.put(f"/api/v39/deploy/resources/{resource_id}", json={
        "name": "改 Agent", "kind": "rockchip", "mode": "agent",
    })
    assert to_agent.status_code == 200 and to_agent.json()["has_api_key"] is False
    assert "secret_ref" not in json.loads(resource_file.read_text(encoding="utf-8"))[0]
    assert secrets.get(new_persisted["secret_ref"]) == "fixture-secret-two"

    to_remote_without_key = client.put(f"/api/v39/deploy/resources/{resource_id}", json={
        "name": "无凭据远程", "kind": "rockchip", "mode": "remote", "base_url": "http://three.invalid:8030",
    })
    assert to_remote_without_key.status_code == 200
    assert to_remote_without_key.json()["has_api_key"] is False
    assert "secret_ref" not in json.loads(resource_file.read_text(encoding="utf-8"))[0]


def test_remote_identity_treats_trailing_slash_and_surrounding_space_as_same_service(client, monkeypatch, tmp_path):
    import app as app_module

    resource_file = tmp_path / "deploy_resources.json"
    resource_file.write_text("[]", encoding="utf-8")
    secrets = MemorySecretStore()
    monkeypatch.setattr(app_module, "DEPLOY_RESOURCES_FILE", resource_file)
    monkeypatch.setattr(app_module, "MODEL_SECRET_STORE", secrets)
    created = client.post("/api/v39/deploy/resources", json={
        "name": "等价地址远程", "kind": "rockchip", "mode": "remote",
        "base_url": "  http://same-remote.invalid:8030/  ", "api_key": "fixture-secret-same",
    })
    assert created.status_code == 200, created.text
    assert created.json()["base_url"] == "http://same-remote.invalid:8030"
    resource_id = created.json()["id"]
    persisted = json.loads(resource_file.read_text(encoding="utf-8"))[0]
    reference = persisted["secret_ref"]
    persisted.update(status="ready", targets=["rockchip"], supported_chips=["rk3588"],
                     supported_precisions=["fp16"], version="2.3.2", remote_health={"config_revision": "rev"})
    resource_file.write_text(json.dumps([persisted]), encoding="utf-8")
    kept = client.put(f"/api/v39/deploy/resources/{resource_id}", json={
        "name": "等价地址远程", "kind": "rockchip", "mode": "remote",
        "base_url": "http://same-remote.invalid:8030/", "api_key": "",
    })
    assert kept.status_code == 200, kept.text
    assert kept.json()["base_url"] == "http://same-remote.invalid:8030"
    assert kept.json()["status"] == "ready" and kept.json()["has_api_key"] is True
    assert json.loads(resource_file.read_text(encoding="utf-8"))[0]["secret_ref"] == reference
    assert secrets.get(reference) == "fixture-secret-same"
