import uuid

import pytest


def _payload(name: str, prompt: str) -> dict:
    return {
        "name": name,
        "framework": "ultralytics",
        "task_type": "目标检测",
        "labels": ["fire"],
        "prompt": prompt,
        "output_schema": "bbox_json",
        "threshold": 0.5,
        "save_format": "yolo",
    }


def test_prompt_template_versions_preview_and_rejects_unknown_variables(client):
    name = f"prompt-{uuid.uuid4().hex[:8]}"
    created = client.post(
        "/api/v35/prompt-templates",
        json=_payload(name, "检测 {{labels_json}}，尺寸 {{image_width}}x{{image_height}}。{{output_schema}}"),
    )
    assert created.status_code == 200, created.text
    first = created.json()
    assert first["version"] == 1
    assert len(first["version_id"]) == 64

    preview = client.post(
        "/api/v35/prompt-templates/preview",
        json={
            "prompt": first["prompt"],
            "labels": [{"code": "fire", "display_name_zh": "明火"}],
            "image_width": 1280,
            "image_height": 720,
            "business_instruction": "只标可见火焰",
        },
    )
    assert preview.status_code == 200, preview.text
    assert '"code": "fire"' in preview.json()["rendered_prompt"]
    assert "1280x720" in preview.json()["rendered_prompt"]
    assert '"boxes"' in preview.json()["rendered_prompt"]

    updated = client.put(
        f"/api/v35/prompt-templates/{first['id']}",
        json=_payload(name, "新版：{{business_instruction}} {{labels_json}} {{output_schema}}"),
    )
    assert updated.status_code == 200, updated.text
    second = updated.json()
    assert second["version"] == 2
    assert second["version_id"] != first["version_id"]
    assert second["history"][-1]["version_id"] == first["version_id"]

    rejected = client.post(
        "/api/v35/prompt-templates",
        json=_payload(name + "-bad", "不要泄露 {{api_key}}"),
    )
    assert rejected.status_code == 400
    assert "未知模板变量" in rejected.text


def test_prompt_template_delete_refuses_an_active_ai_task_reference(tmp_path):
    """G13.1: a template frozen by an active AI task is not silently deletable."""
    from types import SimpleNamespace
    from platform_core.ai_configuration_service import AiConfigurationService
    from platform_core.errors import PlatformError

    library = {'items': [{'id': 'tpl', 'name': '门岗提示词'}]}
    saved = {}
    def items():
        return [dict(row) for row in library['items']]
    def save(_path, value):
        saved['items'] = [dict(row) for row in value]
        library['items'] = saved['items']
    base = dict(
        _v35_prompt_items=items,
        _v35_save_items=save,
        PROMPT_LIBRARY_FILE=lambda: tmp_path / 'prompts.json',
        active_prompt_references=lambda template_id: ['task-1', 'task-2'] if template_id == 'tpl' else [],
    )
    service = AiConfigurationService(SimpleNamespace(**base))
    with pytest.raises(PlatformError) as blocked:
        service.v35_delete_prompt_template('tpl')
    assert blocked.value.code == 'AI_PROMPT_TEMPLATE_REFERENCES_ACTIVE'
    assert blocked.value.status_code == 409
    assert [row['id'] for row in items()] == ['tpl']
    # With no active reference the original delete contract still applies.
    service.dependencies.active_prompt_references = lambda template_id: []
    assert service.v35_delete_prompt_template('tpl') == {'ok': True}
    assert items() == []


def test_prompt_template_delete_runs_the_active_reference_lookup(client):
    """The wired lookup must allow a real delete when nothing active references it."""
    created = client.post(
        "/api/v35/prompt-templates",
        json=_payload(f"prompt-{uuid.uuid4().hex[:8]}", "检测 {{labels_json}}。{{output_schema}}"),
    )
    assert created.status_code == 200, created.text
    template = created.json()
    deleted = client.delete(f"/api/v35/prompt-templates/{template['id']}")
    assert deleted.status_code == 200, deleted.text
    assert deleted.json() == {"ok": True}
    remaining = client.get("/api/v35/prompt-templates")
    assert remaining.status_code == 200, remaining.text
    assert all(row.get("id") != template["id"] for row in remaining.json().get("items", []))


def test_prompt_template_mutations_share_one_lock_and_recheck_references(tmp_path):
    """G13.1: the reference check happens inside the library lock, not before it."""
    from types import SimpleNamespace
    from platform_core.ai_configuration_service import AiConfigurationService
    from platform_core.errors import PlatformError

    state = {'items': [{'id': 'tpl', 'name': '门岗提示词'}], 'saves': 0, 'active': []}
    def items():
        return [dict(row) for row in state['items']]
    def save(_path, value):
        state['saves'] += 1
        state['items'] = [dict(row) for row in value]
    service = AiConfigurationService(SimpleNamespace(
        _v35_prompt_items=items,
        _v35_save_items=save,
        PROMPT_LIBRARY_FILE=lambda: tmp_path / 'prompts.json',
        active_prompt_references=lambda template_id: list(state['active']),
    ))
    # The lock file is the same one used by save/update/delete.
    lock_path = tmp_path / 'prompts.json.lock'
    with service._prompt_library_lock():
        assert lock_path.exists(), 'the prompt library lock must be a real file lock'
    state['active'] = ['task-9']
    with pytest.raises(PlatformError) as blocked:
        service.v35_delete_prompt_template('tpl')
    assert blocked.value.code == 'AI_PROMPT_TEMPLATE_REFERENCES_ACTIVE'
    assert state['saves'] == 0
    state['active'] = []
    assert service.v35_delete_prompt_template('tpl') == {'ok': True}
    assert state['items'] == [] and state['saves'] == 1


