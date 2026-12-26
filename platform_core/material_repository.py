from __future__ import annotations

from .performance_diagnostics import connect_sqlite, observe_connection, stage, count

import base64
from collections import OrderedDict
import json
import hashlib
import os
from functools import wraps
import sqlite3
import threading
from contextlib import closing
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from typing import Any, Callable, Iterable, Mapping, Sequence, TypeVar

from filelock import FileLock

from .material_selection import MaterialFilters
from .material_store import MaterialSnapshot
from .u3_owner_change_log import (
    MATERIAL_STREAM,
    NEGATIVE_POOL_STREAM,
    append_evidence_event,
    append_evidence_events,
    append_material_deletes,
    append_material_event,
    append_material_events,
    change_log_ready,
    ensure_change_log,
    project_id_for_database,
)


_Result = TypeVar("_Result")
_UNSET = object()
_SCHEMA_VERSION = 8
# Schema 7 adds the dataset expression index; schema 8 adds the stored-name
# expression index. Old read-only lifecycle evidence remains readable without
# rewriting material payloads.
MATERIAL_READ_SCHEMA_VERSIONS = frozenset({5, 6, 7, 8})
#: Bounded chunk for selection-sized reads: below the historical SQLite bound
#: parameter ceiling (999) and small enough that one chunk of payloads is cheap.
MATERIAL_READ_CHUNK = 400
_INIT_LOCK_TIMEOUT = 30

#: Historical evidence can change without advancing ``material_meta.revision``
#: (physical reclamation audits, deferred-cleanup retries, assignment receipts,
#: negative-pool operation receipts). A store-level monotonic generation, bumped
#: by triggers in the writing transaction, is the version the U3 projection
#: compares so a stale snapshot can never replace newer evidence.
EVIDENCE_GENERATION_KEY = "evidence_generation"
#: Table lifecycle version: bumped by the owner whenever the set of historical
#: evidence tables it can see changes (create/drop/rebuild). Persisted in
#: ``material_meta`` so it survives the table that disappeared.
EVIDENCE_STRUCTURE_KEY = "evidence_structure"
EVIDENCE_STRUCTURE_GENERATION_KEY = "evidence_structure_generation"
_EVIDENCE_GENERATION_TABLES = (
    "material_migrations",
    "material_storage_audit",
    "material_retirements",
    "material_cleanup_deferred",
    "material_assignment_receipts",
    # Receipts are historical evidence too: two legitimate member operations
    # produce different receipt rows without changing the pool structure, so they
    # must advance the evidence generation. The table is created lazily by
    # ``negative_pool.py``, which installs these triggers in the same transaction.
    "negative_pool_operations",
)
#: Every historical evidence table of this owner store.
_EVIDENCE_STRUCTURE_TABLES = _EVIDENCE_GENERATION_TABLES
_EVIDENCE_GENERATION_SENTINEL = "material_storage_audit_evidence_generation_after_insert"


def _generation_trigger_statements(table: str) -> tuple[str, ...]:
    """Idempotent INSERT/UPDATE/DELETE triggers bumping the evidence generation."""
    return tuple(
        f"CREATE TRIGGER IF NOT EXISTS {table}_{EVIDENCE_GENERATION_KEY}_after_{suffix} "
        f"AFTER {event} ON {table} BEGIN "
        "UPDATE material_meta SET value = CAST(value AS INTEGER) + 1 "
        f"WHERE key = '{EVIDENCE_GENERATION_KEY}'; END"
        for suffix, event in (
            ("insert", "INSERT"), ("update", "UPDATE"), ("delete", "DELETE"),
        )
    )


# Hard cap on legacy payloads decoded by one stored-name lookup. Rows without a
# canonical payload stored_name are only a pre-normalization legacy shape; the
# completion query decodes at most this many of them. Hitting the cap means the
# lookup could neither find nor exclude a match, so the caller gets an explicit
# "evidence incomplete" outcome instead of a plain "not found" (see
# MaterialEvidenceIncomplete). A future bounded backfill removes this state.
_LEGACY_STORED_NAME_SCAN_LIMIT = 200


class MaterialEvidenceIncomplete(RuntimeError):
    """A bounded lookup could not prove its answer either way.

    Returning "not found" here would turn incomplete evidence into a negative
    fact (for example a business file 404). Callers must surface this state.
    """

    code = "MATERIAL_STORED_NAME_EVIDENCE_INCOMPLETE"

    def __init__(self, message: str, *, detail: str = ""):
        super().__init__(message)
        self.detail = str(detail or "")

DATASET_DELETE_CLAIM_FIELD = "_dataset_delete_claim"
MATERIAL_BATCH_DELETE_CLAIM_FIELD = "_material_batch_delete_claim"
_MATERIAL_ANNOTATION_LIFECYCLE_LOCK = ".material-annotation-lifecycle.lock"
_LIFECYCLE_LOCK_TIMEOUT = 60
_LIFECYCLE_LOCAL = threading.local()
_STATUS_COUNTS_CACHE_LOCK = threading.Lock()
_STATUS_COUNTS_CACHE: OrderedDict[tuple[Any, ...], dict[str, int]] = OrderedDict()
_STATUS_COUNTS_CACHE_LIMIT = 128
_FILTERED_COUNTS_CACHE_LOCK = threading.Lock()
_FILTERED_COUNTS_CACHE: OrderedDict[tuple[Any, ...], int] = OrderedDict()
_FILTERED_COUNTS_CACHE_LIMIT = 128
_ANNOTATION_INDEX_COUNTS_LOCK = threading.Lock()
_ANNOTATION_INDEX_COUNTS: OrderedDict[tuple[Any, ...], tuple[int, int]] = OrderedDict()
_ANNOTATION_INDEX_COUNTS_LIMIT = 128
_SCHEMA = """
CREATE TABLE IF NOT EXISTS material_assignment_receipts (
    task_id TEXT NOT NULL, image_id TEXT NOT NULL,
    outcome TEXT NOT NULL, error TEXT,
    PRIMARY KEY(task_id, image_id)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS materials (
    id TEXT PRIMARY KEY,
    filename TEXT NOT NULL DEFAULT '',
    storage_source_id TEXT NOT NULL DEFAULT 'default_local',
    storage_type TEXT NOT NULL DEFAULT 'local',
    object_key TEXT NOT NULL,
    content_sha256 TEXT NOT NULL DEFAULT '',
    size_bytes INTEGER NOT NULL DEFAULT 0,
    etag TEXT NOT NULL DEFAULT '',
    processing_status TEXT NOT NULL DEFAULT 'pending_decision',
    box_count INTEGER NOT NULL DEFAULT 0,
    annotated INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_materials_source ON materials(storage_source_id, created_at, id);
CREATE INDEX IF NOT EXISTS ix_materials_reference ON materials(storage_source_id, object_key);
CREATE INDEX IF NOT EXISTS ix_materials_status ON materials(processing_status, created_at, id);
CREATE INDEX IF NOT EXISTS ix_materials_source_status ON materials(storage_source_id, processing_status);
CREATE INDEX IF NOT EXISTS ix_materials_filename ON materials(filename COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS ix_materials_created ON materials(created_at, id);
CREATE INDEX IF NOT EXISTS ix_materials_import_batch ON materials(json_extract(payload_json,'$.import_batch_id'),created_at,id);
CREATE INDEX IF NOT EXISTS ix_materials_content_sha256 ON materials(content_sha256) WHERE content_sha256 <> '';
CREATE INDEX IF NOT EXISTS ix_materials_content_sha256_normalized ON materials(lower(trim(content_sha256))) WHERE content_sha256 <> '';
CREATE INDEX IF NOT EXISTS ix_materials_dataset_delete_claim
    ON materials(COALESCE(CAST(json_extract(payload_json, '$.dataset_id') AS TEXT), 'default'),
                 json_extract(payload_json, '$._dataset_delete_claim'))
    WHERE json_extract(payload_json, '$._dataset_delete_claim') IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_materials_dataset
    ON materials(COALESCE(CAST(json_extract(payload_json, '$.dataset_id') AS TEXT), 'default'),
                 created_at, id);
CREATE INDEX IF NOT EXISTS ix_materials_stored_name
    ON materials(json_extract(payload_json, '$.stored_name'));
CREATE TABLE IF NOT EXISTS material_labels (
    material_id TEXT NOT NULL REFERENCES materials(id) ON DELETE CASCADE,
    label_code TEXT NOT NULL,
    box_count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(material_id, label_code)
);
CREATE INDEX IF NOT EXISTS ix_material_labels_code ON material_labels(label_code, material_id);
CREATE TABLE IF NOT EXISTS material_annotation_scopes (
    material_id TEXT NOT NULL REFERENCES materials(id) ON DELETE CASCADE,
    label_code TEXT NOT NULL,
    PRIMARY KEY(material_id, label_code)
);
CREATE INDEX IF NOT EXISTS ix_material_annotation_scopes_code
    ON material_annotation_scopes(label_code, material_id);
CREATE TABLE IF NOT EXISTS material_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
INSERT OR IGNORE INTO material_meta(key, value) VALUES ('revision', '0');
INSERT OR IGNORE INTO material_meta(key, value) VALUES ('evidence_generation', '0');
CREATE TABLE IF NOT EXISTS material_migrations (
    source TEXT PRIMARY KEY,
    signature TEXT NOT NULL,
    imported_count INTEGER NOT NULL,
    imported_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS material_storage_audit (
    task_id TEXT NOT NULL, image_id TEXT NOT NULL, action TEXT NOT NULL,
    old_sha256 TEXT NOT NULL, new_sha256 TEXT NOT NULL, recorded_at TEXT NOT NULL,
    PRIMARY KEY(task_id,image_id)
);
CREATE TABLE IF NOT EXISTS material_retirements (
    task_id TEXT NOT NULL, image_id TEXT NOT NULL, actor_id TEXT NOT NULL,
    storage_source_id TEXT NOT NULL, object_key TEXT NOT NULL, content_sha256 TEXT NOT NULL,
    payload_json TEXT NOT NULL, annotation_json TEXT NOT NULL, retired_at TEXT NOT NULL,
    reclamation_state TEXT NOT NULL DEFAULT 'DEFERRED_SAFETY_UNVERIFIED',
    reclaimed_bytes INTEGER NOT NULL DEFAULT 0 CHECK(reclaimed_bytes=0),
    PRIMARY KEY(task_id,image_id)
);
CREATE INDEX IF NOT EXISTS ix_material_retirements_source
    ON material_retirements(storage_source_id,object_key);
CREATE TABLE IF NOT EXISTS material_cleanup_deferred (
    cleanup_id TEXT PRIMARY KEY, image_id TEXT NOT NULL, owner TEXT NOT NULL,
    payload_json TEXT NOT NULL, last_error TEXT NOT NULL, recorded_at TEXT NOT NULL,
    reclamation_state TEXT NOT NULL DEFAULT 'DEFERRED_SAFETY_UNVERIFIED'
);
"""


@dataclass(frozen=True)
class MaterialPage:
    items: list[dict[str, Any]]
    next_cursor: str | None
    total: int


@dataclass(frozen=True)
class MaterialIdPage:
    items: list[str]
    next_cursor: str | None
    total: int

    def __iter__(self):
        return iter(self.items)


class AnnotationMaterialLifecycleError(RuntimeError):
    """A formal annotation no longer matches its canonical Material identity."""


class AnnotationProjectionConflictError(RuntimeError):
    """The same canonical Annotation version was projected with two identities."""


