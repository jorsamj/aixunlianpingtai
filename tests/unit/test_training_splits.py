import pytest

from platform_core.training_splits import (
    SplitMode,
    SplitRequest,
    build_split_manifest,
    exclude_reserved_test_components,
)


def image(image_id, dataset, content_hash, group, source="upload"):
    return {
        "id": image_id,
        "dataset_id": dataset,
        "content_sha256": content_hash,
        "group_id": group,
        "source_type": source,
        "processing_status": "processed",
        "annotation_state": "annotated",
        "annotated": True,
        "stored_name": f"{image_id}.jpg",
        "boxes": [{"label": "fire"}],
    }


def test_negative_pool_members_are_pinned_to_train_and_never_evaluated():
    """Pool negatives join Train only, even though they carry no per-image boxes."""
    rows = [image(f'ordinary-{i}', 'source', f'ordinary-sha-{i}', f'ordinary-group-{i}')
            for i in range(8)]
    pool_ids = []
    for i in range(2):
        row = image(f'pool-{i}', 'source', f'pool-sha-{i}', f'pool-group-{i}')
        # A pool member may have no formal annotation at all: its qualification is
        # the pool membership decided by the business, not a per-image box.
        row.update(annotation_state='pending_review', annotated=False, boxes=[])
        rows.append(row)
        pool_ids.append(row['id'])
    request = SplitRequest(
        SplitMode.RANDOM_TEST_FROM_TRAINING_POOL, tuple(row['id'] for row in rows),
        experiment_percent=20, validation_percent=20, train_only_image_ids=tuple(pool_ids),
    )
    manifest = build_split_manifest(rows, request, seed=7, split_strategy='multilabel_grouped_v2',
                                    required_train_labels=('fire',))
    train, validation, test = (set(manifest.ids[role]) for role in ('train', 'validation', 'test'))
    assert set(pool_ids) <= train
    assert not set(pool_ids) & (validation | test)
    # The random plan applies to the ordinary remainder only.
    assert validation | test <= {row['id'] for row in rows[:8]}
    assert manifest.counts['total'] == 10
    assert manifest.requested['train_only_image_ids'] == list(pool_ids)
    # Deterministic: the same request and seed produce the same members.
    assert build_split_manifest(
        rows, request, seed=7, split_strategy='multilabel_grouped_v2',
        required_train_labels=('fire',)).ids == manifest.ids


def test_a_negative_pool_member_cannot_be_validation_or_test():
    with pytest.raises(ValueError, match='训练素材集合'):
        SplitRequest(SplitMode.RANDOM_TEST_FROM_TRAINING_POOL, ('a',), experiment_percent=20,
                     train_only_image_ids=('missing',))
    with pytest.raises(ValueError, match='固定 ZIP'):
        SplitRequest(SplitMode.FIXED_ZIP_TRAIN_VAL_TEST, ('a',), validation_image_ids=('b',),
                     test_image_ids=('c',), train_only_image_ids=('a',))


def test_an_unannotated_row_is_refused_unless_declared_a_pool_member():
    rows = [image('a', 'source', 'sha-a', 'group-a'), image('b', 'source', 'sha-b', 'group-b')]
    rows.append({**image('c', 'source', 'sha-c', 'group-c'),
                 'annotation_state': 'pending_review', 'annotated': False, 'boxes': []})
    request = SplitRequest(SplitMode.RANDOM_TEST_FROM_TRAINING_POOL, ('a', 'b', 'c'),
                           experiment_percent=20, validation_percent=20)
    with pytest.raises(ValueError, match='有效正式标注'):
        build_split_manifest(rows, request, seed=7)


def test_parent_exposed_component_cannot_enter_random_test():
    rows = [image(str(index), 'source', f'h{index}', f'g{index}') for index in range(20)]
    rows[1]['group_id'] = rows[0]['group_id']
    request = SplitRequest(mode=SplitMode.RANDOM_TEST_FROM_TRAINING_POOL,
        train_image_ids=tuple(str(index) for index in range(20)), experiment_percent=25, validation_percent=20)
    for seed in range(6):
        manifest = build_split_manifest(rows, request, seed=seed, forbidden_test_image_ids=['0'])
        assert not {'0', '1'} & set(manifest.ids['test'])


