from pathlib import Path

from PIL import Image

import pytest

import platform_core.training_evaluation as evaluation


def test_p2_trust_valid_frozen_binding_passes_but_image_count_drift_does_not():
    from platform_core.evaluation_analysis import analyze_evaluation_trust
    snapshot = {**_benchmark_snapshot(), 'snapshot_id': '1' * 64, 'dataset_revision_id': '3' * 64}
    scope = evaluation.build_evaluation_benchmark_scope(snapshot, _benchmark_manifest())
    truth = evaluation.build_evaluation_truth({'status': 'succeeded', 'image_count': 1,
        'protocol': {'mode': 'blind', 'matching_iou': .5}}, task_id='training-task',
        snapshot_id='1' * 64, dataset_revision_id='3' * 64, model_sha256='2' * 64,
        finished_at='2026-10-23T00:00:00Z', benchmark_scope=scope)
    def status(value):
        return analyze_evaluation_trust(value, snapshot, {'task_id': 'training-task'},
            verified_model={'model_sha256': '2' * 64})['checks'][0]['status']
    assert status(truth) == 'passed'
    assert status({**truth, 'image_count': 2}) == 'insufficient_evidence'


def test_p2_deep_comparison_uses_exact_frozen_samples_and_never_guesses_absent_correctness():
    from copy import deepcopy
    from platform_core.evaluation_analysis import compare_sample_outcomes
    scope = {key: 'a' * 64 for key in ('scope_id', 'content_digest', 'ground_truth_digest',
             'label_schema_digest', 'evaluation_input_digest')}
    scope['binding_level'] = 'bundle_verified'
    def sample(image_id, errors):
        return {'image_id': image_id, 'image': image_id + '.jpg', 'image_content_sha256': 'b' * 64,
                'ground_truth_digest': 'c' * 64, 'image_width': 100, 'image_height': 80,
                'tp_count': 1 - errors, 'fp_count': errors, 'fn_count': errors}
    before = {'status': 'succeeded', 'evaluation_id': 'd' * 64, 'evaluation_protocol_id': 'e' * 64,
              'benchmark_scope': scope, 'image_count': 5,
              'sample_outcomes': [sample(str(i), error) for i, error in enumerate([1, 0, 1, 0, 1])]}
    after = deepcopy(before)
    after['sample_outcomes'] = [sample(str(i), error) for i, error in enumerate([0, 1, 1, 0])]
    result = compare_sample_outcomes(before, after)
    assert result['comparable'] is True
    assert result['sample_counts'] == {'improved': 1, 'regressed': 1, 'persistent_error': 1, 'persistent_correct': 1, 'unknown': 1}
    assert result['sample_cohort_complete'] is False
    after['sample_outcomes'][0]['ground_truth_digest'] = 'f' * 64
    assert compare_sample_outcomes(before, after)['sample_counts']['unknown'] == 2
    after['benchmark_scope'] = {**scope, 'scope_id': 'f' * 64}
    rejected = compare_sample_outcomes(before, after)
    assert rejected['comparable'] is False and rejected['samples'] == []


def test_p2_trust_checks_frozen_sha_leaks_without_changing_truth():
    from copy import deepcopy
    from platform_core.evaluation_analysis import analyze_evaluation_trust
    snapshot = {'snapshot_id': 'a' * 64, 'schema_version': 3,
        'ids': {'train': ['train'], 'validation': ['val'], 'test': ['test']},
        'label_schema': [{'class_id': 0, 'code': 'fire'}],
        'images': [{'image_id': image_id, 'role': role, 'content_sha256': 'b' * 64,
                    'annotation_hash': digest * 64, 'annotation_state': 'annotated',
                    'labels': ['fire'], 'group_id': 'event-1'}
                   for image_id, role, digest in [('train', 'train', 'c'), ('val', 'validation', 'c'), ('test', 'test', 'd')]]}
    original = deepcopy(snapshot)
    result = analyze_evaluation_trust({}, snapshot, {})
    checks = {row['code']: row for row in result['checks']}
    assert checks['cross_split_sha256']['status'] == 'risk'
    assert checks['same_sha_different_gt']['status'] == 'risk'
    assert checks['source_isolation']['status'] == 'risk'
    assert checks['identity']['status'] == 'insufficient_evidence'
    assert checks['near_duplicate']['status'] == 'not_checked'
    assert checks['video_time']['status'] == 'insufficient_evidence'
    assert 'score' not in result and snapshot == original


def test_p2_trust_missing_metadata_and_uncovered_classes_never_pass():
    from platform_core.evaluation_analysis import analyze_evaluation_trust
    result = analyze_evaluation_trust({}, {}, {})
    assert not any(row['status'] == 'passed' for row in result['checks'])
    snapshot = {'images': [{'image_id': 'one', 'role': 'test', 'annotation_state': 'unannotated'}],
                'label_schema': [{'class_id': 0, 'code': 'fire'}, {'class_id': 1, 'code': 'smoke'}]}
    result = analyze_evaluation_trust({}, snapshot, {})
    assert next(row for row in result['checks'] if row['code'] == 'ground_truth')['status'] == 'risk'
    assert all(row['status'] == 'not_covered' for row in result['coverage'])


def test_blind_evaluation_finishes_all_predictions_before_reading_hidden_ground_truth(tmp_path: Path, monkeypatch):
    images = tmp_path / "images"
    ground_truth = tmp_path / "hidden"
    images.mkdir()
    ground_truth.mkdir()
    for name in ("a", "b"):
        Image.new("RGB", (100, 100), (20, 30, 40)).save(images / f"{name}.jpg", format="JPEG")
        (ground_truth / f"{name}.txt").write_text("0 0.5 0.5 0.4 0.4\n", encoding="utf-8")

    events = []
    original_read = evaluation._read_ground_truth

    def guarded_read(*args, **kwargs):
        events.append("ground_truth")
        assert events[:2] == ["predict:a.jpg", "predict:b.jpg"]
        return original_read(*args, **kwargs)

    monkeypatch.setattr(evaluation, "_read_ground_truth", guarded_read)

    def predict(image_path: Path):
        events.append(f"predict:{image_path.name}")
        assert "ground_truth" not in events
        return [{"class_id": 0, "confidence": 0.99, "box": [30, 30, 70, 70]}]

    result = evaluation.evaluate_blind_detection(
        images,
        ground_truth,
        predict,
        names={0: "smoke"},
    )

    assert result["status"] == "succeeded"
    assert result["protocol"]["mode"] == "blind_image_only_inference_then_hidden_ground_truth_scoring"
    assert result["metrics"]["metrics/precision(B)"] == 1.0
    assert result["metrics"]["metrics/recall(B)"] == 1.0
    assert result["metrics"]["metrics/mAP50(B)"] == 1.0
    assert result["metrics"]["metrics/mAP50-95(B)"] == 1.0
    assert result["per_class"][0]["label"] == "smoke"


