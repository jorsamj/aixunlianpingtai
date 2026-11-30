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
                "id": "v1", "version_name": "v1", "pretrained_model_path": str(checkpoint),
                "pretrained_eligible": True, "model_name": "history.pt",
            }],
        }],
    )
    items = service._deploy_source_models("p1")
    assert len(items) == 1
    assert items[0]["id"] == "version::a1::v1"
    assert items[0]["path"] == str(checkpoint)
    assert items[0]["type"] == "pt"
