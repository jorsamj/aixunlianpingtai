"""The formal result reader must refuse anything it cannot prove."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from platform_core.mother_model_evaluation import MotherModelEvaluationError
from platform_core.mother_model_evaluation_results import (
    digest_json, page_items, read_run_result,
)


class _Artifacts:
    def __init__(self) -> None:
        self.values: dict[tuple[str, str], dict] = {}

    def read_json(self, task_id, reference, default=None):
        value = self.values.get((task_id, reference), default)
        return json.loads(json.dumps(value)) if value is not None else default

    def atomic_write_json(self, task_id, reference, payload):
        self.values[(task_id, reference)] = json.loads(json.dumps(payload))


class _Task:
    def __init__(self, task_id="mmret_one", result_ref="attempt-0/result.json",
                 kind="MOTHER_MODEL_EVALUATION", project_id="proj"):
        self.task_id = task_id
        self.project_id = project_id
        self.result_ref = result_ref
        self.kind = kind


def _publish(artifacts, *, samples: int = 3, shard_size: int = 2, attempt: int = 0,
             task_id: str = "mmret_one") -> dict:
    shards = []
    prefix = f"attempt-{attempt}/"
    for index, start in enumerate(range(0, samples, shard_size)):
        page = [{"sample_id": f"mmes_{position:03d}", "status": "succeeded",
                 "detections": [], "detection_count": 0}
                for position in range(start, min(start + shard_size, samples))]
        reference = (prefix + "detections.json" if index == 0
                     else f"{prefix}detections-{index + 1}.json")
        body = {"schema_version": 1, "task_id": task_id, "execution_attempt": attempt,
                "plan_digest": "p", "offset": start, "sample_count": len(page),
                "items": page}
        body["shard_digest"] = digest_json(body)
        artifacts.atomic_write_json(task_id, reference, body)
        shards.append({"ref": reference, "offset": start, "sample_count": len(page),
                       "shard_digest": body["shard_digest"]})
    result = {
        "schema_version": 1, "task_id": task_id, "execution_attempt": attempt,
        "batch_id": "b", "plan_digest": "p",
        "model": {"asset_id": "pt", "sha256": "a" * 64},
        "params": {"imgsz": 640, "confidence": 0.25, "iou": 0.7},
        "sample_count": samples, "processed_count": samples, "failed_count": 0,
        "shards": shards, "shard_refs": [item["ref"] for item in shards],
        "timing": {"total_ms": 1.0, "phases_measured": False}, "ok": True,
    }
    result["result_digest"] = digest_json(result)
    artifacts.atomic_write_json(task_id, f"attempt-{attempt}/result.json", result)
    return result


def test_a_published_result_reads_and_pages_across_shards():
    artifacts = _Artifacts()
    _publish(artifacts, samples=5, shard_size=2)
    snapshot = read_run_result(artifacts, _Task())
    assert snapshot["published"] is True and snapshot["legacy"] is False
    assert [row["sample_id"] for row in snapshot["items"]] == [
        f"mmes_{index:03d}" for index in range(5)]
    first = page_items(snapshot, page=1, page_size=2)
    second = page_items(snapshot, page=2, page_size=2)
    third = page_items(snapshot, page=3, page_size=2)
    assert [row["sample_id"] for row in first["items"]] == ["mmes_000", "mmes_001"]
    assert [row["sample_id"] for row in second["items"]] == ["mmes_002", "mmes_003"]
    assert [row["sample_id"] for row in third["items"]] == ["mmes_004"]
    assert second["offset"] == 2 and third["has_next"] is False
    assert page_items(snapshot, page=9, page_size=2)["items"] == []


def test_an_unpublished_run_is_not_an_error_but_has_no_evidence():
    snapshot = read_run_result(_Artifacts(), _Task(result_ref=""))
    assert snapshot["published"] is False and snapshot["items"] == []


def test_a_missing_shard_is_refused():
    artifacts = _Artifacts()
    _publish(artifacts)
    artifacts.values.pop(("mmret_one", "attempt-0/detections-2.json"))
    with pytest.raises(MotherModelEvaluationError) as caught:
        read_run_result(artifacts, _Task())
    assert caught.value.code == "MOTHER_EVAL_RESULT_INCOMPLETE"


def test_a_tampered_shard_or_manifest_is_refused():
    artifacts = _Artifacts()
    _publish(artifacts)
    body = artifacts.values[("mmret_one", "attempt-0/detections.json")]
    body["items"][0]["status"] = "failed"
    with pytest.raises(MotherModelEvaluationError) as caught:
        read_run_result(artifacts, _Task())
    assert caught.value.code == "MOTHER_EVAL_RESULT_SHARD_MISMATCH"

    artifacts = _Artifacts()
    _publish(artifacts)
    manifest = artifacts.values[("mmret_one", "attempt-0/result.json")]
    manifest["processed_count"] = 99
    with pytest.raises(MotherModelEvaluationError) as caught:
        read_run_result(artifacts, _Task())
    assert caught.value.code == "MOTHER_EVAL_RESULT_DIGEST_MISMATCH"


def test_a_shard_from_another_attempt_is_refused():
    artifacts = _Artifacts()
    _publish(artifacts)
    body = artifacts.values[("mmret_one", "attempt-0/detections.json")]
    body["execution_attempt"] = 7
    body["shard_digest"] = digest_json(body)
    artifacts.values[("mmret_one", "attempt-0/detections.json")] = body
    manifest = artifacts.values[("mmret_one", "attempt-0/result.json")]
    manifest["shards"][0]["shard_digest"] = body["shard_digest"]
    manifest["result_digest"] = digest_json(manifest)
    with pytest.raises(MotherModelEvaluationError) as caught:
        read_run_result(artifacts, _Task())
    assert caught.value.code in {"MOTHER_EVAL_RESULT_ATTEMPT_MISMATCH",
                                "MOTHER_EVAL_RESULT_INCOMPLETE"}


def test_duplicate_samples_are_refused():
    artifacts = _Artifacts()
    _publish(artifacts, samples=4, shard_size=2)
    body = artifacts.values[("mmret_one", "attempt-0/detections-2.json")]
    body["items"][0]["sample_id"] = "mmes_000"
    body["shard_digest"] = digest_json(body)
    artifacts.values[("mmret_one", "attempt-0/detections-2.json")] = body
    manifest = artifacts.values[("mmret_one", "attempt-0/result.json")]
    manifest["shards"][1]["shard_digest"] = body["shard_digest"]
    manifest["result_digest"] = digest_json(manifest)
    with pytest.raises(MotherModelEvaluationError) as caught:
        read_run_result(artifacts, _Task())
    assert caught.value.code == "MOTHER_EVAL_RESULT_DUPLICATE_SAMPLE"


def test_a_result_for_another_task_is_refused():
    artifacts = _Artifacts()
    _publish(artifacts, task_id="mmret_other")
    with pytest.raises(MotherModelEvaluationError) as caught:
        read_run_result(artifacts, _Task())
    assert caught.value.code in {"MOTHER_EVAL_RESULT_IDENTITY_MISMATCH",
                                "MOTHER_EVAL_RESULT_MISSING"}