def test_high_map_does_not_mark_unmeasured_model_classes_as_accurate(tmp_path: Path):
    images, ground_truth = tmp_path / "images", tmp_path / "hidden"
    images.mkdir()
    ground_truth.mkdir()
    Image.new("RGB", (100, 100), (10, 20, 30)).save(images / "a.jpg")
    (ground_truth / "a.txt").write_text("0 0.5 0.5 0.4 0.4\n", encoding="utf-8")

    def prediction(_):
        return [
            {"class_id": 0, "confidence": 0.99, "box": [30, 30, 70, 70]},
            # A false alarm for an otherwise untested class must stay visible.
            {"class_id": 2, "confidence": 0.80, "box": [0, 0, 10, 10]},
        ]

    result = evaluation.evaluate_blind_detection(
        images, ground_truth, prediction, names={0: "smoke", 1: "fire", 2: "helmet"}
    )
    assert result["metrics"]["metrics/mAP50(B)"] == 1.0
    coverage = result["class_coverage"]
    assert coverage["source"] == "declared_model_names"
    assert coverage["macro_average_class_count"] == 1
    assert coverage["scored_class_ids"] == [0]
    assert coverage["class_ids_without_test_ground_truth"] == [1, 2]
    per_class = {row["class_id"]: row for row in result["per_class"]}
    assert per_class[1]["evaluation_status"] == "no_test_ground_truth"
    assert per_class[1]["map50"] is None
    assert per_class[2]["map50_95"] is None
    assert per_class[2]["false_positive"] == 1
    frozen = evaluation.build_evaluation_truth(result, task_id="test-high-map")
    assert frozen["class_coverage"] == coverage
    assert frozen["per_class"][1]["map50"] is None
    decision = evaluation.build_iteration_decision(
        frozen, quality_gate={"metric": "map50", "stop_threshold": 0.9}
    )
    assert decision["decision"] == "review_required"
    assert "independent_test_class_coverage_incomplete" in decision["reason_codes"]


def test_blind_evaluation_reports_test_fp_fn_weak_labels_and_error_samples(tmp_path: Path):
    images = tmp_path / "images"
    ground_truth = tmp_path / "hidden"
    images.mkdir()
    ground_truth.mkdir()
    for name in ("a", "b"):
        Image.new("RGB", (100, 100), (20, 30, 40)).save(images / f"{name}.jpg", format="JPEG")
        (ground_truth / f"{name}.txt").write_text("0 0.5 0.5 0.4 0.4\n", encoding="utf-8")

    def predict(image_path: Path):
        if image_path.name == "a.jpg":
            return [
                {"class_id": 0, "confidence": 0.99, "box": [30, 30, 70, 70]},
                {"class_id": 0, "confidence": 0.80, "box": [0, 0, 10, 10]},
            ]
        return []

    result = evaluation.evaluate_blind_detection(images, ground_truth, predict, names={0: "smoke"})
    row = result["per_class"][0]
    assert row["true_positive"] == 1
    assert row["false_positive"] == 1
    assert row["false_negative"] == 1
    assert row["precision"] == 0.5
    assert row["recall"] == 0.5
    assert result["weak_labels"] == ["smoke"]
    samples = {row["image"]: row for row in result["error_samples"]}
    assert samples["a.jpg"]["fp_count"] == 1
    assert samples["b.jpg"]["fn_count"] == 1


def test_confusion_and_confidence_evidence_preserve_wrong_class_and_real_thresholds(tmp_path):
    images, truth = tmp_path / 'images', tmp_path / 'truth'
    images.mkdir(); truth.mkdir()
    Image.new('RGB', (100, 100), 'white').save(images / 'image-id.jpg')
    (truth / 'image-id.txt').write_text('0 0.5 0.5 0.4 0.4\n', encoding='utf-8')
    result = evaluation.evaluate_blind_detection(images, truth, lambda _: [
        {'class_id': 1, 'confidence': .8, 'box': [30, 30, 70, 70]},
    ], names={0: 'helmet', 1: 'person'})
    assert result['per_class'][0]['false_negative'] == 1
    assert result['per_class'][1]['false_positive'] == 1
    assert result['confusion_matrix']['cells'] == [
        {'actual': 0, 'predicted': 1, 'count': 1, 'images': ['image-id.jpg']},
    ]
    assert result['confidence_curves'][0]['points'][0]['recall'] == 0
    frozen = evaluation.build_evaluation_truth(result, task_id='train-evidence', snapshot_id='a' * 64)
    assert frozen['confusion_matrix'] == result['confusion_matrix']
    assert frozen['confidence_curves'] == result['confidence_curves']
    assert frozen['error_samples'][0]['image_id'] == 'image-id'
    assert len(frozen['error_samples'][0]['image_content_sha256']) == 64


def test_inference_size_is_part_of_evaluation_protocol_identity():
    from copy import deepcopy
    raw = {
        "status": "succeeded", "image_count": 1,
        "metrics": {"metrics/mAP50(B)": 0.97},
        "protocol": {
            "mode": "blind_image_only_inference_then_hidden_ground_truth_scoring",
            "predict_imgsz": 800, "predict_conf": 0.001, "predict_nms_iou": 0.7,
        },
    }
    other = deepcopy(raw)
    other["protocol"]["predict_imgsz"] = 640
    a = evaluation.build_evaluation_truth(raw, task_id="imgsz-test")
    b = evaluation.build_evaluation_truth(other, task_id="imgsz-test")
    assert a["protocol"]["predict_imgsz"] == 800
    assert b["protocol"]["predict_imgsz"] == 640
    assert a["evaluation_protocol_id"] != b["evaluation_protocol_id"]
    assert a["evaluation_id"] != b["evaluation_id"]


def test_formal_blind_benchmark_keeps_its_minimum_inference_size():
    """The documented floor is a shareable constant, not a duplicated magic number."""
    assert evaluation.FORMAL_BLIND_EVALUATION_MIN_IMGSZ == 128
    raw = {
        "status": "succeeded", "image_count": 1,
        "metrics": {"metrics/mAP50(B)": 0.5},
        "protocol": {
            "mode": "blind_image_only_inference_then_hidden_ground_truth_scoring",
            "predict_imgsz": 127, "predict_conf": 0.001, "predict_nms_iou": 0.7,
        },
    }
    with pytest.raises(ValueError, match="predict_imgsz is invalid"):
        evaluation.build_evaluation_truth(raw, task_id="imgsz-floor")
    raw["protocol"]["predict_imgsz"] = evaluation.FORMAL_BLIND_EVALUATION_MIN_IMGSZ
    accepted = evaluation.build_evaluation_truth(raw, task_id="imgsz-floor")
    assert accepted["protocol"]["predict_imgsz"] == 128
    # Both blind-benchmark producers raise their prediction size to that floor
    # instead of failing an already successful training.
    for path in ("train_worker.py", "checkpoint_validation_worker.py"):
        source = Path(path).read_text(encoding="utf-8")
        assert "FORMAL_BLIND_EVALUATION_MIN_IMGSZ" in source
        assert "blind_imgsz" in source
        assert '"predict_imgsz": int(blind_imgsz)' in source


