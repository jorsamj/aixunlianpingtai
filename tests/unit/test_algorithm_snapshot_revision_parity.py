"""G0-R: one snapshot row shape for SQLite and PostgreSQL, and the D4 revision.

The SQLite authority gained ``algorithms.algorithm_revision`` with the retirement
schema, but the PostgreSQL export (and the reverse-restore projection) still used
the old column set. A project at the *same* revision then produced two different
content digests, which the migration correctly refused as
``ALGORITHM_MIGRATION_DIGEST_CONFLICT``. These contracts pin the single row shape
and the versioned compatibility rule for documents captured before the column.
"""
from __future__ import annotations

import copy
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from platform_core.algorithm_migration import (
    _aligned_target,
    _digest,
    asserts_algorithm_revisions,
    build_report,
    content_digest,
    export_source_snapshot_v2,
    normalized_tables,
)
from platform_core.algorithm_postgres_store import SNAPSHOT_ALGORITHM_COLUMNS
from platform_core.algorithm_shadow import (
    AlgorithmShadowError,
    _snapshot_body,
    export_snapshot_from_path,
    validate_snapshot,
)
from platform_core.algorithm_sql_store import AlgorithmSqlStore


def _store(tmp_path: Path) -> AlgorithmSqlStore:
    store = AlgorithmSqlStore(tmp_path / "algorithms.json")
    store.ensure_ready()
    return store


def _aliases(columns: str) -> set[str]:
    names: set[str] = set()
    for part in columns.split(","):
        part = part.strip()
        if " AS " in part:
            names.add(part.split(" AS ")[-1].strip())
        else:
            names.add(part.split("::")[0].strip())
    return names


def _snapshot(tmp_path: Path) -> dict:
    store = _store(tmp_path)
    store.create_algorithm({"id": "a1", "name": "A1", "algorithm_type": "yolo_ultralytics"})
    store.attach_version("a1", {"id": "v1", "version_name": "v1"})
    return export_source_snapshot_v2(store.db_path, store.project_id)


def _without_revisions(snapshot: dict) -> dict:
    """A document captured before the per-algorithm column existed."""
    tables = {
        name: [
            {key: value for key, value in row.items() if key != "algorithm_revision"}
            for row in rows
        ]
        for name, rows in snapshot["tables"].items()
    }
    body = _snapshot_body(
        str(snapshot["project_id"]), int(snapshot["algorithm_revision"]), tables,
        contract_version=str(snapshot["contract_version"]),
        schema_version=int(snapshot["schema_version"]),
        cleanup_capability=snapshot.get("cleanup_capability"),
    )
    body["snapshot_digest"] = _digest(body)
    body["captured_at"] = str(snapshot["captured_at"])
    return body


def test_snapshot_row_shapes_match_the_postgres_export(tmp_path):
    snapshot = _snapshot(tmp_path)
    exported = set(snapshot["tables"]["algorithms"][0])
    expected = _aliases(SNAPSHOT_ALGORITHM_COLUMNS)
    assert exported == expected, {
        "only_in_sqlite": sorted(exported - expected),
        "only_in_postgres": sorted(expected - exported),
    }


def test_algorithm_revision_is_part_of_the_snapshot_content(tmp_path):
    snapshot = _snapshot(tmp_path)
    row = snapshot["tables"]["algorithms"][0]
    assert row["algorithm_revision"] == 1, "the archived version moved the revision"
    assert asserts_algorithm_revisions(normalized_tables(snapshot)) is True

    bumped_tables = copy.deepcopy(snapshot["tables"])
    bumped_tables["algorithms"][0]["algorithm_revision"] = 2
    bumped = {**snapshot, "tables": bumped_tables}
    # The revision is business state, not decoration: it changes the digest.
    assert content_digest(bumped) != content_digest(snapshot)
    # The same content exported twice is stable.
    assert content_digest(copy.deepcopy(snapshot)) == content_digest(snapshot)