@pytest.mark.parametrize('parent_field', ['source_root_id', 'derived_from_image_id'])
def test_original_id_and_derivative_share_identity_namespace(parent_field):
    rows = [image(str(index), 'source', f'h{index}', f'g{index}') for index in range(8)]
    rows[-1][parent_field] = '0'
    request = SplitRequest(mode=SplitMode.INDEPENDENT_TEST_SET,
        train_image_ids=tuple(str(index) for index in range(7)), test_image_ids=('7',), validation_percent=20)
    with pytest.raises((ValueError, RuntimeError)):
        build_split_manifest(rows, request, seed=3)


def test_mode_a_uses_exact_independent_test_images_and_derives_validation_from_selected_training_images():
    rows = [image(str(index), "train-ds", f"h{index}", f"g{index}") for index in range(10)]
    rows.append(image("test", "test-ds", "ht", "gt"))
    rows.append(image("not-selected", "train-ds", "hidden", "hidden-group"))
    request = SplitRequest(
        mode=SplitMode.INDEPENDENT_TEST_SET,
        train_image_ids=tuple(str(index) for index in range(10)),
        test_image_ids=("test",),
        validation_percent=20,
    )
    manifest = build_split_manifest(rows, request, seed=19)
    assert manifest.counts == {"train": 8, "validation": 2, "test": 1, "total": 11}
    assert manifest.requested["test_source"] == "independent_materials"
    assert manifest.ids["test"] == ("test",)
    assert "not-selected" not in set().union(*map(set, manifest.ids.values()))


def test_mode_b_draws_test_first_then_validation_without_leakage():
    rows = [image(str(index), "source", f"h{index}", f"g{index}") for index in range(20)]
    request = SplitRequest(
        mode=SplitMode.RANDOM_TEST_FROM_TRAINING_POOL,
        train_image_ids=tuple(str(index) for index in range(20)),
        experiment_percent=25,
        validation_percent=20,
    )
    manifest = build_split_manifest(rows, request, seed=42)
    assert manifest.counts == {"train": 11, "validation": 4, "test": 5, "total": 20}
    assert manifest.requested["test_source"] == "random_from_training_pool"
    assert not set(manifest.ids["train"]) & set(manifest.ids["validation"])
    assert not set(manifest.ids["test"]) & (
        set(manifest.ids["train"]) | set(manifest.ids["validation"])
    )
    assert build_split_manifest(rows, request, seed=42).ids == manifest.ids


def test_required_train_label_reserves_positive_component_from_random_split():
    rows = [
        image(str(index), "source", f"h{index}", f"g{index}")
        for index in range(12)
    ]
    rows[0]["boxes"] = [{"label": "smoke"}]
    request = SplitRequest(
        mode=SplitMode.RANDOM_TEST_FROM_TRAINING_POOL,
        train_image_ids=tuple(str(index) for index in range(12)),
        experiment_percent=25,
        validation_percent=25,
    )

    chosen_seed = None
    for seed in range(100):
        plain = build_split_manifest(rows, request, seed=seed)
        if "0" not in plain.ids["train"]:
            chosen_seed = seed
            break
    assert chosen_seed is not None

    protected = build_split_manifest(
        rows,
        request,
        seed=chosen_seed,
        required_train_labels=("smoke",),
    )

    assert "0" in protected.ids["train"]
    assert protected.requested["required_train_labels"] == ["smoke"]
    assert protected.requested["reserved_train_component_count"] == 1
    assert not set(protected.ids["train"]) & set(protected.ids["validation"])
    assert not set(protected.ids["train"]) & set(protected.ids["test"])


