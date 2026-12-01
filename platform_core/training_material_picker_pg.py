"""PostgreSQL page engine for the training material picker.

The SQLite page engine attaches the annotation database and the task usage
index; PostgreSQL reads the same authority tables in one REPEATABLE READ
snapshot instead. The returned mapping matches ``_gt_material_filter_page`` so
the endpoint can keep its response contract.
"""
from __future__ import annotations

from contextlib import closing
from typing import Any, Iterable, Mapping, Sequence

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
    sort_order: str = "newest",
    filters: Mapping[str, Any] | None = None,
    count_mode: str = "exact",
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
    include_ids = _normalize(body.get("image_ids") or ())
    usage_include = body.get("usage_image_ids")
    if usage_include is not None:
        include_ids = _normalize(list(include_ids) + list(usage_include))
        if not include_ids:
            return {
                "items": [], "total": 0, "has_next": False,
                "material_revision": repository.current_revision(),
                "annotation_revision": annotations.current_revision(),
                "negative_confirmation_revision": annotations.task_negative_confirmation_revision(),
                "negative_pool_revision": "0",
            }
    if include_ids:
        clauses.append("m.id = ANY(%s)")
        params.append(include_ids)
    excluded = _normalize(body.get("usage_excluded_image_ids") or ())
    exclusion = body.get("__usage_sql_exclusion")
    if exclusion and usage_include is None:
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
    if body.get("negative_pool_only") or categories:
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
        if algorithm_id:
            clauses.append(
                f"EXISTS (SELECT 1 FROM {SCHEMA}.negative_pool_algorithm_member am "
                "WHERE am.project_id=m.project_id AND am.material_id=m.id AND am.algorithm_id=%s)"
            )
            params.append(algorithm_id)

    direction = "DESC" if descending else "ASC"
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
    return {
        "items": [material_from_postgres(row) for row in visible],
        "total": total,
        "has_next": len(rows) > bounded,
        "material_revision": repository.current_revision(),
        "annotation_revision": annotation_revision,
        "negative_confirmation_revision": confirmation_revision,
        "negative_pool_revision": pool_revision,
    }
