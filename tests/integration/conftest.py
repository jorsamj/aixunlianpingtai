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