class MaterialTaskInputConflictError(RuntimeError):
    """A task input can no longer be admitted against canonical Material truth."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = str(code)


@contextmanager
def material_annotation_lifecycle_fence(
    project_path: str | Path, *, timeout: float = _LIFECYCLE_LOCK_TIMEOUT,
):
    """Serialize short Material lifecycle commits with formal Annotation writes.

    The lock carries no business state. Reentrancy is process-thread local so
    existing owners can compose helpers without acquiring the same FileLock
    twice. Other threads and processes still contend on the project lock file.
    """
    lock_path = str(
        (Path(project_path).resolve() / _MATERIAL_ANNOTATION_LIFECYCLE_LOCK)
    )
    held = getattr(_LIFECYCLE_LOCAL, "held", None)
    if held is None:
        held = {}
        _LIFECYCLE_LOCAL.held = held
    current = held.get(lock_path)
    if current is not None:
        current[1] += 1
        try:
            yield
        finally:
            current[1] -= 1
        return
    lock = FileLock(lock_path, timeout=timeout)
    with lock:
        held[lock_path] = [lock, 1]
        try:
            yield
        finally:
            held.pop(lock_path, None)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _basename(value: object) -> str:
    raw = str(value or "")
    if not raw or "\x00" in raw:
        return ""
    if "\\" in raw:
        return PureWindowsPath(raw).name
    return Path(raw).name


def _portable_stored_name(image_id: str, object_key: object, filename: object = "") -> str:
    """Return a collision-safe local working name for externally indexed material.

    Historical external rows may have stored_name="" because no copy lives in project/uploads.
    Legacy dataset/export code still expects a basename, so expose a deterministic image-id name
    without changing the physical storage reference.
    """
    suffix = Path(str(object_key or filename or "")).suffix.lower()
    if not suffix or len(suffix) > 12 or not suffix.startswith(".") or not suffix[1:].isalnum():
        suffix = ".bin"
    return f"{image_id}{suffix}"


def normalize_material(value: Mapping[str, Any]) -> dict[str, Any]:
    row = dict(value)
    image_id = str(row.get("id") or "").strip()
    if not image_id:
        raise ValueError("素材 id 不能为空")
    source_id = str(row.get("storage_source_id") or "default_local").strip()
    storage_type = str(row.get("storage_type") or ("local" if source_id == "default_local" else "remote")).strip().lower()
    stored_name = _basename(row.get("stored_name"))
    if not stored_name and source_id == "default_local":
        stored_name = _basename(row.get("filename"))
    object_key = str(row.get("object_key") or "").replace("\\", "/").lstrip("/")
    if not object_key and stored_name:
        object_key = f"uploads/{stored_name}"
    if not object_key:
        raise ValueError(f"素材 {image_id} 缺少 object_key")
    if ".." in Path(object_key).parts or PureWindowsPath(object_key).drive:
        raise ValueError(f"素材 {image_id} 的 object_key 非法")
    if not stored_name:
        if source_id == "default_local":
            stored_name = Path(object_key).name
        else:
            stored_name = _portable_stored_name(image_id, object_key, row.get("filename"))
    labels = sorted({str(label).strip() for label in row.get("labels") or [] if str(label).strip()})
    row.update({
        "id": image_id,
        "filename": str(row.get("filename") or stored_name or image_id),
        "stored_name": stored_name,
        "storage_source_id": source_id,
        "storage_type": storage_type,
        "object_key": object_key,
        "content_sha256": str(row.get("content_sha256") or "").strip().lower(),
        "size_bytes": max(0, int(row.get("size_bytes") or 0)),
        "etag": str(row.get("etag") or ""),
        "processing_status": str(row.get("processing_status") or "pending_decision"),
        "box_count": max(0, int(row.get("box_count") or 0)),
        "annotated": bool(row.get("annotated") or int(row.get("box_count") or 0) > 0),
        "labels": labels,
        "created_at": str(row.get("created_at") or _now()),
        "updated_at": str(row.get("updated_at") or ""),
    })
    return row


def material_dataset_matches(value: Mapping[str, Any], dataset_id: str | None) -> bool:
    """Canonical dataset membership, including legacy default identities.

    ``default`` accepts missing, null, empty, numeric zero and boolean false
    representations that older JSON import paths wrote.  Non-default IDs remain
    exact string matches; callers must not treat a numeric coincidence as an ID.
    """
    if dataset_id is None:
        return True
    raw = value.get("dataset_id", "default")
    if str(dataset_id) == "default":
        return str(raw or "default") == "default"
    return raw == dataset_id


def encode_material_cursor(created_at: str, image_id: str) -> str:
    raw = json.dumps([created_at, image_id], ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_material_cursor(cursor: str) -> tuple[str, str]:
    try:
        padded = str(cursor) + "=" * (-len(str(cursor)) % 4)
        value = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
        if not isinstance(value, list) or len(value) != 2:
            raise ValueError
        return str(value[0]), str(value[1])
    except Exception as error:
        raise ValueError("invalid material cursor") from error


def _deferred_material_page_sql(
    where: str, *, descending: bool, include_payload: bool, offset: bool,
) -> str:
    """Page narrow indexed identities before reading full material payloads.

    This deliberately keeps the original WHERE and (created_at,id) ordering.
    For ID-only or payload-dependent predicates, a CTE adds overhead without
    avoiding a payload read, so retain the original one-pass query plan.
    """
    order = " DESC" if descending else ""
    sort = f" ORDER BY m.created_at{order}, m.id{order} LIMIT ?"
    if (not include_payload or "m.filename LIKE" in where
            or "json_extract(m.payload_json" in where):
        columns = "m.id, m.created_at, m.payload_json" if include_payload else "m.id, m.created_at"
        return "SELECT " + columns + " FROM materials m" + where + sort + (" OFFSET ?" if offset else "")
    keys = (
        "WITH page_keys AS MATERIALIZED ("
        "SELECT m.id, m.created_at FROM materials m" + where + sort
        + (" OFFSET ?" if offset else "") + ") "
    )
    return (
        keys + "SELECT m.id, m.created_at, m.payload_json FROM page_keys p "
        "JOIN materials m ON m.id=p.id"
        + f" ORDER BY p.created_at{order}, p.id{order}"
    )


# Backward-compatible internal aliases. New cross-module consumers should use
# the public names so cursor ordering has one canonical codec.
_encode_cursor = encode_material_cursor
_decode_cursor = decode_material_cursor


def metadata_evidence_digest(value):
    """Stable metadata evidence digest shared by existing-owner maintenance tools."""
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                    ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def existing_sqlite_reader(path):
    """Open existing SQLite evidence without schema initialization or sidecars."""
    path = Path(path)
    wal, shm = Path(str(path) + "-wal"), Path(str(path) + "-shm")
    for candidate in (path, wal, shm):
        if candidate.is_symlink():
            raise ValueError("unsafe SQLite evidence link")
        try:
            if getattr(candidate.lstat(), "st_file_attributes", 0) & 0x400:
                raise ValueError("unsafe SQLite evidence reparse point")
        except FileNotFoundError:
            pass
    if not path.is_file():
        raise ValueError("existing repository is required")
    if wal.exists() and not shm.is_file():
        raise ValueError("unsupported WAL without existing shared memory")
    suffix = "?mode=ro" + ("&immutable=1" if not wal.exists() else "")
    connection = sqlite3.connect(path.resolve().as_uri() + suffix, uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only=ON")
    return connection


def controlled_material_write_fence(function):
    @wraps(function)
    def fenced(self, *args, **kwargs):
        if os.environ.get("MC_CONTROLLED_LOCAL_MATERIAL_GC") != "1":
            return function(self, *args, **kwargs)
        project = getattr(self, "project_path", args[0] if args else None)
        Path(project).mkdir(parents=True, exist_ok=True)
        with material_annotation_lifecycle_fence(project):
            return function(self, *args, **kwargs)
    return fenced


_ANNOTATION_STATE_SQL = (
    "COALESCE(NULLIF(json_extract(m.payload_json, '$.annotation_state'), ''), "
    "NULLIF(json_extract(m.payload_json, '$.annotation_status'), ''), "
    "CASE WHEN m.annotated <> 0 THEN 'annotated' ELSE 'unannotated' END)"
)


class MaterialRepository:
    @classmethod
    def open_readonly(cls, project_path: str | Path):
        """Read an existing supported index without initialization or migration."""
        owner = cls.__new__(cls)
        owner.project_path = Path(project_path)
        owner.path = owner.project_path / "materials.sqlite3"
        owner._read_only = True
        with closing(owner._connect()) as database:
            if int(database.execute("PRAGMA user_version").fetchone()[0]) not in MATERIAL_READ_SCHEMA_VERSIONS:
                raise ValueError("unsupported read-only material schema")
        return owner

    def __init__(self, project_path: str | Path) -> None:
        self.project_path = Path(project_path)
        self.project_path.mkdir(parents=True, exist_ok=True)
        self.path = self.project_path / "materials.sqlite3"
        self._initialize()
        self._migrate_legacy_json()

    def _connect(self) -> sqlite3.Connection:
        if getattr(self, "_read_only", False):
            database = connect_sqlite(self.path.resolve().as_uri() + "?mode=ro", uri=True, timeout=30, isolation_level=None)
            database.row_factory = sqlite3.Row
            return observe_connection(database)
        database = connect_sqlite(self.path, timeout=30, isolation_level=None)
        database.row_factory = sqlite3.Row
        database.execute("PRAGMA busy_timeout=30000")
        database.execute("PRAGMA foreign_keys=ON")
        return observe_connection(database)

    # Objects that must exist before a read skips initialization. Additive
    # objects are created in place without changing
    # user_version, so an older build can still open the same database.
    _REQUIRED_OBJECTS = (
        'ix_materials_import_batch', 'ix_materials_source_status',
        'material_assignment_receipts', 'ix_materials_stored_name',
        _EVIDENCE_GENERATION_SENTINEL, 'owner_change_log', 'owner_change_meta',
    )

    def _required_objects_present(self, database: sqlite3.Connection) -> bool:
        placeholders = ",".join("?" for _ in self._REQUIRED_OBJECTS)
        rows = database.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('index','table','trigger') "
            f"AND name IN ({placeholders})",
            self._REQUIRED_OBJECTS,
        ).fetchall()
        return len(rows) == len(self._REQUIRED_OBJECTS)

    def _ensure_evidence_generation(self, database: sqlite3.Connection) -> dict[str, object]:
        """Install the evidence generation contract additively (idempotent).

        Tables missing from an older database are skipped; whoever creates one
        later must call this helper in the same transaction. It also records the
        observed evidence-table set, bumping the persisted structure version when
        a table was created, dropped or rebuilt since the last observation.
        """
        database.execute(
            "INSERT OR IGNORE INTO material_meta(key, value) VALUES (?, '0')",
            (EVIDENCE_GENERATION_KEY,),
        )
        present = {
            str(row[0])
            for row in database.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        for table in _EVIDENCE_GENERATION_TABLES:
            if table not in present:
                continue
            for statement in _generation_trigger_statements(table):
                database.execute(statement)
        return self._sync_evidence_structure(database, present)

    def _sync_evidence_structure(
        self, database: sqlite3.Connection, present: set[str],
    ) -> dict[str, object]:
        """Record the observed evidence-table set, bumping its lifecycle version.

        The first observation is the baseline (generation 0, no bump). Every later
        change of the set increments the persisted version, so a snapshot taken
        before the change can never be replayed as if it were newer.
        """
        actual = sorted(
            table for table in _EVIDENCE_STRUCTURE_TABLES if table in present
        )
        recorded_row = database.execute(
            "SELECT value FROM material_meta WHERE key=?", (EVIDENCE_STRUCTURE_KEY,)
        ).fetchone()
        recorded: list[str] | None
        if recorded_row is None:
            recorded = None
        else:
            try:
                recorded = sorted(json.loads(recorded_row[0]))
            except (TypeError, ValueError):
                recorded = None
        generation_row = database.execute(
            "SELECT value FROM material_meta WHERE key=?",
            (EVIDENCE_STRUCTURE_GENERATION_KEY,),
        ).fetchone()
        generation = int(generation_row[0]) if generation_row is not None else 0
        changed = False
        database.execute(
            "INSERT OR IGNORE INTO material_meta(key, value) VALUES (?, '0')",
            (EVIDENCE_STRUCTURE_GENERATION_KEY,),
        )
        if recorded is None:
            database.execute(
                "INSERT INTO material_meta(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (EVIDENCE_STRUCTURE_KEY, json.dumps(actual)),
            )
        elif recorded != actual:
            generation += 1
            changed = True
            database.execute(
                "UPDATE material_meta SET value=? WHERE key=?",
                (str(generation), EVIDENCE_STRUCTURE_GENERATION_KEY),
            )
            database.execute(
                "UPDATE material_meta SET value=? WHERE key=?",
                (json.dumps(actual), EVIDENCE_STRUCTURE_KEY),
            )
        return {"generation": generation, "tables": actual, "changed": changed}

    def reconcile_evidence_structure(self) -> dict[str, object]:
        """Owner-certified structure reconciliation (explicit operator entry).

        A table created or dropped outside the owner write paths (raw SQL or an
        external migration) must be certified here before a U3 export may be
        taken; otherwise the export fails closed with
        ``U3_OWNER_STRUCTURE_UNVERIFIED``.
        """
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                result = self._ensure_evidence_generation(database)
                database.execute("COMMIT")
                return result
            except Exception:
                database.execute("ROLLBACK")
                raise

    def _read_schema_version_fast(self) -> int | None:
        if not self.path.is_file():
            return None
        try:
            with closing(
                sqlite3.connect(self.path, timeout=0.25, isolation_level=None)
            ) as database:
                database.execute("PRAGMA busy_timeout=250")
                version = int(database.execute("PRAGMA user_version").fetchone()[0])
                if version == _SCHEMA_VERSION and not self._required_objects_present(database):
                    return None
                if version == _SCHEMA_VERSION and not self._evidence_structure_matches(database):
                    # Drift (a table created/dropped/rebuilt outside the owner) must
                    # enter _initialize once so the lifecycle version is recorded.
                    return None
                if version == _SCHEMA_VERSION and not self._evidence_generation_triggers_ready(database):
                    # A lazily created evidence table (e.g. negative_pool_operations)
                    # predating the trigger contract must still get its triggers.
                    return None
                if version == _SCHEMA_VERSION and not change_log_ready(database):
                    # A v1 change log without the envelope digest column must enter
                    # the additive initializer once.
                    return None
                return version
        except sqlite3.Error:
            return None

    @staticmethod
    def _evidence_generation_triggers_ready(database: sqlite3.Connection) -> bool:
        """Every EXISTING evidence table must already have its insert trigger."""
        placeholders = ",".join("?" for _ in _EVIDENCE_GENERATION_TABLES)
        missing = database.execute(
            "SELECT COUNT(*) FROM sqlite_master AS t "
            f"WHERE t.type='table' AND t.name IN ({placeholders}) "
            "AND NOT EXISTS (SELECT 1 FROM sqlite_master AS g WHERE g.type='trigger' "
            "AND g.name = t.name || '_evidence_generation_after_insert')",
            _EVIDENCE_GENERATION_TABLES,
        ).fetchone()[0]
        return int(missing) == 0

    @staticmethod
    def _evidence_structure_matches(database: sqlite3.Connection) -> bool:
        recorded_row = database.execute(
            "SELECT value FROM material_meta WHERE key=?", (EVIDENCE_STRUCTURE_KEY,)
        ).fetchone()
        if recorded_row is None:
            return False
        try:
            recorded = sorted(json.loads(recorded_row[0]))
        except (TypeError, ValueError):
            return False
        present = {
            str(row[0])
            for row in database.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        actual = sorted(
            table for table in _EVIDENCE_STRUCTURE_TABLES if table in present
        )
        return recorded == actual

    @controlled_material_write_fence
    def _initialize(self) -> None:
        if self._read_schema_version_fast() == _SCHEMA_VERSION:
            return
        lock = FileLock(
            str(self.path.resolve()) + ".init.lock",
            timeout=_INIT_LOCK_TIMEOUT,
        )
        with lock:
            with closing(self._connect()) as database, database:
                version = int(database.execute("PRAGMA user_version").fetchone()[0])
                if version == _SCHEMA_VERSION and self._required_objects_present(database):
                    # Narrow reconcile only: never re-run the DDL here, so a table
                    # dropped on purpose stays dropped and is recorded as absent.
                    self._ensure_evidence_generation(database)
                    ensure_change_log(
                        database,
                        (MATERIAL_STREAM, NEGATIVE_POOL_STREAM),
                        self.project_path.name,
                    )
                    database.commit()
                    return
                if version > _SCHEMA_VERSION:
                    raise RuntimeError(
                        f"material repository schema {version} is newer than supported {_SCHEMA_VERSION}"
                    )
                mode = str(database.execute("PRAGMA journal_mode").fetchone()[0]).lower()
                if mode != "wal":
                    mode = str(database.execute("PRAGMA journal_mode=WAL").fetchone()[0]).lower()
                if mode != "wal":
                    raise RuntimeError(
                        f"material repository requires WAL mode, got {mode}"
                    )
                # Start the transaction inside executescript, which otherwise
                # commits a pending transaction before running its statements.
                database.executescript("BEGIN IMMEDIATE;\n" + _SCHEMA)
                if version < 2:
                    database.execute(
                        """
                        INSERT OR IGNORE INTO material_annotation_scopes(material_id, label_code)
                        SELECT m.id, CAST(scope.value AS TEXT)
                          FROM materials m, json_each(m.payload_json, '$.annotation_scope') AS scope
                         WHERE trim(CAST(scope.value AS TEXT)) <> ''
                           AND COALESCE(
                               json_extract(m.payload_json, '$.annotation_state'),
                               json_extract(m.payload_json, '$.annotation_status'),
                               ''
                           ) = 'confirmed_empty'
                        """
                    )
                if version < 3:
                    columns = {
                        str(row[1])
                        for row in database.execute(
                            "PRAGMA table_info(material_labels)"
                        ).fetchall()
                    }
                    if "box_count" not in columns:
                        database.execute(
                            "ALTER TABLE material_labels "
                            "ADD COLUMN box_count INTEGER NOT NULL DEFAULT 0"
                        )
                    database.execute(
                        """
                        UPDATE material_labels
                           SET box_count = COALESCE((
                               SELECT CAST(counts.value AS INTEGER)
                                 FROM materials m,
                                      json_each(m.payload_json, '$.label_counts') AS counts
                                WHERE m.id = material_labels.material_id
                                  AND CAST(counts.key AS TEXT) = material_labels.label_code
                                LIMIT 1
                           ), 0)
                        """
                    )
                if version < 4:
                    database.execute("DELETE FROM material_annotation_scopes")
                    database.execute(
                        """
                        INSERT OR IGNORE INTO material_annotation_scopes(material_id, label_code)
                        SELECT m.id, TRIM(CAST(scope.value AS TEXT))
                          FROM materials m, json_each(m.payload_json, '$.annotation_scope') AS scope
                         WHERE TRIM(CAST(scope.value AS TEXT)) <> ''
                        """
                    )
                if version < 7:
                    # Build the expression index within the upgrade transaction.
                    database.execute(
                        "CREATE INDEX IF NOT EXISTS ix_materials_dataset "
                        "ON materials(COALESCE(CAST(json_extract(payload_json, '$.dataset_id') AS TEXT), 'default'), "
                        "created_at, id)"
                    )
                if version < 8:
                    # Schema 8 adds the stored-name expression index. This is an
                    # index-only upgrade: no table, column, payload or business
                    # field changes and no material row is rewritten.
                    database.execute(
                        "CREATE INDEX IF NOT EXISTS ix_materials_stored_name "
                        "ON materials(json_extract(payload_json, '$.stored_name'))"
                    )
                # Additive: the evidence generation key/triggers are installed in
                # the same transaction as any other in-place upgrade, without a
                # schema-version bump.
                self._ensure_evidence_generation(database)
                ensure_change_log(
                    database,
                    (MATERIAL_STREAM, NEGATIVE_POOL_STREAM),
                    self.project_path.name,
                )
                database.execute(f"PRAGMA user_version={_SCHEMA_VERSION}")

    def journal_mode(self) -> str:
        with closing(self._connect()) as database:
            return str(database.execute("PRAGMA journal_mode").fetchone()[0]).lower()

    def current_revision(self) -> int:
        with closing(self._connect()) as database:
            return self._revision(database)

    @staticmethod
    def _row_payload(row: sqlite3.Row) -> dict[str, Any]:
        value = json.loads(row["payload_json"])
        if not isinstance(value, dict):
            raise ValueError("material payload is invalid")
        payload = dict(value)
        if not _basename(payload.get("stored_name")):
            image_id = str(payload.get("id") or "").strip()
            source_id = str(payload.get("storage_source_id") or "default_local").strip()
            object_key = str(payload.get("object_key") or "").replace("\\", "/").lstrip("/")
            if image_id and source_id != "default_local" and object_key:
                payload["stored_name"] = _portable_stored_name(
                    image_id, object_key, payload.get("filename")
                )
            elif object_key:
                payload["stored_name"] = _basename(object_key)
        return payload

    @staticmethod
    def _revision(database: sqlite3.Connection) -> int:
        return int(database.execute("SELECT value FROM material_meta WHERE key = 'revision'").fetchone()[0])

    @staticmethod
    def _bump_revision(database: sqlite3.Connection) -> None:
        database.execute("UPDATE material_meta SET value = CAST(value AS INTEGER) + 1 WHERE key = 'revision'")

    @staticmethod
    def _write_row(
        database: sqlite3.Connection,
        value: Mapping[str, Any],
        *,
        _previous_payload: str | None | object = _UNSET,
    ) -> dict[str, Any]:
        row = normalize_material(value)
        payload_json = json.dumps(
            row, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        if _previous_payload is _UNSET:
            previous = database.execute(
                "SELECT payload_json FROM materials WHERE id=?", (row["id"],)
            ).fetchone()
            previous_payload = str(previous[0]) if previous is not None else None
        else:
            previous_payload = _previous_payload
        if os.environ.get("MC_CONTROLLED_LOCAL_MATERIAL_GC") == "1" and row["storage_source_id"] == "default_local":
            existing = database.execute("SELECT storage_source_id,object_key FROM materials WHERE id=?", (row["id"],)).fetchone()
            if existing is None or tuple(existing) != (row["storage_source_id"], row["object_key"]):
                project = Path(database.execute("PRAGMA database_list").fetchone()[2]).parent
                original = project / row["object_key"]
                if not original.is_file() or not original.resolve().is_relative_to(project.resolve()):
                    raise ValueError("controlled local reference requires an existing canonical source")
                current = project
                for part in Path(row["object_key"]).parts:
                    current = current / part
                    if current.is_symlink() or getattr(current.lstat(), "st_file_attributes", 0) & 0x400:
                        raise ValueError("controlled local reference cannot traverse a link")
        database.execute(
            """
            INSERT INTO materials
            (id, filename, storage_source_id, storage_type, object_key, content_sha256,
             size_bytes, etag, processing_status, box_count, annotated, created_at,
             updated_at, payload_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              filename=excluded.filename, storage_source_id=excluded.storage_source_id,
              storage_type=excluded.storage_type, object_key=excluded.object_key,
              content_sha256=excluded.content_sha256, size_bytes=excluded.size_bytes,
              etag=excluded.etag, processing_status=excluded.processing_status,
              box_count=excluded.box_count, annotated=excluded.annotated,
              created_at=excluded.created_at, updated_at=excluded.updated_at,
              payload_json=excluded.payload_json
            """,
            (
                row["id"], row["filename"], row["storage_source_id"], row["storage_type"],
                row["object_key"], row["content_sha256"], row["size_bytes"], row["etag"],
                row["processing_status"], row["box_count"], int(row["annotated"]),
                row["created_at"], row["updated_at"], payload_json,
            ),
        )
        database.execute("DELETE FROM material_labels WHERE material_id = ?", (row["id"],))
        raw_label_counts = (
            row.get("label_counts")
            if isinstance(row.get("label_counts"), Mapping)
            else {}
        )
        database.executemany(
            "INSERT INTO material_labels(material_id, label_code, box_count) "
            "VALUES (?, ?, ?)",
            (
                (
                    row["id"],
                    label,
                    max(0, int(raw_label_counts.get(label) or 0)),
                )
                for label in row["labels"]
            ),
        )
        scopes = sorted({
            str(label).strip()
            for label in row.get("annotation_scope") or []
            if str(label).strip()
        })
        database.execute(
            "DELETE FROM material_annotation_scopes WHERE material_id = ?",
            (row["id"],),
        )
        database.executemany(
            "INSERT INTO material_annotation_scopes(material_id, label_code) VALUES (?, ?)",
            ((row["id"], label) for label in scopes),
        )
        if previous_payload != payload_json and change_log_ready(database):
            append_material_event(
                database,
                row,
                project_id=project_id_for_database(database),
            )
        return row

    @controlled_material_write_fence
    def _migrate_legacy_json(self) -> None:
        legacy = self.project_path / "images.json"
        if not legacy.is_file():
            return
        # Fast-path the common steady state before touching a potentially large
        # legacy JSON file. The same predicates are rechecked inside the writer
        # transaction below, so this optimization cannot reintroduce the race.
        with closing(self._connect()) as database:
            migrated = database.execute(
                "SELECT 1 FROM material_migrations WHERE source = 'images.json'"
            ).fetchone()
            existing = int(
                database.execute("SELECT COUNT(*) FROM materials").fetchone()[0]
            )
        if migrated or existing:
            return

        stat = legacy.stat()
        signature = f"{stat.st_size}:{stat.st_mtime_ns}"
        value = json.loads(legacy.read_text(encoding="utf-8"))
        rows = value.get("items", []) if isinstance(value, dict) else value
        if not isinstance(rows, list):
            raise ValueError("images.json 必须是数组")
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                # Recheck after acquiring the writer transaction. Concurrent
                # process startup may have completed the migration after this
                # process read the legacy JSON but before BEGIN IMMEDIATE won.
                migrated = database.execute(
                    "SELECT 1 FROM material_migrations WHERE source = 'images.json'"
                ).fetchone()
                existing = int(
                    database.execute("SELECT COUNT(*) FROM materials").fetchone()[0]
                )
                if migrated or existing:
                    database.execute("ROLLBACK")
                    return
                for source in rows:
                    self._write_row(database, source, _previous_payload=None)
                if rows:
                    self._bump_revision(database)
                imported_at = _now()
                database.execute(
                    "INSERT INTO material_migrations(source, signature, imported_count, imported_at) VALUES (?, ?, ?, ?)",
                    ("images.json", signature, len(rows), imported_at),
                )
                append_evidence_event(
                    database, "materials", "material_migrations",
                    {
                        "source": "images.json", "signature": signature,
                        "imported_count": len(rows), "imported_at": imported_at,
                    },
                    project_id=self.project_path.name,
                )
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise

    def read(self) -> MaterialSnapshot:
        with closing(self._connect()) as database:
            revision = self._revision(database)
            rows = database.execute("SELECT payload_json FROM materials ORDER BY created_at, id").fetchall()
        return MaterialSnapshot(revision=revision, rows=[self._row_payload(row) for row in rows])

    def list_all_ids(self) -> list[str]:
        """All material ids in canonical order without hydrating payload JSON.

        Legacy callers that only need counts or a set of identities must not pay
        for decoding every metadata document.
        """
        with closing(self._connect()) as database:
            rows = database.execute(
                "SELECT id FROM materials ORDER BY created_at, id"
            ).fetchall()
        return [str(row["id"]) for row in rows]

    def get(self, image_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as database:
            row = database.execute("SELECT payload_json FROM materials WHERE id = ?", (str(image_id),)).fetchone()
        return self._row_payload(row) if row else None

    def has_retired_storage_identity(self, image_id: str, storage_source_id: str, object_key: str) -> bool:
        with closing(self._connect()) as database:
            return database.execute(
                'SELECT 1 FROM material_retirements WHERE storage_source_id=? AND object_key=? AND image_id=? LIMIT 1',
                (storage_source_id, object_key, image_id),
            ).fetchone() is not None

    def find_by_stored_name(
        self, stored_name: str, *, limit: int = 2,
    ) -> list[dict[str, Any]]:
        """Resolve one business-file name without hydrating the project catalog.

        The primary lookup is an exact comparison on the indexed
        ``payload['stored_name']`` expression and is bounded by ``limit`` (and by
        its ``ORDER BY created_at, id`` prefix), so a single business-file
        request never reads the whole catalog.

        Rows written before ``stored_name`` became part of the payload have no
        canonical value to compare, yet ``_row_payload`` still derives one from
        ``object_key``.  ONE legacy completion query therefore looks at rows
        whose canonical stored name is absent, decodes at most
        ``_LEGACY_STORED_NAME_SCAN_LIMIT`` of them and keeps only exact matches.

        That fallback is bounded, and hitting the cap is reported as
        :class:`MaterialEvidenceIncomplete`: at that point the lookup could
        neither prove the name unique nor prove it absent, so it must not be
        turned into a plain "not found".  A below-cap scan is complete evidence
        and returns the ordered rows (possibly empty).

        Returned rows are ordered by ``(created_at, id)`` ascending and truncated
        to the clamped ``limit`` (1..50).
        """
        name = _basename(stored_name)
        if not name:
            return []
        bounded = max(1, min(50, int(limit)))
        selected: dict[str, tuple[str, str, dict[str, Any]]] = {}
        cap_hit = False
        with closing(self._connect()) as database:
            rows = database.execute(
                "SELECT id, created_at, payload_json FROM materials "
                "WHERE json_extract(payload_json, '$.stored_name') = ? "
                "ORDER BY created_at, id LIMIT ?",
                (name, bounded),
            ).fetchall()
            for row in rows:
                image_id = str(row["id"])
                selected[image_id] = (
                    str(row["created_at"]), image_id, self._row_payload(row),
                )
            if len(selected) < bounded:
                # "Canonical stored name absent" means the payload field is a
                # missing key, JSON null or the empty string.  This IS NULL /
                # = '' form selects exactly the same rows as the equivalent
                # COALESCE(CAST(json_extract(...) AS TEXT), '') = '' predicate,
                # but it is servable by ix_materials_stored_name instead of a
                # full payload scan.  The LIMIT still caps decoded legacy rows.
                legacy_rows = database.execute(
                    "SELECT id, created_at, payload_json FROM materials "
                    "WHERE json_extract(payload_json, '$.stored_name') IS NULL "
                    "   OR json_extract(payload_json, '$.stored_name') = '' "
                    "ORDER BY created_at, id LIMIT ?",
                    (_LEGACY_STORED_NAME_SCAN_LIMIT,),
                ).fetchall()
                cap_hit = len(legacy_rows) >= _LEGACY_STORED_NAME_SCAN_LIMIT
                for row in legacy_rows:
                    image_id = str(row["id"])
                    if image_id in selected:
                        continue
                    payload = self._row_payload(row)
                    if payload.get("stored_name") != name:
                        continue
                    selected[image_id] = (
                        str(row["created_at"]), image_id, payload,
                    )
                    if len(selected) >= bounded:
                        break
        if cap_hit:
            raise MaterialEvidenceIncomplete(
                "stored-name lookup exceeded its bounded legacy scan",
                detail=(
                    f"project={self.project_path.name} canonical_lookup_matches="
                    f"{len(selected)} legacy_scan_cap={_LEGACY_STORED_NAME_SCAN_LIMIT}"
                ),
            )
        ordered = sorted(selected.values(), key=lambda item: (item[0], item[1]))
        return [payload for _, _, payload in ordered[:bounded]]

    def _dataset_delete_claims(self, database, dataset_id=None) -> list[dict[str, Any]]:
        # Pin the sparse index: choosing the created_at index to satisfy ORDER
        # BY would otherwise permit a full-table walk on every image admission.
        query = (
            "SELECT payload_json FROM materials INDEXED BY ix_materials_dataset_delete_claim "
            "WHERE json_extract(payload_json, '$._dataset_delete_claim') IS NOT NULL "
        )
        parameters = ()
        if dataset_id is not None:
            # Missing/empty/false legacy identities belong to default under
            # the existing Python predicate; filter candidates exactly below.
            keys = ("default", "", "0", "0.0") if str(dataset_id) == "default" else (str(dataset_id),)
            if str(dataset_id) == "True":
                keys = ("True", "1")
            query += ("AND COALESCE(CAST(json_extract(payload_json, '$.dataset_id') AS TEXT), 'default') "
                      "IN (" + ",".join("?" for _ in keys) + ") ")
            parameters = keys
        stored = database.execute(query + "ORDER BY created_at,id", parameters).fetchall()
        rows = [self._row_payload(row) for row in stored]
        return [row for row in rows if row.get(DATASET_DELETE_CLAIM_FIELD) and (
            dataset_id is None or str(row.get("dataset_id") or "default") == str(dataset_id)
        )]

    def list_dataset_delete_claims(self, dataset_id=None) -> list[dict[str, Any]]:
        """Read only marked metadata; observe other processes without a cache."""
        with closing(self._connect()) as database:
            return self._dataset_delete_claims(database, dataset_id)

    @controlled_material_write_fence
    def clear_orphan_dataset_delete_claims(self, dataset_id, valid_tokens) -> list[str]:
        """Caller retains its dataset lock and journal/active-token checks.

        The common unmarked path stays read-only. Re-read under the writer
        transaction before changing any row so newer claims/metadata survive.
        """
        dataset_id = str(dataset_id or "default")
        valid_tokens = set(valid_tokens)
        if not any(row[DATASET_DELETE_CLAIM_FIELD] not in valid_tokens
                   for row in self.list_dataset_delete_claims(dataset_id)):
            return []
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                changed = []
                for row in self._dataset_delete_claims(database, dataset_id):
                    if row[DATASET_DELETE_CLAIM_FIELD] in valid_tokens:
                        continue
                    row.pop(DATASET_DELETE_CLAIM_FIELD)
                    self._write_row(database, row)
                    changed.append(str(row["id"]))
                if changed:
                    self._bump_revision(database)
                database.execute("COMMIT")
                return changed
            except Exception:
                database.execute("ROLLBACK")
                raise

    def duplicate_content_groups(self) -> dict[str, list[str]]:
        """Indexed duplicate-image identities, shared by project audits.

        Hashes come from canonical MaterialRepository, not annotation previews.
        This read-only query does not inspect or materialize image objects.
        """
        groups: dict[str, list[str]] = {}
        with closing(self._connect()) as database:
            rows = database.execute(
                "SELECT lower(trim(m.content_sha256)) AS digest,m.id "
                "FROM materials m JOIN ("
                " SELECT lower(trim(content_sha256)) AS digest FROM materials "
                " WHERE trim(content_sha256)<>'' GROUP BY lower(trim(content_sha256)) HAVING COUNT(*)>1"
                ") d ON lower(trim(m.content_sha256))=d.digest "
                "ORDER BY digest,m.id"
            ).fetchall()
        for row in rows:
            groups.setdefault(str(row["digest"]), []).append(str(row["id"]))
        return groups

    def get_by_content_sha256(self, content_sha256: str) -> dict[str, Any] | None:
        content_sha256 = str(content_sha256 or "").strip().lower()
        if (
            len(content_sha256) != 64
            or any(ch not in "0123456789abcdef" for ch in content_sha256)
        ):
            return None
        with closing(self._connect()) as database:
            row = database.execute(
                "SELECT payload_json FROM materials "
                "WHERE lower(trim(content_sha256))=? ORDER BY created_at,id LIMIT 1",
                (content_sha256,),
            ).fetchone()
        return self._row_payload(row) if row else None

    def get_many(self, image_ids: Iterable[str]) -> list[dict[str, Any]]:
        ids = list(dict.fromkeys(str(value) for value in image_ids if str(value)))
        if not ids:
            return []
        placeholders = ",".join("?" for _ in ids)
        with closing(self._connect()) as database:
            rows = database.execute(
                f"SELECT id, payload_json FROM materials WHERE id IN ({placeholders})", ids
            ).fetchall()
        by_id = {str(row["id"]): self._row_payload(row) for row in rows}
        return [by_id[image_id] for image_id in ids if image_id in by_id]

    def consume_many(
        self,
        image_ids: Iterable[str],
        consume: Callable[[list[str], dict[str, dict[str, Any]]], None],
        *,
        chunk_size: int = MATERIAL_READ_CHUNK,
    ) -> None:
        """Read ids in bounded chunks over a single connection.

        ``consume(chunk_ids, rows_by_id)`` is called once per chunk in input
        order. This exists for selection-sized reads (a frozen 20k/30k
        selection): ``get_many`` builds one ``IN`` list for every id, which
        risks the SQLite bound-parameter ceiling and holds every payload in
        memory at once. Missing ids keep the existing "absent from the dict"
        semantics, so a caller that needs ``{}`` for a missing id still gets it.
        """
        ids = list(dict.fromkeys(str(value) for value in image_ids if str(value)))
        size = max(1, int(chunk_size))
        if not ids:
            return
        with closing(self._connect()) as database:
            for offset in range(0, len(ids), size):
                chunk = ids[offset:offset + size]
                placeholders = ",".join("?" for _ in chunk)
                rows = database.execute(
                    f"SELECT id, payload_json FROM materials WHERE id IN ({placeholders})",
                    chunk,
                ).fetchall()
                consume(chunk, {str(row["id"]): self._row_payload(row) for row in rows})

    def assert_task_input_admission(
        self,
        image_ids: Iterable[str],
        *,
        expected_inputs: Sequence[Mapping[str, Any]] | None = None,
    ) -> None:
        """Revalidate task inputs inside the shared Material lifecycle fence.

        Storage I/O and expensive snapshot construction belong outside this
        method.  This is the final short commit-time check before an input task
        becomes durable, and therefore validates only canonical Material truth
        plus any already-frozen identity evidence.
        """
        ids = list(dict.fromkeys(
            str(value).strip() for value in image_ids if str(value).strip()
        ))
        expected_by_id = {
            str(item.get("image_id") or item.get("id") or "").strip(): dict(item)
            for item in (expected_inputs or ())
            if isinstance(item, Mapping)
            and str(item.get("image_id") or item.get("id") or "").strip()
        }
        if expected_by_id and set(expected_by_id) != set(ids):
            raise MaterialTaskInputConflictError(
                "MATERIAL_INPUT_IDENTITY_CHANGED",
                "frozen task input identity does not match the admitted material selection",
            )
        with material_annotation_lifecycle_fence(self.project_path):
            for offset in range(0, len(ids), 500):
                chunk = ids[offset:offset + 500]
                rows = self.get_many(chunk)
                by_id = {str(row.get("id") or ""): row for row in rows}
                for image_id in chunk:
                    row = by_id.get(image_id)
                    if row is None:
                        raise MaterialTaskInputConflictError(
                            "MATERIAL_INPUT_UNAVAILABLE",
                            f"material {image_id} does not exist",
                        )
                    if (
                        row.get(DATASET_DELETE_CLAIM_FIELD)
                        or row.get(MATERIAL_BATCH_DELETE_CLAIM_FIELD)
                    ):
                        raise MaterialTaskInputConflictError(
                            "MATERIAL_DELETE_IN_PROGRESS",
                            f"material {image_id} is being deleted",
                        )
                    if row.get("source_available") is False:
                        raise MaterialTaskInputConflictError(
                            "MATERIAL_INPUT_UNAVAILABLE",
                            f"material {image_id} source is unavailable",
                        )
                    expected = expected_by_id.get(image_id)
                    if expected is None:
                        continue
                    current_identity = (
                        str(row.get("storage_source_id") or ""),
                        str(row.get("object_key") or ""),
                        int(row.get("size_bytes") or 0),
                        str(row.get("content_sha256") or "").strip().lower(),
                    )
                    expected_identity = (
                        str(expected.get("storage_source_id") or ""),
                        str(expected.get("object_key") or ""),
                        int(expected.get("size_bytes") or 0),
                        str(expected.get("sha256") or expected.get("content_sha256") or "")
                        .strip()
                        .lower(),
                    )
                    if current_identity != expected_identity:
                        raise MaterialTaskInputConflictError(
                            "MATERIAL_INPUT_IDENTITY_CHANGED",
                            f"material {image_id} changed after its task input was frozen",
                        )

    def assert_formal_annotation_admission(
        self, expected_content_sha256_by_id: Mapping[str, str | None],
    ) -> dict[str, dict[str, Any]]:
        """Return current Material rows only when a formal GT commit is safe.

        Callers may omit an expected digest to bind an internal operation to
        the generation current at commit time. User/candidate flows pass their
        frozen digest so an H1 decision cannot be committed against H2.
        """
        expected = {
            str(image_id): (
                str(content_sha256 or "").strip().lower() or None
            )
            for image_id, content_sha256 in expected_content_sha256_by_id.items()
            if str(image_id)
        }
        if len(expected) > 500:
            raise ValueError("formal annotation admission is limited to 500 image ids")
        with material_annotation_lifecycle_fence(self.project_path):
            rows = self.get_many(expected)
            by_id = {str(row.get("id") or ""): row for row in rows}
            for image_id, expected_hash in expected.items():
                row = by_id.get(image_id)
                if row is None:
                    raise AnnotationMaterialLifecycleError(
                        f"material {image_id} does not exist"
                    )
                if (
                    row.get(DATASET_DELETE_CLAIM_FIELD)
                    or row.get(MATERIAL_BATCH_DELETE_CLAIM_FIELD)
                ):
                    raise AnnotationMaterialLifecycleError(
                        f"material {image_id} is being deleted"
                    )
                if row.get("source_available") is False:
                    raise AnnotationMaterialLifecycleError(
                        f"material {image_id} source is unavailable"
                    )
                current_hash = str(row.get("content_sha256") or "").strip().lower()
                if expected_hash is not None and expected_hash != current_hash:
                    raise AnnotationMaterialLifecycleError(
                        f"material {image_id} content changed"
                    )
            return by_id

    def find_existing_content_hashes(self, hashes: Iterable[str]) -> set[str]:
        """Return normalized content SHA256 values already indexed by the repository."""
        existing: set[str] = set()
        pending: set[str] = set()

        def fetch_pending(database: sqlite3.Connection) -> None:
            if not pending:
                return
            batch = tuple(pending)
            database.executemany(
                "INSERT OR IGNORE INTO material_content_hash_lookup(content_sha256) VALUES (?)",
                ((content_hash,) for content_hash in batch),
            )
            placeholders = ",".join("?" for _ in batch)
            unchecked = tuple(
                str(row["content_sha256"])
                for row in database.execute(
                    "SELECT content_sha256 FROM material_content_hash_lookup "
                    f"WHERE processed = 0 AND content_sha256 IN ({placeholders})",
                    batch,
                ).fetchall()
            )
            if not unchecked:
                pending.clear()
                return
            lookup_placeholders = ",".join("?" for _ in unchecked)
            rows = database.execute(
                "SELECT DISTINCT content_sha256 FROM materials "
                f"WHERE content_sha256 <> '' AND content_sha256 IN ({lookup_placeholders})",
                unchecked,
            ).fetchall()
            exact_matches = {str(row["content_sha256"]).strip().lower() for row in rows}
            existing.update(exact_matches)
            unmatched = tuple(content_hash for content_hash in unchecked if content_hash not in exact_matches)
            if unmatched:
                normalized_placeholders = ",".join("?" for _ in unmatched)
                normalized_rows = database.execute(
                    "SELECT DISTINCT lower(trim(content_sha256)) AS content_sha256 FROM materials "
                    "WHERE content_sha256 <> '' "
                    f"AND lower(trim(content_sha256)) IN ({normalized_placeholders})",
                    unmatched,
                ).fetchall()
                existing.update(str(row["content_sha256"]).strip().lower() for row in normalized_rows)
            database.execute(
                "UPDATE material_content_hash_lookup SET processed = 1 "
                f"WHERE content_sha256 IN ({lookup_placeholders})",
                unchecked,
            )
            pending.clear()

        with closing(self._connect()) as database:
            database.execute("PRAGMA temp_store=FILE")
            database.execute(
                "CREATE TEMP TABLE material_content_hash_lookup ("
                "content_sha256 TEXT PRIMARY KEY, processed INTEGER NOT NULL DEFAULT 0"
                ") WITHOUT ROWID"
            )
            for value in hashes:
                content_hash = str(value or "").strip().lower()
                if not content_hash or content_hash in existing:
                    continue
                pending.add(content_hash)
                if len(pending) == 500:
                    fetch_pending(database)
            fetch_pending(database)
        return existing

    def find_existing_storage_references(
        self, references: Iterable[tuple[object, object]],
    ) -> set[tuple[str, str]]:
        """Return exact source/object-key pairs already present, in bounded batches."""
        existing: set[tuple[str, str]] = set()
        pending: set[tuple[str, str]] = set()

        with closing(self._connect()) as database:
            database.execute("PRAGMA temp_store=FILE")
            database.execute(
                "CREATE TEMP TABLE requested_material_references ("
                "storage_source_id TEXT NOT NULL, object_key TEXT NOT NULL, "
                "PRIMARY KEY(storage_source_id, object_key)) WITHOUT ROWID"
            )

            def fetch_pending() -> None:
                if not pending:
                    return
                database.executemany(
                    "INSERT OR IGNORE INTO requested_material_references VALUES (?, ?)",
                    pending,
                )
                existing.update(
                    (str(row[0]), str(row[1]))
                    for row in database.execute(
                        "SELECT DISTINCT m.storage_source_id, m.object_key "
                        "FROM materials m JOIN requested_material_references r "
                        "ON r.storage_source_id=m.storage_source_id AND r.object_key=m.object_key"
                    )
                )
                database.execute("DELETE FROM requested_material_references")
                pending.clear()

            for source_id, object_key in references:
                reference = (str(source_id or "").strip(), str(object_key or ""))
                if not reference[0] or not reference[1] or reference in existing:
                    continue
                pending.add(reference)
                if len(pending) == 500:
                    fetch_pending()
            fetch_pending()
        return existing

    @staticmethod
    def _filters(
        filters: MaterialFilters | Mapping[str, Any] | None = None, **legacy_filters: Any,
    ) -> tuple[list[str], list[Any]]:
        """Build the sole authoritative SQL predicate for material selections."""
        if filters is not None and legacy_filters:
            raise ValueError("pass either filters or keyword filters, not both")
        selected = MaterialFilters.from_mapping(filters if filters is not None else legacy_filters)
        clauses: list[str] = []
        params: list[Any] = []
        if selected.query:
            clauses.append("m.filename LIKE ? COLLATE NOCASE")
            params.append(f"%{selected.query}%")
        if selected.storage_source_ids:
            clauses.append("m.storage_source_id IN (" + ",".join("?" for _ in selected.storage_source_ids) + ")")
            params.extend(selected.storage_source_ids)
        if selected.processing_status:
            normalized_status = selected.processing_status
            if normalized_status == "unprocessed":
                clauses.append("m.processing_status IN ('unprocessed','pending_decision','cleaning')")
            else:
                clauses.append("m.processing_status = ?")
                params.append(normalized_status)
        if selected.split:
            clauses.append("COALESCE(json_extract(m.payload_json, '$.split'), 'unassigned') = ?")
            params.append(selected.split)
        if selected.annotated is not None:
            clauses.append("m.annotated = ?")
            params.append(int(selected.annotated))
        if selected.dataset_id:
            clauses.append("COALESCE(NULLIF(json_extract(m.payload_json,'$.dataset_id'),''),'default') = ?")
            params.append(selected.dataset_id)
        if selected.source_batch_id:
            if selected.source_batch_image_ids:
                clauses.append("(json_extract(m.payload_json,'$.import_batch_id') = ? OR m.id IN (SELECT value FROM json_each(?)))")
                params.extend([selected.source_batch_id,json.dumps(selected.source_batch_image_ids)])
            else:
                clauses.append("json_extract(m.payload_json,'$.import_batch_id') = ?")
                params.append(selected.source_batch_id)
        if selected.created_from:
            clauses.append('m.created_at >= ?'); params.append(selected.created_from)
        if selected.created_to:
            from datetime import date, timedelta
            clauses.append('m.created_at < ?'); params.append((date.fromisoformat(selected.created_to)+timedelta(days=1)).isoformat())
        if selected.quality_status == 'pending_decision':
            clauses.append("m.processing_status IN ('unprocessed','pending_decision')")
        elif selected.quality_status == 'processed':
            clauses.append("m.processing_status='processed'")
        elif selected.quality_status == 'issue':
            clauses.append("json_extract(m.payload_json,'$.quality_status')='issue'")
        review_flags = "(COALESCE(json_extract(m.payload_json,'$.annotation_needs_review'),0)<>0 OR COALESCE(json_extract(m.payload_json,'$.external_annotation_needs_review'),0)<>0 OR COALESCE(json_extract(m.payload_json,'$.needs_review'),0)<>0)"
        if selected.annotation_state == 'needs_review':
            clauses.append(review_flags)
        elif selected.annotation_state == "partial":
            # A virtual view of positive GT whose review scope does not cover all
            # requested labels, never a new persisted annotation state.
            clauses.append(f"NOT {review_flags}")
            clauses.append("m.annotated <> 0")
            clauses.append("NOT EXISTS (SELECT 1 FROM material_annotation_scopes s WHERE s.material_id=m.id AND s.label_code='*')")
            if selected.partial_labels:
                clauses.append("EXISTS (SELECT 1 FROM json_each(?) needed WHERE NOT EXISTS (SELECT 1 FROM material_annotation_scopes s WHERE s.material_id=m.id AND s.label_code=needed.value))")
                params.append(json.dumps(list(selected.partial_labels)))
            else:
                clauses.append("0")
        elif selected.annotation_state:
            clauses.append(f"{_ANNOTATION_STATE_SQL} = ?")
            params.append(selected.annotation_state)
            clauses.append(f"NOT {review_flags}")
        if selected.sample_kind == 'positive':
            # Positive browse uses formal GT state, never the AI-candidate or
            # merely non-empty box projection. box_count is a secondary guard
            # against a stale ``annotated`` status without a concrete target.
            clauses.append(f"{_ANNOTATION_STATE_SQL} = 'annotated'")
            clauses.append("m.box_count > 0")
            clauses.append(f"NOT {review_flags}")
        elif selected.sample_kind == 'negative':
            # Only an explicit formal confirmed-empty state is a negative
            # sample. Unannotated, empty AI candidates and zero-box drafts are
            # deliberately not included by this project-level browse filter.
            clauses.append(f"{_ANNOTATION_STATE_SQL} = 'confirmed_empty'")
            clauses.append(f"NOT {review_flags}")
        if selected.labels:
            placeholders = ",".join("?" for _ in selected.labels)
            # A label absent from the whole library cannot match any material.
            # The non-correlated probe states that as a constant predicate so the
            # planner can prove an empty intersection without scanning the whole
            # filtered pool first; it is implied by the per-material predicate
            # below, so the matched set and counts stay exactly the same.
            clauses.append(
                "EXISTS (SELECT 1 FROM material_labels WHERE label_code IN ("
                + placeholders + "))"
            )
            params.extend(selected.labels)
            clauses.append(
                "EXISTS (SELECT 1 FROM material_labels ml WHERE ml.material_id = m.id AND ml.label_code IN ("
                + placeholders + "))"
            )
            params.extend(selected.labels)
        return clauses, params

    def count(self, **filters: Any) -> int:
        return self.count_filtered(filters)

    def summary(self) -> dict[str, int]:
        """Reuse the revision-keyed material counters for F5/bootstrap summaries."""
        counts = self.processing_status_counts()
        return {key: counts[key] for key in ("total", "annotated", "boxes", "revision")}

    def annotation_counts(self, filters: MaterialFilters) -> dict[str, int]:
        clauses, params = self._filters(filters)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        states = ("annotated", "unannotated", "confirmed_empty")
        with closing(self._connect()) as database:
            row = database.execute(
                "SELECT COUNT(*) AS total, "
                + ", ".join(f"COUNT(CASE WHEN state = '{state}' THEN 1 END) AS {state}" for state in states)
                + f" FROM (SELECT {_ANNOTATION_STATE_SQL} AS state FROM materials m{where}) annotated_rows",
                params,
            ).fetchone()
        return {**dict(row), "unknown": row["total"] - sum(row[state] for state in states)}

    def count_filtered(self, filters: MaterialFilters | Mapping[str, Any] | None = None) -> int:
        clauses, params = self._filters(filters)
        with closing(self._connect()) as database:
            database.execute("BEGIN")
            try:
                value = self._count_filtered_snapshot(database, clauses, params)
                database.execute("COMMIT")
                return value
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise

    @stage("material.filtered_count")
    def _count_filtered_snapshot(self, database, clauses, params) -> int:
        """Reuse one exact count only while the authoritative Material revision agrees.

        Never cache a result independently of project DB identity and revision;
        an external worker's completed write invalidates the next read.
        """
        stat = self.path.stat()
        key = (str(self.path.resolve()), stat.st_dev, stat.st_ino,
               self._revision(database), tuple(clauses), tuple(params))
        with _FILTERED_COUNTS_CACHE_LOCK:
            cached = _FILTERED_COUNTS_CACHE.get(key)
            if cached is not None:
                _FILTERED_COUNTS_CACHE.move_to_end(key)
                count("material_filtered_count_cache_hits")
                return cached
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        total = int(database.execute("SELECT COUNT(*) FROM materials m" + where, params).fetchone()[0])
        with _FILTERED_COUNTS_CACHE_LOCK:
            _FILTERED_COUNTS_CACHE[key] = total
            _FILTERED_COUNTS_CACHE.move_to_end(key)
            while len(_FILTERED_COUNTS_CACHE) > _FILTERED_COUNTS_CACHE_LIMIT:
                _FILTERED_COUNTS_CACHE.popitem(last=False)
        return total

    @stage("material.annotation_index_counts")
    def annotation_index_counts(self) -> tuple[int, int]:
        """Return ``(pending, total)`` without hydrating material payloads.

        Same predicate as the legacy Python check ``not row["annotation_summary_at"]``:
        a missing, SQL NULL or empty summary means the projection is pending.
        The aggregate is revision-keyed so the status endpoint's polling loop
        does not re-scan 200k payloads while nothing changed.
        """
        stat = self.path.stat()
        with closing(self._connect()) as database:
            revision = self._revision(database)
            key = (str(self.path.resolve()), stat.st_dev, stat.st_ino, revision)
            with _ANNOTATION_INDEX_COUNTS_LOCK:
                cached = _ANNOTATION_INDEX_COUNTS.get(key)
                if cached is not None:
                    _ANNOTATION_INDEX_COUNTS.move_to_end(key)
            if cached is not None:
                return cached
            row = database.execute(
                "SELECT COUNT(*) AS total, "
                "COALESCE(SUM(CASE WHEN COALESCE(json_extract(payload_json,'$.annotation_summary_at'),'')='' "
                "THEN 1 ELSE 0 END),0) AS pending FROM materials"
            ).fetchone()
        result = (int(row["pending"]), int(row["total"]))
        with _ANNOTATION_INDEX_COUNTS_LOCK:
            _ANNOTATION_INDEX_COUNTS[key] = result
            _ANNOTATION_INDEX_COUNTS.move_to_end(key)
            while len(_ANNOTATION_INDEX_COUNTS) > _ANNOTATION_INDEX_COUNTS_LIMIT:
                _ANNOTATION_INDEX_COUNTS.popitem(last=False)
        return result

    @stage("material.status_counts")
    def processing_status_counts(self, storage_source_ids: Sequence[str] | None = None) -> dict[str, int]:
        """One read-only, revision-keyed projection for material summary counters.

        Only the two status badges respect the storage source filter; the
        dashboard totals always span every source. Search/labels constrain the
        visible page, not these counters. A revision change invalidates the
        bounded cross-request cache, including writes by other workers.
        """
        sources = tuple(sorted(set(str(item) for item in (storage_source_ids or ()) if str(item))))
        stat = self.path.stat()
        with closing(self._connect()) as database:
            database.execute("BEGIN")
            try:
                revision = self._revision(database)
                key = (str(self.path.resolve()), stat.st_dev, stat.st_ino, revision, sources)
                with _STATUS_COUNTS_CACHE_LOCK:
                    cached = _STATUS_COUNTS_CACHE.get(key)
                    if cached is not None:
                        _STATUS_COUNTS_CACHE.move_to_end(key)
                if cached is not None:
                    database.execute("COMMIT")
                    return dict(cached)
                status_source_clause = ""
                if sources:
                    status_source_clause = "m.storage_source_id IN (" + ",".join("?" for _ in sources) + ") AND "
                row = database.execute(
                    "SELECT "
                    "COUNT(*) AS total, "
                    "COALESCE(SUM(m.annotated),0) AS annotated, "
                    "COALESCE(SUM(m.box_count),0) AS boxes, "
                    "COALESCE(SUM(CASE WHEN " + status_source_clause + "m.processing_status IN "
                    "('unprocessed','pending_decision','cleaning') THEN 1 ELSE 0 END),0) AS unprocessed, "
                    "COALESCE(SUM(CASE WHEN " + status_source_clause + "m.processing_status='processed' "
                    "THEN 1 ELSE 0 END),0) AS processed "
                    "FROM materials m", (*sources, *sources),
                ).fetchone()
                result = {key: int(row[key]) for key in ("total", "annotated", "boxes", "unprocessed", "processed")}
                result["revision"] = int(revision)
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise
        with _STATUS_COUNTS_CACHE_LOCK:
            _STATUS_COUNTS_CACHE[key] = dict(result)
            _STATUS_COUNTS_CACHE.move_to_end(key)
            while len(_STATUS_COUNTS_CACHE) > _STATUS_COUNTS_CACHE_LIMIT:
                _STATUS_COUNTS_CACHE.popitem(last=False)
        return result

    @stage("material.list_page")
    def list_page(
        self, *, cursor: str | None = None, page: int | None = None,
        limit: int = 100, query: str = "",
        storage_source_ids: Sequence[str] | None = None, processing_status: str | None = None,
        labels: Sequence[str] | None = None, annotated: bool | None = None,
        split: str | None = None, annotation_state: str | None = None, sample_kind: str | None = None, partial_labels: Sequence[str] = (),
        sort_order: str = "oldest",
        source_batch_id: str | None = None, source_batch_image_ids: Sequence[str] = (), quality_status: str | None = None,
        created_from: str | None = None, created_to: str | None = None, dataset_id: str | None = None,
    ) -> MaterialPage:
        if sort_order not in ("oldest", "newest"):
            raise ValueError("sort_order must be oldest or newest")
        descending = sort_order == "newest"
        bounded = max(1, min(1000, int(limit)))
        if page is not None and cursor:
            raise ValueError("page and cursor cannot be used together")
        filter_values = MaterialFilters(
            query=query, dataset_id=dataset_id, storage_source_ids=tuple(storage_source_ids or ()),
            processing_status=processing_status, split=split, labels=tuple(labels or ()),
            annotated=annotated, annotation_state=annotation_state, sample_kind=sample_kind, partial_labels=partial_labels,
            source_batch_id=source_batch_id,source_batch_image_ids=tuple(source_batch_image_ids),quality_status=quality_status,created_from=created_from,created_to=created_to,
        )
        with closing(self._connect()) as database:
            database.execute("BEGIN")
            try:
                base_clauses, base_params = self._filters(filter_values)
                total = self._count_filtered_snapshot(database, base_clauses, base_params)
                offset = None
                if page is not None:
                    try:
                        page_number = int(page)
                    except (TypeError, ValueError) as error:
                        raise ValueError("page must be a positive integer") from error
                    total_pages = max(1, (total + bounded - 1) // bounded)
                    if page_number < 1:
                        raise ValueError("page must be a positive integer")
                    if page_number > total_pages:
                        raise ValueError(
                            f"page {page_number} exceeds total_pages {total_pages}"
                        )
                    offset = (page_number - 1) * bounded

                clauses = list(base_clauses)
                params = list(base_params)
                if cursor:
                    created_at, image_id = _decode_cursor(cursor)
                    op = "<" if descending else ">"
                    clauses.append(f"(m.created_at {op} ? OR (m.created_at = ? AND m.id {op} ?))")
                    params.extend((created_at, created_at, image_id))
                where = " WHERE " + " AND ".join(clauses) if clauses else ""
                sql = _deferred_material_page_sql(
                    where, descending=descending, include_payload=True, offset=offset is not None,
                )
                query_params = [*params, bounded + 1]
                if offset is not None:
                    query_params.append(offset)
                rows = database.execute(sql, query_params).fetchall()
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise
        visible = rows[:bounded]
        next_cursor = None
        if len(rows) > bounded and visible:
            next_cursor = _encode_cursor(str(visible[-1]["created_at"]), str(visible[-1]["id"]))
        return MaterialPage(
            items=[self._row_payload(row) for row in visible], next_cursor=next_cursor,
            total=total,
        )

    def iter_filtered_ids(
        self, filters: MaterialFilters | Mapping[str, Any] | None = None,
        cursor: str | None = None, limit: int = 500, *, include_total: bool = True,
    ) -> MaterialIdPage:
        selected = MaterialFilters.from_mapping(filters)
        bounded = max(1, min(500, int(limit)))
        clauses, params = self._filters(selected)
        if cursor:
            created_at, image_id = _decode_cursor(cursor)
            clauses.append("(m.created_at > ? OR (m.created_at = ? AND m.id > ?))")
            params.extend((created_at, created_at, image_id))
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with closing(self._connect()) as database:
            rows = database.execute(
                "SELECT m.id, m.created_at FROM materials m" + where
                + " ORDER BY m.created_at, m.id LIMIT ?",
                [*params, bounded + 1],
            ).fetchall()
        visible = rows[:bounded]
        next_cursor = None
        if len(rows) > bounded and visible:
            next_cursor = _encode_cursor(str(visible[-1]["created_at"]), str(visible[-1]["id"]))
        return MaterialIdPage(
            items=[str(row["id"]) for row in visible], next_cursor=next_cursor,
            total=self.count_filtered(selected) if include_total else -1,
        )

    def selected_annotation_counts(self, image_ids, partial_labels=()):
        """Aggregate one frozen selection without hydrating metadata or formal GT."""
        result = {key: 0 for key in ("unannotated", "annotated", "partial", "confirmed_empty")}
        partial, values = self._filters(MaterialFilters(annotation_state="partial", partial_labels=partial_labels))
        condition = " AND ".join(partial)
        with closing(self._connect()) as database:
            for offset in range(0, len(image_ids), 1000):
                rows = database.execute(
                    "SELECT CASE WHEN COALESCE(json_extract(m.payload_json,'$.annotation_state'),'')='confirmed_empty' THEN 'confirmed_empty' WHEN " + condition + " THEN 'partial' WHEN m.annotated<>0 THEN 'annotated' ELSE 'unannotated' END state, COUNT(*) n FROM materials m WHERE m.id IN (SELECT value FROM json_each(?)) GROUP BY state",
                    [*values, json.dumps(image_ids[offset:offset+1000])],
                )
                for row in rows:
                    result[row['state']] += row['n']
        return result

    def list_ids(self, **kwargs: Any) -> MaterialIdPage:
        page = self.list_page(**kwargs)
        return MaterialIdPage([str(row["id"]) for row in page.items], page.next_cursor, page.total)

    def label_usage(self) -> dict[str, dict[str, int]]:
        """Aggregate label usage from the normalized label index."""
        with closing(self._connect()) as database:
            rows = database.execute(
                """
                SELECT label_code AS label,
                       COUNT(*) AS images,
                       SUM(box_count) AS boxes
                  FROM material_labels
                 WHERE box_count > 0
                 GROUP BY label_code
                 ORDER BY label_code
                """
            ).fetchall()
        return {
            str(row["label"]): {
                "images": int(row["images"] or 0),
                "boxes": int(row["boxes"] or 0),
            }
            for row in rows
        }

    def label_reference_usage(self) -> dict[str, dict[str, int]]:
        """Count positive and all-state scope references from normalized indexes."""
        with closing(self._connect()) as database:
            positive = {
                str(row["label"]): int(row["images"] or 0)
                for row in database.execute(
                    "SELECT label_code AS label, COUNT(*) AS images "
                    "FROM material_labels GROUP BY label_code"
                ).fetchall()
            }
            scoped = {
                str(row["label"]): int(row["images"] or 0)
                for row in database.execute(
                    "SELECT label_code AS label, COUNT(*) AS images "
                    "FROM material_annotation_scopes "
                    "WHERE label_code <> '*' GROUP BY label_code"
                ).fetchall()
            }
        return {
            code: {
                "positive_images": positive.get(code, 0),
                "scope_images": scoped.get(code, 0),
                "affected_images": positive.get(code, 0) + scoped.get(code, 0),
            }
            for code in sorted(set(positive) | set(scoped))
        }

    def label_reference_preview(self, label_codes: Sequence[str]) -> dict[str, int]:
        codes = list(dict.fromkeys(
            str(code).strip() for code in (label_codes or ())
            if str(code).strip() and str(code).strip() != "*"
        ))
        if not codes:
            return {
                "positive_images": 0,
                "scope_images": 0,
                "affected_images": 0,
                "boxes": 0,
            }
        if len(codes) > 100:
            raise ValueError("label reference preview is limited to 100 labels")
        placeholders = ",".join("?" for _ in codes)
        with closing(self._connect()) as database:
            positive = int(database.execute(
                f"SELECT COUNT(DISTINCT material_id) FROM material_labels "
                f"WHERE label_code IN ({placeholders})",
                codes,
            ).fetchone()[0])
            scoped = int(database.execute(
                f"SELECT COUNT(DISTINCT material_id) FROM material_annotation_scopes "
                f"WHERE label_code IN ({placeholders})",
                codes,
            ).fetchone()[0])
            affected = int(database.execute(
                "SELECT COUNT(DISTINCT material_id) FROM ("
                f"SELECT material_id FROM material_labels WHERE label_code IN ({placeholders}) "
                "UNION ALL "
                f"SELECT material_id FROM material_annotation_scopes WHERE label_code IN ({placeholders})"
                ")",
                [*codes, *codes],
            ).fetchone()[0])
            boxes = int(database.execute(
                f"SELECT COALESCE(SUM(box_count),0) FROM material_labels "
                f"WHERE label_code IN ({placeholders})",
                codes,
            ).fetchone()[0])
        return {
            "positive_images": positive,
            "scope_images": scoped,
            "affected_images": affected,
            "boxes": boxes,
        }

    @controlled_material_write_fence
    def upsert(self, record: Mapping[str, Any]) -> dict[str, Any]:
        image_id = str(record.get("id") or "")
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                existing = database.execute("SELECT payload_json FROM materials WHERE id = ?", (image_id,)).fetchone()
                merged = self._row_payload(existing) if existing else {}
                merged.update(dict(record))
                persisted = self._write_row(
                    database, merged,
                    _previous_payload=str(existing[0]) if existing else None,
                )
                self._bump_revision(database)
                database.execute("COMMIT")
            except Exception:
                database.execute("ROLLBACK")
                raise
        return persisted

    @controlled_material_write_fence
    def upsert_many(self, records: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
        incoming = [dict(record) for record in records]
        if not incoming:
            return []
        persisted = []
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                for record in incoming:
                    image_id = str(record.get("id") or "")
                    existing = database.execute("SELECT payload_json FROM materials WHERE id = ?", (image_id,)).fetchone()
                    merged = self._row_payload(existing) if existing else {}
                    merged.update(record)
                    persisted.append(self._write_row(
                        database, merged,
                        _previous_payload=str(existing[0]) if existing else None,
                    ))
                self._bump_revision(database)
                database.execute("COMMIT")
            except Exception:
                database.execute("ROLLBACK")
                raise
        return persisted

    @controlled_material_write_fence
    def patch(self, patches: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
        changed = []
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                for image_id, patch in patches.items():
                    existing = database.execute("SELECT payload_json FROM materials WHERE id = ?", (str(image_id),)).fetchone()
                    if not existing:
                        continue
                    merged = self._row_payload(existing)
                    merged.update(dict(patch))
                    changed.append(self._write_row(
                        database, merged,
                        _previous_payload=str(existing[0]),
                    ))
                if changed:
                    self._bump_revision(database)
                database.execute("COMMIT")
            except Exception:
                database.execute("ROLLBACK")
                raise
        return changed

    @controlled_material_write_fence
    def patch_annotation_projections(
        self, projections: Mapping[str, Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        """Apply derived Annotation projections without allowing version regression."""
        incoming = {
            str(image_id): dict(projection)
            for image_id, projection in projections.items()
            if str(image_id)
        }
        if len(incoming) > 500:
            raise ValueError("annotation projection batch is limited to 500 image ids")
        if not incoming:
            return []
        changed = []
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                for image_id, projection in incoming.items():
                    incoming_version = int(projection.get("annotation_version") or 0)
                    incoming_digest = str(
                        projection.get("annotation_hash") or ""
                    ).strip()
                    if incoming_version <= 0 or not incoming_digest:
                        raise ValueError(
                            "annotation projection requires a positive version and digest"
                        )
                    existing = database.execute(
                        "SELECT payload_json FROM materials WHERE id = ?",
                        (image_id,),
                    ).fetchone()
                    if existing is None:
                        continue
                    current = self._row_payload(existing)
                    current_version = int(current.get("annotation_version") or 0)
                    current_digest = str(current.get("annotation_hash") or "").strip()
                    if incoming_version < current_version:
                        continue
                    if incoming_version == current_version:
                        if incoming_digest != current_digest:
                            raise AnnotationProjectionConflictError(
                                f"material {image_id} annotation projection version "
                                f"{incoming_version} has conflicting digests"
                            )
                        # Equal GT version/hash may still have legacy/stale
                        # derived preview and label fields from older workers.
                        # Repair only evidence-backed projections, never
                        # permit a different digest at the same version.
                        drifted = any(
                            field in projection and current.get(field) != projection[field]
                            for field in (
                                "annotation_preview", "labels", "label_counts",
                                "annotation_scope",
                            )
                        )
                        if not drifted:
                            continue
                    current.update(projection)
                    changed.append(self._write_row(
                        database, current,
                        _previous_payload=str(existing["payload_json"]),
                    ))
                if changed:
                    self._bump_revision(database)
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise
        return changed

    def record_deferred_cleanup(self, record, *, owner, error):
        import hashlib
        payload=json.dumps(dict(record),ensure_ascii=False,sort_keys=True)
        identity=hashlib.sha256((str(owner)+':'+payload).encode()).hexdigest()
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                database.execute('INSERT INTO material_cleanup_deferred(cleanup_id,image_id,owner,payload_json,last_error,recorded_at) VALUES (?,?,?,?,?,?) ON CONFLICT(cleanup_id) DO UPDATE SET last_error=excluded.last_error',
                    (identity,str(record.get('id') or ''),str(owner),payload,str(error),_now()))
                append_evidence_event(
                    database, "materials", "material_cleanup_deferred",
                    dict(database.execute(
                        "SELECT * FROM material_cleanup_deferred WHERE cleanup_id=?",
                        (identity,),
                    ).fetchone()),
                    project_id=self.project_path.name,
                )
                database.execute("COMMIT")
            except Exception:
                database.execute("ROLLBACK")
                raise
        return identity

    @controlled_material_write_fence
    def record_physical_reclamation_audit(self, operation_id, image_id, content_sha256, *, absent=False):
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                existing = database.execute("SELECT action,old_sha256,new_sha256 FROM material_storage_audit WHERE task_id=? AND image_id=?",
                    ("physical_" + operation_id, image_id)).fetchone()
                if existing and (existing["action"] not in {"PHYSICAL_RECLAIMED", "PHYSICAL_ABSENT_AFTER_DETACH"}
                                 or existing["old_sha256"] != content_sha256 or existing["new_sha256"] != ""):
                    raise RuntimeError("RECLAMATION_AUDIT_CONFLICT")
                action = "PHYSICAL_ABSENT_AFTER_DETACH" if absent else "PHYSICAL_RECLAIMED"
                recorded_at = _now()
                cursor = database.execute("INSERT OR IGNORE INTO material_storage_audit VALUES(?,?,?,?,?,?)",
                    ("physical_" + operation_id, image_id, action, content_sha256, "", recorded_at))
                if cursor.rowcount:
                    append_evidence_event(
                        database, "materials", "material_storage_audit",
                        {
                            "task_id": "physical_" + operation_id,
                            "image_id": str(image_id), "action": action,
                            "old_sha256": str(content_sha256), "new_sha256": "",
                            "recorded_at": recorded_at,
                        },
                        project_id=self.project_path.name,
                    )
                database.execute("COMMIT")
            except Exception:
                database.execute("ROLLBACK")
                raise

    def retirement(self, task_id, image_id):
        with closing(self._connect()) as database:
            row=database.execute('SELECT * FROM material_retirements WHERE task_id=? AND image_id=?',(str(task_id),str(image_id))).fetchone()
            return dict(row) if row else None

    @controlled_material_write_fence
    def retire_many(self, image_ids, *, task_id, actor_id="", annotations=None) -> int:
        """Remove current identities and retain their byte references in one commit.

        This is logical retirement only. No physical reclamation has been proven.
        The caller owns formal GT backup/compensation and the lifecycle fence.
        """
        ids = list(dict.fromkeys(str(value) for value in image_ids))
        annotations = annotations or {}
        removed = 0
        deleted_rows = []
        retirement_rows = []
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                for offset in range(0, len(ids), 500):
                    chunk = ids[offset:offset + 500]
                    placeholders = ','.join('?' for _ in chunk)
                    rows = database.execute(f'SELECT * FROM materials WHERE id IN ({placeholders})', chunk).fetchall()
                    for row in rows:
                        retired = {
                            "task_id": str(task_id), "image_id": str(row["id"]),
                            "actor_id": str(actor_id),
                            "storage_source_id": row["storage_source_id"],
                            "object_key": row["object_key"],
                            "content_sha256": row["content_sha256"],
                            "payload_json": row["payload_json"],
                            "annotation_json": json.dumps(
                                annotations.get(str(row["id"]), {}),
                                ensure_ascii=False, sort_keys=True,
                            ),
                            "retired_at": _now(),
                        }
                        database.execute(
                            'INSERT INTO material_retirements(task_id,image_id,actor_id,storage_source_id,object_key,content_sha256,payload_json,annotation_json,retired_at) VALUES (?,?,?,?,?,?,?,?,?)',
                            (str(task_id), str(row['id']), str(actor_id), row['storage_source_id'], row['object_key'], row['content_sha256'], row['payload_json'],
                             retired["annotation_json"], retired["retired_at"]),
                        )
                        retirement_rows.append(retired)
                        deleted_rows.append(self._row_payload(row))
                    database.execute(f'DELETE FROM materials WHERE id IN ({placeholders})', chunk)
                    removed += len(rows)
                if deleted_rows:
                    append_material_deletes(
                        database, deleted_rows, reason="retire",
                        project_id=self.project_path.name,
                    )
                if retirement_rows:
                    append_evidence_events(
                        database, "materials",
                        (
                            ("material_retirements", row)
                            for row in retirement_rows
                        ),
                        project_id=self.project_path.name,
                    )
                if removed:
                    self._bump_revision(database)
                database.execute('COMMIT')
            except Exception:
                database.execute('ROLLBACK')
                raise
        return removed

    @controlled_material_write_fence
    def remove(self, image_ids: Iterable[str]) -> list[dict[str, Any]]:
        ids = list(dict.fromkeys(str(value) for value in image_ids if str(value)))
        if not ids:
            return []
        placeholders = ",".join("?" for _ in ids)
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                rows = database.execute(f"SELECT id, payload_json FROM materials WHERE id IN ({placeholders})", ids).fetchall()
                by_id = {str(row["id"]): self._row_payload(row) for row in rows}
                database.execute(f"DELETE FROM materials WHERE id IN ({placeholders})", ids)
                if rows:
                    append_material_deletes(
                        database,
                        [by_id[str(row["id"])] for row in rows],
                        reason="remove",
                        project_id=self.project_path.name,
                    )
                    self._bump_revision(database)
                database.execute("COMMIT")
            except Exception:
                database.execute("ROLLBACK")
                raise
        return [by_id[image_id] for image_id in ids if image_id in by_id]

    def reference_count(self, storage_source_id: str) -> int:
        with closing(self._connect()) as database:
            return int(database.execute("SELECT COUNT(*) FROM materials WHERE storage_source_id = ?", (str(storage_source_id),)).fetchone()[0])

    def snapshot_storage_references(self, manifest_path, source_id):
        """Copy only index metadata to the task DB in a consistent SQLite snapshot."""
        with closing(self._connect()) as db:
            db.execute('ATTACH DATABASE ? AS rescan', (str(manifest_path),))
            db.execute('BEGIN IMMEDIATE')
            try:
                db.execute('DELETE FROM rescan.rescan_baseline')
                db.execute('INSERT INTO rescan.rescan_baseline SELECT id,object_key,payload_json '
                           'FROM materials WHERE storage_source_id=?', (source_id,))
                db.execute("INSERT OR REPLACE INTO rescan.rescan_meta VALUES('baseline_complete','true')")
                db.commit()
            except BaseException:
                db.rollback()
                raise

    @controlled_material_write_fence
    def reconcile_storage_batch(self, task_id, source_id, changes, *, expected_revision=None, expected_payloads=None):
        with material_annotation_lifecycle_fence(self.project_path):
            return self._reconcile_storage_batch_locked(task_id, source_id, changes,
                expected_revision=expected_revision, expected_payloads=expected_payloads)

    def _reconcile_storage_batch_locked(self, task_id, source_id, changes, *, expected_revision=None, expected_payloads=None):
        """Preserve annotation payload and atomically audit idempotent metadata patches."""
        changes = list(changes)
        if len(changes) > 500:
            raise ValueError('reconciliation batch is limited to 500 objects')
        with closing(self._connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                if expected_revision is not None and self._revision(db) != expected_revision:
                    raise RuntimeError("LEGACY_COMPATIBILITY_STALE")
                if expected_payloads is not None:
                    for image_id, expected in expected_payloads.items():
                        row = db.execute("SELECT payload_json FROM materials WHERE id=?", (image_id,)).fetchone()
                        if row is None or row[0] != expected:
                            raise RuntimeError("LEGACY_COMPATIBILITY_STALE")
                db.execute('CREATE TEMP TABLE changes(object_key TEXT PRIMARY KEY,payload TEXT)')
                db.executemany('INSERT INTO changes VALUES(?,?)',
                               ((r['object_key'], json.dumps(r)) for r in changes))
                if expected_payloads is not None:
                    affected = db.execute(
                        "SELECT m.id,m.payload_json,m.storage_source_id,m.storage_type,m.object_key,"
                        "m.content_sha256,m.size_bytes,m.etag FROM materials m JOIN changes c USING(object_key) "
                        "WHERE m.storage_source_id=?", (source_id,),
                    ).fetchall()
                    if {row["id"] for row in affected} != set(expected_payloads):
                        raise RuntimeError("LEGACY_COMPATIBILITY_STALE")
                    for row in affected:
                        normalized = normalize_material(json.loads(expected_payloads[row["id"]]))
                        if any(row[field] != normalized[field] for field in
                               ("storage_source_id", "storage_type", "object_key", "content_sha256", "size_bytes", "etag")):
                            raise RuntimeError("LEGACY_COMPATIBILITY_STALE")
                    if db.execute("SELECT 1 FROM material_storage_audit WHERE task_id=? LIMIT 1", (task_id,)).fetchone():
                        raise RuntimeError("LEGACY_COMPATIBILITY_TASK_CONFLICT")
                cursor = db.execute('SELECT m.id,m.payload_json,c.payload FROM materials m '
                    'JOIN changes c USING(object_key) LEFT JOIN material_storage_audit a '
                    'ON a.task_id=? AND a.image_id=m.id WHERE m.storage_source_id=? AND a.image_id IS NULL',
                    (task_id, source_id))
                count = 0
                while rows := cursor.fetchmany(500):
                    updates, audits = [], []
                    for row in rows:
                        current, change = json.loads(row[1]), json.loads(row[2])
                        old_hash = str(current.get('content_sha256') or '')
                        if old_hash != str(change.get('old_sha256') or ''):
                            raise ValueError('material changed since rescan; create a new rescan')
                        action = change['category']
                        if action == 'MISSING':
                            current.update(source_available=False, source_status='MISSING')
                        else:
                            for field in ('content_sha256', 'size_bytes', 'etag', 'width', 'height'):
                                current[field] = change[field]
                            current.update(source_available=True, source_status='AVAILABLE')
                            if action == 'CHANGED':
                                current.update(needs_review=True, annotation_needs_review=True,
                                    annotation_review_reason='SOURCE_CONTENT_CHANGED',
                                    content_cache_generation=change['content_sha256'])
                        now = _now()
                        current.update(storage_rescan_task_id=task_id, updated_at=now)
                        updates.append((current.get('content_sha256', ''), current.get('size_bytes', 0),
                                        current.get('etag', ''), now, json.dumps(current), row[0]))
                        audits.append((task_id, row[0], action, old_hash,
                                       current.get('content_sha256', ''), now))
                    db.executemany('UPDATE materials SET content_sha256=?,size_bytes=?,etag=?,updated_at=?,payload_json=? WHERE id=?', updates)
                    db.executemany('INSERT INTO material_storage_audit VALUES(?,?,?,?,?,?)', audits)
                    append_material_events(
                        db,
                        (json.loads(update[4]) for update in updates),
                        project_id=self.project_path.name,
                    )
                    append_evidence_events(
                        db, "materials",
                        (
                            ("material_storage_audit", {
                                "task_id": audit[0], "image_id": audit[1],
                                "action": audit[2], "old_sha256": audit[3],
                                "new_sha256": audit[4], "recorded_at": audit[5],
                            })
                            for audit in audits
                        ),
                        project_id=self.project_path.name,
                    )
                    count += len(updates)
                if count:
                    self._bump_revision(db)
                db.commit()
                return count
            except BaseException:
                db.rollback()
                raise

    def get_by_storage_references(self, references) -> dict[tuple[str, str], dict]:
        references = list(references)
        if len(references) > 500:
            raise ValueError("storage reference lookup is limited to 500")
        with closing(self._connect()) as db:
            db.execute("CREATE TEMP TABLE requested_refs(source TEXT, key TEXT, PRIMARY KEY(source,key))")
            db.executemany("INSERT OR IGNORE INTO requested_refs VALUES (?,?)", references)
            rows = db.execute("SELECT m.payload_json FROM materials m JOIN requested_refs r "
                              "ON m.storage_source_id=r.source AND m.object_key=r.key ORDER BY m.created_at, m.id")
            result = {}
            for row in rows:
                value = self._row_payload(row)
                result.setdefault((value['storage_source_id'], value['object_key']), value)
            return result

    def find_by_storage_reference(self, storage_source_id: str, object_key: str) -> dict[str, Any] | None:
        with closing(self._connect()) as database:
            row = database.execute(
                "SELECT payload_json FROM materials WHERE storage_source_id = ? AND object_key = ? LIMIT 1",
                (str(storage_source_id), str(object_key)),
            ).fetchone()
        return self._row_payload(row) if row else None

    def assignment_receipts(self, task_id, image_ids):
        with closing(self._connect()) as database:
            return self._assignment_receipts(database, task_id, image_ids)

    @staticmethod
    def _assignment_receipts(database, task_id, image_ids):
        placeholders = ",".join("?" for _ in image_ids)
        return {row["image_id"]: (row["outcome"], row["error"]) for row in database.execute(
            f"SELECT image_id,outcome,error FROM material_assignment_receipts "
            f"WHERE task_id=? AND image_id IN ({placeholders})",
            (task_id, *image_ids),
        )}

    @controlled_material_write_fence
    def apply_assignment_batch(self, task_id, frozen, field, target, blocked_datasets, commit_guard):
        """Commit material changes and their idempotency receipts in the same database."""
        if field not in {"dataset_id", "split"} or not 1 <= len(frozen) <= 500:
            raise ValueError("invalid material assignment batch")
        ids = [row["image_id"] for row in frozen]
        placeholders = ",".join("?" for _ in ids)
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            receipts = self._assignment_receipts(database, task_id, ids)
            current = {row["id"]: row for row in database.execute(
                f"SELECT * FROM materials WHERE id IN ({placeholders})", ids,
            )}
            default = "default" if field == "dataset_id" else "unassigned"
            now = datetime.now(timezone.utc).isoformat()
            changed = False
            receipt_rows = []
            for evidence in frozen:
                image_id = evidence["image_id"]
                if image_id in receipts:
                    continue
                record = current.get(image_id)
                if record is None:
                    outcome = ("conflict", "MATERIAL_NOT_FOUND")
                elif any(record[key] != evidence[key] for key in (
                    "storage_source_id", "object_key", "content_sha256", "size_bytes", "etag", "created_at",
                )):
                    outcome = ("conflict", "MATERIAL_IDENTITY_CHANGED")
                else:
                    row = self._row_payload(record)
                    previous = str(row.get(field) or default)
                    if row.get(MATERIAL_BATCH_DELETE_CLAIM_FIELD):
                        outcome = ("conflict", "MATERIAL_DELETE_PENDING")
                    elif target in blocked_datasets or previous in blocked_datasets:
                        outcome = ("conflict", "DATASET_CHANGED_OR_UNAVAILABLE")
                    elif previous == target:
                        outcome = ("unchanged", None)
                    elif previous != evidence["previous_value"]:
                        outcome = ("conflict", "MATERIAL_ASSIGNMENT_CHANGED")
                    else:
                        row.update({field: target, "updated_at": now})
                        self._write_row(
                            database, row,
                            _previous_payload=str(record["payload_json"]),
                        )
                        changed = True
                        outcome = ("updated", None)
                database.execute(
                    "INSERT INTO material_assignment_receipts VALUES (?,?,?,?)",
                    (task_id, image_id, *outcome),
                )
                receipt_rows.append({
                    "task_id": str(task_id), "image_id": str(image_id),
                    "outcome": str(outcome[0]),
                    "error": outcome[1],
                })
                receipts[image_id] = outcome
            if receipt_rows:
                append_evidence_events(
                    database, "materials",
                    (
                        ("material_assignment_receipts", row)
                        for row in receipt_rows
                    ),
                    project_id=self.project_path.name,
                )
            if changed:
                self._bump_revision(database)
            commit_guard()
            database.commit()
        return receipts

    @controlled_material_write_fence
    def mutate_ids(
        self, image_ids: Iterable[str],
        fn: Callable[[list[dict[str, Any]]], _Result],
    ) -> _Result:
        """Atomically mutate existing rows by primary key without a full scan.

        Callbacks cannot insert, delete or rename rows; a failed transaction
        leaves the canonical material and annotation indexes unchanged.
        """
        ids = list(dict.fromkeys(str(value).strip() for value in image_ids if str(value).strip()))
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                stored = []
                for offset in range(0, len(ids), 500):
                    chunk = ids[offset:offset + 500]
                    placeholders = ",".join("?" for _ in chunk)
                    stored.extend(database.execute(
                        f"SELECT id, payload_json FROM materials WHERE id IN ({placeholders})",
                        chunk,
                    ).fetchall())
                before = {str(row["id"]): str(row["payload_json"]) for row in stored}
                by_id = {str(row["id"]): self._row_payload(row) for row in stored}
                rows = [by_id[image_id] for image_id in ids if image_id in by_id]
                result = fn(rows)
                if len(rows) != len(before):
                    raise ValueError("定点素材修改不能添加或删除记录")
                after = {}
                for value in rows:
                    normalized = normalize_material(value)
                    image_id = normalized["id"]
                    if image_id not in before or image_id in after:
                        raise ValueError("定点素材修改不能更改素材身份或产生重复 ID")
                    after[image_id] = normalized
                if set(after) != set(before):
                    raise ValueError("定点素材修改不能添加或删除记录")
                changed = False
                for image_id in ids:
                    if image_id not in after:
                        continue
                    payload = json.dumps(after[image_id], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                    if before[image_id] != payload:
                        self._write_row(
                            database, after[image_id],
                            _previous_payload=before[image_id],
                        )
                        changed = True
                if changed:
                    self._bump_revision(database)
                database.execute("COMMIT")
            except Exception:
                database.execute("ROLLBACK")
                raise
        return result

    @controlled_material_write_fence
    def mutate_dataset(
        self, dataset_id: str | None,
        fn: Callable[[list[dict[str, Any]]], _Result],
    ) -> _Result:
        """Atomically mutate rows whose latest dataset membership matches.

        Selection and mutation share one ``BEGIN IMMEDIATE`` transaction, so a
        concurrent dataset move cannot be missed by a pre-computed ID snapshot.
        Nonmatching payloads are not deserialized.  Callbacks may update fields
        only; adding, removing or renaming rows is rejected.
        """
        normalized_dataset = None if dataset_id is None else str(dataset_id)
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                query = "SELECT id, payload_json FROM materials"
                params: tuple[Any, ...] = ()
                if normalized_dataset == "default":
                    # Candidate superset; final membership is decided by the
                    # canonical Python predicate below.  Historical default
                    # rows may contain "", 0, 0.0 or false instead of "default".
                    query += (
                        " WHERE COALESCE(CAST(json_extract(payload_json, '$.dataset_id') AS TEXT), 'default') "
                        "IN (?, ?, ?, ?)"
                    )
                    params = ("default", "", "0", "0.0")
                elif normalized_dataset is not None:
                    query += (
                        " WHERE COALESCE(CAST(json_extract(payload_json, '$.dataset_id') AS TEXT), 'default') = ?"
                    )
                    params = (normalized_dataset,)
                query += " ORDER BY created_at, id"
                stored = database.execute(query, params).fetchall()
                before = {str(row["id"]): str(row["payload_json"]) for row in stored}
                rows = [
                    row for row in (self._row_payload(value) for value in stored)
                    if material_dataset_matches(row, normalized_dataset)
                ]
                before = {str(row["id"]): before[str(row["id"])] for row in rows}
                result = fn(rows)
                after: dict[str, dict[str, Any]] = {}
                for value in rows:
                    normalized = normalize_material(value)
                    image_id = normalized["id"]
                    if image_id in after:
                        raise ValueError(f"素材 id 重复：{image_id}")
                    after[image_id] = normalized
                if set(after) != set(before):
                    raise ValueError("按数据集修改不能添加、删除或更改素材身份")
                changed = False
                for image_id, normalized in after.items():
                    payload = json.dumps(
                        normalized, ensure_ascii=False, sort_keys=True,
                        separators=(",", ":"),
                    )
                    if before[image_id] != payload:
                        self._write_row(
                            database, normalized,
                            _previous_payload=before[image_id],
                        )
                        changed = True
                if changed:
                    self._bump_revision(database)
                database.execute("COMMIT")
            except Exception:
                database.execute("ROLLBACK")
                raise
        return result

    @controlled_material_write_fence
    def mutate(self, fn: Callable[[list[dict[str, Any]]], _Result]) -> _Result:
        """Compatibility transaction for legacy callers without full-table rewrite.

        Legacy callbacks still receive all rows, so they remain unsuitable for million-row hot
        paths. This compatibility layer now diffs the callback result and persists only rows that
        actually changed, were added, or were removed.
        """
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                stored = database.execute(
                    "SELECT id, payload_json FROM materials ORDER BY created_at, id"
                ).fetchall()
                before_payload = {str(row["id"]): str(row["payload_json"]) for row in stored}
                rows = [self._row_payload(row) for row in stored]
                result = fn(rows)

                after: dict[str, dict[str, Any]] = {}
                after_payload: dict[str, str] = {}
                for value in rows:
                    normalized = normalize_material(value)
                    image_id = normalized["id"]
                    if image_id in after:
                        raise ValueError(f"素材 id 重复：{image_id}")
                    after[image_id] = normalized
                    after_payload[image_id] = json.dumps(
                        normalized,
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(",", ":"),
                    )

                deleted_ids = [image_id for image_id in before_payload if image_id not in after]
                changed_ids = [
                    image_id
                    for image_id, payload in after_payload.items()
                    if before_payload.get(image_id) != payload
                ]

                if deleted_ids:
                    placeholders = ",".join("?" for _ in deleted_ids)
                    database.execute(
                        f"DELETE FROM materials WHERE id IN ({placeholders})",
                        deleted_ids,
                    )
                for image_id in changed_ids:
                    self._write_row(
                        database, after[image_id],
                        _previous_payload=before_payload.get(image_id),
                    )
                if deleted_ids or changed_ids:
                    self._bump_revision(database)
                database.execute("COMMIT")
            except Exception:
                database.execute("ROLLBACK")
                raise
        return result

# ---------------------------------------------------------------------------
# Authoritative material-store provider selection (U3)
# ---------------------------------------------------------------------------

MATERIAL_STORE_PROVIDER_ENV = "MATERIAL_STORE_PROVIDER"
MATERIAL_STORE_DSN_ENV = "MC_MATERIAL_POSTGRES_DSN"
MATERIAL_STORE_ADMISSION_NAME = "material_store_admission.json"


class MaterialStoreProviderError(RuntimeError):
    """The authoritative material store cannot be opened safely."""


def material_store_admission_path(project_path: str | Path) -> Path:
    return Path(project_path) / MATERIAL_STORE_ADMISSION_NAME


def resolve_material_store_provider(
    provider: str | None = None, *, environ: Mapping[str, str] | None = None,
) -> str:
    environment = os.environ if environ is None else environ
    value = str(provider or environment.get(MATERIAL_STORE_PROVIDER_ENV) or "sqlite").strip().lower()
    if value not in {"sqlite", "postgresql"}:
        raise MaterialStoreProviderError("MATERIAL_STORE_PROVIDER_UNKNOWN: " + (value or "<empty>"))
    return value


def material_store_admission(project_path: str | Path) -> dict[str, Any] | None:
    path = material_store_admission_path(project_path)
    if not path.is_file():
        return None
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise MaterialStoreProviderError("MATERIAL_STORE_ADMISSION_UNREADABLE") from error
    if (
        not isinstance(record, dict)
        or record.get("schema") != 1
        or str(record.get("provider") or "") != "postgresql"
        or str(record.get("project_id") or "") != Path(project_path).name
    ):
        raise MaterialStoreProviderError("MATERIAL_STORE_ADMISSION_INVALID")
    return record


def write_material_store_admission(
    project_path: str | Path, *, dsn: str, operator: str, reason: str,
) -> Path:
    """Publish the PostgreSQL authority record for one project (cutover only)."""
    if not str(operator or "").strip() or not str(reason or "").strip():
        raise MaterialStoreProviderError("MATERIAL_STORE_CUTOVER_AUDIT_REQUIRED")
    path = material_store_admission_path(project_path)
    record = {
        "schema": 1,
        "provider": "postgresql",
        "project_id": Path(project_path).name,
        "dsn_sha256": hashlib.sha256(str(dsn).encode("utf-8")).hexdigest(),
        "operator": str(operator),
        "reason": str(reason),
        "admitted_at": datetime.now(timezone.utc).isoformat(),
    }
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, path)
    return path


def open_material_repository(
    project_path: str | Path,
    *,
    provider: str | None = None,
    dsn: str | None = None,
    environ: Mapping[str, str] | None = None,
    allow_stale_sqlite: bool = False,
):
    """Open the authoritative material owner for one project.

    Default stays the existing SQLite owner. PostgreSQL requires a DSN plus the
    project's cutover admission record, and refuses to fall back to SQLite.
    """
    environment = os.environ if environ is None else environ
    selected = resolve_material_store_provider(provider, environ=environment)
    admission = material_store_admission(project_path)
    if selected == "sqlite":
        if admission is not None and not allow_stale_sqlite:
            raise MaterialStoreProviderError("MATERIAL_STORE_POSTGRES_ADMISSION_ACTIVE")
        return MaterialRepository(project_path)
    resolved_dsn = str(dsn or environment.get(MATERIAL_STORE_DSN_ENV) or "").strip()
    if not resolved_dsn:
        raise MaterialStoreProviderError("MATERIAL_STORE_POSTGRES_DSN_MISSING")
    if admission is None:
        raise MaterialStoreProviderError("MATERIAL_STORE_POSTGRES_ADMISSION_REQUIRED")
    if hashlib.sha256(resolved_dsn.encode("utf-8")).hexdigest() != str(admission.get("dsn_sha256") or ""):
        raise MaterialStoreProviderError("MATERIAL_STORE_POSTGRES_DSN_MISMATCH")
    from .material_postgres_repository import PostgresMaterialRepository

    return PostgresMaterialRepository(
        project_path, resolved_dsn, project_id=Path(project_path).name, admission=admission,
    )

MATERIAL_POSTGRES_COLUMNS = (
    "project_id", "id", "filename", "storage_source_id", "storage_type", "object_key",
    "content_sha256", "size_bytes", "etag", "processing_status", "box_count", "annotated",
    "created_at", "updated_at", "payload",
)


def material_postgres_row(project_id: str, row: Mapping[str, Any]) -> dict[str, Any]:
    """Project one material payload onto w3_material_gt.material columns."""
    material_id = str(row.get("id") or "").strip()
    if not material_id:
        raise MaterialStoreProviderError("MATERIAL_STORE_ROW_ID_REQUIRED")
    def integer(value: Any) -> int | None:
        if value in (None, ""):
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None
    annotated = row.get("annotated")
    return {
        "project_id": str(project_id),
        "id": material_id,
        "filename": str(row.get("original_name") or row.get("filename") or row.get("name") or ""),
        "storage_source_id": str(row.get("storage_source_id") or ""),
        "storage_type": str(row.get("storage_type") or row.get("storage_kind") or ""),
        "object_key": str(row.get("object_key") or row.get("storage_key") or ""),
        "content_sha256": str(row.get("content_sha256") or row.get("sha256") or ""),
        "size_bytes": integer(row.get("size_bytes") or row.get("file_size")),
        "etag": str(row.get("etag") or ""),
        "processing_status": str(row.get("processing_status") or "processed"),
        "box_count": integer(row.get("box_count")),
        "annotated": integer(annotated),
        "created_at": str(row.get("created_at") or ""),
        "updated_at": str(row.get("updated_at") or ""),
        "payload": dict(row),
    }


def material_from_postgres(record: Mapping[str, Any]) -> dict[str, Any]:
    """Restore the business payload; denormalized columns never override it."""
    payload = record.get("payload")
    row = dict(payload) if isinstance(payload, Mapping) else {}
    for key, column in (
        ("id", "id"), ("original_name", "filename"), ("storage_source_id", "storage_source_id"),
        ("content_sha256", "content_sha256"), ("size_bytes", "size_bytes"),
        ("processing_status", "processing_status"), ("box_count", "box_count"),
        ("created_at", "created_at"), ("updated_at", "updated_at"),
    ):
        value = record.get(column)
        if row.get(key) in (None, "") and value not in (None, ""):
            row[key] = value
    return row
