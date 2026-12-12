"""Real-tensor contracts for the YOLO detection weight-initialization adapter.

Every test builds genuine Ultralytics ``DetectionModel`` instances (CPU) and
compares actual tensors. No mock model, no fabricated state dict.
"""
from __future__ import annotations

import hashlib

import pytest

torch = pytest.importorskip("torch")
pytest.importorskip("ultralytics")

from ultralytics.nn.tasks import DetectionModel  # noqa: E402

from platform_core.training_transfer_plan import (  # noqa: E402
    TransferPlanError,
    resolve_transfer_plan,
)
from platform_core.ultralytics_transfer import (  # noqa: E402
    ROW_BIAS_ONLY,
    ROW_FULL,
    ROW_NEW_INITIALIZED,
    ROW_NOT_COMPATIBLE,
    TransferInitializationError,
    class_branches,
    initialize_target_model,
)

YAML = "yolo11n.yaml"
SOURCE_CODES = ["person", "car", "truck"] + [f"c{index}" for index in range(3, 80)]


def _build(nc: int, seed: int | None = None) -> DetectionModel:
    torch.manual_seed(0)
    model = DetectionModel(YAML, nc=nc, ch=3, verbose=False)
    if seed is not None:
        # Make every class-output row distinguishable so a wrong row is visible.
        torch.manual_seed(seed)
        for branch in class_branches(model, nc=nc).values():
            state = model.state_dict()
            state[branch["weight"]].normal_(mean=0.0, std=0.05)
            state[branch["bias"]].normal_(mean=0.0, std=0.05)
    return model


def _source(nc: int = 80, *, seed: int = 7) -> DetectionModel:
    return _build(nc, seed=seed)


def _source_descriptor(nc: int, names: list[str]) -> dict:
    return {
        "kind": "mother_model",
        "asset_id": "pt_source",
        "sha256": hashlib.sha256("source".encode()).hexdigest(),
        "size_bytes": 1,
        "framework": "ultralytics",
        "task": "detect",
        "architecture": "DetectionModel",
        "nc": nc,
        "names": [{"class_id": index, "name": name} for index, name in enumerate(names)],
    }


def _target_descriptor(codes: list[str]) -> dict:
    return {"nc": len(codes), "classes": [
        {"class_id": index, "code": code, "output_name": code}
        for index, code in enumerate(codes)
    ]}


def _plan(source_nc: int, source_names: list[str], target_codes: list[str], **kwargs):
    return resolve_transfer_plan(
        source=_source_descriptor(source_nc, source_names),
        target=_target_descriptor(target_codes),
        **kwargs,
    )


def _init_snapshot(model) -> dict:
    branches = class_branches(model, nc=int(model.model[-1].nc))
    state = model.state_dict()
    snapshot = {}
    for branch in branches.values():
        snapshot[branch["weight"]] = state[branch["weight"]].detach().clone()
        snapshot[branch["bias"]] = state[branch["bias"]].detach().clone()
    return snapshot


def _branch_keys() -> list[str]:
    probe = _build(2)
    return sorted(class_branches(probe, nc=2))


def test_full_inherit_copies_class_rows_and_generic_parameters():
    source = _source(3)
    plan = _plan(3, SOURCE_CODES[:3], SOURCE_CODES[:3])
    assert plan["resolved_strategy"] == "full_inherit"
    target = _build(3)
    init = _init_snapshot(target)
    before = {key: value.clone() for key, value in source.state_dict().items()}
    receipt = initialize_target_model(target, source=source, plan=plan)
    assert receipt["status"] == "verified"
    assert receipt["actual_strategy"] == "full_inherit"
    assert receipt["verification"]["mapped_rows_verified"] is True
    assert receipt["verification"]["new_rows_untouched"] is True
    state, source_state = target.state_dict(), source.state_dict()
    for branch in class_branches(target, nc=3).values():
        assert torch.equal(state[branch["weight"]], source_state[branch["weight"]])
        assert torch.equal(state[branch["bias"]], source_state[branch["bias"]])
    assert receipt["generic_transfer"]["copied_tensor_count"] > 50
    # The source checkpoint object is never modified in place.
    assert all(torch.equal(value, source_state[key]) for key, value in before.items())
    # And the initialization snapshot we captured is not what the rows now hold.
    assert not torch.equal(state[_branch_keys()[0].split(":", 1)[0]] if False else
                           state[class_branches(target, nc=3)["model.23:cv3:0"]["weight"]],
                           init[class_branches(target, nc=3)["model.23:cv3:0"]["weight"]])