def test_a_delete_without_reference_verification_fails_closed(tmp_path):
    """G13.1: an unverifiable reference check may never be treated as "no reference"."""
    from types import SimpleNamespace
    from platform_core.ai_configuration_service import AiConfigurationService
    from platform_core.errors import PlatformError

    state = {'items': [{'id': 'tpl', 'name': '门岗提示词'}], 'saves': 0}
    def items():
        return [dict(row) for row in state['items']]
    def save(_path, value):
        state['saves'] += 1
        state['items'] = [dict(row) for row in value]
    service = AiConfigurationService(SimpleNamespace(
        _v35_prompt_items=items,
        _v35_save_items=save,
        PROMPT_LIBRARY_FILE=lambda: tmp_path / 'prompts.json',
    ))
    with pytest.raises(PlatformError) as blocked:
        service.v35_delete_prompt_template('tpl')
    assert blocked.value.code == 'AI_PROMPT_TEMPLATE_REFERENCES_UNVERIFIED'
    assert blocked.value.status_code == 409
    assert state['items'] == [{'id': 'tpl', 'name': '门岗提示词'}] and state['saves'] == 0


def test_a_busy_library_is_a_typed_conflict_not_an_unhandled_error(tmp_path, monkeypatch):
    """G13.1: lock timeout is reported as a real conflict and nothing is written."""
    from types import SimpleNamespace
    import platform_core.ai_configuration_service as module

    class BusyLock:
        def __init__(self, *_args, **_kwargs):
            pass
        def __enter__(self):
            raise module.FileLockTimeout('busy')
        def __exit__(self, *_args):
            return False

    monkeypatch.setattr(module, 'FileLock', BusyLock)
    state = {'items': [{'id': 'tpl', 'name': '门岗提示词'}], 'saves': 0}
    service = module.AiConfigurationService(SimpleNamespace(
        _v35_prompt_items=lambda: [dict(row) for row in state['items']],
        _v35_save_items=lambda _path, value: state.update(saves=state['saves'] + 1),
        PROMPT_LIBRARY_FILE=lambda: tmp_path / 'prompts.json',
        active_prompt_references=lambda _template_id: [],
    ))
    with pytest.raises(module.PlatformError) as blocked:
        service.v35_delete_prompt_template('tpl')
    assert blocked.value.code == 'AI_PROMPT_TEMPLATE_LIBRARY_BUSY'
    assert blocked.value.status_code == 409
    assert state['saves'] == 0 and state['items'] == [{'id': 'tpl', 'name': '门岗提示词'}]


def test_active_reference_scan_fails_closed_when_a_task_input_is_unreadable(monkeypatch):
    """G13.1: an unreadable active task is unknown, not "no reference"."""
    from types import SimpleNamespace

    import app as application
    from platform_core.errors import PlatformError

    task = SimpleNamespace(task_id='task-unreadable', payload_ref='payload.json')

    class Page:
        items = [task]
        next_cursor = None

    class Repository:
        def list(self, **_kwargs):
            return Page()

    class Artifacts:
        def read_json(self, *_args, **_kwargs):
            raise OSError('payload publication unavailable')

    monkeypatch.setattr(application, 'shared_task_repository', lambda: Repository())
    monkeypatch.setattr(application, 'shared_task_artifacts', lambda: Artifacts())
    with pytest.raises(PlatformError) as blocked:
        application._v35_active_prompt_template_references('tpl')
    assert blocked.value.code == 'AI_PROMPT_TEMPLATE_REFERENCES_UNVERIFIED'
    assert blocked.value.status_code == 409


def test_active_reference_scan_fails_closed_above_its_bounded_window(monkeypatch):
    """G13.1: above the scan cap the answer is unverified, never "empty"."""
    from types import SimpleNamespace

    import app as application
    from platform_core.errors import PlatformError

    tasks = [SimpleNamespace(task_id=f'task-{index}', payload_ref='payload.json')
             for index in range(100)]

    class Page:
        def __init__(self):
            self.items = tasks
            self.next_cursor = 'more'

    class Repository:
        def list(self, **_kwargs):
            return Page()

    class Artifacts:
        def read_json(self, *_args, **_kwargs):
            return {'prompt_template_id': 'another-template'}

    monkeypatch.setattr(application, 'shared_task_repository', lambda: Repository())
    monkeypatch.setattr(application, 'shared_task_artifacts', lambda: Artifacts())
    with pytest.raises(PlatformError) as blocked:
        application._v35_active_prompt_template_references('tpl')
    assert blocked.value.code == 'AI_PROMPT_TEMPLATE_REFERENCES_UNVERIFIED'
    assert blocked.value.status_code == 409