def test_legacy_snapshot_only_compares_the_initial_revision(tmp_path):
    directory = tmp_path / "projects" / "p-legacy"
    directory.mkdir(parents=True)
    store = AlgorithmSqlStore(directory / "algorithms.json")
    store.ensure_ready()
    # No version is archived, so the only revision a legacy document can imply
    # (0) is exactly the state on the target.
    store.create_algorithm({"id": "a1", "name": "A1", "algorithm_type": "yolo_ultralytics"})
    snapshot = export_source_snapshot_v2(store.db_path, store.project_id)
    assert snapshot["tables"]["algorithms"][0]["algorithm_revision"] == 0

    legacy = _without_revisions(snapshot)
    assert asserts_algorithm_revisions(normalized_tables(legacy)) is False

    report = build_report(
        legacy, copy.deepcopy(snapshot), schema=None,
        target_v2_evidence=True, target_v2_completion=True,
    )
    assert report["checks"]["content_digest"]["ok"] is True
    assert report["checks"]["algorithm_revision_evidence"]["ok"] is True
    assert report["verdict"] == "OK"

    bumped = copy.deepcopy(snapshot)
    bumped["tables"]["algorithms"][0]["algorithm_revision"] = 1
    report = build_report(
        legacy, bumped, schema=None,
        target_v2_evidence=True, target_v2_completion=True,
    )
    assert report["checks"]["algorithm_revision_evidence"]["ok"] is False
    assert "algorithm_revision_evidence" in report["blocking_findings"]
    assert report["verdict"] == "MISMATCH"

    _aligned, unsupported = _aligned_target(bumped, False)
    assert unsupported == ["a1"]


def test_snapshot_export_refuses_unlisted_retirement_state(tmp_path):
    store = _store(tmp_path)
    store.create_algorithm({"id": "a1", "name": "A1", "algorithm_type": "yolo_ultralytics"})
    with closing(sqlite3.connect(str(store.db_path))) as connection:
        connection.execute(
            "INSERT INTO mutation_reservations(reservation_id,project_id,algorithm_id,"
            "writer,kind,owner,token,state,steps_json,evidence_json,expires_at,"
            "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "r1", store.project_id, "a1", "training", "archive", "worker-1", "t1",
                "ACTIVE", "[]", "{}", "2026-12-02T00:00:00+00:00",
                "2026-12-02T00:00:00+00:00", "2026-12-02T00:00:00+00:00",
            ),
        )
        connection.commit()

    with pytest.raises(AlgorithmShadowError) as failure:
        export_source_snapshot_v2(store.db_path, store.project_id)
    assert failure.value.code == "ALGORITHM_SHADOW_RETIREMENT_DOMAIN_UNSUPPORTED"
    assert failure.value.detail == "mutation_reservations"

def test_v3_snapshot_carries_the_retirement_domain(tmp_path):
    from platform_core.version_retirement_store import RetirementStore, upsert_tombstone

    store = _store(tmp_path)
    store.create_algorithm({"id": "a1", "name": "A1", "algorithm_type": "yolo_ultralytics"})
    store.attach_version("a1", {"id": "v1", "version_name": "v1", "version_no": "1.0.0"})
    retirement = RetirementStore(store.db_path)
    retirement.ensure_ready()
    operation = retirement.request_operation(
        project_id=store.project_id, algorithm_id="a1", action="rollback",
        retirement_version_id="v1", target_version_id="",
        expected_current_version_id="v1", request_fingerprint="fp-1",
        plan={"preflight_digest": "a" * 64}, operation_id="op-1",
    )
    retirement.reserve(
        project_id=store.project_id, algorithm_id="a1", writer="training",
        kind="archive", steps=["versions"], owner="w1",
    )
    with sqlite3.connect(store.db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        upsert_tombstone(
            connection, project_id=store.project_id, algorithm_id="a1",
            version_id="v1", state="RETIRING",
            operation_id=operation["operation_id"],
            now="2026-12-02T00:00:00+00:00",
        )
        connection.commit()

    # The V2 contract cannot carry retirement evidence and still refuses.
    with pytest.raises(AlgorithmShadowError):
        export_source_snapshot_v2(store.db_path, store.project_id)

    snapshot = export_snapshot_from_path(
        store.db_path, store.project_id,
        include_cleanup=True, include_retirement=True,
    )
    validated = validate_snapshot(snapshot)
    assert validated["contract_version"] == "w5-algorithm-shadow-v3"
    assert validated["schema_version"] == 3
    assert validated["retirement_capability"] == "PRESENT"
    assert {
        "retirement_operations", "retirement_reservations", "retirement_tombstones",
    } <= set(validated["tables"])
    assert validated["tables"]["retirement_tombstones"][0]["version_id"] == "v1"
