"""The remote result contract must carry this plan's verified initialization."""
from __future__ import annotations

import hashlib
import json

import pytest

from platform_core.remote_execution_transport import (
    RemoteExecutionTransportError, verify_remote_initialization_evidence,
)
from platform_core.remote_training_results import (
    create_training_result_archive, verify_training_result_archive,
)
from platform_core.training_transfer_plan import (
    receipt_digest, resolve_transfer_plan,
)


class _Artifacts:
    """Minimal task-artifact scope: exactly the read/write the owner uses."""

    def __init__(self, values=None):
        self.values = dict(values or {})

    def read_json(self, task_id, reference, default=None):
        return self.values.get((task_id, reference), default)

    def atomic_write_json(self, task_id, reference, value):
        self.values[(task_id, reference)] = value


def _plan(task_id: str = "train-remote-one"):
    return resolve_transfer_plan(
        source={"kind": "mother_model", "asset_id": "pt_remote", "sha256": hashlib.sha256(b"remote").hexdigest(),
                "framework": "ultralytics", "task": "detect", "nc": 1,
                "names": [{"class_id": 0, "name": "fire"}]},
        target={"nc": 1, "classes": [{"class_id": 0, "code": "fire", "output_name": "fire"}]},
        identity={"project_id": "p", "algorithm_asset_id": "a"},
    )


def _receipt(plan, task_id: str = "train-remote-one"):
    receipt = {
        "schema_version": 1, "policy_version": "yolo_detect_transfer_v1",
        "task_id": task_id, "plan_digest": plan["plan_digest"],
        "execution_attempt": 1, "execution_generation": 2,
        "source_sha256": plan["source"]["sha256"], "framework": "ultralytics",
        "framework_version": "8.4.127", "requested_strategy": "auto",
        "resolved_strategy": plan["resolved_strategy"],
        "actual_strategy": plan["resolved_strategy"],
        "source_nc": int(plan["source"]["nc"]), "target_nc": int(plan["target"]["nc"]),
        "status": "verified",
        "generic_transfer": {"copied_tensor_count": 448},
        "class_results": [{
            "target_class_id": row["target_class_id"],
            "target_code": row["target_code"],
            "target_output_name": row["target_output_name"],
            "source_class_id": row["source_class_id"],
            "source_name": row["source_name"],
            "match_kind": row["match_kind"],
            "status": row["status"],
            "result": "FULL_ROW",
        } for row in plan["classes"]],
        "verification": {"mapped_rows_verified": True, "verified": True},
    }
    receipt["receipt_digest"] = receipt_digest(receipt)
    return receipt


def test_the_receipt_travels_in_the_real_result_archive_and_its_completion():
    plan = _plan()
    receipt = _receipt(plan)
    job = {
        "status": "done", "artifact_verified": True, "training_outcome": "completed", "best_path": "/tmp/best.pt", "last_path": "/tmp/last.pt",
        "verified_models": ["/tmp/best.pt"], "training_report": {"metrics": {}},
    }
    import pathlib
    import tempfile

    root = pathlib.Path(tempfile.mkdtemp())
    best = root / "models" / "best.pt"
    best.parent.mkdir(parents=True, exist_ok=True)
    best.write_bytes(b"model-bytes")
    job["best_path"] = str(best)
    job["verified_models"] = [str(best)]
    job.pop("last_path", None)
    created = create_training_result_archive(
        project_dir=root, job=job, task_id="train-remote-one",
        execution_generation=2, snapshot_id="snapshot-one",
        destination=root / "result.zip", include_model_bytes=True,
        model_initialization=receipt,
    )
    verified = verify_training_result_archive(
        created.path, root / "verified",
        expected_sha256=created.sha256, expected_size_bytes=created.size_bytes,
        expected_task_id="train-remote-one", expected_execution_generation=2,
        expected_snapshot_id="snapshot-one",
    )
    assert verified.manifest["model_initialization"]["receipt_digest"] == receipt["receipt_digest"]
    assert verified.manifest["completion"]["model_initialization"]["status"] == "verified"
    assert json.loads(json.dumps(verified.manifest["completion"]["model_initialization"]))[
        "resolved_strategy"] == plan["resolved_strategy"]


def test_a_managed_task_without_receipt_is_not_accepted():
    plan = _plan()
    artifacts = _Artifacts({("train-remote-one", "model-transfer-plan.json"): plan})
    with pytest.raises(RemoteExecutionTransportError) as caught:
        verify_remote_initialization_evidence(
            artifacts, "train-remote-one", {"training_outcome": "completed"})
    assert caught.value.code == "REMOTE_TRAINING_INITIALIZATION_MISSING"
    assert ("train-remote-one", "model-initialization.json") not in artifacts.values


