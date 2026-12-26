"""G13.1 coordinate diagnostics: sample evidence, revision binding and confirmation.

These cases exercise the real service contract without any network call: the
sample inference owner is replaced, while receipt/sha/revision/expiry validation
and the persisted evidence are the production code.
"""
from __future__ import annotations

import base64
import hashlib
import io
import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from PIL import Image

from platform_core.ai_configuration_contracts import (
    V35CoordinateConfirmationReq,
    V35CoordinateSampleReq,
)
from platform_core.ai_configuration_service import AiConfigurationService


def _jpeg(width=40, height=30):
    image = Image.new("RGB", (width, height), "#8899aa")
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG")
    return buffer.getvalue()


def _config(**overrides):
    value = {
        "id": "model-1", "name": "视觉模型", "enabled": True,
        "provider_type": "local_openai", "provider_adapter": "local_openai",
        "coordinate_space": "pixel", "coordinate_order": "xyxy",
        "coordinate_origin": "top_left", "coordinate_image_space": "original_input",
        "output_protocol": "json_boxes",
        "updated_at": "2026-12-14T00:00:00+00:00",
    }
    value.update(overrides)
    return value


class _Harness:
    def __init__(self, *, boxes=None, error=None):
        self.items = [_config()]
        self.saves = 0
        self.published = []
        self.boxes = boxes if boxes is not None else [
            {"x1": 2.0, "y1": 3.0, "x2": 30.0, "y2": 20.0, "label": "fire", "confidence": 0.9},
        ]
        self.error = error

    def service(self, tmp_path):
        def test_annotation(_cfg, **_kwargs):
            if self.error is not None:
                raise self.error
            return {"parsed_boxes": [dict(box) for box in self.boxes], "raw_text": "{}"}

        def save(_path, items):
            self.saves += 1
            self.items = [dict(row) for row in items]

        def publish(item):
            self.published.append(dict(item))
            return dict(item)

        return AiConfigurationService(SimpleNamespace(
            MODEL_CONFIGS_FILE=lambda: tmp_path / "model_configs.json",
            PRELABEL_SERVICES_FILE=lambda: tmp_path / "prelabel.json",
            PROMPT_LIBRARY_FILE=lambda: tmp_path / "prompts.json",
            _v35_model_items=lambda: [dict(row) for row in self.items],
            _v35_save_items=save,
            _v35_publish_model_config=publish,
            _v35_clean_headers=lambda value: value or {},
            _v35_is_vision_provider=lambda _cfg: True,
            _v35_normalize_adapter=lambda _item: None,
            _v35_prompt_items=lambda: [],
            _v35_sanitize_secret=lambda value: value,
            _v35_secret_store=lambda: SimpleNamespace(get=lambda _ref: ""),
            _v35_test_annotation=test_annotation,
            _v35_unique_default=lambda items, **_kw: items,
            _v35_validate_prompt=lambda _prompt: None,
            list_prelabel_services_internal=lambda: [],
            normalize_label=lambda value: value,
            now_iso=lambda: "2026-12-14T00:00:00+00:00",
            write_json=lambda path, value: None,
        ))


def _sample():
    return V35CoordinateSampleReq(
        image_base64=base64.b64encode(_jpeg()).decode("ascii"), labels=["fire"],
    )


def _verify(harness, tmp_path):
    raw = _jpeg()
    result = harness.service(tmp_path).v35_verify_model_coordinates("model-1", _sample())
    return raw, result


def _confirm(harness, tmp_path, *, receipt, revision, sha):
    return harness.service(tmp_path).v35_confirm_model_coordinates(
        "model-1",
        V35CoordinateConfirmationReq(
            receipt=receipt, config_revision=revision, sample_sha256=sha,
            positions_confirmed=True,
        ),
    )


