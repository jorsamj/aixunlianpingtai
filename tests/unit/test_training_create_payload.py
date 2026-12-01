"""The frozen creation payload keeps the three version identities apart."""

from types import SimpleNamespace

import pytest

from platform_core.training_create_service import build_training_create_payload


def _payload():
    return SimpleNamespace(device="cpu", resource_strategy="auto", resource_profile="balanced",
                           gpu_policy="exclusive", batch=8, workers=4, precision="auto")


def _split():
    return SimpleNamespace(mode=SimpleNamespace(value="random_test_from_training_pool"),
                           validation_image_ids=(), train_image_ids=("a",), test_image_ids=("b",),
                           experiment_percent=None, validation_percent=None)


def _algorithm(versions):
    return {"id": "a1", "name": "A", "versions": versions}


def _build(algorithm, raw_request):
    return build_training_create_payload(
        project_id="p", task_id="t1", payload=_payload(), asset_algorithm=algorithm,
        reference_version_id="v3", confirmed_iteration_action=None, requested_split=_split(),
        raw_request=raw_request, request_identity="r1", reference_request_identity="r0",
        prepare_task_id="tp1", frozen_robustness={}, framework="ultralytics",
        target="local", resource_key="cpu",
    )


def test_payload_records_reference_effective_and_chosen_base_separately():
    algorithm = _algorithm([
        {"id": "v3", "version_no": "3.0.0", "training_status": "SUCCEEDED",
         "artifact_verified": True, "trainable": True, "framework": "ultralytics"},
        {"id": "v4", "version_no": "4.0.0", "source_type": "EXTERNAL_IMPORT",
         "model_origin": "external_import", "pretrained_ready": True, "pretrained_eligible": True},
    ])
    frozen = _build(algorithm, {"base_version_id": "v4", "trainable": True})
    assert frozen["reference_version_id"] == "v3"
    assert frozen["base_version_id"] == "v4"
    assert frozen["effective_base_version_id"] == "v4"
    assert frozen["base_resolution"]["latest_version_id"] == "v4"
    assert frozen["base_resolution"]["blocked_reason"] == ""


def test_payload_keeps_an_explicit_choice_and_reports_the_block_reason():
    algorithm = _algorithm([
        {"id": "v5", "version_no": "5.0.0", "training_status": "SUCCEEDED",
         "artifact_verified": True, "trainable": True, "framework": "ultralytics"},
        {"id": "v6", "version_no": "6.0.0", "source_type": "EXTERNAL_IMPORT",
         "model_origin": "external_import", "pretrained_ready": False, "pretrained_eligible": False},
    ])
    frozen = _build(algorithm, {"base_version_id": "v5"})
    assert frozen["base_version_id"] == "v5"
    assert frozen["reference_version_id"] == "v3"
    # The resolver never grants the newest version, and never silently downgrades.
    assert frozen["effective_base_version_id"] == ""
    assert frozen["base_resolution"]["blocked_reason"] == "LATEST_NOT_TRAINABLE"
    assert frozen["base_resolution"]["latest_trainable_version_id"] == "v5"
