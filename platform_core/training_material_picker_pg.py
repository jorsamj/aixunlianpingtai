"""PostgreSQL page engine for the training material picker.

The SQLite page engine attaches the annotation database and the task usage
index; PostgreSQL reads the same authority tables in one REPEATABLE READ
snapshot instead. The returned mapping matches ``_gt_material_filter_page`` so
the endpoint can keep its response contract.
"""
from __future__ import annotations

import hashlib
import json
import threading
from contextlib import closing
from typing import Any, Iterable, Mapping, Sequence

#: Endpoints verified end-to-end against a real admitted PostgreSQL project.
#: An endpoint stays False until its HTTP contract exists; the cutover gate
#: requires every value to be True.
PICKER_PG_CAPABILITIES = {
    "page": True,
    "ids": True,
    "role_page": True,
    "selection_summary": True,
    "selection_reference": True,
    "selection_membership": True,
    "zip_sources": True,
    "zip_preview": True,
    "negative_preview": True,
    "review_negative": True,
    "review_scopes": True,
    "review_scope_plans": True,
    "zip_freeze": True,
    "compatibility": True,
}

SCHEMA = "w3_material_gt"


def _normalize(values: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(str(value).strip() for value in values if str(value or "").strip()))


def picker_page(
    repository,
    annotations,
    *,
    limit: int,
    page: int | None = None,
    cursor: str | None = None,
    query: str = "",
    labels: Sequence[str] = (),
    require_ground_truth: bool = False,
    exclude_pool_identities: bool = False,
    sort_order: str = "newest",
    filters: Mapping[str, Any] | None = None,
    count_mode: str = "exact",
    include_payload: bool = False,
) -> dict[str, Any]:
    from .material_repository import material_from_postgres

    body = dict(filters or {})
    project_id = str(getattr(repository, "project_id", "") or "")
    dsn = str(getattr(repository, "dsn", "") or "")
    if not project_id or not dsn:
        raise ValueError("the PostgreSQL picker page requires an admitted material owner")
    bounded = max(1, min(50000, int(limit)))
    if page is not None and cursor:
        raise ValueError("page and cursor cannot be used together")
    descending = str(sort_order or "newest") == "newest"

    clauses = ["m.project_id=%s", "m.processing_status='processed'"]
    params: list[Any] = [project_id]
    term = str(query or "").strip()
    if term:
        clauses.append("m.filename ILIKE %s")
        params.append(f"%{term}%")
    sources = _normalize(body.get("storage_source_ids") or ())
    if sources:
        clauses.append("m.storage_source_id = ANY(%s)")
        params.append(sources)
    created_from = str(body.get("created_from") or "").strip()
    if created_from:
        clauses.append("m.created_at >= %s")
        params.append(created_from)
    created_to = str(body.get("created_to") or "").strip()
    if created_to:
        clauses.append("m.created_at < %s")
        params.append(created_to)

    selected_labels = _normalize(labels)
    label_mode = str(body.get("label_mode") or "any")
    if label_mode not in {"any", "all"}:
        raise ValueError("invalid label_mode")
    gt_exists = (
        f"EXISTS (SELECT 1 FROM {SCHEMA}.annotation_label_reference gt "
        "WHERE gt.project_id=m.project_id AND gt.image_id=m.id "
        "AND gt.annotation_state='annotated' AND gt.box_count>0"
    )
    if selected_labels and label_mode == "all":
        for code in selected_labels:
            clauses.append(gt_exists + " AND gt.label_code=%s)")
            params.append(code)
    elif selected_labels:
        clauses.append(gt_exists + " AND gt.label_code = ANY(%s))")
        params.append(selected_labels)
    elif require_ground_truth:
        clauses.append(
            f"EXISTS (SELECT 1 FROM {SCHEMA}.annotation_label_reference gt "
            "WHERE gt.project_id=m.project_id AND gt.image_id=m.id AND ("
            "(gt.annotation_state='annotated' AND gt.box_count>0) OR "
            "(gt.annotation_state='confirmed_empty' AND gt.scope_ref=1)))"
        )
    if exclude_pool_identities:
        # Same contract as the SQLite page: a Test/evaluation cohort never offers
        # a pool member (by identity, even without a digest) or a material whose
        # non-empty content digest matches one. Train browsing keeps them visible.
        clauses.append(
            f"NOT EXISTS (SELECT 1 FROM {SCHEMA}.negative_pool_member npm "
            "WHERE npm.project_id=m.project_id AND npm.material_id=m.id)"
        )
        clauses.append(
            f"NOT EXISTS (SELECT 1 FROM {SCHEMA}.negative_pool_member npm "
            f"JOIN {SCHEMA}.material pm ON pm.project_id=m.project_id AND pm.id=npm.material_id "
            "WHERE npm.project_id=m.project_id AND pm.content_sha256<>'' "
            "AND pm.content_sha256=m.content_sha256)"
        )
    state = str(body.get("annotation_state") or "").strip()
    if state:
        clauses.append(
            f"COALESCE((SELECT a.annotation_state FROM {SCHEMA}.annotation a "
            "WHERE a.project_id=m.project_id AND a.image_id=m.id),'unannotated')=%s"
        )
        params.append(state)
    dataset = str(body.get("dataset_id") or "").strip()
    if dataset:
        if dataset == "default":
            clauses.append(
                "COALESCE(m.payload->>'dataset_id','default') IN ('default','','0','0.0')"
            )
        else:
            clauses.append("COALESCE(m.payload->>'dataset_id','default')=%s")
            params.append(dataset)
    split = str(body.get("split") or "").strip()
    if split:
        clauses.append("COALESCE(m.payload->>'split','unassigned')=%s")
        params.append(split)
    quality = str(body.get("quality_status") or "").strip()
    if quality == "pending_decision":
        clauses.append("m.processing_status IN ('unprocessed','pending_decision')")
    elif quality == "processed":
        clauses.append("m.processing_status='processed'")
    elif quality == "issue":
        clauses.append("m.payload->>'quality_status'='issue'")
    batch = str(body.get("source_batch_id") or "").strip()
    if batch:
        batch_ids = _normalize(body.get("source_batch_image_ids") or ())
        if batch_ids:
            clauses.append("(m.payload->>'import_batch_id'=%s OR m.id = ANY(%s))")
            params.extend([batch, batch_ids])
        else:
            clauses.append("m.payload->>'import_batch_id'=%s")
            params.append(batch)
    if body.get("image_ids") is not None:
        # Caller-owned selection scope. An empty list means "no material", not
        # "every material"; it stays an independent AND clause like SQLite.
        clauses.append("m.id = ANY(%s)")
        params.append(_normalize(body.get("image_ids") or ()))
    if body.get("usage_image_ids") is not None:
        # Training-history eligibility is its own AND clause. It must never be
        # unioned with the caller's image_ids (that would widen the selection).
        clauses.append("m.id = ANY(%s)")
        params.append(_normalize(body.get("usage_image_ids") or ()))
    excluded = _normalize(body.get("usage_excluded_image_ids") or ())
    exclusion = body.get("__usage_sql_exclusion")
    if exclusion and body.get("usage_image_ids") is None:
        # The SQLite engine expresses training-history exclusion as an attached
        # token anti-join. PostgreSQL has no attachment: resolve the same pool
        # through the existing usage index and filter by identity.
        from .training_material_picker_api import _cached_usage_pool

        facts = _cached_usage_pool(
            str(repository.project_path),
            str(exclusion.get("path") or ""),
            repository.current_revision(),
            str(exclusion.get("algorithm_id") or ""),
            str(exclusion.get("revision") or ""),
            str(exclusion.get("role") or "train"),
            bool(exclusion.get("include_train_history")),
        )
        excluded = _normalize(list(excluded) + list(facts.get("excluded_image_ids") or ()))
    if excluded:
        clauses.append("m.id <> ALL(%s)")
        params.append(excluded)

    categories = _normalize(body.get("negative_category_ids") or ())
    algorithm_id = str(body.get("algorithm_asset_id") or "").strip()
    pool_scope = str(body.get("negative_pool_scope") or "").strip()
    if pool_scope and pool_scope not in {"project", "algorithm"}:
        raise ValueError("负样本池来源无效，只能是项目公共池或历史算法池")
    if body.get("negative_pool_only") or categories or pool_scope:
        if not pool_scope:
            pool_scope = "project"
        clauses.append(
            f"EXISTS (SELECT 1 FROM {SCHEMA}.negative_pool_member n "
            "WHERE n.project_id=m.project_id AND n.material_id=m.id)"
        )
        if categories:
            clauses.append(
                f"EXISTS (SELECT 1 FROM {SCHEMA}.negative_pool_link l "
                "WHERE l.project_id=m.project_id AND l.material_id=m.id AND l.category_id = ANY(%s))"
            )
            params.append(categories)
        if pool_scope == "project":
            # Legacy members that still keep current formal GT are conflicts,
            # never legal background selections. They stay visible in pool
            # management and disappear here only after the explicit transfer.
            clauses.append("COALESCE(m.payload->>'annotation_state','') <> 'annotated'")
            clauses.append("COALESCE(jsonb_array_length(m.payload->'labels'),0)=0")
        elif algorithm_id:
            clauses.append(
                f"EXISTS (SELECT 1 FROM {SCHEMA}.negative_pool_algorithm_member am "
                "WHERE am.project_id=m.project_id AND am.material_id=m.id AND am.algorithm_id=%s)"
            )
            params.append(algorithm_id)

    cursor_created = cursor_id = None
    if cursor:
        from .material_repository import _decode_cursor

        cursor_created, cursor_id = _decode_cursor(cursor)
    direction = "DESC" if descending else "ASC"
    if cursor_created is not None:
        operator = "<" if descending else ">"
        clauses.append(
            f"(m.created_at {operator} %s OR (m.created_at = %s AND m.id {operator} %s))"
        )
        params.extend([cursor_created, cursor_created, cursor_id])
    order = f"ORDER BY m.created_at {direction}, m.id {direction}"
    where = " WHERE " + " AND ".join(clauses)
    import psycopg
    from psycopg.rows import dict_row

    with closing(psycopg.connect(dsn, row_factory=dict_row)) as connection:
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        with connection.cursor() as db:
            db.execute(
                f"SELECT revision FROM {SCHEMA}.store_revision WHERE project_id=%s AND store='annotations'",
                (project_id,),
            )
            annotation_row = db.fetchone()
            annotation_revision = int(annotation_row["revision"] or 0) if annotation_row else 0
            db.execute(
                f"SELECT COUNT(*) AS total FROM {SCHEMA}.task_negative_confirmation WHERE project_id=%s",
                (project_id,),
            )
            confirmation_revision = int(db.fetchone()["total"] or 0)
            db.execute(
                f"SELECT revision FROM {SCHEMA}.store_revision WHERE project_id=%s AND store='negative_pool'",
                (project_id,),
            )
            pool_row = db.fetchone()
            pool_revision = str(int(pool_row["revision"] or 0)) if pool_row else "0"
            total = None
            if count_mode == "exact":
                db.execute(f"SELECT COUNT(*) AS total FROM {SCHEMA}.material m" + where, params)
                total = int(db.fetchone()["total"] or 0)
            offset = 0
            if page is not None and page > 1:
                offset = (int(page) - 1) * bounded
            db.execute(
                f"SELECT * FROM {SCHEMA}.material m" + where + " " + order
                + " LIMIT %s OFFSET %s",
                [*params, bounded + 1, offset],
            )
            rows = db.fetchall()
        connection.commit()
    visible = rows[:bounded]
    next_cursor = None
    if len(rows) > bounded and visible:
        from .material_repository import _encode_cursor

        last = visible[-1]
        next_cursor = _encode_cursor(str(last["created_at"]), str(last["id"]))
    items = (
        [material_from_postgres(row) for row in visible]
        if include_payload else [str(row["id"]) for row in visible]
    )
    return {
        "items": items,
        "next_cursor": next_cursor,
        "total": total,
        "has_next": len(rows) > bounded,
        "material_revision": repository.current_revision(),
        "annotation_revision": annotation_revision,
        "negative_confirmation_revision": confirmation_revision,
        "negative_pool_revision": pool_revision,
    }


