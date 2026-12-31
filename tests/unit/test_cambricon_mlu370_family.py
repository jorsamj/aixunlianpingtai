"""MLU370 family normalization across catalog, runtime and artifact admission."""
from __future__ import annotations

import hashlib

import pytest

from platform_core import cambricon_runtime as mm
from platform_core.cambricon_artifact import (
    MAGICMIND_OUTPUT_NAME, magicmind_publish_block, verify_magicmind_artifact,
)
from platform_core.compute_platform_catalog import (
    conversion_catalog_metadata, new_conversion_catalog_record,
    resolve_chip_capability, resolve_conversion_contract,
)


def _catalog(code="MLU370", sdk_code="mlu370", *, chip_id="cam-chip"):
    return {
        "vendors": [{"id": "cam", "name": "寒武纪", "template_id": "cambricon", "enabled": True}],
        "chips": [{"id": chip_id, "vendor_id": "cam", "name": str(code),
                   "code": str(code), "sdk_code": str(sdk_code), "enabled": True}],
    }


def _resource(chips=("mlu370",), *, profile=mm.PROFILE, mode="local"):
    probe = {"available": True, "version": mm.VERSION, "profile": profile,
             "fingerprint": "a" * 64, "mode": "native_python"}
    if mode == "container":
        probe.update(mode="container", profile_id="mlu370-fixed",
                     image_digest="sha256:" + "b" * 64,
                     execution_identity_digest="a" * 64,
                     runner_protocol="magicmind-runner-v2")
    return {
        "id": "magicmind", "kind": "cambricon", "mode": "local", "status": "ready",
        "targets": ["cambricon"], "version": mm.VERSION,
        "supported_chips": list(chips), "supported_precisions": ["fp16"],
        "chip_capabilities": {chip: {"precisions": ["fp16"]} for chip in chips},
        "cambricon_probe": probe,
    }


@pytest.mark.parametrize("alias", [
    "mlu370", "MLU370", "mlu370-s4", "MLU370_S4", "mlu370-s8",
    "mlu370-x4", "MLU370-X8", " mlu370_x8 ",
])
def test_mlu370_family_aliases_normalize_to_canonical_target_and_arch(alias):
    assert mm.normalize_mlu370_chip(alias) == mm.TARGET_CHIP == "mlu370"
    assert mm.require_mlu370_chip(alias) == "mlu370"
    params = mm.validate_parameters({"chip": alias, "sdk_chip_code": alias})
    assert params["chip"] == params["sdk_chip_code"] == "mlu370"
    assert params["mlu_arch"] == "mtp_372"
    assert params["profile_id"] == mm.PROFILE
    assert params["precision"] == "fp16"


@pytest.mark.parametrize("other", [
    "", None, "mlu270", "mlu290", "mlu590", "mlu370-unknown", "bm1688", "BM1688", "rk3588",
])
def test_unknown_or_other_chip_families_are_rejected(other):
    assert mm.normalize_mlu370_chip(other) == ""
    with pytest.raises(ValueError, match="MLU370"):
        mm.require_mlu370_chip(other)
    with pytest.raises(ValueError, match="MLU370"):
        mm.validate_parameters({"chip": other})
    with pytest.raises(ValueError, match="MLU370"):
        mm.validate_parameters({"chip": "mlu370", "sdk_chip_code": other})


@pytest.mark.parametrize("alias", ["mlu370", "mlu370-s4", "mlu370-s8", "mlu370-x4", "mlu370-x8"])
def test_all_series_aliases_share_one_preview_contract(alias):
    catalog = _catalog("MLU370-" + alias.split("-")[-1].upper() if "-" in alias else "MLU370",
                       alias, chip_id="chip-alias")
    preview = resolve_conversion_contract(
        catalog, vendor_id="cam", chip_id="chip-alias",
        resource=_resource(("mlu370-s4",)), version={}, params={},
    )
    assert preview["ready"] is True, preview
    params = preview["params"]
    assert params["chip"] == params["sdk_chip_code"] == "mlu370"
    assert params["mlu_arch"] == "mtp_372"
    assert params["local_chip_id"] == "chip-alias"
    assert params["profile_id"] == mm.PROFILE
    assert params["constraint_id"] == mm.PROFILE


