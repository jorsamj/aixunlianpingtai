import pytest

from platform_core.training_label_tasks import _resolve_base_model_label_mapping


def _targets(*codes):
    return [{"code": code, "class_id": index, "display_name": code}
            for index, code in enumerate(codes)]


def test_same_order_and_case_whitespace_map_automatically():
    relation, schema, mapping = _resolve_base_model_label_mapping(
        ["Fire", "Smoke"], _targets("fire", "smoke"), [],
    )
    assert relation == "normalized_mapping"
    assert [item["code"] for item in schema] == ["fire", "smoke"]
    assert [item["source_class_id"] for item in schema] == [0, 1]


def test_reordered_target_labels_follow_mother_class_ids():
    relation, schema, mapping = _resolve_base_model_label_mapping(
        ["Fire", "Smoke"], _targets("smoke", "fire"), [],
    )
    assert relation == "normalized_mapping"
    assert [item["code"] for item in schema] == ["fire", "smoke"]
    assert [item["class_id"] for item in schema] == [0, 1]
    assert [item["source_class_id"] for item in schema] == [0, 1]
    assert [item["target_code"] for item in mapping] == ["fire", "smoke"]


def test_explicit_chinese_mapping_is_accepted_only_when_complete():
    relation, schema, mapping = _resolve_base_model_label_mapping(
        ["Fire", "Smoke"], _targets("明火", "烟雾"),
        [
            {"source_class_id": 0, "source_name": "Fire", "target_code": "明火"},
            {"source_class_id": 1, "source_name": "Smoke", "target_code": "烟雾"},
        ],
    )
    assert relation == "explicit_mapping"
    assert [item["code"] for item in schema] == ["明火", "烟雾"]
    assert [item["class_id"] for item in schema] == [0, 1]
    assert all(item["match_status"] == "confirmed" for item in mapping)


def test_duplicate_target_mapping_is_rejected():
    with pytest.raises(ValueError, match="同一个训练标签"):
        _resolve_base_model_label_mapping(
            ["Fire", "Smoke"], _targets("明火", "烟雾"),
            [
                {"source_class_id": 0, "target_code": "明火"},
                {"source_class_id": 1, "target_code": "明火"},
            ],
        )


def test_missing_mapping_is_rejected():
    with pytest.raises(ValueError, match="完整覆盖"):
        _resolve_base_model_label_mapping(
            ["Fire", "Smoke"], _targets("明火", "烟雾"),
            [{"source_class_id": 0, "target_code": "明火"}],
        )


def test_different_class_count_keeps_existing_contract():
    relation, schema, mapping = _resolve_base_model_label_mapping(
        ["Fire"], _targets("fire", "smoke"), [],
    )
    assert relation == "different_class_count"
    assert [item["code"] for item in schema] == ["fire", "smoke"]
    assert mapping == []


def test_completely_different_names_need_explicit_mapping():
    with pytest.raises(ValueError, match="不能自动一一对应"):
        _resolve_base_model_label_mapping(["Fire", "Smoke"], _targets("person", "car"), [])

def test_real_contract_reorders_fire_smoke_for_mother_head(client, seeded_project):
    import hashlib
    import app as platform
    from platform_core import mother_model_assets
    from platform_core.training_label_tasks import resolve_training_label_contract

    project_id, _image = seeded_project
    model = platform.project_dir(project_id) / "fire-smoke-mother.pt"
    model.write_bytes(b"fire-smoke-mother-checkpoint" * 64)
    digest = hashlib.sha256(model.read_bytes()).hexdigest()
    asset = mother_model_assets.initial_asset(platform.DATA_DIR, model, digest, source="upload")
    mother_model_assets.put_asset(platform.DATA_DIR, {
        "asset_id": asset["asset_id"], "name": model.name, "path": str(model.resolve()),
        "size_bytes": model.stat().st_size, "sha256": digest,
        "validation_status": "VERIFIED", "trainable": True,
        "public_mother_eligible": True, "public_mother_code": "", "public_mother_detail": "",
        "names": ["Fire", "Smoke"], "nc": 2, "task": "detect", "framework": "ultralytics",
    })
    contract = resolve_training_label_contract(
        platform.DATA_DIR, platform.project_dir(project_id),
        {"framework": "ultralytics", "model": str(model), "train_labels": ["smoke", "fire"],
         "train_image_ids": []},
        {"id": "mapping-algorithm", "versions": []},
        require_positive_evidence=False,
    )
    assert contract["base_model_original_names"] == ["Fire", "Smoke"]
    assert contract["base_model_class_relation"] == "normalized_mapping"
    assert contract["effective_label_codes"] == ["fire", "smoke"]
    assert [item["class_id"] for item in contract["effective_label_schema"]] == [0, 1]
    assert [item["source_class_id"] for item in contract["effective_label_schema"]] == [0, 1]
    assert [item["target_code"] for item in contract["base_model_label_mapping"]] == ["fire", "smoke"]