def test_evaluation_truth_is_deterministic_public_safe_and_bound_to_model_revision():
    raw = {
        "status": "succeeded",
        "metrics": {"metrics/mAP50(B)": 0.75},
        "per_class": [{"class_id": 0, "label": "smoke", "map50": 0.75}],
        "weak_labels": ["smoke"],
        "error_samples": [{
            "image": "/private/test/a.jpg", "fp_count": 2, "fn_count": 3,
            "fp_labels": ["smoke"], "fn_labels": ["smoke"],
            "signed_url": "https://forbidden.example/object",
        }],
        "image_count": 5,
        "protocol": {
            "mode": "blind_image_only_inference_then_hidden_ground_truth_scoring",
            "operating_conf": 0.25,
            "matching_iou": 0.5,
            "weak_label_threshold": 0.75,
        },
    }
    first = evaluation.build_evaluation_truth(
        raw, task_id="train-1", snapshot_id="snapshot-1",
        dataset_revision_id="a" * 64, model_sha256="b" * 64,
        finished_at="2026-09-19T12:00:00Z",
    )
    second = evaluation.build_evaluation_truth(
        raw, task_id="train-1", snapshot_id="snapshot-1",
        dataset_revision_id="a" * 64, model_sha256="b" * 64, finished_at="later",
    )
    assert first["evaluation_id"] == second["evaluation_id"]
    assert first["error_samples"][0]["image"] == "a.jpg"
    assert "signed_url" not in str(first)
    assert first["dataset_revision_id"] == "a" * 64
    assert first["model_sha256"] == "b" * 64


def test_evaluation_truth_rejects_invalid_content_identity():
    import pytest
    with pytest.raises(ValueError, match="dataset_revision_id"):
        evaluation.build_evaluation_truth(
            {"status": "not_requested"}, task_id="train-2", dataset_revision_id="not-a-sha",
        )
    with pytest.raises(ValueError, match="model_sha256"):
        evaluation.build_evaluation_truth(
            {"status": "not_requested"}, task_id="train-2", model_sha256="not-a-sha",
        )


def test_evaluation_truth_normalizes_legacy_passed_status():
    value = evaluation.build_evaluation_truth(
        {"status": "passed", "metrics": {"metrics/mAP50(B)": 0.8}},
        task_id="legacy-remote-task",
        model_sha256="c" * 64,
    )
    assert value["status"] == "succeeded"
    assert value["metrics"]["metrics/mAP50(B)"] == 0.8


def test_iteration_decision_reuses_training_gate_and_prioritizes_weak_label_data():
    truth = evaluation.build_evaluation_truth(
        {
            "status": "succeeded",
            "metrics": {"metrics/mAP50(B)": 0.78},
            "per_class": [{
                "class_id": 0, "label": "smoke", "precision": 0.8, "recall": 0.6,
                "map50": 0.7, "false_positive": 2, "false_negative": 3,
            }],
            "weak_labels": ["smoke", "fire", "smoke"],
            "error_samples": [{"image": "a.jpg", "fp_count": 2, "fn_count": 3}],
        },
        task_id="train-decision-1",
    )
    decision = evaluation.build_iteration_decision(
        truth,
        quality_gate={"metric": "map50", "continue_threshold": 0.65, "stop_threshold": 0.90},
    )
    assert decision["decision"] == "needs_data"
    assert decision["quality_gate"]["metric_key"] == "metrics/mAP50(B)"
    assert decision["quality_gate"]["metric_value"] == 0.78
    assert decision["weak_labels"] == ["smoke", "fire"]
    assert decision["signals"]["false_positive"] == 2
    assert decision["signals"]["false_negative"] == 3
    assert "supplement_weak_label_data" in decision["recommended_actions"]
    assert decision["automatic_execution"] is False
    assert decision["requires_confirmation"] is True


def test_iteration_decision_ready_continue_and_manual_review_are_explicit():
    ready = evaluation.build_iteration_decision(
        evaluation.build_evaluation_truth(
            {"status": "succeeded", "metrics": {"metrics/mAP50(B)": 0.92}},
            task_id="train-ready",
        ),
        quality_gate={"metric": "map50", "continue_threshold": 0.70, "stop_threshold": 0.90},
    )
    assert ready["decision"] == "ready_for_business_validation"

    ongoing = evaluation.build_iteration_decision(
        evaluation.build_evaluation_truth(
            {"status": "succeeded", "metrics": {"metrics/mAP50(B)": 0.82}},
            task_id="train-ongoing",
        ),
        quality_gate={"metric": "map50", "continue_threshold": 0.70, "stop_threshold": 0.90},
    )
    assert ongoing["decision"] == "continue_training"
    assert ongoing["recommended_actions"] == ["continue_from_current_version"]

    no_gate = evaluation.build_iteration_decision(
        evaluation.build_evaluation_truth(
            {"status": "succeeded", "metrics": {"metrics/mAP50(B)": 0.82}},
            task_id="train-no-gate",
        ),
    )
    assert no_gate["decision"] == "review_required"
    assert no_gate["reason_codes"] == ["stop_threshold_not_configured"]


def test_iteration_decision_is_deterministic_for_same_version_truth():
    truth = evaluation.build_evaluation_truth(
        {"status": "succeeded", "metrics": {"metrics/recall(B)": 0.81}},
        task_id="train-deterministic",
    )
    first = evaluation.build_iteration_decision(
        truth,
        quality_gate={"metric": "recall", "continue_threshold": 0.7, "stop_threshold": 0.9},
    )
    second = evaluation.build_iteration_decision(
        truth,
        quality_gate={"metric": "recall", "continue_threshold": 0.7, "stop_threshold": 0.9},
    )
    assert first["decision_id"] == second["decision_id"]
    assert first["decision"] == "continue_training"


def test_feedback_adoption_outcome_compares_persisted_evaluations_and_source_weak_labels():
    source = evaluation.build_evaluation_truth({
        "status": "succeeded",
        "metrics": {
            "metrics/precision(B)": 0.70,
            "metrics/recall(B)": 0.52,
            "metrics/mAP50(B)": 0.60,
            "metrics/mAP50-95(B)": 0.40,
        },
        "per_class": [{
            "class_id": 0, "label": "smoke", "precision": 0.70, "recall": 0.52,
            "map50": 0.60, "map50_95": 0.40, "true_positive": 10,
            "false_positive": 4, "false_negative": 8, "ground_truth_count": 18,
            "prediction_count": 14,
        }],
        "weak_labels": ["smoke"],
    }, task_id="source-task", model_sha256="1" * 64)
    current = evaluation.build_evaluation_truth({
        "status": "succeeded",
        "metrics": {
            "metrics/precision(B)": 0.82,
            "metrics/recall(B)": 0.72,
            "metrics/mAP50(B)": 0.78,
            "metrics/mAP50-95(B)": 0.55,
        },
        "per_class": [{
            "class_id": 0, "label": "smoke", "precision": 0.82, "recall": 0.72,
            "map50": 0.78, "map50_95": 0.55, "true_positive": 14,
            "false_positive": 2, "false_negative": 4, "ground_truth_count": 18,
            "prediction_count": 16,
        }],
        "weak_labels": [],
    }, task_id="new-task", model_sha256="2" * 64)
    provenance = {
        "schema_version": 1,
        "candidate_set_id": "a" * 64,
        "adoption_id": "b" * 64,
        "action_id": "c" * 64,
        "algorithm_id": "algo-1",
        "version_id": "source-v1",
        "source_candidate_count": 3,
        "adopted_candidate_count": 2,
        "adopted_feedback_ids": ["feedback-1", "feedback-2"],
    }
    outcome = evaluation.build_feedback_adoption_outcome(
        source, current, provenance,
        source_version_id="source-v1",
        new_version_id="new-v2",
    )
    assert outcome["status"] == "comparable"
    assert outcome["comparison_mode"] == "descriptive"
    assert outcome["strictly_comparable"] is False
    assert "benchmark_scope_missing" in outcome["comparison_reason_codes"]
    assert outcome["automatic_execution"] is False
    assert outcome["descriptive_only"] is True
    assert outcome["overall_metrics"]["metrics/mAP50(B)"]["delta"] == 0.18
    effect = outcome["weak_label_effects"][0]
    assert effect["label"] == "smoke"
    assert effect["direction"] == "improved"
    assert effect["metrics"]["recall"]["delta"] == 0.2
    assert effect["weak_signal"]["delta"] == 0.2
    assert effect["false_negative"] == {"before": 8, "after": 4}
    assert len(outcome["outcome_id"]) == 64