def test_a_receipt_for_another_plan_is_rejected_and_never_confirmed():
    plan = _plan()
    other_plan = resolve_transfer_plan(
        source={"kind": "mother_model", "asset_id": "pt_other",
                "sha256": hashlib.sha256(b"other").hexdigest(),
                "framework": "ultralytics", "task": "detect", "nc": 1,
                "names": [{"class_id": 0, "name": "fire"}]},
        target={"nc": 1, "classes": [{"class_id": 0, "code": "fire", "output_name": "fire"}]},
        identity={"project_id": "p", "algorithm_asset_id": "a"},
    )
    artifacts = _Artifacts({("train-remote-one", "model-transfer-plan.json"): plan})
    with pytest.raises(RemoteExecutionTransportError) as caught:
        verify_remote_initialization_evidence(
            artifacts, "train-remote-one",
            {"model_initialization": _receipt(other_plan)},
            attempt=1, generation=2)
    assert caught.value.code.startswith("TRANSFER_RECEIPT_")
    assert caught.value.code.endswith("MISMATCH")
    assert ("train-remote-one", "model-initialization.json") not in artifacts.values


def test_a_receipt_without_attempt_or_generation_is_rejected():
    plan = _plan()
    artifacts = _Artifacts({("train-remote-one", "model-transfer-plan.json"): plan})
    for field, code in (("execution_attempt", "TRANSFER_RECEIPT_ATTEMPT_MISSING"),
                        ("execution_generation", "TRANSFER_RECEIPT_GENERATION_MISSING")):
        receipt = _receipt(plan)
        receipt.pop(field)
        receipt["receipt_digest"] = receipt_digest(receipt)
        with pytest.raises(RemoteExecutionTransportError) as caught:
            verify_remote_initialization_evidence(
                artifacts, "train-remote-one", {"model_initialization": receipt},
                attempt=1, generation=2)
        assert caught.value.code == code
        assert ("train-remote-one", "model-initialization.json") not in artifacts.values


def test_a_receipt_from_another_attempt_or_generation_is_rejected():
    plan = _plan()
    artifacts = _Artifacts({("train-remote-one", "model-transfer-plan.json"): plan})
    receipt = _receipt(plan)
    with pytest.raises(RemoteExecutionTransportError) as caught:
        verify_remote_initialization_evidence(
            artifacts, "train-remote-one", {"model_initialization": receipt},
            attempt=2, generation=2)
    assert caught.value.code == "TRANSFER_RECEIPT_ATTEMPT_MISMATCH"
    with pytest.raises(RemoteExecutionTransportError) as caught:
        verify_remote_initialization_evidence(
            artifacts, "train-remote-one", {"model_initialization": receipt},
            attempt=1, generation=3)
    assert caught.value.code == "TRANSFER_RECEIPT_GENERATION_MISMATCH"


def test_a_valid_remote_receipt_is_confirmed_but_not_persisted_early():
    """Confirmation precedes the formal result commit, so nothing is written yet."""
    plan = _plan()
    receipt = _receipt(plan)
    artifacts = _Artifacts({("train-remote-one", "model-transfer-plan.json"): plan})
    stored = verify_remote_initialization_evidence(
        artifacts, "train-remote-one", {"model_initialization": receipt},
        attempt=1, generation=2)
    assert stored["receipt_digest"] == receipt["receipt_digest"]
    assert ("train-remote-one", "model-initialization.json") not in artifacts.values


def test_a_task_without_a_managed_plan_keeps_historical_compatibility():
    artifacts = _Artifacts()
    assert verify_remote_initialization_evidence(
        artifacts, "train-legacy", {"training_outcome": "completed"}) is None

def test_a_managed_task_with_a_missing_or_corrupt_plan_is_never_historic():
    plan = _plan()
    artifacts = _Artifacts()
    payload = {"label_contract": {"transfer_plan_digest": plan["plan_digest"]}}
    with pytest.raises(RemoteExecutionTransportError) as caught:
        verify_remote_initialization_evidence(
            artifacts, "train-managed", {"training_outcome": "completed"},
            attempt=1, generation=2, payload=payload)
    assert caught.value.code == "TRANSFER_PLAN_MISSING"

    corrupt = dict(plan)
    corrupt["resolved_strategy"] = "scratch"
    artifacts = _Artifacts({("train-managed", "model-transfer-plan.json"): corrupt})
    with pytest.raises(RemoteExecutionTransportError) as caught:
        verify_remote_initialization_evidence(
            artifacts, "train-managed", {"training_outcome": "completed"},
            attempt=1, generation=2, payload=payload)
    assert caught.value.code == "TRANSFER_PLAN_CORRUPT"

    # The frozen payload itself is the authoritative plan source when present.
    artifacts = _Artifacts()
    receipt = _receipt(plan)
    accepted = verify_remote_initialization_evidence(
        artifacts, "train-remote-one", {"model_initialization": receipt},
        attempt=1, generation=2,
        payload={"label_contract": {"transfer_plan": plan}})
    assert accepted["receipt_digest"] == receipt["receipt_digest"]