def test_required_train_label_cannot_be_satisfied_only_by_independent_test_data():
    rows = [
        image(str(index), "source", f"h{index}", f"g{index}")
        for index in range(6)
    ]
    rows[-1]["boxes"] = [{"label": "smoke"}]
    request = SplitRequest(
        mode=SplitMode.INDEPENDENT_TEST_SET,
        train_image_ids=tuple(str(index) for index in range(5)),
        test_image_ids=("5",),
        validation_percent=20,
    )

    with pytest.raises(ValueError, match="新增训练标签.*没有正样本"):
        build_split_manifest(
            rows,
            request,
            seed=7,
            required_train_labels=("smoke",),
        )


def test_multilabel_fire_smoke_two_sources_each_and_negative_sources_can_split():
    """Regression: v2 used to reserve every group and reject this legal split."""
    rows = [image(f'fire-{i}', 'source', f'fire-sha-{i}', f'fire-group-{i}') for i in range(2)]
    for i in range(2):
        row = image(f'smoke-{i}', 'source', f'smoke-sha-{i}', f'smoke-group-{i}')
        row['boxes'] = [{'label': 'smoke'}]
        rows.append(row)
    for i in range(2):
        row = image(f'negative-{i}', 'source', f'negative-sha-{i}', f'negative-group-{i}')
        row.update(annotation_state='confirmed_empty', boxes=[])
        rows.append(row)
    request = SplitRequest(SplitMode.RANDOM_TEST_FROM_TRAINING_POOL,
                           tuple(row['id'] for row in rows), experiment_percent=20, validation_percent=20)
    manifest = build_split_manifest(rows, request, seed=7, split_strategy='multilabel_grouped_v2',
                                    required_train_labels=('fire', 'smoke'))
    assert all(manifest.ids[role] for role in ('train', 'validation', 'test'))
    assert any(row['id'] in manifest.ids['train'] and row['boxes'] == [{'label': 'fire'}] for row in rows)
    assert any(row['id'] in manifest.ids['train'] and row['boxes'] == [{'label': 'smoke'}] for row in rows)
    assert build_split_manifest(rows, request, seed=7, split_strategy='multilabel_grouped_v2',
                                required_train_labels=('fire', 'smoke')).ids == manifest.ids
    assert len(set(manifest.groups.values())) == len(manifest.groups)


def test_multilabel_never_breaks_one_indivisible_source_to_force_holdout():
    rows = [image(str(i), 'source', f'sha-{i}', 'one-video-source') for i in range(6)]
    request = SplitRequest(SplitMode.RANDOM_TEST_FROM_TRAINING_POOL,
                           tuple(row['id'] for row in rows), experiment_percent=20, validation_percent=20)
    with pytest.raises(ValueError, match='组数不足|TRAINING_SPLIT_SEARCH_EXHAUSTED'):
        build_split_manifest(rows, request, seed=3, split_strategy='multilabel_grouped_v2',
                             required_train_labels=('fire',))


def test_multilabel_recovers_when_only_test_eligible_group_is_a_multilabel_train_candidate():
    """Regression: previous six retries rejected a feasible fire/smoke split."""
    labels = ('fire', 'smoke', 'negative', 'fire smoke', 'negative')
    rows = []
    for index, labels_for_group in enumerate(labels):
        row = image(str(index), 'source', f'sha-{index}', f'video-{index}')
        row['boxes'] = ([] if labels_for_group == 'negative' else
                        [{'label': label} for label in labels_for_group.split()])
        if labels_for_group == 'negative':
            row['annotation_state'] = 'confirmed_empty'
        rows.append(row)
    request = SplitRequest(SplitMode.RANDOM_TEST_FROM_TRAINING_POOL,
                           tuple(row['id'] for row in rows), experiment_percent=20,
                           validation_percent=20)

    def split():
        return build_split_manifest(
            rows, request, seed=1, split_strategy='multilabel_grouped_v2',
            required_train_labels=('fire', 'smoke'),
            forbidden_test_image_ids=('0', '1', '2', '4'),
        )

    manifest = split()
    assert manifest.ids['test'] == ('3',)
    assert manifest.requested['split_recovery_strategy'] == 'source_pair_anchor_v1'
    assert manifest.counts == {'train': 3, 'validation': 1, 'test': 1, 'total': 5}
    assert any(row['id'] in manifest.ids['train'] and
               any(box['label'] == 'fire' for box in row['boxes']) for row in rows)
    assert any(row['id'] in manifest.ids['train'] and
               any(box['label'] == 'smoke' for box in row['boxes']) for row in rows)
    assert any(row['id'] in manifest.ids['train'] and row['annotation_state'] == 'confirmed_empty'
               for row in rows)
    assert manifest.requested['reserved_train_component_count'] >= 1
    assert split().ids == manifest.ids