def test_legacy_s4_dictionary_and_old_profile_resource_stay_compatible():
    catalog = _catalog("MLU370-S4", "mtp_372", chip_id="s4")
    resource = _resource(("mlu370-s4",))
    assert mm.has_compatible_evidence(resource) is True
    capability = resolve_chip_capability(
        catalog, vendor_id="cam", chip_id="s4", resource=resource,
    )
    assert capability["ready"] is True and capability["allowed_precisions"] == ["fp16"]
    preview = resolve_conversion_contract(
        catalog, vendor_id="cam", chip_id="s4", resource=resource, version={},
        params={"local_vendor_id": "cam", "local_chip_id": "s4"},
    )
    assert preview["ready"] is True
    assert preview["params"]["chip"] == preview["params"]["sdk_chip_code"] == "mlu370"
    assert preview["params"]["mlu_arch"] == "mtp_372"
    assert preview["params"]["local_chip_id"] == "s4"
    assert preview["params"]["profile_id"] == mm.PROFILE
    assert preview["params"]["compile_contract"] == mm.COMPILE_CONTRACT
    # A new-series resource also satisfies the same family evidence.
    assert mm.has_compatible_evidence(_resource(("mlu370",))) is True
    # Old FP32 compile-profile evidence must be re-detected for the HALF contract.
    stale = _resource(("mlu370-s4",), profile="magicmind-mlu370-s4-fp16-v1")
    assert mm.has_compatible_evidence(stale) is False
    stale_capability = resolve_chip_capability(
        catalog, vendor_id="cam", chip_id="s4", resource=stale,
    )
    assert stale_capability["ready"] is False and stale_capability["status"] == "pending_detection"
    # Old/cross-family evidence is not accepted as MLU370 evidence.
    assert mm.has_compatible_evidence(_resource(("mlu590",))) is False
    assert mm.has_compatible_evidence(_resource(("mlu370", "mlu590"))) is False
    assert mm.has_compatible_evidence(_resource(("mlu370",), profile="wrong-profile")) is False


def test_catalog_suggestion_and_old_dictionary_projection_expose_one_family_entry():
    suggestions = conversion_catalog_metadata({"vendors": [], "chips": []}, resources=[])["chip_suggestions"]
    cambricon = [row for row in suggestions if row["template_id"] == "cambricon"]
    assert cambricon == [{
        "template_id": "cambricon", "name": "MLU370", "sdk_code": "mlu370",
        "constraint_id": mm.PROFILE,
    }]
    assert mm.PROFILE != "magicmind-mlu370-s4-fp16-v1"
    catalog = {
        "vendors": [{"id": "cam", "name": "寒武纪", "template_id": "cambricon", "enabled": True}],
        "chips": [],
    }
    for name in ("MLU370", "MLU370-S4", "MLU370-X8"):
        record = new_conversion_catalog_record(catalog, "chips", {"name": name, "vendor_id": "cam"})
        assert record["code"] == "mlu370" and record["sdk_code"] == "mlu370"
        assert record["constraint_id"] == mm.PROFILE
    # Old persisted S4 row projects with the canonical target's capability facts.
    old = _catalog("MLU370-S4", "mtp_372", chip_id="s4")
    metadata = conversion_catalog_metadata(old, resources=[_resource(("mlu370-s4",))])
    assert metadata["chip_capabilities"]["s4"]["sdk_ready"] is True
    assert metadata["chip_capabilities"]["s4"]["status"] == "convertible"


@pytest.mark.parametrize("code,sdk_code", [
    ("MLU590", "mlu590"), ("MLU270", "mtp_372"), ("MLU370-S4", "mlu590"),
    ("MLU370-S4", "mtp_372-x"), ("OTHER", "mlu370"),
])
def test_other_or_conflicting_chip_dictionary_rows_are_not_adapted(code, sdk_code):
    catalog = _catalog(code, sdk_code)
    capability = resolve_chip_capability(
        catalog, vendor_id="cam", chip_id="cam-chip", resource=_resource(("mlu370",)),
    )
    assert capability["ready"] is False and capability["status"] == "not_adapted"


def test_probe_resource_uses_series_identity_without_claiming_board_verification(monkeypatch):
    monkeypatch.setattr(mm, "probe_toolchain", lambda: {
        "available": True, "version": mm.VERSION, "profile": mm.PROFILE,
        "fingerprint": "a" * 64, "mode": "native_python",
    })
    resource = mm.probe_local_resource(
        {"id": "mm", "kind": "cambricon", "mode": "local"}, lambda: "2026-12-31T00:00:00Z",
    )
    assert resource["supported_chips"] == ["mlu370"]
    assert resource["chip_capabilities"] == {"mlu370": {"precisions": ["fp16"]}}
    assert "MLU370 系列" in resource["message"]
    assert "MLU370-S4" not in resource["message"]
    assert resource.get("hardware_verified") is not True


@pytest.mark.parametrize("chip", ["mlu370", "mlu370-s4", "mlu370-s8", "mlu370-x4", "mlu370-x8"])
def test_artifact_contract_accepts_new_and_legacy_mlu370_family_identities(chip):
    payload = b"magicmind-family-payload"
    evidence = {
        "deserialized": True, "version": "1.14.2",
        "artifact_sha256": hashlib.sha256(payload).hexdigest(),
        "artifact_size_bytes": len(payload), "artifact_file_name": MAGICMIND_OUTPUT_NAME,
    }
    artifact = {
        "target": "cambricon", "chip_code": chip,
        "file_name": MAGICMIND_OUTPUT_NAME, "sha256": hashlib.sha256(payload).hexdigest(),
        "size_bytes": len(payload),
        "metadata": {"execution_evidence": {"magicmind": evidence}},
        "params": {"chip": chip},
    }
    assert verify_magicmind_artifact(artifact, job={"params": {"chip": chip}})["valid"] is True
    assert magicmind_publish_block(artifact, job={"params": {"chip": chip}}) is None


