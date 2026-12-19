"""MM-TRANSFER plan contracts: identities, strategy matrix, mapping validation."""
from __future__ import annotations

import hashlib

import pytest

from platform_core.training_transfer_plan import (
    TransferPlanError,
    plan_digest,
    public_preview,
    resolve_transfer_plan,
    strategy_explanation,
    verify_plan,
)

COCO_NAMES = [
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck",
    "boat", "traffic light",
]


def _digest(seed: str) -> str:
    return hashlib.sha256(seed.encode()).hexdigest()


def source(names=COCO_NAMES, *, kind="mother_model", nc=None, sha=True, task="detect", framework="ultralytics"):
    rows = [{"class_id": index, "name": name} for index, name in enumerate(names)]
    return {
        "kind": kind,
        "asset_id": "pt_source",
        "base_version_id": None,
        "sha256": _digest("source") if sha else "",
        "size_bytes": 5_400_000,
        "framework": framework,
        "task": task,
        "architecture": "DetectionModel",
        "nc": len(rows) if nc is None else nc,
        "names": rows,
    }


def target(codes, *, output_names=None):
    names = output_names or {}
    return {"nc": len(codes), "classes": [
        {"class_id": index, "code": code,
         "output_name": names.get(code, code)}
        for index, code in enumerate(codes)
    ]}


def test_eighty_class_mother_to_single_known_class_is_mapped_transfer():
    plan = resolve_transfer_plan(source=source(), target=target(["person"]))
    assert plan["resolved_strategy"] == "mapped_transfer"
    assert plan["classes"] == [{
        "target_class_id": 0, "target_code": "person", "target_output_name": "person",
        "source_class_id": 0, "source_name": "person", "match_kind": "automatic_exact",
        "status": "mapped", "decision": "automatic",
    }]
    assert plan["new_target_class_ids"] == []
    assert 0 not in plan["ignored_source_class_ids"]
    assert len(plan["ignored_source_class_ids"]) == len(COCO_NAMES) - 1
    assert "1 个类别可继承" in strategy_explanation(plan)


def test_non_coco_targets_have_no_automatic_match_and_reset_class_outputs():
    plan = resolve_transfer_plan(source=source(), target=target(["fire", "smoke"]))
    assert plan["resolved_strategy"] == "reset_class_outputs"
    assert plan["mappings"] == []
    assert plan["new_target_class_ids"] == [0, 1]
    assert all(row["status"] == "reset" for row in plan["classes"])
    assert all(row["source_class_id"] is None for row in plan["classes"])


def test_mixed_known_and_unknown_targets_partially_inherit():
    plan = resolve_transfer_plan(
        source=source(), target=target(["person", "fire", "smoke"]))
    assert plan["resolved_strategy"] == "mapped_transfer"
    assert [(row["target_code"], row["status"]) for row in plan["classes"]] == [
        ("person", "mapped"), ("fire", "newly_initialized"), ("smoke", "newly_initialized")]
    assert plan["new_target_class_ids"] == [1, 2]


def test_manual_semantic_mapping_is_confirmed_not_guessed():
    plan = resolve_transfer_plan(
        source=source(), target=target(["人员"]),
        mappings=[{"source_class_id": 0, "source_name": "person", "target_code": "人员"}],
    )
    assert plan["resolved_strategy"] == "mapped_transfer"
    assert plan["classes"][0]["match_kind"] == "manual_confirmed"
    assert plan["classes"][0]["source_name"] == "person"
    assert plan["classes"][0]["target_output_name"] == "人员"


def test_name_matching_ignores_case_and_surrounding_spaces():
    plan = resolve_transfer_plan(
        source=source([" Person "]), target=target(["person"]))
    assert plan["resolved_strategy"] == "full_inherit"
    assert plan["classes"][0]["source_class_id"] == 0


def test_same_class_count_same_order_is_full_inherit():
    plan = resolve_transfer_plan(
        source=source(["fire", "smoke"], kind="previous_version"),
        target=target(["fire", "smoke"]))
    assert plan["resolved_strategy"] == "full_inherit"
    assert plan["ignored_source_class_ids"] == []
    assert plan["new_target_class_ids"] == []