def test_multilabel_recovery_still_blocks_when_history_exposes_every_test_source():
    rows = [image(str(index), 'source', f'sha-{index}', f'video-{index}')
            for index in range(5)]
    request = SplitRequest(SplitMode.RANDOM_TEST_FROM_TRAINING_POOL,
                           tuple(row['id'] for row in rows), experiment_percent=20,
                           validation_percent=20)
    with pytest.raises(ValueError, match='TRAINING_SPLIT_SEARCH_EXHAUSTED'):
        build_split_manifest(rows, request, seed=1,
                             split_strategy='multilabel_grouped_v2',
                             required_train_labels=('fire',),
                             forbidden_test_image_ids=tuple(row['id'] for row in rows))


def test_multilabel_recovery_keeps_multi_image_video_component_in_one_test_role():
    rows = [image(str(index), 'source', f'sha-{index}', f'video-{index}')
            for index in range(5)]
    rows[1]['boxes'] = [{'label': 'smoke'}]
    rows[3]['boxes'] = [{'label': 'fire'}, {'label': 'smoke'}]
    for index in (2, 4):
        rows[index]['annotation_state'] = 'confirmed_empty'
        rows[index]['boxes'] = []
    sibling = image('3-child', 'source', 'sha-3-child', 'video-3')
    sibling['boxes'] = [{'label': 'fire'}, {'label': 'smoke'}]
    rows.append(sibling)
    request = SplitRequest(SplitMode.RANDOM_TEST_FROM_TRAINING_POOL,
                           tuple(row['id'] for row in rows), experiment_percent=20,
                           validation_percent=20)
    manifest = build_split_manifest(
        rows, request, seed=1, split_strategy='multilabel_grouped_v2',
        required_train_labels=('fire', 'smoke'),
        forbidden_test_image_ids=('0', '1', '2', '4'),
    )
    assert set(manifest.ids['test']) == {'3', '3-child'}
    assert manifest.groups['3'] == manifest.groups['3-child']
    assert not set(manifest.ids['test']) & {'0', '1', '2', '4'}
    assert len(manifest.ids['train']) > 0 and len(manifest.ids['validation']) > 0


def test_large_random_split_keeps_exact_component_counts_at_20k_scale():
    rows = [
        image(str(index), "source", f"h{index}", f"g{index}")
        for index in range(20_000)
    ]
    request = SplitRequest(
        mode=SplitMode.RANDOM_TEST_FROM_TRAINING_POOL,
        train_image_ids=tuple(str(index) for index in range(20_000)),
        experiment_percent=20,
        validation_percent=20,
    )

    manifest = build_split_manifest(rows, request, seed=42)

    assert manifest.counts == {
        "train": 12_000,
        "validation": 4_000,
        "test": 4_000,
        "total": 20_000,
    }
    assert len(set().union(*(set(ids) for ids in manifest.ids.values()))) == 20_000


def test_content_hash_crossing_splits_is_rejected():
    rows = [
        image("a", "train", "same", "group-a"),
        image("b", "test", "same", "group-b"),
        image("c", "train", "unique", "group-c"),
    ]
    request = SplitRequest(
        mode=SplitMode.INDEPENDENT_TEST_SET,
        train_image_ids=("a", "c"),
        test_image_ids=("b",),
        validation_percent=50,
    )
    with pytest.raises(ValueError, match="content hash leakage"):
        build_split_manifest(rows, request, seed=1)