@pytest.mark.parametrize("artifact_chip,job_chip", [
    ("mlu370", "mlu370-s4"), ("mlu370-s4", "mlu370"),
])
def test_artifact_contract_allows_old_profile_and_new_task_mixed_chip_identity(artifact_chip, job_chip):
    payload = b"mixed-family-payload"
    evidence = {
        "deserialized": True, "version": "1.14.2",
        "artifact_sha256": hashlib.sha256(payload).hexdigest(),
        "artifact_size_bytes": len(payload), "artifact_file_name": MAGICMIND_OUTPUT_NAME,
    }
    artifact = {
        "target": "cambricon", "chip_code": artifact_chip,
        "file_name": MAGICMIND_OUTPUT_NAME, "sha256": hashlib.sha256(payload).hexdigest(),
        "size_bytes": len(payload),
        "metadata": {"execution_evidence": {"magicmind": evidence}},
    }
    verdict = verify_magicmind_artifact(artifact, job={"params": {"chip": job_chip}})
    assert verdict["valid"] is True and verdict["chip"] == "mlu370"


@pytest.mark.parametrize("bad_chip", ["mlu590", "mlu270", "bm1688", "mlu370-unknown"])
def test_artifact_contract_rejects_other_or_unknown_chip_series(bad_chip):
    payload = b"invalid-family-payload"
    evidence = {
        "deserialized": True, "version": "1.14.2",
        "artifact_sha256": hashlib.sha256(payload).hexdigest(),
        "artifact_size_bytes": len(payload), "artifact_file_name": MAGICMIND_OUTPUT_NAME,
    }
    artifact = {
        "target": "cambricon", "chip_code": bad_chip,
        "file_name": MAGICMIND_OUTPUT_NAME, "sha256": hashlib.sha256(payload).hexdigest(),
        "size_bytes": len(payload),
        "metadata": {"execution_evidence": {"magicmind": evidence}},
    }
    assert verify_magicmind_artifact(artifact)["valid"] is False
    assert magicmind_publish_block(artifact) is not None


def _artifact_with_interface(evidence_overrides):
    payload = b"interface-contract-payload"
    evidence = {
        "deserialized": True, "version": "1.14.2",
        "artifact_sha256": hashlib.sha256(payload).hexdigest(),
        "artifact_size_bytes": len(payload), "artifact_file_name": MAGICMIND_OUTPUT_NAME,
        **evidence_overrides,
    }
    return {
        "target": "cambricon", "chip_code": "mlu370",
        "file_name": MAGICMIND_OUTPUT_NAME, "sha256": hashlib.sha256(payload).hexdigest(),
        "size_bytes": len(payload),
        "metadata": {"execution_evidence": {"magicmind": evidence}},
    }


def test_artifact_contract_separates_half_io_and_historical_fp32_models():
    half = _artifact_with_interface({
        "interface_contract": mm.HALF_INTERFACE_CONTRACT,
        "input_dtypes": ["float16"], "output_dtypes": ["float16"],
    })
    verdict = verify_magicmind_artifact(half)
    assert verdict["valid"] is True
    assert verdict["interface_contract"] == mm.HALF_INTERFACE_CONTRACT
    assert verdict["input_dtypes"] == verdict["output_dtypes"] == ["float16"]
    assert magicmind_publish_block(half) is None
    # Historical evidence without dtype fields remains valid under the old FP32 contract.
    legacy_absent = _artifact_with_interface({})
    verdict = verify_magicmind_artifact(legacy_absent)
    assert verdict["valid"] is True
    assert verdict["interface_contract"] == mm.LEGACY_FP32_INTERFACE_CONTRACT
    legacy_fp32 = _artifact_with_interface({
        "interface_contract": mm.LEGACY_FP32_INTERFACE_CONTRACT,
        "input_dtypes": ["float32"], "output_dtypes": ["float32"],
    })
    assert verify_magicmind_artifact(legacy_fp32)["valid"] is True
    for invalid in (
        {"interface_contract": mm.HALF_INTERFACE_CONTRACT},  # missing HALF dtype evidence
        {"interface_contract": mm.HALF_INTERFACE_CONTRACT,
         "input_dtypes": ["float32"], "output_dtypes": ["float16"]},
        {"interface_contract": mm.HALF_INTERFACE_CONTRACT,
         "input_dtypes": ["float16"], "output_dtypes": ["float32"]},
        {"interface_contract": mm.LEGACY_FP32_INTERFACE_CONTRACT,
         "input_dtypes": ["float16"], "output_dtypes": ["float16"]},
        {"input_dtypes": ["float16"], "output_dtypes": ["float32"]},
        {"input_dtypes": ["bfloat16"], "output_dtypes": ["bfloat16"]},
        {"interface_contract": "unknown-contract",
         "input_dtypes": ["float16"], "output_dtypes": ["float16"]},
    ):
        verdict = verify_magicmind_artifact(_artifact_with_interface(invalid))
        assert verdict["valid"] is False, invalid
        assert magicmind_publish_block(_artifact_with_interface(invalid)) is not None