def test_same_class_count_without_semantic_identity_resets_even_if_shapes_match():
    plan = resolve_transfer_plan(
        source=source(["fire", "smoke"]), target=target(["helmet", "vest"]))
    assert plan["resolved_strategy"] == "reset_class_outputs"
    assert plan["classes"][0]["status"] == "reset"
    assert plan["classes"][1]["status"] == "reset"


def test_swapped_class_ids_map_each_target_to_its_own_source_row():
    plan = resolve_transfer_plan(
        source=source(["fire", "smoke"], kind="previous_version"),
        target=target(["smoke", "fire"]))
    assert plan["resolved_strategy"] == "mapped_transfer"
    rows = {row["target_code"]: row for row in plan["classes"]}
    assert rows["smoke"]["source_class_id"] == 1
    assert rows["fire"]["source_class_id"] == 0


def test_existing_version_gains_a_class_and_keeps_inheritance():
    plan = resolve_transfer_plan(
        source=source(["person", "car"], kind="previous_version"),
        target=target(["person", "car", "helmet"]))
    assert plan["resolved_strategy"] == "mapped_transfer"
    assert plan["new_target_class_ids"] == [2]
    assert plan["classes"][2]["status"] == "newly_initialized"


def test_output_name_change_does_not_create_a_new_class():
    plan = resolve_transfer_plan(
        source=source(["person", "car"], kind="previous_version"),
        target=target(["person", "car"], output_names={"person": "人员", "car": "车辆"}))
    assert plan["resolved_strategy"] == "full_inherit"
    assert plan["classes"][0]["target_output_name"] == "人员"


@pytest.mark.parametrize("mapping,code", [
    ([{"source_class_id": 99, "target_code": "person"}], "TRANSFER_PLAN_MAPPING_INVALID"),
    ([{"source_class_id": True, "target_code": "person"}], "TRANSFER_PLAN_CLASS_ID_INVALID"),
    ([{"source_class_id": 0, "target_code": "person"},
      {"source_class_id": 0, "target_code": "fire"}], "TRANSFER_PLAN_MAPPING_DUPLICATE_SOURCE"),
    ([{"source_class_id": 0, "target_code": "person"},
      {"source_class_id": 1, "target_code": "person"}], "TRANSFER_PLAN_MAPPING_DUPLICATE_TARGET"),
    ([{"source_class_id": 0, "source_name": "car", "target_code": "person"}],
     "TRANSFER_PLAN_MAPPING_SOURCE_MISMATCH"),
    ([{"source_class_id": 0, "target_code": "unknown_label"}], "TRANSFER_PLAN_MAPPING_TARGET_UNKNOWN"),
])
def test_mapping_validation_rejects_ambiguous_or_forged_rows(mapping, code):
    with pytest.raises(TransferPlanError) as caught:
        resolve_transfer_plan(source=source(), target=target(["person", "fire"]), mappings=mapping)
    assert caught.value.code == code


@pytest.mark.parametrize("kwargs,code", [
    ({"task": "segment"}, "TRANSFER_PLAN_TASK_UNSUPPORTED"),
    ({"framework": "paddle"}, "TRANSFER_PLAN_FRAMEWORK_UNSUPPORTED"),
])
def test_unsupported_source_contracts_are_rejected(kwargs, code):
    with pytest.raises(TransferPlanError) as caught:
        resolve_transfer_plan(source=source(**kwargs), target=target(["person"]))
    assert caught.value.code == code


def test_source_identity_is_required_for_a_verified_plan():
    with pytest.raises(TransferPlanError) as caught:
        resolve_transfer_plan(source=source(sha=False), target=target(["person"]))
    assert caught.value.code == "TRANSFER_PLAN_SOURCE_IDENTITY_REQUIRED"


def test_source_without_class_names_cannot_claim_a_mapping():
    broken = source()
    broken["names"] = [{"class_id": index, "name": ""} for index in range(len(COCO_NAMES))]
    with pytest.raises(TransferPlanError) as caught:
        resolve_transfer_plan(source=broken, target=target(["person"]))
    assert caught.value.code == "TRANSFER_PLAN_SOURCE_NAMES_REQUIRED"


def test_changing_the_source_identity_changes_the_plan_digest():
    first = resolve_transfer_plan(source=source(), target=target(["person"]))
    other = source()
    other["sha256"] = _digest("different-checkpoint")
    second = resolve_transfer_plan(source=other, target=target(["person"]))
    assert first["plan_digest"] != second["plan_digest"]


