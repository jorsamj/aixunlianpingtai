"""Schema for retirement state, shared by the standalone store and the authority DB.

The retirement tables live in the **algorithm authority database** so that
``PREPARED`` (operation + gate + tombstone) commits in the same transaction as the
algorithm row. ``RetirementStore`` can also open that database directly in tests.

Migration is incremental and never destructive: a v1 database (reservations
without ``owner``/``token``) is upgraded in place, unknown newer versions are
refused, and the version marker is only written after every structure exists.

The DDL is executed statement by statement on purpose. ``executescript`` commits
whatever transaction is already open, which is exactly how a failed upgrade used
to leave a database that announced itself as current while missing the tables.
``ensure_schema`` now owns a transaction only when the caller has none, and the
marker is written last, inside that same transaction.
"""
from __future__ import annotations

import sqlite3
from typing import Any

from .errors import PlatformError

RETIREMENT_SCHEMA_VERSION = 3

_V1_STATEMENTS = (
    "CREATE TABLE IF NOT EXISTS retirement_meta ("
    " name TEXT PRIMARY KEY,"
    " value TEXT NOT NULL,"
    " updated_at TEXT NOT NULL"
    ")",
    "CREATE TABLE IF NOT EXISTS version_retirements ("
    " operation_id TEXT PRIMARY KEY,"
    " project_id TEXT NOT NULL,"
    " algorithm_id TEXT NOT NULL,"
    " action TEXT NOT NULL,"
    " retirement_version_id TEXT NOT NULL,"
    " target_version_id TEXT NOT NULL DEFAULT '',"
    " expected_current_version_id TEXT NOT NULL DEFAULT '',"
    " expected_algorithm_revision INTEGER NOT NULL DEFAULT 0,"
    " request_fingerprint TEXT NOT NULL,"
    " operator TEXT NOT NULL DEFAULT '',"
    " stage TEXT NOT NULL,"
    " gate_state TEXT NOT NULL DEFAULT '',"
    " fence_token TEXT NOT NULL,"
    " lease_owner TEXT NOT NULL DEFAULT '',"
    " lease_expires_at TEXT NOT NULL DEFAULT '',"
    " plan_json TEXT NOT NULL DEFAULT '{}',"
    " remote_receipts_json TEXT NOT NULL DEFAULT '[]',"
    " last_error TEXT NOT NULL DEFAULT '',"
    " created_at TEXT NOT NULL,"
    " updated_at TEXT NOT NULL"
    ")",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_retirement_active_algorithm"
    " ON version_retirements(project_id, algorithm_id)"
    " WHERE stage NOT IN ('COMPLETED', 'CANCELLED')",
    "CREATE TABLE IF NOT EXISTS mutation_reservations ("
    " reservation_id TEXT PRIMARY KEY,"
    " project_id TEXT NOT NULL,"
    " algorithm_id TEXT NOT NULL,"
    " writer TEXT NOT NULL,"
    " kind TEXT NOT NULL,"
    " owner TEXT NOT NULL DEFAULT '',"
    " token TEXT NOT NULL DEFAULT '',"
    " state TEXT NOT NULL,"
    " steps_json TEXT NOT NULL DEFAULT '[]',"
    " evidence_json TEXT NOT NULL DEFAULT '{}',"
    " expires_at TEXT NOT NULL,"
    " created_at TEXT NOT NULL,"
    " updated_at TEXT NOT NULL"
    ")",
    "CREATE INDEX IF NOT EXISTS ix_reservation_scope"
    " ON mutation_reservations(project_id, algorithm_id, state)",
)

#: V3: the permanent tombstone. A retired version keeps its stable identity after
#: the operation reaches a terminal stage and after the version row is deleted, so
#: a late sync, archive or publish can never resurrect it. No foreign key points at
#: ``algorithms``/``algorithm_versions`` on purpose.
_V3_STATEMENTS = (
    "CREATE TABLE IF NOT EXISTS version_retirement_tombstones ("
    " project_id TEXT NOT NULL,"
    " algorithm_id TEXT NOT NULL,"
    " version_id TEXT NOT NULL,"
    " state TEXT NOT NULL CHECK (state IN ('RETIRING', 'REMOTE_RETIRED', 'RETIRED')),"
    " external_algo_version_id TEXT NOT NULL DEFAULT '',"
    " operation_id TEXT NOT NULL,"
    " created_at TEXT NOT NULL,"
    " updated_at TEXT NOT NULL,"
    " PRIMARY KEY (project_id, algorithm_id, version_id)"
    ")",
    "CREATE INDEX IF NOT EXISTS ix_retirement_tombstone_version"
    " ON version_retirement_tombstones(project_id, version_id)",
)
#: Tables, indexes and the upgraded columns that make up a *complete* retirement
#: schema. Readiness is a fact about the structures, not about a version string.
REQUIRED_TABLES = (
    "retirement_meta", "version_retirements", "mutation_reservations",
    "version_retirement_tombstones",
)
REQUIRED_INDEXES = (
    "ux_retirement_active_algorithm",
    "ix_reservation_scope",
    "ix_retirement_tombstone_version",
)
REQUIRED_COLUMNS = (
    ("version_retirements", "gate_state"),
    ("mutation_reservations", "owner"),
    ("mutation_reservations", "token"),
)


