from pathlib import Path
from types import SimpleNamespace

from platform_core.conversion_management_service import ConversionManagementService


def test_conversion_sources_include_verified_pretrained_pt(tmp_path: Path):
    checkpoint = tmp_path / "history.pt"
    checkpoint.write_bytes(b"pt")
    service = object.__new__(ConversionManagementService)
    service.dependencies = SimpleNamespace(
        list_models_internal=lambda _project: [],
        list_algorithms_internal=lambda _project: [{
            "id": "a1", "name": "Imported", "current_version_id": "",
            "versions": [{
                "id": "v1", "version_name": "v1", "pretrained_model_path": str(checkpoint), "pretrained_sha256": __import__("hashlib").sha256(checkpoint.read_bytes()).hexdigest(), "pretrained_size_bytes": checkpoint.stat().st_size,
                "pretrained_eligible": True, "pretrained_ready": True,
                "pretrained_security_status": "VERIFIED", "model_name": "history.pt",
            }],
        }],
    )
    items = service._deploy_source_models("p1")
    assert len(items) == 1
    assert items[0]["id"] == "version::a1::v1"
    assert items[0]["path"] == str(checkpoint)
    assert items[0]["type"] == "pt"
    assert items[0]["framework"] == "ultralytics"
    assert items[0]["source_origin"] == "changlian_pretrained"
    assert "新畅联历史PT" in items[0]["label"]


def test_deploy_source_resolution_uses_pretrained_path(tmp_path: Path, monkeypatch):
    import app as app_module
    checkpoint = tmp_path / "history.pt"
    checkpoint.write_bytes(b"pt")
    algorithm = {"id": "a1", "name": "Imported", "current_version_id": ""}
    version = {
        "id": "v1", "version_name": "v1",
        "model_origin": "external_import",
        "pretrained_model_path": str(checkpoint),
        "pretrained_sha256": __import__("hashlib").sha256(checkpoint.read_bytes()).hexdigest(),
        "pretrained_size_bytes": checkpoint.stat().st_size,
        "pretrained_security_status": "VERIFIED", "pretrained_eligible": True,
        "pretrained_ready": True,
        "model_name": "history.pt",
    }
    monkeypatch.setattr(app_module, "_deploy_selected_algorithm_version", lambda *_args: (algorithm, version))
    row = app_module._resolve_deploy_source("p1", "version::a1::v1")
    assert row["path"] == str(checkpoint)
    assert row["type"] == "pt"


def test_conversion_source_contract_is_target_agnostic_for_onnx_and_project_models(tmp_path: Path):
    service = object.__new__(ConversionManagementService)
    onnx = tmp_path / "model.onnx"
    onnx.write_bytes(b"onnx-model")
    resolved = service._resolve_project_model_source({"path": str(onnx), "type": "onnx"})
    assert resolved["blocked_code"] == ""
    assert resolved["suffix"] == ".onnx"
    assert resolved["path"] == onnx.resolve()

    directory = service._resolve_project_model_source({"path": str(tmp_path), "type": "pt"})
    assert directory["blocked_code"] == "MODEL_PATH_NOT_FILE"

    empty = service._resolve_project_model_source({"path": "", "type": "onnx"})
    assert empty["blocked_code"] == "MODEL_PATH_EMPTY"
