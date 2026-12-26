from __future__ import annotations


def test_local_mother_model_uses_actual_http_admission_without_remote_agent(client, seeded_project, monkeypatch):
    import hashlib
    import io
    import sys
    import time
    import uuid
    import zipfile
    from pathlib import Path

    import app as platform
    from platform_core import mother_model_assets
    from tests.api.test_training_request import _freeze_admitted_training, _training_create_replay_fixture

    project_id, payload = _training_create_replay_fixture(client, seeded_project)
    selected = client.post("/api/ultralytics_env/select", json={"python_path": sys.executable})
    assert selected.status_code == 200, selected.text
    assert client.get("/api/v63/base-models/node-inventory").json()["items"] == []
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("archive/data.pkl", b"isolated pinned release bytes" * 100)
    body = archive.getvalue()
    digest = hashlib.sha256(body).hexdigest()
    filename = "yolo11s.pt"
    monkeypatch.setattr(mother_model_assets, "_OFFICIAL_YOLO11_DETECT", {filename: (len(body), digest)})

    def upload(name, content):
        response = client.post("/api/v63/base-models/upload", files={"file": (name, content, "application/octet-stream")})
        assert response.status_code == 200, response.text
        return response.json()

    unverified = upload("unverified-uat.pt", b"invalid" * 200)
    blocked = client.post(f"/api/v12/projects/{project_id}/train/start", json={**payload, "model": f"asset:{unverified['asset_id']}"})
    assert blocked.status_code == 409 and blocked.json()["code"] == "TRAINING_MOTHER_MODEL_NOT_VERIFIED"
    assert client.post(f"/api/v63/base-models/assets/{unverified['asset_id']}/verify").json()["accepted"] is True
    deadline = time.monotonic() + 3
    while True:
        assets = client.get("/api/v63/base-models/assets").json()["items"]
        unverified_row = next(row for row in assets if row["asset_id"] == unverified["asset_id"])
        if unverified_row["validation_status"] != "CHECKING" or time.monotonic() >= deadline:
            break
        time.sleep(0.05)
    assert unverified_row["validation_status"] == "INVALID"
    assert client.post(f"/api/v12/projects/{project_id}/train/start", json={**payload, "model": f"asset:{unverified['asset_id']}"}).status_code == 409
    registered = upload(filename, body)
    reference = f"asset:{registered['asset_id']}"
    listed = client.get("/api/v63/base-models/assets").json()["items"]
    assert next(row for row in listed if row["asset_id"] == registered["asset_id"])["local_usage"]["status"] == "AVAILABLE"
    options_payload = client.get("/api/training_options", params={"project_id": project_id}).json()
    options = options_payload["targets"]
    # CLOSE-03: the platform presets are editable but the agreed defaults stay.
    presets = options_payload["training_presets"]
    full_first = presets["modes"]["full"]["first"]
    quick_first = presets["modes"]["quick"]["first"]
    assert (full_first["epochs"], full_first["imgsz"], full_first["workers"]) == (250, 800, 12)
    assert (quick_first["epochs"], quick_first["imgsz"]) == (30, 640)
    assert presets["modes"]["complex"]["iteration"]["epochs"] == 150
    # The editable template exposes only fields the training request supports,
    # with valid values and a real revision; batch/cache stay with the Worker.
    for stage in (full_first, quick_first, presets["modes"]["complex"]["first"]):
        assert stage["precision"] in {"auto", "fp16", "bf16", "fp32"}
        assert isinstance(stage["amp"], bool)
        assert isinstance(stage["patience"], int) and stage["patience"] >= 1
        assert stage["time"] is None or stage["time"] >= 0
        assert stage["optimizer"] in {"auto", "SGD", "Adam", "AdamW", "Adamax", "NAdam", "RAdam", "RMSProp"}
        assert 0 <= float(stage["lr0"]) <= 1
        assert "batch" not in stage and "cache" not in stage
    for mode in ("quick", "full", "complex"):
        assert presets["modes"][mode]["resource"]["strategy"] == "auto"
        assert presets["modes"][mode]["resource"]["profile"] in {"performance", "balanced", "stability"}
    assert isinstance(presets["revision"], str) and presets["revision"].isdigit()
    target = next(row for row in options if row["id"] == "local_ultralytics")
    assert target["status"] == "ready" and any(row["value"] == reference and row["trainable"] for row in target["base_models"])

    admitted = client.post(f"/api/v12/projects/{project_id}/train/start", json={**payload, "model": reference})
    assert admitted.status_code == 202, admitted.text
    task = platform.shared_task_repository().get(payload["task_id"])
    request = platform.shared_task_artifacts().read_json(task.task_id, task.payload_ref)
    assert request["mother_model_asset"] == {"asset_id": registered["asset_id"], "sha256": digest}
    assert Path(request["model"]) == Path(registered["path"])
    frozen = _freeze_admitted_training(platform, task.task_id)
    assert frozen["mother_model_asset"]["sha256"] == digest
    assert client.get("/api/v63/base-models/installations").json()["items"] == []

    install = f"/api/v63/base-models/assets/{registered['asset_id']}/install"
    assert client.post(install, json={"node_id": "missing-node"}).status_code == 404
    local_node = "uat-local-" + uuid.uuid4().hex[:12]
    assert client.post("/api/v63/service-nodes", json={"node_id": local_node, "connection_mode": "local"}).status_code == 201
    assert client.post(install, json={"node_id": local_node}).status_code == 409
    node_id = "uat-" + uuid.uuid4().hex[:12]
    node = client.post("/api/v63/service-nodes", json={"node_id": node_id, "connection_mode": "agent",
                                                      "allowed_capabilities": ["model-upload"]}).json()
    assert client.post(f"/api/v63/service-nodes/{node_id}/heartbeat", headers={"Authorization": f"Bearer {node['agent_token']}"},
                       json={"reported_capabilities": ["model-upload"]}).status_code == 200
    mismatch = client.post(install, json={"node_id": node_id, "expected_sha256": "0" * 64})
    assert mismatch.status_code == 409, mismatch.text
    assert client.get("/api/v63/base-models/installations").json()["items"] == []
    installation = client.post(install, json={"node_id": node_id, "expected_sha256": digest})
    assert installation.status_code == 202, installation.text
    assert platform.shared_task_repository().get(installation.json()["task_id"]).kind.value == "MODEL_INSTALL"

    old_config = platform.ULTRALYTICS_ENV_FILE.read_bytes()
    try:
        platform.write_json(platform.ULTRALYTICS_ENV_FILE, {"python_path": str(platform.DATA_DIR / "missing-python")})
        unavailable = client.post(f"/api/v12/projects/{project_id}/train/start",
                                  json={**payload, "task_id": platform._new_training_task_id(), "model": reference})
        assert unavailable.status_code == 409 and unavailable.json()["code"] == "TRAINING_LOCAL_RUNTIME_UNAVAILABLE"
        assert client.get("/api/v63/base-models/assets").json()["local_training_runtime_status"] == "UNAVAILABLE"
    finally:
        platform.ULTRALYTICS_ENV_FILE.write_bytes(old_config)

    Path(registered["path"]).write_bytes(b"!" + body[1:])
    changed = client.post(f"/api/v12/projects/{project_id}/train/start",
                          json={**payload, "task_id": platform._new_training_task_id(), "model": reference})
    assert changed.status_code == 409 and changed.json()["code"] == "TRAINING_MOTHER_MODEL_NOT_VERIFIED"