def ddl_statements() -> tuple[str, ...]:
    """Every statement needed to create the complete retirement schema."""
    return (*_V1_STATEMENTS, *_V3_STATEMENTS)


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


def missing_structures(connection: sqlite3.Connection) -> list[str]:
    """Every required retirement structure that does not exist yet.

    Missing tables are reported without pretending to inspect their columns, and
    an unreadable schema is reported as missing instead of being trusted.
    """
    try:
        names = {
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table','index')"
            ).fetchall()
        }
    except sqlite3.OperationalError:
        return ["<schema unreadable>"]
    missing = [name for name in REQUIRED_TABLES if name not in names]
    missing.extend(
        f"index:{name}" for name in REQUIRED_INDEXES if name not in names
    )
    for table, column in REQUIRED_COLUMNS:
        if table not in names:
            continue
        try:
            if column not in _columns(connection, table):
                missing.append(f"{table}.{column}")
        except sqlite3.OperationalError:
            missing.append(f"<{table} unreadable>")
    return missing


def ensure_schema(connection: sqlite3.Connection, *, now: str) -> str:
    """Create or incrementally upgrade the retirement tables. Idempotent.

    The caller may already own a transaction (the authority database does, so the
    algorithm row and the retirement state commit together); in that case this
    function joins it and never commits. Otherwise it owns the transaction, so a
    failure leaves neither structures nor a version marker behind.
    """
    owns_transaction = not connection.in_transaction
    if owns_transaction:
        connection.execute("BEGIN IMMEDIATE")
    try:
        for statement in (*_V1_STATEMENTS, *_V3_STATEMENTS):
            connection.execute(statement)
        version = schema_version(connection)
        if version == "":
            version = "1"
        if version not in {"1", "2", "3"}:
            raise PlatformError(
                "RETIREMENT_SCHEMA_UNSUPPORTED",
                "退役 schema 版本不受支持",
                f"version={version}",
                "请升级本平台；不支持降级或静默忽略。",
                409,
            )
        # Always repair the v2 columns, not only while the marker still says 1:
        # a table recreated after the marker reached 2 must not stay v1-shaped.
        # Existing rows keep their state, so an unresolved reservation still
        # blocks PREPARED after the upgrade.
        columns = _columns(connection, "mutation_reservations")
        if "owner" not in columns:
            connection.execute(
                "ALTER TABLE mutation_reservations ADD COLUMN owner TEXT NOT NULL DEFAULT ''"
            )
        if "token" not in columns:
            connection.execute(
                "ALTER TABLE mutation_reservations ADD COLUMN token TEXT NOT NULL DEFAULT ''"
            )
        version = "3"
        missing = missing_structures(connection)
        if missing:
            raise PlatformError(
                "RETIREMENT_SCHEMA_INCOMPLETE",
                "退役 schema 结构不完整",
                ",".join(missing),
                "请先完成数据库升级，未完成前不允许退役执行。",
                409,
            )
        connection.execute(
            "INSERT INTO retirement_meta(name, value, updated_at) VALUES('d2_schema', ?, ?)"
            " ON CONFLICT(name) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (version, now),
        )
        if owns_transaction:
            connection.commit()
    except BaseException:
        if owns_transaction:
            connection.rollback()
        raise
    return version


def assert_supported(connection: sqlite3.Connection) -> None:
    """Refuse to run against a database written by a newer platform build."""
    version = schema_version(connection)
    if version and version not in {"1", "2", "3"}:
        raise PlatformError(
            "RETIREMENT_SCHEMA_UNSUPPORTED",
            "退役 schema 版本高于当前实现",
            f"version={version}",
            "请升级本平台后再操作。",
            409,
        )


def public_tables() -> dict[str, Any]:
    return {"schema_version": RETIREMENT_SCHEMA_VERSION}
