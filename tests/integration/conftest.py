"""Integration-local fixture for the real HTTP selection-reference tests.

The storage-cache-governance workflow uses --confcutdir=tests/integration, so
the repository-level conftest is not loaded. Every other PostgreSQL/cache job
under this directory uses a deliberately small dependency set. Do not import
FastAPI or the full application at conftest import time: only the ``client``
fixture needs them, and that fixture is requested only by tests that exercise
the real HTTP contract.
"""
import os
import tempfile
from pathlib import Path

import pytest


@pytest.fixture(scope="session")
def client():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    data_dir = Path(tempfile.mkdtemp(prefix="xjalgo-http-integration-")).resolve()
    os.environ.setdefault("MC_TRAIN_DATA_DIR", str(data_dir))
    os.environ.setdefault("MC_PLATFORM_VERSION", "test")
    os.environ.setdefault("MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS", "1")

    import app as application

    with TestClient(application.app) as value:
        yield value