def test_feedback_adoption_outcome_is_descriptive_when_evaluation_is_not_comparable():
    source = evaluation.build_evaluation_truth({"status": "not_requested"}, task_id="source-task")
    current = evaluation.build_evaluation_truth({"status": "failed"}, task_id="new-task")
    provenance = {
        "schema_version": 1,
        "candidate_set_id": "a" * 64,
        "adoption_id": "b" * 64,
        "action_id": "c" * 64,
        "algorithm_id": "algo-1",
        "version_id": "source-v1",
        "source_candidate_count": 1,
        "adopted_candidate_count": 1,
        "adopted_feedback_ids": ["feedback-1"],
    }
    outcome = evaluation.build_feedback_adoption_outcome(
        source, current, provenance,
        source_version_id="source-v1",
        new_version_id="new-v2",
    )
    assert outcome["status"] == "not_comparable"
    assert "source_evaluation_not_succeeded" in outcome["reason_codes"]
    assert "new_evaluation_not_succeeded" in outcome["reason_codes"]
    assert outcome["overall_metrics"] == {}
    assert outcome["automatic_execution"] is False


def test_feedback_adoption_outcome_rejects_source_version_mismatch():
    import pytest
    with pytest.raises(ValueError, match="source version"):
        evaluation.build_feedback_adoption_outcome(
            {"status": "succeeded", "evaluation_id": "1" * 64},
            {"status": "succeeded", "evaluation_id": "2" * 64},
            {
                "schema_version": 1,
                "candidate_set_id": "a" * 64,
                "adoption_id": "b" * 64,
                "action_id": "c" * 64,
                "version_id": "source-v1",
            },
            source_version_id="other-version",
            new_version_id="new-v2",
        )


def test_feedback_adoption_outcome_requires_training_base_to_match_provenance():
    provenance = {
        "schema_version": 1,
        "candidate_set_id": "a" * 64,
        "adoption_id": "b" * 64,
        "action_id": "c" * 64,
        "version_id": "candidate-source-v1",
    }
    import pytest
    with pytest.raises(ValueError, match="source version"):
        evaluation.build_feedback_adoption_outcome(
            {"status": "succeeded", "evaluation_id": "1" * 64},
            {"status": "succeeded", "evaluation_id": "2" * 64},
            provenance,
            source_version_id="actual-training-base-v2",
            new_version_id="new-v3",
        )


def _benchmark_snapshot(*, test_annotation_hash="b" * 64, train_hash="9" * 64):
    return {
        "schema_version": 3,
        "test_image_ids": ["test-1"],
        "label_schema": [{"class_id": 0, "code": "smoke"}],
        "images": [
            {
                "image_id": "train-1", "role": "train",
                "content_sha256": train_hash,
                "annotation_hash": "8" * 64,
                "annotation_state": "annotated",
            },
            {
                "image_id": "test-1", "role": "test",
                "content_sha256": "a" * 64,
                "annotation_hash": test_annotation_hash,
                "annotation_state": "annotated",
            },
        ],
    }




def _benchmark_manifest(*, test_content_hash="d" * 64, label_hash="e" * 64):
    return {
        "schema_version": 3,
        "snapshot_id": "",
        "training_input_policy": "ultralytics_jpeg_repair_v1",
        "splits": {
            "test": [{
                "image_id": "test-1",
                "source_content_sha256": "a" * 64,
                "content_sha256": test_content_hash,
                "label_sha256": label_hash,
                "training_input_policy": "ultralytics_jpeg_repair_v1",
            }],
        },
    }

def test_evaluation_benchmark_scope_is_stable_for_same_test_truth_only():
    first = evaluation.build_evaluation_benchmark_scope(_benchmark_snapshot())
    train_changed = evaluation.build_evaluation_benchmark_scope(
        _benchmark_snapshot(train_hash="7" * 64)
    )
    ground_truth_changed = evaluation.build_evaluation_benchmark_scope(
        _benchmark_snapshot(test_annotation_hash="c" * 64)
    )
    assert first["scope_id"] == train_changed["scope_id"]
    assert first["scope_id"] != ground_truth_changed["scope_id"]
    assert first["test_image_count"] == 1
    assert first["binding_level"] == "snapshot_truth"
    assert len(first["content_digest"]) == 64
    assert len(first["ground_truth_digest"]) == 64
    bound = evaluation.build_evaluation_benchmark_scope(
        _benchmark_snapshot(), _benchmark_manifest(),
    )
    assert bound["binding_level"] == "bundle_verified"
    assert len(bound["evaluation_input_digest"]) == 64
    assert bound["training_input_policy"] == "ultralytics_jpeg_repair_v1"
    assert bound["scope_id"] != first["scope_id"]


def test_evaluation_truth_persists_benchmark_and_rejects_partial_test_execution():
    import pytest
    scope = evaluation.build_evaluation_benchmark_scope(_benchmark_snapshot())
    result = evaluation.build_evaluation_truth(
        {
            "status": "succeeded",
            "image_count": 1,
            "metrics": {"metrics/mAP50(B)": 0.8},
            "protocol": {
                "mode": "blind_image_only_inference_then_hidden_ground_truth_scoring",
                "operating_conf": 0.25,
                "matching_iou": 0.5,
                "iou_thresholds": [0.5, 0.55],
            },
        },
        task_id="benchmark-task",
        snapshot_id="1" * 64,
        model_sha256="2" * 64,
        benchmark_scope=scope,
    )
    assert result["benchmark_scope"]["scope_id"] == scope["scope_id"]
    assert result["evaluation_protocol_version"] == 1
    assert len(result["evaluation_protocol_id"]) == 64
    with pytest.raises(ValueError, match="image_count"):
        evaluation.build_evaluation_truth(
            {"status": "succeeded", "image_count": 0},
            task_id="partial-benchmark-task",
            benchmark_scope=scope,
        )


