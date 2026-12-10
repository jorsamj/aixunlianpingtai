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
                 kind="MOTHER_MODEL_EVALUATION", project_id="proj",
                 status="SUCCEEDED"):
        self.task_id = task_id
        self.project_id = project_id
        self.result_ref = result_ref
        self.kind = kind
        self.status = status


def _publish(artifacts, *, samples: int = 3, shard_size: int = 2, attempt: int = 0,
             task_id: str = "mmret_one") -> dict:
    shards = []
    prefix = f"attempt-{attempt}/"
    for index, start in enumerate(range(0, samples, shard_size)):
        page = [{"sample_id": f"mmes_{position:03d}", "status": "succeeded",
                 "detections": [], "detection_count": 0,
                 "execution_attempt": attempt, "plan_digest": "p",
                 "image_sha256": "b" * 64, "model_sha256": "a" * 64}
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

def _publish_with_rows(artifacts, *, rows, task_id="mmret_one", attempt=0,
                       plan_digest="p"):
    body = {"schema_version": 1, "task_id": task_id, "execution_attempt": attempt,
            "plan_digest": plan_digest, "offset": 0, "sample_count": len(rows),
            "items": rows}
    body["shard_digest"] = digest_json(body)
    artifacts.atomic_write_json(task_id, f"attempt-{attempt}/detections.json", body)
    result = {"schema_version": 1, "task_id": task_id, "execution_attempt": attempt,
              "batch_id": "b", "plan_digest": plan_digest,
              "model": {"asset_id": "pt", "sha256": "a" * 64},
              "params": {"imgsz": 640, "confidence": 0.25, "iou": 0.7},
              "sample_count": len(rows), "processed_count": len(rows),
              "failed_count": 0,
              "shards": [{"ref": f"attempt-{attempt}/detections.json", "offset": 0,
                          "sample_count": len(rows),
                          "shard_digest": body["shard_digest"]}],
              "timing": {"total_ms": 1.0, "phases_measured": False}, "ok": True}
    result["result_digest"] = digest_json(result)
    artifacts.atomic_write_json(task_id, f"attempt-{attempt}/result.json", result)
    return result


def _plan_for(sample_ids, *, sha="b" * 64):
    plan = {
        "schema_version": 1, "policy_version": "mother_model_evaluation_v1",
        "batch_id": "b", "project_id": "proj", "dataset_id": "ds", "mode": "review",
        "categories": ["person"],
        "model": {"asset_id": "pt", "label": "m", "sha256": "a" * 64,
                  "size_bytes": 10, "framework": "ultralytics", "task": "detect",
                  "architecture": "", "source_classes": []},
        "params": {"imgsz": 640, "confidence": 0.25, "iou": 0.7, "device": "cpu",
                   "metric_confidence": 0.001},
        "category_mapping": {"mapping": [], "unsupported_categories": [],
                             "source_class_count": 0},
        "samples": [{"sample_id": sample_id, "filename": sample_id, "sha256": sha,
                     "size_bytes": 10, "width": 10, "height": 10,
                     "storage_ref": "", "dataset_id": "ds"} for sample_id in sample_ids],
        "operator": "",
    }
    from platform_core.training_transfer_plan import plan_digest as _plan_digest
    result = dict(plan)
    result["plan_digest"] = _plan_digest(result)
    return result


def _row(sample_id, *, sha="b" * 64, model="a" * 64, attempt=0, plan="p"):
    return {"sample_id": sample_id, "status": "succeeded", "detections": [],
            "detection_count": 0, "execution_attempt": attempt, "plan_digest": plan,
            "image_sha256": sha, "model_sha256": model}


def test_the_frozen_sample_members_must_match_exactly():
    plan = _plan_for(["mmes_a", "mmes_b"])
    digest = plan["plan_digest"]
    rows = [dict(_row("mmes_a"), plan_digest=digest),
            dict(_row("mmes_b"), plan_digest=digest)]
    artifacts = _Artifacts()
    _publish_with_rows(artifacts, rows=rows, plan_digest=digest)
    assert read_run_result(artifacts, _Task(), plan=plan)["published"] is True

    # Same count, different member: refused even though every digest is valid.
    artifacts = _Artifacts()
    _publish_with_rows(artifacts, rows=[
        dict(_row("mmes_a"), plan_digest=digest),
        dict(_row("mmes_c"), plan_digest=digest)], plan_digest=digest)
    with pytest.raises(MotherModelEvaluationError) as caught:
        read_run_result(artifacts, _Task(), plan=plan)
    assert caught.value.code == "MOTHER_EVAL_RESULT_INCOMPLETE"

    # A row whose image bytes differ from the frozen identity is refused.
    one = _plan_for(["mmes_a"])
    artifacts = _Artifacts()
    _publish_with_rows(artifacts, rows=[
        dict(_row("mmes_a", sha="c" * 64), plan_digest=one["plan_digest"])],
        plan_digest=one["plan_digest"])
    with pytest.raises(MotherModelEvaluationError) as caught:
        read_run_result(artifacts, _Task(), plan=one)
    assert caught.value.code == "MOTHER_EVAL_RESULT_IDENTITY_MISMATCH"

    # A missing frozen sample is refused.
    artifacts = _Artifacts()
    _publish_with_rows(artifacts, rows=[
        dict(_row("mmes_a"), plan_digest=digest)], plan_digest=digest)
    with pytest.raises(MotherModelEvaluationError) as caught:
        read_run_result(artifacts, _Task(), plan=plan)
    assert caught.value.code == "MOTHER_EVAL_RESULT_INCOMPLETE"


def test_a_non_terminal_task_is_not_readable_as_a_formal_result():
    artifacts = _Artifacts()
    _publish_with_rows(artifacts, rows=[_row("mmes_a")])
    for status in ("RUNNING", "QUEUED", "CANCEL_REQUESTED"):
        with pytest.raises(MotherModelEvaluationError) as caught:
            read_run_result(artifacts, _Task(status=status))
        assert caught.value.code == "MOTHER_EVAL_RESULT_IDENTITY_MISMATCH"


def test_a_row_from_another_attempt_or_plan_is_refused():
    artifacts = _Artifacts()
    _publish_with_rows(artifacts, rows=[_row("mmes_a", attempt=5)])
    with pytest.raises(MotherModelEvaluationError) as caught:
        read_run_result(artifacts, _Task())
    assert caught.value.code == "MOTHER_EVAL_RESULT_ATTEMPT_MISMATCH"

    artifacts = _Artifacts()
    _publish_with_rows(artifacts, rows=[_row("mmes_a", plan="other")])
    with pytest.raises(MotherModelEvaluationError) as caught:
        read_run_result(artifacts, _Task())
    assert caught.value.code == "MOTHER_EVAL_RESULT_IDENTITY_MISMATCH"
