"""PostgreSQL owner for formal GT (U3-B, first vertical slice).

Mirrors the SQLite AnnotationRepository contracts that the material/GT flows
rely on: version CAS, content digest, label reference index and the SQLite
deletion/return semantics. Candidate commit receipts, negative-review evidence
and material admission projections are explicitly NOT implemented yet and fail
closed instead of being silently skipped.
"""
from __future__ import annotations

import hashlib
import json
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .annotations import annotation_summary
from .material_repository import (
    DATASET_DELETE_CLAIM_FIELD,
    MATERIAL_BATCH_DELETE_CLAIM_FIELD,
    AnnotationMaterialLifecycleError,
)
from .annotation_repository import (
    _SHA256,
    STATES,
    AnnotationConflictError,
    _active_project_labels,
    _normalize_scope,
)

SCHEMA = "w3_material_gt"
SOURCE_KIND = "postgresql"


class AnnotationPostgresUnsupported(NotImplementedError):
    """A formal contract that the PostgreSQL owner does not implement yet."""


class PostgresAnnotationRepository:
    def __init__(self, project_path: str | Path, dsn: str, *, project_id: str = "", admission: Mapping[str, Any] | None = None) -> None:
        self.project_path = Path(project_path)
        self.project_id = str(project_id or self.project_path.name)
        self.dsn = str(dsn)
        self.admission = dict(admission or {})

    def _connect(self):
        import psycopg
        from psycopg.rows import dict_row
        return psycopg.connect(self.dsn, row_factory=dict_row)

    # -- helpers ----------------------------------------------------------
    def _id(self, value: Any) -> str:
        text = str(value or "").strip()
        if not text:
            raise ValueError("image_id is required")
        return text

    def _payload(self, boxes: Sequence[Mapping[str, Any]], annotation_state: str | None, annotation_scope: Any) -> dict[str, Any]:
        boxes = [dict(box) for box in (boxes or [])]
        state = annotation_state or ("annotated" if boxes else "confirmed_empty")
        if state not in STATES or bool(boxes) != (state == "annotated"):
            raise ValueError("annotation state does not agree with boxes")
        scope_was_provided = annotation_scope is not None
        scope = _normalize_scope(annotation_scope)
        if state == "annotated" and not scope and not scope_was_provided:
            scope = _normalize_scope(box.get("label") or box.get("code") for box in boxes)
        if state == "confirmed_empty" and not scope and not scope_was_provided:
            scope = _active_project_labels(self.project_path) or ["*"]
        if state == "unannotated":
            scope = []
        boxes_payload = json.dumps(boxes, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        digest = hashlib.sha256(json.dumps(
            {"annotation_state": state, "annotation_scope": scope, "boxes": json.loads(boxes_payload)},
            ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")).hexdigest()
        return {"boxes": boxes, "annotation_state": state, "annotation_scope": scope,
                "boxes_payload": boxes_payload, "content_digest": digest}

    def record_digest(self, record: Mapping[str, Any]) -> str:
        """Canonical GT digest for the selection fingerprint.

        Uses this provider's own canonical payload routine, which computes the
        same digest as the SQLite owner for the same business GT (state, scope
        and boxes). Read paths therefore expose one digest identity per provider
        instead of assuming a stored column is always present.
        """
        return self._payload(
            record.get("boxes") or [],
            record.get("annotation_state"),
            record.get("annotation_scope"),
        )["content_digest"]

    @staticmethod
    def _decode(row: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "image_id": str(row["image_id"]),
            "annotation_state": str(row["annotation_state"]),
            "version": int(row["version"]),
            "content_digest": str(row["content_digest"]),
            "boxes": row["boxes"] if isinstance(row["boxes"], list) else json.loads(row["boxes"]),
            "annotation_scope": _normalize_scope(row["scope"] if isinstance(row["scope"], list) else json.loads(row["scope"])),
            "created_at": str(row["created_at"] or ""),
            "updated_at": str(row["updated_at"] or ""),
        }

    def _empty(self, image_id: str) -> dict[str, Any]:
        return {"image_id": image_id, "annotation_state": "unannotated", "version": 0,
                "content_digest": "", "boxes": [], "annotation_scope": [],
                "created_at": "", "updated_at": ""}

    def _revision(self, cursor) -> int:
        cursor.execute(
            f"SELECT revision FROM {SCHEMA}.store_revision WHERE project_id=%s AND store=%s",
            (self.project_id, "annotations"),
        )
        row = cursor.fetchone()
        return int(row["revision"] or 0) if row else 0

    def _ensure_review_table(self, cursor) -> None:
        cursor.execute(
            f"CREATE TABLE IF NOT EXISTS {SCHEMA}.annotation_negative_review ("
            "project_id TEXT NOT NULL, image_id TEXT NOT NULL, source_version INTEGER NOT NULL, "
            "actor_id TEXT NOT NULL, reviewed_scope JSONB NOT NULL, source_content_sha256 TEXT NOT NULL, "
            "annotation_version INTEGER NOT NULL, annotation_digest TEXT NOT NULL, reviewed_at TEXT NOT NULL, "
            "PRIMARY KEY (project_id, image_id, source_version, actor_id, reviewed_scope))"
        )

    def _ensure_candidate_table(self, cursor) -> None:
        cursor.execute(
            f"CREATE TABLE IF NOT EXISTS {SCHEMA}.annotation_candidate_commit ("
            "project_id TEXT NOT NULL, task_id TEXT NOT NULL, operation_id TEXT NOT NULL, "
            "image_id TEXT NOT NULL, receipt JSONB NOT NULL, created_at TEXT NOT NULL, "
            "PRIMARY KEY (project_id, task_id, image_id))"
        )

    def _record_candidate_commit(self, cursor, row: Mapping[str, Any], image_id: str,
                                 annotation: Mapping[str, Any], expected_version: int, now: str) -> None:
        intent = row.get("candidate_commit")
        if not intent:
            return
        if expected_version is None or annotation is None:
            raise ValueError("candidate commit requires versioned formal GT evidence")
        task_id = str(intent.get("task_id") or "").strip()
        operation_id = str(intent.get("operation_id") or "").strip()
        if not task_id or not operation_id:
            raise ValueError(f"candidate commit identity is incomplete for {image_id}")
        evidence = {**dict(intent), "expected_version": int(expected_version),
                    "version": int(annotation["version"]),
                    "content_digest": annotation["content_digest"]}
        self._ensure_candidate_table(cursor)
        cursor.execute(
            f"INSERT INTO {SCHEMA}.annotation_candidate_commit(project_id,task_id,operation_id,image_id,receipt,created_at) "
            "VALUES (%s,%s,%s,%s,%s::jsonb,%s)",
            (self.project_id, task_id, operation_id, image_id,
             json.dumps(evidence, ensure_ascii=False, sort_keys=True), now),
        )

    def _validate_protected_candidate_write(self, row: Mapping[str, Any], image_id: str) -> None:
        intent = row.get("candidate_commit")
        summary = intent.get("summary") if isinstance(intent, Mapping) else None
        version = row.get("expected_version")
        values = (
            row.get("expected_content_digest"), intent.get("operation_id") if isinstance(intent, Mapping) else None,
            intent.get("candidate_digest") if isinstance(intent, Mapping) else None,
            intent.get("source_sha256") if isinstance(intent, Mapping) else None,
        )
        if (
            row.get("force_version_advance") is not True
            or row.get("candidate_proof_only") is not False
            or type(version) is not int or version < 0
            or not isinstance(intent, Mapping) or not isinstance(summary, Mapping)
            or intent.get("project_id") != self.project_id
            or not str(intent.get("task_id") or "").strip()
            or intent.get("image_id") != image_id
            or summary.get("image_id") != image_id
            or summary.get("gt_write_performed") is not True
            or intent.get("source_sha256") != row.get("source_content_sha256")
            or not all(isinstance(value, str) and _SHA256.fullmatch(value) for value in values)
        ):
            raise ValueError(f"invalid protected formal GT write for {image_id}")

    def _bump(self, cursor) -> None:
        cursor.execute(
            f"INSERT INTO {SCHEMA}.store_revision(project_id, store, revision, recorded_at) "
            "VALUES (%s,%s,1,now()) ON CONFLICT (project_id, store) DO UPDATE "
            "SET revision=COALESCE(" + SCHEMA + ".store_revision.revision,0)+1, recorded_at=now()",
            (self.project_id, "annotations"),
        )

    def _write_refs(self, cursor, image_id: str, payload: Mapping[str, Any]) -> None:
        counts: dict[str, int] = {}
        for box in payload["boxes"]:
            code = str(box.get("label") or box.get("code") or "").strip()
            if code:
                counts[code] = counts.get(code, 0) + 1
        scoped = {code for code in payload["annotation_scope"] if code and code != "*"}
        cursor.execute(
            f"DELETE FROM {SCHEMA}.annotation_label_reference WHERE project_id=%s AND image_id=%s",
            (self.project_id, image_id),
        )
        for code in sorted(set(counts) | scoped):
            cursor.execute(
                f"INSERT INTO {SCHEMA}.annotation_label_reference(project_id,image_id,label_code,"
                "box_count,scope_ref,annotation_state,source_kind) VALUES (%s,%s,%s,%s,%s,%s,%s) "
                "ON CONFLICT (project_id,image_id,label_code) DO UPDATE SET "
                "box_count=EXCLUDED.box_count, scope_ref=EXCLUDED.scope_ref, "
                "annotation_state=EXCLUDED.annotation_state, source_kind=EXCLUDED.source_kind",
                (self.project_id, image_id, code, counts.get(code, 0), 1 if code in scoped else 0,
                 payload["annotation_state"], SOURCE_KIND),
            )

    # -- reads ------------------------------------------------------------
    def current_revision(self) -> int:
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            return self._revision(cursor)

    def summary(self) -> dict[str, int]:
        """Count persisted formal annotation states for this project."""
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT annotation_state, COUNT(*) AS total "
                f"FROM {SCHEMA}.annotation WHERE project_id = %s "
                "GROUP BY annotation_state",
                (self.project_id,),
            )
            rows = cursor.fetchall()
        counts = {state: 0 for state in STATES}
        counts.update({row["annotation_state"]: int(row["total"]) for row in rows})
        return {**counts, "total": sum(counts.values())}

    def get(self, image_id: str) -> dict[str, Any]:
        rows = self.get_many([image_id])
        return rows[image_id]

    def get_many(self, image_ids: Iterable[str]) -> dict[str, dict[str, Any]]:
        ids = list(dict.fromkeys(self._id(value) for value in image_ids))
        if len(ids) > 500:
            raise ValueError("annotation batch lookup is limited to 500 image ids")
        if not ids:
            return {}
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT * FROM {SCHEMA}.annotation WHERE project_id=%s AND image_id = ANY(%s)",
                (self.project_id, ids),
            )
            found = {str(row["image_id"]): self._decode(row) for row in cursor.fetchall()}
        return {image_id: found.get(image_id) or self._empty(image_id) for image_id in ids}

    # -- writes -----------------------------------------------------------
    def upsert(self, image_id, boxes, annotation_state=None, annotation_scope=None, **kwargs):
        row = {"image_id": image_id, "boxes": boxes, "annotation_state": annotation_state,
               "annotation_scope": annotation_scope, **kwargs}
        persisted = self.upsert_many([row], return_rows=True)
        if not persisted:
            raise RuntimeError("annotation upsert did not persist a row")
        return persisted[0]

    def record_transfer_evidence(self, rows, *, operation_id: str = "", actor: str = "") -> int:
        """Append the prior formal GT before a public-pool transfer clears it."""
        entries = []
        for row in rows or ():
            image_id = self._id((row or {}).get("image_id"))
            annotation = dict((row or {}).get("annotation") or {})
            entries.append((self.project_id, image_id, int(annotation.get("version") or 0),
                            str(annotation.get("content_digest") or ""),
                            json.dumps(annotation, ensure_ascii=False, sort_keys=True, default=str),
                            str(operation_id or ""), str(actor or ""),
                            datetime.now(timezone.utc).isoformat()))
        if not entries:
            return 0
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"CREATE TABLE IF NOT EXISTS {SCHEMA}.annotation_transfer_evidence ("
                "project_id TEXT NOT NULL, image_id TEXT NOT NULL, prior_version INTEGER NOT NULL, "
                "prior_digest TEXT NOT NULL, prior_annotation JSONB NOT NULL, "
                "operation_id TEXT NOT NULL DEFAULT '', actor TEXT NOT NULL DEFAULT '', "
                "recorded_at TEXT NOT NULL, "
                "PRIMARY KEY(project_id, image_id, prior_version, prior_digest))"
            )
            for entry in entries:
                cursor.execute(
                    f"INSERT INTO {SCHEMA}.annotation_transfer_evidence VALUES (%s,%s,%s,%s,%s::jsonb,%s,%s,%s) "
                    "ON CONFLICT DO NOTHING",
                    entry,
                )
            connection.commit()
        return len(entries)

    def upsert_many(self, rows, *, project_material: bool = True, return_rows: bool = False):
        prepared_rows = []
        expectations: dict[str, str | None] = {}
        for row in rows or []:
            row = dict(row)
            image_id = self._id(row.get("image_id"))
            payload = self._payload(row.get("boxes") or [], row.get("annotation_state"), row.get("annotation_scope"))
            prepared_rows.append((row, image_id, payload))
            if project_material and payload["annotation_state"] in {"annotated", "confirmed_empty"}:
                expectations[image_id] = str(row.get("source_content_sha256") or "").strip().lower() or None
        if not prepared_rows:
            return []
        written: list[dict[str, Any]] = []
        persisted_rows: list[dict[str, Any]] = []
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            if expectations:
                self._admit_materials(cursor, expectations)
            for row, image_id, prepared in prepared_rows:
                force = bool(row.get("force_version_advance"))
                cursor.execute(
                    f"SELECT * FROM {SCHEMA}.annotation WHERE project_id=%s AND image_id=%s FOR UPDATE",
                    (self.project_id, image_id),
                )
                current = cursor.fetchone()
                actual_version = int(current["version"]) if current else 0
                expected_version = row.get("expected_version")
                if expected_version is not None:
                    expected_version = int(expected_version)
                    if expected_version < 0:
                        raise ValueError("expected annotation version must be >= 0")
                    if actual_version != expected_version:
                        raise AnnotationConflictError(image_id, expected_version, actual_version)
                expected_digest = row.get("expected_content_digest")
                if expected_digest is not None:
                    actual_digest = str(current["content_digest"]) if current else ""
                    if expected_version is None or actual_digest != str(expected_digest):
                        raise ValueError(f"formal GT content changed: {image_id}")
                if force:
                    self._validate_protected_candidate_write(row, image_id)
                if row.get("candidate_commit") and row.get("candidate_proof_only"):
                    if current is None:
                        raise ValueError("candidate commit requires versioned formal GT evidence")
                    self._record_candidate_commit(cursor, row, image_id, self._decode(current),
                                                  expected_version, datetime.now(timezone.utc).isoformat())
                    continue
                if current is not None and str(current["content_digest"]) == prepared["content_digest"] and not force:
                    persisted = self._decode(current)
                    persisted_rows.append(persisted)
                    written.append(persisted if return_rows else persisted)
                    continue
                now = datetime.now(timezone.utc).isoformat()
                cursor.execute(
                    f"INSERT INTO {SCHEMA}.annotation(project_id,image_id,annotation_state,version,"
                    "content_digest,boxes,scope,created_at,updated_at) "
                    "VALUES (%s,%s,%s,1,%s,%s::jsonb,%s::jsonb,%s,%s) "
                    "ON CONFLICT (project_id,image_id) DO UPDATE SET "
                    "annotation_state=EXCLUDED.annotation_state, version=" + SCHEMA + ".annotation.version+1, "
                    "content_digest=EXCLUDED.content_digest, boxes=EXCLUDED.boxes, scope=EXCLUDED.scope, "
                    "updated_at=EXCLUDED.updated_at",
                    (self.project_id, image_id, prepared["annotation_state"], prepared["content_digest"],
                     prepared["boxes_payload"], json.dumps(prepared["annotation_scope"], ensure_ascii=False),
                     now, now),
                )
                cursor.execute(
                    f"SELECT * FROM {SCHEMA}.annotation WHERE project_id=%s AND image_id=%s",
                    (self.project_id, image_id),
                )
                persisted = self._decode(cursor.fetchone())
                self._write_refs(cursor, image_id, prepared)
                self._record_candidate_commit(cursor, row, image_id, persisted, expected_version, now)
                evidence = row.get("review_evidence")
                if evidence:
                    actor = str(evidence.get("actor_id") or "").strip()
                    labels = _normalize_scope(evidence.get("reviewed_label_codes"))
                    if not actor or not labels or "*" in labels or expected_version is None:
                        raise ValueError(
                            "review evidence requires actor, concrete labels and expected version"
                        )
                    self._ensure_review_table(cursor)
                    cursor.execute(
                        f"INSERT INTO {SCHEMA}.annotation_negative_review(project_id,image_id,source_version,"
                        "actor_id,reviewed_scope,source_content_sha256,annotation_version,annotation_digest,reviewed_at) "
                        "VALUES (%s,%s,%s,%s,%s::jsonb,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                        (self.project_id, image_id, expected_version, actor,
                         json.dumps(labels, ensure_ascii=False),
                         str(evidence.get("source_content_sha256") or ""),
                         persisted["version"], persisted["content_digest"], now),
                    )
                self._bump(cursor)
                persisted_rows.append(persisted)
                written.append(persisted)
            if project_material and persisted_rows:
                from .material_postgres_repository import (
                    _bump_store_revision, apply_annotation_projections,
                )

                changed = apply_annotation_projections(
                    cursor, self.project_id, self._annotation_projections(persisted_rows),
                )
                if changed:
                    _bump_store_revision(cursor, self.project_id, "materials")
            connection.commit()
        return persisted_rows if return_rows else written

    def _admit_materials(self, cursor, expected: Mapping[str, str | None]) -> None:
        if len(expected) > 500:
            raise ValueError("formal annotation admission is limited to 500 image ids")
        cursor.execute(
            f"SELECT id, content_sha256, payload FROM {SCHEMA}.material "
            "WHERE project_id=%s AND id = ANY(%s) FOR UPDATE",
            (self.project_id, list(expected)),
        )
        by_id = {str(row["id"]): row for row in cursor.fetchall()}
        for image_id, expected_hash in expected.items():
            row = by_id.get(image_id)
            if row is None:
                raise AnnotationMaterialLifecycleError(f"material {image_id} does not exist")
            payload = dict(row["payload"] or {})
            if payload.get(DATASET_DELETE_CLAIM_FIELD) or payload.get(MATERIAL_BATCH_DELETE_CLAIM_FIELD):
                raise AnnotationMaterialLifecycleError(f"material {image_id} is being deleted")
            if payload.get("source_available") is False:
                raise AnnotationMaterialLifecycleError(f"material {image_id} source is unavailable")
            current_hash = str(row["content_sha256"] or "").strip().lower()
            if expected_hash and expected_hash != current_hash:
                raise AnnotationMaterialLifecycleError(f"material {image_id} content changed")

    @staticmethod
    def _annotation_projections(persisted_rows: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
        projections = {}
        for persisted in persisted_rows:
            counts: dict[str, int] = {}
            for box in persisted["boxes"]:
                code = str(box.get("label") or box.get("code") or "").strip()
                if code:
                    counts[code] = counts.get(code, 0) + 1
            projections[persisted["image_id"]] = {
                "annotation_version": int(persisted["version"]),
                "annotation_state": persisted["annotation_state"],
                "annotation_scope": persisted["annotation_scope"],
                "annotation_hash": persisted["content_digest"],
                "annotated": persisted["annotation_state"] in {"annotated", "confirmed_empty"},
                "box_count": len(persisted["boxes"]),
                "labels": sorted(counts),
                "label_counts": counts,
                "annotation_preview": annotation_summary(
                    persisted["boxes"], persisted["annotation_state"],
                )["annotation_preview"],
            }
        return projections

    def _candidate_table_exists(self, cursor) -> bool:
        cursor.execute("SELECT to_regclass(%s)", (f"{SCHEMA}.annotation_candidate_commit",))
        row = cursor.fetchone()
        return bool(row and (row.get("to_regclass") if isinstance(row, Mapping) else row[0]))

    def candidate_committed_ids(self, task_id: str, image_ids: Iterable[str]) -> set[str]:
        ids = list(dict.fromkeys(str(value) for value in image_ids if str(value or "").strip()))
        if not ids or len(ids) > 200:
            raise ValueError("candidate receipt lookup requires 1-200 image IDs")
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            if not self._candidate_table_exists(cursor):
                return set()
            cursor.execute(
                f"SELECT image_id FROM {SCHEMA}.annotation_candidate_commit "
                "WHERE project_id=%s AND task_id=%s AND image_id = ANY(%s)",
                (self.project_id, str(task_id), ids),
            )
            return {str(row["image_id"]) for row in cursor.fetchall()}

    def candidate_commit_receipts(self, task_id: str, operation_id: str, image_ids: Iterable[str]) -> dict[str, dict[str, Any]]:
        ids = list(dict.fromkeys(str(value) for value in image_ids if str(value or "").strip()))
        if not ids or len(ids) > 200:
            raise ValueError("candidate receipt lookup requires 1-200 image IDs")
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            if not self._candidate_table_exists(cursor):
                return {}
            cursor.execute(
                f"SELECT image_id, receipt FROM {SCHEMA}.annotation_candidate_commit "
                "WHERE project_id=%s AND task_id=%s AND operation_id=%s AND image_id = ANY(%s)",
                (self.project_id, str(task_id), str(operation_id), ids),
            )
            return {
                str(row["image_id"]): (dict(row["receipt"]) if isinstance(row["receipt"], Mapping) else json.loads(row["receipt"]))
                for row in cursor.fetchall()
            }

    def repair_candidate_commit_projections(self, receipts) -> None:
        """Repair a lost material projection from a verified candidate receipt."""
        from .annotation_repository import AnnotationRepository
        from .material_postgres_repository import PostgresMaterialRepository

        writes = {
            row["image_id"]: row for row in receipts
            if (row.get("summary") or {}).get("gt_write_performed")
        }
        if not writes:
            return
        materials = PostgresMaterialRepository(
            self.project_path, self.dsn, project_id=self.project_id, admission=self.admission,
        )
        annotations = self.get_many(list(writes))
        patches = {}
        for material in materials.get_many(list(writes)):
            image_id = str(material["id"])
            receipt = writes[image_id]
            annotation = annotations.get(image_id) or {}
            if (
                annotation.get("version") != receipt["version"]
                or annotation.get("content_digest") != receipt["content_digest"]
                or material.get("content_sha256") != receipt["source_sha256"]
                or material.get("source_available") is False
                or material.get("_dataset_delete_claim")
                or material.get("_material_batch_delete_claim")
                or (
                    material.get("annotation_version") == receipt["version"]
                    and material.get("annotation_hash") == receipt["content_digest"]
                )
            ):
                continue
            patches[image_id] = AnnotationRepository._material_projection(
                annotation, material,
                (receipt.get("summary") or {}).get("annotation_origin"),
                annotation["updated_at"],
            )
        if patches:
            materials.patch_annotation_projections(patches)

    def _evidence_generation(self, cursor) -> int:
        cursor.execute(
            f"SELECT revision FROM {SCHEMA}.store_revision WHERE project_id=%s AND store='evidence'",
            (self.project_id,),
        )
        row = cursor.fetchone()
        return int(row["revision"] or 0) if row else 0

    def evidence_generation(self) -> int:
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            return self._evidence_generation(cursor)

    def task_negative_confirmation_generation(self) -> int:
        return self.evidence_generation()

    def confirm_task_negatives(self, context_key, evidences, actor) -> list[str]:
        """Record additive task-negative confirmations against current formal GT."""
        receipts = [dict(evidence) for evidence in evidences]
        if not receipts:
            return []
        ids = [self._id(evidence["image_id"]) for evidence in receipts]
        now = datetime.now(timezone.utc).isoformat()
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT * FROM {SCHEMA}.annotation WHERE project_id=%s AND image_id = ANY(%s) FOR UPDATE",
                (self.project_id, ids),
            )
            by_id = {str(row["image_id"]): self._decode(row) for row in cursor.fetchall()}
            for evidence in receipts:
                image_id = self._id(evidence["image_id"])
                current = by_id.get(image_id) or self._empty(image_id)
                if (
                    int(current.get("version") or 0) != int(evidence["annotation_version"])
                    or str(current.get("content_digest") or "") != str(evidence["annotation_hash"])
                ):
                    raise ValueError("标注已变化，请重新检查并确认")
                value = dict(evidence, actor=actor, confirmed_at=now)
                cursor.execute(
                    f"INSERT INTO {SCHEMA}.task_negative_confirmation"
                    "(project_id, receipt_id, context_key, image_id, evidence) "
                    "VALUES (%s,%s,%s,%s,%s::jsonb) ON CONFLICT (project_id, receipt_id) DO NOTHING",
                    (self.project_id, str(evidence["receipt_id"]), str(context_key), image_id,
                     json.dumps(value, ensure_ascii=False, sort_keys=True)),
                )
            cursor.execute(
                f"INSERT INTO {SCHEMA}.store_revision(project_id, store, revision, recorded_at) "
                "VALUES (%s,'evidence',1,now()) ON CONFLICT (project_id, store) DO UPDATE "
                "SET revision=COALESCE(" + SCHEMA + ".store_revision.revision,0)+1, recorded_at=now()",
                (self.project_id,),
            )
            connection.commit()
        return [str(evidence["receipt_id"]) for evidence in receipts]

    def task_negative_confirmation_revision(self) -> int:
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT COUNT(*) AS total FROM {SCHEMA}.task_negative_confirmation WHERE project_id=%s",
                (self.project_id,),
            )
            return int(cursor.fetchone()["total"] or 0)

    def task_negative_receipts(self, context_key, image_ids=None) -> list[dict[str, Any]]:
        ids = list(dict.fromkeys(str(value) for value in image_ids or []))
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            query = (
                f"SELECT evidence FROM {SCHEMA}.task_negative_confirmation "
                "WHERE project_id=%s AND context_key=%s"
            )
            params: list[Any] = [self.project_id, str(context_key)]
            if ids:
                query += " AND image_id = ANY(%s)"
                params.append(ids)
            cursor.execute(query + " ORDER BY receipt_id", params)
            return [
                dict(row["evidence"]) if isinstance(row["evidence"], Mapping) else json.loads(row["evidence"])
                for row in cursor.fetchall()
            ]

    def negative_review_evidence(self, image_id, source_version, actor_id, labels, source_hash):
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute("SELECT to_regclass(%s)", (f"{SCHEMA}.annotation_negative_review",))
            exists = cursor.fetchone()
            if not exists or (exists.get("to_regclass") if isinstance(exists, Mapping) else exists[0]) is None:
                return None
            cursor.execute(
                f"SELECT * FROM {SCHEMA}.annotation_negative_review WHERE project_id=%s AND image_id=%s "
                "AND source_version=%s AND actor_id=%s AND reviewed_scope=%s::jsonb AND source_content_sha256=%s",
                (self.project_id, self._id(image_id), int(source_version), str(actor_id),
                 json.dumps(_normalize_scope(labels), ensure_ascii=False), str(source_hash)),
            )
            row = cursor.fetchone()
            return dict(row) if row else None

    def training_ground_truth_summary(self, image_ids=None) -> dict[str, Any]:
        ids = None
        if image_ids is not None:
            ids = list(dict.fromkeys(self._id(value) for value in image_ids if str(value)))
            if len(ids) > 100000:
                raise ValueError("training ground-truth summary is limited to 100000 image ids")
        scope = " AND image_id = ANY(%s)" if ids is not None else ""
        params: list[Any] = [self.project_id, *([ids] if ids is not None else [])]
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT image_id, "
                "COALESCE(SUM(CASE WHEN annotation_state='annotated' THEN box_count ELSE 0 END),0) AS box_count, "
                "MAX(CASE WHEN annotation_state='confirmed_empty' AND scope_ref=1 THEN 1 ELSE 0 END) AS confirmed_empty "
                f"FROM {SCHEMA}.annotation_label_reference WHERE project_id=%s" + scope
                + " GROUP BY image_id "
                "HAVING COALESCE(SUM(CASE WHEN annotation_state='annotated' THEN box_count ELSE 0 END),0) > 0 "
                "OR MAX(CASE WHEN annotation_state='confirmed_empty' AND scope_ref=1 THEN 1 ELSE 0 END) = 1 "
                "ORDER BY image_id",
                params,
            )
            rows = cursor.fetchall()
            cursor.execute(
                f"SELECT label_code, COUNT(DISTINCT image_id) AS image_count "
                f"FROM {SCHEMA}.annotation_label_reference WHERE project_id=%s "
                "AND annotation_state='annotated' AND box_count > 0 "
                "AND label_code <> '' AND label_code <> '*'" + scope
                + " GROUP BY label_code ORDER BY label_code",
                params,
            )
            label_rows = cursor.fetchall()
        eligible = [str(row["image_id"]) for row in rows]
        return {
            "revision": self.current_revision(),
            "eligible_ids": eligible,
            "eligible_count": len(eligible),
            "box_count": sum(int(row["box_count"] or 0) for row in rows),
            "label_counts": {str(row["label_code"]): int(row["image_count"] or 0) for row in label_rows},
        }

    def remove(self, image_ids) -> None:
        ids = list(dict.fromkeys(self._id(value) for value in image_ids))
        if not ids:
            return
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT 1 FROM {SCHEMA}.annotation WHERE project_id=%s AND image_id = ANY(%s) LIMIT 1",
                (self.project_id, ids),
            )
            if cursor.fetchone() is None:
                return
            cursor.execute(
                f"DELETE FROM {SCHEMA}.annotation_label_reference WHERE project_id=%s AND image_id = ANY(%s)",
                (self.project_id, ids),
            )
            cursor.execute(
                f"DELETE FROM {SCHEMA}.annotation WHERE project_id=%s AND image_id = ANY(%s)",
                (self.project_id, ids),
            )
            self._bump(cursor)
            connection.commit()
