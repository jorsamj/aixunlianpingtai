"""Directed regressions for v53 annotation reads and provider-bound caches."""

from __future__ import annotations

import sqlite3

import pytest

import app as platform
from platform_core.annotation_postgres_repository import PostgresAnnotationRepository
from platform_core.annotation_repository import AnnotationRepository
from platform_core.material_repository import (
    MaterialStoreProviderError,
    write_material_store_admission,
)


EXPECTED_REVISION_KEYS = {"algorithm", "material", "annotation", "project", "datasets"}


class _FakePgAnnotationCursor:
    def __init__(self, project_id, state):
        self.project_id = project_id
        self.state = state
        self.one = None
        self.rows = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql, params=None):
        query = " ".join(sql.split()).lower()
        assert query.startswith("select "), query
        self.one = None
        self.rows = []
        if "from w3_material_gt.store_revision" in query:
            assert params == (self.project_id, "annotations")
            self.state["queries"].append("annotation_revision")
            self.one = {"revision": self.state["revision"]}
        elif "from w3_material_gt.annotation" in query and "group by annotation_state" in query:
            assert params == (self.project_id,)
            self.state["queries"].append("annotation_summary")
            self.rows = [
                {"annotation_state": state, "total": count}
                for state, count in self.state["summary"].items()
                if state != "total"
            ]
            after_summary = self.state.get("after_summary")
            if after_summary is not None:
                after_summary(self.state)
        else:
            raise AssertionError(f"unexpected annotation SQL: {sql}")

    def fetchone(self):
        return self.one

    def fetchall(self):
        return self.rows


class _FakePgAnnotationConnection:
    def __init__(self, project_id, state):
        self.project_id = project_id
        self.state = state

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def close(self):
        return None

    def cursor(self):
        self.state["connections"] += 1
        return _FakePgAnnotationCursor(self.project_id, self.state)


class _PinnedMaterialStore:
    def __init__(self, revision, summary):
        self.revision = revision
        self._summary = dict(summary)

    def current_revision(self):
        return self.revision

    def summary(self):
        return dict(self._summary)

    def count(self):
        return int(self._summary.get("total", 0))

    def count_filtered(self, _filters=None):
        """Mirror the total-backed store read used by bootstrap project counts."""
        return self.count()


def _pin_material_store(monkeypatch, *, revision, summary):
    store = _PinnedMaterialStore(revision, summary)
    monkeypatch.setattr(platform, "material_store", lambda _project: store)
    return store


def _install_isolated_annotation_pg(
    monkeypatch, project_id, *, revision, summary,
):
    project_path = platform.project_dir(project_id)
    dsn = "postgresql://v53-annotation-isolated.invalid/test"
    write_material_store_admission(
        project_path, dsn=dsn, operator="isolated-test",
        reason="v53 annotation provider regression",
    )
    monkeypatch.setenv("MATERIAL_STORE_PROVIDER", "postgresql")
    monkeypatch.setenv("MC_MATERIAL_POSTGRES_DSN", dsn)
    monkeypatch.delenv("ALGORITHM_STORE_PROVIDER", raising=False)
    state = {
        "revision": revision,
        "summary": dict(summary),
        "queries": [],
        "connections": 0,
        "connection_down": False,
        "after_summary": None,
    }

    def connect(repository):
        assert repository.project_id == project_id
        if state["connection_down"]:
            raise OSError("isolated annotation PostgreSQL unavailable")
        return _FakePgAnnotationConnection(project_id, state)

    monkeypatch.setattr(PostgresAnnotationRepository, "_connect", connect)
    return state


