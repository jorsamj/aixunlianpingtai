"""PostgreSQL owner for the negative pool (U3-B/C slice).

Mirrors the SQLite NegativePool core: project-scoped members, categories, links,
algorithm membership and a revision counter in ``w3_material_gt.store_revision``.
Operation receipts, ZIP folder association and empty-GT admission remain on the
SQLite owner and are rejected explicitly here until ported.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Mapping, Sequence

from .material_repository import material_from_postgres
from .negative_pool import MemberOperationConflict, NegativePoolAnnotationConflict

SCHEMA = "w3_material_gt"
STORE = "negative_pool"


class NegativePoolPostgresUnsupported(NotImplementedError):
    """A negative-pool contract that the PostgreSQL owner does not implement yet."""


class PostgresNegativePool:
    def __init__(self, materials, *, dsn: str = "", project_id: str = "") -> None:
        self.materials = materials
        self.dsn = str(dsn or getattr(materials, "dsn", "") or "")
        self.project_id = str(project_id or getattr(materials, "project_id", "") or "")

    def _connect(self):
        import psycopg
        from psycopg.rows import dict_row
        return psycopg.connect(self.dsn, row_factory=dict_row)

    @staticmethod
    def _ids(values: Iterable[str]) -> list[str]:
        result = list(dict.fromkeys(str(value).strip() for value in values))
        if any(not value or len(value) > 256 for value in result):
            raise ValueError("invalid identity")
        return result

    @staticmethod
    def _annotation_versions(values, ids):
        if not isinstance(values, dict) or len(values) > 200:
            raise ValueError("annotation_versions must be an object with at most 200 entries")
        selected = set(ids)
        result = {}
        for key, value in values.items():
            image_id = str(key or "").strip()
            if image_id not in selected:
                raise ValueError("annotation_versions contains an unrequested material")
            if type(value) is not int or value < 0:
                raise ValueError("annotation_versions values must be non-negative integers")
            result[image_id] = value
        return result

    def annotation_conflicts(self, image_ids):
        ids = self._ids(image_ids)
        if not ids or len(ids) > 5000:
            raise ValueError("annotation preflight supports 1-5000 images")
        from .annotation_postgres_repository import PostgresAnnotationRepository

        annotations = PostgresAnnotationRepository(self.materials.project_path, self.dsn, project_id=self.project_id)
        records = annotations.get_many(ids)
        items = []
        for image_id in ids:
            record = records.get(image_id) or {}
            if not ((record.get("boxes")) or str(record.get("annotation_state") or "") == "annotated"):
                continue
            items.append({
                "image_id": image_id,
                "version": int(record.get("version") or 0),
                "content_digest": str(record.get("content_digest") or ""),
                "annotation_state": str(record.get("annotation_state") or ""),
                "box_count": len(record.get("boxes") or []),
            })
        return {"count": len(items), "items": items,
                "annotation_versions": {item["image_id"]: item["version"] for item in items}}

    def _revision(self, cursor) -> str:
        cursor.execute(
            f"SELECT revision FROM {SCHEMA}.store_revision WHERE project_id=%s AND store=%s",
            (self.project_id, STORE),
        )
        row = cursor.fetchone()
        return str(int(row["revision"] or 0)) if row else "0"

    @staticmethod
    def _bump(cursor, project_id: str) -> None:
        cursor.execute(
            f"INSERT INTO {SCHEMA}.store_revision(project_id, store, revision, recorded_at) "
            "VALUES (%s,%s,1,now()) ON CONFLICT (project_id, store) DO UPDATE "
            "SET revision=COALESCE(" + SCHEMA + ".store_revision.revision,0)+1, recorded_at=now()",
            (project_id, STORE),
        )

    def _lock_revision(self, cursor) -> str:
        """Lock the project pool revision row for a mutating transaction."""
        cursor.execute(
            f"INSERT INTO {SCHEMA}.store_revision(project_id, store, revision, recorded_at) "
            "VALUES (%s,%s,0,now()) ON CONFLICT (project_id, store) DO NOTHING",
            (self.project_id, STORE),
        )
        cursor.execute(
            f"SELECT revision FROM {SCHEMA}.store_revision "
            "WHERE project_id=%s AND store=%s FOR UPDATE",
            (self.project_id, STORE),
        )
        row = cursor.fetchone()
        return str(int(row["revision"] or 0)) if row else "0"

    def revision(self) -> str:
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            return self._revision(cursor)

    def categories(self, query: str = "") -> list[dict[str, Any]]:
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT c.*, (SELECT COUNT(*) FROM {SCHEMA}.negative_pool_link l "
                f"JOIN {SCHEMA}.material m ON m.project_id=l.project_id AND m.id=l.material_id "
                "WHERE l.project_id=c.project_id AND l.category_id=c.id) AS material_count "
                f"FROM {SCHEMA}.negative_pool_category c WHERE c.project_id=%s AND c.name ILIKE %s "
                "ORDER BY c.name, c.id",
                (self.project_id, f"%{query}%"),
            )
            return [dict(row) for row in cursor.fetchall()]

    def category(self, category_id: str | None = None, *, name: str | None = None, enabled: bool | None = None, delete: bool = False):
        if name is not None:
            name = str(name).strip()
            if not name or len(name) > 100:
                raise ValueError("category name must contain 1–100 characters")
        if enabled is not None and not isinstance(enabled, bool):
            raise ValueError("enabled must be boolean")
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            identity = str(category_id or uuid.uuid4().hex)
            cursor.execute(
                f"SELECT id FROM {SCHEMA}.negative_pool_category WHERE project_id=%s AND id=%s FOR UPDATE",
                (self.project_id, identity),
            )
            exists = cursor.fetchone() is not None
            if category_id:
                if not exists:
                    raise ValueError("category not found")
                if delete:
                    cursor.execute(
                        f"DELETE FROM {SCHEMA}.negative_pool_category WHERE project_id=%s AND id=%s",
                        (self.project_id, identity),
                    )
                    self._bump(cursor, self.project_id)
                    connection.commit()
                    return {"id": identity, "deleted": True}
                if name is not None:
                    cursor.execute(
                        f"UPDATE {SCHEMA}.negative_pool_category SET name=%s WHERE project_id=%s AND id=%s",
                        (name, self.project_id, identity),
                    )
                if enabled is not None:
                    cursor.execute(
                        f"UPDATE {SCHEMA}.negative_pool_category SET enabled=%s WHERE project_id=%s AND id=%s",
                        (int(enabled), self.project_id, identity),
                    )
            else:
                if name is None:
                    raise ValueError("name is required")
                cursor.execute(
                    f"INSERT INTO {SCHEMA}.negative_pool_category(project_id,id,name,enabled) "
                    "VALUES (%s,%s,%s,1)",
                    (self.project_id, identity, name),
                )
            self._bump(cursor, self.project_id)
            cursor.execute(
                f"SELECT * FROM {SCHEMA}.negative_pool_category WHERE project_id=%s AND id=%s",
                (self.project_id, identity),
            )
            result = dict(cursor.fetchone())
            connection.commit()
        return result

    def member_snapshot(self, image_id: str) -> dict[str, Any]:
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT joined_at FROM {SCHEMA}.negative_pool_member WHERE project_id=%s AND material_id=%s",
                (self.project_id, str(image_id)),
            )
            member = cursor.fetchone()
            cursor.execute(
                f"SELECT category_id FROM {SCHEMA}.negative_pool_link WHERE project_id=%s AND material_id=%s",
                (self.project_id, str(image_id)),
            )
            categories = [str(row["category_id"]) for row in cursor.fetchall()]
            cursor.execute(
                f"SELECT algorithm_id, joined_at FROM {SCHEMA}.negative_pool_algorithm_member "
                "WHERE project_id=%s AND material_id=%s",
                (self.project_id, str(image_id)),
            )
            algorithms = [[str(row["algorithm_id"]), str(row["joined_at"])] for row in cursor.fetchall()]
        return {"member": member["joined_at"] if member else None, "categories": categories, "algorithms": algorithms}

    @staticmethod
    def _live_clause(alias: str = "m") -> str:
        """Live-row predicate for one PostgreSQL material alias.

        Mirrors the SQLite ``_LIVE`` owner: a material is live unless it carries a
        dataset/batch delete claim, a deleted marker or a deleted-at stamp. Those
        markers live in the material payload (the PostgreSQL table has no
        dedicated liveness columns), so they are read from ``payload`` JSONB.
        """
        name = str(alias or "")
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise ValueError("invalid SQL alias")
        return (
            f"{name}.payload->>'_dataset_delete_claim' IS NULL"
            f" AND {name}.payload->>'_material_batch_delete_claim' IS NULL"
            f" AND COALESCE(lower({name}.payload->>'deleted'), '0')"
            " NOT IN ('1','true','t','yes')"
            f" AND {name}.payload->>'deleted_at' IS NULL"
        )

    def restricted_identity(self, image_ids) -> dict[str, set[str]]:
        """Every requested id restricted by ANY negative pool, regardless of scope.

        ``member_ids`` are project pool members among the candidates. ``alias_ids``
        are live candidates whose non-empty content digest equals a live pool
        member's, so a re-uploaded alias cannot bypass the Train-only rule. An
        empty digest never links two materials, and a member is never repeated as
        its own alias.

        Both answers are project-scoped and set-based: the pool digest set is built
        once from the membership rows and the candidates are then probed against
        it, so the cost never grows as candidates x materials.
        """
        ids = self._ids(image_ids)
        empty: dict[str, set[str]] = {"member_ids": set(), "alias_ids": set()}
        if not ids:
            return empty
        live_material = self._live_clause("m")
        live_pool_material = self._live_clause("pm")
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT m.id FROM {SCHEMA}.material m "
                f"JOIN {SCHEMA}.negative_pool_member n "
                "  ON n.project_id = m.project_id AND n.material_id = m.id "
                "WHERE m.project_id = %s AND m.id = ANY(%s) AND " + live_material,
                (self.project_id, ids),
            )
            members = {str(row["id"]) for row in cursor.fetchall()}
            cursor.execute(
                f"SELECT m.id FROM {SCHEMA}.material m "
                "WHERE m.project_id = %s AND m.id = ANY(%s) "
                "AND COALESCE(m.content_sha256, '') <> '' "
                "AND m.content_sha256 IN ("
                f"  SELECT DISTINCT pm.content_sha256 FROM {SCHEMA}.negative_pool_member n "
                f"  JOIN {SCHEMA}.material pm "
                "    ON pm.project_id = n.project_id AND pm.id = n.material_id "
                "   WHERE pm.project_id = %s "
                "     AND COALESCE(pm.content_sha256, '') <> '' "
                "     AND " + live_pool_material +
                ") AND " + live_material,
                (self.project_id, ids, self.project_id),
            )
            aliases = {str(row["id"]) for row in cursor.fetchall()}
        return {"member_ids": members, "alias_ids": aliases - members}

    def candidate_ids(self, category_ids: Sequence[str] = (), *, algorithm_id: str = "") -> list[str]:
        categories = self._ids(category_ids)
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            clauses = [f"m.project_id=%s"]
            params: list[Any] = [self.project_id]
            if categories:
                clauses.append(
                    f"EXISTS (SELECT 1 FROM {SCHEMA}.negative_pool_link l WHERE l.project_id=m.project_id "
                    "AND l.material_id=m.id AND l.category_id = ANY(%s))"
                )
                params.append(categories)
            if algorithm_id:
                clauses.append(
                    f"EXISTS (SELECT 1 FROM {SCHEMA}.negative_pool_algorithm_member am "
                    "WHERE am.project_id=m.project_id AND am.material_id=m.id AND am.algorithm_id=%s)"
                )
                params.append(str(algorithm_id))
            cursor.execute(
                f"SELECT m.id FROM {SCHEMA}.negative_pool_member n "
                f"JOIN {SCHEMA}.material m ON m.project_id=n.project_id AND m.id=n.material_id "
                "WHERE " + " AND ".join(clauses) + " ORDER BY m.id",
                params,
            )
            return [str(row["id"]) for row in cursor.fetchall()]

    def scoped_member_ids(self, image_ids, *, algorithm_id: str = "", scope: str = "algorithm") -> set[str]:
        """Requested identities that belong to one declared negative-pool source.

        ``project`` is the single public pool and ignores historical algorithm
        associations; ``algorithm`` keeps legacy frozen-reference semantics.
        """
        ids = self._ids(image_ids)
        if not ids:
            return set()
        if scope not in {"project", "algorithm"}:
            raise ValueError("invalid negative pool scope")
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            clauses = [
                "m.project_id=%s",
                "m.id = ANY(%s)",
                f"EXISTS (SELECT 1 FROM {SCHEMA}.negative_pool_member n "
                "WHERE n.project_id=m.project_id AND n.material_id=m.id)",
                self._live_clause("m"),
            ]
            params: list[Any] = [self.project_id, ids]
            if scope == "algorithm":
                clauses.append(
                    f"EXISTS (SELECT 1 FROM {SCHEMA}.negative_pool_algorithm_member am "
                    "WHERE am.project_id=m.project_id AND am.material_id=m.id AND am.algorithm_id=%s)"
                )
                params.append(str(algorithm_id or "").strip())
            cursor.execute(
                f"SELECT m.id FROM {SCHEMA}.material m WHERE " + " AND ".join(clauses),
                params,
            )
            return {str(row["id"]) for row in cursor.fetchall()}

    def _ensure_operation_table(self, cursor) -> None:
        cursor.execute(
            f"CREATE TABLE IF NOT EXISTS {SCHEMA}.negative_pool_operation ("
            "project_id TEXT NOT NULL, operation_id TEXT NOT NULL, identity TEXT NOT NULL, "
            "result JSONB NOT NULL, created_at TEXT NOT NULL, "
            "PRIMARY KEY (project_id, operation_id))"
        )

    def _prior_operation(self, cursor, operation_id: str) -> dict[str, Any] | None:
        cursor.execute("SELECT to_regclass(%s)", (f"{SCHEMA}.negative_pool_operation",))
        exists = cursor.fetchone()
        if not exists or (exists.get("to_regclass") if isinstance(exists, Mapping) else exists[0]) is None:
            return None
        cursor.execute(
            f"SELECT identity, result FROM {SCHEMA}.negative_pool_operation "
            "WHERE project_id=%s AND operation_id=%s",
            (self.project_id, str(operation_id)),
        )
        row = cursor.fetchone()
        if row is None:
            return None
        stored = dict(row["result"]) if isinstance(row["result"], Mapping) else json.loads(row["result"])
        return {"identity": str(row["identity"]), "result": stored}

    @staticmethod
    def _receipt_identity(receipt: Mapping[str, Any], ids: Sequence[str], categories: Sequence[str],
                          categories_only: bool, *, clear_annotations: bool = False,
                          annotation_versions: Mapping[str, int] | None = None) -> str:
        identity = {**receipt, "image_ids": sorted(ids)}
        if receipt.get("algorithm_id") in ("", None):
            identity.update(category_ids=sorted(categories), categories_only=categories_only)
        if clear_annotations:
            identity.update(clear_annotations=True,
                            annotation_versions=dict(annotation_versions or {}))
        return hashlib.sha256(json.dumps(identity, sort_keys=True).encode("utf-8")).hexdigest()

    def members(
        self, image_ids, *, action="add", category_ids=(), categories_only=False,
        algorithm_id="", report_counts=False, require_empty_gt=False,
        expected_revision=None, operation_id=None, project_id=None,
        operation_kind=None, zip_folder=None, clear_annotations=False,
        annotation_versions=None,
    ):
        if zip_folder:
            raise NegativePoolPostgresUnsupported("PostgreSQL negative pool does not implement ZIP association yet")
        if type(report_counts) is not bool or type(require_empty_gt) is not bool or type(categories_only) is not bool or type(clear_annotations) is not bool:
            raise ValueError("report_counts/require_empty_gt/clear_annotations must be boolean")
        if require_empty_gt and clear_annotations:
            raise ValueError("require_empty_gt and clear_annotations are mutually exclusive")
        ids, categories = self._ids(image_ids), self._ids(category_ids)
        if clear_annotations and (action != "add" or categories_only or len(ids) > 200):
            raise ValueError("clear_annotations supports only public member add with at most 200 images")
        versions = self._annotation_versions(annotation_versions, ids) if annotation_versions else {}
        if operation_kind and (expected_revision is None or operation_id is None):
            raise ValueError("scoped member operations require a revision and operation ID")
        receipt = None
        if expected_revision is not None or operation_id is not None:
            ai_transfer = operation_kind == "negative_pool.ai_transfer.v1"
            if (
                not isinstance(operation_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", operation_id)
                or not isinstance(expected_revision, str) or not re.fullmatch(r"0|[1-9][0-9]{0,18}", expected_revision)
                or (ai_transfer and (action != "add" or categories_only or len(ids) != 1 or not categories))
                or (not ai_transfer and not algorithm_id and operation_kind != "negative_pool.members.v2")
                or (not ai_transfer and algorithm_id and operation_kind not in (None, "negative_pool.members.v1"))
                or not ids or len(ids) > 200 or len(categories) > 200 or require_empty_gt
                or (not ai_transfer and algorithm_id and (categories or categories_only or action not in ("add", "remove")))
                or (not algorithm_id and action == "remove" and categories and not categories_only)
            ):
                raise ValueError("member operation requires paired revision/id and a valid range of 1-200 material identities")
            report_counts = True
            kind = operation_kind or ("negative_pool.members.v1" if algorithm_id else "negative_pool.members.v2")
            receipt = dict(operation_kind=kind, operation_id=operation_id,
                           project_id=str(project_id if project_id is not None else self.project_id),
                           algorithm_id=str(algorithm_id), action=action, expected_revision=expected_revision)
            receipt["identity"] = self._receipt_identity(
                receipt, ids, categories, categories_only,
                clear_annotations=clear_annotations, annotation_versions=versions,
            )
        if action not in ("add", "remove", "set") or (action == "set" and not categories_only):
            raise ValueError("invalid action")
        if require_empty_gt:
            if action != "add" or categories_only or len(ids) > 200:
                raise ValueError("require_empty_gt supports only member add with at most 200 images")
        annotations = None
        conflicts: list[str] = []
        if require_empty_gt or (action == "add" and not categories_only):
            from .annotation_postgres_repository import PostgresAnnotationRepository

            annotations = PostgresAnnotationRepository(self.materials.project_path, self.dsn, project_id=self.project_id)
            records = annotations.get_many(ids)
            if require_empty_gt:
                present = [identity for identity in ids if (records.get(identity) or {}).get("boxes")]
                if present:
                    raise ValueError("素材 " + "、".join(present[:10]) + " 存在正式GT目标框；本批未更改，请先处理冲突")
            else:
                conflicts = [identity for identity in ids
                             if (records.get(identity) or {}).get("boxes")
                             or str((records.get(identity) or {}).get("annotation_state") or "") == "annotated"]
                if conflicts and not clear_annotations:
                    raise NegativePoolAnnotationConflict(conflicts)
                if conflicts and clear_annotations:
                    missing = [identity for identity in conflicts if identity not in versions]
                    if missing:
                        raise NegativePoolAnnotationConflict(
                            missing,
                            versions={identity: int((records.get(identity) or {}).get("version") or 0)
                                      for identity in missing},
                            code="NEGATIVE_POOL_ANNOTATION_VERSION_REQUIRED",
                        )
                    changed = [identity for identity in conflicts
                               if int((records.get(identity) or {}).get("version") or 0) != versions[identity]]
                    if changed:
                        raise NegativePoolAnnotationConflict(
                            changed,
                            versions={identity: int((records.get(identity) or {}).get("version") or 0)
                                      for identity in changed},
                            code="NEGATIVE_POOL_ANNOTATION_VERSION_CHANGED",
                        )
        prior_result = None
        if receipt:
            with closing(self._connect()) as probe, probe.cursor() as cursor:
                prior = self._prior_operation(cursor, receipt["operation_id"])
            if prior is not None:
                if prior["identity"] != receipt["identity"]:
                    raise MemberOperationConflict("member operation identity mismatch")
                status = prior["result"].get("gt_conversion_status")
                if status == "completed":
                    return prior["result"]
                if status != "pending":
                    # A normal (no-GT) receipt has no conversion status and is
                    # already final; replaying it must not bump the revision.
                    return prior["result"]
                prior_result = prior["result"]
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            if prior_result is not None:
                # Membership was already committed; only the annotation
                # conversion was left pending. Resume it without bumping the
                # pool revision or rewriting the receipt identity.
                return self._complete_transfer(
                    prior_result, annotations, ids, conflicts, versions, receipt,
                )
            cursor.execute(
                f"SELECT id, payload FROM {SCHEMA}.material WHERE project_id=%s AND id = ANY(%s) FOR UPDATE",
                (self.project_id, ids),
            )
            live = {
                str(row["id"]) for row in cursor.fetchall()
                if not (row["payload"] or {}).get("_dataset_delete_claim")
                and not (row["payload"] or {}).get("_material_batch_delete_claim")
                and not (row["payload"] or {}).get("deleted")
                and not (row["payload"] or {}).get("deleted_at")
            }
            if len(live) != len(ids):
                raise ValueError("material missing or being deleted; no associations changed")
            for category in categories:
                cursor.execute(
                    f"SELECT enabled FROM {SCHEMA}.negative_pool_category WHERE project_id=%s AND id=%s",
                    (self.project_id, category),
                )
                row = cursor.fetchone()
                if row is None or (action != "remove" and not int(row["enabled"] or 0)):
                    raise ValueError("category missing or disabled")
            revision = self._lock_revision(cursor)
            if receipt and revision != receipt["expected_revision"]:
                raise MemberOperationConflict("negative pool revision changed; refresh before retry")
            if categories_only:
                cursor.execute(
                    f"SELECT COUNT(*) AS total FROM {SCHEMA}.negative_pool_member "
                    "WHERE project_id=%s AND material_id = ANY(%s)",
                    (self.project_id, ids),
                )
                if int(cursor.fetchone()["total"] or 0) != len(ids):
                    raise ValueError("material is not in negative pool")
            result: dict[str, Any] | None = None
            if not categories_only:
                if action == "remove" and algorithm_id:
                    cursor.execute(
                        f"DELETE FROM {SCHEMA}.negative_pool_algorithm_member "
                        "WHERE project_id=%s AND algorithm_id=%s AND material_id = ANY(%s)",
                        (self.project_id, str(algorithm_id), ids),
                    )
                    removed = int(cursor.rowcount or 0)
                    result = {"affected": removed, "already_absent": len(ids) - removed,
                              "algorithm_id": str(algorithm_id), **({"removed": removed} if report_counts else {})}
                elif action == "remove":
                    # Legacy algorithm links are provenance, not training history:
                    # they no longer block the project owner from removing a
                    # public-pool member. Delete them explicitly and report the
                    # count instead of relying on an FK cascade.
                    cursor.execute(
                        f"DELETE FROM {SCHEMA}.negative_pool_algorithm_member "
                        "WHERE project_id=%s AND material_id = ANY(%s)",
                        (self.project_id, ids),
                    )
                    algorithm_links = int(cursor.rowcount or 0)
                    cursor.execute(
                        f"DELETE FROM {SCHEMA}.negative_pool_member WHERE project_id=%s AND material_id = ANY(%s)",
                        (self.project_id, ids),
                    )
                    removed = int(cursor.rowcount or 0)
                    counts = {"removed": removed, "already_absent": len(ids) - removed}
                    if algorithm_links:
                        counts["removed_algorithm_links"] = algorithm_links
                    result = {"affected": len(ids), **(counts if report_counts else {})}
                else:
                    existing = 0
                    if report_counts:
                        if algorithm_id:
                            cursor.execute(
                                f"SELECT COUNT(*) AS total FROM {SCHEMA}.negative_pool_algorithm_member "
                                "WHERE project_id=%s AND algorithm_id=%s AND material_id = ANY(%s)",
                                (self.project_id, str(algorithm_id), ids),
                            )
                        else:
                            cursor.execute(
                                f"SELECT COUNT(*) AS total FROM {SCHEMA}.negative_pool_member "
                                "WHERE project_id=%s AND material_id = ANY(%s)",
                                (self.project_id, ids),
                            )
                        existing = int(cursor.fetchone()["total"] or 0)
                    now = datetime.now(timezone.utc).isoformat()
                    for image_id in ids:
                        cursor.execute(
                            f"INSERT INTO {SCHEMA}.negative_pool_member(project_id, material_id, joined_at) "
                            "VALUES (%s,%s,%s) ON CONFLICT (project_id, material_id) DO NOTHING",
                            (self.project_id, image_id, now),
                        )
                    if algorithm_id:
                        for image_id in ids:
                            cursor.execute(
                                f"INSERT INTO {SCHEMA}.negative_pool_algorithm_member(project_id, algorithm_id, material_id, joined_at) "
                                "VALUES (%s,%s,%s,%s) ON CONFLICT (project_id, algorithm_id, material_id) DO NOTHING",
                                (self.project_id, str(algorithm_id), image_id, now),
                            )
                    result = {"affected": len(ids),
                              **({"added": len(ids) - existing, "already_present": existing}
                                 if report_counts and not categories_only else {})}
            if not (action == "remove" and not categories_only):
                if action == "set":
                    cursor.execute(
                        f"DELETE FROM {SCHEMA}.negative_pool_link WHERE project_id=%s AND material_id = ANY(%s)",
                        (self.project_id, ids),
                    )
                for image_id in ids:
                    for category in categories:
                        if action == "remove":
                            cursor.execute(
                                f"DELETE FROM {SCHEMA}.negative_pool_link "
                                "WHERE project_id=%s AND material_id=%s AND category_id=%s",
                                (self.project_id, image_id, category),
                            )
                        else:
                            cursor.execute(
                                f"INSERT INTO {SCHEMA}.negative_pool_link(project_id, material_id, category_id) "
                                "VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                                (self.project_id, image_id, category),
                            )
            if result is None:
                result = {"affected": len(ids)}
            if conflicts:
                result["gt_conversion_status"] = "pending"
                result["annotation_versions"] = dict(versions)
            self._bump(cursor, self.project_id)
            if receipt:
                result.update({key: receipt[key] for key in ("operation_id", "operation_kind", "project_id", "algorithm_id", "action")})
                result.update(previous_revision=revision, negative_pool_revision=str(int(revision) + 1))
                self._ensure_operation_table(cursor)
                cursor.execute(
                    f"INSERT INTO {SCHEMA}.negative_pool_operation(project_id,operation_id,identity,result,created_at) "
                    "VALUES (%s,%s,%s,%s::jsonb,%s)",
                    (self.project_id, receipt["operation_id"], receipt["identity"],
                     json.dumps(result, ensure_ascii=False, sort_keys=True), datetime.now(timezone.utc).isoformat()),
                )
            connection.commit()
        if conflicts:
            result = self._complete_transfer(
                result, annotations, ids, conflicts, versions, receipt,
            )
        return result

    def _complete_transfer(self, result, annotations, ids, conflicts, confirmed_versions, receipt):
        """Resume or finish the annotation conversion for a membership receipt."""
        records = annotations.get_many(ids)
        remaining = [identity for identity in ids
                     if (records.get(identity) or {}).get("boxes")
                     or str((records.get(identity) or {}).get("annotation_state") or "") == "annotated"]
        confirmed = dict(result.get("annotation_versions") or {})
        confirmed.update(confirmed_versions or {})
        if remaining:
            missing = [identity for identity in remaining if identity not in confirmed]
            if missing:
                raise NegativePoolAnnotationConflict(
                    missing,
                    versions={identity: int((records.get(identity) or {}).get("version") or 0)
                              for identity in missing},
                    code="NEGATIVE_POOL_ANNOTATION_VERSION_REQUIRED",
                )
            changed = [identity for identity in remaining
                       if int((records.get(identity) or {}).get("version") or 0) != confirmed[identity]]
            if changed:
                raise NegativePoolAnnotationConflict(
                    changed,
                    versions={identity: int((records.get(identity) or {}).get("version") or 0)
                              for identity in changed},
                    code="NEGATIVE_POOL_ANNOTATION_VERSION_CHANGED",
                )
        cleared = []
        written_versions = {}
        if remaining:
            rows = []
            try:
                for identity in remaining:
                    record = records.get(identity) or {}
                    cleared.append({
                        "image_id": str(identity),
                        "version": int(record.get("version") or 0),
                        "content_digest": str(record.get("content_digest") or ""),
                        "boxes": len(record.get("boxes") or []),
                    })
                    rows.append({
                        "image_id": identity,
                        "boxes": [],
                        "annotation_state": "confirmed_empty",
                        "annotation_scope": [],
                        "expected_version": int(record.get("version") or 0),
                    })
                annotations.record_transfer_evidence(
                    [{"image_id": identity, "annotation": records.get(identity) or {}}
                     for identity in remaining],
                    operation_id=str((receipt or {}).get("operation_id") or ""),
                )
                persisted = annotations.upsert_many(rows, return_rows=True)
                written_versions = {str(row["image_id"]): int(row["version"]) for row in persisted}
            except Exception as error:
                raise ValueError(
                    "TRANSFER_PARTIAL: 素材已加入负样本池，但当前标注清理失败。原标注未被删除，"
                    "该素材在训练中按冲突处理；使用同一 operation_id 重试可继续完成收口"
                ) from error
        result["gt_conversion_status"] = "completed"
        result["cleared_annotations"] = len(cleared)
        result["annotation_transfer"] = cleared
        result["annotation_versions"] = written_versions
        if receipt:
            try:
                with closing(self._connect()) as connection, connection.cursor() as cursor:
                    current = self._lock_revision(cursor)
                    result["negative_pool_revision"] = str(int(current) + 1)
                    cursor.execute(
                        f"UPDATE {SCHEMA}.negative_pool_operation SET result=%s::jsonb "
                        "WHERE project_id=%s AND operation_id=%s AND identity=%s",
                        (json.dumps(result, ensure_ascii=False, sort_keys=True), self.project_id,
                         receipt["operation_id"], receipt["identity"]),
                    )
                    if int(cursor.rowcount or 0) != 1:
                        raise MemberOperationConflict("member operation receipt is missing")
                    self._bump(cursor, self.project_id)
                    connection.commit()
            except Exception:
                # GT is already converted; a retry with the same identity can
                # still complete the pending receipt.
                pass
        return result

    def restore_members(self, snapshots, *, expected_revision, operation_id):
        if not isinstance(snapshots, dict) or len(snapshots) > 200:
            raise ValueError("rollback operation must contain at most 200 images")
        if not isinstance(operation_id, str) or not operation_id:
            raise ValueError("rollback operation requires an operation ID")
        identity = hashlib.sha256(json.dumps(snapshots, sort_keys=True).encode("utf-8")).hexdigest()
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            prior = self._prior_operation(cursor, operation_id)
            if prior is not None:
                if prior["identity"] != identity:
                    raise ValueError("rollback operation identity mismatch")
                return prior["result"]
            revision = self._lock_revision(cursor)
            if revision != str(expected_revision):
                raise ValueError("negative pool revision changed; review conflicts before undo")
            for image_id, snapshot in snapshots.items():
                cursor.execute(
                    f"DELETE FROM {SCHEMA}.negative_pool_link WHERE project_id=%s AND material_id=%s",
                    (self.project_id, str(image_id)),
                )
                cursor.execute(
                    f"DELETE FROM {SCHEMA}.negative_pool_algorithm_member WHERE project_id=%s AND material_id=%s",
                    (self.project_id, str(image_id)),
                )
                cursor.execute(
                    f"DELETE FROM {SCHEMA}.negative_pool_member WHERE project_id=%s AND material_id=%s",
                    (self.project_id, str(image_id)),
                )
                if snapshot.get("member"):
                    cursor.execute(
                        f"INSERT INTO {SCHEMA}.negative_pool_member(project_id, material_id, joined_at) VALUES (%s,%s,%s)",
                        (self.project_id, str(image_id), snapshot["member"]),
                    )
                    for category in snapshot.get("categories") or []:
                        cursor.execute(
                            f"INSERT INTO {SCHEMA}.negative_pool_link(project_id, material_id, category_id) "
                            "VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                            (self.project_id, str(image_id), str(category)),
                        )
                    for algorithm, joined_at in snapshot.get("algorithms") or []:
                        cursor.execute(
                            f"INSERT INTO {SCHEMA}.negative_pool_algorithm_member(project_id, algorithm_id, material_id, joined_at) "
                            "VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                            (self.project_id, str(algorithm), str(image_id), str(joined_at)),
                        )
            result = {"restored": len(snapshots)}
            self._bump(cursor, self.project_id)
            self._ensure_operation_table(cursor)
            cursor.execute(
                f"INSERT INTO {SCHEMA}.negative_pool_operation(project_id,operation_id,identity,result,created_at) "
                "VALUES (%s,%s,%s,%s::jsonb,%s)",
                (self.project_id, str(operation_id), identity,
                 json.dumps(result, ensure_ascii=False, sort_keys=True), datetime.now(timezone.utc).isoformat()),
            )
            connection.commit()
        return result

    def member_operation(self, operation_id, *, algorithm_id, project_id=None, operation_kind=None):
        if not isinstance(operation_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", operation_id):
            raise ValueError("invalid member operation identity")
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            prior = self._prior_operation(cursor, operation_id)
        if prior is None:
            return None
        result = prior["result"]
        kind = operation_kind or ("negative_pool.members.v1" if algorithm_id else "negative_pool.members.v2")
        if (
            result.get("operation_kind") != kind
            or result.get("algorithm_id") != str(algorithm_id)
            or result.get("project_id") != str(project_id if project_id is not None else self.project_id)
        ):
            raise MemberOperationConflict("member operation identity mismatch")
        return result

    def set_positive_upload_intent(self, image_ids, label_codes):
        from .material_postgres_repository import _bump_store_revision

        ids, codes = self._ids(image_ids), self._ids(label_codes)
        if not ids or not codes:
            raise ValueError("positive upload requires images and target labels")
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute(
                f"SELECT * FROM {SCHEMA}.material WHERE project_id=%s AND id = ANY(%s) FOR UPDATE",
                (self.project_id, ids),
            )
            rows = {str(row["id"]): material_from_postgres(row) for row in cursor.fetchall()}
            for image_id in ids:
                if image_id not in rows or rows[image_id].get("deleted"):
                    raise ValueError("material missing or being deleted; no upload intent changed")
            for image_id in ids:
                record = dict(rows[image_id])
                record["upload_intended_label_codes"] = list(codes)
                self.materials._write_material_row(cursor, record)
            _bump_store_revision(cursor, self.project_id, "materials")
            connection.commit()
        return {"affected": len(ids), "sample_type": "positive", "label_codes": codes}

    def query(self, *, algorithm_id="", query="", category_ids=(), labels=(), joined_days=None,
              joined_from=None, joined_to=None, review_status=None, page=1, page_size=50, ids_only=False):
        if page < 1 or not 1 <= page_size <= 1000:
            raise ValueError("invalid pagination")
        clauses = [
            "m.project_id=%s",
            "COALESCE(m.payload->>'_dataset_delete_claim','')=''",
            "COALESCE(m.payload->>'_material_batch_delete_claim','')=''",
            "COALESCE((m.payload->>'deleted')::boolean,false)=false",
            "COALESCE(m.payload->>'deleted_at','')=''",
        ]
        params: list[Any] = [self.project_id]
        if query:
            clauses.append("(m.filename ILIKE %s OR m.id ILIKE %s OR COALESCE(m.payload->>'name','') ILIKE %s)")
            params.extend([f"%{query}%"] * 3)
        categories = self._ids(category_ids)
        if categories:
            clauses.append(
                f"EXISTS (SELECT 1 FROM {SCHEMA}.negative_pool_link l WHERE l.project_id=m.project_id "
                "AND l.material_id=m.id AND l.category_id = ANY(%s))"
            )
            params.append(categories)
        label_values = self._ids(labels)
        if label_values:
            clauses.append(
                f"EXISTS (SELECT 1 FROM {SCHEMA}.material_label ml WHERE ml.project_id=m.project_id "
                "AND ml.material_id=m.id AND ml.label_code = ANY(%s))"
            )
            params.append(label_values)
        if joined_days is not None:
            if joined_days not in (7, 30):
                raise ValueError("joined_days must be 7 or 30")
            joined_from = (datetime.now(timezone.utc) - timedelta(days=joined_days)).isoformat()
        for value, operator in ((joined_from, ">="), (joined_to, "<=")):
            if value:
                parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                bound_operator = operator
                if operator == "<=" and len(str(value)) == 10:
                    parsed += timedelta(days=1)
                    bound_operator = "<"
                clauses.append("n.joined_at " + bound_operator + " %s")
                params.append(parsed.astimezone(timezone.utc).isoformat())
        review_sql = (
            "CASE WHEN COALESCE((m.payload->>'annotation_needs_review')::int,0)<>0 "
            "OR COALESCE((m.payload->>'external_annotation_needs_review')::int,0)<>0 "
            "OR COALESCE((m.payload->>'needs_review')::int,0)<>0 THEN 'stale' "
            "ELSE COALESCE(m.payload->>'annotation_state', m.payload->>'annotation_status', "
            "CASE WHEN m.annotated<>0 THEN 'annotated' ELSE 'unannotated' END) END"
        )
        if review_status:
            clauses.append(review_sql + " = %s")
            params.append(review_status)
        base = (
            f" FROM {SCHEMA}.negative_pool_member n JOIN {SCHEMA}.material m "
            "ON m.project_id=n.project_id AND m.id=n.material_id WHERE " + " AND ".join(clauses)
        )
        if algorithm_id:
            base += (
                f" AND EXISTS (SELECT 1 FROM {SCHEMA}.negative_pool_algorithm_member am "
                "WHERE am.project_id=m.project_id AND am.material_id=m.id AND am.algorithm_id=%s)"
            )
            params.append(str(algorithm_id))
        with closing(self._connect()) as connection, connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) AS total" + base, params)
            total = int(cursor.fetchone()["total"] or 0)
            if ids_only:
                if total > 50000:
                    raise ValueError("selection exceeds 50000; narrow filters")
                cursor.execute("SELECT m.id" + base + " ORDER BY n.joined_at DESC, m.id", params)
                return {"items": [str(row["id"]) for row in cursor.fetchall()], "total": total, "limit": 50000}
            cursor.execute(
                "SELECT m.*, n.joined_at, " + review_sql + " AS pool_review_status" + base
                + " ORDER BY n.joined_at DESC, m.id LIMIT %s OFFSET %s",
                [*params, page_size, (page - 1) * page_size],
            )
            page_rows = cursor.fetchall()
            page_ids = [str(row["id"]) for row in page_rows]
            links: dict[str, list[dict[str, Any]]] = {}
            if page_ids:
                cursor.execute(
                    f"SELECT l.material_id, c.id, c.name, c.enabled FROM {SCHEMA}.negative_pool_link l "
                    f"JOIN {SCHEMA}.negative_pool_category c ON c.project_id=l.project_id AND c.id=l.category_id "
                    "WHERE l.project_id=%s AND l.material_id = ANY(%s)",
                    (self.project_id, page_ids),
                )
                for row in cursor.fetchall():
                    links.setdefault(str(row["material_id"]), []).append(
                        {"id": row["id"], "name": row["name"], "enabled": row["enabled"]}
                    )
        items = []
        for row in page_rows:
            item = material_from_postgres(row)
            item["negative_pool"] = {
                "joined_at": row["joined_at"], "categories": links.get(str(row["id"]), []),
                "review_status": row["pool_review_status"], "training_usage": "unknown",
                "algorithm_id": str(algorithm_id), "qualification": "pending_confirmation",
            }
            items.append(item)
        return {"items": items, "total": total, "page": page, "page_size": page_size,
                "total_pages": max(1, (total + page_size - 1) // page_size)}
