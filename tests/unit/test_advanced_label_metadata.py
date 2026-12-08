from pathlib import Path

from platform_core.model_metadata import frozen_label_identity, frozen_weight_labels, model_metadata


VERSION = {
    "id": "version-advanced",
    "label_codes": ["fire", "smoke"],
    "label_schema": [
        {"class_id": 0, "code": "fire", "output_name": "Fire"},
        {"class_id": 1, "code": "smoke", "output_name": "Smoke"},
    ],
}


def test_canonical_codes_and_model_output_names_are_validated_separately():
    identity = frozen_label_identity(VERSION)
    assert identity == {
        "canonical_codes": ["fire", "smoke"],
        "output_names": ["Fire", "Smoke"],
    }
    assert frozen_weight_labels(VERSION) == ["Fire", "Smoke"]


def test_model_metadata_keeps_canonical_identity_and_model_tags(tmp_path):
    result = model_metadata(tmp_path, VERSION)
    assert result["label_validation_status"] == "VERIFIED"
    assert result["tags"] == ["Fire", "Smoke"]
    assert result["canonical_label_codes"] == ["fire", "smoke"]
    assert result["class_identity"] == [
        {"class_id": 0, "code": "fire", "output_name": "Fire"},
        {"class_id": 1, "code": "smoke", "output_name": "Smoke"},
    ]


def test_legacy_version_without_output_name_keeps_code_compatibility():
    version = {
        "label_codes": ["fire", "smoke"],
        "label_schema": [
            {"class_id": 0, "code": "fire"},
            {"class_id": 1, "code": "smoke"},
        ],
    }
    assert frozen_weight_labels(version) == ["fire", "smoke"]
    assert frozen_label_identity(version)["canonical_codes"] == ["fire", "smoke"]


def test_conversion_source_manifest_keeps_output_names_and_canonical_schema():
    from platform_core.conversion import build_source_manifest

    manifest = build_source_manifest(
        source={
            "sha256": "a" * 64, "size_bytes": 1234, "file_name": "best.pt",
            "algorithm_id": "alg", "version_id": "version-advanced",
            "label_codes": ["Fire", "Smoke"],
            "label_schema": VERSION["label_schema"],
        },
        export={"format": "onnx", "opset": 12, "dynamic": False, "simplify": True,
                "batch": 1, "imgsz": [640, 640], "precision": "fp16", "half": True},
        tool={"name": "ultralytics"},
        outputs=[{"name": "model.onnx", "sha256": "b" * 64, "size_bytes": 1}],
    )
    assert manifest["source"]["label_codes"] == ["Fire", "Smoke"]
    assert [row["code"] for row in manifest["source"]["label_schema"]] == ["fire", "smoke"]
    assert [row["output_name"] for row in manifest["source"]["label_schema"]] == ["Fire", "Smoke"]

def test_evaluation_class_identity_maps_model_ids_to_canonical_gt_codes():
    from platform_core.model_evaluation import model_class_identity

    identity = model_class_identity(
        [{"class_id": 0, "code": "smoke"}, {"class_id": 1, "code": "fire"}],
        ["fire", "smoke"],
    )
    assert identity["used"] == [
        {"code": "fire", "class_id": 1},
        {"code": "smoke", "class_id": 0},
    ]