def test_v53_default_sqlite_annotation_reads_stay_consistent(
    client, seeded_project, monkeypatch,
):
    project_id, image = seeded_project
    repository = AnnotationRepository(platform.project_dir(project_id))
    assert repository.summary() == {
        "unannotated": 1, "annotated": 0, "confirmed_empty": 0, "total": 1,
    }
    repository.upsert(
        image["id"], [], annotation_state="confirmed_empty",
        annotation_scope=["fire"],
    )
    expected_revision = repository.current_revision()
    expected_summary = {
        "unannotated": 0, "annotated": 0, "confirmed_empty": 1, "total": 1,
    }
    assert repository.summary() == expected_summary

    revisions = platform._v53_core_revisions(project_id)
    assert set(revisions) == EXPECTED_REVISION_KEYS
    assert revisions["annotation"] == expected_revision
    core = platform._v53_build_core_snapshot(project_id)
    assert core["core_revisions"]["annotation"] == expected_revision
    assert core["annotation_summary"] == expected_summary
    full = platform._v53_build_snapshot(project_id, core_only=False)
    assert full["annotation_summary"] == expected_summary

    monkeypatch.setattr(platform, "_V53_BOOTSTRAP_SNAPSHOT", core)
    monkeypatch.setattr(
        platform, "_V53_BOOTSTRAP_STATUS",
        {"status": "ready", "active_project_id": project_id},
    )
    response = client.get(
        "/api/v53/bootstrap/snapshot",
        params={"core": True, "preferred_project_id": project_id},
    )
    assert response.status_code == 200, response.text
    assert response.json()["annotation_summary"] == expected_summary
    assert "_v53_annotation_authority" not in response.json()


def test_v53_annotation_reads_use_selected_pg_revision_and_summary(seeded_project, monkeypatch):
    project_id, _ = seeded_project
    baseline = platform._v53_core_revisions(project_id)
    material_summary = platform.material_store(project_id).summary()
    _pin_material_store(
        monkeypatch, revision=baseline["material"], summary=material_summary,
    )
    expected_revision = baseline["annotation"] + 23
    expected_summary = {
        "unannotated": 2, "annotated": 5, "confirmed_empty": 1, "total": 8,
    }
    state = _install_isolated_annotation_pg(
        monkeypatch, project_id, revision=expected_revision, summary=expected_summary,
    )

    revisions = platform._v53_core_revisions(project_id)
    assert revisions["annotation"] == expected_revision
    core = platform._v53_build_core_snapshot(project_id)
    assert core["core_revisions"]["annotation"] == expected_revision
    assert core["annotation_summary"] == expected_summary
    full = platform._v53_build_snapshot(project_id, core_only=False)
    assert full["annotation_summary"] == expected_summary
    assert {"annotation_revision", "annotation_summary"}.issubset(set(state["queries"]))


def test_v53_annotation_provider_refuses_missing_dsn(seeded_project, monkeypatch):
    project_id, _ = seeded_project
    baseline = platform._v53_core_revisions(project_id)
    material_summary = platform.material_store(project_id).summary()
    _pin_material_store(
        monkeypatch, revision=baseline["material"], summary=material_summary,
    )
    monkeypatch.setenv("MATERIAL_STORE_PROVIDER", "postgresql")
    monkeypatch.delenv("MC_MATERIAL_POSTGRES_DSN", raising=False)
    monkeypatch.delenv("ALGORITHM_STORE_PROVIDER", raising=False)
    calls = []
    original_factory = platform.open_annotation_repository

    def factory(*args, **kwargs):
        calls.append("open_annotation_repository")
        return original_factory(*args, **kwargs)

    monkeypatch.setattr(platform, "open_annotation_repository", factory)
    with pytest.raises(MaterialStoreProviderError, match="DSN_MISSING"):
        platform._v53_core_revisions(project_id)
    with pytest.raises(MaterialStoreProviderError, match="DSN_MISSING"):
        platform._v53_build_core_snapshot(project_id)
    with pytest.raises(MaterialStoreProviderError, match="DSN_MISSING"):
        platform._v53_build_snapshot(project_id, core_only=False)
    assert calls


def test_v53_annotation_provider_connection_failure_refuses_reads(seeded_project, monkeypatch):
    project_id, _ = seeded_project
    baseline = platform._v53_core_revisions(project_id)
    material_summary = platform.material_store(project_id).summary()
    _pin_material_store(
        monkeypatch, revision=baseline["material"], summary=material_summary,
    )
    dsn = "postgresql://v53-annotation-unavailable.invalid/test"
    write_material_store_admission(
        platform.project_dir(project_id), dsn=dsn, operator="isolated-test",
        reason="v53 annotation connection failure regression",
    )
    monkeypatch.setenv("MATERIAL_STORE_PROVIDER", "postgresql")
    monkeypatch.setenv("MC_MATERIAL_POSTGRES_DSN", dsn)
    monkeypatch.delenv("ALGORITHM_STORE_PROVIDER", raising=False)
    attempts = []

    def unavailable(repository):
        attempts.append(repository.project_id)
        raise OSError("isolated annotation PostgreSQL unavailable")

    monkeypatch.setattr(PostgresAnnotationRepository, "_connect", unavailable)
    with pytest.raises(OSError, match="annotation PostgreSQL unavailable"):
        platform._v53_core_revisions(project_id)
    with pytest.raises(OSError, match="annotation PostgreSQL unavailable"):
        platform._v53_build_core_snapshot(project_id)
    with pytest.raises(OSError, match="annotation PostgreSQL unavailable"):
        platform._v53_build_snapshot(project_id, core_only=False)
    assert attempts == [project_id, project_id, project_id]