def test_feedback_adoption_outcome_marks_same_benchmark_and_protocol_strictly_comparable():
    scope = evaluation.build_evaluation_benchmark_scope(
        _benchmark_snapshot(), _benchmark_manifest(),
    )
    raw = {
        "status": "succeeded",
        "image_count": 1,
        "metrics": {
            "metrics/precision(B)": 0.7,
            "metrics/recall(B)": 0.6,
            "metrics/mAP50(B)": 0.65,
            "metrics/mAP50-95(B)": 0.4,
        },
        "protocol": {
            "mode": "blind_image_only_inference_then_hidden_ground_truth_scoring",
            "operating_conf": 0.25,
            "matching_iou": 0.5,
            "iou_thresholds": [0.5, 0.55],
        },
    }
    source = evaluation.build_evaluation_truth(
        raw, task_id="strict-source", model_sha256="1" * 64,
        benchmark_scope=scope,
    )
    current_raw = dict(raw)
    current_raw["metrics"] = {
        **raw["metrics"],
        "metrics/recall(B)": 0.75,
        "metrics/mAP50(B)": 0.8,
    }
    current = evaluation.build_evaluation_truth(
        current_raw, task_id="strict-new", model_sha256="2" * 64,
        benchmark_scope=scope,
    )
    provenance = {
        "schema_version": 1,
        "candidate_set_id": "a" * 64,
        "adoption_id": "b" * 64,
        "action_id": "c" * 64,
        "version_id": "source-v1",
    }
    outcome = evaluation.build_feedback_adoption_outcome(
        source, current, provenance,
        source_version_id="source-v1", new_version_id="new-v2",
    )
    assert outcome["status"] == "comparable"
    assert outcome["comparison_mode"] == "strict"
    assert outcome["strictly_comparable"] is True
    assert outcome["comparison_reason_codes"] == []
    assert outcome["source_benchmark_scope_id"] == scope["scope_id"]
    assert outcome["new_benchmark_scope_id"] == scope["scope_id"]


def test_feedback_adoption_outcome_keeps_different_benchmarks_descriptive():
    source_scope = evaluation.build_evaluation_benchmark_scope(
        _benchmark_snapshot(), _benchmark_manifest(),
    )
    new_scope = evaluation.build_evaluation_benchmark_scope(
        _benchmark_snapshot(test_annotation_hash="c" * 64),
        _benchmark_manifest(),
    )
    raw = {
        "status": "succeeded", "image_count": 1,
        "metrics": {"metrics/mAP50(B)": 0.7},
        "protocol": {
            "mode": "blind_image_only_inference_then_hidden_ground_truth_scoring",
            "operating_conf": 0.25, "matching_iou": 0.5,
        },
    }
    source = evaluation.build_evaluation_truth(
        raw, task_id="descriptive-source", benchmark_scope=source_scope,
    )
    current = evaluation.build_evaluation_truth(
        raw, task_id="descriptive-new", benchmark_scope=new_scope,
    )
    outcome = evaluation.build_feedback_adoption_outcome(
        source, current,
        {
            "schema_version": 1,
            "candidate_set_id": "a" * 64,
            "adoption_id": "b" * 64,
            "action_id": "c" * 64,
            "version_id": "source-v1",
        },
        source_version_id="source-v1", new_version_id="new-v2",
    )
    assert outcome["status"] == "comparable"
    assert outcome["comparison_mode"] == "descriptive"
    assert outcome["strictly_comparable"] is False
    assert "benchmark_scope_mismatch" in outcome["comparison_reason_codes"]


def test_feedback_adoption_outcome_keeps_snapshot_only_benchmark_descriptive():
    scope = evaluation.build_evaluation_benchmark_scope(_benchmark_snapshot())
    raw = {
        "status": "succeeded",
        "image_count": 1,
        "metrics": {"metrics/mAP50(B)": 0.7},
        "protocol": {
            "mode": "blind_image_only_inference_then_hidden_ground_truth_scoring",
            "operating_conf": 0.25,
            "matching_iou": 0.5,
        },
    }
    source = evaluation.build_evaluation_truth(
        raw, task_id="snapshot-only-source", benchmark_scope=scope,
    )
    current = evaluation.build_evaluation_truth(
        raw, task_id="snapshot-only-new", benchmark_scope=scope,
    )
    outcome = evaluation.build_feedback_adoption_outcome(
        source,
        current,
        {
            "schema_version": 1,
            "candidate_set_id": "a" * 64,
            "adoption_id": "b" * 64,
            "action_id": "c" * 64,
            "version_id": "source-v1",
        },
        source_version_id="source-v1",
        new_version_id="new-v2",
    )
    assert outcome["comparison_mode"] == "descriptive"
    assert outcome["strictly_comparable"] is False
    assert "benchmark_input_binding_missing" in outcome["comparison_reason_codes"]


def test_evaluation_benchmark_scope_rejects_manifest_cohort_or_source_mismatch():
    import pytest
    wrong_cohort = _benchmark_manifest()
    wrong_cohort["splits"]["test"][0]["image_id"] = "other-test"
    with pytest.raises(ValueError, match="unknown test image|cohort"):
        evaluation.build_evaluation_benchmark_scope(
            _benchmark_snapshot(), wrong_cohort,
        )

    wrong_source = _benchmark_manifest()
    wrong_source["splits"]["test"][0]["source_content_sha256"] = "f" * 64
    with pytest.raises(ValueError, match="differs from snapshot truth"):
        evaluation.build_evaluation_benchmark_scope(
            _benchmark_snapshot(), wrong_source,
        )


def test_blind_evaluation_preserves_true_error_count_and_ranks_late_high_severity(tmp_path: Path):
    images, gt = tmp_path / "images", tmp_path / "hidden"
    images.mkdir()
    gt.mkdir()
    for index in range(205):
        name = f"img_{index:03d}"
        Image.new("RGB", (100, 80)).save(images / f"{name}.jpg")
        boxes = ["0 0.5 0.5 0.3 0.3"]
        if index == 204:
            boxes *= 12
        (gt / f"{name}.txt").write_text("\n".join(boxes) + "\n", encoding="utf-8")

    result = evaluation.evaluate_blind_detection(images, gt, lambda _: [], names={0: "person"})
    assert result["image_count"] == 205
    assert result["error_sample_count"] == 205
    assert len(result["error_samples"]) == 200
    assert result["error_samples"][0]["image"] == "img_204.jpg"
    assert result["error_samples"][0]["fn_count"] == 12
    assert result["error_samples"][0]["image_width"] == 100
    assert len(result["error_samples"][0]["gt_boxes"]) == 12
    assert all(not x["matched"] for x in result["error_samples"][0]["gt_boxes"])
    assert all(row["pred_boxes"] == [] for row in result["error_samples"])


