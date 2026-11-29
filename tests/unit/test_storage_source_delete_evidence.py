from types import SimpleNamespace
import sqlite3

import pytest

from platform_core.storage_source_delete_evidence import (
    DeleteEvidenceError,
    model_artifact_reference_counter,
)


def _artifact_db(root, project_id, rows):
    path = root / project_id / "model_artifacts" / "artifacts.sqlite3"
    path.parent.mkdir(parents=True)
    database = sqlite3.connect(path)
    database.execute(
        "CREATE TABLE model_artifacts (artifact_id TEXT PRIMARY KEY, storage_source_id TEXT)"
    )
    database.executemany(
        "INSERT INTO model_artifacts VALUES (?,?)",
        [(f"{project_id}-{index}", source) for index, source in enumerate(rows)],
    )
    database.commit()
    database.close()


def test_artifact_reference_counter_is_read_only_and_scope_bounded(tmp_path):
    _artifact_db(tmp_path, "p1", ["src-a", "src-a", "src-b"])
    _artifact_db(tmp_path, "p2", ["src-a"])
    counter = model_artifact_reference_counter(tmp_path, ["p1", "p2"])
    assert counter(SimpleNamespace(id="src-a")) == 3
    assert counter(SimpleNamespace(id="src-b")) == 1
    assert counter(SimpleNamespace(id="missing")) == 0


def test_artifact_reference_counter_fails_closed_without_schema(tmp_path):
    path = tmp_path / "p1" / "model_artifacts" / "artifacts.sqlite3"
    path.parent.mkdir(parents=True)
    sqlite3.connect(path).close()
    counter = model_artifact_reference_counter(tmp_path, ["p1"])
    with pytest.raises(DeleteEvidenceError) as error:
        counter(SimpleNamespace(id="src-a"))
    assert error.value.code == "STORAGE_SOURCE_DELETE_EVIDENCE_OWNER_UNAVAILABLE"
