import json

import pytest

import platform_core.annotation_runtime as annotation_runtime


def test_headless_optional_account_probe_does_not_block_freezing_legacy_reference(monkeypatch):
    class UnavailableStore:
        def get(self, _reference):
            raise annotation_runtime.SecretStoreUnavailable('isolated unavailable keyring')
    monkeypatch.setattr(annotation_runtime, 'KeyringSecretStore', UnavailableStore)
    frozen, revision = annotation_runtime.freeze_model_config(_model())
    assert frozen['secret_ref'] == _model()['secret_ref']
    assert frozen['inference_execution_policy']['concurrency'] == 1
    assert 'inference_account_identity' not in frozen
    assert revision


def _write_project(tmp_path):
    project_dir = tmp_path / "projects" / "p1"
    project_dir.mkdir(parents=True)
    (project_dir / "meta.json").write_text(
        json.dumps({
            "id": "p1",
            "labels": [{"code": "fire", "status": "active", "display_name_zh": "火焰"}],
            "label_meta": [],
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    (tmp_path / "prompt_library.json").write_text("[]", encoding="utf-8")
    return project_dir


def test_changed_credential_cannot_reuse_frozen_account_capacity(tmp_path, monkeypatch):
    _write_project(tmp_path)
    monkeypatch.setenv('INFERENCE_TEST_CREDENTIAL', 'isolated-credential-one')
    model = {**_model(), 'secret_ref': 'env:INFERENCE_TEST_CREDENTIAL'}
    frozen = annotation_runtime.prepare_request(
        tmp_path, 'p1', {'image_ids': ['one'], 'labels': ['fire'], 'model_config_id': 'model-1'},
        runtime=False, model_configs=[model])
    assert 'isolated-credential-one' not in json.dumps(frozen)
    monkeypatch.setenv('INFERENCE_TEST_CREDENTIAL', 'isolated-credential-two')
    monkeypatch.setattr(annotation_runtime, 'provider_factory', lambda _cfg: pytest.fail('changed account must not dispatch'))
    with pytest.raises(ValueError, match='AI_MODEL_CREDENTIAL_CHANGED'):
        annotation_runtime.prepare_request(tmp_path, 'p1', frozen, runtime=True)


def _model(model_name="vision-v1", detect_url="http://vision-v1.local/v1"):
    return {
        "id": "model-1",
        "name": "视觉模型一",
        "model_name": model_name,
        "provider_type": "local_openai",
        "provider_adapter": "local_openai",
        "detect_url": detect_url,
        "secret_ref": "xjalgo:model-config:model-1",
        "headers_json": {
            "X-Trace": "keep",
            "Authorization": "Bearer must-not-freeze",
            "X-Api-Key": "must-not-freeze",
        },
        "updated_at": "2026-09-28T06:20:00Z",
    }


def test_submit_freezes_safe_model_snapshot_and_revision(tmp_path):
    _write_project(tmp_path)
    frozen = annotation_runtime.prepare_request(
        tmp_path,
        "p1",
        {
            "image_ids": ["image-1"],
            "labels": ["fire"],
            "model_config_id": "model-1",
            "threshold": 0.45,
        },
        runtime=False,
        model_configs=[_model()],
    )

    assert frozen["schema_version"] == 2
    assert frozen["model_config_id"] == "model-1"
    assert frozen["model_config_name"] == "视觉模型一"
    assert frozen["model_provider"] == "local_openai"
    assert len(frozen["model_config_revision"]) == 64
    assert frozen["model_config_snapshot"]["model_name"] == "vision-v1"
    assert frozen["model_config_snapshot"]["detect_url"] == "http://vision-v1.local/v1"
    assert frozen["model_config_snapshot"]["secret_ref"] == "xjalgo:model-config:model-1"
    assert frozen["model_config_snapshot"]["headers_json"] == {"X-Trace": "keep"}
    assert "api_key" not in frozen["model_config_snapshot"]
    assert "_api_key" not in frozen["model_config_snapshot"]


def test_disabled_model_is_not_selected_for_new_task_but_does_not_change_existing_snapshot(tmp_path):
    _write_project(tmp_path)
    disabled = {**_model(), "enabled": False, "default_for_annotation": True}
    available = {**_model("vision-v2"), "id": "model-2", "enabled": True}
    with pytest.raises(ValueError, match="AI_MODEL_DISABLED"):
        annotation_runtime.prepare_request(tmp_path, "p1", {"image_ids": ["one"], "labels": ["fire"], "model_config_id": "model-1"}, runtime=False, model_configs=[disabled, available])
    selected = annotation_runtime.prepare_request(tmp_path, "p1", {"image_ids": ["one"], "labels": ["fire"]}, runtime=False, model_configs=[disabled, available])
    assert selected["model_config_id"] == "model-2"


def test_runtime_uses_frozen_model_snapshot_even_after_live_config_changes(tmp_path, monkeypatch):
    _write_project(tmp_path)
    frozen = annotation_runtime.prepare_request(
        tmp_path,
        "p1",
        {
            "image_ids": ["image-1"],
            "labels": ["fire"],
            "model_config_id": "model-1",
        },
        runtime=False,
        model_configs=[_model()],
    )

    # Simulate editing the saved model after the task was already queued.
    (tmp_path / "model_configs.json").write_text(
        json.dumps([_model("vision-v2", "http://vision-v2.local/v1")], ensure_ascii=False),
        encoding="utf-8",
    )
    captured = {}

    class FakeSecrets:
        def get(self, reference):
            assert reference == "xjalgo:model-config:model-1"
            return "frozen-secret-reference-value"

    def fake_provider(config):
        captured.update(config)
        return object()

    monkeypatch.setattr(annotation_runtime, "KeyringSecretStore", FakeSecrets)
    monkeypatch.setattr(annotation_runtime, "provider_factory", fake_provider)

    runtime = annotation_runtime.prepare_request(
        tmp_path,
        "p1",
        frozen,
        runtime=True,
    )

    assert captured["model_name"] == "vision-v1"
    assert captured["detect_url"] == "http://vision-v1.local/v1"
    assert captured["_api_key"] == "frozen-secret-reference-value"
    assert captured["headers_json"] == {"X-Trace": "keep"}
    assert runtime["_provider_config"]["model_name"] == "vision-v1"
    assert runtime["_provider_config"]["detect_url"] == "http://vision-v1.local/v1"
    assert "secret_ref" not in runtime["_provider_config"]
    assert "_api_key" not in runtime["_provider_config"]


def test_runtime_fails_closed_if_frozen_model_snapshot_is_tampered(tmp_path):
    _write_project(tmp_path)
    frozen = annotation_runtime.prepare_request(
        tmp_path,
        "p1",
        {
            "image_ids": ["image-1"],
            "labels": ["fire"],
            "model_config_id": "model-1",
        },
        runtime=False,
        model_configs=[_model()],
    )
    frozen["model_config_snapshot"]["model_name"] = "tampered-model"

    with pytest.raises(ValueError, match="AI_MODEL_CONFIG_SNAPSHOT_MISMATCH"):
        annotation_runtime.prepare_request(tmp_path, "p1", frozen, runtime=True)


def test_raw_provider_identifier_is_not_an_execution_owner(tmp_path):
    _write_project(tmp_path)

    with pytest.raises(ValueError, match="AI_MODEL_CONFIG_NOT_FOUND"):
        annotation_runtime.prepare_request(
            tmp_path,
            "p1",
            {
                "image_ids": ["image-1"],
                "labels": ["fire"],
                "provider_id": "temporary-http-provider",
            },
            runtime=False,
            model_configs=[_model()],
        )


def test_reference_images_never_choose_labels_for_user(tmp_path, monkeypatch):
    _write_project(tmp_path)

    class ForbiddenAnnotations:
        def __init__(self, _project_dir):
            pytest.fail("reference images must not be read to choose AI labels")

    monkeypatch.setattr(
        "platform_core.annotation_repository.AnnotationRepository",
        ForbiddenAnnotations,
    )

    with pytest.raises(ValueError, match="AI_LABELS_REQUIRED"):
        annotation_runtime.prepare_request(
            tmp_path,
            "p1",
            {
                "image_ids": ["image-1"],
                "reference_image_ids": ["reference-1"],
                "model_config_id": "model-1",
            },
            runtime=False,
            model_configs=[_model()],
        )


def test_reference_images_are_preserved_without_expanding_explicit_labels(tmp_path, monkeypatch):
    _write_project(tmp_path)
    reference_ids = [f"reference-{index:04d}" for index in range(1_001)]

    class ForbiddenAnnotations:
        def __init__(self, _project_dir):
            pytest.fail("reference images must not be read to expand explicit AI labels")

    monkeypatch.setattr(
        "platform_core.annotation_repository.AnnotationRepository",
        ForbiddenAnnotations,
    )

    frozen = annotation_runtime.prepare_request(
        tmp_path,
        "p1",
        {
            "image_ids": ["image-1"],
            "reference_image_ids": reference_ids,
            "labels": ["fire"],
            "model_config_id": "model-1",
        },
        runtime=False,
        model_configs=[_model()],
    )

    assert frozen["reference_image_ids"] == reference_ids
    assert frozen["labels"] == ["fire"]


def test_task_prompt_override_is_validated_and_frozen_for_recovery(tmp_path, monkeypatch):
    _write_project(tmp_path)
    template = {
        "id": "tpl-1", "name": "基础模板", "version": 3,
        "version_id": "v3", "prompt": "模板 {{labels_json}} {{output_schema}}",
    }
    override = "任务专用：{{labels_json}}，尺寸 {{image_width}}x{{image_height}}。{{output_schema}}"
    frozen = annotation_runtime.prepare_request(
        tmp_path, "p1", {
            "image_ids": ["image-1"], "labels_text": "fire",
            "model_config_id": "model-1", "prompt_template_id": "tpl-1",
            "prompt_override": override,
        },
        runtime=False, model_configs=[_model()], prompt_templates=[template],
    )
    assert frozen["prompt_template_snapshot"]["prompt"] == template["prompt"]
    assert frozen["effective_prompt_template"] == override
    assert frozen["prompt_source"] == "task_override"
    assert frozen["prompt_template_version_id"] == "v3"
    assert "任务专用" in frozen["rendered_prompt_preview"]
    assert '"code": "fire"' in frozen["rendered_prompt_preview"]

    class FakeSecrets:
        def get(self, _reference):
            return "secret"

    monkeypatch.setattr(annotation_runtime, "KeyringSecretStore", FakeSecrets)
    monkeypatch.setattr(annotation_runtime, "provider_factory", lambda _config: object())
    recovered = annotation_runtime.prepare_request(tmp_path, "p1", frozen, runtime=True)
    assert recovered["prompt_template"] == override


def test_task_prompt_override_rejects_unknown_variables_and_excessive_length(tmp_path):
    _write_project(tmp_path)
    base = {"image_ids": ["one"], "labels_text": "fire", "model_config_id": "model-1"}
    with pytest.raises(ValueError, match="未知模板变量"):
        annotation_runtime.prepare_request(
            tmp_path, "p1", {**base, "prompt_override": "{{api_key}}"},
            runtime=False, model_configs=[_model()], prompt_templates=[],
        )
    with pytest.raises(ValueError, match="AI_PROMPT_TOO_LONG"):
        annotation_runtime.prepare_request(
            tmp_path, "p1", {**base, "prompt_override": "x" * 12001},
            runtime=False, model_configs=[_model()], prompt_templates=[],
        )


def test_a_frozen_task_keeps_its_prompt_version_after_the_template_changes_or_is_deleted(
    tmp_path, monkeypatch,
):
    """G13.1: the frozen template version is self-contained and immutable.

    Editing or deleting the library entry afterwards must not change what the
    already-submitted task renders or which version it reports.
    """
    _write_project(tmp_path)
    template = {
        "id": "tpl-1", "name": "门岗提示词", "version": 1, "version_id": "v1",
        "prompt": "旧模板 {{labels_json}} {{output_schema}}",
    }
    frozen = annotation_runtime.prepare_request(
        tmp_path, "p1",
        {"image_ids": ["image-1"], "labels_text": "fire",
         "model_config_id": "model-1", "prompt_template_id": "tpl-1"},
        runtime=False, model_configs=[_model()], prompt_templates=[template],
    )
    assert frozen["prompt_template_snapshot"]["version_id"] == "v1"
    assert frozen["prompt_template_version_id"] == "v1"
    assert frozen["prompt_source"] == "prompt_template"
    revision = frozen["effective_prompt_revision"]

    class FakeSecrets:
        def get(self, _reference):
            return "secret"

    monkeypatch.setattr(annotation_runtime, "KeyringSecretStore", FakeSecrets)
    monkeypatch.setattr(annotation_runtime, "provider_factory", lambda _config: object())

    updated = {
        "id": "tpl-1", "name": "门岗提示词", "version": 2, "version_id": "v2",
        "prompt": "新模板 {{labels_json}}",
    }
    # The template is first edited, then removed entirely.
    for library in ([updated], []):
        recovered = annotation_runtime.prepare_request(
            tmp_path, "p1", frozen, runtime=True, prompt_templates=library)
        assert recovered["prompt_template"] == template["prompt"]
        assert recovered["prompt_template_snapshot"]["version_id"] == "v1"
        assert recovered["prompt_template_version_id"] == "v1"
        assert recovered["effective_prompt_revision"] == revision


def test_a_task_without_a_frozen_template_snapshot_refuses_a_deleted_template(tmp_path):
    """G13.1: a bare template id may never silently fall back to another prompt."""
    _write_project(tmp_path)
    with pytest.raises(ValueError, match="AI_PROMPT_NOT_FOUND"):
        annotation_runtime.prepare_request(
            tmp_path, "p1",
            {"labels": ["fire"], "model_config_id": "model-1",
             "prompt_template_id": "deleted-template"},
            runtime=True, model_configs=[_model()], prompt_templates=[],
        )