def test_evaluation_evidence_is_bounded_safe_and_retains_true_error_count():
    raw = {
        "status": "succeeded",
        "metrics": {"metrics/mAP50(B)": 0.31},
        "per_class": [{"class_id": 0, "label": "No_helmet",
                       "ground_truth_count": 85, "true_positive": 0,
                       "false_positive": 0, "false_negative": 85,
                       "recall": 0, "map50": 0.002}],
        "weak_labels": ["No_helmet"],
        "error_sample_count": 230,
        "error_samples": [{"image": "../test.png", "fp_count": 1, "fn_count": 1,
                           "image_width": 100, "image_height": 80,
                           "gt_boxes": [{"class_id": 0, "label": "No_helmet",
                                          "box": [10, 15, 40, 60], "matched": False},
                                         {"box": [float("nan"), 1, 2, 3]}],
                           "pred_boxes": [{"class_id": 1, "label": "helmet",
                                            "box": [11, 15, 42, 60], "matched": False,
                                            "confidence": 0.8}],
                           "hidden_path": "/server/private/file.txt"}],
    }
    truth = evaluation.build_evaluation_truth(raw, task_id="training-test")
    assert truth["error_sample_count"] == 230
    assert truth["error_samples"][0]["image"] == "test.png"
    assert truth["error_samples"][0]["gt_boxes"] == [{
        "class_id": 0, "label": "No_helmet", "box": [10., 15., 40., 60.],
        "matched": False, "kind": "ground_truth"
    }]
    assert "hidden_path" not in str(truth)
    assert truth["error_samples"][0]["pred_boxes"][0]["confidence"] == 0.8


def test_zero_true_positive_class_requires_diagnosis_not_data_confirmation():
    truth = evaluation.build_evaluation_truth({
        "status": "succeeded",
        "metrics": {"metrics/mAP50(B)": 0.298},
        "per_class": [
            {"class_id": 0, "label": "No_helmet", "true_positive": 0,
             "false_positive": 0, "false_negative": 85, "ground_truth_count": 85,
             "precision": 0.0, "recall": 0.0, "map50": 0.002},
            {"class_id": 1, "label": "helmet", "true_positive": 195,
             "false_positive": 88, "false_negative": 164, "ground_truth_count": 359,
             "precision": 0.689, "recall": 0.543, "map50": 0.594}
        ],
        "weak_labels": ["No_helmet", "helmet"],
    }, task_id="helmet-test")
    decision = evaluation.build_iteration_decision(truth, quality_gate={"metric": "map50", "stop_threshold": 0.9})
    assert decision["decision"] == "review_required"
    assert "critical_class_zero_true_positives" in decision["reason_codes"]
    assert decision["critical_labels"] == ["No_helmet"]
    assert decision["class_diagnostics"][0]["code"] == "zero_true_positives"
    assert decision["class_diagnostics"][0]["root_cause_confirmed"] is False
    assert "inspect_class_mapping" in decision["recommended_actions"]
    assert "supplement_weak_label_data" not in decision["recommended_actions"]
    assert decision["automatic_execution"] is False


def test_fire_class_diagnosis_preserves_smoke_success_without_fabricating_cause():
    truth = evaluation.build_evaluation_truth({
        "status": "succeeded",
        "metrics": {"metrics/mAP50(B)": 0.772},
        "per_class": [
            {"class_id": 0, "label": "fire1", "true_positive": 2073,
             "false_positive": 1085, "false_negative": 870, "ground_truth_count": 2943,
             "recall": 0.704, "map50": 0.709},
            {"class_id": 1, "label": "smoke1", "true_positive": 1984,
             "false_positive": 616, "false_negative": 406, "ground_truth_count": 2390,
             "recall": 0.83, "map50": 0.835},
        ],
        "weak_labels": ["fire1"],
    }, task_id="fire-test")
    decision = evaluation.build_iteration_decision(truth, quality_gate={"metric": "map50", "stop_threshold": 0.95})
    assert decision["decision"] == "needs_data"
    assert [row["label"] for row in decision["class_diagnostics"]] == ["fire1"]
    assert decision["class_diagnostics"][0]["code"] == "class_detection_below_reference"
    assert "review_fp_fn_samples" in decision["recommended_actions"]
    assert decision["class_diagnostics"][0]["root_cause_confirmed"] is False


def test_overlapping_objects_use_identical_tp_fp_fn_for_class_score_and_image_evidence(tmp_path: Path):
    """Higher confidence wins first, even when IoU-first would match both boxes."""
    images = tmp_path / "images"
    hidden = tmp_path / "hidden"
    images.mkdir()
    hidden.mkdir()
    Image.new("RGB", (100, 100), (20, 30, 40)).save(images / "overlap.jpg")
    # GT: [20,20,60,60] and [40,20,80,60].
    (hidden / "overlap.txt").write_text(
        "0 0.4 0.4 0.4 0.4\n0 0.6 0.4 0.4 0.4\n",
        encoding="utf-8",
    )

    result = evaluation.evaluate_blind_detection(
        images, hidden,
        lambda _: [
            {"class_id": 0, "confidence": 0.95, "box": [28, 20, 68, 60]},
            {"class_id": 0, "confidence": 0.65, "box": [20, 20, 60, 60]},
        ],
        names={0: "person"},
    )
    score = result["per_class"][0]
    assert (score["true_positive"], score["false_positive"], score["false_negative"]) == (1, 1, 1)
    assert result["error_sample_count"] == 1
    sample, = result["error_samples"]
    assert (sample["fp_count"], sample["fn_count"]) == (1, 1)
    assert [row["matched"] for row in sample["pred_boxes"]] == [True, False]
    assert [row["matched"] for row in sample["gt_boxes"]] == [True, False]
    assert sum(row["fp_count"] for row in result["error_samples"]) == score["false_positive"]
    assert sum(row["fn_count"] for row in result["error_samples"]) == score["false_negative"]


def test_version_comparison_requires_identical_verified_inputs_and_reports_class_regression():
    import copy
    source = {"status":"succeeded", "evaluation_id":"a"*64, "evaluation_protocol_id":"b"*64,
              "benchmark_scope":{key:"c"*64 for key in
                 ("scope_id","content_digest","ground_truth_digest","label_schema_digest","evaluation_input_digest")},
              "metrics":{"metrics/mAP50(B)":.6},
              "per_class":[{"label":"critical","recall":.8,"map50":.7,"false_negative":2}]}
    source["benchmark_scope"]["binding_level"]="bundle_verified"
    current=copy.deepcopy(source)
    current["metrics"]["metrics/mAP50(B)"]=.7
    current["per_class"][0].update(recall=.5,false_negative=5)
    result=evaluation.compare_evaluations(source,current)
    assert result["comparable"] is True
    assert result["metrics"]["metrics/mAP50(B)"]["delta"] == .1
    assert result["regressed_labels"] == ["critical"]
    for key in ("scope_id","content_digest","ground_truth_digest","label_schema_digest","evaluation_input_digest"):
        drift=copy.deepcopy(current)
        drift["benchmark_scope"][key]="d"*64
        rejected=evaluation.compare_evaluations(source,drift)
        assert rejected["comparable"] is False
        assert rejected["metrics"] == {}
    current["evaluation_protocol_id"]="e"*64
    assert evaluation.compare_evaluations(source,current)["comparable"] is False


