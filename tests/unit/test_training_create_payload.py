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

def _split_payload(**overrides):
    values = dict(
        split_mode="random_test_from_training_pool",
        train_image_ids=["a", "b", "c"], test_image_ids=[], validation_image_ids=None,
        train_selection_ref=None, test_selection_ref=None, validation_selection_ref=None,
        zip_source_job_ids=None, zip_selection_digest=None,
        experiment_percent=20, validation_percent=20,
        selected_image_ids=None, val_image_ids=None, algorithm_asset_id="a1",
        train_only_image_ids=None,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def _split_dependencies(pool_ids=None):
    from platform_core.training_create_service import TrainingSplitDependencies
    return TrainingSplitDependencies(
        data_dir=lambda: __import__("pathlib").Path("."),
        material_store=lambda _project: None,
        negative_pool_ids=pool_ids,
    )


def test_pool_members_become_train_only_for_the_frozen_split():
    from platform_core.training_create_service import resolve_training_split
    calls = []

    def pool(project_id, algorithm_id, image_ids):
        calls.append((project_id, algorithm_id, tuple(image_ids)))
        return ["b", "not-selected"]

    payload = _split_payload()
    split = resolve_training_split(payload=payload, project_id="p",
                                   dependencies=_split_dependencies(pool))
    assert split.train_only_image_ids == ("b",)
    assert payload.train_only_image_ids == ["b"]
    assert calls and calls[0][0] == "p" and calls[0][1] == "a1"


def test_a_pool_member_cannot_be_the_independent_test_set():
    from platform_core.training_create_service import resolve_training_split
    payload = _split_payload(split_mode="independent_test_set", train_image_ids=["a", "b"],
                             test_image_ids=["p"], experiment_percent=None)
    with pytest.raises(ValueError, match="TRAINING_NEGATIVE_POOL_EVAL_CONFLICT"):
        resolve_training_split(payload=payload, project_id="p",
                               dependencies=_split_dependencies(lambda *_args: ["p"]))


def _split_dependencies_with_restricted(pool_ids, restricted):
    from platform_core.training_create_service import TrainingSplitDependencies
    return TrainingSplitDependencies(
        data_dir=lambda: __import__("pathlib").Path("."),
        material_store=lambda _project: None,
        negative_pool_ids=pool_ids,
        restricted_pool_identity=lambda _project, _ids: restricted,
    )


def test_another_algorithms_pool_member_is_refused_as_the_independent_test_set():
    from platform_core.training_create_service import resolve_training_split
    payload = _split_payload(split_mode="independent_test_set", train_image_ids=["a", "b"],
                             test_image_ids=["foreign"], experiment_percent=None)
    with pytest.raises(ValueError, match="TRAINING_NEGATIVE_POOL_EVAL_CONFLICT"):
        resolve_training_split(
            payload=payload, project_id="p",
            dependencies=_split_dependencies_with_restricted(
                lambda *_args: [], {'member_ids': ['foreign'], 'alias_ids': []}))


def test_a_content_alias_of_a_pool_member_is_refused_as_the_independent_test_set():
    from platform_core.training_create_service import resolve_training_split
    payload = _split_payload(split_mode="independent_test_set", train_image_ids=["a", "b"],
                             test_image_ids=["alias"], experiment_percent=None)
    with pytest.raises(ValueError, match="TRAINING_NEGATIVE_POOL_EVAL_CONFLICT"):
        resolve_training_split(
            payload=payload, project_id="p",
            dependencies=_split_dependencies_with_restricted(
                lambda *_args: [], {'member_ids': [], 'alias_ids': ['alias']}))


def test_a_foreign_pool_member_cannot_enter_train_through_the_ordinary_entrance():
    from platform_core.training_create_service import resolve_training_split
    payload = _split_payload(train_image_ids=["a", "b", "foreign"])
    with pytest.raises(ValueError, match="TRAINING_NEGATIVE_POOL_SCOPE_CONFLICT"):
        resolve_training_split(
            payload=payload, project_id="p",
            dependencies=_split_dependencies_with_restricted(
                lambda *_args: [], {'member_ids': ['foreign'], 'alias_ids': []}))


def test_a_legal_pool_member_still_becomes_train_only_with_the_restricted_owner():
    from platform_core.training_create_service import resolve_training_split
    payload = _split_payload()
    split = resolve_training_split(
        payload=payload, project_id="p",
        dependencies=_split_dependencies_with_restricted(
            lambda *_args: ["b"], {'member_ids': ['b'], 'alias_ids': []}))
    assert split.train_only_image_ids == ("b",)
    assert payload.train_only_image_ids == ["b"]


def test_without_the_pool_owner_the_split_is_unchanged():
    from platform_core.training_create_service import resolve_training_split
    payload = _split_payload()
    split = resolve_training_split(payload=payload, project_id="p",
                                   dependencies=_split_dependencies(None))
    assert split.train_only_image_ids == ()
    assert payload.train_only_image_ids == []
def test_client_supplied_train_only_ids_are_overwritten_by_the_server():
    from platform_core.training_create_service import resolve_training_split
    payload = _split_payload(train_only_image_ids=["forged"])
    split = resolve_training_split(payload=payload, project_id="p",
                                   dependencies=_split_dependencies(lambda *_a: []))
    assert split.train_only_image_ids == ()
    assert payload.train_only_image_ids == []


def test_a_pool_member_without_formal_negative_gt_is_refused():
    from platform_core.training_create_service import TrainingSplitDependencies, resolve_training_split
    deps = TrainingSplitDependencies(
        data_dir=lambda: __import__("pathlib").Path("."),
        material_store=lambda _project: None,
        negative_pool_ids=lambda *_a: ["b"],
        negative_qualified_ids=lambda *_a: [],
    )
    payload = _split_payload()
    with pytest.raises(ValueError, match="TRAINING_NEGATIVE_POOL_UNQUALIFIED"):
        resolve_training_split(payload=payload, project_id="p", dependencies=deps)
    # With formal negative qualification the same member is accepted as Train-only.
    deps = TrainingSplitDependencies(
        data_dir=lambda: __import__("pathlib").Path("."),
        material_store=lambda _project: None,
        negative_pool_ids=lambda *_a: ["b"],
        negative_qualified_ids=lambda *_a: ["b"],
    )
    split = resolve_training_split(payload=_split_payload(), project_id="p", dependencies=deps)
    assert split.train_only_image_ids == ("b",)