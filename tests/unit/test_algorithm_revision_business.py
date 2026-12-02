"""Work package B: the per-algorithm revision is written by real business calls.

``algorithm_revision`` is the CAS basis a retirement plan names. It is only
useful if the actual repository methods move it in the same transaction as the
business change, per algorithm, and never from caller-supplied payload.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from platform_core.algorithm_sql_store import AlgorithmSqlStore


def _store(tmp_path: Path, project: str = "p1") -> AlgorithmSqlStore:
    directory = tmp_path / "projects" / project
    directory.mkdir(parents=True)
    json_path = directory / "algorithms.json"
    json_path.write_text("[]", encoding="utf-8")
    store = AlgorithmSqlStore(json_path)
    store.ensure_ready()
    return store


def _revision(store: AlgorithmSqlStore, algorithm_id: str) -> int:
    return store.algorithm_revision(algorithm_id)


def test_archiving_a_version_moves_only_that_algorithms_revision(tmp_path: Path):
    store = _store(tmp_path)
    store.create_algorithm({"id": "a1", "name": "A1", "algorithm_type": "yolo"})
    store.create_algorithm({"id": "a2", "name": "A2", "algorithm_type": "yolo"})
    # A created algorithm starts at the honest initial revision 0.
    assert _revision(store, "a1") == 0
    assert _revision(store, "a2") == 0

    store.attach_version("a1", {"id": "v1", "version_name": "v1", "version_no": "1.0.0"})
    assert _revision(store, "a1") == 1
    assert _revision(store, "a2") == 0, "another algorithm must not move"

    store.attach_version("a1", {"id": "v2", "version_name": "v2"})
    assert _revision(store, "a1") == 2

    # The idempotent duplicate-training path returns without a write.
    store.attach_version("a1", {"id": "v2-bis", "version_name": "v2", "task_id": "t1"})
    store.attach_version("a1", {"id": "v2-bis2", "version_name": "v2", "task_id": "t1"})
    assert _revision(store, "a1") == 3


def test_version_patch_moves_the_revision_only_for_a_business_change(tmp_path: Path):
    store = _store(tmp_path)
    store.create_algorithm({"id": "a1", "name": "A1", "algorithm_type": "yolo"})
    store.attach_version("a1", {"id": "v1", "version_name": "v1", "version_no": "1.0.0"})
    assert _revision(store, "a1") == 1

    store.patch_version("a1", "v1", {}, now="2026-12-02T00:00:00+00:00")
    assert _revision(store, "a1") == 1, "an empty patch is not a business change"

    store.patch_version(
        "a1", "v1", {"map50": 0.5}, now="2026-12-02T00:00:01+00:00",
    )
    assert _revision(store, "a1") == 2

    # Re-applying the same value only moves updated_at.
    store.patch_version(
        "a1", "v1", {"map50": 0.5}, now="2026-12-02T00:00:02+00:00",
    )
    assert _revision(store, "a1") == 2


def test_algorithm_patch_moves_the_revision_only_for_a_business_change(tmp_path: Path):
    store = _store(tmp_path)
    store.create_algorithm({"id": "a1", "name": "A1", "algorithm_type": "yolo"})

    store.patch_algorithm("a1", {"remark": "first"})
    assert _revision(store, "a1") == 1
    store.patch_algorithm("a1", {"remark": "first"})
    assert _revision(store, "a1") == 1, "a no-op patch must not move the revision"
    store.patch_algorithm("a1", {"name": "A1 renamed"})
    assert _revision(store, "a1") == 2


def test_failed_write_rolls_back_the_data_and_the_revision(tmp_path: Path, monkeypatch):
    store = _store(tmp_path)
    store.create_algorithm({"id": "a1", "name": "A1", "algorithm_type": "yolo"})
    real_bump = store._bump_algorithm_revision

    def fail_after_the_revision_moved(connection, algorithm_id):
        real_bump(connection, algorithm_id)
        raise RuntimeError("simulated failure inside the write transaction")

    monkeypatch.setattr(store, "_bump_algorithm_revision", fail_after_the_revision_moved)
    with pytest.raises(RuntimeError):
        store.attach_version("a1", {"id": "v1", "version_name": "v1", "version_no": "1.0.0"})

    assert store.read_one("a1")["versions"] == []
    assert _revision(store, "a1") == 0


def test_revisions_are_isolated_per_project(tmp_path: Path):
    left = _store(tmp_path, "p-left")
    right = _store(tmp_path, "p-right")
    for store in (left, right):
        store.create_algorithm({"id": "shared", "name": "Shared", "algorithm_type": "yolo"})

    left.attach_version("shared", {"id": "v1", "version_name": "v1"})
    assert _revision(left, "shared") == 1
    assert _revision(right, "shared") == 0, "a project is an isolation boundary"


def test_replace_all_preserves_revisions_and_moves_changed_rows(tmp_path: Path):
    store = _store(tmp_path)
    store.create_algorithm({"id": "a1", "name": "A1", "algorithm_type": "yolo"})
    store.attach_version("a1", {"id": "v1", "version_name": "v1", "version_no": "1.0.0"})
    assert _revision(store, "a1") == 1

    unchanged = store.read_all()
    store.replace_all(unchanged)
    assert _revision(store, "a1") == 1, "a bulk replacement must not reset the revision"

    changed = store.read_all()
    changed[0]["name"] = "A1 renamed"
    store.replace_all(changed)
    assert _revision(store, "a1") == 2, "changed content must move forward"


def test_client_payload_cannot_set_the_authoritative_revision(tmp_path: Path):
    store = _store(tmp_path)
    store.create_algorithm({
        "id": "a1", "name": "A1", "algorithm_type": "yolo",
        "algorithm_revision": 97,
    })
    assert _revision(store, "a1") == 0
    assert "algorithm_revision" not in store.read_one("a1")

    store.patch_algorithm("a1", {"algorithm_revision": 98})
    assert _revision(store, "a1") == 0
    assert "algorithm_revision" not in store.read_one("a1")
    with sqlite3.connect(store.db_path) as connection:
        stored = connection.execute(
            "SELECT algorithm_revision, payload_json FROM algorithms WHERE id='a1'"
        ).fetchone()
    assert stored[0] == 0
    assert "algorithm_revision" not in stored[1]


def test_attach_if_current_rollback_and_delete_move_the_revision(tmp_path: Path):
    store = _store(tmp_path)
    store.create_algorithm({"id": "a1", "name": "A1", "algorithm_type": "yolo"})
    store.attach_version("a1", {"id": "v1", "version_name": "v1", "version_no": "1.0.0"})
    assert _revision(store, "a1") == 1

    store.attach_version_if_current(
        "a1", {"id": "v2", "version_name": "v2", "version_no": "2.0.0"},
        expected_current_version_id="v1",
    )
    assert _revision(store, "a1") == 2

    store.rollback_version(
        "a1", "v1",
        expected_current_version_id="v2",
        operation={"id": "op-1", "action": "rollback"},
        now="2026-12-02T00:00:00+00:00",
        delete_current_version=True,
    )
    assert _revision(store, "a1") == 3

    store.attach_version(
        "a1", {"id": "v3", "version_name": "v3", "version_no": "3.0.0"},
        make_current=False,
    )
    assert _revision(store, "a1") == 4
    store.delete_version_with_operation(
        "a1", "v3",
        expected_current_version_id="v1",
        operation={"id": "op-2", "action": "delete"},
        now="2026-12-02T00:00:01+00:00",
    )
    assert _revision(store, "a1") == 5


def test_external_sync_moves_only_changed_algorithms(tmp_path: Path):
    store = _store(tmp_path)
    incoming = {
        "product-1": {
            "id": "external-product-1",
            "name": "External",
            "source_type": "EXTERNAL",
            "provider_type": "CHANG_LIAN",
            "external_product_id": "product-1",
            "external_active": True,
            "master_data_readonly": True,
            "versions": [],
            "external_analyses": [],
        }
    }
    first = store.sync_external_algorithms(
        incoming, provider="CHANG_LIAN", synced_at="2026-12-02T00:00:00Z",
    )
    assert first["added"] == 1
    assert _revision(store, "external-product-1") == 0

    second = store.sync_external_algorithms(
        incoming, provider="CHANG_LIAN", synced_at="2026-12-02T00:01:00Z",
    )
    assert second["unchanged"] == 1
    assert _revision(store, "external-product-1") == 0, (
        "observation metadata alone is not a business change"
    )

    changed = {**incoming, "product-1": {**incoming["product-1"], "name": "External v2"}}
    third = store.sync_external_algorithms(
        changed, provider="CHANG_LIAN", synced_at="2026-12-02T00:02:00Z",
    )
    assert third["updated"] == 1
    assert _revision(store, "external-product-1") == 1
