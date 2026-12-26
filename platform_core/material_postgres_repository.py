"""PostgreSQL owner for the U3 material domain (U3-A core).

The authorized ``w3_material_gt`` schema stores the business row in ``payload``
JSONB plus denormalized columns for bounded filtering. This class is the single
PostgreSQL implementation behind ``open_material_repository``.
"""
from __future__ import annotations

import json
from functools import wraps
import sqlite3
from contextlib import closing, contextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .material_repository import (
    DATASET_DELETE_CLAIM_FIELD,
    MATERIAL_BATCH_DELETE_CLAIM_FIELD,
    MATERIAL_READ_CHUNK,
    AnnotationMaterialLifecycleError,
    AnnotationProjectionConflictError,
    MaterialStoreProviderError,
    MaterialTaskInputConflictError,
    material_annotation_lifecycle_fence,
    material_dataset_matches,
    material_from_postgres,
    material_postgres_row,
    normalize_material,
)
from .material_selection import MaterialFilters, MaterialSelectionSpec
from .material_store import MaterialSnapshot

SCHEMA = "w3_material_gt"
MAX_PAGE_SIZE = 200


def _lifecycle_fenced(method):
    """Serialize PG Material lifecycle writes with the shared project fence."""
    @wraps(method)
    def wrapper(self, *args, **kwargs):
        with material_annotation_lifecycle_fence(self.project_path):
            return method(self, *args, **kwargs)
    return wrapper


_ANNOTATION_STATE_SQL = (
    "COALESCE(NULLIF(m.payload->>'annotation_state', ''), NULLIF(m.payload->>'annotation_status', ''), "
    "CASE WHEN m.annotated<>0 THEN 'annotated' ELSE 'unannotated' END)"
)