def test_swapped_class_order_moves_each_row_to_its_own_target():
    source = _source(2)
    plan = _plan(2, ["fire", "smoke"], ["smoke", "fire"])
    assert plan["resolved_strategy"] == "mapped_transfer"
    target = _build(2)
    receipt = initialize_target_model(target, source=source, plan=plan)
    rows = {row["target_code"]: row for row in receipt["class_results"]}
    assert rows["smoke"]["source_class_id"] == 1 and rows["fire"]["source_class_id"] == 0
    state, source_state = target.state_dict(), source.state_dict()
    for branch in class_branches(target, nc=2).values():
        assert torch.equal(state[branch["weight"]][0], source_state[branch["weight"]][1])
        assert torch.equal(state[branch["weight"]][1], source_state[branch["weight"]][0])
        assert torch.equal(state[branch["bias"]][0], source_state[branch["bias"]][1])
        assert torch.equal(state[branch["bias"]][1], source_state[branch["bias"]][0])
    assert rows["smoke"]["result"] == ROW_FULL


def test_eighty_classes_to_single_known_class_transfers_only_the_compatible_part():
    source = _source(80)
    plan = _plan(80, SOURCE_CODES, ["person"])
    assert plan["resolved_strategy"] == "mapped_transfer"
    target = _build(1)
    init = _init_snapshot(target)
    receipt = initialize_target_model(target, source=source, plan=plan)
    row = receipt["class_results"][0]
    # The classification convolution width follows nc, so a full row cannot be
    # promised here; the bias row is still strictly verified.
    assert row["result"] in {ROW_BIAS_ONLY, ROW_FULL}
    state, source_state = target.state_dict(), source.state_dict()
    branches = class_branches(target, nc=1)
    source_branches = class_branches(source, nc=80)
    for branch_key in branches:
        target_branch, source_branch = branches[branch_key], source_branches[branch_key]
        assert torch.equal(state[target_branch["bias"]][0],
                           source_state[source_branch["bias"]][0])
        if row["result"] == ROW_BIAS_ONLY:
            assert torch.equal(state[target_branch["weight"]][0],
                               init[target_branch["weight"]][0])
    assert receipt["verification"]["mapped_rows_verified"] is True


def test_no_matching_target_class_keeps_every_classification_output_initialized():
    source = _source(80)
    plan = _plan(80, SOURCE_CODES, ["fire", "smoke"])
    assert plan["resolved_strategy"] == "reset_class_outputs"
    target = _build(2)
    init = _init_snapshot(target)
    receipt = initialize_target_model(target, source=source, plan=plan)
    assert all(row["status"] == "reset" for row in receipt["class_results"])
    assert all(row["result"] == ROW_NEW_INITIALIZED for row in receipt["class_results"])
    state = target.state_dict()
    for branch in class_branches(target, nc=2).values():
        assert torch.equal(state[branch["weight"]], init[branch["weight"]])
        assert torch.equal(state[branch["bias"]], init[branch["bias"]])
    # Generic transfer still happens for reset_class_outputs.
    assert receipt["generic_transfer"]["copied_tensor_count"] > 50


def test_partial_match_inherits_mapped_rows_and_keeps_new_rows_initialized():
    source = _source(80)
    plan = _plan(80, SOURCE_CODES, ["person", "fire", "smoke"])
    assert plan["resolved_strategy"] == "mapped_transfer"
    assert plan["new_target_class_ids"] == [1, 2]
    target = _build(3)
    init = _init_snapshot(target)
    receipt = initialize_target_model(target, source=source, plan=plan)
    rows = {row["target_code"]: row for row in receipt["class_results"]}
    assert rows["person"]["status"] == "mapped"
    assert rows["fire"]["result"] == ROW_NEW_INITIALIZED
    assert rows["smoke"]["result"] == ROW_NEW_INITIALIZED
    state = target.state_dict()
    for branch in class_branches(target, nc=3).values():
        for class_id in (1, 2):
            assert torch.equal(state[branch["weight"]][class_id],
                               init[branch["weight"]][class_id])
            assert torch.equal(state[branch["bias"]][class_id],
                               init[branch["bias"]][class_id])


def test_same_class_count_with_different_semantics_never_copies_class_outputs():
    """The exact regression this owner exists for: shapes match, meaning does not."""
    source = _source(2)
    plan = _plan(2, ["fire", "smoke"], ["helmet", "vest"])
    assert plan["resolved_strategy"] == "reset_class_outputs"
    target = _build(2)
    init = _init_snapshot(target)
    receipt = initialize_target_model(target, source=source, plan=plan)
    state, source_state = target.state_dict(), source.state_dict()
    for branch in class_branches(target, nc=2).values():
        assert torch.equal(state[branch["weight"]], init[branch["weight"]])
        assert torch.equal(state[branch["bias"]], init[branch["bias"]])
        assert not torch.equal(state[branch["weight"]], source_state[branch["weight"]])
    assert all(row["result"] == ROW_NEW_INITIALIZED for row in receipt["class_results"])