def selection_summary(repository, annotations, image_ids, *, include_pool_totals: bool = True) -> dict[str, Any]:
    """Same selection summary contract as the SQLite page, over PostgreSQL."""
    from .training_material_picker_api import _validated_positive_training_label_codes

    start_material_revision = repository.current_revision()
    start_annotation_revision = annotations.current_revision()
    ids = _normalize(image_ids)
    project_id = str(getattr(repository, "project_id", "") or "")
    dsn = str(getattr(repository, "dsn", "") or "")
    import psycopg
    from psycopg.rows import dict_row

    with closing(psycopg.connect(dsn, row_factory=dict_row)) as connection:
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        with connection.cursor() as db:
            db.execute(
                f"SELECT COUNT(m.id) AS matched_count, "
                "COALESCE(SUM(CASE WHEN m.processing_status='processed' THEN 1 ELSE 0 END),0) AS selectable_count, "
                "COALESCE(SUM(CASE WHEN m.processing_status='processed' THEN m.size_bytes ELSE 0 END),0) AS selectable_size_bytes "
                "FROM unnest(%s::text[]) AS r(id) "
                f"LEFT JOIN {SCHEMA}.material m ON m.project_id=%s AND m.id=r.id",
                (ids, project_id),
            )
            row = db.fetchone()
            db.execute(
                f"SELECT m.id, m.size_bytes FROM unnest(%s::text[]) AS r(id) "
                f"JOIN {SCHEMA}.material m ON m.project_id=%s AND m.id=r.id "
                "WHERE m.processing_status='processed' ORDER BY m.id",
                (ids, project_id),
            )
            processed_rows = db.fetchall()
            db.execute(
                f"SELECT r.id FROM unnest(%s::text[]) AS r(id) "
                f"LEFT JOIN {SCHEMA}.material m ON m.project_id=%s AND m.id=r.id "
                "WHERE m.id IS NULL ORDER BY r.id",
                (ids, project_id),
            )
            missing_ids = [str(item["id"]) for item in db.fetchall()]
        connection.commit()
    processed_ids = [str(item["id"]) for item in processed_rows]
    size_by_id = {str(item["id"]): max(0, int(item["size_bytes"] or 0)) for item in processed_rows}
    truth = annotations.training_ground_truth_summary(processed_ids)
    eligible_ids = set(str(value) for value in truth["eligible_ids"])
    selectable_count = int(row["selectable_count"] or 0)
    label_counts = dict(truth["label_counts"])
    positive_label_codes = _validated_positive_training_label_codes(
        repository, annotations, processed_ids, list(label_counts),
    )
    selectable_total = eligible_total = None
    if include_pool_totals:
        # Whole-project pool totals are a SQLite-side cache in the legacy page.
        # PostgreSQL reports them as unknown rather than fabricating a count from
        # a different predicate; the caller distinguishes None from zero.
        selectable_total = eligible_total = None
    if (repository.current_revision(), annotations.current_revision()) != (
            start_material_revision, start_annotation_revision) or int(truth["revision"]) != start_annotation_revision:
        raise ValueError("素材或正式标注在汇总期间已变化，请重新读取")
    return {
        "requested_count": len(ids),
        "matched_count": int(row["matched_count"] or 0),
        "missing_image_ids": missing_ids,
        "selectable_count": selectable_count,
        "eligible_count": len(eligible_ids),
        "pending_annotation_count": max(0, selectable_count - len(eligible_ids)),
        "box_count": int(truth["box_count"] or 0),
        "size_bytes": sum(size_by_id.get(image_id, 0) for image_id in eligible_ids),
        "selectable_size_bytes": int(row["selectable_size_bytes"] or 0),
        "label_codes": list(label_counts),
        "positive_label_codes": positive_label_codes,
        "label_counts": label_counts,
        "selectable_total": selectable_total,
        "eligible_total": eligible_total,
        "pending_annotation_total": (
            max(0, selectable_total - eligible_total)
            if selectable_total is not None and eligible_total is not None else None
        ),
        "annotation_revision": max(int(truth["revision"]), int(start_annotation_revision)),
    }