class PostgresMaterialRepository:
    """Bounded, project-scoped PostgreSQL material owner."""

    def __init__(self, project_path: str | Path, dsn: str, *, project_id: str = "", admission: Mapping[str, Any] | None = None) -> None:
        self.project_path = Path(project_path)
        self.project_id = str(project_id or self.project_path.name)
        self.dsn = str(dsn)
        self.admission = dict(admission or {})

    def _connect(self):
        import psycopg
        from psycopg.rows import dict_row
        return psycopg.connect(self.dsn, row_factory=dict_row)

    # -- revision ---------------------------------------------------------
    def current_revision(self) -> int:
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT revision FROM {SCHEMA}.store_revision WHERE project_id=%s AND store=%s",
                (self.project_id, "materials"),
            )
            row = cursor.fetchone()
        return int(row["revision"] or 0) if row else 0

    def _bump_revision(self, cursor, store: str = "materials") -> None:
        cursor.execute(
            f"INSERT INTO {SCHEMA}.store_revision(project_id, store, revision, recorded_at) "
            "VALUES (%s,%s,1,now()) ON CONFLICT (project_id, store) DO UPDATE "
            "SET revision=COALESCE(" + SCHEMA + ".store_revision.revision,0)+1, recorded_at=now()",
            (self.project_id, store),
        )

    # -- reads ------------------------------------------------------------
    def read(self) -> MaterialSnapshot:
        # Rows and revision must come from one consistent snapshot.
        with closing(self._connect()) as connection:
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            with connection.cursor() as cursor:
                cursor.execute(
                    f"SELECT revision FROM {SCHEMA}.store_revision WHERE project_id=%s AND store=%s",
                    (self.project_id, "materials"),
                )
                revision_row = cursor.fetchone()
                cursor.execute(
                    f"SELECT * FROM {SCHEMA}.material WHERE project_id=%s ORDER BY created_at, id",
                    (self.project_id,),
                )
                rows = [material_from_postgres(row) for row in cursor.fetchall()]
            connection.commit()
        revision = int(revision_row["revision"] or 0) if revision_row else 0
        return MaterialSnapshot(revision=revision, rows=rows)

    def get(self, image_id: str) -> dict[str, Any] | None:
        rows = self.get_many([image_id])
        return rows[0] if rows else None

    def get_many(self, image_ids: Iterable[str]) -> list[dict[str, Any]]:
        ids = [str(value) for value in image_ids if str(value or "").strip()]
        if not ids:
            return []
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT * FROM {SCHEMA}.material WHERE project_id=%s AND id = ANY(%s)",
                (self.project_id, ids),
            )
            found = {str(row["id"]): material_from_postgres(row) for row in cursor.fetchall()}
        return [found[value] for value in ids if value in found]

    def find_existing_content_hashes(self, hashes: Iterable[str]) -> set[str]:
        """Return normalized content SHA256 values already indexed for this project."""
        existing: set[str] = set()
        pending: set[str] = set()
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            def fetch_pending() -> None:
                if not pending:
                    return
                batch = list(pending)
                cursor.execute(
                    "SELECT DISTINCT lower(btrim(content_sha256)) AS content_sha256 "
                    f"FROM {SCHEMA}.material WHERE project_id=%s "
                    "AND content_sha256 IS NOT NULL "
                    "AND btrim(content_sha256) <> '' "
                    "AND lower(btrim(content_sha256)) = ANY(%s)",
                    (self.project_id, batch),
                )
                existing.update(
                    str(row["content_sha256"]) for row in cursor.fetchall()
                )
                pending.clear()

            for value in hashes:
                content_hash = str(value or "").strip().lower()
                if not content_hash or content_hash in existing:
                    continue
                pending.add(content_hash)
                if len(pending) == 500:
                    fetch_pending()
            fetch_pending()
        return existing

    def find_existing_storage_references(
        self, references: Iterable[tuple[object, object]],
    ) -> set[tuple[str, str]]:
        """Return exact source/object-key pairs already indexed in bounded batches."""
        existing: set[tuple[str, str]] = set()
        pending: set[tuple[str, str]] = set()
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            def fetch_pending() -> None:
                if not pending:
                    return
                batch = list(pending)
                cursor.execute(
                    "SELECT DISTINCT m.storage_source_id, m.object_key "
                    f"FROM {SCHEMA}.material m "
                    "JOIN unnest(%s::text[], %s::text[]) "
                    "AS requested(storage_source_id, object_key) "
                    "ON requested.storage_source_id=m.storage_source_id "
                    "AND requested.object_key=m.object_key "
                    "WHERE m.project_id=%s",
                    (
                        [reference[0] for reference in batch],
                        [reference[1] for reference in batch],
                        self.project_id,
                    ),
                )
                existing.update(
                    (str(row["storage_source_id"]), str(row["object_key"]))
                    for row in cursor.fetchall()
                )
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

    def get_by_storage_references(self, references) -> dict[tuple[str, str], dict]:
        """Decode requested source/object pairs, keeping the first created row per pair."""
        references = list(references)
        if len(references) > 500:
            raise ValueError("storage reference lookup is limited to 500")

        def reference_text(value):
            if value is None:
                return None
            if isinstance(value, bool):
                return "1" if value else "0"
            return value if isinstance(value, str) else str(value)

        requested = []
        seen = set()
        for source_id, object_key in references:
            pair = (reference_text(source_id), reference_text(object_key))
            if pair[0] is None or pair[1] is None or pair in seen:
                continue
            seen.add(pair)
            requested.append(pair)
        if not requested:
            return {}
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT m.* FROM {SCHEMA}.material m "
                "JOIN unnest(%s::text[], %s::text[]) "
                "AS requested(storage_source_id, object_key) "
                "ON requested.storage_source_id=m.storage_source_id "
                "AND requested.object_key=m.object_key "
                "WHERE m.project_id=%s ORDER BY m.created_at, m.id",
                (
                    [reference[0] for reference in requested],
                    [reference[1] for reference in requested],
                    self.project_id,
                ),
            )
            result: dict[tuple[str, str], dict] = {}
            for row in cursor.fetchall():
                value = material_from_postgres(row)
                result.setdefault(
                    (str(value["storage_source_id"]), str(value["object_key"])),
                    value,
                )
            return result

    def _dataset_delete_claims(self, cursor, dataset_id=None) -> list[dict[str, Any]]:
        cursor.execute(
            f"SELECT * FROM {SCHEMA}.material "
            "WHERE project_id=%s AND payload ? %s::text ORDER BY created_at,id",
            (self.project_id, DATASET_DELETE_CLAIM_FIELD),
        )
        normalized_dataset = None if dataset_id is None else str(dataset_id)
        rows = [material_from_postgres(row) for row in cursor.fetchall()]
        return [
            row for row in rows
            if row.get(DATASET_DELETE_CLAIM_FIELD)
            and (
                normalized_dataset is None
                or str(row.get("dataset_id") or "default") == normalized_dataset
            )
        ]

    def list_dataset_delete_claims(self, dataset_id=None) -> list[dict[str, Any]]:
        """Read only this project's marked metadata, including valid claims."""
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            return self._dataset_delete_claims(cursor, dataset_id)

    def consume_many(
        self,
        image_ids: Iterable[str],
        consume,
        *,
        chunk_size: int = MATERIAL_READ_CHUNK,
    ) -> None:
        """Read ids in bounded chunks over a single connection.

        Provider-parity with ``MaterialRepository.consume_many``: one connection,
        input order preserved, project-scoped ``ANY`` parameters, bounded chunks,
        and the same ``material_from_postgres`` row conversion as ``get_many``.
        Missing ids keep the "absent from the dict" semantics. The read runs in a
        read-only repeatable-read transaction so one caller never mixes two
        material revisions.
        """
        ordered = list(dict.fromkeys(
            str(value).strip() for value in image_ids if str(value or "").strip()
        ))
        if not ordered:
            return
        size = max(1, min(int(chunk_size), 2_000))
        with closing(self._connect()) as connection:
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            try:
                with connection.cursor() as cursor:
                    for offset in range(0, len(ordered), size):
                        chunk = ordered[offset:offset + size]
                        cursor.execute(
                            f"SELECT * FROM {SCHEMA}.material "
                            "WHERE project_id=%s AND id = ANY(%s)",
                            (self.project_id, chunk),
                        )
                        found = {str(row["id"]): material_from_postgres(row)
                                 for row in cursor.fetchall()}
                        consume(chunk, found)
            finally:
                connection.rollback()

    def list_all_ids(self) -> list[str]:
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT id FROM {SCHEMA}.material WHERE project_id=%s ORDER BY created_at, id",
                (self.project_id,),
            )
            return [str(row["id"]) for row in cursor.fetchall()]

    def _filters(self, filters: MaterialFilters | Mapping[str, Any] | None = None, **legacy: Any) -> tuple[list[str], list[Any]]:
        if filters is not None and legacy:
            raise ValueError("pass either filters or keyword filters, not both")
        selected = MaterialFilters.from_mapping(filters if filters is not None else legacy)
        clauses: list[str] = ["m.project_id=%s"]
        params: list[Any] = [self.project_id]
        if selected.query:
            clauses.append("m.filename ILIKE %s")
            params.append(f"%{selected.query}%")
        if selected.storage_source_ids:
            clauses.append("m.storage_source_id = ANY(%s)")
            params.append(list(selected.storage_source_ids))
        if selected.processing_status:
            if selected.processing_status == "unprocessed":
                clauses.append("m.processing_status IN ('unprocessed','pending_decision','cleaning')")
            else:
                clauses.append("m.processing_status=%s")
                params.append(selected.processing_status)
        if selected.split:
            clauses.append("COALESCE(m.payload->>'split','unassigned')=%s")
            params.append(selected.split)
        if selected.annotated is not None:
            clauses.append("m.annotated=%s")
            params.append(int(selected.annotated))
        if selected.dataset_id:
            clauses.append("COALESCE(NULLIF(m.payload->>'dataset_id',''),'default') = %s")
            params.append(selected.dataset_id)
        if selected.source_batch_id:
            if selected.source_batch_image_ids:
                clauses.append("(m.payload->>'import_batch_id'=%s OR m.id = ANY(%s))")
                params.extend([selected.source_batch_id, list(selected.source_batch_image_ids)])
            else:
                clauses.append("m.payload->>'import_batch_id'=%s")
                params.append(selected.source_batch_id)
        if selected.created_from:
            clauses.append("m.created_at >= %s")
            params.append(selected.created_from)
        if selected.created_to:
            clauses.append("m.created_at < %s")
            params.append((date.fromisoformat(selected.created_to) + timedelta(days=1)).isoformat())
        if selected.quality_status == "pending_decision":
            clauses.append("m.processing_status IN ('unprocessed','pending_decision')")
        elif selected.quality_status == "processed":
            clauses.append("m.processing_status='processed'")
        elif selected.quality_status == "issue":
            clauses.append("m.payload->>'quality_status'='issue'")
        review_flags = "(LOWER(COALESCE(m.payload->>'annotation_needs_review','false')) IN ('true','1') OR LOWER(COALESCE(m.payload->>'external_annotation_needs_review','false')) IN ('true','1') OR LOWER(COALESCE(m.payload->>'needs_review','false')) IN ('true','1'))"
        if selected.annotation_state == "needs_review":
            clauses.append(review_flags)
        elif selected.annotation_state == "partial":
            clauses.append(f"NOT {review_flags}")
            clauses.append("m.annotated <> 0")
            clauses.append(f"NOT EXISTS (SELECT 1 FROM {SCHEMA}.material_annotation_scope s WHERE s.project_id=m.project_id AND s.material_id=m.id AND s.label_code='*')")
            if selected.partial_labels:
                clauses.append(f"EXISTS (SELECT 1 FROM {SCHEMA}.material_annotation_scope s WHERE s.project_id=m.project_id AND s.material_id=m.id AND s.label_code = ANY(%s))")
                params.append(list(selected.partial_labels))
        elif selected.annotation_state:
            clauses.append(f"{_ANNOTATION_STATE_SQL}=%s")
            params.append(selected.annotation_state)
            clauses.append(f"NOT {review_flags}")
        if selected.sample_kind == "positive":
            clauses.append(f"{_ANNOTATION_STATE_SQL}='annotated'")
            clauses.append("m.box_count > 0")
            clauses.append(f"NOT {review_flags}")
        elif selected.sample_kind == "negative":
            clauses.append(f"{_ANNOTATION_STATE_SQL}='confirmed_empty'")
            clauses.append(f"NOT {review_flags}")
        if selected.labels:
            clauses.append(f"EXISTS (SELECT 1 FROM {SCHEMA}.material_label ml WHERE ml.project_id=m.project_id AND ml.material_id=m.id AND ml.label_code = ANY(%s))")
            params.append(list(selected.labels))
        return clauses, params

    def annotation_counts(self, filters: MaterialFilters) -> dict[str, int]:
        clauses, params = self._filters(filters)
        states = ("annotated", "unannotated", "confirmed_empty")
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*) AS total, "
                + ", ".join(f"COUNT(CASE WHEN state = '{state}' THEN 1 END) AS {state}" for state in states)
                + f" FROM (SELECT {_ANNOTATION_STATE_SQL} AS state FROM {SCHEMA}.material m WHERE {' AND '.join(clauses)}) annotated_rows",
                params,
            )
            row = cursor.fetchone()
        return {**dict(row), "unknown": row["total"] - sum(row[state] for state in states)}

    def count_filtered(self, filters: MaterialFilters | Mapping[str, Any] | None = None) -> int:
        clauses, params = self._filters(filters)
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(f"SELECT COUNT(*) AS total FROM {SCHEMA}.material m WHERE {' AND '.join(clauses)}", params)
            return int(cursor.fetchone()["total"])

    def read_catalog_page(self, filters, *, cursor=None, page=None, limit=100):
        from .material_repository import MaterialPage, _decode_cursor, _encode_cursor

        if page is not None and cursor:
            raise ValueError("page and cursor cannot be used together")
        clauses, params = self._filters(filters)
        with closing(self._connect()) as connection, connection.cursor() as reader:
            reader.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            reader.execute(f"SELECT COUNT(*) AS total FROM {SCHEMA}.material m WHERE {' AND '.join(clauses)}", params)
            total = int(reader.fetchone()["total"])
            pages = max(1, (total + limit - 1) // limit)
            if page is not None and not 1 <= page <= pages:
                raise ValueError(f"page {page} exceeds total_pages {pages}")
            if cursor:
                timestamp, image_id = _decode_cursor(cursor)
                clauses.append("(m.created_at, m.id) > (%s, %s)")
                params.extend([timestamp, image_id])
            reader.execute(
                f"SELECT m.* FROM {SCHEMA}.material m WHERE {' AND '.join(clauses)} "
                "ORDER BY m.created_at, m.id LIMIT %s OFFSET %s",
                [*params, limit + 1, ((page or 1) - 1) * limit],
            )
            rows = reader.fetchall()
        visible = rows[:limit]
        next_cursor = _encode_cursor(str(visible[-1]["created_at"]), str(visible[-1]["id"])) if len(rows) > limit else None
        return MaterialPage([material_from_postgres(row) for row in visible], next_cursor, total)

    @contextmanager
    def _clean_selection_snapshot(self, selection: MaterialSelectionSpec):
        clauses, params = self._filters(selection.filters)
        if selection.image_ids:
            clauses.append("m.id = ANY(%s)")
            params.append(list(selection.image_ids))
        if selection.excluded_image_ids:
            clauses.append("NOT (m.id = ANY(%s))")
            params.append(list(selection.excluded_image_ids))
        with closing(self._connect()) as connection, connection.cursor() as reader:
            reader.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            reader.execute(
                f"SELECT revision FROM {SCHEMA}.store_revision WHERE project_id=%s AND store='materials'",
                (self.project_id,),
            )
            revision = int((reader.fetchone() or {}).get("revision") or 0)
            existing_selected = 0
            if selection.image_ids:
                reader.execute(
                    f"SELECT COUNT(*) AS total FROM {SCHEMA}.material WHERE project_id=%s AND id = ANY(%s)",
                    (self.project_id, list(selection.image_ids)),
                )
                existing_selected = int(reader.fetchone()["total"])
            yield connection, revision, existing_selected, " AND ".join(clauses), params

    def clean_selection_summary(self, selection: MaterialSelectionSpec):
        with self._clean_selection_snapshot(selection) as (connection, revision, existing, where, params):
            with connection.cursor() as reader:
                reader.execute(
                    f"SELECT storage_source_id, storage_type, COUNT(*) AS total, "
                    "COUNT(CASE WHEN trim(object_key)='' OR length(trim(COALESCE(content_sha256,'')))<>64 "
                    "OR size_bytes<=0 OR size_bytes IS NULL THEN 1 END) AS incomplete "
                    f"FROM {SCHEMA}.material m WHERE {where} GROUP BY storage_source_id, storage_type",
                    params,
                )
                sources = reader.fetchall()
        return revision, existing, sum(row["total"] for row in sources), sum(row["incomplete"] for row in sources), sources

    @contextmanager
    def clean_selection_members(self, selection: MaterialSelectionSpec):
        with self._clean_selection_snapshot(selection) as (connection, revision, existing, where, params):
            with connection.cursor(name="clean_selection_members") as reader:
                reader.execute(f"SELECT m.id FROM {SCHEMA}.material m WHERE {where} ORDER BY m.id", params)
                yield revision, existing, ((str(row["id"]),) for row in reader)

    def list_page(self, filters: MaterialFilters | Mapping[str, Any] | None = None, *, offset: int = 0, limit: int = 60, **legacy: Any) -> list[dict[str, Any]]:
        clauses, params = self._filters(filters, **legacy)
        bounded = max(1, min(MAX_PAGE_SIZE, int(limit)))
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT * FROM {SCHEMA}.material m WHERE {' AND '.join(clauses)} ORDER BY m.created_at, m.id OFFSET %s LIMIT %s",
                [*params, max(0, int(offset)), bounded],
            )
            return [material_from_postgres(row) for row in cursor.fetchall()]

    def list_ids(self, **filters: Any) -> list[str]:
        clauses, params = self._filters(filters)
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(f"SELECT m.id FROM {SCHEMA}.material m WHERE {' AND '.join(clauses)} ORDER BY m.created_at, m.id", params)
            return [str(row["id"]) for row in cursor.fetchall()]

    def summary(self) -> dict[str, int]:
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT COUNT(*) AS total, COALESCE(SUM(CASE WHEN annotated<>0 THEN 1 ELSE 0 END),0) AS annotated, "
                f"COALESCE(SUM(box_count),0) AS boxes FROM {SCHEMA}.material WHERE project_id=%s",
                (self.project_id,),
            )
            row = cursor.fetchone()
        return {"total": int(row["total"] or 0), "annotated": int(row["annotated"] or 0),
                "boxes": int(row["boxes"] or 0), "revision": self.current_revision()}

    # -- writes -----------------------------------------------------------
    def _write_labels(self, cursor, material_id: str, row: Mapping[str, Any]) -> None:
        cursor.execute(f"DELETE FROM {SCHEMA}.material_label WHERE project_id=%s AND material_id=%s", (self.project_id, material_id))
        labels = row.get("labels")
        if isinstance(labels, Mapping):
            items = []
            for code, value in labels.items():
                if isinstance(value, Mapping):
                    count = int(value.get("count") or 0)
                elif isinstance(value, int) and not isinstance(value, bool):
                    count = value
                else:
                    count = 1
                items.append((str(code), count))
        elif isinstance(labels, (list, tuple)):
            items = [(str(code), 1) for code in labels]
        else:
            items = []
        for code, count in items:
            if code:
                cursor.execute(
                    f"INSERT INTO {SCHEMA}.material_label(project_id, material_id, label_code, box_count) VALUES (%s,%s,%s,%s) "
                    "ON CONFLICT (project_id, material_id, label_code) DO UPDATE SET box_count=EXCLUDED.box_count",
                    (self.project_id, material_id, code, count),
                )

    def upsert(self, record: Mapping[str, Any]) -> dict[str, Any]:
        return self.upsert_many([record])[0]

    @_lifecycle_fenced
    def upsert_many(self, records: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
        rows = [material_postgres_row(self.project_id, row) for row in records if isinstance(row, Mapping)]
        if not rows:
            return []
        persisted: list[dict[str, Any]] = []
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            for row in rows:
                # A partial record must merge with the stored payload exactly like
                # the SQLite owner: existing fields survive, incoming fields win.
                cursor.execute(
                    f"INSERT INTO {SCHEMA}.material(project_id,id,filename,storage_source_id,storage_type,object_key,"
                    "content_sha256,size_bytes,etag,processing_status,box_count,annotated,created_at,updated_at,payload) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb) "
                    "ON CONFLICT (project_id,id) DO UPDATE SET payload = "
                    + SCHEMA + ".material.payload || EXCLUDED.payload "
                    "RETURNING *",
                    (row["project_id"], row["id"], row["filename"], row["storage_source_id"], row["storage_type"],
                     row["object_key"], row["content_sha256"], row["size_bytes"], row["etag"], row["processing_status"],
                     row["box_count"], row["annotated"], row["created_at"], row["updated_at"],
                     json.dumps(row["payload"], ensure_ascii=False, default=str)),
                )
                merged = material_from_postgres(cursor.fetchone())
                merged["id"] = row["id"]
                merged_row = material_postgres_row(self.project_id, merged)
                cursor.execute(
                    f"UPDATE {SCHEMA}.material SET filename=%s, storage_source_id=%s, storage_type=%s, object_key=%s, "
                    "content_sha256=%s, size_bytes=%s, etag=%s, processing_status=%s, box_count=%s, annotated=%s, "
                    "created_at=%s, updated_at=%s WHERE project_id=%s AND id=%s",
                    (merged_row["filename"], merged_row["storage_source_id"], merged_row["storage_type"],
                     merged_row["object_key"], merged_row["content_sha256"], merged_row["size_bytes"],
                     merged_row["etag"], merged_row["processing_status"], merged_row["box_count"],
                     merged_row["annotated"], merged_row["created_at"], merged_row["updated_at"],
                     self.project_id, merged_row["id"]),
                )
                self._write_labels(cursor, merged_row["id"], merged)
                persisted.append(merged)
            self._bump_revision(cursor)
            connection.commit()
        return persisted

    def patch_many(self, image_ids, patch, *, batch_size=500):
        ids = tuple(dict.fromkeys(str(image_id) for image_id in image_ids))
        bounded = min(max(int(batch_size), 1), 500)
        for offset in range(0, len(ids), bounded):
            self.patch({image_id: patch for image_id in ids[offset:offset + bounded]})

    @_lifecycle_fenced
    def patch(self, patches: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
        if not patches:
            return []
        updated: list[dict[str, Any]] = []
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            for material_id, patch in patches.items():
                cursor.execute(f"SELECT * FROM {SCHEMA}.material WHERE project_id=%s AND id=%s FOR UPDATE",
                               (self.project_id, str(material_id)))
                current = cursor.fetchone()
                if current is None:
                    continue
                merged = {**material_from_postgres(current), **dict(patch)}
                merged["id"] = str(material_id)
                row = material_postgres_row(self.project_id, merged)
                cursor.execute(
                    f"UPDATE {SCHEMA}.material SET filename=%s, storage_source_id=%s, storage_type=%s, object_key=%s, "
                    "content_sha256=%s, size_bytes=%s, etag=%s, processing_status=%s, box_count=%s, annotated=%s, "
                    "updated_at=%s, payload=%s::jsonb WHERE project_id=%s AND id=%s",
                    (row["filename"], row["storage_source_id"], row["storage_type"], row["object_key"],
                     row["content_sha256"], row["size_bytes"], row["etag"], row["processing_status"],
                     row["box_count"], row["annotated"], row["updated_at"],
                     json.dumps(row["payload"], ensure_ascii=False, default=str),
                     self.project_id, row["id"]),
                )
                self._write_labels(cursor, row["id"], row["payload"])
                updated.append(row["payload"])
            self._bump_revision(cursor)
            connection.commit()
        return updated

    @_lifecycle_fenced
    def clear_orphan_dataset_delete_claims(self, dataset_id, valid_tokens) -> list[str]:
        """Remove only this project+dataset's unregistered delete claims.

        Caller retains the existing dataset lock, journal and active-token
        checks. Re-read the marked rows under the transaction and lock them
        before changing anything so newer claims survive.
        """
        dataset_id = str(dataset_id or "default")
        valid_tokens = set(valid_tokens)
        if not any(
            row[DATASET_DELETE_CLAIM_FIELD] not in valid_tokens
            for row in self.list_dataset_delete_claims(dataset_id)
        ):
            return []
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT * FROM {SCHEMA}.material WHERE project_id=%s AND payload ? %s::text "
                "ORDER BY created_at,id FOR UPDATE",
                (self.project_id, DATASET_DELETE_CLAIM_FIELD),
            )
            changed = []
            for stored in cursor.fetchall():
                row = material_from_postgres(stored)
                claim = row.get(DATASET_DELETE_CLAIM_FIELD)
                if (
                    not claim
                    or claim in valid_tokens
                    or str(row.get("dataset_id") or "default") != dataset_id
                ):
                    continue
                image_id = str(row["id"])
                cursor.execute(
                    f"UPDATE {SCHEMA}.material SET payload = payload - %s::text "
                    "WHERE project_id=%s AND id=%s",
                    (DATASET_DELETE_CLAIM_FIELD, self.project_id, image_id),
                )
                changed.append(image_id)
            if changed:
                self._bump_revision(cursor)
            connection.commit()
            return changed

    def label_reference_usage(self) -> dict[str, dict[str, int]]:
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT label_code AS label, COUNT(*) AS images FROM {SCHEMA}.material_label "
                "WHERE project_id=%s GROUP BY label_code",
                (self.project_id,),
            )
            positive = {str(row["label"]): int(row["images"] or 0) for row in cursor.fetchall()}
            cursor.execute(
                f"SELECT label_code AS label, COUNT(*) AS images FROM {SCHEMA}.material_annotation_scope "
                "WHERE project_id=%s AND label_code <> '*' GROUP BY label_code",
                (self.project_id,),
            )
            scoped = {str(row["label"]): int(row["images"] or 0) for row in cursor.fetchall()}
        return {
            code: {
                "positive_images": positive.get(code, 0),
                "scope_images": scoped.get(code, 0),
                "affected_images": positive.get(code, 0) + scoped.get(code, 0),
            }
            for code in sorted(set(positive) | set(scoped))
        }

    def annotation_index_counts(self) -> tuple[int, int]:
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT COUNT(*) AS total, COALESCE(SUM(CASE WHEN "
                f"COALESCE(payload->>'annotation_summary_at','')='' THEN 1 ELSE 0 END),0) AS pending "
                f"FROM {SCHEMA}.material WHERE project_id=%s",
                (self.project_id,),
            )
            row = cursor.fetchone()
        return int(row["pending"] or 0), int(row["total"] or 0)

    def _write_material_row(self, cursor, row: Mapping[str, Any]) -> None:
        normalized = normalize_material(dict(row))
        stored = material_postgres_row(self.project_id, normalized)
        cursor.execute(
            f"UPDATE {SCHEMA}.material SET filename=%s, storage_source_id=%s, storage_type=%s, "
            "object_key=%s, content_sha256=%s, size_bytes=%s, etag=%s, processing_status=%s, "
            "box_count=%s, annotated=%s, created_at=%s, updated_at=%s, payload=%s::jsonb "
            "WHERE project_id=%s AND id=%s",
            (stored["filename"], stored["storage_source_id"], stored["storage_type"],
             stored["object_key"], stored["content_sha256"], stored["size_bytes"],
             stored["etag"], stored["processing_status"], stored["box_count"],
             stored["annotated"], stored["created_at"], stored["updated_at"],
             json.dumps(normalized, ensure_ascii=False, default=str),
             self.project_id, stored["id"]),
        )
        label_counts = normalized.get("label_counts") if isinstance(normalized.get("label_counts"), Mapping) else {}
        labels = normalized.get("labels") or []
        cursor.execute(
            f"DELETE FROM {SCHEMA}.material_label WHERE project_id=%s AND material_id=%s",
            (self.project_id, stored["id"]),
        )
        for code in labels:
            code = str(code).strip()
            if code:
                cursor.execute(
                    f"INSERT INTO {SCHEMA}.material_label(project_id, material_id, label_code, box_count) "
                    "VALUES (%s,%s,%s,%s) ON CONFLICT (project_id, material_id, label_code) "
                    "DO UPDATE SET box_count=EXCLUDED.box_count",
                    (self.project_id, stored["id"], code, max(0, int(label_counts.get(code) or 0))),
                )
        scopes = sorted({
            str(code).strip() for code in (normalized.get("annotation_scope") or [])
            if str(code).strip()
        })
        cursor.execute(
            f"DELETE FROM {SCHEMA}.material_annotation_scope WHERE project_id=%s AND material_id=%s",
            (self.project_id, stored["id"]),
        )
        for code in scopes:
            cursor.execute(
                f"INSERT INTO {SCHEMA}.material_annotation_scope(project_id, material_id, label_code) "
                "VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                (self.project_id, stored["id"], code),
            )

    @_lifecycle_fenced
    def mutate_ids(self, image_ids: Iterable[str], fn):
        """Atomically mutate existing rows by primary key without a full scan."""
        ids = list(dict.fromkeys(str(value).strip() for value in image_ids if str(value).strip()))
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            stored: dict[str, dict[str, Any]] = {}
            for offset in range(0, len(ids), 500):
                chunk = ids[offset:offset + 500]
                cursor.execute(
                    f"SELECT * FROM {SCHEMA}.material WHERE project_id=%s AND id = ANY(%s) FOR UPDATE",
                    (self.project_id, chunk),
                )
                for row in cursor.fetchall():
                    stored[str(row["id"])] = material_from_postgres(row)
            before = {image_id: dict(value) for image_id, value in stored.items()}
            rows = [stored[image_id] for image_id in ids if image_id in stored]
            result = fn(rows)
            if len(rows) != len(before):
                raise ValueError("定点素材修改不能添加或删除记录")
            after: dict[str, dict[str, Any]] = {}
            for value in rows:
                normalized = normalize_material(dict(value))
                image_id = normalized["id"]
                if image_id not in before or image_id in after:
                    raise ValueError("定点素材修改不能更改素材身份或产生重复 ID")
                after[image_id] = normalized
            if set(after) != set(before):
                raise ValueError("定点素材修改不能添加或删除记录")
            changed = False
            for image_id, normalized in after.items():
                if normalized != before[image_id]:
                    self._write_material_row(cursor, normalized)
                    changed = True
            if changed:
                self._bump_revision(cursor)
            connection.commit()
        return result

    @_lifecycle_fenced
    def mutate_dataset(self, dataset_id: str | None, fn):
        """Atomically mutate rows whose latest dataset membership matches."""
        normalized_dataset = None if dataset_id is None else str(dataset_id)
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT * FROM {SCHEMA}.material WHERE project_id=%s ORDER BY created_at, id FOR UPDATE",
                (self.project_id,),
            )
            rows = [
                row for row in (material_from_postgres(value) for value in cursor.fetchall())
                if material_dataset_matches(row, normalized_dataset)
            ]
            before = {str(row["id"]): dict(row) for row in rows}
            result = fn(rows)
            after: dict[str, dict[str, Any]] = {}
            for value in rows:
                normalized = normalize_material(dict(value))
                image_id = normalized["id"]
                if image_id in after:
                    raise ValueError(f"素材 id 重复：{image_id}")
                after[image_id] = normalized
            if set(after) != set(before):
                raise ValueError("按数据集修改不能添加、删除或更改素材身份")
            changed = False
            for image_id, normalized in after.items():
                if normalized != before[image_id]:
                    self._write_material_row(cursor, normalized)
                    changed = True
            if changed:
                self._bump_revision(cursor)
            connection.commit()
        return result

    def iter_filtered_ids(self, filters=None, cursor: str | None = None, limit: int = 500, *, include_total: bool = True):
        from .material_repository import MaterialIdPage, _decode_cursor, _encode_cursor

        selected = MaterialFilters.from_mapping(filters)
        bounded = max(1, min(500, int(limit)))
        clauses, params = self._filters(selected)
        if cursor:
            created_at, image_id = _decode_cursor(cursor)
            clauses.append("(m.created_at > %s OR (m.created_at = %s AND m.id > %s))")
            params.extend([created_at, created_at, image_id])
        with closing(self._connect()) as connection, connection.cursor() as connection_cursor:
            connection_cursor.execute(
                f"SELECT m.id, m.created_at FROM {SCHEMA}.material m WHERE " + " AND ".join(clauses)
                + " ORDER BY m.created_at, m.id LIMIT %s",
                [*params, bounded + 1],
            )
            rows = connection_cursor.fetchall()
        visible = rows[:bounded]
        next_cursor = None
        if len(rows) > bounded and visible:
            next_cursor = _encode_cursor(str(visible[-1]["created_at"]), str(visible[-1]["id"]))
        return MaterialIdPage(
            items=[str(row["id"]) for row in visible], next_cursor=next_cursor,
            total=self.count_filtered(selected) if include_total else -1,
        )

    def processing_status_counts(self, storage_source_ids: Sequence[str] | None = None) -> dict[str, int]:
        """Revision-keyed material summary counters, filtered exactly like SQLite."""
        sources = tuple(sorted({str(item) for item in (storage_source_ids or ()) if str(item)}))
        source_filter = "storage_source_id = ANY(%s) AND " if sources else ""
        source_params: list[Any] = [list(sources)] if sources else []
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*) AS total, COALESCE(SUM(annotated),0) AS annotated, "
                "COALESCE(SUM(box_count),0) AS boxes, "
                "COALESCE(SUM(CASE WHEN " + source_filter
                + "processing_status IN ('unprocessed','pending_decision','cleaning') THEN 1 ELSE 0 END),0) AS unprocessed, "
                "COALESCE(SUM(CASE WHEN " + source_filter
                + "processing_status='processed' THEN 1 ELSE 0 END),0) AS processed "
                f"FROM {SCHEMA}.material WHERE project_id=%s",
                (*source_params, *source_params, self.project_id),
            )
            row = cursor.fetchone()
            cursor.execute(
                f"SELECT revision FROM {SCHEMA}.store_revision WHERE project_id=%s AND store=%s",
                (self.project_id, "materials"),
            )
            revision_row = cursor.fetchone()
            revision = int(revision_row["revision"] or 0) if revision_row else 0
        return {
            "total": int(row["total"] or 0), "annotated": int(row["annotated"] or 0),
            "boxes": int(row["boxes"] or 0), "unprocessed": int(row["unprocessed"] or 0),
            "processed": int(row["processed"] or 0), "revision": int(revision),
        }

    def label_usage(self) -> dict[str, dict[str, int]]:
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT label_code AS label, COUNT(*) AS images, SUM(box_count) AS boxes "
                f"FROM {SCHEMA}.material_label WHERE project_id=%s AND box_count > 0 "
                "GROUP BY label_code ORDER BY label_code",
                (self.project_id,),
            )
            return {
                str(row["label"]): {"images": int(row["images"] or 0), "boxes": int(row["boxes"] or 0)}
                for row in cursor.fetchall()
            }

    def assert_formal_annotation_admission(
        self, expected_content_sha256_by_id: Mapping[str, str | None],
    ) -> dict[str, dict[str, Any]]:
        """Return Material rows only when a formal GT commit is safe (SQLite contract)."""
        expected = {
            str(image_id): (str(value or "").strip().lower() or None)
            for image_id, value in expected_content_sha256_by_id.items() if str(image_id)
        }
        if len(expected) > 500:
            raise ValueError("formal annotation admission is limited to 500 image ids")
        if not expected:
            return {}
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT * FROM {SCHEMA}.material WHERE project_id=%s AND id = ANY(%s) FOR SHARE",
                (self.project_id, list(expected)),
            )
            by_id = {str(row["id"]): material_from_postgres(row) for row in cursor.fetchall()}
        for image_id, expected_hash in expected.items():
            row = by_id.get(image_id)
            if row is None:
                raise AnnotationMaterialLifecycleError(f"material {image_id} does not exist")
            if row.get(DATASET_DELETE_CLAIM_FIELD) or row.get(MATERIAL_BATCH_DELETE_CLAIM_FIELD):
                raise AnnotationMaterialLifecycleError(f"material {image_id} is being deleted")
            if row.get("source_available") is False:
                raise AnnotationMaterialLifecycleError(f"material {image_id} source is unavailable")
            current_hash = str(row.get("content_sha256") or "").strip().lower()
            if expected_hash is not None and expected_hash != current_hash:
                raise AnnotationMaterialLifecycleError(f"material {image_id} content changed")
        return by_id

    def assert_task_input_admission(
        self,
        image_ids: Iterable[str],
        *,
        expected_inputs: Sequence[Mapping[str, Any]] | None = None,
    ) -> None:
        """Revalidate frozen task inputs against canonical PostgreSQL Material truth."""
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
        if not ids:
            return
        with material_annotation_lifecycle_fence(self.project_path):
            for offset in range(0, len(ids), 500):
                chunk = ids[offset:offset + 500]
                by_id = {str(row.get("id") or ""): row for row in self.get_many(chunk)}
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
                        str(expected.get("sha256") or expected.get("content_sha256") or "").strip().lower(),
                    )
                    if current_identity != expected_identity:
                        raise MaterialTaskInputConflictError(
                            "MATERIAL_INPUT_IDENTITY_CHANGED",
                            f"material {image_id} changed after its task input was frozen",
                        )

    @_lifecycle_fenced
    def patch_annotation_projections(self, projections: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
        """Apply derived GT projections without allowing version regression."""
        incoming = {str(key): dict(value) for key, value in (projections or {}).items() if str(key)}
        if len(incoming) > 500:
            raise ValueError("annotation projection batch is limited to 500 image ids")
        if not incoming:
            return []
        changed: list[dict[str, Any]] = []
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            for image_id, projection in incoming.items():
                incoming_version = int(projection.get("annotation_version") or 0)
                incoming_digest = str(projection.get("annotation_hash") or "").strip()
                if incoming_version <= 0 or not incoming_digest:
                    raise ValueError("annotation projection requires a positive version and digest")
                cursor.execute(
                    f"SELECT * FROM {SCHEMA}.material WHERE project_id=%s AND id=%s FOR UPDATE",
                    (self.project_id, image_id),
                )
                existing = cursor.fetchone()
                if existing is None:
                    continue
                current = material_from_postgres(existing)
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
                    drifted = any(
                        field in projection and current.get(field) != projection[field]
                        for field in ("annotation_preview", "labels", "label_counts", "annotation_scope")
                    )
                    if not drifted:
                        continue
                current.update(projection)
                row = material_postgres_row(self.project_id, current)
                cursor.execute(
                    f"UPDATE {SCHEMA}.material SET annotated=%s, box_count=%s, updated_at=%s, payload=%s::jsonb "
                    "WHERE project_id=%s AND id=%s",
                    (row["annotated"], row["box_count"], row["updated_at"],
                     json.dumps(row["payload"], ensure_ascii=False, default=str),
                     self.project_id, row["id"]),
                )
                self._write_labels(cursor, row["id"], current)
                changed.append(current)
            if changed:
                self._bump_revision(cursor)
            connection.commit()
        return changed

    @_lifecycle_fenced
    def remove(self, image_ids: Iterable[str]) -> list[dict[str, Any]]:
        """Delete materials and return their removed payloads (SQLite contract)."""
        ids = list(dict.fromkeys(str(value) for value in image_ids if str(value or "").strip()))
        if not ids:
            return []
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT * FROM {SCHEMA}.material WHERE project_id=%s AND id = ANY(%s) FOR UPDATE",
                (self.project_id, ids),
            )
            by_id = {str(row["id"]): material_from_postgres(row) for row in cursor.fetchall()}
            if not by_id:
                return []
            cursor.execute(
                f"DELETE FROM {SCHEMA}.material WHERE project_id=%s AND id = ANY(%s)",
                (self.project_id, list(by_id)),
            )
            self._bump_revision(cursor)
            connection.commit()
        return [by_id[value] for value in ids if value in by_id]


