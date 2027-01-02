"""CLOSE-03: platform training-policy API contract."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException


def _enable_admin(monkeypatch):
    import app as platform
    monkeypatch.setattr(platform, '_auth_test_bypass_enabled', lambda: True)
    return platform


def test_read_exposes_the_effective_policy_defaults_and_edit_flag(client, monkeypatch):
    platform = _enable_admin(monkeypatch)
    monkeypatch.setenv(platform.TRAINING_PRESET_ADMINS_ENV, '')
    response = client.get('/api/training-presets')
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['ok'] is True
    assert body['can_edit'] is True
    assert body['config']['modes']['full']['first']['epochs'] == 250
    assert body['defaults']['modes']['quick']['first']['epochs'] == 30
    assert isinstance(body['config']['revision'], str)


def test_an_administrator_saves_and_the_creation_page_consumes_the_policy(client, monkeypatch, tmp_path):
    platform = _enable_admin(monkeypatch)
    monkeypatch.setattr(platform, 'DATA_DIR', tmp_path)
    current = client.get('/api/training-presets').json()['config']
    revision = int(current['revision'])
    saved = client.put('/api/training-presets', json={
        'expected_revision': revision,
        'modes': {'quick': {'first': {
            'epochs': 33, 'imgsz': 672, 'workers': 6, 'precision': 'fp16', 'amp': True,
            'time': 120, 'patience': 12, 'optimizer': 'AdamW', 'lr0': 0.002,
        }}},
    })
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert int(body['config']['revision']) == revision + 1
    assert body['config']['modes']['quick']['first']['epochs'] == 33
    assert body['config']['modes']['quick']['first']['imgsz'] == 672
    assert body['config']['updated_by'] == 'isolated-test'
    # A re-read and the creation page's options both see the new policy.
    again = client.get('/api/training-presets').json()['config']
    assert again['modes']['quick']['first']['epochs'] == 33
    options = client.get('/api/training_options')
    assert options.status_code == 200, options.text
    assert options.json()['training_presets']['modes']['quick']['first']['imgsz'] == 672
    # A stale revision cannot overwrite the administrator's change.
    stale = client.put('/api/training-presets', json={
        'expected_revision': revision,
        'modes': {'quick': {'first': {'epochs': 30}}},
    })
    assert stale.status_code == 409, stale.text
    assert client.get('/api/training-presets').json()['config']['modes']['quick']['first']['epochs'] == 33
    # Invalid parameters are refused with a 422 and do not change the policy.
    invalid = client.put('/api/training-presets', json={
        'expected_revision': revision + 1,
        'modes': {'quick': {'first': {'epochs': 0}}},
    })
    assert invalid.status_code == 422, invalid.text
    assert client.get('/api/training-presets').json()['config']['modes']['quick']['first']['epochs'] == 33


def test_an_unlisted_account_is_refused_as_an_administrator(monkeypatch):
    import app as platform
    monkeypatch.setattr(platform, '_auth_test_bypass_enabled', lambda: False)
    monkeypatch.setenv(platform.BUSINESS_ADMIN_POLICY_ENV, 'allowlist')
    monkeypatch.setenv(platform.TRAINING_PRESET_ADMINS_ENV, 'release-admin')
    request = SimpleNamespace(state=SimpleNamespace(changlian_user={'username': 'operator'}),
                              cookies={})
    with pytest.raises(HTTPException) as error:
        platform._training_preset_actor(request, require_admin=True)
    assert error.value.status_code == 403
    assert error.value.detail['code'] == 'TRAINING_PRESET_ADMIN_REQUIRED'
    # A listed account is the administrator.
    monkeypatch.setenv(platform.TRAINING_PRESET_ADMINS_ENV, 'release-admin,operator')
    assert platform._training_preset_actor(request, require_admin=True) == 'operator'
    # Reading still works for the unlisted account, and it may not edit.
    monkeypatch.setenv(platform.TRAINING_PRESET_ADMINS_ENV, 'release-admin')
    assert platform._training_preset_actor(request, require_admin=False) == 'operator'


def test_verified_platform_accounts_share_the_training_policy_capability(monkeypatch, tmp_path):
    import app as platform

    monkeypatch.setattr(platform, '_auth_test_bypass_enabled', lambda: False)
    monkeypatch.setattr(platform, 'DATA_DIR', tmp_path)
    monkeypatch.delenv(platform.BUSINESS_ADMIN_POLICY_ENV, raising=False)
    monkeypatch.setenv(platform.TRAINING_PRESET_ADMINS_ENV, 'other-operator')
    request = SimpleNamespace(state=SimpleNamespace(changlian_user={'username': 'operator'}), cookies={})
    read = platform.read_training_presets(request)
    assert read['actor'] == 'operator' and read['can_edit'] is True
    saved = platform.write_training_presets({
        'expected_revision': read['config']['revision'],
        'modes': {'quick': {'first': {'epochs': 31}}},
    }, request)
    assert saved['config']['updated_by'] == 'operator'
    assert saved['config']['modes']['quick']['first']['epochs'] == 31

    monkeypatch.setenv(platform.BUSINESS_ADMIN_POLICY_ENV, 'invalid-value')
    assert platform.read_training_presets(request)['can_edit'] is False
    with pytest.raises(HTTPException) as error:
        platform.write_training_presets({'expected_revision': saved['config']['revision'], 'modes': {}}, request)
    assert error.value.status_code == 403


def test_an_unauthenticated_write_is_refused(client, monkeypatch):
    import app as platform
    monkeypatch.setattr(platform, '_auth_test_bypass_enabled', lambda: False)
    refused = client.put('/api/training-presets', json={'expected_revision': 0, 'modes': {}})
    assert refused.status_code == 401, refused.text
