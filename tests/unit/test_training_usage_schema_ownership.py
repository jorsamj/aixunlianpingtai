"""Schema ownership: initialization must persist; damage must still block."""
from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

from platform_core.training_material_usage import (
    SCHEMA_STATEMENTS,
    TrainingMaterialUsage,
)


def _path(tmp_path):
    return tmp_path / "tasks.sqlite3"


def _fresh_database(path) -> None:
    """A real task database without any usage projection yet."""
    with closing(sqlite3.connect(str(path))) as connection:
        connection.execute(
            "CREATE TABLE tasks (task_id TEXT PRIMARY KEY, project_id TEXT, kind TEXT)"
        )
        connection.commit()


def _structures(path) -> dict[str, list[str]]:
    with closing(sqlite3.connect(str(path))) as connection:
        tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        indexes = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
        triggers = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='trigger'").fetchall()}
        meta = connection.execute(
            "SELECT revision FROM training_usage_meta WHERE id=1").fetchone()
        marker = connection.execute(
            "SELECT version FROM training_usage_token_schema").fetchone()
    return {"tables": sorted(tables), "indexes": sorted(indexes),
            "triggers": sorted(triggers), "meta": meta, "marker": marker}


def test_initialize_admission_index_persists_the_projection(tmp_path):
    path = _path(tmp_path)
    _fresh_database(path)
    usage = TrainingMaterialUsage(path)
    probe = usage.ensure_admission_index("p", "a")
    assert probe["index_health"] == "healthy"

    # A fresh connection must see the committed schema, metadata and triggers.
    reopened = _structures(path)
    assert "training_material_usage" in reopened["tables"]
    assert reopened["tables"] and {"training_usage_meta", "training_usage_token_schema"} <= set(reopened["tables"])
    assert "training_usage_scope" in reopened["indexes"]
    assert "usage_insert_revision" in reopened["triggers"]
    assert reopened["meta"] is not None and reopened["marker"] is not None

    # Re-opening the owner reports a healthy index without re-initializing.
    assert TrainingMaterialUsage(path).ensure_admission_index("p", "a")["index_health"] == "healthy"


def test_an_existing_projection_is_not_reinitialized(tmp_path):
    path = _path(tmp_path)
    _fresh_database(path)
    usage = TrainingMaterialUsage(path)
    usage.ensure_admission_index("p", "a")
    usage.record_selected("p", "a", "train-1", {"snapshot_id": "s1", "images": [
        {"image_id": "m1", "role": "train", "content_sha256": "a" * 64,
         "annotation_hash": "b" * 64}]}, enforce_isolation=True)
    # A second admission keeps the recorded evidence untouched.
    usage.ensure_admission_index("p", "a")
    index = usage.query_index("p", "a")
    assert [row["task_id"] for row in index["records"]] == ["train-1"]


def test_a_damaged_projection_still_blocks_admission(tmp_path):
    path = _path(tmp_path)
    _fresh_database(path)
    usage = TrainingMaterialUsage(path)
    usage.ensure_admission_index("p", "a")
    # Damage the projection after initialization: the owner must refuse, not repair.
    with closing(sqlite3.connect(str(path))) as connection:
        connection.execute("DROP TABLE training_usage_token_schema")
        connection.commit()
    with pytest.raises(ValueError) as blocked:
        TrainingMaterialUsage(path).ensure_admission_index("p", "a")
    assert "TRAINING_HISTORY_INDEX_UNAVAILABLE" in str(blocked.value)
    assert "healthy" not in str(blocked.value)


def test_the_statement_tuple_has_no_implicit_commit():
    """The schema must stay executable one statement at a time."""
    assert SCHEMA_STATEMENTS
    assert all("executescript" not in statement for statement in SCHEMA_STATEMENTS)