def test_group_is_never_split_between_roles():
    rows = [
        image("a", "source", "ha", "video-1"),
        image("b", "source", "hb", "video-1"),
        image("c", "source", "hc", "video-2"),
        image("d", "source", "hd", "video-3"),
        image("e", "source", "he", "video-4"),
        image("f", "source", "hf", "video-5"),
    ]
    manifest = build_split_manifest(
        rows,
        SplitRequest(
            mode=SplitMode.RANDOM_TEST_FROM_TRAINING_POOL,
            train_image_ids=("a", "b", "c", "d", "e", "f"),
            experiment_percent=20,
            validation_percent=20,
        ),
        seed=7,
    )
    roles = {
        image_id: role
        for role, image_ids in manifest.ids.items()
        for image_id in image_ids
    }
    assert roles["a"] == roles["b"]


@pytest.mark.parametrize("field,value", [("validation_percent", 0), ("experiment_percent", 100)])
def test_invalid_percentages_are_rejected(field, value):
    values = {
        "mode": SplitMode.RANDOM_TEST_FROM_TRAINING_POOL,
        "train_image_ids": ("a", "b", "c"),
        "experiment_percent": 20,
        "validation_percent": 20,
    }
    values[field] = value
    with pytest.raises(ValueError, match=field):
        SplitRequest(**values)


def test_missing_requested_material_is_rejected_instead_of_expanding_a_dataset():
    rows = [image("a", "shared", "ha", "ga"), image("b", "shared", "hb", "gb")]
    request = SplitRequest(
        mode=SplitMode.RANDOM_TEST_FROM_TRAINING_POOL,
        train_image_ids=("a", "missing"),
        experiment_percent=20,
        validation_percent=20,
    )

    with pytest.raises(ValueError, match="不存在"):
        build_split_manifest(rows, request, seed=7)


def test_train_and_independent_test_material_cannot_overlap():
    with pytest.raises(ValueError, match="不能重复"):
        SplitRequest(
            mode=SplitMode.INDEPENDENT_TEST_SET,
            train_image_ids=("a", "b"),
            test_image_ids=("b",),
            validation_percent=20,
        )


def test_random_test_split_preserves_two_source_groups_for_train_and_validation():
    rows = [
        image("a", "unused", "ha", "ga"),
        image("b", "unused", "hb", "gb"),
        image("c", "unused", "hc", "gc"),
    ]
    manifest = build_split_manifest(
        rows,
        SplitRequest(
            mode=SplitMode.RANDOM_TEST_FROM_TRAINING_POOL,
            train_image_ids=("a", "b", "c"),
            experiment_percent=20,
            validation_percent=20,
        ),
        seed=3,
    )
    assert manifest.counts == {"train": 1, "validation": 1, "test": 1, "total": 3}


def test_unannotated_material_without_boxes_is_rejected():
    rows = [
        image("a", "unused", "ha", "ga"),
        image("b", "unused", "hb", "gb"),
        image("c", "unused", "hc", "gc"),
    ]
    rows[1]["boxes"] = []
    rows[1]["annotation_state"] = "unannotated"
    request = SplitRequest(
        mode=SplitMode.RANDOM_TEST_FROM_TRAINING_POOL,
        train_image_ids=("a", "b", "c"),
        experiment_percent=20,
        validation_percent=20,
    )
    with pytest.raises(ValueError, match="确认负样本"):
        build_split_manifest(rows, request, seed=4)


def test_confirmed_empty_material_is_a_valid_negative_sample():
    rows = [
        image("a", "unused", "ha", "ga"),
        image("b", "unused", "hb", "gb"),
        image("c", "unused", "hc", "gc"),
        image("d", "unused", "hd", "gd"),
        image("e", "unused", "he", "ge"),
        image("negative", "unused", "hn", "gn"),
    ]
    rows[-1]["boxes"] = []
    rows[-1]["annotation_state"] = "confirmed_empty"
    rows[-1]["annotation_scope"] = ["fire"]
    rows[-1]["annotated"] = True
    request = SplitRequest(
        mode=SplitMode.RANDOM_TEST_FROM_TRAINING_POOL,
        train_image_ids=tuple(row["id"] for row in rows),
        experiment_percent=20,
        validation_percent=20,
    )

    manifest = build_split_manifest(rows, request, seed=4)
    assert "negative" in set().union(*(set(ids) for ids in manifest.ids.values()))