def test_a_parsed_sample_is_evidence_not_an_approved_coordinate_contract(tmp_path):
    harness = _Harness()
    raw, result = _verify(harness, tmp_path)
    evidence = result["coordinate_validation"]
    assert evidence["status"] == "unverified"
    assert evidence["box_count"] == 1
    assert evidence["sample_sha256"] == hashlib.sha256(raw).hexdigest()
    assert evidence["parsed_boxes_sha256"]
    assert evidence["config_revision"] == harness.items[0]["updated_at"]
    assert evidence["receipt"] and evidence["expires_at_epoch"] > time.time()
    # The sample itself is returned for the operator to inspect.
    assert result["image_width"] == 40 and result["image_height"] == 30
    assert result["input_image_url"].startswith("data:image/jpeg;base64,")
    assert result["coordinate_contract"]["coordinate_space"] == "pixel"
    # The config still carries the unverified evidence, never an approval.
    assert harness.items[0]["coordinate_validation"]["status"] == "unverified"
    assert harness.published[-1]["coordinate_validation"]["status"] == "unverified"


def test_a_human_confirmation_binds_the_receipt_revision_and_sample(tmp_path):
    harness = _Harness()
    _, result = _verify(harness, tmp_path)
    evidence = result["coordinate_validation"]
    with pytest.raises(HTTPException) as wrong_receipt:
        _confirm(harness, tmp_path, receipt="not-the-receipt",
                 revision=evidence["config_revision"], sha=evidence["sample_sha256"])
    assert wrong_receipt.value.status_code == 409
    with pytest.raises(HTTPException) as wrong_revision:
        _confirm(harness, tmp_path, receipt=evidence["receipt"],
                 revision="another-revision", sha=evidence["sample_sha256"])
    assert wrong_revision.value.status_code == 409
    with pytest.raises(HTTPException) as wrong_sample:
        _confirm(harness, tmp_path, receipt=evidence["receipt"],
                 revision=evidence["config_revision"], sha="0" * 64)
    assert wrong_sample.value.status_code == 409
    # Nothing was approved by the refused attempts.
    assert harness.items[0]["coordinate_validation"]["status"] == "unverified"

    receipt = evidence["receipt"]
    revision = evidence["config_revision"]
    sample_sha = evidence["sample_sha256"]
    confirmed = _confirm(harness, tmp_path, receipt=receipt,
                         revision=revision, sha=sample_sha)
    assert confirmed["coordinate_validation"]["status"] == "verified"
    assert confirmed["coordinate_contract_version"] == 1
    assert harness.items[0]["coordinate_validation"]["status"] == "verified"
    # The one-time receipt is consumed; the same evidence cannot be replayed.
    with pytest.raises(HTTPException) as replay:
        _confirm(harness, tmp_path, receipt=receipt, revision=revision, sha=sample_sha)
    assert replay.value.status_code == 409


def test_an_expired_or_empty_sample_can_never_be_confirmed(tmp_path):
    harness = _Harness()
    _, result = _verify(harness, tmp_path)
    evidence = result["coordinate_validation"]
    harness.items[0]["coordinate_validation"]["expires_at_epoch"] = time.time() - 1
    with pytest.raises(HTTPException) as expired_error:
        _confirm(harness, tmp_path, receipt=evidence["receipt"],
                 revision=evidence["config_revision"], sha=evidence["sample_sha256"])
    assert expired_error.value.status_code == 409

    empty = _Harness(boxes=[])
    _, empty_result = _verify(empty, tmp_path)
    assert empty_result["coordinate_validation"]["box_count"] == 0
    empty_evidence = empty_result["coordinate_validation"]
    with pytest.raises(HTTPException) as empty_error:
        _confirm(empty, tmp_path, receipt=empty_evidence["receipt"],
                 revision=empty_evidence["config_revision"],
                 sha=empty_evidence["sample_sha256"])
    assert empty_error.value.status_code == 409


def test_an_undetermined_legacy_coordinate_space_is_refused_before_inference(tmp_path):
    harness = _Harness()
    harness.items = [_config()]
    harness.items[0].pop("coordinate_space")
    with pytest.raises(HTTPException) as legacy:
        harness.service(tmp_path).v35_verify_model_coordinates("model-1", _sample())
    assert legacy.value.status_code == 400
    assert "坐标范围" in str(legacy.value.detail)
    # Inference never ran for an undetermined contract.
    assert harness.saves == 0
