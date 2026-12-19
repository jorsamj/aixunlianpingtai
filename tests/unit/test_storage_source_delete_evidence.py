from types import SimpleNamespace
import sqlite3

import pytest

from platform_core.storage_source_delete_evidence import (
    DeleteEvidenceError,
    collect_delete_evidence,
    collect_reference_evidence,
    model_artifact_reference_counter,
    retirement_manifest_probe,
)
from platform_core.storage.source_repository import StorageSource, storage_source_config_digest


def _artifact_db(root, rows):
    path = root / "model_artifacts" / "artifacts.sqlite3"
    path.parent.mkdir(parents=True)
    database = sqlite3.connect(path)
    database.execute(
        "CREATE TABLE model_artifacts (artifact_id TEXT PRIMARY KEY, storage_source_id TEXT)"
    )
    database.executemany(
        "INSERT INTO model_artifacts VALUES (?,?)",
        [(f"artifact-{index}", source) for index, source in enumerate(rows)],
    )
    database.commit()
    database.close()


def test_artifact_reference_counter_is_read_only_and_scope_bounded(tmp_path):
    _artifact_db(tmp_path, ["src-a", "src-a", "src-b", "src-a"])
    counter = model_artifact_reference_counter(tmp_path, ["p1", "p2"])
    assert counter(SimpleNamespace(id="src-a")) == 3
    assert counter(SimpleNamespace(id="src-b")) == 1
    assert counter(SimpleNamespace(id="missing")) == 0


def test_artifact_reference_counter_fails_closed_without_schema(tmp_path):
    path = tmp_path / "model_artifacts" / "artifacts.sqlite3"
    path.parent.mkdir(parents=True)
    sqlite3.connect(path).close()
    counter = model_artifact_reference_counter(tmp_path)
    with pytest.raises(DeleteEvidenceError) as error:
        counter(SimpleNamespace(id="src-a"))
    assert error.value.code == "STORAGE_SOURCE_DELETE_EVIDENCE_OWNER_UNAVAILABLE"


def test_collect_delete_evidence_uses_default_artifact_collector(tmp_path):
    _artifact_db(tmp_path, ["src-a", "src-a"])
    source = StorageSource(id="src-a", name="source", type="local", config={}, runtime_revision=3)
    evidence = collect_delete_evidence(
        source,
        projects_root=tmp_path,
        project_ids=["p1"],
        material_count=lambda _project, _source: 0,
        physical_retirement_probe=lambda source: {"status": "RETIRED", "source_id": source.id, "config_digest": storage_source_config_digest(source), "object_count": 0, "proof": "digest", "evidence_class": "TRUSTED_PHYSICAL_PROBE"},
    )
    assert evidence["material_references"] == 0
    assert evidence["artifact_references"] == 2
    assert evidence["physical_retirement"]["status"] == "RETIRED"


def test_reference_evidence_combines_material_and_artifact_counts(tmp_path):
    _artifact_db(tmp_path, ["src-a"])
    source = StorageSource(id="src-a", name="source", type="local", config={}, runtime_revision=1)
    evidence = collect_reference_evidence(
        source,
        projects_root=tmp_path,
        project_ids=["p1"],
        material_count=lambda _project, _source: 5,
    )
    assert evidence == {"material_references": 5, "artifact_references": 1, "publication_references": 0}


def test_retirement_proof_must_match_source_identity(tmp_path):
    from platform_core.storage_source_delete_evidence import validate_physical_retirement
    source = StorageSource(id="src-a", name="source", type="local", config={}, runtime_revision=1)
    with pytest.raises(DeleteEvidenceError):
        validate_physical_retirement(source, {
            "status": "RETIRED", "source_id": "other",
            "config_digest": storage_source_config_digest(source),
            "object_count": 0, "proof": "digest",
        })
    with pytest.raises(DeleteEvidenceError):
        validate_physical_retirement(source, {
            "status": "RETIRED", "source_id": "src-a",
            "config_digest": storage_source_config_digest(source),
            "object_count": 3, "proof": "digest",
        })


def test_publication_assets_are_counted_for_storage_source(tmp_path):
    from platform_core.storage_source_delete_evidence import external_publication_reference_counter
    database_path = tmp_path / "external_algorithm_publish" / "publications.sqlite3"
    database_path.parent.mkdir(parents=True)
    database = sqlite3.connect(database_path)
    database.execute("CREATE TABLE external_model_artifacts (artifact_id TEXT PRIMARY KEY, storage_source_id TEXT)")
    database.executemany("INSERT INTO external_model_artifacts VALUES (?,?)", [("a", "src-a"), ("b", "src-a"), ("c", "src-b")])
    database.commit()
    database.close()
    counter = external_publication_reference_counter(tmp_path)
    assert counter(SimpleNamespace(id="src-a")) == 2
    assert counter(SimpleNamespace(id="missing")) == 0