def test_strict_rank_evidence_requires_verified_independence_and_binds_protocol():
    scope = {key: 'c' * 64 for key in (
        'scope_id', 'content_digest', 'ground_truth_digest',
        'label_schema_digest', 'evaluation_input_digest',
    )}
    scope['binding_level'] = 'bundle_verified'
    base = {
        'status': 'succeeded', 'evaluation_id': 'a' * 64,
        'evaluation_protocol_id': 'b' * 64, 'benchmark_scope': scope,
        'historical_independence': 'verified_independent',
        'metrics': {'metrics/mAP50(B)': .6},
        'per_class': [{'class_id': 0, 'label': 'fire', 'recall': .8, 'map50': .7}],
    }
    evidence = evaluation.evaluation_strict_rank_evidence(base)
    assert evidence['strict_rank_eligible'] is True and evidence['key']
    # Missing or unknown independence can never join a strict ranking.
    for independence in ('', None, 'assumed_unseen', 'known_exposed', 'unavailable'):
        variant = {**base, 'historical_independence': independence}
        rejected = evaluation.evaluation_strict_rank_evidence(variant)
        assert rejected['strict_rank_eligible'] is False
        assert 'benchmark_historical_independence_unverified' in rejected['reasons']
        # Overall metrics stay comparable; only ranking eligibility is withheld.
        assert rejected['overall_comparable'] is True
    # The protocol is part of the ranking key, not just a displayed field.
    other_protocol = evaluation.evaluation_strict_rank_evidence({**base, 'evaluation_protocol_id': 'd' * 64})
    assert other_protocol['key'] != evidence['key']
    # Ambiguous class identity blocks the class-level contract and strict ranking.
    legacy = {**base, 'per_class': [
        {'label': 'same', 'recall': .9, 'map50': .9},
        {'label': 'same', 'recall': .8, 'map50': .8},
    ]}
    ambiguous = evaluation.evaluation_strict_rank_evidence(legacy)
    assert ambiguous['strict_rank_eligible'] is False
    assert 'class_identity_ambiguous' in ambiguous['reasons']
    assert ambiguous['overall_comparable'] is True and ambiguous['class_comparable'] is False
    # Legacy comparison behaviour is unchanged: it still compares without the
    # verified-independence requirement it never had.
    assert evaluation.compare_evaluations(base, {**base, 'metrics': {'metrics/mAP50(B)': .7}})['comparable'] is True
    # The historical reason codes are stable.
    drift = evaluation.compare_evaluations(base, {**base, 'benchmark_scope': {**scope, 'scope_id': 'd' * 64}})
    assert drift['reason_codes'] == ['benchmark_scope_mismatch']
    missing = evaluation.compare_evaluations(base, {**base, 'benchmark_scope': {**scope, 'scope_id': ''}})
    assert missing['reason_codes'] == ['benchmark_evidence_missing']


def test_version_comparison_uses_class_id_when_display_labels_are_duplicated():
    import copy
    scope = {key: 'c' * 64 for key in (
        'scope_id', 'content_digest', 'ground_truth_digest',
        'label_schema_digest', 'evaluation_input_digest',
    )}
    scope['binding_level'] = 'bundle_verified'
    source = {
        'status': 'succeeded', 'evaluation_id': 'a' * 64,
        'evaluation_protocol_id': 'b' * 64, 'benchmark_scope': scope,
        'metrics': {'metrics/mAP50(B)': .85},
        'per_class': [
            {'class_id': 0, 'label': 'same', 'recall': .9, 'map50': .9, 'false_negative': 1},
            {'class_id': 1, 'label': 'same', 'recall': .8, 'map50': .8, 'false_negative': 2},
        ],
    }
    current = copy.deepcopy(source)
    current['per_class'][0].update(recall=.1, map50=.1, false_negative=9)
    result = evaluation.compare_evaluations(source, current)
    assert result['comparable'] is True
    assert len(result['classes']) == 2
    regressed = [row for row in result['classes'] if row.get('regressed')]
    assert [(row['class_id'], row['label']) for row in regressed] == [(0, 'same')]
    assert result['regressed_class_ids'] == [0]
    assert result['regressed_labels'] == ['same · ID 0']


def test_version_comparison_marks_ambiguous_legacy_duplicate_labels_non_comparable():
    scope = {key: 'c' * 64 for key in (
        'scope_id', 'content_digest', 'ground_truth_digest',
        'label_schema_digest', 'evaluation_input_digest',
    )}
    scope['binding_level'] = 'bundle_verified'
    value = {
        'status': 'succeeded', 'evaluation_id': 'a' * 64,
        'evaluation_protocol_id': 'b' * 64, 'benchmark_scope': scope,
        'metrics': {},
        'per_class': [
            {'label': 'same', 'recall': .9, 'map50': .9},
            {'label': 'same', 'recall': .8, 'map50': .8},
        ],
    }
    result = evaluation.compare_evaluations(value, value)
    assert result['comparable'] is False
    assert 'class_identity_ambiguous' in result['reason_codes']



def test_finalization_passes_verified_frozen_test_bundle_into_independent_evaluation():
    """The durable version must not discard an already-verified Test binding."""
    import ast

    # This is a source-level wiring guard. Do not import the heavy training
    # runtime into the lightweight Algorithm SQL Store CI environment.
    module = (Path(__file__).resolve().parents[2] / "platform_core" / "training_tasks.py").read_text(
        encoding="utf-8"
    )
    tree = ast.parse(module)
    handler = next(
        node for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "TrainingHandler"
    )
    finalizer = next(
        node for node in handler.body
        if isinstance(node, ast.FunctionDef) and node.name == "_finalize_completed_job"
    )
    source = ast.get_source_segment(module, finalizer)
    assert "verification = verify_portable_dataset(manifest_path)" in source
    assert "benchmark_scope = build_evaluation_benchmark_scope(" in source
    assert "snapshot, _json(manifest_path, {})" in source
    assert "benchmark_scope=benchmark_scope" in source
    assert source.index("verification = verify_portable_dataset(manifest_path)") < source.index(
        "benchmark_scope = build_evaluation_benchmark_scope("
    )
    assert source.index("benchmark_scope = build_evaluation_benchmark_scope(") < source.index(
        "evaluation = build_evaluation_truth("
    )


def test_strict_bundle_bound_test_evidence_survives_credibility_and_does_not_fake_field_accuracy():
    from platform_core.training_evaluation import build_training_metric_credibility

    scope = evaluation.build_evaluation_benchmark_scope(
        _benchmark_snapshot(), _benchmark_manifest(),
    )
    assert scope["binding_level"] == "bundle_verified"
    truth = evaluation.build_evaluation_truth({
        "status": "succeeded",
        "image_count": 1,
        "metrics": {"metrics/mAP50(B)": .98},
        "protocol": {
            "mode": "blind_image_only_inference_then_hidden_ground_truth_scoring",
            "predict_imgsz": 800, "predict_conf": .001, "predict_nms_iou": .7,
        },
        "class_coverage": {
            "schema_version": 1,
            "source": "declared_model_names",
        },
    }, task_id="strict-bound-test",
       snapshot_id="1" * 64, benchmark_scope=scope)
    diagnosis = build_training_metric_credibility({
        "metrics": {"metrics/mAP50(B)": .97},
    }, truth, input_quality={})
    assert "independent_test_input_binding_unverified" not in diagnosis["reason_codes"]
    assert diagnosis["production_accuracy_verified"] is False

    # Historical snapshot versions never impersonate a materialized Test.
    assert evaluation.build_evaluation_benchmark_scope({"schema_version": 2}) == {}

