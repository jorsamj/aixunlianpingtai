"""CLOSE-03: editable training policy owner."""

from __future__ import annotations

from copy import deepcopy

import pytest

from platform_core import training_preset_config as owner


def test_defaults_keep_the_agreed_policy_and_expose_supported_fields():
    modes = owner.normalize_modes(None)
    assert modes['full']['first']['epochs'] == 250
    assert modes['full']['first']['imgsz'] == 800
    assert modes['full']['first']['workers'] == 12
    assert modes['quick']['first']['epochs'] == 30
    assert modes['quick']['iteration']['epochs'] == 20
    assert modes['quick']['first']['imgsz'] == 640
    assert modes['complex']['first']['epochs'] == 250
    assert modes['complex']['iteration']['epochs'] == 150
    assert modes['complex']['first']['imgsz'] == 800
    for mode in owner.MODES:
        assert modes[mode]['resource'] == {'strategy': 'auto', 'profile': 'performance'}
        assert modes[mode]['first']['precision'] == 'auto'
        assert modes[mode]['first']['time'] is None


def test_a_partial_document_merges_onto_the_defaults():
    modes = owner.normalize_modes({'quick': {'iteration': {'epochs': 25}}})
    assert modes['quick']['iteration']['epochs'] == 25
    assert modes['quick']['iteration']['imgsz'] == 640
    assert modes['full']['first']['epochs'] == 250


@pytest.mark.parametrize('modes, message', [
    ({'unknown': {}}, '不支持的训练模式'),
    ({'quick': {'third': {}}}, '不支持的字段'),
    ({'quick': {'first': {'epochs': 'many'}}}, 'epochs 必须是整数'),
    ({'quick': {'first': {'epochs': 0}}}, 'epochs 必须在'),
    ({'quick': {'first': {'imgsz': 810}}}, '32 的倍数'),
    ({'quick': {'first': {'workers': -1}}}, 'workers 必须在'),
    ({'quick': {'first': {'precision': 'fp8'}}}, 'precision 只能是'),
    ({'quick': {'first': {'precision': 'fp32', 'amp': True}}}, '不能启用 AMP'),
    ({'quick': {'first': {'time': -1}}}, 'time 必须在'),
    ({'quick': {'first': {'optimizer': 'SGDX'}}}, 'optimizer 只能是'),
    ({'quick': {'first': {'lr0': 2}}}, 'lr0 必须在'),
    ({'quick': {'first': {'batch': 8}}}, '不支持的参数'),
    ({'quick': {'resource': {'strategy': 'manual', 'profile': 'turbo'}}}, 'profile 只能是'),
])
def test_invalid_templates_are_refused(modes, message):
    with pytest.raises(ValueError, match=message):
        owner.normalize_modes(modes)


def test_saving_round_trips_and_bumps_the_revision(tmp_path):
    first = owner.save_config(
        tmp_path, {'quick': {'first': {'epochs': 33}}},
        expected_revision=0, actor='admin-a',
    )
    assert first['revision'] == 1
    assert first['modes']['quick']['first']['epochs'] == 33
    assert first['updated_by'] == 'admin-a'
    assert first['updated_at']
    payload = owner.effective_payload(tmp_path)
    assert payload['revision'] == '1'
    assert payload['modes']['quick']['first']['epochs'] == 33
    # The default document is untouched by a save.
    assert owner.DEFAULT_MODES['quick']['first']['epochs'] == 30


def test_a_stale_expected_revision_is_refused_without_overwriting(tmp_path):
    owner.save_config(tmp_path, {'quick': {'first': {'epochs': 31}}},
                      expected_revision=0, actor='admin-a')
    with pytest.raises(ValueError, match='其他管理员'):
        owner.save_config(tmp_path, {'quick': {'first': {'epochs': 32}}},
                          expected_revision=0, actor='admin-b')
    assert owner.load_config(tmp_path)['modes']['quick']['first']['epochs'] == 31
    saved = owner.save_config(tmp_path, {'quick': {'first': {'epochs': 32}}},
                              expected_revision=1, actor='admin-b')
    assert saved['revision'] == 2
    assert saved['updated_by'] == 'admin-b'


def test_an_invalid_stored_document_falls_back_to_defaults_for_that_field(tmp_path):
    path = owner.config_path(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"revision": 4, "modes": {"quick": {"first": {"epochs": 40}}}}',
                    encoding='utf-8')
    config = owner.load_config(tmp_path)
    assert config['revision'] == 4
    assert config['modes']['quick']['first']['epochs'] == 40
    assert config['modes']['quick']['first']['imgsz'] == 640


def test_a_corrupt_stored_document_is_reported_instead_of_silently_ignored(tmp_path):
    path = owner.config_path(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{not json', encoding='utf-8')
    with pytest.raises(ValueError, match='无法读取'):
        owner.load_config(tmp_path)


def test_the_effective_payload_cannot_mutate_the_owner(tmp_path):
    payload = owner.effective_payload(tmp_path)
    payload['modes']['quick']['first']['epochs'] = 1
    assert owner.load_config(tmp_path)['modes']['quick']['first']['epochs'] == 30
    assert deepcopy(owner.DEFAULT_MODES)['quick']['first']['epochs'] == 30