def _bump_store_revision(cursor, project_id: str, store: str = "materials") -> None:
    cursor.execute(
        f"INSERT INTO {SCHEMA}.store_revision(project_id, store, revision, recorded_at) "
        "VALUES (%s,%s,1,now()) ON CONFLICT (project_id, store) DO UPDATE "
        "SET revision=COALESCE(" + SCHEMA + ".store_revision.revision,0)+1, recorded_at=now()",
        (project_id, store),
    )


def apply_annotation_projections(
    cursor, project_id: str, projections: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Apply derived GT projections inside the caller's transaction."""
    incoming = {str(key): dict(value) for key, value in (projections or {}).items() if str(key)}
    if len(incoming) > 500:
        raise ValueError("annotation projection batch is limited to 500 image ids")
    if not incoming:
        return []
    changed: list[dict[str, Any]] = []
    for image_id, projection in incoming.items():
        incoming_version = int(projection.get("annotation_version") or 0)
        incoming_digest = str(projection.get("annotation_hash") or "").strip()
        if incoming_version <= 0 or not incoming_digest:
            raise ValueError("annotation projection requires a positive version and digest")
        cursor.execute(
            f"SELECT * FROM {SCHEMA}.material WHERE project_id=%s AND id=%s FOR UPDATE",
            (project_id, image_id),
        )
        existing = cursor.fetchone()
        if existing is None:
            continue
        current = material_from_postgres(existing)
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
            drifted = any(
                field in projection and current.get(field) != projection[field]
                for field in ("annotation_preview", "labels", "label_counts", "annotation_scope")
            )
            if not drifted:
                continue
        current.update(projection)
        row = material_postgres_row(project_id, current)
        cursor.execute(
            f"UPDATE {SCHEMA}.material SET annotated=%s, box_count=%s, updated_at=%s, payload=%s::jsonb "
            "WHERE project_id=%s AND id=%s",
            (row["annotated"], row["box_count"], row["updated_at"],
             json.dumps(row["payload"], ensure_ascii=False, default=str),
             project_id, row["id"]),
        )
        _write_label_rows(cursor, project_id, row["id"], current)
        changed.append(current)
    return changed


def _write_label_rows(cursor, project_id: str, material_id: str, row: Mapping[str, Any]) -> None:
    cursor.execute(
        f"DELETE FROM {SCHEMA}.material_label WHERE project_id=%s AND material_id=%s",
        (project_id, material_id),
    )
    labels = row.get("labels")
    items: list[tuple[str, int]] = []
    if isinstance(labels, Mapping):
        for code, value in labels.items():
            if isinstance(value, Mapping):
                count = int(value.get("count") or 0)
            elif isinstance(value, int) and not isinstance(value, bool):
                count = value
            else:
                count = 1
            items.append((str(code), count))
    elif isinstance(labels, (list, tuple)):
        items = [(str(code), 1) for code in labels]
    for code, count in items:
        if code:
            cursor.execute(
                f"INSERT INTO {SCHEMA}.material_label(project_id, material_id, label_code, box_count) "
                "VALUES (%s,%s,%s,%s) ON CONFLICT (project_id, material_id, label_code) "
                "DO UPDATE SET box_count=EXCLUDED.box_count",
                (project_id, material_id, code, count),
            )
