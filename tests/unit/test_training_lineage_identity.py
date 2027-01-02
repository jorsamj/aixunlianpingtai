from platform_core.training_tasks import _training_base_version_id


def test_inherited_training_records_reference_version_when_base_is_absent():
    # The inherited training job carries the CAS base as reference_version_id.
    assert _training_base_version_id(
        {"reference_version_id": "version-1"}, {"base_version_id": "version-1"}
    ) == "version-1"


def test_explicit_base_version_takes_precedence():
    assert _training_base_version_id(
        {"base_version_id": "base", "reference_version_id": "reference"}, {}
    ) == "base"


def test_effective_and_payload_fallbacks():
    assert _training_base_version_id({"effective_base_version_id": "effective"}, {}) == "effective"
    assert _training_base_version_id({}, {"reference_version_id": "payload-ref"}) == "payload-ref"


def test_missing_identity_is_empty_not_fabricated():
    assert _training_base_version_id({}, {}) == ""
    assert _training_base_version_id({"base_version_id": "   "}, {"reference_version_id": None}) == ""
