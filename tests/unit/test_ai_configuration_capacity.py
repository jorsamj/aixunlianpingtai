"""P0-01: capacity is a refusal boundary, never a silent retention truncation.

Uses tiny in-memory records and real service methods/FileLock; no model, credential
or filesystem configuration data is created.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from platform_core.ai_configuration_contracts import V35ModelConfigReq, V35PromptTemplateReq
from platform_core.ai_configuration_service import AiConfigurationService
from platform_core.errors import PlatformError


def _model(index):
    return {"id": f"model-{index:03d}", "name": f"模型 {index}", "enabled": True,
            "default_for_annotation": index == 0, "updated_at": "2026-12-23T00:00:00+00:00"}


def _prompt(index):
    return {"id": f"prompt-{index:03d}", "name": f"模板 {index}", "prompt": "detect person",
            "version": 1, "version_id": f"prompt-{index:03d}-v1"}


class _Harness:
    def __init__(self, models, prompts, *, active_prompt_refs=()):
        self.models = [dict(row) for row in models]
        self.prompts = [dict(row) for row in prompts]
        self.model_writes = []
        self.prompt_writes = []
        self.secret_writes = []
        self.published = []
        self.default_updates = []
        self.active_prompt_refs = list(active_prompt_refs)
        self.secrets = {}
        self.sequence = 0

    def service(self, tmp_path: Path):
        def save(path, items):
            snapshot = [dict(row) for row in items]
            if str(path).endswith("model_configs.json"):
                self.model_writes.append(snapshot)
                self.models = snapshot
            else:
                self.prompt_writes.append(snapshot)
                self.prompts = snapshot

        def publish(item=None, removed_id=None):
            if item is not None:
                self.published.append(dict(item))
                return dict(item)
            return {"ok": True, "removed_id": removed_id}

        def unique_default(items, item):
            self.default_updates.append(([row.get("id") for row in items], dict(item)))
            if item.get("default_for_annotation"):
                for row in items:
                    row["default_for_annotation"] = row.get("id") == item.get("id")

        def secret_store():
            return SimpleNamespace(
                set=lambda ref, value: self.secret_writes.append((ref, value)),
                get=lambda ref: self.secrets.get(ref, ""),
            )

        def now():
            self.sequence += 1
            return f"2026-12-23T00:00:{self.sequence:02d}+00:00"

        dependencies = SimpleNamespace(
            MODEL_CONFIGS_FILE=lambda: tmp_path / "model_configs.json",
            PRELABEL_SERVICES_FILE=lambda: tmp_path / "prelabel.json",
            PROMPT_LIBRARY_FILE=lambda: tmp_path / "prompts.json",
            _v35_model_items=lambda: [dict(row) for row in self.models],
            _v35_prompt_items=lambda: [dict(row) for row in self.prompts],
            _v35_save_items=save,
            _v35_publish_model_config=publish,
            _v35_secret_store=secret_store,
            _v35_clean_headers=lambda value: value or {},
            _v35_is_vision_provider=lambda _cfg: True,
            _v35_normalize_adapter=lambda _item: None,
            _v35_sanitize_secret=lambda value: value,
            _v35_unique_default=unique_default,
            _v35_validate_prompt=lambda _prompt: None,
            active_prompt_references=lambda _template_id: list(self.active_prompt_refs),
            list_prelabel_services_internal=lambda: [],
            normalize_label=lambda value: value,
            now_iso=now,
            write_json=lambda path, value: None,
        )
        return AiConfigurationService(dependencies)


@pytest.mark.parametrize("original_count,accepted", [(99, True), (100, False), (101, False)])
def test_model_create_at_capacity_is_rejected_without_any_side_effect(tmp_path, original_count, accepted):
    harness = _Harness([_model(i) for i in range(original_count)], [])
    before = [dict(row) for row in harness.models]
    payload = V35ModelConfigReq(name="新增模型", base_url="http://127.0.0.1:9", detect_url="http://127.0.0.1:9/detect",
                                api_key="tiny-test-credential", default_for_annotation=True, enabled=True)
    if accepted:
        saved = harness.service(tmp_path).v35_save_model_config(payload)
        assert saved["name"] == "新增模型"
        assert len(harness.models) == 100
        assert [row["id"] for row in harness.models[:1]] == [saved["id"]]
        assert len(harness.model_writes) == 1
        assert len(harness.secret_writes) == 1
    else:
        with pytest.raises(HTTPException) as failure:
            harness.service(tmp_path).v35_save_model_config(payload)
        assert failure.value.status_code == 409
        assert "模型配置已达上限 100 条" in str(failure.value.detail)
        assert "本次未新增" in str(failure.value.detail)
        assert harness.model_writes == []
        assert harness.secret_writes == []
        assert harness.default_updates == []
        assert harness.published == []
        assert harness.models == before
        assert [row["id"] for row in harness.models if row.get("default_for_annotation")] == ["model-000"]


@pytest.mark.parametrize("original_count,accepted", [(199, True), (200, False), (201, False)])
def test_prompt_create_at_capacity_is_rejected_without_any_side_effect(tmp_path, original_count, accepted):
    harness = _Harness([], [_prompt(i) for i in range(original_count)])
    before = [dict(row) for row in harness.prompts]
    payload = V35PromptTemplateReq(name="新增模板", prompt="detect vehicle", labels=["vehicle"])
    if accepted:
        saved = harness.service(tmp_path).v35_save_prompt_template(payload)
        assert saved["name"] == "新增模板"
        assert len(harness.prompts) == 200
        assert len(harness.prompt_writes) == 1
        assert harness.prompts[0]["id"] == saved["id"]
    else:
        with pytest.raises(HTTPException) as failure:
            harness.service(tmp_path).v35_save_prompt_template(payload)
        assert failure.value.status_code == 409
        assert "提示词模板已达上限 200 条" in str(failure.value.detail)
        assert "本次未新增" in str(failure.value.detail)
        assert harness.prompt_writes == []
        assert harness.prompts == before


def test_existing_records_remain_editable_and_protected_deletes_still_refuse(tmp_path):
    protected_model = _model(0)
    protected_model.update({"secret_ref": "secret://model/model-000"})
    harness = _Harness([protected_model] + [_model(i) for i in range(1, 100)], [])
    saved = harness.service(tmp_path).v35_update_model_config(
        "model-001",
        V35ModelConfigReq(name="容量上限内编辑既有模型", base_url="http://127.0.0.1:9", detect_url="http://127.0.0.1:9/detect", enabled=True),
    )
    assert saved["name"] == "容量上限内编辑既有模型"
    assert len(harness.models) == 100
    assert len(harness.model_writes) == 1
    with pytest.raises(PlatformError) as model_delete:
        harness.service(tmp_path).v35_delete_model_config("model-000")
    assert model_delete.value.code == "AI_MODEL_CREDENTIAL_REFERENCES_UNVERIFIED"
    assert len(harness.models) == 100
    assert len(harness.model_writes) == 1

    prompt_harness = _Harness([], [_prompt(i) for i in range(200)], active_prompt_refs=["task-active"])
    edited = prompt_harness.service(tmp_path).v35_update_prompt_template(
        "prompt-001", V35PromptTemplateReq(name="更新既有模板", prompt="detect vehicle", labels=["vehicle"]),
    )
    assert edited["name"] == "更新既有模板"
    assert len(prompt_harness.prompts) == 200
    assert len(prompt_harness.prompt_writes) == 1
    with pytest.raises(PlatformError) as prompt_delete:
        prompt_harness.service(tmp_path).v35_delete_prompt_template("prompt-000")
    assert prompt_delete.value.code == "AI_PROMPT_TEMPLATE_REFERENCES_ACTIVE"
    assert len(prompt_harness.prompts) == 200
    assert len(prompt_harness.prompt_writes) == 1


def test_concurrent_model_adds_under_the_same_lock_never_truncate_or_lose_records(tmp_path):
    harness = _Harness([_model(i) for i in range(95)], [])
    barrier = Barrier(8)

    def add(index):
        barrier.wait()
        try:
            return harness.service(tmp_path).v35_save_model_config(
                V35ModelConfigReq(name=f"并发模型 {index}", base_url="http://127.0.0.1:9", detect_url="http://127.0.0.1:9/detect", enabled=True)
            )["id"]
        except HTTPException as error:
            assert error.status_code == 409
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(add, range(8)))
    accepted = [value for value in results if value]
    assert len(accepted) == 5
    assert results.count(None) == 3
    assert len(harness.models) == 100
    assert [row["id"] for row in harness.models[-95:]] == [f"model-{i:03d}" for i in range(95)]
    assert len(harness.model_writes) == 5
    assert len(harness.secret_writes) == 0
    assert len(set(row["id"] for row in harness.models)) == 100


def test_concurrent_prompt_adds_under_the_same_lock_never_truncate_or_lose_records(tmp_path):
    harness = _Harness([], [_prompt(i) for i in range(195)])
    barrier = Barrier(8)

    def add(index):
        barrier.wait()
        try:
            return harness.service(tmp_path).v35_save_prompt_template(
                V35PromptTemplateReq(name=f"并发模板 {index}", prompt=f"detect vehicle {index}")
            )["id"]
        except HTTPException as error:
            assert error.status_code == 409
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(add, range(8)))
    assert len([value for value in results if value]) == 5
    assert results.count(None) == 3
    assert len(harness.prompts) == 200
    assert [row["id"] for row in harness.prompts[-195:]] == [f"prompt-{i:03d}" for i in range(195)]
    assert len(harness.prompt_writes) == 5
    assert len(set(row["id"] for row in harness.prompts)) == 200