def test_all_sample_outcomes_and_formal_matching_evidence(tmp_path):
    from copy import deepcopy
    images, gt = tmp_path / 'images', tmp_path / 'gt'
    images.mkdir(); gt.mkdir()
    for name in ('correct', 'error', 'empty'):
        Image.new('RGB', (100, 100), 'white').save(images / (name + '.jpg'))
        (gt / (name + '.txt')).write_text('' if name == 'empty' else '0 0.5 0.5 0.4 0.4\n')
    def predict(path):
        if path.stem == 'empty':
            return []
        return [{'class_id': 0, 'confidence': .9, 'box': [30, 30, 70, 70]}] if path.stem == 'correct' else [
            {'class_id': 1, 'confidence': .9, 'box': [30, 30, 70, 70]}]
    raw = evaluation.evaluate_blind_detection(images, gt, predict, names={0: 'a', 1: 'b'})
    outcomes = {row['image_id']: row for row in raw['sample_outcomes']}
    assert len(outcomes) == 3
    assert [(outcomes[key]['tp_count'], outcomes[key]['fp_count'], outcomes[key]['fn_count'])
            for key in ('correct', 'error', 'empty')] == [(1, 0, 0), (0, 1, 1), (0, 0, 0)]
    evidence = {row['image_id']: row for row in raw['sample_evidence']}
    box = evidence['correct']['pred_boxes'][0]
    assert (box['prediction_index'], box['target_index'], box['matched_iou']) == (0, 0, 1.0)
    assert evidence['error']['pred_boxes'][0]['diagnostic_tags'] == ['wrong_class']
    before = deepcopy(raw)
    frozen = evaluation.build_evaluation_truth(raw, task_id='sample-evidence')
    assert frozen['sample_outcomes'] == raw['sample_outcomes']
    assert frozen['sample_evidence'] == raw['sample_evidence']
    assert raw == before
    legacy = evaluation.build_evaluation_truth({'status': 'succeeded'}, task_id='legacy')
    assert 'sample_outcomes' not in legacy and 'sample_evidence' not in legacy


def test_trust_uses_only_frozen_video_near_duplicate_and_derivative_relations():
    from platform_core.evaluation_analysis import analyze_evaluation_trust

    def row(image_id, role, *, video="", near="", derived=""):
        item = {"image_id": image_id, "role": role, "content_sha256": (role[0] * 64),
                "annotation_hash": "a" * 64, "annotation_state": "annotated", "labels": ["fire"]}
        if video:
            item["video_task_id"] = video
        if near:
            item["near_duplicate_group_id"] = near
        if derived:
            item["derived_from_image_id"] = derived
        return item

    leaked = {"snapshot_id": "a" * 64, "dataset_revision_id": "d" * 64,
              "label_schema": [{"class_id": 0, "code": "fire"}],
              "ids": {"train": ["t"], "validation": ["v"], "test": ["s"]},
              "images": [
                  row("t", "train", video="video-1", near="near-1", derived="original-1"),
                  row("v", "validation", video="video-1", near="near-1", derived="original-1"),
                  row("s", "test", video="video-2"),
              ]}
    checks = {item["code"]: item for item in analyze_evaluation_trust({}, leaked, {})["checks"]}
    assert checks["video_time"]["status"] == "risk"
    assert checks["near_duplicate"]["status"] == "risk"
    assert checks["derived_relation"]["status"] == "risk"
    assert "3/3" in checks["video_time"]["explanation"]
    assert all(item.get("member_count", 0) == 2 for item in checks["video_time"]["details"])

    clean = {"snapshot_id": "b" * 64, "dataset_revision_id": "e" * 64,
             "label_schema": [{"class_id": 0, "code": "fire"}],
             "ids": {"train": ["t"], "validation": ["v"], "test": ["s"]},
             "images": [row("t", "train", video="video-1"),
                        row("v", "validation", video="video-2"),
                        row("s", "test", video="video-3")]}
    clean_checks = {item["code"]: item for item in analyze_evaluation_trust({}, clean, {})["checks"]}
    assert clean_checks["video_time"]["status"] == "passed"
    assert clean_checks["near_duplicate"]["status"] == "not_checked"
    assert clean_checks["derived_relation"]["status"] == "insufficient_evidence"


def test_blind_evaluation_records_real_fp_and_fn_samples_with_identity(tmp_path):
    """Deterministic scoring contract: FP/FN rows come from the formal owner."""
    from PIL import Image
    import platform_core.training_evaluation as evaluation

    images=tmp_path/'images'; truth=tmp_path/'truth'
    images.mkdir(); truth.mkdir()
    for name in ('tp.png','fp_fn.png'):
        Image.new('RGB',(64,64),(20,30,40)).save(images/name)
    (truth/'tp.txt').write_text('0 0.5 0.5 0.5 0.5\n',encoding='utf-8')
    (truth/'fp_fn.txt').write_text('0 0.2 0.2 0.1 0.1\n',encoding='utf-8')

    def predict(path):
        if path.name=='tp.png':
            return [{'class_id':0,'confidence':0.9,'box':[16,16,48,48]}]
        return [{'class_id':0,'confidence':0.8,'box':[48,48,56,56]}]

    result=evaluation.evaluate_blind_detection(images,truth,predict,names={0:'person'})
    assert result['status']=='succeeded' and result['image_count']==2
    rows={row['image_id']:row for row in result['error_samples']}
    assert set(rows)=={'fp_fn'}
    assert rows['fp_fn']['fp_count']==1 and rows['fp_fn']['fn_count']==1
    assert rows['fp_fn']['fp_labels']==['person'] and rows['fp_fn']['fn_labels']==['person']
    assert result['error_sample_count']==1

    truth_doc=evaluation.build_evaluation_truth(result,task_id='t')
    assert truth_doc['status']=='succeeded' and truth_doc['image_count']==2
    sample=truth_doc['error_samples'][0]
    assert sample['image_id']=='fp_fn' and len(sample['image_content_sha256'])==64
    assert sample['image_width']==64 and sample['image_height']==64 and sample['fp_count']==1 and sample['fn_count']==1
    preds=[row for row in sample['pred_boxes'] if row['kind']=='prediction']
    gts=[row for row in sample['gt_boxes'] if row['kind']=='ground_truth']
    assert preds and gts
    assert preds[0]['class_id']==0 and len(preds[0]['box'])==4 and 0<=preds[0]['confidence']<=1
    assert gts[0]['class_id']==0 and len(gts[0]['box'])==4
    # A perfect detection produces no error sample, and a recorded zero stays zero.
    assert truth_doc['error_sample_count']==len(truth_doc['error_samples'])