def test_incompatible_classification_width_is_reported_not_faked():
    source = _source(80)
    plan = _plan(80, SOURCE_CODES, ["person", "fire"])
    target = _build(2)
    receipt = initialize_target_model(target, source=source, plan=plan)
    person = next(row for row in receipt["class_results"] if row["target_code"] == "person")
    for branch in person["branches"]:
        if branch["weight_copied"]:
            assert person["result"] == ROW_FULL
        elif branch["bias_copied"]:
            assert person["result"] in {ROW_BIAS_ONLY, ROW_FULL}
            assert branch["reason"] in {"weight_header_incompatible", ""}
        else:
            assert person["result"] == ROW_NOT_COMPATIBLE
    assert person["result"] != ROW_FULL or all(
        branch["weight_copied"] for branch in person["branches"])


def test_scratch_plan_loads_no_source_tensor():
    source = _source(2)
    plan = resolve_transfer_plan(
        source=_source_descriptor(2, ["fire", "smoke"]),
        target=_target_descriptor(["fire", "smoke"]),
        requested_strategy="scratch",
    )
    target = _build(2)
    init = _init_snapshot(target)
    receipt = initialize_target_model(target, source=source, plan=plan)
    assert receipt["actual_strategy"] == "scratch"
    assert receipt["generic_transfer"]["copied_tensor_count"] == 0
    state, source_state = target.state_dict(), source.state_dict()
    assert not torch.equal(state[class_branches(target, nc=2)["model.23:cv3:0"]["weight"]],
                           source_state[class_branches(source, nc=2)["model.23:cv3:0"]["weight"]])
    for branch in class_branches(target, nc=2).values():
        assert torch.equal(state[branch["weight"]], init[branch["weight"]])


def test_plan_digest_mismatch_is_refused_before_any_copy():
    source = _source(2)
    plan = _plan(2, ["fire", "smoke"], ["fire", "smoke"])
    tampered = {**plan, "resolved_strategy": "reset_class_outputs"}
    target = _build(2)
    init = _init_snapshot(target)
    with pytest.raises(TransferPlanError) as caught:
        initialize_target_model(target, source=source, plan=tampered)
    assert caught.value.code == "TRANSFER_PLAN_DIGEST_MISMATCH"
    state = target.state_dict()
    for branch in class_branches(target, nc=2).values():
        assert torch.equal(state[branch["weight"]], init[branch["weight"]])


def test_unknown_detection_head_is_refused_instead_of_guessed():
    class NotADetect(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.cv3 = torch.nn.ModuleList([torch.nn.Conv2d(4, 2, 1)])
    with pytest.raises(TransferInitializationError) as caught:
        class_branches(NotADetect(), nc=2)
    assert caught.value.code == "TRANSFER_HEAD_UNSUPPORTED"

def test_explicit_new_keeps_the_real_classification_output_initialized():
    """A class the user marked as new must not receive the same-name source row."""
    source = _source(2)
    plan = _plan(2, ["person", "car"], ["person", "car"],
                 mappings=[{"mode": "new", "target_code": "person"}])
    assert plan["resolved_strategy"] == "mapped_transfer"
    rows = {row["target_code"]: row for row in plan["classes"]}
    assert rows["person"]["decision"] == "new"
    assert rows["car"]["decision"] == "automatic"
    target = _build(2)
    init = _init_snapshot(target)
    receipt = initialize_target_model(target, source=source, plan=plan)
    state, source_state = target.state_dict(), source.state_dict()
    branches = class_branches(target, nc=2)
    source_branches = class_branches(source, nc=2)
    for branch_key in branches:
        target_branch, source_branch = branches[branch_key], source_branches[branch_key]
        # person stays exactly at its fresh initialization ...
        assert torch.equal(state[target_branch["weight"]][0],
                           init[target_branch["weight"]][0])
        assert torch.equal(state[target_branch["bias"]][0],
                           init[target_branch["bias"]][0])
        # ... while car inherits the source row for car (#1), proving the
        # automatic matches are untouched by another target's "new" decision.
        assert torch.equal(state[target_branch["weight"]][1],
                           source_state[source_branch["weight"]][1])
        assert not torch.equal(state[target_branch["weight"]][0],
                               source_state[source_branch["weight"]][0])
    assert receipt["verification"]["new_rows_untouched"] is True
    assert receipt["verification"]["mapped_rows_verified"] is True
    person = next(row for row in receipt["class_results"] if row["target_code"] == "person")
    car = next(row for row in receipt["class_results"] if row["target_code"] == "car")
    assert person["result"] == ROW_NEW_INITIALIZED
    assert car["result"] == ROW_FULL