_ROLE_INDEX_CACHE: dict[tuple, tuple] = {}
_ROLE_INDEX_ORDER: list[tuple] = []
_ROLE_INDEX_LOCK = threading.Lock()
_ROLE_INDEX_LIMIT = 2


def _role_cache_get(key: tuple):
    with _ROLE_INDEX_LOCK:
        entry = _ROLE_INDEX_CACHE.get(key)
        if entry is None:
            return None
        try:
            _ROLE_INDEX_ORDER.remove(key)
        except ValueError:
            pass
        _ROLE_INDEX_ORDER.append(key)
        return entry


def _role_cache_put(key: tuple, value: tuple) -> None:
    with _ROLE_INDEX_LOCK:
        _ROLE_INDEX_CACHE[key] = value
        try:
            _ROLE_INDEX_ORDER.remove(key)
        except ValueError:
            pass
        _ROLE_INDEX_ORDER.append(key)
        while len(_ROLE_INDEX_ORDER) > _ROLE_INDEX_LIMIT:
            stale = _ROLE_INDEX_ORDER.pop(0)
            _ROLE_INDEX_CACHE.pop(stale, None)


def role_page(
    repository, annotations, contract, *, query: str = "", labels: Sequence[str] = (),
    sample_role: str = "", page: int = 1, limit: int = 60, sort_order: str = "oldest",
    filters: Mapping[str, Any] | None = None, include_payload: bool = True,
) -> dict[str, Any]:
    """Exact role page (counts + filtered page) over the PostgreSQL authority."""
    import math

    from .negative_pool import open_negative_pool
    from .training_label_tasks import task_negative_confirmable, training_material_role

    start = (repository.current_revision(), annotations.current_revision())
    body = dict(filters or {})
    pool = open_negative_pool(repository)
    pool_revision = int(pool.revision())
    confirmation_revision = int(annotations.task_negative_confirmation_revision())
    authority_dsn = str(getattr(repository, "dsn", "") or "")
    authority_identity = (
        hashlib.sha256(authority_dsn.encode("utf-8")).hexdigest()
        if authority_dsn else str((getattr(repository, "admission", {}) or {}).get("dsn_sha256") or "")
    )
    cache_key = (
        str(repository.project_path),
        authority_identity,
        hashlib.sha256(json.dumps(contract, sort_keys=True, default=str).encode("utf-8")).hexdigest(),
        str(query or ""), tuple(str(value) for value in (labels or ())),
        json.dumps(body, sort_keys=True, default=str),
        int(start[0]), int(start[1]), pool_revision, confirmation_revision,
    )
    cached = _role_cache_get(cache_key)
    if cached is not None:
        index, counts = cached
    else:
        # Only identity/role/order tuples are retained; payloads are hydrated for
        # the visible window only, so 200k materials do not keep every payload.
        index: list[tuple[str, str, str]] = []
        cursor = None
        while True:
            page_data = picker_page(
                repository, annotations, limit=500, cursor=cursor, query=query,
                exclude_pool_identities=str(body.get('role') or '') == 'test',
                labels=labels, sort_order="oldest", filters=body, count_mode="deferred",
                include_payload=True,
            )
            items = page_data["items"]
            if not items:
                break
            truth = annotations.get_many([item["id"] for item in items])
            for row in items:
                annotation = truth.get(row["id"], {})
                candidate = {
                    **row,
                    "annotation_state": annotation.get("annotation_state", "unannotated"),
                    "boxes": annotation.get("boxes") or [],
                    "annotation_scope": annotation.get("annotation_scope") or [],
                    "annotation_version": int(annotation.get("version") or 0),
                    "annotation_hash": str(annotation.get("content_digest") or ""),
                }
                role = training_material_role(candidate, contract)["role"]
                if role == "pending_review" and task_negative_confirmable(candidate, contract):
                    role = "pending_negative"
                index.append((row["id"], role, str(row.get("created_at") or "")))
            cursor = page_data["next_cursor"]
            if not cursor:
                break
        counts = {name: 0 for name in ("positive", "confirmed_negative", "pending_negative", "pending_review")}
        for _id, role, _created in index:
            counts[role] = counts.get(role, 0) + 1

    visible = [entry for entry in index if not sample_role or entry[1] == sample_role]
    total = len(visible)
    if str(sort_order) == "newest":
        visible = list(reversed(visible))
    page = max(1, int(page))
    limit = max(1, int(limit))
    if total and page > max(1, math.ceil(total / limit)):
        raise ValueError("page exceeds total_pages")
    window = visible[(page - 1) * limit: page * limit]
    window_ids = [entry[0] for entry in window]
    items: list[dict[str, Any]] = []
    if include_payload and window_ids:
        material_by_id = {str(row["id"]): row for row in repository.get_many(window_ids)}
        annotation_by_id = annotations.get_many(window_ids)
        for image_id, role, _created in window:
            material = dict(material_by_id.get(image_id) or {"id": image_id})
            annotation = annotation_by_id.get(image_id, {})
            material.update({
                "annotation_state": annotation.get("annotation_state", "unannotated"),
                "boxes": annotation.get("boxes") or [],
                "annotation_scope": annotation.get("annotation_scope") or [],
                "annotation_version": int(annotation.get("version") or 0),
                "annotation_hash": str(annotation.get("content_digest") or ""),
                "sample_role": role,
            })
            items.append(material)
    elif not include_payload:
        items = [{"id": image_id} for image_id, _role, _created in window]
    revisions = (repository.current_revision(), annotations.current_revision())
    current_pool_revision = int(pool.revision())
    current_confirmation_revision = int(annotations.task_negative_confirmation_revision())
    if (revisions != start or current_pool_revision != pool_revision
            or current_confirmation_revision != confirmation_revision):
        # Never publish an index whose evidence changed while it was built.
        raise ValueError("素材或标注已更新，请重试")
    if cached is None:
        _role_cache_put(cache_key, (index, counts))
    return {
        "items": items,
        "total": total,
        "sample_role_counts": counts,
        "role_counts_complete": True,
        "effective_label_codes": list(contract.get("effective_label_codes") or []),
        "page": page,
        "page_size": limit,
        "limit": limit,
        "next_cursor": None,
        "has_next": page * limit < total,
        "total_pages": max(1, math.ceil(total / limit)) if total else 1,
        "repository_revision": int(start[0]),
        "annotation_revision": int(start[1]),
        "negative_confirmation_revision": confirmation_revision,
        "negative_pool_revision": pool_revision,
    }