def test_v53_core_cache_does_not_return_old_sqlite_summary_after_pg_selected_at_same_revision(
    client, seeded_project, monkeypatch,
):
    project_id, _ = seeded_project
    cached = platform._v53_build_snapshot(project_id, core_only=True)
    old_summary = cached["annotation_summary"]
    expected_summary = {
        "unannotated": 1, "annotated": 4, "confirmed_empty": 0, "total": 5,
    }
    assert expected_summary != old_summary
    _pin_material_store(
        monkeypatch, revision=cached["core_revisions"]["material"],
        summary=cached["material_summary"],
    )
    state = _install_isolated_annotation_pg(
        monkeypatch, project_id,
        revision=cached["core_revisions"]["annotation"], summary=expected_summary,
    )
    assert platform._v53_core_revisions(project_id) == cached["core_revisions"]
    assert state["revision"] == cached["core_revisions"]["annotation"]

    monkeypatch.setattr(platform, "_V53_BOOTSTRAP_SNAPSHOT", cached)
    monkeypatch.setattr(
        platform, "_V53_BOOTSTRAP_STATUS",
        {"status": "ready", "active_project_id": project_id},
    )
    starts = []
    monkeypatch.setattr(
        platform, "_v53_start_bootstrap",
        lambda *args, **kwargs: starts.append((args, kwargs)),
    )
    response = client.get(
        "/api/v53/bootstrap/snapshot",
        params={"core": True, "preferred_project_id": project_id},
    )
    assert response.status_code == 503
    assert response.json()["code"] == "BOOTSTRAP_PENDING"
    assert "annotation_summary" not in response.json()
    assert starts
    fresh = platform._v53_build_core_snapshot(project_id)
    assert fresh["annotation_summary"] == expected_summary


