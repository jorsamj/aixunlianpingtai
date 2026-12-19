"""SQL-level proof for the imported external conversion projection."""

from pathlib import Path

from platform_core.model_artifacts import ModelArtifactRepository
from tests.unit.test_artifact_retirement_guard import seed_artifact_owner


def _repo(tmp_path: Path) -> ModelArtifactRepository:
    data_dir = tmp_path / "artifacts.sqlite3"
    seed_artifact_owner(data_dir, "p", "a", "v4")
    seed_artifact_owner(data_dir, "p", "b", "v5")
    seed_artifact_owner(data_dir, "other", "a", "v4")
    return ModelArtifactRepository(data_dir)


def _add(repository, index, **overrides):
    row = {
        "artifact_id": f"ext{index:04d}",
        "project_id": "p",
        "algorithm_id": "a",
        "version_id": "v4",
        "artifact_kind": "conversion",
        "target": "onnx",
        "chip_code": "",
        "file_name": f"m{index}.onnx",
        "source_path": f"/tmp/m{index}.onnx",
        "sha256": f"{index:064d}",
        "size_bytes": 10,
        "metadata": {"downloaded_from": "changlian_external_weight",
                     "external_version_id": "9001", "external_weight_id": f"w{index}"},
    }
    row.update(overrides)
    repository.upsert(row)


def test_count_and_pages_are_authoritative_beyond_one_page(tmp_path):
    repository = _repo(tmp_path)
    for index in range(1, 521):
        _add(repository, index)
    first = repository.list_external_imports(project_id="p", limit=20, offset=0)
    assert first["total"] == 520
    assert len(first["items"]) == 20
    last = repository.list_external_imports(project_id="p", limit=20, offset=500)
    assert len(last["items"]) == 20
    beyond = repository.list_external_imports(project_id="p", limit=20, offset=520)
    assert beyond["items"] == [] and beyond["total"] == 520
    # Stable ordering: the two pages never repeat an artifact.
    ids = {row["artifact_id"] for row in first["items"]}
    assert ids.isdisjoint({row["artifact_id"] for row in last["items"]})


def test_filters_and_exclusions_are_applied_in_sql(tmp_path):
    repository = _repo(tmp_path)
    _add(repository, 1)
    _add(repository, 2, target="rockchip", chip_code="rk3568", version_id="v5", algorithm_id="b")
    _add(repository, 3, metadata={"downloaded_from": "local_conversion"})
    _add(repository, 4, artifact_kind="original", target="original")
    _add(repository, 5, project_id="other")

    everything = repository.list_external_imports(project_id="p")
    assert everything["total"] == 2
    assert {row["artifact_id"] for row in everything["items"]} == {"ext0001", "ext0002"}

    chip = repository.list_external_imports(project_id="p", chip_code="RK3568")
    assert [row["artifact_id"] for row in chip["items"]] == ["ext0002"]

    version = repository.list_external_imports(project_id="p", algorithm_id="b", version_id="v5")
    assert [row["artifact_id"] for row in version["items"]] == ["ext0002"]

    target = repository.list_external_imports(project_id="p", target="onnx")
    assert [row["artifact_id"] for row in target["items"]] == ["ext0001"]


def test_every_page_is_reachable_and_complete(tmp_path):
    repository = _repo(tmp_path)
    for index in range(1, 521):
        _add(repository, index)
    seen = []
    chunk = {"total": 0}
    for page in range(26):
        chunk = repository.list_external_imports(project_id="p", limit=20, offset=page * 20)
        seen.extend(row["artifact_id"] for row in chunk["items"])
    assert len(seen) == 520
    assert len(set(seen)) == 520
    assert chunk["total"] == 520
    first = repository.list_external_imports(project_id="p", limit=20, offset=0)["items"]
    assert seen[:20] == [row["artifact_id"] for row in first]

