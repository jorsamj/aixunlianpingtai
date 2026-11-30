"""Integration-local fixture for the real HTTP selection-reference tests.

The storage-cache-governance workflow uses --confcutdir=tests/integration, so
the repository-level conftest is not loaded. Most jobs under this directory use
a deliberately small dependency set, so nothing here imports FastAPI or the
full application at collection time.

The HTTP tests only need the real training-material picker/router, not the rest
of app.py. The fixture therefore hosts that actual router on a minimal FastAPI
application. FastAPI/httpx are installed only by the job that runs these tests.
"""
import os
import tempfile
from pathlib import Path

import pytest


@pytest.fixture(scope="session")
def picker_client():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient

    data_dir = Path(tempfile.mkdtemp(prefix="xjalgo-http-integration-")).resolve()
    os.environ.setdefault("MC_PLATFORM_VERSION", "test")
    os.environ.setdefault("MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS", "1")

    def current_data_dir() -> Path:
        return Path(os.environ.get("MC_TRAIN_DATA_DIR") or data_dir).resolve()

    def project_path(project_id: str) -> Path:
        return current_data_dir() / "projects" / project_id

    def get_project(project_id: str) -> None:
        if not project_path(project_id).is_dir():
            raise HTTPException(status_code=404, detail="project not found")

    from platform_core.algorithms import list_algorithms
    from platform_core.training_material_picker_api import (
        training_material_picker_router,
    )

    def algorithm_provider(project_id: str, algorithm_id: str):
        return next(
            (row for row in list_algorithms(project_path(project_id) / "algorithms.json")
             if str(row.get("id")) == str(algorithm_id)),
            None,
        )

    application = FastAPI()
    application.include_router(training_material_picker_router(
        get_project,
        current_data_dir,
        project_path_provider=project_path,
        algorithm_provider=algorithm_provider,
    ))
    with TestClient(application) as value:
        yield value

def _import_postgres_or_skip(name: str, reason: str):
    import importlib
    try:
        return importlib.import_module(name)
    except ImportError:
        if os.environ.get("MC_REQUIRE_POSTGRES", "").strip() == "1":
            raise RuntimeError(f"MC_REQUIRE_POSTGRES=1 but {name} is unavailable: {reason}")
        pytest.skip(reason, allow_module_level=True)


class _ExternalPostgres:
    def __init__(self, dsn: str):
        self._dsn = dsn

    def get_uri(self) -> str:
        return self._dsn

    def cleanup(self) -> None:
        psycopg = _import_postgres_or_skip("psycopg", "psycopg 3 is required")
        try:
            with psycopg.connect(self._dsn) as connection:
                with connection.cursor() as cursor:
                    for schema in ("u3_shadow", "w5_algorithm", "w4_storage_source"):
                        cursor.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
                connection.commit()
        except Exception:
            pass


@pytest.fixture
def pg():
    external = os.environ.get("MC_TEST_POSTGRES_DSN", "").strip()
    if external:
        server = _ExternalPostgres(external)
        yield server
        server.cleanup()
        return
    pgserver = _import_postgres_or_skip("pgserver", "an isolated local PostgreSQL server is required")
    root = Path(tempfile.mkdtemp(prefix="pg-migration-")) / "data"
    server = pgserver.get_server(root, cleanup_mode="delete")
    yield server
    server.cleanup()
