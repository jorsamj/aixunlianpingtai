"""Primary annotation storage; legacy JSON is read only until an explicit update."""
from __future__ import annotations

from .performance_diagnostics import connect_sqlite, observe_connection

import hashlib
import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from filelock import FileLock

from .annotations import annotation_summary
from .labels import active_project_label_ids, label_governance_fence
from .u3_owner_change_log import (
    ANNOTATION_STREAM,
    append_annotation_deletes,
    append_annotation_events,
    append_confirmation_event,
    append_evidence_event,
    append_evidence_events,
    change_log_ready,
    ensure_change_log,
    project_id_for_database,
)


STATES = {"unannotated", "annotated", "confirmed_empty"}
_SCHEMA_VERSION = 3
_INIT_LOCK_TIMEOUT = 30
_SHA256 = re.compile(r"[0-9a-f]{64}")

#: Owner-side monotonic counters for historical evidence that can change without
#: advancing ``annotation_meta.revision``. ``task_negative_confirmations`` is the
#: task-level negative receipt set the Picker reads, so it gets its own counter;
#: every evidence table also bumps the store's evidence generation. Both are
#: maintained by triggers inside the writing transaction, so the counter and the
#: row change commit or roll back together.
EVIDENCE_GENERATION_KEY = "evidence_generation"
CONFIRMATION_GENERATION_KEY = "task_negative_confirmation_generation"
#: Table lifecycle version: bumped by the owner whenever the set of historical
#: evidence tables it can see changes (create/drop/rebuild). It is persisted in
#: ``annotation_meta`` so it survives the table that disappeared, and it is what
#: the U3 projection compares to refuse a stale snapshot after a structural change.
EVIDENCE_STRUCTURE_KEY = "evidence_structure"
EVIDENCE_STRUCTURE_GENERATION_KEY = "evidence_structure_generation"
_EVIDENCE_GENERATION_TABLES = (
    "annotation_delete_backup",
    "annotation_candidate_commits",
    "annotation_negative_reviews",
    "annotation_transfer_evidence",
    "task_negative_confirmations",
)
_EVIDENCE_STRUCTURE_TABLES = _EVIDENCE_GENERATION_TABLES


def _generation_trigger_statements(table: str, key: str) -> tuple[str, ...]:
    """Idempotent INSERT/UPDATE/DELETE triggers bumping one meta counter."""
    return tuple(
        f"CREATE TRIGGER IF NOT EXISTS {table}_{key}_after_{suffix} "
        f"AFTER {event} ON {table} BEGIN "
        "UPDATE annotation_meta SET value = CAST(value AS INTEGER) + 1 "
        f"WHERE key = '{key}'; END"
        for suffix, event in (
            ("insert", "INSERT"), ("update", "UPDATE"), ("delete", "DELETE"),
        )
    )


_BACKUP_REFERENCE_CTE = """
WITH backup_source AS (
    SELECT backup.image_id, backup.boxes_json, backup.scope_json
    FROM annotation_delete_backup AS backup
    WHERE NOT EXISTS (
        SELECT 1 FROM annotations AS live
        WHERE live.image_id = backup.image_id
    )
      AND backup.token = (
        SELECT MIN(other.token)
        FROM annotation_delete_backup AS other
        WHERE other.image_id = backup.image_id
      )
),
backup_box_raw AS (
    SELECT source.image_id,
           COALESCE(
               NULLIF(TRIM(CAST(json_extract(box.value, '$.label') AS TEXT)), ''),
               NULLIF(TRIM(CAST(json_extract(box.value, '$.code') AS TEXT)), '')
           ) AS label_code,
           COUNT(*) AS box_count,
           0 AS scope_ref
    FROM backup_source AS source
    JOIN json_each(source.boxes_json) AS box
    GROUP BY source.image_id, label_code
),
backup_box AS (
    SELECT image_id, label_code, box_count, scope_ref
    FROM backup_box_raw
    WHERE label_code IS NOT NULL AND label_code <> ''
),
backup_scope AS (
    SELECT source.image_id,
           TRIM(CAST(scope.value AS TEXT)) AS label_code,
           0 AS box_count,
           1 AS scope_ref
    FROM backup_source AS source
    JOIN json_each(source.scope_json) AS scope
    WHERE TRIM(CAST(scope.value AS TEXT)) <> ''
),
backup_refs AS (
    SELECT image_id, label_code,
           SUM(box_count) AS box_count,
           MAX(scope_ref) AS scope_ref
    FROM (
        SELECT * FROM backup_box
        UNION ALL
        SELECT * FROM backup_scope
    )
    GROUP BY image_id, label_code
),
all_label_references AS (
    SELECT image_id, label_code, box_count, scope_ref
    FROM annotation_label_references
    UNION ALL
    SELECT image_id, label_code, box_count, scope_ref
    FROM backup_refs
)
"""


def _normalize_scope(values) -> list[str]:
    if values is None:
        return []
    if isinstance(values, str):
        values = [values]
    return sorted({str(value).strip() for value in values if str(value).strip()})


def _active_project_labels(project_path: Path) -> list[str]:
    """Return the concrete active label codes known when an empty GT is confirmed."""
    catalog = active_project_label_ids(project_path)
    return sorted(catalog) if catalog is not None else []


class AnnotationConflictError(RuntimeError):
    def __init__(self, image_id: str, expected_version: int, actual_version: int):
        self.image_id = str(image_id)
        self.expected_version = int(expected_version)
        self.actual_version = int(actual_version)
        super().__init__(
            f"annotation {self.image_id} changed concurrently: "
            f"expected version {self.expected_version}, actual {self.actual_version}"
        )


class AnnotationLabelStateError(ValueError):
    code = "ANNOTATION_LABEL_STATE_CHANGED"

    def __init__(self, label_codes):
        self.label_codes = tuple(sorted({
            str(code).strip() for code in (label_codes or ())
            if str(code).strip() and str(code).strip() != "*"
        }))
        super().__init__(
            "annotation references inactive or missing project labels: "
            + ", ".join(self.label_codes)
        )


