"""Backup/restore readiness: a V3 snapshot round-trips into an empty SQLite store."""
from __future__ import annotations

import json
import sqlite3

import pytest

from platform_core.algorithm_migration import (
    content_digest,
    export_source_snapshot_v3,
    restore_source_snapshot,
)
from platform_core.algorithm_sql_store import AlgorithmSqlStore
from platform_core.version_retirement_store import RetirementStore, upsert_tombstone


def _populated_store(root):
    store = AlgorithmSqlStore(root / "algorithms.json")
    store.ensure_ready()
    store.create_algorithm({"id": "a1", "name": "A1", "algorithm_type": "yolo_ultralytics"})
    store.attach_version("a1", {"id": "v1", "version_name": "V1", "version_no": "1.0.0"})
    retirement = RetirementStore(store.db_path)
    retirement.ensure_ready()
    retirement.request_operation(
        project_id=store.project_id, algorithm_id="a1", action="rollback",
        retirement_version_id="v1", target_version_id="", expected_current_version_id="v1",
        request_fingerprint="fp-restore", plan={"preflight_digest": "a" * 64}, operation_id="op-restore",
    )
    retirement.reserve(
        project_id=store.project_id, algorithm_id="a1", writer="training",
        kind="archive", steps=["versions"], owner="w1",
    )
    with sqlite3.connect(store.db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        upsert_tombstone(
            connection, project_id=store.project_id, algorithm_id="a1", version_id="v1",
            state="RETIRING", operation_id="op-restore", now="2026-12-02T00:00:00+00:00",
        )
        connection.commit()
    return store


def test_a_v3_snapshot_restores_into_a_fresh_store(tmp_path):
    source = _populated_store(tmp_path / "source")
    snapshot = export_source_snapshot_v3(source.db_path, source.project_id)
    assert snapshot["contract_version"] == "w5-algorithm-shadow-v3"
    assert snapshot["retirement_capability"] == "PRESENT"
    assert all("token" not in row for row in snapshot["tables"]["retirement_reservations"])

    target = AlgorithmSqlStore(tmp_path / "target" / "algorithms.json")
    target.ensure_ready()
    result = restore_source_snapshot(
        target.db_path, source.project_id, snapshot,
        assessment={"allowed": True, "blocking": [],
                    "restore_content_digest": content_digest(snapshot)},
        confirmed=True,
    )
    assert result["restored"] is True and result["verified"] is True

    restored = export_source_snapshot_v3(target.db_path, source.project_id)
    assert content_digest(restored) == content_digest(snapshot)
    tombstones = restored["tables"]["retirement_tombstones"]
    assert [(row["algorithm_id"], row["version_id"], row["state"]) for row in tombstones] == [
        ("a1", "v1", "RETIRING"),
    ]
    # The reservation survived without its live fencing capability.
    reservations = restored["tables"]["retirement_reservations"]
    assert len(reservations) == 1
    with sqlite3.connect(target.db_path) as connection:
        token = connection.execute("SELECT token FROM mutation_reservations").fetchone()[0]
    assert token and token not in json.dumps(snapshot)


def test_restore_refuses_a_tampered_snapshot(tmp_path):
    from platform_core.algorithm_shadow import AlgorithmShadowError

    source = _populated_store(tmp_path / "source")
    snapshot = export_source_snapshot_v3(source.db_path, source.project_id)
    target = AlgorithmSqlStore(tmp_path / "target" / "algorithms.json")
    target.ensure_ready()
    tampered = {**snapshot, "algorithm_revision": snapshot["algorithm_revision"] + 1}
    with pytest.raises(AlgorithmShadowError) as changed:
        restore_source_snapshot(
            target.db_path, source.project_id, tampered,
            assessment={"allowed": True, "blocking": [],
                        "restore_content_digest": content_digest(snapshot)},
            confirmed=True,
        )
    assert changed.value.code == "ALGORITHM_SHADOW_CONTENT_DIGEST_INVALID"