@pytest.mark.parametrize("requested,mapping,code", [
    ("scratch", [{"source_class_id": 0, "target_code": "person"}],
     "TRANSFER_PLAN_STRATEGY_MAPPING_CONFLICT"),
    ("reset_class_outputs", [{"source_class_id": 0, "target_code": "person"}],
     "TRANSFER_PLAN_STRATEGY_MAPPING_CONFLICT"),
    ("scratch", [], "TRANSFER_PLAN_SCRATCH_FORBIDDEN"),
])
def test_illegal_strategy_combinations_are_rejected(requested, mapping, code):
    kind = "previous_version" if requested == "scratch" and not mapping else "mother_model"
    with pytest.raises(TransferPlanError) as caught:
        resolve_transfer_plan(
            source=source(["person"], kind=kind), target=target(["person"]),
            requested_strategy=requested, mappings=mapping)
    assert caught.value.code == code


def test_scratch_plan_carries_no_mapping_and_no_inheritance():
    plan = resolve_transfer_plan(
        source=source(["person"]), target=target(["person"]), requested_strategy="scratch")
    assert plan["resolved_strategy"] == "scratch"
    assert plan["mappings"] == []
    assert plan["classes"][0]["status"] == "newly_initialized"


def test_reset_strategy_never_reports_inherited_classes():
    plan = resolve_transfer_plan(
        source=source(["person"]), target=target(["person"]),
        requested_strategy="reset_class_outputs")
    assert plan["resolved_strategy"] == "reset_class_outputs"
    assert plan["mappings"] == []
    assert all(row["status"] == "reset" and row["source_class_id"] is None
               for row in plan["classes"])


def test_plan_digest_is_deterministic_and_verification_detects_tampering():
    plan = resolve_transfer_plan(
        source=source(), target=target(["person", "fire"]),
        identity={"project_id": "p1", "algorithm_asset_id": "a1",
                  "label_schema_digest": "schema-digest"})
    again = resolve_transfer_plan(
        source=source(), target=target(["person", "fire"]),
        identity={"project_id": "p1", "algorithm_asset_id": "a1",
                  "label_schema_digest": "schema-digest"})
    assert plan["plan_digest"] == again["plan_digest"] == plan_digest(plan)
    assert verify_plan(plan)["plan_digest"] == plan["plan_digest"]
    tampered = {**plan, "resolved_strategy": "full_inherit"}
    with pytest.raises(TransferPlanError) as caught:
        verify_plan(tampered)
    assert caught.value.code == "TRANSFER_PLAN_DIGEST_MISMATCH"
    broken_rows = {**plan, "classes": plan["classes"][:-1]}
    broken_rows["plan_digest"] = plan_digest(broken_rows)
    with pytest.raises(TransferPlanError) as caught:
        verify_plan(broken_rows)
    assert caught.value.code == "TRANSFER_PLAN_TARGET_INVALID"


def test_preview_is_ui_ready_and_never_exposes_paths():
    plan = resolve_transfer_plan(
        source=source(), target=target(["person", "fire"]), identity={"project_id": "p"})
    preview = public_preview(plan, source_label="yolo11n.pt")
    assert preview["mapped_class_count"] == 1
    assert preview["new_class_count"] == 1
    assert preview["source"]["label"] == "yolo11n.pt"
    assert preview["resolved_strategy"] == "mapped_transfer"
    assert "path" not in str(preview).lower()

def test_explicit_new_suppresses_the_automatic_match():
    """A user who marks a class as new must not get the same-name source row."""
    plan = resolve_transfer_plan(
        source=source(["person", "car"]), target=target(["person", "car"]),
        mappings=[{"mode": "new", "target_code": "person"}],
    )
    rows = {row["target_code"]: row for row in plan["classes"]}
    assert rows["person"]["status"] == "newly_initialized"
    assert rows["person"]["source_class_id"] is None
    assert rows["person"]["decision"] == "new"
    assert rows["car"]["status"] == "mapped"
    assert rows["car"]["decision"] == "automatic"
    assert plan["explicit_new_target_codes"] == ["person"]
    assert 0 in plan["ignored_source_class_ids"]
    assert plan["resolved_strategy"] == "mapped_transfer"


