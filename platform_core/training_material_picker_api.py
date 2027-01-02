"""Server-owned material paging and summaries for the training picker.

The training UI must never hydrate the whole project material pool in the browser.
Metadata comes from MaterialRepository cursor paging, selected-material facts are
aggregated inside SQLite, and thumbnails are created lazily on demand.
"""
from __future__ import annotations

from .performance_diagnostics import connect_sqlite, observe_connection, observe_duration, measure, stage, count

import hashlib
import json
import math
import os
import sqlite3
import tempfile
import threading
import uuid
from time import perf_counter
from collections import OrderedDict
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from filelock import FileLock
from PIL import Image, ImageOps, UnidentifiedImageError
from starlette.requests import Request

from .annotation_repository import AnnotationRepository, open_annotation_repository
from .negative_pool import NegativePool, open_negative_pool
from .material_repository import (
    MaterialRepository,
    open_material_repository,
    DATASET_DELETE_CLAIM_FIELD,
    MATERIAL_BATCH_DELETE_CLAIM_FIELD,
    _deferred_material_page_sql,
    decode_material_cursor,
    encode_material_cursor,
)
from .storage.errors import StorageError
from .storage.manager import StorageManager
from .training_scope_review_plans import TrainingScopeReviewPlans
from .training_compatibility import (
    compatibility_page,
    evaluate_training_compatibility_projection,
    resolve_training_compatibility_selection,
)

# Keep the visual page intentionally smaller than the old 120-card page. The
# picker now renders larger previews and only loads thumbnails close to the
# viewport, so 60 rows gives a substantially faster first interaction without
# changing the meaning of "select all filtered".
DEFAULT_PAGE_SIZE = 60
MAX_PAGE_SIZE = 120
MAX_SELECTION_SUMMARY_IDS = 50000
BULK_SELECTION_SCAN_SIZE = 500
# Picker cards are intentionally larger now. 192 px keeps the preview sharp
# enough while avoiding the decode/cache cost of full-size source images.
DEFAULT_THUMBNAIL_SIZE = 192
ALLOWED_THUMBNAIL_SIZES = {160, 192, 224, 256, 320, 384}
_GT_FILTER_COUNTS_LOCK = threading.Lock()
_GT_FILTER_COUNTS: OrderedDict[tuple, int] = OrderedDict()
_GT_FILTER_COUNTS_LIMIT = 128


def _safe_project_path(data_dir: Path, project_id: str) -> Path:
    projects = (data_dir / "projects").resolve()
    project = (projects / str(project_id)).resolve()
    if project.parent != projects:
        raise ValueError("project id must be one safe path component")
    return project


def _public_picker_material(project_id: str, row: dict, annotation: dict) -> dict:
    image_id = str(row.get("id") or "")
    encoded = quote(image_id, safe="")
    annotation_state = str(annotation.get("annotation_state") or "unannotated")
    boxes = [dict(box) for box in (annotation.get("boxes") or [])] if annotation_state == "annotated" else []
    labels = sorted({
        str(box.get("label") or box.get("code") or "").strip()
        for box in boxes
        if str(box.get("label") or box.get("code") or "").strip()
    })
    source_hash = str(row.get("content_sha256") or "").strip().lower()
    annotation_source_hash = str(row.get("annotation_source_content_sha256") or "").strip().lower()
    annotation_issue = (
        "material_unavailable" if row.get("source_available") is False
        else "stale_ground_truth" if source_hash and annotation_source_hash and source_hash != annotation_source_hash
        else "annotation_needs_review" if any(row.get(key) for key in (
            "annotation_needs_review", "external_annotation_needs_review", "needs_review"))
        else "invalid_annotation" if (annotation_state == "annotated" and not boxes)
        or (annotation_state == "confirmed_empty" and annotation.get("boxes"))
        else ""
    )
    return {
        "id": image_id,
        "image_id": image_id,
        "filename": str(row.get("filename") or image_id),
        "storage_source_id": str(row.get("storage_source_id") or "default_local"),
        "created_at": str(row.get("created_at") or ""),
        "width": max(0, int(row.get("width") or 0)),
        "height": max(0, int(row.get("height") or 0)),
        "labels": labels,
        "annotated": annotation_state in {"annotated", "confirmed_empty"},
        "box_count": len(boxes),
        "boxes": boxes[:12],
        "boxes_preview_only": True,
        "boxes_truncated": len(boxes) > 12,
        "processing_status": str(row.get("processing_status") or ""),
        "annotation_state": annotation_state,
        "annotation_issue_type": annotation_issue,
        "training_state": (
            "trainable"
            if annotation_state in {"annotated", "confirmed_empty"}
            else "pending_annotation"
        ),
        "source_available": row.get("source_available") is not False,
        "size_bytes": max(0, int(row.get("size_bytes") or 0)),
        "thumbnail_url": f"/api/v62/projects/{quote(str(project_id), safe='')}/training-materials/{encoded}/thumbnail?size={DEFAULT_THUMBNAIL_SIZE}",
        "content_url": f"/api/v61/projects/{quote(str(project_id), safe='')}/materials/{encoded}/content",
    }


def _normalize_selection_ids(values: object) -> list[str]:
    if not isinstance(values, list):
        raise ValueError("image_ids must be a list")
    ids = list(dict.fromkeys(str(value or "").strip() for value in values if str(value or "").strip()))
    if len(ids) > MAX_SELECTION_SUMMARY_IDS:
        raise ValueError(f"image_ids must not exceed {MAX_SELECTION_SUMMARY_IDS}")
    return ids


def _normalize_labels(values: object) -> tuple[str, ...]:
    if values is None:
        return ()
    if not isinstance(values, list):
        raise ValueError("labels must be a list")
    return tuple(dict.fromkeys(str(value or "").strip() for value in values if str(value or "").strip()))


@lru_cache(maxsize=4)
@stage("usage_pool_build")
def _cached_usage_pool(project_path, task_path, material_revision, algorithm_id, usage_revision, role, exclude_used):
    from .training_material_usage import TrainingMaterialUsage
    repository = open_material_repository(Path(project_path))
    usage = TrainingMaterialUsage(task_path)
    # Stream only relation identities. Never hydrate a second whole material pool.
    fields = ("group_id","video_task_id","source_group_id","near_duplicate_group_id","sequence_group_id",
              "camera_session_id","capture_session_id","camera_id","session_id","stored_name","stored_path","path",
              "source_root_id","derived_from_image_id")
    columns = ",".join("json_extract(payload_json, '$."+field+"') AS "+field for field in fields)
    combined = {"revision":usage_revision,"coverage":"unknown","by_image_id":{},"excluded_image_ids":[],"unknown_image_ids":[],"state_ids":{"unknown":[],"unused":[]}}
    with closing(observe_connection(connect_sqlite(repository.path, timeout=30))) as db:
        db.row_factory=sqlite3.Row
        cursor=db.execute("SELECT id,content_sha256,"+columns+" FROM materials WHERE processing_status='processed'")
        while True:
            rows=cursor.fetchmany(500)
            if not rows: break
            result=usage.query_filter(repository.project_path.name,algorithm_id,[dict(r) for r in rows],exclude_used=exclude_used,role=role)
            combined["coverage"]=result["coverage"]
            for image_id,fact in result["by_image_id"].items():
                if not fact.get("history_details") and fact["state"] in {"unknown","unused"}:
                    combined["state_ids"][fact["state"]].append(image_id)
                else: combined["by_image_id"][image_id]=fact
            combined["excluded_image_ids"].extend(result["excluded_image_ids"])
            combined["unknown_image_ids"].extend(result["unknown_image_ids"])
    if repository.current_revision()!=material_revision or usage.read_revision()!=usage_revision:
        raise ValueError("素材或历史证据已更新，请重试")
    return combined