def test_real_contract_accepts_explicit_chinese_mapping(client):
    import hashlib
    import app as platform
    from platform_core import mother_model_assets
    from platform_core.training_label_tasks import resolve_training_label_contract

    project = client.post('/api/projects', json={
        'name': '母模型中文映射', 'labels': [
            {'code': '明火', 'display_name': '明火'},
            {'code': '烟雾', 'display_name': '烟雾'},
        ],
    }).json()
    model = platform.project_dir(project['id']) / 'chinese-mapping-mother.pt'
    model.write_bytes(b'chinese-mapping-mother' * 64)
    digest = hashlib.sha256(model.read_bytes()).hexdigest()
    asset = mother_model_assets.initial_asset(platform.DATA_DIR, model, digest, source='upload')
    mother_model_assets.put_asset(platform.DATA_DIR, {
        'asset_id': asset['asset_id'], 'name': model.name, 'path': str(model.resolve()),
        'size_bytes': model.stat().st_size, 'sha256': digest,
        'validation_status': 'VERIFIED', 'trainable': True,
        'public_mother_eligible': True, 'public_mother_code': '', 'public_mother_detail': '',
        'names': ['Fire', 'Smoke'], 'nc': 2, 'task': 'detect', 'framework': 'ultralytics',
    })
    contract = resolve_training_label_contract(
        platform.DATA_DIR, platform.project_dir(project['id']),
        {'framework': 'ultralytics', 'model': str(model), 'train_labels': ['烟雾', '明火'],
         'train_image_ids': [],
         'base_label_mapping': [
             {'source_class_id': 0, 'source_name': 'Fire', 'target_code': '明火'},
             {'source_class_id': 1, 'source_name': 'Smoke', 'target_code': '烟雾'},
         ]},
        {'id': 'chinese-mapping-algorithm', 'versions': []},
        require_positive_evidence=False,
    )
    assert contract['base_model_class_relation'] == 'explicit_mapping'
    assert contract['effective_label_codes'] == ['明火', '烟雾']
    assert [item['class_id'] for item in contract['effective_label_schema']] == [0, 1]

from platform_core.training_label_tasks import _apply_advanced_label_config


def _schema(*codes):
    return [{"code": code, "display_name": code.upper(), "class_id": index}
            for index, code in enumerate(codes)]


def test_advanced_config_reorders_new_training_and_keeps_project_codes():
    rows, meta = _apply_advanced_label_config(
        _schema("fire", "smoke", "water"),
        [
            {"code": "water", "class_id": 0, "output_name": "Water"},
            {"code": "fire", "class_id": 1, "output_name": "Fire"},
            {"code": "smoke", "class_id": 2, "output_name": "Smoke"},
        ],
    )
    assert [row["code"] for row in rows] == ["water", "fire", "smoke"]
    assert [row["class_id"] for row in rows] == [0, 1, 2]
    assert [row["output_name"] for row in rows] == ["Water", "Fire", "Smoke"]
    assert meta["model_class_order"] == ["water", "fire", "smoke"]
    assert meta["project_label_identity_unchanged"] is True


def test_advanced_config_rejects_duplicate_ids_names_and_previous_reorder():
    import pytest
    rows = _schema("fire", "smoke")
    for config in (
        [{"code": "fire", "class_id": 0, "output_name": "Fire"},
         {"code": "smoke", "class_id": 0, "output_name": "Smoke"}],
        [{"code": "fire", "class_id": 0, "output_name": "Fire"},
         {"code": "smoke", "class_id": 1, "output_name": "fire"}],
        [{"code": "fire", "class_id": 0, "output_name": ""},
         {"code": "smoke", "class_id": 1, "output_name": "Smoke"}],
    ):
        with pytest.raises(ValueError):
            _apply_advanced_label_config(rows, config)
    with pytest.raises(ValueError, match="已有算法版本"):
        _apply_advanced_label_config(
            _schema("fire", "smoke"),
            [{"code": "smoke", "class_id": 0, "output_name": "Smoke"},
             {"code": "fire", "class_id": 1, "output_name": "Fire"}],
            previous_schema=_schema("fire", "smoke"),
        )
    with pytest.raises(ValueError, match="母模型"):
        _apply_advanced_label_config(
            _schema("fire", "smoke"),
            [{"code": "smoke", "class_id": 0, "output_name": "Smoke"},
             {"code": "fire", "class_id": 1, "output_name": "Fire"}],
            mother_original_names=["Fire", "Smoke"],
        )

def test_advanced_config_allows_output_name_change_on_existing_version():
    rows, meta = _apply_advanced_label_config(
        _schema("fire", "smoke"),
        [{"code": "fire", "class_id": 0, "output_name": "Fire"},
         {"code": "smoke", "class_id": 1, "output_name": "Smoke"}],
        previous_schema=_schema("fire", "smoke"),
    )
    assert [row["output_name"] for row in rows] == ["Fire", "Smoke"]
    assert [row["code"] for row in rows] == ["fire", "smoke"]
    assert meta["model_output_names"] == ["Fire", "Smoke"]

def test_advanced_config_rejects_boolean_and_fractional_class_ids():
    import pytest
    rows = _schema("fire", "smoke")
    for bad in (True, 1.5, "1.0"):
        with pytest.raises(ValueError):
            _apply_advanced_label_config(rows, [
                {"code": "fire", "class_id": 0, "output_name": "Fire"},
                {"code": "smoke", "class_id": bad, "output_name": "Smoke"},
            ])