def test_restoring_auto_allows_the_automatic_match_again():
    plan = resolve_transfer_plan(
        source=source(["person"]), target=target(["person"]),
        mappings=[{"mode": "auto", "target_code": "person"}],
    )
    assert plan["classes"][0]["status"] == "mapped"
    assert plan["classes"][0]["decision"] == "automatic"
    assert plan["explicit_new_target_codes"] == []


def test_new_and_mapped_for_the_same_target_is_a_conflict():
    with pytest.raises(TransferPlanError) as caught:
        resolve_transfer_plan(
            source=source(["person"]), target=target(["person"]),
            mappings=[
                {"mode": "new", "target_code": "person"},
                {"mode": "mapped", "source_class_id": 0, "target_code": "person"},
            ],
        )
    assert caught.value.code == "TRANSFER_PLAN_MAPPING_DUPLICATE_TARGET"


def test_a_new_row_may_not_carry_a_fake_source_identity():
    with pytest.raises(TransferPlanError) as caught:
        resolve_transfer_plan(
            source=source(["person"]), target=target(["person"]),
            mappings=[{"mode": "new", "target_code": "person", "source_class_id": 0}],
        )
    assert caught.value.code == "TRANSFER_PLAN_MAPPING_INVALID"
    with pytest.raises(TransferPlanError) as caught:
        resolve_transfer_plan(
            source=source(["person"]), target=target(["person"]),
            mappings=[{"mode": "new", "target_code": "person", "source_name": "person"}],
        )
    assert caught.value.code == "TRANSFER_PLAN_MAPPING_INVALID"


def test_legacy_rows_without_mode_still_mean_mapped():
    plan = resolve_transfer_plan(
        source=source(["person"]), target=target(["person"]),
        mappings=[{"source_class_id": 0, "target_code": "person"}],
    )
    assert plan["classes"][0]["match_kind"] == "manual_confirmed"
    assert plan["classes"][0]["decision"] == "manual"


def test_manual_mapping_still_lets_the_other_automatic_matches_survive():
    plan = resolve_transfer_plan(
        source=source(["person", "car", "dog"]), target=target(["person", "car", "dog"]),
        mappings=[{"mode": "new", "target_code": "dog"}],
    )
    rows = {row["target_code"]: row for row in plan["classes"]}
    assert rows["person"]["decision"] == "automatic"
    assert rows["car"]["decision"] == "automatic"
    assert rows["dog"]["decision"] == "new"

def test_output_name_follows_the_single_formal_rule():
    """display_name is UI text; the model output name is output_name else code."""
    plan = resolve_transfer_plan(
        source=source(["fire"]), target={"nc": 1, "classes": [
            {"class_id": 0, "code": "fire", "display_name": "明火"},
        ]},
    )
    assert plan["classes"][0]["target_output_name"] == "fire"
    explicit = resolve_transfer_plan(
        source=source(["fire"]), target={"nc": 1, "classes": [
            {"class_id": 0, "code": "fire", "display_name": "明火", "output_name": "明火Fire"},
        ]},
    )
    assert explicit["classes"][0]["target_output_name"] == "明火Fire"

def test_a_manual_row_bound_to_another_source_is_rejected():
    with pytest.raises(TransferPlanError) as caught:
        resolve_transfer_plan(
            source=source(["person"]), target=target(["person"]),
            mappings=[{"mode": "mapped", "target_code": "person",
                       "source_class_id": 0,
                       "source_asset_id": "pt_someone_else"}],
        )
    assert caught.value.code == "TRANSFER_PLAN_MAPPING_SOURCE_MISMATCH"
    with pytest.raises(TransferPlanError) as caught:
        resolve_transfer_plan(
            source=source(["person"]), target=target(["person"]),
            mappings=[{"mode": "mapped", "target_code": "person",
                       "source_class_id": 0, "source_sha256": "0" * 64}],
        )
    assert caught.value.code == "TRANSFER_PLAN_MAPPING_SOURCE_MISMATCH"


def test_a_manual_row_records_the_source_identity_it_was_bound_to():
    plan = resolve_transfer_plan(
        source={**source(["person"]), "asset_id": "pt_current", "sha256": "a" * 64},
        target=target(["person"]),
        mappings=[{"mode": "mapped", "target_code": "person", "source_class_id": 0,
                   "source_asset_id": "pt_current"}],
    )
    row = plan["mappings"][0]
    assert row["source_identity"] == {
        "asset_id": "pt_current", "base_version_id": None, "sha256": "a" * 64}