def test_retirement_manifest_probe_requires_every_object_retired():
    source = StorageSource(id="src-a", name="source", type="local", config={}, runtime_revision=1)
    manifest = {
        "source_id": "src-a",
        "config_digest": storage_source_config_digest(source),
        "objects": [
            {"object_key": "a/1", "status": "RETIRED"},
            {"object_key": "a/2", "status": "RETIRED"},
        ],
    }
    proof = retirement_manifest_probe(source, manifest)
    assert proof["status"] == "DECLARED_RETIRED"
    assert proof["evidence_class"] == "OPERATOR_DECLARATION"
    assert proof["trusted"] is False
    assert proof["object_count"] == 2
    assert proof["declared_objects"] == 2
    assert len(proof["proof"]) == 64
    assert retirement_manifest_probe(source, manifest)["proof"] == proof["proof"]
    with pytest.raises(DeleteEvidenceError):
        retirement_manifest_probe(source, {**manifest, "objects": [{"object_key": "a/1", "status": "PRESENT"}]})
    with pytest.raises(DeleteEvidenceError):
        retirement_manifest_probe(source, {**manifest, "source_id": "other"})


def test_publication_counter_fails_closed_without_schema(tmp_path):
    from platform_core.storage_source_delete_evidence import external_publication_reference_counter
    database_path = tmp_path / "external_algorithm_publish" / "publications.sqlite3"
    database_path.parent.mkdir(parents=True)
    sqlite3.connect(database_path).close()
    counter = external_publication_reference_counter(tmp_path)
    with pytest.raises(DeleteEvidenceError) as error:
        counter(SimpleNamespace(id="src-a"))
    assert error.value.code == "STORAGE_SOURCE_DELETE_EVIDENCE_OWNER_UNAVAILABLE"


def test_operator_manifest_is_never_accepted_as_physical_retirement():
    from platform_core.storage_source_delete_evidence import validate_physical_retirement
    source = StorageSource(id="src-a", name="source", type="local", config={}, runtime_revision=1)
    proof = retirement_manifest_probe(source, {
        "source_id": "src-a",
        "config_digest": storage_source_config_digest(source),
        "objects": [],
    })
    with pytest.raises(DeleteEvidenceError) as error:
        validate_physical_retirement(source, proof)
    assert error.value.code == "STORAGE_SOURCE_DELETE_RETIREMENT_UNPROVEN"


def test_initialized_owner_without_database_fails_closed(tmp_path):
    from platform_core.storage_source_delete_evidence import collect_reference_evidence
    from platform_core.storage_source_delete_evidence import model_artifact_reference_counter
    from platform_core.storage_source_delete_evidence import external_publication_reference_counter
    source = StorageSource(id="src-a", name="source", type="local", config={}, runtime_revision=1)
    project = tmp_path / "projects" / "p1"
    project.mkdir(parents=True)
    (project / "meta.json").write_text("{}", encoding="utf-8")
    with pytest.raises(DeleteEvidenceError) as material:
        collect_reference_evidence(source, projects_root=tmp_path / "projects")
    assert material.value.code == "STORAGE_SOURCE_DELETE_EVIDENCE_OWNER_UNAVAILABLE"
    (tmp_path / "model_artifacts").mkdir()
    with pytest.raises(DeleteEvidenceError):
        model_artifact_reference_counter(tmp_path)(source)
    (tmp_path / "external_algorithm_publish").mkdir()
    with pytest.raises(DeleteEvidenceError):
        external_publication_reference_counter(tmp_path)(source)


def test_absent_owner_stores_are_explicit_zero_only_before_initialization(tmp_path):
    from platform_core.storage_source_delete_evidence import model_artifact_reference_counter
    from platform_core.storage_source_delete_evidence import external_publication_reference_counter
    source = StorageSource(id="src-a", name="source", type="local", config={}, runtime_revision=1)
    assert model_artifact_reference_counter(tmp_path)(source) == 0
    assert external_publication_reference_counter(tmp_path)(source) == 0


def test_collect_reference_evidence_finds_global_artifact_store(tmp_path):
    data = tmp_path / "data"
    (data / "projects" / "p1").mkdir(parents=True)
    _artifact_db(data, ["src-a"])
    source = StorageSource(id="src-a", name="source", type="local", config={}, runtime_revision=1)
    evidence = collect_reference_evidence(
        source,
        projects_root=data / "projects",
        project_ids=["p1"],
        material_count=lambda _project, _source: 0,
    )
    assert evidence["artifact_references"] == 1


def test_collect_delete_evidence_uses_global_stores_and_trusted_proof(tmp_path):
    data = tmp_path / "data"
    (data / "projects" / "p1").mkdir(parents=True)
    _artifact_db(data, ["src-a"])
    publications = data / "external_algorithm_publish" / "publications.sqlite3"
    publications.parent.mkdir(parents=True)
    database = sqlite3.connect(publications)
    database.execute("CREATE TABLE external_model_artifacts (artifact_id TEXT PRIMARY KEY, storage_source_id TEXT)")
    database.execute("INSERT INTO external_model_artifacts VALUES ('a','src-a')")
    database.commit(); database.close()
    source = StorageSource(id="src-a", name="source", type="local", config={}, runtime_revision=1)
    evidence = collect_delete_evidence(
        source,
        projects_root=data / "projects",
        project_ids=["p1"],
        material_count=lambda _project, _source: 0,
        physical_retirement_probe=lambda current: {
            "status": "RETIRED", "evidence_class": "TRUSTED_PHYSICAL_PROBE",
            "source_id": current.id, "config_digest": storage_source_config_digest(current),
            "object_count": 0, "proof": "digest",
        },
    )
    assert evidence["artifact_references"] == 1
    assert evidence["publication_references"] == 1
    assert evidence["physical_retirement"]["status"] == "RETIRED"