def test_v53_full_snapshot_cache_does_not_return_old_sqlite_summary_after_pg_selected_at_same_revision(
    client, seeded_project, monkeypatch,
):
    project_id, _ = seeded_project
    baseline = platform._v53_core_revisions(project_id)
    material_summary = platform.material_store(project_id).summary()
    cached = platform._v53_build_snapshot(project_id, core_only=False)
    old_summary = cached["annotation_summary"]
    expected_summary = {
        "unannotated": 0, "annotated": 3, "confirmed_empty": 2, "total": 5,
    }
    assert expected_summary != old_summary
    _pin_material_store(
        monkeypatch, revision=baseline["material"], summary=material_summary,
    )
    state = _install_isolated_annotation_pg(
        monkeypatch, project_id,
        revision=baseline["annotation"], summary=expected_summary,
    )
    assert platform._v53_core_revisions(project_id)["annotation"] == baseline["annotation"]
    assert state["revision"] == baseline["annotation"]

    monkeypatch.setattr(platform, "_V53_BOOTSTRAP_SNAPSHOT", cached)
    monkeypatch.setattr(
        platform, "_V53_BOOTSTRAP_STATUS",
        {"status": "ready", "active_project_id": project_id},
    )
    response = client.get(
        "/api/v53/bootstrap/snapshot",
        params={"core": False, "preferred_project_id": project_id},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["annotation_summary"] == expected_summary
    assert body["annotation_summary"] != old_summary
    assert platform._V53_BOOTSTRAP_SNAPSHOT["annotation_summary"] == expected_summary
    assert "_v53_annotation_authority" not in body


def test_v53_core_cache_missing_marker_is_a_miss_and_starts_background_build(
    client, seeded_project, monkeypatch,
):
    project_id, _ = seeded_project
    cached = platform._v53_build_snapshot(project_id, core_only=True)
    cached.pop("_v53_annotation_authority", None)
    cached.pop("_v53_annotation_revision", None)
    old_summary = cached["annotation_summary"]
    monkeypatch.setattr(platform, "_V53_BOOTSTRAP_SNAPSHOT", cached)
    monkeypatch.setattr(
        platform, "_V53_BOOTSTRAP_STATUS",
        {"status": "ready", "active_project_id": project_id},
    )
    starts = []
    monkeypatch.setattr(
        platform, "_v53_start_bootstrap",
        lambda *args, **kwargs: starts.append((args, kwargs)),
    )

    def forbidden_inline_build(*args, **kwargs):
        raise AssertionError("core cache miss rebuilt inline")

    monkeypatch.setattr(platform, "_v53_build_snapshot", forbidden_inline_build)
    response = client.get(
        "/api/v53/bootstrap/snapshot",
        params={"core": True, "preferred_project_id": project_id},
    )
    assert response.status_code == 503
    assert response.json()["code"] == "BOOTSTRAP_PENDING"
    assert "annotation_summary" not in response.json()
    assert starts == [((project_id,), {"force": True})]
    assert old_summary is not None


def test_v53_full_cache_missing_marker_rebuilds_current_provider(
    client, seeded_project, monkeypatch,
):
    project_id, _ = seeded_project
    baseline = platform._v53_core_revisions(project_id)
    material_summary = platform.material_store(project_id).summary()
    cached = platform._v53_build_snapshot(project_id, core_only=False)
    cached.pop("_v53_annotation_authority", None)
    cached.pop("_v53_annotation_revision", None)
    old_summary = cached["annotation_summary"]
    expected_summary = {
        "unannotated": 1, "annotated": 2, "confirmed_empty": 0, "total": 3,
    }
    assert expected_summary != old_summary
    _pin_material_store(
        monkeypatch, revision=baseline["material"], summary=material_summary,
    )
    _install_isolated_annotation_pg(
        monkeypatch, project_id,
        revision=baseline["annotation"], summary=expected_summary,
    )
    monkeypatch.setattr(platform, "_V53_BOOTSTRAP_SNAPSHOT", cached)
    monkeypatch.setattr(
        platform, "_V53_BOOTSTRAP_STATUS",
        {"status": "ready", "active_project_id": project_id},
    )
    starts = []
    monkeypatch.setattr(
        platform, "_v53_start_bootstrap",
        lambda *args, **kwargs: starts.append((args, kwargs)),
    )
    response = client.get(
        "/api/v53/bootstrap/snapshot",
        params={"core": False, "preferred_project_id": project_id},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["annotation_summary"] == expected_summary
    assert body["annotation_summary"] != old_summary
    assert "_v53_annotation_authority" not in body
    assert "_v53_annotation_revision" not in body
    assert "_v53_annotation_authority" in platform._V53_BOOTSTRAP_SNAPSHOT
    assert "_v53_annotation_revision" in platform._V53_BOOTSTRAP_SNAPSHOT
    assert platform._V53_BOOTSTRAP_SNAPSHOT["annotation_summary"] == expected_summary
    assert starts == []


def test_v53_pg_full_cache_hit_checks_revision_then_refreshes_changed_summary(
    client, seeded_project, monkeypatch,
):
    project_id, _ = seeded_project
    baseline = platform._v53_core_revisions(project_id)
    material_summary = platform.material_store(project_id).summary()
    _pin_material_store(
        monkeypatch, revision=baseline["material"], summary=material_summary,
    )
    initial_revision = baseline["annotation"] + 17
    initial_summary = {
        "unannotated": 1, "annotated": 3, "confirmed_empty": 0, "total": 4,
    }
    changed_summary = {
        "unannotated": 2, "annotated": 4, "confirmed_empty": 1, "total": 7,
    }
    assert initial_summary != changed_summary
    state = _install_isolated_annotation_pg(
        monkeypatch, project_id,
        revision=initial_revision, summary=initial_summary,
    )
    cached = platform._v53_build_snapshot(project_id, core_only=False)
    assert cached["annotation_summary"] == initial_summary
    monkeypatch.setattr(platform, "_V53_BOOTSTRAP_SNAPSHOT", cached)
    monkeypatch.setattr(
        platform, "_V53_BOOTSTRAP_STATUS",
        {"status": "ready", "active_project_id": project_id},
    )
    state["queries"].clear()
    hit = client.get(
        "/api/v53/bootstrap/snapshot",
        params={"core": False, "preferred_project_id": project_id},
    )
    assert hit.status_code == 200, hit.text
    assert hit.json()["annotation_summary"] == initial_summary
    assert state["queries"].count("annotation_summary") == 0

    state["revision"] = initial_revision + 1
    state["summary"] = dict(changed_summary)
    state["queries"].clear()
    changed = client.get(
        "/api/v53/bootstrap/snapshot",
        params={"core": False, "preferred_project_id": project_id},
    )
    assert changed.status_code == 200, changed.text
    changed_body = changed.json()
    assert changed_body["annotation_summary"] == changed_summary
    assert changed_body["annotation_summary"] != initial_summary
    assert platform._V53_BOOTSTRAP_SNAPSHOT["annotation_summary"] == changed_summary
    assert state["queries"].count("annotation_revision") >= 1
    assert state["queries"].count("annotation_summary") >= 1
    assert "_v53_annotation_authority" not in changed_body
    assert "_v53_annotation_revision" not in changed_body

    state["queries"].clear()
    hit_again = client.get(
        "/api/v53/bootstrap/snapshot",
        params={"core": False, "preferred_project_id": project_id},
    )
    assert hit_again.status_code == 200, hit_again.text
    assert hit_again.json()["annotation_summary"] == changed_summary
    assert state["queries"].count("annotation_summary") == 0
    assert state["queries"].count("annotation_revision") >= 1


def test_v53_pg_full_cache_probe_failure_returns_retryable_503_then_recovers(
    client, seeded_project, monkeypatch,
):
    project_id, _ = seeded_project
    baseline = platform._v53_core_revisions(project_id)
    material_summary = platform.material_store(project_id).summary()
    _pin_material_store(
        monkeypatch, revision=baseline["material"], summary=material_summary,
    )
    initial_revision = baseline["annotation"] + 29
    initial_summary = {
        "unannotated": 0, "annotated": 2, "confirmed_empty": 0, "total": 2,
    }
    recovered_summary = {
        "unannotated": 0, "annotated": 5, "confirmed_empty": 1, "total": 6,
    }
    state = _install_isolated_annotation_pg(
        monkeypatch, project_id,
        revision=initial_revision, summary=initial_summary,
    )
    cached = platform._v53_build_snapshot(project_id, core_only=False)
    assert cached["annotation_summary"] == initial_summary
    monkeypatch.setattr(platform, "_V53_BOOTSTRAP_SNAPSHOT", cached)
    monkeypatch.setattr(
        platform, "_V53_BOOTSTRAP_STATUS",
        {"status": "ready", "active_project_id": project_id},
    )

    state["connection_down"] = True
    state["revision"] = initial_revision + 1
    state["summary"] = dict(recovered_summary)
    failed = client.get(
        "/api/v53/bootstrap/snapshot",
        params={"core": False, "preferred_project_id": project_id},
    )
    assert failed.status_code == 503
    assert failed.json()["code"] == "BOOTSTRAP_DATABASE_UNAVAILABLE"
    assert "annotation_summary" not in failed.json()
    assert failed.headers["Cache-Control"] == "no-store"
    assert platform._V53_BOOTSTRAP_SNAPSHOT["annotation_summary"] == initial_summary

    state["connection_down"] = False
    recovered = client.get(
        "/api/v53/bootstrap/snapshot",
        params={"core": False, "preferred_project_id": project_id},
    )
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["annotation_summary"] == recovered_summary
    assert recovered.json()["annotation_summary"] != initial_summary
    assert platform._V53_BOOTSTRAP_SNAPSHOT["annotation_summary"] == recovered_summary
    assert "_v53_annotation_authority" not in recovered.json()
    assert "_v53_annotation_revision" not in recovered.json()


def test_v53_full_snapshot_cold_start_database_failure_is_retryable_and_recovers(
    client, seeded_project, monkeypatch,
):
    project_id, _ = seeded_project
    baseline = platform._v53_core_revisions(project_id)
    material_summary = platform.material_store(project_id).summary()
    _pin_material_store(
        monkeypatch, revision=baseline["material"], summary=material_summary,
    )
    expected_summary = {
        "unannotated": 1, "annotated": 1, "confirmed_empty": 1, "total": 3,
    }
    state = _install_isolated_annotation_pg(
        monkeypatch, project_id,
        revision=baseline["annotation"] + 31, summary=expected_summary,
    )
    state["connection_down"] = True
    project_record = platform.get_project(project_id)
    monkeypatch.setattr(platform, "list_projects", lambda: [dict(project_record)])
    monkeypatch.setattr(platform, "_V53_BOOTSTRAP_SNAPSHOT", {})
    monkeypatch.setattr(
        platform, "_V53_BOOTSTRAP_STATUS",
        {"status": "running", "active_project_id": ""},
    )
    try:
        failed = client.get(
            "/api/v53/bootstrap/snapshot",
            params={"core": False, "preferred_project_id": project_id},
        )
    except OSError as error:
        pytest.fail(f"cold-start database failure escaped as HTTP 500: {error}")
    assert failed.status_code == 503
    assert failed.json()["code"] == "BOOTSTRAP_DATABASE_UNAVAILABLE"
    assert failed.headers["Cache-Control"] == "no-store"
    assert "annotation_summary" not in failed.json()
    assert platform._V53_BOOTSTRAP_SNAPSHOT == {}

    state["connection_down"] = False
    recovered = client.get(
        "/api/v53/bootstrap/snapshot",
        params={"core": False, "preferred_project_id": project_id},
    )
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["annotation_summary"] == expected_summary
    assert platform._V53_BOOTSTRAP_SNAPSHOT["annotation_summary"] == expected_summary
    assert "_v53_annotation_authority" not in recovered.json()
    assert "_v53_annotation_revision" not in recovered.json()


def test_v53_full_snapshot_explicit_refresh_database_failure_is_retryable_and_recovers(
    client, seeded_project, monkeypatch,
):
    project_id, _ = seeded_project
    baseline = platform._v53_core_revisions(project_id)
    material_summary = platform.material_store(project_id).summary()
    _pin_material_store(
        monkeypatch, revision=baseline["material"], summary=material_summary,
    )
    initial_revision = baseline["annotation"] + 37
    initial_summary = {
        "unannotated": 0, "annotated": 1, "confirmed_empty": 0, "total": 1,
    }
    recovered_revision = initial_revision + 1
    recovered_summary = {
        "unannotated": 0, "annotated": 4, "confirmed_empty": 1, "total": 5,
    }
    state = _install_isolated_annotation_pg(
        monkeypatch, project_id,
        revision=initial_revision, summary=initial_summary,
    )
    cached = platform._v53_build_snapshot(project_id, core_only=False)
    assert cached["annotation_summary"] == initial_summary
    monkeypatch.setattr(platform, "_V53_BOOTSTRAP_SNAPSHOT", cached)
    monkeypatch.setattr(
        platform, "_V53_BOOTSTRAP_STATUS",
        {"status": "ready", "active_project_id": project_id},
    )
    monkeypatch.setattr(platform, "list_projects", lambda: [platform.get_project(project_id)])
    state["connection_down"] = True
    try:
        failed = client.get(
            "/api/v53/bootstrap/snapshot",
            params={"core": False, "refresh": True, "preferred_project_id": project_id},
        )
    except OSError as error:
        pytest.fail(f"explicit-refresh database failure escaped as HTTP 500: {error}")
    assert failed.status_code == 503
    assert failed.json()["code"] == "BOOTSTRAP_DATABASE_UNAVAILABLE"
    assert failed.headers["Cache-Control"] == "no-store"
    assert "annotation_summary" not in failed.json()
    assert platform._V53_BOOTSTRAP_SNAPSHOT is cached
    assert platform._V53_BOOTSTRAP_SNAPSHOT["annotation_summary"] == initial_summary

    state["connection_down"] = False
    state["revision"] = recovered_revision
    state["summary"] = dict(recovered_summary)
    recovered = client.get(
        "/api/v53/bootstrap/snapshot",
        params={"core": False, "refresh": True, "preferred_project_id": project_id},
    )
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["annotation_summary"] == recovered_summary
    assert recovered.json()["annotation_summary"] != initial_summary
    assert platform._V53_BOOTSTRAP_SNAPSHOT["annotation_summary"] == recovered_summary


def test_v53_full_snapshot_mid_build_revision_change_returns_503_then_stable_recovers(
    client, seeded_project, monkeypatch,
):
    project_id, _ = seeded_project
    baseline = platform._v53_core_revisions(project_id)
    material_summary = platform.material_store(project_id).summary()
    _pin_material_store(
        monkeypatch, revision=baseline["material"], summary=material_summary,
    )
    cached_revision = baseline["annotation"] + 41
    cached_summary = {
        "unannotated": 0, "annotated": 2, "confirmed_empty": 0, "total": 2,
    }
    read_revision = cached_revision + 1
    read_summary = {
        "unannotated": 1, "annotated": 3, "confirmed_empty": 0, "total": 4,
    }
    stable_revision = read_revision + 1
    stable_summary = {
        "unannotated": 0, "annotated": 5, "confirmed_empty": 1, "total": 6,
    }
    state = _install_isolated_annotation_pg(
        monkeypatch, project_id,
        revision=cached_revision, summary=cached_summary,
    )
    cached = platform._v53_build_snapshot(project_id, core_only=False)
    assert cached["annotation_summary"] == cached_summary
    monkeypatch.setattr(platform, "_V53_BOOTSTRAP_SNAPSHOT", cached)
    monkeypatch.setattr(
        platform, "_V53_BOOTSTRAP_STATUS",
        {"status": "ready", "active_project_id": project_id},
    )
    monkeypatch.setattr(platform, "list_projects", lambda: [platform.get_project(project_id)])
    state["revision"] = read_revision
    state["summary"] = dict(read_summary)
    advanced = {"done": False}

    def advance_revision_after_summary(current_state):
        if advanced["done"]:
            return
        advanced["done"] = True
        current_state["revision"] = stable_revision
        current_state["summary"] = dict(stable_summary)

    state["after_summary"] = advance_revision_after_summary
    failed = client.get(
        "/api/v53/bootstrap/snapshot",
        params={"core": False, "refresh": True, "preferred_project_id": project_id},
    )
    assert failed.status_code == 503
    assert failed.json()["code"] == "BOOTSTRAP_PENDING"
    assert failed.headers["Retry-After"] == "1"
    assert failed.headers["Cache-Control"] == "no-store"
    assert "annotation_summary" not in failed.json()
    assert platform._V53_BOOTSTRAP_SNAPSHOT is cached
    assert platform._V53_BOOTSTRAP_SNAPSHOT["annotation_summary"] == cached_summary
    assert platform._V53_BOOTSTRAP_SNAPSHOT["annotation_summary"] != read_summary

    stable = client.get(
        "/api/v53/bootstrap/snapshot",
        params={"core": False, "refresh": True, "preferred_project_id": project_id},
    )
    assert stable.status_code == 200, stable.text
    assert stable.json()["annotation_summary"] == stable_summary
    assert stable.json()["annotation_summary"] != read_summary
    assert platform._V53_BOOTSTRAP_SNAPSHOT["annotation_summary"] == stable_summary
    assert "_v53_annotation_authority" not in stable.json()
    assert "_v53_annotation_revision" not in stable.json()

    state["queries"].clear()
    cached_hit = client.get(
        "/api/v53/bootstrap/snapshot",
        params={"core": False, "preferred_project_id": project_id},
    )
    assert cached_hit.status_code == 200, cached_hit.text
    assert cached_hit.json()["annotation_summary"] == stable_summary
    assert state["queries"].count("annotation_summary") == 0


@pytest.mark.parametrize("mode", ["cold", "explicit_refresh"])
def test_v53_full_snapshot_sqlite_busy_preserves_busy_code(
    client, seeded_project, monkeypatch, mode,
):
    project_id, _ = seeded_project
    project_record = platform.get_project(project_id)
    monkeypatch.setattr(platform, "list_projects", lambda: [dict(project_record)])
    if mode == "cold":
        monkeypatch.setattr(platform, "_V53_BOOTSTRAP_SNAPSHOT", {})
        monkeypatch.setattr(platform, "_V53_BOOTSTRAP_STATUS", {"status": "running"})
        params = {"core": False, "preferred_project_id": project_id}
    else:
        cached = platform._v53_build_snapshot(project_id, core_only=False)
        monkeypatch.setattr(platform, "_V53_BOOTSTRAP_SNAPSHOT", cached)
        monkeypatch.setattr(
            platform, "_V53_BOOTSTRAP_STATUS",
            {"status": "ready", "active_project_id": project_id},
        )
        params = {"core": False, "refresh": True, "preferred_project_id": project_id}

    def locked(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(platform, "_v53_build_snapshot", locked)
    response = client.get("/api/v53/bootstrap/snapshot", params=params)
    assert response.status_code == 503
    assert response.json()["code"] == "BOOTSTRAP_DATABASE_BUSY"
    assert response.headers["Cache-Control"] == "no-store"
    assert "annotation_summary" not in response.json()