def test_install_rejects_a_stale_asset_digest_before_resolving_the_node(client, monkeypatch):
    from platform_core import runtime_catalog_service

    monkeypatch.setattr(runtime_catalog_service, "_verified_mother_model_asset", lambda *_: {"sha256": "a" * 64})
    path = f"/api/v63/base-models/assets/pt_{'b' * 24}/install"
    malformed = client.post(path, json={"node_id": "nonexistent", "expected_sha256": "invalid"})
    assert malformed.status_code == 422
    stale = client.post(path, json={"node_id": "nonexistent", "expected_sha256": "c" * 64})
    assert stale.status_code == 409
    matching = client.post(path, json={"node_id": "nonexistent", "expected_sha256": "a" * 64})
    assert matching.status_code == 404


def test_install_operation_reads_the_same_task_without_another_submission(client, monkeypatch):
    import app as platform
    from platform_core import runtime_catalog_service
    from platform_core.task_runtime import TaskKind

    sha = "a" * 64
    asset_id = "pt_" + "b" * 24
    actor = '["test","operator"]'
    monkeypatch.setattr(platform, "_verified_operation_actor", lambda _request: actor)
    monkeypatch.setattr(runtime_catalog_service, "_verified_mother_model_asset",
                        lambda *_: {"sha256": sha, "size_bytes": 4096})
    monkeypatch.setattr(runtime_catalog_service.ServiceNodeRepository, "get_public",
                        lambda *_: {"connection_mode": "agent", "online": True,
                                    "effective_capabilities": ["model-upload"]})
    root = "/api/v63/base-models"
    path = f"{root}/assets/{asset_id}/install"
    repository = platform.shared_task_repository()
    before = {task.task_id for task in repository.list(project_id="__system__", kinds=(TaskKind.MODEL_INSTALL,)).items}
    packet = {"node_id": "isolated-node", "expected_sha256": sha, "operation_id": "request-1"}
    accepted = client.post(path, json=packet)
    assert accepted.status_code == 202, accepted.text
    receipt = accepted.json()
    assert receipt["operation_id"] == "request-1"
    assert receipt["sha256"] == sha
    assert client.get(root + "/install-operations/request-1").json() == receipt
    assert client.post(path, json=packet).json() == receipt
    assert client.post(path, json={**packet, "node_id": "other-node"}).status_code == 409
    linked = client.post(path, json={**packet, "operation_id": "request-2"}).json()
    assert linked["task_id"] == receipt["task_id"]
    assert linked["deduplicated"] is True
    assert client.get(root + "/install-operations/request-2").json() == linked
    after = {task.task_id for task in repository.list(project_id="__system__", kinds=(TaskKind.MODEL_INSTALL,)).items}
    assert after == before | {receipt["task_id"]}
    assert receipt["task_id"] not in before
    actor = '["another-provider","operator"]'
    assert client.get(root + "/install-operations/request-1").status_code == 404
    actor = '["test","another-operator"]'
    assert client.get(root + "/install-operations/request-1").status_code == 404
