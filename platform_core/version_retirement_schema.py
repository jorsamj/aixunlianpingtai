"""Schema for retirement state, shared by the standalone store and the authority DB.

The retirement tables live in the **algorithm authority database** so that
``PREPARED`` (operation + gate + tombstone) commits in the same transaction as the
algorithm row. ``RetirementStore`` can also open that database directly in tests.

Migration is incremental and never destructive: a v1 database (reservations
without ``owner``/``token``) is upgraded in place, unknown newer versions are
refused, and the version marker is only written after the upgrade succeeded.
"""
from __future__ import annotations

import sqlite3
from typing import Any

from .errors import PlatformError

RETIREMENT_SCHEMA_VERSION = 2

_TABLES_V1 = """
CREATE TABLE IF NOT EXISTS retirement_meta (
  name TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS version_retirements (
  operation_id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  algorithm_id TEXT NOT NULL,
  action TEXT NOT NULL,
  retirement_version_id TEXT NOT NULL,
  target_version_id TEXT NOT NULL DEFAULT '',
  expected_current_version_id TEXT NOT NULL DEFAULT '',
  expected_algorithm_revision INTEGER NOT NULL DEFAULT 0,
  request_fingerprint TEXT NOT NULL,
  operator TEXT NOT NULL DEFAULT '',
  stage TEXT NOT NULL,
  gate_state TEXT NOT NULL DEFAULT '',
  fence_token TEXT NOT NULL,
  lease_owner TEXT NOT NULL DEFAULT '',
  lease_expires_at TEXT NOT NULL DEFAULT '',
  plan_json TEXT NOT NULL DEFAULT '{}',
  remote_receipts_json TEXT NOT NULL DEFAULT '[]',
  last_error TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_retirement_active_algorithm
  ON version_retirements(project_id, algorithm_id)
  WHERE stage NOT IN ('COMPLETED', 'CANCELLED');
CREATE TABLE IF NOT EXISTS mutation_reservations (
  reservation_id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL,
  algorithm_id TEXT NOT NULL,
  writer TEXT NOT NULL,
  kind TEXT NOT NULL,
  state TEXT NOT NULL,
  steps_json TEXT NOT NULL DEFAULT '[]',
  evidence_json TEXT NOT NULL DEFAULT '{}',
  expires_at TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_reservation_scope
  ON mutation_reservations(project_id, algorithm_id, state);
"""


def _columns(connection: sqlite3.Connection, table: str) -> set[str]:
    rows = connection.execute(f"PRAGMA table_info({table})").fetchall()
    return {str(row[1]) for row in rows}


def _meta(connection: sqlite3.Connection, name: str) -> str:
    try:
        row = connection.execute(
            "SELECT value FROM retirement_meta WHERE name=?", (name,)
        ).fetchone()
    except sqlite3.OperationalError:
        return ""
    return str(row[0]) if row else ""


def schema_version(connection: sqlite3.Connection) -> str:
    return _meta(connection, "d2_schema")


def ensure_schema(connection: sqlite3.Connection, *, now: str) -> str:
    """Create or incrementally upgrade the retirement tables. Idempotent."""
    connection.executescript(_TABLES_V1)
    version = schema_version(connection)
    if version == "":
        version = "1"
    if version not in {"1", "2"}:
        raise PlatformError(
            "RETIREMENT_SCHEMA_UNSUPPORTED",
            "退役 schema 版本不受支持",
            f"version={version}",
            "请升级本平台；不支持降级或静默忽略。",
            409,
        )
    if version == "1":
        columns = _columns(connection, "mutation_reservations")
        if "owner" not in columns:
            connection.execute(
                "ALTER TABLE mutation_reservations ADD COLUMN owner TEXT NOT NULL DEFAULT ''"
            )
        if "token" not in columns:
            connection.execute(
                "ALTER TABLE mutation_reservations ADD COLUMN token TEXT NOT NULL DEFAULT ''"
            )
        # The old rows keep their state: an unresolved reservation must keep
        # blocking PREPARED after the upgrade.
        version = "2"
    connection.execute(
        "INSERT INTO retirement_meta(name, value, updated_at) VALUES('d2_schema', ?, ?)"
        " ON CONFLICT(name) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
        (version, now),
    )
    return version


def assert_supported(connection: sqlite3.Connection) -> None:
    """Refuse to run against a database written by a newer platform build."""
    version = schema_version(connection)
    if version and version not in {"1", "2"}:
        raise PlatformError(
            "RETIREMENT_SCHEMA_UNSUPPORTED",
            "退役 schema 版本高于当前实现",
            f"version={version}",
            "请升级本平台后再操作。",
            409,
        )


def public_tables() -> dict[str, Any]:
    return {"schema_version": RETIREMENT_SCHEMA_VERSION}
