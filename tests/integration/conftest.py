"""Integration-local fixtures for PostgreSQL-only test runs.

The storage-cache-governance workflow uses --confcutdir=tests/integration, so
the repository-level conftest is intentionally not loaded. Keep this fixture
small: a real FastAPI TestClient over the same app and the same explicit test
environment, without pulling unrelated application setup.
"""
import os
import tempfile
from pathlib import Path

import pytest

_TEST_DATA_DIR = Path(tempfile.mkdtemp(prefix="xjalgo-pg-integration-")).resolve()
os.environ.setdefault("MC_TRAIN_DATA_DIR", str(_TEST_DATA_DIR))
os.environ.setdefault("MC_PLATFORM_VERSION", "test")
os.environ.setdefault("MC_ALLOW_MULTIPLE_PROJECTS_FOR_TESTS", "1")

from fastapi.testclient import TestClient  # noqa: E402
import app as _app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(_app.app) as value:
        yield value