def _indexed_usage_state_shortcut(task_path, project_id, algorithm_id, revision, state, scope):
    """Resolve only provable empty history states; never infer complete coverage.

    A healthy token index with no project records cannot match any material.
    Also, 'unused' is impossible while coverage is unknown, even when there
    are recorded candidates. All uncertain or legacy schemas retain the
    authoritative full-pool query_filter fallback.
    """
    from .training_material_usage import TrainingMaterialUsage
    if not task_path.is_file():
        return None
    usage = TrainingMaterialUsage(task_path)
    with closing(usage._connect()) as db:
        db.execute("BEGIN")
        required = {"training_usage_tokens", "training_material_usage",
                    "training_usage_coverage", "training_usage_meta", "training_usage_token_schema"}
        found = {row[0] for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'training_%'")}
        if not required.issubset(found):
            return None
        if not db.execute("SELECT 1 FROM training_usage_token_schema WHERE version=1").fetchone():
            return None
        row = db.execute("SELECT revision FROM training_usage_meta WHERE id=1").fetchone()
        if row is None:
            return None
        if str(row[0]) != str(revision):
            raise ValueError("训练历史已更新，请重试素材查询")
        coverage = db.execute(
            "SELECT complete FROM training_usage_coverage WHERE project_id=? AND algorithm_id=?",
            (project_id, algorithm_id),
        ).fetchone()
        complete = bool(coverage and coverage[0])
        if state == "unused" and not complete:
            return ("none", "unknown")
        if state == "unknown" and complete:
            return ("none", "complete")
        if db.execute("SELECT 1 FROM training_usage_tokens WHERE project_id=? LIMIT 1",
                      (project_id,)).fetchone():
            # 'unknown'/'unused' are exactly the images without any token
            # matching this algorithm when the coverage truth is pinned.
            # Keep all nonempty-history role/scope states on their own path.
            if not scope and state in {"unknown", "unused"}:
                return ("unmatched", "complete" if complete else "unknown")
            return None
        # A tokenless but nonempty usage projection could be corrupt; do not
        # reinterpret its history as a safe unused selection.
        if db.execute("SELECT 1 FROM training_material_usage WHERE project_id=? LIMIT 1",
                      (project_id,)).fetchone():
            return None
        if scope:
            return ("none", "complete" if complete else "unknown")
        all_state = "unused" if complete else "unknown"
        return ("all" if state == all_state else "none", "complete" if complete else "unknown")

@stage("training.usage_filters")
def _usage_filters(repository, filters):
    from .training_material_usage import TrainingMaterialUsage
    body = dict(filters or {})
    body.pop('__usage_sql_exclusion', None)
    state = str(body.get("usage_state") or "")
    if state and state not in {"used", "possible", "selected", "unused", "unknown", "eval_only", "test_reserved"}:
        raise ValueError("invalid usage_state")
    scope = str(body.get("history_scope") or "")
    if scope not in {"", "current_only", "other_only"}: raise ValueError("invalid history_scope")
    algorithm_id = str(body.get("algorithm_asset_id") or "")
    task_path = repository.project_path.parent.parent / "task_runtime" / "tasks.sqlite3"
    policy = str(body.get("history_policy") or "new_for_algorithm")
    if policy not in {"new_for_algorithm", "include_history"}: raise ValueError("invalid history_policy")
    usage_revision = TrainingMaterialUsage(task_path).read_revision()
    browse_only = body.pop("browse_only", False) is True
    if not state and not scope and browse_only:
        return body, {"revision":usage_revision,"coverage":"unknown","by_image_id":{},"excluded_image_ids":[],"unknown_image_ids":[]}
    if not state and not scope:
        # Default first-page/count/bulk operations must not hydrate every
        # material and query the Task usage index in 500-row Python batches.
        # Preserve exact derivative/hash/group matching in the indexed SQL
        # anti-join; explicit history-state/scope filters retain the full path.
        usage_index = TrainingMaterialUsage(task_path)
        if usage_index.has_exposed_records(repository.project_path.name, algorithm_id,
                                           role=str(body.get('role') or 'train'),
                                           include_train_history=policy == 'new_for_algorithm'):
            with closing(usage_index._connect()) as task_db:
                has_task_statuses = task_db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='tasks'"
                ).fetchone() is not None
            body['__usage_sql_exclusion'] = {
                'path': str(task_path), 'project_id': repository.project_path.name,
                'algorithm_id': algorithm_id, 'role': str(body.get('role') or 'train'),
                'revision': usage_revision, 'include_train_history': policy == 'new_for_algorithm',
                'has_task_statuses': has_task_statuses,
            }
        return body, {"revision":usage_revision,"coverage":"unknown","by_image_id":{},"excluded_image_ids":[],"unknown_image_ids":[]}
    sql_state_browse = (state in {'used','possible'} and scope in {'','current_only'}
        or state == 'test_reserved' and not scope)
    if ((scope and not state) or (sql_state_browse and str(body.get('role') or 'train')=='train')) and browse_only and task_path.is_file():
        # Scope browsing needs indexed relation existence, not every material's history.
        with closing(TrainingMaterialUsage(task_path)._connect()) as task_db:
            tables={row[0] for row in task_db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            schema_ok='training_usage_token_schema' in tables and task_db.execute('SELECT 1 FROM training_usage_token_schema WHERE version=1').fetchone()
        if schema_ok and {'training_usage_tokens','training_material_usage','training_usage_meta'} <= tables:
            body['__usage_sql_exclusion']={'path':str(task_path),'project_id':repository.project_path.name,
                'algorithm_id':algorithm_id,'role':str(body.get('role') or 'train'),
                'revision':usage_revision,'scope_only':state or scope,'has_task_statuses':'tasks' in tables}
            return body, {"revision":usage_revision,"coverage":"unknown","by_image_id":{},"excluded_image_ids":[],"unknown_image_ids":[]}
    shortcut = _indexed_usage_state_shortcut(task_path, repository.project_path.name,
        algorithm_id, usage_revision, state, scope)
    if shortcut is not None:
        resolution, coverage = shortcut
        count("usage_state_index_shortcuts")
        if resolution == "none":
            body["usage_image_ids"] = []
        elif resolution == "unmatched":
            # Do not enumerate 200k IDs just to express an anti-join. The
            # attached Task token index uses the same source identity rules.
            body["__usage_sql_exclusion"] = {
                "path": str(task_path), "project_id": repository.project_path.name,
                "algorithm_id": algorithm_id, "role": str(body.get("role") or "train"),
                "revision": usage_revision, "scope_only": "history_unmatched",
            }
        else:
            # The old full-pool path replaces caller-supplied usage IDs. When
            # every processed row matches, omit the predicate rather than
            # materializing a 200k-ID JSON array.
            body.pop("usage_image_ids", None)
        return body, {"revision": usage_revision, "coverage": coverage,
            "by_image_id": {}, "excluded_image_ids": [], "unknown_image_ids": [],
            "state_ids": {"unknown": [], "unused": []}}
    count("usage_pool_requests")
    facts = _cached_usage_pool(str(repository.project_path), str(task_path), repository.current_revision(),
        algorithm_id, usage_revision, str(body.get("role") or "train"), policy == "new_for_algorithm")
    excluded=set(facts["excluded_image_ids"])
    if state or scope:
        eligible=[key for key,value in facts["by_image_id"].items() if (not state or value["state"] == state) and (browse_only or not value["excluded"]) and (not scope or (value.get("current_algorithm_trained",False) if scope=="current_only" else value.get("other_algorithm_trained",False) and not value.get("current_algorithm_trained",False)))]
        if state and not scope:
            eligible.extend(i for i in facts.get("state_ids",{}).get(state,[]) if browse_only or i not in excluded)
        body["usage_image_ids"]=eligible
    elif excluded:
        body["usage_excluded_image_ids"]=sorted(excluded)
    return body, facts


@stage("training.page_usage")
def _page_usage_facts(repository, body, rows):
    from .training_material_usage import TrainingMaterialUsage
    path=repository.project_path.parent.parent / "task_runtime" / "tasks.sqlite3"
    return TrainingMaterialUsage(path).query_filter(repository.project_path.name,str(body.get("algorithm_asset_id") or ""),
        rows,exclude_used=body.get("history_policy","new_for_algorithm")=="new_for_algorithm",role=str(body.get("role") or "train"))


def _confirmed_negative_ids(repository, annotations, image_ids, contract):
    """Return the ids whose formal GT is a confirmed negative for this task.

    The qualification truth lives in the label-contract owner so creation,
    freeze and prepare consume exactly the same answer as the picker. Public-pool
    sources additionally require zero current target boxes: a legacy member that
    still carries formal GT is a visible conflict, never a legal background
    sample.
    """
    from .training_label_tasks import confirmed_negative_ids

    return confirmed_negative_ids(
        repository, annotations, image_ids, contract, require_zero_boxes=True,
    )


def _pool_member_ids(repository, image_ids, *, algorithm_id, scope):
    """Return the requested ids that belong to the declared negative-pool source."""
    ids = [str(value) for value in dict.fromkeys(image_ids) if str(value or "").strip()]
    if not ids:
        return set()
    from .negative_pool import open_negative_pool
    return open_negative_pool(repository).scoped_member_ids(
        ids, algorithm_id=str(algorithm_id or ""), scope=scope,
    )


def _restricted_pool_identity(repository, image_ids):
    """Any-scope pool members and content aliases among the requested ids."""
    ids = [str(value) for value in dict.fromkeys(image_ids) if str(value or '').strip()]
    if not ids:
        return {'member_ids': set(), 'alias_ids': set()}
    from .negative_pool import open_negative_pool
    answer = open_negative_pool(repository).restricted_identity(ids)
    return {'member_ids': set(answer.get('member_ids') or ()),
            'alias_ids': set(answer.get('alias_ids') or ())}


def _validate_explicit_selection(repository, annotations, image_ids, payload, *, contract=None):
    """Bounded validation using the original picker GT and history predicates."""
    from .training_material_usage import TrainingMaterialUsage
    if len(image_ids) > 2000:
        raise ValueError('selection validation supports at most 2000 explicit images')
    role = str(payload.get('role') or 'train')
    if role not in {'train', 'test'}:
        raise ValueError('role must be train or test')
    source_scope = _negative_pool_scope(payload)
    if source_scope and role == 'test':
        raise ValueError('负样本池素材仅可用于训练，不能作为测试或独立评测素材')
    if role == 'test':
        # Any pool member, another algorithm's own negatives and re-uploaded
        # content aliases are Train-only even through the ordinary entrance.
        restricted = _restricted_pool_identity(repository, image_ids)
        blocked = restricted['member_ids'] | restricted['alias_ids']
        if blocked:
            raise ValueError('负样本池素材（含同内容别名）仅可用于训练，不能作为测试或独立评测素材')
    if source_scope and contract is None:
        raise ValueError('负样本池来源核验缺少训练标签合同')
    body = {key:payload[key] for key in ('algorithm_asset_id', 'history_policy') if key in payload}
    body.update(role=role, image_ids=image_ids)
    usage_owner = TrainingMaterialUsage(repository.project_path.parent.parent/'task_runtime'/'tasks.sqlite3')
    def revisions():
        return dict(repository_revision=repository.current_revision(), annotation_revision=annotations.current_revision(),
                    usage_revision=usage_owner.read_revision(), negative_pool_revision=open_negative_pool(repository).revision(),
                    negative_confirmation_revision=annotations.task_negative_confirmation_revision())
    before = revisions()
    filters, _ = _usage_filters(repository, {**body, 'browse_only':False})
    candidates = _gt_material_filter_page(repository, annotations, filters=filters, limit=2000,
                                         require_ground_truth=role=='test',
                                         exclude_pool_identities=role=='test')['items']
    facts = _page_usage_facts(repository, body, repository.get_many(image_ids))
    unknown = set(facts['unknown_image_ids'])
    eligible = set(candidates) - set(facts['excluded_image_ids'])
    if role == 'test':
        eligible -= unknown
    if source_scope:
        requested = {str(value) for value in image_ids}
        if _pool_member_ids(repository, image_ids, algorithm_id=payload.get('algorithm_asset_id'), scope=source_scope) != requested:
            raise ValueError('所选负样本不属于指定来源的负样本池，请重新选择')
        eligible &= _confirmed_negative_ids(repository, annotations, image_ids, contract)
    if before != revisions() or facts['revision'] != before['usage_revision']:
        raise ValueError('素材或训练历史已变化，请重新核验选择')
    return dict(requested_count=len(image_ids), eligible_count=len(eligible),
                excluded_count=len(image_ids)-len(eligible), unknown_count=len(unknown), **before)


def _public_usage_fact(fact, algorithm_id=""):
    """Count consumed training tasks for the current algorithm, not the gallery."""
    all_details=fact.get("history_details") or []
    details=[row for row in all_details if not algorithm_id or row["algorithm_id"] == algorithm_id]
    return {**{k:v for k,v in fact.items() if k not in {"history_details","task_ids"}},
        "training_task_count":len({r["task_id"] for r in details if r["role"]=="train" and r["evidence"]>=2}),
        "possible_training_task_count":len({r["task_id"] for r in details if r["role"]=="train" and r["evidence"]==1}),
        "algorithm_ids":sorted({r["algorithm_id"] for r in all_details})}


def _negative_pool_scope(body):
    """Normalize the negative-pool selection source for this request.

    ``project`` is the single public background pool. ``algorithm`` remains a
    read-only compatibility scope for already frozen references; new selections
    default to the public pool even when a legacy client only sends
    ``negative_pool_only`` / category filters.
    """
    scope = str((body or {}).get('negative_pool_scope') or '').strip()
    if scope and scope not in {'project', 'algorithm'}:
        raise ValueError('负样本池来源无效，只能是项目公共池或历史算法池')
    if not scope and ((body or {}).get('negative_pool_only') is True
                      or (body or {}).get('negative_category_ids')):
        scope = 'project'
    return scope


def _pool_filters(repository, filters):
    body=dict(filters or {})
    categories=body.get('negative_category_ids') or []
    scope=_negative_pool_scope(body)
    if scope and str(body.get('role') or 'train') == 'test':
        raise ValueError('负样本池素材仅可用于训练，不能作为测试或独立评测素材')
    if scope or body.get('negative_pool_only') or categories:
        from .negative_pool import NegativePool, open_negative_pool
        if not scope:
            scope='project'
        body['negative_pool_only']=True
        body['negative_pool_scope']=scope
        if repository.__class__.__name__ == "PostgresMaterialRepository":
            # The PostgreSQL page engine applies pool membership, category and
            # source predicates itself; only the revision snapshot is needed.
            pool = open_negative_pool(repository)
            revision = pool.revision()
            body['negative_pool_revision'] = revision
            if pool.revision() != revision:
                raise ValueError('负样本池已更新，请重试')
            return body
        pool=open_negative_pool(repository)
        revision=pool.revision()
        category_ids = pool._ids(categories)
        algorithm_id = str(body.get('algorithm_asset_id') or '').strip()
        if scope == 'project':
            available, scope_clause, scope_params = pool.project_scope_sql(algorithm_id)
            scope_unavailable = not available
        else:
            available, scope_clause, scope_params = pool.algorithm_scope_sql(algorithm_id)
            # An absent algorithm-member table means no material was ever
            # claimed by an algorithm, so the algorithm pool is empty.
            scope_unavailable = bool(algorithm_id) and not available
        with closing(repository._connect()) as db:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'negative_pool_%'")}
        body['__negative_pool_sql'] = {
            'available': 'negative_pool_members' in tables and (not category_ids or 'negative_pool_links' in tables),
            'category_ids': category_ids,
            'scope': scope,
            'algorithm_id': algorithm_id,
            'scope_clause': scope_clause,
            'scope_params': scope_params,
            'scope_unavailable': scope_unavailable,
        }
        if pool.revision()!=revision:
            raise ValueError('负样本池已更新，请重试')
        body['negative_pool_revision']=revision
    return body


def _algorithm_negative_receipt_image_ids(data_dir, repository, algorithm, body, image_ids):
    """Existing task-receipt proof for explicit negative ids.

    The receipt context binds the algorithm identity and effective label codes
    (``task_negative_context``), so another algorithm's confirmation can never
    be reused. Any resolution failure simply yields no extra proof; the caller
    then keeps the existing fail-closed pool rejection.
    """
    ids = [str(value) for value in image_ids if str(value or "").strip()]
    if not ids or algorithm is None:
        return set()
    from .training_label_tasks import (
        resolve_training_label_contract,
        task_negative_context,
    )

    try:
        contract = resolve_training_label_contract(
            data_dir, repository.project_path, dict(body), algorithm,
            require_positive_evidence=False, include_base_weight_digest=False,
        )
    except Exception:
        # Fail closed: any contract-resolution failure yields no extra proof and
        # the caller keeps the existing pool rejection. This only happens on the
        # already-rejected branch, so it can never widen admission.
        return set()
    receipts = open_annotation_repository(repository.project_path).task_negative_receipts(
        task_negative_context(contract), ids,
    )
    return {str(item.get("image_id") or "") for item in receipts}


def _picker_filter_sql(filters=None):
    """Shared predicates; formal annotation truth always belongs to AnnotationRepository."""
    f = dict(filters or {})
    clauses, params = [], []
    pool = f.get('__negative_pool_sql')
    if pool is not None:
        if not pool['available']:
            clauses.append('0')
        else:
            from .negative_pool import _LIVE
            clauses.append(_LIVE)
            clauses.append('EXISTS (SELECT 1 FROM negative_pool_members np WHERE np.material_id=m.id)')
            if pool['category_ids']:
                clauses.append('EXISTS (SELECT 1 FROM negative_pool_links nl WHERE nl.material_id=m.id AND nl.category_id IN (SELECT value FROM json_each(?)))')
                params.append(json.dumps(pool['category_ids']))
            if pool.get('scope') == 'project':
                # Legacy pool members that still keep current formal GT are
                # conflicts: management shows them, training selection never
                # treats them as background.
                clauses.append("COALESCE(json_extract(m.payload_json,'$.annotation_state'),'') <> 'annotated'")
                clauses.append("COALESCE(json_array_length(json_extract(m.payload_json,'$.labels')),0)=0")
            if pool.get('scope_unavailable'):
                clauses.append('0')
            elif pool.get('scope_clause'):
                clauses.append(pool['scope_clause'])
                params.extend(pool['scope_params'])
    if f.get('negative_pool_image_ids') is not None:
        clauses.append('m.id IN (SELECT value FROM json_each(?))')
        params.append(json.dumps(f['negative_pool_image_ids']))
    sources = _normalize_selection_ids(f.get("storage_source_ids") or [])
    if sources:
        clauses.append("m.storage_source_id IN (" + ",".join("?" for _ in sources) + ")")
        params.extend(sources)
    for key, operator in (("created_from", ">="), ("created_to", "<=")):
        value = str(f.get(key) or "").strip()
        if value:
            from datetime import datetime
            datetime.fromisoformat(value.replace("Z", "+00:00"))
            clauses.append(f"julianday(m.created_at) {operator} julianday(?)")
            params.append(value + ("T23:59:59.999999+00:00" if key == "created_to" and len(value) == 10 else ""))
    target=f.get('__role_target')
    if target and target.get('labels'):
        labels=list(dict.fromkeys(target['labels']))
        sql=("EXISTS (SELECT 1 FROM annotation_gt.annotation_label_references role_gt "
            "WHERE role_gt.image_id=m.id AND role_gt.annotation_state='annotated' "
            "AND role_gt.box_count>0 AND role_gt.label_code IN ("+','.join('?' for _ in labels)+"))")
        clauses.append(('NOT ' if target['negative'] else '')+sql)
        params.extend(labels)
    state = str(f.get("annotation_state") or "")
    if state:
        if state not in {"annotated", "confirmed_empty", "unannotated"}:
            raise ValueError("invalid annotation_state")
        clauses.append("COALESCE((SELECT a.annotation_state FROM annotation_gt.annotations a WHERE a.image_id=m.id),'unannotated')=?")
        params.append(state)
    if f.get("usage_excluded_image_ids"):
        clauses.append("m.id NOT IN (SELECT value FROM json_each(?))")
        params.append(json.dumps(f["usage_excluded_image_ids"]))
    sql_exclusion = f.get('__usage_sql_exclusion')
    if sql_exclusion and not sql_exclusion.get('scope_only'):
        roles = (("train", "validation") if sql_exclusion['role'] == 'test' else
                 ("train", "test") if sql_exclusion.get('include_train_history', True) else ("test",))
        active_reservation = (
            " OR EXISTS (SELECT 1 FROM usage_index.tasks active "
            "WHERE active.task_id=u.task_id AND active.status IN "
            "('QUEUED','RUNNING','CANCEL_REQUESTED','AWAITING_CONFIRMATION'))"
            if sql_exclusion.get('has_task_statuses') else ''
        )
        clauses.append(
            "NOT EXISTS (SELECT 1 FROM "
            "json_each(picker_relation_tokens(m.id,m.content_sha256,m.payload_json)) rel "
            "CROSS JOIN usage_index.training_usage_tokens t "
            "CROSS JOIN usage_index.training_material_usage u "
            "WHERE t.project_id=? "
            "AND t.token_kind=json_extract(rel.value,'$[0]') "
            "AND t.token_value=json_extract(rel.value,'$[1]') "
            "AND u.task_id=t.task_id AND u.image_id=t.image_id AND u.role=t.role "
            "AND u.algorithm_id=? AND (u.evidence>0" + active_reservation + ") "
            "AND u.role IN (" + ",".join("?" for _ in roles) + "))"
        )
        params.extend((sql_exclusion['project_id'], sql_exclusion['algorithm_id'], *roles))
        # The existing exact-count cache must also expire on Task usage writes.
        clauses.append("(SELECT revision FROM usage_index.training_usage_meta WHERE id=1)=?")
        params.append(sql_exclusion['revision'])
    if sql_exclusion and sql_exclusion.get('scope_only'):
        # Same relation token UDF as admission, so hashes and derivatives match.
        def scope_exists(operator):
            return ("EXISTS (SELECT 1 FROM json_each(picker_relation_tokens(m.id,m.content_sha256,m.payload_json)) rel "
                "CROSS JOIN usage_index.training_usage_tokens t CROSS JOIN usage_index.training_material_usage u "
                "WHERE t.project_id=? AND t.token_kind=json_extract(rel.value,'$[0]') "
                "AND t.token_value=json_extract(rel.value,'$[1]') AND u.task_id=t.task_id "
                "AND u.image_id=t.image_id AND u.role=t.role AND u.algorithm_id"+operator+"? AND u.role='train' AND u.evidence>0)")
        if sql_exclusion['scope_only'] in {'used','possible'}:
            def exposure(roles, condition):
                return ("EXISTS (SELECT 1 FROM json_each(picker_relation_tokens(m.id,m.content_sha256,m.payload_json)) rel "
                    "CROSS JOIN usage_index.training_usage_tokens t CROSS JOIN usage_index.training_material_usage u "
                    "WHERE t.project_id=? AND t.token_kind=json_extract(rel.value,'$[0]') "
                    "AND t.token_value=json_extract(rel.value,'$[1]') AND u.task_id=t.task_id "
                    "AND u.image_id=t.image_id AND u.role=t.role AND u.algorithm_id=? AND u.role="+roles+" AND ("+condition+"))")
            chosen=exposure("'train'",'u.evidence>=2' if sql_exclusion['scope_only']=='used' else 'u.evidence=1')
            clauses.append(chosen)
            params.extend((sql_exclusion['project_id'],sql_exclusion['algorithm_id']))
            if sql_exclusion['scope_only']=='possible':
                clauses.append('NOT '+exposure("'train'",'u.evidence>=2'))
                params.extend((sql_exclusion['project_id'],sql_exclusion['algorithm_id']))
            active=(" OR EXISTS (SELECT 1 FROM usage_index.tasks active WHERE active.task_id=u.task_id AND active.status IN ('QUEUED','RUNNING','CANCEL_REQUESTED','AWAITING_CONFIRMATION'))" if sql_exclusion.get('has_task_statuses') else '')
            clauses.append('NOT '+exposure("'test'",'u.evidence>0'+active))
            params.extend((sql_exclusion['project_id'],sql_exclusion['algorithm_id']))
        elif sql_exclusion['scope_only']=='test_reserved':
            # In a Train picker, exposed or live reserved Test identities take
            # priority over other history states. Match the same derivative,
            # hash and group tokens as the authoritative usage evaluator.
            active = (
                " OR EXISTS (SELECT 1 FROM usage_index.tasks active "
                "WHERE active.task_id=u.task_id AND active.status IN "
                "('QUEUED','RUNNING','CANCEL_REQUESTED','AWAITING_CONFIRMATION'))"
                if sql_exclusion.get('has_task_statuses') else ''
            )
            clauses.append(
                "EXISTS (SELECT 1 FROM json_each(picker_relation_tokens(m.id,m.content_sha256,m.payload_json)) rel "
                "CROSS JOIN usage_index.training_usage_tokens t "
                "CROSS JOIN usage_index.training_material_usage u "
                "WHERE t.project_id=? "
                "AND t.token_kind=json_extract(rel.value,'$[0]') "
                "AND t.token_value=json_extract(rel.value,'$[1]') "
                "AND u.task_id=t.task_id AND u.image_id=t.image_id AND u.role=t.role "
                "AND u.algorithm_id=? AND u.role='test' AND (u.evidence>0"+active+"))"
            )
            params.extend((sql_exclusion['project_id'], sql_exclusion['algorithm_id']))
        elif sql_exclusion['scope_only']=='history_unmatched':
            # No current-algorithm record shares an original, derivative,
            # content SHA, file or group token with this material. Coverage
            # decides whether that means 'unused' or merely 'unknown'.
            clauses.append(
                "NOT EXISTS (SELECT 1 FROM json_each(picker_relation_tokens(m.id,m.content_sha256,m.payload_json)) rel "
                "CROSS JOIN usage_index.training_usage_tokens t "
                "CROSS JOIN usage_index.training_material_usage u "
                "WHERE t.project_id=? "
                "AND t.token_kind=json_extract(rel.value,'$[0]') "
                "AND t.token_value=json_extract(rel.value,'$[1]') "
                "AND u.task_id=t.task_id AND u.image_id=t.image_id AND u.role=t.role "
                "AND u.algorithm_id=?)"
            )
            params.extend((sql_exclusion['project_id'], sql_exclusion['algorithm_id']))
        elif sql_exclusion['scope_only']=='current_only':
            clauses.append(scope_exists('='))
            params.extend((sql_exclusion['project_id'],sql_exclusion['algorithm_id']))
        else:
            clauses.extend((scope_exists('!='),'NOT '+scope_exists('=')))
            params.extend((sql_exclusion['project_id'],sql_exclusion['algorithm_id'])*2)
        clauses.append('(SELECT revision FROM usage_index.training_usage_meta WHERE id=1)=?')
        params.append(sql_exclusion['revision'])
    if f.get("usage_image_ids") is not None:
        clauses.append("m.id IN (SELECT value FROM json_each(?))")
        params.append(json.dumps(f["usage_image_ids"]))
    if f.get("image_ids") is not None:
        # Caller-owned selection scope, never inferred from global material state.
        ids = _normalize_selection_ids(f["image_ids"])
        clauses.append("m.id IN (SELECT value FROM json_each(?))")
        params.append(json.dumps(ids))
    return clauses, params


def _picker_relation_tokens(image_id, content_hash, payload_json):
    """Exactly the same relation identities used by TrainingMaterialUsage."""
    from .training_splits import _relation_tokens
    payload = json.loads(payload_json or '{}')
    fields = ('group_id', 'video_task_id', 'source_group_id',
              'near_duplicate_group_id', 'sequence_group_id', 'camera_session_id',
              'capture_session_id', 'camera_id', 'session_id', 'stored_name',
              'stored_path', 'path', 'source_root_id', 'derived_from_image_id')
    row = {field: payload.get(field) for field in fields}
    row.update(id=image_id, content_sha256=content_hash)
    return json.dumps(_relation_tokens(row), ensure_ascii=False)


def _attach_usage_exclusion(db, filters):
    sql_exclusion = (filters or {}).get('__usage_sql_exclusion')
    if sql_exclusion:
        # Read-only attached Task evidence, within the same snapshot as GT.
        task_uri = Path(sql_exclusion['path']).resolve().as_uri() + '?mode=ro'
        db.execute('ATTACH DATABASE ? AS usage_index', (task_uri,))
        db.create_function('picker_relation_tokens', 3, _picker_relation_tokens,
                           deterministic=True)


@stage("training.gt_filtered_count")
def _gt_filtered_count_snapshot(
    database: sqlite3.Connection,
    repository: MaterialRepository,
    annotations: AnnotationRepository,
    where: str,
    params: list[object],
    material_revision: int,
    annotation_revision: int,
    *,
    from_sql: str = "materials m",
    count_expr: str = "COUNT(*)",
) -> int:
    """Cache formal-GT counts only for an exact two-database read snapshot.

    Material updates and annotation revisions are independent; both are
    mandatory in the cache identity so a GT edit never serves a stale total.
    """
    material_stat = repository.path.stat()
    annotation_stat = annotations.path.stat()
    key = (
        str(repository.path.resolve()), material_stat.st_dev, material_stat.st_ino,
        material_revision,
        str(annotations.path.resolve()), annotation_stat.st_dev, annotation_stat.st_ino,
        annotation_revision,
        # Bulk selection filters can contain tens of thousands of image IDs.
        # A bounded entry count alone must not retain entire ID lists as keys.
        hashlib.sha256(json.dumps([from_sql, count_expr, where, params], ensure_ascii=False,
                                  separators=(",", ":")).encode("utf-8")).digest(),
    )
    with _GT_FILTER_COUNTS_LOCK:
        cached = _GT_FILTER_COUNTS.get(key)
        if cached is not None:
            _GT_FILTER_COUNTS.move_to_end(key)
            count("training_gt_count_cache_hits")
            return cached
    total = int(database.execute(
        f"SELECT {count_expr} FROM {from_sql}" + where, params,
    ).fetchone()[0])
    with _GT_FILTER_COUNTS_LOCK:
        _GT_FILTER_COUNTS[key] = total
        _GT_FILTER_COUNTS.move_to_end(key)
        while len(_GT_FILTER_COUNTS) > _GT_FILTER_COUNTS_LIMIT:
            _GT_FILTER_COUNTS.popitem(last=False)
    return total


# At most this many matching formal-GT rows may drive an ordered picker page.
# A bounded indexed probe avoids COUNT(*) over every matching image and avoids
# penalizing common labels with a large candidate sort.
_SPARSE_POSITIVE_GT_LIMIT = 256


def _sparse_positive_gt_label(database, filters, *, count_mode, include_payload):
    """Choose a GT-first read only for a sparse, single-label positive page.

    Both the bounded probe and the eventual page query run within the same
    material/annotation SQLite read transaction. No approximate label cache or
    material-label projection participates in this decision.
    """
    target = (filters or {}).get("__role_target") or {}
    labels = list(dict.fromkeys(target.get("labels") or []))
    if (count_mode != "deferred" or not include_payload or
            target.get("negative") or len(labels) != 1):
        return None
    label = str(labels[0] or "").strip()
    if not label:
        return None
    candidates = database.execute(
        "SELECT image_id FROM annotation_gt.annotation_label_references "
        "WHERE label_code=? AND annotation_state='annotated' AND box_count>0 "
        "LIMIT ?",
        (label, _SPARSE_POSITIVE_GT_LIMIT + 1),
    ).fetchall()
    return label if len(candidates) <= _SPARSE_POSITIVE_GT_LIMIT else None


def _sparse_positive_gt_page_sql(clauses, *, descending, offset):
    """Read only formal-GT candidate IDs; retain every original material filter."""
    direction = " DESC" if descending else ""
    # The GT table has PRIMARY KEY(image_id,label_code); a single label
    # therefore cannot produce duplicate image IDs. CROSS JOIN fixes the
    # driving order at the already-bounded GT candidate set.
    return (
        "WITH rare_positive_ids AS MATERIALIZED ("
        "SELECT image_id FROM annotation_gt.annotation_label_references "
        "WHERE label_code=? AND annotation_state='annotated' AND box_count>0"
        ") SELECT m.id,m.created_at,m.payload_json "
        "FROM rare_positive_ids candidate CROSS JOIN materials m "
        "WHERE m.id=candidate.image_id AND " + " AND ".join(clauses)
        + f" ORDER BY m.created_at{direction},m.id{direction} LIMIT ?"
        + (" OFFSET ?" if offset else "")
    )


@stage("training.gt_page")
def _gt_material_filter_page(
    repository: MaterialRepository,
    annotations: AnnotationRepository,
    *,
    cursor: str | None = None,
    page: int | None = None,
    limit: int,
    query: str = "",
    labels: tuple[str, ...] = (),
    require_ground_truth: bool = False,
    # Test/independent-evaluation purpose only. ``require_ground_truth`` means
    # "must have formal GT" and is also used for ordinary Train browsing, so it
    # must never imply the negative-pool Train-only restriction.
    exclude_pool_identities: bool = False,
    include_payload: bool = False,
    sort_order: str = "oldest",
    filters: dict | None = None,
    count_mode: str = "exact",
) -> dict:
    """Page processed materials while label/GT predicates come from formal GT.

    The query attaches AnnotationRepository read-only truth to the material
    connection, so cursor rows and totals are computed from one SQLite read
    transaction without hydrating annotation JSON or trusting material labels.
    """
    bounded = max(1, min(MAX_SELECTION_SUMMARY_IDS, int(limit)))
    if count_mode not in {"exact", "deferred"}:
        raise ValueError("count_mode must be exact or deferred")
    if sort_order not in ("oldest", "newest"):
        raise ValueError("sort_order must be oldest or newest")
    if repository.__class__.__name__ == "PostgresMaterialRepository":
        from .training_material_picker_pg import picker_page

        return picker_page(
            repository, annotations, limit=limit, page=page, cursor=cursor,
            query=query, labels=labels, require_ground_truth=require_ground_truth,
            exclude_pool_identities=exclude_pool_identities,
            sort_order=sort_order, filters=filters, count_mode=count_mode,
            include_payload=include_payload,
        )
    descending = sort_order == "newest"
    if page is not None and cursor:
        raise ValueError("page and cursor cannot be used together")
    selected_labels = tuple(dict.fromkeys(
        str(value or "").strip() for value in labels if str(value or "").strip()
    ))
    base_clauses = ["m.processing_status='processed'"]
    base_params: list[object] = []
    material_clauses = list(base_clauses)
    material_params = list(base_params)
    normalized_query = str(query or "").strip()
    if normalized_query:
        base_clauses.append("m.filename LIKE ? COLLATE NOCASE")
        base_params.append(f"%{normalized_query}%")
        material_clauses.append("m.filename LIKE ? COLLATE NOCASE")
        material_params.append(f"%{normalized_query}%")
    label_mode=str((filters or {}).get('label_mode') or 'any')
    if label_mode not in {'any','all'}: raise ValueError('invalid label_mode')
    if selected_labels and label_mode=='all':
        for code in dict.fromkeys(selected_labels):
            base_clauses.append("EXISTS (SELECT 1 FROM annotation_gt.annotation_label_references gt WHERE gt.image_id=m.id AND gt.annotation_state='annotated' AND gt.box_count>0 AND gt.label_code=?)")
            base_params.append(code)
    elif selected_labels:
        placeholders = ",".join("?" for _ in selected_labels)
        base_clauses.append(
            "EXISTS (SELECT 1 FROM annotation_gt.annotation_label_references gt "
            "WHERE gt.image_id=m.id AND gt.annotation_state='annotated' "
            "AND gt.box_count>0 AND gt.label_code IN (" + placeholders + "))"
        )
        base_params.extend(selected_labels)
    elif require_ground_truth:
        base_clauses.append(
            "EXISTS (SELECT 1 FROM annotation_gt.annotation_label_references gt "
            "WHERE gt.image_id=m.id AND ("
            "(gt.annotation_state='annotated' AND gt.box_count>0) OR "
            "(gt.annotation_state='confirmed_empty' AND gt.scope_ref=1)))"
        )

    pool_filters = _pool_filters(repository, filters)
    extra_clauses, extra_params = _picker_filter_sql(pool_filters)
    base_clauses.extend(extra_clauses)
    base_params.extend(extra_params)
    material_clauses.extend(extra_clauses)
    material_params.extend(extra_params)
    if exclude_pool_identities and repository.__class__.__name__ != "PostgresMaterialRepository":
        # Test/independent-evaluation listings never offer a negative-pool member
        # or a re-uploaded alias of one. Ordinary formal-GT browsing (including
        # legal Train negative selection) keeps pool members visible.
        from .negative_pool import open_negative_pool
        available, restricted_clause, restricted_params = open_negative_pool(
            repository).restricted_content_sql('m')
        if available and restricted_clause:
            base_clauses.append(restricted_clause)
            base_params.extend(restricted_params)
    base_where = " WHERE " + " AND ".join(base_clauses)
    with closing(observe_connection(connect_sqlite(repository.path, timeout=30,
                    uri=bool(pool_filters.get('__usage_sql_exclusion'))))) as database:
        database.row_factory = sqlite3.Row
        database.execute("PRAGMA busy_timeout=30000")
        database.execute("PRAGMA temp_store=FILE")
        database.execute(
            "ATTACH DATABASE ? AS annotation_gt",
            (str(annotations.path),),
        )
        _attach_usage_exclusion(database, pool_filters)
        database.execute("BEGIN")
        try:
            sql_exclusion = pool_filters.get('__usage_sql_exclusion')
            if sql_exclusion and str(database.execute(
                'SELECT revision FROM usage_index.training_usage_meta WHERE id=1'
            ).fetchone()[0]) != str(sql_exclusion['revision']):
                raise ValueError('训练历史已更新，请重试素材查询')
            material_revision = int(database.execute(
                "SELECT value FROM material_meta WHERE key='revision'"
            ).fetchone()[0])
            annotation_revision_row = database.execute(
                "SELECT value FROM annotation_gt.annotation_meta "
                "WHERE key='revision'"
            ).fetchone()
            annotation_revision = (
                int(annotation_revision_row[0])
                if annotation_revision_row is not None else 0
            )
            # Both auxiliary revision markers describe this exact page snapshot.
            # Reading them after COMMIT opened two fresh connections and could
            # mix newer negative evidence with older material/GT page results.
            negative_confirmation_revision = 0
            if database.execute(
                "SELECT 1 FROM annotation_gt.sqlite_master "
                "WHERE type='table' AND name='task_negative_confirmations'"
            ).fetchone() is not None:
                negative_confirmation_revision = int(database.execute(
                    "SELECT COUNT(*) FROM annotation_gt.task_negative_confirmations"
                ).fetchone()[0])
            negative_pool_revision = "0"
            if database.execute(
                "SELECT 1 FROM sqlite_master "
                "WHERE type='table' AND name='negative_pool_meta'"
            ).fetchone() is not None:
                negative_pool_revision = str(database.execute(
                    "SELECT revision FROM negative_pool_meta WHERE id=1"
                ).fetchone()[0])
            if ("negative_pool_revision" in pool_filters
                    and str(pool_filters["negative_pool_revision"]) != negative_pool_revision):
                raise ValueError("负样本池已更新，请重试")
            # The picker only needs a bounded first page and whether another
            # page exists. Exact COUNT(*) with a history/GT filter can scan the
            # entire 200k-material pool before LIMIT ever gets a chance to run.
            if count_mode == "exact":
                if selected_labels and label_mode == "any":
                    label_where = (
                        " WHERE gt.annotation_state='annotated' AND gt.box_count>0 "
                        "AND gt.label_code IN (" + ",".join("?" for _ in selected_labels) + ")"
                    )
                    if material_clauses:
                        label_where += " AND " + " AND ".join(material_clauses)
                    total = _gt_filtered_count_snapshot(
                        database, repository, annotations, label_where,
                        [*selected_labels, *material_params],
                        material_revision, annotation_revision,
                        from_sql="annotation_gt.annotation_label_references gt JOIN materials m ON m.id=gt.image_id",
                        count_expr=("COUNT(*)" if len(selected_labels) == 1
                                    else "COUNT(DISTINCT gt.image_id)"),
                    )
                else:
                    total = _gt_filtered_count_snapshot(
                        database, repository, annotations, base_where, base_params,
                        material_revision, annotation_revision,
                    )
            else:
                total = None
            offset = None
            if page is not None:
                page_number = int(page)
                if page_number < 1:
                    raise ValueError("page must be a positive integer")
                if total is not None and page_number > max(1, math.ceil(total / bounded)):
                    raise ValueError(
                        f"page {page_number} exceeds total_pages {max(1, math.ceil(total / bounded))}"
                    )
                offset = (page_number - 1) * bounded
            clauses = list(base_clauses)
            params = list(base_params)
            if cursor:
                created_at, image_id = decode_material_cursor(cursor)
                op = "<" if descending else ">"
                clauses.append(f"(m.created_at {op} ? OR (m.created_at = ? AND m.id {op} ?))")
                params.extend((created_at, created_at, image_id))
            where = " WHERE " + " AND ".join(clauses)
            # Only rare single-label positives benefit from starting at the
            # formal GT index. Keep the existing material-order plan for common
            # labels, multi-label contracts and all other roles/count modes.
            sparse_label = _sparse_positive_gt_label(
                database, pool_filters, count_mode=count_mode,
                include_payload=include_payload,
            )
            if sparse_label is not None:
                sql = _sparse_positive_gt_page_sql(
                    clauses, descending=descending, offset=offset is not None,
                )
                query_params = [sparse_label, *params, bounded + 1]
            else:
                sql = _deferred_material_page_sql(
                    where, descending=descending,
                    include_payload=include_payload, offset=offset is not None,
                )
                query_params = [*params, bounded + 1]
            if offset is not None:
                query_params.append(offset)
            rows = database.execute(sql, query_params).fetchall()
            database.execute("COMMIT")
        except Exception:
            database.execute("ROLLBACK")
            raise

    visible = rows[:bounded]
    next_cursor = None
    if len(rows) > bounded and visible:
        next_cursor = encode_material_cursor(
            str(visible[-1]["created_at"]),
            str(visible[-1]["id"]),
        )
    items = (
        [json.loads(row["payload_json"]) for row in visible]
        if include_payload else
        [str(row["id"]) for row in visible]
    )
    return {
        "items": items,
        "next_cursor": next_cursor,
        "total": total,
        "has_next": len(rows) > bounded,
        "material_revision": material_revision,
        "annotation_revision": annotation_revision,
        "negative_confirmation_revision": negative_confirmation_revision,
        "negative_pool_revision": negative_pool_revision,
    }


@lru_cache(maxsize=128)
def _cached_pool_training_totals(
    project_path: str,
    material_revision: int,
    annotation_revision: int,
) -> tuple[int, int, int]:
    """Cache full-pool GT counts by both durable repository revisions."""
    project = Path(project_path)
    annotations = open_annotation_repository(project)
    truth = annotations.training_ground_truth_summary()
    actual_revision = int(truth["revision"])
    if actual_revision != int(annotation_revision):
        return _cached_pool_training_totals(
            project_path,
            int(material_revision),
            actual_revision,
        )
    with closing(observe_connection(connect_sqlite(project / "materials.sqlite3", timeout=30))) as database:
        database.execute("PRAGMA busy_timeout=30000")
        database.execute("PRAGMA temp_store=FILE")
        database.execute(
            "CREATE TEMP TABLE eligible_training_gt_ids ("
            "id TEXT PRIMARY KEY) WITHOUT ROWID"
        )
        eligible_ids = list(truth["eligible_ids"])
        if eligible_ids:
            database.executemany(
                "INSERT OR IGNORE INTO eligible_training_gt_ids(id) VALUES (?)",
                ((image_id,) for image_id in eligible_ids),
            )
        selectable_total = int(database.execute(
            "SELECT COUNT(*) FROM materials "
            "WHERE processing_status='processed'"
        ).fetchone()[0])
        eligible_total = int(database.execute(
            "SELECT COUNT(*) FROM materials m "
            "JOIN eligible_training_gt_ids gt ON gt.id=m.id "
            "WHERE m.processing_status='processed'"
        ).fetchone()[0])
    return selectable_total, eligible_total, actual_revision


def _validated_positive_training_label_codes(repository, annotations, image_ids, candidate_codes):
    """Validate only selected formal positives; stop once every candidate has proof.

    The indexed GT summary supplies candidate box codes, not sufficient proof
    that the material source or box coordinates remain valid. Recheck actual
    selected image identities through the existing training role contract.
    This never scans unselected materials or loads the entire project pool.
    """
    from .training_label_tasks import training_material_role
    pending = set(candidate_codes)
    confirmed = set()
    for offset in range(0, len(image_ids), 500):
        if not pending:
            break
        chunk = image_ids[offset:offset + 500]
        truth = annotations.get_many(chunk)
        candidate_ids = [image_id for image_id in chunk if
            truth[image_id].get("annotation_state") == "annotated" and
            any(str(box.get("label") or box.get("code") or "").strip() in pending
                for box in truth[image_id].get("boxes") or [])]
        if not candidate_ids:
            continue
        materials = {str(row["id"]):row for row in repository.get_many(candidate_ids)}
        for image_id in candidate_ids:
            row = materials.get(image_id)
            if not row or row.get("processing_status") != "processed":
                continue
            annotation = truth[image_id]
            present = {str(box.get("label") or box.get("code") or "").strip()
                for box in annotation.get("boxes") or []} & pending
            if present and training_material_role({**row, **annotation},
                    {"effective_label_codes":sorted(present)})["role"] == "positive":
                confirmed.update(present)
                pending.difference_update(present)
    return [code for code in candidate_codes if code in confirmed]


@stage("training.selection_summary")
def _selection_summary(
    repository: MaterialRepository,
    annotations: AnnotationRepository,
    image_ids: list[str],
    *,
    include_pool_totals: bool = True,
) -> dict:
    """Aggregate selected-material facts while formal GT stays Annotation-owned."""
    if repository.__class__.__name__ == "PostgresMaterialRepository":
        from .training_material_picker_pg import selection_summary as _pg_selection_summary

        return _pg_selection_summary(
            repository, annotations, image_ids, include_pool_totals=include_pool_totals,
        )
    start_material_revision = repository.current_revision()
    start_annotation_revision = annotations.current_revision()
    with closing(observe_connection(connect_sqlite(repository.path, timeout=30))) as database:
        database.row_factory = sqlite3.Row
        database.execute("PRAGMA busy_timeout=30000")
        database.execute("PRAGMA temp_store=FILE")
        database.execute(
            "CREATE TEMP TABLE requested_training_material_ids ("
            "id TEXT PRIMARY KEY) WITHOUT ROWID"
        )
        if image_ids:
            database.executemany(
                "INSERT OR IGNORE INTO requested_training_material_ids(id) VALUES (?)",
                ((image_id,) for image_id in image_ids),
            )
        row = database.execute(
            "SELECT COUNT(m.id) AS matched_count, "
            "COALESCE(SUM(CASE WHEN m.processing_status='processed' "
            "THEN 1 ELSE 0 END),0) AS selectable_count, "
            "COALESCE(SUM(CASE WHEN m.processing_status='processed' "
            "THEN m.size_bytes ELSE 0 END),0) AS selectable_size_bytes "
            "FROM requested_training_material_ids r "
            "LEFT JOIN materials m ON m.id=r.id"
        ).fetchone()
        processed_rows = database.execute(
            "SELECT m.id, m.size_bytes "
            "FROM requested_training_material_ids r "
            "JOIN materials m ON m.id=r.id "
            "WHERE m.processing_status='processed' "
            "ORDER BY m.id"
        ).fetchall()
        missing_ids = [str(item[0]) for item in database.execute(
            'SELECT r.id FROM requested_training_material_ids r LEFT JOIN materials m ON m.id=r.id '
            'WHERE m.id IS NULL ORDER BY r.id')]

    processed_ids = [str(item["id"]) for item in processed_rows]
    size_by_id = {
        str(item["id"]): max(0, int(item["size_bytes"] or 0))
        for item in processed_rows
    }
    with measure("training.summary.selected_gt"):
        truth = annotations.training_ground_truth_summary(processed_ids)
    eligible_ids = set(str(value) for value in truth["eligible_ids"])
    eligible_count = len(eligible_ids)
    selectable_count = int(row["selectable_count"] or 0)
    label_counts = dict(truth["label_counts"])
    with measure("training.summary.positive_codes"):
        positive_label_codes = _validated_positive_training_label_codes(
            repository, annotations, processed_ids, list(label_counts))

    material_revision = repository.current_revision()
    selectable_total = eligible_total = None
    pool_annotation_revision = start_annotation_revision
    if include_pool_totals:
        with measure("training.summary.pool_totals"):
            selectable_total, eligible_total, pool_annotation_revision = (
                _cached_pool_training_totals(
                    str(repository.project_path),
                    int(material_revision),
                    int(annotations.current_revision()),
                )
            )
    if (repository.current_revision(), annotations.current_revision()) != (
            start_material_revision, start_annotation_revision) or int(truth["revision"]) != start_annotation_revision:
        raise ValueError("素材或正式标注在汇总期间已变化，请重新读取")
    return {
        "requested_count": len(image_ids),
        "matched_count": int(row["matched_count"] or 0),
        "missing_image_ids": missing_ids,
        "selectable_count": selectable_count,
        "eligible_count": eligible_count,
        "pending_annotation_count": max(0, selectable_count - eligible_count),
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
        "annotation_revision": max(
            int(truth["revision"]),
            int(pool_annotation_revision),
        ),
    }


def _bulk_filtered_ids(
    repository: MaterialRepository,
    annotations: AnnotationRepository,
    *,
    query: str = "",
    labels: tuple[str, ...] = (),
    require_ground_truth: bool = False,
    filters: dict | None = None,
    max_ids: int = MAX_SELECTION_SUMMARY_IDS,
) -> tuple[list[str], int]:
    """Resolve a large filtered selection server-side with one HTTP request."""
    max_ids = max(1, min(MAX_SELECTION_SUMMARY_IDS, int(max_ids)))
    if labels or require_ground_truth or filters:
        # Bulk selection needs the complete ID set only up to its fixed
        # limit. A separate exact COUNT(*) scans the same large GT/history
        # predicates before this bounded query, often doubling read cost.
        # Fetch one sentinel row instead; the response still reports the
        # exact count whenever the selection is within the existing limit.
        page = _gt_material_filter_page(
            repository,
            annotations,
            limit=max_ids,
            query=query,
            labels=labels,
            require_ground_truth=require_ground_truth,
            exclude_pool_identities=str((filters or {}).get('role') or '') == 'test',
            include_payload=False,
            filters=filters,
            count_mode="deferred",
        )
        if page["has_next"]:
            raise ValueError(
                f"筛选结果超过单次选择上限 {max_ids} 张"
            )
        ids = [str(value) for value in page["items"]]
        return ids, len(ids)

    # No GT predicate is needed for the unfiltered training pool. Keep the
    # canonical MaterialRepository cursor path instead of inventing a second
    # material paging owner.
    filters = {
        "query": str(query or "").strip(),
        "processing_status": "processed",
    }
    cursor = None
    ids: list[str] = []
    total = -1
    first = True
    while True:
        page = repository.iter_filtered_ids(
            filters,
            cursor=cursor,
            limit=BULK_SELECTION_SCAN_SIZE,
            include_total=first,
        )
        if first:
            total = max(0, int(page.total))
            if total > max_ids:
                raise ValueError(
                    f"筛选结果共 {total} 张，超过单次选择上限 {max_ids} 张"
                )
            first = False
        ids.extend(str(value) for value in page.items)
        if len(ids) > max_ids:
            raise ValueError(
                f"筛选结果超过单次选择上限 {max_ids} 张"
            )
        cursor = page.next_cursor
        if not cursor:
            break
    return ids, total if total >= 0 else len(ids)



@lru_cache(maxsize=8)
@stage("role_index_build")
def _cached_role_index(material_path, annotation_path, material_revision, annotation_revision, contract_json, filters_json):
    from .training_label_tasks import training_material_role, task_negative_confirmable
    contract = json.loads(contract_json)
    filters = json.loads(filters_json)
    clauses = ["m.processing_status='processed'"]
    params = []
    if filters.get("query"):
        clauses.append("m.filename LIKE ? COLLATE NOCASE")
        params.append("%" + filters["query"] + "%")
    labels = filters.get("labels") or []
    if labels and filters.get('label_mode')=='all':
        for code in dict.fromkeys(labels):
            clauses.append("EXISTS (SELECT 1 FROM annotation_gt.annotation_label_references r WHERE r.image_id=m.id AND r.annotation_state='annotated' AND r.box_count>0 AND r.label_code=?)")
            params.append(code)
    elif labels:
        clauses.append("EXISTS (SELECT 1 FROM annotation_gt.annotation_label_references r WHERE r.image_id=m.id AND r.annotation_state='annotated' AND r.box_count>0 AND r.label_code IN (" + ",".join("?" for _ in labels) + "))")
        params.extend(labels)
    extra, values = _picker_filter_sql(filters)
    clauses.extend(extra); params.extend(values)
    if str(filters.get('role') or '') == 'test':
        # The cached role index is a read model of the same Test contract; it
        # must not include pool members or content aliases either.
        from pathlib import Path as _Path
        from .material_repository import MaterialRepository as _MaterialRepository
        from .negative_pool import open_negative_pool as _open_negative_pool
        available, clause, clause_values = _open_negative_pool(
            _MaterialRepository(_Path(material_path).parent)).restricted_content_sql('m')
        if available and clause:
            clauses.append(clause); params.extend(clause_values)
    result = []
    with closing(observe_connection(connect_sqlite(material_path, timeout=30,
                    uri=bool(filters.get('__usage_sql_exclusion'))))) as db:
        db.row_factory = sqlite3.Row
        db.execute("ATTACH DATABASE ? AS annotation_gt", (annotation_path,))
        _attach_usage_exclusion(db, filters)
        db.execute("BEGIN")
        sql_exclusion=filters.get('__usage_sql_exclusion')
        if sql_exclusion and str(db.execute(
            'SELECT revision FROM usage_index.training_usage_meta WHERE id=1'
        ).fetchone()[0]) != str(sql_exclusion['revision']):
            raise ValueError('训练历史已更新，请重试素材查询')
        revisions = (int(db.execute("SELECT value FROM material_meta WHERE key='revision'").fetchone()[0]),
                     int(db.execute("SELECT value FROM annotation_gt.annotation_meta WHERE key='revision'").fetchone()[0]))
        if revisions != (material_revision, annotation_revision):
            raise ValueError("素材或标注已更新，请重试")
        for row in db.execute("SELECT m.id,m.created_at,m.payload_json,a.annotation_state,a.boxes_json,a.scope_json,a.version,a.content_digest FROM materials m LEFT JOIN annotation_gt.annotations a ON a.image_id=m.id WHERE " + " AND ".join(clauses) + " ORDER BY m.created_at,m.id", params):
            payload = json.loads(row["payload_json"])
            payload.update(annotation_state=row["annotation_state"] or "unannotated", boxes=json.loads(row["boxes_json"] or "[]"), annotation_scope=json.loads(row["scope_json"] or "[]"))
            payload.update(id=row["id"], annotation_version=int(row["version"] or 0), annotation_hash=str(row["content_digest"] or ""))
            role = training_material_role(payload, contract)["role"]
            if role == "pending_review" and task_negative_confirmable(payload, contract):
                role = "pending_negative"
            result.append((row["id"], role))
    count("role_candidate_rows",len(result))
    _remember_role_counts(
        (material_path, annotation_path, material_revision, annotation_revision, contract_json, filters_json),
        result,
    )
    return tuple(result)


_ROLE_ROLES = ("positive", "confirmed_negative", "pending_negative", "pending_review")
_ROLE_INDEX_COUNTS: dict[tuple, tuple[tuple[str, int], ...]] = {}


def _remember_role_counts(key, index):
    """Cache the per-role totals with the index they were built from."""
    counts = {role: 0 for role in _ROLE_ROLES}
    for _image_id, role in index:
        counts[role] = counts.get(role, 0) + 1
    _ROLE_INDEX_COUNTS[key] = tuple(sorted(counts.items()))
    while len(_ROLE_INDEX_COUNTS) > 16:
        _ROLE_INDEX_COUNTS.pop(next(iter(_ROLE_INDEX_COUNTS)), None)


def _role_counts(key, index):
    """Give back cached totals; recompute only for monkeypatched/unknown indexes."""
    stored = _ROLE_INDEX_COUNTS.get(key)
    if stored is not None:
        return dict(stored)
    counts = {role: 0 for role in _ROLE_ROLES}
    for _image_id, role in index:
        counts[role] = counts.get(role, 0) + 1
    return counts


@stage("role_page")
def _role_material_page(repository, annotations, contract, *, image_ids=None, cursor=None,
                        query="", labels=(), sample_role="", page=1, limit=60, sort_order="oldest", filters=None, include_payload=True,
                        defer_role_counts=False, count_mode="exact"):
    if sample_role not in {"", "positive", "confirmed_negative", "pending_negative", "pending_review"}:
        raise ValueError("invalid sample_role")
    if not 1 <= int(limit) <= MAX_SELECTION_SUMMARY_IDS or int(page) < 1:
        raise ValueError("invalid role page bounds")
    if sort_order not in {"oldest", "newest"}:
        raise ValueError("invalid sort_order")
    if repository.__class__.__name__ == "PostgresMaterialRepository" and not defer_role_counts:
        from .training_material_picker_pg import role_page as _pg_role_page

        return _pg_role_page(
            repository, annotations, contract, query=query, labels=labels,
            sample_role=sample_role, page=page, limit=limit, sort_order=sort_order,
            filters=filters, include_payload=include_payload,
        )
    selected = {k:v for k,v in _pool_filters(repository, filters).items() if k in {"storage_source_ids","created_from","created_to","annotation_state","usage_image_ids","usage_excluded_image_ids","__usage_sql_exclusion","image_ids","negative_pool_image_ids","__negative_pool_sql","negative_pool_revision","label_mode","__role_target"}}
    # Keep the purpose with the reduced filter set: recursive role pages and the
    # forward role iterator rebuild their filters from this dict, and losing
    # `role` would silently drop the Test/independent-evaluation pool exclusion.
    if str((filters or {}).get("role") or "").strip():
        selected["role"] = str((filters or {}).get("role")).strip()
    selected.update(query=str(query or "").strip(), labels=sorted(set(labels)))
    if image_ids is not None: selected["image_ids"] = sorted(set(image_ids))
    # Default picker navigation needs the visible page, not every candidate's
    # decoded GT. Keep the historical exact role-count/filter contract for
    # callers that explicitly request it (including role-filtered pages).
    if defer_role_counts and not sample_role:
        page_data = _gt_material_filter_page(repository, annotations,
            limit=limit, page=None if cursor is not None else int(page),
            cursor=cursor or None, query=query, labels=labels,
            sort_order=sort_order, filters=selected, include_payload=include_payload,
            exclude_pool_identities=str((filters or {}).get('role') or '') == 'test',
            count_mode=count_mode)
        rows = page_data["items"]
        truth = annotations.get_many([row["id"] for row in rows]) if include_payload else {}
        from .training_label_tasks import (
            task_negative_confirmable, task_negative_context,
            training_material_role,
        )
        page_contract = contract
        if rows:
            context_key = task_negative_context(contract)
            receipts = annotations.task_negative_receipts(
                context_key, [row["id"] for row in rows],
            )
            if receipts:
                page_contract = {
                    **contract,
                    "task_negative_confirmations": [
                        *(contract.get("task_negative_confirmations") or []),
                        *receipts,
                    ],
                }
        visible = []
        for row in rows:
            if not include_payload:
                visible.append({"id":row})
                continue
            annotation = truth.get(row["id"], {})
            candidate = {**row, "annotation_state":annotation.get("annotation_state", "unannotated"),
                "boxes":annotation.get("boxes") or [], "annotation_scope":annotation.get("annotation_scope") or [],
                "annotation_version":int(annotation.get("version") or 0),
                "annotation_hash":str(annotation.get("content_digest") or "")}
            role = training_material_role(candidate, page_contract)["role"]
            if role == "pending_review" and task_negative_confirmable(candidate, page_contract):
                role = "pending_negative"
            visible.append({**row, "sample_role":role})
        revisions = (page_data["material_revision"], page_data["annotation_revision"])
        if (repository.current_revision(), annotations.current_revision()) != revisions:
            raise ValueError("素材或标注已更新，请重试")
        count("role_visible_rows", len(visible))
        return {"items":visible, "total":page_data["total"], "sample_role_counts":None,
                "role_counts_complete":False, "effective_label_codes":list(contract["effective_label_codes"]),
                "page":int(page), "page_size":int(limit), "limit":int(limit), "next_cursor":page_data["next_cursor"],
                "has_next":page_data["has_next"],
                "total_pages":(max(1, math.ceil(page_data["total"]/int(limit)))
                               if page_data["total"] is not None else None),
                "repository_revision":revisions[0], "annotation_revision":revisions[1],
                "negative_confirmation_revision":page_data["negative_confirmation_revision"],
                "negative_pool_revision":page_data["negative_pool_revision"]}
    if sample_role and count_mode=='deferred' and include_payload:
        # Stream authoritative page projections until this result page is full.
        # Never retain all role rows or compute global role counts for a UI page.
        if sample_role in {'positive','confirmed_negative','pending_negative'}:
            selected['__role_target']={'labels':list(contract.get('effective_label_codes') or []),
                'negative':sample_role!='positive'}
        target_start=(int(page)-1)*int(limit)
        matches=[]
        seen=0
        source_cursor=None
        snapshot=(repository.current_revision(),annotations.current_revision())
        while len(matches)<=int(limit):
            # Keep the same authoritative role classification, but advance by
            # the last material identity. Repeated OFFSET page=N queries scan
            # prior candidate pages again on every deeper role-filtered page.
            count("role_deferred_cursor_chunks")
            chunk=_role_material_page(repository,annotations,contract,query=query,labels=labels,
                cursor=source_cursor,limit=min(MAX_PAGE_SIZE,120),sort_order=sort_order,filters=selected,
                defer_role_counts=True,count_mode='deferred',include_payload=True)
            if (chunk['repository_revision'],chunk['annotation_revision'])!=snapshot:
                raise ValueError('素材或标注已更新，请重试')
            for row in chunk['items']:
                if row['sample_role']!=sample_role: continue
                if seen>=target_start: matches.append(row)
                seen+=1
                if len(matches)>int(limit): break
            source_cursor=chunk['next_cursor']
            if len(matches)>int(limit) or not source_cursor: break
        return {**chunk,'items':matches[:int(limit)],'total':None,'total_pages':None,
                'page':int(page),'page_size':int(limit),'limit':int(limit),
                'has_next':len(matches)>int(limit),'sample_role_counts':None,'role_counts_complete':False}
    revisions = (repository.current_revision(), annotations.current_revision())
    count("role_index_requests")
    index = _cached_role_index(str(repository.path), str(annotations.path), *revisions,
        json.dumps(contract, sort_keys=True), json.dumps(selected, sort_keys=True))
    counts = _role_counts((str(repository.path), str(annotations.path), *revisions,
        json.dumps(contract, sort_keys=True), json.dumps(selected, sort_keys=True)), index)
    visible = [row for row in index if not sample_role or row[1] == sample_role]
    total = len(visible)
    if sort_order == "newest": visible.reverse()
    if int(page) > max(1, math.ceil(total/int(limit))): raise ValueError("page exceeds total_pages")
    visible = visible[(int(page)-1)*int(limit):int(page)*int(limit)]
    rows = {r["id"]:r for r in repository.get_many([r[0] for r in visible])} if include_payload else {i:{"id":i} for i,_ in visible}
    if (repository.current_revision(), annotations.current_revision()) != revisions:
        raise ValueError("素材或标注已更新，请重试")
    negative_pool_revision = open_negative_pool(repository).revision()
    if ("negative_pool_revision" in selected
            and str(selected["negative_pool_revision"]) != negative_pool_revision):
        raise ValueError("负样本池已更新，请重试")
    return {"items":[{**rows[i], "sample_role":role} for i,role in visible if i in rows],
            "total":total,"sample_role_counts":counts,"effective_label_codes":list(contract["effective_label_codes"]),
            "page":int(page),"page_size":int(limit),"limit":int(limit),"next_cursor":None,
            "total_pages":max(1,math.ceil(total/int(limit))),"repository_revision":revisions[0],"annotation_revision":revisions[1],
            "negative_confirmation_revision":annotations.task_negative_confirmation_revision(), "negative_pool_revision":negative_pool_revision}


def _iter_forward_role_ids(repository, annotations, contract, *, sample_role, query="", labels=(),
                           filters=None, sort_order="oldest", page_size=1000):
    """Yield one exact task-role selection without constructing a full-pool index."""
    if sample_role not in {"positive", "confirmed_negative", "pending_negative", "pending_review"}:
        raise ValueError("invalid sample_role")
    selected = dict(filters or {})
    if sample_role in {"positive", "confirmed_negative", "pending_negative"}:
        selected["__role_target"] = {
            "labels": list(contract.get("effective_label_codes") or []),
            "negative": sample_role != "positive",
        }
    snapshot = (repository.current_revision(), annotations.current_revision())
    cursor = ""
    while True:
        result = _role_material_page(repository, annotations, contract,
            limit=page_size, cursor=cursor, sample_role="", query=query, labels=labels,
            sort_order=sort_order, filters=selected, count_mode="deferred", defer_role_counts=True)
        if (result["repository_revision"], result["annotation_revision"]) != snapshot:
            raise ValueError("素材或正式标注已变化，请重新选择")
        for row in result["items"]:
            if row["sample_role"] == sample_role:
                yield row["id"]
        cursor = result["next_cursor"]
        if not cursor:
            break
    if (repository.current_revision(), annotations.current_revision()) != snapshot:
        raise ValueError("素材或正式标注已变化，请重新选择")


def _thumbnail_identity(row: dict) -> str:
    content_hash = str(row.get("content_sha256") or "").strip().lower()
    if len(content_hash) == 64 and all(char in "0123456789abcdef" for char in content_hash):
        return content_hash
    evidence = "|".join((
        str(row.get("id") or ""), str(row.get("etag") or ""),
        str(row.get("updated_at") or ""), str(row.get("size_bytes") or ""),
    ))
    return hashlib.sha256(evidence.encode("utf-8")).hexdigest()


def _thumbnail_path(data_dir: Path, project_id: str, row: dict, size: int) -> Path:
    project_key = hashlib.sha256(str(project_id).encode("utf-8")).hexdigest()[:20]
    root = (data_dir / "cache" / "training-thumbnails" / project_key).resolve()
    root.mkdir(parents=True, exist_ok=True)
    target = (root / f"{_thumbnail_identity(row)}-{size}.jpg").resolve()
    if target.parent != root:
        raise ValueError("thumbnail cache escaped its root")
    return target


def _write_thumbnail(source: Path, target: Path, size: int) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    os.close(descriptor)
    temp = Path(temp_name)
    try:
        with Image.open(source) as image:
            image = ImageOps.exif_transpose(image)
            image.thumbnail((size, size), Image.Resampling.LANCZOS)
            if image.mode in {"RGBA", "LA"}:
                alpha = image.getchannel("A")
                background = Image.new("RGB", image.size, "white")
                background.paste(image.convert("RGB"), mask=alpha)
                image = background
            elif image.mode != "RGB":
                image = image.convert("RGB")
            image.save(temp, format="JPEG", quality=78, optimize=False, progressive=True)
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def training_material_picker_router(
    get_project,
    data_dir_provider,
    project_path_provider=None,
    algorithm_provider=None,
    compatibility_payload_provider=None,
    review_negative_provider=None,
    actor_provider=None,
):
    from fastapi import APIRouter, HTTPException, Query
    from fastapi.responses import FileResponse, RedirectResponse

    router = APIRouter(prefix="/api/v62/projects/{project_id}/training-materials")

    def data_dir() -> Path:
        value = data_dir_provider() if callable(data_dir_provider) else data_dir_provider
        return Path(value).expanduser().resolve()

    @lru_cache(maxsize=128)
    def repository_for_path(project_path: str) -> MaterialRepository:
        """Reuse the lightweight repository object across picker and thumbnail requests.

        MaterialRepository opens short-lived SQLite connections per operation, so sharing the
        object is safe while avoiding schema/bootstrap/migration checks for every thumbnail.
        """
        return open_material_repository(Path(project_path))

    @lru_cache(maxsize=128)
    def annotation_repository_for_path(project_path: str) -> AnnotationRepository:
        return open_annotation_repository(Path(project_path))

    def materials(project_id: str) -> MaterialRepository:
        get_project(project_id)
        try:
            if project_path_provider is not None:
                project_path = Path(project_path_provider(project_id)).expanduser().resolve()
            else:
                project_path = _safe_project_path(data_dir(), project_id)
            return repository_for_path(str(project_path))
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    def evaluation_label_scope(project_id, body, algorithm=None):
        """The authoritative class scope of the declared evaluation models.

        An independent evaluation chooses models, not labels: with several target
        versions there is no ``base_version_id`` and no client label list to borrow
        a schema from. The model owner is the only authority for what those weights
        can predict, so the code set is resolved here, once, and every picker path
        that needs a label contract (browse roles, negative-pool freeze, combined
        selection, summary) uses it instead of a client claim.
        """
        from .model_metadata import frozen_weight_labels
        raw_versions = body.get('evaluation_model_version_ids')
        if raw_versions is None:
            single = str(body.get('base_version_id') or '').strip()
            model_evaluation = str(body.get('selection_purpose') or '') == 'model_evaluation'
            raw_versions = [single] if single and model_evaluation else []
        if not isinstance(raw_versions, list):
            raise ValueError('evaluation model versions must be a list')
        requested = list(dict.fromkeys(str(value).strip() for value in raw_versions
                                       if str(value or '').strip()))
        if not requested:
            return []
        if algorithm_provider is None:
            raise HTTPException(status_code=503, detail="训练标签适配服务不可用")
        if algorithm is None:
            algorithm = algorithm_provider(project_id, str(body.get('algorithm_asset_id') or '')) or {}
        versions = {str(row.get('id') or ''): row for row in algorithm.get('versions') or []}
        codes = []
        for version_id in requested:
            row = versions.get(version_id)
            if row is None:
                raise ValueError('model evaluation target versions are missing')
            frozen = [str(code) for code in (frozen_weight_labels(row) or [])]
            if not frozen:
                raise ValueError('target model has no frozen label contract')
            codes.append(frozen)
        if any(set(row) != set(codes[0]) for row in codes):
            raise ValueError('target models disagree on the frozen label contract')
        return sorted({code for row in codes for code in row})

    def evaluation_scoped_body(project_id, body, algorithm=None):
        """Bind the model-owned label scope to a picker request, or fail closed.

        A client that declares a different label set than its target models is
        refused instead of being allowed to widen or narrow the formal-negative
        scope; the authoritative codes then replace the declared list.
        """
        codes = evaluation_label_scope(project_id, body, algorithm)
        if not codes:
            return dict(body)
        declared = sorted({str(code) for code in (body.get('train_labels') or []) if str(code or '')})
        if declared and declared != codes:
            raise ValueError('训练标签范围与目标模型类别不一致，请重新选择目标模型')
        return {**body, 'train_labels': codes}

    def task_contract(project_id, body, repository):
        from .training_label_tasks import resolve_training_label_contract
        if algorithm_provider is None:
            raise HTTPException(status_code=503, detail="训练标签适配服务不可用")
        algorithm = algorithm_provider(project_id, str(body.get("algorithm_asset_id") or ""))
        if algorithm is None:
            raise HTTPException(status_code=404, detail="训练算法不存在")
        # An independent-evaluation request declares models, not labels; the model
        # owner's frozen class scope replaces any client list before the contract is
        # resolved. Negative pools are Train-only, so evaluation requests never
        # browse or freeze a pool source.
        body = evaluation_scoped_body(project_id, body, algorithm)
        # Role previews resolve canonical task labels only. Benchmark scope,
        # identity checks and admission remain in the explicit compatibility call.
        # A role preview needs the verified effective label schema, not a
        # frozen checkpoint digest. Formal training admission still hashes the
        # actual best.pt through the default contract path before execution.
        return resolve_training_label_contract(data_dir(), repository.project_path, dict(body), algorithm,
                                               require_positive_evidence=False, include_base_weight_digest=False)

    @router.get("/historical-train")
    def historical_train(project_id: str, algorithm_asset_id: str = "", version_id: str = "",
                         page: int = 1, page_size: int = 24, train_labels: list[str] = Query(default=())):
        """Page the inherited version's frozen Train set with current validity.

        The snapshot is the only source of historical membership. Each row is
        rechecked against the current material digest, formal GT, pool identity
        and formal Test protection before it can be added to this training.
        """
        from .task_runtime import ArtifactStore
        from .training_label_tasks import training_material_role
        from .training_material_usage import TrainingMaterialUsage
        from .negative_pool import open_negative_pool
        from .hard_sample_mining import frozen_test_identifiers

        try:
            page, size = int(page), int(page_size)
            if page < 1 or not 1 <= size <= 100:
                raise ValueError()
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="invalid historical train page")
        if not algorithm_asset_id or not version_id or algorithm_provider is None:
            raise HTTPException(status_code=422, detail="历史训练素材需要算法与继承版本")
        algorithm = algorithm_provider(project_id, algorithm_asset_id)
        if not isinstance(algorithm, dict):
            raise HTTPException(status_code=404, detail="算法不存在")
        version = next((row for row in algorithm.get("versions") or []
                        if str(row.get("id") or "") == version_id), None)
        if version is None:
            raise HTTPException(status_code=404, detail="继承版本不存在")
        lineage = version.get("training_lineage") if isinstance(version.get("training_lineage"), dict) else {}
        task_id = str(lineage.get("task_id") or version.get("training_job_id") or version.get("task_id") or "")
        snapshot_id = str(version.get("snapshot_id") or lineage.get("snapshot_id") or "").lower()
        repository = materials(project_id)
        version_name = str(version.get("name") or version.get("version_name") or version_id)
        unavailable = {"status": "unavailable", "version_id": version_id, "version_name": version_name, "total": 0, "page": page,
                       "page_size": size, "items": [], "eligible_on_page": 0,
                       "message": "该版本暂无可信的历史训练 Snapshot，不能构造历史素材"}
        import re
        if not task_id or not re.fullmatch(r"[0-9a-f]{64}", snapshot_id):
            return unavailable
        artifacts = ArtifactStore(data_dir() / "task_runtime" / "artifacts")
        try:
            snapshot = artifacts.read_json(task_id, "snapshot.json", default={})
        except (OSError, ValueError):
            snapshot = {}
        # The version's declared Snapshot identity must be carried by the artifact
        # itself. Every Snapshot produced by the platform writer stores
        # ``snapshot_id``; an artifact without it cannot be tied to the inherited
        # version, so it is reported as unreusable instead of being trusted.
        if (not isinstance(snapshot, dict)
                or str(snapshot.get("snapshot_id") or "").strip().lower() != snapshot_id):
            return unavailable
        roles = snapshot.get("ids") if isinstance(snapshot.get("ids"), dict) else {}
        train_ids = [str(value) for value in (roles.get("train") or snapshot.get("train_image_ids") or [])
                     if str(value or "").strip()]
        train_ids = list(dict.fromkeys(train_ids))
        snapshot_hashes = {}
        snapshot_labels = []
        for row in snapshot.get("images") or []:
            if not isinstance(row, dict):
                continue
            image_id = str(row.get("image_id") or row.get("id") or "")
            if image_id:
                snapshot_hashes[image_id] = str(row.get("content_sha256") or "").strip().lower()
        for row in snapshot.get("label_schema") or []:
            if isinstance(row, dict) and str(row.get("code") or "").strip():
                snapshot_labels.append(str(row["code"]).strip())
        labels = [str(value) for value in train_labels if str(value or "").strip()]
        if not labels:
            labels = list(dict.fromkeys(snapshot_labels))
        # Listing only needs the current canonical label scope. Full iteration
        # admission is still resolved by the formal creation owner.
        from .training_label_tasks import _project_label_catalog
        catalog_codes, _catalog_meta = _project_label_catalog(repository.project_path)
        labels = [code for code in labels if code in set(catalog_codes)]
        if not labels:
            raise HTTPException(status_code=409, detail="当前项目没有可用于核验历史素材的有效 canonical 标签")
        contract = {"effective_label_codes": labels}
        effective = labels
        total = len(train_ids)
        page_ids = train_ids[(page - 1) * size: page * size]
        if not page_ids:
            return {"status": "ok", "version_id": version_id, "snapshot_id": snapshot_id,
                    "task_id": task_id, "total": total, "page": page, "page_size": size,
                    "version_name": version_name,
                    "eligible_on_page": 0, "items": [], "effective_label_codes": effective}
        rows = repository.get_many(page_ids)
        by_id = {str(row.get("id") or ""): row for row in rows}
        annotations = open_annotation_repository(repository.project_path).get_many(page_ids)
        pool = open_negative_pool(repository)
        restricted = pool.restricted_identity(page_ids)
        blocked_ids, blocked_hashes = frozen_test_identifiers(repository.project_path)
        task_path = repository.project_path.parent.parent / "task_runtime" / "tasks.sqlite3"
        usage_evidence = "verified"
        try:
            usage = TrainingMaterialUsage(task_path).query_filter(
                project_id, algorithm_asset_id, rows, exclude_used=False, role="train")
        except (OSError, ValueError):
            usage = {"by_image_id": {}}
            # Formal Test protection also lives in the usage owner. An unreadable
            # projection must never be read as "no protected material", so every
            # row stays unreusable while the evidence is unavailable.
            usage_evidence = "unavailable"
        usage_by_id = usage.get("by_image_id") or {}
        items = []
        eligible = 0
        for image_id in page_ids:
            material = by_id.get(image_id)
            record = annotations.get(image_id) or {}
            reasons = []
            if material is None:
                reasons.append("素材已删除或不可用")
            elif (material.get("source_available") is False or material.get("_dataset_delete_claim")
                  or material.get("_material_batch_delete_claim") or material.get("deleted")
                  or material.get("deleted_at")):
                reasons.append("素材处于删除或不可用状态")
            current_hash = str((material or {}).get("content_sha256") or "").strip().lower()
            snapshot_hash = snapshot_hashes.get(image_id, "")
            if not snapshot_hash:
                reasons.append("历史 Snapshot 缺少内容摘要")
            elif material is not None and snapshot_hash != current_hash:
                reasons.append("素材内容已变化")
            if image_id in (restricted.get("member_ids") or set()):
                reasons.append("已属于公共负样本池，请在负样本选择器中按当前资格复用")
            elif image_id in (restricted.get("alias_ids") or set()):
                reasons.append("与公共负样本池成员内容相同，只能通过负样本选择器复用")
            if image_id in blocked_ids or (current_hash and current_hash in blocked_hashes):
                reasons.append("已保留为正式 Test，不能回流训练")
            state = str((usage_by_id.get(image_id) or {}).get("state") or "")
            if state == "test_reserved" or (usage_by_id.get(image_id) or {}).get("benchmark_protected"):
                reasons.append("已保留为独立 Test，不能回流训练")
            if usage_evidence != "verified":
                reasons.append("训练使用证据暂不可读取，无法核验独立 Test 保护")
            candidate = {
                **(material or {}), "id": image_id,
                "annotation_state": record.get("annotation_state", "unannotated"),
                "boxes": record.get("boxes") or [],
                "annotation_scope": record.get("annotation_scope") or [],
                "annotation_version": int(record.get("version") or 0),
                "annotation_hash": str(record.get("content_digest") or ""),
                "annotation_source_content_sha256": str(record.get("source_content_sha256") or ""),
            }
            role = training_material_role(candidate, contract)["role"] if material is not None else "pending_review"
            if material is not None and not reasons:
                if role != "positive":
                    reasons.append("当前正式标注不再构成该训练目标的正样本")
            reusable = not reasons
            if reusable:
                eligible += 1
            items.append({
                "id": image_id,
                "filename": str((material or {}).get("filename") or ""),
                "content_sha256": current_hash,
                "snapshot_content_sha256": snapshot_hash,
                "annotation_state": candidate["annotation_state"],
                "box_count": int((material or {}).get("box_count") or len(candidate["boxes"])),
                "labels": sorted({str(box.get("label") or box.get("code") or "").strip()
                                  for box in candidate["boxes"] if str(box.get("label") or box.get("code") or "").strip()}),
                "sample_role": role,
                "training_usage": {key: (usage_by_id.get(image_id) or {}).get(key)
                                   for key in ("state", "training_task_count", "benchmark_protected")},
                "reusable": reusable,
                "reasons": reasons,
            })
        return {"status": "ok", "version_id": version_id, "snapshot_id": snapshot_id,
                "task_id": task_id, "total": total, "page": page, "page_size": size,
                "version_name": version_name,
                "eligible_on_page": eligible, "items": items,
                "effective_label_codes": effective,
                "usage_evidence": usage_evidence,
                "source": "frozen_training_snapshot_train"}

    @router.post("/history")
    def picker_history(project_id: str, payload: dict):
        from .training_material_usage import TrainingMaterialUsage
        repository = materials(project_id)
        row = repository.get(str(payload.get("image_id") or ""))
        if row is None: raise HTTPException(status_code=404, detail="素材不存在")
        task_path = repository.project_path.parent.parent / "task_runtime" / "tasks.sqlite3"
        fact = TrainingMaterialUsage(task_path).query_filter(project_id, str(payload.get("algorithm_asset_id") or ""), [row], exclude_used=False)
        detail = fact["by_image_id"].get(row["id"], {"state":"unknown","task_ids":[]})
        records = detail.get("history_details") or []
        try:
            page, size = int(payload.get("page") or 1), int(payload.get("page_size") or 20)
            if page < 1 or not 1 <= size <= 100: raise ValueError()
        except (ValueError,TypeError): raise HTTPException(status_code=422,detail="invalid history page")
        records.sort(key=lambda r:(r["task_id"],r["role"]),reverse=True)
        exposed_ids=sorted({r["task_id"] for r in records if r["role"]=="train" and r["evidence"]>=2})
        possible_ids=sorted({r["task_id"] for r in records if r["role"]=="train" and r["evidence"]==1})
        visible = records[(page-1)*size:page*size]
        task_ids=sorted({r["task_id"] for r in visible})
        tasks, legacy_trace, last_completed = {}, [], None
        if task_path.is_file():
            with closing(observe_connection(connect_sqlite(task_path.resolve().as_uri()+"?mode=ro", uri=True, timeout=5))) as db:
                db.row_factory=sqlite3.Row
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='tasks'").fetchone():
                    if not records:
                        legacy_trace=[dict(r) for r in db.execute("SELECT task_id,status,created_at,finished_at FROM tasks WHERE project_id=? AND kind='TRAINING' ORDER BY created_at DESC,task_id DESC LIMIT 20",(project_id,))]
                    for task in db.execute("SELECT task_id,status,stage,created_at,finished_at FROM tasks WHERE project_id=? AND task_id IN (SELECT value FROM json_each(?))", (project_id,json.dumps(task_ids))):
                        tasks[task["task_id"]]=dict(task)
                    last_completed=db.execute("SELECT MAX(finished_at) FROM tasks WHERE project_id=? AND task_id IN (SELECT value FROM json_each(?))",(project_id,json.dumps(exposed_ids))).fetchone()[0]
        algorithms = {}
        if algorithm_provider:
            for aid in {r["algorithm_id"] for r in visible}:
                algorithms[aid]=algorithm_provider(project_id,aid) or {}
        items=[]
        for record in visible:
            algorithm=algorithms.get(record["algorithm_id"],{})
            versions=[]
            for version in algorithm.get("versions") or []:
                lineage=version.get("training_lineage") or {}
                if str(version.get("training_job_id") or lineage.get("task_id") or "") != record["task_id"]: continue
                snapshot=str(version.get("snapshot_id") or lineage.get("snapshot_id") or "")
                if snapshot and snapshot != record["snapshot_id"]: continue
                versions.append({"id":version.get("id"),"name":version.get("name") or version.get("version_name")})
            items.append({**record,**tasks.get(record["task_id"],{}),"algorithm_name":algorithm.get("name") or record["algorithm_id"],
                          "version_id":versions[0]["id"] if len(versions)==1 else None,"versions":versions})
        return {**{k:v for k,v in detail.items() if k not in {"history_details","task_ids"}},"coverage":fact["coverage"],
                "legacy_trace":legacy_trace,"items":items,"page":page,"page_size":size,"total":len(records),
                "summary":{"training_task_count":len(exposed_ids),"possible_training_task_count":len(possible_ids),
                           "last_completed_at":last_completed,"algorithm_ids":sorted({r["algorithm_id"] for r in records}),
                           "evidence_scope":"known_indexed_evidence"},"revision":fact["revision"]}

    @router.get("/revision")
    @stage("training.picker_revision")
    def picker_revision(project_id: str, algorithm_asset_id: str = ""):
        from .training_material_usage import TrainingMaterialUsage
        repository = materials(project_id)
        annotations = annotation_repository_for_path(str(repository.project_path))
        usage_revision = TrainingMaterialUsage(repository.project_path.parent.parent / "task_runtime" / "tasks.sqlite3").read_revision()
        return {"repository_revision":repository.current_revision(), "annotation_revision":annotations.current_revision(), "usage_revision":usage_revision, "negative_confirmation_revision":annotations.task_negative_confirmation_revision(), "negative_pool_revision":open_negative_pool(repository).revision()}

    @router.post("/page")
    def scoped_picker_page(project_id: str, payload: dict):
        repository = materials(project_id)
        annotations = annotation_repository_for_path(str(repository.project_path))
        try:
            size = int(payload.get("page_size") or DEFAULT_PAGE_SIZE)
            if not 1 <= size <= MAX_PAGE_SIZE: raise ValueError("invalid page_size")
            body, usage = _usage_filters(repository, {"browse_only": True, **payload})
            usage_revision = usage['revision']
            page_number = int(body.get("page") or 1)
            result = _gt_material_filter_page(repository, annotations, limit=size, page=page_number,
                query=str(body.get("query") or ""), labels=_normalize_labels(body.get("labels")),
                include_payload=True, sort_order=str(body.get("sort_order") or "newest"),filters=body,
                exclude_pool_identities=str(body.get("role") or "") == "test",
                count_mode=str(body.get("count_mode") or "exact"))
            usage = _page_usage_facts(repository,body,result["items"])
            if usage['revision'] != usage_revision:
                raise ValueError('训练历史已更新，请重试素材查询')
            truth = annotations.get_many([r["id"] for r in result["items"]])
            return {"items":[{**_public_picker_material(project_id,r,truth.get(r["id"],{})),
                    "training_usage":_public_usage_fact(usage["by_image_id"].get(r["id"],{"state":"unknown"}), str(body.get("algorithm_asset_id") or ""))} for r in result["items"]],
                    "total":result["total"],"page":page_number,"page_size":size,
                    "has_next":result["has_next"],
                    "total_pages":(max(1,math.ceil(result["total"]/size)) if result["total"] is not None else None),
                    "negative_pool_scope":_negative_pool_scope(body),
                    "repository_revision":result["material_revision"],"annotation_revision":result["annotation_revision"],"usage_revision":usage["revision"]}
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @router.post("/role-page")
    def training_role_page(project_id: str, payload: dict):
        repository = materials(project_id)
        annotations = annotation_repository_for_path(str(repository.project_path))
        try:
            limit = int(payload.get("page_size") or payload.get("limit") or DEFAULT_PAGE_SIZE)
            if not 1 <= limit <= MAX_PAGE_SIZE:
                raise ValueError("page_size exceeds page limit")
            # Browsing negative pools for an independent evaluation resolves the
            # real target-model class scope; the client cannot supply it.
            payload = evaluation_scoped_body(project_id, payload)
            payload, usage = _usage_filters(repository, {"browse_only": True, **payload})
            usage_revision = usage['revision']
            contract = task_contract(project_id, payload, repository)
            result = _role_material_page(repository, annotations, contract,
                query=str(payload.get("query") or ""), labels=_normalize_labels(payload.get("labels")),
                sample_role=str(payload.get("sample_role") or ""), page=int(payload.get("page") or 1), limit=limit,
                sort_order=str(payload.get("sort_order") or "oldest"), filters=payload,
                defer_role_counts=payload.get("defer_role_counts") is True,
                count_mode=str(payload.get("count_mode") or "exact"))
            usage = _page_usage_facts(repository,payload,result["items"])
            if usage['revision'] != usage_revision:
                raise ValueError('训练历史已更新，请重试素材查询')
            result["usage_revision"] = usage["revision"]
            truth = annotations.get_many([row["id"] for row in result["items"]])
            if (repository.current_revision(), annotations.current_revision()) != (result["repository_revision"], result["annotation_revision"]):
                raise ValueError("素材或标注已更新，请重试")
            from .training_label_tasks import training_material_role
            visible = []
            for row in result["items"]:
                annotation = truth.get(row["id"], {})
                issue = None
                if row["sample_role"] == "pending_review":
                    candidate = {**row, "annotation_state":annotation.get("annotation_state", "unannotated"),
                        "boxes":annotation.get("boxes") or [], "annotation_scope":annotation.get("annotation_scope") or []}
                    issue = training_material_role(candidate, contract).get("scope_issue")
                visible.append({**_public_picker_material(project_id, row, annotation),
                    "training_usage": _public_usage_fact(usage["by_image_id"].get(row["id"], {"state":"unknown"}), str(payload.get("algorithm_asset_id") or "")),
                    "sample_role": row["sample_role"],
                    "sample_role_issue_type": str((issue or {}).get("issue_type") or ""),
                    "annotation_version": int(annotation.get("version") or 0),
                    "source_content_sha256": str(row.get("content_sha256") or "")})
            result["items"] = visible
            result["negative_pool_scope"] = _negative_pool_scope(payload)
            return result
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @stage("training.negative_plan")
    def negative_plan(project_id, payload):
        from .training_label_tasks import (task_negative_confirmable, task_partial_scope_confirmable, task_negative_identity,
            task_negative_context, training_material_role, _ORIGINAL_SELECTED_PROJECT_IMAGES)
        repository = materials(project_id)
        annotations = open_annotation_repository(repository.project_path)
        revisions = (repository.current_revision(), annotations.current_revision())
        contract = task_contract(project_id, payload, repository)
        explicit_ids = _normalize_selection_ids([*(payload.get("train_image_ids") or []),
            *(payload.get("val_image_ids") or []), *(payload.get("selected_image_ids") or []), *(payload.get("image_ids") or []),
        ])
        train_reference = str(payload.get("train_selection_ref") or "").strip()
        frozen_train_ids: list[str] = []
        if train_reference:
            # The negative evidence owners consume a frozen train selection by
            # reference. The browser no longer materializes the whole member
            # list: this owner expands the same immutable manifest under the
            # freeze's own context/revision fence, and the digest below binds
            # the expanded identities together with the reference itself.
            from .training_selection_reference import read_selection, selection_context
            frozen_train_ids = read_selection(
                data_dir(), train_reference,
                selection_context(data_dir(), project_id, payload, "train"),
            )
        ids = _normalize_selection_ids([*explicit_ids, *frozen_train_ids])
        test_reference = str(payload.get("test_selection_ref") or "").strip()
        frozen_test_ids: list[str] = []
        if test_reference:
            # The frozen independent Test is validated as a real cohort, not only
            # carried as a string: project, algorithm, base version, role, the
            # five evidence revisions and the exact members must still match.
            from .training_selection_reference import read_selection, selection_context
            frozen_test_ids = read_selection(
                data_dir(), test_reference,
                selection_context(data_dir(), project_id, payload, "test"),
            )
        rows = _ORIGINAL_SELECTED_PROJECT_IMAGES(repository, repository.project_path, ids)
        counts = dict(positive=0, confirmed_negative=0, pending_negative=0, pending_review=0)
        pending, pending_negatives, pending_partials, problems = [], [], [], []
        confirmed_receipts = {item.get("receipt_id") for item in contract.get("task_negative_confirmations") or []}
        pending_receipt_ids = set()
        labels = list(contract["effective_label_codes"])
        label_set = set(labels)
        class_images = {code: 0 for code in labels}
        class_boxes = {code: 0 for code in labels}
        full, partial = 0, 0
        partial_preview = []
        for row in rows:
            result = training_material_role(row, contract)
            role = result["role"]
            if role == "pending_review" and task_negative_confirmable(row, contract):
                role = "pending_negative"
                evidence = task_negative_identity(row, contract)
                pending.append(evidence)
                pending_negatives.append(evidence)
                pending_receipt_ids.add(evidence["receipt_id"])
            elif role == "pending_review" and task_partial_scope_confirmable(row, contract):
                # A missing target is not grounds to erase the already valid
                # positive boxes. The receipt only covers this task's scope.
                role = "positive"
                evidence = task_negative_identity(row, contract)
                pending.append(evidence)
                pending_partials.append(evidence)
                pending_receipt_ids.add(evidence["receipt_id"])
            counts[role] += 1
            if role == "positive":
                per_image = {}
                for box in row.get("boxes") or []:
                    code = str(box.get("label") or box.get("code") or "").strip()
                    if code in label_set:
                        per_image[code] = per_image.get(code, 0) + 1
                        class_boxes[code] += 1
                for code in per_image:
                    class_images[code] += 1
                if len(per_image) == len(labels):
                    full += 1
                elif per_image:
                    partial += 1
                    # Even when persisted GT already covers the missing
                    # classes, this partial-positive batch receives explicit
                    # task approval; this never widens formal GT.
                    evidence = task_negative_identity(row, contract)
                    if (evidence["receipt_id"] not in confirmed_receipts
                            and evidence["receipt_id"] not in pending_receipt_ids):
                        pending.append(evidence)
                        pending_partials.append(evidence)
                        pending_receipt_ids.add(evidence["receipt_id"])
                    if len(partial_preview) < 8:
                        image_id = str(row.get("id") or row.get("image_id") or "")
                        partial_preview.append({"image_id": image_id,
                            "image_url": f"/api/v62/projects/{project_id}/training-materials/{image_id}/thumbnail",
                            "label_box_counts": per_image,
                            "missing_label_codes": sorted(label_set - set(per_image))})
            elif role == "pending_review" and len(problems) < 10:
                issue = result.get("scope_issue") or {}
                problems.append({"image_id": str(row.get("id") or row.get("image_id") or ""),
                    "issue_type": str(issue.get("issue_type") or "invalid_ground_truth"),
                    "missing_label_codes": list(issue.get("missing_label_codes") or [])})
        if revisions != (repository.current_revision(), annotations.current_revision()):
            raise ValueError("素材或正式标注在样本检查期间发生变化，请重新检查")
        pool_selected = set()
        try:
            from .negative_pool import open_negative_pool
            pool_selected = open_negative_pool(repository).scoped_member_ids(ids, scope="project")
        except Exception:
            # Display-only split; creation/freeze still validates pool identity
            # and negative qualification through the formal owners.
            pool_selected = set()
        coverage = {"selected_count": len(rows), "eligible_count": len(rows) - counts["pending_review"],
            "full_coverage_count": full, "partial_coverage_count": partial,
            "zero_target_count": counts["confirmed_negative"] + counts["pending_negative"],
            "pool_selected_count": len(pool_selected),
            "ordinary_selected_count": len(rows) - len(pool_selected),
            "classes": [{"code": code, "image_count": class_images[code], "box_count": class_boxes[code]} for code in labels],
            "partial_preview": partial_preview, "problems": problems,
            "pending_negative_count": len(pending_negatives),
            "pending_partial_count": len(pending_partials),
            "pending_negative_preview": pending_negatives,
            "material_revision": revisions[0], "annotation_revision": revisions[1],
            "test_selection_count": len(frozen_test_ids)}
        digest = hashlib.sha256(json.dumps({"context":task_negative_context(contract),
            "base_version_id":str(payload.get("base_version_id") or ""),
            "test_image_ids":sorted(_normalize_selection_ids(payload.get("test_image_ids") or [])),
            # An independent-Test frozen reference is part of the previewed scope:
            # switching it must invalidate an already issued proof digest instead of
            # letting a receipt confirm against a different Test cohort.
            **({"test_selection_ref":str(payload.get("test_selection_ref"))} if payload.get("test_selection_ref") else {}),
            **({"test_selection_ids":sorted(frozen_test_ids)} if frozen_test_ids else {}),
            "revisions": revisions, "selected":sorted(ids),
            **({"rebind_train_reference":payload["rebind_train_reference"]} if payload.get("rebind_train_reference") else {}),
            **({"train_selection_ref":train_reference} if train_reference else {}),
            "identities":[task_negative_identity(row, contract) for row in rows], "pending":pending}, sort_keys=True).encode()).hexdigest()
        return repository, contract, counts, pending, digest, coverage

    @router.post("/negative-preview")
    def negative_preview(project_id: str, payload: dict):
        try:
            _, contract, counts, pending, digest, coverage = negative_plan(project_id, payload)
            offset = int(payload.get("preview_offset") or 0)
            if offset < 0:
                raise ValueError("invalid negative preview offset")
            previews = coverage.pop("pending_negative_preview")
            return {"counts":counts, "pending_count":coverage["pending_negative_count"],
                    "pending_scope_count":coverage["pending_partial_count"],
                    "preview_offset":offset, "preview_size":20,
                    "pending_preview":[{**e,"image_url":f"/api/v62/projects/{project_id}/training-materials/{e['image_id']}/thumbnail"} for e in previews[offset:offset+20]],
                    "base_training_mode":contract.get("base_training_mode", "mother_model_init"),
                    "proof_digest":digest, "effective_label_codes":contract["effective_label_codes"], "coverage":coverage}
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @router.post("/confirm-negatives")
    def confirm_negatives(project_id: str, payload: dict, request: Request):
        if payload.get("confirmed") is not True:
            raise HTTPException(status_code=422, detail="explicit confirmation required")
        if actor_provider is None:
            raise HTTPException(status_code=503, detail="authenticated actor unavailable")
        actor = actor_provider(request, project_id)
        try:
            from .training_label_tasks import task_negative_context
            from .material_repository import material_annotation_lifecycle_fence
            repository = materials(project_id)
            with material_annotation_lifecycle_fence(repository.project_path):
                repository, contract, counts, pending, digest, _ = negative_plan(project_id, payload)
                if payload.get("proof_digest") != digest:
                    raise HTTPException(status_code=409, detail="素材或标注已变化，请重新检查并确认")
                if counts["pending_review"]:
                    raise ValueError("存在失效或无效标注，不能确认为负样本")
                reference = payload.get('rebind_train_reference')
                rebound = {}
                if reference:
                    from .training_selection_reference import freeze_selection, read_selection, selection_context
                    before = selection_context(data_dir(), project_id, payload)
                    source_ids = read_selection(data_dir(), reference, before, required_scope={"sample_role": ""})
                receipts = open_annotation_repository(repository.project_path).confirm_task_negatives(
                    task_negative_context(contract), pending, actor)
                if reference:
                    after = selection_context(data_dir(), project_id, payload)
            if reference and before['revisions'][:4] == after['revisions'][:4]:
                # Carry forward the exact prior IDs only through this explicit confirmation.
                rebound = freeze_selection(data_dir(), after, source_ids)
            return {"confirmed_count":len(receipts), "receipt_ids":receipts, **rebound}
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @router.post("/review-negative")
    def review_negative(project_id: str, payload: dict, request: Request):
        if payload.get("confirmed") is not True:
            raise HTTPException(status_code=422, detail="explicit review confirmation required")
        items = payload.get("items")
        if not isinstance(items, list) or not 1 <= len(items) <= 50 or not all(isinstance(i, dict) for i in items):
            raise HTTPException(status_code=422, detail="review items must contain 1 to 50 images")
        if len({str(i.get("image_id") or "") for i in items}) != len(items):
            raise HTTPException(status_code=422, detail="duplicate review image ids")
        repository = materials(project_id)
        try:
            contract = task_contract(project_id, payload, repository)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        if review_negative_provider is None:
            raise HTTPException(status_code=503, detail="formal annotation review unavailable")
        actor = actor_provider(request, project_id) if actor_provider else {}
        succeeded, failures = [], []
        for item in items:
            image_id = str(item.get("image_id") or "")
            try:
                review_negative_provider(project_id, item, list(contract["effective_label_codes"]), actor)
                succeeded.append(image_id)
            except Exception as error:
                if not hasattr(error, "status_code") and not isinstance(error, ValueError):
                    raise
                failures.append({"image_id": image_id, "status_code": getattr(error, "status_code", 422),
                                 "message": str(getattr(error, "detail", str(error)))})
        return {"succeeded": succeeded, "failures": failures, "effective_label_codes": contract["effective_label_codes"]}

    @router.post("/review-scopes")
    def review_missing_scopes(project_id: str, payload: dict, request: Request):
        """Human-attested, per-image review of missing labels on existing formal GT.

        Never infer that an unlabelled image is empty. Every image must already
        have valid formal GT, and the exact missing codes are recomputed from
        authoritative GT rather than accepted from the browser.
        """
        if payload.get("confirmed") is not True:
            raise HTTPException(status_code=422, detail="explicit human review confirmation required")
        items = payload.get("items")
        if not isinstance(items, list) or not 1 <= len(items) <= 50 or not all(isinstance(item, dict) for item in items):
            raise HTTPException(status_code=422, detail="review items must contain 1 to 50 images")
        ids = [str(item.get("image_id") or "").strip() for item in items]
        if any(not image_id for image_id in ids) or len(set(ids)) != len(ids):
            raise HTTPException(status_code=422, detail="review image ids must be unique and nonempty")
        if actor_provider is None or review_negative_provider is None:
            raise HTTPException(status_code=503, detail="authenticated formal review unavailable")
        material_revision = payload.get("expected_material_revision")
        annotation_revision = payload.get("expected_annotation_revision")
        if any(isinstance(value, bool) or not isinstance(value, int) or value < 0
               for value in (material_revision, annotation_revision)):
            raise HTTPException(status_code=422, detail="material and GT revisions are required")
        repository = materials(project_id)
        annotations = annotation_repository_for_path(str(repository.project_path))
        try:
            contract = task_contract(project_id, payload, repository)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        actor = actor_provider(request, project_id)
        if not str((actor or {}).get("actor_id") or "").strip():
            raise HTTPException(status_code=401, detail="authenticated reviewer required")
        revisions = (material_revision, annotation_revision)
        if revisions != (repository.current_revision(), annotations.current_revision()):
            raise HTTPException(status_code=409, detail="material or GT revision changed; refresh the review")
        materials_by_id = {row["id"]: row for row in repository.get_many(ids)}
        annotations_by_id = annotations.get_many(ids)
        if revisions != (repository.current_revision(), annotations.current_revision()):
            raise HTTPException(status_code=409, detail="material or GT revision changed during review")

        from .training_label_tasks import training_material_role
        allowed = set(contract["effective_label_codes"])
        succeeded, failures = [], []
        for item, image_id in zip(items, ids):
            try:
                codes = item.get("reviewed_label_codes")
                if (not isinstance(codes, list) or not codes or
                        any(not isinstance(code, str) or not code.strip() for code in codes) or
                        len(set(codes)) != len(codes) or not set(codes) <= allowed):
                    raise ValueError("reviewed labels must be explicit active task labels")
                material = materials_by_id.get(image_id)
                annotation = annotations_by_id.get(image_id)
                if material is None or annotation is None:
                    raise ValueError("formal material and GT must exist before batch review")
                source_hash = str(item.get("source_content_sha256") or "").strip().lower()
                expected = item.get("expected_version")
                if (not isinstance(expected, int) or isinstance(expected, bool) or
                        expected < 0 or len(source_hash) != 64 or
                        any(char not in "0123456789abcdef" for char in source_hash) or
                        source_hash != str(material.get("content_sha256") or "").strip().lower() or
                        expected != int(annotation.get("version") or 0)):
                    raise ValueError("material or GT version changed; reopen the image")
                row = {**material, "annotation_state": annotation.get("annotation_state"),
                       "annotation_scope": annotation.get("annotation_scope") or [],
                       "boxes": annotation.get("boxes") or [],
                       "annotation_version": annotation.get("version")}
                issue = training_material_role(row, contract).get("scope_issue")
                if (not issue or issue.get("issue_type") != "partial_review_scope" or
                        set(issue.get("missing_label_codes") or []) != set(codes)):
                    raise ValueError("only the current, exact missing formal GT scope can be batch reviewed")
                if any(str(box.get("label") or box.get("code") or "") in set(codes)
                       for box in annotation.get("boxes") or []):
                    raise ValueError("existing target boxes require individual annotation review")
                review_negative_provider(project_id, item, sorted(codes), actor)
                succeeded.append(image_id)
            except Exception as error:
                if not hasattr(error, "status_code") and not isinstance(error, ValueError):
                    raise
                failures.append({"image_id": image_id, "status_code": getattr(error, "status_code", 422),
                                 "message": str(getattr(error, "detail", str(error)))})
        return {"succeeded": succeeded, "failures": failures,
                "effective_label_codes": contract["effective_label_codes"]}

    def scope_review_owner(project_id, request):
        if actor_provider is None or review_negative_provider is None:
            raise HTTPException(status_code=503, detail="authenticated formal review unavailable")
        actor = actor_provider(request, project_id)
        reviewer_id = str((actor or {}).get("actor_id") or "").strip()
        if not reviewer_id:
            raise HTTPException(status_code=401, detail="authenticated reviewer required")
        return actor, reviewer_id

    @router.post("/review-scope-plans")
    def plan_scope_review(project_id: str, payload: dict, request: Request):
        """Freeze all selected training issues before any human GT attestation.

        Full-filter/cross-page selection is resolved against the *server's*
        compatibility projection. Non-scope issues remain blocked and visible;
        they can never be converted into formal absence evidence by bulk action.
        """
        from .training_label_tasks import training_material_role
        _, reviewer_id = scope_review_owner(project_id, request)
        repository = materials(project_id)
        annotations = annotation_repository_for_path(str(repository.project_path))
        expected = (payload.get('expected_material_revision'), payload.get('expected_annotation_revision'))
        if any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in expected):
            raise HTTPException(422, detail="material and GT revisions are required")
        algorithm = algorithm_provider(project_id, str(payload.get('algorithm_asset_id') or '')) if algorithm_provider else None
        if algorithm is None:
            raise HTTPException(404, detail="training algorithm unavailable")
        if not isinstance(payload.get('selection'), dict):
            raise HTTPException(422, detail="selection must be a review scope object")
        if payload['selection'].get('previous_execution_task_id'):
            raise HTTPException(422, detail="prior deletion selections cannot be used for formal GT review")
        try:
            ids = _normalize_selection_ids(payload.get('train_image_ids') or [])
            request_payload = {**payload, 'train_image_ids':ids,
                               'test_image_ids':_normalize_selection_ids(payload.get('test_image_ids') or [])}
            if compatibility_payload_provider:
                request_payload = compatibility_payload_provider(project_id, algorithm, request_payload)
            projection = evaluate_training_compatibility_projection(
                data_dir(), repository.project_path, request_payload, algorithm)
            chosen = resolve_training_compatibility_selection(projection, payload)['matching_image_ids']
            if not chosen:
                raise ValueError('请先勾选需要人工补审的训练问题素材')
            if len(chosen) > MAX_SELECTION_SUMMARY_IDS:
                raise ValueError('人工补审范围超过单次冻结上限')
            contract = task_contract(project_id, payload, repository)
            codes = set(contract['effective_label_codes'])
            if codes != set(projection.label_contract.get('effective_label_codes') or codes):
                raise ValueError('训练类别契约已变化，请重新预检')
            issues_by_id = {}
            for issue in projection.issues:
                issues_by_id.setdefault(str(issue['image_id']), []).append(issue)
            items = []
            for offset in range(0, len(chosen), 500):
                chunk = chosen[offset:offset + 500]
                by_material = {row['id']:row for row in repository.get_many(chunk)}
                by_annotation = annotations.get_many(chunk)
                for image_id in chunk:
                    issues = issues_by_id.get(image_id, [])
                    row = by_material.get(image_id)
                    gt = by_annotation.get(image_id)
                    problem = ''
                    missing = sorted({str(code) for issue in issues for code in issue.get('missing_label_codes') or []})
                    if not issues or any(issue.get('issue_type') != 'partial_review_scope' for issue in issues):
                        problem = '存在非审核范围类问题，请逐张修复或排除'
                    elif not row or not gt:
                        problem = '素材或正式 GT 不存在，不能批量确认'
                    elif not missing or not set(missing) <= codes:
                        problem = '待审类别与本次训练类别不一致'
                    else:
                        candidate = {**row, 'annotation_state':gt.get('annotation_state'),
                            'boxes':gt.get('boxes') or [], 'annotation_scope':gt.get('annotation_scope') or [],
                            'annotation_version':gt.get('version')}
                        scope = training_material_role(candidate, contract).get('scope_issue')
                        if (not scope or scope.get('issue_type') != 'partial_review_scope'
                                or set(scope.get('missing_label_codes') or []) != set(missing)
                                or any(str(box.get('label') or box.get('code') or '') in set(missing)
                                       for box in gt.get('boxes') or [])):
                            problem = '正式 GT 与待补审范围不一致，请单张核验'
                    source_sha = str((row or {}).get('content_sha256') or '').strip().lower()
                    if not problem and (len(source_sha) != 64 or any(c not in '0123456789abcdef' for c in source_sha)):
                        problem = '原图摘要无效，请修复来源'
                    items.append({'image_id':image_id, 'status':'blocked' if problem else 'pending',
                        'reviewed_label_codes':missing if not problem else [],
                        'expected_version':int(gt.get('version') or 0) if gt else None,
                        'source_content_sha256':source_sha, 'message':problem})
            if expected != (repository.current_revision(), annotations.current_revision()):
                raise HTTPException(409, detail="material or GT changed while freezing review; repeat preflight")
            return TrainingScopeReviewPlans(repository.project_path).create(
                project_id=project_id, actor_id=reviewer_id, request=payload,
                contract_codes=codes, material_revision=expected[0],
                annotation_revision=expected[1], items=items)
        except ValueError as error:
            status = 409 if 'STALE' in str(error) or 'CHANGED' in str(error) else 422
            raise HTTPException(status_code=status, detail=str(error)) from error

    @router.get("/review-scope-plans/{task_id}")
    def read_scope_review_plan(project_id: str, task_id: str, request: Request):
        _, reviewer_id = scope_review_owner(project_id, request)
        repository = materials(project_id)
        try:
            return TrainingScopeReviewPlans(repository.project_path).read(
                task_id, project_id=project_id, actor_id=reviewer_id)
        except LookupError as error:
            raise HTTPException(404, detail=str(error)) from error

    @router.get("/review-scope-plans/{task_id}/results")
    def list_scope_review_results(project_id: str, task_id: str, request: Request,
                                  state: str = 'problems', cursor: int = 0, limit: int = 50):
        _, reviewer_id = scope_review_owner(project_id, request)
        repository = materials(project_id)
        try:
            return TrainingScopeReviewPlans(repository.project_path).results(
                task_id, project_id=project_id, actor_id=reviewer_id,
                state=state, cursor=cursor, limit=limit)
        except LookupError as error:
            raise HTTPException(404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(422, detail=str(error)) from error

    @router.post("/review-scope-plans/{task_id}/execute")
    def execute_scope_review_plan(project_id: str, task_id: str, payload: dict, request: Request):
        if payload.get('confirmed') is not True:
            raise HTTPException(422, detail="explicit human review confirmation required")
        try:
            limit = int(payload.get('max_items', 20))
            if isinstance(payload.get('max_items'), bool) or not 1 <= limit <= 50:
                raise ValueError('review step must contain 1 to 50 images')
        except (ValueError, TypeError) as error:
            raise HTTPException(422, detail='review step must contain 1 to 50 images') from error
        actor, reviewer_id = scope_review_owner(project_id, request)
        repository = materials(project_id)
        annotations = annotation_repository_for_path(str(repository.project_path))
        plans = TrainingScopeReviewPlans(repository.project_path)
        try:
            metadata = plans.metadata(task_id, project_id=project_id, actor_id=reviewer_id)
        except LookupError as error:
            raise HTTPException(404, detail=str(error)) from error
        frozen_request = json.loads(metadata['request_json'])
        try:
            contract = task_contract(project_id, frozen_request, repository)
        except ValueError as error:
            raise HTTPException(409, detail=str(error)) from error
        if set(contract['effective_label_codes']) != set(json.loads(metadata['contract_codes_json'])):
            raise HTTPException(409, detail="training label contract changed; create a new review plan")

        from .training_label_tasks import training_material_role
        def review_one(plan, item):
            # Saving formal GT also updates the material's derived annotation
            # projection and bumps the pool revision. Never compare subsequent
            # steps with the *initial global* revision: each frozen source hash,
            # original GT version and current per-image validity is the CAS.
            image_id = item['image_id']
            row, gt = repository.get(image_id), annotations.get(image_id)
            if not row or not gt:
                raise ValueError('material or formal GT no longer exists')
            sha = item['source_content_sha256']
            previous_gt_source = str(row.get('annotation_source_content_sha256') or '').strip().lower()
            if (len(sha) != 64 or sha != str(row.get('content_sha256') or '').strip().lower()
                    or (previous_gt_source and previous_gt_source != sha)
                    or row.get('processing_status') != 'processed'
                    or row.get(DATASET_DELETE_CLAIM_FIELD) or row.get(MATERIAL_BATCH_DELETE_CLAIM_FIELD)
                    or row.get('source_available') is False or any(row.get(flag) for flag in
                        ('annotation_needs_review','external_annotation_needs_review','needs_review'))):
                raise ValueError('material source changed or requires individual review')
            codes = set(item['reviewed_label_codes'])
            if not codes or not codes <= set(contract['effective_label_codes']):
                raise ValueError('frozen review labels are invalid')
            if int(gt.get('version') or 0) != item['expected_version']:
                # A crash after formal-GT commit but before plan progress commit
                # is retried by reconciling that *same actor's* durable evidence.
                evidence = annotations.negative_review_evidence(
                    image_id, item['expected_version'], reviewer_id, sorted(codes), sha)
                if (evidence and int(gt.get('version') or 0) == evidence['annotation_version']
                        and gt.get('content_digest') == evidence['annotation_digest']):
                    return
                raise ValueError('formal GT version changed; reopen this image')
            candidate = {**row, 'annotation_state':gt.get('annotation_state'),
                         'annotation_scope':gt.get('annotation_scope') or [], 'boxes':gt.get('boxes') or [],
                         'annotation_version':gt.get('version')}
            issue = training_material_role(candidate, contract).get('scope_issue')
            if (not issue or issue.get('issue_type') != 'partial_review_scope'
                    or set(issue.get('missing_label_codes') or []) != codes
                    or any(str(box.get('label') or box.get('code') or '') in codes for box in gt.get('boxes') or [])):
                raise ValueError('GT no longer has the exact missing review scope')
            review_negative_provider(project_id, item, sorted(codes), actor)

        try:
            return plans.execute(task_id, project_id=project_id, actor_id=reviewer_id,
                                 limit=limit, reviewer=review_one)
        except LookupError as error:
            raise HTTPException(404, detail=str(error)) from error

    @router.get("")
    def list_training_materials(
        project_id: str,
        cursor: str | None = None,
        limit: int = DEFAULT_PAGE_SIZE,
        page: int | None = None,
        page_size: int | None = None,
        query: str = "",
        label: list[str] | None = Query(default=None),
        sort_order: str = "oldest",
        storage_source_id: list[str] | None = Query(default=None),
        negative_pool_only: bool = False,
        negative_pool_scope: str = "",
        negative_category_id: list[str] | None = Query(default=None),
        annotation_state: str = "", created_from: str = "", created_to: str = "",
        usage_state: str = "", algorithm_asset_id: str = "", history_policy: str = "new_for_algorithm", role: str = "train", history_scope: str = "",
        count_mode: str = "exact",
        label_mode: str = "any",
    ):
        numbered = page is not None or page_size is not None
        requested_page = int(page or 1) if numbered else None
        requested_size = int(page_size if page_size is not None else limit)
        if not 1 <= requested_size <= MAX_PAGE_SIZE:
            raise HTTPException(status_code=422, detail=f"limit must be between 1 and {MAX_PAGE_SIZE}")
        if count_mode not in {"exact", "deferred"}:
            raise HTTPException(status_code=422, detail="count_mode must be exact or deferred")
        repository = materials(project_id)
        annotation_repository = annotation_repository_for_path(
            str(repository.project_path)
        )
        selected_labels = tuple(label or ())
        shared_filters = {"storage_source_ids":storage_source_id or [], "annotation_state":annotation_state, "created_from":created_from, "created_to":created_to, "negative_pool_only":negative_pool_only,"negative_pool_scope":negative_pool_scope,"negative_category_ids":negative_category_id or [],"label_mode":label_mode}
        shared_filters = {k:v for k,v in shared_filters.items() if v}
        try:
            shared_filters, usage = _usage_filters(repository, {**shared_filters, "usage_state":usage_state,"algorithm_asset_id":algorithm_asset_id,"history_policy":history_policy,"role":role,"history_scope":history_scope,"browse_only":True})
            usage_revision = usage['revision']
            if selected_labels or shared_filters or count_mode == "deferred":
                page = _gt_material_filter_page(
                    repository,
                    annotation_repository,
                    cursor=cursor,
                    page=requested_page,
                    limit=requested_size,
                    query=str(query or "").strip(),
                    labels=selected_labels,
                    include_payload=True,
                    sort_order=sort_order,
                    filters=shared_filters,
                    count_mode=count_mode,
                )
                rows = [dict(row) for row in page["items"]]
                next_cursor = page["next_cursor"]
                total = page["total"]
                has_next = page["has_next"]
                repository_revision = int(page["material_revision"])
                annotation_revision = int(page["annotation_revision"])
            else:
                material_page = repository.list_page(
                    cursor=cursor,
                    page=requested_page,
                    limit=requested_size,
                    query=str(query or "").strip(),
                    processing_status="processed",
                    sort_order=sort_order,
                )
                rows = [dict(row) for row in material_page.items]
                next_cursor = material_page.next_cursor
                total = material_page.total
                has_next = bool(next_cursor)
                repository_revision = repository.current_revision()
                annotation_revision = annotation_repository.current_revision()
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        usage = _page_usage_facts(repository,shared_filters,rows)
        if usage['revision'] != usage_revision:
            raise HTTPException(status_code=409, detail='训练历史已更新，请重试素材查询')
        annotations = annotation_repository.get_many(
            [str(row.get("id") or "") for row in rows]
        )
        response = {
            "items": [
                {**_public_picker_material(
                    project_id,
                    row,
                    annotations.get(
                        str(row.get("id") or ""),
                        {"annotation_state": "unannotated", "boxes": []},
                    ),
                ), "training_usage":_public_usage_fact(usage["by_image_id"].get(str(row.get("id")), {"state":"unknown"}), algorithm_asset_id)}
                for row in rows
            ],
            "next_cursor": next_cursor,
            "total": total,
            "limit": requested_size,
            "repository_revision": repository_revision,
            "annotation_revision": annotation_revision,
            "negative_confirmation_revision": annotation_repository.task_negative_confirmation_revision(),
            "negative_pool_revision": open_negative_pool(repository).revision(),
            "usage_revision": usage["revision"],
        }
        if numbered:
            total_pages = max(1, math.ceil(total / requested_size)) if total is not None else None
            response.update({
                "page": requested_page,
                "page_size": requested_size,
                "total_pages": total_pages,
                "has_previous": requested_page > 1,
                "has_next": has_next if total_pages is None else requested_page < total_pages,
            })
        return response

    @router.get("/ids")
    def list_training_material_ids(
        project_id: str,
        cursor: str | None = None,
        limit: int = 500,
        query: str = "",
        label: list[str] | None = Query(default=None),
    ):
        if not 1 <= int(limit) <= 500:
            raise HTTPException(status_code=422, detail="limit must be between 1 and 500")
        repository = materials(project_id)
        annotation_repository = annotation_repository_for_path(
            str(repository.project_path)
        )
        selected_labels = tuple(label or ())
        try:
            if selected_labels:
                page = _gt_material_filter_page(
                    repository,
                    annotation_repository,
                    cursor=cursor,
                    limit=int(limit),
                    query=str(query or "").strip(),
                    labels=selected_labels,
                    include_payload=False,
                )
                items = page["items"]
                next_cursor = page["next_cursor"]
                total = int(page["total"])
                repository_revision = int(page["material_revision"])
                annotation_revision = int(page["annotation_revision"])
            else:
                material_page = repository.iter_filtered_ids(
                    {
                        "query": str(query or "").strip(),
                        "processing_status": "processed",
                    },
                    cursor=cursor,
                    limit=int(limit),
                    include_total=True,
                )
                items = material_page.items
                next_cursor = material_page.next_cursor
                total = material_page.total
                repository_revision = repository.current_revision()
                annotation_revision = annotation_repository.current_revision()
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return {
            "items": items,
            "next_cursor": next_cursor,
            "total": total,
            "repository_revision": repository_revision,
            "annotation_revision": annotation_revision,
            "negative_confirmation_revision": annotation_repository.task_negative_confirmation_revision(),
            "negative_pool_revision": open_negative_pool(repository).revision(),
        }

    @router.post('/selection-membership')
    def training_selection_membership(project_id: str,payload: dict):
        from .training_selection_reference import selection_membership,selection_context
        materials(project_id)
        try:
            context=selection_context(data_dir(),project_id,payload,str(payload.get('role') or 'train'))
            return {'items':selection_membership(data_dir(),payload.get('selection_ref'),context,payload.get('image_ids') or [])}
        except (ValueError,TypeError) as error:raise HTTPException(422,str(error)) from error

    @router.post('/selection-members')
    def training_selection_members(project_id: str, payload: dict):
        """Read-only member enumeration of one frozen selection reference.

        The negative evidence owners validate a split request from explicit member
        ids, while a frozen reference intentionally omits the browser-side id list.
        Administered selections therefore need an owner-side read that returns the
        frozen members under the same context/revision fence as the freeze.
        """
        from .training_selection_reference import read_selection, selection_context
        materials(project_id)
        try:
            context = selection_context(data_dir(), project_id, payload, str(payload.get('role') or 'train'))
            offset = int(payload.get('offset') or 0)
            limit = int(payload.get('limit') or 500)
            if offset < 0 or not 1 <= limit <= 500:
                raise ValueError('selection member page is invalid')
            ids = sorted(read_selection(data_dir(), payload.get('selection_ref'), context))
            page = ids[offset:offset + limit]
            next_offset = offset + limit if offset + limit < len(ids) else None
            return {'items': page, 'total': len(ids), 'offset': offset, 'next_offset': next_offset}
        except (ValueError, TypeError) as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @router.get('/zip-fixed-sources')
    def fixed_zip_sources(project_id: str, offset: int = 0, limit: int = 30):
        from .zip_fixed_training import sources_page
        if offset < 0 or not 1 <= limit <= 100:
            raise HTTPException(422, 'ZIP 来源分页范围无效')
        return sources_page(materials(project_id), offset, limit)

    @router.post('/selection-derive')
    def derive_training_material_reference(project_id: str, payload: dict):
        from itertools import islice
        from .training_selection_reference import derive_selection, selection_context, selection_request_scope

        repository = materials(project_id)
        annotations = annotation_repository_for_path(str(repository.project_path))
        role = payload.get('role', 'train')
        algorithm_id = payload.get('algorithm_asset_id')
        try:
            # A derived evaluation range must bind the same model-owned label scope
            # as its parent, or the exclusion evidence would be read under another
            # label contract.
            payload = evaluation_scoped_body(project_id, payload)
            if payload.get('confirm') is not True:
                raise ValueError('确认排除范围后才可冻结派生选择')
            if role not in ('train', 'test') or not isinstance(algorithm_id, str) or not algorithm_id:
                raise ValueError('派生选择需要明确的训练算法与 Train/Test 角色')
            if algorithm_provider is None:
                raise HTTPException(503, '训练算法服务不可用')
            if algorithm_provider(project_id, algorithm_id) is None:
                raise HTTPException(404, '训练算法不存在')
            root = data_dir()
            before = selection_context(root, project_id, payload, role)
            revision_keys = ('repository_revision', 'annotation_revision', 'usage_revision',
                             'negative_pool_revision', 'negative_confirmation_revision')
            expected = payload.get('expected_revisions')
            if not isinstance(expected, dict) or [str(expected.get(key)) for key in revision_keys] != before['revisions']:
                raise HTTPException(409, '素材证据已变化，请重新选择')
            parent_ref = payload.get('parent_ref')
            pool_scope = _negative_pool_scope(selection_request_scope(root, parent_ref))
            pool_contract = task_contract(project_id, payload, repository) if pool_scope else None

            def check_revision():
                if selection_context(root, project_id, payload, role) != before:
                    raise HTTPException(409, '素材证据已变化，请重新选择')

            def prepare_members(ids):
                # Train inherits the proven original members and all evidence
                # revisions. Independent Test must also pass the existing
                # explicit GT and history admission checks, including unknowns.
                # A negative-pool parent must keep formal confirmed-negative
                # qualification for every member in either role.
                if role == 'train' and not pool_scope:
                    yield from ids
                    return
                while batch := list(islice(ids, 2000)):
                    if role == 'train':
                        confirmed = _confirmed_negative_ids(repository, annotations, batch, pool_contract)
                        if len(confirmed) != len({str(value) for value in batch}):
                            check_revision()
                            raise ValueError('派生范围含已失去正式负样本资格的素材，请重新冻结')
                        yield from batch
                        continue
                    try:
                        facts = _validate_explicit_selection(repository, annotations, batch, payload,
                                                             contract=pool_contract)
                    except ValueError:
                        check_revision()
                        raise
                    if facts['eligible_count'] != len(batch):
                        raise ValueError('派生范围含不符合独立 Test 资格的素材')
                    yield from batch
            receipt = derive_selection(
                root, parent_ref, before, payload.get('excluded_image_ids'),
                request_id=payload.get('request_id'), required_scope=payload.get('required_scope'),
                prepare_members=prepare_members, before_publish=check_revision,
            )
            return {**receipt, 'parent_ref': parent_ref, 'role': role,
                    'history_policy': before['history_policy']}
        except (ValueError, TypeError) as error:
            raise HTTPException(422, str(error)) from error

    def fixed_zip_plan(project_id, payload):
        from .training_selection_reference import selection_context
        from .zip_fixed_training import digest, job_ids, preview, reference_scope
        repository = materials(project_id)
        before = selection_context(data_dir(), project_id, payload)
        summary, split, proof = preview(repository, payload, task_contract(project_id, payload, repository))
        if before != selection_context(data_dir(), project_id, payload):
            raise HTTPException(409, '素材或 GT 修订已变化，请重新核验固定划分')
        if not proof:
            return summary, None, None, before
        identity = {'zip_source_job_ids': job_ids(payload.get('zip_source_job_ids')),
                    'zip_selection_digest': proof['source_digest']}
        scope = reference_scope({**payload, **identity})
        summary['preview_digest'] = digest({'context': before, 'scope': scope})
        return summary, split, identity, before

    @router.post('/zip-fixed-split-preview')
    def fixed_zip_preview(project_id: str, payload: dict):
        try:
            return fixed_zip_plan(project_id, payload)[0]
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @router.post('/zip-fixed-split-freeze')
    def fixed_zip_freeze(project_id: str, payload: dict):
        import hashlib
        from uuid import UUID
        from .training_selection_reference import freeze_selection, selection_context
        from .zip_fixed_training import ROLES, reference_scope
        try:
            request_id = UUID(str(payload.get('request_id') or ''))
            if request_id.version != 4:
                raise ValueError('固定 ZIP 确认需要 UUIDv4 请求身份')
            summary, split, identity, before = fixed_zip_plan(project_id, payload)
            if not split or summary['preview_digest'] != payload.get('preview_digest'):
                raise HTTPException(409, '固定划分预览已失效，请重新核验')
            scope = json.dumps(reference_scope({**payload, **identity}), sort_keys=True)
            result = dict(identity)
            for role in ROLES:
                # Deterministic UUIDv4-formatted child IDs let a partial write be retried safely.
                child = UUID(bytes=hashlib.sha256(request_id.bytes + role.encode()).digest()[:16], version=4)
                receipt = freeze_selection(data_dir(), {**before, 'role': role}, getattr(split, role + '_image_ids'),
                                           request_id=str(child), request_scope=scope)
                result[role + '_selection_ref'] = receipt['selection_ref']
            if before != selection_context(data_dir(), project_id, payload):
                raise HTTPException(409, '素材或 GT 修订已变化，请重新核验固定划分')
            return result
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @router.post('/selection-union')
    def combine_training_selections(project_id: str, payload: dict):
        from .training_selection_reference import freeze_selection, read_selection, selection_context
        from itertools import chain
        repository = materials(project_id)
        annotations = annotation_repository_for_path(str(repository.project_path))
        try:
            role = str(payload.get('role') or 'train')
            if role not in {'train', 'test'}:
                raise ValueError('组合选择需要明确的 Train/Test 角色')
            if role == 'test' and (_negative_pool_scope(payload)
                                   or payload.get('negative_pool_only') is True):
                raise ValueError('负样本池素材仅可用于训练，不能组合进测试或独立评测素材')
            purpose = str(payload.get('selection_purpose') or '').strip()
            if purpose and purpose != 'model_evaluation':
                raise ValueError('unknown selection purpose')
            model_evaluation = purpose == 'model_evaluation'
            raw_versions = payload.get('evaluation_model_version_ids')
            if raw_versions is None:
                single = str(payload.get('evaluation_model_version_id') or '').strip()
                raw_versions = [single] if single else []
            if not isinstance(raw_versions, list):
                raise ValueError('evaluation model versions must be a list')
            evaluation_version_ids = [str(value).strip() for value in raw_versions
                                      if str(value or '').strip()]
            evaluation_version_ids = list(dict.fromkeys(evaluation_version_ids))
            if model_evaluation:
                if role != 'test':
                    raise ValueError('model evaluation selection requires the test role')
                if not evaluation_version_ids:
                    raise ValueError('model evaluation selection requires bound model versions')
                if not str(payload.get('algorithm_asset_id') or ''):
                    raise ValueError('model evaluation selection requires a target algorithm')
            algorithm = (
                algorithm_provider(project_id, str(payload['algorithm_asset_id']))
                if algorithm_provider is not None else None
            )
            if algorithm is None:
                raise ValueError('训练算法不存在')
            if model_evaluation:
                # The model owner is the authority for the class contract and for the
                # version identities; a client-supplied label list never decides it.
                from .model_metadata import frozen_weight_labels
                target = algorithm_provider(project_id, str(payload['algorithm_asset_id'])) \
                    if algorithm_provider is not None else None
                if target is None:
                    raise ValueError('model evaluation target algorithm is missing')
                versions_by_id = {str(row.get('id') or ''): row
                                  for row in (target or {}).get('versions') or []}
                missing = [value for value in evaluation_version_ids if value not in versions_by_id]
                if missing:
                    raise ValueError('model evaluation target versions are missing')
                label_sets = []
                for version_id in evaluation_version_ids:
                    codes = [str(code) for code in
                             (frozen_weight_labels(versions_by_id[version_id]) or [])]
                    if not codes:
                        raise ValueError('target model has no frozen label contract')
                    label_sets.append(tuple(codes))
                if any(set(codes) != set(label_sets[0]) for codes in label_sets):
                    raise ValueError('target models disagree on the frozen label contract')
                payload['selection_purpose'] = 'model_evaluation'
                payload['evaluation_model_version_ids'] = list(evaluation_version_ids)
                # The cohort-level label contract is a code *set*: two target models
                # may legitimately order the same classes differently, so the shared
                # negative-material scope must not inherit one model's class order.
                # The same server-owned rule binds the source freezes, so a combined
                # selection can read them back.
                payload = evaluation_scoped_body(project_id, payload, target)
                from .model_identity import model_identity
                identities = []
                # Each evaluated model binds its *own* ordered class mapping; sharing
                # label_sets[0] would describe the whole cohort with one model's
                # output order and reject legitimately comparable versions.
                for version_id, codes in zip(evaluation_version_ids, label_sets):
                    row = versions_by_id[version_id]
                    try:
                        identities.append(model_identity(row, codes))
                    except ValueError as error:
                        raise ValueError('model evaluation target identity is incomplete: ' + str(error)) from error
                payload['evaluation_model_identities'] = sorted(identities, key=lambda row: row['version_id'])
            before = selection_context(data_dir(), project_id, payload, role)
            if 'expected_revisions' in payload:
                revision_keys = ('repository_revision', 'annotation_revision', 'usage_revision',
                                 'negative_pool_revision', 'negative_confirmation_revision')
                expected = payload['expected_revisions']
                if not isinstance(expected, dict) or [str(expected.get(key)) for key in revision_keys] != before['revisions']:
                    raise HTTPException(409, '素材证据已变化，请重新选择')
            source_refs = payload.get('source_refs')
            if source_refs is not None:
                # Bounded multi-source combination: one independently frozen
                # reference per declared source, merged and deduplicated by the
                # same immutable selection owner.
                from .training_selection_reference import selection_request_scope, replay_selection_request
                if not isinstance(source_refs, list) or not 1 <= len(source_refs) <= 3:
                    raise ValueError('多来源组合需要 1 到 3 个冻结引用')
                legacy_fields = ('positive_ref', 'negative_ref', 'positive_ids',
                                 'negative_ids', 'positive_extra_ids')
                if any(payload.get(field) for field in legacy_fields):
                    raise ValueError('多来源组合不能与旧版单引用字段混用')
                labels = list(payload.get('train_labels') or [])
                # A committed union may lose its response, and its source
                # ranges may expire before the client retries. The immutable
                # request manifest is the replay authority; verify the stored
                # identity first so a retry returns the same receipt.
                replay = replay_selection_request(data_dir(), payload.get('request_id'))
                if replay is not None:
                    requested_entries = sorted([
                        {'kind': str(item.get('kind') or ''),
                         'selection_ref': str(item.get('selection_ref') or ''),
                         'image_ids': sorted(_normalize_selection_ids(item.get('image_ids') or []))}
                        for item in source_refs if isinstance(item, dict)
                    ], key=lambda row: (row['kind'], row['selection_ref']))
                    stored = replay['request_scope']
                    stored_entries = sorted([
                        {'kind': str(row.get('kind') or ''),
                         'selection_ref': str(row.get('selection_ref') or ''),
                         'image_ids': sorted(str(value) for value in (row.get('image_ids') or []))}
                        for row in (stored.get('source_refs') or []) if isinstance(row, dict)
                    ], key=lambda row: (row['kind'], row['selection_ref']))
                    expected_sample_role = ('confirmed_negative_union'
                                            if any(row['kind'] != 'ordinary' for row in requested_entries)
                                            else '')
                    expected_test_ids = (sorted(_normalize_selection_ids(payload.get('test_image_ids') or []))
                                         if role == 'train' and not payload.get('test_selection_ref') else [])
                    expected_train_ids = (sorted(_normalize_selection_ids(payload.get('train_image_ids') or []))
                                          if role == 'test' and not payload.get('train_selection_ref') else [])
                    same_scope = (
                        stored.get('kind') == f'{role}_multi_union'
                        and stored.get('role') == role
                        and stored.get('sample_role') == expected_sample_role
                        and stored_entries == requested_entries
                        and str(stored.get('test_selection_ref') or '') == str(payload.get('test_selection_ref') or '')
                        and str(stored.get('train_selection_ref') or '') == str(payload.get('train_selection_ref') or '')
                        and str(stored.get('selection_purpose') or '') == str(payload.get('selection_purpose') or '')
                        and sorted(str(value) for value in (stored.get('evaluation_model_version_ids') or []))
                        == sorted(evaluation_version_ids)
                        and sorted((stored.get('evaluation_model_identities') or []),
                                   key=lambda row: str(row.get('version_id') or ''))
                        == sorted((payload.get('evaluation_model_identities') or []),
                                  key=lambda row: str(row.get('version_id') or ''))
                        and (bool(payload.get('test_selection_ref'))
                             or sorted(stored.get('test_image_ids') or []) == expected_test_ids)
                        and (bool(payload.get('train_selection_ref'))
                             or sorted(stored.get('train_image_ids') or []) == expected_train_ids)
                    )
                    if replay['context'] != before or not same_scope:
                        raise ValueError('素材选择请求已绑定其他范围或证据已变化')
                    sources = stored.get('source_refs') or []
                    by_kind = {str(row.get('kind') or ''): row for row in sources if isinstance(row, dict)}
                    ordered_sources = [by_kind[str(item.get('kind') or '')] for item in source_refs
                                       if str(item.get('kind') or '') in by_kind]
                    requested = sum(int(row.get('requested') or row.get('count') or 0)
                                    for row in sources if isinstance(row, dict))
                    return {'selection_ref': replay['selection_ref'], 'count': replay['count'],
                            'sources': ordered_sources, 'requested_count': requested,
                            'deduplicated_count': requested - replay['count']}
                resolved, members, seen = [], [], set()
                explicit_by_kind: dict[str, list[str]] = {}
                explicit_total = 0
                for item in source_refs:
                    if not isinstance(item, dict):
                        raise ValueError('多来源引用格式无效')
                    kind = str(item.get('kind') or '')
                    ref = str(item.get('selection_ref') or '')
                    explicit_ids = _normalize_selection_ids(item.get('image_ids') or [])
                    if kind not in {'ordinary', 'project', 'algorithm'} or (not ref and not explicit_ids):
                        raise ValueError('多来源引用需要明确的普通/项目池/算法池来源')
                    if kind in seen:
                        raise ValueError('同一来源只能冻结一次')
                    seen.add(kind)
                    explicit_total += len(explicit_ids)
                    if explicit_total > 2000:
                        raise ValueError('多来源显式补选合计最多 2,000 张')
                    ref_ids = []
                    if ref:
                        scope = selection_request_scope(data_dir(), ref)
                        if kind == 'ordinary':
                            if scope.get('negative_pool_only') or scope.get('sample_role'):
                                raise ValueError('普通素材引用与声明的来源不一致')
                            ref_ids = read_selection(data_dir(), ref, before, required_scope={'sample_role': ''})
                        else:
                            if not scope.get('negative_pool_only'):
                                raise ValueError('负样本池引用与声明的来源不一致')
                            declared = str(scope.get('negative_pool_scope') or '')
                            if declared and declared != kind:
                                raise ValueError('负样本池引用来源与本次组合不一致')
                            if not declared and kind != 'algorithm':
                                raise ValueError('旧版负样本引用仅可按算法负样本池来源使用')
                            if not labels:
                                raise ValueError('负样本池来源组合需要明确的训练标签范围')
                            required = {'negative_pool_only': True, 'sample_role': 'confirmed_negative'}
                            if kind == 'project':
                                required['negative_pool_scope'] = 'project'
                            ref_ids = read_selection(data_dir(), ref, before, required_scope=required)
                            contract = task_contract(project_id, payload, repository)
                            for offset in range(0, len(ref_ids), 2000):
                                batch = ref_ids[offset:offset + 2000]
                                confirmed = _confirmed_negative_ids(repository, annotations, batch, contract)
                                if len(confirmed) != len(batch):
                                    raise ValueError('负样本池引用含不具备正式负样本资格的素材，请重新冻结')
                    if explicit_ids:
                        if kind != 'ordinary':
                            if not labels:
                                raise ValueError('负样本池补充素材需要明确的训练标签范围')
                            found = _pool_member_ids(repository, explicit_ids,
                                                     algorithm_id=payload['algorithm_asset_id'], scope=kind)
                            missing = [image_id for image_id in explicit_ids if image_id not in found]
                            if missing:
                                raise ValueError('负样本池补充素材不属于声明来源，请重新选择')
                            contract = task_contract(project_id, payload, repository)
                            confirmed = _confirmed_negative_ids(repository, annotations, explicit_ids, contract)
                            if len(confirmed) != len(set(explicit_ids)):
                                raise ValueError('负样本池补充素材必须具备正式负样本资格')
                        explicit_by_kind.setdefault(kind, []).extend(explicit_ids)
                    source_ids = list(dict.fromkeys([*ref_ids, *explicit_ids]))
                    resolved.append({'kind': kind, 'selection_ref': ref,
                                     'count': len(source_ids), 'explicit_count': len(explicit_ids),
                                     'image_ids': sorted(explicit_ids),
                                     'requested': len(ref_ids) + len(explicit_ids)})
                    members.extend(source_ids)
                members = list(dict.fromkeys(members))
                if not members:
                    raise ValueError('组合来源没有可选素材')
                explicit_all = list(dict.fromkeys(chain.from_iterable(explicit_by_kind.values())))
                if explicit_all:
                    validate = {key: value for key, value in payload.items()
                                if key not in {'negative_pool_only', 'negative_pool_scope',
                                               'negative_category_ids'}}
                    validate['role'] = role
                    for offset in range(0, len(explicit_all), 2000):
                        batch = explicit_all[offset:offset + 2000]
                        facts = _validate_explicit_selection(repository, annotations, batch, validate)
                        if facts['eligible_count'] != len(batch):
                            raise ValueError('多来源显式补选含当前策略不可用或不符合独立 Test 资格的素材')
                if labels:
                    task_contract(project_id, payload, repository)
                test_ids = _normalize_selection_ids(payload.get('test_image_ids') or [])
                test_ref = str(payload.get('test_selection_ref') or '')
                train_ids = _normalize_selection_ids(payload.get('train_image_ids') or [])
                train_ref = str(payload.get('train_selection_ref') or '')
                if role == 'train':
                    if test_ids and test_ref:
                        raise ValueError('独立 Test 范围不能同时使用冻结引用与显式 ID')
                    if test_ref:
                        test_ids = read_selection(data_dir(), test_ref,
                                                   selection_context(data_dir(), project_id, payload, 'test'))
                    if set(test_ids).intersection(members):
                        raise ValueError('独立 Test 与训练素材不能重叠')
                else:
                    if test_ids or test_ref:
                        raise ValueError('独立 Test 组合不需要额外的 Test 范围')
                    if train_ref:
                        train_ids = read_selection(data_dir(), train_ref,
                                                   selection_context(data_dir(), project_id, payload, 'train'))
                    if not train_ids and not train_ref and not model_evaluation:
                        raise ValueError('独立 Test 组合需要 Train 范围用于真实成员冲突校验')
                    if set(train_ids).intersection(members):
                        raise ValueError('独立 Test 与训练素材不能重叠')
                multi_scope = json.dumps({
                    'kind': f'{role}_multi_union', 'role': role,
                    'source_refs': sorted(resolved, key=lambda row: row['kind']),
                    'sample_role': 'confirmed_negative_union' if any(row['kind'] != 'ordinary' for row in resolved) else '',
                    'test_image_ids': sorted(test_ids) if role == 'train' else [],
                    'test_selection_ref': test_ref if role == 'train' else '',
                    'train_selection_ref': train_ref if role == 'test' else '',
                    'train_image_ids': sorted(train_ids) if role == 'test' and not train_ref else [],
                    **({'selection_purpose': 'model_evaluation',
                        'evaluation_model_version_ids': list(evaluation_version_ids),
                        'evaluation_model_identities': payload.get('evaluation_model_identities') or []}
                       if model_evaluation else {}),
                }, sort_keys=True)
                receipt = freeze_selection(data_dir(), before, members,
                                           request_id=payload.get('request_id'), request_scope=multi_scope)
                if selection_context(data_dir(), project_id, payload, role) != before:
                    raise ValueError('素材证据已变化，请重新选择')
                requested = sum(row['requested'] for row in resolved)
                return {**receipt, 'sources': resolved, 'requested_count': requested,
                        'deduplicated_count': requested - receipt['count']}
            positive = _normalize_selection_ids(payload.get('positive_ids') or [])
            positive_extra = _normalize_selection_ids(payload.get('positive_extra_ids') or [])
            negatives = _normalize_selection_ids(payload.get('negative_ids') or [])
            reference = str(payload.get('positive_ref') or '')
            negative_ref = str(payload.get('negative_ref') or '')
            pool_scope = _negative_pool_scope(payload)
            if not pool_scope and negative_ref:
                # New references record their source; legacy references without a
                # scope remain usable only when the caller explicitly declares the
                # algorithm pool (checked below).
                from .training_selection_reference import selection_request_scope
                pool_scope = str(selection_request_scope(data_dir(), negative_ref).get('negative_pool_scope') or '')
            pool_scope = pool_scope or 'project'
            has_negatives = bool(negative_ref or negatives)
            if has_negatives and not (payload.get('train_labels') or []):
                # A negative source is only meaningful inside a concrete label
                # contract. Without it the formal-negative check cannot run, and
                # a later labelled task could otherwise consume the reference.
                raise ValueError('负样本组合需要明确的训练标签范围，请先选择训练标签')
            from .training_selection_reference import replay_selection_request
            replay = replay_selection_request(data_dir(), payload.get('request_id'))
            if replay is not None:
                stored = replay['request_scope']
                expected_test_ids = (sorted(_normalize_selection_ids(payload.get('test_image_ids') or []))
                                     if role == 'train' and not payload.get('test_selection_ref') else [])
                expected_train_ids = (sorted(_normalize_selection_ids(payload.get('train_image_ids') or []))
                                      if role == 'test' and not payload.get('train_selection_ref') else [])
                same_scope = (
                    stored.get('kind') == f'{role}_union'
                    and stored.get('positive_ref') == reference
                    and list(stored.get('positive_ids') or []) == ([] if reference else sorted(positive))
                    and list(stored.get('positive_extra_ids') or []) == sorted(positive_extra)
                    and stored.get('negative_ref') == negative_ref
                    and list(stored.get('negative_ids') or []) == ([] if negative_ref else sorted(negatives))
                    and stored.get('sample_role') == ('confirmed_negative_union' if has_negatives else '')
                    and stored.get('negative_pool_scope') == (pool_scope if (negative_ref or negatives) else '')
                    and str(stored.get('test_selection_ref') or '') == str(payload.get('test_selection_ref') or '')
                    and str(stored.get('train_selection_ref') or '') == str(payload.get('train_selection_ref') or '')
                    and (bool(payload.get('test_selection_ref'))
                         or sorted(stored.get('test_image_ids') or []) == expected_test_ids)
                    and (bool(payload.get('train_selection_ref'))
                         or sorted(stored.get('train_image_ids') or []) == expected_train_ids)
                )
                if replay['context'] != before or not same_scope:
                    raise ValueError('素材选择请求已绑定其他范围或证据已变化')
                receipt = {'selection_ref': replay['selection_ref'], 'count': replay['count']}
                if reference and positive_extra:
                    # The legacy API publishes a second deterministic positive
                    # receipt. Recover both receipts, not just the combined one.
                    positive_scope = json.dumps({
                        'kind': 'positive_union', 'positive_ref': reference,
                        'positive_extra_ids': sorted(positive_extra), 'test_image_ids': [],
                    }, sort_keys=True)
                    seed = uuid.uuid5(
                        uuid.NAMESPACE_URL,
                        f"{payload.get('request_id')}:positive:{positive_scope}",
                    )
                    positive_request_id = str(uuid.UUID(bytes=seed.bytes, version=4))
                    positive_reference = 'trainselection_' + uuid.UUID(positive_request_id).hex
                    positive_ids = read_selection(data_dir(), positive_reference, before)
                    receipt['positive_selection_ref'] = positive_reference
                    receipt['positive_count'] = len(positive_ids)
                return receipt
            if (reference and positive) or (negative_ref and negatives) or len(positive_extra) > 2000 or max(len(positive), len(negatives), len(positive_extra)) > 2000:
                raise ValueError('显式选择超出限额，或与同组冻结引用混用')
            if reference:
                positive = read_selection(data_dir(), reference, before, required_scope={"sample_role": ""})
                if positive_extra:
                    if len(repository.get_many(positive_extra)) != len(positive_extra):
                        raise ValueError('补充正样本已变化，请重新选择')
                    positive = list(dict.fromkeys([*positive, *positive_extra]))
            elif positive_extra:
                raise ValueError('补充正样本必须与已有冻结正样本引用一起使用')
            if negative_ref:
                # Bind the reference to the declared source symmetrically. Legacy
                # references without a recorded scope predate the project source
                # and therefore remain usable only as the algorithm pool.
                from .training_selection_reference import selection_request_scope
                ref_source = str(selection_request_scope(data_dir(), negative_ref).get('negative_pool_scope') or '')
                if ref_source and ref_source != pool_scope:
                    raise ValueError('负样本引用来源与本次选择不一致，请重新选择')
                if not ref_source and pool_scope != 'algorithm':
                    raise ValueError('旧版负样本引用仅可按算法负样本池来源使用')
                negative_scope = {'negative_pool_only':True, 'sample_role':'confirmed_negative'}
                if pool_scope == 'project':
                    negative_scope['negative_pool_scope'] = 'project'
                negatives = read_selection(data_dir(), negative_ref, before, required_scope=negative_scope)
                # A reference created before the formal-negative gate (or after
                # its members changed) must not smuggle an unconfirmed negative.
                contract = task_contract(project_id, payload, repository)
                confirmed = _confirmed_negative_ids(repository, annotations, negatives, contract)
                unconfirmed = [image_id for image_id in negatives if image_id not in confirmed]
                if unconfirmed:
                    raise ValueError('负样本引用含不具备正式负样本资格的素材，请重新冻结')
            elif negatives:
                # Explicit negatives must belong to the declared pool source (the
                # current algorithm's own pool by default, or the shared project
                # pool). The same shared predicate is used by the filtered picker
                # pages. The second legal proof is an existing task negative
                # receipt bound to this algorithm's label context; nothing is
                # borrowed from other algorithms.
                found = _pool_member_ids(
                    repository, negatives,
                    algorithm_id=payload['algorithm_asset_id'], scope=pool_scope,
                )
                missing = [image_id for image_id in negatives if image_id not in found]
                if missing:
                    receipt_ids = _algorithm_negative_receipt_image_ids(
                        data_dir(), repository, algorithm, payload, missing,
                    )
                    missing = [image_id for image_id in missing if image_id not in receipt_ids]
                if missing:
                    raise ValueError(
                        '选中的负样本不属于项目公共池或目标算法负样本池，也没有该算法上下文的'
                        '负样本确认回执，请重新选择或先完成负样本审核'
                    )
                contract = task_contract(project_id, payload, repository)
                confirmed = _confirmed_negative_ids(repository, annotations, negatives, contract)
                unconfirmed = [image_id for image_id in negatives if image_id not in confirmed]
                if unconfirmed:
                    raise ValueError('负样本必须有正式负样本资格；未标注、待审核或待确认素材不能作为正式负样本')
            if positive and not reference:
                if len(repository.get_many(positive)) != len(positive):
                    raise ValueError('正样本已变化，请重新选择')
            if positive_extra and set(positive_extra).intersection(negatives):
                raise ValueError('补充正样本不能与负样本重叠')
            test_ids = _normalize_selection_ids(payload.get('test_image_ids') or [])
            test_ref = str(payload.get('test_selection_ref') or '')
            train_ids = _normalize_selection_ids(payload.get('train_image_ids') or [])
            train_ref = str(payload.get('train_selection_ref') or '')
            members = list(dict.fromkeys(chain(positive, negatives)))
            if role == 'train':
                if test_ids and test_ref:
                    raise ValueError('独立 Test 范围不能同时使用冻结引用与显式 ID')
                if test_ref:
                    test_ids = read_selection(data_dir(), test_ref,
                                               selection_context(data_dir(), project_id, payload, 'test'))
                if set(test_ids).intersection(members):
                    raise ValueError('独立 Test 与训练素材不能重叠')
                # Members that were never frozen (explicit positives, explicit
                # negatives and positive_extra extensions) get the same history,
                # reservation and revision gate the frozen page used.
                explicit = list(dict.fromkeys([
                    *(positive_extra if reference else positive),
                    *(negatives if not negative_ref else []),
                ]))
                validate = {key: value for key, value in payload.items()
                            if key not in {'negative_pool_only', 'negative_pool_scope',
                                           'negative_category_ids'}}
                validate['role'] = 'train'
                for offset in range(0, len(explicit), 2000):
                    facts = _validate_explicit_selection(
                        repository, annotations, explicit[offset:offset + 2000], validate)
                    if facts['eligible_count'] != len(explicit[offset:offset + 2000]):
                        raise ValueError('组合范围含当前策略不可使用的素材，请重新选择')
            else:
                if test_ids or test_ref:
                    raise ValueError('独立 Test 组合不需要额外的 Test 范围')
                if train_ref:
                    # The frozen Train reference is the authoritative scope; a
                    # training payload also carrying train_image_ids is the same
                    # selection in explicit form.
                    train_ids = read_selection(data_dir(), train_ref,
                                               selection_context(data_dir(), project_id, payload, 'train'))
                if not train_ids and not train_ref:
                    raise ValueError('独立 Test 组合需要 Train 范围用于真实成员冲突校验')
                if set(train_ids).intersection(members):
                    raise ValueError('独立 Test 与训练素材不能重叠')
                # Every combined Test member must pass the existing independent
                # Test GT and history admission checks; isolation is verified per
                # material instead of rejecting the whole combination.
                contract = task_contract(project_id, payload, repository)
                validate = {key: value for key, value in payload.items()
                            if key not in {'negative_pool_only', 'negative_pool_scope',
                                           'negative_category_ids', 'negative_ids', 'negative_ref'}}
                validate['role'] = 'test'
                for offset in range(0, len(members), 2000):
                    batch = members[offset:offset + 2000]
                    facts = _validate_explicit_selection(repository, annotations, batch, validate,
                                                         contract=contract if _negative_pool_scope(payload) else None)
                    if facts['eligible_count'] != len(batch):
                        raise ValueError('组合范围含不符合独立 Test 资格的素材，请重新选择')
            scope = json.dumps({
                'kind': f'{role}_union', 'role': role, 'positive_ref': reference,
                'sample_role':'confirmed_negative_union' if has_negatives else '',
                'negative_pool_scope':pool_scope if (negative_ref or negatives) else '',
                'positive_ids':[] if reference else sorted(positive),
                'positive_extra_ids':sorted(positive_extra) if reference else [],
                'negative_ref':negative_ref,'negative_ids':[] if negative_ref else sorted(negatives),
                'test_image_ids':sorted(test_ids) if role == 'train' else [],
                'test_selection_ref':test_ref if role == 'train' else '',
                'train_selection_ref':train_ref if role == 'test' else '',
                'train_image_ids':sorted(train_ids) if role == 'test' and not train_ref else [],
            }, sort_keys=True)
            receipt = freeze_selection(data_dir(), before, members,
                                       request_id=payload.get('request_id'), request_scope=scope)
            if reference and positive_extra:
                positive_scope = json.dumps({
                    'kind': 'positive_union', 'positive_ref': reference,
                    'positive_extra_ids': sorted(positive_extra), 'test_image_ids': [],
                }, sort_keys=True)
                seed = uuid.uuid5(
                    uuid.NAMESPACE_URL,
                    f"{payload.get('request_id')}:positive:{positive_scope}",
                )
                positive_request_id = str(uuid.UUID(bytes=seed.bytes, version=4))
                positive_receipt = freeze_selection(
                    data_dir(), before, dict.fromkeys(positive),
                    request_id=positive_request_id, request_scope=positive_scope,
                )
                receipt['positive_selection_ref'] = positive_receipt['selection_ref']
                receipt['positive_count'] = positive_receipt['count']
            if selection_context(data_dir(), project_id, payload, role) != before:
                raise ValueError('素材证据已变化，请重新选择')
            return receipt
        except (ValueError, TypeError) as error:
            raise HTTPException(422, str(error)) from error

    @router.post('/selection-reference')
    def freeze_training_material_reference(project_id: str, payload: dict):
        from .training_selection_reference import freeze_selection,selection_context
        repository=materials(project_id)
        annotations=annotation_repository_for_path(str(repository.project_path))
        body=dict(payload)
        role=str(body.get('role') or 'train')
        try:
            if not str(body.get('algorithm_asset_id') or ''):raise ValueError('请选择目标算法')
            # The evaluation cohort's label scope comes from the target models, not
            # from a client list, and the same scope must be bound into the frozen
            # context so a later combined selection reads this source back exactly.
            body = evaluation_scoped_body(project_id, body)
            pool_scope=_negative_pool_scope(body)
            if pool_scope and role == 'test':
                raise ValueError('负样本池素材仅可用于训练，不能冻结为测试或独立评测素材')
            if pool_scope:
                # A pool source can only freeze formal confirmed negatives. The
                # requested label scope still comes from the normal task contract,
                # so pending review, unconfirmed and target-bearing rows never
                # enter the frozen negative set.
                requested_role=str(body.get('sample_role') or '')
                if requested_role and requested_role != 'confirmed_negative':
                    raise ValueError('负样本池来源只能冻结已确认负样本')
                body['negative_pool_only']=True
                body['negative_pool_scope']=pool_scope
                body['sample_role']='confirmed_negative'
            before=selection_context(data_dir(),project_id,body,role)
            filters,_=_usage_filters(repository,{**body,'browse_only':False})
            filters=_pool_filters(repository,filters)
            labels=_normalize_labels(body.get('labels'))
            query=str(body.get('query') or '').strip()
            selected_role=str(body.get('sample_role') or '')
            if selected_role and selected_role not in {'positive','confirmed_negative','pending_negative','pending_review'}:raise ValueError('invalid sample_role')
            contract=task_contract(project_id,body,repository) if selected_role else None
            def ids():
                cursor=''
                if selected_role:
                    yield from _iter_forward_role_ids(repository,annotations,contract,
                        sample_role=selected_role,query=query,labels=labels,
                        sort_order=str(body.get('sort_order') or 'newest'),filters=filters)
                    return
                while True:
                    # Wider server-side pages amortize the per-page connection,
                    # ATTACH and revision-check cost of a filtered freeze. A 20k
                    # selection drops from 20 pages to 4 without changing the
                    # filtered row order or the frozen identity set.
                    result=_gt_material_filter_page(repository,annotations,limit=5000,cursor=cursor or None,
                        query=query,labels=labels,sort_order=str(body.get('sort_order') or 'newest'),
                        require_ground_truth=role=='test',exclude_pool_identities=role=='test',
                        filters=filters,count_mode='deferred')
                    yield from result['items']
                    cursor=result['next_cursor']
                    if not cursor:break
            # Role-filtered plans must not silently select outside the filter.
            receipt=freeze_selection(data_dir(),before,ids(),request_id=body.get('request_id'),
                request_scope=json.dumps({k:v for k,v in body.items() if k!='request_id'},sort_keys=True))
            if selection_context(data_dir(),project_id,body,role)!=before:
                raise ValueError('素材证据已变化，请重新选择')
            return {**receipt,'role':role,'history_policy':before['history_policy']}
        except (ValueError,TypeError) as error:
            raise HTTPException(422,str(error)) from error

    @router.post("/bulk-selection")
    def resolve_training_material_bulk_selection(project_id: str, payload: dict):
        from .training_material_usage import TrainingMaterialUsage
        repository = materials(project_id)
        body = payload if isinstance(payload, dict) else {}
        try:
            if body.get("all_available"):
                body = {k:v for k,v in body.items() if k in {"algorithm_asset_id","role","all_available","train_labels","base_version_id","model","framework","image_ids","history_policy","label_mode","prefer_reference_over","evaluation_model_version_ids","selection_purpose"}}
            body = evaluation_scoped_body(project_id, body)
            body, usage = _usage_filters(repository, {**body, "browse_only":False})
            labels = _normalize_labels(body.get("labels"))
            query = "" if bool(body.get("all_available")) else str(body.get("query") or "").strip()
            if bool(body.get("all_available")):
                labels = ()
            role = str(body.get("role") or "train").strip().lower()
            if role not in {"train", "test"}:
                raise ValueError("role must be train or test")
            # Opt-in from the existing training picker only: cap the first ID
            # probe so a 20k+ selection switches to the already-owned frozen
            # reference instead of transferring and rendering 20k IDs in JS.
            preferred = int(body.get("prefer_reference_over") or 0)
            direct_limit = (max(1000, min(5000, preferred))
                            if role == "train" and preferred > 0 else MAX_SELECTION_SUMMARY_IDS)
            annotations = annotation_repository_for_path(
                str(repository.project_path)
            )
            # Bulk selection is an atomic UI operation. Both auxiliary facts
            # already participate in picker page revisions; never accept an
            # ID set assembled while either one changes.
            negative_confirmation_revision = annotations.task_negative_confirmation_revision()
            negative_pool_revision = open_negative_pool(repository).revision()
            if body.get("sample_role"):
                contract = task_contract(project_id, body, repository)
                # The old exact role index decoded every candidate GT even
                # when the user only requested a bounded set of IDs. Use the
                # same role classifier in forward pages and one cap sentinel.
                selected_ids = []
                for image_id in _iter_forward_role_ids(repository, annotations, contract,
                        sample_role=str(body["sample_role"]), query=query, labels=labels,
                        sort_order="oldest", filters=body):
                    selected_ids.append(image_id)
                    if len(selected_ids) > direct_limit:
                        raise ValueError(f"筛选结果超过单次选择上限 {direct_limit} 张")
                if TrainingMaterialUsage(repository.project_path.parent.parent / "task_runtime" / "tasks.sqlite3").read_revision() != usage['revision']:
                    raise ValueError("训练历史已更新，请重试批量选择")
                if (annotations.task_negative_confirmation_revision() != negative_confirmation_revision
                        or open_negative_pool(repository).revision() != negative_pool_revision):
                    raise ValueError("负样本池或确认记录已更新，请重新解析批量选择")
                return {"items": selected_ids, "total": len(selected_ids),
                        "repository_revision": repository.current_revision(),
                        "annotation_revision": annotations.current_revision(), "usage_revision": usage['revision'],
                        "negative_confirmation_revision": negative_confirmation_revision,
                        "negative_pool_revision": negative_pool_revision,
                        "selection_mode": "filtered"}
            ids, total = _bulk_filtered_ids(
                repository,
                annotations,
                query=query,
                labels=labels,
                require_ground_truth=role == "test",
                filters=body,
                max_ids=direct_limit,
            )
            if TrainingMaterialUsage(repository.project_path.parent.parent / "task_runtime" / "tasks.sqlite3").read_revision() != usage['revision']:
                raise ValueError("训练历史已更新，请重试批量选择")
            if (annotations.task_negative_confirmation_revision() != negative_confirmation_revision
                    or open_negative_pool(repository).revision() != negative_pool_revision):
                raise ValueError("负样本池或确认记录已更新，请重新解析批量选择")
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return {
            "items": ids,
            "total": total,
            "repository_revision": repository.current_revision(),
            "annotation_revision": annotations.current_revision(),
            "usage_revision": usage['revision'],
            "negative_confirmation_revision": negative_confirmation_revision,
            "negative_pool_revision": negative_pool_revision,
            "selection_mode": "all_available" if bool(body.get("all_available")) else "filtered",
        }

    @router.post("/selection-summary")
    def training_material_selection_summary(project_id: str, payload: dict):
        repository = materials(project_id)
        try:
            if 'validate_selection' in payload and type(payload['validate_selection']) is not bool:
                raise ValueError('validate_selection must be boolean')
            # Reading a frozen evaluation reference back must bind the same
            # model-owned label scope it was frozen with.
            payload = evaluation_scoped_body(project_id, payload)
            train_reference = str(payload.get('train_selection_ref') or '').strip()
            test_reference = str(payload.get('test_selection_ref') or '').strip()
            if test_reference and (train_reference or payload.get('role') != 'test'):
                raise ValueError('独立 Test 冻结引用必须单独核验')
            reference = train_reference or test_reference
            if reference:
                if payload.get('image_ids'):
                    raise ValueError('不能混用冻结选择引用与显式素材ID')
                from .training_selection_reference import read_selection,selection_context
                role = 'test' if test_reference else 'train'
                image_ids=read_selection(data_dir(),reference,selection_context(data_dir(),project_id,payload,role))
            else:
                image_ids = _normalize_selection_ids(payload.get("image_ids"))
                if payload.get('validate_selection') and len(image_ids) > 2000:
                    raise ValueError('selection validation supports at most 2000 explicit images')
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        annotations = annotation_repository_for_path(str(repository.project_path))
        try:
            summary = _selection_summary(
                repository, annotations, image_ids,
                include_pool_totals=payload.get("summary_only") is not True,
            )
            if payload.get('validate_selection'):
                if reference:
                    summary['selection_validation'] = {'reference_validated':True, 'requested_count':len(image_ids)}
                else:
                    summary_contract = (task_contract(project_id, payload, repository)
                                        if _negative_pool_scope(payload) else None)
                    summary['selection_validation'] = _validate_explicit_selection(
                        repository, annotations, image_ids, payload, contract=summary_contract)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        # Previewing an empty selection is not a training submission. In
        # particular, an iteration's base_version_id must not invoke the
        # submission-only nonempty train_image_ids contract before picking.
        if (not payload.get("summary_only") and image_ids and payload.get("algorithm_asset_id")
                and (payload.get("train_labels") or payload.get("base_version_id"))):
            try:
                contract = task_contract(project_id, payload, repository)
                roles = _role_material_page(repository, annotations, contract, image_ids=image_ids, limit=1)
                _, _, counts, pending, _, _ = negative_plan(project_id, dict(payload, image_ids=image_ids))
                summary.update(sample_role_counts=counts, effective_label_codes=roles["effective_label_codes"])
            except ValueError as error:
                raise HTTPException(status_code=422, detail=str(error)) from error
        return {**summary, "repository_revision": repository.current_revision(),
                "selection_reference":bool(reference)}

    @router.post("/compatibility")
    @stage("training.compatibility")
    def training_material_compatibility(project_id: str, payload: dict):
        body = payload if isinstance(payload, dict) else {}
        algorithm_id = str(body.get("algorithm_asset_id") or "").strip()
        if algorithm_provider is None:
            raise HTTPException(status_code=503, detail="训练标签适配服务不可用")
        algorithm = algorithm_provider(project_id, algorithm_id)
        if algorithm is None:
            raise HTTPException(status_code=404, detail="训练算法不存在")
        try:
            selected_ids = (
                body.get("image_ids")
                if "image_ids" in body
                else body.get("train_image_ids")
            )
            image_ids = _normalize_selection_ids(selected_ids)
            request = {
                **body,
                "train_image_ids": image_ids,
                "test_image_ids": list(body.get("test_image_ids") or []),
            }
            if compatibility_payload_provider is not None:
                request = compatibility_payload_provider(
                    project_id,
                    algorithm,
                    request,
                )
            repository = materials(project_id)
            result = evaluate_training_compatibility_projection(
                data_dir(), repository.project_path, request, algorithm,
            )
            if body.get('selection_action') == 'RESOLVE_SELECTION':
                return resolve_training_compatibility_selection(result, body)
            page = compatibility_page(
                result,
                query=str(body.get("query") or ""),
                issue_type=str(body.get("issue_type") or ""),
                missing_label_code=str(body.get("missing_label_code") or ""),
                cursor=str(body.get("cursor") or ""),
                limit=int(body.get("limit") or 50),
                page=body.get("page"),
                page_size=body.get("page_size"),
            )
        except ValueError as error:
            stale_selection = body.get('selection_action') == 'RESOLVE_SELECTION' and any(
                code in str(error) for code in ('TRAINING_SELECTION_STALE', 'TRAINING_SELECTION_CHANGED', 'TRAINING_REVIEW_STALE')
            )
            # Preserve the existing preflight's 422 validation contract. Only
            # the new revision-bound selection mutation reports a CAS conflict.
            raise HTTPException(status_code=409 if stale_selection else 422, detail=str(error)) from error
        items = []
        for item in page["items"]:
            image_id = str(item.get("image_id") or "")
            encoded = quote(image_id, safe="")
            items.append({
                **item,
                "thumbnail_url": (
                    f"/api/v62/projects/{quote(str(project_id), safe='')}"
                    f"/training-materials/{encoded}/thumbnail?size={DEFAULT_THUMBNAIL_SIZE}"
                ),
                "content_url": (
                    f"/api/v61/projects/{quote(str(project_id), safe='')}"
                    f"/materials/{encoded}/content"
                ),
            })
        return {
            **result.summary(),
            **page,
            "items": items,
            "repository_revision": repository.current_revision(),
        }

    @router.get("/{image_id}/robustness-preview")
    def robustness_preview(project_id: str, image_id: str, preset: str = 'bt601_limited'):
        from .training_robustness import PRESETS, transform_rgb
        from io import BytesIO
        import base64
        if preset not in PRESETS:
            raise HTTPException(422, detail='未知颜色预设')
        row = materials(project_id).get(image_id)
        if not row or row.get('_dataset_delete_claim') or row.get('_material_batch_delete_claim') or row.get('source_available') is False:
            raise HTTPException(409, detail='素材当前不可用于预览')
        thumbnail = training_material_thumbnail(project_id, image_id, 256)
        if not getattr(thumbnail, 'path', None):
            raise HTTPException(503, detail='缩略图暂不可用，请从素材详情核对来源后重试')
        def encoded(image):
            stream = BytesIO(); image.save(stream, format='PNG')
            return 'data:image/png;base64,' + base64.b64encode(stream.getvalue()).decode('ascii')
        with Image.open(thumbnail.path) as source:
            before = source.convert('RGB'); after = transform_rgb(before, preset)
            return {'preset':preset, 'before':encoded(before), 'after':encoded(after),
                    'pixel_changed':before.tobytes()!=after.tobytes(), 'width':before.width, 'height':before.height,
                    'scope':'thumbnail_preview_only', 'transform_version':'rgb_yuv_decoder_mismatch_v1'}

    @router.get("/{image_id}/thumbnail")
    def training_material_thumbnail(project_id: str, image_id: str, size: int = DEFAULT_THUMBNAIL_SIZE):
        repository = materials(project_id)
        row = repository.get(image_id)
        if row is None:
            raise HTTPException(status_code=404, detail="素材不存在")
        requested = int(size)
        thumbnail_size = min(ALLOWED_THUMBNAIL_SIZES, key=lambda value: abs(value - requested))
        target = _thumbnail_path(data_dir(), project_id, dict(row), thumbnail_size)
        if not target.is_file():
            lock_started = perf_counter()
            with FileLock(str(target) + ".lock", timeout=30):
                observe_duration("thumbnail.lock_wait", (perf_counter() - lock_started) * 1000)
                if not target.is_file():
                    count("thumbnail.cache_miss")
                    try:
                        manager = StorageManager(data_dir=data_dir(), project_id=project_id, materials=repository)
                        with measure("thumbnail.materialize"):
                            materialized = manager.materialize(dict(row), read_only=True)
                        with measure("thumbnail.render"):
                            _write_thumbnail(Path(materialized.path), target, thumbnail_size)
                    except (OSError, ValueError, UnidentifiedImageError, StorageError):
                        raise HTTPException(status_code=503, detail={
                            'code':'THUMBNAIL_UNAVAILABLE','message':'缩略图暂不可用，请重试',
                            'retryable':True,
                        })
                else:
                    count("thumbnail.cache_hit")
        else:
            count("thumbnail.cache_hit")
        return FileResponse(
            target,
            media_type="image/jpeg",
            headers={
                "Cache-Control": "private, max-age=604800, immutable",
                "ETag": f'"{target.stem}"',
            },
        )

    return router
