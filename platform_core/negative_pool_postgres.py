"""PostgreSQL owner for the negative pool (U3-B/C slice).

Mirrors the SQLite NegativePool core: project-scoped members, categories, links,
algorithm membership and a revision counter in ``w3_material_gt.store_revision``.
Operation receipts, ZIP folder association and empty-GT admission remain on the
SQLite owner and are rejected explicitly here until ported.
"""
from __future__ import annotations

import uuid
from contextlib import closing
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping, Sequence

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

    def members(
        self, image_ids: Iterable[str], *, action: str = "add", category_ids: Sequence[str] = (),
        categories_only: bool = False, algorithm_id: str = "", report_counts: bool = False,
        require_empty_gt: bool = False, expected_revision: str | None = None,
        operation_id: str | None = None, project_id: str | None = None,
        operation_kind: str | None = None, zip_folder: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        if require_empty_gt or zip_folder or expected_revision is not None or operation_id is not None or operation_kind:
            raise NegativePoolPostgresUnsupported(
                "PostgreSQL negative pool does not implement operation receipts, ZIP association or empty-GT admission yet"
            )
        if type(report_counts) is not bool or type(categories_only) is not bool:
            raise ValueError("report_counts/categories_only must be boolean")
        ids, categories = self._ids(image_ids), self._ids(category_ids)
        if action not in ("add", "remove", "set") or (action == "set" and not categories_only):
            raise ValueError("invalid action")
        with closing(self._connect()) as connection, connection.cursor() as cursor:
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
            if categories_only:
                cursor.execute(
                    f"SELECT COUNT(*) AS total FROM {SCHEMA}.negative_pool_member "
                    "WHERE project_id=%s AND material_id = ANY(%s)",
                    (self.project_id, ids),
                )
                if int(cursor.fetchone()["total"] or 0) != len(ids):
                    raise ValueError("material is not in negative pool")
            if not categories_only:
                if action == "remove" and algorithm_id:
                    cursor.execute(
                        f"DELETE FROM {SCHEMA}.negative_pool_algorithm_member "
                        "WHERE project_id=%s AND algorithm_id=%s AND material_id = ANY(%s)",
                        (self.project_id, str(algorithm_id), ids),
                    )
                    removed = int(cursor.rowcount or 0)
                    self._bump(cursor, self.project_id)
                    connection.commit()
                    return {"affected": removed, "already_absent": len(ids) - removed, "algorithm_id": str(algorithm_id), **({"removed": removed} if report_counts else {})}
                if action == "remove":
                    cursor.execute(
                        f"SELECT 1 FROM {SCHEMA}.negative_pool_algorithm_member "
                        "WHERE project_id=%s AND material_id = ANY(%s) LIMIT 1",
                        (self.project_id, ids),
                    )
                    if cursor.fetchone() is not None:
                        raise ValueError("历史算法关联仍存在，无法移出公共池。可调整分类，历史记录已保留。")
                    cursor.execute(
                        f"DELETE FROM {SCHEMA}.negative_pool_member WHERE project_id=%s AND material_id = ANY(%s)",
                        (self.project_id, ids),
                    )
                    removed = int(cursor.rowcount or 0)
                    self._bump(cursor, self.project_id)
                    connection.commit()
                    return {"affected": len(ids), **({"removed": removed, "already_absent": len(ids) - removed} if report_counts else {})}
                now = datetime.now(timezone.utc).isoformat()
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
            self._bump(cursor, self.project_id)
            connection.commit()
        result = {"affected": len(ids)}
        if report_counts and not categories_only:
            result.update(added=len(ids) - existing, already_present=existing)
        return result