def test_legacy_confirmed_empty_without_scope_uses_global_scope_compatibility():
    rows = [
        image("a", "unused", "ha", "ga"),
        image("b", "unused", "hb", "gb"),
        image("c", "unused", "hc", "gc"),
        image("d", "unused", "hd", "gd"),
        image("e", "unused", "he", "ge"),
        image("negative", "unused", "hn", "gn"),
    ]
    rows[-1]["boxes"] = []
    rows[-1]["annotation_state"] = "confirmed_empty"
    rows[-1]["annotated"] = True

    manifest = build_split_manifest(
        rows,
        SplitRequest(
            mode=SplitMode.RANDOM_TEST_FROM_TRAINING_POOL,
            train_image_ids=tuple(row["id"] for row in rows),
            experiment_percent=20,
            validation_percent=20,
        ),
        seed=5,
    )
    assert "negative" in set().union(*(set(ids) for ids in manifest.ids.values()))


def test_reserved_test_components_are_removed_before_fixed_benchmark_training():
    rows = [
        image("benchmark", "test", "same-content", "benchmark-group"),
        image("duplicate-content", "train", "same-content", "other-group"),
        image("same-group", "train", "unique-group-content", "benchmark-group"),
        image("safe", "train", "safe-content", "safe-group"),
    ]

    filtered, excluded = exclude_reserved_test_components(
        rows,
        ("benchmark", "duplicate-content", "same-group", "safe"),
        ("benchmark",),
    )

    assert filtered == ("safe",)
    assert excluded == ("benchmark", "duplicate-content", "same-group")


def test_random_split_refuses_validation_plus_test_consuming_all_training_data():
    with pytest.raises(ValueError, match="之和必须小于 100"):
        SplitRequest(
            mode=SplitMode.RANDOM_TEST_FROM_TRAINING_POOL,
            train_image_ids=tuple(str(i) for i in range(20)),
            experiment_percent=80,
            validation_percent=20,
        )

def test_a_source_group_containing_a_pool_member_stays_in_train():
    """A sibling ordinary image must not leak into Val/Test with its pool negative."""
    rows = [image(f'ordinary-{i}', 'source', f'ordinary-sha-{i}', f'ordinary-group-{i}')
            for i in range(6)]
    # Two ordinary siblings and one pool negative share one source component.
    for i in range(2):
        rows.append(image(f'sibling-{i}', 'source', f'sibling-sha-{i}', 'shared-group'))
    pool = image('pool-shared', 'source', 'pool-sha', 'shared-group')
    pool.update(annotation_state='confirmed_empty', boxes=[])
    rows.append(pool)
    request = SplitRequest(SplitMode.RANDOM_TEST_FROM_TRAINING_POOL,
                           tuple(row['id'] for row in rows), experiment_percent=20,
                           validation_percent=20, train_only_image_ids=('pool-shared',))
    manifest = build_split_manifest(rows, request, seed=7, split_strategy='multilabel_grouped_v2',
                                    required_train_labels=('fire',))
    train, validation, test = (set(manifest.ids[role]) for role in ('train', 'validation', 'test'))
    assert {'pool-shared', 'sibling-0', 'sibling-1'} <= train
    assert not {'sibling-0', 'sibling-1'} & (validation | test)


