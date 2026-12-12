"""The training worker must trust only the frozen plan for its exact checkpoint."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from platform_core.training_transfer_plan import resolve_transfer_plan
from platform_core.ultralytics_transfer import TransferInitializationError
from train_worker import resolve_frozen_transfer_plan


def _plan(tmp_path: Path, *, kind: str = "mother_model") -> dict:
    checkpoint = tmp_path / "mother.pt"
    checkpoint.write_bytes(b"checkpoint-bytes")
    digest = hashlib.sha256(checkpoint.read_bytes()).hexdigest()
    return resolve_transfer_plan(
        source={
            "kind": kind, "asset_id": "pt_test", "sha256": digest,
            "size_bytes": checkpoint.stat().st_size, "framework": "ultralytics",
            "task": "detect", "nc": 1,
            "names": [{"class_id": 0, "name": "fire"}],
        },
        target={"nc": 1, "classes": [{"class_id": 0, "code": "fire", "output_name": "fire"}]},
    )


def _write(tmp_path: Path, plan: dict) -> Path:
    path = tmp_path / "model-transfer-plan.json"
    path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    return path


def test_valid_plan_binds_the_exact_checkpoint(tmp_path):
    plan = _plan(tmp_path)
    path = _write(tmp_path, plan)
    loaded, receipt = resolve_frozen_transfer_plan(
        path, tmp_path / "mother.pt", receipt_path=str(tmp_path / "receipt.json"))
    assert loaded["plan_digest"] == plan["plan_digest"]
    assert receipt == tmp_path / "receipt.json"


def test_replaced_checkpoint_is_refused_before_training(tmp_path):
    plan = _plan(tmp_path)
    path = _write(tmp_path, plan)
    (tmp_path / "mother.pt").write_bytes(b"different-bytes")
    with pytest.raises(TransferInitializationError) as caught:
        resolve_frozen_transfer_plan(path, tmp_path / "mother.pt")
    assert caught.value.code == "TRANSFER_PLAN_SOURCE_MISMATCH"


def test_missing_checkpoint_is_refused(tmp_path):
    plan = _plan(tmp_path)
    path = _write(tmp_path, plan)
    with pytest.raises(TransferInitializationError) as caught:
        resolve_frozen_transfer_plan(path, tmp_path / "absent.pt")
    assert caught.value.code == "TRANSFER_PLAN_SOURCE_MISMATCH"


def test_tampered_plan_file_is_refused(tmp_path):
    plan = _plan(tmp_path)
    tampered = {**plan, "resolved_strategy": "scratch"}
    path = _write(tmp_path, tampered)
    with pytest.raises(Exception) as caught:
        resolve_frozen_transfer_plan(path, tmp_path / "mother.pt")
    assert getattr(caught.value, "code", "") == "TRANSFER_PLAN_DIGEST_MISMATCH"


def test_version_inheritance_requires_a_source_digest(tmp_path):
    checkpoint = tmp_path / "mother.pt"
    checkpoint.write_bytes(b"checkpoint-bytes")
    plan = _plan(tmp_path, kind="previous_version")
    # A hand-written plan without a source digest must never drive inheritance.
    stripped = {**plan, "source": {**plan["source"], "sha256": ""}}
    from platform_core.training_transfer_plan import plan_digest

    stripped["plan_digest"] = plan_digest(stripped)
    path = _write(tmp_path, stripped)
    with pytest.raises(TransferInitializationError) as caught:
        resolve_frozen_transfer_plan(path, checkpoint)
    assert caught.value.code == "TRANSFER_PLAN_SOURCE_IDENTITY_REQUIRED"