class AnnotationRepository:
    @classmethod
    def open_readonly(cls, project_path: str | Path):
        """Inspect existing canonical GT without creating or upgrading a registry."""
        owner = cls.__new__(cls)
        owner.project_path = Path(project_path)
        owner.path = owner.project_path / "annotations.sqlite3"
        owner._read_only = True
        with closing(owner._connect()) as database:
            if int(database.execute("PRAGMA user_version").fetchone()[0]) != _SCHEMA_VERSION:
                raise ValueError("unsupported read-only annotation schema")
        return owner

    def __init__(self, project_path: str | Path):
        self.project_path = Path(project_path)
        self.project_path.mkdir(parents=True, exist_ok=True)
        self.path = self.project_path / "annotations.sqlite3"
        self._initialize()

    def _connect(self):
        if getattr(self, "_read_only", False):
            db = connect_sqlite(self.path.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)
            db.row_factory = sqlite3.Row
            return observe_connection(db)
        db = connect_sqlite(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=30000")
        return observe_connection(db)

    def _read_schema_version_fast(self) -> int | None:
        if not self.path.is_file():
            return None
        try:
            with closing(
                sqlite3.connect(self.path, timeout=0.25, isolation_level=None)
            ) as db:
                db.execute("PRAGMA busy_timeout=250")
                return int(db.execute("PRAGMA user_version").fetchone()[0])
        except sqlite3.Error:
            return None

    def _reference_index_ready_fast(self) -> bool:
        if not self.path.is_file():
            return False
        try:
            with closing(
                sqlite3.connect(self.path, timeout=0.25, isolation_level=None)
            ) as db:
                db.execute("PRAGMA busy_timeout=250")
                return db.execute(
                    "SELECT 1 FROM annotation_meta "
                    "WHERE key='index_rebuilt_at' LIMIT 1"
                ).fetchone() is not None
        except sqlite3.Error:
            return False

    def _generation_ready_fast(self) -> bool:
        """Cheap probe: an older database must enter ``_initialize`` once to
        install the additive generation keys/triggers, and a database whose
        evidence-table set drifted must enter it once to record the new structure.
        """
        if not self.path.is_file():
            return False
        try:
            with closing(
                sqlite3.connect(self.path, timeout=0.25, isolation_level=None)
            ) as db:
                db.execute("PRAGMA busy_timeout=250")
                keys = int(db.execute(
                    "SELECT COUNT(*) FROM annotation_meta WHERE key IN (?,?,?,?)",
                    (
                        EVIDENCE_GENERATION_KEY, CONFIRMATION_GENERATION_KEY,
                        EVIDENCE_STRUCTURE_KEY, EVIDENCE_STRUCTURE_GENERATION_KEY,
                    ),
                ).fetchone()[0])
                if keys < 4:
                    return False
                trigger = db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='trigger' "
                    "AND name='annotation_delete_backup_evidence_generation_after_insert'"
                ).fetchone()
                if trigger is None:
                    return False
                if db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' "
                    "AND name='owner_change_log'"
                ).fetchone() is None:
                    return False
                if not change_log_ready(db):
                    return False
                recorded = db.execute(
                    "SELECT value FROM annotation_meta WHERE key=?",
                    (EVIDENCE_STRUCTURE_KEY,),
                ).fetchone()
                if recorded is None:
                    return False
                try:
                    recorded_tables = sorted(json.loads(recorded[0]))
                except (TypeError, ValueError):
                    return False
                tables = {
                    str(row[0])
                    for row in db.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                }
                actual = sorted(
                    table for table in _EVIDENCE_STRUCTURE_TABLES if table in tables
                )
                return recorded_tables == actual
        except sqlite3.Error:
            return False

    def _sync_evidence_structure(self, db) -> dict[str, Any]:
        """Record the observed evidence-table set, bumping its lifecycle version.

        The first observation is the baseline (generation 0, no bump). Every later
        change of the set -- a table created, dropped or rebuilt -- increments the
        persisted version, so a snapshot taken before the change can never be
        replayed as if it were newer.
        """
        present = {
            str(row[0])
            for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        actual = sorted(
            table for table in _EVIDENCE_STRUCTURE_TABLES if table in present
        )
        recorded_row = db.execute(
            "SELECT value FROM annotation_meta WHERE key=?",
            (EVIDENCE_STRUCTURE_KEY,),
        ).fetchone()
        recorded: list[str] | None
        if recorded_row is None:
            recorded = None
        else:
            try:
                recorded = sorted(json.loads(recorded_row[0]))
            except (TypeError, ValueError):
                recorded = None
        generation_row = db.execute(
            "SELECT value FROM annotation_meta WHERE key=?",
            (EVIDENCE_STRUCTURE_GENERATION_KEY,),
        ).fetchone()
        generation = int(generation_row[0]) if generation_row is not None else 0
        changed = False
        db.execute(
            "INSERT OR IGNORE INTO annotation_meta(key, value) VALUES (?, '0')",
            (EVIDENCE_STRUCTURE_GENERATION_KEY,),
        )
        if recorded is None:
            db.execute(
                "INSERT INTO annotation_meta(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (EVIDENCE_STRUCTURE_KEY, json.dumps(actual)),
            )
        elif recorded != actual:
            generation += 1
            changed = True
            db.execute(
                "UPDATE annotation_meta SET value=? WHERE key=?",
                (str(generation), EVIDENCE_STRUCTURE_GENERATION_KEY),
            )
            db.execute(
                "UPDATE annotation_meta SET value=? WHERE key=?",
                (json.dumps(actual), EVIDENCE_STRUCTURE_KEY),
            )
        return {"generation": generation, "tables": actual, "changed": changed}

    def _ensure_table_generation(self, db, table: str) -> None:
        """Install the generation keys/triggers for one evidence table."""
        keys = [EVIDENCE_GENERATION_KEY]
        if table == "task_negative_confirmations":
            keys.append(CONFIRMATION_GENERATION_KEY)
        for key in keys:
            db.execute(
                "INSERT OR IGNORE INTO annotation_meta(key, value) VALUES (?, '0')",
                (key,),
            )
            for statement in _generation_trigger_statements(table, key):
                db.execute(statement)

    def _ensure_generation_objects(self, db) -> dict[str, Any]:
        """Install the generation contract additively (idempotent).

        Called by ``_initialize`` (so an existing database upgrades in place
        without a schema-version bump) and by every lazy evidence-table creator,
        so a table created later never writes without its triggers.
        """
        present = {
            str(row[0])
            for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        for table in _EVIDENCE_GENERATION_TABLES:
            if table in present:
                self._ensure_table_generation(db, table)
        result = self._sync_evidence_structure(db)
        ensure_change_log(db, (ANNOTATION_STREAM,), self.project_path.name)
        return result

    def reconcile_evidence_structure(self) -> dict[str, Any]:
        """Owner-certified structure reconciliation (explicit operator entry).

        A table created or dropped outside the owner write paths (raw SQL or an
        external migration) must be certified here before a U3 export may be
        taken; otherwise the export fails closed with
        ``U3_OWNER_STRUCTURE_UNVERIFIED``.
        """
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                result = self._ensure_generation_objects(db)
                db.execute("COMMIT")
                return result
            except Exception:
                db.execute("ROLLBACK")
                raise

    def _initialize(self) -> None:
        if (
            self._read_schema_version_fast() == _SCHEMA_VERSION
            and self._reference_index_ready_fast()
            and self._generation_ready_fast()
        ):
            return
        lock = FileLock(
            str(self.path.resolve()) + ".init.lock",
            timeout=_INIT_LOCK_TIMEOUT,
        )
        rebuild_references = False
        with lock:
            with closing(self._connect()) as db:
                version = int(db.execute("PRAGMA user_version").fetchone()[0])
                if version == _SCHEMA_VERSION:
                    ready = db.execute(
                        "SELECT 1 FROM annotation_meta "
                        "WHERE key='index_rebuilt_at' LIMIT 1"
                    ).fetchone()
                    # Additive: an existing database gets the generation contract
                    # in place, without a schema-version bump.
                    self._ensure_generation_objects(db)
                    db.commit()
                    if ready is not None:
                        return
                    # Rebuild through a fresh writer connection. Closing this
                    # schema probe first avoids retaining a stale read snapshot
                    # while the derived index is reconciled.
                    db.close()
                    self.rebuild_reference_index()
                    return
                if version > _SCHEMA_VERSION:
                    raise RuntimeError(
                        f"annotation repository schema {version} is newer than supported {_SCHEMA_VERSION}"
                    )
                mode = str(db.execute("PRAGMA journal_mode").fetchone()[0]).lower()
                if mode != "wal":
                    mode = str(db.execute("PRAGMA journal_mode=WAL").fetchone()[0]).lower()
                if mode != "wal":
                    raise RuntimeError(
                        f"annotation repository requires WAL mode, got {mode}"
                    )
                db.executescript("""
                    CREATE TABLE IF NOT EXISTS annotations (
                        image_id TEXT PRIMARY KEY,
                        annotation_state TEXT NOT NULL CHECK(annotation_state IN
                            ('unannotated','annotated','confirmed_empty')),
                        version INTEGER NOT NULL, content_digest TEXT NOT NULL,
                        boxes_json TEXT NOT NULL,
                        scope_json TEXT NOT NULL DEFAULT '[]',
                        created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS ix_annotations_state ON annotations(annotation_state, image_id);
                    CREATE INDEX IF NOT EXISTS ix_annotations_updated ON annotations(updated_at);
                    CREATE TABLE IF NOT EXISTS annotation_delete_backup (
                        token TEXT NOT NULL, image_id TEXT NOT NULL,
                        annotation_state TEXT NOT NULL, version INTEGER NOT NULL,
                        content_digest TEXT NOT NULL, boxes_json TEXT NOT NULL,
                        scope_json TEXT NOT NULL, created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY(token, image_id)
                    );
                    CREATE INDEX IF NOT EXISTS ix_annotation_delete_backup_token
                        ON annotation_delete_backup(token, image_id);
                    CREATE TABLE IF NOT EXISTS annotation_label_references (
                        image_id TEXT NOT NULL,
                        label_code TEXT NOT NULL,
                        box_count INTEGER NOT NULL DEFAULT 0,
                        scope_ref INTEGER NOT NULL DEFAULT 0,
                        annotation_state TEXT NOT NULL,
                        source_kind TEXT NOT NULL CHECK(source_kind IN ('sqlite','legacy')),
                        PRIMARY KEY(image_id, label_code)
                    );
                    CREATE INDEX IF NOT EXISTS ix_annotation_label_references_code
                        ON annotation_label_references(label_code, image_id);
                    CREATE TABLE IF NOT EXISTS annotation_meta (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL
                    );
                    INSERT OR IGNORE INTO annotation_meta(key, value)
                        VALUES ('revision', '0');
                    CREATE TRIGGER IF NOT EXISTS annotation_refs_after_insert
                    AFTER INSERT ON annotations BEGIN
                        DELETE FROM annotation_label_references
                         WHERE image_id = NEW.image_id;
                        INSERT INTO annotation_label_references
                            (image_id, label_code, box_count, scope_ref,
                             annotation_state, source_kind)
                        SELECT NEW.image_id,
                               COALESCE(
                                   NULLIF(TRIM(CAST(json_extract(value, '$.label') AS TEXT)), ''),
                                   NULLIF(TRIM(CAST(json_extract(value, '$.code') AS TEXT)), '')
                               ),
                               COUNT(*), 0, NEW.annotation_state, 'sqlite'
                          FROM json_each(NEW.boxes_json)
                         WHERE COALESCE(
                                   NULLIF(TRIM(CAST(json_extract(value, '$.label') AS TEXT)), ''),
                                   NULLIF(TRIM(CAST(json_extract(value, '$.code') AS TEXT)), '')
                               ) IS NOT NULL
                         GROUP BY COALESCE(
                                   NULLIF(TRIM(CAST(json_extract(value, '$.label') AS TEXT)), ''),
                                   NULLIF(TRIM(CAST(json_extract(value, '$.code') AS TEXT)), '')
                               );
                        INSERT INTO annotation_label_references
                            (image_id, label_code, box_count, scope_ref,
                             annotation_state, source_kind)
                        SELECT NEW.image_id, TRIM(CAST(value AS TEXT)), 0, 1,
                               NEW.annotation_state, 'sqlite'
                          FROM json_each(NEW.scope_json)
                         WHERE TRIM(CAST(value AS TEXT)) <> ''
                        ON CONFLICT(image_id, label_code) DO UPDATE SET
                            scope_ref=1,
                            annotation_state=excluded.annotation_state,
                            source_kind='sqlite';
                        UPDATE annotation_meta
                           SET value = CAST(value AS INTEGER) + 1
                         WHERE key = 'revision';
                    END;
                    CREATE TRIGGER IF NOT EXISTS annotation_refs_after_update
                    AFTER UPDATE OF annotation_state, boxes_json, scope_json ON annotations BEGIN
                        DELETE FROM annotation_label_references
                         WHERE image_id = NEW.image_id;
                        INSERT INTO annotation_label_references
                            (image_id, label_code, box_count, scope_ref,
                             annotation_state, source_kind)
                        SELECT NEW.image_id,
                               COALESCE(
                                   NULLIF(TRIM(CAST(json_extract(value, '$.label') AS TEXT)), ''),
                                   NULLIF(TRIM(CAST(json_extract(value, '$.code') AS TEXT)), '')
                               ),
                               COUNT(*), 0, NEW.annotation_state, 'sqlite'
                          FROM json_each(NEW.boxes_json)
                         WHERE COALESCE(
                                   NULLIF(TRIM(CAST(json_extract(value, '$.label') AS TEXT)), ''),
                                   NULLIF(TRIM(CAST(json_extract(value, '$.code') AS TEXT)), '')
                               ) IS NOT NULL
                         GROUP BY COALESCE(
                                   NULLIF(TRIM(CAST(json_extract(value, '$.label') AS TEXT)), ''),
                                   NULLIF(TRIM(CAST(json_extract(value, '$.code') AS TEXT)), '')
                               );
                        INSERT INTO annotation_label_references
                            (image_id, label_code, box_count, scope_ref,
                             annotation_state, source_kind)
                        SELECT NEW.image_id, TRIM(CAST(value AS TEXT)), 0, 1,
                               NEW.annotation_state, 'sqlite'
                          FROM json_each(NEW.scope_json)
                         WHERE TRIM(CAST(value AS TEXT)) <> ''
                        ON CONFLICT(image_id, label_code) DO UPDATE SET
                            scope_ref=1,
                            annotation_state=excluded.annotation_state,
                            source_kind='sqlite';
                        UPDATE annotation_meta
                           SET value = CAST(value AS INTEGER) + 1
                         WHERE key = 'revision';
                    END;
                    CREATE TRIGGER IF NOT EXISTS annotation_refs_after_delete
                    AFTER DELETE ON annotations BEGIN
                        DELETE FROM annotation_label_references
                         WHERE image_id = OLD.image_id;
                        UPDATE annotation_meta
                           SET value = CAST(value AS INTEGER) + 1
                         WHERE key = 'revision';
                    END;
                """)
                columns = {
                    str(row[1])
                    for row in db.execute("PRAGMA table_info(annotations)").fetchall()
                }
                if "scope_json" not in columns:
                    db.execute(
                        "ALTER TABLE annotations "
                        "ADD COLUMN scope_json TEXT NOT NULL DEFAULT '[]'"
                    )
                if version < 3:
                    # Pre-scope databases never persisted negative review evidence.
                    # The only review coverage we can prove is the label of each
                    # positive box, so migrate exactly that evidence and nothing
                    # broader. Schema-v2 repositories may already have the
                    # column while still relying on the old read-time fallback,
                    # so persist their positive evidence during the v3 upgrade.
                    # In particular, confirmed-empty rows remain empty.
                    legacy_rows = db.execute(
                        "SELECT image_id, boxes_json, scope_json FROM annotations "
                        "WHERE annotation_state='annotated'"
                    ).fetchall()
                    for row in legacy_rows:
                        try:
                            existing_scope = _normalize_scope(
                                json.loads(row["scope_json"] or "[]")
                            )
                        except (TypeError, ValueError):
                            existing_scope = []
                        if existing_scope:
                            continue
                        try:
                            boxes = json.loads(row["boxes_json"] or "[]")
                        except (TypeError, ValueError):
                            boxes = []
                        scope = _normalize_scope(
                            box.get("label") or box.get("code")
                            for box in boxes
                            if isinstance(box, dict)
                        )
                        prepared = self._content_payload(
                            boxes,
                            "annotated",
                            scope,
                        )
                        db.execute(
                            "UPDATE annotations SET scope_json=?, content_digest=?, "
                            "version=version+1, updated_at=? WHERE image_id=?",
                            (
                                prepared["scope_payload"],
                                prepared["content_digest"],
                                datetime.now(timezone.utc).isoformat(),
                                row["image_id"],
                            ),
                        )
                self._ensure_generation_objects(db)
                rebuild_references = version < 2
                db.execute(f"PRAGMA user_version={_SCHEMA_VERSION}")
                db.commit()
        if rebuild_references:
            self.rebuild_reference_index()

    @staticmethod
    def _id(image_id):
        image_id = str(image_id)
        if not image_id or any(c in image_id for c in '/\\:') or image_id in {'.', '..'}:
            raise ValueError("invalid annotation image_id")
        return image_id

    def _default_negative_scope(self) -> list[str]:
        return _active_project_labels(self.project_path) or ["*"]

    def _assert_active_label_codes(self, values) -> None:
        catalog = active_project_label_ids(self.project_path)
        if catalog is None:
            return
        referenced = {
            str(value).strip()
            for value in (values or ())
            if str(value).strip() and str(value).strip() != "*"
        }
        unavailable = sorted(referenced - set(catalog))
        if unavailable:
            raise AnnotationLabelStateError(unavailable)

    def _assert_active_annotation_payload(self, boxes, annotation_scope) -> None:
        references = {
            str(box.get("label") or box.get("code") or "").strip()
            for box in (boxes or ())
            if str(box.get("label") or box.get("code") or "").strip()
        }
        references.update(
            str(value).strip()
            for value in (annotation_scope or ())
            if str(value).strip()
        )
        self._assert_active_label_codes(references)

    def _decode_persisted_row(self, row):
        result = dict(row)
        result['boxes'] = json.loads(result.pop('boxes_json'))
        result['annotation_scope'] = _normalize_scope(
            json.loads(result.pop('scope_json', '[]') or '[]')
        )
        return result

    def _legacy_record(self, image_id: str) -> dict:
        path = self.project_path / "annotations" / f"{image_id}.json"
        legacy = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        boxes = legacy.get("boxes") or []
        state = legacy.get("annotation_state") or (
            "annotated" if boxes else "unannotated"
        )
        scope = _normalize_scope(legacy.get("annotation_scope"))
        if state == "annotated" and not scope:
            scope = _normalize_scope(
                box.get("label") or box.get("code") for box in boxes
            )
        return {
            **legacy,
            "image_id": image_id,
            "boxes": boxes,
            "annotation_state": state,
            "annotation_scope": scope,
            "version": 0,
        }

    def get(self, image_id):
        image_id = self._id(image_id)
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT * FROM annotations WHERE image_id=?",
                (image_id,),
            ).fetchone()
        if row:
            return self._decode_persisted_row(row)
        return self._legacy_record(image_id)

    def get_many(self, image_ids):
        ids = list(dict.fromkeys(self._id(value) for value in image_ids))
        if len(ids) > 500:
            raise ValueError("annotation batch lookup is limited to 500 image ids")
        if not ids:
            return {}
        placeholders = ",".join("?" for _ in ids)
        with closing(self._connect()) as db:
            rows = db.execute(
                f"SELECT * FROM annotations WHERE image_id IN ({placeholders})",
                ids,
            ).fetchall()
        result = {
            str(row["image_id"]): self._decode_persisted_row(row)
            for row in rows
        }
        # An empty legacy directory cannot contain a per-image file, so
        # _legacy_record() would only repeat one is_file() per missing ID and
        # return the same empty record. Check the directory once instead.
        legacy_dir = self.project_path / "annotations"
        legacy_dir_has_files = legacy_dir.is_dir() and any(legacy_dir.iterdir())
        for image_id in ids:
            if image_id not in result:
                # The batch query already proved this ID is absent from SQLite.
                # Go straight to legacy JSON fallback instead of opening another
                # connection and repeating the same SELECT once per missing ID.
                result[image_id] = (
                    self._legacy_record(image_id) if legacy_dir_has_files
                    else self._empty_legacy_record(image_id)
                )
        return result

    @staticmethod
    def _empty_legacy_record(image_id: str) -> dict:
        """The exact fallback shape when no legacy annotations directory exists."""
        return {
            "image_id": image_id,
            "boxes": [],
            "annotation_state": "unannotated",
            "annotation_scope": [],
            "version": 0,
        }

    def _content_payload(self, boxes, annotation_state=None, annotation_scope=None):
        boxes = [dict(box) for box in (boxes or [])]
        state = annotation_state or ('annotated' if boxes else 'confirmed_empty')
        if state not in STATES or bool(boxes) != (state == 'annotated'):
            raise ValueError('annotation state does not agree with boxes')
        scope_was_provided = annotation_scope is not None
        scope = _normalize_scope(annotation_scope)
        if state == 'annotated' and not scope and not scope_was_provided:
            scope = _normalize_scope(
                box.get('label') or box.get('code') for box in boxes
            )
        if state == 'confirmed_empty' and not scope and not scope_was_provided:
            scope = self._default_negative_scope()
        if state == 'unannotated':
            scope = []
        boxes_payload = json.dumps(
            boxes, ensure_ascii=False, sort_keys=True, separators=(',', ':'),
            allow_nan=False,
        )
        scope_payload = json.dumps(
            scope, ensure_ascii=False, sort_keys=True, separators=(',', ':'),
        )
        digest_payload = json.dumps(
            {
                'annotation_state': state,
                'annotation_scope': scope,
                'boxes': json.loads(boxes_payload),
            },
            ensure_ascii=False, sort_keys=True, separators=(',', ':'),
            allow_nan=False,
        )
        return {
            'boxes': boxes,
            'annotation_state': state,
            'annotation_scope': scope,
            'boxes_payload': boxes_payload,
            'scope_payload': scope_payload,
            'content_digest': hashlib.sha256(
                digest_payload.encode('utf-8')
            ).hexdigest(),
        }

    def record_digest(self, record) -> str:
        prepared = self._content_payload(
            record.get('boxes') or [],
            record.get('annotation_state'),
            record.get('annotation_scope'),
        )
        return prepared['content_digest']

    def plan_label_remap(
        self, record, *, source_label: str | None = None,
        source_labels=None, target_label: str, target_class_id: int,
    ) -> dict:
        sources = list(dict.fromkeys(
            str(value).strip()
            for value in (
                source_labels
                if source_labels is not None
                else [source_label]
            )
            if str(value or '').strip()
        ))
        target = str(target_label or '').strip()
        if not sources or not target or target in sources:
            raise ValueError('source and target labels are required and must differ')
        planned = self.plan_label_mappings(
            record,
            mappings=[
                {
                    'source_label': source,
                    'target_label': target,
                    'target_class_id': int(target_class_id),
                }
                for source in sources
            ],
        )
        # Preserve the public metric's historical meaning for ordinary label
        # unification. The multi-mapping integrity path reports any scope
        # change because it repairs scopes for every annotation state.
        planned['changed_scope'] = int(
            str(record.get('annotation_state') or '') == 'confirmed_empty'
            and planned['annotation_scope'] != _normalize_scope(
                record.get('annotation_scope')
            )
        )
        return planned

    def plan_label_mappings(self, record, *, mappings) -> dict:
        """Apply several source-to-target mappings to one GT record once."""
        normalized = {}
        for raw in mappings or []:
            source = str(raw.get('source_label') or '').strip()
            target = str(raw.get('target_label') or '').strip()
            try:
                target_class_id = int(raw.get('target_class_id'))
            except (TypeError, ValueError):
                raise ValueError('each label mapping requires a target class id')
            if not source or not target or source == target:
                raise ValueError(
                    'source and target labels are required and must differ'
                )
            candidate = (target, target_class_id)
            if source in normalized and normalized[source] != candidate:
                raise ValueError('one source label cannot map to multiple targets')
            normalized[source] = candidate
        if not normalized:
            raise ValueError('at least one label mapping is required')
        boxes, changed = [], 0
        for raw in record.get('boxes') or []:
            box = dict(raw)
            label = str(box.get('label') or box.get('code') or '').strip()
            identity = normalized.get(label)
            if identity is not None:
                target, target_class_id = identity
                box['label'] = target
                if 'code' in box:
                    box['code'] = target
                box['class_id'] = int(target_class_id)
                box['canonical_label_id'] = target
                box['canonical_project_class_id'] = int(target_class_id)
                changed += 1
            boxes.append(box)
        original_scope = _normalize_scope(record.get('annotation_scope'))
        scope = [
            normalized.get(str(value).strip(), (str(value).strip(), None))[0]
            for value in (record.get('annotation_scope') or [])
            if str(value).strip()
        ]
        prepared = self._content_payload(
            boxes,
            record.get('annotation_state'),
            scope,
        )
        return {
            **prepared,
            'changed_boxes': changed,
            'changed_scope': int(
                prepared['annotation_scope'] != original_scope
            ),
        }

    @staticmethod
    def _reference_rows(record: dict, source_kind: str) -> list[tuple]:
        counts: dict[str, int] = {}
        for box in record.get('boxes') or []:
            code = str(box.get('label') or box.get('code') or '').strip()
            if code:
                counts[code] = counts.get(code, 0) + 1
        scopes = set(_normalize_scope(record.get('annotation_scope')))
        return [
            (
                str(record.get('image_id') or ''),
                code,
                int(counts.get(code) or 0),
                int(code in scopes),
                str(record.get('annotation_state') or 'unannotated'),
                source_kind,
            )
            for code in sorted(set(counts) | scopes)
            if code
        ]

    def rebuild_reference_index(self) -> dict[str, int]:
        """Reconcile the derived lookup index from AnnotationRepository truth.

        SQLite rows shadow same-named legacy JSON records. The index is a query
        accelerator only; callers must continue to read annotations for writes.
        """
        legacy_dir = self.project_path / 'annotations'
        with closing(self._connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                db.execute('DELETE FROM annotation_label_references')
                rows = db.execute('SELECT * FROM annotations ORDER BY image_id').fetchall()
                persisted_ids = {str(row['image_id']) for row in rows}
                reference_rows = []
                for row in rows:
                    reference_rows.extend(
                        self._reference_rows(self._decode_persisted_row(row), 'sqlite')
                    )
                legacy_count = 0
                if legacy_dir.is_dir():
                    for path in sorted(legacy_dir.glob('*.json')):
                        image_id = path.stem
                        if image_id in persisted_ids:
                            continue
                        record = self._legacy_record(image_id)
                        reference_rows.extend(self._reference_rows(record, 'legacy'))
                        legacy_count += 1
                db.executemany(
                    'INSERT INTO annotation_label_references '
                    '(image_id,label_code,box_count,scope_ref,annotation_state,source_kind) '
                    'VALUES (?,?,?,?,?,?)',
                    reference_rows,
                )
                db.execute(
                    "INSERT OR REPLACE INTO annotation_meta(key,value) VALUES ('index_rebuilt_at',?)",
                    (datetime.now(timezone.utc).isoformat(),),
                )
                db.execute('COMMIT')
            except Exception:
                db.execute('ROLLBACK')
                raise
        return {
            'sqlite_records': len(persisted_ids),
            'legacy_records': legacy_count,
            'reference_rows': len(reference_rows),
        }

    def current_revision(self) -> int:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT value FROM annotation_meta WHERE key='revision'"
            ).fetchone()
        return int(row[0]) if row is not None else 0

    def repository_fingerprint(self) -> str:
        with closing(self._connect()) as db:
            row = db.execute(
                'SELECT COUNT(*), COALESCE(MAX(updated_at), \'\') FROM annotations'
            ).fetchone()
        legacy_dir = self.project_path / 'annotations'
        legacy_count = 0
        legacy_latest = 0
        if legacy_dir.is_dir():
            for path in legacy_dir.glob('*.json'):
                try:
                    stat = path.stat()
                except OSError:
                    continue
                legacy_count += 1
                legacy_latest = max(legacy_latest, int(stat.st_mtime_ns))
        payload = json.dumps(
            {
                'revision': self.current_revision(),
                'sqlite_count': int(row[0] or 0),
                'sqlite_latest': str(row[1] or ''),
                'legacy_count': legacy_count,
                'legacy_latest': legacy_latest,
            },
            sort_keys=True,
            separators=(',', ':'),
        )
        return hashlib.sha256(payload.encode('utf-8')).hexdigest()

    def iter_records(self, batch_size: int = 500):
        """Yield all current GT records, with SQLite shadowing legacy JSON."""
        size = max(1, min(5000, int(batch_size)))
        cursor = ''
        persisted_ids: set[str] = set()
        while True:
            with closing(self._connect()) as db:
                rows = db.execute(
                    'SELECT * FROM annotations WHERE image_id>? '
                    'ORDER BY image_id LIMIT ?',
                    (cursor, size),
                ).fetchall()
            if not rows:
                break
            for row in rows:
                image_id = str(row['image_id'])
                persisted_ids.add(image_id)
                yield self._decode_persisted_row(row)
            cursor = str(rows[-1]['image_id'])
        legacy_dir = self.project_path / 'annotations'
        if legacy_dir.is_dir():
            for path in sorted(legacy_dir.glob('*.json')):
                if path.stem not in persisted_ids:
                    yield self._legacy_record(path.stem)

    def training_ground_truth_summary(self, image_ids=None) -> dict:
        """Summarize live formal GT from the normalized reference index.

        This is a read-only training view over AnnotationRepository truth. It
        deliberately ignores delete backups because those rows are not live GT.
        When image_ids is provided, a TEMP table avoids SQLite variable limits
        and keeps 10k/20k/50k selection summaries linear without boxes JSON
        hydration.
        """
        ids = None
        if image_ids is not None:
            ids = list(dict.fromkeys(
                self._id(value) for value in image_ids if str(value)
            ))
            if len(ids) > 100000:
                raise ValueError(
                    "training ground-truth summary is limited to 100000 image ids"
                )

        with closing(self._connect()) as db:
            db.execute("PRAGMA temp_store=FILE")
            db.execute("BEGIN")
            try:
                join_requested = ""
                if ids is not None:
                    db.execute(
                        "CREATE TEMP TABLE requested_training_gt_ids ("
                        "image_id TEXT PRIMARY KEY) WITHOUT ROWID"
                    )
                    if ids:
                        db.executemany(
                            "INSERT OR IGNORE INTO requested_training_gt_ids(image_id) "
                            "VALUES (?)",
                            ((image_id,) for image_id in ids),
                        )
                    join_requested = (
                        " JOIN requested_training_gt_ids requested "
                        "ON requested.image_id=refs.image_id"
                    )

                revision_row = db.execute(
                    "SELECT value FROM annotation_meta WHERE key='revision'"
                ).fetchone()
                rows = db.execute(
                    "SELECT refs.image_id, "
                    "COALESCE(SUM(CASE WHEN refs.annotation_state='annotated' "
                    "THEN refs.box_count ELSE 0 END),0) AS box_count, "
                    "MAX(CASE WHEN refs.annotation_state='confirmed_empty' "
                    "AND refs.scope_ref=1 THEN 1 ELSE 0 END) AS confirmed_empty "
                    "FROM annotation_label_references refs"
                    + join_requested
                    + " GROUP BY refs.image_id "
                    "HAVING box_count > 0 OR confirmed_empty = 1 "
                    "ORDER BY refs.image_id"
                ).fetchall()
                label_rows = db.execute(
                    "SELECT refs.label_code AS label_code, "
                    "COUNT(DISTINCT refs.image_id) AS image_count "
                    "FROM annotation_label_references refs"
                    + join_requested
                    + " WHERE refs.annotation_state='annotated' "
                    "AND refs.box_count>0 AND refs.label_code<>'' "
                    "AND refs.label_code<>'*' "
                    "GROUP BY refs.label_code ORDER BY refs.label_code"
                ).fetchall()
                db.execute("COMMIT")
            except Exception:
                db.execute("ROLLBACK")
                raise

        eligible_ids = [str(row["image_id"]) for row in rows]
        return {
            "revision": int(revision_row[0]) if revision_row is not None else 0,
            "eligible_ids": eligible_ids,
            "eligible_count": len(eligible_ids),
            "box_count": sum(int(row["box_count"] or 0) for row in rows),
            "label_counts": {
                str(row["label_code"]): int(row["image_count"] or 0)
                for row in label_rows
            },
        }

    def label_reference_usage(self) -> dict[str, dict[str, int]]:
        """Aggregate canonical GT references by label in one indexed query."""
        with closing(self._connect()) as db:
            rows = db.execute(
                _BACKUP_REFERENCE_CTE
                + "SELECT label_code, "
                  "COUNT(DISTINCT CASE WHEN box_count>0 THEN image_id END) "
                  "AS positive_images, "
                  "COUNT(DISTINCT CASE WHEN scope_ref=1 THEN image_id END) "
                  "AS scope_images, "
                  "COUNT(DISTINCT image_id) AS affected_images, "
                  "COALESCE(SUM(box_count),0) AS boxes "
                  "FROM all_label_references "
                  "WHERE label_code <> '' "
                  "GROUP BY label_code ORDER BY label_code"
            ).fetchall()
        return {
            str(row["label_code"]): {
                "positive_images": int(row["positive_images"] or 0),
                "scope_images": int(row["scope_images"] or 0),
                "affected_images": int(row["affected_images"] or 0),
                "boxes": int(row["boxes"] or 0),
            }
            for row in rows
        }

    def label_reference_preview(self, label_codes) -> dict[str, int]:
        codes = list(dict.fromkeys(
            str(code).strip() for code in (label_codes or ())
            if str(code).strip() and str(code).strip() != '*'
        ))
        if not codes:
            return {
                'positive_images': 0,
                'scope_images': 0,
                'affected_images': 0,
                'boxes': 0,
            }
        if len(codes) > 100:
            raise ValueError('annotation label reference preview is limited to 100 labels')
        placeholders = ','.join('?' for _ in codes)
        with closing(self._connect()) as db:
            row = db.execute(
                _BACKUP_REFERENCE_CTE
                + f'SELECT '
                  f'COUNT(DISTINCT CASE WHEN box_count>0 THEN image_id END), '
                  f'COUNT(DISTINCT CASE WHEN scope_ref=1 THEN image_id END), '
                  f'COUNT(DISTINCT image_id), COALESCE(SUM(box_count),0) '
                  f'FROM all_label_references '
                  f'WHERE label_code IN ({placeholders})',
                codes,
            ).fetchone()
        return {
            'positive_images': int(row[0] or 0),
            'scope_images': int(row[1] or 0),
            'affected_images': int(row[2] or 0),
            'boxes': int(row[3] or 0),
        }

    def live_reference_snapshot(self, label_codes) -> dict:
        """Freeze live GT references and annotation revision from one SQLite snapshot."""
        codes = list(dict.fromkeys(
            str(code).strip() for code in (label_codes or ())
            if str(code).strip() and str(code).strip() != '*'
        ))
        if not codes:
            return {"revision": self.current_revision(), "image_ids": []}
        if len(codes) > 100:
            raise ValueError('annotation label reference lookup is limited to 100 labels')
        placeholders = ','.join('?' for _ in codes)
        with closing(self._connect()) as db:
            db.execute('BEGIN')
            try:
                revision_row = db.execute(
                    "SELECT value FROM annotation_meta WHERE key='revision'"
                ).fetchone()
                rows = db.execute(
                    f'SELECT DISTINCT image_id FROM annotation_label_references '
                    f'WHERE label_code IN ({placeholders}) ORDER BY image_id',
                    codes,
                ).fetchall()
                db.execute('COMMIT')
            except Exception:
                db.execute('ROLLBACK')
                raise
        return {
            "revision": int(revision_row[0]) if revision_row is not None else 0,
            "image_ids": [str(row[0]) for row in rows],
        }

    def reference_image_ids(self, label_codes) -> list[str]:
        codes = list(dict.fromkeys(
            str(code).strip() for code in (label_codes or ())
            if str(code).strip() and str(code).strip() != '*'
        ))
        if not codes:
            return []
        if len(codes) > 100:
            raise ValueError('annotation label reference lookup is limited to 100 labels')
        placeholders = ','.join('?' for _ in codes)
        with closing(self._connect()) as db:
            rows = db.execute(
                _BACKUP_REFERENCE_CTE
                + f'SELECT DISTINCT image_id FROM all_label_references '
                  f'WHERE label_code IN ({placeholders}) ORDER BY image_id',
                codes,
            ).fetchall()
        return [str(row[0]) for row in rows]

    def remap_labels_if_digests(
        self, requests, *, source_label: str | None = None,
        source_labels=None, target_label: str | None = None,
        target_class_id: int | None = None, mappings=None,
        project_material: bool = True,
    ) -> list[dict]:
        requests = [dict(item) for item in requests or []]
        if len(requests) > 500:
            raise ValueError('annotation remap batch is limited to 500 image ids')
        if not requests:
            return []
        ids = [self._id(item.get('image_id')) for item in requests]
        if len(set(ids)) != len(ids):
            raise ValueError('annotation remap image ids must be unique')
        preloaded = self.get_many(ids)
        results, projections = [], {}
        now = datetime.now(timezone.utc).isoformat()
        target_codes = set()
        for request in requests:
            request_mappings = request.get('mappings') or mappings
            if request_mappings:
                target_codes.update(
                    str(item.get('target_label') or '').strip()
                    for item in request_mappings
                    if str(item.get('target_label') or '').strip()
                )
            elif str(target_label or '').strip():
                target_codes.add(str(target_label).strip())
        from .material_repository import (
            open_material_repository,
            material_annotation_lifecycle_fence,
        )
        has_material_registry = (
            (self.project_path / 'materials.sqlite3').exists()
            or (self.project_path / 'images.json').exists()
        )
        materials = (
            open_material_repository(self.project_path)
            if has_material_registry else None
        )
        with label_governance_fence(
            self.project_path
        ), material_annotation_lifecycle_fence(self.project_path):
            self._assert_active_label_codes(target_codes)
            admitted = (
                materials.assert_formal_annotation_admission({
                    image_id: None for image_id in ids
                })
                if has_material_registry else {}
            )
            with closing(self._connect()) as db:
                db.execute('BEGIN IMMEDIATE')
                try:
                    for request, image_id in zip(requests, ids):
                        row = db.execute(
                            'SELECT * FROM annotations WHERE image_id=?',
                            (image_id,),
                        ).fetchone()
                        current = (
                            self._decode_persisted_row(row)
                            if row is not None else preloaded[image_id]
                        )
                        current_digest = self.record_digest(current)
                        expected = str(request.get('expected_digest') or '')
                        if not expected or current_digest != expected:
                            results.append({
                                'image_id': image_id,
                                'status': 'stale',
                                'current_digest': current_digest,
                            })
                            continue
                        request_mappings = request.get('mappings') or mappings
                        if request_mappings:
                            planned = self.plan_label_mappings(
                                current, mappings=request_mappings,
                            )
                        else:
                            planned = self.plan_label_remap(
                                current,
                                source_label=source_label,
                                source_labels=source_labels,
                                target_label=target_label,
                                target_class_id=target_class_id,
                            )
                        changed_content = planned['content_digest'] != current_digest
                        if changed_content:
                            if row is not None:
                                changed = db.execute(
                                    """UPDATE annotations SET
                                       annotation_state=?, version=version+1,
                                       content_digest=?, boxes_json=?, scope_json=?,
                                       updated_at=?
                                       WHERE image_id=? AND content_digest=?""",
                                    (
                                        planned['annotation_state'],
                                        planned['content_digest'],
                                        planned['boxes_payload'],
                                        planned['scope_payload'],
                                        now,
                                        image_id,
                                        current_digest,
                                    ),
                                ).rowcount
                                if changed != 1:
                                    results.append({
                                        'image_id': image_id,
                                        'status': 'stale',
                                        'current_digest': current_digest,
                                    })
                                    continue
                            else:
                                db.execute(
                                    """INSERT INTO annotations
                                       (image_id, annotation_state, version,
                                        content_digest, boxes_json, scope_json,
                                        created_at, updated_at)
                                       VALUES (?, ?, 1, ?, ?, ?, ?, ?)""",
                                    (
                                        image_id,
                                        planned['annotation_state'],
                                        planned['content_digest'],
                                        planned['boxes_payload'],
                                        planned['scope_payload'],
                                        now,
                                        now,
                                    ),
                                )
                        label_counts = {}
                        for box in planned['boxes']:
                            code = str(
                                box.get('label') or box.get('code') or ''
                            ).strip()
                            if code:
                                label_counts[code] = label_counts.get(code, 0) + 1
                        projections[image_id] = {
                            'annotation_version': (
                                int(current.get('version') or 0)
                                + (1 if changed_content else 0)
                            ),
                            'annotation_state': planned['annotation_state'],
                            'annotation_scope': planned['annotation_scope'],
                            'annotation_hash': planned['content_digest'],
                            'annotated': planned['annotation_state'] in {
                                'annotated', 'confirmed_empty',
                            },
                            'box_count': len(planned['boxes']),
                            'labels': sorted(label_counts),
                            'label_counts': label_counts,
                            # Thumbnail overlays consume this derived preview,
                            # not the formal annotation boxes directly.
                            'annotation_preview': annotation_summary(
                                planned['boxes'], planned['annotation_state'],
                            )['annotation_preview'],
                        }
                        source_hash = str(
                            (admitted.get(image_id) or {}).get('content_sha256') or ''
                        ).strip().lower()
                        if source_hash:
                            projections[image_id][
                                'annotation_source_content_sha256'
                            ] = source_hash
                        results.append({
                            'image_id': image_id,
                            'status': 'applied' if changed_content else 'unchanged',
                            'changed_boxes': int(planned['changed_boxes']),
                            'changed_scope': int(planned.get('changed_scope') or 0),
                            'content_digest': planned['content_digest'],
                        })
                    db.execute('COMMIT')
                except Exception:
                    db.execute('ROLLBACK')
                    raise
        if project_material and projections and (
            (self.project_path / 'materials.sqlite3').exists()
            or (self.project_path / 'images.json').exists()
        ):
            if materials is not None:
                materials.patch_annotation_projections(projections)
        return results

    def summary(self):
        """Count persisted states; legacy JSON remains a per-image lazy fallback."""
        with closing(self._connect()) as db:
            rows = db.execute(
                'SELECT annotation_state, COUNT(*) AS total '
                'FROM annotations GROUP BY annotation_state'
            ).fetchall()
        counts = {state: 0 for state in STATES}
        counts.update({row['annotation_state']: int(row['total']) for row in rows})
        return {**counts, 'total': sum(counts.values())}

    @staticmethod
    def _material_projection(decoded, material, origin, now):
        projection = annotation_summary(
            decoded['boxes'], decoded['annotation_state'],
        )
        origin = str(origin or '').strip()
        if origin:
            projection['annotation_origin'] = origin
        projection.update({
            'annotation_version': int(decoded.get('version') or 0),
            'annotation_scope': list(decoded.get('annotation_scope') or []),
            'annotation_hash': str(decoded.get('content_digest') or ''),
            'annotation_summary_at': str(decoded.get('updated_at') or now),
        })
        if decoded['annotation_state'] in {'annotated', 'confirmed_empty'}:
            projection.update(
                processing_status='processed',
                annotated_at=str(decoded.get('updated_at') or now),
            )
            source_hash = str(
                material.get('content_sha256') or ''
            ).strip().lower()
            if source_hash:
                projection['annotation_source_content_sha256'] = source_hash
                if str(material.get('annotation_review_reason') or '') == 'SOURCE_CONTENT_CHANGED':
                    projection.update(
                        annotation_needs_review=False,
                        annotation_review_reason='',
                        needs_review=False,
                    )
        return projection

    def repair_candidate_commit_projections(self, receipts):
        from .material_repository import open_material_repository, material_annotation_lifecycle_fence

        writes = {row['image_id']: row for row in receipts if row['summary']['gt_write_performed']}
        if not writes or not (self.project_path / 'materials.sqlite3').is_file():
            return
        materials = open_material_repository(self.project_path)
        with material_annotation_lifecycle_fence(self.project_path):
            annotations = self.get_many(writes)
            patches = {}
            for material in materials.get_many(list(writes)):
                image_id = str(material['id'])
                receipt = writes[image_id]
                annotation = annotations.get(image_id) or {}
                if (annotation.get('version') != receipt['version']
                        or annotation.get('content_digest') != receipt['content_digest']
                        or material.get('content_sha256') != receipt['source_sha256']
                        or material.get('source_available') is False
                        or material.get('_dataset_delete_claim') or material.get('_material_batch_delete_claim')
                        or (material.get('annotation_version') == receipt['version']
                            and material.get('annotation_hash') == receipt['content_digest'])):
                    continue
                patches[image_id] = self._material_projection(
                    annotation, material, receipt['summary']['annotation_origin'], annotation['updated_at'],
                )
            if patches:
                materials.patch_annotation_projections(patches)

    def candidate_committed_ids(self, task_id, image_ids):
        ids = list(dict.fromkeys(image_ids))
        if not ids or len(ids) > 200:
            raise ValueError("candidate receipt lookup requires 1-200 image IDs")
        with closing(self._connect()) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='annotation_candidate_commits'").fetchone():
                return set()
            rows = db.execute(
                f"SELECT image_id FROM annotation_candidate_commits "
                f"WHERE task_id=? AND image_id IN ({','.join('?' for _ in ids)})", (task_id, *ids),
            )
            return {row['image_id'] for row in rows}

    def candidate_commit_receipts(self, task_id, operation_id, image_ids):
        ids = list(dict.fromkeys(image_ids))
        if not ids or len(ids) > 200:
            raise ValueError("candidate receipt lookup requires 1-200 image IDs")
        with closing(self._connect()) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='annotation_candidate_commits'").fetchone():
                return {}
            rows = db.execute(
                f"SELECT image_id, receipt_json FROM annotation_candidate_commits "
                f"WHERE task_id=? AND operation_id=? AND image_id IN ({','.join('?' for _ in ids)})",
                (task_id, operation_id, *ids),
            )
            return {row['image_id']: json.loads(row['receipt_json']) for row in rows}

    @staticmethod
    def _record_candidate_commit(db, row, image_id, annotation, expected_version):
        intent = row.get('candidate_commit')
        if not intent:
            return
        if expected_version is None or annotation is None:
            raise ValueError("candidate commit requires versioned formal GT evidence")
        evidence = {**intent, 'expected_version': expected_version,
                    'version': int(annotation['version']),
                    'content_digest': annotation['content_digest']}
        db.execute("INSERT INTO annotation_candidate_commits VALUES (?,?,?,?)",
                   (intent['task_id'], intent['operation_id'], image_id,
                    json.dumps(evidence, ensure_ascii=False, sort_keys=True)))
        append_evidence_event(
            db, "annotations", "annotation_candidate_commits",
            {
                "task_id": str(intent['task_id']),
                "operation_id": str(intent['operation_id']),
                "image_id": str(image_id),
                "receipt_json": json.dumps(
                    evidence, ensure_ascii=False, sort_keys=True
                ),
            },
            project_id=project_id_for_database(db),
        )

    def _validate_protected_candidate_write(self, row, image_id):
        intent = row.get("candidate_commit")
        summary = intent.get("summary") if isinstance(intent, dict) else None
        version = row.get("expected_version")
        if (row["force_version_advance"] is not True or row.get("candidate_proof_only") is not False
                or type(version) is not int or version < 0
                or not isinstance(intent, dict) or not isinstance(summary, dict)
                or intent.get("project_id") != self.project_path.name
                or not isinstance(intent.get("task_id"), str) or not intent["task_id"].strip()
                or intent.get("image_id") != image_id or summary.get("image_id") != image_id
                or summary.get("gt_write_performed") is not True
                or intent.get("source_sha256") != row.get("source_content_sha256")
                or not all(isinstance(value, str) and _SHA256.fullmatch(value) for value in (
                    row.get("expected_content_digest"), intent.get("operation_id"),
                    intent.get("candidate_digest"), intent.get("source_sha256"),
                ))):
            raise ValueError(f"invalid protected formal GT write for {image_id}")

    def record_transfer_evidence(self, rows, *, operation_id: str = "", actor: str = "") -> int:
        """Persist the exact prior formal GT before a negative-pool transfer clears it.

        The current projection must stop carrying target labels, but the original
        annotation is historical evidence and may not disappear without a trace.
        This append-only table is deliberately small and operation-scoped: it is
        written before the clearing revision, so a failed clear leaves the prior
        GT both in place and in evidence. It is not a second annotation store and
        is never used to rehydrate formal GT automatically.
        """
        entries = []
        for row in rows or ():
            image_id = self._id((row or {}).get("image_id"))
            annotation = dict((row or {}).get("annotation") or {})
            version = int(annotation.get("version") or 0)
            digest = str(annotation.get("content_digest") or "")
            payload = json.dumps(annotation, ensure_ascii=False, sort_keys=True, default=str)
            entries.append((image_id, version, digest, payload, str(operation_id or ""),
                            str(actor or ""), datetime.now(timezone.utc).isoformat()))
        if not entries:
            return 0
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute(
                    """CREATE TABLE IF NOT EXISTS annotation_transfer_evidence (
                        image_id TEXT NOT NULL,
                        prior_version INTEGER NOT NULL,
                        prior_digest TEXT NOT NULL,
                        prior_annotation_json TEXT NOT NULL,
                        operation_id TEXT NOT NULL DEFAULT '',
                        actor TEXT NOT NULL DEFAULT '',
                        recorded_at TEXT NOT NULL,
                        PRIMARY KEY(image_id, prior_version, prior_digest)
                    )"""
                )
                self._ensure_table_generation(db, "annotation_transfer_evidence")
                self._sync_evidence_structure(db)
                before = db.total_changes
                db.executemany(
                    "INSERT OR IGNORE INTO annotation_transfer_evidence VALUES (?,?,?,?,?,?,?)",
                    entries,
                )
                inserted = db.total_changes - before
                db.commit()
            except Exception:
                db.rollback()
                raise
        return inserted

    def upsert_many(
        self, rows, *, project_material: bool = True, return_rows: bool = False,
    ):
        rows = [dict(row) for row in (rows or [])]
        if not rows:
            return []
        written = []
        persisted_rows = []
        projections = {}
        changed_annotation_ids = []
        with label_governance_fence(self.project_path):
            prepared_rows = []
            material_expectations = {}
            for row in rows:
                image_id = self._id(row['image_id'])
                scope = row.get('annotation_scope')
                if row.get('review_evidence') and '*' in _normalize_scope(scope):
                    # A new scoped human review must not perpetuate an unknown
                    # historical wildcard as proof for every future task label.
                    scope = sorted((set(_normalize_scope(scope)) - {'*'})
                                   | set(_normalize_scope(row['review_evidence'].get('reviewed_label_codes')))
                                   | {str(box.get('label') or box.get('code') or '') for box in row.get('boxes') or []})
                prepared = self._content_payload(
                    row.get('boxes') or [],
                    row.get('annotation_state'),
                    scope,
                )
                self._assert_active_annotation_payload(
                    prepared['boxes'], prepared['annotation_scope'],
                )
                prepared_rows.append((row, image_id, prepared))
                if prepared['annotation_state'] in {'annotated', 'confirmed_empty'}:
                    material_expectations[image_id] = row.get(
                        'source_content_sha256'
                    )

            from .material_repository import (
                open_material_repository,
                material_annotation_lifecycle_fence,
            )
            has_material_registry = (
                (self.project_path / 'materials.sqlite3').exists()
                or (self.project_path / 'images.json').exists()
            )
            materials = (
                open_material_repository(self.project_path)
                if has_material_registry else None
            )
            with material_annotation_lifecycle_fence(self.project_path):
                admitted = (
                    materials.assert_formal_annotation_admission(
                        material_expectations
                    )
                    if material_expectations and has_material_registry else {}
                )
                with closing(self._connect()) as db:
                    db.execute('BEGIN IMMEDIATE')
                    try:
                        has_review_audit = bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='annotation_negative_reviews'").fetchone())
                        if any(row.get('candidate_commit') for row in rows):
                            db.execute("""CREATE TABLE IF NOT EXISTS annotation_candidate_commits (
                                task_id TEXT NOT NULL, operation_id TEXT NOT NULL, image_id TEXT NOT NULL,
                                receipt_json TEXT NOT NULL, PRIMARY KEY(task_id, image_id))""")
                            self._ensure_generation_objects(db)
                        for row, image_id, prepared in prepared_rows:
                            force_version_advance = bool(row.get("force_version_advance"))
                            if force_version_advance:
                                self._validate_protected_candidate_write(row, image_id)
                            current = (db.execute("SELECT * FROM annotations WHERE image_id=?", (image_id,)).fetchone()
                                       if has_review_audit or row.get('expected_version') is not None else None)
                            actual_version = int(current['version']) if current is not None else 0
                            expected_version = row.get('expected_version')
                            if expected_version is not None:
                                expected_version = int(expected_version)
                                if expected_version < 0:
                                    raise ValueError(
                                        'expected annotation version must be >= 0'
                                    )
                                if actual_version != expected_version:
                                    raise AnnotationConflictError(
                                        image_id, expected_version, actual_version
                                    )
                            expected_digest = row.get("expected_content_digest")
                            if expected_digest is not None:
                                actual_digest = (current["content_digest"] if current is not None
                                                 else self.record_digest(self._legacy_record(image_id)))
                                if expected_version is None or actual_digest != expected_digest:
                                    raise ValueError(f"formal GT content changed: {image_id}")
                            if row.get('candidate_commit') and row.get('candidate_proof_only'):
                                self._record_candidate_commit(db, row, image_id, current, expected_version)
                                continue
                            # A batch absence review proves this exact GT revision.
                            # A later box edit must not silently carry that proof forward.
                            admitted_material = admitted.get(image_id) or {}
                            prior_source = str(admitted_material.get('annotation_source_content_sha256') or '')
                            current_source = str(admitted_material.get('content_sha256') or '')
                            source_changed = (admitted_material.get('annotation_review_reason') == 'SOURCE_CONTENT_CHANGED'
                                              or bool(prior_source and current_source and prior_source != current_source))
                            if current is not None and (current['boxes_json'] != prepared['boxes_payload'] or source_changed):
                                if has_review_audit:
                                    events = db.execute('SELECT reviewed_scope_json FROM annotation_negative_reviews WHERE image_id=? AND annotation_version<=?',
                                                        (image_id, actual_version)).fetchall()
                                    prior_absence = {code for event in events for code in json.loads(event[0])}
                                    checked = set(_normalize_scope(row.get('reviewed_label_codes')))
                                    present = {str(box.get('label') or box.get('code') or '') for box in prepared['boxes']}
                                    revoked = prior_absence - checked - present
                                    scope = set(json.loads(prepared['scope_payload']))
                                    if revoked or ('*' in scope and events):
                                        if '*' in scope:
                                            scope = (scope - {'*'}) | present | checked
                                        scope = sorted(scope - revoked)
                                        prepared = self._content_payload(prepared['boxes'],prepared['annotation_state'],scope)
                            now = datetime.now(timezone.utc).isoformat()
                            db.execute(
                                """INSERT INTO annotations
                                   (image_id, annotation_state, version, content_digest,
                                    boxes_json, scope_json, created_at, updated_at)
                                   VALUES (?, ?, 1, ?, ?, ?, ?, ?)
                                   ON CONFLICT(image_id) DO UPDATE SET
                                       annotation_state=excluded.annotation_state,
                                       version=annotations.version+1,
                                       content_digest=excluded.content_digest,
                                       boxes_json=excluded.boxes_json,
                                       scope_json=excluded.scope_json,
                                       updated_at=excluded.updated_at
                                   WHERE annotations.content_digest != excluded.content_digest OR ?""",
                                (
                                    image_id,
                                    prepared['annotation_state'],
                                    prepared['content_digest'],
                                    prepared['boxes_payload'],
                                    prepared['scope_payload'],
                                    now,
                                    now,
                                    int(force_version_advance),
                                ),
                            )
                            persisted = db.execute(
                                "SELECT * FROM annotations WHERE image_id=?",
                                (image_id,),
                            ).fetchone()
                            if persisted is None:
                                raise RuntimeError(
                                    "annotation upsert did not persist a row"
                                )
                            if force_version_advance and (
                                persisted["image_id"] != image_id
                                or persisted["version"] != expected_version + 1
                                or persisted["content_digest"] != prepared["content_digest"]
                            ):
                                raise RuntimeError(f"protected formal GT write verification failed for {image_id}")
                            decoded = self._decode_persisted_row(persisted)
                            persisted_rows.append(decoded)
                            if current is None or int(persisted["version"]) != int(current["version"]):
                                changed_annotation_ids.append(image_id)
                            self._record_candidate_commit(db, row, image_id, decoded, expected_version)
                            evidence = row.get('review_evidence')
                            if evidence:
                                actor = str(evidence.get('actor_id') or '').strip()
                                labels = _normalize_scope(evidence.get('reviewed_label_codes'))
                                if not actor or not labels or '*' in labels or expected_version is None:
                                    raise ValueError('review evidence requires actor, concrete labels and expected version')
                                db.execute("""CREATE TABLE IF NOT EXISTS annotation_negative_reviews (
                                    image_id TEXT NOT NULL, source_version INTEGER NOT NULL,
                                    actor_id TEXT NOT NULL, reviewed_scope_json TEXT NOT NULL,
                                    source_content_sha256 TEXT NOT NULL, annotation_version INTEGER NOT NULL,
                                    annotation_digest TEXT NOT NULL, reviewed_at TEXT NOT NULL,
                                    PRIMARY KEY(image_id,source_version,actor_id,reviewed_scope_json,source_content_sha256))""")
                                self._ensure_generation_objects(db)
                                has_review_audit = True
                                review_cursor = db.execute('INSERT OR IGNORE INTO annotation_negative_reviews VALUES(?,?,?,?,?,?,?,?)',
                                    (image_id, expected_version, actor, json.dumps(labels),
                                     str(evidence.get('source_content_sha256') or ''), decoded['version'],
                                     decoded['content_digest'], now))
                                if review_cursor.rowcount:
                                    append_evidence_event(
                                        db, "annotations", "annotation_negative_reviews",
                                        {
                                            "image_id": str(image_id),
                                            "source_version": int(expected_version),
                                            "actor_id": str(actor),
                                            "reviewed_scope_json": json.dumps(labels),
                                            "source_content_sha256": str(
                                                evidence.get('source_content_sha256') or ''
                                            ),
                                            "annotation_version": int(decoded['version']),
                                            "annotation_digest": str(decoded['content_digest']),
                                            "reviewed_at": now,
                                        },
                                        project_id=self.project_path.name,
                                    )
                            material = admitted.get(image_id) or {}
                            projection = self._material_projection(decoded, material, row.get('annotation_origin'), now)
                            projections[image_id] = projection
                            written.append(image_id)
                        if changed_annotation_ids:
                            append_annotation_events(
                                db, changed_annotation_ids,
                                project_id=self.project_path.name,
                            )
                        db.execute('COMMIT')
                    except Exception:
                        db.execute('ROLLBACK')
                        raise
                if project_material and projections and materials is not None:
                    # Material metadata is a derived searchable projection only.
                    materials.patch_annotation_projections(projections)
        return persisted_rows if return_rows else written

    def upsert(
        self, image_id, boxes, annotation_state=None, annotation_scope=None,
        *, project_material: bool = True, expected_version=None,
        source_content_sha256=None, annotation_origin=None, review_evidence=None, reviewed_label_codes=None,
    ):
        persisted = self.upsert_many([{
            'image_id': image_id,
            'boxes': boxes,
            'annotation_state': annotation_state,
            'annotation_scope': annotation_scope,
            'expected_version': expected_version,
            'source_content_sha256': source_content_sha256,
            'annotation_origin': annotation_origin,
            'review_evidence': review_evidence,
            'reviewed_label_codes': reviewed_label_codes,
        }], project_material=project_material, return_rows=True)
        if not persisted:
            raise RuntimeError("annotation upsert did not return a persisted row")
        return persisted[0]

    def task_negative_confirmation_revision(self):
        with closing(self._connect()) as db:
            try:
                return int(db.execute(
                    'SELECT COUNT(*) FROM task_negative_confirmations'
                ).fetchone()[0])
            except sqlite3.OperationalError as error:
                if 'no such table' in str(error).lower():
                    return 0
                raise

    def _generation(self, key: str) -> int:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT value FROM annotation_meta WHERE key=?", (key,)
            ).fetchone()
        return int(row[0]) if row is not None else 0

    def task_negative_confirmation_generation(self) -> int:
        """Owner-side monotonic version of the task negative receipt set."""
        return self._generation(CONFIRMATION_GENERATION_KEY)

    def evidence_generation(self) -> int:
        """Owner-side monotonic version of every historical evidence table."""
        return self._generation(EVIDENCE_GENERATION_KEY)

    def evidence_structure(self) -> dict[str, object]:
        """Persisted evidence-table lifecycle version and the recorded table set."""
        with closing(self._connect()) as db:
            generation = db.execute(
                "SELECT value FROM annotation_meta WHERE key=?",
                (EVIDENCE_STRUCTURE_GENERATION_KEY,),
            ).fetchone()
            recorded = db.execute(
                "SELECT value FROM annotation_meta WHERE key=?",
                (EVIDENCE_STRUCTURE_KEY,),
            ).fetchone()
        tables = None
        if recorded is not None:
            try:
                tables = sorted(json.loads(recorded[0]))
            except (TypeError, ValueError):
                tables = None
        return {
            "generation": int(generation[0]) if generation is not None else 0,
            "tables": tables,
        }

    def task_negative_receipts(self, context_key, image_ids=None):
        """Read additive task evidence without migrating or changing formal GT."""
        with closing(self._connect()) as db:
            ids = list(dict.fromkeys(str(i) for i in image_ids or []))
            result = []
            try:
                for offset in range(0, max(1, len(ids)), 500):
                    chunk = ids[offset:offset+500]
                    query = 'SELECT evidence_json FROM task_negative_confirmations WHERE context_key=?'
                    params = [context_key]
                    if chunk:
                        query += " AND json_extract(evidence_json,'$.image_id') IN (" + ','.join('?' for _ in chunk) + ')'
                        params.extend(chunk)
                    result.extend(json.loads(row[0]) for row in db.execute(query, params))
            except sqlite3.OperationalError as error:
                if 'no such table' in str(error).lower():
                    return []
                raise
            return result

    def confirm_task_negatives(self, context_key, evidences, actor):
        from .material_repository import material_annotation_lifecycle_fence

        # Same lifecycle fence the U3 shadow export holds: a confirmation can
        # never land between the export's snapshot reads and its revision
        # re-check. Lock order is fence -> SQLite, like every other formal GT and
        # material write; nothing acquires them in the opposite order.
        with material_annotation_lifecycle_fence(self.project_path):
            with closing(self._connect()) as db:
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    db.execute("CREATE TABLE IF NOT EXISTS task_negative_confirmations (receipt_id TEXT PRIMARY KEY, context_key TEXT NOT NULL, evidence_json TEXT NOT NULL)")
                    db.execute("CREATE INDEX IF NOT EXISTS task_negative_context_idx ON task_negative_confirmations(context_key)")
                    # Created together with the table: the trigger exists before the
                    # first receipt and bumps atomically with every row change.
                    self._ensure_generation_objects(db)
                    current_by_id = {}
                    ids = [self._id(e['image_id']) for e in evidences]
                    for offset in range(0, len(ids), 500):
                        chunk = ids[offset:offset+500]
                        current_by_id.update({str(r['image_id']): r for r in db.execute(
                            'SELECT * FROM annotations WHERE image_id IN (' + ','.join('?' for _ in chunk) + ')', chunk)})
                    for evidence in evidences:
                        image_id = self._id(evidence['image_id'])
                        current = current_by_id.get(image_id)
                        record = self._decode_persisted_row(current) if current else self._legacy_record(image_id)
                        if (int(record.get('version') or 0) != evidence['annotation_version'] or
                                str(record.get('content_digest') or '') != evidence['annotation_hash']):
                            raise ValueError('标注已变化，请重新检查并确认')
                        value = dict(evidence, actor=actor, confirmed_at=datetime.now(timezone.utc).isoformat())
                        marker = db.execute('INSERT OR IGNORE INTO task_negative_confirmations VALUES(?,?,?)',
                                   (evidence['receipt_id'], context_key, json.dumps(value, ensure_ascii=False, sort_keys=True)))
                        if marker.rowcount:
                            append_confirmation_event(
                                db, str(evidence['receipt_id']), str(context_key),
                                value,
                                project_id=self.project_path.name,
                            )
                            append_evidence_event(
                                db, "annotations", "task_negative_confirmations",
                                {
                                    "receipt_id": str(evidence['receipt_id']),
                                    "context_key": str(context_key),
                                    "evidence_json": json.dumps(
                                        value, ensure_ascii=False, sort_keys=True
                                    ),
                                },
                                project_id=self.project_path.name,
                            )
        return [e['receipt_id'] for e in evidences]

    def negative_review_evidence(self, image_id, source_version, actor_id, labels, source_hash):
        """Audit lookup only; current GT remains the training authority."""
        with closing(self._connect()) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='annotation_negative_reviews'").fetchone():
                return None
            row = db.execute('SELECT * FROM annotation_negative_reviews WHERE image_id=? AND source_version=? AND actor_id=? AND reviewed_scope_json=? AND source_content_sha256=?',
                (self._id(image_id),int(source_version),str(actor_id),json.dumps(_normalize_scope(labels)),str(source_hash))).fetchone()
            return dict(row) if row else None

    def exists(self, image_id) -> bool:
        image_id = self._id(image_id)
        with closing(self._connect()) as db:
            return db.execute(
                "SELECT 1 FROM annotations WHERE image_id=?", (image_id,)
            ).fetchone() is not None

    @staticmethod
    def _delete_token(token) -> str:
        token = str(token or "").strip()
        if (
            not token
            or len(token) > 128
            or any(character in token for character in "/\\:\x00")
            or token in {".", ".."}
        ):
            raise ValueError("invalid annotation delete token")
        return token

    def delete_backup_count(self, token) -> int:
        token = self._delete_token(token)
        with closing(self._connect()) as db:
            return int(db.execute(
                "SELECT COUNT(*) FROM annotation_delete_backup WHERE token=?",
                (token,),
            ).fetchone()[0])

    def prepare_delete(self, token, image_ids) -> int:
        """Persist an idempotent SQLite backup before dataset deletion can remove GT."""
        token = self._delete_token(token)
        ids = list(dict.fromkeys(self._id(value) for value in image_ids))
        if not ids:
            return 0
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                db.executemany(
                    """INSERT OR IGNORE INTO annotation_delete_backup
                       (token, image_id, annotation_state, version, content_digest,
                        boxes_json, scope_json, created_at, updated_at)
                       SELECT ?, image_id, annotation_state, version, content_digest,
                              boxes_json, scope_json, created_at, updated_at
                       FROM annotations WHERE image_id=?""",
                    ((token, image_id) for image_id in ids),
                )
                count = int(db.execute(
                    "SELECT COUNT(*) FROM annotation_delete_backup WHERE token=?",
                    (token,),
                ).fetchone()[0])
                append_evidence_events(
                    db, "annotations",
                    (
                        ("annotation_delete_backup", dict(row))
                        for row in db.execute(
                            "SELECT * FROM annotation_delete_backup WHERE token=?",
                            (token,),
                        )
                    ),
                    project_id=self.project_path.name,
                )
                db.execute("COMMIT")
                return count
            except Exception:
                db.execute("ROLLBACK")
                raise

    def finalize_delete(self, token) -> int:
        """Delete matching annotation truth and remain idempotent after a crash.

        A recovery run may arrive after the annotation rows were already deleted
        but before the journal/backup cleanup completed. Missing rows are therefore
        treated as already finalized. A newer row with a different digest still
        fails closed and is never removed.
        """
        token = self._delete_token(token)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                conflict = db.execute(
                    """SELECT annotations.image_id
                       FROM annotations
                       JOIN annotation_delete_backup backup
                         ON backup.image_id=annotations.image_id
                       WHERE backup.token=?
                         AND backup.content_digest<>annotations.content_digest
                       LIMIT 1""",
                    (token,),
                ).fetchone()
                if conflict is not None:
                    raise RuntimeError(
                        "annotation changed during dataset deletion; refusing stale delete"
                    )
                doomed = db.execute(
                    """SELECT annotations.*
                       FROM annotations
                       JOIN annotation_delete_backup backup
                         ON backup.image_id=annotations.image_id
                        WHERE backup.token=?
                          AND backup.content_digest=annotations.content_digest""",
                    (token,),
                ).fetchall()
                cursor = db.execute(
                    """DELETE FROM annotations
                       WHERE EXISTS (
                         SELECT 1 FROM annotation_delete_backup backup
                         WHERE backup.token=?
                           AND backup.image_id=annotations.image_id
                           AND backup.content_digest=annotations.content_digest
                       )""",
                    (token,),
                )
                deleted = max(0, int(cursor.rowcount))
                if doomed:
                    append_annotation_deletes(
                        db, doomed, reason="delete",
                        project_id=self.project_path.name,
                    )
                db.execute("COMMIT")
                return deleted
            except Exception:
                db.execute("ROLLBACK")
                raise

    def restore_delete(self, token) -> int:
        """Restore missing GT without reviving labels that governance retired."""
        token = self._delete_token(token)
        with label_governance_fence(self.project_path):
            with closing(self._connect()) as db:
                db.execute("BEGIN IMMEDIATE")
                try:
                    rows = db.execute(
                        """SELECT backup.image_id, backup.annotation_state,
                                  backup.version, backup.content_digest,
                                  backup.boxes_json, backup.scope_json,
                                  backup.created_at, backup.updated_at,
                                  live.image_id AS existing_image_id
                           FROM annotation_delete_backup AS backup
                           LEFT JOIN annotations AS live
                             ON live.image_id=backup.image_id
                           WHERE backup.token=?
                           ORDER BY backup.image_id""",
                        (token,),
                    ).fetchall()
                    for row in rows:
                        if row["existing_image_id"] is not None:
                            continue
                        boxes = json.loads(row["boxes_json"] or "[]")
                        scope = _normalize_scope(
                            json.loads(row["scope_json"] or "[]")
                        )
                        self._assert_active_annotation_payload(boxes, scope)
                    db.executemany(
                        """INSERT OR IGNORE INTO annotations
                           (image_id, annotation_state, version, content_digest,
                            boxes_json, scope_json, created_at, updated_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            (
                                row["image_id"],
                                row["annotation_state"],
                                row["version"],
                                row["content_digest"],
                                row["boxes_json"],
                                row["scope_json"],
                                row["created_at"],
                                row["updated_at"],
                            )
                            for row in rows
                        ),
                    )
                    restored_ids = [
                        str(row["image_id"]) for row in rows
                        if row["existing_image_id"] is None
                    ]
                    db.execute(
                        "DELETE FROM annotation_delete_backup WHERE token=?",
                        (token,),
                    )
                    if restored_ids:
                        append_annotation_events(
                            db, restored_ids,
                            project_id=self.project_path.name,
                        )
                    db.execute("COMMIT")
                    return len(rows)
                except Exception:
                    db.execute("ROLLBACK")
                    raise

    def complete_delete(self, token) -> int:
        token = self._delete_token(token)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            try:
                removed = db.execute(
                    "SELECT * FROM annotation_delete_backup WHERE token=?", (token,)
                ).fetchall()
                cursor = db.execute(
                    "DELETE FROM annotation_delete_backup WHERE token=?", (token,)
                )
                if removed:
                    append_evidence_events(
                        db, "annotations",
                        (
                            ("annotation_delete_backup", dict(row))
                            for row in removed
                        ),
                        event_kind="delete",
                        project_id=self.project_path.name,
                    )
                db.execute("COMMIT")
                return max(0, int(cursor.rowcount))
            except Exception:
                db.execute("ROLLBACK")
                raise

    def remove(self, image_ids):
        ids = list(dict.fromkeys(self._id(value) for value in image_ids))
        if not ids:
            return
        with closing(self._connect()) as db, db:
            placeholders = ",".join("?" for _ in ids)
            removed = db.execute(
                f"SELECT * FROM annotations WHERE image_id IN ({placeholders})",
                ids,
            ).fetchall()
            db.executemany(
                'DELETE FROM annotations WHERE image_id=?',
                ((image_id,) for image_id in ids),
            )
            if removed:
                append_annotation_deletes(
                    db, removed, reason="remove",
                    project_id=self.project_path.name,
                )

def open_annotation_repository(
    project_path: str | Path,
    *,
    provider: str | None = None,
    dsn: str | None = None,
    environ: Mapping[str, str] | None = None,
    allow_stale_sqlite: bool = False,
):
    """Open the authoritative formal-GT owner for one project.

    SQLite stays the default. PostgreSQL is only opened with the project's U3
    admission record and a matching DSN, and never falls back to SQLite.
    """
    from .material_repository import (
        MaterialStoreProviderError,
        material_store_admission,
        resolve_material_store_provider,
    )

    environment = os.environ if environ is None else environ
    selected = resolve_material_store_provider(provider, environ=environment)
    admission = material_store_admission(project_path)
    if selected == "sqlite":
        if admission is not None and not allow_stale_sqlite:
            raise MaterialStoreProviderError("MATERIAL_STORE_POSTGRES_ADMISSION_ACTIVE")
        return AnnotationRepository(project_path)
    resolved_dsn = str(dsn or environment.get("MC_MATERIAL_POSTGRES_DSN") or "").strip()
    if not resolved_dsn:
        raise MaterialStoreProviderError("MATERIAL_STORE_POSTGRES_DSN_MISSING")
    if admission is None:
        raise MaterialStoreProviderError("MATERIAL_STORE_POSTGRES_ADMISSION_REQUIRED")
    if hashlib.sha256(resolved_dsn.encode("utf-8")).hexdigest() != str(admission.get("dsn_sha256") or ""):
        raise MaterialStoreProviderError("MATERIAL_STORE_POSTGRES_DSN_MISMATCH")
    from .annotation_postgres_repository import PostgresAnnotationRepository

    return PostgresAnnotationRepository(
        project_path, resolved_dsn, project_id=Path(project_path).name, admission=admission,
    )