def test_fixed_zip_train_may_contain_a_formal_pool_negative():
    rows = [image('pos-0', 'source', 'sha-pos-0', 'g-pos-0'),
            image('pos-1', 'source', 'sha-pos-1', 'g-pos-1'),
            image('pos-2', 'source', 'sha-pos-2', 'g-pos-2')]
    negative = image('pool-0', 'source', 'sha-pool-0', 'g-pool-0')
    negative.update(annotation_state='pending_review', annotated=False, boxes=[])
    rows.append(negative)
    request = SplitRequest(SplitMode.FIXED_ZIP_TRAIN_VAL_TEST,
                           ('pos-0', 'pool-0'), validation_image_ids=('pos-1',),
                           test_image_ids=('pos-2',), validation_percent=None,
                           train_only_image_ids=('pool-0',))
    manifest = build_split_manifest(rows, request, seed=7)
    assert 'pool-0' in manifest.ids['train']
    assert 'pool-0' not in manifest.ids['validation'] + manifest.ids['test']
    # A pool member placed in Val/Test is refused by the creation gate, which owns
    # the independent membership query; the fixed manifest itself never moves it.
    # The fixed Train already carried the negative, so it must appear exactly once.
    assert manifest.ids['train'] == ('pool-0', 'pos-0')
    for role_ids in manifest.ids.values():
        assert len(role_ids) == len(set(role_ids))
    assert manifest.counts == {'train': 2, 'validation': 1, 'test': 1, 'total': 4}


def test_grouped_holdout_recovery_keeps_a_train_only_component_in_train():
    """The real recovery fallback must honour permanent Train residents."""
    from platform_core.training_splits import (
        _component_keys, _recover_feasible_grouped_holdouts,
    )

    rows = [image(f'pos-{index}', 'source', f'sha-{index}', f'g-{index}')
            for index in range(4)]
    # The pool negative shares a source component with one ordinary sibling.
    sibling = image('sibling', 'source', 'sha-sibling', 'g-pool')
    pool = image('pool', 'source', 'sha-pool', 'g-pool')
    pool.update(annotation_state='confirmed_empty', annotated=False, boxes=[])
    rows.extend([sibling, pool])
    keys = _component_keys(rows)
    train_only = {keys['pool']}

    train, validation, test = _recover_feasible_grouped_holdouts(
        rows, keys, test_percent=25, validation_percent=25, seed=3,
        forbidden_test_components=set(), train_only_components=train_only,
    )
    train_ids = {row['id'] for row in train}
    holdout_ids = {row['id'] for row in (*validation, *test)}
    assert {'pool', 'sibling'} <= train_ids
    assert not {'pool', 'sibling'} & holdout_ids
    # Percentages are computed on the ordinary scope (4 rows), not on the pinned one.
    assert len(validation) == 1 and len(test) == 1


def test_deduplicated_pool_content_keeps_train_only_on_the_surviving_identity():
    """A dropped duplicate must never launder the Train-only pool constraint."""
    rows = [image(f'ordinary-{index}', 'source', f'ordinary-sha-{index}',
                  f'ordinary-group-{index}') for index in range(6)]
    shared_sha = 'shared-content-sha'
    ordinary_dup = image('ordinary-dup', 'source', shared_sha, 'dup-group')
    pool_dup = image('pool-dup', 'source', shared_sha, 'dup-group')
    # De-duplication only merges rows whose original GT is identical. The survivor
    # is the ordinary id (it is requested first) and it inherits the pool member's
    # Train-only constraint, so the shared content can never reach Val/Test.
    rows.extend([ordinary_dup, pool_dup])
    request = SplitRequest(
        SplitMode.RANDOM_TEST_FROM_TRAINING_POOL,
        tuple(row['id'] for row in rows), experiment_percent=20,
        validation_percent=20, train_only_image_ids=('pool-dup',))
    for seed in range(10):
        manifest = build_split_manifest(
            rows, request, seed=seed, split_strategy='multilabel_grouped_v2',
            required_train_labels=('fire',))
        assert 'pool-dup' not in manifest.ids['validation'] + manifest.ids['test']
        assert 'pool-dup' not in manifest.ids['train']
        assert 'ordinary-dup' in manifest.ids['train'], manifest.ids
        assert manifest.counts['total'] == 7
        for role_ids in manifest.ids.values():
            assert len(role_ids) == len(set(role_ids))