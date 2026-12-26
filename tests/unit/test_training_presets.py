"""FP-05: the server is the single owner of quick/full/complex presets."""

from platform_core.training_presets import (
    TRAINING_PRESETS_REVISION,
    training_presets_payload,
)


def test_server_presets_are_the_agreed_training_policy():
    payload = training_presets_payload()
    assert payload["schema_version"] == 1
    assert payload["revision"] == TRAINING_PRESETS_REVISION == "2026-12-06.1"
    modes = payload["modes"]
    assert modes["full"]["first"] == {"epochs": 250, "imgsz": 800, "workers": 12}
    assert modes["full"]["iteration"] == {"epochs": 250, "imgsz": 800, "workers": 12}
    assert modes["quick"]["first"] == {"epochs": 30, "imgsz": 640}
    assert modes["quick"]["iteration"] == {"epochs": 20, "imgsz": 640}
    assert modes["complex"]["first"] == {"epochs": 250, "imgsz": 800}
    assert modes["complex"]["iteration"] == {"epochs": 150, "imgsz": 800}
    # Resource strategy stays with the scheduler; a preset never pins batch/cache.
    for mode in modes.values():
        for variant in mode.values():
            assert "batch" not in variant
            assert "cache" not in variant


def test_preset_payload_is_isolated_from_the_canonical_policy():
    payload = training_presets_payload()
    payload["modes"]["full"]["first"]["epochs"] = 1
    assert training_presets_payload()["modes"]["full"]["first"]["epochs"] == 250
